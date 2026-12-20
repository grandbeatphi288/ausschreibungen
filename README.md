# Ausschreibungen

Bekanntmachungen öffentlicher Ausschreibungen von nationalen und regionalen Vergabeplattformen
sammeln, vereinheitlichen, kategorisieren und durchsuchbar machen. Erster Anwendungsfall:
Lieferleistungen (Papier, Büroeinrichtung, Elektrogeräte) für deutschsprachige Lieferanten.
Verbindliche Vorgaben, Datenmodell und Phasenplan stehen in [GOALS/GOAL.md](GOALS/GOAL.md).

## Technologie-Wahl

| Baustein | Wahl | Begründung |
|---|---|---|
| Sprache | Python 3.12 mit uv | Beste Bibliotheken für HTTP, HTML-Parsing und Datenverarbeitung; uv löst und installiert reproduzierbar über `uv.lock`, ohne Docker auf dem Notebook. |
| Crawler | httpx + selectolax/lxml, eigenes schlankes Framework | Ein Adapter je Plattform mit den drei reinen Funktionen list / fetch / parse; parse ist offline gegen Rohdateien testbar. Playwright nur dort, wo JavaScript unvermeidbar ist. |
| Datenmodell | Pydantic + SQLAlchemy + Alembic | Typprüfung beim Parsen, eine Tabellen-Definition für SQLite (Tests) und PostgreSQL (Server), nachvollziehbare Migrationen. |
| Datenbank | PostgreSQL 16 mit pg_trgm, pgvector vorbereitet | Volltext und Ähnlichkeitssuche ohne zweites System; pgvector erlaubt später semantische Suche. Läuft nur auf dem Server unter `/srv/ausschreibungen`. |
| Web | FastAPI + Jinja2 + HTMX | Serverseitig gerenderte Seiten mit wenig JavaScript, JSON-Endpunkte kostenlos dabei; genügt für Heimnetz-Betrieb auf Port 8000. |
| Betrieb Server | Docker Compose (postgres, app) | Reproduzierbares Ausrollen auf einem Server ohne AVX; Container binden an 192.168.2.100 bzw. 127.0.0.1, weil Docker die ufw-Regeln umgeht. |

## Projektstruktur

```
ausschreibungen/      Python-Paket
  crawler/            basis.py (Adapter-Schnittstelle list/fetch/parse), http.py (Abrufer mit Rate-Limit, Backoff, robots),
                      ablage.py (Rohdateien), status.py (Status-SQLite), lauf.py (ein Lauf), doe.py (Datenservice) (Phase 3, 8)
  model/              schema.py (Pydantic), tabellen.py (SQLAlchemy), db.py + migrations/ (Alembic), ocds.py, eforms.py (Phase 2, 3)
  importer/           pipeline.py (Import, Reparse, Versionen, Gruppen, Archiv), quellen.py (Parser je Plattform),
                      gruppen.py (Gruppenschlüssel), text.py (Text aus HTML/PDF) (Phase 6)
  validation/         golden.py (Golden-Sets laden, vergleichen, live prüfen), vollstaendigkeit.py (Schwellen, Füllgrad),
                      lauf.py (Validierungslauf je Plattform, Laufprotokoll, Warnungen) (Phase 7)
  web/                FastAPI, Jinja2, HTMX: app.py mit /health (Phase 4); Suche, Detail, Dashboard (Phase 10, 11)
  server.py           srv-main wecken, Zustand, abschalten (Phase 4)
  sync.py             Übergabe der Rohdateien an den Server, Aufräumen nach Vorhaltefrist (Phase 5)
  config.py           Laden und Prüfen der Plattform-Konfigurationen
  cli.py              Kommandozeile `ausschreibungen`
config/               Eine Datei je Plattform: <kennung>.yaml (Phase 1)
tests/                Offline-Tests (pytest)
  fixtures/           Aufgezeichnete Rohdateien und Beispielkonfigurationen; model/ = vier OCDS-Beispiele mit Modell-Dumps,
                      doe/ = sechs eForms-Antworten des Datenservice, html/ = drei nachgebaute Seiten für die
                      Text-Aufbereitung (README dort)
  golden/             Golden-Sets je Plattform, gegen die Originalseite verifiziert (Phase 7; README dort); gehen mit ins app-Image
deploy/               docker-compose.yml, Dockerfile, deploy.sh (WSL), remote.sh (Server) für srv-main (Phase 4; README dort)
  wsl/                systemd-Timer 19:00 für den Nachtlauf in WSL (seit 03.12.2026, danach Vergabeunterlagen bis 09:00), Keep-alive für Windows (Phase 5; README dort)
scripts/              test.sh (kanonischer Testbefehl), nachtlauf.sh (crawl → sync → cleanup), build_platforms.py (erzeugt docs/platforms.md)
docs/                 server.md, platforms.md (Inventar, generiert) + platforms-ergaenzungen.yaml (Befunde, pflegen), Berichte
GOALS/                GOAL.md (führendes Dokument) und die Phasen-Aufträge
Crawler/              Fremde Vorarbeiten und Plattformrecherche: nur lesen, nie verändern
```

## Umgebungen

| Rechner | Rolle | Zugriff |
|---|---|---|
| Notebook, Windows 11 + WSL2 Ubuntu-24.04 | Crawler, Rohdatenablage, Übergabe | Projektordner in WSL als `~/projekt`, Datenverzeichnis `D:\Ausschreibungen` als `~/daten` (`raw/`, `state/`, `logs/`, `backups/`) |
| srv-main (192.168.2.100) | PostgreSQL, Import, Web, Dashboard | Läuft nur bei Bedarf; wecken aus WSL mit `~/.local/bin/wake-srv --wait`. Details in [docs/server.md](docs/server.md) |

Windows hat kein Python. Code und Tests laufen ausschließlich in WSL. Die virtuelle Umgebung liegt
im WSL-Dateisystem unter `~/.venvs/ausschreibungen` (Variable `UV_PROJECT_ENVIRONMENT`), nicht
unter `/mnt/c`, weil Python auf dem Windows-Laufwerk um ein Vielfaches langsamer ist.

## Testbefehl

Kanonischer Testbefehl, von Windows aus (PowerShell oder Eingabeaufforderung):

```bash
wsl.exe -d Ubuntu-24.04 -- bash ~/projekt/scripts/test.sh
```

In WSL direkt: `bash scripts/test.sh`. Das Skript richtet die Umgebung nach `uv.lock` ein
(`uv sync --frozen`) und startet pytest. Zusätzliche pytest-Argumente werden durchgereicht, z. B.
`... test.sh -k config -v`. Exit-Code 0 bedeutet: alle Tests grün.

Neue Abhängigkeit aufnehmen: in WSL `UV_PROJECT_ENVIRONMENT=~/.venvs/ausschreibungen uv add <paket>`;
das aktualisiert `pyproject.toml` und `uv.lock`, beide werden eingecheckt.

## Datenbank

Eine Tabellendefinition für SQLite (Tests, Notebook) und PostgreSQL (Server). Migrationen mit
Alembic, Stand und Ausführung über die CLI; die URL kommt aus `--url` oder der Umgebungsvariablen
`AUSSCHREIBUNGEN_DB_URL` (nie ins Repository):

```bash
UV_PROJECT_ENVIRONMENT=~/.venvs/ausschreibungen uv run ausschreibungen db upgrade --url sqlite:///$HOME/daten/state/ausschreibungen.sqlite
```

`ausschreibungen db status` meldet die aktuelle und die neueste Revision (Exit-Code 1, wenn eine
Migration aussteht). Schema und Validierungsregeln: GOAL.md Abschnitt 5.

## Crawler

Ein Adapter je Plattform mit den Schritten list (was ist neu), fetch (Rohdatei laden) und parse
(Rohdatei → `Bekanntmachung`, offline testbar). Rohdateien liegen unverändert unter
`~/daten/raw/<kennung>/<JJJJ-MM-TT>/`, der Arbeitsstand in `~/daten/state/crawler.sqlite`
(gesehen, Fortschritt je Auftrag, Laufprotokoll). Erkennung über Quell-ID, Version und SHA-256.
Details: GOAL.md Abschnitt 4.

```bash
UV_PROJECT_ENVIRONMENT=~/.venvs/ausschreibungen uv run ausschreibungen crawl doe --incremental --limit 3
```

```bash
UV_PROJECT_ENVIRONMENT=~/.venvs/ausschreibungen uv run ausschreibungen crawl doe --full --seit 2026-10-01
```

```bash
UV_PROJECT_ENVIRONMENT=~/.venvs/ausschreibungen uv run ausschreibungen status
```

`--incremental` (Standard) setzt beim letzten fertigen Tag auf, `--full` lädt ab dem frühesten Tag
der Plattform (Datenservice: 2022-12-01) und ist nach Abbruch fortsetzbar. Datenverzeichnis über
`--daten` oder `AUSSCHREIBUNGEN_DATEN`, Kontakt im User-Agent über `AUSSCHREIBUNGEN_KONTAKT`.

Welle 1 (Phase 8) ergänzt fünf Plattformen mit HTML- bzw. JSON-Adaptern: `evergabe-online`, `dtvp`,
`deutsche-evergabe`, `meinauftrag-rib`, `vergabe-landbw`. Sie blättern die Trefferliste, laden jede
noch nicht gesehene Bekanntmachung einmal und enden inkrementell an der ersten Seite ohne Neues;
`--full` blättert bis zum Ende oder bis `--seit`. Besonderheiten je Adapter: GOAL.md Abschnitt 4.

```bash
UV_PROJECT_ENVIRONMENT=~/.venvs/ausschreibungen uv run ausschreibungen crawl evergabe-online --incremental --limit 3
```

```bash
UV_PROJECT_ENVIRONMENT=~/.venvs/ausschreibungen uv run ausschreibungen crawl dtvp --full --seit 2026-10-01
```

```bash
UV_PROJECT_ENVIRONMENT=~/.venvs/ausschreibungen uv run ausschreibungen validate --nur-golden --kennung vergabe-landbw
```

## Server

Der Compose-Stack (`postgres` mit pg_trgm und pgvector, `app` mit Migration und Web) läuft auf
srv-main unter `/srv/ausschreibungen`. Ausrollen aus WSL im Projektordner (weckt den Server,
spiegelt das Repository per rsync, baut, migriert, prüft; Zugangsdaten entstehen auf dem Server):

```bash
bash deploy/deploy.sh
```

Server wecken, Zustand anzeigen (Uptime, Sperrdatei, Platten, Compose-Dienste) oder abschalten:

```bash
UV_PROJECT_ENVIRONMENT=~/.venvs/ausschreibungen uv run ausschreibungen server status
```

Web und Health im Heimnetz: `http://192.168.2.100:8000/health`. Details: `docs/server.md`,
GOAL.md Abschnitt 2.

## Übergabe an den Server

`sync` weckt den Server, überträgt alle Rohdateien mit Übergabestatus „offen“ per rsync nach
`/srv/ausschreibungen/raw/incoming/<kennung>/<Tag>/`, prüft die Hashes auf dem Server, bestätigt
den Status, stößt Import und Validierung an und gibt die Sperrdatei wieder frei. Nicht Bestätigtes bleibt
offen und wird beim nächsten Lauf erneut versucht; `cleanup` löscht nur bestätigte Dateien, die
älter als 30 Tage und im Server-Archiv sind.

```bash
UV_PROJECT_ENVIRONMENT=~/.venvs/ausschreibungen uv run ausschreibungen sync
```

```bash
UV_PROJECT_ENVIRONMENT=~/.venvs/ausschreibungen uv run ausschreibungen cleanup --probelauf
```

Abends um 19:00 (seit 03.12.2026, vorher 03:00) macht das ein systemd-Timer in WSL (`scripts/nachtlauf.sh`: crawl aller
crawlbaren Plattformen, dann sync, dann cleanup; Einrichtung und Keep-alive für WSL in
`deploy/wsl/README.md`). Details: GOAL.md Abschnitt 6.

## Import auf dem Server

`import` läuft im app-Container: Rohdateien aus `raw/incoming/` werden mit dem Parser ihrer
Plattform in das Datenmodell überführt, als Versionen je (Quelle, Quell-ID) in PostgreSQL
geschrieben, über Referenznummer + Auftraggeber (ersatzweise Titel + Frist + Auftraggeber) zu
Gruppen verknüpft und nach `raw/archive/` verschoben. Gleicher Hash wird übersprungen, ein
Parse-Fehler protokolliert (Datei trotzdem archiviert). Eine Berichtigung erkennt der Parser an
den eForms-Änderungsangaben, nicht an der Versionsnummer; eigenständige Änderungsbekanntmachungen
werden ihrem Original als nächste Version zugeordnet. `reparse` parst das Archiv neu, ohne
Rohdateien zu bewegen. `sync` stößt den Import automatisch an; manuell:

```bash
ssh andreas@192.168.2.100 docker compose -f /srv/ausschreibungen/app/deploy/docker-compose.yml exec -T app ausschreibungen import
```

```bash
ssh andreas@192.168.2.100 docker compose -f /srv/ausschreibungen/app/deploy/docker-compose.yml exec -T app ausschreibungen reparse --kennung doe
```

### Umkreissuche (25.11.2026)

Beim Import bekommt jede Bekanntmachung eine Lage (`breite`, `laenge`, `ort_herkunft`, Revision
0009): Mittelpunkt von PLZ oder Ort aus dem Ortsverzeichnis `config/orte/geonames-plz-de.txt`
(GeoNames, CC BY 4.0, Details in `config/orte/README.md` und `ausschreibungen/geo.py`). Zuerst
zählt der Ausführungsort, sonst der Sitz des Auftraggebers; nur Deutschland. Die Suchseite filtert
mit „Ort oder PLZ“ und „Umkreis“ (5–200 km) und sortiert auf Wunsch nach Entfernung. Den Bestand
(nach dem Ausrollen von 0009 oder einer neuen Ortsdatei mit `--alle`) füllt:

```bash
ssh andreas@192.168.2.100 docker compose -f /srv/ausschreibungen/app/deploy/docker-compose.yml exec -T app ausschreibungen geo
```

Stand 25.11.2026 (Trockenlauf, neueste Versionen): 81.672 über den Ausführungsort, 17.502 über den
Auftraggeber, 10.972 ohne auflösbare Ortsangabe (90,0 % verortet; ohne Lage meist gar keine
Ortsangabe, sonst „Deutschland“, Autobahnabschnitte oder Verweise auf Anlagen).

Text-Aufbereitung aus HTML und PDF (`ausschreibungen/importer/text.py`) steht für die
HTML-Plattformen der Phase 8 bereit; Regeln und Fixtures in `tests/fixtures/html/README.md`.
Details: GOAL.md Abschnitt 7.

## Validierung

`validate` prüft je aktiver Plattform (Status `welle`/`aktiv`, Adapter vorhanden) vier Dinge:
das Golden-Set `tests/golden/<kennung>.yaml` (mindestens fünf gegen die Originalseite
verifizierte Bekanntmachungen, live per Einzelabruf geladen und Feld für Feld verglichen,
Trefferquote), den Abgleich mit der plattformseitigen Gesamtzahl (Abweichung in Prozent, falls
die Plattform eine ausweist), die Beschreibungs-Vollständigkeit (≥ 95 %) und die
Kernfeld-Vollständigkeit (≥ 90 %: Kernfelder plus Referenznummer, Auftraggeber-Ort, CPV und bei
Auftragsbekanntmachungen die Angebots- oder Teilnahmefrist) über die Datenbank der letzten 30
Tage, dazu den Füllgrad der übrigen Zielfelder (nur berichtet). Die Kernfeld-Schwelle gilt für
die Bekanntmachungen, die die Plattform selbst erfasst hat; Übernahmen aus service.bund.de
(numerische Quell-ID, im XML ohne Geschäftszeichen und Anschrift) werden gesondert ausgewiesen.
Ergebnis ins Laufprotokoll (Art `validierung`);
eine unterschrittene Schwelle ergibt Exit 1 und eine Warnung. `sync` ruft `validate` nach jedem
Import auf dem Server auf; manuell:

```bash
ssh andreas@192.168.2.100 docker compose -f /srv/ausschreibungen/app/deploy/docker-compose.yml exec -T app ausschreibungen validate
```

Vom Notebook aus ohne Datenbank nur die Golden-Sets und die Gesamtzahl live prüfen (Smoke):

```bash
UV_PROJECT_ENVIRONMENT=~/.venvs/ausschreibungen uv run ausschreibungen validate --nur-golden
```

Golden-Sets werden nicht an Crawler-Ergebnisse angepasst, Schwellen nicht gesenkt (GOAL.md
Abschnitt 8 und 13; Regeln für die Dateien in `tests/golden/README.md`).

## Live-Smoke-Konvention

Die Test-Suite läuft **offline** und greift nie auf eine Plattform zu. Jeder Test arbeitet mit
Fixtures unter `tests/fixtures/`. Echte Zugriffe gibt es nur über die Kommandozeile
`ausschreibungen` (z. B. `ausschreibungen crawl doe --incremental --limit 3`). Ergebnisse
solcher Smoke-Läufe werden im Transkript bzw. in GOAL.md dokumentiert, nicht in pytest nachgebaut.

Aufrufen in WSL:

```bash
UV_PROJECT_ENVIRONMENT=~/.venvs/ausschreibungen uv run ausschreibungen version
```

## Regeln, die immer gelten

Siehe GOAL.md Abschnitt 13. Die wichtigsten: TED nur für Deutschland, als Ergänzung zum Datenservice; der Ordner `Crawler/`
wird nur gelesen; Rohdateien werden nie verändert; Checks und Schwellen werden nicht abgeschwächt;
keine Zugangsdaten im Repository.
