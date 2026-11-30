"""Environment configuration (spec section 10)."""
from __future__ import annotations

import os
from dataclasses import dataclass, field


def _bool(name: str, default: bool = False) -> bool:
    v = os.getenv(name)
    if v is None or v == "":
        return default
    return v.strip().lower() in ("1", "true", "yes", "on")


def _int(name: str, default: int) -> int:
    v = os.getenv(name)
    try:
        return int(v) if v else default
    except ValueError:
        return default


@dataclass
class Config:
    database_url: str = field(default_factory=lambda: os.getenv("DATABASE_URL") or os.getenv("CORVUS_LOGS_DB_URL", ""))
    context_db_url: str = field(default_factory=lambda: os.getenv("CORVUS_CONTEXT_DB_URL", ""))
    context_scope: str = field(default_factory=lambda: os.getenv("CONTEXT_SCOPE", "trademark_watch"))

    uspto_odp_api_key: str = field(default_factory=lambda: os.getenv("USPTO_ODP_API_KEY", ""))
    uspto_odp_base: str = field(default_factory=lambda: os.getenv("USPTO_ODP_BASE", "https://api.uspto.gov"))
    uspto_product: str = field(default_factory=lambda: os.getenv("USPTO_DAILY_PRODUCT", "TRTDXFAP"))
    uspto_backfill_days: int = field(default_factory=lambda: _int("USPTO_BACKFILL_DAYS", 14))
    # TSDR status API key. The ODP key is tried if a separate TSDR key is not set.
    uspto_tsdr_api_key: str = field(default_factory=lambda: os.getenv("USPTO_TSDR_API_KEY") or os.getenv("USPTO_ODP_API_KEY", ""))
    uspto_tsdr_base: str = field(default_factory=lambda: os.getenv("USPTO_TSDR_BASE", "https://tsdrapi.uspto.gov"))

    search_provider: str = field(default_factory=lambda: os.getenv("SEARCH_PROVIDER", "brave"))
    search_api_key: str = field(default_factory=lambda: os.getenv("SEARCH_API_KEY", ""))
    search_max_queries: int = field(default_factory=lambda: _int("SEARCH_MAX_QUERIES", 60))
    search_results_per_query: int = field(default_factory=lambda: _int("SEARCH_RESULTS_PER_QUERY", 20))

    anthropic_api_key: str = field(default_factory=lambda: os.getenv("ANTHROPIC_API_KEY", ""))
    triage_model: str = field(default_factory=lambda: os.getenv("TRIAGE_MODEL", "claude-opus-5-5"))
    triage_effort: str = field(default_factory=lambda: os.getenv("TRIAGE_EFFORT", "medium"))
    triage_fallbacks: bool = field(default_factory=lambda: _bool("TRIAGE_FALLBACKS", True))
    triage_max_per_run: int = field(default_factory=lambda: _int("TRIAGE_MAX_PER_RUN", 200))

    alert_email_to: str = field(default_factory=lambda: os.getenv("ALERT_EMAIL_TO") or os.getenv("RECIPIENT_EMAIL", "scott@corvussolutions.co"))
    gmail_token_json: str = field(default_factory=lambda: os.getenv("TOKEN_JSON", ""))

    dry_run: bool = field(default_factory=lambda: _bool("DRY_RUN", False))
    # Force (true) or suppress (false) baseline mode; unset = auto (first run per source is baseline).
    baseline_override: str = field(default_factory=lambda: os.getenv("BASELINE", "").strip().lower())

    def require(self, *names: str) -> None:
        missing = [n for n in names if not getattr(self, n)]
        if missing:
            raise RuntimeError("Missing required config: " + ", ".join(n.upper() for n in missing))
