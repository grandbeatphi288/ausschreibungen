"""Vergabebeschlüsse aus den SessionNet-Ratssystemen bei Komm.ONE (``<ort>-sitzungsdienst.komm.one``), 17.12.2026: ``ratssysteme-kommone``.

Befund 04.12.2026 (Probelauf der Recherche-Sitzung, 9 Hosts gleichzeitig abgerufen): Komm.ONE antwortete auf allen
``<ort>-sitzungsdienst.komm.one`` mit „Anfrage blockiert … Muster erkannt“ (HTTP 500), auch ohne Parameter; seitdem nicht angebunden
(``ratssysteme.py``, ``docs/sperren.md``). Die Recherche vom 15.12.2026 schätzt rund 800 Vergaben im Jahr, die uns dort fehlen.

Prüfung 17.12.2026 (Nutzerauftrag, eine Anfrage nach der anderen, je mindestens 30 s Abstand, eigener User-Agent): Kalender November
von ``buchen-sitzungsdienst.komm.one`` mit HTTP 200 und echter Seite (SessionNet 5.5.6, Layout 6), danach ``robots.txt`` (sperrt nur
benannte fremde Bots, keine Regel für ``*``), eine Tagesordnung und zwei Vorlage-PDFs, alle HTTP 200. Die Sperre vom 04.12. war also
zeitlich begrenzt. 177 der 178 angebundenen Hosts haben dieselbe Adresse (194.76.38.34, Mötzingen 194.59.38.37): ein Betreiber.

Abruf wie ``ratssysteme-sessionnet`` (Monat → Kalender → Sitzung → Vergabe-Punkt → TOP-Seite/Vorlage-PDF, dieselben Regeln), aber
schonend und in kleinen Schritten:

* **Abstand:** 60 s (bis 18.12.2026 30 s) je Anfrage über alle Komm.ONE-Hosts zusammen (``rate_limit_sekunden`` der Konfiguration, ``Stelle.gruppe``
  „komm.one“), nie zwei gleichzeitig: eine Kette im Nachtlauf, der Adapter ruft nacheinander ab.
* **Budget:** höchstens 20 Abrufe je Tag (17.12. 150, 18.12. 40) über alle Hosts (``sperren.TAGESBUDGET``, Schlüssel ``sperren.KOMMONE``), dazu je Host und
  Lauf höchstens eine ``robots.txt``. Vor jedem Kalender und jeder Sitzung prüft der Adapter den Rest und hört rechtzeitig auf.
* **Reihenfolge:** Host für Host (alle Monate ab ``START`` eines Hosts, dann der nächste); der Zeiger (``ZEIGER``) merkt sich, wo
  der Lauf stand, und die nächste Nacht macht dort weiter. Erledigte Monate (abgeschlossen, alle Sitzungen gelesen) kosten keinen
  Abruf mehr.
* **Sperre:** Ein Host, der sperrt (HTTP 403/418/429, WAF, „Anfrage blockiert“ mit HTTP 5xx, keine Verbindung mehr), sperrt alle
  (``sperren.host_schluessel``: ein Schlüssel für alle Komm.ONE-Hosts); der Adapter hört sofort auf, das Sperrgedächtnis lässt bis
  zur Probe nach 20 h keinen Abruf mehr zu.
* **Auftraggeber:** der Mandant aus der Kalenderzeile („Stadt Buchen“), da die Hosts nach Orten heißen und einige von Gemeinde und
  Landkreis gemeint sein können (``Stelle.mandant``). Sitzungen eines Mandanten, den schon ein anderer Ratssystem-Baustein liest
  (z. B. „Landkreis Waldshut“ über ``kreistag.landkreis-waldshut.de``), werden übergangen.
* **Zeitraum:** ab Oktober 2026 (``START``): keine zeitliche Tiefe nachholen (Prioritäten 07.12.2026).

Vorlagensuche (20.12.2026, Nutzer: „Ja, die 101 Orte“): 101 Orte, aus denen seit Juli keine Vergabe aus einer anderen Quelle in der
Datenbank steht (``SUCHE``, ergiebigste zuerst, Notiz ``kommone-101-orte.tsv``), werden nicht mehr über Kalender und Tagesordnungen
gelesen, sondern über die Suche des Ratssystems: ein ``POST vo0040.asp`` mit „Vergabe“ und Freigabezeitraum liefert alle Vorlagen samt
PDF-Link (Live-Test Buchen 19.12.2026: 12 Vorlagen in einer Antwort), danach nur die PDFs passender Betreffe.

* Je Ort höchstens alle ``SUCHE_ABSTAND`` eine Suche; noch nicht geladene PDFs merkt sich ``state/kommone-suche.json``, damit ein
  leeres Tagesbudget keine zweite Suche kostet. Die Suchen kommen vor den Kalendern der übrigen 77 Orte (gemeinsames Budget).
* Gesucht wird bis ``SUCHE_VERZUG`` vor heute: Vorlagen erscheinen vor der Sitzung, jüngere sind oft noch nicht beraten.
* Das PDF enthält die Beschlussempfehlung, nicht den Beschluss: Der Volltext beginnt mit diesem Hinweis (``meta["vorschlag"]``).
* Zuerst nur die ersten ``SUCHE_ORTE`` Orte: nach ihnen Firmenquote und Sperrverhalten prüfen, dann auf 101 erhöhen.
* Die Suche verlangt keine Anmeldung und keine Angaben; sie ist das öffentliche Suchformular der Seite „Recherche Vorlagen“.

Liste: Probelauf der Recherche-Sitzung vom 26.11.2026 (``~/arbeit/rishosts/probe.json``, 198 Komm.ONE-Hosts): alle mit gelesenen
Sitzungen, ohne die 20 ohne Monatsliste bzw. Sitzungen; Kommentar: Vergabe-Kandidaten (Betreff) in den gelesenen Sitzungen.
"""

from __future__ import annotations

import html as html_modul
import json
import os
import re
import time
from collections.abc import Iterable, Iterator
from datetime import date, datetime, timedelta
from pathlib import Path
from urllib.parse import urldefrag, urljoin

from ausschreibungen.crawler import html_hilfen as h
from ausschreibungen.crawler import ratssysteme as r
from ausschreibungen.crawler.basis import Auftrag, Modus, Rohdatei
from ausschreibungen.crawler.http import BotSperre, TagesbudgetErschoepft
from ausschreibungen.model.schema import Bekanntmachung

KENNUNG = "ratssysteme-kommone"
START = (2026, 10)
ZEIGER = "kommone/zeiger"  # Fortschritt-Schlüssel: Index des Hosts (in ``STELLEN``), bei dem der letzte Lauf stand (``anzahl``)
GRUPPE = "komm.one"
RESERVE_SITZUNG = 4  # Tagesordnung und ein Vergabe-Punkt (TOP-Seite, Vorlagenseite, PDF)
RESERVE_KALENDER = RESERVE_SITZUNG + 1  # ein Kalender nur, wenn danach noch eine Sitzung gelesen werden kann


def _k(ort: str, name: str) -> r.Stelle:
    """Stelle ``<ort>-sitzungsdienst.komm.one``; ``name`` nur Ersatz, wenn der Kalender keinen Mandanten nennt."""
    host = f"{ort}-sitzungsdienst.komm.one"
    return r.Stelle(host, name, "BW", f"https://{host}/bi/", gruppe=GRUPPE, mandant=True)


STELLEN: tuple[r.Stelle, ...] = (
    _k("achstetten", "Achstetten"),  # 4 Kandidaten in 4 Sitzungen
    _k("adelsheim", "Adelsheim"),  # 2 in 4
    _k("aichtal", "Aichtal"),  # 7 in 7
    _k("alb-donau-kreis", "Alb-Donau-Kreis"),  # 3 in 6
    _k("albershausen", "Albershausen"),  # 3 in 5
    _k("albstadt", "Albstadt"),  # 4 in 10
    _k("allmersbach", "Allmersbach im Tal"),  # 3 in 6
    _k("altensteig", "Altensteig"),  # 5 in 4
    _k("amtzell", "Amtzell"),  # 2 in 3
    _k("bad-wildbad", "Bad Wildbad"),  # 5 in 5
    _k("bad-wimpfen", "Bad Wimpfen"),  # 1 in 6
    _k("badbellingen", "Bad Bellingen"),  # 4 in 7
    _k("badenweiler", "Badenweiler"),  # 9 in 7
    _k("balingen", "Balingen"),  # 10 in 10
    _k("baltmannsweiler", "Baltmannsweiler"),  # 0 in 5
    _k("beimerstetten", "Beimerstetten"),  # 6 in 3
    _k("bermatingen", "Bermatingen"),  # 3 in 6
    _k("biberach-riss", "Biberach an der Riß"),  # 8 in 10
    _k("biberach", "Biberach"),  # 0 in 10 (Gemeinde oder Landkreis: Mandant entscheidet)
    _k("biederbach", "Biederbach"),  # 1 in 2
    _k("bischweier", "Bischweier"),  # 3 in 2
    _k("blaufelden", "Blaufelden"),  # 11 in 9
    _k("bodnegg", "Bodnegg"),  # 2 in 3
    _k("boeblingen", "Böblingen"),  # 4 in 10 (Landkreis Böblingen liest ratssysteme-sessionnet über service.lrabb.de)
    _k("boehmenkirch", "Böhmenkirch"),  # 4 in 6
    _k("boettingen", "Böttingen"),  # 3 in 4
    _k("boetzingen", "Bötzingen"),  # 4 in 4
    _k("bretten", "Bretten"),  # 7 in 10
    _k("bretzfeld", "Bretzfeld"),  # 3 in 4
    _k("brigachtal", "Brigachtal"),  # 4 in 6
    _k("buchen", "Stadt Buchen"),  # 8 in 10; Mandant im Kalender 17.12.2026 (Golden-Set; die Tagesordnung nennt keinen Mandanten)
    _k("buchenbach", "Buchenbach"),  # 2 in 5
    _k("buehl", "Bühl"),  # 8 in 9
    _k("deizisau", "Deizisau"),  # 2 in 5
    _k("denkingen", "Denkingen"),  # 2 in 4
    _k("dettingen-erms", "Dettingen an der Erms"),  # 8 in 6
    _k("dettingen-teck", "Dettingen unter Teck"),  # 0 in 6
    _k("dornstadt", "Dornstadt"),  # 1 in 10
    _k("dusslingen", "Dußlingen"),  # 6 in 5
    _k("ebhausen", "Ebhausen"),  # 3 in 10
    _k("edineckarhau", "Edingen-Neckarhausen"),  # 5 in 6
    _k("eigeltingen", "Eigeltingen"),  # 2 in 2
    _k("eisenbach", "Eisenbach (Hochschwarzwald)"),  # 9 in 6
    _k("elzach", "Elzach"),  # 5 in 3
    _k("ettlingen", "Ettlingen"),  # 0 in 10
    _k("feldberg", "Feldberg (Schwarzwald)"),  # 0 in 5
    _k("forbach", "Forbach"),  # 2 in 4
    _k("forst", "Forst"),  # 3 in 4
    _k("freudenstadt", "Freudenstadt"),  # 1 in 10 (Gemeinde oder Landkreis: Mandant entscheidet)
    _k("freudental", "Freudental"),  # 6 in 3
    _k("frickingen", "Frickingen"),  # 5 in 5
    _k("friedrichshafen", "Friedrichshafen"),  # 0 in 10
    _k("gaggenau", "Gaggenau"),  # 0 in 10
    _k("gaildorf", "Gaildorf"),  # 9 in 10
    _k("geisingen", "Geisingen"),  # 4 in 9
    _k("gerabronn", "Gerabronn"),  # 3 in 3
    _k("gerlingen", "Gerlingen"),  # 12 in 10
    _k("gernsbach", "Gernsbach"),  # 2 in 10
    _k("gottmadingen", "Gottmadingen"),  # 2 in 8
    _k("grenzach-wyhlen", "Grenzach-Wyhlen"),  # 2 in 10
    _k("gutach", "Gutach"),  # 8 in 6 (Gutach im Breisgau oder Gutach (Schwarzwaldbahn): Mandant entscheidet)
    _k("hausen-im-wiesental", "Hausen im Wiesental"),  # 2 in 3
    _k("heddesheim", "Heddesheim"),  # 4 in 4
    _k("heidenheim", "Heidenheim"),  # 3 in 10 (Gemeinde oder Landkreis: Mandant entscheidet)
    _k("heilbronn", "Heilbronn"),  # 1 in 10 (Gemeinde oder Landkreis: Mandant entscheidet)
    _k("hemmingen", "Hemmingen"),  # 1 in 5
    _k("herbertingen", "Herbertingen"),  # 3 in 8
    _k("herbolzheim", "Herbolzheim"),  # 9 in 6
    _k("herbrechtingen", "Herbrechtingen"),  # 3 in 3
    _k("heubach", "Heubach"),  # 2 in 9
    _k("hilzingen", "Hilzingen"),  # 8 in 5
    _k("hochdorf", "Hochdorf"),  # 5 in 7
    _k("hockenheim", "Hockenheim"),  # 1 in 10
    _k("hohenfels", "Hohenfels"),  # 3 in 3
    _k("hohenstein", "Hohenstein"),  # 1 in 4 (Landkreis Reutlingen; nicht das hessische Hohenstein in ratssysteme-sessionnet)
    _k("holzgerlingen", "Holzgerlingen"),  # 3 in 10
    _k("hornberg", "Hornberg"),  # 1 in 6
    _k("huefingen", "Hüfingen"),  # 9 in 6
    _k("ihringen", "Ihringen"),  # 4 in 4
    _k("ilvesheim", "Ilvesheim"),  # 6 in 7
    _k("inzigkofen", "Inzigkofen"),  # 1 in 1
    _k("ittlingen", "Ittlingen"),  # 7 in 3
    _k("kenzingen", "Kenzingen"),  # 8 in 8
    _k("ketsch", "Ketsch"),  # 12 in 3
    _k("kirchheim-teck", "Kirchheim unter Teck"),  # 0 in 10
    _k("kisslegg", "Kißlegg"),  # 6 in 3
    _k("koenigheim", "Königheim"),  # 3 in 3
    _k("kornwestheim", "Kornwestheim"),  # 3 in 10
    _k("kraichtal", "Kraichtal"),  # 0 in 2
    _k("kressbronn", "Kressbronn am Bodensee"),  # 1 in 7
    _k("kuenzelsau", "Künzelsau"),  # 3 in 10
    _k("kuessaberg", "Küssaberg"),  # 0 in 4
    _k("kusterdingen", "Kusterdingen"),  # 4 in 5
    _k("ladenburg", "Ladenburg"),  # 18 in 10
    _k("laichingen", "Laichingen"),  # 4 in 10
    _k("landkreis-goeppingen", "Landkreis Göppingen"),  # 0 in 8
    _k("langenargen", "Langenargen"),  # 4 in 7
    _k("lauchheim", "Lauchheim"),  # 8 in 3
    _k("loeffingen", "Löffingen"),  # 3 in 10
    _k("lorch", "Lorch"),  # 2 in 3
    _k("malsch", "Malsch"),  # 2 in 10
    _k("malterdingen", "Malterdingen"),  # 2 in 5
    _k("markdorf", "Markdorf"),  # 7 in 10
    _k("maulburg", "Maulburg"),  # 2 in 8
    _k("meersburg", "Meersburg"),  # 5 in 10
    _k("metzingen", "Metzingen"),  # 7 in 10
    _k("moegglingen", "Mögglingen"),  # 1 in 6
    _k("moessingen", "Mössingen"),  # 2 in 9
    _k("moetzingen", "Mötzingen"),  # 2 in 5 (194.59.38.37)
    _k("muensingen", "Münsingen"),  # 2 in 10
    _k("muenstertal", "Münstertal/Schwarzwald"),  # 8 in 4
    _k("muggensturm", "Muggensturm"),  # 1 in 7
    _k("mundelsheim", "Mundelsheim"),  # 4 in 4
    _k("neckargemuend", "Neckargemünd"),  # 6 in 10
    _k("neresheim", "Neresheim"),  # 12 in 5
    _k("neuenstein", "Neuenstein"),  # 12 in 5
    _k("niedereschach", "Niedereschach"),  # 0 in 7
    _k("niederstetten", "Niederstetten"),  # 14 in 3
    _k("notzingen", "Notzingen"),  # 5 in 3
    _k("oberndorf", "Oberndorf am Neckar"),  # 4 in 10
    _k("oberstadion", "Oberstadion"),  # 2 in 3
    _k("oberteuringen", "Oberteuringen"),  # 2 in 5
    _k("oberwolfach", "Oberwolfach"),  # 2 in 4
    _k("oppenau", "Oppenau"),  # 4 in 7
    _k("ostfildern", "Ostfildern"),  # 3 in 7
    _k("pfronstetten", "Pfronstetten"),  # 2 in 3
    _k("plankstadt", "Plankstadt"),  # 0 in 5
    _k("pliezhausen", "Pliezhausen"),  # 0 in 10
    _k("rastatt", "Rastatt"),  # 1 in 10 (Gemeinde oder Landkreis: Mandant entscheidet)
    _k("ravensburg", "Ravensburg"),  # 2 in 10 (Gemeinde oder Landkreis: Mandant entscheidet)
    _k("reichenau", "Reichenau"),  # 2 in 7
    _k("reichenbach-fils", "Reichenbach an der Fils"),  # 4 in 6
    _k("renningen", "Renningen"),  # 9 in 10
    _k("renquishausen", "Renquishausen"),  # 1 in 3
    _k("rietheim-weilheim", "Rietheim-Weilheim"),  # 7 in 3
    _k("rohrdorf", "Rohrdorf"),  # 3 in 3
    _k("rosenfeld", "Rosenfeld"),  # 3 in 3
    _k("rotamsee", "Rot am See"),  # 9 in 3
    _k("rottenburg", "Rottenburg am Neckar"),  # 2 in 10
    _k("rottweil", "Rottweil"),  # 0 in 9 (Gemeinde oder Landkreis: Mandant entscheidet)
    _k("salem", "Salem"),  # 9 in 9
    _k("satteldorf", "Satteldorf"),  # 6 in 3
    _k("schelklingen", "Schelklingen"),  # 2 in 7
    _k("schemmerhofen", "Schemmerhofen"),  # 0 in 3
    _k("schoenwald", "Schönwald im Schwarzwald"),  # 1 in 4
    _k("schonach", "Schonach im Schwarzwald"),  # 2 in 4
    _k("schopfheim", "Schopfheim"),  # 1 in 10
    _k("schrozberg", "Schrozberg"),  # 3 in 2
    _k("schwieberdingen", "Schwieberdingen"),  # 0 in 7
    _k("schwoerstadt", "Schwörstadt"),  # 3 in 3
    _k("sigmaringendorf", "Sigmaringendorf"),  # 2 in 9
    _k("simonswald", "Simonswald"),  # 5 in 6
    _k("sonnenbuehl", "Sonnenbühl"),  # 5 in 3
    _k("sontheim-brenz", "Sontheim an der Brenz"),  # 5 in 5
    _k("steinenbronn", "Steinenbronn"),  # 14 in 9
    _k("steinmauern", "Steinmauern"),  # 11 in 3
    _k("sulzburg", "Sulzburg"),  # 16 in 10
    _k("tuningen", "Tuningen"),  # 3 in 6
    _k("ubstadt-weiher", "Ubstadt-Weiher"),  # 6 in 3
    _k("ueberlingen", "Überlingen"),  # 2 in 10
    _k("untergruppenbach", "Untergruppenbach"),  # 6 in 8
    _k("unterkirnach", "Unterkirnach"),  # 6 in 5
    _k("vellberg", "Vellberg"),  # 1 in 3
    _k("vogtsburg", "Vogtsburg im Kaiserstuhl"),  # 3 in 3
    _k("waldenbuch", "Waldenbuch"),  # 2 in 7
    _k("waldenburg", "Waldenburg"),  # 3 in 3
    _k("waldshut", "Waldshut-Tiengen"),  # 13 in 10 (Sitzungen des Mandanten „Landkreis Waldshut“ übergangen, siehe oben)
    _k("wallduern", "Walldürn"),  # 3 in 8
    _k("wangen", "Wangen"),  # 9 in 10 (Wangen bei Göppingen oder Wangen im Allgäu: Mandant entscheidet)
    _k("weikersheim", "Weikersheim"),  # 7 in 5
    _k("weil-der-stadt", "Weil der Stadt"),  # 1 in 5
    _k("weinheim", "Weinheim"),  # 2 in 10
    _k("weinstadt", "Weinstadt"),  # 6 in 10
    _k("wendlingen", "Wendlingen am Neckar"),  # 5 in 10
    _k("westerstetten", "Westerstetten"),  # 0 in 2
    _k("wildberg", "Wildberg"),  # 7 in 9
    _k("winden-im-elztal", "Winden im Elztal"),  # 14 in 4
    _k("wolfschlugen", "Wolfschlugen"),  # 2 in 3
)
NACH_HOST = {s.host: s for s in STELLEN}

# --- Vorlagensuche (20.12.2026) ---

# Rang nach Vergabe-Kandidaten der Probe vom 26.11.2026 (376 von 743)
_SUCHE = (
    "sulzburg", "niederstetten", "winden-im-elztal", "ketsch", "neresheim", "eisenbach", "huefingen", "rotamsee", "wangen",
    "dettingen-erms", "hilzingen", "aichtal", "bretten", "ittlingen", "rietheim-weilheim", "weikersheim", "dusslingen", "freudental",
    "satteldorf", "untergruppenbach", "unterkirnach", "weinstadt", "elzach", "frickingen", "hochdorf", "notzingen", "simonswald",
    "sonnenbuehl", "sontheim-brenz", "achstetten", "badbellingen", "brigachtal", "boehmenkirch", "geisingen", "ihringen", "kusterdingen",
    "laichingen", "mundelsheim", "oppenau", "albershausen", "allmersbach", "bermatingen", "bischweier", "bretzfeld", "boettingen",
    "ebhausen", "gerabronn", "herbertingen", "hohenfels", "koenigheim", "rosenfeld", "schwoerstadt", "tuningen", "vogtsburg",
    "waldenburg", "adelsheim", "amtzell", "bodnegg", "buchenbach", "denkingen", "eigeltingen", "forbach", "gernsbach", "grenzach-wyhlen",
    "hausen-im-wiesental", "heubach", "lorch", "maulburg", "moetzingen", "muensingen", "oberstadion", "oberteuringen", "oberwolfach",
    "pfronstetten", "reichenau", "schelklingen", "sigmaringendorf", "waldenbuch", "wolfschlugen", "bad-wimpfen", "biederbach",
    "dornstadt", "freudenstadt", "hohenstein", "hornberg", "inzigkofen", "kressbronn", "muggensturm", "moegglingen", "renquishausen",
    "schoenwald", "vellberg", "weil-der-stadt", "baltmannsweiler", "feldberg", "kirchheim-teck", "kuessaberg", "niedereschach",
    "plankstadt", "schemmerhofen", "westerstetten",
)
SUCHE = tuple(f"{ort}-sitzungsdienst.komm.one" for ort in _SUCHE)
SUCHE_ORTE = 10  # so viele Orte aus ``SUCHE``; nach der Prüfung von Firmenquote und Sperrverhalten: len(SUCHE)
SUCHE_ABSTAND = timedelta(days=28)
SUCHE_VERZUG = timedelta(days=14)
SUCHE_UEBERLAPPUNG = timedelta(days=7)  # später freigegebene Vorlagen mit älterem Datum
SUCHE_VERSUCHE = 3  # so oft wird ein PDF nach einem Fehler noch einmal versucht
RESERVE_SUCHE = 2  # Suche und mindestens ein PDF
# Die Trefferliste nennt keinen Mandanten: Städte der Liste, alle übrigen sind Gemeinden
_STAEDTE = frozenset({
    "adelsheim", "aichtal", "bad-wimpfen", "bretten", "elzach", "freudenstadt", "geisingen", "gerabronn", "gernsbach", "heubach",
    "hornberg", "huefingen", "kirchheim-teck", "laichingen", "lorch", "muensingen", "neresheim", "niederstetten", "oppenau", "rosenfeld",
    "schelklingen", "sulzburg", "vellberg", "vogtsburg", "waldenbuch", "waldenburg", "weikersheim", "weil-der-stadt", "weinstadt",
})
# Hosts, deren Name zu zwei Körperschaften passt: die im PDF häufiger genannte gilt, sonst nur der Ortsname
_MEHRDEUTIG = {
    "wangen-sitzungsdienst.komm.one": ("Stadt Wangen im Allgäu", "Gemeinde Wangen"),
    "freudenstadt-sitzungsdienst.komm.one": ("Landkreis Freudenstadt", "Stadt Freudenstadt"),
}
# Im Betreff „Vergabe“, aber kein Auftrag (Buchen 19.12.2026: 2 von 12 Treffern Jagdverpachtungen)
KEIN_AUFTRAG = re.compile(r"jagd|verpacht|fischerei(?:recht|pacht)|erbbaurecht|standplatz|marktst[aä]nd", re.I)

_TREFFER = re.compile(r'<a\b[^>]*\bhref="([^"]*vo0050\.\w+\?__kvonr=(\d+)[^"]*)"[^>]*>(.*?)</a\s*>', re.S | re.I)
# Antwort ohne Zusammenfassung „Suchwort(e) = Vergabe“ (Sulzburg, Niederstetten 20.12.2026): Suchwort steht nur im Feld
_SUCHFELD = re.compile(r'<input\b[^>]*\bname="__swords"[^>]*>', re.I)
_WERT_VERGABE = re.compile(r'\bvalue="Vergabe"', re.I)
_SAETZE = re.compile(r"(\d+)\s+S(?:ä|a)tze?\b")
_GREMIUM = re.compile(r"(?m)^[ \t]*Gremium:?[ \t]*\n?[ \t]*(?P<g>[^\n:]{3,80})$")
_SITZUNG_AM = re.compile(r"\b(?:Sitzung(?:stag|sdatum|stermin)?(?:\s+am)?|Beratung\s+am)\s*:?\s*(?:\w+,\s*(?:den\s+)?)?(\d{1,2})\.(\d{1,2})\.(20\d{2})\b")
_VORLAGE_NR = re.compile(r"\b(?:Vorlagen?|Drucksachen?)\s*-?\s*(?:Nummer|Nr\.?)\s*:?\s*(?P<nr>[A-Za-zÄÖÜ0-9][\w./\-]{2,30})")


def suche_url(stelle: r.Stelle) -> str:
    return f"{stelle.basis}vo0040.{stelle.ext}"


def such_felder(von: date, bis: date) -> dict[str, str]:
    """Felder des Suchformulars wie im Live-Test vom 19.12.2026 (``__sao=1``: Suchworte mit UND verknüpft)."""
    return {"__swords": "Vergabe", "__sao": "1", "__axxdat_full": von.isoformat(), "__exxdat_full": bis.isoformat(), "go": "Suchen", "__sgo": "Suchen"}


def treffer(roh: bytes, url: str) -> tuple[list[dict], int | None]:
    """Vorlagen der Trefferliste (``kvonr``, ``titel``, ``vo_url``, ``datei``) und die Zahl der Sätze laut Seite. ValueError, wenn die
    Seite nicht die Antwort auf die Suche ist (Formular ohne Suchwort, Umbau)."""
    seite = roh.decode("utf-8", "replace")
    text = html_modul.unescape(re.sub(r"<[^>]+>", " ", seite)).replace("\xa0", " ")
    if not re.search(r"Suchwort\(e\)\s*=\s*Vergabe", text) and not any(_WERT_VERGABE.search(f) for f in _SUCHFELD.findall(seite)):
        raise ValueError(f"{url}: keine Trefferliste zur Suche „Vergabe“")
    m = _SAETZE.search(text)
    aus: dict[str, dict] = {}
    for z in r.ZEILE.finditer(seite):
        if (t := _TREFFER.search(z.group(1))) is None:
            continue
        dateien = [(urldefrag(urljoin(url, html_modul.unescape(u))).url.rstrip("&"), r._text(n)) for u, n in r.LINK.findall(z.group(1)) if "getfile." in u and r._text(n)]
        aus.setdefault(t.group(2), {"kvonr": t.group(2), "titel": r._text(t.group(3)), "vo_url": urljoin(url, html_modul.unescape(t.group(1))),
                                    "datei": r.vorlage_datei(dateien)})
    return list(aus.values()), int(m.group(1)) if m else None


def ist_treffer(t: dict) -> bool:
    return bool(t["datei"]) and r.ist_kandidat(r.Punkt("Ö", t["titel"], True)) and not KEIN_AUFTRAG.search(t["titel"])


def angaben_der_vorlage(text: str) -> dict[str, str]:
    """Gremium, Sitzungstag und Nummer aus dem Kopf der Vorlage (erste 1.500 Zeichen), soweit genannt."""
    kopf, aus = text[:1500], {}
    if m := _GREMIUM.search(kopf):
        aus["gremium"] = h.norm(m.group("g"))
    if m := _SITZUNG_AM.search(kopf):
        try:
            aus["sitzung"] = date(int(m.group(3)), int(m.group(2)), int(m.group(1))).isoformat()
        except ValueError:
            pass
    if (m := _VORLAGE_NR.search(kopf)) and re.search(r"\d", m.group("nr")):
        aus["vo_nr"] = m.group("nr").rstrip(".")
    return aus


def auftraggeber_der_vorlage(stelle: r.Stelle, text: str) -> str:
    """„Stadt Sulzburg“, „Gemeinde Ketsch“; bei zwei möglichen Körperschaften die im PDF häufiger genannte, sonst der Ortsname."""
    if (wahl := _MEHRDEUTIG.get(stelle.host)) is not None:
        zahl = {n: len(re.findall(re.escape(n) + r"\b", r.fliesstext(text))) for n in wahl}
        beste = max(wahl, key=zahl.get)
        return beste if zahl[beste] and list(zahl.values()).count(zahl[beste]) == 1 else stelle.name
    return ("Stadt " if stelle.host.removesuffix("-sitzungsdienst.komm.one") in _STAEDTE else "Gemeinde ") + stelle.name


def _anderswo() -> frozenset[str]:
    """Körperschaften, deren Ratssystem schon ein anderer Baustein liest (Namen wie im Mandanten: „Landkreis Waldshut“)."""
    from ausschreibungen.crawler import ratssysteme_allris, ratssysteme_oparl

    namen = {s.name for s in r.STELLEN}
    for modul in (ratssysteme_allris, ratssysteme_oparl):
        namen |= {n for s in getattr(modul, "STELLEN", ()) if (n := getattr(s, "name", None))}
    return frozenset(namen)


def bekanntmachung_aus_datei(rohdaten: bytes, abgerufen_am: datetime, veroeffentlicht_am: datetime | None = None, **_) -> Bekanntmachung:
    return r.bekanntmachung_aus_datei(rohdaten, abgerufen_am, veroeffentlicht_am, kennung=KENNUNG, nach_host=NACH_HOST)


class KommoneAdapter(r.RatssystemeAdapter):
    """Wie ``RatssystemeAdapter``, aber Host für Host ab dem Zeiger, mit Tagesbudget und Abbruch bei der ersten Sperre."""

    kennung = KENNUNG
    stellen = STELLEN
    start = START
    # ein Budget für alle Komm.ONE-Hosts (``sperren.KOMMONE``): ist es verbraucht, endet der Lauf
    tagesbudget_je_host = False

    def __init__(self, *a, **k) -> None:
        super().__init__(*a, **k)
        self._halt_grund: str | None = None
        self._stand_pfad: Path | None = None
        self._stand: dict[str, dict] = {}
        self._anderswo = _anderswo()

    def _get(self, url: str):
        """Wie ``RatssystemeAdapter._get``; der Abstand der Gruppe zählt hier ab dem Ende des Abrufs (samt ``robots.txt`` eines neuen
        Hosts und Wiederholungen), sodass zwischen zwei Komm.ONE-Anfragen immer mindestens ``rate_limit_sekunden`` liegen."""
        try:
            return super()._get(url)
        finally:
            self._gruppe_zuletzt[GRUPPE] = getattr(self.abrufer, "uhr", time.monotonic)()

    def _post(self, url: str, felder: dict[str, str]):
        """Suche mit demselben Abstand über alle Komm.ONE-Hosts wie ``_get``."""
        uhr = getattr(self.abrufer, "uhr", time.monotonic)
        rest = self.abrufer.mindestabstand - (uhr() - self._gruppe_zuletzt.get(GRUPPE, -1e9))
        if rest > 0:
            getattr(self.abrufer, "schlafen", time.sleep)(rest)
        try:
            return self.abrufer.post(url, data=felder)
        finally:
            self._gruppe_zuletzt[GRUPPE] = uhr()

    # --- Budget und Sperre ---

    def _halt(self, reserve: int) -> bool:
        """True, wenn der Lauf aufhören muss: Sperre erkannt oder Tagesbudget bis auf ``reserve`` verbraucht."""
        if self._halt_grund is None:
            rest = self.abrufer.tagesbudget_rest(STELLEN[0].basis)
            if rest is not None and rest < reserve:
                self._halt_grund = f"Tagesbudget Komm.ONE verbraucht (noch {rest} Abrufe)"
        if self._halt_grund is not None:
            if not self.frist_abbruch:
                self.abrufer.melden(f"{KENNUNG}: {self._halt_grund}, Rest im nächsten Lauf")
            self.frist_abbruch = True  # der Lauf gilt als abgebrochen, nicht als fehlerhaft
            return True
        return False

    def _merken(self, fehler: Exception) -> None:
        if isinstance(fehler, TagesbudgetErschoepft):
            self._halt_grund = "Tagesbudget Komm.ONE verbraucht"
        elif isinstance(fehler, BotSperre):  # auch HostGesperrt (Sperrgedächtnis): alle Komm.ONE-Hosts teilen einen Schlüssel
            self._halt_grund = f"Sperre ({str(fehler)[:200]}), kein weiterer Abruf"

    # --- Reihenfolge ---

    def _zeiger(self) -> int:
        f = self._status.fortschritt(self.kennung, ZEIGER) if self._status is not None else None
        return (f.anzahl if f is not None else 0) % len(self.stellen)

    # --- Vorlagensuche: Stand je Ort in ``state/kommone-suche.json`` ---

    def _stand_laden(self) -> None:
        self._stand_pfad = Path(self._status.pfad).parent / "kommone-suche.json" if self._status is not None else None
        self._stand = json.loads(self._stand_pfad.read_text(encoding="utf-8")) if self._stand_pfad is not None and self._stand_pfad.exists() else {}

    def _stand_sichern(self) -> None:
        if self._stand_pfad is not None:
            neu = self._stand_pfad.with_suffix(".neu")
            neu.write_text(json.dumps(self._stand, ensure_ascii=False, indent=1), encoding="utf-8")
            os.replace(neu, self._stand_pfad)

    def _offen(self, host: str) -> list[dict]:
        """Treffer der letzten Suche, deren PDF noch fehlt."""
        return [t for t in self._stand.get(host, {}).get("offen", ()) if (q := f"{host}/vo/{t['kvonr']}") not in self._fertig and q not in self._gesehen
                and t.get("versuche", 0) < SUCHE_VERSUCHE]

    def _faellig(self, host: str) -> bool:
        am = self._stand.get(host, {}).get("gesucht_am")
        return am is None or h.heute_berlin() - date.fromisoformat(am) >= SUCHE_ABSTAND

    def _such_seiten(self, stelle: r.Stelle) -> Iterator[list[h.Eintrag]]:
        if not (offen := self._offen(stelle.host)):
            heute = h.heute_berlin()
            bis_zuletzt = self._stand.get(stelle.host, {}).get("bis")
            von = date.fromisoformat(bis_zuletzt) - SUCHE_UEBERLAPPUNG if bis_zuletzt else date(*self.start, 1)
            bis = heute - SUCHE_VERZUG
            url = suche_url(stelle)
            antwort = self._post(url, such_felder(von, bis))
            h.antwort_pruefen(antwort, f"Vorlagensuche {stelle.host}")
            alle, saetze = treffer(antwort.content, url)
            passend = [t for t in alle if ist_treffer(t)]
            self.abrufer.melden(f"{KENNUNG}: Suche {stelle.name} {von:%d.%m.}–{bis:%d.%m.%Y}: {len(alle)} Vorlagen, {len(passend)} passend")
            if saetze is not None and saetze > len(alle):
                self.abrufer.melden(f"{KENNUNG}: Suche {stelle.name} UNVOLLSTÄNDIG: {saetze} Sätze, nur {len(alle)} auf der Seite")
            self._stand[stelle.host] = {"gesucht_am": heute.isoformat(), "bis": bis.isoformat(), "vorlagen": len(alle), "offen": passend}
            self._stand_sichern()
            offen = self._offen(stelle.host)
        yield [h.Eintrag(schluessel=f"{stelle.host}/vo/{t['kvonr']}", daten={"host": stelle.host, "suche": True, **t}) for t in offen]

    def _vorlage_laden(self, d: dict) -> list[Rohdatei]:
        """PDF eines Treffers; leer, wenn es keinen Auftragnehmer nennt (Vorschlag erst in der Sitzung, kein Auftrag)."""
        stelle, qid = self._nach_host[d["host"]], f"{d['host']}/vo/{d['kvonr']}"
        antwort = self._get(d["datei"])
        h.antwort_pruefen(antwort, f"Vorlage {qid}")
        if antwort.content[:5] != b"%PDF-":
            raise ValueError(f"{qid}: kein PDF")
        text = r.pdf_text(antwort.content)
        self._gesehen.add(qid)
        if r.auftragnehmer(text, d["titel"]) is None:
            return []
        angaben = angaben_der_vorlage(text)
        meta = {"quell_id": qid, "host": stelle.host, "titel": d["titel"], "vo_url": d["vo_url"], "datei_url": d["datei"], "vorschlag": True,
                "mandant": auftraggeber_der_vorlage(stelle, text), "sitzung_url": d["vo_url"], **angaben}
        tag = date.fromisoformat(angaben["sitzung"]) if "sitzung" in angaben else h.heute_berlin()
        return [Rohdatei(quell_id=qid, version=1, inhalt=r.buendel(meta, antwort.content), dateiname=self.dateiname(qid), quell_url=d["vo_url"], tag=tag)]

    def abschnitte(self) -> Iterable[str | None]:
        self._nachholen: list[str] = []
        self._letzter_versuch: set[str] = set()
        self._stand_laden()
        for host in SUCHE[:SUCHE_ORTE]:
            if host not in self._nach_host or not (offen := self._offen(host)) and not self._faellig(host):
                continue
            if self._halt(1 if offen else RESERVE_SUCHE):
                return
            yield suche_url(self._nach_host[host])
        monate = r._monate(h.heute_berlin(), self.start)
        anfang = self._zeiger()
        for i in range(len(self.stellen)):
            nr = (anfang + i) % len(self.stellen)
            if self.stellen[nr].host in SUCHE:
                continue  # wird über die Vorlagensuche gelesen (20.12.2026), auch wenn der Ort noch nicht an der Reihe ist
            if self._halt(RESERVE_KALENDER):
                return
            if self._status is not None:
                self._status.fortschritt_setzen(self.kennung, ZEIGER, "zeiger", nr)
            for j, m in monate:
                if self._halt(RESERVE_KALENDER):
                    return
                yield r.monats_url(self.stellen[nr], j, m)

    def _sitzung_lesen(self, s: r.Sitzung) -> bool:
        return not (s.mandant and s.mandant in self._anderswo)

    def seiten(self, abschnitt: str | None, modus: Modus, seit: date | None) -> Iterator[list[h.Eintrag]]:
        try:
            if abschnitt is not None and "/vo0040." in abschnitt:
                yield from self._such_seiten(self._stelle(abschnitt))
            else:
                yield from super().seiten(abschnitt, modus, seit)
        except Exception as fehler:
            self._merken(fehler)
            raise

    def list(self, status, modus, seit=None) -> Iterator[Auftrag]:
        self._halt_grund = None
        for auftrag in super().list(status, modus, seit):
            if self._halt(1 if auftrag.daten.get("suche") else RESERVE_SITZUNG):
                return
            yield auftrag

    def fetch(self, auftrag: Auftrag) -> list[Rohdatei]:
        d = auftrag.daten
        try:
            return self._vorlage_laden(d) if d.get("suche") else super().fetch(auftrag)
        except Exception as fehler:
            self._merken(fehler)
            if d.get("suche") and self._halt_grund is None:  # weder Budget noch Sperre: höchstens SUCHE_VERSUCHE Nächte
                for t in self._stand.get(d["host"], {}).get("offen", ()):
                    if t["kvonr"] == d["kvonr"]:
                        t["versuche"] = t.get("versuche", 0) + 1
                self._stand_sichern()
            raise

    @classmethod
    def parse(cls, rohdaten: bytes, abgerufen_am: datetime, quell_url: str, **kwargs) -> Bekanntmachung:
        return bekanntmachung_aus_datei(rohdaten, abgerufen_am, kwargs.get("veroeffentlicht_am"))
