"""Adapter RIB meinauftrag (meinauftrag.rib.de, Kennung ``meinauftrag-rib``), RIB-Familie, Phase 8.
Freigabe ``testphase`` (Nutzungsbedingungen 05/2026 verbieten Crawler mit massenhaftem Abruf;
Daten bleiben im Heimnetz, Mindestabstand 5 s).

Zugang (Befund 9.11.2026, ohne Browser): Entgegen dem Inventar (7.11.2026: Angular) rendert
``/public/publications`` serverseitig (Yii/PHP, Sitzungscookie ``PHPSESSID``): „Treffer: 1.107“,
die ersten 20 Bekanntmachungen als ``<li id="tender-<n>">`` nach Publikationsdatum absteigend
(``orderBy created desc``). Weitere Einträge lädt die Seite beim Scrollen per
``POST /public/nextPublications`` (``offset`` = Zahl der geladenen Einträge, ``filter=0``,
``YII_CSRF_TOKEN`` aus der Seite); Antwort JSON ``{"success": true, "items": "<li …>"}``.
Detailseite ``/public/publications/<n>`` (rund 410 KB, davon der Großteil das Suchformular mit
allen Vergabestellen) mit Titel, Maßnahme, Kurzbeschreibung, Terminen, Vergabestelle,
Ausführungsort, Vergabeordnung, Verfahren, Losen, Nebenangeboten, Abgabeform und CPV-Codes.
Vergabenummer und Bezeichnung stehen getrennt im „Empfehlen“-Link (``mailto:``), im Titel nur
zusammengesetzt. Das Publikationsdatum zeigt nur die Liste.

Volltext (Schritt 2, 10.11.2026): Die Detailseite trägt oft nur Eckdaten; der Bekanntmachungstext
steht im PDF unter ``documentsNotices`` (Download über ``my.vergabe.rib.de/remote/download.php?k=…``,
ohne robots.txt). Die Links sind befristet; der Adapter lädt das PDF beim Abruf der Detailseite,
das Nachladen für den Bestand liest die Detailseite dafür neu.
"""

from __future__ import annotations

import json
import re
from collections.abc import Iterator
from datetime import date, datetime
from urllib.parse import unquote

from ausschreibungen.crawler import begleit
from ausschreibungen.crawler import html_hilfen as h
from ausschreibungen.crawler.basis import Modus
from ausschreibungen.model.eu_status import aus_verfahrensart
from ausschreibungen.model.schema import Bekanntmachung

KENNUNG = "meinauftrag-rib"
BASIS_URL = "https://meinauftrag.rib.de"
LISTE = f"{BASIS_URL}/public/publications"
NACHLADEN = f"{BASIS_URL}/public/nextPublications"
ID_MUSTER = re.compile(r"/(?:tender/details|public/RegisterCompany/item)/(\d+)")
CSRF = re.compile(r"YII_CSRF_TOKEN:\s*'([0-9a-f]+)'")
GESAMT = re.compile(r"var totalEntries\s*=\s*(\d+)")
MONATE = {m: i for i, m in enumerate(("januar", "februar", "märz", "april", "mai", "juni", "juli", "august", "september", "oktober", "november", "dezember"), start=1)}
MAX_SEITEN = 200


def detail_url(quell_id: str) -> str:
    return f"{LISTE}/{quell_id}"


def eintraege_aus_html(text: str) -> list[h.Eintrag]:
    doc = h.dokument(f"<ul>{text}</ul>".encode("utf-8")) if not text.lstrip().startswith("<!") else h.dokument(text.encode("utf-8"))
    eintraege = []
    for li in doc.xpath("//li[starts-with(@id,'tender-')]"):
        quell_id = li.get("id").removeprefix("tender-")
        tag = h.text(h.erstes(li, ".//div[contains(@class,'meta')]/div[@class='date']"))
        monat = (h.text(h.erstes(li, ".//div[contains(@class,'meta')]/div[@class='month']")) or "").split()
        veroeffentlicht = None
        if tag and tag.isdigit() and len(monat) == 2 and monat[0].lower() in MONATE and monat[1].isdigit():
            veroeffentlicht = datetime(int(monat[1]), MONATE[monat[0].lower()], int(tag), tzinfo=h.BERLIN)
        eintraege.append(h.Eintrag(schluessel=quell_id, veroeffentlicht_am=veroeffentlicht))
    return eintraege


DOKUMENTE_BEKANNTMACHUNG = re.compile(r"var documentsNotices\s*=\s*(\[.*?\]);")
DOWNLOAD = re.compile(r'<!--([^>]*?)-->\s*<a[^>]*href="(https://my\.vergabe\.rib\.de/remote/download\.php\?k=[0-9a-f]+)"')


def bekanntmachungs_links(rohdaten: bytes) -> list[str]:
    """Download-Links der Bekanntmachungsdokumente (``documentsNotices``, getrennt von den
    Vergabeunterlagen ``documents``), nur PDF, ohne Doppelte, in der Reihenfolge der Seite."""
    m = DOKUMENTE_BEKANNTMACHUNG.search(rohdaten.decode("utf-8", "replace"))
    if not m:
        return []
    try:
        eintraege = json.loads(m.group(1))
    except json.JSONDecodeError:
        return []
    links: list[str] = []
    for eintrag in eintraege:
        for teil in eintrag.get("data", []) if isinstance(eintrag, dict) else []:
            wert = teil.get("value", "") if isinstance(teil, dict) else ""
            for name, url in DOWNLOAD.findall(wert):
                if name.lower().endswith(".pdf") and url not in links:
                    links.append(url)
    return links


def nachladen_items(text: str, offset: int, status: int = 200, typ: str = "") -> str:
    """HTML-Fragment aus der Nachlade-Antwort; keine JSON-Antwort → verständlicher Abbruch mit
    Status, Inhaltstyp und Anfang der Antwort (Befund 9.11.2026: Abbruch ab Offset 660)."""
    try:
        daten = json.loads(text)
    except json.JSONDecodeError:
        anfang = " ".join(text[:200].split()) or "(leer)"
        raise RuntimeError(f"Nachladen ab {offset}: keine JSON-Antwort (HTTP {status}, {typ or 'ohne Inhaltstyp'}): {anfang}") from None
    if not isinstance(daten, dict) or daten.get("success") is False:
        raise RuntimeError(f"Nachladen ab {offset}: Antwort ohne Erfolg: {str(daten)[:200]}")
    return daten.get("items") or ""


class MeinauftragRibAdapter(h.ListenAdapter):
    kennung = KENNUNG

    # --- list ---

    def _trefferliste(self):
        antwort = self.abrufer.get(LISTE)
        h.antwort_pruefen(antwort, "Trefferliste")
        return antwort, CSRF.search(antwort.text)

    def _nachladen(self, offset: int, token: str) -> str:
        # Über den Abrufer (Mindestabstand, Wiederholung): der Server schließt Keep-alive-Verbindungen
        # nach Leerlauf, ein direkter POST brach den Vollimport am 9.11.2026 nach 337 Einträgen ab.
        antwort = self.abrufer.post(
            NACHLADEN,
            data={"offset": str(offset), "filter": "0", "search": "", "collapse": "false", "detailsRoute": "public/publications", "YII_CSRF_TOKEN": token, "publisher": ""},
            headers={"Referer": LISTE, "X-Requested-With": "XMLHttpRequest"},
        )
        h.antwort_pruefen(antwort, f"Nachladen ab {offset}")
        return nachladen_items(antwort.text, offset, antwort.status_code, antwort.headers.get("content-type", ""))

    def seiten(self, abschnitt: str | None, modus: Modus, seit: date | None) -> Iterator[list[h.Eintrag]]:
        antwort, token = self._trefferliste()
        gesamt = int(GESAMT.search(antwort.text).group(1)) if GESAMT.search(antwort.text) else None
        eintraege = eintraege_aus_html(antwort.text)
        geladen = len(eintraege)
        yield eintraege
        for _ in range(MAX_SEITEN):
            if not token or not eintraege or (gesamt is not None and geladen >= gesamt):
                return
            try:
                items = self._nachladen(geladen, token.group(1))
            except RuntimeError:
                # Nach rund 30 min antwortet das Nachladen mit einer ganzen HTML-Seite statt JSON
                # (Sitzung/CSRF-Token abgelaufen, Befund 9.11.2026 bei Offset 337, 660 und 960, HTTP 200,
                # keine Sperre). Wie ein Browser die öffentliche Liste einmal neu laden und denselben
                # Offset wiederholen; scheitert auch das, bricht der Lauf mit der Meldung ab.
                _, token = self._trefferliste()
                if not token:
                    raise
                items = self._nachladen(geladen, token.group(1))
            eintraege = eintraege_aus_html(items)
            geladen += len(eintraege)
            yield eintraege

    # --- fetch ---

    def detail(self, eintrag: h.Eintrag) -> tuple[bytes, str, str]:
        antwort = self.abrufer.get(detail_url(eintrag.quell_id))
        h.antwort_pruefen(antwort, f"Detail {eintrag.quell_id}")
        if b"tender-details" not in antwort.content:
            # Zurückgezogene Bekanntmachungen leiten auf die Trefferliste um (Befund 9.11.2026, 615513);
            # die Liste ist keine Rohdatei der Bekanntmachung und wird nicht gespeichert.
            raise RuntimeError(f"Detail {eintrag.quell_id}: keine Detailansicht (Antwort von {antwort.url}), Bekanntmachung nicht mehr abrufbar")
        return antwort.content, detail_url(eintrag.quell_id), eintrag.quell_id

    def einzel_url(self, quell_id: str, version: int | None = None) -> str:
        return detail_url(quell_id)

    # --- Bekanntmachungs-PDF (Volltext, Schritt 2) ---

    def begleitdateien(self, inhalt: bytes, quell_id: str) -> list[bytes]:
        pdfs = []
        for url in bekanntmachungs_links(inhalt):
            antwort = self.abrufer.get(url)
            h.antwort_pruefen(antwort, f"Bekanntmachungs-PDF {quell_id}")
            if not begleit.ist_pdf(antwort.content):
                # Befund 10.11.2026: abgelaufene Links antworten mit HTTP 200 und einem kurzen Text
                raise RuntimeError(f"Bekanntmachungs-PDF {quell_id}: kein PDF ({antwort.headers.get('content-type')}): {antwort.text[:120]}")
            pdfs.append(antwort.content)
        return pdfs

    def begleitdateien_nachladen(self, rohdatei: bytes, quell_id: str) -> list[bytes]:
        """Die Download-Links der gespeicherten Seite sind befristet (Befund 10.11.2026: ein Link vom
        Vortag liefert „Der von …“-Text statt PDF); die Detailseite wird nur gelesen, nicht gespeichert."""
        antwort = self.abrufer.get(detail_url(quell_id))
        h.antwort_pruefen(antwort, f"Detail {quell_id}")
        if b"tender-details" not in antwort.content:
            raise begleit.NichtMehrVorhanden(f"Detail {quell_id}: keine Detailansicht mehr (Antwort von {antwort.url})")
        return self.begleitdateien(antwort.content, quell_id)

    def gesamtzahl(self) -> tuple[int, str, int]:
        antwort = self.abrufer.get(LISTE)
        h.antwort_pruefen(antwort, "Trefferliste")
        m = GESAMT.search(antwort.text)
        if not m:
            raise RuntimeError("Trefferzahl nicht gefunden")
        return int(m.group(1)), "veröffentlichte Bekanntmachungen laut Trefferliste (totalEntries)", 0

    # --- parse ---

    @staticmethod
    def parse(rohdaten: bytes, abgerufen_am: datetime, quell_url: str, **kwargs) -> Bekanntmachung:
        return bekanntmachung_aus_html(rohdaten, abgerufen_am, quell_url, kwargs.get("veroeffentlicht_am"))


def _liste_werte(abschnitt) -> dict[str, str | None]:
    """``list-group-item``: Beschriftung (uppercase-div) → Wert (folgendes div ohne ``small``)."""
    ergebnis = {}
    if abschnitt is None:
        return ergebnis
    for punkt in abschnitt.xpath(".//li[contains(@class,'list-group-item')]"):
        divs = punkt.xpath("./div")
        if len(divs) < 2:
            continue
        name = h.text(divs[0])
        wert = h.norm("".join(divs[1].xpath("./text()")))
        if name:
            ergebnis.setdefault(name, wert)
    return ergebnis


def _abschnitt(doc, ueberschrift: str, praefix: bool = False):
    bedingung = f"starts-with(normalize-space(),'{ueberschrift}')" if praefix else f"normalize-space()='{ueberschrift}'"
    return h.erstes(doc, f"//div[contains(@class,'tender-details')]//h6[strong[{bedingung}]]/..")


def bekanntmachung_aus_html(rohdaten: bytes, abgerufen_am: datetime, quell_url: str | None = None, veroeffentlicht_am: datetime | None = None,
                            kennung: str = KENNUNG) -> Bekanntmachung:
    """``kennung``: Plattform, unter der die Seite geladen wurde (RIB-Ansichten der Landesportale, ``rib_ansicht``)."""
    doc = h.dokument(rohdaten)
    details = h.erstes(doc, "//div[contains(@class,'tender-details')]")
    if details is None:
        raise ValueError("meinauftrag-rib: keine Detailansicht (tender-details)")
    mail = unquote(h.erstes(details, ".//a[starts-with(@href,'mailto:')]/@href") or "")
    # Laufende Verfahren verlinken Teilnahme bzw. Registrierung mit der ID; abgelaufene ältere Seiten
    # (z. B. 160341 von 2018) nicht, dort steht die ID nur im Link des „Empfehlen“-Mailtos.
    m = ID_MUSTER.search(rohdaten.decode("utf-8", "replace")) or re.search(r"Link:\s*\S*/public/publications/(\d+)", mail)
    if not m:
        raise ValueError("meinauftrag-rib: keine Bekanntmachungs-ID")
    quell_id = m.group(1)
    kopf_titel = h.norm(h.erstes(details, ".//h4[@title]/@title"))
    nummer = re.search(r"Vergabenummer:\s*(.*?)\s*(?:\n|$)", mail)
    bezeichnung = re.search(r"Vergabebezeichnung:\s*(.*?)\s*(?:\n|$)", mail)
    referenz = h.norm(nummer.group(1)) if nummer else None
    titel = h.norm(bezeichnung.group(1)) if bezeichnung else None
    if not titel and kopf_titel:
        titel = kopf_titel.removeprefix(referenz or "").strip() or kopf_titel
    termine = {}
    for name in ("Termine und Fristen", "Vergabe"):
        termine.update(_liste_werte(_abschnitt(doc, name)))
    stelle = _abschnitt(doc, "Vergabestelle")
    stelle_zeilen = [z for z in h.zeilen(stelle) if z != "Vergabestelle"]
    email = h.erstes(stelle, ".//a[starts-with(@href,'mailto:')]/@href") if stelle is not None else None
    ort_m = re.search(r'const address = "([^"]*)"', rohdaten.decode("utf-8", "replace"))
    kurz = _abschnitt(doc, "Kurzbeschreibung", praefix=True)
    kurztext = h.norm(" ".join(t for t in (h.zeilen(kurz) if kurz is not None else []) if not t.startswith("Kurzbeschreibung")))
    cpv = h.cpv_codes(*details.xpath(".//h6[strong[normalize-space()='CPV Codes']]/../span/text()"))
    abgabe = " ".join(details.xpath(".//h6[strong[normalize-space()='Abgabeform']]/../span/text()")).lower()
    ordnung_text = termine.get("Vergabeordnung")
    ordnung = h.vergabeordnung(ordnung_text)
    eu = True if ordnung in ("VgV", "SektVO", "KonzVgV", "VSVgV", "VOB/A-EU") or "EU" in (ordnung_text or "") else False if ordnung in ("UVgO", "VOB/A", "VOL/A") else None
    verfahren = termine.get("Vergabeverfahren")
    if eu is False and ordnung != "UVgO" and aus_verfahrensart(verfahren):
        eu = True  # „VOB/A“ bzw. „VOL/A“ ohne Zusatz, Verfahren aber EU-weit („Offenes Verfahren“; 29.11.2026)
    elif ordnung == "VOB/A-EU" and aus_verfahrensart(verfahren) is False:
        eu = False  # „VOB-EU“ mit „Öffentliche Ausschreibung“: RIB meldet sie an bayvebe, Datenservice und service.bund.de als national
    ausfuehrung = termine.get("Ausführungszeitraum") or ""
    daten = [h.datum_de(t) for t in ausfuehrung.split(" bis ")] if " bis " in ausfuehrung else [h.datum_de(ausfuehrung), None]
    teilnahme = next((v for k, v in termine.items() if "Teilnahme" in k or "Bewerbungsfrist" in k), None)
    art = "vorinformation" if any("Vorinformation" in k for k in termine) else "auftragsbekanntmachung"
    return h.bekanntmachung(
        rohdaten,
        quelle=kennung,
        quell_id=quell_id,
        quell_url=quell_url or detail_url(quell_id),
        abgerufen_am=abgerufen_am,
        bekanntmachungsart=art,
        titel=titel,
        auftraggeber_name=stelle_zeilen[0] if stelle_zeilen else None,
        eu=eu,
        referenznummer=referenz,
        auftraggeber=h.adresse_aus_zeilen(stelle_zeilen[1:]),
        kontakt=h.kontakt(email=email),
        verfahrensart=verfahren,
        verfahrensart_eforms=h.verfahrensart_eforms(verfahren),
        vergabeordnung=ordnung,
        angebot_elektronisch=("elektronisch" in abgabe) if abgabe else None,
        signatur_fortgeschritten=("fortgeschritten" in abgabe) if abgabe else None,
        signatur_qualifiziert=("qualifiziert" in abgabe) if abgabe else None,
        angebot_schriftlich=any(w in abgabe for w in ("schriftlich", "papier", "postalisch")) if abgabe else None,
        ausfuehrungsorte=[ort_m.group(1)] if ort_m and ort_m.group(1).strip() else [],
        kurzbeschreibung=kurztext,
        cpv_codes=cpv,
        aufteilung_in_lose=h.ja_nein(termine.get("Unterteilung in Lose")),
        nebenangebote=h.ja_nein(termine.get("Nebenangebote zulässig")),
        ausfuehrungsbeginn=daten[0],
        ausfuehrungsende=daten[1] if len(daten) > 1 else None,
        angebotsfrist=h.zeitpunkt_de(termine.get("Ablauf Angebotsfrist")),
        teilnahmefrist=h.zeitpunkt_de(teilnahme),
        eroeffnungstermin=h.zeitpunkt_de(termine.get("Eröffnungstermin")),
        bindefrist=h.datum_de(termine.get("Bindefrist")),
        veroeffentlicht_am=veroeffentlicht_am,
        auftragsart=h.auftragsart(ordnung_text if "VOB" in (ordnung_text or "") else None, cpv),
        volltext=(voll := h.volltext(details, entfernen=VOLLTEXT_OHNE)),
        volltext_quelle="seite" if voll else None,
    )


# Bedienelemente in der Detailansicht (Volltext): „Bewerben“/„Empfehlen“, Countdown „noch N Tage“
# unter den Fristen, Anmelde-Hinweis, Dokumentenliste (wird per Skript gefüllt, im HTML nur die Überschrift)
VOLLTEXT_OHNE = (
    ".//a[contains(@class,'text-nowrap')]",
    ".//li[contains(@class,'list-group-item')]//small",
    ".//div[contains(@class,'alert')]",
    ".//h6[strong[normalize-space()='Dokumente']]",
)


def bekanntmachung_aus_datei(rohdaten: bytes, abgerufen_am: datetime, veroeffentlicht_am: datetime | None = None, kennung: str = KENNUNG, **_) -> Bekanntmachung:
    return bekanntmachung_aus_html(rohdaten, abgerufen_am, None, veroeffentlicht_am, kennung=kennung)
