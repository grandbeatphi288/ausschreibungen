"""Vergabebeschlüsse aus kommunalen Amtsblättern, Welle 59 (07.12.2026): ``kommunal-amtsblatt``.

Befund der Recherche-Sitzung (Amtsblätter-Probelauf 07.12.2026, Notiz ``amtsblatt-probelauf-2026-12-07.md``): Gemeinden in
Thüringen, Sachsen und Brandenburg drucken die Beschlüsse ihrer Räte und Ausschüsse im Amtsblatt ab, darunter Vergaben mit
Auftragnehmer („Der Stadtrat beschließt … die Auftragsvergabe … an den wirtschaftlichsten Bieter, Firma Otto Kittel GmbH & Co.,
06686 Lützen“). 89 Kommunen, alle Ausgaben 2026 gelesen: 439 Vergaben mit Firma, nur 10 davon (2,3 %) standen in der DB. Die festen
Regeln (Fassung V3) trafen mit 97,7 % Genauigkeit 76,6 % der gelesenen Vergaben. Vergaben aus Amtsblättern zählen als vergebene
Aufträge (Nutzer 26.11.2026). Angebunden sind die Kommunen, deren Archivseite die Ausgaben führt und in denen die Lesung Vergaben
fand (Stufe 1), seit Welle 62 (09.12.2026) dazu Kommunen beider Probeläufe, in deren gesicherten Texten die Regeln Vergaben finden und
deren Archivseite Ausgaben 2026 liefert (Stufe 2, 11 Kommunen), seit Welle 63 (10.12.2026) Kommunen einer neuen Probe (Ratsbericht-Proben
und Städte in SN/ST/TH/BB, je 3–7 Ausgaben 2026 gelesen), in deren Ausgaben die Regeln Vergaben fanden (Stufe 3, 15 Kommunen).
Stufe 4 (23.12.2026): 12 kleine Gemeinden aus dem Probelauf der Recherche-Sitzung. Stufe 5 (24.12.2026): Archive, die der Probelauf nicht
fand – 12 Gemeinden bei verwaltungsportal.de (Download per Formular, ``vp_ausgaben``) und 7 Einzelwege (Jahr aus der Überschrift,
Ausgabe-Seite eine Ebene höher, Download-Liste als JSON in der Seite, Jahresseite, nur die Ausgabe der Woche). Dazu 12 Blätter bei
eBlättle (myeblaettle.de, ``eblaettle_ausgaben``): Feed der Ausgaben je Blatt, ganzes PDF je Ausgabe ab ``EBLAETTLE_AB``, 12 s Abstand
und Halt nach HTTP 503 (``AmtsblattAdapter._holen``).

Ablauf je Stelle (Kommune):

* Abschnitt = Archivseite (``Stelle.archiv``): Links auf Ausgaben des laufenden Jahres (Jahr in Adresse oder Linktext; „26“ nur als
  eigenes Kürzel im Pfad), ``<base href>`` beachtet; Seiten mit Beschlüssen auf demselben Host (``beschl``/``sitzung`` und das Jahr
  im Ziel) als HTML-Dokument. Auftrag = Dokument (Adresse und Linktext: eine „aktuelle Ausgabe“ unter fester Adresse mit neuem
  Linktext ist ein neues Dokument). Jedes Dokument wird einmal gelesen.
* Dokument (PDF oder HTML): Text je Seite, weiche Trennstriche entfernt; auf Seiten mit Beschlusskontext je Satz die Regeln V3
  (``treffer``): Vergabe-Wort im Satz, kein Ausschluss (Ausschreibungstext, Anzeige, Bauleitplanung, Vordruck …), Auftragnehmer
  über die Muster aus ``ratssysteme`` (Firma/Büro/Rechtsform/„an die … , Ort“) und die Amtsblatt-Formen („Bieter: …“, „Den
  Zuschlag erhält das …“, Handwerksbetrieb mit Namen).
* Je Treffer eine Rohdatei: ZIP mit ``eintrag.json`` (Stelle, Dokument, Seite, Satz, Auftragnehmer) und der Seite des Dokuments
  (``seite.pdf``, die Seite unverändert aus dem PDF herausgelöst, bzw. ``seite.html``).

Quell-ID ``<host><Pfad des Dokuments>#<Anker>``; Anker aus der Beschluss-Nr. (fast immer da: „SR-334/26“, „Beschluss Nr.
15/386/26“) bzw. Auftragnehmer und Betrag, dazu der Auftragnehmer (mehrere Lose in einem Beschluss). Dieselbe Vergabe in
Ausschuss und Rat, in News und PDF: ein Fortschrittsschlüssel ``<host>/b/<Nr>|<Auftragnehmer>`` (sonst Auftragnehmer und Betrag)
verhindert den zweiten Eintrag. Veröffentlichungsdatum nur, wenn Linktext oder Dateiname es ausdrücklich nennen („Amtsblatt vom
27.11.2026“, „Datum: 23.10.2026“); der Beschluss- oder Sitzungstag ist keins (steht im Volltext). Nachträge („Nachtrag“ im Satz)
sind gekennzeichnet. Auftraggeber ist die Körperschaft, deren Gremium beschließt: in Blättern von Verwaltungsgemeinschaften, Ämtern
und erfüllenden Gemeinden die Mitgliedsgemeinde, wenn Satz, Beschluss oder Abschnittskopf sie eindeutig nennen (``auftraggeber``,
seit 11.12.2026 auch über den Seitentext), sonst die Stelle. Verweist der Beschluss auf seine Überschrift („für o. g. Vorhaben“,
Ilmenau), ist sie der Gegenstand im Titel. Archivseiten je Jahrgang (``{jahr}``) gelten für das laufende Jahr, bis März auch das Vorjahr.

Nicht angebunden (Probelauf): Kommunen ohne Archivseite mit Ausgaben (Brieselang, Friedewald, Wiesensteig, Schwepnitz, Weimar,
Dornburg-Camburg; Friedewald und Wiesensteig am 09.12.2026 erneut ohne Ausgaben 2026), Schönwalde-Glien (Archiv ohne Links, 09.12.2026
erneut 0 Ausgaben); nur Fehltreffer der Regeln (Heubach, Brotterode-Trusetal, Eisenhüttenstadt, Selters) oder keine (Bleicherode,
Leiblfing); Lahnstein ohne Archivseite. Palling (Welle 62) über die Übersicht der Sitzungsberichte statt des Amtsblatts.
Markkleeberg, Möttingen, Ruhstorf a. d. Rott antworten HTTP 503 mit Retry-After 43200 (``docs/sperren.md``). Später:
Vergabelisten in Tabellenform („Mitteilung über Auftragsvergaben“).
"""

from __future__ import annotations

import hashlib
import html as html_modul
import io
import json
import re
import zipfile
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from datetime import date, datetime
from urllib.parse import parse_qsl, unquote, urlencode, urljoin, urlsplit

from ausschreibungen.crawler import html_hilfen as h
from ausschreibungen.crawler import ratssysteme as rs
from ausschreibungen.crawler.basis import Auftrag, Modus, Rohdatei
from ausschreibungen.model.schema import Bekanntmachung

KENNUNG = "kommunal-amtsblatt"
_V = "vergabebekanntmachung"
JAHR_AB = 2026  # erste Ausgaben (Probelauf: Jahrgang 2026)
HTML_JE_STELLE = 12  # Beschluss-Seiten (HTML) je Archivseite höchstens (Leubsdorf: Bekanntmachungen und Einladungen gemischt)


# eBlättle (Primo-Verlag, 24.12.2026): Mitteilungsblätter in Süd-Baden-Württemberg auf einem Host (``eblaettle_ausgaben``)
EBLAETTLE_HOST = "myeblaettle.de"
EBLAETTLE_FEED = "https://myeblaettle.de/frontend/mvc/issueFeed/groupsAndIssues?position=0&group={gruppe}&allMode=false&mode=public"
EBLAETTLE_PDF = "https://myeblaettle.de/frontend/catalogs/{katalog}/1/pdf/complete.pdf"
EBLAETTLE_AB = date(2026, 12, 14)  # erste gelesene Ausgaben (keine zeitliche Tiefe nachholen, Projektregel 07.12.2026)
EBLAETTLE_ABSTAND = 12.0  # Sekunden zwischen zwei Abrufen bei myeblaettle.de (Probelauf 23.12.2026: HTTP 503 nach 406 Abrufen mit 6 s)
JAHR = "{jahr}"  # Platzhalter in Archivseiten, die je Jahrgang eine eigene Adresse haben (Ilmenau „…/jahrgang-2026/“)
VORJAHR_BIS_MONAT = 3  # Jahrgangsseiten: bis Ende März auch noch die des Vorjahrs (Dezember-Ausgaben erscheinen spät)


@dataclass(frozen=True)
class Stelle:
    name: str  # Körperschaft (Auftraggeber)
    land: str
    archiv: tuple[str, ...]  # Archivseiten mit den Ausgaben; ``{jahr}`` = Jahrgangsseite (``archiv_urls``)
    # Mitgliedsgemeinden einer Verwaltungsgemeinschaft, deren Beschlüsse die Stadt im eigenen Blatt abdruckt (``auftraggeber``)
    mitglieder: tuple[str, ...] = ()
    # 24.12.2026: Jahr aus der letzten Überschrift „<h2>2026</h2>“ vor dem Link, wenn Adresse und Linktext keins nennen (Tegernheim:
    # „Mitteilungsblatt Nr. 1“ unter je einer Überschrift je Jahrgang)
    ueberschrift_jahr: bool = False
    # 24.12.2026: Muster für Ausgabe-Seiten (HTML) desselben Hosts, deren PDF eine Ebene tiefer liegt (Aying: ein Beitrag je Ausgabe
    # „/gemeindeblatt-6-26/“); ohne die Grenze ``HTML_JE_STELLE``
    ausgabe_seiten: str | None = None

    @property
    def host(self) -> str:
        """Host der Archivseite; bei eBlättle (ein Host für alle Blätter) Host und Gruppe, damit Fortschritt und Abgleich je Blatt gelten."""
        teile = urlsplit(self.archiv[0])
        if teile.netloc.lower() == EBLAETTLE_HOST:
            return f"{EBLAETTLE_HOST}/{dict(parse_qsl(teile.query)).get('group', '')}"
        return teile.netloc.lower()


def archiv_jahre(heute: date) -> list[int]:
    """Jahrgänge der Jahrgangsseiten: das laufende Jahr, bis ``VORJAHR_BIS_MONAT`` auch das Vorjahr (nie vor ``JAHR_AB``)."""
    jahre = [heute.year - 1, heute.year] if heute.month <= VORJAHR_BIS_MONAT else [heute.year]
    return [j for j in jahre if j >= JAHR_AB]


def archiv_urls(stelle: Stelle, jahre: Iterable[int]) -> list[tuple[str, int | None]]:
    """Archivseiten der Stelle mit Jahrgang (None bei fester Adresse). Befund 11.12.2026: Ilmenau führt je Jahrgang eine eigene Seite
    („…/amtsblatt/jahrgang-2026/“); fest eingetragen wäre ab Januar 2027 nur noch der alte Jahrgang gelesen worden."""
    jahre = list(jahre)
    aus: list[tuple[str, int | None]] = []
    for u in stelle.archiv:
        aus += [(u.replace(JAHR, str(j)), j) for j in jahre] if JAHR in u else [(u, None)]
    return aus


# Stufe 1 (Übergabe der Recherche-Sitzung 07.12.2026, ``amtsblatt-probelauf-kommunen.tsv``, Spalte ``lesung_auftrag_2026`` > 0):
# Archivseiten, die im Probelauf Ausgaben 2026 lieferten. Kommentar: Vergaben 2026 laut Lesung (Januar bis November).
STELLEN: tuple[Stelle, ...] = (
    Stelle("Verwaltungsgemeinschaft Hohe Rhön", "TH", ("https://vghoherhoen.de/amtsblatt-2",)),  # 54
    Stelle("Stadt Apolda", "TH", ("https://www.apolda.de/rathaus-service/buergerservice/amtsblaetter",)),  # 37
    Stelle("Gemeinde Kolkwitz", "BB", ("https://gemeinde-kolkwitz.de/amtsblatt/",)),  # 24
    Stelle("Gemeinde Helbedündorf", "TH", ("https://helbeduendorf.de/amtsblatt-online",)),  # 23
    Stelle("Gemeinde Masserberg", "TH", ("https://masserberg.de/rathaus/amtsblatt",)),  # 23
    Stelle("Amt Peitz", "BB", ("https://peitz.de/peitzer-land-echo-amtsblatt",)),  # 18
    Stelle("Lutherstadt Eisleben", "ST", ("https://www.eisleben.eu/B%C3%BCrgerservice/Amtliche-Bekanntmachungen/Amtsblatt/",)),  # 18
    Stelle("Verwaltungsgemeinschaft Artern", "TH", ("https://artern.de/rathaus/amtsblatt/amtsblatt-{jahr}.html",)),  # 16
    Stelle("Gemeinde Leubsdorf", "SN", ("https://www.leubsdorf-sachsen.de/news/index.php?rubrik=2726",)),  # 15
    Stelle("Gemeinde Rosenthal am Rennsteig", "TH", ("https://www.rosenthal-am-rennsteig.de/de/verwaltungsportal-buergerservice/verwaltungsportal-amtsblatt/",)),  # 15
    Stelle("Gemeinde Veilsdorf", "TH", ("https://veilsdorf.de/amtsblatt",)),  # 13
    Stelle("Gemeinde Mülsen", "SN", ("https://www.muelsen.de/inhalte/muelsen/_inhalt/rathaus/amtsblatt/amtsblatt",)),  # 12
    Stelle("Markt Zeitlofs", "BY", ("https://www.markt-zeitlofs.de/gemeindebote/",)),  # 12
    Stelle("Stadt Bernsdorf", "SN", ("https://www.bernsdorf.de/amtsblatt-bernsdorfer-stadtanzeiger.html",)),  # 11
    Stelle("Stadt Freiberg", "SN", ("https://www.freiberg.de/stadt-und-buerger/aktuelles/amtsblatt",
                                    "https://www.freiberg.de/stadt-und-buerger/aktuelles/elektronisches-amtsblatt")),  # 11
    Stelle("Gemeinde Neuenhagen bei Berlin", "BB", ("https://www.neuenhagen-bei-berlin.de/startseite-de/politik-verwaltung/rathaus/amtsblatt/",)),  # 11
    Stelle("Gemeinde Neukieritzsch", "SN", ("https://www.neukieritzsch.de/gemeindebote",)),  # 11
    Stelle("Gemeinde Reinsberg", "SN", ("https://gemeinde-reinsberg.de/rathaus-und-verwaltung/amtsblatt/",)),  # 10
    Stelle("Stadt Schleiz", "TH", ("https://schleiz.de/stadt-verwaltung/buergerservice/amtsblatt",)),  # 9
    Stelle("Bergstadt Schneeberg", "SN", ("https://www.bergstadt-schneeberg.de/seite/593159/amtsblatt.html",)),  # 9
    Stelle("Gemeinde Kyffhäuserland", "TH", ("https://www.kyffhaeuser-land.de/de/buergerservice/amtsblaetter.html",)),  # 7
    Stelle("Stadt Riesa", "SN", ("https://riesa.de/amtsblatt",)),  # 7
    Stelle("Stadt Oberhof", "TH", ("https://www.stadt-oberhof.de/stadtbote/",)),  # 6
    Stelle("Gemeinde Uckerland", "BB", ("https://www.uckerland.de/gemeindeverwaltung/verwaltung/amtsblatt",)),  # 6
    Stelle("Stadt Blankenhain", "TH", ("https://www.blankenhain.de/aktuelles/amtsblatt/amtsblatt-aktuell/",
                                       "https://www.blankenhain.de/aktuelles/amtsblatt/amtsblatt-archiv/")),  # 5
    Stelle("Gemeinde Priestewitz", "SN", ("https://www.priestewitz.de/de/amtsblatt.html",)),  # 5
    Stelle("Gemeinde Schwielowsee", "BB", ("https://www.schwielowsee.de/buergerservice/amtsblatt.html",)),  # 5
    Stelle("Stadt Frankenberg/Sa.", "SN", ("https://www.frankenberg-sachsen.de/Aktuell/amtsblatt/",)),  # 4
    Stelle("Stadt Meißen", "SN", ("https://www.stadt-meissen.de/de/service-amtsblatt.html", "https://www.stadt-meissen.de/de/amtsblatt-{jahr}.html")),  # 4
    Stelle("Markt Eschau", "BY", ("https://www.eschau.de/rathaus-und-buergerservice/amts-und-mitteilungsblatt/",)),  # 2
    Stelle("Gemeinde Nellingen", "BW", ("https://www.nellingen.de/rathaus-politik/mitteilungsblatt/allgemein",
                                        "https://www.nellingen.de/rathaus-politik/mitteilungsblatt/archiv")),  # 2
    Stelle("Verwaltungsgemeinschaft Nottertal-Heilinger Höhen", "TH", ("https://www.nottertal-heilingerhoehen.de/downloads-kategorie/amtsblatt/",)),  # 2
    Stelle("Stadt Lößnitz", "SN", ("https://www.stadt-loessnitz.de/de/heimatblatt.html",)),  # 1
    # 09.12.2026 (Nutzer: „soll wieder rein“): Gemeindeanzeiger mit Vergabebeschlüssen des Gemeinderats (GR 8/112/2026, 8/121/2026);
    # auf der Ausschreibungsseite (kommunal-typo3) bleiben die Ausgaben ausgeschlossen, dort wären es ganze Hefte als Ausschreibung
    Stelle("Gemeinde Stützengrün", "SN", ("https://www.stuetzengruen.de/deutsch/buergerservice/aktuelles/gemeindeanzeiger",)),
    # Stufe 2 (Welle 62, 09.12.2026): weitere Kommunen der beiden Probeläufe (``amtsblatt-probelauf-*.tsv``, ``amtsblatt2/abruf.json``),
    # deren Archivseite Ausgaben 2026 führt (Probe 09.12.2026, je Kommune eine Archivseite, Zahl der Ausgaben) und in deren gesicherten
    # Texten die Regeln Vergaben finden. Kommentar: Vergaben laut Lesung bzw. Regeltreffer in den gelesenen Ausgaben (echt/falsch).
    Stelle("Gemeinde Palling", "BY", ("https://www.palling.de/rathaus-service/aktuelles/aus-dem-gemeinderat",)),  # Lesung 13; Sitzungsberichte (HTML), nicht geprobt
    Stelle("Gemeinde Mohlsdorf-Teichwolframsdorf", "TH", ("https://www.mohlsdorf-teichwolframsdorf.de/verwaltung/amtsblatt/",)),  # 17 Ausg.; Regeln 7 in 05/2026
    Stelle("Gemeinde Bruckberg", "BY", ("https://www.bruckberg.org/mitteilungsblatt/",)),  # 3 Ausg.; Regeln 4 (3 echt, 1 abgelehnter Nachtrag)
    Stelle("Gemeinde Unterwellenborn", "TH", ("https://unterwellenborn.de/gemeindeamt/downloads/amtsblatt.html",)),  # 11 Ausg.; Regeln 3 (2 echt)
    Stelle("Stadt Greiz", "TH", ("https://www.greiz.de/verwaltung/buergermagazin-amtsblatt",)),  # 12 Ausg.; Regeln 2 in 11/2026 (1 echt)
    Stelle("Stadt Wilthen", "SN", ("https://www.wilthen.de/stadtanzeiger.html",)),  # nur die neueste Ausgabe verlinkt; Regeln 2 (2 echt)
    Stelle("Gemeinde Steinach", "BY", ("https://gemeinde-steinach.de/gemeinde/gemeindebote/gemeindebote-lesen.html",)),  # 3 Ausg. + Sitzungen 2026; Regeln 2 (1 echt)
    Stelle("Stadt Oederan", "SN", ("https://www.oederan.de/stadt-buergerservice/amstblatt/aktuell",
                                   "https://www.oederan.de/stadt-buergerservice/amstblatt/archiv")),  # Lesung 2 Nachträge; Regeln 1; Archiv nicht geprobt
    Stelle("Gemeinde Jahnsdorf/Erzgeb.", "SN", ("https://www.jahnsdorf-erzgeb.de/rathaus/gemeindeblaetter",
                                                "https://www.jahnsdorf-erzgeb.de/rathaus/gemeindeblaetter/jahr/{jahr}")),  # 3 Ausg.; Regeln 1; Jahresseite nicht geprobt
    Stelle("Stadt Welzow", "BB", ("https://www.welzow.de/index.php/index.php/amtsblatt.html",)),  # 8 Ausg.; Regeln 1 (DEGAT, HA023/26)
    Stelle("Stadt Forst (Lausitz)", "BB", ("https://www.forst-lausitz.de/amtsblatt.126499.htm",)),  # 5 Ausg.; Regeln 1 (Abschlussprüfer)
    # Stufe 3 (Welle 63, 10.12.2026): die beiden Probeläufe sind ausgeschöpft. Neue Kandidaten: Kommunen der Ratsbericht-Proben
    # (26./27.11.2026) außerhalb der 89, dazu Städte in SN/ST/TH/BB von der Startseite aus (Archivseite über die Links „Amtsblatt“,
    # „Stadtanzeiger“ …), zusammen rund 180 Kommunen. Je Kommune Archivseite und 3–4 Ausgaben 2026 am 10.12.2026 gelesen (eigener
    # User-Agent, 5 s je Host), angebunden die mit Vergaben nach den Regeln V3. Kommentar: Ausgaben 2026 auf der Archivseite;
    # Regeltreffer in den gelesenen Ausgaben; erwartete Vergaben im Jahr (hochgerechnet).
    # Ilmenau: je Jahrgang eine Seite (``{jahr}``, ``archiv_urls``)
    Stelle("Stadt Ilmenau", "TH", ("https://www.ilmenau.de/de/buergerservice/aktuelles/veroeffentlichungen/amtsblatt/jahrgang-{jahr}/",)),  # 11; 29 in 6; ~50/Jahr
    Stelle("Stadt Weißwasser/O.L.", "SN", ("https://www.weisswasser.de/buergerservice/politik/amtsblatt/",)),  # 26; 8 in 7; ~25/Jahr
    Stelle("Stadt Sondershausen", "TH", ("https://www.sondershausen.de/amtsblatt.html",)),  # 11; 11 in 6; ~20/Jahr
    Stelle("Stadt Werdau", "SN", ("https://www.werdau.de/de/amtsblatt-und-publikationen.html",)),  # 10; 10 in 6; ~18/Jahr
    Stelle("Stadt Crimmitschau", "SN", ("https://www.crimmitschau.de/de/amtsblatt.html",)),  # 12; 8 in 6; ~15/Jahr
    Stelle("Stadt Weißenfels", "ST", ("https://www.weissenfels.de/B%C3%BCrgerservice/Wei%C3%9Fenfelser-Amtsblatt/Amtsblatt-Archiv/",)),  # 7; 8 in 6 (mit „Zuschlagserteilung“); ~15/Jahr
    Stelle("Stadt Zittau", "SN", ("https://zittau.de/buergerservice/news-angebote-ausschreibungen/stadtanzeiger",)),  # 10; 6 in 6; ~10/Jahr
    Stelle("Stadt Zschopau", "SN", ("https://www.zschopau.de/buergerservice/stadtkurier",)),  # 13 Ausg. + 6 Sitzungsseiten; 3 in 7; ~6/Jahr
    Stelle("Stadt Döbeln", "SN", ("https://www.doebeln.de/aktuell/publikationen/doblina-rathausjournal",)),  # 8 (Rathausjournal); 2 in 1; ~5/Jahr
    Stelle("Gemeinde Fahrenzhausen", "BY", ("https://fahrenzhausen.de/bericht-aus-dem-gemeinderat/",)),  # 2 Niederschriften + 2 TOP-Seiten; 3 in 2; ~4/Jahr
    Stelle("Stadt Treffurt", "TH", ("https://www.treffurt.de/bekanntmachungen",)),  # 5 Seiten „Stadtratsbeschlüsse vom …“ (HTML); 23 in 4; ~40/Jahr
    Stelle("Stadt Ebersbach-Neugersdorf", "SN", ("https://www.ebersbach-neugersdorf.de/buergerverwaltung/aktuelles/elektronisches-amtsblatt/",)),  # 34; 6 in 4; ~30/Jahr
    Stelle("Stadt Schkeuditz", "SN", ("https://www.schkeuditz.de/stadt-buergerservice/aktuelles/schkeuditzer-bote-mit-amtsblatt/",)),  # 12; 4 in 4; ~12/Jahr
    # Oelsnitz druckt als erfüllende Gemeinde die Beschlüsse des Gemeinderats Triebel/Vogtl. ab („Verwaltungsgemeinschaft Oelsnitz/
    # Vogtl., Bösenbrunn, Eichigt und Triebel/Vogtl.“, Stadtanzeiger März 2026)
    Stelle("Stadt Oelsnitz/Vogtl.", "SN", ("https://www.oelsnitz.de/service/stadtanzeiger",),
           mitglieder=("Bösenbrunn", "Eichigt", "Triebel/Vogtl.")),  # 13; 4 in 4; ~12/Jahr (auch Gemeinderat Triebel)
    Stelle("Stadt Ronneburg", "TH", ("https://ronneburg.de/news/amtsblatt/",)),  # 12; 5 in 4; ~12/Jahr
    # Stufe 4 (23.12.2026, Nutzer über die Recherche-Sitzung: „Ja, übergeben“): kleine Gemeinden ohne Treffer in der DB mit eigenem
    # Amtsblatt (Probelauf 23.12.2026: 80 Gemeinden zufällig aus BW/BY/SN/HE/TH, bis zu 10 Ausgaben 2026 je Gemeinde, 77 echte Vergaben
    # in 13 Blättern; ``amtsblatt-probelauf-2026-12-23.tsv``). Archivseite je Stelle am 23.12.2026 mit ``dokumente`` geprüft.
    # Kommentar: Ausgaben 2026 auf der Archivseite; Vergaben nach Handprüfung in den gelesenen Ausgaben. Nicht dabei: Raisting (keine
    # Archivseite, je Ausgabe ein eigener Artikel), Neubeuern (einziger Treffer war eine Wohnungsvergabe).
    Stelle("Gemeinde Drei Gleichen", "TH", ("https://gemeinde-drei-gleichen.de/rathaus/amtsblatt/",),
           mitglieder=("Günthersleben-Wechmar",)),  # 12; 42 in 10 („Drei Gleichen Bote“, erfüllende Gemeinde)
    Stelle("Gemeinde Käbschütztal", "SN", ("https://gemeinde-kaebschuetztal.de/gemeinde/gemeindeblatt",)),  # 16; 11
    Stelle("Gemeinde Unterschneidheim", "BW", ("https://www.unterschneidheim.de/rathaus-gemeinderat/amtsblatt/default-5b1702cca5",)),  # 48; 7
    Stelle("Stadt Hayingen", "BW", ("https://www.hayingen.de/amtsblatt.html",)),  # 50; 3
    Stelle("Gemeinde Meißenheim", "BW", ("https://meissenheim.de/amtsblaetter-{jahr}/",)),  # 50; 2 (Jahrgangsseite)
    Stelle("Gemeinde Lichtenstein", "BW", ("https://www.gemeinde-lichtenstein.de/buerger/rathaus-service/amtsblatt",)),  # 49; 2
    Stelle("Gemeinde Friedenweiler", "BW", ("https://www.friedenweiler.de/friedenweiler/mitteilungsblatt",)),  # 23; 2
    Stelle("Gemeinde Wilhelmsthal", "BY", ("https://wilhelmsthal.de/infoblatt/",)),  # 13; 1 (EU-Planungsvergabe)
    Stelle("Gemeinde Johanniskirchen", "BY", ("https://johanniskirchen.de/Aktuelles/Gemeindeblatt-GI/",)),  # 7; 1
    Stelle("Gemeinde Hergatz", "BY", ("https://www.hergatz.de/buergerservice/gemeindeblatt",)),  # nur die neueste Ausgabe verlinkt; 1
    Stelle("Stadt Roßwein", "SN", ("https://www.rosswein.de/amtsblatt/",)),  # 12; 1
    Stelle("Gemeinde Bad Klosterlausnitz", "TH", ("https://bad-klosterlausnitz.de/rathaus/buergerservice/amtsblatt",)),  # 17; 1
    # Stufe 5 (24.12.2026, Nutzer über die Recherche-Sitzung: „Machen“): Archive der 43 Gemeinden, bei denen der Probelauf vom 23.12.2026
    # keine Ausgaben fand (``amtsblatt-archivseiten-43-2026-12-23.tsv``). Vergaben dort noch nicht gezählt; Kommentar: Ausgaben 2026.
    # Verwaltungsportal: Download per Formular (``vp_ausgaben``)
    Stelle("Gemeinde Neukirch", "BW", ("https://www.neukirch-gemeinde.de/amtsblatt/index.php",)),  # 41
    Stelle("Gemeinde Eckersdorf", "BY", ("https://www.eckersdorf.de/veroeffentlichung/typ/656",)),  # 12 (monatlich, 40–64 MB)
    Stelle("Gemeinde Heinersreuth", "BY", ("https://www.heinersreuth.de/amtsblatt/index.php",)),
    Stelle("Gemeinde Meißner", "HE", ("https://www.gemeinde-meissner.de/amtsblatt/index.php",)),  # 50
    Stelle("Gemeinde Großhartmannsdorf", "SN", ("https://www.grosshartmannsdorf.de/amtsblatt/index.php",)),  # 11
    Stelle("Gemeinde Göda", "SN", ("https://www.goeda.de/amtsblatt/index.php",)),  # 39
    Stelle("Gemeinde Jahnatal", "SN", ("https://www.gemeinde-jahnatal.de/amtsblatt/index.php",)),  # 13
    # Spreetal nur über http (24.12.2026: https „Network is unreachable“, http liefert die Seite)
    Stelle("Gemeinde Spreetal", "SN", ("http://www.spreetal.de/amtsblatt/index.php",)),  # Spreetaler Infoblatt
    Stelle("Gemeinde Wechselburg", "SN", ("https://www.wechselburg.de/amtsblatt/index.php",)),  # 12
    Stelle("Stadt Ebeleben", "TH", ("https://www.ebeleben.de/amtsblatt/index.php",)),  # 24 (erfüllende Gemeinde)
    # Hohenstein (gemeindehohenstein-harz.de, 5 Ausgaben, ~10 Vergaben je Ausgabe) noch nicht: die Regeln lesen dort Los-Titel als Firma
    # („Los 2: Brandschutzschottungen Leitungen Decke KG zu EG – Vergabe an: Fa. Mock Isoliertechnik GmbH“) und die gesperrt gesetzte
    # Beschluss-Nr. („B e s c h l u s s – Nr. 108 – 08.GR/2026“) nicht; die Satztrennung dafür änderte die erste Lesung aller Stellen
    Stelle("Gemeinde Kraftsdorf", "TH", ("https://www.kraftsdorf.de/amtsblatt/index.php",)),  # 15
    Stelle("Stadt Leutenberg", "TH", ("https://www.leutenberg.de/amtsblatt/index.php",)),  # 13
    # Einzelwege
    Stelle("Gemeinde Tegernheim", "BY", ("https://www.tegernheim.de/Rathaus/Mitteilungsblatt/",), ueberschrift_jahr=True),  # 4 je Jahr
    Stelle("Gemeinde Werther", "TH", ("https://www.gemeinde-werther.de/inhalte/gemeinde-werther/_inhalt/gemeindeverwaltung/amtsblatt/amtsblatt",)),  # 12
    Stelle("Gemeinde Aying", "BY", ("https://aying.de/ayinger-gemeindeblatt/",), ausgabe_seiten=r"aying\.de/gemeindeblatt-\d+-\d\d/?$"),  # 6
    Stelle("Gemeinde Pfaffenhofen a.d.Glonn", "BY",
           ("https://www.pfaffenhofen-glonn.de/unsere-gemeinde/buergerinformationen-gemeindeblaetter/{jahr}",)),  # 3 (Jahresseite)
    # nur die Ausgabe der laufenden Woche (kein Archiv), je Mitgliedsgemeinde ein Blatt; der Nachtlauf holt sie jede Woche ab
    Stelle("Verwaltungsgemeinschaft Dirlewang", "BY", ("https://www.vg-dirlewang.de/aktuelle-ausgabe.html",),
           mitglieder=("Apfeltrach", "Dirlewang", "Stetten", "Unteregg")),
    Stelle("Stadt Johanngeorgenstadt", "SN", ("https://www.johanngeorgenstadt.de/startseite/buergerservice/stadtverwaltung/amtsblatt/",)),  # 12 (JSON)
    Stelle("Gemeinde Waldaschaff", "BY", ("https://amtsblatt-bhw.de/archiv",)),  # ~48 (MEDIAatrium, PDF je Kalenderwoche)
    # eBlättle (Primo-Verlag, myeblaettle.de): 182 Blätter in 13 Kreisen Süd-Baden-Württembergs, 81 davon für Gemeinden ohne Treffer in
    # der DB. Probelauf 23.12.2026 (Recherche-Sitzung, 58 Blätter, 348 Ausgaben, Regeln V3): 42 Treffer, 34 echte Vergaben, in 16
    # Blättern. Angebunden zuerst die Blätter mit echten Vergaben (ohne Friedenweiler, das eine eigene Stelle hat; ohne Breitnau,
    # Bollschweil, Mühlhausen-Ehingen mit nur Fehltreffern). Je Blatt der Feed der Ausgaben, je Ausgabe das ganze PDF, 12 s Abstand
    # (``EBLAETTLE_ABSTAND``), bei HTTP 503 keine weiteren Abrufe im Lauf. Kommentar: echte Vergaben im Probelauf (6 Ausgaben).
    Stelle("Gemeinde Mühlingen", "BW", (EBLAETTLE_FEED.format(gruppe=1361),)),  # 6
    Stelle("Gemeinde St. Märgen", "BW", (EBLAETTLE_FEED.format(gruppe=1299),)),  # 4
    Stelle("Gemeinde Ertingen", "BW", (EBLAETTLE_FEED.format(gruppe=24481),)),  # 2 (+ 2 ältere, nur erwähnt)
    Stelle("Gemeinde Maulburg", "BW", (EBLAETTLE_FEED.format(gruppe=1375),)),  # 4
    Stelle("Gemeinde Frickingen", "BW", (EBLAETTLE_FEED.format(gruppe=1285),)),  # 3
    Stelle("Gemeinde Eisenbach (Hochschwarzwald)", "BW", (EBLAETTLE_FEED.format(gruppe=1329),)),  # 2
    Stelle("Gemeinde St. Peter", "BW", (EBLAETTLE_FEED.format(gruppe=1313),)),  # 2
    Stelle("Gemeinde Schwörstadt", "BW", (EBLAETTLE_FEED.format(gruppe=1377),)),  # 2
    Stelle("Gemeinde Sipplingen", "BW", (EBLAETTLE_FEED.format(gruppe=1286),)),  # 1
    Stelle("Stadt Bad Schussenried", "BW", (EBLAETTLE_FEED.format(gruppe=1619),)),  # 1
    Stelle("Gemeinde Gottenheim", "BW", (EBLAETTLE_FEED.format(gruppe=1320),)),  # 1
    Stelle("Gemeinde Krauchenwies", "BW", (EBLAETTLE_FEED.format(gruppe=23001),)),  # 1
)
NACH_HOST = {s.host: s for s in STELLEN}
NACH_ARCHIV = {u: s for s in STELLEN for u in s.archiv}


def stelle_der_url(url: str) -> Stelle:
    return NACH_ARCHIV.get(url) or NACH_HOST[urlsplit(url).netloc.lower()]


# --- Archivseite ---------------------------------------------------------------------------------------------------------

LINK = re.compile(r'<a\b[^>]*?\bhref\s*=\s*["\']([^"\']+)["\'][^>]*>(.*?)</a\s*>', re.S | re.I)
BASIS = re.compile(r'<base\b[^>]*\bhref\s*=\s*["\']([^"\']+)["\']', re.I)
PDFISCH = re.compile(r"(?i)\.pdf\b|download|getlink|datei/anzeigen|loaddocument|d=attachment|/media/|fileadmin|wp-content/uploads|getfile|/files/")
# Kein Amtsblatt: Termine, Preislisten, Satzungen, Formulare … (Probelauf)
WEG = re.compile(r"(?i)redaktionsschluss|redaktionsstatut|erscheinungs|termine?_|terminplan|termine\s+20|anzeigenpreis|mediadaten|preisliste|"
                 r"datenschutz|impressum|satzung|haushalt|wahl|formular|antrag|flyer|plakat|kalender|abfall|müll|muell|bebauungsplan|"
                 r"bestellschein|gottesdienst|gd-anzeiger")  # 24.12.2026 (Dirlewang): Gottesdienstanzeiger neben den Blättern
BESCHL_HTML = re.compile(r"(?i)beschl|sitzung|gemeinderat|stadtrat|gemeindevertret|hauptausschuss|bauausschuss")
FLUECHTIG = {"tmstv"}  # Zeitstempel in Download-Adressen (Zeitlofs): wechselt, die Datei bleibt


def _text(roh: str) -> str:
    return h.norm(html_modul.unescape(re.sub(r"<[^>]+>", " ", roh))) or ""


def ohne_fluechtiges(url: str) -> str:
    teile = urlsplit(url)
    q = [(k, v) for k, v in parse_qsl(teile.query, keep_blank_values=True) if k.lower() not in FLUECHTIG]
    return teile._replace(query=urlencode(q), fragment="").geturl()


def ist_jahrgang(url: str, linktext: str, jahr: int) -> bool:
    """Ausgabe des Jahres ``jahr``: das Jahr in Adresse oder Linktext; „26“ nur als eigenes Kürzel im Pfad („PLE_01_26“),
    nicht wenn eine andere Jahreszahl dasteht (Blankenhain „2014-04-26“)."""
    z = unquote(url) + " " + linktext
    im_text = re.findall(r"(?<!\d)20\d\d(?!\d)", linktext)
    if im_text and str(jahr) not in im_text:
        return False  # Peitz: „Ausgabe 12/2025“, „Ausgabe 01/2011“ im Ordner …/2026/
    if str(jahr) in z:
        return True
    if re.search(r"(?<!\d)20\d\d(?!\d)", z):
        return False
    kurz = f"{jahr % 100:02d}"
    return bool(re.search(rf"(?<![\d.]){kurz}(?![\d.])", unquote(urlsplit(url).path)))


@dataclass(frozen=True)
class Dokument:
    url: str
    linktext: str
    html: bool  # Beschluss-Seite statt PDF
    # 24.12.2026: Download über das Formular der Seite (Verwaltungsportal: verborgene Felder ``hash`` und ``form``), sonst leer
    post: tuple[tuple[str, str], ...] = ()


# --- Verwaltungsportal (24.12.2026) ---------------------------------------------------------------------------------------------
# Befund der Recherche-Sitzung (Archivseiten der 43 Gemeinden ohne Archiv im Probelauf 23.12.2026): Gemeinden mit einer Seite bei
# verwaltungsportal.de führen ihr Blatt als Tabelle „Ausgabe | Erschienen | Download“; der Download ist kein Link, sondern ein Formular
# mit zwei verborgenen Feldern (``hash``, ``form=gazette_<n>``, Eckersdorf ``publication_<n>``), das die Seite selbst per POST an
# sich schickt und das PDF zurückbekommt. Kein Eingabefeld, keine Daten von uns; ``hash`` ist je Ausgabe fest (Göda 24.12.2026: 39
# von 39 gleich nach dem Neuladen, POST ohne Cookie lieferte das PDF). Die Ausgabe bekommt eine eigene Adresse mit dem
# Formularnamen (``FORMULAR``), der Abruf geht per POST an die Seite ohne diesen Zusatz (``formular_ziel``). „Erschienen“ ist das
# Ausgabedatum der Quelle („Nr. 43/2026 vom 28.10.2026“ im Linktext, ``ausgabe_datum``).
FORMULAR = "vp-formular"
VP_FORM = re.compile(r"<form\b[^>]*?\baction=\"([^\"]*)\"[^>]*>(?:(?!</form>).)*?\bname=\"hash\"\s+value=\"([0-9a-f]+)\""
                     r"(?:(?!</form>).)*?\bname=\"form\"\s+value=\"((?:gazette|publication)_\d+)\"", re.S | re.I)
# Zusammenhang je Formular: ab der letzten Tabellenzeile bzw. Kachel davor (Heinersreuth 24.12.2026: Kacheln „<article class=
# "gazette-tab"><time …>15.12.2026</time><h3>Ausgabe Nr. 563/2026</h3><form …>“ statt einer Tabelle)
VP_ANFANG = re.compile(r"<tr\b|<article\b", re.I)
VP_ZELLE = re.compile(r"<td\b[^>]*>(.*?)</td>", re.S | re.I)
VP_KOPF = re.compile(r"<h[2-6]\b[^>]*>(.*?)</h[2-6]>", re.S | re.I)
_DATUM_ZELLE = re.compile(r"^\d{1,2}\.\d{1,2}\.20\d\d$")
_DATUM_IM_TEXT = re.compile(r"(?<![\d.])\d{1,2}\.\d{1,2}\.20\d\d(?![\d.])")
VP_ZUSAMMENHANG_MAX = 3000  # Zeichen vor dem Formular höchstens


def formular_ziel(url: str) -> str:
    """Adresse für den POST: die Ausgabe-Adresse ohne den Zusatz ``vp-formular``."""
    teile = urlsplit(url)
    q = [(k, v) for k, v in parse_qsl(teile.query, keep_blank_values=True) if k != FORMULAR]
    return teile._replace(query=urlencode(q), fragment="").geturl()


def vp_ausgaben(seite: str, url: str) -> list[Dokument]:
    """Ausgaben einer Verwaltungsportal-Seite: je Download-Formular Ausgabe und Erschienen aus der Tabellenzeile (``<td>``) bzw. der
    Kachel (Überschrift, ``<time>``) davor."""
    aus = []
    for m in VP_FORM.finditer(seite):
        action, hash_, form = m.groups()
        vor = seite[max(0, m.start() - VP_ZUSAMMENHANG_MAX):m.start()]
        anfaenge = list(VP_ANFANG.finditer(vor))
        vor = vor[anfaenge[-1].start():] if anfaenge else ""
        zellen = [_text(z).replace("\u200b", "").strip() for z in VP_ZELLE.findall(vor)]
        koepfe = [_text(z).replace("\u200b", "").strip() for z in VP_KOPF.findall(vor)]
        ausgabe = (zellen[0] if zellen else koepfe[-1] if koepfe else "") or form
        datum = next((z for z in zellen[1:] if _DATUM_ZELLE.match(z)), None)
        if datum is None and not zellen and (d := _DATUM_IM_TEXT.search(_text(vor).replace("\u200b", ""))):
            datum = d.group(0)  # Kachel: „<time …>15.12.2026</time>“
        ziel = urljoin(url, html_modul.unescape(action.split("#")[0])) or url
        teile = urlsplit(ziel)
        q = parse_qsl(teile.query, keep_blank_values=True) + [(FORMULAR, form)]
        aus.append(Dokument(teile._replace(query=urlencode(q)).geturl(), f"{ausgabe} vom {datum}" if datum else ausgabe, False,
                            (("hash", hash_), ("form", form))))
    return aus


# JSON in der Seite (Johanngeorgenstadt, 24.12.2026: ``:initial-download-items="[{… "fileName":"…","downloadHref":"…"}]"``)
DOWNLOAD_JSON = re.compile(r'"fileName"\s*:\s*"([^"]{1,200})".{0,800}?"downloadHref"\s*:\s*"(https?://[^"]+)"', re.S)
UEBERSCHRIFT_JAHR = re.compile(r"<h[1-6]\b[^>]*>\s*(20\d\d)\s*</h[1-6]>", re.I)


def dokumente(roh: bytes, url: str, jahr: int, stelle: Stelle | None = None) -> list[Dokument]:
    """Ausgaben des Jahres auf einer Archivseite (PDF-artige Links) und Beschluss-Seiten desselben Hosts (HTML); seit 24.12.2026 auch
    Download-Formulare des Verwaltungsportals (``vp_ausgaben``), Download-Listen als JSON in der Seite und – je nach Stelle – Jahr aus
    der Überschrift bzw. Ausgabe-Seiten eine Ebene höher (``Stelle.ueberschrift_jahr``, ``Stelle.ausgabe_seiten``)."""
    if urlsplit(url).netloc.lower() == EBLAETTLE_HOST:
        return [d for d in eblaettle_ausgaben(roh) if ist_jahrgang(d.url, d.linktext, jahr)]
    seite = roh.decode("utf-8", "replace")
    if b := BASIS.search(seite):
        url = urljoin(url, html_modul.unescape(b.group(1).strip()))  # <base href> (Unterwellenborn)
    host = urlsplit(url).netloc.lower()
    aus: dict[str, Dokument] = {}
    for d in vp_ausgaben(seite, url):
        if ist_jahrgang(d.url, d.linktext, jahr) and not WEG.search(d.linktext):
            aus[d.url] = d
    json_seite = html_modul.unescape(seite) if "downloadHref" in seite else ""
    for t, u in DOWNLOAD_JSON.findall(json_seite):
        u = ohne_fluechtiges(u.replace("\\/", "/"))
        if not WEG.search(unquote(u) + " " + t) and ist_jahrgang(u, t, jahr):
            aus.setdefault(u, Dokument(u, t[:160], False))
    jahre_kopf = [(m.start(), int(m.group(1))) for m in UEBERSCHRIFT_JAHR.finditer(seite)] if stelle and stelle.ueberschrift_jahr else []
    muster = re.compile(stelle.ausgabe_seiten) if stelle and stelle.ausgabe_seiten else None
    html_n = 0
    for m in LINK.finditer(seite):
        u, t = m.groups()
        u = urljoin(url, html_modul.unescape(u.strip()))
        if not u.startswith("http"):
            continue
        u, t = ohne_fluechtiges(u), _text(t)
        ziel = unquote(u) + " " + t
        if WEG.search(ziel) or u in aus:
            continue
        gleicher_host = urlsplit(u).netloc.lower() == host
        if PDFISCH.search(u):
            if ist_jahrgang(u, t, jahr) or (jahre_kopf and _kopf_jahr(jahre_kopf, m.start()) == jahr
                                            and not re.search(r"(?<!\d)20\d\d(?!\d)", ziel)):
                aus[u] = Dokument(u, t[:160], False)
        elif muster and gleicher_host and muster.search(u) and ist_jahrgang(u, t, jahr):
            aus[u] = Dokument(u, t[:160], True)
        elif (gleicher_host and BESCHL_HTML.search(ziel) and str(jahr) in ziel and u.split("#")[0] != url
              and html_n < HTML_JE_STELLE):
            html_n += 1
            aus[u] = Dokument(u, t[:160], True)
    return list(aus.values())


def eblaettle_ausgaben(roh: bytes) -> list[Dokument]:
    """Ausgaben aus dem eBlättle-Feed (JSON: ``issues`` mit ``id``, ``title`` „Mühlingen Nr. 51/2026“, ``published``) ab ``EBLAETTLE_AB``;
    Dokument = ganzes PDF der Ausgabe, Linktext mit dem Erscheinungsdatum der Quelle („… vom 17.12.2026“, ``ausgabe_datum``)."""
    try:
        feed = json.loads(roh)
    except ValueError as fehler:
        raise RuntimeError(f"eBlättle-Feed ohne JSON: {roh[:120]!r}") from fehler
    aus = []
    for a in feed.get("issues") or []:
        try:
            tag = date.fromisoformat(str(a["published"])[:10])
        except (KeyError, ValueError):
            continue
        if tag < EBLAETTLE_AB or a.get("type", "catalog") != "catalog" or not a.get("id"):
            continue
        aus.append(Dokument(EBLAETTLE_PDF.format(katalog=int(a["id"])), f"{a.get('title') or 'Ausgabe'} vom {tag:%d.%m.%Y}", False))
    return aus


def _kopf_jahr(jahre_kopf: list[tuple[int, int]], pos: int) -> int | None:
    """Jahr der letzten Jahres-Überschrift vor ``pos`` (None, wenn keine davor steht)."""
    vor = [j for p, j in jahre_kopf if p < pos]
    return vor[-1] if vor else None


def dokument_schluessel(d: Dokument) -> str:
    """Auftrag je Dokument: Adresse und Linktext (eine „aktuelle Ausgabe“ unter fester Adresse bekommt einen neuen Linktext)."""
    t = re.sub(r"\W+", "", d.linktext.lower())[:60]
    return f"{d.url.split('://', 1)[-1]}|{t}"


DATUM_AUSDRUECKLICH = re.compile(r"(?i)(?:(?<![a-zäöü])vom|datum:)[\s\-_]*(\d{1,2})\.\s?(\d{1,2})\.\s?(20\d\d)")  # auch „…_vom_25.11.2026“


def ausgabe_datum(url: str, linktext: str) -> date | None:
    """Ausgabedatum nur, wenn ausdrücklich genannt („Amtsblatt vom 27.11.2026“, „…-vom-20.11.2026.pdf“, „Datum: 23.10.2026“)."""
    for z in (linktext, unquote(urlsplit(url).path)):
        if m := DATUM_AUSDRUECKLICH.search(z):
            try:
                return date(int(m.group(3)), int(m.group(2)), int(m.group(1)))
            except ValueError:
                return None
    return None


# --- Text ----------------------------------------------------------------------------------------------------------------


def pdf_seiten(pdf: bytes) -> list[str]:
    import pymupdf

    with pymupdf.open(stream=pdf, filetype="pdf") as d:
        return [d[i].get_text() for i in range(d.page_count)]


def pdf_seite(pdf: bytes, nr: int) -> bytes:
    """Seite ``nr`` (ab 1) unverändert als eigenes PDF."""
    import pymupdf

    with pymupdf.open(stream=pdf, filetype="pdf") as d, pymupdf.open() as neu:
        neu.insert_pdf(d, from_page=nr - 1, to_page=nr - 1)
        return neu.tobytes(garbage=3, deflate=True)


def html_text(roh: bytes) -> str:
    t = roh.decode("utf-8", "replace")
    t = re.sub(r"(?is)<(head|script|style|nav|header|footer)\b.*?</\1>", " ", t)
    t = re.sub(r"(?i)<(?:br|/p|/div|/tr|/h\d|/li)\b[^>]*>", "\n", t)
    return html_modul.unescape(re.sub(r"<[^>]+>", " ", t))


def seitentext(roh: str) -> str:
    """Fließtext einer Seite: weiche Trennstriche weg (sonst „Kul\\xadturbau“), Seitenzahlen „Seite | 3“ weg."""
    # 24.12.2026 (eBlättle Eisenbach „Adrion Knöpﬂ“): Ligaturen ﬁ/ﬂ als zwei Buchstaben
    roh = roh.replace("\xad", "").replace("\ufb01", "fi").replace("\ufb02", "fl")
    return re.sub(r"S\s?e\s?i\s?t\s?e\s*\|\s*\d+", " ", rs.fliesstext(roh))


# --- Regeln (Fassung V3 der Recherche-Sitzung, ``ab_regel.py``) --------------------------------------------------------------

KONTEXT = re.compile(r"(?i)beschlie(?:ß|ss)t|beschloss|beschlossen|beschluss|gemeinderat|stadtrat|hauptausschuss|bauausschuss|"
                     r"vergabeausschuss|verwaltungsausschuss|gemeindevertretung|stadtverordnet|ortschaftsrat|kreistag|ausschuss|"
                     r"eilentscheid|dringlichkeitsentscheid|bekanntgabe|bürgermeister(?:in)?\s+(?:gab|informiert)|"
                     r"zuschlagserteilung")  # Welle 63 (Weißenfels): „Zuschlagserteilung <Maßnahme> Der Zuschlag wird … auf das Angebot … der Firma …“
STRENG = re.compile(r"(?i)\bvergibt\b|\bvergeben\b|\bvergab\b|\bvergabe\s+(?:der|des|von|für)\b.{0,250}?\ban\b|zuschlag\b|"
                    r"\bbeauftragt\b|\bbeauftragen\b|\bbeauftragung\b|auftrag\b.{0,80}?\b(?:erteilt|zu\s+erteilen|vergeben)|"
                    r"auftragserteilung|erhält\s+den\s+auftrag|erhielt\s+den\s+auftrag")
STRENG3 = re.compile(r"(?i)auftragsvergabe\b.{0,400}?\ban\b|\bvergabe\b.{0,400}?\ban\s+(?:die|den|das|bieter)\b|\bbieter\s*:|erhält\s+(?:die|der|das)\b|"
                     r"\bvergabe\b.{0,400}?\bauf\s+das\s+angebot\s+(?:des|der)\b")  # Welle 62 (Stützengrün GR 8/116/2026)
NEIN = re.compile(r"(?i)öffentliche\s+ausschreibung|angebote\s+sind|angebotsfrist|submission|ablauf\s+der\s+angebotsfrist|"
                  r"vergabeunterlagen|teilnahmeantr|stellenausschreibung|wir\s+suchen|bewerbung|anzeige(?!r)|tel\.?\s*[:\d]|telefon|"
                  r"öffnungszeiten|www\.|@")  # Welle 62: „Gemeinde Anzeiger“ im Seitenkopf ist der Name des Blatts, keine Anzeige
# 09.12.2026 (Lößnitz, Nutzer: „nicht relevant“): auch die aktive Form „… und beauftragt den Bürgermeister, die Entlastung zu erklären“
AUFTRAG_AN_VERWALTUNG = re.compile(r"(?i)(?:bürgermeister(?:in)?|verwaltung|geschäftsführung|amtsdirektor(?:in)?)\s+(?:wird|werden)\s+(?:\w+\s+){0,3}beauftragt|"
                                   r"\bbeauftragt\s+(?:den|die)\s+(?:(?:ober)?bürgermeister(?:in)?|verwaltung|geschäftsführ\w*|amtsdirektor(?:in)?)\b")
VERGABE_GEGENSTAND = re.compile(r"(?i)zuschlag|\bvergeben\b|\bvergabe\b|auftrag\s+(?:an|zu\s+erteilen)|\bzu\s+beauftragen\b")
NICHT_VERGABE = re.compile(r"(?i)städtebaulich|bebauungsplan|flächennutzungsplan|windvorrang|windenergie|windpark|photovoltaik.{0,40}vertrag|"
                           r"gesellschafterversammlung|jahresabschluss\s+(?:\d{4}\s+)?(?:festgestellt|feststell)|verlust|stimmrecht|bevollmächtig|"
                           r"jahresabschluss\b.{0,80}?\bfest\b|feststellung\s+des\s+jahresabschluss|\bentlast(?:en|ung)\b|"
                           r"pachtvertrag|landpacht|regress|förderantr|abwägung|"
                           # 23.12.2026 (Bad Klosterlausnitz, Infokurier 03/2026): Auslegung eines Flächennutzungsplans („Entwurf des
                           # FNP … nach § 3 Abs. 2 Baugesetzbuch (BauGB)“), die Thüringer Landgesellschaft als Planerin ist keine Vergabe
                           r"baugesetzbuch|\bbaugb\b|\bfnp\b|beteiligung\s+der\s+öffentlichkeit|"
                           # 24.12.2026 (eBlättle Breitnau 47/2026): Kapitalerhöhung beim Energieversorger ist keine Vergabe
                           r"kapitalerhöhung")
# 24.12.2026 (eBlättle-Probelauf): Gremien und Tagesordnungspunkte sind keine Auftragnehmer („Geschäftsführung der Hegau-Bodensee-Klinikum
# GmbH“, „Aufsichtsrat der Badenova AG“, „TOP 5.3 Kapitalerhöhung Badenova AG“)
KEIN_AUFTRAGNEHMER = re.compile(r"(?i)^(?:TOP\s*\d|Geschäftsführung\b|Aufsichtsrat\b|Kapitalerhöhung\b|Vorstand\b)")
# 10.12.2026: kein Namensende nach „Gebr.“, „Joh.“ usw. (``rs.NAMENSKUERZEL``)
_ENDE3 = r"(?=\s*(?:,|;|\(|\baus\b|\bin\s+Höhe\b|\bzu(?:m)?\s|\bfür\b|\bmit\b|\bals\b|\bzum\b|\bwird\b|" + rs._NICHT_NACH_KUERZEL + r"\.(?:\s|$)|$))"
HANDWERK = re.compile(r"(?P<n>(?:Zimmerei|Tischlerei|Schreinerei|Dachdeckerei|Malermeister(?:betrieb)?|Malerbetrieb|Malerfachbetrieb|Elektromeister|Elektro|"
                      r"Fliesen(?:leger(?:betrieb)?|studio)?|Metallbau|Bauunternehmung|Bauunternehmen|Landschaftspflege|Garten-\s*und\s*Landschaftsbau|"
                      r"Baggerbetrieb|Fuhrbetrieb|Planungsunternehmen|Ingenieurgesellschaft|Vermessungsbüro|Steinmetz(?:betrieb)?|Heizungsbau|Sanitär|"
                      r"Spenglerei|Schlosserei|Glaserei|Gerüstbau|Abbruch|Recyclinghof|Forstbetrieb|Forstdienst|Baumpflege|Fahrschule|Autohaus|Druckerei)"
                      r"\s+[A-ZÄÖÜ][\w.\-]*(?:\s+[A-ZÄÖÜ&][\w.\-]*){0,3})" + _ENDE3)
BIETER = re.compile(r"(?i:bieter\s*:)\s*(?P<n>[A-ZÄÖÜ][^,;:()]{2,80}?)" + _ENDE3)
ERHAELT = re.compile(r"(?i:zuschlag\s+erhält\s+(?:die|der|das))\s+(?P<n>[A-ZÄÖÜ][^,;:()]{2,80}?)" + _ENDE3)
# Welle 62 (Stützengrün, Nutzer 09.12.2026): „… auf das Angebot des Sachverständigenbüros Schückmüller, Schönheider Str. 2, 08209
# Auerbach, in Höhe von 7.021,00 Euro“ – Büro im Genitiv ohne Rechtsform („Firma …“ fangen schon die Muster aus ``ratssysteme``)
ANGEBOT_BUERO = re.compile(r"(?i:auf\s+das\s+angebot\s+(?:des|der))\s+(?P<n>(?:[A-ZÄÖÜ][\wäöüß\-]*büro|Büro)s?\s+[A-ZÄÖÜ][\w.\-]*"
                           r"(?:\s+(?:&\s+|und\s+)?[A-ZÄÖÜ][\w.\-]*){0,3})" + _ENDE3)
PLZ_ORT = re.compile(r"^\s*,\s*(?:[^,;]{1,60},\s*)?(?P<o>\d{5}\s+[A-ZÄÖÜ][\wäöüß\-]+)")  # „, Schönheider Str. 2, 08209 Auerbach“


def satz_ok(satz: str) -> bool:
    if not (STRENG.search(satz) or STRENG3.search(satz)) or NEIN.search(satz):
        return False
    if AUFTRAG_AN_VERWALTUNG.search(satz) and not VERGABE_GEGENSTAND.search(satz):
        return False  # „Der Bürgermeister wird beauftragt, …“ ohne Vergabe-Gegenstand
    if NICHT_VERGABE.search(satz) or "……" in satz or "...." in satz:
        return False  # Bauleitplanung, Pacht …; Vordruck ohne Namen (Flöha)
    return True


@dataclass(frozen=True)
class Treffer:
    seite: int  # ab 1
    auftragnehmer: str
    ort: str | None
    betrag: float | None
    satz: str
    nummer: str | None  # Beschluss-Nr.
    jahr: int | None  # jüngstes Jahr im Umfeld (Sammelseiten mit allen Jahrgängen)
    beschluss: str | None = None  # Beschluss-Kennung auch in weiteren Formen (``KENNUNG_WEITER``): nur zum Vergleich, nicht im Anker


# 10.12.2026 (Stützengrün): „Beschluss Nr. GR 8/116/2026“, „Beschluss GR 8/112/2026“ – Kürzel, Leerzeichen, Nummer; ohne diese Form fielen zwei
# Vergaben an dieselbe Firma ohne Betrag (August und November, S&P Sahlmann) im Fortschrittsschlüssel zusammen
NUMMER = re.compile(r"\bBeschluss(?:\s*Nr\.?)?\s+(?P<k>[A-Z]{1,5}\s\d{1,3}/\d{1,4}/\d{4})\b|"
                    r"(?i:Beschluss(?:-|\s)?(?:Nr\.?|Nummer)|BV-Nr\.?|Vorlage(?:-Nr\.?)?)\s*:?\s*(?P<n>[A-Z0-9][\w./\-]*\d[\w./\-]*)|"
                    r"\bBeschluss\s+(?P<m>[A-Z][\wÄÖÜ]*/[\wÄÖÜ./\-]*\d)")  # Peitz „Beschluss Hei/BA/055/2026:“, Riesa „Beschluss BV/139/2025“
NUMMER_ZEILE = re.compile(r"(?:^|\s)(?P<n>\d{3}/\d{2})\s+(?:Zustimmung|Beschluss|Vergabe|Auftragsvergabe)")  # Kolkwitz „019/26 Zustimmung zur Vergabe …“
# Befund 13.12.2026: weitere Formen der Beschluss-Nr., die ``NUMMER`` nicht kennt. Sie zählen nur beim Vergleich zweier Treffer
# (``dieselbe_vergabe``), nicht im Anker: Bestandszeilen ohne Nummer (Anker „b<Betrag>-…“, Vergabe-Schlüssel „/v/…“) bekämen sonst
# beim Neulesen einen neuen Anker und kämen ein zweites Mal (Probe an den Rohdateien: im Anker-Muster änderten sich 42 Quell-IDs des
# Bestands in Freiberg, Oelsnitz/Bösenbrunn und Treffurt, allein mit „Beschluss 2026/…“ 10, z. B. „#b57104-utrgmbh“).
# - Freiberg „Beschluss-Nr. 1/BBA vom 19.03.2026:“ (Bau- und Betriebsausschuss; der Stadtrat „Beschluss-Nr. 4-18/2026“)
# - Treffurt „147-16/2026 Umbau Gebäude Markt 1 in Treffurt - … Inhalt: Der Stadtrat beschließt …“ (Nummer ohne „Beschluss“)
# - Bösenbrunn im Stadtanzeiger Oelsnitz „Beschluss 2026/110 Der Gemeinderat beschließt …“ (Nummer ohne Kürzel, Jahr vorn);
#   nur mit Beschlussanfang danach, damit „Beschluss 2026/110“ in einem Verweis („gemäß Beschluss 2026/98 vom …“) nicht zählt.
#   Kein Datum (Punkte), kein Betrag (Komma bzw. Tausenderpunkt), keine Jahreszahl allein (Schrägstrich nötig)
KENNUNG_WEITER = re.compile(r"(?i:Beschluss(?:-|\s)?(?:Nr\.?|Nummer))\s*:?\s*(?P<n>\d{1,4}/[A-ZÄÖÜ]{2,6})\b|"
                            r"(?:^|(?<=\s))(?P<t>\d{1,3}-\d{1,2}/20\d\d)(?=\s+[^:]{3,300}?\bInhalt\s*:)|"
                            r"\bBeschluss\s+(?P<j>20\d\d/\d{1,4})(?=\s*:|\s+(?:Der|Die|Das)\s)")


def _vor_dem_namen(satz: str, name: str) -> int:
    i = satz.find(name.split()[0]) if name.split() else -1
    return i if i >= 0 else len(satz)


def _nummer(satz: str, vor: str, name: str) -> str | None:
    """Beschluss-Nr.: die letzte vor dem Auftragnehmer im Satz (ein Satz kann über mehrere Beschlüsse laufen), sonst die letzte davor."""
    bis = _vor_dem_namen(satz, name)
    for text in (satz[:bis], vor[-400:]):
        treffer = list(NUMMER.finditer(text)) or list(NUMMER_ZEILE.finditer(text))
        if treffer:
            return _nummer_aus(treffer[-1])
    return None


def _nummer_aus(m: re.Match) -> str:
    if m.re is NUMMER and m.group("k"):
        return m.group("k")
    if m.re is KENNUNG_WEITER:
        return next(g for g in m.groups() if g)
    return (m.group("m") if "m" in m.re.groupindex and m.group("m") else m.group("n")).rstrip(".,;:/-")


def _kennung(satz: str, vor: str, name: str) -> str | None:
    """Beschluss-Kennung zum Vergleich (``dieselbe_vergabe``): wie ``_nummer``, aber auch mit den Formen aus ``KENNUNG_WEITER``; die
    letzte vor dem Auftragnehmer im Satz, sonst die letzte davor."""
    bis = _vor_dem_namen(satz, name)
    for text in (satz[:bis], vor[-400:]):
        treffer = sorted([*NUMMER.finditer(text), *KENNUNG_WEITER.finditer(text)], key=lambda m: m.start()) or list(NUMMER_ZEILE.finditer(text))
        if treffer:
            return _nummer_aus(treffer[-1])
    return None


def _ort(ort: str | None, satz: str) -> str | None:
    """Ort nur nach „aus“ oder mit Postleitzahl (Probelauf: sonst „Höhe“, „Zum“, „Inh“, „Unterm“)."""
    if not ort:
        return None
    if re.match(r"(?:D-)?\d{5}\s", ort) or re.search(rf"\baus\s+{re.escape(ort)}", satz):
        return ort
    return None


def _ergebnisse(s: str, je_satz: bool, trenner: re.Pattern | None = None) -> list[rs.Ergebnis]:
    """Auftragnehmer der Sätze einer Seite: Muster aus ``ratssysteme``, dann die eigenen (Bieter:, Zuschlag erhält, Handwerk, Büro).
    ``je_satz``: ein Name zählt nur im selben Satz als schon gefunden (sonst auf der ganzen Seite); ``trenner``: weitere Satzgrenzen."""
    kern = lambda x: re.sub(r"[\s\-]+", "", x.lower())  # noqa: E731
    gefunden = rs._in_saetzen(s, satz_ok, je_satz, trenner)
    for satz in rs._saetze(s, trenner):
        if not satz_ok(satz) or rs.keine_vergabe(satz):
            continue
        for muster in (BIETER, ERHAELT, HANDWERK, ANGEBOT_BUERO):
            for m in muster.finditer(satz):
                n = rs._name(m, satz)
                if n is None or any((not je_satz or x.satz == satz) and (kern(n[0]) in kern(x.auftragnehmer) or kern(x.auftragnehmer) in kern(n[0]))
                                    for x in gefunden):
                    continue
                name, ort, betrag = n[0], n[1], None
                if muster is ANGEBOT_BUERO:
                    name = re.sub(r"^(\w*[Bb]üro)s\b", r"\1", name)  # „des Sachverständigenbüros Schückmüller“
                    if not ort and (p := PLZ_ORT.match(satz[m.end("n"):])):
                        ort = p.group("o")
                    if b := rs.BETRAG.search(satz, m.end("n")):
                        betrag = float(b.group("b").replace(".", "").replace(",", "."))
                gefunden.append(rs.Ergebnis(name, ort, betrag, satz))
    return gefunden


def _treffer(e: rs.Ergebnis, s: str, nr: int) -> Treffer | None:
    """Treffer eines Ergebnisses auf Seite ``nr`` (Text ``s``); None ohne Beschlusskontext."""
    # 09.12.2026 (Neukieritzsch): gleich beginnende Abstimmungsblöcke – erst den ganzen Satz suchen, nicht die erste Fundstelle
    # seiner ersten 60 Zeichen
    i = s.find(e.satz)
    i = s.find(e.satz[:60]) if i < 0 else i
    vor = s[max(0, i - 700):i] if i >= 0 else ""
    if not (KONTEXT.search(e.satz) or KONTEXT.search(vor)):
        return None  # Beschlusskontext im Satz oder in den 700 Zeichen davor
    jahre = [int(j) for j in re.findall(r"(?<!\d)(20[12]\d)(?!\d)", vor[-1500:] + " " + e.satz)]
    jahre += [2000 + int(j) for j in re.findall(r"Nr\.?\s*[\w.]*?\d+/(2[0-9])\b", e.satz)]
    # Welle 63 (Werdau „Technischer Ausschuss Beschlüsse vom 13.10.2026“, Nummern „TA-24-096“ ohne Jahr): das letzte volle Datum
    # vor dem Satz auf der Seite (Sitzungstag der Überschrift) zählt mit; sonst blieb nur „2023“ aus dem vorigen Beschluss
    if i > 0 and (daten := re.findall(r"(?<![\d.])\d{1,2}\.\s?\d{1,2}\.\s?(20[12]\d)(?!\d)", s[:i])):
        jahre.append(int(daten[-1]))
    name = re.sub(r"^(?:Unternehmens?|Unternehmung|Baufirma|Firma)\s+(?=[A-ZÄÖÜ0-9])", "", e.auftragnehmer)  # „Unternehmen Verdie GmbH“
    if KEIN_AUFTRAGNEHMER.search(name):
        return None
    nummer = _nummer(e.satz, vor, e.auftragnehmer)
    # Jahr des Beschlusses: aus der Nummer („Hei/BA/055/2026“, „SR-334/26“), sonst das jüngste im Umfeld (Peitz: ein Satz über zwei
    # Beschlüsse nennt „die Jahre 2021, 2022 und 2023“ vor der Vergabe von 2026)
    aus_nummer = re.search(r"(?<!\d)(20[12]\d)(?!\d)|[/\-](2\d)$", nummer or "")
    jahr = (int(aus_nummer.group(1)) if aus_nummer.group(1) else 2000 + int(aus_nummer.group(2))) if aus_nummer else (max(jahre) if jahre else None)
    return Treffer(nr, name, _ort(e.ort, e.satz), e.betrag, beschluss_satz(e.satz)[:1500], nummer, jahr, _kennung(e.satz, vor, e.auftragnehmer))


def dieselbe_vergabe(a: Treffer, b: Treffer) -> bool:
    """Derselbe Beschluss an dieselbe Firma (ein Name steckt im anderen): gleiche Beschluss-Nr.; fehlt sie bei einem, kein
    abweichender Betrag und kein abweichender Gegenstand (``_anderer_gegenstand``). Verschiedene Nummern, Beträge bzw. Gegenstände
    sind verschiedene Vergaben (Befund 13.12.2026). Fehlt die Nummer, gilt die Beschluss-Kennung in weiteren Formen (``KENNUNG_WEITER``;
    Freiberg „1/BBA“ neben „4-18/2026“ an Andreas Adam GmbH, Treffurt „147-16/2026“ neben einem anderen Beschluss an Elektro-Laudenbach)."""
    ka, kb = (re.sub(r"[\s\-]+", "", x.auftragnehmer.lower()) for x in (a, b))
    if not (ka in kb or kb in ka):
        return False
    if a.nummer and b.nummer:
        return _nummer_teil(a) == _nummer_teil(b)  # wie im Anker („037/24/26/BVA“ = „037-24-26-bva“)
    if a.beschluss and b.beschluss:
        return _teil(a.beschluss) == _teil(b.beschluss)
    if a.betrag is not None and b.betrag is not None:
        return round(a.betrag) == round(b.betrag)
    return not _anderer_gegenstand(a, b)


_FUELLWORT = frozenset("vergabe nachtrag der die das des den dem von für zur zum eines einer über und mit auf bei".split())


def _gegenstand_woerter(t: Treffer) -> set[str] | None:
    """Wörter des Gegenstands im Titel (ohne Auftragnehmer); None ohne erkennbaren Gegenstand („Vergabe an <Firma>“)."""
    ti = titel(t)
    ti = ti[:ti.rfind(f" an {t.auftragnehmer}")] if f" an {t.auftragnehmer}" in ti else ti
    w = {x for x in re.findall(r"[a-zäöüß0-9]{4,}", ti.lower()) if x not in _FUELLWORT}
    return w or None


def _anderer_gegenstand(a: Treffer, b: Treffer) -> bool:
    """Beide nennen einen Gegenstand, und jeder hat eigene Wörter (Schneeberg R 26-017 „Ausbau der Ortsstraße ‚Hinter dem Magazin‘“
    und R 26-018 „… ‚Fabrikstraße‘“ an GSG Baugesellschaft). Überschrift und Beschlusstext derselben Vergabe unterscheiden sich meist
    nur auf einer Seite (Zusätze wie „Los 3“, „zum Neubau“)."""
    wa, wb = _gegenstand_woerter(a), _gegenstand_woerter(b)
    return bool(wa and wb and wa - wb and wb - wa)


def _nummer_teil(t: Treffer) -> str:
    return _teil(t.nummer or "")


def _teil(nummer: str) -> str:
    return re.sub(r"[^\w]+", "-", nummer).strip("-").lower()


# Befund 13.12.2026: Beschlüsse ohne Doppelpunkt nach der Nummer bzw. Beschlusslisten ohne Satzende liefen zu einem „Satz“ zusammen;
# ein Ausschlusswort aus dem Nachbarbeschluss verwarf dann auch die Vergabe (Riesa „… 13. Beschluss BV/098/2026 Der Stadtrat beschließt
# die Vergabe … an die Unternehmung Richard Schulz Tiefbau GmbH … 14. Beschluss BV/109/2026 …“ mit „Bebauungsplan“ weiter hinten;
# Kolkwitz „… Entlastung des Vorstandes … Öffentlicher Teil: 017/26 Zustimmung zur Vergabe von Planungsleistungen … an das
# Ingenieurbüro INTE- GRAL Projekt GmbH …“). Nur für den zweiten Durchgang von ``treffer`` (die bisherigen Treffer bleiben gleich).
BESCHLUSS_GRENZE = re.compile(r"\s+(?=(?:\d{1,2}\.\s+)?Beschluss(?:-Nr\.?|\s+Nr\.?)?\s*:?\s*[A-Z]{0,6}[/\-]?\d[\w./\-]*\d\s+(?:Der|Die|Das)\s|"
                              r"\d{3}/\d{2}\s+(?:Zustimmung|Beschluss|Vergabe|Auftragsvergabe)\b)")
# Im zweiten Durchgang keine Beschlüsse zu eigenen Gesellschaften (Riesa BV/111/2025: „ermächtigt gem. § 8 … des
# Gesellschaftsvertrages der Stadtwerke Riesa GmbH den Oberbürgermeister den Geschäftsführer … zu beauftragen“): bisher fiel solch ein
# Satz mit dem Nachbarbeschluss weg
NICHT_ZWEITER = re.compile(r"(?i)gesellschaftsvertrag|geschäftsführ|aufsichtsrat")


def _dieselbe_stelle(e: rs.Ergebnis, x: rs.Ergebnis) -> bool:
    """``e`` (feinerer Satz) ist dieselbe Nennung wie das bisherige Ergebnis ``x``: Namen ineinander, Satz von ``e`` in dem von ``x``,
    und dort steht der Name von ``x``."""
    ka_, kx = (re.sub(r"[\s\-]+", "", n.lower()) for n in (e.auftragnehmer, x.auftragnehmer))
    if not (ka_ in kx or kx in ka_):
        return False
    o = x.satz.find(e.satz)
    return o >= 0 and o <= _vor_dem_namen(x.satz, x.auftragnehmer) < o + len(e.satz)


def treffer(seiten: Iterable[str]) -> list[Treffer]:
    """Vergaben mit Auftragnehmer in den Seiten eines Dokuments (Regeln V3).

    Befund 13.12.2026 (Amtsblatt Ilmenau): Vergibt derselbe Ausschuss auf einer Seite zweimal an dieselbe Firma (037/24/26/BVA über
    71.454,74 € und 038/25/26/BVA über 69.183,51 € an Schramm Tiefbau), ging der zweite Beschluss verloren – ein Name zählte auf der
    ganzen Seite nur einmal. Jetzt bleiben erst die Treffer wie bisher (erster Name auf der Seite; ihre Quell-IDs ändern sich nicht).
    Ein zweiter Durchgang (Name je Satz, Sätze zusätzlich an ``BESCHLUSS_GRENZE`` getrennt) ergänzt weitere Vergaben: nicht dieselbe
    Nennung wie ein bisheriges Ergebnis (``_dieselbe_stelle``) und nicht derselbe Beschluss an dieselbe Firma (``dieselbe_vergabe``)."""
    aus: list[Treffer] = []
    for nr, roh in enumerate(seiten, start=1):
        s = seitentext(roh)
        if not KONTEXT.search(s):
            continue
        seite: list[Treffer] = []
        bisher = _ergebnisse(s, je_satz=False)
        for e in bisher:
            if (t := _treffer(e, s, nr)) is not None:
                seite.append(t)
        alt = {(e.auftragnehmer, e.satz) for e in bisher}
        for e in _ergebnisse(s, je_satz=True, trenner=BESCHLUSS_GRENZE):
            if (e.auftragnehmer, e.satz) in alt or NICHT_ZWEITER.search(e.satz) or any(_dieselbe_stelle(e, x) for x in bisher):
                continue
            if (t := _treffer(e, s, nr)) is not None and not any(dieselbe_vergabe(t, x) for x in seite):
                seite.append(t)
        aus += seite
    return aus


# 09.12.2026 (Neukieritzsch, Leubsdorf): Die Abstimmung steht hinter dem Beschlusstext und endet ohne Punkt. Der Satz begann deshalb
# mit dem Abstimmungsergebnis des vorigen Beschlusses, und der Volltext war die ganze Seite (Navigation, alle übrigen Beschlüsse).
BESCHLUSS_ANFANG = re.compile(r"Beschlussnummer\s*:|\bBeschluss(?:-|\s)?(?:Nr\.?|Nummer)\s*:?\s*(?=[A-Z0-9])")
ABSTIMMUNG = re.compile(r"Abstimmungsergebnis\s*:?\s*(?:einstimmig\s*)?(?:\([^)]{0,120}\)|[^.]{0,300}?Stimmenthaltungen\s*:\s*(?:\d+|[-–]))", re.I)
FENSTER_NACH = 800  # Zeichen nach dem Satz höchstens, wenn weder Abstimmung noch nächster Beschluss folgt


def beschluss_satz(satz: str) -> str:
    """Satz ohne das Abstimmungsergebnis des vorigen Beschlusses am Anfang."""
    if re.match(r"(?i)Abstimmungsergebnis\b", satz) and (b := BESCHLUSS_ANFANG.search(satz, 0, 400)):
        return satz[b.start():]
    return satz


def beschluss_fenster(text: str, satz: str) -> str | None:
    """Der Beschluss ab seiner Nummer bis zu seinem Abstimmungsergebnis, höchstens bis zum nächsten Beschluss bzw. ``FENSTER_NACH``
    Zeichen nach ``satz``. Beginnt der Satz mitten im Beschluss (Satzende nach „Gem.“), gilt die letzte Nummer bis 600 Zeichen davor,
    sofern dazwischen keine Abstimmung steht. None, wenn der Satz nicht im Text steht oder keine Beschlussnummer dazu gehört."""
    i = text.find(satz)
    if i < 0:
        return None
    anfang = i
    if not BESCHLUSS_ANFANG.match(satz):
        davor = list(BESCHLUSS_ANFANG.finditer(text, max(0, i - 600), i))
        if not davor or ABSTIMMUNG.search(text, davor[-1].end(), i):
            return None
        anfang = davor[-1].start()
    ende = i + len(satz)
    naechster = BESCHLUSS_ANFANG.search(text, ende)
    grenze = min(naechster.start() if naechster else len(text), ende + FENSTER_NACH)
    a = ABSTIMMUNG.search(text, ende, grenze)
    return text[anfang:a.end() if a else grenze].strip()


def kern(name: str) -> str:
    return re.sub(r"[^a-z0-9äöüß]", "", name.lower())[:24]


def anker(t: Treffer) -> str:
    teil = re.sub(r"[^\w]+", "-", t.nummer).strip("-").lower() if t.nummer else f"b{round(t.betrag or 0)}"
    return f"{teil}-{kern(t.auftragnehmer)}"


def vergabe_schluessel(host: str, t: Treffer) -> str:
    """Dieselbe Vergabe in Ausschuss und Rat, News und PDF: Beschluss-Nr. bzw. Betrag mit Auftragnehmer."""
    return f"{host}/b/{t.nummer.lower()}|{kern(t.auftragnehmer)}" if t.nummer else f"{host}/v/{kern(t.auftragnehmer)}|{round(t.betrag or 0)}"


def ohne_nummer_schluessel(host: str, url: str, t: Treffer) -> str:
    """Fortschritt für eine Vergabe ohne Beschluss-Nr.: Dokument und Auftragnehmer. Befund 13.12.2026 (Stützengrün): Nach der
    Erweiterung von ``NUMMER`` („Beschluss Nr. GR 8/118/2026“, 10.12.2026) wurden die Gemeindeanzeiger noch einmal gelesen; dieselben
    Beschlüsse kamen mit Nummern-Anker („#gr-8-118-2026-…“) ein zweites Mal neben den Einträgen vom 09.12.2026 ohne Nummer
    („#b0-…“), weil der Vergabe-Schlüssel die Nummer enthält (Gemeindeanzeiger August, September, November). Steht dieser Schlüssel
    fest, wird dieselbe Vergabe aus demselben Dokument mit Nummer nicht noch einmal angelegt."""
    return f"{host}/d/{url.split('://', 1)[-1].split('#')[0]}|{kern(t.auftragnehmer)}"


def betrag_schon_fertig(host: str, t: Treffer, fertig: set[str]) -> bool:
    """Dieselbe Vergabe stand schon ohne Beschluss-Nr. mit demselben Betrag (auf den Euro) und einem Namen da, der im jetzigen steckt
    bzw. umgekehrt. Befund 13.12.2026 (Freiberg, Stadtblatt April): „Tief- und Wasserbau GmbH“ (946.253,19 €, Bestand, Schlüssel
    „/v/tiefundwasserbaugmbh|946253“) heißt heute „Landschaftsgestaltung Straßen-, Tief- und Wasserbau GmbH“ – beim Neulesen des
    Dokuments (für den zweiten Beschluss an Andreas Adam GmbH) käme dieselbe Vergabe sonst ein zweites Mal."""
    if t.betrag is None or round(t.betrag) < 1000:
        return False
    voll, k = re.sub(r"[^a-z0-9äöüß]", "", t.auftragnehmer.lower()), kern(t.auftragnehmer)
    vorn, hinten = f"{host}/v/", f"|{round(t.betrag)}"
    return any(len(alt) >= 6 and (alt in voll or k in alt)
               for alt in (x[len(vorn):-len(hinten)] for x in fertig if x.startswith(vorn) and x.endswith(hinten)))


def quell_id(url: str, t: Treffer) -> str:
    teile = urlsplit(url)
    return f"{teile.netloc.lower()}{teile.path}{'?' + teile.query if teile.query else ''}#{anker(t)}"


# --- Titel, Auftraggeber -----------------------------------------------------------------------------------------------------

# 11.12.2026 (Ilmenau): kein Gegenstand „das Angebot mit der geprüften Endsumme von …“ („für das Angebot“, „für das Nachtragsangebot“);
# Ende auch vor „wird (auf Grundlage der VOB) an … vergeben“ und „erfolgt an …“ (OB-Eilentscheidungen), nicht nach „inkl.“, „Nr.“ usw.
_KEIN_ANGEBOT = r"(?!(?:das|dem|ein|einem)\s+\w*angebot(?:e?s)?\b)"
# Kein Satzende nach Abkürzung oder Ordnungszahl („Artern, 3. BA“, „zum 1. Nachtrag“); „Der … rat“ nur groß („in der FFW Gehofen Der
# Gemeinderat“ endete schon nach „in“)
_SATZENDE = r"(?<!\binkl)(?<!\bNr)(?<!\bca)(?<!\bbzw)(?<!\bzzgl)(?<!\bggf)(?<!\bStr)(?<!\b\d)(?<!\b\d\d)\.(?:\s|$)"
GEGENSTAND = re.compile(r"(?i)\b(?:(?:Auftrags)?vergabe|Auftrag|Zuschlag)\s+(?P<p>der|des|von|für|zur|zum|eines|einer|über)\s+"
                        + _KEIN_ANGEBOT + r"(?P<g>.{8,180}?)"
                        r"(?=\s+(?:an\s+(?:die|den|das|Bieter|Firma)|(?-i:Der)\s+[\w\- ]{0,40}?(?:rat|ausschuss)\b|(?-i:Die)\s+Gemeindevertretung|in\s+Höhe|"
                        r"zu(?:m)?\s+(?:einem\s+)?(?:Brutto|Netto)?-?preis|auf\s+(?:das|der|den)|nach\s+öffentlicher|im\s+Rahmen|Vorlage\b|"
                        r"wird\b|erfolgt\b|erhält\b|auf\s+(?:der\s+)?Grundlage\b|zu[mr]\s+(?:Brutto-?|Netto-?)?Angebots(?:preis|summe)\b)|"
                        r"\s*[;:(]|" + _SATZENDE + r"|$)")
FUER = re.compile(r"\b(?P<p>für)\s+" + _KEIN_ANGEBOT + r"(?P<g>(?:die|den|das)\s+.{8,160}?)(?=\s+zu(?:m)?\s+(?:einem\s+)?(?:Brutto|Netto)?-?(?:Preis|Angebotspreis)|"
                  r"\s+in\s+Höhe|\s*[,;]|\.(?:\s|$)|$)", re.I)
NACHTRAG = re.compile(r"(?i)\bnachtrag")
TITEL_MAX = 200

# Befund 11.12.2026 (Amtsblatt Ilmenau, 39 von 45 Vergaben): Der Gegenstand steht nur in der Überschrift über der Beschluss-Nr., der
# Beschluss verweist darauf („Stadt Ilmenau, Ersatzneubau öffentliche WC-Anlage am Bahnhof Los 2 - Abbruch … Beschluss-Nr.: 038/25/26/BVA
# Der Bau- und Vergabeausschuss der Stadt Ilmenau beschließt auf der Grundlage der VOB für o. g. Vorhaben der Firma Schramm Tiefbau GmbH …
# für das Angebot mit der geprüften Endsumme von 69.183,51 € brutto den Zuschlag zu erteilen.“). Der Titel lautete „Vergabe für das
# Angebot mit der geprüften Endsumme von 69.183 an …“.
VERWEIS = re.compile(r"(?i)\bo\.\s?g\.|\boben\s?genannte|\bvorgenannte|\bobige[nmrs]?\b|\bvorstehende")
_VOLLES_DATUM = re.compile(r"\d{1,2}\.\s?\d{1,2}\.\s?(?:19|20)\d\d")
_SATZGRENZE = re.compile(r"(?<=[a-zäöüß)]{2})[.!?]\s+(?=[A-ZÄÖÜ„\"])")
_ABK_ORT = re.compile(r"(?i)\b(?:nördl|südl|östl|westl|ehem|einschl|bspw|bzgl|insb|sog|mind|vgl)\.$")  # „… - nördl. Bereich Radweg …“
_KEINE_UEBERSCHRIFT = re.compile(r"(?i)\b(?:beschließt|beschlossen|beschloss|wird|werden|wurde|wurden|hat|haben|ist|sind)\b|www\.|@")


def ueberschrift(text: str, satz: str, name: str) -> str | None:
    """Überschrift des Beschlusses, auf die er mit „o. g. Vorhaben“ verweist: der Text vor seiner Beschluss-Nr. bis zum vorigen
    Satzende, zum Abstimmungsergebnis oder zum Sitzungskopf („Beschlüsse der 25. Sitzung … am 05.10.2026“). None ohne Verweis,
    ohne Beschluss-Nr. höchstens 600 Zeichen vor dem Satz oder wenn die Überschrift nicht nach einer aussieht."""
    i = text.find(satz)
    i = text.find(satz[:60]) if i < 0 else i
    if i < 0:
        return None
    ende = i + _vor_dem_namen(satz, name)
    davor = list(BESCHLUSS_ANFANG.finditer(text, max(0, i - 600), ende))
    if not davor or ABSTIMMUNG.search(text, davor[-1].end(), ende) or not VERWEIS.search(text, davor[-1].end(), ende):
        return None
    kopf = text[max(0, davor[-1].start() - 400):davor[-1].start()]
    anfang = 0
    for m in _SATZGRENZE.finditer(kopf):
        if not (rs._ABK.search(kopf[:m.start() + 1]) or _ABK_ORT.search(kopf[:m.start() + 1])):  # „inkl.“, „nördl.“ beenden nichts
            anfang = m.end()
    for muster in (ABSTIMMUNG, _VOLLES_DATUM):
        for m in muster.finditer(kopf, anfang):
            anfang = m.end()
    u = re.sub(r"^\d{1,3}\s+(?=[A-ZÄÖÜ„])", "", kopf[anfang:].strip(" -–:;,"))  # Seitenzahl hinter dem Kopf der Seite
    if not (8 <= len(u) <= TITEL_MAX) or _KEINE_UEBERSCHRIFT.search(u) or not re.match(r"[A-ZÄÖÜ„\"]", u):
        return None
    return u


def titel(t: Treffer, text: str | None = None) -> str:
    """„Vergabe der Bauleistungen Los 21 – Estricharbeiten … an N3Bau GmbH“; verweist der Beschluss auf seine Überschrift („für o. g.
    Vorhaben“, ``ueberschrift``, braucht den Seitentext ``text``): „Vergabe: <Überschrift> an <Firma>“; ohne erkennbaren Gegenstand
    „Vergabe an <Firma>“."""
    if text and (u := ueberschrift(text, t.satz, t.auftragnehmer)):
        u = re.sub(r"^(?:Stadt|Gemeinde)\s+[A-ZÄÖÜ][\w\-]+,\s*", "", u)  # „Stadt Ilmenau, Ersatzneubau …“
        roh = f"{u} an {t.auftragnehmer}" if re.match(r"(?i)(?:auftrags)?vergabe\b", u) else f"Vergabe: {u} an {t.auftragnehmer}"
        if NACHTRAG.search(t.satz) and not NACHTRAG.search(roh):
            roh = f"Nachtrag: {roh}"
        return roh if len(roh) <= TITEL_MAX else roh[:TITEL_MAX].rsplit(" ", 1)[0] + " …"
    g = GEGENSTAND.search(t.satz)
    if not g and (f := FUER.search(t.satz, _vor_dem_namen(t.satz, t.auftragnehmer))):
        g = f  # Leubsdorf „den Zuschlag an die Firma X aus Y für die Software … zum Brutto-Preis von …“
    if g:
        roh = re.sub(r"\s+", " ", f"Vergabe {g.group('p').lower()} {g.group('g')}").strip(" ,;:-–„“\"")
        if roh.count("„") != roh.count("“"):
            roh = re.sub(r"\s*[„“]\s*", " ", roh).strip()  # Anführung ohne Gegenstück („Holzeinschlag Herbst 2026“ am Satzende abgeschnitten)
        if t.auftragnehmer not in roh:
            roh = f"{roh} an {t.auftragnehmer}"
    else:
        roh = f"Vergabe an {t.auftragnehmer}"
    if NACHTRAG.search(t.satz) and not roh.lower().startswith("nachtrag"):
        roh = f"Nachtrag: {roh}"
    if len(roh) > TITEL_MAX:
        roh = roh[:TITEL_MAX].rsplit(" ", 1)[0] + " …"
    return roh


# --- Auftraggeber: die Körperschaft, deren Gremium beschließt ------------------------------------------------------------------
#
# Befund 11.12.2026 (Bestand 686 Vergaben, Abschnitte der Amtsblätter gelesen): Verwaltungsgemeinschaften, Ämter und erfüllende
# Gemeinden drucken die Beschlüsse ihrer Mitgliedsgemeinden ab („Der Gemeinderat Gehofen beschließt …“ im Amtsblatt der VG Artern,
# „Die Gemeindevertretung Teichland/Gatojce beschließt … Den Zuschlag erhält das Unternehmen Krüger“ im Amtsblatt Peitz, „Der
# Gemeinderat Weißkeißel beschloss …“ im Amtsblatt Weißwasser, „Beschlüsse der Gemeinderatssitzung Oberweid vom 02.07.2026 Der
# Gemeinderat beschließt …“ in den Rhöner Nachrichten). Bisher nur bei VG/Amt und nur, wenn der Satz selbst den Gemeinderat „der
# Gemeinde X“ nannte; sonst stand die herausgebende Stelle da.
_ORTSNAME = r"[A-ZÄÖÜ][\wäöüß\-]+(?:\s?/\s?[A-ZÄÖÜ][\w.\-]*)?(?:\s+(?:am|an\s+der|im|bei|ob\s+der)\s+[A-ZÄÖÜ][\w\-]+)?"
_KEIN_ORT = r"(?!(?:Die|Der|Das|Den|Dem|Des|Ein|Eine|Am|Im|In|Zu|Mit|Für|Bei|Von|Nach|Kinder|Jugend|Sitzung|Beschluss|Beschlüsse|Herr|Frau)\b)"
_GEMEINDE_GREMIUM = r"Gemeinderat(?:e?s)?|Gemeindevertretung|Gemeinderatssitzung|Gemeindevertretersitzung"
_STADT_GREMIUM = r"Stadtrat(?:e?s)?|Stadtverordnetenversammlung|Stadtratssitzung"
KOMMUNE = re.compile(
    # „Der Gemeinderat der Gemeinde Birx“, „Der Bau-, Sanierungs- und Umweltausschuss der Stadt Artern“, „Beschlüsse des Stadtrates der
    # Stadt Kaltennordheim“
    rf"(?:{_GEMEINDE_GREMIUM}|{_STADT_GREMIUM}|Ortschaftsrat(?:e?s)?|\w*[Aa]usschuss(?:es)?(?:\s+des\s+(?:Stadtrates|Gemeinderates))?)\s+der\s+"
    rf"(?P<a1>Gemeinde|Stadt)\s+{_KEIN_ORT}(?P<n1>{_ORTSNAME})"
    # „Der Gemeinderat Gehofen beschließt“, „Die Gemeindevertretung Teichland/Gatojce beschließt“, „Beschlüsse der Gemeinderatssitzung
    # Oberweid vom …“, „Sitzung der Gemeindevertretung Tauer/Turjej am …“ (Artikel davor, Verb/Datum danach: nicht Ratsmitglieder
    # „Gemeinderat Müller“)
    rf"|\b(?:[Dd]er|[Dd]ie|des)\s+(?:(?P<g2>{_GEMEINDE_GREMIUM})|(?P<s2>{_STADT_GREMIUM}))\s+{_KEIN_ORT}(?P<n2>{_ORTSNAME})"
    r"(?=\s+(?:beschlie(?:ß|ss)t|beschloss|hat\b|fasste|vom\b|am\b|in\s+(?:ihrer|seiner)\b))"
    # „Die Gemeinde Frankenheim beschließt“, „Die Stadt Kaltennordheim beschließt“
    rf"|\b(?:Die|die)\s+(?P<a3>Gemeinde|Stadt)\s+{_KEIN_ORT}(?P<n3>{_ORTSNAME})\s+(?=(?:beschlie(?:ß|ss)t|beschloss|vergibt|vergab|beauftragt|erteilt)\b)"
    # Abschnittskopf „Gemeinde Triebel/Vogtl. Der Gemeinderat fasste in der öffentlichen Sitzung am 27. Oktober 2026 folgende Beschlüsse“
    rf"|\b(?P<a4>Gemeinde|Stadt)\s+{_KEIN_ORT}(?P<n4>{_ORTSNAME})\s+(?=(?:Der|Die)\s+(?:{_GEMEINDE_GREMIUM}|{_STADT_GREMIUM})\s+(?:fasste|hat)\b)")
# Gremium ohne Namen im Beschluss („Der Gemeinderat beschließt …“, „Der Bau-, Sanierungs- und Umweltausschuss beschließt …“): gilt die
# letzte davor benannte Kommune (Abschnittskopf, voriger Beschluss)
GREMIUM_OHNE_NAME = re.compile(r"\b(?:Der|Die|der|die)\s+(?:(?P<g>Gemeinderat|Gemeindevertretung)|(?P<s>Stadtrat|Stadtverordnetenversammlung)|"
                               r"(?P<a>(?:[\w\-]+,?\s+){0,4}?\w*[Aa]usschuss))"
                               r"\s+(?=(?:beschlie(?:ß|ss)t|beschloss|hat\b|fasste|stimmt|bestätigt|vergibt|vergab))")
# Gremium der herausgebenden Stelle selbst (Amt, Verwaltungsgemeinschaft): „Der Amtsausschuss des Amtes Peitz/Picnjo beschließt“
GREMIUM_DER_STELLE = re.compile(r"Amtsausschuss|Gemeinschaftsversammlung|Verbandsversammlung")


def _kommune(m: re.Match) -> tuple[str, str]:
    """(„Gemeinde“/„Stadt“, Name); sorbische Zweitnamen fallen weg („Teichland/Gatojce“ → „Teichland“), Kürzel bleiben („Triebel/Vogtl.“)."""
    for nr in "1234":
        if m.group(f"n{nr}"):
            art = m.group(f"a{nr}") if nr != "2" else ("Gemeinde" if m.group("g2") else "Stadt")
            name = m.group(f"n{nr}")
            break
    teile = [x.strip() for x in name.split("/", 1)]
    name = f"{teile[0]}/{teile[1]}" if len(teile) == 2 and teile[1].endswith(".") else teile[0]
    return art, name.rstrip(".") if "/" not in name else name


def _art(name: str) -> str:
    """Art der Körperschaft: „stadt“ (Stadt, Bergstadt, Lutherstadt …), „gemeinde“ (Gemeinde, Markt), sonst das erste Wort."""
    w = name.split()[0].lower()
    return "stadt" if w.endswith("stadt") else "gemeinde" if w in ("gemeinde", "markt", "ortsgemeinde") else w


def _dieselbe(stelle: Stelle, art: str, name: str) -> bool:
    """Die herausgebende Stelle selbst („Stadtrat der Stadt Freiberg“ im Amtsblatt Freiberg; nicht die Stadt Peitz im Blatt des Amtes Peitz)."""
    eigen = stelle.name.split(None, 1)[1] if " " in stelle.name else stelle.name
    a, b = name.split("/")[0].lower().strip(), eigen.split("/")[0].lower().strip()
    return _art(stelle.name) == _art(art) and (a == b or b.startswith(a + " ") or a.startswith(b + " "))


def _beschluss_anfang(text: str, i: int) -> int:
    """Anfang des Beschlusses, in dem der Satz an ``i`` steht: seine Nummer (höchstens 800 Zeichen davor, kein Abstimmungsergebnis
    dazwischen), sonst der Satz davor."""
    lo = max(0, i - 800)
    nummern = [m.start() for m in NUMMER.finditer(text, lo, i)] + [m.start() for m in BESCHLUSS_ANFANG.finditer(text, lo, i)]
    abst = [m.end() for m in ABSTIMMUNG.finditer(text, lo, i)]
    if nummern and not (abst and max(abst) > max(nummern)):
        return max(nummern)
    vorher = rs._saetze(text[max(lo, max(abst, default=lo)):i])
    return i - len(vorher[-1]) - 1 if vorher and len(vorher[-1]) < 400 else i


def auftraggeber(stelle: Stelle, t: Treffer, text: str | None = None) -> str:
    """Die Körperschaft, deren Gremium beschließt; nur wenn eindeutig, sonst die herausgebende Stelle. Der Reihe nach:
    1. im Satz vor dem Auftragnehmer das letzte benannte Gremium („Der Gemeinderat der Gemeinde Birx beschließt …“);
    2. mit dem Seitentext ``text``: im selben Beschluss davor genau eine benannte Kommune („Beschluss Tei/BA/092/2025: Die
       Gemeindevertretung Teichland/Gatojce beschließt … Den Zuschlag erhält …“);
    3. beschließt ein Gremium ohne Namen („Der Gemeinderat beschließt …“): die letzte davor auf der Seite benannte Kommune der passenden
       Art (Abschnittskopf „Beschlüsse der Gemeinderatssitzung Oberweid vom …“, voriger Beschluss);
    4. Gemeinderat im Blatt einer Stadt mit ``Stelle.mitglieder``: das eine im Beschluss genannte Mitglied (Oelsnitz/Triebel).
    """
    bis = _vor_dem_namen(t.satz, t.auftragnehmer)
    # Beginnt im Satz vor dem Auftragnehmer ein neuer Beschluss (Peitz: ein „Satz“ über mehrere Beschlüsse), zählt nur dieser
    grenzen = [m.start() for m in NUMMER.finditer(t.satz, 0, bis)] + [m.start() for m in BESCHLUSS_ANFANG.finditer(t.satz, 0, bis)]
    grenzen += [m.end() for m in ABSTIMMUNG.finditer(t.satz, 0, bis)]
    s0 = max(grenzen, default=0)
    teil = t.satz[s0:bis]
    gefunden: tuple[str, str] | None = None
    if GREMIUM_DER_STELLE.search(teil):
        return stelle.name
    if im_satz := list(KOMMUNE.finditer(teil)):
        gefunden = _kommune(im_satz[-1])
    elif text and ((i := text.find(t.satz)) >= 0 or (i := text.find(t.satz[:60])) >= 0):
        anfang = i + s0 if s0 else _beschluss_anfang(text, i)
        bereich = text[anfang:i + bis]
        if GREMIUM_DER_STELLE.search(bereich):
            return stelle.name
        im_beschluss = {_kommune(m) for m in KOMMUNE.finditer(text, anfang, i)} if not s0 else set()
        if len(im_beschluss) == 1:
            gefunden = next(iter(im_beschluss))
        elif not im_beschluss and (g := GREMIUM_OHNE_NAME.search(bereich)):
            art = "Gemeinde" if g.group("g") else "Stadt" if g.group("s") else None  # Ausschuss: Gemeinde oder Stadt
            if (davor := list(KOMMUNE.finditer(text, 0, anfang))) and art in (None, _kommune(davor[-1])[0]):
                gefunden = _kommune(davor[-1])
            elif art == "Gemeinde" and _art(stelle.name) == "stadt" and stelle.mitglieder:
                genannt = {m for m in stelle.mitglieder if re.search(rf"\b{re.escape(m.split('/')[0])}\b", bereich)}
                if len(genannt) == 1:
                    gefunden = ("Gemeinde", genannt.pop())
    if gefunden is None or _dieselbe(stelle, *gefunden):
        return stelle.name
    return f"{gefunden[0]} {gefunden[1]}"


# --- Rohdatei ------------------------------------------------------------------------------------------------------------------


def buendel(meta: dict, seite: bytes, html: bool) -> bytes:
    puffer = io.BytesIO()
    with zipfile.ZipFile(puffer, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("eintrag.json", json.dumps(meta, ensure_ascii=False, sort_keys=True, indent=1))
        z.writestr("seite.html" if html else "seite.pdf", seite)
    return puffer.getvalue()


def entbuendeln(roh: bytes) -> tuple[dict, bytes, bool]:
    with zipfile.ZipFile(io.BytesIO(roh)) as z:
        meta = json.loads(z.read("eintrag.json"))
        html = "seite.html" in z.namelist()
        return meta, z.read("seite.html" if html else "seite.pdf"), html


# Befund 15.12.2026 (kommunal-amtsblatt 154956, Schleiz 115-14/2026): gespeichert ist „Planungsbüro Prof“ – der Leser vom 07.12. beendete
# den Satz nach „Prof.“ (seit 10.12. ``ratssysteme.NAMENSKUERZEL``). Der Reparse nimmt Name und Satz aus ``eintrag.json`` und hätte das
# nie berichtigt. Endet der gespeicherte Name auf eine solche Abkürzung bzw. ein Bindewort, liest der Reparse die Seite neu und nimmt den
# Treffer mit derselben Beschluss-Nr., dessen Name das letzte Wort enthält (Quell-ID bleibt die gespeicherte)
_ABGESCHNITTEN = re.compile(r"\b(?:" + "|".join(rs.NAMENSKUERZEL) + r")$|\s(?:und|u\.|&|\+)$")


def _name_abgeschnitten(name: str) -> bool:
    return bool(_ABGESCHNITTEN.search(name or ""))


def _neu_gelesen(t: Treffer, seiten: list[str]) -> Treffer | None:
    """Treffer der neu gelesenen Seiten zu ``t`` (gleiche Beschluss-Nr., längerer Name mit dem letzten Wort des alten); sonst None."""
    if not t.nummer:
        return None
    voll = lambda s: re.sub(r"[^a-z0-9äöüß]", "", s.lower())  # noqa: E731
    alt = re.sub(r"\s(?:und|u\.|&|\+)$", "", t.auftragnehmer.strip())
    letztes = voll(alt.split()[-1]) if alt.split() else ""
    kandidaten = [x for x in treffer(seiten) if x.nummer == t.nummer and letztes and letztes in voll(x.auftragnehmer)
                  and len(x.auftragnehmer) > len(alt)]
    if len(kandidaten) != 1:
        return None
    x = kandidaten[0]
    return Treffer(t.seite, x.auftragnehmer, x.ort, t.betrag if t.betrag is not None else x.betrag, x.satz, t.nummer, t.jahr, t.beschluss or x.beschluss)


def bekanntmachung_aus_datei(rohdaten: bytes, abgerufen_am: datetime, veroeffentlicht_am: datetime | None = None, **_) -> Bekanntmachung:
    meta, seite, html = entbuendeln(rohdaten)
    stelle = next((s for s in STELLEN if s.name == meta["stelle"]), None)
    if stelle is None:
        raise ValueError(f"{KENNUNG}: {meta['stelle']} ist keine angebundene Stelle")
    text = seitentext(html_text(seite) if html else "\n".join(pdf_seiten(seite)))
    # 09.12.2026: ``beschluss_satz`` auch hier, damit ein Reparse die vor dem Tag gespeicherten Sätze berichtigt
    t = Treffer(meta["seite"], meta["auftragnehmer"], meta.get("ort"), meta.get("betrag"), beschluss_satz(meta["satz"]), meta.get("nummer"), meta.get("jahr"),
                meta.get("beschluss"))
    if _name_abgeschnitten(t.auftragnehmer) and (neu := _neu_gelesen(t, [html_text(seite)] if html else pdf_seiten(seite))) is not None:
        t = neu
    # Volltext: Kopf und der Beschluss selbst (``beschluss_fenster``); ohne erkennbares Fenster wie bisher die ganze Seite
    rumpf = beschluss_fenster(text, t.satz) or text.strip()
    nr = t.nummer or t.beschluss  # Befund 13.12.2026 (Bösenbrunn „Beschluss 2026/110“): auch die Kennung in weiterer Form
    kopf = [f"Beauftragtes Unternehmen: {t.auftragnehmer}" + (f", {t.ort}" if t.ort else ""), f"Beschluss: {t.satz}",
            f"Fundstelle: {meta['linktext'] or 'Amtsblatt'}, Seite {t.seite}" + (f", Beschluss-Nr. {nr}" if nr else "")]
    if NACHTRAG.search(t.satz):
        kopf.insert(0, "Nachtrag zu einem bestehenden Auftrag")
    datum = date.fromisoformat(meta["ausgabe"]) if meta.get("ausgabe") else None
    # 11.12.2026: Titel (Überschrift bei „o. g. Vorhaben“) und Auftraggeber (Mitgliedsgemeinden) aus dem Seitentext, damit ein Reparse
    # den Bestand berichtigt
    ti = titel(t, text)
    return h.bekanntmachung(
        rohdaten,
        quelle=KENNUNG,
        quell_id=meta["quell_id"],
        quell_url=meta["url"],
        abgerufen_am=abgerufen_am,
        bekanntmachungsart=_V,
        titel=ti,
        auftraggeber_name=auftraggeber(stelle, t, text),
        auftragsart=rs.wb._auftragsart(None, ti, t.satz),
        auftragswert=t.betrag,
        veroeffentlicht_am=veroeffentlicht_am or (datetime(datum.year, datum.month, datum.day, tzinfo=h.BERLIN) if datum else None),
        volltext="\n".join(kopf) + ("\n\n" + rumpf if rumpf else ""),
        volltext_quelle="seite" if html else "pdf",
        bundesland=stelle.land,
        land="DE",
    )


# --- Adapter -------------------------------------------------------------------------------------------------------------------


class AmtsblattAdapter(h.ListenAdapter):
    """Archivseite → Ausgaben des Jahres (Auftrag je Dokument) → Vergaben mit Auftragnehmer (je Vergabe eine Rohdatei)."""

    kennung = KENNUNG
    datei_endung = "zip"
    liste_sortiert = False
    abschnitte_einzeln = True
    listen_waechter = True
    leer_ist_fertig = True  # ein Dokument ohne Vergabe ist gelesen und erledigt

    def __init__(self, *a, **k) -> None:
        super().__init__(*a, **k)
        self._status = None
        self._fertig: set[str] = set()
        self._jahrgang: dict[str, int] = {}  # Jahrgangsseite → Jahr
        self._eb_zuletzt: float | None = None  # letzter Abruf bei eBlättle (``Abrufer.uhr``)
        self._eb_halt: str | None = None  # Grund, aus dem eBlättle in diesem Lauf nicht mehr abgerufen wird

    def abschnitte(self) -> Iterable[str | None]:
        heute = h.heute_berlin()
        urls = [x for s in STELLEN for x in archiv_urls(s, archiv_jahre(heute))]
        self._jahrgang = {u: j for u, j in urls if j is not None}
        return [u for u, _ in urls]

    def seiten(self, abschnitt: str | None, modus: Modus, seit: date | None) -> Iterator[list[h.Eintrag]]:
        stelle = stelle_der_url(abschnitt)
        antwort = self._holen(abschnitt)
        heute = h.heute_berlin()
        if antwort.status_code == 404 and self._jahrgang.get(abschnitt) == heute.year and heute.month <= VORJAHR_BIS_MONAT:
            return  # die Seite des neuen Jahrgangs gibt es am Jahresanfang oft noch nicht (keine Ausgabe, kein Fehler)
        h.antwort_pruefen(antwort, f"Archiv {abschnitt}")
        jahre = range(JAHR_AB, h.heute_berlin().year + 1)
        docs = {d.url: d for j in jahre for d in dokumente(antwort.content, str(getattr(antwort, "url", abschnitt)), j, stelle)}
        yield [h.Eintrag(schluessel=dokument_schluessel(d),
                         daten={"stelle": stelle.name, "url": d.url, "linktext": d.linktext, "html": d.html, "quell_id_aus_detail": True,
                                **({"post": [list(p) for p in d.post]} if d.post else {})})
               for d in docs.values()]

    def list(self, status, modus, seit=None) -> Iterator[Auftrag]:
        self._status = status
        self._fertig = set(status.fertige_schluessel(self.kennung))
        yield from super().list(status, modus, seit)

    def _holen(self, url: str, felder: dict[str, str] | None = None):
        """Ein Abruf. Verwaltungsportal: das Download-Formular der Seite (zwei verborgene Felder, kein Eingabefeld), wie es die Seite
        selbst schickt. eBlättle (ein Host für alle Blätter): mindestens ``EBLAETTLE_ABSTAND`` zwischen zwei Abrufen; nach HTTP 503
        bzw. 429 oder einem Abbruch keine weiteren Abrufe dort in diesem Lauf (Probelauf 23.12.2026: 503 nach 406 Abrufen)."""
        eb = urlsplit(url).netloc.lower() == EBLAETTLE_HOST
        if eb:
            if self._eb_halt:
                raise RuntimeError(f"eBlättle: nach {self._eb_halt} in diesem Lauf kein Abruf mehr ({url})")
            if self._eb_zuletzt is not None and (rest := EBLAETTLE_ABSTAND - (self.abrufer.uhr() - self._eb_zuletzt)) > 0:
                self.abrufer.schlafen(rest)
        try:
            antwort = self.abrufer.post(formular_ziel(url), data=felder) if felder else self.abrufer.get(url)
        except Exception as fehler:
            if eb:
                self._eb_halt = type(fehler).__name__
            raise
        finally:
            if eb:
                self._eb_zuletzt = self.abrufer.uhr()
        if eb and antwort.status_code in (429, 503):
            self._eb_halt = f"HTTP {antwort.status_code}"
        return antwort

    def _lesen(self, url: str, html: bool, post: Iterable[Iterable[str]] = ()) -> tuple[bytes, list[str], bool]:
        antwort = self._holen(url, {k: v for k, v in post})
        h.antwort_pruefen(antwort, f"Dokument {url}")
        roh = antwort.content
        if roh[:5] == b"%PDF-":
            return roh, pdf_seiten(roh), False
        return roh, [html_text(roh)], True

    def _rohdateien(self, stelle: Stelle, d: dict, roh: bytes, seiten: list[str], html: bool, doppelt: set[str]) -> list[Rohdatei]:
        ausgabe = ausgabe_datum(d["url"], d["linktext"])
        aus = []
        for t in treffer(seiten):
            if t.jahr is not None and (t.jahr < JAHR_AB - 1 or (html and t.jahr < JAHR_AB)):
                continue  # Sammelseiten mit allen Jahrgängen: nur Beschlüsse ab dem Vorjahr (HTML: ab JAHR_AB)
            v = vergabe_schluessel(stelle.host, t)  # je Stelle (Leubsdorf: News auf der Website, PDF bei verwaltungsportal.de)
            if (v in doppelt or (t.nummer and ohne_nummer_schluessel(stelle.host, d["url"], t) in doppelt)
                    or betrag_schon_fertig(stelle.host, t, doppelt)):
                continue  # schon geladen; mit Nummer: dieselbe Vergabe stand aus diesem Dokument schon ohne Nummer da; gleicher Betrag
            doppelt.add(v)
            qid = quell_id(d["url"], t)
            meta = {"quell_id": qid, "stelle": stelle.name, "url": d["url"], "linktext": d["linktext"], "seite": t.seite,
                    "auftragnehmer": t.auftragnehmer, "ort": t.ort, "betrag": t.betrag, "satz": t.satz, "nummer": t.nummer, "jahr": t.jahr,
                    "ausgabe": ausgabe.isoformat() if ausgabe else None, "vergabe": v}
            if t.beschluss and not t.nummer:
                meta["beschluss"] = t.beschluss  # Kennung in weiterer Form (Volltext „Beschluss-Nr.“), nicht im Anker
            inhalt = buendel(meta, roh if html else pdf_seite(roh, t.seite), html)
            veroeffentlicht = datetime(ausgabe.year, ausgabe.month, ausgabe.day, tzinfo=h.BERLIN) if ausgabe else None
            aus.append(Rohdatei(quell_id=qid, version=1, inhalt=inhalt, dateiname=self.dateiname(qid), quell_url=d["url"],
                                tag=ausgabe or h.heute_berlin(), veroeffentlicht_am=veroeffentlicht))
        return aus

    def fetch(self, auftrag: Auftrag) -> list[Rohdatei]:
        d = auftrag.daten
        stelle = next(s for s in STELLEN if s.name == d["stelle"])
        roh, seiten, html = self._lesen(d["url"], d.get("html", False), d.get("post", ()))
        neu = self._rohdateien(stelle, d, roh, seiten, html, self._fertig)
        if html:
            # Beschluss-Seite (Leubsdorf: je Bekanntmachung eine News mit PDF): ihre PDFs des Jahres eine Ebene tiefer, jedes einmal
            for j in range(JAHR_AB, h.heute_berlin().year + 1):
                for unter in dokumente(roh, d["url"], j):
                    k = dokument_schluessel(unter)
                    if unter.html or k in self._fertig:
                        continue
                    self._fertig.add(k)
                    u_roh, u_seiten, u_html = self._lesen(unter.url, False)
                    neu += self._rohdateien(stelle, {"url": unter.url, "linktext": unter.linktext or d["linktext"]}, u_roh, u_seiten, u_html,
                                            self._fertig)
                    if self._status is not None:
                        self._status.fortschritt_setzen(self.kennung, k, "fertig", 0)
        if self._status is not None:
            for r in neu:  # Vergabe vermerken: dieselbe in einer späteren Ausgabe (Rat nach Ausschuss) wird kein zweiter Eintrag
                meta = json.loads(zipfile.ZipFile(io.BytesIO(r.inhalt)).read("eintrag.json"))
                self._status.fortschritt_setzen(self.kennung, meta["vergabe"], "fertig", 0)
                if not meta.get("nummer"):  # ohne Beschluss-Nr.: Dokument und Auftragnehmer vermerken (``ohne_nummer_schluessel``)
                    k = ohne_nummer_schluessel(stelle.host, meta["url"], Treffer(0, meta["auftragnehmer"], None, None, "", None, None))
                    self._status.fortschritt_setzen(self.kennung, k, "fertig", 0)
                    self._fertig.add(k)
        return neu

    def detail(self, eintrag: h.Eintrag) -> tuple[bytes, str, str]:  # pragma: no cover - fetch ist überschrieben
        raise NotImplementedError

    def einzel_url(self, qid: str, version: int | None = None) -> str:
        return "https://" + qid.split("#", 1)[0]

    def einzel_laden(self, qid: str, version: int | None = None) -> tuple[bytes, str]:
        """Golden-Prüfung: Archivseite(n) der Stelle für den Linktext (Ausgabedatum), dann das Dokument; darin der Treffer mit dem
        Anker der Quell-ID. Dokumente eine Ebene tiefer (Leubsdorf: PDF bei verwaltungsportal.de) gehören zur Stelle ihres Anfangs."""
        url = self.einzel_url(qid, version)
        host = urlsplit(url).netloc.lower()
        stelle = NACH_HOST.get(host) or next(s for s in STELLEN if any(urlsplit(u).netloc.lower() == host for u in s.archiv))
        linktext, post = "", ()
        jahre = range(JAHR_AB, h.heute_berlin().year + 1)
        for archiv, jahrgang in archiv_urls(stelle, jahre):  # Jahrgangsseiten: alle seit JAHR_AB (ältere Einträge)
            a = self.abrufer.get(archiv)
            if jahrgang is not None and a.status_code == 404:
                continue
            h.antwort_pruefen(a, f"Archiv {archiv}")
            if d := next((d for j in jahre for d in dokumente(a.content, archiv, j, stelle) if d.url == url), None):
                linktext, post = d.linktext, d.post
                break
        roh, seiten, html = self._lesen(url, False, post)
        for r in self._rohdateien(stelle, {"url": url, "linktext": linktext}, roh, seiten, html, set()):
            if r.quell_id == qid:
                return r.inhalt, url
        raise RuntimeError(f"{qid}: Vergabe nicht mehr im Dokument gefunden")

    def gesamtzahl(self) -> tuple[int, str, int]:
        return 0, f"Amtsblätter, {len(STELLEN)} Kommunen: keine Gesamtzahl (Vergaben nur in den Beschlüssen)", 0

    @classmethod
    def parse(cls, rohdaten: bytes, abgerufen_am: datetime, quell_url: str, **kwargs) -> Bekanntmachung:
        return bekanntmachung_aus_datei(rohdaten, abgerufen_am, kwargs.get("veroeffentlicht_am"))
