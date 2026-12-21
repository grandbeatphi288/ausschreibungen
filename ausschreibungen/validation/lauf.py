"""Validierungslauf je aktiver Plattform (GOAL.md Abschnitt 8, Phase 7).

``validieren`` führt je Plattform aus: Golden-Prüfung (live, Einzelabrufe über den Adapter),
Abgleich mit der plattformseitigen Gesamtzahl (falls der Adapter eine liefert), Beschreibungs- und
Kernfeld-Vollständigkeit sowie Füllgrad über die Datenbank der letzten 30 Tage (native Datensätze
mit Schwellen, Übernahmen gesondert ausgewiesen, ``vollstaendigkeit.py``). Ergebnis je
Plattform ins Laufprotokoll (art ``validierung``, modus ``live`` oder ``offline``); bei
Unterschreitung einer Schwelle Status ``fehler`` plus ``warnung`` (Art ``validierung``);
Golden-Abweichungen und eine fehlende Gesamtzahl ergeben eine ``info``-Warnung.

Täglicher Lauf: ``sync`` stößt nach dem Import auf dem Server ``ausschreibungen validate`` an
(Abschnitt 6); Live-Abrufe dabei: eine Anfrage je Golden-Eintrag plus eine für die Gesamtzahl. Adapter mit
``validierung_ohne_abruf`` (15.12.2026, aumass: Tagesbudget des Hosts) rufen nichts ab: Golden-Set aus den vorhandenen
Rohdateien (``raw/archive``), keine Gesamtzahl. Alle anderen prüfen live und fallen für Einträge, die die Plattform
entfernt hat, auf dieselben Rohdateien zurück (21.12.2026, ``golden.pruefen_live``).
"""

from __future__ import annotations

import threading
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import urlsplit
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ausschreibungen.config import PlattformKonfiguration, lade_alle_plattformen
from ausschreibungen.messung import Lastmesser
from ausschreibungen.model import db
from ausschreibungen.model.tabellen import FundstelleZeile, LaufprotokollZeile, WarnungZeile
from ausschreibungen.validation import golden as golden_modul
from ausschreibungen.validation import vollstaendigkeit as voll
from ausschreibungen.validation.golden import GoldenErgebnis
from ausschreibungen.validation.vollstaendigkeit import Vollstaendigkeit

Melden = Callable[[str], None]
AKTIVE_STATUS = frozenset({"welle", "aktiv"})


@dataclass
class Gesamtzahl:
    plattform: int
    beschreibung: str
    tage: int
    datenbank: int | None = None  # None = ohne Datenbank geprüft (--nur-golden)

    @property
    def abweichung_prozent(self) -> float | None:
        if self.datenbank is None or not self.plattform:
            return None
        return round(100 * (self.datenbank - self.plattform) / self.plattform, 1)

    def details(self) -> dict:
        return {"plattform": self.plattform, "beschreibung": self.beschreibung, "datenbank": self.datenbank, "tage": self.tage, "abweichung_prozent": self.abweichung_prozent}


@dataclass
class PlattformErgebnis:
    kennung: str
    lauf_id: int | None = None
    golden: GoldenErgebnis | None = None
    gesamtzahl: Gesamtzahl | None = None
    vollstaendigkeit: Vollstaendigkeit | None = None
    hinweise: list[str] = field(default_factory=list)
    dauer_s: float = 0.0
    last: dict | None = None  # CPU/RAM des Servers (Phase 12, messung.py)
    spiegel: bool = False  # config.spiegel_von gesetzt (12.11.2026)

    @property
    def unterschreitungen(self) -> list[str]:
        if self.vollstaendigkeit is None:
            return []
        if self.spiegel and self.vollstaendigkeit.datensaetze == 0:
            return []  # Spiegel ohne eigene Datensätze: alles schon beim Original, nur Fundstellen
        return self.vollstaendigkeit.unterschreitungen

    @property
    def status(self) -> str:
        return "fehler" if self.unterschreitungen else "ok"

    def details(self) -> dict:
        return {
            "golden": self.golden.details() if self.golden else None,
            "gesamtzahl": self.gesamtzahl.details() if self.gesamtzahl else None,
            "vollstaendigkeit": self.vollstaendigkeit.details() if self.vollstaendigkeit else None,
            "hinweise": self.hinweise,
            "dauer_s": round(self.dauer_s, 1),
            "last": self.last,
        }


def aktive_plattformen(konfig_verzeichnis: Path, kennungen: list[str] | None = None) -> dict[str, PlattformKonfiguration]:
    """Plattformen mit Adapter und Status welle/aktiv; ``kennungen`` schränkt ein (unbekannte → KeyError)."""
    from ausschreibungen.crawler.doe import verfuegbare_adapter

    alle = lade_alle_plattformen(konfig_verzeichnis)
    aktiv = {k: p for k, p in alle.items() if p.status in AKTIVE_STATUS and k in verfuegbare_adapter()}
    if kennungen is None:
        return aktiv
    fehlend = [k for k in kennungen if k not in alle]
    if fehlend:
        raise KeyError(f"Keine Konfiguration für {', '.join(fehlend)} in {konfig_verzeichnis}")
    return {k: alle[k] for k in kennungen}


def golden_pruefen(kennung: str, konfiguration: PlattformKonfiguration, golden_verzeichnis: Path, jetzt: datetime, melden: Melden = lambda _: None) -> tuple[GoldenErgebnis | None, Gesamtzahl | None, list[str]]:
    """Live-Teil: Golden-Set laden und abrufen, Gesamtzahl der Plattform holen. Nie in pytest."""
    from ausschreibungen.crawler.doe import adapter_fuer
    from ausschreibungen.crawler.http import Abrufer

    hinweise: list[str] = []
    pfad = golden_modul.golden_pfad(golden_verzeichnis, kennung)
    golden_set = None
    if pfad.exists():
        golden_set = golden_modul.lade_golden(pfad)
        hinweise.extend(golden_modul.pruefe_golden(golden_set))
    else:
        hinweise.append(f"kein Golden-Set {pfad}")
    if konfiguration.freigabe == "keine" or konfiguration.befund_datum is None:
        hinweise.append("keine Freigabe oder kein Befund, keine Live-Abrufe (Invariante 5)")
        return None, None, hinweise
    golden_ergebnis = None
    gesamt = None
    with Abrufer(konfiguration) as abrufer:
        adapter = adapter_fuer(kennung, konfiguration, abrufer)
        wurzeln = _rohdatei_wurzeln(kennung, konfiguration)
        if getattr(adapter, "validierung_ohne_abruf", False) is True:
            # Hosts mit Tagesbudget (15.12.2026, plattform.aumass.de: Sperre nach rund 25 Abrufen am Tag, davon 7 aus der
            # Validierung): Golden-Set aus den vorhandenen Rohdateien, keine Gesamtzahl – kein einziger Abruf
            if golden_set is not None:
                melden(f"{kennung}: Golden-Set {pfad.name}, {len(golden_set.eintraege)} Einträge aus Rohdateien prüfen (ohne Abruf) …")
                golden_ergebnis = golden_modul.pruefen_rohdateien(golden_set, adapter, wurzeln, jetzt, melden)
            hinweise.append("ohne Abruf (Tagesbudget des Hosts): Golden-Set aus vorhandenen Rohdateien geprüft, Gesamtzahl nicht abgefragt")
            return golden_ergebnis, None, hinweise
        if golden_set is not None:
            melden(f"{kennung}: Golden-Set {pfad.name}, {len(golden_set.eintraege)} Einträge live prüfen …")
            golden_ergebnis = golden_modul.pruefen_live(golden_set, adapter, abrufer, jetzt, melden, wurzeln=wurzeln)
        if hasattr(adapter, "gesamtzahl"):
            try:
                anzahl, beschreibung, tage = adapter.gesamtzahl()
                gesamt = Gesamtzahl(plattform=anzahl, beschreibung=beschreibung, tage=tage)
            except Exception as fehler:  # noqa: BLE001 - Gesamtzahl ist Zusatzinformation
                hinweise.append(f"Gesamtzahl nicht abrufbar: {type(fehler).__name__}: {str(fehler)[:160]}")
        else:
            hinweise.append("Plattform weist keine Gesamtzahl aus")
    return golden_ergebnis, gesamt, hinweise


def _rohdatei_wurzeln(kennung: str, konfiguration: PlattformKonfiguration) -> list[Path]:
    """Ordner mit Rohdateien der Plattform (und ihres Spiegels): Archiv des Servers und Ablage."""
    from ausschreibungen.crawler.ablage import datenverzeichnis

    daten = datenverzeichnis()
    return [w for k in dict.fromkeys([kennung, konfiguration.spiegel_von]) if k for w in (daten / "raw" / "archive" / k, daten / "raw" / k)]


PARALLEL_STANDARD = 8


@dataclass
class _LiveTeil:
    golden: GoldenErgebnis | None = None
    gesamtzahl: Gesamtzahl | None = None
    hinweise: list[str] = field(default_factory=list)
    dauer_s: float = 0.0


def _host(konfiguration: PlattformKonfiguration) -> str:
    host = urlsplit(str(konfiguration.basis_url)).hostname or konfiguration.kennung
    return host.removeprefix("www.")


def _live_parallel(
    plattformen: dict[str, PlattformKonfiguration], golden_verzeichnis: Path, jetzt: Callable[[], datetime], melden: Melden, parallel: int
) -> dict[str, _LiveTeil]:
    """Live-Teil (Golden-Abrufe, Gesamtzahl) parallel, je Host eine Kette wie im Nachtlauf (12.11.2026: nacheinander
    brauchten 45 Plattformen 76 min, je Plattform rund 30 s Wartezeit durch den Mindestabstand). Plattformen eines
    Hosts laufen nacheinander, damit der Mindestabstand je Host gilt. Meldungen erscheinen je Plattform am Stück."""
    ketten: dict[str, list[str]] = {}
    for kennung, konfiguration in plattformen.items():
        ketten.setdefault(_host(konfiguration), []).append(kennung)
    ergebnisse: dict[str, _LiveTeil] = {}
    sperre = threading.Lock()

    def kette(kennungen: list[str]) -> None:
        for kennung in kennungen:
            zeilen: list[str] = []
            teil = _LiveTeil()
            start = time.monotonic()
            try:
                teil.golden, teil.gesamtzahl, hinweise = golden_pruefen(kennung, plattformen[kennung], golden_verzeichnis, jetzt(), zeilen.append)
                teil.hinweise.extend(hinweise)
            except Exception as fehler:  # noqa: BLE001 - eine Plattform hält die anderen nicht auf
                teil.hinweise.append(f"Live-Prüfung abgebrochen: {type(fehler).__name__}: {str(fehler)[:200]}")
            teil.dauer_s = time.monotonic() - start
            with sperre:
                ergebnisse[kennung] = teil
                for zeile in zeilen:
                    melden(zeile)

    with ThreadPoolExecutor(max_workers=max(1, parallel)) as pool:
        for zukunft in [pool.submit(kette, k) for k in ketten.values()]:
            zukunft.result()
    return ergebnisse


def validieren(
    url: str,
    kennungen: list[str] | None = None,
    *,
    konfig_verzeichnis: Path,
    golden_verzeichnis: Path,
    live: bool = True,
    melden: Melden = lambda _: None,
    jetzt: Callable[[], datetime] = lambda: datetime.now(timezone.utc),
    parallel: int = PARALLEL_STANDARD,
) -> list[PlattformErgebnis]:
    plattformen = aktive_plattformen(konfig_verzeichnis, kennungen)
    ergebnisse: list[PlattformErgebnis] = []
    live_teile = _live_parallel(plattformen, golden_verzeichnis, jetzt, melden, parallel) if live else {}
    engine = db.engine_fuer(url)
    try:
        for kennung, konfiguration in plattformen.items():
            start = time.monotonic()
            ergebnis = PlattformErgebnis(kennung=kennung, spiegel=konfiguration.spiegel_von is not None)
            messer = Lastmesser().__enter__()
            teil = live_teile.get(kennung)
            with Session(engine) as sitzung:
                # Start = jetzt minus Dauer des eigenen Live-Teils: sonst enthielte die Spanne im Laufprotokoll die
                # Wartezeit auf die langsamste Kette (Befund 12.11.2026: alle Läufe „26 min“)
                beginn = jetzt() - timedelta(seconds=teil.dauer_s) if teil else jetzt()
                lauf = LaufprotokollZeile(art="validierung", quelle=kennung, modus="live" if live else "offline", gestartet_am=beginn, status="laeuft")
                sitzung.add(lauf)
                sitzung.commit()
                ergebnis.lauf_id = lauf.id
                try:
                    if teil is not None:
                        ergebnis.golden, ergebnis.gesamtzahl = teil.golden, teil.gesamtzahl
                        ergebnis.hinweise.extend(teil.hinweise)
                        start -= teil.dauer_s
                    else:
                        ergebnis.hinweise.append("ohne Live-Abrufe (Golden-Set und Gesamtzahl nicht geprüft)")
                    moment = jetzt()
                    if ergebnis.gesamtzahl is not None:
                        ergebnis.gesamtzahl.datenbank = datenbank_vergleichszahl(sitzung, kennung, ergebnis.gesamtzahl.tage, moment)
                    ergebnis.vollstaendigkeit = voll.messen(sitzung, kennung, moment)
                    if ergebnis.spiegel and ergebnis.vollstaendigkeit.datensaetze == 0:
                        ergebnis.hinweise.append(f"Spiegel von {konfiguration.spiegel_von} ohne eigene Datensätze im Zeitraum (Schwellen nicht anwendbar)")
                finally:
                    ergebnis.dauer_s = time.monotonic() - start
                    messer.__exit__(None, None, None)
                    ergebnis.last = messer.ergebnis()
                    _lauf_beenden(sitzung, lauf, ergebnis, jetzt())
            for zeile in bericht(ergebnis):
                melden(zeile)
            ergebnisse.append(ergebnis)
    finally:
        engine.dispose()
    return ergebnisse


def datenbank_vergleichszahl(sitzung: Session, kennung: str, tage: int, moment: datetime) -> int:
    """Vergleichszahl zur Gesamtzahl der Plattform: ``tage`` > 0 = Bekanntmachungen, die in den
    letzten ``tage`` Tagen veröffentlicht wurden; ``tage`` = 0 = Plattform nennt ihren aktuellen
    Bestand ohne Zeitfenster (HTML-Plattformen der Welle 1), verglichen mit allen Bekanntmachungen
    der Datenbank. Die Datenbank enthält dann auch nicht mehr angezeigte Bekanntmachungen und bei
    ``--seit`` nur einen Teil des Bestands; die Abweichung ist ein Hinweis, keine Schwelle.
    Fundstellen (Spiegelgruppen, 12.11.2026) zählen mit: Die Plattform listet sie, geladen sind sie
    unter einer anderen Kennung."""
    von = None if tage <= 0 else moment - timedelta(days=tage)
    bis = None if tage <= 0 else moment
    fundstellen = select(func.count()).select_from(FundstelleZeile).where(FundstelleZeile.quelle == kennung)
    if von is not None:
        fundstellen = fundstellen.where(FundstelleZeile.veroeffentlicht_am >= von, FundstelleZeile.veroeffentlicht_am <= bis)
    return voll.anzahl_bekanntmachungen(sitzung, kennung, von, bis) + int(sitzung.scalar(fundstellen) or 0)


def _lauf_beenden(sitzung: Session, lauf: LaufprotokollZeile, ergebnis: PlattformErgebnis, ende: datetime) -> None:
    lauf.beendet_am = ende
    lauf.status = ergebnis.status if ergebnis.vollstaendigkeit is not None else "abgebrochen"
    lauf.verarbeitet = ergebnis.vollstaendigkeit.datensaetze_gesamt if ergebnis.vollstaendigkeit else 0
    lauf.fehler = len(ergebnis.unterschreitungen)
    lauf.details = ergebnis.details()
    if ergebnis.unterschreitungen:
        text = f"Validierung {ergebnis.kennung}: Schwelle unterschritten – " + "; ".join(ergebnis.unterschreitungen)
        sitzung.add(WarnungZeile(erstellt_am=ende, stufe="warnung", art="validierung", quelle=ergebnis.kennung, nachricht=text, lauf_id=lauf.id))
    if ergebnis.golden is not None and ergebnis.golden.treffer < ergebnis.golden.felder:
        g = ergebnis.golden
        text = f"Golden-Set {ergebnis.kennung}: {g.treffer} von {g.felder} Feldern stimmen ({g.geladen} von {g.anzahl} Einträgen geladen)"
        sitzung.add(WarnungZeile(erstellt_am=ende, stufe="info", art="validierung", quelle=ergebnis.kennung, nachricht=text, lauf_id=lauf.id))
    sitzung.commit()


def _tsd(zahl: int) -> str:
    """Ganzzahl mit Tausenderpunkt (nur die Zahl, nicht der übrige Text der Zeile)."""
    return f"{zahl:,}".replace(",", ".")


def _pz(wert: float | None) -> str:
    return "–" if wert is None else f"{wert:.1f} %"


def _volltext_zeile(k: str, v: Vollstaendigkeit, praefix: str) -> str:
    herkunft = ", ".join(f"{q} {_tsd(n)}" for q, n in sorted(v.volltext_je_quelle.items())) or "keiner"
    zeile = f"{k}: {praefix}Volltext {_pz(v.volltext_prozent)} ({_tsd(v.volltext_gefuellt)} von {_tsd(v.datensaetze)}; aus {herkunft}; ohne Schwelle)"
    if v.seitentexte:
        wege = ", ".join(f"{w} {_tsd(n)}" for w, n in sorted(v.seitenreste_je_weg.items()))
        zeile += f"; Seitenreste {_pz(v.seitenreste_prozent)} ({_tsd(v.seitenreste)} von {_tsd(v.seitentexte)} Seitentexten{'; ' + wege if wege else ''}" \
                 f"{'; z. B. ' + ', '.join(v.seitenreste_beispiele[:3]) if v.seitenreste_beispiele else ''})"
    return zeile


def _leer_zeilen(k: str, v: Vollstaendigkeit, praefix: str) -> list[str]:
    zeilen = []
    for feld, anzahl in sorted(v.leer_anzahl.items(), key=lambda p: -p[1]):
        beispiele = ", ".join(v.leer_beispiele.get(feld, [])[:3])
        zeilen.append(f"{k}:   {praefix}leer {feld}: {anzahl} (z. B. {beispiele})")
    return zeilen


def bericht(ergebnis: PlattformErgebnis, mit_status: bool = True) -> list[str]:
    """Lesbare Zeilen je Plattform für CLI und Protokoll; ``mit_status=False`` ohne Schlusszeile
    (``--nur-golden``: kein Lauf, keine Schwellen)."""
    k = ergebnis.kennung
    zeilen: list[str] = []
    if ergebnis.golden is not None:
        g = ergebnis.golden
        roh = f"; {g.aus_rohdatei} davon aus Rohdateien (live nicht mehr abrufbar)" if g.aus_rohdatei else ""
        zeilen.append(f"{k}: Golden-Set {g.anzahl} Einträge, {g.geladen} geladen, {g.treffer} von {g.felder} Feldern stimmen, Trefferquote {_pz(g.quote_prozent)}{roh}")
        for e in g.eintraege:
            if e.geladen and e.aus_rohdatei:
                zeilen.append(f"{k}:   {e.eintrag.quell_id} aus Rohdatei {e.aus_rohdatei} (live: {e.live_fehler})")
            for a in e.abweichungen:
                zeilen.append(f"{k}:   {e.eintrag.quell_id} {a}")
            if not e.geladen:
                zeilen.append(f"{k}:   {e.eintrag.quell_id} nicht geladen: {e.fehler}")
    if ergebnis.gesamtzahl is not None:
        z = ergebnis.gesamtzahl
        zeitraum = f"in {z.tage} Tagen" if z.tage > 0 else "insgesamt"
        vergleich = f"Datenbank {_tsd(z.datenbank)} Bekanntmachungen {zeitraum}, Abweichung {_pz(z.abweichung_prozent)}" if z.datenbank is not None else "Datenbank nicht geprüft"
        zeilen.append(f"{k}: Gesamtzahl Plattform {_tsd(z.plattform)} ({z.beschreibung}), {vergleich}")
    v = ergebnis.vollstaendigkeit
    if v is not None:
        u = v.uebernahmen
        umfang = f"{v.datensaetze} Datensätze" + (" ohne Übernahmen" if u is not None else "")
        zeilen.append(
            f"{k}: {umfang} ({voll.ZEITRAUM_TAGE} Tage, davon {v.auftragsbekanntmachungen} Auftragsbekanntmachungen): "
            f"Beschreibung {_pz(v.beschreibung_prozent)} (Schwelle {voll.SCHWELLE_BESCHREIBUNG_PROZENT:g} %), "
            f"Kernfelder {_pz(v.kernfelder_prozent)} (Schwelle {voll.SCHWELLE_KERNFELDER_PROZENT:g} %)"
        )
        zeilen.append(_volltext_zeile(k, v, ""))
        zeilen.extend(_leer_zeilen(k, v, ""))
        if u is not None:
            zeilen.append(
                f"{k}: {voll.UEBERNAHME_BESCHREIBUNG.get(k, 'Übernahmen')}: {u.datensaetze} Datensätze, davon {u.auftragsbekanntmachungen} Auftragsbekanntmachungen: "
                f"Beschreibung {_pz(u.beschreibung_prozent)} (Schwelle {voll.SCHWELLE_BESCHREIBUNG_PROZENT:g} %), "
                f"Kernfelder {_pz(u.kernfelder_prozent)} (gesondert ausgewiesen, ohne Schwelle)"
            )
            zeilen.append(_volltext_zeile(k, u, "Übernahmen "))
            zeilen.extend(_leer_zeilen(k, u, "Übernahmen "))
        fuellgrad = ", ".join(f"{feld} {_pz(p)}" for feld, p in v.fuellgrad_prozent().items())
        zeilen.append(f"{k}: Füllgrad übrige Zielfelder{' (ohne Übernahmen)' if u is not None else ''}: {fuellgrad}")
    for hinweis in ergebnis.hinweise:
        zeilen.append(f"{k}: Hinweis: {hinweis}")
    if mit_status:
        status = "UNTERSCHRITTEN – " + "; ".join(ergebnis.unterschreitungen) if ergebnis.unterschreitungen else "ok"
        zeilen.append(f"{k}: Validierung #{ergebnis.lauf_id if ergebnis.lauf_id is not None else '-'}: Status {status}")
    return zeilen
