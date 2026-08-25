"""Estructuras de datos compartidas."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date


@dataclass
class Entry:
    """Una disposicion publicada que ha coincidido con alguna palabra clave."""

    source: str                     # "BOE" o "BOIB"
    identifier: str                 # BOE-A-2026-18036 / idEnviament del BOIB
    title: str
    url: str                        # enlace HTML consultable
    published: date
    pdf_url: str | None = None
    section: str | None = None
    organism: str | None = None
    matched_keywords: list[str] = field(default_factory=list)     # bloque [tema]
    procedure_keywords: list[str] = field(default_factory=list)   # bloque [tramite]
    matched_in: list[str] = field(default_factory=list)           # "título" y/o "texto"

    @property
    def where(self) -> str:
        return " y ".join(self.matched_in) if self.matched_in else "título"

    @property
    def display_keywords(self) -> list[str]:
        """Palabras a mostrar: las de tema, o las de tramite si no hubo ninguna de tema."""
        return self.matched_keywords or self.procedure_keywords

    @property
    def priority(self) -> bool:
        """True si ademas del tema aparece un tramite (plazo de alegaciones abierto)."""
        return bool(self.procedure_keywords)

    def context_line(self) -> str:
        parts = [part for part in (self.section, self.organism) if part]
        return " · ".join(parts)
