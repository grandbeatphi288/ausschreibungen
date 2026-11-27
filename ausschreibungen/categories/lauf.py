"""``ausschreibungen categorize [--kennung K] [--all]``: Kategorien und Auftragsart in der Datenbank
neu zuordnen, ohne Neu-Import (Phase 9, Anforderung 4).

Ohne ``--all`` nur Datensätze ohne Kategorie (z. B. vor Phase 9 importierte), mit ``--all`` alle (nach
einer Katalogänderung). Geändert werden die Spalten ``kategorien`` und ``auftragsart`` und dieselben
Felder im Modell-Dump ``felder``. Laufprotokoll: art ``kategorien`` mit Katalogversion, Anzahl
Kategorien, Anteil „nicht zugeordnet“ und Verteilung der Auftragsarten.
"""

from __future__ import annotations

import time
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from ausschreibungen.categories.katalog import NICHT_ZUGEORDNET, Katalog, lade_katalog
from ausschreibungen.categories.zuordnung import auftragsart_ableiten, ist_uebernahme, kategorisieren
from ausschreibungen.model import db
from ausschreibungen.model.tabellen import BekanntmachungZeile, LaufprotokollZeile

STAPEL = 500


@dataclass
class Zuordnungsergebnis:
    lauf_id: int
    katalog_version: int
    katalog_kategorien: int
    datensaetze: int = 0
    geaendert: int = 0
    je_kategorie: Counter = field(default_factory=Counter)
    je_oberkategorie: Counter = field(default_factory=Counter)
    auftragsarten: Counter = field(default_factory=Counter)
    dauer_s: float = 0.0

    @property
    def nicht_zugeordnet(self) -> int:
        return self.je_kategorie.get(NICHT_ZUGEORDNET, 0)

    @property
    def nicht_zugeordnet_prozent(self) -> float | None:
        return round(100 * self.nicht_zugeordnet / self.datensaetze, 1) if self.datensaetze else None

    @property
    def genutzte_kategorien(self) -> int:
        return len(self.je_kategorie)

    def details(self) -> dict:
        return {
            "katalog_version": self.katalog_version,
            "katalog_kategorien": self.katalog_kategorien,
            "genutzte_kategorien": self.genutzte_kategorien,
            "geaendert": self.geaendert,
            "nicht_zugeordnet": self.nicht_zugeordnet,
            "nicht_zugeordnet_prozent": self.nicht_zugeordnet_prozent,
            "auftragsarten": dict(self.auftragsarten),
            "je_oberkategorie": dict(self.je_oberkategorie.most_common()),
            "haeufigste_kategorien": dict(self.je_kategorie.most_common(30)),
            "dauer_s": round(self.dauer_s, 1),
        }


def zeile_zuordnen(katalog: Katalog, zeile: BekanntmachungZeile) -> bool:
    """Setzt Kategorien und Auftragsart einer Zeile; True, wenn sich etwas geändert hat."""
    felder = dict(zeile.felder or {})
    kategorien = kategorisieren(katalog, zeile.cpv_codes or [], zeile.titel, zeile.leistungstext, ist_uebernahme(zeile.quelle, zeile.quell_id))
    art = auftragsart_ableiten(zeile.auftragsart, zeile.vergabeordnung, zeile.cpv_codes or [], zeile.titel, kategorien, katalog)
    if zeile.kategorien == kategorien and zeile.auftragsart == art and felder.get("kategorien") == kategorien and felder.get("auftragsart") == art:
        return False
    zeile.kategorien = kategorien
    zeile.auftragsart = art
    felder["kategorien"], felder["auftragsart"] = kategorien, art
    zeile.felder = felder
    return True


def neu_zuordnen(
    url: str,
    kennung: str | None = None,
    alle: bool = False,
    katalog: Katalog | None = None,
    melden: Callable[[str], None] = lambda _: None,
    jetzt: Callable[[], datetime] = lambda: datetime.now(timezone.utc),
) -> Zuordnungsergebnis:
    katalog = katalog or lade_katalog()
    engine = db.engine_fuer(url)
    start = time.monotonic()
    try:
        with Session(engine) as sitzung:
            lauf = LaufprotokollZeile(art="kategorien", quelle=kennung, modus="alle" if alle else "fehlende", gestartet_am=jetzt(), status="laeuft")
            sitzung.add(lauf)
            sitzung.commit()
            ergebnis = Zuordnungsergebnis(lauf_id=lauf.id, katalog_version=katalog.version, katalog_kategorien=len(katalog))
            abfrage = select(BekanntmachungZeile).order_by(BekanntmachungZeile.id)
            if kennung:
                abfrage = abfrage.where(BekanntmachungZeile.quelle == kennung)
            ids = list(sitzung.scalars(abfrage.with_only_columns(BekanntmachungZeile.id)))
            for start_index in range(0, len(ids), STAPEL):
                zeilen = list(sitzung.scalars(select(BekanntmachungZeile).where(BekanntmachungZeile.id.in_(ids[start_index : start_index + STAPEL]))))
                for zeile in zeilen:
                    if not alle and zeile.kategorien:
                        bisher = zeile.kategorien
                    else:
                        if zeile_zuordnen(katalog, zeile):
                            ergebnis.geaendert += 1
                        bisher = zeile.kategorien
                    ergebnis.datensaetze += 1
                    for k in bisher or [NICHT_ZUGEORDNET]:
                        ergebnis.je_kategorie[k] += 1
                        if k in katalog.kategorien:
                            ergebnis.je_oberkategorie[katalog.oberkategorie(k)] += 1
                    ergebnis.auftragsarten[zeile.auftragsart] += 1
                sitzung.commit()
                melden(f"  … {ergebnis.datensaetze} Datensätze, {ergebnis.geaendert} geändert")
            ergebnis.dauer_s = time.monotonic() - start
            lauf.beendet_am = jetzt()
            lauf.status = "ok"
            lauf.verarbeitet = ergebnis.datensaetze
            lauf.geaendert = ergebnis.geaendert
            lauf.details = ergebnis.details()
            sitzung.commit()
    finally:
        engine.dispose()
    return ergebnis


def bericht(ergebnis: Zuordnungsergebnis, katalog: Katalog) -> list[str]:
    arten = ", ".join(f"{a} {n} ({100 * n / ergebnis.datensaetze:.1f} %)" for a, n in ergebnis.auftragsarten.most_common()) if ergebnis.datensaetze else "–"
    zeilen = [
        f"Kategorien #{ergebnis.lauf_id}: Katalog Version {ergebnis.katalog_version}, {ergebnis.katalog_kategorien} Kategorien (höchstens 250), davon {ergebnis.genutzte_kategorien} genutzt",
        f"Datensätze {ergebnis.datensaetze}, neu zugeordnet {ergebnis.geaendert}, nicht zugeordnet {ergebnis.nicht_zugeordnet} ({ergebnis.nicht_zugeordnet_prozent} %)",
        f"Auftragsarten: {arten}",
        "Oberkategorien: " + ", ".join(f"{katalog.kategorien[k].name} {n}" for k, n in ergebnis.je_oberkategorie.most_common(15) if k in katalog.kategorien),
        "Häufigste Kategorien: " + ", ".join(f"{katalog.kategorien[k].name if k in katalog.kategorien else k} {n}" for k, n in ergebnis.je_kategorie.most_common(15)),
        f"Dauer {ergebnis.dauer_s:.1f} s",
    ]
    return zeilen
