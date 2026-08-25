"""Normalizacion de texto y busqueda de palabras clave.

La normalizacion elimina tildes, unifica apostrofes y el punt volat catala, de
modo que "informació pública" se encuentra buscando "informacion publica" y
"al·legacions" se encuentra escrito con punt volat, con punto ("al.legacions")
o sin separador ("allegacions").

Los acronimos (2-6 letras mayusculas: ZEC, ZEPA, AMP, PRUG...) se buscan sobre
el texto original respetando mayusculas, para evitar falsos positivos como
"amp" dentro de "ampliacion".
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field
from html import unescape
from pathlib import Path

# Apostrofes tipograficos y punt volat que hay que unificar antes de comparar.
_APOSTROPHES = "'’ʼ‘´`«»\""
_MIDDLE_DOTS = "·‧·"
_ACRONYM_RE = re.compile(r"^[A-ZÁÀÉÈÍÏÓÒÚÜÑÇ]{2,6}$")
_TAG_RE = re.compile(r"<[^>]+>")
_WS_RE = re.compile(r"\s+")


def strip_html(raw: str) -> str:
    """Convierte un fragmento HTML (o CDATA del BOIB) en texto plano."""
    if not raw:
        return ""
    text = raw
    # El BOIB entrega el cuerpo dentro de un CDATA escapado dos veces.
    for _ in range(3):
        new = unescape(text)
        if new == text:
            break
        text = new
    text = re.sub(r"^\s*!?\[CDATA\[", "", text)
    text = re.sub(r"\]\]\s*$", "", text)
    text = re.sub(r"<(script|style)[^>]*>.*?</\1>", " ", text, flags=re.S | re.I)
    text = _TAG_RE.sub(" ", text)
    text = unescape(text)
    return _WS_RE.sub(" ", text).strip()


def normalize(text: str) -> str:
    """Minusculas, sin tildes, sin apostrofes ni punt volat, espacios colapsados."""
    if not text:
        return ""
    text = unicodedata.normalize("NFKD", text)
    text = "".join(ch for ch in text if not unicodedata.combining(ch))
    text = "".join(" " if ch in _APOSTROPHES else ch for ch in text)
    text = "".join("" if ch in _MIDDLE_DOTS else ch for ch in text)
    text = text.replace("-", " ").replace("–", " ").replace("—", " ")
    text = text.lower()
    # "al.legacions" -> "allegacions", igual que con el punt volat.
    text = re.sub(r"(?<=[a-z])\.(?=[a-z])", "", text)
    return _WS_RE.sub(" ", text).strip()


def _pattern_for(keyword: str, acronym: bool) -> re.Pattern[str]:
    if acronym:
        return re.compile(rf"(?<![A-Za-z0-9]){re.escape(keyword)}(?![A-Za-z0-9])")
    tokens = [re.escape(tok) for tok in normalize(keyword).split(" ") if tok]
    body = r"[\s]+".join(tokens)
    return re.compile(rf"(?<![a-z0-9]){body}(?![a-z0-9])")


TOPIC = "tema"
TOPIC_TITLE = "tema-titulo"   # cuenta como tema, pero solo se busca en el titulo
PROCEDURE = "tramite"
TOPIC_TIERS = (TOPIC, TOPIC_TITLE)
MODES = ("tema", "todo", "titulo")


@dataclass(frozen=True)
class Keyword:
    """Palabra clave compilada, tal como se escribio y lista para buscar."""

    label: str
    acronym: bool
    pattern: re.Pattern[str]
    tier: str = TOPIC

    def search(self, raw_text: str, normalized_text: str) -> bool:
        haystack = raw_text if self.acronym else normalized_text
        return bool(haystack) and self.pattern.search(haystack) is not None


def compile_keywords(keywords: list[str] | list[tuple[str, str]]) -> list[Keyword]:
    """Compila una lista de palabras clave (cadenas, o pares (palabra, bloque))."""
    compiled: list[Keyword] = []
    seen: set[str] = set()
    for raw in keywords:
        label, tier = raw if isinstance(raw, tuple) else (raw, TOPIC)
        label = label.strip()
        if not label:
            continue
        key = label.casefold()
        if key in seen:
            continue
        seen.add(key)
        acronym = bool(_ACRONYM_RE.match(label))
        compiled.append(
            Keyword(
                label=label,
                acronym=acronym,
                pattern=_pattern_for(label, acronym),
                tier=tier,
            )
        )
    return compiled


_SECTION_RE = re.compile(r"^\[(?P<name>[a-zA-Z][a-zA-Z-]*)\]$")


def load_keywords(path: Path) -> list[Keyword]:
    """Lee keywords.txt: bloques [tema] / [tramite], sin comentarios ni lineas vacias."""
    tier = TOPIC
    entries: list[tuple[str, str]] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        section = _SECTION_RE.match(line)
        if section:
            name = section.group("name").lower()
            if name.startswith("tram"):
                tier = PROCEDURE
            elif name.startswith("tema") and "tit" in name:
                tier = TOPIC_TITLE
            else:
                tier = TOPIC
            continue
        entries.append((line, tier))
    if not entries:
        raise ValueError(f"El fichero de palabras clave {path} no contiene ninguna entrada")
    return compile_keywords(entries)


@dataclass
class MatchResult:
    """Resultado de aplicar las palabras clave a una disposicion."""

    topic: list[str] = field(default_factory=list)
    procedure: list[str] = field(default_factory=list)
    where: list[str] = field(default_factory=list)

    @property
    def keywords(self) -> list[str]:
        return self.topic + self.procedure

    def __bool__(self) -> bool:
        return bool(self.topic or self.procedure)


class Matcher:
    """Aplica la lista de palabras clave a un titulo y, opcionalmente, a un texto.

    Modos:
      * "tema"   (por defecto) exige al menos una palabra del bloque [tema]; las de
                 [tramite] se recogen como contexto (indican que hay plazo abierto).
      * "todo"   cualquier palabra de cualquier bloque, en titulo o texto.
      * "titulo" cualquier palabra de cualquier bloque, pero solo en el titulo.
    """

    def __init__(self, keywords: list[Keyword], mode: str = "tema"):
        if mode not in MODES:
            raise ValueError(f"modo de filtrado no valido: {mode!r} (usa {', '.join(MODES)})")
        self.keywords = keywords
        self.mode = mode

    def match(self, title: str, body: str | None = None) -> MatchResult:
        if self.mode == "titulo":
            body = None
        title_norm = normalize(title)
        body_norm = normalize(body) if body else ""

        topic: list[str] = []
        procedure: list[str] = []
        where: set[str] = set()

        for kw in self.keywords:
            # Los nombres ambiguos ([tema-titulo]) solo valen si estan en el titulo:
            # buscarlos en el cuerpo produce falsos positivos (apellidos, calles...).
            search_body = bool(body) and not (kw.tier == TOPIC_TITLE and self.mode == "tema")
            hit_title = kw.search(title, title_norm)
            hit_body = search_body and kw.search(body, body_norm)
            if not (hit_title or hit_body):
                continue
            (procedure if kw.tier == PROCEDURE else topic).append(kw.label)
            if kw.tier in TOPIC_TIERS or self.mode != "tema":
                if hit_title:
                    where.add("título")
                if hit_body:
                    where.add("texto")

        if self.mode == "tema" and not topic:
            return MatchResult()

        order = {"título": 0, "texto": 1}
        return MatchResult(
            topic=topic,
            procedure=procedure,
            where=sorted(where, key=lambda item: order[item]),
        )
