"""Gruppen und Verfahren in der Datenbank pflegen (``gruppen.py`` liefert die Schlüssel).

``zuordnen`` beim Import: Eine Bekanntmachung kommt in die Gruppe (bzw. das Verfahren), die einer
ihrer Schlüssel oder eine frühere Version derselben (quelle, quell_id) schon hat. Berühren die
Schlüssel mehrere Gruppen, werden sie in die älteste (kleinste ID) zusammengelegt.

``neu_aufbauen`` setzt beide Beziehungen für den ganzen Bestand neu (Union-Find im Speicher), etwa
nach einer Änderung der Schlüsselregeln: ``ausschreibungen gruppen neu``.
"""

from __future__ import annotations

import re
from collections import Counter, defaultdict
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime, timedelta

from sqlalchemy import bindparam, case, delete, func, insert, select, update
from sqlalchemy.orm import Session

from ausschreibungen.importer.gruppen import (
    KURZTITEL_FENSTER,
    LOS_TEXT_ZEICHEN,
    STUFE,
    Angaben,
    _eindeutig,
    _kuerzen,
    auftragnehmer_konflikt,
    auftragnehmer_namen,
    firmenwoerter,
    fristzeit,
    fristzeit_konflikt,
    gruppenschluessel,
    ist_losnummer,
    kennwoerter,
    kurztitel_mehrdeutig,
    kurztitel_schluessel,
    kurztitel_teile,
    los_konflikt,
    lose_mehrdeutig,
    lose_schluessel,
    lose_teile,
    losangaben,
    losbezeichnung,
    merkmale,
    normalisieren,
    titel_kennzeichnend,
    verfahrensschluessel,
    vergabetag_schluessel,
    vergleichstitel,
    vortag_mehrdeutig,
    vortag_schluessel,
    vortag_teile,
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


# verbinden nicht, wenn dieselbe Quelle darunter Bekanntmachungen mit verschiedenen Titeln führt (``_mehrdeutig``);
# „adresse“: das DÖE nennt für mehrere Lose dieselbe Adresse
REFERENZ_ARTEN = frozenset({"referenz", "referenz_plz", "adresse"})
# Reihenfolge, in der die Schlüssel beim Neuaufbau verbinden: was eindeutiger ist, zuerst. Erheblich nur, wenn der
# Schutz gegen vermischte Lose einen späteren Schlüssel sperrt.
RANG = {a: i for i, a in enumerate((
    "adresse", "los_angabe", "los_angabe_tag", "referenz_titel", "referenz", "referenz_plz", "titel_los", "titel_frist", "titel_frist_lose", "titel_fristtag",
    "titel_vtag", "titel_vortag", "kurz_vtag", "kurz_vortag", "lose_vtag", "lose_vortag",
))}


class _Merkmale:
    """Schutz gegen vermischte Lose: Gebiet → Kennung → (Vergabenummern, Titel) aller Zeilen einer Gruppe
    (``gruppen.merkmale``)."""

    def __init__(self) -> None:
        self.je: dict[str, dict[str, tuple[set[str], set[str]]]] = {}

    def aufnehmen(self, angaben: Angaben) -> None:
        for gebiet, kennung, ref, titel in merkmale(angaben):
            refs, titel_menge = self.je.setdefault(gebiet, {}).setdefault(kennung, (set(), set()))
            if ref:
                refs.add(ref)
            if titel:
                titel_menge.add(titel)

    def vereinen(self, andere: "_Merkmale") -> None:
        for gebiet, kennungen in andere.je.items():
            ziel = self.je.setdefault(gebiet, {})
            for kennung, (refs, titel) in kennungen.items():
                r, t = ziel.setdefault(kennung, (set(), set()))
                r |= refs
                t |= titel

    def konflikt(self, andere: "_Merkmale") -> bool:
        """Dasselbe Gebiet führt verschiedene Kennungen mit verschiedener Vergabenummer oder verschiedenem Titel."""
        for gebiet, hier in self.je.items():
            dort = andere.je.get(gebiet)
            if not dort:
                continue
            for k1, (r1, t1) in hier.items():
                for k2, (r2, t2) in dort.items():
                    if k1 in dort or k2 in hier:
                        continue  # dieselbe Bekanntmachung auf beiden Seiten
                    if (r1 and r2 and not r1 & r2) or (t1 and t2 and not any(a in b or b in a for a in t1 for b in t2)):
                        return True
        return False


def _losspalten() -> tuple:
    """Spalten für ``gruppen.losangaben``; Volltext nur bei Vergaben (sonst ungenutzt)."""
    B = BekanntmachungZeile
    return (
        B.cpv_codes, func.substr(B.leistungstext, 1, LOS_TEXT_ZEICHEN).label("leistungstext"),
        case((B.bekanntmachungsart == "vergabebekanntmachung", func.substr(B.volltext, 1, LOS_TEXT_ZEICHEN)), else_=None).label("volltext"),
    )


def _merkmale_der_gruppe(sitzung: Session, gruppe_id: int) -> _Merkmale:
    B = BekanntmachungZeile
    m = _Merkmale()
    for r in sitzung.execute(
        select(
            B.quelle, B.quell_id, B.bekanntmachungsart, B.titel, B.referenznummer, B.angebotsfrist, B.vergabeunterlagen_url, B.verfahrenskennung, *_losspalten()
        ).where(B.gruppe_id == gruppe_id)
    ):
        m.aufnehmen(Angaben(
            quelle=r.quelle, quell_id=r.quell_id, bekanntmachungsart=r.bekanntmachungsart, titel=r.titel, auftraggeber_name=None,
            referenznummer=r.referenznummer, angebotsfrist=r.angebotsfrist, vergabeunterlagen_url=r.vergabeunterlagen_url,
            verfahrenskennung=r.verfahrenskennung, losangaben=losangaben(r.quelle, r.quell_id, r.bekanntmachungsart, r.titel, r.cpv_codes, r.leistungstext, r.volltext),
        ))
    return m


def _eigener_schluessel(angaben: Angaben) -> tuple[str, str]:
    return ("eigen", _kuerzen(f"id:{STUFE[angaben.bekanntmachungsart]}:{angaben.quelle}|{angaben.quell_id}"))


def _ohne_vermischte_lose(
    sitzung: Session, angaben: Angaben, eigene: set[int], schluessel: list[tuple[str, str]], vorhanden: dict[str, int]
) -> list[tuple[str, str]]:
    """Schlüssel ohne die, deren Gruppe ein anderes Los derselben Plattform enthält. ``eigene``: Gruppen früherer
    Versionen. Die eindeutigeren Schlüssel entscheiden zuerst (``RANG``)."""
    gesamt = _Merkmale()
    gesamt.aufnehmen(angaben)
    for g in eigene:
        gesamt.vereinen(_merkmale_der_gruppe(sitzung, g))
    gut, gesperrt = set(eigene), set()
    for art, wert in sorted(schluessel, key=lambda s: RANG[s[0]]):
        g = vorhanden.get(wert)
        if g is None or g in gut or g in gesperrt:
            continue
        m = _merkmale_der_gruppe(sitzung, g)
        if gesamt.konflikt(m):
            gesperrt.add(g)
        else:
            gesamt.vereinen(m)
            gut.add(g)
    return [(a, w) for a, w in schluessel if vorhanden.get(w) not in gesperrt]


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


# Titel + Tag ohne Auftraggeber (``gruppen.lose_teile``, 23.12.2026): immer mit gemeinsamem Kennwort der Auftraggeber
LOSE_ARTEN = frozenset({"lose_vtag", "lose_vortag"})
PRUEF_ARTEN = frozenset({"titel_frist_lose", "los_angabe", "los_angabe_tag"}) | LOSE_ARTEN


def vertraeglich(a: Angaben, b_name: str | None) -> bool:
    """Titel + Frist ohne Auftraggeber verbinden nur bei gemeinsamem kennzeichnenden Wort im Namen oder
    kennzeichnendem Titel (``gruppen.titel_kennzeichnend``)."""
    return titel_kennzeichnend(a.titel) or bool(kennwoerter(a.auftraggeber_name) & kennwoerter(b_name))


def _titel_genuegt(art: str, angaben: Angaben) -> bool:
    """Ohne gemeinsames Wort der Auftraggeber: Titel + Minute (``titel_frist_lose``) oder Titel + Nummer (``los_angabe``);
    nur Tag + CPV (``los_angabe_tag``) verbände Open-House-Verträge verschiedener Krankenkassen."""
    return titel_kennzeichnend(angaben.titel) and art != "los_angabe_tag" and art not in LOSE_ARTEN


def _vertraeglich_mit_gruppe(sitzung: Session, gruppe_id: int, angaben: Angaben, art: str) -> bool:
    if _titel_genuegt(art, angaben):
        return True
    kenn = kennwoerter(angaben.auftraggeber_name)
    return any(kenn & kennwoerter(name) for name in sitzung.scalars(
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


# Gruppenschlüssel, die zwei Lose derselben Plattform nicht verbinden (``gruppen.los_konflikt``); ``titel_los`` enthält die
# Losbezeichnung selbst
LOS_ARTEN = frozenset({
    "adresse", "los_angabe", "los_angabe_tag", "referenz", "referenz_plz", "referenz_titel", "titel_frist", "titel_frist_lose", "titel_fristtag", "titel_vtag",
    "titel_vortag", "kurz_vtag", "kurz_vortag", "lose_vtag", "lose_vortag",
})
# Gruppenschlüssel nach Fristtag: verbinden keine zwei Zeilen mit verschiedener Uhrzeit (``gruppen.fristzeit_konflikt``)
FRISTTAG_ARTEN = frozenset({"titel_fristtag", "los_angabe", "los_angabe_tag", "titel_vtag", "titel_vortag", "kurz_vtag", "kurz_vortag", "lose_vtag", "lose_vortag"})
# Gruppenschlüssel nach Veröffentlichungstag (Vergaben): verbinden keine Gruppen, in denen dieselbe Quelle verschiedene
# Bekanntmachungen führt (Lose am selben Tag unter demselben Titel) oder deren beauftragte Unternehmen kein Wort teilen
KURZTITEL_ARTEN = frozenset({"kurz_vtag", "kurz_vortag"})  # dazu: je Quelle nur einmal (``gruppen.kurztitel_mehrdeutig``)
VTAG_ARTEN = frozenset({"titel_vtag", "titel_vortag"}) | KURZTITEL_ARTEN | LOSE_ARTEN


class _Vergaben:
    """Bekanntmachungen je Quelle und Wörter der beauftragten Unternehmen einer Gruppe (``VTAG_ARTEN``)."""

    def __init__(self) -> None:
        self.je_quelle: dict[str, set[str]] = {}
        self.firmen: set[str] = set()

    def aufnehmen(self, quelle: str, quell_id: str, auftragnehmer: Iterable[str]) -> None:
        self.je_quelle.setdefault(quelle, set()).add(quell_id)
        self.firmen |= firmenwoerter(auftragnehmer)

    def vereinen(self, andere: "_Vergaben") -> None:
        for quelle, ids in andere.je_quelle.items():
            self.je_quelle.setdefault(quelle, set()).update(ids)
        self.firmen |= andere.firmen

    def konflikt(self, andere: "_Vergaben") -> bool:
        if any(ids and not ids & andere.je_quelle[q] for q, ids in self.je_quelle.items() if q in andere.je_quelle):
            return True
        return auftragnehmer_konflikt(self.firmen, andere.firmen)


def mehrdeutige_vergabetage(zeilen: list) -> set[str]:
    """Neuaufbau: Schlüssel ``titel_vtag``, unter denen eine Quelle mehrere Bekanntmachungen führt (Lose am selben Tag unter
    demselben Titel); sie verbinden nichts, auch nicht über andere Quellen."""
    je: dict[str, dict[str, set[str]]] = defaultdict(lambda: defaultdict(set))
    for z in zeilen:
        if wert := vergabetag_schluessel(z.angaben):
            je[wert][z.quelle].add(z.quell_id)
    mehrdeutig = {w for w, je_quelle in je.items() if any(len(ids) > 1 for ids in je_quelle.values())}
    # ``titel_vortag``: eine Quelle führt den Titel um den Bezugstag mehrfach (``gruppen.vortag_mehrdeutig``)
    tage: dict[tuple[str, str], list[tuple]] = defaultdict(list)
    vortag: dict[str, tuple[str, str, object]] = {}
    for z in zeilen:
        if teile := vortag_teile(z.angaben):
            titel, auftraggeber, tag = teile
            tage[(titel, auftraggeber)].append((tag, z.quelle, z.quell_id))
            vortag[vortag_schluessel(z.angaben)] = teile
    return mehrdeutig | {w for w, (titel, auftraggeber, tag) in vortag.items() if vortag_mehrdeutig(tag, tage[(titel, auftraggeber)])}


def mehrdeutige_kurztitel(zeilen: list) -> set[str]:
    """Neuaufbau: Schlüssel aus ``KURZTITEL_ARTEN``, deren Titel eine Quelle um den Tag mehrfach führt."""
    tage: dict[tuple[str, str], list[tuple]] = defaultdict(list)
    je: dict[str, set[tuple[str, str, object]]] = defaultdict(set)
    for z in zeilen:
        if teile := kurztitel_teile(z.angaben):
            titel, auftraggeber, tag = teile
            tage[(titel, auftraggeber)].append((tag, z.quelle, z.quell_id))
            for _, w in kurztitel_schluessel(z.angaben):
                je[w].add(teile)
    return {w for w, alle in je.items() if any(kurztitel_mehrdeutig(tag, tage[(titel, ag)]) for titel, ag, tag in alle)}


def mehrdeutige_lose(zeilen: list) -> set[str]:
    """Neuaufbau: Schlüssel aus ``LOSE_ARTEN``, deren Titel eine Quelle um den Tag mehrfach führt (gleich welcher Auftraggeber)."""
    tage: dict[str, list[tuple]] = defaultdict(list)
    je: dict[str, set[tuple[str, object]]] = defaultdict(set)
    for z in zeilen:
        if teile := lose_teile(z.angaben):
            titel, tag = teile
            tage[titel].append((tag, z.quelle, z.quell_id))
            for _, w in lose_schluessel(z.angaben):
                je[w].add(teile)
    return {w for w, alle in je.items() if any(lose_mehrdeutig(tag, tage[titel]) for titel, tag in alle)}


def _lose_mehrdeutig(sitzung: Session, angaben: Angaben) -> bool:
    """Import: wie ``mehrdeutige_lose`` für eine Bekanntmachung (Vorauswahl wie ``_kurztitel_mehrdeutig``)."""
    eigene = lose_teile(angaben)
    if eigene is None:
        return True
    B = BekanntmachungZeile
    spanne = timedelta(days=KURZTITEL_FENSTER + 2)
    stueck = max(re.findall("[A-Za-z0-9]+", vergleichstitel(angaben.quelle, angaben.titel) or ""), key=len)
    muster = "%" + re.sub("(?i)ae|oe|ue|ss", "%", stueck) + "%"
    eintraege = [(eigene[1], angaben.quelle, angaben.quell_id)]
    for r in sitzung.execute(
        select(B.quelle, B.quell_id, B.titel, B.auftraggeber_name, B.veroeffentlicht_am, B.angebotsfrist).where(
            B.bekanntmachungsart == angaben.bekanntmachungsart, B.veroeffentlicht_am >= angaben.veroeffentlicht_am - spanne,
            B.veroeffentlicht_am <= angaben.veroeffentlicht_am + spanne, B.titel.ilike(muster),
        )
    ):
        t = lose_teile(Angaben(quelle=r.quelle, quell_id=r.quell_id, bekanntmachungsart=angaben.bekanntmachungsart, titel=r.titel,
                               auftraggeber_name=r.auftraggeber_name, veroeffentlicht_am=r.veroeffentlicht_am, angebotsfrist=r.angebotsfrist))
        if t and t[0] == eigene[0]:
            eintraege.append((t[1], r.quelle, r.quell_id))
    nachbarn = {t for t, _, _ in eintraege if abs((t - eigene[1]).days) <= 1}
    return any(lose_mehrdeutig(t, eintraege) for t in nachbarn)


def _kurztitel_mehrdeutig(sitzung: Session, angaben: Angaben) -> bool:
    """Import: wie ``mehrdeutige_kurztitel`` für eine Bekanntmachung. Die Datenbank filtert mit dem längsten Stück des Titels aus
    ASCII-Zeichen vor (ae, oe, ue, ss als Platzhalter), verglichen wird normalisiert."""
    eigene = kurztitel_teile(angaben)
    if eigene is None:
        return True
    B = BekanntmachungZeile
    spanne = timedelta(days=KURZTITEL_FENSTER + 2)  # ein Tag für die Nachbarzeile des DÖE, einer für die Zeitzone
    stueck = max(re.findall("[A-Za-z0-9]+", vergleichstitel(angaben.quelle, angaben.titel) or ""), key=len)
    muster = "%" + re.sub("(?i)ae|oe|ue|ss", "%", stueck) + "%"
    eintraege = [(eigene[2], angaben.quelle, angaben.quell_id)]
    for r in sitzung.execute(
        select(B.quelle, B.quell_id, B.titel, B.auftraggeber_name, B.veroeffentlicht_am).where(
            B.bekanntmachungsart == "vergabebekanntmachung", B.veroeffentlicht_am >= angaben.veroeffentlicht_am - spanne,
            B.veroeffentlicht_am <= angaben.veroeffentlicht_am + spanne, B.titel.ilike(muster),
        )
    ):
        t = kurztitel_teile(Angaben(quelle=r.quelle, quell_id=r.quell_id, bekanntmachungsart="vergabebekanntmachung", titel=r.titel,
                                    auftraggeber_name=r.auftraggeber_name, veroeffentlicht_am=r.veroeffentlicht_am))
        if t and t[:2] == eigene[:2]:
            eintraege.append((t[2], r.quelle, r.quell_id))
    nachbarn = {t for t, _, _ in eintraege if abs((t - eigene[2]).days) <= 1}
    return any(kurztitel_mehrdeutig(t, eintraege) for t in nachbarn)


def _vergabetag_mehrdeutig(sitzung: Session, angaben: Angaben, wert: str, art: str = "titel_vtag") -> bool:
    """Import: führt eine Quelle unter dem Schlüssel ``titel_vtag`` schon eine andere Bekanntmachung bzw. den Titel um den Bezugstag
    (``titel_vortag``) mehrfach (wie ``mehrdeutige_vergabetage``)? Gelesen werden die Vergaben um den Tag der Veröffentlichung."""
    if art in KURZTITEL_ARTEN:
        return _kurztitel_mehrdeutig(sitzung, angaben)
    if art in LOSE_ARTEN:
        return _lose_mehrdeutig(sitzung, angaben)
    B = BekanntmachungZeile
    tag = angaben.veroeffentlicht_am
    je: dict[str, set[str]] = defaultdict(set)
    je[angaben.quelle].add(angaben.quell_id)
    eigene = vortag_teile(angaben) if art == "titel_vortag" else None
    eintraege = [(eigene[2], angaben.quelle, angaben.quell_id)] if eigene else []
    # dieselbe Stufe wie die eigene Bekanntmachung (seit 22.12.2026 auch Vorinformationen und Ausschreibungen ohne Frist,
    # ``gruppen.nach_tag_verbindbar``); die Frist entscheidet dort, ob die andere den Schlüssel überhaupt trägt
    for r in sitzung.execute(
        select(B.quelle, B.quell_id, B.titel, B.auftraggeber_name, B.veroeffentlicht_am, B.angebotsfrist).where(
            B.bekanntmachungsart == angaben.bekanntmachungsart, B.veroeffentlicht_am >= tag - timedelta(days=3), B.veroeffentlicht_am <= tag + timedelta(days=3),
        )
    ):
        andere = Angaben(quelle=r.quelle, quell_id=r.quell_id, bekanntmachungsart=angaben.bekanntmachungsart, titel=r.titel,
                         auftraggeber_name=r.auftraggeber_name, veroeffentlicht_am=r.veroeffentlicht_am, angebotsfrist=r.angebotsfrist)
        if eigene is not None:
            if (t := vortag_teile(andere)) and t[:2] == eigene[:2]:
                eintraege.append((t[2], r.quelle, r.quell_id))
        elif vergabetag_schluessel(andere) == wert:
            je[r.quelle].add(r.quell_id)
    if art == "titel_vortag":
        return eigene is None or vortag_mehrdeutig(eigene[2], eintraege)
    return any(len(ids) > 1 for ids in je.values())


def _vergaben_konflikt_mit_gruppe(sitzung: Session, gruppe_id: int, angaben: Angaben) -> bool:
    B = BekanntmachungZeile
    hier, dort = _Vergaben(), _Vergaben()
    hier.aufnehmen(angaben.quelle, angaben.quell_id, angaben.auftragnehmer)
    for quelle, quell_id, an in sitzung.execute(select(B.quelle, B.quell_id, B.auftragnehmer).where(B.gruppe_id == gruppe_id)):
        dort.aufnehmen(quelle, quell_id, auftragnehmer_namen(an))
    return hier.konflikt(dort)


def _fristzeit_konflikt_mit_gruppe(sitzung: Session, gruppe_id: int, angaben: Angaben) -> bool:
    eigene = fristzeit(angaben.angebotsfrist)
    if not eigene:
        return False
    return any(fristzeit_konflikt(eigene, fristzeit(f)) for f in sitzung.scalars(
        select(BekanntmachungZeile.angebotsfrist).where(
            BekanntmachungZeile.gruppe_id == gruppe_id, BekanntmachungZeile.angebotsfrist.is_not(None),
            (BekanntmachungZeile.quelle != angaben.quelle) | (BekanntmachungZeile.quell_id != angaben.quell_id),
        ).distinct()
    ))


def _los_konflikt_mit_gruppe(sitzung: Session, gruppe_id: int, angaben: Angaben) -> bool:
    if not angaben.losbezeichnung:
        return False
    abfrage = select(BekanntmachungZeile.quelle, BekanntmachungZeile.quell_id, BekanntmachungZeile.titel, BekanntmachungZeile.kurzbeschreibung).where(
        BekanntmachungZeile.gruppe_id == gruppe_id
    )
    if not ist_losnummer(angaben.losbezeichnung):
        abfrage = abfrage.where(BekanntmachungZeile.quelle == angaben.quelle)
    for quelle, quell_id, titel, kurz in sitzung.execute(abfrage):
        if los_konflikt(angaben.quelle, angaben.quell_id, angaben.losbezeichnung, quelle, quell_id, losbezeichnung(titel, kurz)):
            return True
    return False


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
            mehrdeutig |= {w for a, w in schluessel if a in PRUEF_ARTEN and w in vorhanden and not _vertraeglich_mit_gruppe(sitzung, vorhanden[w], angaben, a)}
            mehrdeutig |= {w for a, w in schluessel if a in LOS_ARTEN and w in vorhanden and _los_konflikt_mit_gruppe(sitzung, vorhanden[w], angaben)}
            mehrdeutig |= {w for a, w in schluessel if a in FRISTTAG_ARTEN and w in vorhanden and _fristzeit_konflikt_mit_gruppe(sitzung, vorhanden[w], angaben)}
            mehrdeutig |= {
                w for a, w in schluessel
                if a in VTAG_ARTEN and w in vorhanden and (_vergabetag_mehrdeutig(sitzung, angaben, w, a) or _vergaben_konflikt_mit_gruppe(sitzung, vorhanden[w], angaben))
            }
            schluessel = [(a, w) for a, w in schluessel if w not in mehrdeutig]
            vorhanden = {w: g for w, g in vorhanden.items() if w not in mehrdeutig}
            schluessel = _ohne_vermischte_lose(sitzung, angaben, kandidaten, schluessel, vorhanden)
            mehrdeutig |= set(vorhanden) - {w for _, w in schluessel}
            if not schluessel and werte:
                schluessel = [_eigener_schluessel(angaben)]
                eigene = sitzung.scalar(select(fk).where(art.schluessel.schluessel == schluessel[0][1]))
                if eigene is not None:
                    vorhanden[schluessel[0][1]] = eigene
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
    mehrdeutig_vtag: int = 0
    mehrdeutig_vortag: int = 0
    mehrdeutig_kurztitel: int = 0
    mehrdeutig_lose: int = 0
    ohne_gruppe: int = 0

    def bericht(self) -> list[str]:
        z = [
            f"{self.zeilen} Zeilen, {self.ohne_gruppe} ohne Gruppe (kein Schlüssel)",
            f"Gruppen: {self.gruppen} ({self.gruppen_mehrfach} mit mehreren Bekanntmachungen, {self.gruppen_quellen} über mehrere Quellen, größte {self.groesste_gruppe} Zeilen; {self.mehrdeutig} mehrdeutige Vergabenummern verbinden keine Dubletten, {self.mehrdeutig_vtag} mehrdeutige Vergabetage, {self.mehrdeutig_vortag} mehrdeutige Vortage, {self.mehrdeutig_kurztitel} mehrdeutige Kurztitel, {self.mehrdeutig_lose} mehrdeutige Titel ohne Auftraggeber)",
            f"Verfahren: {self.verfahren} ({self.verfahren_mehrstufig} über mehrere Stufen, größtes {self.groesstes_verfahren} Zeilen)",
        ]
        if self.stufen:
            z.append("Stufen der mehrstufigen Verfahren: " + ", ".join(f"{k} {v}" for k, v in self.stufen.most_common()))
        return z


class _Haufen:
    """Zeilen, die ein geprüfter Schlüssel verbinden darf: verträgliche Auftraggeber (``PRUEF_ARTEN``) und keine
    zwei Lose derselben Plattform (``LOS_ARTEN``)."""

    def __init__(self, erste: int) -> None:
        self.erste = erste
        self.woerter: set[str] = set()
        self.lose: set[tuple[str, str, str]] = set()  # (quelle, quell_id, Losbezeichnung)
        self.zeiten: set[str] = set()  # Uhrzeiten der Fristen (``FRISTTAG_ARTEN``)

    def passt(self, los: tuple[str, str, str], woerter: set[str], kennzeichnend: bool, pruefen: bool, zeit: str = "") -> bool:
        if any(los_konflikt(*los, *anderes) for anderes in self.lose):
            return False
        if any(fristzeit_konflikt(zeit, andere) for andere in self.zeiten):
            return False
        return not pruefen or kennzeichnend or bool(self.woerter & woerter)

    def aufnehmen(self, los: tuple[str, str, str], woerter: set[str], zeit: str = "") -> None:
        self.lose.add(los)
        self.woerter |= woerter
        if zeit:
            self.zeiten.add(zeit)


def _aufbauen(
    art: _Art, zeilen: list, ohne: frozenset[str] | set[str] = frozenset(), gruppe_von: dict[int, int] | None = None
) -> tuple[dict[int, int], dict[int, list[tuple[str, str]]]]:
    """Union-Find über Zeilen-IDs; liefert Zeile → Wurzel und Wurzel → Schlüssel. ``ohne``: Schlüssel, die
    nicht verbinden (mehrdeutige Referenzen). Schlüssel aus ``PRUEF_ARTEN`` verbinden nur verträgliche
    Auftraggeber (``vertraeglich``), Schlüssel aus ``LOS_ARTEN`` keine zwei Lose derselben Plattform
    (``gruppen.los_konflikt``); Unverträgliche bilden eigene Haufen, der Schlüssel bleibt beim ersten.
    ``gruppe_von`` (Verfahren): Zeilen derselben Dubletten-Gruppe gehören zum selben Verfahren."""
    uf = _UnionFind()
    erste: dict[str, int] = {}
    haufen: dict[str, list[_Haufen]] = {}  # geprüfte Schlüssel → verträgliche Teilmengen
    je_bekanntmachung: dict[tuple[str, str], int] = {}
    erste_der_gruppe: dict[int, int] = {}
    schluessel_von: dict[int, list[tuple[str, str]]] = {}
    mit_gruppe: set[int] = set()
    geprueft = (PRUEF_ARTEN | LOS_ARTEN | FRISTTAG_ARTEN | VTAG_ARTEN) if art is GRUPPE else frozenset()
    inhalt: dict[int, _Merkmale] = {}  # Wurzel → Merkmale der Gruppe (Schutz gegen vermischte Lose)
    vergaben: dict[int, _Vergaben] = {}  # Wurzel → Quellen und Auftragnehmer der Gruppe (``VTAG_ARTEN``)
    schritte: list[tuple[int, object, str, str]] = []
    for z in zeilen:
        schluessel_von[z.id] = []
        uf.vereinen(je_bekanntmachung.setdefault((z.quelle, z.quell_id), z.id), z.id)  # Versionen bleiben zusammen
        if art is GRUPPE:
            inhalt.setdefault(uf.finden(z.id), _Merkmale()).aufnehmen(z.angaben)
            vergaben.setdefault(uf.finden(z.id), _Vergaben()).aufnehmen(z.quelle, z.quell_id, z.angaben.auftragnehmer)
        if gruppe_von is not None and z.id in gruppe_von:
            uf.vereinen(erste_der_gruppe.setdefault(gruppe_von[z.id], z.id), z.id)
            mit_gruppe.add(z.id)
        schritte += [(RANG[a] if art is GRUPPE else 0, z, a, wert) for a, wert in art.regeln(z.angaben) if wert not in ohne]

    def vertragen(x: int, y: int) -> bool:
        rx, ry = uf.finden(x), uf.finden(y)
        return art is not GRUPPE or rx == ry or not inhalt[rx].konflikt(inhalt[ry])

    def verbinden(x: int, y: int) -> None:
        rx, ry = uf.finden(x), uf.finden(y)
        if rx == ry:
            return
        uf.vereinen(rx, ry)
        if art is GRUPPE:
            inhalt[min(rx, ry)].vereinen(inhalt.pop(max(rx, ry)))
            vergaben[min(rx, ry)].vereinen(vergaben.pop(max(rx, ry)))

    def vergaben_vertragen(x: int, y: int) -> bool:
        rx, ry = uf.finden(x), uf.finden(y)
        return rx == ry or not vergaben[rx].konflikt(vergaben[ry])

    schritte.sort(key=lambda s: s[0])  # stabil: je Schlüsselart in der Reihenfolge der Zeilen
    for _, z, a, wert in schritte:
        schluessel = schluessel_von[z.id]
        los = (z.quelle, z.quell_id, z.angaben.losbezeichnung)
        if a not in geprueft:
            anker = erste.setdefault(wert, z.id)
            if vertragen(anker, z.id):
                schluessel.append((a, wert))
                verbinden(anker, z.id)
            continue
        liste = haufen.setdefault(wert, [])
        woerter = set(kennwoerter(z.angaben.auftraggeber_name)) if a in PRUEF_ARTEN else set()
        kennzeichnend = a not in PRUEF_ARTEN or _titel_genuegt(a, z.angaben)
        zeit = fristzeit(z.angaben.angebotsfrist) if a in FRISTTAG_ARTEN else ""
        treffer = next((
            i for i, h in enumerate(liste)
            if h.passt(los, woerter, kennzeichnend, a in PRUEF_ARTEN, zeit) and vertragen(h.erste, z.id) and (a not in VTAG_ARTEN or vergaben_vertragen(h.erste, z.id))
        ), None)
        if treffer is None:
            liste.append(_Haufen(z.id))
            treffer = len(liste) - 1
        else:
            verbinden(liste[treffer].erste, z.id)
        liste[treffer].aufnehmen(los, woerter, zeit)
        if treffer == 0:
            schluessel.append((a, wert))
    if art is GRUPPE:  # alle Schlüssel gesperrt: eigene Gruppe statt keiner
        belegt = {uf.finden(i) for i, s in schluessel_von.items() if s}
        for z in zeilen:
            if not schluessel_von[z.id] and uf.finden(z.id) not in belegt and art.regeln(z.angaben):
                schluessel_von[z.id].append(_eigener_schluessel(z.angaben))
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
            vorgaenger=tuple(r.vorgaenger_bekanntmachungen or ()), losbezeichnung=losbezeichnung(r.titel, r.kurzbeschreibung),
            vergabeunterlagen_url=r.vergabeunterlagen_url,
            losangaben=losangaben(r.quelle, r.quell_id, r.bekanntmachungsart, r.titel, r.cpv_codes, r.leistungstext, r.volltext),
            veroeffentlicht_am=r.veroeffentlicht_am, auftragnehmer=auftragnehmer_namen(r.auftragnehmer), ted_nummer=r.ted_nummer,
        ))
        for r in sitzung.execute(select(
            B.id, B.quelle, B.quell_id, B.bekanntmachungsart, B.titel, B.auftraggeber_name, B.referenznummer,
            B.angebotsfrist, B.auftraggeber_plz, B.verfahrenskennung, B.vorgaenger_bekanntmachungen, B.kurzbeschreibung,
            B.vergabeunterlagen_url, B.veroeffentlicht_am, B.auftragnehmer, B.ted_nummer, *_losspalten(),
        ).order_by(B.id).execution_options(yield_per=2000))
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
            vtag = mehrdeutige_vergabetage(zeilen)
            ergebnis.mehrdeutig_vtag = sum(1 for w in vtag if w.startswith("tv:"))
            ergebnis.mehrdeutig_vortag = len(vtag) - ergebnis.mehrdeutig_vtag
            kurz = mehrdeutige_kurztitel(zeilen)
            ergebnis.mehrdeutig_kurztitel = len(kurz)
            lose = mehrdeutige_lose(zeilen)
            ergebnis.mehrdeutig_lose = len(lose)
            ohne = ohne | vtag | kurz | lose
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
            ergebnis.ohne_gruppe = len(zeilen) - len(wurzel_von)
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
