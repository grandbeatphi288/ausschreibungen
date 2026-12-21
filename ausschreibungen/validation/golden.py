"""Golden-Sets: Referenz-Bekanntmachungen je Plattform, gegen die Originalseite verifiziert
(GOAL.md Abschnitt 8, Phase 7).

Datei ``tests/golden/<kennung>.yaml``::

    kennung: doe
    weniger_eintraege_weil: …     # optional (03.12.2026): Begründung, wenn die Plattform weniger als 5 prüfbare Einträge hat
    eintraege:
      - quell_id: f0bec066-…
        url: https://…            # Originalseite, gegen die verifiziert wurde
        geprueft_am: 2026-11-09   # Prüfdatum
        hinweis: …                # optional
        erwartet:                 # Feld → erwarteter Wert; fehlende Felder werden nicht geprüft
          version: 1
          bekanntmachungsart: auftragsbekanntmachung
          titel: …
          auftraggeber_name: …
          referenznummer: …       # null = muss leer sein
          auftraggeber_ort: …
          auftraggeber_plz: "84066"
          cpv_codes: ["34144212", "35111000"]   # vollständige Liste, erster = Haupt-CPV
          cpv_haupt: "45000000"                 # nur der Haupt-CPV
          angebotsfrist: 2026-12-08T10:00:00+01:00   # oder nur ein Datum, wenn die Seite keine Uhrzeit zeigt

Vergleich (``vergleichen``): Texte werden auf Leerraum normalisiert (die Seite bricht Zeilen
anders um als die Rohdatei); Zeitpunkte, für die das Golden-Set nur ein Datum nennt, werden als
Datum in Europe/Berlin verglichen; Listen elementweise in Reihenfolge; ``null`` verlangt einen
leeren Wert. Pflichtangaben je Eintrag (``pruefe_golden``): quell_id, url, geprueft_am und die
Kernfelder bekanntmachungsart, titel, auftraggeber_name in ``erwartet`` (Invariante 3: Golden-Sets
werden nicht an Crawler-Ergebnisse angepasst).

Live-Prüfung (``pruefen_live``, nur über die CLI, nie in pytest): Einzelabruf jeder Golden-ID über
den Adapter der Plattform (``einzel_url`` + ``parse``), erst in der erwarteten Version, bei 404 in
der aktuellen; ein nicht ladbarer Eintrag zählt mit allen erwarteten Feldern als Abweichung.

Rückfall auf die Rohdatei (21.12.2026): Ist ein Eintrag live nicht abrufbar, prüft ``pruefen_live`` ihn aus seiner jüngsten
archivierten Rohdatei (``raw/archive`` auf dem Server). Befund 21.12.2026: 22 Golden-Sets luden jede Nacht 0 Einträge, weil
die Plattformen abgelaufene Bekanntmachungen entfernen (HTTP 404, „nicht mehr gelistet“, „Sichtbarkeitszeitraum abgelaufen“,
RIB leitet auf die Trefferliste um); der Parser dieser Quellen war damit ungeprüft. Solche Einträge zählen als geladen, der
Bericht weist sie mit dem Live-Fehler getrennt aus (``GoldenErgebnis.aus_rohdatei``). Die erwarteten Werte bleiben unverändert.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import yaml

from ausschreibungen.model.schema import Bekanntmachung

BERLIN = ZoneInfo("Europe/Berlin")
MINDESTENS_EINTRAEGE = 5
KERNFELDER_PFLICHT: tuple[str, ...] = ("bekanntmachungsart", "titel", "auftraggeber_name")
VERSCHACHTELT: dict[str, tuple[str, str]] = {
    "auftraggeber_ort": ("auftraggeber", "ort"),
    "auftraggeber_plz": ("auftraggeber", "plz"),
    "auftraggeber_strasse": ("auftraggeber", "strasse"),
    "kontakt_email": ("kontakt", "email"),
    "kontakt_telefon": ("kontakt", "telefon"),
}
LEERRAUM = re.compile(r"\s+")


@dataclass(frozen=True)
class GoldenEintrag:
    quell_id: str
    url: str
    geprueft_am: date
    erwartet: dict[str, Any]
    hinweis: str | None = None

    @property
    def version(self) -> int | None:
        wert = self.erwartet.get("version")
        return int(wert) if wert is not None else None


@dataclass(frozen=True)
class GoldenSet:
    kennung: str
    pfad: Path
    eintraege: tuple[GoldenEintrag, ...]
    # 03.12.2026 (Nutzerentscheidung „Ausnahme mit Begründung“): Begründung, warum die Plattform weniger als
    # ``MINDESTENS_EINTRAEGE`` prüfbare Bekanntmachungen hat (z. B. neues Portal mit einer Bekanntmachung). Gilt nur, wo sie
    # in der Datei steht (``weniger_eintraege_weil: …``); mindestens ein Eintrag bleibt Pflicht.
    weniger_eintraege_weil: str | None = None


@dataclass(frozen=True)
class Abweichung:
    feld: str
    erwartet: Any
    ist: Any

    def __str__(self) -> str:
        return f"{self.feld}: erwartet {self.erwartet!r}, ist {self.ist!r}"


@dataclass
class EintragErgebnis:
    eintrag: GoldenEintrag
    geladen: bool
    felder: int
    abweichungen: list[Abweichung] = field(default_factory=list)
    fehler: str | None = None
    # 21.12.2026: live nicht abrufbar, aus der archivierten Rohdatei geprüft (Tagesordner/Dateiname) und der Live-Fehler dazu
    aus_rohdatei: str | None = None
    live_fehler: str | None = None

    @property
    def treffer(self) -> int:
        return self.felder - len(self.abweichungen) if self.geladen else 0


@dataclass
class GoldenErgebnis:
    kennung: str
    eintraege: list[EintragErgebnis] = field(default_factory=list)

    @property
    def anzahl(self) -> int:
        return len(self.eintraege)

    @property
    def geladen(self) -> int:
        return sum(1 for e in self.eintraege if e.geladen)

    @property
    def aus_rohdatei(self) -> int:
        """Geladene Einträge, die live nicht mehr abrufbar waren und aus der Rohdatei geprüft wurden."""
        return sum(1 for e in self.eintraege if e.geladen and e.aus_rohdatei)

    @property
    def felder(self) -> int:
        return sum(e.felder for e in self.eintraege)

    @property
    def treffer(self) -> int:
        return sum(e.treffer for e in self.eintraege)

    @property
    def quote_prozent(self) -> float | None:
        return round(100 * self.treffer / self.felder, 1) if self.felder else None

    def details(self) -> dict:
        return {
            "eintraege": self.anzahl,
            "geladen": self.geladen,
            "felder": self.felder,
            "treffer": self.treffer,
            "quote_prozent": self.quote_prozent,
            "abweichungen": [
                {"quell_id": e.eintrag.quell_id, "feld": a.feld, "erwartet": _json(a.erwartet), "ist": _json(a.ist)}
                for e in self.eintraege
                for a in e.abweichungen
            ],
            "nicht_geladen": [{"quell_id": e.eintrag.quell_id, "fehler": e.fehler} for e in self.eintraege if not e.geladen],
            "aus_rohdatei": [{"quell_id": e.eintrag.quell_id, "rohdatei": e.aus_rohdatei, "live_fehler": e.live_fehler}
                             for e in self.eintraege if e.geladen and e.aus_rohdatei],
        }


def _json(wert: Any) -> Any:
    if isinstance(wert, (datetime, date)):
        return wert.isoformat()
    return wert


# --- Laden und Prüfen der Golden-Dateien ------------------------------------------------------------


def golden_pfad(verzeichnis: Path, kennung: str) -> Path:
    return Path(verzeichnis) / f"{kennung}.yaml"


def golden_dateien(verzeichnis: Path) -> list[Path]:
    return sorted(Path(verzeichnis).glob("*.yaml"))


def lade_golden(pfad: Path) -> GoldenSet:
    """Liest und prüft eine Golden-Datei; ValueError bei fehlenden Pflichtangaben."""
    pfad = Path(pfad)
    daten = yaml.safe_load(pfad.read_text(encoding="utf-8")) or {}
    kennung = daten.get("kennung") or pfad.stem
    if kennung != pfad.stem:
        raise ValueError(f"{pfad.name}: kennung {kennung!r} passt nicht zum Dateinamen")
    eintraege = []
    for i, roh in enumerate(daten.get("eintraege") or [], start=1):
        eintraege.append(_eintrag(roh, f"{pfad.name} Eintrag {i}"))
    weil = str(daten.get("weniger_eintraege_weil") or "").strip() or None
    return GoldenSet(kennung=kennung, pfad=pfad, eintraege=tuple(eintraege), weniger_eintraege_weil=weil)


def _eintrag(roh: Any, ort: str) -> GoldenEintrag:
    if not isinstance(roh, dict):
        raise ValueError(f"{ort}: kein Mapping")
    quell_id = str(roh.get("quell_id") or "").strip()
    url = str(roh.get("url") or "").strip()
    geprueft = roh.get("geprueft_am")
    erwartet = roh.get("erwartet")
    if not quell_id:
        raise ValueError(f"{ort}: quell_id fehlt")
    if not url.startswith(("http://", "https://")):
        raise ValueError(f"{ort} ({quell_id}): url fehlt oder ist keine http(s)-Adresse")
    if isinstance(geprueft, datetime):
        geprueft = geprueft.date()
    if not isinstance(geprueft, date):
        raise ValueError(f"{ort} ({quell_id}): geprueft_am fehlt oder ist kein Datum")
    if not isinstance(erwartet, dict) or not erwartet:
        raise ValueError(f"{ort} ({quell_id}): erwartet fehlt")
    fehlend = [f for f in KERNFELDER_PFLICHT if not erwartet.get(f)]
    if fehlend:
        raise ValueError(f"{ort} ({quell_id}): Kernfelder fehlen in erwartet: {', '.join(fehlend)}")
    unbekannt = [f for f in erwartet if f not in VERSCHACHTELT and f != "cpv_haupt" and f not in Bekanntmachung.model_fields]
    if unbekannt:
        raise ValueError(f"{ort} ({quell_id}): unbekannte Felder in erwartet: {', '.join(unbekannt)}")
    hinweis = roh.get("hinweis")
    return GoldenEintrag(quell_id=quell_id, url=url, geprueft_am=geprueft, erwartet=dict(erwartet), hinweis=str(hinweis) if hinweis else None)


def pruefe_golden(golden: GoldenSet) -> list[str]:
    """Formale Mängel eines Golden-Sets (leer = in Ordnung)."""
    maengel = []
    if not golden.eintraege:
        maengel.append(f"{golden.pfad.name}: keine Einträge (mindestens einer, auch mit weniger_eintraege_weil)")
    elif len(golden.eintraege) < MINDESTENS_EINTRAEGE and not golden.weniger_eintraege_weil:
        maengel.append(f"{golden.pfad.name}: nur {len(golden.eintraege)} Einträge, mindestens {MINDESTENS_EINTRAEGE} nötig")
    ids = [e.quell_id for e in golden.eintraege]
    if len(set(ids)) != len(ids):
        maengel.append(f"{golden.pfad.name}: doppelte quell_id")
    return maengel


# --- Vergleich -------------------------------------------------------------------------------------


def _ist_wert(modell: Bekanntmachung, feld: str) -> Any:
    if feld == "cpv_haupt":
        return modell.cpv_codes[0] if modell.cpv_codes else None
    if feld in VERSCHACHTELT:
        objekt, attribut = VERSCHACHTELT[feld]
        traeger = getattr(modell, objekt)
        return getattr(traeger, attribut) if traeger is not None else None
    return getattr(modell, feld)


def _norm_text(wert: Any) -> Any:
    if isinstance(wert, str):
        return LEERRAUM.sub(" ", wert).strip()
    return wert


def _gleich(erwartet: Any, ist: Any) -> bool:
    if erwartet is None or ist is None:
        return erwartet is None and (ist is None or ist == "" or ist == [])
    if isinstance(erwartet, bool) or isinstance(ist, bool):
        return erwartet is ist
    if isinstance(ist, datetime):
        if isinstance(erwartet, datetime):
            return erwartet.tzinfo is not None and erwartet == ist
        if isinstance(erwartet, date):
            return ist.astimezone(BERLIN).date() == erwartet
        if isinstance(erwartet, str):
            try:
                return _gleich(datetime.fromisoformat(erwartet), ist)
            except ValueError:
                return False
        return False
    if isinstance(ist, date):
        if isinstance(erwartet, str):
            try:
                return date.fromisoformat(erwartet) == ist
            except ValueError:
                return False
        return erwartet == ist
    if isinstance(ist, list):
        if not isinstance(erwartet, list) or len(erwartet) != len(ist):
            return False
        return all(_gleich(e, i) for e, i in zip(erwartet, ist))
    if isinstance(ist, (int, float)) and not isinstance(ist, bool):
        try:
            return float(erwartet) == float(ist)
        except (TypeError, ValueError):
            return False
    return _norm_text(str(erwartet)) == _norm_text(str(ist))


def vergleichen(eintrag: GoldenEintrag, modell: Bekanntmachung) -> list[Abweichung]:
    """Feld für Feld: jedes Feld aus ``erwartet`` gegen das geparste Modell."""
    abweichungen = []
    for feld, erwartet in eintrag.erwartet.items():
        ist = _ist_wert(modell, feld)
        if not _gleich(erwartet, ist):
            abweichungen.append(Abweichung(feld, erwartet, ist))
    return abweichungen


def auswerten(eintrag: GoldenEintrag, modell: Bekanntmachung | None, fehler: str | None = None) -> EintragErgebnis:
    felder = len(eintrag.erwartet)
    if modell is None:
        return EintragErgebnis(eintrag, geladen=False, felder=felder, fehler=fehler or "nicht geladen")
    return EintragErgebnis(eintrag, geladen=True, felder=felder, abweichungen=vergleichen(eintrag, modell))


# --- Live-Prüfung (Smoke, nur CLI) --------------------------------------------------------------------


@dataclass(frozen=True)
class _AusRohdatei:
    modell: Bekanntmachung
    rohdatei: str
    live_fehler: str


def pruefen_live(golden: GoldenSet, adapter, abrufer, jetzt: datetime, melden=lambda _: None, wurzeln: list[Path] | None = None) -> GoldenErgebnis:
    """Lädt jede Golden-ID live über den Plattform-Adapter und vergleicht. Nie in pytest (Invariante 8).

    ``wurzeln`` (21.12.2026): Scheitert der Live-Abruf, wird der Eintrag aus seiner jüngsten Rohdatei unter ``wurzeln`` geparst
    (wie ``pruefen_rohdateien``); ohne Rohdatei bleibt er mit dem Live-Fehler nicht geladen."""

    def laden(eintrag: GoldenEintrag) -> Bekanntmachung | _AusRohdatei:
        try:
            return _einzelabruf(adapter, abrufer, eintrag, jetzt)
        except Exception as live:  # noqa: BLE001 - Rückfall auf die Rohdatei
            pfad = rohdatei_finden(wurzeln, eintrag.quell_id) if wurzeln else None
            if pfad is None:
                raise
            live_fehler = f"{type(live).__name__}: {str(live)[:200]}"
            name = f"{pfad.parent.name}/{pfad.name}"
            try:
                modell = adapter.parse(pfad.read_bytes(), jetzt, eintrag.url or adapter.einzel_url(eintrag.quell_id, eintrag.version))
            except Exception as roh:  # noqa: BLE001
                raise RuntimeError(f"live {live_fehler}; Rohdatei {name}: {type(roh).__name__}: {str(roh)[:200]}") from roh
            return _AusRohdatei(modell, name, live_fehler)

    return _pruefen(golden, laden, melden)


def rohdatei_finden(wurzeln: list[Path], quell_id: str) -> Path | None:
    """Jüngste Rohdatei ``<wurzel>/<Tagesordner>/<Quell-ID>.*`` (Ablage und ``raw/archive``), sonst None."""
    from ausschreibungen.crawler import begleit

    name = begleit.sicher(quell_id)
    treffer = [p for w in wurzeln if w.is_dir() for p in w.glob(f"*/{name}.*") if p.is_file() and p.name.rsplit(".", 1)[0] == name]
    return max(treffer, key=lambda p: (p.parent.name[:10], p.stat().st_mtime)) if treffer else None


def pruefen_rohdateien(golden: GoldenSet, adapter, wurzeln: list[Path], jetzt: datetime, melden=lambda _: None) -> GoldenErgebnis:
    """Golden-Prüfung ohne Abruf (15.12.2026, Hosts mit Tagesbudget wie plattform.aumass.de): jede Golden-ID aus ihrer jüngsten
    vorhandenen Rohdatei parsen und vergleichen. Prüft den Parser gegen das Golden-Set, nicht, ob die Seite heute noch so
    aussieht; ein Eintrag ohne Rohdatei zählt wie ein nicht ladbarer."""

    def laden(eintrag: GoldenEintrag) -> Bekanntmachung:
        pfad = rohdatei_finden(wurzeln, eintrag.quell_id)
        if pfad is None:
            raise FileNotFoundError(f"keine Rohdatei für {eintrag.quell_id} unter {', '.join(str(w) for w in wurzeln)}")
        return adapter.parse(pfad.read_bytes(), jetzt, eintrag.url or adapter.einzel_url(eintrag.quell_id, eintrag.version))

    return _pruefen(golden, laden, melden)


def _pruefen(golden: GoldenSet, laden, melden) -> GoldenErgebnis:
    ergebnis = GoldenErgebnis(kennung=golden.kennung)
    for eintrag in golden.eintraege:
        modell: Bekanntmachung | None = None
        fehler: str | None = None
        roh: _AusRohdatei | None = None
        try:
            modell = laden(eintrag)
            if isinstance(modell, _AusRohdatei):
                roh, modell = modell, modell.modell
        except Exception as ausnahme:  # noqa: BLE001 - jeder Eintrag für sich
            fehler = f"{type(ausnahme).__name__}: {str(ausnahme)[:200]}"
        auswertung = auswerten(eintrag, modell, fehler)
        if roh is not None:
            auswertung.aus_rohdatei, auswertung.live_fehler = roh.rohdatei, roh.live_fehler
        ergebnis.eintraege.append(auswertung)
        herkunft = f" (aus Rohdatei {roh.rohdatei}, live {roh.live_fehler})" if roh is not None else ""
        if not auswertung.geladen:
            melden(f"  {eintrag.quell_id}: nicht geladen ({auswertung.fehler})")
        elif auswertung.abweichungen:
            melden(f"  {eintrag.quell_id}: {len(auswertung.abweichungen)} von {auswertung.felder} Feldern weichen ab{herkunft}")
            for a in auswertung.abweichungen:
                melden(f"    {a}")
        else:
            melden(f"  {eintrag.quell_id}: {auswertung.felder} Felder stimmen{herkunft}")
    return ergebnis


def _einzelabruf(adapter, abrufer, eintrag: GoldenEintrag, jetzt: datetime) -> Bekanntmachung:
    if hasattr(adapter, "einzel_laden_adresse") and eintrag.url:
        # Plattformen, deren Adresse eine Prüfsumme trägt, die sich aus der Quell-ID nicht bilden lässt (service.bund.de seit
        # dem Neubau 07.12.2026: ``cHash``); die Adresse im Golden-Set ist die im Browser geprüfte
        inhalt, url = adapter.einzel_laden_adresse(eintrag.url)
        return adapter.parse(inhalt, jetzt, url)
    if hasattr(adapter, "einzel_laden"):
        # Plattformen, deren Rohdatei mehr als ein GET braucht (Sitzung, Bündel aus Liste und Detail)
        inhalt, url = adapter.einzel_laden(eintrag.quell_id, eintrag.version)
        return adapter.parse(inhalt, jetzt, url)
    if not hasattr(adapter, "einzel_url"):
        raise RuntimeError(f"Adapter {adapter.kennung} kann keine einzelne Bekanntmachung laden")
    versuche = [eintrag.version, None] if eintrag.version else [None]
    letzter = "keine Antwort"
    for version in versuche:
        url = adapter.einzel_url(eintrag.quell_id, version)
        antwort = abrufer.get(url)
        if antwort.status_code == 200 and antwort.content:
            return adapter.parse(antwort.content, jetzt, url)
        letzter = f"HTTP {antwort.status_code} für {url}"
    raise RuntimeError(letzter)
