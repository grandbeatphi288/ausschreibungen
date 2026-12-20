"""TED-Nummern an den Bekanntmachungen des Datenservice nachtragen (19.12.2026).

Der TED-Adapter (``crawler/ted.py``) legt die Trefferlisten jedes Erscheinungstags als Begleitdateien ab
(``liste-<Tag>-<n>.nummern.json``). Sie nennen je Bekanntmachung eForms-Kennung, Fassung und TED-Nummer. Die eForms-Dateien des
Datenservice tragen die TED-Nummer nicht; hier kommt sie an die passende doe-Zeile.

Zugeordnet wird über den Namen der Rohdatei (``<Kennung>-<Fassung>.xml``), nicht über die Quell-ID: Der Import führt eine
Änderungsbekanntmachung als weitere Version unter der Quell-ID ihres Originals (``pipeline.einordnen``), die TED-Nummer gehört
aber zur Änderung. Gefüllt werden nur leere Felder. Zeilen, die die Quelle ausdrücklich als national führt (``eu`` = False),
bleiben unberührt (Modellregel: TED-Nummer nur bei EU-weiten Bekanntmachungen).
"""

from __future__ import annotations

import re
from collections.abc import Iterable

from sqlalchemy import select
from sqlalchemy.orm import Session

from ausschreibungen.model.tabellen import BekanntmachungZeile

QUELLE = "doe"
STAPEL = 500
ROHDATEI = re.compile(r"(?:^|/)([0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12})-(\d{1,2})(?:\.\d+)?\.xml$", re.I)


def fassung_aus_rohdatei(rohdatei: str | None) -> tuple[str, int] | None:
    m = ROHDATEI.search(rohdatei or "")
    return (m.group(1).lower(), int(m.group(2))) if m else None


def nachtragen(sitzung: Session, eintraege: Iterable[tuple[str, int, str]]) -> int:
    """``eintraege``: (eForms-Kennung, Fassung, TED-Nummer). Liefert die Zahl gefüllter Zeilen; ohne Commit."""
    nummern = {(kennung.lower(), version): nummer for kennung, version, nummer in eintraege}
    if not nummern:
        return 0
    B = BekanntmachungZeile
    ziele: dict[int, str] = {}
    for zeile_id, rohdatei in sitzung.execute(select(B.id, B.rohdatei).where(B.quelle == QUELLE, B.ted_nummer.is_(None), B.eu.is_not(False))):
        fassung = fassung_aus_rohdatei(rohdatei)
        if fassung in nummern:
            ziele[zeile_id] = nummern[fassung]
    ids = sorted(ziele)
    for start in range(0, len(ids), STAPEL):
        for zeile_id, eu, felder in sitzung.execute(select(B.id, B.eu, B.felder).where(B.id.in_(ids[start : start + STAPEL]))).all():
            nummer = ziele[zeile_id]
            werte = {"ted_nummer": nummer, "felder": (felder or {}) | {"ted_nummer": nummer}}
            if eu is None:  # wie ``eu_status.ableiten``: nach der Angabe der Quelle entscheidet die TED-Nummer
                werte |= {"eu_status": True, "eu_status_herkunft": "ted"}
            sitzung.execute(B.__table__.update().where(B.__table__.c.id == zeile_id).values(**werte))
    return len(ids)
