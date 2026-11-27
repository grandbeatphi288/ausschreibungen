"""Adapter Einkaufsportal der LMBV (Lausitzer und Mitteldeutsche Bergbau-Verwaltungsgesellschaft mbH, Kennung
``lmbv-einkauf``), Welle 11 (17.11.2026).

Befund 17.11.2026: Seit 3.8.2026 schreibt die LMBV über xvergabe.de aus (schon angebunden). Das Einkaufsportal
``einkauf.lmbv.de`` führt daneben zwei PDF-Listen nach § 20 VOB/A und § 30 UVgO:

* ``doc/InformationVergebeneAuftraege.pdf``: vergebene Aufträge (beschränkte Ausschreibungen und freihändige Vergaben),
  Tabelle mit den Spalten Vertrag, VV (Verfahren: „F UVgO“, „B VOB/A“ …), Umfang der Leistung, Lieferant, LZ-Beginn,
  LZ-Ende; am 17.11.2026 20 Zeilen (Stand 07.10.2026).
* ``doc/InformationBeschraenkteAusschreibungen.pdf``: beabsichtigte beschränkte Ausschreibungen (Vergabe-Nr., Titel,
  voraussichtliche Laufzeit, Versand VGU, Ort der Ausführung); am 17.11.2026 „aktuell keine“.

Die Spalten liest der Layout-Modus von pypdf (feste Zeichenpositionen ab der Kopfzeile); eine Zeile, die nur in der
Spalte „Umfang der Leistung“ Text hat, setzt die Zeile davor fort.

Rohdatei: ZIP mit ``liste.url``, ``eintrag.txt`` (Schlüssel der Zeile: Vertrag bzw. Vergabe-Nr. und Leistung) und
``liste.pdf`` (das PDF unverändert). Quell-ID ``<Vertrag>-<Kurzform der Leistung>``, weil ein Vertrag mehrere Zeilen
haben kann (46000859: Betriebsführung und Bereitschaft). Auftraggeber ist die LMBV.
"""

from __future__ import annotations

import io
import re
import unicodedata
import zipfile
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from datetime import date, datetime

from ausschreibungen.crawler import begleit
from ausschreibungen.crawler import html_hilfen as h
from ausschreibungen.crawler.basis import Modus
from ausschreibungen.model.schema import Bekanntmachung

KENNUNG = "lmbv-einkauf"
BASIS = "https://einkauf.lmbv.de/doc/"
LISTEN = {
    BASIS + "InformationVergebeneAuftraege.pdf": "vergabebekanntmachung",
    BASIS + "InformationBeschraenkteAusschreibungen.pdf": "vorinformation",
}
AUFTRAGGEBER = "Lausitzer und Mitteldeutsche Bergbau-Verwaltungsgesellschaft mbH (LMBV)"
ZIP_ZEIT = (2026, 1, 1, 0, 0, 0)
# Kopfzeilen der beiden Listen: Spaltenname → Feld
KOPF_VERGEBEN = (("Vertrag", "nummer"), ("VV", "verfahren"), ("Umfang der Leistung", "leistung"), ("Lieferant", "lieferant"),
                 ("LZ-Beginn", "beginn"), ("LZ-Ende", "ende"))
KOPF_BEABSICHTIGT = (("Vergabe-Nr.", "nummer"), ("Titel", "leistung"), ("Voraussichtliche Laufzeit", "laufzeit"), ("Versand", "versand"),
                     ("Ort der Ausführung", "ort"))
VERFAHREN = {
    ("B", "VOB/A"): "Beschränkte Ausschreibung ohne öffentlichen Teilnahmewettbewerb",
    ("B", "UVgO"): "Beschränkte Ausschreibung ohne Teilnahmewettbewerb",
    ("F", "VOB/A"): "Freihändige Vergabe",
    ("F", "UVgO"): "Verhandlungsvergabe ohne Teilnahmewettbewerb",
}


@dataclass
class Zeile:
    werte: dict[str, str]

    @property
    def schluessel(self) -> str:
        kurz = unicodedata.normalize("NFKD", self.werte.get("leistung", "")).encode("ascii", "ignore").decode().lower()
        kurz = re.sub(r"[^a-z0-9]+", "-", kurz).strip("-")[:60].rstrip("-")
        return f"{self.werte.get('nummer', '').strip()}-{kurz}" if kurz else self.werte.get("nummer", "").strip()


def layout_text(pdf: bytes) -> list[str]:
    from pypdf import PdfReader

    zeilen = []
    for seite in PdfReader(io.BytesIO(pdf)).pages:
        zeilen += [z for z in (seite.extract_text(extraction_mode="layout") or "").splitlines() if z.strip()]
    return zeilen


# Zeile der vergebenen Aufträge: Vertrag, Verfahren und die beiden Daten sind fest; dazwischen Leistung und Lieferant,
# getrennt an der Spalte „Lieferant“ (Werte beginnen bis zu 4 Zeichen links vor ihrer Überschrift; Befund 17.11.2026)
VERGEBEN = re.compile(r"^\s*(?P<nummer>\d{6,})\s+(?P<verfahren>[BF]\s+(?:VOB/A|UVgO|VgV))\s+(?P<mitte>.*?)\s+"
                      r"(?P<beginn>\d{2}\.\d{2}\.\d{4})\s+(?P<ende>\d{2}\.\d{2}\.\d{4})\s*$")
NEBENZEILE = re.compile(r"^\s*(?:Stand:|Autor:|Seite \d)|aktuell keine")


def zeilen_der_liste(pdf: bytes) -> list[Zeile]:
    text = layout_text(pdf)
    for i, z in enumerate(text):
        if "Vertrag" in z and "Lieferant" in z:
            grenze = z.index("Lieferant")
            ergebnis: list[Zeile] = []
            for zeile in text[i + 1:]:
                if NEBENZEILE.search(zeile):
                    continue
                m = VERGEBEN.match(zeile)
                if m:
                    # Leistung und Lieferant trennt die breiteste Lücke (die Werte stehen nicht unter ihren
                    # Überschriften; in der Leistung selbst höchstens drei Leerzeichen, „ÜL  3a   - Bohrungen“)
                    mitte, start = m["mitte"], m.start("mitte")
                    luecken = list(re.finditer(r"\s{4,}", mitte)) or list(re.finditer(r"\s{2,}", mitte))
                    teil = max(luecken, key=lambda x: (len(x.group()), x.start())) if luecken else None
                    leistung, lieferant = (mitte[:teil.start()], mitte[teil.end():]) if teil else (mitte, "")
                    if teil:
                        grenze = start + teil.end()
                    ergebnis.append(Zeile({"nummer": m["nummer"], "verfahren": re.sub(r"\s+", " ", m["verfahren"]),
                                           "leistung": h.norm(leistung) or "", "lieferant": h.norm(lieferant) or "",
                                           "beginn": m["beginn"], "ende": m["ende"]}))
                elif ergebnis and zeile.strip():  # Fortsetzung einer umbrochenen Leistung bzw. eines Lieferanten
                    feld = "leistung" if len(zeile) - len(zeile.lstrip()) < grenze else "lieferant"
                    ergebnis[-1].werte[feld] = f"{ergebnis[-1].werte[feld]} {h.norm(zeile)}".strip()
            return ergebnis
        if "Vergabe-Nr." in z and "Titel" in z:
            spalten = sorted((z.index(name), feld) for name, feld in KOPF_BEABSICHTIGT if name in z)
            grenzen = [0] + [max(0, p - 4) for p, _ in spalten[1:]] + [10_000]
            ergebnis = []
            for zeile in text[i + 1:]:
                if NEBENZEILE.search(zeile) or not zeile.strip():
                    continue
                teile = {feld: h.norm(zeile[grenzen[j]:grenzen[j + 1]]) or "" for j, (_, feld) in enumerate(spalten)}
                erstes = zeile.split()[0]
                if re.match(r"^[\w/.-]*\d[\w/.-]*$", erstes) and len(erstes) >= 4:
                    teile["nummer"] = erstes
                    ergebnis.append(Zeile(teile))
                elif ergebnis:
                    ergebnis[-1].werte["leistung"] = f"{ergebnis[-1].werte.get('leistung', '')} {h.norm(zeile)}".strip()
            return ergebnis
    return []


def buendel(liste: str, schluessel: str, pdf: bytes) -> bytes:
    puffer = io.BytesIO()
    with zipfile.ZipFile(puffer, "w", zipfile.ZIP_DEFLATED) as archiv:
        for name, inhalt in (("liste.url", liste.encode()), ("eintrag.txt", schluessel.encode()), ("liste.pdf", pdf)):
            info = zipfile.ZipInfo(name, date_time=ZIP_ZEIT)
            info.compress_type = zipfile.ZIP_DEFLATED
            archiv.writestr(info, inhalt)
    return puffer.getvalue()


def entbuendeln(rohdaten: bytes) -> tuple[str, str, bytes]:
    try:
        with zipfile.ZipFile(io.BytesIO(rohdaten)) as archiv:
            if not {"liste.url", "eintrag.txt", "liste.pdf"} <= set(archiv.namelist()):
                raise ValueError(f"{KENNUNG}: ZIP ohne liste.url/eintrag.txt/liste.pdf")
            return archiv.read("liste.url").decode(), archiv.read("eintrag.txt").decode(), archiv.read("liste.pdf")
    except zipfile.BadZipFile as fehler:
        raise ValueError(f"{KENNUNG}: Rohdatei ist kein ZIP") from fehler


class LmbvEinkaufAdapter(h.ListenAdapter):
    kennung = KENNUNG
    datei_endung = "zip"
    liste_sortiert = False

    def abschnitte(self) -> Iterable[str | None]:
        return list(LISTEN)

    def _pdf(self, url: str) -> bytes:
        antwort = self.abrufer.get(url)
        h.antwort_pruefen(antwort, f"Liste {url}")
        if not begleit.ist_pdf(antwort.content):
            raise RuntimeError(f"{KENNUNG}: {url} ist kein PDF ({antwort.headers.get('content-type')})")
        return antwort.content

    def seiten(self, abschnitt: str | None, modus: Modus, seit: date | None) -> Iterator[list[h.Eintrag]]:
        pdf = self._pdf(abschnitt)
        zeilen = zeilen_der_liste(pdf)
        if not zeilen and b"aktuell keine" not in pdf and "aktuell keine" not in " ".join(layout_text(pdf)):
            raise RuntimeError(f"{KENNUNG}: {abschnitt} ohne lesbare Tabelle (Aufbau geändert?)")
        self.__dict__.setdefault("_pdfs", {})[abschnitt] = pdf
        yield [h.Eintrag(schluessel=z.schluessel, daten={"liste": abschnitt, "titel": z.werte.get("leistung")}) for z in zeilen]

    def detail(self, eintrag: h.Eintrag) -> tuple[bytes, str, str]:
        liste = eintrag.daten["liste"]
        pdf = self.__dict__.get("_pdfs", {}).get(liste) or self._pdf(liste)
        return buendel(liste, eintrag.quell_id, pdf), f"{liste}#{eintrag.quell_id}", eintrag.quell_id

    @classmethod
    def einzel_url(cls, quell_id: str, version: int | None = None) -> str:
        return f"{BASIS}InformationVergebeneAuftraege.pdf#{quell_id}"

    def einzel_laden(self, quell_id: str, version: int | None = None) -> tuple[bytes, str]:
        for liste in LISTEN:
            for seite in self.seiten(liste, "full", None):
                for e in seite:
                    if e.schluessel == quell_id:
                        inhalt, url, _ = self.detail(e)
                        return inhalt, url
        raise LookupError(f"{quell_id}: in keiner der beiden Listen (mehr)")

    def gesamtzahl(self) -> tuple[int, str, int]:
        return sum(len(s) for liste in LISTEN for s in self.seiten(liste, "full", None)), "Zeilen der beiden PDF-Listen", 0

    @classmethod
    def parse(cls, rohdaten: bytes, abgerufen_am: datetime, quell_url: str, **kwargs) -> Bekanntmachung:
        return bekanntmachung_aus_datei(rohdaten, abgerufen_am, kwargs.get("veroeffentlicht_am"))


def bekanntmachung_aus_datei(rohdaten: bytes, abgerufen_am: datetime, veroeffentlicht_am: datetime | None = None, **_) -> Bekanntmachung:
    liste, schluessel, pdf = entbuendeln(rohdaten)
    art = LISTEN.get(liste)
    if art is None:
        raise ValueError(f"{KENNUNG}: unbekannte Liste {liste}")
    zeile = next((z for z in zeilen_der_liste(pdf) if z.schluessel == schluessel), None)
    if zeile is None:
        raise ValueError(f"{KENNUNG}: Zeile {schluessel} nicht in der Liste")
    w = zeile.werte
    vv = re.match(r"^([BF])\s+(VOB/A|UVgO|VgV)$", w.get("verfahren", ""))
    verfahren = VERFAHREN.get((vv.group(1), vv.group(2))) if vv else None
    ordnung = vv.group(2) if vv else None
    text = " | ".join(f"{k}: {v}" for k, v in w.items() if v)
    return h.bekanntmachung(
        rohdaten,
        quelle=KENNUNG,
        quell_id=schluessel,
        quell_url=f"{liste}#{schluessel}",
        abgerufen_am=abgerufen_am,
        bekanntmachungsart=art,
        titel=w.get("leistung") or w.get("nummer"),
        auftraggeber_name=AUFTRAGGEBER,
        auftraggeber=h.Adresse(strasse="Knappenstraße 1", plz="01968", ort="Senftenberg", land="DE"),
        referenznummer=w.get("nummer"),
        verfahrensart=verfahren,
        verfahrensart_eforms=h.verfahrensart_eforms(verfahren),
        vergabeordnung=ordnung,
        auftragsart="bauleistung" if ordnung == "VOB/A" else "unbekannt",
        ausfuehrungsbeginn=h.datum_de(w.get("beginn")),
        ausfuehrungsende=h.datum_de(w.get("ende")),
        ausfuehrungsorte=[w["ort"]] if w.get("ort") else [],
        veroeffentlicht_am=veroeffentlicht_am,
        volltext=text,
        volltext_quelle="pdf",
        bundesland="BB",
        land="DE",
    )
