"""Eingang bei uns und Veröffentlichung laut Quelle im Bestand trennen (Revision 0013, Entscheidung des Nutzers 28.11.2026).

Bis zum 28.11.2026 lag eine Rohdatei ohne Datum der Quelle im Ordner des Abruftags, und dieser Tag kam ins
Veröffentlichungsdatum. Seitdem trägt der Ordner den Zusatz ``_eingang`` (``crawler/ablage.py``). Für den Bestand wird je
Zeile entschieden, ohne etwas abzuleiten oder zu schätzen:

* Datum der Zeile ≠ Ordnertag → es steht in der Rohdatei (``seite``), bleibt;
* Ordnertag ≠ Abruftag → den Tag hat die Liste bzw. der Export der Quelle genannt (``liste``), bleibt;
* Ordnertag = Abruftag, und die Rohdatei nennt selbst ein Datum (Parser ohne Ordnertag) → ``seite``, bleibt;
* Ordnertag = Abruftag, die Rohdatei nennt keins, aber das Protokoll des Crawls liegt vor (``nachweis``; jede Zeile
  „Auftrag <Schlüssel>: <Abschnitt> <Tag>“ nennt den Tag der Liste, wenn es einen gab): mit diesem Tag → ``liste``, ohne
  Tag → ``abruftag``, mit einem anderen Tag → ``offen``;
* sonst: Hat die Stelle (Quelle und Host der Quell-ID) noch nie ein Datum aus der
  Liste geliefert, ist es der Abruftag → ``abruftag``, Veröffentlichungsdatum leer. Liefert sie sonst Daten, kann der Tag
  echt sein (am selben Tag veröffentlicht und abgerufen) → ``offen``: Die Zeile bleibt unverändert und wird nur gezählt.

Umgedeutete Daten (29.11.2026, ``umgedeutete_finden``): Herkunft ``umgedeutet``, Veröffentlichungsdatum leer; der Parser liefert
für diese Einträge keins mehr, auch nicht über den Ordnertag.

``abruftag`` bleibt als Herkunft an der Zeile, damit ein späterer Reparse den alten Ordnertag nicht wieder einträgt.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from pathlib import Path

from sqlalchemy import func, select
from sqlalchemy.orm import Session, aliased

from ausschreibungen.importer import quellen
from ausschreibungen.importer.pipeline import ABRUFTAG, BERLIN, _veroeffentlicht_aus_pfad, quell_id_kuerzen
from ausschreibungen.model.tabellen import BekanntmachungZeile

OFFEN = "offen"
UMGEDEUTET = "umgedeutet"


@dataclass(frozen=True)
class Angabe:
    """Was für die Entscheidung je Zeile nötig ist."""

    id: int
    quelle: str
    quell_id: str
    rohdatei: str
    veroeffentlicht_am: datetime
    abgerufen_am: datetime

    @property
    def ordnertag(self) -> date | None:
        tag = _veroeffentlicht_aus_pfad(Path(self.rohdatei))
        return tag.date() if tag else None

    @property
    def stelle(self) -> tuple[str, str]:
        kopf = self.quell_id.split("/")[0]
        return self.quelle, kopf if "/" in self.quell_id and "." in kopf else ""


@dataclass
class Bericht:
    geprueft: int = 0
    herkunft: dict[int, str] = field(default_factory=dict)  # Zeilen-ID → seite, liste, abruftag, offen
    je_stelle: dict[tuple[str, str], Counter] = field(default_factory=dict)
    fehler: list[str] = field(default_factory=list)  # Rohdatei fehlt oder nicht lesbar: bleibt unverändert

    def zahlen(self) -> Counter:
        return sum(self.je_stelle.values(), Counter())


def _utc(wert: datetime) -> datetime:
    return wert if wert.tzinfo else wert.replace(tzinfo=timezone.utc)


def nachweis_lesen(zeilen: Iterable[str]) -> dict[tuple[str, str], date | None]:
    """(Quelle, Quell-ID) → Tag der Liste (None: ohne Tag) aus Zeilen ``kette<TAB>schlüssel<TAB>tag oder -``; eine Kette
    kann mehrere Plattformen nennen („a+b“). Widersprechen sich zwei Läufe, fällt der Eintrag weg."""
    aus: dict[tuple[str, str], date | None] = {}
    strittig: set[tuple[str, str]] = set()
    for zeile in zeilen:
        kette, schluessel, tag = zeile.rstrip("\n").split("\t")[:3]
        wert = None if tag == "-" else date.fromisoformat(tag)
        for kennung in kette.split("+"):
            k = (kennung, quell_id_kuerzen(schluessel) or "")
            if k in aus and aus[k] != wert:
                strittig.add(k)
            aus[k] = wert
    return {k: v for k, v in aus.items() if k not in strittig}


def entscheiden(angaben: Iterable[Angabe], lesen: Callable[[str], bytes], nachweis: dict[tuple[str, str], date | None] | None = None,
                melden: Callable[[str], None] = lambda _: None) -> Bericht:
    """Herkunft je Zeile (siehe oben); ``lesen(rohdatei)`` liefert die Rohdaten (OSError, wenn sie fehlt)."""
    nachweis = nachweis or {}
    b = Bericht()
    ohne: list[Angabe] = []
    listen: set[tuple[str, str]] = set()

    def merken(a: Angabe, art: str) -> None:
        b.herkunft[a.id] = art
        b.je_stelle.setdefault(a.stelle, Counter())[art] += 1

    for a in angaben:
        b.geprueft += 1
        if b.geprueft % 2000 == 0:
            melden(f"  … {b.geprueft} Zeilen geprüft, {len(ohne)} ohne Datum in der Rohdatei")
        pfad = Path(a.rohdatei)
        ordnertag = _veroeffentlicht_aus_pfad(pfad)
        if ordnertag is None or _utc(a.veroeffentlicht_am) != ordnertag:
            merken(a, "seite")
        elif ordnertag.date() != _utc(a.abgerufen_am).astimezone(BERLIN).date():
            listen.add(a.stelle)
            merken(a, "liste")
        else:
            try:
                modell = quellen.parsen(a.quelle, lesen(a.rohdatei), _utc(a.abgerufen_am), None, pfad.name)
            except Exception as fehler:  # noqa: BLE001 - die Zeile bleibt, wie sie ist
                b.fehler.append(f"{a.rohdatei}: {type(fehler).__name__}: {str(fehler)[:150]}")
                continue
            if modell.veroeffentlicht_am is not None:
                merken(a, "seite")
            else:
                ohne.append(a)
    for a in ohne:
        if (a.quelle, a.quell_id) in nachweis:
            tag = nachweis[(a.quelle, a.quell_id)]
            merken(a, ABRUFTAG if tag is None else "liste" if tag == a.ordnertag else OFFEN)
        else:
            merken(a, OFFEN if a.stelle in listen else ABRUFTAG)
    return b


def angaben_laden(sitzung: Session, kennung: str | None = None) -> list[Angabe]:
    """Zeilen mit Veröffentlichungsdatum und Rohdatei, deren Herkunft noch nicht feststeht."""
    B = BekanntmachungZeile
    # das Datum aus dem Dump: dort steht es mit Zeitzone (SQLite verliert sie in der Spalte)
    abfrage = select(B.id, B.quelle, B.quell_id, B.rohdatei, B.felder["veroeffentlicht_am"].as_string(), B.abgerufen_am).where(
        B.veroeffentlicht_am.is_not(None), B.rohdatei.is_not(None), B.veroeffentlicht_herkunft.is_(None)).order_by(B.id)
    if kennung:
        abfrage = abfrage.where(B.quelle == kennung)
    return [Angabe(i, q, qid, roh, datetime.fromisoformat(d), abruf) for i, q, qid, roh, d, abruf in sitzung.execute(abfrage) if d]


def umgedeutete_finden(sitzung: Session, kennungen: Iterable[str], lesen: Callable[[str], bytes], melden: Callable[[str], None] = lambda _: None) -> Bericht:
    """29.11.2026: Zeilen mit Datum, deren Parser (mit Ordnertag, wie beim Reparse) keins mehr liefert, weil es nur ein umgedeutetes
    war (Dateistand, Dateiname, Auftragsdatum …). Alle übrigen Zeilen bleiben außen vor."""
    b = Bericht()
    B = BekanntmachungZeile
    for kennung in kennungen:
        for zid, qid, roh, abruf in sitzung.execute(select(B.id, B.quell_id, B.rohdatei, B.abgerufen_am).where(
                B.quelle == kennung, B.veroeffentlicht_am.is_not(None), B.rohdatei.is_not(None)).order_by(B.id)).all():
            b.geprueft += 1
            a = Angabe(zid, kennung, qid, roh, _utc(abruf), _utc(abruf))
            try:
                modell = quellen.parsen(kennung, lesen(roh), _utc(abruf), _veroeffentlicht_aus_pfad(Path(roh)), Path(roh).name)
            except Exception as fehler:  # noqa: BLE001 - die Zeile bleibt, wie sie ist
                b.fehler.append(f"{roh}: {type(fehler).__name__}: {str(fehler)[:150]}")
                continue
            if modell.veroeffentlicht_am is None:
                b.herkunft[zid] = UMGEDEUTET
                b.je_stelle.setdefault(a.stelle, Counter())[UMGEDEUTET] += 1
        melden(f"  … {kennung}: {b.geprueft} Zeilen geprüft, {len(b.herkunft)} umgedeutet")
    return b


def eingang_setzen(sitzung: Session, stapel: int = 2000) -> int:
    """``eingang_am`` für Zeilen ohne Eintrag: der früheste Abruf aller Versionen der (quelle, quell_id)."""
    B, andere = BekanntmachungZeile, aliased(BekanntmachungZeile)
    ids = list(sitzung.scalars(select(B.id).where(B.eingang_am.is_(None)).order_by(B.id)))
    t = B.__table__
    frueheste = (select(func.min(func.coalesce(andere.eingang_am, andere.abgerufen_am)))
                 .where(andere.quelle == t.c.quelle, andere.quell_id == t.c.quell_id).correlate(t).scalar_subquery())
    for start in range(0, len(ids), stapel):
        sitzung.execute(t.update().where(t.c.id.in_(ids[start:start + stapel])).values(eingang_am=frueheste))
        sitzung.commit()
    return len(ids)


def schreiben(sitzung: Session, bericht: Bericht, stapel: int = 500) -> int:
    """Herkunft eintragen; bei ``abruftag`` das Veröffentlichungsdatum in Spalte und Dump leeren. ``offen`` bleibt
    unverändert. Liefert die Zahl der geleerten Daten."""
    geleert = 0
    ids = [i for i, art in bericht.herkunft.items() if art != OFFEN]
    for start in range(0, len(ids), stapel):
        for zeile in sitzung.scalars(select(BekanntmachungZeile).where(BekanntmachungZeile.id.in_(ids[start:start + stapel]))):
            art = bericht.herkunft[zeile.id]
            zeile.veroeffentlicht_herkunft = art
            if art in (ABRUFTAG, UMGEDEUTET):
                zeile.veroeffentlicht_am = None
                zeile.felder = {**zeile.felder, "veroeffentlicht_am": None}
                geleert += 1
        sitzung.commit()
        sitzung.expunge_all()
    return geleert
