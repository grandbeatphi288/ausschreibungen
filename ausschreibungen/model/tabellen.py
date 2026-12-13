"""SQLAlchemy-Tabellen (GOALS/GOAL.md Abschnitt 5, Phase 2).

Vier Tabellen:

* ``bekanntmachung``: eine Zeile je Version einer Bekanntmachung, eindeutig über
  (quelle, quell_id, version). Abfragefelder sind Spalten; Listen (CPV, NUTS, Lose, Kategorien,
  Ausführungsorte) liegen als JSON; ``felder`` hält zusätzlich den vollständigen, validierten
  Modell-Dump, damit spätere Phasen keine Spalte nachrüsten müssen, um ein Feld zu lesen.
* ``bekanntmachungsgruppe``: verknüpft dieselbe Ausschreibung über mehrere Quellen
  (Gruppenschlüssel nach Abschnitt 5; Datensätze werden nicht zusammengeführt).
* ``laufprotokoll``: ein Eintrag je Lauf (crawl, uebergabe, import, validierung).
* ``warnung``: Meldungen für das Dashboard (Abschnitt 11), optional einem Lauf zugeordnet.
* ``fundstelle``: dieselbe Bekanntmachung auf einem Spiegel, ohne eigenen Datensatz (Revision 0008).
* ``gruppenschluessel``, ``verfahren``, ``verfahrensschluessel`` (Revision 0011): alle Schlüssel einer Gruppe
  und die Verfahrensketten Vorinformation → Ausschreibung → Vergabe (``importer/gruppen.py``, ``verbund.py``).

``bekanntmachung.breite``/``laenge``/``ort_herkunft`` (Revision 0009) setzt ``zeile_aus_modell`` aus dem
Ortsverzeichnis (``ausschreibungen.geo``), für den Bestand ``ausschreibungen geo``.

Die Definition läuft unverändert gegen SQLite (Tests, Status-Datei) und PostgreSQL (Server):
``DateTime(timezone=True)`` und ``JSON`` mit JSONB-Variante für PostgreSQL.
"""

from __future__ import annotations

from datetime import date, datetime

from sqlalchemy import (
    JSON,
    BigInteger,
    Boolean,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.dialects import postgresql
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

from ausschreibungen.geo import bundesland_aus_plz, verorten
from ausschreibungen.model.aufhebung import ableiten as aufhebung_ableiten
from ausschreibungen.model.eu_status import ableiten
from ausschreibungen.model.schema import Bekanntmachung

JsonSpalte = JSON().with_variant(postgresql.JSONB(), "postgresql")

LAUF_ARTEN: tuple[str, ...] = ("crawl", "uebergabe", "cleanup", "import", "validierung", "kategorien", "warnungen")
LAUF_STATUS: tuple[str, ...] = ("laeuft", "ok", "fehler", "abgebrochen")
WARNUNG_STUFEN: tuple[str, ...] = ("info", "warnung", "fehler")
GRUPPEN_SCHLUESSELARTEN: tuple[str, ...] = ("referenz", "referenz_plz", "titel_frist")


class Basis(DeclarativeBase):
    pass


class BekanntmachungsgruppeZeile(Basis):
    __tablename__ = "bekanntmachungsgruppe"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    schluessel: Mapped[str] = mapped_column(String(512), unique=True, nullable=False)
    schluessel_art: Mapped[str] = mapped_column(String(16), nullable=False)
    erstellt_am: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class GruppenschluesselZeile(Basis):
    """Alle Schlüssel einer Dubletten-Gruppe (Revision 0011, ``importer/gruppen.py``); teilen zwei Gruppen einen
    Schlüssel, werden sie zusammengelegt (``importer/verbund.py``)."""

    __tablename__ = "gruppenschluessel"

    schluessel: Mapped[str] = mapped_column(String(512), primary_key=True)
    art: Mapped[str] = mapped_column(String(24), nullable=False)
    gruppe_id: Mapped[int] = mapped_column(ForeignKey("bekanntmachungsgruppe.id", ondelete="CASCADE"), nullable=False, index=True)


class VerfahrenZeile(Basis):
    """Vergabeverfahren: Vorinformation → Ausschreibung → Vergabebekanntmachung (Revision 0011)."""

    __tablename__ = "verfahren"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    erstellt_am: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class VerfahrensschluesselZeile(Basis):
    __tablename__ = "verfahrensschluessel"

    schluessel: Mapped[str] = mapped_column(String(512), primary_key=True)
    art: Mapped[str] = mapped_column(String(24), nullable=False)
    verfahren_id: Mapped[int] = mapped_column(ForeignKey("verfahren.id", ondelete="CASCADE"), nullable=False, index=True)


class BekanntmachungZeile(Basis):
    __tablename__ = "bekanntmachung"
    __table_args__ = (
        UniqueConstraint("quelle", "quell_id", "version", name="uq_bekanntmachung_quelle_id_version"),
        Index("ix_bekanntmachung_quelle_quell_id", "quelle", "quell_id"),
        Index("ix_bekanntmachung_angebotsfrist", "angebotsfrist"),
        Index("ix_bekanntmachung_veroeffentlicht_am", "veroeffentlicht_am"),
        Index("ix_bekanntmachung_eingang_am", "eingang_am"),  # 0013
        Index("ix_bekanntmachung_referenznummer", "referenznummer"),
        Index("ix_bekanntmachung_gruppe_id", "gruppe_id"),
        Index("ix_bekanntmachung_quelle_hash", "quelle", "inhalts_hash"),  # Import/Reparse finden Rohdateien über den Hash (0002)
        Index("ix_bekanntmachung_breite_laenge", "breite", "laenge"),  # Umkreissuche (0009)
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)

    # Kernfelder
    quelle: Mapped[str] = mapped_column(String(63), nullable=False)
    quell_id: Mapped[str] = mapped_column(String(255), nullable=False)
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    quell_url: Mapped[str] = mapped_column(Text, nullable=False)
    abgerufen_am: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    inhalts_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    bekanntmachungsart: Mapped[str] = mapped_column(String(32), nullable=False)
    titel: Mapped[str] = mapped_column(Text, nullable=False)
    auftraggeber_name: Mapped[str] = mapped_column(Text, nullable=False)
    sprache: Mapped[str] = mapped_column(String(2), nullable=False)

    # Zielfelder (Auszug als Spalten; Rest in felder)
    eu: Mapped[bool | None] = mapped_column(Boolean)
    ted_nummer: Mapped[str | None] = mapped_column(String(32))
    # EU-weit ja/nein, abgeleitet (Revision 0012, model/eu_status.py); ``eu`` bleibt die Angabe der Quelle
    eu_status: Mapped[bool | None] = mapped_column(Boolean)
    eu_status_herkunft: Mapped[str | None] = mapped_column(String(16))
    # Ohne Zuschlag beendet: ``ganz``, ``teilweise`` oder NULL, abgeleitet (Revision 0014, model/aufhebung.py); ``felder`` enthält
    # nur die Angabe der Quelle
    aufhebung: Mapped[str | None] = mapped_column(String(10))
    aufhebung_herkunft: Mapped[str | None] = mapped_column(String(16))
    original_nr: Mapped[str | None] = mapped_column(String(255))
    referenznummer: Mapped[str | None] = mapped_column(String(255))
    eforms_notice_type: Mapped[str | None] = mapped_column(String(32))
    auftraggeber_ort: Mapped[str | None] = mapped_column(String(255))
    auftraggeber_plz: Mapped[str | None] = mapped_column(String(16))
    verfahrensart: Mapped[str | None] = mapped_column(String(255))
    verfahrensart_eforms: Mapped[str | None] = mapped_column(String(16))
    vergabeordnung: Mapped[str | None] = mapped_column(String(16))
    kurzbeschreibung: Mapped[str | None] = mapped_column(Text)
    langbeschreibung: Mapped[str | None] = mapped_column(Text)
    cpv_haupt: Mapped[str | None] = mapped_column(String(10))
    cpv_codes: Mapped[list | None] = mapped_column(JsonSpalte)
    nuts_codes: Mapped[list | None] = mapped_column(JsonSpalte)
    ausfuehrungsorte: Mapped[list | None] = mapped_column(JsonSpalte)
    aufteilung_in_lose: Mapped[bool | None] = mapped_column(Boolean)
    lose: Mapped[list | None] = mapped_column(JsonSpalte)
    ausfuehrungsbeginn: Mapped[date | None] = mapped_column(Date)
    ausfuehrungsende: Mapped[date | None] = mapped_column(Date)
    vergabeunterlagen_url: Mapped[str | None] = mapped_column(Text)
    angebotsfrist: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    teilnahmefrist: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))  # Revision 0003
    bindefrist: Mapped[date | None] = mapped_column(Date)
    eroeffnungstermin: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    veroeffentlicht_am: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Revision 0013: Veröffentlichung nur laut Quelle (Herkunft ``seite``, ``liste`` oder ``abruftag`` = Ordnertag
    # verworfen, weil die Quelle kein Datum nennt); Eingang = erster Abruf der (quelle, quell_id) bei uns
    veroeffentlicht_herkunft: Mapped[str | None] = mapped_column(String(16))
    eingang_am: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    auftragswert: Mapped[float | None] = mapped_column(Float)
    # Beauftragte Unternehmen einer Vergabe (Revision 0016, 07.12.2026): Liste wie ``Auftragnehmer`` im Modell
    # Leer als SQL-NULL, nicht JSON-null (Befund 13.12.2026: über 11.000 Zeilen seit dem 07.12. mit JSON-null, darunter 56 der 554
    # deutsche-evergabe-Vergaben „ohne Gewinner“; ``IS NULL`` traf sie nicht, siehe auch ``bestand_auftragnehmer_neu``)
    auftragnehmer: Mapped[list | None] = mapped_column(JSON(none_as_null=True).with_variant(postgresql.JSONB(none_as_null=True), "postgresql"))

    # Volltext (Revision 0004); steht nur hier, nicht zusätzlich im Dump ``felder``
    volltext: Mapped[str | None] = mapped_column(Text)
    volltext_quelle: Mapped[str | None] = mapped_column(String(8))
    # Anzeigefassung des PDF-Volltexts (Revision 0010, importer/pdf_struktur.py)
    volltext_html: Mapped[str | None] = mapped_column(Text)
    # Leistungstext (Revision 0005), ebenso nur als Spalten
    leistungstext: Mapped[str | None] = mapped_column(Text)
    leistungstext_quelle: Mapped[str | None] = mapped_column(String(16))
    # Rohdatei relativ zu raw/archive, z. B. doe/2026-11-08/123.xml (Revision 0006, Ansicht der Rohdatei)
    rohdatei: Mapped[str | None] = mapped_column(String(512))
    # Unter PostgreSQL zusätzlich die berechnete Spalte ``suchvektor`` (0006), bewusst nicht gemappt
    # Lage für die Umkreissuche (Revision 0009, ``ausschreibungen.geo.verorten``): Mittelpunkt von PLZ oder
    # Ort; Herkunft ``ausfuehrungsort`` oder ``auftraggeber``; None, wenn keine Angabe auflösbar ist
    breite: Mapped[float | None] = mapped_column(Float)
    laenge: Mapped[float | None] = mapped_column(Float)
    ort_herkunft: Mapped[str | None] = mapped_column(String(16))

    # Abgeleitet
    auftragsart: Mapped[str] = mapped_column(String(16), nullable=False, default="unbekannt")
    kategorien: Mapped[list | None] = mapped_column(JsonSpalte)
    bundesland: Mapped[str | None] = mapped_column(String(2))
    land: Mapped[str] = mapped_column(String(2), nullable=False, default="DE")

    # Vollständiger validierter Dump (JSON-kompatibel) und Gruppenzuordnung
    felder: Mapped[dict] = mapped_column(JsonSpalte, nullable=False)
    gruppe_id: Mapped[int | None] = mapped_column(ForeignKey("bekanntmachungsgruppe.id", ondelete="SET NULL"))
    # Verfahrensketten (Revision 0011): eForms-Verfahrens-ID (BT-04), Verweise auf frühere Bekanntmachungen (BT-125)
    # und das Verfahren, zu dem die Bekanntmachung gehört
    verfahrenskennung: Mapped[str | None] = mapped_column(String(255))
    vorgaenger_bekanntmachungen: Mapped[list | None] = mapped_column(JsonSpalte)
    verfahren_id: Mapped[int | None] = mapped_column(ForeignKey("verfahren.id", ondelete="SET NULL"), index=True)
    importiert_am: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class LaufprotokollZeile(Basis):
    __tablename__ = "laufprotokoll"
    __table_args__ = (
        Index("ix_laufprotokoll_art_quelle_start", "art", "quelle", "gestartet_am"),
        UniqueConstraint("herkunft", "herkunft_id", name="uq_laufprotokoll_herkunft"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    art: Mapped[str] = mapped_column(String(16), nullable=False)
    quelle: Mapped[str | None] = mapped_column(String(63))
    modus: Mapped[str | None] = mapped_column(String(32), comment="z. B. incremental, full, reparse")
    gestartet_am: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    beendet_am: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="laeuft")
    verarbeitet: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    neu: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    geaendert: Mapped[int] = mapped_column(Integer, nullable=False, default=0, comment="neue Versionen")
    verknuepft: Mapped[int] = mapped_column(Integer, nullable=False, default=0, comment="Dubletten in Gruppen")
    fehler: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    details: Mapped[dict | None] = mapped_column(JsonSpalte)
    # Läufe des Notebooks (Phase 11, Revision 0007): Rechnername und Lauf-ID dort; None = Serverlauf
    herkunft: Mapped[str | None] = mapped_column(String(63))
    herkunft_id: Mapped[int | None] = mapped_column(Integer)


class WarnungZeile(Basis):
    __tablename__ = "warnung"
    __table_args__ = (
        Index("ix_warnung_offen", "erledigt_am", "stufe"),
        UniqueConstraint("schluessel", name="uq_warnung_schluessel"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    erstellt_am: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    stufe: Mapped[str] = mapped_column(String(8), nullable=False)
    art: Mapped[str] = mapped_column(String(32), nullable=False, comment="z. B. einbruch, uebergabe, platz, validierung")
    quelle: Mapped[str | None] = mapped_column(String(63))
    nachricht: Mapped[str] = mapped_column(Text, nullable=False)
    lauf_id: Mapped[int | None] = mapped_column(ForeignKey("laufprotokoll.id", ondelete="SET NULL"))
    erledigt_am: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Dashboard (Phase 11, Revision 0007): Bezugstag, erwarteter und tatsächlicher Wert, Auslösegrund;
    # Schlüssel für die wiederholbare Warnungsprüfung (z. B. einbruch|doe|2026-11-10)
    bezugstag: Mapped[date | None] = mapped_column(Date)
    erwartet: Mapped[str | None] = mapped_column(String(64))
    tatsaechlich: Mapped[str | None] = mapped_column(String(64))
    grund: Mapped[str | None] = mapped_column(Text)
    schluessel: Mapped[str | None] = mapped_column(String(255))


class UnterlagenZeile(Basis):
    """Geladene Vergabeunterlagen, eine Zeile je Version (Revision 0015, 1.12.2026). Verknüpft über (quelle, quell_id),
    damit ein neu eingelesener Bestand sie nicht verliert; siehe ``ausschreibungen.unterlagen``."""

    __tablename__ = "unterlagen"
    __table_args__ = (
        UniqueConstraint("familie", "schluessel", "version", name="uq_unterlagen"),
        Index("ix_unterlagen_quell_id", "quell_id"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    familie: Mapped[str] = mapped_column(String(8), nullable=False)
    schluessel: Mapped[str] = mapped_column(String(255), nullable=False)
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    quelle: Mapped[str] = mapped_column(String(63), nullable=False)
    quell_id: Mapped[str] = mapped_column(String(255), nullable=False)
    url: Mapped[str] = mapped_column(Text, nullable=False)
    abgerufen_am: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    ordner: Mapped[str] = mapped_column(String(255), nullable=False, comment="relativ zu /srv/ausschreibungen/unterlagen")
    bytes: Mapped[int] = mapped_column(BigInteger, nullable=False)
    dateien: Mapped[list] = mapped_column(JsonSpalte, nullable=False, comment="name, titel, bytes, sha256")


class UnterlagenStandZeile(Basis):
    """Letzter Versuch des Unterlagen-Laufs je Verfahren (Revision 0017, 9.12.2026): Zustand des Notebook-Stands
    (geladen, keine, fehler, gesperrt, zu_gross, ohne_plattform), Grund und Zeitpunkt; die Tabelle wird bei jeder Übergabe
    ersetzt. Anzeige über ``ausschreibungen.unterlagen.abholstand``."""

    __tablename__ = "unterlagen_stand"
    __table_args__ = (Index("ix_unterlagen_stand_quell_id", "quell_id"),)

    familie: Mapped[str] = mapped_column(String(8), primary_key=True)
    schluessel: Mapped[str] = mapped_column(String(255), primary_key=True)
    quelle: Mapped[str] = mapped_column(String(63), nullable=False)
    quell_id: Mapped[str] = mapped_column(String(255), nullable=False)
    zustand: Mapped[str] = mapped_column(String(20), nullable=False)
    hinweis: Mapped[str | None] = mapped_column(Text)
    versucht_am: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    versuche: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")


class FundstelleZeile(Basis):
    """Bekanntmachung, die eine Plattform listet, deren Rohdatei aber unter einer anderen Plattform derselben
    Spiegelgruppe liegt (Revision 0008, 12.11.2026). Übernommen aus ``raw/incoming/_logs/fundstellen.jsonl``;
    zusammen mit ``bekanntmachung.quelle`` ergibt das, auf welchen Plattformen es welchen Text gibt."""

    __tablename__ = "fundstelle"
    __table_args__ = (
        UniqueConstraint("quelle", "quell_id", name="uq_fundstelle"),
        Index("ix_fundstelle_bekannt", "bekannt_bei", "quell_id"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    quelle: Mapped[str] = mapped_column(String(63), nullable=False, comment="Plattform, die den Eintrag listet")
    quell_id: Mapped[str] = mapped_column(String(255), nullable=False)
    bekannt_bei: Mapped[str] = mapped_column(String(63), nullable=False, comment="Plattform, unter der die Bekanntmachung geladen ist")
    titel: Mapped[str | None] = mapped_column(Text)
    veroeffentlicht_am: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    erstmals_am: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    zuletzt_am: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


def _belegte_verfahrensart(zeile) -> str | None:
    """Verfahrensart ohne die Vorbelegung von plattform-aumass: fremde Ausschreibungen ohne Vergaberegime heißen dort
    immer „Öffentliche Ausschreibung (NÖ)“, auch EU-weite (der Parser lässt ``eu`` dann offen)."""
    if zeile.quelle == "plattform-aumass" and zeile.eu is None and zeile.vergabeordnung is None:
        return None
    return zeile.verfahrensart


def _belegte_ordnung(zeile) -> str | None:
    """Vergabeordnung ohne „VOB/A“ bei bloßer „Vorinformation“: außer bei bayvebe (Ankündigung nach § 20 VOB/A) meist EU-weit."""
    if zeile.vergabeordnung == "VOB/A" and zeile.verfahrensart == "Vorinformation" and zeile.quelle != "bayvebe":
        return None
    return zeile.vergabeordnung


def eu_status_setzen(zeile: BekanntmachungZeile) -> bool:
    """Leitet ``eu_status`` und seine Herkunft neu ab (auch nach nachgetragenem Volltext); True bei Änderung."""
    neu = ableiten(zeile.eu, zeile.ted_nummer, _belegte_ordnung(zeile), _belegte_verfahrensart(zeile),
                   (zeile.titel, zeile.kurzbeschreibung, zeile.langbeschreibung, zeile.volltext))
    if neu == (zeile.eu_status, zeile.eu_status_herkunft):
        return False
    zeile.eu_status, zeile.eu_status_herkunft = neu
    return True


def aufhebung_setzen(zeile: BekanntmachungZeile) -> bool:
    """Leitet ``aufhebung`` und ihre Herkunft neu ab (auch nach nachgetragenem Volltext); True bei Änderung."""
    neu = aufhebung_ableiten((zeile.felder or {}).get("aufhebung"), zeile.titel, zeile.volltext)
    if neu == (zeile.aufhebung, zeile.aufhebung_herkunft):
        return False
    zeile.aufhebung, zeile.aufhebung_herkunft = neu
    return True


def aufhebung_bestand(sitzung, schreiben: bool = False, angabe=None, stapel: int = 500, melden=lambda _: None):
    """Aufhebungen im Bestand ableiten; liefert (geprüft, [(id, quelle, art, alt, neu, herkunft, titel)] der Änderungen). ``angabe(zeile)``
    ergänzt die Angabe der Quelle für Zeilen, deren Dump sie noch nicht enthält (eForms-XML des Archivs); sie wird mitgeschrieben."""
    from sqlalchemy import select

    B = BekanntmachungZeile
    ids = list(sitzung.scalars(select(B.id).order_by(B.id)))
    spalten = (B.id, B.quelle, B.bekanntmachungsart, B.titel, B.volltext, B.felder, B.rohdatei, B.aufhebung, B.aufhebung_herkunft)
    aenderungen = []
    for start in range(0, len(ids), stapel):
        for z in sitzung.execute(select(*spalten).where(B.id.in_(ids[start : start + stapel]))).all():
            quelle = (z.felder or {}).get("aufhebung") or (angabe(z) if angabe else None)
            neu = aufhebung_ableiten(quelle, z.titel, z.volltext)
            if neu == (z.aufhebung, z.aufhebung_herkunft):
                continue
            aenderungen.append((z.id, z.quelle, z.bekanntmachungsart, z.aufhebung, neu[0], neu[1], z.titel))
            if schreiben:
                werte = {"aufhebung": neu[0], "aufhebung_herkunft": neu[1]}
                if quelle:
                    werte["felder"] = (z.felder or {}) | {"aufhebung": quelle}
                sitzung.execute(B.__table__.update().where(B.__table__.c.id == z.id).values(**werte))
        if schreiben:
            sitzung.commit()
        if start // stapel % 20 == 19:
            melden(f"  … {min(start + stapel, len(ids))} von {len(ids)}, {len(aenderungen)} Aufhebungen")
    return len(ids), aenderungen


def eu_status_bestand(sitzung, alle: bool = False, stapel: int = 500, melden=lambda _: None) -> tuple[int, int]:
    """EU-Status im Bestand ableiten, ohne ``alle`` nur für Zeilen ohne Status; liefert (geprüft, geändert)."""
    from sqlalchemy import select

    B = BekanntmachungZeile
    spalten = (B.id, B.quelle, B.eu, B.ted_nummer, B.vergabeordnung, B.verfahrensart, B.titel, B.kurzbeschreibung, B.langbeschreibung, B.volltext,
               B.eu_status, B.eu_status_herkunft)
    abfrage = select(B.id).order_by(B.id)
    ids = list(sitzung.scalars(abfrage if alle else abfrage.where(B.eu_status.is_(None))))
    geaendert = 0
    for start in range(0, len(ids), stapel):
        for z in sitzung.execute(select(*spalten).where(B.id.in_(ids[start : start + stapel]))).all():
            neu = ableiten(z.eu, z.ted_nummer, _belegte_ordnung(z), _belegte_verfahrensart(z), (z.titel, z.kurzbeschreibung, z.langbeschreibung, z.volltext))
            if neu != (z.eu_status, z.eu_status_herkunft):
                sitzung.execute(B.__table__.update().where(B.__table__.c.id == z.id).values(eu_status=neu[0], eu_status_herkunft=neu[1]))
                geaendert += 1
        sitzung.commit()
        if start // stapel % 20 == 19:
            melden(f"  … {min(start + stapel, len(ids))} von {len(ids)}, {geaendert} geändert")
    return len(ids), geaendert


def zeile_aus_modell(modell: Bekanntmachung, importiert_am: datetime) -> BekanntmachungZeile:
    """Überträgt ein validiertes Modell in eine Tabellenzeile."""
    lage = verorten(
        modell.ausfuehrungsorte,
        modell.auftraggeber.plz if modell.auftraggeber else None,
        modell.auftraggeber.ort if modell.auftraggeber else None,
        modell.bundesland,
        modell.land,
    ) or (None, None, None)
    zeile = BekanntmachungZeile(
        breite=lage[0],
        laenge=lage[1],
        ort_herkunft=lage[2],
        quelle=modell.quelle,
        quell_id=modell.quell_id,
        version=modell.version,
        quell_url=modell.quell_url,
        abgerufen_am=modell.abgerufen_am,
        inhalts_hash=modell.inhalts_hash,
        bekanntmachungsart=modell.bekanntmachungsart,
        titel=modell.titel,
        auftraggeber_name=modell.auftraggeber_name,
        sprache=modell.sprache,
        eu=modell.eu,
        ted_nummer=modell.ted_nummer,
        original_nr=modell.original_nr,
        referenznummer=modell.referenznummer,
        eforms_notice_type=modell.eforms_notice_type,
        auftraggeber_ort=_plz_ort(modell)[1],
        auftraggeber_plz=_plz_ort(modell)[0],
        verfahrensart=modell.verfahrensart,
        verfahrensart_eforms=modell.verfahrensart_eforms,
        vergabeordnung=modell.vergabeordnung,
        kurzbeschreibung=modell.kurzbeschreibung,
        langbeschreibung=modell.langbeschreibung,
        cpv_haupt=modell.cpv_codes[0] if modell.cpv_codes else None,
        cpv_codes=list(modell.cpv_codes),
        nuts_codes=list(modell.nuts_codes),
        ausfuehrungsorte=list(modell.ausfuehrungsorte),
        aufteilung_in_lose=modell.aufteilung_in_lose,
        lose=[los.model_dump(mode="json") for los in modell.lose],
        ausfuehrungsbeginn=modell.ausfuehrungsbeginn,
        ausfuehrungsende=modell.ausfuehrungsende,
        vergabeunterlagen_url=modell.vergabeunterlagen_url,
        angebotsfrist=modell.angebotsfrist,
        teilnahmefrist=modell.teilnahmefrist,
        bindefrist=modell.bindefrist,
        eroeffnungstermin=modell.eroeffnungstermin,
        veroeffentlicht_am=modell.veroeffentlicht_am,
        eingang_am=modell.abgerufen_am,
        auftragswert=modell.auftragswert,
        auftragnehmer=[a.model_dump(mode="json") for a in modell.auftragnehmer] or None,
        volltext=modell.volltext,
        volltext_quelle=modell.volltext_quelle,
        volltext_html=modell.volltext_html,
        leistungstext=modell.leistungstext,
        leistungstext_quelle=modell.leistungstext_quelle,
        auftragsart=modell.auftragsart,
        kategorien=list(modell.kategorien),
        # 26.11.2026: ohne Bundesland (und ohne deutschen NUTS-Code) aus der PLZ von Auftraggeber bzw. Ausführungsort
        bundesland=modell.bundesland or bundesland_aus_plz(_plz_ort(modell)[0], modell.ausfuehrungsorte, modell.land),
        land=modell.land,
        verfahrenskennung=modell.verfahrenskennung,
        vorgaenger_bekanntmachungen=list(modell.vorgaenger_bekanntmachungen) or None,
        felder=modell.model_dump(mode="json", exclude=VOLLTEXT_FELDER),
        importiert_am=importiert_am,
    )
    eu_status_setzen(zeile)
    aufhebung_setzen(zeile)
    return zeile


def _plz_ort(modell: Bekanntmachung) -> tuple[str | None, str | None]:
    """PLZ und Ort für die Spalten; von der Quelle vertauschte Felder werden hier getauscht (Datenprüfung 26.11.2026)."""
    from ausschreibungen.model.schema import plz_ort_getauscht

    if modell.auftraggeber is None:
        return None, None
    plz, ort = modell.auftraggeber.plz, modell.auftraggeber.ort
    return (ort, plz) if plz_ort_getauscht(plz, ort) else (plz, ort)


VOLLTEXT_FELDER = frozenset({"volltext", "volltext_quelle", "volltext_html", "leistungstext", "leistungstext_quelle"})


def modell_aus_zeile(zeile: BekanntmachungZeile) -> Bekanntmachung:
    """Liest das vollständige Modell aus dem gespeicherten Dump zurück (validiert erneut); Volltext und
    Leistungstext kommen aus ihren Spalten, damit sie nicht doppelt gespeichert werden."""
    return Bekanntmachung.model_validate(
        zeile.felder
        | {"volltext": zeile.volltext, "volltext_quelle": zeile.volltext_quelle, "volltext_html": zeile.volltext_html,
           "leistungstext": zeile.leistungstext, "leistungstext_quelle": zeile.leistungstext_quelle}
    )
