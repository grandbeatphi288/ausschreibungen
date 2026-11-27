"""Adapter-Schnittstelle des Crawler-Frameworks (GOALS/GOAL.md Abschnitt 4, Phase 3).

Ein Adapter je Plattform mit drei getrennten Schritten:

* ``list(status, modus, seit)``: liefert Aufträge (Einheiten eines Abrufs) für neue oder
  geänderte Bekanntmachungen seit dem gespeicherten Stand. Beim Datenservice ist ein Auftrag
  ein Veröffentlichungstag (Tagesexport), bei HTML-Plattformen typischerweise eine
  Bekanntmachungs-ID aus einer Trefferliste.
* ``fetch(auftrag)``: lädt die Rohdatei(en) zu einem Auftrag, unverändert (bytes).
* ``parse(rohdaten, abgerufen_am, quell_url)``: reine Funktion Rohdatei → ``Bekanntmachung``;
  offline gegen Fixtures testbar, greift nie auf das Netz zu.

Der Lauf (``lauf.py``) kümmert sich um Hash-Vergleich, Ablage, Status und Protokoll; der Adapter
kennt nur seine Plattform.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime
from typing import TYPE_CHECKING, Iterator, Literal, Protocol

from ausschreibungen.model.schema import Bekanntmachung

if TYPE_CHECKING:
    from ausschreibungen.crawler.status import Status

Modus = Literal["incremental", "full"]


@dataclass(frozen=True)
class Auftrag:
    """Eine Abrufeinheit. ``schluessel`` ist der Fortschrittsschlüssel (z. B. ``2026-11-06``)."""

    schluessel: str
    beschreibung: str = ""
    daten: dict = field(default_factory=dict)


@dataclass
class Rohdatei:
    """Eine unverändert geladene Datei einer Bekanntmachung."""

    quell_id: str
    version: int
    inhalt: bytes
    dateiname: str
    quell_url: str
    tag: date
    geaendert_am: datetime | None = None
    veroeffentlicht_am: datetime | None = None
    # Begleitdatei (Bekanntmachungs-PDF, ``begleit.py``): wird gespeichert und übergeben, aber nicht geparst
    begleitdatei: bool = False


class Adapter(Protocol):
    kennung: str

    def list(self, status: "Status", modus: Modus, seit: date | None = None) -> Iterator[Auftrag]: ...

    def fetch(self, auftrag: Auftrag) -> list[Rohdatei]: ...

    def parse(self, rohdaten: bytes, abgerufen_am: datetime, quell_url: str, **kwargs) -> Bekanntmachung: ...
