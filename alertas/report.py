"""Composicion del informe: asunto, cuerpo HTML y cuerpo en texto plano."""

from __future__ import annotations

from datetime import date
from html import escape

from alertas.models import Entry

SOURCE_ORDER = ["BOE", "BOIB"]
SOURCE_LABEL = {
    "BOE": "BOE — Boletín Oficial del Estado",
    "BOIB": "BOIB — Butlletí Oficial de les Illes Balears",
}


PRIORITY_BADGE = "plazo abierto"


def group_by_source(entries: list[Entry]) -> dict[str, list[Entry]]:
    """Agrupa por fuente y coloca primero las que tienen tramite abierto."""
    grouped: dict[str, list[Entry]] = {}
    for entry in sorted(
        entries, key=lambda item: (not (item.priority and item.matched_keywords), item.title)
    ):
        grouped.setdefault(entry.source, []).append(entry)
    ordered = {src: grouped[src] for src in SOURCE_ORDER if src in grouped}
    for src in sorted(grouped):
        ordered.setdefault(src, grouped[src])
    return ordered


def build_subject(entries: list[Entry], day: date) -> str:
    grouped = group_by_source(entries)
    detalle = ", ".join(f"{len(items)} {src}" for src, items in grouped.items())
    total = len(entries)
    plural = "disposición" if total == 1 else "disposiciones"
    urgentes = sum(1 for entry in entries if entry.priority and entry.matched_keywords)
    aviso = f" · {urgentes} con plazo abierto" if urgentes else ""
    return (
        f"[Alerta espacios protegidos] {total} {plural} — "
        f"{day.strftime('%d/%m/%Y')} ({detalle}{aviso})"
    )


def build_text(entries: list[Entry], day: date) -> str:
    lines = [
        f"Alerta de espacios naturales protegidos — {day.strftime('%d/%m/%Y')}",
        f"{len(entries)} coincidencia(s) sobre las palabras clave configuradas.",
        "",
    ]
    for source, items in group_by_source(entries).items():
        lines.append(SOURCE_LABEL.get(source, source))
        lines.append("-" * len(SOURCE_LABEL.get(source, source)))
        for index, entry in enumerate(items, start=1):
            lines.append(f"{index}. {entry.title}")
            context = entry.context_line()
            if context:
                lines.append(f"   {context}")
            lines.append(f"   Coincide en el {entry.where}: {', '.join(entry.display_keywords)}")
            if entry.matched_keywords and entry.procedure_keywords:
                lines.append(
                    f"   [{PRIORITY_BADGE.upper()}] {', '.join(entry.procedure_keywords)}"
                )
            lines.append(f"   {entry.url}")
            if entry.pdf_url:
                lines.append(f"   PDF: {entry.pdf_url}")
            lines.append("")
        lines.append("")
    lines.append("Generado automáticamente por alertas-boe-boib.")
    return "\n".join(lines)


_STYLE_BODY = (
    "margin:0;padding:24px;background:#f4f6f8;"
    "font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',Helvetica,Arial,sans-serif;"
    "color:#1c2b33;line-height:1.5;"
)
_STYLE_CARD = "max-width:720px;margin:0 auto;background:#ffffff;border-radius:10px;padding:24px;"
_STYLE_SOURCE = (
    "margin:28px 0 12px;padding-bottom:6px;font-size:15px;text-transform:uppercase;"
    "letter-spacing:.06em;color:#0b6b4f;border-bottom:2px solid #0b6b4f;"
)
_STYLE_ITEM = "margin:0 0 18px;padding:14px 16px;background:#f8faf9;border-left:3px solid #0b6b4f;"
_STYLE_META = "margin:6px 0 0;font-size:12px;color:#5b6b74;"
_STYLE_TAG = (
    "display:inline-block;margin:0 4px 4px 0;padding:2px 8px;background:#e3f1ec;"
    "border-radius:10px;font-size:11px;color:#0b6b4f;"
)
_STYLE_ITEM_PRIORITY = (
    "margin:0 0 18px;padding:14px 16px;background:#fff8ec;border-left:3px solid #c9791b;"
)
_STYLE_BADGE = (
    "display:inline-block;margin:0 0 8px;padding:2px 8px;background:#c9791b;"
    "border-radius:10px;font-size:11px;color:#ffffff;font-weight:600;"
)


def build_html(entries: list[Entry], day: date) -> str:
    parts = [
        f'<div style="{_STYLE_BODY}"><div style="{_STYLE_CARD}">',
        '<h1 style="margin:0;font-size:20px;">Alerta de espacios naturales protegidos</h1>',
        f'<p style="{_STYLE_META}">Sumarios del {escape(day.strftime("%d/%m/%Y"))} · '
        f"{len(entries)} coincidencia(s)</p>",
    ]
    for source, items in group_by_source(entries).items():
        parts.append(
            f'<h2 style="{_STYLE_SOURCE}">{escape(SOURCE_LABEL.get(source, source))} '
            f"({len(items)})</h2>"
        )
        for entry in items:
            parts.append(
                f'<div style="{_STYLE_ITEM_PRIORITY if entry.priority else _STYLE_ITEM}">'
            )
            if entry.priority and entry.matched_keywords:
                parts.append(
                    f'<div><span style="{_STYLE_BADGE}">'
                    f"{escape(PRIORITY_BADGE.upper())} · "
                    f"{escape(', '.join(entry.procedure_keywords))}</span></div>"
                )
            parts.append(
                f'<a href="{escape(entry.url, quote=True)}" '
                'style="font-size:15px;font-weight:600;color:#0b4f6b;text-decoration:none;">'
                f"{escape(entry.title)}</a>"
            )
            context = entry.context_line()
            if context:
                parts.append(f'<p style="{_STYLE_META}">{escape(context)}</p>')
            tags = "".join(
                f'<span style="{_STYLE_TAG}">{escape(keyword)}</span>'
                for keyword in entry.display_keywords
            )
            parts.append(f'<p style="{_STYLE_META}">Coincide en el {escape(entry.where)}:</p>')
            parts.append(f"<p style=\"margin:4px 0 0;\">{tags}</p>")
            links = [f'<a href="{escape(entry.url, quote=True)}" style="color:#0b4f6b;">Ver disposición</a>']
            if entry.pdf_url:
                links.append(
                    f'<a href="{escape(entry.pdf_url, quote=True)}" style="color:#0b4f6b;">PDF</a>'
                )
            if entry.identifier:
                links.append(f"<span>{escape(entry.identifier)}</span>")
            parts.append(f'<p style="{_STYLE_META}">{" · ".join(links)}</p>')
            parts.append("</div>")
    parts.append(
        f'<p style="{_STYLE_META}">Generado automáticamente por '
        "<strong>alertas-boe-boib</strong>.</p></div></div>"
    )
    return "".join(parts)
