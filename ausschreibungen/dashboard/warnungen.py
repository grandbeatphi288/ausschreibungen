"""``ausschreibungen alerts``: Warnungsprüfung auf dem Server nach Import und Validierung (Phase 11).

Ablauf: Laufprotokoll des Notebooks übernehmen (``laeufe.py``) → Tageszahlen der letzten Wochen →
Befunde für die Prüftage (``pruef_tage`` bis einschließlich gestern, Europe/Berlin):

* **einbruch**: Einbruchsregel aus ``kennzahlen.py`` (Hinweis statt Warnung bei zu wenig Historie)
* **import_wenig**: auffällig wenig importierte Texte einer Plattform (``importe.py``, 04.12.2026)
* **ausfall**: crawlbare Plattform ohne Crawl-Lauf an einem Tag, obwohl sie davor schon lief
* **uebergabe**: die letzten ``uebergabe_fehlschlaege`` Übergaben alle fehlgeschlagen
* **platz**: Notebook (aus der letzten Übergabe) oder Server (Datenverzeichnis) ≥ ``platz_schwelle_prozent``
* **sperre**: ein Host sperrt uns (Sperrgedächtnis des Crawlers, 03.12.2026); bis zur nächsten Probe kein
  Abruf. Gibt die Probe ihn wieder frei, entsteht ein Hinweis
* **liste_leer**: eine Liste eines Kommunal-Bausteins ist ``LEERE_LISTE_NAECHTE`` Nächte in Folge leer, hatte früher aber Einträge
  (``details.leere_listen`` der Crawl-Läufe, 16.12.2026)
* **validierung**: Validierungslauf abgebrochen (unterschrittene Schwellen und Golden-Abweichungen
  meldet ``validate`` selbst als Warnung bzw. Hinweis)

Jede Warnung trägt Bezugstag, Plattform, erwarteten und tatsächlichen Wert und den Auslösegrund und
einen Schlüssel; dieselbe Warnung entsteht nur einmal (wiederholbare Prüfung). Unterdrückungen aus
``config/dashboard.yaml`` speichern die Warnung als „info“ mit Begründung. Das Laufprotokoll
bekommt einen Eintrag art ``warnungen``. Die Prüfung liest nur und schreibt Warnungen; sie
blockiert kein Crawling.
"""

from __future__ import annotations

import hashlib
import re
import shutil
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ausschreibungen.config import lade_alle_plattformen
from ausschreibungen.crawler.ablage import datenverzeichnis
from ausschreibungen.dashboard.importe import wenig_importiert
from ausschreibungen.dashboard.kennzahlen import Tageswert, berliner_tag, einbruch, tageszahlen
from ausschreibungen.dashboard.konfig import DashboardKonfig, lade_konfig
from ausschreibungen.dashboard.laeufe import fundstellen_uebernehmen, laeufe_uebernehmen
from ausschreibungen.messung import datenbank_bytes, systemstand, volumen
from ausschreibungen.model import db
from ausschreibungen.model.tabellen import LaufprotokollZeile, WarnungZeile

KONFIG_VERZEICHNIS = Path(__file__).resolve().parents[2] / "config"
Melden = Callable[[str], None]


def crawlbare_kennungen(verzeichnis: Path = KONFIG_VERZEICHNIS) -> list[str]:
    """Plattformen, die der Nachtlauf abruft (wie ``config --crawlbar``)."""
    from ausschreibungen.crawler.doe import verfuegbare_adapter

    # nach Kennung sortiert (nicht nach Dateiname: „vergabe-fraunhofer-aih.yaml“ steht vor „vergabe-fraunhofer.yaml“)
    return sorted(
        k for k, c in lade_alle_plattformen(verzeichnis).items()
        if k in verfuegbare_adapter() and c.status in ("welle", "aktiv") and c.freigabe != "keine" and c.befund_datum is not None
    )


def crawl_gruppen(verzeichnis: Path = KONFIG_VERZEICHNIS, abruf: str = "nacht") -> list[list[str]]:
    """Crawlbare Plattformen gruppiert nach Host der ``basis_url`` (``config --crawlbar --gruppen``):
    Der Nachtlauf ruft die Gruppen parallel ab, die Plattformen einer Gruppe nacheinander. So bekommt
    kein Host mehr Anfragen, als sein Mindestabstand erlaubt, auch wenn zwei Konfigurationen
    denselben Server nutzen. Reihenfolge wie ``crawlbare_kennungen``. ``abruf``: nur Plattformen des
    Nachtlaufs (``nacht``) oder des Tageslaufs (``tag``, ``--tagsueber``, 05.12.2026)."""
    from urllib.parse import urlsplit

    plattformen = lade_alle_plattformen(verzeichnis)
    crawlbar = [k for k in crawlbare_kennungen(verzeichnis) if plattformen[k].abruf == abruf]

    def host(k: str) -> str:
        return (urlsplit(plattformen[k].basis_url).hostname or k).lower().removeprefix("www.")

    gruppen: dict[str, list[str]] = {}
    spiegel: list[str] = []
    for k in crawlbar:
        if plattformen[k].spiegel_von in crawlbar and not plattformen[k].spiegel_eigene_kette:
            spiegel.append(k)
            continue
        gruppen.setdefault(host(k), []).append(k)
    # Spiegel (12.11.2026) laufen in der Kette ihres Originals danach: was das Original in derselben Nacht lädt,
    # ist für den Spiegel dann schon bekannt und wird nur als Fundstelle vermerkt. Ausnahme ``spiegel_eigene_kette``
    # (13.11.2026, cosinex-Satelliten): eigene Kette wie bisher, parallel zum Original
    for k in spiegel:
        gruppen[host(plattformen[k].spiegel_von)].append(k)
    return list(gruppen.values())


def _datum(tag: date) -> str:
    return tag.strftime("%d.%m.%Y")


@dataclass
class Befund:
    art: str
    quelle: str | None
    tag: date
    erwartet: str
    tatsaechlich: str
    grund: str
    schluessel: str
    stufe: str = "warnung"

    @property
    def nachricht(self) -> str:
        wo = f" {self.quelle}" if self.quelle else ""
        return f"{self.art.capitalize()}{wo} am {_datum(self.tag)}: erwartet {self.erwartet}, tatsächlich {self.tatsaechlich} – {self.grund}"


@dataclass
class Pruefergebnis:
    lauf_id: int
    stichtag: date
    laeufe_neu: int = 0
    laeufe_aktualisiert: int = 0
    fundstellen_neu: int = 0
    fundstellen_aktualisiert: int = 0
    tageszahlen: dict[str, Tageswert | None] = field(default_factory=dict)
    befunde: list[Befund] = field(default_factory=list)  # alle Befunde der Prüfung
    neu: list[Befund] = field(default_factory=list)  # davon neu gespeichert
    betrieb: dict | None = None  # Momentaufnahme des Servers (Phase 12)


def _befunde(sitzung: Session, konfig: DashboardKonfig, plattformen: list[str], tage: list[date], daten: Path, zahlen) -> list[Befund]:
    regel = konfig.einbruch
    befunde: list[Befund] = []
    for quelle, je_tag in sorted(zahlen.items()):
        werte = {t: w.wert(regel.messgroesse) for t, w in je_tag.items()}
        for tag in tage:
            b = einbruch(werte, tag, regel)
            if b is None:
                continue
            wochentag = ("Mo", "Di", "Mi", "Do", "Fr", "Sa", "So")[tag.weekday()]
            grund = (f"{regel.messgroesse} unter {regel.schwelle_prozent:g} % des Medians der {len(b.referenz)} letzten {wochentag} "
                     f"({', '.join(map(str, b.referenz))})")
            if b.art == "hinweis":
                grund += f"; erst {len(b.referenz)} von {regel.wochen} Vergleichswochen, daher Hinweis statt Warnung"
            befunde.append(Befund("einbruch", quelle, tag, f"{b.erwartet:g}", str(b.tatsaechlich), grund, f"einbruch|{quelle}|{tag}", "warnung" if b.art == "einbruch" else "info"))
    for b in wenig_importiert(sitzung, konfig.import_einbruch, tage):
        befunde.append(Befund("import_wenig", b.quelle, b.tag, f"{b.erwartet:g}", str(b.tatsaechlich), b.grund, f"import_wenig|{b.quelle}|{b.tag}",
                              "info" if b.hinweis else "warnung"))
    for quelle in plattformen:
        erster = sitzung.scalar(select(func.min(LaufprotokollZeile.gestartet_am)).where(LaufprotokollZeile.art == "crawl", LaufprotokollZeile.quelle == quelle))
        if erster is None:
            continue
        erster_tag = berliner_tag(erster)
        for tag in tage:
            if tag > erster_tag and tag not in zahlen.get(quelle, {}):
                befunde.append(Befund("ausfall", quelle, tag, "mindestens 1 Crawl-Lauf", "0", "kein Laufeintrag der Plattform an diesem Tag", f"ausfall|{quelle}|{tag}"))
    befunde.extend(_sperr_befunde(sitzung, tage))
    befunde.extend(_leere_listen_befunde(sitzung, tage))
    uebergaben = list(sitzung.scalars(select(LaufprotokollZeile).where(LaufprotokollZeile.art == "uebergabe").order_by(LaufprotokollZeile.gestartet_am.desc()).limit(konfig.uebergabe_fehlschlaege)))
    n = konfig.uebergabe_fehlschlaege
    if len(uebergaben) >= n and all(u.status == "fehler" for u in uebergaben):
        letzte = uebergaben[0]
        grund = f"{n} Übergaben in Folge fehlgeschlagen" + (f": {letzte.details.get('fehlermeldung')}" if letzte.details and letzte.details.get("fehlermeldung") else "")
        befunde.append(Befund("uebergabe", None, berliner_tag(letzte.gestartet_am), "ok", f"{n} × fehler", grund, f"uebergabe|{letzte.id}"))
    schwelle = konfig.platz_schwelle_prozent
    if uebergaben and uebergaben[0].details and isinstance(uebergaben[0].details.get("platz_notebook_prozent"), int):
        prozent, tag = uebergaben[0].details["platz_notebook_prozent"], berliner_tag(uebergaben[0].gestartet_am)
        if prozent >= schwelle:
            befunde.append(Befund("platz", None, tag, f"< {schwelle} %", f"{prozent} %", "Datenplatte des Notebooks (letzte Übergabe)", f"platz|notebook|{tag}"))
    if daten.exists():
        nutzung = shutil.disk_usage(daten)
        prozent, tag = round(100 * nutzung.used / nutzung.total), tage[0] + timedelta(days=1)
        if prozent >= schwelle:
            befunde.append(Befund("platz", None, tag, f"< {schwelle} %", f"{prozent} %", f"Datenverzeichnis des Servers ({daten})", f"platz|server|{tag}"))
    beginn = datetime.combine(min(tage), datetime.min.time(), tzinfo=timezone.utc)
    for lauf in sitzung.scalars(select(LaufprotokollZeile).where(LaufprotokollZeile.art == "validierung", LaufprotokollZeile.status == "abgebrochen", LaufprotokollZeile.gestartet_am >= beginn)):
        befunde.append(Befund("validierung", lauf.quelle, berliner_tag(lauf.gestartet_am), "abgeschlossene Validierung", "abgebrochen", f"Validierung #{lauf.id} ohne Ergebnis abgebrochen", f"validierung|{lauf.id}"))
    return befunde


def _sperr_befunde(sitzung: Session, tage: list[date]) -> list[Befund]:
    """Sperrgedächtnis (03.12.2026): neu gesperrte Hosts als Warnung, wieder freie als Hinweis – aus den Crawl-Läufen der Prüftage."""
    beginn = datetime.combine(min(tage), datetime.min.time(), tzinfo=timezone.utc)
    befunde: list[Befund] = []
    for lauf in sitzung.scalars(select(LaufprotokollZeile).where(LaufprotokollZeile.art == "crawl", LaufprotokollZeile.gestartet_am >= beginn)
                                .order_by(LaufprotokollZeile.gestartet_am)):
        sperren = (lauf.details or {}).get("sperren") or {}
        tag = berliner_tag(lauf.gestartet_am)
        if tag not in tage:
            continue
        for e in sperren.get("neu") or ():
            befunde.append(Befund("sperre", lauf.quelle, tag, "Abruf möglich", "gesperrt",
                                  f"{e['host']} sperrt uns ({e['grund']}); bis zur nächsten Probe (eine je Nacht) kein Abruf, keine Umgehung",
                                  f"sperre|{e['host']}|{tag}"))
        for e in sperren.get("frei") or ():
            befunde.append(Befund("sperre", lauf.quelle, tag, "Abruf möglich", "wieder frei", f"{e['host']} wieder frei ({e['grund']})",
                                  f"sperre-frei|{e['host']}|{tag}", "info"))
    return befunde


LEERE_LISTE_NAECHTE = 3  # so viele Nächte (Crawl-Tage) in Folge leer → Warnung
LEERE_LISTE = re.compile(r"^(?P<liste>.+): 0 Einträge, zuletzt (?P<anzahl>\d+) am (?P<datum>\d{2}\.\d{2}\.\d{4})$")


def _leere_listen_befunde(sitzung: Session, tage: list[date], naechte: int = LEERE_LISTE_NAECHTE) -> list[Befund]:
    """Listen, die mehrere Nächte in Folge leer sind (16.12.2026). Die Crawl-Läufe der Kommunal-Bausteine tragen in
    ``details.leere_listen`` jede Liste ein, die ohne Fehler keinen Eintrag lieferte, früher aber welche hatte („<URL>: 0 Einträge,
    zuletzt 1 am 03.12.2026“, ``ListenAdapter.listen_waechter``). Eine einzelne leere Nacht ist oft echt (nichts ausgeschrieben),
    ab ``naechte`` Nächten in Folge eher ein Umbau der Seite oder eine neue Adresse: eine Warnung je Liste und Leerphase (der
    Schlüssel trägt das letzte Datum mit Einträgen), Bezugstag ist die Nacht, in der die Folge die Schwelle erreicht. Je Plattform
    und Tag zählt der letzte reguläre Lauf (``incremental``/``full``); ein Lauf ohne die Liste unterbricht die Folge."""
    beginn = datetime.combine(min(tage) - timedelta(days=naechte + 7), datetime.min.time(), tzinfo=timezone.utc)
    laeufe = sitzung.scalars(select(LaufprotokollZeile).where(LaufprotokollZeile.art == "crawl", LaufprotokollZeile.gestartet_am >= beginn,
                                                              LaufprotokollZeile.modus.in_(("incremental", "full")))
                             .order_by(LaufprotokollZeile.quelle, LaufprotokollZeile.gestartet_am))
    je_tag: dict[tuple[str, date], LaufprotokollZeile] = {}
    for lauf in laeufe:
        if lauf.quelle:
            je_tag[(lauf.quelle, berliner_tag(lauf.gestartet_am))] = lauf  # der letzte Lauf des Tages
    folge: dict[tuple[str, str], int] = {}
    befunde: dict[str, Befund] = {}
    for (quelle, tag), lauf in sorted(je_tag.items(), key=lambda x: (x[0][0], x[0][1])):
        leer = {}
        for text in (lauf.details or {}).get("leere_listen") or ():
            if m := LEERE_LISTE.match(str(text)):
                leer[m.group("liste")] = m
        # Lücke von mehr als einem Tag ohne Lauf (Ausfall) zählt nicht als Unterbrechung, ein Lauf ohne die Liste schon
        for schluessel in [s for s in folge if s[0] == quelle and s[1] not in leer]:
            del folge[schluessel]
        for liste, m in leer.items():
            n = folge[(quelle, liste)] = folge.get((quelle, liste), 0) + 1
            if n >= naechte and tag in tage:
                kurz = hashlib.sha1(liste.encode("utf-8")).hexdigest()[:12]
                s = f"liste_leer|{quelle}|{kurz}|{m.group('datum')}"
                if s not in befunde:
                    befunde[s] = Befund(
                        "liste_leer", quelle, tag, f"Einträge (zuletzt {m.group('anzahl')} am {m.group('datum')})"[:64], f"0 in {n} Nächten in Folge",
                        f"Liste {liste} seit {n} Nächten leer, zuletzt {m.group('anzahl')} Einträge am {m.group('datum')} – Seite umgebaut, neue "
                        "Adresse oder wirklich nichts ausgeschrieben?", s)
    return list(befunde.values())


def betriebswerte(sitzung: Session, datenpfad: Path) -> dict:
    """Tägliche Momentaufnahme des Servers für den Machbarkeitsbericht (Phase 12): Datenbankgröße,
    Rohdatenvolumen (Eingang und Archiv), Startzeit und Laufzeit des Rechners, Lastmittel."""
    raw = datenpfad / "raw"
    return {
        "datenbank_bytes": datenbank_bytes(sitzung),
        "roh_archiv": volumen(raw / "archive"),
        "roh_eingang": volumen(raw / "incoming"),
        "system": systemstand(),
    }


def pruefen(
    url: str,
    daten: str | Path | None = None,
    konfig: DashboardKonfig | None = None,
    verzeichnis: Path = KONFIG_VERZEICHNIS,
    jetzt: Callable[[], datetime] = lambda: datetime.now(timezone.utc),
    melden: Melden = lambda _: None,
) -> Pruefergebnis:
    konfig = konfig or lade_konfig()
    datenpfad = datenverzeichnis(daten)
    moment = jetzt()
    stichtag = berliner_tag(moment) - timedelta(days=1)
    tage = [stichtag - timedelta(days=i) for i in range(konfig.pruef_tage)]
    engine = db.engine_fuer(url)
    try:
        with Session(engine) as sitzung:
            lauf = LaufprotokollZeile(art="warnungen", modus=f"{konfig.pruef_tage} Tage", gestartet_am=moment, status="laeuft")
            sitzung.add(lauf)
            sitzung.commit()
            ergebnis = Pruefergebnis(lauf_id=lauf.id, stichtag=stichtag)
            logs = datenpfad / "raw" / "incoming" / "_logs"
            ergebnis.laeufe_neu, ergebnis.laeufe_aktualisiert = laeufe_uebernehmen(sitzung, logs / "laeufe.jsonl")
            ergebnis.fundstellen_neu, ergebnis.fundstellen_aktualisiert = fundstellen_uebernehmen(sitzung, logs / "fundstellen.jsonl")
            sitzung.commit()
            plattformen = crawlbare_kennungen(verzeichnis)
            zahlen = tageszahlen(sitzung, min(tage) - timedelta(days=7 * konfig.einbruch.wochen), stichtag)
            ergebnis.tageszahlen = {q: zahlen.get(q, {}).get(stichtag) for q in sorted(set(plattformen) | set(zahlen))}
            ergebnis.befunde = _befunde(sitzung, konfig, plattformen, tage, datenpfad, zahlen)
            schluessel = [b.schluessel for b in ergebnis.befunde]
            vorhanden = set(sitzung.scalars(select(WarnungZeile.schluessel).where(WarnungZeile.schluessel.in_(schluessel)))) if schluessel else set()
            for b in ergebnis.befunde:
                if b.schluessel in vorhanden:
                    continue
                vorhanden.add(b.schluessel)
                unterdrueckung = konfig.unterdrueckung(b.art, b.quelle, b.tag)
                if unterdrueckung is not None:
                    b.stufe = "info"
                    b.grund += f" (unterdrückt laut config/dashboard.yaml: {unterdrueckung.begruendung})"
                sitzung.add(WarnungZeile(
                    erstellt_am=moment, stufe=b.stufe, art=b.art, quelle=b.quelle, nachricht=b.nachricht, lauf_id=lauf.id,
                    bezugstag=b.tag, erwartet=b.erwartet, tatsaechlich=b.tatsaechlich, grund=b.grund, schluessel=b.schluessel,
                ))
                ergebnis.neu.append(b)
            ergebnis.betrieb = betriebswerte(sitzung, datenpfad)
            lauf.beendet_am = jetzt()
            lauf.status = "ok"
            lauf.verarbeitet = len(ergebnis.befunde)
            lauf.neu = len(ergebnis.neu)
            lauf.details = {
                "stichtag": stichtag.isoformat(),
                "laeufe_uebernommen": ergebnis.laeufe_neu,
                "laeufe_aktualisiert": ergebnis.laeufe_aktualisiert,
                "fundstellen_uebernommen": ergebnis.fundstellen_neu,
                "fundstellen_aktualisiert": ergebnis.fundstellen_aktualisiert,
                "neue_warnungen": [b.schluessel for b in ergebnis.neu],
                "betrieb": ergebnis.betrieb,
            }
            sitzung.commit()
    finally:
        engine.dispose()
    for zeile in bericht(ergebnis):
        melden(zeile)
    return ergebnis


def bericht(ergebnis: Pruefergebnis) -> list[str]:
    zeilen = [f"Warnungsprüfung #{ergebnis.lauf_id}: Läufe vom Notebook {ergebnis.laeufe_neu} neu, {ergebnis.laeufe_aktualisiert} aktualisiert"
              + (f"; Fundstellen {ergebnis.fundstellen_neu} neu, {ergebnis.fundstellen_aktualisiert} aktualisiert" if ergebnis.fundstellen_neu or ergebnis.fundstellen_aktualisiert else ""),
              f"Tageszahlen {_datum(ergebnis.stichtag)} (Crawl-Läufe):"]
    for quelle, w in ergebnis.tageszahlen.items():
        zeilen.append(f"  {quelle:18} " + (f"geladen {w.verarbeitet:6}, neu {w.neu:5}, geändert {w.geaendert:4}, Fehler {w.fehler:3} ({w.laeufe} Lauf/Läufe)" if w else "kein Lauf"))
    zeilen.append(f"Warnungen: {len(ergebnis.neu)} neu ({sum(b.stufe == 'warnung' for b in ergebnis.neu)} Warnung, {sum(b.stufe == 'info' for b in ergebnis.neu)} Hinweis), {len(ergebnis.befunde) - len(ergebnis.neu)} schon gemeldet")
    for b in ergebnis.neu:
        zeilen.append(f"  [{b.stufe}] {b.nachricht}")
    if ergebnis.betrieb:
        b = ergebnis.betrieb
        mb = lambda n: f"{(n or 0) / 1e6:,.0f} MB".replace(",", ".")  # noqa: E731
        system = b.get("system") or {}
        zeilen.append(f"Betrieb: Datenbank {mb(b.get('datenbank_bytes'))}, Rohdaten Archiv {mb(b['roh_archiv']['bytes'])} in {b['roh_archiv']['dateien']} Dateien, "
                      f"Eingang {b['roh_eingang']['dateien']} Dateien" + (f", Rechner läuft seit {system['laufzeit_s'] // 60} min" if system else ""))
    return zeilen
