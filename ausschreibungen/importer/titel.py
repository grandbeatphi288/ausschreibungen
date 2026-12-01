"""Überlange Titel, die keine Titel sind (29.11.2026).

Nur Titel über ``GRENZE`` Zeichen und nur bei Quellen, deren Titelfeld Fremdes enthält:

* ``had``: „Auftragsgegenstand“ der Vorlage „Vergebener Auftrag“ ist oft die ganze Leistungsbeschreibung,
* ``plattform-aumass``: der Titel der Seite trägt den Erfüllungsort als Anhang („Titel, Los 1: Leistungsorte …“),
* ``kommunal-*``: aneinandergereihte Listeneinträge (Recknitz-Trebeltal) oder Linktexte mit Fristen und Beschreibung.

Titel, die der Auftraggeber selbst so lang vergeben hat (Datenservice, evergabe-online …), bleiben unverändert; Listen
zeigen sie gekürzt. Der volle Text geht nicht verloren: er wird Kurzbeschreibung, wenn die Quelle keine liefert.
"""

import re

from ..model.schema import Bekanntmachung

GRENZE = 300
ZIEL = 220

# Titel, die nur die Verfahrensart nennen (01.12.2026, Wedemark: 128 Zeilen „Öffentliche Ausschreibung nach VOB/A“)
NUR_VERFAHREN = re.compile(
    r"^(?:(?:Öffentliche|Beschränkte|Freihändige)[nr]?\s+(?:Ausschreibung|Vergabe)|Verhandlungsvergabe)\b"
    r"(?:[\s,;:/.()§\d]|\b(?:mit|nach|ohne|gem|gemäß|der|vom|Teilnahmewettbewerb|öffentliche[mr]?|VOB|VOL|UVgO|A|Abs|i\.\s?d\.\s?F"
    r"|Unterschwellenvergabeordnung|Wedemark Abwasser GmbH|Gemeinde Wedemark)\b)*$", re.I)
_GEGENSTAND_ENDE = re.compile(
    r"^(?:Den (?:Inhalt|Text)|Die (?:Ausschreibungs|Vergabe)|Das PDF|Dokumente?\b|Meldung vom|Zurück|Weitere|Näheres|hier:|[a-z]\)|\d{1,2}\.\s+Name)", re.I)
_PDF_KOPF = re.compile(
    r"^Öffentliche Ausschreibung nach (?:VO[BL])\s?/\s?A(?:\s+\d{4})?\s+(.{5,200}?)\s+(?:a\)\s*)?(?:Vergabestelle|Ausschreibungs-/Vergabe)\b", re.I)


def gegenstand_aus_zeilen(titel: str, zeilen: list[str]) -> str | None:
    """Gegenstand einer Meldung, deren Titel nur die Verfahrensart nennt: die Zeilen zwischen der Überschrift und dem Hinweis auf
    die Dokumente. Ohne solche Zeilen None (der Titel bleibt)."""
    if not NUR_VERFAHREN.match(titel):
        return None
    stelle = max((i for i, z in enumerate(zeilen[:8]) if z == titel), default=None)
    if stelle is None:
        return None
    aus: list[str] = []
    for z in zeilen[stelle + 1:]:
        if _GEGENSTAND_ENDE.match(z) or NUR_VERFAHREN.match(z) or sum(map(len, aus)) > ZIEL:
            break
        aus.append(z)
    text = " ".join(aus).strip(" .")
    return text[:1].upper() + text[1:] if len(text) >= 4 else None


def gegenstand_aus_pdf(titel: str, pdf_text: str) -> str | None:
    """Dasselbe aus dem Anfang des Bekanntmachungs-PDFs („Öffentliche Ausschreibung nach VOB/ A 2016 Amtshaus Bissendorf
    Schlosserarbeiten a) Vergabestelle: …“)."""
    if not NUR_VERFAHREN.match(titel):
        return None
    m = _PDF_KOPF.match(re.sub(r"\s+", " ", pdf_text[:600]).strip())
    return m.group(1).strip(" .") if m else None

# Vorspann ohne Aussage über den Gegenstand
_VORSPANN = (
    re.compile(r"^Die Leistung wird als .{20,320}? vergeben und umfasst (?:die |den |das )?"),
    re.compile(r"^Information nach (?:§|&) ?20 .{20,200}?Teilnahmewettbewerb (?:c Auftragsgegenstand )?- ", re.I),
)
# Der Gegenstand steht erst hinter der Projektbeschreibung und unterscheidet gleich beginnende Vergaben
_EIGENTLICH = (
    re.compile(r"\berforderlichen Leistungen (?:für (?:das|die|den)|der|des) ([^.:]{4,90})\."),
    re.compile(r"\bIn diesem Verfahren wird (?:das |die )?(Los [^.:]{3,90}?) vergeben\."),
    re.compile(r"\b[Dd]ie hier ausgeschriebenen? ([^.]{4,90}?) (?:ist|sind|wird|umfasst)\b"),
)
_ABKUERZUNG = re.compile(r"(?:^|[\s(-])(?:(?!mbH$)\w{1,3}|bzw|inkl|incl|einschl|zzgl|Abs|Str|Nr|max|gem|sog|evtl|Leistungspunkt)$", re.I)
# Hier endet die Überschrift und die Beschreibung beginnt, auch ohne Satzzeichen
_BESCHREIBUNG = re.compile(
    r"\s(?:Gegenstand (?:des|der|dieser)\b|Der Leistungsumfang\b|Leistungskennzahlen\b|Ausführung:|Angebotseröffnung:"
    r"|Die ausgeschriebenen\b|Die Maßnahme wurde\b|Die (?:Stadt|Gemeinde) [A-ZÄÖÜ][\w-]+(?: [\w-]+){0,5}? (?:vergibt|plant|schreibt)\b)")
_NUR_AUFTRAGGEBER = re.compile(r"\bist (?:ein )?Eigenbetrieb\b|\bbetreibt die\b")
_LISTEN_ANFANG = re.compile(r"(?:Information (?:über|nach)|Vorab-Bekanntmachung|Veröffentlichung (?:von|einer|aufgrund))")


def _saetze(text: str) -> list[str]:
    aus, start = [], 0
    for m in re.finditer(r"[.!?]\s+(?=[A-ZÄÖÜ„\"0-9])", text):
        if not _ABKUERZUNG.search(text[start:m.start()]):
            aus.append(text[start:m.start()].strip())
            start = m.end()
    return aus + [text[start:].strip().rstrip(".")]


def _erster_satz(text: str) -> str:
    saetze = [s for s in _saetze(text) if not _NUR_AUFTRAGGEBER.search(s)] or [text]
    return saetze[0] if len(saetze[0]) >= 10 else text


def _schneiden(text: str) -> str:
    """Höchstens ``ZIEL`` Zeichen: bis vor die letzte Aufzählung oder das letzte Komma, sonst bis zum letzten Wort."""
    if len(text) <= ZIEL:
        return text
    kopf = text[:ZIEL]
    stellen = [m.start() for m in re.finditer(r"\s[-–·•]\s|[;,]\s|\s\d{1,2}:\s|\sATV DIN\b", kopf) if m.start() >= ZIEL // 2]
    return kopf[: stellen[-1] if stellen else kopf.rfind(" ")].rstrip(" ,;:-–(") + " …"


def _gegenstand(text: str) -> str:
    text = re.sub(r"^[-–·•]\s+", "", text)
    for muster in _VORSPANN:
        text = muster.sub("", text)
    if (m := _BESCHREIBUNG.search(text)) and m.start() >= 10:
        # Ortsangabe am Ende der Beschreibung (Recknitz-Trebeltal „…, 18513 Deyelsdorf“) gehört zum Titel
        ort = re.search(r",\s(\d{5} [A-ZÄÖÜ][\w .-]{2,40})$", text[m.start():])
        ergebnis = _erster_satz(text[: m.start()].rstrip(" .,:;-–"))
        if ort and m.group().strip().startswith("Die Maßnahme"):
            ergebnis = f"{ergebnis}, {ort.group(1)}"
    else:
        ergebnis = _erster_satz(text)
    ergebnis = ergebnis[:1].upper() + ergebnis[1:]
    if (m := next((m for e in _EIGENTLICH if (m := e.search(text))), None)) and m.group(1).casefold() not in ergebnis.casefold():
        return f"{m.group(1)[:1].upper()}{m.group(1)[1:]} – {_schneiden(ergebnis)}"
    return _schneiden(ergebnis)


def kurzer_titel(quelle: str, titel: str, kurzbeschreibung: str | None = None, referenznummer: str | None = None) -> str:
    """Der Titel ohne das, was nicht hineingehört; unverändert, wenn er nicht überlang ist oder von der Quelle so stammt."""
    if len(titel) <= GRENZE:
        return titel
    text = " ".join(titel.split())
    if quelle == "plattform-aumass":
        if ort := re.match(r"Erfüllungsort:\s*(.{30})", " ".join((kurzbeschreibung or "").split())):
            stelle = text.find(f", {ort.group(1)}")
            if stelle >= 10:
                return text[:stelle].rstrip(" ,-")
        return titel
    if quelle.startswith("kommunal-"):
        if m := re.search(r"\bBaumaßnahme:\s*(.{10,200}?)\s+–\s", text):
            return m.group(1)
        anfaenge = [m.start() for m in _LISTEN_ANFANG.finditer(text)]
        if anfaenge and anfaenge[-1] >= 60:  # mehrere Einträge in einer Zeile: der letzte gehört zum Dokument
            text = text[anfaenge[-1]:]
            return text if len(text) <= GRENZE else _gegenstand(text)
        return _gegenstand(text)
    if quelle == "had":
        kurz = _gegenstand(text)
        # Projekttext ohne Gegenstand (Museum für Sepulkralkultur): die sprechende Vergabenummer unterscheidet
        if re.match(r"(?:Das|Der|Die) ", kurz) and referenznummer and re.search(r"[A-Za-zÄÖÜäöüß]{6,}", referenznummer):
            kurz = f"{kurz} ({referenznummer})"
        return kurz
    return titel


def kuerzen(modell: Bekanntmachung) -> Bekanntmachung:
    kurz = kurzer_titel(modell.quelle, modell.titel, modell.kurzbeschreibung, modell.referenznummer)
    if kurz == modell.titel:
        return modell
    neu = {"titel": kurz} | ({} if modell.kurzbeschreibung else {"kurzbeschreibung": modell.titel})
    return Bekanntmachung.model_validate(modell.model_dump(mode="json") | neu)
