"""Pruebas del informe y del envio por Resend."""

from datetime import date

import pytest

from alertas.config import Settings
from alertas.http_client import HttpError
from alertas.models import Entry
from alertas.notifier import NotifierError, send_alert
from alertas.report import build_html, build_subject, build_text, group_by_source

DIA = date(2026, 8, 25)

RELEVANTE = Entry(
    source="BOIB",
    identifier="618441",
    title="Información pública del plan de gestión de la ZEC Es Freus",
    url="https://www.caib.es/eboibfront/es/2026/12319/1/slug",
    published=DIA,
    section="Sección III",
    organism="Conselleria de Medi Ambient",
    matched_keywords=["ZEC", "plan de gestión", "Es Freus"],
    procedure_keywords=["información pública"],
    matched_in=["título"],
)
SECUNDARIA = Entry(
    source="BOE",
    identifier="BOE-A-2026-1",
    title="Orden sobre la reserva marina de la Bahía de Palma",
    url="https://boe.es/uno",
    published=DIA,
    pdf_url="https://boe.es/uno.pdf",
    matched_keywords=["reserva marina"],
    matched_in=["texto"],
)


def test_agrupa_por_fuente_con_el_boe_primero() -> None:
    grupos = group_by_source([RELEVANTE, SECUNDARIA])
    assert list(grupos) == ["BOE", "BOIB"]


def test_el_asunto_resume_totales_y_plazos() -> None:
    asunto = build_subject([RELEVANTE, SECUNDARIA], DIA)
    assert "2 disposiciones" in asunto
    assert "25/08/2026" in asunto
    assert "1 con plazo abierto" in asunto


def test_el_texto_plano_incluye_titulo_enlace_y_fuente() -> None:
    cuerpo = build_text([RELEVANTE, SECUNDARIA], DIA)
    assert RELEVANTE.title in cuerpo
    assert RELEVANTE.url in cuerpo
    assert "BOE — Boletín Oficial del Estado" in cuerpo
    assert "BOIB — Butlletí Oficial de les Illes Balears" in cuerpo
    assert "https://boe.es/uno.pdf" in cuerpo


def test_el_html_escapa_el_contenido() -> None:
    peligrosa = Entry(
        source="BOE",
        identifier="x",
        title='<script>alert("xss")</script> reserva natural',
        url="https://boe.es/x?a=1&b=2",
        published=DIA,
        matched_keywords=["reserva natural"],
        matched_in=["título"],
    )
    html = build_html([peligrosa], DIA)
    assert "<script>" not in html
    assert "&lt;script&gt;" in html
    assert "a=1&amp;b=2" in html


class ClienteFalso:
    def __init__(self, respuesta=None, error=None):
        self.respuesta = respuesta or {"id": "msg-1"}
        self.error = error
        self.llamadas: list[tuple[str, dict, dict]] = []

    def post_json(self, url, payload, headers):
        self.llamadas.append((url, payload, headers))
        if self.error:
            raise self.error
        return self.respuesta


def ajustes(**extra) -> Settings:
    base = {"resend_api_key": "re_test", "mail_to": ["destino@example.com"]}
    base.update(extra)
    return Settings(**base)


def test_no_envia_nada_si_no_hay_coincidencias() -> None:
    cliente = ClienteFalso()
    assert send_alert([], DIA, ajustes(), cliente) is None
    assert cliente.llamadas == []


def test_envia_con_los_campos_que_pide_resend() -> None:
    cliente = ClienteFalso()
    identificador = send_alert([RELEVANTE], DIA, ajustes(), cliente)

    assert identificador == "msg-1"
    url, payload, headers = cliente.llamadas[0]
    assert url == "https://api.resend.com/emails"
    assert payload["to"] == ["destino@example.com"]
    assert payload["subject"].startswith("[Alerta espacios protegidos]")
    assert payload["html"] and payload["text"]
    assert headers["Authorization"] == "Bearer re_test"
    assert "Idempotency-Key" in headers


def test_error_claro_si_falta_la_api_key() -> None:
    with pytest.raises(NotifierError, match="RESEND_API_KEY"):
        send_alert([RELEVANTE], DIA, ajustes(resend_api_key=None), ClienteFalso())


def test_el_fallo_de_la_api_se_convierte_en_notifiererror() -> None:
    cliente = ClienteFalso(error=HttpError("HTTP 422: dominio no verificado"))
    with pytest.raises(NotifierError, match="dominio no verificado"):
        send_alert([RELEVANTE], DIA, ajustes(), cliente)
