"""Verfahrensangaben für schon gespeicherte cosinex-Bekanntmachungen nachladen (12.11.2026; Befehl
``ausschreibungen verfahren-nachladen <kennung>``, Live-Zugriff, nie in pytest).

Die Seite „Verfahrensangaben“ (``…/de/processdata``) trägt Beschreibung, Anschrift und Kontakt des
Auftraggebers, Erfüllungsort und bei EU-Bekanntmachungen CPV, NUTS und Laufzeit (``begleit.py``). Neue
Bekanntmachungen bringt der Crawl mit; dieser Lauf holt sie für den Bestand nach: je gesehener
Bekanntmachung ohne Begleitdatei ``#verfahrensangaben`` und ohne erledigten Fortschritt ``verfahren:<id>``
ein bis zwei Abrufe (Verknüpfung aus der gespeicherten Übersicht; liegt der Projektraum auf einem anderen
Satelliten, führt ``/…/notice/<ID>`` dorthin). Die Datei wandert mit der nächsten Übergabe zum Server, der
Import verarbeitet die Bekanntmachung damit neu.

Fortschritt wie beim PDF-Nachladen (``volltext_nachladen.py``): ``fertig``, ``leer`` (Übersicht verlinkt
keine Verfahrensangaben), ``gesperrt`` (robots.txt), ``weg`` (nicht mehr abrufbar), ``fehler`` mit
Versuchszählung und ``aufgegeben`` nach drei gescheiterten Läufen; erst nie versuchte Einträge, dann
Wiederholungen; Abbruch nach zehn Fehlern in Folge oder bei einer Bot-Sperre (keine Umgehung).
"""

from __future__ import annotations

import time
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime, timezone

from sqlalchemy import select

from ausschreibungen.crawler import begleit
from ausschreibungen.crawler.ablage import Ablage, ordner_tag
from ausschreibungen.crawler.http import BotSperre, RobotsVerbot
from ausschreibungen.crawler.status import Fortschritt, Gesehen, Status
from ausschreibungen.crawler.volltext_nachladen import ABBRUCH_NACH, ERLEDIGT, HOECHSTENS_VERSUCHE, SAMMELN
from ausschreibungen.messung import Lastmesser
from ausschreibungen.model.eforms import inhalts_hash

FORTSCHRITT_PRAEFIX = "verfahren:"


@dataclass
class VerfahrenErgebnis:
    lauf_id: int
    geprueft: int = 0
    geladen: int = 0
    ohne: int = 0  # Übersicht verlinkt keine Verfahrensangaben
    gesperrt: int = 0
    weg: int = 0
    fehler: int = 0
    aufgegeben: int = 0
    abgebrochen: str | None = None
    fehlerbeispiele: list[str] = field(default_factory=list)

    @property
    def status(self) -> str:
        if self.abgebrochen:
            return "abgebrochen"
        return "fehler" if self.fehler and not (self.geladen or self.ohne or self.gesperrt or self.weg) else "ok"


def _schluessel(quell_id: str) -> str:
    return f"{FORTSCHRITT_PRAEFIX}{quell_id}"[:64]


def offene(status: Status, kennung: str) -> list[tuple[Gesehen, int]]:
    """(Bekanntmachung, bisherige Fehlversuche) ohne Verfahrensangaben: erst nie versuchte, dann Wiederholungen."""
    with status.sitzung() as s:
        s.expire_on_commit = False
        alle = list(s.scalars(select(Gesehen).where(Gesehen.quelle == kennung, Gesehen.geloescht_am.is_(None)).order_by(Gesehen.id)))
        erledigt: set[str] = set()
        versuche: dict[str, int] = {}
        for f in s.scalars(select(Fortschritt).where(Fortschritt.quelle == kennung, Fortschritt.schluessel.like(f"{FORTSCHRITT_PRAEFIX}%"))):
            if f.status in ERLEDIGT:
                erledigt.add(f.schluessel)
            elif f.status == "fehler":
                versuche[f.schluessel] = max(1, f.anzahl or 0)
    vorhanden = {g.quell_id.split("#", 1)[0] for g in alle if begleit.ist_verfahren_status_id(g.quell_id)}
    je_id: dict[str, Gesehen] = {}
    for g in alle:
        if not begleit.ist_begleit_id(g.quell_id) and g.quell_id not in vorhanden and _schluessel(g.quell_id) not in erledigt:
            je_id[g.quell_id] = g
    paare = [(g, versuche.get(_schluessel(g.quell_id), 0)) for g in je_id.values()]
    return sorted(paare, key=lambda p: (p[1] > 0, p[0].id))


def nachladen(
    adapter, status: Status, ablage: Ablage, limit: int | None = None, melden: Callable[[str], None] = lambda _: None,
    zeitbudget_s: float | None = None, uhr: Callable[[], float] = time.monotonic,
) -> VerfahrenErgebnis:
    if not hasattr(adapter, "verfahrensangaben"):
        raise ValueError(f"{adapter.kennung}: keine Verfahrensangaben (nur cosinex-Plattformen)")
    beginn = uhr()
    kennung = adapter.kennung
    ergebnis = VerfahrenErgebnis(lauf_id=status.lauf_beginnen("crawl", kennung, "verfahren-nachladen"))
    in_folge = 0
    leer: list[str] = []
    messer = Lastmesser().__enter__()

    def leer_schreiben() -> None:
        if leer:
            status.fortschritt_setzen_viele(kennung, [(s, "leer", 0) for s in leer])
            leer.clear()

    try:
        for eintrag, versuche in offene(status, kennung):
            if limit is not None and ergebnis.geprueft >= limit:
                break
            if zeitbudget_s is not None and uhr() - beginn >= zeitbudget_s:
                melden(f"  Zeitbudget {zeitbudget_s / 60:.0f} min erreicht, Rest im nächsten Lauf")
                break
            pfad = ablage.raw / eintrag.pfad
            if not pfad.exists():
                continue
            ergebnis.geprueft += 1
            schluessel = _schluessel(eintrag.quell_id)
            try:
                inhalt = adapter.verfahrensangaben(pfad.read_bytes(), eintrag.quell_id)
            except BotSperre as fehler:
                ergebnis.fehler += 1
                ergebnis.abgebrochen = f"{type(fehler).__name__}: {fehler}"
                melden(f"  Abbruch bei {eintrag.quell_id}: {fehler}")
                break
            except RobotsVerbot as fehler:
                in_folge = 0
                ergebnis.gesperrt += 1
                status.fortschritt_setzen(kennung, schluessel, "gesperrt", 0)
                melden(f"  gesperrt {eintrag.quell_id}: {fehler}")
                continue
            except begleit.NichtMehrVorhanden as fehler:
                in_folge = 0
                ergebnis.weg += 1
                status.fortschritt_setzen(kennung, schluessel, "weg", 0)
                melden(f"  weg {eintrag.quell_id}: {fehler}")
                continue
            except Exception as fehler:  # noqa: BLE001 - je Bekanntmachung für sich
                ergebnis.fehler += 1
                in_folge += 1
                text = f"{eintrag.quell_id}: {type(fehler).__name__}: {str(fehler)[:200]}"
                if len(ergebnis.fehlerbeispiele) < 50:
                    ergebnis.fehlerbeispiele.append(text)
                if versuche + 1 >= HOECHSTENS_VERSUCHE:
                    ergebnis.aufgegeben += 1
                    status.fortschritt_setzen(kennung, schluessel, "aufgegeben", versuche + 1)
                else:
                    status.fortschritt_setzen(kennung, schluessel, "fehler", versuche + 1)
                melden(f"  Fehler {text}")
                if in_folge >= ABBRUCH_NACH:
                    ergebnis.abgebrochen = f"{ABBRUCH_NACH} Fehler in Folge"
                    melden(f"  Abbruch: {ergebnis.abgebrochen}")
                    break
                continue
            in_folge = 0
            if not inhalt:
                ergebnis.ohne += 1
                leer.append(schluessel)
                if len(leer) >= SAMMELN:
                    leer_schreiben()
                continue
            tag, ohne_datum = ordner_tag(eintrag.pfad.split("/")[1])
            ziel, _ = ablage.speichern(kennung, tag, begleit.verfahren_dateiname(eintrag.quell_id), inhalt, ohne_datum=ohne_datum)
            status.merken(kennung, begleit.verfahren_status_id(eintrag.quell_id), 1, inhalts_hash(inhalt), ablage.relativ(ziel), datetime.now(timezone.utc), None, None)
            status.fortschritt_setzen(kennung, schluessel, "fertig", 1)
            ergebnis.geladen += 1
            if ergebnis.geprueft % 100 == 0:
                melden(f"  … {ergebnis.geprueft} geprüft, {ergebnis.geladen} geladen, {ergebnis.fehler} Fehler")
    finally:
        leer_schreiben()
        messer.__exit__(None, None, None)
        status.lauf_beenden(
            ergebnis.lauf_id, ergebnis.status, ergebnis.geprueft, ergebnis.geladen, 0, ergebnis.fehler,
            details={"ohne": ergebnis.ohne, "gesperrt": ergebnis.gesperrt, "weg": ergebnis.weg, "aufgegeben": ergebnis.aufgegeben, "abgebrochen": ergebnis.abgebrochen,
                     "fehlerbeispiele": ergebnis.fehlerbeispiele, "limit": limit, "last": messer.ergebnis()},
        )
    return ergebnis
