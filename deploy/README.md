# Deployment auf srv-main

| Datei | Zweck |
|---|---|
| `docker-compose.yml` | Dienste `postgres` (pgvector/pgvector:pg16, Daten `/srv/ausschreibungen/postgres`, Port nur 127.0.0.1:5432) und `app` (dieses Repository, Port 192.168.2.100:8000) |
| `Dockerfile` | app-Image: python:3.12-slim + uv, `uv sync --frozen --no-dev`, läuft als uid 1000; kein torch (falls nötig nur aus dem CPU-Index von pytorch.org) |
| `postgres-init/01-erweiterungen.sql` | aktiviert pg_trgm, vector, unaccent beim ersten Start |
| `.env.example` | Vorlage; `deploy/.env` entsteht auf dem Server mit zufälligem Passwort und ist in .gitignore |
| `deploy.sh` | aus WSL: Server wecken, Sperrdatei, rsync nach `/srv/ausschreibungen/app`, dann `remote.sh` |
| `remote.sh` | auf dem Server: .env anlegen, Compose bauen/starten, Migration, Erweiterungen und Health prüfen |
| `wsl/` | Zeitplan auf dem Notebook (Phase 5): systemd-Timer 19:00 für `scripts/nachtlauf.sh`, danach Vergabeunterlagen bis 09:00, `install-timer.sh`, `wsl-keepalive.vbs` für den Windows-Autostart; README dort |

Ausrollen aus WSL im Projektordner:

```bash
bash deploy/deploy.sh
```

Serverdaten, Stand und Compose-Befehle: `docs/server.md`. Steuerung aus WSL:
`uv run ausschreibungen server wake|status|shutdown`.
