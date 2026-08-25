"""Carga de configuracion desde el entorno y desde el fichero .env."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

from dotenv import load_dotenv

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_KEYWORDS_FILE = PROJECT_ROOT / "keywords.txt"
DEFAULT_LOG_FILE = PROJECT_ROOT / "alertas.log"

RESEND_ENDPOINT = "https://api.resend.com/emails"
DEFAULT_FROM = "Alertas BOE/BOIB <onboarding@resend.dev>"
DEFAULT_TO = "nusaque@gmail.com"


def load_env(env_file: Path | None = None) -> None:
    """Carga el .env del proyecto sin pisar variables ya presentes en el entorno."""
    path = env_file or (PROJECT_ROOT / ".env")
    if path.is_file():
        load_dotenv(path, override=False)


def _as_bool(value: str | None, default: bool = False) -> bool:
    if value is None or value.strip() == "":
        return default
    return value.strip().lower() in {"1", "true", "yes", "y", "si", "sí", "on"}


def _as_list(value: str | None, default: list[str]) -> list[str]:
    if not value:
        return list(default)
    items = [chunk.strip() for chunk in value.replace(";", ",").split(",")]
    return [item for item in items if item] or list(default)


@dataclass
class Settings:
    """Configuracion efectiva de una ejecucion."""

    resend_api_key: str | None = None
    mail_from: str = DEFAULT_FROM
    mail_to: list[str] = field(default_factory=lambda: [DEFAULT_TO])
    reply_to: str | None = None
    boe_full_text: bool = False
    boib_langs: list[str] = field(default_factory=lambda: ["es", "ca"])
    keywords_file: Path = DEFAULT_KEYWORDS_FILE
    log_file: Path = DEFAULT_LOG_FILE

    @classmethod
    def from_env(cls) -> "Settings":
        log_file = os.getenv("ALERTAS_LOG")
        keywords_file = os.getenv("ALERTAS_KEYWORDS")
        return cls(
            resend_api_key=(os.getenv("RESEND_API_KEY") or "").strip() or None,
            mail_from=(os.getenv("RESEND_FROM") or "").strip() or DEFAULT_FROM,
            mail_to=_as_list(os.getenv("ALERT_TO"), [DEFAULT_TO]),
            reply_to=(os.getenv("ALERT_REPLY_TO") or "").strip() or None,
            boe_full_text=_as_bool(os.getenv("BOE_FULL_TEXT"), False),
            boib_langs=_as_list(os.getenv("BOIB_LANGS"), ["es", "ca"]),
            keywords_file=Path(keywords_file) if keywords_file else DEFAULT_KEYWORDS_FILE,
            log_file=Path(log_file) if log_file else DEFAULT_LOG_FILE,
        )
