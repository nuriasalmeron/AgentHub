"""Punto de entrada por linea de comandos de la alerta BOE/BOIB."""

from __future__ import annotations

import argparse
import logging
import sys
from datetime import date, datetime
from pathlib import Path

from alertas import __version__
from alertas.config import Settings, load_env
from alertas.http_client import HttpClient
from alertas.logging_setup import setup_logging
from alertas.matching import MODES, Matcher, load_keywords
from alertas.models import Entry
from alertas.notifier import NotifierError, send_alert
from alertas.report import SOURCE_LABEL, build_subject, group_by_source
from alertas.sources import boe, boib

LOGGER = logging.getLogger("alertas")

EXIT_OK = 0
EXIT_ERROR = 1


def _parse_date(value: str) -> date:
    for fmt in ("%Y-%m-%d", "%Y%m%d", "%d/%m/%Y"):
        try:
            return datetime.strptime(value, fmt).date()
        except ValueError:
            continue
    raise argparse.ArgumentTypeError(
        f"fecha no valida: {value!r} (usa AAAA-MM-DD, AAAAMMDD o DD/MM/AAAA)"
    )


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="alertas",
        description=(
            "Revisa los sumarios del BOE y del BOIB y avisa por correo de las "
            "disposiciones sobre espacios naturales protegidos y planes de gestion."
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=(
            "Ejemplos:\n"
            "  python -m alertas --test                 # prueba de hoy, sin enviar correo\n"
            "  python -m alertas --test --date 2026-08-25\n"
            "  python -m alertas                        # modo cron: filtra y envia\n"
        ),
    )
    parser.add_argument("--version", action="version", version=f"alertas-boe-boib {__version__}")
    parser.add_argument(
        "--test", action="store_true",
        help="Filtra y muestra los resultados por consola SIN enviar ningun correo.",
    )
    parser.add_argument(
        "--date", type=_parse_date, default=None, metavar="AAAA-MM-DD",
        help="Fecha a revisar (por defecto, hoy).",
    )
    parser.add_argument(
        "--modo", choices=MODES, default="tema",
        help=(
            "Politica de filtrado. 'tema' (por defecto) exige una palabra del bloque "
            "[tema] de keywords.txt y usa las de [tramite] para marcar prioridad; "
            "'todo' acepta cualquier palabra en titulo o texto (filtro literal, muy "
            "ruidoso); 'titulo' acepta cualquier palabra pero solo en el titulo."
        ),
    )
    parser.add_argument(
        "--source", choices=("all", "boe", "boib"), default="all",
        help="Limita la consulta a una sola fuente (por defecto: all).",
    )
    parser.add_argument(
        "--force-boib", action="store_true",
        help="Consulta el BOIB aunque la fecha no sea martes, jueves o sabado "
             "(util para ediciones extraordinarias).",
    )
    parser.add_argument(
        "--boe-full-text", dest="boe_full_text", action="store_true", default=None,
        help="Descarga tambien el texto completo de cada disposicion del BOE "
             "(mas lento: ~300 peticiones extra).",
    )
    parser.add_argument(
        "--no-boe-full-text", dest="boe_full_text", action="store_false",
        help="Busca solo en los titulos del BOE (comportamiento por defecto).",
    )
    parser.add_argument(
        "--boib-langs", default=None, metavar="es,ca",
        help="Idiomas del BOIB en los que buscar (por defecto: es,ca).",
    )
    parser.add_argument(
        "--keywords", type=Path, default=None, metavar="FICHERO",
        help="Fichero de palabras clave alternativo (por defecto: keywords.txt).",
    )
    parser.add_argument(
        "--log-file", type=Path, default=None, metavar="FICHERO",
        help="Ruta del log (por defecto: alertas.log en la raiz del proyecto).",
    )
    parser.add_argument("-v", "--verbose", action="store_true", help="Log detallado.")
    return parser


def _print_console_report(entries: list[Entry], day: date, settings: Settings) -> None:
    header = f" Sumarios del {day.strftime('%d/%m/%Y')} "
    print("=" * 72)
    print(header.center(72, "="))
    print("=" * 72)
    if not entries:
        print("\nSin coincidencias con las palabras clave. En modo cron no se enviaria correo.\n")
        return
    print(f"\n{build_subject(entries, day)}\n")
    for source, items in group_by_source(entries).items():
        print(SOURCE_LABEL.get(source, source))
        print("-" * 72)
        for index, entry in enumerate(items, start=1):
            marca = "  [PLAZO ABIERTO]" if entry.priority and entry.matched_keywords else ""
            print(f"{index:>2}. {entry.title}{marca}")
            context = entry.context_line()
            if context:
                print(f"    {context}")
            print(f"    coincide en el {entry.where}: {', '.join(entry.display_keywords)}")
            if entry.matched_keywords and entry.procedure_keywords:
                print(f"    trámite: {', '.join(entry.procedure_keywords)}")
            print(f"    {entry.url}")
            if entry.pdf_url:
                print(f"    PDF: {entry.pdf_url}")
            print()
        print()
    print(f"[modo --test] No se ha enviado nada. Destinatario configurado: "
          f"{', '.join(settings.mail_to)}\n")


def run(args: argparse.Namespace) -> int:
    settings = Settings.from_env()
    if args.keywords:
        settings.keywords_file = args.keywords
    if args.log_file:
        settings.log_file = args.log_file
    if args.boe_full_text is not None:
        settings.boe_full_text = args.boe_full_text
    if args.boib_langs:
        settings.boib_langs = [part.strip() for part in args.boib_langs.split(",") if part.strip()]

    setup_logging(settings.log_file, verbose=args.verbose, console=True)
    day = args.date or date.today()
    LOGGER.info(
        "Inicio de la revision del %s (fuente=%s, modo=%s, test=%s, texto_completo_boe=%s)",
        day.isoformat(), args.source, args.modo, args.test, settings.boe_full_text,
    )

    try:
        keywords = load_keywords(settings.keywords_file)
    except (OSError, ValueError) as exc:
        LOGGER.error("No se han podido cargar las palabras clave: %s", exc)
        print(f"Error: {exc}", file=sys.stderr)
        return EXIT_ERROR
    LOGGER.info("%s palabras clave cargadas de %s", len(keywords), settings.keywords_file)

    matcher = Matcher(keywords, mode=args.modo)
    entries: list[Entry] = []
    failures = 0

    with HttpClient() as client:
        if args.source in ("all", "boe"):
            try:
                entries.extend(
                    boe.collect(day, client, matcher, full_text=settings.boe_full_text)
                )
            except Exception as exc:  # noqa: BLE001 - el cron no debe romperse nunca
                failures += 1
                LOGGER.exception("BOE: error inesperado procesando %s: %s", day, exc)

        if args.source in ("all", "boib"):
            try:
                entries.extend(
                    boib.collect(
                        day, client, matcher,
                        langs=settings.boib_langs, force=args.force_boib,
                    )
                )
            except Exception as exc:  # noqa: BLE001
                failures += 1
                LOGGER.exception("BOIB: error inesperado procesando %s: %s", day, exc)

        if args.test:
            _print_console_report(entries, day, settings)
            LOGGER.info("Modo --test: %s coincidencia(s), sin envio de correo", len(entries))
            return EXIT_ERROR if failures else EXIT_OK

        try:
            send_alert(entries, day, settings, client)
        except NotifierError as exc:
            failures += 1
            LOGGER.error("No se ha podido enviar el correo: %s", exc)
            print(f"Error al enviar el correo: {exc}", file=sys.stderr)
        except Exception as exc:  # noqa: BLE001
            failures += 1
            LOGGER.exception("Error inesperado al enviar el correo: %s", exc)

    LOGGER.info("Fin de la revision del %s con %s incidencia(s)", day.isoformat(), failures)
    return EXIT_ERROR if failures else EXIT_OK


def main(argv: list[str] | None = None) -> int:
    load_env()
    args = build_parser().parse_args(argv)
    try:
        return run(args)
    except KeyboardInterrupt:  # pragma: no cover
        print("\nInterrumpido.", file=sys.stderr)
        return EXIT_ERROR
    except Exception as exc:  # noqa: BLE001 - ultima red de seguridad del cron
        logging.getLogger("alertas").exception("Error fatal: %s", exc)
        print(f"Error fatal: {exc}", file=sys.stderr)
        return EXIT_ERROR


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
