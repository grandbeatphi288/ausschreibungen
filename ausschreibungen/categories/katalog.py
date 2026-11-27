"""Kategorien-Katalog laden und prüfen (Phase 9, GOAL.md Abschnitt 9).

Der Katalog liegt versioniert in ``config/kategorien.yaml``. ``pruefen`` liefert alle Verstöße gegen
die Katalogregeln; ``lade_katalog`` bricht bei einem Verstoß ab, damit nie mit einem fehlerhaften
Katalog zugeordnet wird:

* höchstens ``MAX_KATEGORIEN`` (250) Kategorien, eindeutige Kennungen, Kategorie ``nicht-zugeordnet``
* zwei Ebenen: Oberkategorien ohne ``eltern``, Unterkategorien mit einer Oberkategorie als
  ``eltern`` (damit auch keine Zyklen)
* CPV-Präfixe: 2 bis 8 Ziffern, Abteilung im CPV 2008, Unterkategorien nur innerhalb der Abteilung
  ihrer Oberkategorie, jeder Präfix genau einmal im Katalog, jede CPV-Abteilung genau eine
  Oberkategorie
* Stichwörter: klein geschrieben, mindestens 4 Zeichen, je Stichwort genau eine Kategorie
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

import yaml

from ausschreibungen.model.schema import CPV_ABTEILUNGEN

MAX_KATEGORIEN = 250
NICHT_ZUGEORDNET = "nicht-zugeordnet"
STANDARD_PFAD = Path(__file__).resolve().parents[2] / "config" / "kategorien.yaml"
KENNUNG = re.compile(r"^[a-z][a-z0-9-]{1,62}$")
CPV_PRAEFIX = re.compile(r"^\d{2,8}$")
MIN_STICHWORT = 4
SCHWACH = "~"  # schwaches Stichwort: zählt nur ohne andere Unterkategorie


@dataclass(frozen=True)
class Kategorie:
    id: str
    name: str
    eltern: str | None = None
    cpv: tuple[str, ...] = ()
    stichwoerter: tuple[str, ...] = ()


@dataclass
class Katalog:
    version: int
    stand: str
    kategorien: dict[str, Kategorie] = field(default_factory=dict)

    def __post_init__(self) -> None:
        self._cpv: dict[str, str] = {}
        self._stichwoerter: dict[str, str] = {}
        self._abteilung: dict[str, str] = {}
        self.schwache_stichwoerter: set[str] = set()
        for k in self.kategorien.values():
            for praefix in k.cpv:
                self._cpv.setdefault(praefix, k.id)
                if k.eltern is None and len(praefix) == 2:
                    self._abteilung.setdefault(praefix, k.id)
            for wort in k.stichwoerter:
                rein = wort.removeprefix(SCHWACH)
                if rein != wort:
                    self.schwache_stichwoerter.add(rein)
                self._stichwoerter.setdefault(rein, k.id)
        self._laengen = sorted({len(p) for p in self._cpv}, reverse=True)

    def __len__(self) -> int:
        return len(self.kategorien)

    @property
    def stichwoerter(self) -> dict[str, str]:
        return self._stichwoerter

    def oberkategorie(self, kategorie_id: str) -> str:
        k = self.kategorien[kategorie_id]
        return k.eltern or k.id

    def fuer_cpv(self, code: str) -> str | None:
        """Kategorie des längsten passenden CPV-Präfixes (Prüfziffer wird ignoriert)."""
        ziffern = code.split("-", 1)[0].strip()
        for laenge in self._laengen:
            treffer = self._cpv.get(ziffern[:laenge]) if len(ziffern) >= laenge else None
            if treffer:
                return treffer
        return None

    def fuer_abteilung(self, code: str) -> str | None:
        return self._abteilung.get(code[:2])

    def pruefen(self) -> list[str]:
        fehler: list[str] = []
        if len(self.kategorien) > MAX_KATEGORIEN:
            fehler.append(f"{len(self.kategorien)} Kategorien, höchstens {MAX_KATEGORIEN}")
        if NICHT_ZUGEORDNET not in self.kategorien:
            fehler.append(f"Kategorie {NICHT_ZUGEORDNET!r} fehlt")
        praefixe: dict[str, str] = {}
        woerter: dict[str, str] = {}
        abteilungen: dict[str, str] = {}
        for k in self.kategorien.values():
            if not KENNUNG.match(k.id):
                fehler.append(f"{k.id}: Kennung nur aus a-z, 0-9 und -")
            if not k.name.strip():
                fehler.append(f"{k.id}: Name fehlt")
            eltern = self.kategorien.get(k.eltern) if k.eltern else None
            if k.eltern and eltern is None:
                fehler.append(f"{k.id}: Elternkategorie {k.eltern!r} gibt es nicht")
            if eltern is not None and eltern.eltern is not None:
                fehler.append(f"{k.id}: Elternkategorie {k.eltern!r} ist selbst Unterkategorie (nur zwei Ebenen)")
            if k.eltern == k.id:
                fehler.append(f"{k.id}: ist ihre eigene Elternkategorie")
            for praefix in k.cpv:
                if not CPV_PRAEFIX.match(praefix):
                    fehler.append(f"{k.id}: CPV-Präfix {praefix!r} ist keine Folge von 2 bis 8 Ziffern")
                    continue
                if praefix[:2] not in CPV_ABTEILUNGEN:
                    fehler.append(f"{k.id}: CPV-Abteilung {praefix[:2]} gibt es im CPV 2008 nicht")
                if eltern is not None and not any(praefix.startswith(p) for p in eltern.cpv):
                    fehler.append(f"{k.id}: CPV-Präfix {praefix} liegt nicht in der Abteilung der Elternkategorie {eltern.id}")
                if praefix in praefixe:
                    fehler.append(f"{k.id}: CPV-Präfix {praefix} gehört schon zu {praefixe[praefix]}")
                praefixe.setdefault(praefix, k.id)
                if k.eltern is None and len(praefix) == 2:
                    if praefix in abteilungen:
                        fehler.append(f"{k.id}: CPV-Abteilung {praefix} hat schon die Oberkategorie {abteilungen[praefix]}")
                    abteilungen.setdefault(praefix, k.id)
            if k.eltern is None and k.id != NICHT_ZUGEORDNET and not any(len(p) == 2 for p in k.cpv):
                fehler.append(f"{k.id}: Oberkategorie ohne CPV-Abteilung")
            for wort in (w.removeprefix(SCHWACH) for w in k.stichwoerter):
                if wort != wort.lower() or len(wort) < MIN_STICHWORT:
                    fehler.append(f"{k.id}: Stichwort {wort!r} muss klein geschrieben und mindestens {MIN_STICHWORT} Zeichen lang sein")
                if wort in woerter and woerter[wort] != k.id:
                    fehler.append(f"{k.id}: Stichwort {wort!r} gehört schon zu {woerter[wort]}")
                woerter.setdefault(wort, k.id)
        fehlend = sorted(CPV_ABTEILUNGEN - set(abteilungen))
        if fehlend:
            fehler.append(f"CPV-Abteilungen ohne Oberkategorie: {', '.join(fehlend)}")
        return fehler


def katalog_aus_daten(daten: dict) -> Katalog:
    kategorien: dict[str, Kategorie] = {}
    doppelt = []
    for eintrag in daten.get("kategorien") or []:
        k = Kategorie(
            id=str(eintrag["id"]),
            name=str(eintrag.get("name") or ""),
            eltern=eintrag.get("eltern"),
            cpv=tuple(str(p) for p in eintrag.get("cpv") or ()),
            stichwoerter=tuple(str(w) for w in eintrag.get("stichwoerter") or ()),
        )
        if k.id in kategorien:
            doppelt.append(k.id)
        kategorien[k.id] = k
    katalog = Katalog(version=int(daten.get("version") or 0), stand=str(daten.get("stand") or ""), kategorien=kategorien)
    katalog.doppelte_kennungen = doppelt  # type: ignore[attr-defined]
    return katalog


_STANDARD: Katalog | None = None


def standard_katalog() -> Katalog:
    """Der Katalog aus ``config/kategorien.yaml``, einmal je Prozess geladen (Import)."""
    global _STANDARD
    if _STANDARD is None:
        _STANDARD = lade_katalog()
    return _STANDARD


def lade_katalog(pfad: str | Path | None = None) -> Katalog:
    """Lädt und prüft den Katalog; wirft ``ValueError`` mit allen Verstößen."""
    pfad = Path(pfad) if pfad else STANDARD_PFAD
    daten = yaml.safe_load(pfad.read_text(encoding="utf-8")) or {}
    katalog = katalog_aus_daten(daten)
    fehler = [f"Kennung {d!r} doppelt" for d in getattr(katalog, "doppelte_kennungen", [])] + katalog.pruefen()
    if katalog.version < 1:
        fehler.append("Katalogversion fehlt (version: n, ab 1)")
    if fehler:
        raise ValueError(f"Kategorien-Katalog {pfad} ungültig:\n  " + "\n  ".join(fehler))
    return katalog
