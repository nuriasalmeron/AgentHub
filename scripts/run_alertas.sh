#!/usr/bin/env bash
# Envoltorio que ejecuta cron. Se encarga de situarse en el proyecto y de usar
# el interprete del entorno virtual, porque cron arranca con un PATH minimo.
#
# Acepta los mismos argumentos que "python -m alertas":
#   scripts/run_alertas.sh --test
#   scripts/run_alertas.sh --date 2026-08-25

set -uo pipefail

PROJECT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$PROJECT_DIR" || exit 1

if [ -x "$PROJECT_DIR/.venv/bin/python" ]; then
    PYTHON="$PROJECT_DIR/.venv/bin/python"
elif command -v python3 >/dev/null 2>&1; then
    PYTHON="$(command -v python3)"
else
    echo "No se encuentra ningun interprete de Python" >&2
    exit 1
fi

exec "$PYTHON" -m alertas "$@"
