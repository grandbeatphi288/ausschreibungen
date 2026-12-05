#!/usr/bin/env bash
# Richtet den systemd-Timer für den Nachtlauf in WSL ein (Phase 5). Aufruf in WSL im Projektordner:
#
#   bash deploy/wsl/install-timer.sh            # installieren bzw. aktualisieren
#   bash deploy/wsl/install-timer.sh --remove   # Timer und Dienst entfernen
#
# Voraussetzungen: systemd in WSL (/etc/wsl.conf: [boot] systemd=true), sudo ohne Passwort.
# Die Unit-Dateien in diesem Ordner enthalten Platzhalter (@USER@, @HOME@, @PROJEKT@), die hier
# ersetzt werden; die Vorlagen bleiben rechnerunabhängig.
set -euo pipefail

# Logische Pfade (kein readlink -f): ~/projekt ist ein Symlink auf /mnt/c/…/Ausschreibungen, und
# der aufgelöste Windows-Pfad enthält ein Leerzeichen; die Unit zitiert den Pfad in ExecStart.
HIER="$(cd "$(dirname "$0")" && pwd)"
PROJEKT="$(cd "$HIER/../.." && pwd)"
ZIEL=/etc/systemd/system

if [ "${1:-}" = "--remove" ]; then
  sudo systemctl disable --now ausschreibungen-nacht.timer ausschreibungen-unterlagen.timer ausschreibungen-tag.timer 2>/dev/null || true
  for unit in nacht unterlagen tag; do
    sudo rm -f "$ZIEL/ausschreibungen-$unit.timer" "$ZIEL/ausschreibungen-$unit.service"
  done
  sudo systemctl daemon-reload
  echo "Timer entfernt"
  exit 0
fi

# Tageslauf (05.12.2026): Plattformen mit `abruf: tag`, scripts/tageslauf.sh
for unit in ausschreibungen-nacht.service ausschreibungen-nacht.timer ausschreibungen-unterlagen.service ausschreibungen-unterlagen.timer ausschreibungen-tag.service ausschreibungen-tag.timer; do
  sed -e "s|@USER@|$USER|g" -e "s|@HOME@|$HOME|g" -e "s|@PROJEKT@|$PROJEKT|g" "$HIER/$unit" | sudo tee "$ZIEL/$unit" >/dev/null
done
sudo systemctl daemon-reload
sudo systemctl enable --now ausschreibungen-nacht.timer ausschreibungen-unterlagen.timer ausschreibungen-tag.timer
systemctl list-timers --no-pager ausschreibungen-nacht.timer
echo "Nächster Lauf: $(systemctl show ausschreibungen-nacht.timer -p NextElapseUSecRealtime --value)"
echo "Protokoll: ${AUSSCHREIBUNGEN_DATEN:-$HOME/daten}/logs/nachtlauf-<Datum>.log; manuell starten: sudo systemctl start ausschreibungen-nacht.service"
