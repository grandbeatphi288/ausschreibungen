"""Einfache DAB-Links aus dem Bestand (23.12.2026): Vergabenummern, zu denen wir nur Kurztext haben.

``doe``, ``service-bund`` und Kommunalseiten nennen oft nur ``https://www.deutsches-ausschreibungsblatt.de/VN/<Vergabenummer>``. Der
Link führt ohne Konto auf den vollen Text. ``liste`` läuft auf dem Server (Datenbank, nur lesend) und schreibt je Nummer eine
JSON-Zeile, ``holen`` läuft auf dem Notebook nach der Übergabe und legt die Zeilen als ``state/dab-links.jsonl`` ab. Der nächste
Lauf von ``dab-kommunal`` liest nur diese Datei; ein Fehler hier hält also keinen Crawl auf, die letzte Liste bleibt liegen."""

from __future__ import annotations

import json
import os
from collections.abc import Iterator
from datetime import datetime, timezone
from pathlib import Path

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from ausschreibungen import server, sync
from ausschreibungen.crawler import dab_kommunal as dk
from ausschreibungen.model.tabellen import BekanntmachungZeile

KURZ = 2000  # Zeichen: darunter gilt der vorhandene Text als Kurztext (Bestand 23.12.2026: 227 von 300 Nummern)


def liste(sitzung: Session, jetzt: datetime | None = None) -> Iterator[dict]:
    """Nummern ohne Eintrag in ``dab-kommunal`` und ohne längeren Text in einer anderen Quelle; offene Fristen zuerst (die nächste
    voran, abgelaufene Bekanntmachungen nimmt das DAB vom Netz), dann die übrigen, neueste zuerst."""
    jetzt = jetzt or datetime.now(timezone.utc)
    b = BekanntmachungZeile
    vorhanden = {x.casefold() for x in sitzung.scalars(select(b.quell_id).where(b.quelle == dk.KENNUNG))}
    muster = "%ausschreibungsblatt.de/VN/%"
    abfrage = select(b.quelle, b.titel, b.quell_url, b.vergabeunterlagen_url, b.volltext, b.angebotsfrist, b.eingang_am).where(
        b.quelle != dk.KENNUNG, or_(b.quell_url.like(muster), b.vergabeunterlagen_url.like(muster), b.volltext.like(muster))
    ).order_by(func.length(func.coalesce(b.volltext, "")).desc(), b.id)
    gefunden: dict[str, dict] = {}
    for quelle, titel, url, unterlagen, volltext, frist, eingang in sitzung.execute(abfrage):
        nummern = {m for t in (url, unterlagen, volltext) if t for m in dk.VN_LINK.findall(t)}
        if len(nummern) != 1:  # Sammelseite: Titel und Text gehören nicht zu einer Nummer
            continue
        vn = nummern.pop()
        if vn.casefold() in vorhanden:
            continue
        frist, eingang = (x.replace(tzinfo=timezone.utc) if x is not None and x.tzinfo is None else x for x in (frist, eingang))
        z = gefunden.setdefault(vn, {"vn": vn, "titel": titel, "quelle": quelle, "text": len(volltext or ""), "frist": frist, "eingang": eingang})
        z["frist"] = z["frist"] or frist
    kurz = [z for z in gefunden.values() if z["text"] < KURZ]
    offen = sorted((z for z in kurz if z["frist"] and z["frist"] > jetzt), key=lambda z: (z["frist"], z["vn"]))
    rest = sorted((z for z in kurz if not (z["frist"] and z["frist"] > jetzt)),
                  key=lambda z: (-(z["eingang"].timestamp() if z["eingang"] else 0), z["vn"]))
    for z in offen + rest:
        yield {"vn": z["vn"], "titel": z["titel"], "quelle": z["quelle"], "text": z["text"], "frist": z["frist"].isoformat() if z["frist"] else None}


def holen(ziel: sync.Ziel, ordner: Path, starten: sync.Starter = sync._starten) -> int:
    """Liste vom Server holen und ablegen; Rückgabe: Anzahl. Wirft ``SyncFehler``, die bisherige Datei bleibt dann."""
    antwort = starten(ziel.fernbefehl(f"docker compose -f {server.COMPOSE_DATEI} exec -T app ausschreibungen dab-links liste </dev/null"))
    if antwort.returncode != 0:
        raise sync.SyncFehler(f"DAB-Links nicht lesbar (rc={antwort.returncode}): {(antwort.stderr or '')[:300]}")
    zeilen = [z for z in antwort.stdout.splitlines() if z.startswith("{")]
    for z in zeilen:
        json.loads(z)
    pfad = ordner / dk.LISTE_DATEI
    neu = pfad.with_suffix(".neu")
    neu.write_text("".join(f"{z}\n" for z in zeilen), encoding="utf-8")
    os.replace(neu, pfad)
    return len(zeilen)
