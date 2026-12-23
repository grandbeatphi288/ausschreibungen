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
* ``titel_los``: Titel + Frist (oder Vergabenummer) + Losbezeichnung (``losbezeichnung``). Führt eine Plattform
  mehrere Lose unter demselben Titel als eigene Bekanntmachungen (DÖE: „Sanierung EFH Südostallee 223“, elf
  Gewerke), verbindet keiner der Schlüssel oben zwei Bekanntmachungen derselben Plattform mit verschiedener
  Losbezeichnung (``los_konflikt``); dieser Schlüssel hält dann dasselbe Los zusammen. Im Verfahren bleiben
  die Lose zusammen.
* ``los_angabe``, ``los_angabe_tag``: Titel + Nummer oder Fristtag + Auftragnehmer/Losnummer, CPV-Codes oder Wörter eines kurzen
  Leistungstextes (``losangaben``); nur bei verträglichen Auftraggebern wie ``titel_frist_lose``.
* ``eigen``: Quelle und Quell-ID, wenn der Schutz gegen vermischte Lose alle anderen Schlüssel sperrt
* ``titel_fristtag``: Titel + Kalendertag der Frist (deutsche Zeit) + Auftraggeber. service-bund, aumass und HAD
  liefern die Frist nur als Datum (00:00), ``titel_frist`` vergleicht minutengenau: Messung 28.11.2026 fand
  7.769 getrennte Dubletten (docs/messung-dubletten-ketten-2026-11-28.md). Verbindet nur Zeilen, von denen
  höchstens eine Uhrzeit hat oder deren Uhrzeit gleich ist (``fristzeit_konflikt``): 10:00 und 10:30 am selben Tag
  bleiben getrennt (Lose). Nur für Gruppen; Verfahren folgen den Gruppen.
* ``adresse``: Kennung der Bekanntmachung auf ihrer Plattform (``kennungen``): bei Plattformen die Quell-ID, beim DÖE
  aus der Adresse der Vergabeunterlagen, bei DÖE und TED dazu die gemeinsame eForms-Kennung. Braucht weder Vergabenummer noch Frist (Messung 28.11.2026, Abschnitt 9).
* ``titel_vtag``: nur Vergabebekanntmachungen: Titel + Kalendertag der Veröffentlichung laut Quelle (``veroeffentlicht_am``,
  nie der Eingang bei uns) + Auftraggeber, nur bei kennzeichnendem Titel (``titel_kennzeichnend``). Vergaben haben meist
  keine Frist und oft keine gemeinsame Nummer: DÖE und DTVP führten „Ex-Post: Vergabe von Dienstleistungen zur
  Betriebsführung des Abwassernetzes der Samtgemeinde Ilmenau“ (26.11.2026) getrennt (10.12.2026). Eine Plattform
  veröffentlicht die Lose eines Verfahrens oft am selben Tag unter demselben Titel (Nürnberg „Baumlieferung Herbst 2026 /
  Frühjahr 2027“: service.bund und DÖE je Dutzende Lose): Führt eine Quelle unter dem Schlüssel mehrere Bekanntmachungen,
  verbindet er gar nichts (``verbund.mehrdeutige_vergabetage``). Er verbindet auch keine Gruppen, in denen dieselbe Quelle
  verschiedene Bekanntmachungen führt oder deren beauftragte Unternehmen kein Wort teilen (``auftragnehmer_konflikt``,
  ``verbund.VTAG_ARTEN``). Seit 22.12.2026 auch Vorinformationen und Ausschreibungen ohne Angebotsfrist (``nach_tag_verbindbar``):
  service.bund und das DÖE führten 238 solche Bekanntmachungen ohne jeden Schlüssel neben ihrem Gegenstück.
* ``titel_vortag``: wie ``titel_vtag``, aber mit dem Bezugstag (``bezugstag``): beim DÖE der Tag vor seiner Veröffentlichung. Das
  DÖE veröffentlicht Vergaben meist einen Tag nach der Plattform (Messung 10.12.2026, ``VORTAG_QUELLEN``). Verbindet nichts, wenn
  eine Quelle den Titel bis einen Tag um den Bezugstag mehrfach führt (``vortag_mehrdeutig``: Serienvergaben, Lose an Folgetagen),
  und nicht bei Titeln, die nur aus Floskeln und einem kurzen Gegenstand bestehen („Vergebener Auftrag gemäß § 30 (1) UVgO“).
* ``kurz_vtag``, ``kurz_vortag``: dasselbe für kurze Titel („Gerüstarbeiten“, „Erdgas“), die allein nicht kennzeichnen.
  Statt der Titellänge zählt die Einmaligkeit: Führt eine Quelle den Titel desselben Auftraggebers bis ``KURZTITEL_FENSTER`` Tage
  um den Tag mehrfach, verbindet der Schlüssel nichts (``kurztitel_mehrdeutig``). Messung 19.12.2026: rund 2.000 solche Paare
  getrennt; nennen beide Seiten beauftragte Unternehmen (gut 1.000 Paare), ist es immer dasselbe.
* ``lose_vtag``, ``lose_vortag``: Titel + Tag bzw. Bezugstag *ohne* Auftraggeber (``lose_teile``, 23.12.2026), für Quellen, die die
  Stelle verschieden nennen (service.bund ↔ vergabe24/vergabe.landbw). Verbindet nur bei gemeinsamem Kennwort der Auftraggeber, wenn
  jede Quelle den Titel bis ``KURZTITEL_FENSTER`` Tage um den Tag nur einmal führt und die Auftragnehmer kein Wort widerspricht.

Schutz gegen vermischte Lose (``verbund._Merkmale``): Zwei Zeilen kommen über keinen Schlüssel in dieselbe Gruppe, wenn
eine Plattform sie unter verschiedenen Kennungen mit verschiedener Vergabenummer oder verschiedenem Titel führt, auch
nicht über eine dritte Zeile.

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
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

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
    losbezeichnung: str = ""
    vergabeunterlagen_url: str | None = None
    losangaben: tuple[tuple[str, str], ...] = ()  # (Art, Wert) aus CPV und Texten (``losangaben``)
    veroeffentlicht_am: datetime | None = None  # Veröffentlichung laut Quelle (``titel_vtag``), nie der Eingang
    auftragnehmer: tuple[str, ...] = ()  # Namen der beauftragten Unternehmen (Spalte ``auftragnehmer``)
    ted_nummer: str | None = None  # Veröffentlichungsnummer im Amtsblatt der EU (``ted_abgleich.py``, Seiten der Plattformen)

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
            losbezeichnung=losbezeichnung(obj.titel, getattr(obj, "kurzbeschreibung", None)),
            vergabeunterlagen_url=getattr(obj, "vergabeunterlagen_url", None),
            losangaben=losangaben(
                obj.quelle, obj.quell_id, obj.bekanntmachungsart, obj.titel, getattr(obj, "cpv_codes", None), getattr(obj, "leistungstext", None), getattr(obj, "volltext", None)
            ),
            veroeffentlicht_am=getattr(obj, "veroeffentlicht_am", None),
            auftragnehmer=auftragnehmer_namen(getattr(obj, "auftragnehmer", None)),
            ted_nummer=getattr(obj, "ted_nummer", None),
        )


# „Los 3“, „Los-Nr. 12“ in der Kurzbeschreibung (normalisiert)
_LOS_NUMMER = re.compile(r"\blos\s*(?:nr\s*)?(\d{1,3})\b")
LOS_PRAEFIX_HOECHSTENS_WOERTER = 8
LOS_ERSTE_ZEILE_HOECHSTENS_WOERTER = 15
# Vorsätze, die kein Los bezeichnen („Die Vergabestelle gibt bekannt, dass die Ausschreibung „…“ aufgehoben …“)
_LOS_KEIN_PRAEFIX = frozenset({"bekannt", "ausschreibung", "vergabestelle", "bekanntmachung", "aufgehoben", "auftraggeber"})


def losbezeichnung(titel: str | None, kurzbeschreibung: str | None) -> str:
    """Was ein Los unter gleich betitelten Bekanntmachungen *einer* Plattform unterscheidet (leer, wenn nichts):
    „Los 2“ in der Kurzbeschreibung oder das Gewerk vor dem Titel („Bauhauptgewerk EFH Sanierung Südostallee 223“
    / „Stahlbauarbeiten EFH Sanierung …“ mit Titel „Sanierung EFH Südostallee 223“). Plattformen wie das DÖE
    führen jedes Los als eigene Bekanntmachung unter dem Titel des Bauvorhabens (Auswertung 28.11.2026)."""
    kb = normalisieren(kurzbeschreibung)
    if not kb:
        return ""
    m = _LOS_NUMMER.search(kb)
    if m:
        return f"los {int(m.group(1))}"
    t = normalisieren(titel)
    if len(t) < 8:
        return ""
    # Titel als eigene spätere Zeile: die erste Zeile benennt das Los, auch wenn sie länger ist
    # („Fenster- und Türenarbeiten inkl. Tischlerarbeiten EFH Sanierung Südostallee 223“ / Titel-Zeile)
    zeilen = [z for z in (normalisieren(z) for z in (kurzbeschreibung or "").splitlines()) if z]
    if len(zeilen) > 1 and zeilen[0] != t and t in zeilen[1:]:
        erste = zeilen[0].split()
        if len(erste) <= LOS_ERSTE_ZEILE_HOECHSTENS_WOERTER and not _LOS_KEIN_PRAEFIX & set(erste):
            return zeilen[0]
    pos = kb.find(t)
    if pos <= 0:
        return ""
    vorsatz = kb[:pos].split()
    if not 1 <= len(vorsatz) <= LOS_PRAEFIX_HOECHSTENS_WOERTER or _LOS_KEIN_PRAEFIX & set(vorsatz):
        return ""
    return " ".join(vorsatz)


def los_konflikt(a_quelle: str, a_quell_id: str, a_los: str, b_quelle: str, b_quell_id: str, b_los: str) -> bool:
    """Zwei Bekanntmachungen mit verschiedenen Losbezeichnungen sind verschiedene Lose. Losnummern („los 2“) gelten
    über Plattformen hinweg, ein Gewerk vor dem Titel nur innerhalb einer Plattform: andere Plattformen schreiben die
    Kurzbeschreibung anders („Erfüllungsort: …“)."""
    if not a_los or not b_los or a_los == b_los or (a_quelle, a_quell_id) == (b_quelle, b_quell_id):
        return False
    return a_quelle == b_quelle or (ist_losnummer(a_los) and ist_losnummer(b_los))


def ist_losnummer(los: str) -> bool:
    return los.startswith("los ") and los[4:].isdigit()


BERLIN = ZoneInfo("Europe/Berlin")


def fristtag(frist: datetime) -> str:
    """Kalendertag der Frist in deutscher Zeit."""
    return frist.astimezone(BERLIN).strftime("%Y-%m-%d")


def fristzeit(frist: datetime | None) -> str:
    """Uhrzeit der Frist in deutscher Zeit; leer, wenn die Quelle nur das Datum liefert (00:00)."""
    if frist is None:
        return ""
    t = frist.astimezone(BERLIN).strftime("%H:%M")
    return "" if t == "00:00" else t


def fristzeit_konflikt(a: str, b: str) -> bool:
    """Zwei Fristen desselben Tages mit verschiedener Uhrzeit sind verschiedene Ausschreibungen (Lose)."""
    return bool(a and b and a != b)


# --- Kennung der Plattform ---

_KENNUNG = (
    ("cx", re.compile(r"cx[a-z0-9]{6,}")),  # cosinex, Spiegel teilen die Kennung
    ("uuid", re.compile(r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}")),
    ("nt", re.compile(r"54321-tender-[0-9a-f]+-[0-9a-f]+")),  # NetServer: Vergabevorgang (TWOID, TenderOID)
    ("ns", re.compile(r"54321-[a-z]+-[0-9a-f]+-[0-9a-f]+")),  # NetServer: Bekanntmachung
)
_AV = re.compile(r"av[0-9a-f]{6}(?:-[a-z]{1,3})?")  # aumass, auch „av2902fd-eu“
# Plattformen mit eigener Nummer oder eigenem Kürzel: Quelle → (Art, Wirt in der DÖE-Adresse, Muster des Adress-Stücks)
_KENNUNG_WIRT = {
    "evergabe-online": ("eo", "evergabe-online.de", re.compile(r"\d{5,}")),
    "evergabe": ("ev", "evergabe.de", re.compile(r"\d{5,}")),
    "dab-kommunal": ("dab", "deutsches-ausschreibungsblatt.de", re.compile(r"(?=.*\d)[a-z0-9_.-]{5,}")),
}
_LOS_IN_ADRESSE = re.compile(r"/([0-9a-f-]{36})/[^?]*\?(?:.*&)?lot=(\d+)")  # bayvebe, deutsche-evergabe: „…/<uuid>/awardnotice?lot=2“
_SUBREPORT = re.compile(r"subreport\.de/(e\d{6,})")  # nur Schutz, kein Schlüssel
_NETSERVER_VORGANG = re.compile(r"(?<![0-9a-z-])54321-tender-[0-9a-f]+-[0-9a-f]+(?![0-9a-f-])")
_BI = re.compile(r"\bbi-?medien\.de/(?:\S*/)?(d4\d{8})\b")  # B_I MEDIEN: Seite der Bekanntmachung, bei jeder Quelle
_STUECKE = re.compile(r"[/?&=#;]+")
# Arten, deren verschiedene Kennungen verschiedene Bekanntmachungen sind, wenn auch Nummer oder Titel abweichen.
# UUIDs nicht: deutsche-evergabe und DB vergeben bei jeder Neuveröffentlichung eine neue.
KENNUNG_TRENNT = frozenset({"cx", "av", "ns", "nt", "eo", "ev", "dab", "bi"})


# eForms-Quellen mit derselben Notice-ID (BT-701) als Quell-ID: Datenservice und TED (19.12.2026, crawler/ted.py). Für den Schutz gegen
# vermischte Lose zählen sie als eine Seite: gleiche Dateien, gleiche Adressen der Vergabeunterlagen.
EFORMS_QUELLEN = frozenset({"doe", "ted"})


def _eindeutige_kennung(stueck: str) -> tuple[str, str] | None:
    for art, muster in _KENNUNG:
        if muster.fullmatch(stueck):
            return art, stueck
    return None


def kennungen(a: Angaben) -> list[tuple[str, str]]:
    """(Art, Kennung) der Bekanntmachung: auf ihrer Plattform und, bei jeder Quelle, der NetServer-Vorgang aus der
    Adresse der Vergabeunterlagen („…?TWOID=54321-Tender-…“, „/unterlagen/54321-Tender-…“)."""
    ergebnis = _plattformkennungen(a)
    for k in _NETSERVER_VORGANG.findall((a.vergabeunterlagen_url or "").lower()):
        if ("nt", k) not in ergebnis:
            ergebnis.append(("nt", k))
    if bi := _BI.search((a.vergabeunterlagen_url or "").lower()):
        ergebnis.append(("bi", bi.group(1)))
    return ergebnis


def _plattformkennungen(a: Angaben) -> list[tuple[str, str]]:
    """service-bund und die kommunalen Websites führen keine eigene; bei service-bund gilt wie beim DÖE die Adresse der
    Vergabeunterlagen (Regelspülarbeiten Emmerthal, 1.12.2026: anderer Auftraggeber-Name, Frist nur als Datum)."""
    if a.quelle in EFORMS_QUELLEN or a.quelle == "service-bund":
        adresse = (a.vergabeunterlagen_url or "").strip().lower()
        if "://" not in adresse:
            return []
        wirt, _, rest = adresse.split("://", 1)[1].partition("/")
        wirt = wirt.split(":")[0]
        ergebnis = []
        for stueck in _STUECKE.split(rest):
            k = _eindeutige_kennung(stueck)
            if k is None and wirt.endswith("aumass.de") and _AV.fullmatch(stueck):
                k = ("av", stueck)
            if k is None:
                k = next(((art, stueck) for art, w, m in _KENNUNG_WIRT.values() if (wirt == w or wirt.endswith("." + w)) and m.fullmatch(stueck)), None)
            if k is not None and k not in ergebnis:
                ergebnis.append(k)
        return ergebnis
    if a.quelle.startswith("kommunal"):
        return []
    kennung = a.quell_id.strip().lower().removeprefix("vergeben-")
    if a.quelle in _KENNUNG_WIRT:
        art, _, muster = _KENNUNG_WIRT[a.quelle]
        return [(art, kennung)] if muster.fullmatch(kennung) else []
    if "aumass" in a.quelle:
        return [("av", kennung)] if _AV.fullmatch(kennung) else []
    k = _eindeutige_kennung(kennung)
    return [k] if k else []


def merkmale(a: Angaben) -> list[tuple[str, str, str, str]]:
    """(Gebiet, Kennung, Vergabenummer, Titel) für den Schutz gegen vermischte Lose. Verglichen wird nur innerhalb eines
    Gebiets: Plattformen schreiben Nummern und Titel anders als das DÖE. Liefert eine Quelle die Frist nur als Datum
    (00:00), unterscheidet die Uhrzeit ihre Lose nicht: dann trennt schon die Nummer, der Titel nicht."""
    ref = referenz(a.referenznummer)
    titel = normalisieren(vergleichstitel(a.quelle, a.titel))
    seite = "doe" if a.quelle in EFORMS_QUELLEN else "plattform"
    # aumass führt neben eigenen Bekanntmachungen Übernahmen fremder (Frist ohne Uhrzeit, keine Nummer) unter neuer
    # Kennung mit dem dortigen Titel; sie sind dieselbe Bekanntmachung und trennen nicht.
    uebernahme = seite == "plattform" and not ref and a.angebotsfrist is not None and not fristzeit(a.angebotsfrist)
    ergebnis = [(f"{seite}:{art}", k, ref, titel) for art, k in kennungen(a) if art in KENNUNG_TRENNT and not (art == "av" and uebernahme)]
    ergebnis += [("doe:sr", k, ref, titel) for k in _SUBREPORT.findall((a.vergabeunterlagen_url or "").lower()) if a.quelle in EFORMS_QUELLEN]
    los = _LOS_IN_ADRESSE.search((a.vergabeunterlagen_url or "").lower()) if a.quelle in EFORMS_QUELLEN else None
    if los:  # das DÖE führt jedes Los als eigene Bekanntmachung unter derselben Kennung
        ergebnis.append((f"los:{los.group(1)}", los.group(2), f"los {los.group(2)}", ""))
    if ref and a.angebotsfrist is not None and not fristzeit(a.angebotsfrist):
        ergebnis.append((f"tag:{a.quelle}", a.quell_id, ref, ""))
    if not (a.quelle == "plattform-aumass" and not uebernahme):  # eigene aumass-Bekanntmachung und ihre Übernahme weichen ab
        vorgang = next((k for _, k in kennungen(a)), a.quell_id)
        for art, wert in a.losangaben:
            if art == "firma":  # gegen die Organisationen des DÖE; es genügt ein gemeinsames Wort
                ergebnis.append(("firma", f"{a.quelle}/{a.quell_id}", "", wert))
                continue
            if art == "orgs":  # gemeinsame Kennung: DÖE-Meldungen trennen sich hier nicht untereinander
                ergebnis.append(("firma", "doe", "", wert))
                continue
            if art == "text":
                if fristzeit(a.angebotsfrist):
                    ergebnis.append((f"text:{a.quelle}:{fristtag(a.angebotsfrist)} {fristzeit(a.angebotsfrist)}", vorgang, "", wert))
                continue
            # Auftragnehmer und Losnummer unterscheiden auch Bekanntmachungen desselben Vorgangs
            ergebnis.append((f"{art}:{a.quelle}", a.quell_id if art in ("an", "losnr") else vorgang, wert, ""))
            if art == "an":  # die Formulare der Länderplattformen nennen dieselbe Firma: gilt über Plattformen hinweg
                ergebnis.append(("an", f"{a.quelle}/{a.quell_id}", wert, ""))
    adresse = (a.vergabeunterlagen_url or "").strip().lower()
    if a.quelle in EFORMS_QUELLEN and adresse and UUID.match((a.verfahrenskennung or "").lower()):
        # eForms: dieselbe Plattform führt sie unter verschiedenen Adressen mit verschiedener Uhrzeit am selben Tag oder
        # verschiedener Nummer. Die Verfahrens-ID allein trennt nicht (dieselbe Ausschreibung wird auch zweimal gemeldet).
        wirt = adresse.split("://", 1)[-1].split("/", 1)[0]
        if fristzeit(a.angebotsfrist):
            ergebnis.append((f"zeit:{wirt}:{fristtag(a.angebotsfrist)}", adresse, fristzeit(a.angebotsfrist), ""))
        ergebnis.append((f"nr:{wirt}", adresse, ref, ""))
        cpv = "+".join(w for art, w in a.losangaben if art == "cpv")
        if a.angebotsfrist is not None and cpv:  # Lose teilen oft einen CPV-Code (Speyer): hier trennt schon eine andere Auswahl
            ergebnis.append((f"cpvwahl:{wirt}", adresse, cpv, ""))
    return ergebnis


# --- Was Lose unter gleichem Titel und gleicher Nummer unterscheidet (29.11.2026) ---

LOS_TEXT_ZEICHEN = 6000  # so viel vom Volltext einer Vergabe wird gelesen
LOS_KURZTEXT_WOERTER = 8
_AUFTRAGNEHMER = re.compile(
    r"(?i)(?:\b(?:name und anschrift des auftragnehmers|beauftragten unternehmens|beauftragtes unternehmen|beauftr\. unternehmen)\b)\s*:?\s*"
    r"(?:1\.\s*auftragnehmer\s*:?\s*|bezeichnung\s+|name\s+)?([^\s].{2,60})"
)
_AUFTRAGNEHMER_ALLGEMEIN = frozenset("firma fa fachbetrieb bietergemeinschaft bieter arge arbeitsgemeinschaft ing dr dipl gmbh mbh die der das und keine".split())
_DOE_ORGANISATIONEN = "\n\nOrganisationen\n"  # letzter Abschnitt des eForms-Volltexts (model/eforms.py)
_LOS_IM_TEXT = re.compile(r"(?i)\blos[\s-]*(?:nr|nummer)?[.:\s]*(\d{1,3})\b(?!\.\d)")
_KURZ_ALLGEMEIN = frozenset("einer eines einem inklu zzgl sowie versc div".split())
_LEERRAUM = re.compile(r"\s+")


def _auftragnehmer(volltext: str) -> list[str]:
    """Wörter des beauftragten Unternehmens, das erste kennzeichnet es (gleiche Firma, andere Schreibweise trennt nicht)."""
    m = _AUFTRAGNEHMER.search(_LEERRAUM.sub(" ", volltext))
    if not m:
        return []
    woerter = normalisieren(m.group(1)).split()
    if woerter[:1] in (["strasse"], ["plz"], ["postanschrift"]):
        return []  # Feld leer
    return [w[:8] for w in woerter if len(w) >= 3 and w not in _AUFTRAGNEHMER_ALLGEMEIN and not w.isdigit()]


def auftragnehmer_namen(liste) -> tuple[str, ...]:
    """Namen aus der Spalte ``auftragnehmer`` (Liste von dicts) bzw. dem Modell (``Auftragnehmer``)."""
    namen = []
    for eintrag in liste or ():
        name = eintrag.get("name") if isinstance(eintrag, dict) else getattr(eintrag, "name", None)
        if name and name.strip():
            namen.append(name.strip())
    return tuple(namen)


def firmenwoerter(namen: Iterable[str]) -> frozenset[str]:
    """Kennzeichnende Wörter der beauftragten Unternehmen (ohne GmbH, Firma, Bietergemeinschaft …), auf 8 Zeichen gekürzt
    wie bei ``_auftragnehmer``."""
    return frozenset(
        w[:8] for n in namen for w in normalisieren(n).split() if len(w) >= 3 and w not in _AUFTRAGNEHMER_ALLGEMEIN and not w.isdigit()
    )


def auftragnehmer_konflikt(a: frozenset[str] | set[str], b: frozenset[str] | set[str]) -> bool:
    """Beide Seiten nennen beauftragte Unternehmen (``firmenwoerter``), aber kein gemeinsames Wort: verschiedene Aufträge."""
    return bool(a and b and not a & b)


def losangaben(
    quelle: str, quell_id: str, art: str, titel: str | None, cpv: Iterable[str] | None, leistungstext: str | None, volltext: str | None
) -> tuple[tuple[str, str], ...]:
    """Angaben, in denen sich zwei Lose *derselben* Quelle unterscheiden: (Art, Wert), mehrere Werte je Art möglich.

    * ``an``: beauftragtes Unternehmen einer Vergabe (Formulare der Länderplattformen)
    * ``firma``/``orgs``: Wörter dieses Unternehmens und Organisationen einer DÖE-Vergabe. Steht keines der Wörter bei den
      Organisationen, sind es verschiedene Aufträge (Hemau, Eislingen: eine Vergabenummer, zwei Gewerke; 29.11.2026)
    * ``losnr``: die einzige Losnummer im Leistungstext bzw. im Text der Vergabe
    * ``cpv``: CPV-Codes ohne die groben (``…000000``), die das DÖE nationalen Meldungen pauschal gibt
    * ``text``: kurzer Leistungstext einer cosinex-Ausschreibung („… im Nordwesten“/„… im Osten des Landes Brandenburg“);
      trennt nur bei gleicher Frist, sonst ist es eine Neuveröffentlichung
    * ``kurz``: Wörter eines kurzen Leistungstextes, die nicht im Titel stehen („Malerarbeiten“/„Fliesenarbeiten“)
    """
    expost = STUFE[art] == "expost"
    ergebnis: list[tuple[str, str]] = []
    vt = (volltext or "")[:LOS_TEXT_ZEICHEN]
    formular = expost and bool(vt) and quelle not in ("doe", "ted", "service-bund", "dab-kommunal", "plattform-aumass") and not quelle.startswith("kommunal")
    if formular and (namen := _auftragnehmer(vt)):
        ergebnis.append(("an", namen[0]))
        ergebnis += [("firma", w) for w in namen]
    if expost and quelle in EFORMS_QUELLEN and len(vt) < LOS_TEXT_ZEICHEN and _DOE_ORGANISATIONEN in vt:  # abgeschnitten: Firma kann fehlen
        ergebnis.append(("orgs", normalisieren(vt.rsplit(_DOE_ORGANISATIONEN, 1)[1])))
    if quelle == "plattform-aumass":
        text = ""  # aumass: Beschreibung je Übernahme verschieden aufgebaut
    else:
        text = (leistungstext or "")[:LOS_TEXT_ZEICHEN]
    nummern = {int(n) for n in _LOS_IM_TEXT.findall(vt if formular else text)}
    if len(nummern) == 1:
        ergebnis.append(("losnr", f"los {nummern.pop()}"))
    codes = {re.sub(r"\D", "", c)[:8] for c in cpv or ()}
    ergebnis += [("cpv", c) for c in sorted(codes) if len(c) == 8 and not c.endswith("000000")]
    if not expost and _KENNUNG[0][1].fullmatch(quell_id.lower()) and 0 < len(text) <= 600:
        ergebnis.append(("text", normalisieren(text)))
    woerter = normalisieren(text).split() if len(text) <= 160 else []
    if 0 < len(woerter) <= LOS_KURZTEXT_WOERTER:
        im_titel = {w[:5] for w in normalisieren(titel).split()}
        ergebnis += [("kurz", w[:5]) for w in woerter if len(w) >= 4 and not w.isdigit() and w[:5] not in im_titel and w[:5] not in _KURZ_ALLGEMEIN]
    return tuple(dict.fromkeys(ergebnis))


def _plz(wert: str | None) -> str:
    plz = re.sub(r"\D", "", wert or "")
    return plz if len(plz) == 5 else ""


# Quellen, die an den Titel den Erfüllungsort hängen (plattform-aumass: „…, (DE40C)“, „…, 71032 Böblingen“,
# „…, 44139 Dortmund (DEA52)“, „…, Dortmund (DEA52)“); andere Plattformen führen denselben Titel ohne Anhang
TITEL_ORTSANHANG_QUELLEN = frozenset({"plattform-aumass"})
_NUTS = r"\((?:DE[0-9A-Z]{0,3}|Extra-Regio NUTS \d)\)"
_ORTSANHANG = re.compile(
    rf",\s*(?:{_NUTS}"                              # „, (DE212)“
    rf"|\d{{5}}\s[^,]{{1,80}}?(?:\s{_NUTS})?"        # „, 71032 Böblingen“, „, 44139 Dortmund (DEA52)“
    rf"|[^,]{{1,60}}\s{_NUTS})\s*$"                  # „, Dortmund (DEA52)“
)

# SWG Schweinfurt (kommunal-contao, 20.12.2026): „<Maßnahme> - <Gewerk> – <Straße>, Schweinfurt“; RIB führt dieselben Verfahren mit
# gleicher Frist und gleichem Auftraggeber nur unter dem Gewerk
_SWG_TITEL = re.compile(r"^.* - (?P<gewerk>.+?) – .*\bSchweinfurt$")


def vergleichstitel(quelle: str, titel: str | None) -> str | None:
    """Titel für die Schlüssel: bei ``TITEL_ORTSANHANG_QUELLEN`` ohne angehängten Erfüllungsort. Die Anzeige behält den
    Titel der Seite. Messung 28.11.2026: 2.214 von 3.282 aumass-Titeln mit PLZ und Ort, 336 nur mit NUTS-Code."""
    if quelle == "kommunal-contao" and titel and (m := _SWG_TITEL.match(titel)):
        return m["gewerk"]
    if not titel or quelle not in TITEL_ORTSANHANG_QUELLEN:
        return titel
    kurz = _ORTSANHANG.sub("", titel).strip()
    return kurz if len(kurz) >= 8 else titel


def _grundschluessel(a: Angaben, praefix: str) -> list[tuple[str, str]]:
    auftraggeber = normalisieren(a.auftraggeber_name)
    ref = referenz(a.referenznummer)
    plz = _plz(a.auftraggeber_plz)
    schluessel: list[tuple[str, str]] = [("adresse", _kuerzen(f"adr:{praefix}{art}|{k}")) for art, k in kennungen(a)]
    if praefix and a.quelle in EFORMS_QUELLEN and UUID.match(nid := notice_id(a.quell_id)):
        # dieselbe Bekanntmachung bei TED und später doch noch beim Datenservice (19.12.2026); fürs Verfahren gilt ``bekanntmachung``
        schluessel.append(("adresse", _kuerzen(f"adr:{praefix}nid|{nid}")))
    if ted := ted_schluessel(a.ted_nummer):
        # dieselbe Bekanntmachung im Amtsblatt der EU: TED-Zeile, DÖE-Zeile mit nachgetragener Nummer und die Plattform, die sie nennt
        # oder der ``ted_abgleich`` sie zugeordnet hat (22.12.2026)
        schluessel.append(("adresse", _kuerzen(f"adr:{praefix}ted|{ted}")))
    if ref and auftraggeber:
        schluessel.append(("referenz", _kuerzen(f"ref:{praefix}{ref}|{auftraggeber}")))
    if len(ref) >= REFERENZ_PLZ_MINDESTLAENGE and plz:
        schluessel.append(("referenz_plz", _kuerzen(f"rp:{praefix}{ref}|{plz}")))
    titel = normalisieren(vergleichstitel(a.quelle, a.titel))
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
    if a.angebotsfrist and titel and auftraggeber and praefix:
        # Quellen mit Frist nur als Datum (service-bund, aumass, HAD: 00:00); verbindet nur, wenn höchstens eine Seite
        # eine Uhrzeit hat (verbund.FRISTTAG_ARTEN, ``fristzeit_konflikt``)
        schluessel.append(("titel_fristtag", _kuerzen(f"td:{praefix}{titel}|{fristtag(a.angebotsfrist)}|{auftraggeber}")))
    if titel and praefix and (ref or a.angebotsfrist):
        # dasselbe Los auf mehreren Plattformen; verbindet vor den Schlüsseln, unter denen auch andere Lose liegen (verbund.RANG)
        tag = fristtag(a.angebotsfrist) if a.angebotsfrist else ""  # beide Bezüge: Übernahmen fehlt oft die Nummer
        je: dict[str, list[str]] = {}
        for art, wert in a.losangaben:
            if art in ("text", "firma", "orgs"):
                continue
            je.setdefault("los" if art in ("an", "losnr") else art, []).append(wert)
        for art, werte in je.items():
            if art != "kurz" or a.angebotsfrist:
                schluessel += [(x, _kuerzen(f"la:{praefix}{titel}|{b}|{art}|{','.join(werte)}")) for x, b in (("los_angabe", ref), ("los_angabe_tag", tag)) if b]
    if a.losbezeichnung and titel and praefix and (a.angebotsfrist or ref):
        # verbindet dasselbe Los, wenn die Titel-Schlüssel wegen anderer Lose der Plattform nicht verbinden (verbund.LOS_ARTEN)
        frist = a.angebotsfrist.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M") if a.angebotsfrist else ""
        schluessel.append(("titel_los", _kuerzen(f"tlos:{praefix}{titel}|{frist}|{ref}|{a.losbezeichnung}")))
    if praefix and (vtag := vergabetag_schluessel(a)):
        # Vergaben ohne gemeinsame Nummer und ohne Frist; nur mit Prüfung von Quelle und Auftragnehmer (verbund.VTAG_ARTEN)
        schluessel.append(("titel_vtag", vtag))
    if praefix and (vortag := vortag_schluessel(a)):
        # dieselbe Vergabe, die das DÖE einen Tag nach der Plattform veröffentlicht (``VORTAG_QUELLEN``, verbund.VTAG_ARTEN)
        schluessel.append(("titel_vortag", vortag))
    if praefix:
        schluessel += kurztitel_schluessel(a)
        # ohne Auftraggeber im Schlüssel, nur mit Prüfung der Kennwörter (verbund.PRUEF_ARTEN, LOSE_ARTEN; 23.12.2026)
        schluessel += lose_schluessel(a)
    return schluessel


_TED_NUMMER = re.compile(r"^0*(\d{1,8})-(\d{4})$")


def ted_schluessel(nummer: str | None) -> str:
    """„00868284-2026“ → „868284-2026“; leer, wenn es keine TED-Veröffentlichungsnummer ist."""
    m = _TED_NUMMER.match((nummer or "").strip())
    return f"{m.group(1)}-{m.group(2)}" if m else ""


def nach_tag_verbindbar(a: Angaben) -> bool:
    """Bekanntmachung, die ``titel_vtag``/``titel_vortag`` tragen kann: jede Vergabe, dazu Vorinformationen und Ausschreibungen
    *ohne* Angebotsfrist. Untersuchung 22.12.2026: von 11.645 Zeilen ohne Gruppe waren 238 Vorinformationen und Ausschreibungen
    ohne Frist (service.bund 142 + 57, DÖE 24), deren Gegenstück gleicher Stufe bei genau einer anderen Quelle mit gleichem Titel,
    Auftraggeber und Bezugstag (± 1 Tag) stand; ohne Frist und ohne gemeinsame Nummer gab es für sie keinen Schlüssel. Mit Frist
    tragen ``titel_frist``/``titel_fristtag``; die Stufe steht im Schlüssel, Vorinformation und Ausschreibung bleiben getrennt."""
    if a.bekanntmachungsart == "vergabebekanntmachung":
        return True
    return a.bekanntmachungsart in ("vorinformation", "auftragsbekanntmachung") and a.angebotsfrist is None


def vergabetag_schluessel(a: Angaben) -> str | None:
    """Schlüssel ``titel_vtag`` einer Vergabebekanntmachung (oder einer Vorinformation bzw. Ausschreibung ohne Frist,
    ``nach_tag_verbindbar``): Titel + Tag der Veröffentlichung laut Quelle (deutsche Zeit) + Auftraggeber; None ohne
    Veröffentlichungsdatum, ohne Auftraggeber oder bei nicht kennzeichnendem Titel („Bauleistungen“)."""
    if not nach_tag_verbindbar(a) or a.veroeffentlicht_am is None:
        return None
    titel = normalisieren(vergleichstitel(a.quelle, a.titel))
    auftraggeber = normalisieren(a.auftraggeber_name)
    if not auftraggeber or not titel_kennzeichnend(titel):
        return None
    return _kuerzen(f"tv:{STUFE[a.bekanntmachungsart]}:{titel}|{fristtag(a.veroeffentlicht_am)}|{auftraggeber}")


# Das DÖE veröffentlicht eine Vergabe meist einen Tag nach der Plattform, von der sie stammt. Messung 10.12.2026 über 62.951 Vergaben
# mit Veröffentlichungsdatum (gleicher Titel und Auftraggeber, DÖE gegen andere Quelle): 19.030 Zeilenpaare mit DÖE einen Tag später,
# 5.441 am selben Tag, 185 einen Tag früher; Paare ohne DÖE nur 24 mit einem Tag Abstand. Stichprobe 60 Paare (meist service.bund,
# daneben NetServer-Plattformen, bayvebe, HAD): alle dieselbe Vergabe, wo beide Seiten einen Auftragnehmer nennen, derselbe.
VORTAG_QUELLEN = frozenset({"doe"})
# Wörter, die Vergabe-Titel ohne Gegenstand bilden („Vergebener Auftrag gemäß § 30 (1) UVgO“, Hessen): zählen für ``titel_vortag``
# nicht zum kennzeichnenden Titel
_VERGABE_FLOSKEL = frozenset("vergebener vergebene vergebenen auftrag auftraege gemaess nach uvgo vob vgv vol abs ziff satz ex post vergabe "
                             "vergaben bekanntmachung bekanntgabe zuschlag ergebnis information ueber".split())


def bezugstag(a: Angaben) -> date | None:
    """Tag der Veröffentlichung laut Quelle (deutsche Zeit), beim DÖE der Vortag (``VORTAG_QUELLEN``)."""
    if a.veroeffentlicht_am is None:
        return None
    tag = a.veroeffentlicht_am.astimezone(BERLIN).date()
    return tag - timedelta(days=1) if a.quelle in VORTAG_QUELLEN else tag


def vortag_teile(a: Angaben) -> tuple[str, str, date] | None:
    """(Titel, Auftraggeber, Bezugstag) für ``titel_vortag``; None wie bei ``vergabetag_schluessel`` und bei Titeln, die ohne
    Floskeln („Vergebener Auftrag gemäß …“) nicht kennzeichnend sind."""
    if not nach_tag_verbindbar(a) or a.veroeffentlicht_am is None:
        return None
    titel = normalisieren(vergleichstitel(a.quelle, a.titel))
    auftraggeber = normalisieren(a.auftraggeber_name)
    gegenstand = " ".join(w for w in titel.split() if w not in _VERGABE_FLOSKEL and not w.isdigit())
    if not auftraggeber or not titel_kennzeichnend(titel) or not titel_kennzeichnend(gegenstand):
        return None
    return titel, auftraggeber, bezugstag(a)


def vortag_schluessel(a: Angaben) -> str | None:
    """Schlüssel ``titel_vortag``: Titel + Bezugstag (``bezugstag``) + Auftraggeber. Die DÖE-Vergabe vom 25.11. trägt denselben wie die
    Vergabe der Plattform vom 24.11.; am selben Tag verbindet schon ``titel_vtag``."""
    teile = vortag_teile(a)
    if teile is None:
        return None
    titel, auftraggeber, tag = teile
    return _kuerzen(f"tv1:{STUFE[a.bekanntmachungsart]}:{titel}|{tag.isoformat()}|{auftraggeber}")


VORTAG_FENSTER = 1  # Tage um den Bezugstag, in denen eine Quelle den Titel nur einmal führen darf


def vortag_mehrdeutig(tag: date, eintraege: Iterable[tuple[date, str, str]]) -> bool:
    """Führt eine Quelle den Titel (desselben Auftraggebers) mit Bezugstag bis ``VORTAG_FENSTER`` Tage um ``tag`` mehrfach?
    ``eintraege``: (Bezugstag, Quelle, Quell-ID). Dann ist nicht sicher, welche Vergabe zu welcher gehört (Serienvergaben,
    Lose an Folgetagen: Markt Meitingen „Energetische Sanierung … Rathaus“ im DÖE an sieben Tagen); der Schlüssel verbindet nichts."""
    je: dict[str, set[str]] = {}
    for t, quelle, quell_id in eintraege:
        if abs((t - tag).days) <= VORTAG_FENSTER:
            je.setdefault(quelle, set()).add(quell_id)
    return any(len(ids) > 1 for ids in je.values())


KURZTITEL_FENSTER = 14  # Tage um die Vergabe, in denen eine Quelle einen kurzen Titel nur einmal führen darf
# Titel, die auch einmalig keinen Gegenstand nennen („Bauleistungen“, „Ausführung von Bauleistungen“)
_GEGENSTAND_ALLGEMEIN = frozenset("ausfuehrung bauauftrag bauauftraege bauleistung bauleistungen bauarbeiten dienstleistung dienstleistungen "
                                  "dienstleistungsauftrag lieferung lieferungen lieferauftrag lieferleistung lieferleistungen leistung leistungen "
                                  "freihaendige freihaendigen beschraenkte beschraenkten ausschreibung verhandlungsvergabe direktauftrag "
                                  "auftragsvergabe vergabeinformation auftragsbekanntmachung vergabebekanntmachung vergabeergebnis expost eine einer eines "
                                  "oeffentliche oeffentlichen teilnahmewettbewerb ohne nummer".split())


def kurztitel_teile(a: Angaben) -> tuple[str, str, date] | None:
    """(Titel, Auftraggeber, Tag der Veröffentlichung laut Quelle) für ``kurz_vtag``/``kurz_vortag``; None, wenn der Titel
    schon für ``titel_vortag`` genügt oder gar keinen Gegenstand nennt."""
    if a.bekanntmachungsart != "vergabebekanntmachung" or a.veroeffentlicht_am is None or vortag_teile(a) is not None:
        return None
    titel = normalisieren(vergleichstitel(a.quelle, a.titel))
    auftraggeber = normalisieren(a.auftraggeber_name)
    gegenstand = [w for w in titel.split() if len(w) >= 4 and w.isalpha() and w not in _VERGABE_FLOSKEL | _GEGENSTAND_ALLGEMEIN | ALLGEMEINE_WOERTER]
    if not auftraggeber or not gegenstand:
        return None
    return titel, auftraggeber, a.veroeffentlicht_am.astimezone(BERLIN).date()


def kurztitel_schluessel(a: Angaben) -> list[tuple[str, str]]:
    teile = kurztitel_teile(a)
    if teile is None:
        return []
    titel, auftraggeber, tag = teile
    return [
        (art, _kuerzen(f"{kuerzel}:{STUFE[a.bekanntmachungsart]}:{titel}|{t.isoformat()}|{auftraggeber}"))
        for art, kuerzel, t in (("kurz_vtag", "tvk", tag), ("kurz_vortag", "tv1k", bezugstag(a)))
    ]


def lose_teile(a: Angaben) -> tuple[str, date] | None:
    """(Titel, Tag der Veröffentlichung laut Quelle) für ``lose_vtag``/``lose_vortag``: wie ``titel_vtag``, aber ohne den
    Auftraggeber im Schlüssel. Abgleich 23.12.2026: service.bund nennt die Stelle anders als die Plattform („Stadt Offenburg
    Bauservice“ / „Stadt Offenburg, Fachbereich Bauservice, Zentrale Vergabestelle“, „Vermögens- und Hochbauverwaltung
    Baden-Württemberg“ / „Staatl. Hochbauamt Schwäbisch Hall“); 665 Paare mit gleichem Titel waren getrennt, 241 davon mit
    Veröffentlichung am selben Tag ± 1. Verbindet nur Auftraggeber mit gemeinsamem Kennwort (``verbund.PRUEF_ARTEN``), wenn jede
    Quelle den Titel bis ``KURZTITEL_FENSTER`` Tage um den Tag nur einmal führt (``lose_mehrdeutig``) und die Auftragnehmer passen."""
    if not nach_tag_verbindbar(a) or a.veroeffentlicht_am is None or not kennwoerter(a.auftraggeber_name):
        return None
    titel = normalisieren(vergleichstitel(a.quelle, a.titel))
    gegenstand = [w for w in titel.split() if len(w) >= 4 and w.isalpha() and w not in _VERGABE_FLOSKEL | _GEGENSTAND_ALLGEMEIN | ALLGEMEINE_WOERTER]
    if not gegenstand:
        return None
    return titel, a.veroeffentlicht_am.astimezone(BERLIN).date()


def lose_schluessel(a: Angaben) -> list[tuple[str, str]]:
    teile = lose_teile(a)
    if teile is None:
        return []
    titel, tag = teile
    return [
        (art, _kuerzen(f"{kuerzel}:{STUFE[a.bekanntmachungsart]}:{titel}|{t.isoformat()}"))
        for art, kuerzel, t in (("lose_vtag", "tvl", tag), ("lose_vortag", "tvl1", bezugstag(a)))
    ]


def lose_mehrdeutig(tag: date, eintraege: Iterable[tuple[date, str, str]]) -> bool:
    """Führt eine Quelle den Titel (gleich welcher Auftraggeber) bis ``KURZTITEL_FENSTER`` Tage um ``tag`` mehrfach?"""
    return kurztitel_mehrdeutig(tag, eintraege)


def kurztitel_mehrdeutig(tag: date, eintraege: Iterable[tuple[date, str, str]]) -> bool:
    """Führt eine Quelle den kurzen Titel (desselben Auftraggebers) bis ``KURZTITEL_FENSTER`` Tage um ``tag`` mehrfach?
    ``eintraege``: (Tag der Veröffentlichung, Quelle, Quell-ID)."""
    je: dict[str, set[str]] = {}
    for t, quelle, quell_id in eintraege:
        if abs((t - tag).days) <= KURZTITEL_FENSTER:
            je.setdefault(quelle, set()).add(quell_id)
    return any(len(ids) > 1 for ids in je.values())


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
