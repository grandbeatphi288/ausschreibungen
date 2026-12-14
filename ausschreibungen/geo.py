"""Ortsverzeichnis und Umkreis (25.11.2026).

Grundlage ist die PLZ-Datei von GeoNames (``config/orte/geonames-plz-de.txt``, CC BY 4.0): je PLZ die
Orte mit Mittelpunkt. Daraus entstehen zwei Nachschlagewege:

* PLZ: Mittel aller Orte der PLZ. Großkunden-PLZ (Ortsname ist ein Firmen- oder Behördenname,
  ``_grosskunde``) zählen nur, wenn die PLZ sonst keine Orte hat.
* Ortsname: je (Name, Kreis, Bundesland) ein Ort mit dem Mittel seiner PLZ. Der Name wird vereinfacht
  (Kleinschreibung, Umlaute, „St.“ = „Sankt“) und zusätzlich ohne Klammer, ohne Titel wie „Stadt“
  oder „Lutherstadt“ und ohne Zusatz wie „an der Riß“ geführt. Eine Anfrage sucht zuerst genau ihren
  Namen („Forst (Lausitz)“), dann ihre Kurzformen. Ist das Bundesland bekannt, zählen nur Orte dort.
  Mehrere Orte:
  Einträge bis 15 km um den größten zählen als derselbe Ort; sonst gewinnt der deutlich größte
  (mindestens fünf PLZ und dreimal so viele wie der nächste ferne, „Frankfurt“ = Frankfurt am Main),
  sonst ist der Name mehrdeutig.

``verorten`` setzt Breite und Länge einer Bekanntmachung: zuerst der Ausführungsort (PLZ, dann Name),
dann PLZ und Ort des Auftraggebers. Nur für Bekanntmachungen aus Deutschland.

Für die Umkreissuche reicht der Mittelpunkt von PLZ oder Ort: Er liegt meist wenige Kilometer neben
der Anschrift, bei einem Umkreis ab 10 km spielt das keine Rolle.
"""

from __future__ import annotations

import math
import re
import unicodedata
from collections import Counter, defaultdict
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Iterable

STANDARD_PFAD = Path(__file__).resolve().parents[1] / "config" / "orte" / "geonames-plz-de.txt"
# fünf Ziffern, nicht Teil einer längeren Zahl oder Dezimalzahl („813+434,953“, „12.345,67“); „42275, Wuppertal“ zählt
PLZ_MUSTER = re.compile(r"(?<!\d)(?<!\d[.,])(\d{5})(?!\d)(?![.,]\d)")
ERDRADIUS_KM = 6371.0
KM_JE_GRAD = 111.2  # Breitengrad; Längengrad: mal cos(Breite)
MINDEST_PLZ_GROSSSTADT = 5  # mehrdeutiger Name: der größte Ort gewinnt ab 5 PLZ und dreimal so vielen wie der nächste
NAHE_KM = 15.0  # gleichnamige Einträge so nah beim größten zählen als derselbe Ort

HERKUNFT_AUSFUEHRUNGSORT = "ausfuehrungsort"
HERKUNFT_AUFTRAGGEBER = "auftraggeber"

_TITEL = re.compile(
    r"^(?:freie und hansestadt|freie hansestadt|landeshauptstadt|hansestadt|lutherstadt|universitaetsstadt|"
    r"wissenschaftsstadt|bundesstadt|grosse kreisstadt|kreisstadt|kreisfreie stadt|stadt|gemeinde|ortsgemeinde|"
    r"samtgemeinde|verbandsgemeinde|einheitsgemeinde|markt|marktgemeinde|flecken|amt|kurort)\s+"
)
_ZUSATZ = re.compile(r"\s(?:an der|an den|am|an|a d|ob der|in der|im|in|i|bei|b|vor der|v d)\s.*$")
_TRENNER = re.compile(r"[,;/\n]|\s[-–]\s|\s(?:OT|Ortsteil)\s")
_LANDESNAME = re.compile(r"\b(?:Deutschland|Germany|Bundesrepublik)\b", re.IGNORECASE)


def normalisieren(text: str) -> str:
    t = text.lower().replace("ß", "ss").replace("ä", "ae").replace("ö", "oe").replace("ü", "ue")
    t = "".join(c for c in unicodedata.normalize("NFKD", t) if not unicodedata.combining(c))
    t = re.sub(r"[^a-z0-9]+", " ", t).strip()
    return re.sub(r"\bst\b", "sankt", t)


def schluessel(name: str) -> list[str]:
    """Schlüssel eines Ortsnamens, vom vollen Namen zu den Kurzformen (ohne Klammer, Titel, Zusatz)."""
    voll = normalisieren(name)
    ohne_klammer = normalisieren(re.sub(r"\(.*?\)", " ", name))
    ohne_titel = _TITEL.sub("", ohne_klammer)
    ohne_zusatz = _ZUSATZ.sub("", ohne_titel)
    return [k for k in dict.fromkeys([voll, ohne_klammer, ohne_titel, ohne_zusatz]) if k]


def _anfragestufen(name: str, bindestrich: bool) -> list[list[str]]:
    """Schlüssel einer Anfrage in Stufen: genau der Name, dann seine Kurzformen, mit ``bindestrich``
    zuletzt der Teil vor einem Bindestrich („Berlin-Spandau“ = Berlin; nur für Eingaben im Formular,
    in Bekanntmachungen wäre „Karl-Plagge-Platz“ sonst der Ort Karl)."""
    alle = schluessel(name)
    stufen = [alle[:1], alle[1:]]
    if bindestrich and "-" in name:
        stufen.append(schluessel(name.split("-", 1)[0]))
    return [s for s in stufen if s]


@dataclass(frozen=True)
class Ort:
    name: str
    land: str  # Bundesland-Kürzel wie in ``bundesland`` (BY, NW …)
    kreis: str
    plz: tuple[str, ...]
    breite: float
    laenge: float

    @property
    def bezeichnung(self) -> str:
        plz = f"{self.plz[0]} " if len(self.plz) == 1 else ""
        return f"{plz}{self.name}"


_ORGANISATION = re.compile(
    r"\b(?:gmbh|ag|kg|ev|e v|agentur|amt|bezirksamt|finanzamt|ministerium|bank|sparkasse|versicherung\w*|deutsche|"
    r"bundes\w*|landes\w*|universitaet|hochschule|klinik\w*|krankenhaus|magistrat|verwaltung|rathaus|post|telekom|"
    r"stadtwerke|ikk|aok|barmer|dak|bkk|gericht|polizei|regierung|kirche|bistum|verlag|service|zentrale|direktion)\b"
)


def _grosskunde(z: list[str]) -> bool:
    """Großkunden-PLZ (Ortsname ist ein Firmen- oder Behördenname): ohne Regierungsbezirk-Schlüssel
    (auch nicht „00“) oder ohne Genauigkeit mit einem Wort wie „Agentur“, „GmbH“, „Magistrat“. Eine leere
    Genauigkeit allein reicht nicht (Potsdam, Lutherstadt Wittenberg)."""
    if not z[6].strip():
        return True
    genauigkeit = z[11].strip() if len(z) > 11 else ""
    return not genauigkeit and bool(_ORGANISATION.search(normalisieren(z[2])))


def _mittel(punkte: list[tuple[float, float]]) -> tuple[float, float]:
    return sum(p[0] for p in punkte) / len(punkte), sum(p[1] for p in punkte) / len(punkte)


class Verzeichnis:
    def __init__(self, zeilen: Iterable[list[str]]):
        regulaer: dict[str, list[tuple[str, str, str, float, float]]] = defaultdict(list)
        grosskunden: dict[str, list[tuple[str, str, str, float, float]]] = defaultdict(list)
        orte: dict[tuple[str, str, str], list[tuple[str, float, float]]] = defaultdict(list)
        for z in zeilen:
            if len(z) < 11 or not z[9] or not z[10]:
                continue
            plz, name, land, kreis = z[1], z[2], z[4], z[7] or z[5] or ""
            eintrag = (name, land, kreis, float(z[9]), float(z[10]))
            if not _grosskunde(z):
                regulaer[plz].append(eintrag)
                orte[(name, kreis, land)].append((plz, eintrag[3], eintrag[4]))
            else:
                grosskunden[plz].append(eintrag)
        self._plz: dict[str, Ort] = {}
        # alle Ortsnamen je PLZ (13.12.2026: Ort eines Auftragnehmers nur aus einer eindeutigen PLZ, ``ort_der_plz``)
        self._plz_namen: dict[str, frozenset[str]] = {}
        for plz in set(regulaer) | set(grosskunden):
            eintraege = regulaer.get(plz) or grosskunden[plz]
            self._plz_namen[plz] = frozenset(e[0] for e in eintraege)
            name, land, kreis = Counter((e[0], e[1], e[2]) for e in eintraege).most_common(1)[0][0]
            breite, laenge = _mittel([(e[3], e[4]) for e in eintraege])
            self._plz[plz] = Ort(name, land, kreis, (plz,), breite, laenge)
        self._namen: dict[str, list[Ort]] = defaultdict(list)
        for (name, kreis, land), punkte in orte.items():
            breite, laenge = _mittel([(p[1], p[2]) for p in punkte])
            ort = Ort(name, land, kreis, tuple(sorted({p[0] for p in punkte})), breite, laenge)
            for k in schluessel(name):
                self._namen[k].append(ort)

    @property
    def anzahl_plz(self) -> int:
        return len(self._plz)

    def plz(self, plz: str) -> Ort | None:
        return self._plz.get(plz.strip())

    def ort_der_plz(self, plz: str) -> str | None:
        """Ortsname der PLZ, wenn sie genau einen Ort hat; sonst None (nichts raten)."""
        namen = self._plz_namen.get(plz.strip(), frozenset())
        if len(namen) == 1:
            return next(iter(namen))
        # Stadtteile derselben Stadt („Stuttgart“, „Stuttgart Süd“): die Stadt, wenn sie selbst darunter ist
        kurz = {re.split(r"[\s\-(,/]", n, maxsplit=1)[0] for n in namen}
        return next(iter(kurz)) if len(kurz) == 1 and next(iter(kurz)) in namen else None

    def kandidaten(self, name: str, land: str | None = None, bindestrich: bool = False) -> list[Ort]:
        """Orte zum Namen aus der ersten Anfragestufe mit Treffern (``_anfragestufen``), mit ``land`` nur
        die in diesem Bundesland, nach Größe (Anzahl PLZ) absteigend."""
        for stufe in _anfragestufen(name, bindestrich):
            gefunden: dict[int, Ort] = {}
            for k in stufe:
                for ort in self._namen.get(k, ()):
                    gefunden.setdefault(id(ort), ort)
            treffer = [o for o in gefunden.values() if not land or o.land == land]
            if treffer:
                return sorted(treffer, key=lambda o: (-len(o.plz), o.name, o.kreis))
        return []

    def finden(self, name: str, land: str | None = None, bindestrich: bool = False) -> Ort | None:
        """Eindeutiger Ort zum Namen oder None (unbekannt oder mehrdeutig)."""
        treffer = self.kandidaten(name, land, bindestrich)
        if not treffer:
            return None
        groesster = treffer[0]
        # Einträge nahe beim größten sind derselbe Ort („Stadt Castrop-Rauxel“ als Großkunden-Eintrag)
        ferne = [o for o in treffer[1:] if entfernung_km(groesster.breite, groesster.laenge, o.breite, o.laenge) > NAHE_KM]
        if not ferne:
            return groesster
        if len(groesster.plz) >= MINDEST_PLZ_GROSSSTADT and len(groesster.plz) >= 3 * len(ferne[0].plz):
            return groesster
        return None

    def im_text(self, text: str, land: str | None = None) -> Ort | None:
        """Ort in einer freien Angabe wie „Rathaus, Marktplatz 1, Welzheim“: zuerst eine bekannte PLZ, dann
        der ganze Text als Name, dann jedes Teilstück zwischen Kommas (ohne Wörter mit Ziffern)."""
        for plz in PLZ_MUSTER.findall(text):
            if ort := self.plz(plz):
                return ort
        return self.name_im_text(text, land)

    def name_im_text(self, text: str, land: str | None = None) -> Ort | None:
        teile = [text] + _TRENNER.split(text)
        for teil in teile:
            teil = " ".join(w for w in _LANDESNAME.sub(" ", teil).split() if not any(c.isdigit() for c in w))
            if len(teil) >= 2 and (ort := self.finden(teil, land)):
                return ort
        return None


def _zeilen(pfad: Path) -> Iterable[list[str]]:
    with pfad.open(encoding="utf-8") as datei:
        for zeile in datei:
            yield zeile.rstrip("\n").split("\t")


@lru_cache(maxsize=2)
def lade_verzeichnis(pfad: Path = STANDARD_PFAD) -> Verzeichnis:
    return Verzeichnis(_zeilen(pfad))


def verorten(
    ausfuehrungsorte: list | None,
    plz: str | None,
    ort: str | None,
    bundesland: str | None = None,
    land: str | None = "DE",
    verzeichnis: Verzeichnis | None = None,
) -> tuple[float, float, str] | None:
    """(Breite, Länge, Herkunft) einer Bekanntmachung oder None. Reihenfolge: PLZ im Ausführungsort, Name
    des Ausführungsorts, PLZ des Auftraggebers, Ort des Auftraggebers."""
    if land not in (None, "DE"):
        return None
    v = verzeichnis or lade_verzeichnis()
    texte = [t for t in (ausfuehrungsorte or []) if isinstance(t, str) and t.strip()]
    for text in texte:
        for p in PLZ_MUSTER.findall(text):
            if gefunden := v.plz(p):
                return gefunden.breite, gefunden.laenge, HERKUNFT_AUSFUEHRUNGSORT
    for text in texte:
        if gefunden := v.name_im_text(text, bundesland):
            return gefunden.breite, gefunden.laenge, HERKUNFT_AUSFUEHRUNGSORT
    for p in PLZ_MUSTER.findall(plz or ""):
        if gefunden := v.plz(p):
            return gefunden.breite, gefunden.laenge, HERKUNFT_AUFTRAGGEBER
    if ort and ort.strip() and (gefunden := v.im_text(ort, bundesland)):
        return gefunden.breite, gefunden.laenge, HERKUNFT_AUFTRAGGEBER
    return None


BUNDESLAENDER = frozenset({"BW", "BY", "BE", "BB", "HB", "HH", "HE", "MV", "NI", "NW", "RP", "SL", "SN", "ST", "SH", "TH"})


def bundesland_aus_plz(
    plz: str | None,
    ausfuehrungsorte: list | None = None,
    land: str | None = "DE",
    verzeichnis: Verzeichnis | None = None,
) -> str | None:
    """26.11.2026: Bundesland aus der PLZ des Auftraggebers, ersatzweise aus einer PLZ im Ausführungsort; nur
    für Deutschland und nur über die PLZ (Ortsnamen sind zu oft mehrdeutig). Ergänzt Bekanntmachungen ohne
    Bundesland und ohne deutschen NUTS-Code (``schema.bundesland_aus_nuts``), vor allem aus Plattformen."""
    if land not in (None, "DE"):
        return None
    v = verzeichnis or lade_verzeichnis()
    texte = [plz or ""] + [t for t in (ausfuehrungsorte or []) if isinstance(t, str)]
    for text in texte:
        for p in PLZ_MUSTER.findall(text):
            if (ort := v.plz(p)) and ort.land in BUNDESLAENDER:
                return ort.land
    return None


STAPEL = 2000


def bestand_bundesland(url: str, melden=lambda _: None) -> Counter:
    """Bundesland für Zeilen ohne Bundesland aus der PLZ setzen (``bundesland_aus_plz``), ohne Neu-Import.
    Liefert die Anzahl ``geprueft``, ``gesetzt`` und je Bundesland."""
    from sqlalchemy import or_, select, update
    from sqlalchemy.orm import Session

    from ausschreibungen.model import db
    from ausschreibungen.model.tabellen import BekanntmachungZeile as B

    v = lade_verzeichnis()
    zaehler: Counter = Counter()
    engine = db.engine_fuer(url)
    try:
        with Session(engine) as sitzung:
            ids = list(sitzung.scalars(select(B.id).where(B.bundesland.is_(None), or_(B.land.is_(None), B.land == "DE")).order_by(B.id)))
            for beginn in range(0, len(ids), STAPEL):
                zeilen = sitzung.execute(
                    select(B.id, B.auftraggeber_plz, B.ausfuehrungsorte, B.land).where(B.id.in_(ids[beginn : beginn + STAPEL]))
                ).all()
                aenderungen = []
                for z in zeilen:
                    zaehler["geprueft"] += 1
                    if gefunden := bundesland_aus_plz(z.auftraggeber_plz, z.ausfuehrungsorte, z.land, v):
                        aenderungen.append({"id": z.id, "bundesland": gefunden})
                        zaehler[gefunden] += 1
                if aenderungen:
                    sitzung.execute(update(B), aenderungen)
                    zaehler["gesetzt"] += len(aenderungen)
                sitzung.commit()
                melden(f"  … {min(beginn + STAPEL, len(ids))} von {len(ids)} Zeilen ohne Bundesland, {zaehler['gesetzt']} gesetzt")
    finally:
        engine.dispose()
    return zaehler


def bestand_verorten(url: str, alle: bool = False, melden=lambda _: None) -> Counter:
    """Breite, Länge und Herkunft für den Bestand setzen (nach Migration 0009 oder einer neuen
    Ortsdatei). Ohne ``alle`` nur Zeilen ohne Lage. Liefert die Anzahl je Herkunft (``ohne`` = nicht
    auflösbar) und ``geaendert``."""
    from sqlalchemy import select, update
    from sqlalchemy.orm import Session

    from ausschreibungen.model import db
    from ausschreibungen.model.tabellen import BekanntmachungZeile as B

    v = lade_verzeichnis()
    zaehler: Counter = Counter()
    engine = db.engine_fuer(url)
    try:
        with Session(engine) as sitzung:
            abfrage = select(B.id).order_by(B.id)
            if not alle:
                abfrage = abfrage.where(B.breite.is_(None))
            ids = list(sitzung.scalars(abfrage))
            for beginn in range(0, len(ids), STAPEL):
                zeilen = sitzung.execute(
                    select(B.id, B.ausfuehrungsorte, B.auftraggeber_plz, B.auftraggeber_ort, B.bundesland, B.land, B.breite, B.laenge, B.ort_herkunft)
                    .where(B.id.in_(ids[beginn : beginn + STAPEL]))
                ).all()
                aenderungen = []
                for z in zeilen:
                    lage = verorten(z.ausfuehrungsorte, z.auftraggeber_plz, z.auftraggeber_ort, z.bundesland, z.land, v) or (None, None, None)
                    zaehler[lage[2] or "ohne"] += 1
                    if lage != (z.breite, z.laenge, z.ort_herkunft):
                        aenderungen.append({"id": z.id, "breite": lage[0], "laenge": lage[1], "ort_herkunft": lage[2]})
                if aenderungen:
                    sitzung.execute(update(B), aenderungen)
                    zaehler["geaendert"] += len(aenderungen)
                sitzung.commit()
                melden(f"  … {min(beginn + STAPEL, len(ids))} von {len(ids)} Zeilen, {zaehler['geaendert']} geändert")
    finally:
        engine.dispose()
    return zaehler


def entfernung_km(breite1: float, laenge1: float, breite2: float, laenge2: float) -> float:
    """Großkreisentfernung (Haversine)."""
    p1, p2 = math.radians(breite1), math.radians(breite2)
    dp, dl = p2 - p1, math.radians(laenge2 - laenge1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * ERDRADIUS_KM * math.asin(math.sqrt(a))


@dataclass
class Mitte:
    """Ergebnis der Eingabe „Ort oder PLZ“ für die Umkreissuche."""

    ort: Ort | None
    kandidaten: list[Ort]  # bei mehrdeutigem Namen (höchstens 12)


def mitte_fuer_eingabe(eingabe: str, verzeichnis: Verzeichnis | None = None) -> Mitte:
    """Mittelpunkt zur Eingabe: fünfstellige PLZ oder Ortsname (auch „80331 München“)."""
    v = verzeichnis or lade_verzeichnis()
    eingabe = eingabe.strip()
    for p in PLZ_MUSTER.findall(eingabe):
        if ort := v.plz(p):
            return Mitte(ort, [])
    name = " ".join(w for w in eingabe.split() if not any(c.isdigit() for c in w))
    if not name:
        return Mitte(None, [])
    if ort := v.finden(name, bindestrich=True):
        return Mitte(ort, [])
    return Mitte(None, v.kandidaten(name, bindestrich=True)[:12])
