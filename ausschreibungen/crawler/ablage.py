"""Rohdatenablage: ``<daten>/raw/<kennung>/<JJJJ-MM-TT>/<dateiname>`` (GOAL.md Abschnitt 6).

Rohdateien werden nie verändert oder überschrieben (Invariante 6). Liegt unter dem Zielnamen
schon eine Datei mit anderem Inhalt, bekommt die neue Datei das Suffix ``.2``, ``.3`` … vor der
Endung. Das Datenverzeichnis kommt aus ``AUSSCHREIBUNGEN_DATEN`` (Standard ``~/daten``).

Der Ordner nennt den Tag der Veröffentlichung laut Liste der Quelle. Nennt sie keinen, ist es der Tag des Abrufs mit
dem Zusatz ``_eingang`` (``2026-11-28_eingang``, 28.11.2026): So bleibt die Angabe „kein Datum der Quelle“ bei der
Rohdatei und übersteht Übergabe, Archiv und Reparse. Ältere Ordner ohne Zusatz enthalten beides (``importer/datum.py``).
"""

from __future__ import annotations

import os
from datetime import date
from pathlib import Path

UMGEBUNGSVARIABLE = "AUSSCHREIBUNGEN_DATEN"
EINGANG_ZUSATZ = "_eingang"


def ordner_name(tag: date, ohne_datum: bool = False) -> str:
    return tag.isoformat() + (EINGANG_ZUSATZ if ohne_datum else "")


def ordner_tag(name: str) -> tuple[date, bool]:
    """(Tag, ohne Datum der Quelle) aus dem Ordnernamen; ValueError, wenn es kein Tagesordner ist."""
    ohne = name.endswith(EINGANG_ZUSATZ)
    return date.fromisoformat(name.removesuffix(EINGANG_ZUSATZ)), ohne


def datenverzeichnis(pfad: str | Path | None = None) -> Path:
    gewaehlt = pfad or os.environ.get(UMGEBUNGSVARIABLE) or (Path.home() / "daten")
    return Path(gewaehlt).expanduser()


class Ablage:
    def __init__(self, daten: str | Path | None = None) -> None:
        self.wurzel = datenverzeichnis(daten)
        self.raw = self.wurzel / "raw"
        self.state = self.wurzel / "state"
        self.logs = self.wurzel / "logs"
        for ordner in (self.raw, self.state, self.logs):
            ordner.mkdir(parents=True, exist_ok=True)

    def zielordner(self, kennung: str, tag: date, ohne_datum: bool = False) -> Path:
        return self.raw / kennung / ordner_name(tag, ohne_datum)

    def speichern(self, kennung: str, tag: date, dateiname: str, inhalt: bytes, ohne_datum: bool = False) -> tuple[Path, bool]:
        """Legt die Datei ab. Liefert (Pfad, neu_geschrieben). Gleicher Inhalt unter gleichem
        Namen wird nicht erneut geschrieben; anderer Inhalt bekommt ein Zählsuffix. ``ohne_datum``: Die
        Quelle nennt kein Veröffentlichungsdatum, ``tag`` ist der Abruftag."""
        ordner = self.zielordner(kennung, tag, ohne_datum)
        ordner.mkdir(parents=True, exist_ok=True)
        sicher = dateiname.replace("/", "_").replace("\\", "_")
        ziel = ordner / sicher
        zaehler = 1
        while ziel.exists():
            if ziel.read_bytes() == inhalt:
                return ziel, False
            zaehler += 1
            stamm, punkt, endung = sicher.rpartition(".")
            ziel = ordner / (f"{stamm}.{zaehler}.{endung}" if punkt else f"{sicher}.{zaehler}")
        tmp = ziel.with_name(ziel.name + ".part")
        tmp.write_bytes(inhalt)
        os.replace(tmp, ziel)
        return ziel, True

    def relativ(self, pfad: Path) -> str:
        return pfad.relative_to(self.raw).as_posix()
