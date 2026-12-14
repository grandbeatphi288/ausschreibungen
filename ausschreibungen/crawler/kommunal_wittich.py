"""Vergabebeschlüsse aus den Amtsblättern rheinland-pfälzischer Verbandsgemeinden (ePaper LINUS WITTICH): ``kommunal-wittich``.

Befund der Recherche-Sitzung vom 13.12.2026 (Notiz ``mitteilungsblaetter-2026-12-13.md``): Die Verbandsgemeinden in RLP drucken in
ihren Amts- und Mitteilungsblättern die „Unterrichtung der Einwohner gemäß § 41 Abs. 5 GemO über die Ergebnisse der Sitzung des
Ortsgemeinderates …“, darin viele kleine Vergaben mit Firma, Ort und Preis („Der Auftrag wurde an die Firma Hubert Eberz Bau GmbH in
Freilingen vergeben“, „… zum Angebotspreis von 203.244,71 € brutto“). Die meisten Blätter erscheinen bei LINUS WITTICH; das ePaper
ist ohne Anmeldung als ganzes PDF mit Textebene abrufbar (keine Texterkennung nötig). Vergaben aus Amtsblättern zählen als vergebene
Aufträge (Nutzer 26.11.2026).

Ablauf (Welle 14.12.2026, Mengenprobe am selben Tag ohne Sperre, ``docs/sperren.md``):

* Abschnitt = Titel (Objekt-Nr.): ``/frontend/mvc/catalog/by-name/<obj>/newest``; ``<title>`` nennt die neueste Ausgabe
  ``<obj>_<nr>_<jahr>``. Daraus die Ausgaben ab ``JAHR_AB`` (neueste zuerst), höchstens ``JE_STELLE_UND_LAUF`` noch nicht gelesene je
  Lauf: Die PDFs sind groß (5–20 MB), und epaper.wittich.de gab der Recherche nach rund 150 Abrufen in 20 min einmal HTTP 403. Der
  Rückstand des Jahres wird so über mehrere Nächte gelesen; danach kommt je Woche eine Ausgabe je Titel hinzu.
* Auftrag = Ausgabe: Katalogseite ``/frontend/mvc/catalog/by-name/<obj>/<ausgabe>`` → ``catalogId`` → PDF
  ``/frontend/catalogs/<id>/1/pdf/complete.pdf``; zwei Abrufe je Ausgabe, jede Ausgabe wird einmal gelesen.
* Text je Seite; die Regeln V3 aus ``kommunal_amtsblatt`` (``treffer``): Vergabe-Wort, Beschlusskontext, Auftragnehmer.
* Auftraggeber: die Körperschaft, deren Gremium beschließt (``auftraggeber``) – die Ortsgemeinde aus dem Kopf „Sitzung des
  (Orts-)Gemeinderates (der Ortsgemeinde) X vom …“ auf der Seite oder am Ende der Seite davor, die Stadt beim Stadtrat, sonst die
  Verbandsgemeinde, die das Blatt herausgibt. Bei einer Wahl über die Seitengrenze wird er beim Abruf bestimmt und in der Rohdatei
  vermerkt (die Rohdatei enthält nur die Seite der Vergabe).
* Ausgabedatum nur, wenn die Titelseite es ausdrücklich nennt („Donnerstag, den 23. Juli 2026“); sonst leer.

Quell-ID ``epaper.wittich.de/<obj>/<ausgabe>#s<Seite>-<Anker>`` (Anker wie ``kommunal_amtsblatt.anker``; dieselbe Firma zweimal ohne
Betrag auf einer Seite: ``-2``, ``-3`` in der Reihenfolge der Seite). Dieselbe Vergabe in einer späteren Ausgabe (Bekanntgabe nach dem
Beschluss): Fortschrittsschlüssel ``<obj>/v/<Auftraggeber>|<Auftragnehmer>|<Betrag>``, nur mit Betrag.
"""

from __future__ import annotations

import io
import json
import re
import zipfile
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from datetime import date, datetime

from ausschreibungen.crawler import html_hilfen as h
from ausschreibungen.crawler import kommunal_amtsblatt as ka
from ausschreibungen.crawler import ratssysteme as rs
from ausschreibungen.crawler.basis import Auftrag, Modus, Rohdatei
from ausschreibungen.model.schema import Bekanntmachung

KENNUNG = "kommunal-wittich"
_V = "vergabebekanntmachung"
BASIS = "https://epaper.wittich.de"
HOST = "epaper.wittich.de"
JAHR_AB = 2026
# Ausgaben je Titel und Lauf höchstens (Befund 14.12.2026: rund 10 MB je PDF; 403 der Recherche nach rund 150 Abrufen in 20 min)
JE_STELLE_UND_LAUF = 4
NR_HOECHSTENS = 53  # Ausgaben eines vergangenen Jahrgangs, dessen letzte Nummer die Liste nicht nennt


@dataclass(frozen=True)
class Stelle:
    obj: int  # Objekt-Nr. des Titels bei Wittich
    name: str  # herausgebende Verbandsgemeinde (Auftraggeber, wenn keine Ortsgemeinde erkennbar ist)
    land: str = "RP"

    @property
    def neueste_url(self) -> str:
        return f"{BASIS}/frontend/mvc/catalog/by-name/{self.obj}/newest"


# Auswahl 14.12.2026 (Mengenprobe, siehe Kommentar): RLP-Verbandsgemeinden mit Vergaben in der Recherche (13.12.2026, je 4 Ausgaben)
# bzw. mit Regeltreffern in der neuesten Ausgabe (Probe 14.12.2026). Nicht dabei: Verbandsgemeinden, deren Ratssystem
# ``ratssysteme-oparl`` schon liest (Kirchberg, Enkenbach-Alsenborn, Montabaur, Westerburg, Herxheim, Hunsrück-Mittelrhein).
# Kommentar: Vergaben mit Auftragnehmer laut Recherche (je 4 Ausgaben 2026) bzw. echte Regeltreffer in der Ausgabe 50/2026 (Probe).
# Ohne Treffer in der Probe (je eine Ausgabe): Bad Bergzabern, Edenkoben, Jockgrim, Rodalben, Waldfischbach-Burgalben, Daaden-Herdorf,
# Hachenburg, Rennerod, Dierdorf, Kastellaun, Nahe-Glan; ohne PDF der neuesten Ausgabe (HTTP 500): Bad Marienberg, Wallmerod, Maifeld,
# Vordereifel, Südeifel, Daun, Cochem, Gerolstein. Lingenfeld (2 Treffer) nicht: ``ratssysteme-allris`` liest ihr Ratssystem (DB: 20
# Vergaben). Kelberg und Schweich führen zusätzlich eine Vergabeliste der VG (``kommunal-ionas``, DB 17 bzw. 23): dort stehen
# Aufträge der VG nach § 20 VOB/A, hier die Beschlüsse der Ortsgemeinden – keine Ortsgemeinde der Probe steht als Auftraggeber in der DB.
STELLEN: tuple[Stelle, ...] = (
    Stelle(171, "Verbandsgemeinde Thaleischweiler-Wallhalben"),  # Recherche 16 in 4 Ausgaben
    Stelle(416, "Verbandsgemeinde Selters (Westerwald)"),  # Recherche 14 in 4
    Stelle(709, "Verbandsgemeinde Kelberg"),  # Recherche 4 in 4
    Stelle(159, "Verbandsgemeinde Pirmasens-Land"),  # Probe 1 (Obersimten)
    Stelle(184, "Verbandsgemeinde Zweibrücken-Land"),  # Probe 1 (Käshofen)
    Stelle(185, "Verbandsgemeinde Landstuhl"),  # Probe 1 (Trippstadt)
    Stelle(401, "Verbandsgemeinde Altenkirchen-Flammersfeld"),  # Probe 3 (Ausgabe Altenkirchen)
    Stelle(464, "Verbandsgemeinde Kirner Land"),  # Probe 1
    Stelle(704, "Verbandsgemeinde Bernkastel-Kues"),  # Probe 1 (Gornhausen)
    Stelle(705, "Verbandsgemeinde Bitburger Land"),  # Probe 1 (Kita Fließem)
    Stelle(724, "Verbandsgemeinde Schweich an der Römischen Weinstraße"),  # Probe: Vergabetabelle (Detzem), Regeln treffen sie nicht
)
NACH_OBJ = {s.obj: s for s in STELLEN}

TITEL = re.compile(r"<title>\s*(\d+)_(\d+)_(20\d\d)\s*</title>")
KATALOG = re.compile(r"catalogId=(\d+)")


def ausgabe_name(obj: int, nr: int, jahr: int) -> str:
    return f"{obj}_{nr}_{jahr}"


def neueste_ausgabe(roh: bytes) -> tuple[int, int, int] | None:
    """(Objekt, Nr., Jahr) aus dem ``<title>`` der Katalogseite."""
    m = TITEL.search(roh.decode("utf-8", "replace"))
    return (int(m.group(1)), int(m.group(2)), int(m.group(3))) if m else None


def ausgaben(stelle: Stelle, neueste: tuple[int, int, int]) -> list[str]:
    """Alle Ausgaben ab ``JAHR_AB`` bis zur neuesten, neueste zuerst; vergangene Jahrgänge (Januar: die Liste nennt nur die neue Nr.)
    bis ``NR_HOECHSTENS`` – eine Nummer, die es nicht gibt, erkennt ``fetch`` an der Katalogseite."""
    _, nr, jahr = neueste
    aus = [ausgabe_name(stelle.obj, n, jahr) for n in range(nr, 0, -1)] if jahr >= JAHR_AB else []
    for j in range(jahr - 1, JAHR_AB - 1, -1):
        aus += [ausgabe_name(stelle.obj, n, j) for n in range(NR_HOECHSTENS, 0, -1)]
    return aus


def katalog_url(ausgabe: str) -> str:
    obj = ausgabe.split("_", 1)[0]
    return f"{BASIS}/frontend/mvc/catalog/by-name/{obj}/{ausgabe}"


def pdf_url(katalog_id: str) -> str:
    return f"{BASIS}/frontend/catalogs/{katalog_id}/1/pdf/complete.pdf"


def katalog_id(roh: bytes, ausgabe: str) -> str | None:
    """``catalogId`` der Ausgabe; None, wenn die Seite eine andere Ausgabe zeigt (Nummer gibt es nicht)."""
    t = roh.decode("utf-8", "replace")
    m = re.search(r"<title>\s*([^<]*?)\s*</title>", t)
    if not m or m.group(1) != ausgabe:
        return None
    k = KATALOG.search(t)
    return k.group(1) if k else None


# --- Text ----------------------------------------------------------------------------------------------------------------


def seiten_text(roh: str) -> str:
    """Seite ohne weiche Trennungen am Zeilenende („Hau\\xad\\nbrich“ → „Haubrich“; sonst „Thomas Hau“ als Firma)."""
    return re.sub(r"\xad[ \t]*\n[ \t]*", "", roh)


def pdf_seiten(pdf: bytes) -> list[str]:
    return [seiten_text(s) for s in ka.pdf_seiten(pdf)]


MONATE = {m: i for i, m in enumerate(("januar", "februar", "märz", "april", "mai", "juni", "juli", "august", "september", "oktober",
                                       "november", "dezember"), start=1)}
_WOCHENTAG = r"(?:montag|dienstag|mittwoch|donnerstag|freitag|samstag|sonntag)\s*,?\s*(?:den\s+)?"
# kein \b vor dem Wochentag: in Sperrschrift steht „…/ 2026SAMSTAG , 12 . DEZEMBER2026“
AUSGABE_DATUM = re.compile(rf"(?i)(?<![a-zäöüß]){_WOCHENTAG}(\d{{1,2}})\s*\.\s*"
                           r"(januar|februar|märz|april|mai|juni|juli|august|september|oktober|november|dezember)\s*(20\d\d)\b")
# „Nr. 50 • Donnerstag, 10.12.2026“ (Altenkirchen)
AUSGABE_DATUM_ZAHL = re.compile(rf"(?i)(?<![a-zäöüß]){_WOCHENTAG}(\d{{1,2}})\.(\d{{1,2}})\.(20\d\d)\b")
AUSGABE_NR = re.compile(r"(?i)\b(?:Nr\.|Nummer|Ausgabe)\s*(\d{1,2})\s*/\s*(20\d\d)\b")


def ausgabe_datum(titelseite: str, ausgabe: str) -> date | None:
    """Erscheinungstag nur, wenn die Titelseite ihn mit Wochentag nennt („Donnerstag, den 23. Juli 2026“) und im Jahr der Ausgabe
    liegt; Veranstaltungstermine stehen ohne Jahr („Sonntag 26.07.“). Sonst None (nichts schätzen)."""
    jahr = int(ausgabe.rsplit("_", 1)[1])
    s = re.sub(r"\s+", " ", titelseite)[:3000]
    # Sperrschrift auf der Titelseite („S A M S T A G , 1 2 . D E Z E M B E R 2 0 2 6“, Bitburger Land): Einzelzeichen zusammenziehen
    gesperrt = re.sub(r"(?<=\b\w) (?=\w\b)", "", s)
    for text in (s, gesperrt):
        for m in AUSGABE_DATUM.finditer(text):
            if int(m.group(3)) == jahr:
                try:
                    return date(jahr, MONATE[m.group(2).lower()], int(m.group(1)))
                except ValueError:
                    return None
        for m in AUSGABE_DATUM_ZAHL.finditer(text):
            if int(m.group(3)) == jahr:
                try:
                    return date(jahr, int(m.group(2)), int(m.group(1)))
                except ValueError:
                    return None
    return None


# --- Auftraggeber ------------------------------------------------------------------------------------------------------------

# Ein Wort (auch mit Bindestrich), dahinter ein Zusatz in Klammern („Weingarten (Pfalz)“); mehrteilige Namen ohne Bindestrich sind
# bei Ortsgemeinden selten, „Kelberg Am 22. September …“ darf nicht zum Namen werden
_ORT = r"[A-ZÄÖÜ][\wäöüß\-]+(?:\s\([A-ZÄÖÜ][\wäöüß.]{1,20}\))?"
# „Sitzung des Gemeinderates der Ortsgemeinde Krähenberg vom 02.06.2026“, „Sitzung des Ortsgemeinderates Winterbach vom …“,
# „Sitzung des Gemeinderates der Ortgemeinde Ehlenz“ (so gedruckt), „Sitzung des Stadtrates der Stadt Hachenburg am …“, „Aus dem
# Ortsgemeinderat Kelberg“, „Der Ortsgemeinderat von Bereborn hat …“, „Der Ortsgemeinderat Käshofen beschließt …“
KOPF = re.compile(
    rf"(?:Sitzung|Unterrichtung|Ergebnisse)\s+des\s+(?:(?P<og>Orts)?[Gg]emeinderate?s?|(?P<st>Stadtrate?s?))\s+"
    rf"(?:der\s+(?:Orts?gemeinde|Gemeinde|Stadt)\s+)?(?P<n>{_ORT})"
    rf"|(?:Aus\s+dem|tagte\s+der|[Dd]er)\s+(?:(?P<og2>Ortsgemeinderat)|(?P<st2>Stadtrat))\s+(?:von\s+|der\s+(?:Orts?gemeinde|Stadt)\s+)?"
    rf"(?P<n2>{_ORT})")
# Gremien der Verbandsgemeinde selbst, nur als Sitzungskopf bzw. beschließend („die Entscheidung des Verbandsgemeinderates wird
# abgewartet“ im Bericht einer Ortsgemeinde ist keiner, Thaleischweiler 30/2026)
VG_KOPF = re.compile(r"Sitzung\s+des\s+Verbandsgemeinderate?s\b|(?:Der|Die)\s+Verbandsgemeinderat\s+(?:hat|beschlo|beschlie|fasste|vergab)|"
                     r"(?:beschlie(?:ß|ss)t|beschloss|vergab|vergibt)\s+der\s+Verbandsgemeinderat\b|"  # Schweich 49/2026: „Vorbehaltlich … beschließt der Verbandsgemeinderat …“
                     r"Sitzung\s+des\s+[\w\-, ]{0,60}?[Aa]usschusses\s+der\s+Verbandsgemeinde")
_KEIN_NAME = re.compile(r"(?i)^(?:der|die|das|dem|den|vom|am|im|in|und|für|zur|zum|ortsgemeinde|gemeinde|stadt|sitzung|öffentliche|"
                        r"nichtöffentliche|ergebnisse|beschluss|beschlüsse|top|herr|frau|ortsbürgermeister\w*|bürgermeister\w*|einstimmig|"
                        r"mehrheitlich|hat|haben|tagte|stimmte|beschloss|beschließt|nahm|lehnte|sah|vergab|beauftragte|außerdem|zudem)$")


# Kopf ohne Namen in der Rubrik einer Ortsgemeinde (Altenkirchen 50/2026: „Für die Ortsgemeinde Volkerzen … ■Bericht über die
# Ortsgemeinderatssitzung vom 25. September 2026 … Der Ortsgemeinderat vergab den Auftrag …“): die Ortsgemeinde, die kurz davor
# genannt ist
KOPF_OHNE_NAME = re.compile(r"(?:Bericht\s+über\s+die|Aus\s+der)\s+(?:Sitzung\s+des\s+Ortsgemeinderate?s?|Ortsgemeinderatssitzung)\b")
NENNUNG = re.compile(rf"\bOrtsgemeinde\s+(?P<n>{_ORT})")
NENNUNG_VOR = 1200


def _kopf_name(m: re.Match) -> tuple[str, str] | None:
    name = (m.group("n") or m.group("n2") or "").strip(" ,.-")
    if not name or _KEIN_NAME.match(name.split()[0]):
        return None
    return ("Stadt" if (m.group("st") or m.group("st2")) else "Ortsgemeinde"), name


def auftraggeber(stelle: Stelle, vorher: str) -> str:
    """Die Körperschaft der letzten Sitzung vor der Vergabe (``vorher``: Text der Seite davor und der Seite bis zum Satz): Ortsgemeinde
    oder Stadt aus dem Kopf, die Verbandsgemeinde bei ihren eigenen Gremien; ohne erkennbaren Kopf die herausgebende Stelle."""
    letzte: tuple[int, str] | None = None
    for m in KOPF.finditer(vorher):
        if (k := _kopf_name(m)) is not None:
            letzte = (m.start(), f"{k[0]} {k[1]}")
    for m in KOPF_OHNE_NAME.finditer(vorher):
        if letzte is not None and letzte[0] > m.start():
            continue
        nennungen = [g for g in NENNUNG.finditer(vorher, max(0, m.start() - NENNUNG_VOR), m.start())
                     if not _KEIN_NAME.match(g.group("n"))]
        if nennungen:
            letzte = (m.start(), f"Ortsgemeinde {nennungen[-1].group('n')}")
    vg = [m.start() for m in VG_KOPF.finditer(vorher)]
    if vg and (letzte is None or max(vg) > letzte[0]):
        return stelle.name
    return letzte[1] if letzte else stelle.name


# --- Treffer ---------------------------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Vergabe:
    treffer: ka.Treffer
    auftraggeber: str
    anker: str


# Befund 14.12.2026 (Kelberg 40/2026): Die Sitzungsberichte stehen als Fließtext mit „TOP 2. Auftragsvergaben“ zwischen Spendenlisten
# ohne Satzende; ein „Satz“ lief von der Spendenliste bis in die Vergabe, und der Kopf der Sitzung stand weiter als 700 Zeichen vor dem
# Satz. Satzgrenze auch vor einem Tagesordnungspunkt; Beschlusskontext auch im Sitzungskopf bis ``KONTEXT_WEIT`` Zeichen davor.
TOP_GRENZE = re.compile(r"\s+(?=TOP\s*\d{1,2}\.?\s+[A-ZÄÖÜ])")
GRENZE2 = re.compile(f"{TOP_GRENZE.pattern}|{ka.BESCHLUSS_GRENZE.pattern}")
KONTEXT_WEIT = 4000
SITZUNG = re.compile(r"(?i)§\s*41\s*Abs\.?\s*5\s*GemO|Sitzung\s+des\s+\w*(?:rate?s|ausschusses)|Eilentscheidung|"
                     r"\bTOP\s*\d{1,2}\.?\s+\w*vergabe")


def _treffer(e: rs.Ergebnis, s: str, nr: int) -> ka.Treffer | None:
    """Wie ``kommunal_amtsblatt._treffer``; Beschlusskontext auch im Sitzungskopf weiter vorn (``SITZUNG``, ``KONTEXT_WEIT``)."""
    if (t := ka._treffer(e, s, nr)) is not None:
        return t
    i = s.find(e.satz)
    i = s.find(e.satz[:60]) if i < 0 else i
    if i < 0 or not SITZUNG.search(s, max(0, i - KONTEXT_WEIT), i + len(e.satz)):
        return None
    # derselbe Weg wie dort, nur mit dem Kontextwort vor dem Satz (es zählt nicht als Nummer, Jahr oder Name)
    return ka._treffer(e, s[:i] + " Beschluss: " + s[i:], nr)


def treffer(seiten: list[str]) -> list[ka.Treffer]:
    """Regeln V3 wie ``kommunal_amtsblatt.treffer`` (zwei Durchgänge), mit Satzgrenzen vor Tagesordnungspunkten und weiterem
    Beschlusskontext (``_treffer``)."""
    aus: list[ka.Treffer] = []
    for nr, roh in enumerate(seiten, start=1):
        s = ka.seitentext(roh)
        if not ka.KONTEXT.search(s):
            continue
        seite: list[ka.Treffer] = []
        bisher = ka._ergebnisse(s, je_satz=False, trenner=TOP_GRENZE)
        for e in bisher:
            if (t := _treffer(e, s, nr)) is not None:
                seite.append(t)
        alt = {(e.auftragnehmer, e.satz) for e in bisher}
        for e in ka._ergebnisse(s, je_satz=True, trenner=GRENZE2):
            if (e.auftragnehmer, e.satz) in alt or ka.NICHT_ZWEITER.search(e.satz) or any(ka._dieselbe_stelle(e, x) for x in bisher):
                continue
            if (t := _treffer(e, s, nr)) is not None and not any(ka.dieselbe_vergabe(t, x) for x in seite):
                seite.append(t)
        aus += seite
    return aus


# Aufzählung im Beschluss („a) Dacharbeiten (Teil 1) Der Auftrag … an die Firma Michael Woll … b) Dacharbeiten (Teil 2) …“): der
# Titel kommt aus dem Punkt des Auftragnehmers, nicht aus dem ersten Gegenstand des Satzes (Befund 14.12.2026, Thaleischweiler 30/2026)
PUNKT = re.compile(r"(?:^|(?<=\s))[a-h]\)\s+")


def titel(t: ka.Treffer, text: str | None = None) -> str:
    """Titel wie ``kommunal_amtsblatt.titel``, Gegenstand aus dem Punkt einer Aufzählung (``_titel``); ohne das Verb vor „an <Firma>“
    („… Kita Fließem wurde an Gangolf“, „… Objekte beauftragt an Ternis“, Probe 14.12.2026)."""
    return re.sub(r"\s+(?:wurden?|wird|werden|beauftragt|erteilt)\s+an\s+", " an ", _titel(t, text), count=1)


def _titel(t: ka.Treffer, text: str | None = None) -> str:
    bis = ka._vor_dem_namen(t.satz, t.auftragnehmer)
    punkte = [m for m in PUNKT.finditer(t.satz, 0, bis)]
    if punkte:
        teil = t.satz[punkte[-1].end():]
        if ka.GEGENSTAND.search(teil[:bis - punkte[-1].end()]):
            return ka.titel(ka.Treffer(t.seite, t.auftragnehmer, t.ort, t.betrag, teil, t.nummer, t.jahr, t.beschluss))
        g = re.split(r"\s+(?=(?:Der|Die|Das|Den|Dem)\s)|\.\s", t.satz[punkte[-1].end():bis], maxsplit=1)[0]  # nur die Überschrift des Punkts
        g = re.sub(r"\s+(?:an\s+(?:die|den|das)?\s*(?:Firma|Fa\.)?|wurde|wird|der\s+Firma|die\s+Firma)\s*$", "", g.strip(" ,;:-"))
        if 4 <= len(g) <= 150:
            roh = f"Vergabe: {g} an {t.auftragnehmer}"
            return roh if len(roh) <= ka.TITEL_MAX else roh[:ka.TITEL_MAX].rsplit(" ", 1)[0] + " …"
    return ka.titel(t, text)


# Fehltreffer der Probe 14.12.2026 (neueste Ausgaben von 20 Titeln): Wörter und Tabellenköpfe als Name („eine Firma damit
# beauftragt“, „Wegen … wurde die Firma Barten GmbH … beauftragt, … war“, „Gewerk Firma Angebotssumme Erdarbeiten“) und Sätze ohne
# Vergabe („… muss ggfls. eine Firma damit beauftragt werden“, „… ist als separater Auftrag durch die Ortsgemeinde zu vergeben“)
# Probelauf 14.12.2026 (22 Ausgaben): „Vorgehen der AG Bau und Wege“, „an den Grundschulen Fell …“ (Elternbeiträge), „Für folgende
# Gewerke liegen Angebote vor und stehen zur Beauftragung an“, „konnte der … Firma K+A … der Auftrag nicht erteilt werden“
KEIN_NAME = re.compile(r"(?i)^(?:angebot\w*|gewerk\w*|firma|firmen|bieter\w*|leistung\w*|summe|preis\w*|kosten|vorgehen|"
                       r"(?:grund)?schulen?|kita|kindertagesst\w*|kindergarten)\b")
# (Nachschärfung 14.12.2026: „soll das Ingenieurbüro Dilger aus Dahn mit der Erstellung des LV´s …, der örtlichen Bauüberwachung sowie
# der LPH 9 (Objektbetreuung) beauftragt werden“ hat mehr als 120 Zeichen dazwischen)
KEINE_VERGABE = re.compile(r"(?i)\bggf\w*\.?\s|\b(?:muss|soll)\b.{0,250}?\bbeauftragt\s+werden|\bist\b.{0,80}\bzu\s+vergeben\b|"
                           r"nachträglich\w*\s+(?:rechnungs)?anerkennung|\bdie\s+rechnung\s+der\s+(?:firma|fa\.)|"
                           r"nicht\s+erteilt\s+werden|zur\s+beauftragung\s+an\b|"
                           r"\bempfohlen\b.{0,160}\bzu\s+vergeben|"
                           r"\blehnte\b.{0,40}\bvergabe\b.{0,10}\bab\b|\bnicht\s+in\s+der\s+lage\b.{0,60}\bzu\s+vergeben")


# Betrag, den die Muster aus ``ratssysteme`` nicht fassen (Probe 14.12.2026): „mit einem Angebotspreis i. H. v. 265.821,57 € brutto“,
# „zum Angebotspreis von netto 9.360,86 Euro bzw. brutto 11.139,42 Euro“. Nur hinter dem Auftragnehmer im selben Satz und vor dem
# nächsten Aufzählungspunkt; „brutto“ vor bzw. hinter dem Betrag gewinnt.
BETRAG = re.compile(r"(?P<vor>brutto\s+|netto\s+)?(?P<b>\d{1,3}(?:\.\d{3})*,\d{2})\s*(?:€|Euro|EUR)(?P<nach>\s+brutto|\s+netto)?", re.I)


# Grenze zum nächsten Punkt einer Liste („- Trockenbauarbeiten zu einem Gesamtbetrag von 80.631,43 € an die Firma Abazi & Kuester GmbH
# aus Karlsruhe - Bodenbelagsarbeiten zu einem Gesamtbetrag von 14.392,06 € an …“, Landstuhl 49/2026)
LISTENPUNKT = re.compile(r"\s[-–•]\s|;\s|(?:^|(?<=\s))[a-h]\)\s")


def _wert(m: re.Match) -> float:
    return float(m.group("b").replace(".", "").replace(",", "."))


def listenpunkt_ohne_betrag(satz: str, name: str) -> bool:
    """Hinter dem Auftragnehmer beginnt ein neuer Listenpunkt, und bis dahin steht kein Betrag."""
    i = satz.find(name)
    if i < 0:
        return False
    rest = satz[i + len(name):]
    p = LISTENPUNKT.search(rest)
    return p is not None and not BETRAG.search(rest[:p.start()]) and bool(BETRAG.search(rest[p.start():]))


def betrag_nach(satz: str, name: str) -> float | None:
    """Betrag hinter dem Auftragnehmer bis zum nächsten Listenpunkt; sonst genau ein Betrag im selben Listenpunkt vor dem Namen."""
    i = satz.find(name)
    if i < 0:
        return None
    rest = satz[i + len(name):]
    if (p := LISTENPUNKT.search(rest)) is not None:
        rest = rest[:p.start()]
    werte = list(BETRAG.finditer(rest[:300]))
    if werte:
        brutto = [m for m in werte if "brutto" in ((m.group("vor") or "") + (m.group("nach") or "")).lower()]
        return _wert((brutto or werte)[0])
    davor = satz[:i]
    grenzen = list(LISTENPUNKT.finditer(davor))
    davor = davor[grenzen[-1].end():] if grenzen else davor[-200:]
    vorn = list(BETRAG.finditer(davor))
    return _wert(vorn[0]) if len(vorn) == 1 else None


def satz_um(text: str, name: str, weite: int = 300) -> str:
    """Der Satz um die erste Nennung von ``name`` auf der Seite (bis „. “ davor und danach, höchstens ``weite`` Zeichen je Seite)."""
    j = text.find(name)
    if j < 0:
        return ""
    a = max(0, j - weite)
    vor = text[a:j]
    k = max(vor.rfind(". "), vor.rfind("? "), vor.rfind("! "))
    nach = text[j + len(name):j + len(name) + weite]
    e = nach.find(". ")
    return text[a + k + 2 if k >= 0 else a:j + len(name) + (e if e >= 0 else len(nach))]


def name_ok(name: str) -> bool:
    """Firmenname, kein Wort aus dem Satz: ein einzelnes klein geschriebenes Wort ohne Bindestrich („war“, „damit“) ist keiner
    („fmz-ingenieure“ schon)."""
    if len(name) < 3 or KEIN_NAME.match(name):
        return False
    return not (" " not in name and "-" not in name and name[:1].islower())


# --- Nachschärfung 14.12.2026 nachmittags (Probelauf: 2 von 20 der Stichprobe falsch; Projektregel „lieber leer als Müll“) -------------
#
# Der Teilsatz um den Namen (Satz nach ``ratssysteme._saetze``, zusätzlich an „•“, „;“ und „ - “ getrennt) muss selbst ein Vergabe-Verb
# tragen. Fälle: „Für das Streichen der Kapelle liegt ein Angebot der Firma Malerteam Lindner & Weiden aus Puderbach über 8.100 € vor; der
# Ortsgemeinderat sprach sich für deren Beauftragung aus“ (Altenkirchen 50/2026: nur ein Angebot, kein Beschluss), „Am 12.10.2026 erreichte
# den Vorsitzenden das Angebot der Fa. Neuland-lenken GmbH zum Angebotspreis in Höhe von 10.000 €“ (Schweich 49/2026, S. 65)
TEILSATZ_GRENZE = re.compile(r"\s*[•;]\s*|\s[-–]\s")
VERB_LOKAL = re.compile(r"(?i)\bvergeben\b|\bvergab\b|\bvergibt\b|\bbeauftragt\b|\bbeauftragen\b|\berteilt\b|\berhielt(?:en)?\b|"
                        r"\berhält\b|\bzuschlag|\bbeschlie(?:ß|ss)t\b|\bbeschloss|auftragsvergabe|\bvergabe\b")
# Auftrag an ein schon tätiges Büro, nur etwas aufzuzeigen oder vorzulegen (Maßweiler 49/2026: „wird das Ingenieurbüro Dilger beauftragt
# Alternativen aufzuzeigen, wie die Fabrikstraße … ausgebaut werden kann“); Rückblick auf eine frühere Sitzung („In der letzten
# Gemeinderatssitzung am 12.08.2026 wurde der Auftrag … an die Fa. Schottler GmbH … vergeben“, Schweich 49/2026: stand schon in einer
# früheren Ausgabe, hier ohne erkennbaren Auftraggeber)
KEINE_VERGABE_LOKAL = re.compile(r"(?i)\bbeauftragt,?\s+(?:\w+\s+){0,6}?(?:aufzuzeigen|vorzulegen|vorzustellen|einzuholen|darzustellen|"
                                 r"zu\s+prüfen|zu\s+überprüfen|anzufragen)\b|"
                                 r"\bin\s+der\s+(?:letzten|vorigen|vorangegangenen|vergangenen)\s+\w*sitzung|"
                                 # erst angekündigt bzw. ermächtigt (Kröppen 49/2026: „Der Vorsitzende wird diesbezüglich einen Auftrag
                                 # … an die Firma Drozyn … vergeben“; Ruppertsweiler 50/2026: „Der Vorsitzende wurde ermächtigt, den
                                 # entsprechenden Auftrag an die Firma Karl Bath … zu erteilen“)
                                 r"(?:vorsitzende|bürgermeister\w*|verwaltung)\s+wird\b|\bermächtigt\b")
# Widerruf in derselben Ausgabe (Schweich 49/2026, S. 35: „Entgegen der Beschlussfassung … konnte der zur Vergabe vorgeschlagenen Firma
# K+A, Viernheim … der Auftrag nicht erteilt werden“ – S. 29 meldet die Vergabe an „K + A Bau GmbH“)
WIDERRUF = re.compile(r"(?i)nicht\s+(?:erteilt|vergeben|beauftragt|zum\s+zuge)|\baufgehoben\b|zurückgezogen|zurückgenommen")
_RECHTSFORM = re.compile(r"(?i)\b(?:gmbh|mbh|ag|kg|co|gbr|ug|ohg|e\.\s?k|bau|firma|fa|haftungsbeschränkt|inh)\b\.?|[&.,()]")


def teilsaetze(text: str, name: str) -> list[str]:
    """Die Teilsätze mit ``name`` auf der Seite (Satz, dann an „•“, „;“, „ - “ getrennt; trennt das den Namen selbst – „Pecho - der
    Wipfelstürmer“ –, der ganze Satz)."""
    aus = []
    for satz in rs._saetze(text, TOP_GRENZE):
        if name not in satz:
            continue
        teile = TEILSATZ_GRENZE.split(satz)
        k = next((i for i, x in enumerate(teile) if name in x), None)
        if k is None:
            aus.append(_um_den_namen(satz, name))
            continue
        teil = teile[k]
        # Liste nach einem Kopf mit Doppelpunkt („… wurden folgende Aufträge vergeben: - Gipserarbeiten … an die Fa. ASM Putztechnik GmbH
        # aus Hamburg - Trockenbauarbeiten …“, Landstuhl 49/2026): der nächste Kopf davor gehört zum Punkt
        kopf = next((x.rstrip() for x in reversed(teile[:k]) if x.rstrip().endswith(":")), None)
        if kopf is not None and VERB_LOKAL.search(kopf):
            teil = f"{kopf} {teil}"
        aus.append(_um_den_namen(teil, name))
    return aus


# Satzende, das keins ist: Abkürzung davor („Fa. Gangolf“, „Nr. 1“, „i. H. v.“)
_ABK_ENDE = re.compile(r"(?i)(?:\b(?:fa|nr|ca|bzw|str|inkl|zzgl|ggf|gem|dipl|ing|st|co|u|vgl|abs|ggfls|evtl|bzgl|lt|hr|fr|dr|v|h|i|z|b)|\d)$")
_SATZ_ENDE = re.compile(r"[.!?](?=\s+[A-ZÄÖÜ0-9„\"]|\s*$)")


def _um_den_namen(teil: str, name: str, weite: int = 400) -> str:
    """Der Satz um den Namen innerhalb eines (oft langen) Teilsatzes: vom letzten echten Satzende davor bis zum nächsten danach.
    Befund 14.12.2026 (Selters 10/2026): Ohne Satzende liefen Tagesordnungspunkte zu einem „Satz“ zusammen, und ein Ausschlusswort
    aus dem nächsten Punkt verwarf die Vergabe davor."""
    j = teil.find(name)
    if j < 0:
        return teil
    anfang = max(0, j - weite)
    for m in _SATZ_ENDE.finditer(teil, anfang, j):
        if not _ABK_ENDE.search(teil[:m.start()]):
            anfang = m.end()
    ende = min(len(teil), j + len(name) + weite)
    for m in _SATZ_ENDE.finditer(teil, j + len(name), ende):
        if not _ABK_ENDE.search(teil[:m.start()]):
            ende = m.end()
            break
    return teil[anfang:ende].strip()


def lokal_vergeben(text: str, name: str) -> bool:
    """Ein Teilsatz mit dem Namen trägt ein Vergabe-Verb und ist kein Prüfauftrag, Rückblick oder Ausschluss (Gornhausen 50/2026: erst
    „Wirtschaftlichster Bieter ist die Firma Franz Lehnen …“, dann „… beschließt die Auftragsvergabe … an … Franz Lehnen …“)."""
    return any(VERB_LOKAL.search(x) and not KEINE_VERGABE_LOKAL.search(x) and not KEINE_VERGABE.search(x)
               for x in teilsaetze(text, name))


def namens_muster(name: str) -> re.Pattern | None:
    """Kern des Namens ohne Rechtsform, Leerzeichen beliebig („K + A Bau GmbH“ → findet „K+A“); None, wenn kein Kern bleibt."""
    kern_ = re.sub(r"\s+", "", _RECHTSFORM.sub(" ", name))
    if len(re.sub(r"\W", "", kern_)) < 2:
        return None
    return re.compile(r"(?<!\w)" + r"\s*".join(re.escape(c) for c in kern_) + r"(?!\w)")


def widerrufen(seiten_text: list[str], name: str) -> bool:
    """Ein Satz derselben Ausgabe nennt den Auftragnehmer und dass der Auftrag nicht erteilt bzw. aufgehoben wurde."""
    if (m := namens_muster(name)) is None:
        return False
    for text in seiten_text:
        if not WIDERRUF.search(text):
            continue
        for satz in rs._saetze(text, TOP_GRENZE):
            if WIDERRUF.search(satz) and m.search(satz):
                return True
    return False


def vergaben(stelle: Stelle, seiten: list[str]) -> list[Vergabe]:
    """Vergaben mit Auftragnehmer im Heft: Regeln V3, Auftraggeber aus dem Sitzungskopf, Anker je Seite eindeutig."""
    aus: list[Vergabe] = []
    gesehen: dict[str, int] = {}
    texte = [ka.seitentext(s) for s in seiten]
    for t in treffer(seiten):
        if not name_ok(t.auftragnehmer) or KEINE_VERGABE.search(t.satz):
            continue
        if KEINE_VERGABE.search(satz_um(texte[t.seite - 1], t.auftragnehmer)):
            continue  # der gespeicherte Satz ist auf 1.500 Zeichen gekürzt; geprüft wird auch der Satz um den Namen auf der Seite
        if not lokal_vergeben(texte[t.seite - 1], t.auftragnehmer):
            continue  # nur Teilsätze ohne Vergabe-Verb (nur ein Angebot), Prüfauftrag, Rückblick
        if widerrufen(texte, t.auftragnehmer):
            continue
        if t.betrag is None or listenpunkt_ohne_betrag(t.satz, t.auftragnehmer):
            # kein Betrag, oder der gefundene steht erst im nächsten Listenpunkt (Landstuhl 49/2026: Abazi & Kuester bekam den Betrag
            # der folgenden Bodenbelagsarbeiten)
            t = ka.Treffer(t.seite, t.auftragnehmer, t.ort, betrag_nach(t.satz, t.auftragnehmer), t.satz, t.nummer, t.jahr, t.beschluss)
        text = ka.seitentext(seiten[t.seite - 1])
        i = text.find(t.satz[:60])
        davor = ka.seitentext(seiten[t.seite - 2])[-3000:] if t.seite >= 2 else ""
        ag = auftraggeber(stelle, davor + " " + (text[:i + ka._vor_dem_namen(t.satz, t.auftragnehmer)] if i >= 0 else text))
        a = f"s{t.seite}-{ka.anker(t)}"
        gesehen[a] = gesehen.get(a, 0) + 1
        aus.append(Vergabe(t, ag, a if gesehen[a] == 1 else f"{a}-{gesehen[a]}"))
    return aus


def quell_id(ausgabe: str, v: Vergabe) -> str:
    obj = ausgabe.split("_", 1)[0]
    return f"{HOST}/{obj}/{ausgabe}#{v.anker}"


def vergabe_schluessel(stelle: Stelle, v: Vergabe) -> str | None:
    """Dieselbe Vergabe in einer späteren Ausgabe: Auftraggeber, Auftragnehmer und Betrag; ohne Betrag kein Abgleich (zwei Aufträge an
    dieselbe Firma ohne Preis sind häufig, Selters 40/2026)."""
    t = v.treffer
    if t.betrag is None or round(t.betrag) < 100:
        return None
    return f"{stelle.obj}/v/{ka.kern(v.auftraggeber)}|{ka.kern(t.auftragnehmer)}|{round(t.betrag)}"


FENSTER_VOR, FENSTER_NACH = 1200, 600


def fenster(text: str, satz: str) -> str:
    """Volltext: der Beschluss mit Umfeld (Sitzungskopf, Tagesordnungspunkt), nicht die ganze Seite des Hefts."""
    if (f := ka.beschluss_fenster(text, satz)) is not None:
        return f
    i = text.find(satz)
    i = text.find(satz[:60]) if i < 0 else i
    if i < 0:
        return text.strip()
    return text[max(0, i - FENSTER_VOR):i + len(satz) + FENSTER_NACH].strip()


# --- Rohdatei, Parser ------------------------------------------------------------------------------------------------------


def buendel(meta: dict, seite: bytes) -> bytes:
    return ka.buendel(meta, seite, False)


def bekanntmachung_aus_datei(rohdaten: bytes, abgerufen_am: datetime, veroeffentlicht_am: datetime | None = None, **_) -> Bekanntmachung:
    meta, seite, _html = ka.entbuendeln(rohdaten)
    stelle = NACH_OBJ.get(int(meta["obj"]))
    if stelle is None:
        raise ValueError(f"{KENNUNG}: Titel {meta['obj']} ist nicht angebunden")
    text = ka.seitentext("\n".join(pdf_seiten(seite)))
    t = ka.Treffer(meta["seite"], meta["auftragnehmer"], meta.get("ort"), meta.get("betrag"), meta["satz"], meta.get("nummer"),
                   meta.get("jahr"), meta.get("beschluss"))
    rumpf = fenster(text, t.satz)
    nr = t.nummer or t.beschluss
    kopf = [f"Beauftragtes Unternehmen: {t.auftragnehmer}" + (f", {t.ort}" if t.ort else ""), f"Beschluss: {t.satz}",
            f"Fundstelle: {meta['titel']}, Ausgabe {meta['ausgabe_nr']}, Seite {t.seite}" + (f", Beschluss-Nr. {nr}" if nr else "")]
    if ka.NACHTRAG.search(t.satz):
        kopf.insert(0, "Nachtrag zu einem bestehenden Auftrag")
    datum = date.fromisoformat(meta["ausgabe_datum"]) if meta.get("ausgabe_datum") else None
    ti = titel(t, text)
    return h.bekanntmachung(
        rohdaten,
        quelle=KENNUNG,
        quell_id=meta["quell_id"],
        quell_url=meta["url"],
        abgerufen_am=abgerufen_am,
        bekanntmachungsart=_V,
        titel=ti,
        auftraggeber_name=meta["auftraggeber"],
        auftragsart=rs.wb._auftragsart(None, ti, t.satz),
        auftragswert=t.betrag,
        veroeffentlicht_am=veroeffentlicht_am or (datetime(datum.year, datum.month, datum.day, tzinfo=h.BERLIN) if datum else None),
        volltext="\n".join(kopf) + ("\n\n" + rumpf if rumpf else ""),
        volltext_quelle="pdf",
        bundesland=stelle.land,
        land="DE",
    )


# --- Adapter -------------------------------------------------------------------------------------------------------------------


class Gesperrt(RuntimeError):
    """HTTP 403/429 von epaper.wittich.de: der Lauf ruft den Host nicht weiter ab (keine Umgehung)."""


class WittichAdapter(h.ListenAdapter):
    """Titel → neueste Ausgabe → Ausgaben des Jahres (Auftrag je Ausgabe, höchstens ``JE_STELLE_UND_LAUF`` je Titel und Lauf) →
    Vergaben mit Auftragnehmer (je Vergabe eine Rohdatei)."""

    kennung = KENNUNG
    datei_endung = "zip"
    liste_sortiert = False
    abschnitte_einzeln = True
    listen_waechter = False  # nach dem Rückstand liefert eine Liste oft keinen Auftrag (keine neue Ausgabe): kein Umbau der Seite
    leer_ist_fertig = True  # eine Ausgabe ohne Vergabe ist gelesen und erledigt

    def __init__(self, *a, **k) -> None:
        super().__init__(*a, **k)
        self._status = None
        self._fertig: set[str] = set()
        self._gesperrt: str | None = None

    def _get(self, url: str):
        if self._gesperrt:
            raise Gesperrt(f"{HOST} gesperrt ({self._gesperrt}), kein weiterer Abruf in diesem Lauf")
        antwort = self.abrufer.get(url)
        if antwort.status_code in (403, 429):
            self._gesperrt = f"HTTP {antwort.status_code} für {url}"
            raise Gesperrt(self._gesperrt)
        return antwort

    def abschnitte(self) -> Iterable[str | None]:
        return [s.neueste_url for s in STELLEN]

    def seiten(self, abschnitt: str | None, modus: Modus, seit: date | None) -> Iterator[list[h.Eintrag]]:
        stelle = next(s for s in STELLEN if s.neueste_url == abschnitt)
        antwort = self._get(abschnitt)
        h.antwort_pruefen(antwort, f"Titel {stelle.obj}")
        neueste = neueste_ausgabe(antwort.content)
        if neueste is None or neueste[0] != stelle.obj:
            raise RuntimeError(f"Titel {stelle.obj}: keine Ausgabe im Titel der Katalogseite (Umbau?)")
        offen = [a for a in ausgaben(stelle, neueste) if a not in self._fertig][:JE_STELLE_UND_LAUF]
        yield [h.Eintrag(schluessel=a, daten={"obj": stelle.obj, "ausgabe": a, "quell_id_aus_detail": True}) for a in offen]

    def list(self, status, modus, seit=None) -> Iterator[Auftrag]:
        self._status = status
        self._fertig = set(status.fertige_schluessel(self.kennung))
        yield from super().list(status, modus, seit)

    def _heft(self, ausgabe: str) -> tuple[bytes, list[str]] | None:
        """PDF und Seiten der Ausgabe; None, wenn es die Nummer nicht gibt."""
        k = self._get(katalog_url(ausgabe))
        if k.status_code == 404:
            return None
        h.antwort_pruefen(k, f"Katalog {ausgabe}")
        kid = katalog_id(k.content, ausgabe)
        if kid is None:
            return None
        p = self._get(pdf_url(kid))
        h.antwort_pruefen(p, f"PDF {ausgabe}")
        if p.content[:5] != b"%PDF-":
            raise RuntimeError(f"PDF {ausgabe}: kein PDF ({p.headers.get('content-type')})")
        return p.content, pdf_seiten(p.content)

    def _rohdateien(self, stelle: Stelle, ausgabe: str, pdf: bytes, seiten: list[str], doppelt: set[str]) -> list[Rohdatei]:
        datum = ausgabe_datum(seiten[0], ausgabe) if seiten else None
        _, nr, jahr = ausgabe.split("_")
        aus = []
        for v in vergaben(stelle, seiten):
            t = v.treffer
            if t.jahr is not None and t.jahr < JAHR_AB - 1:
                continue  # Rückblicke auf alte Beschlüsse
            vs = vergabe_schluessel(stelle, v)
            if vs and vs in doppelt:
                continue  # dieselbe Vergabe stand schon in einer früheren Ausgabe
            if vs:
                doppelt.add(vs)
            qid = quell_id(ausgabe, v)
            meta = {"quell_id": qid, "obj": stelle.obj, "stelle": stelle.name, "ausgabe": ausgabe, "ausgabe_nr": f"{nr}/{jahr}",
                    "titel": "Amtsblatt " + stelle.name, "url": katalog_url(ausgabe), "seite": t.seite, "auftragnehmer": t.auftragnehmer,
                    "ort": t.ort, "betrag": t.betrag, "satz": t.satz, "nummer": t.nummer, "jahr": t.jahr, "beschluss": t.beschluss,
                    "auftraggeber": v.auftraggeber, "ausgabe_datum": datum.isoformat() if datum else None, "vergabe": vs}
            veroeffentlicht = datetime(datum.year, datum.month, datum.day, tzinfo=h.BERLIN) if datum else None
            aus.append(Rohdatei(quell_id=qid, version=1, inhalt=buendel(meta, ka.pdf_seite(pdf, t.seite)), dateiname=self.dateiname(qid),
                                quell_url=meta["url"], tag=datum or h.heute_berlin(), veroeffentlicht_am=veroeffentlicht))
        return aus

    def fetch(self, auftrag: Auftrag) -> list[Rohdatei]:
        d = auftrag.daten
        stelle = NACH_OBJ[int(d["obj"])]
        heft = self._heft(d["ausgabe"])
        if heft is None:
            return []  # Nummer gibt es nicht (vergangener Jahrgang): erledigt
        neu = self._rohdateien(stelle, d["ausgabe"], heft[0], heft[1], self._fertig)
        if self._status is not None:
            for r in neu:  # Vergabe vermerken: dieselbe in einer späteren Ausgabe wird kein zweiter Eintrag
                meta = json.loads(zipfile.ZipFile(io.BytesIO(r.inhalt)).read("eintrag.json"))
                if meta.get("vergabe"):
                    self._status.fortschritt_setzen(self.kennung, meta["vergabe"], "fertig", 0)
        return neu

    def detail(self, eintrag: h.Eintrag) -> tuple[bytes, str, str]:  # pragma: no cover - fetch ist überschrieben
        raise NotImplementedError

    def einzel_url(self, qid: str, version: int | None = None) -> str:
        return katalog_url(qid.split("#", 1)[0].rsplit("/", 1)[1])

    def einzel_laden(self, qid: str, version: int | None = None) -> tuple[bytes, str]:
        """Golden-Prüfung: Katalogseite und PDF der Ausgabe, darin die Vergabe mit dem Anker der Quell-ID."""
        ausgabe = qid.split("#", 1)[0].rsplit("/", 1)[1]
        stelle = NACH_OBJ[int(ausgabe.split("_", 1)[0])]
        heft = self._heft(ausgabe)
        if heft is None:
            raise RuntimeError(f"{qid}: Ausgabe nicht mehr im Archiv")
        for r in self._rohdateien(stelle, ausgabe, heft[0], heft[1], set()):
            if r.quell_id == qid:
                return r.inhalt, katalog_url(ausgabe)
        raise RuntimeError(f"{qid}: Vergabe nicht mehr in der Ausgabe gefunden")

    def gesamtzahl(self) -> tuple[int, str, int]:
        return 0, f"Amtsblätter LINUS WITTICH, {len(STELLEN)} Verbandsgemeinden: keine Gesamtzahl (Vergaben nur in den Beschlüssen)", 0

    @classmethod
    def parse(cls, rohdaten: bytes, abgerufen_am: datetime, quell_url: str, **kwargs) -> Bekanntmachung:
        return bekanntmachung_aus_datei(rohdaten, abgerufen_am, kwargs.get("veroeffentlicht_am"))
