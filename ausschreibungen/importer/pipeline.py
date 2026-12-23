"""Server-Import und Reparse (GOAL.md Abschnitt 7, Phase 6).

Import (``importieren``): Rohdateien unter ``raw/incoming/<kennung>/<JJJJ-MM-TT>/<Datei>`` →
Parser der Plattform (``quellen.py``) → Modell → Versions- und Dublettenabgleich → Datenbank →
Datei nach ``raw/archive/<kennung>/<JJJJ-MM-TT>/``. Jede Datei ist eine eigene Transaktion; die
Datei wandert erst nach dem Commit ins Archiv, ein Abbruch lässt sie im Eingang.

Erkennung je Datei (Idempotenz, Abschnitt 6):

1. Gleicher Inhalts-Hash unter derselben Quelle schon in der Datenbank → ``uebersprungen``
   (Datei wandert trotzdem ins Archiv).
2. Sonst parsen. (quelle, quell_id) unbekannt → ``neu``. Bekannt → ``version``: Die Version
   aus der Datei bleibt, wenn sie noch frei ist (eForms-Versionsnummer); ist sie belegt (anderer
   Inhalt unter gleicher Nummer, z. B. nachträglich korrigierter Export), wird die nächste freie
   Nummer vergeben. Eine Berichtigung, deren ``original_nr`` auf eine andere bekannte Quell-ID
   derselben Plattform zeigt, wird dieser Bekanntmachung als nächste Version zugeordnet
   (``quell_id`` = Original, ``quell_url`` bleibt die der Berichtigung). Quell-IDs über der
   Spaltenbreite (Adressen von Kommunal-Seiten) werden vorher gleichbleibend gekürzt
   (``quell_id_kuerzen``).
3. Gruppe und Verfahren (``gruppen.py``, ``verbund.py``): Eine weitere Version einer schon bekannten
   Bekanntmachung bleibt in der Gruppe ihrer Vorgängerin (Berichtigungen bleiben beim Verfahren, auch
   wenn sich Frist oder Titel ändern). Dazu alle Schlüssel (Referenznummer + Auftraggeber,
   Referenznummer + PLZ, Titel + Frist + Auftraggeber, je Stufe); berühren sie mehrere Gruppen, werden
   diese zusammengelegt. Ohne Schlüssel keine Gruppe. Kommt in einer Gruppe eine zweite (quelle,
   quell_id) hinzu, zählt das als ``verknuepft``. Ebenso das Verfahren (Vorinformation → Ausschreibung
   → Vergabe), zusätzlich über die eForms-Verfahrens-ID.
4. Parse- oder Validierungsfehler → ``fehler``: kein Datensatz, Datei wandert ins Archiv
   (Grundlage für Reparse nach Parser- oder Schemaänderung), Eintrag in den Fehlerbeispielen
   des Laufs und eine ``warnung`` (Art ``import``).
5. Quellenfehler (13.11.2026): Nennt die Bekanntmachung selbst keinen Auftraggeber (z. B.
   vergebene Aufträge von sbvpbw, die nur den Auftragnehmer nennen) oder seit 04.12.2026 keinen Titel
   (service.bund-Eintrag mit leerer Überschrift), scheitert die Validierung
   genauso – kein Datensatz, die Pflichtfelder bleiben Pflicht. Gezählt wird das aber getrennt
   (``quellenfehler``, Beispiele in ``details``, Hinweis der Stufe ``info``) und setzt den Lauf
   nicht auf ``fehler``. Ausnahme: Häufen sich die Fälle bei einer Plattform (mehr als
   ``QUELLENFEHLER_MIN`` und mehr als ``QUELLENFEHLER_ANTEIL`` ihrer Dateien), ist eher der
   Parser kaputt als die Quelle – dann ``fehler`` wie bisher.

Volltext (``volltext.py``, Schritt 2, 10.11.2026): Begleitdateien ``<quell_id>.bekanntmachung-<n>.pdf``
sind keine Bekanntmachungen; ihr Text wird Volltext der Bekanntmachung mit dieser Quell-ID (beim
Parsen der Bekanntmachung und beim Verarbeiten der Begleitdatei, unabhängig von der Reihenfolge).
Am Ende jedes Laufs übernehmen deutsche-evergabe und dtvp ohne eigenen Volltext den
eForms-Volltext des Datenservice.

Reparse (``reparsen``): dieselbe Verarbeitung über ``raw/archive/`` (gesamt oder eine Plattform),
ohne Dateien zu bewegen. Eine Datei, deren Hash in der Datenbank steht, ersetzt die geparsten
Felder *derselben Zeile* (Version und Quell-ID bleiben, Gruppe wird neu bestimmt); eine Datei
ohne Zeile (früherer Fehler) wird wie beim Import eingefügt.

Laufprotokoll: ``laufprotokoll`` mit art ``import``, modus ``incoming`` bzw. ``reparse``;
verarbeitet, neu, geaendert (= neue Versionen), verknuepft, fehler; ``details`` mit
übersprungen, aktualisiert, Dauer, Zahlen je Quelle und bis zu 50 Fehlerbeispielen.
"""

from __future__ import annotations

import hashlib
import os
import re
import time
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field, replace
from datetime import datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

from pydantic import ValidationError
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ausschreibungen.categories.katalog import standard_katalog
from ausschreibungen.categories.zuordnung import fuer_modell
from ausschreibungen.importer.leistung import leistungstext_ermitteln
from ausschreibungen.crawler import begleit
from ausschreibungen.crawler.ablage import datenverzeichnis, ordner_tag
from ausschreibungen.config import region_bundesland
from ausschreibungen.crawler.kommunal_ceasy import art_nach_dokument
from ausschreibungen.crawler.kommunal_links import FAMILIEN as KOMMUNAL_FAMILIEN
from ausschreibungen.geo import bundesland_aus_plz
from ausschreibungen.importer import ausgeschlossen, felder, quellen, service_bund_alt, ted_nummern, verbund, verschoben, volltext, zuschlag
from . import titel as titel_modul
from ausschreibungen.importer.gruppen import Angaben
from ausschreibungen.importer import frist
from ausschreibungen.messung import Lastmesser
from ausschreibungen.model import db, eforms
from ausschreibungen.model.schema import Adresse, Bekanntmachung
from ausschreibungen.model.tabellen import (
    BekanntmachungZeile,
    LaufprotokollZeile,
    WarnungZeile,
    _plz_ort,
    eu_status_setzen,
    zeile_aus_modell,
)

BERLIN = ZoneInfo("Europe/Berlin")
FEHLERBEISPIELE_MAX = 50
NICHT_IMPORTIEREN = frozenset({"_logs"})
ABRUFTAG = "abruftag"  # veroeffentlicht_herkunft: Ordnertag verworfen (importer/datum.py)
# Quellenfehler: fehlendes Pflichtfeld, das die Quelle selbst nicht angibt (Feld → Bezeichnung)
# 04.12.2026: auch der Titel (service.bund SIB: Eintrag mit leerer Überschrift und „Zur Ausschreibung ''“ schon in der Quelle)
QUELLENFEHLER_FELDER = {"auftraggeber_name": "ohne Auftraggeber", "titel": "ohne Titel"}
QUELLENFEHLER_MIN = 5  # bis zu so vielen je Plattform und Lauf nie auffällig
QUELLENFEHLER_ANTEIL = 0.05  # darüber hinaus auffällig ab diesem Anteil an den Dateien der Plattform
DATEI_ARTEN = ("neu", "version", "aktualisiert", "uebersprungen", "fehler", "quellenfehler")
# Spaltenbreite von quell_id/original_nr; SQLite (Tests) prüft sie nicht, PostgreSQL lehnt längere Werte ab
QUELL_ID_HOECHSTENS = BekanntmachungZeile.__table__.c.quell_id.type.length


def quell_id_kuerzen(quell_id: str | None) -> str | None:
    """Quell-ID für die Datenbank: Bis ``QUELL_ID_HOECHSTENS`` Zeichen unverändert; längere (Adressen von
    Kommunal-Seiten mit über 255 Zeichen, Import #1164 am 18.11.2026: 369 Dateien abgelehnt) werden gekürzt und mit
    einer Prüfsumme der ganzen Quell-ID eindeutig gemacht. Gleiche Eingabe ergibt immer dieselbe Kürzung, sodass
    Versionen derselben Bekanntmachung zusammenbleiben; die volle Adresse steht weiter in ``quell_url``."""
    if quell_id is None or len(quell_id) <= QUELL_ID_HOECHSTENS:
        return quell_id
    pruefsumme = hashlib.sha256(quell_id.encode("utf-8")).hexdigest()[:16]
    return f"{quell_id[:QUELL_ID_HOECHSTENS - 17]}-{pruefsumme}"


# Parser, die schon beim Lesen merken, dass die Quelle keinen Auftraggeber bzw. Titel nennt (Staatsanzeiger 660989 im
# Import #7828 vom 08.12.2026: ein einzelner solcher Fall setzte den ganzen Import auf „fehler“)
# Import #8133 vom 09.12.2026: service.bund tender/6232, Detailseite ohne Titel – ebenso nur ein Mangel der Quelle
QUELLENFEHLER_TEXTE = ((re.compile(r"\bkein(?:en)? Auftraggeber\b"), "ohne Auftraggeber"), (re.compile(r"\bohne Titel\b"), "ohne Titel"),
                       (re.compile(r"\bohne Ausschreibung \(keine Detailseite\?\)"), "ohne Ausschreibung"))


def quellenfehler(fehler: Exception) -> str | None:
    """Bezeichnung, wenn ``fehler`` nur fehlende Angaben der Quelle meldet (siehe Punkt 5 oben), sonst None."""
    if type(fehler) is ValueError:
        return next((name for muster, name in QUELLENFEHLER_TEXTE if muster.search(str(fehler))), None)
    if not isinstance(fehler, ValidationError):
        return None
    meldungen = fehler.errors()
    felder = {tuple(m["loc"]) for m in meldungen}
    # fehlt ganz (missing) oder kam leer aus der Quelle (Prüfung „darf nicht leer sein“, z. B. leerer eForms-Name)
    leer = all(m["type"] == "missing" or (m["type"] == "value_error" and isinstance(m.get("input"), str) and not m["input"].strip()) for m in meldungen)
    if meldungen and leer and all(len(f) == 1 and f[0] in QUELLENFEHLER_FELDER for f in felder):
        return ", ".join(QUELLENFEHLER_FELDER[f[0]] for f in sorted(felder))
    return None

Melden = Callable[[str], None]


@dataclass
class Ergebnis:
    lauf_id: int
    modus: str
    verarbeitet: int = 0
    neu: int = 0
    neue_versionen: int = 0
    verknuepft: int = 0
    uebersprungen: int = 0
    aktualisiert: int = 0
    fehler: int = 0
    quellenfehler: int = 0  # Pflichtangabe fehlt schon in der Quelle (Punkt 5): kein Datensatz, kein Fehlerstatus
    quellenfehlerbeispiele: list[dict] = field(default_factory=list)
    begleitdateien: int = 0  # Bekanntmachungs-PDFs und Verfahrensangaben (kein eigener Datensatz)
    volltext_uebernommen: dict[str, int] = field(default_factory=dict)  # vom Datenservice, je Plattform
    auftragnehmer_uebernommen: dict[str, int] = field(default_factory=dict)  # Zuschlag über den Deeplink (zuschlag.py), je Ziel
    ted_nummern: int = 0  # TED-Nummern an doe-Zeilen nachgetragen (ted_nummern.py)
    dauer_s: float = 0.0
    je_quelle: dict[str, dict[str, int]] = field(default_factory=dict)
    fehlerbeispiele: list[dict] = field(default_factory=list)
    nicht_bewegt: int = 0  # Dateien ohne Parser bleiben im Eingang
    last: dict | None = None  # CPU/RAM des Servers während des Laufs (Phase 12, messung.py)

    @property
    def status(self) -> str:
        return "ok" if self.fehler == 0 and self.nicht_bewegt == 0 and not self.quellenfehler_auffaellig() else "fehler"

    def quellenfehler_auffaellig(self) -> list[str]:
        """Plattformen, bei denen die Quellenfehler über ``QUELLENFEHLER_MIN`` und ``QUELLENFEHLER_ANTEIL`` liegen."""
        auffaellig = []
        for quelle, zahlen in sorted(self.je_quelle.items()):
            anzahl = zahlen.get("quellenfehler", 0)
            dateien = sum(zahlen.get(art, 0) for art in DATEI_ARTEN)
            if anzahl > QUELLENFEHLER_MIN and anzahl > QUELLENFEHLER_ANTEIL * dateien:
                auffaellig.append(quelle)
        return auffaellig

    def zaehlen(self, quelle: str, art: str) -> None:
        self.je_quelle.setdefault(quelle, {})
        self.je_quelle[quelle][art] = self.je_quelle[quelle].get(art, 0) + 1

    def details(self) -> dict:
        return {
            "uebersprungen": self.uebersprungen,
            "aktualisiert": self.aktualisiert,
            "begleitdateien": self.begleitdateien,
            "volltext_uebernommen": self.volltext_uebernommen,
            "auftragnehmer_uebernommen": self.auftragnehmer_uebernommen,
            "ted_nummern": self.ted_nummern,
            "nicht_bewegt": self.nicht_bewegt,
            "dauer_s": round(self.dauer_s, 1),
            "last": self.last,
            "je_quelle": self.je_quelle,
            "fehlerbeispiele": self.fehlerbeispiele,
            "quellenfehler": self.quellenfehler,
            "quellenfehlerbeispiele": self.quellenfehlerbeispiele,
        }


def datei_hash(pfad: Path) -> str:
    h = hashlib.sha256()
    with pfad.open("rb") as datei:
        for block in iter(lambda: datei.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def rohdateien(wurzel: Path, kennung: str | None = None) -> Iterator[Path]:
    """Alle Rohdateien unter ``wurzel/<kennung>/<Tag>/``, sortiert; ``_logs``, versteckte und
    unfertige Dateien (``.part``, rsync-Temporärdateien ``.name.XXXX``) werden übersprungen."""
    if not wurzel.is_dir():
        return
    ordner = sorted(p for p in wurzel.iterdir() if p.is_dir() and p.name not in NICHT_IMPORTIEREN and not p.name.startswith("."))
    for quelle in ordner:
        if kennung and quelle.name != kennung:
            continue
        for pfad in sorted(quelle.rglob("*")):
            if pfad.is_file() and not pfad.name.startswith(".") and not pfad.name.endswith(".part"):
                yield pfad


def _veroeffentlicht_aus_pfad(relativ: Path) -> datetime | None:
    if len(relativ.parts) >= 3:
        try:
            tag, ohne_datum = ordner_tag(relativ.parts[1])
        except ValueError:
            return None
        if ohne_datum:  # „2026-11-28_eingang“: die Quelle nennt kein Datum, der Ordner ist der Abruftag
            return None
        return datetime.combine(tag, datetime.min.time(), tzinfo=BERLIN)
    return None


def _abgerufen_am(pfad: Path) -> datetime:
    # rsync -a erhält die Änderungszeit des Notebooks = Zeitpunkt des Abrufs.
    return datetime.fromtimestamp(pfad.stat().st_mtime, tz=timezone.utc)


# --- Einordnen in Versionen und Gruppen --------------------------------------------------------


def _versionen(sitzung: Session, quelle: str, quell_id: str) -> list[int]:
    return list(sitzung.scalars(select(BekanntmachungZeile.version).where(BekanntmachungZeile.quelle == quelle, BekanntmachungZeile.quell_id == quell_id)))


def einordnen(sitzung: Session, modell: Bekanntmachung) -> tuple[Bekanntmachung, str]:
    """Bestimmt Quell-ID und Version für eine neue Zeile; liefert (Modell, 'neu' | 'version')."""
    ziel_id = modell.quell_id
    if modell.original_nr and modell.original_nr != modell.quell_id and _versionen(sitzung, modell.quelle, modell.original_nr):
        ziel_id = modell.original_nr
    belegt = _versionen(sitzung, modell.quelle, ziel_id)
    if not belegt:
        return modell, "neu"
    if ziel_id == modell.quell_id and modell.version not in belegt:
        return modell, "version"
    neu = Bekanntmachung.model_validate(modell.model_dump(mode="json") | {"quell_id": ziel_id, "version": max(belegt) + 1})
    return neu, "version"


def gruppe_zuordnen(sitzung: Session, zeile: BekanntmachungZeile, modell: Bekanntmachung, jetzt: datetime) -> bool:
    """Setzt ``zeile.gruppe_id`` und ``zeile.verfahren_id`` (``verbund.py``); True, wenn dadurch eine weitere
    (quelle, quell_id) in einer bestehenden Gruppe verknüpft wurde. Versionen derselben Bekanntmachung bleiben
    zusammen, auch wenn eine Berichtigung Frist oder Titel geändert hat; berühren die Schlüssel mehrere Gruppen,
    werden sie zusammengelegt."""
    angaben = Angaben.aus(modell, plz=_plz_ort(modell)[0])
    if zeile.ted_nummer and not angaben.ted_nummer:
        angaben = replace(angaben, ted_nummer=zeile.ted_nummer)  # nachgetragen (``ted_nummern``, ``ted_abgleich``)
    return verbund.zuordnen(sitzung, zeile, angaben, jetzt)


def _felder_uebertragen(zeile: BekanntmachungZeile, modell: Bekanntmachung) -> None:
    frisch = zeile_aus_modell(modell, importiert_am=zeile.importiert_am)
    if zeile.ted_nummer and not frisch.ted_nummer and frisch.eu is not False:
        # aus der Trefferliste von TED nachgetragen (``ted_nummern.py``); die Rohdatei selbst nennt sie nicht
        frisch.ted_nummer = zeile.ted_nummer
        frisch.felder = frisch.felder | {"ted_nummer": zeile.ted_nummer}
        eu_status_setzen(frisch)
    for spalte in BekanntmachungZeile.__table__.columns:
        if spalte.name in ("id", "importiert_am", "gruppe_id", "verfahren_id", "rohdatei", "eingang_am", "veroeffentlicht_herkunft"):
            continue
        setattr(zeile, spalte.name, getattr(frisch, spalte.name))


def _datum_herkunft(modell: Bekanntmachung, ordnertag: datetime | None, bisher: str | None) -> str | None:
    """Herkunft des Veröffentlichungsdatums (Revision 0013): ``liste`` = Ordnertag (Liste bzw. Export der Quelle), ``seite`` =
    Angabe der Rohdatei; ``abruftag`` bleibt an der Zeile, solange die Rohdatei selbst kein Datum nennt."""
    if modell.veroeffentlicht_am is None:
        return bisher if bisher in (ABRUFTAG, "umgedeutet") else None
    return "liste" if ordnertag is not None and modell.veroeffentlicht_am == ordnertag else "seite"


def _eingang(sitzung: Session, quelle: str, quell_id: str, abgerufen_am: datetime) -> datetime:
    """Erster Abruf der (quelle, quell_id): der früheste bekannte Eingang, sonst dieser Abruf."""
    B = BekanntmachungZeile
    frueher = sitzung.scalar(select(func.min(func.coalesce(B.eingang_am, B.abgerufen_am))).where(B.quelle == quelle, B.quell_id == quell_id))
    if frueher is None:
        return abgerufen_am
    frueher = frueher if frueher.tzinfo else frueher.replace(tzinfo=timezone.utc)  # SQLite (Tests) liefert ohne Zeitzone
    return min(frueher, abgerufen_am)


EX_POST_TITEL = re.compile(
    r"^\s*(?:Vergebene[rn]?\s+Auftr(?:ag|äge)|Information\s+über\s+(?:eine\s+Beauftragung|vergebene\s+Auftr)|"
    r"Ex[- ]?post|Bekanntmachung\s+vergebener\s+Auftr)", re.I)


def verfahrensangaben_ergaenzen(modell: Bekanntmachung, rohdaten: bytes) -> Bekanntmachung:
    """Leere Felder der Bekanntmachung aus der Seite „Verfahrensangaben“ füllen (cosinex, 12.11.2026); was die
    Projektraum-Übersicht zeigt, bleibt. Eine unlesbare Seite ändert nichts. Ohne Volltext wird der Text der
    Seite zum Volltext (Herkunft ``seite``, 26.11.2026); das Bekanntmachungs-PDF ersetzt ihn danach, der
    eForms-Text des Datenservice am Ende des Imports (``volltext.vom_datenservice``)."""
    from ausschreibungen.crawler.dtvp import verfahrensangaben_felder, verfahrensangaben_volltext

    try:
        felder = verfahrensangaben_felder(rohdaten)
        if not modell.volltext:
            text = verfahrensangaben_volltext(rohdaten)
            if text:
                felder |= {"volltext": text, "volltext_quelle": "seite"}
    except Exception:  # noqa: BLE001 - Zusatzquelle; die Bekanntmachung bleibt, wie die Rohdatei sie liefert
        return modell
    if modell.bekanntmachungsart != "vergabebekanntmachung":
        felder.pop("auftragnehmer", None)  # wie beim Textleser nur bei Vergaben (10.12.2026)
        felder.pop("auftragswert", None)  # vergebener Wert ebenso (eine Ausschreibung trägt höchstens die Schätzung)
    daten = modell.model_dump()
    neu = {k: v for k, v in felder.items() if k in daten and daten[k] in (None, [], "")}
    if not neu:
        return modell
    try:
        return Bekanntmachung.model_validate(daten | neu)
    except ValueError:
        return modell


def auftraggeber_des_originals(sitzung: Session, kennung: str, inhalt: bytes) -> tuple[str, Adresse | None] | None:
    """Auftraggeber (Name, PLZ/Ort) der Bekanntmachung, die eine Änderungsmeldung laut BT-758 ändert – für Änderungsmeldungen,
    die selbst keinen Auftraggeber nennen (Befund 11.12.2026: doe-Vorinformationen von Immobilien Bremen aus dem „AI
    Vergabesystem“ ohne Organisations-Liste; die Erstmeldung desselben Verfahrens nennt ihn). Nur Plattformen aus
    ``quellen.MIT_AUFTRAGGEBER_DES_ORIGINALS`` und nur über die ausdrückliche Verweisung auf eine bekannte Zeile derselben
    Plattform; die verwiesene Fassung zuerst, sonst die neueste. None, wenn nichts davon zutrifft (dann bleibt es beim
    Quellenfehler)."""
    if kennung not in quellen.MIT_AUFTRAGGEBER_DES_ORIGINALS:
        return None
    verweis = eforms.geaenderte_bekanntmachung(inhalt)
    if verweis is None:
        return None
    quell_id, version = quell_id_kuerzen(verweis[0]), verweis[1]
    B = BekanntmachungZeile
    zeilen = list(sitzung.scalars(select(B).where(B.quelle == kennung, B.quell_id == quell_id).order_by(B.version.desc())))
    zeilen.sort(key=lambda z: z.version != version)  # verwiesene Fassung nach vorn, sonst neueste zuerst (stabil)
    zeile = next((z for z in zeilen if (z.auftraggeber_name or "").strip()), None)
    if zeile is None:
        return None
    anschrift = Adresse(plz=zeile.auftraggeber_plz, ort=zeile.auftraggeber_ort) if zeile.auftraggeber_plz or zeile.auftraggeber_ort else None
    return zeile.auftraggeber_name, anschrift


def datei_verarbeiten(
    sitzung: Session,
    kennung: str,
    inhalt: bytes,
    *,
    abgerufen_am: datetime,
    veroeffentlicht_am: datetime | None,
    jetzt: datetime,
    ersetzen: bool,
    dateiname: str | None = None,
    pdf_volltext: Callable[[str, str], str | tuple[str | None, str | None] | None] | None = None,
    rohdatei: str | None = None,
    verfahrensangaben: Callable[[str, str], bytes | None] | None = None,
    archivdatei: Callable[[str], bytes | None] | None = None,
) -> tuple[str, bool]:
    """Verarbeitet eine Rohdatei in der offenen Sitzung (ohne Commit).

    Liefert (Art, verknuepft): Art ist ``uebersprungen``, ``neu``, ``version`` oder
    ``aktualisiert``. Parse- und Validierungsfehler werden als Ausnahme durchgereicht.
    ``pdf_volltext(kennung, quell_id)`` liefert den Text der Bekanntmachungs-PDFs (Begleitdateien);
    er ersetzt den Volltext der Seite. ``rohdatei``: Pfad relativ zu ``raw/archive`` (Spalte
    ``rohdatei``, Ansicht der Rohdatei); eine schon gesetzte Rohdatei gleichen Inhalts bleibt.
    ``verfahrensangaben(kennung, quell_id)`` liefert die Seite „Verfahrensangaben“ (cosinex, Begleitdatei);
    ihre Felder füllen nur, was die Rohdatei leer lässt (``verfahrensangaben_ergaenzen``).
    ``archivdatei(rohdatei)`` liest eine archivierte Rohdatei (Pfad wie Spalte ``rohdatei``); damit erkennt der Import bei einer
    neuen service.bund-Seite die Zeile des alten Portals und führt sie fort (``service_bund_alt.beim_import``, 13.12.2026).
    """
    quellen.parser_fuer(kennung)  # KeyError, wenn die Plattform keinen Parser hat
    hash_wert = hashlib.sha256(inhalt).hexdigest()
    vorhanden = sitzung.scalar(select(BekanntmachungZeile).where(BekanntmachungZeile.quelle == kennung, BekanntmachungZeile.inhalts_hash == hash_wert))
    if vorhanden is None and (kennung, hash_wert) in ausgeschlossen.hashes():
        return "uebersprungen", False
    if vorhanden is not None and rohdatei and not vorhanden.rohdatei:
        vorhanden.rohdatei = rohdatei
    if vorhanden is not None and not ersetzen:
        return "uebersprungen", False
    if vorhanden is not None and vorhanden.veroeffentlicht_herkunft == ABRUFTAG:
        veroeffentlicht_am = None  # Bestandskorrektur (importer/datum.py): der Ordnertag dieser Rohdatei ist der Abruftag
    try:
        modell = quellen.parsen(kennung, inhalt, abgerufen_am, veroeffentlicht_am, dateiname)
    except ValidationError as fehler:
        ersatz = auftraggeber_des_originals(sitzung, kennung, inhalt) if quellenfehler(fehler) == "ohne Auftraggeber" else None
        if ersatz is None:
            raise
        modell = quellen.parsen(kennung, inhalt, abgerufen_am, veroeffentlicht_am, dateiname, auftraggeber_des_originals=ersatz)
    if modell.quelle != kennung:
        raise ValueError(f"Parser liefert Quelle {modell.quelle!r}, erwartet {kennung!r}")
    zusatz = verfahrensangaben(kennung, modell.quell_id) if verfahrensangaben else None
    if zusatz:
        modell = verfahrensangaben_ergaenzen(modell, zusatz)
    pdf = pdf_volltext(kennung, modell.quell_id) if pdf_volltext else None
    pdf_text, pdf_html = pdf if isinstance(pdf, tuple) else (pdf, None)
    if pdf_text:
        modell = Bekanntmachung.model_validate(modell.model_dump(mode="json") | {"volltext": pdf_text, "volltext_quelle": "pdf", "volltext_html": pdf_html})
    # Datenservice (27.11.2026): 334 Meldungen im Formular für Auftragsbekanntmachungen (cn-standard) sind nach Titel
    # Ex-post-Meldungen („Vergebener Auftrag gemäß § 20 (3) VOB/A“, „Information über vergebene Aufträge“)
    if (kennung == "doe" and modell.bekanntmachungsart == "auftragsbekanntmachung" and EX_POST_TITEL.match(modell.titel)):
        modell = Bekanntmachung.model_validate(modell.model_dump(mode="json") | {"bekanntmachungsart": "vergabebekanntmachung"})
    # Referenznummer, CPV und Auftraggeber-Ort aus dem Volltext, wo die Quelle sie leer lässt (28.11.2026)
    modell = felder.ergaenzen(modell)
    # Einzelauftraggeber ohne Ortsangabe (Charité, DFG, SWM …): Bundesland aus der Region der Plattform-Konfiguration
    if modell.bundesland is None and modell.land == "DE":
        region = region_bundesland(kennung)
        if region and bundesland_aus_plz(modell.auftraggeber.plz if modell.auftraggeber else None, modell.ausfuehrungsorte, modell.land) is None:
            modell = Bekanntmachung.model_validate(modell.model_dump(mode="json") | {"bundesland": region})
    # Kommunal-Bausteine (24.11.2026): Bei Listen mit Bekanntmachungs-PDFs stuft der Parser ohne den PDF-Text ein. Weist
    # sich das PDF selbst als Vergabe aus (VHB „Information über eine Beauftragung“, „§ 20 Abs. 3 VOB/A … Erteilung eines
    # Auftrages“, beauftragtes Unternehmen genannt), gilt das vor der Art der Liste. 29.11.2026: ebenso als Ankündigung bzw.
    # Ausschreibung (``art_nach_dokument``), auch bei den Linklisten mit eigener Kennung (Barth, Grabow, Eggenstein)
    if pdf_text and (kennung.startswith("kommunal-") or kennung in KOMMUNAL_FAMILIEN):
        art_neu = art_nach_dokument(modell.bekanntmachungsart, modell.titel, pdf_text)
        if art_neu != modell.bekanntmachungsart:
            modell = Bekanntmachung.model_validate(modell.model_dump(mode="json") | {"bekanntmachungsart": art_neu})
    # Auftragsänderungen, berichtigte Vergaben und Ankündigungen richtig einstufen, fehlende Frist aus dem Volltext (19.12.2026)
    modell = frist.ergaenzen(modell)
    if modell.inhalts_hash != hash_wert:
        modell = Bekanntmachung.model_validate(modell.model_dump(mode="json") | {"inhalts_hash": hash_wert})
    # Erst nach den Begleitdateien kürzen: deren Dateinamen leiten sich aus der vollen Quell-ID ab (begleit.sicher)
    kurz = {"quell_id": quell_id_kuerzen(modell.quell_id), "original_nr": quell_id_kuerzen(modell.original_nr)}
    if kurz != {"quell_id": modell.quell_id, "original_nr": modell.original_nr}:
        modell = Bekanntmachung.model_validate(modell.model_dump(mode="json") | kurz)
    # Titel, der nur die Verfahrensart nennt (Wedemark, 01.12.2026): der Gegenstand steht am Anfang des PDFs
    if pdf_text and kennung.startswith("kommunal-") and (gegenstand := titel_modul.gegenstand_aus_pdf(modell.titel, pdf_text)):
        modell = Bekanntmachung.model_validate(modell.model_dump(mode="json") | {"titel": gegenstand})
    # Berliner Vorinformationen (09.12.2026): „Maßnahme“ der Portalseite ist eine Sammelbezeichnung („Einkauf 2026“); der Gegenstand
    # steht im eForms-PDF („2.1 Verfahren“ → „Titel :“). Der Parser behält die Angabe der Seite (Golden-Set), der Import nimmt das PDF
    if pdf_text and kennung == "vergabeplattform-berlin" and modell.quell_id.startswith("vi-"):
        from ausschreibungen.crawler.rib_ansicht import be_titel_aus_pdf

        if (gegenstand := be_titel_aus_pdf(pdf_text)) and gegenstand != modell.titel:
            modell = Bekanntmachung.model_validate(modell.model_dump(mode="json") | {"titel": gegenstand})
    # Überlange Titel (29.11.2026): nach der Einstufung, die den ganzen Titel sieht; vor dem Leistungstext, der die Beschreibung bekommt
    modell = titel_modul.kuerzen(modell)
    # Leistungstext (Abschnitt 7): Abschnitt des Bekanntmachungs-PDFs, sonst Beschreibung der Quelle
    leistung, leistung_quelle = leistungstext_ermitteln(modell.kurzbeschreibung, modell.langbeschreibung, pdf_text)
    if (leistung, leistung_quelle) != (modell.leistungstext, modell.leistungstext_quelle):
        modell = Bekanntmachung.model_validate(modell.model_dump(mode="json") | {"leistungstext": leistung, "leistungstext_quelle": leistung_quelle})
    # Kategorien und Auftragsart (Phase 9, Abschnitt 9): beim Import, nicht im Parser
    kategorien, auftragsart = fuer_modell(standard_katalog(), modell)
    if kategorien != modell.kategorien or auftragsart != modell.auftragsart:
        modell = Bekanntmachung.model_validate(modell.model_dump(mode="json") | {"kategorien": kategorien, "auftragsart": auftragsart})
    if vorhanden is not None:
        # Reparse: Felder derselben Zeile ersetzen; Quell-ID und Version bleiben, wie sie beim Import vergeben wurden.
        if (modell.quell_id, modell.version) != (vorhanden.quell_id, vorhanden.version):
            modell = Bekanntmachung.model_validate(modell.model_dump(mode="json") | {"quell_id": vorhanden.quell_id, "version": vorhanden.version})
        _felder_uebertragen(vorhanden, modell)
        vorhanden.veroeffentlicht_herkunft = _datum_herkunft(modell, veroeffentlicht_am, vorhanden.veroeffentlicht_herkunft)
        if vorhanden.eingang_am is None:
            vorhanden.eingang_am = _eingang(sitzung, vorhanden.quelle, vorhanden.quell_id, abgerufen_am)
        verknuepft = gruppe_zuordnen(sitzung, vorhanden, modell, jetzt)
        return "aktualisiert", verknuepft
    # service.bund.de seit 07.12.2026 neu gebaut (Befund 13.12.2026): eine neue Seite ``tender/<Nr>``, deren Bekanntmachung schon
    # unter der Quell-ID des alten Portals steht, wird deren nächste Version (die alte Zeile bekommt die neue Quell-ID)
    if kennung == service_bund_alt.KENNUNG:
        service_bund_alt.beim_import(sitzung, modell, inhalt, archivdatei)
    # Kiel hat seine Ordner umgebaut (22.12.2026): dieselbe PDF unter neuer Adresse wird die nächste Version der alten
    if kennung in verschoben.QUELLEN:
        verschoben.beim_import(sitzung, modell)
    modell, art = einordnen(sitzung, modell)
    zeile = zeile_aus_modell(modell, importiert_am=jetzt)
    zeile.rohdatei = rohdatei
    zeile.veroeffentlicht_herkunft = _datum_herkunft(modell, veroeffentlicht_am, None)
    zeile.eingang_am = _eingang(sitzung, modell.quelle, modell.quell_id, abgerufen_am)
    verknuepft = gruppe_zuordnen(sitzung, zeile, modell, jetzt)
    sitzung.add(zeile)
    return art, verknuepft


# --- Archiv ------------------------------------------------------------------------------------


def archivieren(quelle: Path, ziel: Path) -> Path:
    """Verschiebt eine Rohdatei ins Archiv, ohne je eine Datei zu überschreiben (Invariante 6):
    gleicher Inhalt am Ziel → Eingangsdatei wird entfernt; anderer Inhalt → Zählsuffix."""
    ziel.parent.mkdir(parents=True, exist_ok=True)
    kandidat = ziel
    zaehler = 1
    while kandidat.exists():
        if kandidat.stat().st_size == quelle.stat().st_size and kandidat.read_bytes() == quelle.read_bytes():
            quelle.unlink()
            return kandidat
        zaehler += 1
        stamm, punkt, endung = ziel.name.rpartition(".")
        kandidat = ziel.with_name(f"{stamm}.{zaehler}.{endung}" if punkt else f"{ziel.name}.{zaehler}")
    os.replace(quelle, kandidat)
    return kandidat


# --- Läufe -------------------------------------------------------------------------------------


def _lauf_beginnen(sitzung: Session, modus: str, kennung: str | None, jetzt: datetime) -> LaufprotokollZeile:
    lauf = LaufprotokollZeile(art="import", quelle=kennung, modus=modus, gestartet_am=jetzt, status="laeuft")
    sitzung.add(lauf)
    sitzung.commit()
    return lauf


def _lauf_beenden(sitzung: Session, lauf: LaufprotokollZeile, ergebnis: Ergebnis, jetzt: Callable[[], datetime]) -> None:
    lauf.beendet_am = jetzt()
    lauf.status = ergebnis.status
    lauf.verarbeitet = ergebnis.verarbeitet
    lauf.neu = ergebnis.neu
    lauf.geaendert = ergebnis.neue_versionen
    lauf.verknuepft = ergebnis.verknuepft
    lauf.fehler = ergebnis.fehler
    lauf.details = ergebnis.details()
    if ergebnis.fehler or ergebnis.nicht_bewegt:
        teile = []
        if ergebnis.fehler:
            teile.append(f"{ergebnis.fehler} Rohdatei(en) nicht importierbar (Parse-/Validierungsfehler)")
        if ergebnis.nicht_bewegt:
            teile.append(f"{ergebnis.nicht_bewegt} Datei(en) ohne Parser im Eingang belassen")
        sitzung.add(WarnungZeile(erstellt_am=lauf.beendet_am, stufe="warnung", art="import", quelle=lauf.quelle, nachricht="; ".join(teile), lauf_id=lauf.id))
    if ergebnis.quellenfehler:
        auffaellig = ergebnis.quellenfehler_auffaellig()
        je = ", ".join(f"{q} {z['quellenfehler']}" for q, z in sorted(ergebnis.je_quelle.items()) if z.get("quellenfehler"))
        text = f"{ergebnis.quellenfehler} Rohdatei(en) ohne Pflichtangabe in der Quelle nicht importiert ({je})"
        if auffaellig:
            text += f"; auffällig gehäuft bei {', '.join(auffaellig)} – Parser prüfen"
        sitzung.add(WarnungZeile(erstellt_am=lauf.beendet_am, stufe="warnung" if auffaellig else "info", art="import", quelle=lauf.quelle, nachricht=text, lauf_id=lauf.id))
    sitzung.commit()


def _mit_verfahrensangaben_neu(
    sitzung: Session, quelle: str, quell_id: str, wurzel: Path, archiv: Path | None, jetzt: datetime,
    pdf_volltext: Callable[[str, str], str | tuple[str | None, str | None] | None], verfahrensangaben: Callable[[str, str], bytes | None], melden: Melden,
) -> int:
    """Rohdateien aller Versionen von (quelle, quell_id) mit den Verfahrensangaben neu verarbeiten; liefert die Zahl."""
    zeilen = list(sitzung.scalars(select(BekanntmachungZeile).where(BekanntmachungZeile.quelle == quelle, BekanntmachungZeile.quell_id == quell_id)))
    anzahl = 0
    for zeile in zeilen:
        if not zeile.rohdatei:
            continue
        kandidaten = [p for p in ((archiv / zeile.rohdatei) if archiv is not None else None, wurzel / zeile.rohdatei) if p is not None]
        pfad = next((p for p in kandidaten if p.is_file()), None)
        if pfad is None:
            continue
        try:
            datei_verarbeiten(
                sitzung, quelle, pfad.read_bytes(), abgerufen_am=_abgerufen_am(pfad), veroeffentlicht_am=_veroeffentlicht_aus_pfad(Path(zeile.rohdatei)),
                jetzt=jetzt, ersetzen=True, dateiname=pfad.name, pdf_volltext=pdf_volltext, rohdatei=zeile.rohdatei, verfahrensangaben=verfahrensangaben,
            )
            anzahl += 1
        except Exception as fehler:  # noqa: BLE001 - die Zeile bleibt, wie sie war
            melden(f"  Verfahrensangaben {quelle}/{quell_id}: {type(fehler).__name__}: {str(fehler)[:200]}")
    return anzahl


def _ted_nummern(sitzung: Session, listen: list[Path], wurzel: Path, archiv: Path | None, ergebnis: Ergebnis, melden: Melden) -> int:
    """Trefferlisten von TED auswerten (``ted_nummern.nachtragen``) und danach archivieren. Eine unlesbare Liste zählt als Fehler."""
    from ausschreibungen.crawler import ted

    eintraege: list[tuple[str, int, str]] = []
    for pfad in listen:
        try:
            eintraege += ted.eintraege(pfad.read_bytes())
        except (ValueError, TypeError, AttributeError) as fehler:
            relativ = pfad.relative_to(wurzel)
            ergebnis.fehler += 1
            ergebnis.zaehlen(relativ.parts[0], "fehler")
            if len(ergebnis.fehlerbeispiele) < FEHLERBEISPIELE_MAX:
                ergebnis.fehlerbeispiele.append({"pfad": relativ.as_posix(), "fehler": f"{type(fehler).__name__}: {str(fehler)[:300]}"})
            melden(f"  FEHLER {relativ.as_posix()}: {fehler}")
    anzahl = ted_nummern.nachtragen(sitzung, eintraege)
    sitzung.commit()
    if archiv is not None:
        for pfad in listen:
            archivieren(pfad, archiv / pfad.relative_to(wurzel))
    return anzahl


def _lauf(
    url: str,
    wurzel: Path,
    archiv: Path | None,
    modus: str,
    kennung: str | None,
    melden: Melden,
    jetzt: Callable[[], datetime],
) -> Ergebnis:
    engine = db.engine_fuer(url)
    start = time.monotonic()
    messer = Lastmesser().__enter__()
    try:
        with Session(engine) as sitzung:
            lauf = _lauf_beginnen(sitzung, modus, kennung, jetzt())
            ergebnis = Ergebnis(lauf_id=lauf.id, modus=modus)
            index = volltext.Begleitindex([wurzel] + ([archiv] if archiv is not None else []), kennung)

            def umgezogen(alt: Path) -> Path:
                # Eingangsdatei, die dieser Lauf schon ins Archiv verschoben hat
                return archiv / alt.relative_to(wurzel) if archiv is not None and alt.is_relative_to(wurzel) else alt

            def pdf_volltext(k: str, quell_id: str) -> tuple[str | None, str | None]:
                return index.inhalt(k, quell_id, umgezogen)

            def verfahrensangaben(k: str, quell_id: str) -> bytes | None:
                return index.verfahrensangaben(k, quell_id, umgezogen)

            def archivdatei(rohdatei: str) -> bytes | None:
                # Spalte ``rohdatei`` ist relativ zu raw/archive (Import: ``archiv``; Reparse liest das Archiv selbst)
                try:
                    return ((archiv if archiv is not None else wurzel) / rohdatei).read_bytes()
                except OSError:
                    return None

            verarbeitet_ids: set[tuple[str, str]] = set()  # in diesem Lauf geparste Bekanntmachungen
            nummernlisten: list[Path] = []  # Trefferlisten von TED, am Ende des Laufs ausgewertet
            try:
                for pfad in rohdateien(wurzel, kennung):
                    relativ = pfad.relative_to(wurzel)
                    quelle = relativ.parts[0]
                    ergebnis.verarbeitet += 1
                    if begleit.nummern_zerlegen(pfad.name) is not None:
                        # Trefferliste von TED (19.12.2026): kein eigener Datensatz. Ausgewertet am Ende des Laufs, wenn alle Zeilen
                        # des Datenservice stehen; erst danach ins Archiv (ein Abbruch lässt sie im Eingang)
                        ergebnis.begleitdateien += 1
                        ergebnis.zaehlen(quelle, "nummern")
                        nummernlisten.append(pfad)
                        continue
                    if begleit.zuschlag_zerlegen(pfad.name) is not None:
                        # Zuschlag der Bieteranwendung (11.12.2026): kein eigener Datensatz; am Ende des Laufs ergänzt er die
                        # Zuschlagsmeldungen derselben GUID (``zuschlag.uebernehmen`` über den Begleitindex)
                        ergebnis.begleitdateien += 1
                        ergebnis.zaehlen(quelle, "zuschlag")
                        if archiv is not None:
                            archivieren(pfad, archiv / relativ)
                        continue
                    verfahren = begleit.verfahren_zerlegen(pfad.name)
                    if verfahren is not None:
                        # Verfahrensangaben (cosinex): kein eigener Datensatz. Kamen sie nach der Bekanntmachung (Nachladen
                        # für den Bestand), wird deren Rohdatei mit ihnen neu verarbeitet.
                        if (quelle, verfahren[0]) not in verarbeitet_ids:
                            _mit_verfahrensangaben_neu(sitzung, quelle, verfahren[0], wurzel, archiv, jetzt(), pdf_volltext, verfahrensangaben, melden)
                        sitzung.commit()
                        ergebnis.begleitdateien += 1
                        ergebnis.zaehlen(quelle, "verfahrensangaben")
                        if archiv is not None:
                            archivieren(pfad, archiv / relativ)
                        continue
                    teile = begleit.zerlegen(pfad.name)
                    if teile is not None:
                        # Bekanntmachungs-PDF: kein eigener Datensatz, Text wird Volltext der Bekanntmachung
                        text, anzeige = index.inhalt(quelle, teile[0], umgezogen)
                        volltext.begleitdatei_anwenden(sitzung, quelle, teile[0], text, anzeige)
                        sitzung.commit()
                        ergebnis.begleitdateien += 1
                        ergebnis.zaehlen(quelle, "begleitdatei")
                        if pfad.name in index.fehler:
                            ergebnis.fehler += 1
                            ergebnis.zaehlen(quelle, "fehler")
                            if len(ergebnis.fehlerbeispiele) < FEHLERBEISPIELE_MAX:
                                ergebnis.fehlerbeispiele.append({"pfad": relativ.as_posix(), "fehler": index.fehler[pfad.name]})
                            melden(f"  FEHLER {relativ.as_posix()}: {index.fehler[pfad.name]}")
                        if archiv is not None:
                            archivieren(pfad, archiv / relativ)
                        continue
                    try:
                        art, verknuepft = datei_verarbeiten(
                            sitzung,
                            quelle,
                            pfad.read_bytes(),
                            abgerufen_am=_abgerufen_am(pfad),
                            veroeffentlicht_am=_veroeffentlicht_aus_pfad(relativ),
                            jetzt=jetzt(),
                            ersetzen=archiv is None,
                            dateiname=pfad.name,
                            pdf_volltext=pdf_volltext,
                            rohdatei=relativ.as_posix(),
                            verfahrensangaben=verfahrensangaben,
                            archivdatei=archivdatei,
                        )
                        sitzung.commit()
                        verarbeitet_ids.add((quelle, begleit.sicher(pfad.name.rsplit(".", 1)[0])))
                    except KeyError as fehler:  # kein Parser: Datei bleibt liegen
                        sitzung.rollback()
                        ergebnis.nicht_bewegt += 1
                        ergebnis.zaehlen(quelle, "ohne_parser")
                        melden(f"  {relativ.as_posix()}: {fehler.args[0]}")
                        continue
                    except Exception as fehler:  # noqa: BLE001 - jede Datei für sich; Fehler wird protokolliert
                        sitzung.rollback()
                        grund = quellenfehler(fehler)
                        if grund is not None:
                            ergebnis.quellenfehler += 1
                            ergebnis.zaehlen(quelle, "quellenfehler")
                            if len(ergebnis.quellenfehlerbeispiele) < FEHLERBEISPIELE_MAX:
                                ergebnis.quellenfehlerbeispiele.append({"pfad": relativ.as_posix(), "grund": grund})
                            melden(f"  Quellenfehler {relativ.as_posix()}: {grund}")
                            art = "quellenfehler"
                        else:
                            ergebnis.fehler += 1
                            ergebnis.zaehlen(quelle, "fehler")
                            text = f"{type(fehler).__name__}: {str(fehler)[:300]}"
                            if len(ergebnis.fehlerbeispiele) < FEHLERBEISPIELE_MAX:
                                ergebnis.fehlerbeispiele.append({"pfad": relativ.as_posix(), "fehler": text})
                            melden(f"  FEHLER {relativ.as_posix()}: {text.splitlines()[0]}")
                            art = "fehler"
                    else:
                        ergebnis.zaehlen(quelle, art)
                        if art == "neu":
                            ergebnis.neu += 1
                        elif art == "version":
                            ergebnis.neue_versionen += 1
                        elif art == "aktualisiert":
                            ergebnis.aktualisiert += 1
                        else:
                            ergebnis.uebersprungen += 1
                        if verknuepft:
                            ergebnis.verknuepft += 1
                    if archiv is not None:
                        archivieren(pfad, archiv / relativ)
                    if ergebnis.verarbeitet % 500 == 0:
                        melden(f"  … {ergebnis.verarbeitet} Dateien, {ergebnis.neu} neu, {ergebnis.fehler} Fehler")
                ergebnis.ted_nummern = _ted_nummern(sitzung, nummernlisten, wurzel, archiv, ergebnis, melden)
                ergebnis.volltext_uebernommen = volltext.vom_datenservice(sitzung, kennung)
                sitzung.commit()
                if kennung in zuschlag.KENNUNGEN:
                    # Zuschlagsmeldungen mit Deeplink in die Bieteranwendung: Gewinner aus dem Zuschlag derselben GUID (11.12.2026)
                    an = zuschlag.uebernehmen(sitzung, zuschlagsliste=lambda guid: index.zuschlag(guid, umgezogen))
                    ergebnis.auftragnehmer_uebernommen = {k: n for k, n in an.items() if k.startswith("gefuellt")}
                    sitzung.commit()
            finally:
                ergebnis.dauer_s = time.monotonic() - start
                messer.__exit__(None, None, None)
                ergebnis.last = messer.ergebnis()
                _lauf_beenden(sitzung, lauf, ergebnis, jetzt)
    finally:
        messer.__exit__(None, None, None)
        engine.dispose()
    return ergebnis


def importieren(url: str, daten: str | Path | None = None, kennung: str | None = None, melden: Melden = lambda _: None, jetzt: Callable[[], datetime] = lambda: datetime.now(timezone.utc)) -> Ergebnis:
    """Import aus ``raw/incoming/`` nach ``raw/archive/``; ``kennung`` beschränkt auf eine Plattform."""
    raw = datenverzeichnis(daten) / "raw"
    melden(f"Import aus {raw / 'incoming'}" + (f" (nur {kennung})" if kennung else ""))
    return _lauf(url, raw / "incoming", raw / "archive", "incoming", kennung, melden, jetzt)


def rohdateien_zuordnen(url: str, daten: str | Path | None = None, melden: Melden = lambda _: None) -> tuple[int, int]:
    """Trägt ``rohdatei`` für Zeilen ohne Eintrag nach (Revision 0006): jede Datei unter
    ``raw/archive/`` über (Quelle, Inhalts-Hash) ihrer Zeile zuordnen, ohne zu parsen. Liefert
    (geprüfte Dateien, gesetzte Einträge)."""
    archiv = datenverzeichnis(daten) / "raw" / "archive"
    engine = db.engine_fuer(url)
    geprueft = gesetzt = 0
    try:
        with Session(engine) as sitzung:
            offen = {
                (q, h): i
                for i, q, h in sitzung.execute(
                    select(BekanntmachungZeile.id, BekanntmachungZeile.quelle, BekanntmachungZeile.inhalts_hash).where(BekanntmachungZeile.rohdatei.is_(None))
                )
            }
            melden(f"{len(offen)} Datensätze ohne Rohdatei")
            for pfad in rohdateien(archiv, None):
                if not offen:
                    break
                if begleit.ist_begleitdatei(pfad.name):
                    continue
                geprueft += 1
                relativ = pfad.relative_to(archiv)
                zeile_id = offen.pop((relativ.parts[0], hashlib.sha256(pfad.read_bytes()).hexdigest()), None)
                if zeile_id is not None:
                    sitzung.get(BekanntmachungZeile, zeile_id).rohdatei = relativ.as_posix()
                    gesetzt += 1
                    if gesetzt % 1000 == 0:
                        sitzung.commit()
                        melden(f"  … {geprueft} Dateien geprüft, {gesetzt} zugeordnet")
            sitzung.commit()
    finally:
        engine.dispose()
    return geprueft, gesetzt


def reparsen(url: str, daten: str | Path | None = None, kennung: str | None = None, melden: Melden = lambda _: None, jetzt: Callable[[], datetime] = lambda: datetime.now(timezone.utc)) -> Ergebnis:
    """Archiv neu parsen (gesamt oder eine Plattform); Rohdateien bleiben, wo und wie sie sind."""
    raw = datenverzeichnis(daten) / "raw"
    melden(f"Reparse aus {raw / 'archive'}" + (f" (nur {kennung})" if kennung else ""))
    return _lauf(url, raw / "archive", None, "reparse", kennung, melden, jetzt)


def zusammenfassung(ergebnis: Ergebnis) -> str:
    name = "Import" if ergebnis.modus == "incoming" else "Reparse"
    text = (
        f"{name} #{ergebnis.lauf_id}: {ergebnis.verarbeitet} Dateien, {ergebnis.neu} neu, "
        f"{ergebnis.neue_versionen} neue Versionen, {ergebnis.verknuepft} verknüpft, "
        f"{ergebnis.aktualisiert} aktualisiert, {ergebnis.uebersprungen} übersprungen, "
        f"{ergebnis.fehler} Fehler, "
        + (f"{ergebnis.quellenfehler} Quellenfehler, " if ergebnis.quellenfehler else "")
        + f"{ergebnis.dauer_s:.1f} s, Status {ergebnis.status}"
    )
    if ergebnis.begleitdateien:
        verfahren = sum(z.get("verfahrensangaben", 0) for z in ergebnis.je_quelle.values())
        zuschlaege = sum(z.get("zuschlag", 0) for z in ergebnis.je_quelle.values())
        listen = sum(z.get("nummern", 0) for z in ergebnis.je_quelle.values())
        text += f"; {ergebnis.begleitdateien - verfahren - zuschlaege - listen} Bekanntmachungs-PDFs"
        if listen:
            text += f", {listen} TED-Trefferlisten ({ergebnis.ted_nummern} TED-Nummern nachgetragen)"
        if verfahren:
            text += f", {verfahren} Verfahrensangaben"
        if zuschlaege:
            text += f", {zuschlaege} Zuschläge der Bieteranwendung"
    if ergebnis.volltext_uebernommen:
        text += "; Volltext vom Datenservice: " + ", ".join(f"{k} {n}" for k, n in sorted(ergebnis.volltext_uebernommen.items()))
    if ergebnis.auftragnehmer_uebernommen:
        text += "; Auftragnehmer über den Deeplink: " + ", ".join(f"{k.removeprefix('gefuellt ')} {n}" for k, n in sorted(ergebnis.auftragnehmer_uebernommen.items()))
    if ergebnis.nicht_bewegt:
        text += f"; {ergebnis.nicht_bewegt} ohne Parser im Eingang belassen"
    return text
