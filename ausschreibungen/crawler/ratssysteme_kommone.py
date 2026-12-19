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

Liste: Probelauf der Recherche-Sitzung vom 26.11.2026 (``~/arbeit/rishosts/probe.json``, 198 Komm.ONE-Hosts): alle mit gelesenen
Sitzungen, ohne die 20 ohne Monatsliste bzw. Sitzungen; Kommentar: Vergabe-Kandidaten (Betreff) in den gelesenen Sitzungen.
"""

from __future__ import annotations

import time
from collections.abc import Iterable, Iterator
from datetime import date, datetime

from ausschreibungen.crawler import html_hilfen as h
from ausschreibungen.crawler import ratssysteme as r
from ausschreibungen.crawler.basis import Auftrag, Modus, Rohdatei
from ausschreibungen.crawler.http import BotSperre, TagesbudgetErschoepft
from ausschreibungen.model.schema import Bekanntmachung

KENNUNG = "ratssysteme-kommone"
START = (2026, 10)
ZEIGER = "kommone/zeiger"  # Fortschritt-Schlüssel: Index des Hosts, bei dem der letzte Lauf stand (``anzahl``)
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
        self._anderswo = _anderswo()

    def _get(self, url: str):
        """Wie ``RatssystemeAdapter._get``; der Abstand der Gruppe zählt hier ab dem Ende des Abrufs (samt ``robots.txt`` eines neuen
        Hosts und Wiederholungen), sodass zwischen zwei Komm.ONE-Anfragen immer mindestens ``rate_limit_sekunden`` liegen."""
        try:
            return super()._get(url)
        finally:
            self._gruppe_zuletzt[GRUPPE] = getattr(self.abrufer, "uhr", time.monotonic)()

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

    def abschnitte(self) -> Iterable[str | None]:
        self._nachholen: list[str] = []
        self._letzter_versuch: set[str] = set()
        monate = r._monate(h.heute_berlin(), self.start)
        anfang = self._zeiger()
        for i in range(len(self.stellen)):
            nr = (anfang + i) % len(self.stellen)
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
            yield from super().seiten(abschnitt, modus, seit)
        except Exception as fehler:
            self._merken(fehler)
            raise

    def list(self, status, modus, seit=None) -> Iterator[Auftrag]:
        self._halt_grund = None
        for auftrag in super().list(status, modus, seit):
            if self._halt(RESERVE_SITZUNG):
                return
            yield auftrag

    def fetch(self, auftrag: Auftrag) -> list[Rohdatei]:
        try:
            return super().fetch(auftrag)
        except Exception as fehler:
            self._merken(fehler)
            raise

    @classmethod
    def parse(cls, rohdaten: bytes, abgerufen_am: datetime, quell_url: str, **kwargs) -> Bekanntmachung:
        return bekanntmachung_aus_datei(rohdaten, abgerufen_am, kwargs.get("veroeffentlicht_am"))
