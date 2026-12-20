"""Referenzcrawler: Datenservice Öffentlicher Einkauf (oeffentlichevergabe.de, Kennung ``doe``).

Schnittstelle (Open-Data-API, CC0, dokumentiert unter
https://oeffentlichevergabe.de/documentation/swagger-ui/opendata/index.html, geprüft 8.11.2026):

* ``GET /api/notice-exports?pubDay=JJJJ-MM-TT&format=eforms.zip`` liefert alle an diesem Tag
  (Europe/Berlin) veröffentlichten Bekanntmachungsversionen als ZIP, eine eForms-Datei je
  Version. Nur abgeschlossene Tage (gestern und früher), frühestens 2022-12-01. Alternativ
  ``pubMonth``, ``format=ocds.zip`` oder ``csv.zip``.
* ``GET /api/notices/{id}?format=eforms|ocds|pdf[&noticeVersion=NN]`` liefert eine einzelne
  Bekanntmachung (nur die jeweils aktuelle Version, ältere antworten 404).
* ``POST /bkmk/searches`` ist die interne Suche der Oberfläche (undokumentiert, tagesaktuell);
  sie wird nicht genutzt.
* ``GET /bkmk/stats`` liefert die Zahlen des Kastens „Zahlen & Fakten“ der Startseite
  (``noticesCount``, ``last4WeeksNoticeNumber``, ``activeCompetitionNoticeCount``); die
  Validierung (Phase 7) vergleicht ``last4WeeksNoticeNumber`` mit dem eigenen Bestand.

Befund 8.11.2026 (04:30 Uhr): Die Tagesexporte erscheinen mit Verzögerung. Für den 5.11. lagen
1.170 Dateien vor, für den 6. und 7.11. leere ZIP-Dateien (22 Byte), obwohl Bekanntmachungen
vom 6.11. per Einzelabruf längst erreichbar waren. Darum gilt ein leerer Export der letzten
``NACHLAUF_TAGE`` Tage als „noch nicht da“ (Fortschritt ``leer``) und wird beim nächsten Lauf
erneut geholt; erst ein älterer leerer Tag gilt als endgültig leer.

list: ein Auftrag je Veröffentlichungstag. Inkrementell vom Tag nach dem letzten fertigen Tag
bis gestern (ohne Stand: die letzten ``NACHLAUF_TAGE`` Tage), Vollimport ab ``--seit``
(Standard 2022-12-01). fetch: ZIP laden, jede Datei unverändert als Rohdatei (Dateiname aus
dem ZIP, Muster ``<notice-id>-<version>.xml``) mit Notice-ID und Version aus dem XML.
parse: ``ausschreibungen.model.eforms``.
"""

from __future__ import annotations

import io
import re
import zipfile
from datetime import date, datetime, timedelta, timezone
from typing import Iterator
from zoneinfo import ZoneInfo

from ausschreibungen.config import PlattformKonfiguration
from ausschreibungen.crawler import begleit
from ausschreibungen.crawler.basis import Auftrag, Modus, Rohdatei
from ausschreibungen.crawler.http import Abrufer
from ausschreibungen.crawler.status import Status
from ausschreibungen.model import eforms
from ausschreibungen.model.schema import Bekanntmachung

KENNUNG = "doe"
BASIS_URL = "https://oeffentlichevergabe.de"
FRUEHESTER_TAG = date(2022, 12, 1)
NACHLAUF_TAGE = 7
EXPORT_GRENZE = 1000  # Tagesexporte, die bei genau 1.000 (bzw. einem Vielfachen) Dateien enden, sind verdächtig (26.11.2026)
BERLIN = ZoneInfo("Europe/Berlin")

# Bekanntmachungs-PDFs zu Übernahmen aus service.bund.de, die auf subreport ELViS verweisen (Volltext,
# Entscheidung des Nutzers 10.11.2026: Freigabe testphase). Befund 10.11.2026: Die Übernahmen tragen
# weder Anschrift noch Vergabenummer und nur einen kurzen Text; jede verlinkt das vollständige PDF
# ``https://www.subreport-elvis.de/download/bund/E<ID>/<n>/bekanntmachung.pdf``. robots.txt von
# subreport-elvis.de: ``Disallow: /``; öffentliche Liste gibt es keine (Start = Login), die Links stehen
# in den offenen Daten des Datenservice. Keine eigene Plattform (kein Crawl), nur dieser Download.
SUBREPORT = PlattformKonfiguration(
    kennung="subreport-elvis",
    name="subreport ELViS (Bekanntmachungs-PDFs zu Datenservice-Übernahmen)",
    basis_url="https://www.subreport-elvis.de/",
    zugangsart="pdf",
    produktfamilie="subreport ELViS",
    rate_limit_sekunden=5.0,
    prioritaet=2,
    befund_robots="verbot",
    befund_datum=date(2026, 11, 10),
    befund_quelle="https://www.subreport-elvis.de/robots.txt",
    freigabe="testphase",
)
SUBREPORT_PDF = re.compile(rb"https://www\.subreport-elvis\.de/download/bund/E\d+/\d+/bekanntmachung\.pdf")


def subreport_links(rohdaten: bytes) -> list[str]:
    """Links auf das Bekanntmachungs-PDF bei subreport ELViS in einer eForms-Datei, ohne Doppelte."""
    return list(dict.fromkeys(m.decode() for m in SUBREPORT_PDF.findall(rohdaten)))


# 09.12.2026 (Hinweis des Nutzers, 145668): Bayerische Kommunen melden über den Staatsanzeiger an den Datenservice; die eForms-Datei
# trägt dann kaum Text, ihr „Vergabeunterlagen“-Link ``besuJs/BekLanding4Bund?z_param=…`` ist ein Rahmen um das Bekanntmachungs-PDF
# (``besuJs/GetFile2?z_param1=<n>``, Formblatt VHL Bayern, bei Vergaben mit dem beauftragten Unternehmen). 232 Datensätze, alle
# mit unter 400 Zeichen Volltext. Gleiche Regeln wie der Staatsanzeiger-Adapter (testphase, 5 s).
STAATSANZEIGER = PlattformKonfiguration(
    kennung="staatsanzeiger-bund",
    name="Staatsanzeiger eServices (Bekanntmachungs-PDFs zu Datenservice-Übernahmen)",
    basis_url="https://www.staatsanzeiger-eservices.de/",
    zugangsart="pdf",
    produktfamilie="Staatsanzeiger eServices",
    rate_limit_sekunden=5.0,
    prioritaet=2,
    befund_robots="verbot",
    befund_datum=date(2026, 12, 9),
    befund_quelle="https://www.staatsanzeiger-eservices.de/robots.txt",
    freigabe="testphase",
)
STAATSANZEIGER_LANDING = re.compile(rb"https://www\.staatsanzeiger-eservices\.de/besuJs/BekLanding4Bund\?z_param=[\w\-]+")
STAATSANZEIGER_DATEI = re.compile(r'src\s*=\s*["\'](https://www\.staatsanzeiger-eservices\.de/besuJs/GetFile2\?z_param1=\d+)["\']', re.I)


def staatsanzeiger_links(rohdaten: bytes) -> list[str]:
    """Landeseiten des Staatsanzeigers (Rahmen um das Bekanntmachungs-PDF) in einer eForms-Datei, ohne Doppelte."""
    return list(dict.fromkeys(m.decode() for m in STAATSANZEIGER_LANDING.findall(rohdaten)))


def subreport_pdf(abrufer: Abrufer, url: str, quell_id: str) -> bytes:
    """Bekanntmachungs-PDF bei subreport ELViS (auch für service.bund.de, 09.12.2026)."""
    antwort = abrufer.get(url)
    if antwort.status_code == 404:
        raise begleit.NichtMehrVorhanden(f"Bekanntmachungs-PDF {quell_id}: HTTP 404 für {url}")
    if antwort.status_code != 200 or not begleit.ist_pdf(antwort.content):
        raise RuntimeError(f"Bekanntmachungs-PDF {quell_id}: HTTP {antwort.status_code}, kein PDF ({antwort.headers.get('content-type')})")
    return antwort.content


def staatsanzeiger_pdf(abrufer: Abrufer, url: str, quell_id: str) -> bytes | None:
    """PDF hinter der Landeseite ``BekLanding4Bund`` des Staatsanzeigers; None, wenn der Rahmen keine Datei trägt
    (Bekanntmachung zurückgezogen o. ä.). Auch für service.bund.de (09.12.2026)."""
    rahmen = abrufer.get(url)
    if rahmen.status_code == 404:
        raise begleit.NichtMehrVorhanden(f"Staatsanzeiger-Bekanntmachung {quell_id}: HTTP 404 für {url}")
    if rahmen.status_code != 200:
        raise RuntimeError(f"Staatsanzeiger-Bekanntmachung {quell_id}: HTTP {rahmen.status_code} für {url}")
    datei = STAATSANZEIGER_DATEI.search(rahmen.text)
    if datei is None:
        return None
    antwort = abrufer.get(datei.group(1))
    if antwort.status_code != 200 or not begleit.ist_pdf(antwort.content):
        raise RuntimeError(f"Staatsanzeiger-PDF {quell_id}: HTTP {antwort.status_code}, kein PDF ({antwort.headers.get('content-type')})")
    return antwort.content


class DoeAdapter:
    kennung = KENNUNG

    def __init__(self, konfiguration: PlattformKonfiguration, abrufer: Abrufer, heute: date | None = None, begleit_abrufer: Abrufer | None = None,
                 sta_abrufer: Abrufer | None = None) -> None:
        self.konfiguration = konfiguration
        self.abrufer = abrufer
        self.basis_url = konfiguration.basis_url.rstrip("/") or BASIS_URL
        self.heute = heute or datetime.now(BERLIN).date()
        self._begleit_abrufer = begleit_abrufer  # eigener Abrufer mit den Regeln von SUBREPORT (testphase, 5 s)
        self._sta_abrufer = sta_abrufer  # eigener Abrufer mit den Regeln von STAATSANZEIGER (testphase, 5 s)

    # --- Bekanntmachungs-PDFs (Volltext, subreport) ---

    @property
    def begleit_abrufer(self) -> Abrufer:
        if self._begleit_abrufer is None:
            self._begleit_abrufer = Abrufer(SUBREPORT, gedaechtnis=getattr(self.abrufer, "gedaechtnis", None), melden=getattr(self.abrufer, "melden", None))
        return self._begleit_abrufer

    @property
    def sta_abrufer(self) -> Abrufer:
        if self._sta_abrufer is None:
            self._sta_abrufer = Abrufer(STAATSANZEIGER, gedaechtnis=getattr(self.abrufer, "gedaechtnis", None), melden=getattr(self.abrufer, "melden", None))
        return self._sta_abrufer

    def begleitdateien(self, inhalt: bytes, quell_id: str) -> list[bytes]:
        pdfs = [subreport_pdf(self.begleit_abrufer, url, quell_id) for url in subreport_links(inhalt)]
        for url in staatsanzeiger_links(inhalt):
            pdf = staatsanzeiger_pdf(self.sta_abrufer, url, quell_id)
            if pdf is not None:  # Rahmen ohne Datei: kein PDF, der Lauf vermerkt „leer“
                pdfs.append(pdf)
        return pdfs

    def begleitdateien_nachladen(self, rohdatei: bytes, quell_id: str) -> list[bytes]:
        return self.begleitdateien(rohdatei, quell_id)

    # --- list ---

    # 26.11.2026 (Befund Kommunal-Scan: Tagesexporte 15.10. mit 999 von 1.301 und 05.11. mit 998 von 1.170 Dateien):
    # Ein Export kann beim ersten Abruf unvollständig sein; ein Tag mit Dateien galt bisher als „fertig“ und wurde nie
    # wieder geholt. Deshalb holt der inkrementelle Lauf die Tage im Nachlauf (``NACHLAUF_TAGE``) jede Nacht erneut
    # (Schlüssel ``<Tag>#nachlauf-<heute>``); bekannte Dateien erkennt der Lauf am Hash und überspringt sie.
    # ``nachpruefen_seit`` (CLI ``crawl doe --nachpruefen-seit``) holt alle Tage ab diesem Datum noch einmal
    # (``<Tag>#pruefung-<heute>``), um ältere Lücken zu schließen und den Bestand Tag für Tag zu prüfen.
    nachpruefen_seit: date | None = None
    # Befund Nachprüfung 26.11.2026: Der Tagesexport bricht gelegentlich bei genau 1.000 Dateien ab (15.10. erst 1.000,
    # heute 1.301; 05.11. bis heute 1.000 statt 1.170). Bleibt ein Tag nach dem Nachlauf bei einem Vielfachen von
    # ``EXPORT_GRENZE``, holt der Lauf einmal den Monatsexport (``pubMonth``, November: 80 MB, 18.990 Dateien) und
    # speichert daraus nur Unbekanntes (Schlüssel ``monat-<JJJJ-MM>``); Dateien ohne Ausgabedatum gehören zum
    # verdächtigen Tag.
    _status: Status | None = None
    # 2.12.2026 (Entscheidung des Nutzers „nur offene“): Unser Bestand beginnt am 1.10.2026; ältere Bekanntmachungen mit
    # noch laufender Frist fehlten (z. B. alle Open-House-Rabattverträge der AOKs Bayern, PLUS, Sachsen-Anhalt aus
    # Juni bis September, Fristen bis 2028). ``offene_monate`` (CLI ``crawl doe --offene-aus-monaten 2026-06,2026-07``)
    # holt je Monat den Monatsexport (Schlüssel ``offen-<JJJJ-MM>#<heute>``) und speichert davon nur Unbekanntes aus
    # Verfahren, in denen eine Bekanntmachung dieses Monats eine Angebots- oder Teilnahmefrist ab heute hat.
    offene_monate: tuple[str, ...] = ()

    def _verdaechtige_tage(self, status: Status, vor: date) -> dict[str, date]:
        """Monat → erster Tag vor ``vor``, dessen Export (alle Abrufe des Tages) höchstens ein Vielfaches von
        ``EXPORT_GRENZE`` Dateien hatte, ohne fertigen Monatsexport."""
        fertig = status.fertige_schluessel(self.kennung)
        # ein Monatsexport ohne Unbekanntes endet als „leer“: auch das ist erledigt (sonst jede Nacht 80 MB)
        erledigt = fertig | status.schluessel_mit_status(self.kennung, "leer")
        je_tag: dict[str, int] = {}
        for schluessel in fertig:
            tag = schluessel.split("#", 1)[0]
            if len(tag) == 10 and tag[4] == "-" and tag < vor.isoformat():
                f = status.fortschritt(self.kennung, schluessel)
                je_tag[tag] = max(je_tag.get(tag, 0), (f.anzahl or 0) if f else 0)
        monate: dict[str, date] = {}
        for tag, anzahl in sorted(je_tag.items()):
            if anzahl and anzahl % EXPORT_GRENZE == 0 and f"monat-{tag[:7]}" not in erledigt:
                monate.setdefault(tag[:7], date.fromisoformat(tag))
        return monate

    def _auftrag(self, tag: date, schluessel: str | None = None, art: str = "") -> Auftrag:
        return Auftrag(schluessel=schluessel or tag.isoformat(), beschreibung=f"Tagesexport eForms {tag.isoformat()}{art}", daten={"tag": tag.isoformat()})

    def list(self, status: Status, modus: Modus, seit: date | None = None) -> Iterator[Auftrag]:
        self._status = status
        gestern = self.heute - timedelta(days=1)
        if modus == "full":
            start = seit or FRUEHESTER_TAG
        else:
            letzter = status.letzter_fertiger_tag(self.kennung)
            start = seit or (letzter + timedelta(days=1) if letzter else self.heute - timedelta(days=NACHLAUF_TAGE))
        start = max(start, FRUEHESTER_TAG)
        endgueltig_leer = status.schluessel_mit_status(self.kennung, "leer")
        nachlauf_ab = self.heute - timedelta(days=NACHLAUF_TAGE)
        gelistet: set[date] = set()
        tag = start
        while tag <= gestern:
            if tag.isoformat() in endgueltig_leer and tag < nachlauf_ab:
                tag += timedelta(days=1)
                continue
            gelistet.add(tag)
            yield self._auftrag(tag)
            tag += timedelta(days=1)
        if modus != "full" and seit is None:  # nur der gewöhnliche (nächtliche) Lauf; --seit holt genau den Zeitraum
            fertig = status.fertige_schluessel(self.kennung)
            tag = max(nachlauf_ab, FRUEHESTER_TAG)
            while tag <= gestern:
                if tag not in gelistet:
                    gelistet.add(tag)
                    if tag.isoformat() in fertig:
                        yield self._auftrag(tag, f"{tag.isoformat()}#nachlauf-{self.heute.isoformat()}", " (Nachlauf)")
                    else:  # leer, teilweise oder mit Fehler: im Nachlauf erneut
                        yield self._auftrag(tag)
                tag += timedelta(days=1)
            for monat, verdaechtig in self._verdaechtige_tage(status, nachlauf_ab).items():
                yield Auftrag(schluessel=f"monat-{monat}", beschreibung=f"Monatsexport eForms {monat} (Tagesexport {verdaechtig} mit "
                              f"einem Vielfachen von {EXPORT_GRENZE} Dateien)", daten={"monat": monat, "tag": verdaechtig.isoformat()})
        if self.nachpruefen_seit:
            tag = max(self.nachpruefen_seit, FRUEHESTER_TAG)
            while tag <= gestern:
                if tag not in gelistet:
                    gelistet.add(tag)
                    yield self._auftrag(tag, f"{tag.isoformat()}#pruefung-{self.heute.isoformat()}", " (Nachprüfung)")
                tag += timedelta(days=1)
        for monat in self.offene_monate:
            yield Auftrag(schluessel=f"offen-{monat}#{self.heute.isoformat()}", beschreibung=f"Monatsexport eForms {monat}, nur Verfahren mit offener Frist",
                          daten={"monat": monat, "tag": f"{monat}-01", "offen": True})

    # --- fetch ---

    def export_url(self, tag: date) -> str:
        return f"{self.basis_url}/api/notice-exports?pubDay={tag.isoformat()}&format=eforms.zip"

    def einzel_url(self, quell_id: str, version: int | None = None) -> str:
        url = f"{self.basis_url}/api/notices/{quell_id}?format=eforms"
        return f"{url}&noticeVersion={version:02d}" if version else url

    def monat_url(self, monat: str) -> str:
        return f"{self.basis_url}/api/notice-exports?pubMonth={monat}&format=eforms.zip"

    def fetch(self, auftrag: Auftrag) -> list[Rohdatei]:
        tag = date.fromisoformat(auftrag.daten["tag"])
        if "monat" in auftrag.daten:
            antwort = self.abrufer.get(self.monat_url(auftrag.daten["monat"]))
            if antwort.status_code != 200:
                raise RuntimeError(f"Monatsexport {auftrag.daten['monat']}: HTTP {antwort.status_code} {antwort.text[:200]}")
            status = self._status
            bekannt = (lambda q, v: status.gesehen(self.kennung, q, v) is not None) if status else (lambda q, v: False)
            rohdateien = rohdateien_aus_zip(antwort.content, tag, self.basis_url, nur_unbekannt=bekannt, tag_aus_datei=True)
            return nur_offene_verfahren(rohdateien, self.heute) if auftrag.daten.get("offen") else rohdateien
        antwort = self.abrufer.get(self.export_url(tag))
        if antwort.status_code != 200:
            raise RuntimeError(f"Tagesexport {tag}: HTTP {antwort.status_code} {antwort.text[:200]}")
        return rohdateien_aus_zip(antwort.content, tag, self.basis_url)

    # --- Gesamtzahl (Validierung, Phase 7) ---

    def gesamtzahl(self) -> tuple[int, str, int]:
        """Plattformseitige Zahl „Neue Bekanntmachungen in den letzten vier Wochen“ der Startseite:
        (Anzahl, Beschreibung, Zeitraum in Tagen)."""
        antwort = self.abrufer.get(f"{self.basis_url}/bkmk/stats")
        if antwort.status_code != 200:
            raise RuntimeError(f"/bkmk/stats: HTTP {antwort.status_code}")
        daten = antwort.json()
        return int(daten["last4WeeksNoticeNumber"]), "neue Bekanntmachungen der letzten vier Wochen laut Startseite", 28

    # --- parse ---

    # Änderungsmeldungen ohne Organisations-Liste (Befund 11.12.2026): Crawler und Import reichen den Auftraggeber der
    # geänderten Bekanntmachung herein (``auftraggeber_des_originals``, siehe lauf.py und importer/pipeline.py)
    auftraggeber_aus_original = True

    @staticmethod
    def parse(rohdaten: bytes, abgerufen_am: datetime, quell_url: str, **kwargs) -> Bekanntmachung:
        return eforms.bekanntmachung_aus_eforms(rohdaten, abgerufen_am, quell_url, quelle=KENNUNG, veroeffentlicht_am=kwargs.get("veroeffentlicht_am"),
                                                auftraggeber_des_originals=kwargs.get("auftraggeber_des_originals"))


def quell_url_fuer(quell_id: str, version: int, basis_url: str = BASIS_URL) -> str:
    return f"{basis_url}/api/notices/{quell_id}?format=eforms&noticeVersion={version:02d}"


def bekanntmachung_aus_datei(rohdaten: bytes, abgerufen_am: datetime, veroeffentlicht_am: datetime | None = None, auftraggeber_des_originals=None, **_) -> Bekanntmachung:
    """Parser für den Server-Import (Phase 6): nur die Rohdatei ist bekannt, Notice-ID und Version
    stehen im XML, die Quell-URL ergibt sich daraus."""
    quell_id, version = eforms.kennung_und_version(rohdaten)
    return eforms.bekanntmachung_aus_eforms(rohdaten, abgerufen_am, quell_url_fuer(quell_id, version), quelle=KENNUNG, veroeffentlicht_am=veroeffentlicht_am,
                                            auftraggeber_des_originals=auftraggeber_des_originals)


def rohdateien_aus_zip(inhalt: bytes, tag: date, basis_url: str = BASIS_URL, nur_unbekannt=None, tag_aus_datei: bool = False) -> list[Rohdatei]:
    """Entpackt einen Tagesexport in Rohdateien (Inhalt unverändert, Name aus dem ZIP). Monatsexport (26.11.2026):
    ``nur_unbekannt(quell_id, version)`` meldet Bekanntes, das wegfällt (sonst lägen alle Dateien des Monats im
    Speicher); ``tag_aus_datei``: Ablagetag und Veröffentlichung aus dem Ausgabedatum der Datei, ohne Datum ``tag``."""
    ergebnis: list[Rohdatei] = []
    with zipfile.ZipFile(io.BytesIO(inhalt)) as archiv:
        for eintrag in archiv.infolist():
            if eintrag.is_dir():
                continue
            daten = archiv.read(eintrag)
            if not eforms.ist_eforms(daten):
                continue
            quell_id, version = eforms.kennung_und_version(daten)
            if nur_unbekannt is not None and nur_unbekannt(quell_id, version):
                continue
            ausgabe = _issue(daten)
            datei_tag = tag
            if tag_aus_datei and ausgabe[0]:
                try:
                    datei_tag = date.fromisoformat(ausgabe[0][:10])
                except ValueError:
                    datei_tag = tag
            ergebnis.append(
                Rohdatei(
                    quell_id=quell_id,
                    version=version,
                    inhalt=daten,
                    dateiname=eintrag.filename.rsplit("/", 1)[-1],
                    quell_url=quell_url_fuer(quell_id, version, basis_url),
                    tag=datei_tag,
                    geaendert_am=eforms.zeitpunkt(*ausgabe),
                    veroeffentlicht_am=datetime.combine(datei_tag, datetime.min.time(), tzinfo=BERLIN),
                )
            )
    ergebnis.sort(key=lambda r: (r.quell_id, r.version))
    return ergebnis


def nur_offene_verfahren(rohdateien: list[Rohdatei], heute: date) -> list[Rohdatei]:
    """Rohdateien der Verfahren (``ContractFolderID``), in denen mindestens eine Datei eine Angebots- oder Teilnahmefrist
    ab ``heute`` (Europe/Berlin) nennt; die übrigen Dateien dieser Verfahren (Änderungen, Ergebnisse) bleiben dabei.
    Nicht lesbare Dateien fallen weg."""
    verfahren: dict[int, str | None] = {}
    offen: set[str] = set()
    for i, r in enumerate(rohdateien):
        try:
            b = bekanntmachung_aus_datei(r.inhalt, datetime.now(timezone.utc))
        except Exception:
            verfahren[i] = None
            continue
        verfahren[i] = b.verfahrenskennung or r.quell_id
        fristen = [f for f in (b.angebotsfrist, b.teilnahmefrist) if f]
        if any(f.astimezone(BERLIN).date() >= heute for f in fristen):
            offen.add(verfahren[i])
    return [r for i, r in enumerate(rohdateien) if verfahren[i] in offen]


def _issue(daten: bytes) -> tuple[str | None, str | None]:
    from lxml import etree

    wurzel = etree.fromstring(daten)
    return eforms._t(wurzel, "cbc:IssueDate"), eforms._t(wurzel, "cbc:IssueTime")


def _fabriken() -> dict:
    """Kennung → Adapterklasse. Welle 0 (Datenservice), Welle 1 und 2 (Phase 8, HTML/JSON), Welle 3
    (weitere Instanzen bekannter Familien aus ``instanzen.py``)."""
    from ausschreibungen.crawler import (
        aok_ausschreibungen,
        aumass_websuche,
        bayvebe,
        bi_medien,
        bsr_einkauf,
        dab_kommunal,
        deutsche_evergabe,
        dtvp,
        eva_coindms,
        evergabe_de,
        evergabe_online,
        evergabe_sachsen_anhalt,
        had,
        instanzen,
        kommunal_ceasy,
        kommunal_cross7,
        kommunal_dvv,
        kommunal_geocms,
        kommunal_links,
        kommunal_rss,
        kommunal_sammelpdf,
        kommunal_textbloecke,
        kommunal_weblication,
        kommunal_zusatz,
        lingen_vergaben,
        lmbv_einkauf,
        meinauftrag_rib,
        plattform_aumass,
        ratssysteme,
        ratssysteme_allris,
        ratssysteme_kommone,
        ratssysteme_oparl,
        kommunal_amtsblatt,
        kommunal_wittich,
        rib_ansicht,
        rib_informationen,
        service_bund,
        stadtwerke_jena,
        staatsanzeiger_eservices,
        swm_einkauf,
        ted,
        tu_dresden,
        vergabe24_whitelabel,
        vergabe_ahw,
        vergabe_landbw,
        vergabe_niedersachsen,
        vergabemarktplatz_brandenburg,
        xvergabe,
    )

    from ausschreibungen.crawler import ai_vergabeportal  # 03.12.2026, Flughafen Hamburg

    return kommunal_zusatz.adapter_erweitern(instanzen.adapter_klassen() | ai_vergabeportal.adapter_klassen() | {k.kennung: k for k in eva_coindms.ADAPTER} | kommunal_links.ADAPTER | {
        xvergabe.KENNUNG: xvergabe.XvergabeAdapter,
        xvergabe.EVOPORTAL_KENNUNG: xvergabe.StaatsanzeigerEvoportalAdapter,
        swm_einkauf.KENNUNG: swm_einkauf.SwmEinkaufAdapter,
        bsr_einkauf.KENNUNG: bsr_einkauf.BsrEinkaufAdapter,
        stadtwerke_jena.KENNUNG: stadtwerke_jena.StadtwerkeJenaAdapter,  # Welle 11
        vergabe_ahw.KENNUNG: vergabe_ahw.VergabeAhwAdapter,
        staatsanzeiger_eservices.KENNUNG: staatsanzeiger_eservices.StaatsanzeigerEservicesAdapter,
        lmbv_einkauf.KENNUNG: lmbv_einkauf.LmbvEinkaufAdapter,
        lingen_vergaben.KENNUNG: lingen_vergaben.LingenVergabenAdapter,  # Welle 12
        had.KENNUNG: had.HadAdapter,
        kommunal_ceasy.KENNUNG: kommunal_ceasy.KommunalCeasyAdapter,
        kommunal_dvv.KENNUNG: kommunal_dvv.KommunalDvvAdapter,
        kommunal_weblication.KENNUNG: kommunal_weblication.KommunalWeblicationAdapter,
        kommunal_geocms.KENNUNG: kommunal_geocms.KommunalGeocmsAdapter,
        kommunal_textbloecke.KENNUNG: kommunal_textbloecke.KommunalTextbloeckeAdapter,  # Welle 17
        evergabe_de.KENNUNG: evergabe_de.EvergabeDeAdapter,  # Welle 19
        aumass_websuche.KENNUNG: aumass_websuche.AumassWebsucheAdapter,
        vergabe24_whitelabel.KENNUNG: vergabe24_whitelabel.Vergabe24WhitelabelAdapter,  # Welle 20
        dab_kommunal.KENNUNG: dab_kommunal.DabKommunalAdapter,  # Welle 21
        service_bund.KENNUNG: service_bund.ServiceBundAdapter,  # Welle 22
        bi_medien.KENNUNG: bi_medien.BiMedienAdapter,  # Welle 43
        tu_dresden.KENNUNG: tu_dresden.TuDresdenAdapter,  # Welle 47
        ted.KENNUNG: ted.TedAdapter,  # Welle 66 (19.12.2026): ergänzt, was doe nicht hat
        aok_ausschreibungen.KENNUNG: aok_ausschreibungen.AokAusschreibungenAdapter,  # Welle 23
        kommunal_cross7.KENNUNG: kommunal_cross7.KommunalCross7Adapter,  # Welle 31
        kommunal_sammelpdf.KENNUNG: kommunal_sammelpdf.KommunalSammelpdfAdapter,  # Welle 32
        kommunal_rss.KENNUNG: kommunal_rss.KommunalRssAdapter,  # Welle 34
        ratssysteme.KENNUNG: ratssysteme.RatssystemeAdapter,  # Welle 56
        ratssysteme_allris.KENNUNG: ratssysteme_allris.AllrisAdapter,  # Welle 58
        ratssysteme_oparl.KENNUNG: ratssysteme_oparl.OparlAdapter,  # Welle 64 (14.12.2026)
        ratssysteme_kommone.KENNUNG: ratssysteme_kommone.KommoneAdapter,  # 17.12.2026: Komm.ONE langsam (30 s, 150 Abrufe je Tag)
        kommunal_amtsblatt.KENNUNG: kommunal_amtsblatt.AmtsblattAdapter,  # Welle 59
        kommunal_wittich.KENNUNG: kommunal_wittich.WittichAdapter,  # 14.12.2026: RLP-Amtsblätter (ePaper LINUS WITTICH)
        rib_ansicht.ESchleswigHolsteinAdapter.kennung: rib_ansicht.ESchleswigHolsteinAdapter,
        rib_ansicht.VergabeplattformBerlinAdapter.kennung: rib_ansicht.VergabeplattformBerlinAdapter,
        plattform_aumass.KENNUNG: plattform_aumass.PlattformAumassAdapter,
        vergabemarktplatz_brandenburg.KENNUNG: vergabemarktplatz_brandenburg.VergabemarktplatzBrandenburgAdapter,
        bayvebe.KENNUNG: bayvebe.BayvebeAdapter,
        vergabe_niedersachsen.KENNUNG: vergabe_niedersachsen.VergabeNiedersachsenAdapter,
        KENNUNG: DoeAdapter,
        evergabe_online.KENNUNG: evergabe_online.EvergabeOnlineAdapter,
        dtvp.KENNUNG: dtvp.DtvpAdapter,
        deutsche_evergabe.KENNUNG: deutsche_evergabe.DeutscheEvergabeAdapter,
        meinauftrag_rib.KENNUNG: meinauftrag_rib.MeinauftragRibAdapter,
        vergabe_landbw.KENNUNG: vergabe_landbw.VergabeLandbwAdapter,
        evergabe_sachsen_anhalt.KENNUNG: evergabe_sachsen_anhalt.EvergabeSachsenAnhaltAdapter,
        rib_informationen.KENNUNG: rib_informationen.RibInformationenAdapter,
    })


def verfuegbare_adapter() -> frozenset[str]:
    """Kennungen, für die ein Adapter existiert (Grundlage für `config --crawlbar` und den Nachtlauf)."""
    return frozenset(_fabriken())


def adapter_fuer(kennung: str, konfiguration: PlattformKonfiguration, abrufer: Abrufer):
    """Adapter-Fabrik für alle angebundenen Plattformen."""
    fabrik = _fabriken().get(kennung)
    if fabrik is None:
        raise KeyError(f"Kein Adapter für Plattform {kennung!r}")
    return fabrik(konfiguration, abrufer)


def abgerufen_jetzt() -> datetime:
    return datetime.now(timezone.utc)
