"""Adapter Bekanntmachungen der Stadtwerke München (Einkauf & Logistik SWM, Kennung ``swm-einkauf``), Welle 10 (16.11.2026).

Befund 16.11.2026: Eine Seite ``https://www.swm.de/unternehmen/einkauf/bekanntmachungen`` (``/einkauf/bekanntmachungen``
leitet dorthin) mit allen laufenden Vergaben der SWM-Gruppe, gegliedert nach ``h2``: Gruppe „Ausschreibungen“ (Rubriken
Bauaufträge, Dienstleistungsaufträge, Lieferaufträge, IT-Leistungen, Bewerbungsverfahren für Mobilitätsdienstleister,
Verkauf von Altmaterial) und Gruppe „Qualifizierungssysteme“ (Bau-, Dienstleistungs-, Lieferaufträge). Je Vergabe ein
Absatz ab ``<strong>Referenznummer: …</strong>`` mit den Zeilen Objekt, Leistung, Ausschreibungsart, Einreichungs- bzw.
Bewerbungsfrist und Links auf PDFs (Bekanntmachung, Einladung, Leistungsverzeichnis); manche Absätze enthalten mehrere
Vergaben. Detailseiten gibt es nicht, Teilnahme nur im Lieferantenportal (Anmeldung). Am 16.11.2026: 40 Vergaben.
Fundort: 54 Vergabeunterlagen-Links im Datenservice in 90 Tagen (SWM Services GmbH, Stadtwerke München GmbH).

Rohdatei = ZIP mit ``seite.url``, ``rubrik.txt`` (Gruppe / Rubrik, aus den ``h2`` vor dem Eintrag) und ``eintrag.html``
(byte-genauer Ausschnitt der Seite vom ``<strong>``/``<p>`` der Referenznummer bis zur nächsten Vergabe bzw. zum Absatzende).
Quell-ID ist die Referenznummer. Die Bekanntmachung als PDF ist Begleitdatei (Volltext Schritt 2).

Auftraggeber: Die Seite nennt keine Gesellschaft je Vergabe (erst das PDF: SWM Services GmbH, Stadtwerke München GmbH,
MVG …); Auftraggeber ist deshalb die Seiteninhaberin „Stadtwerke München“, wie bei den Kommunal-Adaptern die Kommune.
„Verkauf von Altmaterial“ ist keine Beschaffung und wird übergangen.
"""

from __future__ import annotations

import html
import io
import re
import zipfile
from collections.abc import Iterator
from datetime import date, datetime
from urllib.parse import urljoin

from ausschreibungen.crawler import begleit
from ausschreibungen.crawler import html_hilfen as h
from ausschreibungen.crawler.basis import Modus
from ausschreibungen.model.schema import Bekanntmachung

KENNUNG = "swm-einkauf"
SEITE = "https://www.swm.de/unternehmen/einkauf/bekanntmachungen"
AUFTRAGGEBER = "Stadtwerke München"
ZIP_ZEIT = (2026, 1, 1, 0, 0, 0)
GRUPPEN = ("Ausschreibungen", "Qualifizierungssysteme")
ENDE = ("Vertragsbedingungen", "Kontakt zum Einkauf")  # danach keine Vergaben mehr
UEBERGANGEN = ("Verkauf von Altmaterial",)
H2 = re.compile(rb"<h2[^>]*>(.*?)</h2>", re.S)
REFERENZ = re.compile(rb"Referenznummer:")
PDF_LINK = re.compile(rb'<a\s[^>]*href="([^"]+\.pdf)"[^>]*>(.*?)</a>', re.S)
FELDER = ("Referenznummer", "Objekt", "Leistung", "Ausschreibungsart", "Einreichungsfrist", "Bewerbungsfrist", "Teilnahmefrist", "Angebotsfrist")
RUBRIK_ART = {"bau": "bauleistung", "liefer": "lieferung", "dienst": "dienstleistung", "it-": "dienstleistung", "mobilität": "dienstleistung"}


def _klartext(roh: bytes) -> str:
    return h.norm(html.unescape(re.sub(rb"<[^>]+>", b" ", roh).decode("utf-8", "replace")).replace("\xa0", " ")) or ""


def eintraege_aus_seite(roh: bytes) -> list[tuple[str, str, bytes]]:
    """(Gruppe, Rubrik, byte-genauer Ausschnitt) je Vergabe in Seitenreihenfolge."""
    ueberschriften = [(m.start(), _klartext(m.group(1))) for m in H2.finditer(roh)]
    ende_seite = next((pos for pos, text in ueberschriften if text in ENDE), len(roh))
    anfaenge = []
    for m in REFERENZ.finditer(roh, 0, ende_seite):
        absatz = roh.rfind(b"<p", 0, m.start())
        fett = roh.rfind(b"<strong", 0, m.start())
        anfaenge.append(fett if fett > absatz else absatz)
    ergebnis = []
    for i, anfang in enumerate(anfaenge):
        schluss = roh.find(b"</p>", anfang)
        ende = schluss + 4 if 0 <= schluss < ende_seite else ende_seite
        if i + 1 < len(anfaenge) and anfaenge[i + 1] < ende:
            ende = anfaenge[i + 1]
        davor = [text for pos, text in ueberschriften if pos < anfang]
        gruppe = next((t for t in reversed(davor) if t in GRUPPEN), "")
        rubrik = davor[-1] if davor and davor[-1] not in GRUPPEN else ""
        if rubrik in UEBERGANGEN:
            continue
        ergebnis.append((gruppe, rubrik, roh[anfang:ende]))
    return ergebnis


def felder(eintrag: bytes) -> dict[str, str]:
    """Beschriftete Zeilen des Eintrags (``<br>`` trennt die Zeilen)."""
    zeilen = [_klartext(z) for z in re.split(rb"<br\s*/?>", eintrag)]
    werte: dict[str, str] = {}
    for zeile in zeilen:
        m = re.match(r"^(%s)\s*:\s*(.*)$" % "|".join(FELDER), zeile)
        if m and m.group(1) not in werte:
            werte[m.group(1)] = m.group(2).strip()
    return werte


def referenz(eintrag: bytes) -> str | None:
    wert = felder(eintrag).get("Referenznummer")
    m = re.match(r"([A-Z0-9ÄÖÜ][A-Z0-9ÄÖÜ./-]+)", wert or "")
    return m.group(1) if m else None


def bekanntmachungs_pdf(eintrag: bytes) -> str | None:
    """Link „Bekanntmachung (PDF, …)“ des Eintrags (absolut)."""
    for m in PDF_LINK.finditer(eintrag):
        if _klartext(m.group(2)).startswith("Bekanntmachung"):
            return urljoin(SEITE, html.unescape(m.group(1).decode("utf-8")))
    return None


def buendel(seiten_url: str, gruppe: str, rubrik: str, eintrag: bytes) -> bytes:
    puffer = io.BytesIO()
    with zipfile.ZipFile(puffer, "w", zipfile.ZIP_DEFLATED) as archiv:
        for name, inhalt in (("seite.url", seiten_url.encode("utf-8")), ("rubrik.txt", f"{gruppe} / {rubrik}".encode("utf-8")), ("eintrag.html", eintrag)):
            info = zipfile.ZipInfo(name, date_time=ZIP_ZEIT)
            info.compress_type = zipfile.ZIP_DEFLATED
            archiv.writestr(info, inhalt)
    return puffer.getvalue()


def entbuendeln(rohdaten: bytes) -> tuple[str, str, str, bytes]:
    try:
        with zipfile.ZipFile(io.BytesIO(rohdaten)) as archiv:
            if not {"seite.url", "rubrik.txt", "eintrag.html"} <= set(archiv.namelist()):
                raise ValueError(f"{KENNUNG}: ZIP ohne seite.url/rubrik.txt/eintrag.html")
            gruppe, _, rubrik = archiv.read("rubrik.txt").decode("utf-8").partition(" / ")
            return archiv.read("seite.url").decode("utf-8"), gruppe, rubrik, archiv.read("eintrag.html")
    except zipfile.BadZipFile as fehler:
        raise ValueError(f"{KENNUNG}: Rohdatei ist kein ZIP") from fehler


class SwmEinkaufAdapter(h.ListenAdapter):
    kennung = KENNUNG
    datei_endung = "zip"
    liste_sortiert = False  # nach Rubriken, ohne Veröffentlichungsdatum

    def _seite(self) -> tuple[bytes, str]:
        antwort = self.abrufer.get(SEITE)
        h.antwort_pruefen(antwort, "Bekanntmachungen")
        eintraege = eintraege_aus_seite(antwort.content)
        if not eintraege:
            raise RuntimeError(f"{KENNUNG}: keine Vergabe mit Referenznummer auf {antwort.url} (Seite umgebaut?)")
        return antwort.content, str(antwort.url)

    def seiten(self, abschnitt: str | None, modus: Modus, seit: date | None) -> Iterator[list[h.Eintrag]]:
        roh, url = self._seite()
        eintraege = []
        for gruppe, rubrik, eintrag in eintraege_aus_seite(roh):
            ref = referenz(eintrag)
            if ref:
                eintraege.append(h.Eintrag(schluessel=ref, daten={"gruppe": gruppe, "rubrik": rubrik, "eintrag": eintrag.decode("utf-8"), "seite": url,
                                                                  "titel": felder(eintrag).get("Objekt") or felder(eintrag).get("Leistung")}))
        yield eintraege

    def detail(self, eintrag: h.Eintrag) -> tuple[bytes, str, str]:
        d = eintrag.daten
        return buendel(d["seite"], d["gruppe"], d["rubrik"], d["eintrag"].encode("utf-8")), self.einzel_url(eintrag.quell_id), eintrag.quell_id

    def begleitdateien(self, inhalt: bytes, quell_id: str) -> list[bytes]:
        _, _, _, eintrag = entbuendeln(inhalt)
        url = bekanntmachungs_pdf(eintrag)
        if not url:
            return []
        antwort = self.abrufer.get(url)
        h.antwort_pruefen(antwort, f"Bekanntmachungs-PDF {quell_id}")
        if not begleit.ist_pdf(antwort.content):
            raise RuntimeError(f"Bekanntmachungs-PDF {quell_id}: kein PDF ({antwort.headers.get('content-type')})")
        return [antwort.content]

    @classmethod
    def einzel_url(cls, quell_id: str, version: int | None = None) -> str:
        return f"{SEITE}#{quell_id}"  # keine Detailseite; die Referenznummer kennzeichnet den Eintrag

    def einzel_laden(self, quell_id: str, version: int | None = None) -> tuple[bytes, str]:
        roh, url = self._seite()
        for gruppe, rubrik, eintrag in eintraege_aus_seite(roh):
            if referenz(eintrag) == quell_id:
                return buendel(url, gruppe, rubrik, eintrag), self.einzel_url(quell_id)
        raise LookupError(f"{quell_id}: nicht (mehr) auf der Seite")

    def gesamtzahl(self) -> tuple[int, str, int]:
        roh, _ = self._seite()
        return len({referenz(e) for _, _, e in eintraege_aus_seite(roh)} - {None}), "Vergaben mit Referenznummer auf der Seite", 0

    @classmethod
    def parse(cls, rohdaten: bytes, abgerufen_am: datetime, quell_url: str, **kwargs) -> Bekanntmachung:
        return bekanntmachung_aus_datei(rohdaten, abgerufen_am, kwargs.get("veroeffentlicht_am"))


def _ordnung(art: str) -> str | None:
    t = art.lower()
    if "sektvo" in t:
        return "SektVO"
    if "vob/a" in t:
        return "VOB/A-EU" if "abschnitt 2" in t or "eu" in t else "VOB/A"
    if "vgv" in t:
        return "VgV"
    if "uvgo" in t:
        return "UVgO"
    return h.vergabeordnung(art)


def bekanntmachung_aus_datei(rohdaten: bytes, abgerufen_am: datetime, veroeffentlicht_am: datetime | None = None, **_) -> Bekanntmachung:
    seite, gruppe, rubrik, eintrag = entbuendeln(rohdaten)
    werte = felder(eintrag)
    ref = referenz(eintrag)
    if not ref:
        raise ValueError(f"{KENNUNG}: keine Referenznummer im Eintrag")
    objekt, leistung = werte.get("Objekt") or None, werte.get("Leistung") or None
    titel = f"{objekt} – {leistung}" if objekt and leistung else objekt or leistung
    art_text = werte.get("Ausschreibungsart") or ""
    qualifizierung = gruppe == "Qualifizierungssysteme" or "qualifizierungssystem" in art_text.lower()
    verfahren = re.split(r"\s+nach\s+", art_text, maxsplit=1)[0].strip() or None
    if verfahren:
        verfahren = verfahren[0].upper() + verfahren[1:]
        verfahren = re.sub(r"^Offene Verfahren\b", "Offenes Verfahren", verfahren)  # Schreibfehler der Seite (Plural)
    ordnung = _ordnung(art_text)
    frist_text = werte.get("Einreichungsfrist") or werte.get("Angebotsfrist")
    teilnahme_text = werte.get("Bewerbungsfrist") or werte.get("Teilnahmefrist")
    frist = h.zeitpunkt_de(frist_text) if frist_text else None
    teilnahme = h.zeitpunkt_de(teilnahme_text) if teilnahme_text else None
    if frist and verfahren and re.search(r"\bmit\s+(TW|Teilnahmewettbewerb)\b", verfahren, re.I):
        frist, teilnahme = None, frist  # Verfahren mit Teilnahmewettbewerb: die Frist gilt dem Teilnahmeantrag
    auftragsart = next((a for k, a in RUBRIK_ART.items() if k in rubrik.lower()), None)
    return h.bekanntmachung(
        rohdaten,
        quelle=KENNUNG,
        quell_id=ref,
        quell_url=f"{SEITE}#{ref}",
        abgerufen_am=abgerufen_am,
        bekanntmachungsart="auftragsbekanntmachung",
        eforms_notice_type="qu-sy" if qualifizierung else None,  # Bekanntmachung über ein Qualifizierungssystem
        titel=titel,
        auftraggeber_name=AUFTRAGGEBER,
        auftraggeber=h.Adresse(ort="München", land="DE"),
        eu=True if ordnung in ("SektVO", "VgV", "VOB/A-EU") else None,
        referenznummer=ref,
        verfahrensart=verfahren,
        verfahrensart_eforms=h.verfahrensart_eforms(verfahren),
        vergabeordnung=ordnung,
        kurzbeschreibung=leistung,
        angebotsfrist=frist,
        teilnahmefrist=teilnahme,
        auftragsart=auftragsart or h.auftragsart(rubrik),
        veroeffentlicht_am=veroeffentlicht_am,
        volltext=_klartext(eintrag),
        volltext_quelle="seite",
        land="DE",
    )
