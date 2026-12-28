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

Tagesbudget (15.12.2026, ``TAGESBUDGET``): Für Hosts, die nach einer Zahl von Abrufen je Tag sperren, zählt dieselbe Datei
die Abrufe je Kalendertag (Tabelle ``tagesabrufe``); ist das Budget erreicht, gibt es bis Mitternacht keinen Abruf mehr
(``Abrufer`` wirft ``TagesbudgetErschoepft``, keine Sperre).
"""

from __future__ import annotations

import re
import sqlite3
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

PROBE_ABSTAND = timedelta(hours=20)
SPERRE_403_FOLGE = 3

# Tagesbudget je Host (Befund 15.12.2026): plattform.aumass.de nahm nach rund 25 Abrufen am 14.12. (3 Tests, Nachtlauf mit
# 2 POST + 12 Detailseiten, Validierung mit 5 Golden-Seiten + 2 POST) am 15.12. ab 09:40 keine Verbindung mehr an – die
# Grenze gilt je Tag oder länger, nicht je Lauf. Höchstens so viele Abrufe je Kalendertag (deutsche Zeit) über alle
# Quellen, Prozesse und Validierungen, die das Gedächtnis teilen; jeder Versuch zählt, auch Wiederholungen und die Probe.
# Komm.ONE-Ratssysteme (17.12.2026, ``ratssysteme-kommone``): 150 Abrufe je Tag über alle ``<ort>-sitzungsdienst.komm.one``
# zusammen (``KOMMONE``) – der Nachtlauf liest den Rückstand in kleinen Schritten; bei 30 s Abstand rund 75 min.
# DRV Bund (17.12.2026, Nutzerentscheidung „Ja, mit Tagesbudget“): nach der Sperre vom 03.–07.12. wieder erreichbar; frühere
# Nachtläufe brauchten 5–12 Abrufe, 25 lassen Platz für den Rückstand seit dem 03.12. (zwei bis drei Nächte).
# 18.12.2026 (Nutzer: „Ja, drosseln und einspielen“): Komm.ONE sperrte im ersten Nachtlauf 17./18.12. nach 63 Abrufen in 32 min
# (30 s Abstand) erneut („Anfrage blockiert“) – jetzt 40 je Tag bei 60 s Abstand; Köln Bürgerinfo nahm nach der freien Probe
# wieder nach 25 Abrufen keine Verbindung mehr an (13.12. nach 64) – jetzt 20 je Tag (``ratssysteme-sessionnet``, die übrigen
# Systeme laufen weiter, ``RatssystemeAdapter.tagesbudget_je_host``).
# 19.12.2026: Komm.ONE sperrte auch mit 60 s Abstand, nach 32 Anfragen (18.12., 32 min nach dem Start; am 17.12. nach 63, ebenfalls
# 32 min) – jetzt 20 je Tag. Auf Dauer hilft nur eine Absprache mit dem Betreiber.
# 28.12.2026 (Nutzer über die Sperren-Sitzung, eine Woche Test): plattform.aumass.de 5 statt 12 – nach Abenden mit 7–12 Abrufen folgten
# seit 14.12. meist 1–3 Tage ConnectTimeout (25.–27.12. ohne Ergebnis)
TAGESBUDGET: dict[str, int] = {"plattform.aumass.de": 5, "sitzungsdienst.komm.one": 20, "deutsche-rentenversicherung-bund.de": 25,
                               "buergerinfo.stadt-koeln.de": 20}
# Obergrenze für den Unterlagen-Lauf innerhalb des Tagesbudgets (19.12.2026): er läuft meist nach Mitternacht und verbrauchte am
# 18.12. alle 25 DRV-Abrufe des Tages, der Nachtlauf um 19:00 bekam nicht einmal die Liste. Der Rest bleibt für den Nachtlauf (5–12).
# 20.12.2026: jetzt 3 statt 12. Der Host brach am 19. und 20.12. gegen 00:30 nach 5 bzw. 4 Abrufen des Unterlagen-Laufs ab; die
# Wartezeit von 20 h reichte dann über 19:00 hinaus, zwei Nachtläufe in Folge fielen aus. Die Liste geht vor, Unterlagen kommen langsamer.
UNTERLAGEN_HOECHSTENS: dict[str, int] = {"deutsche-rentenversicherung-bund.de": 3}
# Hosts auf demselben Server zählen gegen dasselbe Budget (DNS 15.12.2026: die aumass-Regionalportale haben dieselbe Adresse
# 168.119.89.201 wie plattform.aumass.de; www.aumass.de mit der Suchseite liegt auf einem anderen Server, 78.46.19.195)
GLEICHES_BUDGET: dict[str, str] = {h: "plattform.aumass.de" for h in ("mp.aumass.de", "pnp.aumass.de", "sk.aumass.de", "vergabe-nord.aumass.de")}
# Komm.ONE (Befund 04.12.2026: „Anfrage blockiert“ für alle ``<ort>-sitzungsdienst.komm.one`` zugleich, nachdem 9 davon gleichzeitig
# abgerufen wurden; 177 der 178 Hosts haben dieselbe Adresse 194.76.38.34): ein Betreiber, ein Schlüssel für Sperre und Budget. Eine
# Sperre eines Hosts gilt so für alle, die Probe nach 20 h ist eine Anfrage für alle.
KOMMONE = "sitzungsdienst.komm.one"
_KOMMONE_HOST = re.compile(r"^(?:[a-z0-9-]+-sitzungsdienst|gremieninfo-[a-z0-9-]+)\.komm\.one$")
_BERLIN = ZoneInfo("Europe/Berlin")

_SCHEMA_TAG = """
CREATE TABLE IF NOT EXISTS tagesabrufe (
    host TEXT NOT NULL,
    tag TEXT NOT NULL,
    anzahl INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (host, tag)
)
"""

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
    """Host ohne Port, klein, ohne ``www.`` (www.beispiel.de und beispiel.de sind derselbe Server); alle Komm.ONE-Ratssysteme
    gemeinsam ``KOMMONE`` (17.12.2026)."""
    schluessel = host.rsplit("@", 1)[-1].split(":", 1)[0].lower().removeprefix("www.")
    return KOMMONE if _KOMMONE_HOST.match(schluessel) else schluessel


def tagesbudget(host: str) -> tuple[str, int] | None:
    """(Zählschlüssel, Höchstzahl der Abrufe je Kalendertag) für ``host`` (``TAGESBUDGET``, ``GLEICHES_BUDGET``), sonst None."""
    schluessel = host_schluessel(host)
    schluessel = GLEICHES_BUDGET.get(schluessel, schluessel)
    return (schluessel, TAGESBUDGET[schluessel]) if schluessel in TAGESBUDGET else None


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
    def __init__(self, pfad: Path, uhr: Callable[[], datetime] = _jetzt, probe_abstand: timedelta = PROBE_ABSTAND,
                 hoechstens: dict[str, int] | None = None) -> None:
        """``hoechstens``: je Host höchstens so viele Abrufe dieses Prozesses (``UNTERLAGEN_HOECHSTENS``), zusätzlich zum Tagesbudget.
        Bis 28.12.2026 galt die Zahl für den ganzen Kalendertag: seit der Unterlagen-Lauf vor Mitternacht endet (25.–27.12.), hatte
        der Nachtlauf desselben Tages die 3 schon verbraucht (DRV Bund: 31 Verfahren drei Nächte ohne Abruf, Meldung „heute schon
        25 Abrufe“). Gezählt werden jetzt die eigenen Abrufe; die Liste behält den Vorrang (der Rest des Tagesbudgets bleibt frei)."""
        self.pfad = Path(pfad)
        self.hoechstens = hoechstens or {}
        self._eigene: dict[str, int] = {}
        self.uhr = uhr
        self.probe_abstand = probe_abstand
        self.pfad.parent.mkdir(parents=True, exist_ok=True)
        with self._verbindung() as v:
            v.execute(_SCHEMA)
            v.execute(_SCHEMA_TAG)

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

    # --- Tagesbudget (15.12.2026) ---

    def _tag(self) -> str:
        return self.uhr().astimezone(_BERLIN).date().isoformat()

    def abrufe_heute(self, host: str) -> int:
        """Gebuchte Abrufe an ``host`` am heutigen Kalendertag (deutsche Zeit)."""
        with self._verbindung() as v:
            zeile = v.execute("SELECT anzahl FROM tagesabrufe WHERE host = ? AND tag = ?", (host_schluessel(host), self._tag())).fetchone()
        return int(zeile["anzahl"]) if zeile is not None else 0

    def abruf_buchen(self, host: str, budget: int) -> int | None:
        """Bucht einen Abruf an ``host`` für heute, wenn noch Budget da ist: liefert die neue Zahl des Tages, sonst None
        (nichts gebucht, kein Abruf). Mehrere Prozesse gleichzeitig: ``BEGIN IMMEDIATE`` wie bei der Probe."""
        host, tag = host_schluessel(host), self._tag()
        if host in self.hoechstens and self._eigene.get(host, 0) >= self.hoechstens[host]:
            return None
        with self._verbindung() as v:
            v.execute("BEGIN IMMEDIATE")
            try:
                zeile = v.execute("SELECT anzahl FROM tagesabrufe WHERE host = ? AND tag = ?", (host, tag)).fetchone()
                anzahl = int(zeile["anzahl"]) if zeile is not None else 0
                if anzahl >= budget:
                    return None
                v.execute("INSERT INTO tagesabrufe (host, tag, anzahl) VALUES (?, ?, 1) ON CONFLICT(host, tag) DO UPDATE SET anzahl = anzahl + 1", (host, tag))
                self._eigene[host] = self._eigene.get(host, 0) + 1
                return anzahl + 1
            finally:
                v.execute("COMMIT")


class _Schliessend:
    """sqlite3-Verbindung als Kontextmanager, die am Ende schließt (``with sqlite3.connect`` schließt nicht)."""

    def __init__(self, verbindung: sqlite3.Connection) -> None:
        self._v = verbindung

    def __enter__(self) -> sqlite3.Connection:
        return self._v

    def __exit__(self, *_: object) -> None:
        self._v.close()
