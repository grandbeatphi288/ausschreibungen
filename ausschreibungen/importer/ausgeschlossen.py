"""Rohdateien ohne Datensatz (Entscheidung des Nutzers, 01.12.2026).

Rohdateien bleiben unverändert im Archiv. Damit ein Reparse Zeilen nicht neu anlegt, die bewusst aus der Datenbank entfernt
wurden, stehen deren Prüfsummen in ``ausgeschlossen.tsv``: ``keine-vergabe`` (Sitzungen, Satzungen, Grundstücke, Anleitungen)
und ``doppelt`` (dieselbe dvv-Datei unter gewechselter Adresse, die zuerst gesehene Zeile bleibt).
"""

from __future__ import annotations

from functools import cache
from pathlib import Path

DATEI = Path(__file__).with_name("ausgeschlossen.tsv")


@cache
def hashes() -> frozenset[tuple[str, str]]:
    """(Quelle, Prüfsumme der Rohdatei)."""
    zeilen = DATEI.read_text(encoding="utf-8").splitlines()[1:]
    return frozenset((quelle, hash_wert) for hash_wert, quelle, _, _ in (z.split("\t") for z in zeilen if z))
