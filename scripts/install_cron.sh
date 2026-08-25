#!/usr/bin/env bash
# Instala, comprueba o desinstala la tarea diaria de las 9:00 en el crontab del
# usuario actual. Es idempotente: reinstalar no duplica la linea.
#
#   scripts/install_cron.sh            # instala a las 09:00
#   scripts/install_cron.sh --hora 7   # instala a las 07:00
#   scripts/install_cron.sh --status   # muestra si esta activa
#   scripts/install_cron.sh --uninstall

set -uo pipefail

PROJECT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
MARCA="# alertas-boe-boib"
HORA=9
MINUTO=0
ACCION="install"

while [ $# -gt 0 ]; do
    case "$1" in
        --hora)      HORA="$2"; shift 2 ;;
        --minuto)    MINUTO="$2"; shift 2 ;;
        --status)    ACCION="status"; shift ;;
        --uninstall) ACCION="uninstall"; shift ;;
        -h|--help)   sed -n '2,10p' "$0"; exit 0 ;;
        *) echo "Opcion desconocida: $1" >&2; exit 2 ;;
    esac
done

if ! command -v crontab >/dev/null 2>&1; then
    echo "Este sistema no tiene 'crontab'." >&2
    echo "En macOS usa launchd y en Windows el Programador de tareas; el README lo explica." >&2
    exit 1
fi

crontab_actual() { crontab -l 2>/dev/null || true; }

case "$ACCION" in
    status)
        if crontab_actual | grep -qF "$MARCA"; then
            echo "La alerta ESTA instalada en el crontab:"
            crontab_actual | grep -F "$MARCA"
        else
            echo "La alerta NO esta instalada. Ejecuta: scripts/install_cron.sh"
            exit 1
        fi
        ;;
    uninstall)
        crontab_actual | grep -vF "$MARCA" | grep -vF "$PROJECT_DIR/scripts/run_alertas.sh" | crontab -
        echo "Tarea eliminada del crontab."
        ;;
    install)
        LINEA="$MINUTO $HORA * * * $PROJECT_DIR/scripts/run_alertas.sh >> $PROJECT_DIR/cron.out 2>&1 $MARCA"
        { crontab_actual | grep -vF "$MARCA" | grep -vF "$PROJECT_DIR/scripts/run_alertas.sh"; echo "$LINEA"; } | crontab -
        printf 'Tarea instalada. Se ejecutara todos los dias a las %02d:%02d (hora del sistema).\n' "$HORA" "$MINUTO"
        echo
        echo "Comprobar:      scripts/install_cron.sh --status"
        echo "Ver el crontab: crontab -l"
        echo "Ver el log:     tail -f $PROJECT_DIR/alertas.log"
        ;;
esac
