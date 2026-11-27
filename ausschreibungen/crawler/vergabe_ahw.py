"""Adapter IKZ-Vergabestelle der Verbandsgemeinden Altenkirchen-Flammersfeld, Hamm (Sieg) und Wissen (Kennung
``vergabe-ahw``, www.vergabe-ahw.de), Welle 11 (17.11.2026).

Befund 17.11.2026 (TYPO3, Bootstrap Package), drei Seiten:

* ``/ausschreibungen/laufende-ausschreibungen``: Tabelle mit den Spalten Auftraggeber (Orts- und Verbandsgemeinde,
  Stadt), Auftragsart (VOB/A, UVgO, VgV), Maßnahme, Öffnungstermin, Bekanntmachung (PDF „Download“), Vergabeunterlagen
  (Link auf subreport ``https://www.subreport.de/E<Nummer>``); 7 Zeilen.
* ``/ausschreibungen/beschraenkte-ausschreibungen``: beabsichtigte beschränkte Ausschreibungen, am 17.11. leer; gleiche
  Tabellenform erwartet (Vorinformation).
* ``/vergebene-auftraege``: Akkordeon „Auftragserteilung“, je Eintrag Kopf = Maßnahme und die Felder Auftraggeber,
  Vergabeverfahren, Auftragsgegenstand, Ort der Ausführung, beauftragtes Unternehmen, Bekanntmachung (PDF); 33 Einträge.

Rohdatei: ZIP aus ``akkordeon`` (``eintrag.html`` = die Tabellenzeile bzw. das ``div.accordion-item``). Quell-ID: bei
Tabellenzeilen die subreport-Nummer (``E42986499``), sonst der Dateiname des PDFs; bei vergebenen Aufträgen
``vergeben-<Element>-<Eintrag>`` aus der Kennung des Akkordeons (``accordion-160-37``). PDFs sind Begleitdateien.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Iterator
from datetime import date, datetime
from urllib.parse import unquote, urlsplit

from ausschreibungen.crawler import akkordeon as ak
from ausschreibungen.crawler import begleit
from ausschreibungen.crawler import html_hilfen as h
from ausschreibungen.crawler import kommunal_weblication as wb
from ausschreibungen.crawler.basis import Modus
from ausschreibungen.model.schema import Bekanntmachung

KENNUNG = "vergabe-ahw"
BASIS = "https://www.vergabe-ahw.de"
SEITEN = {
    f"{BASIS}/ausschreibungen/laufende-ausschreibungen": "auftragsbekanntmachung",
    f"{BASIS}/ausschreibungen/beschraenkte-ausschreibungen": "vorinformation",
    f"{BASIS}/vergebene-auftraege": "vergabebekanntmachung",
}
VERGABESTELLE = "Zentrale Vergabestelle Altenkirchen-Flammersfeld, Hamm (Sieg), Wissen"
ZEILE = re.compile(rb"<tr\b.*?</tr\s*>", re.S | re.I)
ZELLE = re.compile(rb"<td\b.*?</td\s*>", re.S | re.I)
AKKORDEON_ID = re.compile(rb'id="accordion-(\d+-\d+)"')
SUBREPORT = re.compile(r"subreport\.de/(E\d{6,})")
FELDER = ("Auftraggeber", "Vergabeverfahren", "Auftragsgegenstand", "Ort der Ausführung", "beauftragtes Unternehmen", "Bekanntmachung")


def _zellen(tr: bytes) -> list[str]:
    return [ak.klartext(td) for td in ZELLE.findall(tr)]


def _pdf(fragment: bytes, seite: str) -> str | None:
    return next((u for u, _ in ak.links(fragment, seite) if re.search(r"\.pdf$", urlsplit(u).path, re.I)), None)


def schluessel(seite: str, eintrag: bytes) -> str | None:
    if eintrag.lstrip().lower().startswith(b"<tr"):
        links = ak.links(eintrag, seite)
        sub = next((m.group(1) for u, _ in links if (m := SUBREPORT.search(u))), None)
        pdf = _pdf(eintrag, seite)
        return sub or (unquote(urlsplit(pdf).path).rsplit("/", 1)[-1] if pdf else None)
    m = AKKORDEON_ID.search(eintrag)
    return f"vergeben-{m.group(1).decode()}" if m else None


def eintraege(roh: bytes, seite: str) -> list[tuple[str, bytes]]:
    teile: list[bytes] = []
    for tr in ZEILE.findall(roh):
        zellen = _zellen(tr)
        if len(zellen) >= 4 and b"<h5" not in tr and _pdf(tr, seite):  # Kopfzeile mit <h5>, leere Zeilen übergangen
            teile.append(tr)
    teile += ak.elemente(roh)
    ergebnis: dict[str, bytes] = {}
    for t in teile:
        k = schluessel(seite, t)
        if k:
            ergebnis.setdefault(k, t)
    return list(ergebnis.items())


class VergabeAhwAdapter(h.ListenAdapter):
    kennung = KENNUNG
    datei_endung = "zip"
    liste_sortiert = False
    abschnitte_einzeln = True  # eine gestörte Seite hält die anderen nicht auf

    def abschnitte(self) -> Iterable[str | None]:
        return list(SEITEN)

    def _seite(self, url: str) -> bytes:
        antwort = self.abrufer.get(url)
        h.antwort_pruefen(antwort, f"Vergabeseite {url}")
        if b"IKZ Vergabestelle" not in antwort.content:
            raise RuntimeError(f"{KENNUNG}: {url} ist nicht die Seite der Vergabestelle (umgebaut?)")
        return antwort.content

    def seiten(self, abschnitt: str | None, modus: Modus, seit: date | None) -> Iterator[list[h.Eintrag]]:
        roh = self._seite(abschnitt)
        yield [h.Eintrag(schluessel=k, daten={"eintrag": e.decode("utf-8", "surrogateescape"), "seite": abschnitt}) for k, e in eintraege(roh, abschnitt)]

    def detail(self, eintrag: h.Eintrag) -> tuple[bytes, str, str]:
        d = eintrag.daten
        return ak.buendel(d["seite"], d["eintrag"].encode("utf-8", "surrogateescape")), f"{d['seite']}#{eintrag.quell_id}", eintrag.quell_id

    def begleitdateien(self, inhalt: bytes, quell_id: str) -> list[bytes]:
        seite, eintrag = ak.entbuendeln(inhalt, KENNUNG)
        url = _pdf(eintrag, seite)
        if not url:
            return []
        antwort = self.abrufer.get(url)
        h.antwort_pruefen(antwort, f"Bekanntmachungs-PDF {quell_id}")
        if not begleit.ist_pdf(antwort.content):
            raise RuntimeError(f"Bekanntmachungs-PDF {quell_id}: kein PDF ({antwort.headers.get('content-type')})")
        return [antwort.content]

    @classmethod
    def einzel_url(cls, quell_id: str, version: int | None = None) -> str:
        seite = f"{BASIS}/vergebene-auftraege" if quell_id.startswith("vergeben-") else f"{BASIS}/ausschreibungen/laufende-ausschreibungen"
        return f"{seite}#{quell_id}"

    def einzel_laden(self, quell_id: str, version: int | None = None) -> tuple[bytes, str]:
        for url in SEITEN:
            for k, e in eintraege(self._seite(url), url):
                if k == quell_id:
                    return ak.buendel(url, e), f"{url}#{quell_id}"
        raise LookupError(f"{quell_id}: auf den Seiten der Vergabestelle nicht (mehr) gelistet")

    def gesamtzahl(self) -> tuple[int, str, int]:
        return len({k for url in SEITEN for k, _ in eintraege(self._seite(url), url)}), "Einträge der drei Seiten", 0

    @classmethod
    def parse(cls, rohdaten: bytes, abgerufen_am: datetime, quell_url: str, **kwargs) -> Bekanntmachung:
        return bekanntmachung_aus_datei(rohdaten, abgerufen_am, kwargs.get("veroeffentlicht_am"))


def _ordnung(text: str | None) -> str | None:
    t = (text or "").upper()
    for k in ("VOB/A", "UVGO", "VGV", "VOL/A"):
        if k in t:
            return {"UVGO": "UVgO", "VGV": "VgV"}.get(k, k)
    return h.vergabeordnung(text)


def _verfahren(text: str | None) -> str | None:
    if not text:
        return None
    return text[0].upper() + text[1:]


def bekanntmachung_aus_datei(rohdaten: bytes, abgerufen_am: datetime, veroeffentlicht_am: datetime | None = None, **_) -> Bekanntmachung:
    seite, eintrag = ak.entbuendeln(rohdaten, KENNUNG)
    art = SEITEN.get(seite)
    if art is None:
        raise ValueError(f"{KENNUNG}: unbekannte Seite {seite}")
    quell_id = schluessel(seite, eintrag)
    if not quell_id:
        raise ValueError(f"{KENNUNG}: Eintrag ohne Kennung (subreport-Nummer, PDF oder Akkordeon)")
    pdf = _pdf(eintrag, seite)
    sub = next((m.group(1) for u, _ in ak.links(eintrag, seite) if (m := SUBREPORT.search(u))), None)
    if not sub and pdf:
        m = re.search(r"Bekanntmachung_(E\d{6,})", unquote(pdf))
        sub = m.group(1) if m else None
    if eintrag.lstrip().lower().startswith(b"<tr"):
        zellen = _zellen(eintrag)
        auftraggeber, ordnung_text, titel, termin = (zellen + [None] * 4)[:4]
        verfahren = None
        frist = h.zeitpunkt_de(termin.replace(" Uhr", "")) if termin and re.search(r"\d{1,2}\.\d{1,2}\.\d{4}", termin) else None
        text = " | ".join(z for z in zellen if z)
        ort = None
    else:
        zs = ak.zeilen(ak.koerper(eintrag))
        werte = ak.felder(zs, FELDER)
        titel = ak.kopf(eintrag)
        auftraggeber = werte.get("Auftraggeber")
        verfahren = _verfahren(werte.get("Vergabeverfahren"))
        ordnung_text = None
        frist = None
        ort = werte.get("Ort der Ausführung")  # das beauftragte Unternehmen steht im Volltext
        text = f"{titel}\n" + "\n".join(zs)
    ordnung = _ordnung(ordnung_text) or _ordnung(pdf and unquote(pdf))
    gegenstand = None if eintrag.lstrip().lower().startswith(b"<tr") else ak.felder(ak.zeilen(ak.koerper(eintrag)), FELDER).get("Auftragsgegenstand")
    return h.bekanntmachung(
        rohdaten,
        quelle=KENNUNG,
        quell_id=quell_id,
        quell_url=f"{seite}#{quell_id}",
        abgerufen_am=abgerufen_am,
        bekanntmachungsart=art,
        titel=titel,
        auftraggeber_name=auftraggeber or VERGABESTELLE,
        referenznummer=sub,
        verfahrensart=verfahren,
        verfahrensart_eforms=h.verfahrensart_eforms(verfahren),
        vergabeordnung=ordnung,
        auftragsart=wb._auftragsart(ordnung, titel or "", text[:800]),
        angebotsfrist=frist if art == "auftragsbekanntmachung" else None,
        ausfuehrungsorte=[ort] if ort else [],
        kurzbeschreibung=gegenstand if gegenstand and gegenstand != titel else None,
        veroeffentlicht_am=veroeffentlicht_am,
        volltext=text,
        volltext_quelle="seite",
        bundesland="RP",
        land="DE",
    )
