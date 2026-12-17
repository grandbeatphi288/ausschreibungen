"""Vergabeseiten von Kommunen auf dem CMS GeoCMS (brain-SCC), Welle 9i (16.11.2026): ``kommunal-geocms``.

Befund 16.11.2026 (Generator-Abgleich des Kommunal-Scans, ``scan_results.jsonl``): 54 Einheiten melden GeoCMS, 45
davon in Sachsen-Anhalt. Ein Vergabemodul hat GeoCMS nicht; die Stellen bauen ihre Seiten aus zwei allgemeinen
Bausteinen, die der Adapter je Liste kennt (``Liste.baustein``):

* **Artikel** (Modul ``gcarticle``, je Artikel ein Element mit der Klasse ``subkey-article-90``):
  ``karten`` — Liste aus Karten mit Titel, Untertitel, Datum und Link auf eine Detailseite (Landkreis Harz,
  Landkreis Nordwestmecklenburg, Königswinter, Gerstungen, Lützen); die Detailseite trägt den Artikel in
  ``.singleview`` und das Bekanntmachungs-PDF im Artikel oder in einem Dateibaustein „Downloads“ daneben.
  ``aufklapp`` — Artikel als Akkordeon ohne Detailseite (Landkreis Jerichower Land): Titel nennt Verfahrensart und
  Aktenzeichen, der Text beschriftete Angaben (Auftraggeber, Verfahrensart, Art der Leistung, Ort der Ausführung),
  dazu PDF und Link auf evergabe-online.
* **Dateiliste** (Modul ``gcmedialist`` im Hauptbereich): ``dateien`` — je Bekanntmachung eine Datei mit Titel und
  meist Datum, als Tabelle (``tr#sort_<id>``: Landkreis Rostock, Leuna, Bernburg) oder als Linkliste
  (``a.list-group-item``: Landkreis Anhalt-Bitterfeld). Das PDF ist Begleitdatei und damit Volltext und Leistungstext.
  Neuere Vorlage (Modul ``portal-medialist``, Leuna seit 20.11.2026): Ordner als Akkordeon (Überschrift
  ``portal-medialist-heading`` je Rubrik, bei Leuna nach Verfahrensart), je Datei ein ``li.list-group-item`` mit Titel
  und Download-Link, ohne Datum. Die Rubrik kommt als ``rubrik.html`` in die Rohdatei; eine eindeutige Rubrik
  („Beschränkte Ausschreibungen“, „öffentl. Ausschreibungen“) wird Verfahrensart, eine gemischte („freihändige
  Vergaben/Verhandlungsvergaben“) nicht. Beim Umbau bekamen die Dateien neue Nummern (``88743,1201`` →
  ``91081,42``); die Quell-IDs der sechs früheren Einträge ändern sich damit, Referenznummer und Auftraggeber
  verbinden alte und neue Zeile in derselben Gruppe.

Welle 15.12.2026 (Befund 14.12.2026: drei Kommunen mit GeoCMS, deren Vergabeseiten im Browser Einträge zeigen, die keine der
drei Vorlagen trifft) – zwei weitere Bausteine:

* **Artikel in der Einzelansicht** (``artikel``, Gemeinde Weischlitz): Die Vergabeseite zeigt die Artikel selbst (``.singleview``
  ohne Akkordeon, kein ``data-toggle``), Titel ``h1.title``, Untertitel ``h2.subtitle`` („Frist für den Eingang der Angebote:
  12.06.2026 / 10.00 Uhr“), das PDF als Dateibaustein im Artikel. Quell-ID wie bei Aufklapp-Artikeln
  ``<host><Pfad der Liste>#artikel-<Artikelnummer>``; nur Artikel im ``<main>`` zählen.
* **Freitext-Tabelle** (``tabelle``, Verbandsgemeinde Vorharz): Modul ``pagecontent`` im Hauptbereich mit einer Tabelle aus dem
  Seiteneditor; je Vergabe ein Block beschrifteter Zeilen ab „Maßnahme/Auftrag:“ (Ort, Geschäftszeichen, Ausschreibung,
  Bekanntmachung, Submissionstermin, Ablauf Bindefrist, E-Vergabe des Bundes, Auftrag erteilt am/an), die Vergabestelle
  (Verbandsgemeinde oder Mitgliedsgemeinde) in der ersten Spalte über alle Zeilen; Leerzeilen trennen die Blöcke. Quell-ID
  ``<host><Pfad der Liste>#vergabe-<Geschäftszeichen>`` (nur Buchstaben und Ziffern, sonst Prüfsumme der Maßnahme). Trägt die
  Stelle später „Auftrag erteilt an“ nach, wird daraus ein eigener Eintrag ``…-zuschlag`` (Vergabebekanntmachung): Die Liste
  merkt sich bekannte Schlüssel und lädt geänderte Zeilen nicht nach. „Bekanntmachung: 27.07.2026“ ist ausdrücklich das
  Veröffentlichungsdatum.

Nicht hier angebunden (15.12.2026): Saale-Orla-Kreis – „Übersicht abgeschlossener Vergaben“ ist ein Artikel mit einem Sammel-PDF
(„Veröffentlichung vergebener Aufträge UVgO 25.09.2026“, sieben Vergaben als Textblöcke ohne Tabellenraster), die Liste
„Ausschreibungen“ führt nur einen Grundstücksverkauf; Weischlitz „Bekanntgabe Vergaben“ – Sammel-PDFs je Jahr bzw. Stand (Tabelle
mit Vergabe-Nr., Maßnahme, Los, Auftragnehmer, Summe), Fall für ``kommunal-sammelpdf``.

Nicht angebunden: Seiten, die nur den Feed der Landesplattform einbetten (``tsaid_…``: Aken, Teutschenthal,
Wanzleben-Börde, Zerbst, Wethautal, Raguhn-Jeßnitz; Bestand von ``evergabe-sachsen-anhalt``), reine Verweise auf
Portale, Sammel-PDFs (Droyßiger-Zeitzer Forst) und die ältere ``gcarticle``-Vorlage von Hohenmölsen (Einträge von 2021).

Rohdatei ist ein ZIP wie bei ``kommunal-weblication``: ``seite.url`` (Listenseite; sie bestimmt Stelle und Liste),
``eintrag.html`` (Karte, Artikel, Tabellenzeile bzw. Link byte-genau aus der Listenseite) und bei Karten
``bekanntmachung.html`` (die Detailseite unverändert). Quell-ID ist ``<host><Pfad>`` der Detailseite bzw. der Datei;
bei Aufklapp-Artikeln ``<host><Pfad der Liste>#artikel-<Artikelnummer>``.

Titel: eine vorangestellte Vergabenummer der Stelle (``Stelle.nummer``: Harz „BÖ 227/26“, Bernburg „ÖA-01426-H“,
Leuna „2026-Kö-42“, Gerstungen „Nr. 01/2024“, Anhalt-Bitterfeld „Ö/UVgO/55/264-26/li“) wird Referenznummer; bei
Dateien fallen Dateiendung und Größenangabe weg, Unterstriche werden Leerzeichen (Bernburg); eine vorangestellte Art
(Rostock „Auftragsbekanntmachung - …“) bleibt wie bei den PDF-Listen von ``kommunal-weblication`` stehen.
Bekanntmachungsart: eine reine Rubrik legt sie fest (``Liste.art``), sonst Untertitel und Titel („Ergebnis der
Ausschreibung“, „Information nach Zuschlagserteilung“) und der Text wie bei ``kommunal-ceasy-bw``. Gemischte Listen
(``Liste.gefiltert``: Nordwestmecklenburg, Gerstungen) verlieren Fremdes (Ehrennadel, Förderfonds,
Grundstücksverkauf). Fehlt der Baustein einer Liste, bricht der Abruf ab (Seite umgebaut); eine leere Dateiliste
(„Keine Daten gefunden“) ist kein Fehler.

Abruf: Die Hosts in Sachsen-Anhalt liegen teils beim selben Anbieter; 16 parallele Abrufe beim Scan liefen bei 13
Hosts in Zeitüberschreitungen, einzeln nacheinander antworteten alle in unter 3 s. robots.txt (16.11.2026, alle 10
Hosts gleich): „Crawl-delay: 15“, gesperrt nur ``/admin``; Mindestabstand deshalb 15 s. Probelauf 16.11.2026: 17
Vergabeseiten, 89 Einträge, 61 PDFs (7 davon Scans ohne Textebene), ohne Fehler, 31 Minuten.
"""

from __future__ import annotations

import hashlib
import io
import re
import zipfile
from collections.abc import Iterable, Iterator
from copy import deepcopy
from dataclasses import dataclass, field
from datetime import date, datetime
from urllib.parse import urljoin, urlsplit

from ausschreibungen.crawler import begleit
from ausschreibungen.crawler import html_hilfen as h
from ausschreibungen.crawler import kommunal_ceasy as kc
from ausschreibungen.crawler import kommunal_dvv as kd
from ausschreibungen.crawler.basis import Modus
from ausschreibungen.model.schema import Bekanntmachung

KENNUNG = "kommunal-geocms"
ZIP_ZEIT = (2026, 1, 1, 0, 0, 0)
BAUSTEINE = ("karten", "aufklapp", "dateien", "artikel", "tabelle")


@dataclass(frozen=True)
class Liste:
    pfad: str
    baustein: str  # "karten", "aufklapp", "dateien", "artikel" (Einzelansicht) oder "tabelle" (Freitext-Tabelle)
    art: str | None = None  # reine Rubrik: Art fest; None = Art je Eintrag
    detail: str | None = None  # Karten: Pfadanfang der Detailseiten (Teaser anderer Rubriken fallen weg)
    gefiltert: bool = False  # gemischte Liste: Einträge ohne Beschaffung (Ehrennadel, Grundstücksverkauf) fallen weg
    auftragsart: str | None = None  # reine Rubrik „Bauausschreibungen“ (Harz)


@dataclass(frozen=True)
class Stelle:
    host: str  # ohne „www.“, Teil der Quell-ID
    name: str
    land: str
    listen: tuple[Liste, ...]
    nummer: str | None = None  # Vergabenummer am Titelanfang (erste nicht leere Gruppe)

    @property
    def basis(self) -> str:
        return f"https://www.{self.host}"


STELLEN: tuple[Stelle, ...] = (
    Stelle("kreis-hz.de", "Landkreis Harz", "ST", (
        Liste("/de/bauausschreibungen.html", "karten", detail="/de/bauausschreibungen/", auftragsart="bauleistung"),
        Liste("/de/sonstige-ausschreibungen.html", "karten", detail="/de/sonstige-ausschreibungen/"),
    ), nummer=r"((?:EU\s+)?[A-ZÄÖÜ]{2}\s+\d{2,3}/\d{2})(?=\s)"),
    Stelle("nordwestmecklenburg.de", "Landkreis Nordwestmecklenburg", "MV", (
        Liste("/de/oeffentliche_ausschreibungen.html", "karten", detail="/de/ausschreibung/", gefiltert=True),
    )),
    Stelle("koenigswinter.de", "Stadt Königswinter", "NW", (
        Liste("/de/bekanntgabe-von-vergaben.html", "karten", "vergabebekanntmachung", detail="/de/bekanntgabe-von-vergaben/"),
    )),
    Stelle("gerstungen.de", "Gemeinde Gerstungen", "TH", (
        Liste("/de/ausschreibungen.html", "karten", detail="/de/ausschreibungen-im-detail/", gefiltert=True),
        Liste("/de/auftragsvergaben.html", "karten", "vergabebekanntmachung", detail="/de/auftragsvergaben/"),
    ), nummer=r"(?:Nr\.\s*(\d{1,2}(?:/\d{4})?)|(\d{2}/\d{4}))(?=\s*[-–]|\s)"),
    Stelle("stadt-luetzen.de", "Stadt Lützen", "ST", (
        Liste("/de/vergebene-auftraege.html", "karten", "vergabebekanntmachung", detail="/de/vergebene-auftraege/"),
    )),
    Stelle("lkjl.de", "Landkreis Jerichower Land", "ST", (Liste("/de/vergaben.html", "aufklapp"),)),
    Stelle("landkreis-rostock.de", "Landkreis Rostock", "MV", (
        # 24.11.2026: Art fest, die Dateien heißen „Auftragsbekanntmachung …“, nennen aber das beauftragte Unternehmen
        Liste("/de/bekanntmachung-ueber-vergebene-auftraege.html", "dateien", "vergabebekanntmachung"),
    )),
    Stelle("leuna.de", "Stadt Leuna", "ST", (Liste("/de/vergebene-auftraege.html", "dateien", "vergabebekanntmachung"),),
           nummer=r"(\d{4}-[A-ZÄÖÜ][a-zäöü]?-\d{1,3})(?=\s)"),
    # 16.12.2026: „Offene Verfahren …“ zeigt „Keine Daten gefunden …“ (seit 04.12. leer, die 7 Dateien sind entfernt); „EU-Auftrags-
    # bekanntmachung (ex post)“ war vom 04. bis 15.12. leer und trägt seit dem 16.12. wieder eine Datei (EU_OV-02226-SO), der Baustein
    # liest sie. Keine andere Einbindung der Dateien
    Stelle("bernburg.de", "Stadt Bernburg (Saale)", "ST", (
        Liste("/de/euvorinformation-38-vergabeverordnung-vgv-12-abs-1-eu-voba.html", "dateien", "vorinformation"),
        Liste("/de/offene-verfahren-oeffentliche-ausschreibungen-nach-voba-und-uvgo.html", "dateien", "auftragsbekanntmachung"),
        Liste("/de/informationen-nach-20-abs-4-voba-und-27-uvgo-ueber-eine-beabsichtigte-beschraenkte-ausschreibung.html", "dateien", "vorinformation"),
        Liste("/de/eu-auftragsbekanntmachung-ex-post-39-vgv.html", "dateien", "vergabebekanntmachung"),
        Liste("/de/informationen-ueber-auftraege-im-wege-beschraenkter-ausschreibungen-oder-freihaendiger-vergabe.html", "dateien",
              "vergabebekanntmachung"),
    ), nummer=r"([A-ZÄÖÜ]{2,3}-\d{5}-[A-Z]{1,3})(?=[\s_-])"),
    Stelle("anhalt-bitterfeld.de", "Landkreis Anhalt-Bitterfeld", "ST", (
        Liste("/de/oeffentliche-vergaben.html", "dateien"),
        Liste("/de/informationen-nach-30-uvgo-und-nach-20-voba-copy-1761038080.html", "dateien", "vergabebekanntmachung"),
    ), nummer=r"(Ö/[A-Za-z]+/[\w/.-]+)(?=\s)"),
    # 26.11.2026 (Welle 26, zweites Paket): Gotha „Auftragsvergaben“ als Dateitabelle (Titel „Beschränkte Ausschreibung
    # VOB-BA-60/26/204“, Beschreibung = Gegenstand); die Seite blättert nur im Browser, im HTML stehen alle Zeilen
    Stelle("gotha.de", "Stadt Gotha", "TH", (Liste("/de/auftragsvergaben.html", "dateien", "vergabebekanntmachung"),)),
    # 27.11.2026 (Welle 27): Markranstädt „Öffentliche Ausschreibungen“ mit zwei Dateilisten; Dateien hat nur „Vergebene
    # Aufträge“ (Titel = Gegenstand, Dateiname „information_vergebener_auftrag.pdf“), „Information über beabsichtigte
    # beschränkte Ausschreibungen“ ist leer, die Ausschreibungen selbst laufen über evergabe.de
    Stelle("markranstaedt.de", "Stadt Markranstädt", "SN", (Liste("/de/ausschreibung.html", "dateien", "vergabebekanntmachung"),)),
    # 15.12.2026 (Befund 14.12.2026): Vorharz „Ausschreibungen und Vergaben“ als Freitext-Tabelle (zwei öffentliche Ausschreibungen
    # über evergabe-online), Weischlitz „Aktuelle Ausschreibungen der Gemeinde“ als Artikel in der Einzelansicht
    Stelle("vorharz.net", "Verbandsgemeinde Vorharz", "ST", (Liste("/de/ausschreibungen.html", "tabelle"),)),
    Stelle("weischlitz.de", "Gemeinde Weischlitz", "SN", (Liste("/de/aktuelle-ausschreibungen-der-gemeinde.html", "artikel"),)),
)
NACH_HOST = {s.host: s for s in STELLEN}

# gemischte Listen: Einträge ohne Beschaffung
FREMD = re.compile(r"ehrennadel|kleinprojektefonds|förderprogramm|\bverleihung\b|\bverkauf\b|grundstück|stellenausschreibung", re.I)
# Untertitel/Titel nach Zuschlag (Nordwestmecklenburg „Ergebnis der Ausschreibung“, Gerstungen „Information nach
# Zuschlagserteilung“, Königswinter „Information über eine Beauftragung“)
NACH_ZUSCHLAG = re.compile(
    r"\bergebnis(?:ses)?\b|zuschlagserteilung|vergebene[rn]?\s+auftr|vergebener\s+auftrag|beauftragung|beauftragten\s+unternehmen", re.I)
GROESSE = re.compile(r"\s*\(?\s*\d+(?:[.,]\d+)?\s*[KMG]B\s*\)?\s*$", re.I)
ENDUNG = re.compile(r"\.(?:pdf|docx?|xlsx?|odt)$", re.I)
AKTENZEICHEN = re.compile(r",?\s*\bAz\.?\s*:?\s*([\w/.-]*\d[\w/.-]*)\s*$")
TED_LINK = re.compile(r"TED:NOTICE:0*(\d{1,8}-\d{4})|ted\.europa\.eu/\S*?(\d{5,8}-\d{4})\b", re.I)
UNTERLAGEN = re.compile(r"evergabe|vergabe24\.de|dtvp\.de|subreport|vergabemarktplatz|vergabe\.", re.I)
DATEI_LINK = re.compile(r"/datei/(?:anzeigen|download)/", re.I)
MONATE_KURZ = {"jan": 1, "feb": 2, "mär": 3, "mrz": 3, "apr": 4, "mai": 5, "jun": 6, "jul": 7, "aug": 8, "sep": 9, "okt": 10,
               "nov": 11, "dez": 12}
DATUM_KURZ = re.compile(r"(\d{1,2})\.\s*([A-Za-zÄäÖöÜü]{3,})\.?\s+(\d{4})")


def host_kurz(url: str) -> str:
    return urlsplit(url).netloc.lower().removeprefix("www.")


def quell_id(url: str) -> str:
    teile = urlsplit(url)
    return f"{host_kurz(url)}{teile.path}" + (f"#{teile.fragment}" if teile.fragment else "")


def stelle_und_liste(seiten_url: str) -> tuple[Stelle, Liste]:
    stelle = NACH_HOST.get(host_kurz(seiten_url))
    pfad = urlsplit(seiten_url).path
    liste = next((l for l in stelle.listen if l.pfad == pfad), None) if stelle else None
    if stelle is None or liste is None:
        raise ValueError(f"{KENNUNG}: {seiten_url} ist keine angebundene Vergabeseite")
    return stelle, liste


def zerlegen(qid: str) -> tuple[Stelle, str]:
    host, _, pfad = qid.partition("/")
    if host not in NACH_HOST or not pfad:
        raise LookupError(f"{qid}: keine Quell-ID von {KENNUNG} (<host>/<Pfad>)")
    return NACH_HOST[host], "/" + pfad


# 29.11.2026 (Freigabe des Nutzers, docs/datum-belege-2026-11-29.md): Bernburgs Dateiliste nennt nur das Datum der Datei neben ihrer
# Größe, keine Veröffentlichung; auch der Ordnertag trug bisher dieses Datum
OHNE_DATUM = frozenset({"bernburg.de"})


def datum(wert: str | None) -> date | None:
    """„09. Nov 2026“ (Harz), „5. November 2026“ oder „13.11.2026“; „31.08.“ ohne Jahr ist kein Datum."""
    if not wert:
        return None
    m = DATUM_KURZ.search(wert)
    if m and m.group(2)[:3].casefold() in MONATE_KURZ:
        try:
            return date(int(m.group(3)), MONATE_KURZ[m.group(2)[:3].casefold()], int(m.group(1)))
        except ValueError:
            return None
    return h.datum_de(wert) if re.search(r"\d{1,2}\.\d{1,2}\.\d{2,4}", wert) else None


# --- Rohdatei (ZIP) -----------------------------------------------------------------------------


def buendel(seiten_url: str, eintrag: bytes, seite: bytes | None, rubrik: bytes | None = None) -> bytes:
    puffer = io.BytesIO()
    with zipfile.ZipFile(puffer, "w", zipfile.ZIP_DEFLATED) as archiv:
        teile = [("seite.url", seiten_url.encode("utf-8")), ("eintrag.html", eintrag)]
        if rubrik is not None:
            teile.append(("rubrik.html", rubrik))
        if seite is not None:
            teile.append(("bekanntmachung.html", seite))
        for name, inhalt in teile:
            info = zipfile.ZipInfo(name, date_time=ZIP_ZEIT)
            info.compress_type = zipfile.ZIP_DEFLATED
            archiv.writestr(info, inhalt)
    return puffer.getvalue()


def entbuendeln(rohdaten: bytes) -> tuple[str, bytes, bytes | None, bytes | None]:
    """(Listenseite, Element, Detailseite oder None, Rubrik-Überschrift oder None)."""
    try:
        with zipfile.ZipFile(io.BytesIO(rohdaten)) as archiv:
            namen = set(archiv.namelist())
            if not {"seite.url", "eintrag.html"} <= namen:
                raise ValueError(f"{KENNUNG}: ZIP ohne seite.url/eintrag.html")
            seite = archiv.read("bekanntmachung.html") if "bekanntmachung.html" in namen else None
            rubrik = archiv.read("rubrik.html") if "rubrik.html" in namen else None
            return archiv.read("seite.url").decode("utf-8"), archiv.read("eintrag.html"), seite, rubrik
    except zipfile.BadZipFile as fehler:
        raise ValueError(f"{KENNUNG}: Rohdatei ist kein ZIP") from fehler


# --- Listenseite (byte-genau) -------------------------------------------------------------------

_UEBERGEHEN = re.compile(rb"<script\b.*?</script\s*>|<!--.*?-->", re.I | re.S)
ARTIKEL = re.compile(rb'<(?P<tag>div|article)\b[^>]*\bclass="[^"]*\bsubkey-article-\d+\b[^"]*"[^>]*>')
DATEIMODUL = re.compile(rb'<(?P<tag>div)\b[^>]*\bclass="gc_gcmedialist\b[^"]*\bmodularea-main\b[^"]*"[^>]*>')
DATEIZEILE = re.compile(rb'<(?P<tag>tr)\b[^>]*\bid="sort_\d+,\d+"[^>]*>')
DATEILINK = re.compile(rb'<(?P<tag>a)\b(?=[^>]*\bclass="list-group-item\b)(?=[^>]*\bhref="[^"]*/datei/)[^>]*>')
KEINE_DATEN = re.compile(rb'class="alert alert-info"[^>]*>\s*Keine Daten gefunden')
# neuere Vorlage (Leuna seit 20.11.2026): Modul im <main>, Rubriken als Akkordeon-Überschriften, je Datei ein <li>
HAUPTBEREICH = re.compile(rb"<(?P<tag>main)\b[^>]*>", re.I)
PORTALMODUL = re.compile(rb'<(?P<tag>div)\b[^>]*\bclass="portal-medialist(?=[\s"])[^"]*"[^>]*>')  # nicht „portal-medialist-container“
PORTALRUBRIK = re.compile(rb'<(?P<tag>h[2-6])\b[^>]*\bclass="[^"]*\bportal-medialist-heading(?=[\s"])[^"]*"[^>]*>')
PORTALEINTRAG = re.compile(rb'<(?P<tag>li)\b[^>]*\bclass="list-group-item(?=[\s"])[^"]*"[^>]*>')
# Behälter der Artikelliste (Karten: „row … listview“ bzw. „filtergrid listview“; Aufklapp: „row singleview accordion“)
LISTENANSICHT = re.compile(rb'<div\b[^>]*\bclass="[^"]*\blistview\b')
AKKORDEON = re.compile(rb'<div\b[^>]*\bclass="[^"]*\bsingleview\s+accordion\b')
# Befund 13.12.2026 (lkjl.de seit Nachtlauf 11./12.12.): ohne Artikel steht statt des Akkordeons nur das Modul
# „btp_article … view-singleview_no_result“ mit „<h3>Keine Daten gefunden ...</h3>“ – leere Liste, kein Umbau
ARTIKEL_LEER = re.compile(rb'\bview-singleview_no_result\b[^>]*>.{0,800}?<h3>\s*Keine Daten gefunden', re.S)
# 17.12.2026: eine leere Artikelliste kommt bei lkjl.de mit HTTP 404, aber als vollständige Seite (Titel, Hauptbereich)
LEER_MIT_404 = re.compile(rb"<main\b", re.I)
# Befund 15.12.2026 (Weischlitz): Artikel in der Einzelansicht ohne Akkordeon („row singleview mb-2“)
EINZELANSICHT = re.compile(rb'<div\b[^>]*\bclass="[^"]*\bsingleview\b')
# Befund 15.12.2026 (Vorharz): Freitext-Modul im Hauptbereich, darin die Tabelle aus dem Seiteneditor; ein Block je Vergabe ab
# „Maßnahme/Auftrag:“, Leerzeilen trennen
FREITEXT = re.compile(rb'<(?P<tag>div)\b[^>]*\bclass="pagecontent(?=[\s"])[^"]*\bmodularea-main\b[^"]*"[^>]*>')
TABELLENZEILE = re.compile(rb"<(?P<tag>tr)\b[^>]*>", re.I)
BLOCK_ANFANG = re.compile(r"^(?:Maßnahme\s*(?:/\s*Auftrag)?|Auftrag)\s*:$", re.I)
BESCHRIFTUNG = re.compile(r"^[^:]{2,60}:$")


def _bereiche(roh: bytes) -> list[tuple[int, int]]:
    return [(m.start(), m.end()) for m in _UEBERGEHEN.finditer(roh)]


def _uebergangen(pos: int, bereiche: list[tuple[int, int]]) -> bool:
    return any(a <= pos < e for a, e in bereiche)


def _ende(roh: bytes, start: int, tag: bytes, bereiche: list[tuple[int, int]]) -> int:
    """Ende des bei ``start`` beginnenden Elements ``tag`` (Tags gezählt, Skripte und Kommentare übergangen)."""
    tiefe = 0
    for m in re.compile(rb"<(/?)" + tag + rb"\b[^>]*>", re.I).finditer(roh, start):
        if _uebergangen(m.start(), bereiche) or m.group(0).endswith(b"/>"):
            continue
        tiefe += -1 if m.group(1) else 1
        if tiefe == 0:
            return m.end()
    return len(roh)


def _mit_lage(roh: bytes, muster: re.Pattern[bytes], von: int, bis: int | None,
              bereiche: list[tuple[int, int]]) -> list[tuple[int, bytes]]:
    bis = len(roh) if bis is None else bis
    gefunden, pos = [], von
    for m in muster.finditer(roh, von, bis):
        if m.start() < pos or _uebergangen(m.start(), bereiche):
            continue
        ende = _ende(roh, m.start(), m.group("tag"), bereiche)
        gefunden.append((m.start(), roh[m.start():ende]))
        pos = ende
    return gefunden


def elemente(roh: bytes, muster: re.Pattern[bytes], von: int = 0, bis: int | None = None,
             bereiche: list[tuple[int, int]] | None = None) -> list[bytes]:
    """Alle Elemente, deren öffnendes Tag ``muster`` trifft, byte-genau (verschachtelte Treffer zählen nicht extra)."""
    return [el for _, el in _mit_lage(roh, muster, von, bis, _bereiche(roh) if bereiche is None else bereiche)]


def dateieintraege(roh: bytes) -> tuple[list[tuple[bytes, bytes | None]], bool]:
    """Zeilen bzw. Links der Dateibausteine im Hauptbereich, je mit der Rubrik-Überschrift davor (nur neuere Vorlage,
    sonst None); zweiter Wert: ob es überhaupt einen Baustein gibt."""
    bereiche = _bereiche(roh)
    module = [(m.start(), _ende(roh, m.start(), b"div", bereiche)) for m in DATEIMODUL.finditer(roh) if not _uebergangen(m.start(), bereiche)]
    eintraege: list[tuple[bytes, bytes | None]] = []
    for a, e in module:
        zeilen = elemente(roh, DATEIZEILE, a, e, bereiche)
        eintraege += [(z, None) for z in zeilen or elemente(roh, DATEILINK, a, e, bereiche)]
    haupt = [(m.start(), _ende(roh, m.start(), b"main", bereiche)) for m in HAUPTBEREICH.finditer(roh) if not _uebergangen(m.start(), bereiche)]
    portale = [(m.start(), _ende(roh, m.start(), b"div", bereiche)) for m in PORTALMODUL.finditer(roh)
               if not _uebergangen(m.start(), bereiche) and (not haupt or any(a <= m.start() < e for a, e in haupt))]
    for a, e in portale:
        rubriken = _mit_lage(roh, PORTALRUBRIK, a, e, bereiche)
        for lage, el in _mit_lage(roh, PORTALEINTRAG, a, e, bereiche):
            rubrik = next((r for p, r in reversed(rubriken) if p < lage), None)
            eintraege.append((el, rubrik))
    return eintraege, bool(module or portale)


def _tabelle(fragment: bytes):
    """Tabellenzeilen ohne ``<table>`` (Block der Freitext-Tabelle) als Tabelle parsen; libxml2 behält so ``tr``/``td``."""
    return h.dokument(b"<table>" + fragment + b"</table>")


def _zellen(tr) -> list[str]:
    return [h.text(td) or "" for td in tr.xpath("./td | ./th")] if tr is not None else []


def tabellenbloecke(roh: bytes) -> tuple[list[bytes], bool]:
    """Blöcke der Freitext-Tabelle (Vorharz) byte-genau: von der Zeile „Maßnahme/Auftrag:“ bis zur letzten nicht leeren Zeile
    davor, wo eine Leerzeile oder der nächste Block beginnt; zweiter Wert: ob es den Freitext-Baustein gibt."""
    bereiche = _bereiche(roh)
    module = [(m.start(), _ende(roh, m.start(), b"div", bereiche)) for m in FREITEXT.finditer(roh) if not _uebergangen(m.start(), bereiche)]
    bloecke: list[bytes] = []
    for a, e in module:
        offen: list[int] | None = None
        for lage, zeile in _mit_lage(roh, TABELLENZEILE, a, e, bereiche):
            zellen = [z for z in _zellen(h.erstes(_tabelle(zeile), "//tr")) if z]
            if any(BLOCK_ANFANG.match(z) for z in zellen):
                if offen:
                    bloecke.append(roh[offen[0]:offen[1]])
                offen = [lage, lage + len(zeile)]
            elif not zellen:
                if offen:
                    bloecke.append(roh[offen[0]:offen[1]])
                offen = None
            elif offen:
                offen[1] = lage + len(zeile)
        if offen:
            bloecke.append(roh[offen[0]:offen[1]])
    return bloecke, bool(module)


def angabe(angaben: dict[str, str], muster: str) -> str | None:
    """Erster nicht leerer Wert, dessen Beschriftung ``muster`` trifft."""
    return next((w for k, w in angaben.items() if w and re.search(muster, k, re.I)), None)


GESCHAEFTSZEICHEN = r"Geschäftszeichen|Aktenzeichen|Vergabe-?\s*(?:nummer|nr\.?)"
VERGEBEN_AN = r"Auftrag\s+erteilt\s+an|Auftragnehmer|Zuschlag\s+erteilt\s+an"


def _k(name: str) -> str:
    return f"contains(concat(' ',normalize-space(@class),' '),' {name} ')"


@dataclass
class Listeneintrag:
    baustein: str
    url: str  # Detailseite, Datei oder Liste#artikel-<n>
    titel: str  # wie veröffentlicht (Bereinigung in ``titel_und_nummer``)
    untertitel: str | None = None
    datum: date | None = None
    zeilen: list[str] = field(default_factory=list)
    rubrik: str | None = None  # Ordner der neueren Dateiliste (Leuna „Vergebene Aufträge - Beschränkte Ausschreibungen“)
    angaben: dict[str, str] = field(default_factory=dict)  # Freitext-Tabelle: Beschriftung (ohne Doppelpunkt) → Wert


def rubrik_text(rubrik: bytes | None) -> str | None:
    if rubrik is None:
        return None
    kopf = h.dokument(rubrik)
    return h.text(h.erstes(kopf, f"//*[{_k('heading-text')}]")) or h.text(kopf)


def rubrik_verfahren(rubrik: str | None) -> str | None:
    """Verfahrensart einer Rubrik, nur wenn sie genau eine nennt („freihändige Vergaben/Verhandlungsvergaben“ lässt
    offen, ob VOB/A oder UVgO, und bleibt ohne)."""
    if not rubrik:
        return None
    t = re.sub(r"\böffentl\.", "öffentliche", rubrik, flags=re.I)
    treffer = {wert for muster, wert in kc.VERFAHREN if re.search(muster, t, re.I)}
    return treffer.pop() if len(treffer) == 1 else None


def _tabellenblock(fragment: bytes, seiten_url: str) -> Listeneintrag | None:
    """Block der Freitext-Tabelle (Vorharz): Zeilen „Beschriftung: | Wert“, die Vergabestelle in der Spalte davor."""
    angaben: dict[str, str] = {}
    stelle = None
    for tr in _tabelle(fragment).xpath("//tr"):
        zellen = _zellen(tr)
        i = next((i for i, z in enumerate(zellen) if BESCHRIFTUNG.match(z)), None)
        if i is None:
            continue
        if i > 0 and stelle is None:
            stelle = next((z for z in zellen[:i] if z), None)
        angaben.setdefault(zellen[i].rstrip(":").strip(), " ".join(z for z in zellen[i + 1:] if z))
    titel = angabe(angaben, r"^(?:Maßnahme|Auftrag)\b(?!\s+erteilt)")
    if not titel:
        return None
    if stelle:
        angaben = {"Vergabestelle": stelle, **angaben}
    gz = angabe(angaben, GESCHAEFTSZEICHEN)
    teil = re.sub(r"[^0-9A-Za-z]+", "-", gz).strip("-").lower() if gz else ""
    teil = teil or hashlib.sha1(titel.encode("utf-8")).hexdigest()[:12]
    anker = f"vergabe-{teil}" + ("-zuschlag" if angabe(angaben, VERGEBEN_AN) else "")
    tag = datum(angabe(angaben, r"^Bekanntmachung$|^Veröffentlich"))
    zeilen = [f"{k}: {w}" for k, w in angaben.items() if w]
    return Listeneintrag("tabelle", f"{seiten_url.split('#', 1)[0]}#{anker}", titel, None, tag, zeilen, angaben=angaben)


def eintrag_lesen(fragment: bytes, seiten_url: str, liste: Liste, rubrik: bytes | None = None) -> Listeneintrag | None:
    """Ein Element einer Vergabeliste; None für Einträge, die zu keiner Vergabe der Stelle führen (fremde Teaser,
    fremde Sites, leere Einträge)."""
    if liste.baustein == "tabelle":
        return _tabellenblock(fragment, seiten_url)
    doc = h.dokument(fragment)
    el = doc if doc.tag not in ("html", "body") else h.erstes(doc, "//body/*[1]")
    if el is None:
        return None
    if liste.baustein == "karten":
        link = h.erstes(el, f".//*[{_k('card-title')}]//a/@href")
        titel = h.text(h.erstes(el, f".//*[{_k('card-title')}]//a"))
        if not link or not titel:
            return None
        url = urljoin(seiten_url, link.strip())
        if host_kurz(url) != host_kurz(seiten_url) or not urlsplit(url).path.startswith(liste.detail or "/"):
            return None
        untertitel = h.text(h.erstes(el, f".//*[{_k('card-subtitle')}]"))
        tag = datum(h.text(h.erstes(el, f".//*[{_k('date')} or {_k('card-date')}]")))
        teaser = h.text(h.erstes(el, f".//*[{_k('teaser')}]"))
        return Listeneintrag("karten", url, titel, untertitel, tag, [z for z in (titel, untertitel, teaser) if z])
    if liste.baustein == "aufklapp":
        nr = re.search(r"\barticle-(\d+)-\d+\b", el.get("class") or "")
        titel = h.text(h.erstes(el, ".//h5")) or h.text(h.erstes(el, ".//*[self::h4 or self::h3]"))
        if el.tag != "article" or not nr or not titel or not el.xpath(".//*[@data-toggle='collapse']"):
            return None
        koerper = h.erstes(el, f".//*[{_k('card-body')}]")
        koerper = deepcopy(el if koerper is None else koerper)
        for weg in koerper.xpath(".//script | .//style"):
            weg.drop_tree()
        tag = datum(h.text(h.erstes(koerper, f".//*[{_k('article-date')}]")))
        zeilen = [z for z in h.zeilen(koerper) if z]
        return Listeneintrag("aufklapp", f"{seiten_url.split('#', 1)[0]}#artikel-{nr.group(1)}", titel, None, tag, zeilen)
    if liste.baustein == "artikel":
        # 15.12.2026 (Weischlitz): Artikel der Einzelansicht, Titel „h1.title“, Untertitel „h2.subtitle“ (Angebotsfrist)
        nr = re.search(r"\barticle-(\d+)-\d+\b", el.get("class") or "")
        titel = h.text(h.erstes(el, f".//*[{_k('title')}]")) or h.text(h.erstes(el, ".//*[self::h1 or self::h2 or self::h3]"))
        if el.tag != "article" or not nr or not titel:
            return None
        untertitel = h.text(h.erstes(el, f".//*[{_k('subtitle')}]"))
        koerper = h.erstes(el, f".//*[{_k('card-body')}]")
        koerper = deepcopy(el if koerper is None else koerper)
        for weg in koerper.xpath(".//script | .//style"):
            weg.drop_tree()
        tag = datum(h.text(h.erstes(koerper, f".//*[{_k('article-date')}]")))
        zeilen = [z for z in h.zeilen(koerper) if z]
        return Listeneintrag("artikel", f"{seiten_url.split('#', 1)[0]}#artikel-{nr.group(1)}", titel, untertitel, tag, zeilen)
    # Dateien: Tabellenzeile (Datum | Titel | …), Listenpunkt der neueren Vorlage (Titel | Download) oder Link
    titel = None
    zusatz: list[str] = []
    if el.tag == "tr":
        a = h.erstes(el, f".//*[{_k('title')}]//a") if el.xpath(f".//*[{_k('title')}]//a") else h.erstes(el, ".//a[@href]")
        tag = next((d for d in (datum(h.text(td)) for td in el.xpath("./td")) if d), None)
        if not el.xpath(f".//*[{_k('title')}]//a"):
            # 26.11.2026 (Gotha): Titel und Beschreibung als Text, der Link daneben zeigt nur die Größe („32.90 KB“); der
            # Gegenstand steht in der Beschreibung, Verfahrensart und Vergabenummer im Titel
            kopf, beschreibung = h.text(h.erstes(el, f".//*[{_k('title')}]")), h.text(h.erstes(el, f".//*[{_k('desc')}]"))
            titel = beschreibung or kopf
            zusatz = [z for z in (kopf,) if z and beschreibung]
    elif el.tag == "li":
        a = h.erstes(el, ".//a[contains(@href,'/datei/download/')]")
        if a is None:
            a = h.erstes(el, ".//a[contains(@href,'/datei/anzeigen/')]")
        titel, tag = h.text(h.erstes(el, f".//*[{_k('title')}]//*[{_k('heading-text')}]")), None
    else:
        a, tag = el, None
    if a is None or not a.get("href") or not DATEI_LINK.search(a.get("href")):
        return None
    url = urljoin(seiten_url, a.get("href").strip())
    titel = titel or h.text(a)
    if host_kurz(url) != host_kurz(seiten_url) or not titel:
        return None
    return Listeneintrag("dateien", url, titel, zusatz[0] if zusatz else None, tag, zusatz + [titel], rubrik_text(rubrik))


def titel_und_nummer(titel: str, stelle: Stelle, baustein: str) -> tuple[str, str | None]:
    """Titel ohne Dateiendung, Größe, vorangestellte Art (Dateien) und Vergabenummer; die Nummer getrennt."""
    t = h.norm(titel) or ""
    if baustein == "dateien":
        t = ENDUNG.sub("", GROESSE.sub("", t)).strip()
        t = ENDUNG.sub("", t).strip()  # „… .docx (13.56 KB)“
        if "_" in t:
            t = h.norm(t.replace("_", " ")) or t
    nummer = None
    if stelle.nummer:
        m = re.match(stelle.nummer, t)
        if m:
            rest = t[m.end():].lstrip(" -–:_").strip()
            if len(rest) > 3:
                nummer, t = next(g for g in m.groups() if g), rest
    return t, nummer


# --- Adapter ------------------------------------------------------------------------------------


class KommunalGeocmsAdapter(h.ListenAdapter):
    kennung = KENNUNG
    datei_endung = "zip"
    liste_sortiert = False  # Listen nach Redaktion sortiert, Dateilisten teils nach Upload
    listen_waechter = True
    abschnitte_einzeln = True  # eine gescheiterte Vergabeseite hält die übrigen Stellen nicht auf

    def abschnitte(self) -> Iterable[str | None]:
        return [f"{s.basis}{l.pfad}" for s in STELLEN for l in s.listen]

    def _seite(self, url: str) -> bytes:
        antwort = self.abrufer.get(url)
        if antwort.status_code == 404 and antwort.content and LEER_MIT_404.search(antwort.content) and ARTIKEL_LEER.search(antwort.content):
            # Befund 17.12.2026 (lkjl.de, Nachtlauf 16.12. „HTTP 404“): Die Seite „Vergaben und Ausschreibungen“ besteht weiter
            # (Menüpunkt, /de/vergaben_ausschreibungen.html leitet dorthin), GeoCMS liefert sie aber mit Status 404, solange das
            # Artikelmodul nichts zeigt („Keine Daten gefunden ...“). Vollständige Seite ohne Artikel: leere Liste, kein Fehler
            return antwort.content
        h.antwort_pruefen(antwort, f"Vergabeseite {url}")
        return antwort.content

    def _eintraege(self, roh: bytes, url: str, liste: Liste) -> list[h.Eintrag]:
        if liste.baustein == "dateien":
            fragmente, baustein_da = dateieintraege(roh)
            if not baustein_da:
                raise RuntimeError(f"Vergabeseite {url}: kein Dateibaustein (Seite umgebaut?)")
        elif liste.baustein == "tabelle":
            bloecke, baustein_da = tabellenbloecke(roh)
            if not baustein_da:
                raise RuntimeError(f"Vergabeseite {url}: kein Freitextbaustein (Seite umgebaut?)")
            fragmente = [(b, None) for b in bloecke]
        elif liste.baustein == "artikel":
            # nur Artikel im Hauptbereich (Teaser der Seitenleiste tragen dieselbe Klasse)
            bereiche = _bereiche(roh)
            haupt = [(m.start(), _ende(roh, m.start(), b"main", bereiche)) for m in HAUPTBEREICH.finditer(roh)
                     if not _uebergangen(m.start(), bereiche)] or [(0, len(roh))]
            fragmente = [(f, None) for a, e in haupt for f in elemente(roh, ARTIKEL, a, e, bereiche)]
            if not EINZELANSICHT.search(roh) and not KEINE_DATEN.search(roh) and not ARTIKEL_LEER.search(roh):
                raise RuntimeError(f"Vergabeseite {url}: kein Artikelbaustein (Seite umgebaut?)")
        else:
            fragmente = [(f, None) for f in elemente(roh, ARTIKEL)]
            behaelter = LISTENANSICHT if liste.baustein == "karten" else AKKORDEON
            if not behaelter.search(roh) and not KEINE_DATEN.search(roh) and not ARTIKEL_LEER.search(roh):
                raise RuntimeError(f"Vergabeseite {url}: kein Artikelbaustein (Seite umgebaut?)")
        eintraege: dict[str, h.Eintrag] = {}
        for fragment, rubrik in fragmente:
            e = eintrag_lesen(fragment, url, liste, rubrik)
            if e is None or (liste.gefiltert and FREMD.search(e.titel)):
                continue
            qid = quell_id(e.url)
            daten = {"titel": e.titel, "seite": url, "baustein": e.baustein, "url": e.url,
                     "element": fragment.decode("utf-8", "surrogateescape")}
            if rubrik is not None:
                daten["rubrik"] = rubrik.decode("utf-8", "surrogateescape")
            tag = None if host_kurz(url) in OHNE_DATUM else kd._berlin(e.datum)
            eintraege.setdefault(qid, h.Eintrag(schluessel=qid, veroeffentlicht_am=tag, daten=daten))
        return list(eintraege.values())

    def seiten(self, abschnitt: str | None, modus: Modus, seit: date | None) -> Iterator[list[h.Eintrag]]:
        _stelle, liste = stelle_und_liste(abschnitt)
        yield self._eintraege(self._seite(abschnitt), abschnitt, liste)

    @staticmethod
    def einzel_url(qid: str, version: int | None = None) -> str:
        stelle, pfad = zerlegen(qid)
        return f"{stelle.basis}{pfad}"

    def detail(self, eintrag: h.Eintrag) -> tuple[bytes, str, str]:
        daten = eintrag.daten
        seite = None
        if daten["baustein"] == "karten":
            antwort = self.abrufer.get(daten["url"])
            if antwort.status_code in (404, 410):
                raise LookupError(f"{eintrag.schluessel}: HTTP {antwort.status_code}, nicht (mehr) veröffentlicht")
            h.antwort_pruefen(antwort, f"Detailseite {eintrag.schluessel}")
            seite = antwort.content
        rubrik = daten["rubrik"].encode("utf-8", "surrogateescape") if daten.get("rubrik") is not None else None
        return buendel(daten["seite"], daten["element"].encode("utf-8", "surrogateescape"), seite, rubrik), daten["url"], eintrag.quell_id

    def einzel_laden(self, qid: str, version: int | None = None) -> tuple[bytes, str]:
        """Für die Golden-Prüfung: die Vergabeseiten der Stelle nach dem Eintrag durchsuchen."""
        stelle, _ = zerlegen(qid)
        for liste in stelle.listen:
            for seite in self.seiten(f"{stelle.basis}{liste.pfad}", "full", None):
                for e in seite:
                    if e.schluessel == qid:
                        inhalt, url, _ = self.detail(e)
                        return inhalt, url
        raise LookupError(f"{qid}: auf den Vergabeseiten von {stelle.name} nicht (mehr) gelistet")

    def begleitdateien(self, inhalt: bytes, qid: str) -> list[bytes]:
        pdfs = []
        for url in pdf_links(inhalt):
            antwort = self.abrufer.get(url)
            h.antwort_pruefen(antwort, f"Bekanntmachungs-PDF {qid}")
            if not begleit.ist_pdf(antwort.content):
                raise RuntimeError(f"Bekanntmachungs-PDF {qid}: kein PDF ({antwort.headers.get('content-type')})")
            pdfs.append(antwort.content)
        return pdfs

    def gesamtzahl(self) -> tuple[int, str, int]:
        schluessel = {e.schluessel for url in self.abschnitte() for seite in self.seiten(url, "full", None) for e in seite}
        return len(schluessel), f"Einträge der {len(list(self.abschnitte()))} Vergabeseiten von {len(STELLEN)} Stellen", 0

    @staticmethod
    def parse(rohdaten: bytes, abgerufen_am: datetime, quell_url: str, **kwargs) -> Bekanntmachung:
        return bekanntmachung_aus_zip(rohdaten, abgerufen_am, kwargs.get("veroeffentlicht_am"))


# --- Detailseite, Artikel, PDFs -----------------------------------------------------------------


def _artikel(seite: bytes):
    """Artikel der Detailseite (``.singleview``) ohne Skripte."""
    doc = h.dokument(seite)
    art = h.erstes(doc, f"//*[{_k('singleview')}]//*[contains(@class,'subkey-article-')]")
    if art is None:
        art = h.erstes(doc, "//*[contains(@class,'subkey-article-')]")
    if art is None:
        raise ValueError(f"{KENNUNG}: Detailseite ohne Artikel")
    kopie = deepcopy(art)
    for weg in kopie.xpath(".//script | .//style | .//noscript"):
        weg.drop_tree()
    return doc, kopie


def _pdf_hrefs(*knoten) -> list[str]:
    return [a for k in knoten for a in k.xpath(".//a/@href") if DATEI_LINK.search(a) and re.search(r"\.pdf(?:$|\?)", a, re.I)]


def pdf_links(rohdaten: bytes) -> list[str]:
    """Bekanntmachungs-PDFs zum Eintrag: die Datei selbst (Dateiliste), die PDFs im Artikel (Aufklapp) bzw. im
    Artikel der Detailseite und in den Dateibausteinen ihres Hauptbereichs (Harz „Downloads“)."""
    seiten_url, fragment, seite, rubrik = entbuendeln(rohdaten)
    _stelle, liste = stelle_und_liste(seiten_url)
    e = eintrag_lesen(fragment, seiten_url, liste, rubrik)
    if e is None:
        return []
    if e.baustein == "dateien":
        return [e.url] if re.search(r"\.pdf$", urlsplit(e.url).path, re.I) else []
    if e.baustein in ("aufklapp", "artikel"):
        hrefs = _pdf_hrefs(h.dokument(fragment))
    elif e.baustein == "tabelle":
        hrefs = _pdf_hrefs(_tabelle(fragment))
    else:
        if seite is None:
            return []
        doc, art = _artikel(seite)
        module = doc.xpath(f"//div[{_k('gc_gcmedialist')} and {_k('modularea-main')}]")
        hrefs = _pdf_hrefs(art, *module)
    links = [urljoin(e.url, a.strip()) for a in hrefs]
    return list(dict.fromkeys(l for l in links if host_kurz(l) == host_kurz(seiten_url)))


def _ist_beschriftung(zeile: str) -> bool:
    return bool(re.match(r"^[a-z]\)\s", zeile) or re.match(r"^[^:]{3,60}:\s*$", zeile))


def _block(zeilen: list[str], muster: str, hoechstens: int = 8) -> list[str]:
    """Wert hinter der ersten Beschriftung ``muster`` (Lützen „b) gewähltes Vergabeverfahren“, Gerstungen
    „Vergabeverfahren:“ mit dem Wert auf der nächsten Zeile): Rest der Zeile und die Zeilen bis zur nächsten
    Beschriftung."""
    for i, z in enumerate(zeilen):
        # „Beschriftung: Wert“ bzw. „a) Beschriftung“ ohne Doppelpunkt (Lützen); nicht Sätze wie „Vergabeverfahren nach …“
        m = re.match(rf"^(?:[a-z]\d?\)\s*)?(?:{muster})\b[^:]{{0,40}}?:\s*(.*)$", z, re.I) or re.match(
            rf"^[a-z]\d?\)\s*(?:{muster})\b[^:]{{0,40}}()$", z, re.I)
        if not m:
            continue
        werte = [m.group(1).strip()] if m.group(1).strip() else []
        for folge in zeilen[i + 1:i + 1 + hoechstens]:
            if _ist_beschriftung(folge):
                break
            werte.append(folge)
        return werte
    return []


def _auftraggeber(zeilen: list[str]):
    block = _block(zeilen, r"Auftraggeber(?:in)?")
    block = [z for z in block if not re.match(r"^(?:Tel|Telefon|Fax|E-?Mail|Internet)\b", z, re.I) and "@" not in z]
    if not block:
        return None, None
    if len(block) == 1 and "," in block[0]:  # Lützen „Stadt Lützen, Markt 1, 06686 Lützen“
        teile = [t.strip() for t in block[0].split(",")]
        return teile[0] or None, h.adresse_aus_zeilen(teile[1:])
    return block[0], h.adresse_aus_zeilen(block[1:])


def _verfahren(*texte: str | None) -> str | None:
    t = " ".join(x for x in texte if x)
    return next((wert for muster, wert in kc.VERFAHREN if re.search(muster, t, re.I)), None)


PLANUNG = re.compile(r"planungsleistung|objektplanung|tragwerksplanung|freiberufliche|gutacht|prüfung", re.I)
LIEFERUNG = re.compile(r"lieferung|\bbeschaffung|\bkauf\b|fahrzeug", re.I)
BAU = re.compile(r"bauarbeiten|bauleistung|\bVOB\b|tiefbau|hochbau|straßenbau|kanalbau|abbruch|rückbau|neubau|umbau|ausbau|sanierung"
                 r"|erschließung|pflaster|malerarbeiten|dachdeck|dachdämmung|elektroarbeiten|tischlerarbeiten|trockenbau|estrich|fliesen"
                 r"|metallbau|putzarbeiten|bodenbelag|baumpflanzung", re.I)
DIENST = re.compile(r"dienstleistung|\bpflege\b|pflege\b|wartung|reinigung|beratung|transport|betreibung|bewachung|winterdienst"
                    r"|schädlingsbekämpfung|maßnahme zur aktivierung", re.I)


def _auftragsart(ordnung: str | None, *texte: str | None) -> str:
    """Planung und Gutachten vor Lieferung vor Bau („Planungsleistungen zum Umbau …“ ist Dienstleistung)."""
    t = " ".join(x for x in texte if x)
    if ordnung in ("VOB/A", "VOB/A-EU"):
        return "bauleistung"
    for muster, art in ((PLANUNG, "dienstleistung"), (LIEFERUNG, "lieferung"), (BAU, "bauleistung"), (DIENST, "dienstleistung")):
        if muster.search(t):
            return art
    return "unbekannt"


def bekanntmachung_aus_zip(rohdaten: bytes, abgerufen_am: datetime, veroeffentlicht_am: datetime | None = None) -> Bekanntmachung:
    seiten_url, fragment, seite, rubrik = entbuendeln(rohdaten)
    stelle, liste = stelle_und_liste(seiten_url)
    e = eintrag_lesen(fragment, seiten_url, liste, rubrik)
    if e is None:
        raise ValueError(f"{KENNUNG}: Listeneintrag ohne Vergabe ({seiten_url})")
    titel, nummer = titel_und_nummer(e.titel, stelle, e.baustein)
    zeilen = list(e.zeilen)
    unterlagen = ted = None
    tag = e.datum
    if e.baustein == "karten":
        if seite is None:
            raise ValueError(f"{KENNUNG}: Detailseite fehlt im ZIP ({e.url})")
        _doc, art = _artikel(seite)
        zeilen = [z for z in h.zeilen(art) if z]
        hrefs = art.xpath(".//a/@href")
        unterlagen = next((a for a in hrefs if re.match(r"^https?://", a) and UNTERLAGEN.search(a) and host_kurz(a) != stelle.host), None)
        ted = next((m.group(1) or m.group(2) for z in [*hrefs, *zeilen] if (m := TED_LINK.search(z))), None)
        # Nordwestmecklenburg: „Datumsbezug: 31.08.2026“ (die Karte nennt nur Tag und Monat)
        tag = tag or datum((_block(zeilen, r"Datumsbezug", 1) or [None])[0])
    elif e.baustein in ("aufklapp", "artikel", "tabelle"):
        hrefs = (_tabelle(fragment) if e.baustein == "tabelle" else h.dokument(fragment)).xpath("//a/@href")
        unterlagen = next((a for a in hrefs if re.match(r"^https?://", a) and UNTERLAGEN.search(a) and host_kurz(a) != stelle.host), None)
    text = "\n".join(zeilen)
    verfahren_text = (_block(zeilen, r"(?:gewähltes\s+)?Vergabeverfahren|Verfahrensart|Vergabeart", 2) or [None])[0]
    gegenstand = " ".join(_block(zeilen, r"Auftragsgegenstand|Art der Leistung|Art und Umfang der Leistung", 3)) or None
    ort = (_block(zeilen, r"Ort der (?:Ausführung|Leistung)(?:serbringung)?", 1) or [None])[0]
    kopf = " ".join(x for x in (e.untertitel, e.titel) if x)
    if e.baustein == "aufklapp":
        # Jerichower Land: „Öffentliche Ausschreibung nach VOB/A, Az. ZVS/65/061/26“ — Titel ist die Art der Leistung
        az = AKTENZEICHEN.search(e.titel)
        nummer = az.group(1) if az else nummer
        titel = gegenstand or AKTENZEICHEN.sub("", e.titel).strip()
    auftraggeber_name, auftraggeber = _auftraggeber(zeilen)
    frist_muster = r"Ablauf der Angebotsfrist|Angebotsfrist|Eingang der Angebote"
    if e.baustein == "tabelle":
        # 15.12.2026 (Vorharz): beschriftete Zeilen der Freitext-Tabelle; die Vergabestelle steht in der ersten Spalte
        nummer = angabe(e.angaben, GESCHAEFTSZEICHEN)
        verfahren_text = angabe(e.angaben, r"^Ausschreibung$|Vergabeart|Verfahren")
        ort = angabe(e.angaben, r"^Ort\b")
        auftraggeber_name, auftraggeber = angabe(e.angaben, r"^Vergabestelle$"), None
        frist_muster += r"|Submissionstermin"
    if not nummer:
        nummer = (_block(zeilen, r"Vergabenummer|Vergabe-Nr\.?|Aktenzeichen", 1) or [None])[0]
    if e.baustein == "tabelle":
        # „Auftrag erteilt an“ nachgetragen: eigener Eintrag „…-zuschlag“ (siehe ``_tabellenblock``)
        art = "vergabebekanntmachung" if angabe(e.angaben, VERGEBEN_AN) else liste.art or "auftragsbekanntmachung"
    else:
        art = "vergabebekanntmachung" if kc.ex_post_beleg(kopf, text) else liste.art or ("vergabebekanntmachung" if NACH_ZUSCHLAG.search(kopf) else
                            kc.bekanntmachungsart(kopf, text, e.url, "auftragsbekanntmachung"))
    verfahren = rubrik_verfahren(e.rubrik) or _verfahren(verfahren_text) or _verfahren(kopf) or _verfahren(text[:1500])
    ordnung = h.vergabeordnung(verfahren_text, e.untertitel, e.titel) or h.vergabeordnung(text[:1500])
    ausschreibung = art == "auftragsbekanntmachung"
    frist_text = f"{e.untertitel or ''}\n{text}"
    if e.baustein in ("artikel", "tabelle"):
        # 15.12.2026 (Weischlitz „12.06.2026 / 10.00 Uhr“): Uhrzeit mit Punkt; nur in den neuen Bausteinen, der Bestand bleibt
        frist_text = re.sub(r"\b(\d{1,2})\.(\d{2})\s*Uhr", r"\1:\2 Uhr", frist_text)
    frist = kc._frist(frist_text, frist_muster) if ausschreibung else None
    return h.bekanntmachung(
        rohdaten,
        quelle=KENNUNG,
        quell_id=quell_id(e.url),
        quell_url=e.url,
        abgerufen_am=abgerufen_am,
        bundesland=stelle.land,
        land="DE",
        bekanntmachungsart=art,
        titel=titel,
        referenznummer=nummer,
        auftraggeber_name=auftraggeber_name or stelle.name,
        auftraggeber=auftraggeber,
        verfahrensart=verfahren,
        verfahrensart_eforms=h.verfahrensart_eforms(verfahren),
        vergabeordnung=ordnung,
        auftragsart=liste.auftragsart or _auftragsart(ordnung, titel, gegenstand, e.untertitel),
        kurzbeschreibung=gegenstand if gegenstand and gegenstand != titel else None,
        ausfuehrungsorte=[ort] if ort else [],
        angebotsfrist=frist,
        ted_nummer=ted,
        eu=True if ted else None,
        vergabeunterlagen_url=unterlagen,
        veroeffentlicht_am=None if stelle.host in OHNE_DATUM else kd._berlin(tag) or veroeffentlicht_am,
        volltext=text or None,
        volltext_quelle="seite",
    )


def bekanntmachung_aus_datei(rohdaten: bytes, abgerufen_am: datetime, veroeffentlicht_am: datetime | None = None, **_) -> Bekanntmachung:
    return bekanntmachung_aus_zip(rohdaten, abgerufen_am, veroeffentlicht_am)
