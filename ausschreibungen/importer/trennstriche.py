"""Weiche Trennstriche (U+00AD) und Zeichen ohne Breite im Bestand nachziehen, ohne Neu-Import (11.12.2026).

Das Modell (``schema.Bekanntmachung._bereinigen``) löst sie seit 11.12.2026 beim Parsen auf: Seitentexte ohne sie
(``ohne_unsichtbare``), eForms- und PDF-Texte seit 13.12.2026 je Vorkommen (``trennstriche_aufgeloest``: zwischen
Kleinbuchstaben weg, sonst Bindestrich „-“). Gespeicherte Zeilen behalten den alten Text, bis sie neu gelesen werden. ``bestand_bereinigen`` wendet dieselbe Regel auf
die gespeicherten Spalten an, nur bei Zeilen, die eines dieser Zeichen enthalten; ``suchvektor`` (berechnete Spalte) folgt
von selbst, die Kategorien werden für geänderte Zeilen neu zugeordnet.

Nicht reparierbar ist ein Text, aus dem U+00AD schon weggenommen wurde (PDF-Texte, die zwischen dem Einspielen von welle1012 am
11.12.2026 und dieser Änderung gelesen wurden: „RhedaWiedenbrück“); dafür hilft nur ``reparse --kennung …``.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Callable

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from ausschreibungen.model.schema import ohne_unsichtbare, trennstriche_aufgeloest
from ausschreibungen.model.tabellen import BekanntmachungZeile

ZEICHEN = ("­", "​", "‌", "‍", "⁠", "﻿")
SPALTEN = ("volltext", "volltext_html", "kurzbeschreibung", "langbeschreibung", "leistungstext")
BESCHREIBUNGEN = ("kurzbeschreibung", "langbeschreibung", "leistungstext")


def neue_werte(zeile: BekanntmachungZeile) -> dict[str, str]:
    """Spalten, die sich nach der Regel des Modells ändern (Name → neuer Wert); leer, wenn nichts zu tun ist. Titel und
    Auftraggeber bleiben (Gruppenschlüssel); ein Wert, der leer würde, bleibt ebenfalls."""
    neu: dict[str, str | None] = {}
    if zeile.volltext and zeile.volltext_quelle in ("eforms", "pdf"):
        neu["volltext"] = trennstriche_aufgeloest(zeile.volltext).strip()
        if zeile.volltext_html:
            neu["volltext_html"] = trennstriche_aufgeloest(zeile.volltext_html)
        if zeile.volltext_quelle == "eforms":
            namen: tuple[str, ...] = BESCHREIBUNGEN
        else:  # PDF: nur der Leistungstext stammt aus demselben Text
            namen = ("leistungstext",) if zeile.leistungstext_quelle == "pdf" else ()
        for name in namen:
            if wert := getattr(zeile, name):
                neu[name] = trennstriche_aufgeloest(wert).strip()
    elif zeile.volltext:
        neu["volltext"] = ohne_unsichtbare(zeile.volltext).strip()
    return {name: wert for name, wert in neu.items() if wert and wert != getattr(zeile, name)}


def _art(zeile: BekanntmachungZeile, neu: dict[str, str]) -> str:
    if not neu:
        return "unverändert"
    if any(wert.count("-") > (getattr(zeile, name) or "").count("-") for name, wert in neu.items()):
        return "bindestrich"
    return "silbe" if any(ZEICHEN[0] in (getattr(zeile, name) or "") for name in neu) else "breite"


def _stelle(alt: str, neu: str, breite: int = 40) -> str:
    """Erste abweichende Stelle (alt → neu), Zeichen sichtbar (repr)."""
    i = next((k for k, (a, b) in enumerate(zip(alt, neu)) if a != b), min(len(alt), len(neu)))
    return f"{alt[max(0, i - breite):i + breite]!r} → {neu[max(0, i - breite):i + breite]!r}"


def bestand_bereinigen(
    sitzung: Session, *, schreiben: bool = False, kennung: str | None = None, beispiele: int = 3, melden: Callable[[str], None] = print
) -> Counter[str]:
    """Wendet ``neue_werte`` auf alle Zeilen mit einem der ``ZEICHEN`` an (ohne ``schreiben`` nur zählen und Beispiele zeigen).
    Liefert die Zahl der Zeilen je „Quelle, Volltext-Herkunft, Art“ (Art: ``bindestrich``, wenn dabei mindestens ein „-“ entsteht,
    ``silbe``, wenn weiche Trennstriche nur wegfallen, ``breite`` nur Zeichen ohne Breite, ``unverändert``)."""
    from ausschreibungen.categories.katalog import standard_katalog
    from ausschreibungen.categories.lauf import zeile_zuordnen

    B = BekanntmachungZeile
    abfrage = select(B.id).where(or_(*[getattr(B, spalte).contains(z) for spalte in SPALTEN for z in ZEICHEN]))
    if kennung:
        abfrage = abfrage.where(B.quelle == kennung)
    ids = sorted(sitzung.scalars(abfrage))
    melden(f"{len(ids)} Zeilen mit weichen Trennstrichen oder Zeichen ohne Breite")
    katalog = standard_katalog() if schreiben else None
    zahlen: Counter[str] = Counter()
    for start in range(0, len(ids), 500):
        for zeile in sitzung.scalars(select(B).where(B.id.in_(ids[start : start + 500]))):
            neu = neue_werte(zeile)
            art = _art(zeile, neu)
            schluessel = f"{zeile.quelle}\t{zeile.volltext_quelle or '-'}\t{art}"
            zahlen[schluessel] += 1
            if not neu:
                continue
            if zahlen[schluessel] <= beispiele:
                spalte = next(iter(neu))
                melden(f"  {zeile.quelle} {zeile.quell_id} v{zeile.version} [{art}, {', '.join(neu)}] {_stelle(getattr(zeile, spalte), neu[spalte])}")
            if schreiben:
                for name, wert in neu.items():
                    setattr(zeile, name, wert)
                zeile_zuordnen(katalog, zeile)
        if schreiben:
            sitzung.commit()
    return zahlen
