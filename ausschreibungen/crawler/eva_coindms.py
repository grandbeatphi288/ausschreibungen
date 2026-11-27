"""e-VA-Bieterportale (CoinDMS, VIZSON Data Management), Welle 9 (14.11.2026): Charité (``vergabeplattform-charite``)
und DFG (``vergabeplattform-dfg``).

Befund 14.11.2026: Die Startseite (``/``, „Öffentliche Verfahren“) zeigt alle laufenden Verfahren in einer Tabelle
``table.cep_tenderTable`` (serverseitig, ohne Seiten): je Zeile ``tr[data-tendersid]`` mit Vergabenummer, Kurzbezeichnung,
Frist („Antrag / Angebot einzureichen bis“, ``data-sort-value`` ISO), Verfahrensart und Leistungsart, bei der DFG
zusätzlich „Auftraggeber“. Eine öffentliche Detailseite gibt es nicht; die Vergabeunterlagen gibt es nur über ein
Formular mit E-Mail-Adresse (nicht genutzt). Rohdatei ist deshalb die unveränderte Tabellenzeile ``<tr …>…</tr>``.
Der Auftraggeber ist, wo die Tabelle ihn nicht nennt, die Betreiberin des Portals (Charité). Weitere Instanzen
(PD: Auftraggeber nicht genannt, Verfahren im Auftrag Dritter; UdK 0, KHS 1 Verfahren; BA Spandau, JSD mit
fehlerhaftem Zertifikat) sind nicht angebunden.

Nachtrag 24.11.2026 (Ex-post gleichberechtigt): zweiter Abschnitt „Abgeschlossene Verfahren“ (``/uebersichtav.php``,
Charité 38, DFG 8 Verfahren). Gleiche Tabelle, aber Spalten Vergabenummer, Kurzbezeichnung, Verfahrensart, Auftraggeber
(``data-column-index`` 1 bis 4, ohne Frist und ohne Datum); unter jeder Zeile eine Zeile ``tr.cep_detailsRow`` mit
derselben ``data-tendersid`` und „Bezuschlagte Unternehmen: Los …“. Rohdatei sind beide Zeilen unverändert hintereinander,
Quell-ID ``vergeben-<tendersid>`` (dieselbe Nummer wie das laufende Verfahren, eigene Vergabebekanntmachung).
"""

from __future__ import annotations

import re
from collections.abc import Iterator
from datetime import date, datetime

from ausschreibungen.crawler import html_hilfen as h
from ausschreibungen.crawler.basis import Modus
from ausschreibungen.model.schema import Bekanntmachung

ZEILE = re.compile(r'<tr\b[^>]*\bdata-tendersid="(\d+)"[^>]*>')
DETAILZEILE = re.compile(r'^<tr\b[^>]*\bclass="[^"]*\bcep_detailsRow\b')
VERGEBEN = "vergeben"
VERGEBEN_PRAEFIX = "vergeben-"
AV_SPALTEN = ("nummer", "titel", "verfahren", "auftraggeber")  # „Abgeschlossene Verfahren“: data-column-index 1 bis 4


def zeilen_roh(text: str) -> list[tuple[str, str]]:
    """(Kennung, unveränderte Tabellenzeile) in der Reihenfolge der Seite."""
    ergebnis = []
    for m in ZEILE.finditer(text):
        ende = text.find("</tr>", m.end())
        if ende >= 0:
            ergebnis.append((m.group(1), text[m.start(): ende + len("</tr>")]))
    return ergebnis


def zeilen_vergeben(text: str) -> list[tuple[str, str]]:
    """„Abgeschlossene Verfahren“: (Kennung, Verfahrenszeile samt folgender Zeile „Bezuschlagte Unternehmen“). Die
    Zeilen stehen unverändert hintereinander, der Leerraum dazwischen fällt weg."""
    ergebnis: list[tuple[str, str]] = []
    for kennung, tr in zeilen_roh(text):
        if DETAILZEILE.match(tr):
            if ergebnis and ergebnis[-1][0] == kennung:
                ergebnis[-1] = (kennung, ergebnis[-1][1] + tr)
            continue
        ergebnis.append((kennung, tr))
    return ergebnis


class EvaCoindmsAdapter(h.ListenAdapter):
    kennung = ""
    basis = ""
    betreiber: str | None = None  # Auftraggeber, wenn die Tabelle keine Spalte „Auftraggeber“ hat
    spalten: tuple[str, ...] = ("nummer", "titel", "frist", "verfahren")
    liste_sortiert = False  # Tabelle nach Vergabenummer, nicht nach Veröffentlichung

    @classmethod
    def liste_url(cls, abschnitt: str | None = None) -> str:
        return f"{cls.basis}/uebersichtav.php" if abschnitt == VERGEBEN else f"{cls.basis}/"

    def _liste(self, abschnitt: str | None = None) -> str:
        antwort = self.abrufer.get(self.liste_url(abschnitt))
        h.antwort_pruefen(antwort, "Abgeschlossene Verfahren" if abschnitt == VERGEBEN else "Öffentliche Verfahren")
        return antwort.text

    def _zeilen(self, abschnitt: str | None) -> list[tuple[str, str]]:
        if abschnitt == VERGEBEN:
            return [(VERGEBEN_PRAEFIX + k, tr) for k, tr in zeilen_vergeben(self._liste(VERGEBEN))]
        return zeilen_roh(self._liste())

    def abschnitte(self):
        return [None, VERGEBEN]

    def seiten(self, abschnitt: str | None, modus: Modus, seit: date | None) -> Iterator[list[h.Eintrag]]:
        yield [h.Eintrag(schluessel=k, daten={"tr": tr}) for k, tr in self._zeilen(abschnitt)]

    def detail(self, eintrag: h.Eintrag) -> tuple[bytes, str, str]:
        return eintrag.daten["tr"].encode("utf-8"), self.einzel_url(eintrag.quell_id), eintrag.quell_id

    @classmethod
    def einzel_url(cls, quell_id: str, version: int | None = None) -> str:
        if quell_id.startswith(VERGEBEN_PRAEFIX):
            return f"{cls.basis}/uebersichtav.php#{quell_id.removeprefix(VERGEBEN_PRAEFIX)}"  # nur die Liste, ohne Detailseite
        return f"{cls.basis}/?pt={quell_id}"  # Abgabe-Link der Zeile (Anmeldung), kennzeichnet das Verfahren

    def einzel_laden(self, quell_id: str, version: int | None = None) -> tuple[bytes, str]:
        for kennung, tr in self._zeilen(VERGEBEN if quell_id.startswith(VERGEBEN_PRAEFIX) else None):
            if kennung == quell_id:
                return tr.encode("utf-8"), self.einzel_url(quell_id)
        raise LookupError(f"{quell_id}: nicht (mehr) unter den öffentlichen bzw. abgeschlossenen Verfahren")

    def gesamtzahl(self) -> tuple[int, str, int]:
        return len(self._zeilen(None)) + len(self._zeilen(VERGEBEN)), "öffentliche und abgeschlossene Verfahren laut Tabellen", 0

    @classmethod
    def parse(cls, rohdaten: bytes, abgerufen_am: datetime, quell_url: str, **kwargs) -> Bekanntmachung:
        return bekanntmachung_aus_zeile(rohdaten, abgerufen_am, cls, kwargs.get("veroeffentlicht_am"),
                                        vergeben="/uebersichtav.php" in (quell_url or ""))

    @classmethod
    def aus_datei(cls, rohdaten: bytes, abgerufen_am: datetime, veroeffentlicht_am: datetime | None = None, dateiname: str | None = None,
                  **_) -> Bekanntmachung:
        name = (dateiname or "").rsplit("/", 1)[-1]
        return bekanntmachung_aus_zeile(rohdaten, abgerufen_am, cls, veroeffentlicht_am, vergeben=name.startswith(VERGEBEN_PRAEFIX))


def _unternehmen(detailzeile) -> str | None:
    """„Bezuschlagte Unternehmen:“ mit Los und Anschrift, je Los eine Zeile („Los 1, Standardlos: Siemens AG, …“)."""
    if detailzeile is None:
        return None
    zeilen = [z for z in h.zeilen(detailzeile) if z and not z.startswith("Bezuschlagte Unternehmen")]
    return "; ".join(zeilen) or None


def bekanntmachung_aus_zeile(rohdaten: bytes, abgerufen_am: datetime, klasse: type[EvaCoindmsAdapter], veroeffentlicht_am: datetime | None = None,
                             vergeben: bool = False) -> Bekanntmachung:
    doc = h.dokument(b"<table>" + rohdaten + b"</table>")
    tr = h.erstes(doc, "//tr[@data-tendersid][not(contains(@class,'cep_detailsRow'))]")
    if tr is None:
        raise ValueError(f"{klasse.kennung}: keine Verfahrenszeile (tr mit data-tendersid)")
    vergeben = vergeben or h.erstes(doc, "//tr[contains(@class,'cep_detailsRow')]") is not None
    if vergeben:
        return _vergabe_aus_zeile(rohdaten, abgerufen_am, klasse, tr, h.erstes(doc, "//tr[contains(@class,'cep_detailsRow')]"), veroeffentlicht_am)
    zellen = {td.get("data-column-index"): td for td in tr.xpath("./td")}
    spalte = dict(zip(klasse.spalten, ("1", "2", "4", "5", "6")))
    verfahren_zeilen = h.zeilen(zellen.get(spalte["verfahren"]))
    verfahren = verfahren_zeilen[0] if verfahren_zeilen else None
    leistung = verfahren_zeilen[1] if len(verfahren_zeilen) > 1 else None
    frist = h.iso_zeitpunkt((zellen.get(spalte["frist"]).get("data-sort-value") or "").replace(" ", "T")) if zellen.get(spalte["frist"]) is not None else None
    auftraggeber = h.text(zellen.get(spalte["auftraggeber"])) if "auftraggeber" in spalte else None
    mit_teilnahme = bool(verfahren and re.search(r"teilnahmewettbewerb|nicht\s*offen|nichtoffen", verfahren, re.I)) and "ohne teilnahmewettbewerb" not in verfahren.lower()
    return h.bekanntmachung(
        rohdaten,
        quelle=klasse.kennung,
        quell_id=tr.get("data-tendersid"),
        quell_url=klasse.einzel_url(tr.get("data-tendersid")),
        abgerufen_am=abgerufen_am,
        bekanntmachungsart="auftragsbekanntmachung",
        titel=h.text(zellen.get(spalte["titel"])),
        auftraggeber_name=auftraggeber or klasse.betreiber,
        referenznummer=h.text(zellen.get(spalte["nummer"])),
        verfahrensart=verfahren,
        verfahrensart_eforms=h.verfahrensart_eforms(verfahren),
        # „Waren und Dienstleistungen“ ist gemischt: offen lassen; „Bauleistungen“, „soziale … Dienstleistungen“ eindeutig
        auftragsart="unbekannt" if leistung and "waren" in leistung.lower() and "dienst" in leistung.lower() else h.auftragsart(leistung),
        # „Antrag / Angebot einzureichen bis“: bei Teilnahmewettbewerb die Frist für Teilnahmeanträge
        angebotsfrist=None if mit_teilnahme else frist,
        teilnahmefrist=frist if mit_teilnahme else None,
        veroeffentlicht_am=veroeffentlicht_am,
        volltext=" | ".join(x for x in (h.text(zellen.get(spalte[s])) for s in klasse.spalten) if x) or None,
        volltext_quelle="seite",
        land="DE",
    )


def _vergabe_aus_zeile(rohdaten: bytes, abgerufen_am: datetime, klasse: type[EvaCoindmsAdapter], tr, detailzeile,
                       veroeffentlicht_am: datetime | None) -> Bekanntmachung:
    """„Abgeschlossene Verfahren“: Spalten 1 bis 4, bezuschlagte Unternehmen aus der Detailzeile (in den Volltext)."""
    zellen = {td.get("data-column-index"): td for td in tr.xpath("./td")}
    spalte = dict(zip(AV_SPALTEN, ("1", "2", "3", "4")))
    verfahren_zeilen = h.zeilen(zellen.get(spalte["verfahren"]))
    verfahren = verfahren_zeilen[0] if verfahren_zeilen else None
    leistung = verfahren_zeilen[1] if len(verfahren_zeilen) > 1 else None
    unternehmen = _unternehmen(detailzeile)
    kennung = VERGEBEN_PRAEFIX + tr.get("data-tendersid")
    werte = [h.text(zellen.get(spalte[s])) for s in AV_SPALTEN]
    return h.bekanntmachung(
        rohdaten,
        quelle=klasse.kennung,
        quell_id=kennung,
        quell_url=klasse.einzel_url(kennung),
        abgerufen_am=abgerufen_am,
        bekanntmachungsart="vergabebekanntmachung",
        titel=h.text(zellen.get(spalte["titel"])),
        auftraggeber_name=h.text(zellen.get(spalte["auftraggeber"])) or klasse.betreiber,
        referenznummer=h.text(zellen.get(spalte["nummer"])),
        verfahrensart=verfahren,
        verfahrensart_eforms=h.verfahrensart_eforms(verfahren),
        auftragsart="unbekannt" if leistung and "waren" in leistung.lower() and "dienst" in leistung.lower() else h.auftragsart(leistung),
        veroeffentlicht_am=veroeffentlicht_am,
        volltext=" | ".join(x for x in [*werte, f"Bezuschlagte Unternehmen: {unternehmen}" if unternehmen else None] if x) or None,
        volltext_quelle="seite",
        land="DE",
    )


class ChariteAdapter(EvaCoindmsAdapter):
    kennung = "vergabeplattform-charite"
    basis = "https://vergabeplattform.charite.de"
    betreiber = "Charité – Universitätsmedizin Berlin"


class DfgAdapter(EvaCoindmsAdapter):
    kennung = "vergabeplattform-dfg"
    basis = "https://bieterportal.dfg.e-va.eu"
    spalten = ("nummer", "titel", "frist", "verfahren", "auftraggeber")


ADAPTER = (ChariteAdapter, DfgAdapter)
