"""EU-Ausschreibungen anderer Plattformen, deren eForms-Fassung fehlt, bei TED suchen (Nutzer 22.12.2026: „Alte bei TED suchen“).

Nationale Plattformen zeigen Ausschreibungen oft monatelang an; ihre EU-Fassung erschien dann vor dem doe-Bestand
(``crawler/ted.ERSTER_TAG``) und fehlt bei uns. Messung 22.12.2026: 1.714 EU-Ausschreibungen mit Frist, deren Gruppe keine
eForms-Fassung hat, meist evergabe und service.bund; Stichprobe 80: 39 eindeutig zugeordnet (Durchsicht: alle richtig), 11
mehrdeutig (Lose), 30 ohne Treffer (oft Markterkundungen, die TED nicht führt).

Ablauf (``abgleichen``, Server):

1. Kandidaten: Ausschreibungen anderer Quellen mit ``eu`` und Angebotsfrist, in deren Gruppe keine eForms-Fassung liegt.
2. Wer schon eine TED-Nummer trägt (von der eigenen Seite), braucht keine Suche. Die anderen: TED-Suche je Frist-Tag
   (``deadline-receipt-tender-date-lot``) über alle Beschaffer in Deutschland; zugeordnet wird bei gleichem Tag, einem
   gemeinsamen kennzeichnenden Wort im Namen des Auftraggebers und dem Gegenstand des Titels im TED-Titel (oder umgekehrt,
   ``TITEL_ANTEIL``). Passen mehrere eForms-Kennungen, bleibt der Eintrag offen.
3. Mit ``schreiben``: die TED-Nummer an die Zeile (wie ``ted_nummern.py``, bleibt beim erneuten Import erhalten), die eForms-Datei
   nach ``raw/incoming/ted/<Erscheinungstag>/`` und Import wie im Nachtlauf. Was der Bestand schon kennt, wird nicht geladen.
   Die Gruppe entsteht über den Schlüssel der TED-Nummer (``gruppen._grundschluessel``); danach ``gruppen neu``.
"""

from __future__ import annotations

import re
import time
from collections import Counter, defaultdict
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.orm import Session

from ausschreibungen.crawler import ted
from ausschreibungen.importer.gruppen import ALLGEMEINE_WOERTER, EFORMS_QUELLEN, _GEGENSTAND_ALLGEMEIN, kennwoerter, normalisieren, notice_id
from ausschreibungen.model.tabellen import BekanntmachungZeile

SUCHE_URL = ted.SUCHE_URL
FELDER = ["publication-number", "notice-identifier", "notice-version", "publication-date", "notice-type", "notice-title", "buyer-name"]
SEITENGROESSE = 250
SEITEN_HOECHSTENS = 20
NUMMERN_JE_ABFRAGE = 50
PAUSE = 1.0  # s zwischen Anfragen an TED
BERLIN = ZoneInfo("Europe/Berlin")
# nur Ausschreibungen und ihre Änderungen; Vorinformationen und Vergaben führen keine Angebotsfrist
ARTEN = re.compile(r"^(cn-|corr|subco|qu-sy)")
# TED-Titel: „Deutschland – Bauarbeiten – Sanierung Oberschule …“
_VORSPANN = re.compile(r"^\s*deutschland\s*[–-]\s*[^–]*?\s*[–-]\s*", re.I)
TITEL_ANTEIL = 0.8  # so viele Gegenstandswörter des kürzeren Titels müssen im längeren stehen
ARTEN_DB = ("auftragsbekanntmachung", "berichtigung")

Post = Callable[[str, dict], dict]
Get = Callable[[str], bytes]
Melden = Callable[[str], None]


@dataclass
class Treffer:
    kennung: str  # eForms-Kennung (BT-701)
    nummer: str  # TED-Veröffentlichungsnummer
    version: int
    titel: str
    namen: list[str]
    art: str
    erschienen: date | None


@dataclass
class Zuordnung:
    nummer: str | None
    grund: str
    kandidaten: list[Treffer] = field(default_factory=list)


def ted_titel(titel: str) -> str:
    return _VORSPANN.sub("", titel or "", count=1)


def gegenstand(titel: str | None) -> set[str]:
    """Wörter, die den Gegenstand nennen (ohne Füll- und Ortswörter), auf 6 Zeichen gekürzt."""
    return {w[:6] for w in normalisieren(titel).split()
            if len(w) >= 4 and w not in _GEGENSTAND_ALLGEMEIN and w not in ALLGEMEINE_WOERTER and not w.isdigit()}


def titel_passt(unser: str | None, ted_titel_roh: str) -> bool:
    a, b = gegenstand(unser), gegenstand(ted_titel(ted_titel_roh))
    if not a or not b:
        return False
    kurz, lang = (a, b) if len(a) <= len(b) else (b, a)
    return len(kurz & lang) >= max(1, TITEL_ANTEIL * len(kurz))


def _text(wert) -> str:
    return " ".join(wert) if isinstance(wert, list) else (wert or "")


def _tag(wert: str | None) -> date | None:
    try:
        return date.fromisoformat((wert or "")[:10])
    except ValueError:
        return None


def eintraege(seite: dict, *, alle_arten: bool = False) -> list[Treffer]:
    ergebnis = []
    for n in seite.get("notices") or []:
        art = n.get("notice-type") or ""
        if not alle_arten and not ARTEN.match(art):
            continue
        nummer = ted.ted_nummer(n.get("publication-number"))
        kennung = (n.get("notice-identifier") or "").strip().lower()
        if not nummer or not kennung:
            continue
        titel = n.get("notice-title") or {}
        namen = n.get("buyer-name") or {}
        ergebnis.append(Treffer(
            kennung=kennung, nummer=nummer, version=int(n.get("notice-version") or 1),
            titel=_text(titel.get("deu") or next(iter(titel.values()), "")),
            namen=[x for v in namen.values() for x in (v if isinstance(v, list) else [v])], art=art, erschienen=_tag(n.get("publication-date")),
        ))
    return ergebnis


def fristtag(frist: datetime) -> date:
    return frist.astimezone(BERLIN).date()


def zuordnen(titel: str | None, auftraggeber: str | None, treffer: list[Treffer]) -> Zuordnung:
    woerter = kennwoerter(auftraggeber)
    if not woerter:
        return Zuordnung(None, "Auftraggeber ohne kennzeichnendes Wort")
    passend = [t for t in treffer if woerter & set().union(set(), *(kennwoerter(n) for n in t.namen)) and titel_passt(titel, t.titel)]
    kennungen = {t.kennung for t in passend}
    if not kennungen:
        return Zuordnung(None, "kein Treffer")
    if len(kennungen) > 1:
        return Zuordnung(None, "mehrdeutig", passend)
    neueste = max(passend, key=lambda t: (t.version, t.erschienen or date.min))
    return Zuordnung(neueste.nummer, "eindeutig", passend)


def _abfragen(post: Post, query: str, *, alle_arten: bool = False, pause: float = PAUSE) -> list[Treffer]:
    alle: list[Treffer] = []
    weiter = None
    for _ in range(SEITEN_HOECHSTENS):
        anfrage = {"query": query, "fields": FELDER, "limit": SEITENGROESSE, "scope": "ALL", "paginationMode": "ITERATION"}
        if weiter:
            anfrage["iterationNextToken"] = weiter
        daten = post(SUCHE_URL, anfrage)
        if pause:
            time.sleep(pause)
        if daten.get("timedOut"):
            raise RuntimeError(f"TED-Suche: Zeitüberschreitung ({query})")
        alle += eintraege(daten, alle_arten=alle_arten)
        weiter = daten.get("iterationNextToken")
        if not daten.get("notices") or not weiter:
            break
    return alle


def suchen(post: Post, tag: date, pause: float = PAUSE) -> list[Treffer]:
    """Ausschreibungen mit Beschaffer in Deutschland und Angebotsfrist (eines Loses) an ``tag``."""
    return _abfragen(post, f"buyer-country={ted.LAND} AND deadline-receipt-tender-date-lot={tag:%Y%m%d}", pause=pause)


def nummern_suchen(post: Post, nummern: list[str], pause: float = PAUSE) -> list[Treffer]:
    """Bekanntmachungen zu bekannten TED-Nummern (Kennung und Erscheinungstag für die Ablage)."""
    ergebnis: list[Treffer] = []
    for start in range(0, len(nummern), NUMMERN_JE_ABFRAGE):
        teil = nummern[start : start + NUMMERN_JE_ABFRAGE]
        ergebnis += _abfragen(post, "publication-number IN (" + " ".join(teil) + ")", alle_arten=True, pause=pause)
    return ergebnis


@dataclass
class Kandidat:
    id: int
    quelle: str
    titel: str | None
    auftraggeber_name: str | None
    angebotsfrist: datetime
    ted_nummer: str | None


def kandidaten(sitzung: Session) -> list[Kandidat]:
    B = BekanntmachungZeile
    mit_eforms = select(B.gruppe_id).where(B.quelle.in_(EFORMS_QUELLEN), B.gruppe_id.is_not(None)).distinct()
    zeilen = sitzung.execute(
        select(B.id, B.quelle, B.titel, B.auftraggeber_name, B.angebotsfrist, B.ted_nummer).where(
            B.quelle.not_in(EFORMS_QUELLEN), B.eu.is_(True), B.bekanntmachungsart.in_(ARTEN_DB), B.angebotsfrist.is_not(None),
            B.gruppe_id.is_(None) | B.gruppe_id.not_in(mit_eforms),
        ).order_by(B.id)
    ).all()
    return [Kandidat(*z) for z in zeilen]


def _eforms_bestand(sitzung: Session, kennungen: set[str]) -> dict[str, tuple[set[str], int]]:
    """eForms-Kennung → (TED-Nummern im Bestand, neueste Zeile), soweit der Bestand die Bekanntmachung kennt."""
    B = BekanntmachungZeile
    ergebnis: dict[str, tuple[set[str], int]] = {}
    if not kennungen:
        return ergebnis
    for zeile_id, quell_id, nummer in sitzung.execute(select(B.id, B.quell_id, B.ted_nummer).where(B.quelle.in_(EFORMS_QUELLEN)).order_by(B.version, B.id)):
        k = notice_id(quell_id)
        if k in kennungen:
            nummern = ergebnis.get(k, (set(), 0))[0]
            if nummer:
                nummern.add(nummer)
            ergebnis[k] = (nummern, zeile_id)
    return ergebnis


def _nummer_setzen(sitzung: Session, zeile_id: int, nummer: str) -> None:
    B = BekanntmachungZeile
    felder = sitzung.scalar(select(B.felder).where(B.id == zeile_id))
    sitzung.execute(B.__table__.update().where(B.__table__.c.id == zeile_id).values(ted_nummer=nummer, felder=(felder or {}) | {"ted_nummer": nummer}))


def ablageort(incoming: Path, t: Treffer) -> Path:
    tag = t.erschienen.isoformat() if t.erschienen else f"{date.today().isoformat()}_eingang"
    return incoming / ted.KENNUNG / tag / f"{t.kennung}-{t.version:02d}.xml"


def abgleichen(sitzung: Session, incoming: Path, *, schreiben: bool, post: Post, get: Get, melden: Melden = print, pause: float = PAUSE,
               grenze: int | None = None) -> Counter:
    """Sucht, ordnet zu und legt mit ``schreiben`` die eForms-Dateien ab (ohne Commit, ohne Import). Liefert Zählungen."""
    z: Counter = Counter()
    alle = kandidaten(sitzung)
    if grenze is not None:
        alle = alle[:grenze]
    z["Kandidaten"] = len(alle)
    ziel: dict[int, Treffer] = {}
    direkt = [k for k in alle if k.ted_nummer]
    if direkt:
        je_nummer = {t.nummer: t for t in nummern_suchen(post, sorted({k.ted_nummer for k in direkt}), pause)}
        for k in direkt:
            t = je_nummer.get(ted.ted_nummer(k.ted_nummer) or "")
            z["TED-Nummer der Seite" if t else "TED-Nummer der Seite unbekannt"] += 1
            if t:
                ziel[k.id] = t
    je_tag: dict[date, list[Kandidat]] = defaultdict(list)
    for k in alle:
        if not k.ted_nummer:
            je_tag[fristtag(k.angebotsfrist)].append(k)
    for i, (tag, liste) in enumerate(sorted(je_tag.items()), 1):
        try:
            treffer = suchen(post, tag, pause)
        except Exception as fehler:  # noqa: BLE001 - ein Tag hält die anderen nicht auf
            melden(f"{tag}: Suche fehlgeschlagen ({type(fehler).__name__}: {fehler})")
            z["Suche fehlgeschlagen"] += len(liste)
            continue
        for k in liste:
            e = zuordnen(k.titel, k.auftraggeber_name, treffer)
            z[e.grund] += 1
            if e.nummer:
                ziel[k.id] = next(t for t in e.kandidaten if t.nummer == e.nummer)
                melden(f"ZUORDNUNG {k.id} {k.quelle}: {(k.titel or '')[:70]} → {e.nummer} {ted_titel(ziel[k.id].titel)[:70]}")
        if i % 25 == 0:
            melden(f"{i} von {len(je_tag)} Frist-Tagen gesucht, {len(ziel)} zugeordnet")
    treffer_je_nummer = {t.nummer: t for t in ziel.values()}
    im_bestand = _eforms_bestand(sitzung, {t.kennung for t in treffer_je_nummer.values()})
    nummer_fuer: dict[str, str] = {}  # TED-Nummer des Treffers → Nummer, die die Zeile bekommt
    nachtragen: dict[int, str] = {}  # eForms-Zeile ohne Nummer → Nummer
    laden = []
    for nummer, t in treffer_je_nummer.items():
        nummern, zeile_id = im_bestand.get(t.kennung, (set(), 0))
        if nummer in nummern or not zeile_id:
            nummer_fuer[nummer] = nummer
        elif nummern:
            nummer_fuer[nummer] = max(nummern)  # eine andere Fassung derselben Bekanntmachung
        else:
            nummer_fuer[nummer] = nachtragen[zeile_id] = nummer
        if not zeile_id:
            laden.append(t)
    z["TED-Meldungen zugeordnet"] = len(treffer_je_nummer)
    z["schon im Bestand"] = len(treffer_je_nummer) - len(laden)
    z["zu laden"] = len(laden)
    if not schreiben:
        return z
    for zeile_id, nummer in nachtragen.items():
        _nummer_setzen(sitzung, zeile_id, nummer)
        z["TED-Nummer an eForms-Zeile"] += 1
    B = BekanntmachungZeile
    for zeile_id, t in ziel.items():
        if sitzung.scalar(select(B.ted_nummer).where(B.id == zeile_id)) is None:
            _nummer_setzen(sitzung, zeile_id, nummer_fuer[t.nummer])
            z["TED-Nummer eingetragen"] += 1
    for t in laden:
        pfad = ablageort(incoming, t)
        if pfad.exists():
            continue
        try:
            inhalt = get(ted.xml_url(t.nummer))
        except Exception as fehler:  # noqa: BLE001
            melden(f"{t.nummer}: nicht geladen ({type(fehler).__name__}: {fehler})")
            z["Laden fehlgeschlagen"] += 1
            continue
        pfad.parent.mkdir(parents=True, exist_ok=True)
        teil = pfad.with_name(pfad.name + ".part")
        teil.write_bytes(inhalt)
        teil.rename(pfad)
        z["geladen"] += 1
        if pause:
            time.sleep(pause)
    return z


def _http() -> tuple[Post, Get]:
    import httpx

    from ausschreibungen.model import eforms

    client = httpx.Client(timeout=90, headers={"User-Agent": "ausschreibungen-ted-abgleich"}, follow_redirects=True)

    def post(url: str, anfrage: dict) -> dict:
        for versuch in range(4):
            antwort = client.post(url, json=anfrage, headers={"Accept": "application/json"})
            if antwort.status_code == 200:
                return antwort.json()
            time.sleep(10 * (versuch + 1))
        raise RuntimeError(f"TED-Suche: HTTP {antwort.status_code} {antwort.text[:200]}")

    def get(url: str) -> bytes:
        for versuch in range(3):
            antwort = client.get(url, headers={"Accept": "application/xml"})
            if antwort.status_code == 200 and eforms.ist_eforms(antwort.content):
                return antwort.content
            time.sleep(10 * (versuch + 1))
        raise RuntimeError(f"HTTP {antwort.status_code}, keine eForms-Datei")

    return post, get


def bestand(url: str, daten: str | Path | None, *, schreiben: bool, melden: Melden = print, grenze: int | None = None) -> Counter:
    """Befehl ``ted-abgleich``: suchen, mit ``schreiben`` Nummern speichern, Dateien ablegen und importieren."""
    from ausschreibungen.crawler.ablage import datenverzeichnis
    from ausschreibungen.importer.pipeline import importieren, zusammenfassung
    from ausschreibungen.model import db

    post, get = _http()
    incoming = datenverzeichnis(daten) / "raw" / "incoming"
    engine = db.engine_fuer(url)
    try:
        with Session(engine) as sitzung:
            z = abgleichen(sitzung, incoming, schreiben=schreiben, post=post, get=get, melden=melden, grenze=grenze)
            if schreiben:
                sitzung.commit()
    finally:
        engine.dispose()
    if schreiben and z["geladen"]:
        ergebnis = importieren(url, daten, ted.KENNUNG, melden=melden)
        melden(zusammenfassung(ergebnis))
        z["Import " + ergebnis.status] += 1
    return z
