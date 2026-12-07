import os
from dataclasses import dataclass, field
from pathlib import Path

from dotenv import load_dotenv

os.environ.setdefault("LOKY_MAX_CPU_COUNT", str(os.cpu_count() or 4))


def _env(name: str, default: str | None = None) -> str | None:
    value = os.getenv(name)
    return value if value not in (None, "") else default


def _float(name: str, default: float) -> float:
    return float(_env(name, str(default)))


def _int(name: str, default: int) -> int:
    return int(_env(name, str(default)))


def _bool(name: str, default: bool) -> bool:
    return str(_env(name, str(default))).lower() in ("1", "true", "yes", "on")


# Every performance is capped at this length; the observation time sits right after it,
# so elapsed time = OBSERVATION_TIME - t aligns all melodies by their first note.
MAX_DURATION_MS = 20000
# A Performance has between MIN_NOTES and MAX_NOTES notes (at ten taps a second, 20 s is about 200).
MIN_NOTES = 3
MAX_NOTES = 400
MAX_NAME_LENGTH = 24
MIN_NAME_LENGTH = 2
NOTE_CODES = range(8)
OBSERVATION_TIME = MAX_DURATION_MS + 1


def _default_web_dist() -> str | None:
    """WEB_DIST, or the repo's `web/dist` when it has been built, so a local run serves the front too."""
    configured = _env("WEB_DIST")
    if configured:
        return configured
    built = Path(__file__).resolve().parents[2] / "web" / "dist"
    return str(built) if (built / "index.html").is_file() else None


@dataclass(frozen=True)
class FastPathParams:
    embedding_dimension: int
    num_time_anchors: int
    lookback_horizon: int
    smoothing_rate: float
    smoothing_window: int
    decay_rate: float
    random_seed: int


@dataclass(frozen=True)
class Settings:
    neo4j_uri: str = field(default_factory=lambda: _env("NEO4J_URI", "bolt://localhost:7687"))
    neo4j_user: str = field(default_factory=lambda: _env("NEO4J_USER", "neo4j"))
    neo4j_password: str | None = field(default_factory=lambda: _env("NEO4J_PASSWORD"))
    neo4j_database: str | None = field(default_factory=lambda: _env("NEO4J_DATABASE"))

    # The front is served by this same server, so a browser needs no CORS permission. Only a dev server on another
    # port (Vite) needs one, and it is listed here explicitly; the default allows no other origin.
    cors_origins: tuple[str, ...] = field(
        default_factory=lambda: tuple(o.strip().rstrip("/") for o in (_env("CORS_ORIGINS", "") or "").split(",") if o.strip())
    )
    # The compiled front (Vite's `dist`) that this server serves at "/". None: serve only the API.
    web_dist: str | None = field(default_factory=lambda: _default_web_dist())
    # Per client IP and per minute. A whole room often shares one Wi-Fi address (and every phone polls for its
    # result every 3 s), so these are blunt limits against a flood, not a per-person quota.
    rate_limit_writes_per_min: int = field(default_factory=lambda: _int("RATE_LIMIT_WRITES_PER_MIN", 300))
    rate_limit_reads_per_min: int = field(default_factory=lambda: _int("RATE_LIMIT_READS_PER_MIN", 3000))
    # On for Cloud Run only: its front end appends the caller's address as the LAST X-Forwarded-For entry, while the
    # entries before it are whatever the caller sent. Anywhere else the header is the caller's to forge.
    trust_forwarded_for: bool = field(default_factory=lambda: _bool("TRUST_FORWARDED_FOR", False))
    # /docs and /openapi.json map every route for whoever looks; off unless asked for (local development).
    api_docs: bool = field(default_factory=lambda: _bool("API_DOCS", False))
    max_performances_per_event: int = field(default_factory=lambda: _int("MAX_PERFORMANCES_PER_EVENT", 300))
    # Events that may be created in any rolling 24 hours, all Presenters together.
    max_events_per_day: int = field(default_factory=lambda: _int("MAX_EVENTS_PER_DAY", 10))
    # Calls to the language model per Event, for good. Past it the texts are the rule-based ones.
    max_llm_calls_per_event: int = field(default_factory=lambda: _int("MAX_LLM_CALLS_PER_EVENT", 200))
    # An Event nobody touched for this long is deleted (lazily, when somebody creates a new Event).
    event_retention_days: int = field(default_factory=lambda: _int("EVENT_RETENTION_DAYS", 90))
    # One cleanup deletes at most this many Events, in transactions of this many nodes, so creating an Event stays quick.
    purge_max_events: int = field(default_factory=lambda: _int("PURGE_MAX_EVENTS", 5))
    purge_batch_size: int = field(default_factory=lambda: _int("PURGE_BATCH_SIZE", 2000))

    backend: str = field(default_factory=lambda: _env("FASTPATH_BACKEND", "aga"))
    # Never fall back silently to the NumPy simulation: a failed AGA session must show its real error.

    aura_client_id: str | None = field(default_factory=lambda: _env("AURA_CLIENT_ID"))
    aura_client_secret: str | None = field(default_factory=lambda: _env("AURA_CLIENT_SECRET"))
    aura_project_id: str | None = field(default_factory=lambda: _env("AURA_PROJECT_ID"))
    # Aura writes it as AURA_INSTANCEID in the credentials file, so both spellings work.
    aura_instance_id: str | None = field(default_factory=lambda: _env("AURA_INSTANCE_ID") or _env("AURA_INSTANCEID"))
    # One AGA session per Event, named "<session_name>-<event id>". `session_name` is also the prefix that
    # tells our sessions apart from anyone else's in the same Aura project.
    session_name: str = field(default_factory=lambda: _env("GDS_SESSION_NAME", "fastpath-music"))
    session_memory: str = field(default_factory=lambda: _env("GDS_SESSION_MEMORY", "2GB"))
    # Aura bills a session while it lives (10-minute minimum). The Pro ceiling is 7 days, Free 30 minutes:
    # 30 minutes fits both and covers a rehearsal; an Event that needs longer simply recreates it.
    session_ttl_minutes: int = field(default_factory=lambda: _int("GDS_SESSION_TTL_MIN", 30))
    # An AGA session lives at most this long, however busy it is (the idle limit is GDS_SESSION_TTL_MIN).
    aga_max_total_minutes: int = field(default_factory=lambda: _int("AGA_MAX_TOTAL_MINUTES", 240))
    # How often the server looks for sessions past their idle or total time.
    aga_sweep_seconds: int = field(default_factory=lambda: _int("AGA_SWEEP_SECONDS", 60))
    # Most sessions alive at once across all Events (each one costs money by the minute).
    max_aga_sessions: int = field(default_factory=lambda: _int("MAX_AGA_SESSIONS", 3))
    # VPNs like Cloudflare WARP can take ~45 s to open the first Arrow (gRPC) connection to the session.
    arrow_call_timeout: int = field(default_factory=lambda: _int("GDS_ARROW_TIMEOUT_S", 180))

    # Which language-model adapter answers (see ai.py) and how long one call may take before the fallback text is used.
    ai_provider: str = field(default_factory=lambda: _env("AI_PROVIDER", "openai"))
    ai_timeout_seconds: int = field(default_factory=lambda: _int("AI_TIMEOUT_SECONDS", 20))
    # Gemini on Vertex AI. No API key exists here: the call is authenticated by the service account the server runs as.
    gcp_project: str | None = field(default_factory=lambda: _env("GOOGLE_CLOUD_PROJECT"))
    gemini_location: str = field(default_factory=lambda: _env("GEMINI_LOCATION", "global"))
    # gemini-2.5-flash was retired on Vertex AI on 2026-10-20 (404 on `global`).
    gemini_model: str = field(default_factory=lambda: _env("GEMINI_MODEL", "gemini-3.8-flash"))
    # Gemini 3.x thinks at MEDIUM by default; LOW keeps a two-call question on the Stage near 5 s.
    gemini_thinking_level: str = field(default_factory=lambda: _env("GEMINI_THINKING_LEVEL", "LOW"))
    openai_api_key: str | None = field(default_factory=lambda: _env("OPENAI_API_KEY"))
    openai_model: str = field(default_factory=lambda: _env("OPENAI_MODEL", "gpt-4.1-mini"))
    openai_base_url: str | None = field(default_factory=lambda: _env("OPENAI_BASE_URL"))

    knn_candidates: int = field(default_factory=lambda: _int("KNN_CANDIDATES", 10))
    knn_top_k: int = field(default_factory=lambda: _int("KNN_TOP_K", 5))
    cosine_weight: float = field(default_factory=lambda: _float("COSINE_WEIGHT", 0.6))
    # Score cut-offs for the verdict shown in the Duel (score = weighted cosine + euclidean, 0..1).
    # By default they are calibrated on the KNN output of the current run (see pipeline.score_thresholds);
    # set the env vars to pin fixed values instead. The numbers below are also the fallback before a run.
    score_very_similar: float | None = field(default_factory=lambda: _float("SCORE_VERY_SIMILAR", 0.80) if _env("SCORE_VERY_SIMILAR") else None)
    score_similar: float | None = field(default_factory=lambda: _float("SCORE_SIMILAR", 0.65) if _env("SCORE_SIMILAR") else None)
    score_weak: float | None = field(default_factory=lambda: _float("SCORE_WEAK", 0.50) if _env("SCORE_WEAK") else None)
    # Band below "similar" that still counts as "slightly similar" when calibrating from the KNN.
    score_weak_band: float = field(default_factory=lambda: _float("SCORE_WEAK_BAND", 0.15))

    def fastpath(self, mode: str) -> FastPathParams:
        if mode == "full":
            anchors = _int("FP_TIME_ANCHORS", 20)
            horizon = _int("FP_LOOKBACK_HORIZON", OBSERVATION_TIME)
            spacing = horizon / max(anchors - 1, 1)
            window = _int("FP_SMOOTHING_WINDOW", 1)
            rate = _float("FP_SMOOTHING_RATE", round(1.0 / spacing, 6))
        else:
            # "Notes only" = a single time anchor, so the embedding ignores when each note was played. Aura Graph
            # Analytics rejects a smoothing rate without a window, hence the explicit 0 and 0.0.
            anchors, horizon, window, rate = 1, OBSERVATION_TIME, 0, 0.0
        return FastPathParams(
            embedding_dimension=_int("FP_DIMENSION", 64),
            num_time_anchors=anchors,
            lookback_horizon=horizon,
            smoothing_rate=rate,
            smoothing_window=window,
            decay_rate=_float("FP_DECAY_RATE", 0.0),
            random_seed=_int("FP_RANDOM_SEED", 42),
        )


def load_settings() -> Settings:
    """Reads server/.env and the process environment. Called once at startup, never at import."""
    load_dotenv(Path(__file__).resolve().parent.parent / ".env")
    return Settings()


_current: Settings | None = None


def configure(value: Settings | None) -> None:
    """Injects the settings every module sees through `settings`. Pass None to forget them (tests)."""
    global _current
    _current = value


class _SettingsProxy:
    """`settings.x` resolves against whatever was injected with `configure()`.

    Nothing is read from the environment when a module is imported. Command-line scripts that import
    `app.graph` without starting the API get the environment loaded on first use.
    """

    def __getattr__(self, name: str):
        global _current
        if _current is None:
            _current = load_settings()
        return getattr(_current, name)


settings = _SettingsProxy()


DEFAULT_THRESHOLDS = {"very": 0.80, "similar": 0.65, "weak": 0.50}


VERDICT_LABELS = {
    "pt": {"very": "muito parecidas", "similar": "parecidas", "weak": "levemente parecidas", "different": "diferentes"},
    "en": {"very": "very similar", "similar": "similar", "weak": "slightly similar", "different": "different"},
}


def verdict(score: float, thresholds: dict | None = None, reference: dict | None = None, lang: str = "pt") -> dict:
    """Classify a pair score into a human-readable verdict shared by the API and the LLM prompt."""
    th = thresholds or DEFAULT_THRESHOLDS
    if score >= th["very"]:
        level = "very"
    elif score >= th["similar"]:
        level = "similar"
    elif score >= th["weak"]:
        level = "weak"
    else:
        level = "different"
    return {
        "level": level,
        "label": VERDICT_LABELS.get(lang, VERDICT_LABELS["pt"])[level],
        "similar": level in ("very", "similar"),
        "thresholds": {k: round(float(th[k]), 2) for k in ("very", "similar", "weak")},
        "reference": reference or {},
    }

MODES = ("full", "notes")
MODE_LABELS = {
    "pt": {"full": "notas + tempo", "notes": "só notas"},
    "en": {"full": "notes + time", "notes": "notes only"},
}
