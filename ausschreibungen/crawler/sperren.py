"""Sperrgedächtnis je Host (03.12.2026): Wer uns sperrt, bekommt bis zur nächsten Probe keine Anfrage mehr.

Anlass (Befund 02.12.2026): plattform.aumass.de nahm nach 20–25 Abrufen keine Verbindung mehr an, der
Nachtlauf versuchte es trotzdem jede Nacht wieder und hielt die Sperre so am Leben; evergabe.de antwortete
seit dem 26.11. jede Nacht 27-mal mit HTTP 418 der CloudWAF. Das Gedächtnis gilt für alle Quellen und
parallelen Ketten, die denselben Host abrufen, und über Nächte hinweg.

Als Sperre gilt (``Abrufer`` entscheidet, hier wird nur gespeichert):

* HTTP 418 oder eine WAF-Challenge – sofort;
* HTTP 429 nach allen Wiederholungen;
* HTTP 403 auf die ersten ``SPERRE_403_FOLGE`` Anfragen an den Host ohne eine gelungene dazwischen
  (einzelne 403 für gesperrte Dateien, z. B. iKISS-Dateisperre, sperren den Host nicht);
* keine Verbindung mehr, nachdem der Host im selben Lauf schon geantwortet hat (Muster aumass).
  Ist ein Host von Anfang an nicht erreichbar, ist das ein Ausfall und keine Sperre.

Danach ruft niemand den Host ab, bis ``PROBE_ABSTAND`` vergangen ist (20 h: der Nachtlauf startet jede
Nacht zur selben Zeit, eine Probe je Nacht). Die erste Anfrage danach ist die Probe – ohne Wiederholungen.
Gelingt sie, ist der Host frei und der Lauf geht normal weiter; sonst bleibt er gesperrt bis zur nächsten
Probe. Umgangen wird nichts: kein anderer User-Agent, keine andere IP.

Die Datei liegt unter ``<daten>/state/sperren.sqlite``; mehrere Prozesse gleichzeitig sind erlaubt
(SQLite mit ``BEGIN IMMEDIATE`` für die Vergabe der Probe). Freigeben von Hand: ``ausschreibungen sperren
--freigeben HOST``.
"""

from __future__ import annotations

import sqlite3
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path

PROBE_ABSTAND = timedelta(hours=20)
SPERRE_403_FOLGE = 3

_SCHEMA = """
CREATE TABLE IF NOT EXISTS sperre (
    host TEXT PRIMARY KEY,
    seit TEXT NOT NULL,
    grund TEXT NOT NULL,
    quelle TEXT,
    letzter_versuch TEXT NOT NULL,
    naechster_versuch TEXT NOT NULL,
    proben INTEGER NOT NULL DEFAULT 0
)
"""


def _jetzt() -> datetime:
    return datetime.now(timezone.utc)


def host_schluessel(host: str) -> str:
    """Host ohne Port, klein, ohne ``www.`` (www.beispiel.de und beispiel.de sind derselbe Server)."""
    return host.rsplit("@", 1)[-1].split(":", 1)[0].lower().removeprefix("www.")


@dataclass(frozen=True)
class Sperre:
    host: str
    seit: datetime
    grund: str
    quelle: str | None
    letzter_versuch: datetime
    naechster_versuch: datetime
    proben: int


@dataclass(frozen=True)
class Entscheidung:
    """``frei``: normal abrufen; ``gesperrt``: keine Anfrage; ``probe``: genau eine Anfrage ohne Wiederholung."""

    art: str
    sperre: Sperre | None = None


class Sperrgedaechtnis:
    def __init__(self, pfad: Path, uhr: Callable[[], datetime] = _jetzt, probe_abstand: timedelta = PROBE_ABSTAND) -> None:
        self.pfad = Path(pfad)
        self.uhr = uhr
        self.probe_abstand = probe_abstand
        self.pfad.parent.mkdir(parents=True, exist_ok=True)
        with self._verbindung() as v:
            v.execute(_SCHEMA)

    def _verbindung(self) -> "_Schliessend":
        v = sqlite3.connect(self.pfad, timeout=60, isolation_level=None)
        v.row_factory = sqlite3.Row
        return _Schliessend(v)

    @staticmethod
    def _sperre(zeile: sqlite3.Row) -> Sperre:
        return Sperre(zeile["host"], datetime.fromisoformat(zeile["seit"]), zeile["grund"], zeile["quelle"],
                      datetime.fromisoformat(zeile["letzter_versuch"]), datetime.fromisoformat(zeile["naechster_versuch"]), zeile["proben"])

    def entscheiden(self, host: str) -> Entscheidung:
        """Vor der ersten Anfrage eines Prozesses an ``host``. Ist die Probe fällig, wird sie diesem Prozess
        zugeteilt (der nächste Probetermin rückt sofort vor, parallele Prozesse sehen ``gesperrt``)."""
        host = host_schluessel(host)
        with self._verbindung() as v:
            v.execute("BEGIN IMMEDIATE")
            try:
                zeile = v.execute("SELECT * FROM sperre WHERE host = ?", (host,)).fetchone()
                if zeile is None:
                    return Entscheidung("frei")
                sperre = self._sperre(zeile)
                jetzt = self.uhr()
                if jetzt < sperre.naechster_versuch:
                    return Entscheidung("gesperrt", sperre)
                v.execute("UPDATE sperre SET letzter_versuch = ?, naechster_versuch = ?, proben = proben + 1 WHERE host = ?",
                          (jetzt.isoformat(), (jetzt + self.probe_abstand).isoformat(), host))
                return Entscheidung("probe", sperre)
            finally:
                v.execute("COMMIT")

    def sperren(self, host: str, grund: str, quelle: str | None = None) -> bool:
        """Sperre eintragen oder (nach gescheiterter Probe) den Grund erneuern. True, wenn der Host neu gesperrt ist."""
        host = host_schluessel(host)
        jetzt = self.uhr()
        with self._verbindung() as v:
            v.execute("BEGIN IMMEDIATE")
            try:
                vorhanden = v.execute("SELECT 1 FROM sperre WHERE host = ?", (host,)).fetchone() is not None
                if vorhanden:
                    v.execute("UPDATE sperre SET grund = ?, letzter_versuch = ?, naechster_versuch = ? WHERE host = ?",
                              (grund, jetzt.isoformat(), (jetzt + self.probe_abstand).isoformat(), host))
                else:
                    v.execute("INSERT INTO sperre (host, seit, grund, quelle, letzter_versuch, naechster_versuch, proben) VALUES (?, ?, ?, ?, ?, ?, 0)",
                              (host, jetzt.isoformat(), grund, quelle, jetzt.isoformat(), (jetzt + self.probe_abstand).isoformat()))
            finally:
                v.execute("COMMIT")
        return not vorhanden

    def freigeben(self, host: str) -> bool:
        with self._verbindung() as v:
            return v.execute("DELETE FROM sperre WHERE host = ?", (host_schluessel(host),)).rowcount > 0

    def eintraege(self) -> list[Sperre]:
        with self._verbindung() as v:
            return [self._sperre(z) for z in v.execute("SELECT * FROM sperre ORDER BY seit")]


class _Schliessend:
    """sqlite3-Verbindung als Kontextmanager, die am Ende schließt (``with sqlite3.connect`` schließt nicht)."""

    def __init__(self, verbindung: sqlite3.Connection) -> None:
        self._v = verbindung

    def __enter__(self) -> sqlite3.Connection:
        return self._v

    def __exit__(self, *_: object) -> None:
        self._v.close()
