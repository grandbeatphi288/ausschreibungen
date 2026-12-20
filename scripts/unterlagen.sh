#!/usr/bin/env bash
# Vergabeunterlagen laden und übergeben (1.12.2026), täglich 19:05 über systemd (deploy/wsl/). Zeitplan seit 03.12.2026
# (Nutzer: bis etwa 10:00 soll alles fertig sein): Nachtlauf um 19:00, die Unterlagen danach. Der Lauf wartet, bis der
# Nachtlauf dessen Sperre freigibt (Crawl und Übergabe, rund 6 h), lädt dann bis höchstens UNTERLAGEN_LADEN_BIS (09:00)
# und übergibt; während der Übergabe hält er die Sperre des Nachtlaufs, damit niemand währenddessen deployt. Nacheinander
# statt parallel: beide Läufe fragen dieselben Plattformen ab (der Mindestabstand gilt je Prozess), WSL hat 2 Kerne und
# knapp 3 GB, und der Import auf dem Server geht nur einzeln. Von Hand gestartet (tagsüber) lädt er höchstens bis 16:00
# und übergibt nicht zwischen 17:30 und 19:00, damit der Nachtlauf um 19:00 frei ist.
set -uo pipefail
cd "$(dirname "$(readlink -f "$0")")/.."
export UV_PROJECT_ENVIRONMENT="${UV_PROJECT_ENVIRONMENT:-$HOME/.venvs/ausschreibungen}" PATH="$HOME/.local/bin:$PATH" PYTHONUNBUFFERED=1
DATEN="${AUSSCHREIBUNGEN_DATEN:-$HOME/daten}"
mkdir -p "$DATEN/logs" "$DATEN/state"
exec >>"$DATEN/logs/unterlagen-$(date +%F).log" 2>&1
exec 8>"$DATEN/state/unterlagen.lock"
flock -n 8 || { echo "$(date '+%F %T') Unterlagenlauf läuft bereits"; exit 0; }

# nächster Zeitpunkt HH:MM ab jetzt (heute oder morgen), in Sekunden
naechstes() { local t; t=$(date -d "$1" +%s); [ "$t" -le "$(date +%s)" ] && t=$(date -d "tomorrow $1" +%s); echo "$t"; }
ladeende=$(naechstes "${UNTERLAGEN_LADEN_BIS:-09:00}")
vor_nacht=$(naechstes "16:00")
[ "$vor_nacht" -lt "$ladeende" ] && ladeende=$vor_nacht

# wartet auf das Ende des Nachtlaufs (bzw. eines Deploys), hält die Sperre beim Laden aber nicht
warten=$(( ladeende - $(date +%s) - 900 ))
if [ "$warten" -le 0 ] || ! flock -w "$warten" "$DATEN/state/nachtlauf.lock" true; then
  echo "$(date '+%F %T') Nachtlauf läuft noch bis kurz vor dem Ladeende, kein Start"; exit 0
fi
rest=$(( (ladeende - $(date +%s)) / 60 ))
if [ "$rest" -lt 15 ]; then echo "$(date '+%F %T') weniger als 15 min bis zum Ladeende, kein Start"; exit 0; fi
minuten="${UNTERLAGEN_MINUTEN:-480}"
[ "$minuten" -gt "$rest" ] && minuten=$rest
echo "== Unterlagen gestartet $(date '+%F %T'), höchstens $minuten min (Ladeende $(date -d "@$ladeende" '+%F %H:%M'))"
# Wächter (20.12.2026): ein Abruf hing ab 02:52, der Lauf kam nie zur Übergabe. 30 min nach dem Ladeende ist Schluss, was geladen
# ist, wird trotzdem übergeben.
timeout --kill-after=60 "$(( minuten + 30 ))m" uv run --frozen ausschreibungen unterlagen lauf --nur-laden --minuten "$minuten" "$@"
rc=$?
exec 9>"$DATEN/state/nachtlauf.lock"
flock -w 3600 9 || { echo "Sperre belegt, Übergabe beim nächsten Lauf"; exit 1; }
# die Übergabe (höchstens 90 min) darf nicht in den Nachtlauf um 19:00 laufen
if [ "$(date +%H%M)" -ge 1730 ] && [ "$(date +%H%M)" -lt 1900 ]; then echo "zu nah am Nachtlauf, Übergabe beim nächsten Lauf"; exit 1; fi
timeout --kill-after=60 5400 uv run --frozen ausschreibungen unterlagen lauf --nur-uebergabe || rc=1
# 09.12.2026 (Nutzer): danach auf dem Server abgelaufene Unterlagen aufs RAID (Frist + 7 Tage, Ventil 60 % SSD) und tägliche
# Sicherung aufs RAID; die SSH-Sitzung hält den Server wach. Nicht mehr kurz vor dem Nachtlauf.
if [ "$(date +%H%M)" -lt 1700 ]; then
  echo "== Archiv und Sicherung $(date '+%F %T')"
  timeout --kill-after=60 7200 ssh -o BatchMode=yes -o ConnectTimeout=15 -o ServerAliveInterval=60 "${AUSSCHREIBUNGEN_SERVER:-andreas@192.168.2.100}" \
    'bash /srv/ausschreibungen/app/scripts/unterlagen_archivieren.sh --ausfuehren; bash /srv/ausschreibungen/app/scripts/server_sicherung.sh' \
    || { echo "Archiv/Sicherung mit Fehler"; rc=1; }
fi
echo "== Unterlagen beendet $(date '+%F %T') rc=$rc"
exit $rc
