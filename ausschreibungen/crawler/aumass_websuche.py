"""Adapter aumass über die öffentliche Suche von www.aumass.de (Kennung ``aumass-websuche``), Welle 19 (21.11.2026).

Befund 21.11.2026 (Hauptsession, im Seitenskript nachgeprüft): Die Suchseite ``https://www.aumass.de/ausschreibungen`` lädt
ihre Treffer per Skript (``sendRequest``) von ``POST https://plattform.aumass.de/Tender/WebSearch``, Formular
``kennung=<Schlüssel>&suche=&cpvcode=&gewerk=&leistungsbereich=&limit=500``. ``kennung`` ist ein fester Schlüssel, der offen im
Seitenskript steht und den jeder Browser mitschickt; der Adapter liest ihn, die Gewerkliste (88 Werte im Auswahlfeld
``#search-gewerk``) und das Limit bei jedem Lauf aus der Seite. Antwort: JSON-Liste mit ``avnummer``, ``titel``,
``gewerke``, ``plz``, ``ort``, ``frist``, ``ausschreibungstyp``, ``cpvcodes``; laufende Verfahren, kein Veröffentlichungsdatum.

Jede Abfrage liefert höchstens ``limit`` (500) Treffer; „alle“ und jeder Leistungsbereich stoßen daran (Messung der
Kommunal-Scan-Sitzung 21.11.2026). Deshalb (Nutzerauftrag 21.11.2026, „nicht in das 500-Einträge-Limit laufen“): je Gewerk
eine Abfrage; liefert ein Gewerk volle ``limit`` Treffer, dasselbe Gewerk je Leistungsbereich, dann je CPV-Abteilung.
Danach ein zweiter Durchgang je CPV-Abteilung (``cpvcode`` wirkt als Präfix), weil viele Verfahren kein Gewerk haben
(21.11.: 356 der 500 Treffer ohne Filter, meist Übernahmen aus dem Datenservice); volle Abfragen werden je
Leistungsbereich und dann so lange um eine CPV-Ziffer feiner geteilt, bis sie unter ``limit`` bleiben (zweite
Live-Messung 21.11.: 4.212 nationale Verfahren in 230 Abfragen, 6 davon mit drei CPV-Stellen noch am Deckel). Dubletten über die AV-Nummer (ein Verfahren hat oft mehrere
Gewerke). Vollständigkeitsprobe je Lauf: die Treffer der Abfrage ohne Filter müssen in der Vereinigung stecken; was fehlt
(weder Gewerk noch CPV), kommt aus dieser Abfrage dazu und wird gezählt (``ohne_gewerk``).

Es ist derselbe Host und dieselbe Datenbank wie ``plattform-aumass`` (Detail ``/Veroeffentlichung/<AV>``, Parser
``plattform_aumass.bekanntmachung_aus_html``), deshalb Spiegel von ``plattform-aumass`` (``spiegel_von``): schon Geladenes
wird nur als Fundstelle vermerkt. Seit 22.11.2026 ist ``plattform-aumass`` pausiert (Nutzerentscheidung): die Websuche
läuft allein in eigener Kette, bei aktivem Original wieder in dessen Kette danach. Der Host hat unsere IP vom 13. bis 20.11. nach 30 bis 53
Abrufen gesperrt: großer Abstand (30 s), der erste Fehler beendet den Lauf (keine Umgehung: kein Proxy, keine andere IP,
kein fremder User-Agent). EU-weite Verfahren (AV-Nummer mit ``-EU``) werden übergangen: für das Projektziel nicht nötig
(Datenservice/TED), spart Abrufe auf dem sperrenden Host.

robots.txt beider Hosts: ``Disallow: /`` – nur Testphase mit Freigabe des Nutzers (8.11., 11.11. und 21.11.2026).

**Sparweg (14.12.2026, Standard):** Der Betreiber ist mit dem Crawlen einverstanden (Telefonat des Nutzers 14.12.2026),
ändert aber nichts an Seite und Vorgehen; die IP-Sperre nach 20–25 Abrufen (Befund 02.12.2026) gilt also weiter. Der
Vollabruf oben (rund 230 Abfragen je Nacht) bleibt nur für Messungen (``vollabfrage = True``). Der Sparweg folgt der
Vorlage des Nutzers (Selenium-Skript, ``#result a.result-row``), aber ohne Browser: Die Seite baut die Trefferliste
selbst aus genau einer Antwort von ``/Tender/WebSearch`` (Seitenskript ``sendRequest``, nachgeprüft 14.12.2026; die
„Seiten“ der Liste sind nur ein- und ausgeblendete Blöcke derselben Antwort). Je Lauf also: die Suchseite (www, ein
anderer Host), dieselbe Abfrage ohne Filter wie der Browser (500 Treffer, nach Frist geordnet, nur Ausschreibungen;
14.12.2026: 373 national, 127 EU, 284 der 373 schon in der DB) und eine zweite Abfrage für ein Gewerk im täglichen
Wechsel (bringt Ex ante/Ex post, die die Abfrage ohne Filter nicht enthält). Detailseiten nur für Unbekanntes
(Fortschritt, Spiegelgruppe) und höchstens ``max_details`` (12) je Lauf bei 45 s Abstand; der Rückstand baut sich über
mehrere Nächte ab. Einträge mit Fristplatzhalter (31.12.2040/2099, Übernahmen aus dem Datenservice, kommen über ``doe``)
zuletzt. Der erste Fehler auf plattform.aumass.de (keine Verbindung, HTTP 403/429, unbekannte Seite ohne Tabelle) beendet
den Lauf; 403 trägt den Host ins Sperrgedächtnis ein (``Abrufer.sperre_melden``), keine Verbindung und 429 tut das der
Abrufer selbst. Seiten ohne Detailtabelle, die „abgelaufen“, „nicht gefunden“ oder „Bietercode“ melden, gelten als
``entfallen`` und werden nicht erneut abgerufen (wie in der Vorlage). Die Listenwerte werden nicht als eigene
Bekanntmachung gespeichert: Quell-ID ist die AV-Nummer der Detailseite, wie bei den 3.437 vorhandenen aumass-Zeilen.
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable, Iterator
from datetime import date, datetime

from ausschreibungen.crawler import begleit
from ausschreibungen.crawler import html_hilfen as h
from ausschreibungen.crawler import plattform_aumass as pa
from ausschreibungen.crawler.basis import Modus
from ausschreibungen.model.schema import CPV_ABTEILUNGEN, Bekanntmachung

KENNUNG = "aumass-websuche"
SEITE = "https://www.aumass.de/ausschreibungen"
WEBSUCHE = f"{pa.BASIS_URL}/Tender/WebSearch"
LEISTUNGSBEREICHE = ("Bauleistung", "Lieferleistung", "Dienstleistung")
SCHLUESSEL = re.compile(rb"kennung=([A-Za-z0-9]+)&")
GEWERK_FELD = re.compile(rb'<select[^>]*id="search-gewerk"[^>]*>(.*?)</select>', re.S)
OPTION = re.compile(rb'<option[^>]*value="([^"]+)"')
LIMIT = re.compile(rb'id="limit"[^>]*value="(\d+)"|value="(\d+)"[^>]*id="limit"')
MAX_DETAILS = 12  # Detailseiten je Lauf auf dem sperrenden Host (Sparweg 14.12.2026)
FRIST_PLATZHALTER = re.compile(r"^\s*31\.12\.(?:2040|2099)")  # Übernahmen aus dem Datenservice (siehe plattform_aumass)
# Seiten ohne Detailtabelle, die die Vorlage des Nutzers als erledigt behandelt (abgelaufen, nicht gefunden, nur mit Bietercode)
OHNE_TABELLE = (("abgelaufen", "abgelaufen"), ("nicht gefunden", "nicht gefunden"), ("existiert nicht", "nicht gefunden"),
                ("bietercode", "nur mit Bietercode"))


def seitenwerte(roh: bytes) -> tuple[str, list[str], int]:
    """(Schlüssel, Gewerke, Limit) aus der Suchseite."""
    schluessel = SCHLUESSEL.search(roh)
    feld = GEWERK_FELD.search(roh)
    if not schluessel or not feld:
        raise RuntimeError(f"{KENNUNG}: Suchseite ohne Schlüssel oder Gewerkliste (umgebaut?)")
    gewerke = [g.decode() for g in OPTION.findall(feld.group(1))]
    limit = LIMIT.search(roh)
    return schluessel.group(1).decode(), gewerke, int(next(g for g in limit.groups() if g)) if limit else 500


def treffer(roh: bytes) -> list[dict]:
    daten = json.loads(roh)
    if not isinstance(daten, list):
        raise RuntimeError(f"{KENNUNG}: Antwort der Websuche ist keine Liste")
    return daten


def eintrag(t: dict) -> h.Eintrag:
    return h.Eintrag(schluessel=t["avnummer"], daten={"titel": t.get("titel"), "frist_liste": t.get("frist"), "ort_liste": f"{t.get('plz') or ''} {t.get('ort') or ''}".strip()})


def ohne_tabelle_grund(roh: bytes) -> str | None:
    """Grund, wenn eine Seite ohne Detailtabelle sagt, dass es nichts (mehr) zu lesen gibt; sonst None (unbekannte Seite)."""
    text = re.sub(r"(?is)<(script|style)\b.*?</\1>|<[^>]+>", " ", roh.decode("utf-8", "replace")).lower()
    return next((grund for wort, grund in OHNE_TABELLE if wort in text), None)


def gewerk_des_tages(gewerke: list[str] | tuple[str, ...], tag: date) -> str | None:
    """Gewerk der zweiten Abfrage: jeden Tag das nächste der Liste (88 Gewerke, also rund drei Monate je Umlauf)."""
    return gewerke[tag.toordinal() % len(gewerke)] if gewerke else None


class AumassWebsucheAdapter(h.ListenAdapter):
    kennung = KENNUNG
    liste_sortiert = False  # Trefferlisten je Gewerk, nicht nach Veröffentlichung
    nur_gewerke: tuple[str, ...] | None = None  # Tests: Ausschnitt der Gewerkliste
    nur_cpv: tuple[str, ...] | None = None  # Tests: Ausschnitt der CPV-Abteilungen
    probe = True  # Vollständigkeitsprobe mit der Abfrage ohne Filter
    # Sparweg (14.12.2026): eine Abfrage ohne Filter wie der Browser plus ein Gewerk im täglichen Wechsel, höchstens
    # ``max_details`` Detailseiten je Lauf; der Vollabruf (``vollabfrage``) nur für Messungen
    vollabfrage = False
    max_details = MAX_DETAILS
    heute: Callable[[], date] = staticmethod(lambda: h.heute_berlin())

    def __init__(self, konfiguration, abrufer) -> None:
        super().__init__(konfiguration, abrufer)
        self.abfragen = 0
        self.ohne_gewerk = 0
        self.am_deckel: list[str] = []  # Abfragen, die auch fein geteilt noch volle Treffer lieferten
        self.uebergangen_eu = 0
        self.abbruch: str | None = None  # erster Fehler auf dem sperrenden Host: keine weitere Detailseite in diesem Lauf
        self.zurueckgestellt = 0  # unbekannte Einträge über ``max_details`` (folgen in den nächsten Läufen)
        self.gewerk_heute: str | None = None

    def _suche(self, schluessel: str, limit: int, gewerk: str = "", leistungsbereich: str = "", cpv: str = "") -> list[dict]:
        antwort = self.abrufer.post(WEBSUCHE, data={"kennung": schluessel, "suche": "", "cpvcode": cpv, "gewerk": gewerk,
                                                    "leistungsbereich": leistungsbereich, "limit": str(limit)},
                                    headers={"Referer": SEITE, "Origin": "https://www.aumass.de", "Accept": "application/json"})
        self.abfragen += 1
        h.antwort_pruefen(antwort, f"Websuche gewerk={gewerk!r} leistungsbereich={leistungsbereich!r} cpv={cpv!r}")
        return treffer(antwort.content)

    def _geteilt(self, schluessel: str, limit: int, gewerk: str = "", cpv: str = "") -> Iterator[list[dict]]:
        """Eine Abfrage; bei vollen ``limit`` Treffern je Leistungsbereich, dann feiner nach CPV (ohne CPV: je Abteilung,
        mit CPV-Präfix: eine Ziffer mehr; Befund 21.11.2026: ``cpvcode=55`` wirkt als Präfix)."""
        erste = self._suche(schluessel, limit, gewerk, "", cpv)
        if len(erste) < limit:
            yield erste
            return
        for bereich in LEISTUNGSBEREICHE:
            teil = self._suche(schluessel, limit, gewerk, bereich, cpv)
            if len(teil) < limit:
                yield teil
                continue
            for feiner in ([cpv + str(z) for z in range(10)] if cpv else sorted(CPV_ABTEILUNGEN)):
                yield from self._cpv_fein(schluessel, limit, gewerk, bereich, feiner)

    def _cpv_fein(self, schluessel: str, limit: int, gewerk: str, bereich: str, cpv: str) -> Iterator[list[dict]]:
        """Abfrage mit CPV-Präfix; volle Treffer so lange eine Ziffer feiner, bis sie unter ``limit`` bleiben (zweite
        Live-Messung 21.11.2026: 6 Abfragen mit drei Stellen lagen noch am Deckel). Erst bei acht Stellen (voller
        CPV-Code) wird ein Deckel gezählt."""
        fein = self._suche(schluessel, limit, gewerk, bereich, cpv)
        if len(fein) < limit:
            yield fein
            return
        if len(cpv) >= 8:
            self.am_deckel.append(f"{gewerk}/{bereich}/{cpv}")
            yield fein
            return
        for z in range(10):
            yield from self._cpv_fein(schluessel, limit, gewerk, bereich, cpv + str(z))

    def _seitenwerte(self) -> tuple[str, list[str], int]:
        seite = self.abrufer.get(SEITE)
        h.antwort_pruefen(seite, "Suchseite www.aumass.de")
        return seitenwerte(seite.content)

    def _sparliste(self) -> list[h.Eintrag]:
        """Sparweg (14.12.2026): Abfrage ohne Filter wie der Browser, dazu das Gewerk des Tages; nationale Einträge,
        die mit Fristplatzhalter (Übernahmen aus dem Datenservice) zuletzt."""
        schluessel, gewerke, limit = self._seitenwerte()
        listen = [self._suche(schluessel, limit)]
        self.gewerk_heute = gewerk_des_tages(self.nur_gewerke if self.nur_gewerke is not None else gewerke, self.heute())
        if self.gewerk_heute:
            listen.append(self._suche(schluessel, limit, self.gewerk_heute))
        gesehen: set[str] = set()
        eigene, platzhalter = [], []
        for liste in listen:
            for t in liste:
                av = t.get("avnummer") or ""
                if not pa.AV.match(av) or av in gesehen:
                    continue
                gesehen.add(av)
                if av.endswith("-EU"):
                    self.uebergangen_eu += 1
                    continue
                (platzhalter if FRIST_PLATZHALTER.match(t.get("frist") or "") else eigene).append(eintrag(t))
        return eigene + platzhalter

    def list(self, status, modus: Modus, seit: date | None = None):
        """Sparweg: höchstens ``max_details`` Aufträge (= Detailseiten) je Lauf, nach dem ersten Fehler keiner mehr."""
        self.abbruch, self.zurueckgestellt = None, 0
        if self.vollabfrage:
            yield from super().list(status, modus, seit)
            return
        angeboten = 0
        # entfallene (abgelaufen, nicht gefunden) überspringt erst ``lauf_ausfuehren``; sie dürfen keinen Platz im Kontingent belegen
        entfallen = status.schluessel_mit_status(self.kennung, "entfallen")
        for auftrag in super().list(status, modus, seit):
            if self.abbruch:
                return
            if auftrag.schluessel in entfallen:
                continue
            if angeboten >= self.max_details:
                self.zurueckgestellt += 1
                continue
            angeboten += 1
            yield auftrag

    def seiten(self, abschnitt: str | None, modus: Modus, seit: date | None) -> Iterator[list[h.Eintrag]]:
        if not self.vollabfrage:
            yield self._sparliste()
            return
        schluessel, gewerke, limit = self._seitenwerte()
        gesehen: set[str] = set()

        def neu(liste: list[dict]) -> list[h.Eintrag]:
            ergebnis = []
            for t in liste:
                av = t.get("avnummer") or ""
                if not pa.AV.match(av) or av in gesehen:
                    continue
                gesehen.add(av)
                if av.endswith("-EU"):
                    self.uebergangen_eu += 1
                    continue
                ergebnis.append(eintrag(t))
            return ergebnis

        for gewerk in self.nur_gewerke if self.nur_gewerke is not None else gewerke:
            for liste in self._geteilt(schluessel, limit, gewerk):
                yield neu(liste)
        # Zweiter Durchgang je CPV-Abteilung (Befund 21.11.2026: 356 der 500 Treffer ohne Filter haben kein Gewerk, meist
        # Übernahmen aus dem Datenservice mit CPV-Code)
        for abteilung in self.nur_cpv if self.nur_cpv is not None else sorted(CPV_ABTEILUNGEN):
            for liste in self._geteilt(schluessel, limit, "", abteilung):
                yield neu(liste)
        if self.probe:
            vorher = len(gesehen)
            yield neu(self._suche(schluessel, limit))
            self.ohne_gewerk = len(gesehen) - vorher

    def detail(self, eintrag: h.Eintrag) -> tuple[bytes, str, str]:
        """Befund 14.12.2026: der erste Fehler beendet die Detailabrufe des Laufs (``abbruch``), HTTP 403 kommt ins
        Sperrgedächtnis; „abgelaufen“/„nicht gefunden“/„Bietercode“ ohne Tabelle und HTTP 404 gelten als ``entfallen``."""
        url = pa.oeffentliche_url(eintrag.quell_id)
        try:
            antwort = self.abrufer.get(url)
        except Exception as fehler:  # keine Verbindung, 429 nach Wiederholungen, Sperrgedächtnis: Lauf endet hier
            self.abbruch = f"{eintrag.quell_id}: {type(fehler).__name__}"
            raise
        if antwort.status_code == 404:
            raise begleit.NichtMehrVorhanden(f"{eintrag.quell_id}: HTTP 404 für {antwort.url}")
        if antwort.status_code in (403, 429):
            self.abbruch = f"{eintrag.quell_id}: HTTP {antwort.status_code}"
            self.abrufer.sperre_melden(url, f"HTTP {antwort.status_code} auf eine Detailseite (aumass, erster Fehler beendet den Lauf)")
        if antwort.status_code != 200 or not antwort.content:
            self.abbruch = f"{eintrag.quell_id}: HTTP {antwort.status_code}"
            h.antwort_pruefen(antwort, f"Detail {eintrag.quell_id}")
        if b"tblform" not in antwort.content:
            if grund := ohne_tabelle_grund(antwort.content):
                raise begleit.NichtMehrVorhanden(f"{eintrag.quell_id}: keine Detailtabelle, Seite meldet „{grund}“")
            self.abbruch = f"{eintrag.quell_id}: keine Detailtabelle"
            raise RuntimeError(f"{eintrag.quell_id}: keine Detailtabelle (Antwort von {antwort.url})")
        return antwort.content, url, eintrag.quell_id

    @classmethod
    def einzel_url(cls, quell_id: str, version: int | None = None) -> str:
        return pa.oeffentliche_url(quell_id)

    def gesamtzahl(self) -> tuple[int, str, int]:
        if not self.vollabfrage:
            # Sparweg: dieselben zwei Abfragen wie ein Lauf (Validierung darf den sperrenden Host nicht 230-mal abfragen)
            n = len(self._sparliste())
            return n, (f"nationale Verfahren der Websuche ohne Filter und für Gewerk {self.gewerk_heute!r} (höchstens 500 je Abfrage, "
                       f"{self.uebergangen_eu} EU-weite übergangen; Sparweg 14.12.2026, nicht der ganze Bestand)"), 0
        n = sum(len(s) for s in self.seiten(None, "full", None))
        return n, (f"nationale Verfahren der Websuche ({self.abfragen} Abfragen, {self.uebergangen_eu} EU-weite übergangen, "
                   f"{self.ohne_gewerk} ohne Gewerk, {len(self.am_deckel)} Abfragen am Deckel)"), 0

    @classmethod
    def parse(cls, rohdaten: bytes, abgerufen_am: datetime, quell_url: str, **kwargs) -> Bekanntmachung:
        return bekanntmachung_aus_datei(rohdaten, abgerufen_am, kwargs.get("veroeffentlicht_am"))


def bekanntmachung_aus_datei(rohdaten: bytes, abgerufen_am: datetime, veroeffentlicht_am: datetime | None = None, **_) -> Bekanntmachung:
    return pa.bekanntmachung_aus_html(rohdaten, abgerufen_am, veroeffentlicht_am, kennung=KENNUNG, basis=pa.BASIS_URL)
