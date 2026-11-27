"""Server-seitige Verarbeitung (GOAL.md Abschnitt 7, Phase 6): Import der Rohdateien aus
``raw/incoming/`` nach PostgreSQL und ``raw/archive/``, Reparse des Archivs, Gruppenschlüssel für
Dubletten über Quellen und Text-Aufbereitung aus HTML/PDF.

* ``pipeline``: ``importieren``, ``reparsen``, Versions- und Gruppenlogik, Archivierung
* ``quellen``: Dateiparser je Plattform (Registry)
* ``gruppen``: Gruppenschlüssel (Referenznummer + Auftraggeber, ersatzweise Titel + Frist + Auftraggeber)
* ``text``: ``text_aus_html``, ``text_aus_pdf``, ``aufbereiten``
"""

from ausschreibungen.importer.pipeline import Ergebnis, importieren, reparsen, zusammenfassung

__all__ = ["Ergebnis", "importieren", "reparsen", "zusammenfassung"]
