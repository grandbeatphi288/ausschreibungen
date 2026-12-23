"""Suche über die Bekanntmachungen (Phase 10, GOAL.md Abschnitt 10).

Eine ``Suchanfrage`` (Freitext und Filter) wird zu einer SQL-Abfrage über die jeweils neueste
Version je (quelle, quell_id).

Freitext unter PostgreSQL: eine ``tsquery`` über die berechnete Spalte ``suchvektor`` (Migration
0006, deutsches Wörterbuch, Gewichte Titel > Leistungstext > Auftraggeber/Ort > Volltext). Jedes
Wort zählt als Präfix (``kopier`` findet „Kopierpapier“), alle Wörter müssen vorkommen; ``oder``
trennt Alternativen, ``-wort`` schließt aus. Füllwörter wie „von“, „in“ entfernt das Wörterbuch.
Mit ``unscharf`` zählen zusätzlich Titel, die den Suchwörtern per Trigramm ähneln (pg_trgm,
Tippfehler). Reihenfolge nach Relevanz (``ts_rank_cd``), Frist oder Veröffentlichung.

Unter SQLite (Tests) dieselbe Logik mit ``LIKE`` über Titel, Leistungstext, Beschreibung,
Auftraggeber, Ort und Volltext, ohne Relevanz.

Umkreis (25.11.2026): mit ``umkreis`` (km) ist ``ort`` der Mittelpunkt, eine PLZ oder ein Ortsname aus
dem Ortsverzeichnis (``ausschreibungen.geo``). Gefiltert wird über ``breite``/``laenge`` (Revision
0009): zuerst das Rechteck um den Mittelpunkt (Index), dann der Abstand in der ebenen Näherung
(bis 200 km unter 1 % Fehler, in beiden Datenbanken ohne Winkelfunktionen). Die angezeigte Entfernung
rechnet Haversine. Bekanntmachungen ohne auflösbaren Ort fehlen in der Umkreissuche.

EU-Filter (28.11.2026): ``eu`` = ``ohne`` blendet EU-weite Ausschreibungen aus, ``nur`` zeigt nur sie.
Als EU gilt eine Zeile mit ``eu_status = true`` (aus Quelle, TED-Nummer, Vergabeordnung, Verfahrensart oder Text
abgeleitet, ``model/eu_status.py``). Maßgeblich ist die Gruppe: ist eine Bekanntmachung der Gruppe
EU, gilt das für alle (sonst käme beim Ausblenden die Plattform-Dublette einer EU-Ausschreibung durch).
Bekanntmachungen ohne erkennbaren Status bleiben beim Ausblenden sichtbar.

Nummer (03.12.2026): jede Bekanntmachung zeigt ihre Nummer (``id`` der Zeile, „Nr. 58518“). ``direkt`` findet zum
Suchtext die Bekanntmachung mit dieser Nummer oder dieser Kennung der Quelle (``quell_id``), jeweils in der neuesten
Version; eine neue Version bekommt eine neue Nummer, die alte führt weiter auf die neueste.

Vergabeunterlagen (09.12.2026): Auftragsbekanntmachungen und Berichtigungen tragen ihren Abholstand
(``unterlagen/abholstand.py``): Adresse der Unterlagen, geladen oder warum nicht, und wann.
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass, field, replace
from datetime import date, datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo

import sqlalchemy as sa
from sqlalchemy import Select, and_, case, exists, func, literal_column, not_, or_, select
from sqlalchemy.dialects import postgresql
from sqlalchemy.orm import Session, aliased

from ausschreibungen import geo
from ausschreibungen.categories.katalog import Katalog
from ausschreibungen.model.eu_status import EU_VERGABEORDNUNGEN
from ausschreibungen.model.tabellen import BekanntmachungZeile as B
from ausschreibungen.unterlagen import abholstand
from ausschreibungen.unterlagen.abholstand import Abholstand

BERLIN = ZoneInfo("Europe/Berlin")
EU_FILTER = ("ohne", "nur")
EU_ORDNUNGEN = tuple(sorted(EU_VERGABEORDNUNGEN))
SEITENGROESSE = 50
SORTIERUNGEN = ("relevanz", "frist", "veroeffentlicht", "entfernung")
UMKREISE = (5, 10, 25, 50, 100, 200)
WORT = re.compile(r"[^\W_]+")
ODER = frozenset({"oder", "or", "|"})
MARKE_AN, MARKE_AUS = "\x02", "\x03"  # Hervorhebung aus ts_headline, im Template zu <mark>
NUMMER = re.compile(r"^(?:(nr\.?|#)\s*)?(\d{1,9})$", re.IGNORECASE)  # „58518“, „Nr. 58518“, „#58518“


@dataclass
class Suchanfrage:
    q: str = ""
    art: str | None = None
    auftragsart: str | None = None
    bundesland: str | None = None
    land: str | None = None
    kategorie: str | None = None
    frist_ab: date | None = None
    quelle: str | None = None
    ort: str | None = None
    umkreis: int | None = None  # km um ``ort``; None: ``ort`` ist Anfang von Ort oder PLZ des Auftraggebers
    sortierung: str | None = None
    eu: str | None = None  # "ohne": EU-weite ausblenden, "nur": nur EU-weite
    aufhebung: str | None = None  # "ohne": aufgehobene Verfahren ausblenden (teilweise aufgehobene bleiben), "nur": nur aufgehobene
    unscharf: bool = False
    seite: int = 1
    locker: bool = False  # ein Wort genügt (Rückfall, wenn mit allen Wörtern nichts gefunden wird)

    @property
    def im_umkreis(self) -> bool:
        return bool(self.umkreis and self.ort)

    @property
    def wirksame_sortierung(self) -> str:
        ungueltig = (self.sortierung == "relevanz" and not self.begriffe()) or (self.sortierung == "entfernung" and not self.im_umkreis)
        if self.sortierung in SORTIERUNGEN and not ungueltig:
            return self.sortierung
        if self.begriffe():
            return "relevanz"
        return "entfernung" if self.im_umkreis else "veroeffentlicht"

    def begriffe(self) -> list[list[tuple[str, bool]]]:
        """Freitext als Alternativen (``oder``), jede eine Liste (wort, ausgeschlossen)."""
        gruppen: list[list[tuple[str, bool]]] = [[]]
        for roh in self.q.split():
            if roh.lower() in ODER:
                gruppen.append([])
                continue
            ausschluss = roh.startswith("-") and len(roh) > 1
            for wort in WORT.findall(roh.lstrip("-")):
                if len(wort) >= 2:
                    gruppen[-1].append((wort.lower(), ausschluss))
        gruppen = [g for g in gruppen if any(not neg for _, neg in g)]
        if self.locker:
            # jedes Wort eine eigene Alternative, Ausschlüsse gelten weiter
            gruppen = [[(w, False)] + [x for x in g if x[1]] for g in gruppen for w, neg in g if not neg]
        return gruppen

    def lockerbar(self) -> bool:
        """Mehr als ein Suchwort in einer Alternative: der Rückfall „ein Wort genügt“ ändert etwas."""
        return not self.locker and any(sum(not neg for _, neg in g) > 1 for g in self.begriffe())


@dataclass
class Treffer:
    id: int
    quelle: str
    quell_id: str
    version: int
    titel: str
    auftraggeber_name: str
    auftraggeber_ort: str | None
    bekanntmachungsart: str
    auftragsart: str
    kategorien: list[str]
    angebotsfrist: datetime | None
    teilnahmefrist: datetime | None
    veroeffentlicht_am: datetime | None
    eingang_am: datetime | None
    bundesland: str | None
    gruppe_id: int | None
    auszug: str = ""
    auch_bei: list[str] = field(default_factory=list)
    entfernung_km: float | None = None  # nur in der Umkreissuche
    ort_herkunft: str | None = None
    eu: bool = False  # EU-weite Ausschreibung (Zeile oder Gruppe)
    aufhebung: str | None = None  # ohne Zuschlag beendet: „ganz“ oder „teilweise“ (model/aufhebung.py)
    quell_url: str | None = None
    vergabeunterlagen_url: str | None = None
    unterlagen: Abholstand | None = None  # nur Auftragsbekanntmachungen und Berichtigungen (unterlagen/abholstand.py)

    @property
    def frist_vor_eingang(self) -> bool:
        """Ohne Veröffentlichungsdatum und mit Angebotsfrist schon vor dem Eingang bei uns (mehr als einen Tag): ein alter Eintrag,
        den wir erst spät gefunden haben (Archiv-Seite), keine neue Ausschreibung (``frist_vor_eingang``)."""
        return frist_vor_eingang(self.veroeffentlicht_am, self.angebotsfrist, self.eingang_am)


def frist_vor_eingang(veroeffentlicht_am: datetime | None, angebotsfrist: datetime | None, eingang_am: datetime | None) -> bool:
    """Abgleich 22./23.12.2026: 537 Ausschreibungen ohne Veröffentlichungsdatum, deren Frist beim Eingang schon über einen Tag
    vorbei war (meist kommunale Archiv-Seiten). Die Liste zeigt das an, „neueste zuerst“ ordnet sie nach der Frist (``_neueste``)."""
    if veroeffentlicht_am is not None or angebotsfrist is None or eingang_am is None:
        return False
    a, e = (x if x.tzinfo else x.replace(tzinfo=timezone.utc) for x in (angebotsfrist, eingang_am))  # SQLite: ohne Zone = UTC
    return a < e - timedelta(days=1)


@dataclass
class Suchergebnis:
    anfrage: Suchanfrage
    gesamt: int
    treffer: list[Treffer]
    gelockert: bool = False  # mit allen Wörtern nichts gefunden, Treffer mit einem Teil der Wörter
    mitte: geo.Mitte | None = None  # Umkreissuche: aufgelöster Mittelpunkt oder Kandidaten

    @property
    def seiten(self) -> int:
        return max(1, -(-self.gesamt // SEITENGROESSE))


@dataclass
class Direkt:
    """Bekanntmachung, deren Nummer oder Kennung der Quelle der Suchtext ist (neueste Version)."""

    id: int
    titel: str
    quelle: str
    quell_id: str
    aeltere: int | None = None  # gesuchte Nummer, wenn sie zu einer älteren Version gehört


def direkt(sitzung: Session, q: str) -> tuple[list[Direkt], bool]:
    """(Treffer, ausdrücklich als Nummer gesucht). Eine Zahl allein kann auch ein Suchwort sein (Jahr, PLZ, CPV);
    nur „Nr. 58518“ oder „#58518“ ist ausdrücklich eine Nummer."""
    q = q.strip()
    m = NUMMER.match(q)
    ausdruecklich = bool(m and m.group(1))
    nummer = int(m.group(2)) if m else None
    paare: set[tuple[str, str]] = set()
    if nummer is not None:
        paare |= {(r.quelle, r.quell_id) for r in sitzung.execute(select(B.quelle, B.quell_id).where(B.id == nummer))}
    # Kennungen der Quellen enthalten Ziffern; reine Wörter fragen die Datenbank nicht
    if not ausdruecklich and 3 <= len(q) <= 200 and not any(c.isspace() for c in q) and any(c.isdigit() for c in q):
        paare |= {(r.quelle, r.quell_id) for r in sitzung.execute(select(B.quelle, B.quell_id).where(B.quell_id == q).distinct().limit(10))}
    ergebnis = []
    for quelle, quell_id in sorted(paare):
        z = sitzung.execute(
            select(B.id, B.titel).where(B.quelle == quelle, B.quell_id == quell_id).order_by(B.version.desc()).limit(1)
        ).one()
        aeltere = nummer if nummer is not None and quell_id != q and z.id != nummer else None
        ergebnis.append(Direkt(z.id, z.titel, quelle, quell_id, aeltere))
    return ergebnis, ausdruecklich


def tsquery_text(gruppen: list[list[tuple[str, bool]]]) -> str:
    """``to_tsquery``-Eingabe: Präfixe, ``&`` innerhalb, ``|`` zwischen den Alternativen. Die Wörter
    bestehen nur aus Buchstaben und Ziffern, Sonderzeichen der tsquery-Syntax kommen nicht vor."""
    teile = []
    for gruppe in gruppen:
        teile.append("(" + " & ".join(("!" if neg else "") + f"{wort}:*" for wort, neg in gruppe) + ")")
    return " | ".join(teile)


def _neueste_version():
    neuere = aliased(B)
    return not_(exists().where(neuere.quelle == B.quelle, neuere.quell_id == B.quell_id, neuere.version > B.version))


def _kategorie_bedingung(dialekt: str, ids: list[str]):
    if dialekt == "postgresql":
        return B.kategorien.op("?|")(sa.cast(postgresql.array(ids), postgresql.ARRAY(sa.Text)))
    werte = func.json_each(B.kategorien).table_valued("value")
    return exists(select(literal_column("1")).select_from(werte).where(werte.c.value.in_(ids)))


def _sqlite_gesamttext():
    return func.lower(
        func.coalesce(B.titel, "") + " " + func.coalesce(B.leistungstext, "") + " " + func.coalesce(B.kurzbeschreibung, "")
        + " " + func.coalesce(B.langbeschreibung, "") + " " + func.coalesce(B.auftraggeber_name, "") + " "
        + func.coalesce(B.auftraggeber_ort, "") + " " + func.coalesce(B.referenznummer, "") + " " + func.coalesce(B.volltext, "")
    )


def _wort_bedingung(dialekt: str, wort: str):
    if dialekt == "postgresql":
        return literal_column("suchvektor").op("@@")(func.to_tsquery(literal_column("'german'::regconfig"), f"{wort}:*"))
    return _sqlite_gesamttext().contains(wort)


def _seltenheit(sitzung: Session, dialekt: str, gruppen: list[list[tuple[str, bool]]]):
    """Beim Rückfall: Summe der Gewichte log(N / Anzahl mit dem Wort) der enthaltenen Wörter. Seltene,
    aussagekräftige Wörter („kopierpapier“) zählen mehr als häufige („lieferung“, Ortsnamen); Füllwörter
    (vom Wörterbuch entfernt, Anzahl 0) zählen nicht."""
    woerter = list(dict.fromkeys(w for g in gruppen for w, neg in g if not neg))
    n = sitzung.scalar(select(func.count()).select_from(B)) or 1
    teile = []
    for wort in woerter:
        bedingung = _wort_bedingung(dialekt, wort)
        anzahl = sitzung.scalar(select(func.count()).select_from(B).where(bedingung)) or 0
        if anzahl:
            teile.append(sa.case((bedingung, math.log((n + 1) / anzahl)), else_=0.0))
    return sum(teile[1:], teile[0]) if teile else None


def _text_sqlite(gruppen: list[list[tuple[str, bool]]]):
    gesamt = _sqlite_gesamttext()
    alternativen = []
    for gruppe in gruppen:
        teile = [(~gesamt.contains(wort)) if neg else gesamt.contains(wort) for wort, neg in gruppe]
        alternativen.append(and_(*teile))
    return or_(*alternativen)


def _neueste():
    """Reihenfolge „neueste zuerst“: Veröffentlichung laut Quelle, ohne sie der Eingang bei uns (Revision 0013). War die Angebotsfrist
    beim Eingang schon vorbei, zählt die Frist statt des Eingangs: Archiv-Seiten kommunaler Stellen kamen sonst als neu nach oben
    (Abgleich 22./23.12.2026: 537 Ausschreibungen ohne Veröffentlichungsdatum mit Frist vor dem Eingang, z. B. Amt Anklam-Land,
    88 Einträge vom 03.12.2026 mit Fristen 2021–2025). Das ist nur die Reihenfolge; ``veroeffentlicht_am`` bleibt leer."""
    eingang = case((and_(B.veroeffentlicht_am.is_(None), B.angebotsfrist < B.eingang_am), B.angebotsfrist), else_=B.eingang_am)
    return func.coalesce(B.veroeffentlicht_am, eingang, B.abgerufen_am).desc()


def _frist():
    return func.coalesce(B.angebotsfrist, B.teilnahmefrist)


def eu_zeile(t=B):
    """Die Zeile selbst ist EU-weit: ``eu_status`` (model/eu_status.py), ``eu``, TED-Nummer oder Vergabeordnung.
    Die Vergabeordnung zählt nicht gegen einen nationalen ``eu_status`` (Formblatt 121 mit „VOB/A EU“ in der Liste).
    Nie NULL (``coalesce``): sonst fielen Zeilen ohne Vergabeordnung auch bei ``not_`` heraus."""
    ordnung = func.coalesce(t.vergabeordnung, "").in_(EU_ORDNUNGEN)
    return or_(t.eu_status.is_(True), t.eu.is_(True), and_(t.eu.is_(None), t.eu_status.is_not(False), or_(t.ted_nummer.is_not(None), ordnung)))


def _eu_bedingung():
    """Die Zeile oder eine andere Bekanntmachung ihrer Gruppe ist EU-weit."""
    andere = aliased(B)
    return or_(eu_zeile(B), exists().where(andere.gruppe_id == B.gruppe_id, eu_zeile(andere)))


def unterkategorien(katalog: Katalog, kategorie: str) -> list[str]:
    """Die Kategorie selbst und, bei einer Oberkategorie, alle ihre Unterkategorien."""
    if kategorie not in katalog.kategorien:
        return [kategorie]
    return [kategorie] + [k.id for k in katalog.kategorien.values() if k.eltern == kategorie]


def _abstand_quadrat(mitte: geo.Ort):
    """Quadrat des Abstands in km² (ebene Näherung um den Mittelpunkt)."""
    kx = geo.KM_JE_GRAD * math.cos(math.radians(mitte.breite))
    dx = (B.laenge - mitte.laenge) * kx
    dy = (B.breite - mitte.breite) * geo.KM_JE_GRAD
    return dx * dx + dy * dy


def _umkreis_bedingung(mitte: geo.Ort, km: float):
    db = km / geo.KM_JE_GRAD
    dl = km / (geo.KM_JE_GRAD * math.cos(math.radians(mitte.breite)))
    return and_(
        B.breite.between(mitte.breite - db, mitte.breite + db),
        B.laenge.between(mitte.laenge - dl, mitte.laenge + dl),
        _abstand_quadrat(mitte) <= km * km,
    )


def abfrage(anfrage: Suchanfrage, dialekt: str, katalog: Katalog, mitte: geo.Ort | None = None) -> tuple[Select, object | None]:
    """(Abfrage über die Trefferzeilen ohne Sortierung und Seite, tsquery oder None). Mit ``mitte`` und
    ``anfrage.umkreis`` gilt der Umkreis statt des Ortsanfangs."""
    bedingungen = [_neueste_version()]
    gruppen = anfrage.begriffe()
    tsq = None
    if gruppen:
        if dialekt == "postgresql":
            tsq = func.to_tsquery(literal_column("'german'::regconfig"), tsquery_text(gruppen))
            treffer = literal_column("suchvektor").op("@@")(tsq)
            if anfrage.unscharf:
                woerter = " ".join(w for g in gruppen for w, neg in g if not neg)
                treffer = or_(treffer, sa.literal(woerter).op("<%")(B.titel))
            bedingungen.append(treffer)
        else:
            bedingungen.append(_text_sqlite(gruppen))
    if anfrage.art:
        bedingungen.append(B.bekanntmachungsart == anfrage.art)
    if anfrage.auftragsart:
        bedingungen.append(B.auftragsart == anfrage.auftragsart)
    if anfrage.bundesland:
        bedingungen.append(B.bundesland == anfrage.bundesland)
    if anfrage.land:
        bedingungen.append(B.land == anfrage.land)
    if anfrage.quelle:
        bedingungen.append(B.quelle == anfrage.quelle)
    if anfrage.eu == "ohne":
        bedingungen.append(not_(_eu_bedingung()))
    elif anfrage.eu == "nur":
        bedingungen.append(_eu_bedingung())
    if anfrage.aufhebung == "ohne":
        bedingungen.append(func.coalesce(B.aufhebung, "") != "ganz")
    elif anfrage.aufhebung == "nur":
        bedingungen.append(B.aufhebung.is_not(None))
    if anfrage.kategorie:
        bedingungen.append(_kategorie_bedingung(dialekt, unterkategorien(katalog, anfrage.kategorie)))
    if anfrage.frist_ab:
        ab = datetime.combine(anfrage.frist_ab, time.min, tzinfo=BERLIN)
        bedingungen.append(_frist() >= ab)
    if mitte is not None and anfrage.umkreis:
        bedingungen.append(_umkreis_bedingung(mitte, anfrage.umkreis))
    elif anfrage.ort:
        ort = anfrage.ort.strip().lower()
        bedingungen.append(or_(func.lower(B.auftraggeber_ort).startswith(ort), B.auftraggeber_plz.startswith(ort)))
    return select(B).where(*bedingungen), tsq


def suchen(sitzung: Session, anfrage: Suchanfrage, katalog: Katalog) -> Suchergebnis:
    """Treffer der Anfrage; findet sie mit allen Wörtern nichts, die Treffer mit einem Teil der
    Wörter (``gelockert``, nach Relevanz: mehr Wörter zuerst)."""
    dialekt = sitzung.get_bind().dialect.name
    mitte = geo.mitte_fuer_eingabe(anfrage.ort) if anfrage.im_umkreis else None
    if mitte is not None and mitte.ort is None:
        return Suchergebnis(anfrage=anfrage, gesamt=0, treffer=[], mitte=mitte)
    zentrum = mitte.ort if mitte else None
    grund, tsq = abfrage(anfrage, dialekt, katalog, zentrum)
    grund = _je_gruppe_einmal(grund, dialekt)
    gesamt = sitzung.scalar(select(func.count()).select_from(grund.with_only_columns(B.id).subquery())) or 0
    if gesamt == 0 and anfrage.lockerbar():
        ergebnis = suchen(sitzung, replace(anfrage, locker=True), katalog)
        ergebnis.gelockert = True
        return ergebnis
    sortierung = anfrage.wirksame_sortierung
    seltenheit = _seltenheit(sitzung, dialekt, anfrage.begriffe()) if anfrage.locker and sortierung == "relevanz" else None
    if sortierung == "relevanz" and (tsq is not None or seltenheit is not None):
        reihenfolge = [_neueste(), B.id.desc()]
        if tsq is not None:
            reihenfolge.insert(0, func.ts_rank_cd(literal_column("suchvektor"), tsq).desc())
        if seltenheit is not None:
            reihenfolge.insert(0, seltenheit.desc())
    elif sortierung == "frist":
        reihenfolge = [_frist().asc().nulls_last(), B.id.desc()]
    elif sortierung == "entfernung" and zentrum is not None:
        reihenfolge = [_abstand_quadrat(zentrum).asc(), _neueste(), B.id.desc()]
    else:
        reihenfolge = [_neueste(), B.id.desc()]
    seite = max(1, anfrage.seite)
    spalten = [B.id, B.quelle, B.quell_id, B.version, B.titel, B.auftraggeber_name, B.auftraggeber_ort, B.bekanntmachungsart, B.auftragsart,
               B.kategorien, B.angebotsfrist, B.teilnahmefrist, B.veroeffentlicht_am, B.eingang_am, B.bundesland, B.gruppe_id, B.ort_herkunft,
               B.breite, B.laenge, B.aufhebung, B.quell_url, B.vergabeunterlagen_url]
    text = func.coalesce(B.leistungstext, B.kurzbeschreibung, B.langbeschreibung, "")
    if tsq is not None:
        auszug = func.ts_headline(
            literal_column("'german'::regconfig"), func.left(text, 5000), tsq,
            f"MaxWords=35, MinWords=15, MaxFragments=2, FragmentDelimiter=' … ', StartSel={MARKE_AN}, StopSel={MARKE_AUS}",
        )
    else:
        auszug = func.substr(text, 1, 300)
    zeilen = sitzung.execute(
        grund.with_only_columns(*spalten, auszug.label("auszug")).order_by(*reihenfolge).limit(SEITENGROESSE).offset((seite - 1) * SEITENGROESSE)
    ).all()
    treffer = []
    for z in zeilen:
        t = Treffer(**{k: v for k, v in z._mapping.items() if k not in ("auszug", "breite", "laenge")}, auszug=_auszug(z.auszug))
        t.kategorien = list(t.kategorien or [])
        if zentrum is not None and z.breite is not None:
            t.entfernung_km = geo.entfernung_km(zentrum.breite, zentrum.laenge, z.breite, z.laenge)
        treffer.append(t)
    _auch_bei(sitzung, treffer)
    _eu_marke(sitzung, treffer)
    stand = abholstand.berechnen(sitzung, [abholstand.Zeile(t.id, t.quelle, t.quell_id, t.quell_url, t.vergabeunterlagen_url, t.bekanntmachungsart,
                                                            t.angebotsfrist, t.teilnahmefrist) for t in treffer])
    for t in treffer:
        t.unterlagen = stand.get(t.id)
    return Suchergebnis(anfrage=anfrage, gesamt=gesamt, treffer=treffer, mitte=mitte)


def _je_gruppe_einmal(grund: Select, dialekt: str) -> Select:
    """Dubletten (dieselbe Gruppe, Abschnitt 5) erscheinen einmal: je Gruppe der erste passende
    Datensatz nach Vorrang native Bekanntmachung des Datenservice, dann die Plattformen, zuletzt
    Übernahmen aus service.bund.de (numerische ID, ohne Anschrift und Vergabenummer). Die übrigen
    Quellen zeigt ``auch_bei``."""
    if dialekt == "postgresql":
        numerisch = B.quell_id.op("~", is_comparison=True)("^[0-9]+$")
    else:
        numerisch = B.quell_id.op("NOT GLOB", is_comparison=True)("*[^0-9]*")
    vorrang = sa.case((and_(B.quelle == "doe", not_(numerisch)), 0), (B.quelle != "doe", 1), else_=2)
    rang = func.row_number().over(partition_by=func.coalesce(B.gruppe_id, -B.id), order_by=[vorrang, B.id])
    unter = grund.with_only_columns(B.id.label("vid"), rang.label("rang")).subquery()
    return select(B).where(B.id.in_(select(unter.c.vid).where(unter.c.rang == 1)))


def _auszug(text: str | None) -> str:
    text = " ".join((text or "").split())
    return text if len(text) <= 300 or MARKE_AN in text else text[:300].rsplit(" ", 1)[0] + " …"


def _auch_bei(sitzung: Session, treffer: list[Treffer]) -> None:
    """Andere Quellen derselben Gruppe (Dubletten, Abschnitt 5) je Treffer der Seite."""
    gruppen = {t.gruppe_id for t in treffer if t.gruppe_id}
    if not gruppen:
        return
    andere: dict[int, set[tuple[str, str]]] = {}
    for gid, quelle, quell_id in sitzung.execute(select(B.gruppe_id, B.quelle, B.quell_id).where(B.gruppe_id.in_(gruppen)).distinct()):
        andere.setdefault(gid, set()).add((quelle, quell_id))
    for t in treffer:
        if t.gruppe_id:
            weitere = [(q, i) for q, i in andere.get(t.gruppe_id, ()) if (q, i) != (t.quelle, t.quell_id)]
            t.auch_bei = sorted({q for q, _ in weitere if q != t.quelle}) + (["weitere Bekanntmachung derselben Quelle"] if any(q == t.quelle for q, _ in weitere) else [])


def _eu_marke(sitzung: Session, treffer: list[Treffer]) -> None:
    """EU-Marke je Treffer der Seite: die Zeile oder eine Bekanntmachung ihrer Gruppe ist EU-weit."""
    if not treffer:
        return
    ids = [t.id for t in treffer]
    gruppen = {t.gruppe_id for t in treffer if t.gruppe_id}
    eu_ids = set(sitzung.scalars(select(B.id).where(B.id.in_(ids), eu_zeile(B))))
    eu_gruppen = set(sitzung.scalars(select(B.gruppe_id).where(B.gruppe_id.in_(gruppen), eu_zeile(B)).distinct())) if gruppen else set()
    for t in treffer:
        t.eu = t.id in eu_ids or (t.gruppe_id in eu_gruppen)


def optionen(sitzung: Session) -> dict[str, list[str]]:
    """Werte für die Auswahllisten, die aus dem Bestand kommen."""
    return {
        "quellen": sorted(sitzung.scalars(select(B.quelle).distinct())),
        "laender": sorted(sitzung.scalars(select(B.land).distinct())),
    }
