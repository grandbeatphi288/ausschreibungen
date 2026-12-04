"""Importierte Texte je Tag und Plattform (04.12.2026): Diagramm auf der Dashboard-Seite und Warnung ``import_wenig``.

Gezählt werden neue Zeilen in ``bekanntmachung`` nach ``importiert_am`` (Tag in Europe/Berlin): neue Bekanntmachungen
und neue Versionen. Ein Reparse ändert ``importiert_am`` nicht und zählt nicht. Ein Tag ohne Importlauf (Reparse
ausgenommen) hat keinen Wert: Er ist kein Einbruch (Server aus, Nachtlauf ausgefallen), das meldet ``ausfall``.

Warnung: An einem Tag mit Importlauf kamen von einer Plattform weniger als ``schwelle_prozent`` % des Medians derselben
Wochentage der letzten ``wochen`` Wochen mit Importlauf, und dieser Median beträgt mindestens ``mindestens`` (bei
kleinen Quellen schwankt die Zahl ohnehin). Weniger Vergleichswochen ergeben einen Hinweis statt einer Warnung.
"""

from __future__ import annotations

import math
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta, timezone
from html import escape

from markupsafe import Markup
from sqlalchemy import select
from sqlalchemy.orm import Session

from ausschreibungen.dashboard.kennzahlen import BERLIN, berliner_tag, einbruch
from ausschreibungen.model.tabellen import BekanntmachungZeile as B
from ausschreibungen.model.tabellen import LaufprotokollZeile as L
from ausschreibungen.model.tabellen import WarnungZeile

HOECHSTENS_TAGE = 366
WOCHENTAGE = ("Mo", "Di", "Mi", "Do", "Fr", "Sa", "So")


def _beginn(tag: date) -> datetime:
    return datetime.combine(tag, time.min, tzinfo=BERLIN).astimezone(timezone.utc)


def importzahlen(sitzung: Session, von: date, bis: date, quelle: str | None = None) -> dict[str, dict[date, int]]:
    """{Plattform: {Tag: neue Zeilen}} für ``von`` bis ``bis`` (einschließlich)."""
    abfrage = select(B.quelle, B.importiert_am).where(B.importiert_am >= _beginn(von), B.importiert_am < _beginn(bis + timedelta(days=1)))
    if quelle:
        abfrage = abfrage.where(B.quelle == quelle)
    ergebnis: dict[str, dict[date, int]] = defaultdict(lambda: defaultdict(int))
    for q, zeit in sitzung.execute(abfrage.execution_options(yield_per=5000)):
        tag = berliner_tag(zeit)
        if von <= tag <= bis:
            ergebnis[q][tag] += 1
    return {q: dict(t) for q, t in ergebnis.items()}


def importtage(sitzung: Session, von: date, bis: date) -> set[date]:
    """Tage mit mindestens einem Importlauf (ohne Reparse)."""
    tage = set()
    for zeit, modus in sitzung.execute(select(L.gestartet_am, L.modus).where(L.art == "import", L.gestartet_am >= _beginn(von - timedelta(days=1)))):
        tag = berliner_tag(zeit)
        if modus != "reparse" and von <= tag <= bis:
            tage.add(tag)
    return tage


@dataclass(frozen=True)
class Wenigbefund:
    quelle: str
    tag: date
    erwartet: float
    tatsaechlich: int
    referenz: tuple[int, ...]
    hinweis: bool  # weniger Vergleichswochen als konfiguriert

    @property
    def grund(self) -> str:
        text = (f"importierte Texte unter {self.schwelle:g} % des Medians der {len(self.referenz)} letzten {WOCHENTAGE[self.tag.weekday()]} "
                f"mit Import ({', '.join(map(str, self.referenz))})")
        return text + ("; zu wenig Vergleichswochen, daher Hinweis statt Warnung" if self.hinweis else "")

    schwelle: float = 50


def wenig_importiert(sitzung: Session, regel, tage: list[date]) -> list[Wenigbefund]:
    """Befunde für die Prüftage ``tage``; ``regel`` hat ``schwelle_prozent``, ``wochen`` und ``mindestens``."""
    von, bis = min(tage) - timedelta(days=7 * regel.wochen), max(tage)
    lauftage = importtage(sitzung, von, bis)
    befunde = []
    for quelle, je_tag in sorted(importzahlen(sitzung, von, bis).items()):
        werte = {t: je_tag.get(t, 0) for t in lauftage}
        for tag in sorted(tage):
            b = einbruch(werte, tag, regel)
            if b is not None and b.erwartet >= regel.mindestens:
                befunde.append(Wenigbefund(quelle, tag, b.erwartet, b.tatsaechlich, b.referenz, b.art == "hinweis", regel.schwelle_prozent))
    return befunde


def _rund(zahl: int) -> int:
    """Obergrenze der Achse: 1, 2, 2,5 oder 5 mal einer Zehnerpotenz."""
    if zahl <= 4:
        return 4
    potenz = 10 ** math.floor(math.log10(zahl))
    return next(int(f * potenz) for f in (1, 2, 2.5, 5, 10) if f * potenz >= zahl)


def _tsd(zahl: int) -> str:
    return f"{zahl:,}".replace(",", ".")


@dataclass
class Importdiagramm:
    von: date
    bis: date
    quelle: str | None
    quellen: list[str]
    werte: dict[date, int]
    lauftage: set[date]
    wenig: dict[date, list[str]] = field(default_factory=dict)  # Tag → Gründe bzw. Plattformen mit Warnung

    @property
    def tage(self) -> list[date]:
        return [self.von + timedelta(days=i) for i in range((self.bis - self.von).days + 1)]

    @property
    def gesamt(self) -> int:
        return sum(self.werte.values())

    def svg(self) -> Markup:
        tage = self.tage
        breite, hoehe, links, unten, oben, rechts = 960, 240, 52, 30, 10, 8
        flaeche_b, flaeche_h = breite - links - rechts, hoehe - oben - unten
        schritt = flaeche_b / len(tage)
        balken = max(1.0, schritt * 0.72)
        hoechst = _rund(max(self.werte.values(), default=0))
        wer = "alle Plattformen" if not self.quelle else self.quelle
        teile = [f'<svg class="importe" viewBox="0 0 {breite} {hoehe}" role="img" aria-label="Importierte Texte je Tag, {escape(wer)}, '
                 f'{self.von:%d.%m.%Y} bis {self.bis:%d.%m.%Y}, zusammen {_tsd(self.gesamt)}">']
        for k in range(5):
            wert = hoechst * k // 4
            y = oben + flaeche_h - flaeche_h * k / 4
            teile.append(f'<line class="raster" x1="{links}" x2="{breite - rechts}" y1="{y:.1f}" y2="{y:.1f}"/>'
                         f'<text class="achse" x="{links - 6}" y="{y + 4:.1f}" text-anchor="end">{_tsd(wert)}</text>')
        jeder = max(1, math.ceil(len(tage) / 12))
        for i, tag in enumerate(tage):
            x = links + i * schritt + (schritt - balken) / 2
            wert = self.werte.get(tag, 0)
            titel = f"{WOCHENTAGE[tag.weekday()]} {tag:%d.%m.%Y}: {_tsd(wert)} importiert"
            if tag not in self.lauftage and not wert:
                titel += " · kein Importlauf"
                teile.append(f'<rect class="leer" x="{x:.1f}" y="{oben + flaeche_h - 3}" width="{balken:.1f}" height="3"><title>{escape(titel)}</title></rect>')
            else:
                h = max(1.5, flaeche_h * wert / hoechst) if wert else 1.0
                rot = bool(self.quelle) and tag in self.wenig
                if tag in self.wenig:
                    titel += (" · auffällig wenig: " if self.quelle else " · auffällig wenig bei ") + "; ".join(self.wenig[tag])
                teile.append(f'<rect class="{"einbruch" if rot else "balken"}" x="{x:.1f}" y="{oben + flaeche_h - h:.1f}" width="{balken:.1f}" '
                             f'height="{h:.1f}"><title>{escape(titel)}</title></rect>')
            if i % jeder == 0:
                teile.append(f'<text class="achse" x="{links + i * schritt + schritt / 2:.1f}" y="{hoehe - 10}" text-anchor="middle">{tag:%d.%m.}</text>')
        teile.append("</svg>")
        return Markup("".join(teile))


def importdiagramm(sitzung: Session, von: date, bis: date, quelle: str | None = None) -> Importdiagramm:
    quellen = sorted(q for q in sitzung.scalars(select(B.quelle).distinct()) if q)
    werte: dict[date, int] = defaultdict(int)
    for je_tag in importzahlen(sitzung, von, bis, quelle).values():
        for tag, n in je_tag.items():
            werte[tag] += n
    wenig: dict[date, list[str]] = defaultdict(list)
    abfrage = select(WarnungZeile).where(WarnungZeile.art == "import_wenig", WarnungZeile.stufe == "warnung",
                                         WarnungZeile.bezugstag >= von, WarnungZeile.bezugstag <= bis)
    if quelle:
        abfrage = abfrage.where(WarnungZeile.quelle == quelle)
    for w in sitzung.scalars(abfrage.order_by(WarnungZeile.quelle)):
        wenig[w.bezugstag].append(f"erwartet {w.erwartet}, tatsächlich {w.tatsaechlich}" if quelle else f"{w.quelle} ({w.tatsaechlich} statt {w.erwartet})")
    return Importdiagramm(von, bis, quelle, quellen, dict(werte), importtage(sitzung, von, bis), dict(wenig))


def zeitraum(von: str | None, bis: str | None, heute: date, tage: int = 30) -> tuple[date, date]:
    """Zeitraum aus den Feldern der Seite; ungültige Angaben → die letzten ``tage`` Tage, höchstens ein Jahr."""
    try:
        b = date.fromisoformat(bis) if bis else heute
    except ValueError:
        b = heute
    try:
        v = date.fromisoformat(von) if von else b - timedelta(days=tage - 1)
    except ValueError:
        v = b - timedelta(days=tage - 1)
    if v > b:
        v, b = b, v
    return max(v, b - timedelta(days=HOECHSTENS_TAGE - 1)), b
