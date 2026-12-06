"""Adapter Deutsche eVergabe (portal.deutsche-evergabe.de, Kennung ``deutsche-evergabe``),
Healy-Hudson-Familie, Phase 8. Freigabe ``testphase`` (Nutzungsbedingungen verbieten
Informationsverzeichnisse; Daten bleiben im Heimnetz, Mindestabstand 5 s).

Zugang (Befund 9.11.2026, ohne Browser): Die Trefferliste ``/Dashboards/Dashboard_Off`` lädt ihre
Daten als JSON von ``/dashboards/GetPresentationTenderList?id=<Art>&BL=&CPV=&startid=&UID=``,
je Art die vollständige Liste der angezeigten Bekanntmachungen in einer Antwort:

* ``V`` Ausschreibungen (974 am 9.11.2026), ``Z`` Zuschlagsbekanntmachungen (3.135),
  ``I`` Vorinformationen (229).
* Felder je Eintrag: ``T_ID``, ``TIDGUID`` (stabile Kennung; dieselbe GUID ist die eForms-Notice-ID
  beim Datenservice), ``Titel`` (mit Verfahrensart in ``<small>``), ``VSTName``, ``Public_DateStr``,
  ``Bidding_DateStr``, ``TTLongName``, ``POVord`` (Vergabeordnung), ``VTYP_KEY`` (Bundesland als
  Länderteil des Gemeindeschlüssels, 01 bis 16), ``APLZ`` (PLZ des Ausführungsorts).

Detail: ``/verfahren/BekSummaryModal/<GUID>?isProd=true&FullSize=false&DashOff=true&UID=`` (HTML,
rund 25 KB) mit Titel, Nummer, Vergabestelle, Verfahrensart, Vergabeordnung, Publikationsdatum,
Fristen, CPV-Codes, Aktenzeichen und Angebotsform. Bei manchen Zuschlagsbekanntmachungen ist der
Titel im Modal leer, die Liste trägt ihn. Die Rohdatei ist deshalb ein ZIP mit beiden Teilen,
jeweils byte-genau wie geladen: ``liste_<Art>.json`` (der Listeneintrag, als Ausschnitt der
Listenantwort) und ``bekanntmachung.html`` (das Modal); feste Zeitstempel machen den Hash
reproduzierbar. Manche Modale antworten mit HTTP 500 (z. B. eaee69ce…, 9.11.2026); der Auftrag
bleibt dann offen und wird beim nächsten Lauf erneut versucht.
"""

from __future__ import annotations

import io
import json
import re
import zipfile
from collections.abc import Iterable, Iterator
from datetime import date, datetime

from ausschreibungen.crawler import begleit
from ausschreibungen.crawler import html_hilfen as h
from ausschreibungen.crawler.basis import Modus
from ausschreibungen.model.schema import Bekanntmachung

KENNUNG = "deutsche-evergabe"
BASIS_URL = "https://portal.deutsche-evergabe.de"
LISTE = f"{BASIS_URL}/dashboards/GetPresentationTenderList?id={{art}}&BL=&CPV=&startid=&UID="
MODAL = f"{BASIS_URL}/verfahren/BekSummaryModal/{{guid}}?isProd=true&FullSize=false&DashOff=true&UID="
# Bekanntmachungstext als PDF (Datenprüfung 28.11.2026, Schritt 5): jedes Modal verlinkt im Reiter „Bekanntmachung“
# den Dokumentbetrachter ``/Documentviewer/DocViewerIframe/<Dokument-GUID>`` (alle 5.700 Rohdateien, auch die 3.678
# Zuschläge, deren Volltext fehlte); der Download liefert das PDF wie bei bayvebe (Probe 28.11.2026: 200, application/pdf)
DOKUMENT = f"{BASIS_URL}/Documentviewer/docdownload?isProd=True&TempData=False&id={{dok}}"
DOKUMENT_GUID = re.compile(r"/Documentviewer/DocViewerIframe/([0-9a-fA-F-]{36})")
# Nachtlauf 05.12.2026: für ältere Bekanntmachungen (Nov. 2026) antwortet der Download nur noch mit HTTP 200 und
# „Error : Object reference not set to an instance of an object.“ (61 Byte text/html, auch der Betrachter: HTTP 500);
# seit 02.12. hielten zehn solche Einträge in Folge jedes Nachladen an. Das Dokument ist weg: übergehen, kein Fehler
# (nicht ``NichtMehrVorhanden``: das würde im Crawl die ganze, noch gelistete Bekanntmachung als ``entfallen`` merken).
DOKUMENT_WEG = re.compile(rb"\s*Error\s*:\s*Object reference not set to an instance of an object")


def dokument_ids(modal: bytes) -> list[str]:
    """Dokument-GUIDs des Reiters „Bekanntmachung“ (in der Reihenfolge der Seite, ohne Doppelte)."""
    return list(dict.fromkeys(DOKUMENT_GUID.findall(modal.decode("utf-8", "replace"))))
ARTEN = {"V": "auftragsbekanntmachung", "Z": "vergabebekanntmachung", "I": "vorinformation"}
EINTRAG = re.compile(rb"\{[^{}]*\}")
GUID = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")
ZIP_ZEIT = (2026, 1, 1, 0, 0, 0)


def detail_url(guid: str) -> str:
    return f"{BASIS_URL}/dashboards/dashboard_off/{guid}"


def eintraege_aus_liste(rohdaten: bytes) -> list[tuple[dict, bytes]]:
    """Listenantwort → (Eintrag, byte-genauer Ausschnitt) je Bekanntmachung."""
    ergebnis = []
    for m in EINTRAG.finditer(rohdaten):
        roh = m.group(0)
        daten = json.loads(roh)
        if isinstance(daten, dict) and daten.get("TIDGUID"):
            ergebnis.append((daten, roh))
    return ergebnis


def buendel(art: str, listeneintrag: bytes, modal: bytes) -> bytes:
    puffer = io.BytesIO()
    with zipfile.ZipFile(puffer, "w", zipfile.ZIP_DEFLATED) as archiv:
        for name, inhalt in ((f"liste_{art}.json", listeneintrag), ("bekanntmachung.html", modal)):
            info = zipfile.ZipInfo(name, date_time=ZIP_ZEIT)
            info.compress_type = zipfile.ZIP_DEFLATED
            archiv.writestr(info, inhalt)
    return puffer.getvalue()


def entbuendeln(rohdaten: bytes) -> tuple[str, dict, bytes]:
    with zipfile.ZipFile(io.BytesIO(rohdaten)) as archiv:
        namen = archiv.namelist()
        liste = next(n for n in namen if n.startswith("liste_"))
        art = liste.removeprefix("liste_").removesuffix(".json")
        return art, json.loads(archiv.read(liste)), archiv.read("bekanntmachung.html")


class DeutscheEvergabeAdapter(h.ListenAdapter):
    kennung = KENNUNG
    datei_endung = "zip"

    def __init__(self, konfiguration, abrufer) -> None:
        super().__init__(konfiguration, abrufer)
        self._listen: dict[str, list[tuple[dict, bytes]]] = {}

    def _liste(self, art: str) -> list[tuple[dict, bytes]]:
        if art not in self._listen:
            antwort = self.abrufer.get(LISTE.format(art=art))
            h.antwort_pruefen(antwort, f"Liste {art}")
            self._listen[art] = eintraege_aus_liste(antwort.content)
        return self._listen[art]

    # --- list ---

    def abschnitte(self) -> Iterable[str | None]:
        return list(ARTEN)

    def seiten(self, abschnitt: str | None, modus: Modus, seit: date | None) -> Iterator[list[h.Eintrag]]:
        eintraege = [
            h.Eintrag(
                schluessel=daten["TIDGUID"],
                veroeffentlicht_am=h.iso_zeitpunkt(daten.get("Public_DateStr")),
                daten={"art": abschnitt, "liste": roh.decode("utf-8")},
            )
            for daten, roh in self._liste(abschnitt)
        ]
        eintraege.sort(key=lambda e: e.veroeffentlicht_am or datetime.min.replace(tzinfo=h.BERLIN), reverse=True)
        yield eintraege

    # --- fetch ---

    def detail(self, eintrag: h.Eintrag) -> tuple[bytes, str, str]:
        guid = eintrag.quell_id
        antwort = self.abrufer.get(MODAL.format(guid=guid))
        h.antwort_pruefen(antwort, f"Modal {guid}")
        return buendel(eintrag.daten["art"], eintrag.daten["liste"].encode("utf-8"), antwort.content), detail_url(guid), guid

    def einzel_url(self, quell_id: str, version: int | None = None) -> str:
        return detail_url(quell_id)

    dokument_url = DOKUMENT  # bayvebe: eigener Host

    def begleitdateien(self, inhalt: bytes, quell_id: str) -> list[bytes]:
        """Bekanntmachungs-PDFs aus dem Reiter „Bekanntmachung“ des Modals (Rohdatei = ZIP aus Liste und Modal)."""
        _, _, modal = entbuendeln(inhalt)
        pdfs = []
        for dok in dokument_ids(modal):
            antwort = self.abrufer.get(self.dokument_url.format(dok=dok))
            h.antwort_pruefen(antwort, f"Bekanntmachungs-PDF {quell_id}")
            if DOKUMENT_WEG.match(antwort.content):
                continue  # Dokument nicht mehr auf der Plattform; die Bekanntmachung selbst bleibt (Nachladen: ``leer``)
            if not begleit.ist_pdf(antwort.content):
                raise RuntimeError(f"Bekanntmachungs-PDF {quell_id}: kein PDF ({antwort.headers.get('content-type')})")
            pdfs.append(antwort.content)
        return pdfs

    def einzel_laden(self, quell_id: str, version: int | None = None) -> tuple[bytes, str]:
        for art in ARTEN:
            for daten, roh in self._liste(art):
                if daten["TIDGUID"] == quell_id:
                    inhalt, url, _ = self.detail(h.Eintrag(schluessel=quell_id, daten={"art": art, "liste": roh.decode("utf-8")}))
                    return inhalt, url
        raise RuntimeError(f"{quell_id} steht in keiner der Listen V, Z, I (nicht mehr angezeigt)")

    def gesamtzahl(self) -> tuple[int, str, int]:
        return sum(len(self._liste(a)) for a in ARTEN), "angezeigte Bekanntmachungen der Listen V, Z und I", 0

    # --- parse ---

    @staticmethod
    def parse(rohdaten: bytes, abgerufen_am: datetime, quell_url: str, **kwargs) -> Bekanntmachung:
        return bekanntmachung_aus_buendel(rohdaten, abgerufen_am, quell_url, kwargs.get("veroeffentlicht_am"))


def _titel_aus_liste(titel: str | None) -> str | None:
    if not titel:
        return None
    return h.text(re.sub(r"<small>.*?</small>", "", titel, flags=re.S).replace("<br/>", " ").replace("<br>", " "))


def _tabelle(doc) -> dict[str, str]:
    ergebnis = {}
    for zeile in doc.xpath("//table[contains(@class,'bek-table')]//tr"):
        name = h.text(h.erstes(zeile, "./td[contains(@class,'bek-table-label')]"))
        if name:
            ergebnis.setdefault(name, h.text(h.erstes(zeile, "./td[contains(@class,'bek-table-value')]")))
    return ergebnis


def bekanntmachung_aus_buendel(rohdaten: bytes, abgerufen_am: datetime, quell_url: str | None = None, veroeffentlicht_am: datetime | None = None) -> Bekanntmachung:
    art, liste, modal = entbuendeln(rohdaten)
    doc = h.dokument(modal)
    guid = liste["TIDGUID"]
    if not GUID.match(guid):
        raise ValueError(f"deutsche-evergabe: ungültige GUID {guid!r}")
    titel_el = h.erstes(doc, "//h4[contains(@class,'bek-title')]")
    titel = h.norm("".join(titel_el.xpath("./text()"))) if titel_el is not None else None
    titel = titel or _titel_aus_liste(liste.get("Titel"))
    unter = h.erstes(doc, "//p[contains(@class,'bek-sub')]")
    unter_teile = [t for t in (h.norm(x) for x in (unter.xpath("./text()") if unter is not None else [])) if t]
    vergabestelle = h.text(h.erstes(doc, "//p[contains(@class,'bek-sub')]/strong")) or h.norm(liste.get("VSTName"))
    verfahren = (unter_teile[0] if unter_teile else None) or h.norm(liste.get("TTLongName"))
    tabelle = _tabelle(doc)
    angebot = next((v for k, v in tabelle.items() if k.startswith("Angebotsfrist")), None)
    teilnahme = next((v for k, v in tabelle.items() if "Teilnahme" in k or "Bewerbung" in k), None)
    cpv = h.cpv_codes(*doc.xpath("//span[contains(@class,'bek-cpv-code')]/text()"))
    vo_text = (unter_teile[1] if len(unter_teile) > 1 else None) or liste.get("POVord")
    eu_merkmale = ("offenes verfahren", "nichtoffen", "nicht offen", "verhandlungsverfahren", "(eu)", "wettbewerblicher dialog", "innovationspartnerschaft")
    national_merkmale = ("öffentliche ausschreibung", "beschränkte ausschreibung", "freihändig", "verhandlungsvergabe", "direktauftrag", "preisanfrage")
    v = (verfahren or "").lower()
    eu = True if any(m in v for m in eu_merkmale) else False if any(m in v for m in national_merkmale) else None
    ordnung = h.vergabeordnung(vo_text, liste.get("POVord"))
    if ordnung == "VOB/A" and eu:
        ordnung = "VOB/A-EU"
    elif ordnung in ("VgV", "SektVO", "KonzVgV", "VSVgV") and eu is None:
        eu = True
    elektronisch = h.ja_nein(tabelle.get("elektronische Angebote erlaubt"))
    return h.bekanntmachung(
        rohdaten,
        quelle=KENNUNG,
        quell_id=guid,
        quell_url=quell_url or detail_url(guid),
        abgerufen_am=abgerufen_am,
        bekanntmachungsart=ARTEN.get(art, "auftragsbekanntmachung"),
        titel=titel,
        auftraggeber_name=vergabestelle,
        eu=eu,
        referenznummer=tabelle.get("Aktenzeichen"),
        verfahrensart=verfahren,
        verfahrensart_eforms=h.verfahrensart_eforms(verfahren),
        vergabeordnung=ordnung,
        angebot_elektronisch=elektronisch,
        ausfuehrungsorte=[f"PLZ {liste['APLZ']}"] if liste.get("APLZ") else [],
        cpv_codes=cpv,
        angebotsfrist=h.zeitpunkt_de(angebot),
        teilnahmefrist=h.zeitpunkt_de(teilnahme),
        veroeffentlicht_am=h.zeitpunkt_de(tabelle.get("Datum der Publikation")) or h.iso_zeitpunkt(liste.get("Public_DateStr")) or veroeffentlicht_am,
        auftragsart=h.auftragsart(None, cpv),
        bundesland=h.AGS_LAND.get(str(liste.get("VTYP_KEY") or "")),
    )


def bekanntmachung_aus_datei(rohdaten: bytes, abgerufen_am: datetime, veroeffentlicht_am: datetime | None = None, **_) -> Bekanntmachung:
    return bekanntmachung_aus_buendel(rohdaten, abgerufen_am, None, veroeffentlicht_am)
