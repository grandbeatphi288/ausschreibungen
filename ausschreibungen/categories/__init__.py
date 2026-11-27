"""Kategorien-Katalog und Zuordnung (Phase 9, GOAL.md Abschnitt 9).

* ``katalog``: ``config/kategorien.yaml`` laden und prüfen (≤ 250 Kategorien, zwei Ebenen, gültige CPV-Präfixe)
* ``zuordnung``: Kategorien und Auftragsart einer Bekanntmachung
* ``lauf``: ``ausschreibungen categorize``: Neuzuordnung in der Datenbank ohne Neu-Import
"""

from ausschreibungen.categories.katalog import MAX_KATEGORIEN, NICHT_ZUGEORDNET, Katalog, Kategorie, lade_katalog
from ausschreibungen.categories.zuordnung import auftragsart_ableiten, fuer_modell, kategorisieren

__all__ = ["MAX_KATEGORIEN", "NICHT_ZUGEORDNET", "Katalog", "Kategorie", "auftragsart_ableiten", "fuer_modell", "kategorisieren", "lade_katalog"]
