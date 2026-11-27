"""Tageszahlen je Plattform und Einbruchsregel (Phase 11, GOAL.md Abschnitt 11).

Tageszahlen kommen aus den Crawl-Läufen des Notebooks (``laufprotokoll`` art ``crawl``, ohne
``volltext-nachladen``): je Plattform und Kalendertag (Europe/Berlin, Start des Laufs) die Summen
von verarbeitet (= geladen), neu, geändert (neue Versionen) und Fehler. Ein Tag ohne Crawl-Lauf hat
keinen Wert (≠ 0): er ist ein Ausfall, kein Einbruch.

Einbruch: Tageswert < ``schwelle_prozent`` % des Medians derselben Wochentage der letzten ``wochen``
Wochen (nur Tage mit Lauf). Referenzmedian 0 → keine Warnung (z. B. Sonntage). Weniger als
``wochen`` Referenztage → Hinweis statt Warnung.
"""

from __future__ import annotations

import statistics
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.orm import Session

from ausschreibungen.dashboard.konfig import Einbruch
from ausschreibungen.model.tabellen import LaufprotokollZeile

BERLIN = ZoneInfo("Europe/Berlin")
OHNE_TAGESZAHL = frozenset({"volltext-nachladen"})  # Crawl-Modi, die keine Bekanntmachungen zählen


def berliner_tag(zeit: datetime) -> date:
    return (zeit if zeit.tzinfo else zeit.replace(tzinfo=timezone.utc)).astimezone(BERLIN).date()


@dataclass
class Tageswert:
    laeufe: int = 0
    verarbeitet: int = 0
    neu: int = 0
    geaendert: int = 0
    fehler: int = 0
    status: list[str] = field(default_factory=list)

    def wert(self, messgroesse: str) -> int:
        return getattr(self, messgroesse)


def tageszahlen(sitzung: Session, von: date, bis: date) -> dict[str, dict[date, Tageswert]]:
    """{Plattform: {Tag: Tageswert}} für die Tage ``von`` bis ``bis`` (einschließlich)."""
    beginn = datetime.combine(von - timedelta(days=1), datetime.min.time(), tzinfo=timezone.utc)
    laeufe = sitzung.scalars(
        select(LaufprotokollZeile).where(LaufprotokollZeile.art == "crawl", LaufprotokollZeile.gestartet_am >= beginn)
    )
    ergebnis: dict[str, dict[date, Tageswert]] = defaultdict(dict)
    for lauf in laeufe:
        if lauf.quelle is None or (lauf.modus or "") in OHNE_TAGESZAHL:
            continue
        tag = berliner_tag(lauf.gestartet_am)
        if not von <= tag <= bis:
            continue
        w = ergebnis[lauf.quelle].setdefault(tag, Tageswert())
        w.laeufe += 1
        w.verarbeitet += lauf.verarbeitet or 0
        w.neu += lauf.neu or 0
        w.geaendert += lauf.geaendert or 0
        w.fehler += lauf.fehler or 0
        w.status.append(lauf.status)
    return dict(ergebnis)


@dataclass(frozen=True)
class Einbruchsbefund:
    tag: date
    art: str  # "einbruch" (Warnung) oder "hinweis" (zu wenig Historie)
    erwartet: float  # Referenzmedian
    tatsaechlich: int
    referenz: tuple[int, ...]


def einbruch(werte: dict[date, int], tag: date, regel: Einbruch) -> Einbruchsbefund | None:
    """Prüft einen Tag einer Plattform; ``werte`` nur für Tage mit Crawl-Lauf."""
    if tag not in werte:
        return None
    referenz = tuple(werte[tag - timedelta(days=7 * k)] for k in range(1, regel.wochen + 1) if tag - timedelta(days=7 * k) in werte)
    if not referenz:
        return None
    median = statistics.median(referenz)
    if median == 0 or werte[tag] >= regel.schwelle_prozent / 100 * median:
        return None
    return Einbruchsbefund(tag, "einbruch" if len(referenz) >= regel.wochen else "hinweis", float(median), werte[tag], referenz)
