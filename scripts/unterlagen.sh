#!/usr/bin/env bash
# Vergabeunterlagen laden und übergeben (1.12.2026), täglich 11:30 über systemd (deploy/wsl/). Getrennt vom Nachtlauf:
# startet nicht, solange der läuft, lädt höchstens bis 23:00 und hält während der Übergabe dessen Sperre, damit
# niemand währenddessen deployt. Nach 00:30 wird nicht mehr übergeben; der Nachtlauf um 03:00 hat Vorrang.
set -uo pipefail
cd "$(dirname "$(readlink -f "$0")")/.."
export UV_PROJECT_ENVIRONMENT="${UV_PROJECT_ENVIRONMENT:-$HOME/.venvs/ausschreibungen}" PATH="$HOME/.local/bin:$PATH" PYTHONUNBUFFERED=1
DATEN="${AUSSCHREIBUNGEN_DATEN:-$HOME/daten}"
mkdir -p "$DATEN/logs" "$DATEN/state"
exec >>"$DATEN/logs/unterlagen-$(date +%F).log" 2>&1
exec 8>"$DATEN/state/unterlagen.lock"
flock -n 8 || { echo "$(date '+%F %T') Unterlagenlauf läuft bereits"; exit 0; }
# wartet auf das Ende von Nachtlauf oder Deploy, hält die Sperre beim Laden aber nicht
flock -w 7200 "$DATEN/state/nachtlauf.lock" true || { echo "$(date '+%F %T') Nachtlauf läuft noch, kein Start"; exit 0; }
grenze=$(date -d '23:00' +%s); rest=$(( (grenze - $(date +%s)) / 60 ))
if [ "$rest" -lt 15 ] || [ "$(date +%-H)" -lt 8 ]; then echo "$(date '+%F %T') außerhalb des Fensters (8 bis 23 Uhr)"; exit 0; fi
minuten="${UNTERLAGEN_MINUTEN:-480}"
[ "$minuten" -gt "$rest" ] && minuten=$rest
echo "== Unterlagen gestartet $(date '+%F %T'), höchstens $minuten min"
uv run --frozen ausschreibungen unterlagen lauf --nur-laden --minuten "$minuten" "$@"
rc=$?
exec 9>"$DATEN/state/nachtlauf.lock"
flock -w 3600 9 || { echo "Sperre belegt, Übergabe beim nächsten Lauf"; exit 1; }
if [ "$(date +%H%M)" -ge 0030 ] && [ "$(date +%H%M)" -lt 0800 ]; then echo "zu nah am Nachtlauf, Übergabe beim nächsten Lauf"; exit 1; fi
timeout --kill-after=60 5400 uv run --frozen ausschreibungen unterlagen lauf --nur-uebergabe || rc=1
echo "== Unterlagen beendet $(date '+%F %T') rc=$rc"
exit $rc
