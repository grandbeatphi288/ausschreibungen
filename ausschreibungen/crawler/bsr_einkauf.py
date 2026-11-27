"""Adapter Einkaufsportal der Berliner Stadtreinigung (BSR, Kennung ``bsr-einkauf``), Welle 10 (16.11.2026).

Befund 16.11.2026: Die Seite ``www.bsr.de/veroeffentlichungen-und-ausschreibungen`` bettet das SAP-Einkaufsportal
``https://sep.bsr.de/sap/bc/bsp/sap/ytme_oa_einkauf/start.do`` als iframe ein. ``start.do`` leitet auf eine
Sitzungsadresse ``/sap(<Kennung>)/bc/bsp/…`` und liefert eine Ladeseite, deren Skript nach einer Sekunde das Formular
``LoadForm`` (nur das Feld ``xsrf_ff`` der Seite, keine Eingaben) per POST an ``Start.do?OnInputProcessing=LOAD_PAGE``
schickt. Der Adapter stellt genau diese beiden Abrufe nach. Die Antwort enthält alle aktuellen Ausschreibungen
(am 16.11.2026: 18 in vier Themengebieten ``label[for=menu-toggleN]``), je Ausschreibung ``div.ausschreibung`` mit Titel,
Abgabefrist und den eingeklappten Details ``div#div<Nummer>.detailTableContainer`` (Beschreibung, Angebotsfrist,
Veröffentlichungsdatum, Lose, Rahmenvertrag, Leistungsort, Laufzeit); danach folgt die Dokumentenliste
``div#div_docs<Nummer>`` mit Sitzungs-Token in den Links. Vergabeart und Vergabeordnung nennt die Seite nicht
(die Zeile „Art der Vergabe“ ist auskommentiert). Teilnahme nur nach Registrierung im Lieferantenportal.
Fundort: 29 Vergabeunterlagen-Links im Datenservice in 90 Tagen (Verweis auf die BSR-Seite).

Rohdatei = ZIP mit ``seite.url``, ``rubrik.txt`` (Themengebiet) und ``eintrag.html``: byte-genauer Ausschnitt des Blocks
``div.ausschreibung`` bis vor die Dokumentenliste (ohne Sitzungs-Token, damit der Hash stabil bleibt). Quell-ID ist die
zehnstellige Nummer der Ausschreibung. Auftraggeber ist die Betreiberin des Portals.
"""

from __future__ import annotations

import html
import io
import re
import zipfile
from collections.abc import Iterator
from datetime import date, datetime

from ausschreibungen.crawler import html_hilfen as h
from ausschreibungen.crawler.basis import Modus
from ausschreibungen.model.schema import Bekanntmachung

KENNUNG = "bsr-einkauf"
START = "https://sep.bsr.de/sap/bc/bsp/sap/ytme_oa_einkauf/start.do"
AUFTRAGGEBER = "Berliner Stadtreinigungsbetriebe (BSR)"
ZIP_ZEIT = (2026, 1, 1, 0, 0, 0)
BLOCK = re.compile(rb'<div class="ausschreibung[ "]')
RUBRIK = re.compile(rb"<label for=menu-toggle\d+>([^<:]+):")
NUMMER = re.compile(rb"anzeigen\('div(\d{6,})'\)")
TOKEN = re.compile(rb'name="xsrf_ff" value="([^"]+)"')


def _klartext(roh: bytes | str) -> str:
    t = roh.decode("utf-8", "replace") if isinstance(roh, bytes) else roh
    t = re.sub(r"<!--.*?-->", " ", t, flags=re.S)
    return h.norm(html.unescape(re.sub(r"<[^>]+>", " ", t)).replace("\xa0", " ")) or ""


def bloecke(roh: bytes) -> list[tuple[str, str, bytes]]:
    """(Nummer, Themengebiet, Ausschnitt ohne Dokumentenliste) je Ausschreibung."""
    anfaenge = [m.start() for m in BLOCK.finditer(roh)]
    rubriken = [(m.start(), m.group(1).decode("utf-8").strip()) for m in RUBRIK.finditer(roh)]
    ergebnis = []
    for i, anfang in enumerate(anfaenge):
        ende = anfaenge[i + 1] if i + 1 < len(anfaenge) else roh.find(b"</ul>", anfang)
        ende = ende if ende > anfang else len(roh)
        dokumente = roh.find(b'<div id="div_docs', anfang, ende)
        if dokumente > 0:
            ende = dokumente
        teil = roh[anfang:ende]
        m = NUMMER.search(teil)
        if not m:
            continue
        rubrik = next((r for pos, r in reversed(rubriken) if pos < anfang), "")
        ergebnis.append((m.group(1).decode("ascii"), rubrik, teil))
    return ergebnis


def buendel(seiten_url: str, rubrik: str, eintrag: bytes) -> bytes:
    puffer = io.BytesIO()
    with zipfile.ZipFile(puffer, "w", zipfile.ZIP_DEFLATED) as archiv:
        for name, inhalt in (("seite.url", seiten_url.encode("utf-8")), ("rubrik.txt", rubrik.encode("utf-8")), ("eintrag.html", eintrag)):
            info = zipfile.ZipInfo(name, date_time=ZIP_ZEIT)
            info.compress_type = zipfile.ZIP_DEFLATED
            archiv.writestr(info, inhalt)
    return puffer.getvalue()


def entbuendeln(rohdaten: bytes) -> tuple[str, str, bytes]:
    try:
        with zipfile.ZipFile(io.BytesIO(rohdaten)) as archiv:
            if not {"seite.url", "rubrik.txt", "eintrag.html"} <= set(archiv.namelist()):
                raise ValueError(f"{KENNUNG}: ZIP ohne seite.url/rubrik.txt/eintrag.html")
            return archiv.read("seite.url").decode("utf-8"), archiv.read("rubrik.txt").decode("utf-8"), archiv.read("eintrag.html")
    except zipfile.BadZipFile as fehler:
        raise ValueError(f"{KENNUNG}: Rohdatei ist kein ZIP") from fehler


class BsrEinkaufAdapter(h.ListenAdapter):
    kennung = KENNUNG
    datei_endung = "zip"
    liste_sortiert = False  # nach Themengebieten, nicht nach Veröffentlichung

    def _seite(self) -> bytes:
        start = self.abrufer.get(START)
        h.antwort_pruefen(start, "Startseite Einkaufsportal")
        token = TOKEN.search(start.content)
        if not token:
            raise RuntimeError(f"{KENNUNG}: Ladeseite ohne xsrf_ff ({start.url})")
        laden = str(start.url).rsplit("/", 1)[0] + "/Start.do?OnInputProcessing=LOAD_PAGE"
        # das Formular, das die Ladeseite selbst nach einer Sekunde abschickt (nur das Token, keine Eingaben)
        antwort = self.abrufer.post(laden, data={"xsrf_ff": token.group(1).decode("ascii")}, headers={"Referer": str(start.url)})
        h.antwort_pruefen(antwort, "Ausschreibungen (LOAD_PAGE)")
        if not bloecke(antwort.content):
            raise RuntimeError(f"{KENNUNG}: keine Ausschreibung in der Antwort (Seite umgebaut?)")
        return antwort.content

    def seiten(self, abschnitt: str | None, modus: Modus, seit: date | None) -> Iterator[list[h.Eintrag]]:
        eintraege = []
        for nummer, rubrik, teil in bloecke(self._seite()):
            w = werte(teil)
            eintraege.append(h.Eintrag(schluessel=nummer, veroeffentlicht_am=h.zeitpunkt_de(w.get("Veröffentlichungsdatum")),
                                       daten={"rubrik": rubrik, "eintrag": teil.decode("utf-8"), "titel": w.get("titel")}))
        yield eintraege

    def detail(self, eintrag: h.Eintrag) -> tuple[bytes, str, str]:
        d = eintrag.daten
        return buendel(START, d["rubrik"], d["eintrag"].encode("utf-8")), self.einzel_url(eintrag.quell_id), eintrag.quell_id

    @classmethod
    def einzel_url(cls, quell_id: str, version: int | None = None) -> str:
        return f"{START}#div{quell_id}"  # keine eigene Adresse je Ausschreibung; die Nummer kennzeichnet den Block

    def einzel_laden(self, quell_id: str, version: int | None = None) -> tuple[bytes, str]:
        for nummer, rubrik, teil in bloecke(self._seite()):
            if nummer == quell_id:
                return buendel(START, rubrik, teil), self.einzel_url(quell_id)
        raise LookupError(f"{quell_id}: nicht (mehr) unter den aktuellen Ausschreibungen")

    def gesamtzahl(self) -> tuple[int, str, int]:
        return len(bloecke(self._seite())), "aktuelle Ausschreibungen im Einkaufsportal", 0

    @classmethod
    def parse(cls, rohdaten: bytes, abgerufen_am: datetime, quell_url: str, **kwargs) -> Bekanntmachung:
        return bekanntmachung_aus_datei(rohdaten, abgerufen_am, kwargs.get("veroeffentlicht_am"))


def werte(teil: bytes) -> dict[str, str]:
    """Titel, Abgabefrist, Beschreibung und die Zeilen der Detailtabelle."""
    t = teil.decode("utf-8", "replace")
    ergebnis: dict[str, str] = {}
    m = re.search(r'<div class="ausschreibungTitel">(.*?)<span class="ausStatText">', t, re.S) or re.search(r'<div class="ausschreibungTitel">(.*?)</div>', t, re.S)
    if m:
        ergebnis["titel"] = _klartext(m.group(1))
    m = re.search(r"Abgabefrist:(.*?)</span>", t, re.S)
    if m:
        ergebnis["Abgabefrist"] = _klartext(m.group(1))
    detail = t[t.find('class="detailTableContainer"'):] if 'class="detailTableContainer"' in t else ""
    m = re.search(r'<div class="stdText">(.*?)</div>', detail, re.S)
    if m:
        ergebnis["Beschreibung"] = "\n".join(z for z in (_klartext(x) for x in re.split(r"<br\s*/?>", m.group(1))) if z)
    for zeile in re.findall(r"<tr>\s*<td>(.*?)</td>\s*<td>(.*?)</td>\s*</tr>", re.sub(r"<!--.*?-->", "", detail, flags=re.S), re.S):
        name, wert = _klartext(zeile[0]).rstrip(":").strip(), _klartext(zeile[1])
        if name and name not in ergebnis:
            ergebnis[name] = wert
    return ergebnis


# Laufzeit: die Beschriftung wechselt je Ausschreibung (Befund 16.11.2026)
BEGINN = re.compile(r"^(Laufzeitbeginn|Ausführungsbeginn|Start voraussichtlich|voraussichtlicher Vertragsbeginn|Vertragsbeginn)\b", re.I)
ENDE = re.compile(r"^(Laufzeitende|Fertigstellung|Ende voraussichtlich|Vertragsende)\b", re.I)
TED = re.compile(r"^\d{1,8}-\d{4}$")


def _erste(w: dict[str, str], muster: re.Pattern) -> str | None:
    return next((v for k, v in w.items() if muster.match(k)), None)


def bekanntmachung_aus_datei(rohdaten: bytes, abgerufen_am: datetime, veroeffentlicht_am: datetime | None = None, **_) -> Bekanntmachung:
    seite, rubrik, teil = entbuendeln(rohdaten)
    m = NUMMER.search(teil)
    if not m:
        raise ValueError(f"{KENNUNG}: keine Ausschreibungsnummer im Eintrag")
    nummer = m.group(1).decode("ascii")
    w = werte(teil)
    titel = w.get("titel")
    frist = h.zeitpunkt_de(w.get("Angebotsfrist") or w.get("Abgabefrist"))
    ort = w.get("Leistungsort/Anfallort")
    ted = (w.get("Vergabenummer (TED)") or "").strip()
    return h.bekanntmachung(
        rohdaten,
        quelle=KENNUNG,
        quell_id=nummer,
        quell_url=f"{START}#div{nummer}",
        abgerufen_am=abgerufen_am,
        bekanntmachungsart="auftragsbekanntmachung",
        titel=titel,
        auftraggeber_name=AUFTRAGGEBER,
        auftraggeber=h.Adresse(ort="Berlin", land="DE"),
        # „EU …“ vor dem Titel kennzeichnet europaweite Verfahren (Befund 16.11.2026: „EU Betankung mittels Tankkarten“)
        eu=True if re.match(r"^EU\b", titel or "") or TED.match(ted) else None,
        ted_nummer=ted if TED.match(ted) else None,  # „Vergabenummer (TED)“, z. B. 791480-2026
        kurzbeschreibung=w.get("Beschreibung"),
        ausfuehrungsorte=[ort] if ort else [],
        ausfuehrungsbeginn=h.datum_de(_erste(w, BEGINN)),
        ausfuehrungsende=h.datum_de(_erste(w, ENDE)),
        angebotsfrist=frist,
        veroeffentlicht_am=h.zeitpunkt_de(w.get("Veröffentlichungsdatum")) or veroeffentlicht_am,
        volltext=_klartext(teil),
        volltext_quelle="seite",
        land="DE",
        bundesland="BE",
    )
