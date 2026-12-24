#!/usr/bin/env bash
# Tageslauf in WSL (systemd-Timer 11:00, seit 05.12.2026; deploy/wsl/): Plattformen mit `abruf: tag` in der
# Konfiguration inkrementell abrufen, weil ihre Website abends und nachts nicht antwortet. Eingerichtet für den
# DAB-Kommunalbaustein; der erwies sich als IP-Sperre und war vom 05. bis 18.12.2026 pausiert (seitdem im Nachtlauf), der Lauf ist zurzeit leer. Nur Crawl, keine Übergabe: die Rohdateien übergibt der
# nächste Nachtlauf mit allen übrigen (sync nimmt alle unbestätigten Dateien).
#
#   bash scripts/tageslauf.sh            # protokolliert nach ~/daten/logs/tageslauf-<Datum>.log
#
# Je Host eine Kette wie im Nachtlauf (`config --crawlbar --gruppen --tagsueber`), Ketten parallel. Läuft der
# Nachtlauf oder die Unterlagen-Übergabe noch, wartet der Tageslauf nicht, sondern beendet sich (Exit 0).
set -uo pipefail

cd "$(dirname "$(readlink -f "$0")")/.."
export UV_PROJECT_ENVIRONMENT="${UV_PROJECT_ENVIRONMENT:-$HOME/.venvs/ausschreibungen}"
export PATH="$HOME/.local/bin:$PATH"
export PYTHONUNBUFFERED=1
DATEN="${AUSSCHREIBUNGEN_DATEN:-$HOME/daten}"
CRAWL_MINUTEN="${TAGESLAUF_CRAWL_MINUTEN:-90}"
mkdir -p "$DATEN/logs" "$DATEN/state"
LOG="$DATEN/logs/tageslauf-$(date +%Y-%m-%d).log"
exec >>"$LOG" 2>&1

exec 9>"$DATEN/state/tageslauf.lock"
if ! flock -n 9; then
  echo "$(date '+%F %T') Tageslauf läuft bereits, zweiter Start beendet"
  exit 0
fi
# nicht gleichzeitig mit dem Nachtlauf (gemeinsamer Crawl-Status, Übergabe liest die Rohdateien)
if ! flock -n "$DATEN/state/nachtlauf.lock" true; then
  echo "$(date '+%F %T') Nachtlauf läuft noch, Tageslauf ausgelassen"
  exit 0
fi

echo "== Tageslauf gestartet $(date '+%F %T %Z') auf $(hostname)"
cli() { uv run --frozen ausschreibungen "$@"; }

kette() {
  local kennung rc=0
  for kennung in "$@"; do
    echo "== crawl $kennung ($(date '+%T'), höchstens $CRAWL_MINUTEN min)"
    if ! cli crawl "$kennung" --incremental --hoechstens-minuten "$CRAWL_MINUTEN"; then
      echo "crawl $kennung mit Fehler beendet"
      rc=1
    fi
  done
  echo "== Kette fertig ($(date '+%T')) rc=$rc"
  return $rc
}

rc_gesamt=0
gruppen="$(cli config --crawlbar --gruppen --tagsueber)" || { echo "config --crawlbar --gruppen --tagsueber fehlgeschlagen"; exit 1; }
pids=()
while read -r gruppe; do
  [ -n "$gruppe" ] || continue
  # shellcheck disable=SC2086  # eine Zeile = Kennungen durch Leerzeichen getrennt
  ( kette $gruppe 2>&1 | sed -u "s/^/[${gruppe// /+}] /" ) &
  pids+=("$!")
  echo "== Kette $gruppe gestartet ($(date '+%T'))"
done <<<"$gruppen"
for pid in "${pids[@]}"; do
  wait "$pid" || rc_gesamt=1
done
echo "== Tageslauf beendet $(date '+%F %T') rc=$rc_gesamt"
exit $rc_gesamt
