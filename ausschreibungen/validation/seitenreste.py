"""Seitenreste in Volltexten aus Webseiten (Punkt 11 der Entscheidungen vom 08.12.2026, Volltext-Stichprobe 237 Einträge).

Ein Volltext mit ``volltext_quelle == "seite"`` gilt als Text mit Seitenresten, wenn einer der beiden Suchwege der Stichprobe
anschlägt:

* **Seitenwörter**: mindestens ``MIN_SEITENWOERTER`` verschiedene Wörter des Seitenrahmens (Impressum, Datenschutz,
  Barrierefreiheit, Cookie, Sitemap, „Zum Inhalt springen“ …) – so sahen die Fälle mit linker Leiste oder Fußzeile aus.
* **Kurzzeilen-Block**: mindestens ``MIN_KURZZEILEN`` aufeinanderfolgende Zeilen mit höchstens ``KURZ_WOERTER`` Wörtern,
  wie ein Menü, und dazu mindestens ein Wort des Seitenrahmens (Tabellen aus Feldname und Wert sehen sonst gleich aus).

Gemessen und berichtet (``validate``, Dashboard), ohne Schwelle; Beispiele mit Quell-ID für die Nacharbeit.
"""

from __future__ import annotations

import re

MIN_SEITENWOERTER = 3
MIN_KURZZEILEN = 10
KURZ_WOERTER = 3

SEITENWOERTER = {
    "impressum": re.compile(r"\bImpressum\b", re.I),
    "datenschutz": re.compile(r"\bDatenschutz(?:erkl(?:ä|ae)rung|hinweise)?\b", re.I),
    "barrierefreiheit": re.compile(r"\bBarrierefreiheit|Erkl(?:ä|ae)rung zur Barrierefreiheit\b", re.I),
    "cookie": re.compile(r"\bCookie(?:s|-Einstellungen|einstellungen)?\b", re.I),
    "sitemap": re.compile(r"\bSitemap\b", re.I),
    "inhalt_springen": re.compile(r"\b(?:Zum|Direkt zum) (?:Haupt)?[Ii]nhalt(?: springen)?\b"),
    "navigation": re.compile(r"\b(?:Hauptnavigation|Navigation (?:überspringen|öffnen|schließen)|Menü (?:öffnen|schließen))\b", re.I),
    "leichte_sprache": re.compile(r"\bLeichte Sprache\b"),
    "gebaerdensprache": re.compile(r"\bGebärdensprache\b"),
    "seite_drucken": re.compile(r"\b(?:Seite drucken|Seite teilen|Seite weiterempfehlen)\b", re.I),
    "nach_oben": re.compile(r"\b(?:Nach oben|Zum Seitenanfang)\b", re.I),
    "social": re.compile(r"\b(?:Facebook|Instagram|YouTube|LinkedIn|Mastodon)\b"),
}


def seitenwoerter(text: str) -> list[str]:
    return [name for name, muster in SEITENWOERTER.items() if muster.search(text)]


def laengster_kurzzeilen_block(text: str) -> int:
    laengster = lauf = 0
    for zeile in text.splitlines():
        zeile = zeile.strip()
        if not zeile:
            continue  # Leerzeilen unterbrechen ein Menü nicht
        if len(zeile.split()) <= KURZ_WOERTER and not zeile.endswith(":") and not re.search(r"\d", zeile):
            lauf += 1
            laengster = max(laengster, lauf)
        else:
            lauf = 0
    return laengster


def seitenrest(text: str | None) -> str | None:
    """Suchweg, der anschlägt („seitenwoerter“, „kurzzeilen“), sonst None."""
    if not text:
        return None
    woerter = seitenwoerter(text)
    if len(woerter) >= MIN_SEITENWOERTER:
        return "seitenwoerter"
    # Stichprobe 09.12.2026 (6.000 Seitentexte): Kurzzeilen allein treffen auch Tabellen aus Feldname und Wert (RIB „Vergabeordnung |
    # VOB/A“, Zuschlagskriterien) – ein Menü zählt nur mit mindestens einem Wort des Seitenrahmens; „Barrierefreiheit“ nicht, das
    # ist in eForms auch ein soziales Ziel der Beschaffung
    if set(woerter) - {"barrierefreiheit"} and laengster_kurzzeilen_block(text) >= MIN_KURZZEILEN:
        return "kurzzeilen"
    return None
