"""Rohdatenablage: ``<daten>/raw/<kennung>/<JJJJ-MM-TT>/<dateiname>`` (GOAL.md Abschnitt 6).

Rohdateien werden nie verändert oder überschrieben (Invariante 6). Liegt unter dem Zielnamen
schon eine Datei mit anderem Inhalt, bekommt die neue Datei das Suffix ``.2``, ``.3`` … vor der
Endung. Das Datenverzeichnis kommt aus ``AUSSCHREIBUNGEN_DATEN`` (Standard ``~/daten``).
"""

from __future__ import annotations

import os
from datetime import date
from pathlib import Path

UMGEBUNGSVARIABLE = "AUSSCHREIBUNGEN_DATEN"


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

    def zielordner(self, kennung: str, tag: date) -> Path:
        return self.raw / kennung / tag.isoformat()

    def speichern(self, kennung: str, tag: date, dateiname: str, inhalt: bytes) -> tuple[Path, bool]:
        """Legt die Datei ab. Liefert (Pfad, neu_geschrieben). Gleicher Inhalt unter gleichem
        Namen wird nicht erneut geschrieben; anderer Inhalt bekommt ein Zählsuffix."""
        ordner = self.zielordner(kennung, tag)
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
