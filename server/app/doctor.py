"""`doctor`: says, in plain words, whether the demo is ready for an Event.

    uv run --project server python scripts/doctor.py [--skip-fastpath]

It probes the real thing. `FeatureNotEnabledError` only shows up on the first FastPath call, so the doctor makes
one: it opens a real AGA session, runs FastPath and KNN on a few throwaway melodies, and ends the session.
That costs a little (Aura bills a session by the minute, with a 10-minute minimum): `--skip-fastpath` leaves it out.

Each check gives a status and, when it is not OK, what to do. The output never carries a password, a secret, a key or
the address of an instance: messages are written from fixed texts, and a last pass hides any configured secret that
still got in. It is a manual command; CI never runs it.
"""

from __future__ import annotations

import logging
import os
import socket
import ssl
import sys
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

Status = Literal["ok", "warn", "fail", "skip"]
LABELS = {"ok": "  OK   ", "warn": " AVISO ", "fail": " FALHA ", "skip": " PULOU "}

# Fixed, probe-only Event code (no 0, 1, I, L or O): it exists only while the FastPath probe runs.
PROBE_EVENT = "DRXPRBE2"
AURA_API_HOST = "api.neo4j.io"

# What to do for each way an AGA call can fail (the keys `aga_sessions.error_key` returns).
AGA_TODO = {
    "i18n:aura_not_configured": "Preencha AURA_CLIENT_ID, AURA_CLIENT_SECRET e AURA_PROJECT_ID (credenciais da API da Aura, no Console da Aura).",
    "i18n:aura_instance_missing": "Preencha AURA_INSTANCE_ID (ou AURA_INSTANCEID) com o id da instância Aura Pro, o mesmo do banco que o servidor usa.",
    "i18n:aura_credentials_invalid": "A Aura recusou o client id/secret (401/403). Gere outras credenciais de API no Console da Aura e confira o project id.",
    "i18n:aura_rate_limited": "A API da Aura limitou as chamadas (429). Espere um minuto e rode de novo.",
    "i18n:aura_api_error": "A API da Aura respondeu com erro. Veja se a instância existe e está ativa no Console da Aura.",
    "i18n:aga_feature_not_enabled": "Esta instância não tem Aura Graph Analytics / FastPath ligado. Confirme no Console da Aura que é uma Pro com o recurso.",
    "i18n:aga_session_failed": "A sessão AGA falhou ao subir. Apague as sessões `fastpath-music-*` no Console da Aura e tente de novo.",
    "i18n:aga_parameter_rejected": "A AGA recusou um parâmetro do FastPath. É um erro nosso: abra o ticket com a data e a versão do cliente.",
    "i18n:aga_job_aborted": "A AGA abortou o trabalho. Rode de novo; se repetir, veja a sessão no Console da Aura.",
    "i18n:aga_unreachable": "Não foi possível falar com a sessão AGA (Arrow/gRPC). Uma VPN ou proxy pode estar bloqueando; tente sem ela.",
    "i18n:aga_client_outdated": "O cliente graphdatascience está velho para esta sessão. Rode `uv sync` no `server/`.",
    "i18n:aga_session_expired": "A sessão AGA expirou no meio. Rode de novo.",
    "i18n:aga_delete_timeout": "Uma sessão apagada não saiu da lista da Aura. Espere uns minutos ou apague no Console da Aura.",
    "i18n:aga_limit_reached": "Já há sessões AGA demais vivas (MAX_AGA_SESSIONS). Encerre alguma ou aumente o limite.",
    "i18n:aga_unknown": "Erro inesperado na AGA. Rode de novo; se repetir, veja os logs do servidor.",
}


@dataclass
class Result:
    name: str
    status: Status
    detail: str
    todo: str | None = None


# --- the checks ------------------------------------------------------------------------------------------


def _settings():
    from .config import settings

    return settings


def check_config() -> Result:
    s = _settings()
    if s.backend != "aga":
        return Result(
            "Configuração", "warn",
            "FASTPATH_BACKEND=local: a demo usa o FastPath simulado em NumPy (o palco avisa 'simulação').",
            "Para o FastPath de verdade, deixe FASTPATH_BACKEND=aga (o padrão). As checagens da Aura abaixo ficam de fora.",
        )
    missing = [
        name for name, value in (
            ("AURA_CLIENT_ID", s.aura_client_id), ("AURA_CLIENT_SECRET", s.aura_client_secret),
            ("AURA_PROJECT_ID", s.aura_project_id), ("AURA_INSTANCE_ID", s.aura_instance_id),
        ) if not value
    ]
    if missing:
        return Result("Configuração", "fail", "Faltam variáveis: " + ", ".join(missing) + ".", AGA_TODO["i18n:aura_not_configured"])
    return Result("Configuração", "ok", "FastPath de verdade (AGA); credenciais e id da instância preenchidos.")


def default_tls_probe(host: str, cafile: str | None) -> None:
    """Opens a TLS connection to `host` verifying its certificate against `cafile` (or the system store). Raises on failure."""
    context = ssl.create_default_context(cafile=cafile)
    with socket.create_connection((host, 443), timeout=10) as raw, context.wrap_socket(raw, server_hostname=host):
        pass


def check_certificates(probe: Callable[[str, str | None], None] = default_tls_probe) -> Result:
    import certifi

    bundle = certifi.where()
    if not Path(bundle).is_file():
        return Result("Certificados (CA)", "fail", "O pacote de CA do certifi não está no disco.", "Rode `uv sync` no `server/` para reinstalar o certifi.")
    try:
        probe(AURA_API_HOST, bundle)
    except Exception:
        return Result(
            "Certificados (CA)", "fail",
            "Mesmo com o pacote do certifi, a conexão segura com a API da Aura não validou.",
            "Confira a internet, a data do computador e se uma VPN/proxy troca certificados (WARP, antivírus).",
        )
    try:
        probe(AURA_API_HOST, None)
    except Exception:
        return Result(
            "Certificados (CA)", "warn",
            "O certifi valida, mas o armazém do sistema (o que o driver do banco usa) não.",
            "Antes de rodar, aponte para o pacote do certifi: export SSL_CERT_FILE=$(python -c \"import certifi;print(certifi.where())\")",
        )
    return Result("Certificados (CA)", "ok", "O pacote do certifi e o do sistema validam a conexão segura com a Aura.")


def check_aura_api() -> Result:
    from . import aga_sessions

    if not aga_sessions.sessions.configured:
        return Result("API da Aura", "fail", "Sem credenciais da API da Aura.", AGA_TODO["i18n:aura_not_configured"])
    try:
        inventory = aga_sessions.sessions.inventory()
    except Exception as exc:
        key = aga_sessions.error_key(exc)
        return Result("API da Aura", "fail", "A Aura não aceitou a consulta de sessões.", AGA_TODO.get(key, AGA_TODO["i18n:aga_unknown"]))
    return Result(
        "API da Aura", "ok",
        f"Credenciais aceitas. {len(inventory['ours'])} sessão(ões) nossa(s) viva(s) e {inventory['others']} de outros usos no projeto.",
    )


def _database_problem(exc: BaseException) -> tuple[str, str]:
    from neo4j.exceptions import AuthError, ClientError, ServiceUnavailable

    text = str(exc).lower()
    if "certificate" in text or "ssl" in text:
        return (
            "O banco recusou a conexão segura (certificado não confiado).",
            "export SSL_CERT_FILE=$(python -c \"import certifi;print(certifi.where())\") e rode de novo.",
        )
    if isinstance(exc, AuthError):
        return "O banco recusou o usuário ou a senha.", "Confira NEO4J_USER e NEO4J_PASSWORD (a senha da instância Pro, não a da conta Aura)."
    if isinstance(exc, ClientError) and "databasenotfound" in getattr(exc, "code", "").lower().replace(".", ""):
        return "O database configurado não existe nesta instância.", "Confira NEO4J_DATABASE (na Aura Pro costuma ser `neo4j`)."
    if isinstance(exc, ServiceUnavailable):
        return (
            "Não foi possível abrir conexão com o banco.",
            "Confira NEO4J_URI (neo4j+s://...), se a instância está ativa (não pausada) e a internet. Se a checagem de "
            "certificados acima deu aviso, o motivo costuma ser ele: export SSL_CERT_FILE=$(python -c \"import certifi;print(certifi.where())\")",
        )
    return "O banco respondeu com erro.", "Veja os logs do servidor e confira NEO4J_URI, NEO4J_USER, NEO4J_PASSWORD e NEO4J_DATABASE."


def check_database() -> Result:
    from . import graph

    s = _settings()
    try:
        graph.driver().verify_connectivity()  # fails fast; a query would retry for half a minute
        graph.run("RETURN 1")
        who = graph.run("SHOW CURRENT USER YIELD user RETURN user")[0]["user"]
        name = graph.run("CALL db.info() YIELD name RETURN name")[0]["name"]
    except Exception as exc:
        detail, todo = _database_problem(exc)
        return Result("Banco (Neo4j)", "fail", detail, todo)
    if s.neo4j_database and name != s.neo4j_database:
        return Result("Banco (Neo4j)", "fail", f"O servidor respondeu pelo database `{name}`, não por `{s.neo4j_database}`.", "Confira NEO4J_DATABASE.")
    schema = graph.run("SHOW CONSTRAINTS YIELD name RETURN collect(name) AS names")[0]["names"]
    if "event_id" not in schema:
        return Result(
            "Banco (Neo4j)", "warn", f"Conectado como `{who}` no database `{name}`, mas o esquema do FastPath Music ainda não existe.",
            "Suba o servidor uma vez (`uvicorn app.main:create_app --factory`): ele cria as restrições.",
        )
    return Result("Banco (Neo4j)", "ok", f"Conectado como `{who}` no database `{name}`; o esquema está criado.")


def check_session_limits() -> Result:
    from . import aga_sessions

    s = _settings()
    limits = (
        f"TTL ocioso {s.session_ttl_minutes} min, tempo total {s.aga_max_total_minutes} min, "
        f"teto de {s.max_aga_sessions} sessões AGA ao mesmo tempo ({s.session_memory} cada)."
    )
    try:
        inventory = aga_sessions.sessions.inventory()
    except Exception:
        return Result("Limites das sessões AGA", "warn", limits + " Não consegui contar as vivas.", "Veja a checagem da API da Aura.")
    alive = [i for i in inventory["ours"] if i["status"] not in ("deleted", "deleting", "failed")]
    if len(alive) >= s.max_aga_sessions:
        return Result(
            "Limites das sessões AGA", "fail", f"{limits} Já há {len(alive)} viva(s): nenhum Event novo consegue rodar.",
            "Encerre as sessões `fastpath-music-*` que sobraram (Console da Aura) ou aumente MAX_AGA_SESSIONS.",
        )
    ttls = sorted({str(i["ttl"]) for i in alive if i["ttl"]})
    extra = f" TTL visto nas vivas: {', '.join(ttls)}." if ttls else ""
    return Result("Limites das sessões AGA", "ok", f"{limits} Hoje há {len(alive)} viva(s).{extra}")


def check_fastpath(progress: Callable[[str], None] = lambda _: None) -> Result:
    """One real FastPath + KNN call on a few throwaway melodies, in a real AGA session that is released afterwards."""
    import hashlib

    from . import aga_sessions, fastpath_aga, graph

    s = _settings()
    scope = graph.EventScope(PROBE_EVENT)
    try:
        if scope.get() is not None:
            return Result("FastPath de verdade", "fail", "O código de sonda já existe no banco.", f"Apague o Event {PROBE_EVENT} (ele é só da sonda).")
    except Exception:
        return Result("FastPath de verdade", "skip", "Sem banco, não há como montar a sonda.", "Resolva a checagem do banco primeiro.")
    created = False
    started = time.monotonic()
    try:
        created = scope.create("doctor", hashlib.sha256(PROBE_EVENT.encode()).hexdigest())
        for index in range(6):
            notes = [{"t": float(i * (110 + index * 35)), "code": (i * (index + 2)) % 8} for i in range(8)]
            scope.add_performance(f"sonda-{index}", notes)
        progress("abrindo a sessão AGA (leva de 1 a 2 min)")
        gds = aga_sessions.sessions.get_or_create(PROBE_EVENT)
        progress("sessão aberta; rodando FastPath e KNN")
        embeddings, knn = fastpath_aga.run(gds, PROBE_EVENT, scope.node_id_map(), s.knn_candidates, lambda step: progress(f"etapa {step}"))
    except Exception as exc:
        key = aga_sessions.error_key(exc)
        return Result("FastPath de verdade", "fail", "A chamada de FastPath não funcionou.", AGA_TODO.get(key, AGA_TODO["i18n:aga_unknown"]))
    finally:
        _clean_probe(scope, created)
    dimension = s.fastpath("full").embedding_dimension
    some = next(iter(embeddings.values()), None)
    if len(embeddings) != 6 or some is None or len(some["full"]) != dimension or not all(knn.values()):
        return Result("FastPath de verdade", "fail", "O FastPath respondeu, mas com um resultado que não bate (vetores ou vizinhos faltando).", AGA_TODO["i18n:aga_unknown"])
    return Result(
        "FastPath de verdade", "ok",
        f"FastPath e KNN rodaram numa sessão AGA real em {time.monotonic() - started:.0f} s ({len(embeddings)} melodias, vetores de {dimension} números). A sessão foi encerrada.",
    )


def _clean_probe(scope, created: bool) -> None:
    """Ends the probe's session and deletes its data, whatever happened. Never raises."""
    from . import aga_sessions

    try:
        if aga_sessions.sessions.configured and not aga_sessions.sessions.release(PROBE_EVENT):
            logging.getLogger(__name__).warning("The doctor's AGA session may still exist; check the Aura Console")
    except Exception:
        pass
    if created:
        try:
            scope.purge(2000)
        except Exception:
            pass


def check_ai() -> Result:
    from . import ai

    s = _settings()
    provider = s.ai_provider
    if provider == "none" or not ai.enabled():
        extra = ""
        if provider == "gemini" and s.gcp_project and any(os.environ.get(k) for k in ai.FORBIDDEN_KEYS):
            return Result("Modelo de linguagem", "fail", "O Gemini se desligou porque há uma chave de API no ambiente.", "Apague GOOGLE_API_KEY / GEMINI_API_KEY: o Gemini entra só pela conta de serviço.")
        if provider == "gemini":
            extra = " Falta GOOGLE_CLOUD_PROJECT."
        if provider == "openai":
            extra = " Falta OPENAI_API_KEY."
        return Result("Modelo de linguagem", "warn", f"Desligado (provedor `{provider}`).{extra} A demo usa os textos de reserva.", "Se quiser textos do modelo, configure o provedor (README, camada de IA).")
    started = time.monotonic()
    answer = ai.complete_json('Responda só com o JSON {"ok": true}.', '{"ping": 1}', 0.0)
    elapsed = time.monotonic() - started
    if answer is None:
        return Result(
            "Modelo de linguagem", "fail",
            f"O provedor `{provider}` não respondeu em {s.ai_timeout_seconds} s (ou respondeu com erro). Os textos de reserva funcionariam.",
            "Confira a chave (openai) ou o projeto, a região, o modelo e o papel da conta de serviço (gemini). O motivo está nos logs do servidor.",
        )
    return Result("Modelo de linguagem", "ok", f"O provedor `{provider}` respondeu em {elapsed:.1f} s (limite de {s.ai_timeout_seconds} s).")


# --- running and showing ---------------------------------------------------------------------------------


def secrets() -> list[str]:
    """Configured values that must never reach the screen."""
    s = _settings()
    values = [
        s.neo4j_password, s.neo4j_uri, s.aura_client_id, s.aura_client_secret, s.aura_project_id,
        s.aura_instance_id, s.openai_api_key, s.openai_base_url, s.gcp_project,
    ]
    hosts = [part for part in (s.neo4j_uri or "").replace("://", "/").split("/")[1:2] if part]
    return [v for v in [*values, *hosts] if v and len(v) >= 4 and v not in ("neo4j", "password")]


def scrub(text: str) -> str:
    for value in sorted(set(secrets()), key=len, reverse=True):
        text = text.replace(value, "***")
    return text


def run_all(*, fastpath: bool = True, progress: Callable[[str], None] = lambda _: None,
            tls_probe: Callable[[str, str | None], None] = default_tls_probe) -> list[Result]:
    s = _settings()
    results = [check_config()]
    real = s.backend == "aga"
    results.append(check_certificates(tls_probe))
    if real:
        results.append(check_aura_api())
    results.append(check_database())
    if real:
        results.append(check_session_limits())
        if not fastpath:
            results.append(Result("FastPath de verdade", "skip", "Pulado por --skip-fastpath.", "Rode sem a opção antes de um Event: só esta sonda pega FeatureNotEnabledError."))
        elif any(r.status == "fail" for r in results):
            results.append(Result("FastPath de verdade", "skip", "Não rodei a sonda porque uma checagem acima falhou.", "Resolva as falhas e rode de novo."))
        else:
            results.append(check_fastpath(progress))
    results.append(check_ai())
    return results


def render(results: list[Result]) -> str:
    lines = []
    for r in results:
        lines.append(f"[{LABELS[r.status]}] {r.name}: {r.detail}")
        if r.todo and r.status != "ok":
            lines.append(f"            o que fazer: {r.todo}")
    failed = [r.name for r in results if r.status == "fail"]
    warned = [r.name for r in results if r.status == "warn"]
    lines.append("")
    if failed:
        lines.append(f"NÃO está pronta: {len(failed)} falha(s) ({', '.join(failed)}).")
    elif warned:
        lines.append(f"Pronta, com {len(warned)} aviso(s) ({', '.join(warned)}).")
    else:
        lines.append("Pronta: tudo respondeu como esperado.")
    return scrub("\n".join(lines))


def exit_code(results: list[Result]) -> int:
    return 1 if any(r.status == "fail" for r in results) else 0


def main(argv: list[str] | None = None, *, out: Callable[[str], None] = print, config=None) -> int:
    """`config` is for tests; the command reads server/.env and the environment."""
    from .config import configure, load_settings

    args = sys.argv[1:] if argv is None else argv
    if any(a in ("-h", "--help") for a in args):
        out(__doc__ or "")
        return 0
    configure(config if config is not None else load_settings())
    logging.getLogger("neo4j").setLevel(logging.CRITICAL)  # the driver's retry chatter says nothing the doctor does not
    out("FastPath Music doctor. Cada checagem fala com o serviço de verdade.")
    if "--skip-fastpath" not in args and _settings().backend == "aga":
        out("A sonda de FastPath abre uma sessão AGA real e a encerra (a Aura cobra no mínimo 10 minutos de sessão).")
    out("")
    results = run_all(fastpath="--skip-fastpath" not in args, progress=lambda m: out(scrub(f"  ... {m}")))
    out(render(results))
    return exit_code(results)
