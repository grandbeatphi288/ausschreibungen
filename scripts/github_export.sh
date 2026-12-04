#!/usr/bin/env bash
# Nur den Code nach GitHub (Entscheidung des Nutzers 12.11.2026): keine Ergebnisse, keine Aufzeichnungen.
#
#   bash scripts/github_export.sh            # Export-Repository aktualisieren (lokal, ohne Push)
#   bash scripts/github_export.sh --push     # danach nach origin pushen
#
# Das Export-Repository (Standard ~/github/ausschreibungen, Umgebungsvariable GITHUB_EXPORT) hat eine eigene
# Historie: je Aufruf ein Commit mit dem committeten Stand des Projekt-Repositorys (Standard HEAD, Variable
# GITHUB_EXPORT_REF). Autor der Export-Commits beim Anlegen: GITHUB_NAME und GITHUB_EMAIL (sonst Name und Adresse
# des Projekt-Repositorys); für GitHub die noreply-Adresse des Kontos, damit keine private Adresse öffentlich wird. Das Projekt-Repository selbst bleibt unverändert und hat keinen GitHub-Remote; seine
# Historie enthält Fixtures und Messergebnisse und wird nie gepusht.
#
# Enthalten: Paket ausschreibungen/, scripts/, deploy/, config/ (Plattform-Konfigurationen ohne Zugangsdaten),
# tools/ (Server-Konsole für Windows, seit 04.12.2026 auf Wunsch des Nutzers),
# Projektdateien (pyproject.toml, uv.lock, alembic.ini, README.md, Ignore-Dateien).
# Nicht enthalten: tests/ (Testcode mit Werten und Kontaktadressen aus aufgezeichneten Seiten, läuft nur mit
# den Fixtures), tests/fixtures/ und tests/golden/ (Aufzeichnungen der Testphase und daraus übernommene
# Erwartungswerte), Crawler/ (Rohdaten und Recherche), GOALS/, docs/, PROJEKTPLAN.md und weitere
# Arbeitsdokumente mit Befunden und Messwerten.
set -euo pipefail

QUELLE="$(cd "$(dirname "$(readlink -f "$0")")/.." && pwd)"
ZIEL="${GITHUB_EXPORT:-$HOME/github/ausschreibungen}"
REF="${GITHUB_EXPORT_REF:-HEAD}"
PFADE=(ausschreibungen scripts deploy config tools pyproject.toml uv.lock .python-version alembic.ini README.md .gitignore .gitattributes .dockerignore)
# Daten statt Code (27.11.2026): das GeoNames-Ortsverzeichnis (2,3 MB, CC BY 4.0) lädt man selbst, siehe
# config/orte/README.md; ohne diese Ausnahme brach der Export seit dem 25.11. an der Größengrenze ab
OHNE=(config/orte/geonames-plz-de.txt)
MAX_KB=1024

mapfile -d '' alle < <(git -C "$QUELLE" ls-tree -r -z --name-only "$REF" -- "${PFADE[@]}")
dateien=()
for d in "${alle[@]}"; do
  weg=0; for o in "${OHNE[@]}"; do [ "$d" = "$o" ] && weg=1; done
  [ "$weg" = 1 ] || dateien+=("$d")
done
[ "${#dateien[@]}" -gt 0 ] || { echo "keine Dateien für den Export gefunden" >&2; exit 1; }

# Schutz: nichts aus den ausgeschlossenen Bereichen, keine großen Dateien, keine privaten Schlüssel
for d in "${dateien[@]}"; do
  case "$d" in tests*|Crawler*|GOALS*|docs*) echo "ausgeschlossener Pfad im Export: $d" >&2; exit 1 ;; esac
done
if git -C "$QUELLE" grep -l -E 'BEGIN [A-Z ]*PRIVATE KEY' "$REF" -- "${dateien[@]}" >/dev/null; then
  echo "privater Schlüssel in den Exportdateien, Abbruch" >&2; exit 1
fi

if [ ! -d "$ZIEL/.git" ]; then
  mkdir -p "$ZIEL"
  git -C "$ZIEL" init -q -b main
  git -C "$ZIEL" config user.name "${GITHUB_NAME:-$(git -C "$QUELLE" config user.name)}"
  git -C "$ZIEL" config user.email "${GITHUB_EMAIL:-$(git -C "$QUELLE" config user.email)}"
  git -C "$ZIEL" config core.autocrlf false
fi

# Arbeitsbaum des Exports vollständig ersetzen (gelöschte Dateien verschwinden auch dort)
find "$ZIEL" -mindepth 1 -maxdepth 1 ! -name .git -exec rm -rf {} +
git -C "$QUELLE" archive --format=tar "$REF" -- "${dateien[@]}" | tar -x -C "$ZIEL"
# Autor in pyproject.toml = Autor des Export-Repositorys (27.11.2026, Nutzer: Kontoname statt Klarname auf GitHub);
# gilt auch für spätere Aufrufe ohne GITHUB_NAME, weil der Name in der Konfiguration des Exports steht
AUTOR="$(git -C "$ZIEL" config user.name)"
[ -n "$AUTOR" ] && [ -f "$ZIEL/pyproject.toml" ] && sed -i -E "s/^authors = \[\{ name = \"[^\"]*\" \}\]$/authors = [{ name = \"$AUTOR\" }]/" "$ZIEL/pyproject.toml"
gross=$(find "$ZIEL" -path "$ZIEL/.git" -prune -o -type f -size +"${MAX_KB}"k -print)
[ -z "$gross" ] || { echo "Datei größer als $MAX_KB KB im Export: $gross" >&2; exit 1; }

git -C "$ZIEL" add -A
if git -C "$ZIEL" diff --cached --quiet; then
  echo "Export unverändert ($(git -C "$QUELLE" rev-parse --short "$REF"))"
else
  git -C "$ZIEL" commit -q -m "Stand $(git -C "$QUELLE" rev-parse --short "$REF"): $(git -C "$QUELLE" log -1 --format=%s "$REF")"
  echo "Export: $(git -C "$ZIEL" log --oneline -1), $(git -C "$ZIEL" ls-files | wc -l) Dateien, $(du -sh --exclude=.git "$ZIEL" | cut -f1)"
fi

if [ "${1:-}" = "--push" ]; then
  git -C "$ZIEL" remote get-url origin >/dev/null 2>&1 || { echo "kein Remote origin in $ZIEL (git -C $ZIEL remote add origin git@github.com:<konto>/<repo>.git)" >&2; exit 1; }
  git -C "$ZIEL" push -u origin main
fi
