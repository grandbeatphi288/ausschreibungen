"""Adapter aumass (plattform.aumass.de, Kennung ``plattform-aumass``), Welle 2 (11.11.2026).

Freigabe ``testphase`` (Nutzerentscheidung 8.11. und 11.11.2026): robots.txt sperrt alles
(„User-agent: * / Disallow: /“); in der Testphase wird trotzdem abgerufen, mit 5 s Abstand und
identifizierendem User-Agent, Daten nur im Heimnetz.

Zugang (Befund 11.11.2026, ohne Browser):

* Trefferliste: ``/Tender/Search`` (Sitzung) und dann wie die Seite selbst
  ``POST /Home/TenderSearch`` mit JSON ``{"Page": n, "Rows": 100, "Filters": [...]}``; die Antwort
  ist HTML (``tr.publication-header`` mit ``data-aumassid`` und ``data-href`` = GUID, dazu je
  Eintrag eine Infozeile mit Ort, Angebotsfrist, Verfahren und eine Zeile mit
  Veröffentlichungsdatum, Beschreibung, CPV). 11.443 Einträge am 11.11.2026 (``IsAwarded=0``).
  **Sortiert nach Angebotsfrist, nicht nach Veröffentlichung**: ``liste_sortiert = False``.
* Detail: ``/Publication/TenderPreview?id=<GUID>`` (``/Veroeffentlichung/<AV-Nummer>`` leitet
  dorthin), Tabelle ``table.tblform`` mit AV-Nummer, Veröffentlichungsdatum, Vergabenummer,
  Auftraggeber, Titel, Kurztext, Art des Vertrages, Ausschreibungstyp, Vergaberegime, Ende der
  Angebotsfrist, CPV Codes, teils Ausführungsort und NUTS-Code und oft „Ausschreibungsdetails“ =
  Link auf dieselbe Bekanntmachung beim Datenservice (``noticeId=…``; Grundlage für die
  Lückenmessung). Solche Einträge sind Übernahmen aus dem Datenservice: Veröffentlichungsdatum
  „Siehe Veröffentlichungstext“, Fristen als Platzhalter (31.12.2040 bzw. 31.12.2099 → leer).

Quell-ID ist die AV-Nummer (z. B. ``AV28E3D9``).
"""

from __future__ import annotations

import json
import re
from collections.abc import Iterator
from datetime import date, datetime

from ausschreibungen.crawler import html_hilfen as h
from ausschreibungen.crawler.basis import Modus
from ausschreibungen.model.schema import Bekanntmachung

KENNUNG = "plattform-aumass"
BASIS_URL = "https://plattform.aumass.de"
SUCHE = f"{BASIS_URL}/Tender/Search"
LISTE = f"{BASIS_URL}/Home/TenderSearch"
DETAIL = f"{BASIS_URL}/Publication/TenderPreview?id={{guid}}"
ZEILEN = 100
MAX_SEITEN = 500
AV = re.compile(r"^AV[0-9A-F]{6,}(?:-[A-Z]{1,4})?$")  # auch „AV27EA0F-EU“
NUTS = re.compile(r"\((DE[0-9A-Z]{1,3})\)")
DOE_LINK = re.compile(r"oeffentlichevergabe\.de/ui/de/search/details\?noticeId=([0-9a-f-]{36})")


def filter_(vergeben: bool = False) -> list[dict]:
    """Filter wie das Suchformular der Seite (``grid.addFilters``), ohne Einschränkung."""
    werte = [("MapLevel", "0"), ("Latitude", "48.1373932"), ("Longitude", "11.5732545"), ("SearchExecutedByUser", "true"), ("ShowMap", True),
             ("Initiator", "FORM"), ("IsAwarded", "1" if vergeben else "0"), ("SearchKey", ""), ("CpvCode", None), ("Location", ""), ("Title", ""),
             ("Kurztext", ""), ("Auftraggeber", ""), ("SelectedTender", ""), ("BidEnd", ""), ("PeriodStart", ""), ("PeriodEnd", ""), ("Trade", "")]
    return [{"Code": c, "Value": v} for c, v in werte]


def listen_anfrage(seite: int, vergeben: bool = False, zeilen: int = ZEILEN) -> str:
    return json.dumps({"Id": 0, "GId": "", "Sort": "", "SortDir": "asc", "Page": seite, "Rows": zeilen, "Filters": filter_(vergeben)})


def detail_url(guid: str, basis: str = BASIS_URL) -> str:
    return f"{basis}/Publication/TenderPreview?id={guid}"


def oeffentliche_url(av: str, basis: str = BASIS_URL) -> str:
    return f"{basis}/Veroeffentlichung/{av.lower()}"


def liste(rohdaten: bytes) -> tuple[list[h.Eintrag], int | None]:
    """Einträge einer Listenseite und Gesamtzahl (``totalRecordsValue``)."""
    doc = h.dokument(rohdaten)
    eintraege = []
    for kopf in doc.xpath("//tr[contains(@class,'publication-header')][@data-aumassid]"):
        av = kopf.get("data-aumassid")
        guid = h.erstes(kopf, "./td[@data-href]/@data-href")
        details = h.erstes(doc, f"//tr[contains(@class,'ondemand-row')][@id='odr-{av}'] | //tr[contains(@class,'ondemand-row')][contains(@id,'{av}')]")
        text = h.text(details) or ""
        datum = re.search(r"Veröffentlichungsdatum\s*(\d{1,2}\.\d{1,2}\.\d{4})", text)
        eintraege.append(h.Eintrag(schluessel=av, quell_id=av, veroeffentlicht_am=h.zeitpunkt_de(datum.group(1)) if datum else None,
                                   daten={"guid": guid, "titel": h.text(h.erstes(kopf, "./td[contains(@class,'showDetailsButton')]"))}))
    gesamt = h.erstes(doc, "//*[@id='totalRecordsValue']/text()")
    return eintraege, int(gesamt) if gesamt and gesamt.strip().isdigit() else None


class PlattformAumassAdapter(h.ListenAdapter):
    """Auch Grundlage der Regionalportale (Welle 5, 12.11.2026: mp, pnp, sk, vergabe-nord.aumass.de zeigen
    dieselbe Datenbank mit denselben AV-Nummern und GUIDs, nur im eigenen Layout): Basisadresse und Kennung
    als Klassenattribute, siehe ``instanzen.AUMASS``."""

    kennung = KENNUNG
    basis = BASIS_URL
    liste_sortiert = False  # nach Angebotsfrist sortiert, nicht nach Veröffentlichung
    # Befund 15.12.2026: Sperre nach rund 25 Abrufen je Tag (sperren.TAGESBUDGET); die Validierung prüft das Golden-Set aus den
    # Rohdateien und ruft nichts ab – auch für die Regionalportale (gleiches Backend)
    validierung_ohne_abruf = True

    def __init__(self, konfiguration, abrufer) -> None:
        super().__init__(konfiguration, abrufer)
        self._sitzung = False
        self.gesamt: dict[bool, int | None] = {}

    def _seite(self, seite: int, vergeben: bool) -> bytes:
        suche = f"{self.basis}/Tender/Search"
        if not self._sitzung:
            h.antwort_pruefen(self.abrufer.get(suche), "Suchseite")
            self._sitzung = True
        antwort = self.abrufer.post(f"{self.basis}/Home/TenderSearch", content=listen_anfrage(seite, vergeben),
                                    headers={"Content-Type": "application/json; charset=utf-8", "X-Requested-With": "XMLHttpRequest", "Referer": suche})
        h.antwort_pruefen(antwort, f"Liste Seite {seite}")
        return antwort.content

    def seiten(self, abschnitt: str | None, modus: Modus, seit: date | None) -> Iterator[list[h.Eintrag]]:
        # Eine Liste: der Filter IsAwarded=1 lieferte am 11.11.2026 byte-gleich dieselbe Antwort
        for seite in range(1, MAX_SEITEN + 1):
            eintraege, gesamt = liste(self._seite(seite, False))
            self.gesamt.setdefault(False, gesamt)
            yield eintraege
            if len(eintraege) < ZEILEN or (gesamt is not None and seite * ZEILEN >= gesamt):
                return

    def detail(self, eintrag: h.Eintrag) -> tuple[bytes, str, str]:
        guid = eintrag.daten.get("guid")
        if not guid:
            raise RuntimeError(f"{eintrag.quell_id}: keine GUID in der Liste")
        antwort = self.abrufer.get(detail_url(guid, self.basis))
        h.antwort_pruefen(antwort, f"Detail {eintrag.quell_id}")
        if b"tblform" not in antwort.content:
            raise RuntimeError(f"{eintrag.quell_id}: keine Detailtabelle (Antwort von {antwort.url})")
        return antwort.content, oeffentliche_url(eintrag.quell_id, self.basis), eintrag.quell_id

    def einzel_url(self, quell_id: str, version: int | None = None) -> str:
        return oeffentliche_url(quell_id, self.basis)

    def gesamtzahl(self) -> tuple[int, str, int]:
        _, gesamt = liste(self._seite(1, False))
        if gesamt is None:
            raise RuntimeError("Gesamtzahl nicht gefunden")
        return gesamt, "laufende Ausschreibungen laut Trefferliste (totalRecordsValue)", 0

    @classmethod
    def parse(cls, rohdaten: bytes, abgerufen_am: datetime, quell_url: str, **kwargs) -> Bekanntmachung:
        return bekanntmachung_aus_html(rohdaten, abgerufen_am, kwargs.get("veroeffentlicht_am"), kennung=cls.kennung, basis=cls.basis)


def _tabelle(doc) -> dict[str, tuple[str | None, object]]:
    ergebnis = {}
    for tr in doc.xpath("//table[contains(@class,'tblform')]//tr[count(td)>=2]"):
        zellen = tr.xpath("./td")
        name = h.text(zellen[0])
        if name:
            ergebnis.setdefault(name, (h.text(zellen[1]), zellen[1]))
    return ergebnis


def _leer(wert: str | None) -> str | None:
    return None if wert is None or wert.strip() in ("", "-", "–", "Siehe Veröffentlichungstext") else wert


def bekanntmachung_aus_html(rohdaten: bytes, abgerufen_am: datetime, veroeffentlicht_am: datetime | None = None,
                            kennung: str = KENNUNG, basis: str = BASIS_URL) -> Bekanntmachung:
    doc = h.dokument(rohdaten)
    t = _tabelle(doc)
    wert = lambda name: _leer(t.get(name, (None,))[0])  # noqa: E731
    av = wert("AV-Nummer")
    if not av or not AV.match(av):
        raise ValueError(f"aumass: keine AV-Nummer ({av!r})")
    titel = wert("Titel")  # wie auf der Seite, auch mit Anhang „, (DE600)“ bzw. „, 30173 Hannover“
    # „Name, (DE600), 00000 (DE600)“ oder „Name, 30173 Hannover, 30173 Hannover“
    auftraggeber_voll = wert("Auftraggeber") or ""
    # Ex-ante-/Ex-post-Seiten (Websuche, Befund 21.11.2026): „Name, Straße Nr, PLZ Ort Telefon: …, Fax: … E-Mail: …“
    auftraggeber_roh = re.split(r"\s+(?:Telefon|Tel\.|Fax|E-Mail)\s*:", auftraggeber_voll)[0]
    vor_plz = re.split(r",\s*(?:\(DE[0-9A-Z]{0,3}\)|\d{5}\b)", auftraggeber_roh)[0].strip()
    mit_strasse = re.match(r"^(.+?),\s*([^,]*?\D\s?\d+\s?[a-zA-Z]?(?:\s?-\s?\d+)?)$", vor_plz)
    auftraggeber = (mit_strasse.group(1).strip() if mit_strasse else vor_plz) or None
    strasse = mit_strasse.group(2).strip() if mit_strasse else None
    ort = re.search(r"\b(\d{5})\s+([^,(]+?)\s*(?:,|\(|$)", auftraggeber_roh)
    plz = re.search(r"\b(\d{5})\b", auftraggeber_roh)
    telefon = re.search(r"Telefon\s*:\s*([^,]*?\d[^,]*?)\s*(?:,|Fax|E-Mail|$)", auftraggeber_voll)
    email = re.search(r"E-Mail\s*:\s*(\S+@\S+)", auftraggeber_voll)
    typ = wert("Ausschreibungstyp") or ""
    eu = True if "(EU)" in typ else False if re.search(r"\(N[ÖB]?\)|\(NÖ\)|national", typ, re.I) else None
    if wert("Vergaberegime") is None and typ == "Öffentliche Ausschreibung (NÖ)":
        # Vorbelegung bei Ausschreibungen fremder Plattformen: 1.240 von 2.989 sind anderswo EU-weit (29.11.2026)
        eu = None
    cpv = h.cpv_codes(wert("CPV Codes"))
    frist = h.zeitpunkt_de(wert("Ende der Angebotsfrist"))
    if frist is not None and frist.year >= 2040:  # Platzhalter 31.12.2040 / 31.12.2099 (Qualifizierungssystem, Dauerverfahren)
        frist = None
    ueberschrift = h.text(h.erstes(doc, "//h1")) or ""
    art_text = (ueberschrift + " " + typ).lower()
    if "vorinformation" in art_text or "ex ante" in art_text or "ex-ante" in art_text:  # Ex-ante: beabsichtigte Vergabe
        art = "vorinformation"
    elif any(w in art_text for w in ("vergebene", "vergabebekanntmachung", "zuschlag", "ex-post", "ex post")):
        art = "vergabebekanntmachung"
    else:
        art = "auftragsbekanntmachung"
    nuts_feld = re.findall(r"\bDE[0-9A-Z]{1,3}\b", wert("NUTS-Code") or "")
    nuts = list(dict.fromkeys(nuts_feld + NUTS.findall(f"{wert('Titel') or ''} {auftraggeber_roh} {wert('Kurztext') or ''}")))
    # Ex-ante-/Ex-post-Seiten: „Avisierter Ausführungszeitraum: 01.02.2027 - 01.12.2027“
    zeitraum = re.findall(r"\d{1,2}\.\d{1,2}\.\d{4}", wert("Avisierter Ausführungszeitraum") or "")
    beginn = h.datum_de(zeitraum[0]) if zeitraum else None
    ende = h.datum_de(zeitraum[1]) if len(zeitraum) > 1 else None
    if beginn and ende and ende < beginn:
        beginn = ende = None
    ordnung = h.vergabeordnung(wert("Vergaberegime"), typ)
    if ordnung == "VOB/A" and eu:
        ordnung = "VOB/A-EU"
    return h.bekanntmachung(
        rohdaten,
        quelle=kennung,
        quell_id=av,
        quell_url=oeffentliche_url(av, basis),
        abgerufen_am=abgerufen_am,
        bekanntmachungsart=art,
        titel=titel,
        auftraggeber_name=auftraggeber,
        auftraggeber=h.Adresse(strasse=strasse, plz=ort.group(1), ort=ort.group(2).strip(), land="DE") if ort and ort.group(1) != "00000"
        else h.Adresse(strasse=strasse, plz=plz.group(1), land="DE") if plz and plz.group(1) != "00000" else None,
        kontakt=h.kontakt(telefon=telefon.group(1).strip() if telefon else None, email=email.group(1).rstrip(",;") if email else None)
        if telefon or email else None,
        eu=eu,
        referenznummer=wert("Vergabenummer"),
        verfahrensart=re.sub(r"\s*\([^)]*\)\s*$", "", typ).strip() or None,
        verfahrensart_eforms=h.verfahrensart_eforms(typ),
        vergabeordnung=ordnung,
        kurzbeschreibung=wert("Kurztext"),
        ausfuehrungsorte=[wert("Ausführungsort")] if wert("Ausführungsort") else [],
        nuts_codes=nuts,
        cpv_codes=cpv,
        angebotsfrist=frist,
        ausfuehrungsbeginn=beginn,
        ausfuehrungsende=ende,
        veroeffentlicht_am=h.zeitpunkt_de(wert("Veröffentlichungsdatum")) or veroeffentlicht_am,
        auftragsart=h.auftragsart(wert("Art des Vertrages"), cpv),
    )


def doe_notice_id(rohdaten: bytes) -> str | None:
    """Notice-ID derselben Bekanntmachung beim Datenservice, falls die Detailseite sie verlinkt."""
    m = DOE_LINK.search(rohdaten.decode("utf-8", "replace"))
    return m.group(1) if m else None


def bekanntmachung_aus_datei(rohdaten: bytes, abgerufen_am: datetime, veroeffentlicht_am: datetime | None = None,
                             kennung: str = KENNUNG, basis: str = BASIS_URL, **_) -> Bekanntmachung:
    return bekanntmachung_aus_html(rohdaten, abgerufen_am, veroeffentlicht_am, kennung=kennung, basis=basis)
