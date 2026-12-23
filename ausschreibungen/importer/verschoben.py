"""Verschobene Dateien: dieselbe PDF unter neuer Adresse derselben Quelle fortführen (Untersuchung 22.12.2026).

Die Landeshauptstadt Kiel hat ihre Seite „Städtische Beschaffungen“ um den 17.12.2026 umgebaut: Die vergebenen Aufträge standen
vorher in Ordnern je Amt (``…/vergebene_auftraege/vergebene_auftraege_nach_vob_tiefbauamt/66.4.658.26-….pdf``), jetzt in zwei
Ordnern nach Leistungsart (``…/vergebene_auftraege/vergebene_auftraege_bauleistungen/66.4.658.26-….pdf``); die alten Adressen
liefern 404 (Abruf 22.12.2026). Die Quell-ID der Kiel-Einträge ist die Adresse, also stand jede verschobene PDF zweimal in der
Quelle ``kiel-beschaffung``: 174 Paare mit gleichem Dateinamen, gleichem Titel und gleichem Auftragnehmer (Eingang 18.11. bzw.
27.11. und 17.12.), beide ohne Gruppe, weil Kiel-Vergaben weder Frist noch Veröffentlichungsdatum nennen und zwei Zeilen
derselben Quelle mit verschiedener Quell-ID ohnehin nie in eine Gruppe kommen.

Wie bei service.bund (``service_bund_alt.py``) wird die alte Zeile zur ersten Version der neuen Adresse: Sie bekommt deren
Quell-ID, die neue Zeile wird die nächste Version. Nichts wird gelöscht; jede Zeile behält Felder, Rohdatei, Eingang und
``quell_url``. Die Suche zeigt nur die neueste Version.

Ein Paar gilt nur, wenn in der Quelle (``QUELLEN``) genau zwei Quell-IDs denselben Dateinamen (ohne Groß-/Kleinschreibung),
dieselbe Art und denselben Titel haben und die eine früher eingegangen ist als die andere. Drei und mehr bleiben getrennt.

* ``bestand``: Befehl ``ausschreibungen verschobene-dateien`` (``--probe`` bzw. ``--schreiben``).
* ``beim_import``: Eine neue Adresse, deren Datei unter genau einer älteren Adresse steht, wird deren nächste Version.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import datetime, timezone

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ausschreibungen.importer.service_bund_alt import titel_schluessel, umschreiben
from ausschreibungen.model.schema import Bekanntmachung
from ausschreibungen.model.tabellen import BekanntmachungZeile

# Quellen, deren Quell-ID die Adresse einer Datei ist und deren Ordner sich ändern können
QUELLEN = frozenset({"kiel-beschaffung"})


def dateiname(quell_id: str) -> str:
    """Letztes Stück der Adresse ohne Abfrage, klein geschrieben (``…/66.2.051.26-ex-post-Bekanntmachung.pdf``)."""
    return quell_id.split("?", 1)[0].rstrip("/").rsplit("/", 1)[-1].lower()


def _utc(wert: datetime) -> datetime:
    return wert if wert.tzinfo else wert.replace(tzinfo=timezone.utc)  # SQLite (Tests) liefert ohne Zeitzone


@dataclass
class Paar:
    quelle: str
    alt: str
    neu: str
    titel: str


@dataclass
class Eintrag:
    quelle: str
    quell_id: str
    art: str
    titel: str
    eingang: datetime | None  # frühester Eingang aller Versionen


def _eintraege(zeilen: Iterable[BekanntmachungZeile]) -> list[Eintrag]:
    je: dict[tuple[str, str], Eintrag] = {}
    for z in sorted(zeilen, key=lambda z: -z.version):  # Art und Titel der neuesten Version
        e = je.setdefault((z.quelle, z.quell_id), Eintrag(z.quelle, z.quell_id, z.bekanntmachungsart, z.titel, None))
        if (t := z.eingang_am or z.abgerufen_am) is not None and (e.eingang is None or _utc(t) < e.eingang):
            e.eingang = _utc(t)
    return list(je.values())


def paare_finden(eintraege: Iterable[Eintrag], zahlen: dict[str, int] | None = None) -> list[Paar]:
    """Paare (ältere, neuere Quell-ID) mit gleichem Dateinamen, gleicher Art und gleichem Titel, genau zwei je Schlüssel."""
    zahlen = zahlen if zahlen is not None else {}
    je: dict[tuple, list[Eintrag]] = defaultdict(list)
    for e in eintraege:
        if (name := dateiname(e.quell_id)) and (titel := titel_schluessel(e.titel)):
            je[(e.quelle, name, e.art, titel)].append(e)
    paare: list[Paar] = []
    for liste in je.values():
        if len(liste) < 2:
            continue
        if len(liste) > 2:
            zahlen["mehrdeutig"] = zahlen.get("mehrdeutig", 0) + 1
            continue
        a, b = sorted(liste, key=lambda e: (e.eingang is None, e.eingang or datetime.min.replace(tzinfo=timezone.utc)))
        if a.eingang is None or b.eingang is None or a.eingang == b.eingang:
            zahlen["gleichzeitig"] = zahlen.get("gleichzeitig", 0) + 1
            continue
        paare.append(Paar(a.quelle, a.quell_id, b.quell_id, b.titel))
    zahlen["paare"] = len(paare)
    return paare


def bestand(sitzung: Session, *, schreiben: bool = False, melden: Callable[[str], None] = print) -> tuple[list[Paar], dict[str, int]]:
    """Alle Paare in den Quellen ``QUELLEN``; mit ``schreiben`` die ältere Zeile auf die neuere Quell-ID umschreiben."""
    B = BekanntmachungZeile
    zahlen: dict[str, int] = {}
    paare: list[Paar] = []
    for quelle in sorted(QUELLEN):
        zeilen = list(sitzung.scalars(select(B).where(B.quelle == quelle)))
        eintraege = _eintraege(zeilen)
        melden(f"{quelle}: {len(zeilen)} Zeilen, {len(eintraege)} Quell-IDs")
        paare += paare_finden(eintraege, zahlen)
    zahlen["paare"] = len(paare)
    if schreiben:
        for p in paare:
            zahlen["umgeschrieben"] = zahlen.get("umgeschrieben", 0) + umschreiben(sitzung, p.alt, p.neu, p.quelle)
        sitzung.commit()
    return paare, zahlen


def beim_import(sitzung: Session, modell: Bekanntmachung) -> str | None:
    """Neue Quell-ID einer Quelle aus ``QUELLEN``, deren Datei (Name, Art, Titel) unter genau einer anderen Quell-ID steht: die
    ältere Zeile wird auf die neue umgeschrieben, der Import ordnet die Seite danach als nächste Version ein. Liefert die alte
    Quell-ID oder None."""
    if modell.quelle not in QUELLEN:
        return None
    B = BekanntmachungZeile
    if sitzung.scalar(select(B.id).where(B.quelle == modell.quelle, B.quell_id == modell.quell_id).limit(1)) is not None:
        return None
    name = dateiname(modell.quell_id)
    titel = titel_schluessel(modell.titel)
    if not name or not titel:
        return None
    # Vorauswahl über das Ende der Adresse, verglichen wird normalisiert
    kandidaten = list(sitzung.scalars(select(B).where(B.quelle == modell.quelle, B.bekanntmachungsart == modell.bekanntmachungsart,
                                                      func.lower(B.quell_id).like("%/" + name.replace("%", "").replace("_", "\\_"), escape="\\"))))
    alte = {e.quell_id for e in _eintraege(kandidaten) if dateiname(e.quell_id) == name and titel_schluessel(e.titel) == titel}
    if len(alte) != 1:
        return None
    alt = alte.pop()
    umschreiben(sitzung, alt, modell.quell_id, modell.quelle)
    return alt
