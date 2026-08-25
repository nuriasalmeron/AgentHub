"""Fuente BOE: API de datos abiertos del Boletin Oficial del Estado.

Sumario del dia:  https://www.boe.es/datosabiertos/api/boe/sumario/AAAAMMDD
Devuelve 404 los dias sin publicacion (domingos y algunos festivos), lo que se
trata como "no hay boletin", no como error.
"""

from __future__ import annotations

import logging
import re
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from typing import Any, Iterable, Iterator

from alertas.http_client import HttpClient
from alertas.matching import Matcher, strip_html
from alertas.models import Entry

LOGGER = logging.getLogger(__name__)

SUMMARY_URL = "https://www.boe.es/datosabiertos/api/boe/sumario/{yyyymmdd}"
SOURCE = "BOE"
MAX_WORKERS = 6


def _as_list(value: Any) -> list[Any]:
    """La API devuelve un dict cuando solo hay un elemento y una lista si hay varios."""
    if value is None:
        return []
    if isinstance(value, list):
        return value
    return [value]


def fetch_summary(day: date, client: HttpClient) -> dict | None:
    """Descarga el sumario del BOE del dia indicado. None si no hay boletin."""
    url = SUMMARY_URL.format(yyyymmdd=day.strftime("%Y%m%d"))
    LOGGER.info("BOE: descargando sumario de %s", day.isoformat())
    payload = client.get_json(url, allow_404=True)
    if payload is None:
        LOGGER.info("BOE: sin sumario para %s (dia sin publicacion o fuente caida)", day)
        return None
    status = (payload.get("status") or {}).get("code")
    if str(status) != "200":
        LOGGER.warning("BOE: la API respondio status=%s para %s", status, day)
        return None
    return payload


def iter_items(payload: dict) -> Iterator[dict[str, Any]]:
    """Recorre el arbol seccion > departamento > epigrafe > item del sumario."""
    sumario = (payload.get("data") or {}).get("sumario") or {}
    for diario in _as_list(sumario.get("diario")):
        for seccion in _as_list(diario.get("seccion")):
            seccion_nombre = seccion.get("nombre") or seccion.get("codigo")
            for departamento in _as_list(seccion.get("departamento")):
                dep_nombre = departamento.get("nombre")
                # Los items pueden colgar del departamento o de un epigrafe.
                for item in _as_list(departamento.get("item")):
                    yield {"item": item, "seccion": seccion_nombre, "departamento": dep_nombre}
                for epigrafe in _as_list(departamento.get("epigrafe")):
                    epi_nombre = epigrafe.get("nombre")
                    contexto = dep_nombre
                    if epi_nombre:
                        contexto = f"{dep_nombre} — {epi_nombre}" if dep_nombre else epi_nombre
                    for item in _as_list(epigrafe.get("item")):
                        yield {"item": item, "seccion": seccion_nombre, "departamento": contexto}


def _url_text(value: Any) -> str | None:
    """url_pdf llega como dict con clave 'texto'; url_html llega como cadena."""
    if isinstance(value, dict):
        return value.get("texto")
    if isinstance(value, str):
        return value
    return None


_XML_TEXT_RE = re.compile(r"<texto>(.*?)</texto>", re.S | re.I)


def fetch_full_text(item: dict, client: HttpClient) -> str:
    """Descarga el XML de una disposicion y devuelve su texto plano."""
    url = _url_text(item.get("url_xml"))
    if not url:
        return ""
    raw = client.get_text(url, allow_404=True)
    if not raw:
        return ""
    match = _XML_TEXT_RE.search(raw)
    return strip_html(match.group(1) if match else raw)


def collect(
    day: date,
    client: HttpClient,
    matcher: Matcher,
    full_text: bool = False,
) -> list[Entry]:
    """Devuelve las disposiciones del BOE del dia que coinciden con las palabras clave."""
    payload = fetch_summary(day, client)
    if payload is None:
        return []

    records = list(iter_items(payload))
    LOGGER.info("BOE: %s disposiciones en el sumario de %s", len(records), day)

    bodies: dict[int, str] = {}
    if full_text and records:
        LOGGER.info("BOE: descargando texto completo de %s disposiciones", len(records))
        with ThreadPoolExecutor(max_workers=MAX_WORKERS) as pool:
            texts = pool.map(lambda rec: fetch_full_text(rec["item"], client), records)
            bodies = {idx: text for idx, text in enumerate(texts)}

    entries: list[Entry] = []
    for idx, record in enumerate(records):
        item = record["item"]
        title = (item.get("titulo") or "").strip()
        if not title:
            continue
        body = bodies.get(idx) or None
        result = matcher.match(title, body)
        if not result:
            continue
        identifier = item.get("identificador") or ""
        entries.append(
            Entry(
                source=SOURCE,
                identifier=identifier,
                title=title,
                url=_url_text(item.get("url_html"))
                or f"https://www.boe.es/diario_boe/txt.php?id={identifier}",
                published=day,
                pdf_url=_url_text(item.get("url_pdf")),
                section=record.get("seccion"),
                organism=record.get("departamento"),
                matched_keywords=result.topic,
                procedure_keywords=result.procedure,
                matched_in=result.where,
            )
        )
    LOGGER.info("BOE: %s coincidencias en %s", len(entries), day)
    return entries
