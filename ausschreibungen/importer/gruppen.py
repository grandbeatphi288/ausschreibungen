"""Dubletten über Quellen und Verfahrensketten (GOAL.md Abschnitt 5, Regeln; Umbau 27.11.2026).

Zwei Beziehungen, beide ohne Zusammenführen der Datensätze:

* **Gruppe** (``bekanntmachungsgruppe``, Spalte ``gruppe_id``): *dieselbe Bekanntmachung* auf mehreren
  Plattformen. Die Suche zeigt je Gruppe einen Treffer. Eine Vorinformation, eine Ausschreibung und
  eine Vergabebekanntmachung desselben Verfahrens sind verschiedene Bekanntmachungen und bleiben
  deshalb in verschiedenen Gruppen (die Stufe steht im Schlüssel).
* **Verfahren** (``verfahren``, Spalte ``verfahren_id``): Vorinformation (ex ante) → Ausschreibung
  (mit Berichtigungen) → Vergabebekanntmachung (ex post) desselben Vergabeverfahrens.

Jede Bekanntmachung trägt *alle* Schlüssel, die sie hergibt (Tabellen ``gruppenschluessel`` und
``verfahrensschluessel``). Teilen zwei Gruppen einen Schlüssel, werden sie zusammengelegt. Vorher
bekam eine Bekanntmachung mit Vergabenummer nur den Referenzschlüssel und eine ohne nur den
Titel-Frist-Schlüssel – dieselbe Ausschreibung landete so in zwei Gruppen (Auswertung 27.11.2026:
3.765 Fälle, docs/dubletten-und-verfahrensketten-2026-11-27.md).

Gruppenschlüssel (je Stufe ``exante``, ``ausschreibung``, ``expost``):

* ``referenz``: Vergabenummer + normalisierter Auftraggeber-Name
* ``referenz_plz``: Vergabenummer (mindestens ``REFERENZ_PLZ_MINDESTLAENGE`` Zeichen) + PLZ des
  Auftraggebers – fängt abweichende Schreibweisen („Stadt Kassel“ / „Stadt Kassel Umwelt- und
  Gartenamt“) ab
* ``titel_frist``: normalisierter Titel + Angebotsfrist (UTC, minutengenau) + Auftraggeber
* ``titel_frist_lose``: Titel + Frist *ohne* Auftraggeber. Verbindet nur, wenn die Auftraggeber-Namen
  ein kennzeichnendes Wort teilen (``kennwoerter``: „Stadt Leonberg“ / „Stadt Leonberg Abteilung
  Bauverwaltung“) oder der Titel selbst kennzeichnend ist (``titel_kennzeichnend``: Vergabestelle
  „ZV KD Oberland“ und Bedarfsträger „Gemeinde Kreuth“ mit „Beschaffung eines Hilfeleistungs-
  Löschgruppenfahrzeugs …“). Gemessen an den 807 Fällen, die nach dem ersten Umbau noch getrennt
  waren (27.11.2026): 792 verbunden; „Trockenbauarbeiten“ der TU Darmstadt und des Bezirksamts
  Hamburg-Mitte mit zufällig gleicher Frist bleiben getrennt. Prüfung in ``verbund.py``.

Verfahrensschlüssel (ohne Stufe): dieselben drei, dazu

* ``verfahrenskennung``: eForms-Verfahrens-ID (``cbc:ContractFolderID``, BT-04), die Vorinformation,
  Ausschreibung und Vergabe eines Verfahrens teilen
* ``bekanntmachung``: Verweis einer Ausschreibung auf die frühere Bekanntmachung (BT-125, meist
  die Vorinformation); die verwiesene Bekanntmachung trägt den Schlüssel unter ihrer eigenen ID

Titelähnlichkeit allein verbindet nichts: Gemessen an der eForms-Verfahrens-ID waren Paare mit
gleichem Auftraggeber und ähnlichem Titel nur zu 35 % (Ähnlichkeit ≥ 0,8) bzw. 0 % (0,5–0,8)
dasselbe Verfahren (Gewerke-Lose eines Bauvorhabens, wiederkehrende Leistungen).

Normalisierung: Kleinschreibung, Umlaute und Akzente aufgelöst, alles außer Buchstaben und
Ziffern entfernt (Referenznummer) bzw. zu einzelnen Leerzeichen zusammengezogen (Namen,
Titel). Rechtsform-Zusätze bleiben erhalten, damit „Stadtwerke X GmbH“ und „Stadt X“ getrennt
bleiben. Nichtssagende Referenzen („VOB“, „2026“, „keine“) zählen nicht.
"""

from __future__ import annotations

import hashlib
import re
import unicodedata
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime, timezone

UMLAUTE = str.maketrans({"ä": "ae", "ö": "oe", "ü": "ue", "ß": "ss"})
NICHT_ALNUM = re.compile(r"[^a-z0-9]+")
SCHLUESSEL_MAXLAENGE = 512
REFERENZ_MINDESTLAENGE = 3
REFERENZ_PLZ_MINDESTLAENGE = 6
# Referenzen, die kein Verfahren bezeichnen (kompakt normalisiert)
NICHTSSAGEND = re.compile(r"^(?:\d{1,4}|20\d\d|vob|vola|uvgo|vgv|sektvo|vsvgv|keine|ohne|na|nv|entfaellt|test|unbekannt|siehe\w*)$")

STUFE = {
    "vorinformation": "exante",
    "auftragsbekanntmachung": "ausschreibung",
    "berichtigung": "ausschreibung",
    "vergabebekanntmachung": "expost",
}
STUFEN_BEZEICHNUNG = {"exante": "Vorinformation", "ausschreibung": "Ausschreibung", "expost": "Vergabe"}


def normalisieren(text: str | None, *, kompakt: bool = False) -> str:
    """Vergleichsform eines Textes; ``kompakt`` entfernt auch Leerzeichen (für Nummern)."""
    if not text:
        return ""
    t = text.lower().translate(UMLAUTE)
    t = unicodedata.normalize("NFKD", t)
    t = "".join(c for c in t if not unicodedata.combining(c))
    t = NICHT_ALNUM.sub("" if kompakt else " ", t).strip()
    return t


def referenz(text: str | None) -> str:
    """Vergleichsform einer Vergabenummer; leer, wenn sie nichts unterscheidet."""
    ref = normalisieren(text, kompakt=True)
    if len(ref) < REFERENZ_MINDESTLAENGE or NICHTSSAGEND.match(ref):
        return ""
    return ref


@dataclass(frozen=True)
class Angaben:
    """Was die Schlüssel brauchen – aus dem Modell (Import) oder der Tabellenzeile (Neuaufbau)."""

    quelle: str
    quell_id: str
    bekanntmachungsart: str
    titel: str | None
    auftraggeber_name: str | None
    referenznummer: str | None = None
    angebotsfrist: datetime | None = None
    auftraggeber_plz: str | None = None
    verfahrenskennung: str | None = None
    vorgaenger: tuple[str, ...] = ()

    @classmethod
    def aus(cls, obj, *, plz: str | None = None) -> "Angaben":
        """Aus einem ``Bekanntmachung``-Modell oder einer ``BekanntmachungZeile``."""
        if plz is None:
            plz = getattr(obj, "auftraggeber_plz", None)
            if plz is None and getattr(obj, "auftraggeber", None) is not None:
                plz = obj.auftraggeber.plz
        return cls(
            quelle=obj.quelle,
            quell_id=obj.quell_id,
            bekanntmachungsart=obj.bekanntmachungsart,
            titel=obj.titel,
            auftraggeber_name=obj.auftraggeber_name,
            referenznummer=obj.referenznummer,
            angebotsfrist=obj.angebotsfrist,
            auftraggeber_plz=plz,
            verfahrenskennung=getattr(obj, "verfahrenskennung", None),
            vorgaenger=tuple(getattr(obj, "vorgaenger_bekanntmachungen", None) or ()),
        )


def _plz(wert: str | None) -> str:
    plz = re.sub(r"\D", "", wert or "")
    return plz if len(plz) == 5 else ""


def _grundschluessel(a: Angaben, praefix: str) -> list[tuple[str, str]]:
    auftraggeber = normalisieren(a.auftraggeber_name)
    ref = referenz(a.referenznummer)
    plz = _plz(a.auftraggeber_plz)
    schluessel: list[tuple[str, str]] = []
    if ref and auftraggeber:
        schluessel.append(("referenz", _kuerzen(f"ref:{praefix}{ref}|{auftraggeber}")))
    if len(ref) >= REFERENZ_PLZ_MINDESTLAENGE and plz:
        schluessel.append(("referenz_plz", _kuerzen(f"rp:{praefix}{ref}|{plz}")))
    titel = normalisieren(a.titel)
    if ref and auftraggeber and titel and praefix:
        # trägt, wenn die Nummer allein mehrdeutig ist (Abrufe eines Rahmenvertrags, Lose; verbund._mehrdeutig)
        schluessel.append(("referenz_titel", _kuerzen(f"rt:{praefix}{ref}|{auftraggeber}|{titel}")))
    if a.angebotsfrist and titel and auftraggeber:
        frist = a.angebotsfrist.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M")
        schluessel.append(("titel_frist", _kuerzen(f"tf:{praefix}{titel}|{frist}|{auftraggeber}")))
    if a.angebotsfrist and titel and praefix:
        # nur mit Prüfung der Auftraggeber (verbund._vertraeglich); Verfahren folgen den Gruppen
        frist = a.angebotsfrist.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M")
        schluessel.append(("titel_frist_lose", _kuerzen(f"tl:{praefix}{titel}|{frist}")))
    return schluessel


# Wörter, die einen Auftraggeber nicht kennzeichnen (normalisiert); Vergleich über die ersten 6 Zeichen
ALLGEMEINE_WOERTER = frozenset("""
der die das des dem den und fuer fur von vom zu zum zur im in am an auf bei mit aus ueber unter
stadt staedte gemeinde gemeinden markt landkreis kreis kreises amt aemter verwaltung verwaltungen stadtverwaltung
gemeindeverwaltung landratsamt kreisverwaltung landeshauptstadt hansestadt kreisstadt grosse kreisangehoerige
verbandsgemeinde samtgemeinde magistrat buergermeister buergermeisterin oberbuergermeister oberbuergermeisterin
zentrale zentraler zentrales vergabestelle vergabestellen vergabe vergaben vergabeverfahrensstelle submissionsstelle
submission beschaffung beschaffungsstelle beschaffungsamt einkauf zentraleinkauf abteilung abt fachbereich fb fachdienst
referat sachgebiet sg bereich dezernat dienststelle geschaeftsbereich gb buero haupt hauptamt
gmbh mbh ag aor kg ev eg kdoer adoer co gbr se anstalt oeffentlichen rechts koerperschaft eigenbetrieb betrieb betriebe
land freistaat bund bundes bundesrepublik deutschland
baden wuerttemberg bayern berlin brandenburg bremen hamburg hessen mecklenburg vorpommern niedersachsen nordrhein
westfalen rheinland pfalz saarland sachsen anhalt schleswig holstein thueringen
vertreten durch vertr hier sowie bzw st
""".split())
TITEL_KENNZEICHNEND_ZEICHEN = 25
TITEL_KENNZEICHNEND_WOERTER = 4


def kennwoerter(name: str | None) -> frozenset[str]:
    """Kennzeichnende Wörter eines Auftraggeber-Namens (ohne Stadt, Gemeinde, Vergabestelle, Länder …),
    gekürzt auf 6 Zeichen („Vermögens-“/„Vermögen“)."""
    return frozenset(w[:6] for w in normalisieren(name).split() if w not in ALLGEMEINE_WOERTER and len(w) >= 3 and not w.isdigit())


def titel_kennzeichnend(titel: str | None) -> bool:
    """Lang genug, dass gleicher Titel und minutengenau gleiche Frist dieselbe Ausschreibung bedeuten, auch wenn
    eine Plattform die Vergabestelle und die andere den Bedarfsträger nennt."""
    t = normalisieren(titel)
    return len(t) >= TITEL_KENNZEICHNEND_ZEICHEN and len(t.split()) >= TITEL_KENNZEICHNEND_WOERTER


def _angaben(obj) -> Angaben:
    return obj if isinstance(obj, Angaben) else Angaben.aus(obj)


def gruppenschluessel(obj) -> list[tuple[str, str]]:
    """Alle (art, schluessel) für die Dubletten-Gruppe; leer, wenn die Bekanntmachung keinen hergibt.
    ``obj``: ``Angaben``, ``Bekanntmachung`` oder ``BekanntmachungZeile``."""
    a = _angaben(obj)
    return _grundschluessel(a, f"{STUFE[a.bekanntmachungsart]}:")


def verfahrensschluessel(obj) -> list[tuple[str, str]]:
    """Alle (art, schluessel) für das Verfahren (über alle Stufen)."""
    a = _angaben(obj)
    schluessel = _grundschluessel(a, "")
    kennung = (a.verfahrenskennung or "").strip().lower()
    if kennung:
        # Eine UUID ist weltweit eindeutig; andere Kennungen nur zusammen mit Quelle und Auftraggeber
        wert = f"vf:{kennung}" if UUID.match(kennung) else f"vf:{a.quelle}:{kennung}|{normalisieren(a.auftraggeber_name)}"
        schluessel.append(("verfahrenskennung", _kuerzen(wert)))
        # eForms: Verweise (BT-125) nennen die Notice-ID, die bei eForms-Quellen die Quell-ID ist
        schluessel.append(("bekanntmachung", _kuerzen(f"nid:{notice_id(a.quell_id)}")))
        schluessel += [("bekanntmachung", _kuerzen(f"nid:{notice_id(v)}")) for v in a.vorgaenger if v.strip()]
    return _eindeutig(schluessel)


UUID = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")
_MIT_VERSION = re.compile(r"^([0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})-\d{1,2}$")


def notice_id(wert: str) -> str:
    """Notice-ID ohne angehängte Versionsnummer (``<uuid>-01`` → ``<uuid>``), klein geschrieben."""
    w = wert.strip().lower()
    m = _MIT_VERSION.match(w)
    return m.group(1) if m else w


def _eindeutig(schluessel: Iterable[tuple[str, str]]) -> list[tuple[str, str]]:
    gesehen: dict[str, str] = {}
    for art, wert in schluessel:
        gesehen.setdefault(wert, art)
    return [(art, wert) for wert, art in gesehen.items()]


def _kuerzen(schluessel: str) -> str:
    if len(schluessel) <= SCHLUESSEL_MAXLAENGE:
        return schluessel
    pruef = hashlib.sha256(schluessel.encode("utf-8")).hexdigest()[:16]
    return f"{schluessel[: SCHLUESSEL_MAXLAENGE - 17]}#{pruef}"
