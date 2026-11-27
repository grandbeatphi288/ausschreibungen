"""Adapter Ausschreibungen der Stadtwerke Jena Gruppe (Kennung ``stadtwerke-jena``), Welle 11 (17.11.2026).

Befund 17.11.2026: Eine Seite ``/ueber-uns/einkauf-und-ausschreibung/ausschreibungen.html`` mit den laufenden Vergaben
der Vergabestelle als Bootstrap-Akkordeon (8 Einträge). Kopf je Eintrag „<Vergabenummer> - <Gegenstand>“
(„VOB/A-EU/E/01-23/26 - Freizeitbad GalaxSea Jena - Energetische Sanierung - Los 23: Aufzuganlagen“, „UVgO/E/58/26 -
Lieferung Transceiver“, „Sekt/E/18/25 - Dynamisches Beschaffungssystem …“), im Inhalt „Submission: <Datum> <Zeit> Uhr“
bzw. „Öffnung der Teilnahmeanträge: frühestens am …“, Links auf Bekanntmachung und Vergabeunterlagen (PDF), auf TED
(``ted.europa.eu/…/detail/NNN-JJJJ``) oder den Bekanntmachungsservice. Angebote nur über die Plattform Futura
(Anmeldung). Fundort: 7 Vergabeunterlagen-Links im Datenservice in 90 Tagen (Jenaer Bäder und Freizeit GmbH, Jenaer
Nahverkehr GmbH).

Rohdatei: ZIP aus ``akkordeon`` (``seite.url``, ``eintrag.html`` = das ``div.accordion-item``). Quell-ID ist die
Vergabenummer. Die Bekanntmachung als PDF ist Begleitdatei. Auftraggeber: Die Seite nennt keine Gesellschaft je Vergabe
(erst die Bekanntmachung), deshalb wie bei ``swm-einkauf`` die Seiteninhaberin „Stadtwerke Jena“.
"""

from __future__ import annotations

import re
from collections.abc import Iterator
from datetime import date, datetime
from urllib.parse import unquote, urlsplit

from ausschreibungen.crawler import akkordeon as ak
from ausschreibungen.crawler import begleit
from ausschreibungen.crawler import html_hilfen as h
from ausschreibungen.crawler import kommunal_weblication as wb
from ausschreibungen.crawler.basis import Modus
from ausschreibungen.model.schema import Bekanntmachung

KENNUNG = "stadtwerke-jena"
SEITE = "https://www.stadtwerke-jena.de/ueber-uns/einkauf-und-ausschreibung/ausschreibungen.html"
AUFTRAGGEBER = "Stadtwerke Jena"
# „VOB/A-EU/E/01-23/26“, „VgV/E/01/26“, „UVgO/E/58/26“, „Sekt/E/18/25“
NUMMER = re.compile(r"^((?:VOB/A(?:-EU)?|VgV|UVgO|Sekt(?:VO)?|VOL/A)/[A-Z]/[\d-]+/\d{2})\s*[-–]\s*(.+)$")
SUBMISSION = re.compile(r"(?:Submission|Öffnung der Teilnahmeanträge)\s*:?\s*(?:frühestens\s+am\s+)?(\d{1,2}\.\d{1,2}\.\d{4})(?:\s+(\d{1,2}[:.]\d{2}))?", re.I)
DOE_LINK = re.compile(r"oeffentlichevergabe\.de/.*noticeId=([0-9a-f-]{36})")


def nummer_und_titel(kopf: str) -> tuple[str | None, str]:
    m = NUMMER.match(kopf)
    return (m.group(1), m.group(2).strip()) if m else (None, kopf)


def eintraege(roh: bytes) -> list[tuple[str, bytes]]:
    ergebnis = []
    for e in ak.elemente(roh):
        nummer, _ = nummer_und_titel(ak.kopf(e))
        if nummer:
            ergebnis.append((nummer, e))
    return ergebnis


def bekanntmachungs_pdf(eintrag: bytes, seite: str) -> str | None:
    for url, _ in ak.links(ak.koerper(eintrag), seite):
        datei = unquote(urlsplit(url).path).rsplit("/", 1)[-1]
        if re.search(r"\.pdf$", datei, re.I) and re.match(r"(?:Bekanntmachung|Voransicht)", datei, re.I):
            return url
    return None


class StadtwerkeJenaAdapter(h.ListenAdapter):
    kennung = KENNUNG
    datei_endung = "zip"
    liste_sortiert = False

    def _seite(self) -> tuple[bytes, str]:
        antwort = self.abrufer.get(SEITE)
        h.antwort_pruefen(antwort, "Ausschreibungen")
        if b"accordion" not in antwort.content:
            raise RuntimeError(f"{KENNUNG}: kein Akkordeon auf {antwort.url} (Seite umgebaut?)")
        return antwort.content, str(antwort.url)

    def seiten(self, abschnitt: str | None, modus: Modus, seit: date | None) -> Iterator[list[h.Eintrag]]:
        roh, url = self._seite()
        yield [h.Eintrag(schluessel=n, daten={"eintrag": e.decode("utf-8", "surrogateescape"), "seite": url}) for n, e in eintraege(roh)]

    def detail(self, eintrag: h.Eintrag) -> tuple[bytes, str, str]:
        d = eintrag.daten
        return ak.buendel(d["seite"], d["eintrag"].encode("utf-8", "surrogateescape")), self.einzel_url(eintrag.quell_id), eintrag.quell_id

    def begleitdateien(self, inhalt: bytes, quell_id: str) -> list[bytes]:
        seite, eintrag = ak.entbuendeln(inhalt, KENNUNG)
        url = bekanntmachungs_pdf(eintrag, seite)
        if not url:
            return []
        antwort = self.abrufer.get(url)
        h.antwort_pruefen(antwort, f"Bekanntmachungs-PDF {quell_id}")
        if not begleit.ist_pdf(antwort.content):
            raise RuntimeError(f"Bekanntmachungs-PDF {quell_id}: kein PDF ({antwort.headers.get('content-type')})")
        return [antwort.content]

    @classmethod
    def einzel_url(cls, quell_id: str, version: int | None = None) -> str:
        return f"{SEITE}#{quell_id}"

    def einzel_laden(self, quell_id: str, version: int | None = None) -> tuple[bytes, str]:
        roh, url = self._seite()
        for n, e in eintraege(roh):
            if n == quell_id:
                return ak.buendel(url, e), self.einzel_url(quell_id)
        raise LookupError(f"{quell_id}: nicht (mehr) auf der Seite")

    def gesamtzahl(self) -> tuple[int, str, int]:
        roh, _ = self._seite()
        return len({n for n, _ in eintraege(roh)}), "Vergaben mit Vergabenummer auf der Seite", 0

    @classmethod
    def parse(cls, rohdaten: bytes, abgerufen_am: datetime, quell_url: str, **kwargs) -> Bekanntmachung:
        return bekanntmachung_aus_datei(rohdaten, abgerufen_am, kwargs.get("veroeffentlicht_am"))


def _ordnung(nummer: str) -> str:
    praefix = nummer.split("/E/", 1)[0]
    return {"VOB/A-EU": "VOB/A-EU", "VOB/A": "VOB/A", "VgV": "VgV", "UVgO": "UVgO", "Sekt": "SektVO", "SektVO": "SektVO", "VOL/A": "VOL/A"}.get(praefix, praefix)


def bekanntmachung_aus_datei(rohdaten: bytes, abgerufen_am: datetime, veroeffentlicht_am: datetime | None = None, **_) -> Bekanntmachung:
    seite, eintrag = ak.entbuendeln(rohdaten, KENNUNG)
    nummer, titel = nummer_und_titel(ak.kopf(eintrag))
    if not nummer:
        raise ValueError(f"{KENNUNG}: Eintrag ohne Vergabenummer im Kopf")
    zs = ak.zeilen(ak.koerper(eintrag))
    text = " ".join(zs)
    ordnung = _ordnung(nummer)
    teilnahme = "teilnahmeantr" in text.lower() and "Submission" not in text
    m = SUBMISSION.search(text)
    frist = h.zeitpunkt_de(f"{m.group(1)} {m.group(2).replace('.', ':')}" if m.group(2) else m.group(1)) if m else None
    links = [u for u, _ in ak.links(ak.koerper(eintrag), seite)]
    ted = next((t.group(1) for u in links if (t := wb.TED_LINK.search(u))), None)
    dynamisch = "dynamisches beschaffungssystem" in titel.lower()
    return h.bekanntmachung(
        rohdaten,
        quelle=KENNUNG,
        quell_id=nummer,
        quell_url=f"{SEITE}#{nummer}",
        abgerufen_am=abgerufen_am,
        bekanntmachungsart="auftragsbekanntmachung",
        titel=titel,
        auftraggeber_name=AUFTRAGGEBER,
        auftraggeber=h.Adresse(ort="Jena", land="DE"),
        referenznummer=nummer,
        vergabeordnung=ordnung,
        eu=True if ted or ordnung in ("VOB/A-EU", "VgV", "SektVO") else None,
        ted_nummer=ted,
        verfahrensart="Dynamisches Beschaffungssystem" if dynamisch else None,
        auftragsart=wb._auftragsart(ordnung, titel, text[:800]),
        angebotsfrist=None if teilnahme else frist,
        teilnahmefrist=frist if teilnahme else None,
        veroeffentlicht_am=veroeffentlicht_am,
        volltext=f"{ak.kopf(eintrag)}\n" + "\n".join(zs),
        volltext_quelle="seite",
        bundesland="TH",
        land="DE",
    )
