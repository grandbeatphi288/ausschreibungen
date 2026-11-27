#!/usr/bin/env bash
# Kanonischer Testbefehl (GOALS/GOAL.md Abschnitt 13, Punkt 12).
# Aufruf von Windows:  wsl.exe -d Ubuntu-24.04 -- bash ~/projekt/scripts/test.sh
# Aufruf in WSL:       bash scripts/test.sh
#
# Die virtuelle Umgebung liegt im WSL-Dateisystem (~/.venvs/ausschreibungen), nicht unter
# /mnt/c, weil Python-Umgebungen auf dem Windows-Laufwerk sehr langsam sind. Die Test-Suite
# läuft offline; sie darf keine Plattform aufrufen (Punkt 8 der Invarianten).
set -euo pipefail

cd "$(dirname "$(readlink -f "$0")")/.."

export UV_PROJECT_ENVIRONMENT="${UV_PROJECT_ENVIRONMENT:-$HOME/.venvs/ausschreibungen}"
export PYTHONDONTWRITEBYTECODE=1
export PATH="$HOME/.local/bin:$PATH"

# Abhängigkeiten exakt nach uv.lock einrichten (lädt nur bei Änderungen am Lock nach).
uv sync --frozen --quiet

exec uv run --frozen pytest "$@"
