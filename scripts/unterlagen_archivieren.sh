#!/bin/bash
# Vergabeunterlagen abgelaufener, vollständig geladener Verfahren von der schnellen Platte (/srv/ausschreibungen/unterlagen) ins
# Archiv auf dem RAID verschieben (Wunsch des Nutzers 09.12.2026: „archivieren, so dass man trotzdem noch auf sie zugreifen kann“).
#
# Kandidat = Verfahren (familie, schluessel), dessen letzter Versuch „geladen“ war und dessen späteste Frist (Angebots- bzw.
# Teilnahmefrist aller Bekanntmachungen) mehr als --tage Tage zurückliegt. Nach Fristende holt der Unterlagen-Lauf nichts mehr
# (Frist > jetzt + 6 h), der Ordner ändert sich also nicht mehr. Der Ordnername bleibt gleich; die Web-Oberfläche sucht eine Datei
# erst unter /daten/unterlagen, dann unter /daten/unterlagen-archiv (Mount des Archivs im app-Container, nur lesen).
#
# Je Ordner: kopieren, Prüfsummen aller Dateien vergleichen, erst dann umbenennen und die Quelle löschen. Ohne --ausfuehren nur
# Probelauf (Anzahl und Größe). Läuft auf dem Server (Host), nicht im Container.
#
#   scripts/unterlagen_archivieren.sh [--tage N] [--ausfuehren]
set -euo pipefail
QUELLE=/srv/ausschreibungen/unterlagen
ZIEL=${UNTERLAGEN_ARCHIV:-/tank/ausschreibungen-archiv/unterlagen}
TAGE=7
AUSFUEHREN=0
while [ $# -gt 0 ]; do
  case "$1" in
    --ausfuehren) AUSFUEHREN=1 ;;
    --tage) TAGE=${2:-}; shift ;;
    *) echo "unbekannte Option: $1" >&2; exit 2 ;;
  esac
  shift
done
[[ "$TAGE" =~ ^[0-9]+$ ]] || { echo "--tage braucht eine Zahl" >&2; exit 2; }
if [ "$AUSFUEHREN" = 1 ]; then
  [ -d "$ZIEL" ] && [ -w "$ZIEL" ] || { echo "Archiv $ZIEL fehlt oder ist nicht beschreibbar" >&2; exit 1; }
  if pgrep -f "[a]usschreibungen unterlagen" >/dev/null || pgrep -f "[r]sync.*unterlagen" >/dev/null; then
    echo "Unterlagen werden gerade eingetragen oder übertragen – später erneut" >&2; exit 1
  fi
fi
cd "$(dirname "$0")/../deploy"
liste=$(docker compose exec -T postgres sh -c 'psql -At -F "|" -U "$POSTGRES_USER" -d "$POSTGRES_DB"' <<SQL
WITH f AS (
  SELECT u.familie, u.schluessel, max(coalesce(b.angebotsfrist, b.teilnahmefrist)) AS frist
  FROM unterlagen u JOIN bekanntmachung b ON b.quelle = u.quelle AND b.quell_id = u.quell_id GROUP BY 1, 2
)
SELECT u.ordner, u.bytes FROM unterlagen u JOIN f USING (familie, schluessel) JOIN unterlagen_stand s USING (familie, schluessel)
WHERE s.zustand = 'geladen' AND f.frist IS NOT NULL AND f.frist < now() - interval '$TAGE days'
ORDER BY u.ordner;
SQL
)
summe() { (cd "$1" && find . -type f -print0 | sort -z | xargs -0 -r sha256sum); }
n=0; bytes=0; fertig=0; fehler=0
while IFS='|' read -r ordner groesse; do
  [ -n "$ordner" ] || continue
  case "$ordner" in /*|*..*) echo "ungültiger Ordner: $ordner" >&2; fehler=$((fehler + 1)); continue ;; esac
  [ -d "$QUELLE/$ordner" ] || continue  # schon im Archiv
  n=$((n + 1)); bytes=$((bytes + groesse))
  [ "$AUSFUEHREN" = 1 ] || continue
  if [ -e "$ZIEL/$ordner" ]; then echo "schon im Archiv, Quelle bleibt: $ordner" >&2; fehler=$((fehler + 1)); continue; fi
  mkdir -p "$ZIEL/$(dirname "$ordner")"
  neu="$ZIEL/$ordner.neu"
  rm -rf "$neu"
  cp -a "$QUELLE/$ordner" "$neu"
  if [ "$(summe "$QUELLE/$ordner")" = "$(summe "$neu")" ]; then
    mv "$neu" "$ZIEL/$ordner" && rm -rf "${QUELLE:?}/$ordner" && fertig=$((fertig + 1))
  else
    echo "Prüfsummen weichen ab, Quelle bleibt: $ordner" >&2; rm -rf "$neu"; fehler=$((fehler + 1))
  fi
done <<< "$liste"
gb=$(awk -v b="$bytes" 'BEGIN { printf "%.1f", b / 1e9 }')
if [ "$AUSFUEHREN" = 1 ]; then
  echo "archiviert: $fertig von $n Ordnern ($gb GB), Fehler: $fehler; Frist älter als $TAGE Tage"
else
  echo "Probelauf: $n Ordner ($gb GB) würden ins Archiv $ZIEL gehen (Frist älter als $TAGE Tage, zuletzt geladen)"
fi
[ "$fehler" = 0 ]
