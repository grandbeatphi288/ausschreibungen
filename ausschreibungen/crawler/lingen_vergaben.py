"""Adapter abgeschlossene Auftragsvergaben der Stadt Lingen (Ems) (Kennung ``lingen-vergaben``), Welle 12 (17.11.2026).

Befund 17.11.2026 (Vorlagen-Abgleich der Klasse-A-Seiten des Kommunal-Scans): Die Seite
``/politik-rathaus-service/veroeffentlichungen/auftragsvergaben/abgeschlossene-auftragsvergaben.html`` führt die
Ex-post-Veröffentlichungen nach § 30 UVgO bzw. § 20 Abs. 3 VOB/A als Abschnitte ohne Links: Überschrift
„<Verfahren> <Datum>“ (``<p class="h2">Freihändige Vergabe 04.11.2026</p>``), darunter ein Absatz mit
„Auftragsgegenstand“, „Ausführungsort bzw. Zeitraum der Leistung“, „Auftragnehmer“, „Auftraggeber“ (52 Einträge). Eine
Seite für laufende Ausschreibungen gibt es nicht (die Stadt schreibt über Plattformen aus).

Rohdatei: ZIP aus ``akkordeon`` (``seite.url``, ``eintrag.html`` = Überschrift und Absatz byte-genau). Die Einträge
haben keine Kennung; Quell-ID ist „<Datum>-<Gegenstand als Kürzel>-<Prüfsumme über Verfahren, Gegenstand, Ort und
Auftragnehmer>“ (dieselbe Leistung erscheint am selben Tag mehrfach mit verschiedenen Orten, Entkusselungsarbeiten
inner- und außerhalb der Naturschutzgebiete).
"""

from __future__ import annotations

import hashlib
import re
from collections.abc import Iterator
from datetime import date, datetime

from ausschreibungen.crawler import akkordeon as ak
from ausschreibungen.crawler import html_hilfen as h
from ausschreibungen.crawler import kommunal_dvv as kd
from ausschreibungen.crawler import kommunal_weblication as wb
from ausschreibungen.crawler.basis import Modus
from ausschreibungen.model.schema import Bekanntmachung

KENNUNG = "lingen-vergaben"
SEITE = "https://www.lingen.de/politik-rathaus-service/veroeffentlichungen/auftragsvergaben/abgeschlossene-auftragsvergaben.html"
AUFTRAGGEBER = "Stadt Lingen (Ems)"
EINTRAG = re.compile(rb'<p class="h2">(?:(?!</p>).)*?\d{1,2}\.\d{1,2}\.\d{4}\s*</p>\s*<p>.*?</p>', re.S)
KOPF = re.compile(r"^(.*?)\s+(\d{1,2}\.\d{1,2}\.\d{4})$")
FELDER = ("Auftragsgegenstand", "Ausführungsort bzw. Zeitraum der Leistung", "Auftragnehmer", "Auftraggeber")


def _zeilen(eintrag: bytes) -> list[str]:
    return [z for z in (h.norm(z) for z in h.zeilen(h.dokument(b"<div>" + eintrag + b"</div>"))) if z]


def felder(eintrag: bytes) -> tuple[str | None, date | None, dict[str, str]]:
    zs = _zeilen(eintrag)
    kopf = KOPF.match(zs[0]) if zs else None
    werte: dict[str, str] = {}
    for z in zs[1:]:
        name, _, wert = z.partition(":")
        if name.strip() in FELDER and wert.strip():
            werte[name.strip()] = wert.strip()
    return (kopf.group(1) if kopf else None), (h.datum_de(kopf.group(2)) if kopf else None), werte


def schluessel(eintrag: bytes) -> str | None:
    verfahren, tag, w = felder(eintrag)
    gegenstand = w.get("Auftragsgegenstand")
    if not tag or not gegenstand:
        return None
    kuerzel = re.sub(r"[^a-z0-9]+", "-", gegenstand.lower().translate(str.maketrans({"ä": "ae", "ö": "oe", "ü": "ue", "ß": "ss"}))).strip("-")[:50].rstrip("-")
    pruef = hashlib.sha256("|".join([verfahren or "", gegenstand, w.get(FELDER[1], ""), w.get("Auftragnehmer", "")]).encode("utf-8")).hexdigest()[:8]
    return f"{tag.isoformat()}-{kuerzel}-{pruef}"


def eintraege(roh: bytes) -> list[tuple[str, bytes]]:
    ergebnis: dict[str, bytes] = {}
    for m in EINTRAG.finditer(roh):
        k = schluessel(m.group(0))
        if k:
            ergebnis.setdefault(k, m.group(0))
    return list(ergebnis.items())


class LingenVergabenAdapter(h.ListenAdapter):
    kennung = KENNUNG
    datei_endung = "zip"
    liste_sortiert = False

    def _seite(self) -> tuple[bytes, str]:
        antwort = self.abrufer.get(SEITE)
        h.antwort_pruefen(antwort, "Abgeschlossene Auftragsvergaben")
        if b'class="h2"' not in antwort.content:
            raise RuntimeError(f"{KENNUNG}: keine Abschnitte auf {antwort.url} (Seite umgebaut?)")
        return antwort.content, str(antwort.url)

    def seiten(self, abschnitt: str | None, modus: Modus, seit: date | None) -> Iterator[list[h.Eintrag]]:
        roh, url = self._seite()
        yield [h.Eintrag(schluessel=k, veroeffentlicht_am=kd._berlin(felder(e)[1]),
                         daten={"eintrag": e.decode("utf-8", "surrogateescape"), "seite": url}) for k, e in eintraege(roh)]

    def detail(self, eintrag: h.Eintrag) -> tuple[bytes, str, str]:
        d = eintrag.daten
        return ak.buendel(d["seite"], d["eintrag"].encode("utf-8", "surrogateescape")), self.einzel_url(eintrag.quell_id), eintrag.quell_id

    @classmethod
    def einzel_url(cls, quell_id: str, version: int | None = None) -> str:
        return f"{SEITE}#{quell_id}"

    def einzel_laden(self, quell_id: str, version: int | None = None) -> tuple[bytes, str]:
        roh, url = self._seite()
        for k, e in eintraege(roh):
            if k == quell_id:
                return ak.buendel(url, e), self.einzel_url(quell_id)
        raise LookupError(f"{quell_id}: nicht (mehr) auf der Seite")

    def gesamtzahl(self) -> tuple[int, str, int]:
        roh, _ = self._seite()
        return len(eintraege(roh)), "Abschnitte mit Datum und Auftragsgegenstand auf der Seite", 0

    @classmethod
    def parse(cls, rohdaten: bytes, abgerufen_am: datetime, quell_url: str, **kwargs) -> Bekanntmachung:
        return bekanntmachung_aus_datei(rohdaten, abgerufen_am, kwargs.get("veroeffentlicht_am"))


def bekanntmachung_aus_datei(rohdaten: bytes, abgerufen_am: datetime, veroeffentlicht_am: datetime | None = None, **_) -> Bekanntmachung:
    _, eintrag = ak.entbuendeln(rohdaten, KENNUNG)
    quell_id = schluessel(eintrag)
    if not quell_id:
        raise ValueError(f"{KENNUNG}: Abschnitt ohne Datum oder Auftragsgegenstand")
    verfahren, tag, w = felder(eintrag)
    titel = w["Auftragsgegenstand"]
    ort = w.get(FELDER[1])
    auftraggeber = w.get("Auftraggeber", "")
    name = auftraggeber.split(",", 1)[0].strip() or AUFTRAGGEBER
    # Freihändige Vergabe gibt es nur nach VOB/A, Verhandlungsvergabe nur nach UVgO; die beschränkte Ausschreibung nennt
    # die Seite für beide Ordnungen
    ordnung = h.vergabeordnung(verfahren) or {"Freihändige Vergabe": "VOB/A", "Verhandlungsvergabe": "UVgO"}.get(verfahren or "")
    text = "\n".join(_zeilen(eintrag))
    return h.bekanntmachung(
        rohdaten,
        quelle=KENNUNG,
        quell_id=quell_id,
        quell_url=f"{SEITE}#{quell_id}",
        abgerufen_am=abgerufen_am,
        bekanntmachungsart="vergabebekanntmachung",
        titel=titel,
        auftraggeber_name=name,
        auftraggeber=h.Adresse(ort="Lingen (Ems)", land="DE"),
        verfahrensart=verfahren,
        verfahrensart_eforms=h.verfahrensart_eforms(verfahren),
        vergabeordnung=ordnung,
        auftragsart=wb._auftragsart(ordnung, titel, text[:800]),
        ausfuehrungsorte=[ort] if ort else [],
        veroeffentlicht_am=kd._berlin(tag) or veroeffentlicht_am,
        volltext=text,
        volltext_quelle="seite",
        bundesland="NI",
        land="DE",
    )
