"""``config/dashboard.yaml`` laden und prüfen (Phase 11)."""

from __future__ import annotations

from datetime import date
from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, field_validator

STANDARD_PFAD = Path(__file__).resolve().parents[2] / "config" / "dashboard.yaml"
WarnArt = Literal["einbruch", "ausfall", "uebergabe", "platz", "validierung", "import_wenig", "liste_leer"]


class Einbruch(BaseModel):
    model_config = ConfigDict(extra="forbid")
    schwelle_prozent: float = Field(50, gt=0, le=100)
    wochen: int = Field(4, ge=1, le=12)
    messgroesse: Literal["neu", "verarbeitet"] = "neu"


class ImportEinbruch(BaseModel):
    """Auffällig wenig importierte Texte einer Plattform (``dashboard/importe.py``, 04.12.2026)."""

    model_config = ConfigDict(extra="forbid")
    schwelle_prozent: float = Field(50, gt=0, le=100)
    wochen: int = Field(4, ge=1, le=12)
    mindestens: int = Field(5, ge=0)  # Median darunter: keine Warnung (kleine Quellen schwanken)


class Unterdrueckung(BaseModel):
    """Eine Warnungsart (optional nur für eine Plattform, optional befristet) wird als „info“ statt
    „warnung“ gespeichert; ohne Begründung ungültig."""

    model_config = ConfigDict(extra="forbid")
    art: WarnArt
    quelle: str | None = None
    bis: date | None = None
    begruendung: str = Field(min_length=10)

    @field_validator("begruendung")
    @classmethod
    def _nicht_leer(cls, wert: str) -> str:
        if not wert.strip():
            raise ValueError("Begründung fehlt")
        return wert.strip()

    def trifft(self, art: str, quelle: str | None, tag: date) -> bool:
        return self.art == art and (self.quelle is None or self.quelle == quelle) and (self.bis is None or tag <= self.bis)


class DashboardKonfig(BaseModel):
    model_config = ConfigDict(extra="forbid")
    einbruch: Einbruch = Einbruch()
    import_einbruch: ImportEinbruch = ImportEinbruch()
    pruef_tage: int = Field(7, ge=1, le=60)
    platz_schwelle_prozent: int = Field(80, ge=1, le=100)
    uebergabe_fehlschlaege: int = Field(3, ge=1)
    verlauf_tage: int = Field(30, ge=7, le=120)
    unterdrueckungen: list[Unterdrueckung] = Field(default_factory=list)

    def unterdrueckung(self, art: str, quelle: str | None, tag: date) -> Unterdrueckung | None:
        return next((u for u in self.unterdrueckungen if u.trifft(art, quelle, tag)), None)


def lade_konfig(pfad: str | Path | None = None) -> DashboardKonfig:
    pfad = Path(pfad or STANDARD_PFAD)
    daten = yaml.safe_load(pfad.read_text(encoding="utf-8")) or {}
    return DashboardKonfig.model_validate(daten)
