"""Gemeinsame Bausteine der HTML-Adapter (Phase 8, Welle 1).

* ``ListenAdapter``: Grundgerüst für Plattformen mit Trefferliste (neueste zuerst) und Detailseite.
  ``list`` blättert die Liste und bietet jede noch nicht gesehene Bekanntmachung als eigenen
  Auftrag an (Schlüssel = Quell-ID). Inkrementell endet das Blättern an der ersten Seite ohne
  neue Einträge; ``--full`` blättert bis zum Ende (historischer Vollimport, so weit die
  Plattform ihn öffentlich anbietet). Bereits gesehene Quell-IDs werden nicht erneut geladen:
  Die Detailseiten der HTML-Plattformen tragen sitzungs- oder zeitabhängige Bestandteile
  (Wicket-Zähler, Tokens, Systemzeit), ein erneuter Abruf würde jede Seite als „geändert“
  melden. Änderungen bestehender Bekanntmachungen erkennt der HTML-Weg deshalb nicht; sie
  laufen über den Datenservice (Welle 0), soweit die Plattform dorthin liefert.
* Text-, Datums-, CPV- und Verfahrens-Hilfen für deutsche Bekanntmachungsseiten.
* ``bekanntmachung``: baut das Modell, verwirft leere Werte und ungültige Teilwerte
  (z. B. eine E-Mail-Adresse ohne @), damit ein Formfehler der Quelle nicht den ganzen
  Datensatz kostet; Kernfelder bleiben Pflicht.
"""

from __future__ import annotations

import html as html_modul
import re
from collections.abc import Callable, Iterable, Iterator
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
from typing import Any
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo

import lxml.html

from ausschreibungen.config import PlattformKonfiguration
from ausschreibungen.crawler import begleit
from ausschreibungen.crawler.basis import Auftrag, Modus, Rohdatei
from ausschreibungen.crawler.http import Abrufer
from ausschreibungen.crawler.status import Status
from ausschreibungen.model.eforms import auftragsart_aus_cpv, inhalts_hash
from ausschreibungen.model.schema import CPV_ABTEILUNGEN, EMAIL_MUSTER, Adresse, Bekanntmachung, Kontakt

BERLIN = ZoneInfo("Europe/Berlin")
LEERRAUM = re.compile(r"\s+")
DATUM = re.compile(r"(?<!\d)(\d{1,2})\.(\d{1,2})\.(\d{4}|\d{2})(?!\d)")
UHRZEIT = re.compile(r"(?<!\d)(\d{1,2}):(\d{2})(?!\d)")
CPV = re.compile(r"(?<![\d.])(\d{8})(?:\s*-\s*\d)?(?![\d.])")
PLZ_ORT = re.compile(r"^(?:D-)?(\d{5})\s+(.+)$")
BLOCK = ("p", "div", "li", "tr", "h1", "h2", "h3", "h4", "h5", "h6", "table", "ul")

# Amtlicher Gemeindeschlüssel, Länderteil (01 bis 16) → Bundesland
AGS_LAND: dict[str, str] = {
    "01": "SH", "02": "HH", "03": "NI", "04": "HB", "05": "NW", "06": "HE", "07": "RP", "08": "BW",
    "09": "BY", "10": "SL", "11": "BE", "12": "BB", "13": "MV", "14": "SN", "15": "ST", "16": "TH",
}


# --- Text ---------------------------------------------------------------------------------------


def dokument(rohdaten: bytes) -> lxml.html.HtmlElement:
    """HTML-Dokument aus Bytes; UTF-8, ersatzweise Windows-1252 (cosinex liefert ISO-8859-1)."""
    try:
        text = rohdaten.decode("utf-8")
    except UnicodeDecodeError:
        text = rohdaten.decode("cp1252", errors="replace")
    text = re.sub(r"^<\?xml[^>]*\?>", "", text.lstrip("﻿"))
    return lxml.html.fromstring(text)


def volltext(bereich: Any, entfernen: Iterable[str] = (), ohne_zeilen: Iterable[str] = (), hauptbereich: bool = False) -> str | None:
    """Volltext der Bekanntmachung aus einem Seitenbereich (``text.text_aus_html``).

    ``bereich`` ist das Element mit dem Bekanntmachungstext (oder das ganze Dokument mit
    ``hauptbereich=True``, dann sucht ``text_aus_html`` den Hauptbereich selbst). ``entfernen``:
    XPath-Ausdrücke für Bedienelemente im Bereich (Schaltflächen, Countdown, Werbekästen), die nicht
    zur Bekanntmachung gehören; ``ohne_zeilen``: ganze Textzeilen, die als Bedienhinweis wegfallen.
    Das Dokument des Aufrufers bleibt unverändert."""
    if bereich is None:
        return None
    from copy import deepcopy

    from ausschreibungen.importer.text import text_aus_html

    kopie = deepcopy(bereich)
    for xpath in entfernen:
        for element in kopie.xpath(xpath):
            if element.getparent() is not None:
                element.drop_tree()
    emails_entschluesseln(kopie)
    ergebnis = text_aus_html(lxml.html.tostring(kopie, encoding="unicode"), hauptbereich=hauptbereich)
    weg = frozenset(ohne_zeilen)
    if weg:
        ergebnis = re.sub(r"\n{3,}", "\n\n", "\n".join(z for z in ergebnis.split("\n") if z not in weg)).strip()
    return ergebnis or None


# Volltext-Stichprobe 10.12.2026: Bedienreste am Anfang und Ende des Seitentexts der Kommunalseiten (Linkliste Hürup „Start …
# zurück“, NOLIS „Inhaltsbereich | Sie sind hier: …“, Hagen a.T.W. „… leer“, Glinde „Website vorlesen … Alle Ausschreibungen und
# Vergaben“, Flensburg/Springe „zurück“, Textblöcke mit angeschnittenem HTML „<div class=…“). Nur ganze Zeilen, nur an den Rändern.
BEDIEN_KOPF = re.compile(
    r"(?:inhaltsbereich|hauptbereich|hauptinhalt|start|startseite|website vorlesen|seite vorlesen|vorlesen|navigation|toggle navigation"
    r"|navigation toggle navigation|sie sind hier:?|sie sind hier:\s.{0,160}|direkt zum inhalt|zum inhalt springen|inhalt)", re.I)
BEDIEN_FUSS = re.compile(
    r"(?:zurück|zurück zur (?:übersicht|liste|startseite|vorherigen seite)|zur übersicht|seite zurück|nach oben|zum seitenanfang|seite drucken"
    r"|drucken|teilen(?: teilen)*(?: mail)?|seite teilen|leer|weitere informationen|alle ausschreibungen(?: (?:&|und) vergaben)?"
    r"|seite zurück\s*nach oben\s*seite drucken|-->)", re.I)
# angeschnittenes HTML als ganze Zeile (Blockgrenzen der Textblöcke: „role="listitem" data-id="…">“, „<div class="…"“, „<!--“)
HTML_REST = re.compile(r"<!--.*|-->|<[A-Za-z/][^<>]*|[^<>]*?(?:[\w:-]+=(?:\"[^\"]*\"|'[^']*')\s*)+/?>")
# Rücklink, nach dem nur noch Seitenrahmen folgt (Unstrut-Hainich-Kreis „Zurück | Landkreis | Bürgerservice | Leben …“,
# Amt Hürup „zurück | Kontakt Amt Hürup | Schulstr. 1 …“, Hessisch Oldendorf „zurück | Rathaus & Politik | …“)
RUECKLINK = re.compile(r"(?:zurück|zurück zur (?:übersicht|liste|startseite)|seite zurück|zur übersicht)", re.I)
INHALT_NACH_RUECKLINK = re.compile(r"\d{1,2}\.\d{1,2}\.\d{2,4}|auftragnehmer|beauftragt|frist|zuschlag|€|\bEUR\b|\blos\s*\d", re.I)


def ohne_bedienraender(zeilen: list[str]) -> list[str]:
    """Zeilen ohne reine Bedienzeilen am Anfang (``BEDIEN_KOPF``) und Ende (``BEDIEN_FUSS``, ``HTML_REST``); steht in den letzten
    40 Zeilen ein Rücklink und folgen ihm nur kurze Zeilen ohne Datum, Frist, Auftragnehmer oder Betrag, endet der Text davor.
    Rostock „Navigation Toggle navigation“ (Meldung aus dem Altsystem ohne Text) wird leer."""
    zeilen = [z for z in zeilen if not HTML_REST.fullmatch(z.strip())]
    anfang, ende = 0, len(zeilen)
    while anfang < ende and BEDIEN_KOPF.fullmatch(zeilen[anfang].strip()):
        anfang += 1
    for i in range(ende - 1, max(anfang, ende - 40) - 1, -1):
        if RUECKLINK.fullmatch(zeilen[i].strip()):
            rest = zeilen[i + 1:ende]
            if all(len(z) <= 80 and not INHALT_NACH_RUECKLINK.search(z) for z in rest):
                ende = i
            break
    while ende > anfang and BEDIEN_FUSS.fullmatch(zeilen[ende - 1].strip()):
        ende -= 1
    return zeilen[anfang:ende]


def cf_email(hexwert: str) -> str | None:
    """Cloudflare-E-Mail-Schutz (``data-cfemail``): erstes Byte ist der Schlüssel, die übrigen XOR damit."""
    try:
        schluessel = int(hexwert[:2], 16)
        return "".join(chr(int(hexwert[i:i + 2], 16) ^ schluessel) for i in range(2, len(hexwert), 2)) or None
    except ValueError:
        return None


def emails_entschluesseln(el: Any) -> None:
    """Cloudflare-geschützte Adressen im Element lesbar machen (statt „[email protected]“; Volltext-Stichprobe
    08.12.2026, evergabe-mv; zuerst bei den vergabe24-Whitelabel-Seiten)."""
    for knoten in el.xpath(".//*[@data-cfemail]"):
        adresse = cf_email(knoten.get("data-cfemail") or "")
        for kind in list(knoten):
            knoten.remove(kind)
        knoten.text = adresse or ""


def norm(wert: str | None) -> str | None:
    if wert is None:
        return None
    wert = LEERRAUM.sub(" ", wert.replace("\xa0", " ")).strip()
    return wert or None


def text(element: Any) -> str | None:
    """Sichtbarer Text eines Elements, Leerraum normalisiert; ``<br>`` wird zum Leerzeichen."""
    if element is None:
        return None
    if isinstance(element, str):
        return norm(element)
    return norm(" ".join(element.itertext()))


def zeilen(element: Any) -> list[str]:
    """Text eines Elements zeilenweise (Trenner ``<br>``, Absätze, Listenpunkte)."""
    if element is None:
        return []
    teile: list[str] = []
    aktuell: list[str] = []

    def umbruch() -> None:
        zeile = norm("".join(aktuell))
        if zeile:
            teile.append(zeile)
        aktuell.clear()

    def laufen(el: Any) -> None:
        if not isinstance(el.tag, str):  # Kommentar
            if el.tail:
                aktuell.append(el.tail)
            return
        if el.tag in BLOCK or el.tag == "br":
            if el is not element:
                umbruch()
        if el.tag in ("script", "style"):
            if el.tail and el is not element:
                aktuell.append(el.tail)
            return
        if el.text:
            aktuell.append(el.text)
        for kind in el:
            laufen(kind)
        if el.tag in BLOCK and el is not element:
            umbruch()
        if el.tail and el is not element:
            aktuell.append(el.tail)

    laufen(element)
    umbruch()
    return teile


def erstes(knoten: Any, xpath: str) -> Any:
    treffer = knoten.xpath(xpath)
    return treffer[0] if treffer else None


# --- Datum und Zeit -----------------------------------------------------------------------------


def _jahr(wert: str) -> int:
    jahr = int(wert)
    return jahr + 2000 if jahr < 100 else jahr


def datum_de(wert: str | None) -> date | None:
    """Erstes deutsches Datum (TT.MM.JJJJ oder TT.MM.JJ) im Text."""
    if not wert:
        return None
    m = DATUM.search(wert)
    if not m:
        return None
    try:
        return date(_jahr(m.group(3)), int(m.group(2)), int(m.group(1)))
    except ValueError:
        return None


def zeitpunkt_de(wert: str | None, uhrzeit: str | None = None) -> datetime | None:
    """Datum mit Uhrzeit (aus demselben Text oder ``uhrzeit``) in Europe/Berlin; ohne Uhrzeit 00:00."""
    if not wert:
        return None
    m = DATUM.search(wert)
    if not m:
        return None
    rest = wert[m.end():] + " " + (uhrzeit or "")
    z = UHRZEIT.search(rest)
    stunde, minute = (int(z.group(1)), int(z.group(2))) if z else (0, 0)
    try:
        tag = date(_jahr(m.group(3)), int(m.group(2)), int(m.group(1)))
        if (stunde, minute) == (24, 0):  # „24:00 Uhr“ = Ende des Tages = 00:00 des Folgetags
            return datetime.combine(tag + timedelta(days=1), datetime.min.time(), tzinfo=BERLIN)
        return datetime(tag.year, tag.month, tag.day, stunde, minute, tzinfo=BERLIN)
    except ValueError:
        return None


def iso_zeitpunkt(wert: str | None) -> datetime | None:
    """ISO-Zeitpunkt ohne Zone (``2026-10-13T18:00:00``) als Europe/Berlin."""
    if not wert:
        return None
    try:
        zp = datetime.fromisoformat(wert)
    except ValueError:
        return None
    return zp if zp.tzinfo else zp.replace(tzinfo=BERLIN)


def heute_berlin() -> date:
    return datetime.now(BERLIN).date()


# --- Fachliche Zuordnungen ----------------------------------------------------------------------


def cpv_codes(*texte: str | None) -> list[str]:
    """Achtstellige CPV-Codes in Reihenfolge, ohne Prüfziffer, nur gültige CPV-2008-Abteilungen."""
    gefunden: dict[str, None] = {}
    for t in texte:
        for m in CPV.finditer(t or ""):
            code = m.group(1)
            if code[:2] in CPV_ABTEILUNGEN:
                gefunden.setdefault(code, None)
    return list(gefunden)


def vergabeordnung(*texte: str | None) -> str | None:
    t = " ".join(x for x in texte if x)
    if not t:
        return None
    if re.search(r"VOB\s*/?\s*A?[\s-]*EU|VOB/A \(EU\)", t, re.I):
        return "VOB/A-EU"
    for muster, wert in (
        (r"\bKonzVgV\b|\bKON\b", "KonzVgV"),
        (r"\bVSVgV\b", "VSVgV"),
        (r"\bSektVO\b|\bSVO\b", "SektVO"),
        (r"\bUVgO\b|\bUVO\b", "UVgO"),
        (r"\bVgV\b|\bVGV\b|\bVOF\b", "VgV"),
        (r"\bVOB\b", "VOB/A"),
        (r"\bVOL\b", "VOL/A"),
        (r"[Ss]onstige|\bOVO\b|ohne Vergabeordnung", "sonstige"),
    ):
        if re.search(muster, t):
            return wert
    return None


def verfahrensart_eforms(wert: str | None) -> str | None:
    """Grobe Zuordnung der deutschen Verfahrensbezeichnung zum eForms-Code (nur eindeutige Fälle)."""
    if not wert:
        return None
    t = wert.lower()
    if "wettbewerbsoffen" in t:  # § 50 UVgO (29.11.2026): unter der Schwelle, kein eForms-Code
        return None
    if "innovationspartnerschaft" in t:
        return "innovation"
    if "wettbewerblicher dialog" in t:
        return "comp-dial"
    if "ohne teilnahmewettbewerb" in t or "freihändig" in t:
        return "neg-wo-call"
    if "verhandlungsverfahren" in t or "verhandlungsvergabe" in t:
        return "neg-w-call" if "mit teilnahmewettbewerb" in t or "teil 1" in t else None
    if "nichtoffen" in t or "nicht offen" in t or ("beschränkte ausschreibung" in t and "mit teilnahmewettbewerb" in t):
        return "restricted"
    if "offenes verfahren" in t or "öffentliche ausschreibung" in t:
        return "open"
    return None


def auftragsart(wert: str | None, cpv: list[str] | None = None) -> str:
    t = (wert or "").lower()
    if "bau" in t or "vob" in t:
        return "bauleistung"
    if "liefer" in t and "dienst" not in t:
        return "lieferung"
    if "dienst" in t and "liefer" not in t:
        return "dienstleistung"
    if cpv:
        return auftragsart_aus_cpv(cpv[0])
    return "unbekannt"


def ja_nein(wert: str | None) -> bool | None:
    t = (wert or "").strip().lower()
    if t.startswith(("ja", "zugelassen")):
        return True
    if t.startswith(("nein", "nicht zugelassen", "keine")):
        return False
    return None


def adresse_aus_zeilen(teile: Iterable[str], land: str | None = "DE") -> Adresse | None:
    """Anschrift aus Zeilen wie ``Name / Straße / 12345 Ort``: Straße ist die Zeile vor PLZ und Ort."""
    teile = [t for t in teile if t]
    for i, zeile in enumerate(teile):
        m = PLZ_ORT.match(zeile)
        if m:
            strasse = teile[i - 1] if i >= 1 and not PLZ_ORT.match(teile[i - 1]) and re.search(r"\d|str|weg|platz|allee|ring|postfach", teile[i - 1], re.I) else None
            return Adresse(strasse=strasse, plz=m.group(1), ort=m.group(2).strip(), land=land)
    return None


def kontakt(name: str | None = None, telefon: str | None = None, email: str | None = None, url: str | None = None) -> Kontakt | None:
    email = (email or "").strip().removeprefix("mailto:") or None
    if email and not EMAIL_MUSTER.match(email):
        email = None
    werte = {"name": norm(name), "telefon": norm(telefon), "email": email, "url": norm(url)}
    return Kontakt(**werte) if any(werte.values()) else None


def bekanntmachung(rohdaten: bytes, **felder: Any) -> Bekanntmachung:
    """Modell aus Feldern; ``None`` und leere Listen fallen weg, Hash kommt aus der Rohdatei."""
    werte = {k: v for k, v in felder.items() if v is not None and v != [] and v != ""}
    # Volltext-Stichprobe 10.12.2026: ohne weiche Trennstriche (``text.ohne_unsichtbare``); PDF- und eForms-Texte entscheidet das
    # Modell (11.12.2026: dort können sie Bindestriche sein, ``schema.trennstriche_aufgeloest``)
    if isinstance(werte.get("volltext"), str) and werte.get("volltext_quelle") in (None, "seite"):
        from ausschreibungen.importer.text import ohne_unsichtbare

        werte["volltext"] = ohne_unsichtbare(werte["volltext"])
        if not werte["volltext"].strip():
            del werte["volltext"]
    werte["inhalts_hash"] = inhalts_hash(rohdaten)
    werte.setdefault("version", 1)
    werte.setdefault("sprache", "de")
    return Bekanntmachung(**werte)


# --- Listen-Adapter -----------------------------------------------------------------------------


@dataclass
class Eintrag:
    """Ein Treffer einer Liste. ``schluessel`` ist der Fortschrittsschlüssel (Standard: Quell-ID);
    kennt die Liste die Quell-ID noch nicht (DTVP: nur Projekt-Nummer), ist ``quell_id`` leer und
    der Detailabruf liefert sie."""

    schluessel: str
    quell_id: str | None = None
    veroeffentlicht_am: datetime | None = None
    daten: dict = field(default_factory=dict)

    def __post_init__(self) -> None:
        if self.quell_id is None and not self.daten.get("quell_id_aus_detail"):
            self.quell_id = self.schluessel


class ListenAdapter:
    """Grundgerüst: ``abschnitte()`` (z. B. Kategorien einer Plattform), je Abschnitt
    ``seiten(abschnitt, modus, seit)`` mit Listen-Seiten (neueste zuerst), ``detail(eintrag)`` lädt
    die Rohdatei und liefert ``(inhalt, url, quell_id)``; ``parse`` ist die reine Funktion."""

    kennung: str = ""
    datei_endung = "html"
    # Listen neueste zuerst: der inkrementelle Lauf hört je Abschnitt an der ersten Seite ohne Neues
    # bzw. an der ersten Seite, die nur ältere Einträge als ``seit`` hat, auf. Plattformen, deren
    # Liste nicht nach Veröffentlichung sortiert ist (vergabe-niedersachsen, Befund 11.11.2026),
    # setzen False und lesen jede Listenseite (Details nur für Unbekanntes).
    liste_sortiert = True

    def __init__(self, konfiguration: PlattformKonfiguration, abrufer: Abrufer) -> None:
        self.konfiguration = konfiguration
        self.abrufer = abrufer
        self.begleit_fehler: list[str] = []  # Bekanntmachungs-PDFs, die beim Abruf scheiterten (Nachladen holt sie)

    # Spiegel (12.11.2026, ``config.spiegelgruppe``): Plattformen mit demselben Bestand. Was dort schon geladen
    # ist, wird nicht abgerufen, sondern als Fundstelle vermerkt; je Instanz gesetzt von ``crawl``.
    spiegel_gruppe: tuple[str, ...] = ()
    fundstellen_neu = 0
    fundstellen_gesehen = 0
    # Zeitbudget des Laufs (je Instanz gesetzt von ``lauf_ausfuehren``): die Liste hört nach der laufenden Seite
    # auf. Wichtig für Spiegel, deren Listen fast nur Bekanntes enthalten und deshalb kaum Aufträge liefern.
    frist_erreicht: Callable[[], bool] = staticmethod(lambda: False)
    # Abschnitte als eigene Stellen (16.11.2026, Befund Baden-Baden HTTP 503): Bei Adaptern für viele Auftritte
    # (Kommunal-CMS) ist jeder Abschnitt die Liste einer anderen Stelle. Scheitert eine Liste (Abruf, Umbau der
    # Seite), endet nur dieser Abschnitt; ``list`` vermerkt den Fehler in ``abschnitt_fehler`` und macht mit dem
    # nächsten weiter. ``lauf_ausfuehren`` wertet das aus. Ohne diese Einstellung beendet der Fehler den Lauf.
    abschnitte_einzeln = False
    abschnitt_fehler: list[str] = []  # je Lauf neu gesetzt von ``list``
    # 02.12.2026 (Wächter, Befund Güstrow): Abschnitte, die ohne Fehler keinen Eintrag liefern, früher aber welche hatten (Umbau der
    # Seite, neue Dateinamen, Wartungsseite). Je Lauf neu gesetzt; ``lauf_ausfuehren`` meldet sie und schreibt die Warnung
    listen_waechter = False  # Adapter vieler Stellen (Kommunal-Bausteine) setzen True
    leere_listen: list[str] = []
    abschnitte_gelesen = 0  # begonnene Abschnitte des Laufs
    frist_abbruch = False  # die Liste endete am Zeitbudget (je Lauf neu gesetzt von ``list``)

    # Plattformspezifisch
    def abschnitte(self) -> Iterable[str | None]:
        return [None]

    def seiten(self, abschnitt: str | None, modus: Modus, seit: date | None) -> Iterator[list[Eintrag]]:  # pragma: no cover - abstrakt
        raise NotImplementedError

    def detail(self, eintrag: Eintrag) -> tuple[bytes, str, str]:  # pragma: no cover - abstrakt
        raise NotImplementedError

    def dateiname(self, quell_id: str) -> str:
        return f"{begleit.sicher(quell_id)}.{self.datei_endung}"

    # Begleitdateien (Bekanntmachungs-PDF, ``begleit.py``)
    def begleitdateien(self, inhalt: bytes, quell_id: str) -> list[bytes]:
        """Bekanntmachungs-PDFs zur gerade geladenen Detailseite ``inhalt``, in der Reihenfolge der
        Plattform; Standard: keine. Wirft bei einem gescheiterten Abruf."""
        return []

    def begleitdateien_nachladen(self, rohdatei: bytes, quell_id: str) -> list[bytes]:
        """Wie ``begleitdateien``, aber für eine schon gespeicherte Rohdatei (Nachladen für den
        Bestand). Plattformen mit befristeten Download-Links laden dafür die Detailseite neu."""
        return self.begleitdateien(rohdatei, quell_id)

    def _begleit_rohdateien(self, inhalt: bytes, quell_id: str, tag: date, veroeffentlicht: datetime | None, url: str) -> list[Rohdatei]:
        try:
            pdfs = self.begleitdateien(inhalt, quell_id)
        except Exception as fehler:  # noqa: BLE001 - die Bekanntmachung zählt, das PDF holt das Nachladen
            self.begleit_fehler.append(f"{quell_id}: {type(fehler).__name__}: {str(fehler)[:200]}")
            return []
        return [
            Rohdatei(quell_id=begleit.status_id(quell_id, nr), version=1, inhalt=pdf, dateiname=begleit.dateiname(quell_id, nr), quell_url=url, tag=tag, veroeffentlicht_am=veroeffentlicht, begleitdatei=True)
            for nr, pdf in enumerate(pdfs, start=1)
        ]

    # 29.11.2026: Adressen, in denen ein Teil wechselt, obwohl die Datei dieselbe ist (dvv-Mastertemplates ``params_E<Zahl>``:
    # Bötzingen 27.11., Göppingen 28.11., jeder Wechsel legte alle Einträge neu an). Adapter liefern hier den festen Teil; ein
    # Eintrag, dessen fester Teil schon bekannt ist, wird nicht neu geladen. Die Quell-IDs bleiben, wie sie zuerst gesehen wurden.
    def fester_schluessel(self, schluessel: str) -> str:
        return schluessel

    # Gemeinsam
    def list(self, status: Status, modus: Modus, seit: date | None = None) -> Iterator[Auftrag]:
        angeboten: set[str] = set()
        fertig = status.fertige_schluessel(self.kennung)
        bekannt_fest = {f for s in {*fertig, *status.quell_ids((self.kennung,))} if (f := self.fester_schluessel(s)) != s}
        anderswo = status.quell_ids(self.spiegel_gruppe) if self.spiegel_gruppe else {}  # Quell-ID → Plattform der Spiegelgruppe
        vermerkt = status.fundstellen_ids(self.kennung) if self.spiegel_gruppe else set()
        self.abschnitt_fehler = []
        self.abschnitte_gelesen = 0
        self.frist_abbruch = False
        self.leere_listen = []
        for abschnitt in self.abschnitte():
            self.abschnitte_gelesen += 1  # begonnen; gescheiterte stehen zusätzlich in abschnitt_fehler
            seiten = self.seiten(abschnitt, modus, seit)
            gelistet, gescheitert = 0, False
            while True:
                try:
                    seite = next(seiten)
                except StopIteration:
                    break
                except Exception as fehler:
                    if not self.abschnitte_einzeln:
                        raise
                    self.abschnitt_fehler.append(f"{abschnitt}: {type(fehler).__name__}: {str(fehler)[:300]}")
                    gescheitert = True
                    break
                gelistet += len(seite)
                neu = 0
                alle_aelter = bool(seite) and seit is not None
                fundstellen: list[tuple[str, str, str | None, datetime | None]] = []
                auftraege: list[Auftrag] = []
                for eintrag in seite:
                    if seit is not None and eintrag.veroeffentlicht_am is not None and eintrag.veroeffentlicht_am.astimezone(BERLIN).date() < seit:
                        continue
                    alle_aelter = False
                    if eintrag.quell_id and eintrag.quell_id in anderswo and status.gesehen(self.kennung, eintrag.quell_id, 1) is None:
                        # Spiegel: schon unter einer anderen Plattform geladen → nur Fundstelle; noch nicht
                        # vermerkte zählen für den inkrementellen Abbruch wie neue Einträge
                        fundstellen.append((eintrag.quell_id, anderswo[eintrag.quell_id], eintrag.daten.get("titel"), eintrag.veroeffentlicht_am))
                        if eintrag.quell_id not in vermerkt:
                            vermerkt.add(eintrag.quell_id)
                            neu += 1
                        continue
                    if eintrag.schluessel in angeboten or eintrag.schluessel in fertig:
                        continue
                    fest = self.fester_schluessel(eintrag.schluessel)
                    if fest != eintrag.schluessel:
                        if fest in bekannt_fest:
                            continue
                        bekannt_fest.add(fest)
                    if eintrag.quell_id and status.gesehen(self.kennung, eintrag.quell_id, 1) is not None:
                        continue
                    angeboten.add(eintrag.schluessel)
                    neu += 1
                    tag = eintrag.veroeffentlicht_am.astimezone(BERLIN).date().isoformat() if eintrag.veroeffentlicht_am else ""
                    daten = {
                        "quell_id": eintrag.quell_id,
                        "veroeffentlicht_am": eintrag.veroeffentlicht_am.isoformat() if eintrag.veroeffentlicht_am else None,
                        **eintrag.daten,
                    }
                    auftraege.append(Auftrag(schluessel=eintrag.schluessel, beschreibung=" ".join(x for x in (abschnitt or "", tag) if x), daten=daten))
                # Fundstellen vor den Aufträgen speichern: endet der Lauf in einem Auftrag (Limit, Zeitbudget),
                # sind sie trotzdem vermerkt
                if fundstellen:
                    self.fundstellen_gesehen += len(fundstellen)
                    self.fundstellen_neu += status.fundstellen_merken(self.kennung, fundstellen)
                yield from auftraege
                if self.frist_erreicht():
                    # 27.11.2026: vermerkt, damit der Lauf als abgebrochen gilt, auch wenn danach kein Abschnitt mehr
                    # kommt (service-bund liest beide Listen in einem Abschnitt)
                    self.frist_abbruch = True
                    return
                if not self.liste_sortiert:
                    continue
                if alle_aelter:
                    break
                if modus == "incremental" and neu == 0 and seite:
                    break
            if self.listen_waechter and abschnitt and not gescheitert and (hinweis := status.liste_merken(self.kennung, abschnitt, gelistet)):
                self.leere_listen.append(f"{abschnitt}: {hinweis}")

    def fetch(self, auftrag: Auftrag) -> list[Rohdatei]:
        daten = dict(auftrag.daten)
        veroeffentlicht = datetime.fromisoformat(daten.pop("veroeffentlicht_am")) if daten.get("veroeffentlicht_am") else None
        eintrag = Eintrag(schluessel=auftrag.schluessel, quell_id=daten.pop("quell_id", None), veroeffentlicht_am=veroeffentlicht, daten=daten)
        inhalt, url, quell_id = self.detail(eintrag)
        tag = veroeffentlicht.astimezone(BERLIN).date() if veroeffentlicht else heute_berlin()
        haupt = Rohdatei(quell_id=quell_id, version=1, inhalt=inhalt, dateiname=self.dateiname(quell_id), quell_url=url, tag=tag, veroeffentlicht_am=veroeffentlicht)
        return [haupt, *self._begleit_rohdateien(inhalt, quell_id, tag, veroeffentlicht, url)]


HINWEIS_LINK = re.compile(rb'<a\b[^>]*href="([^"]+[?&]vs=1)"[^>]*>\s*(?:<[^>]+>\s*)*Zur aufgerufenen Seite', re.I)


def hinweisseite_ziel(antwort: Any) -> str | None:
    """Adresse hinter einer zeitweisen Hinweisseite der NOLIS-Websites („Kreishaus geschlossen“, Adventsmarkt): Die Seite leitet
    auf ``/?ruri=<Pfad>`` und bietet dort den Link „Zur aufgerufenen Seite »“ (dieselbe Adresse mit ``?vs=1``). Freigabe des
    Nutzers 29.11.2026, seit 02.12.2026 für alle Hinweisseiten; nur dieser Link, nur auf demselben Host. Kein CAPTCHA, keine
    Bot-Prüfung, kein Login. None, wenn es keine Hinweisseite ist."""
    if "ruri=" not in urlsplit(str(antwort.url)).query:
        return None
    m = HINWEIS_LINK.search(antwort.content)
    if not m:
        return None
    ziel = html_modul.unescape(m.group(1).decode("utf-8", "replace"))
    return ziel if urlsplit(ziel).netloc == urlsplit(str(antwort.url)).netloc else None


def ohne_hinweisseite(holen: Callable[[str], Any], url: str) -> Any:
    """Antwort auf ``url``; steht eine Hinweisseite davor, die Seite dahinter (ein Abruf mehr). Bis 18.12.2026 nur für einzeln
    eingetragene Stellen; in der Weihnachtszeit schalten viele Kommunen eine davor (Befund 19.12.2026: Kirchlinteln und Gleichen
    ergaben „0 Einträge“, zuletzt 28 und 15)."""
    antwort = holen(url)
    ziel = hinweisseite_ziel(antwort)
    return holen(ziel) if ziel else antwort


def antwort_pruefen(antwort: Any, was: str) -> None:
    if antwort.status_code != 200 or not antwort.content:
        raise RuntimeError(f"{was}: HTTP {antwort.status_code} für {antwort.url}")


WARTUNG = re.compile(r"vor(?:ü|&uuml;)bergehend nicht (?:erreichbar|verf(?:ü|&uuml;)gbar)|derzeit (?:gewartet|im Wartungsmodus)|Wartungsarbeiten durchgef(?:ü|&uuml;)hrt", re.I)


def wartung_pruefen(antwort: Any, was: str) -> None:
    """02.12.2026 (Amt Züssow): die Seite meldet mit HTTP 200, sie sei vorübergehend nicht erreichbar – kein leerer Bestand. Nur kurze
    Seiten: dieselben Worte stehen auf gewöhnlichen Seiten auch in Meldungen."""
    text = re.sub(r"(?is)<(script|style)\b.*?</\1>|<[^>]+>", " ", antwort.content.decode("utf-8", "replace"))
    if len(text.split()) < 400 and WARTUNG.search(text):
        raise RuntimeError(f"{was}: vorübergehend nicht erreichbar (HTTP 200)")


def jetzt_utc() -> datetime:
    return datetime.now(timezone.utc)
