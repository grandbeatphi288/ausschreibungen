"""Laufprotokoll des Notebooks auf dem Server übernehmen (Phase 11).

``sync`` überträgt bei jeder Übergabe alle Laufeinträge der Status-Datenbank als
``raw/incoming/_logs/laeufe.jsonl`` (Phase 5). Hier werden sie in ``laufprotokoll`` übernommen:
eindeutig über (Rechnername, Lauf-ID des Notebooks), ein schon übernommener Lauf wird aktualisiert
(z. B. die Übergabe selbst, die beim Export noch „laeuft“). Der Notebook-Lauf „sync“ heißt auf dem
Server „uebergabe“ (Abschnitt 6).
"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from ausschreibungen.model.tabellen import FundstelleZeile, LaufprotokollZeile

ARTEN = {"sync": "uebergabe"}
FELDER = ("art", "quelle", "modus", "gestartet_am", "beendet_am", "status", "verarbeitet", "neu", "geaendert", "verknuepft", "fehler", "details")


def _zeit(wert: str | None) -> datetime | None:
    if not wert:
        return None
    zeit = datetime.fromisoformat(wert)
    return zeit if zeit.tzinfo else zeit.replace(tzinfo=timezone.utc)


def _vergleichbar(wert):
    """SQLite liefert Zeitpunkte ohne Zeitzone (gespeichert in UTC): für den Vergleich angleichen."""
    if isinstance(wert, datetime) and wert.tzinfo is None:
        return wert.replace(tzinfo=timezone.utc)
    return wert


def laeufe_uebernehmen(sitzung: Session, pfad: Path) -> tuple[int, int]:
    """(neu, aktualisiert); ohne Datei (0, 0). Ungültige Zeilen werden übersprungen."""
    if not pfad.is_file():
        return 0, 0
    vorhanden = {
        (z.herkunft, z.herkunft_id): z
        for z in sitzung.scalars(select(LaufprotokollZeile).where(LaufprotokollZeile.herkunft.is_not(None)))
    }
    neu = aktualisiert = 0
    for zeile in pfad.read_text(encoding="utf-8").splitlines():
        try:
            eintrag = json.loads(zeile)
            schluessel = (str(eintrag["notebook"]), int(eintrag["id"]))
            werte = {
                "art": ARTEN.get(eintrag["art"], eintrag["art"])[:16],
                "quelle": eintrag.get("quelle"),
                "modus": (eintrag.get("modus") or None) and str(eintrag["modus"])[:32],
                "gestartet_am": _zeit(eintrag["gestartet_am"]),
                "beendet_am": _zeit(eintrag.get("beendet_am")),
                "status": str(eintrag.get("status") or "laeuft")[:16],
                "verarbeitet": int(eintrag.get("verarbeitet") or 0),
                "neu": int(eintrag.get("neu") or 0),
                "geaendert": int(eintrag.get("geaendert") or 0),
                "verknuepft": int(eintrag.get("verknuepft") or 0),
                "fehler": int(eintrag.get("fehler") or 0),
                "details": eintrag.get("details"),
            }
        except (ValueError, KeyError, TypeError):
            continue
        if werte["gestartet_am"] is None:
            continue
        zeile_db = vorhanden.get(schluessel)
        if zeile_db is None:
            zeile_db = LaufprotokollZeile(herkunft=schluessel[0], herkunft_id=schluessel[1], **werte)
            sitzung.add(zeile_db)
            vorhanden[schluessel] = zeile_db
            neu += 1
        elif any(_vergleichbar(getattr(zeile_db, f)) != _vergleichbar(werte[f]) for f in ("status", "beendet_am", "verarbeitet", "neu", "geaendert", "fehler")):
            for feld in FELDER:
                setattr(zeile_db, feld, werte[feld])
            aktualisiert += 1
    sitzung.flush()
    return neu, aktualisiert


def fundstellen_uebernehmen(sitzung: Session, pfad: Path) -> tuple[int, int]:
    """Fundstellen der Spiegel (``_logs/fundstellen.jsonl``, 12.11.2026) in ``fundstelle`` übernehmen,
    eindeutig über (quelle, quell_id). (neu, aktualisiert); ohne Datei (0, 0)."""
    if not pfad.is_file():
        return 0, 0
    vorhanden = {(z.quelle, z.quell_id): z for z in sitzung.scalars(select(FundstelleZeile))}
    neu = aktualisiert = 0
    for zeile in pfad.read_text(encoding="utf-8").splitlines():
        try:
            e = json.loads(zeile)
            schluessel = (str(e["quelle"])[:63], str(e["quell_id"])[:255])
            werte = {
                "bekannt_bei": str(e["bekannt_bei"])[:63],
                "titel": e.get("titel"),
                "veroeffentlicht_am": _zeit(e.get("veroeffentlicht_am")),
                "erstmals_am": _zeit(e["erstmals_am"]),
                "zuletzt_am": _zeit(e["zuletzt_am"]),
            }
        except (ValueError, KeyError, TypeError):
            continue
        if werte["erstmals_am"] is None or werte["zuletzt_am"] is None:
            continue
        zeile_db = vorhanden.get(schluessel)
        if zeile_db is None:
            zeile_db = vorhanden[schluessel] = FundstelleZeile(quelle=schluessel[0], quell_id=schluessel[1], **werte)
            sitzung.add(zeile_db)
            neu += 1
        elif any(_vergleichbar(getattr(zeile_db, f)) != _vergleichbar(w) for f, w in werte.items()):
            for feld, wert in werte.items():
                setattr(zeile_db, feld, wert)
            aktualisiert += 1
    sitzung.flush()
    return neu, aktualisiert
