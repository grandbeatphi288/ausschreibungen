"""Vergabeseiten von Kommunen als Textblöcke, Welle 17 (20.11.2026): ``kommunal-textbloecke``.

Befund der Wellen 15 und 16: Ein Teil der Klasse-A-Kommunen ohne Treffer in der Datenbank veröffentlicht Vergaben und
Ausschreibungen nicht als Links (Detailseite, PDF), sondern als Text auf der Vergabeseite selbst – je Eintrag ein
Akkordeon-Kasten, ein Absatz mit Überschrift oder eine Folge beschrifteter Absätze („Auftragsgegenstand: …“, „Tag der
Veröffentlichung: …“, „Name des beauftragten Unternehmens: …“). Das Gerüst ``kommunal_links`` findet dort nichts.

Je Stelle und Vergabeseite beschreibt eine ``Liste``, wo ein Eintrag beginnt (``kopf``: Regex auf das HTML, z. B.
``<h3 class="accordion-headline"``); ein Eintrag reicht bis zum nächsten Kopf bzw. zum Ende des Bereichs. Aus dem Block
(byte-genau) entstehen Textzeilen (Absätze, Zeilenumbrüche, Tabellenzeilen „Beschriftung: Wert“), aus denen die Felder
über ihre Beschriftungen gelesen werden. Titel: Wert der Beschriftungen in ``Liste.titel`` oder die Kopfzeile. Art: fest
(``Liste.art``), nach der Rubrik-Überschrift über dem Eintrag (``Liste.rubrik``/``art_muster``) oder aus dem Text (ex post
bei beauftragtem Unternehmen bzw. Zuschlag, ex ante bei beabsichtigter Ausschreibung).

Quell-ID ``<host><Pfad der Vergabeseite>#<JJJJ-MM-TT>-<Titel als Kennwort>`` (ohne Datum, wenn der Eintrag keines nennt;
gleicht er einem anderen Eintrag derselben Seite, mit „-2“ usw.). Ändert eine Kommune den Text eines Eintrags, entsteht eine
neue Version derselben Quell-ID; ändert sie Titel oder Datum, eine neue Quell-ID.

Rohdatei ist ein ZIP: ``seite.url`` (Vergabeseite), ``schluessel.txt`` (Quell-ID), ``block.html`` (der Eintrag byte-genau
aus der Seite) und, wo die Liste Rubriken hat, ``rubrik.html`` (die Rubrik-Überschrift byte-genau). PDFs, auf die der
Block verweist (Winnweiler „Hier zum Download“), sind Begleitdateien.

Welle 18, Rest (23.11.2026): Vergaben als Tabelle, eine Zeile je Auftrag (``Liste.tabelle``). Der Eintrag ist die
Tabellenzeile, ihre Zellen tragen die Spaltenköpfe der ersten Zeile als Beschriftung („Auftragsgegenstand: …“); die
Kopfzeile kommt byte-genau als ``kopf.html`` in die Rohdatei. Die Spaltenköpfe zählen für die Art wie eine Rubrik (Belm:
„Ausführungszeitpunkt“ = ex ante). Seiten, die nur mit ihrer Abfrage Inhalt liefern (iKISS Kappeln), tragen sie im Pfad
der Liste und in der Quell-ID.
"""

from __future__ import annotations

import hashlib
import html as html_modul
import io
import re
import zipfile
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from datetime import date, datetime
from urllib.parse import unquote, urljoin, urlsplit

from ausschreibungen.crawler import begleit
from ausschreibungen.crawler import html_hilfen as h
from ausschreibungen.crawler import kommunal_ceasy as kc
from ausschreibungen.crawler import kommunal_dvv as kd
from ausschreibungen.crawler import kommunal_weblication as wb
from ausschreibungen.crawler.basis import Modus
from ausschreibungen.model.schema import Bekanntmachung

KENNUNG = "kommunal-textbloecke"
ZIP_ZEIT = (2026, 1, 1, 0, 0, 0)
_A, _V, _P = "auftragsbekanntmachung", "vergabebekanntmachung", "vorinformation"

# Beschriftungen (Regex ohne Doppelpunkt; davor optional „a)“ bzw. „I.“)
AUFTRAGGEBER = (r"(?:Name und Anschrift des |Name des )?(?:[Öö]ffentliche[rn]? )?Auftraggeber[s]?(?:\s*\(Vergabestelle\))?",)
DATUM = (r"Ver[öo]ffentlicht\s+(?:am|ab)", r"Tag der Ver[öo]ffentlichung", r"Datum")
NUMMER = (r"Vergabenummer", r"Vergabe-?\s*Nr\.?")
VERFAHREN_LABEL = r"(?:Gewähltes |gewähltes )?Vergabeverfahren|Vergabeart|Verfahrensart"


@dataclass(frozen=True)
class Liste:
    pfad: str
    kopf: str  # Regex auf das HTML: Anfang eines Eintrags
    bereich: tuple[str, str] | None = None  # Regex Anfang/Ende des Teils der Seite mit den Einträgen
    titel: tuple[str, ...] = ()  # Beschriftungen für den Titel, die erste mit Wert gilt; leer: Kopfzeile
    titel_zusatz: str | None = None  # Beschriftung, deren Wert mit „ – “ angehängt wird (Steimbke: Ort der Ausführung)
    titel_vorspann: str | None = None  # Regex am Anfang des Titels, der wegfällt (Kirchlinteln „VOB - Freihändige Vergabe - “)
    rubrik: str | None = None  # Regex auf die ganze Rubrik-Überschrift (letzte vor dem Eintrag)
    art: str | None = None
    art_muster: tuple[tuple[str, str], ...] = ()  # (Regex auf Rubrik und Kopfzeile, Art), vor den Regeln für den Text
    auftraggeber: tuple[str, ...] = AUFTRAGGEBER  # leer: immer die Stelle (Murrhardt nennt das Stadtbauamt mit Telefon)
    ausschluss: str | None = None  # Regex auf Titel und Kopfzeile
    # Welle 18: Regex, ab dem der Rest des Titels wegfällt (Brüggen „… wurde an die Firma … erteilt.“, Bad Salzdetfurth
    # „…, Auftragnehmer: …, Vergabedatum: …“)
    titel_nachspann: str | None = None
    # Welle 18, Rest (23.11.2026): Vergaben als Tabelle, eine Zeile je Auftrag (Helgoland, Niedernwöhren, Aichwald …). Mit
    # ``tabelle`` ist jede Datenzeile einer Tabelle im Bereich ein Eintrag; ``kopf`` wählt die Tabellen über ihre erste
    # Zeile (Spaltenköpfe), die als Beschriftungen der Zellen gilt („Auftragsgegenstand: …“). Eine Zeile, in der nur die
    # erste Zelle gefüllt ist, gruppiert die folgenden Zeilen (VG Rüdesheim: Maßnahme über den Gewerken) und gilt für sie
    # als Rubrik; mit ``titel_rubrik`` steht sie vor dem Titel.
    tabelle: bool = False
    titel_rubrik: bool = False
    # Welle 18, Rest: Regex auf die Textzeilen für das Veröffentlichungsdatum, wenn es nicht allgemein beschriftet ist; die
    # erste passende Zeile liefert das erste Datum TT.MM.JJJJ im Treffer (Helgoland „Publikation: …“, Niedernwöhren
    # „Datum der Auftragsvergabe: …“, Verwaltungsportal-Bekanntmachung „19.02.2026 - Öffentliche Ausschreibung …“)
    datum_muster: str | None = None
    # 25.11.2026 (Wasserverband Nordangeln, Ninja Tables): Spaltennamen für Tabellen, deren erste Zeile leer ist; sie gelten
    # statt der Kopfzeile als Beschriftungen der Zellen. Leer: die Kopfzeile der Tabelle.
    spalten: tuple[str, ...] = ()
    # 25.11.2026 (Edewecht): Regex auf den ganzen Text des Eintrags, der passen muss; sonst fällt er weg (Beiträge mit
    # dem nie gepflegten Status „offen“ ohne Datum, nur die mit Auftragnehmer sind belegte Vergaben)
    pflicht: str | None = None
    # 28.11.2026 (Löcknitz-Penkun): der Zusatz entfällt, wenn der Titel ihn schon enthält (Kopf „Gemeinde Grambow –
    # Errichtung von zwei Löschwasserbrunnen“, Auftragsgegenstand „Errichtung von zwei Löschwasserbrunnen“). Nur je Liste,
    # damit sich die Quell-IDs der bestehenden Stellen mit Zusatz nicht ändern
    zusatz_ohne_wiederholung: bool = False
    # 28.11.2026 (Amt Föhr-Amrum, Verwaltungsportal-Bekanntmachungen): je Körperschaft eine Überschrift über ihrer Tabelle;
    # der Auftraggeber ist die Rubrik, umgeschrieben über (Regex auf den Rubriktext, Vorlage für ``Match.expand``), die erste
    # passende Regel gilt
    auftraggeber_rubrik: tuple[tuple[str, str], ...] = ()
    # 28.11.2026 (Föhr-Amrum): Pfad für die Quell-ID statt des Pfads der Seite; Hauptseite und Archiv tragen denselben, damit
    # ein Eintrag beim Umzug ins Archiv seine Quell-ID behält
    quell_pfad: str | None = None
    # 29.11.2026 (Haselünne „Maßnahme: Sanierung des Dachstuhls …“): Regex am Anfang der Rubrik, der wegfällt, wenn sie mit
    # ``titel_rubrik`` vor dem Titel steht
    rubrik_vorspann: str | None = None
    # 29.11.2026 (Haselünne): lange Maßnahmen, deren Gewerke sich erst nach den 80 Zeichen des Kennworts unterscheiden; die
    # Quell-ID endet dann auf die Prüfsumme des ganzen Titels statt auf eine Zählung nach der Reihenfolge der Seite
    schluessel_pruefsumme: bool = False
    # Welle 39 (29.11.2026, VG Montabaur): die erste Zeile der Tabelle ist die Maßnahme (eine Zelle über alle Spalten), die Spaltenköpfe
    # stehen in der zweiten; die Maßnahme gilt für alle Zeilen als Rubrik
    titelzeile: bool = False
    ende: str | None = None  # Regex auf das HTML des Eintrags: ab dem Treffer gehört der Rest nicht mehr dazu (Oberreichenbach, Langenbrettach)
    # Regex mit Gruppe 1 auf den Text der Rubrik, die erste passende gilt; sonst der ganze Rubriktext (Oberreichenbach: Maßnahme
    # im Vorspann des Kastens, ohne Maßnahme der Ort)
    rubrik_gruppe: tuple[str, ...] = ()
    rubrik_im_text: bool = False  # Angaben der Rubrik (Verfahren, Ort) gehören zum Text des Eintrags
    titel_html: str | None = None  # Regex auf das HTML des Eintrags, Gruppe 1 ist der Titel (Reutlingen ``<em>…</em>`` mit dem Gewerk)
    auftraggeber_text: tuple[tuple[str, str], ...] = ()  # (Regex auf den Text, Auftraggeber): Eigenbetriebe der Stelle
    # Welle 52 (03.12.2026, Stadtwerke Schwerin): Regex auf das HTML einer Tabellenzeile; die Treffer fallen vor dem Lesen weg
    # (Spaltenbeschriftung für Handys ``<span class="th-mobile …">Bezeichnung</span>`` in jeder Zelle). Die Rohdatei bleibt byte-genau
    zelle_ohne: str | None = None
    # Welle 54 (04.12.2026, Wilhelmshaven „7. Oktober 2026“): ``datum_muster`` trifft auch ein Datum mit Monatsnamen. Es gilt nur
    # als Veröffentlichung, nicht in der Quell-ID (die bestehenden Einträge behalten ihre Quell-ID ohne Datum)
    datum_lang: bool = False
    # Welle 54 (Stadtwerke Neustadt in Holstein, Elementor „price-table“): die Tabelle steht spaltenweise, je Spalte ein Block mit
    # Kopf und Werten. (Regex auf einen Spaltenblock, Regex mit Gruppe 1 = Kopf, Regex mit Gruppe 1 = Wert); Wert i aller Spalten
    # ist eine Zeile, sie wird wie eine Tabellenzeile gelesen (Rohdatei: daraus gebaute ``<tr>`` für Kopf und Zeile)
    spalten_bloecke: tuple[str, str, str] | None = None
    # Befund 15.12.2026 (Weissach im Tal): (Regex auf den Text des Eintrags, Art), vor ``art`` und ``art_muster``; die erste passende
    # Regel gilt. Dieselbe Liste trägt Ankündigungen und, mit „Vergabe an: <Firma>“ nachgetragen, vergebene Aufträge
    art_text: tuple[tuple[str, str], ...] = ()
    # Befund 17.12.2026 (Schrozberg, Neuenstadt, Weilheim an der Teck, Trochtelfingen; 98 Vergaben der Nacht 16./17.12. ohne Auftragnehmer):
    # Beschriftungen, deren Wert das beauftragte Unternehmen ist („Firma: Fa. Meyer Landschaftsbau GmbH, Weihenzell“, „Unternehmen:“ /
    # „Algeco GmbH, Max-Planck-Straße 15, 72800 Eningen u. A.“); die erste mit Wert gilt
    unternehmen: tuple[str, ...] = ()
    # (Regex auf die Zeile, ab der gesucht wird, oder None; Regex auf eine Zeile mit Gruppe ``n`` bzw. ``n2`` = Unternehmen): je Treffer ein
    # Unternehmen, die Postleitzahl mit Ort aus den nächsten Zeilen (Trochtelfingen: Tabelle „Auftragsgegenstand | Name des beauftragten
    # Unternehmens“, Winterdienst „- Bart Bau GbR, Am Kressenberg 16, 72818 Trochtelfingen“; Weilheim: Zeile „Sindlinger GmbH, 73235 …“)
    unternehmen_zeile: tuple[tuple[str | None, str], ...] = ()
    # 20.12.2026 (SWG Schweinfurt): Regex auf das HTML des Eintrags, Gruppe 1 ist die Angebotsfrist als ISO-Zeitpunkt
    # (``<time datetime="2027-01-26T12:45:00+01:00">``); der sichtbare Text nennt nur den Tag, ohne Beschriftung
    frist_html: str | None = None
    # 20.12.2026 (SWG Schweinfurt): Regex auf das HTML des Eintrags, Gruppe 1 (Ort der Ausführung, unbeschriftet) wird mit „ – “ angehängt
    titel_orte_html: str | None = None


def unternehmen_zeilen(liste: Liste, z: list[str]) -> list[str]:
    """„Beauftragtes Unternehmen: …“ je Unternehmen aus ``unternehmen`` und ``unternehmen_zeile`` (siehe ``Liste``); leer ohne Treffer."""
    aus: list[str] = []
    for muster in liste.unternehmen:
        if (w := wert(z, muster)) and re.search(r"[A-Za-zÄÖÜäöü]{2}", w):
            aus.append(w.strip(" ,;"))
            break
    for ab, muster in liste.unternehmen_zeile:
        rx = re.compile(muster)
        start = next((i + 1 for i, x in enumerate(z) if re.search(ab, x)), None) if ab else 0
        if start is None:
            continue
        for i in range(start, len(z)):
            if (m := rx.match(z[i])) is None:
                continue
            name = (m.groupdict().get("n") or m.groupdict().get("n2") or "").strip(" ,;-–")
            if not name:
                continue
            if not re.search(r"\b\d{5}\s+\S", name):
                for folge in z[i + 1:i + 4]:
                    if rx.match(folge):
                        break
                    if re.match(r"(?:D-)?\d{5}\s+[A-ZÄÖÜ]", folge):
                        name = f"{name}, {folge.strip()}"
                        break
            aus.append(name)
    return [f"Beauftragtes Unternehmen: {n}" for n in dict.fromkeys(aus)]


@dataclass(frozen=True)
class Stelle:
    host: str
    name: str
    land: str
    listen: tuple[Liste, ...]
    www: bool = True
    http: bool = False  # 25.11.2026 (GUV Schwarza/Königseer Rinne): die Site antwortet nur über http (TLS-Fehler über https)

    @property
    def basis(self) -> str:
        schema = "http" if self.http else "https"
        return f"{schema}://www.{self.host}" if self.www else f"{schema}://{self.host}"


@dataclass
class Block:
    schluessel: str  # Quell-ID
    titel: str
    kopfzeile: str
    datum: date | None
    fragment: bytes
    rubrik: bytes | None
    zeilen: list[str]
    kopf: bytes | None = None  # Tabellen: die Zeile mit den Spaltenköpfen, byte-genau


# --- Text und Felder ----------------------------------------------------------------------------

_ZEILENENDE = re.compile(rb"<br\s*/?>|</(?:p|div|li|h[1-6]|tr|dt|dd|table|ul|ol|section|article|button|summary|figure)\s*>|<(?:p|li|tr|h[1-6])\b[^>]*>", re.I)
_TRENNER = re.compile(r"^[_\-–=*·. ]{3,}$")


def zeilen(fragment: bytes) -> list[str]:
    """Textzeilen eines Blocks: Absätze, Listenpunkte, Überschriften und Zeilenumbrüche je eine Zeile, Tabellenzeilen
    „erste Zelle: übrige Zellen“; Trennlinien (``____``, ``---``) fallen weg."""
    t = re.sub(rb"<(script|style|svg)\b.*?</\1\s*>", b" ", fragment, flags=re.S | re.I)
    # Absätze und Umbrüche innerhalb einer Tabellenzeile (Kindelbrück ``<td><p>Art und Umfang …</p></td>``) bleiben in der Zeile
    t = re.sub(rb"<tr\b.*?</tr\s*>", lambda m: re.sub(rb"<br\s*/?>|</?(?:p|div)\b[^>]*>", b" ", m.group(0), flags=re.I), t, flags=re.S | re.I)
    t = re.sub(rb"</t[dh]\s*>\s*<t[dh]\b[^>]*>", b"\x1f", t, flags=re.I)  # Zellgrenze in einer Zeile
    t = _ZEILENENDE.sub(b"\n", t)
    text = t.decode("utf-8", "replace")
    text = html_modul.unescape(re.sub(r"<(?:[^>\"']|\"[^\"]*\"|'[^']*')*>", " ", text)).replace("\xa0", " ")
    text = re.sub(r"[­​‌‍⁠﻿]", "", text)
    aus = []
    for roh in text.split("\n"):
        zellen = [h.norm(z) or "" for z in roh.split("\x1f")]
        zellen = [z for z in zellen if z]
        if not zellen:
            continue
        z = zellen[0] if len(zellen) == 1 else f"{zellen[0].rstrip(':')}: {' '.join(zellen[1:])}"
        if not _TRENNER.match(z):
            aus.append(z)
    return aus


_ZELLE = re.compile(rb"<t([hd])\b[^>]*>(.*?)</t\1\s*>", re.I | re.S)
_ZEILE = re.compile(rb"<tr\b.*?</tr\s*>", re.I | re.S)


def _zelltext(zelle: bytes) -> str:
    t = re.sub(rb"<br\s*/?>|</?(?:p|div|li)\b[^>]*>", b" ", zelle, flags=re.I)
    t = re.sub(rb"<(script|style)\b.*?</\1\s*>", b" ", t, flags=re.S | re.I)
    text = html_modul.unescape(re.sub(r"<(?:[^>\"']|\"[^\"]*\"|'[^']*')*>", " ", t.decode("utf-8", "replace")))
    text = re.sub(r"[­​‌‍⁠﻿]", "", text.replace("\xa0", " "))
    return h.norm(text) or ""


def zellen(zeile: bytes) -> list[str]:
    return [_zelltext(m.group(2)) for m in _ZELLE.finditer(zeile)]


def tabellen_zeilen(kopf: bytes, zeile: bytes, spalten: tuple[str, ...] = ()) -> list[str]:
    """Welle 18, Rest: Textzeilen einer Tabellenzeile, je Zelle „Spaltenkopf: Wert“ (leere Zellen und „-“ fallen weg;
    ohne Spaltenkopf nur der Wert). Silbentrennung im Kopf („Auftrags- gegenstand“) wird zusammengezogen. ``spalten``
    (``Liste.spalten``) ersetzt die Köpfe einer leeren Kopfzeile."""
    koepfe = list(spalten) or [re.sub(r"(?<=[a-zäöüß])- (?!und\b|oder\b|bzw\b|sowie\b)(?=[a-zäöüß])", "", k).rstrip(" :") for k in zellen(kopf)]
    aus = []
    for i, wert_ in enumerate(zellen(zeile)):
        if not wert_ or wert_ in ("-", "–"):
            continue
        k = koepfe[i] if i < len(koepfe) else ""
        aus.append(f"{k}: {wert_}" if k else wert_)
    return aus


_LABEL_ALLGEMEIN = re.compile(r"^(?:[a-z]\d?\)\s*|[IVX]+\.\s*)?[A-ZÄÖÜa-zäöü][^:]{1,60}:\s*$")


def _ist_label(z: str) -> bool:
    return bool(_LABEL_ALLGEMEIN.match(z))


def wert(zeilen_: list[str], muster: str) -> str | None:
    """Wert hinter der ersten Beschriftung ``muster``: auf derselben Zeile hinter dem Doppelpunkt oder (Beschriftung als
    eigene Zeile, mit oder ohne Doppelpunkt) die nächste Zeile, sofern sie nicht selbst eine Beschriftung ist."""
    for i, z in enumerate(zeilen_):
        m = re.match(rf"^(?:[a-z]\d?\)\s*|[IVX]+\.\s*)?(?:{muster})\s*(?::\s*(.*)|$)", z, re.I)
        if not m:
            continue
        w = (m.group(1) or "").strip()
        if not w and i + 1 < len(zeilen_) and not _ist_label(zeilen_[i + 1]):
            w = zeilen_[i + 1]
        if w:
            return w
    return None


# „Schiltach, den 30.10.2026“; Welle 18: kein Wochentag (Gutach „Dienstag, 09.06.2026 um 10:00“ ist die Angebotseröffnung)
DATUM_ORT = re.compile(r"^(?!(?:Montag|Dienstag|Mittwoch|Donnerstag|Freitag|Samstag|Sonntag|Mo|Di|Mi|Do|Fr|Sa|So)\.?,)"
                       r"[A-ZÄÖÜ][\w .()/-]{1,40},\s*(?:den\s*)?(\d{1,2}\.\s?\d{1,2}\.\s?\d{4})")
DATUM_ALLEIN = re.compile(r"^(\d{1,2}\.\d{1,2}\.\d{4})$")


# 29.11.2026 (Freigabe des Nutzers, docs/datum-belege-2026-11-29.md): das Datum dieser Stellen ist der Tag des Auftrags („Auftragsdatum“,
# „Datum der Auftragsvergabe“) bzw. der Erstellung („Erstellt am“). Es bleibt in der Quell-ID und im Text
# 01.12.2026 („Nur Titel-Datum leeren“): Datum ohne Erklärung in der Überschrift
OHNE_DATUM = frozenset({"edewecht.de", "sg-niedernwoehren.de", "lg-buttstaedt.de", "amt-loecknitz-penkun.de", "altheim-info.de", "bezirk-schwaben.de",
                        # Welle 53: catalysis.de Zuschlagsdatum im Kopf, entsorgung.luebeck.de „Information zur Auftragsvergabe vom …“
                        # (Tag der Vergabe, steht teils unter einem späteren Monat), hhva.de Spalte „Datum“ ohne Erklärung
                        "catalysis.de", "entsorgung.luebeck.de", "hhva.de",
                        # 16.12.2026: schrozberg.de Spalte „Datum“ ohne Erklärung unter „Aktuell wurden folgende Aufträge vergeben“
                        "schrozberg.de"})


_MONATE = {m: i for i, m in enumerate(("januar", "februar", "märz", "april", "mai", "juni", "juli", "august", "september",
                                       "oktober", "november", "dezember"), start=1)}


def _datum_lang(zeilen_: list[str], muster: str) -> date | None:
    """Welle 54: erstes Datum „7. Oktober 2026“ im Treffer der ersten passenden Zeile (``Liste.datum_lang``)."""
    for z in zeilen_:
        if (m := re.search(muster, z, re.I)) and (d := re.search(r"(\d{1,2})\.\s*([A-Za-zäÄ]+)\s+(20\d\d)", m.group(0))):
            if (monat := _MONATE.get(d.group(2).lower())):
                try:
                    return date(int(d.group(3)), monat, int(d.group(1)))
                except ValueError:
                    return None
    return None


def veroeffentlichung(zeilen_: list[str], muster: str | None, host: str, ordnertag: datetime | None = None,
                      lang: bool = False) -> datetime | None:
    """Veröffentlichung eines Blocks: das Datum des Blocks, wenn es eine ist. Tag der Erteilung (Kirchlinteln „(erteilt am …“),
    Unterschrift („Schiltach, den …“) und die Stellen in ``OHNE_DATUM`` sind keine; dann gilt auch der Ordnertag nicht, denn
    er trug bisher dieses Datum. Ohne Datum im Block der Ordnertag (Liste der Quelle). ``lang``: ``Liste.datum_lang``."""
    if lang and muster and host not in OHNE_DATUM and (d := _datum_lang(zeilen_, muster)):
        return kd._berlin(d)
    datum, echt = datum_mit_art(zeilen_, muster)
    if datum is None:
        return None if host in OHNE_DATUM else ordnertag
    return kd._berlin(datum) if echt and host not in OHNE_DATUM else None


def datum_des_blocks(zeilen_: list[str], muster: str | None = None) -> date | None:
    """Datum des Blocks gleich welcher Art, für die Quell-ID (``datum_mit_art``)."""
    return datum_mit_art(zeilen_, muster)[0]


def datum_mit_art(zeilen_: list[str], muster: str | None = None) -> tuple[date | None, bool]:
    """Veröffentlichung: beschriftet („Veröffentlicht am“, „Tag der Veröffentlichung“, „Datum“, auch in Klammern wie bei
    Kirchlinteln „(veröffentlicht am 02.11.2026 / 02.05.2027)“), sonst ein Datum allein in den ersten Zeilen (Immendingen,
    Spaichingen) oder Ort und Datum am Ende („Schiltach, den 30.10.2026“, „Winnweiler, 06.11.2026gez. …“). Mit ``muster``
    (``Liste.datum_muster``) gilt zuerst das erste Datum im Treffer der ersten passenden Zeile."""
    if muster:
        for z in zeilen_:
            if (m := re.search(muster, z, re.I)) and (d := re.search(r"\d{1,2}\.\d{1,2}\.\d{4}", m.group(0))):
                return h.datum_de(d.group(0)), True
    text = "\n".join(zeilen_)
    # Kirchlinteln ältere Einträge „(erteilt am 25.06.2026 / 25.12.2026)“: Tag der Erteilung, ab dem veröffentlicht wird
    # Welle 18 (Sömmerda): auch „Datum der Veröffentlichung:“ (kam in den Seiten der Welle 17 nicht vor, Quell-IDs unverändert)
    m = re.search(r"(?:Ver[öo]ffentlicht\s+(?:am|ab)|Tag der Ver[öo]ffentlichung|Datum der Ver[öo]ffentlichung|^Datum|\(erteilt am)\s*:?\s*(\d{1,2}\.\d{1,2}\.\d{4})",
                  text, re.I | re.M)
    if m:
        return h.datum_de(m.group(1)), not m.group(0).lower().startswith("(erteilt")
    for z in zeilen_[:3]:
        if d := DATUM_ALLEIN.match(z):
            return h.datum_de(d.group(1)), True
    for z in reversed(zeilen_):
        if d := DATUM_ORT.match(z):
            return h.datum_de(re.sub(r"\s", "", d.group(1))), False  # Datum der Unterschrift
    return None, False


def kennwort(text: str) -> str:
    t = text.lower()
    for a, b in (("ä", "ae"), ("ö", "oe"), ("ü", "ue"), ("ß", "ss")):
        t = t.replace(a, b)
    return re.sub(r"[^a-z0-9]+", "-", t).strip("-")[:80].strip("-") or "eintrag"


def _titel(liste: Liste, z: list[str], rubrik: bytes | None = None, fragment: bytes = b"") -> str:
    titel = next((w for muster in liste.titel if (w := wert(z, muster))), None) or (z[0] if z else "")
    if liste.titel_html and (m := re.search(liste.titel_html.encode(), fragment, re.I | re.S)) and (w := _zelltext(m.group(1))):
        titel = w
    if liste.titel_orte_html and (m := re.search(liste.titel_orte_html.encode(), fragment, re.I | re.S)) and (w := _zelltext(m.group(1))):
        titel = f"{titel} – {w}"
    if liste.titel_vorspann and (v := re.match(liste.titel_vorspann, titel, re.I)) and titel[v.end():].strip():
        titel = titel[v.end():].strip()
    if liste.titel_nachspann and (v := re.search(liste.titel_nachspann, titel, re.I)) and titel[:v.start()].strip():
        titel = titel[:v.start()].strip()
    if liste.titel_zusatz and (zusatz := wert(z, liste.titel_zusatz)):
        # Welle 27 (Hohe Börde „Los 27 TischlerarbeitenOrt der Ausführung: …“): der Nachspann gilt auch für den Zusatz
        if liste.titel_nachspann and (v := re.search(liste.titel_nachspann, zusatz, re.I)) and zusatz[:v.start()].strip():
            zusatz = zusatz[:v.start()].strip()
        if not (liste.zusatz_ohne_wiederholung and h.norm(zusatz).lower() in h.norm(titel).lower()):
            titel = f"{titel} – {zusatz}"
    if liste.titel_rubrik and rubrik is not None and (gruppe := " ".join(zeilen(rubrik))):
        gruppe = next((m.group(1).strip() for muster in liste.rubrik_gruppe if (m := re.search(muster, gruppe, re.I))), gruppe)
        if liste.rubrik_vorspann and (v := re.match(liste.rubrik_vorspann, gruppe, re.I)) and gruppe[v.end():].strip():
            gruppe = gruppe[v.end():].strip()
        titel = f"{gruppe} – {titel}"
    return h.norm(titel.strip(" -–:→›»")) or titel  # Kernen: Pfeil des Akkordeon-Knopfs


# --- Vergabeseite -------------------------------------------------------------------------------


def _bereich(roh: bytes, liste: Liste) -> tuple[int, int]:
    von, bis = 0, len(roh)
    if liste.bereich:
        anfang = re.search(liste.bereich[0].encode(), roh, re.I | re.S)
        if anfang:
            ende = re.search(liste.bereich[1].encode(), roh[anfang.end():], re.I | re.S)
            von, bis = anfang.start(), (anfang.end() + ende.start() if ende else len(roh))
    return von, bis


def _tabellenzeilen(roh: bytes, von: int, bis: int, liste: Liste) -> Iterator[tuple[int, bytes, bytes, bytes | None]]:
    """Welle 18, Rest: (Position, Zeile, Kopfzeile, Gruppenzeile) je Datenzeile der Tabellen im Bereich, deren erste
    Zeile auf ``liste.kopf`` passt."""
    for t in re.finditer(rb"<table\b.*?</table\s*>", roh[von:bis], re.I | re.S):
        zeilen_ = list(_ZEILE.finditer(t.group(0)))
        if not zeilen_ or not re.search(liste.kopf.encode(), zeilen_[1 if liste.titelzeile and len(zeilen_) > 1 else 0].group(0), re.I | re.S):
            continue
        gruppe = zeilen_[0].group(0) if liste.titelzeile else None
        if liste.titelzeile and len(zeilen_) < 2:
            continue
        kopf = zeilen_[1 if liste.titelzeile else 0].group(0)
        breite = len(zellen(kopf))
        for z in zeilen_[2 if liste.titelzeile else 1:]:
            werte = zellen(z.group(0))
            if breite > 2 and werte and werte[0] and not any(werte[1:]) and len(werte) > 1:
                gruppe = z.group(0)  # VG Rüdesheim: Maßnahme, darunter die Gewerke
                continue
            yield von + t.start() + z.start(), z.group(0), kopf, gruppe


def _spalten_zeilen(roh: bytes, von: int, bis: int, liste: Liste) -> Iterator[tuple[int, bytes, bytes]]:
    """Welle 54: (Position, Zeile, Kopfzeile) aus spaltenweisen Blöcken (``liste.spalten_bloecke``), als ``<tr>`` gebaut."""
    block, kopf_m, wert_m = (x.encode() for x in liste.spalten_bloecke)
    spalten = []
    for m in re.finditer(block, roh[von:bis], re.I | re.S):
        k = re.search(kopf_m, m.group(0), re.I | re.S)
        spalten.append((von + m.start(), k.group(1).strip() if k else b"",
                        [w.group(1).strip() for w in re.finditer(wert_m, m.group(0), re.I | re.S)]))
    if not spalten:
        return
    kopf = b"<tr>" + b"".join(b"<th>" + k + b"</th>" for _, k, _ in spalten) + b"</tr>"
    for i in range(max(len(w) for _, _, w in spalten)):
        zeile = b"<tr>" + b"".join(b"<td>" + (w[i] if i < len(w) else b"") + b"</td>" for _, _, w in spalten) + b"</tr>"
        yield spalten[0][0], zeile, kopf


def _ohne(html: bytes, liste: Liste) -> bytes:
    """Welle 52: HTML der Tabellenzeile ohne die Treffer von ``liste.zelle_ohne``."""
    return re.sub(liste.zelle_ohne.encode(), b"", html, flags=re.I | re.S) if liste.zelle_ohne else html


def _bis_ende(fragment: bytes, liste: Liste) -> bytes:
    m = re.search(liste.ende.encode(), fragment, re.I | re.S) if liste.ende else None
    return ohne_fuss(fragment[: m.start()] if m else fragment)


# Volltext-Stichprobe 08.12.2026: der letzte Block einer Seite lief bei rund 30 Stellen bis in die Fußzeile (Kontakt, Öffnungszeiten,
# Impressum), wenn der Bereich kein Ende hatte. Ein Block endet deshalb spätestens am Fuß der Seite.
# Nur der Fuß der Seite: ``<footer>`` ohne Angaben, mit Rolle „contentinfo“ oder mit der Klasse/ID „footer“ (auch „page-footer“ u. ä.);
# kleine ``<footer>`` in Beiträgen und Bildern („entry-footer“, „image-copyright-footer“, Helbra/Hirrlingen) zählen nicht.
_FUSS_NAME = rb"(?:page-|site-|main-|global-|content_|content-|seiten-)?(?:footer|fusszeile|fussbereich)"
FUSS = re.compile(rb"<footer\s*>|<footer\b[^>]*\brole\s*=\s*[\"']contentinfo|</main\s*>"
                  rb"|<(?:footer|div|section|aside)\b[^>]*\b(?:id|class)\s*=\s*[\"'](?:[^\"']*\s)?" + _FUSS_NAME + rb"[\s\"']", re.I)


def ohne_fuss(fragment: bytes) -> bytes:
    m = FUSS.search(fragment, 1)
    return fragment[: m.start()] if m else fragment


def bloecke(roh: bytes, seiten_url: str, liste: Liste) -> list[Block]:
    """Einträge einer Vergabeseite in Reihenfolge der Seite."""
    von, bis = _bereich(roh, liste)
    rubriken = [(m.start(), m.group(0)) for m in re.finditer(liste.rubrik.encode(), roh, re.I | re.S)] if liste.rubrik else []
    praefix = f"{host_kurz(seiten_url)}{liste.quell_pfad or _pfad(seiten_url)}"
    if liste.spalten_bloecke:
        kandidaten = [(a, fragment, kopf, None) for a, fragment, kopf in _spalten_zeilen(roh, von, bis, liste)]
    elif liste.tabelle:
        kandidaten = [(a, fragment, kopf, gruppe if gruppe is not None else next((r for pos, r in reversed(rubriken) if pos < a), None))
                      for a, fragment, kopf, gruppe in _tabellenzeilen(roh, von, bis, liste)]
    else:
        starts = [m.start() for m in re.finditer(liste.kopf.encode(), roh[von:bis], re.I | re.S)]
        kandidaten = [(von + s, _bis_ende(roh[von + s:(von + starts[i + 1] if i + 1 < len(starts) else bis)], liste), None,
                       next((r for pos, r in reversed(rubriken) if pos < von + s), None)) for i, s in enumerate(starts)]
    aus: list[Block] = []
    gesehen: dict[str, int] = {}
    for _, fragment, kopf, rubrik in kandidaten:
        z = tabellen_zeilen(kopf, _ohne(fragment, liste), liste.spalten) if kopf is not None else zeilen(fragment)
        if not z:
            continue
        titel = _titel(liste, z, rubrik, fragment)
        if not titel or (liste.ausschluss and re.search(liste.ausschluss, f"{titel} {z[0]}", re.I)):
            continue
        if liste.pflicht and not re.search(liste.pflicht, "\n".join(z), re.I | re.M):
            continue
        datum = datum_des_blocks(z, liste.datum_muster)
        basis = f"{datum.isoformat()}-{kennwort(titel)}" if datum else kennwort(titel)
        if liste.schluessel_pruefsumme:
            basis = f"{basis[:60].strip('-')}-{hashlib.sha1(titel.encode()).hexdigest()[:8]}"
        gesehen[basis] = gesehen.get(basis, 0) + 1
        schluessel = f"{praefix}#{basis}" + (f"-{gesehen[basis]}" if gesehen[basis] > 1 else "")
        aus.append(Block(schluessel, titel, z[0], datum, fragment, rubrik, z, kopf))
    return aus


def host_kurz(url: str) -> str:
    return urlsplit(url).netloc.lower().removeprefix("www.")


def _pfad(url: str) -> str:
    """Pfad der Vergabeseite (entschlüsselt), Welle 18, Rest: mit Abfrage, wo die Seite nur mit ihr Inhalt liefert
    (iKISS ``…php?ModID=255&FID=…``, Kappeln)."""
    teile = urlsplit(url)
    return unquote(teile.path) + (f"?{unquote(teile.query)}" if teile.query else "")


# --- Rohdatei -----------------------------------------------------------------------------------


def buendel(seiten_url: str, schluessel: str, block: bytes, rubrik: bytes | None, kopf: bytes | None = None) -> bytes:
    """Rohdatei; bei Tabellen (Welle 18, Rest) zusätzlich ``kopf.html`` mit der Zeile der Spaltenköpfe."""
    puffer = io.BytesIO()
    with zipfile.ZipFile(puffer, "w", zipfile.ZIP_DEFLATED) as archiv:
        teile = [("seite.url", seiten_url.encode("utf-8")), ("schluessel.txt", schluessel.encode("utf-8")), ("block.html", block)]
        if rubrik is not None:
            teile.append(("rubrik.html", rubrik))
        if kopf is not None:
            teile.append(("kopf.html", kopf))
        for name, inhalt in teile:
            archiv.writestr(zipfile.ZipInfo(name, date_time=ZIP_ZEIT), inhalt)
    return puffer.getvalue()


def entbuendeln(rohdaten: bytes) -> tuple[str, str, bytes, bytes | None]:
    try:
        with zipfile.ZipFile(io.BytesIO(rohdaten)) as archiv:
            namen = set(archiv.namelist())
            if not {"seite.url", "schluessel.txt", "block.html"} <= namen:
                raise ValueError(f"{KENNUNG}: ZIP ohne seite.url/schluessel.txt/block.html")
            rubrik = archiv.read("rubrik.html") if "rubrik.html" in namen else None
            return (archiv.read("seite.url").decode("utf-8"), archiv.read("schluessel.txt").decode("utf-8"),
                    archiv.read("block.html"), rubrik)
    except zipfile.BadZipFile as fehler:
        raise ValueError(f"{KENNUNG}: Rohdatei ist kein ZIP") from fehler


def kopf_aus(rohdaten: bytes) -> bytes | None:
    """Zeile der Spaltenköpfe (``kopf.html``) bei Tabellen, sonst None."""
    with zipfile.ZipFile(io.BytesIO(rohdaten)) as archiv:
        return archiv.read("kopf.html") if "kopf.html" in archiv.namelist() else None


def pdf_links(rohdaten: bytes) -> list[str]:
    """PDFs, auf die der Eintrag verweist (derselbe Host wie die Vergabeseite)."""
    seiten_url, _, block, _ = entbuendeln(rohdaten)
    links = [urljoin(seiten_url, html_modul.unescape(m.group(1).decode("utf-8", "replace")).strip())
             for m in re.finditer(rb'<a\b[^>]*\bhref="([^"#]+)"', block, re.I)]
    return list(dict.fromkeys(l for l in links if re.search(r"\.pdf(?:$|\?)", urlsplit(l).path + "?", re.I) and host_kurz(l) == host_kurz(seiten_url)))


# --- Stellen ------------------------------------------------------------------------------------

_RUBRIK_H2 = r"<h2\b[^>]*>.*?</h2\s*>"
_W18_FUSS = r"</main>|<footer"
# Welle 53: Hilfsnamen der Gruppen
_W53B_SWN_KOPF = r"<ol>\s*<li>\s*Auftraggeber:"
_W53D_FUSS = r"</main>|<footer"
STELLEN: tuple[Stelle, ...] = (
    # Kernen im Remstal: „Vergebene Aufträge“ als Akkordeon (Überschrift „Maßnahme; Gewerk“, darin „Bekanntmachung
    # vergebener Aufträge nach VOB“ mit Baumaßnahme, Auftraggeber, Verfahren, Unternehmen)
    Stelle("kernen.de", "Gemeinde Kernen im Remstal", "BW", (Liste(
        "/de/leben-in-kernen/Bauen-Wohnen/Vergaben", r'<h2 class="h3">\s*<button\b', bereich=(r'class="accordion__list"', r"</main>"), art=_V),
        # 24.11.2026 (Befund Kommunal-Scan): „Laufende Ausschreibungen“ mit demselben Akkordeon (21 am 24.11.); „Bekanntmachung /
        # Vorinformation …“ sind Vorinformationen
        Liste("/ausschreibungen/Laufende-Ausschreibungen", r'<h2 class="h3">\s*<button\b', bereich=(r'class="accordion__list"', r"</main>"),
              art_muster=((r"Vorinformation", _P),)))),
    # Immendingen: Rubriken „Beschränkte Ausschreibungen“ (§ 20 Abs. 4), „Öffentliche Ausschreibungen“,
    # „Vergabebekanntmachungen“; jeder Eintrag ein Kasten mit allgemeiner Überschrift, der Gegenstand steht unter
    # „Auftragsgegenstand“ (in den Vergabebekanntmachungen trotz Überschrift „§ 20 Abs. 4“ mit beauftragtem Unternehmen)
    Stelle("immendingen.de", "Gemeinde Immendingen", "BW", (Liste(
        "/startseite/wirtschaft+_+bauen/ausschreibungen.html", r'<h2 class="toggle_title"', bereich=(r"<main\b|l-content", r"</main>|<footer"),
        titel=(r"Auftragsgegenstand",), rubrik=r'<h2 class="c-h2[^"]*"[^>]*>.*?</h2\s*>',
        art_muster=((r"^Vergabebekanntmachung", _V), (r"^Beschränkte Ausschreibung", _P), (r"^Öffentliche Ausschreibung", _A))),)),
    # Schiltach: „Vortransparenz“ (beabsichtigte beschränkte Ausschreibungen) und „Nachtransparenz“ (vergeben), Datum
    # am Ende „Schiltach, den …“
    Stelle("schiltach.de", "Stadt Schiltach", "BW", (Liste(
        "/de/Rathaus/Ausschreibungen", r'<h3 class="accordion-headline"', bereich=(r"<main\b|mainContentArea", r"</main>|<footer"),
        rubrik=_RUBRIK_H2, art_muster=((r"^Nachtransparenz", _V), (r"^Vortransparenz", _P))),)),
    # Kirchlinteln (NOLIS-Kästen): „VOB - Freihändige Vergabe - <Gegenstand> - <Ort>“, Auftragsvergaben mit
    # Auftragnehmer und „(veröffentlicht am … / …)“
    Stelle("kirchlinteln.de", "Gemeinde Kirchlinteln", "NI", (Liste(
        "/bauen-wirtschaft/ausschreibungen-vergaben-verkaeufe/vergabe-nach-vob/", r'<h5 class="zugeklappt"', bereich=(r"<main\b|nolis_content_site", r"</main>|<footer"),
        titel_vorspann=r"(?:VOB|VOL|UVgO)\s*-\s*[^-]+?\s-\s"),)),
    # Amt Sternberger Seenlandschaft: Informationen nach § 20 Abs. 3 VOB/A bzw. § 30 UVgO als Absätze (Kopf zentriert)
    Stelle("amt-ssl.de", "Amt Sternberger Seenlandschaft", "MV", (Liste(
        "/ausschreibungen/", r'<p class="ql-align-center">', titel=(r"Auftragsgegenstand",)),), www=False),
    # Samtgemeinde Leinebergland: Ex-Posts als Folge von Absätzen; ein Eintrag beginnt mit der Maßnahme vor „Art der
    # Arbeiten:“
    Stelle("sg-leinebergland.de", "Samtgemeinde Leinebergland", "NI", (Liste(
        "/umwelt-bauen/ausschreibungen/ex-posts/", r"<p>(?:(?!</p>).)*</p>\s*<p>Art der Arbeiten", bereich=(r"Aktuelle Auftragsvergaben", r"</main>|managerbox"),
        art=_V),)),
    # Verbandsgemeinde Winnweiler: „Information nach § 20 Absatz 3 …“ (vergeben) bzw. „… Absatz 4 … beabsichtigte“
    Stelle("winnweiler-vg.de", "Verbandsgemeinde Winnweiler", "RP", (Liste(
        "/verwaltung/ausschreibungen/", r'<p class="paragraph[^"]*">\s*<strong>\s*Information nach §', titel=(r"Auftragsgegenstand",),
        titel_vorspann=r"Baumaßnahme:\s*",
        art_muster=((r"Erteilung eines Auftrag", _V), (r"beabsichtigt", _P))),)),
    # Spaichingen und Murrhardt (cEasy, Aufklapplisten ``cCore_swapList`` mit Datum ``cNews_articleDate``)
    Stelle("spaichingen.de", "Stadt Spaichingen", "BW", (Liste(
        "/de/Aktuelles/Ausschreibungen/Bauausschreibungen", r'<div\b[^>]*class="cCore_swapList ', rubrik=r'<h2 class="cCore_subHeadline">.*?</h2\s*>',
        titel_vorspann=r"Bekanntmachung einer (?:Auftragsvergabe|Ausschreibung)\s*-\s*"),
        # Welle 39 (29.11.2026): eine Auftragsvergabe, die nur unter „Aktuelle Meldungen“ steht
        Liste("/de/Aktuelles/Bekanntmachungen-und-Presse/Aktuelle-Meldungen/Meldung?view=publish&item=article&id=3972",
              r"<h2[^>]*>\s*Bekanntmachung einer Auftragsvergabe", bereich=(r"<main\b|mainContentArea", r"</article>|</main>"), titel=(r"Auftragsgegenstand",), art=_V))),
    Stelle("murrhardt.de", "Stadt Murrhardt", "BW", (Liste(
        "/de/Aktuelles/Ausschreibungen-und-Vergaben", r'<div\b[^>]*class="cCore_swapList ', rubrik=r'<h2 class="cCore_subHeadline">.*?</h2\s*>',
        auftraggeber=(), art_muster=((r"^Vergebene|^Zuschlag|^Auftragsvergabe", _V), (r"^Beschränkte Ausschreibung", _A))),)),
    # Samtgemeinde Steimbke: Ex-ante-Transparenz, je Eintrag „Datum:“, „Auftraggeber:“, „Ort der Ausführung:“, „Art und
    # voraussichtlicher Umfang der Arbeiten:“
    Stelle("steimbke.de", "Samtgemeinde Steimbke", "NI", (Liste(
        "/bauen-umwelt/vergaben/ex-ante-transparenz/", r"<p>\s*<strong>\s*Datum:", titel=(r"Art und voraussichtlicher Umfang der Arbeiten",),
        titel_zusatz=r"Ort der Ausführung",
        art=_P),)),
    # Verbandsgemeinde Vordereifel: „Vergebene Aufträge“ als Absätze (Auftraggeber, Unternehmen, Verfahren, Gegenstand,
    # „Veröffentlicht ab“); die aktuellen Ausschreibungen verweisen auf subreport (Plattform)
    Stelle("vordereifel.de", "Verbandsgemeinde Vordereifel", "RP", (Liste(
        "/aktuelles/ausschreibungen/", r'<p class="paragraph">\s*<strong>\s*Name des Auftraggebers', bereich=(r"Vergebene Auftr", r"</main>|accordion-item"),
        titel=(r"Auftragsgegenstand",), art=_V),)),
    # --- Welle 18 (20.11.2026): Textblock-Seiten aus der Sichtung der 306 Seiten mit 1–4 Treffern (docs/sichtung-welle18.tsv),
    # Kopf-Muster je Seite gegen die Seiten vom 19.11. entworfen und nach dem Abruf vom 20.11. geprüft
    # 001 Lengede: NOLIS-Akkordeon je Maßnahme (Auftraggeber/Auftragsgegenstand/Ort/Umfang/Zeitraum), ex ante, kein Datum
    Stelle("lengede.de", "Gemeinde Lengede", "NI", (Liste(
        "/bauen-wirtschaft/bauen/ausschreibungen-und-auftragsvergaben/ausschreibungen/", r'<h5 class="zugeklappt"',
        bereich=(r"<main\b|nolis_content_site", r"<p><div id=.service_links|<div id=.service_links|</main>|<footer"), art=_P),
        # Welle 39 (29.11.2026): „Auftragsvergaben“, Kasten je Maßnahme, ein oder mehrere Gewerke; kein Datum
        Liste(
            "/bauen-wirtschaft/bauen/ausschreibungen-und-auftragsvergaben/auftragsvergaben/", r"<p><strong>Auftraggeber:",
            bereich=(r"<main\b|nolis_content_site", r"<p><div id=.service_links|<div id=.service_links|</main>|<footer"),
            rubrik=r'<span id="manager_titel_[^"]*"[^>]*>.*?</h5>', titel=(r"Auftragsgegenstand",), titel_rubrik=True, rubrik_im_text=True,
            pflicht=r"^Beauftragtes Unternehmen", ende=r"</div>", art=_V, auftraggeber=()))),
    # 022 Alfdorf: je Eintrag eine Überschrift-Folge: Rubrik-h2 (leer, nur Überschrift) + Eintrags-h2 mit Titel, dann
    # Datum allein (teils zweistellig „08.07.26“: vom Baustein nicht erkannt), Auftraggeber (Adresse, Ansprechperson), Felder
    Stelle("alfdorf.de", "Gemeinde Alfdorf", "BW", (Liste(
        "/rathaus-service/ausschreibungen",
        r'<h2 class="[^"]*hw_content__first_title"><span>(?:(?!</h2).)*</span></h2><div class="ce-textpic[^"]*"><div class="ce-bodytext',
        bereich=(r"TYPO3SEARCH_begin", r"TYPO3SEARCH_end"),
        rubrik=r'<h2 class="[^"]*hw_content__first_title"><span>[^<]*</span></h2><div class="ce-textpic[^"]*"></div>',
        art_muster=((r"§\s?20\s*Abs\.\s?3|§\s?19\s*Abs", _V), (r"§\s?20\s*Abs\.\s?4", _P))),)),
    # 036 Salzhemmendorf: „Abgeschlossene Vergabeverfahren“ (ex post): je Maßnahme fette Überschrift, dann Auftraggeber,
    # Auftragsgegenstand/Gewerk, Auftragnehmer, Volumen; weitere Gewerke derselben Maßnahme bleiben im Block
    Stelle("salzhemmendorf.de", "Flecken Salzhemmendorf", "NI", (Liste(
        "/auftragsvergaben/",
        r"(?:<p[^>]*>\s*<(?:strong|b)\b[^>]*>(?:(?!</p>).)+</(?:strong|b)>\s*</p>\s*){1,2}<p[^>]*>\s*Name und Anschrift des Auftraggebers",
        bereich=(r'class="entry-content|Abgeschlossene Vergabeverfahren', r"</article>|<footer|entry-footer"),
        titel_zusatz=r"Auftragsgegenstand\s*/\s*Gewerk", art=_V),)),
    # 072 Hirrlingen: Einzelartikel „Öffentliche Ausschreibung“ (Gemeindemitteilung); Block beginnt beim Datum
    # (<time>), der Titel ist die Zeile darunter (daher Datumsmuster als „Beschriftung“ für den Titel)
    Stelle("hirrlingen.de", "Gemeinde Hirrlingen", "BW", (Liste(
        "/mitteilung/Oeffentliche-Ausschreibung-article2596", r"<p class=.mb-2.><time datetime=",
        bereich=(r"<div class='card-text mt-2-5'>", r"<footer class=.?footer|</main>|id=.page-footer"),
        titel=(r"\d{1,2}\.\d{1,2}\.\d{4}",), auftraggeber=(), art=_A),)),
    # 085 Gerbstedt: Einzelseite „Vergabemaßnahmen“ (Verwaltungsportal): Information in Anlehnung an § 20 Abs. 4 VOB/A
    # (freihändige Vergabe nach Aufhebung), Felder ohne Doppelpunkt; kein Datum
    Stelle("stadt-gerbstedt.de", "Stadt Gerbstedt", "ST", (Liste(
        "/seite/158666/vergabema%C3%9Fnahmen.html", r'<p class="tiny_p">\s*Information in Anlehnung an (?:&sect;|§)\s?20',
        bereich=(r'template-page template-page-effect', r'<div class="cleaner"|<footer'),
        titel=(r"Auftragsgegenstand",), art=_P),)),
    # 108 Baindt: TYPO3-Seite mit Rubriken (Öffentliche/Beschränkte Ausschreibungen), je Eintrag ein Absatz mit fettem
    # Titel + Link auf ZIP; Datum nur im Linktext (nicht lesbar)
    Stelle("baindt.de", "Gemeinde Baindt", "BW", (Liste(
        "/rathaus-buergerservice/ausschreibungen", r'<div class="ce-bodytext">\s*<p>\s*<strong>',
        bereich=(r"TYPO3SEARCH_begin", r"TYPO3SEARCH_end"), art=_A),)),
    # 156 Altenholz: Einzelseite je vergebenem Auftrag unter /vergabestelle/ (Information nach § 20 Abs. 3 VOB/A); Datum als
    # „Auftragsvergabe“ ohne Doppelpunkt (nicht lesbar)
    Stelle("altenholz.de", "Gemeinde Altenholz", "SH", (Liste(
        "/rathaus-service/vergabestelle/sanierung-tauchwand-regenrueckhaltebecken", r'<h1 class="uk-text-left">',
        bereich=(r'<h1 class="uk-text-left">', r"</main>|<footer"), art=_V),)),
    # 167 Dietenheim: Tabelle „Bereitgestellt am“: Datum | Text; B-Plan-Bekanntmachungen ausgeschlossen. Datum steht vor
    # dem Text in einer Zelle, wird vom Baustein nicht erkannt („27.03.2024: Die Stadt …“)
    Stelle("dietenheim.de", "Stadt Dietenheim", "BW", (Liste(
        "/startseite/rathaus+dietenheim/oeffentliche+ausschreibungen.html", r"<td>\s*\d\d\.\d\d\.\d{4}\s*</td>\s*<td>",
        bereich=(r"Bereitgestellt am", r"</table>"), titel=(r"Bauvorhaben",),
        ausschluss=r"Bebauungsplan|Auslegung|Satzung|Flächennutzungsplan"),)),
    # 187 Großdubrau: Beschafferprofil, Akkordeon je vergebenem Auftrag (Verfahren, Gegenstand, Ort, beauftragtes Unternehmen)
    Stelle("grossdubrau.de", "Gemeinde Großdubrau", "SN", (Liste(
        "/beschafferprofil-vergaben.html", r'<h2 class="acc-headline',
        bereich=(r'plugin-accordion', r"</main>|<footer|id=.footer"),
        titel=(r"Auftragsgegenstand bzw\. Art und Umfang der Leistung", r"Auftragsgegenstand"), art=_V),)),
    # 210 Rehden: Ex-post-Veröffentlichungen, je Eintrag „Maßnahme:“, Firma/Anschrift, Auftragsvolumen. URL der Seite
    # hat Abfrage ?rubrik=14000002 (hier weggelassen)
    Stelle("rehden.de", "Samtgemeinde Rehden", "NI", (Liste(
        "/portal/bekanntmachungen/ex-post-veroeffentlichungen-900000448-21910.html",
        r"<p>\s*(?:<(?:em|span|strong)\b[^>]*>\s*)+Ma(?:ß|&szlig;|ss)nahme:",
        bereich=(r"hat folgende Auftr", r'class="clearfloat"'), titel=(r"Maßnahme",), art=_V),)),
    # 227 Altdorf (Böblingen): Rubriken 1-4 (beabsichtigte öffentliche/beschränkte Ausschreibungen, freihändige Vergaben,
    # erfolgte Vergaben) als Listenpunkte mit fettem Stichwort; nur Monat im Text
    Stelle("altdorf-boeblingen.de", "Gemeinde Altdorf", "BW", (Liste(
        "/de/aktuelles/ausschreibungen-und-vergaben/index.php", r"<li>\s*<strong>",
        bereich=(r"1\.\s*Beabsichtigte (?:Ö|&Ouml;)ffentliche Ausschreibungen</strong></h2>", r"Bekanntgabe erfolgter Vergaben VOB"),
        rubrik=r"<h2>\s*<strong>\s*\d\.\s+[^<]*</strong>\s*</h2>|<p>\s*<strong>\s*2\.\s+[^<]*</strong>\s*</p>",
        art_muster=((r"Beschränkte Ausschreibung", _P), (r"Freihändige", _V), (r"Öffentliche Ausschreibung", _A))),)),
    # 240 Borgentreich nicht angebunden: die Einträge stehen nur unter ``Ausschreibungen.php?ModID=255&FID=…``, ohne Abfrage
    # liefert die Seite keine (Abruf 20.11.2026)
    # 252 Ottersberg: NOLIS-Akkordeon „Vergaben“ je Projekt mit Firmen (ex post), kein Datum
    Stelle("flecken-ottersberg.de", "Flecken Ottersberg", "NI", (Liste(
        "/bauen-wirtschaft/ausschreibungen-und-vergaben/vergaben/", r'<h5 class="zugeklappt"',
        bereich=(r"<main\b|nolis_content_site", r"<p><div id=.service_links|<div id=.service_links|</main>|<footer"), art=_V),)),
    # 277 Nottuln: Unterseite „Vergebene Aufträge“, ein Textblock je Auftrag (h3 + Absatz), kein Datum
    Stelle("nottuln.de", "Gemeinde Nottuln", "NW", (Liste(
        "/rathaus/oeffentliche-ausschreibungen/aktuelle-ausschreibungen/vergebene-auftraege-aus-den-oeffentlichen-ausschreibungen",
        r'<div class="ce-bodytext">\s*<h3>', bereich=(r"TYPO3SEARCH_begin", r'<div class="col-md-4 side">'), art=_V),)),
    # 290 Selters (Taunus): Einzelner Archiv-Artikel „Hinweis auf eine öffentliche Ausschreibung“; Block beginnt beim Los
    # (Datum „24. November 2023“ steht davor, Format unbekannt)
    Stelle("selters-taunus.de", "Gemeinde Selters (Taunus)", "HE", (Liste(
        "/rathaus-politik/aktuelles/archiv-amtliche-bekanntmachungen/hinweis-auf-eine-oeffentliche-ausschreibung-nach-3-1-vob-a-1/",
        r'<li class="[^"]*">\s*Los\s+\d+', bereich=(r'id-content-first-column', r"</main>"), art=_A),)),
    # 304 Wöllstadt: ein Textblock „Planungsleistung …“ (Unterlagen in HAD), News-Spalte ausgeschlossen; kein Datum
    Stelle("woellstadt.de", "Gemeinde Wöllstadt", "HE", (Liste(
        "/oeffentliche-ausschreibungen-02508.html", r'<div class="wa-link-bold">\s*<p>\s*<strong>',
        bereich=(r'<div class="wa-link-bold">', r'<div role="region" aria-label="Seitenleiste"|class="col-md-3'), art=_A),)),
    # 002 Ottersweier: Einzelbekanntmachung (Öffentliche Ausschreibung nach VOB/A) als Tabelle Feld/Wert (Bauvorhaben, Bauherr, ...); kein Datum
    Stelle("ottersweier.de", "Gemeinde Ottersweier", "BW", (Liste(
        "/de/wirtschaft-handel/ausschreibungen/oeffentliche-ausschreibungen", r'<h4[^>]*>\s*(?:Öffentliche|Beschränkte) Ausschreibung',
        bereich=(r'id="contentColLeft"', r'id="contentColRight"'), titel=(r"Bauvorhaben",),
        auftraggeber=(r"Bauherr",), art=_A),)),
    # 026 Niederwiesa: Beitrag je Ausschreibung (h4 im entry-content), Felder Ausschreibende Stelle/Verfahrensart/Angebotsfrist; kein Datum
    Stelle("gemeinde-niederwiesa.de", "Gemeinde Niederwiesa", "SN", (Liste(
        "/rathaus/bau/ausschreibungen/", r"<h4\b", bereich=(r'class="entry-content"', r"</article>"),
        auftraggeber=(r"Ausschreibende Stelle",), art=_A),), www=False),
    # 038 Untergruppenbach: Amtliche Bekanntmachung beschränkte Ausschreibung (Auftraggeber/Bauvorhaben/Submission); Datum nur in der Kopfzeile "zum 10.08.2026" (Baustein erkennt es nicht)
    Stelle("untergruppenbach.de", "Gemeinde Untergruppenbach", "BW", (Liste(
        "/rathaus-service/aktuelles/ausschreibungen", r"<p\b[^>]*>\s*<strong>\s*Amtliche Bekanntmachung zum",
        bereich=(r"Beschränkte Ausschreibungen und Sonstige", r"TYPO3SEARCH_end"), titel=(r"Bauvorhaben",), art=_A),)),
    # 073 Ilshofen: ein Textblock "Öffentliche Ausschreibung <Gegenstand>" mit Gewerken und Angebotsfrist im Fließtext; kein Datum
    # (16.12.2026: seit 09.12. leer, die Seite sagt „Derzeit liegen keine öffentlichen Ausschreibungen vor.“ – kein Fehler)
    Stelle("ilshofen.de", "Stadt Ilshofen", "BW", (Liste(
        "/rathaus-service/ausschreibungen", r'<p\b[^>]*>\s*Öffentliche Ausschreibung ', bereich=(r"TYPO3SEARCH_begin", r"TYPO3SEARCH_end"),
        titel_vorspann=r"Öffentliche Ausschreibung\s+", art=_A),)),
    # 090 Thalheim/Erzgeb.: "Information über die geplante Vergabe von ..." als fette Überschrift-Absätze mit Interessensbekundung (Frist am Ende, kein Veröffentlichungsdatum)
    Stelle("thalheim-erzgeb.de", "Stadt Thalheim/Erzgeb.", "SN", (Liste(
        "/rathaus/ausschreibungen/", r"<strong>\s*Information (?:ü|&uuml;)ber die geplante Vergabe",
        titel_vorspann=r"Information über die geplante Vergabe\s+(?:von\s+)?", art=_P),)),
    # 112 Brüggen: Listenpunkte "Der Auftrag für … wurde an die Firma … erteilt" unter "Vergangene Ausschreibungen" (Rubriken Schulen/Hochbau/Tiefbau); kein Datum, Titel enthält den ganzen Satz
    Stelle("brueggen.de", "Burggemeinde Brüggen", "NW", (Liste(
        "/rathaus/aktuell/bekanntmachungen-auftragsvergaben", r"<li>\s*(?:<span>\s*)?Der Auftrag f(?:ü|&uuml;)r ",
        bereich=(r"Vergangene Ausschreibungen", r"<h4[^>]*>\s*Kontakt"), titel_vorspann=r"Der Auftrag für\s+(?:die |den |das |dem |der )?",
        titel_nachspann=r"\s+wurden?\s+(?:am\s+\S+\s+)?(?:an|der|die|dem)\s", art=_V),)),
    # 159 Bad Salzdetfurth: je Auftrag ein Listenpunkt "Gegenstand, Auftragnehmer: …, Auftragsvolumen: …, Vergabedatum: …" in einer Zeile (Titel = ganze Zeile; Datum "Vergabedatum:" erkennt der Baustein nicht)
    Stelle("bad-salzdetfurth.de", "Stadt Bad Salzdetfurth", "NI", (Liste(
        "/Wirtschaft/Ausschreibungen-Vergaben/", r"<li>", bereich=(r'class="[^"]*ikiss-unordered-list', r"</ul>"), art=_V,
        titel_nachspann=r",\s*Auftragnehmer\s*:"),)),
    # 171 Ellwangen: Akkordeon-Kasten je Auftragsvergabe nach § 30 UVgO (frame-title, Auftraggeber/Auftragnehmer/Verfahrensart); Datum nur als Leistungszeitraum
    Stelle("ellwangen.de", "Stadt Ellwangen (Jagst)", "BW", (Liste(
        "/buerger/wirtschaft-handel/wettbewerbe-/-ausschreibungen-/-foerderungen/auftragsvergaben", r'<h2 class="frame-title">',
        bereich=(r"TYPO3SEARCH_begin", r"TYPO3SEARCH_end"), ausschluss=r"^Vollzug des", art=_V),)),
    # 190 Holle: je Auftrag ein Listenpunkt (fetter Gegenstand, darunter Auftragnehmer) unter "Erteilte Aufträge", Jahresüberschriften; kein Datum
    Stelle("holle.de", "Gemeinde Holle", "NI", (Liste(
        "/Wirtschaft/Informationen/Ausschreibungen-und-Auftr%C3%A4ge/", r"<li>\s*<strong>", bereich=(r'toggler_titel">\s*Erteilte Auftr', r"<aside\b|</section>"),
        auftraggeber=(), art=_V),)),
    # 212 Ruderting: Einzelseite Vorankündigung beschränkte Ausschreibung (EFRE Schule), Kopf mit Maßnahme; kein Datum
    Stelle("ruderting.de", "Gemeinde Ruderting", "BY", (Liste(
        "/seite/276295/vergabe.html", r'<div class="tender-header">', bereich=(r'class="tender-container"', r"content_skipped"),
        titel=(r"Maßnahme",), art=_P),)),
    # 229 Amt Eldenburg Lübz: Detailseite Stadt Lübz (Akkordeon, Information nach § 30 UVgO als Tabelle Feld/Wert); Einzelartikel, kein Datum
    Stelle("amt-eldenburg-luebz.de", "Amt Eldenburg Lübz", "MV", (Liste(
        "/Kommunalpolitik/Aktuelle-Liefer-und-Dienstleistungen/Stadt-L%C3%BCbz/", r'<h2 class="accordion-title"',
        bereich=(r'class="accordion"', r"</main>|<footer"), titel_vorspann=r"Vergabebekanntmachung\s*-\s*", art=_V),)),
    # 255 Görwihl: Akkordeon je vergebenem Auftrag (h3 toggle_title, h4-Felder Vergabestelle/Verfahren/Gegenstand/Unternehmen); aktuelle Ausschreibungen leer; kein Datum
    Stelle("goerwihl.de", "Gemeinde Görwihl", "BW", (Liste(
        "/rathaus--service/ausschreibungen-und-vergaben", r'<h3 class="toggle_title">', bereich=(r"Vergebene Auftr", r"content-custom\.vm end"),
        auftraggeber=(r"Vergabestelle\s*/\s*Auftraggeber",), art=_V),)),
    # 278 Obersontheim: je Auftrag Überschrift "Erteilung des Zuschlags für …" (h2) mit Absatz; Datum nur als Gemeinderatsbeschluss im Text
    Stelle("obersontheim.de", "Gemeinde Obersontheim", "BW", (Liste(
        "/startseite/rathaus/aktuelles/ausschreibungen/auftragserteilungen", r"<h2\b[^>]*>\s*(?:<span>\s*)?Erteilung des Zuschlags",
        bereich=(r"TYPO3SEARCH_begin", r"TYPO3SEARCH_end"), titel_vorspann=r"Erteilung des Zuschlags f(?:ü|ue)r\s+(?:die |den |das |dem |der )?", art=_V),)),
    # 296 Steinfeld: Amtsblatt-Bekanntmachung mit 7 Losen; je Los „Hier: <Gewerk>“, Vergabenummer, Verfahren, Unternehmen; Projektname steht nur davor, Datum „Amtliche Bekanntmachung vom …“ außerhalb
    Stelle("steinfeld.de", "Gemeinde Steinfeld (Oldenburg)", "NI", (Liste(
        "/portal/bekanntmachungen/informationen-ueber-vergebene-auftraege-gem-vob-a-900000801-25190.html", r"<p\b[^>]*>\s*<span\b[^>]*>\s*Hier:",
        bereich=(r"Folgende Ausschreibung ist auf", r'class="fusstext"'), titel_vorspann=r"Hier:\s*", art=_V),)),
    # 306 Zell im Wiesental: ein Textblock "Ausschreibung – <Gegenstand>" (Unterlagen auf Vergabe24); kein Datum
    Stelle("zell-im-wiesental.de", "Stadt Zell im Wiesental", "BW", (Liste(
        "/verwaltung-kontakt/ausschreibungen", r"<p\b[^>]*>\s*<strong>\s*Ausschreibung\s*(?:–|&ndash;|-)",
        bereich=(r"TYPO3SEARCH_begin", r"TYPO3SEARCH_end"), titel_vorspann=r"Ausschreibung\s*[–-]\s*", art=_A),)),
    # 005 Oederan: ein Textblock "Bekanntgabe von Ausschreibungen" (beschränkte Ausschreibung mit Losen); Titel unter
    # "Baumaßnahme :"; Datum nur als "Versand der Unterlagen"/Submission (nicht als Veröffentlichungsdatum lesbar)
    Stelle("oederan.de", "Stadt Oederan", "SN", (Liste(
        "/stadt-buergerservice/das-bauamt-informiert/aktuelles-2", r"<p>\s*<strong>\s*Bekanntgabe von Ausschreibungen",
        titel=(r"Baumaßnahme",), art=_A),)),
    # 028 Gutach im Breisgau: dvv-Seite; "Aktuelle Ausschreibungen" als Feldblock ab Überschrift "Maßnahme" (1 Eintrag, Titel
    # unter "Maßnahme"), "Bekanntmachung über Auftragsvergabe" als Aufklapp-Kästen (h2.toggle_title, "Die Gemeinde hat den
    # Auftrag für ... an die Firma ... vergeben"); keine Datumsangaben
    Stelle("gutach.de", "Gemeinde Gutach im Breisgau", "BW", (Liste(
        "/start/bauen+_+wirtschaft/ausschreibungen.html", r'<h3 class="c-h3[^"]*"[^>]*>\s*Maßnahme\s*</h3>|<h2 class="toggle_title"',
        bereich=(r"<main\b|<article\b", _W18_FUSS), titel=(r"Maßnahme",), titel_vorspann=r"(?:Bauvorhaben|Auftrag):\s*",
        rubrik=r'<h2 class="c-h2[^"]*"[^>]*>.*?</h2\s*>',
        art_muster=((r"^Bekanntmachung über Auftragsvergabe", _V), (r"^Aktuelle Ausschreibungen", _A))),)),
    # 044 Kornwestheim: Vergabebekanntmachungen als Aufklapp-Kästen (h2.toggle_title) mit Feldern "1. Auftraggeber" bis
    # "5. Beauftragtes Unternehmen"; Rubrik "Ausschreibungen" leer; keine Datumsangaben
    Stelle("kornwestheim.de", "Stadt Kornwestheim", "BW", (Liste(
        "/start/rathaus/ausschreibungen.html", r'<h2 class="toggle_title"', bereich=(r"Vergabebekanntmachungen\s*</h2>", _W18_FUSS),
        auftraggeber=(r"\d\.\s*Auftraggeber",), art=_V),)),
    # 081 Oldenburg in Holstein: NOLIS-ähnliche Akkordeons (h2.accordion-title) unter "Auftragsbekanntmachungen" mit
    # Auftraggeber/Auftragnehmer/Umfang der Leistung; Rubrik "Ausschreibungen" leer; keine Datumsangaben
    Stelle("oldenburg-holstein.de", "Stadt Oldenburg in Holstein", "SH", (Liste(
        "/Verwaltung-Politik/Verwaltung-und-Politik/Vergaben-Ausschreibungen/", r'<h2 class="accordion-title"', bereich=(r'<div id="readthis"', _W18_FUSS),
        titel_vorspann=r"Auftragsbekanntmachung:\s*", ausschluss=r"^(?:Ausschreibungen|Auftragsbekanntmachungen) (?:Ausschreibungen|Auftragsbekanntmachungen)$"),)),
    # 095 Wietze: Einzelartikel (Nachrichtenseite 2024) Dienstleistungskonzession Freibad-Gastronomie; Datum "1. März 2024"
    # in der Teaserzeile (Format dem Baustein unbekannt)
    # 123 Hochdorf: zwei Überschriften (h3.frame-title) "Information über ... beabsichtigte beschränkte Ausschreibung(en)":
    # eine nur als PDF-Link, eine als Text mit Auftraggeber/Auftragsgegenstand/Submission; keine Datumsangaben
    Stelle("hochdorf.de", "Gemeinde Hochdorf", "BW", (Liste(
        "/rathaus-service/gemeindeverwaltung/ausschreibungen", r'<h3 class="uid-\d+ frame-title">\s*(?:<a\b[^>]*>)?\s*Information über', titel=(r"Auftragsgegenstand",),
        art=_P),)),
    # 160 Belgern-Schildau: Ausschreibung mit Link zu evergabe.de (Titel = Linktext), Vergabe-ID/-nummer, Ort + Datum am
    # Ende; der Verkauf von Hackschnitzel hat keinen Plattform-Link und fällt weg. 16.12.2026: neuer NOLIS-Auftritt, die Seite gibt HTTP
    # 404, jede Adresse führt auf eine Vorschaltseite („Neuer Internetauftritt …“). 17.12.2026: reine Hinweisseite, der neue Auftritt
    # hat keine Vergabeseite – Liste entfallen (``ENTFALLENE_LISTEN``), Stelle bleibt für den Reparse
    Stelle("belgernschildau.de", "Stadt Belgern-Schildau", "SN", (Liste(
        "/seite/303905/ausschreibungen.html", r'<p class="tiny_p"><a href="https://login\.evergabe\.de', art=_A),)),
    # 172 Elsfleth: Sammelbekanntmachung, je Maßnahme ein Absatz mit fetter Überschrift (Sportanlage, Feuerwehr, Schützenweg);
    # Submission steht nur am Ende; kein Veröffentlichungsdatum
    Stelle("elsfleth.de", "Stadt Elsfleth", "NI", (Liste(
        "/politik-und-verwaltung/ausschreibungen/", r'<p class="wp-block-paragraph">\s*<strong>', bereich=(r"<main\b", r"</main>"), art=_A),)),
    # 195 Löffingen: Überschrift (h2.frame-title) "Ausschreibung <Gegenstand>" mit Submission/Ausführungszeitraum;
    # Rubrik "Beabsichtigte beschränkte Ausschreibungen" (ex ante); keine Veröffentlichungsdaten
    Stelle("loeffingen.de", "Stadt Löffingen", "BW", (Liste(
        "/rathaus-service/ausschreibungen/beabsichtigte-beschraenkte-ausschreibung", r'<h2 class="frame-title">\s*Ausschreibung\s',
        titel_vorspann=r"Ausschreibung\s+", art=_P),
        # Welle 39 (29.11.2026): „Vergebene Aufträge“, Überschrift = Maßnahme, je Gewerk ein Absatz mit der Firma; kein Datum
        Liste(
            "/rathaus-service/ausschreibungen/vergebene-auftraege", r"<p><strong>", bereich=(r"TYPO3SEARCH_begin", r"TYPO3SEARCH_end"),
            rubrik=r'<h2 class="frame-title">.*?</h2\s*>', titel_rubrik=True, rubrik_im_text=True, ende=r"</p>", art=_V, auftraggeber=()))),
    # 214 Sehmatal: Unterseite "Vergebene Aufträge VOB/VOL", Akkordeon (h4.accordion-title) je Auftrag mit Feldern a) bis e)
    Stelle("sehmatal.de", "Gemeinde Sehmatal", "SN", (Liste(
        "/rathaus/ausschreibungen/vergebene-auftraege-nach-vob/vol", r'<h4 class="accordion-title\s*"',
        auftraggeber=(r"Name",) + AUFTRAGGEBER, art=_V),)),
    # 234 Argenbühl: cEasy-Aufklappliste (cCore_swapList) mit Datum, Teaser, Text, PDF-Download
    Stelle("argenbuehl.de", "Gemeinde Argenbühl", "BW", (Liste(
        "/de/Rathaus/Buergerservice/Ausschreibungen", r'<div\b[^>]*class="cCore_swapList ', art=_A),)),
    # 246 Egenhausen: nur Überschrift "Beschränkte Ausschreibung: ..." mit Hinweisbild (Inhalt im Bild), kein Text
    Stelle("egenhausen.de", "Gemeinde Egenhausen", "BW", (Liste(
        "/bauen-gewerbe/bauvergaben-ausschreibungen/", r'<h2 class="wp-block-heading">', bereich=(r"<main\b", r"</main>"),
        titel_vorspann=r"(?:Beschränkte|Öffentliche) Ausschreibung:\s*", art=_P),), www=False),
    # 262 Jestetten: Textblöcke je Auftrag (fette Beschriftungen "Auftragsgegenstand:", "Ort der Ausführung:", "Auftraggeber:"),
    # Rubrik-Überschriften (h4.frame-title) "Ex-Post-Transparenz" bzw. "Ex-Ante-Transparenz"; keine Datumsangaben
    Stelle("jestetten.de", "Gemeinde Jestetten", "BW", (Liste(
        "/leben-wohnen/bauen-wohnen/vergabe-von-bau-und-planungsleistungen-der-gemeinde", r"<strong>\s*Auftragsgegenstand\s*:?\s*</strong>",
        titel=(r"Auftragsgegenstand",), rubrik=r'<h4 class="frame-title">.*?</h4\s*>',
        art_muster=((r"Ex-Post", _V), (r"Ex-Ante", _P))),)),
    # 279 Oftersheim: "Ankündigung einer beschränkten Ausschreibung" (h3 "1. ...", "2. ...") und "Ankündigung über die
    # Ausschreibung einer freihändigen Vergabe" (Absatz unter h2); keine Datumsangaben
    Stelle("oftersheim.de", "Gemeinde Oftersheim", "BW", (Liste(
        "/3086260", r'<h3 class="c-h3[^"]*"[^>]*>\s*\d+\.\s|<h2 class="c-h2[^"]*"[^>]*>\s*Ankündigung über die Ausschreibung',
        bereich=(r'<h2 class="c-h2[^"]*"[^>]*>\s*Ankündigung einer', r'<h2 class="c-h2[^"]*"[^>]*>\s*Veröffentlichungen über'),
        titel_vorspann=r"\d+\.\s+", art=_P),)),
    # 300 VG Heideland-Elstertal-Schkölen: Seite "Öffentliche Ausschreibungen (VOB/VOL)" mit Absätzen unter fetter Überschrift
    # (derzeit Kita-Trägerschaft der Gemeinde Heideland); News-Ticker ausgeblendet
    Stelle("vg-hes.de", "Verwaltungsgemeinschaft Heideland-Elstertal-Schkölen", "TH", (Liste(
        "/seite/664388/%C3%B6ffentliche-ausschreibungen-(vob-vol).html", r'<p class="tiny_p"><strong>',
        bereich=(r"<h1>Öffentliche Ausschreibungen", r'id="content_footer"'), art=_A),)),
    # 006 Östringen: TYPO3-Slideblock „Information über beabsichtigte Beschränkte Ausschreibungen“ (ein Eintrag, Eigenbetrieb
    # Wasserversorgung); Datum steht als „Veröffentlichung: 13.10.2026“ (Baustein kennt nur „Veröffentlicht am“ usw.)
    Stelle("oestringen.de", "Stadt Östringen", "BW", (Liste(
        "/buergerservice-verwaltung/aktuelle-aussschreibungen/stadt", r'<h4 class="frame-title">\s*Information (?:ü|&uuml;)ber beabsichtigte',
        bereich=(r'<h4 class="frame-title">\s*Information (?:ü|&uuml;)ber beabsichtigte', r"<!--\s*TYPO3SEARCH_end"), titel=(r"Auftragsgegenstand",), art=_P, auftraggeber=()),)),
    # 030 Hellenthal: ein Absatzblock unter „Bekanntmachung über beabsichtigte Ausschreibungen“ (Direktauftrag/Bauleistung),
    # „Veröffentlicht am“; Gegenstand in „Art der Leistung:“; keine Auftraggeber-Beschriftung
    Stelle("hellenthal.de", "Gemeinde Hellenthal", "NW", (Liste(
        "/rathaus/rathaus/ausschreibungen", r'<h3 class="">\s*Bekanntmachung (?:ü|&uuml;)ber beabsichtigte Ausschreibungen',
        bereich=(r"<h3 class=\"\">\s*Bekanntmachung (?:ü|&uuml;)ber beabsichtigte", r"<!--\s*TYPO3SEARCH_end|</main>"), titel=(r"Art der Leistung",), titel_vorspann=r"Bauleistung\s*-\s*", art=_P, auftraggeber=()),)),
    # 050 Sömmerda: Ex-post-Informationen als beschriftete Absätze ab „Vergabe-Nr.:“
    Stelle("soemmerda.de", "Stadt Sömmerda", "TH", (Liste(
        "/stadt/aktuelles/vergabe-auftraege", r"<p>\s*(?:<strong>)?\s*Vergabe-Nr\.", titel=(r"Leistungen",), titel_zusatz=None,
        art=_V),)),
    # 082 Rellingen: je H4 „Vergabemitteilung vom TT.MM.JJJJ“ (Datum nur in der Überschrift, vom Baustein nicht gelesen),
    # Felder Maßnahme/Leistung/Vergabeverfahren, „Der Auftrag wurde an die Fa. … vergeben“
    Stelle("rellingen.de", "Gemeinde Rellingen", "SH", (Liste(
        "/wirtschaft/service-links/vergabemitteilungen", r"<h4>(?:\s*<(?:strong|u|span)\b[^>]*>)*\s*Vergabemitteilung vom", bereich=(r"Aktuelle Vergaben", r"<footer"), titel=(r"Ma(?:ß|ss)nahme",),
        art=_V, auftraggeber=()),)),
    # 102 Amt Kleine Elster: je Maßnahme eine H2-Überschrift mit Absätzen (Ausschreibung / Zuschlag / Angebotsfrist)
    Stelle("amt-kleine-elster.de", "Amt Kleine Elster (Niederlausitz)", "BB", (Liste(
        "/verwaltung/aktuelles/aktuelle-ausschreibungen", r"<h2>", bereich=(r'<h1 class="main-headline">', r"</main>"),
        titel_vorspann=r"Ausschreibung\s+(?=Neubau)"),)),
    # 128 Altdorf: zwei beschränkte Ausschreibungen (ex ante) als Absätze „2026-02-34 Blitzschutzarbeiten“ + Ausführungszeitraum;
    # Projekt (Kindergarten St. Georg) steht in der Zeile davor, kein Datum der Veröffentlichung
    Stelle("markt-altdorf.de", "Markt Altdorf", "BY", (Liste(
        "/ausschreibungen-fuer-bauangelegenheiten", r"<p>\s*\d{4}-\d{2}-\d+\s", bereich=(r'class="indexhead__text"', r"Die Ex-ante-Bekanntmachung"),
        art=_P, auftraggeber=()),)),
    # 162 Bondorf: ein Freitext-Absatz „Beschränkte Ausschreibung Gartenbauarbeiten.“ mit Frist, kein Datum
    Stelle("bondorf.de", "Gemeinde Bondorf", "BW", (Liste(
        "/rathaus-gemeinderat/oeffentliche-ausschreibungen", r"<p>\s*Beschr(?:ä|&auml;)nkte Ausschreibung\b", bereich=(r"Die Gemeinde ist verpflichtet", r"<div class=\"section contentpage-below|</main>|<footer"),
        titel_vorspann=r"Beschränkte Ausschreibung\s+", art=_A, auftraggeber=()),)),
    # 176 Fichtenberg: ein Absatz „Öffentliche Ausschreibung – Neubau von drei Löschwasserbehältern“, Firma beauftragt;
    # Datum nur im PDF-Link („… KB, 24.08.2026“)
    Stelle("fichtenberg.de", "Gemeinde Fichtenberg", "BW", (Liste(
        "/rathaus-service/aktuelles/bau/lieferausschreibungen-/-vergabe", r'<p class="hw_fe_parsed_text">\s*<strong>\s*(?:Öffentliche|&Ouml;ffentliche) Ausschreibung',
        bereich=(r"TYPO3SEARCH_begin", r"TYPO3SEARCH_end"), titel_vorspann=r"[ÖO]ffentliche Ausschreibung\s*[–-]\s*", art=_V, auftraggeber=()),)),
    # 203 Neumark (Vogtland): Joomla-Artikel „Information über die Zuschlagserteilung nach § 20 Abs. 3 Nr. 2 VOB/A“ mit
    # „Maßnahme 1/2/3“; Datum und Auftraggeber stehen vor den Maßnahmen (nicht im Block)
    Stelle("neumark-vogtland.de", "Gemeinde Neumark", "SN", (Liste(
        "/aktuelles/amtliche-bekanntmachungen/freihaendige-vergaben-ab-einem-auftragswert-von-mehr-als-15-000-00-eur-ohne-umsatzsteuer",
        r"<p>(?:\s*<(?:span|strong)\b[^>]*>)*\s*Ma(?:ß|ss)nahme\s+\d+:", bereich=(r"com-content-article__body", r"</div>"),
        titel=(r"Ma(?:ß|ss)nahme\s+\d+",), art=_V, auftraggeber=()),), www=False),
    # 220 VG Hainich-Werratal: ein Eintrag „Bekanntmachung über vergebenen Auftrag (UVgO)“; Datum nur „(Zuschlagserteilung: 09.03.2026)“
    Stelle("vg-hainich-werratal.de", "Verwaltungsgemeinschaft Hainich-Werratal", "TH", (Liste(
        "/seite/538179/ausschreibungen-und-auftragsvergaben.html", r"<strong>\s*Bekanntmachung (?:ü|&uuml;)ber vergebene[rn]? Auftra",
        bereich=(r"Dienst- und Lieferauftr", r"Gem(?:ä|&auml;)ß\s*§\s*30 UVgO\s*-\s*Vergabebekanntmachung"),
        titel=(r"Art und Umfang der Leistung",), art=_V),)),
    # 248 Ellerau: WordPress-Seite; Einträge je H4 (Kauf Feuerwehrfahrzeug = VgV offenes Verfahren), der Mietvertrag „Parkcafé“
    # ist keine Vergabe; „Veröffentlicht am Do. 24.02.2022“ (Wochentag vor dem Datum, nicht lesbar) steht vor der H4 im Tabellenkopf
    Stelle("ellerau.de", "Gemeinde Ellerau", "SH", (Liste(
        "/auftragsvergaben/", r"<h4>", bereich=(r'class="entry-content', r"</article>"),
        ausschluss=r"Mietvertrag|Gewerberaum", art=_A, auftraggeber=()),), www=False),
    # 264 Kahla: Bekanntmachungen § 20 Abs. 3 VOB/A und § 30 UVgO als Folge von Absätzen, „Angaben zum Auftraggeber:“,
    # Gegenstand „Art und Umfang der Leistung“, Datum am Ende „Kahla, den 27.09.2024“
    Stelle("kahla.de", "Stadt Kahla", "TH", (Liste(
        "/cs/Ausschreibungen_und_Auslegungen.php", r"<b>\s*Bekanntmachung (?:ü|&uuml;)ber vergebene Auftr", bereich=(r"Start Inhalt", r"Ende Inhalt"),
        titel=(r"Art und Umfang der Leistung",), auftraggeber=(r"Angaben zum Auftraggeber",), art=_V),), www=False),
    # 282 Rechberghausen: Rubrik „Vergebene Aufträge“, je Maßnahme eine H4-Überschrift, darunter die Firma; kein Datum
    Stelle("rechberghausen.de", "Gemeinde Rechberghausen", "BW", (Liste(
        "/de/buergerservice-rathaus/rathaus/ausschreibungen/vergebene-auftraege", r'<h4 class="">', bereich=(r"Informationen (?:ü|&uuml;)ber aktuelle Vergabebekanntmachungen", r"<!--\s*No index start 2|<div id=\"layout03\""),
        art=_V, auftraggeber=()),)),
    # 035 Oßling: Verwaltungsportal-Aufklapper „5. öffentliche Ausschreibungen“ mit vergebener Baumaßnahme (kein Datum);
    # die Abschnitte 1-4 sind leer („Zur Zeit keine …“), der Fahrzeugverkauf danach ist keine Vergabe
    Stelle("ossling.de", "Gemeinde Oßling", "SN", (Liste(
        "/seite/788229/ausschreibung.html", r'<p class="tiny_p">Baumaßnahme\b', bereich=(r"5\. öffentliche Ausschreibungen", r"<hr>"),
        art=_V, auftraggeber=()),)),
    # 068 Klingenberg (VG): Verwaltungsportal; Transparenzbekanntmachung (Datum allein in der ersten Zeile, beabsichtigte
    # Vergabe) und je Los ein Aufklapper „Ex post nach § 20 Abs. 3 VOB/A“ mit Auftragsgegenstand und beauftragtem Unternehmen
    Stelle("gemeinde-klingenberg.de", "Verwaltungsgemeinschaft Klingenberg", "SN", (Liste(
        "/seite/809288/ausschreibungen-vob-vol.html",
        r'<p class="tiny_p">\d{2}\.\d{2}\.\d{4}</p><p class="tiny_p">Transparenzbekanntmachung|<details class="ds-wrap-collabsible"',
        bereich=(r'<div class="template-page', r'id="content_footer"'),
        titel=(r"Auftragsgegenstand", r"LEADER-Vorhaben"), art_muster=((r"Transparenzbekanntmachung", _P),),
        auftraggeber=()),)),
    # 084 Sibbesse: GeoCMS, Ex-post-Transparenz; je Eintrag fett Maßnahme nach <hr />; Datum steht allein als LETZTE Zeile
    # („10.06.2026“), vom Baustein nicht erkannt (nur Datum in den ersten Zeilen)
    Stelle("sibbesse.de", "Gemeinde Sibbesse", "NI", (Liste(
        "/de/exposttransparenz.html", r"<hr\s*/>\s*<p><strong>", bereich=(r"Vergebene Auftr(?:&auml;|ä)ge gem", r"gcmedialist|</article>"), art=_V),)),
    # 104 Amt Mittelholstein: TYPO3-News-Liste; Datum, Schulverband (nur als Label), Titel steht im Teaser nach
    # „Ausschreibungsbekanntmachung:“
    Stelle("amt-mittelholstein.de", "Amt Mittelholstein", "SH", (Liste(
        "/verwaltung-politik/ausschreibungen-vergaben/ausschreibungen-vob/vol/vof/uvgo", r'<article class="news news-list news-list-item"',
        bereich=(r"<main\b", r"</main>"), titel=(r"Ausschreibungsbekanntmachung", r"Ausschreibung"), art=_A, auftraggeber=()),)),
    # 147 Thurnau: TYPO3, je Vergabe eine Überschrift „… – Ex-post-Transparenz“, darunter Lead (Gegenstand), Aktenzeichen,
    # Zuschlag; kein Datum
    Stelle("thurnau.de", "Markt Thurnau", "BY", (Liste(
        "/bauen-wohnen/vergaben-/-beauftragungen", r'<h2 class="element-header\b[^"]*">\s*<span>[^<]*Ex-post-Transparenz',
        bereich=(r"TYPO3SEARCH_begin", r"TYPO3SEARCH_end"), titel=(r"[^:]*Ex-post-Transparenz",), art=_V, auftraggeber=()),)),
    # 164 Burgau: cEasy-Freitext; Überschrift h3 „Beschränkte Ausschreibung gemäß VOB“ (nach Leerzeilen), darunter Gegenstand,
    # Submission, Ausführung; kein Veröffentlichungsdatum
    Stelle("burgau.de", "Stadt Burgau", "BY", (Liste(
        "/Aktuelles/Ausschreibungen", r"<br\s*/>\s*(?:Beschränkte|Öffentliche|Freihändige)[^<]*</h3>",
        bereich=(r'class="mainEditorContentArea', r'class="mainExtraContentArea'),
        titel=(r"(?:Beschränkte|Öffentliche|Freihändige)\s[^:]*",), art=_A, auftraggeber=()),)),
    # 183 Schluchsee: TYPO3-Akkordeon, je Ausschreibung Überschrift und PDF-Link; kein Datum
    Stelle("gemeinde-schluchsee.de", "Gemeinde Schluchsee", "BW", (Liste(
        "/rathaus/ausschreibungen-und-bekanntmachungen/oeffentliche-ausschreibungen", r'<div class="accordion-item card"',
        bereich=(r'<div class="accordion"', r"TYPO3SEARCH_end"), art=_A),)),
    # 204 Neustadt (Hessen): Akkordeon je Vergabebekanntmachung nach § 30 UVgO (Überschrift „Gegenstand - Nummer“), Felder
    # Auftraggeber, beauftragtes Unternehmen, Verfahrensart, Art und Umfang; kein Datum
    Stelle("neustadt-hessen.de", "Stadt Neustadt (Hessen)", "HE", (Liste(
        "/rathaus-politik/rathaus-stadt-neustadt/vergabebekanntmachungen.html", r'<div class="accordion-item wbc-blog-item', art=_V),)),
    # 223 Weinsberg: Einzelartikel (IONAS), Datum „29. September 2026“ (Monatsname) wird vom Baustein nicht erkannt;
    # Listenseite /gewerbe-und-bauen/ausschreibungen/ unbekannt in diesem Baustein
    Stelle("weinsberg.de", "Stadt Weinsberg", "BW", (Liste(
        "/nachrichten/2026/september/oeffentliche-ausschreibung-nach-vob-a/", r'<h1 id="[^"]*" class="headline article-headline',
        bereich=(r"<main\b", r"</main>"), titel=(r"Die Stadt Weinsberg schreibt[^:]*",), art=_A, auftraggeber=()),)),
    # 239 Bobritzsch-Hilbersdorf: Verwaltungsportal, geplante Ausschreibung (h5 Gegenstand, Art/Umfang/Leistungszeitraum),
    # Datum nur „Ort, 6. Mai 2024“ (Monatsname, nicht erkannt)
    Stelle("bobritzsch-hilbersdorf.de", "Gemeinde Bobritzsch-Hilbersdorf", "SN", (Liste(
        "/seite/219430/vergabeinformation.html", r'<h5>[^<]*[A-Za-zÄÖÜäöü][^<]*</h5>\s*<p class="tiny_p"><strong>Art der Leistung',
        bereich=(r"<h2>Informationen", r'id="content_footer"'), art=_P, auftraggeber=()),)),
    # 250 Eschau: Einzelmeldung (Aktuelles) mit Teilnahmewettbewerb des ZV AMME; Datum allein nach der Überschrift, Titel
    # in der Zeile darunter
    Stelle("eschau.de", "Markt Eschau", "BY", (Liste(
        "/markt-eschau/aktuelles/oeffentlicher-teilnahmewettbewerb-nach-voba/", r'<section class="meldung\b',
        titel=(r"\d{1,2}\.\d{1,2}\.\d{4}",), art=_A, auftraggeber=()),)),
    # 266 Kitzscher: Detailseite je Maßnahme (Oberschule, Los 8), Unterlagen auf evergabe.de; kein Datum
    Stelle("kitzscher.de", "Stadt Kitzscher", "SN", (Liste(
        "/wirtschaft/stadtentwicklung/bau-und-planungsleistungen/vergabe-bauleistungen-oberschule-kitzscher", r'<h1 id="pagetitle"',
        bereich=(r'<h1 id="pagetitle"', r"</article>"), titel=(r"Maßnahme",), titel_zusatz=r"Los \d+", art=_A, auftraggeber=()),), www=False),
    # 287 Samerberg: Newsartikel, Datum allein vor der Überschrift, Titel in der Zeile darunter
    Stelle("samerberg.de", "Gemeinde Samerberg", "BY", (Liste(
        "/ausschreibung-winterdienst-fuer-die-gemeinde-samerberg", r'<div class="text-center pubdate">',
        bereich=(r'class="container news-detail"', r"</main>"), titel=(r"\d{1,2}\.\d{1,2}\.\d{4}",), art=_A, auftraggeber=()),), www=False),
    # 303 Weisweil: WordPress-Beitrag; Datum „17. Mai 2023“ (Monatsname) liegt vor dem Block und wird nicht gelesen
    Stelle("weisweil.de", "Gemeinde Weisweil", "BW", (Liste(
        "/oeffentliche-ausschreibung-von-bauleistungen/", r'<div class="entry-content">\s*<p><strong>',
        bereich=(r'<div class="entry-content">', r"</article>"), titel=(r"Öffentliche Ausschreibung von Bauleistungen",), art=_A, auftraggeber=()),)),
    # --- Welle 18, Rest (23.11.2026): Tabellen (eine Zeile je Auftrag, ``tabelle``) und Textseiten -----------------------------
    Stelle("helgoland.de", "Gemeinde Helgoland", "SH", (Liste(
        "/rathaus/rathausundpolitik/vergabebekanntmachung/", r"Auftragsgegenstand", tabelle=True, titel=(r"Auftragsgegenstand[^:]*",),
        datum_muster=r"^Publikation:.*", art=_V, auftraggeber=()),)),
    Stelle("sg-niedernwoehren.de", "Samtgemeinde Niedernwöhren", "NI", (Liste(
        "/rathaus-politik/ausschreibungen/", r"Auftragsgegenstand", tabelle=True, titel=(r"Auftragsgegenstand",), titel_zusatz=r"Ort der Auftragsausführung",
        datum_muster=r"^Datum der Auftragsvergabe:.*", art=_V),)),
    # Hopsten: Tabellen „Ex-ante-Veröffentlichungen“ und „Ex-post-Veröffentlichungen“, je Zeile ein Bekanntmachungs-PDF
    Stelle("hopsten.de", "Gemeinde Hopsten", "NW", (Liste(
        "/wirtschaft/ausschreibungen/", r"Kurzbeschreibung", tabelle=True, titel=(r"Kurzbeschreibung",), datum_muster=r"^Veröffentlichung:.*",
        rubrik=r"<(h\d|strong|b)\b[^>]*>(?:(?!</\1).){0,200}Ex-(?:ante|post)(?:(?!</\1).){0,200}</\1\s*>",
        art_muster=((r"Ex-ante", _P), (r"Ex-post", _V)), auftraggeber=()),)),
    Stelle("aichwald.de", "Gemeinde Aichwald", "BW", (Liste(
        "/start/rathaus+_+service/ausschreibungen+_+vergaben.html", r"Beauftragtes Unternehmen|Zeitraum der Ausschreibung", tabelle=True,
        titel=(r"Auftrag", r"Bauvorhaben"), titel_zusatz=r"Leistung", datum_muster=r"^Datum:.*", ausschluss=r"derzeit keine",
        rubrik=r"<h\d[^>]*>.*?</h\d\s*>", art_muster=((r"Beabsichtigte", _P), (r"Zuschlag|Beschränkte Ausschreibungen ohne", _V)), auftraggeber=()),)),
    Stelle("nussloch.de", "Gemeinde Nußloch", "BW", (Liste(
        "/rathaus-service/oeffentliche-bekanntmachungen/auftragsvergaben-nach-20-abs-3-vob/a/seite-1/suche-none", r"beendete Ausschreibung", tabelle=True,
        titel=(r"beendete Ausschreibung",), art=_V, auftraggeber=()),)),
    # Belm: Ex-ante-Tabelle (Ausführungszeitpunkt) und Ex-post-Tabelle (Auftragnehmer); Spaltenköpfe entscheiden die Art
    Stelle("belm.de", "Gemeinde Belm", "NI", (Liste(
        "/Bauen-Wohnen/Bauen-Baugebiete/Vergabe-von-Auftr%C3%A4gen/", r"Auftragsgegenstand", tabelle=True, titel=(r"Auftragsgegenstand",),
        titel_zusatz=r"Ort der Vertrags-? ?ausführung", art_muster=((r"Ausführungszeitpunkt", _P),), auftraggeber=()),)),
    Stelle("dargun.de", "Stadt Dargun", "MV", (Liste(
        "/ausschreibung-vergabe.html", r"Aktenzeichen", tabelle=True, titel=(r"Bezeichnung",), datum_muster=r"^Datum:.*", art=_V, auftraggeber=()),)),
    Stelle("vg-montabaur.de", "Verbandsgemeinde Montabaur", "RP", (Liste(
        "/leben-erleben/wirtschaft/zentrale-vergabestelle/aktuelle-ausschreibungen/", r"ELViS", tabelle=True,
        titel=(r"Öffentliche Ausschreibung[^:]*", r"Ausschreibung nach UVgO", r"Beschränkte Ausschreibungen[^:]*", r"Ausschreibungen nach VgV[^:]*"),
        ausschluss=r"Liegen momentan nicht vor", art=_A, auftraggeber=()),
        # Welle 39 (29.11.2026): „Aktuelle Auftragsvergaben“, je Maßnahme eine Tabelle (Titelzeile mit Zeitraum der Ausführung, dann
        # Vergabeverfahren, Los, Auftragnehmer), gruppiert nach Orten; kein Datum der Veröffentlichung
        Liste(
            "/leben-erleben/wirtschaft/zentrale-vergabestelle/aktuelle-auftragsvergaben/", r"Auftr+agnehmer", tabelle=True, titelzeile=True,
            titel=(r"Los",), titel_rubrik=True, rubrik_im_text=True, schluessel_pruefsumme=True, art=_V, auftraggeber=()))),
    # VG Rüdesheim: Maßnahme als Gruppenzeile über den Gewerken
    Stelle("vg-ruedesheim.de", "Verbandsgemeinde Rüdesheim", "RP", (Liste(
        "/ihre-verbandsgemeinde/service/zentrale-vergabestelle/aktuelle-ausschreibungen/", r"Öffentliche Ausschreibungen|Auftragsgegenstand", tabelle=True,
        titel=(r"Öffentliche Ausschreibungen[^:]*", r"Auftragsgegenstand"), titel_rubrik=True, rubrik=r"<h\d[^>]*>.*?</h\d\s*>",
        art_muster=((r"beabsichtigte", _P), (r"Öffentliche Ausschreibung", _A)), auftraggeber=()),)),
    Stelle("lg-buttstaedt.de", "Stadt Buttstädt", "TH", (Liste(
        "/buergerservice/ausschreibungen/vergabe-von-auftraegen", r"Name und Anschrift des Auftraggebers", tabelle=True,
        titel=(r"Auftragsgegenstand", r"Art und Umfang der Leistung"), titel_zusatz=r"Ort", datum_muster=r"^Erstellt am:.*", auftraggeber=()),), www=False),
    Stelle("lucka.de", "Stadt Lucka", "TH", (Liste(
        "/wirtschaft-wohnen-lucka/ausschreibungen-stadt-lucka", r"Vergabeverfahren", tabelle=True, titel=(r"Bauvorhaben", r"Leistung"),
        titel_zusatz=r"Auftragsgegenstand", art_muster=((r"Zeitraum der Ausführung", _P),), auftraggeber=()),)),
    Stelle("herzlake.de", "Samtgemeinde Herzlake", "NI", (Liste(
        "/machen/bauen-wohnen/ex-post-transparenz/", r"beauftragten Unternehmens", tabelle=True, titel=(r"Auftragsgegenstand[^:]*",), art=_V),)),
    Stelle("altheim-info.de", "Gemeinde Altheim", "BW", (Liste(
        "/aktuelles/ausschreibungen-und-vergaben/", r"Vergebene Aufträge|Aktuelle Ausschreibungen", tabelle=True,
        titel=(r"Vergebene Aufträge", r"Aktuelle Ausschreibungen"), ausschluss=r"Momentan gibt es keine",
        titel_vorspann=r"\d{2}\.\d{2}\.\d{4}\s*", titel_nachspann=r"\s*\(PDF\)$", datum_muster=r"^Vergebene Aufträge:\s*\d{2}\.\d{2}\.\d{4}",
        art_muster=((r"Vergebene", _V),), auftraggeber=()),), www=False),
    # Voerde: Einträge verweisen auf das Deutsche Ausschreibungsblatt (Vergabenummer S-VOERDE-…)
    Stelle("voerde.de", "Stadt Voerde (Niederrhein)", "NW", (Liste(
        "/wirtschaft-arbeit/ausschreibungen", r"Vergabenummer", tabelle=True, titel=(r"Auftrag",), art=_A, auftraggeber=()),)),
    Stelle("vg-eutin-suesel.de", "Stadt Eutin", "SH", (Liste(
        "/Stadt-Eutin/Rathaus/Ausschreibungen/", r"Fachdienst", tabelle=True, titel=(r"Inhalt",), datum_muster=r"^Datum:.*",
        titel_nachspann=r"(?<=Eutin)\s+(?:Die|Der|Das|In)\s.*$", auftraggeber=()),)),  # Zelle: Titel fett, dann Absätze Text
    Stelle("lg-uder.de", "Verwaltungsgemeinschaft Uder", "TH", (Liste(
        "/verwaltung/ausschreibungen/vergabe/vergabeinformation", r"Ausführende Firma", tabelle=True, titel=(r"Auftragsgegenstand",), art=_V,
        auftraggeber=()),)),
    Stelle("jettingen.de", "Gemeinde Jettingen", "BW", (Liste(
        "/de/Rathaus/-Vergaben-Ausschreibungen", r"Bauvorhaben", tabelle=True, titel=(r"Bauvorhaben",), titel_zusatz=r"Leistung",
        rubrik=r"<h\d[^>]*>.*?</h\d\s*>", art_muster=((r"Beabsichtigte", _P), (r"Vergebene", _V), (r"Öffentliche", _A)), auftraggeber=()),)),
    Stelle("luehe.de", "Samtgemeinde Lühe", "NI", (Liste(
        "/veroeffentlichung/typ/2241/Auftragsvergaben.html", r"Ausgabe", tabelle=True, titel=(r"Ausgabe",), datum_muster=r"^Er\s?schie\s?nen:.*",
        art_muster=((r"Ex-Ante", _P), (r"Ex-Post|Bieterinformation", _V), (r"Vergabeunterlagen", _A)), auftraggeber=()),)),
    # Friedland: Bekanntmachungen aller Art je Jahr; nur Zeilen mit „Vergabe“
    Stelle("friedland-nl.de", "Stadt Friedland (Niederlausitz)", "BB", (Liste(
        "/bekanntmachungen/index.php", r"Veröffentlicht am", tabelle=True, titel=(r"Titel",), datum_muster=r"^Veröffentlicht am:.*",
        ausschluss=r"^(?!.*Vergabe)", titel_nachspann=r"\s+Bereitgestellt von.*$", art=_V, auftraggeber=()),)),
    # Textseiten (Einzelartikel bzw. Bekanntmachung als Felder)
    Stelle("durach-allgaeu.de", "Gemeinde Durach", "BY", (Liste(
        "/news/detail/beschraenkte-ausschreibung", r"<h1\b", bereich=(r"<h1\b", r"TYPO3SEARCH_end"), titel=(r"Beschränkte Ausschreibung",), art=_P,
        auftraggeber=()),), www=False),
    Stelle("unterneukirchen.de", "Verwaltungsgemeinschaft Unterneukirchen", "BY", (Liste(
        "/ausschreibung-errichtung-eines-allwetterplatzes-in-84556-kastl/", r"<h2\b", bereich=(r"<main\b", r"Vorheriger Beitrag|<footer"),
        titel=(r"Maßnahme",), art=_A),)),
    # Kappeln (iKISS): die Seite liefert nur mit ihrer Abfrage ``ModID=255&FID=…`` Inhalt
    Stelle("kappeln.de", "Stadt Kappeln", "SH", (Liste(
        "/Unsere-Stadt/Mitteilungen/%C3%96ffentliche-Bekanntmachung-Auftragsvergabe-zur-Instandsetzung-des-%C3%B6stlichen-Trichters-des-Heringszaunes.php"
        "?ModID=255&FID=2989.68808.1", r"<article\b", bereich=(r"<article\b", r"Kurzmen|<footer"), titel=(r"Auftragsgegenstand",), art=_V),)),  # Datum vor der Überschrift
    Stelle("bruchhausen-vilsen.de", "Samtgemeinde Bruchhausen-Vilsen", "NI", (Liste(
        "/portal/bekanntmachungen/bekanntmachung-von-erteilten-bauauftraegen-nach-vob-a-900000168-21890.html?rubrik=900000002",
        r"Die Samtgemeinde Bruchhausen-Vilsen gibt", bereich=(r"Inhaltsbereich", r"javascript:history\.back"), titel=(r"Baumaßnahme",),
        titel_zusatz=r"Angebot für", datum_muster=r"Amtliche Bekanntmachung vom \d{2}\.\d{2}\.\d{4}", art=_V),)),
    # Langelsheim (iKISS): Überschrift (h5) je Verfahren unter der Rubrik (h2); die Datei-Links liefern unserem User-Agent
    # HTTP 404 (siehe kommunal_links), der Eintrag steht im Text
    Stelle("langelsheim.de", "Stadt Langelsheim", "NI", (Liste(
        "/Verwaltung-Politik/Ausschreibung-Vergabe/Ausschreibungen/", r"<h5\b", bereich=(r"<h1", r"Weitere Informationen"),
        rubrik=r"<h2\b[^>]*>.*?</h2\s*>", art_muster=((r"Absicht", _P), (r"Öffentliche Ausschreibung", _A)), auftraggeber=()),
        # Welle 39 (29.11.2026): „Vergabeentscheidungen“, je Maßnahme eine Tabellenzeile, je Auftrag eine Datei. Die Dateien
        # (loadDocument.phtml) antworten unserem User-Agent mit HTTP 404 – Sperre, nur Listenangaben (docs/sperren.md)
        Liste(
            "/Verwaltung-Politik/Ausschreibung-Vergabe/Vergabeentscheidungen/", r'<li class="link-list_item', bereich=(r"Folgende Beauftragungen", r"</main>|<footer"),
            rubrik=r"<td\b[^>]*>(?:(?!</td>|<ul\b).)*", titel_rubrik=True, rubrik_gruppe=(r"^(.+?)\s*Die Vergabeentscheidung",),
            titel_nachspann=r"\s*\(\s*PDF,.*$", rubrik_im_text=True, schluessel_pruefsumme=True, ende=r"</li>", art=_V, auftraggeber=()))),
    # Nachtrag 23.11.2026 (Hinweis der Kommunal-Scan-Sitzung): Pleidelsheim (Hirsch & Wölfl), je Eintrag ein Akkordeon-Rahmen
    # mit h2-Titel; die Ausschreibung verweist auf ihr PDF (Begleitdatei), die Vergaben stehen nur im Text (Art der Vergabe,
    # Leistung, Unternehmen). Beide Seiten hier, damit der Host in einer Kennung bleibt; kein Datum auf den Seiten.
    Stelle("pleidelsheim.de", "Gemeinde Pleidelsheim", "BW", tuple(Liste(
        f"/rathaus-buergerservice-gemeinderat/ausschreibungen/{pfad}", r'<div id="c\d+" class=" frame frame-accordion',
        bereich=(r"TYPO3SEARCH_begin", r"TYPO3SEARCH_end"), art=art, auftraggeber=())
        for pfad, art in (("oeffentliche-und-beschraenkte-ausschreibungen", _A), ("veroeffentl-von-vergaben", _V)))),
    # 25.11.2026 (Nachlese der Unternehmen, Klasse E): Berliner Wasserbetriebe AöR, drei Tabellen geplanter EU-weiter
    # Ausschreibungen für Ingenieurleistungen (Werke, Netze, Rahmenverträge Netze; Stand Juni 2026), je Zeile eine
    # Vorinformation. Laufende Verfahren stehen auf der Plattform der Vergabekooperation Berlin (Konto), nicht hier. Titel:
    # „Ort/Maßnahme“ (Netze: Projektnummer und Straße), sonst die Kurzbeschreibung (Werke; Maßnahme „n.n.“). Kein Datum.
    Stelle("bwb.de", "Berliner Wasserbetriebe", "BE", (Liste(
        "/de/ausschreibungen-und-vergabe.php", r"Leistungsbeginn, geplant", tabelle=True, bereich=(r"<main\b", r"</main>"),
        titel=(r"Ort/Maßnahme(?=:(?!\s*n\.\s?n\.))", r"Kurzbeschreibung"), art=_P, auftraggeber=()),)),
    # 25.11.2026 (Zweckverbands-Nachlese mit Sitemap): Verbände mit vergebenen Aufträgen nur auf der eigenen Seite.
    # Wasserbeschaffungsverband Mittelschwansen: Tabelle nach § 20 VOB/A (Monat, Verfahren, Leistung, Ort, Unternehmen)
    Stelle("wbv-mittelschwansen.de", "Wasserbeschaffungsverband Mittelschwansen", "SH", (Liste(
        "/ausschreibungen", r"beauftragten", tabelle=True, titel=(r"Art und Umfang der Leistung",), titel_zusatz=r"Ort der Ausführung",
        art=_V, auftraggeber=()),)),
    # Wasserverband Nordangeln: „Ausschreibungsergebnisse“ auf der Seite Aktuelles, Ninja-Tables-Tabelle mit leerer
    # Kopfzeile; die Spalten entsprechen der Vorlage des Landes (wie Mittelschwansen). Drei gleiche Zeilen (Mai 2026,
    # Grundhof) stehen so in der Tabelle und zählen je für sich („-2“, „-3“).
    Stelle("wv-nordangeln.de", "Wasserverband Nordangeln", "SH", (Liste(
        "/aktuelles/", r'data-placeholder="Add New"', tabelle=True, bereich=(r">Ausschreibungsergebnisse<", r"<footer|</main>"),
        spalten=("Auftragsvergabe", "Vergabeverfahren", "Art und Umfang der Leistung", "Ort der Ausführung", "Name des beauftragten Unternehmens"),
        titel=(r"Art und Umfang der Leistung",), titel_zusatz=r"Ort der Ausführung", art=_V, auftraggeber=()),)),
    # Gewässerunterhaltungsverband Schwarza/Königseer Rinne: je Auftrag ein Absatz (Gegenstand) und darunter eine Liste
    # (Vergabeverfahren, beauftragtes Unternehmen, Zeitraum); nur über http erreichbar
    Stelle("gewaesserunterhaltungsverband-schwarza-koenigseer-rinne.de", "Gewässerunterhaltungsverband Schwarza/Königseer Rinne", "TH", (Liste(
        "/Informationspflicht-zu-Vergaben/", r"<p>(?:(?!</p>).)*</p>\s*<ul>", bereich=(r"Folgende Auftr", r"</main>|<footer|cm_content_footer"),
        # iHWSK-Gutachten: der Nachsatz „unter Berücksichtigung der Ermittlung der Starkregengefährdung …“ bleibt im Volltext
        titel_nachspann=r"\s+unter Berücksichtigung der Ermittlung der Starkregengefährdung.*$", art=_V, auftraggeber=()),), www=False, http=True),
    # Regionalverband Ostwürttemberg: vergebene Aufträge nach § 30 UVgO als Akkordeon (Projekt als Kopf, Angaben beschriftet);
    # ohne www: das Zertifikat vom 07.12.2026 gilt nur für ostwuerttemberg.org (Nachtlauf 06.12.: Kette unvollständig, danach www abgelehnt)
    Stelle("ostwuerttemberg.org", "Regionalverband Ostwürttemberg", "BW", (Liste(
        "/verband/vergebene_auftraege/", r'<div class="card">', bereich=(r'class="accordion"', r'class="footer"'),
        titel_zusatz=r"Auftragsgegenstand", art=_V),), www=False),
    # VHS-Zweckverband Rhein-Sieg: Akkordeon „Öffentliche Bekanntmachungen“, darin auch Satzung und Korruptionsbekämpfung;
    # nur Kästen mit „Vergabe“ im Kopf
    Stelle("vhs-rhein-sieg.de", "Volkshochschulzweckverband Rhein-Sieg", "NW", (Liste(
        "/oeffentliche-bekanntmachungen/", r'<div class="panel acc-group">', bereich=(r"Öffentliche Bekanntmachungen", r"</main>|<footer"),
        ausschluss=r"^(?!.*Vergabe)", titel_vorspann=r'Bekanntmachung Vergabe\s*"?', titel_nachspann=r'"$', art=_V),)),
    # ZV Nord-Ost-Gruppe Neunburg vorm Wald: „Vergabeinformationen“, je Auftrag ein Textbaustein a) Leistung b) Verfahren
    # c) Unternehmen d) Zeitraum unter den Jahresüberschriften „Gewerke 2026“ …
    Stelle("nog-neunburg.de", "Zweckverband zur Wasserversorgung der Nord-Ost-Gruppe Neunburg vorm Wald", "BY", (Liste(
        "/bekanntmachungen/", r'<div id="c\d+" class="csc-default[^"]*">\s*<!--\s*(?:Header|Text|Image block): \[begin\] -->',
        # nur Bausteine, deren erste Zeile „a) …“ ist (nicht die Jahresüberschriften, Kontakt und Aktuelles darunter)
        bereich=(r"Gewerke 20\d\d", r"</body>"), ausschluss=r"^(?!.* a\) )", titel_vorspann=r"a\)\s*", art=_V, auftraggeber=()),)),
    # Welle 25 (25.11.2026): Bezirk Schwaben, Akkordeon „Ex-Post-Bekanntmachungen“ (Kopf „Gegenstand: TT.MM.JJJJ“, darin
    # Auftraggeber, Verfahren mit Vergabenummer BS_JJJJ_NNN, Auftragsgegenstand, Ort, Zeitraum, beauftragtes Unternehmen)
    Stelle("bezirk-schwaben.de", "Bezirk Schwaben", "BY", (Liste(
        "/ausschreibungen/", r'<div id="" class="card accordion-item\b', bereich=(r"Ex-Post-Bekanntmachungen", r"accordion-footer"),
        titel=(r"Auftragsgegenstand",), art=_V, datum_muster=r"^.+:\s*\d{1,2}\.\d{1,2}\.\d{4}$"),)),
    # Welle 26 (25.11.2026): Gemeinde Edewecht, „Ex-post/ante-Transparenz“ – je Verfahren ein Beitrag (Titel, Vergabeverfahren,
    # Ort; nach Zuschlag Auftragnehmer und Auftragsdatum). Nur die Beiträge mit Auftragnehmer: 177 weitere tragen den
    # Status „offen“ ohne jedes Datum (bis 2019 zurück), sie sind keine erkennbar laufenden Ausschreibungen
    Stelle("edewecht.de", "Gemeinde Edewecht", "NI", (Liste(
        "/aktuell/ausschreibungen/ex-post-transparenz/", r'<article class="post-\d+ ausschreibung type-ausschreibung\b',
        art=_V, pflicht=r"^Auftragnehmer:", datum_muster=r"^Auftragsdatum:\s*\d{1,2}\.\d{1,2}\.\d{4}"),), www=False),
    # --- Welle 27 (27.11.2026): weitere Ex-post-Listen aus dem Abgleich der Städte und kleinen Kommunen ---------------
    # Halberstadt (GeoCMS-Seite, ohne Dateien): eine Tabelle nach § 20 Abs. 3 VOB/A und § 30 UVgO mit Auftraggeber
    # (auch Verbandsgemeinde Egelner Mulde, Entsorgungswirtschaft Harz u. a.), Vergabenummer, Datum, Verfahren,
    # Gegenstand, Ort und beauftragtem Unternehmen
    Stelle("halberstadt.de", "Stadt Halberstadt", "ST", (Liste(
        "/de/vergebene-auftraege.html", r"Vergabenummer", tabelle=True, titel=(r"Auftragsgegenstand",), art=_V),)),
    # Hohe Börde (TYPO3): Akkordeon „In Auftrag gegebene Bauvorhaben“ je Zeitraum, darin je Auftrag ein Absatz mit der
    # Maßnahme fett und darunter Auftraggeber, Verfahren, Auftragsgegenstand, Ort, Auftragnehmer; kein Tagesdatum. Die
    # Absätze sind unregelmäßig (``<p><i><strong>``, ``<p><br><strong>``, elf Aufträge in einem Absatz, Angaben über zwei
    # Absätze verteilt): ein Eintrag beginnt deshalb bei jeder fetten Maßnahme
    Stelle("hoheboerde.de", "Gemeinde Hohe Börde", "ST", (Liste(
        "/wirtschaft-bauen-verkehr/ausschreibung-e-vergabe", r"<strong>\s*[^<\s]", bereich=(r"In Auftrag gegebene Bauvorhaben", r"</main>|<footer"),
        # „Auftragsgegenstand: Los 27 TischlerarbeitenOrt der Ausführung: …“ (Zeilenumbruch fehlt teils)
        titel_zusatz=r"Auftragsgegenstand", titel_nachspann=r"\s*Ort der Ausführung\s*:.*$", pflicht=r"Auftragnehmer", art=_V),)),
    # --- Welle 28 (27.11.2026) ---
    # Norderstedt (iKISS) „vergebene Aufträge“: Akkordeon je Auftrag (Überschrift „Gebäudewirtschaft / Maßnahme - Gewerk“),
    # darin Auftraggeber, Kontakt, Verfahren, Ort, Gegenstand, beauftragtes Unternehmen und Monat („11/2026“)
    Stelle("norderstedt.de", "Stadt Norderstedt", "SH", (Liste(
        "/Politik-und-Rathaus/Ausschreibungen/Vergebene-Auftr%C3%A4ge/", r'<h2 class="accordion-title"',
        # Ende großschreibungsgenau: die Akkordeons tragen selbst ``<div class="randspalte …">``
        bereich=(r'<div id="readthis"', r"</main>|<footer|(?-i:Randspalte)"), art=_V),)),
    # Buxtehude (NOLIS) „Vergabewesen“: Tabelle der Zuschlagserteilungen; die Köpfe sind verrutscht – unter „Ort der
    # Ausführung“ steht die Leistung, unter dem ersten „Zeitraum der Ausführung“ der Ort
    Stelle("buxtehude.de", "Hansestadt Buxtehude", "NI", (Liste(
        "/stadt-verwaltung/vergabewesen/", r"Name des Auftragnehmers", tabelle=True, titel=(r"Ort der Ausführung",),
        titel_zusatz=r"Zeitraum der Ausführung", art=_V, auftraggeber=()),)),
    # Leinefelde-Worbis (IONAS) „Bekanntmachungen“: Akkordeon je Vergabe („Auftragsvergabe in Anlehnung an § 20 Abs. 3
    # VOB/A“), darin „Leistung: …“, Verfahren, „Vergabenummer: 14/2026“ und das beauftragte Unternehmen
    Stelle("leinefelde-worbis.de", "Stadt Leinefelde-Worbis", "TH", (Liste(
        "/de/rathaus/stadtverwaltung/ausschreibungen-bekanntmachungen/bekanntmachungen/", r'<li class="accordion-item"',
        bereich=(r'class="xhtmlcomponent component-accordion', r"</main>|<footer"), titel=(r"Leistung",), art=_V, auftraggeber=(),
        ausschluss=r"Endbericht"),)),  # „kommunalen Wärmeplanung$“ gestrichen (08.12.2026): griff nie, „Endbericht“ genügt
    # --- Welle 30 (28.11.2026) ---
    # Amt Löcknitz-Penkun: je Verfahren ein Kasten mit Kopf „TT.MM.JJJJ Gemeinde … – Maßnahme“. „Auftragsvergaben“ nach dem
    # VHB-Muster (a) Auftraggeber mit „Name: …“, b) Verfahren, c) Auftragsgegenstand = Gewerk, e) beauftragtes Unternehmen)
    # oder mit verlinkter EU-Bekanntmachung; „Bau“ = Ausschreibungen mit PDF der Bekanntmachung, dazwischen eine
    # „Vorinformation im Rahmen der Binnenmarktrelevanz“
    Stelle("amt-loecknitz-penkun.de", "Amt Löcknitz-Penkun", "MV", tuple(Liste(
        pfad, r'<div class="textbox">\s*<h3>', bereich=(r'<main id="main"', r"</main>"), titel_vorspann=r"\d{1,2}\.\d{1,2}\.\d{4}\s*",
        titel_zusatz=r"Auftragsgegenstand", zusatz_ohne_wiederholung=True, datum_muster=r"^\d{1,2}\.\d{1,2}\.\d{4}\s",
        auftraggeber=(r"Name",), art_muster=arten) for pfad, arten in (
            ("/ALP/Ausschreibung_Vergabe/auftragsvergaben.php", ((r".", _V),)),
            ("/ALP/Ausschreibung_Vergabe/bau.php", ((r"^\S+\s+Vorinformation", _P), (r".", _A)))))),
    # --- Welle 34 (28.11.2026) ---
    # Amt Föhr-Amrum: Verwaltungsportal-Bekanntmachungen aller Art (Sitzungen, Satzungen, Bauleitplanung …) als Tabellen je
    # Körperschaft (Überschrift h2.legacy_h4 „Midlum“, „Wyk auf Föhr“, „Zweckverband …“), Zeile = „Veröffentlicht am
    # (Bereitstellungstag)“ | Titel | PDF. Nur Zeilen mit Titel „Vergabeinformation nach § 20 Abs. 3 VOB/A bzw. § 30 Abs. 1 UVgO
    # …“ (ex post); Auftraggeber = Körperschaft der Überschrift (Gemeinden als „Gemeinde …“, Wyk auf Föhr ist Stadt). Ältere
    # Einträge wandern ins Archiv: beide Seiten mit demselben Quell-Pfad
    Stelle("amtfa.de", "Amt Föhr-Amrum", "SH", tuple(Liste(
        pfad, r"Veröffentlicht am", tabelle=True, rubrik=r'<h2 class="legacy_h4">.*?</h2\s*>', titel=(r"Titel",),
        titel_vorspann=r"(?:Landschaftszweckverband\s+)?Vergabeinformation\s+(?:nach\s+|gemäß\s+)?§\s*\d+\s*(?:Abs\.\s*\d+\s*)?"
                       r"(?:VOB\s*/?\s*A|UVgO)(?:\s*,\s*Abs\.\s*\d+)?\s*",
        datum_muster=r"^Veröffentlicht am.*", pflicht=r"^Titel:\s*(?:\S+\s+)?Vergabeinformation", art=_V, auftraggeber=(),
        auftraggeber_rubrik=((r"^(?:Amt|Stadt|Zweckverband|Landschaftszweckverband)\b.*", r"\g<0>"), (r"^Wyk auf Föhr$", "Stadt Wyk auf Föhr"),
                             (r"^.+$", r"Gemeinde \g<0>")),
        quell_pfad="/bekanntmachungen") for pfad in ("/bekanntmachungen", "/bekanntmachungen/archiv"))),
    # --- Welle 35 (28.11.2026) ---
    # Landgemeinde Stadt Großbreitenbach „Auftragsvergaben“ (Verwaltungsportal): je Auftrag ein Aufklappelement
    # details.ds-wrap-collabsible, Titel im summary, darin „Informationen nach § 20 Absatz 3 VOB/A bzw. § 30 Absatz 1 UVgO über
    # die Erteilung eines Auftrages“ mit Feldern (Vergabeverfahren, Auftragsgegenstand, Ort, beauftragtes Unternehmen,
    # „veröffentlicht am: TT.MM.JJJJ“)
    Stelle("lg-grossbreitenbach.de", "Landgemeinde Stadt Großbreitenbach", "TH", (Liste(
        "/seite/472192/auftragsvergaben.html", r'<details class="ds-wrap-collabsible', datum_muster=r"veröffentlicht am.*", art=_V,
        auftraggeber=()),)),
    # --- Welle 36 (28.11.2026) ---
    # Stadt Wittingen „Auftragsvergaben (Ex-post-Transparenz)“ (Verwaltungsportal): nach der Überschrift „Information über
    # Zuschlagserteilungen …“ je Auftrag ein Block bis zum nächsten <hr> mit Beschriftungen als eigenen Absätzen
    # (Vergabeverfahren, „Auftragsgegenstand bzw. Art und Umfang der Leistung“, Ort, Auftragnehmer, Ausführungszeitraum);
    # kein Datum der Veröffentlichung (der Ausführungszeitraum ist keins)
    Stelle("wittingen.eu", "Stadt Wittingen", "NI", (Liste(
        "/seite/771528/auftragsvergaben-ex-post-transparenz.html", r"<hr\b",
        bereich=(r"Information über Zuschlagserteilungen", r'<div class="ds-|</main>|<footer'),
        titel=(r"Auftragsgegenstand bzw\. Art und Umfang der Leistung",), pflicht=r"^Auftragnehmer", art=_V, auftraggeber=()),)),
    # --- Welle 37 (29.11.2026) ---
    # Stadt Haselünne „Ex-Post-Transparenz“ (IONAS): nach der Tabelle mit dem Auftraggeber je Maßnahme ein Absatz „Maßnahme: …“
    # und eine Tabelle (Verfahren, Gegenstand, Ort, beauftragtes Unternehmen); kein Datum je Zeile, das Feld bleibt leer. Ab
    # „Sofortprogramm“ folgen alte Förderblöcke (2021–2024) und ein Sportverein: nicht Teil der Liste
    Stelle("haseluenne.de", "Stadt Haselünne", "NI", (Liste(
        "/wirtschaft-bauen/ex-post-foerderungen/", r"Vergabeverfah", tabelle=True, bereich=(r"Anschrift, Telefon-", r"Sofortprogramm"),
        rubrik=r'<p class="paragraph">(?:\s|&nbsp;| )*<strong>\s*Maßnahme:(?:(?!</p>).)*</p>', titel=(r"Auftragsgegenstand",), titel_rubrik=True,
        rubrik_vorspann=r"Maßnahme:\s*", schluessel_pruefsumme=True, art=_V, auftraggeber=()),)),
    # --- Welle 38 (29.11.2026) ---
    # Gemeinde Vechelde (NOLIS) „Vergabebekanntmachungen nach Durchführung“: je Auftrag ein Block zwischen <hr> mit „Vergabe: …“
    # fett und Auftraggeber, Auftragnehmer, Vergabeart, Art und Umfang, Zeitraum als Absätze; kein Datum der Veröffentlichung
    Stelle("vechelde.de", "Gemeinde Vechelde", "NI", (Liste(
        "/rathaus/ausschreibungen-und-auftragsbekanntmachung/vergabebekanntmachungen-nach-durchfuehrung/", r"<p[^>]*>\s*<strong>\s*Vergabe:",
        bereich=(r'id="nolis_content_site"', r'<div class="tabelle_katalog"|<div id="content_navigation"'), titel_vorspann=r"Vergabe:\s*",
        pflicht=r"^Auftragnehmer", art=_V),)),
    # --- Welle 40 (01.12.2026): Städte mit Vergaben als Text (Bauweg der Recherche, an den Seiten nachgeprüft) ---
    # Heilbronn: je Auftrag ein Inhaltselement, erste Zeile die Dienststelle; derselbe Gegenstand an mehreren Orten
    Stelle("heilbronn.de", "Stadt Heilbronn", "BW", (Liste(
        "/rathaus/ausschreibungen-auftragsvergaben/auftragsvergaben.html", r'<div id="c\d+" class="frame frame-default frame-type-text',
        bereich=(r'id="main-content"', r"</main>|<footer"), titel=(r"Auftragsgegenstand",), titel_zusatz=r"Ort der Ausführung",
        zusatz_ohne_wiederholung=True, pflicht=r"^Name des beauftragten", art=_V, auftraggeber=()),)),
    # Mainz: Akkordeon, Titel mit interner Vergabenummer; „Mainz, 02.06.2026 / SR“ ist Ort und Datum der Unterschrift
    Stelle("mainz.de", "Landeshauptstadt Mainz", "RP", (Liste(
        "/service-nutzen/dezernate-und-aemter/aemter/vergebene-auftraege", r'<section\b[^>]*class="[^"]*SP-SubSection[^"]*SP-Collapsible',
        bereich=(r"<main\b", r"</main>|<footer"), pflicht=r"^Name des AN", ende=r"</section>", art=_V, auftraggeber=()),)),
    # Landkreis Schaumburg: Akkordeon „Abgeschlossene Vergabeverfahren“, auch für Samtgemeinden des Kreises
    Stelle("schaumburg.de", "Landkreis Schaumburg", "NI", (Liste(
        "/Aktuelles/Ausschreibungen/", r'<h2 class="accordion-title"',
        bereich=(r'id="Ausschreibungen_Abgeschlossene_Vergabeverfahren"', r'id="Geplante_Vergabeverfahren"'),
        titel_vorspann=r"Abgeschlossene[ns]?(?:de)?\s+Vergabeverfahren\s*[-–]?\s*", pflicht=r"^Name und Anschrift des Auftragnehmers", art=_V,
        auftraggeber=(r"Name und Anschrift des Auftraggebers",)),)),
    Stelle("ettlingen.de", "Stadt Ettlingen", "BW", (Liste(
        "/informieren/aktuelles/vergabebekanntmachungen/vergebene+auftraege", r'<h3 class="toggle_title">',
        titel_vorspann=r"\d{4}-\d{3}\s+", titel_zusatz=r"Auftragsgegenstand", zusatz_ohne_wiederholung=True,
        pflicht=r"^Name des beauftragten", art=_V, auftraggeber=()),)),
    # Kreis Stormarn: „Vergabe Nr. 249 vom 29. April 2026“, darunter eine Liste (Auftraggeber, Verfahren, Ort, Leistung, Firma);
    # das Datum ist das der Vergabe. Die Seite liefert nur mit ihrer Abfrage Inhalt
    Stelle("kreis-stormarn.de", "Kreis Stormarn", "SH", (Liste(
        "/service/lvw/leistungen/index.html?lid=320", r"<p><strong>Vergabe Nr",
        titel_html=r"<ol>\s*<li>.*?</li>\s*<li>.*?</li>\s*<li>(.*?</li>\s*<li>.*?)</li>", pflicht=r"^Vergabe Nr", art=_V, auftraggeber=()),)),
    # Landkreis Hersfeld-Rotenburg: je eine Tabelle VOB/A und UVgO, Spalte „veröffentlich(t) am“
    Stelle("hef-rof.de", "Landkreis Hersfeld-Rotenburg", "HE", (Liste(
        "/wirtschaft-zukunftsregion/wirtschaft-zukunftsregion/ausschreibungen-zentrale-vergabestelle/", r"beauftragt?en Unternehmens", tabelle=True,
        bereich=(r'id="accordion-2-0"', r"<footer"), titel=(r"Auftragsgegenstand", r"Art und Umfang der Leistung"),
        titel_zusatz=r"Ort der Ausführung|Beschaffungsstelle", datum_muster=r"^veröffentlich\w*\s+am:?\s*\d{1,2}\.\d{1,2}\.\d{4}", art=_V, auftraggeber=()),)),
    Stelle("sindelfingen.de", "Stadt Sindelfingen", "BW", (Liste(
        "/bauen-wirtschaft/ausschreibungen", r"<hw-slideblock-element\b", bereich=(r"Vergebene Aufträge", r"</main>|<footer"),
        titel=(r"Auftragsgegenstand",), pflicht=r"^Name des beauftragten", art=_V, auftraggeber=()),)),
    # Heidelberg: je Auftrag eine zweispaltige Tabelle mit Nummer vor dem Wert
    Stelle("heidelberg.de", "Stadt Heidelberg", "BW", (Liste(
        "/HD/Rathaus/Erteilte+Auftraege.html", r'<table class="show-grid"', titel=(r"Auftragsgegenstand",), titel_vorspann=r"\d+\.\s+",
        pflicht=r"^Name des beauftragten Unternehmens", ende=r"</table>", art=_V, auftraggeber=()),)),
    # Köthen: ein Absatz je Auftrag, die Vergabenummer steht vor dem Gegenstand
    Stelle("koethen-anhalt.de", "Stadt Köthen (Anhalt)", "ST", (Liste(
        "/de/ausschreibungen.html", r"<p>\s*<strong>\s*Vergabenummer / Art und Umfang", bereich=(r"<h3>\s*Vergebene Auftr", r"</main>|<footer"),
        titel=(r"Vergabenummer / Art und Umfang der Leistung",), titel_vorspann=r"\d+/\d+/\d+\s+", pflicht=r"^Beauftragte", ende=r"</p>", art=_V,
        auftraggeber=()),)),
    # Kreis Rendsburg-Eckernförde: je Auftrag der Vordruck 341 als Tabelle
    Stelle("kreis-rendsburg-eckernfoerde.de", "Kreis Rendsburg-Eckernförde", "SH", (Liste(
        "/wirtschaft-tourismus/wirtschaft/auftragsvergaben", r'<table cellspacing="0" class="Table"', titel=(r"Auftragsgegenstand",),
        pflicht=r"Beauftragtes Unternehmen", ende=r"</table>", art=_V, auftraggeber=()),)),
    # Backnang: nur die Rubrik „Vergaben aus beschränkten Ausschreibungen und freihändigen Vergaben“
    Stelle("backnang.de", "Stadt Backnang", "BW", (Liste(
        "/service/ausschreibungen-und-vergaben", r'<h2 class="toggle_title">', bereich=(r">Vergaben aus beschränkten Ausschreibungen", r"</main>|<footer"),
        pflicht=r"^beauftragtes Unternehmen", art=_V, auftraggeber=()),)),
    Stelle("bodenseekreis.de", "Bodenseekreis", "BW", (Liste(
        "/politik-verwaltung/amtliche-bekanntmachungen/ausschreibungen/vergebene-ausschreibungen/",
        r'<p>(?:(?!</p>).)*</p>\s*<figure class="table"><table class="plain-table"', titel_zusatz=r"Art und Umfang der Leistung",
        zusatz_ohne_wiederholung=True, pflicht=r"beauftragten", ende=r"</table>", art=_V, auftraggeber=()),)),
    Stelle("vgrd.de", "Verbandsgemeinde Römerberg-Dudenhofen", "RP", (Liste(
        "/rathaus/ausschreibungen-auftraege/vergebene-auftraege/", r'<li class="accordion-item"', bereich=(r'id="accordion-1"', r"</ul>|<footer"),
        titel_html=r'class="id-title">(.*?)</span>', pflicht=r"beauftragtes Unternehmen", art=_V, auftraggeber=()),)),
    # Weil am Rhein: je Auftrag eine Tabelle mit Kopfzeile; „Vertragsabschluss“ ist kein Veröffentlichungsdatum
    Stelle("weil-am-rhein.de", "Stadt Weil am Rhein", "BW", (Liste(
        "/start/rathaus/ausschreibungen/auftragsvergabe", r"ELViS-ID", tabelle=True, titel=(r"Auftragsgegenstand / Projektname",), art=_V, auftraggeber=()),)),
    Stelle("lk-row.de", "Landkreis Rotenburg (Wümme)", "NI", (Liste(
        "/verwaltung-politik/kreisverwaltung/vergabewesen/", r"<p><strong>Auftraggeber:", titel=(r"Auftragsgegenstand",),
        titel_zusatz=r"Ort der Ausführung", zusatz_ohne_wiederholung=True, pflicht=r"^Beauftragtes Unternehmen", ende=r"<hr", art=_V, auftraggeber=()),)),
    Stelle("moers.de", "Stadt Moers", "NW", (Liste(
        "/rathaus-politik/aktuelles/oeffentliche-ausschreibungen/informationen-ueber-auftraege-im-wege",
        r"<table><tbody><tr><th>(?:<strong>)?\s*Verfahrensart", titel_html=r"Art und Umfang der Leistung:.*?</th>\s*<td[^>]*>(.*?)</td>",
        titel_zusatz=r"Ort der Ausführung", zusatz_ohne_wiederholung=True, pflicht=r"beauftragten", ende=r"</table>", art=_V, auftraggeber=()),)),
    # Alfter: ein Absatz je Auftrag („Oedekoven: Auftrag für … am 18.06.2026 vergeben an Fa. …“); das Datum ist das der Vergabe
    Stelle("alfter.de", "Gemeinde Alfter", "NW", (Liste(
        "/schnellzugriff/ausschreibungen", r"<p><strong>[^<]{2,40}</strong>:?\s*(?:&nbsp;)?\s*Auftrag", bereich=(r'id="tab-content-209"', r"</main>|<footer"),
        titel_nachspann=r"\s+(?:nach|mit|im Wege)\s+(?:\w+\s+){0,3}(?:Ausschreibung|Direktauftrag|Vergabe|Verhandlungsvergabe)\b.*$",
        pflicht=r"vergeben an", ende=r"</p>", art=_V, auftraggeber=()),)),
    Stelle("ahlen.de", "Stadt Ahlen", "NW", (Liste(
        "/rathaus-und-politik/veroeffentlichungen/ausschreibungen", r'<h2 class="accordion-header"', bereich=(r"Vergebene Aufträge", r"</main>|<footer"),
        pflicht=r"^Auftragnehmer", art=_V, auftraggeber=()),)),
    # Konstanz, VOB-Tabelle ohne Kopfzeile; die VOL-Tabelle (2 Zeilen) hat eine Spalte weniger und fehlt
    Stelle("konstanz.de", "Stadt Konstanz", "BW", (Liste(
        "/service/ausschreibungen/vob+und+uvgo", r"", tabelle=True, bereich=(r">Veröffentlichung vergebener VOB-Auftr", r"vergebener VOL-Auftr|</main>|<footer"),
        spalten=("Vergabeart", "Vergabestelle", "Maßnahme", "Leistung", "Auftragnehmer", "Tag"), titel=(r"Maßnahme",), titel_zusatz=r"Leistung", art=_V,
        auftraggeber=()),)),
    # Rheinfelden (Baden): Tabelle der Auftragsvergaben, auch aus öffentlichen Ausschreibungen und aus dem Vorjahr
    Stelle("rheinfelden.de", "Stadt Rheinfelden (Baden)", "BW", (Liste(
        "/Aktuelles-Notfall/Ausschreibungen/Auftragsvergaben", r"Auftragnehmer", tabelle=True, titel=(r"Auftragsgegenstand",),
        titel_nachspann=r",?\s*(?:in\s+)?79618 Rheinfelden.*$", art=_V, auftraggeber=()),)),
    Stelle("stralsund.de", "Hansestadt Stralsund", "MV", (Liste(
        "/buerger/rathaus/ausschreibungen/vergaben/", r'<div class="acc_headline">', bereich=(r"<body", r"<footer"), pflicht=r"beauftragten Unternehmens",
        ende=r"</section>", art=_V, auftraggeber=()),)),
    # --- Welle 42 (01.12.2026) ---
    # Landkreis Wesermarsch „Ex-Post Transparenz“: je Auftrag ein Kasten ab „Vergabeart“
    Stelle("wesermarsch.de", "Landkreis Wesermarsch", "NI", (Liste(
        "/aktuelles/ausschreibungen-und-vergaben/", r"(?:<p>)?(?:<strong>)?\s*Vergabeart", bereich=(r'id="ausschreibungen"', r"</main>|<footer"),
        titel=(r"Auftragsgegenstand",), titel_zusatz=r"Ort der Auftragsausführung", zusatz_ohne_wiederholung=True, pflicht=r"Auftragnehmers",
        ende=r"Veröffentlichungen im Rahmen|Ex Post Veröffentlichungen", art=_V, auftraggeber=()),), www=False),
    # Landkreis Traunstein, Tiefbau: Akkordeon mit laufenden und vergebenen Maßnahmen; nur die mit beauftragter Firma
    Stelle("traunstein.com", "Landkreis Traunstein", "BY", (Liste(
        "/aktuelles/ausschreibungen/ausschreibungen-tiefbau", r'<div class="accordion">', bereich=(r"<main\b", r"</main>|<footer"),
        titel_html=r'class="accordion__header__title">(.*?)</span>', pflicht=r"an\s+(?:die\s+)?(?:Firma|Fa\.)", ende=r"</section>", art=_V, auftraggeber=()),)),
    # --- Welle 44 (01.12.2026): Restposten der Städte und Kreise ---
    # St. Ingbert: nummerierte Liste (Auftraggeber, Unternehmen, Verfahren, Gegenstand, Ende der Veröffentlichung)
    Stelle("st-ingbert.de", "Mittelstadt St. Ingbert", "SL", (Liste(
        "/info-service/aktuelles/vergabestelle/", r"<p>(?:<[a-z]+[^>]*>)*Vergabe(?:</[a-z]+>)*</p>\s*<ol", bereich=(r"Vergabebekanntmachung nach", r"</main>|<footer"),
        titel_html=r"(?:<li[^>]*>.*?</li>\s*){3}<li[^>]*>(.*?)</li>", pflicht=r"^Veröffentlichung bis", ende=r"</ol>", art=_V, auftraggeber=()),)),
    Stelle("ludwigsfelde.de", "Stadt Ludwigsfelde", "BB", (Liste(
        "/rathaus-und-buergerservice/rathaus/ausschreibungen/", r"<p><strong>Bauvorhaben", bereich=(r"Veröffentlichung vergebener Aufträge", r"</main>|<footer"),
        titel_vorspann=r"Bauvorhaben\s+", pflicht=r"beauftragten Unternehmens", ende=r"<hr", art=_V, auftraggeber=()),)),
    # Görlitz: laufende und vergebene Verfahren in einem Text; „(Bekanntmachung vom 27.10.2026 bis 27.04.2027)“
    Stelle("goerlitz.de", "Stadt Görlitz", "SN", (Liste(
        "/Ausschreibungen-1.html", r"<p><strong>Information (?:ü|&uuml;)ber einen vergebenen Auftrag", titel=(r"Leistung",), titel_zusatz=r"Maßnahme/ Ort der Ausführung",
        zusatz_ohne_wiederholung=True, datum_muster=r"\(Bekanntmachung vom\s*\d{1,2}\.\d{1,2}\.\d{4}", pflicht=r"^Beauftragtes Unternehmen", ende=r"<p><strong>Vergabenummer|</main>|<footer",
        art=_V, auftraggeber=(r"Auftraggeber",)),)),
    Stelle("celle.de", "Stadt Celle", "NI", (Liste(
        "/Stadt/Stadtverwaltung/Auftragsvergaben-Ex-Post-Transparenz-/", r"<h[23][^>]*>", bereich=(r"<h2[^>]*>\s*Liste der vergebenen", r"</main>|<footer"),
        pflicht=r"^Auftragnehmer", ende=r"</table>", art=_V, auftraggeber=()),)),
    Stelle("lk-vr.de", "Landkreis Vorpommern-Rügen", "MV", (Liste(
        "/Willkommen/Ausschreibungen/", r'<h2 class="toggler-title">', bereich=(r"IV\. Erteilte", r"</main>|<footer"), titel_vorspann=r"(?:VOB|UVgO|VgV|VOL|SL)\s+[\w./-]+\s+(?:-\s+)?(?:Ausschreibung\s+)?",
        pflicht=r"beauftragtes Unternehmen", art=_V, auftraggeber=()),)),
    Stelle("vogtlandkreis.de", "Vogtlandkreis", "SN", (Liste(
        "/Service-und-Verwaltung/Landratsamt/Ausschreibungen-Bau-Liefer-und-Dienstleistungen/", r'<h2 class="accordion-title"',
        bereich=(r"<h2[^>]*>\s*Ver(?:ö|&ouml;)ffentlichung vergebener", r"Ver(?:ö|&ouml;)ffentlichung beabsichtigter|</main>|<footer"), pflicht=r"^Beauftragtes Unternehmen", art=_V, auftraggeber=()),)),
    Stelle("sonneberg.de", "Stadt Sonneberg", "TH", (Liste(
        "/rathaus/ausschreibungen-und-vergabe/vergebene-auftraege.html", r'<section class="ce_accordionSingle', datum_muster=r"^Veröffentlichung ab:?\s*\d{1,2}\.\d{1,2}\.\d{4}",
        pflicht=r"beauftragten Unternehmens", ende=r"</section>", art=_V, auftraggeber=()),), www=False),
    Stelle("barsinghausen.de", "Stadt Barsinghausen", "NI", (Liste(
        "/rathaus/buergerservice/veroeffentlichungen/vergaben-erteilte-auftraege/", r"<table[^>]*>\s*<tbody>\s*<tr>\s*<td[^>]*>\s*<p>Auftraggeber",
        titel=(r"Auftragsgegenstand",), titel_zusatz=r"Art und Umfang der Leistung", zusatz_ohne_wiederholung=True, pflicht=r"beauftragten", ende=r"</table>", art=_V, auftraggeber=()),)),
    Stelle("landkreis-stade.de", "Landkreis Stade", "NI", (Liste(
        "/portal/seiten/vergaben-901000240-20350.html?rubrik=901000001", r"Auftragnehmer", tabelle=True, bereich=(r"Ex-Post-Transparenz", r"</main>|<footer"),
        titel=(r"Ausschreibung",), titel_nachspann=r"\s+-\s+(?:Freihändige Vergabe|Beschränkte Ausschreibung|Verhandlungsvergabe).*$", art=_V, auftraggeber=()),)),
    Stelle("bergkamen.de", "Stadt Bergkamen", "NW", (Liste(
        "/rat-verwaltung-finanzen-stadtinfos/anliegen-von-a-z/anliegen-lebenslagen-a-b/beschaffung-ausschreibungen-vergabe/ausschreibungen-vergabe/", r'<table id="table_\d+"',
        bereich=(r"Veröffentlichung durchgeführter Vergaben", r"</main>|<footer"), titel=(r"Art und Umfang der Leistung",), datum_muster=r"^Veröffentlicht:?\s*\d{1,2}\.\d{1,2}\.\d{4}",
        pflicht=r"Beauftragtes Unternehmen", ende=r"</table>", art=_V, auftraggeber=()),)),
    Stelle("hansestadt-uelzen.de", "Hansestadt Uelzen", "NI", (Liste(
        "/aktuell/ausschreibungen/auftragsvergaben", r'<div class="Accordion-item ', titel_vorspann=r"Auftragsvergabe\s+(?:für|eines|einer|der|von)\s+",
        pflicht=r"Auftragnehmers", ende=r"Begründung für die", art=_V, auftraggeber=()),)),
    Stelle("vg-westerburg.de", "Verbandsgemeinde Westerburg", "RP", (Liste(
        "/unsere-verbandsgemeinde/allgemeine-informationen/vergabeverfahren-bieterdatenbank/", r"Name des beauftragten", tabelle=True,
        titel=(r"Art und Umfang der Leistung", r"Auftrags-?\s*gegenstand"), art=_V, auftraggeber=()),)),
    Stelle("lehrte.de", "Stadt Lehrte", "NI", (Liste(
        "/stadt-und-verwaltung/verwaltung/vergabeverfahren/", r"Auftragnehmer", tabelle=True, titel=(r"Art und Umfang der Leistung",), art=_V, auftraggeber=()),)),
    Stelle("vg-nieder-olm.de", "Verbandsgemeinde Nieder-Olm", "RP", (Liste(
        "/politik-verwaltung/zentrale-vergabestelle/beschraenkte-ausschreibungen/", r"Auftragnehmer", tabelle=True, titel=(r"Maßnahme",), art=_V, auftraggeber=(r"Auftraggeber",)),)),
    Stelle("vg-l.de", "Verbandsgemeinde Leiningerland", "RP", (Liste(
        "/rathaus/vergabe/bekanntmachung-vergebener-auftraege/", r"Auftragnehmer", tabelle=True, titel=(r"Auftragsgegenstand",), titel_nachspann=r"\s*>\s*Information über.*$", art=_V,
        auftraggeber=()),)),
    # --- Welle 46 (02.12.2026): kleine Kommunen mit vergebenen Aufträgen als Text oder Tabelle (Lesung der Recherche 01.12., an den Seiten geprüft) ---
    # Werlte: je Auftrag ein Block „Information nach § 20 Abs. 2 VOB/A über einen vergebenen Auftrag (ex post)“, nummerierte Angaben
    Stelle("sgwerlte.de", "Samtgemeinde Werlte", "NI", (Liste(
        "/unsere-samtgemeinde/aktuelles/ausschreibungen/ex-post-transparenz/", r"<p><strong>Information nach § 20 Abs\. 2 VOB/A über einen vergebenen Auftrag",
        titel=(r"(?:\d\s*)?Maßnahme",), titel_zusatz=r"(?:\d\s*)?Auftragsgegenstand", zusatz_ohne_wiederholung=True, pflicht=r"Beauftragtes Unternehmen",
        ende=r"<hr", art=_V, auftraggeber=(r"(?:\d\s*)?Auftraggeber",)),)),
    # Beverungen „Auftragsvergabe – aktuelles Jahr“: Weblication-Aufklappblöcke, Überschrift = Objekt und Gewerk
    Stelle("beverungen.de", "Stadt Beverungen", "NW", (Liste(
        "/de/stadt/bauen-wohnen/auftragsvergabe.php", r'<h3 class="accordionHeader ', titel_html=r'class="accordionHeaderCaption"[^>]*>(.*?)</span>',
        pflicht=r"beauftragtes Unternehmen", art=_V, auftraggeber=(r"Auftraggeber",)),)),
    # Amt Brüssow „abgeschlossene Vergabeverfahren“ (letzte 6 Monate): eine Tabelle, Jahreszeilen als Gruppen
    Stelle("amt-bruessow.de", "Amt Brüssow (Uckermark)", "BB", (Liste(
        "/seite/742561/abgeschlossene-vergabeverfahren.html", r"beauftragten", tabelle=True, titel=(r"Auftrag",), art=_V, auftraggeber=()),)),
    # Molbergen: drei Tabellen (ex ante, ex post VOB, UVgO); nur die mit „Beauftragte Firma“
    Stelle("molbergen.de", "Gemeinde Molbergen", "NI", (Liste(
        "/buergerservice/infopoint/auftragsvergaben/", r"Beauftragte Firma", tabelle=True, titel=(r"Auftragsgegenstand",),
        titel_zusatz=r"Art und voraus\S*\s*sichtlicher Umfang\s*der Leistungen", art=_V, auftraggeber=()),)),
    Stelle("bad-gandersheim.de", "Stadt Bad Gandersheim", "NI", (Liste(
        "/buergerservice-rat/virtuelles-rathaus/ausschreibungen/", r"Ausführende Firma", tabelle=True, titel=(r"Auftragsgegenstand",), art=_V, auftraggeber=()),)),
    Stelle("gleichen.de", "Gemeinde Gleichen", "NI", (Liste(
        "/politik-verwaltung/ausschreibungen/beschraenkte-ausschreibungen-und-vergebene-auftraege/", r"Ausführende Firma", tabelle=True, titel=(r"Auftragsgegenstand",),
        art=_V, auftraggeber=()),)),
    # Visselhövede: Blöcke „Auftraggeber: … Veröffentlicht: <Datum>“ (das Datum steht in der Zeile darunter und bleibt deshalb leer)
    Stelle("visselhoevede.de", "Stadt Visselhövede", "NI", (Liste(
        "/rathaus-verwaltung/verwaltung/vergaben-und-ausschreibungen/", r"<div><strong>Auftraggeber:", titel=(r"Auftragsgegenstand",),
        pflicht=r"beauftragten Unternehmens", ende=r"<hr", art=_V, auftraggeber=(r"Auftraggeber",)),)),
    # VG Aar-Einrich: Monatsüberschriften „Submissionstermine <Monat> <Jahr>“, je Auftrag Absätze bis zur Unterstrich-Linie
    Stelle("vg-aar-einrich.de", "Verbandsgemeinde Aar-Einrich", "RP", (Liste(
        "/aktuelles/ausschreibungen/vergebene-auftraege/", r'<p class="paragraph">(?:<[a-z]+>)*\s*(?:Bauvorhaben|Leistung):', titel=(r"Bauvorhaben", r"Leistung"),
        pflicht=r"^Auftragnehmer", ende=r'<p class="paragraph">_{10}|<hr', art=_V, auftraggeber=(r"Auftraggeber",)),)),
    # Nachrodt-Wiblingwerde: je Monat eine Tabelle
    Stelle("nachrodt-wiblingwerde.de", "Gemeinde Nachrodt-Wiblingwerde", "NW", (Liste(
        "/Vergaben-und-Auftraege.htm", r"Name des beauftragten", tabelle=True, titel=(r"Auftragsgegenstand",), art=_V, auftraggeber=()),)),
    Stelle("eschershausen-stadtoldendorf.de", "Samtgemeinde Eschershausen-Stadtoldendorf", "NI", (Liste(
        "/auftragserteilung-vob/", r"Name des beauftragten", tabelle=True, titel=(r"Auftragsgegenstand",), art=_V, auftraggeber=()),), www=False),
    # Amt Burg (Spreewald) „Vergebene Aufträge“: je Auftrag ein Artikel „01/BV/1-2026: …“ mit Verweis auf den Vergabemarktplatz Brandenburg,
    # dort steht davon nur ein Los
    Stelle("amt-burg-spreewald.de", "Amt Burg (Spreewald)", "BB", (Liste(
        "/de/aktuelles/ausschreibungen/vergebene-auftraege.html", r'<article id="article_', titel_vorspann=r"\d+/BV/[\d-]+:\s*",
        ausschluss=r"^Vergebene Aufträge(?: Vergebene Aufträge)?$", art=_V, auftraggeber=()),), www=False),
    # Ladenburg „Vergaben“: Projekt und Gewerk als Überschriften, „Veröffentlichungszeitraum: <von> – <bis>“
    Stelle("ladenburg.de", "Stadt Ladenburg", "BW", (Liste(
        "/de/Aktuelles/Ausschreibungen-Vergaben/Vergaben", r"<h2\b", titel=(r"Projekt",), titel_zusatz=r"Gewerk",
        datum_muster=r"^Veröffentlichungszeitraum:?\s*\d{1,2}\.\d{1,2}\.\d{4}", pflicht=r"^Beauftragte Firma", art=_V, auftraggeber=(r"Auftraggeber",)),)),
    Stelle("ilmtal-weinstrasse.de", "Gemeinde Ilmtal-Weinstraße", "TH", (Liste(
        "/seite/172494/informationspflichten-zu-vergaben-nach-vob-uvgo.html", r"Eingestellt am", tabelle=True, titel=(r"Auftragsgegenstand",),
        datum_muster=r"^Eingestellt am:?\s*\d{1,2}\.\d{1,2}\.\d{4}", art=_V, auftraggeber=()),)),
    Stelle("prenzlau.eu", "Stadt Prenzlau", "BB", (Liste(
        "/cms/detail.php/land_bb_boa_01.c.411214.de", r"Name des beauftragten", tabelle=True, titel=(r"Maßnahmen in Prenzlau",), art=_V, auftraggeber=()),)),
    # --- Welle 48 (02.12.2026): weitere kleine Kommunen mit vergebenen Aufträgen als Text oder Tabelle ---
    # Kamenz: je Auftrag ein Kasten aus „- …“-Zeilen (Auftraggeber, Unternehmen, Verfahren, Gegenstand, Ausführung), „Veröffentlichungszeitraum bis …“
    Stelle("kamenz.de", "Stadt Kamenz", "SN", (Liste(
        "/ausschreibungen.html", r"<div>-\s*&nbsp;Stadtverwaltung Kamenz", bereich=(r"<h2>Vergebene Aufträge", r"</main>|<footer"),
        titel_html=r"(?:<div>-\s*&nbsp;(?:(?!</div>).)*</div>\s*){3}<div>-\s*&nbsp;(.*?)</div>", ende=r"Veröffentlichungszeitraum", art=_V, auftraggeber=()),)),
    # Herbrechtingen „Vergebene Aufträge“: Gegenstand fett, darunter „Name des Beauftragten: …“
    Stelle("herbrechtingen.de", "Stadt Herbrechtingen", "BW", (Liste(
        "/21480707.html", r'<p class="basecontent-line-break-text[^"]*" id="anker\d+"><strong>(?!Gemäß)', pflicht=r"Name des Beauftragten", ende=r"</p>",
        art=_V, auftraggeber=()),)),
    # VG Mansfelder Grund-Helbra „Informationspflicht nach UVgO“: Kasten mit Verfahren und Gegenstand, darunter eine Tabelle (Auftraggeber … Unternehmen)
    Stelle("verwaltungsamt-helbra.de", "Verbandsgemeinde Mansfelder Grund-Helbra", "ST", (Liste(
        "/informationspflicht-nach-uvgo/", r'<article class="iconbox', titel_html=r"<p><strong>(.*?)</strong></p>", pflicht=r"^Unternehmen", ende=r"</table>",
        art=_V, auftraggeber=(r"Auftraggeber",)),), www=False),
    # Scheeßel: Tabelle der Auftragsvergaben mit Beschlussdatum (kein Datum der Veröffentlichung), 2024–2026
    Stelle("scheessel.de", "Gemeinde Scheeßel", "NI", (Liste(
        "/rathaus-service/gemeindeverwaltung/auftragsvergaben", r"Auftragnehmer", tabelle=True, titel=(r"Baumaßnahme/\s*Auftragsgegenstand",), art=_V, auftraggeber=()),)),
    # Bietigheim: Meldung je Maßnahme mit einer Tabelle (Verfahren, Gegenstand, Unternehmen); die Maßnahme steht vor dem Gewerk
    Stelle("bietigheim.de", "Gemeinde Bietigheim", "BW", (Liste(
        "/web/wirtschaft_ausschreibungen_vergeben.html", r"Name des beauftragten Unternehmens", tabelle=True, titel=(r"Auftragsgegenstand",),
        rubrik=r'<div class="listrow-headline">.*?</div>', titel_rubrik=True, rubrik_vorspann=r"Vergaben für die\s+", art=_V, auftraggeber=()),)),
    # --- Welle 49 (02.12.2026): restliche kleine Kommunen mit vergebenen Aufträgen als Text oder Tabelle ---
    # Buchen „Vergebene Aufträge“: Tabelle (Verfahren, Gegenstand, Ort, Unternehmen, Zeitraum)
    Stelle("buchen.de", "Stadt Buchen (Odenwald)", "BW", (Liste(
        "/buergerservice/ausschreibungen-und-vergaben/vergebene-auftraege.html", r"Beauftragtes Unternehmen", tabelle=True, titel=(r"Auftragsgegenstand",),
        art=_V, auftraggeber=()),)),
    # Neukieritzsch „Vergabeinformation gemäß § 20 VOB/A“: je Maßnahme eine Überschrift und eine Tabelle der Lose
    Stelle("neukieritzsch.de", "Gemeinde Neukieritzsch", "SN", (Liste(
        "/vergabeinformation-gemaess-%C2%A7-20-vob/a", r"beauftragten", tabelle=True, titel=(r"Auftrags-?\s*gegenstand",), rubrik=r"<h5\b.*?</h5>",
        titel_rubrik=True, art=_V, auftraggeber=()),)),
    # Samtgemeinde Spelle: je Mitgliedsgemeinde eine Tabelle (Ort, Gegenstand, Unternehmen, Verfahren)
    Stelle("spelle.de", "Samtgemeinde Spelle", "NI", (Liste(
        "/rathaus-politik/aktuelles/ausschreibungen/", r"Name des beauftragten Unternehmens", tabelle=True, titel=(r"Auftragsgegenstand",),
        titel_zusatz=r"Ort der Ausführung", art=_V, auftraggeber=()),)),
    # Bissendorf „ex-post-Transparenz“: Vergabeübersicht als Tabelle
    Stelle("bissendorf.de", "Gemeinde Bissendorf", "NI", (Liste(
        "/Wirtschaft/Vergabeportal/ex-post-Transparenz.htm", r"Name des beauftragten Unternehmens", tabelle=True,
        titel=(r"Auftragsgegenstand \(VOB\) bzw\. Art und Umfang der Leistung \(VOL\)",), pflicht=r"^Name des beauftragten Unternehmens:\s*\S", art=_V,
        auftraggeber=()),)),
    # Markt Reisbach „VOB – Vergebene Aufträge“: Tabelle (Gegenstand, Ort, Leistung, Fachfirma)
    Stelle("reisbach.de", "Markt Reisbach", "BY", (Liste(
        "/vob-vergebene-auftraege", r"beauftragte Fachfirma", tabelle=True, titel=(r"Auftragsgegenstand",), titel_zusatz=r"Art und Umfang der Leistung",
        art=_V, auftraggeber=()),)),
    # Ribnitz-Damgarten „Vergaben“: je Auftrag eine kleine Tabelle mit „Datum der Veröffentlichung“ und der Bekanntmachung als Datei
    Stelle("ribnitz-damgarten.de", "Stadt Ribnitz-Damgarten", "MV", (Liste(
        "/politik-verwaltung/stadtverwaltung/ausschreibungen-vergaben/vergaben", r'<div class="table-wrapper">',
        titel_html=r"<tbody>\s*<tr>\s*<td>\s*<strong>(.*?)</strong>", datum_muster=r"Datum der Veröffentlichung\s*\d\d\.\d\d\.\d{4}", ende=r"</table>",
        art=_V, auftraggeber=()),)),
    # Heiligenhafen „Erteilte Aufträge“ (Reiter): Tabelle mit Vergabenummer, Gegenstand (Spalte „Vergabeverfahren“), Verfahren und Formblatt
    Stelle("heiligenhafen.de", "Stadt Heiligenhafen", "SH", (Liste(
        "/stadtverwaltung-politik/auftragsvergaben/", r"Vergabenummer", tabelle=True, bereich=(r"Erteilte Aufträge", r"</main>|<footer"),
        titel=(r"Vergabeverfahren",), art=_V, auftraggeber=()),)),
    # Bad Lauchstädt „Übersicht über vergebene Aufträge“: Tabelle mit „Erschienen am“
    Stelle("goethestadt-bad-lauchstaedt.de", "Stadt Bad Lauchstädt", "ST", (Liste(
        "/seite/690419/vergabeinformationen.html", r"Erschienen am", tabelle=True, titel=(r"Ausschreibung",),
        datum_muster=r"^Erschienen am:\s*\d\d\.\d\d\.\d{4}", art=_V, auftraggeber=()),)),
    # Amt Schrevenborn „Vergebene Aufträge“: Aufklappliste je Auftrag der amtsangehörigen Gemeinden; einmal steht „Vergabe“ als Auftraggeber
    Stelle("amt-schrevenborn.de", "Amt Schrevenborn", "SH", (Liste(
        "/Amt-Gemeinden/Amt-Schrevenborn/Ausschreibungen/Vergebene-Auftr%C3%A4ge/", r'<h2 class="accordion-title"', pflicht=r"beauftragten Unternehmens",
        art=_V, auftraggeber=(r"Auftraggeber",), auftraggeber_text=((r"^Vergabe$", "Amt Schrevenborn"),)),)),
    # Calau „Auftragsvergabe“: „Mitteilung über die Auftragsvergabe gemäß …“, darunter der Gegenstand fett, im Text „… der Auftrag erteilt“
    Stelle("calau.de", "Stadt Calau", "BB", (Liste(
        "/seite/372457/auftragsvergabe.html", r'<p class="tiny_p" style="text-align:center;">(?:<span[^>]*>)+<strong>Mitteilung über die Auftragsvergabe',
        titel_html=r"Mitteilung über die Auftragsvergabe.*?</p>.*?<strong>(.*?)</strong>", pflicht=r"(?:Zuschlag|Auftrag) erteilt", art=_V, auftraggeber=()),)),
    # Brakel „Auftragsbekanntmachungen“: je Maßnahme eine Aufklappliste, je Gewerk eine Überschrift mit den Angaben darunter
    Stelle("brakel.de", "Stadt Brakel", "NW", (Liste(
        "/Bauen-Wohnen/Bauen/%C3%96ffentliche-Ausschreibungen/", r"<h3>", bereich=(r"<h3>Auftragsbekanntmachungen</h3>", r"</main>|<footer"),
        titel_zusatz=r"Ort der Ausführung", zusatz_ohne_wiederholung=True, pflicht=r"^Name des beauftragten Unternehmens:[ \t\xa0]*\S", ende=r"</p>",
        art=_V, auftraggeber=(r"Auftraggeber",)),)),
    # Lügde „Ausschreibungen“: Aufklappliste je vergebenem Auftrag mit Angaben als Aufzählung
    Stelle("luegde.de", "Stadt Lügde", "NW", (Liste(
        "/Service-Verwaltung/Ausschreibungen/", r'<h2 class="accordion-title"', titel=(r"Auftragsgegenstand",), pflicht=r"[Bb]eauftragte", art=_V,
        auftraggeber=()),), www=False),
    # Bendorf „Vergebene Aufträge (Subreport)“: Listenpunkte „Verfahren, Gegenstand, beauftragtes Unternehmen: …“
    Stelle("bendorf.de", "Stadt Bendorf", "RP", (Liste(
        "/verwaltung-rat/ausschreibungen/", r'<li class="list-item unordered-list-item">', bereich=(r"Vergebene Aufträge \(Subreport\)", r"</ul>"),
        titel_html=r"<li[^>]*>[^,<]*,\s*([^<]*?),\s*beauftragtes Unternehmen", pflicht=r"beauftragtes Unternehmen", ende=r"</li>", art=_V, auftraggeber=()),)),
    # Heusweiler „Vergabebekanntmachung nach § 20 Abs. 3 VOB/A“: Aufklappliste mit Baumaßnahme, Leistung und Auftragnehmer
    Stelle("heusweiler.de", "Gemeinde Heusweiler", "SL", (Liste(
        "/bauen-umwelt/ausschreibungen/", r'<div class="panel-heading" role="tab"', bereich=(r"Vergabebekanntmachung nach &sect; 20 Abs\. 3 VOB/A<br>", r"</main>|<footer"),
        titel=(r"Leistung",), titel_zusatz=r"Baumaßnahme", pflicht=r"Auftragnehmer", art=_V, auftraggeber=()),)),
    # Zeuthen „„ex-Post“ Bekanntmachungen“: Artikel mit unterstrichenen Beschriftungen
    Stelle("zeuthen.de", "Gemeinde Zeuthen", "BB", (Liste(
        "/Ausschreibungen-617888.html", r'<div id="article_\d+" class="article', bereich=(r"„ex-Post“ Bekanntmachungen", r"</main>|<footer"),
        titel=(r"Auftragsgegenstand",), pflicht=r"Beauftragten Unternehmens", art=_V, auftraggeber=()),)),
    # Markdorf „Veröffentlichung vergebener Aufträge“: eine Vergabe mit fett beschrifteten Absätzen
    Stelle("markdorf.de", "Stadt Markdorf", "BW", (Liste(
        "/stadt-buerger/service-information/ausschreibungen/veroeffentlichung-vergebener-auftraege",
        r'<h2 class="element-header text-left"><span>Veröffentlichung vergebener', titel=(r"Auftragsgegenstand",), pflicht=r"beauftragten Unternehmens",
        art=_V, auftraggeber=()),)),
    # Bexbach „Bekanntmachung erfolgter Vergaben oberhalb von 25.000 €“: „Bekanntmachung über die erfolgte Vergabe (Ex-post-Transparenz)“
    Stelle("bexbach.de", "Stadt Bexbach", "SL", (Liste(
        "/aktuelles/service-info/bekanntmachung-erfolgter-vergaben-oberhalb-von-25000-eur", r"<h2>\s*Bekanntmachung über die erfolgte Vergabe",
        titel=(r"Auftragsgegenstand",), pflicht=r"beauftragten Unternehmens", art=_V, auftraggeber=()),)),
    # Samtgemeinde Sickte „Ex-post-Transparenz“: je Auftrag ein Absatz (Auftraggeber, Ort, Gegenstand, Auftragnehmer, Volumen)
    Stelle("sickte.de", "Samtgemeinde Sickte", "NI", (Liste(
        "/Bauen-und-Umwelt/Bauen/Ver%C3%B6ffentlichung-von-Auftragsvergaben-Ex-post-Transparenz-/", r"<p>Auftraggeber:",
        bereich=(r"<h6>[^<]*gibt folgende Auftragsverfahren bekannt", r'<div class="randspalte|</main>|<footer'), titel=(r"Auftragsgegenstand",),
        pflicht=r"^Auftragnehmer", ende=r"</p>", art=_V, auftraggeber=(r"Auftraggeber",)),)),
    # Hessisch Oldendorf „Info Vergabe“: Absätze je Auftrag, durch Linien getrennt, Gegenstand fett (2020–2026)
    Stelle("hessisch-oldendorf.de", "Stadt Hessisch Oldendorf", "NI", (Liste(
        "/rathaus-politik/aktuelles/info-vergabe/", r"<hr\s*/?>\s*<p><strong>", bereich=(r'id="nolis_content_site"', r"</main>|<footer"),
        pflicht=r"Beauftragtes Unternehmen", art=_V, auftraggeber=()),)),
    # Bad Belzig „Vergabe“: Zuschlagserteilungen je Halbjahr, je Auftrag „Auftragsgegenstand: …“ fett mit Aufzählung darunter
    Stelle("bad-belzig.de", "Stadt Bad Belzig", "BB", (Liste(
        "/seite/622992/vergabe.html", r"<strong>Auftragsgegenstand:", titel=(r"Auftragsgegenstand",), pflicht=r"beauftragten Unternehmens", ende=r"</p>",
        art=_V, auftraggeber=()),)),
    # Harztor „Bekanntmachungen zu Vergaben“: Kacheln „Information gemäß § 20 (3) VOB/A über die Zuschlagserteilung“ mit dem Gegenstand
    # (die Beiträge verlinken nur per Skript)
    Stelle("harztor.de", "Gemeinde Harztor", "TH", (Liste(
        "/bauamt/vergaben/", r'<div data-elementor-type="loop-item"',
        titel_html=r'Zuschlagserteilung</h2>.*?<h2 class="elementor-heading-title[^"]*">(.*?)</h2>', pflicht=r"Zuschlagserteilung", art=_V,
        auftraggeber=()),)),
    # Samtgemeinde Eilsen „Bekanntmachungen“: Reiter je Gemeinde, „Bekanntmachung Vergabe …“ mit nummerierten Angaben
    Stelle("samtgemeinde-eilsen.de", "Samtgemeinde Eilsen", "NI", (Liste(
        "/content/aktuelles/bekanntmachungen/", r"<h2>Bekanntmachung Vergabe\b", titel_html=r"<h2>Bekanntmachung Vergabe\s*(.*?)</h2>",
        pflicht=r"beauftragten Unternehmens", ende=r'<div class="clearfix">', art=_V, auftraggeber=()),)),
    # Dettingen unter Teck „Informationen über beschränkte Ausschreibungen nach Zuschlagserteilung gemäß § 20 Abs. 3 VOB/A“
    Stelle("dettingen-teck.de", "Gemeinde Dettingen unter Teck", "BW", (Liste(
        "/ausschreibungen.html", r"<h2[^>]*>\s*Informationen über beschränkte Ausschreibungen nach Zuschlagserteilung", titel=(r"Maßnahme",),
        titel_zusatz=r"Leistung", pflicht=r"Beauftragter Unternehmer", ende=r"</main>|<footer|<ul\b", art=_V, auftraggeber=()),)),
    # Ottenbach „Vergebene Aufträge“: „Bekanntgabe der Vergabeentscheidungen“ je Inhaltselement, Gegenstand als Überschrift
    Stelle("ottenbach.de", "Gemeinde Ottenbach", "BW", (Liste(
        "/rathaus-gemeinderat/ausschreibungen/vergebene-auftraege", r'<div id="c\d+" class="contentelement"><h3',
        bereich=(r"TYPO3SEARCH_begin", r"TYPO3SEARCH_end"), pflicht=r"Beauftragte Firma", art=_V, auftraggeber=()),)),
    # --- Welle 50 (02.12.2026): öffentliche Einrichtungen (Hochschulen, Forschungsinstitute) mit eigener Liste vergebener Aufträge ---
    # DZNE „Vergebene Aufträge“ (§ 30 UVgO): Tabelle mit Datum, Unternehmen, Vergabeart, Leistung und Zeitraum
    Stelle("dzne.de", "Deutsches Zentrum für Neurodegenerative Erkrankungen e. V. (DZNE)", "NW", (Liste(
        "/ueber-uns/ausschreibungen-veroeffentlichungen/vergebene-auftraege/", r"Name des Unternehmens", tabelle=True,
        titel=(r"Art und Umfang der Leistung",), art=_V, auftraggeber=()),)),
    # Universität Bonn „Veröffentlichung von bereits durchgeführten Vergaben“ (§ 30 UVgO, § 20 VOB/A): Absätze „Am <Datum>“ mit Angaben
    Stelle("uni-bonn.de", "Rheinische Friedrich-Wilhelms-Universität Bonn", "NW", (Liste(
        "/de/universitaet/organisation/universitaetsverwaltung/dezernat-5-finanzen/ausschreibungen",
        r'<span style="text-decoration(?:-line)?: underline;">Am \d', bereich=(r"Folgende Aufträge wurden vergeben", r"</main>|<footer"),
        titel=(r"Auftragsgegenstand",), pflicht=r"^Auftragnehmer", art=_V, auftraggeber=()),)),
    # Hochschule Hof „Öffentliche Ausschreibungen“: Aufklappliste „MM_JJJJ Bekanntmachung über einen vergebenen Auftrag: …“
    Stelle("hof-university.de", "Hochschule für angewandte Wissenschaften Hof", "BY", (Liste(
        "/hochschule/aktuelles/oeffentliche-ausschreibungen.html", r'<div class="accordion-item">',
        titel_vorspann=r"\d\d_\d{4}\s*Bekanntmachung über einen vergebenen Auftrag:\s*", pflicht=r"beauftragten Unternehmens", art=_V,
        auftraggeber=()),)),
    # OTH Regensburg „aktuelle Vergabebekanntmachungen“: Tabelle (Unternehmen, Verfahren, Leistung, Datum der Zuschlagerteilung)
    Stelle("oth-regensburg.de", "Ostbayerische Technische Hochschule Regensburg", "BY", (Liste(
        "/die-oth/organisation/hochschulverwaltung/abteilung-finanzen/vergabeveroeffentlichungen", r"Name des beauftragten", tabelle=True,
        titel=(r"Art und Umfang der Leistung",), art=_V, auftraggeber=()),)),
    # TH Aschaffenburg „Vergaberechtliche Veröffentlichungen“ (§ 30 UVgO): Tabelle mit „Datum der Veröffentlichung“
    Stelle("th-ab.de", "Technische Hochschule Aschaffenburg", "BY", (Liste(
        "/hochschule/aktuelles/amtliche-veroeffentlichungen/vergaberechtliche-veroeffentlichtungen/", r"Auftragnehmerin", tabelle=True,
        titel=(r"Art und Umfang der Leistung",), datum_muster=r"^Datum der Veröffentlichung:\s*\d\d\.\d\d\.\d{4}", art=_V, auftraggeber=()),)),
    # Hochschule Offenburg „Ausschreibungen“ (§ 30 UVgO): je Vergabe eine eigene Tabelle ohne Spaltenköpfe, Leistung in der vierten Spalte
    Stelle("hs-offenburg.de", "Hochschule Offenburg", "BW", (Liste(
        "/hochschule/ausschreibungen", r'<table style="width: 1550px;" class="contenttable">',
        bereich=(r"nach Zuschlagserteilung über Auftragsvergaben", r"</main>|<footer"),
        titel_html=r"(?:<td\b[^>]*>(?:(?!</td>).)*</td>\s*){6}<td\b[^>]*>(.*?)</td>", ende=r"</table>", art=_V, auftraggeber=()),)),
    # Hochschule Trier (mit Umwelt-Campus Birkenfeld) „Bekanntmachung vergebener Aufträge“: Aufklappliste je Vergabenummer
    Stelle("hochschule-trier.de", "Hochschule Trier", "RP", (Liste(
        "/hochschule/aktuelles/bekanntmachung-vergebener-auftraege", r"<a class=accordion__header[^>]*>\s*20\d\d-", titel=(r"Auftragsgegenstand",),
        pflicht=r"^Auftragnehmer", art=_V),)),
    # Bayerische Akademie der Wissenschaften „Vergabebekanntmachungen“: Absätze „Vergabebekanntmachung gem. § 30 UVgO <Datum>“
    Stelle("badw.de", "Bayerische Akademie der Wissenschaften", "BY", (Liste(
        "/akademie/vergabebekanntmachungen", r"<p>Vergabebekanntmachung gem\. § 30 UVgO<br>", titel=(r"Art und Umfang der Leistungen",),
        datum_muster=r"^\d\d\.\d\d\.\d{4}$", pflicht=r"beauftragtes Unternehmen", ende=r"</div>", art=_V, auftraggeber=()),), www=False),
    # Leibniz-Institut für Plasmaforschung (INP) „Vergebene Verträge“: Absätze „Datum: …“, „Leistung: …“, „Bezuschlagtes Unternehmen“
    Stelle("inp-greifswald.de", "Leibniz-Institut für Plasmaforschung und Technologie e. V. (INP)", "MV", (Liste(
        "/aktuelles/vergabeverfahren/vergebene-vertraege", r"<hr>\s*<p>Datum:", titel=(r"Leistung",), datum_muster=r"^Datum:\s*\d\d\.\d\d\.\d{4}",
        pflicht=r"Bezuschlagtes Unternehmen", ende=r"</div>", art=_V, auftraggeber=()),)),
    # Leibniz-Institut für Atmosphärenphysik „Vergebene Aufträge“ (§ 20 VOB/A): „… hat für die Leistung „…“ am … einen Zuschlag erteilt“
    Stelle("iap-kborn.de", "Leibniz-Institut für Atmosphärenphysik e. V. an der Universität Rostock", "MV", (Liste(
        "/organisationsstruktur/verwaltung/vergabe/vergebene-auftraege", r"<p><strong>Vergabenummer:", titel_html=r"für die Leistung\s*„(.*?)“",
        pflicht=r"Bezuschlagtes Unternehmen", ende=r"</div>", art=_V, auftraggeber=()),)),
    # Leibniz-Gemeinschaft, Geschäftsstelle „Vergaben“ (§ 30 UVgO): Aufklappliste mit Auftraggeber, Vorgangsnummer und Auftragnehmer
    Stelle("leibniz-gemeinschaft.de", "Leibniz-Gemeinschaft", "BE", (Liste(
        "/ueber-uns/organisation/geschaeftsstelle/vergaben", r'<button class="js-collapse-trigger', pflicht=r"^Auftragnehmer", art=_V,
        auftraggeber=()),)),
    # Leibniz-Institut für Wissensmedien (Stiftung Medien in der Bildung) „Vergebene Aufträge“: Tabelle (dieselben Angaben darunter als Karten)
    Stelle("iwm-tuebingen.de", "Leibniz-Institut für Wissensmedien (IWM)", "BW", (Liste(
        "/de/ausschreibungen", r"Name des beauftragten Unternehmens", tabelle=True, bereich=(r">Vergebene Aufträge<", r"</main>|<footer"),
        titel=(r"Art und Umfang der Leistung",), art=_V, auftraggeber=()),), www=False),
    # DHBW Lörrach „Auftragsvergaben“ (§ 30 UVgO): Tabelle (Auftrag, Unternehmen, Verfahren, Art und Umfang, Zeitraum)
    Stelle("dhbw-loerrach.de", "Duale Hochschule Baden-Württemberg Lörrach", "BW", (Liste(
        "/dhbw-loerrach/aktuelles/auftragsvergaben", r"Name des beauftragten Unternehmens", tabelle=True, titel=(r"Auftrag",),
        titel_zusatz=r"Art und Umfang", art=_V, auftraggeber=()),), www=False),
    # --- Welle 51 (03.12.2026): Kliniken und Stadtwerke mit eigener Liste vergebener Aufträge ---
    # RoMed Kliniken (Rosenheim) „Abgeschlossene Vergabeverfahren nach § 30 Abs. 1 UVgO“: je Vergabe ein Kasten mit Überschrift,
    # Beschaffungsstelle, Auftragnehmer, Vergabeart, Leistung und Zeit (der Kasten davor ist die Rubrik ohne Auftragnehmer)
    Stelle("romed-kliniken.de", "Kliniken der Stadt und des Landkreises Rosenheim GmbH (RoMed Kliniken)", "BY", (Liste(
        "/de/romed/kontakt/einkauf/abgeschlossene-vergabeverfahren.htm", r'<div class="ceWrapper ', pflicht=r"^Auftragnehmer",
        ende=r'<div class="foldwrap">', art=_V, auftraggeber=()),)),
    # Ilm-Kreis-Kliniken Arnstadt-Ilmenau „Unsere Vergaben“: Tabelle (interne Nummer, Leistung, Unternehmen, Zeitraum, Verfahrensart)
    Stelle("ilm-kreis-kliniken.de", "Ilm-Kreis-Kliniken Arnstadt-Ilmenau gGmbH", "TH", (Liste(
        "/unsere-kliniken/organisation/vergaben/", r"Beauftragtes Unternehmen", tabelle=True,
        titel=(r"Art und Umfang der Leistung",), art=_V, auftraggeber=()),)),
    # Stadtwerke Heidelberg „Erteilte Aufträge“ (§ 20 Abs. 3 VOB/A): eine Tabelle je Vergabe mit Veröffentlichungszeitraum
    Stelle("swhd.de", "Stadtwerke Heidelberg GmbH", "BW", (Liste(
        "/de/Einkauf/Erteilte-Auftraege/", r"<h1>Information &uuml;ber vergebene Auftr&auml;ge</h1>", titel=(r"Auftragsgegenstand",),
        datum_muster=r"^Veröffentlichungszeitraum:?\s*\d{1,2}\.\d{1,2}\.\d{4}", pflicht=r"beauftragten Unternehmens", ende=r"</table>",
        art=_V, auftraggeber=()),)),
    # --- Welle 52 (03.12.2026): Unternehmen und Einrichtungen mit eigener Liste ---
    # Stadtwerke Schwerin, Sammelseiten „Vergebene Ausschreibungen“ (die letzten 100) und „Aktuelle Ausschreibungen“ für SWS, WGS, WAG,
    # NGS, Nahverkehr, SAE, SDS, KSM u. a.: Tabelle Veröffentlicht, Frist, Bezeichnung (Verweis auf DTVP), Typ, Veröffentlicher; jede
    # Zelle trägt zusätzlich die Spaltenbeschriftung für Handys (``zelle_ohne``). Der Veröffentlicher ist der Auftraggeber
    Stelle("stadtwerke-schwerin.de", "Stadtwerke Schwerin GmbH", "MV", tuple(Liste(
        f"/das-unternehmen/zentraler-einkauf/{teil}", r"Bezeichnung", tabelle=True, titel=(r"Bezeichnung",), datum_muster=r"^Veröffentlicht:.*",
        auftraggeber=(r"Veröffentlicher",), zelle_ohne=r'<span class="th-mobile[^"]*">.*?</span>', art=art)
        for teil, art in (("vergebene-ausschreibungen", _V), ("aktuelle-ausschreibungen", None)))),
    # Stadtwerke Lübeck Gruppe „Zentraler Einkauf“: Tabelle „Aktuelle Ausschreibungen“ (Projektnummer, Kurzbeschreibung, Verfahrensstart)
    # und je Jahr seit 2014 „Vergebene Aufträge / abgeschlossene Verfahren“ (Projektnummer, Kurzbeschreibung, Vergabedatum); das
    # Vergabedatum ist keine Veröffentlichung und steht nur im Text
    Stelle("swhl.de", "Stadtwerke Lübeck Gruppe GmbH", "SH", (Liste(
        "/gruppe/zentraler-einkauf/", r"Kurzbeschreibung", tabelle=True, titel=(r"Kurzbeschreibung",),
        art_muster=((r"Vergabedatum", _V), (r"Verfahrensstart", _A)), auftraggeber=()),)),
    # RWTH Aachen, Zentraleinkauf „Beschaffungsabsichten“ (Datum, gewähltes Vergabeverfahren, geschätzter Auftragswert,
    # „Aufttragsgegenstand“ [sic], BANF-Nummer): angekündigte Vergaben, auch Direktaufträge
    Stelle("rwth-aachen.de", "RWTH Aachen", "NW", (Liste(
        "/cms/root/wir/Einrichtungen/Verwaltung/Dezernate/7-0-Finanzen/Abteilung-7-3-Zentraleinkauf/~eaoj/Beschaffungsabsicht/",
        r"BANF", tabelle=True, titel=(r"Auft+ragsgegenstand",), datum_muster=r"^Datum:.*", art=_P, auftraggeber=()),)),
    # Kreiskliniken Kassel „Vergabeabsicht“: eine Seite mit einem Textabsatz (Verhandlungsvergabe mit Teilnahmewettbewerb, Angebote an
    # den Eigenbetrieb)
    Stelle("kreisklinikenkassel.de", "Eigenbetrieb Kliniken des Landkreises Kassel", "HE", (Liste(
        "/vergabeabsicht/", r'<div class="elementor-element [^"]*elementor-widget-text-editor"',
        bereich=(r"<h1[^>]*>Vergabeabsicht", r"elementor-location-footer"), titel_vorspann=r"Der EB KLK beabsichtigt (?:die )?",
        titel_nachspann=r"\s+im Rahmen einer", art=_A, auftraggeber=()),), www=False),
    # === Welle 53 (03.12.2026): 149 recherchierte Stellen mit eigener Liste (Lesung der Recherche-Sitzung, Gruppen a–f) ===
    # --- Welle 53 (03.12.2026): TYPO3-Seiten mit Tabellen vergebener Aufträge (Hochschulen, Land, Kliniken, Unternehmen) ---
    # 004 Regierungspräsidium Stuttgart (rp-stuttgart.de leitet auf rps.baden-wuerttemberg.de, nur einmal angebunden): Akkordeon
    # „Vergebene Aufträge“ mit Download-Tabelle Beschreibung | Veröffentlichungsdatum | Dateityp | Größe, je Zeile ein PDF (Auftragnehmer
    # nur im PDF, Begleitdatei). Die Abschnitte der Ausschreibungen darüber haben eine andere Tabelle ohne „Veröffentlichungsdatum“
    # bzw. sind leer. Gleichnamige Titel (B29 Wieslauftalbrücke) unterscheidet das Datum in der Quell-ID
    Stelle("rps.baden-wuerttemberg.de", "Regierungspräsidium Stuttgart", "BW", (Liste(
        "/service/bekanntmachung/seiten/ausschreibung/", r"Veröffentlichungsdatum", tabelle=True, titel=(r"Beschreibung",),
        datum_muster=r"^Veröffentlichungsdatum:\s*\d{1,2}\.\d{1,2}\.\d{4}", art=_V, auftraggeber=()),), www=False),
    # 090 Universität Erfurt „Vergebene Aufträge und Bekanntmachungen“: Tabellen „Vergebene Aufträge nach VOB“ (Auftragsgegenstand,
    # „Einstelldatum“) und „… nach UVgO“ (Art und Umfang der Leistungserbringung, „Einstellungsdatum“); das Einstelldatum ist der Tag
    # der Veröffentlichung auf der Seite. Die Tabelle „Beabsichtigte Beschränkte Ausschreibungen“ (ohne beauftragtes Unternehmen) fällt
    # über ``kopf`` weg. Rollierende Liste (VOB 6, UVgO 3 Monate)
    Stelle("uni-erfurt.de", "Universität Erfurt", "TH", (Liste(
        "/universitaet/aktuelles/vergebene-auftraege-und-bekanntmachungen", r"Name des beauftragten Unternehmens", tabelle=True,
        titel=(r"Auftragsgegenstand", r"Art und Umfang der Leistungserbringung"), datum_muster=r"^Einstell(?:ungs)?datum:.*",
        art=_V, auftraggeber=()),)),
    # 141 Städtisches Klinikum Dessau „Vergabe-Veröffentlichungen“: Akkordeon je Vergabe (Überschrift = Gegenstand), darin eine
    # Feldtabelle Auftraggeber | Beauftragtes Unternehmen | Vergabeart | Vergabe-Nr. | Art und Umfang | Zeitraum; kein Datum. Zwei
    # Einträge „Vertrag zur Personalvermittlung“: die Vergabe-Nr. steht hinter dem Titel, damit die Quell-ID nicht von der
    # Reihenfolge abhängt
    Stelle("klinikum-dessau.de", "Städtisches Klinikum Dessau", "ST", (Liste(
        "/ueber-uns/das-klinikum/vergabeveroeffentlichungen", r'<div class="accordion-item card">', bereich=(r"<main\b", r"</main>"),
        titel_zusatz=r"Vergabe-Nr\.?", pflicht=r"^Beauftragtes Unternehmen", art=_V, auftraggeber=()),), www=False),
    # 022 Technische Hochschule Lübeck „Vergabeveröffentlichungen“ (§ 30 UVgO, drei Monate): je Vergabe eine Überschrift
    # „Auftragsvergabe "…" / <Nummer>“ und eine Feldtabelle „Auftrageberin“ [sic] | Vergabeverfahren | Auftragsgegenstand |
    # Auftragnehmer | Zeitraum/Ausführung; kein Datum. Lose stehen im Gegenstand hinter „/“. Ältere Einträge tragen die Überschrift
    # als ``h3.main-header``
    Stelle("th-luebeck.de", "Technische Hochschule Lübeck", "SH", (Liste(
        "/hochschule/aktuelles/bekanntmachungen/vergabeveroeffentlichungen/", r'<h3 class="(?:sub|main)-header">\s*Auftragsvergabe',
        bereich=(r"TYPO3SEARCH_begin", r"TYPO3SEARCH_end"), titel=(r"Auftragsgegenstand",), titel_nachspann=r"\s*/\s*Los\s*1\b.*$",
        pflicht=r"^Auftragnehmer", art=_V, auftraggeber=()),)),
    # 013 Messe Erfurt „Ausschreibungen“: Tabellen „Informationen nach § 30 UVgO“ und „… § 20 Abs. 3 VOB/A“ (Vergabeart |
    # Auftragsgegenstand | beauftragtes Unternehmen | „Datum der Beauftragung“, leere Zwischenspalten). Das Datum ist der Auftrag, keine
    # Veröffentlichung; der Baustein liest „Datum der Beauftragung:“ nicht als Datum (nur „Datum:“), es bleibt leer
    Stelle("messe-erfurt.de", "Messe Erfurt GmbH", "TH", (Liste(
        "/unternehmen/ausschreibungen", r"Name des beauftragten Unternehmens", tabelle=True, titel=(r"Auftragsgegenstand",),
        art=_V, auftraggeber=()),)),
    # 085 Technische Hochschule Nürnberg „Vergabebekanntmachungen“: Tabellen nach § 30 UVgO und § 20 Abs. 3 VOB/A (Art und Umfang |
    # Auftragnehmer | Vergabeverfahren | Zeitraum); Zeilen nur mit Monat („August 2026“) gruppieren die Einträge, „---“ heißt leer.
    # Nur Monat, kein Tagesdatum
    Stelle("th-nuernberg.de", "Technische Hochschule Nürnberg Georg Simon Ohm", "BY", (Liste(
        "/einrichtungen-gesamt/administration-und-service/einkaufsmanagement/vergabebekanntmachungen/", r"AUFTRAGNEHMER", tabelle=True,
        titel=(r"ART UND UMFANG DER LEISTUNG",), pflicht=r"^AUFTRAGNEHMER:\s*\w", art=_V, auftraggeber=()),)),
    # 111 Klinikum Südstadt Rostock „Vergebene Aufträge“ (§ 30 UVgO / § 20 Abs. 3 VOB/A): Tabelle Datum der Veröffentlichung |
    # Vergabenummer | Auftraggeber | beauftragtes Unternehmen | Verfahren | Gegenstand | Zeitraum | Ort. Geplante Vergaben auf eigener
    # Seite (nicht im Paket)
    Stelle("kliniksued-rostock.de", "Klinikum Südstadt Rostock", "MV", (Liste(
        "/vergebene-auftraege.html", r"beauftragten Unternehmens", tabelle=True, titel=(r"Auftragsgegenstand",),
        datum_muster=r"^Datum der Veröffentlichung:.*", art=_V, auftraggeber=()),)),
    # 042 Fachhochschule Westküste „Auftragsvergaben“: Tabelle „Übersicht über vergebene Aufträge gem. § 30 Abs. 1 UVgO“
    # (Vergabeverfahren | Auftragnehmer | Art und Umfang der Leistung | Zeitraum); kein Datum. 16.12.2026: Seite entfernt (leitet auf
    # „/rechtliches“ um, seit 08.12. leer); Startseite und „Aktuelles“ (jetzt /presse) verlinken keine Vergabeseite mehr; die 4 Zeilen
    # der DB bleiben
    Stelle("fh-westkueste.de", "Fachhochschule Westküste", "SH", (Liste(
        "/hochschulprofil/aktuelles/auftragsvergaben/", r"Auftragnehmer", tabelle=True, titel=(r"Art und Umfang der Leistung",),
        art=_V, auftraggeber=()),)),
    # 011 Schleswig-Holsteinische Landesforsten „Ausschreibungen“ (TYPO3 t3awarding): Tabelle der Vergaben (Vergabenummer | Leistung |
    # Unternehmen | „Eingestellt bis“ = Ende der Anzeige) und je Vergabe ein ausgeblendeter Kasten „Vergabeinformation - <Titel>“ mit
    # allen Angaben; gelesen werden die Kästen (Titel aus dem Kopf, die Tabelle führt nur die Lose). Kein Datum der Veröffentlichung
    Stelle("forst-sh.de", "Schleswig-Holsteinische Landesforsten AöR", "SH", (Liste(
        "/einblicke/ausschreibungen", r'<div class="single awarding_vergabe" id="vergabe-',
        titel_html=r'<div class="wa_box">\s*Vergabeinformation\s*-(.*?)</div>', ende=r'<div class="awarding_infotext">',
        pflicht=r"^Beauftragtes Unternehmen", art=_V, auftraggeber=()),)),
    # 177 Bundesinstitut für Öffentliche Gesundheit (vormals BZgA, bzga.de → bioeg.de) „Auftragsinfo gem. § 30 UVgO“: je Vergabe eine
    # Feldtabelle Auftraggeber | Auftragnehmer | Vergabeart | Art u. Umfang der Leistung | Zeitraum; der Gegenstand ist ein langer
    # Text, der Titel endet am ersten Komma bzw. Satzende nach 40 Zeichen. Kein Datum (nur Leistungszeitraum)
    Stelle("bioeg.de", "Bundesinstitut für Öffentliche Gesundheit (BIÖG)", "NW", (Liste(
        "/service/auftragsinfo-gem-30-uvgo/", r'<table border="0">', bereich=(r'class="auftrag_list"', r"</main>|<footer"),
        titel=(r"Art u\. Umfang der Leistung",), titel_vorspann=r"Der Auftragnehmende muss (?:die )?", titel_nachspann=r"(?<=.{40})[,.]\s.*$",
        ende=r"</table>", pflicht=r"^Auftragnehmer", art=_V, auftraggeber=()),)),
    # 016 Regierungspräsidium Freiburg „Ausschreibungen“: Abschnitt „Vergebene Aufträge“ mit Download-Tabelle Beschreibung |
    # Veröffentlichung | Dateityp, je Zeile ein PDF (Ordner heißt „AuftragsbekanntmachungAusschreibung“, Zuordnung nur über den
    # Abschnitt). Die Ausschreibungs-Abschnitte davor haben keine Spalte „Veröffentlichung“
    Stelle("rpf.baden-wuerttemberg.de", "Regierungspräsidium Freiburg", "BW", (Liste(
        "/service/ausschreibungen/", r"Veröffentlichung", tabelle=True, bereich=(r">\s*Vergebene Aufträge\s*<", r"</main>|<footer"),
        titel=(r"Beschreibung",), datum_muster=r"^Veröffentlichung:\s*\d{1,2}\.\d{1,2}\.\d{4}", art=_V, auftraggeber=()),), www=False),
    # 048 Hochschule für Wirtschaft und Umwelt Nürtingen-Geislingen „Vergabeinformationen“ (§ 30 UVgO): Tabelle Auftraggeber |
    # Beschaffungsstelle | Verfahrensart | Art und Umfang | Beauftragtes Unternehmen | Zeitraum | „Zeitpunkt der Vergabe“ (nur Monat)
    Stelle("hfwu.de", "Hochschule für Wirtschaft und Umwelt Nürtingen-Geislingen", "BW", (Liste(
        "/hochschule/hochschulverwaltung/vergabeinformationen/", r"Beauftragtes Unternehmen", tabelle=True,
        titel=(r"Art und Umfang der Leistung",), art=_V, auftraggeber=()),)),
    # 026 fördern & wohnen AöR (Hamburg) „Ausschreibungen“: Abschnitt „Vergebene Aufträge“ mit Tabellen nach VOB (Name des
    # Unternehmens, Ausschreibungsnummer) und nach UVgO („Auftrag erteilt am“ = Auftrag, keine Veröffentlichung); die Tabellen
    # „Beabsichtigte Beschränkte Ausschreibungen“ (ohne Unternehmen) fallen über ``kopf`` weg. Gleiche Gegenstände („Wartung Aufzüge“,
    # „Generalplanerleistungen (Abruf aus RV)“) unterscheidet der Ort der Ausführung im Titel
    Stelle("foerdernundwohnen.de", "fördern & wohnen AöR", "HH", (Liste(
        "/ueber-fw/ausschreibungen/", r"Name des (?:beauftragten )?Unternehmens", tabelle=True,
        titel=(r"Auftragsgegenstand", r"Art und Umfang der Leistung"), titel_zusatz=r"Ort der Ausführung", art=_V, auftraggeber=()),)),
    # 064 Landesverwaltungsamt Sachsen-Anhalt „Ausschreibungen“: je Vergabe ein Block „Öffentlicher Auftraggeber“ und eine Tabelle
    # (Vergabeart/Veröffentlichungsdatum [leer] | Auftragsgegenstand | Zeitraum | Ort | Name des beauftragten Unternehmens)
    Stelle("lvwa.sachsen-anhalt.de", "Landesverwaltungsamt Sachsen-Anhalt", "ST", (Liste(
        "/aktuelles/ausschreibungen", r"Name des beauftragten Unternehmens", tabelle=True, titel=(r"Auftragsgegenstand",),
        art=_V, auftraggeber=()),), www=False),
    # 020 Jade Hochschule „Ex-Post-Transparenz“: Tabelle „Durchgeführte Vergaben“ (Studienort / Auftragsdatum | Unternehmen |
    # Verfahrensart | Art und Umfang | Zeitraum); das Datum ist der Auftrag. Englische Spiegelseite nicht angebunden
    Stelle("jade-hs.de", "Jade Hochschule Wilhelmshaven/Oldenburg/Elsfleth", "NI", (Liste(
        "/ex-post-transparenz/", r"Name des beauftragten", tabelle=True, titel=(r"Art und Umfang der Leistung",),
        art=_V, auftraggeber=()),)),
    # 025 Duale Hochschule Baden-Württemberg (Präsidium) „Ausschreibungen“: unter „Aktuell“ eine Feldtabelle zu einer Vergabe nach
    # § 30 UVgO (Auftraggeber | Name des beauftragten Unternehmens | Verfahrensart | Art und Umfang | Zeitraum); kein Datum
    Stelle("dhbw.de", "Duale Hochschule Baden-Württemberg", "BW", (Liste(
        "/die-dhbw/ausschreibungen", r'<table\b[^>]*class="contenttable"', titel=(r"Art und Umfang der Leistung",), ende=r"</table>",
        pflicht=r"^Name des beauftragten Unternehmens", art=_V, auftraggeber=()),)),
    # 190 Kassenärztliche Vereinigung Nordrhein „Vergabeverfahren“: Akkordeon je Vergabe (Kopf = Verfahrensart), darin Auftraggeber,
    # Auftragnehmer, Art u. Umfang der Leistung; kein Datum. Laufende Verfahren stehen im Baustein des Deutschen Ausschreibungsblatts
    # auf derselben Seite (wlp.php, nicht hier)
    Stelle("kvno.de", "Kassenärztliche Vereinigung Nordrhein", "NW", (Liste(
        "/bekanntmachungen/vergabeverfahren", r'<div class="m-accessible-accordion__item js-accessible-accordion',
        bereich=(r"m-accessible-accordion__expand-all", r"TYPO3SEARCH_end"), titel=(r"Art u\. Umfang der Leistung",),
        pflicht=r"^Auftragnehmer", art=_V, auftraggeber=()),)),
    # 107 das Stadtwerk Regensburg „Ausschreibungen“ (TYPO3 cn_procurement_platform): eine gemischte Liste als ``div``-Zeilen
    # (Veröffentlichungsdatum | Abgabefrist | Titel | Typ | Auftraggeber | URL), Typ „… Vergebener Auftrag“ = ex post, „Ausschreibung“
    # bzw. „Beabsichtigte Ausschreibung“ = ex ante (die Art folgt aus dem Text des Typs); jede Zelle trägt die Spaltenbeschriftung für
    # Handys. Auftraggeber sind die Töchter (Regensburg.Mobilität, Bäder und Arenen). Die Plattform-Verweise zeigen auf DTVP
    Stelle("das-stadtwerk-regensburg.de", "das Stadtwerk Regensburg GmbH", "BY", (Liste(
        "/ausschreibungen", r'<div class="publication-row content">', bereich=(r'<div class="tx-cn-procurement-platform', r"TYPO3SEARCH_end"),
        titel_html=r'<span class="col-title-mobile">Titel</span>(.*?)</div>'),)),
    # 121 Rostocker Straßenbahn AG „Vergebene Aufträge“ (Lieferantenportal, SektVO): je Vergabe eine Feldtabelle Auftragsgegenstand |
    # Auftraggeber | Vergabeverfahren | Auftragsart | Ort | Beauftragtes Unternehmen; kein Datum, auch ältere Verträge (2024)
    Stelle("rsag-online.de", "Rostocker Straßenbahn AG", "MV", (Liste(
        "/unternehmen/lieferantenportal/vergebene-auftraege", r'<table class="ce-table', titel=(r"Auftragsgegenstand",), ende=r"</table>",
        art=_V, auftraggeber=()),)),
    # Aufbau- und Entwicklungsgesellschaft Bad Neuenahr-Ahrweiler (AG BNAW, Unternehmen der Stadt) „Vergebene Aufträge“
    # (§ 30 UVgO, § 20 VOB/A): je Auftrag Überschrift h3 mit Projekt/Ort, darunter Verfahren, „<Leistung>:“ mit Doppelpunkt,
    # Auftragnehmer mit Anschrift, „Voraussichtlicher Ausführungszeitraum“. Eintrag beginnt am Ende der Überschrift (sie ist
    # die Rubrik und steht vor dem Titel), Titel = Projekt – Leistung (Absatz bis zum Doppelpunkt); kein Veröffentlichungsdatum,
    # der Zeitraum ist die Ausführung. Lange Projekt-/Losnamen: Quell-ID mit Prüfsumme des Titels. Welle 53 (03.12.2026)
    Stelle("ag-bnaw.de", "Aufbau- und Entwicklungsgesellschaft Bad Neuenahr-Ahrweiler mbH", "RP", (Liste(
        "/ausschreibungen/vergebene-ausschreibungen", r"</h3>", bereich=(r"Die Informationen werden für die Dauer", r"</main>|TYPO3SEARCH_end"),
        rubrik=r"<h3\b[^>]*>.*?</h3>", titel_rubrik=True, rubrik_im_text=True,
        titel_html=r"<p[^>]*>(?:\s|&nbsp;)*([^<>]{3,300}?):(?:\s|&nbsp;)*(?:<br\s*/?>|</p>)",
        ende=r"<h3\b", schluessel_pruefsumme=True, art=_V, auftraggeber=()),)),
    # Thüringer Landtag „Vergabeinformationen“, Abschnitt „Aktuelle Vergaben“ (§ 30 UVgO): je Vergabe eine zweispaltige Tabelle
    # (Auftraggeber, beauftragtes Unternehmen, Vergabeart, Art und Umfang, Zeitraum). Das Datum im Zeitraum ist der Start der
    # Leistung bzw. der Vertragsabschluss, kein Veröffentlichungsdatum (vom Baustein nicht gelesen). Welle 53 (03.12.2026)
    Stelle("thueringer-landtag.de", "Thüringer Landtag", "TH", (Liste(
        "/service/vergabeinformationen/", r'<figure class="table"', bereich=(r">\s*Aktuelle Vergaben\s*</h2>", r"Informiert bleiben|<footer"),
        titel=(r"Art und Umfang der Leistung",), ende=r"</figure>", art=_V, auftraggeber=()),)),
    # Leibniz-Institut für Katalyse (LIKAT) „Vergabeverfahren – Vergebene Aufträge“: Akkordeon je Auftrag, Kopf ist das Datum
    # des Zuschlags („hat … am 15.07.2026 … einen Zuschlag erteilt“), darin Vergabenummer, Leistung, bezuschlagtes Unternehmen.
    # Danach „Interessenbekundungsverfahren“ (2025) und EMFA-Tabelle: dort endet der Bereich. Datum = Zuschlag, daher OHNE_DATUM.
    # Welle 53 (03.12.2026)
    Stelle("catalysis.de", "Leibniz-Institut für Katalyse e. V.", "MV", (Liste(
        "/aktuell/vergabeverfahren", r'<div class="panel panel-default">', bereich=(r"qbbootstrap-accordion", r"Interessenbekundungsverfahren"),
        titel=(r"Leistung",), art=_V, auftraggeber=()),)),
    # Medizinischer Dienst Nordrhein „Öffentliche Ausschreibungen“: Akkordeon je vergebenem Auftrag, Überschrift = Verfahrensart
    # (§ 11/§ 9 UVgO), darin Art und Umfang, Auftragnehmer, Leistungsraum/Zeitraum; kein Veröffentlichungsdatum. Welle 53 (03.12.2026)
    Stelle("md-nordrhein.de", "Medizinischer Dienst Nordrhein", "NW", (Liste(
        "/ueber-uns/oeffentlicheausschreibungen", r'<div id="c\d+" class="accordion-item">', bereich=(r'id="accordion-c', r"</main>|<footer"),
        titel=(r"Art und Umfang",), pflicht=r"^Auftragnehmer", art=_V, auftraggeber=()),)),
    # Stadt Eisenach „Vergebene Aufträge“: je Auftrag ein Inhaltselement „Bekanntmachung über vergebenen Auftrag (UVgO|VOB)“,
    # Titel unter „Art und Umfang der Leistung“ (UVgO) bzw. „Auftragsgegenstand“ (VOB). Kein Veröffentlichungsdatum (im Zeitraum
    # steht teils die Auftragserteilung). Beabsichtigte Ausschreibungen auf eigener Seite /vergaben-1/. Welle 53 (03.12.2026)
    Stelle("eisenach.de", "Stadt Eisenach", "TH", (Liste(
        "/service/ausschreibungen/vergaben/", r'<div id="c\d+" class="frame[^"]*"[^>]*>\s*<header>\s*<h2[^>]*>\s*Bekanntmachung \S+ vergebene',
        ende=r'<div class="content-default">', titel=(r"Art und Umfang der Leistung", r"Auftragsgegenstand"), art=_V, auftraggeber=()),)),
    # Ernst-Abbe-Hochschule Jena „Zuschlagsergebnisse“ (Erweiterung tx-eahvergabeverfahren): Akkordeons „… nach § 30 UVgO, § 20
    # VOB/A“ (Felder Auftragnehmer, Verfahrensart, Art und Umfang, Zeitraum, „Eingestellt am“, „Aktiv bis“) und „… nach § 39 VgV“
    # (nur Gegenstand und Link auf TED). Veröffentlichung = „Eingestellt am“; die Beschriftung steht in einer eigenen Zeile, das
    # Datum allein in der nächsten: erstes alleinstehendes Datum (der Zeitraum beginnt mit „vom“). Einträge verschwinden nach
    # „Aktiv bis“ (ca. 3 Monate). Welle 53 (03.12.2026)
    Stelle("eah-jena.de", "Ernst-Abbe-Hochschule Jena", "TH", (Liste(
        "/hochschule/recht-und-vergabe/vergabe/zuschlagsergebnisse", r'<div class="accordion-item">', bereich=(r'class="tx-eahvergabeverfahren"', r"TYPO3SEARCH_end|</main>"),
        titel=(r"Art und Umfang der Leistung",), titel_html=r"</p>\s*<p>\s*([^<]{5,300}?)\s*</p>\s*<a\b",
        datum_muster=r"^\d{1,2}\.\d{1,2}\.\d{4}$", art=_V, auftraggeber=()),)),
    # Medizinischer Dienst Westfalen-Lippe „Öffentliche Ausschreibungen“: Akkordeon je Verfahrensart („derzeit keine“ = leer),
    # darin nummerierte Einträge („1.“, „2.“ als h3) bzw. ein Eintrag ohne Nummer (Offenes Verfahren § 15 VgV) mit Auftraggeber,
    # Auftragnehmer, Art und Umfang, Anzahl der Angebote, „Datum der Auftragserteilung“ (Auftragsdatum, daher OHNE_DATUM).
    # Die Verfahrensart (Überschrift des Akkordeons) gehört zum Text. Welle 53 (03.12.2026)
    Stelle("md-wl.de", "Medizinischer Dienst Westfalen-Lippe", "NW", (Liste(
        "/medizinischer-dienst/oeffentliche-ausschreibungen", r'<h3>(?:\s|<strong>)*\d+\.|<div class="ce-bodytext ">\s*<p>\s*<strong>\s*Auftraggeber',
        bereich=(r'<div data-ce-accordion>', r"</main>|quickteaser-box"), ende=r"</div>",
        rubrik=r'<button class="accordion-button"[^>]*>.*?</button>', rubrik_im_text=True,
        titel=(r"Art und Umfang der Leistung",), pflicht=r"^Auftragnehmer", art=_V, auftraggeber=()),)),
    # Stadtentwässerung Peine „Ex-post-Transparenz“: Abschnitte „Bekanntmachungen über vergebene Aufträge | VOB“ bzw. „| UVgO“
    # (h1, Rubrik, gehört zum Text), je Auftrag Überschrift h2 = Auftragnehmer mit Anschrift, darunter fett die Leistung (Titel).
    # Kein Datum („Keine Einträge vorhanden.“ = leer). Welle 53 (03.12.2026)
    Stelle("stadtentwaesserung-peine.de", "Stadtentwässerung Peine", "NI", (Liste(
        "/ausschreibungen/ex-post-transparenz.html", r"<h2>", bereich=(r"<h1>Bekanntmachungen &uuml;ber vergebene", r'<div id="c\d+"|<div id="info_content"'),
        ende=r"<h1>", rubrik=r"<h1>Bekanntmachungen.*?</h1>", rubrik_im_text=True, titel_html=r"<b>(.*?)</b>", art=_V, auftraggeber=()),)),
    # Stadtwerke Nordhausen: je Gesellschaft eine Seite „Auftragsvergabe“ mit festen Abschnitten (h3 „Beabsichtigte
    # Vergabeverfahren gemäß VOB/A“, „Vergebene Aufträge gemäß VOB/A“, „… gemäß UVgO“); je Auftrag eine Aufzählung (ol) mit
    # Auftraggeber (die jeweilige Gesellschaft), Auftragsgegenstand, Ort, „Der Zuschlag wurde … erteilt an“. „Zurzeit liegen keine
    # Vergabeverfahren vor.“ = leer (am 03.12. nur die Holding mit Einträgen). Kein Datum. Welle 53 (03.12.2026)
    Stelle("stadtwerke-nordhausen.de", "Stadtwerke Nordhausen Holding für Versorgung und Verkehr GmbH", "TH", tuple(Liste(
        pfad, _W53B_SWN_KOPF, bereich=(r"TYPO3SEARCH_begin", r"TYPO3SEARCH_end"), ende=r"</ol>", rubrik=r"<h3\b[^>]*>.*?</h3>", rubrik_im_text=True,
        titel=(r"Auftragsgegenstand",), art_muster=((r"Vergebene Auftr", _V), (r"Beabsichtigte", _P)))
        for pfad in ("/verwaltung/holding/auftragsvergabe", "/energie/windpark/auftragsvergabe", "/entsorgung/suedharzwerke/auftragsvergabe",
                     "/verkehr/bus-strassenbahn/auftragsvergabe", "/verkehr/parken/auftragsvergabe"))),
    # BKK Akzo Nobel Bayern „Ausschreibungen“: je Vergabe ein Inhaltselement mit Überschrift h3 „Vergabebekanntmachung § 30 UVgO –
    # <Monat Jahr>“ (nur Monat, kein Tag) und Feldern (h4) Auftraggeber, beauftragtes Unternehmen, Verfahrensart, Art und Umfang,
    # Zeitraum. Art aus dem Text (ex post beim beauftragten Unternehmen). Welle 53 (03.12.2026)
    Stelle("bkk-akzo.de", "BKK Akzo Nobel Bayern", "BY", (Liste(
        "/ueber-uns/ausschreibungen", r'<div id="c\d+" class="customframe[^"]*">\s*<header>\s*<h3', bereich=(r'class="t3-layout-fazit"', r"TYPO3SEARCH_end"),
        titel=(r"Art und Umfang der Leistung",), art_muster=((r"Vergabebekanntmachung", _V),), auftraggeber=()),)),
    # Sächsisches Krankenhaus Altscherbitz „Ausschreibungen“: unter „Vergebene Aufträge nach § 19 Abs. 2 VOL/A“ ein Absatz je
    # Auftrag (Fachbereich, beauftragtes Unternehmen, Vergabeart, Art und Umfang, Leistungserbringung). Die laufende Ausschreibung
    # darüber ist ein Link auf evergabe.sachsen.de (dort schon erfasst). Leistungserbringung ist kein Veröffentlichungsdatum.
    # Welle 53 (03.12.2026)
    Stelle("skh-altscherbitz.sachsen.de", "Sächsisches Krankenhaus Altscherbitz", "SN", (Liste(
        "/ueber-uns/ausschreibungen", r"<p>(?:(?!</p>).)*?Beauftragtes Unternehmen", bereich=(r"Vergebene Aufträge nach", r"</div>"),
        ende=r"</p>", titel=(r"Art und Umfang der vergebenen Leistung",), art=_V, auftraggeber=()),)),
    # --- Welle 53 (03.12.2026) ---
    # hanova WOHNEN „Vergaben & Ausschreibungen“: Aufklappkasten „Vergebene Aufträge“ (Modernisierungen, Neubau), je Auftrag ein
    # Absatz „Vorhaltefrist: … / Objekt / Auftragsgegenstand / Auftragnehmer / Auftragsvolumen / Vergabeart“ (einmal „V</strong>
    # <strong>orhaltefrist“). Die Vorhaltefrist ist das Ende der Veröffentlichung, kein Datum
    Stelle("hanova.de", "hanova WOHNEN GmbH", "NI", (Liste(
        "/vergaben-ausschreibungen/", r'<p class="wp-block-paragraph"><strong>V(?:</strong><strong>)?orhaltefrist',
        bereich=(r">Vergebene Aufträge</p></summary>", r"</details>"), titel=(r"Auftragsgegenstand",), titel_zusatz=r"Objekt",
        art=_V, auftraggeber=()),), www=False),
    # Erfurter Sportbetrieb „Vergebene Aufträge“: Tabellen BAB, FVB, BAL, VVL (Vergabe-Nr., Maßnahme, Leistung, Ort, Zeitraum,
    # Beauftragtes Unternehmen, Veröffentlichung); in der VVL-Tabelle sind Ort und Zeitraum gegenüber dem Kopf vertauscht
    Stelle("erfurter-sportbetrieb.de", "Erfurter Sportbetrieb", "TH", (Liste(
        "/vergebene-auftraege/", r"Vergabe-Nr", tabelle=True, titel=(r"Maßnahme",), datum_muster=r"^Ver[öo]ffentlich\w*:\s*\d{1,2}\.\d{1,2}\.\d{4}",
        art=_V, auftraggeber=()),), www=False),
    # MFPA Weimar „Ausschreibungen“: „Ergebnisse der Auftragsvergabe …“ als Aufklappliste, Kopf „NN-JJJJ | Gegenstand“, darunter
    # Schlüssel-Wert-Tabelle (Vergabestelle, Vergabenummer, Verfahren, Gegenstand, Auftragnehmer, Zeitraum); kein Datum
    Stelle("mfpa.de", "Materialforschungs- und -prüfanstalt an der Bauhaus-Universität Weimar (MFPA Weimar)", "TH", (Liste(
        "/ausschreibungen.html", r'<section class="ce_accordionSingle', titel_vorspann=r"\d{1,2}-\d{4}\s*\|\s*", art=_V, auftraggeber=()),), www=False),
    # Hochschule Flensburg (Drupal) „Vergabeinformationen“: je Vergabe ein Artikel mit Titel (Link auf die Detailseite), Vergabenummer,
    # „Vergeben am“ (Zuschlag, kein Veröffentlichungsdatum), Vergabeordnung, Unternehmen. Zwei Lose mit gleichem Titel: die
    # Vergabenummer steht hinter dem Titel
    Stelle("hs-flensburg.de", "Hochschule Flensburg", "SH", (Liste(
        "/hochschule/ausschreibungen/vergabeinformationen", r"<article data-history-node-id=", bereich=(r"<main\b", _W53D_FUSS),
        titel_nachspann=r"\s+siehe hierzu\b.*$", titel_zusatz=r"Vergabenummer", art=_V, auftraggeber=()),), www=False),
    # Stiftung Umwelt- und Naturschutz M-V „Auftragsvergabe“: Aufklappliste „Bekanntmachung Aufträge“, Kopf „TT.MM.JJJJ - Gegenstand“
    # (Datum ohne Erklärung, fällt weg) bzw. „StUN_… - Gegenstand“, darin das Formblatt 341 (auch als „Auftragsbekanntmachung“ benannt).
    # Die Einträge bis 2022 bleiben außen vor: im Archiv stehen dort auch „Bekanntmachung Vergabeabsicht“ (ex ante) ohne Kennzeichen
    # auf der Seite
    Stelle("stun-mv.de", "Stiftung Umwelt- und Naturschutz Mecklenburg-Vorpommern", "MV", (Liste(
        "/auftragsvergabe/", r'<div class="wpr-accordion-item-wrap">', bereich=(r"Bekanntmachung Aufträge</h2>", r"<footer|elementor-location-footer"),
        titel_vorspann=r"\d{1,2}\.\d{1,2}\.\d{4}\s*[-–]\s*", ausschluss=r"\d{1,2}\.\d{1,2}\.(?:201\d|202[0-2])\b", art=_V, auftraggeber=()),)),
    # IT-Verbund Stormarn „Ausschreibungen“: Abschnitt „Information über erteilte Aufträge … § 30 UVgO“, je Auftrag Verfahrensart,
    # Titel (h3), Auftragnehmer, Auftragsdatum (kein Veröffentlichungsdatum), Ausführungszeitraum, -ort, Rechtsgrundlage
    Stelle("itv-stormarn.de", "IT-Verbund Stormarn AöR", "SH", (Liste(
        "/ausschreibungen/", r'role="listitem"', bereich=(r"erteilte Aufträge nach Beschränkten Ausschreibungen", _W53D_FUSS),
        titel_html=r"<h3\b[^>]*>(.*?)</h3>", art=_V, auftraggeber=()),)),
    # VVG Vorpommern-Greifswald „Öffentliche Ausschreibung“: Zeilen „Vergabe VVG<Nr>/<Jahr> – Gegenstand – Bekanntmachung TED-EU Nr. …“
    # unter „aktuelle Ausschreibungen“ (ex ante) bzw. „Bekanntmachungen vergebenen Aufträge“
    Stelle("vvg-bus.de", "Verkehrsgesellschaft Vorpommern-Greifswald mbH", "MV", (Liste(
        "/oeffentliche-ausschreibung/", r'<p><span style="color: #[0-9a-fA-F]{6};">Vergabe VVG', bereich=(r"aktuelle Ausschreibungen", r"</article>"),
        rubrik=r"<h3>.*?</h3\s*>", art_muster=((r"vergebene", _V), (r"aktuelle Ausschreibungen", _A)),
        titel_vorspann=r"Vergabe\s+VVG\w*/\d{4}\s*[–-]?\s*", titel_nachspann=r"\s*[–-]?\s*(?:Bekanntmach\w*\s+TED\b.*|\(D\d+\))$",
        auftraggeber=()),), www=False),
    # Handwerkskammer Lübeck (Neos) „Vergabeinformationen national“: Rubriken Liefer-/Dienstleistungen und Bauleistungen, je
    # Vergabe eine Zeile (Vergabenummer, Leistung, Einstellungsdatum, PDF „Beauftragung <Ort> <Gewerk>“); die Kopfzeile der
    # Bauleistungen steht als eigene Zeile davor (fällt weg). Das Einstellungsdatum ist die Veröffentlichung
    Stelle("hwk-luebeck.de", "Handwerkskammer Lübeck", "SH", (Liste(
        "/ueber-uns/vergabe/vergabeinformationen-national",
        r'<div class="row(?:  margin-bottom-l)?">\s*<div class>\s*<div class="neos-contentcollection"><div class="col col-md-3',
        bereich=(r"Liefer-/Dienstleistungen</h2>", r"Seite empfehlen"), ende=r"<section\b",
        titel_html=r"<span class=\"link-text\">\s*<strong>(.*?)</strong>", titel_vorspann=r"(?:Beauftragung|Vergabe)\s+",
        titel_nachspann=r"\s*\(\s*[\d.,]+\s*[kKM]B\s*\)$", datum_muster=r"^\d{1,2}\.\d{1,2}\.\d{4}$",
        ausschluss=r"^Vergabenummer Vergabenummer$", art=_V, auftraggeber=()),)),
    # Hochschule Nordhausen „Vergebene Aufträge“: je Vergabe ein Kasten mit Beschriftungen als eigene Zeilen (Art und Umfang,
    # Auftraggeber, Unternehmen, Verfahren, Zeitraum, Einstellungsdatum = Veröffentlichung)
    Stelle("hs-nordhausen.de", "Hochschule Nordhausen", "TH", (Liste(
        "/service/ordnungen-und-amtliche-bekanntmachungen/vergebene-auftraege/", r'<div[^>]*id="Art-und-Umfang"',
        bereich=(r'<div[^>]*id="Art-und-Umfang"', _W53D_FUSS), ende=r"<footer|</main>", titel=(r"Art und Umfang",),
        datum_muster=r"^\d{1,2}\.\d{1,2}\.\d{4}$", art=_V),)),
    # bidt „Vergabebekanntmachungen“ (§ 30 UVgO): unter „Aktuelle Bekanntmachungen“ je Vergabe eine Schlüssel-Wert-Tabelle
    # (Unternehmen, Verfahrensart, Art und Umfang, Zeitraum); kein Datum
    Stelle("bidt.digital", "Bayerisches Forschungsinstitut für Digitale Transformation (bidt)", "BY", (Liste(
        "/vergabebekanntmachungen/", r'<figure class="wp-block-table">', bereich=(r"Aktuelle Bekanntmachungen</h2>", r"Mehr über das bidt"),
        titel=(r"Art und Umfang der Leistung",), art=_V, auftraggeber=()),)),
    # DITF Denkendorf (Contao) „Vergabeveröffentlichungen“: Abschnitt „Vergebene Aufträge / Abgeschlossene Vergaben“, je Vergabe
    # Überschrift, Verfahrensart, „Datum & Ort der Ausführung“ (kein Veröffentlichungsdatum), „Beauftragt“
    Stelle("ditf.de", "Deutsche Institute für Textil- und Faserforschung Denkendorf (DITF)", "BW", (Liste(
        "/de/ditf/vergabeveroeffentlichungen/", r'<div class="layout_short arc_19', bereich=(r"Vergebene Aufträge / Abgeschlossene Vergaben</h2>", r"</main>"),
        art=_V, auftraggeber=()),)),
    # KZV Niedersachsen „Vergabeverfahren“: „Bereits erteilte Aufträge“ (§ 30 UVgO), je Auftrag Verfahrensart, Auftragsgegenstand,
    # Ausführungszeitraum, Auftragsdatum (kein Veröffentlichungsdatum), Auftragnehmer, Verdingungsordnung
    Stelle("kzvn.de", "Kassenzahnärztliche Vereinigung Niedersachsen", "NI", (Liste(
        "/vergabeverfahren/", r"<p><strong>Verfahrensart</strong></p>", bereich=(r"Bereits erteilte Aufträge", r"eRechnung|<footer"),
        titel=(r"Auftragsgegenstand",), art=_V, auftraggeber=()),)),
    # SVLFG (Scrivito) „Ausschreibungen“, Reiter „Informationen über vergebene Aufträge“: je Auftrag Textbaustein (Gegenstand,
    # Verfahrensart) und Download „Information nach § 20 Abs. 3 VOB/A bzw. § 30 Abs. 1 UVgO …“ auf cdn.svlfg.de; kein Datum
    Stelle("svlfg.de", "Sozialversicherung für Landwirtschaft, Forsten und Gartenbau (SVLFG)", "HE", (Liste(
        "/ausschreibungen", r'<div[^>]*class="module article widget w_text_image_widget ',
        bereich=(r"Informationen über vergebene Aufträge </h3>", r"Das könnte Sie auch interessieren"),
        titel_vorspann=r"Information nach § 20 Abs\. 3 VOB/A bzw\. § 30 Abs\. 1 UVgO über die Erteilung eines Auftrages:\s*", art=_V, auftraggeber=()),)),
    # Studierendenwerk Ulm „Public Tenders“: Tabelle „Past Tenders (German Only)“ (Auftragsgegenstand, Verfahren, Zeitraum und Ort,
    # beauftragtes Unternehmen); die Tabelle „Current Tenders“ hat keine Spalte Unternehmen. Kein Datum
    Stelle("studierendenwerk-ulm.de", "Studierendenwerk Ulm", "BW", (Liste(
        "/en/studierendenwerk/public-tenders/", r"Name des beauftragten Unternehmens", tabelle=True, titel=(r"Auftragsgegenstand",),
        art=_V, auftraggeber=()),), www=False),
    # Stiftung Innovation in der Hochschullehre „Vergabeverfahren“: Abschnitt „Bekanntmachungen über Vergabeverfahren“, je Vergabe
    # Überschrift (h4) und Sätze „… am … ausgeschrieben“, „Der Zuschlag wurde am … an … erteilt“ (Zuschlag, keine Veröffentlichung)
    Stelle("stiftung-hochschullehre.de", "Stiftung Innovation in der Hochschullehre", "HH", (Liste(
        "/ueber-uns/vergabeverfahren/", r"<h4>", bereich=(r"Bekanntmachungen über Vergabeverfahren</h3>", r"</main>"),
        pflicht=r"Zuschlag wurde", art=_V, auftraggeber=()),), www=False),
    # Technische Universität Nürnberg „Vergabebekanntmachungen“: Absätze Auftraggeber, Vergabeverfahren, Auftragsgegenstand,
    # Auftragnehmer, Zeitraum; kein Datum (das Monatsarchiv der Seitenleiste ist das WordPress-Archiv)
    Stelle("utn.de", "Technische Universität Nürnberg", "BY", (Liste(
        "/vergabebekanntmachungen/", r'<p class="wp-block-paragraph"><strong>Auftraggeber:', bereich=(r">Folgende Aufträge", r"</article>"),
        titel=(r"Auftragsgegenstand",), art=_V),)),
    # Bundesstiftung Gleichstellung „Ausschreibungen und Vergaben“: „Vergebene Aufträge“ als Aufklappgruppen (unterhalb EU-Schwelle,
    # EU-weit, Verhandlungsvergabe), je Vergabe ein Absatz „Leistung(en): … / Bieter*in, die den Zuschlag erhalten hat: … / Laufzeit“
    Stelle("bundesstiftung-gleichstellung.de", "Bundesstiftung Gleichstellung", "BE", (Liste(
        "/stiftung/ausschreibungen-und-vergaben/", r"<p><strong>Leistung(?:en)?</strong>\s*:", bereich=(r">Vergebene Aufträge </h2>", r"</article>"),
        ende=r"</p>", titel=(r"Leistung(?:en)?",), art=_V, auftraggeber=()),)),
    # Filmförderungsanstalt „Vergabebekanntmachung gemäß § 30 UVgO“: je Vergabe eine Schlüssel-Wert-Tabelle (Auftraggeber,
    # Unternehmen, Verfahrensart, Art und Umfang, Zeitraum); kein Datum
    Stelle("ffa.de", "Filmförderungsanstalt (FFA)", "BE", (Liste(
        "/vergabebekanntmachung.html", r"<table\b", bereich=(r"<main\b|id=\"main\"", _W53D_FUSS), ende=r"</table>",
        titel=(r"Art und Umfang der Leistung",), art=_V, auftraggeber=()),)),
    # 114 Stadtwerke Metzingen (cEasy, in ZUSATZ["kommunal-ceasy-bw"]) „Ausschreibungen der Stadtwerke Metzingen nach VOB/VOL/etc.“:
    # fortlaufende Absätze, je Eintrag „Art der Arbeiten:“ (älter „Ausschreibung:“) mit Auftraggeber bzw. Ausschreibender Stelle,
    # Verfahren, „Auftragnehmer:“, Baubeginn und Bauende. Nur Einträge mit genanntem Auftragnehmer sind vergebene Aufträge (Pflicht);
    # leere Auftragnehmer sind Ankündigungen („Ankündigung“, Freizeitbad) oder aufgehobene Verfahren („Das Vergabeverfahren wurde
    # aufgehoben“) und fallen weg. Baubeginn ist kein Veröffentlichungsdatum (kein Datum je Eintrag). Einträge bis 2022 zurück.
    # Welle 53 (03.12.2026)
    Stelle("stadtwerke-metzingen.de", "Stadtwerke Metzingen", "BW", (Liste(
        "/de/Ihre-Stadtwerke/Ausschreibungen", r"(?:<p>|<br />)\s*(?:<strong>\s*)?(?:Art der Arbeiten|Ausschreibung:)",
        bereich=(r'id="mainContentArea"', r'id="madChickCss_footer|<footer'), titel=(r"Art der Arbeiten", r"Ausschreibung"),
        titel_nachspann=r"\s+Ausschreibende Stelle\s*:.*$",  # EKVO 2022: Feld ohne Zeilenumbruch hinter dem Titel
        pflicht=r"^Auftragnehmer[ \t]*:[ \t]*\S", art=_V, auftraggeber=(*AUFTRAGGEBER, r"Ausschreibende Stelle")),)),
    # 217 Gemeinde Wentorf bei Hamburg (iKISS, in ZUSATZ["kommunal-ikiss"]) „Vergebene Aufträge“: Aufklappkästen
    # ``h2.toggler-title`` „Auftragsvergabe - …“ bzw. „Vergebener Auftrag - …“ mit Tabelle Auftraggeber, Verfahren,
    # Auftragsgegenstand, Erfüllungsort, „Name des beauftragten Unternehmers“ und TED-Link. Aufhebungsbekanntmachungen fallen weg.
    # Kein Datum je Eintrag (Jahr nur über die TED-Nummer). Welle 53 (03.12.2026)
    Stelle("wentorf.de", "Gemeinde Wentorf bei Hamburg", "SH", (Liste(
        "/Rathaus/%C3%96ffentliche-Ausschreibungen/Vergebene-Auftr%C3%A4ge/", r'<h2 class="toggler-title">',
        bereich=(r"<h2>Informationen zu vergebenen Auftr", r'<h3 class="primary-bg-color">|<footer'),
        titel_vorspann=r"(?:Vergebener Auftrag|Auftragsvergabe)\s*-\s*", ausschluss=r"Aufhebung", art=_V, auftraggeber=()),)),
    # 222 Amt Brück (Verwaltungsportal, in ZUSATZ["kommunal-verwaltungsportal"]) „Ausschreibungen“: Aufklappkasten „ex-post
    # Bekanntmachungen | ex-ante Bekanntmachungen“ mit der Tabelle Auftragsgegenstand | gewähltes Vergabeverfahren | Ort der
    # Ausführung | beauftragtes Unternehmen (die Ex-ante-Tabelle hat die Spalte „Link“ statt des Unternehmens und ist leer). Kein
    # Datum je Zeile. Welle 53 (03.12.2026)
    Stelle("amt-brueck.de", "Amt Brück", "BB", (Liste(
        "/seite/624101/ausschreibungen.html", r"beauftragtes Unternehmen", tabelle=True, titel=(r"Auftragsgegenstand",), art=_V, auftraggeber=()),)),
    # 220 Verbandsgemeinde Dannstadt-Schauernheim (IONAS, in ZUSATZ["kommunal-ionas"]) „Vergebene Aufträge“: die Übersicht verweist
    # je Maßnahme auf eine Unterseite, darauf je Gewerk eine Überschrift (h3) mit Auftraggeber („Name und Anschrift: Ortsgemeinde …“),
    # Verfahren, Auftragsgegenstand, Ort, beauftragtem Unternehmen und „Dannstadt-Schauernheim, den TT.MM.JJJJ“ (Unterschrift, kein
    # Veröffentlichungsdatum). Unterseite „Sonstige Aufträge“ (§ 30 UVgO) mit „Art und Umfang der Leistung“. Die Unterseiten je
    # Maßnahme wechseln: neue Maßnahmen brauchen eine neue Liste (Erweiterung „Unterseiten der Übersicht“, siehe Bericht).
    # Welle 53 (03.12.2026)
    Stelle("vg-dannstadt-schauernheim.de", "Verbandsgemeinde Dannstadt-Schauernheim", "RP", (
        Liste("/service/ausschreibungen/vergebene-auftraege/anbau-kueche-kita-assenheim/", r'<h3 class="paragraph h3"',
                 bereich=(r"id-content-first-column", r"</main>|<footer"), titel=(r"Auftragsgegenstand",), art=_V,
                 auftraggeber=(r"Name und Anschrift",)),
        Liste("/service/ausschreibungen/vergebene-auftraege/sonstige-auftraege/", r'<h3 class="paragraph h3" id="vergebener-auftrag',
                 bereich=(r"id-content-first-column", r"</main>|<footer"), titel=(r"Art und Umfang der Leistung",), art=_V,
                 auftraggeber=(r"Name und Anschrift",)))),
    # 200 Stadt Rheinstetten (dvv, in STELLEN) „Ausschreibungen“: im Absatz „Ausschreibungen nach VOB“ nach „Vergebene Aufträge:“ je
    # Auftrag eine Zeilenfolge Titel, Verfahren, VOB, „Firma: …“ mit Anschrift und teils „Vergeben am TT.MM.JJJJ“ (Tag der Vergabe,
    # kein Veröffentlichungsdatum); Einträge durch Leerzeilen (``<br><br>``) getrennt. Die Ausschreibungen davor verweisen auf
    # Subreport. Welle 53 (03.12.2026)
    Stelle("rheinstetten.de", "Stadt Rheinstetten", "BW", (Liste(
        "/rathaus-und-service/buergerservice/ausschreibungen", r"<br>\s*<br>(?!\s*<br>)",
        bereich=(r"<strong>Vergebene Aufträge:</strong>", r"</p>"), art=_V, auftraggeber=()),)),
    # 101 civillent GmbH (Komm.ONE-Tochter, dvv, in STELLEN) „Erteilte Aufträge“: je Auftrag eine eigene Tabelle ohne Kopf (der Kopf
    # Verfahrensart | Art und Umfang der Leistung | Zeitraum der Leistungserbringung | Name des beauftragten Unternehmens steht in einer
    # Tabelle davor), deshalb je Zeile ein Block mit dem Titel aus der zweiten Zelle. Kein Veröffentlichungsdatum.
    # Welle 53 (03.12.2026)
    Stelle("civillent.de", "civillent GmbH", "BW", (Liste(
        "/ausschreibungen+und+vergaben/erteilte+auftraege", r"<tr>\s*<td>", bereich=(r"<h3[^>]*>Erteilte Aufträge</h3>", r"</article>"),
        titel_html=r"<td>(?:(?!</td>).)*</td>\s*<td>(.*?)</td>", art=_V, auftraggeber=()),)),
    # 205 Stadt Würselen (IONAS, in ZUSATZ["kommunal-ionas"]) „Ausschreibungen und Vergabe“, Abschnitt „Vergebene Aufträge“: je Auftrag
    # eine Überschrift „Vergebener Auftrag JJJJ-NNN: <Gegenstand>“ (Nummer teils mit Zeilenumbruch, einmal „Vergeber Auftrag“), dann
    # Auftraggeber, Inhalt und Link auf das Vergabeportal bzw. TED. Kein Datum, kein Auftragnehmer auf der Seite. Welle 53 (03.12.2026)
    Stelle("wuerselen.de", "Stadt Würselen", "NW", (Liste(
        "/rathaus-service/finanzen/ausschreibungen-und-vergabe/", r'<h3 class="paragraph h2[^"]*" id="verge',
        bereich=(r'id="vergebene-auftraege-', r"Ihr Kontakt"), titel_html=r"<h3[^>]*>(.*?)</h3>",
        titel_vorspann=r"Verge\w*\s+Auftrag\s+[^:]{3,25}:\s*", art=_V),)),
    # 204 Stadt Haren (Ems) (NOLIS, in ZUSATZ["kommunal-nolis"]) „EX-Post Transparenz“: Aufklappkästen je Auftraggeber (Stadt Haren
    # (Ems), GEG Haren, Eurohafen Emsland; die beiden letzten derzeit ohne Aufträge), darin je Auftrag die Maßnahme (fett,
    # unterstrichen) und Verfahren, Auftragsgegenstand, Auftragnehmer, Auftragserteilung (Tag des Auftrags, kein
    # Veröffentlichungsdatum), Volumen. Titel „Maßnahme – Auftragsgegenstand“, Auftraggeber aus dem Kasten. Welle 53 (03.12.2026)
    Stelle("haren.de", "Stadt Haren (Ems)", "NI", (Liste(
        "/wirtschaft-und-bauen/ausschreibungen/ex-post-transparenz/", r"<p><strong><u>", bereich=(r"nolis_content", r"history\.back"),
        rubrik=r'<span class="manager_titel"[^>]*>.*?</a>', titel_zusatz=r"Auftragsgegenstand", ende=r"</div>",
        pflicht=r"Auftragnehmers?\s*:", art=_V, auftraggeber=(), auftraggeber_rubrik=((r"Auftraggeber\s+(.+)", r"\1"),)),)),
    # 209 Stadt Wilhelmshaven (NOLIS, in ZUSATZ["kommunal-nolis"]) „Ausschreibungen + Vergaben“: nur der dritte Kasten „Nachträgliche
    # Veröffentlichung von beschränkten Ausschreibungen und Verhandlungsvergaben“, je Eintrag ein NOLIS-Textbaustein (Titel, Datum als
    # „7. Oktober 2026“, Text mit „Vergabebekanntmachung gemäß §30 UVgO“, „Auftragnehmer:“ bzw. nur TED-Link). Auftraggeber im Text ist
    # der Eigenbetrieb TBW. Welle 53 (03.12.2026); Welle 54: das Datum mit Monatsnamen als Veröffentlichung (``datum_lang``, nicht in
    # der Quell-ID)
    Stelle("wilhelmshaven.de", "Stadt Wilhelmshaven", "NI", (Liste(
        "/rathaus-verwaltung/ausschreibungen-vergaben/", r'<div class="style2 managerbox block-textbaustein',
        bereich=(r'title="Nachträgliche Veröffentlichung von beschränkten', r'<aside id="info"'), art=_V, auftraggeber=(),
        auftraggeber_text=((r"Technische Betriebe Wilhelmshaven|^Auftraggeber:\s*TBW\b", "Technische Betriebe Wilhelmshaven"),),
        datum_muster=r"^\d{1,2}\.\s*[A-Za-zäÄ]+\s+20\d\d$", datum_lang=True),)),
    # 210 Stadt Fürstenwalde/Spree (Verwaltungsportal, in ZUSATZ["kommunal-verwaltungsportal"]) „Vergebene Aufträge“: Abschnitte
    # Lieferungen/Dienstleistungen (§ 30 UVgO, derzeit leer) und Bauleistungen (§ 20 Abs. 3 VOB/A); je Auftrag ein Aufklappkasten
    # (``details``) mit Verfahren, Gegenstand, Ort, Umfang, Zeitraum, Auftragnehmer und „veröffentlicht: TT.MM.JJJJ“.
    # Welle 53 (03.12.2026)
    Stelle("fuerstenwalde-spree.de", "Stadt Fürstenwalde/Spree", "BB", (Liste(
        "/seite/699748/vergebene-auftr%C3%A4ge.html", r'<details class="ds-wrap-collabsible">',
        bereich=(r"<h1>Vergebene Aufträge", r'id="content_footer"'), datum_muster=r"^veröffentlicht:\s*\d{1,2}\.\d{1,2}\.\d{4}", art=_V, auftraggeber=()),)),
    # --- Welle 53 (03.12.2026): Unternehmen, Landesbetriebe und Einrichtungen mit eigener Liste (Gruppe f_sonstige) ---
    # Entsorgungsbetriebe Lübeck (LYNET Content Manager) „Bekanntmachungen“: je Vergabe eine Überschrift „Information zur Auftragsvergabe
    # vom TT.MM.JJJJ“ mit einer Aufzählung (Auftraggeber, beauftragtes Unternehmen, Verfahren, Art und Umfang, Zeitraum), gruppiert nach
    # „Bekanntmachungen <Monat> JJJJ“. Das Datum der Überschrift ist nicht sicher die Veröffentlichung (der Eintrag vom 14.01.2026 steht
    # unter März): es bleibt in der Quell-ID, der Host gehört nach ``OHNE_DATUM``. „Information zu Vollmachten …“ passt nicht auf den Kopf
    Stelle("entsorgung.luebeck.de", "Entsorgungsbetriebe Lübeck", "SH", (Liste(
        "/ueber_uns/aktuelles/bekanntmachungen.html", r"<h3>[^<]{0,12}Information zur Auftragsvergabe", titel=(r"Art und Umfang der Leistung",),
        datum_muster=r"^Information zur Auftragsvergabe vom \d{1,2}\.\d{1,2}\.\d{4}", pflicht=r"beauftragten Unternehmens", ende=r"</ol>",
        art=_V),), www=False),
    # Landesbetrieb für Straßenbau Saarland (Government Site Builder, saarland.de) „Vergebene Aufträge“ (§ 20 Abs. 3 VOB/A, § 30 UVgO):
    # Absatzfolge je Vergabe, Kopf ``<p class="accordionheadline">`` (der erste ``startaccordion``), Felder Auftraggeber (lange Beschriftung
    # mit Telefon und E-Mail), Verfahren, Auftragsgegenstand, Ort/Zeitraum, Unternehmen, am Ende nur Monat und Jahr (kein Datum).
    # Gleichnamige Titel (Trassengutachten, Geotechnischer Bericht) bekommen „-2“
    Stelle("saarland.de", "Landesbetrieb für Straßenbau Saarland (LfS)", "SL", (Liste(
        "/lfs/DE/aktuelles/vergebene_auftraege", r'<p class="(?:startaccordion|accordionheadline)">',
        bereich=(r"Vergebene Aufträge \(Zuschläge\)", r"Fusszeilennavigation|<footer|</main>"), ende=r"</div>",
        pflicht=r"beauftragten Unternehmens", art=_V, auftraggeber=()),)),
    # Hamburg Verkehrsanlagen GmbH „Bekanntmachung über vergebene Aufträge“: eine Tabelle (Vergabe/Referenznummer, Auftragsgegenstand,
    # Vergabeart, Auftragnehmer, Datum) seit 07/2024, die Schaltfläche „Weitere Ausschreibungen anzeigen“ blendet nur ein (alle 73 Zeilen
    # im HTML). Zeile mit Auftragnehmer „Aufhebung“ fällt weg. Die Spalte „Datum“ ist unbeschriftet (Zuschlag oder Veröffentlichung?):
    # Vorschlag ``OHNE_DATUM``, damit sie nur in der Quell-ID bleibt
    Stelle("hhva.de", "Hamburg Verkehrsanlagen GmbH", "HH", (Liste(
        "/vergaben/vergebene-auftraege2", r"Auftragnehmer", tabelle=True, titel=(r"Auftragsgegenstand",),
        pflicht=r"^Auftragnehmer:(?!\s*Aufhebung)", art=_V, auftraggeber=()),)),
    # Staatliche Bau- und Liegenschaftsverwaltung MV „Vergebene Aufträge“: Akkordeon je Vergabe (Knopf mit Vergabe-Nr. und „Objekt, Gewerk |“),
    # darin eine Definitionsliste (Vergabe-Nr., Veröffentlicht, Verfahrensart, Auftraggeber = SBL-Amt, Art und Umfang, Ort, Zeitraum,
    # beauftragtes Unternehmen). „Veröffentlicht:“ steht als eigene Zeile, das Datum allein darunter (erste Zeile nur mit Datum)
    Stelle("sbl-mv.de", "Staatliche Bau- und Liegenschaftsverwaltung Mecklenburg-Vorpommern", "MV", (Liste(
        "/vergebene-auftr%C3%A4ge+2400++1024038", r'<div class="card-header"', bereich=(r'id="accordionVergabe"', r"</main>|<footer"),
        titel_html=r'<span class="button-subtitle">(.*?)</span>', titel_nachspann=r"\s*\|\s*$", datum_muster=r"^\d\d\.\d\d\.\d{4}$",
        pflicht=r"^Beauftragtes Unternehmen", art=_V),)),
    # Bayerisches Landesamt für Umwelt „Ausschreibungen“, Abschnitt „2. Ex-Post-Transparenz gem. § 30 Abs. 1 UVGO“: Tabelle (Vergabeart,
    # Art der Leistung / Leistungszeitraum, Auftragnehmer und Anschrift), rollierend; kein Datum
    Stelle("lfu.bayern.de", "Bayerisches Landesamt für Umwelt", "BY", (Liste(
        "/ausschreibungen/index.htm", r"Auftragnehmer und Anschrift", tabelle=True, bereich=(r"Ex-Post-Transparenz", r"<h2>3\.|</main>"),
        titel=(r"Art der Leistung / Leistungszeitraum",), art=_V, auftraggeber=()),)),
    # Abfallwirtschaftsbetrieb Unstrut-Hainich-Kreis „Aktuelle Vergabebekanntmachungen“ (Baukasten, Akkordeon): je Vergabe „Information
    # nach § 30 Abs. 1 UVgO über die Erteilung eines Auftrages“ mit Vergabenummer „NAT n/2026 LD“, Verfahren, Leistung, Unternehmen; kein Datum
    Stelle("abfallwirtschaft-uhk.de", "Abfallwirtschaftsbetrieb Unstrut-Hainich-Kreis", "TH", (Liste(
        "/vergabebekanntmachungen", r'<li class="accordion-item">', bereich=(r"Aktuelle Vergabebekanntmachungen", r"</main>|<footer"),
        ende=r"</ul>", pflicht=r"^Beauftragte", art=_V, auftraggeber=()),)),
    # Weltkulturerbe Völklinger Hütte „Ausschreibungen“, Abschnitt „Informationen gemäß § 20 (3) VOB/A bzw. § 30 (1) UVgO über vergebene
    # Aufträge“: je Vergabe ein Absatz mit Zeilenumbrüchen (Auftragnehmer, Verfahren, Gegenstand, Monat Jahr); der Gegenstand ist die dritte
    # Zeile. Die übrigen Abschnitte (§ 19 Abs. 5 VOB/A) sind ex ante und derzeit leer
    Stelle("voelklinger-huette.org", "Weltkulturerbe Völklinger Hütte – Europäisches Zentrum für Kunst und Industriekultur GmbH", "SL", (Liste(
        "/de/ueber-uns/ausschreibungen/", r"<p>", bereich=(r"vergebene Aufträge im Rahmen", r"</div>"),
        titel_html=r"^<p>(?:[^<]*<br\s*/?>){2}([^<]*)<br", ende=r"</p>", ausschluss=r"keine Informationen vorhanden", art=_V,
        auftraggeber=()),), www=False),
    # Studierendenwerk Rostock-Wismar „Ausschreibungen“: Rubriken „Aktuelle Ausschreibungen“ und „Vergebene Ausschreibungen“ (h2), je
    # Eintrag Überschrift (h5), Beschreibung und „Bezuschlagter Bieter & Auftragswert“; kein Datum
    Stelle("stw-rw.de", "Studierendenwerk Rostock-Wismar", "MV", (Liste(
        "/de/studierendenwerk/ausschreibungen.html", r"<h5>", bereich=(r"<h2>Aktuelle Ausschreibungen</h2>", r"<footer"), rubrik=r"<h2>[^<]*</h2>",
        titel_nachspann=r"\s*\(Ausschreibung gemäß\s+[^)]*\)\s*$", art_muster=((r"^Vergebene", _V), (r"^Aktuelle", _A)),
        auftraggeber=()),)),
    # Bundesamt für Justiz (Government Site Builder) „Ausschreibungen“: nach „Das Bundesamt für Justiz hat folgende Aufträge vergeben:“
    # je eine Tabelle „Vergabebekanntmachungen nach § 30 UVgO“ und „… nach § 39 VgV“ (Datum, Bezeichnung); das Datum ist das der
    # Vergabebekanntmachung. Die Tabelle „Ausgeschriebene Forschungsvorhaben“ darüber (Verweis auf evergabe-online) bleibt außen vor
    Stelle("bundesjustizamt.de", "Bundesamt für Justiz", "NW", (Liste(
        "/DE/Service/Ausschreibungen/Ausschreibungen_node.html", r"Bezeichnung", tabelle=True, bereich=(r"hat folgende\s*(?:<[^>]+>)?\s*Aufträge", r"</main>"),
        titel=(r"Bezeichnung",), ausschluss=r"Derzeit keine", art=_V, auftraggeber=()),)),
    # Hallesche Verkehrs-AG „Vergebene Aufträge“: je Vergabe Überschrift „Vergabenummer: A JJJJ/n“, „Auftragsgegenstand: …“ und ein PDF
    # (Begleitdatei); kein Datum. Sektorenauftraggeber; Ausschreibungen (TED) auf der Elternseite
    Stelle("havag.com", "Hallesche Verkehrs-AG (HAVAG)", "ST", (Liste(
        "/service-infos-themen/geschaeftskunden/ausschreibungen/vergebene-auftraege", r"<h3[^>]*>\s*Vergabenummer:", titel=(r"Auftragsgegenstand",),
        ende=r"</main>", art=_V, auftraggeber=()),), www=False),
    # === Welle 54 (04.12.2026) ===
    # 084 Stadtwerke Neustadt in Holstein „Ausschreibung“, Abschnitt „Vergebene Aufträge“: die Tabelle steht spaltenweise (Elementor
    # „price-table“, je Spalte Kopf und Werte als Aufzählung: Ort der Ausführung, Vergabeordnung, Verfahrensart, Auftragsgegenstand,
    # beauftragtes Unternehmen), gelesen über ``spalten_bloecke``. Ein leerer Wert (``&nbsp;``) ist eine leere Zelle; kein Datum.
    # Die Spalten „beabsichtigte beschränkte Ausschreibungen“ darunter sind derzeit leer
    Stelle("swnh.de", "Stadtwerke Neustadt in Holstein", "SH", (Liste(
        "/unternehmen/ausschreibung/", r"elementor-price-table", bereich=(r">\s*Vergebene Aufträge\s*<", r"beabsichtigte beschr"),
        spalten_bloecke=(r'<div class="elementor-price-table">.*?</ul>', r"__heading[^>]*>(.*?)<", r"<li\b[^>]*>(.*?)</li>"),
        titel=(r"Auftragsgegenstand",), art=_V, auftraggeber=()),)),
    # === Kommunen ohne Spur in der Datenbank (Befund 14.12.2026) ===
    # VG Heldburger Unterland „Vergebene Aufträge“: Veröffentlichungsmodul des Verwaltungsportals wie Lühe (Tabelle Ausgabe | Erschienen |
    # Download; die Dateien nur per Formular). Je Zeile „Mitteilung über erfolgte Auftragsvergabe - <Maßnahme>“, „Erschienen“ ist das Datum
    Stelle("vg-heldburgerunterland.de", "Verwaltungsgemeinschaft Heldburger Unterland", "TH", (Liste(
        "/veroeffentlichung/typ/2433", r"Ausgabe", tabelle=True, titel=(r"Ausgabe",), datum_muster=r"^Er\s?schie\s?nen:.*",
        titel_vorspann=r"Mitteilung über erfolgte Auftragsvergabe\s*-\s*", titel_nachspann=r"\s*\([\d.,]+\s*[kKM]B\).*$", art=_V,
        auftraggeber=()),)),
    # Lauterstein „Vergabebekanntmachungen gemäß § 30 UVgO“: TYPO3-Akkordeon wie Schluchsee, je Auftrag eine Tabelle (Auftraggeber,
    # beauftragtes Unternehmen, Auftragssumme, Datum des Zuschlags, Vergabeart). Das Datum des Zuschlags ist keine Veröffentlichung
    Stelle("lauterstein.de", "Stadt Lauterstein", "BW", (Liste(
        "/rathaus-verwaltung/vergabebekanntmachungen-gemaess-30-uvgo", r'<div class="accordion-item card"',
        bereich=(r'<div class="accordion"', r"TYPO3SEARCH_end"), art=_V, auftraggeber=()),)),
    # === Kommunen 15.12.2026: Vergaben als Text ohne Links (Hirsch & Wölfl bzw. TYPO3), Seiten vom 14.12. und 15.12. gleich ===
    # Beimerstetten „Vergabebekanntmachungen“: je vergebenem Auftrag (§ 20 Abs. 3 VOB/A) eine Überschrift mit dem Gegenstand, darunter
    # Auftraggeber, beauftragtes Unternehmen, Verfahrensart, Art und Umfang, Zeitraum; kein Datum
    Stelle("beimerstetten.de", "Gemeinde Beimerstetten", "BW", (Liste(
        "/rathaus-service/vergabebekanntmachungen", r'<h2 class="\s*hw_content__first_title">', bereich=(r"TYPO3SEARCH_begin", r"TYPO3SEARCH_end"),
        art=_V),)),
    # Grünsfeld „Veröffentlichung nach § 20 Abs. 3 VOB/A über erteilte Aufträge“: je Monat eine Überschrift („März 2026“), darunter je
    # Auftrag ein Absatz (Verfahren, Auftragsgegenstand, beauftragtes Unternehmen, „Veröffentlichung: <Monat Jahr>“). Monat ohne Tag ist
    # kein Datum der Veröffentlichung; Auftraggeber (Stadt) steht nur im Vorspann
    Stelle("gruensfeld.de", "Stadt Grünsfeld", "BW", (Liste(
        "/rathaus-service/ausschreibungen", r"<p>\s*<strong>\s*gewähltes Vergabeverfahren:", bereich=(r"TYPO3SEARCH_begin", r"TYPO3SEARCH_end"),
        titel=(r"Auftragsgegenstand",), ende=r"</p>", art=_V, auftraggeber=()),)),
    # Weissach im Tal „Aktuelle Ausschreibungen“: je Eintrag die Verfahrensart als Listenpunkt (Beschränkte Ausschreibung, Freihändige
    # Vergabe), darunter Zuständige Behörde, Ort der Ausführung, Art und Leistungsumfang, Ausführungszeitraum, Angebotsfrist: die Angaben
    # der Ankündigung nach § 20 Abs. 4 VOB/A (ex ante). Ist der Auftrag vergeben, steht „Vergabe an: <Firma>, <PLZ Ort>“ darunter (ex
    # post). Kein Datum der Veröffentlichung (die Frist ist keins). Zwei Einträge stehen doppelt (Feuerwehr Außenanlagen, Schlosserarbeiten)
    # und bekommen „-2“
    Stelle("weissach-im-tal.de", "Gemeinde Weissach im Tal", "BW", (Liste(
        "/rathaus-service/ausschreibungen-und-vergabe", r'<ul class="list-normal">\s*<li>\s*(?:<p>\s*)?<strong>',
        bereich=(r"TYPO3SEARCH_begin", r"TYPO3SEARCH_end"), ende=r"</p>\s*</div>", titel=(r"Art und Leistungsumfang",),
        art_text=((r"^Vergabe an:\s*\S", _V),), art=_P, auftraggeber=()),)),
    # Fronreute „Ausschreibung nach VOB“: eine öffentliche Ausschreibung als Fließtext (allgemeine Überschrift, Baumaßnahme, Art und
    # Umfang mit dem Gewerk, Eröffnungstermin); „Fronreute, 10.06.2026“ am Ende ist die Unterschrift (Quell-ID, keine Veröffentlichung)
    Stelle("fronreute.de", "Gemeinde Fronreute", "BW", (Liste(
        "/rathaus-service/verwaltung/ausschreibung-nach-vob", r'<h2 class="\s*hw_content__first_title">',
        bereich=(r"TYPO3SEARCH_begin", r"TYPO3SEARCH_end"), titel=(r"Baumaßnahme",), titel_zusatz=r"Art und Umfang der Bauleistungen",
        art=_A, auftraggeber=()),)),
    # Brand-Erbisdorf „Vergaben der Stadt“ (WordPress, Elementor): je Vorhaben ein Textbaustein, fetter Titel, darunter „Die Stadt
    # Brand-Erbisdorf beabsichtigt die Vergabe …“. Mit Ausschreibungsunterlagen auf evergabe.de bzw. Angebotsabgabe ist es die
    # Ausschreibung, ohne sie (Angebotseinholung, „Bei Interesse wenden Sie sich …“) die Ankündigung. Viele Einträge von 2022–2024;
    # „(Stand: …)“ ist kein Datum der Veröffentlichung. Der Hausverkauf (Altes Rathaus Langenau) und der Vorspann sind keine Vergaben
    Stelle("brand-erbisdorf.de", "Stadt Brand-Erbisdorf", "SN", (Liste(
        "/stadt/vergaben/", r'<div class="elementor-element elementor-element-\w+ elementor-widget elementor-widget-text-editor"',
        bereich=(r"<!-- PAGE CONTENT : begin -->", r"<!-- PAGE CONTENT : end -->"), ende=r"</div>\s*</div>", titel_vorspann=r"Vorhaben:\s*",
        ausschluss=r"zum Verkauf|^Die Stadt Brand-Erbisdorf veröffentlicht", art_text=((r"Ausschreibungsunterlagen|Angebotsabgabe|Veröffentlichung erfolgt auf", _A),),
        art=_P, auftraggeber=()),)),
    # Oststeinbek „Vergabe von öffentlichen Aufträgen“ (TYPO3), Akkordeon „Erfolgte Vergaben“: Kopf = Gegenstand, darin der Monat und eine
    # Tabelle a)–f) nach der Legende der Seite (Auftraggeber, Unternehmen, Verfahren, Leistung, Zeitraum, Vergabedatum). Monat und
    # Vergabedatum sind keine Veröffentlichung. „Aktuelle Ausschreibungen“ darunter verweist auf subreport und bleibt außen vor
    Stelle("oststeinbek.de", "Gemeinde Oststeinbek", "SH", (Liste(
        "/buergerservice-politik/informationen-bekanntmachungen/vergabe-von-oeffentlichen-auftraegen", r'<li class="content-accordion--item"',
        bereich=(r">\s*Erfolgte Vergaben\s*</h3>", r'<h2 class="ceHeader\s*">\s*Aktuelle Ausschreibungen|</main>'), art=_V, auftraggeber=()),)),
    # Tittmoning „Öffentliche Ausschreibungen“: je Ausschreibung ein Aufklapper (h3) mit den Ausschreibungsdetails einer Plattform
    # (AV-Nummer, „Veröffentlichungsdatum:“, Vergabenummer, Angebotsfrist) und dem Ausschreibungstext. Das Veröffentlichungsdatum ist
    # ausdrücklich; „Information nach § 20 Abs. 4 VOB/A über eine beabsichtigte Beschränkte Ausschreibung“ ist die Ankündigung
    Stelle("tittmoning.de", "Stadt Tittmoning", "BY", (Liste(
        "/verwaltung/stadtverwaltung/ausschreibungen/", r'<h3 class="fulltexth2 beefup__head">', bereich=(r'<div class="beefup', r'<section class="ki-faq|</main>|<footer'),
        datum_muster=r"^Veröffentlichungsdatum\s*:?\s*\d{1,2}\.\d{1,2}\.\d{4}",
        art_text=((r"§\s*20\s*Abs\.\s*4\s*VOB|beabsichtigte\s+Beschränkte\s+Ausschreibung", _P),), auftraggeber=()),)),
    # VG Kindelbrück „Ausschreibung nach VOB/A“ (IONAS), Abschnitt „Informationen nach § 20 Abs. 3 VOB/A“: je vergebenem Auftrag eine
    # Tabelle Feld | Wert (Auftraggeber, Vergabe-Nr., Vergabeart, Ausführungszeitraum, Art und Umfang, beauftragtes Unternehmen); die
    # Gemeinde vor dem Gegenstand („Gemeinde Kindelbrück - "…"“) ist die Auftraggeberin. Kein Datum
    Stelle("vg-kindelbrueck.de", "Verwaltungsgemeinschaft Kindelbrück", "TH", (Liste(
        "/buerger-verwaltung/verwaltung/ausschreibung-nach-vob-a/", r'<div class="table-scroll">',
        bereich=(r"Informationen nach (?:§|&sect;)\s*20 Abs\. 3 VOB/A", r"</main>|<aside\b"), ende=r"</table>", titel=(r"Art und Umfang der Leistung",),
        titel_vorspann=r'(?:Gemeinde|Stadt)\s+[^"\-–]+?\s+[-–]\s*"?', titel_nachspann=r'"(?:\s*geplanter Baubeginn\b.*)?\s*$', art=_V, auftraggeber=(),
        # Zeilenumbruch im Quelltext der Zelle („Gemeinde⏎Kindelbrück“) trennt die Zeile
        auftraggeber_text=((r"^Auftraggeber:\s*Gemeinde\s+Kindelbrück\b", "Gemeinde Kindelbrück"),)),)),
    # Flecken Bovenden „Auftragsvergaben aktuell“ (NOLIS): Aufklapper „Auftragsvergaben - § 20 Abs. 3 VOB/A“ und „… § 30 Abs. 1 UVgO“, je
    # Vergabe ein fetter Absatz mit der Maßnahme („… Stand: 04/2026“, Monat ohne Tag, gehört nicht in den Titel) und eine Aufzählung
    # (Auftragsgegenstand, Ort, Vergabeart, Auftragnehmer, Auftraggeber). Dieselbe Maßnahme hat mehrere Gewerke: der Titel trägt den
    # Auftragsgegenstand. „Stand TT.MM.JJJJ“ unter dem Abschnitt gilt für die Liste, nicht für den Eintrag
    Stelle("bovenden.de", "Flecken Bovenden", "NI", (Liste(
        "/portal/seiten/auftragsvergaben-aktuell-900000194-25410.html?rubrik=900000009",
        r"<p[^>]*>\s*<strong>(?:(?!</p>).)+?</strong>\s*</p>\s*<ul", bereich=(r'class="managerboxmain"', r"<h2[^>]*>\s*Navigation|</main>|<footer"),
        ende=r"</ul>", titel_nachspann=r"\s*Stand:?\s*\d{1,2}/\d{4}\s*$", titel_zusatz=r"Auftragsgegenstand", art=_V),)),
    # Schrozberg „Ausschreibungen und Bekanntmachungen“ (WordPress, TablePress; Befund 16.12.2026): Tabelle „Aktuelle Vergaben“ unter
    # „Aktuell wurden folgende Aufträge vergeben:“, je Auftrag Datum | Gewerk | Firma (63 Zeilen bis 12/2023 zurück). Das Datum ist
    # ohne Erklärung (Tag der Vergabe oder der Meldung), deshalb keine Veröffentlichung (OHNE_DATUM). Die Rubriken „Öffentliche“ und
    # „Beschränkte Ausschreibungen“ darüber sind zurzeit leer bzw. eine Datei (WP File Download) und bleiben außen vor
    Stelle("schrozberg.de", "Stadt Schrozberg", "BW", (Liste(
        "/ausschreibungen/", r"Firma", tabelle=True, bereich=(r">\s*Aktuelle Vergaben\s*</h2>", r"<h2\b|</main>|<footer"), titel=(r"Gewerk",),
        titel_vorspann=r"Vergabe\s+", pflicht=r"^Firma:\s*\S", art=_V, auftraggeber=(), unternehmen=(r"Firma",)),), www=False),
    # Neuenstadt am Kocher „Vergaben“ (TYPO3, Befund 16.12.2026): je Auftrag Absätze Ansprechpartner, Vergabeverfahren,
    # Auftragsgegenstand, Ort der Ausführung, Unternehmen, getrennt durch eine Sternchenzeile; kein Datum. Aufträge des Zweckverbands
    # Wasserversorgung Unteres Kochertal stehen mit auf der Seite
    Stelle("neuenstadt.de", "Stadt Neuenstadt am Kocher", "BW", (Liste(
        "/buergerservice-verwaltung/ausschreibungen-vergabe/vergaben", r"<p>\s*<strong>\s*Ansprechpartner\s*(?:</strong>\s*)?:",
        bereich=(r"TYPO3SEARCH_begin", r"TYPO3SEARCH_end"), ende=r"<p>\s*\*{10,}", titel=(r"Auftragsgegenstand",), pflicht=r"^Unternehmen\s*:",
        art=_V, auftraggeber=(), unternehmen=(r"Unternehmen",),
        auftraggeber_text=((r"Zweckverband Wasserversorgung Unteres Kochertal", "Zweckverband Wasserversorgung Unteres Kochertal"),)),)),
    # Weilheim an der Teck „Informationen über vergebene öffentliche Aufträge“ (TYPO3, Befund 16.12.2026): je Auftrag eine hervorgehobene
    # Zeile mit dem Gegenstand, darunter Unternehmen und Ausführungszeitraum (kein Datum der Veröffentlichung)
    Stelle("weilheim-teck.de", "Stadt Weilheim an der Teck", "BW", (Liste(
        "/rathaus-gemeinderat/ausschreibungen/informationen-ueber-vergebene-oeffentliche-auftraege", r'<p>\s*<span class="text-highlight">',
        bereich=(r"TYPO3SEARCH_begin", r"TYPO3SEARCH_end"), titel_nachspann=r"\s*:\s*$", art=_V, auftraggeber=(),
        unternehmen_zeile=((None, r"^(?P<n>[^:]{3,120},\s*\d{5}\s+[A-ZÄÖÜ][^:]*)$"),)),)),
    # Trochtelfingen „vergebene Aufträge“ (cEasy ohne cNews-Liste, wie Stadtwerke Metzingen hier; Befund 16.12.2026): Aufklappliste wie
    # Reutlingen, Kopf = Maßnahme, darin „Dokumentation nach § 20 Abs. 3 VOB/A“ mit Auftraggeber, Verfahren, Auftragsgegenstand und
    # beauftragtem Unternehmen bzw. einer Tabelle Gewerk | Unternehmen. Kein Datum. Die Ausschreibungen stehen auf vergabeportal-bw.de
    Stelle("trochtelfingen.de", "Stadt Trochtelfingen", "BW", (Liste(
        "/de/Rathaus/Aktuelles/vergebene-Auftraege-", r'<div\b[^>]*class="cCore_swapList ', bereich=(r"<h1>vergebene Auftr", r"</article>|</main>"),
        titel_html=r'class="cCore_swapListHeadline">(.*?)</label>', art=_V, auftraggeber=(),
        unternehmen_zeile=((r"^Auftragsgegenstand\s*:\s*Name des beauftragten Unternehmens\s*$", r"^[^:]{3,80}:\s+(?P<n2>[A-ZÄÖÜ0-9].*)$"),
                           (None, r"^[-–]\s*(?P<n>[^,:]{3,80},[^:]*\b\d{5}\s+[A-ZÄÖÜ].*)$"))),)),
    # Studierendenwerk Stuttgart „Ausschreibungen“, Abschnitt „Vergebene Aufträge“ (TYPO3, 20.12.2026): je Auftrag eine Überschrift
    # „<Jahr> <Maßnahme>“ und vier Spalten Auftraggeber, Leistung, Vergabeverfahren, Beauftragtes Unternehmen; kein Datum außer dem Jahr.
    # „Aktuelle Ausschreibungen“ darüber ist leer und verweist sonst auf bund.de und dtvp.de (beide angebunden)
    Stelle("studierendenwerk-stuttgart.de", "Studierendenwerk Stuttgart AöR", "BW", (Liste(
        "/ueber-uns/ausschreibungen", r"<p>\s*<strong>\s*Auftraggeber:", bereich=(r"<h2>\s*Vergebene Auftr", r"TYPO3SEARCH_end|<footer"),
        rubrik=r"<h2>\s*20\d\d\s[^<]*</h2>", titel=(r"Leistung",),
        titel_html=r"Leistung:\s*</strong>\s*</p>\s*<(?:p|ul)>(.*?)</(?:p|ul)>", titel_rubrik=True, rubrik_vorspann=r"20\d\d\s+", rubrik_im_text=True,
        ende=r'<div\b[^>]*class="[^"]*frame-type-mqlayout_spacer', pflicht=r"^Beauftragte[s]? Unternehmen", art=_V, auftraggeber=()),)),
)

# --- Welle 39 (29.11.2026): Textblock-Seiten von Stellen anderer Kennungen ---
# Keine Stelle steht in zwei Kennungen. Veröffentlicht eine Stelle neben ihrer Liste (Links, Meldungen) auf einer Nachbarseite als
# Text oder Tabelle, liest ihre eigene Kennung auch diese Seite (``kommunal_zusatz``): Rohdatei und Parser wie hier, Quelle ist die
# Kennung der Stelle
ZUSATZ: dict[str, tuple[Stelle, ...]] = {
    "kommunal-hirsch-woelfl": (
        # Oberreichenbach: je Maßnahme ein Kasten (Maßnahme, Auftraggeber, Verfahren, Ort), darin je Gewerk „Auftragsgegenstand: …“ und
        # „Auftragnehmer: …“; kein Datum
        Stelle("oberreichenbach.de", "Gemeinde Oberreichenbach", "BW", (Liste(
            "/bauen-gewerbe/bauvergaben/auftragsvergaben", r"<p><strong>Auftragsgegenstand:", bereich=(r"TYPO3SEARCH_begin", r"TYPO3SEARCH_end"),
            titel=(r"Auftragsgegenstand",), titel_rubrik=True, rubrik=r'<h2 class="frame-title">(?:(?!<h2|Auftragsgegenstand:|</main>).)*',
            rubrik_gruppe=(r"von Bauaufträgen\s+(?!Auftraggeber)(.+?)\s+Auftraggeber:", r"Ort der Ausführung:\s*(.+)$"), rubrik_im_text=True,
            ende=r"</div>", art=_V, auftraggeber=()),)),
        # Langenbrettach: je Maßnahme eine Überschrift, je Gewerk ein Listenpunkt „… an die Firma … zum Angebotspreis von …“
        Stelle("langenbrettach.de", "Gemeinde Langenbrettach", "BW", (Liste(
            "/leben-wohnen/bauen/erteilte-auftraege", r"<li><i class=.hw_list__icon", bereich=(r"TYPO3SEARCH_begin", r"TYPO3SEARCH_end"),
            titel_rubrik=True, rubrik_im_text=True, schluessel_pruefsumme=True, rubrik=r'<h2 class="[^"]*hw_content__first_title">.*?</h2\s*>', ende=r"</li>",
            titel_nachspann=r"\s+(?:an die Firma\b|–\s*beschränkte Vergabe\b).*$", pflicht=r"\b(?:Firma|Fa\.)\s", art=_V, auftraggeber=()),)),
    ),
    "kommunal-ionas": (
        # Stadt Schenefeld, Archive der Zuschläge (Bau, Liefer/Dienst): Textblöcke ab „Auftraggeber:“ mit beauftragtem Unternehmen
        Stelle("stadt-schenefeld.de", "Stadt Schenefeld", "SH", tuple(Liste(
            f"/rathaus/verwaltung/vergabemitteilungen/{p}/", r'<p class="paragraph">\s*(?:<strong>)?\s*Auftraggeber\b',
            bereich=(r'id="vergabemitteilungen[^"]*"', r"</main>|<footer|<aside"), titel=(r"Art und Umfang der Leistung",), titel_nachspann=r"\s*:$",
            pflicht=r"^Beauftragtes Unternehmen", ende=r'<h\d\b|<div class="xhtmlcomponent component-sectionDivider', art=_V, auftraggeber=())
            for p in ("zuschlag-bauleistungen/archiv-zuschlag-bauleistungen", "zuschlag-vergaben/archiv-zuschlag-vergaben"))),
    ),
    "kommunal-ikiss": (
        # Welle 40 (Befund der Recherche, 01.12.2026): Ahrensburg „Vergebene Aufträge nach VOB“ und „… UVgO“ als Textblöcke (102), ohne Datum
        Stelle("ahrensburg.de", "Stadt Ahrensburg", "SH", (Liste(
            "/Bürger-Stadt/Aktuelles/Öffentliche-Ausschreibungen/", r'<ol class="\s*ikiss-ordered-list">\s*<li><strong>Auftraggeber',
            bereich=(r'class="toggler-title">\s*Vergebene Auftr', r"<footer|</main>"), titel=(r"(?:\d\.\s*)?Auftragsgegenstand",),
            pflicht=r"beauftragtes Unternehmen", art=_V, auftraggeber=()),)),
    ),
    "kommunal-ies": (
        # Welle 40: Braunschweig „Auftragsvergaben“ (bisher als Dateiliste gelesen, dort ohne Treffer); „Auftrag vom“ ist kein Datum der
        # Veröffentlichung
        Stelle("braunschweig.de", "Stadt Braunschweig", "NI", (Liste(
            "/politik_verwaltung/bekanntmachungen/ausschreibungen/auftragsvergaben.php", r'<h2 class="bs-headline--paragraph">',
            bereich=(r"bs-expost-list", r"</main>|<footer"), pflicht=r"^Auftragnehmer", ende=r"</dl>", art=_V, auftraggeber=()),)),
    ),
    "kommunal-typo3": (
        # Iserlohn „Vergebene Aufträge“: je eine Tabelle VOB/A und UVgO; der Stadtbetrieb (Anstalt) vergibt selbst
        Stelle("iserlohn.de", "Stadt Iserlohn", "NW", tuple(Liste(
            f"/veroeffentlichungen/oeffentliche-ausschreibungen/vergebene-auftraege-{p}/a", r"Auftragnehmer", tabelle=True,
            titel=(r"Auftragsgegenstand", r"Art und Umfang der Leistung"), art=_V, auftraggeber=(),
            auftraggeber_text=((r"^Ausschreibender Bereich:\s*Märkischer Stadtbetrieb Iserlohn/Hemer", "Märkischer Stadtbetrieb Iserlohn/Hemer"),))
            for p in ("vob", "vol"))),
        # Bestwig (23.12.2026, Abgleich der fehlenden Ausschreibungen): „Öffentliche Ausschreibung“ als Aufklappliste ohne Datei, je
        # Maßnahme ein Kasten mit Liefer- und Leistungsort, Einreichungsfrist, Bindefrist und Anforderung der Unterlagen per E-Mail
        # („Errichtung eines Kunstrasenkleinspielfeldes …“, 18.12.2026); kommunal-typo3 liest auf derselben Seite nur die PDFs
        Stelle("bestwig.de", "Gemeinde Bestwig", "NW", (Liste(
            "/verwalten/verwaltung/ausschreibung", r'<h0 class="accordion-header"',
            bereich=(r'<h2 class="element-header ">\s*Öffentliche Ausschreibung\s*</h2>', r'<div id="c\d+" class=" frame|<footer|</main>'),
            art=_A, auftraggeber=()),), www=False),
    ),
    "kommunal-contao": (
        # SWG Schweinfurt „Offenes Verfahren / Öffentliche Ausschreibung“ (20.12.2026): je Gewerk Veröffentlichung und Angebotsfrist
        # (``<time>``, mit Uhrzeit), Maßnahme mit Gewerk und Ort; alle Links zeigen nur auf die Startseite von vergabe.bayern.de. Die
        # Vergaben stehen auf den Nachbarseiten mit Detailseiten (``kommunal_links.CONTAO``). „Fremd-Bestand“: für andere Eigentümer
        Stelle("swg-schweinfurt.de", "Stadt- und Wohnbau GmbH Schweinfurt", "BY", (Liste(
            "/de/offenes-verfahren", r'<div class="announcement item', bereich=(r'class="mod_announcementlist', r'id="col_left"|<footer|</main>'),
            titel_html=r"<h3\b[^>]*>(.*?)</h3>", titel_orte_html=r'</h3>\s*<div\b[^>]*>(.*?)</div>', rubrik=r"<h2>[^<]*</h2>",
            ende=r'<div class="item__more">', schluessel_pruefsumme=True,
            datum_muster=r"^\d{1,2}\.\s*[A-Za-zä]+\s+20\d\d", datum_lang=True,
            frist_html=r'</time>\s*-\s*<time datetime="([^"]+)"', art=_A, auftraggeber=(),
            auftraggeber_rubrik=((r"Fremd-?\s?[Bb]estand", "Stadt- und Wohnbau GmbH Schweinfurt (für Dritte)"),)),)),
    ),
    "kommunal-wordpress": (
        # Wittichenau „Auftragsvergaben“: Textblöcke „Information … nach § 20 Abs. 3 VOB/A“ bzw. „Bekanntmachung …“ mit nummerierten Angaben
        Stelle("wittichenau.de", "Stadt Wittichenau", "SN", (Liste(
            "/vergaben/", r"<p>\s*<(?:b|strong)>\s*(?:Information|Bekanntmachung)\b", bereich=(r'<main id="main"', r"</main>|<footer"),
            titel=(r"3\. Auftragsgegenstand",), titel_zusatz=r"4\. Ort der Ausführung", art=_V, auftraggeber=()),), www=False),
    ),
    "kommunal-nolis": (
        # Wedemark: je eine Tabelle UVgO und VOB/A; „Auftrag vom“ ist der Auftrag, „Ablauf Bekanntgabe“ das Ende des Aushangs
        Stelle("wedemark.de", "Gemeinde Wedemark", "NI", (Liste(
            "/portal/seiten/vergabebekanntmachung-ex-post-transparenz--918000164-20051.html", r"Name des beauftragten Unternehmens", tabelle=True,
            titel=(r"Art und Umfang der Leistung", r"Auftragsgegenstand"), pflicht=r"^Name des beauftragten", art=_V, auftraggeber=()),)),
        # Wurster Nordseeküste „Ex-Post-Transparenz“: Tabelle (2021/2022); „Vergabedatum“ ist der Auftrag
        Stelle("gwnk.de", "Gemeinde Wurster Nordseeküste", "NI", (Liste(
            "/rathaus-buergerservice/buergerservice/veroeffentlichungen/vergaben/ex-post-transparenz/", r"Vergabenummer", tabelle=True,
            titel=(r"Auftragsgegenstand",), titel_zusatz=r"Ort der Bauausführung", pflicht=r"^Name und Ort des Auftragnehmers", art=_V, auftraggeber=()),)),
    ),
    "kommunal-sonstige": (
        # Welle 45 (02.12.2026): Dörpen „Ex-Post-Transparenz“, je Auftrag ein Absatz mit Bauort und Maßnahme und eine Tabelle darunter
        # (die Ex-ante-Dateien derselben Seite liest die Dateiliste)
        Stelle("doerpen.de", "Samtgemeinde Dörpen", "NI", (Liste(
            "/Aktuelles/Oeffentliche-Ausschreibungen/Ex-Post-Transparenz.htm", r"<p>Auftraggeber:", bereich=(r'class="pagetitle">Ex-Post', r"<h1>Ex-Ante"),
            titel=(r"Baumaßnahme",), pflicht=r"Auftragnehmers", art=_V, auftraggeber=(r"Auftraggeber",)),)),
        # Malsch „Bekanntmachung vergebener Aufträge“ (Reiter): Überschrift je Auftrag, darunter Auftraggeber, Verfahren, Auftragnehmer
        Stelle("malsch.de", "Gemeinde Malsch", "BW", (Liste(
            "/bauen-und-umwelt/ausschreibungen", r"<h2 class=\"c-h2 basecontent-sub-heading", bereich=(r"Bekanntmachung vergebener Auftr", r"</main>|<footer"),
            ende=r"</table>", pflicht=r"^Auftragnehmer", art=_V, auftraggeber=()),)),
        # Lohne „Information über aktuell laufende Ausschreibungen“ (23.12.2026, Abgleich der fehlenden Ausschreibungen): je Ausschreibung
        # ein Kasten „<Vergabenummer> <Gegenstand>“ mit Link auf das Deutsche Ausschreibungsblatt (dort IP-Sperre, ``docs/sperren.md``; der
        # Link wird nicht abgerufen) und einem Datum ohne Beschriftung, das in der Zukunft liegt (kein Veröffentlichungsdatum, keine
        # sicher benannte Frist – bleibt leer). Bisher kamen diese Einträge über dab-kommunal; seit dessen Sperre fehlten sie
        # (S-LOHNE-PS-2026-0021). Die vergebenen Aufträge derselben Seite liest kommunal-sonstige.
        Stelle("lohne.de", "Stadt Lohne (Oldenburg)", "NI", (Liste(
            "/Buergerservice/Ausschreibungen.htm", r'<div class="butterfly_container teaser_element',
            bereich=(r"aktuell laufende Ausschreibungen</h2>", r"Per Feed abonnieren|Informationen über vergebene Auftr|</main>"),
            art=_A, auftraggeber=()),)),
    ),
    "kommunal-ceasy-bw": (
        # Reutlingen „Vergebene Aufträge“ (Ausschreibungen dort sind Artikel, diese Seite trägt den Text in Aufklapplisten): Datum des
        # Artikels, Maßnahme und Gewerk kursiv, Auftraggeber Stadt oder SER
        Stelle("reutlingen.de", "Stadt Reutlingen", "BW", (Liste(
            "/de/Rathaus/Aktuelles/Ausschreibungen/Vergebene-Auftraege", r'<div\b[^>]*class="cCore_swapList ', bereich=(r"<h1>Vergebene Auftr", r"</article>|</main>"),
            titel_html=r"<em>(.*?)</em>", titel_nachspann=r"\s*-?\s*Vergabe(?:\s*Nr\.)?\s*\d+/\d+.*$", art=_V, auftraggeber=(),
            auftraggeber_text=((r"^SER Stadtentwässerung Reutlingen", "SER Stadtentwässerung Reutlingen"),)),)),
    ),
    "kommunal-weblication": (
        # Landkreis Emsland „Auftragsvergaben (Ex-Post-Transparenz)“: je Auftrag eine Tabelle, erste Zeile „Maßnahme | …“
        Stelle("emsland.de", "Landkreis Emsland", "NI", (Liste(
            "/de/buerger-und-behoerde/fb30/Auftragsvergaben.php", r'<table class="default">', bereich=(r"Auftragsvergaben \(Ex-Post", r"<footer|</main>"),
            titel=(r"Maßnahme",), pflicht=r"Name des beauftrag", ende=r"</table>", art=_V, auftraggeber=()),), www=False),
    ),
}
NACH_HOST = {s.host: s for s in STELLEN}
_ALLE_NACH_HOST = NACH_HOST | {s.host: s for stellen in ZUSATZ.values() for s in stellen}
QUELLE_NACH_HOST = {s.host: kennung for kennung, stellen in ZUSATZ.items() for s in stellen}


def stelle_und_liste(seiten_url: str) -> tuple[Stelle, Liste]:
    stelle = _ALLE_NACH_HOST.get(host_kurz(seiten_url))
    if stelle:
        for liste in stelle.listen:
            if unquote(liste.pfad) == _pfad(seiten_url):
                return stelle, liste
    raise ValueError(f"{KENNUNG}: {seiten_url} ist keine angebundene Vergabeseite")


def zerlegen(qid: str) -> tuple[Stelle, Liste]:
    seite, raute, _ = qid.partition("#")
    host, _, pfad = seite.partition("/")
    if not raute or host not in _ALLE_NACH_HOST:
        raise LookupError(f"{qid}: keine Quell-ID von {KENNUNG} (<host><Pfad>#<Eintrag>)")
    stelle = _ALLE_NACH_HOST[host]
    liste = next((l for l in stelle.listen if unquote(l.quell_pfad or l.pfad) == "/" + pfad), None)
    if liste is None:
        raise LookupError(f"{qid}: keine angebundene Vergabeseite von {stelle.name}")
    return stelle, liste


def listen_der_quell_id(qid: str) -> list[tuple[Stelle, Liste]]:
    """Alle Seiten, auf denen der Eintrag stehen kann (mit ``quell_pfad``: Hauptseite und Archiv)."""
    stelle, liste = zerlegen(qid)
    if not liste.quell_pfad:
        return [(stelle, liste)]
    return [(stelle, l) for l in stelle.listen if l.quell_pfad == liste.quell_pfad]


# --- Adapter ------------------------------------------------------------------------------------


# Listen, die die Quelle entfernt hat: nicht mehr abrufen, Stelle und Liste bleiben für den Reparse stehen.
# Befund 13.12.2026 (Nachtläufe 10.–12.12., live geprüft): Stadtwerke Nordhausen haben die Website umgebaut, „Auftragsvergabe“
# gibt es nur noch für die Holding (alter Pfad leitet per 301 auf /holding/auftragsvergabe); Südharzwerke (eigene Domain
# suedharzwerke-nordhausen.de) und Parken antworten HTTP 404 und stehen nicht mehr in der Navigation
ENTFALLENE_LISTEN = frozenset({
    "https://www.stadtwerke-nordhausen.de/entsorgung/suedharzwerke/auftragsvergabe",
    "https://www.stadtwerke-nordhausen.de/verkehr/parken/auftragsvergabe",
    # Befund 17.12.2026 (Freigabe des Nutzers 17.12. zum Überspringen der Hinweisseite): Belgern-Schildau hat einen neuen NOLIS-Auftritt,
    # die alte Seite antwortet HTTP 404 („Datei nicht gefunden“, ohne Weiterleitung). Die Vorschaltseite („Neuer Internetauftritt
    # der Stadt Belgern-Schildau“, Link „Zur aufgerufenen Seite »“ mit ``?vs=1``) ist eine reine Hinweisseite ohne Bot-Prüfung;
    # Navigation und Schnellzugriffe der neuen Startseite führen keine Seite für Ausschreibungen oder Vergaben mehr
    # (Wirtschaft & Bauen: nur Publizitätspflichten, Abwasser, Projekt „ANK TABS“). Ein Eintrag im Bestand (zuletzt 21.11.)
    "https://www.belgernschildau.de/seite/303905/ausschreibungen.html",
})


class KommunalTextbloeckeAdapter(h.ListenAdapter):
    kennung = KENNUNG
    datei_endung = "zip"
    liste_sortiert = False
    listen_waechter = True
    abschnitte_einzeln = True

    def abschnitte(self) -> Iterable[str | None]:
        return [u for s in STELLEN for l in s.listen if (u := f"{s.basis}{l.pfad}") not in ENTFALLENE_LISTEN]

    def seiten(self, abschnitt: str | None, modus: Modus, seit: date | None) -> Iterator[list[h.Eintrag]]:
        _, liste = stelle_und_liste(abschnitt)
        antwort = h.ohne_hinweisseite(self.abrufer.get, abschnitt)
        h.antwort_pruefen(antwort, f"Vergabeseite {abschnitt}")
        yield [h.Eintrag(schluessel=b.schluessel, veroeffentlicht_am=veroeffentlichung(b.zeilen, liste.datum_muster, host_kurz(abschnitt), lang=liste.datum_lang),
                         daten={"seite": abschnitt, "block": b.fragment.decode("utf-8", "surrogateescape"),
                                "rubrik": b.rubrik.decode("utf-8", "surrogateescape") if b.rubrik is not None else None,
                                "kopf": b.kopf.decode("utf-8", "surrogateescape") if b.kopf is not None else None})
               for b in bloecke(antwort.content, abschnitt, liste)]

    def detail(self, eintrag: h.Eintrag) -> tuple[bytes, str, str]:
        d = eintrag.daten
        rubrik = d["rubrik"].encode("utf-8", "surrogateescape") if d.get("rubrik") is not None else None
        kopf = d["kopf"].encode("utf-8", "surrogateescape") if d.get("kopf") is not None else None
        return buendel(d["seite"], eintrag.schluessel, d["block"].encode("utf-8", "surrogateescape"), rubrik, kopf), d["seite"], eintrag.schluessel

    def einzel_url(self, qid: str, version: int | None = None) -> str:
        stelle, liste = zerlegen(qid)
        return f"{stelle.basis}{liste.pfad}"

    def einzel_laden(self, qid: str, version: int | None = None) -> tuple[bytes, str]:
        for stelle, liste in listen_der_quell_id(qid):
            for seite in self.seiten(f"{stelle.basis}{liste.pfad}", "full", None):
                for e in seite:
                    if e.schluessel == qid:
                        inhalt, url, _ = self.detail(e)
                        return inhalt, url
        raise LookupError(f"{qid}: auf der Vergabeseite nicht (mehr) veröffentlicht")

    def begleitdateien(self, inhalt: bytes, qid: str) -> list[bytes]:
        pdfs = []
        for url in pdf_links(inhalt):
            antwort = self.abrufer.get(url)
            if antwort.status_code in (404, 410):
                continue
            h.antwort_pruefen(antwort, f"Bekanntmachungs-PDF {qid}")
            if begleit.ist_pdf(antwort.content):
                pdfs.append(antwort.content)
        return pdfs

    def gesamtzahl(self) -> tuple[int, str, int]:
        schluessel = {e.schluessel for url in self.abschnitte() for seite in self.seiten(url, "full", None) for e in seite}
        return len(schluessel), f"Einträge der {len(list(self.abschnitte()))} Vergabeseiten von {len(STELLEN)} Stellen", 0

    @classmethod
    def parse(cls, rohdaten: bytes, abgerufen_am: datetime, quell_url: str, **kwargs) -> Bekanntmachung:
        return bekanntmachung_aus_zip(rohdaten, abgerufen_am, kwargs.get("veroeffentlicht_am"))


# --- Parser -------------------------------------------------------------------------------------


def _art(liste: Liste, rubrik: str, kopfzeile: str, titel: str, text: str, url: str) -> str:
    if kc.ex_post_beleg(titel, text):  # 24.11.2026: das Dokument selbst vor Liste und Rubrik
        return _V
    for muster, art in liste.art_text:  # Befund 15.12.2026 (Weissach im Tal)
        if re.search(muster, text, re.I | re.M):
            return art
    if liste.art:
        return liste.art
    for muster, art in liste.art_muster:
        if re.search(muster, rubrik, re.I | re.M) or re.search(muster, kopfzeile, re.I | re.M):
            return art
    # beauftragtes Unternehmen bzw. Auftragnehmer genannt: vergeben (vor „beabsichtigt“, Immendingen „§ 20 Abs. 4“)
    if re.search(r"beauftragte[sn]? Unternehmen|Auftragnehmer|Den Auftrag erhält|Erteilung eines Auftrag|vergebene[rn]? Auftr|Zuschlag(?:s)?erteilung", text, re.I):
        return _V
    return kc.bekanntmachungsart(titel, text, url, _A)


def bekanntmachung_aus_zip(rohdaten: bytes, abgerufen_am: datetime, veroeffentlicht_am: datetime | None = None) -> Bekanntmachung:
    seiten_url, schluessel, block, rubrik_html = entbuendeln(rohdaten)
    block = ohne_fuss(block)  # ältere Rohdateien enthalten beim letzten Block noch die Fußzeile
    stelle, liste = stelle_und_liste(seiten_url)
    kopf = kopf_aus(rohdaten)
    z = tabellen_zeilen(kopf, _ohne(block, liste), liste.spalten) if kopf is not None else zeilen(block)
    if not z:
        raise ValueError(f"{KENNUNG}: leerer Eintrag ({schluessel})")
    titel = _titel(liste, z, rubrik_html, block)
    if liste.rubrik_im_text and rubrik_html is not None:
        z = [*zeilen(rubrik_html), *z]
    # Volltext-Stichprobe 10.12.2026: angeschnittenes HTML an den Blockgrenzen (ITV Stormarn „role="listitem" data-id=…>“ …
    # „<div class="elementor-element …“, Werlte/Steinfeld „<!--“) und Seitenrahmen nach „zurück“ (Hessisch Oldendorf) gehören
    # nicht zum Volltext; Titel, Schlüssel und Felder lesen weiter die Zeilen des Blocks
    text = "\n".join(h.ohne_bedienraender(z) or z)
    rubrik = " ".join(zeilen(rubrik_html)) if rubrik_html is not None else ""
    if kopf is not None:  # Welle 18, Rest: bei Tabellen zählen die Spaltenköpfe zur Rubrik (Belm „Ausführungszeitpunkt“ = ex ante)
        rubrik = f"{rubrik} {' '.join(zellen(kopf))}".strip()
    art = _art(liste, rubrik, z[0], titel, text, seiten_url)
    name, adresse = None, None
    for muster in liste.auftraggeber:
        if w := wert(z, muster):
            teile = [t.strip() for t in w.split(",")]
            if re.search(r"[A-Za-zÄÖÜäöü]{3}", teile[0]) and not re.search(r"\bTel|@|\d{4,}", teile[0]):
                name, adresse = teile[0], h.adresse_aus_zeilen(teile[1:])
            break
    if liste.auftraggeber_rubrik and rubrik_html is not None and (kopftext := " ".join(zeilen(rubrik_html))):
        for muster, vorlage in liste.auftraggeber_rubrik:
            if m := re.match(muster, kopftext):
                name = m.expand(vorlage)
                break
    for muster, wer in liste.auftraggeber_text:
        if re.search(muster, text, re.M):
            name = wer
            break
    nummer = None
    for muster in NUMMER:
        if w := wert(z, muster):
            nummer = w
            break
    if not nummer and (m := wb.NUMMER_TEXT.search(text)):
        nummer = m.group(1).rstrip(".,")
    verfahren = wb._verfahren(wert(z, VERFAHREN_LABEL), text[:1500])
    ordnung = h.vergabeordnung(text[:1500])
    frist = kc._frist(text, r"Ablauf der Angebotsfrist|Angebotsfrist|Eingang der Angebote|Submission|Einreichungstermin|Eröffnungstermin|"
                     r"Einreichungsfrist") if art == _A else None  # 23.12.2026: Bestwig „Einreichungsfrist: Mittwoch, den 10.02.2027“
    if art == _A and liste.frist_html and (m := re.search(liste.frist_html.encode(), block, re.I | re.S)):
        frist = h.iso_zeitpunkt(m.group(1).decode()) or frist
    an = unternehmen_zeilen(liste, z) if art == _V else []  # 17.12.2026: beauftragte Unternehmen ohne allgemeine Beschriftung
    return h.bekanntmachung(
        rohdaten,
        quelle=QUELLE_NACH_HOST.get(stelle.host, KENNUNG),
        quell_id=schluessel,
        quell_url=seiten_url,
        abgerufen_am=abgerufen_am,
        bekanntmachungsart=art,
        titel=titel,
        auftraggeber_name=name or stelle.name,
        auftraggeber=adresse,
        referenznummer=nummer,
        verfahrensart=verfahren,
        verfahrensart_eforms=h.verfahrensart_eforms(verfahren),
        vergabeordnung=ordnung,
        auftragsart=wb._auftragsart(ordnung, titel, text[:800]),
        angebotsfrist=frist,
        veroeffentlicht_am=veroeffentlichung(z, liste.datum_muster, stelle.host, veroeffentlicht_am, lang=liste.datum_lang),
        volltext="\n".join([text, *an]) if an else text,  # am Ende: davor stehende Zeilen („Datum:“, „Ansprechpartner:“) hingen sonst am Namen
        volltext_quelle="seite",
        bundesland=stelle.land,
        land="DE",
    )


def bekanntmachung_aus_datei(rohdaten: bytes, abgerufen_am: datetime, veroeffentlicht_am: datetime | None = None) -> Bekanntmachung:
    return bekanntmachung_aus_zip(rohdaten, abgerufen_am, veroeffentlicht_am)
