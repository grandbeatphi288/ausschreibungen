"""Ankündigungen beabsichtigter Vergaben im Landesportal Sachsen-Anhalt (25.11.2026), dritter Abschnitt der Kennung
``evergabe-sachsen-anhalt``.

Befund 25.11.2026: Die Seite ``/auftragserteilungen-binnenmarktrelevanz`` führt unter „Bekanntmachungen von
Auftragsvergaben und Planungsleistungen mit Binnenmarktrelevanz“ eine TYPO3-Dateiliste (``li.ce-uploads-item``) mit
28 Dateien im Ordner ``Binnenmarktrelevanz`` (ex ante: Direktaufträge, freihändige und beschränkte Vergaben,
Verhandlungsvergaben unterhalb der Schwellen, die vorab zur Interessenbekundung angekündigt werden). Je Eintrag nennt
die Liste die Stelle (Linktext) und den Gegenstand (Zeile darunter); der Dateiname beginnt mit dem Tag der
Veröffentlichung (``24_11_2026_…``, ``06_10_26_…``, ``24._11_2026_…``).

Die Dateien sind meist der Landesvordruck „Ankündigung eines beabsichtigten Vergabeverfahrens“ (024 033) als
ausfüllbares PDF; die Werte stehen in den Formularfeldern (21 von 27 PDFs). Die Felder werden uneinheitlich befüllt:
„Beabsichtigtes Vergabeverfahren“ und „Vergabeverfahren“ tragen mal die Verfahrensart, mal den Gegenstand („Grundhafter
Ausbau …“, „Verhandlungsvergabe“). Verfahrensart ist deshalb der kürzere der beiden Werte, der eine Verfahrensart nennt,
nur dessen erste Zeile bzw. der Teil vor einem Semikolon. Übrige Dateien: abgeflachte Vordrucke (Text ohne Felder),
eigene Word-Vorlagen („b) Vergabeart:“), ein Word-Dokument (.docx), ein Scan und ein PDF ohne lesbare Schrift; für diese
bleiben Stelle und Gegenstand aus der Liste, der Volltext ist der lesbare Text der Datei.

Quell-ID ``ankuendigung-<Datum>-<Prüfsumme des Dateipfads>``. Rohdatei: ZIP mit ``seite.url``, ``datei.url``,
``eintrag.html`` (der Listeneintrag) und ``dokument.<pdf|docx>`` (unverändert).
"""

from __future__ import annotations

import hashlib
import io
import re
import zipfile
from dataclasses import dataclass
from datetime import date, datetime
from urllib.parse import unquote, urljoin

import lxml.etree
import lxml.html

from ausschreibungen.crawler import html_hilfen as h
from ausschreibungen.crawler import kommunal_dvv as kd
from ausschreibungen.model.schema import Adresse, Bekanntmachung, Kontakt

SEITE = "https://evergabe.sachsen-anhalt.de/auftragserteilungen-binnenmarktrelevanz"
ABSCHNITT = f"{SEITE}#binnenmarktrelevanz"
PRAEFIX = "ankuendigung-"
ORDNER = "/Binnenmarktrelevanz/"
ZIP_ZEIT = (2026, 1, 1, 0, 0, 0)
DATEI_DATUM = re.compile(r"^(\d{1,2})[._]+(\d{1,2})[._]+(\d{4}|\d{2})(?!\d)")
VERFAHREN = re.compile(r"Direktauftrag|Direktvergabe|Freih[äa]ndig|Beschr[äa]nkte|Verhandlungs(?:vergabe|verfahren)|"
                       r"[ÖO]ffentliche Ausschreibung|Offenes Verfahren|Nicht ?offenes", re.I)
# Bedienhinweise des Vordrucks (Word-Fassung), kein Inhalt der Bekanntmachung
BEDIENHINWEIS = re.compile(r"^(?:Achtung: Ausfüllbares|Generell empfiehlt es sich|\d*Eingaben entfernen$)")
EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[A-Za-z]{2,}$")
# Felder des Vordrucks 024 033 in der Reihenfolge des Formulars (Beschriftung im Volltext)
FELDER = (
    ("Beabsichtigtes Vergabeverfahren", "Beabsichtigtes Vergabeverfahren"),
    ("gemäß", "Gemäß"),
    ("Vergabenummer", "Vergabenummer"),
    ("Name", "Öffentlicher Auftraggeber (Vergabestelle)"),
    ("Straße", "Straße"),
    ("PLZ", "PLZ"),
    ("Ort", "Ort"),
    ("Telefon", "Telefon"),
    ("Telefax", "Telefax"),
    ("E-Mail", "E-Mail"),
    ("Internet", "Internet"),
    ("Vergabeverfahren", "Vergabeverfahren"),
    ("Auftragsgegenstand", "Auftragsgegenstand"),
    ("Ort der Ausführung", "Ort der Ausführung"),
    ("Art und voraussichtlicher Umfang der Leistung", "Art und voraussichtlicher Umfang der Leistung"),
    ("Fertigstellung der Leistungen bis", "Fertigstellung der Leistungen bis"),
    ("Dauer der Leistung", "Dauer der Leistung"),
    ("ggf. Beginn der Ausführung", "Beginn der Ausführung"),
)


@dataclass
class Listeneintrag:
    quell_id: str
    datei: str  # absolute URL der Datei
    stelle: str | None
    gegenstand: str | None
    datum: date | None
    html: str  # der Listeneintrag (``li``) wie auf der Seite


def datum_aus_dateiname(name: str) -> date | None:
    m = DATEI_DATUM.match(name)
    if not m:
        return None
    jahr = int(m.group(3)) + (2000 if len(m.group(3)) == 2 else 0)
    try:
        return date(jahr, int(m.group(2)), int(m.group(1)))
    except ValueError:
        return None


def quell_id(datei_url: str) -> str:
    pfad = unquote(datei_url.split("://", 1)[-1].split("/", 1)[-1])
    name = pfad.rsplit("/", 1)[-1]
    tag = datum_aus_dateiname(name)
    return f"{PRAEFIX}{tag.isoformat() if tag else 'ohne-datum'}-{hashlib.sha1(pfad.encode('utf-8')).hexdigest()[:10]}"


def _aus_li(li, basis: str) -> Listeneintrag | None:
    a = h.erstes(li, ".//div[contains(@class,'col-title')]//h3//a[@href]")
    if a is None or ORDNER not in a.get("href", ""):
        return None
    datei = urljoin(basis, a.get("href"))
    return Listeneintrag(
        quell_id=quell_id(datei),
        datei=datei,
        stelle=h.text(a),
        gegenstand=h.text(h.erstes(li, ".//div[contains(@class,'col-title')]/div")),
        datum=datum_aus_dateiname(unquote(datei.rsplit("/", 1)[-1])),
        html=lxml.html.tostring(li, encoding="unicode"),
    )


def aus_html(li_html: str, basis: str = SEITE) -> Listeneintrag | None:
    """Listeneintrag aus dem gespeicherten ``li`` (Auftragsdaten des Laufs, ``eintrag.html`` der Rohdatei)."""
    return _aus_li(lxml.html.fragment_fromstring(li_html), basis)


def listeneintraege(seite: bytes, basis: str = SEITE) -> list[Listeneintrag]:
    """Dateien im Ordner ``Binnenmarktrelevanz`` der Seite; doppelte Links zählen einmal."""
    ergebnis: dict[str, Listeneintrag] = {}
    for li in h.dokument(seite).xpath("//li[contains(@class,'ce-uploads-item')]"):
        e = _aus_li(li, basis)
        if e is not None:
            ergebnis.setdefault(e.quell_id, e)
    return list(ergebnis.values())


def ist_docx(inhalt: bytes) -> bool:
    if not inhalt.startswith(b"PK\x03\x04"):
        return False
    try:
        with zipfile.ZipFile(io.BytesIO(inhalt)) as archiv:
            return "word/document.xml" in archiv.namelist()
    except zipfile.BadZipFile:
        return False


def buendel(eintrag: Listeneintrag, dokument: bytes) -> bytes:
    endung = "docx" if ist_docx(dokument) else "pdf"
    puffer = io.BytesIO()
    with zipfile.ZipFile(puffer, "w", zipfile.ZIP_DEFLATED) as archiv:
        for name, inhalt in (("seite.url", SEITE.encode()), ("datei.url", eintrag.datei.encode()),
                             ("eintrag.html", eintrag.html.encode("utf-8")), (f"dokument.{endung}", dokument)):
            info = zipfile.ZipInfo(name, date_time=ZIP_ZEIT)
            info.compress_type = zipfile.ZIP_DEFLATED
            archiv.writestr(info, inhalt)
    return puffer.getvalue()


def ist_buendel(rohdaten: bytes) -> bool:
    try:
        with zipfile.ZipFile(io.BytesIO(rohdaten)) as archiv:
            return "eintrag.html" in archiv.namelist()
    except zipfile.BadZipFile:
        return False


def entbuendeln(rohdaten: bytes) -> tuple[Listeneintrag, bytes]:
    with zipfile.ZipFile(io.BytesIO(rohdaten)) as archiv:
        namen = archiv.namelist()
        dok = next((n for n in namen if n.startswith("dokument.")), None)
        if dok is None or not {"seite.url", "datei.url", "eintrag.html"} <= set(namen):
            raise ValueError("evergabe-sachsen-anhalt: Ankündigung ohne seite.url/datei.url/eintrag.html/dokument")
        seite = archiv.read("seite.url").decode()
        datei = archiv.read("datei.url").decode()
        eintrag = aus_html(archiv.read("eintrag.html").decode("utf-8"), seite)
        if eintrag is None or eintrag.datei != datei:
            raise ValueError(f"evergabe-sachsen-anhalt: Listeneintrag passt nicht zu {datei}")
        return eintrag, archiv.read(dok)


# --- Inhalt der Datei ---------------------------------------------------------------------------------------------


def _wert(v) -> str | None:
    return h.norm(str(v).replace("\r", "\n")) if v is not None else None


def formularfelder(pdf: bytes) -> dict[str, str]:
    """Befüllte Felder des Vordrucks (ohne Hinweistext und Vordruckkennung)."""
    from pypdf import PdfReader

    felder = PdfReader(io.BytesIO(pdf)).get_fields() or {}
    return {k: w for k, v in felder.items() if k not in ("Hinweis", "vdr") and (w := _wert(v.get("/V")))}


def _rohfeld(pdf: bytes, name: str) -> str | None:
    """Feldwert mit Zeilenumbrüchen (für die erste Zeile der Verfahrensart)."""
    from pypdf import PdfReader

    v = (PdfReader(io.BytesIO(pdf)).get_fields() or {}).get(name, {}).get("/V")
    return str(v).replace("\r", "\n") if v is not None else None


def pdf_text(pdf: bytes, ab_seite: int = 0) -> str:
    from pypdf import PdfReader

    seiten = PdfReader(io.BytesIO(pdf)).pages[ab_seite:]
    return "\n".join(s.extract_text() or "" for s in seiten)


def docx_text(docx: bytes) -> str:
    """Absätze des Word-Dokuments; Textfelder stehen dort doppelt (``mc:Fallback`` für alte Word-Fassungen, entfällt),
    Absätze in Textfeldern zählen für sich, nicht als Teil des Absatzes, in dem das Textfeld verankert ist."""
    with zipfile.ZipFile(io.BytesIO(docx)) as archiv:
        wurzel = lxml.etree.fromstring(archiv.read("word/document.xml"))
    w = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
    mc = "{http://schemas.openxmlformats.org/markup-compatibility/2006}"
    for ersatz in list(wurzel.iter(f"{mc}Fallback")):
        ersatz.getparent().remove(ersatz)
    absaetze = ["".join(t.text or "" for t in p.iter(f"{w}t") if next(t.iterancestors(f"{w}p"), None) is p)
                for p in wurzel.iter(f"{w}p")]
    return "\n".join(a for a in absaetze if a.strip())


def lesbar(text: str) -> str | None:
    """Text ohne Leerzeilen; ``None`` bei Dateien ohne lesbare Schrift (Glyphen-Nummern ``/12``, Scans)."""
    zeilen = [z for z in (h.norm(z) for z in text.splitlines()) if z and not BEDIENHINWEIS.match(z)]
    rest = re.sub(r"/\d+|□", "", " ".join(zeilen))
    return "\n".join(zeilen) if sum(c.isalpha() for c in rest) >= 40 else None


def verfahrensart(*werte: str | None) -> str | None:
    """Kürzester Wert, der eine Verfahrensart nennt, je nur erste Zeile bzw. Teil vor einem Semikolon."""
    kandidaten = []
    for w in werte:
        if not w:
            continue
        kurz = h.norm(re.split(r"[;\n]", w.strip(), maxsplit=1)[0])
        if kurz and VERFAHREN.search(kurz):
            kandidaten.append(kurz)
    return min(kandidaten, key=len) if kandidaten else None


def _nach_beschriftung(text: str, muster: str) -> str | None:
    """Wert hinter einer Beschriftung der Word-Vorlagen („b) Vergabeart:“), auf derselben oder der nächsten Zeile."""
    zeilen = text.splitlines()
    for i, z in enumerate(zeilen):
        m = re.search(muster + r"\s*:\s*(.*)$", z, re.I)
        if m:
            if h.norm(m.group(1)):
                return h.norm(m.group(1))
            return next((h.norm(n) for n in zeilen[i + 1:] if h.norm(n)), None)
    return None


def bekanntmachung_aus_zip(rohdaten: bytes, abgerufen_am: datetime, kennung: str, veroeffentlicht_am: datetime | None = None) -> Bekanntmachung:
    eintrag, dokument = entbuendeln(rohdaten)
    titel = eintrag.gegenstand
    felder: dict[str, str] = {}
    if ist_docx(dokument):
        text = lesbar(docx_text(dokument))
    else:
        felder = formularfelder(dokument)
        text = None if felder else lesbar(pdf_text(dokument))
    adresse = kontakt = None
    orte: list[str] = []
    if felder:
        beabsichtigt, verfahren_feld = _rohfeld(dokument, "Beabsichtigtes Vergabeverfahren"), _rohfeld(dokument, "Vergabeverfahren")
        verfahren = verfahrensart(beabsichtigt, verfahren_feld)
        ordnung = h.vergabeordnung(felder.get("gemäß")) or h.vergabeordnung(verfahren) or h.vergabeordnung(
            felder.get("Vergabeverfahren"), felder.get("Beabsichtigtes Vergabeverfahren"))
        art = h.auftragsart(felder.get("Auftragsgegenstand") or titel)
        if felder.get("Straße") or felder.get("PLZ") or felder.get("Ort"):
            adresse = Adresse(strasse=felder.get("Straße"), plz=felder.get("PLZ"), ort=felder.get("Ort"), land="DE")
        email = felder.get("E-Mail") if EMAIL.match(felder.get("E-Mail") or "") else None
        if felder.get("Telefon") or email or felder.get("Internet"):
            kontakt = Kontakt(telefon=felder.get("Telefon"), email=email, url=felder.get("Internet"))
        if felder.get("Ort der Ausführung"):
            orte = [felder["Ort der Ausführung"]]
        teile = [f"{beschriftung}: {felder[name]}" for name, beschriftung in FELDER if felder.get(name)]
        weitere = lesbar(pdf_text(dokument, ab_seite=1))  # Anlage hinter dem Vordruck (MLU: Kurzbeschreibung)
        volltext = "Ankündigung eines beabsichtigten Vergabeverfahrens\n" + "\n".join(teile) + (f"\n{weitere}" if weitere else "")
        referenz = felder.get("Vergabenummer")
        beschreibung = felder.get("Art und voraussichtlicher Umfang der Leistung")
        beginn = h.datum_de(felder.get("ggf. Beginn der Ausführung"))
        ende = h.datum_de(felder.get("Fertigstellung der Leistungen bis"))
        if beginn and ende and ende < beginn:  # widersprüchlich befüllt: keins von beiden raten
            beginn = ende = None
    else:
        verfahren = _nach_beschriftung(text, r"Vergabeart") if text else None
        ordnung = h.vergabeordnung(verfahren) or (h.vergabeordnung(text) if text else None)
        art = h.auftragsart(titel)
        ort = _nach_beschriftung(text, r"Ort der Ausführung(?:/\s*Lieferort)?") if text else None
        orte = [ort] if ort else []
        volltext = text or "\n".join(x for x in (f"Öffentlicher Auftraggeber (Vergabestelle): {eintrag.stelle}" if eintrag.stelle else None,
                                                  f"Auftragsgegenstand: {titel}" if titel else None) if x)
        referenz = beschreibung = beginn = ende = None
    if art == "unbekannt" and ordnung == "VOB/A":
        art = "bauleistung"
    return h.bekanntmachung(
        rohdaten,
        quelle=kennung,
        quell_id=eintrag.quell_id,
        quell_url=eintrag.datei,
        abgerufen_am=abgerufen_am,
        bekanntmachungsart="vorinformation",
        titel=titel or felder.get("Auftragsgegenstand"),
        auftraggeber_name=eintrag.stelle or felder.get("Name"),
        auftraggeber=adresse,
        kontakt=kontakt,
        referenznummer=referenz,
        verfahrensart=verfahren,
        verfahrensart_eforms=h.verfahrensart_eforms(verfahren),
        vergabeordnung=ordnung,
        auftragsart=art,
        ausfuehrungsorte=orte,
        langbeschreibung=beschreibung,
        ausfuehrungsbeginn=beginn,
        ausfuehrungsende=ende,
        # 29.11.2026: das Datum am Anfang des Dateinamens ist keine Veröffentlichung (bleibt in der Quell-ID)
        veroeffentlicht_am=None,
        volltext=volltext or None,
        volltext_quelle="pdf" if (felder or text) else "seite",
        bundesland="ST",
        land="DE",
    )
