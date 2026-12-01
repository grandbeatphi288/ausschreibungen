"""B_I-Kennungen im Bestand (1.12.2026): Links und Texte anderer Quellen nennen die Kennung einer Bekanntmachung auf
bi-medien.de („https://bi-medien.de/ausschreibungsdienste/ausschreibungen/D463584918“, „unter dem Code D463584918“,
„bi-Ident-Code: D 436695469“). ``codes_im_bestand`` liefert sie für den Crawler (``crawler/bi_medien.py``)."""

from __future__ import annotations

import re

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

CODE = re.compile(r"(?<![A-Za-z0-9])D ?(4\d{8})(?!\d)")
NAMEN = re.compile(r"\bbi-?medien\b|\bB[_ ]I[ _](?:code|MEDIEN|eVergabe)\b|\bbi-Ident", re.I)
UMFELD = 250
# abgelaufene Seiten sind nach wenigen Monaten weg; die Kennung beginnt mit dem Jahr seit 1980 (46 = 2026)
JAHRE_ZURUECK = 1


def codes(text: str | None) -> list[str]:
    """Kennungen in Text oder Adresse, die im Umfeld B_I MEDIEN nennen; je einmal, in Reihenfolge."""
    if not text or not NAMEN.search(text):
        return []
    stellen = [m.span() for m in NAMEN.finditer(text)]
    aus = [f"D{m.group(1)}" for m in CODE.finditer(text)
           if any(a - UMFELD <= m.start() <= b + UMFELD for a, b in stellen)]
    return list(dict.fromkeys(aus))


def unterlagen_url(text: str | None) -> str | None:
    """Link auf die Seite der Bekanntmachung, wenn der Text genau eine Kennung nennt."""
    gefunden = codes(text)
    return f"https://bi-medien.de/ausschreibungsdienste/ausschreibungen/{gefunden[0]}" if len(gefunden) == 1 else None


def codes_im_bestand(sitzung: Session, jahr: int) -> list[str]:
    from ausschreibungen.model.tabellen import BekanntmachungZeile as B

    aus: set[str] = set()
    ab = f"D{jahr - 1980 - JAHRE_ZURUECK:02d}"
    url, text = func.lower(B.vergabeunterlagen_url), func.lower(B.volltext)
    bedingung = or_(url.like("%bi-medien%"), url.like("%bimedien%"), text.like("%bi-medien%"), text.like("%bimedien%"), text.like("%b\\_i %", escape="\\"))
    for u, t in sitzung.execute(select(B.vergabeunterlagen_url, B.volltext).where(B.quelle != "bi-medien", bedingung)):
        aus |= set(codes(u)) | set(codes(t))
    return sorted(c for c in aus if c >= ab)
