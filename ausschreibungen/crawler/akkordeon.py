"""Vergabeseiten als Bootstrap-Akkordeon (``div.accordion-item`` mit Kopf und ``accordion-body``), Welle 11 (17.11.2026):
gemeinsame Hilfen für ``stadtwerke-jena`` und ``vergabe-ahw``. Rohdatei beider Adapter ist ein ZIP mit ``seite.url``
(Listenseite) und ``eintrag.html`` (der Eintrag byte-genau aus der Seite: das ``div.accordion-item`` bzw. die
Tabellenzeile ``<tr>``)."""

from __future__ import annotations

import html as html_modul
import io
import re
import zipfile
from urllib.parse import urljoin

from ausschreibungen.crawler import html_hilfen as h
from ausschreibungen.crawler import kommunal_weblication as wb

ZIP_ZEIT = (2026, 1, 1, 0, 0, 0)
ELEMENT = re.compile(rb'<div\s+class="accordion-item"')
KOPF = re.compile(rb'class="accordion-(?:header|button)\b[^"]*"[^>]*>(.*?)</(?:div|h\d|button)\s*>', re.S)
TRENNER = re.compile(rb"<br\s*/?>|</p\s*>|</li\s*>|</h\d\s*>|</div\s*>|</tr\s*>|</td\s*>", re.I)
LINK = re.compile(rb'<a\b[^>]*?\bhref="([^"]*)"[^>]*>(.*?)</a\s*>', re.I | re.S)


def klartext(roh: bytes) -> str:
    t = re.sub(rb"<(script|style|svg)\b.*?</\1>", b" ", roh, flags=re.S | re.I)
    return h.norm(html_modul.unescape(re.sub(rb"<[^>]+>", b" ", t).decode("utf-8", "replace")).replace("\xa0", " ")) or ""


def elemente(roh: bytes) -> list[bytes]:
    """Die Akkordeon-Einträge der Seite byte-genau, in Seitenreihenfolge."""
    skripte = wb._skriptbereiche(roh)
    return [roh[m.start(): wb._ende(roh, m.start(), b"div", skripte)] for m in ELEMENT.finditer(roh) if not wb._im_skript(m.start(), skripte)]


def kopf(eintrag: bytes) -> str:
    m = KOPF.search(eintrag)
    return klartext(m.group(1)) if m else ""


def koerper(eintrag: bytes) -> bytes:
    i = eintrag.find(b"accordion-body")
    return eintrag[eintrag.find(b">", i) + 1:] if i >= 0 else b""


def zeilen(fragment: bytes) -> list[str]:
    return [z for z in (klartext(x) for x in TRENNER.split(fragment)) if z]


def links(fragment: bytes, basis: str) -> list[tuple[str, str]]:
    """(absolute Adresse, Linktext) ohne mailto/javascript."""
    ergebnis = []
    for m in LINK.finditer(fragment):
        href = html_modul.unescape(m.group(1).decode("utf-8", "replace")).strip()
        if href and not href.startswith(("#", "mailto:", "javascript:", "tel:")):
            ergebnis.append((urljoin(basis, href), klartext(m.group(2))))
    return ergebnis


def felder(zs: list[str], namen: tuple[str, ...]) -> dict[str, str]:
    """„Name: Wert“-Zeilen, auch Beschriftung und Wert in zwei Zeilen (AHW); der erste Treffer je Name zählt
    (Groß-/Kleinschreibung egal)."""
    werte: dict[str, str] = {}
    muster = re.compile(r"^(%s)\s*:\s*(.*)$" % "|".join(re.escape(n) for n in namen), re.I)
    for i, z in enumerate(zs):
        m = muster.match(z)
        if m:
            name = next(n for n in namen if n.lower() == m.group(1).lower())
            wert = m.group(2).strip()
            if not wert and i + 1 < len(zs) and not muster.match(zs[i + 1]):
                wert = zs[i + 1]
            werte.setdefault(name, wert)
    return werte


def buendel(seiten_url: str, eintrag: bytes) -> bytes:
    puffer = io.BytesIO()
    with zipfile.ZipFile(puffer, "w", zipfile.ZIP_DEFLATED) as archiv:
        for name, inhalt in (("seite.url", seiten_url.encode("utf-8")), ("eintrag.html", eintrag)):
            info = zipfile.ZipInfo(name, date_time=ZIP_ZEIT)
            info.compress_type = zipfile.ZIP_DEFLATED
            archiv.writestr(info, inhalt)
    return puffer.getvalue()


def entbuendeln(rohdaten: bytes, kennung: str) -> tuple[str, bytes]:
    try:
        with zipfile.ZipFile(io.BytesIO(rohdaten)) as archiv:
            if not {"seite.url", "eintrag.html"} <= set(archiv.namelist()):
                raise ValueError(f"{kennung}: ZIP ohne seite.url/eintrag.html")
            return archiv.read("seite.url").decode("utf-8"), archiv.read("eintrag.html")
    except zipfile.BadZipFile as fehler:
        raise ValueError(f"{kennung}: Rohdatei ist kein ZIP") from fehler
