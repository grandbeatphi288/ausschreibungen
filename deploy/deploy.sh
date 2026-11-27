#!/usr/bin/env bash
# Rollt das Repository auf srv-main aus (GOAL.md Abschnitt 2, Phase 4). Läuft in WSL.
#
#   bash deploy/deploy.sh [--no-wake] [--no-build] [--keep-awake]
#
# Schritte: Server wecken (wake-srv --wait), Sperrdatei setzen, Repository per rsync nach
# /srv/ausschreibungen/app spiegeln, deploy/remote.sh auf dem Server ausführen (Compose bauen,
# starten, migrieren, prüfen), Sperrdatei wieder entfernen, sofern dieses Skript sie gesetzt hat.
#   --no-wake     Server nicht wecken (läuft bereits)
#   --no-build    app-Image nicht neu bauen (nur Code spiegeln und Dienste neu starten)
#   --keep-awake  Sperrdatei am Ende stehen lassen (z. B. um die Oberfläche zu testen)
set -euo pipefail

ZIEL="${AUSSCHREIBUNGEN_SERVER:-andreas@192.168.2.100}"
SERVER_WURZEL=/srv/ausschreibungen
APP="$SERVER_WURZEL/app"
SPERRE="$SERVER_WURZEL/.keep-awake"
WAKE="$HOME/.local/bin/wake-srv"

cd "$(dirname "$(readlink -f "$0")")/.."

wecken=1; bauen=1; sperre_halten=0
for arg in "$@"; do
  case "$arg" in
    --no-wake) wecken=0 ;;
    --no-build) bauen=0 ;;
    --keep-awake) sperre_halten=1 ;;
    *) echo "Unbekannter Parameter: $arg" >&2; exit 2 ;;
  esac
done

ssh_() { ssh -o BatchMode=yes -o ConnectTimeout=10 "$ZIEL" "$@"; }

if [ "$wecken" = 1 ]; then
  echo "== Server wecken"
  "$WAKE" --wait
fi

echo "== Sperrdatei"
sperre_von_uns=0
if ssh_ test -e "$SPERRE"; then
  echo "$SPERRE war bereits gesetzt, bleibt unverändert"
else
  ssh_ touch "$SPERRE"
  sperre_von_uns=1
  echo "$SPERRE gesetzt"
fi
aufraeumen() {
  if [ "$sperre_von_uns" = 1 ] && [ "$sperre_halten" = 0 ]; then
    ssh_ rm -f "$SPERRE" && echo "== Sperrdatei entfernt"
  elif [ "$sperre_halten" = 1 ]; then
    echo "== Sperrdatei bleibt gesetzt (--keep-awake); entfernen mit: ssh $ZIEL rm $SPERRE"
  fi
}
trap aufraeumen EXIT

echo "== Repository nach $ZIEL:$APP spiegeln"
# .gitignore-Regeln gelten auch für rsync (keine Datenbanken, Logs, .env); .git und die fremden
# Vorarbeiten unter Crawler/ bleiben auf dem Notebook. Ausgeschlossene Dateien werden auf dem
# Server nicht gelöscht (deploy/.env, deploy/AUSGEROLLT). Bei rsync gewinnt die erste passende
# Regel (anders als bei Git), deshalb steht die Vorlage deploy/.env.example als Include vor dem
# .gitignore-Filter, der sonst mit `.env.*` zuerst träfe.
rsync -az --delete --info=stats1 \
  --include=/deploy/.env.example \
  --filter=':- .gitignore' \
  --exclude .git --exclude Crawler/ --exclude deploy/AUSGEROLLT \
  ./ "$ZIEL:$APP/"
commit="$(git rev-parse --short HEAD 2>/dev/null || echo unbekannt)"
ssh_ "printf '%s %s\n' '$commit' \"\$(date '+%Y-%m-%d %H:%M:%S %Z')\" > $APP/deploy/AUSGEROLLT"
echo "Stand $commit"

echo "== Auf dem Server: bauen, starten, migrieren, prüfen"
if [ "$bauen" = 1 ]; then
  ssh_ bash "$APP/deploy/remote.sh"
else
  ssh_ bash "$APP/deploy/remote.sh" --no-build
fi
echo "== Ausrollen abgeschlossen"
