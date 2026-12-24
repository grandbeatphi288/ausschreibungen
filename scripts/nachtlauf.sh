#!/usr/bin/env bash
# Nächtlicher Lauf in WSL (systemd-Timer 19:00 seit 03.12.2026, vorher 03:00; deploy/wsl/): alle crawlbaren Plattformen
# inkrementell abrufen, fehlende Bekanntmachungs-PDFs nachladen (volltext-nachladen), dann die
# Rohdateien an den Server übergeben (weckt ihn), dann bestätigte
# Rohdateien nach der Vorhaltefrist aufräumen. GOAL.md Abschnitt 6, Phase 5.
#
#   bash scripts/nachtlauf.sh            # protokolliert nach ~/daten/logs/nachtlauf-<Datum>.log
#
# Parallel (11.11.2026): Engpass ist der Mindestabstand je Website (1 s bzw. 5 s), nicht das
# Notebook. Die Plattformen laufen deshalb als parallele Ketten (crawl, danach volltext-nachladen),
# je Host eine Kette (`config --crawlbar --gruppen`), sodass kein Host mehr Anfragen bekommt als
# vorher. Höchstens NACHTLAUF_PARALLEL Ketten gleichzeitig (Standard 12). Jede Protokollzeile trägt
# die Kennung der Kette als Präfix. Übergabe und Aufräumen starten erst, wenn alle Ketten fertig sind.
#
# Exit 0, wenn Crawl und Übergabe ohne Fehler liefen; sonst 1. Ein zweiter Start, solange ein
# Lauf aktiv ist, beendet sich sofort (flock).
set -uo pipefail

cd "$(dirname "$(readlink -f "$0")")/.."
export UV_PROJECT_ENVIRONMENT="${UV_PROJECT_ENVIRONMENT:-$HOME/.venvs/ausschreibungen}"
export PATH="$HOME/.local/bin:$PATH"
# Ausgabe sofort ins Protokoll (12.11.2026: beim Abbruch durch das Dienstlimit fehlten die gepufferten
# Zeilen von Übergabe, Import und Validierung)
export PYTHONUNBUFFERED=1
DATEN="${AUSSCHREIBUNGEN_DATEN:-$HOME/daten}"
PARALLEL="${NACHTLAUF_PARALLEL:-12}"
# Zeitfenster der ganzen Nacht für Crawl und Nachladen (Welle 3, 11.11.2026: rund 46 Plattformen): später
# startende Ketten bekommen nur die verbleibende Zeit; danach bleibt Zeit für Übergabe, Import und
# Validierung (rund 45 min). Der Dienst endet spätestens nach 8 h (TimeoutStartSec, 12.11.2026 von 4 h erhöht).
FENSTER_MINUTEN="${NACHTLAUF_FENSTER_MINUTEN:-240}"
ENDE=$(( $(date +%s) + FENSTER_MINUTEN * 60 ))
# Zeitbudget je Crawl (11.11.2026): ein Rückstand (Erstimport, Ausfall) wird über mehrere Nächte
# abgearbeitet, statt die Übergabe aller anderen Plattformen zu verzögern. 12.11.2026: von 90 auf 180 min
# erhöht (Erstimporte; Notebook mit CPU unter 70 % und RAM unter 1,2 GB weit unter der Grenze).
CRAWL_MINUTEN="${NACHTLAUF_CRAWL_MINUTEN:-180}"
# Längeres Budget (08.12.2026, Nutzerentscheidung): ratssysteme-sessionnet erreichte jede Nacht die 180 min und ließ
# rund 1.300 Aufträge liegen (Komm.ONE verbietet paralleles Abrufen). Diese Crawls bekommen LANG_MINUTEN und dürfen
# bis zu LANG_ZUSATZ_MINUTEN über das Zeitfenster der Nacht hinaus laufen. Übergabe und Import warten auf alle Ketten
# und beginnen dann gegen 23:30 statt 22:30; der Nachtlauf endet gegen 01:00, die Unterlagen laufen danach bis 09:00.
LANGE_CRAWLS=" ${NACHTLAUF_LANGE_CRAWLS-ratssysteme-sessionnet} "
LANG_MINUTEN="${NACHTLAUF_LANG_MINUTEN:-240}"
LANG_ZUSATZ_MINUTEN="${NACHTLAUF_LANG_ZUSATZ_MINUTEN:-60}"
NACHLADEN_MINUTEN="${NACHTLAUF_NACHLADEN_MINUTEN:-60}"
mkdir -p "$DATEN/logs" "$DATEN/state"
LOG="$DATEN/logs/nachtlauf-$(date +%Y-%m-%d).log"
exec >>"$LOG" 2>&1

exec 9>"$DATEN/state/nachtlauf.lock"
if ! flock -n 9; then
  echo "$(date '+%F %T') Nachtlauf läuft bereits, zweiter Start beendet"
  exit 0
fi

echo "== Nachtlauf gestartet $(date '+%F %T %Z') auf $(hostname), bis zu $PARALLEL Ketten parallel"
rc_gesamt=0
cli() { uv run --frozen ausschreibungen "$@"; }

# Bekanntmachungs-PDFs (Volltext, 10.11.2026): was beim Abruf scheiterte und die subreport-PDFs zu
# neuen Übernahmen des Datenservice. Ein Fehler hier hält die Übergabe nicht auf.
VOLLTEXT=" doe dtvp meinauftrag-rib vergabe-niedersachsen bayvebe deutsche-evergabe service-bund "

# Eine Kette: die Plattformen eines Hosts nacheinander. Exit 1, wenn ein Crawl fehlschlug.
kette() {
  local kennung rc=0 rc_crawl
  for kennung in "$@"; do
    grenze=$CRAWL_MINUTEN
    ende=$ENDE
    case "$LANGE_CRAWLS" in
      *" $kennung "*) grenze=$LANG_MINUTEN; ende=$(( ENDE + LANG_ZUSATZ_MINUTEN * 60 )) ;;
    esac
    rest=$(( (ende - $(date +%s)) / 60 ))
    if [ "$rest" -lt 5 ]; then
      echo "== crawl $kennung übersprungen: Zeitfenster der Nacht erschöpft ($(date '+%T'))"
      continue
    fi
    minuten=$(( rest < grenze ? rest : grenze ))
    echo "== crawl $kennung ($(date '+%T'), höchstens $minuten min)"
    cli crawl "$kennung" --incremental --hoechstens-minuten "$minuten"
    rc_crawl=$?
    if [ "$rc_crawl" -ne 0 ]; then
      echo "crawl $kennung mit Fehler beendet (rc=$rc_crawl)"
      rc=1
    fi
    case "$VOLLTEXT" in
      *" $kennung "*)
        rest=$(( (ENDE - $(date +%s)) / 60 ))
        [ "$rest" -ge 5 ] || { echo "== volltext-nachladen $kennung übersprungen: Zeitfenster erschöpft"; continue; }
        minuten=$(( rest < NACHLADEN_MINUTEN ? rest : NACHLADEN_MINUTEN ))
        echo "== volltext-nachladen $kennung ($(date '+%T'), höchstens $minuten min)"
        cli volltext-nachladen "$kennung" --hoechstens-minuten "$minuten" | grep -E '^(Volltext-Nachladen|  Abbruch)' || echo "volltext-nachladen $kennung mit Fehler beendet"
        ;;
    esac
    case "$VERFAHREN" in
      *" $kennung "*)
        rest=$(( (ENDE - $(date +%s)) / 60 ))
        [ "$rest" -ge 5 ] || { echo "== verfahren-nachladen $kennung übersprungen: Zeitfenster erschöpft"; continue; }
        minuten=$(( rest < NACHLADEN_MINUTEN ? rest : NACHLADEN_MINUTEN ))
        echo "== verfahren-nachladen $kennung ($(date '+%T'), höchstens $minuten min)"
        cli verfahren-nachladen "$kennung" --hoechstens-minuten "$minuten" | grep -E '^(Verfahrensangaben-Nachladen|  Abbruch)' || echo "verfahren-nachladen $kennung mit Fehler beendet"
        ;;
    esac
  done
  echo "== Kette fertig ($(date '+%T')) rc=$rc"
  return $rc
}

gruppen="$(cli config --crawlbar --gruppen)" || { echo "config --crawlbar --gruppen fehlgeschlagen"; gruppen=""; rc_gesamt=1; }
# Verfahrensangaben (cosinex, 12.11.2026): Bestand nachladen, neue bringt der Crawl mit
VERFAHREN=" $(cli config --crawlbar --verfahrensangaben | tr '\n' ' ') "
# Startreihenfolge täglich rotieren: reicht das Zeitfenster nicht für alle (Erstimporte), fallen nicht jede
# Nacht dieselben Plattformen hinten heraus. NACHTLAUF_ROTATION=0 schaltet das ab (Tests).
if [ "${NACHTLAUF_ROTATION:-1}" != "0" ] && [ -n "$gruppen" ]; then
  gruppen="$(printf '%s\n' "$gruppen" | awk -v k="$((10#$(date +%j)))" 'NF {a[n++]=$0} END {for (i = 0; i < n; i++) print a[(i + k) % n]}')"
fi
declare -A kette_von=()
fertig_melden() {
  # wartet auf die nächste fertige Kette (bash ≥ 5.1: wait -n -p)
  local pid rc
  wait -n -p pid
  rc=$?
  if [ -z "${pid:-}" ]; then
    # kein Kindprozess mehr (sollte nicht vorkommen): nicht endlos warten
    echo "== wait ohne Kette (rc=$rc), ${#kette_von[@]} Kette(n) gelten als beendet"
    kette_von=()
    rc_gesamt=1
    return
  fi
  if [ "$rc" -ne 0 ]; then
    echo "== Kette ${kette_von[$pid]} mit Fehler beendet (rc=$rc)"
    rc_gesamt=1
  fi
  unset "kette_von[$pid]"
}
while read -r gruppe; do
  [ -n "$gruppe" ] || continue
  while [ "${#kette_von[@]}" -ge "$PARALLEL" ]; do fertig_melden; done
  # shellcheck disable=SC2086  # eine Zeile = Kennungen durch Leerzeichen getrennt
  ( kette $gruppe 2>&1 | sed -u "s/^/[${gruppe// /+}] /" ) &
  kette_von[$!]="$gruppe"
  echo "== Kette $gruppe gestartet ($(date '+%T'))"
done <<<"$gruppen"
while [ "${#kette_von[@]}" -gt 0 ]; do fertig_melden; done
echo "== alle Ketten fertig ($(date '+%T'))"
# Sperrgedächtnis (03.12.2026): welche Hosts uns sperren und bis zur nächsten Probe ausgelassen werden
echo "== sperren"
cli sperren || echo "sperren mit Fehler beendet"
# Gewinner der Zuschlagsmeldungen …/awardnotice (11.12.2026, Nutzer: „Ja, probieren“): Zuschlagsliste der Deutschen eVergabe über die
# anonyme Sitzung der Bieteranwendung; rund 10 Abrufe. Ein Fehler hier lässt den Nachtlauf weiterlaufen (Gewinner kommen dann morgen).
echo "== zuschlag-nachladen ($(date '+%T'))"
cli zuschlag-nachladen | grep -E '^(Zuschlag-Nachladen|  Abbruch)' || echo "zuschlag-nachladen mit Fehler beendet"

echo "== sync ($(date '+%T'))"
cli sync --modus zeitplan
rc=$?
if [ "$rc" -ne 0 ]; then
  echo "sync mit Fehler beendet (rc=$rc)"
  rc_gesamt=1
fi

# Einfache DAB-Links (23.12.2026): Vergabenummern mit nur Kurztext für den nächsten Lauf von dab-kommunal; der Server ist noch wach.
# Ein Fehler lässt die letzte Liste liegen.
echo "== dab-links ($(date '+%T'))"
cli dab-links holen || echo "dab-links mit Fehler beendet, die letzte Liste bleibt"

echo "== cleanup ($(date '+%T'))"
# 16.12.2026: ohne --no-wake. Seit 13.12. gibt es Rohdateien über der Vorhaltefrist, und der Server hatte sich nach der Übergabe
# (Sperrdatei entfernt) bis zum Aufräumen schon abgeschaltet: Archivprüfung per ssh „Connection timed out“. cleanup weckt ihn
# jetzt selbst (wake-srv --wait), aber nur, wenn es Kandidaten gibt.
# 17.12.2026: vom Nutzer freigegeben (Probelauf der Nacht 16./17.12.: 66.881 Kandidaten, alle im Server-Archiv). Gelöscht wird
# nur, was im Server-Archiv liegt; der Rest bleibt.
cli cleanup || echo "cleanup mit Fehler beendet (rc=$?), Rohdateien bleiben"

echo "== Nachtlauf beendet $(date '+%F %T') rc=$rc_gesamt"
exit $rc_gesamt
