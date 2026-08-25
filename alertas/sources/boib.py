"""Fuente BOIB: Butlleti Oficial de les Illes Balears (caib.es/eboibfront).

El BOIB publica martes, jueves y sabado (mas ediciones extraordinarias) y
ofrece los datos en RDF/XML:

  * canal RSS con los ultimos boletines
        https://www.caib.es/eboibfront/indexrss.do?lang=ca
  * RDF del sumario de un boletin (lista de "enviaments" del dia)
        https://www.caib.es/eboibfront/{lang}/{any}/{idBoib}/rdf
  * RDF de una disposicion, con titulo (env:sumariEnviament) y texto completo
    (env:contingut)
        https://www.caib.es/eboibfront/{lang}/{any}/{idBoib}/{idEnviament}/{slug}/xml

El boletin es bilingue: cada disposicion existe en catalan y en castellano con
el mismo idEnviament, por eso se consultan los dos idiomas y se buscan las
palabras clave en ambos.
"""

from __future__ import annotations

import logging
import re
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import date, timedelta
from xml.etree import ElementTree

from alertas.http_client import HttpClient
from alertas.matching import Matcher, strip_html
from alertas.models import Entry

LOGGER = logging.getLogger(__name__)

SOURCE = "BOIB"
BASE = "https://www.caib.es/eboibfront"
RSS_URL = f"{BASE}/indexrss.do?lang=ca"
BULLETIN_RDF = BASE + "/{lang}/{year}/{boib_id}/rdf"
SECTION_RDF = BASE + "/{lang}/seccio/{ident}"
ORGANISM_RDF = BASE + "/{lang}/organisme/{ident}"

# 1 = martes, 3 = jueves, 5 = sabado (date.weekday(): lunes = 0)
PUBLICATION_WEEKDAYS = frozenset({1, 3, 5})

# Ancla conocida para estimar el idBoib de una fecha cuando el RSS no la cubre.
ANCHOR_ID = 12319
ANCHOR_DATE = date(2026, 8, 25)
IDS_PER_DAY = 3 / 7  # tres boletines ordinarios por semana
MAX_PROBES = 14
MAX_WORKERS = 6


def is_publication_day(day: date) -> bool:
    """True si el dia es martes, jueves o sabado."""
    return day.weekday() in PUBLICATION_WEEKDAYS


@dataclass
class Bulletin:
    boib_id: int
    published: date
    number: str | None = None

    @property
    def label(self) -> str:
        return f"BOIB núm. {self.number}" if self.number else f"BOIB id {self.boib_id}"


@dataclass
class _RawItem:
    id_enviament: str
    lang: str
    url: str
    title: str = ""
    body: str = ""
    section_id: str | None = None
    organism_id: str | None = None
    register: str | None = None
    fields: dict[str, str] = field(default_factory=dict)


# --------------------------------------------------------------------- XML

def _parse(xml_text: str, context: str) -> ElementTree.Element | None:
    try:
        return ElementTree.fromstring(xml_text.encode("utf-8"))
    except ElementTree.ParseError as exc:
        LOGGER.error("BOIB: XML invalido en %s: %s", context, exc)
        return None


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def _texts(root: ElementTree.Element, name: str) -> list[str]:
    return [
        "".join(node.itertext()).strip()
        for node in root.iter()
        if _local(node.tag) == name
    ]


def _first_text(root: ElementTree.Element, name: str) -> str | None:
    values = _texts(root, name)
    return values[0] if values else None


def _resources(root: ElementTree.Element, name: str) -> list[str]:
    out = []
    for node in root.iter():
        if _local(node.tag) != name:
            continue
        for key, value in node.attrib.items():
            if _local(key) == "resource":
                out.append(value)
    return out


# ------------------------------------------------------- localizar boletines

_RSS_ITEM_RE = re.compile(
    r"<item>.*?<link>\s*(?P<link>[^<\s]+)\s*</link>.*?<dc:date>\s*(?P<date>\d{4}-\d{2}-\d{2})",
    re.S,
)
_BULLETIN_URL_RE = re.compile(r"/eboibfront/\w{2}/(?P<year>\d{4})/(?P<id>\d+)")


def _from_rss(day: date, client: HttpClient) -> list[Bulletin]:
    xml_text = client.get_text(RSS_URL)
    if not xml_text:
        return []
    found: list[Bulletin] = []
    for match in _RSS_ITEM_RE.finditer(xml_text):
        if match.group("date") != day.isoformat():
            continue
        url_match = _BULLETIN_URL_RE.search(match.group("link"))
        if url_match:
            found.append(Bulletin(boib_id=int(url_match.group("id")), published=day))
    return found


def _bulletin_date(boib_id: int, year: int, client: HttpClient) -> tuple[date | None, str | None]:
    """Lee la cabecera del RDF de un boletin: fecha de publicacion y numero."""
    url = BULLETIN_RDF.format(lang="ca", year=year, boib_id=boib_id)
    xml_text = client.get_text(url, allow_404=True)
    if not xml_text:
        return None, None
    root = _parse(xml_text, url)
    if root is None:
        return None, None
    raw_date = _first_text(root, "dataPublicacio")
    number = _first_text(root, "numero")
    if not raw_date:
        return None, number
    try:
        return date.fromisoformat(raw_date[:10]), number
    except ValueError:
        LOGGER.warning("BOIB: fecha ilegible '%s' en %s", raw_date, url)
        return None, number


def _probe_for_date(day: date, client: HttpClient) -> Bulletin | None:
    """Busca el idBoib de una fecha partiendo de un ancla y ajustando por cadencia."""
    guess = ANCHOR_ID + round((day - ANCHOR_DATE).days * IDS_PER_DAY)
    visited: set[int] = set()
    for _ in range(MAX_PROBES):
        if guess in visited or guess < 1:
            break
        visited.add(guess)
        found_date, number = _bulletin_date(guess, day.year, client)
        if found_date is None:
            guess += 1
            continue
        if found_date == day:
            return Bulletin(boib_id=guess, published=day, number=number)
        delta_days = (day - found_date).days
        step = round(delta_days * IDS_PER_DAY)
        if step == 0:
            step = 1 if delta_days > 0 else -1
        guess += step
    LOGGER.info("BOIB: no se ha localizado ningun boletin para %s", day.isoformat())
    return None


def _expand_same_day(bulletin: Bulletin, client: HttpClient) -> list[Bulletin]:
    """Recoge tambien las ediciones extraordinarias contiguas de la misma fecha."""
    found = {bulletin.boib_id: bulletin}
    for direction in (-1, 1):
        offset = direction
        while abs(offset) <= 3:
            candidate = bulletin.boib_id + offset
            found_date, number = _bulletin_date(candidate, bulletin.published.year, client)
            if found_date != bulletin.published:
                break
            found[candidate] = Bulletin(candidate, bulletin.published, number)
            offset += direction
    return [found[key] for key in sorted(found)]


def resolve_bulletins(day: date, client: HttpClient) -> list[Bulletin]:
    """Devuelve los boletines publicados en una fecha (normalmente cero o uno)."""
    bulletins = _from_rss(day, client)
    if bulletins:
        LOGGER.info(
            "BOIB: %s boletin(es) para %s segun el RSS: %s",
            len(bulletins), day, [b.boib_id for b in bulletins],
        )
        for bulletin in bulletins:
            _, number = _bulletin_date(bulletin.boib_id, day.year, client)
            bulletin.number = number
        return bulletins

    LOGGER.info("BOIB: %s no aparece en el RSS, se busca el idBoib por aproximacion", day)
    seed = _probe_for_date(day, client)
    if seed is None:
        return []
    return _expand_same_day(seed, client)


# ------------------------------------------------------------ leer un boletin

# El BOIB usa dos formas de URL para el XML de una disposicion:
#   .../{lang}/{any}/{idBoib}/{idEnviament}/{slug}/xml       (caso general)
#   .../eli/es-ib-.../{tipus}/{any}/{mes}/{dia}/(n)/dof/spa/xml   (ELI, seccion I)
# Los dos devuelven los mismos campos env:*, asi que los metadatos se leen
# siempre del propio XML y nunca de la URL.
_LANG_ALIASES = {"spa": "es", "es": "es", "cas": "es", "cat": "ca", "ca": "ca"}


def fetch_item_urls(bulletin: Bulletin, lang: str, client: HttpClient) -> list[str]:
    """URLs del XML de cada disposicion del boletin, en el idioma indicado."""
    url = BULLETIN_RDF.format(lang=lang, year=bulletin.published.year, boib_id=bulletin.boib_id)
    xml_text = client.get_text(url, allow_404=True)
    if not xml_text:
        return []
    root = _parse(xml_text, url)
    if root is None:
        return []
    if bulletin.number is None:
        bulletin.number = _first_text(root, "numero")
    return _resources(root, "accesRdf")


def _resource_id(root: ElementTree.Element, name: str) -> str | None:
    values = _resources(root, name)
    if not values:
        return None
    return values[0].rstrip("/").rsplit("/", 1)[-1] or None


def fetch_item(url: str, client: HttpClient, fallback_lang: str = "es") -> _RawItem | None:
    """Descarga y parsea el XML de una disposicion del BOIB."""
    xml_text = client.get_text(url, allow_404=True)
    if not xml_text:
        return None
    root = _parse(xml_text, url)
    if root is None:
        return None

    id_enviament = _first_text(root, "idEnviament")
    if not id_enviament:
        LOGGER.warning("BOIB: disposicion sin idEnviament en %s", url)
        return None

    raw_lang = (_first_text(root, "lang") or _first_text(root, "language") or "").lower()
    lang = _LANG_ALIASES.get(raw_lang, _LANG_ALIASES.get(fallback_lang, "es"))

    html_links = _resources(root, "html")
    link = html_links[0] if html_links else (
        url[: -len("/xml")] if url.endswith("/xml") else url
    )

    return _RawItem(
        id_enviament=id_enviament,
        lang=lang,
        url=link,
        title=strip_html(_first_text(root, "sumariEnviament") or _first_text(root, "title") or ""),
        body=strip_html(_first_text(root, "contingut") or ""),
        section_id=_resource_id(root, "seccio"),
        organism_id=_resource_id(root, "organisme"),
        register=_first_text(root, "numeroRegistre"),
    )


class _NameCache:
    """Resuelve (y cachea) los nombres de seccion y organismo del BOIB."""

    def __init__(self, client: HttpClient, lang: str):
        self.client = client
        self.lang = lang
        self._cache: dict[tuple[str, str], str | None] = {}

    def _lookup(self, kind: str, ident: str | None, template: str, field_name: str) -> str | None:
        if not ident:
            return None
        key = (kind, ident)
        if key in self._cache:
            return self._cache[key]
        xml_text = self.client.get_text(
            template.format(lang=self.lang, ident=ident), allow_404=True
        )
        name = None
        if xml_text:
            root = _parse(xml_text, f"{kind}/{ident}")
            if root is not None:
                name = _first_text(root, "nom")
        self._cache[key] = name
        return name

    def section(self, ident: str | None) -> str | None:
        return self._lookup("seccio", ident, SECTION_RDF, "nom")

    def organism(self, ident: str | None) -> str | None:
        return self._lookup("organisme", ident, ORGANISM_RDF, "nom")


def collect(
    day: date,
    client: HttpClient,
    matcher: Matcher,
    langs: list[str] | None = None,
    force: bool = False,
) -> list[Entry]:
    """Disposiciones del BOIB del dia que coinciden con las palabras clave."""
    langs = [lang for lang in (langs or ["es", "ca"]) if lang in ("es", "ca")] or ["es", "ca"]

    if not force and not is_publication_day(day):
        LOGGER.info(
            "BOIB: %s es %s, no es dia de publicacion ordinaria; se omite",
            day.isoformat(), day.strftime("%A"),
        )
        return []

    bulletins = resolve_bulletins(day, client)
    if not bulletins:
        return []

    entries: list[Entry] = []
    names = _NameCache(client, langs[0])

    for bulletin in bulletins:
        urls: list[tuple[str, str]] = []
        for lang in langs:
            lang_urls = fetch_item_urls(bulletin, lang, client)
            LOGGER.info(
                "BOIB %s: %s disposiciones en %s", bulletin.label, len(lang_urls), lang
            )
            urls.extend((lang, item_url) for item_url in lang_urls)
        if not urls:
            continue

        with ThreadPoolExecutor(max_workers=MAX_WORKERS) as pool:
            items = [
                    item
                    for item in pool.map(lambda pair: fetch_item(pair[1], client, pair[0]), urls)
                    if item
                ]

        grouped: dict[str, dict[str, _RawItem]] = {}
        for item in items:
            grouped.setdefault(item.id_enviament, {})[item.lang] = item

        for id_enviament, by_lang in grouped.items():
            topic: list[str] = []
            procedure: list[str] = []
            where: set[str] = set()
            # Una disposicion vale si coincide en cualquiera de sus dos idiomas.
            for item in by_lang.values():
                result = matcher.match(item.title, item.body or None)
                if not result:
                    continue
                topic.extend(result.topic)
                procedure.extend(result.procedure)
                where.update(result.where)
            if not topic and not procedure:
                continue

            preferred = next(
                (by_lang[lang] for lang in langs if lang in by_lang),
                next(iter(by_lang.values())),
            )
            order = {"título": 0, "texto": 1}
            dedup = lambda values: sorted(set(values), key=values.index)  # noqa: E731
            entries.append(
                Entry(
                    source=SOURCE,
                    identifier=preferred.register or id_enviament,
                    title=preferred.title,
                    url=preferred.url,
                    published=bulletin.published,
                    section=names.section(preferred.section_id) or bulletin.label,
                    organism=names.organism(preferred.organism_id),
                    matched_keywords=dedup(topic),
                    procedure_keywords=dedup(procedure),
                    matched_in=sorted(where, key=lambda value: order[value]),
                )
            )

    LOGGER.info("BOIB: %s coincidencias en %s", len(entries), day)
    return entries
