"""Pruebas del parseo del sumario del BOE."""

from datetime import date
from pathlib import Path

import pytest

from alertas.matching import Matcher, load_keywords
from alertas.sources import boe

KEYWORDS_FILE = Path(__file__).resolve().parent.parent / "keywords.txt"

SUMARIO = {
    "status": {"code": "200"},
    "data": {
        "sumario": {
            "diario": [
                {
                    "numero": "207",
                    "seccion": [
                        {
                            "codigo": "3",
                            "nombre": "III. Otras disposiciones",
                            # Un solo departamento llega como dict, no como lista.
                            "departamento": {
                                "nombre": "MINISTERIO PARA LA TRANSICIÓN ECOLÓGICA",
                                "epigrafe": {
                                    "nombre": "Espacios protegidos",
                                    "item": [
                                        {
                                            "identificador": "BOE-A-2026-1",
                                            "titulo": "Orden por la que se aprueba el plan "
                                                      "de gestión de la ZEC Canal de Menorca",
                                            "url_pdf": {"texto": "https://boe.es/uno.pdf"},
                                            "url_html": "https://boe.es/uno",
                                            "url_xml": "https://boe.es/uno.xml",
                                        },
                                        {
                                            "identificador": "BOE-A-2026-2",
                                            "titulo": "Resolución sobre ayudas a la industria",
                                            "url_html": "https://boe.es/dos",
                                        },
                                    ],
                                },
                            },
                        },
                        {
                            "codigo": "5B",
                            "nombre": "V. Anuncios",
                            "departamento": {
                                "nombre": "CONFEDERACIÓN HIDROGRÁFICA",
                                # Aqui los items cuelgan del departamento, sin epigrafe.
                                "item": {
                                    "identificador": "BOE-B-2026-3",
                                    "titulo": "Anuncio sobre la reserva marina de interés "
                                              "pesquero de la Bahía de Palma",
                                    "url_html": "https://boe.es/tres",
                                },
                            },
                        },
                    ],
                }
            ]
        }
    },
}


@pytest.fixture(scope="module")
def matcher() -> Matcher:
    return Matcher(load_keywords(KEYWORDS_FILE))


def test_recorre_epigrafes_y_items_sueltos() -> None:
    identificadores = [
        registro["item"]["identificador"] for registro in boe.iter_items(SUMARIO)
    ]
    assert identificadores == ["BOE-A-2026-1", "BOE-A-2026-2", "BOE-B-2026-3"]


def test_conserva_el_contexto_de_seccion_y_departamento() -> None:
    primero = next(iter(boe.iter_items(SUMARIO)))
    assert primero["seccion"] == "III. Otras disposiciones"
    assert "Espacios protegidos" in primero["departamento"]


def test_collect_filtra_por_palabras_clave(monkeypatch, matcher: Matcher) -> None:
    monkeypatch.setattr(boe, "fetch_summary", lambda day, client: SUMARIO)
    entradas = boe.collect(date(2026, 8, 24), client=None, matcher=matcher)

    assert [entrada.identifier for entrada in entradas] == ["BOE-A-2026-1", "BOE-B-2026-3"]
    primera = entradas[0]
    assert primera.source == "BOE"
    assert primera.url == "https://boe.es/uno"
    assert primera.pdf_url == "https://boe.es/uno.pdf"
    assert "ZEC" in primera.matched_keywords


def test_collect_sin_boletin_devuelve_lista_vacia(monkeypatch, matcher: Matcher) -> None:
    monkeypatch.setattr(boe, "fetch_summary", lambda day, client: None)
    assert boe.collect(date(2026, 8, 23), client=None, matcher=matcher) == []


def test_extrae_el_texto_del_xml_de_una_disposicion() -> None:
    class ClienteFalso:
        def get_text(self, url, allow_404=False):
            return "<documento><texto><p>Zona <b>Natura 2000</b></p></texto></documento>"

    texto = boe.fetch_full_text({"url_xml": "https://boe.es/uno.xml"}, ClienteFalso())
    assert texto == "Zona Natura 2000"
