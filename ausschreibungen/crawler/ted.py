"""Adapter TED (Tenders Electronic Daily, Amtsblatt der EU, Kennung ``ted``): Ergänzung zum Datenservice ``doe``.

Nutzerentscheidung 19.12.2026 (hebt „Kein TED-Import“ auf): TED mit sammeln, Umfang „nur Deutschland“.

Messung 19.12.2026 (Veröffentlichung 02.11. bis 16.12.2026, 22.428 Bekanntmachungen mit Beschaffer in Deutschland): TED und
Datenservice führen dieselbe eForms-Kennung (BT-701, ``notice-identifier`` = Quell-ID bei doe). 22.069 lagen schon über doe
vor; von den 359 übrigen kannte der Datenservice in einer Stichprobe keine (35 von 35 HTTP 404). Deshalb lädt der Adapter nur,
was doe nicht hat, und trägt aus derselben Trefferliste die TED-Nummer an den doe-Zeilen nach (``importer/ted_nummern.py``).

Schnittstelle (offen, ohne Schlüssel, https://docs.ted.europa.eu/api/latest/search.html):

* ``POST https://api.ted.europa.eu/v3/notices/search`` mit ``query`` (``buyer-country=DEU AND publication-date=JJJJMMTT``),
  bis 250 Treffer je Seite, Weiterblättern mit ``paginationMode=ITERATION`` und ``iterationNextToken``.
* ``GET https://ted.europa.eu/en/notice/<Nummer>/xml`` liefert die eForms-Datei. Die Tagespakete unter ``/packages/`` sind
  in robots.txt gesperrt und werden nicht genutzt.
* Weiterverwendung frei, auch gewerblich (https://ted.europa.eu/en/legal-notice).

list: ein Auftrag je Erscheinungstag (Montag bis Freitag). Der Datenservice hinkt TED ein bis zwei Tage nach; ein Tag kommt erst
an die Reihe, wenn er ``WARTETAGE`` alt ist und doe den Folgetag schon geladen hat. fetch: Trefferliste (je Seite eine
Begleitdatei ``liste-<Tag>-<n>.nummern.json``), dann die XML-Dateien der fehlenden Bekanntmachungen. Fehlt ungewöhnlich viel
(``FEHLANTEIL``), ist eher der doe-Bestand lückenhaft: Der Auftrag endet als Fehler und wird in der nächsten Nacht wiederholt.
parse: ``model/eforms.py`` wie beim Datenservice.
"""

from __future__ import annotations

import json
import re
from datetime import date, datetime, timedelta
from typing import Iterator
from zoneinfo import ZoneInfo

from lxml import etree

from ausschreibungen.config import PlattformKonfiguration
from ausschreibungen.crawler import begleit
from ausschreibungen.crawler.basis import Auftrag, Modus, Rohdatei
from ausschreibungen.crawler.http import Abrufer
from ausschreibungen.crawler.status import Status
from ausschreibungen.model import eforms
from ausschreibungen.model.schema import Bekanntmachung

KENNUNG = "ted"
DATENSERVICE = "doe"
BASIS_URL = "https://ted.europa.eu"
SUCHE_URL = "https://api.ted.europa.eu/v3/notices/search"
LAND = "DEU"
FELDER = ["publication-number", "notice-identifier", "notice-version", "publication-date", "form-type"]
# Meldungen zur Gründung von Europäischen Gesellschaften, Genossenschaften und EWIV (14 vom 2.11. bis 16.12.2026): keine Vergaben,
# eigenes Dateiformat ohne Beschaffer
KEINE_VERGABE = frozenset({"bri"})
SEITENGROESSE = 250
SEITEN_HOECHSTENS = 40  # 10.000 Treffer an einem Tag: Schutz vor einer Endlosschleife (üblich sind 450 bis 1.150)
ERSTER_TAG = date(2026, 10, 1)  # so weit reicht der doe-Bestand zurück (an diesem Tag fehlen dort 4 von 645)
WARTETAGE = 3
NACHLAUF_TAGE = 10  # Tage ohne Treffer (Feiertag, verspätete Ausgabe) werden so lange erneut gefragt
FEHLANTEIL = 0.2
FEHLANTEIL_AB = 50
BERLIN = ZoneInfo("Europe/Berlin")

NUMMER = re.compile(r"^0*(\d{1,8}-\d{4})$")
NUMMER_IN_ADRESSE = re.compile(r"/(?:detail/)?0*(\d{1,8}-\d{4})(?:/|$|\?)")


def ted_nummer(wert: str | None) -> str | None:
    """„00868284-2026“ → „868284-2026“; None, wenn es keine Veröffentlichungsnummer ist."""
    m = NUMMER.match((wert or "").strip())
    return m.group(1) if m else None


def nummer_aus_xml(rohdaten: bytes) -> str | None:
    """Veröffentlichungsnummer (OPP-010), die TED beim Erscheinen in die eForms-Datei einträgt."""
    return ted_nummer(eforms._t(etree.fromstring(rohdaten), ".//efac:Publication/efbc:NoticePublicationID"))


def detail_url(nummer: str) -> str:
    return f"{BASIS_URL}/de/notice/-/detail/{nummer}"


def xml_url(nummer: str) -> str:
    return f"{BASIS_URL}/en/notice/{nummer}/xml"


def eintraege(seite: bytes) -> list[tuple[str, int, str]]:
    """(eForms-Kennung, Fassung, TED-Nummer) je Vergabebekanntmachung einer Seite der Suche (ohne ``KEINE_VERGABE``)."""
    ergebnis = []
    for n in json.loads(seite).get("notices") or []:
        if n.get("form-type") in KEINE_VERGABE:
            continue
        nummer = ted_nummer(n.get("publication-number"))
        kennung = (n.get("notice-identifier") or "").strip().lower()
        if nummer and kennung:
            ergebnis.append((kennung, int(n.get("notice-version") or 1), nummer))
    return ergebnis


class TedAdapter:
    kennung = KENNUNG

    def __init__(self, konfiguration: PlattformKonfiguration, abrufer: Abrufer, heute: date | None = None) -> None:
        self.konfiguration = konfiguration
        self.abrufer = abrufer
        self.heute = heute or datetime.now(BERLIN).date()
        self._status: Status | None = None
        self._bekannt: set[tuple[str, int]] | None = None

    # --- list ---

    def list(self, status: Status, modus: Modus, seit: date | None = None) -> Iterator[Auftrag]:
        self._status = status
        letzter_doe = status.letzter_fertiger_tag(DATENSERVICE)
        if letzter_doe is None:
            return  # ohne doe-Bestand lüde der Adapter alles doppelt
        bis = min(self.heute - timedelta(days=WARTETAGE), letzter_doe - timedelta(days=1))
        fertig = status.fertige_schluessel(self.kennung)
        leer = status.schluessel_mit_status(self.kennung, "leer")
        tag = max(seit or ERSTER_TAG, ERSTER_TAG)
        while tag <= bis:
            schluessel = tag.isoformat()
            endgueltig_leer = schluessel in leer and tag < self.heute - timedelta(days=NACHLAUF_TAGE)
            if tag.weekday() < 5 and schluessel not in fertig and not endgueltig_leer:
                yield Auftrag(schluessel=schluessel, beschreibung=f"TED-Ausgabe {schluessel}, Beschaffer in Deutschland", daten={"tag": schluessel})
            tag += timedelta(days=1)

    # --- fetch ---

    def seiten(self, tag: date) -> list[bytes]:
        """Alle Seiten der Trefferliste eines Erscheinungstags, unverändert. Unvollständige Listen sind ein Fehler."""
        seiten: list[bytes] = []
        geladen, gesamt, weiter = 0, None, None
        while len(seiten) < SEITEN_HOECHSTENS:
            anfrage = {"query": f"buyer-country={LAND} AND publication-date={tag:%Y%m%d}", "fields": FELDER, "limit": SEITENGROESSE, "scope": "ALL",
                       "paginationMode": "ITERATION"}
            if weiter:
                anfrage["iterationNextToken"] = weiter
            antwort = self.abrufer.post(SUCHE_URL, json=anfrage, headers={"Accept": "application/json"})
            if antwort.status_code != 200:
                raise RuntimeError(f"TED-Suche {tag}: HTTP {antwort.status_code} {antwort.text[:200]}")
            daten = antwort.json()
            if daten.get("timedOut"):
                raise RuntimeError(f"TED-Suche {tag}: Zeitüberschreitung bei TED, Treffer unvollständig")
            gesamt = int(daten.get("totalNoticeCount") or 0)
            anzahl = len(daten.get("notices") or [])
            if anzahl:
                seiten.append(antwort.content)
                geladen += anzahl
            weiter = daten.get("iterationNextToken")
            if not anzahl or not weiter or geladen >= gesamt:
                break
        if geladen != gesamt:
            raise RuntimeError(f"TED-Suche {tag}: {geladen} von {gesamt} Treffern geladen")
        return seiten

    def _doe_bestand(self) -> set[tuple[str, int]]:
        if self._bekannt is None:
            self._bekannt = self._status.fassungen(DATENSERVICE) if self._status is not None else set()
        return self._bekannt

    def fetch(self, auftrag: Auftrag) -> list[Rohdatei]:
        tag = date.fromisoformat(auftrag.daten["tag"])
        erschienen = datetime.combine(tag, datetime.min.time(), tzinfo=BERLIN)
        seiten = self.seiten(tag)
        treffer = [e for seite in seiten for e in eintraege(seite)]
        bestand = self._doe_bestand()
        fehlend = [e for e in dict.fromkeys(treffer) if e[:2] not in bestand]
        if len(fehlend) > FEHLANTEIL_AB and len(fehlend) > FEHLANTEIL * len(treffer):
            raise RuntimeError(f"TED {tag}: {len(fehlend)} von {len(treffer)} Bekanntmachungen fehlen bei {DATENSERVICE} – dessen Bestand ist wohl lückenhaft, "
                               f"Tag wird später wiederholt")
        rohdateien = []
        for kennung, version, nummer in fehlend:
            if self._status is not None and self._status.gesehen(self.kennung, kennung, version) is not None:
                continue  # Auftrag war beim letzten Mal unterbrochen
            rohdateien.append(Rohdatei(quell_id=kennung, version=version, inhalt=self.xml(nummer), dateiname=f"{kennung}-{version:02d}.xml",
                                       quell_url=detail_url(nummer), tag=tag, veroeffentlicht_am=erschienen))
        for nr, seite in enumerate(seiten, 1):
            name = f"liste-{tag.isoformat()}-{nr}"
            rohdateien.append(Rohdatei(quell_id=begleit.nummern_status_id(name), version=1, inhalt=seite, dateiname=begleit.nummern_dateiname(name),
                                       quell_url=SUCHE_URL, tag=tag, veroeffentlicht_am=erschienen, begleitdatei=True))
        return rohdateien

    def xml(self, nummer: str) -> bytes:
        antwort = self.abrufer.get(xml_url(nummer), headers={"Accept": "application/xml"})
        if antwort.status_code != 200 or not eforms.ist_eforms(antwort.content):
            raise RuntimeError(f"TED {nummer}: HTTP {antwort.status_code}, keine eForms-Datei ({antwort.headers.get('content-type')})")
        return antwort.content

    # --- Golden-Prüfung ---

    def einzel_laden_adresse(self, url: str) -> tuple[bytes, str]:
        """Die Kennung allein führt nicht zur Datei; das Golden-Set nennt die Detailseite mit der TED-Nummer."""
        m = NUMMER_IN_ADRESSE.search(url)
        if m is None:
            raise ValueError(f"keine TED-Nummer in {url}")
        return self.xml(m.group(1)), detail_url(m.group(1))

    # --- parse ---

    @staticmethod
    def parse(rohdaten: bytes, abgerufen_am: datetime, quell_url: str, **kwargs) -> Bekanntmachung:
        return bekanntmachung_aus_datei(rohdaten, abgerufen_am, kwargs.get("veroeffentlicht_am"))


def bekanntmachung_aus_datei(rohdaten: bytes, abgerufen_am: datetime, veroeffentlicht_am: datetime | None = None, **_) -> Bekanntmachung:
    """Parser für Crawler und Server-Import; die TED-Nummer steht in der Datei. Was im Amtsblatt der EU erscheint, ist EU-weit
    bekanntgemacht, auch wo die Rechtsgrundlage das offenlässt (Open-House-Rabattverträge der Krankenkassen, ``other``)."""
    nummer = nummer_aus_xml(rohdaten)
    if nummer is None:
        raise ValueError("TED-Datei ohne Veröffentlichungsnummer (NoticePublicationID)")
    modell = eforms.bekanntmachung_aus_eforms(rohdaten, abgerufen_am, detail_url(nummer), quelle=KENNUNG, veroeffentlicht_am=veroeffentlicht_am)
    return Bekanntmachung.model_validate(modell.model_dump() | {"ted_nummer": nummer, "eu": True})
