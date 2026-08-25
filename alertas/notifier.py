"""Envio del informe por correo mediante la API de Resend."""

from __future__ import annotations

import logging
from datetime import date

from alertas.config import RESEND_ENDPOINT, Settings
from alertas.http_client import HttpClient, HttpError
from alertas.models import Entry
from alertas.report import build_html, build_subject, build_text

LOGGER = logging.getLogger(__name__)


class NotifierError(Exception):
    """No se ha podido enviar el correo."""


def send_alert(
    entries: list[Entry],
    day: date,
    settings: Settings,
    client: HttpClient,
) -> str | None:
    """Envia el correo con las coincidencias. Devuelve el id del envio en Resend."""
    if not entries:
        LOGGER.info("Sin coincidencias para %s: no se envia correo", day.isoformat())
        return None
    if not settings.resend_api_key:
        raise NotifierError(
            "Falta RESEND_API_KEY. Copia .env.example a .env y pon tu clave de Resend."
        )
    if not settings.mail_to:
        raise NotifierError("No hay destinatarios configurados (ALERT_TO).")

    payload = {
        "from": settings.mail_from,
        "to": settings.mail_to,
        "subject": build_subject(entries, day),
        "html": build_html(entries, day),
        "text": build_text(entries, day),
    }
    if settings.reply_to:
        payload["reply_to"] = settings.reply_to

    headers = {
        "Authorization": f"Bearer {settings.resend_api_key}",
        "Content-Type": "application/json",
        # Evita duplicados si el cron se dispara dos veces el mismo dia.
        "Idempotency-Key": f"alerta-boe-boib-{day.isoformat()}-{len(entries)}",
    }

    try:
        response = client.post_json(RESEND_ENDPOINT, payload, headers)
    except HttpError as exc:
        raise NotifierError(str(exc)) from exc

    message_id = response.get("id")
    LOGGER.info(
        "Correo enviado a %s con %s coincidencia(s) (id=%s)",
        ", ".join(settings.mail_to), len(entries), message_id,
    )
    return message_id
