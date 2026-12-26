"""
Settings for the data lane, read from environment variables.

The variable names use the same COPILOT_ prefix as Brian's lane. The only
setting both lanes read is the export location, which lives in the shared
contract (EXPORT_JSONL / EXPORT_META), not here.
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field

from copilot_shared.contract import DEFAULT_PARTS, ECFR_CHAPTER, ECFR_TITLE


def _env(name: str, default: str | None = None) -> str | None:
    v = os.environ.get(name)
    return v if v not in (None, "") else default


@dataclass
class DataSettings:
    # Where the section-version database lives. The project database is PostgreSQL
    # (supervisor's recommendation); set it in .env:
    #   postgresql://copilot:<password>@localhost:5432/copilot
    # The default below is the SQLite fallback, so the CLI still works before
    # PostgreSQL is installed. Tests use in-memory SQLite unless COPILOT_TEST_DB_URL is set.
    db_url: str = field(default_factory=lambda: _env("COPILOT_DB_URL", "sqlite:///data/copilot.sqlite"))

    # Raw downloaded XML, gzip-compressed, one file per (part, date). Optional to keep.
    raw_dir: str = field(default_factory=lambda: _env("COPILOT_RAW_DIR", "data/raw"))
    keep_raw: bool = field(default_factory=lambda: _env("COPILOT_KEEP_RAW", "true").lower() == "true")

    # Sources
    ecfr_base_url: str = field(default_factory=lambda: _env("ECFR_BASE_URL", "https://www.ecfr.gov/api/versioner/v1"))
    fr_base_url: str = field(default_factory=lambda: _env("FR_BASE_URL", "https://www.federalregister.gov/api/v1"))
    fr_agency: str = field(default_factory=lambda: _env("FR_AGENCY", "consumer-financial-protection-bureau"))
    http_timeout_s: float = field(default_factory=lambda: float(_env("HTTP_TIMEOUT_S", "120")))
    user_agent: str = field(default_factory=lambda: _env("HTTP_USER_AGENT", "compliance-copilot-fyp/0.1 (university project)"))

    # Scope
    title: int = field(default_factory=lambda: int(_env("ECFR_TITLE", str(ECFR_TITLE))))
    chapter: str = field(default_factory=lambda: _env("ECFR_CHAPTER", ECFR_CHAPTER))
    parts: tuple[str, ...] = field(default_factory=lambda: tuple(
        p.strip() for p in _env("COPILOT_PARTS", ",".join(DEFAULT_PARTS)).split(",") if p.strip()))

    # Amendment linking: how far an FR effective date may be from a version's valid_from
    link_window_days: int = field(default_factory=lambda: int(_env("FR_LINK_WINDOW_DAYS", "7")))

    # Change alert delivery
    alert_slack_webhook_url: str | None = field(default_factory=lambda: _env("ALERT_SLACK_WEBHOOK_URL"))
    alert_email_recipients: tuple[str, ...] = field(default_factory=lambda: tuple(
        r.strip() for r in (_env("ALERT_EMAIL_RECIPIENTS", "") or "").split(",") if r.strip()))
    alert_smtp_host: str | None = field(default_factory=lambda: _env("ALERT_SMTP_HOST"))
    alert_smtp_port: int = field(default_factory=lambda: int(_env("ALERT_SMTP_PORT", "587")))
    alert_smtp_username: str | None = field(default_factory=lambda: _env("ALERT_SMTP_USERNAME"))
    alert_smtp_password: str | None = field(default_factory=lambda: _env("ALERT_SMTP_PASSWORD"))
    alert_smtp_from: str | None = field(default_factory=lambda: _env("ALERT_SMTP_FROM"))
    alert_smtp_use_tls: bool = field(default_factory=lambda: (_env("ALERT_SMTP_USE_TLS", "true") or "true").lower() == "true")
    alert_max_attempts: int = field(default_factory=lambda: int(_env("ALERT_MAX_ATTEMPTS", "3")))
