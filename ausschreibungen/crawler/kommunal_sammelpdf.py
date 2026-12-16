"""Sammel-PDFs von Kommunen: eine Tabelle mit vielen vergebenen Aufträgen in einer Datei, Welle 32 (28.11.2026):
``kommunal-sammelpdf``.

Befund der Recherche-Sitzung (Notiz ``pdf-bausteine-2026-11-28.md``, Lücken-Liste ``klein-expost-bauwege-2026-11-27.md``,
Bauwege B „Sammel-PDF“ und C4): Kleinere Kommunen veröffentlichen die Ex-post-Information nach § 20 Abs. 3 VOB/A bzw.
§ 30 Abs. 1 UVgO als eine fortgeschriebene Liste („Stand 10.11.2026“, „3. Quartal 2026“) statt als Einzeldatei je Auftrag.
Die Familien der Linklisten nehmen davon nur die Datei als einen Eintrag. Dieser Baustein liest die Tabelle:

* je Stelle die Vergabeseite (``Stelle.pfad``) und darauf die Sammel-PDFs (``Stelle.link``: Regex auf „Adresse | Linktext“);
* je PDF die Tabellen mit ``importer.pdf_struktur._tabellen`` (PyMuPDF ``find_tables``, nur bei Tabellenraster);
* Kopf: die ersten Zeilen bis zur ersten Datenzeile, über mehrere Zeilen zusammengeführt (Hermeskeil „Name, Anschrift, …“
  über vier Zeilen); Spalten über Kopfwörter (``KOEPFE``), bei verschobenen Zellen fest je Stelle (``Stelle.spalten``,
  Mettlach); Folgeseiten ohne Kopf übernehmen den Kopf der vorigen Tabelle;
* je Zeile ein vergebener Auftrag: Titel aus Maßnahme, Gegenstand und „Art und Umfang“ (Nord-Elm: Bauvorhaben – Gewerk),
  Auftraggeber aus der Spalte (ohne Anschrift) bzw. die Stelle, Verfahren, Ort, beauftragtes Unternehmen (im Volltext).

Veröffentlichungsdatum nur, wenn die Spalte selbst eine Veröffentlichung nennt („online seit“, „eingestellt ab“: Ruwer, Mayen,
Hermeskeil UVgO; Korrektur 28.11.2026). Auftrags- und Zuschlagsdatum (Diepholz „Auftragsdatum“, Nord-Elm „Auftrag vom“ hinter
dem Schrägstrich, Speicher „Zuschlagserteilung“ als Monat) und der Stand der Datei sind keins: Das Feld bleibt leer, auch der
Ordnertag (Abruf) füllt es nicht; das Auftragsdatum steht im Volltext. Das Datum der Zeile gleich welcher Art dient nur zur
Auswahl: Zeilen ohne eigenes Datum zählen nur, wenn ihr Jahr ab ``JAHR_AB`` liegt (Vergabenummer „01-2026“, Jahr der Liste im
Linktext „Auftragsvergaben 2026“) oder die Stelle alle Zeilen dem Stand zuordnet (``Stelle.stand_fuer_alle``, Hermeskeil
VOB/A). Nicht angebunden: Großenkneten (19 Zeilen ohne Datum über mehrere Jahre; seit Welle 53 doch angebunden, die Liste vom
24.08.2026 führt nur laufende Maßnahmen), Butjadingen (Stelle schon in
``kommunal-verwaltungsportal``), Droyßiger-Zeitzer Forst und Weser-Aue (kein Tabellenraster, keine Linien je Zeile, Zellen über
mehrere Textzeilen verrutscht), Zetel (Text ohne Datum), HafenCity Hamburg (Quartals-PDFs nur als Bild, Texterkennung liest keine
reinen Scans).

Welle 54 (04.12.2026): Tabellen ohne vollständiges Raster über eine andere Strategie (``Stelle.strategie``, „lines_strict“), gekippte
Tabellen (``quer``), Spalten über feste x-Grenzen je Wort (``spalten_x``), ``<base href>`` der Vergabeseite, weitere Gruppen im
``textmuster`` und Hosts ohne www (``ohne_www``).

Quell-ID ``<host><Pfad der Vergabeseite>#<Prüfsumme>``; die Prüfsumme geht über Auftraggeber, Maßnahme, Gegenstand, Umfang,
Ort, Unternehmen, Nummer und Datumsspalte (nur Buchstaben und Ziffern), so behält dieselbe Zeile in einer neuen „Stand“-Datei ihre Quell-ID
(hat die Quelle den Text der Zeile geändert: ``Stelle.ids_alt``, 16.12.2026). Rohdatei: ZIP mit
``seite.url``, ``datei.url``, ``linktext.txt``, ``eintrag.txt`` (Quell-ID) und ``liste.pdf`` (unverändert).
"""

from __future__ import annotations

import hashlib
import html as html_modul
import io
import re
import zipfile
from collections.abc import Iterable, Iterator
from dataclasses import dataclass, field
from datetime import date, datetime
from urllib.parse import unquote, urljoin, urlsplit

from ausschreibungen.crawler import begleit
from ausschreibungen.crawler import html_hilfen as h
from ausschreibungen.crawler import kommunal_dvv as kd
from ausschreibungen.crawler.basis import Modus
from ausschreibungen.model.schema import Bekanntmachung

KENNUNG = "kommunal-sammelpdf"
ZIP_ZEIT = (2026, 1, 1, 0, 0, 0)
JAHR_AB = 2026
_V = "vergabebekanntmachung"

# Kopfwörter → Feld, in dieser Reihenfolge geprüft; je Feld zählt die erste Spalte
KOEPFE: tuple[tuple[str, str], ...] = (
    (r"Maßnahme", "massnahme"),
    (r"Auftragsgegenstand|Gegenstand|Projekt|Gewerk", "gegenstand"),  # Mayen „Auftragsgegenstand und Vergabenummer“
    (r"Vergabenummer|Vergabe-?Nr", "nummer"),
    (r"beauftragt|Auftragnehmer|Unternehmen", "unternehmen"),
    (r"Vergabeart|Vergabe-?\s*verfahren|Verfahrensart|^\s*(?:Gewähltes\s+)?Verfahren", "verfahren"),
    (r"Art und .*Umfang", "umfang"),
    (r"Ort der", "ort"),
    (r"Zeitraum", "zeitraum"),
    (r"datum|online seit|eingestellt ab|Zuschlagserteilung|Auftrag vom|ver[öo]ffentlicht\s+am", "datum"),  # Welle 54: WIRO, GFZ
    (r"Auftraggeber|Name,\s*Anschrift", "auftraggeber"),
)
KOPFWORT = re.compile("|".join(m for m, _ in KOEPFE) + r"|lfd\.?\s*Nr", re.I)
DATUM_ZELLE = re.compile(r"(?<!\d)(\d{1,2})\.\s?(\d{1,2})\.\s?(\d{4}|\d{2})(?!\d)")
DATUM_AM_ENDE = re.compile(r"/\s*(\d{1,2}\.\d{1,2}\.(?:\d{4}|\d{2}))\s*$")
MONATE = {m: i for i, m in enumerate(("januar", "februar", "märz", "april", "mai", "juni", "juli", "august", "september",
                                      "oktober", "november", "dezember"), start=1)}
MONAT_JAHR = re.compile(r"\b(" + "|".join(MONATE) + r")\s+(20\d\d)\b", re.I)
STAND = re.compile(r"Stand[:\s]*(\d{1,2}\.\s?\d{1,2}\.\s?(?:\d{4}|\d{2})|\d{1,2}\.\s*(?:" + "|".join(MONATE) + r")\s+20\d\d)", re.I)
JAHR_NUMMER = re.compile(r"(?:^|[-/ ])(20\d\d)(?:$|[-/ ])|^(?:\d{1,3})[-/](20\d\d)$")
VERFAHRENSWORT = re.compile(r"freih|beschr|öffentl|offen|verhandl|direkt|nicht\s*offen", re.I)
# 15.12.2026 (Bretten): Spalte „Veröffentlichung“ (nur über ``Stelle.koepfe`` als Datum zugeordnet)
VEROEFFENTLICHT_KOPF = re.compile(r"online\s+seit|eingestellt\s+ab|ver[öo]ffentlicht|Datum\s+der\s+Veröffentlichung|^\s*Ver[öo]ffentlichung\s*$", re.I)
AG_ENDE = re.compile(r",|\s+-\s+|\s\d{5}\b|\s+\S*(?:straße|strasse|str\.|gasse|platz|weg|ring|markt|allee)\s*\d", re.I)


@dataclass(frozen=True)
class Stelle:
    host: str
    name: str
    land: str
    pfad: str  # Vergabeseite
    link: str  # Regex auf „Adresse | Linktext“ der Sammel-PDFs
    spalten: tuple[tuple[str, int], ...] = ()  # feste Spaltenzuordnung (Feld, Index), wenn die Zellen verschoben sind
    stand_fuer_alle: str | None = None  # Regex auf den Linktext: Zeilen dieser Datei ohne Datum gehören zum Stand
    ausschluss: str | None = None  # Regex auf die Gegenstands-/Maßnahmenzelle: keine Auftragszeile
    koepfe: tuple[tuple[str, str], ...] = ()  # Welle 42: eigene Kopfwörter vor den allgemeinen (Cuxhaven: Ort = Maßnahme)
    silbentrennung: bool = False  # Welle 42 (Cuxhaven): getrennte Wörter in den Zellen („Auftragsgegen-/stand“) verbinden
    # Welle 42 (Forchheim): keine Tabelle, sondern Absätze; Regex auf den Text mit den Gruppen gegenstand, nummer, unternehmen
    textmuster: str | None = None
    eine_kopfzeile: bool = False  # Welle 44 (Laatzen): kurze Zeilen mit leerer Spalte („Maurerarbeiten | Firma |“) sind kein Kopf
    weitere: tuple[str, ...] = ()  # Welle 39 (29.11.2026, VG Speicher): weitere Vergabeseiten derselben Stelle mit eigenem Sammel-PDF
    # Welle 54 (04.12.2026): Tabellen ohne vollständiges Raster (nur waagrechte Linien oder Kästen) über eine andere Strategie von
    # ``find_tables`` lesen („lines_strict“: WIRO, GFZ); ``quer``: die Tabelle steht gekippt, Felder in Zeilen, Vergaben in Spalten
    # (Dataport, Querformat); ``ohne_www``: die Stelle hat keinen www-Host (konzern.wiro.de)
    strategie: str | None = None
    quer: bool = False
    ohne_www: bool = False
    # Welle 54 (Universität Hildesheim, Dezernat 1): Linien nur waagrecht und an den Rändern, ``find_tables`` liefert die Zeilen,
    # aber keine Spalten. Dann die Wörter je Zeile über feste linke Grenzen zuordnen: (Feld, x in pt, Kopf), Feld „-“ = übergehen.
    # ``spalten_x_datei``: nur für Dateien, deren „Adresse | Linktext“ dazu passt (andere Dateien derselben Stelle normal)
    spalten_x: tuple[tuple[str, float, str], ...] = ()
    spalten_x_datei: str | None = None
    # 16.12.2026 (Dataport): Prüfsummen von Zeilen, deren Text die Quelle in einer neuen Fassung geändert hat (oder die die alte
    # Fassung verwürfelt lieferte), auf die Prüfsumme der schon gespeicherten Zeile abbilden: (neu, alt). Sonst entstünde neben der
    # alten Zeile eine Dublette mit neuer Quell-ID
    ids_alt: tuple[tuple[str, str], ...] = ()

    @property
    def basis(self) -> str:
        return f"https://www.{self.host}" if not (self.host.startswith("www.") or self.ohne_www) else f"https://{self.host}"


STELLEN: tuple[Stelle, ...] = (
    # „Getätigte Auftragsvergaben – Ex-post-Transparenz Stand TT.MM.JJ“: Auftragsgegenstand (Bauvorhaben), Ort, Art und Umfang
    # (Gewerk), Zeitraum, „Vergabeart/Auftrag vom“ mit dem Datum hinter dem Schrägstrich; kein Auftragnehmer
    Stelle("samtgemeinde-nord-elm.de", "Samtgemeinde Nord-Elm", "NI", "/rathaus/ex-post-transparenz-1-1", r"Ex-post-Transparenz_Stand.*\.pdf"),
    # „Ex-Post-Transparenz-Liste 3. Quartal 2026“: Vergabeverfahren, Auftragsgegenstand, Ort, Auftragsdatum, Auftragnehmer
    Stelle("stadt-diepholz.de", "Stadt Diepholz", "NI", "/rathaus/aktuelles/auftragsvergaben/", r"\|\s*Ex-Post-Transparenz-Liste"),
    # je eine Liste VOB/A und UVgO mit Auftraggeber samt Anschrift und „online seit“
    Stelle("ruwer.de", "Verbandsgemeinde Ruwer", "RP", "/bauen-wirtschaft/ausschreibungen-vergaben/", r"vergebene-auftraege-gemaess-(?:20|30)-abs"),
    # „Übersicht der vergebenen Aufträge“: Vergabeart, Auftraggeber (VG/OG), Projekt/Gewerk/Leistung, Unternehmen, Monat
    Stelle("vg-speicher.de", "Verbandsgemeinde Speicher", "RP", "/aktuelles/ausschreibungen/vergebene-auftraege-bauleistungen/",
           r"vergebene-auftraege-gem\.-(?:20|30)", weitere=("/aktuelles/ausschreibungen/vergebene-auftraege-liefer-und-dienstleistungen/",)),
    # VOB/A-Liste ohne Datum je Zeile (Stand im Linktext), UVgO-Liste mit „online seit“ und Kopf über vier Zeilen
    Stelle("hermeskeil.de", "Verbandsgemeinde Hermeskeil", "RP", "/buerger-verwaltung/amtliche-veroeffentlichungen/ausschreibungen/",
           r"vergebene-auftraege-gemaess|vergebene Aufträge gemäß", stand_fuer_alle=r"20\s*Abs\.?\s*3\s*VOB"),
    # lfd. Nr., Auftraggeber, Verfahren, „Auftragsgegenstand und Vergabenummer“, Ort, Unternehmen, „eingestellt ab“
    Stelle("mayen.de", "Stadt Mayen", "RP", "/rathaus-buergerservice/verwaltung/ausschreibungen-vergaben/", r"vergebene-auftraege"),
    # Auftraggeber, Vergabenummer („01-2026“), Maßnahme und Ort, Verfahren, Gegenstand (Gewerk), Unternehmen; ohne Datum
    Stelle("uelsen.de", "Samtgemeinde Uelsen", "NI", "/wirtschaft-bauen/vergabewesen-und-ausschreibungen/", r"ex-post"),
    # „Liste Auftragsvergaben 2026 VOB A“ und „… UVgO“ (Jahr im Linktext); Kopf über zwei Zeilen, Zellen gegen den Kopf
    # verschoben (9 Spalten, davon 4 leer): Auftraggeber 0, Verfahren 1, Gegenstand 2 (Gewerk), Ort 5 (die Maßnahme:
    # „Freiwillige Ganztagsschule …“), Unternehmen 6; Anschriftzeilen des Auftraggebers laufen über den Seitenwechsel
    Stelle("mettlach.de", "Gemeinde Mettlach", "SL", "/leben-in-mettlach/bauen-und-wohnen/ausschreibungen/", r"Auftragsvergaben-20\d\d",
           spalten=(("auftraggeber", 0), ("verfahren", 1), ("gegenstand", 2), ("massnahme", 5), ("ort", 5), ("unternehmen", 6))),
    # Welle 42 (01.12.2026): je eine Liste VOB/A und UVgO, „Ort der Auftragsausführung“ nennt die Maßnahme, „Datum der Veröffentlichung“
    Stelle("cuxhaven.de", "Stadt Cuxhaven", "NI", "/wirtschaft-unternehmen/vergabe-oeffentlicher-auftraege.html",
           r"ffentlichung(?:%20| )(?:VOB_A|UVgO)_Stand", koepfe=((r"Ort der Auftragsausführung", "massnahme"),), silbentrennung=True),
    # Welle 44: Laatzen, eine Datei je Monat mit drei Tabellen (VOB beschränkt, VOB freihändig, UVgO), ohne Datum je Zeile
    Stelle("laatzen.de", "Stadt Laatzen", "NI", "/de/ausschreibungen.html", r"/veroeffentlichung_erteilter_auftraege", stand_fuer_alle=r"erteilter", eine_kopfzeile=True),
    # Forchheim: „Information über vergebene Direktaufträge“, eine Datei je Monat
    Stelle("forchheim.de", "Stadt Forchheim", "BY", "/rathaus-service/aktuelles/ausschreibungen-vergaben", r"/20\d\d-\d\d_Info[^|]*\.pdf",
           textmuster=r"(?P<gegenstand>[^\n]+(?:\n(?!\s*\n)[^\n]+)*?)\s*\nVergabe/Nr\.:?\s*(?P<nummer>[^\n]+?)\s*\nName u(?:\.|nd) Anschrift des "
                      r"Auftragnehmers:\s*(?P<unternehmen>[^\n]+(?:\n(?!\s*\n)[^\n]+)*)"),
    # Welle 52 (03.12.2026): Universität Hildesheim „Ex-Post-Transparenz“, die Listen des Dezernats 2 (Liefer- und Dienstleistungen,
    # je Jahr eine Datei mit Tabellenraster). Welle 54 (04.12.2026): auch die Listen des Dezernats 1 (Bau, „Ex-Post Transparenz 2026“,
    # Dateiname „…_Ex-Post.pdf“) ohne senkrechte Linien, über ``spalten_x`` (Auftragsdatum, Verfahren, Gegenstand, Volumen übergangen,
    # „Ort der Ausführung“ = Bauvorhaben als Maßnahme, Unternehmen). Das Auftragsdatum ist keine Veröffentlichung. Die Datei 2025
    # (nur Vergaben vor 2026, anderes Linienbild) bleibt außen vor
    Stelle("uni-hildesheim.de", "Stiftung Universität Hildesheim", "NI", "/dez1/ex-post-transparenz/",
           r"ExPost_20\d\d_Dezernat_2|_Ex-Post\.pdf \| Ex-Post Transparenz 20(?:2[6-9]|[3-9]\d)\b",
           spalten_x=(("datum", 40, "Auftragsdatum"), ("verfahren", 115, "Gewähltes Vergabeverfahren"), ("gegenstand", 200, "Auftragsgegenstand"),
                      ("-", 345, "Auftragsvolumen (ohne USt.)"), ("massnahme", 395, "Ort der Ausführung"),
                      ("unternehmen", 520, "Name des beauftragten Unternehmens")),
           spalten_x_datei=r"_Ex-Post\.pdf"),
    # Berliner Bäder-Betriebe „Bekanntmachung vergebene Aufträge“ (§ 20 Abs. 3 VOB/A, § 30 Abs. 1 UVgO): eine fortgeschriebene Datei,
    # Zeilen ohne Datum (nur Zeitraum der Leistung als Monat), sie gehören zum Stand der Datei
    Stelle("berlinerbaeder.de", "Berliner Bäder-Betriebe AöR", "BE", "/unternehmen/einkauf/ausschreibungen/", r"/vergebene_Auftraege/[^|]+\.pdf",
           stand_fuer_alle=r"."),
    # === Welle 53 (03.12.2026): 149 recherchierte Stellen mit eigener Liste (Lesung der Recherche-Sitzung, Gruppen a–f) ===
    # Hochschule Stralsund: Sammel-PDF „Informationen über vergebene Aufträge nach § 30 UVgO <Datum>“ (Tabelle mit Raster: Vergabeart,
    # Art und Umfang, Auftragnehmer, Zeitraum als Monat), fortgeschrieben als JJJJMMTT_Veroeffentlichung_Auftraege.pdf; Zeilen ohne
    # eigenes Datum gehören zum Stand der Datei. In einer Zeile hat die Quelle Gegenstand und Unternehmen vertauscht (Titel
    # „Nordstrom, Inh. J. Pietsch“, Unternehmen „Prüfung ortsfeste elektrische Anlagen“). Die Absätze neuer Vergaben unter dem PDF
    # bleiben außen vor: dieselbe Stelle steht nur in einer Kennung
    Stelle("hochschule-stralsund.de", "Hochschule Stralsund", "MV", "/host/aktuelles/oeffentliche-ausschreibungen/",
           r"/Veroeffentlichung_Auftraege/[^|]*\.pdf", stand_fuer_alle=r"vergebene Auftr"),
    # 049 Hochschule Albstadt-Sigmaringen „Finanzen und Beschaffung“: Link „vergebene Aufträge“ auf Vergebene_Auftraege_ab_25TEUR_<JJJJ>_<MM>.pdf
    # (Tabelle Auftraggeber, Unternehmen, Vergabeart, Art und Umfang, Zeitraum; „Stand: TT.MM.JJJJ“). Zeilen ohne Datum gehören zum Stand;
    # Auftraggeber immer die Hochschule (Spalte mit Trennstrich „Albstadt- Sigmaringen“)
    # Welle 53 (03.12.2026)
    Stelle("hs-albsig.de", "Hochschule Albstadt-Sigmaringen", "BW", "/hochschule/verwaltung/finanzen-und-beschaffung/",
              r"Vergebene_Auftraege_ab_25TEUR[^|]*\.pdf", stand_fuer_alle=r".",
              spalten=(("unternehmen", 1), ("verfahren", 2), ("umfang", 3), ("zeitraum", 4))),
    # 148 Nordwasser „Lieferantenportal“, Reiter „Vergebene Aufträge“: Link „Übersicht Stand <Datum>“ auf ein Sammel-PDF (Auftraggeber,
    # „Vergabe am“, Projektbezeichnung, Leistung, Verfahrensart, Vergabeordnung, Art der Leistung, Auftragnehmer). „Vergabe am“ ist kein
    # Veröffentlichungsdatum (nur Auswahl); Titel „Projektbezeichnung – Leistung“
    # Welle 53 (03.12.2026)
    Stelle("nordwasser.de", "Nordwasser GmbH", "MV", "/unternehmen/ueber-uns/lieferantenportal", r"\|\s*Übersicht Stand",
              spalten=(("datum", 1), ("massnahme", 2), ("gegenstand", 3), ("verfahren", 4), ("unternehmen", 7))),
    # IBA Hamburg „Vergaben“: „Abgeschlossene Vergaben“ als Halbjahres-PDF mit Tabellenraster (Datum, Vertragsgegenstand, Vergabeart,
    # Sitz der Firma, Ort der Ausführung, Auftragnehmer); das Datum der Zeile ist keine Veröffentlichung
    Stelle("iba-hamburg.de", "IBA Hamburg GmbH", "HH", "/de/aktuell/vergaben", r"/Vergaben/Vergabebekanntmachung-IBA-Hamburg[^|]*\.pdf"),
    # Wasserversorgung Sulinger Land „Ausschreibungen“: ein Sammel-PDF „Ex-Post-Veroeffentlichung<MM>-<JJJJ>.pdf“ (Name wechselt) mit
    # Tabellenraster (Auftraggeber, Verfahren, Ort, Gegenstand, Auftragnehmer), Zeilen ohne Datum gehören zum Stand der Datei
    Stelle("wv-sl.de", "Wasserversorgung Sulinger Land", "NI", "/ausschreibungen/", r"/Ex-Post-Veroeffentlichung[^|/]*\.pdf", stand_fuer_alle=r"."),
    # Engagement Global „Ausschreibungen“: „Vergebene Aufträge gemäß § 30 UVgO“ als Quartals-PDF (Monat als Zwischenzeile,
    # E-Vergabenummer EG-JJJJ-NNNN); die Zellen sind gegen den Kopf verschoben (feste Spalten). Der Link ist relativ zu
    # ``<base href="…/">``: deshalb die Kurzadresse /ausschreibungen (leitet auf /de/ausschreibungen), gegen die der relative Link
    # stimmt; Umlaut im Dateinamen zerlegt („Aufträge“)
    Stelle("engagement-global.de", "Engagement Global gGmbH", "NW", "/ausschreibungen", r"Vergebene_Auftra",
              spalten=(("nummer", 0), ("unternehmen", 2), ("verfahren", 5), ("umfang", 6), ("zeitraum", 7)), silbentrennung=True),
    # 215 Gemeinde Großenkneten (NOLIS) „Auftragsvergaben“: je ein fortgeschriebenes PDF „ex-ante“ und „ex-post“ (Download-Kennung je
    # Datei fest). Die Ex-post-Liste („Stand: TT.MM.JJJJ“, Tabellenraster) nennt Ort der Auftragsausführung, Auftragsgegenstand,
    # Unternehmen, Vergabegrundlage, Verfahren; kein Datum je Zeile, alle Zeilen gehören zum Stand der Datei (§ 20 Abs. 3 VOB/A:
    # sechs Monate). Am 28.11.2026 wegen „Zeilen ohne Datum über mehrere Jahre“ zurückgestellt; die Liste vom 24.08.2026 führt nur
    # laufende Maßnahmen (Rathauserweiterung, Grundschule, Pumptrack). Welle 53 (03.12.2026)
    Stelle("grossenkneten.de", "Gemeinde Großenkneten", "NI", "/rat-und-verwaltung/auftragsvergaben/", r"\|\s*ex-post\b",
              stand_fuer_alle=r"ex-post"),
    # --- Welle 53 (03.12.2026) ---
    # Thüringer Staatslotterie AöR „Ausschreibungen“, Abschnitt „Beendete Ausschreibungen“: ein PDF „Vergabeinformation nach § 30 UVgO“
    # (Dateiname „…-stand-TT.MM.JJJJ.pdf“, derzeit Stand 28.01.2026, 7 Seiten, 14 Vergaben aus 2025/2026). Kein Tabellenraster, sondern
    # Feldblöcke (Beschriftung über dem Wert): gelesen über ``textmuster`` (Gegenstand, beauftragtes Unternehmen; leere Nummer). „Datum:
    # Suhl, 28.01.2026“ ist die Unterschrift, kein Veröffentlichungsdatum; alle Zeilen gehören zum Stand der Datei
    Stelle("lotto-thueringen.de", "Thüringer Staatslotterie AöR", "TH", "/ueber-uns/ausschreibungen/ausschreibungen.html",
              r"vergabeinformation-nach-", stand_fuer_alle=r".",
              textmuster=r"(?s)Umfang der Leistung\n+(?P<gegenstand>.+?)\n+Beauftragtes\nUnternehmen\n+(?P<unternehmen>.+?)\n+Vergabeverfahren(?P<nummer>)"),
    # === Welle 54 (04.12.2026): Sammel-PDFs, die in Welle 53 an fehlenden Optionen scheiterten ===
    # 160 WIRO Wohnen in Rostock (Konzern-Website ohne www) „Vergebene Aufträge“: fortgeschriebene Liste „Stand_JJ-MM-TT_.pdf“ (8 Seiten,
    # veröffentlicht am, Auftraggeber = Konzerngesellschaft, Verfahren, Auftragsart, Gegenstand, Ort, Unternehmen) mit waagrechten Linien
    # ohne vollständiges Raster: ``lines_strict``. „veröffentlicht am“ ist die Veröffentlichung. Die Halbjahres-Archive 2019–2025 bleiben
    # außen vor (die laufende Liste reicht bis 07/2025 zurück)
    Stelle("konzern.wiro.de", "WIRO Wohnen in Rostock Wohnungsgesellschaft mbH", "MV", "/ausschreibungen-rechnungen/vergebene-auftraege.html",
           r"/Vergebene_Auftr[^/|]*/Stand_[^/|]*\.pdf", strategie="lines_strict", ohne_www=True),
    # 040 Dataport AöR „Vergabeverfahren“: „Gesamtliste Vergabebekanntmachung ab 25.000 Euro“ (11 Seiten Querformat, Felder in Zeilen,
    # Vergaben in Spalten: ``quer``); Auftragsdatum ist kein Veröffentlichungsdatum. Auftraggeber immer Dataport. Seit 10.12.2026 die
    # barrierefreie Fassung „…_barrierefreier.pdf“ als gewöhnliche Tabelle (Kopf in der ersten Zeile): ``quer`` kippt nur noch, wenn
    # der Kopf in der ersten Spalte steht (Befund 16.12.2026); die Quell-IDs bleiben, die Prüfsumme hängt nicht an der Lage.
    # Abgleich alte Liste (Stand 13.10., 72 Zeilen = Bestand) gegen neue (Stand 10.12., 78 Zeilen): 32 gleich, 40 entfallen,
    # 46 neu, davon 6 dieselbe Vergabe (Auftragsdatum, Unternehmen) mit geändertem Text: Wortfolge der alten, gedrehten Fassung
    # verwürfelt („Operativer Einkäufer für (m/w/d) Handelswaren“) bzw. Ort ergänzt (LeSS „Hamburg und Online“): ``ids_alt``
    Stelle("dataport.de", "Dataport AöR", "SH", "/vergabeverfahren/", r"vergabebekanntmachungen_ab_25\.000_euro[^/|]*\.pdf",
           strategie="lines_strict", quer=True, koepfe=((r"Ausführungs-?\s*ort", "ort"),),
           ids_alt=(("b6580d5d8141", "fcebc4f8a379"),  # Lizenz Roads Regio, 11.08.2026
                    ("cbe293601bc8", "151812a49970"),  # LeSS Grundlagen, 02.07.2026 (Ort ergänzt)
                    ("79c4d78a6088", "8d720f7f11cf"),  # Operativer Einkäufer Handelswaren, 24.09.2026
                    ("7da5319f0ddf", "15aebcaf9ed3"),  # Operativer Einkäufer Handelswaren, 25.09.2026
                    ("937f593c332b", "d160d26f1951"),  # Rahmenvertrag Zeiterfassungs- und Zutrittshardware, 07.10.2026
                    ("9fd9c15e6502", "910675a3163f"))),  # CPSA Advanced Level SWARC4AI, 13.08.2026
    # 045 GFZ Helmholtz-Zentrum für Geoforschung „Vergabebekanntmachungen und Ausschreibungen“: zwei Sammel-PDFs auf media.gfz.de
    # (§ 30 UVgO und § 20 Abs. 3 VOB/A) mit Spalte „veröffentlicht am“ (und „löschen am“), nur waagrechte Linien: ``lines_strict``
    Stelle("gfz.de", "GFZ Helmholtz-Zentrum für Geoforschung", "BB",
           "/ueber-uns/organisation/struktur/verwaltung/vergabebekanntmachungen-und-ausschreibungen",
           r"media\.gfz\.de/[^|]*(?:vergebene_Auftraege|Veroeffentlichung_VOB)[^|]*\.pdf", strategie="lines_strict"),
    # 122 Klinikum St. Georg Leipzig „Ausschreibungen“: „Übersicht vergebene Aufträge“ VOB und VOL („Stand: 30.09.2026“, Raster, Zeilen
    # ohne Datum gehören zum Stand). Die Links sind relativ zu ``<base href="https://www.sanktgeorg.de/">`` (seit Welle 54 beachtet)
    Stelle("sanktgeorg.de", "Klinikum St. Georg gGmbH", "SN", "/partner-einweiser/ausschreibungen.html", r"/Vergebene_Auftraege/[^|]*\.pdf",
           stand_fuer_alle=r"."),
    # 214 Landratsamt Schmalkalden-Meiningen „Ausschreibungen“: „Information nach Zuschlagserteilung erstes Halbjahr 2026“ ohne Raster,
    # Feldblöcke (Vergabeverfahren, Ort der Ausführung = Maßnahme, Auftragsgegenstand = Gewerk, Unternehmen) über ``textmuster`` mit den
    # seit Welle 54 möglichen Gruppen; Titel „Grundschule Vachdorf – Tiefbau“. Alle Zeilen gehören zum Halbjahr der Datei. Die
    # Jahreslisten 2023/2024 (Raster, vor 2026) bleiben außen vor
    Stelle("lra-sm.de", "Landratsamt Schmalkalden-Meiningen", "TH", "/veroeffentlichungen/ausschreibungen/",
           r"Vergabe-Information-nach-Zuschlagserteilung-(?:erstes|zweites)-Halbjahr-20\d\d", stand_fuer_alle=r"Halbjahr",
           textmuster=r"Vergabeverfahren:\s*\n\s*(?P<verfahren>[^\n]+?)\s*\n\s*Ort der Ausführung:\s*\n\s*(?P<massnahme>[^\n]+?)\s*\n\s*"
                      r"Auftragsgegenstand:\s*\n\s*(?P<gegenstand>[^\n]+?)\s*\n\s*Name des beauftragten Unternehmens:\s*\n\s*"
                      r"(?P<unternehmen>[^\n]+)(?P<nummer>)"),
    # Kommunen ohne Spur in der Datenbank (Befund 15.12.2026): Stadt Bretten „Ausschreibungen“, „Aktuelle Vergaben:“ als je ein PDF
    # „Beschränkte Vergaben <Jahr>“ und „Freihändige Vergaben <Jahr>“ (§ 20 Abs. 3 VOB/A, sechs Monate angezeigt). Querformat mit
    # Linien, aber ohne Raster für die Vorprüfung: Strategie „lines“. Spalten Auftraggeber, Vergabeart, Auftragsgegenstand, Ort der
    # Ausführung, Beauftragte Firma, „Veröffentlichung“ (= Veröffentlichung laut Quelle). Probe 15.12.2026: 4 + 45 Aufträge
    Stelle("bretten.de", "Stadt Bretten", "BW", "/stadt-rathaus-verwaltung/ausschreibungen",
           r"/(?:Beschr|Freih)[^/|]*?(?:%20| )Vergaben(?:%20| )20\d\d\.pdf", strategie="lines",
           koepfe=((r"^\s*Ver[öo]ffentlichung\s*$", "datum"),)),
)
NACH_HOST = {s.host: s for s in STELLEN}


# --- Tabellen lesen -----------------------------------------------------------------------------


@dataclass
class Zeile:
    werte: dict[str, str] = field(default_factory=dict)  # Feld → Zelltext
    koepfe: dict[str, str] = field(default_factory=dict)  # Feld → Spaltenkopf
    datum: date | None = None  # eigenes Datum der Zeile, gleich welcher Art (nur für Jahr und Auswahl)
    jahr: int | None = None  # Jahr ohne Datum (Vergabenummer, Monat)

    def wert(self, feld: str) -> str:
        return self.werte.get(feld, "")

    @property
    def veroeffentlicht(self) -> date | None:
        """Nur ein Datum, das die Liste selbst als Veröffentlichung nennt („online seit“, „eingestellt ab“). Auftrags- und
        Zuschlagsdatum (Diepholz, Nord-Elm, Speicher) und der Stand der Datei sind keins (Korrektur 28.11.2026)."""
        return self.datum if VEROEFFENTLICHT_KOPF.search(self.koepfe.get("datum", "")) else None

    @property
    def schluessel(self) -> str:
        # Auftraggeber und Ort gehören dazu: Mettlach vergibt dieselben „Planungsleistungen“ an dasselbe Büro für Abwasser-
        # und Wasserwerk; das Datum der Zeile (nicht der Stand) auch
        felder = ("auftraggeber", "massnahme", "gegenstand", "umfang", "ort", "unternehmen", "nummer", "datum")
        roh = "|".join(re.sub(r"[^0-9a-zäöüß]", "", self.wert(f).lower()) for f in felder)
        return hashlib.sha1(roh.encode()).hexdigest()[:12]


def _zelle(text: str | None, silbentrennung: bool = False) -> str:
    """Zelltext: Zeilenumbrüche weg, Trennstrich am Zeilenende verbunden („Leistungs- erbringung“ bleibt mit Leerzeichen)."""
    if silbentrennung:
        text = re.sub(r"(?<=[a-zäöüß])-\n(?=[a-zäöüß])(?!und\b|oder\b|bzw)", "", text or "")
    return h.norm((text or "").replace("\n", " ")) or ""


def _datum(text: str) -> date | None:
    m = DATUM_ZELLE.search(text)
    if not m:
        return None
    tag, monat, jahr = int(m.group(1)), int(m.group(2)), int(m.group(3))
    jahr = jahr + 2000 if jahr < 100 else jahr
    try:
        return date(jahr, monat, tag)
    except ValueError:
        return None


def _stand_text(text: str) -> date | None:
    m = STAND.search(text)
    if not m:
        return None
    wert = m.group(1)
    if d := _datum(wert):
        return d
    mm = re.match(r"(\d{1,2})\.\s*(\w+)\s+(20\d\d)", wert)
    if mm and mm.group(2).lower() in MONATE:
        return date(int(mm.group(3)), MONATE[mm.group(2).lower()], int(mm.group(1)))
    return None


def _ist_kopf(zeile: list[str], koepfe: tuple[tuple[str, str], ...] = ()) -> bool:
    gefuellt = [c for c in zeile if c]
    if not gefuellt or any(_datum(c) for c in gefuellt):
        return False

    # 15.12.2026 (Bretten): auch die eigenen Kopfwörter der Stelle zählen („Veröffentlichung“ enthält sonst ein Verfahrenswort)
    def kopfwort(c: str) -> bool:
        return bool(KOPFWORT.search(c)) or any(re.search(m, c, re.I) for m, _ in koepfe)

    if any(VERFAHRENSWORT.search(c) and not kopfwort(c) for c in gefuellt):
        return False
    return any(kopfwort(c) for c in gefuellt) or all(len(c) < 40 for c in gefuellt) and len(gefuellt) < len(zeile)


def _zuordnung(kopf: list[str], koepfe: tuple[tuple[str, str], ...] = ()) -> dict[str, int]:
    felder: dict[str, int] = {}
    for i, text in enumerate(kopf):
        for muster, feld in (*koepfe, *KOEPFE):
            if text and re.search(muster, text, re.I) and feld not in felder:
                felder[feld] = i
                break
    return felder


def _gekippt(daten: list[list[str]]) -> bool:
    """Steht die Tabelle gekippt (Kopf in der ersten Spalte statt in der ersten Zeile)? Bei Gleichstand (Folgeseite ohne Kopf)
    bleibt es beim Kippen wie vor dem 16.12.2026. Befund 16.12.2026 (Dataport): Die alte Gesamtliste (Ghostscript, Hochformat-
    Seiten mit gedrehtem Text) liefert die Felder in Zeilen (Kopfwörter 0 in der ersten Zeile, 5 in der ersten Spalte); die
    barrierefreie Fassung seit 10.12.2026 (Word, echtes Querformat) eine gewöhnliche Tabelle (5 zu 1). Gekippt wurde sie zu
    Unsinn ohne Kopf: 0 Einträge in den Nachtläufen ab 10./11.12."""
    in_zeile = sum(bool(KOPFWORT.search(c)) for c in daten[0])
    in_spalte = sum(bool(z and KOPFWORT.search(z[0])) for z in daten)
    return in_spalte >= in_zeile


def _rohtabellen(seite, silbentrennung: bool = False, strategie: str | None = None, quer: bool = False) -> list[list[list[str]]]:
    """Tabellen der Seite mit allen Spalten (``find_tables``, nur bei Tabellenraster wie ``pdf_struktur._tabellen``). Leere
    Hilfsspalten bleiben stehen, damit die Spaltennummern auf allen Seiten gleich sind (Mettlach: Folgeseiten ohne Kopf).
    Mit ``strategie`` (Welle 54) ohne Vorprüfung des Rasters; ``quer`` kippt die Tabelle (Zeile i = Spalte i), wenn der Kopf in
    der ersten Spalte steht (``_gekippt``, 16.12.2026)."""
    from ausschreibungen.importer import pdf_struktur as ps

    if strategie is None:
        senkrecht, waagrecht = ps._tabellenlinien(seite.get_drawings())
        if senkrecht < 3 or waagrecht < 3:
            return []
    try:
        gefunden = (seite.find_tables(strategy=strategie) if strategie else seite.find_tables()).tables
    except Exception:  # noqa: BLE001 - ohne Tabelle keine Zeilen
        return []
    tabellen = []
    for tab in gefunden:
        daten = [[_zelle(c, silbentrennung) for c in z] for z in tab.extract()]
        if quer and daten and _gekippt(daten):
            breite = max(len(z) for z in daten)
            daten = [[z[i] if i < len(z) else "" for z in daten] for i in range(breite)]
        daten = [z for z in daten if any(z)]
        if len(daten) >= 1 and max(len(z) for z in daten) >= 3:
            tabellen.append(daten)
    return tabellen


def _wort_tabellen(seite, grenzen: tuple[tuple[str, float, str], ...]) -> list[list[list[str]]]:
    """Zeilen aus ``find_tables`` (waagrechte Linien), Zellen aus den Wörtern über feste linke Grenzen (Welle 54). Ganze Wörter,
    anders als ``strategy="text"``, das Wörter an Spaltenrändern zerschneidet („Werni | gerode“)."""
    try:
        gefunden = seite.find_tables().tables
    except Exception:  # noqa: BLE001 - ohne Tabelle keine Zeilen
        return []
    woerter = seite.get_text("words")
    tabellen = []
    for tab in gefunden:
        hoehe = tab.bbox[3] - tab.bbox[1]
        daten = []
        for reihe in tab.rows:
            _, oben, _, unten = reihe.bbox
            if len(tab.rows) > 2 and unten - oben > hoehe / 2:
                continue  # Rahmen um die ganze Tabelle, keine Zeile
            zellen: list[list[tuple]] = [[] for _ in grenzen]
            for w in woerter:
                if oben <= (w[1] + w[3]) / 2 <= unten and w[0] >= tab.bbox[0] - 1:
                    i = max((j for j, (_, x, _) in enumerate(grenzen) if w[0] >= x), default=None)
                    if i is not None:
                        zellen[i].append(w)
            zeile = [h.norm(" ".join(w[4] for w in sorted(z, key=lambda w: (round(w[3] / 3), w[0])))) or "" for z in zellen]
            if any(zeile):
                daten.append(zeile)
        if daten:
            tabellen.append(daten)
    return tabellen


def tabellen_zeilen(pdf: bytes, stelle: Stelle, datei: str = "") -> list[Zeile]:
    """Auftragszeilen aller Tabellen des PDFs (``datei``: „Adresse | Linktext“, nur für ``Stelle.spalten_x_datei``)."""
    import pymupdf

    doc = pymupdf.open(stream=pdf, filetype="pdf")
    if stelle.textmuster:
        return _text_zeilen("\n".join(s.get_text() for s in doc), stelle)
    worte = bool(stelle.spalten_x) and (not stelle.spalten_x_datei or bool(re.search(stelle.spalten_x_datei, datei, re.I)))
    zeilen: list[Zeile] = []
    kopf: list[str] | None = None
    felder: dict[str, int] = {}
    if worte:
        kopf = [k for _, _, k in stelle.spalten_x]
        felder = {f: i for i, (f, _, _) in enumerate(stelle.spalten_x) if f != "-"}
    for seite in doc:
        roh = _wort_tabellen(seite, stelle.spalten_x) if worte else _rohtabellen(seite, stelle.silbentrennung, stelle.strategie, stelle.quer)
        for daten in roh:
            kopfzeilen = []
            while daten and _ist_kopf(daten[0], stelle.koepfe) and not (stelle.eine_kopfzeile and (kopfzeilen or not KOPFWORT.search(daten[0][0]))):
                kopfzeilen.append(daten.pop(0))
            if kopfzeilen and not worte:
                breite = max(len(z) for z in kopfzeilen)
                kopf = [" ".join(z[i] for z in kopfzeilen if i < len(z) and z[i]) for i in range(breite)]
                felder = dict(stelle.spalten) or _zuordnung(kopf, stelle.koepfe)
            if kopf is None or not felder:
                continue
            for z in daten:
                werte = {f: z[i] for f, i in felder.items() if i < len(z) and z[i]}
                zeile = Zeile(werte, {f: kopf[i] for f, i in felder.items() if i < len(kopf)})
                if not (zeile.wert("gegenstand") or zeile.wert("massnahme") or zeile.wert("umfang")):
                    continue
                if not (zeile.wert("unternehmen") or zeile.wert("verfahren")):
                    continue  # Hinweiszeile („Aktuell sind keine …“)
                # Mayen: „2026-11 Station Nettatal - Umrüstung …“ = Vergabenummer und Gegenstand in einer Zelle
                if not zeile.wert("nummer") and (m := re.match(r"^(20\d\d-\d{1,3})\s+(\S.*)$", zeile.wert("gegenstand"))):
                    zeile.werte["nummer"], zeile.werte["gegenstand"] = m.group(1), m.group(2)
                if stelle.ausschluss and re.search(stelle.ausschluss, zeile.wert("gegenstand") + zeile.wert("massnahme")):
                    continue
                zeile.datum = _datum(zeile.wert("datum")) or next(
                    (_datum(m.group(1)) for c in z if (m := DATUM_AM_ENDE.search(c))), None)
                if zeile.datum is None and (m := MONAT_JAHR.search(zeile.wert("datum"))):
                    zeile.datum = date(int(m.group(2)), MONATE[m.group(1).lower()], 1)
                if zeile.datum is None and (m := JAHR_NUMMER.search(zeile.wert("nummer"))):
                    zeile.jahr = int(m.group(1) or m.group(2))
                # Datum hinter dem Verfahren nicht im Verfahren behalten (Nord-Elm „öffentliche Ausschreibung / 01.04.26“)
                if v := zeile.wert("verfahren"):
                    zeile.werte["verfahren"] = DATUM_AM_ENDE.sub("", v).strip(" /")
                zeilen.append(zeile)
    return zeilen


# Felder, die ``Stelle.textmuster`` als benannte Gruppen liefern kann (Reihenfolge = Reihenfolge im Volltext); Welle 54: über
# gegenstand, nummer, unternehmen hinaus auch Maßnahme, Verfahren, Ort, Umfang, Zeitraum, Auftraggeber (Landratsamt Schmalkalden-
# Meiningen: „Ort der Ausführung“ nennt die Maßnahme, der Gegenstand nur das Gewerk)
_TEXT_KOEPFE = {"massnahme": "Maßnahme", "gegenstand": "Auftragsgegenstand", "nummer": "Vergabenummer",
                "unternehmen": "Auftragnehmer", "verfahren": "Vergabeverfahren", "ort": "Ort der Ausführung",
                "umfang": "Art und Umfang", "zeitraum": "Zeitraum", "auftraggeber": "Auftraggeber"}


def _text_zeilen(text: str, stelle: Stelle) -> list[Zeile]:
    """Forchheim: Absätze statt einer Tabelle; das Datum der Unterschrift („Forchheim, den 03.11.2026“) gibt nur das Jahr."""
    text = re.sub(r"[ \t]+\n", "\n", text)
    jahr = re.search(r"\bden\s+\d{1,2}\.\d{1,2}\.(20\d\d)", text)
    muster = re.compile(stelle.textmuster)
    koepfe = {f: k for f, k in _TEXT_KOEPFE.items() if f in muster.groupindex}
    return [Zeile({f: h.norm(m.group(f) or "") or "" for f in koepfe}, dict(koepfe), jahr=int(jahr.group(1)) if jahr else None)
            for m in muster.finditer(text)]


def stand_der_datei(pdf: bytes, url: str, linktext: str) -> date | None:
    """Stand der Liste: Linktext, Adresse, Text der ersten Seite („Stand: 27. Oktober 2026“), Änderungsdatum des PDFs."""
    import pymupdf

    for text in (linktext, unquote(url).replace("-", " ").replace("_", " ")):
        if d := _stand_text(text):
            return d
    doc = pymupdf.open(stream=pdf, filetype="pdf")
    if d := _stand_text(doc[0].get_text()[:3000]):
        return d
    m = re.match(r"D:(\d{4})(\d{2})(\d{2})", doc.metadata.get("modDate") or "")
    return date(int(m.group(1)), int(m.group(2)), int(m.group(3))) if m else None


def jahr_der_liste(linktext: str, url: str) -> int | None:
    m = re.search(r"Auftragsvergaben[\s_-]+(20\d\d)", f"{linktext} {unquote(url)}", re.I)
    return int(m.group(1)) if m else None


def ordnung_der_datei(pdf: bytes, linktext: str, url: str) -> str | None:
    import pymupdf

    text = f"{linktext} {unquote(url)} " + pymupdf.open(stream=pdf, filetype="pdf")[0].get_text()[:2000]
    vob = re.search(r"VOB[\s/_-]*A|20[\s.-]*Abs[\s.]*3", text, re.I)
    uvgo = re.search(r"UVgO|30[\s.-]*Abs[\s.]*1", text, re.I)
    return "VOB/A" if vob and not uvgo else "UVgO" if uvgo and not vob else None


@dataclass
class Eintrag:
    quell_id: str
    zeile: Zeile
    datum: date | None  # Veröffentlichung laut Quelle, sonst leer


_ZWISCHENSPEICHER: dict[str, list[Eintrag]] = {}


def eintraege_der_datei(pdf: bytes, stelle: Stelle, url: str, linktext: str) -> list[Eintrag]:
    """Gültige Einträge der Datei (je PDF einmal gelesen); doppelte Zeilen zählen einmal."""
    schluessel = hashlib.sha256(pdf + stelle.host.encode() + linktext.encode()).hexdigest()
    if schluessel in _ZWISCHENSPEICHER:
        return _ZWISCHENSPEICHER[schluessel]
    stand = stand_der_datei(pdf, url, linktext)
    listenjahr = jahr_der_liste(linktext, url)
    alle_zum_stand = bool(stelle.stand_fuer_alle and re.search(stelle.stand_fuer_alle, linktext, re.I))
    ergebnis: dict[str, Eintrag] = {}
    alt = dict(stelle.ids_alt)
    for z in tabellen_zeilen(pdf, stelle, f"{url} | {linktext}"):
        if z.datum is None:
            jahr = z.jahr or listenjahr or (stand.year if alle_zum_stand and stand else None)
            if jahr is None or jahr < JAHR_AB:
                continue  # Zeile ohne Datum und ohne Jahr ab 2026: nicht datierbar
        qid = f"{stelle.host}{stelle.pfad}#{alt.get(z.schluessel, z.schluessel)}"
        ergebnis.setdefault(qid, Eintrag(qid, z, z.veroeffentlicht))
    if len(_ZWISCHENSPEICHER) >= 8:
        _ZWISCHENSPEICHER.pop(next(iter(_ZWISCHENSPEICHER)))
    _ZWISCHENSPEICHER[schluessel] = list(ergebnis.values())
    return _ZWISCHENSPEICHER[schluessel]


# --- Rohdatei ----------------------------------------------------------------------------------


def buendel(seite: str, datei: str, linktext: str, quell_id: str, pdf: bytes) -> bytes:
    puffer = io.BytesIO()
    teile = (("seite.url", seite.encode()), ("datei.url", datei.encode()), ("linktext.txt", linktext.encode()),
             ("eintrag.txt", quell_id.encode()), ("liste.pdf", pdf))
    with zipfile.ZipFile(puffer, "w", zipfile.ZIP_DEFLATED) as archiv:
        for name, inhalt in teile:
            info = zipfile.ZipInfo(name, date_time=ZIP_ZEIT)
            info.compress_type = zipfile.ZIP_DEFLATED
            archiv.writestr(info, inhalt)
    return puffer.getvalue()


def entbuendeln(rohdaten: bytes) -> tuple[str, str, str, str, bytes]:
    try:
        with zipfile.ZipFile(io.BytesIO(rohdaten)) as a:
            namen = set(a.namelist())
            if not {"seite.url", "datei.url", "linktext.txt", "eintrag.txt", "liste.pdf"} <= namen:
                raise ValueError(f"{KENNUNG}: ZIP unvollständig ({', '.join(sorted(namen))})")
            return (a.read("seite.url").decode(), a.read("datei.url").decode(), a.read("linktext.txt").decode(),
                    a.read("eintrag.txt").decode(), a.read("liste.pdf"))
    except zipfile.BadZipFile as fehler:
        raise ValueError(f"{KENNUNG}: Rohdatei ist kein ZIP") from fehler


def stelle_von(seite: str) -> Stelle:
    host = urlsplit(seite).netloc.lower().removeprefix("www.")
    if host not in NACH_HOST:
        raise ValueError(f"{KENNUNG}: {seite} ist keine angebundene Vergabeseite")
    return NACH_HOST[host]


def _auftraggeber(text: str, stelle: Stelle) -> str:
    if not text:
        return stelle.name
    m = AG_ENDE.search(text)
    name = (text[:m.start()] if m else text).strip(" ,-")
    return name if len(name) >= 3 else stelle.name


def bekanntmachung_aus_zip(rohdaten: bytes, abgerufen_am: datetime, veroeffentlicht_am: datetime | None = None) -> Bekanntmachung:
    seite, datei, linktext, quell_id, pdf = entbuendeln(rohdaten)
    stelle = stelle_von(seite)
    eintrag = next((e for e in eintraege_der_datei(pdf, stelle, datei, linktext) if e.quell_id == quell_id), None)
    if eintrag is None:
        raise ValueError(f"{KENNUNG}: Zeile {quell_id} nicht in {datei}")
    z = eintrag.zeile
    titel_teile: list[str] = []
    for feld in ("massnahme", "gegenstand", "umfang"):
        wert = z.wert(feld)
        if wert and not any(wert.lower() in t.lower() for t in titel_teile):
            titel_teile.append(wert)
    titel = " – ".join(titel_teile)
    ordnung = ordnung_der_datei(pdf, linktext, datei)
    verfahren_text = z.wert("verfahren")
    if not ordnung and re.search(r"VOB", verfahren_text):
        ordnung = "VOB/A"
    elif not ordnung and re.search(r"UVgO", verfahren_text):
        ordnung = "UVgO"
    verfahren = next((wert for muster, wert in _VERFAHREN if re.search(muster, verfahren_text, re.I)), None)
    teile = [f"{z.koepfe.get(f, f)}: {z.wert(f)}" for f in z.werte if f not in ("unternehmen",)]
    if z.datum and "datum" not in z.werte:  # Nord-Elm: Datum stand hinter dem Verfahren
        teile.append(f"Auftrag vom: {z.datum:%d.%m.%Y}")
    if z.wert("unternehmen"):
        teile.append(f"Beauftragtes Unternehmen: {z.wert('unternehmen')}")
    ort = z.wert("ort")
    return h.bekanntmachung(
        rohdaten,
        quelle=KENNUNG,
        quell_id=quell_id,
        quell_url=f"{datei}#{quell_id.partition('#')[2]}",
        abgerufen_am=abgerufen_am,
        bekanntmachungsart=_V,
        titel=titel,
        auftraggeber_name=_auftraggeber(z.wert("auftraggeber"), stelle),
        referenznummer=z.wert("nummer") or None,
        verfahrensart=verfahren,
        verfahrensart_eforms=h.verfahrensart_eforms(verfahren),
        vergabeordnung=ordnung,
        auftragsart="bauleistung" if ordnung == "VOB/A" else h.auftragsart(titel),
        ausfuehrungsorte=[ort] if ort else [],
        veroeffentlicht_am=kd._berlin(eintrag.datum),  # nie der Ordnertag: er ist hier der Abruftag
        volltext=f"{linktext}\n" + "\n".join(teile),
        volltext_quelle="pdf",
        bundesland=stelle.land,
        land="DE",
    )


_VERFAHREN = (
    (r"beschränkte[nr]?\s+ausschreibung\s+(?:mit|nach)\s+(?:öffentlichem\s+)?teilnahme", "Beschränkte Ausschreibung mit Teilnahmewettbewerb"),
    (r"beschränkte[nr]?\s+ausschreibung", "Beschränkte Ausschreibung"),
    (r"öffentliche[nr]?\s+ausschreibung", "Öffentliche Ausschreibung"),
    (r"freihändige[nr]?\s+vergabe", "Freihändige Vergabe"),
    (r"verhandlungsvergabe", "Verhandlungsvergabe"),
    (r"direkt(?:vergabe|auftrag)", "Direktauftrag"),
    (r"nicht\s*offene[nrs]?\s+verfahren", "Nicht offenes Verfahren"),  # 29.11.2026: vor dem offenen, dessen Muster darin steckt
    (r"wettbewerbs[\s-]*offene[nrs]?\s*verfahren", "Wettbewerbsoffenes Verfahren (§ 50 UVgO)"),  # VG Speicher, kein offenes Verfahren (EU)
    (r"offene[nrs]?\s+verfahren", "Offenes Verfahren"),
    (r"verhandlungsverfahren", "Verhandlungsverfahren"),
)


# --- Adapter ------------------------------------------------------------------------------------


def pdf_links(seite: bytes, seiten_url: str, stelle: Stelle) -> list[tuple[str, str]]:
    """(Adresse, Linktext) der Sammel-PDFs auf der Vergabeseite, ohne Doppelte."""
    text = seite.decode("utf-8", "replace")
    # Welle 54: relative Links gelten gegen ``<base href>``, wenn die Seite eins setzt (Sankt Georg, Engagement Global)
    if b := re.search(r'<base\b[^>]*href="([^"]+)"', text, re.I):
        seiten_url = urljoin(seiten_url, html_modul.unescape(b.group(1)))
    links: dict[str, str] = {}
    for m in re.finditer(r'<a\b[^>]*href="([^"]+)"[^>]*>(.*?)</a>', text, re.S | re.I):
        url = urljoin(seiten_url, html_modul.unescape(m.group(1)))
        linktext = " ".join(re.sub(r"<[^>]+>", " ", html_modul.unescape(m.group(2))).split())
        if re.search(stelle.link, f"{url} | {linktext}", re.I) and url not in links:
            links[url] = linktext
    return list(links.items())


class KommunalSammelpdfAdapter(h.ListenAdapter):
    """Stellen → Vergabeseite → Sammel-PDFs → je Tabellenzeile ein Eintrag (Rohdatei mit dem ganzen PDF)."""

    kennung = KENNUNG
    datei_endung = "zip"
    liste_sortiert = False
    listen_waechter = True
    abschnitte_einzeln = True

    def __init__(self, konfiguration, abrufer) -> None:
        super().__init__(konfiguration, abrufer)
        self._pdfs: dict[str, bytes] = {}

    def abschnitte(self) -> Iterable[str | None]:
        return [f"{s.basis}{p}" for s in STELLEN for p in (s.pfad, *s.weitere)]

    def _pdf(self, url: str) -> bytes:
        if url not in self._pdfs:
            antwort = self.abrufer.get(url)
            h.antwort_pruefen(antwort, f"Sammel-PDF {url}")
            if not begleit.ist_pdf(antwort.content):
                raise RuntimeError(f"Sammel-PDF {url}: kein PDF")
            self._pdfs[url] = antwort.content
        return self._pdfs[url]

    def _dateien(self, seiten_url: str) -> list[tuple[str, str]]:
        stelle = stelle_von(seiten_url)
        antwort = self.abrufer.get(seiten_url)
        h.antwort_pruefen(antwort, f"Vergabeseite {seiten_url}")
        links = pdf_links(antwort.content, seiten_url, stelle)
        if not links:
            raise RuntimeError(f"Vergabeseite {seiten_url}: kein Sammel-PDF ({stelle.link})")
        return links

    def seiten(self, abschnitt: str | None, modus: Modus, seit: date | None) -> Iterator[list[h.Eintrag]]:
        stelle = stelle_von(abschnitt)
        for url, linktext in self._dateien(abschnitt):
            eintraege = eintraege_der_datei(self._pdf(url), stelle, url, linktext)
            yield [h.Eintrag(schluessel=e.quell_id, veroeffentlicht_am=kd._berlin(e.datum),
                             daten={"seite": abschnitt, "datei": url, "linktext": linktext}) for e in eintraege]

    def detail(self, eintrag: h.Eintrag) -> tuple[bytes, str, str]:
        d = eintrag.daten
        return (buendel(d["seite"], d["datei"], d["linktext"], eintrag.schluessel, self._pdf(d["datei"])),
                f"{d['datei']}#{eintrag.schluessel.partition('#')[2]}", eintrag.schluessel)

    def einzel_url(self, qid: str, version: int | None = None) -> str:
        host = qid.partition("/")[0]
        if host not in NACH_HOST:
            raise LookupError(f"{qid}: keine Quell-ID von {KENNUNG}")
        s = NACH_HOST[host]
        return f"{s.basis}{s.pfad}"

    def einzel_laden(self, qid: str, version: int | None = None) -> tuple[bytes, str]:
        erste = self.einzel_url(qid)
        stelle = stelle_von(erste)
        for url_ in (erste, *(f"{stelle.basis}{p}" for p in stelle.weitere)):
            for seite in self.seiten(url_, "full", None):
                for e in seite:
                    if e.schluessel == qid:
                        inhalt, url, _ = self.detail(e)
                        return inhalt, url
        raise LookupError(f"{qid}: in keinem Sammel-PDF der Stelle (mehr)")

    def gesamtzahl(self) -> tuple[int, str, int]:
        ids = {e.schluessel for a in self.abschnitte() for seite in self.seiten(a, "full", None) for e in seite}
        return len(ids), f"Zeilen ab {JAHR_AB} (bzw. mit Datum) der Sammel-PDFs von {len(STELLEN)} Stellen", 0

    @classmethod
    def parse(cls, rohdaten: bytes, abgerufen_am: datetime, quell_url: str, **kwargs) -> Bekanntmachung:
        return bekanntmachung_aus_zip(rohdaten, abgerufen_am, kwargs.get("veroeffentlicht_am"))


def bekanntmachung_aus_datei(rohdaten: bytes, abgerufen_am: datetime, veroeffentlicht_am: datetime | None = None, **_) -> Bekanntmachung:
    return bekanntmachung_aus_zip(rohdaten, abgerufen_am, veroeffentlicht_am)
