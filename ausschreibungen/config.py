"""Laden und Prüfen der Plattform-Konfigurationen (config/<kennung>.yaml).

Eine Konfigurationsdatei beschreibt eine Plattform: Kennung, Basis-URL, Zugangsart,
Produktfamilie, Rate-Limit, Prioritätsstufe, Status sowie den Befund zu Nutzungsbedingungen
und robots.txt mit der daraus abgeleiteten Freigabe. Die Felder folgen GOALS/GOAL.md
Abschnitt 1, 3 und 4. Phase 1 legt die Dateien an, Phase 3 nutzt sie im Crawler.

Freigabe-Stufen (Entscheidung 8.11.2026, GOAL.md Abschnitt 1):
  frei       keine Einschränkung gefunden; robots.txt wird beachtet.
  testphase  Nutzungsbedingungen oder robots.txt sprechen gegen den Abruf; in der Testphase wird
             trotzdem gecrawlt, um die Fragmentierung zu messen. Bedingungen: Mindestabstand
             5 Sekunden, identifizierender User-Agent, Daten bleiben im Heimnetz.
  keine      nicht crawlen (technisch gesperrt durch Login, Captcha oder Bot-Sperre, oder vom
             Nutzer ausgeschlossen).
"""

from __future__ import annotations

import functools
import re
from datetime import date
from pathlib import Path
from typing import Literal
from urllib.parse import urlsplit

import yaml
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

KENNUNG_MUSTER = re.compile(r"^[a-z][a-z0-9_-]{1,62}$")
KEINE_PLATTFORM = frozenset({"kategorien.yaml", "dashboard.yaml"})  # weitere YAML-Dateien in config/, die keine Plattform beschreiben

Zugangsart = Literal["api", "rss", "html", "js", "pdf"]
Status = Literal["geplant", "welle", "aktiv", "gesperrt", "pausiert"]  # pausiert: angebunden, auf Nutzerwunsch nicht im Nachtlauf (22.11.2026)
Nutzungsbefund = Literal["frei", "eingeschraenkt", "verbot", "unbekannt"]
RobotsBefund = Literal["erlaubt", "teilweise", "verbot", "keine", "unbekannt"]
Freigabe = Literal["frei", "testphase", "keine"]
Abrufzeit = Literal["nacht", "tag"]

TESTPHASE_MINDESTABSTAND = 5.0


class PlattformKonfiguration(BaseModel):
    """Konfiguration einer Plattform, wie sie in config/<kennung>.yaml steht."""

    model_config = ConfigDict(extra="forbid")

    kennung: str = Field(description="Kurzkennung, kleingeschrieben, Dateiname ohne .yaml")
    name: str
    basis_url: str = Field(pattern=r"^https?://")
    land: str = Field(default="DE", description="ISO-3166-Alpha-2, z. B. DE oder AT")
    region: str | None = Field(default=None, description="Bundesland oder Region, falls zutreffend")
    zugangsart: Zugangsart
    produktfamilie: str | None = Field(default=None, description="Zugrunde liegende Software, z. B. cosinex")
    rate_limit_sekunden: float = Field(default=2.0, ge=0.5, description="Mindestabstand zwischen Anfragen")
    prioritaet: int = Field(ge=1, le=4, description="Prioritätsstufe 1 bis 4 nach GOAL.md Abschnitt 3")
    welle: int | None = Field(default=None, ge=0, description="Welle, in der die Plattform angebunden wird")
    status: Status = "geplant"
    befund_nutzung: Nutzungsbefund = Field(
        default="unbekannt",
        description="Nutzungsbedingungen/AGB: frei = keine Einschränkung gefunden, eingeschraenkt = z. B. nur "
        "nicht-kommerziell, verbot = Crawling oder Datenbankaufbau untersagt",
    )
    befund_robots: RobotsBefund = Field(
        default="unbekannt",
        description="robots.txt: erlaubt, teilweise (relevante Pfade wie die Suche gesperrt), verbot (Disallow: /), "
        "keine (404)",
    )
    befund_datum: date | None = Field(default=None, description="Datum der letzten Prüfung von Nutzungsbedingungen und robots.txt")
    befund_quelle: str | None = Field(default=None, description="URL der Nutzungsbedingungen, auf die sich der Befund stützt")
    freigabe: Freigabe = Field(default="frei", description="frei, testphase oder keine; siehe Modul-Docstring")
    spiegel_von: str | None = Field(
        default=None,
        description="Kennung der Plattform, deren Bestand diese Plattform unter anderer Adresse zeigt (Spiegel, "
        "12.11.2026): schon dort geladene Bekanntmachungen werden nur als Fundstelle vermerkt, neue voll geladen",
    )
    spiegel_eigene_kette: bool = Field(
        default=False,
        description="Nur für Spiegel: im Nachtlauf in eigener Kette parallel zum Original statt danach in dessen Kette "
        "(13.11.2026, cosinex-Satelliten: eigener Bestand, nacheinander würden sie das Zeitfenster der Nacht sprengen)",
    )
    abruf: Abrufzeit = Field(
        default="nacht",
        description="nacht: im Nachtlauf (19:00); tag: im Tageslauf (scripts/tageslauf.sh, 11:00), weil die Website "
        "abends und nachts nicht antwortet (05.12.2026, DAB: Connection refused ab 19 Uhr, tagsüber 200). Die "
        "Rohdateien übergibt die nächste Nacht.",
    )
    weitere_hosts: list[str] = Field(
        default_factory=list,
        description="Weitere Hostnamen derselben Plattform (Zweitnamen, Weiterleitungen), ohne „www.“, z. B. "
        "myorder.rib.de für meinauftrag-rib (26.11.2026); für Abgleiche über Links wie Unterlagen-Adressen",
    )
    optionen: dict[str, str | int | bool | list[str]] = Field(
        default_factory=dict,
        description="Schalter des Adapters (15.12.2026), z. B. aumass-websuche ``suche_bundeslaender``: Liste der Bundesländer "
        "für die zweite Abfrage mit ``suche=<Land>``; ohne Eintrag aus",
    )

    @field_validator("kennung")
    @classmethod
    def _kennung_pruefen(cls, wert: str) -> str:
        if not KENNUNG_MUSTER.match(wert):
            raise ValueError(
                "Kennung muss mit einem Kleinbuchstaben beginnen und darf nur a-z, 0-9, _ und - enthalten"
            )
        return wert

    @field_validator("weitere_hosts")
    @classmethod
    def _hosts_pruefen(cls, werte: list[str]) -> list[str]:
        for wert in werte:
            if not re.fullmatch(r"[a-z0-9]([a-z0-9-]*[a-z0-9])?(\.[a-z0-9]([a-z0-9-]*[a-z0-9])?)+", wert) or wert.startswith("www."):
                raise ValueError(f"weitere_hosts: {wert!r} ist kein Hostname ohne „www.“ (Kleinbuchstaben, ohne Schema und Pfad)")
        return werte

    @property
    def hosts(self) -> list[str]:
        """Host der ``basis_url`` (ohne „www.“) und ``weitere_hosts``."""
        haupt = urlsplit(self.basis_url).netloc.lower().removeprefix("www.")
        return list(dict.fromkeys([haupt, *self.weitere_hosts]))

    @model_validator(mode="after")
    def _befund_und_freigabe_pruefen(self) -> "PlattformKonfiguration":
        verbot = self.befund_nutzung == "verbot" or self.befund_robots in ("verbot", "teilweise")
        if verbot and self.freigabe == "frei":
            raise ValueError(
                "Befund spricht gegen den Abruf; freigabe muss ausdrücklich 'testphase' oder 'keine' sein"
            )
        if self.freigabe == "testphase" and self.rate_limit_sekunden < TESTPHASE_MINDESTABSTAND:
            raise ValueError(
                f"freigabe 'testphase' verlangt rate_limit_sekunden >= {TESTPHASE_MINDESTABSTAND}"
            )
        if self.status in ("welle", "aktiv"):
            if self.befund_datum is None:
                raise ValueError(
                    "status 'welle' oder 'aktiv' verlangt ein befund_datum (Invariante 5: vor Aktivierung geprüft)"
                )
            if self.freigabe == "keine":
                raise ValueError("status 'welle' oder 'aktiv' verträgt sich nicht mit freigabe 'keine'")
        if self.spiegel_eigene_kette and not self.spiegel_von:
            raise ValueError("spiegel_eigene_kette gilt nur für Spiegel (spiegel_von fehlt)")
        return self

    @property
    def robots_beachten(self) -> bool:
        """robots.txt wird beachtet, außer die Testphasen-Freigabe setzt einen robots-Befund bewusst aus."""
        return not (self.freigabe == "testphase" and self.befund_robots in ("verbot", "teilweise"))


def lade_plattform(pfad: str | Path) -> PlattformKonfiguration:
    """Liest eine YAML-Datei und liefert die geprüfte Konfiguration.

    Der Dateiname (ohne .yaml) muss mit dem Feld ``kennung`` übereinstimmen, damit
    Konfigurationsdatei, Rohdatenordner und Status-Einträge dieselbe Kennung tragen.
    """
    pfad = Path(pfad)
    with pfad.open("r", encoding="utf-8") as datei:
        daten = yaml.safe_load(datei) or {}
    konfiguration = PlattformKonfiguration.model_validate(daten)
    if pfad.stem != konfiguration.kennung:
        raise ValueError(
            f"Dateiname {pfad.name!r} passt nicht zur Kennung {konfiguration.kennung!r}"
        )
    return konfiguration


def kennung_fuer_host(host: str, plattformen: dict[str, PlattformKonfiguration]) -> str | None:
    """Kennung der Plattform zu einem Hostnamen (Host der ``basis_url`` oder ``weitere_hosts``), sonst None."""
    host = host.lower().removeprefix("www.")
    return next((k for k, p in plattformen.items() if host in p.hosts), None)


BUNDESLAND_NAMEN = {
    "Baden-Württemberg": "BW", "Bayern": "BY", "Berlin": "BE", "Brandenburg": "BB", "Bremen": "HB", "Hamburg": "HH",
    "Hessen": "HE", "Mecklenburg-Vorpommern": "MV", "Niedersachsen": "NI", "Nordrhein-Westfalen": "NW",
    "Rheinland-Pfalz": "RP", "Saarland": "SL", "Sachsen": "SN", "Sachsen-Anhalt": "ST", "Schleswig-Holstein": "SH", "Thüringen": "TH",
}
# Plattformen mit Region, die trotzdem bundesweit Übernahmen zeigen (aumass: Datenservice-Übernahmen aus ganz Deutschland)
REGION_NICHT_VERBINDLICH = ("plattform-aumass", "aumass-")


@functools.lru_cache(maxsize=None)
def region_bundesland(kennung: str, verzeichnis: str | None = None) -> str | None:
    """Bundesland-Kürzel aus ``region`` der Plattform-Konfiguration, wenn sie genau ein Bundesland nennt
    (Rückfall für Datensätze ohne PLZ und NUTS, Datenprüfung 26.11.2026); sonst None."""
    if kennung.startswith(REGION_NICHT_VERBINDLICH):
        return None
    pfad = Path(verzeichnis) if verzeichnis else Path(__file__).resolve().parents[1] / "config"
    datei = pfad / f"{kennung}.yaml"
    if not datei.is_file():
        return None
    try:
        region = lade_plattform(datei).region
    except Exception:  # noqa: BLE001 - fehlerhafte Konfiguration: kein Rückfall
        return None
    return BUNDESLAND_NAMEN.get((region or "").strip())


def lade_alle_plattformen(verzeichnis: str | Path) -> dict[str, PlattformKonfiguration]:
    """Lädt alle *.yaml-Dateien eines Verzeichnisses; Dateien mit führendem _ und der
    Kategorien-Katalog (``kategorien.yaml``, Phase 9) werden übersprungen."""
    verzeichnis = Path(verzeichnis)
    ergebnis: dict[str, PlattformKonfiguration] = {}
    for datei in sorted(verzeichnis.glob("*.yaml")):
        if datei.name.startswith("_") or datei.name in KEINE_PLATTFORM:
            continue
        konfiguration = lade_plattform(datei)
        ergebnis[konfiguration.kennung] = konfiguration
    for kennung, konfiguration in ergebnis.items():
        original = konfiguration.spiegel_von
        if original is None:
            continue
        if original == kennung or original not in ergebnis:
            raise ValueError(f"{kennung}: spiegel_von {original!r} ist keine andere Plattform in {verzeichnis}")
        if ergebnis[original].spiegel_von is not None:
            raise ValueError(f"{kennung}: spiegel_von {original!r} ist selbst ein Spiegel; auf das Original verweisen")
    return ergebnis


def spiegelgruppe(kennung: str, plattformen: dict[str, PlattformKonfiguration]) -> tuple[str, ...]:
    """Plattformen mit demselben Bestand wie ``kennung``, ohne sie selbst: das Original und alle Spiegel.
    Gilt in beide Richtungen: Auch das Original lädt nicht, was ein Spiegel schon geladen hat (aumass,
    12.11.2026: Rückstand des Originals, Spiegel laufen in derselben Kette weiter). Das Original steht
    vorn; leer für eine Plattform ohne Spiegel."""
    konfiguration = plattformen.get(kennung)
    if konfiguration is None:
        return ()
    original = konfiguration.spiegel_von or kennung
    spiegel = sorted(k for k, c in plattformen.items() if c.spiegel_von == original)
    return tuple(k for k in (original, *spiegel) if k != kennung) if spiegel else ()
