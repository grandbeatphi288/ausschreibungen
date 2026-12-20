"""Vergabebeschlüsse aus Ratsinformationssystemen (SessionNet von Somacos), Welle 56 (05.12.2026): ``ratssysteme-sessionnet``.

Befund der Recherche-Sitzung (Probelauf 04.12.2026, Notiz ``ratssysteme-probelauf-2026-12-04.md``): Gemeinderäte, Kreistage und
ihre Ausschüsse beschließen Vergaben öffentlich („Der Gemeinderat beschließt die Vergabe der Bauleistung … an die Firma Elektro
Weber aus Iffezheim in Höhe von 83.441,63 €“). Aus 18 Systemen kamen 277 vergebene Aufträge mit Auftragnehmer (Januar bis
Dezember 2026), nur rund 6 % davon standen als Vergabe in der Datenbank. Vergaben aus Ratsberichten zählen als vergebene Aufträge
(Nutzer 26.11.2026). Komm.ONE (``<ort>-sitzungsdienst.komm.one``) blockierte nach dem Probelauf; seit 17.12.2026 eigene, langsame
Quelle ``ratssysteme-kommone`` (``ratssysteme_kommone.py``, eigene Liste ``KommoneAdapter.stellen``), nicht in ``STELLEN``.

Ablauf je System (``Stelle``, Basis-Adresse bis vor ``si0040.asp``):

* Abschnitt = Monat: ``si0040.<ext>?__cjahr=J&__cmonat=M&__canz=1&__cselect=0`` (Kalender) → Sitzungen ``si0057.<ext>?__ksinr=N``
  mit dem Tag aus der Kalenderzeile. Nur Sitzungen, die schon stattgefunden haben. Auftrag = Sitzung (``<host>/si/<N>``).
* Sitzung (``si0057``, Tagesordnung): Zeilen ``tr.smc-t-r-l`` mit Nummer (``Ö 1.2``/``N 3``), Betreff, Vorlage (``vo0050…__kvonr=``),
  Dokumenten (``getfile``). Nur öffentliche Punkte, deren Betreff nach Vergabe klingt (``ist_kandidat``).
* Je Kandidat das Vorlage-PDF (erstes Dokument „Vorlage“/„Beschlussvorlage“/…, sonst das erste PDF der Zeile). Die festen Regeln
  (``auftragnehmer``) suchen im Beschluss(vorschlag) den Auftragnehmer: Firma/Rechtsform/Büro im selben Satz wie ein Beschlussverb.
  Nur Punkte mit Auftragnehmer werden Bekanntmachungen (Ermächtigungen, Ausschreibungsbeschlüsse, Fördermittel nicht).

Quell-ID ``<host>/vo/<kvonr>`` (dieselbe Vorlage in Ausschuss und Rat ist eine Bekanntmachung) bzw. ``<host>/si/<ksinr>/<Nummer>``
ohne Vorlage. Rohdatei: ZIP mit ``eintrag.json`` (Stelle, Sitzung, Punkt, Adressen) und ``vorlage.pdf``. Kein Veröffentlichungsdatum:
der Sitzungstag ist der Tag des Beschlusses, keine Veröffentlichung; er steht im Volltext. Je Server höchstens alle
``rate_limit_sekunden`` eine Anfrage, auch über Hosts derselben ``gruppe`` (gemeinsamer Server, Komm.ONE-Erfahrung).

Welle 61 (09.12.2026), Sammel-Bekanntgaben (``Stelle.sammel``, bisher nur Halle (Saale)): Vergabebeschlüsse fallen dort im nicht
öffentlichen Teil ohne Dokument; öffentlich stehen sie gesammelt in der Vorlage „Bekanntgabe der in nicht öffentlicher Sitzung
gefassten Beschlüsse vom <Tag>“ einer späteren Sitzung. Deren PDF wird in Blöcke „zu <Nummer>“ geteilt; je Block mit Auftragnehmer
eine Bekanntmachung (Quell-ID ``<host>/vo/<kvonr>/<Nummer>``, Rohdatei wie oben mit ``block`` in ``eintrag.json``). Ältere
SessionNet-Fassung (``Stelle.alt``, Layout 4): Tagesordnung ``to0040`` mit Nummernzellen ``smc_tophn`` und Abschnitten „Öffentlicher
Teil“/„Nicht öffentlicher Teil“, Beratungen ``vo0051``.
"""

from __future__ import annotations

import html as html_modul
import io
import json
import re
import time
import zipfile
from collections.abc import Iterable, Iterator
from dataclasses import dataclass, field, replace
from datetime import date, datetime, timedelta
from urllib.parse import parse_qs, urljoin, urlsplit

from ausschreibungen.crawler import html_hilfen as h
from ausschreibungen.crawler import kommunal_weblication as wb
from ausschreibungen.crawler.basis import Auftrag, Modus, Rohdatei
from ausschreibungen.model.schema import AN_FELDNAME, Bekanntmachung

KENNUNG = "ratssysteme-sessionnet"
_V = "vergabebekanntmachung"
START = (2026, 1)  # erster Monat (Probelauf: Sitzungen ab Januar 2026)
MONAT_FERTIG_NACH = timedelta(days=7)  # danach gilt ein Monat mit lauter gelesenen Sitzungen als erledigt (wie ALLRIS, Welle 58)
# Nachtläufe 07./08.12.2026: digitalfabrix (Rosenheim, Fürstenfeldbruck, Dachau, Neustadt/Aisch) beantwortet nachts einzelne
# Kalender mit 404, die tagsüber mit 200 kommen (09.12. geprüft): einmal nach dieser Pause wiederholen
WIEDERHOLEN_NACH_404 = 60.0


@dataclass(frozen=True)
class Stelle:
    host: str
    name: str  # Körperschaft (Auftraggeber)
    land: str
    basis: str  # https://…/bi/ (mit Schrägstrich am Ende)
    ext: str = "asp"  # asp oder php
    gruppe: str | None = None  # gemeinsamer Server: Abstand über alle Hosts der Gruppe
    alt: bool = False  # Welle 61: ältere Fassung (Tagesordnung ``to0040``, Beratungen ``vo0051``)
    sammel: bool = False  # Welle 61: Sammel-Bekanntgaben nicht öffentlich gefasster Beschlüsse in Vergaben teilen
    # 17.12.2026 (Komm.ONE, ``ratssysteme_kommone.py``): Auftraggeber aus der Spalte „Mandant“ des Kalenders („Stadt Buchen“), nicht ``name``
    mandant: bool = False

    @property
    def tagesordnung(self) -> str:
        return "to0040" if self.alt else "si0057"

    @property
    def beratungen(self) -> str:
        return "vo0051" if self.alt else "vo0053"


# Stufe 1 (Übergabe der Recherche-Sitzung 05.12.2026, ``welle56-ratssysteme-systeme.tsv``): SessionNet außerhalb von Komm.ONE, im
# Probelauf mit Ertrag oder mit mindestens 3 Vergabe-Kandidaten im Quartal; Endung (asp/php) und robots.txt am 05.12.2026 je Host
# abgerufen. Gruppen: „kivbf“ = Netz 194.59.x (Rechenzentrum von Komm.ONE, eigene Adressen, nur nacheinander), sonst gemeinsame IP.
# Nicht dabei: Landkreis Altenburger Land (Beschluss-PDFs nicht am Punkt, Zuordnung über den Titel traf andere Lose), Wuppertal und
# Bremerhaven (je 1 Vergabe im Jahr bei 198 bzw. 58 Sitzungen), Cadolzburg, Mainburg, Waren (keine), Köln nur einmal. Kommentar: erwartete
# Vergaben mit Auftragnehmer im Jahr (Probelauf gemessen bzw. geschätzt).
STELLEN: tuple[Stelle, ...] = (
    Stelle("session.iffezheim.de", "Gemeinde Iffezheim", "BW", "https://session.iffezheim.de/bi/", gruppe="kivbf"),  # ~37/Jahr
    Stelle("session.lahnstein.de", "Stadt Lahnstein", "RP", "https://session.lahnstein.de/bi/"),  # ~35/Jahr
    Stelle("ratsinfo.luechow-dannenberg.de", "Landkreis Lüchow-Dannenberg", "NI", "https://ratsinfo.luechow-dannenberg.de/buergerinfo/"),  # ~28/Jahr
    Stelle("ratsinfo.gundelsheim.de", "Stadt Gundelsheim", "BW", "https://ratsinfo.gundelsheim.de/bi/", gruppe="kivbf"),  # ~25/Jahr
    Stelle("kreistag.kreis-reutlingen.de", "Landkreis Reutlingen", "BW", "https://kreistag.kreis-reutlingen.de/bi/", ext="php", gruppe="195.189.95.219"),  # ~23/Jahr
    Stelle("session.haiterbach.de", "Stadt Haiterbach", "BW", "https://session.haiterbach.de/bi/", gruppe="kivbf"),  # ~22/Jahr
    Stelle("session.engen.de", "Stadt Engen", "BW", "https://session.engen.de/buergerinfo/", gruppe="kivbf"),  # ~21/Jahr
    Stelle("kreistag.landkreis-waldshut.de", "Landkreis Waldshut", "BW", "https://kreistag.landkreis-waldshut.de/", gruppe="kivbf"),  # ~15/Jahr
    Stelle("buergerinfo.neustadt.eu", "Stadt Neustadt an der Weinstraße", "RP", "https://buergerinfo.neustadt.eu/"),  # ~13/Jahr
    Stelle("buergerinfo-kreis-nea.digitalfabrix.de", "Landkreis Neustadt an der Aisch-Bad Windsheim", "BY", "https://buergerinfo-kreis-nea.digitalfabrix.de/", gruppe="80.158.56.29"),  # ~11/Jahr
    Stelle("session.tengen.de", "Stadt Tengen", "BW", "https://session.tengen.de/buergerinfo/", gruppe="kivbf"),  # ~6/Jahr
    Stelle("buergerinfo.backnang.de", "Stadt Backnang", "BW", "https://buergerinfo.backnang.de/", ext="php", gruppe="195.189.95.219"),  # ~5/Jahr
    Stelle("buergerinfo.moemlingen.de", "Gemeinde Mömlingen", "BY", "https://buergerinfo.moemlingen.de/", ext="php"),  # ~17/Jahr
    Stelle("sessionnet.gemeinde-moeser.de", "Gemeinde Möser", "ST", "https://sessionnet.gemeinde-moeser.de/sessionnet/bi/", gruppe="212.184.216.46"),  # ~17/Jahr
    Stelle("buergerinfo.badrappenau.de", "Stadt Bad Rappenau", "BW", "https://buergerinfo.badrappenau.de/"),  # ~17/Jahr
    Stelle("kreistag.lra-sm.de", "Landkreis Schmalkalden-Meiningen", "TH", "https://kreistag.lra-sm.de/bi/"),  # ~17/Jahr
    Stelle("session.loerrach-landkreis.de", "Landkreis Lörrach", "BW", "https://session.loerrach-landkreis.de/data/buergerinfo/", gruppe="kivbf"),  # ~17/Jahr
    Stelle("ris.amt-wachsenburg.de", "Gemeinde Amt Wachsenburg", "TH", "https://ris.amt-wachsenburg.de/bi/"),  # ~15/Jahr
    Stelle("session.eberbach.de", "Stadt Eberbach", "BW", "https://session.eberbach.de/bi/", ext="php", gruppe="195.189.95.219"),  # ~12/Jahr
    Stelle("ratsinfo.vgka.de", "Verbandsgemeinde Kusel-Altenglan", "RP", "https://ratsinfo.vgka.de/bi/"),  # ~12/Jahr
    Stelle("sessionnet.owl-it.de", "Stadt Zweibrücken", "RP", "https://sessionnet.owl-it.de/zweibruecken/bi/"),  # ~12/Jahr, robots sperrt (Testphase)
    Stelle("bi.schwaebisch-gmuend.de", "Stadt Schwäbisch Gmünd", "BW", "https://bi.schwaebisch-gmuend.de/"),  # ~12/Jahr
    Stelle("online-dienste.landkreis-pfaffenhofen.de", "Landkreis Pfaffenhofen an der Ilm", "BY", "https://online-dienste.landkreis-pfaffenhofen.de/bi/"),  # ~12/Jahr
    Stelle("buergerinfo.muenchberg.de", "Stadt Münchberg", "BY", "https://buergerinfo.muenchberg.de/", ext="php"),  # ~10/Jahr
    Stelle("buergerinfo.vohburg.de", "Stadt Vohburg a.d.Donau", "BY", "https://buergerinfo.vohburg.de/", ext="php"),  # ~10/Jahr
    Stelle("rat.eschweiler.de", "Stadt Eschweiler", "NW", "https://rat.eschweiler.de/bi/", ext="php"),  # ~10/Jahr
    Stelle("service.schwaigern.de", "Stadt Schwaigern", "BW", "https://service.schwaigern.de/bi/"),  # ~10/Jahr
    Stelle("buergerinfo.stadt-koeln.de", "Stadt Köln", "NW", "https://buergerinfo.stadt-koeln.de/"),  # ~10/Jahr
    Stelle("sitzungsmanagement.landkreis-kusel.de", "Landkreis Kusel", "RP", "https://sitzungsmanagement.landkreis-kusel.de/bi/", ext="php"),  # ~10/Jahr
    Stelle("buergerinfo.niedernhall.de", "Stadt Niedernhall", "BW", "https://buergerinfo.niedernhall.de/bi/"),  # ~8/Jahr
    Stelle("buergerinfo.sinzing.de", "Gemeinde Sinzing", "BY", "https://buergerinfo.sinzing.de/"),  # ~8/Jahr
    Stelle("buergerinfo.mendig.de", "Verbandsgemeinde Mendig", "RP", "https://buergerinfo.mendig.de/"),  # ~8/Jahr
    Stelle("session.crailsheim.de", "Stadt Crailsheim", "BW", "https://session.crailsheim.de/bi/"),  # ~8/Jahr
    Stelle("buergerinfo.merzig-wadern.de", "Landkreis Merzig-Wadern", "SL", "https://buergerinfo.merzig-wadern.de/"),  # ~8/Jahr
    Stelle("www.oberhavel.de", "Landkreis Oberhavel", "BB", "https://www.oberhavel.de/buergerinfo/"),  # ~8/Jahr, robots sperrt (Testphase)
    Stelle("snet.websvc.rvsbr.de", "Regionalverband Saarbrücken", "SL", "https://snet.websvc.rvsbr.de/bi/", ext="php"),  # ~8/Jahr
    Stelle("service.zollernalbkreis.de", "Zollernalbkreis", "BW", "http://service.zollernalbkreis.de/bi/", gruppe="194.0.95.240"),  # ~8/Jahr
    Stelle("sitzung.zirndorf.de", "Stadt Zirndorf", "BY", "https://sitzung.zirndorf.de/bi/"),  # ~6/Jahr
    Stelle("buergerinfo.stadt-blumberg.de", "Stadt Blumberg", "BW", "https://buergerinfo.stadt-blumberg.de/", ext="php"),  # ~6/Jahr
    Stelle("ratsinfo.aulendorf.de", "Stadt Aulendorf", "BW", "https://ratsinfo.aulendorf.de/bi/", ext="php"),  # ~6/Jahr
    Stelle("ratsinfo.soehrewald.eu", "Gemeinde Söhrewald", "HE", "https://ratsinfo.soehrewald.eu/bi/", ext="php"),  # ~6/Jahr
    Stelle("sessionnet.besigheim.de", "Stadt Besigheim", "BW", "https://sessionnet.besigheim.de/bi/", ext="php", gruppe="195.189.95.219"),  # ~6/Jahr
    Stelle("sitzungsdienst.ehningen.de", "Gemeinde Ehningen", "BW", "https://sitzungsdienst.ehningen.de/buergerinfo/", gruppe="194.0.95.240"),  # ~6/Jahr
    Stelle("sitzungsdienst.moeckmuehl.de", "Stadt Möckmühl", "BW", "https://sitzungsdienst.moeckmuehl.de/bi/", gruppe="kivbf"),  # ~6/Jahr
    Stelle("session.pfinztal.de", "Gemeinde Pfinztal", "BW", "https://session.pfinztal.de/bi/", gruppe="kivbf"),  # ~6/Jahr
    Stelle("buergerinfo.deggendorf.de", "Stadt Deggendorf", "BY", "https://buergerinfo.deggendorf.de/"),  # ~6/Jahr
    Stelle("ris.frankenthal.de", "Stadt Frankenthal (Pfalz)", "RP", "https://ris.frankenthal.de/bi/"),  # ~6/Jahr
    Stelle("bi.landkreis-kelheim.de", "Landkreis Kelheim", "BY", "https://bi.landkreis-kelheim.de/"),  # ~6/Jahr
    Stelle("sessionnet.landkreisgoettingen.de", "Landkreis Göttingen", "NI", "https://sessionnet.landkreisgoettingen.de/bi/"),  # ~6/Jahr
    Stelle("session.lrasbk.de", "Schwarzwald-Baar-Kreis", "BW", "https://session.lrasbk.de/bi/"),  # ~6/Jahr
    Stelle("buergerinfo-lra-ffb.digitalfabrix.de", "Landkreis Fürstenfeldbruck", "BY", "https://buergerinfo-lra-ffb.digitalfabrix.de/", gruppe="80.158.56.29"),  # ~6/Jahr
    Stelle("service.uckermark.de", "Landkreis Uckermark", "BB", "https://service.uckermark.de/sessionnet/bi/", ext="php"),  # ~6/Jahr, robots sperrt (Testphase)
)
# Stufe 2 (Welle 57, 06.12.2026; Prüflauf der Recherche-Sitzung, ``welle57-ratssysteme-systeme.tsv``): weitere SessionNet-Systeme
# außerhalb von Komm.ONE mit Vergabe-Kandidaten in einer Stichprobe von bis zu 5 Sitzungen Sep–Nov 2026; Kalender, Endung und
# robots.txt je Host am 06.12.2026 abgerufen. Kommentar: erwartete Vergabe-Kandidaten im Jahr (Stichprobe hochgerechnet; mit
# Auftragnehmer im Beschluss rund die Hälfte). Gruppen wie in Stufe 1; neu „212.184.216.46“ (Möser, Bitterfeld-Wolfen, Barleben).
# sessionnet.owl-it.de trägt mehrere Mandanten (Zweibrücken aus Stufe 1, Hermeskeil, Herborn, Lohmar): ``host`` mit Mandant,
# Zuordnung der Adressen über die Basis (``stelle_der_url``); robots.txt dort sperrt (Testphase). Weiter nicht dabei: Waren,
# Cadolzburg, Mainburg, Wuppertal (im Probelauf 04.12. keine Vergabe mit Auftragnehmer bzw. eine im Jahr), Halle (Saale) (der
# öffentliche Kalender verlinkt keine Sitzungen). Probelauf 06.12. über Oktober/November: 309 Sitzungen, 13 Vergaben mit
# Auftragnehmer aus 7 Systemen; Leverkusen verweigerte dabei die Verbindung (kurz danach wieder erreichbar).
STELLEN = STELLEN + (
    Stelle("ratsinfo.leverkusen.de", "Stadt Leverkusen", "NW", "https://ratsinfo.leverkusen.de/"),  # ~46/Jahr
    Stelle("anwendungen.bielefeld.de", "Stadt Bielefeld", "NW", "https://anwendungen.bielefeld.de/bi/"),  # ~31/Jahr
    Stelle("service.lrabb.de", "Landkreis Böblingen", "BW", "https://service.lrabb.de/bi/"),  # ~21/Jahr
    Stelle("buergerinfo.luedenscheid.de", "Stadt Lüdenscheid", "NW", "https://buergerinfo.luedenscheid.de/"),  # ~10/Jahr
    Stelle("session.kreis-ahrweiler.de", "Landkreis Ahrweiler", "RP", "https://session.kreis-ahrweiler.de/biaw/", ext="php"),  # ~8/Jahr
    Stelle("bi.mainz.de", "Stadt Mainz", "RP", "https://bi.mainz.de/", ext="php"),  # ~8/Jahr
    Stelle("session.stadt-schoemberg.de", "Stadt Schömberg", "BW", "https://session.stadt-schoemberg.de/bi/", gruppe="194.0.95.240"),  # ~6/Jahr
    Stelle("sessionnet.uh-kreis.de", "Unstrut-Hainich-Kreis", "TH", "https://sessionnet.uh-kreis.de/bi/"),  # ~6/Jahr
    Stelle("sessionnet.kreis-unna.de", "Kreis Unna", "NW", "https://sessionnet.kreis-unna.de/sessionnet/bi/", ext="php"),  # ~6/Jahr
    Stelle("buergerinfo.sailauf.de", "Gemeinde Sailauf", "BY", "https://buergerinfo.sailauf.de/", ext="php"),  # ~6/Jahr
    Stelle("ratsinfo.schwetzingen.de", "Stadt Schwetzingen", "BW", "https://ratsinfo.schwetzingen.de/bi/", ext="php", gruppe="195.189.95.219"),  # ~6/Jahr
    Stelle("sessionnet.vordereifel.de", "Verbandsgemeinde Vordereifel", "RP", "https://sessionnet.vordereifel.de/bi/", ext="php"),  # ~6/Jahr
    Stelle("ratsinfo.bitterfeld-wolfen.de", "Stadt Bitterfeld-Wolfen", "ST", "https://ratsinfo.bitterfeld-wolfen.de/", gruppe="212.184.216.46"),  # ~6/Jahr
    Stelle("sessionnet.owl-it.de/hermeskeil", "Verbandsgemeinde Hermeskeil", "RP", "https://sessionnet.owl-it.de/hermeskeil/bi/"),  # ~6/Jahr, robots sperrt (Testphase)
    Stelle("sessionnet.owl-it.de/herborn", "Stadt Herborn", "HE", "https://sessionnet.owl-it.de/herborn/bi/"),  # ~4/Jahr, robots sperrt (Testphase)
    Stelle("sessionnet.owl-it.de/lohmar", "Stadt Lohmar", "NW", "https://sessionnet.owl-it.de/lohmar/bi/"),  # ~2/Jahr, robots sperrt (Testphase)
    Stelle("ratsinfo.allensbach.de", "Gemeinde Allensbach", "BW", "https://ratsinfo.allensbach.de/bi/", gruppe="kivbf"),  # ~4/Jahr
    Stelle("sessionnet.hohenstein-hessen.de", "Gemeinde Hohenstein", "HE", "https://sessionnet.hohenstein-hessen.de/sessionnet/bi/", ext="php"),  # ~4/Jahr
    Stelle("buergerinfo.landkreis-regensburg.de", "Landkreis Regensburg", "BY", "https://buergerinfo.landkreis-regensburg.de/"),  # ~4/Jahr
    Stelle("buergerinfo-lra-rosenheim.digitalfabrix.de", "Landkreis Rosenheim", "BY", "https://buergerinfo-lra-rosenheim.digitalfabrix.de/", gruppe="80.158.56.29"),  # ~4/Jahr
    Stelle("ris.memmingen.de", "Stadt Memmingen", "BY", "https://ris.memmingen.de/bi/"),  # ~4/Jahr
    Stelle("buergerinfo.hoesbach.de", "Markt Hösbach", "BY", "https://buergerinfo.hoesbach.de/"),  # ~4/Jahr
    Stelle("ris.kvmyk.de", "Landkreis Mayen-Koblenz", "RP", "https://ris.kvmyk.de/bi/", ext="php"),  # ~4/Jahr
    Stelle("sessionnet.stadtwolmirstedt.de", "Stadt Wolmirstedt", "ST", "https://sessionnet.stadtwolmirstedt.de/bi/"),  # ~4/Jahr, robots sperrt (Testphase)
    Stelle("bi.barleben.de", "Gemeinde Barleben", "ST", "https://bi.barleben.de/", gruppe="212.184.216.46"),  # ~2/Jahr
    Stelle("ris.bergkamen.de", "Stadt Bergkamen", "NW", "https://ris.bergkamen.de/bi/"),  # ~2/Jahr
    Stelle("ratsinfo.billerbeck.de", "Stadt Billerbeck", "NW", "https://ratsinfo.billerbeck.de/bi/"),  # ~2/Jahr
    Stelle("buergerinfo.forchtenberg.de", "Stadt Forchtenberg", "BW", "https://buergerinfo.forchtenberg.de/bi/"),  # ~2/Jahr
    Stelle("ratsinfo.frankenberg-sachsen.de", "Stadt Frankenberg/Sa.", "SN", "https://ratsinfo.frankenberg-sachsen.de/bi/"),  # ~2/Jahr
    Stelle("ratsinfo.geeste.de", "Gemeinde Geeste", "NI", "https://ratsinfo.geeste.de/bi/", ext="php"),  # ~2/Jahr
    Stelle("sessionnet.gemeindegumtow.de", "Gemeinde Gumtow", "BB", "https://sessionnet.gemeindegumtow.de/bi/", ext="php"),  # ~2/Jahr
    Stelle("buergerinfo.kyritz.de", "Stadt Kyritz", "BB", "https://buergerinfo.kyritz.de/", ext="php"),  # ~2/Jahr, robots sperrt (Testphase)
    Stelle("buergerinfo.landkreis-bayreuth.de", "Landkreis Bayreuth", "BY", "https://buergerinfo.landkreis-bayreuth.de/"),  # ~2/Jahr
    Stelle("buergerinfo-lra-dachau.digitalfabrix.de", "Landkreis Dachau", "BY", "https://buergerinfo-lra-dachau.digitalfabrix.de/", gruppe="80.158.56.29"),  # ~2/Jahr
    Stelle("session.landkreis-kronach.de", "Landkreis Kronach", "BY", "https://session.landkreis-kronach.de/"),  # ~2/Jahr
    Stelle("kreistag.nuernberger-land.de", "Landkreis Nürnberger Land", "BY", "https://kreistag.nuernberger-land.de/bi/", ext="php"),  # ~2/Jahr
    Stelle("buergerinfo.landkreis-passau.de", "Landkreis Passau", "BY", "https://buergerinfo.landkreis-passau.de/"),  # ~2/Jahr
    Stelle("buergerinfo.straubing-bogen.de", "Landkreis Straubing-Bogen", "BY", "https://buergerinfo.straubing-bogen.de/"),  # ~2/Jahr
    Stelle("buergerinfo.kreis-tir.de", "Landkreis Tirschenreuth", "BY", "https://buergerinfo.kreis-tir.de/", ext="php"),  # ~2/Jahr
    Stelle("ratsinfo.mainhardt.de", "Gemeinde Mainhardt", "BW", "https://ratsinfo.mainhardt.de/bi/", gruppe="kivbf"),  # ~2/Jahr
    Stelle("buergerinfo.norden.de", "Stadt Norden", "NI", "https://buergerinfo.norden.de/"),  # ~2/Jahr
    Stelle("session.rhein-kreis-neuss.de", "Rhein-Kreis Neuss", "NW", "https://session.rhein-kreis-neuss.de/bi/"),  # ~2/Jahr
    Stelle("buergerinfo.holtriem.de", "Samtgemeinde Holtriem", "NI", "https://buergerinfo.holtriem.de/", gruppe="194.76.64/22"),  # ~2/Jahr
)
# Stufe 3 (Welle 60, 09.12.2026; Kandidaten des Kommunal-Scans vom 06.12., ``welle58-ratssysteme-kandidaten.tsv``): Kalender eines
# Monats, die Sitzung mit dem Beispiel-Punkt und für einen Vergabe-Kandidaten TOP-Seite bzw. Vorlage-PDF am 09.12.2026 je System
# abgerufen (eigener User-Agent, keine Sperrseite; session.markkleeberg.de antwortet normal, anders als die Amtsblatt-Seite
# www.markkleeberg.de). Kommentar: erwartete Vergaben mit Auftragnehmer im Jahr (Stichprobe Sep–Nov hochgerechnet, × 0,52).
# robots.txt erlaubt überall den Kalender (bzw. fehlt). Neue Gruppe „194.76.64/22“: Edewecht, Bockhorn, Friesland (194.76.65.x),
# Hoppegarten, Dötlingen und Holtriem (194.76.66.x) – die fünf neuen Hosts liefern dieselbe robots.txt (IIS-Vorlage eines
# Hosting-Anbieters), daher nur nacheinander. Nicht dabei: Halle (Saale) (ältere SessionNet-Fassung; die Vergabebeschlüsse
# stehen im nichtöffentlichen Teil ohne Dokument, öffentlich nur gesammelt in der „Bekanntgabe der in nicht öffentlicher Sitzung
# gefassten Beschlüsse“ – dafür müsste der Baustein Sammel-Vorlagen in einzelne Vergaben teilen), Laupheim (TLS-Kette
# unvollständig, auch http leitet auf https; keine Umgehung der Zertifikatsprüfung), Straubing (Tagesordnung ohne Vorlagen,
# TOP-Seiten und Dokumente: nichts zu lesen).
STELLEN = STELLEN + (
    Stelle("session.cottbus.de", "Stadt Cottbus", "BB", "https://session.cottbus.de/bi/"),  # ~17/Jahr
    Stelle("buergerinfo.edewecht.de", "Gemeinde Edewecht", "NI", "https://buergerinfo.edewecht.de/", gruppe="194.76.64/22"),  # ~10/Jahr
    Stelle("bi.landkreis-erding.de", "Landkreis Erding", "BY", "https://bi.landkreis-erding.de/"),  # ~4/Jahr, Bekanntgaben oft ohne Dokument
    Stelle("session.markkleeberg.de", "Stadt Markkleeberg", "SN", "https://session.markkleeberg.de/bi/"),  # ~4/Jahr
    Stelle("buergerinfo.gemeinde-hoppegarten.de", "Gemeinde Hoppegarten", "BB", "https://buergerinfo.gemeinde-hoppegarten.de/", gruppe="194.76.64/22"),  # ~4/Jahr
    Stelle("buergerinfo.bockhorn.de", "Gemeinde Bockhorn", "NI", "https://buergerinfo.bockhorn.de/", gruppe="194.76.64/22"),  # ~2/Jahr
    Stelle("buergerinfo.doetlingen.de", "Gemeinde Dötlingen", "NI", "https://buergerinfo.doetlingen.de/", gruppe="194.76.64/22"),  # ~2/Jahr
    Stelle("buergerinfo.friesland.de", "Landkreis Friesland", "NI", "https://buergerinfo.friesland.de/", gruppe="194.76.64/22"),  # ~2/Jahr
    Stelle("ratsinfo.olfen.de", "Stadt Olfen", "NW", "https://ratsinfo.olfen.de/bi/"),  # ~2/Jahr
    Stelle("session.wilkau-hasslau.de", "Stadt Wilkau-Haßlau", "SN", "https://session.wilkau-hasslau.de/bi/", ext="php"),  # ~2/Jahr
)
# Stufe 4 (Welle 61, 09.12.2026): Halle (Saale), SessionNet 5.3 (Layout 4), eigener Server. Kalender, Tagesordnung (to0040), Vorlage
# (vo0050, vo0051) und Bekanntgabe-PDFs am 09.12.2026 abgerufen (eigener User-Agent). Rund 14 Sitzungen im Monat; Probe Oktober/
# November 2026: Vergabeausschuss 4 und 7 Vergaben, Stadtrat 1 und 2 (eine davon Rahmenvereinbarung mit 7 Partnern), Hauptausschuss
# nur Personalsachen. Die Vergabenummern („FB 24-B-2026-046“) stehen auch bei ``ausschreibung-halle``. Kommentar: erwartete
# Vergaben mit Auftragnehmer im Jahr (Probe hochgerechnet).
STELLEN = STELLEN + (
    Stelle("buergerinfo.halle.de", "Stadt Halle (Saale)", "ST", "https://buergerinfo.halle.de/", alt=True, sammel=True),  # ~80/Jahr
)
# Stufe 5 (Welle 63, 10.12.2026): Laupheim, in Stufe 3 wegen der unvollständigen TLS-Kette ausgelassen. ris.laupheim.de sendet nur
# das Blattzertifikat ``*.laupheim.de``; das fehlende öffentliche Zwischenzertifikat der CA (SwissSign RSA TLS DV ICA 2022 - 1) gibt
# ``http.Abrufer`` für diesen Host mit (``zwischenzertifikate.py``), die Prüfung bleibt an. Kalender Oktober 2026 am 10.12.2026
# abgerufen (7 Sitzungen); Stichprobe 06.12.2026 (``welle58-ratssysteme-kandidaten.tsv``): 1 Vergabe-TOP Sep–Nov
# („Breitbandausbau Kapellenstraße - Vergabe Kabeleinzug“). Gleiche IP wie die Stufe-1-Gruppe 195.189.95.219. robots.txt fehlt (404).
STELLEN = STELLEN + (
    Stelle("ris.laupheim.de", "Stadt Laupheim", "BW", "https://ris.laupheim.de/bi/", ext="php", gruppe="195.189.95.219"),  # ~2/Jahr
)
NACH_HOST = {s.host: s for s in STELLEN}
QUELL_ID = re.compile(r"^(?P<host>.+?)/(?P<art>vo|si)/(?P<nr>.+)$")


def stelle_der_url(url: str, stellen: tuple[Stelle, ...] | None = None) -> Stelle:
    """Stelle zu einer Adresse: die längste passende Basis. Welle 57: mehrere Systeme auf einem Server
    (``sessionnet.owl-it.de/<ort>/bi/``); deren ``host`` ist dann Server und Mandant (``sessionnet.owl-it.de/hermeskeil``).
    ``stellen``: andere Liste als ``STELLEN`` (17.12.2026, Komm.ONE)."""
    stellen = STELLEN if stellen is None else stellen
    ohne = url.split("://", 1)[-1].lower()
    passend = [s for s in stellen if ohne.startswith(s.basis.split("://", 1)[-1].lower())]
    if passend:
        return max(passend, key=lambda s: len(s.basis))
    return (NACH_HOST if stellen is STELLEN else {s.host: s for s in stellen})[urlsplit(url).netloc.lower()]


# --- Kalender und Tagesordnung -----------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Sitzung:
    ksinr: str
    tag: date
    gremium: str
    mandant: str | None = None  # 17.12.2026: Spalte „Mandant“ des Kalenders (nur ``sitzungen(..., mit_mandant=True)``)


@dataclass(frozen=True)
class Punkt:
    nummer: str  # „Ö 1.2“
    titel: str
    oeffentlich: bool
    vo_url: str | None = None
    vo_nr: str | None = None  # Vorlagen-Nummer der Kommune („2150/2026“)
    kvonr: str | None = None
    to_url: str | None = None
    dateien: tuple[tuple[str, str], ...] = field(default_factory=tuple)  # (URL, Linktext)


def monats_url(stelle: Stelle, jahr: int, monat: int) -> str:
    return f"{stelle.basis}si0040.{stelle.ext}?__cjahr={jahr}&__cmonat={monat}&__canz=1&__cselect=0"


def sitzungs_url(stelle: Stelle, ksinr: str) -> str:
    """Tagesordnung einer Sitzung (``si0057``; ältere Fassung ``to0040``, dorthin leitet ``si0057`` in Halle ohnehin um)."""
    return f"{stelle.basis}{stelle.tagesordnung}.{stelle.ext}?__ksinr={ksinr}"


def _text(roh: str) -> str:
    return h.norm(html_modul.unescape(re.sub(r"<[^>]+>", " ", roh))) or ""


ZEILE = re.compile(r"<tr\b[^>]*>(.*?)</tr\s*>", re.S | re.I)
ZELLE = re.compile(r"<td\b([^>]*)>(.*?)</td\s*>", re.S | re.I)
LINK = re.compile(r'<a\b[^>]*?\bhref="([^"]*)"[^>]*>(.*?)</a\s*>', re.S | re.I)


# Sitzungslink im Kalender: ``si0057…__ksinr=``; ältere SessionNet-Fassung (Welle 60, Halle) ``to0040…__ksinr=``
SITZUNGSLINK = re.compile(r'<a\b([^>]*?\bhref="[^"]*(?:si0057|to0040)\.\w+\?__ksinr=\d+[^"]*"[^>]*)>(.*?)</a\s*>', re.S | re.I)
_TITEL_DATUM = re.compile(r'\btitle="Details anzeigen:[^"]*?\s(\d{1,2})\.(\d{1,2})\.(\d{4})"')
# Komm.ONE (17.12.2026, Kalender buchen-sitzungsdienst.komm.one): je Zeile die Zelle „Mandant“ („Stadt Buchen“), oben die Auswahl
# „Mandant auswählen“ mit dem eingestellten Mandanten
_MANDANT_ZELLE = re.compile(r'<td\b[^>]*\bdata-label="Mandant"[^>]*>(.*?)</td\s*>', re.S | re.I)
_MANDANT_AUSWAHL = re.compile(r'<a\b[^>]*\btitle="Mandant ausw(?:ä|&auml;|&#228;)hlen"[^>]*>(.*?)<(?:span|/a)\b', re.S | re.I)


def mandant_der_seite(roh: bytes) -> str | None:
    """Der eingestellte Mandant einer SessionNet-Seite (Auswahl „Mandant auswählen“ in der Kopfzeile), sonst None."""
    m = _MANDANT_AUSWAHL.search(roh.decode("utf-8", "replace"))
    return (_text(m.group(1)) or None) if m else None


def sitzungen(roh: bytes, url: str, mit_mandant: bool = False) -> list[Sitzung]:
    """Sitzungen der Kalenderseite eines Monats: je Zeile mit Sitzungslink der Tag aus der ersten Zelle („9 Mo“). Ohne Tag dort
    (Welle 60: weitere Sitzung am selben Tag mit leeren Tageszellen – Cottbus 13 von 30 Sitzungen im November 2026; Halle mit
    Bildzelle vorn) gilt das Datum im Linktitel „Details anzeigen: <Gremium> TT.MM.JJJJ“. ``mit_mandant`` (Komm.ONE, 17.12.2026):
    je Sitzung der Mandant der Zeile, ohne Zelle der eingestellte Mandant der Seite."""
    q = parse_qs(urlsplit(url).query)
    jahr, monat = int(q["__cjahr"][0]), int(q["__cmonat"][0])
    seite = roh.decode("utf-8", "replace")
    mandant_seite = mandant_der_seite(roh) if mit_mandant else None
    aus: dict[str, Sitzung] = {}
    for z in ZEILE.finditer(seite):
        zeile = z.group(1)
        links = SITZUNGSLINK.findall(zeile)
        if not links:
            continue
        zellen = ZELLE.findall(zeile)
        tag = re.match(r"\s*(\d{1,2})\b", _text(zellen[0][1])) if zellen else None
        mandant = None
        if mit_mandant:
            mz = _MANDANT_ZELLE.search(zeile)
            mandant = (_text(mz.group(1)) if mz else "") or mandant_seite
        for attribute, t in links:
            nr = re.search(r"__ksinr=(\d+)", attribute).group(1)
            if tag:
                datum = date(jahr, monat, int(tag.group(1)))
            elif d := _TITEL_DATUM.search(attribute):
                datum = date(int(d.group(3)), int(d.group(2)), int(d.group(1)))
            else:
                continue
            aus.setdefault(nr, Sitzung(nr, datum, _text(t), mandant))
    return list(aus.values())


BERATUNG = re.compile(r'href="[^"]*(?:si0057|to0040)\.\w+\?__ksinr=(\d+)[^"]*"[^>]*?\btitle="Details anzeigen:\s*([^"]*?)\s+(\d{1,2})\.(\d{1,2})\.(\d{4})"')


def beratungen(roh: bytes) -> list[Sitzung]:
    """Beratungen einer Vorlage (``vo0053``): Link „Zur Sitzung …“ mit dem Titel „Details anzeigen: <Gremium> <TT.MM.JJJJ>“; ältere
    Fassung (``vo0051``, Welle 61): Link ``to0040…__ksinr=`` mit demselben Titel."""
    seite = roh.decode("utf-8", "replace")
    aus: dict[str, Sitzung] = {}
    for m in BERATUNG.finditer(seite):
        aus.setdefault(m.group(1), Sitzung(m.group(1), date(int(m.group(5)), int(m.group(4)), int(m.group(3))),
                                           h.norm(html_modul.unescape(m.group(2))) or ""))
    return list(aus.values())


def punkte(roh: bytes, url: str) -> list[Punkt]:
    """Tagesordnung (``si0057``): je ``<tr>`` mit Nummernzelle ``tofnum`` ein Punkt."""
    seite = roh.decode("utf-8", "replace")
    aus = []
    for z in ZEILE.finditer(seite):
        zeile = z.group(1)
        zellen = {re.search(r'class="([^"]*)"', a).group(1).split()[-1] if re.search(r'class="([^"]*)"', a) else "": inhalt
                  for a, inhalt in ZELLE.findall(zeile)}
        nummer = next((_text(v) for k, v in zellen.items() if "tofnum" in k or k == "tofnum"), None)
        if nummer is None:
            nummer_zelle = next((inhalt for a, inhalt in ZELLE.findall(zeile) if "tofnum" in a), None)
            nummer = _text(nummer_zelle) if nummer_zelle is not None else None
        if not nummer:
            continue
        # Betreff: Kasten „smc-card-header-title-simple“ (in der Zelle „tobetr“ bzw., mit Link zur TOP-Seite, „tolink“); darunter
        # steht ggf. „Beschluss: …“ in einem eigenen Kasten
        kasten = re.search(r'<div\b[^>]*class="[^"]*smc-card-header-title-simple[^"]*"[^>]*>(.*?)</div>', zeile, re.S)
        betr = kasten.group(1) if kasten else next((inhalt for a, inhalt in ZELLE.findall(zeile) if re.search(r"tobetr|tolink", a)), "")
        titel = _text(re.sub(r"<(?:br|/div|/p)\b[^>]*>", " ", betr))
        titel = re.sub(r"\s+Beschluss\s*:.*$", "", titel)  # „… Beschluss: einstimmig beschlossen“ (Lahnstein, Neustadt) gehört nicht zum Betreff
        vo_url = vo_nr = kvonr = to_url = None
        dateien = []
        for u, t in LINK.findall(zeile):
            u = urljoin(url, html_modul.unescape(u))
            if re.search(r"/vo0050\.\w+\?__kvonr=\d+", u) and vo_url is None:
                vo_url, vo_nr, kvonr = u, _text(t), re.search(r"__kvonr=(\d+)", u).group(1)
            elif re.search(r"/to0050\.\w+\?__ktonr=\d+", u) and to_url is None:
                to_url = u
            elif re.search(r"/getfile\.\w+\?", u) and _text(t) and u not in [d[0] for d in dateien]:
                dateien.append((u, _text(t)))
        aus.append(Punkt(nummer, titel, nummer.upper().startswith("Ö"), vo_url, vo_nr, kvonr, to_url, tuple(dateien)))
    if not aus and "smc_tophn" in seite:
        return _punkte_alt(seite, url)
    return aus


# Ältere Fassung (Welle 61, Halle): Abschnittszeile „Öffentlicher Teil“/„Nicht öffentlicher Teil“ und Nummernzelle ``smc_tophn``;
# die Dokumente stehen in einer eingeschachtelten Tabelle der Zeile (daher Abschnitte bis zur nächsten Marke statt ``<tr>``)
_MARKE_ALT = re.compile(r'<td\b[^>]*class="[^"]*\b(smc-table-group|smc_tophn)\b[^"]*"[^>]*>(.*?)</td\s*>', re.S | re.I)
_BETREFF_ALT = re.compile(r'<td\b[^>]*class="[^"]*\bsmc_topht\b[^"]*"[^>]*>(.*?)</td\s*>', re.S | re.I)


def _punkte_alt(seite: str, url: str) -> list[Punkt]:
    marken = list(_MARKE_ALT.finditer(seite))
    aus: list[Punkt] = []
    oeffentlich = True  # ohne Abschnittszeile: öffentlich (nicht öffentliche Punkte haben ohnehin keine Dokumente)
    for i, m in enumerate(marken):
        if m.group(1).lower() == "smc-table-group":
            teil = _text(m.group(2)).lower()
            if "öffentlich" in teil:
                oeffentlich = not re.search(r"nicht\s*-?\s*öffentlich", teil)
            continue
        nr = re.match(r"\s*([0-9A-Za-zÄÖÜ]+(?:\.[0-9A-Za-z]+)*)", _text(m.group(2)))  # „9.1 Nachtrag: 24.11.2026 *“ → „9.1“
        if not nr:
            continue
        abschnitt = seite[m.end(): marken[i + 1].start() if i + 1 < len(marken) else len(seite)]
        b = _BETREFF_ALT.search(abschnitt)
        titel = _text(re.sub(r"<!--.*?-->", " ", b.group(1), flags=re.S)) if b else ""
        vo_url = vo_nr = kvonr = to_url = None
        dateien: list[tuple[str, str]] = []
        for u, t in LINK.findall(abschnitt):
            u = urljoin(url, html_modul.unescape(u))
            if re.search(r"/vo0050\.\w+\?__kvonr=\d+", u) and vo_url is None:
                vo_url, vo_nr, kvonr = u, _text(t), re.search(r"__kvonr=(\d+)", u).group(1)
            elif re.search(r"/to0050\.\w+\?__ktonr=\d+", u) and to_url is None:
                to_url = u
            elif re.search(r"/getfile\.\w+\?", u) and _text(t) and u not in [d[0] for d in dateien]:
                dateien.append((u, re.sub(r"\s+\d+(?:[.,]\d+)?\s*[KM]B$", "", _text(t))))
        aus.append(Punkt(nr.group(1), titel, oeffentlich, vo_url, vo_nr, kvonr, to_url, tuple(dateien)))
    return aus


# --- Regeln ------------------------------------------------------------------------------------------------------------

# Kandidat nach dem Betreff des Punkts und Vorab-Ausschluss (Regeln der Recherche-Sitzung, Probelauf 04.12.2026, ergänzt um
# Beschaffung und Rahmenvertrag aus V2)
KANDIDAT = re.compile(r"vergabe|vergeben|auftragsvergabe|zuschlag|beauftragung|auftragserteilung|submissionsergebnis|auftrags?erteilung|"
                      r"bekanntgabe.{0,40}auftr|beschaffung|rahmenvertrag", re.I)
KEIN_KANDIDAT = re.compile(r"straßenname|strassenname|bauplatz|bauplätze|grundstück|kita-?pl[aä]tz|ehrennadel|ehrenbürger|vergabeordnung|"
                           r"vergaberichtlinie|vergabegrundsätze|vergabekriterien|vergabe von (?:wohn)?baugrundst|zuschuss|zuwendung|kulturtopf|"
                           r"förderrichtlinie|bürgermedaille|preisvergabe|kulturpreis|jugendpreis|vergabe des .{0,30}preises|stipendi|haushalt|"
                           r"jahresabschluss|wertgrenze|zuständigkeit|hauptsatzung|dienstanweisung|platzvergabe|standplätze|mittelvergabe|"
                           r"einleitung (?:und ausgestaltung )?(?:des|eines) vergabeverfahrens|markterkundung|"
                           # Stichprobe 16.12.2026 (Systeme ohne Treffer): Satzung und Verfahren statt Vergabe (Leverkusen, in jedem
                           # Ausschuss beraten), Verpflichtung der Mitglieder des „Bau- und Vergabeausschusses“ (Eschweiler)
                           r"vergabesatzung|verfahrens? bei (?:der )?vergaben?\b|einführung und verpflichtung", re.I)


def ist_kandidat(p: Punkt) -> bool:
    return p.oeffentlich and bool(KANDIDAT.search(p.titel)) and not KEIN_KANDIDAT.search(p.titel)


def vorlage_datei(dateien: Iterable[tuple[str, str]]) -> str | None:
    """Das Dokument mit dem Beschluss(vorschlag): „Vorlage“, „Beschlussvorlage“, „Sitzungsvorlage“ …, sonst das erste."""
    dateien = list(dateien)
    for u, t in dateien:
        if re.search(r"vorlage|beschluss", t, re.I) and not re.search(r"anlage", t, re.I):
            return u
    return dateien[0][0] if dateien else None


def dateien_der_seite(roh: bytes, url: str) -> list[tuple[str, str]]:
    """``getfile``-Links (mit Text) einer Vorlagen- oder TOP-Seite."""
    seite = roh.decode("utf-8", "replace")
    aus: list[tuple[str, str]] = []
    for u, t in LINK.findall(seite):
        u = urljoin(url, html_modul.unescape(u))
        if re.search(r"/getfile\.\w+\?", u) and _text(t) and u not in [d[0] for d in aus]:
            aus.append((u, _text(t)))
    return aus


def seitentext(roh: bytes) -> str:
    """Inhalt einer SessionNet-Seite (TOP mit Beschlusstext) ohne Navigation und Fußzeile („Software: Sitzungsdienst Session“)."""
    t = roh.decode("utf-8", "replace")
    t = re.sub(r"(?is)<(head|script|style|nav|header|footer)\b.*?</\1>", " ", t)
    t = re.sub(r"(?i)<(?:br|/p|/div|/tr|/h\d|/li)\b[^>]*>", "\n", t)
    t = html_modul.unescape(re.sub(r"<[^>]+>", " ", t))
    t = re.sub(r"(?is)(Software:|Umsetzung:|©\s*20\d\d).*$", "", t)  # Fußzeile („digitalfabriX GmbH“ wäre sonst ein Auftragnehmer)
    t = re.sub(r"(?i)digitalfabrix gmbh|somacos gmbh(?: & co\.? kg)?|cc e-gov gmbh", " ", t)
    t = re.sub(r"(?is)^.{0,400}?\bRechercheauswahl\b", " ", t)  # Menü „Startseite Kalender … Rechercheauswahl“
    return "\n".join(z for z in (h.norm(x) for x in t.split("\n")) if z)


# --- Rohdatei ----------------------------------------------------------------------------------------------------------


def buendel(meta: dict, pdf: bytes | None, top: bytes | None = None) -> bytes:
    """ZIP: ``eintrag.json`` (Punkt und Sitzung), ``top.html`` (TOP-Seite mit Beschlusstext, wenn verlinkt), ``vorlage.pdf``."""
    puffer = io.BytesIO()
    with zipfile.ZipFile(puffer, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("eintrag.json", json.dumps(meta, ensure_ascii=False, sort_keys=True, indent=1))
        if top is not None:
            z.writestr("top.html", top)
        if pdf is not None:
            z.writestr("vorlage.pdf", pdf)
    return puffer.getvalue()


def entbuendeln(roh: bytes) -> tuple[dict, bytes | None, bytes | None]:
    with zipfile.ZipFile(io.BytesIO(roh)) as z:
        namen = z.namelist()
        meta = json.loads(z.read("eintrag.json"))
        pdf = z.read("vorlage.pdf") if "vorlage.pdf" in namen else None
        top = z.read("top.html") if "top.html" in namen else None
    return meta, pdf, top


def pdf_text(pdf: bytes, seiten: int = 8) -> str:
    import pymupdf

    with pymupdf.open(stream=pdf, filetype="pdf") as d:
        return "\n".join(d[i].get_text() for i in range(min(seiten, d.page_count)))


def text_des_eintrags(pdf: bytes | None, top: bytes | None) -> str:
    """Beschlusstext der TOP-Seite vor dem Text der Vorlage (höchstens 8 Seiten); darauf schauen die Regeln."""
    teile = [seitentext(top) if top else "", pdf_text(pdf) if pdf else ""]
    return "\n\n".join(t for t in teile if t.strip())


def fliesstext(text: str) -> str:
    """Zeilen des PDF zu Fließtext: Trennstriche am Zeilenende („Batteriespei-\\ncher“) fallen weg, Zeilen werden Leerzeichen."""
    t = re.sub(r"(?<=[a-zäöüß])-\s*\n\s*(?=[a-zäöüß])", "", text.replace("\xa0", " "))
    return re.sub(r"\s+", " ", t).strip()


# --- Auftragnehmer (feste Regeln) --------------------------------------------------------------------------------------

# Beschluss(vorschlag) bis zum Sachverhalt: dort steht, an wen vergeben wird; im Sachverhalt stehen auch unterlegene Bieter
BESCHLUSS = re.compile(r"(?:Beschluss(?:vorschlag|antrag|empfehlung|fassung|text)?|Empfehlung|Antrag(?:\s+der\s+Verwaltung)?)\s*:\s*(.{20,1800}?)"
                       r"(?=\s(?:Sachverhalt|Begründung|Erläuterung(?:en)?|Sachdarstellung|Problembeschreibung|Finanzielle Auswirkungen|"
                       r"Haushaltsrechtliche|Anlage\(?n?\)?|Beratungsergebnis)\s*:|$)", re.I)
# Abkürzungen in Firmennamen, nach denen weder der Satz noch der Name endet. Befund 10.12.2026: „an die Firma Gebr. Stumpp in
# Balingen“, „an die Firma Joh. Schön & Sohn Bau GmbH & Co. KG“ – der Satz endete nach „Gebr.“/„Joh.“, als Auftragnehmer blieb „Gebr“
# bzw. „Joh“ (6 Zeilen ratssysteme-sessionnet, 1 kommunal-amtsblatt)
NAMENSKUERZEL = ("Fa", "Co", "Nr", "Dr", "Ed", "St", "Str", "Ing", "Dipl", "Inh", "Gebr", "Joh", "Jos", "Wilh", "Heinr", "Friedr", "Chr",
                 "Gg", "Aug", "Ferd", "Gust", "Phil", "Rud", "Th", "Wwe", "Nachf", "Kfm", "Prof", "Mstr")
_NICHT_NACH_KUERZEL = "".join(rf"(?<!\b{k})" for k in NAMENSKUERZEL)
# 17.12.2026 (Aufgabe B): auch „GmbH u. Co. KG“, „GmbH u. Co.KG“, „GmbH und Co. KG“ (wie „GmbH & Co. KG“ seit 16.12. in schema.py/felder.py)
_RF = (r"(?:GmbH\s*(?:&|u\.|und)\s*Co\.?\s*KG|GmbH|gGmbH|mbH|Aktiengesellschaft|AG|KGaA|KG|OHG|e\.\s?K\.|eGbR|GbR|UG\s*\(haftungsbeschränkt\)|UG|"
       r"PartG\s*mbB|PartGmbB|eG)")
# „Firma Tief-, Straßen- & Pflasterbau Jörg Sube“ (Markkleeberg 10.12.2026): Komma nach Bindestrich endet den Namen nicht
# Befund 17.12.2026 (Halle-RIS 184372 „an das Ingenieurbüro S&P Sahlmann Planungsgesellschaft für Gebäudetechnik mbH - mit Firmensitz
# in Leipzig“ → „Ingenieurbüro S&P Sahlmann Planungsgesellschaft“): „für“ endet den Namen nicht, wenn dahinter nur groß geschriebene
# Wörter und die Rechtsform folgen; 184366 „an das Ingenieurbüro ATELIER . SCHMELZER . WEBER Architekten PartGmbB“ → „Ingenieurbüro
# ATELIER“: ein frei stehender Punkt („ATELIER . SCHMELZER“) endet ihn auch nicht
_ENDE_NAME = (r"(?=\s*(?:(?<!-),|;|\(|\baus\b|\bmit\s+(?:Firmen|Geschäfts)?[Ss]itz\b|\bin Höhe\b|\bzum\b|\bzu\s+(?:einem|den|der|brutto|netto|\d)|"
              r"\bfür\b(?!(?:\s+[A-ZÄÖÜ][\w&+.'\-]*){1,3}\s+" + _RF + r"(?![\wäöü]))|\bmit\s+einer?\b|"
              r"\bgemäß\b|\bauf\s+(?:der|Grundlage|Basis)\b|\büber\b|\bvergeben\b|\bbeauftragt\b|\bübertragen\b|\bzu\s+vergeben\b|\bzu\s+beauftragen\b|"
              # 15.12.2026 (OParl Dresden 176842 „Firma tischlerei G. u. T. GmbH“ → „tischlerei G.“ und „T. GmbH“): nicht nach „u.“
              r"\bals\b|\bwird\b|\bwerden\b|\bhat\b|" + _NICHT_NACH_KUERZEL + r"(?<!\b[A-ZÄÖÜ])(?<!\bu)(?<!\s)\.(?:\s|$)|$))")
# Befund 17.12.2026 (Halle-RIS: „an das Unternehmen pmp INFRA GmbH aus Erfurt“ → „INFRA GmbH“, „an das Unternehmen Unify Software and
# Solutions GmbH & Co.KG aus München“ → „Solutions GmbH & Co.KG“): „an das Unternehmen“ leitet den Namen ein wie „Firma“, wenn ein groß
# geschriebenes Wort (bzw. nach einem kurzen kleinen Wort wie „pmp“) folgt – nicht „… ist das Unternehmen als fachkundig bekannt“
FIRMA = re.compile(r"(?:\b(?:Firma|Fa\.)\s+|(?<=\ban\sdas\s)Unternehmen\s+(?=[A-ZÄÖÜ0-9]|[a-zäöü]{2,8}\s+[A-ZÄÖÜ0-9]))"
                   r"(?P<n>(?:[^,;:()]|(?<=-),){2,100}?)" + _ENDE_NAME)
BUERO = re.compile(r"\b(?P<n>(?:(?:Ingenieur|Planungs|Architektur|Architekten|Vermessungs|Landschaftsarchitektur|Stadtplanungs|Sachverständigen)"
                   r"(?:büro|gesellschaft|gemeinschaft)|Ing\.\s*Büro|(?<=das\s)Büro|(?<=dem\s)Büro)\s+[^,;:()]{2,80}?)" + _ENDE_NAME)
# Befund 17.12.2026 (Komm.ONE Buchen vo 5047 „… stimmt der Beauftragung des Planer Büros faktorgruen, Schockenriedstraße 4, 70565
# Stuttgart … zu“): Büro im Genitiv, der klein geschriebene Name direkt dahinter und vor dem Komma der Anschrift. Groß geschriebene
# Namen lesen die übrigen Muster („des Ingenieurbüros Klaus Weber, 08280 Aue“ → „Ingenieurbüro Klaus Weber“, Stützengrün)
BUERO_GENITIV = re.compile(r"\bdes\s+(?:(?:Planer|Planungs|Ingenieur|Architektur|Architekten|Landschaftsarchitektur(?:-)?)\s?-?)?[Bb]üros\s+"
                           r"(?P<n>[a-zäöü][\w&+.'\-]{2,39}(?:\s+[A-ZÄÖÜ][\w&+.'\-]*){0,3})(?=\s*,)")
# Wörter vor der Rechtsform: groß, Ziffer oder klein mit Großbuchstaben/Ziffer darin („thinkRED GmbH“, „deZem GmbH“, „ahoch4“)
# Befund 14.12.2026 (OParl-Probelauf): „Institut für nachhaltige Energieversorgung GmbH“ wurde „Energieversorgung GmbH“ – nach „für“ ein
# klein geschriebenes Beiwort, nur hinter einem Wort wie Institut, Gesellschaft, Zentrum (sonst „Auftrag für neue Kita Müller GmbH“)
_EINRICHTUNG_FUER = (r"(?=[A-ZÄÖÜ])[\wäöüß\-]*(?:[Ii]nstitut|[Zz]entrum|[Gg]esellschaft|[Aa]kademie|[Ss]tiftung|[Aa]gentur|[Vv]erband|[Vv]erein|[Ll]abor|[Bb]üro)"
                     r"\s+für\s+(?:(?!(?:die|der|das|den|dem|des|eine?[nmrs]?)\b)[a-zäöüß]{3,}\s+){1,2}")
# Befund 15.12.2026 (OParl Dresden 176881): „WTU Wasser-, Tiefbau-, Umwelttechnik GmbH“ wurde „Umwelttechnik GmbH“ – Komma nach
# Bindestrich gehört zum Namen
# 17.12.2026: auch „and“ („Lendex Security and Consulting GmbH“, Halle-RIS 184356/184382: es blieb „Consulting GmbH“)
RECHTSFORM = re.compile(r"(?P<n>(?:" + _EINRICHTUNG_FUER + r")?(?:(?:[A-ZÄÖÜ0-9][\w&+.'\-]*|[a-zäöü]+[A-Z0-9][\w&+.'\-]*)(?:(?<=-),)?\s+(?:(?:und|and|für|der|von|de|&|\+)\s+)?){1,6}"
                        + _RF + r")(?![\wäöü])")
# „… an das IB Mäder Ingenieure, Engen, …“: Name ohne Rechtsform vor „, Ort“ (Vorschlag der Recherche-Sitzung, hier geprüft)
AN_ORT = re.compile(r"\ban\s+(?:die|den|das)\s+(?P<n>[A-ZÄÖÜ][\w&.'\-]*(?:\s+[A-ZÄÖÜ&][\w&.'\-]*){0,5})\s*,\s*(?=(?:\d{5}\s+)?[A-ZÄÖÜ][a-zäöüß\-]+\b)")
# 10.12.2026: „anschaff“ (Bingen „2. Die Anschaffung des MZF 1 von der Firma Rotte … i. H. v. …“ im Beschluss); wie „beschaff“ außerhalb
# des Beschlusses nur mit Entscheidung (``_vergabe_satz``)
VERB = re.compile(r"vergeb|vergab|vergibt|beauftrag|Auftrag|Zuschlag|erteil|bestell|übertrag|beschaff|anschaff", re.I)
# Titel der Punkte (Regeln V2 der Recherche-Sitzung, 05.12.2026): eindeutige Vergabe bzw. ausgeschlossen
TITEL_VERGABE = re.compile(r"\bvergabe\s+(?:der|von|des|für|eines|einer|zur|zum)\b|auftragsvergabe|\bbeauftragung\s+(?:der|des|eines|einer|von)\b|"
                           r"\bzuschlag|dringende vergaben|vergebene aufträge|bekanntgabe.{0,40}vergab|mitteilung\s+(?:über\s+)?(?:eine\s+)?"
                           r"erfolgte[nr]?\s+vergabe|nachträgliche\s+(?:unterrichtung|benachrichtigung|information)|\bneuvergabe\b|"
                           r"\bbeschaffung\s+(?:eines|einer|von|der|des)\b|\bauftragserteilung\b|\bvergabe\b\s*[-–:]|\bvergabe\s+auftrag\b|"
                           r"\bvergabe\s+rahmenvertrag\b", re.I)
# 13.12.2026: „Schülerbeförderung“ ist keine Förderung, „Gewerbeförderung“ schon (wie ``KEINE_VERGABE``)
AUS_TITEL = re.compile(r"ermächtig|vollmacht|einleitung|vergabeverfahren(?:s)?\s+(?:für|zur|zum)|durchführung des vergabeverfahrens|"
                       r"freigabe der ausschreibung|fördermittel|(?:(?<!be)|(?<=gewerbe))förderung|zuschuss|zuwendung|vorbereitung\s+(?:der\s+)?vergabe|aufhebung|"
                       r"stimmbindung", re.I)  # Welle 57 (Lüdenscheid): Stimmbindungsvertrag zur Direktvergabe ist keine Vergabe
# Außerhalb des Beschlusses (Bekanntgabe, Information) nur mit eindeutiger Entscheidung im selben Satz
ENTSCHEIDUNG = re.compile(r"Zuschlag\b.{0,120}?\berteilt|\bwurde[n]?\b.{0,160}?\b(?:vergeben|beauftragt)|\bwird\b.{0,160}?\b(?:vergeben|beauftragt)|"
                          r"\bhat\b.{0,160}?\bden\s+(?:Auftrag|Zuschlag)\b|erhielt\s+den\s+(?:Auftrag|Zuschlag)", re.I)
# 09.12.2026 (Lößnitz): Entlastung von Geschäftsführung/Aufsichtsrat ist keine Vergabe
# Befund 13.12.2026: „Beförderung“ ist keine Förderung (Bruckberg „… den Auftrag zur Nachrüstung einer Pumpe für die Beförderung des
# Mischwassers …“ an Fa. Hoelscher Technik; Schülerbeförderung), „Gewerbeförderung“ schon
_FOERDER = r"(?:(?<!be)|(?<=gewerbe))Förder"
KEINE_VERGABE = re.compile(r"Zuschuss|Zuwendung|" + _FOERDER + r"(?:ung|mittel)|bezuschuss|Spende|Mitgliedschaft|Gesellschafter|\bentlast(?:en|ung)\b", re.I)
# Befund 13.12.2026 (Amtsblatt Schleiz 115-14/2026): „… beschließt die Vergabe der Planungsleistungen für die Straßenbaumaßnahme … an das
# Planungsbüro Prof. Dr.-Ing. H. Bechert + Partner … als Stufenvertrag nach Vorlage des Fördermittelbescheides“ fiel unter
# ``KEINE_VERGABE`` („Fördermittel“). Eine Vergabe unter dem Vorbehalt der Förderung ist trotzdem eine Vergabe: der Vorbehalt zählt
# nicht als Ausschlusswort. Fördermittelanträge und -bescheide ohne Auftragsvergabe bleiben ausgeschlossen (dort steht „Fördermittel“
# auch außerhalb eines solchen Vorbehalts). Ebenso der Name einer Förderrichtlinie als Hinweis zur Finanzierung (Eisleben 14/359/26
# „… Planungsleistungen für das Teilvorhaben …, das gemäß der Richtlinie über die Gewährung von Zuwendungen zur Förderung von Vorhaben
# … gefördert wird und erteilt dem Bieter Nummer 1 (EnergieWerkStadt eG …) den Zuschlag …“); „Vergabe einer Zuwendung … an das
# Unternehmen …“ bleibt ausgeschlossen
FOERDER_VORBEHALT = re.compile(
    r"(?:vorbehaltlich|unter\s+(?:dem\s+)?Vorbehalt|nach\s+(?:Vorlage|Erhalt|Eingang|Zugang|Bewilligung|Zusage|Bestandskraft)|"
    r"bei\s+(?:Vorlage|Erhalt|Eingang|Bewilligung))\s+(?:[\wäöüß\-]+\s+){0,4}?"
    r"(?:(?:Förder(?:mittel)?|Zuwendungs?)[\wäöüß]*?(?:bescheid|zusage|bewilligung|mittel)[\wäöüß]*|Förderung|Zuwendung)\b|"
    r"Richtlinie\s+(?:über\s+die\s+Gewährung\s+von\s+Zuwendungen|zur\s+Förderung)(?:\s+zur\s+Förderung)?\b", re.I)


def keine_vergabe(satz: str) -> bool:
    """Ausschlusswort im Satz (``KEINE_VERGABE``); ein Fördermittel-Vorbehalt der Vergabe zählt nicht (``FOERDER_VORBEHALT``)."""
    return bool(KEINE_VERGABE.search(FOERDER_VORBEHALT.sub(" ", satz)))


# 10.12.2026 (Pfinztal „Daimler, Los 1“): kein Ort „Los“, „Gewerk“ …
# Befund 14.12.2026 (OParl-Probelauf Kirchberg/Montabaur): auch nicht „Inh“ („MPB Bau, Inh. …“), „In“, „Niederlassung“ und kein
# „… im Rechtssinne“ („Weber Ingenieure GmbH aus Heidelberg im Rechtssinne“); Probe im Bestand (Amtsblätter, Ratssysteme) dazu „Am“, „An“
# aus einer Anschrift („Scholz Fahrzeugteile GmbH, An …“, „Schmidt & Ullrich GmbH, Am …“)
# Befund 15.12.2026: mehrteilige Ortsnamen blieben halb („Hako GmbH, Hamburger Straße 209-239, 23843 Bad Oldesloe“ → Ort „23843 Bad“,
# „… 66606 St. Wendel“ → „66606 St“, „Windmüller GmbH aus 74523 Schwäbisch Hall“ → „74523 Schwäbisch“; ratssysteme-sessionnet 152655,
# 152724, 155329, 155443, 155541, ratssysteme-allris 164685, 176569/176570): Vorwort („Bad“, „St.“, „Ostseebad“, „Schwäbisch“ …),
# Zusatz („an der“, „am“, „ob der“, „a. d.“), Schrägstrich und Klammer („Halle (Saale)“) gehören zum Ort
_ORT_VORWORT = (r"(?:(?:Bad|Sankt|Ostseebad|Nordseebad|Seebad|Ostseeheilbad|Hansestadt|Lutherstadt|Markt|Groß|Klein|Alt|Neu|"
                r"[A-ZÄÖÜ][a-zäöüß]+isch)\s+|St\.\s*)")
ORTSNAME = (r"(?:" + _ORT_VORWORT + r"(?=[A-ZÄÖÜ]))?[A-ZÄÖÜ][\wäöüß.\-]+"
            # kein Satzrest („26169 Friesoythe im Rahmen der Angebotspreise“, OParl Sögel)
            r"(?:\s+(?:an\s+der|am|im|in\s+der|a\.\s?d\.|a\.\s?M\.|bei|ob\s+der|vor\s+der)\s+"
            r"(?!(?:Rechtssinne|Rahmen|Auftrag|Wege|Zuge|Namen|Jahr|Jahre|Bereich|Haushalt|Haushaltsjahr|Folgenden|Einzelnen|Übrigen|Anschluss|Vorfeld|Gesamtwert|Angebot|Höhe)\b)"
            r"[A-ZÄÖÜ][\wäöüß.\-]+"
            # kein Land in der Klammer („Rotex, Kägiswil (Schweiz)“: der Leser trennte sonst Name und Ort nicht mehr)
            r"|\s*/\s*[A-ZÄÖÜ][\wäöüß.\-]+|\s*\((?!Schweiz|Österreich|Austria|Frankreich|Italien|Polen|Niederlande|Dänemark|Belgien|Tschechien|"
            r"Luxemburg|Spanien|Ungarn|Slowenien|Kroatien|Deutschland|CH\b|AT\b|NL\b|PL\b|DK\b|BE\b|CZ\b|FR\b|IT\b|LU\b)[A-ZÄÖÜ][\wäöüß.\-]+\))?")
# Befund 17.12.2026 (Halle-RIS 184367 „Firma Ed. Züblin AG, Direktion Bauwerkserhaltung mit Firmensitz in 70567 Stuttgart“ → Ort
# „Direktion“; 184381 „… GmbH & Co. KG, Niederlassung Berlin aus Berlin“): ein Firmenzusatz („Direktion …“, „Niederlassung …“) ist kein
# Ort; folgt dahinter „aus“/„in“/„mit Firmensitz in“, gilt der Ort dort. 184366/184372 „… PartGmbB - mit Firmensitz in Dresden“: Strich davor
_FIRMENZUSATZ = r"(?:Direktion|Niederlassung|Zweigniederlassung|NL|Filiale|Geschäftsbereich|Geschäftsstelle|Bereich|Region|Werk|Standort)"
ORT = re.compile(r"^(?:\s*,\s*" + _FIRMENZUSATZ + r"\s+[^,;]{1,60}?(?=\s+(?:aus|in|mit\s+(?:Firmen|Geschäfts)?[Ss]itz\s+in)\s))?(?:\s+[-–](?=\s))?"
                 r"\s*(?:,\s*|\s+aus\s+|\s+mit\s+(?:Firmen|Geschäfts)?[Ss]itz\s+in\s+|\s+in\s+)(?!(?:Los|Lose|Gewerk|Pos|Position|Nr|Angebot|Auftrag|Inh|Inhaber(?:in)?|In|Im|"
                 r"Am|An|Auf|Zum|Zur|" + _FIRMENZUSATZ[3:-1] + r")\b)(?P<o>(?:D-)?(?:\d{5}\s+)?" + ORTSNAME + r")(?P<danach>\s+\S+)?")
_STRASSE = re.compile(r"(?:straße|str\.?|weg|platz|allee|gasse|ring|damm|ufer|pfad|steig)$|^(?:Straße|Strasse|Str\.?|Weg|Platz|Allee|Gasse|Ring)$", re.I)
BETRAG = re.compile(r"(?:in\s+Höhe\s+von|Angebots(?:preis|summe)\s+(?:von|in\s+Höhe\s+von)|Auftragssumme\s+von|Gesamtpreis\s+von|zu(?:m|\s+einem)\s+"
                    r"(?:Brutto|Netto)?-?(?:Angebots)?(?:preis|betrag|summe)\s+von|von)\s*(?P<b>\d{1,3}(?:\.\d{3})*(?:,\d{1,2})?)\s*(?:€|EUR\b|Euro\b)", re.I)
_NICHT_NAME = re.compile(r"^(?:der|die|das|den|dem|des|ein|eine|einen|günstigste[nr]?|wirtschaftlichste[nr]?|beauftragte[nr]?|bisherige[nr]?|"
                         r"Verwaltung|Gemeinde|Stadt|Landkreis|Kreis|Zweckverband|Bieter|Bieterin|Angebot|mit|in|im|zu|zur|zum|für|auf|über|von|"
                         r"nach|bei|wird|werden|zwei|drei|vier|weitere[nr]?|neue[nr]?|externe[nr]?|DB AG|Deutsche Bahn)\b", re.I)
# Welle 57 (Allensbach, Bietertabelle): „Firma soll …“ – nur klein geschrieben („IST Internationale Spezialtiefbau GmbH“ bleibt)
_VERB_STATT_NAME = re.compile(r"^(?:soll|sollen|kann|können|muss|müssen|hat|haben|ist|sind|wurde|wurden|erhält|erhielt|bietet|liefert|"
                              r"mehr|weniger|nicht|noch|bereits|ebenfalls|auch|jedoch|dann|daher|sich|oder|und)\b")  # 10.12.2026: „Firma mehr als 20 %“
# 15.12.2026: „das Büro weiter …“ (ratssysteme-sessionnet 156829), „das Büro zudem …“
_ADVERB = re.compile(r"weiter(?:hin)?|zudem|außerdem|nun|jetzt|schon|zuvor|zuletzt|wieder|erneut|seit|seitdem|dabei|hierfür|dafür|damit|insgesamt")
_NUR_RECHTSFORM = re.compile(r"^" + _RF + r"$")  # „an Sting Planungsbüro GmbH“: nach „Planungsbüro“ blieb nur „GmbH“ (Albstadt 10.12.2026)
_RECHTSFORM_ENDE = re.compile(r"^(.*?\b" + _RF + r")(?![\wäöü]).*$")
_ABK = re.compile(r"(?:\b(?:" + "|".join(NAMENSKUERZEL) + r"|ca|bzw|techn|Techn|inkl|einschl|zzgl|ggf|gem|Abs|lt|v|u|a|z\.B|e\.K|i\.V|d\.h)|"
                  r"\b[A-Z]|\b\d{1,2})\.$")  # „des 3. Bauabschnitts“
# 10.12.2026 (Bingen „zum Bruttoangebotspreis i. H. v. 141.563,45 €“): Buchstabe + Punkt vor Großbuchstabe + Punkt („i. H.“, „i. S. d.“).
# Nicht jeder kleine Buchstabe: „beschließt i.“ am Ende einer Amtsblatt-Zeile hängte in Peitz den Flächennutzungsplan an
_ABK_KLEIN = re.compile(r"\b[a-zäöü]\.$")
_ABK_GROSS_DANACH = re.compile(r"[A-ZÄÖÜ]\.")
# Ein neuer Beschluss mit Nummer beginnt einen neuen Satz („… aus Wittichenau Nichtöffentlich Beschluss AP/OA/125/2026: …“, Amtsblatt
# Peitz): sonst hängen Abkürzungen ohne Satzende den nächsten Beschluss an (dort „beauftragt die Verwaltung“, „Flächennutzungsplan“)
_NEUER_BESCHLUSS = re.compile(r"\s+(?=Beschluss(?:\s*Nr\.?)?\s+[A-Za-zÄÖÜ]{0,6}[/\s]?[A-Z0-9][\w./\-]*\d[\w./\-]*\s*:)")
# Betrag hinter dem Namen in Bietertabellen („1. Firma Gebr. Demirbas 183.631,28 € 2. Bieter B …“, Eberbach 10.12.2026)
_BETRAG_NACH_NAME = re.compile(r"\s+\d{1,3}(?:\.\d{3})+(?:,\d{1,2})?(?:\s*(?:€|EUR\b|Euro\b).*)?$|\s+\d{1,3}(?:\.\d{3})*,\d{2}\b.*$")
# 13.12.2026 (Bruckberg „an die Firma Ascher Catering GmbH“): ein Wort auf „-ring“, „-weg“ … direkt vor der Rechtsform ist keine Straße
_ANSCHRIFT = re.compile(r"\s+(?:[A-ZÄÖÜ][\wäöüß.\-]*(?:straße|str\.|weg|platz|allee|gasse|ring|damm|ufer|steig|pfad)\b(?!\s*" + _RF + r"(?![\wäöü]))|\d{5}\b).*$|"
                        # „Stützengrüner Str. 3“, mit Beiwort „Äußere Oybiner Straße 16“ (Amtsblatt Zittau)
                        r"\s+(?:(?:Äußere|Innere|Obere|Untere|Mittlere|Hintere|Vordere|Alte|Neue|Große|Kleine|Hohe)[rns]?\s+)?"
                        r"[A-ZÄÖÜ][\wäöüß\-]*\s+(?:Straße|Strasse|Str\.|Weg|Platz|Allee|Gasse|Ring|Damm)\s*\d.*$|"
                        r"\s+(?:Zum|Zur|Am|Im|An\s+der|In\s+der|Auf\s+der|Auf\s+dem)\s+[A-ZÄÖÜ][\wäöüß\-]*\s+\d{1,4}\s?[a-z]?\b.*$")  # „Zum Wasserwerk 13“


@dataclass(frozen=True)
class Ergebnis:
    auftragnehmer: str
    ort: str | None
    betrag: float | None
    satz: str  # der Satz mit Vergabe und Auftragnehmer


def _saetze(text: str, trenner: re.Pattern | None = None) -> list[str]:
    """Satzende: Punkt oder Semikolon vor einem Großbuchstaben, nicht nach Abkürzungen („Fa.“, „Co.“, „Gebr.“, „Joh.“, „Dr.“, „Nr.“,
    ``NAMENSKUERZEL``; „i. H. v.“); ein neuer Beschluss mit Nummer beginnt einen neuen Satz. ``trenner``: weitere Satzgrenzen
    (Muster ohne Gruppen, z. B. ``kommunal_amtsblatt.BESCHLUSS_GRENZE``)."""
    aus: list[str] = []
    # 17.12.2026: kein Satzende an einem frei stehenden Punkt („Ingenieurbüro ATELIER . SCHMELZER . WEBER Architekten PartGmbB“, Halle-RIS)
    for teil in re.split(r"(?<=\S[.;])\s+(?=[A-ZÄÖÜ„\"])", text):
        if aus and (_ABK.search(aus[-1]) or (_ABK_KLEIN.search(aus[-1]) and _ABK_GROSS_DANACH.match(teil))):
            aus[-1] = f"{aus[-1]} {teil}"
        else:
            aus.append(teil)
    saetze = [t.strip() for s in aus for t in _NEUER_BESCHLUSS.split(s) if t.strip()]
    if trenner is not None:
        saetze = [t.strip() for s in saetze for t in trenner.split(s) if t.strip()]
    return saetze


def _name(m: re.Match, satz: str) -> tuple[str, str | None] | None:
    name = m.group("n").strip(" -–„“\"'")
    # 15.12.2026 (Bingen vo 12077, PDF mit Lücke nach Umlauten: „Firma H. u. M. Dä mmtechniken GmbH“, „Bü ro“): Wort wieder zusammen
    name = re.sub(r"(?<=[A-Za-zÄÖÜäöü][äöü]) (?!(?:und|u|für|der|die|das|den|dem|des|von|in|im|aus|mit|zu|zum|zur|an|am|als|bei)\b)(?=[a-zäöüß]{2,})",
                  "", name)
    # „Firma heiner ranzenberger“: nach „Firma“ zählt auch ein klein geschriebener Name; ebenso nach „des Planer Büros“ (``BUERO_GENITIV``)
    ausdruecklich = m.re is FIRMA or m.re is BUERO_GENITIV
    # 17.12.2026 (Komm.ONE Buchen vo 5044): „Ingenieurbüro für Bauwesen und Umwelttechnik GmbH“ – „für“ mit groß geschriebenem Fach
    # dahinter gehört zum Namen, wenn er auf die Rechtsform endet (sonst nicht: „Ingenieurbüro für Tiefbau“, Zittau; „Ingenieurbüro für
    # Gebäudetechnik Thomas Schröder“, Zschopau – dort lesen andere Muster den Namen)
    if re.match(r"\w*(?:büro|gesellschaft|gemeinschaft)\s+[a-zäöü]", name) and not (
            re.match(r"\w*(?:büro|gesellschaft|gemeinschaft)\s+für\s+[A-ZÄÖÜ]", name) and re.search(r"\b" + _RF + r"$", name)):
        return None  # „Planungsbüro zwei neue Vergabeverfahren durchzuführen“
    # 17.12.2026 (Buchen vo 5044 „vergibt den Auftrag an Klinger und Partner – Ingenieurbüro für Bauwesen und Umwelttechnik GmbH, …“):
    # der Inhabername „X und Partner –“ vor dem Büro gehört zum Namen. Befund 17.12.2026 nach dem Reparse (Bad Rappenau 152726 „…
    # Planungsleistungen - Klinger und Partner Ingenieurbüro für Bauwesen und Umwelttechnik GmbH, 70499 Stuttgart …“): auch ohne Strich –
    # seit „Büro für <Fach> … <Rechtsform>“ als Name gilt, verdrängte er den längeren Namen aus ``RECHTSFORM``
    if (re.match(r"[\wäöüß]*(?:[Bb]üro|gesellschaft)\b", name) and m.start("n") > 0
            and (v := re.search(r"(?:^|\s)(?P<v>[A-ZÄÖÜ][\w\-]+(?:\s+[A-ZÄÖÜ][\w\-]+)?\s+(?:und|&|\+)\s+Partner)\s+(?P<s>[–-]\s+)?$",
                                satz[:m.start("n")]))):
        name = f"{v.group('v')} {v.group('s') or ''}{name}"
    name = re.sub(r"^\d{1,2}\.\d{1,2}\.\d{2,4}\s+", "", name)  # „12.11.2026 der GovConnect GmbH“
    # „Bietergemeinschaft“ vor „Bieter“ (10.12.2026: aus „Bietergemeinschaft Omnibus Fischinger GmbH“ wurde „gemeinschaft Omnibus …“)
    # fehler1412c (ratssysteme-allris 160625): auch „an die Mindestbietende Firma Diaplan GmbH“
    name = re.sub(r"^(?:(?:an|der|die|den|das|dem)\s+)*(?:(?:günstigste[nr]?|wirtschaftlichste[nr]?|mindestbietende[nr]?|mindestfordernde[nr]?)\s+)?"
                  r"(?:Bietergemeinschaft|Bieter(?:in)?\b|Firma\b|Fa\.)?\s*",
                  "", name, flags=re.I)
    name = re.sub(r"^(?:Anbieter(?:in)?|Auftragnehmer(?:in)?|Unternehmen)\s+", "", name)  # Welle 61: „an das Unternehmen AWO SPI GmbH“
    # 17.12.2026 (ALLRIS Planegg vo 7477, seit die Spans keine Wörter mehr trennen: „mit Unterstützung von Baustein GmbH“ → „Unterstützung
    # von Baustein GmbH“): ein Verbalsubstantiv mit „von“ davor gehört nicht zum Namen
    name = re.sub(r"^(?!Stiftung\b|Vereinigung\b)[A-ZÄÖÜ][a-zäöüß]+ung\s+von\s+(?=[A-ZÄÖÜ0-9])", "", name)
    if re.match(r"(?:Planungs)?[Bb]üros?\s+", name) and re.search(r"Ingenieur|Architekt|GmbH|mbH|\bAG\b|\bKG\b|Partner", name):
        name = re.sub(r"^(?:Planungs)?[Bb]üros?\s+", "", name)  # „Büro Sack & Partner GmbH“ → „Sack & Partner GmbH“
    rest = satz[m.end("n"):]
    if re.search(r"(?:&|\bu\.|\bund)\s*Co\.?$", name) and (k := re.match(r"\s*KG\b", rest)):
        name, rest = f"{name.rstrip('.')}. KG", rest[k.end():]
    if r := _RECHTSFORM_ENDE.match(name):
        name = r.group(1)  # „Gauss Ingenieurtechnik GmbH mit den Leistungsphasen 1 bis 4“
    name = _ANSCHRIFT.sub("", name).strip(" ,-–")  # „HEN AG Obere Seewiesen 48 71711 Steinheim“
    name = _BETRAG_NACH_NAME.sub("", name).strip(" ,-–")
    # Befund 14.12.2026: Tabellenkopf statt Name („Gewerk Firma Auftragssumme (brutto)“ ratssysteme-allris 152456, „… Summe“
    # ratssysteme-sessionnet 152726; Kopf „Firma, Ort“ vor dem Namen: „Ort Henkel GmbH“ 155532/156833) – bisher erst in
    # ``schema.auftragnehmer_name`` gefiltert
    # fehler1412c (ratssysteme-allris 160625, Bietertabelle „Bieter Ungeprüfte Brutto- Angebotssumme Geprüfte Brutto Angebotssumme
    # Bemerkungen Diaplan GmbH, …“): mehrere Kopfwörter hintereinander. Bis 1412b fiel der Name als „Angebotssumme …“ ganz weg
    # (``schema._AN_PLATZHALTER``), seit dem Streichen von „Angebotssumme“ blieb „Geprüfte Brutto Angebotssumme Bemerkungen Diaplan GmbH“
    # 15.12.2026: nicht „Platz“ allein („Platz Sicherheit GmbH“, doe 40485, ist ein Name; „Platz 1 …“ siehe unten)
    name = re.sub(r"^(?:(?:Ort|Sitz|Anschrift|Auftragssumme|Angebots(?:end)?summe|Summe|(?:Un)?[Gg]eprüfte|Brutto-?|Netto-?|Bemerkung(?:en)?|Rang)\s+)+"
                  r"(?=[A-ZÄÖÜ].*\b" + _RF + r"(?![\wäöü]))", "", name)
    # Befund 15.12.2026: Rang bzw. Platz in der Bietertabelle vor dem Namen („Name und Anschrift Bieter auf Rang 1 TEMSA Deutschland GmbH“,
    # Eberbach, ratssysteme-sessionnet 152610, 155403, 155445, 155540, 155541, 156826; OParl Kirchberg 176752 „… gewichtete Punkte des
    # Bieters Summe der Punkte 1 Raumwandler ARCHITEKTEN PartGmbB“): Kopf bis zur Rangzahl fällt weg. „Platz Sicherheit GmbH“ (ohne Zahl)
    # bleibt
    name = re.sub(r"^(?:\S+\s+){0,5}?(?:Rang|Platz|Punkte)\s*\d{1,2}\.?\s*[:\-–]?\s+(?=[A-ZÄÖÜ0-9])", "", name)
    # Rangzahl einer Bietertabelle allein („Rang Bieter Angebotssumme brutto 1 Life- Holzbau GmbH & Co. KG, Kastellaun“, OParl 176637)
    if re.search(r"\bRang(?:folge)?\b|\bBieter\b", satz):
        name = re.sub(r"^\d{1,2}[.)]?\s+(?=[A-ZÄÖÜ])", "", name)
    if re.fullmatch(r"(?i)" + AN_FELDNAME + r"\s*(?:\(\s*(?:brutto|netto)\s*\)?)?", name):
        return None
    abgeschnitten = ""
    if re.search(r"[A-ZÄÖÜ]", name):
        # ab dem ersten klein geschriebenen Wort, das kein Bindewort ist: „Adler + Retzbach erstellt und“, „Dapp … durch den Ausschuss“
        woerter = name.split()
        # Welle 57 (Schömberg): „das Büro ebök mit …“ – nach „Büro“ zählt auch ein klein geschriebenes Wort zum Namen
        ab = 2 if len(woerter) > 1 and re.fullmatch(r"(?i)\w*büro", woerter[0]) else 1
        for i, w in enumerate(woerter[ab:], start=ab):
            if re.match(r"[a-zäöü]", w) and w not in ("und", "and", "für", "der", "de", "von", "van", "mbH", "gGmbH", "u.", "&") and not re.search(r"[A-Z0-9]", w):
                # Befund 14.12.2026 (OParl-Probelauf): „Kauer in Farbe GmbH“ wurde „Kauer“ mit Ort „Farbe“, „Institut für nachhaltige
                # Energieversorgung GmbH“ „Institut für“: ein einzelnes kleines Wort, dahinter nur noch groß geschriebene Wörter und die
                # Rechtsform, gehört zum Namen („Firma Gebr. Stumpp in Balingen“ ohne Rechtsform wird weiter geteilt)
                if re.fullmatch(r"(?:\s+[A-ZÄÖÜ][\w&+.'\-]*){1,3}\s+" + _RF, " " + " ".join(woerter[i + 1:])):
                    break
                name = " ".join(woerter[:i]).strip(" ,-–")
                abgeschnitten = " " + " ".join(woerter[i:]) + rest  # 10.12.2026: „Firma Gebr. Stumpp in Balingen zu …“
                break
    # Befund 15.12.2026 (ratssysteme-sessionnet 155552, Schwäbisch Gmünd: „… für den Aufbau von der Firma Rosenbauer Deutschland und für
    # die Beladung von der Firma BTL …“ → „Rosenbauer Deutschland und“): ein Name endet nicht auf ein Bindewort
    name = re.sub(r"(?:\s+(?:und|u\.|sowie|&|\+))+$", "", name).strip(" ,-–")
    # Büro ohne Namen („Dem beauftragten Ing. Büro ist …“ → „Ing. Büro“, OParl 176765; „Da das Büro bereits mit …“ → „Büro bereits“,
    # OParl 176947)
    if re.fullmatch(r"(?:Ing(?:enieur)?\.?\s*-?\s*)?[\wäöüß]*[Bb]üro", name) or (
            re.fullmatch(r"[\wäöüß]*[Bb]üro\s+\S+", name) and (_VERB_STATT_NAME.match(name.split()[1]) or _ADVERB.fullmatch(name.split()[1]))):
        return None
    # Lücke des Formulars („Firma ____“, OParl-Probelauf 14.12.2026): nach „Firma“ zählt auch ein klein geschriebener Name, aber keiner
    # ohne zwei Buchstaben in Folge
    if (len(name) < 3 or _NICHT_NAME.match(name) or _VERB_STATT_NAME.match(name) or _NUR_RECHTSFORM.match(name)
            or not (ausdruecklich or re.search(r"[A-ZÄÖÜ]", name)) or not re.search(r"[A-Za-zÄÖÜäöüß]{2}", name) or "___" in name):
        return None
    o = ORT.match(rest)
    if o is None and abgeschnitten and re.match(r"\s+(?:in|aus)\s", abgeschnitten):
        o = ORT.match(abgeschnitten)
    ort = o.group("o").rstrip(".") if o else None
    if ort and ort.endswith("-"):
        # 15.12.2026: Zeilenumbruch im Ort („74535 Mainhardt- Gailsbach“, „53474 Bad Neuenahr- Ahrweiler“) wird zusammengezogen; vor „und“
        # ist es ein Wortteil (Eberbach 152610 „Wilfried Helm GmbH, Straßen- und Tiefbau“), kein Ort
        if (weiter := re.match(r"\s*([A-ZÄÖÜ][\wäöüß\-]*[\wäöüß])", o.group("danach") or "")) is not None:
            ort, o = ort + weiter.group(1), None
        else:
            ort = None
    # 15.12.2026 (Eberbach 156826 „Wilfried Helm GmbH, Lauerskreuz 5, 69437 Neckargerach“): Hausnummer dahinter – Straße ohne Straßenwort
    nummer_danach = bool(o and o.group("danach") and re.fullmatch(r"\s+\d{1,4}\s?[a-z]?,?", o.group("danach")) and not re.match(r"\d{5}", ort or ""))
    if o and (nummer_danach or _STRASSE.search(ort or "") or (o.group("danach") and _STRASSE.search(o.group("danach").strip(" ,.")))):
        ort = None  # „…, Viktoriastraße 12“ bzw. „Todtmooser Straße“: Anschrift, kein Ort
        # fehler1412c: dahinter PLZ und Ort („Diaplan GmbH, Görlitzer Str. 21, 83395 Freilassing“)
        # 15.12.2026: mehrteiliger Ort („23843 Bad Oldesloe“, „66606 St. Wendel“, siehe ``ORTSNAME``)
        # 15.12.2026: auch „…, Unterrauhen 1 in Aulendorf“ (Aulendorf vo 12281: Ort war „Unterrauhen“)
        if (po := re.match(r"\s*,\s*[^,;]{3,60}?\s\d{1,4}\s?[a-z]?(?:\s*[-–/]\s*\d{1,4}\s?[a-z]?)?(?:\s*,\s*(?P<o>\d{5}\s+" + ORTSNAME + r")|\s+in\s+(?!Höhe\b)(?P<o2>"
                            + ORTSNAME + "))", rest)):
            ort = (po.group("o") or po.group("o2")).rstrip(".")
            if ort.endswith("-"):
                weiter = re.match(r"\s*([A-ZÄÖÜ][\wäöüß\-]*[\wäöüß])", rest[po.end():])
                ort = ort + weiter.group(1) if weiter else ort.rstrip("-")
    return name, ort


def _in_saetzen(bereich: str, satz_ok, je_satz: bool = False, trenner: re.Pattern | None = None) -> list[Ergebnis]:
    """Alle Auftragnehmer der Sätze (je Satz die Muster der Reihe nach; ein Name, der in einem längeren schon steckt, zählt nicht).
    ``je_satz``: der Name zählt nur im selben Satz als schon gefunden (Amtsblatt: mehrere Beschlüsse einer Seite an dieselbe Firma,
    Befund 13.12.2026 Ilmenau 037/24/26/BVA und 038/25/26/BVA an Schramm Tiefbau; ``kommunal_amtsblatt.treffer`` prüft dann je
    Beschluss). ``trenner``: weitere Satzgrenzen (``_saetze``)."""
    aus: list[Ergebnis] = []
    kern = lambda x: re.sub(r"[\s\-]+", "", x.lower())  # noqa: E731 - „AS Geo- Umwelt-Technik“ = „AS Geo-Umwelt-Technik“
    for satz in _saetze(bereich, trenner):
        if not satz_ok(satz) or keine_vergabe(satz):
            continue
        for muster in (FIRMA, BUERO, BUERO_GENITIV, RECHTSFORM, AN_ORT):
            for m in muster.finditer(satz):
                n = _name(m, satz)
                if n is None or any((not je_satz or e.satz == satz) and (kern(n[0]) in kern(e.auftragnehmer) or kern(e.auftragnehmer) in kern(n[0]))
                                    for e in aus):
                    continue
                b = BETRAG.search(satz[m.start():] if len(aus) else satz)
                betrag = float(b.group("b").replace(".", "").replace(",", ".")) if b else None
                aus.append(Ergebnis(n[0], n[1], betrag, satz))
    return aus


def alle_auftragnehmer(text: str, titel: str = "") -> list[Ergebnis]:
    """Auftragnehmer aus dem Beschluss(vorschlag): Firma/Büro/Rechtsform im selben Satz wie ein Vergabe-Wort, keine Fördermittel; alle
    (mehrere Lose bzw. Leistungen in einem Punkt: „a) … an die Firma Palm …, b) … an die Firma ALBA …“). Findet sich dort keiner, gilt
    der übrige Text (erste 8.000 Zeichen): mit Vergabe-Titel des Punkts („Mitteilung erfolgter Vergabe“, „Auftragsvergabe …“) oder
    ohne Beschluss-Abschnitt genügt ein Vergabe-Wort im Satz, sonst nur eine eindeutige Entscheidung („Zuschlag … erteilt“, „wurde …
    beauftragt“): im Sachverhalt stehen auch unterlegene Bieter. Titel mit Ermächtigung, Vorbereitung, Fördermitteln oder Aufhebung
    sind keine Vergabe (Regeln V2 der Recherche-Sitzung)."""
    if titel and AUS_TITEL.search(titel):
        return []
    t = fliesstext(text)
    abschnitte = [m.group(1) for m in BESCHLUSS.finditer(t)]
    aus: list[Ergebnis] = []
    for a in abschnitte:
        for e in _in_saetzen(a, VERB.search):
            k = re.sub(r"[\s\-]+", "", e.auftragnehmer.lower())
            if not any(k in re.sub(r"[\s\-]+", "", x.auftragnehmer.lower()) or re.sub(r"[\s\-]+", "", x.auftragnehmer.lower()) in k for x in aus):
                aus.append(e)
    if aus:
        return aus
    # Befund 17.12.2026 (Komm.ONE Buchen vo 5013, „Beschlussempfehlung: Eine Beschlussempfehlung und der Vergabevorschlag werden im Rahmen
    # der Sitzung vorgetragen.“): der Gewinner steht noch nicht fest. Im Sachverhalt las der Vergabe-Titel sonst einen Abstimmungspartner
    # („… mit Vertretern der BRN-Busverkehr, Rhein-Neckar GmbH und den kommunalen Beauftragten …“)
    if any(VORSCHLAG_IN_SITZUNG.search(a) for a in abschnitte):
        return []
    locker = not abschnitte or bool(titel and TITEL_VERGABE.search(titel))
    if not locker:
        return _in_saetzen(t[:8000], ENTSCHEIDUNG.search)
    # Befund 10.12.2026 (Dötlingen, „Beschaffung von zwei Hilfeleistungslöschfahrzeugen …; hier: Änderung des Ratsbeschlusses“): im
    # Sachverhalt „Allerdings wurde von Firma PREWITA … empfohlen, … ein Tanklöschfahrzeug … zu beschaffen“ – der Berater, kein
    # Auftragnehmer. Außerhalb des Beschlusses genügt „beschaffen“ allein nur unter einem ausdrücklichen Vergabe-Titel; sonst braucht der
    # Satz eine Entscheidung („beschließt“, „stimmt … zu“). Stichprobe über 896 Ratssystem-Zeilen: so fielen außerdem Edewecht (Dräger,
    # „sind … zu beschaffen“), Möckmühl (Ausschreibung „über die Firma RFB“), Schömberg (Leasing-Angebot) und Hoppegarten („geliefert“)
    stark = bool(titel and TITEL_VERGABE.search(_TITEL_BESCHAFFUNG.sub(" ", titel)))
    return _in_saetzen(t[:8000], VERB.search if stark else _vergabe_satz)


VORSCHLAG_IN_SITZUNG = re.compile(r"(?:(?:Vergabe|Beschluss)vorschlag\w*|Beschlussempfehlung)\b[^.]{0,120}?\b(?:(?:in|im\s+Rahmen)\s+der\s+\w*[Ss]itzung\s+"
                                  r"(?:vorgetragen|vorgestellt|bekannt\s*gegeben|nachgereicht|vorgelegt)|als\s+Tischvorlage|nachgereicht)", re.I)
_TITEL_BESCHAFFUNG = re.compile(r"\b(?:ersatz)?beschaffung\s+(?:eines|einer|von|der|des)\b", re.I)
_ENTSCHEIDUNG_BESCHAFFUNG = re.compile(r"beschlie(?:ß|ss)t|beschlossen|\bstimm(?:t|en)\b.{0,250}?\bzu\b|zugestimmt", re.I)


def _vergabe_satz(satz: str) -> bool:
    """Vergabe-Wort im Satz; ist es nur „beschaffen“/„Beschaffung“, auch eine Entscheidung (Rückfall ohne Vergabe-Titel)."""
    verben = {m.group(0).lower() for m in VERB.finditer(satz)}
    if verben and all(v.startswith(("beschaff", "anschaff")) for v in verben):
        return bool(_ENTSCHEIDUNG_BESCHAFFUNG.search(satz))
    return bool(verben)


def auftragnehmer(text: str, titel: str = "") -> Ergebnis | None:
    """Der erste Auftragnehmer (``alle_auftragnehmer``); None = keine Vergabe mit genanntem Auftragnehmer."""
    e = alle_auftragnehmer(text, titel)
    return e[0] if e else None


# --- Sammel-Bekanntgaben (Welle 61) ------------------------------------------------------------------------------------

# „Bekanntgabe der in nicht öffentlicher Sitzung gefassten Beschlüsse (vom 22.10.2026)“
SAMMEL = re.compile(r"bekanntgabe\b.{0,60}?\bnicht\s*-?\s*öffentliche[nr]?\s+sitzung(?:en)?\b.{0,40}?\bgefasste[nr]?\s+beschl", re.I | re.S)
SAMMEL_SEITEN = 60  # Bekanntgaben des Stadtrats können lang sein; die Blöcke stehen über das ganze PDF verteilt
# Block-Anfang: Zeile „zu 12.2“ (auch „zu TOP 12.2:“, „zu Ö 12.2“); auf derselben Zeile höchstens der Anfang des Gegenstands.
# Kein Betrag („zu 2.317.137,99 €“) und kein Satzrest („zu 5 Jahren“)
_BLOCK = re.compile(r"^[ \t]*zu[ \t]+(?:TOP[ \t]+)?(?:[ÖN][ \t]*)?(?P<nr>\d{1,3}(?:\.\d{1,3}){0,3})(?![\d,.])[ \t]*:?[ \t]*"
                    r"(?P<rest>(?:(?:Vergabe|Beschluss|Auftrag|Zuschlag)[^\n]*)?)[ \t]*$", re.M | re.I)
# Somacos-Kasten am Rand der ersten Seite („TOP: 5.1 Vorlagen-Nummer: … Datum: … Verfasser: … Plandatum:“): landet im Text mitten
# im ersten Block
_INFOKASTEN = re.compile(r"(?m)^[ \t]*TOP:[ \t]*\n(?:[^\n]*\n){0,24}?[ \t]*Plandatum:[^\n]*(?:\n|$)")
# Unterschrift am Ende („____ Dr. … Ausschussvorsitzender“); nicht der Strich vor „Beschluss:“ im Block
_UNTERSCHRIFT = re.compile(r"\n[ \t]*_{8,}[ \t]*\n(?![ \t]*Beschluss)(?:[^\n]{0,80}\n?){0,4}\s*$")
# Vergabe-Wort im Beschluss eines Blocks: enger als ``VERB`` („der durch die HWS GmbH zu beauftragende Anteil“ ist kein Auftrag)
_SAMMEL_VERB = re.compile(r"Zuschl[aä]ge?\b|\bvergeb|\bvergibt|\bvergab|\bbeauftragt\b|\bzu\s+beauftragen\b|\bAuftrag\b.{0,80}?\berteil", re.I)
# Vergabenummer am Anfang des Gegenstands („FB 66-B-2026-005 - Stadt Halle (Saale) - …“, „FB 24.1-L-03/2026: …“)
_REFERENZ = re.compile(r"^(?:[A-ZÄÖÜ]{1,6}\s+)?\d[\w./]*(?:-[\w./]+)+")


@dataclass(frozen=True)
class Block:
    nummer: str  # TOP der nicht öffentlichen Sitzung („12.2“)
    kopf: str  # Gegenstand („Vergabebeschluss: FB 66-B-2026-005 - Stadt Halle (Saale) - …“)
    vorlage: str | None  # Vorlage der nicht öffentlichen Sitzung („VIII/2026/02991“)
    beschluss: str  # Beschlusstext
    text: str  # der ganze Block (Volltext)
    beschluss_zeilen: tuple[str, ...] = ()  # Beschluss zeilenweise (Anschriftenliste bei Rahmenvereinbarungen mit mehreren Partnern)


def ist_sammel(p: Punkt) -> bool:
    """Öffentliche Sammel-Bekanntgabe mit Vorlage bzw. Dokument (der Oberpunkt ohne Vorlage zählt nicht)."""
    return p.oeffentlich and bool(SAMMEL.search(p.titel)) and bool(p.vo_url or p.dateien)


def sammel_bloecke(text: str) -> list[Block]:
    """Blöcke „zu <Nummer>“ einer Sammel-Bekanntgabe (Text des PDF); Einleitung davor fällt weg. Doppelte Nummern (Bekanntgabe
    zweier Sitzungen) bekommen „_2“ usw."""
    t = _INFOKASTEN.sub("\n", text.replace("\xa0", " "))
    marken = list(_BLOCK.finditer(t))
    aus: list[Block] = []
    gezaehlt: dict[str, int] = {}
    for i, m in enumerate(marken):
        roh = t[m.start(): marken[i + 1].start() if i + 1 < len(marken) else len(t)]
        if i + 1 == len(marken):
            roh = _UNTERSCHRIFT.sub("\n", roh)
        inhalt = m.group("rest") + "\n" + roh[m.end() - m.start():]
        teile = re.split(r"(?m)^[ \t]*Beschluss(?:text)?[ \t]*:[ \t]*", inhalt, maxsplit=1)
        kopf_roh, beschluss = (teile[0], teile[1]) if len(teile) == 2 else (inhalt, inhalt)
        v = re.search(r"\bVorlage\s*:\s*(\S+)", kopf_roh)
        kopf = fliesstext(re.sub(r"_{5,}", " ", kopf_roh[:v.start()] if v else kopf_roh))
        nr = m.group("nr")
        gezaehlt[nr] = gezaehlt.get(nr, 0) + 1
        if gezaehlt[nr] > 1:
            nr = f"{nr}_{gezaehlt[nr]}"
        zeilen = [z.strip() for z in roh.split("\n")]
        aus.append(Block(nr, kopf, v.group(1) if v else None, fliesstext(beschluss),
                         "\n".join(z for z in zeilen if z and not re.fullmatch(r"_{5,}", z)),
                         tuple(z.strip() for z in beschluss.split("\n") if z.strip())))
    return aus


_STRASSE_ZEILE = re.compile(r"^[A-ZÄÖÜ][\wäöüß.\- ]*?(?:straße|strasse|str\.|weg|platz|allee|gasse|ring|damm|ufer|chaussee|markt)\s*\d+\s*[a-z]?$", re.I)
_PLZ_ZEILE = re.compile(r"^(?:D-)?\d{5}\s+[A-ZÄÖÜ]")


def _anschriftenliste(zeilen: Iterable[str], satz: str) -> list[Ergebnis]:
    """„… an die Unternehmen: Pro Altura Inh. Hannes Proft / Industriestraße 28 / 04229 Leipzig / Fa. Hoenow-Baumservice GbR / …“
    (Stadtrat Halle 25.11.2026): je Name eine Zeile vor Straße und PLZ/Ort."""
    z = list(zeilen)
    aus: list[Ergebnis] = []
    for i in range(len(z) - 2):
        if _STRASSE_ZEILE.match(z[i + 1]) and _PLZ_ZEILE.match(z[i + 2]) and not _PLZ_ZEILE.match(z[i]) and not _STRASSE_ZEILE.match(z[i]):
            name = re.sub(r"^(?:Firma|Fa\.)\s+", "", z[i]).strip(" ,;")
            if len(name) >= 3 and re.search(r"[A-ZÄÖÜa-zäöü]{2}", name) and not name.endswith(":") and name not in [e.auftragnehmer for e in aus]:
                aus.append(Ergebnis(name, z[i + 2].strip(" ,;"), None, satz))
    return aus


# Befund 17.12.2026 (Halle-RIS, Nacht 16./17.12.): Lose bzw. Partner je Zeile – „Los 3:“ / „Nagel Landschaftspflege GmbH, Landsberg“ /
# „40.273,35 €“ (184379: von fünf Unternehmen blieben zwei), „Los 2:“ / „Lendex Security and Consulting GmbH, Kirchplatz 8, 08451
# Crimmitschau“ (184356), Mehr-Partner-Rahmenvereinbarung „Black Knight GmbH, Hamburger Straße 3, 04129 Leipzig“ je Zeile (184382: dort
# wurde „08451 Crimmitschau HMS Gruppe GmbH & Co. KG“ mit Ort „Alter“ gelesen). „Halle“ / „(Saale)“ über zwei Zeilen gehört zusammen
_LOS_MARKE = re.compile(r"^Los\s+\d{1,3}\s*:\s*(?P<rest>.*)$")
_ANSCHRIFT_ZEILE = re.compile(r"^(?P<n>[^,]{3,120}),\s*[^,]{3,60}?\s\d{1,4}\s?[a-z]?(?:\s*[-–/]\s*\d{1,4}\s?[a-z]?)?,\s*(?P<o>(?:D-)?\d{5}\s+\S.*)$")


def _zeilenliste(zeilen: Iterable[str], satz: str) -> list[Ergebnis]:
    """Unternehmen je Zeile hinter „Los n:“ („Name, Ort“ bzw. „Name, Straße, PLZ Ort“, Betrag dahinter oder auf der nächsten Zeile)
    oder als Anschrift in einer Zeile („Name, Straße Nr, PLZ Ort“); je Name einmal (siehe oben)."""
    z = [x for x in zeilen if x]
    aus: list[Ergebnis] = []
    for i, zeile in enumerate(z):
        nach = i + 1
        if (lm := _LOS_MARKE.match(zeile)) is not None:
            eintrag = lm.group("rest").strip()
            if not eintrag and i + 1 < len(z):
                eintrag, nach = z[i + 1], i + 2
        elif _ANSCHRIFT_ZEILE.match(zeile):
            eintrag = zeile
        else:
            continue
        if nach < len(z) and re.fullmatch(r"\([A-ZÄÖÜ][\wäöüß.\-]+\)", z[nach]):
            eintrag = f"{eintrag} {z[nach]}"  # „06112 Halle“ / „(Saale)“
        eintrag = _BETRAG_NACH_NAME.sub("", eintrag).strip(" ,;")
        teile = [t.strip() for t in eintrag.split(",")]
        if len(teile) < 2:
            continue
        name = re.sub(r"^(?:Firma|Fa\.)\s+", "", teile[0])
        plz_ort = next((t for t in teile[1:] if re.match(r"(?:D-)?\d{5}\s+[A-ZÄÖÜ]", t)), None)
        ort = plz_ort or (teile[1] if len(teile) == 2 and re.fullmatch(ORTSNAME, teile[1]) else None)
        if ort is None or len(name) < 3 or not re.search(r"[A-Za-zÄÖÜäöüß]{2}", name) or _NICHT_NAME.match(name) or _STRASSE_ZEILE.match(name):
            continue
        if name not in [e.auftragnehmer for e in aus]:
            aus.append(Ergebnis(name, ort, None, satz))
    return aus


# Befund 17.12.2026 (Halle-RIS 184350 AWO SPI „Los 1 … 279.984,61 € … Los 2 … 65.364,97 € … Die Gesamtbruttosumme beträgt 345.349,58 €“,
# 184371 Telekom „Die Gesamtauftragssumme für die o. g. Lose beträgt 1.151.672,11 €“): ein Unternehmen für mehrere Lose – der Wert war
# der erste Betrag (Los 1). Nennt der Beschluss die Gesamtsumme ausdrücklich („… beträgt …“), gilt sie. Nicht „erhöht sich die
# Gesamtauftragssumme … von bisher … auf …“ (Nachtrag 184349: der Wert ist der des Nachtrags)
_GESAMTSUMME = re.compile(r"Gesamt(?:brutto|netto|auftrags)?summe\b[^€]{0,80}?\bbeträgt\s+(?P<b>\d{1,3}(?:\.\d{3})*(?:,\d{1,2})?)\s*(?:€|EUR\b|Euro\b)")


def gesamtsumme(beschluss: str, betrag: float | None) -> float | None:
    """Ausdrücklich genannte Gesamtsumme des Beschlusses (siehe oben), sonst ``betrag``."""
    if (m := _GESAMTSUMME.search(beschluss)) is not None:
        return float(m.group("b").replace(".", "").replace(",", "."))
    return betrag


def block_titel(b: Block) -> str:
    """Gegenstand des Blocks ohne vorangestelltes „Vergabebeschluss:“."""
    return re.sub(r"^(?:Vergabe)?beschluss\s*:\s*", "", b.kopf, flags=re.I).strip() or b.kopf


def block_referenz(b: Block) -> str | None:
    """Vergabenummer am Anfang des Gegenstands (mindestens zwei Zahlengruppen), sonst die Vorlage der nicht öffentlichen Sitzung."""
    m = _REFERENZ.match(block_titel(b))
    if m and len(re.findall(r"\d+", m.group(0))) >= 2:
        return m.group(0).rstrip(".,:;-/")
    return b.vorlage


def sammel_auftragnehmer(b: Block) -> list[Ergebnis]:
    """Auftragnehmer eines Blocks: Gegenstand nach Vergabe (ausdrücklich „Vergabe…“ oder ``KANDIDAT`` ohne ``KEIN_KANDIDAT``) bzw.
    „Zuschlag“ im Beschluss, kein Ausschluss-Titel (``AUS_TITEL``); im Beschluss die Sätze mit Zuschlag/Vergabe/Beauftragung."""
    titel = block_titel(b)
    vergabe = re.match(r"\s*(?:Vergabe|Auftragsvergabe|Zuschlag)", b.kopf, re.I) or (KANDIDAT.search(b.kopf) and not KEIN_KANDIDAT.search(b.kopf))
    if not (vergabe or re.search(r"Zuschl[aä]g", b.beschluss)) or AUS_TITEL.search(titel):
        return []
    # Mehrere Partner als Anschriftenliste (Name / Straße / PLZ Ort): vollständiger als die Sätze; der Satz mit dem Vergabe-Wort gilt
    # als Beschluss
    satz = next((s for s in _saetze(b.beschluss) if _SAMMEL_VERB.search(s)), None)
    zeilen = _zeilenliste(b.beschluss_zeilen, satz[:600]) if satz else []
    if len(zeilen) >= 2:
        return zeilen
    liste = _anschriftenliste(b.beschluss_zeilen, satz[:600]) if satz else []
    if len(liste) >= 2:
        return liste
    return _in_saetzen(b.beschluss[:8000], _SAMMEL_VERB.search) or liste


# --- Parser ------------------------------------------------------------------------------------------------------------


def bekanntmachung_aus_datei(rohdaten: bytes, abgerufen_am: datetime, veroeffentlicht_am: datetime | None = None, *, kennung: str = KENNUNG,
                             nach_host: dict[str, Stelle] | None = None, **_) -> Bekanntmachung:
    """``kennung``/``nach_host``: andere Quelle mit eigener Liste (17.12.2026, ``ratssysteme-kommone``). Auftraggeber ist bei
    ``Stelle.mandant`` der Mandant aus ``eintrag.json`` (Kalenderzeile), sonst ``Stelle.name``."""
    meta, pdf, top = entbuendeln(rohdaten)
    stelle = (NACH_HOST if nach_host is None else nach_host).get(meta["host"])
    if stelle is None:
        raise ValueError(f"{kennung}: {meta['host']} ist keine angebundene Stelle")
    if stelle.mandant and meta.get("mandant"):
        stelle = replace(stelle, name=meta["mandant"])
    if meta.get("block"):
        return _bekanntmachung_block(rohdaten, meta, pdf, stelle, abgerufen_am, kennung)
    titel = meta["titel"]
    text = text_des_eintrags(pdf, top)
    alle = alle_auftragnehmer(text, titel)
    if not alle:
        raise ValueError(f"{kennung}: {meta['quell_id']} ohne Auftragnehmer im Beschluss(vorschlag)")
    e = alle[0]
    kopf = [f"Beauftragtes Unternehmen: {x.auftragnehmer}" + (f", {x.ort}" if x.ort else "") for x in alle]
    kopf += [f"Beschluss: {s}" for s in dict.fromkeys(x.satz for x in alle)]
    if meta.get("vorschlag"):
        # 20.12.2026 (Komm.ONE, Vorlagensuche): nur die Vorlage ist bekannt, nicht der Beschluss
        kopf.insert(0, "Vorschlag der Verwaltung aus der Sitzungsvorlage; ob das Gremium zugestimmt hat, ist nicht geprüft.")
        sitzung = " am ".join(x for x in (meta.get("gremium"), date.fromisoformat(meta["sitzung"]).strftime("%d.%m.%Y") if meta.get("sitzung") else None) if x)
        kopf += [", ".join(x for x in (f"Vorgesehene Sitzung: {sitzung}" if sitzung else None, f"Vorlage {meta['vo_nr']}" if meta.get("vo_nr") else None) if x)]
        kopf = [k for k in kopf if k]
    else:
        kopf += [
            f"Sitzung: {meta['gremium']} am {date.fromisoformat(meta['sitzung']).strftime('%d.%m.%Y')}, Tagesordnungspunkt {meta['nummer']}"
            + (f", Vorlage {meta['vo_nr']}" if meta.get("vo_nr") else "")]
    volltext = "\n".join(kopf) + ("\n\n" + text.strip() if text.strip() else "")
    ordnung = h.vergabeordnung(fliesstext(text)[:3000])
    return h.bekanntmachung(
        rohdaten,
        quelle=kennung,
        quell_id=meta["quell_id"],
        quell_url=meta.get("vo_url") or meta["sitzung_url"],
        abgerufen_am=abgerufen_am,
        bekanntmachungsart=_V,
        titel=titel,
        auftraggeber_name=stelle.name,
        referenznummer=meta.get("vo_nr"),
        vergabeordnung=ordnung,
        auftragsart=wb._auftragsart(ordnung, titel, e.satz),
        auftragswert=e.betrag if len(alle) == 1 else None,  # mehrere Aufträge: kein gemeinsamer Wert
        veroeffentlicht_am=None,  # Sitzungstag = Beschluss, keine Veröffentlichung (steht im Volltext)
        volltext=volltext,
        volltext_quelle="pdf" if pdf else "seite",
        bundesland=stelle.land,
        land="DE",
    )


def _bekanntmachung_block(rohdaten: bytes, meta: dict, pdf: bytes | None, stelle: Stelle, abgerufen_am: datetime,
                          kennung: str = KENNUNG) -> Bekanntmachung:
    """Ein Block einer Sammel-Bekanntgabe (Welle 61): Titel = Gegenstand, Volltext = der Block. Kein Veröffentlichungsdatum (der Tag
    der Bekanntgabe-Sitzung und der Beschlusstag stehen im Volltext, Nutzerentscheidung 05.12.2026)."""
    if pdf is None:
        raise ValueError(f"{kennung}: {meta['quell_id']} ohne Bekanntgabe-PDF")
    b = next((x for x in sammel_bloecke(pdf_text(pdf, SAMMEL_SEITEN)) if x.nummer == meta["block"]), None)
    if b is None:
        raise ValueError(f"{kennung}: {meta['quell_id']}: Block „zu {meta['block']}“ nicht im PDF")
    alle = sammel_auftragnehmer(b)
    if not alle:
        raise ValueError(f"{kennung}: {meta['quell_id']} ohne Auftragnehmer im Beschluss")
    e, titel = alle[0], block_titel(b)
    vom = re.search(r"\bvom\s+(\d{1,2}\.\d{1,2}\.\d{4})", meta.get("bekanntgabe_titel") or "")
    kopf = [f"Beauftragtes Unternehmen: {x.auftragnehmer}" + (f", {x.ort}" if x.ort else "") for x in alle]
    kopf += [f"Beschluss: {s}" for s in dict.fromkeys(x.satz for x in alle)]
    kopf += [f"Beschluss in nicht öffentlicher Sitzung" + (f" vom {vom.group(1)}" if vom else "")
             + f", Tagesordnungspunkt {b.nummer.split('_')[0]}" + (f", Vorlage {b.vorlage}" if b.vorlage else ""),
             f"Bekanntgabe: {meta['gremium']} am {date.fromisoformat(meta['sitzung']).strftime('%d.%m.%Y')}, Tagesordnungspunkt "
             f"{meta['nummer']}" + (f", Vorlage {meta['vo_nr']}" if meta.get("vo_nr") else "")]
    volltext = "\n".join(kopf) + "\n\n" + b.text
    ordnung = h.vergabeordnung(b.beschluss[:3000])
    return h.bekanntmachung(
        rohdaten,
        quelle=kennung,
        quell_id=meta["quell_id"],
        quell_url=meta.get("vo_url") or meta["sitzung_url"],
        abgerufen_am=abgerufen_am,
        bekanntmachungsart=_V,
        titel=titel,
        auftraggeber_name=stelle.name,
        referenznummer=block_referenz(b),
        vergabeordnung=ordnung,
        auftragsart=wb._auftragsart(ordnung, titel, e.satz),
        auftragswert=gesamtsumme(b.beschluss, e.betrag) if len(alle) == 1 else None,  # mehrere Lose/Auftragnehmer: kein gemeinsamer Wert
        veroeffentlicht_am=None,
        volltext=volltext,
        volltext_quelle="pdf",
        bundesland=stelle.land,
        land="DE",
    )


# --- Adapter -----------------------------------------------------------------------------------------------------------


def _monate(bis: date, start: tuple[int, int] = START) -> list[tuple[int, int]]:
    j, m = start
    aus = []
    while (j, m) <= (bis.year, bis.month):
        aus.append((j, m))
        j, m = (j + 1, 1) if m == 12 else (j, m + 1)
    return aus


def monat_schluessel(stelle: Stelle, jahr: int, monat: int) -> str:
    return f"{stelle.host}/monat/{jahr:04d}-{monat:02d}"


def monat_abgeschlossen(jahr: int, monat: int, heute: date) -> bool:
    """Ein Monat ist abgeschlossen, wenn er ``MONAT_FERTIG_NACH`` vorbei ist (Sitzungen werden nicht mehr nachgetragen)."""
    ende = date(jahr + (monat == 12), monat % 12 + 1, 1)  # erster Tag des Folgemonats
    return heute >= ende + MONAT_FERTIG_NACH


class RatssystemeAdapter(h.ListenAdapter):
    """Monat → Sitzungen (Auftrag je Sitzung) → Vergabe-Punkte mit Auftragnehmer (je Punkt eine Rohdatei)."""

    kennung = KENNUNG
    datei_endung = "zip"
    liste_sortiert = False
    abschnitte_einzeln = True
    # Eine Sitzung ohne Vergabe ist erledigt (kein „leer“, das jede Nacht neu geladen würde)
    leer_ist_fertig = True
    # 18.12.2026: Tagesbudget eines Hosts (Köln, ``sperren.TAGESBUDGET``) verbraucht: nur dessen Sitzungen bleiben offen, der Lauf
    # geht mit den übrigen Systemen weiter (``lauf.crawl``)
    tagesbudget_je_host = True
    # 17.12.2026: eigene Liste und erster Monat (``ratssysteme_kommone.KommoneAdapter`` liest Komm.ONE); None: ``STELLEN``/``START``
    # des Moduls, beim Aufruf gelesen
    stellen: tuple[Stelle, ...] | None = None
    start: tuple[int, int] | None = None

    def __init__(self, *a, **k) -> None:
        super().__init__(*a, **k)
        self._gruppe_zuletzt: dict[str, float] = {}
        self._gesehen: set[str] = set()  # Vorlagen dieses Laufs (Ausschuss und Rat)
        self._status = None
        self._fertig: set[str] = set()  # erledigte Sitzungen und Monate
        self._eigene_nach_host = {s.host: s for s in self.stellen} if self.stellen is not None else None

    @property
    def _nach_host(self) -> dict[str, Stelle]:
        eigene = getattr(self, "_eigene_nach_host", None)  # Tests bauen den Adapter auch ohne ``__init__``
        return NACH_HOST if eigene is None else eigene

    def _liste(self) -> tuple[Stelle, ...]:
        return STELLEN if self.stellen is None else self.stellen

    def _stelle(self, url: str) -> Stelle:
        return stelle_der_url(url, self.stellen)

    def _get(self, url: str):
        """Abruf über den Abrufer (Abstand je Host, robots.txt); zusätzlich Abstand über alle Hosts derselben Gruppe."""
        stelle = self._stelle(url)
        if stelle.gruppe:
            uhr = getattr(self.abrufer, "uhr", time.monotonic)
            rest = self.abrufer.mindestabstand - (uhr() - self._gruppe_zuletzt.get(stelle.gruppe, -1e9))
            if rest > 0:
                getattr(self.abrufer, "schlafen", time.sleep)(rest)
            self._gruppe_zuletzt[stelle.gruppe] = uhr()
        return self.abrufer.get(url)

    def abschnitte(self) -> Iterable[str | None]:
        # Monat für Monat über alle Stellen: aufeinanderfolgende Anfragen gehen an verschiedene Server
        self._nachholen: list[str] = []
        self._letzter_versuch: set[str] = set()
        monate = _monate(h.heute_berlin()) if self.start is None else _monate(h.heute_berlin(), self.start)
        yield from [monats_url(s, j, m) for j, m in monate for s in self._liste()]
        # Befund 15.12.2026 (Nachtlauf 14.12.): digitalfabrix-Kalender, die auch nach der Pause 404 melden, ein letztes Mal am Ende
        while self._nachholen:
            abschnitt = self._nachholen.pop(0)
            self._letzter_versuch.add(abschnitt)
            yield abschnitt

    def seiten(self, abschnitt: str | None, modus: Modus, seit: date | None) -> Iterator[list[h.Eintrag]]:
        stelle = self._stelle(abschnitt)
        q = parse_qs(urlsplit(abschnitt).query)
        jahr, monat = int(q["__cjahr"][0]), int(q["__cmonat"][0])
        schluessel = monat_schluessel(stelle, jahr, monat)
        if schluessel in self._fertig:
            yield []  # Monat abgeschlossen und alle Sitzungen gelesen: kein Abruf mehr (Nachtlauf 06.12.2026: Listen fraßen das Zeitbudget)
            return
        antwort = self._get(abschnitt)
        if antwort.status_code == 404 and stelle.host.endswith(".digitalfabrix.de"):
            getattr(self.abrufer, "schlafen", time.sleep)(WIEDERHOLEN_NACH_404)
            antwort = self._get(abschnitt)
            # Befund 15.12.2026: Fürstenfeldbruck Dezember blieb im Nachtlauf 14.12. auch nach 60 s bei 404 (am Vormittag 200):
            # nicht gleich als Fehler werten, sondern ans Ende des Laufs stellen (``abschnitte``); scheitert auch das, Fehler wie bisher
            nachholen = getattr(self, "_nachholen", None)
            if antwort.status_code == 404 and nachholen is not None and abschnitt not in self._letzter_versuch:
                nachholen.append(abschnitt)
                yield []
                return
        h.antwort_pruefen(antwort, f"Kalender {abschnitt}")
        heute = h.heute_berlin()
        vergangen = [s for s in sitzungen(antwort.content, abschnitt, stelle.mandant) if s.tag < heute and self._sitzung_lesen(s)]
        if self._status is not None and monat_abgeschlossen(jahr, monat, heute) and all(
                f"{stelle.host}/si/{s.ksinr}" in self._fertig for s in vergangen):
            self._status.fortschritt_setzen(self.kennung, schluessel, "fertig", 0)
            self._fertig.add(schluessel)
        yield [h.Eintrag(schluessel=f"{stelle.host}/si/{s.ksinr}",
                         daten={"host": stelle.host, "ksinr": s.ksinr, "tag": s.tag.isoformat(), "gremium": s.gremium,
                                "url": sitzungs_url(stelle, s.ksinr), "quell_id_aus_detail": True,
                                **({"mandant": s.mandant} if s.mandant else {})})
               for s in vergangen]

    def _sitzung_lesen(self, s: Sitzung) -> bool:
        """Ob eine Sitzung des Kalenders gelesen wird (Komm.ONE: nicht die Mandanten, die eine andere Stelle schon liest)."""
        return True

    def list(self, status, modus, seit=None) -> Iterator[Auftrag]:
        self._status = status
        self._fertig = set(status.fertige_schluessel(self.kennung))
        self._gesehen = set(status.quell_ids((self.kennung,)))
        yield from super().list(status, modus, seit)

    def fetch(self, auftrag: Auftrag) -> list[Rohdatei]:
        d = auftrag.daten
        antwort = self._get(d["url"])
        h.antwort_pruefen(antwort, f"Sitzung {auftrag.schluessel}")
        aus = []
        stelle = self._nach_host[d["host"]]
        for p in punkte(antwort.content, d["url"]):
            if stelle.sammel and ist_sammel(p):
                aus += self._sammel_rohdateien(d, p, self._gesehen)
                continue
            if not ist_kandidat(p):
                continue
            qid = self._qid(d, p)
            if qid in self._gesehen:
                continue
            self._gesehen.add(qid)
            if (roh := self._rohdatei(d, p)) is not None:
                aus.append(roh)
        return aus

    def _qid(self, d: dict, p: Punkt) -> str:
        host = self._nach_host[d["host"]].host
        return f"{host}/vo/{p.kvonr}" if p.kvonr else f"{host}/si/{d['ksinr']}/{p.nummer.replace(' ', '')}"

    def _rohdatei(self, d: dict, p: Punkt) -> Rohdatei | None:
        """TOP-Seite und Vorlage-PDF eines Kandidaten; None, wenn die Regeln keinen Auftragnehmer finden."""
        stelle, qid = self._nach_host[d["host"]], self._qid(d, p)
        top = None
        if p.to_url:  # TOP-Seite mit Beschlusstext
            a = self._get(p.to_url)
            h.antwort_pruefen(a, f"TOP {qid}")
            top = a.content
        dateien = list(p.dateien)
        if not dateien and p.vo_url:  # die Zeile nennt keine Dokumente: die der Vorlagenseite
            a = self._get(p.vo_url)
            h.antwort_pruefen(a, f"Vorlage {qid}")
            dateien = dateien_der_seite(a.content, p.vo_url)
        datei, pdf = vorlage_datei(dateien), None
        if datei:
            a = self._get(datei)
            h.antwort_pruefen(a, f"Dokument {qid}")
            pdf = a.content if a.content[:5] == b"%PDF-" else None
        if (pdf is None and top is None) or auftragnehmer(text_des_eintrags(pdf, top), p.titel) is None:
            return None  # kein Auftragnehmer im Beschluss(vorschlag): keine Bekanntmachung
        meta = {"quell_id": qid, "host": stelle.host, "titel": p.titel, "nummer": p.nummer, "vo_nr": p.vo_nr, "vo_url": p.vo_url,
                "to_url": p.to_url, "datei_url": datei, "sitzung": d["tag"], "gremium": d["gremium"], "sitzung_url": d["url"],
                **({"mandant": d["mandant"]} if d.get("mandant") else {})}
        return Rohdatei(quell_id=qid, version=1, inhalt=buendel(meta, pdf, top), dateiname=self.dateiname(qid),
                        quell_url=p.vo_url or d["url"], tag=date.fromisoformat(d["tag"]))

    def _sammel_rohdateien(self, d: dict, p: Punkt, gesehen: set[str] | None) -> list[Rohdatei]:
        """Sammel-Bekanntgabe (Welle 61): Vorlage-PDF in Blöcke teilen, je Block mit Auftragnehmer eine Rohdatei (Quell-ID der Vorlage
        bzw. des Punkts plus Block-Nummer). ``gesehen``: Quell-IDs, die übergangen und ergänzt werden (None: alle, Golden-Prüfung)."""
        stelle, basis = self._nach_host[d["host"]], self._qid(d, p)
        dateien = list(p.dateien)
        if not dateien and p.vo_url:
            a = self._get(p.vo_url)
            h.antwort_pruefen(a, f"Vorlage {basis}")
            dateien = dateien_der_seite(a.content, p.vo_url)
        datei = vorlage_datei(dateien)
        if not datei:
            return []
        a = self._get(datei)
        h.antwort_pruefen(a, f"Dokument {basis}")
        if a.content[:5] != b"%PDF-":
            return []
        pdf, aus = a.content, []
        for b in sammel_bloecke(pdf_text(pdf, SAMMEL_SEITEN)):
            qid = f"{basis}/{b.nummer}"
            if (gesehen is not None and qid in gesehen) or not sammel_auftragnehmer(b):
                continue
            if gesehen is not None:
                gesehen.add(qid)
            meta = {"quell_id": qid, "host": stelle.host, "titel": block_titel(b), "block": b.nummer, "bekanntgabe_titel": p.titel,
                    "nummer": p.nummer, "vo_nr": p.vo_nr, "vo_url": p.vo_url, "to_url": p.to_url, "datei_url": datei, "sitzung": d["tag"],
                    "gremium": d["gremium"], "sitzung_url": d["url"], **({"mandant": d["mandant"]} if d.get("mandant") else {})}
            aus.append(Rohdatei(quell_id=qid, version=1, inhalt=buendel(meta, pdf), dateiname=self.dateiname(qid),
                                quell_url=p.vo_url or d["url"], tag=date.fromisoformat(d["tag"])))
        return aus

    def einzel_laden(self, qid: str, version: int | None = None) -> tuple[bytes, str]:
        """Golden-Prüfung (Nachtlauf 06.12.2026: ohne sie lud die Prüfung die Vorlagenseite statt des Bündels, 0 von 24): Beratungen der
        Vorlage (``vo0053``) → Sitzungen ab der ältesten (wie im Lauf, der die erste Beratung nimmt) → Punkt mit der Vorlage →
        dieselbe Rohdatei wie im Lauf. Nur Quell-IDs mit Vorlage."""
        m = QUELL_ID.match(qid)
        if m is None or m["art"] != "vo":
            raise ValueError(f"{self.kennung}: Golden-Prüfung nur für Quell-IDs mit Vorlage, nicht {qid!r}")
        stelle = self._nach_host[m["host"]]
        kvonr, _, block = m["nr"].partition("/")  # Welle 61: Block einer Sammel-Bekanntgabe „<kvonr>/<Nummer>“
        url = f"{stelle.basis}{stelle.beratungen}.{stelle.ext}?__kvonr={kvonr}"
        antwort = self._get(url)
        h.antwort_pruefen(antwort, f"Beratungen {qid}")
        heute = h.heute_berlin()
        for s in sorted((s for s in beratungen(antwort.content) if s.tag < heute), key=lambda s: s.tag):
            d = {"host": stelle.host, "ksinr": s.ksinr, "tag": s.tag.isoformat(), "gremium": s.gremium, "url": sitzungs_url(stelle, s.ksinr)}
            a = self._get(d["url"])
            h.antwort_pruefen(a, f"Sitzung {stelle.host}/si/{s.ksinr}")
            for p in punkte(a.content, d["url"]):
                if p.kvonr != kvonr:
                    continue
                if block:
                    if stelle.sammel and ist_sammel(p):
                        for roh in self._sammel_rohdateien(d, p, None):
                            if roh.quell_id == qid:
                                return roh.inhalt, roh.quell_url
                elif ist_kandidat(p) and (roh := self._rohdatei(d, p)) is not None:
                    return roh.inhalt, roh.quell_url
        raise RuntimeError(f"{qid}: in keiner Beratung als Vergabe mit Auftragnehmer gefunden")

    def detail(self, eintrag: h.Eintrag) -> tuple[bytes, str, str]:  # pragma: no cover - fetch ist überschrieben
        raise NotImplementedError

    def einzel_url(self, qid: str, version: int | None = None) -> str:
        m = QUELL_ID.match(qid)
        if m is None:
            raise ValueError(f"{self.kennung}: Quell-ID {qid!r} unbekannter Form")
        art, nr = m["art"], m["nr"]
        stelle = self._nach_host[m["host"]]
        nr = nr.split("/")[0]  # Welle 61: Block einer Sammel-Bekanntgabe („<kvonr>/<Nummer>“) bzw. Punkt der Sitzung
        return f"{stelle.basis}vo0050.{stelle.ext}?__kvonr={nr}" if art == "vo" else sitzungs_url(stelle, nr)

    def gesamtzahl(self) -> tuple[int, str, int]:
        return 0, f"Ratssysteme (SessionNet), {len(self._liste())} Systeme: keine Gesamtzahl (Vergaben nur über die Tagesordnungen)", 0

    @classmethod
    def parse(cls, rohdaten: bytes, abgerufen_am: datetime, quell_url: str, **kwargs) -> Bekanntmachung:
        return bekanntmachung_aus_datei(rohdaten, abgerufen_am, kwargs.get("veroeffentlicht_am"))
