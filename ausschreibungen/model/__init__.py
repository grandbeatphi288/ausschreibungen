"""Datenmodell: Pydantic-Schema (schema), SQLAlchemy-Tabellen (tabellen), Migrationen (db, migrations),
OCDS-Abbildung (ocds). Siehe GOALS/GOAL.md Abschnitt 5."""

from ausschreibungen.model.schema import (
    ABGELEITETE_FELDER,
    KERNFELDER,
    ZIELFELDER,
    Adresse,
    Bekanntmachung,
    Kontakt,
    Los,
    optionale_zielfelder,
)
from ausschreibungen.model.tabellen import (
    Basis,
    BekanntmachungsgruppeZeile,
    BekanntmachungZeile,
    GruppenschluesselZeile,
    LaufprotokollZeile,
    VerfahrensschluesselZeile,
    VerfahrenZeile,
    WarnungZeile,
    modell_aus_zeile,
    zeile_aus_modell,
)

__all__ = [
    "ABGELEITETE_FELDER",
    "KERNFELDER",
    "ZIELFELDER",
    "Adresse",
    "Basis",
    "Bekanntmachung",
    "BekanntmachungZeile",
    "BekanntmachungsgruppeZeile",
    "GruppenschluesselZeile",
    "Kontakt",
    "LaufprotokollZeile",
    "Los",
    "VerfahrenZeile",
    "VerfahrensschluesselZeile",
    "WarnungZeile",
    "modell_aus_zeile",
    "optionale_zielfelder",
    "zeile_aus_modell",
]
