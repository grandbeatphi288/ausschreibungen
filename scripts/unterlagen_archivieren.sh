#!/bin/bash
# Vergabeunterlagen abgelaufener Verfahren von der schnellen Platte (/srv/ausschreibungen/unterlagen, SSD) ins Archiv auf dem RAID
# verschieben (Wunsch des Nutzers 09.12.2026: „archivieren, so dass man trotzdem noch auf sie zugreifen kann“; „so viel wie möglich
# auf der SSD, Frist so, dass die Platte sicher nicht voll läuft“).
#
# Regel: Verfahren (familie, schluessel), deren späteste Frist (Angebots- bzw. Teilnahmefrist aller Bekanntmachungen) mehr als
# --tage Tage (Standard 7) zurückliegt, gehen ins Archiv. Nach Fristende holt der Unterlagen-Lauf nichts mehr (Frist > jetzt + 6 h),
# der Ordner ändert sich also nicht mehr. Sicherheitsventil --bis-prozent P (Standard 60): liegt die SSD danach noch über P %,
# wandern weitere abgelaufene Verfahren (älteste Frist zuerst) ins Archiv, bis sie unter P − 5 % liegt. Laufende Verfahren
# bleiben immer auf der SSD. Messung 09.12.2026: 15–20 GB neue Unterlagen je Tag, im Mittel 24 Tage vom Laden bis zur Frist.
#
# Der Ordnername bleibt gleich; die Datenbank (Suche, Dashboard, Detailseite) bleibt unverändert auf der SSD, nur die Dateien
# liegen im Archiv. Die Web-Oberfläche sucht eine Datei erst unter /daten/unterlagen, dann unter /daten/unterlagen-archiv (Mount
# des Archivs im app-Container, nur lesen) – das Archiv wird also nur beim Herunterladen gelesen.
#
# Je Ordner: kopieren, Prüfsummen aller Dateien vergleichen, erst dann umbenennen und die Quelle löschen. Ohne --ausfuehren nur
# Probelauf (Anzahl und Größe). Läuft auf dem Server (Host), nicht im Container.
#
#   scripts/unterlagen_archivieren.sh [--tage N] [--bis-prozent P] [--ausfuehren]
set -euo pipefail
QUELLE=${UNTERLAGEN_QUELLE:-/srv/ausschreibungen/unterlagen}
ZIEL=${UNTERLAGEN_ARCHIV:-/tank/ausschreibungen-archiv/unterlagen}
SPIEGEL=${UNTERLAGEN_SPIEGEL-/tank/ausschreibungen-backup/unterlagen-ssd}  # leer: Spiegel nicht anfassen
TAGE=7
BIS_PROZENT=60
AUSFUEHREN=0
while [ $# -gt 0 ]; do
  case "$1" in
    --ausfuehren) AUSFUEHREN=1 ;;
    --tage) TAGE=${2:-}; shift ;;
    --bis-prozent) BIS_PROZENT=${2:-}; shift ;;
    *) echo "unbekannte Option: $1" >&2; exit 2 ;;
  esac
  shift
done
[[ "$TAGE" =~ ^[0-9]+$ ]] || { echo "--tage braucht eine Zahl" >&2; exit 2; }
[[ "$BIS_PROZENT" =~ ^[0-9]+$ ]] && [ "$BIS_PROZENT" -le 95 ] || { echo "--bis-prozent braucht eine Zahl bis 95 (0 = aus)" >&2; exit 2; }
if [ "$AUSFUEHREN" = 1 ]; then
  [ -d "$ZIEL" ] && [ -w "$ZIEL" ] || { echo "Archiv $ZIEL fehlt oder ist nicht beschreibbar" >&2; exit 1; }
  if pgrep -f "[a]usschreibungen unterlagen" >/dev/null || pgrep -f "[r]sync.*unterlagen/" >/dev/null; then
    echo "Unterlagen werden gerade eingetragen oder übertragen – später erneut" >&2; exit 1
  fi
fi

belegt() { df -P "$QUELLE" | awk 'NR==2 { sub("%", "", $5); print $5 }'; }
gesamt() { df -P -B1 "$QUELLE" | awk 'NR==2 { print $2 }'; }

# alle abgelaufenen Verfahren, älteste Frist zuerst: Ordner|Bytes|Tage seit der Frist
if [ -n "${UNTERLAGEN_LISTE:-}" ]; then
  liste=$(cat "$UNTERLAGEN_LISTE")  # Tests
else
  cd "$(dirname "$0")/../deploy"
  liste=$(docker compose exec -T postgres sh -c 'psql -At -F "|" -U "$POSTGRES_USER" -d "$POSTGRES_DB"' <<'SQL'
WITH f AS (
  SELECT u.familie, u.schluessel, max(coalesce(b.angebotsfrist, b.teilnahmefrist)) AS frist
  FROM unterlagen u JOIN bekanntmachung b ON b.quelle = u.quelle AND b.quell_id = u.quell_id GROUP BY 1, 2
)
SELECT u.ordner, u.bytes, floor(extract(epoch FROM now() - f.frist) / 86400)::int FROM unterlagen u JOIN f USING (familie, schluessel)
WHERE f.frist IS NOT NULL AND f.frist < now()
ORDER BY f.frist, u.ordner;
SQL
)
fi

summe() { (cd "$1" && find . -type f -print0 | sort -z | xargs -0 -r sha256sum); }
fertig=0; fehler=0; n1=0; b1=0; n2=0; b2=0; gespiegelt=0
# Spiegel der SSD in der täglichen Sicherung (server_sicherung.sh): der archivierte Ordner liegt dort noch. Bisher löschte ihn erst die
# Sicherung, höchstens 3.000 Dateien je Lauf – nach 707 archivierten Ordnern (23.12.2026) brach sie an der Grenze ab (524 übrig, alle
# gleich im Archiv). Jetzt entfernt ihn schon das Archivieren, wenn er genau dem Archiv gleicht; die Grenze bleibt für echte Fehler.
spiegel_raeumen() {  # $1 Ordner; liefert immer 0
  local s="$SPIEGEL/$1"
  [ -n "$SPIEGEL" ] && [ -d "$s" ] || return 0
  if [ "$(summe "$s")" = "$(summe "$ZIEL/$1")" ]; then rm -rf "${s:?}" && gespiegelt=$((gespiegelt + 1)); fi
  return 0
}
verschieben() {  # $1 Ordner; Rückgabe 0 = verschoben
  local ordner=$1 neu
  if [ -e "$ZIEL/$ordner" ]; then echo "schon im Archiv, Quelle bleibt: $ordner" >&2; fehler=$((fehler + 1)); return 1; fi
  mkdir -p "$ZIEL/$(dirname "$ordner")"
  neu="$ZIEL/$ordner.neu"
  rm -rf "$neu"
  cp -a "$QUELLE/$ordner" "$neu"
  if [ "$(summe "$QUELLE/$ordner")" = "$(summe "$neu")" ]; then
    mv "$neu" "$ZIEL/$ordner" && rm -rf "${QUELLE:?}/$ordner" && fertig=$((fertig + 1)) && spiegel_raeumen "$ordner" && return 0
  fi
  echo "Prüfsummen weichen ab, Quelle bleibt: $ordner" >&2; rm -rf "$neu"; fehler=$((fehler + 1)); return 1
}

# Stufe 1: Frist älter als --tage
rest=()
while IFS='|' read -r ordner groesse tage; do
  [ -n "$ordner" ] || continue
  case "$ordner" in /*|*..*) echo "ungültiger Ordner: $ordner" >&2; fehler=$((fehler + 1)); continue ;; esac
  [ -d "$QUELLE/$ordner" ] || continue  # schon im Archiv
  if [ "$tage" -gt "$TAGE" ]; then
    n1=$((n1 + 1)); b1=$((b1 + groesse))
    [ "$AUSFUEHREN" = 1 ] && verschieben "$ordner" || true
  else
    rest+=("$ordner|$groesse")
  fi
done <<< "$liste"

# Stufe 2 (Sicherheitsventil): SSD über --bis-prozent → weitere abgelaufene, älteste zuerst, bis unter BIS_PROZENT − 5
ventil=""
if [ "$BIS_PROZENT" -gt 0 ]; then
  jetzt=$(belegt)
  if [ "$AUSFUEHREN" = 1 ] && [ "$(belegt)" -gt "$BIS_PROZENT" ]; then
    for e in "${rest[@]}"; do
      [ "$(belegt)" -lt $((BIS_PROZENT - 5)) ] && break
      if verschieben "${e%%|*}"; then n2=$((n2 + 1)); b2=$((b2 + ${e##*|})); fi
    done
  elif [ "$AUSFUEHREN" = 0 ] && [ "$jetzt" -gt "$BIS_PROZENT" ]; then
    # Probelauf: so viel, wie bis BIS_PROZENT − 5 frei werden muss (Stufe 1 schon abgezogen)
    noetig=$(( (jetzt - BIS_PROZENT + 5) * $(gesamt) / 100 - b1 ))
    for e in "${rest[@]}"; do
      [ "$noetig" -le 0 ] && break
      n2=$((n2 + 1)); b2=$((b2 + ${e##*|})); noetig=$((noetig - ${e##*|}))
    done
  fi
  ventil=", SSD vorher $jetzt %, nachher $(belegt) % (Ventil ab $BIS_PROZENT %: $n2 Ordner, $(awk -v b="$b2" 'BEGIN { printf "%.1f", b / 1e9 }') GB)"
fi

gb=$(awk -v b="$b1" 'BEGIN { printf "%.1f", b / 1e9 }')
if [ "$AUSFUEHREN" = 1 ]; then
  echo "archiviert: $fertig Ordner (Frist älter als $TAGE Tage: $n1, $gb GB)$ventil; aus dem Sicherungsspiegel entfernt: $gespiegelt; Fehler: $fehler"
else
  echo "Probelauf: $n1 Ordner ($gb GB) mit Frist älter als $TAGE Tage würden ins Archiv $ZIEL gehen$ventil"
fi
[ "$fehler" = 0 ]
