"""Vollständigkeit und Füllgrad über die Datenbank (GOAL.md Abschnitt 8, Phase 7; Herkunft und
Teilnahmefrist als Nacharbeit, Entscheidung 9.11.2026).

Grundgesamtheit je Plattform: alle Bekanntmachungsversionen der letzten ``ZEITRAUM_TAGE`` Tage
(Veröffentlichungszeitpunkt, ersatzweise Importzeitpunkt), getrennt nach **Herkunft**:

* ``nativ``: Bekanntmachungen, die die Plattform selbst erfasst hat (Datenservice: eForms mit
  Organisationsliste, UUID als Notice-ID). Für sie gelten beide Schwellen.
* ``uebernahme``: Bekanntmachungen, die die Plattform aus einer anderen Quelle übernommen hat
  (Datenservice: unterschwellige Übernahmen aus service.bund.de, numerische Notice-ID). Ihr XML
  enthält strukturell weder Geschäftszeichen noch Anschrift oder Kontaktdaten des Auftraggebers
  (Befund 9.11.2026 an 873 Dateien, 100 % leer). Sie werden mit denselben Größen gemessen und im
  Bericht gesondert ausgewiesen; die Beschreibungs-Schwelle gilt auch für sie, die
  Kernfeld-Schwelle nicht (GOAL.md Abschnitt 14).

Größen je Herkunft:

* **Beschreibungs-Vollständigkeit**: Anteil mit nicht-leerer Kurz- oder Langbeschreibung,
  Schwelle ``SCHWELLE_BESCHREIBUNG_PROZENT``.
* **Kernfeld-Vollständigkeit**: Anteil, bei dem alle internen Kernfelder (durch Schema und Tabelle
  erzwungen) und zusätzlich Referenznummer, Auftraggeber-Ort und CPV gefüllt sind sowie bei einer
  Auftragsbekanntmachung die **Frist** (Angebotsfrist oder, bei Verfahren mit Teilnahmewettbewerb,
  Teilnahmefrist); Schwelle ``SCHWELLE_KERNFELDER_PROZENT``. Leere Fälle werden je Feld gezählt
  und mit Quell-ID (bis ``BEISPIELE_MAX``) dokumentiert.
* **Volltext**: Anteil mit vollständigem Bekanntmachungstext (Spalte ``volltext``, seit
  10.11.2026), gezählt je Herkunft des Texts (seite, pdf, eforms). Gemessen und berichtet; eine
  Schwelle legt der Nutzer fest (GOAL.md Abschnitt 14).
* **Seitenreste** (09.12.2026): Anteil der Texte aus Webseiten mit Resten des Seitenrahmens
  (``seitenreste.py``), gemessen und berichtet, ohne Schwelle.
* **Füllgrad** der übrigen Zielfelder: gemessen und berichtet, nicht geprüft.

Die Schwellen sind Invariante 3: sie werden nicht gesenkt.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ausschreibungen.model.tabellen import BekanntmachungZeile
from ausschreibungen.validation.seitenreste import seitenrest

SCHWELLE_BESCHREIBUNG_PROZENT = 95.0
SCHWELLE_KERNFELDER_PROZENT = 90.0
ZEITRAUM_TAGE = 30
BEISPIELE_MAX = 50

HERKUNFT_NATIV = "nativ"
HERKUNFT_UEBERNAHME = "uebernahme"
# Plattformen, die fremde Bekanntmachungen übernehmen: Kennung → Beschreibung der Übernahmen.
UEBERNAHME_BESCHREIBUNG: dict[str, str] = {"doe": "Übernahmen aus service.bund.de (numerische Quell-ID)"}

FRIST_FELDER: tuple[str, ...] = ("angebotsfrist", "teilnahmefrist")
KERNFELDER_ZUSATZ: tuple[str, ...] = ("referenznummer", "auftraggeber_ort", "cpv_codes", "frist")
NUR_AUFTRAGSBEKANNTMACHUNG = frozenset({"frist"})

# Übrige Zielfelder (Abschnitt 5), gelesen aus dem Modell-Dump ``felder``; verschachtelte Felder mit Punkt.
FUELLGRAD_FELDER: tuple[str, ...] = (
    "eu",
    "ted_nummer",
    "original_nr",
    "eforms_notice_type",
    "auftraggeber.strasse",
    "auftraggeber.plz",
    "auftraggeber.land",
    "kontakt.name",
    "kontakt.telefon",
    "kontakt.email",
    "kontakt.url",
    "verfahrensart",
    "verfahrensart_eforms",
    "vergabeordnung",
    "angebot_elektronisch",
    "signatur_fortgeschritten",
    "signatur_qualifiziert",
    "angebot_schriftlich",
    "ausfuehrungsorte",
    "nuts_codes",
    "kurzbeschreibung",
    "langbeschreibung",
    "aufteilung_in_lose",
    "lose",
    "los_nr",
    "ausfuehrungsbeginn",
    "ausfuehrungsende",
    "nebenangebote",
    "vergabeunterlagen_url",
    "frist_anforderung_unterlagen",
    "bindefrist",
    "eroeffnungstermin",
    "veroeffentlicht_am",
    "auftragswert",
    "auftragsart",
    "kategorien",
    "bundesland",
    "land",
)


def herkunft(kennung: str, quell_id: str) -> str:
    """Herkunft eines Datensatzes: Übernahme nur bei Plattformen mit Übernahmeregel (Datenservice:
    numerische Quell-ID = Übernahme aus service.bund.de), sonst nativ."""
    if kennung in UEBERNAHME_BESCHREIBUNG and quell_id.isdigit():
        return HERKUNFT_UEBERNAHME
    return HERKUNFT_NATIV


@dataclass
class Vollstaendigkeit:
    kennung: str
    von: datetime
    bis: datetime
    herkunft: str = HERKUNFT_NATIV
    datensaetze: int = 0
    auftragsbekanntmachungen: int = 0
    beschreibung_gefuellt: int = 0
    kernfelder_vollstaendig: int = 0
    volltext_je_quelle: dict[str, int] = field(default_factory=dict)
    leer_anzahl: dict[str, int] = field(default_factory=dict)
    leer_beispiele: dict[str, list[str]] = field(default_factory=dict)
    fuellgrad_gefuellt: dict[str, int] = field(default_factory=dict)
    # Seitenreste in Texten aus Webseiten (validation/seitenreste.py, 09.12.2026): je Suchweg gezählt, Beispiele mit Quell-ID
    seitentexte: int = 0
    seitenreste_je_weg: dict[str, int] = field(default_factory=dict)
    seitenreste_beispiele: list[str] = field(default_factory=list)
    # Nur beim nativen Hauptergebnis: die gesondert gemessenen Übernahmen (None = keine im Zeitraum).
    uebernahmen: Vollstaendigkeit | None = None

    @property
    def datensaetze_gesamt(self) -> int:
        return self.datensaetze + (self.uebernahmen.datensaetze if self.uebernahmen else 0)

    @property
    def beschreibung_prozent(self) -> float | None:
        return _prozent(self.beschreibung_gefuellt, self.datensaetze)

    @property
    def kernfelder_prozent(self) -> float | None:
        return _prozent(self.kernfelder_vollstaendig, self.datensaetze)

    @property
    def volltext_gefuellt(self) -> int:
        return sum(self.volltext_je_quelle.values())

    @property
    def volltext_prozent(self) -> float | None:
        return _prozent(self.volltext_gefuellt, self.datensaetze)

    @property
    def seitenreste(self) -> int:
        return sum(self.seitenreste_je_weg.values())

    @property
    def seitenreste_prozent(self) -> float | None:
        return _prozent(self.seitenreste, self.seitentexte)

    def fuellgrad_prozent(self) -> dict[str, float | None]:
        return {feld: _prozent(self.fuellgrad_gefuellt.get(feld, 0), self.datensaetze) for feld in FUELLGRAD_FELDER}

    @property
    def unterschreitungen(self) -> list[str]:
        """Verletzte Schwellen im Klartext; leer = alle eingehalten. Ohne native Datensätze gelten
        beide Schwellen als verletzt. Übernahmen: nur die Beschreibungs-Schwelle."""
        meldungen = []
        b, k = self.beschreibung_prozent, self.kernfelder_prozent
        if b is None or b < SCHWELLE_BESCHREIBUNG_PROZENT:
            meldungen.append(f"Beschreibung {_fmt(b)} % < {SCHWELLE_BESCHREIBUNG_PROZENT:g} %")
        if k is None or k < SCHWELLE_KERNFELDER_PROZENT:
            meldungen.append(f"Kernfelder {_fmt(k)} % < {SCHWELLE_KERNFELDER_PROZENT:g} %")
        if self.uebernahmen is not None and self.uebernahmen.datensaetze:
            bu = self.uebernahmen.beschreibung_prozent
            if bu is None or bu < SCHWELLE_BESCHREIBUNG_PROZENT:
                meldungen.append(f"Beschreibung Übernahmen {_fmt(bu)} % < {SCHWELLE_BESCHREIBUNG_PROZENT:g} %")
        return meldungen

    def details(self) -> dict:
        daten = {
            "zeitraum": {"von": self.von.isoformat(), "bis": self.bis.isoformat(), "tage": ZEITRAUM_TAGE},
            "herkunft": self.herkunft,
            "datensaetze": self.datensaetze,
            "auftragsbekanntmachungen": self.auftragsbekanntmachungen,
            "beschreibung": {"gefuellt": self.beschreibung_gefuellt, "prozent": self.beschreibung_prozent, "schwelle": SCHWELLE_BESCHREIBUNG_PROZENT},
            "kernfelder": {
                "vollstaendig": self.kernfelder_vollstaendig,
                "prozent": self.kernfelder_prozent,
                "schwelle": SCHWELLE_KERNFELDER_PROZENT if self.herkunft == HERKUNFT_NATIV else None,
            },
            "volltext": {"gefuellt": self.volltext_gefuellt, "prozent": self.volltext_prozent, "je_quelle": dict(self.volltext_je_quelle), "schwelle": None},
            "seitenreste": {"anzahl": self.seitenreste, "seitentexte": self.seitentexte, "prozent": self.seitenreste_prozent,
                            "je_weg": dict(self.seitenreste_je_weg), "beispiele": list(self.seitenreste_beispiele), "schwelle": None},
            "leer": {feld: {"anzahl": anzahl, "beispiele": self.leer_beispiele.get(feld, [])} for feld, anzahl in self.leer_anzahl.items()},
            "fuellgrad_prozent": self.fuellgrad_prozent(),
        }
        if self.herkunft == HERKUNFT_NATIV:
            daten["datensaetze_gesamt"] = self.datensaetze_gesamt
            daten["uebernahmen"] = self.uebernahmen.details() if self.uebernahmen else None
            daten["unterschreitungen"] = self.unterschreitungen
        return daten


def _prozent(teil: int, ganz: int) -> float | None:
    return round(100 * teil / ganz, 1) if ganz else None


def _fmt(wert: float | None) -> str:
    return "–" if wert is None else f"{wert:.1f}"


def ist_leer(wert: Any) -> bool:
    if wert is None:
        return True
    if isinstance(wert, str):
        return not wert.strip() or wert == "unbekannt"
    if isinstance(wert, (list, dict)):
        return len(wert) == 0
    return False


def _feldwert(felder: dict, pfad: str) -> Any:
    wert: Any = felder
    for teil in pfad.split("."):
        if not isinstance(wert, dict):
            return None
        wert = wert.get(teil)
    return wert


def zeitraum(jetzt: datetime, tage: int = ZEITRAUM_TAGE) -> tuple[datetime, datetime]:
    return jetzt - timedelta(days=tage), jetzt


def zeilen_im_zeitraum(sitzung: Session, kennung: str, von: datetime, bis: datetime):
    # ohne Datum der Quelle der Eingang bei uns (Revision 0013)
    zeitpunkt = func.coalesce(BekanntmachungZeile.veroeffentlicht_am, BekanntmachungZeile.eingang_am, BekanntmachungZeile.importiert_am)
    abfrage = (
        select(BekanntmachungZeile)
        .where(BekanntmachungZeile.quelle == kennung, zeitpunkt >= von, zeitpunkt <= bis)
        .order_by(BekanntmachungZeile.id)
        .execution_options(yield_per=500)
    )
    return sitzung.scalars(abfrage)


def messen(sitzung: Session, kennung: str, jetzt: datetime, tage: int = ZEITRAUM_TAGE) -> Vollstaendigkeit:
    """Misst native Datensätze als Hauptergebnis und Übernahmen gesondert in ``uebernahmen``."""
    von, bis = zeitraum(jetzt, tage)
    ergebnis = Vollstaendigkeit(kennung=kennung, von=von, bis=bis)
    for zeile in zeilen_im_zeitraum(sitzung, kennung, von, bis):
        if herkunft(kennung, zeile.quell_id) == HERKUNFT_UEBERNAHME:
            if ergebnis.uebernahmen is None:
                ergebnis.uebernahmen = Vollstaendigkeit(kennung=kennung, von=von, bis=bis, herkunft=HERKUNFT_UEBERNAHME)
            _zeile_messen(ergebnis.uebernahmen, zeile)
        else:
            _zeile_messen(ergebnis, zeile)
    return ergebnis


def _zeile_messen(ergebnis: Vollstaendigkeit, zeile: BekanntmachungZeile) -> None:
    ergebnis.datensaetze += 1
    auftragsbekanntmachung = zeile.bekanntmachungsart == "auftragsbekanntmachung"
    if auftragsbekanntmachung:
        ergebnis.auftragsbekanntmachungen += 1
    if not ist_leer(zeile.kurzbeschreibung) or not ist_leer(zeile.langbeschreibung):
        ergebnis.beschreibung_gefuellt += 1
    else:
        _leer_merken(ergebnis, "beschreibung", zeile.quell_id)
    if not ist_leer(zeile.volltext):
        quelle = zeile.volltext_quelle or "unbekannt"
        ergebnis.volltext_je_quelle[quelle] = ergebnis.volltext_je_quelle.get(quelle, 0) + 1
        if quelle == "seite":
            ergebnis.seitentexte += 1
            if (weg := seitenrest(zeile.volltext)) is not None:
                ergebnis.seitenreste_je_weg[weg] = ergebnis.seitenreste_je_weg.get(weg, 0) + 1
                if len(ergebnis.seitenreste_beispiele) < BEISPIELE_MAX:
                    ergebnis.seitenreste_beispiele.append(zeile.quell_id)
    else:
        _leer_merken(ergebnis, "volltext", zeile.quell_id)
    vollstaendig = True
    for feld in KERNFELDER_ZUSATZ:
        if feld in NUR_AUFTRAGSBEKANNTMACHUNG and not auftragsbekanntmachung:
            continue
        if feld == "frist":
            leer = all(ist_leer(getattr(zeile, f)) for f in FRIST_FELDER)
        else:
            leer = ist_leer(getattr(zeile, feld))
        if leer:
            vollstaendig = False
            _leer_merken(ergebnis, feld, zeile.quell_id)
    if vollstaendig:
        ergebnis.kernfelder_vollstaendig += 1
    felder = zeile.felder or {}
    for feld in FUELLGRAD_FELDER:
        if not ist_leer(_feldwert(felder, feld)):
            ergebnis.fuellgrad_gefuellt[feld] = ergebnis.fuellgrad_gefuellt.get(feld, 0) + 1


def _leer_merken(ergebnis: Vollstaendigkeit, feld: str, quell_id: str) -> None:
    ergebnis.leer_anzahl[feld] = ergebnis.leer_anzahl.get(feld, 0) + 1
    beispiele = ergebnis.leer_beispiele.setdefault(feld, [])
    if len(beispiele) < BEISPIELE_MAX:
        beispiele.append(quell_id)


def anzahl_bekanntmachungen(sitzung: Session, kennung: str, von: datetime | None, bis: datetime | None) -> int:
    """Verschiedene Bekanntmachungen (quell_id, nicht Versionen) mit Veröffentlichung im Zeitraum –
    Vergleichsgröße für die plattformseitige Gesamtzahl. ``von``/``bis`` None = ohne Zeitgrenze
    (Plattformen, deren Gesamtzahl den aktuellen Bestand ohne Zeitfenster angibt)."""
    abfrage = select(func.count(func.distinct(BekanntmachungZeile.quell_id))).where(BekanntmachungZeile.quelle == kennung)
    # ohne Datum der Quelle zählt der Eingang bei uns (vor Revision 0013 stand dort der Abruftag im Veröffentlichungsdatum)
    zeitpunkt = func.coalesce(BekanntmachungZeile.veroeffentlicht_am, BekanntmachungZeile.eingang_am, BekanntmachungZeile.importiert_am)
    if von is not None:
        abfrage = abfrage.where(zeitpunkt >= von)
    if bis is not None:
        abfrage = abfrage.where(zeitpunkt <= bis)
    return int(sitzung.scalar(abfrage) or 0)
