"""Server: übertragene Unterlagen in die Tabelle ``unterlagen`` eintragen und zu einer Bekanntmachung finden."""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path

from sqlalchemy import delete, or_, select
from sqlalchemy.orm import Session

from ausschreibungen.model.tabellen import BekanntmachungZeile, UnterlagenStandZeile, UnterlagenZeile
from ausschreibungen.unterlagen.auftraege import erkennen


def eintragen(sitzung: Session, wurzel: Path) -> int:
    """Alle Listen lesen; schon Eingetragenes bleibt (idempotent). Rückgabe: neue Zeilen."""
    bekannt = {tuple(z) for z in sitzung.execute(select(UnterlagenZeile.familie, UnterlagenZeile.schluessel, UnterlagenZeile.version))}
    neu = 0
    for liste in sorted((wurzel / "_listen").glob("*.jsonl")):
        for text in liste.read_text(encoding="utf-8").splitlines():
            try:
                z = json.loads(text)
            except ValueError:
                continue  # abgeschnittene letzte Zeile; das Verfahren wird dann erneut übergeben
            if (z["familie"], z["schluessel"], z["version"]) in bekannt:
                continue
            bekannt.add((z["familie"], z["schluessel"], z["version"]))
            sitzung.add(UnterlagenZeile(familie=z["familie"], schluessel=z["schluessel"], version=z["version"], quelle=z["quelle"], quell_id=z["quell_id"], url=z["url"],
                                        abgerufen_am=datetime.fromisoformat(z["abgerufen_am"]), ordner=z["ordner"], bytes=z["bytes"], dateien=z["dateien"]))
            neu += 1
    sitzung.commit()
    return neu


def stand_eintragen(sitzung: Session, wurzel: Path) -> int:
    """``_stand.jsonl`` des Notebooks (ganzer Stand des Unterlagen-Laufs) ersetzt die Tabelle ``unterlagen_stand``. Fehlt die
    Datei oder ist eine Zeile unlesbar, bleibt die Tabelle unverändert. Rückgabe: eingetragene Verfahren (0 ohne Datei)."""
    datei = wurzel / "_stand.jsonl"
    if not datei.is_file():
        return 0
    zeilen = []
    for text in datei.read_text(encoding="utf-8").splitlines():
        if not text.strip():
            continue
        try:
            z = json.loads(text)
        except ValueError:
            return 0  # halb geschrieben: beim nächsten Mal
        zeilen.append(UnterlagenStandZeile(
            familie=z["familie"], schluessel=z["schluessel"], quelle=z["quelle"], quell_id=z["quell_id"], zustand=z["zustand"],
            hinweis=z.get("hinweis") or None, versucht_am=datetime.fromisoformat(z["abgerufen_am"]) if z.get("abgerufen_am") else None,
            versuche=z.get("versuche") or 0, version=z.get("version") or 0))
    sitzung.execute(delete(UnterlagenStandZeile))
    sitzung.add_all(zeilen)
    sitzung.commit()
    return len(zeilen)


def zu_bekanntmachung(sitzung: Session, zeile: BekanntmachungZeile) -> list[UnterlagenZeile]:
    """Unterlagen der Bekanntmachung, ihrer Dubletten und ihres Verfahrens, neueste Version zuerst. Dazu Unterlagen desselben
    Verfahrens auf der Plattform (Familie und Schlüssel aus Quell- und Unterlagen-Adresse), auch wenn sie unter einer anderen
    Meldung geladen wurden (07.12.2026: service.bund-Import „eVergabe/<id>“ und evergabe-online „<id>“ in verschiedenen Verfahren)."""
    b = BekanntmachungZeile
    gleich = [b.id == zeile.id]
    if zeile.gruppe_id:
        gleich.append(b.gruppe_id == zeile.gruppe_id)
    if zeile.verfahren_id:
        gleich.append(b.verfahren_id == zeile.verfahren_id)
    zeilen = list(sitzung.execute(select(b.quelle, b.quell_id, b.quell_url, b.vergabeunterlagen_url).where(or_(*gleich))))
    paare = {(q, i) for q, i, _, _ in zeilen}
    if not paare:
        return []
    schluessel = {(g[0], g[1]) for _, _, qu, vu in zeilen for adr in (qu, vu) if (g := erkennen(adr)) is not None}
    u = UnterlagenZeile
    bedingung = u.quell_id.in_({p[1] for p in paare})
    if schluessel:
        bedingung = or_(bedingung, u.schluessel.in_({s for _, s in schluessel}))
    treffer = sitzung.scalars(select(u).where(bedingung).order_by(u.version.desc(), u.id))
    return [z for z in treffer if (z.quelle, z.quell_id) in paare or (z.familie, z.schluessel) in schluessel]


def dateipfad(wurzel: Path, zeile: UnterlagenZeile, nr: int) -> Path | None:
    """Pfad der Datei ``nr``; None außerhalb der Ablage oder wenn sie fehlt."""
    if not 0 <= nr < len(zeile.dateien):
        return None
    wurzel = wurzel.resolve()
    pfad = (wurzel / zeile.ordner / zeile.dateien[nr]["name"]).resolve()
    return pfad if pfad.is_relative_to(wurzel) and pfad.is_file() else None
