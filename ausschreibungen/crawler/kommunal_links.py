"""Vergabeseiten von Kommunen als Linklisten, Welle 10 (16.11.2026): gemeinsames Gerüst für CMS-Familien, deren
Vergabeseiten nur Links auf Detailseiten oder PDFs führen. Je Familie eine eigene Kennung (``FAMILIEN``):

* ``kommunal-ies`` – Information Enterprise Server (Sitepark; Klassen ``SP-…``): Wetzlar (Suchergebnisliste mit Datum
  vor dem Titel, Detailseiten), Salzgitter (PDF-Liste), Delmenhorst
  (Ex-post-PDFs „NNNN-EPT-…“), Braunschweig (PDF-Listen VOB, UVgO/VgV, Auftragsvergaben; Linktext = Verfahrensart,
  Gegenstand in der Beschreibung daneben). Detailseiten: ``h1.SP-Headline--article``, ``div.SP-Intro``,
  ``footer time[datetime]`` (Veröffentlichung).
* ``kommunal-ionas`` – CMS IONAS (Verbandsgemeinden in RLP): Haßloch (``ul.document-list``; die Dokumente leiten
  direkt auf das PDF der Bekanntmachung), Dahner Felsenland (PDF-Linkliste). Detailseiten: ``div.teaser-text``.
* ``kommunal-contentxxl`` – contentXXL (Samtgemeinden in Niedersachsen): Gellersen (Ex-post-Transparenz) und Aue
  (Ausschreibungen und beabsichtigte beschränkte Ausschreibungen, gemischt mit Stellenanzeigen) als Dokumentlisten,
  Quell-ID über ``raid`` (``ResourceImage.aspx?raid=…``), weil die Download-Links eine je Abruf neue Kennung tragen.

Befund 16.11.2026 (Generator-Abgleich des Kommunal-Scans): Weitere Stellen dieser Familien führen keine eigene Liste
(Verweis auf eine Plattform), sind leer oder schreiben Vergaben als Fließtext (Bobenheim-Roxheim, Kandel); sie sind
nicht angebunden.

Rohdatei ist ein ZIP wie bei ``kommunal-weblication``: ``seite.url`` (Listenseite; bestimmt Familie, Stelle und
Liste), ``eintrag.html`` (das ``<li>`` bzw. ``<a>`` byte-genau aus der Listenseite) und, wo es eine gibt,
``bekanntmachung.html`` (die Detailseite unverändert); leitet die Detailseite auf eine Datei weiter (IONAS), steht
deren Adresse in ``datei.url``. PDFs sind Begleitdateien (Volltext Schritt 2). Quell-ID ist ``<host><Pfad>`` der
Detailseite bzw. des PDFs.
"""

from __future__ import annotations

import html as html_modul
import io
import re
import warnings
import zipfile
from collections.abc import Iterable, Iterator
from copy import deepcopy
from dataclasses import dataclass, field, replace
from datetime import date, datetime
from urllib.parse import parse_qs, quote, unquote, urljoin, urlsplit

from ausschreibungen.crawler import begleit
from ausschreibungen.crawler import html_hilfen as h
from ausschreibungen.crawler import kommunal_ceasy as kc
from ausschreibungen.crawler import kommunal_dvv as kd
from ausschreibungen.crawler import kommunal_weblication as wb
from ausschreibungen.crawler.basis import Modus
from ausschreibungen.model.schema import Bekanntmachung

ZIP_ZEIT = (2026, 1, 1, 0, 0, 0)
LINK = re.compile(rb'<a\b[^>]*?\bhref="([^"]*)"[^>]*>(.*?)</a\s*>', re.I | re.S)
# „PDF-Datei 20,26 kB“ (Salzgitter, nach dem Entfernen der Tags „PDF -Datei“), „(PDF-Datei, 7,31 KB)“ (Delmenhorst)
DATEIINFO = re.compile(r"\s*\(\s*PDF-Datei:\s*PDF,\s*[\d.,]+\s*[kKMG]i?B\s*\)"  # Welle 12, iKISS Gardelegen: „(PDF-Datei: PDF, 165 kB)“
                       r"|\s*\(?\s*(?:PDF|DOCX?|XLSX?|ZIP)\s*-?\s*Datei\b\s*(?:,?\s*[\d.,]+\s*[kKMG]i?B\b)?\s*\)?"
                       r"|\s*[\d.,]+\s*[kKMG]i?B\s*/\s*(?:pdf|docx?|xlsx?|zip)\b"  # contentXXL: „0,02 MB / pdf“
                       # Welle 15: Aichhalden „(PDF | 42 KB)“, Haslach „(PDF / 515 KB)“
                       r"|\s*\(\s*(?:PDF|DOCX?|XLSX?)\s*[|/]\s*[\d.,]+\s*[kKMG]i?B\s*\)"
                       r"|\s*\(PDF\)\s*$"  # Welle 15, Eggenstein-Leopoldshafen: „Laborausstattung (11.05.2026) (PDF)“
                       r"|\s+PDF\s*$", re.I)  # Welle 11, Goldberg-Mildenitz: Dateityp hinter dem Linktext
WEG = re.compile(r"\(Öffnet in einem neuen Tab\)|\bvorlesen\b|Dieses Dokument vorlesen"
                 r"|\s*:\s*Datei in neuem Fenster öffnen|\(\s*PDF,\s*[\d.,]+\s*[kKMG]i?B\s*\)|[​-‍﻿\xad]"  # iKISS; Gießen: weiche Trennstriche
                 # Welle 13: Dateigröße am Ende („…: 107 kB“, „: (210 kB)“, „(22 kB)“, Oyten „( 124 kB , )“)
                 r"|\s*:?\s*\(\s*[\d.,]+\s*[kKMG]i?B\s*,?\s*\)\s*$|\s*:\s*[\d.,]+\s*[kKMG]i?B\s*$|\s+\d[\d.,]*\s*[kKM]B\s*$", re.I)
# iKISS „… Datum: 16.11.2026“ bzw. „Datum: 16.11.2026 …“ (Eigenschaft des Listeneintrags)
DATUM_EIGENSCHAFT = re.compile(r"\s*,?\s*Datum:\s*(\d{1,2}\.\d{1,2}\.\d{4})\s*")
# Hirsch & Wölfl: „… (PDF-Dokument, 213,59 KB, 09.10.2026)“ bzw. „… PDF-Dokument 67,12 KB 14.04.2025“ (Datum der Datei)
# (Größe optional: die Welle-13-Regel in WEG nimmt „… 140,5 KB“ am Ende schon vorher weg, Aidlingen)
PDF_DOKUMENT = re.compile(r"\s*\(?\s*PDF-Dokument\s*,?\s*(?:[\d.,]+\s*[kKMG]i?B)?\s*,?\s*(\d{1,2}\.\d{1,2}\.\d{4})?\s*\)?")
# „12.11.2026: …“, Goldberg-Mildenitz „05.10.2026 - …“; Welle 15: Nordenham „2026-05-20: …“, Kahl und Haslach „2026.10.10 - …“
DATUM_VORN = re.compile(r"^(\d{1,2}\.\d{1,2}\.\d{4}|\d{4}-\d{2}-\d{2}|\d{4}\.\d{2}\.\d{2})\s*[:\-–]?\s*")
# Welle 16, Loitz: „Titel 17.07.2025 - Rest“; Welle 26, Kehl: „Titel (231 KB ) (11.05.2026)“ – das Datum in Klammern am Ende
DATUM_MITTE = re.compile(r"(?<=\S)\s+(\d{1,2}\.\d{1,2}\.\d{4})(?=\s*(?:[-–]\s|$))|(?<=\S)\s+\((\d{1,2}\.\d{1,2}\.\d{4})\)\s*$")
NACHLAUF = re.compile(r"\s+(?:Mehr|Weiterlesen\s*(?:…|\.\.\.)?)$")  # Welle 15, Dänischenhagen: „… Mehr“ (Link im Listenpunkt)
UEBERSCHRIFT = re.compile(rb"<h([1-6])\b[^>]*>(.*?)</h\1\s*>", re.I | re.S)
# Welle 15 (Eggenstein-Leopoldshafen): Rubriken als Akkordeon-Knöpfe ``<button class="accordion-button">…</button>``
AKKORDEON_KOPF = re.compile(rb"<(h[1-6]|button)\b[^>]*>(.*?)</\1\s*>", re.I | re.S)
# Veröffentlichung im Text der Detailseite (Contao „Veröffentlicht am 12.08.2026 09:02 Uhr“, Pixelpioniere „Meldung vom …“)
VEROEFFENTLICHT = re.compile(r"(?:Ver[öo]ffentlicht\s+am|Meldung\s+vom)\s*:?\s*(\d{1,2}\.\d{1,2}\.\d{4})", re.I)
PRESSEMITTEILUNG = re.compile(r"Pressemitteilung\s+vom\s*:?\s*(\d{1,2}\.\d{1,2}\.\d{4})", re.I)  # Welle 16, NOLIS Kirchdorf: am Ende des Texts
# Linktexte ohne eigenen Inhalt: Titel kommt dann aus dem Absatz bzw. der Überschrift davor
AUFTRAG_ERTEILT = re.compile(r"Auftragserteilung|Zuschlagserteilung|Erteilung eines Auftrag|vergebene[rn]? Auftr[äa]g", re.I)
AUFTRAG_ERTEILT_TEXT = re.compile(r"über die Erteilung eines Auftrag|Information über Zuschlagserteilung", re.I)
AUSSCHREIBENDE = re.compile(r"(?:^|[.!:]\s*|\n)(?:Die|Der|Das)\s+([A-ZÄÖÜ][^.\n]{2,90}?)\s+(?:schreibt|schreiben|beabsichtigt|beabsichtigen)\b")
BILD = re.compile(r"\.(?:png|jpe?g|tiff?)$", re.I)  # 02.12.2026 (AZV Region Heide): die Bekanntmachung ist ein Bild, keine Seite
LEERER_LINKTEXT = re.compile(r"^(?:Bekanntmachung|Download|herunterladen|hier|mehr|weitere Informationen|anzeigen"
                             r"|(?:Ausführliche Informationen:\s*)?Hier zum Download|Details anzeigen"  # Welle 12: Winnweiler, Überlingen
                             r"|Bekanntmachung der Auftragsvergabe"  # Welle 15, Rust: Gegenstand in der Überschrift
                             r"|Link Vergabebekanntmachung)$", re.I)  # Welle 16, Ueckermünde: Maßnahme und Los davor
# Welle 13: Amt Lütjenburg „Formblatt 124 zur Bestätigung der Eignung“. 28.11.2026 (Bad Bramstedt-Land „Formular 341
# Information über eine Beauftragung - VOB B 2023.22“): das ausgefüllte VHB-Formblatt 341 ist die Information über einen
# vergebenen Auftrag, kein Vordruck für Bieter
FORMULAR = re.compile(r"Eigenerkl[äa]rung|Bieterdatei|Bieterkartei|Tariftreue|Mustererkl[äa]rung|Formular(?![\s_-]*341)|Stellenausschreibung"
                      r"|Formblatt(?![\s_-]*341)", re.I)
DAB = re.compile(r"deutsches-ausschreibungsblatt\.de/VN/([A-Za-z0-9][\w.-]+)")


# 29.11.2026 (Freigabe des Nutzers, Belege in docs/datum-belege-2026-11-29.md): Bei diesen Stellen ist das einzige Datum der
# Liste der Stand der Datei (neben Dateigröße und Dateityp) oder der Anfang des Dateinamens, keine Veröffentlichung. Es fällt
# weiter aus dem Titel heraus, kommt aber nicht ins Veröffentlichungsdatum; auch der Ordnertag nicht (er trug bisher dieses Datum)
OHNE_DATUM = frozenset({
    # Dateistand
    "wiernsheim.de", "lenningen.de", "vaihingen.de", "bad-saeckingen.de", "tiefenbronn.de", "trossingen.de", "rauenberg.de", "nuertingen.de",
    "eppingen.de", "gemeindegrafenau.de", "kraichtal.de", "oberreichenbach.de", "vellberg.de", "waghaeusel.de", "neuhausen-enzkreis.de",
    "vgog.de", "hausach.de", "wittnau.de", "boebingen.de", "egesheim.de", "graben-neudorf.de", "stadt-loewenstein.de", "tauberbischofsheim.de",
    # Dateiname
    "haslach.de", "mosbach.de", "amt-wittenburg.de", "ludwigslust.de", "kreis-lup.de", "amt-stralendorf.de", "lemfoerde.de",
    "hoerselberg-hainich.de", "tengen.de", "hamburg.de", "haiterbach.de",
})
# 01.12.2026 (Freigabe des Nutzers „Nur Titel-Datum leeren“): Datum ohne Erklärung in Titel, Linktext oder Überschrift („15.08.2018
# Ersatzneubau …“). Ein Datum, das die Detailseite selbst nennt („Veröffentlicht am“, „Meldung vom“), gilt weiter
OHNE_TITELDATUM = frozenset({
    "leimen.de", "landkreis-waldshut.de", "wedel.de", "rhein-neckar-kreis.de", "esslingen.de", "landkreis-heilbronn.de", "saarbruecken.de",
    "kreis-kleve.de", "nk-se.de",
    "amt-miltzow.de", "artland.de", "kehl.de", "amt-goldberg-mildenitz.de", "stadt-walsrode.de", "triberg.de", "loitz.de",
    "schneverdingen.de", "nordenham.de", "erzgebirgskreis.de", "amnf.de", "stadt-schenefeld.de", "kuenzelsau.de", "wetzlar.de",
    "eichstetten.de", "bad-kreuznach.de", "kupferzell.de", "stadtfehmarn.de",
    "freilassing.de",  # Welle 53: „TT.MM.JJJJ[:] Maßnahme – VE …“ im Linktext ohne Erklärung
    "moenchweiler.de",  # 14.12.2026: „23.07.2026 Freihändige Vergabe - …“ im Linktext ohne Erklärung
    "amt-schafflund.de",  # 14.12.2026: Linktext = Dateiname „2026-06-15_GM-Lindewitt_…“ (Datum ohne Erklärung, keine Detailseiten)
    # 15.12.2026: „01.05.2026 Amtliche Bekanntmachung …“ vorn im Linktext, die Meldung selbst ist vom 28.05.2026 (Adresse)
    "wanfried.de",
})


@dataclass(frozen=True)
class Liste:
    pfad: str
    links: str  # Regex auf den (entschlüsselten) Pfad der Einträge derselben Site (mit „?Abfrage“ bei ``id_parameter``)
    art: str | None = None  # reine Rubrik: Art fest
    art_muster: tuple[tuple[str, str], ...] = ()  # (Regex auf Pfad oder Titel, Art), z. B. Delmenhorst „-EPT-“
    # Dateien über eine Kennung in der Abfrage (contentXXL ``DownloadCount.aspx?raid=…&rn=<je Abruf neu>``): Quell-ID und
    # Abruf über die feste Adresse ``datei_pfad`` mit dieser Kennung (``/ResourceImage.aspx?raid={id}``)
    id_parameter: str | None = None
    datei_pfad: str | None = None
    nur_vergaben: bool = False  # gemischte Dokumentlisten (Aue: auch Stellenausschreibungen): nur Titel mit Vergabebezug
    # Welle 11: Titel aus der Umgebung des Links, wenn der Linktext allein nichts sagt: „p“ = umschließender Absatz
    # (Rastede: „Sanierung Schule …; Sanitär- und Lüftungstechnik » Bekanntmachung“), „ueberschrift“ = letzte Überschrift
    # davor (Goldberg-Mildenitz: Akkordeon-Kopf, Lahn-Dill-Kreis: Maßnahme über den Gewerke-Links); Welle 15 „teaser“ =
    # Kopf des umschließenden ``<div>`` vor der Dateiliste (Amt Züssow: Datum und „Gemeinde …: Maßnahme“); Welle 16
    # „ueberschrift_absatz“ = letzte Überschrift und der Absatz unmittelbar vor dem Absatz mit dem Link (Ueckermünde:
    # Maßnahme als Kastenkopf, darunter je Los ein Absatz und der Link „Link Vergabebekanntmachung“); 24.11.2026
    # „absatz_davor“ = der Absatz ohne Link unmittelbar vor dem Absatz mit dem Link ist der Titel, der Linktext zählt nicht
    # (Amt Mittelangeln: fetter Gegenstand, darunter der Link „Vergabebekanntmachung“)
    kontext: str | None = None
    ausschluss: str | None = None  # Regex auf Titel und Pfad: Formulare, Merkblätter, Verkäufe in derselben Liste
    # Welle 12: Dateien auf einem anderen Host (Verwaltungsportal: ``daten2.verwaltungsportal.de/dateien/seitengenerator/…``);
    # Quell-ID dann ``<Host der Stelle>/@<Dateihost><Pfad>``
    datei_host: str | None = None
    # Welle 12 (iKISS ``loadDocument.phtml?FID=…``, ``index.php?object=tx,…``): Regex auf den Pfad; passt er, gehört die
    # Abfrage zur Adresse und das Muster gilt für Pfad und Abfrage (``/media/custom/….PDF?<Zeitstempel>`` bleibt ohne)
    abfrage_behalten: str | None = None
    # Parameter, die nicht zur Adresse gehören (iKISS „call=suche“: Detailseiten aus der Suche antworten unserem User-Agent
    # mit HTTP 404, ohne den Parameter mit dem Inhalt; LK Mecklenburgische Seenplatte 17.11.2026)
    abfrage_weg: str | None = None
    # Welle 12: nur Links im Inhaltsbereich (Regex für Anfang und Ende, z. B. ``<main`` … ``</main>``); Seitenleisten
    # und Navigation führen dieselben Dateitypen (Flensburg: Broschüren). Fehlt der Anfang, gilt die ganze Seite.
    bereich: tuple[str, str] | None = None
    datum_eigenschaft: bool = False  # iKISS: „Datum: 16.11.2026“ im Listeneintrag ist die Veröffentlichung
    linktext_ohne_endung: bool = False  # NOLIS: Dateiname „….pdf“ als Linktext
    # Welle 12 (Überlingen „Status: vergeben | Vergabe erfolgt | Offen“): (Regex auf den Text der Detailseite, Art), vor den
    # allgemeinen Regeln, weil der Vorspann der Seite alle Arten nennt
    art_text: tuple[tuple[str, str], ...] = ()
    # Welle 14 (Helmstedt: Linktext = Dateiname „Bekanntmachung_Auftragsvergabe_Kindergarten_….pdf“): Titel aus dem
    # Dateinamen, der Regex nimmt einen gleichbleibenden Vorspann weg
    titel_aus_datei: str | None = None
    # Welle 15 (Aichhalden „Sanierung … Ganztagesbetreuung_Schreinerarbeiten“, Künzelsau „… VOBA EU_Kinderhaus am Fluss“):
    # der Unterstrich trennt Maßnahme und Gewerk
    unterstrich: bool = False
    # Welle 15 (Amt Barth „… - Stadt Barth“, Amt Züssow „Gemeinde Bandelin: …“): Regex auf den Titel, Gruppe 1 ist die
    # Auftraggeberin (Ämter veröffentlichen für ihre Gemeinden)
    auftraggeber_titel: str | None = None
    akkordeon: bool = False  # Welle 15: Rubrik auch aus Akkordeon-Knöpfen (``kontext="ueberschrift_art"``, Eggenstein-Leopoldshafen)
    # Welle 16 (Loitz „Baumpflege Görmin 17.07.2025 - Bekanntmachung Auftrag“): das Datum steht mitten im Linktext; es ist
    # die Veröffentlichung und fällt aus dem Titel heraus („Baumpflege Görmin – Bekanntmachung Auftrag“)
    datum_im_titel: bool = False
    # Welle 16: gleichbleibender Vorspann des Linktexts, der nicht zum Gegenstand gehört (Regex am Anfang des Titels;
    # Eppingen „Auftragsbekanntmachung nach § 30 der Unterschwellenvergabeordnung zum Vergabeverfahren "…"“, Amt Dorf
    # Mecklenburg-Bad Kleinen „– 341 – …“ nach der Nummer des VHB-Formblatts); Anführungszeichen um den Rest fallen mit weg
    titel_vorspann: str | None = None
    # Welle 16: Titel der Detailseite abweichend von der Familie: „liste“ = Titel des Listeneintrags (Kirchdorf: ``<h1>``
    # ist der Name der Samtgemeinde), sonst XPath (Sögel: allgemeine Überschrift, der Gegenstand steht im Link zur Datei)
    # bzw. mehrere XPath, deren Texte mit „ – “ verbunden werden (Freiamt: Maßnahme und Gewerk)
    titel_quelle: str | tuple[str, ...] | None = None
    # Welle 18: gleichbleibender Nachlauf des Linktexts (Regex am Ende des Titels; Kleinblittersdorf „… Datei öffnen“,
    # Fehmarn „… »“, Meckenbeuren „… ~“ vor der Dateigröße)
    titel_nachspann: str | None = None
    # 24.11.2026 (Erfurt „Zuschlag“): Tabellenzeilen ohne Links. Je ``<tr>`` mit Zellen ein Eintrag, die Spalten nach den
    # Köpfen der Tabelle (``ZEILEN_SPALTEN``); Quell-ID ``<Vergabeseite>#<Vergabe-Nr.>``, keine Detailseite. Rohdatei:
    # ``eintrag.html`` = die Zeile, ``kontext.html`` = Tabelle bis zum Ende des Kopfs (Überschrift, ``<thead>``)
    zeilen: bool = False
    # (Regex auf die Vergabe-Nr., Vergabeordnung), z. B. Erfurt „FVB …“ (Bau) bzw. „FVL …“ (Lieferung)
    ordnung_muster: tuple[tuple[str, str], ...] = ()
    # 25.11.2026 (Wuppertal): Regex auf das HTML der Zeile, Gruppe 1 ist eine feste Kennung der Zeile (verstecktes
    # Formularfeld ``nr``); sie ist dann der Anker der Quell-ID statt Datum und Titel, die sich oft wiederholen
    zeilen_kennung: str | None = None
    # 25.11.2026 (iKISS Elmshorn, Neustadt an der Weinstraße u. a.): Regex auf Pfad und Abfrage der Einträge, deren Dateien
    # unserem User-Agent mit HTTP 404 antworten (im Browser mit dem Dokument) – Sperre, keine Umgehung. Solche Einträge
    # bestehen nur aus den Angaben der frei abrufbaren Listenseite (Titel, Rubrik, Datum); die Datei wird weder als
    # Detailseite noch als Bekanntmachungs-PDF abgerufen. Die Quell-URL bleibt die Datei (für Menschen im Browser
    # erreichbar). Übrige Links derselben Liste (Neubrandenburg: ``/media/custom``) werden wie sonst geladen.
    gesperrt: str | None = None
    # 22.12.2026 (Leonberg): der Titel steht im Listenpunkt doppelt (als Überschrift und noch einmal als Linktext); die Wiederholung
    # fällt weg. Bisher hing das an ``gesperrt`` – seit dem Nutzer-Test 6841905 (Dateien werden geladen) ein eigenes Merkmal
    titel_doppelt: bool = False
    # 25.11.2026 (Leonberg): Rubrik nur aus Überschriften bis zu dieser Ebene (``kontext="ueberschrift_art"``); die Titel
    # der Einträge stehen selbst in ``<h4>``
    ueberschrift_bis: int | None = None
    # 25.11.2026 (Landkreis Tuttlingen): mit ``datum_eigenschaft`` ist nur der Text vor „Datum: …“ der Titel, danach folgt
    # eine Beschreibung (Leistungsverzeichnis in Stichworten)
    datum_trennt: bool = False
    # 25.11.2026 (Amt Stralendorf): Linktext = Dateiname mit Bindestrichen bzw. Unterstrichen statt Leerzeichen
    # („Planungsleistungen-Freianlagen-Bewegungshof-Stralendorf“)
    bindestrich: bool = False
    # 26.11.2026 (Rastatt „Prallwände, Projekt-Nr.: ZVS-2026-007, Veröffentlichungsdatum: 3. November 2026“): Regex auf den
    # Titel (vor Vor- und Nachspann), Gruppe 1 ist das Datum der Veröffentlichung, auch mit Monatsnamen
    datum_text: str | None = None
    # 28.11.2026 (Geestequelle, Jimdo-Downloadmodul): der Gegenstand steht im Modul neben dem Link („cc-m-download-title“),
    # nicht im Linktext („Download“ bzw. das Symbol). (Regex auf den Anfang des Moduls, Regex mit Gruppe 1 = Titel im
    # Modul); der Treffer gilt als Linktext, beide Links des Moduls bekommen ihn
    titel_modul: tuple[str, str] | None = None
    # 28.11.2026 (Schneverdingen, contentXXL mit ``<base href="https://www.schneverdingen.de/">``): relative Links gelten ab
    # der Wurzel der Website, nicht ab der Listenseite (auch beim erneuten Lesen des Fragments aus der Rohdatei, das den
    # ``<base>``-Tag nicht enthält)
    wurzel_relativ: bool = False
    # 29.11.2026 (Bad Bramstedt): der Link ist ein PDF, dessen Tabelle selbst Auftraggeber (Stadt, Schulverband oder
    # Stadtentwässerung), Verfahren, Leistung und Unternehmen nennt, dazu „Bekanntmachung TT.MM.JJJJ“. Das PDF kommt als
    # Dokument in die Rohdatei (wie DOCX); Regex auf seinen Text, Gruppe 1 ist der Auftraggeber
    pdf_auftraggeber: str | None = None
    # Welle 54 (04.12.2026, Heidenau „VOB/A §20“, RKiSH, KWL Lübeck): der Linktext sagt nichts über den Gegenstand, er steht nur im
    # verlinkten PDF. Das PDF kommt wie bei ``pdf_auftraggeber`` als Dokument in die Rohdatei; Regex auf seinen Text, Gruppe 1 ist
    # der Titel (Zeilenumbrüche werden Leerzeichen). Ohne Treffer bleibt der Titel der Liste
    titel_pdf: str | None = None
    # 29.11.2026 (Itzehoe-Land, Amt Schenefeld, Geest und Marsch, Ohrdruf): Die Liste hat Folgeseiten; der Adapter folgt dem Link
    # mit dem Titel „Nächste Seite“ bis zur letzten (TYPO3 ``/seite-2``, NOLIS ``?p0=2&…``)
    folgeseiten: bool = False
    # Welle 42 (01.12.2026, Lübeck „class="next sichtbar"“, Unstrut-Hainich-Kreis „nächste“): der Link zur nächsten Seite hat keinen
    # Titel; Regex auf das HTML der Liste, Gruppe 1 ist die Adresse
    folgeseite_muster: str | None = None
    # Welle 42 (Lübeck, Neunkirchen-Seelscheid): die Überschrift der Detailseite sagt nur „Bekanntmachung vergebener Aufträge“, der
    # Gegenstand steht im Text (Regex auf die Zeilen der Detailseite, Gruppe 1; Zeilenumbrüche werden zu Leerzeichen)
    titel_text: str | None = None
    # Welle 42 (Amt Südtondern): die Rubriken sind Absätze („<p><u><strong>Bekanntmachung über vergebene Aufträge“); Regex mit zwei
    # Gruppen (Element, Text) statt der Überschriften (``kontext="ueberschrift_art"``)
    rubrik_muster: str | None = None
    inhalt: str | None = None  # Welle 42 (Rostock): Inhaltsbereich der Detailseite abweichend von der Familie (XPath)
    # Welle 39 (29.11.2026, Amt Demmin-Land, Verwaltungsportal-Rechtsgrundlagen): die Detailseite verweist auf die Bekanntmachung auf dem
    # Dateiserver (fremder Host, Begleitdatei) und nennt ihr Datum der Veröffentlichung („Bereitgestellt am“; Regex auf den Text
    # der Detailseite, Gruppe 1 ist das Datum)
    detail_datei_host: str | None = None
    datum_detail: str | None = None
    # Welle 55 (05.12.2026, Ostfildern, cEasy): die Übersicht der Mitteilungen füllt erst JavaScript („0 Mitteilungen“), die
    # Artikel stehen aber in der XML-Sitemap der Website. Die Liste ist dann die Sitemap: jede ``<loc>``-Adresse zählt als Link
    # (Linktext = Adresse; Titel über ``titel_aus_datei`` bzw. die Detailseite)
    sitemap: bool = False
    # Nachtlauf 05.12.2026 (Grabow, iKISS Bad Bentheim und Kreis Olpe): die Vergabeseite listet Einträge weiter, deren Link
    # ins Leere führt (HTTP 404/410: WordPress-Adresse auf 200 Zeichen gekürzt, Datei gelöscht). Bisher scheiterte jede
    # Nacht derselbe Abruf (Grabow: Lauf „fehler“). Mit dieser Option zählt dann der Listeneintrag allein (Titel, Datum,
    # Rubrik), wie bei ``gesperrt``; ohne sie bleibt 404 ein Fehler.
    tote_links_aus_liste: bool = False
    # 28.12.2026 (VG Kastellaun, Prüfung der Sperren-Sitzung): die Dateien unter ``/fileadmin/`` haben einen Hotlink-Schutz – ohne
    # Referer HTTP 403 (auch im Browser), mit der Listenseite als Referer 200. Beim Laden der Datei bzw. Detailseite geht die
    # Listenseite, auf der der Link steht, als Referer mit (wie beim Klick im Browser); keine andere Kopfzeile wird verändert.
    referer: bool = False
    # 15.12.2026 (Kevelaer, IONAS „filterable-downloads“): die Dateiliste steht nicht als Links im HTML, sondern als JSON im Attribut
    # ``:initial-download-items`` (``fileName`` und ``downloadHref`` je Datei, HTML-kodiert); daraus werden Links „<a href=…>Dateiname</a>“
    downloads_json: bool = False
    # 15.12.2026 (Amt Bad Doberan-Land, WordPress/Enfold-Knöpfe): ``href='…'`` in einfachen Anführungszeichen; nur für diese Liste
    # werden sie zu doppelten (``LINK`` liest sonst nur ``href="…"``)
    href_einfach: bool = False


SITEMAP_LOC = re.compile(rb"<loc>\s*([^<\s]+)\s*</loc>", re.I)
# ``Liste.downloads_json``: je Datei „&quot;fileName&quot;:&quot;…&quot;“ und danach (vor der nächsten Datei) „&quot;downloadHref&quot;:&quot;…&quot;“
DOWNLOAD_JSON = re.compile(rb"&quot;fileName&quot;:&quot;((?:(?!&quot;).)*)&quot;(?:(?!&quot;fileName&quot;).)*?&quot;downloadHref&quot;:&quot;((?:(?!&quot;).)*)&quot;", re.S)


# dvv-Mastertemplates: ``/site/<Site>/get/params_E<Zahl>[_Dattachment]/<Nummer>/<Datei>``; die Zahl wechselt, Nummer und Datei nicht
PARAMS_E = re.compile(r"/get/params_E-?\d+(?:_Dattachment)?/(?=\d+/)")
FOLGESEITEN_HOECHSTENS = 40
_A_TAG = re.compile(rb"<a\b[^>]*>", re.I)


def naechste_seite(roh: bytes, seiten_url: str) -> str | None:
    """Adresse der nächsten Listenseite: der Link mit ``title="Nächste Seite"``, nur auf demselben Host."""
    for m in _A_TAG.finditer(roh):
        tag = _dekodiert(m.group(0))
        if re.search(r"""title=["']N[äa]chste Seite["']""", tag, re.I) and (a := re.search(r"""href=["']([^"']+)["']""", tag)):
            url = urljoin(seiten_url, html_modul.unescape(a.group(1)))
            return url if host_kurz(url) == host_kurz(seiten_url) else None
    return None


def folgeseite(roh: bytes, seiten_url: str, liste: Liste) -> str | None:
    if liste.folgeseite_muster:
        m = re.search(liste.folgeseite_muster, _dekodiert(roh), re.S)
        url = urljoin(seiten_url, html_modul.unescape(m.group(1))) if m else None
        return url if url and host_kurz(url) == host_kurz(seiten_url) else None
    return naechste_seite(roh, seiten_url) if liste.folgeseiten else None


# Blätter-Links sind keine Einträge (29.11.2026: „2“, „3“, „5“ standen als Vergaben des Amts Schenefeld in der Datenbank)
BLAETTERN = re.compile(r"^(?:\d{1,3}|[‹›«»<>]+|(?:nächste|vorherige|erste|letzte)\s+Seite|weiter|zurück)$", re.I)


def _basis(seiten_url: str, liste: Liste) -> str:
    if not liste.wurzel_relativ:
        return seiten_url
    t = urlsplit(seiten_url)
    return f"{t.scheme}://{t.netloc}/"


@dataclass(frozen=True)
class Stelle:
    host: str  # ohne „www.“, Teil der Quell-ID
    name: str  # Auftraggeberin, wenn die Bekanntmachung keine nennt
    land: str
    listen: tuple[Liste, ...]
    www: bool = True

    @property
    def basis(self) -> str:
        return f"https://www.{self.host}" if self.www else f"https://{self.host}"


@dataclass(frozen=True)
class Familie:
    kennung: str
    stellen: tuple[Stelle, ...]
    inhalt: tuple[str, ...]  # XPath des Inhaltsbereichs einer Detailseite, der erste Treffer zählt
    titel: str = "//h1"  # Überschrift der Detailseite
    # Welle 11 (Contao, TYPO3): die Detailseite hat nur eine allgemeine Überschrift („Ausschreibung“) oder Datum und
    # Titel in einem; der Titel des Listeneintrags gilt
    titel_aus_liste: bool = False
    # Welle 11 (Vogelsbergkreis): gemeinsame Vergabestelle; der Auftraggeber steht im Einleitungssatz („Die Stadt Alsfeld
    # schreibt …“, „Das Kreiskrankenhaus … GmbH schreibt …“, „Die Stadtwerke Alsfeld (Hessen) beabsichtigen …“)
    auftraggeber_aus_text: bool = False
    # Welle 15 (Nordenham, Joomla ZOO): Download-Links der Detailseite ohne „.pdf“ in der Adresse
    # (``…?task=callelement&format=raw&…&method=download&…``), Regex auf das ``href``
    datei_links: str | None = None
    # Welle 15 (Landkreis Nordhausen, Contao): PDF-Links der Detailseite ``…html?file=files/…pdf&cid=…`` gelten relativ zu
    # ``<base href>``; abgerufen wird der Parameterwert als Pfad ab der Wurzel (``/files/…pdf``)
    datei_parameter: str | None = None


def host_kurz(url: str) -> str:
    return urlsplit(url).netloc.lower().removeprefix("www.")


# 02.12.2026 (Güstrow): die Seite ist auf Neos umgestellt. Die Adresse einer Datei enthält jetzt ihre SHA-1-Prüfsumme
# (``/_Resources/Persistent/3/2/d/1/<Prüfsumme>/<Name>.pdf``). Für die Dateien, die vor dem Umzug schon angebunden waren (17 mit
# gleicher Prüfsumme wie die gespeicherte Rohdatei, 2 neu gespeicherte Ausschreibungstexte), gilt die alte Quell-ID weiter.
UMGEZOGEN = {pruefsumme: f"guestrow.de/fileadmin/downloads/{datei}.pdf" for pruefsumme, datei in (
    ("32d1b73a2c181e439b051919c22bdfe1e8dc8762", "Raupe"), ("bab28eeb6222e5c754a000b0c30f09b744c848a7", "Glasreinigung__PDF_"),
    ("dcc5548d8fa8e83a07a7469bc85f8de8933ff5c8", "Radlader__PDF_"),
    ("5f88d5043aca27147947bbaa165d650665be2544", "IT"),
    ("d7e380433e7486c4684b32d074dbefcb4a576084", "Rosengarten"),
    ("1ad3fe5b4c2224e1d7876d71af2e74cf8be1ffe1", "Kon"),
    ("927f8d40bb15dc9baebac8492fa0f378c490a147", "Pachen"),
    ("a9925bf8d01fb44ce7383670475c8aab7bd61141", "Dach_Bibo"),
    ("9f859af4d936021c0731e860de4a3bfb3d274d90", "Riss"),
    ("6ab598e9d527f12ad1dc195c03f5cfbc603e0f0e", "Bekanntmachung_Holzeinschlag_22.9.26"),
    ("ec9f9a9893c362ed192191e86718fa5f4db97afe", "Brink"),
    ("6b632297fe5c5bab33cc633d12269c155278e409", "Ger%C3%BCstbau"),
    ("33facf9c8549744353ef93123b93f46f3985692f", "Bekanntmachung_05.10.26"),
    ("26a58d3fc91c9c78ece39661e4aa380486c81b9d", "Bekanntmachung_Autohaus_05.10.26"),
    ("e68b2e584f07383085a89d5d3359fa2d50f0d11a", "Bekanntmachung_Rettungsboot"),
    ("2258fc4183a18e07adcb2f31f97dc65c657fc262", "Bekanntmachung_Mietw%C3%A4sche"),
    ("def3047c71c30e918b630daca776640d71f351bf", "Markierungsarbeiten"),
    ("02b513222de385c0a35e6678ee9b5e11ee87083c", "Abwasserdruckrohrleitung_G%C3%BCstrow_bis_Kl%C3%A4ranlage_Parum__3._Bauabschnitt_Industriegel%C3%A4nde"),
    ("ca565800a074c954b8fab2b6c48418e0e3da7063", "Niklotstra%C3%9Fe_1._BA_Igelweg_bis_Alt-G%C3%BCstrower_Stra%C3%9Fe"),
)}
_NEOS = re.compile(r"/_Resources/Persistent/(?:[0-9a-f]/){4}([0-9a-f]{40})/")


def quell_id(url: str, seiten_url: str | None = None) -> str:
    """``<host><Pfad>[?Abfrage]``; liegt die Datei auf einem fremden Host (``Liste.datei_host``), führt der Host der
    Vergabeseite: ``<host>/@<Dateihost><Pfad>``."""
    teile = urlsplit(url)
    if (m := _NEOS.search(teile.path)) and m.group(1) in UMGEZOGEN:
        return UMGEZOGEN[m.group(1)]
    ziel = f"{host_kurz(url)}{teile.path}" + (f"?{teile.query}" if teile.query else "")
    if seiten_url and host_kurz(url) != host_kurz(seiten_url):
        return f"{host_kurz(seiten_url)}/@{ziel}"
    return ziel


def _dekodiert(roh: bytes) -> str:
    """UTF-8, ersatzweise Windows-1252 (iKISS liefert ISO-8859-15, wie ``html_hilfen.dokument``)."""
    try:
        return roh.decode("utf-8")
    except UnicodeDecodeError:
        return roh.decode("cp1252", "replace")


def _klartext(roh: bytes | str) -> str:
    t = _dekodiert(roh) if isinstance(roh, bytes) else roh
    t = re.sub(r"<!--.*?-->", " ", t, flags=re.S)  # 23.11.2026: auskommentierter Text gehört nicht zum Titel
    t = re.sub(r"<(script|style|svg)\b.*?</\1>", " ", t, flags=re.S | re.I)  # svg: Symbol-Titel („ICON_TITLE“)
    t = re.sub(r"<br\s*/?>|</(?:p|div|li|span)>", " ", t, flags=re.I)
    # Tags mit „>“ in Attributwerten (LK Mecklenburgische Seenplatte: ``title="… EG">``) als Ganzes entfernen
    t = html_modul.unescape(re.sub(r"<(?:[^>\"']|\"[^\"]*\"|'[^']*')*>", " ", t)).replace("\xa0", " ")
    t = re.sub(r"&nbsp;?", " ", t)  # Welle 16, Eppingen: doppelt kodiert („&amp;nbsp“) im Linktext
    # Welle 15, Dänischenhagen: Symbole einer Icon-Schrift (``&#xf04d;``, privater Unicode-Bereich) vor dem Titel
    return h.norm(re.sub(r"[-]", " ", t)) or ""


# --- Rohdatei (ZIP) -----------------------------------------------------------------------------


def buendel(seiten_url: str, eintrag: bytes, seite: bytes | None, datei_url: str | None = None, kontext: bytes | None = None) -> bytes:
    puffer = io.BytesIO()
    teile = [("seite.url", seiten_url.encode("utf-8")), ("eintrag.html", eintrag)]
    if seite is not None:
        teile.append(("bekanntmachung.html", seite))
    if datei_url:
        teile.append(("datei.url", datei_url.encode("utf-8")))
    if kontext is not None:  # Welle 11: Überschrift vor dem Link, byte-genau aus der Listenseite
        teile.append(("kontext.html", kontext))
    with zipfile.ZipFile(puffer, "w", zipfile.ZIP_DEFLATED) as archiv:
        for name, inhalt in teile:
            info = zipfile.ZipInfo(name, date_time=ZIP_ZEIT)
            info.compress_type = zipfile.ZIP_DEFLATED
            archiv.writestr(info, inhalt)
    return puffer.getvalue()


def entbuendeln(rohdaten: bytes, kennung: str = "kommunal-links") -> tuple[str, bytes, bytes | None, str | None]:
    try:
        with zipfile.ZipFile(io.BytesIO(rohdaten)) as archiv:
            namen = set(archiv.namelist())
            if not {"seite.url", "eintrag.html"} <= namen:
                raise ValueError(f"{kennung}: ZIP ohne seite.url/eintrag.html")
            seite = archiv.read("bekanntmachung.html") if "bekanntmachung.html" in namen else None
            datei = archiv.read("datei.url").decode("utf-8") if "datei.url" in namen else None
            return archiv.read("seite.url").decode("utf-8"), archiv.read("eintrag.html"), seite, datei
    except zipfile.BadZipFile as fehler:
        raise ValueError(f"{kennung}: Rohdatei ist kein ZIP") from fehler


WORD_NS = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
OFFICE_HOECHSTENS = 20 * 1024 * 1024  # entpackte Größe von word/document.xml (Schutz vor ZIP-Bomben)


def ist_html(seite: bytes) -> bool:
    """Detailseite ist HTML – nicht ein Dokument, auf das der Link direkt zeigt (NOLIS Neuenkirchen: DOCX, 18.11.2026)."""
    return not (seite.startswith(b"PK\x03\x04") or begleit.ist_pdf(seite))


def word_zeilen(inhalt: bytes) -> list[str] | None:
    """Absätze eines Word-Dokuments (DOCX) als Textzeilen; None, wenn ``inhalt`` kein lesbares DOCX ist."""
    if not inhalt.startswith(b"PK\x03\x04"):
        return None
    try:
        with zipfile.ZipFile(io.BytesIO(inhalt)) as archiv:
            info = archiv.getinfo("word/document.xml")
            if info.file_size > OFFICE_HOECHSTENS:
                return None
            xml = archiv.read(info)
    except (zipfile.BadZipFile, KeyError):
        return None
    from lxml import etree

    try:
        wurzel = etree.fromstring(xml, etree.XMLParser(resolve_entities=False, no_network=True))
    except etree.XMLSyntaxError:
        return None
    zeilen = []
    for absatz in wurzel.iter(f"{WORD_NS}p"):
        teile = []
        for knoten in absatz.iter(f"{WORD_NS}t", f"{WORD_NS}tab", f"{WORD_NS}br"):
            teile.append(knoten.text or "" if knoten.tag == f"{WORD_NS}t" else " ")
        zeile = h.norm("".join(teile).replace("\xa0", " "))
        if zeile:
            zeilen.append(zeile)
    return zeilen


def kontext_aus(rohdaten: bytes) -> bytes | None:
    with zipfile.ZipFile(io.BytesIO(rohdaten)) as archiv:
        return archiv.read("kontext.html") if "kontext.html" in archiv.namelist() else None


# --- Listenseite --------------------------------------------------------------------------------


@dataclass
class Listeneintrag:
    url: str
    titel: str
    linktext: str
    fragment: bytes  # <li> bzw. <a> byte-genau
    datum: date | None = None
    pdf: bool = False
    kontext: bytes | None = None  # Überschrift vor dem Link (``Liste.kontext == "ueberschrift"``), byte-genau
    qid: str = ""  # Quell-ID (``quell_id``; bei ``Liste.datei_host`` mit dem Host der Vergabeseite)


def _umgebendes_li(roh: bytes, start: int, ende: int, skripte: list[tuple[int, int]], tag: bytes = b"li") -> tuple[int, int] | None:
    """Das innerste ``<li>`` (bzw. ``<p>``), das den Link umschließt (für Beschreibungen neben dem Link, Braunschweig)."""
    pos = start
    muster = re.compile(rb"<" + tag + rb"[\s>]", re.I)
    for _ in range(4):
        li = max((m.start() for m in muster.finditer(roh, max(0, pos - 8000), pos)), default=-1)
        if li < 0:
            return None
        li_ende = wb._ende(roh, li, tag, skripte)
        if li_ende >= ende:
            # nur ein Listenpunkt des Eintrags, kein umfassender Navigations- oder Seitenblock
            return (li, li_ende) if li_ende - li < 4000 else None
        pos = li
    return None


def _ueberschrift_davor(roh: bytes, start: int, skripte: list[tuple[int, int]], akkordeon: bool = False,
                        bis: int | None = None, rubrik: str | None = None) -> bytes | None:
    """Die letzte Überschrift (``<h1>`` … ``<h6>``, mit ``akkordeon`` auch der Knopf eines Akkordeons) vor dem Link,
    außerhalb von Skripten; mit ``bis`` nur Überschriften bis zu dieser Ebene (``Liste.ueberschrift_bis``)."""
    letzte = None
    muster = re.compile(rubrik.encode(), re.I | re.S) if rubrik else AKKORDEON_KOPF if akkordeon else UEBERSCHRIFT
    for m in muster.finditer(roh, 0, start):
        ebene = m.group(1).lower().removeprefix(b"h")  # UEBERSCHRIFT: „4“, AKKORDEON_KOPF: „h4“ bzw. „button“
        if bis is not None and not (ebene.isdigit() and int(ebene) <= bis):
            continue
        if not wb._im_skript(m.start(), skripte) and _klartext(m.group(2)):
            letzte = m.group(0)
    return letzte


def _letzter_absatz(roh: bytes, start: int, skripte: list[tuple[int, int]]) -> bytes | None:
    """25.11.2026 (Finsterwalde): der letzte Absatz ohne Link vor dem Link (Maßnahme über den Dateilisten der Lose),
    byte-genau; eine Überschrift dazwischen beendet die Suche."""
    von = max(0, start - 6000)
    letzte = None
    for m in re.finditer(rb"<p\b[^>]*>((?:(?!<p\b|</p>).)*)</p>|<h[1-6]\b", roh[von:start], re.I | re.S):
        if m.group(0)[:2].lower() == b"<h":
            letzte = None
        elif not re.search(rb"<a\b", m.group(1), re.I) and _klartext(m.group(1)) and not wb._im_skript(von + m.start(), skripte):
            letzte = m.group(0)
    return letzte


ABSATZ_AM_ENDE = re.compile(rb"<p\b[^>]*>((?:(?!<p\b|</p>).)*)</p>\s*$", re.I | re.S)


def _ueberschrift_und_absatz(roh: bytes, start: int, ende: int, skripte: list[tuple[int, int]]) -> bytes | None:
    """Welle 16 (Ueckermünde): die letzte Überschrift vor dem Link und, wenn unmittelbar vor dem Absatz des Links ein
    Absatz ohne Link steht, dieser Absatz (byte-genau aneinandergefügt; ``titel_mit_ueberschrift`` trennt beide)."""
    letzte = None
    for m in UEBERSCHRIFT.finditer(roh, 0, start):
        if not wb._im_skript(m.start(), skripte) and _klartext(m.group(2)):
            letzte = m
    if letzte is None:
        return None
    absatz = _umgebendes_li(roh, start, ende, skripte, b"p")
    davor = roh[letzte.end(): absatz[0] if absatz else start]
    m = ABSATZ_AM_ENDE.search(davor[-3000:])
    if m and not re.search(rb"<a\b", m.group(1), re.I) and _klartext(m.group(1)):
        return letzte.group(0) + m.group(0)
    return letzte.group(0)


def _absatz_davor(roh: bytes, start: int, ende: int, skripte: list[tuple[int, int]]) -> bytes | None:
    """24.11.2026 (Amt Mittelangeln): der Absatz ohne Link unmittelbar vor dem Absatz mit dem Link, byte-genau."""
    absatz = _umgebendes_li(roh, start, ende, skripte, b"p")
    if absatz is None:
        return None
    m = ABSATZ_AM_ENDE.search(roh[max(0, absatz[0] - 3000): absatz[0]])
    if m and not re.search(rb"<a\b", m.group(1), re.I) and _klartext(m.group(1)):
        return m.group(0)
    return None


MONATE = {"januar": 1, "februar": 2, "märz": 3, "maerz": 3, "april": 4, "mai": 5, "juni": 6, "juli": 7, "august": 8,
          "september": 9, "oktober": 10, "november": 11, "dezember": 12}


def datum_lang(wert: str) -> date | None:
    """„3. November 2026“ bzw. „03.11.2026“."""
    m = re.fullmatch(r"\s*(\d{1,2})\.\s*([A-Za-zÄäÖöÜü]+)\s+(\d{4})\s*", wert)
    if m:
        monat = MONATE.get(m.group(2).lower())
        try:
            return date(int(m.group(3)), monat, int(m.group(1))) if monat else None
        except ValueError:
            return None
    return h.datum_de(wert.strip())


def _datum_aus_titel(liste: Liste, titel: str) -> date | None:
    m = re.search(liste.datum_text, titel, re.I) if liste.datum_text else None
    return datum_lang(m.group(1)) if m else None


def datum_vorn(wert: str) -> date | None:
    """Datum aus ``DATUM_VORN``: TT.MM.JJJJ, seit Welle 15 auch JJJJ-MM-TT und JJJJ.MM.TT."""
    m = re.fullmatch(r"(\d{4})[-.](\d{2})[-.](\d{2})", wert)
    if not m:
        return h.datum_de(wert)
    try:
        return date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
    except ValueError:
        return None


def _teaser_kopf(roh: bytes, start: int, ende: int, skripte: list[tuple[int, int]]) -> bytes | None:
    """Welle 15 (Amt Züssow): Kopf des innersten ``<div>`` um den Link (Datum und Absatz vor der Dateiliste)."""
    kasten = _umgebendes_li(roh, start, ende, skripte, b"div")
    if kasten is None:
        return None
    teil = roh[kasten[0]:kasten[1]]
    schluss = re.search(rb"<ul\b|<a\b", teil, re.I)
    kopf = teil[: schluss.start()] if schluss else None
    return kopf if kopf and _klartext(kopf) else None


def _titel_im_modul(roh: bytes, start: int, muster: tuple[str, str]) -> tuple[str, tuple[int, int]] | None:
    """``Liste.titel_modul``: Titel im Modul, das den Link enthält (letzter Modulanfang vor dem Link bis zum nächsten),
    und die Spanne des Moduls; sie ist der Listeneintrag in der Rohdatei, damit der Parser den Titel wiederfindet. Im
    Fragment allein (Modul ab Anfang) gilt der Anfang 0."""
    anfang_re = re.compile(muster[0].encode(), re.I)
    anfang = max((a.start() for a in anfang_re.finditer(roh, max(0, start - 8000), start + 1)), default=-1)
    if anfang < 0:
        return None
    naechstes = anfang_re.search(roh, anfang + 1)
    ende = min(naechstes.start() if naechstes else len(roh), anfang + 8000)
    t = re.compile(muster[1].encode(), re.I | re.S).search(roh, anfang, ende)
    titel = _klartext(t.group(1)) if t else ""
    return (titel, (anfang, ende)) if titel else None


def titel_mit_ueberschrift(ueberschrift: bytes, titel: str, linktext: str) -> tuple[str, date | None]:
    """„Maßnahme – Gewerk“ aus Überschrift und Linktext; ein Datum vorn in der Überschrift ist die Veröffentlichung.
    Folgt der Überschrift ein Absatz (``kontext="ueberschrift_absatz"``), gilt „Überschrift – Absatz“ als Kopf."""
    kopf = _klartext(ueberschrift)
    if (u := UEBERSCHRIFT.match(ueberschrift)) and (rest := _klartext(ueberschrift[u.end():])):
        kopf = f"{_klartext(u.group(0))} – {rest}"
    datum = None
    d = DATUM_VORN.match(kopf)
    if d:
        datum = datum_vorn(d.group(1))
        kopf = kopf[d.end():].strip()
    if not kopf:  # nur ein Datum (Welle 15, Künzelsau: mehrere Dateien in einem Absatz)
        return titel, datum
    if not titel or LEERER_LINKTEXT.match(linktext or "") or titel.lower() in kopf.lower():
        return kopf, datum
    return f"{kopf} – {titel}", datum


def _treffer_im_fragment(fragment: bytes, seiten_url: str, liste: Liste, muster: re.Pattern) -> list[str]:
    """Quell-IDs der verschiedenen Links im Listenpunkt, die zur Liste gehören, in Reihenfolge."""
    ziele: list[str] = []
    for m in LINK.finditer(KOMMENTAR.sub(b"", fragment)):
        url = urljoin(_basis(seiten_url, liste), html_modul.unescape(_dekodiert(m.group(1))).strip()).split("#", 1)[0]
        teile = urlsplit(url)
        behalten = bool(liste.abfrage_behalten and teile.query and re.search(liste.abfrage_behalten, teile.path, re.I))
        if not muster.search(unquote(teile.path) + (f"?{teile.query}" if teile.query and (liste.id_parameter or behalten) else "")):
            continue
        qid = quell_id(url if behalten else url.split("?", 1)[0], seiten_url)
        if qid not in ziele:
            ziele.append(qid)
    return ziele


KOMMENTAR = re.compile(rb"<!--.*?-->", re.S)


def _ausgeblendet(roh: bytes) -> list[tuple[int, int]]:
    """Skripte und HTML-Kommentare: Links, Überschriften und Tags darin zeigt der Browser nicht (Güstrow: ein
    auskommentierter Link auf ein Plakat von 2017; Holdorf: Dateilinks im Kommentar, sichtbar ist „zzt. keine“)."""
    return wb._skriptbereiche(roh) + [(m.start(), m.end()) for m in KOMMENTAR.finditer(roh)]


TABELLE = re.compile(rb"<table\b.*?</table\s*>", re.I | re.S)
ZEILE = re.compile(rb"<tr\b[^>]*>.*?</tr\s*>", re.I | re.S)
ZELLE = re.compile(rb"<(t[dh])\b[^>]*>(.*?)</\1\s*>", re.I | re.S)
# ``Liste.zeilen``: Spaltenkopf (Regex) → Feld; der erste passende Eintrag gilt, mehrere Titelspalten werden verbunden
ZEILEN_SPALTEN = (
    ("referenz", r"Vergabe-?\s*Nr|Vergabenummer|Aktenzeichen"),
    ("unternehmen", r"Unternehmen|Auftragnehmer|Zuschlag"),
    ("datum", r"Ver[öo]ffentlich|Datum"),
    ("verfahren", r"Verfahren"),
    ("ort", r"^Ort\b|Ausf[üu]hrungsort"),
    ("zeitraum", r"^Zeitraum"),  # Dillingen „Zeitraum der Leistungserbringung“ gehört nicht zum Titel
    ("titel", r"Ma(?:ß|ss)nahme|Gegenstand|Bezeichnung|Leistung"),
)


def _von_bis(roh: bytes, liste: Liste) -> tuple[int, int]:
    von, bis = 0, len(roh)
    if liste.bereich:
        anfang = re.search(liste.bereich[0].encode(), roh, re.I)
        if anfang:
            ende = re.search(liste.bereich[1].encode(), roh[anfang.end():], re.I)
            von, bis = anfang.start(), (anfang.end() + ende.start() if ende else len(roh))
    return von, bis


def tabellenkopf(tabelle: bytes) -> bytes:
    """Tabelle bis zum Ende des Kopfs (``</thead>``, sonst bis zur ersten Zeile mit ``<th>``) – byte-genau."""
    if m := re.search(rb"</thead\s*>", tabelle, re.I):
        return tabelle[:m.end()]
    erste = next((z for z in ZEILE.finditer(tabelle) if re.search(rb"<th\b", z.group(0), re.I)), None)
    return tabelle[:erste.end()] if erste else b""


def zeilenwerte(kopf: bytes, zeile: bytes) -> dict[str, str] | None:
    """Felder einer Tabellenzeile nach den Spaltenköpfen; None für Kopf-, Leer- und abweichende Zeilen."""
    kopfzeilen = [z for z in ZEILE.findall(kopf) if re.search(rb"<th\b", z, re.I)]
    if not kopfzeilen or not re.search(rb"<td\b", zeile, re.I):
        return None
    namen = [_klartext(m.group(2)) for m in ZELLE.finditer(kopfzeilen[-1])]
    zellen = [_klartext(m.group(2)) for m in ZELLE.finditer(zeile)]
    if len(zellen) != len(namen) or not any(zellen):
        return None
    werte: dict[str, str] = {"spalten": "\n".join(f"{n}: {z}" for n, z in zip(namen, zellen) if z)}
    for name, wert in zip(namen, zellen):
        feld = next((f for f, muster in ZEILEN_SPALTEN if re.search(muster, name, re.I)), None)
        if feld and wert:
            werte[feld] = f"{werte[feld]} – {wert}" if feld == "titel" and feld in werte else werte.get(feld, wert)
    if caption := re.search(rb"<caption\b[^>]*>(.*?)</caption\s*>", kopf, re.I | re.S):
        werte["ueberschrift"] = _klartext(caption.group(1))
    return werte if werte.get("titel") else None


def _mit_kennung(werte: dict[str, str] | None, zeile: bytes, liste: Liste) -> dict[str, str] | None:
    if werte is not None and liste.zeilen_kennung and (m := re.search(liste.zeilen_kennung.encode(), zeile)):
        werte["kennung"] = m.group(1).decode("ascii", "replace")
    return werte


def _zeilen_anker(werte: dict[str, str]) -> str:
    if werte.get("kennung"):
        return f"nr-{werte['kennung']}"
    if werte.get("referenz"):
        # Erfurt FVL 0506/26-41: dieselbe Vergabe-Nr. in zwei Zeilen, je Zeile andere Lose („… Los 2 und 3“, „… Los 1 und 4“)
        los = re.search(r"\bLose?\s+\d+(?:\s*(?:,|und|u\.|bis|-|–|\+)\s*\d+)*", werte["titel"])
        return re.sub(r"\W+", "-", f"{werte['referenz']} {los.group(0) if los else ''}").strip("-")
    return re.sub(r"\W+", "-", f"{werte.get('datum', '')} {werte['titel']}").strip("-")[:120]


def _zeilen_der_seite(roh: bytes, seiten_url: str, liste: Liste) -> list[Listeneintrag]:
    skripte = _ausgeblendet(roh)
    von, bis = _von_bis(roh, liste)
    ergebnis: dict[str, Listeneintrag] = {}
    for t in TABELLE.finditer(roh, von, bis):
        if wb._im_skript(t.start(), skripte):
            continue
        kopf = tabellenkopf(t.group(0))
        for z in ZEILE.finditer(t.group(0), len(kopf)):
            werte = _mit_kennung(zeilenwerte(kopf, z.group(0)), z.group(0), liste)
            if werte is None:
                continue
            url = f"{seiten_url.split('#', 1)[0]}#{_zeilen_anker(werte)}"
            qid = f"{quell_id(seiten_url.split('#', 1)[0])}#{_zeilen_anker(werte)}"
            datum = h.datum_de(werte["datum"]) if werte.get("datum") else None
            ergebnis.setdefault(qid, Listeneintrag(url, werte["titel"], "", z.group(0), datum, False, kopf, qid))
    return list(ergebnis.values())


_UMLAUT = str.maketrans({"ä": "ae", "ö": "oe", "ü": "ue", "ß": "ss"})


def _woerter(text: str) -> set[str]:
    return {w for w in re.split(r"[^a-z0-9]+", text.lower().translate(_UMLAUT)) if len(w) >= 4}


def _naehe_zum_dateinamen(titel: str, url: str) -> float:
    """Anteil der Wörter des Titels (ab vier Zeichen, Umlaute umschrieben), die im Dateinamen stehen."""
    w = _woerter(titel)
    return len(w & _woerter(unquote(urlsplit(url).path.rsplit("/", 1)[-1]))) / len(w) if w else 0.0


def eintraege_der_seite(roh: bytes, seiten_url: str, liste: Liste) -> list[Listeneintrag]:
    if liste.zeilen:
        return _zeilen_der_seite(roh, seiten_url, liste)
    if liste.sitemap:
        roh = SITEMAP_LOC.sub(rb'<a href="\1">\1</a>', roh)
    if liste.downloads_json:
        roh = DOWNLOAD_JSON.sub(rb'<a href="\2">\1</a>', roh)
    if liste.href_einfach:
        roh = re.sub(rb"(<a\b[^>]*?\bhref=)'([^'\"]*)'", rb'\1"\2"', roh, flags=re.I)
    skripte = _ausgeblendet(roh)
    muster = re.compile(liste.links, re.I)
    ergebnis: dict[str, Listeneintrag] = {}
    von, bis = _von_bis(roh, liste)
    for m in LINK.finditer(roh, von, bis):
        if wb._im_skript(m.start(), skripte):
            continue
        href = html_modul.unescape(_dekodiert(m.group(1))).strip()
        if not href or href.startswith(("#", "mailto:", "tel:", "javascript:")):
            continue
        url = urljoin(_basis(seiten_url, liste), href).split("#", 1)[0]
        teile = urlsplit(url)
        # Muster gegen den Pfad, bei Kennungen in der Abfrage (contentXXL, iKISS) gegen Pfad und Abfrage
        behalten = bool(liste.abfrage_behalten and teile.query and re.search(liste.abfrage_behalten, teile.path, re.I))
        ziel = unquote(teile.path) + (f"?{teile.query}" if (liste.id_parameter or behalten) and teile.query else "")
        host_ok = host_kurz(url) == host_kurz(seiten_url) or (liste.datei_host and host_kurz(url) == liste.datei_host)
        if not host_ok or not muster.search(ziel):
            continue
        if liste.id_parameter:
            kennung = parse_qs(teile.query).get(liste.id_parameter, [None])[0]
            if not kennung:
                continue
            # Welle 15 (Bothel: ``?file=files/…/2026-49 Neubau ….pdf``): Leerzeichen und Umlaute kodiert
            url = urljoin(seiten_url, liste.datei_pfad.format(id=quote(kennung, safe="/")))
        elif not behalten:
            url = url.split("?", 1)[0]  # Abfragen der Listen (Wetzlar „?p=…“) gehören nicht zur Adresse
        elif liste.abfrage_weg:
            abfrage = "&".join(p for p in teile.query.split("&") if not re.fullmatch(liste.abfrage_weg, p))
            url = url.split("?", 1)[0] + (f"?{abfrage}" if abfrage else "")
        linktext = WEG.sub("", DATEIINFO.sub("", _klartext(m.group(2)))).strip()
        modul = _titel_im_modul(roh, m.start(), liste.titel_modul) if liste.titel_modul else None
        if modul:
            linktext = modul[0]
        datum_kontext: bytes | None = None
        if PDF_DOKUMENT.search(linktext):  # das Datum der Datei ist keine Veröffentlichung (29.11.2026)
            linktext = PDF_DOKUMENT.sub(" ", linktext).strip(" ;,")  # Wiernsheim: „…(PDF-Dokument, …);“
        if liste.linktext_ohne_endung and linktext.lower().endswith(".pdf"):  # NOLIS: Dateiname als Linktext
            linktext = linktext[:-4].strip()
        # Welle 12: „tr“ = Tabellenzeile (Recknitz-Trebeltal); Welle 15: „absatz“ = Absatz bis zum Link (Jümme)
        # 26.11.2026: „div“ = innerstes <div> um den Link (Lüneburg, Neos-Downloadliste: Text und Link „Download“ daneben)
        tag = {"p": b"p", "absatz": b"p", "tr": b"tr", "div": b"div"}.get(liste.kontext or "", b"li")
        bereich = _umgebendes_li(roh, m.start(), m.end(), skripte, tag)
        fragment = roh[bereich[0]:bereich[1]] if bereich else (roh[modul[1][0]:modul[1][1]] if modul else m.group(0))
        text = WEG.sub("", DATEIINFO.sub(" ", _klartext(fragment))).strip() if bereich else linktext
        treffer = _treffer_im_fragment(fragment, seiten_url, liste, muster) if bereich and linktext else []
        if len(treffer) > 1:
            if LEERER_LINKTEXT.match(linktext.strip("[]() ")) or len(linktext.strip("[]() ")) < 3:
                # Recknitz-Trebeltal: eine Tabellenzeile, mehrere Links „[hier]“ – eine Bekanntmachung mit Anlagen; es
                # zählt der erste Link der Zeile
                if quell_id(url, seiten_url) != treffer[0]:
                    continue
            else:
                # Welle 12 (Artland): ein Listenpunkt mit mehreren Dateien („08.07.2026 Badbergen“ und fünf Gewerke); je
                # Datei gilt der Link allein (sonst fände der Parser im Listenpunkt immer die erste Datei), ein Datum vorn
                # im Listenpunkt bleibt die Veröffentlichung (über die Liste, ``Eintrag.veroeffentlicht_am``)
                d = DATUM_VORN.match(text)
                fragment = m.group(0)
                text = f"{d.group(0)}{linktext}" if d else linktext
                if d and liste.kontext == "p":
                    # Welle 15 (Künzelsau „13.08.2026: <drei Dateien>“): das Datum geht als Kontext mit in die Rohdatei,
                    # damit es auch beim Parsen der einzelnen Datei gilt
                    datum_kontext = d.group(1).encode()
        text = re.sub(r"\s*\[\s*hier\s*\]\s*$", "", text)  # Recknitz-Trebeltal: „… Bad-Sülze [hier]“
        if bereich and PDF_DOKUMENT.search(text):
            text = PDF_DOKUMENT.sub(" ", text).strip(" ;,")
        text = h.norm(text) or linktext
        if (liste.gesperrt or liste.titel_doppelt) and (doppelt := re.fullmatch(r"(.{8,}?)\s+\1(?:\s.*)?", text, re.S)):
            text = doppelt.group(1)  # Leonberg: Titel als Überschrift und noch einmal als Linktext im Listenpunkt
        text = text.lstrip(": ").strip() or text  # Welle 13, iKISS Goslar: „: Rettungswache Seesen …“ (Symbol vor dem Titel)
        if bereich:
            text = NACHLAUF.sub("", text) or text
        if liste.kontext == "absatz" and linktext and linktext in text:
            # Welle 15 (Jümme): „<strong>Maßnahme</strong><br><a>Bekanntmachung der Ausschreibung</a><br>Hinweis …“ – der
            # Absatz bis zum Link; was danach steht (Verweis auf die Unterlagen), gehört nicht zum Titel
            vor = text[: text.index(linktext)].strip(" -–:»")
            text = f"{vor} – {linktext}" if vor else linktext
        if liste.kontext in ("p", "div") and linktext and text != linktext and text.endswith(linktext) and LEERER_LINKTEXT.match(linktext):
            text = text[: -len(linktext)].rstrip(" »›>-–:|")  # Rastede: „Maßnahme; Gewerk » Bekanntmachung“
        if (liste.kontext in ("tr", "p") and linktext and text != linktext and text.startswith(linktext)
                and LEERER_LINKTEXT.match(linktext)):
            text = text[len(linktext):].lstrip(" |:-–»")  # Welle 18, Triberg: Zeile „Download | 25.03.2025 | Ausschreibung …“
        datum = None
        d = DATUM_VORN.match(text)
        if d:
            datum = datum_vorn(d.group(1))
            text = text[d.end():].strip()
        if liste.datum_im_titel and not datum and (d := DATUM_MITTE.search(text)):
            datum = h.datum_de(d.group(1) or d.group(2))
            rest = text[d.end():].strip(" -–")
            text = f"{text[:d.start()].strip()} – {rest}" if rest else text[:d.start()].strip()
        if liste.datum_eigenschaft:
            text = re.sub(r"\s*,?\s*Autor/in:.*$", "", text)  # iKISS-Dateiliste: „…, Autor/in: Vergabestelle, Stadt Elmshorn“
            if d := DATUM_EIGENSCHAFT.search(text):
                datum = datum or h.datum_de(d.group(1))
                if liste.datum_trennt and text[:d.start()].strip():
                    text = h.norm(text[:d.start()]) or text
                else:
                    text = h.norm(f"{text[:d.start()]} {text[d.end():]}") or text
        # „ueberschrift_art“ (Welle 12, iKISS Harrislee): die Überschrift bestimmt nur die Art („Informationen über erfolgte
        # Vergaben …“), der Titel bleibt der Linktext
        kontext = (_ueberschrift_davor(roh, m.start(), skripte, liste.akkordeon, liste.ueberschrift_bis, liste.rubrik_muster)
                   if liste.kontext in ("ueberschrift", "ueberschrift_art") else None)
        if liste.kontext == "absatz_vorher":
            kontext = _letzter_absatz(roh, m.start(), skripte)
        if liste.kontext == "teaser":
            kontext = _teaser_kopf(roh, m.start(), m.end(), skripte)
        if liste.kontext == "ueberschrift_absatz":
            kontext = _ueberschrift_und_absatz(roh, m.start(), m.end(), skripte)
        if liste.kontext == "absatz_davor":
            kontext = _absatz_davor(roh, m.start(), m.end(), skripte)
        kontext = kontext if kontext is not None else datum_kontext
        if kontext is not None and liste.kontext in ("ueberschrift", "teaser", "ueberschrift_absatz", "absatz_davor", "absatz_vorher"):
            text, kopf_datum = titel_mit_ueberschrift(kontext, "" if liste.kontext == "absatz_davor" else text, linktext)
            datum = datum or kopf_datum
        pdf = bool(re.search(r"\.pdf$", urlsplit(url).path, re.I))
        titel = text or wb.titel_aus_dateiname(urlsplit(url).path.rsplit("/", 1)[-1]) or ""
        if liste.titel_aus_datei is not None:
            aus_datei = wb.titel_aus_dateiname(urlsplit(url).path.rsplit("/", 1)[-1]) or ""
            aus_datei = re.sub(liste.titel_aus_datei, "", aus_datei, flags=re.I).strip()
            if re.search(r"[^\W\d_]{3}", aus_datei):  # Welle 15 (Rust „…_02.04.2025.pdf“): nur ein Datum – Titel der Liste
                titel = aus_datei
        if liste.unterstrich:
            titel = re.sub(r"\s*_+\s*", " – ", titel).strip(" –")
        if liste.bindestrich:
            titel = h.norm(re.sub(r"(?<=\S)[-_]+(?=\S)", " ", titel)) or titel
        datum = datum or _datum_aus_titel(liste, titel)
        if liste.titel_vorspann and (v := re.match(liste.titel_vorspann, titel, re.I)) and titel[v.end():].strip():
            titel = titel[v.end():].strip()
            if re.fullmatch(r"[\"„“].*[\"“”]", titel):
                titel = titel[1:-1].strip()
        if liste.titel_nachspann and (v := re.search(liste.titel_nachspann, titel, re.I)) and titel[:v.start()].strip():
            titel = titel[:v.start()].strip()
        if BLAETTERN.match(titel or "") or re.search(r"/seite-\d+/?$", teile.path):  # auch das Symbol „vorherige Seite“ ohne Text
            continue
        if not titel or FORMULAR.search(titel) or (liste.nur_vergaben and not wb.VERGABE_EINTRAG.search(titel)):
            continue
        kopf = _klartext(kontext) if kontext is not None and liste.kontext == "ueberschrift_art" else ""
        if liste.ausschluss and re.search(liste.ausschluss, f"{titel} {linktext} {unquote(teile.path)} {kopf}", re.I):
            continue
        qid = quell_id(url, seiten_url)
        # NOLIS: erst ein Symbol-Link ohne Text („herunterladen/öffnen“), dann derselbe Link mit Titel; der mit Text gilt.
        # 09.12.2026 (Haiterbach): zwei Listenpunkte verweisen auf dieselbe Datei, der erste mit dem Linktext einer anderen Leistung
        # („…-Metallbau- u. Verglasungsarbeiten-Dachoberlicht“ → ``…-Geruestbauarbeiten-Bestandsgebaeude.pdf``); es gilt der
        # Linktext, der besser zum Dateinamen passt
        alt = ergebnis.get(qid)
        if (alt is None or (not alt.linktext and linktext)
                or (linktext and alt.linktext and titel != alt.titel
                    and _naehe_zum_dateinamen(titel, url) > _naehe_zum_dateinamen(alt.titel, url))):
            ergebnis[qid] = Listeneintrag(url, titel, linktext, fragment, None if host_kurz(seiten_url) in OHNE_DATUM | OHNE_TITELDATUM else datum, pdf, kontext, qid)
    return list(ergebnis.values())


# --- Adapter ------------------------------------------------------------------------------------


# Listen, die die Quelle entfernt hat: nicht mehr abrufen, Stelle und Liste bleiben aber stehen (Reparse der schon geladenen
# Einträge braucht sie, ``stelle_und_liste``). Befund 13.12.2026 (Nachtläufe 10.–12.12., live geprüft):
ENTFALLENE_LISTEN = frozenset({
    # VG Bodenheim: „Aktuelle Ausschreibungen“ antwortet HTTP 410 Gone; das Beschafferprofil führt nur noch „Vergabe von
    # Aufträgen“ und „Vergebene Aufträge“ (letztere weiter angebunden)
    "https://www.vg-bodenheim.de/rathaus/beschafferprofil/aktuelle-ausschreibungen/",
    # Mutlangen: neue Website (Pfade wie /Aktuelles/Oeffentliche-Bekanntmachungen), alte dvv-Seite HTTP 404, die Startseite
    # verweist auf keine Ausschreibungsseite mehr (letzter Eintrag dort 2023)
    "https://www.mutlangen.de/,Lde/Home/service+fuer+buerger/bauausschreibungen.html",
})


class KommunalLinksAdapter(h.ListenAdapter):
    """Je Familie gesetzt (``adapter_klasse``): ``kennung`` und ``familie``."""

    familie: Familie
    datei_endung = "zip"
    liste_sortiert = False  # Listen nach Redaktion bzw. Rubrik, nicht nach Veröffentlichung
    listen_waechter = True
    abschnitte_einzeln = True  # eine gescheiterte Vergabeseite hält die übrigen Stellen nicht auf

    def abschnitte(self) -> Iterable[str | None]:
        return [u for s in self.familie.stellen for l in s.listen if (u := f"{s.basis}{l.pfad}") not in ENTFALLENE_LISTEN]

    def seiten(self, abschnitt: str | None, modus: Modus, seit: date | None) -> Iterator[list[h.Eintrag]]:
        _, liste = stelle_und_liste(self.familie, abschnitt)
        antwort = h.ohne_hinweisseite(self.abrufer.get, abschnitt)
        h.antwort_pruefen(antwort, f"Vergabeseite {abschnitt}")
        h.wartung_pruefen(antwort, f"Vergabeseite {abschnitt}")
        gelesen = {abschnitt}
        while True:
            yield [h.Eintrag(schluessel=e.qid, veroeffentlicht_am=kd._berlin(e.datum),
                             daten={"titel": e.titel, "seite": abschnitt, "url": e.url, "pdf": e.pdf and not liste.titel_pdf, "ohne_detail": liste.zeilen or _gesperrt(liste, e.url),
                                    "li": e.fragment.decode("utf-8", "surrogateescape"),
                                    "kontext": e.kontext.decode("utf-8", "surrogateescape") if e.kontext is not None else None})
                   for e in eintraege_der_seite(antwort.content, abschnitt, liste)]
            weiter = folgeseite(antwort.content, str(antwort.url), liste)
            if weiter is None or weiter in gelesen or len(gelesen) >= FOLGESEITEN_HOECHSTENS:
                return
            gelesen.add(weiter)
            antwort = h.ohne_hinweisseite(self.abrufer.get, weiter)
            h.antwort_pruefen(antwort, f"Vergabeseite {weiter}")

    def fester_schluessel(self, schluessel: str) -> str:
        if schluessel.startswith("kreis-altenkirchen.de/") and (m := re.search(r"[?&]FID=([\d.]+)", schluessel)):
            return f"kreis-altenkirchen.de/*FID={m.group(1)}"
        return PARAMS_E.sub("/get/params_E*/", schluessel)

    def einzel_url(self, qid: str, version: int | None = None) -> str:
        stelle, pfad = zerlegen(self.familie, qid)
        if pfad.startswith("/@"):  # Datei auf fremdem Host (``Liste.datei_host``)
            return f"https://{pfad[2:]}"
        return f"{stelle.basis}{pfad}"

    def _abruf(self, url: str, referer: str | None = None):
        """GET mit Weiterleitungen von Hand: iKISS (Gardelegen, Ortenaukreis) leitet ``download.php`` auf Adressen mit
        unkodierten Umlauten (ISO-8859-1) weiter, an denen httpx scheitert; die Bytes der Zieladresse werden
        prozentkodiert übernommen. Jeder Schritt geht durch den Abrufer (robots.txt, Mindestabstand). ``referer``:
        ``Liste.referer`` (Kastellaun, 28.12.2026)."""
        kopf = {"headers": {"Referer": referer}} if referer else {}
        antwort = self.abrufer.get(url, follow_redirects=False, **kopf)
        for _ in range(5):
            if antwort.status_code not in (301, 302, 303, 307, 308):
                break
            ziel = next((v for k, v in antwort.headers.raw if k.lower() == b"location"), None)
            if not ziel:
                break
            antwort = self.abrufer.get(urljoin(str(antwort.url), quote(ziel, safe=b":/?&=%;#+,~-._!$'()*@[]")), follow_redirects=False, **kopf)
        return antwort

    def detail(self, eintrag: h.Eintrag) -> tuple[bytes, str, str]:
        d = eintrag.daten
        fragment = d["li"].encode("utf-8", "surrogateescape")
        seite, datei = None, None
        if not d["pdf"] and not d.get("ohne_detail") and not BILD.search(urlsplit(d["url"]).path):  # ``Liste.zeilen``: die Tabellenzeile ist die Bekanntmachung
            lst = stelle_und_liste(self.familie, d["seite"])[1]
            antwort = h.ohne_hinweisseite(lambda u: self._abruf(u, d["seite"] if lst.referer else None), d["url"])
            if antwort.status_code in (404, 410):
                if not lst.tote_links_aus_liste:
                    raise LookupError(f"{eintrag.schluessel}: HTTP {antwort.status_code}, nicht (mehr) veröffentlicht")
                # ``Liste.tote_links_aus_liste``: der Listeneintrag allein ist die Bekanntmachung
                kontext = d["kontext"].encode("utf-8", "surrogateescape") if d.get("kontext") is not None else None
                return buendel(d["seite"], fragment, None, None, kontext), d["url"], eintrag.quell_id
            h.antwort_pruefen(antwort, f"Detailseite {eintrag.schluessel}")
            if begleit.ist_pdf(antwort.content) and not (lst.pdf_auftraggeber or lst.titel_pdf):
                datei = str(antwort.url)  # IONAS: das Dokument ist die Datei selbst
            else:
                seite = antwort.content
        kontext = d["kontext"].encode("utf-8", "surrogateescape") if d.get("kontext") is not None else None
        return buendel(d["seite"], fragment, seite, datei, kontext), d["url"], eintrag.quell_id

    def einzel_laden(self, qid: str, version: int | None = None) -> tuple[bytes, str]:
        stelle, _ = zerlegen(self.familie, qid)
        for liste in stelle.listen:
            for seite in self.seiten(f"{stelle.basis}{liste.pfad}", "full", None):
                for e in seite:
                    if e.schluessel == qid or (self.fester_schluessel(qid) != qid and self.fester_schluessel(e.schluessel) == self.fester_schluessel(qid)):
                        inhalt, url, _ = self.detail(e)
                        return inhalt, url
        raise LookupError(f"{qid}: auf den Vergabeseiten von {stelle.name} nicht (mehr) gelistet")

    def begleitdateien(self, inhalt: bytes, qid: str) -> list[bytes]:
        pdfs = []
        referer = None
        if (links := pdf_links(self.familie, inhalt)):
            seiten_url = entbuendeln(inhalt, self.familie.kennung)[0]
            referer = seiten_url if stelle_und_liste(self.familie, seiten_url)[1].referer else None
        for url in links:
            antwort = self._abruf(url, referer)
            if antwort.status_code in (404, 410):
                # Welle 12 (iKISS Plön): ``download.php`` antwortet unserem User-Agent mit HTTP 404, die Bekanntmachung steht
                # auf der Detailseite; die Datei ist für uns nicht verfügbar, kein Fehler
                continue
            h.antwort_pruefen(antwort, f"Bekanntmachungs-PDF {qid}")
            if not begleit.ist_pdf(antwort.content):
                raise RuntimeError(f"Bekanntmachungs-PDF {qid}: kein PDF ({antwort.headers.get('content-type')})")
            pdfs.append(antwort.content)
        return pdfs

    def gesamtzahl(self) -> tuple[int, str, int]:
        schluessel = {e.schluessel for url in self.abschnitte() for seite in self.seiten(url, "full", None) for e in seite}
        return len(schluessel), f"Einträge der {len(list(self.abschnitte()))} Vergabeseiten von {len(self.familie.stellen)} Stellen", 0

    @classmethod
    def parse(cls, rohdaten: bytes, abgerufen_am: datetime, quell_url: str, **kwargs) -> Bekanntmachung:
        return bekanntmachung_aus_zip(cls.familie, rohdaten, abgerufen_am, kwargs.get("veroeffentlicht_am"))


def _gesperrt(liste: Liste, url: str) -> bool:
    """``Liste.gesperrt``: die Datei des Eintrags antwortet unserem User-Agent nicht (Sperre) – nur Listenangaben."""
    if not liste.gesperrt:
        return False
    teile = urlsplit(url)
    return bool(re.search(liste.gesperrt, unquote(teile.path) + (f"?{teile.query}" if teile.query else ""), re.I))


def stelle_und_liste(familie: Familie, seiten_url: str) -> tuple[Stelle, Liste]:
    teile = urlsplit(seiten_url)
    pfad = teile.path + (f"?{teile.query}" if teile.query else "")  # Verwaltungsportal: ``/texte/seite.php?id=…``
    for stelle in familie.stellen:
        if stelle.host == host_kurz(seiten_url):
            for liste in stelle.listen:
                if liste.pfad == pfad or unquote(liste.pfad) == unquote(pfad):
                    return stelle, liste
    raise ValueError(f"{familie.kennung}: {seiten_url} ist keine angebundene Vergabeseite")


def zerlegen(familie: Familie, qid: str) -> tuple[Stelle, str]:
    host, _, pfad = qid.partition("/")
    stelle = next((s for s in familie.stellen if s.host == host), None)
    if stelle is None or not pfad:
        raise LookupError(f"{qid}: keine Quell-ID von {familie.kennung} (<host>/<Pfad>)")
    return stelle, "/" + pfad


# --- Detailseite und Parser ---------------------------------------------------------------------


class InhaltsbereichWarnung(UserWarning):
    """Keine der Angaben zum Inhaltsbereich traf, der Volltext kommt aus der ganzen Seite (Volltext-Stichprobe 08.12.2026)."""


_BEDIENTEILE = (".//script | .//style | .//noscript | .//nav | .//*[contains(@class,'SP-Path')]"
                " | .//article[contains(@class,'newsticker-position')]"
                # Volltext-Stichprobe 10.12.2026: Brotkrumen als Liste im Inhaltsbereich (Neunkirchen-Seelscheid „Rathaus & Service |
                # Bekanntmachungen | Vergaben | Detail“)
                " | .//ol[contains(@class,'breadcrumb')] | .//ul[contains(@class,'breadcrumb')]"
                # „Weitere Meldungen“ der Verwaltungsportal-Seiten (Claußnitz): Anrisse anderer Vergaben mit fremden Auftragnehmern
                " | .//*[contains(@id,'-more-entries')]")
# Volltext-Stichprobe 08.12.2026: fiel eine Detailseite auf ``//body`` zurück, standen Menü, Kopf, Fuß und Cookie-Hinweis im
# Volltext (Max-Planck-Gesellschaft 134 von 134 Einträgen, im Mittel 40 % Seitenreste). Auf der ganzen Seite fallen diese Teile weg.
_SEITENRAHMEN = (" | .//header[not(ancestor::article or ancestor::main)] | .//footer[not(ancestor::article or ancestor::main)]"
                 " | .//aside[not(ancestor::article or ancestor::main)] | .//*[@role='navigation' or @role='banner' or @role='contentinfo' or @role='search']"
                 " | .//*[contains(translate(@class,'COKIE','cokie'),'cookie') or contains(translate(@id,'COKIE','cokie'),'cookie')"
                 " or contains(@class,'tracking-box')]"  # iKISS-Cookiehinweis (Drolshagen)
                 " | .//*[contains(translate(@class,'SKIP','skip'),'skip') or contains(translate(@class,'BREADCRUMB','breadcrumb'),'breadcrumb')"
                 " or contains(translate(@id,'BREADCRUMB','breadcrumb'),'breadcrumb')]"
                 # Volltext-Stichprobe 10.12.2026: Bildschirmleser-Texte („Toggle navigation“, Rostock), Sprungmarken und Untermenü
                 # (iKISS Drolshagen „Untermenu“), Seitenleiste mit Kontaktkasten (WFB Bremen, rückwärts geschriebene E-Mail),
                 # Fußzeile mit „Seite zurück / nach oben / Seite drucken“
                 " | .//*[contains(@class,'sr-only') or contains(@class,'visually-hidden') or contains(@class,'screen-reader')"
                 " or contains(@class,'sprungziel') or contains(@class,'submenu') or contains(@class,'seitennavigation')"
                 " or contains(@class,'fusszeile') or contains(@class,'sidebar')]")
GANZE_SEITE = ("//body", "/html", "/")
# Volltext-Stichprobe 10.12.2026: trifft keine Angabe der Familie, stehen diese üblichen Inhaltsbereiche vor dem Rückfall auf die
# ganze Seite (WFB Bremen ``div role=main``, BGHM ``div.news-single``, iKISS Drolshagen ``div.mitteilungen_detail``). Ein Bereich
# zählt nur, wenn er den Titel der Meldung enthält; er wird wie die ganze Seite bereinigt (Brotkrumen, Seitenleiste, Fußzeile).
ALLGEMEINE_INHALTE = (
    "//*[@role='main']",
    "//*[@id='content' or @id='inhalt' or @id='main' or @id='maincontent' or @id='main-content' or @id='content-main' or @id='hauptinhalt']",
    "//div[contains(@class,'news-single') or contains(@class,'news-detail') or contains(@class,'mitteilungen_detail')"
    " or contains(@class,'tiny-mce') or contains(@class,'article-detail')]",
    "//article",
    "//*[contains(concat(' ',normalize-space(@class),' '),' content-main ') or contains(concat(' ',normalize-space(@class),' '),' main-content ')"
    " or contains(@class,'inhalt_ganzseitig') or contains(concat(' ',normalize-space(@class),' '),' inhalt ')"
    " or contains(concat(' ',normalize-space(@class),' '),' content ')]",
)
_WORT = re.compile(r"[0-9A-Za-zÄÖÜäöüß]{4,}")


def bereinigt(bereich, ganze_seite: bool = False):
    """Kopie des Inhaltsbereichs ohne Skripte und Navigation; als ganze Seite auch ohne Kopf, Fuß, Randspalte und Cookie-Hinweis."""
    kopie = deepcopy(bereich)
    for weg in kopie.xpath(_BEDIENTEILE + (_SEITENRAHMEN if ganze_seite else "")):
        if weg.getparent() is not None:
            weg.drop_tree()
    return kopie


def _mit_titel(bereich, titel: str | None) -> bool:
    """Enthält der Bereich (ohne Bedienteile) mindestens die Hälfte der Wörter des Titels? Ohne verwertbaren Titel: ja."""
    woerter = {w.lower() for w in _WORT.findall(titel or "")}
    if len(woerter) < 2:
        return True
    text = " ".join(bereich.itertext()).lower()
    return sum(w in text for w in woerter) * 2 >= len(woerter)


def _inhalt(familie: Familie, doc, adresse: str | None = None, warnen: bool = True, titel: str | None = None, allgemein: bool = True):
    """Inhaltsbereich der Detailseite: die Angaben der Familie; vor dem Rückfall auf die ganze Seite (``allgemein``, nur mit
    bekanntem Titel) die üblichen Bereiche aus ``ALLGEMEINE_INHALTE``, sofern sie den Titel enthalten."""
    for xpath in familie.inhalt:
        ganze_seite = xpath in GANZE_SEITE
        if ganze_seite and allgemein and titel:
            for kandidat in ALLGEMEINE_INHALTE:
                for bereich in doc.xpath(kandidat):
                    sauber = bereinigt(bereich, True)
                    if _mit_titel(sauber, titel) and h.zeilen(sauber):
                        return sauber
        bereich = h.erstes(doc, xpath)
        if bereich is not None:
            if ganze_seite and warnen:
                warnings.warn(f"{familie.kennung}: Inhaltsbereich nicht gefunden, Text aus der ganzen Seite ohne Kopf, Fuß und Menü"
                              f"{f' ({adresse})' if adresse else ''}", InhaltsbereichWarnung, stacklevel=2)
            return bereinigt(bereich, ganze_seite)
    raise ValueError(f"{familie.kennung}: kein Inhaltsbereich auf der Detailseite")


def pdf_links(familie: Familie, rohdaten: bytes) -> list[str]:
    seiten_url, fragment, seite, datei = entbuendeln(rohdaten, familie.kennung)
    if datei:
        return [datei]
    stelle, liste = stelle_und_liste(familie, seiten_url)
    eintraege = eintraege_der_seite(fragment, seiten_url, liste)
    if eintraege and _gesperrt(liste, eintraege[0].url):  # HTTP 404 für unseren User-Agent: nicht abrufen
        return []
    if eintraege and eintraege[0].pdf:
        return [eintraege[0].url]
    if seite is None or not eintraege or not ist_html(seite):
        return []
    # die Warnung kommt beim Lesen der Bekanntmachung; Dateilinks wie bisher aus der ganzen Seite, wenn kein Bereich der Familie trifft
    bereich = _inhalt(familie, h.dokument(seite), warnen=False, allgemein=False)
    links = []
    for a in bereich.xpath(".//a/@href"):
        wert = parse_qs(urlsplit(a).query).get(familie.datei_parameter, [""])[0] if familie.datei_parameter else ""
        if wert.lower().endswith(".pdf"):
            links.append(urljoin(eintraege[0].url, "/" + quote(wert.lstrip("/"), safe="/")))
        elif re.search(r"\.pdf(?:$|\?)", a, re.I) or (familie.datei_links and re.search(familie.datei_links, a)):
            links.append(urljoin(eintraege[0].url, a))
    # Welle 54 (IONAS Seehausen, Baumholder): das Download-Widget ``<filterable-downloads :initial-download-items="[…]">`` nennt
    # seine Dateien nur im JSON des Attributs (``downloadHref``), nicht als Links
    from lxml import html as lxml_html

    for m in re.finditer(r'downloadHref(?:&quot;|")\s*:\s*(?:&quot;|")(.+?)(?:&quot;|")', lxml_html.tostring(bereich, encoding="unicode")):
        wert = html_modul.unescape(m.group(1)).replace("\\/", "/")
        if re.search(r"\.pdf(?:$|\?)", wert, re.I):
            links.append(urljoin(eintraege[0].url, wert))
    return list(dict.fromkeys(l for l in links if host_kurz(l) in (host_kurz(eintraege[0].url), liste.detail_datei_host)))


def _art(liste: Liste, e: Listeneintrag, text: str) -> str:
    if kc.ex_post_beleg(e.titel, text):  # 24.11.2026: das Dokument selbst vor Liste und Rubrik
        return "vergabebekanntmachung"
    if liste.art:
        return liste.art
    kopf = _klartext(e.kontext) if e.kontext is not None and liste.kontext == "ueberschrift_art" else ""
    for muster, art in liste.art_muster:
        if re.search(muster, f"{unquote(e.url)} {e.titel} {kopf}", re.I):
            return art
    for muster, art in liste.art_text:
        if re.search(muster, text, re.I):
            return art
    # Welle 11 (Kühlungsborn „Bekanntmachung: Auftragserteilung gem. § 20 Abs. 4 VOB/A …“): der Titel nennt die Erteilung
    # des Auftrags; der zitierte Paragraf (hier fälschlich der für beabsichtigte Vergaben) entscheidet nicht
    if AUFTRAG_ERTEILT.search(e.titel) or AUFTRAG_ERTEILT_TEXT.search(text[:800]):  # Kölleda: „… über die Erteilung eines Auftrages:“
        return "vergabebekanntmachung"
    return kc.bekanntmachungsart(e.titel, text, e.url, "auftragsbekanntmachung")


def _aus_zeile(familie: Familie, stelle: Stelle, liste: Liste, rohdaten: bytes, seiten_url: str, zeile: bytes,
               abgerufen_am: datetime, veroeffentlicht_am: datetime | None) -> Bekanntmachung:
    """``Liste.zeilen``: die Tabellenzeile ist die Bekanntmachung (Erfurt „Vergebene Aufträge“)."""
    kopf = kontext_aus(rohdaten) or b""
    werte = _mit_kennung(zeilenwerte(kopf, zeile), zeile, liste)
    if werte is None:
        raise ValueError(f"{familie.kennung}: Tabellenzeile ohne Vergabe ({seiten_url})")
    anker = _zeilen_anker(werte)
    url = f"{seiten_url.split('#', 1)[0]}#{anker}"
    ueberschrift = werte.get("ueberschrift")
    text = "\n".join(z for z in (ueberschrift, werte["spalten"]) if z)
    if werte.get("unternehmen") and not re.search(r"beauftragte[ns]?\s+Unternehmen", werte["spalten"], re.I):
        text += f"\nBeauftragtes Unternehmen: {werte['unternehmen']}"
    titel = werte["titel"]
    e = Listeneintrag(url, titel, "", zeile, h.datum_de(werte.get("datum")), False, kopf, f"{quell_id(seiten_url.split('#', 1)[0])}#{anker}")
    art = _art(liste, e, text)
    ref = werte.get("referenz")
    ordnung = next((o for muster, o in liste.ordnung_muster if ref and re.search(muster, ref)), None) or h.vergabeordnung(ueberschrift, text)
    verfahren = werte.get("verfahren") or wb._verfahren(ueberschrift)
    return h.bekanntmachung(
        rohdaten,
        quelle=familie.kennung,
        quell_id=e.qid,
        quell_url=url,
        abgerufen_am=abgerufen_am,
        bekanntmachungsart=art,
        titel=titel,
        auftraggeber_name=stelle.name,
        referenznummer=ref,
        verfahrensart=verfahren,
        verfahrensart_eforms=h.verfahrensart_eforms(verfahren),
        vergabeordnung=ordnung,
        auftragsart=wb._auftragsart(ordnung, titel),
        ausfuehrungsorte=[werte["ort"]] if werte.get("ort") else [],
        veroeffentlicht_am=kd._berlin(e.datum) or veroeffentlicht_am,
        volltext=text,
        volltext_quelle="seite",
        bundesland=stelle.land,
        land="DE",
    )


def bekanntmachung_aus_zip(familie: Familie, rohdaten: bytes, abgerufen_am: datetime, veroeffentlicht_am: datetime | None = None) -> Bekanntmachung:
    seiten_url, fragment, seite, datei = entbuendeln(rohdaten, familie.kennung)
    stelle, liste = stelle_und_liste(familie, seiten_url)
    if liste.zeilen:
        return _aus_zeile(familie, stelle, liste, rohdaten, seiten_url, fragment, abgerufen_am, veroeffentlicht_am)
    eintraege = eintraege_der_seite(fragment, seiten_url, liste)
    if not eintraege:
        raise ValueError(f"{familie.kennung}: Listeneintrag ohne Vergabe ({seiten_url})")
    e = eintraege[0]
    titel, linktext = e.titel, e.linktext
    kontext = kontext_aus(rohdaten)
    e.kontext = e.kontext or kontext
    if kontext is not None and liste.kontext != "ueberschrift_art":  # Überschrift vor dem Link (Goldberg-Mildenitz, Lahn-Dill-Kreis)
        titel, kopf_datum = titel_mit_ueberschrift(kontext, "" if liste.kontext == "absatz_davor" else titel, linktext)
        kopf_datum = kopf_datum or _datum_aus_titel(liste, titel)
        # Welle 18 (Malsch, Bräunlingen, Obersulm): Vorspann und Nachlauf wie beim Lesen der Liste nach dem Zusammensetzen
        if liste.titel_vorspann and (v := re.match(liste.titel_vorspann, titel, re.I)) and titel[v.end():].strip():
            titel = titel[v.end():].strip()
        if liste.titel_nachspann and (v := re.search(liste.titel_nachspann, titel, re.I)) and titel[:v.start()].strip():
            titel = titel[:v.start()].strip()
        e.datum = e.datum or (None if stelle.host in OHNE_TITELDATUM else kopf_datum)
        e.titel = titel  # die Art-Regeln sehen denselben Titel wie beim Lesen der Liste (Artland „§ 20 Abs. 3“)
    zeilen: list[str] = [z for z in (titel, linktext) if z]
    intro = None
    tag = None
    ted = None
    pdf_name = pdf_html = None  # ``Liste.pdf_auftraggeber``
    aus_pdf = False  # ``Liste.pdf_auftraggeber`` bzw. ``Liste.titel_pdf``: der Volltext ist der Text des PDFs
    if seite is not None and not ist_html(seite):
        # Der Link zeigt direkt auf ein Dokument (NOLIS Neuenkirchen: DOCX): Titel aus der Liste, Text aus dem Dokument
        if (liste.pdf_auftraggeber or liste.titel_pdf) and begleit.ist_pdf(seite):
            from ausschreibungen.importer.text import pdf_inhalt

            aus_pdf = True
            pdf_text, pdf_html = pdf_inhalt(seite)
            pdf_zeilen = [z for z in (h.norm(z) for z in pdf_text.split("\n")) if z]
            if liste.pdf_auftraggeber:
                if not (m := re.search(liste.pdf_auftraggeber, pdf_text)):
                    raise ValueError(f"{familie.kennung}: kein Auftraggeber im PDF ({e.url})")
                pdf_name = h.norm(m.group(1))
                if pdf_zeilen and (d := re.match(r"Bekanntmachung\s+(\d{1,2}\.\d{1,2}\.\d{4})$", pdf_zeilen[0])):
                    e.datum = h.datum_de(d.group(1))
            if liste.titel_pdf and (m := re.search(liste.titel_pdf, pdf_text, re.S)):
                titel = h.norm(m.group(1).replace("\n", " ")) or titel
            zeilen = [titel, *pdf_zeilen]
        else:
            zeilen += word_zeilen(seite) or []
        seite = None
    if seite is not None:
        doc = h.dokument(seite)
        bereich = (h.erstes(doc, liste.inhalt) if liste.inhalt else None)
        bereich = _inhalt(familie, doc, seiten_url, titel=titel) if bereich is None else bereinigt(bereich)
        zeilen = h.ohne_bedienraender([z for z in (h.norm(z) for z in h.zeilen(bereich)) if z])
        # Welle 18, Rest: eine Liste mit eigener Titelquelle (XPath) nimmt den Titel auch in Familien mit Titel aus der Liste
        # von der Detailseite (Nenndorf, Salem: Listeneinträge ohne Linktext)
        if liste.titel_quelle != "liste" and (not familie.titel_aus_liste or liste.titel_quelle):
            quelle = liste.titel_quelle or familie.titel
            teile = [h.text(h.erstes(doc, x)) for x in (quelle if isinstance(quelle, tuple) else (quelle,))]
            titel = " – ".join(dict.fromkeys(t for t in teile if t)) or titel  # Welle 55 (Ostfildern): Unterzeile = Überschrift nur einmal
            # 29.11.2026 (NOLIS Wedemark, Wangerooge, Ohrdruf): <h1> ist der Name der Website bzw. der Kommune, der Titel der
            # Meldung steht in der Liste
            # Welle 39 (Demmin-Land): der Link zur Datei heißt teils nur „Bekanntmachung“
            if (h.norm(titel) or "").lower() in (stelle.name.lower(), "bekanntmachung"):
                titel = e.titel
        intro = h.text(h.erstes(bereich, ".//*[contains(@class,'SP-Intro')]"))
        zeit = h.erstes(bereich, ".//footer//time/@datetime") or h.erstes(doc, "//*[@id='SP-Content__footer']//time/@datetime")
        tag = h.iso_zeitpunkt(zeit)
        ted = next((m.group(1) for a in bereich.xpath(".//a/@href") if (m := wb.TED_LINK.search(a))), None)
        if tag is None and e.datum is None:
            v = VEROEFFENTLICHT.search(" ".join(zeilen[:12])) or PRESSEMITTEILUNG.search(" ".join(zeilen))
            e.datum = h.datum_de(v.group(1)) if v else None
    text = "\n".join(zeilen)
    if seite is not None and liste.titel_text and (m := re.search(liste.titel_text, text, re.S)):
        titel = h.norm(m.group(1).replace("\n", " ")) or titel
    if liste.datum_detail and (d := re.search(liste.datum_detail, re.sub(r"[\u200b\u2060]", "", text), re.S)):
        e.datum = h.datum_de(d.group(1)) or datum_lang(d.group(1))  # 03.12.2026 Amt Züssow „23. November 2026“
    # Braunschweig: Linktext = Verfahrensart („Offenes Verfahren“), Gegenstand im Rest des Eintrags
    if seite is None and linktext and titel.startswith(linktext) and wb._verfahren(linktext):
        titel = titel[len(linktext):].strip(" -–:,") or titel
    # Wetzlar: Datum vor der Überschrift; Braunschweig: „…, Submission: 17.11.2026“ am Ende, teils nur die Frist
    titel = h.norm(re.sub(r"[-]", " ", titel)) or titel  # Icon-Schrift (Welle 15, Dänischenhagen)
    titel = DATUM_VORN.sub("", titel).strip()
    titel = re.sub(r",?\s*Submission\s*:.*$", "", titel, flags=re.I).strip() or titel
    if re.match(r"^(?:Angebotsfrist|Submission|Frist)\b", titel, re.I):
        titel = wb.titel_aus_dateiname(unquote(urlsplit(e.url).path).rsplit("/", 1)[-1]) or titel
    art = _art(liste, e, text)
    if seite is not None and familie.kennung == "kommunal-nolis":
        from ausschreibungen.importer.titel import gegenstand_aus_zeilen  # erst hier: der Importer lädt dieses Modul

        # 01.12.2026 (Wedemark): der Titel nennt nur die Verfahrensart, der Gegenstand steht darunter
        titel = gegenstand_aus_zeilen(titel, zeilen) or titel
    verfahren = wb._verfahren(intro, linktext) or wb._verfahren(text[:1500])
    ordnung = h.vergabeordnung(intro, linktext, titel) or h.vergabeordnung(text[:1500]) or h.vergabeordnung(unquote(urlsplit(e.url).path))
    name, adresse = wb._auftraggeber(zeilen)
    name = re.sub(r"^Name\s*:\s*", "", name) if name else name  # Welle 42 (Lübeck, Kreis Plön): „Name: Hansestadt Lübeck …“
    if liste.auftraggeber_titel and (m := re.search(liste.auftraggeber_titel, titel)):
        name = m.group(1).strip()  # die Gemeinde im Titel geht der Anschrift des Amts auf der Seite vor
    name = pdf_name or name
    # 20.12.2026 (SWG Schweinfurt): „Stadt Schweinfurt vertr. d.d. SWG“ – Auftraggeberin ist die Vertretene; der Volltext nennt beide
    name = re.sub(r"\s+vertr\.\s*d\.\s*d\.\s*SWG\s*$", "", name) if name else name
    if not name and familie.auftraggeber_aus_text:
        m = AUSSCHREIBENDE.search(text)
        name = m.group(1).strip() if m else None
    ref = None
    for a in (h.dokument(seite).xpath("//a/@href") if seite is not None else []):
        m = DAB.search(a)
        if m:
            ref = m.group(1)
            break
    if not ref and intro:
        m = re.search(r"\b([A-Z]{1,4}-[A-Z]{2,5}-[A-Z]{1,4}-\d{4}-\d{2,5})\b", intro)
        ref = m.group(1) if m else None
    if not ref:
        m = wb.NUMMER_TEXT.search(text)
        ref = m.group(1).rstrip(".") if m else None
    ausschreibung = art == "auftragsbekanntmachung"
    frist = kc._frist(text, r"Ablauf der Angebotsfrist|Angebotsfrist|Eingang der Angebote|Submission|Einreichungsfrist") if ausschreibung else None
    return h.bekanntmachung(
        rohdaten,
        quelle=familie.kennung,
        quell_id=e.qid,
        quell_url=e.url,
        abgerufen_am=abgerufen_am,
        bekanntmachungsart=art,
        titel=titel,
        auftraggeber_name=name or stelle.name,
        auftraggeber=adresse,
        referenznummer=ref,
        verfahrensart=verfahren,
        verfahrensart_eforms=h.verfahrensart_eforms(verfahren),
        vergabeordnung=ordnung,
        auftragsart=wb._auftragsart(ordnung, titel, text[:800]),
        angebotsfrist=frist,
        ted_nummer=ted,
        eu=True if ted or re.search(r"europaweit|VOB/A-EU|\bEU\b", f"{unquote(e.url)} {intro or ''}", re.I) else None,
        veroeffentlicht_am=None if stelle.host in OHNE_DATUM else (tag.astimezone(h.BERLIN) if tag else None) or kd._berlin(e.datum)
        or (None if stelle.host in OHNE_TITELDATUM else veroeffentlicht_am),  # der Ordnertag trug bisher das Datum aus dem Titel
        volltext=text or None,
        volltext_quelle="pdf" if aus_pdf else "seite",
        volltext_html=pdf_html,
        bundesland=stelle.land,
        land="DE",
    )


# --- Familien -----------------------------------------------------------------------------------

IES = Familie(
    kennung="kommunal-ies",
    stellen=(
        # Bottrop (16 Detailseiten) nicht angebunden: ab dem zweiten Abruf antwortet /vergaben mit einer verschleierten
        # JavaScript-Prüfung (Bot-Abwehr, 16.11.2026) – keine Umgehung
        Stelle("wetzlar.de", "Stadt Wetzlar", "HE", (Liste("/rathaus/aktuelles/Ausschreibungen/ausschreibungen.php", r"^/rathaus/aktuelles/Ausschreibungen/ausschreibungen/.+\.php$"),)),
        Stelle("salzgitter.de", "Stadt Salzgitter", "NI", (Liste("/rathaus/fachdienste/vergabe/ausschreibungen", r"^/rathaus/downloads/ausschreibungen/.+\.pdf$",
                                                                 art_muster=((r"beabsichtigt", "vorinformation"),)),)),
        Stelle("delmenhorst.de", "Stadt Delmenhorst", "NI", (Liste("/aktuelles/auftragsvergaben/index.php", r"^/medien/bindata/aktuelles/auftragsvergaben/.+\.pdf$",
                                                                   art_muster=((r"-EPT-", "vergabebekanntmachung"), (r"-EAT-", "vorinformation"))),)),
        Stelle("braunschweig.de", "Stadt Braunschweig", "NI", (
            Liste("/politik_verwaltung/bekanntmachungen/ausschreibungen/vob.php", r"^/politik_verwaltung/bekanntmachungen/ausschreibungen/.+\.pdf$", "auftragsbekanntmachung"),
            Liste("/politik_verwaltung/bekanntmachungen/ausschreibungen/vol.php", r"^/politik_verwaltung/bekanntmachungen/ausschreibungen/.+\.pdf$", "auftragsbekanntmachung"),
        )),
    ),
    # neuere Vorlage (Salzgitter, Braunschweig) #SP-Main__inner, ältere (Wetzlar, Delmenhorst) #SP-content
    inhalt=("//*[@id='SP-Main__inner']", "//*[@id='SP-content']", "//main"),
    titel="//h1[contains(@class,'SP-Headline--article')] | //*[@id='SP-content']//h1 | //main//h1",
)

IONAS = Familie(
    kennung="kommunal-ionas",
    stellen=(
        Stelle("hassloch.de", "Gemeinde Haßloch", "RP", (Liste("/gv_hassloch/Rathaus/Ausschreibungen%20und%20Vergaben/",
                                                              r"^/gv_hassloch/Rathaus/Ausschreibungen und Vergaben/[^/]+(?:/|\.pdf)$"),)),
        Stelle("dahner-felsenland.net", "Verbandsgemeinde Dahner Felsenland", "RP", (Liste("/vg_dahner_felsenland/Verwaltung/Ausschreibungen/",
                                                                                         r"^/vg_dahner_felsenland/Verwaltung/Ausschreibungen/[^/]+\.pdf$", "auftragsbekanntmachung"),)),
        # Welle 12 (17.11.2026): weitere IONAS-Stellen aus dem Vorlagen-Abgleich (Pfade ``/:res/``, ``/:webjars/``; der
        # Kommunal-Scan kannte keinen Generator). Nachrichtenlisten mit Detailseiten bzw. Dokumentlisten.
        Stelle("lengerich-emsland.de", "Samtgemeinde Lengerich", "NI", (Liste("/buergerservice-politik/veroeffentlichungen/ausschreibungen/",
                                                                           r"^/buergerservice-politik/veroeffentlichungen/ausschreibungen/[^/]+/$"),)),
        Stelle("bad-kreuznach.de", "Stadt Bad Kreuznach", "RP", (Liste("/buergerservice/wirtschaft-bauen-wohnen/ausschreibungen-und-auftragsvergabe/",
                                                                      r"^/buergerservice/wirtschaft-bauen-wohnen/ausschreibungen-und-auftragsvergabe/[^{]+$",
                                                                      # 02.12.2026: „auftragsvergabe“ steht in jeder Adresse; die Vergaben
                                                                      # sind Dateien, die Ausschreibungen Unterseiten
                                                                      art_muster=((r"^\S+\.pdf\s", "vergabebekanntmachung"), (r".", "auftragsbekanntmachung")),
                                                                      ausschluss=r"Informationen zur elektronischen Vergabe"),)),
        Stelle("parchim.de", "Stadt Parchim", "MV", (Liste("/de/politik-verwaltung/ausschreibungen-und-vergaben/",
                                                          r"^/de/(?:bekanntmachungen/\d{4}|politik-verwaltung/ausschreibungen-und-vergaben)/[^/]+\.pdf$",
                                                          ausschluss=r"^Nationale Klimaschutzinitiative"),)),
        Stelle("trier-land.de", "Verbandsgemeinde Trier-Land", "RP", (Liste("/bauen-wirtschaft/ausschreibungen-vergaben/",
                                                                           r"^/bauen-wirtschaft/ausschreibungen-vergaben/[^/{]+\.pdf$"),)),
        Stelle("bad-marienberg.de", "Verbandsgemeinde Bad Marienberg (Westerwald)", "RP", (Liste("/verbandsgemeinde-gemeinden/veroeffentlichungen/ausschreibungen/",
                                                                                                 r"^/verbandsgemeinde-gemeinden/veroeffentlichungen/ausschreibungen/[^/{]+$",
                                                                                                 ausschluss=r"^Hinweise\b|^Wertgrenzen\b"),)),
        Stelle("ingelheim.de", "Stadt Ingelheim am Rhein", "RP", (Liste("/rathaus-politik/stadtverwaltung/ausschreibungen/",
                                                                       r"^/rathaus-politik/stadtverwaltung/ausschreibungen/[^/]+/$"),)),
    ),
    inhalt=("//div[contains(@class,'document-teaser')]//div[contains(@class,'teaser-text')]", "//main"),
    titel="//div[contains(@class,'teaser-headline')]//span[@class='title-text']",
)

# contentXXL (Niedersachsen): Dokumentlisten (div.Document) mit Links ``DownloadCount.aspx?raid=…&docid=…&rn=…``
# bzw. ``ResourceImage.aspx?raid=…``; ResourceImage leitet auf das PDF unter /PortalData/ weiter. Nicht angebunden:
# Schneverdingen, Munster, Bleckede (Text bzw. einzelne Anlagen), Landkreis Uelzen (404), Altmarkkreis Salzwedel (ein
# Artikel, Detailseiten mit wechselndem __VIEWSTATE), Kaufbeuren (404).
_CXXL = r"^/(?:ResourceImage|DownloadCount)\.aspx\?(?:.*&)?raid=\d+"
CONTENTXXL = Familie(
    kennung="kommunal-contentxxl",
    stellen=(
        Stelle("gellersen.de", "Samtgemeinde Gellersen", "NI", (Liste(
            "/home/bauen-umwelt/planen-und-bauen/ex-post-transparenz.aspx", _CXXL, "vergabebekanntmachung",
            id_parameter="raid", datei_pfad="/ResourceImage.aspx?raid={id}", nur_vergaben=True),)),
        Stelle("samtgemeinde-aue.de", "Samtgemeinde Aue", "NI", (Liste(
            "/home/ihre-samtgemeinde/aktuelles/ausschreibungen.aspx", _CXXL,
            art_muster=((r"beabsichtigt", "vorinformation"), (r"vergebene|ex.?post|§\s*20\s*(?:Abs\.\s*)?\(?3", "vergabebekanntmachung")),
            id_parameter="raid", datei_pfad="/ResourceImage.aspx?raid={id}", nur_vergaben=True),)),
    ),
    inhalt=("//*[contains(@class,'DetailView')]", "//main", "//body"),
    titel="//*[contains(@class,'DetailView-title')]",
)

# --- Welle 11 (17.11.2026): Kandidaten aus Kommunal-Scan (Klasse A nach CMS) und Nachlese --------------------------

_WP_PDF = r"^/wp-content/uploads/(?:\d{4}/\d{2}/)?[^/]+\.pdf$"
# WordPress (auch mit Elementor/Avada): Vergabeseiten als PDF-Linklisten. Nicht angebunden: Ebsdorfergrund (ein PDF mit
# Linktext „Weitere Informationen“), Gewerbepark Breisgau und Salzhemmendorf (Fließtext ohne PDF-Liste), Samtgemeinde
# Brome (Tabelle im Text, letzter Eintrag 2025).
WORDPRESS = Familie(
    kennung="kommunal-wordpress",
    stellen=(
        Stelle("bad-breisig.de", "Verbandsgemeinde Bad Breisig", "RP", (Liste("/verwaltung/aktuelles/offentliche-ausschreibungen/", _WP_PDF),)),
        # 25.11.2026: nicht mehr fest „Auftragsbekanntmachung“ – die Liste führt auch die Informationen nach Zuschlag
        # (Dateinamen „Info20…“, „Info-20-3-…“, „Info30…“, „…nach-Submission“) und Ankündigungen nach § 20 Abs. 4 VOB/A
        Stelle("rastede.de", "Gemeinde Rastede", "NI", (Liste("/verwaltung/ausschreibungen/", _WP_PDF, kontext="p", art_muster=(
            (r"(?:Info|/§)-?\s?(?:20|30)(?!-4)|nach-?Subm|Ergebnis", "vergabebekanntmachung"),
            (r"§\s?20-4|vor-Submission|beabsichtigt", "vorinformation"))),)),
        Stelle("amt-goldberg-mildenitz.de", "Amt Goldberg-Mildenitz", "MV", (Liste(
            "/wirtschaft-bauen/ausschreibungen-vergaben/", _WP_PDF, kontext="ueberschrift",
            art_muster=((r"Vorab|Ex.?ante|beabsichtigt", "vorinformation"), (r"Vergabebekanntmachung|Ex.?post|vergeben|Zuschlag|Erteilung-eines-Auftr|Auftragserteilung",
                                                                                           "vergabebekanntmachung")), ausschluss=r"Heimatbote"),), www=False),
        Stelle("lahn-dill-kreis.de", "Lahn-Dill-Kreis", "HE", (Liste(
            "/verwaltung/auftragsvergaben/", _WP_PDF, "auftragsbekanntmachung", kontext="ueberschrift",
            ausschluss=r"Standards|Selbstauskunft|Hinweis|Pr[äa]qualifi"),)),
        Stelle("kyffhaeuser.de", "Landratsamt Kyffhäuserkreis", "TH", (Liste("/service-verwaltung/ausschreibungen/", _WP_PDF),)),
    ),
    inhalt=("//main", "//*[@id='content']", "//article", "//body"),
)

# Contao: Detailseiten mit allgemeiner Überschrift („Ausschreibung“) bzw. Datum und Titel in der h1, deshalb Titel aus
# der Liste. Nicht angebunden: Dargun (zwei Einträge 2025, sonst Verkäufe), Bienenbüttel (Dateien über wechselnde
# ``_hash``-Adressen, letzter Eintrag 2025), Sondershausen und Driedorf (Nachrichten statt Vergaben), Eningen (eine Tabelle).
CONTAO = Familie(
    kennung="kommunal-contao",
    stellen=(
        Stelle("amt-niepars.de", "Amt Niepars", "MV", (Liste("/vergaben.html", r"^/amt-niepars/ausschreibungen/ausschreibung-details-neu/[^/]+\.html$"),)),
        Stelle("stadt-kuehlungsborn.de", "Stadt Ostseebad Kühlungsborn", "MV", (Liste("/vergaben", r"^/vergaben/[^/]+$"),)),
        Stelle("treffurt.de", "Stadt Treffurt", "TH", (Liste("/auftragsvergaben", r"^/detail/\d+$", "vergabebekanntmachung"),), www=False),
    ),
    inhalt=("//main", "//*[@id='main']", "//body"),
    titel_aus_liste=True,
)

# TYPO3: Malente (Detailseiten), Abwasserzweckverband Region Heide (PDF-Liste je Jahr, Beschreibung im ``<li>``). Nicht
# angebunden: Ilshofen (Text mit Verweis auf das evoportal, schon angebunden), Hardt (Bekanntmachungen aller Art,
# Linktext „Mehr erfahren“), Wasserbeschaffungsverband Mittelschwansen (Fließtext).
TYPO3 = Familie(
    kennung="kommunal-typo3",
    stellen=(
        Stelle("malente.de", "Gemeinde Malente", "SH", (Liste("/buergerservice-politik/bekanntmachungen-wahlen/ausschreibungen-vergaben",
                                                             r"^/buergerservice-politik/bekanntmachungen-wahlen/ausschreibungen-vergaben/(?!seite-\d)[^/]+$"),)),
        Stelle("azv-region-heide.de", "Abwasserzweckverband Region Heide", "SH", (Liste(
            "/ausschreibungen-/-vergaben.html", r"^/fileadmin/inhalte/ausschreibungen_vergaben/.+\.(?:pdf|png)$",
            art_muster=((r"beabsichtigt", "vorinformation"), (r"Auftragserteilung", "vergabebekanntmachung"), (r"Information Vergabe|VOB-Vergabe|Informationspflicht", "vergabebekanntmachung"))),)),
        # Welle 12 (17.11.2026): weitere TYPO3-Stellen aus dem Vorlagen-Abgleich (Dateilisten bzw. Detailseiten)
        # 25.11.2026: die Art kommt aus der Zwischenüberschrift („Bekanntmachungen über vergebene Aufträge nach § 30 Abs. 1
        # UVgO und § 20 Abs. 3 VOB/A“, „… beabsichtigte Beschränkte Ausschreibungen …“) bzw. dem Dateinamen
        # („Endgeräte_vergebener_Auftrag.pdf“ unter „Europaweite Ausschreibungen“); Grundstücke, Stellen und der
        # Datenschutzhinweis derselben Seite sind keine Beschaffungen
        Stelle("guestrow.de", "Barlachstadt Güstrow", "MV", (Liste("/buergerservice/oeffentliche-ausschreibungen", r"^/(?:fileadmin/downloads|_Resources/Persistent)/.+\.pdf$",
                                                                  kontext="ueberschrift_art", bereich=(r">\s*Zentrale Vergabestelle", r"<footer"),
                                                                  # 02.12.2026: „… (zur Verfügung gestellt am 01.09.2026)“ neben dem Link
                                                                  datum_text=r"zur Verfügung gestellt am\s+(\d{1,2}\.\d{1,2}\.\d{4})",
                                                                  titel_nachspann=r"\s*\(\s*(?:im Internet )?zur Verfügung gestellt.*$",
                                                                  art_muster=((r"vergebene[rn]?[ _]Auftr", "vergabebekanntmachung"),
                                                                              (r"beabsichtigte", "vorinformation")),
                                                                  ausschluss=r"Verkauf|Exposé|Expose|Grundstück|Immobilie|Stellenausschreibung"
                                                                             r"|Datenschutz|DS-GVO|Plakat|Eventkompass"
                                                                             # zeigt auf die Datei der Gerüstbauarbeiten (Fehler der Stadt)
                                                                             r"|^Hort .SchulKinderHaus-Mitte. - Dacharbeiten.*/_Resources/Persistent/"),)),
        Stelle("amt-eider.de", "Amt Kirchspielslandgemeinden Eider", "SH", (Liste("/aktuelles/ausschreibungen-vergaben",
                                                                                 r"^/fileadmin/download/Aktuelles/Ausschreibungen_Vergaben/.+\.pdf$"),)),
        Stelle("amt-oldenburg-land.de", "Amt Oldenburg-Land", "SH", (Liste("/buergerservice-politik/informations-und-serviceangeote/vergaben",
                                                                          r"^/fileadmin/Amt/Dateien/.+\.pdf$"),)),
        Stelle("amt-kellinghusen.de", "Amt Kellinghusen", "SH", (Liste("/buergerservice-politik/veroeffentlichungen/ausschreibungen-auftragsvergabe-vob/vol/vof/uvgo",
                                                                      r"^/fileadmin/Dateien/News_u_Veranstaltungen/Ausschreibungen/.+\.pdf$",
                                                                      art_muster=((r"Beabsichtigte", "vorinformation"), (r"/Auftragsvergaben/", "vergabebekanntmachung"))),)),
        Stelle("amt-geest-und-marsch-suedholstein.de", "Amt Geest und Marsch Südholstein", "SH", (Liste(
            "/buergerservice-politik/aktuelles-wissenswertes/auftragsvergaben", r"^/buergerservice-politik/aktuelles-wissenswertes/auftragsvergaben/[^/]+$",
            "vergabebekanntmachung", folgeseiten=True),
            # Befund 17.12.2026 (Rubrikenprüfung): Nachbarrubrik „Ausschreibungen“ mit laufenden Verfahren (Detailseiten „Bekanntmachung
            # Ausschreibung …“); die Art entscheidet der Text (ex-post-Beleg, beabsichtigte Ausschreibung), sonst Auftragsbekanntmachung
            Liste("/buergerservice-politik/aktuelles-wissenswertes/ausschreibungen",
                  r"^/buergerservice-politik/aktuelles-wissenswertes/ausschreibungen/(?!seite-\d)[^/]+$", folgeseiten=True))),
    ),
    inhalt=("//main", "//*[@id='content']", "//body"),
    titel_aus_liste=True,
)

# Pixelpioniere (Thüringen): Kölleda (Detailseiten „Meldung vom …“). Roßleben-Wiehe (zwei Förderhinweise) und Artern (Text
# ohne Einzelseiten) nicht angebunden.
PIXELPIONIERE = Familie(
    kennung="kommunal-pixelpioniere",
    stellen=(Stelle("koelleda.de", "Stadt Kölleda", "TH", (Liste("/verwaltung/vergabe.html", r"^/verwaltung/vergabe/[^/]+\.html$"),)),),
    inhalt=("//main", "//body"),
    titel="//main//h1",
)

# Vogelsbergkreis (Hessen): Vergabeplattform der Kreisverwaltung mit Detailseiten (HAD-Referenz, Vergabenummer „VG-…“),
# auch für Städte des Kreises (Alsfeld, Grebenhain); „IKZ Gemeinsame Submissionsstelle“ ist eine Informationsseite.
VOGELSBERG = Familie(
    kennung="vogelsbergkreis-vergabe",
    stellen=(Stelle("vogelsbergkreis.de", "Vogelsbergkreis", "HE", (Liste("/kreisverwaltung/ausschreibungen/", r"^/kreisverwaltung/ausschreibungen/[^/]+/$",
                                                                       "auftragsbekanntmachung", ausschluss=r"ikz-gemeinsame|submissionsstelle"),)),),
    inhalt=("//main",),
    titel="//main//h1",
    auftraggeber_aus_text=True,
)

# Zweckverbände und Verbandswerke (Handprüfung des Zweckverbands-Scans 15.11.2026, „eigene Bekanntmachungen, aktuell“):
# PDF-Listen auf unterschiedlichen CMS (der Abwasserzweckverband Region Heide steht bei TYPO3). Am 15.11. nicht
# angebunden, seit 25.11.2026 (Welle 24) doch: Verbandsgemeindewerke Sprendlingen-Gensingen und Mecklenburgische Schweiz
# hier, Nordangeln (Tabelle „Ausschreibungsergebnisse“ unter Aktuelles) und Mittelschwansen (Tabelle) in
# ``kommunal-textbloecke``. Weiter nicht angebunden: Gewerbepark Breisgau (letzter Eintrag 03/2025).
ZWECKVERBAENDE = Familie(
    kennung="kommunal-zweckverbaende",
    stellen=(
        Stelle("wvp-online.de", "Wasserverband Peine", "NI", (Liste(
            "/service/ausschreibungen", r"^/images/Bilder/PDF/Ausschreibungen/.+\.pdf$",
            art_muster=((r"/Erg_|Ergebnis|Auftragsvergabe", "vergabebekanntmachung"),)),), www=False),
        Stelle("rottenburger-gruppe.de", "Wasserzweckverband Rottenburger Gruppe", "BY", (Liste(
            "/aktuelles/ausschreibungen-vergaben/", r"^/storage/\d{4}/\d{2}/[^/]+\.pdf$", ausschluss=r"F[öo]erder|Förder",
            art_muster=((r"Beauftragung|Erteilung|Vergabe", "vergabebekanntmachung"),)),)),
        # 25.11.2026 (Zweckverbands-Nachlese mit Sitemap; die drei oben als nicht angebunden genannten mit Vergabe-Einträgen
        # 2026). Verbandsgemeindewerke Sprendlingen-Gensingen: Ausschreibungs-PDFs (WordPress/Divi), Titel aus der
        # Überschrift über dem Download; Gebührenblätter und SEPA-Mandat auf derselben Seite fallen weg
        Stelle("vgwerke-sg.de", "Verbandsgemeindewerke Sprendlingen-Gensingen AöR", "RP", (Liste(
            "/oeffentliche-ausschreibungen/", r"^/wp-content/uploads/\d{4}/\d{2}/[^/]+\.pdf$", "auftragsbekanntmachung",
            kontext="ueberschrift", ausschluss=r"SEPA|Geb(?:ue|ü)hr|Mandat", titel_nachspann=r"\s*–\s*Ausschreibung downloaden$"),)),
        # ZV Wasser/Abwasser Mecklenburgische Schweiz: „Öffentliche Bekanntmachungen/Ortsrecht“ mischt Satzungen,
        # Jahresabschlüsse und Einladungen mit Ausschreibungen; Titel ist der Absatz mit dem Link „Download“
        Stelle("zv-mecklenburgische-schweiz.de", "Zweckverband Wasser/Abwasser Mecklenburgische Schweiz", "MV", (Liste(
            "/ortsrecht/", r"^/assets/\d+/[^/]+\.pdf$", kontext="p", nur_vergaben=True, titel_nachspann=r"\s*-\s*Download$"),)),
        # Wasser- und Bodenverband Rügen: Beiträge unter „Bekanntmachungen“ (WordPress/Avada), dazwischen Mäharbeiten und
        # Hinweise; nur Beiträge mit Vergabebezug im Titel. „Gewinner der Ausschreibung“ = vergeben
        Stelle("wbv-ruegen.de", "Wasser- und Bodenverband Rügen", "MV", (Liste(
            "/bekanntmachungen/", r"^/[a-z0-9-]+/$", nur_vergaben=True, bereich=(r"<main\b", r"</main>"),
            art_text=((r"Gewinner|beauftragt|Zuschlag", "vergabebekanntmachung"),)),)),
    ),
    inhalt=("//main", "//body"),
)

# --- Welle 12 (17.11.2026): Vorlagen-Abgleich der Klasse-A-Seiten (TYPO3 und ohne Generator-Angabe) --------------------

# iKISS (Advantic): Dateilisten ``/media/custom/<n>_<n>_<n>.PDF``, ``loadDocument.phtml?FID=…``, ``output/download.php?fid=…``
# und Detailseiten (``index.php?object=tx,…`` bzw. sprechende Pfade unter der Vergabeseite). Mehrere Stellen sperren die
# Dateipfade per robots.txt (Befund „teilweise“, Testphasen-Freigabe). Nicht angebunden: Elmshorn und Landkreis Tuttlingen
# (``loadDocument.phtml`` antwortet unserem User-Agent mit HTTP 404, im Browser mit dem Dokument: Sperre, keine
# Umgehung), Zörbig (Weiterleitungen mit unkodierten Umlauten, 4 Vergaben zwischen allgemeinen Bekanntmachungen),
# Wentorf, Schaumburg, Vogtlandkreis, Celle, Papenteich (Listen nicht im HTML), Frankfurt (Oder), Ibbenbüren, Ingolstadt
# (keine Vergaben), Eutin, Altentreptow, Kreis Ostholstein (Linktexte ohne Gegenstand).
_IK_DATEI = r"^/media/custom/[\d_]+\.pdf$|^/loadDocument\.phtml\?FID=[\d.]+&Ext=PDF$|^/output/download\.php\?fid=[\d.]+\.pdf$"
# Abfrage gehört zur Adresse: Dateien (``FID``/``fid``) und Detailseiten (sprechende ``….php?object=tx,…&NavID=…`` liefern
# ohne ``object`` nur die Liste, Flensburg 17.11.2026)
_IK_ABFRAGE = r"\.phtml$|\.php$"


# „^index\.php\b“ wirkt (08.12.2026: ohne ihn zwei falsche Einträge bei Altenkirchen, test_welle41)
_IK_WEG = r"^index\.php\b|Datenschutz|Organigramm|Öffnungszeiten|Telefon:"
# Welle 13: allgemeine Art-Regeln für Rubrik-Überschriften (``kontext="ueberschrift_art"``) neuer Stellen; sie prüfen
# Adresse, Titel und Überschrift
# „Ex Post“/„Ex Ante“ auch mit Leerzeichen (NOLIS Neuenkirchen „Ex Post Bekannmachung …“, 18.11.2026)
_IK_ART = ((r"[Vv]ergebene|erfolgte Vergabe|durchgeführte Vergabe|Ex[-\s]?[Pp]ost|Zuschlagserteilung|Auftragserteilung|Information über (?:die |eine )?Vergabe",
            "vergabebekanntmachung"),
           (r"[Bb]eabsichtigte|[Gg]eplante|Ex[-\s]?[Aa]nte|Vorinformation|Vorankündigung|§ ?20 Abs(?:atz|\.) ?4", "vorinformation"))


def _ik(pfad: str, links: str = _IK_DATEI, **k) -> Liste:
    k.setdefault("bereich", (r"<main\b", r"</main>"))
    k["ausschluss"] = f"{_IK_WEG}|{k['ausschluss']}" if k.get("ausschluss") else _IK_WEG
    return Liste(pfad, links, abfrage_behalten=_IK_ABFRAGE, abfrage_weg=r"call=[^&]*", datum_eigenschaft=True, **k)


def _ik_detail(pfad: str, dateien: bool = True, **k) -> Liste:
    """Detailseiten unter der Vergabeseite (sprechender Pfad oder ``index.php?…object=tx,…``) und Dateien."""
    p = re.escape(unquote(pfad))
    return _ik(pfad, rf"^{p}(?!index\.php)[^/?]+/?(?:\?.*)?$|^{p}index\.php\?(?!(?:.*&)?ModID=9(?:&|$))(?:.*&)?object=tx" + (f"|{_IK_DATEI}" if dateien else ""), **k)


IKISS = Familie(
    kennung="kommunal-ikiss",
    stellen=(
        # Flensburg: Detailseiten je Ausschreibung; die Dateien hinter ``loadDocument.phtml`` antworten unserem User-Agent
        # mit HTTP 404 (wie Elmshorn), deshalb nur die Detailseiten
        # Die Rubrik steht in der Überschrift über den Links (``kontext="ueberschrift_art"``): „Vergebene Aufträge nach VOB“,
        # „durchgeführte Vergabeverfahren“, „Informationen über erfolgte Vergaben …“ = vergebene Aufträge
        Stelle("flensburg.de", "Stadt Flensburg", "SH", (_ik_detail("/Wirtschaft/%C3%96ffentliche-Ausschreibungen/", dateien=False, kontext="ueberschrift_art",
                                                                    art_muster=((r"Vergebene Auftr", "vergabebekanntmachung"),), ausschluss=r"\bKontakt\b"),)),
        Stelle("schoenberger-land.de", "Amt Schönberger Land", "MV", (_ik("/Amt-Sch%C3%B6nberger-Land/Amtsverwaltung/Ausschreibungen-Vergabe-/", kontext="ueberschrift_art",
                                                                         art_muster=((r"durchgeführte Vergabe", "vergabebekanntmachung"),
                                                                                     (r"aktuelle Vergabe", "auftragsbekanntmachung"))),)),
        Stelle("lk-mecklenburgische-seenplatte.de", "Landkreis Mecklenburgische Seenplatte", "MV", (_ik_detail("/Aktuelles/Bekanntmachungen/Ausschreibungen-Vergaben/",
                                                                                                                bereich=(r'id="inhalt"|class="(?:[^"]* )?main', r"<footer"),
                                                                                                                # Übersichtsseiten der Navigation
                                                                                                                ausschluss=r"^(?:Laufende|Geplante) Ausschreibungen\b|^Vergebene Aufträge\b|^Vergabe - Bekanntmachungen|^mehr\b",
                                                                                                                art_text=((r"informiert über die (?:Auftragsvergabe|Vergabe)", "vergabebekanntmachung"),)),)),
        Stelle("ahrensburg.de", "Stadt Ahrensburg", "SH", (_ik("/B%C3%BCrger-Stadt/Aktuelles/%C3%96ffentliche-Ausschreibungen/", kontext="ueberschrift_art",
                                                              art_muster=((r"§ 20 Abs\. 4|geplante", "vorinformation"), (r"Ausschreibungen nach", "auftragsbekanntmachung"))),)),
        Stelle("ploen.de", "Stadt Plön", "SH", (_ik_detail("/Pl%C3%B6n-Aktuell/Ausschreibungen/", nur_vergaben=True),)),
        Stelle("gardelegen.de", "Hansestadt Gardelegen", "ST", (_ik_detail("/Wirtschaft-Stadtentwicklung/Stadtentwicklung/Ausschreibungen/"),)),
        Stelle("harrislee.de", "Gemeinde Harrislee", "SH", (_ik_detail("/Politik-Verwaltung/Verwaltung/Ausschreibungen-und-Vergaben/", kontext="ueberschrift_art",
                                                                         art_muster=((r"erfolgte Vergaben", "vergabebekanntmachung"),)),)),
        Stelle("ortenaukreis.de", "Ortenaukreis", "BW", (_ik_detail("/Dienstleistungen/Wirtschaft-/Ausschreibungen/", kontext="ueberschrift_art",
                                                                   art_muster=((r"Vergebene", "vergabebekanntmachung"), (r"Ausschreibungen", "auftragsbekanntmachung")),
                                                                   ausschluss=r"Linienverkehre|\bKontakt\b"),)),
        Stelle("buetzow.de", "Stadt Bützow", "MV", (_ik_detail("/Dienste-und-Leistungen/Aktuelles/Ausschreibungen-und-Auftragsvergaben/", nur_vergaben=True,
                                                              ausschluss=r"Verkauf|Pacht|Immobilie|Objekt Am|Grundst[üu]ck",
                                                              art_muster=((r"vergebene Auftr|über die Auftragsvergabe|^\S+ Bekanntmachung Vergabe\b", "vergabebekanntmachung"), (r"Beabsichtigt", "vorinformation"),
                                                                          (r".", "auftragsbekanntmachung"))),)),
        Stelle("damme.de", "Stadt Damme", "NI", (_ik_detail("/B%C3%BCrger-Stadt/Stadt/Auftragsvergaben/", kontext="p", art="vergabebekanntmachung"),)),
        Stelle("amt-burg-st-michaelisdonn.de", "Amt Burg-St. Michaelisdonn", "SH", (_ik_detail(
            "/B%C3%BCrgerservice-Politik/Aktuelles/Vergabeverfahren-nach-VOB-UVgO/", kontext="ueberschrift_art",
            art_muster=((r"Vergebene Auftr", "vergabebekanntmachung"), (r"Öffentliche Ausschreibungen", "auftragsbekanntmachung")),
            ausschluss=r"Begriffe des Vergaberechts|Wertgrenzen|Förderung von Projekten|\bAnschrift\b"),)),
    ),
    # Klasse „inhalt“ (Amt Südtondern u. a., Volltext-Stichprobe 08.12.2026): sonst die ganze Seite
    inhalt=("//main", "//*[@id='content']", "//*[@id='inhalt']", "//div[contains(concat(' ',normalize-space(@class),' '),' inhalt ')]", "//body"),
)

# NOLIS (Niedersachsen, MV): Dateilisten ``/downloads/datei/<Kennung>`` (je Datei fest, am 17.11.2026 zweimal gleich
# abgerufen), ``/medien/dokumente/…pdf``, Meldungs- und Bekanntmachungsmodul ``/portal/(meldungen|bekanntmachungen)/…``.
# Nicht angebunden: Seiten mit Sammel-PDFs je Jahr (Hude, Weser-Aue, Zetel), Freitext (Obernkirchen, Dassel, Buxtehude,
# Dötlingen, Gadebusch, Niedernwöhren), allgemeine Meldungen statt Vergaben (Trittau, Löningen, Uslar), Burgdorf und
# Fredenbeck (alle Einträge mit derselben Überschrift).
_NO = r"^/downloads/datei/[A-Za-z0-9=]+$|^/medien/dokumente/[^/]+\.pdf$|^/portal/(?:bekanntmachungen|meldungen)/(?!uebersicht|ueberblick)[^/]+\.html$"


_OHNE_KAESTEN = (r"<body\b", r'id="infobox_')  # NOLIS: Kästen der Seitenleiste (Sitzungen, Nachrichten) gehören nicht zur Liste


def _no(pfad: str, art: str | None = None, **k) -> Liste:
    return Liste(pfad, _NO, art, linktext_ohne_endung=True, **k)


NOLIS = Familie(
    kennung="kommunal-nolis",
    stellen=(
        # Artland: Rubriken als Überschriften; „Bauleistungen nach § 20 Abs. 3 VOB/A“ sind vergebene Aufträge, alle anderen
        # (§ 20 Abs. 4, Freiberufliche Leistungen, Liefer- und Dienstleistungen, Sonstige) laut PDF „Ex-Ante-Veröffentlichung“
        Stelle("artland.de", "Samtgemeinde Artland", "NI", (Liste(
            # 29.11.2026: nur die Dateien; die Meldungen auf der Seite sind Nachrichten der Seitenleiste (Weihnachtsmarkt, Sperrungen)
            "/leben-bei-uns/aktuelle-meldungen/vergabe-von-auftraegen/", r"^/downloads/datei/[A-Za-z0-9=]+$|^/medien/dokumente/[^/]+\.pdf$",
            linktext_ohne_endung=True, kontext="ueberschrift",
            art_muster=((r"§ 20 Abs\. 3\b", "vergabebekanntmachung"), (r".", "vorinformation"))),)),
        Stelle("herdecke.de", "Stadt Herdecke", "NW", (_no("/rathaus/aktuelles/ausschreibungen/"),)),
        # 17.12.2026 (Nachtläufe seit 13.12. „Liste leer“, Freigabe des Nutzers 17.12.): Jede Seite leitet mit 307 auf eine reine
        # Hinweisseite („In der Weihnachtszeit … bleibt die Amtsverwaltung vom 24.12.2026 - 31.12.2026 geschlossen“, Link „Zur
        # aufgerufenen Seite »“ mit ``?vs=1``, keine Bot-Prüfung); dahinter die unveränderte Liste (8 Vergaben)
        Stelle("amtboizenburgland.de", "Amt Boizenburg-Land", "MV", (_no("/bekanntmachungen/auftragsvergaben/",
            bereich=_OHNE_KAESTEN),)),  # 29.11.2026: Sitzungen und Satzungen stehen in den Kästen der Seitenleiste
        Stelle("varel.de", "Stadt Varel", "NI", (_no("/verwaltung-politik/bekanntmachungen/vergaben/", "vergabebekanntmachung"),)),
        Stelle("auetal.de", "Gemeinde Auetal", "NI", (_no("/aktuelles/ausschreibungen-und-vergaben/"),)),
        Stelle("bassum.de", "Stadt Bassum", "NI", (_no("/rathaus-politik/aktuelles/auftragsvergaben/", "vergabebekanntmachung", ausschluss=r"Flyer|fyler"),)),
        Stelle("harsefeld.de", "Samtgemeinde Harsefeld", "NI", (_no("/rathaus-politik/aktuelles/ausschreibungen-auftragsvergabe/"),)),
        Stelle("wedemark.de", "Gemeinde Wedemark", "NI", (_no("/gemeinde/rathaus-und-verwaltung/ausschreibungen/", folgeseiten=True,
            # 02.12.2026: der öffentliche Teilnahmewettbewerb ist die Ausschreibung, keine Ankündigung
            art_muster=((r"(?:mit|nach|öffentlich\w*)\s+(?:öffentlich\w*\s+)?Teilnahmewettbewerb", "auftragsbekanntmachung"),)),)),
        Stelle("badlauterberg.de", "Stadt Bad Lauterberg im Harz", "NI", (_no("/rathaus-politik/aktuelles/oeffentliche-ausschreibungen/", "auftragsbekanntmachung"),)),
        Stelle("rethem.de", "Samtgemeinde Rethem (Aller)", "NI", (_no("/rathaus-politik/amtliches/ausschreibungen-ex-post-transparenz/",
                                                                      ausschluss=r"^Bekanntmachungen\b|Ex-Post-Transparenz \d{4}"),)),
    ),
    inhalt=("//main", "//*[@id='content']", "//body"),
)

# Verwaltungsportal (Seitengenerator ``/seite/<n>/<name>.html``): frei gestaltete Seiten, Dateien auf
# ``daten2.verwaltungsportal.de/dateien/seitengenerator/<Ordner der Stelle>/``. Nicht angebunden: Seiten ohne Dateiliste
# (Niederaula, Calau, Stadtroda, Gerbstedt, Friedeburg, Großbreitenbach, Ellrich, Wittingen, Oßling: Text, Verweise auf
# Plattformen oder Formulare), Sammel-PDFs (Treuenbrietzen) und Linktexte ohne Gegenstand („Bekanntmachung“: Röbel/Müritz,
# Karstädt, Carbäk).
_VP = r"^/dateien/seitengenerator/[0-9a-f]+/[^/]+\.pdf$"


def _vp(pfad: str, **k) -> Liste:
    return Liste(pfad, _VP, datei_host="daten2.verwaltungsportal.de", **k)


VERWALTUNGSPORTAL = Familie(
    kennung="kommunal-verwaltungsportal",
    stellen=(
        # Datenprüfung 26.11.2026: dieselbe Liste führt Pachtexposés der BVVG (expose_ms73-…, kurzexposee_…, „Acker/Grünland“), keine Vergaben
        Stelle("recknitz-trebeltal.de", "Amt Recknitz-Trebeltal", "MV", (_vp("/texte/seite.php?id=256573", kontext="tr",
                                                                              ausschluss=r"exposee?_|Exposé|Acker|Grünland|Pacht|BVVG|Bieterverfahren|Grundstück.*zu verkaufen"),)),
        Stelle("amt-altenpleen.de", "Amt Altenpleen", "MV", (_vp("/seite/563394/vergebene-auftr%C3%A4ge.html", art="vergabebekanntmachung"),)),
        Stelle("amt-miltzow.de", "Amt Miltzow", "MV", (_vp("/seite/349768/vergebene-auftr%C3%A4ge.html", art="vergabebekanntmachung",
                                                                         ausschluss=r"Ruhestörung"),)),
        Stelle("kaulsdorf-saale.de", "Gemeinde Kaulsdorf", "TH", (_vp("/seite/821899/auftragsvergaben.html", art="vergabebekanntmachung", kontext="p"),)),
        # Dolmar-Salzbrücke: Seite „Erfolgte Vergabe von Leistungen gemäß VOB/VOL“
        Stelle("vg-dolmar-salzbruecke.de", "Verwaltungsgemeinschaft Dolmar-Salzbrücke", "TH", (_vp("/seite/635530/leistungsvergabe-vob-vol.html",
            # 02.12.2026: die drei Scans „Information beschränkte Ausschreibung“ sind VHB 113 (§ 19 Abs. 5 VOB/A, beabsichtigt)
            art_muster=((r"Information[ _]beschr(?:ä|ae)nkte", "vorinformation"), (r".", "vergabebekanntmachung"))),)),
        Stelle("amt-mittelangeln.de", "Amt Mittelangeln", "SH", (_vp("/seite/467327/ausschreibungen.html", ausschluss=r"Leistungsbeschreibung|Lastenheft|Anlage|Formblatt|Teilnahmeantrag"),
                                                                 # 24.11.2026 (Ex-post): Seite „Auftragsbekanntmachungen“, Vergaben als
                                                                 # „Vergabebekanntmachung“ verlinkt, der Gegenstand fett darüber; ältere
                                                                 # „Auftragsbekanntmachung“-Links (ex ante, 2020) und Sonstiges bleiben weg
                                                                 _vp("/seite/467530/auftragsbekanntmachung.html", art="vergabebekanntmachung",
                                                                     kontext="absatz_davor", ausschluss=r"^(?!.*Vergabebekanntmachung)|uftragsbekanntmachung"))),
        Stelle("gemeinde-butjadingen.de", "Gemeinde Butjadingen", "NI", (_vp("/seite/823255/ausschreibungen.html"),)),
        Stelle("amtplau.de", "Amt Plau am See", "MV", (_vp("/seite/556782/bekanntmachungen-%C3%BCber-beabsichtigte-beschr%C3%A4nkte-ausschreibungen-nach-%C2%A7-20-abs.-4-vob-a.html",
                                                       art="vorinformation"),
                                                   # 24.11.2026 (Ex-post): Nachbarseite „Bekanntmachungen über vergebene Aufträge nach
                                                   # § 30 Abs. 1 UVgO und § 20 Abs. 3 VOB/A“ (9 PDFs)
                                                   _vp("/seite/556783/bekanntmachungen-%C3%BCber-verge"
                                                       "bene-auftr%C3%A4ge-nach-%C2%A7-30-abs.-1-uvgo-und-%C2%A7-20-abs.-3-vob-a.html",
                                                       art="vergabebekanntmachung"))),
    ),
    inhalt=("//main", "//body"),
)

# Hirsch & Wölfl (TYPO3, Baden-Württemberg): Dateilisten ``/fileadmin/…pdf`` im Inhalt, Datum der Datei im Linktext
# („PDF-Dokument, 213,59 KB, 09.10.2026“). Nicht angebunden: Fließtext ohne Dateien (Alfdorf, Grafenau, Graben-Neudorf,
# Untergruppenbach, Waldstetten, Weilheim an der Teck), Lauchringen (alle Linktexte „Ausschreibung“).
_HW = r"^/fileadmin/.+\.pdf$"
# Die Listen trennen Ausschreibungen und vergebene Aufträge nur durch Überschriften („Information nach § 20 Abs. 3 VOB/A
# über die Erteilung eines Auftrages“, „Vergaben“); die Dateinamen tragen es mit (Lenningen „Information_über_die_
# Erteilung_eines_Auftrages_…“, Trossingen „Info_vergebener_Auftrag_…“, Tiefenbronn „Information_Auftrag_…“)
_HW_ART = ((r"Erteilung_eines_Auftrag|Info(?:rmation)?_(?:vergebener_)?Auftrag|vergebene", "vergabebekanntmachung"),
           (r"Vorank[üu]ndigung|beabsichtigt", "vorinformation"))


def _hw(pfad: str, art: str | None = None, **k) -> Liste:
    return Liste(pfad, _HW, art, art_muster=_HW_ART, **k)


# 01.12.2026 (Befund der Recherche): einzelne Einträge stehen hinter „/index.php?eID=dumpFile&…“ (Trossingen 5, Neckartailfingen 1)
_HW_DUMP = {"abfrage_behalten": r"^/index\.php$"}


def _hwp(pfad: str, art: str | None = None) -> Liste:
    return replace(_hw(pfad, art, **_HW_DUMP), links=_HW + r"|^/index\.php\?eID=dumpFile&")


HIRSCH_WOELFL = Familie(
    kennung="kommunal-hirsch-woelfl",
    stellen=(
        Stelle("wiernsheim.de", "Gemeinde Wiernsheim", "BW", (_hw("/rathaus-service/aktuelles/bauausschreibungen"),)),
        Stelle("lenningen.de", "Gemeinde Lenningen", "BW", (_hw("/rathaus-service/oeffentliche-ausschreibungen"),)),
        Stelle("vaihingen.de", "Stadt Vaihingen an der Enz", "BW", (_hw("/rathaus-service/ausschreibungen-auftraege", titel_nachspann=r"\s*t3://file\?uid=\d+.*$"),)),
        Stelle("bad-saeckingen.de", "Stadt Bad Säckingen", "BW", (_hw("/rathaus-service/aktuelles/ausschreibungen/-oeffentliche-vergabestelle"),)),
        Stelle("tiefenbronn.de", "Gemeinde Tiefenbronn", "BW", (_hw("/rathaus-buergerservice/verwaltung/ausschreibungen"),)),
        Stelle("trossingen.de", "Stadt Trossingen", "BW", (_hwp("/leben-wohnen/bauen-entwicklung/ausschreibungen-und-vergaben"),)),
        Stelle("huettlingen.de", "Gemeinde Hüttlingen", "BW", (_hw("/gemeinde-buerger/aktuelles/ausschreibungen"),)),
        Stelle("steinenbronn.de", "Gemeinde Steinenbronn", "BW", (_hw("/wirtschaft-gewerbe/ausschreibungen/vergebene-auftraege", "vergabebekanntmachung"),)),
        Stelle("niefern-oeschelbronn.de", "Gemeinde Niefern-Öschelbronn", "BW", (_hw("/rathaus-gemeindewerke/ausschreibungen"),)),
        Stelle("aidlingen.de", "Gemeinde Aidlingen", "BW", (_hw("/rathaus-service/aktuelles-bekanntmachungen/ausschreibungen"),)),
    ),
    inhalt=("//main", "//body"),
)

# Landeshauptstadt Kiel: eine Seite mit Ausschreibungen (VOB, UVgO, VgV) und vergebenen Aufträgen als PDF-Listen
KIEL = Familie(
    kennung="kiel-beschaffung",
    stellen=(Stelle("kiel.de", "Landeshauptstadt Kiel", "SH", (Liste(
        "/de/wirtschaft_arbeit/staedtische_beschaffungen/index.php",
        r"^/de/wirtschaft_arbeit/staedtische_beschaffungen/(?!_)[^/]+/.+\.pdf$",
        art_muster=((r"/vergebene_auftraege/", "vergabebekanntmachung"), (r"/beabsichtig", "vorinformation"),
                    (r"/ausschreibungen_|/teilnahmewettbewerb", "auftragsbekanntmachung"))),)),),
    inhalt=("//main", "//body"),
)

# Stadt Überlingen: Übersicht „Ausschreibungen im Überblick“ mit Detailseiten (Verfahren, Angebotsfrist, Status)
UEBERLINGEN = Familie(
    kennung="ueberlingen-ausschreibungen",
    stellen=(Stelle("ueberlingen.de", "Stadt Überlingen", "BW", (Liste(
        "/ausschreibungen", r"^/[a-z0-9][a-z0-9-]+$", bereich=(r"Ausschreibungen im Überblick", r"<footer"),
        art_text=((r"Status:?\s*(?:vergeben|Vergabe erfolgt)", "vergabebekanntmachung"), (r"Status:?\s*offen", "auftragsbekanntmachung"))),)),),
    inhalt=("//main", "//body"),
)

# --- Welle 13 (17.11.2026): weitere Stellen der Familien aus Klasse C und der Nachlese der Klasse D des Kommunal-Scans -----
# Vorlagen-Abgleich der 1.765 Vergabeseiten (Skript: Standardregeln je Familie, Einträge je Seite); angebunden sind direkte
# Listen mit Vergaben. Nicht angebunden: Übersichtsseiten, die nur auf Unterseiten verweisen, Seiten mit amtlichen
# Bekanntmachungen aller Art, Breitband-Markterkundungen, Pachten und Verkäufe.
_W13_WEG = r"Verkauf|Verpachtung|Pacht\b|Grundst[üu]ck|Fischereirecht|Gemeindearbeiter|Urlaub|Wärmeplanung|Findbuch|Exposé|Expose|Wohnung"


_UCHTE = (r'class="katalog_top"', r'id="infobox_|<footer')


def _ik13(pfad: str, **k) -> Liste:
    return _ik_detail(pfad, kontext="ueberschrift_art", art_muster=_IK_ART, **k)


def _no13(pfad: str, **k) -> Liste:
    return _no(pfad, kontext="ueberschrift_art", art_muster=_IK_ART, **k)


def _io13(pfad: str, **k) -> Liste:
    p = re.escape(unquote(pfad))
    return Liste(pfad, rf"^{p}[^/{{]+/?$|^/.+\.pdf$", bereich=(r"<main\b", r"</main>"), **k)


def _wp13(pfad: str, **k) -> Liste:
    return Liste(pfad, _WP_PDF, bereich=(r"<main\b|id=\"content\"|class=\"entry-content", r"</main>|<footer"), **k)


def _t313(pfad: str, **k) -> Liste:
    p = re.escape(unquote(pfad))
    return Liste(pfad, rf"^/fileadmin/.+\.pdf$|^{p}/?[^/]+/?$", bereich=(r"<main\b|id=\"content\"", r"</main>|<footer"), **k)


# iKISS: nicht angebunden Amt Lütjenburg, Amt Pinnau, Amt Wittenburg, Biberach an der Riß, Finsterwalde, Haan, Landkreis
# Goslar, Landkreis Aschaffenburg, Leonberg, Neubrandenburg, Neustadt an der Weinstraße, Kreis Schleswig-Flensburg, Amt
# Stralendorf – ihre Listen führen nur Dateien hinter ``loadDocument.phtml``/``download.php``, die unserem User-Agent mit
# HTTP 404 antworten (wie Elmshorn; im Browser erreichbar): Sperre, keine Umgehung. Angebunden sind Listen mit
# Detailseiten bzw. ``/media/custom``-Dateien; der Landkreis Altenkirchen über die Unterseiten seiner Übersichtsseite.
# Navigation zwischen den Unterseiten (Links ``index.php?La=1&object=tx,…&kat=`` mit dem Namen der Unterseite)
_ALTENKIRCHEN_LINKS = (r"^/INTERNET/B(?:ü|-)rgerservice/Ausschreibungen/{seite}/(?!index\.php)[^/?]+/?(?:\?.*)?$"
                       r"|^/INTERNET/B(?:ü|-)rgerservice/Ausschreibungen/{seite}/index\.php\?(?!(?:.*&)?ModID=9(?:&|$))(?:.*&)?object=tx|" + _IK_DATEI.replace("{", "{{").replace("}", "}}"))
_ALTENKIRCHEN_NAVI = r"^(?:Aktuelle Ausschreibungen|Vergebene Aufträge|Beabsichtigte Beschränkte Ausschreibungen|Aufgehobene Verfahren) (?:Aktuelle|Vergebene|Beabsichtigte|Aufgehobene)"
IKISS = replace(IKISS, stellen=IKISS.stellen + (
    Stelle("amt-suedtondern.de", "Amt Südtondern", "SH", (replace(_ik13("/Das-Amt/Verwaltung/Ausschreibungen-Vergaben/", ausschluss=r"^Test\b", titel_nachspann=r"\.pdf$",
         rubrik_muster=r"<(p|h[1-6])\b[^>]*>\s*(?:<u>\s*<strong>)?((?:(?!</p>|</h|<a\b|<p\b).)+)(?:</p>|</h[1-6]>)"),
        art_muster=((r"Ankündigung beschränkte", "vorinformation"), *_IK_ART)),)),
    Stelle("giessen.de", "Universitätsstadt Gießen", "HE", (_ik13("/Rathaus/Newsroom/Ausschreibungen/", ausschluss=r"/media/custom/684_"),)),  # 684_: Anleitungen der Vergabeplattform
    Stelle("hameln-pyrmont.de", "Landkreis Hameln-Pyrmont", "NI", (_ik13("/Wir-f%C3%BCr-Sie/Aktuelles/Abgeschlossene-Vergabeverfahren/", art="vergabebekanntmachung",
                                                                     ausschluss=r"Hameln-Pyrmont »"),)),
    Stelle("kreis-altenkirchen.de", "Landkreis Altenkirchen", "RP", (
        # 01.12.2026 (Befund der Recherche): die Seiten schreiben Umlaute in den Adressen inzwischen als „-“ (/INTERNET/B-rgerservice/…);
        # dieselbe FID ist derselbe Eintrag (``fester_schluessel``)
        replace(_ik13("/INTERNET/B-rgerservice/Ausschreibungen/Aktuelle-Ausschreibungen/", ausschluss=_ALTENKIRCHEN_NAVI), links=_ALTENKIRCHEN_LINKS.format(
            seite="Aktuelle-Ausschreibungen")),
        replace(_ik13("/INTERNET/B-rgerservice/Ausschreibungen/Vergebene-Auftr-ge/", art="vergabebekanntmachung", ausschluss=_ALTENKIRCHEN_NAVI),
                links=_ALTENKIRCHEN_LINKS.format(seite="Vergebene-Auftr(?:ä|-)ge")))),
    Stelle("drolshagen.de", "Stadt Drolshagen", "NW", (_ik13("/B%C3%BCrgerservice/Aktuelle-Informationen/%C3%96ffentl-Ausschreibungen/"),)),
    # Jahres-PDFs „2024“ … unter „Vergaben“ (für den Crawler 404): der Ausschluss läuft gegen „Titel Linktext Pfad Kopf“, deshalb
    # „^\d{4} \d{4} “ und nicht „^\d{4}$“ – das griff nie (Fehlerbericht 07.12.2026, Zeilen 152271–152273)
    Stelle("stadt-badbentheim.de", "Stadt Bad Bentheim", "NI", (_ik13("/Bauen-Umwelt/Ausschreibungen/", ausschluss=r"^\d{4} \d{4} ", tote_links_aus_liste=True),)),
    Stelle("kreis-lup.de", "Landkreis Ludwigslust-Parchim", "MV", (_ik13("/Verwaltung/Aktuelles/Ausschreibungen/", ausschluss=r"^Grundstücksverkauf"),)),
))

NOLIS = replace(NOLIS, stellen=NOLIS.stellen + (
    Stelle("neuenkirchen-os.de", "Samtgemeinde Neuenkirchen", "NI", (_no13("/rathaus-politik/aktuelles/ausschreibungen-vob-uvgo/"),)),
    Stelle("staufenberg-nds.de", "Gemeinde Staufenberg", "NI", (_no13("/wirtschaft-bauen/wirtschaft/oeffentliche-auftragsvergaben/", art="vergabebekanntmachung"),)),
    Stelle("suederholz.de", "Gemeinde Süderholz", "MV", (_no13("/bauen-wohnen/vergabebekanntmachungen/", art="vergabebekanntmachung"),)),
    Stelle("lemfoerde.de", "Samtgemeinde Altes Amt Lemförde", "NI", (_no13("/bauen/ausschreibungen/ex-post-transparenz/", art="vergabebekanntmachung",
                                                                       ausschluss=r"Straßenlaternen|Online melden"),)),
    Stelle("ohrdruf.de", "Stadt Ohrdruf", "TH", (_no13("/unsere-stadt/aktuelles/ausschreibungen-vergaben/", ausschluss=r"^Aktuelles Aktuelles", folgeseiten=True),)),
    # über Unterseiten der Übersichtsseiten (Dokumentlisten ``/portal/dokumenteplus-…`` mit fester Abfrage)
    Stelle("gemeinde.wangerooge.de", "Gemeinde Wangerooge", "NI", (_no13("/bauen-wirtschaft/aktuelle-meldungen/ausschreibungen/"),), www=False),
    Stelle("achim.de", "Stadt Achim", "NI", (_no13("/portal/seiten/aktuelle-oeffentliche-ausschreibungen-902000498-20601.html", art="auftragsbekanntmachung"),
                                              # Welle 39 (29.11.2026): „Vergaben Ex-Post-Transparenz“
                                              _no13("/portal/seiten/vergaben-ex-post-transparenz-902000502-20601.html", art="vergabebekanntmachung",
                                                    titel_vorspann=r"Vergabebekanntmachung\s+"))),
    Stelle("neubukow-salzhaff.de", "Amt Neubukow-Salzhaff", "MV", (_no13(
        "/portal/dokumenteplus-900000329-25940.html?ordner=1&containerSort=0&schwelle_zuklappen=10&naviID=900000028&brotID=900000028",
        ausschluss=r"Fahrbibliothek"),)),
    Stelle("uchte-online.de", "Samtgemeinde Uchte", "NI", (_no13(
        "/portal/dokumenteplus-911000069-21590.html?ordner=1&containerSort=0&schwelle_zuklappen=10&naviID=911000184&brotID=911000184",
        bereich=_UCHTE),  # 29.11.2026: ohne die Kästen der Seitenleiste (Infobroschüre, Unterkunftsverzeichnis)
        # Welle 39 (29.11.2026): Nachbarordner „Ex-Post Transparenz“ (erteilte Aufträge)
        _no13("/portal/dokumenteplus-911000071-21590.html?ordner=1&containerSort=0&schwelle_zuklappen=10&naviID=911000184&brotID=911000184",
              art="vergabebekanntmachung", bereich=_UCHTE))),
))

VERWALTUNGSPORTAL = replace(VERWALTUNGSPORTAL, stellen=VERWALTUNGSPORTAL.stellen + (
    Stelle("amt-nord-ruegen.de", "Amt Nord-Rügen", "MV", (_vp("/seite/539611/bekanntmachung-vergabe.html"),)),
    Stelle("amt-slw.de", "Amt Seenlandschaft Waren", "MV", (_vp("/seite/271504/ausschreibungen-vergaben.html", ausschluss=_W13_WEG),)),
    # Mulda: „Information über Vergaben … beauftragtes Unternehmen“ (PDF gelesen 17.11.2026)
    Stelle("gemeinde-mulda.de", "Gemeinde Mulda/Sa.", "SN", (_vp("/seite/292714/vergabeinformation.html", art="vergabebekanntmachung", ausschluss=_W13_WEG),)),
    Stelle("hoerselberg-hainich.de", "Gemeinde Hörselberg-Hainich", "TH", (_vp("/seite/641884/ausschreibungen-vergaben.html", ausschluss=_W13_WEG.replace("Wärmeplanung|", "")),)),  # 02.12.2026: Vergabe der Wärmeplanung
    Stelle("remptendorf.de", "Gemeinde Remptendorf", "TH", (_vp("/seite/325880/ausschreibungen.html", ausschluss=_W13_WEG + r"|MVZ"),)),
))

HIRSCH_WOELFL = replace(HIRSCH_WOELFL, stellen=HIRSCH_WOELFL.stellen + (
    Stelle("kisslegg.de", "Gemeinde Kißlegg", "BW", (_hw("/buerger/gemeindeinfo-wirtschaft/gemeindeentwicklung/ausschreibungen"),)),
    # 03.12.2026: neuer Pfad (alter HTTP 404)
    Stelle("neckartailfingen.de", "Gemeinde Neckartailfingen", "BW", (_hwp("/gemeinde-wirtschaft-1/wirtschaft/ausschreibungen"),)),
    Stelle("rauenberg.de", "Stadt Rauenberg", "BW", (_hw("/buergerbuero-online/rathaus-aktuell/ausschreibungen"),)),
))

IONAS = replace(IONAS, stellen=IONAS.stellen + (
    Stelle("adenau.de", "Verbandsgemeinde Adenau", "RP", (_io13("/aktuelles/ausschreibungen/"),)),
    Stelle("poessneck.de", "Stadt Pößneck", "TH", (_io13("/verwaltung/veroeffentlichungen/ausschreibungen-und-vergabe/"),)),
    Stelle("pruem.de", "Verbandsgemeinde Prüm", "RP", (_io13("/aktuelles/ausschreibungen-vergaben/vergaben/", art="vergabebekanntmachung"),
                                                       # Befund 17.12.2026 (Rubrikenprüfung): die laufenden Ausschreibungen stehen nur auf der
                                                       # Übersichtsseite (Rubrik „…/ausschreibungen/<Jahr>/“ selbst leer), Detailseiten je Jahr
                                                       Liste("/aktuelles/ausschreibungen-vergaben/",
                                                             r"^/aktuelles/ausschreibungen-vergaben/ausschreibungen/\d{4}/[^/{]+/?$",
                                                             bereich=(r"<main\b", r"</main>")))),
))

WORDPRESS = replace(WORDPRESS, stellen=WORDPRESS.stellen + (
    Stelle("foeritztal.de", "Gemeinde Föritztal", "TH", (_wp13("/vergabeverfahren/"),), www=False),
    Stelle("schwaan.de", "Amt Schwaan", "MV", (_wp13("/ausschreibungen/", ausschluss=r"Terminvergabe"),)),
    Stelle("vgdormitz.de", "Verwaltungsgemeinschaft Dormitz", "BY", (_wp13("/vergabebekanntmachungen/", art="vergabebekanntmachung"),)),
))

TYPO3 = replace(TYPO3, stellen=TYPO3.stellen + (
    Stelle("amteggebek.de", "Amt Eggebek", "SH", (_t313("/verwaltung/ausschreibungen-und-bekanntmachungen/erfolgte-vergaben", art="vergabebekanntmachung"),)),
    Stelle("schoeningen.de", "Stadt Schöningen", "NI", (_t313("/wirtschaft/vergaben", art="vergabebekanntmachung"),)),  # 02.12.2026: alle Scans nennen das beauftragte Unternehmen
    Stelle("stuetzengruen.de", "Gemeinde Stützengrün", "SN", (_t313("/deutsch/buergerservice/aktuelles/ausschreibungen",
        # 29.11.2026: Amtsblätter und Formulare der Seitenleiste
        ausschluss=r"Gemeindeanzeiger|/GA_|Antrag_Umtausch|Hilfsangebot|OEffentlicher_Hinweis|Stuetzengruen_Flst"),)),
    Stelle("iserlohn.de", "Stadt Iserlohn", "NW", (_t313("/veroeffentlichungen/oeffentliche-ausschreibungen", ausschluss=r"^Beabsichtigte Auftragsvergaben Beabsichtigte"),)),
    Stelle("soest.de", "Stadt Soest", "NW", (_t313("/politik-verwaltung/ausschreibungen"),)),
    Stelle("agethorst.de", "Amt Schenefeld", "SH", (_t313("/nachrichten/kategorie-62", folgeseiten=True),
                                                         _t313("/nachrichten/kategorie-27", art="vergabebekanntmachung", folgeseiten=True))),
))

# --- Welle 14 (17.11.2026): eigene Vergabeseiten aus den Beschafferprofilen des Datenservice und Vergabeseiten des
# Kommunal-Scans ohne CMS-Familie ---------------------------------------------------------------------------------------
# Fundorte: Feld ``buyerProfileURL`` der Monatsexporte (organisation.csv, 12/2022–11/2026, 2.350 nicht gecrawlte Hosts;
# die meisten Profile verweisen nur auf eine Plattform) und die gecachten Vergabeseiten der Wellen 12/13 mit eigenen
# Links (Detailseiten bzw. PDFs), deren CMS zu keiner Familie gehört. Je Stelle eine eigene Kennung (wie Kiel, Überlingen).

WOLFSBURG = Familie(
    kennung="wolfsburg-ausschreibungen",
    stellen=(Stelle("wolfsburg.de", "Stadt Wolfsburg", "NI", (Liste(
        "/ausschreibungen", r"^/-/media/wolfsburg/statistik_daten_fakten/ausschreibungen/.+\.pdf$"),)),),
    inhalt=("//main", "//body"),
)

REGION_HANNOVER = Familie(
    kennung="region-hannover-ausschreibungen",
    stellen=(Stelle("hannover.de", "Region Hannover", "NI", (Liste(
        "/Leben-in-der-Region-Hannover/Verwaltungen-Kommunen/Bekanntmachungen-Ausschreibungen/%C3%96ffentliche-Ausschreibungen/Ausschreibungen-der-Region-Hannover",
        # je Eintrag ein Vorschaubild-Link (Text „© RH“, vor der Überschrift) und „Download“ hinter der Überschrift: es gilt
        # der Download-Link mit der Überschrift davor
        r"^/content/download/\d+/file/.+\.pdf$", art="auftragsbekanntmachung", kontext="ueberschrift", ausschluss=r"©"),
        # 24.11.2026 (Ex-post gleichberechtigt): Nachbarseite „Ex-Post-Transparenz“, gleiches Muster, PDFs „Bekanntmachung
        # vergebener Auftrag“ nach § 30 UVgO bzw. § 20 Abs. 3 VOB/A (6 am 24.11.)
        Liste("/Leben-in-der-Region-Hannover/Verwaltungen-Kommunen/Bekanntmachungen-Ausschreibungen/%C3%96ffentliche-Ausschreibungen/Ex-Post-Transparenz",
              r"^/content/download/\d+/file/.+\.pdf$", art="vergabebekanntmachung", kontext="ueberschrift", ausschluss=r"©"),)),),
    inhalt=("//main", "//body"),
)

ERFURT = Familie(
    kennung="erfurt-ausschreibungen",
    stellen=(Stelle("erfurt.de", "Landeshauptstadt Erfurt", "TH", tuple(
        Liste(f"/ef/de/leben/beruf/ausschreibungen/{k}/index.html", rf"^/ef/de/leben/beruf/ausschreibungen/{k}/\d+\.html$", art=a)
        for k, a in (("vob", "auftragsbekanntmachung"), ("vol", "auftragsbekanntmachung"), ("vof", "auftragsbekanntmachung"),
                     ("ibv", "vorinformation"))) + (
        # 24.11.2026 (Ex-post gleichberechtigt): „Zuschlag“ – vier Tabellen vergebener Aufträge (BAB/FVB Bau, BAL/FVL
        # Lieferung und Dienstleistung) ohne Links, je Zeile Vergabe-Nr., Maßnahme, Leistung, Ort, beauftragtes
        # Unternehmen, Veröffentlichung (91 Zeilen am 24.11.)
        Liste("/ef/de/leben/beruf/ausschreibungen/zuschlag/index.html", r"^$", art="vergabebekanntmachung", zeilen=True,
              ordnung_muster=((r"^[A-Z]{2}B\b", "VOB/A"), (r"^[A-Z]{2}L\b", "UVgO"))),)),),
    inhalt=("//main", "//*[@id='main']", "//body"),
)

ARNSTADT = Familie(
    kennung="arnstadt-vergaben",
    stellen=(Stelle("arnstadt.de", "Stadt Arnstadt", "TH", (Liste(
        # alle PDFs der Liste sind Informationen über vergebene Aufträge (§ 30 UVgO, § 20 Abs. 3 VOB/A; drei gelesen
        # 17.11.2026); Ausschreibungen laufen über evergabe.de
        "/stadt-verwaltung/ausschreibungen/leistungen", r"^/fileadmin/.+\.pdf$", "vergabebekanntmachung", ausschluss=r"Leitfaden"),)),),
    inhalt=("//main", "//body"),
)

NEUMUENSTER = Familie(
    kennung="neumuenster-vergaben",
    stellen=(Stelle("neumuenster.de", "Stadt Neumünster", "SH", (Liste(
        "/verwaltung-politik/bekanntmachungen/ausschreibungenvergaben",
        r"^/verwaltung-politik/bekanntmachungen/ausschreibungenvergaben/[a-z-]+\?.*tx_intenderingcontracting",
        abfrage_behalten=r"/ausschreibungenvergaben/[a-z-]+$",
        # TYPO3-Erweiterung „intendering contracting“: vergebene Aufträge (pi5) und beabsichtigte beschränkte
        # Ausschreibungen (pi3, Information nach § 20 Abs. 4 VOB/A)
        art_muster=((r"vergebener-auftrag", "vergabebekanntmachung"), (r"beschraenkte-ausschreibung", "vorinformation"))),)),),
    inhalt=("//main", "//body"),
    titel_aus_liste=True,  # die Detailseite nennt in der Überschrift nur die Maßnahme, die Liste auch die Leistung
)

LK_AURICH = Familie(
    kennung="landkreis-aurich-ausschreibungen",
    stellen=(Stelle("landkreis-aurich.de", "Landkreis Aurich", "NI", (Liste("/ausschreibungen/", r"^/ausschreibungen/[a-z0-9-]+/$"),)),),
    inhalt=("//main", "//body"),
)

GRABOW = Familie(
    kennung="grabow-vergaben",
    # Amt Grabow (Vergaben für die amtsangehörigen Gemeinden); auf derselben Seite Förderhinweise (Kofinanzierung,
    # Zuwendungen, LEADER-Projekte), die keine Vergaben sind. Die Art steht im Titel: „durchgeführte“ bzw. „erteilte“
    # vor „beabsichtigte“ (Brunow 2024: Adresse „…beabsichtigte…“, Titel „über eine durchgeführte Beschränkte Ausschreibung“)
    # (das Muster gilt für den entschlüsselten Pfad: „…-nach-§-20-abs-3-…“)
    stellen=(Stelle("grabow.de", "Amt Grabow", "MV", (Liste("/vergaben/", r"^/(?:information|bekanntmachung|ex-)[^/]+/?$",
                                                            ausschluss=r"Anteilsfinanzierung|Kofinanzierung|^Bekanntmachung LEADER|F[öo]rderung|Zuwendung|Fonds",
                                                            tote_links_aus_liste=True,  # zwei Beiträge von 2019 mit toter Adresse
                                                            # „… beabsichtigte … mit Zusatz (zur) Auftragsvergabe“ bzw. „mit Ergänzung der
                                                            # Information über erteilte Aufträge“: nachträglich um die Vergabe ergänzt
                                                            art_muster=((r"durchgef[üu]hrte|erteilte|Erteilung|vergebene|über die Vergabe|Zusatz (?:zur )?Auftragsvergabe",
                                                                         "vergabebekanntmachung"),
                                                                        (r"beabsichtigt|geplante", "vorinformation"),
                                                                        (r"Öffentliche Ausschreibung der", "auftragsbekanntmachung"))),)),),
    inhalt=("//main", "//article", "//body"),
)

WACHTBERG = Familie(
    kennung="wachtberg-ausschreibungen",
    stellen=(Stelle("wachtberg.de", "Gemeinde Wachtberg", "NW", (Liste("/aktuelles/ausschreibungen/", r"^/aktuelles/ausschreibungen/.+\.pdf$"),)),),
    inhalt=("//main", "//body"),
)

HELMSTEDT = Familie(
    kennung="helmstedt-vergaben",
    stellen=(Stelle("stadt-helmstedt.de", "Stadt Helmstedt", "NI", (Liste(
        "/rathaus/ausschreibungen-bekanntmachungen/veroeffentl-von-auftragsvergaben.html", r"/Bekanntmachung_Auftrag[^/]*\.pdf$",
        art="vergabebekanntmachung", titel_aus_datei=r"^Bekanntmachung Auftrags(?:vergabe|erteilung)\s+"),)),),
    inhalt=("//main", "//body"),
)

# --- Welle 15 (19.11.2026): Rechercheliste des Auftraggeber-Abgleichs (Klasse-A-Kommunen ohne Treffer in der Datenbank,
# nach den Umstufungen vom 18. und 19.11.2026) ------------------------------------------------------------------------
# Alle 657 Vergabeseiten abgerufen und nach Einträgen mit Vergabebezug bewertet; angebunden sind eigene Listen mit
# mindestens fünf Einträgen. Nicht angebunden: Lauenburg/Elbe, Geeste, Altenholz, VG Hohe Rhön, Kahl a.Main (weniger als
# fünf Einträge; Kahl lässt Vergaben nur drei Monate stehen), Gummersbach (Listen per Skript nachgeladen),
# Barßel, Gablingen, Pfaffenhofen, Warthausen, Enzklösterle, Amt Malchow und Amt Lenzen (amtliche Bekanntmachungen aller
# Art), Neustadt in Sachsen und Altenberg (Verweis auf Plattformen), Samtgemeinde Nenndorf (Unterseiten je Jahr und
# Gemeinde), Laufach (Art nur in Absätzen über den Listen). Seiten bestehender Familien (iKISS, NOLIS, TYPO3, IONAS,
# Hirsch & Wölfl, Verwaltungsportal, cEasy) sind hier nicht nachgetragen.
_A, _V, _P = "auftragsbekanntmachung", "vergabebekanntmachung", "vorinformation"

LK_NORDHAUSEN = Familie(
    kennung="landkreis-nordhausen-ausschreibungen",
    # Contao-Nachrichtenliste; Verpachtungen, Taxi-Konzessionen und der Hinweis zum Download derselben Liste sind keine
    # Beschaffungen
    stellen=(Stelle("landkreis-nordhausen.de", "Landkreis Nordhausen", "TH", (Liste(
        "/ausschreibungen", r"^/ausschreibungen-details/[^/]+$", ausschluss=r"Verpachtung|Gastronomie|Taxi|Hinweise zum Download"),), www=False),),
    inhalt=("//main", "//body"),
    titel_aus_liste=True,
    datei_parameter="file",
)

# 03.12.2026: Die OpenCms-Rubriken (je Rubrik eine Seite mit Kästen und PDFs unter /export/sites/amtzuessow/download/) sind
# seit dem IT-Sicherheitsvorfall beim Internetdienstleister weg (HTTP 404). Die Ersatz-Website (WordPress) führt alle
# Bekanntmachungen als Beiträge unter /bekanntmachungen/ mit Folgeseiten (?query-31-page=n); Vergaben heißen
# „Gemeinde …: Maßnahme – erfolgte Vergabe“. Die PDFs der Beiträge liegen auf zuessow.sfaw.de, der Host antwortet nicht →
# der Beitrag (Titel, „Veröffentlicht am“) ist die Bekanntmachung. Die ``<h1>`` ist der Name der Website.
_ZU_AG = r"^((?:Stadt|Gemeinde|Amt)\s[^:–]+?)\s*(?::|\s[-–]\s)"  # „Gemeinde Bandelin: …“, „Stadt Gützkow - …“, „Gemeinde Gribow – …“
AMT_ZUESSOW = Familie(
    kennung="amt-zuessow-vergaben",
    stellen=(Stelle("amt-zuessow.de", "Amt Züssow", "MV", (Liste(
        "/bekanntmachungen/", r"^/bekanntmachungen/[^/]*(?:vergabe|ausschreibung|binnenmarkt|ex-ante)[^/]*/?$",
        art_muster=((r"erfolgte[- ]vergabe|vergebene", _V), (r"beabsichtigt|ex-ante|binnenmarkt", _P)),
        auftraggeber_titel=_ZU_AG, titel_quelle="//h2[contains(@class, 'entry-title')]",
        folgeseite_muster=r'href="([^"]*query-31-page=\d+)"[^>]*wp-block-query-pagination-next',
        datum_detail=r"Veröffentlicht am\s+(\d{1,2}\.\s*[A-Za-zÄäÖöÜü]+\s+\d{4})"),)),),
    inhalt=("//main", "//body"),
)

# Joomla mit ZOO: Kategorien mit Einträgen „JJJJ-MM-TT: Maßnahme - Gewerk“, Detailseite mit dem PDF als Download.
# „Freihändige Vergaben“ sind Ex-ante-Veröffentlichungen, „Veröffentlichung von Aufträgen“ Ex-post (je ein PDF gelesen
# 19.11.2026)
_NH = "/de/rathaus/verwaltung/ausschreibungen/"
NORDENHAM = Familie(
    kennung="nordenham-ausschreibungen",
    stellen=(Stelle("nordenham.de", "Stadt Nordenham", "NI", (
        Liste(_NH + "category/freihaendige-vergaben", rf"^{_NH}item/[^/]+$", _P),
        Liste(_NH + "category/veroeffentlichung-von-auftraegen", rf"^{_NH}item/[^/]+$", _V))),),
    inhalt=("//main", "//body"),
    titel_aus_liste=True,
    datei_links=r"[?&]task=callelement&.*method=download",
)

# Amt Dänischenhagen: Nachrichten des Amts; vergebene Aufträge als Meldungen „Vergebener Auftrag - <Gemeinde> - …“
DAENISCHENHAGEN = Familie(
    kennung="amt-daenischenhagen-vergaben",
    stellen=(Stelle("amt-daenischenhagen.de", "Amt Dänischenhagen", "SH", (Liste(
        "/amt_daenischenhagen/Verwaltung/Aktuelles%20und%20Bekanntmachungen/",
        r"^/amt_daenischenhagen/Verwaltung/Aktuelles und Bekanntmachungen/Vergebener Auftrag[^/]*/$", _V),)),),
    inhalt=("//main", "//body"),
    titel_aus_liste=True,  # die Links liefern teils das PDF, teils eine Seite mit Symbol vor der Überschrift
)

# Eggenstein-Leopoldshafen (cEasy, aber Dateilinks statt Nachrichten wie bei ``kommunal-ceasy-bw``): Rubriken als
# Akkordeon (öffentliche Ausschreibungen, beabsichtigte beschränkte Ausschreibungen, vergebene Aufträge); Dateien über
# ``/ceasy/resource/?id=…&download=1``
EGG_LEO = Familie(
    kennung="egg-leo-ausschreibungen",
    stellen=(Stelle("egg-leo.de", "Gemeinde Eggenstein-Leopoldshafen", "BW", (Liste(
        "/willkommen/Aktuelles/Ausschreibungen", r"^/ceasy/resource/\?(?:.*&)?id=\d+", kontext="ueberschrift_art", akkordeon=True,
        id_parameter="id", datei_pfad="/ceasy/resource/?id={id}&download=1",
        art_muster=((r"Vergebene Auftr|abgeschlossen", _V), (r"Beabsichtigte", _P), (r"Öffentliche Ausschreibungen", _A))),)),),
    inhalt=("//main", "//body"),
)

# Amt Barth (TYPO3-Nachrichten): Ausschreibungsankündigungen, binnenmarktrelevante Aufträge und Informationen zur
# Auftragsvergabe; die Gemeinde steht am Ende des Titels, die Detailseite nennt Datum und verlinkt die PDFs
AMT_BARTH = Familie(
    kennung="amt-barth-ausschreibungen",
    stellen=(Stelle("amt-barth.de", "Amt Barth", "MV", (Liste(
        "/bekanntmachungen/ausschreibungen-und-vergaben/",
        r"^/bekanntmachungen/oeffentliche-bekanntmachungen-der-amtsangehoerigen-gemeinden/anzeige/[^/]+/\d+/$",
        # „Binnenmarktrelevante Aufträge“: Ausschreibungsankündigung und Ex-ante-Veröffentlichung (Detailseite gelesen 19.11.2026)
        art_muster=((r"Auftragsvergabe|Zuschlag|vergeben", _V), (r"Ausschreibungsank[üu]ndigung|Ank[üu]ndigung|beabsichtigt|Binnenmarktrelevant", _P)),
        auftraggeber_titel=r"\s[-–]\s((?:Stadt|Gemeinde|Amt)\s[^-–]+?)\s*$"),)),),
    inhalt=("//main", "//body"),
    titel_aus_liste=True,
)

# Samtgemeinde Bothel (Contao): Ex-post-Transparenz nach § 20 VOB/A als Dateiliste; die Links ``…html?file=files/…pdf``
# gelten relativ zu ``<base href>``, abgerufen wird die Datei direkt unter ``/files/…``
BOTHEL = Familie(
    kennung="bothel-vergaben",
    stellen=(Stelle("bothel.de", "Samtgemeinde Bothel", "NI", (Liste(
        "/stichwortverzeichnis-116/information-gemaess-20-voba.html", r"information-gemaess-20-voba\.html\?file=files/.+\.pdf", _V,
        id_parameter="file", datei_pfad="/{id}"),
        # Welle 39 (29.11.2026): dasselbe für Liefer- und Dienstleistungen
        Liste("/stichwortverzeichnis-116/information-gemaess-30-uvgo.html", r"information-gemaess-30-uvgo\.html\?file=files/.+\.pdf", _V,
              id_parameter="file", datei_pfad="/{id}"))),),
    inhalt=("//main", "//body"),
)

# Kommunen in Baden-Württemberg mit dem CMS der Mastertemplates (Dateien ``/site/<Site>/get/documents_E<n>/…``, die
# Kennung ist je Datei fest, am 19.11.2026 zweimal gleich abgerufen); robots.txt verlangt 30 s Abstand
_DV = r"^/site/{site}/get/documents_E-?\d+/.+\.pdf$"
_HA = "/rathaus-und-service/politik-und-verwaltung/ausschreibungen/"
_RU = "/rathaus+_+service/gemeindeverwaltung/ausschreibungen/"
DVV_DOKUMENTE = Familie(
    kennung="kommunal-dvv-dokumente",
    stellen=(
        # „TT.MM.JJJJ: <Verfahren>_<Gegenstand>“ im Absatz; Auftragserteilungen und Informationen nach VOB/A daneben
        Stelle("kuenzelsau.de", "Stadt Künzelsau", "BW", (Liste(
            "/rathaus+und+buergertheke/oeffentliche+ausschreibungen", _DV.format(site="Kuenzelsau"), kontext="p", unterstrich=True,
            art_muster=((r"Auftragserteilung|Information nach VOB", _V), (r"Vorank[üu]ndigung|beabsichtigt", _P))),)),
        # Rust: Linktext immer „Bekanntmachung der Auftragsvergabe“, das Gewerk steht in der Überschrift darüber (der
        # Dateiname ist teils nur ein Datum)
        Stelle("rust.de", "Gemeinde Rust", "BW", (
            Liste(_RU + "ausschreibungen+nach+vob", _DV.format(site="Rust"), _A),
            Liste(_RU + "auftragsvergaben", _DV.format(site="Rust"), _V, kontext="ueberschrift"))),
        Stelle("haslach.de", "Stadt Haslach im Kinzigtal", "BW", tuple(
            Liste(_HA + pfad, _DV.format(site="Haslach-2024"), art)
            for pfad, art in (("Oeffentliche+Ausschreibungen", _A), ("beschraenkte-ausschreibungen", _P),
                              ("zuschlagserteilung-nach-beschraenkter-ausschreibung", _V)))),
        # Mosbach: Akkordeon „Vorinformationen“ und „vergebene Aufträge“, die Rubrik steht im Dateiordner; die
        # Ausschreibungen selbst laufen über vergabe.vmstart.de (Plattform, nicht hier)
        Stelle("mosbach.de", "Große Kreisstadt Mosbach", "BW", (Liste(
            "/wirtschaft-und-entwicklung/ausschreibungen", _DV.format(site="Mosbach-2025"),
            art_muster=((r"/Vergebene Auftr", _V), (r"/Vorinformation", _P))),)),
    ),
    inhalt=("//main", "//*[@id='inhalt']", "//body"),
)

AICHHALDEN = Familie(
    kennung="aichhalden-ausschreibungen",
    stellen=(Stelle("aichhalden.de", "Gemeinde Aichhalden", "BW", (Liste(
        "/aktuelles/Ausschreibungen-nach-VOB-und-VOL", r"^/resources/01 Website/Unterseiten/01 Aktuelles/Ausschreibungen/.+\.pdf$",
        unterstrich=True, art_muster=((r"/Ergebnisse der Ausschreibungen/", _V), (r"/Beschränkte Ausschreibungen/", _P))),)),),
    inhalt=("//main", "//body"),
)

# Samtgemeinde Jümme: eine Seite mit öffentlichen Ausschreibungen („<Maßnahme> – Bekanntmachung der Ausschreibung“),
# beabsichtigten beschränkten Ausschreibungen und beauftragten Verfahren; die Rubriken sind nur fett gesetzte Absätze, die
# beauftragten Verfahren tragen keinen Hinweis im Titel und stehen zuletzt
JUEMME = Familie(
    kennung="juemme-vergaben",
    stellen=(Stelle("juemme.de", "Samtgemeinde Jümme", "NI", (Liste(
        "/rathaus/rathaus-buergerinfo/vergabe", r"^/fileadmin/co_system/juemme/media/Editorial/PDF-Dokumente/.+\.pdf$", kontext="absatz",
        unterstrich=True, art_muster=((r"Beabsichtigt", _P), (r"Bekanntmachung der Ausschreibung", _A), (r".", _V))),)),),
    inhalt=("//main", "//body"),
)

# --- Welle 16 (19.11.2026): weitere Vergabeseiten der Rechercheliste Klasse A in bestehenden Familien ----------------
# Die Seiten der Welle-15-Abrufe, deren CMS zu einer angebundenen Familie gehört (Welle 15 hatte sie zurückgestellt).
# Die Art steht je Liste fest, wo die Seite nur eine Rubrik führt (je ein PDF gelesen 19.11.2026: Eppingen „Vergabe-
# bekanntmachung nach § 30 UVgO“ trotz Linktext „Auftragsbekanntmachung“, Meßstetten „Information nach § 20 Abs. 3
# VOB/A“, Puderbach „Vergabebekanntmachung … nach Zuschlagserteilung“, Ueckermünde „Information über einen vergebenen
# Auftrag“). Nicht angebunden: Ratekau und Giesen (iKISS, ``loadDocument.phtml`` antwortet unserem User-Agent mit HTTP
# 404 wie in Welle 13: Sperre, keine Umgehung), Amt Haddeby (Linktexte „hier klicken“, Dateien auch in der Navigation),
# Seiten mit Bekanntmachungen als Fließtext ohne Links (VG Vordereifel, Kernen, Immendingen, Schiltach, Kirchlinteln,
# Fronreute, Oststeinbek), Oberkochen (Sammel-PDF je Jahr), Sonnenstein (Dateien über wechselnde ``_hash``-Adressen).
_W16_GRUND = r"Grundst[üu]ck|Interessenbekundung|Verkauf|Verpachtung|Pacht\b"

HIRSCH_WOELFL = replace(HIRSCH_WOELFL, stellen=HIRSCH_WOELFL.stellen + (
    # „2026-11-03 Erneuerung Wasserleitung … (PDF-Dokument, …)“: Datum vorn ist die Veröffentlichung
    Stelle("haiterbach.de", "Stadt Haiterbach", "BW", (_hw("/verwaltung-service/aktuelles-presse/bauausschreibungen"),)),
    Stelle("nuertingen.de", "Stadt Nürtingen", "BW", (_hw("/stadt-nuertingen/rathaus/ausschreibungen/bekanntmachung-vergebener-auftraege", _V),)),
    # Eppingen: Vergabebekanntmachungen nach § 30 UVgO und § 20 Abs. 3 VOB/A, daneben eine Ankündigung nach § 20 Abs. 4
    Stelle("eppingen.de", "Stadt Eppingen", "BW", (Liste("/rathaus-verwaltung/stadtverwaltung-service/ausschreibungsverfahren", _HW,
                                                         art_muster=((r"Abs\.?\s*4\b", _P), (r".", _V)),
                                                         titel_vorspann=r"Auftragsbekanntmachung nach § 30 der Unterschwellenvergabeordnung zum Vergabeverfahren\s*"),)),
    # Freiamt: Ausschreibungsmodul mit Detailseiten (Linktext „Mehr erfahren“, Titel aus der Überschrift der Detailseite,
    # „Auftrag Status: offen“ bzw. vergeben, Gewerk und Submissionstermin)
    Stelle("freiamt.de", "Gemeinde Freiamt", "BW", (Liste("/buerger/de/rathaus-service/aktuelles/ausschreibungen",
                                                        r"^/buerger/de/rathaus-service/aktuelles/ausschreibungen/\d+/[^/]+$", bereich=(r"<main\b", r"</main>"),
                                                        titel_quelle=("//main//*[contains(@class,'hw_record__title')]",
                                                                      "//main//*[contains(@class,'hw_record__gewerk')]//*[contains(@class,'hw_iconlist__text')]"),
                                                        art_text=((r"Status:?\s*(?:vergeben|abgeschlossen|beauftragt)", _V), (r"Status:?\s*offen", _A))),)),
))

TYPO3 = replace(TYPO3, stellen=TYPO3.stellen + (
    Stelle("stadt-messstetten.de", "Stadt Meßstetten", "BW", (
        _t313("/rathaus-und-service/ausschreibungen-vergaben/vergaben", art=_V),
        _t313("/rathaus-und-service/ausschreibungen-vergaben/ausschreibungen", art=_A))),
    Stelle("lensahn.de", "Amt Lensahn", "SH", (_t313("/aktuelles/vergaben", art_muster=((r"Vergabemitteilung|Vergabebekanntmachung|Auftragsvergabe", _V),),
                                                     ausschluss=r"Verkauf|Datenschutz|Betroffenenauskunft"),)),
    # Amt Itzehoe-Land „erfolgte Vergaben“: Meldungen (Detailseiten, im CMS unter „Stellenausschreibungen“ abgelegt) und
    # PDFs „<Gemeinde> - Information über eine Beauftragung …“
    Stelle("amt-itzehoe-land.de", "Amt Itzehoe-Land", "SH", (Liste(
        "/verwaltung-und-politik/bekanntmachungen-und-ausschreibungen/erfolgte-vergaben",
        # 29.11.2026: die Folgeseiten 4 und 5 verweisen auch auf „Ausschreibung_Erteilung_eines_Auftrages“
        r"^/verwaltung-und-politik/karriere/stellenausschreibungen/[^/]+$"
        r"|^/fileadmin/Amt/Meldungen/Ausschreibung_(?:erfolgte_Vergaben|Erteilung_eines_Auftrages)/.+\.pdf$",
        _V, bereich=(r"<main\b", r"</main>"), folgeseiten=True),
        # Befund 17.12.2026 (Rubrikenprüfung): Nachbarrubrik „Ausschreibungen“ mit Meldungen als PDF („Heiligenstedten: LOS 1 - …“ =
        # VHB 113 „Information nach § 20 Abs. 4 VOB/A über eine beabsichtigte Beschränkte Ausschreibung“, obwohl im Ordner
        # „Ausschreibung_Erteilung_eines_Auftrages“; „Kaaks: … Mitteilung beabsichtigte Beschränkte Ausschreibung“; EU-Bekanntmachung
        # Kleve). „beabsichtigte“ im Dateinamen: Vorinformation; sonst die allgemeinen Regeln auf Titel und Listeneintrag (das PDF ist
        # Begleitdatei, sein Text entscheidet die Art nicht): Heiligenstedten damit Auftragsbekanntmachung
        Liste("/verwaltung-und-politik/bekanntmachungen-und-ausschreibungen/ausschreibungen", r"^/fileadmin/Amt/(?:Meldungen|News)/.+\.pdf$",
              art_muster=((r"beabsichtigte", _P),), bereich=(r"<main\b", r"</main>"), folgeseiten=True))),
))

IONAS = replace(IONAS, stellen=IONAS.stellen + (
    # Loitz: „<Maßnahme> TT.MM.JJJJ - Bekanntmachung Auftrag“ (vergeben) bzw. „… - <Gewerk>“ (Bekanntmachung der
    # Ausschreibung, PDF gelesen 19.11.2026); die Dateinamen tragen „bekanntmachung-auftrag“ bzw. „ueber-die-vergabe“
    Stelle("loitz.de", "Stadt Loitz", "MV", (_io13("/buergerservice/ausschreibungen/", datum_im_titel=True, ausschluss=r"Bieterverzeichnis",
                                                  art_muster=((r"bekanntmachung-auftrag|Bekanntmachung Auftrag|ueber-die-vergabe", _V), (r".", _A))),)),
    # Sögel: Detailseite mit allgemeiner Überschrift „Veröffentlichung Ex-Post Transparenz“, der Gegenstand steht im Link
    # zur Datei („Vergabebekanntmachung Anschaffung einer Netzersatzstromanlage“)
    Stelle("soegel.de", "Samtgemeinde Sögel", "NI", (_io13("/wirtschaft-und-bauen/ausschreibungen-auftraege/ex-post-transparenz/", art=_V,
                                                          titel_quelle="//main//a[contains(@class,'linklist-boxed__link')]"),)),
    # Puderbach: Vergabebekanntmachungen und VHB-Formblatt 341 („Information über eine Beauftragung“, PDF gelesen
    # 19.11.2026) nach Zuschlag, daneben Informationen über beabsichtigte Ausschreibungen; Ausschreibungen selbst laufen
    # über eine Plattform
    Stelle("puderbach.de", "Verbandsgemeinde Puderbach", "RP", (_io13("/rathaus-und-gemeinden/dienstleistungen-behoerden/ausschreibungen/",
                                                                      ausschluss=r"\.(?:jpe?g|png)\b|Bieterverzeichnis",
                                                                      art_muster=((r"beabsichtigt", _P), (r".", _V))),)),
))

_DV_PARAMS = r"^/site/{site}/get/params_E-?\d+_Dattachment/\d+/.+\.pdf$"  # Anhänge (Kennung je Datei fest, zweimal abgerufen 19.11.2026)
DVV_DOKUMENTE = replace(DVV_DOKUMENTE, stellen=DVV_DOKUMENTE.stellen + (
    # Tauberbischofsheim: „<Maßnahme> | <Gewerk> TT.MM.JJJJ“; Ordner „Vergaben“ mit „Nachinfo“ = vergebene Aufträge,
    # „Vorabinfo“/„Vorinformation“ = beabsichtigte beschränkte Ausschreibungen
    Stelle("tauberbischofsheim.de", "Stadt Tauberbischofsheim", "BW", (Liste(
        "/wirtschaft-und-infrastruktur/ausschreibungen-und-vergaben", _DV.format(site="Tauberbischofsheim-2025"), datum_im_titel=True,
        art_muster=((r"Nachinfo|vergeben|Zuschlag|beauftragt", _V), (r"Vorabinfo|Vorinformation|beabsichtigt|Vorank[üu]ndigung", _P))),)),
    Stelle("deizisau.de", "Gemeinde Deizisau", "BW", (Liste(
        "/start/engagierter+service/ausschreibung.html", _DV_PARAMS.format(site="Deizisau-Internet"), linktext_ohne_endung=True,
        art_muster=((r"beauftragt|vergeben|Zuschlag|_Auftrag_", _V),)),)),
    # Bötzingen: „Beschränke Ausschreibung …“ kündigt beschränkte Ausschreibungen an, „Baumaßnahme …“ nennt die vom
    # Gemeinderat vergebenen Aufträge (je ein PDF gelesen 19.11.2026)
    Stelle("boetzingen.de", "Gemeinde Bötzingen", "BW", (Liste(
        "/start/Aktuell/Ausschreibungen.html", _DV_PARAMS.format(site="Boetzingen"), ausschluss=r"Bewerberinformation|DSGVO",
        art_muster=((r"/Baumaßnahme|beauftragt|vergeben|Zuschlag", _V), (r"Beschr[äa]nk", _P))),), www=False),
))

WORDPRESS = replace(WORDPRESS, stellen=WORDPRESS.stellen + (
    Stelle("neubukow.de", "Stadt Neubukow", "MV", (_wp13("/vergaben/", art_muster=((r"Auftragsvergabe", _V),), ausschluss=r"Konzessionsvertrag"),)),
    # „341 …“ = VHB-Formblatt 341 „Information über eine Beauftragung“ (PDF gelesen 19.11.2026)
    Stelle("amt-dorfmecklenburg-badkleinen.de", "Amt Dorf Mecklenburg-Bad Kleinen", "MV", (_wp13(
        "/vergaben-ausschreibungen/", titel_vorspann=r"[–-]?\s*(?:341\b\s*[–-]?\s*)?", art_muster=((r"/341[-_]|\b341\b", _V),)),)),
))

VERWALTUNGSPORTAL = replace(VERWALTUNGSPORTAL, stellen=VERWALTUNGSPORTAL.stellen + (
    Stelle("amtlubmin.de", "Amt Lubmin", "MV", (replace(_vp("/seite/368208/bk-ausschreibungen-vergaben.html", ausschluss=_W13_WEG),
        links=_VP.replace("pdf", "(?:pdf|docx)")),)),  # 02.12.2026: eine Vergabe als DOCX
    Stelle("eschede.de", "Gemeinde Eschede", "NI", (_vp("/seite/419032/ex-post-ver%C3%B6ffentlichungen.html", art=_V),)),
))

NOLIS = replace(NOLIS, stellen=NOLIS.stellen + (
    # Ueckermünde: nur der Teil „Erfolgte Auftragserteilungen“ (darüber stehen „Aktuelle Ausschreibungen/ Vergaben“, am
    # 19.11.2026 nur Grundstücksverkäufe ohne Dateien)
    Stelle("ueckermuende.de", "Stadt Seebad Ueckermünde", "MV", (_no("/buerger-service/aktuelles/ausschreibungen-vergaben/", _V, kontext="ueberschrift_absatz",
                                                                     bereich=(r"Erfolgte Auftragserteilungen", r"</main>"), ausschluss=_W16_GRUND),)),
    # Kirchdorf: Ex-post und Ex-ante als Pressemitteilungen (``/portal/pressemitteilungen/…``, „Pressemitteilung vom …“);
    # die ``<h1>`` der Detailseite ist der Name der Samtgemeinde, der Titel kommt aus der Liste
    Stelle("kirchdorf.de", "Samtgemeinde Kirchdorf", "NI", tuple(
        Liste(f"/rathaus/aktuelles/auftragsvergaben/{rubrik}/", r"^/portal/pressemitteilungen/[^/]+\.html$", art, bereich=(r"<main\b", r"</main>"),
              titel_quelle="liste")
        for rubrik, art in (("ex-post", _V), ("ex-ante", _P)))),
))

# --- Welle 18 (20.11.2026): Vergabeseiten mit wenigen Einträgen ------------------------------------------------------
# Nutzerauftrag: keine Mindestzahl an Einträgen. Die 306 Seiten der Welle-15-Abrufe, die das Bewertungsskript mit 1–4
# Treffern einsortiert hatte, sind einzeln gesichtet (``docs/sichtung-welle18.tsv``); hier die Seiten mit Dateilinks bzw.
# Detailseiten in angebundenen Familien. Allgemeine Regeln: Art nach Überschrift, Adresse oder Linktext (beabsichtigte
# Vergaben zuerst, dann vergebene Aufträge), Ausschluss von Verwaltungsdateien (Organigramm, Ortsplan, Satzungen …).
_W18_ART = ((r"beabsichtigt|Ex[-\s_]*Ante|Vorinformation|Ank(?:ü|ue|u)ndigung|Vorabinfo|§\s*20\s*(?:Abs(?:atz|\.)?\s*)?\(?4\b|_20_Abs_?4", _P),
            (r"vergebene|über vergeben|erfolgte Vergabe|durchgeführte Vergabe|Ex[-\s_]*Post|Zuschlag|Auftragserteilung|Auftragsvergabe(?!n)"
             r"|Erteilung eines Auftrag|Erteilte|Beauftragung|beauftragte[sn]? Unternehmen|Vergabemeldung|Bekanntmachung[-_\s]der[-_\s]Vergabe"
             r"|Bieterinformation|verg_Auftr|im Nachgang der Vergabe|nach[-_\s]Zuschlag|§\s*20\s*Abs(?:atz|\.)?\s*3|_20_Abs_?3|§\s*30\s*(?:Abs\.\s*1\s*)?UVgO", _V))
_W18_WEG = (_W13_WEG + r"|Organigramm|Telefonverzeichnis|Ortsplan|Ehrenb[üu]rger|Karriere|Senioren|Satzung|Frauenberatung|Bewerber"
            r"|Interessenbekundung|Projektdokumentation|Lärmaktionsplan|^Abbildungen$|^Anlagen$")


def _w18(k: dict) -> dict:
    k.setdefault("kontext", "ueberschrift_art")
    k.setdefault("art_muster", _W18_ART)
    k["ausschluss"] = f"{_W18_WEG}|{k['ausschluss']}" if k.get("ausschluss") else _W18_WEG
    return k


def _t318(pfad: str, **k) -> Liste:
    return _t313(pfad, **_w18(k))


def _wp18(pfad: str, **k) -> Liste:
    return _wp13(pfad, **_w18(k))


def _vp18(pfad: str, **k) -> Liste:
    return _vp(pfad, **_w18(k))


def _hw18(pfad: str, **k) -> Liste:
    k.setdefault("art_muster", _W18_ART + _HW_ART)
    return Liste(pfad, _HW, **_w18(k))


def _io18(pfad: str, **k) -> Liste:
    return _io13(pfad, **_w18(k))


def _no18(pfad: str, **k) -> Liste:
    return _no(pfad, **_w18(k))


def _ik18(pfad: str, **k) -> Liste:
    return _ik_detail(pfad, **_w18(k))


TYPO3 = replace(TYPO3, stellen=TYPO3.stellen + (
    Stelle("kleinblittersdorf.de", "Gemeinde Kleinblittersdorf", "SL", (_t318("/nachrichten-aktuelles/ausschreibungen-vergabe", titel_nachspann=r"\s*Datei öffnen$"),)),
    Stelle("groemitz.eu", "Gemeinde Ostseebad Grömitz", "SH", (_t318("/verwaltungsgemeinschaft-und-rathaus/informationen-bekanntmachungen/ausschreibungen-auftragsvergabe"),)),
    Stelle("aglasterhausen.de", "Gemeinde Aglasterhausen", "BW", (_t318("/rathaus-service/aktuelles-ausschreibungen/bekanntmachungen-ausschreibungen",
                                                                       ausschluss=r"VS265|Offenlage|Abschlussbericht|^Anlage|Bebauungsplan|Hausener_Strasse"),)),
    Stelle("wittnau.de", "Gemeinde Wittnau", "BW", (_t318("/rathaus-service/aktuelles/ausschreibungen-und-vergaben"),)),
    Stelle("hausach.de", "Stadt Hausach", "BW", (_t318("/wirtschaft-gewerbe/ausschreibungen"),)),
    Stelle("illingen-enzkreis.de", "Gemeinde Illingen", "BW", (_t318("/wirtschaft-bauen/ausschreibungen-vergabe/oeffentliche-ausschreibungen-1/"),), www=False),
    # Meinerzhagen: Titel „Ex-Post Veröffentlichung …“ gilt vor dem Dateinamen („Ex-Ante_Gehweg_Korbecke.pdf“)
    Stelle("meinerzhagen.de", "Stadt Meinerzhagen", "NW", (_t318("/aktuelle-infos/vergaben", art_muster=((r"Ex-Post", _V), (r"Ex-Ante", _P))),)),
    Stelle("much.de", "Gemeinde Much", "NW", (_t318("/oeffentliche-ausschreibungen", akkordeon=True),)),
    Stelle("rathaus.bad-sassendorf.de", "Gemeinde Bad Sassendorf", "NW", (_t318("/rathaus-politik/aktuelles/ausschreibungen-auftragsvergaben/vergebene-auftraege", art=_V),), www=False),
    Stelle("reute.de", "Gemeinde Reute", "BW", (_t318("/rathaus-service/ausschreibungen-und-vergabe-nach-vob-und-vol"),)),
    # Triberg: Tabellenzeile „Download | Datum | Titel“ (Linktext nur „Download“)
    Stelle("triberg.de", "Stadt Triberg", "BW", (
        _t318("/stadt-triberg/rathaus-gemeinderat/ausschreibungen/beschraenkte-ausschreibungen", kontext="tr"),
        # Welle 39 (29.11.2026): Nachbarseite mit den Zuschlägen (Altbestand 2020–2023), letzte Spalte die Dateigröße
        _t318("/stadt-triberg/rathaus-gemeinderat/ausschreibungen/zuschlagserteilung-nach-beschraenkter-ausschreibung", kontext="tr", art=_V,
              titel_nachspann=r"\s*\|?\s*[\d.,]+\s*[kM]B\s*$"))),
    Stelle("blankenheim.de", "Gemeinde Blankenheim", "NW", (_t318("/de/ausschreibung"),)),
    Stelle("frittlingen.de", "Gemeinde Frittlingen", "BW", (_t318("/de/rathaus/verwaltung/ausschreibungen-hoch-und-tiefbau"),)),
    Stelle("illmensee.de", "Gemeinde Illmensee", "BW", (_t318("/rathaus-service/oeffentliche-ausschreibung"),)),
    Stelle("amt-geltingerbucht.de", "Amt Geltinger Bucht", "SH", (_t318("/aktuelles/vergabe-oeffentlicher-auftraege"),)),
    Stelle("bestwig.de", "Gemeinde Bestwig", "NW", (_t318("/verwalten/verwaltung/ausschreibung"),), www=False),
    Stelle("satteldorf.de", "Gemeinde Satteldorf", "BW", (_t318("/gemeinde/ausschreibungen", kontext="ueberschrift"),)),
    Stelle("schwanau.de", "Gemeinde Schwanau", "BW", (_t318("/rathaus-verwaltung/oeffentliche-ausschreibungen"),)),
    Stelle("simonswald.de", "Gemeinde Simonswald", "BW", (_t318("/de/gemeinde-simonswald/informationen/ausschreibungen-nach-vob-uvgo-vgv"),)),
))

WORDPRESS = replace(WORDPRESS, stellen=WORDPRESS.stellen + (
    Stelle("grossneuhausen.de", "Gemeinde Großneuhausen", "TH", (_wp18("/ausschreibungen/"),), www=False),
    Stelle("wiefelstede.de", "Gemeinde Wiefelstede", "NI", (_wp18("/wirtschaft-bauen-umwelt/auftragsvergaben/"),), www=False),
    Stelle("gemeinde-geratal.de", "Gemeinde Geratal", "TH", (_wp18("/auftragsvergaben/", art=_V),)),
    Stelle("lohmen-sachsen.de", "Gemeinde Lohmen", "SN", (_wp18("/ausschreibungen/", kontext="p"),)),
    Stelle("nottertal-heilingerhoehen.de", "Stadt Nottertal-Heilinger Höhen", "TH", (_wp18("/ausschreibungen-kategorie/ausschreibungen-und-vergabe/"),)),
    Stelle("wittichenau.de", "Stadt Wittichenau", "SN", (_wp18("/ausschreibungen/"),), www=False),
    Stelle("mohlsdorf-teichwolframsdorf.de", "Gemeinde Mohlsdorf-Teichwolframsdorf", "TH", (_wp18("/verwaltung/ausschreibungen/"),)),
))

VERWALTUNGSPORTAL = replace(VERWALTUNGSPORTAL, stellen=VERWALTUNGSPORTAL.stellen + (
    Stelle("lychen.de", "Stadt Lychen", "BB", (_vp18("/seite/323223/ausschreibungen.html"),)),
    Stelle("heiligkreuzsteinach.de", "Gemeinde Heiligkreuzsteinach", "BW", (_vp18("/seite/803509/ausschreibungen.html"),)),
    Stelle("schleusingen.de", "Stadt Schleusingen", "TH", (_vp18("/seite/662338/%C3%B6ffentliche-auftragsvergaben.html"),)),
    Stelle("amt-laage.de", "Amt Laage", "MV", (_vp18("/seite/541483/auftragsvergaben.html"),)),
    Stelle("stadt-eisfeld.de", "Stadt Eisfeld", "TH", (_vp18("/seite/569723/ausschreibungen.html"),)),
    Stelle("mundelsheim.de", "Gemeinde Mundelsheim", "BW", (_vp18("/seite/600224/ausschreibungen.html"),)),
    Stelle("amt-rantzau.de", "Amt Rantzau", "SH", (_vp18("/seite/68628/vergabeinformationen.html", art=_V),)),
    Stelle("amt-seelow-land.de", "Amt Seelow-Land", "BB", (_vp18("/seite/326133/vergabebekanntmachungen.html"),)),
    Stelle("krayenberggemeinde.de", "Krayenberggemeinde", "TH", (_vp18("/seite/524771/ausschreibungen-vergaben.html"),)),
    Stelle("vg-dornburg-camburg.eu", "Verwaltungsgemeinschaft Dornburg-Camburg", "TH", (_vp18("/seite/411135/vergaben.html"),)),
))

HIRSCH_WOELFL = replace(HIRSCH_WOELFL, stellen=HIRSCH_WOELFL.stellen + (
    Stelle("eichstetten.de", "Gemeinde Eichstetten am Kaiserstuhl", "BW", (_hw18("/unsere-gemeinde/gemeinde-eichstetten/oeffentliche-ausschreibungen-und-vergaben",
                                                                                  kontext="ueberschrift", ausschluss=r"ASVG|Agrarstruktur"),)),
    Stelle("gemeindegrafenau.de", "Gemeinde Grafenau", "BW", (_hw18("/rathaus-buergerservice/ausschreibungen"),)),
    Stelle("kupferzell.de", "Gemeinde Kupferzell", "BW", (_hw18("/wirtschaft-handel/bekanntmachungen-ueber-oeffentliche-ausschreibungen"),)),
    Stelle("hettingen.de", "Stadt Hettingen", "BW", (_hw18("/stadt-gestalten/bekanntmachungen/ausschreibungen-vergaben"),)),
    Stelle("kraichtal.de", "Stadt Kraichtal", "BW", (_hw18("/wirtschaft-bauen/ausschreibungen-vergaben"),)),
    Stelle("oberreichenbach.de", "Gemeinde Oberreichenbach", "BW", (_hw18("/bauen-gewerbe/bauvergaben/oeffentliche-ausschreibungen/seite-1/suche-none",
                                                                         titel_vorspann=r"Hier können Sie sich die Ausschreibung:?\s*", titel_nachspann=r"\s+anschauen$"),)),
    Stelle("ochsenhausen.de", "Stadt Ochsenhausen", "BW", (_hw18("/rathaus-service/ausschreibungen-vergaben"),)),
    Stelle("vellberg.de", "Stadt Vellberg", "BW", (_hw18("/rathaus-gemeinderat/vellberg-informiert/vergaben"),)),
    Stelle("langenbrettach.de", "Gemeinde Langenbrettach", "BW", (_hw18("/leben-wohnen/bauen/beschraenkte-ausschreibungen", kontext="ueberschrift"),)),
))

IONAS = replace(IONAS, stellen=IONAS.stellen + (
    Stelle("meckenbeuren.de", "Gemeinde Meckenbeuren", "BW", (_io18("/de/rathaus-buergerservice/ausschreibungen/", art_muster=((r"/erteilte-auftraege/", _V),) + _W18_ART,
                                                                  titel_nachspann=r"\s*~$"),)),
    Stelle("merchweiler.de", "Gemeinde Merchweiler", "SL", (_io18("/wirtschaft-gewerbe/vergaben-beauftragungen/", art=_V),)),
    Stelle("wietmarschen.de", "Gemeinde Wietmarschen", "NI", (_io18("/wirtschaft-bauen/vergabewesen/"),)),
    Stelle("darss-fischland.de", "Amt Darß/Fischland", "MV", (_io18("/de/gemeinden/ostseebad-dierhagen/ausschreibungen-und-vergaben/"),)),
    Stelle("emlichheim.de", "Samtgemeinde Emlichheim", "NI", (_io18("/wirtschaft-bauen/vergabewesen/ausschreibungen/"),)),
    Stelle("vgv-kelberg.de", "Verbandsgemeinde Kelberg", "RP", (_io18("/rathaus/ausschreibung-und-vergabe/aktuelle-auftragsvergaben/", art=_V),)),
    # 24.11.2026: die Seite „Zuschlagserteilungen“ (§ 20 Abs. 3 VOB/A) nennt ihre PDFs nur in den JSON-Daten des
    # Datei-Widgets, nicht als Links; nicht angebunden
    Stelle("vgv-baumholder.de", "Verbandsgemeinde Baumholder", "RP", (_io18("/de/rathaus/ausschreibungen/beschraenkte-ausschreibungen/"),)),
))

NOLIS = replace(NOLIS, stellen=NOLIS.stellen + (
    Stelle("gwnk.de", "Gemeinde Wurster Nordseeküste", "NI", (_no18("/rathaus-buergerservice/buergerservice/veroeffentlichungen/vergaben/oeffentliche-ausschreibungen/"),)),
    Stelle("amtdoemitz-malliss.de", "Amt Dömitz-Malliß", "MV", (_no18("/oeffentliche-auslegungen-bauleitplanung/ausschreibungen-vergaben/auftraege-mit-binnenmarktrelevanz/",
        art=_P),)),  # 02.12.2026: „beabsichtigt, … zu vergeben“
    Stelle("lemwerder.de", "Gemeinde Lemwerder", "NI", (_no18("/rathaus-politik/mitteilungen-amtsblaetter/auftragsbekanntmachung/",
                                                             art_muster=((r"^\S+ Beabsichtigte", _P), (r"^\S+ Erteilte", _V))),)),
    Stelle("fassberg.de", "Gemeinde Faßberg", "NI", (_no18("/bauen-wirtschaft/bauen/vergabe-von-auftraegen/"),)),
    Stelle("hattorf-am-harz.de", "Samtgemeinde Hattorf am Harz", "NI", (_no18("/bauen-wirtschaft/bekanntmachungen/ausschreibungen/"),)),
))

IKISS = replace(IKISS, stellen=IKISS.stellen + (
    Stelle("stadtfehmarn.de", "Stadt Fehmarn", "SH", (_ik18("/Stadt/Ausschreibungen-Vergabe/Bekanntmachung-vergebener-Auftr%C3%A4ge/", art=_V,
                                                            titel_nachspann=r"\s*»$"),)),
    Stelle("algermissen.de", "Gemeinde Algermissen", "NI", (_ik18("/Bauen-Wirtschaft/Ausschreibungen-und-Auftr%C3%A4ge/", ausschluss=r"^[A-ZÄÖÜ]\w+ [A-ZÄÖÜ]\w+ »"),)),
    # Langelsheim nicht als Dateiliste: ``loadDocument.phtml`` antwortet unserem User-Agent mit HTTP 404 (20.11.2026, wie
    # Welle 13); seit dem 23.11.2026 als Textblöcke (Überschrift je Verfahren) in kommunal_textbloecke
))

def _so18(pfad: str, links: str, **k) -> Liste:
    """Welle 18: Liste einer Seite ohne CMS-Familie mit den allgemeinen Art-Regeln und Ausschlüssen der Welle 18."""
    return Liste(pfad, links, **_w18(k))


_CLAUSSNITZ = "//main//div[contains(concat(' ',normalize-space(@class),' '),' news ')]"  # Volltext-Stichprobe 10.12.2026


# Welle 18, drittes Paket: Vergabeseiten ohne angebundene CMS-Familie (Dateilisten, Detailseiten, Tabellen) in einer
# Sammel-Kennung; Titel aus der Liste, Inhalt der Detailseite aus dem Hauptbereich
KOMMUNAL_SONSTIGE = Familie(
    kennung="kommunal-sonstige",
    stellen=(
        # 010 Geeste: Linkliste (Teaser-Kacheln) auf Detailseiten /…/ausschreibungen/<kurzname>, Datum vorn im Linktext;
        # Art aus Titel/Detailseite (Ausschreibung bzw. Bekanntmachung)
        Stelle("geeste.de", "Gemeinde Geeste", "NI", (_so18(
            "/rathaus-und-buergerservice/veroeffentlichungen/ausschreibungen",
            r"^/rathaus-und-buergerservice/veroeffentlichungen/ausschreibungen/[^/]+$"),)),
        # 056 Ahrensbök: H4-Links auf Detailseiten (city_info show.cfm?region_id=…&id=…, die Abfrage gehört zur Adresse) und
        # eine Bekanntmachungsseite; Art aus der Detailseite
        Stelle("ahrensboek.de", "Gemeinde Ahrensbök", "SH", (_so18(
            "/Aktuelles-und-Service/Bekanntmachungen.htm/Seiten/Ausschreibungen.html",
            r"^/city_info/display/dokument/show\.cfm\?region_id=\d+&id=\d+$|^/Aktuelles-und-Service/Bekanntmachungen\.htm/Seiten/[^/]+\.html$",
            # „^A A A$“ gestrichen (08.12.2026): griff nie (Prüfung gegen „Titel Linktext Pfad Kopf“), der Schriftgrößen-Link
            # passt ohnehin nicht zum Linkmuster
            abfrage_behalten=r"/show\.cfm$", ausschluss=r"Barrierefreiheit"),)),
        # 087 Süßen: Unterseite „Europaweite Ausschreibung“ mit Dateitabelle (dvv-Mastertemplates-Anhänge
        # /site/Suessen-Internet/get/params_E…_Dattachment/…pdf), Linktext = Dateiname mit „.pdf“
        Stelle("suessen.de", "Stadt Süßen", "BW", (_so18(
            "/home/wirtschaft/europaweite+ausschreibung.html", r"^/site/Suessen-Internet/get/params_E-?\d+_Dattachment/\d+/.+\.pdf$",
            linktext_ohne_endung=True, art=_A),)),
        # 110 Bergkirchen: „Information über Auftragsvergaben“ (ex post). Welle 54 (04.12.2026): die Website ist auf TYPO3 umgezogen
        # (alte Seite /aktuelles-aus-bergkirchen/ausschreibungen/ HTTP 404), Dateiliste mit PDFs unter /fileadmin, Linktext
        # „Information über die Auftragsvergabe <Gegenstand> (Dateiname: …)“; der Abschnitt „Aktuelle Ausschreibungen“ bleibt außen vor
        Stelle("bergkirchen.de", "Gemeinde Bergkirchen", "BY", (_so18(
            "/buergerservice-politik/rathaus/ausschreibungen", r"^/fileadmin/Gemeinde/Dateien/Ausschreibungen/.+\.pdf$", art=_V,
            bereich=(r">\s*Information über Auftragsvergaben\s*<", r">\s*Aktuelle Ausschreibungen\s*<|</main>|<footer"),
            titel_vorspann=r"Information über (?:die )?Auftragsvergabe\s*(?:zur?\s+|für\s+)?", titel_nachspann=r"\s*\(Dateiname:.*$"),)),
        # 125 Karlsdorf-Neuthard: Abschnitte „Vorabbekanntmachungen“ (§ 19 Abs. 5 VOB/A, beabsichtigt) und „Bekanntmachung erfolgter
        # Vergaben“ (§ 20 Abs. 3); PDFs /resources/ecics_<n>.pdf; subreport-ELViS-Teil per JS (ignoriert)
        Stelle("karlsdorf-neuthard.de", "Gemeinde Karlsdorf-Neuthard", "BW", (_so18(
            "/website/de/wirtschaft-und-bauen/ausschreibungen", r"^/resources/ecics_\d+(?:_[0-9a-z]+)?\.pdf$",  # seit 11/2026 „ecics_811_hw3hnq6c.pdf“
            art_muster=((r"Vorabbekanntmachung", _P), (r"erfolgte[rn]? Vergabe", _V)) + _W18_ART),)),
        # 144 Hirschberg: Plone, Abschnitt „Informationen zu Vergaben“ mit Link /…/@@getlink?id=<n> (die Kennung steht in der Abfrage)
        Stelle("stadt-hirschberg-saale.de", "Stadt Hirschberg", "TH", (_so18(
            "/inhalte/stadt_hirschberg/_inhalt/ausschreibungen/ausschreibungen", r"/wirtschaft/ausschreibungen/ausschreibungen/@@getlink\?id=\d+$",
            abfrage_behalten=r"/@@getlink$", art=_V),)),
        # 170 Eberdingen: verworfen (siehe VERWORFEN)
        # 185 Grafling: Einzelartikel (beschränkte Ausschreibung, ex ante) mit Dokumentliste, PDF /media/<n>/….pdf
        Stelle("grafling.de", "Gemeinde Grafling", "BY", (_so18(
            "/aktuelles/bekanntmachungen/beschraenkte-ausschreibung-wasserleitungsverlegung-und-tiefbau-druckerhoehungsanlage-eidsberg/",
            r"^/media/\d+/.+\.pdf$", art=_P, titel_vorspann=r"\d+_"),)),
        # 215 Eisenberg (Erfüllende Gemeinde): Neos-CMS, Vergabebekanntmachungen als PDF je Los (/_Resources/Persistent/…)
        Stelle("stadt-eisenberg.de", "Stadt Eisenberg", "TH", (_so18(
            "/rathaus/stadtverwaltung/ausschreibungen", r"^/_Resources/Persistent/.+\.pdf$", art=_V),), www=False),
        # 245 Dörpen: city_info-Link zur Information nach § 20 Abs. 4 VOB/A; Gegenstand steht im Absatz davor
        Stelle("doerpen.de", "Samtgemeinde Dörpen", "NI", (_so18(
            "/Aktuelles/Oeffentliche-Ausschreibungen/Ex-Post-Transparenz.htm", r"^/city_info/display/dokument/show\.cfm\?region_id=\d+&id=\d+$",
            abfrage_behalten=r"/show\.cfm$", kontext="ueberschrift_absatz", art=_P, auftraggeber_titel=r"Auftraggeber:\s*([^,]+)"),)),
        # 274 Murnau: ein PDF „Information nach § 20 Abs. 3 VOB/A über die Erteilung eines Auftrages“
        Stelle("murnau.de", "Markt Murnau am Staffelsee", "BY", (_so18(
            "/rathaus-service/burgerservice/ausschreibungen-und-mitteilungen/", r"^/app/uploads/\d{4}/\d{2}/.+\.pdf$", art=_V),), www=False),
        # 291 Sigmaringen nicht angebunden: die PDFs auf formulare.virtuelles-rathaus.de/forms/frm/<Kennung> kommen nur über ein
        # per Skript abgeschicktes Formular (POST an das FillServlet), der Crawler ruft nur Seiten ab (21.11.2026)
        # 097 Wörth am Main: Nachrichten-Einzelseite (Umbraco ``/media/<ID>/….pdf``), je Gewerk ein Absatz mit PDF-Link
        # „Neubau Kindertagesstätte … - Ausschreibung der Heizung (Fristablauf: …)“, alles öffentliche Ausschreibungen
        Stelle("woerth-am-main.de", "Stadt Wörth a.Main", "BY", (_so18(
            "/unsere-stadt/aktuelles/diverse-ausschreibungen-fuer-den-neubau-der-kindertagesstaette-in-der-bergstrasse/",
            r"^/media/\d+/ausschreibung-[^/]+\.pdf$", art=_A),)),
        # 114 Durmersheim: Seite „Beschränkte Ausschreibungen (VOB, UVgO, VOF)“, relative PDF-Links in einer Liste (/web/….pdf);
        # beabsichtigte beschränkte Ausschreibungen = Ex-ante. Schwesterseite gewerbe_bauausschreibungen.html (vergebene
        # Aufträge) ist nicht im Cache und bleibt unberücksichtigt
        Stelle("durmersheim.de", "Gemeinde Durmersheim", "BW", (_so18(
            "/web/gewerbe_beschr%C3%A4nkte_ausschreibung.html", r"^/web/[^/]+\.pdf$", art=_P,
            bereich=(r'<div class="article-list"', r"</ul>")),
            # Welle 39 (29.11.2026): vergebene Aufträge
            _so18("/web/gewerbe_vergebene_ausschreibung.html", r"^/web/[^/]+\.pdf$", art=_V, bereich=(r'<div class="article-list"', r"</ul>")))),
        # 126 Kenzingen: Downloads ``/tools/downloads/?archiv=<ID>&cb=<Zeitstempel>`` unter den Überschriften „Öffentliche
        # Ausschreibungen“, „Beschränkte Ausschreibungen“, „Vergebene Aufträge“; ``cb`` gehört nicht zur Adresse
        Stelle("kenzingen.de", "Stadt Kenzingen", "BW", (_so18(
            "/rathaus/ausschreibungen/", r"^/tools/downloads/\?archiv=\d+",
            abfrage_behalten=r"^/tools/downloads/$", abfrage_weg=r"cb=\d+"),)),
        # 146 Teningen nicht angebunden: die Anhänge ``params_E<Zahl>_Dattachment`` tragen je Abruf eine andere Zahl
        # (19.11. und 21.11.2026 verglichen), die Quell-ID wäre nicht beständig
        # 173 Elsterberg (Contao): ein PDF-Link „Öffentliche Ausschreibung der Planungsleistung …“, Datum im Dateinamen
        Stelle("elsterberg.de", "Stadt Elsterberg", "SN", (_so18(
            "/ausschreibungen.html", r"^/files/media/02-stadtverwaltung/Ausschreibungen/.+\.pdf$", art=_A),), www=False),
        # 219 Tengen (dvv-Mastertemplates /site/Tengen/get/): Dateien unter „Öffentliche Ausschreibungen“, „Beschränkte
        # Ausschreibungen“ (beabsichtigt, § 19 Abs. 5 VOB/A) und „Zuschlagserteilung“
        Stelle("tengen.de", "Stadt Tengen", "BW", (_so18(
            "/wirtschaft+_+bauen/ausschreibungen", r"^/site/Tengen/get/params_E-?\d+_Dattachment/\d+/.+\.pdf$",
            art_muster=((r"Zuschl(?:ä|ae)ge", _V), (r"Beschränkte Ausschreibungen", _P))),)),
        # 260 Iffezheim (dvv /site/Iffezheim-2019/get/): Seite „Vergebene Aufträge (VOB/A)“, ein PDF-Link
        Stelle("iffezheim.de", "Gemeinde Iffezheim", "BW", (_so18(
            "/footer/vergebene+auftraege+vob_a", r"^/site/Iffezheim-2019/get/documents_E\d+/.+\.pdf$", art=_V),)),
        # 275 Mutlangen (dvv /site/Mutlangen-2017/get/): Bauausschreibungen, je Maßnahme Überschrift und PDF (Anzeigentext)
        Stelle("mutlangen.de", "Gemeinde Mutlangen", "BW", (_so18(
            "/,Lde/Home/service+fuer+buerger/bauausschreibungen.html", r"^/site/Mutlangen-2017/get/documents_E\d+/.+\.pdf$",
            art=_A, kontext="ueberschrift"),)),
        # 061 Baierbach (VG Altfraunhofen): Dateiliste Bekanntmachungen/Satzungen gemischt; nur die Vorabinfo-PDFs
        # (Information gem. § 20 Abs. 4 VOB/A, Sanierung Wiesmerhaus) und die Information § 19 Abs. 5 VOB/A (Bieterinformation) sind Vergaben
        Stelle("baierbach.de", "Gemeinde Baierbach", "BY", (_so18(
            "/gemeinde-baierbach-2/bauen/ausschreibungen-bekanntmachungen", r"^/_Resources/Persistent/.+/(?:Vorabinfo|Information gem).+\.pdf$",
            art_muster=((r"Par 19 Abs", _V),) + _W18_ART, titel_vorspann=r"(?:\([\d,.]+ [KM]B\)\s*)?(?:Vorabinfo\s*)?", titel_nachspann=r"\.pdf$"),)),
        # 099 Altenmarkt an der Alz: Drupal-Liste, PDF je Gewerk, ganze Seite ex post (erfolgte Auftragsvergaben), Titel = Linktext
        Stelle("altenmarkt.de", "Gemeinde Altenmarkt an der Alz", "BY", (_so18(
            "/ex-post-bekanntmachungen", r"^/sites/default/files/uploads/ex-post-Bekanntmachungen/.+\.pdf$", art=_V),)),
        # 118 Gschwend: Einzelartikel (article3477) mit einer PDF-Datei, öffentliche Ausschreibung; Linktext „…_Ausschreibung“
        Stelle("gschwend.de", "Gemeinde Gschwend", "BW", (_so18(
            "/mitteilung/Ausschreibung-von-Kanalisations-Wasserleitungs-Strassenbau-und-Kanalarbeiten-Strassenbeleuchtung-und-Breitband-article3477",
            r"^/resources/PDF Dokumente/Bauen/.+\.pdf$", art=_A, titel_nachspann=r"[-_\s]*Ausschreibung$"),)),
        # 133 Obersulm: Überschriften Art (h2: „Öffentliche Ausschreibung nach VOB/A“ / „Bekanntmachung über vergebene Aufträge“),
        # Maßnahme (h3), darunter PDF je Gewerk; h3 + Linktext = Titel; vergebene Aufträge (Affaltrach, OSU 1) per Titel
        Stelle("obersulm.de", "Gemeinde Obersulm", "BW", (_so18(
            "/de/rathaus-service/ausschreibung-auftragsvergabe", r"^/file-download\..+\.pdf$", kontext="ueberschrift",
            art_muster=((r"Affaltrach|Feuerwehr OSU 1|Feuerwehrgerätehaus OSU 1", _V),), titel_nachspann=r"\s+–\s+[^–]+$"),)),
        # 179 Gaienhofen: Neos-CMS (_Resources/Persistent), Kiosk-Verpachtung raus; Vorinformation § 20 Abs. 4 VOB/A (fett, keine Überschrift) -> fest _P
        Stelle("gaienhofen.de", "Gemeinde Gaienhofen", "BW", (_so18(
            "/de/rathaus/ausschreibungen", r"^/_Resources/Persistent/.+\.pdf$", art=_P, bereich=(r"<main\b", r"</main>")),)),
        # 192 VG Kirchheimbolanden: gcarticle-Liste, Detailseiten „…-rathaus-ausschreibungen/….html“ (Information über vergebene Aufträge § 20 Abs. 3)
        Stelle("kirchheimbolanden.de", "Verbandsgemeinde Kirchheimbolanden", "RP", (_so18(
            "/de/vg-kirchheimbolanden-rathaus-ausschreibungen.html", r"^/de/[^/]+-rathaus-ausschreibungen/.+\.html$",
            bereich=(r"INHALT\s", r"INHALT: ENDE")),)),
        # 233 Amt Landschaft Sylt: Joomla-Artikel, eine PDF; beschränkte Ausschreibung der Gemeinde List (läuft) -> _A; Linktext doppelt
        Stelle("amtlandschaftsylt.de", "Amt Landschaft Sylt", "SH", (_so18(
            "/list/ausschreibung.html", r"^/images/stories/bekanntmachungen/.+\.pdf$", art=_A,
            titel_nachspann=r"(?<=brunnen)Erstellung von Löschwasserbrunnen$", auftraggeber_titel=r"der (Gemeinde \w+)"),)),
        # 261 VV Jägerswald (Bergen): Plone-Redirect „@@getlink?id=…“; Verkauf des Grundstücks raus; „Information zur Vergabe …“ = ex post
        Stelle("jaegerswald.de", "Verwaltungsverband Jägerswald", "SN", (_so18(
            "/inhalte/jaegerswald/_inhalt/aktuelle_ausschreibungen/bergen/bergen", r"/@@getlink\?id=\d+$",
            abfrage_behalten=r"/@@getlink$", bereich=(r"document_view_heading", r"content_footer"),
            ),)),  # 02.12.2026: „Information zur Vergabe von …“ ist die Ankündigung („beabsichtigt die Vergabe“)
        # 280 Pielenhofen (VG Pielenhofen-Wolfsegg): Seite „Aktuelle Vergabeverfahren Ex-Ante“, eine PDF (Entdeckerpfade, Lose) -> _P
        Stelle("pielenhofen.de", "Gemeinde Pielenhofen", "BY", (_so18(
            "/bauen-gewerbe/ausschreibungen-vobvol/aktuelle-vergabeverfahren/", r"^/media/\d+/.+\.pdf$", art=_P,
            bereich=(r"documents-content", r"</section>")),)),
        # 052 Talheim: ein PDF-Link im Inhalt, Titel mit Zeitraum; Datei „…beabsichtigte beschränkte Ausschreibungen.pdf“ = ex ante.
        # 23.11.2026: neue Bekanntmachung (Spielplatz Tannenäcker) liegt unter /resources/02 Datenobjekte/Mitteilungen/ –
        # Muster auf alle Dateien unter /resources/ erweitert (die Seite führt keine anderen)
        Stelle("talheim.de", "Gemeinde Talheim", "BW", (_so18(
            "/Aktuelles/Ausschreibungen/Beschraenkte-Ausschreibungen", r"^/resources/.+\.pdf$", art=_P),)),
        # 066 Engen: dvv-Mastertemplates /site/…/get/, Abschnitt „Information über vergebene Aufträge § 20 Abs. 3 VOB/A“
        Stelle("engen.de", "Stadt Engen", "BW", (_so18(
            "/rathaus+_+politik/ausschreibungen", r"^/site/Engen_2022_Root/get/params_E-?\d+/\d+/.+\.pdf$", art=_V),)),
        # 106 Assamstadt: Joomla-Slider-Abschnitte (h2 je Abschnitt), PDFs unter /images/, Titel = Linktext
        Stelle("assamstadt.de", "Gemeinde Assamstadt", "BW", (_so18(
            "/die-gemeinde/ausschreibungen.html", r"^/images/.+\.pdf$", bereich=(r"<div id=\"sp-component\"|class=\"accordion", r"<!-- END: Sliders -->")),)),
        # 138 Ringsheim: dvv-Mastertemplates /site/…/get/documents_, Liste mit einer Vorabinformation § 20 Abs. 4 VOB/A
        Stelle("ringsheim.de", "Gemeinde Ringsheim", "BW", (_so18(
            "/ausschreibungen", r"^/site/Ringsheim/get/documents_E-?\d+/ringsheim/Objekte_Ringsheim/04_Bauen/Ausschreibungen/(?!Infoblatt).+\.pdf$", art=_P),)),
        # 163 Bräunlingen: ein Block „Öffentliche Ausschreibung nach VOB/A“ mit PDF unter /images/uploads/pages/
        Stelle("braeunlingen.de", "Stadt Bräunlingen", "BW", (_so18(
            "/oeffentliche-ausschreibungen", r"^/images/uploads/pages/.+\.pdf$", art=_A, kontext="ueberschrift_absatz", titel_vorspann=r"Öffentliche Ausschreibungen? – ",
            titel_nachspann=r"\s*–?\s*Hier gelangen Sie zur Ausschreibung\.*$"),), www=False),
        # 184 Ahorn: dvv-Mastertemplates /site/…/get/params_…_Dattachment/, Abschnitte erteilte Aufträge (ex post) / Vorabinformation (ex ante)
        Stelle("gemeindeahorn.de", "Gemeinde Ahorn", "BW", (_so18(
            "/politik-und-verwaltung/ausschreibungen", r"^/site/Ahorn/get/params_E-?\d+_Dattachment/\d+/.+\.pdf$", linktext_ohne_endung=True),)),
        # 197 Malsch: dvv-Mastertemplates, Reiter je Verfahrensart
        Stelle("malsch.de", "Gemeinde Malsch", "BW", (_so18(
            "/bauen-und-umwelt/ausschreibungen", r"^/site/Malsch-2022/get/params_E-?\d+_Dattachment/\d+/.+\.pdf$", kontext="ueberschrift_absatz", titel_vorspann=r"Gegenstand der Ausschreibung – "),)),
        # 268 Kuppenheim: dvv-Mastertemplates, Gliederung nach Verfahrensarten (Überschrift/Absatz davor)
        Stelle("kuppenheim.de", "Stadt Kuppenheim", "BW", (_so18(
            "/startseite/planen+_+bauen/ausschreibungen.html", r"^/site/Kuppenheim-2020/get/params_E-?\d+_Dattachment/\d+/.+\.pdf$", art=_P, linktext_ohne_endung=True),)),
        # 285 VG Mönchberg (Host roellbach.de): Akkordeon Ex-Post / Ex-Ante, PDFs unter /media/
        Stelle("roellbach.de", "Verwaltungsgemeinschaft Mönchberg", "BY", (_so18(
            "/vg-moenchberg/aktuelles/ausschreibungen/", r"^/media/\d+/.+\.pdf$", titel_vorspann=r"Ex-(?:Post|Ante)\s+", titel_nachspann=r"\.pdf$", bereich=(r"<main\b", r"</main>")),)),
        # 241 Bous: gemischte Seite (Satzungen, Bebauungspläne); nur die Ausschreibung Burgstraße (h2 mit Maßnahme, PDF unter /bous/uploads/)
        Stelle("bous.de", "Gemeinde Bous", "SL", (_so18(
            "/amtliche-informationen-und-bekanntmachungen/", r"^/bous/uploads/\d{4}/\d{2}/.+\.pdf$", kontext="ueberschrift"),)),
    ),
    inhalt=("//main", "//*[@id='content']", "//*[@id='inhalt']", "//article", "//body"),
    titel_aus_liste=True,
)

# --- Welle 18, Rest (23.11.2026): die 89 Seiten mit Urteil ANBINDEN und die 12 „andere Seite“ der Sichtung, die nach den
# drei Paketen offen waren (Liste der Recherche vom 22.11.2026). Jede Seite am 23.11.2026 abgerufen und gelesen; Unterseiten
# dort, wo die Sichtung auf sie verweist. Linklisten hier (Familien und Sammel-Kennung), Tabellen und Textseiten in
# kommunal_textbloecke. Nicht angebunden (Seite am 23.11.2026):
# * leer bzw. nur Erklärtext oder Plattform-Links: Holtriem (Sammel-PDF nicht mehr verlinkt), Dohna (nur Stellenanzeigen),
#   Amt Eiderkanal (Unterseiten ohne Einträge), VG Fahner Höhe (Tabellen „Derzeit sind keine Einträge vorhanden“), Marsberg,
#   Uedem, VG Königsbrück, Uslar (Meldungsseiten ohne Inhalt), SG Rodenberg (Platzhalterzeilen), Suhl (Inhalt per Skript),
#   Holdorf (die beiden Dateilinks stehen in einem HTML-Kommentar, sichtbar ist „zzt. keine“)
# * kein Vergabeinhalt: Utting (nur Link auf eine bayvebe-Datei, Plattform angebunden), Ellrich (Förderpublizität),
#   Nienburg (Saale) (Gas-Konzession nach EnWG 2020), Wietze (Anmeldebogen einer Gastro-Konzession 2024), Lichtenstein
#   (Vergabeunterlagen eines EU-Verfahrens, keine Bekanntmachung), Burbach (Seite leitet ins Leere), Owingen (Volltextsuche)
# * bereits geprüft: Eberdingen, Teningen, Sigmaringen (siehe oben), Borgentreich (kommunal_textbloecke)
# * Aufbau: VG Rhein-Mosel (nur der Kopf der Bekanntmachung im HTML), Maselheim und Berg (cmcitymedia-Einzelartikel 2018,
#   Liste gemischt), Mühlheim an der Donau (Kacheln mit Datum, Kategorien und Anriss im Linktext; zwei Vergaben 2025),
#   Kirchhundem (iKISS ``loadDocument.phtml``, 2022), Schenefeld-Archive (Textblöcke 2023/24; die Stelle ist mit den aktuellen
#   Listen in kommunal-ionas, eine Stelle steht nur in einer Kennung)
_W18R_CE = dict(abfrage_behalten=r"^/ceasy/resource/$", abfrage_weg=r"download=1")  # cEasy-Ressourcen ``?id=…&download=1``
_W18R_MEHR = r"\s*–\s*Mehr erfahren$"  # Hirsch & Wölfl hw_record: Linktext „Mehr erfahren“ hinter der Überschrift


def _hwd(pfad: str) -> str:
    """Detailseiten einer hw_record-Liste (Hirsch & Wölfl): ``<pfad>/<Nummer>/<Kurzname>``."""
    return rf"^{re.escape(pfad)}/\d+/[^/]+$"


KOMMUNAL_SONSTIGE = replace(KOMMUNAL_SONSTIGE, stellen=KOMMUNAL_SONSTIGE.stellen + (
    # hw_record-Listen (Hirsch & Wölfl, ohne Dateiliste): Überschrift = Titel, Detailseite „Mehr erfahren“. Sulzburg:
    # Bekanntmachungen aller Art, nur Einträge mit Ausschreibung/Vergabe/Auftrag (Ausschluss statt ``nur_vergaben``, weil der
    # Linktext allein „Mehr erfahren“ ist)
    Stelle("sulzburg.de", "Stadt Sulzburg", "BW", (_so18(
        "/rathaus-service/neues-aus-sulzburg/oeffentliche-bekanntmachungen", _hwd("/rathaus-service/neues-aus-sulzburg/oeffentliche-bekanntmachungen"),
        kontext="ueberschrift", ausschluss=r"^(?!.*(?:[Aa]usschreibung|[Vv]ergabe|[Aa]uftrag))", titel_nachspann=_W18R_MEHR,
        bereich=(r"TYPO3SEARCH_begin", r"TYPO3SEARCH_end")),)),
    Stelle("dossenheim.de", "Gemeinde Dossenheim", "BW", (_so18(
        "/rathaus-service/ausschreibungen/seite-1/suche-none", _hwd("/rathaus-service/ausschreibungen"), kontext="ueberschrift",
        titel_nachspann=_W18R_MEHR, ausschluss=r"Stellen|Verkauf|Grundstück", bereich=(r"TYPO3SEARCH_begin", r"TYPO3SEARCH_end")),)),
    Stelle("blaufelden.de", "Gemeinde Blaufelden", "BW", (_so18(
        "/rathaus/ausschreibungen/seite-1/suche-none", _hwd("/rathaus/ausschreibungen"), kontext="ueberschrift", titel_nachspann=_W18R_MEHR,
        bereich=(r"TYPO3SEARCH_begin", r"TYPO3SEARCH_end")),)),
    Stelle("sulz.de", "Stadt Sulz am Neckar", "BW", (_so18(
        "/stadt-wirtschaft/aktuelles/ausschreibungen-1/seite-1/suche", _hwd("/stadt-wirtschaft/aktuelles/ausschreibungen-1"), kontext="ueberschrift",
        titel_nachspann=_W18R_MEHR, bereich=(r"TYPO3SEARCH_begin", r"TYPO3SEARCH_end"),
        art_text=((r"Auftrag Status:\s*vergeben", _V),)),)),  # 02.12.2026
    # cEasy-Ressourcen (Kennung in der Abfrage)
    Stelle("pfaffenweiler.de", "Gemeinde Pfaffenweiler", "BW", (_so18(
        "/de/Rathaus/Bekanntmachungen/Ausschreibungen", r"^/ceasy/resource/\?id=\d+", art=_A, **_W18R_CE),)),
    Stelle("nattheim.de", "Gemeinde Nattheim", "BW", (_so18(
        "/de/Rathaus/Unser-Service-fuer-Sie/Aktuelle-Vergaben", r"^/ceasy/resource/\?id=\d+", art=_A, titel_nachspann=r"\s*\(Download mit [^)]*\)$", **_W18R_CE),)),
    Stelle("bad-schoenborn.de", "Gemeinde Bad Schönborn", "BW", (_so18(
        "/gemeinde/aktuelles/aktuelle-ausschreibungen", r"^/ceasy/resource/\?id=\d+", **_W18R_CE),)),
    Stelle("gemeinde-pliezhausen.de", "Gemeinde Pliezhausen", "BW", (_so18(
        "/de/Wirtschaft-Bauen/Laufende-Ausschreibungen", r"^/ceasy/resource/\?id=\d+", art=_V, **_W18R_CE),)),
    Stelle("messkirch.de", "Stadt Meßkirch", "BW", (_so18(
        "/de/aktuelles/Ausschreibungen", r"^/ceasy/resource/\?id=\d+", art_muster=((r"Vergabebekanntmachung", _V), (r"Öffentliche Ausschreibung", _A)) + _W18_ART,
        **_W18R_CE),)),
    Stelle("reichenau.de", "Gemeinde Reichenau", "BW", (_so18("/de/Rathaus-Service/Gemeindeverwaltung/Ausschreibungen", r"^/ceasy/resource/\d+$"),)),
    # Fellbach: monatliche Listen der Vergaben je Amt (Tiefbau 2022/23, Hochbau 2026)
    Stelle("fellbach.de", "Stadt Fellbach", "BW", tuple(_so18(f"/de/Aktuelles/Vergaben/Vergaben-{amt}", r"^/ceasy/resource/\?id=\d+", art=_V, **_W18R_CE)
                                                    for amt in ("Tiefbauamt", "Hochbauamt"))),
    # Dateilisten
    Stelle("beverstedt.de", "Gemeinde Beverstedt", "NI", (_so18(
        "/rathaus-und-politik/oeffentliche-bekanntmachungen", r"^/fileadmin/user/rathaus-politik/oeffentliche-bekanntmachungen/Bekanntm_von_Vergaben[^/]*\.pdf$",
        kontext="ueberschrift", art=_V, titel_nachspann=r"\s+–\s+Die Tabelle.*$"),)),
    Stelle("egesheim.de", "Gemeinde Egesheim", "BW", (_so18(
        "/de/verwaltung-service/rathaus-service/ausschreibungen", r"^/index\.php\?eID=dumpFile&", abfrage_behalten=r"^/index\.php$", art=_A,
        bereich=(r"TYPO3SEARCH_begin", r"TYPO3SEARCH_end")),)),
    Stelle("wurmlingen.de", "Gemeinde Wurmlingen", "BW", (_so18(
        "/de/aktuelles/13_ausschreibungen.php", r"^/de-wAssets/docs/aktuelles/ausschreibungen/.+\.pdf$", art=_A, titel_nachspann=r"\s*mehr erfahren$"),)),
    Stelle("altenbeken.de", "Gemeinde Altenbeken", "NW", (_so18("/de/aktuelles/ausschreibungen.php", r"^/de-wAssets/docs/aktuelles/Ausschreibungen/.+\.pdf$"),)),
    Stelle("boebingen.de", "Gemeinde Böbingen an der Rems", "BW", (_so18(
        "/gemeinde/rathaus-service/aktuelles-aus-dem-rathaus/543/bekanntmachung-vergebener-auftraege", r"^/fileadmin/.+\.pdf$", art=_V, kontext="ueberschrift",
        bereich=(r"TYPO3SEARCH_begin", r"TYPO3SEARCH_end")),)),
    Stelle("rathaus-altenberg.de", "Stadt Altenberg", "SN", (_so18("/ausschreibungen/", r"^/bilder/\d{4}/\d{2}/.+\.pdf$", art=_P),)),
    Stelle("stadt.bad-liebenzell.de", "Stadt Bad Liebenzell", "BW", (_so18(
        "/ausschreibungen/", r"^/download/\d+/$", art=_P, bereich=(r"<h1", r"Service Center")),), www=False),
    Stelle("dischingen.de", "Gemeinde Dischingen", "BW", (_so18(
        "/bekanntmachungen", r"^/files/_UPLOADS/03_Rathaus_Politik/Vergabe/.+\.pdf$", auftraggeber_titel=r"^(Wasserverband Egau)\b"),)),
    Stelle("amt-krakow-am-see.de", "Amt Krakow am See", "MV", (_so18(
        "/de/oeffentliche-bekanntmachungen/ausschreibungen/vergabe-nach-vol-vob/", r"^/de/oeffentliche-bekanntmachungen/.+\.pdf$", kontext="ueberschrift",
        bereich=(r"1\. Vorinformationen", r"Geflügelpest|</main>|<footer"), art_muster=((r"Auftragsbekanntmachung", _A), (r"^V[BL]-", _V)),
        titel_nachspann=r"\s+–\s+(?:Auftragsbekanntmachung|V[BL]-[\w-]+|Los \d.*)$"),)),
    Stelle("bad-saulgau.de", "Stadt Bad Saulgau", "BW", (_so18(
        "/de/bauen-wohnen-umwelt-verkehr/Ausschreibungen/", r"^/de/bauen-wohnen-umwelt-verkehr/Ausschreibungen/.+\.pdf$",
        art_muster=((r"Bekanntgaben", _V),) + _W18_ART),)),
    # Löwenstein: Pfad „…/Ortsrecht_und_Satzungen/Ausschreibungen/…“ fiele unter den Ausschluss „Satzung“ – Liste ohne ihn
    Stelle("stadt-loewenstein.de", "Zweckverband Gruppenkläranlage Sulmtal", "BW", (Liste(
        "/verwaltung-politik/ausschreibungen-/-auftragsvergaben/ausschreibungen-zweckverband-gruppenklaeranlage-sulmtal", _HW,
        kontext="ueberschrift_absatz", art=_A, bereich=(r"TYPO3SEARCH_begin", r"TYPO3SEARCH_end")),)),
    # Einzelseiten mit Dateien auf dem Verwaltungsportal-Dateiserver; Münchenbernsdorf ohne den Ausschluss „Wärmeplanung“
    # (die Vergabe der Wärmeplanung ist der Eintrag)
    Stelle("rathaus-muenchenbernsdorf.de", "Verwaltungsgemeinschaft Münchenbernsdorf", "TH", (Liste(
        "/news/1/1171779/nachrichten/information-zur-erteilung-des-auftrages-zur-kommunalen-waermeplanung-nach--30-abs.-1-uvgo.html",
        r"^/dateien/news/[\d/]+/[^/]+\.pdf$", datei_host="daten.verwaltungsportal.de", art=_V),)),
    Stelle("augustusburg.de", "Stadt Augustusburg", "SN", (_so18(
        "/stadt/rathaus/aktuelles/meldungen/aktuelle-ausschreibungen-fuer-sanierung-turnhalle-regenbogengymnasium-in-augustusburg/",
        r"^/dateien/seitengenerator/[0-9a-f]+/.+\.pdf$", datei_host="daten2.verwaltungsportal.de", art=_A, bereich=(r"<h1", r"<footer")),)),
    # Welle 54 (04.12.2026): die eigene Liste der Vorab-Bekanntmachung 59927 ist weg (Seite HTTP 404, in der Rubrik nicht mehr geführt)
    Stelle("amt-demmin-land.de", "Amt Demmin-Land", "MV", (
        # Welle 39 (29.11.2026): die ganze Rubrik „Ausschreibung & Vergabe“ (je Gemeinde aufklappbar), Einträge mit Detailseite, deren
        # Link zur Datei den Gegenstand nennt; 59927 bleibt ausgeschlossen (stand bis Welle 54 als eigene Liste darüber)
        _so18("/rechtsgrundlagen/3/richtlinien.html", r"^/rechtsgrundlagen/richtlinien/\d+/.+$", ausschluss=r"richtlinien/59927/",
              art_muster=((r"Zuschlag", _V), (r"Vorab-Bekanntmachung", _P)), titel_quelle='//tr[@class="data"]/td/a',
              detail_datei_host="daten.verwaltungsportal.de", datum_detail=r"Bereitgestellt am.*?(\d{1,2}\.\d{1,2}\.\d{4})"),)),
    # Bekanntmachungslisten (Verwaltungsportal), nur Einträge mit Vergabebezug
    Stelle("amt-huerup.de", "Amt Hürup", "SH", (_so18(
        "/bekanntmachungen/index.php", r"^/bekanntmachung/\d+/[^/]+$", nur_vergaben=True, ausschluss=r"Informationen zur Vergabe /"),)),
    Stelle("neuhaus-am-rennweg.de", "Stadt Neuhaus am Rennweg", "TH", (_so18(
        "/bekanntmachungen/index.php", r"^/bekanntmachung/\d+/[^/]+$", nur_vergaben=True),)),
    # Volltext-Stichprobe 10.12.2026: ``main`` trug darunter die Ortsteil-Kacheln („Röllingshain … Weitere Informationen“); die Meldung
    # ist ``div.news``
    Stelle("claussnitz.de", "Gemeinde Claußnitz", "SN", (_so18(
        "/news/1290", r"^/news/1290/\d+/kategorie/[^/]+\.html$", titel_nachspann=r"\s+\d{2}\.\d{2}\.\d{4}:.*$", nur_vergaben=True,
        inhalt=_CLAUSSNITZ),
        # Welle 39 (29.11.2026): zweite News-Rubrik „Ausschreibungen“ mit den Vergaben und Absichten bis 2025
        _so18("/news/1449", r"^/news/1449/\d+/kategorie/[^/]+\.html$", titel_nachspann=r"\s+\d{2}\.\d{2}\.\d{4}:.*$", nur_vergaben=True,
              inhalt=_CLAUSSNITZ))),
    # Beitrags- und Detailseiten-Listen
    Stelle("ahorntal.de", "Gemeinde Ahorntal", "BY", (_so18("/kategorie/ausschreibung/", r"^/ausschreibung-[^/]+/$", bereich=(r"<main\b", r"</main>")),), www=False),
    Stelle("gemeinde-petting.de", "Gemeinde Petting", "BY", (_so18("/gemeinde/ausschreibungen/", r"^/[a-z0-9-]+/$", bereich=(r"<main\b", r"<footer"), nur_vergaben=True),)),
    Stelle("muldenhammer.com", "Gemeinde Muldenhammer", "SN", (_so18(
        "/buergerservice/ausschreibungen", r"^/buergerservice/ausschreibungen/.+$", ausschluss=r"Landmarke|Sternengänger"),), www=False),
    # Nenndorf: Seitenbaum je Maßnahme; ältere Unterseiten nur noch als leere Links (HTTP 404), Titel von der Detailseite
    Stelle("nenndorf.de", "Samtgemeinde Nenndorf", "NI", (_so18(
        "/wb/vergaben/oeffentliche-ausschreibungen/", r"^/wb/vergaben/oeffentliche-ausschreibungen/neue-seite-\d+/$", ausschluss=r"^neue[ -]seite",
        titel_quelle="//h1", art=_A),)),
    # Salem: Listen des komm_publishconnector (cmcitymedia), Eintrag = Artikel ``index.php?id=…&publish[id]=…``; die Dateien
    # liegen auf publish.cmcitymedia.de, ihre Namen sind der Titel (Linktext der Liste nur „… Artikel weiterlesen“)
    Stelle("salem-baden.de", "Gemeinde Salem", "BW", tuple(_so18(
        f"/de/aktuelles-aus-salem/ausschreibungen/{p}", r"^/de/aktuelles-aus-salem/ausschreibungen/index\.php\?id=\d+&publish%5Bid%5D=\d+",
        abfrage_behalten=r"/index\.php$", abfrage_weg=r"publish%5Bstart%5D=\d*",
        titel_quelle=("(//div[@class='download']/a)[1]", "(//div[@class='download']/a)[2]", "(//div[@class='download']/a)[3]"), art=art,
        titel_nachspann=r"\s*Artikel weiterlesen$")
        for p, art in (("oeffentliche-ausschreibungen-nach-vol/vob", _A), ("sonstige-ausschreibungen", _P), ("vergebene-auftraege", _V)))),
))

WORDPRESS = replace(WORDPRESS, stellen=WORDPRESS.stellen + (
    Stelle("gemeinde.langeoog.de", "Gemeinde Langeoog", "NI", (_wp18("/2023/08/03/vergabe-lieferung-eines-batterieelektrischen-kleinmuellfahrzeugs/", art=_A),), www=False),
))
VERWALTUNGSPORTAL = replace(VERWALTUNGSPORTAL, stellen=VERWALTUNGSPORTAL.stellen + (
    Stelle("gruenheide-mark.de", "Gemeinde Grünheide (Mark)", "BB", (_vp18("/seite/207685/vergabe.html", art=_P, ausschluss=r"Baugrundst|Datenschutz"),)),
))
NOLIS = replace(NOLIS, stellen=NOLIS.stellen + (
    Stelle("heemsen.de", "Samtgemeinde Heemsen", "NI", (_no18("/wirtschaft-bauen/oeffentliche-ausschreibungen/ex-post-transparenz/", art=_V),)),
    Stelle("muenchhausenland.de", "Samtgemeinde Bodenwerder-Polle", "NI", (_no18("/bauen-planen/ausschreibungen/ex-post-transparenz/", art=_V, kontext="ueberschrift"),)),
    # Dummerstorf: Infokasten „Ausschreibung / Vergaben“ neben der Bekanntmachungsliste, Dateikennungen mit „+“
    Stelle("dummerstorf.de", "Gemeinde Dummerstorf", "MV", (Liste("/bekanntmachungen/ausschreibung-vergaben/", r"^/downloads/datei/[A-Za-z0-9+=]+$",
                                                                  bereich=(r"Ausschreibung / Vergaben", r"<footer"), **_w18({})),)),
))
TYPO3 = replace(TYPO3, stellen=TYPO3.stellen + (
    Stelle("amt-achterwehr.de", "Amt Achterwehr", "SH", (_t318(
        "/aktuelles/amtliche-bekanntmachungen/details/news/vergabeinformation-nach-3-3-der-ausschreibungs-und-vergabeordnung-des-amtes-achterwehr/",
        art=_V, unterstrich=True, titel_nachspann=r"\.pdf$"),)),
))
IKISS = replace(IKISS, stellen=IKISS.stellen + (
    Stelle("kreis-olpe.de", "Kreis Olpe", "NW", (_ik("/Kreisverwaltung/Ausschreibungen-Vergaben/Vergebene-Auftr%C3%A4ge/", art=_V, tote_links_aus_liste=True),), www=False),
    Stelle("gemeinde-ensdorf.de", "Gemeinde Ensdorf", "SL", (_ik("/Leben-Wohnen/Bauen-und-Wohnen/Ausschreibungen/Vergebene-Auftr%C3%A4ge/", art=_V),)),
    Stelle("ratzeburg.de", "Stadt Ratzeburg", "SH", (_ik("/B%C3%BCrgerservice/Bekanntmachungen-Ortsrecht/Vergebene-Auftr%C3%A4ge/", art=_V,
                                                         bereich=(r"Vergebene Auftr(?:ä|&auml;)ge der Stadt Ratzeburg", r"Seite drucken")),)),
))
HIRSCH_WOELFL = replace(HIRSCH_WOELFL, stellen=HIRSCH_WOELFL.stellen + (
    Stelle("waghaeusel.de", "Stadt Waghäusel", "BW", (_hw18("/rathaus-service/aktuelles-ausschreibungen/ausschreibungen"),)),
    # Neuhausen: Dateipfad „…/3_Wirtschaft_Karriere/…“ fiele unter den Ausschluss „Karriere“ – Liste ohne ihn
    Stelle("neuhausen-enzkreis.de", "Gemeinde Neuhausen", "BW", (Liste("/wirtschaft-karriere/oeffentliche-ausschreibungen", _HW, kontext="ueberschrift", art=_A,
                                                                       titel_nachspann=r"\s*–\s*Öffentliche Ausschreibung$"),)),
))
IONAS = replace(IONAS, stellen=IONAS.stellen + (
    Stelle("schiffdorf.de", "Gemeinde Schiffdorf", "NI", (_io18("/rathaus-politik/oeffentliche-auftraege/", art_muster=((r"Ex-ante", _P), (r"Ex-post", _V))),)),
    # Schenefeld: Vorabinformationen (ex ante) und Zuschläge (Bau, Liefer/Dienst) als PDF-Listen; die Verweise auf die
    # Archivseiten (Textblöcke 2023/24, nicht angebunden, siehe oben) fallen weg
    Stelle("stadt-schenefeld.de", "Stadt Schenefeld", "SH", (
        _io18("/rathaus/verwaltung/vergabemitteilungen/vorabinformation-bauleistungen/", art=_P, ausschluss=r"zum Archiv",
              titel_nachspann=r"\s+Voraussichtliche[rn]? Ausführung.*$"),
        _io18("/rathaus/verwaltung/vergabemitteilungen/zuschlag-bauleistungen/", art=_V, titel_vorspann=r"/\s*", ausschluss=r"zum Archiv"),
        _io18("/rathaus/verwaltung/vergabemitteilungen/zuschlag-vergaben/", art=_V, ausschluss=r"zum Archiv"))),
    Stelle("vg-bodenheim.de", "Verbandsgemeinde Bodenheim", "RP", tuple(
        _io18(f"/rathaus/beschafferprofil/vergebene-auftraege/{p}/", art=_V) for p in ("vg-bodenheim", "og-bodenheim", "og-harxheim", "og-loerzweiler", "og-nackenheim"))
        + (_io18("/rathaus/beschafferprofil/aktuelle-ausschreibungen/", titel_nachspann=r"\s+\d{2}\.\d{2}\.\d{4}(?:\s+Mehr)?$"),)),
    Stelle("rhein-lahn-kreis.de", "Rhein-Lahn-Kreis", "RP", (Liste(
        "/rhein-lahn-kreis/auftragsvergaben/", r"^/rhein-lahn-kreis/auftragsvergaben/vergabebekanntmachungen/[^/]+/?$", bereich=(r"<main\b", r"</main>"), art=_V),)),
))

# Welle 25 (25.11.2026): Funde der Websuche nach Zweckverbänden und Kommunen mit vergebenen Aufträgen 2026, die noch in
# keiner Kennung standen (Notiz zweckverband-websuche-2026-11-25.md), als Stellen bestehender Familien.
DVV_DOKUMENTE = replace(DVV_DOKUMENTE, stellen=DVV_DOKUMENTE.stellen + (
    # Göppingen: „Vergebene Aufträge“ nach Bau bzw. Liefer/Dienst und Verfahren; Linktext „MM-JJJJ - Maßnahme - Gewerk
    # (PDF, 78 KB)“, der Monat ist kein Tagesdatum und fällt weg. Anhang-Kennungen zweimal gleich abgerufen (25.11.2026).
    # Die Seite „Beabsichtigte beschränkte Ausschreibungen“ hatte am 25.11.2026 keine Dateien.
    Stelle("goeppingen.de", "Stadt Göppingen", "BW", (Liste(
        "/start/informieren/vergebene+auftraege.html", _DV_PARAMS.format(site="Goeppingen-Internet-2021"), _V,
        titel_vorspann=r"\d{2}-\d{4}\s*-\s*"),)),
))
KOMMUNAL_SONSTIGE = replace(KOMMUNAL_SONSTIGE, stellen=KOMMUNAL_SONSTIGE.stellen + (
    # Ravensburg (Weblication, Kästen je Auftrag): Maßnahme und Gewerk als Absätze über dem Link „PDF-Download“
    Stelle("ravensburg.de", "Stadt Ravensburg", "BW", (Liste(
        "/rv/wirtschaft-planen-bauen/ausschreibungen/erteile-auftraege.php", r"^/rv-wAssets/pdf/wirtschaft-planen-bauen/erteilte-Auftraege/.+\.pdf$",
        _V, kontext="teaser", titel_nachspann=r"\s*–\s*PDF-Download$"),)),
))
TYPO3 = replace(TYPO3, stellen=TYPO3.stellen + (
    # Amt Probstei: „Gemeinde Laboe: Maßnahme; hier Gewerk“ (VOB und UVgO), das Amt vergibt für seine Gemeinden und den
    # Schulverband
    Stelle("amt-probstei.de", "Amt Probstei", "SH", (Liste(
        "/buergerservice/ausschreibungen/vergabeinformationen", r"^/fileadmin/Dateien/Buergerservice___Politik/Buergerservice/Ausschreibungen/.+\.pdf$",
        _V, auftraggeber_titel=r"^((?:Gemeinde|Amt|Schulverband|Stadt)\s[^:,;]+?)\s*[:,]"),)),
    # Amt KLG Heider Umland: je Gemeinde „Maßnahme, <Link Gewerk>“ im Absatz (VHB-Formblatt 341); darunter Ankündigungen
    # beschränkter Ausschreibungen (25.11.2026 keine)
    Stelle("amt-heider-umland.de", "Amt Kirchspielslandgemeinden Heider Umland", "SH", (Liste(
        "/buergerservice-politik/ausschreibungen-vergaben.html", r"^/fileadmin/inhalte/buergerportal/.+\.pdf$", kontext="p",
        art_muster=((r"/341_|Auftragsvergabe|vergeben", _V), (r"beabsichtigt|Ankündigung|beschränkt", _P))),)),
    # Naturpark Südeifel: „Vergebene Aufträge“ nach § 30 UVgO als Detailseiten
    Stelle("naturpark-suedeifel.de", "Zweckverband Naturpark Südeifel", "RP", (Liste(
        "/ueber-uns/ausschreibungen/vergebene-auftraege", r"^/ueber-uns/ausschreibungen/vergebene-auftraege/[^/]+$", _V,
        # der Kasten nennt Bildnachweis, Titel und „mehr erfahren zu: <Titel> Mehr erfahren“
        titel_vorspann=r".*?mehr erfahren zu:\s*", titel_nachspann=r"\s*Mehr erfahren$"),)),
))
WORDPRESS = replace(WORDPRESS, stellen=WORDPRESS.stellen + (
    # VLF Thüringen (Flurneuordnung): „Nachweispflichtige Ausschreibungen und Aufträge“, Dateiname als Linktext
    # („Doku_Kirchgandern_Auftragserteilung-2026_2.pdf“)
    Stelle("vlf-thueringen.de", "Verband für Landentwicklung und Flurneuordnung Thüringen", "TH", (Liste(
        "/aktuelles/ausschreibungen/", r"^/wp-content/uploads/\d{4}/\d{2}/Doku.+\.pdf$", linktext_ohne_endung=True, unterstrich=True,
        titel_vorspann=r"Doku\s*(?:–\s*)?", titel_nachspann=r"\.pdf$", art_muster=((r"Auftragserteilung", _V), (r"beabsichtigt", _P))),),
           www=False),
))

# Welle 26 (25.11.2026), erstes Paket: die größten Listen vergebener Aufträge von Städten und Kreisen aus dem
# Städte-Ex-post-Abgleich (Notiz staedte-expost-2026-11-25.md). Hameln und Moormerland stehen schon in dab-kommunal
# (keine Stelle in zwei Kennungen) und bleiben deshalb außen vor.
KOMMUNAL_SONSTIGE = replace(KOMMUNAL_SONSTIGE, stellen=KOMMUNAL_SONSTIGE.stellen + (
    # Wuppertal: „Bekanntmachung über vergebene Aufträge“ als eine Tabelle (Datum, Verfahrensart, Auftragsgegenstand,
    # Unternehmen; ISO-8859-1), je Zeile ein Formular mit fester Nummer ``nr`` – sie ist der Anker der Quell-ID
    Stelle("online-vvp.wuppertal.de", "Stadt Wuppertal", "NW", (Liste(
        "/info_bekanntmachung.php", r"^$", _V, zeilen=True, zeilen_kennung=r"name=['\"]nr['\"]\s+value=['\"](\d+)['\"]"),), www=False),
    # Hamburg: „Übersicht vergebene Aufträge (UVgO)“ der Behörden und Hochschulen, je Auftrag ein PDF auf
    # dokumente.hamburg.de, Linktext „JJJJ-MM-TT <Dienststelle> <Gegenstand>“
    Stelle("hamburg.de", "Freie und Hansestadt Hamburg", "HH", (Liste(
        "/vergebene-auftraege-uvgo-212564", r"^/resource/blob/\d+/[0-9a-f]+/[^/]+\.pdf$", _V, datei_host="dokumente.hamburg.de",
        bereich=(r"<main\b", r"</main>")),)),
))
DVV_DOKUMENTE = replace(DVV_DOKUMENTE, stellen=DVV_DOKUMENTE.stellen + (
    # Kehl: „Informationen über Beauftragungen“ nach § 20 Abs. 3 VOB/A und § 30 Abs. 1 UVgO; die laufenden
    # Ausschreibungen stehen auf vergabe24 (eingebettet, nicht hier)
    # Linktext „Maßnahme, Gewerk (231 KB ) (11.05.2026)“: das Datum ist die Veröffentlichung, die Größe fällt weg
    Stelle("kehl.de", "Stadt Kehl", "BW", (Liste("/rathaus+_+politik/ausschreibungen", _DV.format(site="Kehl"), _V, datum_im_titel=True,
                                                 titel_nachspann=r"\s*\(\s*[\d.,]+\s*[KMG]B\s*\).*$"),)),
))
NOLIS = replace(NOLIS, stellen=NOLIS.stellen + (
    # Landkreis Osterholz: „Auftragsentscheidungen“ (VOB und UVgO) des Kreises und der Gemeinden, für die er vergibt;
    # Titel „Gemeinde Ritterhude: Maßnahme“. Datei-Kennungen zweimal gleich abgerufen (25.11.2026)
    Stelle("landkreis-osterholz.de", "Landkreis Osterholz", "NI", (Liste(
        "/unser-landkreis/kreisverwaltung/zentrale-vergabestelle/auftragsentscheidungen/", r"^/downloads/datei/[A-Za-z0-9+=/]+$", _V,
        linktext_ohne_endung=True, auftraggeber_titel=r"^((?:Landkreis|Gemeinde|Samtgemeinde|Stadt)\s[^:]+?)\s*:"),)),
))
WORDPRESS = replace(WORDPRESS, stellen=WORDPRESS.stellen + (
    # Dillingen/Saar: „Vergaben“ als Tabelle (Gegenstand, Verfahren, Unternehmen, beauftragt im, Zeitraum)
    Stelle("dillingen-saar.de", "Stadt Dillingen/Saar", "SL", (Liste("/vergaben/vergaben-2/", r"^$", _V, zeilen=True),)),
))

# --- Gesperrte Dateien (25.11.2026): nur Listenangaben -----------------------------------------------------------------
# Die iKISS-Stellen, deren Dateien hinter ``loadDocument.phtml``/``output/download.php`` unserem User-Agent mit HTTP 404
# antworten (im Browser mit dem Dokument; Prüfung je Stelle mit einer Datei am 25.11.2026). Wir umgehen die Sperre nicht
# (kein fremder User-Agent, kein Browser als Abrufer): die Einträge bestehen aus Titel, Rubrik und Datum der frei
# abrufbaren Listenseite (``Liste.gesperrt``). Übersicht aller Sperren: docs/sperren.md.
_IK_GESPERRT = r"^/loadDocument\.phtml\?|^/output/download\.php\?"
_IK_SPERRE = r"^/loadDocument\.phtml\?FID=[\d.]+&Ext=PDF$|^/output/download\.php\?fid=[\d.]+\.pdf$"


def _iks(pfad: str, links: str = _IK_SPERRE, **k) -> Liste:
    k.setdefault("tote_links_aus_liste", True)
    return _ik(pfad, links, **k)


IKISS = replace(IKISS, stellen=IKISS.stellen + (
    # Elmshorn „Informationen über Vergaben“ (§ 20 Abs. 3 VOB/A, § 30 UVgO), Titel „VOB/A - …“, Datum als Eigenschaft
    # 19.12.2026 (Nutzer-Test 2907f80): Dateien werden geladen, vorher nur Listenangaben (HTTP 404, ``_iks``). ``tote_links_aus_liste``:
    # antwortet eine Datei weiter mit 404, bleibt der Eintrag mit den Listenangaben erhalten
    Stelle("elmshorn.de", "Stadt Elmshorn", "SH", (_ik("/Rathaus-Politik/Ausschreibungen-Bekanntmachungen/Vergaben/", art=_V, tote_links_aus_liste=True),)),
    # Landkreis Tuttlingen: je Eintrag eine Überschrift unter dem Link (die Überschrift davor gehört zum vorigen Eintrag),
    # Art aus dem Titel („Information gemäß 20 (4) VOB/A über eine beabsichtigte …“ = ex ante)
    Stelle("landkreis-tuttlingen.de", "Landkreis Tuttlingen", "BW", (_iks("/Aktuelles-und-Informatives/Ausschreibungen/", art_muster=_IK_ART,
                                                                          datum_trennt=True),)),
    # Amt Lütjenburg: Rubriken „Bekanntgabe Ausschreibungen“ und „Bekanntgabe Ergebnisse“ (VOB, UVgO); Aufhebungen und
    # Eigenerklärungen gehören nicht dazu
    Stelle("amt-luetjenburg.de", "Amt Lütjenburg", "SH", (_iks("/Ihr-Amt-L%C3%BCtjenburg/Ausschreibungen/", kontext="ueberschrift_art",
        art_muster=((r"Bekanntgabe Ergebnisse", _V), (r"Bekanntgabe Ausschreibungen", _A)), ausschluss=r"Aufhebung"),)),
    # Amt Pinnau: je Gemeinde „Öffentliche Ausschreibungen“, „Vergebene Aufträge“, „Geplante Ausschreibungen“; ein Link
    # „Geplante Ausschreibungen“ ohne Gegenstand (als Überschrift gesetzte Datei unter „Vergebene Aufträge“). Geprüft wird
    # „Titel Linktext Pfad Kopf“, deshalb nicht „^…$“ (griff nie, Fehlerbericht 07.12.2026)
    Stelle("amt-pinnau.de", "Amt Pinnau", "SH", (_iks("/B%C3%BCrgerservice/Ausschreibungen-Vergaben/", kontext="ueberschrift_art",
        art_muster=((r"Vergebene Auftr", _V), (r"Geplante Ausschreibung", _P), (r"Öffentliche Ausschreibung", _A)),
        ausschluss=r"^Geplante Ausschreibungen Geplante Ausschreibungen "),)),
    # Amt Wittenburg: „Ausschreibungen“ (alle Arten, Art aus dem Titel) und „Vergebene Aufträge“; Titel „Stadt/Gemeinde … - …“
    Stelle("amt-wittenburg.de", "Amt Wittenburg", "MV", (
        _iks("/Verwaltung-Aktuelles/Ausschreibungen/", art_muster=_IK_ART, auftraggeber_titel=r"^((?:Stadt|Gemeinde|Amt)\s[^-]+?)\s+-\s"),
        _iks("/Verwaltung-Aktuelles/Vergaben/", art=_V, auftraggeber_titel=r"^((?:Stadt|Gemeinde|Amt)\s[^-]+?)\s+-\s"))),
    # Biberach an der Riß: „Öffentliche Ausschreibungen“, „Geplante beschränkte Ausschreibungen und beabsichtigte Vergaben“,
    # „Erteilte Aufträge“
    Stelle("biberach-riss.de", "Stadt Biberach an der Riß", "BW", (_iks("/Rathaus-und-Service/Ausschreibungen-Vergabeinformationen/",
        kontext="ueberschrift_art", art_muster=((r"Erteilte Auftr", _V), (r"Geplante|beabsichtigte", _P), (r"Öffentliche Ausschreibung", _A)),
        titel_vorspann=r"(?:Vergabebekanntmachung|Beabsichtigte Vergabebe?)\s*:\s*"),)),
    # Finsterwalde: je Maßnahme ein Absatz, darunter die Lose als Dateien („Los 23 - Estrich“)
    Stelle("finsterwalde.de", "Stadt Finsterwalde", "BB", (_iks("/Politik-Verwaltung/Stadt-Finsterwalde/%C3%96ffentliche-Ausschreibungen/",
        art=_A, kontext="absatz_vorher"),)),
    # Haan: „Ausschreibungen“ (mit Vergabenummer) und „Vergebene Aufträge“; Geschäfts- und Vertragsbedingungen nicht
    Stelle("haan.de", "Stadt Haan", "NW", (_iks("/Stadt-Rathaus/Verwaltung/Ausschreibungen-Vergaben/", kontext="ueberschrift_art",
        art_muster=((r"Vergebene Auftr", _V),), ausschluss=r"Geschäftsbedingungen|Vertragsbeding",
        titel_vorspann=r"Vergabebekanntmachung nach § ?\d+ VOB\s*"),)),
    # Landkreis Goslar: „Auftragsvergaben nach VOB“ bzw. „nach UVgO“ = vergebene Aufträge (§ 20 Abs. 3 VOB/A, NWertVO)
    Stelle("landkreis-goslar.de", "Landkreis Goslar", "NI", (_iks("/Wir-f%C3%BCr-Sie/Bekanntmachungen/Ausschreibungen-Vergabe/", art=_V),)),
    # Landkreis Aschaffenburg: „Vorinformationen“ und „Öffentliche Ausschreibungen und offene Verfahren“
    Stelle("landkreis-aschaffenburg.de", "Landkreis Aschaffenburg", "BY", (_iks("/Service-und-Verwaltung/Verwaltung/Ausschreibungen-und-Vergaben/",
        kontext="ueberschrift_art", art_muster=((r"Vorinformation", _P), (r"Öffentliche Ausschreibung", _A))),)),
    # Leonberg: Rubriken „Vorabinformationen“ und „Vergabeinformationen“ als <h2>, die Titel selbst in <h4> (und noch einmal als
    # Linktext: ``titel_doppelt``)
    Stelle("leonberg.de", "Stadt Leonberg", "BW", (_iks("/Wirtschaft-Bauen/Wirtschaft/Ausschreibungen/", kontext="ueberschrift_art",
        ueberschrift_bis=3, art_muster=((r"Vergabeinformationen", _V), (r"Vorabinformation", _P)), titel_doppelt=True),)),
    # Neubrandenburg: „Verfahren nach VgV“ (gesperrt, ``download.php``) und „Vergabebekanntmachung mit Auftragnehmer“
    # (``/media/custom``, frei); Formblätter fallen über ``FORMULAR`` weg
    Stelle("neubrandenburg.de", "Stadt Neubrandenburg", "MV", (_iks("/Wirtschaft-Stadtentwicklung/Ausschreibungen-Vergabe/",
        rf"{_IK_SPERRE}|^/media/custom/[\d_]+\.pdf$", kontext="ueberschrift_art",
        art_muster=((r"mit Auftragnehmer|Vergabebekanntmachung", _V), (r"Binnenmarktrelevanz|Interessenbekundung", _P),
                    (r"Verfahren nach VgV|Öffentliche Ausschreibung|Ausschreibungen nach UVgO", _A)),
        ausschluss=r"Bieterangaben|^Vergabeordnung\b"),)),
    # Neustadt an der Weinstraße: „Vergebene Aufträge“ und „Vergebene Aufträge der Landesgartenschau 2027 …“
    Stelle("neustadt.eu", "Stadt Neustadt an der Weinstraße", "RP", (_iks("/Rathaus-Politik/Ausschreibungen/", art=_V,
        auftraggeber_titel=r"^(LGS 2027 gGmbH)\b"),)),
    # Kreis Schleswig-Flensburg: Tabelle „Vergabenummer | Maßnahme/Leistung | Datum“ der vergebenen Aufträge
    Stelle("schleswig-flensburg.de", "Kreis Schleswig-Flensburg", "SH", (Liste("/Aktuelles/Ausschreibungen-/Vergabeinformationen-/",
        r"^$", _V, zeilen=True),)),
    # Ratekau: „Vergebene Aufträge“ je Jahr („Laufende Ausschreibungen“ zurzeit leer)
    Stelle("ratekau.de", "Gemeinde Ratekau", "SH", (_iks("/Aktuelles/Ausschreibungen/", art=_V, titel_nachspann=r"\s*Veröffentlichung Homepage$"),)),
    # Giesen: „Auftragsbekanntmachung“ = Auftragsvergaben nach VOB/A und UVgO („Auftragsvergabe Auftragsgegenstand: …“)
    Stelle("giesen.de", "Gemeinde Giesen", "NI", (_iks("/Bauen-Wirtschaft/Auftragsbekanntmachung/", art=_V,
        titel_vorspann=r"Auftragsvergabe\s+Auftragsgegenstand\s*:\s*"),)),
    # Amt Stralendorf: drei Unterseiten (vergebene Aufträge, Binnenmarktrelevanz, geplante und laufende Ausschreibungen)
    Stelle("amt-stralendorf.de", "Amt Stralendorf", "MV", (
        _iks("/Aktuelles/Ausschreibungen-und-Vergaben/Mitteilung-%C3%BCber-erfolgte-Auftragsvergabe/", art=_V, bindestrich=True),
        _iks("/Aktuelles/Ausschreibungen-und-Vergaben/Binnenmarktrelevanz/", art=_P, bindestrich=True),
        _iks("/Aktuelles/Ausschreibungen-und-Vergaben/Geplante-und-laufende-Ausschreibungen/", art_muster=_IK_ART, bindestrich=True))),
))
CONTENTXXL = replace(CONTENTXXL, stellen=CONTENTXXL.stellen + (
    # Landkreis Uelzen: in Welle 10 nicht angebunden (404); am 25.11.2026 liefern die Dateien über ``ResourceImage`` das PDF.
    # Rubriken „Öffentliche Ausschreibungen“, „Informationen über beabsichtige beschränkte Ausschreibungen“, „Bekanntgabe
    # von Auftragsvergaben“; die Titel der Dateien stehen selbst in <h6>
    Stelle("landkreis-uelzen.de", "Landkreis Uelzen", "NI", (Liste(
        "/home/landkreis-uelzen-politik-verwaltung-wirtschaft/verwaltung/ausschreibungen-und-vergaben.aspx", _CXXL,
        kontext="ueberschrift_art", ueberschrift_bis=5,
        art_muster=((r"beabsichtig", _P), (r"Auftragsvergaben", _V), (r"Öffentliche Ausschreibung", _A)),
        titel_nachspann=r"\s*\(\s*\)$", id_parameter="raid", datei_pfad="/ResourceImage.aspx?raid={id}"),)),
))

# --- Welle 26, zweites Paket (26.11.2026): weitere Städte und Kreise aus dem Städte-Ex-post-Abgleich ----------------------
# Zurückgestellt: Trier (zwei Sammel-PDFs, je Zeile ein Auftrag), Kreis Stormarn (unbeschriftete Textblöcke „Vergabe Nr.
# 248 vom …“), Braunschweig „Auftragsvergaben“ (eigene IES-Vorlage mit Definitionslisten), Lübeck (Suche per Skript),
# Landkreis Hersfeld-Rotenburg (Tabellen der laufenden Ausschreibungen, Bekanntmachungen bei HAD).
TYPO3 = replace(TYPO3, stellen=TYPO3.stellen + (
    # Samtgemeinde Land Hadeln „Ex-Post-Transparenz“: „<Mitgliedsgemeinde> | Maßnahme - Gewerk“
    Stelle("samtgemeinde-land-hadeln.de", "Samtgemeinde Land Hadeln", "NI", (Liste(
        "/bauen-wirtschaft/ex-post-transparenz.html", r"^/fileadmin/user/FB3-Ex-Post/.+\.pdf$", _V),)),
    # Erzgebirgskreis: Rubriken als <h3> („Aktuelle Vergabeverfahren“, „Beabsichtigte Vergabeverfahren“, „Vergebene
    # Aufträge nach VOB, VOL“ mit Unterrubriken in <h5>), Linktext „TT.MM.JJJJ vergebener Auftrag: …“; Formblätter nicht
    Stelle("erzgebirgskreis.de", "Erzgebirgskreis", "SN", (Liste(
        "/landratsamt-service/aus-der-verwaltung/ausschreibungen-vob-vol-vgv", r"^/fileadmin/PDFs/Zentrale_Vergabestelle/.+\.pdf$",
        # manche Linktexte sind nur der Dateiname („Infopflicht_Website_FS_Mab._Turnvater-Jahn-Weg__LED-Umrüstung.pdf“)
        # Die Ausschreibungen der Abteilung Bau, Verkehr und Umwelt laufen über evergabe.de (Bestand von evergabe-de); ihr
        # Linktext ist der Anfang der Bekanntmachung („Vergabenummer: … Stelle, die die Vergabeunterlagen abgibt …“)
        kontext="ueberschrift_art", ueberschrift_bis=3, linktext_ohne_endung=True, unterstrich=True, ausschluss=r"^Vergabenummer\s*:",
        titel_vorspann=r"vergebener Auftrag\s*[:;]\s*|Infopflicht – Website – ", titel_nachspann=r"\s*\.pdf$",
        art_muster=((r"Vergebene Auftr", _V), (r"Beabsichtigte", _P), (r"Vergabeverfahren|Ausschreibung", _A))),)),
))
IONAS = replace(IONAS, stellen=IONAS.stellen + (
    # VG Oberes Glantal „Vergabebekanntmachungen gem. § 20 Abs. 3 VOB/A; § 30 UVgO“: Dateitabelle, Linktext = Dateiname
    # „900-FV-26-16_G3 Hausalarmierung GS Waldmohr.pdf“, Datum in der Zeile
    Stelle("vgog.de", "Verbandsgemeinde Oberes Glantal", "RP", (Liste(
        "/vg_oberes_glantal/Aktuelles/Ausschreibungen/Vergabebekanntmachungen/",
        r"^/vg_oberes_glantal/Aktuelles/Ausschreibungen/Vergabebekanntmachungen/[^/]+\.pdf$", _V, kontext="tr", datum_im_titel=True,
        unterstrich=True, titel_vorspann=r"\d{3}-[A-Z]{2}-\d{2}-\d+(?:\s*[-–]\s*G\d+)?\s*(?:–\s*)?(?:Vergabebekanntmachung\s*–\s*)?",
        titel_nachspann=r"\s*\.pdf\b.*$"),)),
))
DVV_DOKUMENTE = replace(DVV_DOKUMENTE, stellen=DVV_DOKUMENTE.stellen + (
    # Rastatt „Vergebene Aufträge VOB/A“: je Auftrag ein Akkordeon-Kopf „Gegenstand, Projekt-Nr.: ZVS-2026-007,
    # Veröffentlichungsdatum: 3. November 2026“ und darin der Link „Mehr Infos (PDF)“
    Stelle("rastatt.de", "Stadt Rastatt", "BW", (Liste(
        "/rathaus-und-politik/stadtverwaltung/amtliche-veroeffentlichungen/vergebene+auftraege", _DV.format(site="Rastatt-Stadt"), _V,
        kontext="ueberschrift", datum_text=r"Veröffentlichungsdatum:\s*(\d{1,2}\.\s*[A-Za-zäÄ]+\s+\d{4}|\d{1,2}\.\d{1,2}\.\d{4})",
        titel_nachspann=r",\s*Projekt-Nr\..*$"),)),
    # Landkreis Tübingen: Abschnitt „Bekanntmachung vergebener Aufträge“ („Entscheidung VOB-Vergabe …“); die übrigen
    # Abschnitte (EU-Vorabbekanntmachungen mit Anlagen, Verweise auf Plattformen) gehören nicht dazu
    Stelle("kreis-tuebingen.de", "Landkreis Tübingen", "BW", (Liste(
        "/wirtschaft_+tourismus/wirtschaft/ausschreibungen/aktuelle-ausschreibungen",
        r"^/site/LRA-Tuebingen-Internet-2022/get/params_E-?\d+/\d+/.+\.pdf$", _V,
        bereich=(r"Bekanntmachung vergebener Auftr", r"</main>|<footer"),
        titel_vorspann=r"Entscheidung (?:VOB|UVgO|VOL|VgV)-Vergabe\s*", titel_nachspann=r"\s*\(PDF/[^)]*\)$"),)),
))
IKISS = replace(IKISS, stellen=IKISS.stellen + (
    # Walsrode „Vergebene Aufträge“ (Dateien unter /media/custom, frei abrufbar); Datum vorn mit Monatsnamen
    Stelle("stadt-walsrode.de", "Stadt Walsrode", "NI", (_ik("/Wir-f%C3%BCr-Sie/Aktuelles/Vergebene-Auftr%C3%A4ge/", art=_V,
        datum_text=r"^(\d{1,2}\.\s*[A-Za-zäÄ]+\s+\d{4})\b", titel_vorspann=r"\d{1,2}\.\s*[A-Za-zäÄ]+\s+\d{4}\s*"),)),
))
KOMMUNAL_SONSTIGE = replace(KOMMUNAL_SONSTIGE, stellen=KOMMUNAL_SONSTIGE.stellen + (
    # Lüneburg (Neos): Downloadlisten „Öffentliche Ausschreibungen“ und „Ex-Ante-/Ex-Post-Transparenz“, je Datei ein
    # Text „Ex-Post-Transparenz: Gegenstand“ und ein Link „Download“
    Stelle("hansestadt-lueneburg.de", "Hansestadt Lüneburg", "NI", (Liste(
        "/rathaus/aktuelles/ausschreibungen.html", r"^/_Resources/Persistent/.+\.pdf$", kontext="div",
        art_muster=((r"Ex-Post", _V), (r"Ex-Ante", _P)), titel_vorspann=r"Ex-(?:Post|Ante)-Transparenz\s*:\s*",
        titel_nachspann=r"\s*\(\s*pdf\s*/[^)]*\)\s*$"),)),
    # Lohne (active-city): „Information über aktuell laufende Ausschreibungen“ (Verweise auf das Deutsche
    # Ausschreibungsblatt, Bestand von dab-kommunal) und „Informationen über vergebene Aufträge gemäß § 20 (3) VOB/A bzw.
    # § 30 UVgO“ als Detailseiten city_info show.cfm
    Stelle("lohne.de", "Stadt Lohne (Oldenburg)", "NI", (_so18(
        "/Buergerservice/Ausschreibungen.htm", r"^/city_info/display/dokument/show\.cfm\?region_id=\d+&id=\d+$",
        abfrage_behalten=r"/show\.cfm$", art=_V, titel_vorspann=r"Vergebener Auftrag\s*:\s*",
        bereich=(r"Informationen über vergebene Auftr", r"</main>|<footer|Per Feed abonnieren")),)),
))

# --- Welle 27 (27.11.2026): weitere Ex-post-Listen aus dem Abgleich der Städte und kleinen Kommunen (Recherche 25.11.) ---
# Zurückgestellt: Haselünne (Tabellen je Auftraggeber, auch Vereine mit Fördermitteln), Pasewalk, Amt Rehna und Amt
# Stargarder Land (Linktexte ohne Gegenstand: „Information nach § 20 Absatz 3 VOB/A über die Erteilung eines Auftrages“,
# „Bekanntmachung_E45677283“), VG Herxheim (die Liste führt laufende Ausschreibungen mit Frist), Bad Bramstedt, Bad
# Münder, Rheinfelden, Hatten und Schaumburg (Text bzw. Detailseiten, eigener Bau), Föhr-Amrum (Bekanntmachungen
# aller Art je Gemeinde).
IONAS = replace(IONAS, stellen=IONAS.stellen + (
    # VG Lauterecken-Wolfstein „Vergebene Aufträge“: Downloadliste, Linktext = Dateiname „OG Aschbach, Maßnahme, Gewerk.pdf“
    Stelle("vg-lw.de", "Verbandsgemeinde Lauterecken-Wolfstein", "RP", (Liste(
        "/aktuelles/zentrale-vergabestelle/vergebene-auftraege/", r"^/aktuelles/zentrale-vergabestelle/vergebene-auftraege/[^/]+\.pdf$", _V,
        titel_nachspann=r"\s*\.pdf\b.*$"),)),
    # VG Weißenthurm „Vergebene Aufträge“: Nachrichtenkacheln, die direkt auf „…-mitteilung-ueber-die-auftragsvergabe.pdf“
    # zeigen; Linktext „17.11.2026 Gegenstand 17.11.2026 Mehr“
    Stelle("verbandsgemeindeweissenthurm.de", "Verbandsgemeinde Weißenthurm", "RP", (Liste(
        "/buergerservice-rathaus/vergabe/vergebene-auftraege/", r"^/buergerservice-rathaus/vergabe/vergebene-auftraege/[^/]+/[^/]+\.pdf$", _V,
        datum_text=r"^(\d{1,2}\.\d{1,2}\.\d{4})\b", titel_vorspann=r"\d{1,2}\.\d{1,2}\.\d{4}\s*",
        titel_nachspann=r"\s*\d{1,2}\.\d{1,2}\.\d{4}\s*Mehr\s*$"),)),
))
NOLIS = replace(NOLIS, stellen=NOLIS.stellen + (
    # Landkreis Nienburg/Weser „Abgeschlossene Vergabeverfahren“: Dateiliste, Linktext = Gegenstand
    Stelle("lk-nienburg.de", "Landkreis Nienburg/Weser", "NI", (_no("/buergerservice/ausschreibungen-vergaben/vergebene-auftraege/", _V,
                                                                   ausschluss=r"Gemeindeverzeichnis"),)),
))
VERWALTUNGSPORTAL = replace(VERWALTUNGSPORTAL, stellen=VERWALTUNGSPORTAL.stellen + (
    # Bad Dürrenberg „Vergebene Aufträge“: je Auftrag zwei Links auf dasselbe VHB-Formblatt 341 (Gegenstand, darunter die
    # Vergabenummer „(2026-40-SGS-PU)“)
    Stelle("badduerrenberg.de", "Stadt Bad Dürrenberg", "ST", (_vp("/seite/504953/vergebene-auftr%C3%A4ge.html", art=_V),)),
))
IKISS = replace(IKISS, stellen=IKISS.stellen + (
    # Landkreis Hildburghausen „Vergebene Aufträge“: Dateien unter /media/custom frei; die unter /media/custom/safe antworten
    # unserem User-Agent mit HTTP 404 (Abruf 27.11.2026) – Sperre, keine Umgehung, nur Listenangaben (docs/sperren.md)
    # Welle 37 (29.11.2026) Bad Bramstedt: Abschnitt „Vergebene Aufträge“, nur die eigenen PDFs; die Weiterleitungen
    # (``redirect.phtml``) führen auf DTVP-Projekte, die über ``dtvp`` kommen
    Stelle("bad-bramstedt.de", "Stadt Bad Bramstedt", "SH", (_ik(
        "/Stadtportal/Ausschreibungen/", r"^/output/download\.php\?fid=[\d.]+$", art=_V,
        bereich=(r'<h2 class="toggler-title">\s*Vergebene Auftr', r'<h2 class="toggler-title"|</main>|<footer'),
        pdf_auftraggeber=r"Auftraggebers:\s*(.+?)\s+Bleeck\b"),)),
    Stelle("landkreis-hildburghausen.de", "Landkreis Hildburghausen", "TH", (_ik(
        "/Aktuelles/Vergabe-%C3%B6ffentlicher-Auftr%C3%A4ge/Vergebene-Auftr%C3%A4ge/", r"^/media/custom/(?:safe/)?[\d_]+\.pdf$", art=_V,
        tote_links_aus_liste=True),)),
))

# --- Welle 28 (27.11.2026): nächstes Paket aus dem Ex-post-Abgleich ------------------------------------------------------
# Zurückgestellt: Bonn (verweist auf vmp-rheinland, schon angebunden), Kreis Dithmarschen (HTTP 403 für unseren
# User-Agent, keine Umgehung), Sammel-PDFs (Erkelenz, Melle, Aalen, Nord-Elm, Mettlach, Diepholz), Bad Laer (alte und
# Ex-ante-Mitteilungen gemischt), Brake (letzte Einträge 2021).
IONAS = replace(IONAS, stellen=IONAS.stellen + (
    # VG Schweich „Ausschreibungen und Vergaben“: Downloadliste „Vergebene Aufträge“ (Ordner aktuelle-vergebene-auftraege),
    # Linktext „OG Fell, Friedhof - Neukonzeption“; die laufenden Verfahren (aktuelle-vergabeverfahren) gehören nicht dazu
    Stelle("schweich.de", "Verbandsgemeinde Schweich an der Römischen Weinstraße", "RP", (Liste(
        "/verwaltung-buergerservice/ausschreibungen-und-vergaben/",
        r"^/verwaltung-buergerservice/ausschreibungen-und-vergaben/aktuelle-vergebene-auftraege/[^/]+\.pdf$", _V,
        titel_nachspann=r"\s*\.pdf\b.*$"),)),
))
WORDPRESS = replace(WORDPRESS, stellen=WORDPRESS.stellen + (
    # Essen (Oldenburg): je Auftrag eine Überschrift (h4, Gegenstand) und darunter der Link „Information nach § 20 Abs. 3
    # VOB/A bzw. § 30 Abs. 1 UVgO über die Erteilung eines Auftrages“; „Hinweis Ausschreibung“ = laufende Ausschreibung
    Stelle("essen-oldb.de", "Gemeinde Essen (Oldenburg)", "NI", (Liste(
        "/wirtschaft-bauen/oeffentliche-auschreibungen/", _WP_PDF, kontext="ueberschrift",
        titel_nachspann=r"\s*–\s*(?:Information nach|Hinweis Ausschreibung).*$",
        art_muster=((r"Anzeige_Ausschreibung|Hinweis Ausschreibung", _A), (r"Ex_Post|Erteilung|beauftragung|Information", _V))),)),
    # Südliches Anhalt (Elementor): Abschnitt „Informationen über vergebene Aufträge gemäß § 30 (1) UVgO und § 20 (3)
    # VOB/A“, Linktext = Dateiname mit Unterstrichen; die laufenden Ausschreibungen darüber gehören nicht dazu
    Stelle("suedliches-anhalt.de", "Stadt Südliches Anhalt", "ST", (Liste(
        "/ausschreibungen/", _WP_PDF, _V, bereich=(r"Informationen über vergebene Auftr", r"</main>|<footer"), bindestrich=True),)),
))
IKISS = replace(IKISS, stellen=IKISS.stellen + (
    # Landkreis Cuxhaven „Auftragsvergaben“ (Ex-Post-Transparenz): Dateien unter /media/custom frei; Linktext mit
    # vorangestellter Vergabenummer „26-028na-B-18 …“
    Stelle("landkreis-cuxhaven.de", "Landkreis Cuxhaven", "NI", (_ik(
        "/Verwaltung-Ver%C3%B6ffentlichungen/%C3%96ffentliche-Ausschreibungen/Auftragsvergaben/", art=_V,
        titel_vorspann=r"\d{2}-\d{3}[a-z]*-[A-Z]-\d+\s*", bereich=(r'role="main"', r"</section>")),)),  # ohne <main>; Seitenleiste nicht
    # Ludwigslust „Auftragsvergaben“: Datum ISO vor dem Titel; die Dateien (loadDocument.phtml) antworten unserem
    # User-Agent mit HTTP 404 (Abruf 27.11.2026) – Sperre, nur Listenangaben (docs/sperren.md)
    Stelle("ludwigslust.de", "Stadt Ludwigslust", "MV", (_iks(
        "/Politik-Verwaltung/Verwaltung/Ausschreibungen-und-Vergaben/Auftragsvergaben/", art=_V, titel_vorspann=r"(?:\d{4}-\d{2}-\d{2})?[\s_]*"),)),  # „2026-06-05_Brückenpruefungen“
))

# --- Welle 29 (27.11.2026): Dateilisten kleiner Kommunen mit dem Gegenstand im Linktext (Recherche „Bauweg C1“) ---------
# Zurückgestellt: Arzfeld (Dateinamen „…_vergabebekanntmachung.pdf“ – in RLP auch für Ausschreibungen üblich, Art
# unklar), Horst-Herzhorn und Neudenau (Linktext ohne Gegenstand bzw. Dateiname des Formulars), Freilassing und Morbach
# (Bekanntmachungen aller Art gemischt), Eschershausen-Stadtoldendorf (Einträge 2025), Vlotho (Umleitung), Barsbüttel
# und Gnarrenburg (ohne Dateilinks im Abruf), Geestequelle, Löcknitz-Penkun, Gnoien (eigene CMS, nächstes Paket), VG
# Selters (Tabelle: Maßnahme nur in der ersten Zeile einer Gruppe, daneben das Ablaufdatum der Information) und Amt Bad
# Bramstedt-Land (Textblock je Auftrag mit Verfahren und Maßnahme über dem Link – Fall für kommunal-textbloecke).
_IO_PDF = r"[^/]+\.pdf$"
IONAS = replace(IONAS, stellen=IONAS.stellen + (
    # VG Eisenberg (Pfalz) „Bekanntmachung vergebener Aufträge“: „Information Zuschlagserteilung - Gegenstand“
    Stelle("vg-eisenberg.de", "Verbandsgemeinde Eisenberg (Pfalz)", "RP", (Liste(
        "/rathaus/ausschreibungen/vergebene-auftraege/", r"^/rathaus/ausschreibungen/vergebene-auftraege/" + _IO_PDF, _V,
        titel_vorspann=r"Information Zuschlagserteilung\s*[-–]\s*", titel_nachspann=r"\s*\.pdf\b.*$"),)),
    # Handewitt „Auftragsvergaben – Veröffentlichung“: Dateiname „(Vorlage) UVgO u. VOB Veröffentlichung Gegenstand.pdf“
    Stelle("gemeinde-handewitt.de", "Gemeinde Handewitt", "SH", (Liste(
        "/de/wirtschaft-bauen-umwelt/bauen-und-wohnen/wohnbebauung/auftragsvergaben-veroeffentlichung/",
        r"^/de/wirtschaft-bauen-umwelt/bauen-und-wohnen/wohnbebauung/auftragsvergaben-veroeffentlichung/[^/]+\.(?:pdf|docx)$", _V,
        titel_vorspann=r"(?:Vorlage\s+)?UVgO (?:u\. VOB )?Veröffentlichung\s*", titel_nachspann=r"\s*\.(?:pdf|docx)\b.*$"),)),
    Stelle("otterbach-otterberg.de", "Verbandsgemeinde Otterbach-Otterberg", "RP", (Liste(
        "/service/ausschreibungen/vergebene-auftraege/", r"^/service/ausschreibungen/vergebene-auftraege/" + _IO_PDF, _V,
        titel_nachspann=r"\s*\.pdf\b.*$"),)),
    # VG Monsheim: je Vergabe ein Unterordner (zv-06-2026/…)
    Stelle("vg-monsheim.de", "Verbandsgemeinde Monsheim", "RP", (Liste(
        "/buergerservice-verwaltung/aktuelles/zentrale-vergabestelle/vergebene-auftraege/",
        r"^/buergerservice-verwaltung/aktuelles/zentrale-vergabestelle/vergebene-auftraege/(?:[^/]+/)?" + _IO_PDF, _V,
        titel_nachspann=r"\s*\.pdf\b.*$"),)),
    # Stadland: Ausschreibungen (…-oeffentliche-ausschreibung.pdf) und Informationen über Zuschlagserteilungen in einer Liste
    Stelle("stadland.de", "Gemeinde Stadland", "NI", (Liste(
        "/gemeinde-rathaus/aktuelles/ausschreibungen/", r"^/gemeinde-rathaus/aktuelles/ausschreibungen/" + _IO_PDF,
        art_muster=((r"zuschlagserteilung", _V), (r"ausschreibung", _A)), titel_nachspann=r"\s*\.pdf\b.*$"),)),
))
VERWALTUNGSPORTAL = replace(VERWALTUNGSPORTAL, stellen=VERWALTUNGSPORTAL.stellen + (
    # Amt Klützer Winkel: „Gemeinde …: Gegenstand“; Art aus dem Dateinamen (341 = Vergabebekanntmachung, 113 = Vorankündigung)
    Stelle("kluetzer-winkel.de", "Amt Klützer Winkel", "MV", (_vp("/seite/304915/vergaben.html",
        art_muster=((r"341|Vergabebekanntmachung|Beauftragung|Zuschlag", _V), (r"113|beabsichtigte|Vorankuendigung", _P), (r"Bekanntmachung", _A)),
        auftraggeber_titel=r"^((?:Gemeinde|Stadt)\s[^:]+):"),)),
    # Insel Poel: Ausschreibungen (121_Bekanntmachung_E…) und Vergaben (341, „Information über eine Beauftragung“) gemischt
    Stelle("ostseebad-insel-poel.de", "Gemeinde Ostseebad Insel Poel", "MV", (_vp("/seite/756925/ausschreibungen-vergaben.html",
        art_muster=((r"341|Beauftragung|Zuschlag", _V), (r"beabsichtigt", _P), (r"Bekanntmachung", _A))),)),
    # Kalbe (Milde) „Ausschreibungen“: Bekanntmachungen öffentlicher Ausschreibungen und Vergaben gemischt
    Stelle("stadt-kalbe-milde.de", "Stadt Kalbe (Milde)", "ST", (_vp("/seite/618539/ausschreibungen.html",
        art_muster=((r"341|Beauftragung|Zuschlag|vergeben", _V), (r"beabsichtigt", _P), (r"Ausschreibung|Bekanntm", _A)), ausschluss=r"^Lageplan"),)),
))
TYPO3 = replace(TYPO3, stellen=TYPO3.stellen + (
    # VG Kastellaun: Ordner „Erfolge_Ausschreibungen“ = Bekanntmachungen der Zuschlagserteilung. Die Dateien antworteten
    # unserem User-Agent am 27.11.2026 mit HTTP 403 (bis 27.12. nur Listenangaben). Seit 28.12.2026 Nutzer-Test (4f37f26, c3575e7):
    # die Dateien werden geladen. Das 403 ist ein Hotlink-Schutz (Prüfung der Sperren-Sitzung 28.12.: ohne Referer 403, auch im
    # Browser; mit der Listenseite als Referer 200) – ``referer``; bei 404 bleibt der Eintrag mit den Listenangaben (docs/sperren.md)
    Stelle("kastellaun.de", "Verbandsgemeinde Kastellaun", "RP", (Liste(
        "/rathaus/verwaltung/oeffentliche-ausschreibungen/",
        r"^/fileadmin/user_upload/downloads/2019/Rathaus/Öffentl\. Ausschreibung/(?:Erfolge|Beschraenkte)_Ausschreibungen/[^/]+\.pdf$", _V,
        # 02.12.2026: vier Vergaben liegen im Ordner der beschränkten Ausschreibungen, maßgeblich ist der Abschnitt der Seite
        bereich=(r"<h2[^>]*>\s*Erfolgte Ausschreibungen", r"</main>|<footer"), tote_links_aus_liste=True,
        referer=True),)),  # 28.12.2026: Hotlink-Schutz, ohne Referer 403 (Prüfung der Sperren-Sitzung)
    # Bad Friedrichshall „Vergebene Aufträge“: Maßnahme als Überschrift, Linktext „Hier finden Sie die Informationen“
    Stelle("friedrichshall.de", "Stadt Bad Friedrichshall", "BW", (Liste(
        "/de/unser-bfh/ausschreibungen/vergebene-auftraege", r"^/fileadmin/Dateien/Ausschreibungen/Vergabe_Informationen/[^/]+\.pdf$", _V,
        kontext="ueberschrift", titel_nachspann=r"\s*[–-]?\s*Hier finden Sie die Informationen\s*$"),)),
))
WORDPRESS = replace(WORDPRESS, stellen=WORDPRESS.stellen + (
    # Schmalkalden: nur der Abschnitt „Abgeschlossene Ausschreibungen“ („Bekanntmachung vergebener Auftrag-Winterdienst“)
    Stelle("schmalkalden.de", "Stadt Schmalkalden", "TH", (Liste(
        "/ausschreibungen-2/", _WP_PDF, _V, bereich=(r"Abgeschlossene Ausschreibungen", r"</main>|<footer"),
        titel_vorspann=r"Bekanntmachung vergebener Auftr(?:ag|äge)\s*[-–]?\s*", bindestrich=True),)),
))

# --- Welle 30 (28.11.2026): die in Welle 29 zurückgestellten Stellen mit eigenem Aufbau ------------------------------------
# Löcknitz-Penkun steht als Textblöcke in kommunal_textbloecke. Weiter zurückgestellt: VG Selters (die Maßnahme steht nur in
# der ersten Tabellenzeile einer Gruppe, die übrigen Zeilen nennen nur das Los – eine Zuordnung über Zeilen hinweg wäre
# geraten).
KOMMUNAL_SONSTIGE = replace(KOMMUNAL_SONSTIGE, stellen=KOMMUNAL_SONSTIGE.stellen + (
    # Amt Gnoien: zwei Tabellen mit demselben Vorspann („… wurden Aufträge erteilt“); „Bekanntmachung über zu vergebene Aufträge“
    # sind Ankündigungen (VHB 113, angesehen 02.12.2026), „Bekanntmachung über vergebene Aufträge“ die Vergaben (L 341):
    # Tabelle Maßnahme | Vergabe-Nr. | veröffentlicht am, Linktext „Gemeinde … - Gegenstand“, das Amt vergibt für seine
    # Gemeinden. Die Zeile liefert das Datum der Veröffentlichung; Nummer und Datum fallen aus dem Titel
    Stelle("amt-gnoien.de", "Amt Gnoien", "MV", (Liste(
        "/Auftraege.cfm", r"^/fckresources/File/Ausschreibungen/(?:Vergabeauftr_ge|vergebene_Auftr_ge/Neu)/[^/]+\.pdf$", kontext="tr",
        art_muster=((r"/vergebene_Auftr_ge/", _V), (r".", _P)),
        datum_text=r"(\d{2}\.\d{2}\.\d{4})\s*$", titel_nachspann=r"\s+\S+/\S+/\d{4}\s+\d{2}\.\d{2}\.\d{4}\s*$",
        auftraggeber_titel=r"^((?:Gemeinde|Amt|Stadt|Warbelstadt)\s.+?)\s+[-–]\s"),)),
    # Samtgemeinde Geestequelle (Jimdo): „Auftragsvergaben nach VOB/A und UVGO“, je Maßnahme eine Überschrift, je Gewerk
    # ein Downloadmodul (Titel im Modul, Dateiname „341 Information über Auftrag <Firma>.pdf“)
    Stelle("geestequelle.de", "Samtgemeinde Geestequelle", "NI", (Liste(
        "/b%C3%BCrgerservice-1/ausschreibungen-vergaben/", r"^/app/download/\d+/[^/]+\.pdf$", _V, kontext="ueberschrift",
        titel_modul=(r'class="j-module n j-downloadDocument', r'class="cc-m-download-title">(.*?)</div>'),
        bereich=(r"Auftragsvergaben nach VOB/A", r'id="cc-m-[^"]*"[^>]*><h\d[^>]*>\s*Kontakt|</body>')),)),
))
NOLIS = replace(NOLIS, stellen=NOLIS.stellen + (
    # Welle 38 (29.11.2026) Landkreis Oldenburg „Dokumentation gem. § 20 VOB/A“: je Schule ein Akkordeon (h5; darin teils h6 mit dem
    # Jahr), darin VHB-Formblätter 341 als Dateien; zeitweise Hinweisseite davor. Ex-post-Seite daneben: nur Verweise auf
    # vergabe-niedersachsen
    Stelle("oldenburg-kreis.de", "Landkreis Oldenburg", "NI", (_no(
        "/landkreis-und-verwaltung/vergabeportal-landkreis-oldenburg/dokumentation-gem-20-vob-a/", _V, kontext="ueberschrift",
        ueberschrift_bis=5),)),
    # Gnarrenburg „Zuschlagserteilungen“ (die Seite „Ausschreibungen“ verweist nur auf die Vergabeplattform)
    Stelle("gnarrenburg.de", "Gemeinde Gnarrenburg", "NI", (_no(
        "/rathaus-buergerservice/bekanntmachungen/zuschlagserteilungen/", _V, bereich=(r"<main\b", r"</main>"),
        titel_vorspann=r"(?:Auftragsvergabe|Zuschlagserteilung)\s*:\s*"),)),
))
VERWALTUNGSPORTAL = replace(VERWALTUNGSPORTAL, stellen=VERWALTUNGSPORTAL.stellen + (
    # Amt Bad Bramstedt-Land „Vergebene Aufträge“: je Auftrag ein Kasten mit Verfahren, Maßnahme und Gewerk als Absätze über
    # dem Link (Formblatt 341 „Information über eine Beauftragung …“ als Linktext). Titel = Kopf des Kastens; ein Linktext
    # mit Formblatt bzw. „Information über …“ fällt weg (er wiederholt den Gegenstand), einer mit eigenem Gewerk bleibt
    # (Weddelbrook: zwei Dateien in einem Kasten, „…VOB_F_2024.10_-_Fenster_u._Tueren_sig“)
    Stelle("amt-bad-bramstedt-land.de", "Amt Bad Bramstedt-Land", "SH", (_vp(
        "/seite/560156/vergebene-auftr%C3%A4ge.html", art=_V, kontext="teaser",
        titel_nachspann=r"\s+–\s+(?:\d{3}[\s_]|145-|Information|Formular|Auftragsbekanntmachung|Bekanntmachung Auftragserteilung$)[^–]*$",
        datum_text=r"Auftragsbekanntmachung vom (\d{1,2}\.\d{1,2}\.\d{4})"),)),
))

# --- Welle 33 (28.11.2026): VG Herxheim (zurückgestellte Stelle, Neubewertung der Recherche-Sitzung) -------------------------
IONAS = replace(IONAS, stellen=IONAS.stellen + (
    # VG Herxheim „Zentrale Vergabestelle“: oben laufende Ausschreibungen („(Sub. TT.MM.JJJJ, HH Uhr)“), unten Akkordeons;
    # nur das Akkordeon „Information nach § 20 Absatz 3 VOB/A … (FB 341)“ (#accordion-2-1) ist ex post: je Auftrag ein Link
    # „<Maßnahme>; <Gewerk> (bis TT.MM.JJJJ)“ auf das ausgefüllte FB 341 (Auftragnehmer, Vergabenummer, Zeitraum). „bis …“ ist
    # das Ende des Aushangs (danach verschwindet der Eintrag), kein Datum der Veröffentlichung; FB 113 (#accordion-2-2) ist
    # die Vorinformation und bleibt weg
    Stelle("vg-herxheim.de", "Verbandsgemeinde Herxheim", "RP", (Liste(
        "/infrastruktur/wirtschaft-gewerbe/ausschreibungen/zentrale-vergabestelle/",
        r"^/infrastruktur/wirtschaft-gewerbe/ausschreibungen/zentrale-vergabestelle/(?:beschraenkte-ausschreibungen|freihaendige-vergaben)/"
        + _IO_PDF, _V, bereich=(r'id="accordion-2-1"', r'href="#accordion-2-2"'),
        titel_nachspann=r"\s*\(bis\s+\d{1,2}\.\d{1,2}\.\d{4}\)\s*$"),)),
))

# --- Welle 35 (28.11.2026): Schneverdingen (zurückgestellte Stelle, Neubewertung der Recherche-Sitzung) -------------------
KOMMUNAL_SONSTIGE = replace(KOMMUNAL_SONSTIGE, stellen=KOMMUNAL_SONSTIGE.stellen + (
    # Schneverdingen „Öffentliches Auftragswesen (Ex-Post-Transparenz)“ (contentXXL, tabid-8527): li.news mit Link
    # „TT.MM.JJJJ: Gegenstand“ auf eine Detailseite (Tabelle Auftraggeber, Verfahren, Ort, Gegenstand, beauftragtes
    # Unternehmen); die Links sind relativ zu ``<base href>`` = Wurzel der Website. Die Ex-ante-Seite (tabid-9584) bleibt weg
    Stelle("schneverdingen.de", "Stadt Schneverdingen", "NI", (Liste(
        "/desktopdefault.aspx/tabid-8527/", r"^/desktopdefault\.aspx/tabid-8527/\d+_read-\d+/?$", _V, wurzel_relativ=True,
        datum_text=r"^(\d{1,2}\.\d{1,2}\.\d{4})\s*:", titel_vorspann=r"\d{1,2}\.\d{1,2}\.\d{4}\s*:\s*", ausschluss=r"^weiterlesen",
        titel_nachspann=r"\s+Auftragsvergabe\s+(?:der|des|für|von)\b.*$",  # Vorschautext (div.preview) im Listenpunkt
        # Volltext-Stichprobe 10.12.2026: ``main`` trug das Untermenü (40 Zeilen) und den Kontaktkasten; die Meldung steht in
        # ``#ctl01_contentpane``
        inhalt="//*[@id='ctl01_contentpane']"),)),
    # --- Welle 36 (28.11.2026) ---
    # Graben-Neudorf „Ausschreibungen“ (TYPO3): unter „Auftragsvergaben“ PDF-Links „<Verfahren> / <Gegenstand> / Bekanntmachung
    # vergebener Aufträge gemäß § 20 Abs. 3 VOB/A (PDF-Dokument, Größe, TT.MM.JJJJ)“, Dateien ``…/Ausschreibungen/<Jahr>/Vergabe_…pdf``
    Stelle("graben-neudorf.de", "Gemeinde Graben-Neudorf", "BW", (Liste(
        "/rathaus-politik/ausschreibungen", r"^/fileadmin/Dateien_Gemeinde/Pdf-Dateien/Ausschreibungen/\d{4}/Vergabe_[^/]+\.pdf$", _V,
        datum_text=r"(\d{1,2}\.\d{1,2}\.\d{4})\)\s*$", titel_vorspann=r".+?\s/\s",  # „… nach VOB/A / “: erstes „ / “ mit Leerzeichen
        titel_nachspann=r"\s*/\s*Bekanntmachung vergebener.*$"),)),
))

# --- Welle 41 (01.12.2026): Städte und Kreise mit vergebenen Aufträgen als Dateiliste oder Detailseiten (Bauweg der Recherche, an den
# Seiten nachgeprüft); alle Listen enthalten nur vergebene Aufträge, Datum nur, wo die Seite eine Veröffentlichung nennt
_W41_ENDE = r"</main>|<footer"
IONAS = replace(IONAS, stellen=IONAS.stellen + (
    Stelle("kreis-neuwied.de", "Landkreis Neuwied", "RP", (Liste(
        "/aktuelles/ausschreibungen/vergebene-auftraege/", r"^/aktuelles/ausschreibungen/vergebene-auftraege/.+\.pdf$", _V),)),
    Stelle("vg-asbach.de", "Verbandsgemeinde Asbach", "RP", (Liste(
        "/aktuelles/ausschreibungen/vergebene-auftraege/", r"^/aktuelles/ausschreibungen/vergebene-auftraege/.+\.pdf$", _V,
        titel_vorspann=r"(?:\d{4}-\d{3,4}\w?)?\s*[-–]?\s+"),)),
    # Troisdorf: Dateigröße hinter „~“; die Dateien liegen unter /de/pdf-allgemein/
    Stelle("troisdorf.de", "Stadt Troisdorf", "NW", (Liste(
        "/de/rathaus-service/aktuell/ausschreibungen/vergebene-auftraege/", r"/vergabestelle-vergebene-auftraege/.+\.pdf$", _V, titel_nachspann=r"\s*~.*$"),)),
))
DVV_DOKUMENTE = replace(DVV_DOKUMENTE, stellen=tuple(
    # Rastatt, zweite Seite (Befund der Recherche, 01.12.2026): UVgO und VgV, gleicher Aufbau wie die VOB-Seite
    replace(s, listen=s.listen + (replace(s.listen[0], pfad="/rathaus-und-politik/stadtverwaltung/amtliche-veroeffentlichungen/vergebene-auftraege-uvgo"),))
    if s.host == "rastatt.de" else s for s in DVV_DOKUMENTE.stellen) + (
    Stelle("landkreis-esslingen.de", "Landkreis Esslingen", "BW", (Liste(
        "/start/service/oeffentlichebekanntmachungen.html", r"^/site/LRA-ES-Internet-2019/get/params_E-?\d+/\d+/.+\.pdf$", _V,
        bereich=(r"Bekanntmachung über vergebene Aufträge", _W41_ENDE)),)),
    Stelle("balingen.de", "Stadt Balingen", "BW", (Liste(
        "/unsere-stadt/aktuelles/ausschreibungen+und+vergaben/Vergaben+Tiefbau", r"^/site/[^/]+/get/params_E-?\d+/\d+/.+\.pdf$", _V),)),
))
WORDPRESS = replace(WORDPRESS, stellen=WORDPRESS.stellen + (
    Stelle("sgbsb.de", "Samtgemeinde Bersenbrück", "NI", (Liste(
        "/erfolgte-vergaben/", r"^/wp-content/uploads/.+\.pdf$", _V, titel_vorspann=r"341\s+Ex-?\s?Post\s+(?=\S)"),), www=False),
))
TYPO3 = replace(TYPO3, stellen=TYPO3.stellen + (
    # 16.12.2026: „Auftragsvergaben“ (zuletzt gelesen am 13.12., 42 Einträge) antwortet im Nachtlauf 15.12. und am 16.12. mit HTTP 500
    # („Oops, an error occurred!“ von TYPO3), auch bei Einzelabruf; die Seite steht weiter im Menü der Zentralen Vergabestelle. Fehler
    # der Seite, die Adresse bleibt. 17.12.2026: weiter HTTP 500 (Nachtlauf 16.12. nach 4 Versuchen, Einzelabruf 10:44); einen
    # Weg, eine bekannte Störung nur als Warnung zu führen, gibt es im Baustein nicht – bleibt Abschnittsfehler (Bestand 42 Zeilen)
    Stelle("hameln.de", "Stadt Hameln", "NI", (Liste(
        "/de/buergerservice-verwaltung/die-stadtverwaltung/zentrale-vergabestelle/auftragsvergaben", r"^/fileadmin/.*/Auftragsvergaben/.+\.pdf$", _V,
        titel_nachspann=r"[\s_]*[–-][\s_]*Verg\.?[\s_]*-?\s*Nr\..*$"),)),
    # Mittleres Nordfriesland: Datum ohne Erklärung vor dem Titel
    Stelle("amnf.de", "Amt Mittleres Nordfriesland", "SH", (Liste(
        "/aktuelles/ausschreibungen/vergabeinformationen-zu-vergebenen-auftraegen", r"^/fileadmin/.+\.pdf$", _V,
        bereich=(r"<main\b|id=\"content\"", _W41_ENDE), titel_nachspann=r"\s*-\s*(?:VOB/A|UVgO|Vergabe gemäß VOB/A)\b.*$"),)),
    Stelle("landkreis-greiz.de", "Landkreis Greiz", "TH", (Liste(
        "/aktuelles/ausschreibungen-und-vergaben", r"^/fileadmin/Ausschreibungen_Vergaben/.*Zuschlag.+\.pdf$", _V,
        titel_vorspann=r"(?:341\s+)?Info\s+Zuschlag(?:serteilung)?\s+", titel_nachspann=r"\.pdf$"),)),
    Stelle("kreis-alzey-worms.de", "Landkreis Alzey-Worms", "RP", (Liste(
        "/aktuelles/immer-auf-dem-neuesten-stand/oeffentliche-ausschreibungen/", r"^/fileadmin/Aktuelles/.*Vergabebekanntmachung.+\.pdf$", _V,
        titel_vorspann=r"Vergabebekanntmachung\s+", bereich=(r"<main\b", _W41_ENDE)),)),
    Stelle("rudolstadt.de", "Stadt Rudolstadt", "TH", (Liste(
        "/stadt/aktuelles/auftragsvergaben", r"^/fileadmin/.*/Auftragsvergaben/.+\.pdf$", _V),)),
    # Henstedt-Ulzburg: Newsliste mit Folgeseiten, Detailseite je Auftrag („Informationspflichten nach § 20 Abs. 3 VOB/A“)
    Stelle("henstedt-ulzburg.de", "Gemeinde Henstedt-Ulzburg", "SH", (Liste(
        "/rathaus-service/bekanntmachungen-vergaben/auftragsvergaben/vergebene-auftraege",
        r"^/rathaus-service/bekanntmachungen-vergaben/auftragsvergaben/vergebene-auftraege/(?!seite-)[^/]+$", _V, folgeseiten=True),)),
))
KOMMUNAL_SONSTIGE = replace(KOMMUNAL_SONSTIGE, stellen=KOMMUNAL_SONSTIGE.stellen + (
    # Landkreis Saarlouis (Advantic): die Datei steht hinter einer Abfrage, der Linktext ist „Liegenschaft - Gewerk“
    Stelle("kreis-saarlouis.de", "Landkreis Saarlouis", "SL", (Liste(
        "/Vergebene-Auftraege-VOB.htm", r"^/city_info/display/dokument/show\.cfm\?region_id=389&id=\d+$", _V,
        abfrage_behalten=r"^/city_info/display/dokument/show\.cfm$"),)),
    # Gera: Dateien auf dem Redaktionshost
    Stelle("gera.de", "Stadt Gera", "TH", (Liste(
        "/verwaltung-buergerservice/ausschreibungen/oeffentliche-auftraege-vob/uvgo/vgv", r"^/fileadmin/.*/vergebene_Auftraege/vergeb.+\.pdf$", _V,
        datei_host="cms.gera.de", titel_vorspann=r"Bekanntm\.\s*vergeb\.\s*Auftrag\s+(?:\d+\s+(?:VOB|UVgO|VgV)\s+\d+\s+)?"),)),
    # Olching: Linktext = Dateiname mit Größe davor
    Stelle("olching.de", "Stadt Olching", "BY", (Liste(
        "/politik-and-service/stadtverwaltung/ausschreibungen", r"^/_Resources/Persistent/.*Information über eine Beauftragung.*\.pdf$", _V,
        titel_vorspann=r"\([\d.,]+\s*[KM]B\)\s*", titel_nachspann=r"(?:_signed)?\.pdf$"),)),
    Stelle("syke.de", "Stadt Syke", "NI", (Liste(
        "/rathaus/bekanntmachungen/informationen-ueber-vergebene-auftraege/", r"^/medien/dokumente/.+\.pdf$", _V,
        titel_vorspann=r"Ex\s*post\s+\d{4}-\d\d-\d\d(?:-\d\d[.:]\d\d)?:?\s*", bereich=(r"<main\b", _W41_ENDE)),)),
))

# --- Welle 42 (01.12.2026): weitere Städte und Kreise mit vergebenen Aufträgen (Bauweg der Recherche, an den Seiten nachgeprüft)
_W42_IK = r"object=tx,[\d.]+"
KOMMUNAL_SONSTIGE = replace(KOMMUNAL_SONSTIGE, stellen=KOMMUNAL_SONSTIGE.stellen + (
    # Lübeck: Karten „Veröffentlicht am … Angebotsfrist bis …“, Ausschreibungen und vergebene Aufträge gemischt, zwei Seiten; bei
    # vergebenen Aufträgen ist „Angebotsfrist“ das Ende der Veröffentlichung
    Stelle("luebeck.de", "Hansestadt Lübeck", "SH", (Liste(
        "/de/bekanntmachungen/oeffentliche-ausschreibungen?seite=1", r"^/de/bekanntmachungen/oeffentliche-ausschreibungen\?bekanntmachung=\d+$",
        abfrage_behalten=r"^/de/bekanntmachungen/oeffentliche-ausschreibungen$",
        art_muster=((r"vergeben", _V), (r"beabsichtigt|§ 20 Abs\. 4", _P), (r"Ausschreibung", _A)),
        datum_text=r"^Veröffentlicht am (\d{1,2}\.\d{1,2}\.\d{4})",
        titel_vorspann=r"(?:Veröffentlicht am [\d.]+)?\s*(?:Angebotsfrist bis [\d.]+(?: [\d:]+ Uhr)?)?\s*(?:Bekanntmach\w+\s+Öffentliche Ausschreibung\s*)?",
        folgeseite_muster=r'<a class="next sichtbar" href="([^"]+)"', titel_quelle="liste",
        titel_text=r"(?:Auftragsgegenstand|Art und Umfang der Leistung)[^\n:]*:\s*\n(.+?)\n(?:d\)|e\)|Ort der)",
        # Volltext-Stichprobe 10.12.2026: ``main`` trug darunter die Themenkacheln der Stadt (Smart City, Klima, Statistik …);
        # Meldung und Infokasten (Veröffentlicht am, Ablauf der Angebotsfrist) stehen in ``div.bm-detail__grid``
        inhalt="//div[contains(concat(' ',normalize-space(@class),' '),' bm-detail__grid ')]"),)),
    # Rostock: reine Rubrik „Veröffentlichung vergebener Aufträge“, Detailseiten ohne Datum
    Stelle("rathaus.rostock.de", "Hanse- und Universitätsstadt Rostock", "MV", (Liste(
        "/de/rathaus/stadtverwaltung/ausschreibungen/vergabe_bekanntgabe/255839", r"^/de/[^/]+/\d+$", _V,
        # Inhaltsbereich: der Text der Meldung (08.12.2026; die Spalte „col-xl-9“ mit h1 gibt es nicht mehr, der Volltext kam aus der ganzen Seite)
        bereich=(r"<h1>Veröffentlichung vergebener", r"</ul>"), inhalt="//div[contains(@class,'tiny-mce')]"),), www=False),
    # Kreis Kleve: gemischte Liste der Bekanntmachungen, vergebene Aufträge nur über die Adresse; Auftragnehmer im PDF
    Stelle("kreis-kleve.de", "Kreis Kleve", "NW", (Liste(
        "/kreis-kleve/kreisverwaltung/oeffentliche-bekanntmachungen-ausschreibungen-und-auftragsvergaben",
        r"^/(?:bekanntmachung-)*(?:auftragsvergabe|einer-vergabe|vergabe-gem)[^/]*$", _V, bereich=(r"<main\b", r"</main>|<footer"),
        titel_quelle="liste", titel_nachspann=r"\s+\d{1,2}\.\d{1,2}\.\d{4}$",
        titel_vorspann=r"(?:Bekanntmachung\s+[–-]\s+)*(?:Auftragsvergabe|Bekanntmachung einer Vergabe|Vergabe gem\. § 30 Abs\. 1 UVgO)\s+[–-]\s+(?:Vergabe\s+)?"),)),
))
TYPO3 = replace(TYPO3, stellen=TYPO3.stellen + (
    # Unstrut-Hainich-Kreis: Newsliste „Vergebene Aufträge“ mit Folgeseite; Datum der Detailseite = schema.org datePublished
    Stelle("unstrut-hainich-kreis.de", "Unstrut-Hainich-Kreis", "TH", (Liste(
        "/landkreis/landratsamt/veroeffentlichungen/ausschreibungen/vergebene-auftraege/", r"^/landkreis/aktuelles/artikel/[^/]+/?$", _V,
        bereich=(r"news-list-item", r"</main>|<footer"), titel_quelle="//h1[@itemprop='headline']",
        folgeseite_muster=r'href="([^"]*currentPage[^"]*)"[^>]*>\s*nächste', datum_detail=r"\n(\d{1,2}\.\d{1,2}\.\d{4})\nVergebene Aufträge\n"),)),
    # Wartburgkreis: Akkordeon, der Gegenstand ist der Kopf, der Link heißt nur „Information nach § 30 Abs. 1 UVgO“
    Stelle("wartburgkreis.de", "Wartburgkreis", "TH", (Liste(
        "/landratsamt/ausschreibungen/informationen-ueber-die-erteilungen-von-auftraegen",
        r"^/fileadmin/.*(?:/Information_ueber_die_Erteilung_eines_Auftrages/.+|/341_Information_Zuschlagserteilung)\.pdf$", _V, kontext="ueberschrift",
        titel_nachspann=r"\s*(?:[–-]\s*)?Information nach § .*$"),)),
    # Neunkirchen-Seelscheid: Newsliste „Bekanntmachungen ex-post“ (Gegenstand im Text), daneben einzelne Dateien
    Stelle("nk-se.de", "Gemeinde Neunkirchen-Seelscheid", "NW", (Liste(
        "/rathaus-service/bekanntmachungen/vergaben", 
        r"^/rathaus-service/bekanntmachungen/stellenausschreibungen/detail-2/[^/]+$|^/fileadmin/.*/vergaben/Information_nach.+\.pdf$",
        art_muster=((r"ex-post|/Information_nach", _V), (r"oeffentliche-ausschreibung", _A)), ausschluss=r"stellenausschreibung(?!en/detail-2)",
        titel_nachspann=r"\s*\[PDF\].*$",
        titel_quelle="liste", titel_text=r"\nAuftragsgegenstand\n(.+?)\nOrt der Ausführung",
        # Volltext-Stichprobe 10.12.2026: ``main`` trug Brotkrumen und die Sitemap des Fußes, die Meldung ist ``div.news-single``
        inhalt="//div[contains(concat(' ',normalize-space(@class),' '),' news-single ')]"),)),
))
IKISS = replace(IKISS, stellen=IKISS.stellen + (
    # Papenteich: nur die Rubrik „Vergabeentscheidungen“; die PDFs antworten unserem User-Agent mit 404 (docs/sperren.md)
    Stelle("papenteich.de", "Samtgemeinde Papenteich", "NI", (replace(
        _ik_detail("/Bauen-Wirtschaft/Ausschreibungen-und-Vergaben/", dateien=False), art=_V, titel_quelle="liste",
        titel_vorspann=r"Vergabeentscheidung\s*[–-]\s*", titel_nachspann=r"\s*Mehr\s*:.*$",
        bereich=(r'data-anchor="Vergabeentscheidungen"', r"</main>|<footer"), datum_eigenschaft=True),)),
    # Kreis Plön: „Erfolgte Vergaben VOB“ und „… UVgO“
    Stelle("kreis-ploen.de", "Kreis Plön", "SH", (replace(
        _ik_detail("/B%C3%BCrgerservice/Ausschreibungen/", dateien=False), art=_V,
        bereich=(r'data-anchor="Erfolgte_Vergaben-VOB"', r"</main>|<footer"), datum_eigenschaft=True),)),
))

# --- Welle 44 (01.12.2026): Städte und Kreise mit einzelnen vergebenen Aufträgen (Restposten der Lücken-Liste, an den Seiten geprüft)
_W44_ENDE = r"</main>|<footer"
IONAS = replace(IONAS, stellen=IONAS.stellen + (
    Stelle("rhein-pfalz-kreis.de", "Rhein-Pfalz-Kreis", "RP", (Liste(
        "/verwaltung-region/aktuelles/ausschreibungen-und-auftraege/", r"^/verwaltung-region/aktuelles/ausschreibungen-und-auftraege/[^/]*vergebene-auftraege.*\.pdf$", _V,
        titel_vorspann=r"Vergebene Aufträge\s+(?:VOB|UVgO)[_\s]+"),)),
    Stelle("bitburg-pruem.de", "Eifelkreis Bitburg-Prüm", "RP", (Liste(
        "/aktuell/ausschreibungen/vergebene-auftraege/", r"^/aktuell/ausschreibungen/vergebene-auftraege/[^/]+/$", _V, bereich=(r"<h1", _W44_ENDE),
        titel_vorspann=r"Information\s+(?:gemäß\s+§\s*30\s+UVgO\s+)?über\s+(?:den\s+)?vergebenen\s+Auftrag(?:\s+(?:gemäß|nach)\s+(?:§\s*\d+\s+(?:Abs\.\s*\d+\s+)?)?(?:UVgO|VOB/A))?\s*[–-]\s*",
        titel_nachspann=r"\s*Mehr lesen.*$"),)),
    Stelle("speyer.de", "Stadt Speyer", "RP", (Liste(
        "/de/rathaus/verwaltung/ausschreibungen-und-vergaben/bekanntmachung-ueber-vergebene-auftraege/", r"/bekanntmachung-ueber-vergebene-auftraege/.+\.pdf$", _V),)),
    Stelle("vg-rhein-selz.de", "Verbandsgemeinde Rhein-Selz", "RP", (Liste(
        "/rathaus-politik/aktuelles/ausschreibungen/bekanntmachung-vergebener-auftraege/", r"/bekanntmachung-vergebener-auftraege/.+\.pdf$", _V),)),
))
DVV_DOKUMENTE = replace(DVV_DOKUMENTE, stellen=DVV_DOKUMENTE.stellen + (
    # Weingarten: nur die Einträge „Information über Au(f)tragserteilung“; „Veröffentlicht: 24. November 2026“
    Stelle("stadt-weingarten.de", "Stadt Weingarten", "BW", (Liste(
        "/service-und-verwaltung/verwaltung/ausschreibungen", r"^/site/Weingarten-2023/get/documents_E-?\d+/.+/Ausschreibungen/.+\.pdf$", _V,
        titel_vorspann=r"Information über Auf?t?ragserteilung:?\s*"),)),
    Stelle("rhein-neckar-kreis.de", "Rhein-Neckar-Kreis", "BW", (Liste(
        "/aktuelles/ausschreibungen", r"^/site/[^/]+/get/documents_E-?\d+/rhein-neckar-kreis/Daten/Ausschreibungen/Auftragsvergabe/.+\.pdf$", _V),)),
    Stelle("esslingen.de", "Stadt Esslingen am Neckar", "BW", (Liste(
        "/buergerservice/ausschreibungen", r"^/site/[^/]+/get/params_E-?\d+/\d+/.+\.pdf$",
        art_muster=((r"Geplant", _P), (r"Vergabe|vergeben", _V)), titel_vorspann=r"(?:Geplant,\s*)?(?:beschränkte Ausschreibung|freihändige Vergabe|Verhandlungsvergabe),\s*(?:VOB|UVgO),\s*"),)),
))
HIRSCH_WOELFL = replace(HIRSCH_WOELFL, stellen=HIRSCH_WOELFL.stellen + (
    Stelle("leimen.de", "Stadt Leimen", "BW", (Liste(
        "/bauen-wirtschaft/ausschreibungen/bekanntmachung-vergebener-auftraege-gem-20-abs-3-vob/a", r"^/fileadmin/.+/Bekanntmachung_vergebener_Aufträge_gem.+\.pdf$", _V,
        titel_nachspann=r"\s*PDF-Dokument.*$"),)),
))
TYPO3 = replace(TYPO3, stellen=TYPO3.stellen + (
    Stelle("westoverledingen.de", "Gemeinde Westoverledingen", "NI", (Liste(
        "/gemeinde/ausschreibungen", r"^/fileadmin/.+/vergebene_Ausschreibungen/.+\.pdf$", _V),)),
    Stelle("landkreis-waldshut.de", "Landkreis Waldshut", "BW", (Liste(
        "/aktuelles/bekanntmachungen/", r"^/fileadmin/Bekanntmachungen/.*(?:vergebener_Auftrag|Auftragsvergabe).*\.pdf$", _V,
        titel_vorspann=r"Auftragsvergabe nach (?:VOB-A|UVgO):\s*", titel_nachspann=r",\s*(?:\d{1,2}\.\s*\w+\s+20\d\d)?$"),)),
    Stelle("schleswig.de", "Stadt Schleswig", "SH", (Liste(
        "/aktuelles/ausschreibungen", r"^/aktuelles/details-12/news/information-nach-[^/]+$", art_muster=((r"beabsichtigte", _P), (r"erteilung", _V)),
        bereich=(r"<main\b", _W44_ENDE), titel_quelle="//h1", titel_text=r"Vergabenummer:?\s*[^\n]*\n(.+?)\n(?:Information nach|a\)|Öffentlicher Auftraggeber|Auftraggeber)"),)),
    Stelle("wedel.de", "Stadtentwässerung Wedel", "SH", (Liste(
        "/rathaus-politik/kommunale-betriebe/stadtentwaesserung/ausschreibungen-und-vergaben",
        r"^/rathaus-politik/kommunale-betriebe/stadtentwaesserung/newsdetail/[^/]*vergebenen-auftrag[^/]*$", _V, bereich=(r"<main\b", _W44_ENDE),
        titel_vorspann=r"Information nach § \d+ Abs(?:atz|\.) \d (?:UVgO|VOB/A) über einen vergebenen Auftrag für\s+", titel_nachspann=r"\s+Die Stadtentwässerung.*$"),)),
    Stelle("aurich.de", "Stadt Aurich", "NI", (Liste(
        "/buergerinformation/ausschreibungen/ex-post-transparenz.html", r"^/fileadmin/.+/Ausschreibungen/.+\.pdf$", _V,
        bindestrich=True, titel_vorspann=r"FD15 \d+ \d+[ -]+(?:EX Post Information\s+)?", titel_nachspann=r"[\s_-]*(?:TED)?\.pdf$"),)),
))
IKISS = replace(IKISS, stellen=IKISS.stellen + (
    Stelle("kreis-vg.de", "Landkreis Vorpommern-Greifswald", "MV", (replace(
        _ik_detail("/Landkreis/%C3%96ffentliche-Bekanntmachungen/Bekanntmachungen-der-Zentralen-Vergabestelle/", dateien=False), art=_V,
        # kein Ausschluss „Kriterien$“ mehr (08.12.2026): griff nie, und die „… Kriterien“-Einträge (B13–B16) sind die
        # einzigen Einträge dieser Lose im Bereich „vergebene Aufträge“; ``None`` hält wie bisher auch die iKISS-Standard-
        # ausschlüsse fern (das alte Muster ersetzte sie, ``replace`` überschreibt das Feld)
        tote_links_aus_liste=True, ausschluss=None,
        bereich=(r"<h2[^>]*>\s*Informationen (?:ü|&uuml;)ber vergebene", _W44_ENDE)),)),
    Stelle("kreis-oh.de", "Kreis Ostholstein", "SH", (replace(
        _ik_detail("/B%C3%BCrger-Kreis-Verwaltung/B%C3%BCrgerservice/Ausschreibungen-Vergabeverfahren/", dateien=False), art=_V,
        bereich=(r"<h3[^>]*>\s*Vergebene Auftr\S+ nach", r"<h3[^>]*>\s*Vorinformationen"), titel_quelle="liste", titel_vorspann=r"Veröffentlichung über einen erfolgten Direktauftrag für\s+(?:die\s+)?",
        titel_nachspann=r"\s*©.*$"),)),
    Stelle("landkreis-wuerzburg.de", "Landkreis Würzburg", "BY", (Liste(
        "/B%C3%BCrger-Politik-Verwaltung/B%C3%BCrgerservice-A-bis-Z/Ausschreibungen/", r"^/output/download\.php\?file=", _V,
        abfrage_behalten=r"^/output/download\.php$", bereich=(r"<h2[^>]*>\s*Vergebene Auftr", _W44_ENDE), titel_nachspann=r"\s*\(PDF.*$",
        tote_links_aus_liste=True),)),
    # Salzwedel: nur „Bekanntmachungen von Auftragsvergaben“
    Stelle("salzwedel.de", "Hansestadt Salzwedel", "ST", (Liste(
        "/Stadt/Bekanntmachungen/?La=1", r"^/output/download\.php\?fid=[\d.]+PDF$", _V, abfrage_behalten=r"^/output/download\.php$", datum_eigenschaft=True,
        bereich=(r"<h2[^>]*>\s*Bekanntmachungen von Auftragsvergaben", _W44_ENDE), titel_nachspann=r"\s*:?\s*PDF(?:-Datei)?[:,].*$"),)),
))
KOMMUNAL_SONSTIGE = replace(KOMMUNAL_SONSTIGE, stellen=KOMMUNAL_SONSTIGE.stellen + (
    Stelle("ilmenau.de", "Stadt Ilmenau", "TH", (Liste(
        "/ausschreibungen", r"^/de/buergerservice/aktuelles/ausschreibungen/[^/]+/vergebene-leistungen/[^/]+/$", _V),)),
    Stelle("saarbruecken.de", "Landeshauptstadt Saarbrücken", "SL", (Liste(
        "/wirtschaft/ausschreibungen_vergaben/auftragsvergaben", r"^/wirtschaft/ausschreibungen_vergaben/auftragsvergaben/detail_vergebene_auftraege/article-\w+$", _V),)),
    Stelle("geretsried.de", "Stadt Geretsried", "BY", (Liste(
        "/oeffentliche-ausschreibungen-beschaffung", r"^/user_uploads/.+/zuschlagsbekanntmachung/.+\.pdf$", _V, kontext="p", ausschluss=r"^Nähere Information(?:en)? zur Auftragsvergabe finden|^finden Sie",
        titel_vorspann=r"Nähere Information(?:en)? zur Auftragsvergabe\s+(?:der\s+)?", titel_nachspann=r"\s*finden Sie\s*(?:hier)?\.?.*$"),)),
    Stelle("landkreis-heilbronn.de", "Landkreis Heilbronn", "BW", (Liste(
        "/bekanntmachung-vergebener-auftraege-nach-ausschreibung.6437.htm", r"^/bekanntmachung-vergabe-.+-pdf\.\d+\.htm$", _V,
        titel_vorspann=r"(?:\d\d\.\d\d\.\d{4}\s*-\s*)?Bekanntmachung Vergabe\s+", titel_nachspann=r"\s*\(pdf.*$"),)),
))
NOLIS = replace(NOLIS, stellen=NOLIS.stellen + (
    Stelle("osterode.de", "Stadt Osterode am Harz", "NI", (Liste(
        "/rathaus-politik-service/aktuelles-veroeffentlichungen/ausschreibungen-vergaben/erteilte-auftragsvergaben/", r"^/downloads/datei/[\w=%/+-]+$", _V,
        titel_nachspann=r"\s*\(\d+ kB\)$"),)),
    Stelle("springe.de", "Stadt Springe", "NI", (Liste(
        "/wirtschaftinspringe/vergaben/veroeffentlichte-vergaben/", r"^/portal/meldungen/[^/]+-24600\.html$", _V, titel_vorspann=r"Vergabe:\s*", titel_quelle="liste",
        bereich=(r'class="meldungsliste', r"</main>|<footer|id=\"foot"), folgeseiten=True),)),
))

# --- Welle 46 (02.12.2026): kleine Kommunen (Lesung der Recherche vom 01.12., an den Seiten geprüft) ---
NOLIS = replace(NOLIS, stellen=NOLIS.stellen + (
    # Elbtalaue „Ex-post-Veröffentlichung“: Hinweisseite davor (``?vs=1``), Dateien je Auftrag mit Datum
    Stelle("elbtalaue.de", "Samtgemeinde Elbtalaue", "NI", (_no18("/bauen-wohnen/vergabe-von-auftraegen/ex-post-veroeffentlichung/",
        ausschluss=r"Richtlinie"),)),
    # Barsbüttel: Ausschreibungen und Vergaben auf einer Seite (Hinweisseite davor), dazu Monatslisten „Erteilte Aufträge – Stand …“
    Stelle("barsbuettel.de", "Gemeinde Barsbüttel", "SH", (_no18("/buergerservice-politik/verwaltung/ausschreibungen/"),)),
    # Amt Hagenow-Land „Erfolgte Auftragsvergaben“: Meldungen je Gemeinde; der Inhalt der Meldung steht in ``nolis_content_site``.
    # 16.12.2026: vom 03. bis 14.12. meldete der Lauf „0 Einträge“, am 15.12. wieder 10; die Seite zeigt jetzt „Auswahl: letzte 6 Monate
    # | 2026“ mit Monatsüberschriften, die Meldungen und Quell-IDs sind dieselben (tests/test_kommunen1612b.py). Ursache auf der Seite,
    # nicht im Baustein (derselbe Code liest die Seite vom 16.12. vollständig); der Ausschluss „jahresansicht“ trifft nur den Jahreslink
    Stelle("amt-hagenow-land.de", "Amt Hagenow-Land", "MV", (_no18("/verwaltung-service/vergabewesen/erfolgte-auftragsvergaben/",
        ausschluss=r"jahresansicht", inhalt="//*[@id='nolis_content_site']"),)),
    # Amt Gadebusch „Abgeschlossene Vergaben“: Überschrift allgemein, der Gegenstand steht im Text („Hier: …“ bzw. bei EU-Vergaben in der
    # Zeile nach der Rechtsgrundlage)
    Stelle("gadebusch.de", "Amt Gadebusch", "MV", (_no18("/verwaltung/vergaben/abgeschlosse-vergaben/", art="vergabebekanntmachung",
        titel_text=r"(?:\nHier:\s*|Richtlinie 2014/24/EU\n)(.+?)\n"),)),
    # Fredenbeck: je Maßnahme eine Meldung mit mehreren Gewerken („Datum der Beauftragung“); 03.12.2026 Pfad im Plural (alter HTTP 404)
    Stelle("fredenbeck.de", "Samtgemeinde Fredenbeck", "NI", (_no18("/buerger-service/amtliche-bekanntmachungen/vergabe-bekanntmachungen/",
        art="vergabebekanntmachung", bereich=_OHNE_KAESTEN, ausschluss=r"Struktur der Arbeitsweise"),)),
))

_W46_DOK = ('<div class="wrap_dokument', r'<span class="titel">(.*?)</span>')  # WordPress-Dokumentenblock: Titel über dem Download
WORDPRESS = replace(WORDPRESS, stellen=WORDPRESS.stellen + (
    # Amt Uecker-Randow-Tal (Pasewalk): Akkordeon „Vergebene Aufträge und Ankündigung beabsichtigte Ausschreibungen“; die Art folgt dem Titel bzw.
    # dem Dateinamen, nicht der gemeinsamen Überschrift
    Stelle("pasewalk.de", "Amt Uecker-Randow-Tal", "MV", (_wp18("/aktuelles/ausschreibungen/", titel_modul=_W46_DOK, kontext=None,
        titel_vorspann=r".*?(?:Auftrages|VgV|VOB/A)\s*:\s*",
        art_muster=((r"Erteilung|vergebene[rn]?[ -]Auftrag", "vergabebekanntmachung"), (r"beabsichtigt|Ankündigung|§\s*20\s*Abs(?:atz|\.)?\s*4", "vorinformation"))),)),
    # Amt Stargarder Land: Ausschreibungstexte (Bekanntmachung_E…) und Formblätter 341 in einer Liste
    Stelle("burg-stargard.de", "Amt Stargarder Land", "MV", (_wp18("/aktuelles/ausschreibungen/", titel_modul=_W46_DOK),)),
    Stelle("morbach.de", "Gemeinde Morbach", "RP", (_wp18("/leben-arbeiten/rathaus-verwaltung/oeffentliche-ausschreibungen/"),)),
))
# VG Selters (Westerwald) bleibt zurückgestellt (Welle 30: die Maßnahme steht nur in der ersten Zeile einer Gruppe)
VERWALTUNGSPORTAL = replace(VERWALTUNGSPORTAL, stellen=VERWALTUNGSPORTAL.stellen + (
    # Amt Carbäk „Infos zu vergebenen Aufträgen“: Formblätter 341 ab 2022
    Stelle("amtcarbaek.de", "Amt Carbäk", "MV", (_vp18("/seite/567924/infos-zu-vergebenen-auftr%C3%A4gen.html", art="vergabebekanntmachung"),)),
    # Amt Röbel-Müritz: Datum, Art und „hier: <Gegenstand>“ als Absätze über dem Link „Bekanntmachung“
    Stelle("amt-roebel-mueritz.de", "Amt Röbel-Müritz", "MV", (_vp18("/seite/399886/%C3%B6ffentliche-ausschreibungen.html", kontext="absatz_davor",
        titel_vorspann=r"hier:\s*"),)),
))
TYPO3 = replace(TYPO3, stellen=TYPO3.stellen + (
    Stelle("bad-laer.de", "Gemeinde Bad Laer", "NI", (_t313("/leben/rathaus/vergabeverfahren.html", kontext="ueberschrift_art",
        art_muster=((r"Auftragsvergaben|Erteilung|Auftragsvergabe", "vergabebekanntmachung"),)),)),
    Stelle("vg-arzfeld.de", "Verbandsgemeinde Arzfeld", "RP", (_t313("/infos/vergabe", art="vergabebekanntmachung"),)),
    Stelle("olsberg.de", "Stadt Olsberg", "NW", (_t313("/politik-verwaltung/ausschreibungen-und-auftraege", kontext="ueberschrift_art",
        art_muster=((r"erteilte_Auftr|Information_erteilte|341_", "vergabebekanntmachung"), (r"Vorinformation", "vorinformation"))),)),
    Stelle("neudenau.de", "Stadt Neudenau", "BW", (_t313("/de/rathaus-gemeinderat/ausschreibungen/auftragsvergaben", art="vergabebekanntmachung", bindestrich=True,
        titel_vorspann=r"Beschraenkte Ausschreibung ohne Teilnehmerwettbewerb Stadt Neudenau\s*"),)),
))
IKISS = replace(IKISS, stellen=IKISS.stellen + (
    # Bad Harzburg (Befund 14.12.2026): die Liste steht jetzt nur noch unter „…-nach-der-VOB-A-UVgO-VgV/“; die alte Adresse
    # „/Bürgerservice/Veröffentlichung-von-Aufträgen/“ zeigt die Übersicht „Bürgerservice“ (HTTP 200, 0 Einträge), deshalb seit dem
    # Einspielen der Welle 46 keine einzige Zeile. Einträge = VHB-Formblatt 341 als ``/media/custom/….PDF`` (Quell-ID = Datei)
    Stelle("stadt-bad-harzburg.de", "Stadt Bad Harzburg", "NI", (_ik18("/B%C3%BCrgerservice/Ver%C3%B6ffentlichung-von-Auftr%C3%A4gen-nach-der-VOB-A-UVgO-VgV/",
                                                                       art="vergabebekanntmachung"),)),
))

# --- Welle 48 (02.12.2026): weitere kleine Kommunen ---
_W48_CE = r"^/ceasy/resource/\?id=\d+"  # cEasy-Ressourcen ``/ceasy/resource/?id=<n>&download=1``
KOMMUNAL_SONSTIGE = replace(KOMMUNAL_SONSTIGE, stellen=KOMMUNAL_SONSTIGE.stellen + (
    # Gaggenau „Vergebene Aufträge“: je Auftrag eine Unterseite (mit der Bekanntmachung als Datei)
    Stelle("gaggenau.de", "Stadt Gaggenau", "BW", (_so18("/vergebene-auftraege.9612.htm", r"^/[^/]+\.\d+\.htm$", art="vergabebekanntmachung",
        bereich=(r"Vergebene Aufträge:", r"</main>|<footer")),)),
    # Amt Peitz „Zuschlagserteilungen“: Drupal-Detailseiten mit „Zuschlag erteilt an“
    Stelle("peitz.de", "Amt Peitz", "BB", (_so18("/zuschlaege", r"^/node/\d+$", art="vergabebekanntmachung", bereich=(r"<h1", r"</main>|<footer")),), www=False),
    # cEasy-Seiten mit Abschnitten für Ausschreibungen und vergebene Aufträge (Art aus der Akkordeon-Überschrift)
    Stelle("bueckeburg.de", "Stadt Bückeburg", "NI", (_so18("/de/Rathaus-Service/Ausschreibungen-Vergaben", _W48_CE, **_W18R_CE, akkordeon=True,
        art_muster=((r"Vergebene Auftr|Ex-post|Ex post", "vergabebekanntmachung"), (r"beabsichtigt|Ex-ante|Ex ante", "vorinformation")),
        ausschluss=r"Informationen für Bieter|Tipps zur Angebotsabgabe|Informationen zur e-Vergabe"),)),
    Stelle("uhldingen-muehlhofen.de", "Gemeinde Uhldingen-Mühlhofen", "BW", (_so18("/1842", _W48_CE, **_W18R_CE, akkordeon=True,
        art_muster=((r"Vergebene Auftr", "vergabebekanntmachung"), (r"beabsichtigt", "vorinformation")), ausschluss=r"Objektive Kriterien"),)),
    Stelle("hechingen.de", "Stadt Hechingen", "BW", (_so18("/de/Rathaus/Ausschreibungen", _W48_CE, **_W18R_CE, akkordeon=True,
        art_muster=((r"Information über Beauftragung", "vergabebekanntmachung"), (r"beabsichtigt|§\s*20\s*Abs\.\s*4|Planerauswahl", "vorinformation")),
        ausschluss=r"Bauplätze"),)),
))
TYPO3 = replace(TYPO3, stellen=TYPO3.stellen + (
    # Bad Segeberg „Vergaben“ (bisher nur über das DAB): Nachrichten je vergebenem Auftrag
    Stelle("bad-segeberg.de", "Stadt Bad Segeberg", "SH", (_t313("/rathaus-politik/informations-und-serviceangebote/vergaben", art="vergabebekanntmachung"),)),
    # Glinde: Nachrichten „Vergabe eines Auftrags“, der Gegenstand steht im Einleitungssatz
    Stelle("glinde.de", "Stadt Glinde", "SH", (_t313("/rathaus-politik/bekanntmachungen-wahlen/ausschreibungen-vergaben",
        titel_text=r"gibt die Vergabe eines Auftrags über (?:das |die |den |eine[nr]? )?(.+?) bekannt"),)),
))
NOLIS = replace(NOLIS, stellen=NOLIS.stellen + (
    # Amt Rehna „durchgeführte Vergaben“: je Gemeinde ein Kasten, der Gegenstand als Listenpunkt über dem Link „Information über die Erteilung …“
    Stelle("rehna.de", "Amt Rehna", "MV", (_no18("/verwaltung/vergaben/durchgefuehrte-vergaben/", art="vergabebekanntmachung",
        titel_modul=(r"<ul>\s*<li>", r"<ul>\s*<li>(.*?)</li>")),)),
))

# Welle 48, Paket 2: Stellen mit wenigen vergebenen Aufträgen (1–4 fehlende Einträge laut Recherche)
_W48_PDF = r"\.(?:pdf|PDF)$"
KOMMUNAL_SONSTIGE = replace(KOMMUNAL_SONSTIGE, stellen=KOMMUNAL_SONSTIGE.stellen + (
    Stelle("offenbach-queich.de", "Verbandsgemeinde Offenbach an der Queich", "RP", (_so18("/rathaus/oeffentliche-bekanntmachungen/ausschreibungen/",
        r"^/rathaus/oeffentliche-bekanntmachungen/ausschreibungen/[^/]+\.pdf$"),)),
    Stelle("harsum.de", "Gemeinde Harsum", "NI", (_so18("/rathaus-service/auftragsvergaben/", _W48_PDF, ausschluss=r"elektronischen Rechnungen",
        titel_vorspann=r"Ex Post Bekanntmachung\s+", titel_nachspann=r"\s*~$"),)),
    Stelle("hatten.de", "Gemeinde Hatten", "NI", (_so18("/rathaus-politik/gemeindeverwaltung/ausschreibungen", _W48_PDF),), www=False),
    Stelle("weiskirchen.de", "Gemeinde Weiskirchen", "SL", (_so18("/bauen-umwelt/bauen/zuschlagserteilung", _W48_PDF, art="vergabebekanntmachung"),)),
    Stelle("walzbachtal.de", "Gemeinde Walzbachtal", "BW", (_so18("/Rathaus-und-Service/Ausschreibungen/Vergebene-beschraenkte-Ausschreibungen", _W48_PDF,
        art="vergabebekanntmachung", linktext_ohne_endung=True),)),
    # Zehdenick: Linktext „PDF“, der Gegenstand steht im Dateinamen („Ex-Post_Baumpflegemassnahmen.pdf“)
    Stelle("zehdenick.de", "Stadt Zehdenick", "BB", (_so18("/ausschreibungen.html", r"/Ex-?Post_[^/]+\.pdf$", art="vergabebekanntmachung",
        titel_aus_datei=r"^Ex[-_ ]?Post[-_ ]*"),)),
    # Wallerfangen: Übersichten der vergebenen Aufträge je Zeitraum (Hochbau, Tiefbau, Lieferungen) als Sammeldateien
    Stelle("wallerfangen.de", "Gemeinde Wallerfangen", "SL", (_so18("/rathaus/ausschreibungen/vergebene-auftraege/", _W48_PDF, art="vergabebekanntmachung"),)),
    Stelle("landau-land.de", "Verbandsgemeinde Landau-Land", "RP", (_so18("/politik-verwaltung/ausschreibungen/", _W48_PDF),)),
    Stelle("braunsbedra.de", "Stadt Braunsbedra", "ST", (_so18("/de/vergebene-auftraege.html", _W48_PDF, art="vergabebekanntmachung"),)),
))
TYPO3 = replace(TYPO3, stellen=TYPO3.stellen + (
    Stelle("amt-moenchgut-granitz.de", "Amt Mönchgut-Granitz", "MV", (_t313("/de/kacheln/vergaben/", art="vergabebekanntmachung",
        titel_vorspann=r"ex-post\s+[^-]+-\s*"),)),
    Stelle("moelln.de", "Stadt Mölln", "SH", (_t313("/buergerservice-politik/bekanntmachungen/auftragsvergaben", art="vergabebekanntmachung"),)),
))
IKISS = replace(IKISS, stellen=IKISS.stellen + (
    # 03.12.2026: die Seite heißt jetzt „….php?object=tx,2048.1861.1“ (Link unter Bauen-Umwelt/Ausschreibungen); die alte Adresse
    # antwortet mit HTTP 403 (keine Sperre: auch die Kurzform mit Latin-1 und die Startseite mit 200 geprüft)
    Stelle("haldensleben.de", "Stadt Haldensleben", "ST", (_ik18("/Kurzmen%C3%BC/Informationen-%C3%BCber-vergebene-Auftr%C3%A4ge.php?object=tx,2048.1861.1&kuo=1&sub=0", art="vergabebekanntmachung",
        ausschluss=r"Gastgeberverzeichnis|Bauturbo"),)),
    # 08.12.2026: „^hier$“ gestrichen (griff nie; der Link „hier.“ zum Datenschutz-PDF fällt schon anders heraus)
    Stelle("xn--nordpflzerland-bib.de", "Verbandsgemeinde Nordpfälzer Land", "RP", (_ik18("/rathaus/ausschreibungen/", ausschluss=r"Bieterverzeichnis",
        titel_vorspann=r"Vergabebekanntmachung:\s*", titel_nachspann=r"\s+\d{1,2}\.\d{1,2}\.\d{4}\s+Mehr$"),)),
))
NOLIS = replace(NOLIS, stellen=NOLIS.stellen + (
    Stelle("boerde-lamstedt.de", "Samtgemeinde Börde Lamstedt", "NI", (_no18("/rathaus-politik/aktuelles/auftragsvergaben/", art="vergabebekanntmachung"),)),
    Stelle("weser-aue.de", "Samtgemeinde Weser-Aue", "NI", (_no18("/rathaus-politik/vergaben/ex-post-transparenz/", art="vergabebekanntmachung"),)),
))

# --- Welle 49 (02.12.2026): restliche kleine Kommunen (Datei- und Detaillisten) ---
KOMMUNAL_SONSTIGE = replace(KOMMUNAL_SONSTIGE, stellen=KOMMUNAL_SONSTIGE.stellen + (
    # Wiesmoor „Auftragsvergaben (Ex-post-Transparenz)“: city_info-Dokumente, teils „(veröffentlicht: …)“ im Linktext
    Stelle("wiesmoor.de", "Stadt Wiesmoor", "NI", (_so18(
        "/Aktuelles/Ausschreibungen.htm/Bekanntmachungen/Auftragsvergaben-Ex-post-Transparenz-der-Stadt-Wiesmoor.html",
        r"^/city_info/display/dokument/show\.cfm\?region_id=\d+&id=\d+$", abfrage_behalten=r"/show\.cfm$", art=_V,
        bereich=(r"Es liegen zurzeit folgende Auftragsvergaben vor", r"</main>|<footer"),
        datum_text=r"\(veröffentlicht:\s*(\d{1,2}\.\d{1,2}\.\d{4})\)", titel_nachspann=r"\s*\(veröffentlicht:[^)]*\)\s*$"),)),
    # VG Westerwald-Obereichsfeld „Bauamt“: Dateitabellen je Gemeinde, gemischt mit Plänen; nur die Zuschlagserteilungen
    Stelle("westerwald-obereichsfeld.de", "Verwaltungsgemeinschaft Westerwald-Obereichsfeld", "TH", (_so18(
        "/verwaltungsgemeinschaft/bauamt/", r"^/wp-content/uploads/.+\.pdf$", art=_V, ausschluss=r"^(?!(?s:.)*zuschlagserteilung)|^Download\b"),)),
    # Berghaupten „Vergebene Aufträge bei beschränkten Ausschreibungen“: Zuschlagserteilungen als Datei
    Stelle("berghaupten.de", "Gemeinde Berghaupten", "BW", (_so18(
        "/gemeinde--politik/gemeindeverwaltung/ausschreibungen", r"\.(?:pdf|PDF)$", art=_V,
        bereich=(r"Vergebene Aufträge bei beschränkten Ausschreibungen", r"</main>|<footer"), titel_vorspann=r"Zuschlagserteilung\s+"),)),
    # Schellerten „Ex Post-Bekanntmachungen“: Dateien mit Vergabenummer im Linktext
    Stelle("schellerten.info", "Gemeinde Schellerten", "NI", (_so18(
        "/Wirtschaft/Auftragsvergabe/", r"^/media/custom/\d+_\d+_\d+\.PDF$", art=_V, bereich=(r"Ex Post-Bekanntmachungen", r"</main>|<footer")),)),
    # Wagenfeld „Ausschreibungen“: Abschnitt „Ex-post-Transparenz“ mit Meldungen (das Datum ist die letzte Änderung)
    Stelle("wagenfeld.de", "Gemeinde Wagenfeld", "NI", (_so18(
        "/rathaus-und-politik/aktuelles/ausschreibungen/", r"^/portal/pressemitteilungen/[^/]+-\d+-\d+\.html$", art=_V,
        bereich=(r"hat folgende Aufträge vergeben", r"Ex-ante-Transparenz")),)),
    # Dörentrup „Vergabestelle“: Abschnitt „Zuschlagserteilung“ mit Dateien
    Stelle("doerentrup-lippe.de", "Gemeinde Dörentrup", "NW", (_so18(
        "/Rathaus-Politik/B%C3%BCrgerservice-Rathaus/Vergabestelle/", r"^/media/custom/\d+_\d+_\d+\.PDF$", art=_V,
        bereich=(r"Zuschlagserteilung:", r"</main>|<footer")),)),
    # Sexau „Ausschreibungen gemäß § 20 (3) VOB/A“: Meldungen, der Gegenstand steht in der Überschrift neben „Mehr erfahren“
    Stelle("sexau.de", "Gemeinde Sexau", "BW", (_so18(
        "/rathaus-service/neuigkeiten/ausschreibungen/seite-1/suche", r"^/rathaus-service/neuigkeiten/ausschreibungen/\d+/[^/]+$", art=_V,
        titel_modul=(r"<h3\b", r"<h3\b[^>]*>(.*?)</h3>")),)),
))
IKISS = replace(IKISS, stellen=IKISS.stellen + (
    # Samtgemeinde Meinersen „Auftragsvergaben (Ex-post-Transparenz)“: Meldungen mit Datum
    Stelle("sg-meinersen.de", "Samtgemeinde Meinersen", "NI", (_ik18(
        "/Wirtschaft-Bauen/Ausschreibungen-Vergaben/Auftragsvergaben-Ex-post-Transparenz-/", art=_V, titel_nachspann=r"\s+Die Samtgemeinde Meinersen\b.*$"),)),
))
WORDPRESS = replace(WORDPRESS, stellen=WORDPRESS.stellen + (
    # Brake „Vergabe von Aufträgen“: Abschnitt „Ex-post-Transparenz“ mit Dateien seit 2018
    Stelle("brake.de", "Stadt Brake (Unterweser)", "NI", (_wp18(
        "/politik-verwaltung/rathaus/vergabe-von-auftraegen/", art=_V, titel_vorspann=r"Ex[-_ ]?[Pp]ost[- ](?:Veröffentlichung|Transparenz)\s*[–-]\s*",
        ausschluss=r"Informationsblatt|Datenschutz"),), www=False),
))

# --- Welle 50 (02.12.2026): öffentliche Einrichtungen (Hochschulen, Forschungsinstitute) mit eigener Liste vergebener Aufträge ---
_MPG_EXPOST = dict(abfrage_behalten=r"/expost$", abfrage_weg=r"seite=\d+", folgeseiten=True, art=_V,
                   folgeseite_muster=r'<a class="next_page"[^>]*\shref="([^"]+)"',
                   bereich=(r'<div class="teaser-list">', r'<nav aria-label="Paginierung"'),
                   # Inhaltsbereich der Detailseite (Volltext-Stichprobe 08.12.2026: sonst die ganze Seite mit linker Leiste)
                   inhalt="//div[contains(@class,'col-md-9')]//div[contains(concat(' ',normalize-space(@class),' '),' content ')]")
KOMMUNAL_SONSTIGE = replace(KOMMUNAL_SONSTIGE, stellen=KOMMUNAL_SONSTIGE.stellen + (
    # Max-Planck-Gesellschaft, Beschafferprofil „Ex Post“: alle Institute, Vergaben der letzten vier Wochen, getrennt nach Bau (vob) und
    # Liefer-/Dienstleistungen (vol), je zehn auf einer Seite mit Folgeseiten; die Detailseite nennt Institut, Auftragnehmer und
    # Vergabeart. Der Seitenparameter fällt aus der Adresse, weil die Einträge beim Nachrücken die Seite wechseln. Ohne die Ausschlüsse
    # der Welle 18 („Sanierung Wohnung“ ist hier eine Bauleistung, kein Wohnungsangebot)
    Stelle("mpg.de", "Max-Planck-Gesellschaft zur Förderung der Wissenschaften e. V.", "BY", (
        Liste("/de/einkauf/beschafferprofil/expost?seite=1&type=vob", r"^/de/einkauf/beschafferprofil/expost\?aid=\d+(?:&|$)", **_MPG_EXPOST),
        Liste("/de/einkauf/beschafferprofil/expost?seite=1&type=vol", r"^/de/einkauf/beschafferprofil/expost\?aid=\d+(?:&|$)", **_MPG_EXPOST))),
    # fem Forschungsinstitut Edelmetalle + Metallchemie „Vergabeveröffentlichungen“: Bekanntmachungen vergebener Aufträge als Datei
    Stelle("fem-online.de", "fem Forschungsinstitut Edelmetalle + Metallchemie", "BW", (_so18(
        "/aktuelle-ausschreibungen-und-vergabeveroeffentlichungen/", r"^/storage/\d{4}/\d\d/[^/]+\.pdf$", art=_V),), www=False),
    # Deutsches Institut für Kautschuktechnologie „Auftragsvergaben“: Gegenstand im Listenpunkt, Datei „Information Auftragsvergabe …“
    # (die „Öffentliche Bekanntmachung …“-Dateien derselben Liste sind Ausschreibungen)
    Stelle("dikautschuk.de", "Deutsches Institut für Kautschuktechnologie e. V.", "NI", (_so18(
        "/institut/auftragsvergaben/", r"^/fileadmin/files/ausschreibungen/Information[ _]Auftragsvergabe[^/]*\.pdf$", art=_V,
        titel_nachspann=r"\s*\(\s*PDF", bereich=(r"<main\b|<body\b", r"</main>|<footer")),)),
    # Musikhochschule Mannheim „Vergabeverfahren“: „<Jahr>_<Gegenstand>_Bekanntmachung vergebener Aufträge“
    Stelle("muho-mannheim.de", "Staatliche Hochschule für Musik und Darstellende Kunst Mannheim", "BW", (_so18(
        "/service/ausschreibungen/vergabeverfahren/", r"^/fileadmin/user_upload/Upload/Dokumente/[^/]+/[^/]*[Bb]ekanntmachung[^/]*\.pdf$", art=_V,
        titel_vorspann=r"\d{4}_", titel_nachspann=r"_\s*Bekanntmachung vergebene|\s+-\s+Bekanntmachung vergebene"),)),
    # Max-Planck-Institut für Psychiatrie „Beschafferprofil“: Vergabebekanntmachungen nach § 30 UVgO als Datei
    Stelle("psych.mpg.de", "Max-Planck-Institut für Psychiatrie", "BY", (_so18(
        "/2286860/beschafferprofil", r"^/\d+/bekanntmachung_(?:der_)?vergabe_[^/]+\.pdf$", art=_V),)),
    # IMMS Ilmenau „Öffentliche Vergabe“: Vergabebekanntmachungen als Datei
    Stelle("imms.de", "IMMS Institut für Mikroelektronik- und Mechatronik-Systeme gemeinnützige GmbH", "TH", (_so18(
        "/ueber-uns/regularien/oeffentliche-vergabe.html", r"^/fileadmin/redaktion/institut/vergabe/Vergabebekanntmachung_[^/]+\.pdf$", art=_V),)),
    # Bad Langensalza „Vergebene Aufträge“: Formblätter 341 als Datei (Kommune aus derselben Suche)
    Stelle("badlangensalza.de", "Stadt Bad Langensalza", "TH", (_so18(
        "/rathaus/ausschreibungen/vergebene-auftraege/", r"^/wp-content/uploads/sites/2/\d{4}/\d\d/[^/]+\.pdf$", art=_V,
        ausschluss=r"Netzbetreiber"),), www=False),
    # --- Welle 51 (03.12.2026) ---
    # Ruhr Tourismus GmbH „Bekanntmachung vergebener Aufträge“ (§ 19 Abs. 2 VOL/A, § 3 TVgG NRW): Aufklappliste, je Auftrag eine Datei
    Stelle("ruhr-tourismus.de", "Ruhr Tourismus GmbH", "NW", (Liste(
        "/ruhr-tourismus/ausschreibungen/", r"^/wp-content/uploads/\d{4}/\d\d/[^/]+\.pdf$", art=_V,
        titel_vorspann=r"Bekanntmachung vergebener Auftrag\s*[-–]\s*"),)),
    # Amt Anklam-Land „Bauleistungen laut VOB/A und Haushaltsrecht“: eine WordPress-Seite mit Dateien je Gemeinde (Überschrift), vorn die
    # Ausschreibungen, darunter die Auftragsvergaben; das Amt schreibt für seine Gemeinden aus. Dateien auf der alten Domain
    # amt-anklam-land.info (2021) bleiben außen vor; ohne Terminplan des Amtsblatts und Gas-Wegenutzungsverträge (Konzessionen)
    Stelle("amt-anklam-land.de", "Amt Anklam-Land", "MV", (_so18(
        "/bauleistungen-laut-vob-a-und-haushaltsrecht/bauleistungen-laut-vob-a-und-haushaltsrecht/", r"^/wp-content/uploads/\d{4}/\d\d/[^/]+\.pdf$",
        kontext="ueberschrift", ausschluss=r"Termine Amtsblatt|Wegenutzungsvertrag"),), www=False),
    # --- Welle 52 (03.12.2026) ---
    # Flughafen München „Aktuelle Ausschreibungen“ je Bereich (Konzernbedarf, Technik & IT, Planung & Bau): je Verfahren ein kurzes PDF
    # „Ausschreibung <LV-Nr.>“ mit dem Verweis auf DTVP; die übrigen Dateien der Seite (Leitfäden, Bedingungen) passen nicht auf das Muster
    Stelle("munich-airport.de", "Flughafen München GmbH", "BY", (Liste(
        "/vergabe-und-beschaffungsportal-855722", r"^/_b/[0-9a-f]{32}/20\d\d-\d{7}\.pdf$", art=_A,
        titel_vorspann=r"(?:PDF\s+[\d.,]+\s*[kKM]B\s+\d{1,2}\.\d{1,2}\.\d{4}\s+)?LV-Nr\.\s*[\d-]+\s*-\s*"),)),  # Dateiangaben des Listenpunkts
))
NOLIS = replace(NOLIS, stellen=NOLIS.stellen + (
    # Amt Mecklenburgische Schweiz „Bekanntgabe über die Zuschlagserteilungen“: davor eine NOLIS-Hinweisseite (Freigabe des Nutzers
    # 02.12.2026 für alle solchen Zwischenseiten)
    Stelle("amt-mecklenburgische-schweiz.de", "Amt Mecklenburgische Schweiz", "MV", (_no18(
        "/bekanntmachungen/ausschreibungen-vergaben/bekanntgabe-ueber-die-zuschlagserteilungen/", art=_V),)),
))

# === Welle 53 (03.12.2026): 149 recherchierte Stellen mit eigener Liste (Lesung der Recherche-Sitzung, Gruppen a–f) ===
_W53C_TAG_LANG = r"\d{1,2}\.\s*[A-Za-zÄäÖöÜü]+\s+\d{4}"
KOMMUNAL_SONSTIGE = replace(KOMMUNAL_SONSTIGE, stellen=KOMMUNAL_SONSTIGE.stellen + (
    # 097 Neubrandenburger Stadtwerke „Vergabebekanntmachungen mit Auftragnehmer“: Tabelle „Zeitpunkt“ (Kalenderwoche) | Titel, je Zeile
    # ein VHB-Formblatt 341 als Datei (/ausschreibung/user_upload/341_<Tag>.pdf). Die Ausschreibungen stehen auf eigenen Unterseiten. Die
    # Kalenderwoche ist keine Veröffentlichung, der Tag im Dateinamen auch nicht (uneinheitlich, teils ohne Jahr): ohne Datum. „… im
    # Auftrag der neu-medianet GmbH“ bzw. „… der Neubrandenburger Wasserbetriebe GmbH“: die Tochter ist die Auftraggeberin
    # Welle 53 (03.12.2026)
    Stelle("neu-sw.de", "Neubrandenburger Stadtwerke GmbH", "MV", (Liste(
        "/unternehmen/ausschreibungen/vergabebekanntmachungen-mit-auftragnehmer", r"^/ausschreibung/user_upload/341_[^/]+\.pdf$", art=_V,
        auftraggeber_titel=r"\bim Auftrag der (.+?(?:GmbH|AG|mbH))\s*$"),)),
    # 163 Entsorgungsverband Saar „Auftragsvergaben“: je Maßnahme (Abwasseranlage) eine Überschrift, darunter die Datei mit dem Gegenstand
    # als Linktext („… (pdf | 0,1 MB)“), Ordner …/Auftragsvergaben/<Jahr>/. Oben die abgeschlossenen öffentlichen Ausschreibungen (Dateien
    # „Bekanntmachung_E…“, VHB-Formblatt 121 mit Angebotsfrist, ohne Auftragnehmer: Ausschreibungstext), darunter „Sonstige
    # Auftragsvergaben“ (Dateien „DIREKT_…“, freiwillige Information über Direktaufträge mit beauftragtem Unternehmen). Kein Datum auf der Seite
    # Welle 53 (03.12.2026)
    Stelle("evs.de", "Entsorgungsverband Saar", "SL", (Liste(
        "/evs/ausschreibungen/auftragsvergaben", r"^/fileadmin/user_upload/EVS/Ausschreibungen/Auftragsvergaben/\d{4}/[^/]+\.pdf$",
        kontext="ueberschrift", art_muster=((r"/DIREKT_", _V), (r"Bekanntmachung", _A))),)),
    # 000 GEOMAR Einkauf: Unterseiten „Liefer-/Dienstleistungen“ (§ 30 Abs. 1 UVgO) und „Bauleistungen“ (§ 20 Abs. 3 VOB/A) mit Abschnitten
    # „Information … über die Erteilung eines Auftrages“: je Absatz „<Gegenstand> (veröffentlicht am TT.MM.JJJJ)“ mit der Datei NV_….pdf
    # (Nachveröffentlichung, teils gescannt). Ankündigungen und Auftragsbekanntmachungen derselben Seiten sind derzeit leer; „Freiberufliche
    # Leistungen“ ohne Einträge
    # Welle 53 (03.12.2026)
    Stelle("geomar.de", "GEOMAR Helmholtz-Zentrum für Ozeanforschung Kiel", "SH", tuple(Liste(
        pfad, r"^/fileadmin/content/service/einkauf/Nachveroeffentlichungen/[^/]+\.pdf$", art=_V, kontext="p",
        datum_text=r"\(veröffentlicht am\s*(\d{1,2}\.\d{1,2}\.\d{4})\)", titel_nachspann=r"\s*\(veröffentlicht am[^)]*\)\s*$")
        for pfad in ("/service/einkauf/liefer-dienstleistungen", "/service/einkauf/bauleistungen"))),
    # 002 Hamburger Friedhöfe „Vergebene Aufträge“: Absätze „<Vergabe-Nr.> <Gegenstand> [Datum] pdf_download“ unter „UVgO 2026“ und „VOB
    # 2026“, Dateien …/vergebene_Auftraege_2026/Transparenz_….pdf. Das Datum bei drei Einträgen hat keine Erklärung (keine Veröffentlichung,
    # es fällt nur aus dem Titel); FV/26/068 steht zweimal mit derselben Datei
    # Welle 53 (03.12.2026)
    Stelle("friedhof-hamburg.de", "Hamburger Friedhöfe AöR", "HH", (Liste(
        "/unternehmen/ausschreibungen/vergebene-auftraege/", r"^/fileadmin/Ablage/Downloads/Ausschreibungen/vergebene_Auftraege_\d{4}/[^/]+\.pdf$",
        art=_V, kontext="p", titel_nachspann=r"[\s,.]*(?:\d{1,2}\.\d{1,2}\.\d{4})?\s*pdf[\s_-]*download\s*$"),)),
    # 216 Amt Süderbrarup „Vergabe- und Förderbekanntmachungen“ (§ 9 Abs. 2 SHVgVO): tx_news-Liste, je Meldung Datum (datePublished), Titel,
    # Anriss „Die vollständige (Vergabe)bekanntmachung erhalten Sie hier zum Download“ und „Weiterlesen“ auf /aktuelles/<Kurzname>; die
    # Detailseite verweist auf das Formblatt 341 bzw. die Vergabebekanntmachung (auch bei Anriss „Bekanntmachung“). Zehn je Seite, Folgeseiten
    # über „nächste“ (… /page?tx_news_pi1[currentPage]=2)
    # Welle 53 (03.12.2026)
    Stelle("amt-suederbrarup.de", "Amt Süderbrarup", "SH", (Liste(
        "/vergabebekanntmachungen", r"^/aktuelles/[^/]+$", art=_V, kontext="div",
        titel_nachspann=r"\s*Die vollständige (?:Vergabe)?bekanntmachung erhalten Sie hier zum Download.*$",
        folgeseite_muster=r'<li class="next">\s*<a href="([^"]+)"'),)),
    # 100 Stadtentwässerung Dresden „Ausschreibungen“: drei Tabellen (Titel | Ort) unter „Ankündigungen“, „Öffentliche Ausschreibungen“ und
    # „Vergebene Aufträge“, alle Detailseiten unter /ueber-uns/ausschreibungen/<Kurzname>/; Art nach der Zwischenüberschrift. Die
    # Detailseite nennt „Veröffentlichungsdatum“, Auftragnehmer und Vergabeart
    # Welle 53 (03.12.2026)
    Stelle("stadtentwaesserung-dresden.de", "Stadtentwässerung Dresden GmbH", "SN", (Liste(
        "/ueber-uns/ausschreibungen/", r"^/ueber-uns/ausschreibungen/[^/]+/?$", kontext="ueberschrift_art",
        art_muster=((r"Vergebene Aufträge", _V), (r"Ankündigungen", _P), (r"Öffentliche Ausschreibungen", _A)),
        bereich=(r"<h3>Ankündigungen</h3>", r"</main>|<footer"), datum_detail=r"Veröffentlichungsdatum:\s*(\d{1,2}\.\d{1,2}\.\d{4})"),)),
    # 221 Bisingen „Ausschreibungen der Gemeinde“: tx_news-Listen unter „Öffentliche Ausschreibungen“, „Beschränkte Ausschreibungen“
    # (Vorinformationen § 20 Abs. 4) und „Vergaben“ (§ 20 Abs. 3); Datum (datePublished) vor dem Titel. Die Vergaben heißen meist nur
    # „Bekanntmachung einer Auftragsvergabe Information nach § 20 Abs. 3 VOB/A“, der Gegenstand steht nur im Dateinamen der Detailseite;
    # wo er im Titel folgt („…, Abwasserbeseitigung: Umbau Pumpwerk“), bleibt nur er. „Mehr anzeigen“ blättert die Vergaben weiter
    # Welle 53 (03.12.2026)
    Stelle("gemeinde-bisingen.de", "Gemeinde Bisingen", "BW", (Liste(
        "/schaffen/ausschreibungen/", r"^/schaffen/ausschreibungen/detailansicht/news/[^/]+/?$", kontext="ueberschrift_art", ueberschrift_bis=2,
        art_muster=((r"\bVergaben\b", _V), (r"Vorinformation|Vorabbekanntmachung|Beschränkte Ausschreibungen", _P), (r"Öffentliche Ausschreibungen", _A)),
        datum_text=rf"^({_W53C_TAG_LANG})\b",
        titel_vorspann=rf"{_W53C_TAG_LANG}\s*(?:Bekanntmachung einer Auftragsvergabe\s+Information nach § 20 Abs\. 3 VOB/A\s*,\s*(?=\S))?",
        titel_nachspann=r"\s+(?:https?://|Auftraggeber\s*/).*$",
        folgeseite_muster=r'class="showMoreLink"><a href="([^"]+)"'),)),
    # 007 Helmholtz Munich „Vergebene Aufträge“: Kacheln mit Datum (time), Überschrift, Anriss (Verfahrensart) und „Mehr erfahren“ auf
    # /tenders/contracts-awarded/detail/<Kurzname>; sechs je Seite, Folgeseiten /seite-2 … Einzelne Ausschreibungen stehen mit in der
    # Liste („Öffentliche Ausschreibung nach VOB/A“, „Ablauf der Angebotsfrist“): Art nach dem Text der Detailseite
    # Welle 53 (03.12.2026)
    Stelle("helmholtz-munich.de", "Helmholtz Zentrum München Deutsches Forschungszentrum für Gesundheit und Umwelt (GmbH)", "BY", (Liste(
        "/ausschreibungen/vergebene-auftraege", r"^/tenders/contracts-awarded/detail/[^/]+$",
        titel_modul=(r'<div class="c-teaser c-teaser', r'<time\b[^>]*>(.*?)</h3>'), datum_text=rf"^({_W53C_TAG_LANG})\b", titel_vorspann=rf"{_W53C_TAG_LANG}\s*",
        art_text=((r"Ablauf der Angebotsfrist|Öffentliche Ausschreibung nach VOB", _A),
                  (r"Client/Firma|Firma\s*:|Verhandlungsverfahren|Negotiated procedure|Verhandlungsvergabe|Direktauftrag|Beschränkte Ausschreibung", _V)),
        folgeseite_muster=r'<a class="c-pagination__link c-pagination__link--next" href="([^"]+)"'),)),
    # 164 BGHM „Bekanntmachung bereits vergebener Aufträge“: tx_news-Karten (Titel, Aktenzeichen, „Weiterlesen“) auf
    # …/detailansicht?tx_news_pi1[news]=<Nummer>&cHash=…; die Detailseite nennt das Datum (datePublished), Auftraggeber und Unternehmen.
    # Die Abfrage gehört zur Adresse (dieselbe Detailseite auch für die Ausschreibungen)
    # Welle 53 (03.12.2026)
    Stelle("bghm.de", "Berufsgenossenschaft Holz und Metall", "RP", (Liste(
        "/bghm/amtliche-informationen/oeffentliche-ausschreibungen/vergebene-auftraege",
        r"^/bghm/amtliche-informationen/oeffentliche-ausschreibungen/detailansicht\?(?:.*&)?tx_news_pi1%5Bnews%5D=\d+", art=_V,
        abfrage_behalten=r"/detailansicht$", datum_detail=r"(?:^|\n)(\d{1,2}\.\d{1,2}\.\d{4})\s*\|\s*Bekanntmachung"),)),
    # 223 Amt Horst-Herzhorn „Ausschreibungen & Vergaben“: Abschnitt „Auftragsvergaben nach Beschränkter Ausschreibung / Freihändiger
    # Vergabe“, je Listenpunkt „<Auftraggeber>, <Maßnahme>, <Gewerk>, Bekanntmachung JJJJ-MM-TT“ mit der Datei. Das Datum der
    # Bekanntmachung steht in ISO-Form am Ende (``datum_text`` liest nur TT.MM.JJJJ bzw. Monatsnamen): vorerst ohne Datum. Der Schulverband ist
    # Auftraggeber, das Amt schreibt für ihn aus
    # Welle 53 (03.12.2026)
    Stelle("amt-horst-herzhorn.de", "Amt Horst-Herzhorn", "SH", (Liste(
        "/das-amt/herzlich-willkommen/ausschreibungen-vergaben", r"^/fileadmin/Gemeinde/Dateien/Vergabestelle/[^/]+\.pdf$", art=_V,
        bereich=(r"Auftragsvergaben nach Beschränkter Ausschreibung", r"Freiberufliche Leistungen|</main>"),
        titel_nachspann=r",?\s*Bekanntmachung\s+\d{4}-\d{2}-\d{2}\s*$", auftraggeber_titel=r"^(Schulverband [^,]+),"),)),
    # 075 Regierungspräsidium Tübingen „Vergebene Aufträge“: je Fachbereich eine Download-Tabelle (Beschreibung | Dateityp | Größe), Dateien
    # …/Ausschreibungen/VergebeneAuftraege/<Name>.pdf („Bekanntmachung vergebene Aufträge (§ 20 Abs. 3 VOB/A)“); kein Datum auf der Seite
    # Welle 53 (03.12.2026)
    Stelle("rpt.baden-wuerttemberg.de", "Regierungspräsidium Tübingen", "BW", (Liste(
        "/service/vergebene-auftraege/", r"^/fileadmin/RP-Internet/Tuebingen/Service/Ausschreibungen/VergebeneAuftraege/[^/]+\.pdf$", art=_V),), www=False),
    # 165 BGHW „Vergabebekanntmachungen“: Abschnitt „Bekanntgabe bereits vergebener Aufträge“ mit Detailseiten (Tabelle Auftragsgegenstand,
    # Verfahren, Ort, beauftragtes Unternehmen); kein Veröffentlichungsdatum (das Datum im Text ist der Vertragsabschluss)
    # Welle 53 (03.12.2026)
    Stelle("bghw.de", "Berufsgenossenschaft Handel und Warenlogistik", "BW", (Liste(
        "/ueber-uns/vergabebekanntmachungen", r"^/ueber-uns/vergabebekanntmachungen/[^/]+$", art=_V),)),
    # 108 Stadtwerke Norderstedt „Ausschreibungen“, Filter „bereits vergeben“ (tx_news-Schlagwort 18, die Abfrage gehört zur Vergabeseite):
    # Karten mit Überschrift, Anriss „Dieser Auftrag wurde bereits vergeben.“ und „Mehr lesen“; die Detailseite nennt „Veröffentlicht“
    # Welle 53 (03.12.2026)
    Stelle("stadtwerke-norderstedt.de", "Stadtwerke Norderstedt", "SH", (Liste(
        "/privatkundinnen/unternehmen/ausschreibungen/page?tx_news_pi1%5BoverwriteDemand%5D%5Btags%5D=18&cHash=34928f23b54bbe6bec9f9f3fec6888cf",
        r"^/privatkundinnen/unternehmen/ausschreibungen/detailseite/[^/]+$", art=_V,
        titel_modul=(r"<div class='swn__carousel-card__content'>", r"<h3>(.*?)</h3>"),
        datum_detail=r"Veröffentlicht\s*(\d{1,2}\.\d{1,2}\.\d{4})"),)),
    # 074 Psychiatrisches Zentrum Nordbaden „Ausschreibungen und Bekanntmachungen“: Abschnitt „Informationen über vergebene Aufträge“ mit
    # Dateien VOB_20__Auftrag_<Firma>__-_<Gegenstand>.pdf (gescannt); kein Datum auf der Seite
    # Welle 53 (03.12.2026)
    Stelle("pzn-wiesloch.de", "Psychiatrisches Zentrum Nordbaden", "BW", (Liste(
        "/ueber-uns/aktuelles/ausschreibungen", r"^/fileadmin/user_upload/psychiatrisches-zentrum-nordbaden/Dokumente_PDFe/.+\.pdf$", art=_V,
        bereich=(r"INFORMATIONEN ÜBER VERGEBENE AUFTRÄGE", r"</main>|<footer"), kontext="p"),)),
    # 033 Nahverkehrsservice Sachsen-Anhalt „Vergabeverfahren“: Aufklapper „Vergebene Aufträge“ mit Tabelle „Information nach § 30 UVgO |
    # veröffentlicht“, je Zeile die Datei und das Datum der Veröffentlichung
    # Welle 53 (03.12.2026)
    Stelle("nasa.de", "Nahverkehrsservice Sachsen-Anhalt GmbH", "ST", (Liste(
        "/ueber-nasa-gmbh/vergabeverfahren", r"^/fileadmin/content_nasa/inhalte/01_ueber_nasa/07_vergabeverfahren/04_vergebene_auftraege/.+\.pdf$",
        art=_V, kontext="tr", datum_im_titel=True),)),
    # 124 Krankenhaus Buchholz und Winsen „Auftragsvergaben“: Abschnitt „Bekanntmachungen“ (laufende Ausschreibungen, Dateien) und
    # „Auftragsvergaben – Aktuelle vergebene Aufträge“ (Datei „…_Auftragsbekanntmachung.pdf“ mit Auftragnehmer und „Auftrag erteilt am“);
    # Art nach der Überschrift
    # Welle 53 (03.12.2026)
    Stelle("krankenhaus-buchholz.de", "Krankenhaus Buchholz und Winsen gemeinnützige GmbH", "NI", (Liste(
        "/unternehmen/auftragsvergaben", r"^/typo3conf/user_upload/[^/]+\.pdf$", kontext="ueberschrift_art",
        art_muster=((r"Auftragsvergaben", _V), (r"Bekanntmachungen", _A)), ausschluss=r"Notfall"),)),
    # 208 Landkreis Ludwigsburg „Vergebene Aufträge“: Tabelle Veröffentlicht | Bezeichnung | Typ | Aktion, „Anzeigen“ führt auf die
    # Bekanntmachung bei DTVP (fremder Host); die Zeile selbst ist der Eintrag
    # Welle 53 (03.12.2026)
    Stelle("landkreis-ludwigsburg.de", "Landkreis Ludwigsburg", "BW", (Liste(
        "/landratsamt-landkreis/aktuelles/ausschreibungen/vergebene-auftraege/", r"^$", art=_V, zeilen=True),)),
    # 213 Landkreis Nordsachsen „Öffentliche Bekanntmachungen“: alle Bekanntmachungen des Landratsamts als tx_news-Liste (Datum, Uhrzeit,
    # Titel, Anriss); Vergaben nur am Anriss „Auftraggeber: … Beauftragtes Unternehmen: …“ erkennbar, die übrigen fallen weg. Nur die erste
    # Seite (Vergaben sind selten, neue stehen oben)
    # Welle 53 (03.12.2026)
    Stelle("landkreis-nordsachsen.de", "Landkreis Nordsachsen", "SN", (Liste(
        "/landratsamt/aktuelles/oeffentliche-bekanntmachungen", r"^/landratsamt/aktuelles/oeffentliche-bekanntmachungen/artikel/[^/]+$", art=_V,
        titel_modul=(r'<article class="news-teaser', r'<span class="time__date ">(.*?)</p>'), titel_vorspann=r"\d{1,2}:\d{2}\s*Uhr\s*",
        titel_nachspann=r"\s*Auftraggeber:.*$", ausschluss=r"^(?!(?s:.)*Beauftragtes Unternehmen)"),)),
    # 218 Kronshagen „Ausschreibungen und Auftragsvergaben“: Abschnitt „Vergaben“ mit VHB-Formblättern 341 als Datei
    # („Bekanntmachung über die Erteilung eines Auftrages: <Gegenstand>“, Ordner Diverse_Bilder); kein Datum auf der Seite
    # Welle 53 (03.12.2026)
    Stelle("kronshagen.de", "Gemeinde Kronshagen", "SH", (Liste(
        "/wirtschaft-verkehr-umwelt/wirtschaft/ausschreibungen-und-vergaben", r"^/fileadmin/Dateien/Diverse_Bilder/Bekanntmachung_ueber_die_Erteilung[^/]*\.pdf$",
        art=_V, kontext="p", titel_vorspann=r"Bekanntmachung über die Erteilung eines Auftrages:\s*"),)),
    # 230 Münstertal „Bekanntgabe der Zuschlagserteilung“: Aufklapper je Vergabe mit der Datei (Information nach § 20 Abs. 3 VOB/A); kein Datum
    # Welle 53 (03.12.2026)
    Stelle("muenstertal.de", "Gemeinde Münstertal/Schwarzwald", "BW", (Liste(
        "/aktuelles/bekanntgabe-der-zuschlagserteilung", r"^/fileadmin/user_upload/[^/]+\.pdf$", art=_V, bereich=(r"<main\b", r"</main>"),
        titel_vorspann=r"Bekanntgabe der Zuschlagserteilung\s*[-–]\s*"),)),
    # 023 BITBW „Ausschreibungen“: drei tx_news-Listen unter „Ausschreibungsbekanntmachungen“, „Zuschlagsbekanntmachungen“ und „Aufgehobene
    # Ausschreibungen“ (Überschriften mit weichen Trennstrichen), Detailseiten /ausschreibungen/artikel/<Kurzname>/ mit Verfahren und
    # beauftragtem Unternehmen; Aufhebungen bleiben außen vor. Kein Datum
    # Welle 53 (03.12.2026)
    Stelle("bitbw.de", "IT Baden-Württemberg (BITBW)", "BW", (Liste(
        "/ausschreibungen/", r"^/ausschreibungen/artikel/[^/]+/?$", kontext="ueberschrift_art",
        art_muster=((r"Zuschlag", _V), (r"Aus\W*schreib\W*ungs\W*bekannt", _A)), ausschluss=r"Auf\W*gehobene"),), www=False),
    # 113 Stadtwerke Leer „Abgeschlossene Ausschreibungen“: Absätze mit Dateien Verg<Nr><Jahr>…pdf (VHB-Formblatt 341 bzw. Information über
    # den Auftrag); ältere Vorgänge nur als Text ohne Datei (bleiben außen vor). Kein Datum, die Jahreszahl der Vergabenummer ist das Verfahrensjahr
    # Welle 53 (03.12.2026)
    Stelle("stadtwerke-leer.de", "Stadtwerke Leer AöR", "NI", (Liste(
        "/ausschreibungen/abgeschlossene-ausschreibungen", r"^/fileadmin/Ausschreibungen/[^/]+\.pdf$", art=_V),)),
    # 149 Ortenau Klinikum „Ausschreibungen“: Aufklapper „Bauvorhaben“ mit „Bekanntmachungen“ und „Nachtransparenz“ sowie „Liefer- und
    # Dienstleistungen“, Linktext = Dateiname. Die Nachtransparenz-Dateien (Zuschlagsbekanntmachungen an bund.de bzw. eForms-Ergebnisse)
    # liegen teils unter /Bauvorhaben/Nachtransparenz/, teils direkt unter /Bauvorhaben/: Art nach dem Aufklapper
    # Welle 53 (03.12.2026)
    Stelle("ortenau-klinikum.de", "Ortenau Klinikum", "BW", (Liste(
        "/aktuelles/ausschreibungen/", r"^/fileadmin/user_upload/Ausschreibungen/.+\.pdf$", kontext="ueberschrift_art", akkordeon=True,
        art_muster=((r"Nachtransparenz", _V), (r"Bekanntmachungen|Liefer- und Dienstleistungen", _A)), bindestrich=True,
        titel_nachspann=r"\.pdf$"),)),
    # --- Welle 53 (03.12.2026): Unternehmen, Einrichtungen und Kommunen mit WordPress, Contao, Neos, Joomla, Weblication ---
    # Stadtwerke Arnsberg „Vergebene Aufträge“ (Contao, ``<base href>`` auf die Wurzel): je Auftrag ein PDF unter
    # /files/default/pdf/ausschreibungen/(vergebene/); die Seite führt die Vergaben der Stadt Arnsberg mit. Die EU-Bekanntmachungen
    # „Änderung eines vergebenen Auftrages“ (Vertragsänderungen, TED-Dateien 20NN-ojsNNN) zählen nicht als Vergaben und fallen weg;
    # die Datei im Ordner /geplante/ (Im Schulbruch) ist eine beabsichtigte beschränkte Ausschreibung. Unterstrich trennt Maßnahme
    # und Gewerk; Datum nur im PDF
    Stelle("stadtwerke-arnsberg.de", "Stadt Arnsberg", "NW", (Liste(
        "/ausschreibungen/vergebene-auftraege/", r"^/files/default/pdf/ausschreibungen/(?:vergebene/|geplante/)?[^/]+\.pdf$",
        art_muster=((r"/geplante/", _P), (r".", _V)), wurzel_relativ=True, unterstrich=True,
        bereich=(r">Vergebene Aufträge<", r"</main>|<footer"),
        ausschluss=r"Änderung eines vergebenen Auftrag", titel_nachspann=r"\s*–\s*Bekanntgabe$"),)),
    # NEUWOGES Neubrandenburg „Ausschreibungen“: Ergebnisse als PDF („Ergebnis <Verfahrensart> – <Gegenstand>“) seit 2023, auch
    # für die Konzerntöchter (RSG, SJZ, Pflegeheim); die laufenden Ausschreibungen stehen in einem Reiter ohne Links. Datum nur über
    # den Upload-Ordner (kein Veröffentlichungsdatum)
    Stelle("neuwoges.de", "Neubrandenburger Wohnungsgesellschaft mbH (NEUWOGES)", "MV", (Liste(
        "/ausschreibungen/", r"^/wp-content/uploads/(?:sites/8/)?\d{4}/\d\d/[^/]+\.pdf$", art=_V,
        titel_vorspann=r"Ergebnis(?:se)?\s+(?:Freihändige Vergabe|Beschränkte Ausschreibung|Verhandlungsvergabe)\s*–?\s*"),)),
    # Niedersächsische Landesforsten „Ausschreibungen“: Abschnitt „Ex-Post-Transparenz / Bekanntmachungen“ (bis „Ex-Ante
    # Bekanntmachungen“), Linktext = Gegenstand, PDF unter /wp-content/uploads/; eine Datei „…ex-ante-transparenz.pdf“ steht mit
    # im Ex-post-Abschnitt (Vorinformation). Ausschreibungen selbst über DTVP
    Stelle("landesforsten.de", "Niedersächsische Landesforsten", "NI", (Liste(
        "/ausschreibungen/", r"^/wp-content/uploads/\d{4}/\d\d/[^/]+\.pdf$", art_muster=((r"ex-ante", _P), (r".", _V)),
        bereich=(r"Ex-Post-Transparenz / Bekanntmachungen", r"Ex-Ante Bekanntmachungen")),)),
    # Stadt Freilassing „Bekanntmachungen“: nur der Abschnitt „Vergebene Aufträge“ (zwischen „Bekanntmachungen allgemein“ und
    # „Ausschreibungen“), PDF je Auftrag; Linktext „TT.MM.JJJJ[:] Maßnahme – VE …“ (Datum ohne Erklärung: OHNE_TITELDATUM)
    Stelle("freilassing.de", "Stadt Freilassing", "BY", (Liste(
        "/bekanntmachungen/", r"^/wp-content/uploads/[^/]+\.pdf$", art=_V, bereich=(r">Vergebene Aufträge<", r">Ausschreibungen<")),)),
    # RKiSH „Vergaben“ (Contao, ``<base href>``): Abschnitt „Vergabebekanntmachungen“, je Vergabe ein PDF „Vergabebekanntmachung
    # X-RKiSH-<Jahr>-<Nr> (MMJJ)“; Gegenstand und Auftragnehmer nur im PDF, Monat/Jahr in Klammern fällt aus dem Titel.
    # Welle 54: Titel aus dem PDF („Auftragsgegenstand: …“); „Die Erstellung erfolgte am“ ist kein Veröffentlichungsdatum
    Stelle("rkish.de", "Rettungsdienst-Kooperation in Schleswig-Holstein gGmbH (RKiSH)", "SH", (Liste(
        "/vergaben.html", r"^/files/rkish/content/vergaben/[^/]+\.pdf$", art=_V, wurzel_relativ=True,
        titel_nachspann=r"\s*\(\d{4}\)$", titel_pdf=r"Auftragsgegenstand:\s*(.+?)\s*Name und Sitz"),)),
    # Kulturprojekte Berlin „Ausschreibungen“: „Vergabebekanntmachung …“ als PDF auf dem Host kultur-projekte.berlin (Bekanntmachung
    # eines vergebenen Auftrags nach § 30 Abs. 1 UVgO)
    Stelle("kulturprojekte.berlin", "Kulturprojekte Berlin GmbH", "BE", (Liste(
        "/ausschreibungen/", r"^/wp-content/uploads/\d{4}/\d\d/Vergabebekanntmachung[^/]*\.pdf$", art_muster=((r"Vergabebekanntmachung", _V),),
        datei_host="kultur-projekte.berlin", titel_vorspann=r"Vergabebekanntmachung\s+", titel_nachspann=r"\s*\(Download als PDF\)$"),), www=False),
    # KWL GmbH Lübeck (gradwerk) „Ausschreibungen“: Abschnitt „Informationen über Auftragsvergaben“, Link ohne Linktext auf
    # „/file/<Nr>-information-auftragsvergabe-vob-<Datum>.pdf“ (Gegenstand nur im PDF); Titel aus dem Dateinamen ohne Datum.
    # Welle 54: Titel aus dem PDF, die Zeile unter „<Nr> Datum: …“ vor „Abl. Nr.“ (Parkhaus „Am Holstentor“, Rückbau)
    Stelle("kwl-luebeck.de", "KWL GmbH", "SH", (Liste(
        "/de/ausschreibungen", r"^/file/[^/]*information-auftragsvergabe[^/]*\.pdf$", art=_V,
        titel_aus_datei=r"\s*\d{4} \d\d \d\d$", titel_nachspann=r"\s*\d{4} \d\d \d\d$",
        titel_pdf=r"Datum:[^\n]*\n\s*([^\n]+?)\s+Abl\.\s*Nr\."),), www=False),
    # Tourismus-Service Grömitz (Contao) „Ausschreibungen“: Aufklappliste „Gesetzliche Grundlagen zu Auftragsvergaben nach § 20 VOB/A“,
    # Gegenstand im Akkordeon-Knopf, Datei über ``?_hash=…&p=<Pfad unter /files/>`` (Kennung je Abruf neu, die Datei liegt unter
    # /files/<p>)
    Stelle("groemitz.de", "Tourismus-Service Grömitz", "SH", (Liste(
        "/ausschreibungen", r"^/ausschreibungen\?.*\bp=[^&]*Auftragsvergabe[^&]*\.pdf", art=_V, id_parameter="p", datei_pfad="/files/{id}",
        kontext="ueberschrift", akkordeon=True, titel_nachspann=r"\s+–\s+\S+\s+Auftragsvergabe\.pdf.*$"),)),
    # Stadt Kaltenkirchen (Weblication) „Vergebene Aufträge“: je Auftrag ein Absatz mit der Maßnahme und darunter der Link „PDF als
    # Download“ (Bekanntgabe der Auftragserteilung)
    Stelle("kaltenkirchen.de", "Stadt Kaltenkirchen", "SH", (Liste(
        "/de/rathaus-politik/vergebene-auftraege.php", r"^/de-wAssets/docs/aktuelles/[^/]*Auftragserteilung[^/]*\.pdf$", art=_V,
        kontext="absatz_davor"),)),
    # Amt Gransee und Gemeinden „Ausschreibungen“: Rubriken „Vergabebekanntmachung – Zuschlag“, „Bekanntmachung vergebener
    # Liefer-/Dienstleistungsaufträge“, „Bekanntmachung über einen vergebenen Auftrag (§ 20 Abs. 3 VOB/A)“, „Auftragsbekanntmachung
    # § 30 UVgO“ – alle mit PDF je vergebenem Auftrag; ohne „Sonstige Bekanntmachungen“ (Grundstücksverkäufe)
    Stelle("gransee.de", "Amt Gransee und Gemeinden", "BB", (Liste(
        "/politik-verwaltung/verwaltung/ausschreibungen/", r"^/wp-content/uploads/\d{4}/\d\d/[^/]+\.pdf$", art=_V,
        ausschluss=r"Verkauf", titel_vorspann=r"Ex-Post Bekanntmachung\s*–\s*"),)),
    # Flecken Aerzen (Joomla, jDownloads) Kategorie „Auftragsvergabe“: Tabellenzeile mit Titel und Link „Download“ auf
    # /index.php/alle-kategorien/send/3-auftragsvergabe/<id>-<slug> (liefert das PDF, TED-Ausdruck „Bekanntmachung vergebener
    # Aufträge“)
    Stelle("aerzen.de", "Flecken Aerzen", "NI", (Liste(
        "/index.php/alle-kategorien/category/3-auftragsvergabe", r"^/index\.php/alle-kategorien/send/3-auftragsvergabe/[^/]+$", art=_V,
        kontext="tr", titel_nachspann=r"\s+(?:Beliebt|Neu)\b.*$"),)),
        # 227 Gemeinde Hagen a.T.W. (Bekanntmachungsmodul „city_info“): Tabelle Datum | Bezeichnung | Autor aller amtlichen
        # Bekanntmachungen, 20 je Seite mit Folgeseiten (``span.next``); nur Einträge mit Vergabebezug (Vergabe, Ausschreibung, Ex ante,
        # Ex post). Die Detailseite nennt „Veröffentlicht am:“ und Auftraggeber, Auftragnehmer bzw. „Name des beauftragten
        # Unternehmens“. Art nach Adresse („Ex-ante-…“, „Ex-post-…“) bzw. Detailseite. Welle 53 (03.12.2026)
        Stelle("hagen-atw.de", "Gemeinde Hagen a.T.W.", "NI", (_so18(
            "/Rathaus-und-Politik/Bekanntmachungen.htm", r"^/Rathaus-und-Politik/Bekanntmachungen\.htm/Bekanntmachungen/[^/]+\.html$",
            kontext=None, ausschluss=r"^(?!.*(?:Vergabe|Ausschreibung|Ex[- ]?ante|Ex[- ]?post))", inhalt="//*[@id='content_wrapper']",
            folgeseite_muster=r'<span class="next">\s*<a href="([^"]+)"',
            titel_vorspann=r"(?:Bekanntmachung\s+)?(?:Vergaben?|Ausschreibung|Ex ante Bekanntmachung gem\. § 20 Abs\. 4 VOB/A\s*-)\s+",
            titel_nachspann=r"\s*-\s*(?:Vergabebekanntmachung nach § 30 UVgO|Ex post Transparenz)$"),)),
        # 234 Gemeinde Schwaikheim (cEasy) „Amtliche Bekanntmachungen“: cNews-Liste aller Bekanntmachungen (Wahlen, Baustellen …); nur
        # Einträge mit Vergabebezug. Die Ex-post-Artikel heißen alle „Veröffentlichungen nach §30 UVgO“, der Gegenstand steht unter
        # dem Datum des Artikels (Veröffentlichung), das Unternehmen nur im PDF. Die Seiten „Ausschreibungen“ und „Aktuelle
        # Vergabemaßnahmen“ sind leer (03.12.2026). Nicht über ``kommunal-ceasy-bw``, weil dieser Baustein keine Auswahl je Titel kennt.
        # Welle 53 (03.12.2026)
        Stelle("schwaikheim.de", "Gemeinde Schwaikheim", "BW", (Liste(
            "/aktuelles/Amtliche-Bekanntmachungen", r"^/aktuelles/Amtliche-Bekanntmachungen/Bekanntmachung\?(?:.*&)?id=\d+",
            abfrage_behalten=r"^/aktuelles/Amtliche-Bekanntmachungen/Bekanntmachung$",
            ausschluss=r"^(?!.*(?:UVgO|VOB|Vergabe|Zuschlag|Auftragserteilung|Ausschreibung))", inhalt="//div[@id='cNews_publish_article']",
            titel_text=r"(?:UVgO|VOB/A)\s*\n\d{1,2}\.\d{1,2}\.\d{4}\n([^\n]+)", datum_detail=r"\n(\d{1,2}\.\d{1,2}\.\d{4})\n"),)),
    # --- Welle 53 (03.12.2026) ---
    # Deutsche Rentenversicherung Knappschaft-Bahn-See (Tremonia DXP) „Veröffentlichung über vergebene Aufträge“: Dateikacheln auf
    # SharedDocs/…/vergebene_Auftraege/*.pdf seit 2019 (Openhouse-Beitritte zu Rabattverträgen mit „Vertragsbeginn“ im Titel). Ohne
    # „?__blob=publicationFile“ liefert die Adresse eine HTML-Seite statt der Datei: die Abfrage gehört zur Adresse. Kein Datum
    Stelle("kbs.de", "Deutsche Rentenversicherung Knappschaft-Bahn-See", "NW", (Liste(
        "/DE/UeberUns/Ausschreibungen/vergebeneAuftraege", r"^/SharedDocs/Downloads/DE/Ausschreibungen/vergebene_Auftraege/[^/]+\.pdf\?__blob=publicationFile$",
        abfrage_behalten=r"\.pdf$", titel_nachspann=r"\s+PDF\s*,?\s*$", art=_V),)),
    # Landesforstanstalt Mecklenburg-Vorpommern (Landesportal MV) „Vergebene Aufträge“: Abschnitt „Publikationen und Dokumente“, je Meldung
    # eine Überschrift (h4: „Vergebener Auftrag …“ bzw. „Auftragsänderung …“) und ein Link „Download“ auf serviceassistent/download?id=…
    # (die Abfrage ist die Adresse). Datum und Auftragnehmer nur im PDF (Dateistand ist kein Datum)
    Stelle("wald-mv.de", "Landesforstanstalt Mecklenburg-Vorpommern", "MV", (Liste(
        "/landesforst-mv/ausschreibungen/vergebene-auftraege/", r"^/serviceassistent/download\?id=\d+$", abfrage_behalten=r"^/serviceassistent/download$",
        kontext="ueberschrift", titel_vorspann=r"Ver?g?ebener\s+Auft+rag\s+(?:von\s+|zur\s+|zum\s+|über\s+)?", art=_V),)),
    # Landwirtschaftskammer Niedersachsen, Thema „Ausschreibungen“ (Forstämter im Auftrag von Kommunen): Kacheln mit Überschrift (h3) und
    # einem Link ohne Text auf die Meldung; nur „Ergebnis der beschränkten Ausschreibung …“ (ex post). „Veröffentlichung des Ergebnisses
    # einer beschränkten Ausschreibung vom …“ nennt den Tag der Ausschreibung, nicht sicher der Veröffentlichung: kein Datum. Auftraggeber
    # (Stadt Göttingen u. a.) steht in der Meldung
    Stelle("lwk-niedersachsen.de", "Landwirtschaftskammer Niedersachsen", "NI", (Liste(
        "/lwk/thema/984_Ausschreibungen", r"^/lwk/news/\d+_Ergebnis_der_", kontext="ueberschrift", art=_V),)),
    # Handwerkskammer für Unterfranken „Ausschreibungen der Handwerkskammer“: Dateiliste, „EX Post Bekanntmachung …“ (vergeben) und
    # „Öffentliche Ausschreibung nach UVgO …“ (ex ante) gemischt; Auftragnehmer und Datum nur im PDF (eingescannt)
    Stelle("hwk-ufr.de", "Handwerkskammer für Unterfranken", "BY", (Liste(
        "/artikel/ausschreibungen-der-handwerkskammer-fuer-unterfranken-78,2385,1268.html", r"^/downloads/[^/]+-78,\d+\.pdf$",
        titel_vorspann=r"EX\s*Post\s+Bekanntmachung\s+", art_muster=((r"ex-post|Ex\s*Post", _V), (r"Ausschreibung", _A))),)),
    # Bayerische Landeszentrale für politische Bildungsarbeit „Vergabebekanntmachungen“: Abschnitt „Vergabedokumentation gem. § 30 UVgO“,
    # Links „Hier: <Gegenstand>“ auf data/pdf/…vergabebekanntmachung….pdf; Datum nur als Unterschrift im PDF
    Stelle("blz.bayern.de", "Bayerische Landeszentrale für politische Bildungsarbeit", "BY", (Liste(
        "/vergabebekanntmachungen.html", r"^/data/pdf/[^/]*vergabebekanntmachung[^/]*\.pdf$", titel_vorspann=r"Hier:\s*", art=_V),)),
    # WFB Wirtschaftsförderung Bremen (zentrale Vergabestelle, auch für die Bremer Aufbau-Bank u. a.) „Ausschreibungen“: Rubriken als Karten;
    # Rubrik „Information über vergebene Aufträge“ mit Karte je Vergabe („<Auftraggeber>: <Gegenstand>“, Link „Weiter“ auf /de/page/call/<id>).
    # Der Titel steht im Kartenkopf (``titel_modul``), der Auftraggeber vor dem Doppelpunkt. Übrige Rubriken derzeit „Keine Angebote“
    Stelle("wfb-bremen.de", "WFB Wirtschaftsförderung Bremen GmbH", "HB", (Liste(
        "/de/page/aktuelles/ausschreibungen", r"^/de/page/call/\d+$", bereich=(r'list__title">\s*Information über vergebene Aufträge', r'<div class="list">|<footer'),
        titel_modul=(r'<div class="list-item__content"', r'list-item__header-title">(.*?)</div>'), auftraggeber_titel=r"^([^:]{3,80}):\s", art=_V),)),
    # SWN Stadtwerke Neuwied (Unternehmensgruppe mit Servicebetrieben, GSG, Kreiswasserwerk) „Ausschreibungen“: Abschnitt „Auftragsvergaben“
    # (h2) mit Kästen je Vergabe, Mandant fett darüber, Link „Auftragsvergabe: …“ auf ein PDF; Auftragnehmer nur im PDF, Jahr nur im
    # Dateinamen. Der Mandant (derzeit nur Servicebetriebe Neuwied AöR) ist mit vorhandenen Optionen nicht lesbar: Auftraggeber = Stelle
    # Befund 17.12.2026 (Rubrikenprüfung): dieselbe Seite führt davor „1. Öffentliche Ausschreibungen/ Offene Verfahren“, „2. Beschränkte
    # Ausschreibungen mit öffentlichem Teilnahmewettbewerb …“ und „Informationen über beabsichtigte Beschränkte Ausschreibungen“ (je h2,
    # Links „Ausschreibung: …“). Eine zweite Liste mit demselben Pfad geht nicht (``stelle_und_liste``); der Bereich beginnt deshalb bei
    # der ersten Rubrik, die Art kommt aus der h2 davor. Quell-IDs (Pfad des PDFs) bleiben; ohne Überschrift (alte Rohdateien) gilt _V
    Stelle("swn-neuwied.de", "Stadtwerke Neuwied GmbH", "RP", (Liste(
        "/ausschreibungen", r"^/swn/Ueber-uns/Unsere-Ausschreibungen/Unsere-Ausschreibungen/[^/]+\.pdf$",
        bereich=(r"<h2>1\. &Ouml;ffentliche Ausschreibungen|<h2>Auftragsvergaben</h2>", r"<footer|</main>"),
        titel_vorspann=r"(?:Auftragsvergabe|Ausschreibung):\s*", kontext="ueberschrift_art", ueberschrift_bis=2,
        art_muster=((r"\bAuftragsvergaben\s*$", _V), (r"beabsichtigte Beschr", _P),
                    (r"Öffentliche Ausschreibungen/ Offene Verfahren\s*$|Beschränkte Ausschreibungen mit öffentlichen Teilnahmewettbewerb", _A),
                    (r".", _V))),)),
    # Neckar-Odenwald-Kreis „Vergebene Aufträge“: EGOTEC-Dateitabelle (Typ, Titel, Größe, Datum = Dateistand) seit 2022; Titel mit
    # Aktenzeichen „LRANOK-…“ bzw. „GTO Neubau … vergebene Aufträge“. Die Abfrage „?original_suffix=1“ ist für den Abruf nicht nötig
    Stelle("neckar-odenwald-kreis.de", "Neckar-Odenwald-Kreis", "BW", (Liste(
        "/Landratsamt/Ausschreibungen+|+Angebote/Vergebene+Auftr%C3%A4ge.html",
        r"^/nok_media/landratsamt/ausschreibungen\+\+\+bekanntmachungen/Vergebene\+Aufträge/[^/]+\.pdf$",
        titel_vorspann=r"\d{3}\s+-\s+", titel_nachspann=r"\s+vergebene Aufträge$", art=_V),)),
    # Verbandsgemeinde Unkel „Informationen gemäß § 20 (3) VOB/A“: Ordnerseite, je Vergabe ein Unterordner (Gegenstand als Name) mit dem
    # ausgefüllten VHB-Formblatt 341 (…_vergabebekanntmachung.pdf); kein Veröffentlichungsdatum
    Stelle("vgvunkel.de", "Verbandsgemeinde Unkel", "RP", (Liste(
        "/vg_unkel/Rathaus/Bekanntmachungen%20&%20Ausschreibungen/Ausschreibungen%20und%20Informationen/Informationen%20%C2%A7%2020%20Abs.%203%20VOB%20A/",
        r"/Informationen § 20 Abs\. 3 VOB A/[^/]+/[^/]+\.pdf$", art=_V),)),
    # Landesbetrieb Straßenbau und Verkehr Schleswig-Holstein (Government Site Builder, Landesportal) „Dokumentation VOB/A und UVgO bzw.
    # SHVgVO“: zwei Ergebnislisten (Datum, Titel) mit je fünf Einträgen und eigenem Blättern: „Beabsichtigte …“ (Dateienbeabsichtigt, 9)
    # und „Vergebene Aufträge“ (Dateienvergeben, 24). Detailseite mit Feldern a)–e). Der jeweils erste „Weiter“-Link führt erst durch die
    # beabsichtigten, dann (mit deren letzter Seite in der Abfrage) durch alle vergebenen. Datum der Liste = GSB-Erscheinungsdatum.
    # Stelle laut Lesung „Polizei SH“, die Seite gehört dem LBV.SH
    Stelle("schleswig-holstein.de", "Landesbetrieb Straßenbau und Verkehr Schleswig-Holstein (LBV.SH)", "SH", (Liste(
        "/DE/landesregierung/ministerien-behoerden/LBVSH/Service/AusschreibungenVergaben/VOB_A",
        r"^/DE/landesregierung/ministerien-behoerden/LBVSH/Service/AusschreibungenVergaben/VOB_A/Dateien(?:vergeben|beabsichtigt)/[^/]+$",
        kontext="tr", art_muster=((r"/Dateienvergeben/", _V), (r"/Dateienbeabsichtigt/", _P)),
        folgeseite_muster=r'c-nav-index__item--next">\s*<a href="([^"#]+)'),)),
))
DVV_DOKUMENTE = replace(DVV_DOKUMENTE, stellen=DVV_DOKUMENTE.stellen + (
        # 203 Landkreis Freudenstadt „Öffentliche Bekanntmachungen“: lange Liste amtlicher Bekanntmachungen (bis 2024, ohne Blättern),
        # je Bekanntmachung eine Überschrift (h3) und darunter die Anhänge (``params_E…_Dattachment/<Nummer>/…pdf``). Vergebene Aufträge
        # nur unter „Mitteilung über (die) Zuschlagserteilung …“; alles andere (Tagesordnungen, Satzungen, Allgemeinverfügungen) fällt
        # über die Überschrift weg. Die PDFs sind Scans ohne Text. Kein Datum am Eintrag. Welle 53 (03.12.2026)
        Stelle("kreis-fds.de", "Landkreis Freudenstadt", "BW", (Liste(
            "/aktuelles/bekanntmachungen/oeffentliche-bekanntmachungen",
            r"^/site/Landkreis-Freudenstadt-2024/get/params_E-?\d+_Dattachment/\d+/(?:[^/]*Zuschlag|Beschr(?:ä|ae)nkte Ausschreibung)[^/]*\.pdf$",
            kontext="ueberschrift_art", art_muster=((r"Zuschlagserteilung", _V),),
            titel_vorspann=r"(?:Mitteilung\s+(?:über\s+(?:die\s+)?)?Zuschlagserteilung|Beschränkte Ausschreibung)\s*[-–]\s*"),)),
        # 207 Stadt Weinheim „Informationspflichten“: Linkliste der Zuschlagserteilungen aus Verhandlungsvergaben (UVgO) mit
        # führendem „-“ im Linktext; der VOB-Abschnitt ist derzeit leer. Kein Datum auf der Seite. Welle 53 (03.12.2026)
        Stelle("weinheim.de", "Stadt Weinheim", "BW", (Liste(
            "/startseite/stadtthemen/Vergabe_Zuschlagserteilung.html",
            r"^/site/WeinheimRoot/get/documents_E-?\d+/weinheim/Dateien/PDF-Dateien/60/Zuschlagserteilungen/.+\.pdf$", _V,
            titel_vorspann=r"[-–]\s*"),)),
))
NOLIS = replace(NOLIS, stellen=NOLIS.stellen + (
        # 199 Stadt Burgdorf: Bekanntmachungen der Rubrik „Ausschreibungen“ (902000015), gemischt mit Ausschreibungen; nur die
        # Ex-post-Meldungen (Adresse „vergebene-auftraege-…“). Alle tragen dieselbe Überschrift „Vergebene Aufträge gem. § 30 Abs. 1
        # UVgO bzw. § 20 Abs. 3 VOB/A (Ex-Post-Transparenz)“, der Gegenstand steht in der Zeile darunter; „Amtliche Bekanntmachung vom
        # TT.MM.JJJJ“ am Ende ist die Veröffentlichung („Auftrag vom“ nicht). Welle 53 (03.12.2026)
        Stelle("burgdorf.de", "Stadt Burgdorf", "NI", (Liste(
            "/portal/bekanntmachungen/uebersicht-0-20500.html?naviID=902001641&brotID=902001641&rubrik=902000015&bereich=2&no_container_bilder=0",
            r"^/portal/bekanntmachungen/vergebene-auftraege-[^/]+\.html$", _V,
            titel_text=r"\(Ex-Post-Transparenz\)\n(?!Vergebene Auftr)([^\n]+)\n",
            datum_detail=r"Amtliche Bekanntmachung vom (\d{1,2}\.\d{1,2}\.\d{4})"),)),
        # 235 Stadt Boizenburg/Elbe: allgemeine Bekanntmachungen (Satzungen, Wahlen …, 22 Seiten mit „nächste Seite“); nur
        # „Vergabebekanntmachung: …“ (Information nach § 20 Abs. 3 VOB/A bzw. § 30 Abs. 1 UVgO über die Erteilung eines Auftrages,
        # Unternehmen im angehängten Dokument). Titel aus der Liste ohne „Vergabebekanntmachung:“, Datum „Amtliche Bekanntmachung vom“.
        # Welle 53 (03.12.2026)
        Stelle("boizenburg.de", "Stadt Boizenburg/Elbe", "MV", (Liste(
            "/portal/bekanntmachungen/uebersicht-0-28851.html?titel=Bekanntmachungen",
            r"^/portal/bekanntmachungen/(?:vergabe|auftragsvergabe|zuschlag)[^/]*\.html$", folgeseiten=True, titel_quelle="liste",
            titel_vorspann=r"Vergabebekanntmachung:\s*", datum_detail=r"Amtliche Bekanntmachung vom (\d{1,2}\.\d{1,2}\.\d{4})"),)),
        # 236 Samtgemeinde Horneburg „Vergaben“ (eigene Menüseite neben „Ausschreibungen“): Bekanntmachungen mit dem immer gleichen
        # Titel „Vergabe Samtgemeinde Horneburg“, der Gegenstand steht in der Tabelle („Auftragsgegenstand:“); „Amtliche
        # Bekanntmachung vom TT.MM.JJJJ“ ist die Veröffentlichung. Welle 53 (03.12.2026)
        Stelle("horneburg.de", "Samtgemeinde Horneburg", "NI", (Liste(
            "/rathaus-politik/aktuelles-allgemeines/vergaben/", r"^/portal/bekanntmachungen/[^/]+\.html$", _V,
            titel_text=r"\nAuftragsgegenstand:\s*\n([^\n]+)\n",
            datum_detail=r"Amtliche Bekanntmachung vom (\d{1,2}\.\d{1,2}\.\d{4})"),)),
))
IONAS = replace(IONAS, stellen=IONAS.stellen + (
        # 224 Verbandsgemeinde Seehausen (Altmark) „Publikationen“: Seiten je Veröffentlichung (meist Zuwendungsbescheide); vergebene
        # Aufträge sind „Auftragsbekanntmachung -<Gegenstand>-“ (§ 20 VOB/A, im PDF „Auftragnehmer“ genannt, geprüft 03.12.2026) und
        # „Bekanntgabe der Zuschlagserteilung (§ 20 (3) VOB/A)“ (Gegenstand im Text). Die PDFs stehen nur in den JSON-Daten des
        # Download-Widgets (wie Baumholder); seit Welle 54 liest ``pdf_links`` sie dort (``downloadHref``) als Begleitdateien.
        # Kein Datum. Welle 53 (03.12.2026)
        Stelle("seehausen-altmark.de", "Verbandsgemeinde Seehausen (Altmark)", "ST", (Liste(
            "/service-verwaltung/service/publikationen/",
            r"^/service-verwaltung/service/publikationen/(?:auftragsbekanntmachung|bekanntgabe-der-zuschlagserteilung)[^/]*/$", _V,
            bereich=(r"<main\b", r"</main>"), titel_quelle="liste", titel_vorspann=r"Auftragsbekanntmachung\s*-\s*", titel_nachspann=r"\s*-\s*$",
            titel_text=r"Information nach Zuschlagserteilung\s*\n\(§[^\n]*\)\s*\n([^\n]+)", inhalt="//main"),)),
))
VERWALTUNGSPORTAL = replace(VERWALTUNGSPORTAL, stellen=VERWALTUNGSPORTAL.stellen + (
        # 237 Verbandsgemeinde Obere Aller „Bekanntmachungen“: Tabelle aller amtlichen Bekanntmachungen seit 2009 (Veröffentlicht am |
        # Titel, Detailseite ``/bekanntmachung/<n>/<name>`` mit PDF auf daten.verwaltungsportal.de). Vergebene Aufträge sind die
        # „Auftragsbekanntmachung … Freihändige Vergabe nach VOB/A …“ (VHB 121 „nach Auftragserteilung“ mit beauftragtem Unternehmen,
        # PDFs 2025/2026 gelesen) und die „Bekanntmachung über die Zuschlagserteilung nach § 20 (3) VOB/A“. Die älteren Einträge mit
        # Geschäftszeichen ohne Zusatz „Auftrag Vergabe“ sind die Aufforderung vor der Vergabe (VHB 121 mit Angebotsabgabe, 2021
        # gelesen) und fallen weg, ebenso Stellen-, Wahl- und Bauausschreibungen. Datum aus der Spalte „Veröffentlicht am“.
        # Welle 53 (03.12.2026)
        Stelle("obere-aller.de", "Verbandsgemeinde Obere Aller", "ST", (Liste(
            "/bekanntmachungen/index.php", r"^/bekanntmachung/\d+/[^/]+$", _V, kontext="tr", detail_datei_host="daten.verwaltungsportal.de",
            ausschluss=r"^(?!.*(?:Freihändige Vergabe|Zuschlagserteilung))|Geschäftszeichen(?!.*Auftrag Vergabe)", titel_quelle="liste",
            titel_vorspann=r"Auftragsbekanntmachung\s*-?\s*Freihändige Vergabe nach VOB/A\s*[-;]\s*(?:Geschäftszeichen:\s*[^;]*;\s*)?",
            titel_nachspann=r"[\s;]*Auftrag Vergabe$"),)),
))

# === Welle 54 (04.12.2026): Reste aus Welle 53 mit neuen Optionen (``titel_pdf``, ``downloadHref``) ===
IKISS = replace(IKISS, stellen=IKISS.stellen + (
    # 233 Stadt Heidenau „Ausschreibungen“, Abschnitt „Vergebene Aufträge“: je Vergabe ein PDF unter /media/custom, Linktext nur
    # „VOB/A §20“ bzw. „VOL/A §19“; der Gegenstand steht im PDF („Art und Umfang der Leistung: …“, ``titel_pdf``). Kein Datum
    Stelle("heidenau.de", "Stadt Heidenau", "SN", (_ik(
        "/Stadt-Rathaus/Rathaus/Ausschreibungen/", art=_V, bereich=(r"<h2>Vergebene Auftr", r"<h2|</main>|<footer"),
        titel_pdf=r"Art und Umfang der Leistung:\s*([^\n]+)"),)),
))

# === Welle 55 (05.12.2026): Lückenschluss der Städte-Liste (Plauen und Itzehoe weiter gesperrt, docs/sperren.md) ===
KOMMUNAL_SONSTIGE = replace(KOMMUNAL_SONSTIGE, stellen=KOMMUNAL_SONSTIGE.stellen + (
    # Stadt Ostfildern (cEasy) „Vergaben <Monat> <Jahr>“: je Monat und Bereich eine Mitteilung (Kategorie „Vergabe“) mit Tabelle
    # Projekt | Gewerk | Auftragnehmer | Ausführung | Vergabe (§ 20 Abs. 3 VOB/A, § 30 UVgO; sechs Monate vorgehalten). Die Übersicht
    # /ausschreibungen-vergaben füllt erst JavaScript, die Mitteilungen stehen in der Sitemap (``sitemap``). Titel = Überschrift und
    # Unterzeile („Vergaben im Bereich Planung“), Datum unter „Vergabe“ im Kopf der Mitteilung
    Stelle("ostfildern.de", "Stadt Ostfildern", "BW", (Liste(
        "/sitemap.site_1.xml", r"^/mitteilung/(?:[^/]*-)?Vergaben-[^/]*-article\d+$", _V, sitemap=True, titel_aus_datei=r"\s*article\d+$",
        titel_quelle=("//h1[contains(@class,'card-title')]", "//div[contains(@class,'card-text')]/p[not(time)]"),
        datum_detail=r"\nVergabe\s*\n\s*(\d{1,2}\.\d{1,2}\.\d{4})\n"),)),
))

# === Welle 63 (10.12.2026): Stadt Laupheim „Bauausschreibungen“ (Hirsch & Wölfl hw_record wie Dossenheim) ===
# Im Kommunal-Scan (18.11.2026) 18 Einträge; Welle 60 hatte Laupheim wegen einer unvollständigen TLS-Kette ausgelassen. Befund
# 10.12.2026: www.laupheim.de liefert die Kette jetzt vollständig (SwissSign RSA TLS DV ICA 2022 - 1, Prüfung mit certifi ohne
# Zusatz bestanden); unvollständig ist sie nur noch bei ris.laupheim.de (``http.ZWISCHENZERTIFIKATE``). Die Liste führt derzeit
# 5 Einträge, alle mit der Überschrift „Vergabeinformation“ (Information über den erteilten Auftrag, je Eintrag ein PDF
# „…_Vergabeinformation_<Maßnahme>_<Firma>.pdf“); der Gegenstand steht nur im Anrisstext („Elektroinstallation - Sanierung der
# Außenkabinen der Herrenmahdhalle“), daher Titel aus dem ersten Absatz ohne Datum auf der Detailseite
KOMMUNAL_SONSTIGE = replace(KOMMUNAL_SONSTIGE, stellen=KOMMUNAL_SONSTIGE.stellen + (
    Stelle("laupheim.de", "Stadt Laupheim", "BW", (_so18(
        "/rathaus-service/aktuelles-bekanntmachungen/bauausschreibungen/seite-1/suche-none",
        _hwd("/rathaus-service/aktuelles-bekanntmachungen/bauausschreibungen"), art=_V, kontext="ueberschrift", titel_nachspann=_W18R_MEHR,
        bereich=(r"TYPO3SEARCH_begin", r"TYPO3SEARCH_end"),
        titel_quelle="//div[contains(@class,'hwnews__show_wrapper')]//p[contains(@class,'hw_fe_parsed_text') and not(span)]"),)),
))

# === Kommunen ohne Spur in der Datenbank (Befund 14.12.2026) ===
# Auftraggeber-Abgleich vom 13.12.2026: 96 Klasse-A-Kommunen mit Eintrag aus 2026 auf der eigenen Vergabeseite und keiner einzigen
# Zeile in der Datenbank (35 in BW). Jede Seite am 14.12.2026 einmal abgerufen (Komm.ONE-Netz 194.59.x ausgelassen: Lauda-Königshofen,
# Zell am Harmersbach, Hambrücken); angebunden die Listen, die eine bestehende Familie mit Dateilinks bzw. Detailseiten liest
# (Proben in tests/fixtures/kommunal-*/k1412_*, Test tests/test_kommunen1412.py). Keine der Adressen kommt in der Datenbank vor.
_K1412_HW = (r"TYPO3SEARCH_begin", r"TYPO3SEARCH_end")
HIRSCH_WOELFL = replace(HIRSCH_WOELFL, stellen=HIRSCH_WOELFL.stellen + (
    # Remshalden: je Verfahren „Ausschreibung …pdf“ (Langtext) und „Bekanntmachung Ausschreibung …pdf“; nur die Bekanntmachung
    Stelle("remshalden.de", "Gemeinde Remshalden", "BW", (_hw18("/rathaus-politik/ausschreibungen-vergaben/vob-/-vol-ausschreibungen",
        linktext_ohne_endung=True, ausschluss=r"^Ausschreibung "),)),
    # Hemmingen: „Öffentliche Bekanntmachungen“ aller Art (leitet auf das laufende Jahr weiter), nur Titel mit Vergabebezug
    Stelle("hemmingen.de", "Gemeinde Hemmingen", "BW", (_hw18("/oeffentliche-bekanntmachungen-buergerservice/oeffentliche-bekanntmachungen",
        nur_vergaben=True),)),
    # Bad Teinach-Zavelstein: Ordner „Ex-ante“ (beabsichtigt) und „Ex-post“ (vergeben); die Überschrift nennt beide, deshalb die
    # Ordner zuerst. Ohne die Datei des Wasserwerksverbands Liebelsberg III (Linktext nur „VOB/A“)
    Stelle("bad-teinach-zavelstein.de", "Stadt Bad Teinach-Zavelstein", "BW", (_hw18("/leben-wohnen/bauen/ausschreibungen",
        art_muster=((r"/Ex-ante/", _P), (r"/Ex-post/", _V)), ausschluss=r"Wasserwerksverband_Liebelsberg"),)),
    # Gruibingen: „Amtliche Bekanntmachungen“ aller Art; Titel aus der Überschrift (Linktext nur „Ausschreibung“)
    Stelle("gruibingen.de", "Gemeinde Gruibingen", "BW", (_hw18("/rathaus-service/amtliche-bekanntmachungen", nur_vergaben=True,
        kontext="ueberschrift"),)),
    Stelle("rosenberg-baden.de", "Gemeinde Rosenberg", "BW", (_hw18("/rathaus-service/aktuelles/ausschreibungen-vergaben"),)),
))
KOMMUNAL_SONSTIGE = replace(KOMMUNAL_SONSTIGE, stellen=KOMMUNAL_SONSTIGE.stellen + (
    # hw_record-Liste wie Dossenheim. Nicht Hardt: die einzige Vergabe seiner Bekanntmachungen (Retentionsbodenfilter RÜB Bauhof)
    # steht schon über staatsanzeiger-evoportal in der Datenbank (Auftraggeber dort das Ingenieurbüro)
    Stelle("westhausen.de", "Gemeinde Westhausen", "BW", (_so18(
        "/rathaus-service/bekanntmachungen-oeffentliche-ausschreibungen/seite-1/suche-none", _hwd("/rathaus-service/bekanntmachungen-oeffentliche-ausschreibungen"),
        kontext="ueberschrift", titel_nachspann=_W18R_MEHR, bereich=_K1412_HW, ausschluss=r"wasserversorgungsverband-gvwv"),)),
    Stelle("aichtal.de", "Stadt Aichtal", "BW", (_so18(
        "/leben-wohnen/bauen-wohnen/bauausschreibungen/seite-1/suche-none", _hwd("/leben-wohnen/bauen-wohnen/bauausschreibungen"),
        kontext="ueberschrift", titel_nachspann=_W18R_MEHR, bereich=_K1412_HW),)),
    # Brühl „Bauamtsmitteilungen“: Meldungen aller Art, nur die mit Vergabebezug (öffentliche Ausschreibungen nach VOB/A)
    Stelle("bruehl-baden.de", "Gemeinde Brühl", "BW", (_so18("/bauamtsmitteilungen/", r"^/bauamtsmitteilungen/[^/]+-id_\d+/$",
        ausschluss=r"^(?!.*(?:[Aa]usschreibung|[Vv]ergabe|[Aa]uftrag))|Bebauungsplan"),)),
    # VG Pleißenaue, Seite der Mitgliedsgemeinde Fockendorf: Satzungen, Pläne und Auftragsbekanntmachungen als Dateien (Neos)
    Stelle("vg-pleissenaue.de", "Gemeinde Fockendorf", "TH", (_so18("/mitgliedsgemeinden/fockendorf.html", r"^/_Resources/Persistent/.+\.pdf$",
        nur_vergaben=True),), www=False),
    # Warthausen: „Öffentliche Bekanntmachungen“ als Dateiliste, „Bekanntgabe Vergabe …“ = vergeben
    Stelle("warthausen.de", "Gemeinde Warthausen", "BW", (_so18("/Aktuelles/Oeffentliche-Bekanntmachungen", r"\.pdf$", nur_vergaben=True,
        art_muster=((r"Bekanntgabe Vergabe", _V),) + _W18_ART),)),
    # Oberndorf am Neckar: Ausschreibungen (Tiefbau, Hochbau) und „Bekanntmachung Vergabe …“ als Dateien
    Stelle("oberndorf.de", "Stadt Oberndorf am Neckar", "BW", (_so18("/Aktuelles/Ausschreibungen", r"\.pdf$", linktext_ohne_endung=True),)),
    # Mönchweiler (WordPress Download Monitor ``/download/<Kurzname>/?tmstv=…``): öffentliche Ausschreibungen und Bekanntmachungen
    # freihändiger Vergaben bzw. Zuschlagserteilungen (§ 20 Abs. 3 VOB/A, nach dem Zuschlag) mit Datum ohne Erklärung vorn
    Stelle("moenchweiler.de", "Gemeinde Mönchweiler", "BW", (_so18("/bauen-wohnen/oeffentliche-ausschreibungen/", r"^/download/[^/?]+/?$",
        abfrage_weg=r"tmstv=\d+", art_muster=((r"Zuschlagserteilung|Freih(?:ä|ae)ndige[ -]Vergabe", _V),) + _W18_ART),), www=False),
    # Geldern (Drupal): beabsichtigte Vergaben und vergebene Aufträge als Dateien unter /system/files
    Stelle("geldern.de", "Stadt Geldern", "NW", (_so18("/rathaus-aktuelles/ausschreibungen", r"\.pdf$"),)),
    # Glandorf: Ex-ante-Veröffentlichungen (beschränkte Ausschreibungen) als Dateien, Linktext = Dateiname
    Stelle("glandorf.de", "Gemeinde Glandorf", "NI", (_so18("/wohnen-wirtschaft/fuer-unternehmen/vergabe-von-auftraegen", r"\.pdf$", bindestrich=True,
        titel_vorspann=r"Ex[-_ ]?Ante[._ -]*"),)),
))
TYPO3 = replace(TYPO3, stellen=TYPO3.stellen + (
    Stelle("altshausen.de", "Gemeinde Altshausen", "BW", (_t318("/de/rathaus-gemeinderat/service/ausschreibungen"),)),
    Stelle("lauchheim.de", "Stadt Lauchheim", "BW", (_t318("/rathaus-service/ausschreibungen-bekanntmachungen/ausschreibungen"),)),
    # Amt Schafflund: geplante Ausschreibungen und vergebene Aufträge der Gemeinden („…_GM-Lindewitt_Bauhof_Wegehobel.pdf“)
    Stelle("amt-schafflund.de", "Amt Schafflund", "SH", (_t318("/aktuelles/ausschreibungen", titel_vorspann=r"_", unterstrich=True),)),
    Stelle("amt-jevenstedt.de", "Amt Jevenstedt", "SH", (_t318("/buergerservice-politik/informationsangebote/vergaben"),)),
    Stelle("teterow.de", "Stadt Teterow", "MV", (_t318("/stadt/ausschreibungen-und-vergaben"),)),
    # Bunde: öffentliche (A…) und beabsichtigte beschränkte Ausschreibungen (B…) als Dateien. Stichprobe 15.12.2026: die Rubriken
    # „Beauftragte beschränkte Ausschreibungen …“ (C…) und „Beauftragte freihändige Vergaben“ (D…, E…) sind vergebene Aufträge (21
    # Zeilen standen als Ausschreibung in der Datenbank); Dateiname und Rubrik nennen „Beauftragte“
    Stelle("gemeinde-bunde.de", "Gemeinde Bunde", "NI", (_t318("/gemeinde/ausschreibungen", art_muster=((r"Beauftragte", _V),) + _W18_ART),)),
))
WORDPRESS = replace(WORDPRESS, stellen=WORDPRESS.stellen + (
    Stelle("samtgemeinde-brome.de", "Samtgemeinde Brome", "NI", (_wp18("/samtgemeinde/ausschreibungen/", ausschluss=r"Auftrags- und Zahlungsbedingungen"),)),
))
IONAS = replace(IONAS, stellen=IONAS.stellen + (
    Stelle("langenlonsheim-stromberg.de", "Verbandsgemeinde Langenlonsheim-Stromberg", "RP", (_io18(
        "/verbandsgemeinde-langenlonsheim-stromberg/verwaltung-politik/ausschreibungen-1/", titel_vorspann=r"©\s*Pixabay\s*",
        titel_nachspann=r"\s+Mehr\s+\d{1,2}\.\d{1,2}\.\d{4}$", ausschluss=r"Angebotsplan hinsichtlich"),)),
    Stelle("stadt-norderney.de", "Stadt Norderney", "NI", (_io18("/rathaus-politik/ausschreibung-vergabe/oeffentliche-ausschreibungen/"),)),
))
NOLIS = replace(NOLIS, stellen=NOLIS.stellen + (
    Stelle("uetze.de", "Gemeinde Uetze", "NI", (_no18("/portal/seiten/vergebene-auftraege-917000391-21300.html?rubrik=917000007", art=_V),)),
    Stelle("luebtheen.de", "Stadt Lübtheen", "MV", (_no18("/aktuelles-ortsrecht/bekanntmachungen-zu-auftragsvergaben/auftraege-mit-binnenmarktrelevanz/",
        ausschluss=r"^Aktuelles & Ortsrecht"),)),
    # Amt Siek: Ausschreibungen und erteilte Aufträge der amtsangehörigen Gemeinden (Rubriken als Überschriften). Stichprobe
    # 15.12.2026: der Meldungsblock der Seite („Es weihnachtet im Amtsgebäude“, „Neues aus den Gremien …“) ist keine Vergabe
    Stelle("amtsiek.de", "Amt Siek", "SH", (_no18("/bauen-wirtschaft/wirtschaft/ausschreibungen-vergaben/", ausschluss=r"/portal/meldungen/"),)),
))
IKISS = replace(IKISS, stellen=IKISS.stellen + (
    Stelle("rietz-neuendorf.de", "Gemeinde Rietz-Neuendorf", "BB", (_ik18("/Gemeinde/Wichtige-Themen/Ausschreibungen/"),)),
))

# === Kommunen ohne Spur in der Datenbank, Rest (Befund 15.12.2026) ===
# Die am 14.12.2026 aus Zeitgründen ungeprüften Kommunen der Liste „Klasse A ohne DB“ (Fundstelle meist eine Einzelmeldung) und
# offene Baustein-Fälle: Listenseiten am 15.12.2026 einmal abgerufen, keine der Adressen steht in der Datenbank (Abfrage über
# quell_url/quell_id). Proben in tests/fixtures/kommunal-*/k1512_*, Test tests/test_kommunen1512.py. Nicht angebunden (nur
# Einzelmeldungen in Bekanntmachungen aller Art bzw. ohne Liste): Ötisheim, Römerstein, Neuried, Offingen, Gablingen, Jahnatal
# (letzte Vergabe 2019), Bad Neualbenreuth, Scheibenberg und Amtsberg (je ein Text ohne Link), Oberwiesenthal, Bad Blankenburg
# (Frameset mit Sitzungskennung); Wangerland verweist auf die Zentrale Vergabestelle Schortens (Dateien dort).
CONTAO = replace(CONTAO, stellen=CONTAO.stellen + (
    # Stadt Grevesmühlen (zugleich Verwaltung des Amts Grevesmühlen-Land): „Abgeschlossene Vergaben“ (je Vergabe ein Kasten mit
    # <h2> „Gemeinde Rüting: Neubau … - Los 13 Trockenbauarbeiten“ und der Datei) und „Beabsichtigte Vergaben“ (15.12.2026 leer).
    # Die Dateien laufen über ``?_hash=…&p=<Pfad unter /files/>`` wie Grömitz; „Aktuelle Vergaben“ ist die subreport-Liste
    # (Plattform, über service-bund/doe schon in der Datenbank)
    Stelle("grevesmuehlen.de", "Stadt Grevesmühlen", "MV", tuple(Liste(
        f"/rathaus/ausschreibungen/{seite}.html", rf"^/rathaus/ausschreibungen/{seite}\.html\?.*\bp=gvm%2F[^&]+\.pdf", art,
        id_parameter="p", datei_pfad="/files/{id}", kontext="ueberschrift", titel_nachspann=r"\s+–\s+[^–]+\.pdf$",
        auftraggeber_titel=r"^((?:Gemeinde|Stadt)\s[^:]+?)\s*(?::|\s-\s)") for seite, art in (("abgeschlossene-vergaben", _V),
                                                                                             ("beabsichtigte-vergaben", _P)))),
    # SWG Schweinfurt „Vergabeplattform“ (20.12.2026): „Beschränkte Ausschreibung“ und „Freihändige Vergabe“, je Seite die Abschnitte
    # „Bekanntgabe“ bzw. „Ankündigung“ (beabsichtigt, am 20.12. leer) und „Veröffentlichung Auftragnehmer“; je Vergabe eine Detailseite
    # mit Zeitraum der Veröffentlichung, Unternehmen und Auftraggeber („Stadt Schweinfurt vertr. d.d. SWG“). Die offenen Verfahren
    # stehen ohne Detailseiten auf einer dritten Seite (``kommunal_textbloecke.ZUSATZ``)
    Stelle("swg-schweinfurt.de", "Stadt- und Wohnbau GmbH Schweinfurt", "BY", tuple(Liste(
        f"/de/{seite}", r"^/de/vergabeplattform-details/items/[^/]+$", kontext="ueberschrift_art", ueberschrift_bis=2, bereich=(r"<main\b", r'id="col_left"|</main>'),
        art_muster=((r"Veröffentlichung Auftragnehmer", _V), (r"Bekanntgabe|Ankündigung", _P)),
        titel_quelle="//*[contains(@class,'mod_announcementreader')]//h1", inhalt="//*[contains(@class,'mod_announcementreader')]",
        datum_detail=r"^(\d{1,2}\.\d{1,2}\.\d{4})\s+\d{1,2}:\d{2}\b") for seite in ("beschraenkte-ausschreibung", "freihaendige-vergabe"))),
))
IONAS = replace(IONAS, stellen=IONAS.stellen + (
    # Wallfahrtsstadt Kevelaer „Vergaben“: „Aktuelle Vergaben“ und „Bereits vergebene Aufträge“ (je Bauleistungen bzw. Liefer- und
    # Dienstleistungen) als IONAS-Downloadlisten, die Dateien nur als JSON im HTML (``downloads_json``). Die Newsletter-Einzelartikel
    # („Einzelartikel Vergaben“, Fundstelle des Abgleichs) verweisen nur auf diese Dateien. „Erstellt“ ist das Datum der Datei
    Stelle("kevelaer.de", "Wallfahrtsstadt Kevelaer", "NW", (Liste(
        "/rathaus-politik/vergaben/", r"^/rathaus-politik/vergaben/(?:vergaben-[a-z-]+-dokumente|vergebene-auftraege-[a-z-]+)/[^/]+\.pdf$",
        art_muster=((r"/vergebene-auftraege-", _V), (r"/vergaben-[a-z-]+-dokumente/", _A)), downloads_json=True, linktext_ohne_endung=True,
        bereich=(r"<main\b", r"</main>")),)),
))
TYPO3 = replace(TYPO3, stellen=TYPO3.stellen + (
    # Neuburg am Inn: „Information nach § 30 Abs. 1 UVgO über die Erteilung eines Auftrages“, je Auftrag eine <h5> mit dem Gegenstand
    # und das VHB-Formblatt 341 (Linktext = gekürzter Dateiname)
    Stelle("neuburg-am-inn.de", "Gemeinde Neuburg a.Inn", "BY", (_t318("/buergerservice-politik/rathaus/ausschreibungen", kontext="ueberschrift",
        titel_nachspann=r"\s+–\s+\S+\.pdf\b.*$"),)),
))
KOMMUNAL_SONSTIGE = replace(KOMMUNAL_SONSTIGE, stellen=KOMMUNAL_SONSTIGE.stellen + (
    # Bühlertal (Silverstripe-Blog „Bekanntmachungen“): Ausschreibungen und „Bekanntmachung vergebener Aufträge gem. § 20 Abs. 3
    # VOB/A“; der Gegenstand steht auf der Detailseite unter der Überschrift, „Veröffentlicht am 29. Mai 2026“ ebenda
    Stelle("buehlertal.de", "Gemeinde Bühlertal", "BW", (_so18(
        "/home/meine-anliegen/meldungen-and-mitteilungen/bekanntmachungen",
        r"^/home/meine-anliegen/meldungen-and-mitteilungen/bekanntmachungen/(?!accept)[^/]+$", bereich=(r"<main\b", r"</main>"),
        titel_text=r"(?:^|\n)(?:Bekanntmachung vergebener Aufträge gem(?:äß|\.)\s*§\s*20\s*Abs\.\s*3\s*VOB/A|.*folgende Arbeiten aus:)\n(.+?)\n",
        datum_detail=r"Veröffentlicht am\s+(\d{1,2}\.\s*[A-Za-zÄäÖöÜü]+\s+\d{4})"),)),
    # Amt Mecklenburgische Kleinseenplatte „Ausschreibungen & Vergabebekanntmachungen“: Dateilisten (Concrete CMS ``/download_file/
    # <Kennung>/<Seite>``), Linktext „Öffentl Ausschreibung DGH Wustrow Los 01 Fenster und Außentüren.pdf - 19.06.26“ (Datum der
    # Datei); die Informationen über beabsichtigte beschränkte Ausschreibungen stehen als Text ohne Link daneben (nicht gelesen)
    Stelle("amt-mecklenburgische-kleinseenplatte.de", "Amt Mecklenburgische Kleinseenplatte", "MV", (_so18(
        "/bekanntmachungen/vergabebekanntmachungen", r"^/download_file/[0-9a-f-]{36}/\d+$", titel_nachspann=r"\.pdf\s*-\s*\d{2}\.\d{2}\.\d{2}$"),)),
    # Amt Landhagen (WordPress) „Bekanntmachungen & Ortsrecht“, Abschnitt „Ausschreibungen / Vergaben“: Beiträge (EU-weite
    # Ausschreibungen, Informationen über vergebene Aufträge nach § 20 Abs. 3 VOB/A mit gleichlautendem Titel; der Gegenstand ist der
    # Linktext der Datei im Beitrag, unter Überschrift und Datum des Beitrags)
    Stelle("landhagen.de", "Amt Landhagen", "MV", (_so18(
        "/bekanntmachungen-ortsrecht/", r"^/[a-z0-9-]+/$", bereich=(r'id="ausschreibungen-vergaben"', r'id="stellenausschreibungen"'),
        ausschluss=r"^Weiterlesen", titel_text=r"(?:^|\n)Information über die Auftragserteilung[^\n]*\n\d{1,2}\.\d{1,2}\.\d{4}\n([^\n]+)"),)),
    # Stadt Wanfried (IONAS) „Amtliche Bekanntmachung“: Bekanntmachungen aller Art, nur die mit Vergabebezug
    Stelle("wanfried.de", "Stadt Wanfried", "HE", (_so18("/onlinedienste/amtliche-bekanntmachung/", r"^/aktuelles/\d{4}/[a-z]+/[^/]+/$",
        nur_vergaben=True, bereich=(r"<main\b", r"</main>")),)),
    # Gemeinde Gleißenberg (VGem Weiding, WordPress) „Bekanntmachungen“: Beiträge aller Art, nur die mit Vergabebezug
    Stelle("gleissenberg.de", "Gemeinde Gleißenberg", "BY", (_so18("/category/unsere-gemeinde/bekanntmachungen/", r"^/[a-z0-9-]+/$",
        nur_vergaben=True),), www=False),
    # Barchfeld-Immelborn (Verwaltungsportal, Modul „Immobilien“ = „Öffentliche Ausschreibungen“): Grundstücke und Ausschreibungen,
    # nur die mit Vergabebezug
    Stelle("barchfeld-immelborn.de", "Gemeinde Barchfeld-Immelborn", "TH", (_so18("/immobilien/index.php", r"^/immobilien/\d+/[^/]+$",
        nur_vergaben=True, titel_vorspann=r"Barchfeld-Immelborn:\s*", bereich=(r"<main\b", r"</main>")),)),
    # Amt Bad Doberan-Land (WordPress, Enfold-Knöpfe mit ``href='…'``): Abschnitte „Bekanntmachung über die beabsichtigte Vergabe von
    # Aufträgen“ und „Veröffentlichung der vergebenen Aufträge“, je Verfahren ein PDF unter /wp-content/uploads/; die Art nach dem
    # Abschnitt (die Dateinamen heißen oft gleich „Bekanntmachung-ueber-die-beabsichtigte-Vergabe-<n>.pdf“). Die Seite führt alles seit
    # 2018 (283 Dateien); keine zeitliche Tiefe nachholen (Prioritäten 07.12.2026): nur Dateien ab dem Hochladejahr 2025
    Stelle("amt-doberan-land.de", "Amt Bad Doberan-Land", "MV", (_so18(
        "/vergabebekanntmachungen-vol-vob/", r"^/wp-content/uploads/20(?:2[5-9]|[3-9]\d)/\d{2}/[^/]+\.pdf$", href_einfach=True,
        bereich=(r"<h2>Bekanntmachung über die beabsichtigte Vergabe", r'class="widgettitle"'),
        art_muster=((r"Veröffentlichung der vergebenen Aufträge", _V), (r"beabsichtigte Vergabe von Aufträgen", _P)),
        titel_vorspann=r"(?:Bekanntmachung\s+über\s+(?:die\s+|eine\s+)?beabsichtig(?:te|e|t)\s+Vergabe|Beabsichtigte Vergabe|Vergabebekanntmachung)"
                       r"(?:\s+(?:von|der)\b)?\s*[-–:]?\s*",
        auftraggeber_titel=r"(?:^|\bder )(Gemeinde\s+[^()–:]+?)(?:\s*[–:]\s|\s*\(|\s*$)"),)),
))

WELLE_15 =(LK_NORDHAUSEN, AMT_ZUESSOW, NORDENHAM, DAENISCHENHAGEN, EGG_LEO, AMT_BARTH, BOTHEL, DVV_DOKUMENTE, AICHHALDEN, JUEMME)

FAMILIEN: dict[str, Familie] = {f.kennung: f for f in (IES, IONAS, CONTENTXXL, WORDPRESS, CONTAO, TYPO3, PIXELPIONIERE, VOGELSBERG, ZWECKVERBAENDE,
                                                        IKISS, NOLIS, VERWALTUNGSPORTAL, HIRSCH_WOELFL, KIEL, UEBERLINGEN,
                                                        WOLFSBURG, REGION_HANNOVER, ERFURT, ARNSTADT, NEUMUENSTER, LK_AURICH, GRABOW,
                                                        WACHTBERG, HELMSTEDT, KOMMUNAL_SONSTIGE) + WELLE_15}


def adapter_klasse(familie: Familie) -> type:
    return type(f"KommunalLinks_{familie.kennung.replace('-', '_')}", (KommunalLinksAdapter,), {"kennung": familie.kennung, "familie": familie})


ADAPTER: dict[str, type] = {k: adapter_klasse(f) for k, f in FAMILIEN.items()}


def dateiparser(familie: Familie):
    def parser(rohdaten: bytes, abgerufen_am: datetime, veroeffentlicht_am: datetime | None = None, **_) -> Bekanntmachung:
        return bekanntmachung_aus_zip(familie, rohdaten, abgerufen_am, veroeffentlicht_am)
    return parser
