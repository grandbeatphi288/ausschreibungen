"""Gruppen und Verfahren in der Datenbank pflegen (``gruppen.py`` liefert die Schlüssel).

``zuordnen`` beim Import: Eine Bekanntmachung kommt in die Gruppe (bzw. das Verfahren), die einer
ihrer Schlüssel oder eine frühere Version derselben (quelle, quell_id) schon hat. Berühren die
Schlüssel mehrere Gruppen, werden sie in die älteste (kleinste ID) zusammengelegt.

``neu_aufbauen`` setzt beide Beziehungen für den ganzen Bestand neu (Union-Find im Speicher), etwa
nach einer Änderung der Schlüsselregeln: ``ausschreibungen gruppen neu``.
"""

from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import bindparam, delete, insert, select, update
from sqlalchemy.orm import Session

from ausschreibungen.importer.gruppen import (
    Angaben,
    _eindeutig,
    gruppenschluessel,
    kennwoerter,
    normalisieren,
    titel_kennzeichnend,
    verfahrensschluessel,
)
from ausschreibungen.model.tabellen import (
    BekanntmachungsgruppeZeile,
    BekanntmachungZeile,
    GruppenschluesselZeile,
    VerfahrenZeile,
    VerfahrensschluesselZeile,
)


@dataclass(frozen=True)
class _Art:
    """Gruppe oder Verfahren: Tabellen und Spalte der Bekanntmachung."""

    verbund: type
    schluessel: type
    spalte: str  # Spalte in bekanntmachung
    fk: str  # Spalte in der Schlüsseltabelle

    def regeln(self, angaben: Angaben) -> list[tuple[str, str]]:
        return gruppenschluessel(angaben) if self.verbund is BekanntmachungsgruppeZeile else verfahrensschluessel(angaben)


GRUPPE = _Art(BekanntmachungsgruppeZeile, GruppenschluesselZeile, "gruppe_id", "gruppe_id")
VERFAHREN = _Art(VerfahrenZeile, VerfahrensschluesselZeile, "verfahren_id", "verfahren_id")


def _neuer_verbund(sitzung: Session, art: _Art, schluessel: list[tuple[str, str]], jetzt: datetime) -> int:
    if art.verbund is BekanntmachungsgruppeZeile:
        erster_art, erster = schluessel[0]
        zeile = BekanntmachungsgruppeZeile(schluessel=erster, schluessel_art=erster_art, erstellt_am=jetzt)
    else:
        zeile = VerfahrenZeile(erstellt_am=jetzt)
    sitzung.add(zeile)
    sitzung.flush()
    return zeile.id


def _zusammenlegen(sitzung: Session, art: _Art, ziel: int, andere: set[int]) -> None:
    if not andere:
        return
    spalte = getattr(BekanntmachungZeile, art.spalte)
    sitzung.execute(update(BekanntmachungZeile).where(spalte.in_(andere)).values({art.spalte: ziel}).execution_options(synchronize_session="fetch"))
    fk = getattr(art.schluessel, art.fk)
    sitzung.execute(update(art.schluessel).where(fk.in_(andere)).values({art.fk: ziel}).execution_options(synchronize_session="fetch"))
    sitzung.execute(delete(art.verbund).where(art.verbund.id.in_(andere)).execution_options(synchronize_session="fetch"))


REFERENZ_ARTEN = frozenset({"referenz", "referenz_plz"})


def _mehrdeutig(sitzung: Session, gruppe_id: int, zeile: BekanntmachungZeile, angaben: Angaben) -> bool:
    """Eine Vergabenummer verbindet keine Dubletten, wenn dieselbe Plattform unter ihr schon eine *andere*
    Bekanntmachung mit anderem Titel führt: Einzelaufträge eines Rahmenvertrags („T20-Ost“, bayvebe, 33
    Vergaben) oder Lose als eigene Bekanntmachungen. Eine Plattform veröffentlicht dieselbe Bekanntmachung
    nicht zweimal. Für das Verfahren gilt die Nummer weiter."""
    titel = normalisieren(angaben.titel)
    for andere_titel in sitzung.scalars(
        select(BekanntmachungZeile.titel).where(
            BekanntmachungZeile.gruppe_id == gruppe_id, BekanntmachungZeile.quelle == zeile.quelle, BekanntmachungZeile.quell_id != zeile.quell_id
        )
    ):
        if normalisieren(andere_titel) != titel:
            return True
    return False


PRUEF_ARTEN = frozenset({"titel_frist_lose"})


def vertraeglich(a: Angaben, b_name: str | None) -> bool:
    """Titel + Frist ohne Auftraggeber verbinden nur bei gemeinsamem kennzeichnenden Wort im Namen oder
    kennzeichnendem Titel (``gruppen.titel_kennzeichnend``)."""
    return titel_kennzeichnend(a.titel) or bool(kennwoerter(a.auftraggeber_name) & kennwoerter(b_name))


def _vertraeglich_mit_gruppe(sitzung: Session, gruppe_id: int, angaben: Angaben) -> bool:
    if titel_kennzeichnend(angaben.titel):
        return True
    return any(vertraeglich(angaben, name) for name in sitzung.scalars(
        select(BekanntmachungZeile.auftraggeber_name).where(BekanntmachungZeile.gruppe_id == gruppe_id).distinct()
    ))


def mehrdeutige_referenzen(zeilen: list) -> set[str]:
    """Neuaufbau: Referenzschlüssel, unter denen eine Plattform mehrere Bekanntmachungen mit verschiedenen
    Titeln führt (siehe ``_mehrdeutig``)."""
    titel_je: dict[str, dict[str, dict[str, str]]] = defaultdict(lambda: defaultdict(dict))
    for z in zeilen:
        for a, w in gruppenschluessel(z.angaben):
            if a in REFERENZ_ARTEN:
                titel_je[w][z.quelle][z.quell_id] = normalisieren(z.angaben.titel)
    return {w for w, je_quelle in titel_je.items() if any(len(set(t.values())) > 1 for t in je_quelle.values())}


def _zuordnen(sitzung: Session, art: _Art, zeile: BekanntmachungZeile, angaben: Angaben, jetzt: datetime) -> bool:
    """Setzt die Spalte ``art.spalte`` der Zeile; True, wenn dadurch eine weitere (quelle, quell_id) zum
    Verbund kam, der schon eine andere Bekanntmachung hatte."""
    spalte = getattr(BekanntmachungZeile, art.spalte)
    vorher = getattr(zeile, art.spalte)
    # Versionen derselben Bekanntmachung bleiben zusammen (Berichtigungen mit geänderter Frist oder Titel)
    abfrage = select(spalte).where(BekanntmachungZeile.quelle == zeile.quelle, BekanntmachungZeile.quell_id == zeile.quell_id, spalte.is_not(None))
    if zeile.id is not None:
        abfrage = abfrage.where(BekanntmachungZeile.id != zeile.id)
    kandidaten = set(sitzung.scalars(abfrage))
    schluessel = art.regeln(angaben)
    werte = [w for _, w in schluessel]
    vorhanden: dict[str, int] = {}
    if werte:
        fk = getattr(art.schluessel, art.fk)
        vorhanden = dict(sitzung.execute(select(art.schluessel.schluessel, fk).where(art.schluessel.schluessel.in_(werte))).all())
        if art is GRUPPE:
            mehrdeutig = {w for a, w in schluessel if a in REFERENZ_ARTEN and w in vorhanden and _mehrdeutig(sitzung, vorhanden[w], zeile, angaben)}
            mehrdeutig |= {w for a, w in schluessel if a in PRUEF_ARTEN and w in vorhanden and not _vertraeglich_mit_gruppe(sitzung, vorhanden[w], angaben)}
            schluessel = [(a, w) for a, w in schluessel if w not in mehrdeutig]
            vorhanden = {w: g for w, g in vorhanden.items() if w not in mehrdeutig}
        kandidaten |= set(vorhanden.values())
    if art is VERFAHREN and zeile.gruppe_id is not None:
        # Dubletten gehören zum selben Verfahren
        andere_verfahren = select(spalte).where(BekanntmachungZeile.gruppe_id == zeile.gruppe_id, spalte.is_not(None))
        if zeile.id is not None:
            andere_verfahren = andere_verfahren.where(BekanntmachungZeile.id != zeile.id)
        kandidaten |= set(sitzung.scalars(andere_verfahren))
    if not kandidaten and not schluessel:
        setattr(zeile, art.spalte, None)
        return False
    ziel = min(kandidaten) if kandidaten else _neuer_verbund(sitzung, art, schluessel, jetzt)
    _zusammenlegen(sitzung, art, ziel, kandidaten - {ziel})
    for schluessel_art, wert in schluessel:
        if vorhanden.get(wert) is None:
            sitzung.add(art.schluessel(schluessel=wert, art=schluessel_art, **{art.fk: ziel}))
    andere = sitzung.scalar(
        select(BekanntmachungZeile.id).where(
            spalte == ziel, (BekanntmachungZeile.quelle != zeile.quelle) | (BekanntmachungZeile.quell_id != zeile.quell_id)
        ).limit(1)
    )
    setattr(zeile, art.spalte, ziel)
    sitzung.flush()
    return vorher != ziel and andere is not None


def zuordnen(sitzung: Session, zeile: BekanntmachungZeile, angaben: Angaben, jetzt: datetime) -> bool:
    """Gruppe und Verfahren der Zeile bestimmen; True, wenn eine Dublette verknüpft wurde (Laufprotokoll)."""
    verknuepft = _zuordnen(sitzung, GRUPPE, zeile, angaben, jetzt)
    _zuordnen(sitzung, VERFAHREN, zeile, angaben, jetzt)
    return verknuepft


# --- Neuaufbau ---------------------------------------------------------------------------------


class _UnionFind:
    def __init__(self) -> None:
        self.eltern: dict[int, int] = {}

    def finden(self, x: int) -> int:
        self.eltern.setdefault(x, x)
        wurzel = x
        while self.eltern[wurzel] != wurzel:
            wurzel = self.eltern[wurzel]
        while self.eltern[x] != wurzel:
            self.eltern[x], x = wurzel, self.eltern[x]
        return wurzel

    def vereinen(self, a: int, b: int) -> None:
        ra, rb = self.finden(a), self.finden(b)
        if ra != rb:
            self.eltern[max(ra, rb)] = min(ra, rb)


@dataclass
class Neuaufbau:
    zeilen: int = 0
    gruppen: int = 0
    gruppen_mehrfach: int = 0
    gruppen_quellen: int = 0
    verfahren: int = 0
    verfahren_mehrstufig: int = 0
    stufen: Counter | None = None
    groesste_gruppe: int = 0
    groesstes_verfahren: int = 0
    mehrdeutig: int = 0

    def bericht(self) -> list[str]:
        z = [
            f"{self.zeilen} Zeilen",
            f"Gruppen: {self.gruppen} ({self.gruppen_mehrfach} mit mehreren Bekanntmachungen, {self.gruppen_quellen} über mehrere Quellen, größte {self.groesste_gruppe} Zeilen; {self.mehrdeutig} mehrdeutige Vergabenummern verbinden keine Dubletten)",
            f"Verfahren: {self.verfahren} ({self.verfahren_mehrstufig} über mehrere Stufen, größtes {self.groesstes_verfahren} Zeilen)",
        ]
        if self.stufen:
            z.append("Stufen der mehrstufigen Verfahren: " + ", ".join(f"{k} {v}" for k, v in self.stufen.most_common()))
        return z


def _aufbauen(
    art: _Art, zeilen: list, ohne: frozenset[str] | set[str] = frozenset(), gruppe_von: dict[int, int] | None = None
) -> tuple[dict[int, int], dict[int, list[tuple[str, str]]]]:
    """Union-Find über Zeilen-IDs; liefert Zeile → Wurzel und Wurzel → Schlüssel. ``ohne``: Schlüssel, die
    nicht verbinden (mehrdeutige Referenzen). Schlüssel aus ``PRUEF_ARTEN`` verbinden nur verträgliche
    Auftraggeber (``vertraeglich``); unverträgliche bilden eigene Haufen, der Schlüssel bleibt beim ersten.
    ``gruppe_von`` (Verfahren): Zeilen derselben Dubletten-Gruppe gehören zum selben Verfahren."""
    uf = _UnionFind()
    erste: dict[str, int] = {}
    haufen: dict[str, list[tuple[int, set[str]]]] = {}  # PRUEF-Schlüssel → [(erste Zeile, Kennwörter)]
    je_bekanntmachung: dict[tuple[str, str], int] = {}
    erste_der_gruppe: dict[int, int] = {}
    schluessel_von: dict[int, list[tuple[str, str]]] = {}
    mit_gruppe: set[int] = set()
    for z in zeilen:
        schluessel = []
        uf.vereinen(je_bekanntmachung.setdefault((z.quelle, z.quell_id), z.id), z.id)  # Versionen bleiben zusammen
        for a, wert in art.regeln(z.angaben):
            if wert in ohne:
                continue
            if a not in PRUEF_ARTEN:
                schluessel.append((a, wert))
                uf.vereinen(erste.setdefault(wert, z.id), z.id)
                continue
            liste = haufen.setdefault(wert, [])
            woerter = set(kennwoerter(z.angaben.auftraggeber_name))
            treffer = 0 if liste and titel_kennzeichnend(z.angaben.titel) else next((i for i, (_, w) in enumerate(liste) if w & woerter), None)
            if treffer is None:
                liste.append((z.id, woerter))
                treffer = len(liste) - 1
            else:
                uf.vereinen(liste[treffer][0], z.id)
                liste[treffer][1].update(woerter)
            if treffer == 0:
                schluessel.append((a, wert))
        if gruppe_von is not None and z.id in gruppe_von:
            uf.vereinen(erste_der_gruppe.setdefault(gruppe_von[z.id], z.id), z.id)
            mit_gruppe.add(z.id)
        schluessel_von[z.id] = schluessel
    # Ohne jeden Schlüssel (auch in keiner anderen Version) gibt es keinen Verbund
    wurzeln = {i: uf.finden(i) for i in schluessel_von}
    mit_schluessel = {wurzeln[i] for i, s in schluessel_von.items() if s or i in mit_gruppe}
    wurzel_von = {i: w for i, w in wurzeln.items() if w in mit_schluessel}
    je_wurzel: dict[int, list[tuple[str, str]]] = defaultdict(list)
    for i, w in wurzel_von.items():
        je_wurzel[w] += schluessel_von[i]
    return wurzel_von, je_wurzel


@dataclass
class _Zeile:
    id: int
    quelle: str
    quell_id: str
    art: str
    angaben: Angaben


def neu_aufbauen(sitzung: Session, jetzt: datetime, *, stapel: int = 5000) -> Neuaufbau:
    """Gruppen und Verfahren für alle Zeilen neu bestimmen (in der offenen Sitzung, ohne Commit)."""
    B = BekanntmachungZeile
    zeilen = [
        _Zeile(r.id, r.quelle, r.quell_id, r.bekanntmachungsart, Angaben(
            quelle=r.quelle, quell_id=r.quell_id, bekanntmachungsart=r.bekanntmachungsart, titel=r.titel,
            auftraggeber_name=r.auftraggeber_name, referenznummer=r.referenznummer, angebotsfrist=r.angebotsfrist,
            auftraggeber_plz=r.auftraggeber_plz, verfahrenskennung=r.verfahrenskennung,
            vorgaenger=tuple(r.vorgaenger_bekanntmachungen or ()),
        ))
        for r in sitzung.execute(select(
            B.id, B.quelle, B.quell_id, B.bekanntmachungsart, B.titel, B.auftraggeber_name, B.referenznummer,
            B.angebotsfrist, B.auftraggeber_plz, B.verfahrenskennung, B.vorgaenger_bekanntmachungen,
        ).order_by(B.id))
    ]
    ergebnis = Neuaufbau(zeilen=len(zeilen))
    quelle_von = {z.id: z.quelle for z in zeilen}
    stufe_von = {z.id: z.art for z in zeilen}
    sitzung.execute(update(B).values(gruppe_id=None, verfahren_id=None))
    gruppe_von: dict[int, int] = {}
    for art in (GRUPPE, VERFAHREN):
        sitzung.execute(delete(art.schluessel))
        sitzung.execute(delete(art.verbund))
        ohne = mehrdeutige_referenzen(zeilen) if art is GRUPPE else frozenset()
        if art is GRUPPE:
            ergebnis.mehrdeutig = len(ohne)
        wurzel_von, je_wurzel = _aufbauen(art, zeilen, ohne, None if art is GRUPPE else gruppe_von)
        if art is GRUPPE:
            gruppe_von = dict(wurzel_von)
        neue_id: dict[int, int] = {}
        wurzeln = sorted(je_wurzel)
        for start in range(0, len(wurzeln), stapel):
            teil = wurzeln[start : start + stapel]
            objekte = []
            for wurzel in teil:
                je_wurzel[wurzel] = _eindeutig(je_wurzel[wurzel])
                if art is GRUPPE:
                    erster_art, erster = je_wurzel[wurzel][0]
                    objekte.append(BekanntmachungsgruppeZeile(schluessel=erster, schluessel_art=erster_art, erstellt_am=jetzt))
                else:  # ein Verfahren kann allein über seine Dubletten-Gruppe entstehen
                    objekte.append(VerfahrenZeile(erstellt_am=jetzt))
            sitzung.add_all(objekte)
            sitzung.flush()
            neue_id.update((w, o.id) for w, o in zip(teil, objekte))
        werte = [{"schluessel": w, "art": a, art.fk: neue_id[r]} for r, liste in je_wurzel.items() for a, w in liste]
        for start in range(0, len(werte), stapel):
            sitzung.execute(insert(art.schluessel), werte[start : start + stapel])
        zuweisung = [{"zid": i, "wert": neue_id[w]} for i, w in wurzel_von.items()]
        anweisung = update(B.__table__).where(B.__table__.c.id == bindparam("zid")).values({art.spalte: bindparam("wert")})
        for start in range(0, len(zuweisung), stapel):
            sitzung.execute(anweisung, zuweisung[start : start + stapel])
        mitglieder: dict[int, list[int]] = defaultdict(list)
        for i, w in wurzel_von.items():
            mitglieder[w].append(i)
        if art is GRUPPE:
            ergebnis.gruppen = len(mitglieder)
            ergebnis.gruppen_mehrfach = sum(1 for m in mitglieder.values() if len(m) > 1)
            ergebnis.gruppen_quellen = sum(1 for m in mitglieder.values() if len({quelle_von[i] for i in m}) > 1)
            ergebnis.groesste_gruppe = max((len(m) for m in mitglieder.values()), default=0)
        else:
            ergebnis.verfahren = len(mitglieder)
            stufen = Counter()
            for m in mitglieder.values():
                arten = {_STUFE_KURZ[stufe_von[i]] for i in m}
                if len(arten) > 1:
                    stufen["+".join(s for s in ("PIN", "CN", "CAN") if s in arten)] += 1
            ergebnis.verfahren_mehrstufig = sum(stufen.values())
            ergebnis.stufen = stufen
            ergebnis.groesstes_verfahren = max((len(m) for m in mitglieder.values()), default=0)
    sitzung.expire_all()
    return ergebnis


_STUFE_KURZ = {"vorinformation": "PIN", "auftragsbekanntmachung": "CN", "berichtigung": "CN", "vergabebekanntmachung": "CAN"}
