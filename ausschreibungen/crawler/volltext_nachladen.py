"""Bekanntmachungs-PDFs für schon gespeicherte Bekanntmachungen nachladen (Volltext, Schritt 2,
10.11.2026; Befehl ``ausschreibungen volltext-nachladen <kennung>``, Live-Zugriff, nie in pytest).

Geht die gesehenen Bekanntmachungen der Plattform im Status durch (Reihenfolge unten). Für jede, zu
der noch keine Begleitdatei im Status steht und deren Fortschritt ``volltext:<quell_id>`` nicht
``fertig`` oder ``leer`` ist, fragt es den Adapter (``begleitdateien_nachladen``) mit der
gespeicherten Rohdatei, legt die PDFs im Tagesordner der Bekanntmachung ab (``begleit.py``) und
trägt sie in den Status ein; die nächste Übergabe bringt sie zum Server. Fortschritt: ``fertig``
(n PDFs), ``leer`` (die Seite verlinkt kein Bekanntmachungs-PDF), ``gesperrt`` (robots.txt des
Download-Hosts verbietet den Abruf, z. B. ein anderer cosinex-Satellit), ``weg`` (Bekanntmachung
nicht mehr abrufbar) oder ``fehler`` (nächster Lauf versucht es erneut; ``anzahl`` zählt die
Versuche, nach ``HOECHSTENS_VERSUCHE`` gescheiterten Läufen ``aufgegeben``). Nach ``ABBRUCH_NACH``
Fehlern in Folge oder bei einer Bot-Sperre endet der Lauf (keine Umgehung).

Reihenfolge (11.11.2026): erst die noch nie versuchten Bekanntmachungen, dann die Wiederholungen,
jeweils älteste zuerst. Vorher standen zehn dauerhaft scheiternde dtvp-Einträge (Link liefert HTML
statt PDF) bei jedem Lauf vorn und lösten den Abbruch aus, bevor ein neuer Eintrag drankam.
Seit 22.12.2026 die nie versuchten nicht mehr älteste zuerst, sondern neueste und älteste im Wechsel
(``abwechselnd``; Befund service-bund/subreport: neue Ausschreibungen warteten wochenlang).
``leer`` schreibt der Lauf gesammelt (``SAMMELN`` Einträge je Transaktion): der Datenservice prüft
nachts Tausende Bekanntmachungen ohne Netzabruf, und Einzel-Commits in dichter Folge sperrten im
parallelen Nachtlauf andere Schreiber über die Wartezeit hinaus aus (RIB, 11.11.2026).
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
from ausschreibungen.messung import Lastmesser
from ausschreibungen.model.eforms import inhalts_hash

ABBRUCH_NACH = 10
HOECHSTENS_VERSUCHE = 3
SAMMELN = 200
FORTSCHRITT_PRAEFIX = "volltext:"
# Endgültig: fertig (PDFs geladen), leer (kein PDF verlinkt), gesperrt (robots.txt), weg (nicht mehr
# abrufbar), aufgegeben (HOECHSTENS_VERSUCHE Läufe mit Fehler)
ERLEDIGT = ("fertig", "leer", "gesperrt", "weg", "aufgegeben")


@dataclass
class NachladeErgebnis:
    lauf_id: int
    geprueft: int = 0
    mit_pdf: int = 0
    pdfs: int = 0
    ohne_pdf: int = 0
    gesperrt: int = 0  # robots.txt des Download-Hosts verbietet den Abruf
    weg: int = 0  # Bekanntmachung auf der Plattform nicht mehr abrufbar
    fehler: int = 0
    aufgegeben: int = 0  # davon nach HOECHSTENS_VERSUCHE gescheiterten Läufen endgültig
    abgebrochen: str | None = None
    fehlerbeispiele: list[str] = field(default_factory=list)

    @property
    def status(self) -> str:
        if self.abgebrochen:
            return "abgebrochen"
        return "fehler" if self.fehler and not (self.mit_pdf or self.ohne_pdf or self.gesperrt or self.weg) else "ok"


def offene_bekanntmachungen(status: Status, kennung: str) -> list[Gesehen]:
    """Gesehene Bekanntmachungen (keine Begleitdateien) ohne Begleitdatei und ohne erledigten
    Nachlade-Fortschritt: erst die nie versuchten (neueste und älteste im Wechsel, ``abwechselnd``),
    dann die Wiederholungen, älteste zuerst."""
    return [g for g, _ in _offene_mit_versuchen(status, kennung)]


def _offene_mit_versuchen(status: Status, kennung: str) -> list[tuple[Gesehen, int]]:
    with status.sitzung() as s:
        s.expire_on_commit = False
        alle = list(s.scalars(select(Gesehen).where(Gesehen.quelle == kennung, Gesehen.geloescht_am.is_(None)).order_by(Gesehen.id)))
        erledigt: set[str] = set()
        versuche: dict[str, int] = {}
        for f in s.scalars(select(Fortschritt).where(Fortschritt.quelle == kennung, Fortschritt.schluessel.like(f"{FORTSCHRITT_PRAEFIX}%"))):
            qid = f.schluessel.removeprefix(FORTSCHRITT_PRAEFIX)
            if f.status in ERLEDIGT:
                erledigt.add(qid)
            elif f.status == "fehler":
                versuche[qid] = max(1, f.anzahl or 0)  # vor dem 11.11.2026 stand dort 0
    mit_begleit = {g.quell_id.split("#", 1)[0] for g in alle if begleit.ist_status_id(g.quell_id)}
    # je Quell-ID einmal, mit der zuletzt gesehenen Fassung (Datenservice: mehrere Versionen derselben Notice-ID)
    je_id: dict[str, Gesehen] = {}
    for g in alle:
        if not begleit.ist_begleit_id(g.quell_id) and g.quell_id not in mit_begleit and g.quell_id[: 64 - len(FORTSCHRITT_PRAEFIX)] not in erledigt:
            je_id[g.quell_id] = g
    paare = sorted(((g, versuche.get(g.quell_id[: 64 - len(FORTSCHRITT_PRAEFIX)], 0)) for g in je_id.values()), key=lambda p: p[0].id)
    return abwechselnd([p for p in paare if p[1] == 0]) + [p for p in paare if p[1] > 0]


def abwechselnd(liste: list) -> list:
    """Neueste und älteste im Wechsel (22.12.2026): ``liste`` aufsteigend nach Alter der Erfassung; Ergebnis letzter, erster,
    vorletzter, zweiter, … Anlass: service-bund hatte 15.336 offene Einträge, eine Nacht schafft 450–1.700; die ältesten zuerst
    ließ neue Ausschreibungen mit laufender Frist wochenlang ohne Volltext (E37248672 auf Platz 2.754). So kommen neue sofort dran,
    und der Rückstand schrumpft trotzdem weiter."""
    ergebnis, vorn, hinten = [], 0, len(liste) - 1
    while vorn <= hinten:
        ergebnis.append(liste[hinten])
        if vorn < hinten:
            ergebnis.append(liste[vorn])
        vorn, hinten = vorn + 1, hinten - 1
    return ergebnis


def nachladen(
    adapter, status: Status, ablage: Ablage, limit: int | None = None, melden: Callable[[str], None] = lambda _: None,
    zeitbudget_s: float | None = None, uhr: Callable[[], float] = time.monotonic,
) -> NachladeErgebnis:
    """``zeitbudget_s``: nach so vielen Sekunden keine weitere Bekanntmachung beginnen (Rest im nächsten Lauf)."""
    beginn = uhr()
    kennung = adapter.kennung
    lauf_id = status.lauf_beginnen("crawl", kennung, "volltext-nachladen")
    ergebnis = NachladeErgebnis(lauf_id=lauf_id)
    in_folge = 0
    messer = Lastmesser().__enter__()  # CPU/RAM des Laufs (Phase 12, Messwerte)
    leer: list[str] = []  # Fortschritt „leer“, gesammelt geschrieben

    def leer_schreiben() -> None:
        if leer:
            status.fortschritt_setzen_viele(kennung, [(s, "leer", 0) for s in leer])
            leer.clear()

    try:
        for eintrag, versuche in _offene_mit_versuchen(status, kennung):
            if limit is not None and ergebnis.geprueft >= limit:
                break
            if zeitbudget_s is not None and uhr() - beginn >= zeitbudget_s:
                melden(f"  Zeitbudget {zeitbudget_s / 60:.0f} min erreicht, Rest im nächsten Lauf")
                break
            pfad = ablage.raw / eintrag.pfad
            if not pfad.exists():
                continue
            ergebnis.geprueft += 1
            schluessel = f"{FORTSCHRITT_PRAEFIX}{eintrag.quell_id}"[:64]
            try:
                pdfs = adapter.begleitdateien_nachladen(pfad.read_bytes(), eintrag.quell_id)
            except BotSperre as fehler:
                ergebnis.fehler += 1
                ergebnis.abgebrochen = f"{type(fehler).__name__}: {fehler}"
                melden(f"  Abbruch bei {eintrag.quell_id}: {fehler}")
                break
            except RobotsVerbot as fehler:
                # robots.txt eines anderen Hosts (z. B. Satellit s2.dtvp.de, Befund 10.11.2026) sperrt nur diese Bekanntmachung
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
            except Exception as fehler:  # noqa: BLE001 - je Bekanntmachung für sich; nächster Lauf versucht es erneut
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
            if not pdfs:
                ergebnis.ohne_pdf += 1
                leer.append(schluessel)
                if len(leer) >= SAMMELN:
                    leer_schreiben()
                continue
            tag, ohne_datum = ordner_tag(eintrag.pfad.split("/")[1])
            jetzt = datetime.now(timezone.utc)
            for nr, inhalt in enumerate(pdfs, start=1):
                ziel, _ = ablage.speichern(kennung, tag, begleit.dateiname(eintrag.quell_id, nr), inhalt, ohne_datum=ohne_datum)
                status.merken(kennung, begleit.status_id(eintrag.quell_id, nr), 1, inhalts_hash(inhalt), ablage.relativ(ziel), jetzt, None, None)
            ergebnis.mit_pdf += 1
            ergebnis.pdfs += len(pdfs)
            status.fortschritt_setzen(kennung, schluessel, "fertig", len(pdfs))
            melden(f"  {eintrag.quell_id}: {len(pdfs)} PDF ({sum(len(p) for p in pdfs) // 1024} KB)")
            if ergebnis.geprueft % 100 == 0:
                melden(f"  … {ergebnis.geprueft} geprüft, {ergebnis.mit_pdf} mit PDF, {ergebnis.ohne_pdf} ohne, {ergebnis.fehler} Fehler")
    finally:
        leer_schreiben()
        messer.__exit__(None, None, None)
        status.lauf_beenden(
            lauf_id,
            ergebnis.status,
            ergebnis.geprueft,
            ergebnis.pdfs,
            0,
            ergebnis.fehler,
            details={"mit_pdf": ergebnis.mit_pdf, "ohne_pdf": ergebnis.ohne_pdf, "gesperrt": ergebnis.gesperrt, "weg": ergebnis.weg, "aufgegeben": ergebnis.aufgegeben, "abgebrochen": ergebnis.abgebrochen, "fehlerbeispiele": ergebnis.fehlerbeispiele, "limit": limit,
                     "last": messer.ergebnis()},
        )
    return ergebnis
