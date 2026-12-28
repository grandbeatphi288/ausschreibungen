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
(Fortschritt, Spiegelgruppe) und höchstens ``max_details`` (12, seit 15.12.2026 10) je Lauf bei 45 s Abstand; der Rückstand baut sich über
mehrere Nächte ab. Einträge mit Fristplatzhalter (31.12.2040/2099, Übernahmen aus dem Datenservice, kommen über ``doe``)
zuletzt. Der erste Fehler auf plattform.aumass.de (keine Verbindung, HTTP 403/429, unbekannte Seite ohne Tabelle) beendet
den Lauf; 403 trägt den Host ins Sperrgedächtnis ein (``Abrufer.sperre_melden``), keine Verbindung und 429 tut das der
Abrufer selbst. Seiten ohne Detailtabelle, die „abgelaufen“, „nicht gefunden“ oder „Bietercode“ melden, gelten als
``entfallen`` und werden nicht erneut abgerufen (wie in der Vorlage). Die Listenwerte werden nicht als eigene
Bekanntmachung gespeichert: Quell-ID ist die AV-Nummer der Detailseite, wie bei den 3.437 vorhandenen aumass-Zeilen.

**Tagesbudget (15.12.2026):** Am 14.12. gingen rund 25 Abrufe an plattform.aumass.de (3 Tests, Nachtlauf mit 2 POST und
12 Detailseiten, nächtliche Validierung mit 5 Golden-Seiten und 2 POST für die Gesamtzahl); am 15.12. ab 09:40 nahm der Host
keine Verbindung mehr an. Die Grenze gilt also je Tag (oder länger), nicht je Lauf. Seitdem:

* höchstens 12 Abrufe je Kalendertag an den Server von plattform.aumass.de über alle Quellen (``sperren.TAGESBUDGET``,
  gezählt im Sperrgedächtnis, jeder Versuch zählt); die Validierung ruft nichts ab (``validierung_ohne_abruf``: Golden-Set
  aus den Rohdateien, keine Gesamtzahl);
* je Nacht die Abfrage ohne Filter, jeden zweiten Tag dazu das Gewerk des Tages (an den anderen Tagen, wenn
  ``optionen.suche_bundeslaender`` gesetzt ist, ein Bundesland als ``suche=<Land>``; standardmäßig aus, ungetestet – Befund
  17.12.2026: ``suche`` ist der freie Suchtext der Seite (``#params``, „Ort, Gewerk, PLZ, CPV-Code...“), das Feld „Bundesland“
  ein deaktiviertes Textfeld ohne Auswahl, seine Übergabe auskommentiert; ein Landesname wäre Volltext, kein Landesfilter. Der
  Live-Test scheiterte am ersten POST mit ``ConnectTimeout`` (IP-Sperre, siehe docs/sperren.md); Option bleibt aus), und
  höchstens ``max_details`` (10) Detailseiten, nie mehr als das Restbudget des Tages;
* Reihenfolge der Detailseiten: Ex post zuerst, dann Unbekanntes, dann was der Datenservice oder service.bund schon führen
  (Datei ``aumass-av-bestand.txt`` aus der Übergabe, ``ausschreibungen aumass-av``), Fristplatzhalter zuletzt; innerhalb
  dessen die nächste Frist zuerst, damit kaum eine Seite abläuft, bevor sie dran ist;
* die Antworten der Websuche bleiben als Rohdatei (``<state>/aumass-websuche/listen/<Tag>/*.json.gz``), die Listenwerte der
  noch nicht geladenen nationalen Einträge in ``<state>/aumass-websuche/listenwerte.json`` (Titel, PLZ/Ort, Frist, CPV,
  Gewerke, Art, Link), bis ihre Detailseite geladen ist – geht die Frist vorher ab, bleiben sie dort erhalten. Eine
  Bekanntmachung allein aus den Listenwerten gibt es nicht: die Liste nennt keinen Auftraggeber (Pflichtfeld), und ihn aus
  dem Ort abzuleiten wäre geraten.
"""

from __future__ import annotations

import gzip
import json
import re
from collections.abc import Callable, Iterator
from datetime import date, datetime, timezone
from pathlib import Path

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
# 17.12.2026: die Suchseite hat kein Element ``#limit`` (ihr Skript schickt dann ``limit=undefined``); der Adapter nimmt 500. Ob ein
# größeres ``limit`` mehr Treffer liefert, ist ungetestet (Test am 17.12. an der IP-Sperre gescheitert)
LIMIT = re.compile(rb'id="limit"[^>]*value="(\d+)"|value="(\d+)"[^>]*id="limit"')
MAX_DETAILS = 10  # Detailseiten je Lauf (15.12.2026: mit höchstens 2 POST zusammen 12 = Tagesbudget)
FRIST_PLATZHALTER = re.compile(r"^\s*31\.12\.(?:2040|2099)")  # Übernahmen aus dem Datenservice (siehe plattform_aumass)
# 28.12.2026 (Test mit 5 Abrufen je Tag): Rabattverträge und Open-House-Verfahren laufen über Jahre (Fristen 2028); am 24.12. waren
# sie 6 von 7 Detailabrufen. Sie kommen wie die Platzhalter ganz ans Ende, ebenso Fristen mehr als ein Jahr voraus.
DAUERVERFAHREN = re.compile(r"(?i)rabatt\s*vertr|rabattvereinbarung|open[\s-]*house")
FERNE_FRIST_TAGE = 365
FRIST = re.compile(r"^\s*(\d{2})\.(\d{2})\.(\d{4})(?:\s+(\d{2}):(\d{2}))?")
AV_NUMMER = re.compile(r"AV[0-9A-F]{6}(?:-[A-Z]{1,3})?")
AV_DATEI = "aumass-av-bestand.txt"  # AV-Nummern, die doe und service-bund schon führen (Übergabe, ``ausschreibungen aumass-av``)
ORDNER = KENNUNG  # unter <daten>/state: Listen-Rohdateien und Listenwerte
LISTENFELDER = ("titel", "plz", "ort", "frist", "ausschreibungstyp", "gewerke", "cpvcodes", "unterlagen")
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
    """Gewerk der zweiten Abfrage: seit 15.12.2026 (Tagesbudget) nur an jedem zweiten Tag (gerade Tageszahl), dann das nächste
    der Liste (88 Gewerke, also rund sechs Monate je Umlauf); an den anderen Tagen None."""
    if not gewerke or tag.toordinal() % 2:
        return None
    return gewerke[tag.toordinal() // 2 % len(gewerke)]


def land_des_tages(laender: list[str] | tuple[str, ...], tag: date) -> str | None:
    """Bundesland für ``suche=<Land>`` (``optionen.suche_bundeslaender``) an den Tagen ohne Gewerk, im Wechsel; ohne Liste None."""
    if not laender or not tag.toordinal() % 2:
        return None
    return laender[tag.toordinal() // 2 % len(laender)]


def frist_zeit(text: str | None) -> datetime | None:
    """Frist der Liste („08.02.2027 10:00:00“) als naive Zeit; leer, Platzhalter-Ersatz oder unlesbar → None."""
    m = FRIST.match(text or "")
    if not m:
        return None
    try:
        return datetime(int(m.group(3)), int(m.group(2)), int(m.group(1)), int(m.group(4) or 0), int(m.group(5) or 0))
    except ValueError:
        return None


def rang(t: dict, bekannt: set[str] | frozenset[str], jetzt: datetime) -> tuple:
    """Sortierschlüssel der Detailseiten (15.12.2026): Ex post (Vergaben), dann Unbekanntes, dann was doe/service-bund schon
    führen, Fristplatzhalter zuletzt; innerhalb dessen die nächste Frist zuerst, abgelaufene Fristen und Einträge ohne Frist
    danach (Listenreihenfolge bleibt sonst erhalten, ``sorted`` ist stabil)."""
    av = (t.get("avnummer") or "").upper()
    frist = frist_zeit(t.get("frist"))
    if (FRIST_PLATZHALTER.match(t.get("frist") or "") or DAUERVERFAHREN.search(t.get("titel") or "")
            or (frist is not None and (frist - jetzt).days > FERNE_FRIST_TAGE)):
        stufe = 3
    elif av.endswith("-P"):
        stufe = 0
    elif av in bekannt:
        stufe = 2
    else:
        stufe = 1
    offen = frist is not None and frist >= jetzt
    return (stufe, 0 if offen else 1, frist if offen else datetime.max)


def bekannt_anderswo(status) -> set[str]:
    """AV-Nummern, die schon über doe oder service-bund in der Datenbank sind: Datei ``AV_DATEI`` im State-Verzeichnis (die
    Übergabe schreibt sie nach dem Import, ``ausschreibungen aumass-av``) und service-bund-Kennungen ``aumass/…/AV…`` im Status."""
    aus: set[str] = set()
    datei = Path(status.pfad).parent / AV_DATEI
    if datei.is_file():
        aus |= {z.strip().upper() for z in datei.read_text(encoding="utf-8").split() if AV_NUMMER.fullmatch(z.strip().upper())}
    for q in status.quell_ids(("service-bund",)):
        if q.lower().startswith("aumass/") and (m := AV_NUMMER.search(q.upper())):
            aus.add(m.group(0))
    return aus


def listenwerte(t: dict) -> dict:
    """Die Werte eines Listeneintrags, die ohne Detailseite verloren gingen, mit Link auf die Detailseite."""
    werte = {}
    for feld in LISTENFELDER:
        wert = t.get(feld)
        wert = wert.strip() if isinstance(wert, str) else wert
        if wert not in (None, "", [], {}):
            werte[feld] = wert
    werte["link"] = pa.oeffentliche_url(t["avnummer"])
    return werte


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
    # 15.12.2026: die nächtliche Validierung ruft plattform.aumass.de nicht ab (Golden-Set aus Rohdateien, keine Gesamtzahl)
    validierung_ohne_abruf = True
    heute: Callable[[], date] = staticmethod(lambda: h.heute_berlin())
    jetzt: Callable[[], datetime] = staticmethod(lambda: datetime.now(timezone.utc).astimezone(h.BERLIN).replace(tzinfo=None))

    def __init__(self, konfiguration, abrufer) -> None:
        super().__init__(konfiguration, abrufer)
        self.abfragen = 0
        self.ohne_gewerk = 0
        self.am_deckel: list[str] = []  # Abfragen, die auch fein geteilt noch volle Treffer lieferten
        self.uebergangen_eu = 0
        self.abbruch: str | None = None  # erster Fehler auf dem sperrenden Host: keine weitere Detailseite in diesem Lauf
        self.zurueckgestellt = 0  # unbekannte Einträge über ``max_details`` (folgen in den nächsten Läufen)
        self.gewerk_heute: str | None = None
        self.land_heute: str | None = None
        laender = (konfiguration.optionen or {}).get("suche_bundeslaender") or []
        self.suche_bundeslaender: tuple[str, ...] = tuple([laender] if isinstance(laender, str) else laender)
        self.ordner: Path | None = None  # <state>/aumass-websuche, gesetzt von ``list`` (ohne Status: nichts speichern)
        self._listenwerte: dict[str, dict] = {}  # AV-Nummer → Listeneintrag dieses Laufs (nationale)
        self._bekannt: set[str] = set()  # AV-Nummern, die doe/service-bund schon führen (``bekannt_anderswo``)

    def _suche(self, schluessel: str, limit: int, gewerk: str = "", leistungsbereich: str = "", cpv: str = "", suche: str = "") -> list[dict]:
        antwort = self.abrufer.post(WEBSUCHE, data={"kennung": schluessel, "suche": suche, "cpvcode": cpv, "gewerk": gewerk,
                                                    "leistungsbereich": leistungsbereich, "limit": str(limit)},
                                    headers={"Referer": SEITE, "Origin": "https://www.aumass.de", "Accept": "application/json"})
        self.abfragen += 1
        h.antwort_pruefen(antwort, f"Websuche gewerk={gewerk!r} leistungsbereich={leistungsbereich!r} cpv={cpv!r} suche={suche!r}")
        daten = treffer(antwort.content)
        self._liste_sichern(antwort.content, gewerk or suche or cpv or leistungsbereich or "alle")
        return daten

    def _liste_sichern(self, roh: bytes, filter_: str) -> None:
        """Antwort der Websuche als Rohdatei (15.12.2026): ``<state>/aumass-websuche/listen/<Tag>/<Uhrzeit>-<Filter>.json.gz``."""
        if self.ordner is None:
            return
        jetzt = self.jetzt()
        ziel = self.ordner / "listen" / jetzt.date().isoformat() / f"{jetzt:%H%M%S}-{re.sub(r'[^A-Za-z0-9.-]', '_', filter_)}.json.gz"
        ziel.parent.mkdir(parents=True, exist_ok=True)
        ziel.write_bytes(gzip.compress(roh))

    def _listenwerte_sichern(self, offen: list[str], fertig: set[str], entfallen: set[str]) -> None:
        """Listenwerte der noch nicht geladenen Einträge in ``listenwerte.json`` (15.12.2026): neu Gelistetes kommt dazu, bei
        Bekanntem wird ``zuletzt`` erneuert; wer geladen ist (Stand ``fertig``), fällt heraus; entfallene (Detailseite meldet
        „abgelaufen“) bleiben mit Vermerk – dann sind die Listenwerte alles, was wir von ihnen haben."""
        if self.ordner is None:
            return
        pfad = self.ordner / "listenwerte.json"
        try:
            bestand: dict[str, dict] = json.loads(pfad.read_text(encoding="utf-8")) if pfad.is_file() else {}
        except (OSError, ValueError):  # unlesbar: zur Seite legen, nicht überschreiben
            bestand = {}
            if pfad.is_file():
                pfad.replace(pfad.with_suffix(f".defekt-{self.jetzt():%Y%m%d%H%M%S}"))
        heute = self.jetzt().date().isoformat()
        for av in offen:
            t = self._listenwerte.get(av)
            if t is None:
                continue
            alt = bestand.get(av, {})
            bestand[av] = {**alt, **listenwerte(t), "erstmals": alt.get("erstmals", heute), "zuletzt": heute}
        for av in list(bestand):
            if av in fertig:
                del bestand[av]
            elif av in entfallen:
                bestand[av]["entfallen"] = True
        self.ordner.mkdir(parents=True, exist_ok=True)
        neu = pfad.with_suffix(".json.neu")
        neu.write_text(json.dumps(bestand, ensure_ascii=False, indent=1, sort_keys=True), encoding="utf-8")
        neu.replace(pfad)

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

    def _sparliste(self, bekannt: set[str] | frozenset[str] = frozenset()) -> list[h.Eintrag]:
        """Sparweg (14.12.2026, Tagesbudget 15.12.2026): Abfrage ohne Filter wie der Browser, jeden zweiten Tag dazu das
        Gewerk des Tages (sonst, falls eingeschaltet, ein Bundesland); die zweite Abfrage nur, wenn danach noch ``max_details``
        Abrufe im Tagesbudget bleiben. Nationale Einträge in der Reihenfolge von ``rang``."""
        schluessel, gewerke, limit = self._seitenwerte()
        listen = [self._suche(schluessel, limit)]
        tag = self.heute()
        self.gewerk_heute = gewerk_des_tages(self.nur_gewerke if self.nur_gewerke is not None else gewerke, tag)
        self.land_heute = None if self.gewerk_heute else land_des_tages(self.suche_bundeslaender, tag)
        rest = self.abrufer.tagesbudget_rest(WEBSUCHE)
        if (self.gewerk_heute or self.land_heute) and (rest is None or rest > self.max_details):
            listen.append(self._suche(schluessel, limit, self.gewerk_heute or "", suche=self.land_heute or ""))
        else:
            self.gewerk_heute = self.land_heute = None
        gesehen: set[str] = set()
        national: list[dict] = []
        for liste in listen:
            for t in liste:
                av = t.get("avnummer") or ""
                if not pa.AV.match(av) or av in gesehen:
                    continue
                gesehen.add(av)
                if av.endswith("-EU"):
                    self.uebergangen_eu += 1
                    continue
                national.append(t)
        self._listenwerte = {t["avnummer"]: t for t in national}
        jetzt = self.jetzt()
        return [eintrag(t) for t in sorted(national, key=lambda t: rang(t, bekannt, jetzt))]

    def list(self, status, modus: Modus, seit: date | None = None):
        """Sparweg: höchstens ``max_details`` Aufträge (= Detailseiten) je Lauf und nie mehr als das Restbudget des Tages, nach
        dem ersten Fehler keiner mehr. Vorher werden die Listenwerte aller offenen Einträge gesichert (15.12.2026)."""
        self.abbruch, self.zurueckgestellt = None, 0
        if self.vollabfrage:
            yield from super().list(status, modus, seit)
            return
        self.ordner = Path(status.pfad).parent / ORDNER
        self._bekannt = bekannt_anderswo(status)
        if self.abrufer.tagesbudget_rest(WEBSUCHE) == 0:
            self.abbruch = "Tagesbudget plattform.aumass.de verbraucht"
            self.abrufer.melden(f"{self.kennung}: Tagesbudget für plattform.aumass.de heute verbraucht, keine Abfrage bis morgen")
            return
        # entfallene (abgelaufen, nicht gefunden) überspringt erst ``lauf_ausfuehren``; sie dürfen keinen Platz im Kontingent belegen
        entfallen = status.schluessel_mit_status(self.kennung, "entfallen")
        # die Liste ist eine einzige Seite: erst ganz lesen, Listenwerte sichern, dann die Detailseiten anbieten
        auftraege = [a for a in super().list(status, modus, seit) if a.schluessel not in entfallen]
        self._listenwerte_sichern([a.schluessel for a in auftraege], status.fertige_schluessel(self.kennung), entfallen)
        rest = self.abrufer.tagesbudget_rest(pa.BASIS_URL)
        grenze = self.max_details if rest is None else min(self.max_details, rest)
        angeboten = 0
        for auftrag in auftraege:
            if self.abbruch:
                break
            if angeboten >= grenze:
                self.zurueckgestellt += 1
                continue
            angeboten += 1
            yield auftrag
        # was dieser Lauf geladen hat, fällt aus den Listenwerten (der zuletzt angebotene Auftrag ist hier schon verarbeitet)
        self._listenwerte_sichern([], status.fertige_schluessel(self.kennung), status.schluessel_mit_status(self.kennung, "entfallen"))

    def seiten(self, abschnitt: str | None, modus: Modus, seit: date | None) -> Iterator[list[h.Eintrag]]:
        if not self.vollabfrage:
            yield self._sparliste(self._bekannt)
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
            # Sparweg: dieselben Abfragen wie ein Lauf. Die Validierung ruft das seit 15.12.2026 nicht mehr auf
            # (``validierung_ohne_abruf``); nur noch von Hand, und dann zählt es gegen das Tagesbudget
            n = len(self._sparliste())
            return n, (f"nationale Verfahren der Websuche ohne Filter und für Gewerk {self.gewerk_heute!r}/Land {self.land_heute!r} (höchstens 500 je Abfrage, "
                       f"{self.uebergangen_eu} EU-weite übergangen; Sparweg 14.12.2026, nicht der ganze Bestand)"), 0
        n = sum(len(s) for s in self.seiten(None, "full", None))
        return n, (f"nationale Verfahren der Websuche ({self.abfragen} Abfragen, {self.uebergangen_eu} EU-weite übergangen, "
                   f"{self.ohne_gewerk} ohne Gewerk, {len(self.am_deckel)} Abfragen am Deckel)"), 0

    @classmethod
    def parse(cls, rohdaten: bytes, abgerufen_am: datetime, quell_url: str, **kwargs) -> Bekanntmachung:
        return bekanntmachung_aus_datei(rohdaten, abgerufen_am, kwargs.get("veroeffentlicht_am"))


def bekanntmachung_aus_datei(rohdaten: bytes, abgerufen_am: datetime, veroeffentlicht_am: datetime | None = None, **_) -> Bekanntmachung:
    return pa.bekanntmachung_aus_html(rohdaten, abgerufen_am, veroeffentlicht_am, kennung=KENNUNG, basis=pa.BASIS_URL)
