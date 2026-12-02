"""Aufträge aus der Datenbank (Server): je offener Ausschreibung die Adresse ihrer Vergabeunterlagen."""

from __future__ import annotations

import re
from dataclasses import asdict, dataclass
from datetime import datetime, timedelta, timezone
from urllib.parse import parse_qs, urlsplit

from sqlalchemy import select
from sqlalchemy.orm import Session

from ausschreibungen.model.tabellen import BekanntmachungZeile

FAMILIEN = ("eo", "cx", "ns", "rib")
MINDESTREST = timedelta(hours=6)  # kürzer vor Fristende nicht mehr anfangen
_CX = re.compile(r"/(?:Center|VMPCenter|Satellite|VMPSatellite)/notice/(CX[A-Z0-9]+)", re.I)
_NS = re.compile(r"^54321-(?:Net)?Tender-([0-9a-f]+-[0-9a-f]+)$", re.I)
_RIB = re.compile(r"^/public/publications/(\d+)")


@dataclass(frozen=True)
class Auftrag:
    familie: str
    schluessel: str
    quelle: str
    quell_id: str
    url: str
    frist: str  # ISO, UTC


def erkennen(url: str | None) -> tuple[str, str, str] | None:
    """(Familie, Schlüssel, Adresse zum Anfangen) oder None."""
    try:
        teile = urlsplit((url or "").strip())
        host = (teile.hostname or "").removeprefix("www.")
    except ValueError:
        return None
    if teile.scheme not in ("http", "https") or not host:
        return None
    werte = parse_qs(teile.query)
    if host == "evergabe-online.de":
        nummer = (werte.get("id") or [""])[0]
        if nummer.isdigit() and teile.path in ("/tenderdetails.html", "/tenderdocuments.html"):
            return "eo", nummer, f"https://www.evergabe-online.de/tenderdocuments.html?id={nummer}"
        return None
    if m := _CX.search(teile.path):
        return "cx", m.group(1).upper(), f"https://{teile.netloc}{teile.path[: m.end()]}"
    if "/NetServer" in teile.path:
        oid = (werte.get("TOID") or werte.get("TenderOID") or werte.get("TWOID") or [""])[0]
        if m := _NS.match(oid):
            basis = f"https://{teile.netloc}{teile.path[: teile.path.index('/NetServer')]}/NetServer/"
            return "ns", m.group(1).lower(), f"{basis}TenderingProcedureDetails?function=_Details&TenderOID={oid}&thContext=publications"
        return None
    if host == "meinauftrag.rib.de" and (m := _RIB.match(teile.path)):
        return "rib", m.group(1), f"https://meinauftrag.rib.de/public/publications/{m.group(1)}"
    return None


def auftraege(sitzung: Session, jetzt: datetime | None = None) -> list[Auftrag]:
    """Offene Ausschreibungen und Berichtigungen, je Schlüssel einer; die späteste Frist zählt (Fristverlängerung)."""
    jetzt = jetzt or datetime.now(timezone.utc)
    z = BekanntmachungZeile
    abfrage = (
        select(z.quelle, z.quell_id, z.quell_url, z.vergabeunterlagen_url, z.angebotsfrist)
        .where(z.bekanntmachungsart.in_(("auftragsbekanntmachung", "berichtigung")), z.angebotsfrist > jetzt + MINDESTREST)
        .order_by(z.angebotsfrist, z.id)
    )
    ergebnis: dict[tuple[str, str], Auftrag] = {}
    for quelle, quell_id, quell_url, unterlagen_url, frist in sitzung.execute(abfrage):
        gefunden = erkennen(quell_url) or erkennen(unterlagen_url)
        if gefunden is None:
            continue
        familie, schluessel, url = gefunden
        if frist.tzinfo is None:
            frist = frist.replace(tzinfo=timezone.utc)
        alt = ergebnis.get((familie, schluessel))
        # die plattformeigene Zeile behält Quelle und Quell-ID, nur die Frist rückt nach
        eigen = erkennen(quell_url) is not None
        spaeteste = frist.isoformat()  # aufsteigend gelesen: die letzte ist die späteste
        if alt is None or eigen:
            ergebnis[familie, schluessel] = Auftrag(familie, schluessel, quelle, quell_id, url, spaeteste)
        else:
            ergebnis[familie, schluessel] = Auftrag(**(asdict(alt) | {"frist": spaeteste}))
    return sorted(ergebnis.values(), key=lambda a: a.frist)
