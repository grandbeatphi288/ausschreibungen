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

Ausbau 15.12.2026 (Welle 15.12., Branch wittich1512):

* Weitere Titel: alle RLP-Blätter von Verbandsgemeinden und verbandsfreien Gemeinden aus der Titelliste der Recherche (13.12.2026), ohne
  die, deren Rats- oder Ortsgemeindetexte schon ein anderer Baustein liest (DB 15.12.2026, siehe Kommentar an ``STELLEN``). Eine
  Stichprobe je Titel war am 15.12. nicht möglich (der vierte Abruf des Tages, ein Einzelseiten-PDF, kam mit HTTP 403; danach kein
  Abruf mehr, ``docs/sperren.md``). Die neuen Titel prüft deshalb der Nachtlauf selbst (``Stelle.probe``): Er liest die neuesten
  ``PROBE_AUSGABEN`` Ausgaben ab ``NEU_AB``; steht danach keine Vergabe des Titels im Bestand, ruft er ihn nicht mehr ab.
* Nachtbudget statt fester Reihe: höchstens ``ABRUFE_JE_LAUF`` Abrufe und geplant ``MB_JE_LAUF`` MB je Lauf; die Titel kommen
  reihum dran (Zeiger im Fortschritt, ``ROTATION``), jede Nacht ab dem ersten Titel, den die Nacht davor nicht mehr geschafft hat.
* Zwei Ausgaben eines Blatts (Altenkirchen/Flammersfeld, Betzdorf/Gebhardshain …) drucken den Teil der Verbandsgemeinde gleich:
  ``Stelle.gruppe``; dieselbe Vergabe (gleicher Satz) wird auch ohne Betrag nur einmal angelegt (``satz_schluessel``).
* Auftraggeber: Namen aus dem Kopf nur, wenn es den Ort in Rheinland-Pfalz gibt (GeoNames, „Ortsgemeinde Ergänzungswahlen“ der
  ersten Nacht); „Der Stadtrat …“ ohne Namen ist die Stadt der Verbandsgemeinde (``Stelle.stadt``); ein Beschluss „des
  Ortsgemeinderates“ ohne erkennbare Ortsgemeinde ist nicht die Verbandsgemeinde (Altenkirchen 47/48: sechs Vergaben von
  Ortsgemeinden standen unter der VG), sondern „Ortsgemeinde in der Verbandsgemeinde …“; Rubriken und Gremien der Verbandsgemeinde
  (Haupt-, Werkausschuss, Verwaltungsrat der Werke, „Verbandsgemeinde … amtliche Mitteilungen“) machen die VG zum Auftraggeber, auch
  wenn weiter vorn eine Ortsgemeinde stand. Der Parser bestimmt den Auftraggeber aus der Seite neu, wenn die Seite selbst einen Kopf
  hat (``reparse`` wirkt auf den Bestand), sonst gilt der beim Abruf bestimmte.

Ausbau 23.12.2026 über Rheinland-Pfalz hinaus (Nutzer über die Recherche-Sitzung: „Wittich-Ausbau übergeben“; Notiz
``kleine-gemeinden-amtsblaetter-2026-12-23.md``): Von 1.774 Kommunen ohne Treffer in der DB verlinken 86 auf ihrer Startseite ein
Wittich-Blatt (BY 41, HE 34, BW 3, SL 3, SN 2, TH 1); die Stichprobe fand Vergaben mit Firma in Waigolshausen (BY) und
Raschau-Markersbach (SN). Die Stellen außerhalb von RLP (``AUSSERHALB``) sind Gemeinden ohne Verbandsgemeinde: Auftraggeber ist die
Gemeinde (``Stelle.name``), ein Kopf „Sitzung des Gemeinderates X“ nennt eine andere Gemeinde des Blatts nur, wenn es X im Bundesland der
Stelle gibt (``ort_bekannt(name, land)``), und heißt dann „Gemeinde X“ (``gemeinde_art``). Alle neuen Titel laufen als Probe
(``Stelle.probe``) wie die RLP-Titel vom 15.12.2026.
"""

from __future__ import annotations

import hashlib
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

# Nachtbudget (15.12.2026): Die Recherche bekam nach rund 150 Abrufen (2,6 GB) in 20 min einmal HTTP 403; die erste Nacht (14.12.2026)
# brauchte für 11 Titel 100 Abrufe und rund 560 MB ohne Sperre. Je Lauf höchstens 60 Abrufe (bei 12 s Abstand mindestens 12 min) und
# geplant 400 MB: Ein Titel wird nur noch begonnen, wenn neben seiner Katalogseite mindestens eine Ausgabe (Katalogseite und PDF, für
# die Planung ``MB_JE_AUSGABE``) in beide Grenzen passt; je Titel so viele Ausgaben, wie hineinpassen. Größere PDFs als geschätzt
# können die MB-Grenze um höchstens ``JE_STELLE_UND_LAUF`` × 10 MB überschreiten.
ABRUFE_JE_LAUF = 60
MB_JE_LAUF = 400
MB_JE_AUSGABE = 12  # Planwert je PDF (Mittel der Mengenprobe 14.12.2026: rund 11 MB, 5–21 MB)
ROTATION = "rotation"  # Fortschrittsschlüssel: Index des nächsten Titels in ``STELLEN`` (Stand ``zeiger``)
# Neue Titel (15.12.2026): ab Ausgabe 43/2026 (Ende Oktober, keine zeitliche Tiefe nachholen, Vorgabe 07.12.2026); nach den ersten
# ``PROBE_AUSGABEN`` gelesenen Ausgaben ohne eine Vergabe im Bestand nicht mehr abgerufen. Vier Ausgaben, weil auch ergiebige Blätter
# in der Hälfte der Ausgaben keine Vergabe haben (Recherche 13.12.2026: Thaleischweiler 2 von 4, Selters 2 von 4, Kelberg 1 von 4).
NEU_AB = (2026, 43)
PROBE_AUSGABEN = 4


@dataclass(frozen=True)
class Stelle:
    obj: int  # Objekt-Nr. des Titels bei Wittich
    name: str  # herausgebende Verbandsgemeinde (Auftraggeber, wenn keine Ortsgemeinde erkennbar ist)
    land: str = "RP"
    # die eine Stadt im Gebiet der Verbandsgemeinde: Auftraggeber bei „Der Stadtrat beschließt …“ ohne Namen (Selters 47/2026)
    stadt: str | None = None
    ab: tuple[int, int] = (JAHR_AB, 1)  # erste Ausgabe (Jahr, Nr.), die gelesen wird
    probe: bool = False  # neu aufgenommen 15.12.2026, ohne Stichprobe: Probe im Nachtlauf (``PROBE_AUSGABEN``)
    gruppe: int | None = None  # zweite Ausgabe desselben Blatts: Objekt-Nr. der ersten (Abgleich derselben Vergabe über beide)

    @property
    def neueste_url(self) -> str:
        return f"{BASIS}/frontend/mvc/catalog/by-name/{self.obj}/newest"

    @property
    def blatt(self) -> int:
        return self.gruppe or self.obj


def _neu(obj: int, name: str, stadt: str | None = None, gruppe: int | None = None) -> Stelle:
    return Stelle(obj, name, stadt=stadt, ab=NEU_AB, probe=True, gruppe=gruppe)


# Auswahl 14.12.2026 (Mengenprobe, siehe Kommentar): RLP-Verbandsgemeinden mit Vergaben in der Recherche (13.12.2026, je 4 Ausgaben)
# bzw. mit Regeltreffern in der neuesten Ausgabe (Probe 14.12.2026). Nicht dabei: Verbandsgemeinden, deren Ratssystem
# ``ratssysteme-oparl`` schon liest (Kirchberg, Enkenbach-Alsenborn, Montabaur, Westerburg, Herxheim, Hunsrück-Mittelrhein).
# Kommentar: Vergaben mit Auftragnehmer laut Recherche (je 4 Ausgaben 2026) bzw. echte Regeltreffer in der Ausgabe 50/2026 (Probe).
# Ohne Treffer in der Probe (je eine Ausgabe): Bad Bergzabern, Edenkoben, Jockgrim, Rodalben, Waldfischbach-Burgalben, Daaden-Herdorf,
# Hachenburg, Rennerod, Dierdorf, Kastellaun, Nahe-Glan; ohne PDF der neuesten Ausgabe (HTTP 500): Bad Marienberg, Wallmerod, Maifeld,
# Vordereifel, Südeifel, Daun, Cochem, Gerolstein. Lingenfeld (2 Treffer) nicht: ``ratssysteme-allris`` liest ihr Ratssystem (DB: 20
# Vergaben). Kelberg und Schweich führen zusätzlich eine Vergabeliste der VG (``kommunal-ionas``, DB 17 bzw. 23): dort stehen
# Aufträge der VG nach § 20 VOB/A, hier die Beschlüsse der Ortsgemeinden – keine Ortsgemeinde der Probe steht als Auftraggeber in der DB.
ALT: tuple[Stelle, ...] = (
    Stelle(171, "Verbandsgemeinde Thaleischweiler-Wallhalben"),  # Recherche 16 in 4 Ausgaben
    Stelle(416, "Verbandsgemeinde Selters (Westerwald)", stadt="Stadt Selters (Westerwald)"),  # Recherche 14 in 4
    Stelle(709, "Verbandsgemeinde Kelberg"),  # Recherche 4 in 4
    Stelle(159, "Verbandsgemeinde Pirmasens-Land"),  # Probe 1 (Obersimten)
    Stelle(184, "Verbandsgemeinde Zweibrücken-Land", stadt="Stadt Hornbach"),  # Probe 1 (Käshofen)
    Stelle(185, "Verbandsgemeinde Landstuhl", stadt="Stadt Landstuhl"),  # Probe 1 (Trippstadt)
    Stelle(401, "Verbandsgemeinde Altenkirchen-Flammersfeld", stadt="Stadt Altenkirchen (Westerwald)"),  # Probe 3 (Ausgabe Altenkirchen)
    Stelle(464, "Verbandsgemeinde Kirner Land", stadt="Stadt Kirn"),  # Probe 1
    Stelle(704, "Verbandsgemeinde Bernkastel-Kues", stadt="Stadt Bernkastel-Kues"),  # Probe 1 (Gornhausen)
    Stelle(705, "Verbandsgemeinde Bitburger Land", stadt="Stadt Kyllburg"),  # Probe 1 (Kita Fließem)
    Stelle(724, "Verbandsgemeinde Schweich an der Römischen Weinstraße", stadt="Stadt Schweich"),  # Probe: Vergabetabelle (Detzem)
)

# Neue Titel 15.12.2026: RLP-Blätter von Verbandsgemeinden und verbandsfreien Gemeinden aus der Titelliste der Recherche (13.12.2026,
# Objekt-Nr. 1–7, 101–190, 401–490, 700–798; Saarland und Hessen nicht). Zuerst die mit Vergaben samt Firma in der Volltextsuche des
# ePapers (Treffer „vergeben“ aus 2023, Abruf 15.12.2026): Rengsdorf-Waldbreitbach (Süwag), Langenlonsheim-Stromberg, Zell (Mosel),
# Prüm, Lauterecken-Wolfstein (Mielke), Leiningerland (Böll). Nicht aufgenommen (DB 15.12.2026, nur lesen): Blätter, deren Rat oder
# Ortsgemeinden ein anderer Baustein schon liest – Hagenbach, Diez, Konz, Bingen (ratssysteme-allris), Lahnstein, Hermeskeil,
# Mayen-Mendig (ratssysteme-sessionnet), Montabaur, Westerburg, Kirchberg, Hunsrück-Mittelrhein (2 Ausgaben), Enkenbach-Alsenborn,
# Herxheim (ratssysteme-oparl), Lingenfeld (ratssysteme-allris), Vordereifel, Winnweiler, Aar-Einrich (2 Ausgaben;
# kommunal-textbloecke mit Ortsgemeinden), Speicher (kommunal-sammelpdf mit Ortsgemeinden), Bodenheim (kommunal-ionas mit
# Ortsgemeinden); ohne Vergabe in vier Ausgaben der Recherche: Ramstein-Miesenbach, Otterbach-Otterberg, „meinOrt Trier“; zwei
# Körperschaften ohne Vorrang (Bad Breisig/Sinzig) oder Herausgeber unklar („Heimat-Echo“ 448, „Talpost“ 790); Mülheim-Kärlich
# (Stadt in der VG Weißenthurm, deren Blatt angebunden ist); Kreisnachrichten. Vergabelisten der VG selbst (kommunal-ionas,
# -typo3, -wordpress, -sonstige, -sammelpdf ohne Ortsgemeinden) schließen nicht aus: dort stehen Aufträge der VG nach § 20 VOB/A,
# hier die Beschlüsse der Ortsgemeinden (wie Kelberg und Schweich am 14.12.).
NEU_BELEGT: tuple[Stelle, ...] = (
    _neu(426, "Verbandsgemeinde Rengsdorf-Waldbreitbach"),
    _neu(466, "Verbandsgemeinde Langenlonsheim-Stromberg", "Stadt Stromberg"),  # Ausgabe Langenlonsheim
    _neu(469, "Verbandsgemeinde Langenlonsheim-Stromberg", "Stadt Stromberg", gruppe=466),  # Ausgabe Stromberg
    _neu(717, "Verbandsgemeinde Zell (Mosel)", "Stadt Zell (Mosel)"),
    _neu(710, "Verbandsgemeinde Prüm", "Stadt Prüm"),
    _neu(784, "Verbandsgemeinde Lauterecken-Wolfstein"),
    _neu(767, "Verbandsgemeinde Leiningerland"),
)
NEU_REST: tuple[Stelle, ...] = (
    # Westerwald, Sieg, Rhein-Lahn, Mayen-Koblenz, Hunsrück, Nahe
    _neu(402, "Verbandsgemeinde Betzdorf-Gebhardshain", "Stadt Betzdorf"),  # Ausgabe Betzdorf
    _neu(405, "Verbandsgemeinde Betzdorf-Gebhardshain", "Stadt Betzdorf", gruppe=402),  # Ausgabe Gebhardshain
    _neu(404, "Verbandsgemeinde Altenkirchen-Flammersfeld", "Stadt Altenkirchen (Westerwald)", gruppe=401),  # Ausgabe Flammersfeld
    _neu(406, "Verbandsgemeinde Hamm (Sieg)"),
    _neu(408, "Verbandsgemeinde Kirchen (Sieg)", "Stadt Kirchen (Sieg)"),
    _neu(409, "Verbandsgemeinde Wissen", "Stadt Wissen"),
    _neu(410, "Verbandsgemeinde Bad Marienberg (Westerwald)", "Stadt Bad Marienberg (Westerwald)"),
    _neu(412, "Verbandsgemeinde Höhr-Grenzhausen", "Stadt Höhr-Grenzhausen"),
    _neu(414, "Verbandsgemeinde Ransbach-Baumbach", "Stadt Ransbach-Baumbach"),
    _neu(417, "Verbandsgemeinde Wallmerod"),
    _neu(419, "Verbandsgemeinde Wirges", "Stadt Wirges"),
    _neu(420, "Verbandsgemeinde Asbach"),
    _neu(421, "Verbandsgemeinde Bad Hönningen", "Stadt Bad Hönningen"),
    _neu(423, "Verbandsgemeinde Linz am Rhein", "Stadt Linz am Rhein"),
    _neu(425, "Verbandsgemeinde Puderbach"),
    _neu(427, "Verbandsgemeinde Unkel", "Stadt Unkel"),
    _neu(429, "Verbandsgemeinde Bad Ems-Nassau"),  # Ausgabe Bad Ems
    _neu(435, "Verbandsgemeinde Bad Ems-Nassau", gruppe=429),  # Ausgabe Nassau
    _neu(430, "Verbandsgemeinde Loreley"),
    _neu(437, "Verbandsgemeinde Loreley", gruppe=430),  # zweite Ausgabe
    _neu(436, "Verbandsgemeinde Nastätten", "Stadt Nastätten"),
    _neu(438, "Verbandsgemeinde Pellenz"),
    _neu(442, "Verbandsgemeinde Maifeld", "Stadt Münstermaifeld"),
    _neu(447, "Verbandsgemeinde Rhein-Mosel"),
    _neu(449, "Verbandsgemeinde Weißenthurm"),
    _neu(455, "Verbandsgemeinde Simmern-Rheinböllen"),  # Ausgabe Rheinböllen
    _neu(457, "Verbandsgemeinde Simmern-Rheinböllen", gruppe=455),  # Ausgabe Simmern
    _neu(460, "Verbandsgemeinde Bad Kreuznach"),
    _neu(468, "Verbandsgemeinde Rüdesheim"),
    # Eifel, Mosel, Hunsrück, Birkenfeld
    _neu(3, "Verbandsgemeinde Brohltal"),
    _neu(4, "Verbandsgemeinde Altenahr"),
    _neu(5, "Verbandsgemeinde Adenau", "Stadt Adenau"),
    _neu(702, "Verbandsgemeinde Traben-Trarbach", "Stadt Traben-Trarbach"),
    _neu(708, "Verbandsgemeinde Südeifel", "Stadt Neuerburg"),
    _neu(713, "Verbandsgemeinde Arzfeld"),
    _neu(714, "Verbandsgemeinde Daun", "Stadt Daun"),
    _neu(715, "Verbandsgemeinde Ruwer"),
    _neu(716, "Verbandsgemeinde Cochem", "Stadt Cochem"),
    _neu(720, "Verbandsgemeinde Gerolstein"),
    _neu(722, "Verbandsgemeinde Thalfang am Erbeskopf"),
    _neu(725, "Verbandsgemeinde Wittlich-Land", "Stadt Manderscheid"),
    _neu(727, "Verbandsgemeinde Ulmen", "Stadt Ulmen"),
    _neu(729, "Verbandsgemeinde Kaisersesch", "Stadt Kaisersesch"),
    _neu(731, "Verbandsgemeinde Trier-Land"),
    _neu(733, "Verbandsgemeinde Saarburg-Kell", "Stadt Saarburg"),
    _neu(744, "Verbandsgemeinde Baumholder", "Stadt Baumholder"),
    _neu(745, "Verbandsgemeinde Birkenfeld", "Stadt Birkenfeld"),
    _neu(747, "Verbandsgemeinde Herrstein-Rhaunen"),
    # Rheinhessen, Pfalz
    _neu(751, "Verbandsgemeinde Gau-Algesheim", "Stadt Gau-Algesheim"),
    _neu(753, "Verbandsgemeinde Rhein-Selz"),
    _neu(754, "Verbandsgemeinde Sprendlingen-Gensingen"),
    _neu(755, "Verbandsgemeinde Eich"),
    _neu(756, "Verbandsgemeinde Rhein-Nahe"),
    _neu(757, "Verbandsgemeinde Wöllstein"),
    _neu(758, "Verbandsgemeinde Wonnegau", "Stadt Osthofen"),
    _neu(774, "Verbandsgemeinde Bruchmühlbach-Miesau"),
    _neu(782, "Verbandsgemeinde Göllheim"),
    _neu(783, "Verbandsgemeinde Eisenberg (Pfalz)", "Stadt Eisenberg (Pfalz)"),
    _neu(798, "Verbandsgemeinde Weilerbach"),
    _neu(104, "Verbandsgemeinde Bellheim"),
    _neu(132, "Verbandsgemeinde Kandel", "Stadt Kandel"),
    _neu(136, "Verbandsgemeinde Landau-Land"),
    _neu(142, "Verbandsgemeinde Maikammer"),
    _neu(155, "Verbandsgemeinde Offenbach an der Queich"),
    _neu(164, "Verbandsgemeinde Rülzheim"),
    _neu(190, "Verbandsgemeinde Hauenstein"),
    # verbandsfreie Städte und Gemeinden
    _neu(1, "Stadt Bad Neuenahr-Ahrweiler", "Stadt Bad Neuenahr-Ahrweiler"),
    _neu(2, "Gemeinde Grafschaft"),
    _neu(6, "Stadt Remagen", "Stadt Remagen"),
    _neu(119, "Stadt Germersheim", "Stadt Germersheim"),
    _neu(137, "Stadt Landau in der Pfalz", "Stadt Landau in der Pfalz"),
    _neu(183, "Stadt Wörth am Rhein", "Stadt Wörth am Rhein"),
    _neu(187, "Stadt Ingelheim am Rhein", "Stadt Ingelheim am Rhein"),
    _neu(439, "Stadt Andernach", "Stadt Andernach"),
    _neu(440, "Stadt Bendorf", "Stadt Bendorf"),
    _neu(490, "Stadt Boppard", "Stadt Boppard"),
    _neu(700, "Stadt Idar-Oberstein", "Stadt Idar-Oberstein"),
    _neu(701, "Stadt Wittlich", "Stadt Wittlich"),
    _neu(723, "Gemeinde Morbach"),
    _neu(742, "Stadt Bitburg", "Stadt Bitburg"),
    _neu(761, "Stadt Grünstadt", "Stadt Grünstadt"),
    _neu(766, "Gemeinde Limburgerhof"),
    _neu(769, "Stadt Bad Dürkheim", "Stadt Bad Dürkheim"),
    # zuletzt: in der neuesten Ausgabe (Mengenprobe 14.12.2026) ohne Vergabe
    _neu(101, "Verbandsgemeinde Bad Bergzabern", "Stadt Bad Bergzabern"),
    _neu(113, "Verbandsgemeinde Edenkoben", "Stadt Edenkoben"),
    _neu(130, "Verbandsgemeinde Jockgrim"),
    _neu(163, "Verbandsgemeinde Rodalben", "Stadt Rodalben"),
    _neu(177, "Verbandsgemeinde Waldfischbach-Burgalben"),
    _neu(403, "Verbandsgemeinde Daaden-Herdorf", "Stadt Herdorf"),
    _neu(411, "Verbandsgemeinde Hachenburg", "Stadt Hachenburg"),
    _neu(415, "Verbandsgemeinde Rennerod", "Stadt Rennerod"),
    _neu(422, "Verbandsgemeinde Dierdorf", "Stadt Dierdorf"),
    _neu(453, "Verbandsgemeinde Kastellaun", "Stadt Kastellaun"),
    _neu(463, "Verbandsgemeinde Nahe-Glan"),
)


def _aussen(obj: int, name: str, land: str, neueste_nr: int, stadt: bool = False) -> Stelle:
    """Stelle außerhalb von RLP (23.12.2026): Probe wie ``_neu``, Start Ende Oktober auch bei Blättern, die nur alle zwei Wochen oder
    monatlich erscheinen (neueste Nr. 25/26 bzw. 12 am 23.12.2026 – ``NEU_AB`` mit Nr. 43 läse dort nichts)."""
    return Stelle(obj, name, land=land, stadt=name if stadt else None, ab=(JAHR_AB, max(1, round(neueste_nr * NEU_AB[1] / 52))), probe=True)


# Ausbau 23.12.2026: Kommunen ohne Treffer in der DB, deren Startseite ein Wittich-Blatt verlinkt (Recherche 23.12.2026,
# ``wittich-kandidaten-2026-12-23.tsv``); Objekt-Nr. aus dem Link, je Titel die Katalogseite „newest“ geprüft (23.12.2026, alle 200).
# Kommentar: neueste Ausgabe am 23.12.2026. Nicht dabei: Waldbrunn (1204, letzte Ausgabe 14/2025), Kirchheim (11040, Zeitschrift),
# Ramstein-Miesenbach (186, 15.12.2026 ohne Vergabe in vier Ausgaben) und die rund 40 Kommunen, deren Link keine Objekt-Nr. nennt.
AUSSERHALB: tuple[Stelle, ...] = (
    # Stichprobe mit Vergabe samt Firma
    _aussen(2135, "Gemeinde Waigolshausen", "BY", 12),  # 12/2026: Markierungsarbeiten an Fahrmark GmbH
    _aussen(2941, "Gemeinde Raschau-Markersbach", "SN", 12),  # 12/2026: Feuerwehrspinde an BOAH GmbH
    # Bayern
    _aussen(2115, "Verwaltungsgemeinschaft Welden", "BY", 51),  # „Aus dem Holzwinkel“, VG Welden und Gemeinde Adelsried
    _aussen(2034, "Gemeinde Gablingen", "BY", 51),
    _aussen(2075, "Gemeinde Nußdorf", "BY", 26),
    _aussen(2093, "Gemeinde Schleching", "BY", 25),
    _aussen(2147, "Stadt Zeil am Main", "BY", 26, stadt=True),
    _aussen(2142, "Gemeinde Üchtelhausen", "BY", 25),
    # Hessen
    _aussen(1002, "Gemeinde Alheim", "HE", 25),
    _aussen(1007, "Gemeinde Bad Salzschlirf", "HE", 52),
    _aussen(1009, "Gemeinde Beselich", "HE", 52),
    _aussen(2190, "Gemeinde Brombachtal", "HE", 51),
    _aussen(1315, "Gemeinde Calden", "HE", 26),
    _aussen(1026, "Gemeinde Dietzhölztal", "HE", 52),
    _aussen(1028, "Gemeinde Driedorf", "HE", 52),
    _aussen(1034, "Gemeinde Ebersburg", "HE", 51),
    _aussen(1039, "Gemeinde Eichenzell", "HE", 52),
    _aussen(1326, "Gemeinde Frielendorf", "HE", 51),
    _aussen(1334, "Gemeinde Gilserberg", "HE", 51),  # Stichprobe 51/2026 ohne Vergabe
    _aussen(1066, "Gemeinde Greifenstein", "HE", 52),
    _aussen(473, "Gemeinde Heidenrod", "HE", 51),
    _aussen(2051, "Stadt Hirschhorn (Neckar)", "HE", 51, stadt=True),
    _aussen(1076, "Gemeinde Hofbieber", "HE", 51),
    _aussen(1090, "Gemeinde Kalbach", "HE", 52),
    _aussen(1100, "Gemeinde Langgöns", "HE", 50),
    _aussen(1360, "Gemeinde Lohfelden", "HE", 51),
    _aussen(1110, "Gemeinde Löhnberg", "HE", 52),
    _aussen(1114, "Gemeinde Mengerskirchen", "HE", 52),
    _aussen(1122, "Gemeinde Neuenstein", "HE", 52),
    _aussen(1137, "Gemeinde Ober-Mörlen", "HE", 52),  # Stichprobe 52/2026 ohne Vergabe
    _aussen(41136, "Gemeinde Oberaula", "HE", 1),
    _aussen(41145, "Gemeinde Poppenhausen (Wasserkuppe)", "HE", 1),  # Stichprobe 1/2026 ohne Vergabe
    _aussen(1153, "Stadt Rosbach vor der Höhe", "HE", 52, stadt=True),
    _aussen(1392, "Gemeinde Vöhl", "HE", 51),
    _aussen(1394, "Gemeinde Wabern", "HE", 51),
    _aussen(1206, "Gemeinde Weilmünster", "HE", 52),
    _aussen(1207, "Gemeinde Weimar (Lahn)", "HE", 52),
    _aussen(1398, "Stadt Zierenberg", "HE", 49, stadt=True),
    # 24.12.2026 (Recherche-Sitzung, Archive der 43 Gemeinden; Katalogseite „newest“ am 24.12.2026 geprüft)
    _aussen(2177, "Gemeinde Fränkisch-Crumbach", "HE", 51),
    # Saarland, Thüringen
    _aussen(129, "Gemeinde Illingen", "SL", 51),
    _aussen(154, "Gemeinde Oberthal", "SL", 51),  # Stichprobe 51/2026 ohne Vergabe
    _aussen(161, "Gemeinde Rehlingen-Siersburg", "SL", 51),
    _aussen(1800, "Gemeinde Unterbreizbach", "TH", 25),  # „Vorderrhönkurier“
    _aussen(1652, "Stadt Friedrichroda", "TH", 12, stadt=True),  # „Reinhardsbrunner Echo“, monatlich (24.12.2026)
)
# Reihenfolge der Rotation: die neuen mit Befund, die alten, die übrigen neuen, zuletzt die außerhalb von RLP
STELLEN: tuple[Stelle, ...] = NEU_BELEGT + ALT + NEU_REST + AUSSERHALB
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
    ab_jahr, ab_nr = stelle.ab
    aus = [ausgabe_name(stelle.obj, n, jahr) for n in range(nr, 0, -1)] if jahr >= ab_jahr else []
    for j in range(jahr - 1, ab_jahr - 1, -1):
        aus += [ausgabe_name(stelle.obj, n, j) for n in range(NR_HOECHSTENS, 0, -1)]
    return [a for a in aus if (int(a.rsplit("_", 1)[1]), int(a.split("_")[1])) >= (ab_jahr, ab_nr)]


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
    rf"(?P<n2>{_ORT})"
    # Befund 16.12.2026 (Zell (Mosel) 48/2026, S. 19, 180284): „Der Gemeinderat der Ortsgemeinde Neef beschließt …“ in den Punkten vor
    # der Vergabe („Der Gemeinderat beschließt …, den Auftrag zur Errichtung einer Stützmauer an …“) – Auftraggeber blieb „Ortsgemeinde
    # in der Verbandsgemeinde Zell (Mosel)“
    rf"|[Dd]er\s+Gemeinderat\s+der\s+Orts?gemeinde\s+(?P<n3>{_ORT})")
# Gremien der Verbandsgemeinde selbst, nur als Sitzungskopf bzw. beschließend („die Entscheidung des Verbandsgemeinderates wird
# abgewartet“ im Bericht einer Ortsgemeinde ist keiner, Thaleischweiler 30/2026)
VG_KOPF = re.compile(r"Sitzung\s+des\s+Verbandsgemeinderate?s\b|(?:Der|Die)\s+Verbandsgemeinderat\s+(?:hat|hält|beschlo|beschlie|fasste|vergab)|"
                     r"(?:beschlie(?:ß|ss)t|beschloss|vergab|vergibt)\s+der\s+Verbandsgemeinderat\b|"  # Schweich 49/2026: „Vorbehaltlich … beschließt der Verbandsgemeinderat …“
                     r"Sitzung(?:en)?\s+des\s+[\w\-, ]{0,60}?[Aa]usschusses\s+der\s+Verbandsgemeinde|"
                     # Rubriken und Gremien der VG (15.12.2026): „Verbandsgemeinde Sonstige amtliche Mitteilungen“ (Landstuhl 49/2026),
                     # „Amtliche Bekanntmachungen der Verbandsgemeinde“, „Ermächtigungsbeschluss des Werkausschusses“ (Bernkastel-Kues
                     # 48/2026, Werke der VG), „Sitzung des Verwaltungsrates der Verbandsgemeindewerke“ (Schweich 47/2026)
                     r"\bVerbandsgemeinde(?:\s+[A-ZÄÖÜ][\w\-]+(?:\s\([^)]{1,25}\))?)?\s+(?:Sonstige\s+)?[Aa]mtliche\s+(?:Bekanntmachungen|Mitteilungen)\b|"
                     r"\b[Aa]mtliche\s+Bekanntmachungen\s+der\s+Verbandsgemeinde\b|"
                     r"\bWerkausschuss(?:es)?\b|Verwaltungsrate?s?\s+der\s+Verbandsgemeindewerke\b")
_KEIN_NAME = re.compile(r"(?i)^(?:der|die|das|dem|den|vom|am|im|in|und|für|zur|zum|ortsgemeinde|gemeinde|stadt|sitzung|öffentliche|"
                        r"nichtöffentliche|ergebnisse|beschluss|beschlüsse|top|herr|frau|ortsbürgermeister\w*|bürgermeister\w*|einstimmig|"
                        r"mehrheitlich|hat|haben|tagte|stimmte|beschloss|beschließt|nahm|lehnte|sah|vergab|beauftragte|außerdem|zudem)$")


# Kopf ohne Namen in der Rubrik einer Ortsgemeinde (Altenkirchen 50/2026: „Für die Ortsgemeinde Volkerzen … ■Bericht über die
# Ortsgemeinderatssitzung vom 25. September 2026 … Der Ortsgemeinderat vergab den Auftrag …“): die Ortsgemeinde, die kurz davor
# genannt ist
# (15.12.2026: auch „■Der Ortsgemeinderat tagte am 12. August 2026“, Altenkirchen 47/2026)
KOPF_OHNE_NAME = re.compile(r"(?:Bericht\s+über\s+die|Aus\s+der)\s+(?:Sitzung\s+des\s+Ortsgemeinderate?s?|Ortsgemeinderatssitzung)\b|"
                            r"\bDer\s+Ortsgemeinderat\s+tagte\b")
# (16.12.2026: auch „Ortgemeinde“, so gedruckt – Altenkirchen 47/2026, S. 25: „… Gemeindewald der Ortgemeinde Willroth …“ in der
# Tagesordnung vor „■Aus der Ortsgemeinderatssitzung vom 13. August 2026“)
NENNUNG = re.compile(rf"\bOrts?gemeinde\s+(?P<n>{_ORT})")
NENNUNG_VOR = 1200
# „Der Stadtrat beschließt …“, „Sitzung des Stadtrates am …“ ohne Namen (Selters 47/2026): die Stadt der Verbandsgemeinde
# (``Stelle.stadt``), sonst die zuletzt genannte „Stadt X“
STADTRAT_OHNE_NAME = re.compile(r"\bDer\s+Stadtrat\s+(?:beschlie|beschloss|hat\b|nimmt|nahm|stimmt|vergab|vergibt|fasst|bestätigt|befasst)|"
                                r"\bSitzung\s+des\s+Stadtrate?s\b(?!\s+(?:der\s+Stadt\s+)?[A-ZÄÖÜ])")
STADT_NENNUNG = re.compile(rf"\bStadt\s+(?P<n>{_ORT})")
STADT_VOR = 3000
# Beschluss eines Ortsgemeinderates (bzw. Eilentscheidung des Ortsbürgermeisters) ohne erkennbaren Namen: nicht die Verbandsgemeinde
OG_SATZ = re.compile(r"\bOrtsgemeinderate?s?\b|\bOrtsbürgermeister(?:in)?\b|\bGemeinderate?s?\b")
STADT_SATZ = re.compile(r"\bStadtrate?s?\b|\bStadtbürgermeister(?:in)?\b")
VG_SATZ = re.compile(r"Verbandsgemeinde")

# Ortsnamen des Bundeslands der Stelle (GeoNames, ``ausschreibungen.geo``): Ein Name aus dem Kopf zählt nur, wenn es den Ort gibt (erste
# Nacht 14.12.2026: „Ortsgemeinde Ergänzungswahlen“). Ohne Ortsliste keine Prüfung. Bis 23.12.2026 nur Rheinland-Pfalz.
_ORTE: dict[str, frozenset[str]] = {}


def _orte(land: str = "RP") -> frozenset[str]:
    if land not in _ORTE:
        from ausschreibungen import geo
        namen: set[str] = set()
        try:
            with open(geo.STANDARD_PFAD, encoding="utf-8") as datei:
                for zeile in datei:
                    teile = zeile.split("\t")
                    if len(teile) > 4 and teile[4] == land:
                        namen.add(teile[2])
        except OSError:
            pass
        _ORTE[land] = frozenset(namen)
    return _ORTE[land]


def ort_bekannt(name: str, land: str = "RP") -> bool:
    """Ort im Bundesland (Standard Rheinland-Pfalz): genau, ohne Zusatz in Klammern („Weingarten (Pfalz)“) oder als Anfang („Berod“ →
    „Berod bei Hachenburg“)."""
    orte = _orte(land)
    if not orte:
        return True
    basis = re.sub(r"\s*\([^)]*\)\s*$", "", name).strip()
    return name in orte or basis in orte or any(o.startswith(basis + " ") for o in orte)


def gemeinde_art(land: str) -> str:
    """Körperschaft eines (Orts-)Gemeinderats: „Ortsgemeinde“ in Rheinland-Pfalz (Verbandsgemeinden), sonst „Gemeinde“ (23.12.2026)."""
    return "Ortsgemeinde" if land == "RP" else "Gemeinde"


def _kopf_name(m: re.Match, land: str = "RP") -> tuple[str, str] | None:
    name = (m.group("n") or m.group("n2") or m.group("n3") or "").strip(" ,.-")
    if not name or _KEIN_NAME.match(name.split()[0]) or not ort_bekannt(name, land):
        return None
    return ("Stadt" if (m.group("st") or m.group("st2")) else gemeinde_art(land)), name


def ohne_ortsgemeinde(stelle: Stelle) -> str:
    """Auftraggeber, wenn ein Ortsgemeinderat beschließt, dessen Ortsgemeinde nicht erkennbar ist (nichts raten)."""
    return f"Ortsgemeinde in der {stelle.name}"


def auftraggeber(stelle: Stelle, vorher: str, satz: str = "") -> str:
    """Die Körperschaft der letzten Sitzung vor der Vergabe (``vorher``: Text der Seite davor und der Seite bis zum Satz): Ortsgemeinde
    oder Stadt aus dem Kopf, die Verbandsgemeinde bei ihren eigenen Gremien und Rubriken; ohne erkennbaren Kopf die herausgebende
    Stelle – außer der Beschluss (``satz``) ist der eines Ortsgemeinderates (``ohne_ortsgemeinde``)."""
    return auftraggeber_bestimmt(stelle, vorher, satz)[0]


def auftraggeber_bestimmt(stelle: Stelle, vorher: str, satz: str = "") -> tuple[str, bool]:
    """(Auftraggeber, aus einem Kopf oder einer Rubrik in ``vorher`` bestimmt); False: Rückfall ohne Kopf."""
    letzte: tuple[int, str] | None = None
    land = stelle.land
    for m in KOPF.finditer(vorher):
        if (k := _kopf_name(m, land)) is not None:
            letzte = (m.start(), f"{k[0]} {k[1]}")
    for m in KOPF_OHNE_NAME.finditer(vorher):
        if letzte is not None and letzte[0] > m.start():
            continue
        nennungen = [g for g in NENNUNG.finditer(vorher, max(0, m.start() - NENNUNG_VOR), m.start())
                     if not _KEIN_NAME.match(g.group("n")) and ort_bekannt(g.group("n"), land)]
        if nennungen:
            letzte = (m.start(), f"{gemeinde_art(land)} {nennungen[-1].group('n')}")
    for m in STADTRAT_OHNE_NAME.finditer(vorher):
        if letzte is not None and letzte[0] > m.start():
            continue
        staedte = [g.group("n") for g in STADT_NENNUNG.finditer(vorher, max(0, m.start() - STADT_VOR), m.start())
                   if not _KEIN_NAME.match(g.group("n")) and ort_bekannt(g.group("n"), land)]
        if stelle.stadt:
            letzte = (m.start(), stelle.stadt)
        elif staedte:
            letzte = (m.start(), f"Stadt {staedte[-1]}")
    vg = [m.start() for m in VG_KOPF.finditer(vorher)]
    # Befund 17.12.2026 (Prüm 49/2026, S. 12, 180287 Hansen Bau): im Bericht „Ergebnisse aus der Sitzung des Ortsgemeinderates
    # Kleinlangenfeld“ zitiert TOP 1 „Der Verbandsgemeinderat hat in seiner Sitzung am 22.09.2026 … beschlossen“; danach „Der
    # Ortsgemeinderat stimmt … zu“ und „Der Ortsgemeinderat beschloss die Auftragserteilung an die Fa. Hansen Bau“ – Auftraggeber wurde die
    # Verbandsgemeinde. Beschließt nach der Nennung des Verbandsgemeinderates wieder der Ortsgemeinderat, gilt der Kopf davor
    if vg and letzte is not None and max(vg) > letzte[0] and OG_BESCHLIESST.search(vorher, max(vg)):
        vg = []
    if vg and (letzte is None or max(vg) > letzte[0]):
        return stelle.name, True
    if letzte is not None:
        return letzte[1], True
    return rueckfall(stelle, satz, umfeld=vorher[-UMFELD:]), False


UMFELD = 1500  # Zeichen vor dem Satz, in denen „Ortsgemeinderat“ den Bericht einer Ortsgemeinde anzeigt
OG_UMFELD = re.compile(r"\bDer\s+Ortsgemeinderat\s+(?:beschlo|beschlie|hat\b|vergab|stimmte|nahm|befasste|bestätigte|tagte)|"
                       r"\bOrtsgemeinderatssitzung\b")


# Befund 16.12.2026 (10 Vergaben mit „Ortsgemeinde in der Verbandsgemeinde …“): Der Bericht nennt seine Ortsgemeinde oft erst im Text
# („■Aus der Sitzung des Ortsgemeinderats vom 12. August 2026 Zentrales Thema … war die Neufassung der … Ausbaubeitragssatzung der
# Ortsgemeinde Walterschen“, Altenkirchen 48/2026 S. 36; „Die Ortsgemeinde Oberhonnefeld-Gierend möchte an der Burschenhütte …“,
# Rengsdorf-Waldbreitbach 50/2026 S. 20). Gilt nur, wenn im Umfeld vor dem Satz – ab dem letzten Artikelzeichen „■“ – und im Satz genau
# eine Ortsgemeinde genannt ist (bekannter Ort in RP); sonst bleibt ``ohne_ortsgemeinde`` (nichts raten).
ARTIKEL = "■"
OG_BESCHLIESST = re.compile(r"\bDer\s+Ortsgemeinderat\s+(?:beschlie|beschlo|stimmt|vergab|vergibt|hat\s+(?:einstimmig\s+)?beschlossen)")

# Befund 17.12.2026 (11 Vergaben blieben „Ortsgemeinde in der Verbandsgemeinde …“): Steht der Satz am Anfang der Seite, setzt er einen
# Bericht der Seite davor fort; die Ortsgemeinde steht dann erst danach im selben Bericht – genannt („… kann die Ortsgemeinde Riedelberg
# insgesamt 3.000,00 Euro …“, Zweibrücken-Land 45/2026 S. 16, 184214/184217) oder als Unterschrift unter dem Bericht („Obernheim-
# Kirchenarnbach, 21.10.2026 Katharina Bäcker, Ortsbürgermeisterin“, Thaleischweiler-Wallhalben 45/2026 S. 12, 184206–184209). Gelesen
# wird der Text nach dem Satz bis zum nächsten Artikelzeichen, Sitzungskopf oder bis zur Unterschrift; zusammen mit dem Umfeld davor muss
# es genau eine Ortsgemeinde sein
UNTERSCHRIFT = re.compile(rf"(?P<n>{_ORT}),\s*(?:den\s+)?\d{{1,2}}\.\s?\d{{1,2}}\.\s?\d{{4}}\s+(?:[A-ZÄÖÜ][\wäöüß.\-]*\s+){{1,3}}?"
                          r"[A-ZÄÖÜ][\wäöüß\-]+,?\s+Ortsbürgermeister(?:in)?\b")
NACHHER = 3000


def _bis_zum_naechsten_bericht(nachher: str) -> tuple[str, str | None]:
    """(Text nach dem Satz bis zum nächsten Artikel bzw. Bericht, Ort der Unterschrift darin)."""
    t = (nachher or "")[:NACHHER].split(ARTIKEL, 1)[0]
    ende = min([m.start() for muster in (KOPF, KOPF_OHNE_NAME, VG_KOPF) if (m := muster.search(t))] or [len(t)])
    t = t[:ende]
    if (u := UNTERSCHRIFT.search(t)) is not None:
        return t[:u.start()], u.group("n")
    return t, None


def ortsgemeinde_im_umfeld(umfeld: str, satz: str = "", nachher: str = "", land: str = "RP") -> str | None:
    """Die einzige im Artikel vor dem Satz, im Satz und im selben Bericht danach (``nachher``, siehe oben) genannte Ortsgemeinde; None bei
    keiner oder mehreren."""
    danach, unterschrift = _bis_zum_naechsten_bericht(nachher)
    bereich = (umfeld or "").rsplit(ARTIKEL, 1)[-1] + " " + (satz or "") + " " + danach
    namen = {g.group("n").strip(" ,.-") for g in NENNUNG.finditer(bereich)}
    if unterschrift:
        namen.add(unterschrift.strip(" ,.-"))
    namen = {n for n in namen if n and not _KEIN_NAME.match(n.split()[0]) and ort_bekannt(n, land)}
    return next(iter(namen)) if len(namen) == 1 else None


def rueckfall(stelle: Stelle, satz: str, beim_abruf: str | None = None, umfeld: str = "", nachher: str = "") -> str:
    """Auftraggeber ohne Kopf auf der Seite: der beim Abruf bestimmte (Kopf auf der Seite davor), wenn er ein bekannter Ort ist; sonst die
    herausgebende Stelle – beschließt laut Satz (oder dem Bericht davor, ``umfeld``) aber ein Ortsgemeinderat und nennt der Satz keine
    Verbandsgemeinde, ``ohne_ortsgemeinde`` (Altenkirchen 47/2026: „Der Ortsgemeinderat beschloss … Weiteres Thema war die Erneuerung
    der Streugutbehälter der Ortsgemeinde … Ein Angebot der Firma Chaco GmbH … wurde … beauftragt“)."""
    if beim_abruf and beim_abruf != stelle.name:
        art, _, name = beim_abruf.partition(" ")
        if art == "Ortsgemeinde" and name.startswith("in der ") and (og := ortsgemeinde_im_umfeld(umfeld, satz, nachher, stelle.land)):
            return f"Ortsgemeinde {og}"
        if art not in ("Ortsgemeinde", "Gemeinde", "Stadt") or name.startswith("in der ") or (name and ort_bekannt(name, stelle.land)):
            return beim_abruf  # beim Abruf mit der Seite davor bestimmt (mehr Umfeld als die eine Seite der Rohdatei)
    if stelle.name.startswith("Verbandsgemeinde ") and not VG_SATZ.search(satz or ""):
        if OG_SATZ.search(satz or "") or OG_UMFELD.search(umfeld or ""):
            og = ortsgemeinde_im_umfeld(umfeld, satz, nachher, stelle.land)
            return f"Ortsgemeinde {og}" if og else ohne_ortsgemeinde(stelle)
        if STADT_SATZ.search(satz or ""):
            return stelle.stadt or f"Stadt in der {stelle.name}"
    return stelle.name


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


# Beilage des Landkreises im Heft (15.12.2026, Bitburger Land 50/2026, S. 46–50: „KreisNachrichten Bitburg-Prüm I Ausgabe 50/2026“):
# Beschlüsse des Kreises, in jedem Blatt des Kreises gleich gedruckt – nicht als Vergabe der Verbands- oder Ortsgemeinde lesen
BEILAGE = re.compile(r"(?i)\W*kreis\s*nachrichten\b[^\n]{0,60}\bausgabe\s+\d{1,2}\s*/\s*20\d\d")


def treffer(seiten: list[str]) -> list[ka.Treffer]:
    """Regeln V3 wie ``kommunal_amtsblatt.treffer`` (zwei Durchgänge), mit Satzgrenzen vor Tagesordnungspunkten und weiterem
    Beschlusskontext (``_treffer``)."""
    aus: list[ka.Treffer] = []
    for nr, roh in enumerate(seiten, start=1):
        if BEILAGE.match(roh[:200]):
            continue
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


# --- Titel ohne Gegenstand (Befund 16.12.2026: 38 von 70 Vergaben hießen nur „Vergabe an <Firma>“) --------------------------------
#
# Der Gegenstand steht oft nicht im Beschlusssatz, sondern davor im selben Artikel: als Thema („Erster Beratungsgegenstand war die
# Anschaffung neuer Möbel für das Dorfgemeinschaftshaus …“, „Weiteres Thema war die Erneuerung der Streugutbehälter …“, Altenkirchen
# 47/2026), als Vergabe-Satz („Ebenfalls im Zusammenhang … stand die Vergabe für zwei Kühlräume inklusive Kältetechnik.“), als
# „Bei der Gehwegsanierung in der Wiedtalstraße ging es um …“ (Altenkirchen 48/2026) oder als Kopf des Tagesordnungspunkts („TOP 2:
# Auftragsvergabe Reparatur Asphaltdecke Bachgasse Beschlussfassung: …“, Langenlonsheim-Stromberg 50/2026; „TOP 3: Vergabe PV-Anlage an
# der Gemeindehalle (FIF) Für die Errichtung …“, Prüm 47/2026). Genommen wird der nächste vor dem Namen, höchstens ``ABSATZ_VOR`` Zeichen
# davor, nicht über ein Artikelzeichen „■“ und nicht über einen Satz mit einer anderen Vergabe („… vergab …“, „… beauftragt“) hinweg.
# Dahinter im Satz: „… wurde die Firma Barten GmbH … mit Ausbesserungsarbeiten … beauftragt“ (Altenkirchen 50/2026).
ABSATZ_VOR = 900
_SATZANFANG = r"(?:Für|Die|Der|Das|Den|Dem|Es|Im|In|Nach|Mit|Zur|Zum|Am|Auf|Aufgrund|Wegen|Da|Nachdem|Bei|Beim|Ein|Eine|Zu|Von|Vom|Seit|Um)\s"
TOP_KOPF = re.compile(r"\bTOP\s*\d{1,2}(?:\.\d{1,2})*\.?\s*:?\s+(?P<g>[^.:;]{6,160}?)"
                      r"(?=\s+(?:Beschlussfassung|Beschlussvorschlag|Beschluss|Sachverhalt|Folgender|TOP\s*\d)\b|\s+" + _SATZANFANG + r"|\s*[.:;]|$)")
THEMA = re.compile(r"(?:[Bb]eratungs)?(?:[Gg]egenstand|[Tt]hema|[Pp]unkt)\s+war\s+(?:die|der|das)\s+(?P<g>[^.:;]{8,150}?)(?=\s*[.:;](?:\s|$)|$)")
BEI_DER = re.compile(r"\bBei\s+(?:der|dem|den)\s+(?P<g>[^.:;]{6,120}?)\s+ging\s+es\s+um\b")
MIT_LEISTUNG = re.compile(r"\bmit\s+(?:der|den|dem)?\s*(?P<g>[A-ZÄÖÜ][\wäöüß\-]*(?:arbeiten|leistungen|lieferung|planung|sanierung))\b"
                          r"(?=(?:[^.]|(?<=\d)\.(?=\d)){0,120}\bbeauftragt\b)")
ANDERE_VERGABE = re.compile(r"\b(?:vergab|vergeben|vergibt|beauftragt|erteilt)\b")
# Gegenstand, der ein Satzstück ist (Bestand 16.12.2026: „Vergabe für den Mehrgenerationenplatz Der Ortsgemeinderat beschließt …“,
# „Vergabe für die sechs Wiedtalgemeinden erstellt hat“, „Vergabe für die angebotene Summe“, „Vergabe: Der Ortsgemeinderat Seinsfeld
# spricht sich dafür aus …“): kein Gegenstand
_KEIN_GEGENSTAND = re.compile(r"\b(?:beschließt|beschloss|wurden?|wird|werden|hat|haben|ist|sind|spricht|identifiziert)\b|\bangebotene\s+Summe\b|"
                              r"(?-i:\bDer\s+\w*(?:rat|ausschuss)\b)")
# Füllwörter des Beschlusses vor dem Gegenstand („Auftragsvergabe der Bauarbeiten Folgender Beschluss wurde gefasst: Der Gemeinderat …“,
# Zell (Mosel) 48/2026)
_RAUSCHEN = re.compile(r"\s*\b(?:Folgender\s+Beschluss\s+wurde\s+gefasst|Beschlussfassung|Beschlussvorschlag)\s*:?")


def _gegenstand_aus_vorspann(vorspann: str, satz_ab: int) -> tuple[str, bool] | None:
    """(Gegenstand, schon ein Vergabe-Ausdruck) aus dem Text vor dem Namen (``satz_ab``: Beginn des Satzes darin)."""
    kandidaten: list[tuple[int, str, bool]] = []
    for m in TOP_KOPF.finditer(vorspann):
        kandidaten.append((m.start(), m.group("g"), bool(re.match(r"(?i)(?:auftrags)?vergabe\b", m.group("g")))))
    for m in ka.GEGENSTAND.finditer(vorspann):
        kandidaten.append((m.start(), f"Vergabe {m.group('p').lower()} {m.group('g')}", True))
    for muster in (THEMA, BEI_DER):
        for m in muster.finditer(vorspann):
            kandidaten.append((m.start(), m.group("g"), False))
    for start, g, vergabe in sorted(kandidaten, key=lambda k: -k[0]):
        if start < satz_ab and ANDERE_VERGABE.search(vorspann, start, satz_ab):
            return None  # dazwischen eine andere Vergabe: deren Gegenstand
        g = re.sub(r"\s+", " ", _RAUSCHEN.sub(" ", g)).strip(" ,;:-–")
        g = re.sub(r"\s*[-–]\s*(?:Auftrags)?vergabe$", "", g)  # „Sanierungsarbeiten an der Straße „An den Nahewiesen“ - Auftragsvergabe“
        if 6 <= len(g) <= 160 and not _KEIN_GEGENSTAND.search(g):
            return g, vergabe
    return None


def gegenstand_im_absatz(t: ka.Treffer, text: str | None) -> str | None:
    """Titel aus dem Gegenstand vor dem Namen im selben Artikel bzw. „mit …arbeiten beauftragt“ dahinter (siehe oben); None ohne."""
    bis = ka._vor_dem_namen(t.satz, t.auftragnehmer)
    i = text.find(t.satz[:60]) if text else -1
    vorn = text[max(0, i - ABSATZ_VOR):i] if i >= 0 else ""
    vorn = vorn.rsplit(ARTIKEL, 1)[-1]
    vorspann = f"{vorn} {t.satz[:bis]}"
    if (g := _gegenstand_aus_vorspann(vorspann, len(vorn) + 1)) is not None:
        gegenstand, vergabe = g
        return f"{gegenstand} an {t.auftragnehmer}" if vergabe else f"Vergabe: {gegenstand} an {t.auftragnehmer}"
    if (m := MIT_LEISTUNG.search(t.satz, bis + len(t.auftragnehmer))) is not None:
        return f"Vergabe: {m.group('g')} an {t.auftragnehmer}"
    return None


# Befund 17.12.2026 (Thaleischweiler-Wallhalben 45/2026, S. 12, 184207/184209): der Satz läuft über nummerierte Tagesordnungspunkte
# („… an die Firma espas GmbH … vergeben. 4. Bekanntgabe einer Eilentscheidung … Auftragsvergabe für den Austausch … des KNX Servers …
# bekannt.“; „Der Auftrag wurde an die Fa. Elektro Poller … vergeben. 5. Kindertagesstätte …; hier: … Beauftragung der Instandsetzung
# der Nebeneingangstür Der Ortsgemeinderat hat … beschlossen, den Auftrag … an die Firma Niehues GmbH …“) – der Titel nahm den Gegenstand
# eines anderen Punkts. Für den Titel gilt nur der Punkt mit dem Namen
_PUNKT_GRENZE = re.compile(r"(?<=\.)\s+(?=\d{1,2}\.\s+[A-ZÄÖÜ])")


def _nur_der_punkt(t: ka.Treffer) -> ka.Treffer:
    teile = _PUNKT_GRENZE.split(t.satz)
    if len(teile) < 2:
        return t
    bis = ka._vor_dem_namen(t.satz, t.auftragnehmer)
    pos = 0
    for teil in teile:
        anfang = t.satz.find(teil, pos)
        if anfang <= bis < anfang + len(teil):
            return ka.Treffer(t.seite, t.auftragnehmer, t.ort, t.betrag, teil, t.nummer, t.jahr, t.beschluss)
        pos = anfang + len(teil)
    return t


def titel(t: ka.Treffer, text: str | None = None) -> str:
    """Titel wie ``kommunal_amtsblatt.titel``, Gegenstand aus dem Punkt einer Aufzählung (``_titel``); ohne das Verb vor „an <Firma>“
    („… Kita Fließem wurde an Gangolf“, „… Objekte beauftragt an Ternis“, Probe 14.12.2026). Ohne Gegenstand im Satz der Gegenstand
    davor im Artikel (``gegenstand_im_absatz``, 16.12.2026)."""
    t = _nur_der_punkt(t)
    roh = re.sub(r"\s+(?:wurden?|wird|werden|beauftragt|erteilt|vergeben)\s+an\s+", " an ", _titel(t, text), count=1)
    ende = f" an {t.auftragnehmer}"
    roh = re.sub(r"\s+(?:incl|inkl|zzgl|bzw|ca)\.?(?=" + re.escape(ende) + r"$)", "", roh)  # am Satzende abgeschnitten („… Küche incl.“)
    nachtrag = roh.startswith("Nachtrag: ")
    kern = roh.removeprefix("Nachtrag: ")
    if not kern.startswith("Vergabe"):
        return roh
    gegenstand = kern[len("Vergabe"):]
    gegenstand = (gegenstand[:-len(ende)] if gegenstand.endswith(ende) else gegenstand).strip(" :")
    if gegenstand and not _KEIN_GEGENSTAND.search(gegenstand):
        return roh
    neu = gegenstand_im_absatz(t, text) or f"Vergabe{ende}"
    neu = re.sub(r"\s+(?:incl|inkl|zzgl|bzw|ca)\.?(?=" + re.escape(ende) + r"$)", "", neu)
    if nachtrag or (ka.NACHTRAG.search(t.satz) and not neu.lower().startswith("nachtrag")):
        neu = f"Nachtrag: {neu}"
    return neu if len(neu) <= ka.TITEL_MAX else neu[:ka.TITEL_MAX].rsplit(" ", 1)[0] + " …"


def _titel(t: ka.Treffer, text: str | None = None) -> str:
    if _RAUSCHEN.search(t.satz):  # als Grenze („: “), damit „Auftragsvergabe Der Ortsgemeinderat …“ kein Gegenstand „der …“ wird
        t = ka.Treffer(t.seite, t.auftragnehmer, t.ort, t.betrag, _RAUSCHEN.sub(": ", t.satz), t.nummer, t.jahr, t.beschluss)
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


# Tagesordnung im Namen (erste Nacht 14.12.2026, Thaleischweiler 48/2026: „Planungsbüro Schönhofen und Beschlussfassung Der
# Ortsgemeinderat“): abgeschnitten ab dem nächsten Tagesordnungswort bzw. Gremium; ein Artikel am Anfang des Namens bleibt
NAME_REST = re.compile(r"\s+(?:und\s+)?(?:Beratung|Beschlussfassung)\b.*$|"
                       r"\s+(?:Der|Die)\s+(?:Ortsgemeinderat|Gemeinderat|Stadtrat|Verbandsgemeinderat|Rat)\b.*$")


def name_kuerzen(name: str) -> str:
    return NAME_REST.sub("", name).strip(" ,;:-") or name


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
                        r"\berhält\b|\bzuschlag|\bbeschlie(?:ß|ss)t\b|\bbeschloss|auftragsvergabe|\bvergabe\b|"
                        # Rubrik der VG-Werke (Bernkastel-Kues 48/2026, übergangen): „Im Rahmen des Ermächtigungsbeschlusses des
                        # Werkausschusses … ist die Auftragserteilung an die Firma Köhler-Bau … in Höhe von 547.299,23 € … erfolgt“
                        r"\bauftragserteilung\b")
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
                                 r"(?:vorsitzende|bürgermeister\w*|verwaltung)\s+wird\b|\bermächtigt\b|"
                                 # Rückblick auf einen alten Auftrag (Bernkastel-Kues 48/2026: „Die Jahresarbeiten … wurden im Jahre
                                 # 2017 … öffentlich ausgeschrieben und an die Fa. Gebr. Keller GmbH … vergeben“)
                                 r"\bim\s+Jahre?\s+(?:19\d\d|20[01]\d|202[0-4])\b")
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
        if (kurz := name_kuerzen(t.auftragnehmer)) != t.auftragnehmer:
            t = ka.Treffer(t.seite, kurz, t.ort, t.betrag, t.satz, t.nummer, t.jahr, t.beschluss)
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
        ag = auftraggeber(stelle, davor + " " + (text[:i + ka._vor_dem_namen(t.satz, t.auftragnehmer)] if i >= 0 else text), t.satz)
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
    return f"{stelle.blatt}/v/{ka.kern(v.auftraggeber)}|{ka.kern(t.auftragnehmer)}|{round(t.betrag)}"


def satz_schluessel(stelle: Stelle, v: Vergabe) -> str:
    """Derselbe Beschlusssatz mit demselben Auftragnehmer im selben Blatt (zweite Ausgabe mit gleichem VG-Teil, Wiederabdruck), auch
    ohne Betrag (15.12.2026)."""
    satz = re.sub(r"\W+", "", v.treffer.satz.lower())
    kern = hashlib.sha1(f"{ka.kern(v.treffer.auftragnehmer)}|{satz}".encode()).hexdigest()[:16]
    return f"{stelle.blatt}/s/{kern}"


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


# Befund 17.12.2026 (Prüm 49/2026, 180287 „… die Auftragserteilung an die Fa. Hansen Bau, Kleinlangenfeld.“): der Ort hinter dem Komma
# fiel weg (``kommunal_amtsblatt._ort`` nimmt nur „aus …“ oder eine Postleitzahl). Beim Lesen gilt er, wenn es ihn als Ort gibt (GeoNames)
# und der Satz dahinter endet bzw. weitergeht („, zu …“, „, mit …“)
def ort_nach_komma(satz: str, name: str) -> str | None:
    if not name or (m := re.search(re.escape(name) + r"\s*,\s*(?P<o>" + rs.ORTSNAME + r")\s*(?=[,.;]|$|\s+(?:zu|zum|zur|mit|für|in\s+Höhe)\b)",
                                   satz)) is None:
        return None
    o = m.group("o").rstrip(".")
    from ausschreibungen.importer.felder import _ort_bekannt
    return o if not _STRASSE_ODER_FELD.search(o) and _ort_bekannt(o) else None


_STRASSE_ODER_FELD = re.compile(r"(?:straße|str|weg|platz|allee|gasse|ring|damm|ufer)$|^(?:Los|Gewerk|Inh|Inhaber|Niederlassung)$", re.I)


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
    ort = t.ort or ort_nach_komma(t.satz, t.auftragnehmer)
    kopf = [f"Beauftragtes Unternehmen: {t.auftragnehmer}" + (f", {ort}" if ort else ""), f"Beschluss: {t.satz}",
            f"Fundstelle: {meta['titel']}, Ausgabe {meta['ausgabe_nr']}, Seite {t.seite}" + (f", Beschluss-Nr. {nr}" if nr else "")]
    if ka.NACHTRAG.search(_nur_der_punkt(t).satz):  # 17.12.2026: nicht der Nachtrag eines anderen Punkts (Anhausen 50/2026, 180296)
        kopf.insert(0, "Nachtrag zu einem bestehenden Auftrag")
    datum = date.fromisoformat(meta["ausgabe_datum"]) if meta.get("ausgabe_datum") else None
    ti = titel(t, text)
    # Auftraggeber (15.12.2026): aus der Seite neu, wenn sie selbst einen Kopf oder eine Rubrik vor dem Satz hat; sonst der beim Abruf
    # (mit der Seite davor) bestimmte, geprüft (``rueckfall``)
    # Befund 17.12.2026 (Zweibrücken-Land 45/2026, S. 16, 184215 Holzbau Müller): erst den ganzen Satz suchen – „Der Ortsgemeinderat stimmt
    # der Auftragserteilung an die Fa. “ (die ersten 60 Zeichen) stand schon am Seitenanfang vor einer anderen Vergabe, vor dem Kopf
    # „Sitzung des Ortsgemeinderates Riedelberg“ (wie ``kommunal_amtsblatt._treffer``, 09.12.2026)
    i = text.find(t.satz)
    i = text.find(t.satz[:60]) if i < 0 else i
    ag, bestimmt = auftraggeber_bestimmt(stelle, text[:i + ka._vor_dem_namen(t.satz, t.auftragnehmer)], t.satz) if i >= 0 else ("", False)
    if not bestimmt:
        ag = rueckfall(stelle, t.satz, meta.get("auftraggeber"), text[max(0, i - UMFELD):i] if i >= 0 else "",
                       text[i + len(t.satz):] if i >= 0 else "")
    return h.bekanntmachung(
        rohdaten,
        quelle=KENNUNG,
        quell_id=meta["quell_id"],
        quell_url=meta["url"],
        abgerufen_am=abgerufen_am,
        bekanntmachungsart=_V,
        titel=ti,
        auftraggeber_name=ag,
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
        self._abrufe = 0  # Abrufe und Bytes des Laufs (Nachtbudget)
        self._bytes = 0
        self._treffer: dict[int, int] = {}  # Vergaben je Titel im Bestand (Quell-IDs)
        self.budget_erreicht = False

    def _get(self, url: str):
        if self._gesperrt:
            raise Gesperrt(f"{HOST} gesperrt ({self._gesperrt}), kein weiterer Abruf in diesem Lauf")
        antwort = self.abrufer.get(url)
        self._abrufe += 1
        self._bytes += len(antwort.content or b"")
        if antwort.status_code in (403, 429):
            self._gesperrt = f"HTTP {antwort.status_code} für {url}"
            raise Gesperrt(self._gesperrt)
        return antwort

    def rest(self) -> tuple[int, float]:
        """Verbleibende Abrufe und MB des Laufs."""
        return ABRUFE_JE_LAUF - self._abrufe, MB_JE_LAUF - self._bytes / 1e6

    def gelesen(self, stelle: Stelle) -> int:
        """Gelesene Ausgaben des Titels (Fortschritt ``fertig``)."""
        muster = re.compile(rf"{stelle.obj}_\d{{1,2}}_20\d\d")
        return sum(1 for k in self._fertig if muster.fullmatch(k))

    def unergiebig(self, stelle: Stelle) -> bool:
        """Neuer Titel nach der Probe ohne eine Vergabe im Bestand: wird nicht mehr abgerufen."""
        return stelle.probe and self._treffer.get(stelle.obj, 0) == 0 and self.gelesen(stelle) >= PROBE_AUSGABEN

    def _zeiger(self) -> int:
        f = self._status.fortschritt(self.kennung, ROTATION) if self._status is not None else None
        return (f.anzahl if f is not None else 0) % len(STELLEN)

    def abschnitte(self) -> Iterable[str | None]:
        """Alle Titel reihum ab dem Zeiger (erster Titel, den der letzte Lauf nicht mehr geschafft hat), ohne die unergiebigen."""
        start = self._zeiger()
        reihe = [STELLEN[(start + k) % len(STELLEN)] for k in range(len(STELLEN))]
        return [s.neueste_url for s in reihe if not self.unergiebig(s)]

    def seiten(self, abschnitt: str | None, modus: Modus, seit: date | None) -> Iterator[list[h.Eintrag]]:
        nr, stelle = next((i, s) for i, s in enumerate(STELLEN) if s.neueste_url == abschnitt)
        abrufe, mb = self.rest()
        if abrufe < 3 or mb < MB_JE_AUSGABE:
            self.budget_erreicht = True  # Katalogseite und eine Ausgabe passen nicht mehr: dieser und die übrigen Titel im nächsten Lauf
            return
        if self._status is not None:
            # der nächste Lauf beginnt beim nächsten Titel – auch wenn dieser mit einem Fehler oder 403 endet (ein gesperrter oder
            # kostenpflichtiger Titel hält die Rotation nicht auf)
            self._status.fortschritt_setzen(self.kennung, ROTATION, "zeiger", (nr + 1) % len(STELLEN))
        antwort = self._get(abschnitt)
        h.antwort_pruefen(antwort, f"Titel {stelle.obj}")
        neueste = neueste_ausgabe(antwort.content)
        if neueste is None or neueste[0] != stelle.obj:
            raise RuntimeError(f"Titel {stelle.obj}: keine Ausgabe im Titel der Katalogseite (Umbau?)")
        abrufe, mb = self.rest()
        anzahl = max(0, min(JE_STELLE_UND_LAUF, abrufe // 2, int(mb // MB_JE_AUSGABE)))
        offen = [a for a in ausgaben(stelle, neueste) if a not in self._fertig][:anzahl]
        yield [h.Eintrag(schluessel=a, daten={"obj": stelle.obj, "ausgabe": a, "quell_id_aus_detail": True}) for a in offen]

    def list(self, status, modus, seit=None) -> Iterator[Auftrag]:
        self._status = status
        self._fertig = set(status.fertige_schluessel(self.kennung))
        self._abrufe, self._bytes, self.budget_erreicht = 0, 0, False
        self._treffer = {}
        for qid in status.quell_ids((self.kennung,)):
            if (m := re.match(rf"{re.escape(HOST)}/(\d+)/", qid)) is not None:
                self._treffer[int(m.group(1))] = self._treffer.get(int(m.group(1)), 0) + 1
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
            ss = satz_schluessel(stelle, v)
            if (vs and vs in doppelt) or ss in doppelt:
                continue  # dieselbe Vergabe stand schon in einer früheren Ausgabe bzw. der anderen Ausgabe des Blatts
            if vs:
                doppelt.add(vs)
            doppelt.add(ss)
            qid = quell_id(ausgabe, v)
            meta = {"quell_id": qid, "obj": stelle.obj, "stelle": stelle.name, "ausgabe": ausgabe, "ausgabe_nr": f"{nr}/{jahr}",
                    "titel": "Amtsblatt " + stelle.name, "url": katalog_url(ausgabe), "seite": t.seite, "auftragnehmer": t.auftragnehmer,
                    "ort": t.ort, "betrag": t.betrag, "satz": t.satz, "nummer": t.nummer, "jahr": t.jahr, "beschluss": t.beschluss,
                    "auftraggeber": v.auftraggeber, "ausgabe_datum": datum.isoformat() if datum else None, "vergabe": vs,
                    "vergabe_satz": ss}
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
                for schluessel in (meta.get("vergabe"), meta.get("vergabe_satz")):
                    if schluessel:
                        self._status.fortschritt_setzen(self.kennung, schluessel, "fertig", 0)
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
        return 0, (f"Amtsblätter LINUS WITTICH, {len(STELLEN)} Titel ({sum(s.probe for s in STELLEN)} in der Probe): keine Gesamtzahl "
                   "(Vergaben nur in den Beschlüssen)"), 0

    @classmethod
    def parse(cls, rohdaten: bytes, abgerufen_am: datetime, quell_url: str, **kwargs) -> Bekanntmachung:
        return bekanntmachung_aus_datei(rohdaten, abgerufen_am, kwargs.get("veroeffentlicht_am"))
