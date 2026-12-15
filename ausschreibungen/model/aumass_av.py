"""AV-Nummern von aumass, die andere Quellen schon führen (15.12.2026): Der Datenservice (``doe``) und service.bund verlinken
die Bekanntmachung auf plattform.aumass.de („https://plattform.aumass.de/Veroeffentlichung/AV29049A“), service.bund führt
manche unter der Kennung ``aumass/2026/10/AV266558-EU-E002``. Messung 15.12.2026: 995 doe- und 654 service-bund-Zeilen mit
aumass-Link, 191 service-bund-Kennungen ``aumass/…``. ``av_im_bestand`` liefert sie für die Reihenfolge der Detailseiten von
``aumass-websuche`` (Tagesbudget: was schon da ist, kommt nach dem Unbekannten)."""

from __future__ import annotations

import re

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

AV = re.compile(r"(?<![A-Z0-9])(AV[0-9A-F]{6}(?:-[A-Z]{1,3})?)(?![0-9A-Z])")


def av_nummern(text: str | None) -> list[str]:
    """AV-Nummern in einem aumass-Link oder einer Kennung, groß geschrieben, je einmal."""
    if not text or "aumass" not in text.lower():
        return []
    return list(dict.fromkeys(m.group(1) for m in AV.finditer(text.upper())))


def av_im_bestand(sitzung: Session) -> list[str]:
    from ausschreibungen.model.tabellen import BekanntmachungZeile as B

    url = func.lower(B.vergabeunterlagen_url)
    bedingung = or_(url.like("%aumass.de%"), func.lower(B.quell_id).like("aumass/%"))
    aus: set[str] = set()
    for u, q in sitzung.execute(select(B.vergabeunterlagen_url, B.quell_id).where(B.quelle.in_(("doe", "service-bund")), bedingung)):
        aus |= set(av_nummern(u)) | set(av_nummern(q))
    return sorted(aus)
