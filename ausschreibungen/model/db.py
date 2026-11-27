"""Datenbankverbindung und Migrationen (Alembic) für SQLite und PostgreSQL.

Die Datenbank-URL kommt aus der Umgebungsvariablen ``AUSSCHREIBUNGEN_DB_URL`` oder wird
explizit übergeben, z. B.::

    sqlite:////home/<nutzer>/daten/state/ausschreibungen.sqlite
    postgresql+psycopg://ausschreibungen:<passwort>@127.0.0.1:5432/ausschreibungen

Zugangsdaten gehören nicht ins Repository (Invariante 10); auf dem Server kommt die URL aus
der Compose-Umgebung (Phase 4).

Migrationsbefehl (Abschnitt 5): ``ausschreibungen db upgrade [--url URL]`` bzw. direkt
``alembic upgrade head`` mit ``alembic.ini`` im Projektordner.
"""

from __future__ import annotations

import os
from pathlib import Path

from alembic import command
from alembic.config import Config
from alembic.runtime.migration import MigrationContext
from alembic.script import ScriptDirectory
from sqlalchemy import Engine, create_engine, event

UMGEBUNGSVARIABLE = "AUSSCHREIBUNGEN_DB_URL"
MIGRATIONEN = Path(__file__).resolve().parent / "migrations"


def datenbank_url(url: str | None = None) -> str:
    """Explizite URL, sonst Umgebungsvariable; ohne beides ein klarer Fehler."""
    gewaehlt = url or os.environ.get(UMGEBUNGSVARIABLE)
    if not gewaehlt:
        raise ValueError(
            f"Keine Datenbank-URL: --url angeben oder {UMGEBUNGSVARIABLE} setzen "
            "(z. B. sqlite:///pfad/zur/datei.sqlite)"
        )
    return gewaehlt


def engine_fuer(url: str) -> Engine:
    """Engine mit Fremdschlüssel-Prüfung auch unter SQLite."""
    engine = create_engine(url, future=True)
    if engine.dialect.name == "sqlite":

        @event.listens_for(engine, "connect")
        def _fremdschluessel_an(verbindung, _):  # pragma: no cover - trivial
            verbindung.execute("PRAGMA foreign_keys=ON")

    return engine


def alembic_konfiguration(url: str) -> Config:
    """Alembic-Konfiguration ohne alembic.ini, damit Tests und CLI unabhängig vom Arbeitsverzeichnis sind."""
    konfiguration = Config()
    konfiguration.set_main_option("script_location", str(MIGRATIONEN))
    konfiguration.set_main_option("sqlalchemy.url", url.replace("%", "%%"))
    konfiguration.set_main_option("path_separator", "os")
    konfiguration.set_main_option("prepend_sys_path", str(MIGRATIONEN.parents[2]))
    return konfiguration


def migrieren(url: str, ziel: str = "head") -> str:
    """Führt alle ausstehenden Migrationen aus und liefert die erreichte Revision."""
    command.upgrade(alembic_konfiguration(url), ziel)
    return aktuelle_revision(url) or ""


def aktuelle_revision(url: str) -> str | None:
    engine = engine_fuer(url)
    try:
        with engine.connect() as verbindung:
            return MigrationContext.configure(verbindung).get_current_revision()
    finally:
        engine.dispose()


def neueste_revision() -> str | None:
    return ScriptDirectory.from_config(alembic_konfiguration("sqlite://")).get_current_head()
