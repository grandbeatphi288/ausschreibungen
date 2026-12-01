#!/usr/bin/env bash
# Läuft AUF srv-main; deploy/deploy.sh ruft es nach dem rsync per SSH auf.
# Aufgaben: deploy/.env anlegen (einmalig, zufälliges Passwort), Verzeichnisse auf der SSD,
# Compose bauen und starten, Alembic-Migration im app-Container, Erweiterungen und Health prüfen.
#
# Aufruf auf dem Server:  bash /srv/ausschreibungen/app/deploy/remote.sh [--no-build]
set -euo pipefail

DEPLOY="$(cd "$(dirname "$(readlink -f "$0")")" && pwd)"
COMPOSE="$DEPLOY/docker-compose.yml"
ENV_DATEI="$DEPLOY/.env"
SERVER_WURZEL=/srv/ausschreibungen
APP_URL=http://192.168.2.100:8000

bauen=1
for arg in "$@"; do
  case "$arg" in
    --no-build) bauen=0 ;;
    *) echo "Unbekannter Parameter: $arg" >&2; exit 2 ;;
  esac
done

# .env nur anlegen, wenn sie fehlt oder kein Passwort enthält (eine vorhandene Datei mit Passwort
# wird nie überschrieben, sonst wäre die Datenbank nicht mehr erreichbar). Schreiben über eine
# Temp-Datei, damit ein Abbruch keine leere .env hinterlässt.
if ! grep -q '^POSTGRES_PASSWORD=..*' "$ENV_DATEI" 2>/dev/null; then
  umask 077
  passwort="$(openssl rand -hex 24)"
  sed "s/^POSTGRES_PASSWORD=.*/POSTGRES_PASSWORD=$passwort/" "$DEPLOY/.env.example" > "$ENV_DATEI.tmp"
  grep -q '^POSTGRES_PASSWORD=..*' "$ENV_DATEI.tmp"
  mv "$ENV_DATEI.tmp" "$ENV_DATEI"
  echo "deploy/.env neu angelegt (zufälliges Passwort, bleibt auf dem Server)"
fi
set -a
# shellcheck disable=SC1090
. "$ENV_DATEI"
set +a
: "${POSTGRES_USER:?}" "${POSTGRES_DB:?}"

mkdir -p "$SERVER_WURZEL"/postgres "$SERVER_WURZEL"/raw/incoming "$SERVER_WURZEL"/raw/archive "$SERVER_WURZEL"/backups "$SERVER_WURZEL"/unterlagen/_listen

dc() { docker compose -f "$COMPOSE" "$@"; }

dc config --quiet

if [ "$bauen" = 1 ]; then
  echo "== Bauen (app)"
  dc build --pull app
fi

echo "== Starten"
dc up -d --wait --wait-timeout 300

echo "== Migration"
dc exec -T app ausschreibungen db upgrade
dc exec -T app ausschreibungen db status

echo "== Erweiterungen"
erweiterungen="$(dc exec -T postgres psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -tAc \
  "select extname || ' ' || extversion from pg_extension where extname in ('pg_trgm', 'vector', 'unaccent') order by 1")"
echo "$erweiterungen"
if ! grep -q '^pg_trgm ' <<< "$erweiterungen" || ! grep -q '^vector ' <<< "$erweiterungen"; then
  echo "pg_trgm oder vector fehlt in $POSTGRES_DB" >&2
  exit 1
fi

echo "== Dienste"
dc ps

echo "== Health ($APP_URL/health)"
if command -v curl >/dev/null; then
  curl -fsS "$APP_URL/health"; echo
else
  python3 -c "import urllib.request; print(urllib.request.urlopen('$APP_URL/health', timeout=5).read().decode())"
fi
