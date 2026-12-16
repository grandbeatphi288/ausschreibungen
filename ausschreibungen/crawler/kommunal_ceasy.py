"""Vergabeseiten baden-württembergischer Kommunen auf dem CMS cEasy (hitcom new media), Welle 9e (15.11.2026):
``kommunal-ceasy-bw``.

Befund 15.11.2026 (Kommunal-Scan ``docs/kommunal-scan-2026-11.md``, 218 Fundstellen in BW): 21 Fundstellen laufen auf
cEasy (``<meta name="generator" content="cEasy …">``). Deren Artikelmodul „cNews“ zeigt je Vergabeseite eine
serverseitige Liste ``div.cCore-news-teaser`` (Datum ``div.cNews_rowDate``, Titel und Link in ``div.cNews_rowTitle``),
neueste zuerst, ohne Seiten. Die Detailseite ``<Veröffentlichungsseite>?view=publish&item=article&id=<n>`` trägt den
Artikel in ``div#cNews_publish_article`` (``data-item-id``) mit Überschrift (``h2.cCore_headline``), Datum
(``div.cNews_articleDate``), Vorspann und Freitext, oft mit Bekanntmachungs-PDF (``/ceasy/resource/…``). Die
Veröffentlichungsseite nimmt jede Artikel-ID des Auftritts an; ``link rel=canonical`` nennt die Adresse.

Angebunden sind die Seiten, die nur Vergaben listen. Erst 11 Kommunen (17 Seiten, 144 Artikel und 24 PDFs im
Probelauf am 15.11.2026: 35 Ausschreibungen, 64 vergebene Aufträge, 45 Vorinformationen, davon 69 aus Walldürn bis
2023); nach dem Generator-Abgleich aller 108 cEasy-Einheiten des Scans (``scan_results.jsonl``: 95 BW, 12 BY, 1 NI)
dazu Meersburg, Achern, Bad Bellingen und die Landkreise Lörrach und Rottweil (65 Artikel, 81 Anhänge). Zusammen
16 Stellen, 24 Seiten, 209 Einträge. Die übrigen cEasy-Auftritte haben keine cNews-Vergabeliste, nur leere Listen
oder listen Verkauf, Verpachtung und Stellen (Bad Urach, Schopfheim, Leutkirch). Neben den Anrissen mit Datum gibt es
die schlichte Liste ``#cNews_listPlain_article`` (Achern, Lörrach, Rottweil), dort nur mit Titel und Link. Nicht
angebunden: die Sammelseiten „Bekanntmachungen“ (Bebauungspläne, Wahlen, Satzungen gemischt) und cEasy-Auftritte, deren
Vergabeseite keine cNews-Liste hat (Freitext oder Verweis auf eine Vergabeplattform). Die Artikel sind Freitext jeder
Kommune: Auftraggeber, Frist und Vergabenummer liest der Parser nur, wo die Kommune sie beschriftet; sonst ist die
Kommune, der der Auftritt gehört, die Auftraggeberin.

Bekanntmachungsart aus Überschrift, Text und Adresse der Veröffentlichungsseite: ex post bei Zuschlagserteilung,
vergebenen Aufträgen, Auftragsvergabe, Vergabeinformation, beauftragtem Unternehmen; ex ante (Vorinformation) bei
Ankündigung, Vorabbekanntmachung oder beabsichtigter Ausschreibung (§ 20 Abs. 4 VOB/A); Auftragsbekanntmachung bei
öffentlicher/beschränkter Ausschreibung, „schreibt … aus“ oder Angebotsfrist. Sagt der Artikel nichts (nur Titel und
Anhang), gilt die Art der Vergabeseiten der Stelle (``Kommune.standard_art``), bei Listen mit eigener Art die der Liste
(``Kommune.listen_art``, 15.12.2026 Achern „Öffentliche Ausschreibungen“ neben „Vergebene Aufträge“).
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from datetime import date, datetime
from urllib.parse import urljoin, urlsplit

from ausschreibungen.crawler import begleit
from ausschreibungen.crawler import html_hilfen as h
from ausschreibungen.crawler.basis import Modus
from ausschreibungen.model.schema import Bekanntmachung

KENNUNG = "kommunal-ceasy-bw"
UNSICHTBAR = str.maketrans("", "", "\xad​⁠﻿")
ARTIKEL_ID = re.compile(r"[?&]id=(\d+)")


@dataclass(frozen=True)
class Kommune:
    host: str  # ohne „www.“, Teil der Quell-ID
    name: str  # Auftraggeberin, wenn der Artikel keinen Auftraggeber nennt
    veroeffentlichung: str  # Pfad der Veröffentlichungsseite (Detailansicht)
    listen: tuple[str, ...]  # Pfade der Vergabeseiten mit cNews-Liste
    # Art, wenn der Artikel selbst nichts sagt (nur Titel und PDF): die Überschrift der Vergabeseiten, z. B. Achern
    # „Vergebene Aufträge“ / „Freihändige Vergabe“, Landkreis Lörrach „Vergebene Aufträge“
    standard_art: str = "auftragsbekanntmachung"
    # Listen mit eigener Art (Befund 15.12.2026, Achern): Pfad der Liste → Art, wenn der Artikel nichts sagt. Alle Achern-Listen
    # verlinken dieselbe Veröffentlichungsseite „…/Ausschreibung“, die Artikel haben oft nur Titel, Datum und PDF. Artikel dieser
    # Listen lädt der Adapter über die Liste selbst (``<Liste>?view=publish&item=article&id=<n>``; cEasy zeigt dort den Artikel,
    # ``link rel=canonical`` nennt diese Adresse): So trägt die Rohdatei ihre Liste, und der Parser liest daraus die Art. Die
    # Pfade stehen auch in ``listen``. Befund 16.12.2026: Das geht nur bei Achern; Meersburg, Giengen, Riegel, Weinstadt und
    # Donaueschingen zeigen unter ``<Liste>?view=publish…`` die Artikelsuche (bzw. HTTP 404). Verlinkt die Liste eine eigene
    # Veröffentlichungsseite unter ihrem Pfad (Giengen „…/Ausschreibungen/Ausschreibung“), bleibt der Link, und die kanonische
    # Adresse darunter trägt die Art der Liste.
    listen_art: tuple[tuple[str, str], ...] = ()
    # Befund 16.12.2026 (Meersburg „Aktuelle öffentliche Ausschreibungen“): Pfad der Liste → Regex auf den Titel in der Liste; Treffer
    # sind keine Vergaben (Bieterverfahren für Grundstücke, Verkaufsstände des Weihnachtsmarkts) und fallen weg
    ausschluss: tuple[tuple[str, str], ...] = ()

    @property
    def basis(self) -> str:
        return f"https://www.{self.host}"

    def eigene_liste(self, pfad: str) -> str | None:
        """Pfad der Liste mit eigener Art, wenn ``pfad`` (Liste oder Veröffentlichungsseite) eine ist oder darunter liegt."""
        pfad = pfad.rstrip("/").casefold()
        return next((liste for liste, _ in self.listen_art if pfad == liste.casefold() or pfad.startswith(liste.casefold() + "/")), None)

    def art_der_seite(self, pfad: str) -> str:
        """Art für Artikel ohne eigene Angabe: die der Liste, über die er geladen ist, sonst die der Stelle."""
        liste = self.eigene_liste(pfad)
        return dict(self.listen_art)[liste] if liste else self.standard_art

    def ausgeschlossen(self, pfad: str, titel: str) -> bool:
        """Titel einer Liste mit Ausschluss, der keine Vergabe ist."""
        pfad = pfad.rstrip("/").casefold()
        return any(liste.casefold() == pfad and re.search(muster, titel, re.I) for liste, muster in self.ausschluss)


KOMMUNEN: tuple[Kommune, ...] = (
    Kommune("wallduern.de", "Stadt Walldürn", "/de/Rathaus-Leben/Aktuelles/Stadtnachrichten/Stadtnachricht",
            ("/ausschreibungen", "/ausschreibungen/Vergabeinformation")),
    # 16.12.2026 dazu „Beabsichtigte beschränkte Ausschreibungen“ (zurzeit leer); die Listen verlinken je eine Veröffentlichungsseite
    # darunter, deren Adresse („beschraenkte-Ausschreibung“) die Ankündigung zeigt
    Kommune("donaueschingen.de", "Stadt Donaueschingen", "/de/Stadt-Buerger/Rathaus/Ausschreibungen/Vergabebekanntmachungen/Vergabebekanntmachung",
            ("/de/Stadt-Buerger/Rathaus/Ausschreibungen/oeffentliche-Ausschreibungen", "/de/Stadt-Buerger/Rathaus/Ausschreibungen/Vergabebekanntmachungen",
             "/de/Stadt-Buerger/Rathaus/Ausschreibungen/Beabsichtigte-beschraenkte-Ausschreibungen")),
    Kommune("gemeinde-baiersbronn.de", "Gemeinde Baiersbronn", "/de/Aktuelles/oeffentliche-Ausschreibungen/oeffentliche-Ausschreibung",
            ("/de/Aktuelles/Oeffentliche-Ausschreibungen",)),
    Kommune("buehl.de", "Stadt Bühl", "/de/Stadt-Buerger/Unsere-Stadt/Aktuelles-Presse/Ausschreibungen/Ausschreibung",
            ("/ausschreibungen", "/de/Stadt-Buerger/Unsere-Stadt/Aktuelles-Presse/Ausschreibungen/Beschraenkte-Ausschreibungen",
             "/de/Stadt-Buerger/Unsere-Stadt/Aktuelles-Presse/Ausschreibungen/Bekanntmachungen-vergebener-Auftraege")),
    Kommune("kirchheim-teck.de", "Stadt Kirchheim unter Teck", "/ausschreibungen/Ausschreibung", ("/ausschreibungen",)),
    Kommune("march.de", "Gemeinde March", "/de/Aktuelles/Aktuelle-Meldungen/Aktuelle-Meldung", ("/de/Aktuelles/Ausschreibungen-Offenlagen/Auftragsvergaben",)),
    Kommune("neubulach.de", "Stadt Neubulach", "/de/Aktuelles/Stadtnachrichten/Stadtnachricht",
            ("/de/Aktuelles/Ausschreibungen/aktuelle-Ausschreibungen-", "/de/Aktuelles/Ausschreibungen/vergebene-Auftraege-")),
    # Reutlingen: „Vergebene Aufträge“ liest der Textblock-Baustein (kommunal_textbloecke.ZUSATZ); „Öffentliche Ausschreibungen“
    # (…/oeffentliche-Ausschreibungen) ist Freitext ohne cNews-Liste mit Verweis auf die Vergabeplattform (Befund 16.12.2026)
    Kommune("reutlingen.de", "Stadt Reutlingen", "/de/Rathaus/Aktuelles/Ausschreibungen/Ausschreibung", ("/de/Rathaus/Aktuelles/Ausschreibungen/Beschraenkte-Ausschreibungen",)),
    # 16.12.2026 dazu „Öffentliche Ausschreibungen“ (zurzeit leer; Art der Stelle: Ausschreibung)
    Kommune("gemeinde-riegel.de", "Gemeinde Riegel am Kaiserstuhl", "/de/Aktuelles/Ausschreibungen/Vergebene-Auftraege/Vergebener-Auftrag",
            ("/de/Aktuelles/Ausschreibungen/Beschraenkte-Ausschreibungen", "/de/Aktuelles/Ausschreibungen/Vergebene-Auftraege",
             "/de/Aktuelles/Ausschreibungen/oeffentliche-Ausschreibungen")),
    # 16.12.2026 dazu „Beschränkte Ausschreibungen“ und „Bekanntmachung vergebener Aufträge“ (beide zurzeit leer); die Artikel stehen
    # unter „Stadtnachricht“, die Art folgt ihrem Text
    Kommune("weinstadt.de", "Stadt Weinstadt", "/de/Aktuelles/Stadtnachrichten/Stadtnachricht",
            ("/de/Aktuelles/Ausschreibungen/Aktuelle-Ausschreibungen-der-Stadt-Weinstadt", "/de/Aktuelles/Ausschreibungen/Beschraenkte-Ausschreibungen",
             "/de/Aktuelles/Ausschreibungen/Bekanntgabe-vergebene-Auftraege")),
    # Willstätt: 16.12.2026 die neue Seite „/de/Aktuelles/Bekanntmachungen-und-Ausschreibungen“ ist nur eine Übersicht und verlinkt
    # diese Liste (zurzeit leer)
    Kommune("willstaett.de", "Gemeinde Willstätt", "/de/Aktuelles-in-Willstaett/Ausschreibungen/Ausschreibung", ("/de/Aktuelles-in-Willstaett/Ausschreibungen",)),
    # 15.11.2026 aus dem Generator-Abgleich aller 108 cEasy-Einheiten des Kommunal-Scans (scan_results.jsonl)
    # Meersburg „Ausschreibungen“: fast nur Bekanntgaben von Vergaben („Vergabe …“), Titel und PDF
    # 16.12.2026: „Ausschreibungen“ ist Archiv (jüngster Artikel 08/2024); laufend sind „Aktuelle öffentliche Ausschreibungen“ (Bauarbeiten
    # nach VOB neben Bieterverfahren für Grundstücke und Verkaufsständen des Weihnachtsmarkts – die fallen weg) und „Aktuelle geplante
    # beschränkte Ausschreibungen“ (Informationspflicht nach § 19 Abs. 5 VOB/A; zurzeit Artikel 1299, schon in der DB). Alle
    # verlinken „Stadtnachricht“; die Art folgt dem Text („Bekanntmachung einer öffentlichen Ausschreibung …“)
    Kommune("meersburg.de", "Stadt Meersburg", "/de/Leben-Rathaus/Aktuelles/Stadtnachrichten/Stadtnachricht",
            ("/de/Leben-Rathaus/Aktuelles/oeffentliche-Bekanntmachungen/Ausschreibungen",
             "/de/Leben-Rathaus/Aktuelles/oeffentliche-Bekanntmachungen/Geplante-beschraenkte-Ausschreibungen-",
             "/de/Leben-Rathaus/Aktuelles/oeffentliche-Bekanntmachungen/Aktuelle-oeffentliche-Ausschreibungen-",
             "/de/Leben-Rathaus/Aktuelles/oeffentliche-Bekanntmachungen/Aktuelle-Geplante-beschraenkte-Ausschreibungen"),
            "vergabebekanntmachung",
            ausschluss=(("/de/Leben-Rathaus/Aktuelles/oeffentliche-Bekanntmachungen/Aktuelle-oeffentliche-Ausschreibungen-",
              r"Bieterverfahren|Verkaufsstand|Weihnachtsmarkt|Wochenmarkt|Grundst[üu]ck|Verkauf|Verpacht|Pacht\b|Erbbau"),)),
    # Achern: 15.12.2026 dazu „Öffentliche Ausschreibungen“ (2 laufende) und „Beabsichtigte beschränkte Ausschreibung“ (leer);
    # die Art der Stelle bleibt die der älteren Listen „Vergebene Aufträge“ / „Freihändige Vergabe“
    Kommune("achern.de", "Stadt Achern", "/de/Rathaus/Ausschreibungen/Ausschreibung",
            ("/de/Rathaus/Ausschreibungen/Vergebene-Auftraege", "/de/Rathaus/Ausschreibungen/Freihaendige-Vergabe",
             "/de/Rathaus/Ausschreibungen/oeffentliche-Ausschreibungen", "/de/Rathaus/Ausschreibungen/Beabsichtigte-beschraenkte-Ausschreibung"),
            "vergabebekanntmachung",
            (("/de/Rathaus/Ausschreibungen/oeffentliche-Ausschreibungen", "auftragsbekanntmachung"),
             ("/de/Rathaus/Ausschreibungen/Beabsichtigte-beschraenkte-Ausschreibung", "vorinformation"))),
    Kommune("loerrach-landkreis.de", "Landkreis Lörrach", "/aktuell", ("/vergebene-auftraege",), "vergabebekanntmachung"),
    Kommune("landkreis-rottweil.de", "Landkreis Rottweil", "/de/aktuelles/aktuelle-nachrichten/nachricht", ("/Ausschreibungen",)),
    Kommune("gemeinde-bad-bellingen.de", "Gemeinde Bad Bellingen", "/de/Aktuelles/Gemeindenachrichten/Gemeindenachricht", ("/de/Ausschreibungen",)),
    # Welle 16 (19.11.2026, Rechercheliste Klasse A): Giengen „Zuschlagserteilungen“ (Information gemäß § 20 Abs. 3 VOB/A)
    # 16.12.2026 dazu „Ausschreibungen“ (1 öffentliche Ausschreibung, Umbau Naturrasen- in Kunststoffrasenspielfeld)
    Kommune("giengen.de", "Stadt Giengen an der Brenz", "/de/Stadt-Buerger/Aktuelles/Zuschlagserteilungen/Zuschlagserteilung",
            ("/de/Stadt-Buerger/Aktuelles/Zuschlagserteilungen", "/de/Stadt-Buerger/Aktuelles/Ausschreibungen"), "vergabebekanntmachung",
            (("/de/Stadt-Buerger/Aktuelles/Ausschreibungen", "auftragsbekanntmachung"),)),
)
NACH_HOST = {k.host: k for k in KOMMUNEN}

EX_POST = re.compile(
    r"zuschlagserteilung|erteilte[rn]?\s+zuschl|vergebene[rn]?\s+auftr|vergebener[-\s]auftrag|auftragsvergabe|vergabeinformation"
    r"|beauftragte[sn]?\s+(unternehmen|firma)|be\s*auf\s*tra\s*ge\s+fir\s*ma|name\s+des\s+beauftragten|vergabebekanntmachung",
    re.I,
)
# „beabsichtigt“ allein reicht nicht: „Die Stadt Walldürn beabsichtigt die Erschließung … und schreibt … öffentlich aus“
EX_ANTE = re.compile(
    r"beabsichtigte[nr]?\s+(?:\w+\s+)?(?:ausschreibung|vergabe)|beabsichtigt[^.]{0,120}\bbeschränkt(?:e\s+ausschreibung|\s+auszuschreiben)"
    r"|ankündigung|vorabbekanntmachung|vorinformation|§\s*20\s*abs(?:atz|\.)?\s*4\b|beschraenkte-ausschreibung",
    re.I,
)
# Meersburg: „Vergabe Erweiterung des Kindergartens …“, „Meersburg Therme: Vergabe Abbrucharbeiten“, „Bekanntgabe der
# Vergabe …“; nicht „Vergabe der Bauleistungen zur …“ (Riegel, Ankündigung unter „Beschränkte Ausschreibungen“)
VERGABE_TITEL = re.compile(r"^(?:[^:|]{0,40}:\s*)?(?:Vergabe\b(?!\s+der\b)|Bekanntgabe\s+(?:der|über\s+die)\s+Vergabe)", re.I)
# Nachtrag 24.11.2026 (Abgleich der Ex-post-Seiten: 365 Zeilen bei 40 Kommunen als Ausschreibung oder Vorinformation
# in der DB): Das Dokument weist sich im Titel oder am Anfang selbst als Information über einen vergebenen Auftrag aus,
# etwa das VHB-Formblatt „(Information über eine Beauftragung)“ (Bad Breisig, Adenau, Amt Eider), „Information nach
# § 20 Abs. 3 VOB/A … über die Erteilung eines Auftrages“ (Ohrdruf, Bad Lauterberg), „Bieterinformation gem. § 20 Abs. 3
# VOB/A“ (Rastede), „VERGABEBEKANNTMACHUNG Vergebene Aufträge“ (Wiernsheim), „„Ex-post“ Transparenz“ (Auetal). Das gilt
# vor der Art der Liste oder Rubrik, die Seiten mischen beides. Nicht „den Zuschlag erteilende Stelle“ (Ex-ante-Formular)
# und nicht § 20 Abs. 4 (beabsichtigte Vergabe).
_ABS3 = (r"§\s*20\s*(?:Abs(?:atz|\.)?\s*)?\(?3\)?(?:\s*Nr\.?\s*\d)?\s*(?:der\s+)?VOB"
         r"|VOB\s*/\s*A\s*,?\s*§\s*20\s*(?:Abs(?:atz|\.)?\s*)?\(?3\b")
EX_POST_BELEG = re.compile(
    r"Information\s+über\s+eine\s+Beauftragung"
    r"|über\s+(?:die\s+)?(?:Erteilung\s+(?:eines|von)\s+Auftr|Auftragserteilung|Zuschlagserteilung|vergebenen?\s+(?:Bau)?auftr)"
    r"|Information\s+über\s+Erteilung\s+(?:eines\s+)?Auftr"
    r"|\b(?:vergebene|erteilte)\s+(?:(?:VOB|UVgO|Bau)[-\s]?)?Auftr[äa]ge"
    r"|Bekanntmachung\s+(?:von\s+)?Ausschreibungsergebnissen|\bEx[-\s]?post\b"
    # 29.11.2026: Amt Barth „Information zur Zuschlagserteilung“, Grabow „Information über die Beauftragung von Firmen“,
    # Hörselberg-Hainich (gesperrt gesetztes Formular), Güstrow (TED „… - Ergebnis“)
    r"|Information\s+zur\s+(?:Auftragsvergabe|Zuschlagserteilung)|Information\s+über\s+die\s+Beauftragung"
    r"|V e r g a b e b e k a n n t m a c h u n g\s+Aktenzeichen|\b\d{6}-20\d\d\s+-\s+Ergebnis\b"
    rf"|{_ABS3}",
    re.I,
)
# Feld mit dem Namen des Unternehmens, irgendwo im Dokument (Parchim: dieselbe Überschrift „Hinweis auf die Vergabe eines
# öffentlichen Auftrages“ für Ankündigung und Vergabe, nur die Vergabe nennt „Name des beauftragten Unternehmens: …“);
# ein leeres Feld (gleich die nächste Beschriftung) zählt nicht
BEAUFTRAGTES_UNTERNEHMEN = re.compile(
    r"(?i:beauftragte[ns]?\s+Unternehme(?:n|ns|rs))\s*:\s*(?!Ort\b|Anschrift|PLZ|Stra(?:ss|ß)e|Name\b|Sitz\b|[-–])[A-ZÄÖÜ0-9]")
EX_POST_GEGEN = re.compile(
    r"beabsichtigte[nr]?\s+(?:\w+\s+){0,2}(?:Vergabe|Ausschreibung)|§\s*20\s*(?:Abs(?:atz|\.)?\s*)?\(?4|Ex[-\s]?ante"
    r"|zur\s+Angebotsabgabe\s+auffordernde|über\s+die\s+Angebotsabgabe|geplanten?\s+Auftragsvergabe",
    re.I,
)


# 02.12.2026 (Amt Lubmin): die Vorlage „Beabsichtigte Vergabe“ dient auch als Vergabemeldung, dann mit „Auftragsvergabe: <Tag bzw.
# Firma>“; Algermissen und Wietmarschen führen die Vergaben als Tabelle mit „Name und Anschrift des Auftragnehmers“
LUBMIN = re.compile(r"^\s*(?:\S[^\n]{0,120}\n)?\s*Beabsichtigte Vergabe\b.{0,600}?\bAuftragsvergabe:\s*(?:\d{1,2}\.\d{1,2}\.\d{4}|[A-ZÄÖÜ][^\n]*(?:GmbH|GbR|KG|AG|e\.\s?K\.))", re.S)
AUFTRAGNEHMER_SPALTE = re.compile(r"Name und Anschrift des Auftragnehmers", re.I)


def ex_post_beleg(titel: str | None, text: str | None) -> bool:
    """Titel oder Anfang des Dokuments nennen einen vergebenen Auftrag, ohne Gegenbeleg einer Ankündigung."""
    titel, kopf = titel or "", (text or "")[:400]
    if LUBMIN.search(text or "") or AUFTRAGNEHMER_SPALTE.search((text or "")[:1200]):
        return True
    if not (EX_POST_BELEG.search(titel) or EX_POST_BELEG.search(kopf) or BEAUFTRAGTES_UNTERNEHMEN.search(text or "")):
        return False
    return not (EX_POST_GEGEN.search(titel) or EX_POST_GEGEN.search(kopf[:300]))


# 29.11.2026 (Befund der Recherche, 171 Zeilen): Das Bekanntmachungs-PDF weist sich am Anfang selbst als Ankündigung aus (§ 20
# Abs. 4 bzw. früher § 19 Abs. 5 VOB/A, „Information über eine beabsichtigte …“), die Liste stufte es als Ausschreibung ein. Am
# Bestand geprobt: 160 Treffer, 157 aus der Liste der Recherche, die 3 übrigen gelesen und richtig. Im Titel gelten nur „Vorab-
# Bekanntmachung“ und „über eine beabsichtigte“; „binnenmarktrelevante Ausschreibung“ allein ist keine Ankündigung.
ANKUENDIGUNG_BELEG = re.compile(
    r"beabsichtigte[nrs]?\s+(?:[\w/-]+\s+){0,3}?(?:Ausschreibung|Vergabe|Verhandlungsvergabe|Verhandlungsverfahren|Auftragsvergabe)"
    r"|§\s*19\s*(?:Abs(?:atz|\.)?\s*)?\(?5\)?|§\s*20\s*(?:Abs(?:atz|\.)?\s*)?\(?4\)?(?!\d)|\b20\s+Abs\.\s*4\s+VOB"
    r"|VOB\s*[-/]\s*A\s*,?\s*§\s*20\s*(?:Abs(?:atz|\.)?\s*)?\(?4\)?"
    r"|Ankündigung\s+(?:einer|der|von)\s+(?:\w+\s+){0,2}Ausschreibung|\bEx[-\s]?ante\b|Vorab-?bekanntmachung|Vorabinformation"
    r"|Vorinformation\s+Diese\s+Bekanntmachung\s+dient\s+der\s+Verkürzung"
    # 02.12.2026: Herdecke „Information über eine Beschaffungsabsicht“, Jägerswald „Die Gemeinde Bergen beabsichtigt die Vergabe von …“
    r"|\bBeschaffungsabsicht\b|^Die Gemeinde \w+ beabsichtigt die Vergabe von\b",
    re.I,
)
ANKUENDIGUNG_TITEL = re.compile(r"Vorab-\s?Bekanntmachung|über\s+eine\s+beabsichtigte", re.I)
AUFTRAG_GENANNT = re.compile(r"beauftragt|Auftragnehmer|Zuschlag|erteilt", re.I)
# die „Zuschlags- und Bindefrist“ des Ausschreibungstexts ist kein Auftrag
ZUSCHLAG_GENANNT = re.compile(r"beauftragt|Auftragnehmer|Zuschlag\s+(?:erteilt|hat|geht|erh|an\b|wurde)|Auftrag\s+(?:erteilt|erhielt|erhält|wurde)", re.I)
AUSSCHREIBUNG_KOPF = re.compile(r"^.{0,60}Öffentliche Ausschreibung nach VOB\b", re.I)


def ankuendigung_beleg(titel: str | None, pdf_text: str | None) -> bool:
    """Titel oder Anfang des PDFs nennen eine beabsichtigte Vergabe."""
    kopf = re.sub(r"\s+", " ", pdf_text or "")[:320]
    return bool(ANKUENDIGUNG_BELEG.search(kopf) or ANKUENDIGUNG_TITEL.search(titel or ""))


# 01.12.2026 (Amt Nord-Rügen, 54 Zeilen einzeln gelesen): ein Formular für Ankündigung und Vergabe. Nennt es eine Firma, ist der
# Auftrag vergeben; sonst ist es die Ankündigung einer beschränkten oder freihändigen Vergabe, nur eine öffentliche Ausschreibung
# ist eine Auftragsbekanntmachung. Sammeldokumente (Mehrzweckhalle Glowe) gelten für das Los im Titel.
NORD_RUEGEN = re.compile(r"\bAmt[-\s]+Nord[-\s]+Rügen.*?Gewähltes\s+Vergabeverfahren.*?Verdingungsordnung", re.S)
NORD_RUEGEN_FIRMA = re.compile(
    r"\b(?:GmbH|GbR|AG|KG|OHG|UG)\b|\be\.\s?K\.|Tischlermeister|Auftragnehmer|\bbeauftragt? am|\bAuftrag (?:erteilt|vom)")
NORD_RUEGEN_OFFEN = re.compile(r"Gewähltes Vergabeverfahren:?\s*(?:öffentliche Ausschreibung|offenes Verfahren)", re.I)


def nord_ruegen_art(titel: str | None, pdf_text: str) -> str | None:
    if not NORD_RUEGEN.search(pdf_text[:1500]):
        return None
    text = re.sub(r"\s+", " ", pdf_text)
    if los := re.search(r"/ Los (\d+(?:\.\d+)?)", titel or ""):
        teile = [t for t in re.split(r"(?=Auftragsgegenstand:)", text) if re.match(rf"Auftragsgegenstand: .{{0,60}}/ Los {re.escape(los.group(1))}\b", t)]
        text = teile[0] if teile else text
    rest = text[max(text.find("Verdingungsordnung"), 0):]
    if NORD_RUEGEN_FIRMA.search(rest):
        return "vergabebekanntmachung"
    return "auftragsbekanntmachung" if NORD_RUEGEN_OFFEN.search(text) else "vorinformation"


def art_nach_dokument(art: str, titel: str | None, pdf_text: str) -> str:
    """Art aus dem Bekanntmachungs-PDF, das sich selbst ausweist (vor der Art der Liste oder Rubrik); sonst unverändert."""
    if eigene := nord_ruegen_art(titel, pdf_text):
        return eigene
    if art in ("auftragsbekanntmachung", "vorinformation") and ex_post_beleg(titel, pdf_text):
        return "vergabebekanntmachung"
    if art == "auftragsbekanntmachung" and ankuendigung_beleg(titel, pdf_text):
        return "vorinformation"
    if art == "vergabebekanntmachung" and not EX_POST_BELEG.search(titel or ""):
        alles, kopf = f"{titel or ''} {pdf_text}", re.sub(r"\s+", " ", pdf_text)[:200]
        if ANKUENDIGUNG_BELEG.search(kopf) and not AUFTRAG_GENANNT.search(alles):  # Miltzow, Grömitz: Ankündigung in der Liste der Vergaben
            return "vorinformation"
        if AUSSCHREIBUNG_KOPF.search(kopf) and not ZUSCHLAG_GENANNT.search(alles):  # Kronau, Altbestand: Ausschreibungstext in der Liste
            return "auftragsbekanntmachung"
    return art


AUSSCHREIBUNG = re.compile(
    r"(?:öffentliche|beschränkte|europaweite)[nr]?\s+ausschreibung|\bEU-Ausschreibung|schreibt\b.{0,200}?\baus\b|angebotsfrist|eingang der angebote",
    re.I,
)
ALLGEMEIN = re.compile(
    r"^(?:Auftragsvergabe|Vergabeinformation|Vergabebekanntmachung|Bekanntmachung|Ausschreibung|Ankündigung|Veröffentlichung"
    r"|Öffentliche Ausschreibung von|Mitteilung über Zuschlagserteilung)\b",
    re.I,
)
SATZ_AUFTRAGGEBER = re.compile(
    r"\b(?:Der|Die|Das)\s+((?:Stadt|Gemeinde|Gemeindeverwaltungsverband|Verwaltungsverband|Zweckverband|Wasserwerksverband"
    r"|Abwasserverband|Landkreis|Stadtwerke|Eigenbetrieb|Stadtentwässerung)\b[^,.:;\n|]{0,60}?)"
    r"(?:,|\s+(?:schreibt|beabsichtigt|vergibt|informiert)\b)"
)
VERFAHREN = (
    (r"beschränkte[nr]?\s+ausschreibung", "Beschränkte Ausschreibung"),
    (r"öffentliche[nr]?\s+ausschreibung", "Öffentliche Ausschreibung"),
    (r"freihändige[nr]?\s+vergabe", "Freihändige Vergabe"),
    (r"verhandlungsvergabe", "Verhandlungsvergabe"),
    (r"nicht\s*offene[nms]?\s+verfahren", "Nichtoffenes Verfahren"),
    # 29.11.2026 (VG Montabaur, VG Speicher): freiberufliche Leistungen unter der Schwelle, kein offenes Verfahren (EU)
    (r"wettbewerbs[\s-]*offene[nms]?\s*verfahren", "Wettbewerbsoffenes Verfahren (§ 50 UVgO)"),
    (r"offene[nms]?\s+verfahren", "Offenes Verfahren"),
    (r"verhandlungsverfahren", "Verhandlungsverfahren"),
)


def rein(wert: str | None) -> str | None:
    """Text ohne weiche Trennstriche und Breiten-null-Zeichen (cEasy silbentrennt Überschriften)."""
    return h.norm(wert.translate(UNSICHTBAR)) if wert else None


def quell_id(host: str, artikel: str) -> str:
    return f"{host}/{artikel}"


def zerlegen(qid: str) -> tuple[Kommune, str]:
    host, _, artikel = qid.rpartition("/")
    if host not in NACH_HOST or not artikel.isdigit():
        raise LookupError(f"{qid}: keine Quell-ID von {KENNUNG} (<host>/<Artikel-ID>)")
    return NACH_HOST[host], artikel


def host_kurz(url: str) -> str:
    return urlsplit(url).netloc.lower().removeprefix("www.")


def trefferliste(inhalt: bytes, seiten_url: str) -> list[h.Eintrag]:
    """Einträge einer Vergabeseite: Schlüssel ``<host>/<Artikel-ID>``, Titel und (falls gezeigt) Datum aus der Liste.

    Zwei Darstellungen des cNews-Moduls: Anrisse (``div.cCore-news-teaser`` mit ``cNews_rowDate``, z. B. Walldürn) und
    die schlichte Liste ``#cNews_listPlain_article`` (nur Links, z. B. Achern); dort kommt das Datum aus dem Artikel."""
    doc = h.dokument(inhalt)
    host = host_kurz(seiten_url)
    kommune = NACH_HOST.get(host)
    eigene = kommune.eigene_liste(urlsplit(seiten_url).path) if kommune else None  # Liste mit eigener Art (Achern)
    eintraege: dict[str, h.Eintrag] = {}
    for liste in doc.xpath("//*[starts-with(@id,'cNews_')][not(starts-with(@id,'cNews_publish'))]"):
        for link in liste.xpath(".//a[@href][contains(@href,'item=article')][contains(@href,'view=publish')]"):
            m = ARTIKEL_ID.search(link.get("href"))
            titel = rein(" ".join(link.itertext()))
            if not m or not titel or titel.casefold() == "weiterlesen":
                continue
            if kommune and kommune.ausgeschlossen(urlsplit(seiten_url).path, titel):  # 16.12.2026 Meersburg: Grundstücke, Markt
                continue
            qid = quell_id(host, m.group(1))
            zeile = h.erstes(link, "ancestor::div[contains(@class,'cCore-news-teaser')][1]")
            tag = h.datum_de(h.text(h.erstes(zeile, ".//div[contains(@class,'cNews_rowDate')]"))) if zeile is not None else None
            # Liste mit eigener Art: Artikel über die Liste selbst laden, die kanonische Adresse nennt dann die Liste – außer der Link
            # führt schon auf eine Veröffentlichungsseite unter der Liste (Giengen, 16.12.2026)
            url = urljoin(seiten_url, link.get("href"))
            if eigene and kommune.eigene_liste(urlsplit(url).path) != eigene:
                url = f"{kommune.basis}{eigene}?view=publish&item=article&id={m.group(1)}"
            eintraege.setdefault(qid, h.Eintrag(
                schluessel=qid,
                veroeffentlicht_am=datetime(tag.year, tag.month, tag.day, tzinfo=h.BERLIN) if tag else None,
                daten={"titel": titel, "url": url},
            ))
    return list(eintraege.values())


class KommunalCeasyAdapter(h.ListenAdapter):
    kennung = KENNUNG
    listen_waechter = True
    abschnitte_einzeln = True  # eine gescheiterte Vergabeseite hält die übrigen Stellen nicht auf

    def abschnitte(self) -> Iterable[str | None]:
        return [f"{k.basis}{pfad}" for k in KOMMUNEN for pfad in k.listen]

    def _liste(self, url: str) -> bytes:
        antwort = self.abrufer.get(url)
        h.antwort_pruefen(antwort, f"Vergabeseite {url}")
        if b"cNews" not in antwort.content:
            raise RuntimeError(f"Vergabeseite {url}: keine cNews-Liste")
        return antwort.content

    def seiten(self, abschnitt: str | None, modus: Modus, seit: date | None) -> Iterator[list[h.Eintrag]]:
        yield trefferliste(self._liste(abschnitt), abschnitt)

    @staticmethod
    def einzel_url(qid: str, version: int | None = None) -> str:
        kommune, artikel = zerlegen(qid)
        return f"{kommune.basis}{kommune.veroeffentlichung}?view=publish&item=article&id={artikel}"

    def _artikel(self, qid: str, url: str) -> tuple[bytes, str]:
        antwort = self.abrufer.get(url)
        h.antwort_pruefen(antwort, f"Artikel {qid}")
        artikel = zerlegen(qid)[1]
        if f'data-item-id="{artikel}"'.encode() not in antwort.content:
            raise LookupError(f"{qid}: Artikel nicht (mehr) veröffentlicht")
        return antwort.content, url

    def detail(self, eintrag: h.Eintrag) -> tuple[bytes, str, str]:
        # Über den Link der Liste: dessen Veröffentlichungsseite steht in link rel=canonical und zeigt (Riegel,
        # Donaueschingen), ob der Artikel unter „Ausschreibungen“ oder „vergebene Aufträge“ steht
        inhalt, url = self._artikel(eintrag.quell_id, eintrag.daten.get("url") or self.einzel_url(eintrag.quell_id))
        return inhalt, url, eintrag.quell_id

    def einzel_laden(self, qid: str, version: int | None = None) -> tuple[bytes, str]:
        kommune, _ = zerlegen(qid)
        for pfad in kommune.listen:
            url = f"{kommune.basis}{pfad}"
            for eintrag in trefferliste(self._liste(url), url):
                if eintrag.quell_id == qid:
                    return self._artikel(qid, eintrag.daten["url"])
        raise LookupError(f"{qid}: nicht (mehr) auf den Vergabeseiten von {kommune.name}")

    def begleitdateien(self, inhalt: bytes, qid: str) -> list[bytes]:
        pdfs = []
        for url in pdf_links(inhalt):
            antwort = self.abrufer.get(url)
            h.antwort_pruefen(antwort, f"Bekanntmachungs-PDF {qid}")
            if begleit.ist_pdf(antwort.content):  # Anhänge sind auch Bilder oder Word-Dateien
                pdfs.append(antwort.content)
        return pdfs

    def gesamtzahl(self) -> tuple[int, str, int]:
        ids = {e.quell_id for url in self.abschnitte() for e in trefferliste(self._liste(url), url)}
        return len(ids), f"Einträge der {len(list(self.abschnitte()))} Vergabeseiten von {len(KOMMUNEN)} Kommunen", 0

    @staticmethod
    def parse(rohdaten: bytes, abgerufen_am: datetime, quell_url: str, **kwargs) -> Bekanntmachung:
        return bekanntmachung_aus_html(rohdaten, abgerufen_am, kwargs.get("veroeffentlicht_am"))


def _artikel_knoten(doc):
    artikel = h.erstes(doc, "//div[@id='cNews_publish_article'][@data-item-id]")
    if artikel is None:
        raise ValueError(f"{KENNUNG}: kein cNews-Artikel (div#cNews_publish_article)")
    return artikel


def pdf_links(inhalt: bytes) -> list[str]:
    """Anhänge des Artikels (``/ceasy/resource/…``) in der Reihenfolge der Seite."""
    doc = h.dokument(inhalt)
    artikel = _artikel_knoten(doc)
    basis = h.erstes(doc, "//link[@rel='canonical']/@href") or ""
    links = [urljoin(basis, a) for a in artikel.xpath(".//a/@href") if "/ceasy/resource/" in a]
    return list(dict.fromkeys(links))


def _nach_beschriftung(zeilen: list[str], muster: str) -> tuple[str | None, list[str]]:
    """Wert hinter einer Beschriftung (``Auftraggeber:``, ``1. Auftraggeber``) und die folgenden Zeilen."""
    for i, z in enumerate(zeilen):
        m = re.match(rf"^(?:\d+\.\s*)?{muster}\s*:?\s*(.*)$", z, re.I)
        if m:
            rest = m.group(1).strip()
            folgende = zeilen[i + 1:]
            if rest:
                return rest, folgende
            return (folgende[0], folgende[1:]) if folgende else (None, [])
    return None, []


def _frist(text: str, muster: str) -> datetime | None:
    """Erstes Datum (mit Uhrzeit, falls direkt dahinter) bis 60 Zeichen nach der Beschriftung."""
    m = re.search(rf"(?:{muster})[^0-9]{{0,60}}(\d{{1,2}}\.\d{{1,2}}\.\d{{2,4}}(?:[^0-9]{{0,4}}\d{{1,2}}:\d{{2}})?)", text, re.I)
    return h.zeitpunkt_de(m.group(1)) if m else None


def _enthalten(vorspann: str, titel: str) -> bool:
    """Sagt der Vorspann nichts, was die Überschrift nicht schon sagt (Walldürn: „… | Pflasterarbeiten“ / „Ausschreibung
    Pflasterarbeiten“)?"""
    woerter = lambda s: {w for w in re.findall(r"\w+", s.casefold()) if len(w) > 3}  # noqa: E731
    return woerter(vorspann) <= woerter(titel)


def bekanntmachungsart(titel: str, text: str, adresse: str, standard: str = "auftragsbekanntmachung") -> str:
    """Ex post vor ex ante vor Ausschreibung; sagt der Artikel nichts, die Art der Vergabeseiten der Stelle."""
    kopf = f"{titel} {text[:600]}"
    if ex_post_beleg(titel, text) or EX_POST.search(kopf) or EX_POST.search(urlsplit(adresse).path) or VERGABE_TITEL.match(titel):
        return "vergabebekanntmachung"
    if EX_ANTE.search(kopf) or EX_ANTE.search(urlsplit(adresse).path):
        return "vorinformation"
    if AUSSCHREIBUNG.search(kopf):
        return "auftragsbekanntmachung"
    return standard


def bekanntmachung_aus_html(rohdaten: bytes, abgerufen_am: datetime, veroeffentlicht_am: datetime | None = None) -> Bekanntmachung:
    doc = h.dokument(rohdaten)
    artikel = _artikel_knoten(doc)
    kanonisch = h.erstes(doc, "//link[@rel='canonical']/@href")
    if not kanonisch:
        raise ValueError(f"{KENNUNG}: keine kanonische Adresse (link rel=canonical)")
    host = host_kurz(kanonisch)
    if host not in NACH_HOST:
        raise ValueError(f"{KENNUNG}: Auftritt {host} ist nicht angebunden")
    kommune = NACH_HOST[host]
    qid = quell_id(host, artikel.get("data-item-id"))
    ueberschrift = h.erstes(artikel, "./h2 | ./header//h1")  # Landkreis Rottweil: <header><h1>…</h1></header>
    kopfzeilen = [z for z in (rein(x) for x in h.zeilen(ueberschrift)) if z]
    titel = " – ".join(kopfzeilen) or None
    # Untertitel (March: „Auftragsvergabe“ / Gegenstand) gehört zur Überschrift; der Vorspann nur bei einer allgemeinen
    # einzeiligen Überschrift (Walldürn: „Vergabeinformation | Beschränkte Ausschreibung nach VOB“ / Gegenstand)
    untertitel = rein(h.text(h.erstes(artikel, ".//div[@class='cNews_articleSubTitle']")))
    vorspann = [z for z in (rein(x) for x in h.zeilen(h.erstes(artikel, ".//div[@class='cNews_articleTeaser']"))) if z]
    if titel and untertitel and untertitel.casefold() not in titel.casefold():
        titel = f"{titel} – {untertitel}"
    elif titel and vorspann and len(kopfzeilen) == 1 and ALLGEMEIN.match(titel) and not _enthalten(vorspann[0], titel):
        titel = f"{titel} – {vorspann[0]}"
    tag = h.datum_de(h.text(h.erstes(artikel, ".//div[@class='cNews_articleDate']")))
    rumpf = h.erstes(artikel, ".//div[@class='cCore_block']")
    rumpf = artikel if rumpf is None else rumpf
    zeilen = [z for z in (rein(x) for x in h.zeilen(rumpf)) if z and z != "^"]
    text = " ".join(zeilen)
    art = bekanntmachungsart(titel or "", text, kanonisch, kommune.art_der_seite(urlsplit(kanonisch).path))
    name, danach = _nach_beschriftung(zeilen, r"(?:Name\s+und\s+Anschrift\s+(?:des\s+)?)?Auftraggeber(?:in)?")
    if name:
        name = re.split(r",|\s+vertreten durch\s+", name)[0].strip() or None
    adresse = h.adresse_aus_zeilen(danach[:4]) if name else None
    if not name:
        # „Der Gemeindeverwaltungsverband Donaueschingen, Rathausplatz 2, … schreibt … aus“, „Der Wasserwerksverband
        # Liebelsberg informiert über beabsichtigte Vergaben“: die genannte Stelle statt der Kommune des Auftritts
        satz = SATZ_AUFTRAGGEBER.search(f"{titel or ''}\n{text}")
        name = satz.group(1).strip() if satz else None
    nummer = re.search(r"Vergabe-?\s*(?:Nr\.|nummer)\s*:?\s*([A-Za-z0-9][\w/.\-]*)", text)
    verfahren = next((wert for muster, wert in VERFAHREN if re.search(muster, f"{titel} {text}", re.I)), None)
    ordnung = h.vergabeordnung(titel, text)
    if ordnung in ("VOB/A", "VOB/A-EU"):
        auftragsart = "bauleistung"
    elif re.search(r"\blieferung", titel or "", re.I):
        auftragsart = "lieferung"
    elif re.search(r"dienstleistung", titel or "", re.I):
        auftragsart = "dienstleistung"
    else:
        auftragsart = "unbekannt"
    # Verweis auf die Vergabeplattform; Kirchheim verlinkt teils Freitext als Adresse („http://Mehrfamilienhaus …“)
    unterlagen = next((a for a in artikel.xpath(".//a/@href") if re.match(r"^https?://[\w.-]+\.[a-z]{2,}(?:/\S*)?$", a, re.I)
                       and re.search(r"vergabe24\.de|subreport|dtvp\.de|vergabe\.|evergabe", a, re.I)), None)
    return h.bekanntmachung(
        rohdaten,
        quelle=KENNUNG,
        quell_id=qid,
        quell_url=kanonisch,
        abgerufen_am=abgerufen_am,
        bekanntmachungsart=art,
        titel=titel,
        auftraggeber_name=name or kommune.name,
        auftraggeber=adresse,
        referenznummer=nummer.group(1).rstrip(".") if nummer else None,
        verfahrensart=verfahren,
        verfahrensart_eforms=h.verfahrensart_eforms(verfahren),
        vergabeordnung=ordnung,
        auftragsart=auftragsart,
        angebotsfrist=_frist(text, r"Angebotsfrist|Eingang der Angebote|Angebots-\s*/\s*Teilnahmefrist|Angebotsabgabe") if art == "auftragsbekanntmachung" else None,
        eroeffnungstermin=_frist(text, r"Öffnung|Eröffnungstermin|Submission") if art == "auftragsbekanntmachung" else None,
        vergabeunterlagen_url=unterlagen,
        veroeffentlicht_am=datetime(tag.year, tag.month, tag.day, tzinfo=h.BERLIN) if tag else veroeffentlicht_am,
        volltext="\n".join(zeilen) or None,
        volltext_quelle="seite",
        bundesland="BW",
        land="DE",
    )


def bekanntmachung_aus_datei(rohdaten: bytes, abgerufen_am: datetime, veroeffentlicht_am: datetime | None = None, **_) -> Bekanntmachung:
    return bekanntmachung_aus_html(rohdaten, abgerufen_am, veroeffentlicht_am)
