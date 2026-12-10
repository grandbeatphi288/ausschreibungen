#!/bin/bash
# Tägliche Sicherung auf das RAID (Wunsch des Nutzers 09.12.2026: „Backups auch dorthin“). Läuft auf dem Server (Host), aufgerufen
# morgens nach dem Unterlagen-Lauf (scripts/unterlagen.sh). Bis dahin gab es nur Sicherungen von Hand auf derselben SSD wie die
# Datenbank (/srv/ausschreibungen/backups).
#
# * Datenbank: pg_dump im Custom-Format nach <Ziel>/db/ausschreibungen-JJJJ-MM-TT.dump (erst .neu, dann umbenennen); behalten werden
#   die letzten 14 Tage und die Sonntage der letzten 8 Wochen.
# * Rohdaten: /srv/ausschreibungen/raw → <Ziel>/raw (nur hinzufügen, nie löschen; Rohdaten werden nie geändert).
# * Unterlagen auf der SSD: → <Ziel>/unterlagen-ssd (Spiegel; was ins Archiv gewandert ist, darf dort weg – höchstens 3.000
#   Löschungen je Lauf, damit ein Fehler auf der SSD den Spiegel nicht leert).
#
#   scripts/server_sicherung.sh [--probelauf]
set -euo pipefail
ZIEL=${SICHERUNG_ZIEL:-/tank/ausschreibungen-backup}
WURZEL=${SERVER_WURZEL:-/srv/ausschreibungen}
PROBE=0
[ "${1:-}" = "--probelauf" ] && PROBE=1
[ -d "$ZIEL" ] && [ -w "$ZIEL" ] || { echo "Sicherungsziel $ZIEL fehlt oder ist nicht beschreibbar" >&2; exit 1; }
mkdir -p "$ZIEL/db" "$ZIEL/raw" "$ZIEL/unterlagen-ssd"
heute=$(date +%F)
cd "$WURZEL/app/deploy"

# 1. Datenbank
dump="$ZIEL/db/ausschreibungen-$heute.dump"
if [ "$PROBE" = 1 ]; then
  echo "Probelauf: Dump nach $dump"
else
  docker compose exec -T postgres sh -c 'pg_dump -Fc -U "$POSTGRES_USER" -d "$POSTGRES_DB"' > "$dump.neu"
  [ -s "$dump.neu" ] && head -c 5 "$dump.neu" | grep -q PGDMP || { echo "Dump leer oder kaputt" >&2; rm -f "$dump.neu"; exit 1; }
  mv "$dump.neu" "$dump"
  echo "Datenbank gesichert: $dump ($(du -h "$dump" | cut -f1))"
  # Aufbewahrung: 14 Tage, dazu Sonntage der letzten 8 Wochen
  for f in "$ZIEL"/db/ausschreibungen-*.dump; do
    tag=$(basename "$f" .dump); tag=${tag#ausschreibungen-}
    [[ "$tag" =~ ^[0-9]{4}-[0-9]{2}-[0-9]{2}$ ]] || continue
    alter=$(( ( $(date -d "$heute" +%s) - $(date -d "$tag" +%s) ) / 86400 ))
    if [ "$alter" -gt 14 ] && { [ "$(date -d "$tag" +%u)" != 7 ] || [ "$alter" -gt 56 ]; }; then rm -f "$f" && echo "alte Sicherung entfernt: $(basename "$f")"; fi
  done
fi

# 2. Rohdaten (nur hinzufügen)
opt=(-a --info=stats1)
[ "$PROBE" = 1 ] && opt+=(-n)
rsync "${opt[@]}" "$WURZEL/raw/" "$ZIEL/raw/" | { grep -E "Number of regular files transferred|Total transferred file size" || true; } | sed 's/^/Rohdaten: /'

# 3. Unterlagen der SSD (Spiegel, Löschungen begrenzt)
rsync "${opt[@]}" --delete --max-delete=3000 "$WURZEL/unterlagen/" "$ZIEL/unterlagen-ssd/" | { grep -E "Number of regular files transferred|Number of deleted files|Total transferred file size" || true; } | sed 's/^/Unterlagen: /'
echo "Sicherung fertig $(date '+%F %T')"
