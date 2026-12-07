#!/usr/bin/env bash
# Publishes one git tag (or branch of origin) as a new revision of the Cloud Run service. Runs in Cloud Shell or
# anywhere `gcloud` is logged in. No secret value passes through here: the service reads them from Secret Manager.
#
#   scripts/deploy.sh demo-2026-12-11        # a tag
#   scripts/deploy.sh main                   # origin/main
#   scripts/deploy.sh main --yes             # without the confirmation question
#
# What is uploaded is a `git archive` of that commit: only tracked files, so credentials/, .env and anything else
# local can never reach Cloud Build. Rollback: the command printed before the deploy (see docs/runbook.md).
set -euo pipefail

REF="${1:?usage: scripts/deploy.sh <tag or branch> [--yes]}"
CONFIRM="${2:-}"

PROJECT=media-501921
REGION=southamerica-east1
SERVICE=fastpath-music
SERVICE_ACCOUNT="fastpath-run@${PROJECT}.iam.gserviceaccount.com"

# Environment variable -> Secret Manager secret. Names only; the values live in Secret Manager.
SECRETS="NEO4J_URI=fp-neo4j-uri:latest,NEO4J_USER=fp-neo4j-user:latest,NEO4J_PASSWORD=fp-neo4j-password:latest"
SECRETS+=",NEO4J_DATABASE=fp-neo4j-database:latest,AURA_INSTANCE_ID=fp-aura-instance-id:latest"
SECRETS+=",AURA_CLIENT_ID=fp-aura-client-id:latest,AURA_CLIENT_SECRET=fp-aura-client-secret:latest"
# Plain settings. The Gemini model is the code's default (server/app/config.py), so it is not pinned here.
# AURA_PROJECT_ID is set once on the service and kept as it is (checked below).
ENV_VARS="FASTPATH_BACKEND=aga,AI_PROVIDER=gemini,GOOGLE_CLOUD_PROJECT=${PROJECT},TRUST_FORWARDED_FOR=true"

cd "$(git rev-parse --show-toplevel)"
git fetch --quiet --tags origin
COMMIT=$(git rev-parse --verify --quiet "refs/tags/${REF}^{commit}" || git rev-parse --verify --quiet "origin/${REF}^{commit}") \
  || { echo "Neither a tag nor a branch of origin: ${REF}" >&2; exit 1; }
SHORT=${COMMIT:0:7}

CURRENT=$(gcloud run services describe "$SERVICE" --project "$PROJECT" --region "$REGION" --format='value(status.traffic[0].revisionName)')
HAS_AURA_PROJECT=$(gcloud run services describe "$SERVICE" --project "$PROJECT" --region "$REGION" --format=json \
  | python3 -c "import json,sys; e=json.load(sys.stdin)['spec']['template']['spec']['containers'][0].get('env',[]); print(any(v['name']=='AURA_PROJECT_ID' for v in e))")
if [[ "$HAS_AURA_PROJECT" != "True" ]]; then
  echo "The service has no AURA_PROJECT_ID. Set it once (the owner has the value), then run this again:" >&2
  echo "  gcloud run services update $SERVICE --project $PROJECT --region $REGION --update-env-vars AURA_PROJECT_ID=<value>" >&2
  exit 1
fi

echo "Deploy:  ${REF} = ${SHORT}  $(git log -1 --format=%s "$COMMIT")"
echo "Serving: ${CURRENT}"
echo "Rollback, if the new revision misbehaves:"
echo "  gcloud run services update-traffic $SERVICE --project $PROJECT --region $REGION --to-revisions=${CURRENT}=100"
if [[ "$CONFIRM" != "--yes" ]]; then
  read -r -p "Go ahead? [y/N] " answer
  [[ "$answer" == "y" || "$answer" == "Y" ]] || { echo "Nothing deployed."; exit 0; }
fi

WORK=$(mktemp -d)
trap 'rm -rf "$WORK"' EXIT
git archive --format=tar "$COMMIT" | tar -x -C "$WORK"

gcloud run deploy "$SERVICE" --source "$WORK" --project "$PROJECT" --region "$REGION" --quiet \
  --service-account "$SERVICE_ACCOUNT" \
  --allow-unauthenticated \
  --cpu 1 --memory 2Gi --no-cpu-throttling --cpu-boost \
  --min-instances 1 --max-instances 1 --concurrency 80 --timeout 300 \
  --update-env-vars "$ENV_VARS" \
  --remove-env-vars GEMINI_MODEL \
  --update-secrets "$SECRETS" \
  --update-labels "commit=${SHORT}"

URL=$(gcloud run services describe "$SERVICE" --project "$PROJECT" --region "$REGION" --format='value(status.url)')
NEW=$(gcloud run services describe "$SERVICE" --project "$PROJECT" --region "$REGION" --format='value(status.traffic[0].revisionName)')
echo "Serving now: ${NEW} (was ${CURRENT})"
curl -fsS "${URL}/api/health" | python3 -c "
import json, sys
h = json.load(sys.stdin)
ok = h.get('neo4j') and h.get('backend') == 'aga' and h.get('agaConfigured') and h.get('llm')
print('health:', {k: h.get(k) for k in ('neo4j', 'backend', 'agaConfigured', 'llm', 'model')}, 'OK' if ok else 'CHECK THIS')
sys.exit(0 if ok else 1)
"
