"""Status-SQLite des Notebooks: gesehen, Hash, Abrufzeit, Fehler, Übergabestatus, Fortschritt
und Laufprotokoll (GOAL.md Abschnitt 4 und 6).

Die Datei liegt unter ``<daten>/state/crawler.sqlite``. Sie ist ein lokaler Arbeitsstand,
keine Fachdatenbank; die Tabellen werden mit ``create_all`` angelegt (keine Alembic-Migration).
``lauf`` hat dieselben Spalten wie ``laufprotokoll`` auf dem Server, damit Phase 5 die
Einträge 1:1 übertragen kann.
"""

from __future__ import annotations

import socket
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from sqlalchemy import JSON, DateTime, Integer, String, Text, UniqueConstraint, create_engine, func, inspect, select, text
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column


def jetzt() -> datetime:
    return datetime.now(timezone.utc)


def _iso(zeit: datetime | None) -> str | None:
    if zeit is None:
        return None
    return zeit.replace(tzinfo=zeit.tzinfo or timezone.utc).isoformat()


class StatusBasis(DeclarativeBase):
    pass


class Gesehen(StatusBasis):
    __tablename__ = "gesehen"
    __table_args__ = (UniqueConstraint("quelle", "quell_id", "version", name="uq_gesehen"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    quelle: Mapped[str] = mapped_column(String(63), nullable=False, index=True)
    quell_id: Mapped[str] = mapped_column(String(255), nullable=False)
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    inhalts_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    pfad: Mapped[str] = mapped_column(Text, nullable=False, comment="relativ zu raw/")
    abgerufen_am: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    geaendert_am: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    uebergeben_am: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), comment="Übergabestatus: NULL = offen, sonst vom Server bestätigt")
    geloescht_am: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), comment="Rohdatei nach Vorhaltefrist vom Notebook entfernt (cleanup)")
    fehler: Mapped[str | None] = mapped_column(Text, comment="letzter Parse- oder Abruffehler")


class Fortschritt(StatusBasis):
    __tablename__ = "fortschritt"
    __table_args__ = (UniqueConstraint("quelle", "schluessel", name="uq_fortschritt"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    quelle: Mapped[str] = mapped_column(String(63), nullable=False, index=True)
    schluessel: Mapped[str] = mapped_column(String(64), nullable=False, comment="z. B. Veröffentlichungstag")
    status: Mapped[str] = mapped_column(String(16), nullable=False, comment="fertig | teilweise | leer | fehler")
    anzahl: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    aktualisiert_am: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class Lauf(StatusBasis):
    __tablename__ = "lauf"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    art: Mapped[str] = mapped_column(String(16), nullable=False)
    quelle: Mapped[str | None] = mapped_column(String(63))
    modus: Mapped[str | None] = mapped_column(String(32))
    gestartet_am: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    beendet_am: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="laeuft")
    verarbeitet: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    neu: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    geaendert: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    verknuepft: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    fehler: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    details: Mapped[dict | None] = mapped_column(JSON)


class Fundstelle(StatusBasis):
    """Eine Bekanntmachung, die ein Spiegel listet, aber schon unter einer anderen Plattform derselben
    Spiegelgruppe geladen ist (12.11.2026). Sie wird nicht noch einmal abgerufen; die Zeile hält fest,
    dass es den Text auch hier gibt (Übergabe als ``_logs/fundstellen.jsonl``)."""

    __tablename__ = "fundstelle"
    __table_args__ = (UniqueConstraint("quelle", "quell_id", name="uq_fundstelle"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    quelle: Mapped[str] = mapped_column(String(63), nullable=False, index=True, comment="der Spiegel")
    quell_id: Mapped[str] = mapped_column(String(255), nullable=False)
    bekannt_bei: Mapped[str] = mapped_column(String(63), nullable=False, comment="Plattform, unter der die Rohdatei liegt")
    titel: Mapped[str | None] = mapped_column(Text, comment="Titel laut Liste des Spiegels")
    veroeffentlicht_am: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    erstmals_am: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    zuletzt_am: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class Zuordnung(StatusBasis):
    """Kennung einer Bekanntmachung im Portal → Quell-ID beim Original (14.11.2026): Die RIB-Ansichten der
    Landesportale (SH, Berlin) verlinken nur ``platformId/tenderId``; erst die Weiterleitung von RIB nennt die
    Quell-ID von ``meinauftrag-rib``. Sie wird je Eintrag einmal abgefragt und hier gemerkt."""

    __tablename__ = "zuordnung"
    __table_args__ = (UniqueConstraint("quelle", "schluessel", name="uq_zuordnung"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    quelle: Mapped[str] = mapped_column(String(63), nullable=False, index=True)
    schluessel: Mapped[str] = mapped_column(String(255), nullable=False, comment="Kennung im Portal")
    quell_id: Mapped[str] = mapped_column(String(255), nullable=False, comment="Quell-ID beim Original")
    ermittelt_am: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class Listenstand(StatusBasis):
    """Wächter (02.12.2026): wie viele Einträge eine Liste zuletzt lieferte. Güstrow lieferte nach dem Umbau der Website zwei Wochen
    lang 0 Einträge ohne Fehler; die Warnung erscheint, sobald eine Liste mit früheren Einträgen leer ist, einmal je Ausfall."""

    __tablename__ = "listenstand"
    __table_args__ = (UniqueConstraint("quelle", "liste", name="uq_listenstand"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    quelle: Mapped[str] = mapped_column(String(63), nullable=False, index=True)
    liste: Mapped[str] = mapped_column(Text, nullable=False, comment="Adresse der Vergabeseite")
    anzahl: Mapped[int] = mapped_column(Integer, nullable=False, comment="Einträge, als die Liste zuletzt nicht leer war")
    zuletzt_am: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, comment="zuletzt nicht leer")
    leer_seit: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class Warnung(StatusBasis):
    """Warnungen für das Dashboard (GOAL.md Abschnitt 11): Übergabe dreimal fehlgeschlagen, Platz über 80 %."""

    __tablename__ = "warnung"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    zeitpunkt: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    art: Mapped[str] = mapped_column(String(32), nullable=False, comment="uebergabe | platz | ...")
    quelle: Mapped[str | None] = mapped_column(String(63))
    text: Mapped[str] = mapped_column(Text, nullable=False)


class Status:
    """Zugriff auf die Status-Datenbank. Eine Instanz je Lauf; mehrere Prozesse gleichzeitig sind erlaubt."""

    # 300 s: SQLite reiht wartende Schreiber nicht ein, sondern lässt sie in Abständen neu versuchen; ein
    # Prozess mit vielen Commits in dichter Folge kann einen anderen deshalb länger aussperren (11.11.2026:
    # RIB-Nachladen brach nach 120 s ab, während doe Tausende Einzel-Commits schrieb; seitdem gesammelt)
    WARTEZEIT_S = 300.0

    def __init__(self, pfad: str | Path) -> None:
        self.pfad = Path(pfad)
        self.pfad.parent.mkdir(parents=True, exist_ok=True)
        # Der Nachtlauf crawlt mehrere Plattformen parallel in eigenen Prozessen (11.11.2026). SQLite
        # sperrt die Datei beim Schreiben; ein zweiter Schreiber wartet bis zu WARTEZEIT_S statt sofort
        # mit „database is locked“ abzubrechen. Kein WAL: die Datei liegt auf dem Windows-Laufwerk (9p),
        # dort ist das gemeinsame Speichersegment des WAL nicht verlässlich; die Dateisperren des
        # Rollback-Journals wirken dort über Prozessgrenzen (geprüft 11.11.2026).
        self.engine = create_engine(f"sqlite:///{self.pfad.as_posix()}", future=True, connect_args={"timeout": self.WARTEZEIT_S})
        StatusBasis.metadata.create_all(self.engine)
        self._spalten_ergaenzen()

    def _spalten_ergaenzen(self) -> None:
        """create_all legt keine neuen Spalten in bestehenden Tabellen an; später ergänzte Spalten
        (Phase 5: gesehen.geloescht_am) werden hier per ALTER TABLE nachgezogen."""
        vorhanden = {s["name"] for s in inspect(self.engine).get_columns("gesehen")}
        with self.engine.begin() as verbindung:
            for spalte in Gesehen.__table__.columns:
                if spalte.name not in vorhanden:
                    verbindung.execute(text(f"ALTER TABLE gesehen ADD COLUMN {spalte.name} {spalte.type.compile(self.engine.dialect)}"))

    def sitzung(self) -> Session:
        return Session(self.engine)

    # --- gesehen ---

    def gesehen(self, quelle: str, quell_id: str, version: int) -> Gesehen | None:
        with self.sitzung() as s:
            return s.scalar(select(Gesehen).where(Gesehen.quelle == quelle, Gesehen.quell_id == quell_id, Gesehen.version == version))

    def merken(self, quelle: str, quell_id: str, version: int, inhalts_hash: str, pfad: str, abgerufen_am: datetime, geaendert_am: datetime | None, fehler: str | None) -> str:
        """Trägt eine Rohdatei ein. Liefert 'neu', 'geaendert' oder 'unveraendert'."""
        with self.sitzung() as s:
            zeile = s.scalar(select(Gesehen).where(Gesehen.quelle == quelle, Gesehen.quell_id == quell_id, Gesehen.version == version))
            if zeile is None:
                s.add(Gesehen(quelle=quelle, quell_id=quell_id, version=version, inhalts_hash=inhalts_hash, pfad=pfad, abgerufen_am=abgerufen_am, geaendert_am=geaendert_am, fehler=fehler))
                s.commit()
                return "neu"
            if zeile.inhalts_hash == inhalts_hash:
                if fehler != zeile.fehler:
                    zeile.fehler = fehler
                    s.commit()
                return "unveraendert"
            zeile.inhalts_hash = inhalts_hash
            zeile.pfad = pfad
            zeile.abgerufen_am = abgerufen_am
            zeile.geaendert_am = geaendert_am
            zeile.uebergeben_am = None
            zeile.geloescht_am = None
            zeile.fehler = fehler
            s.commit()
            return "geaendert"

    def anzahl_gesehen(self, quelle: str | None = None) -> int:
        with self.sitzung() as s:
            abfrage = select(func.count()).select_from(Gesehen)
            if quelle:
                abfrage = abfrage.where(Gesehen.quelle == quelle)
            return int(s.scalar(abfrage) or 0)

    def quell_ids(self, quellen: tuple[str, ...] | list[str]) -> dict[str, str]:
        """Quell-ID → Plattform für alle Rohdateien der genannten Plattformen (die erste in der
        Reihenfolge von ``quellen`` gewinnt); Begleitdateien ausgenommen."""
        if not quellen:
            return {}
        rang = {q: i for i, q in enumerate(quellen)}
        ergebnis: dict[str, str] = {}
        with self.sitzung() as s:
            for quelle, quell_id in s.execute(select(Gesehen.quelle, Gesehen.quell_id).where(Gesehen.quelle.in_(list(quellen)))):
                if "#" in quell_id:  # Begleitdatei (begleit.status_id)
                    continue
                if quell_id not in ergebnis or rang[quelle] < rang[ergebnis[quell_id]]:
                    ergebnis[quell_id] = quelle
        return ergebnis

    def fassungen(self, quelle: str) -> set[tuple[str, int]]:
        """(Quell-ID klein geschrieben, Version) aller Bekanntmachungen einer Plattform, ohne Begleitdateien (TED-Abgleich, 19.12.2026)."""
        with self.sitzung() as s:
            return {(q.lower(), v) for q, v in s.execute(select(Gesehen.quell_id, Gesehen.version).where(Gesehen.quelle == quelle)) if "#" not in q}

    # --- Fundstellen (Spiegel, 12.11.2026) ---

    def fundstellen_ids(self, quelle: str) -> set[str]:
        with self.sitzung() as s:
            return set(s.scalars(select(Fundstelle.quell_id).where(Fundstelle.quelle == quelle)))

    def liste_merken(self, quelle: str, liste: str, anzahl: int) -> str | None:
        """Stand einer Liste fortschreiben; ein Hinweistext, wenn sie leer ist und früher Einträge hatte. Beim ersten Mal kommt
        zusätzlich eine Warnung für das Dashboard dazu."""
        zeit = jetzt()
        with self.sitzung() as s:
            zeile = s.scalar(select(Listenstand).where(Listenstand.quelle == quelle, Listenstand.liste == liste))
            if anzahl:
                if zeile is None:
                    s.add(Listenstand(quelle=quelle, liste=liste, anzahl=anzahl, zuletzt_am=zeit))
                else:
                    zeile.anzahl, zeile.zuletzt_am, zeile.leer_seit = anzahl, zeit, None
                s.commit()
                return None
            if zeile is None:
                return None
            text = f"0 Einträge, zuletzt {zeile.anzahl} am {zeile.zuletzt_am:%d.%m.%Y}"
            if zeile.leer_seit is None:
                zeile.leer_seit = zeit
                s.add(Warnung(zeitpunkt=zeit, art="leere_liste", quelle=quelle, text=f"{liste}: {text}"))
                s.commit()
            return text

    def fundstellen_merken(self, quelle: str, eintraege: list[tuple[str, str, str | None, datetime | None]]) -> int:
        """(quell_id, bekannt_bei, titel, veröffentlicht) eintragen bzw. ``zuletzt_am`` fortschreiben, in
        einer Transaktion. Liefert die Zahl neuer Fundstellen."""
        if not eintraege:
            return 0
        zeit = jetzt()
        neu = 0
        with self.sitzung() as s:
            vorhanden = {z.quell_id: z for z in s.scalars(select(Fundstelle).where(Fundstelle.quelle == quelle, Fundstelle.quell_id.in_([e[0] for e in eintraege])))}
            for quell_id, bekannt_bei, titel, veroeffentlicht in eintraege:
                zeile = vorhanden.get(quell_id)
                if zeile is None:
                    zeile = vorhanden[quell_id] = Fundstelle(quelle=quelle, quell_id=quell_id, bekannt_bei=bekannt_bei, titel=titel,
                                                             veroeffentlicht_am=veroeffentlicht, erstmals_am=zeit, zuletzt_am=zeit)
                    s.add(zeile)
                    neu += 1
                else:
                    zeile.bekannt_bei, zeile.zuletzt_am = bekannt_bei, zeit
                    zeile.titel = titel or zeile.titel
                    zeile.veroeffentlicht_am = veroeffentlicht or zeile.veroeffentlicht_am
            s.commit()
        return neu

    # --- Zuordnung Portal-Kennung → Quell-ID (RIB-Ansichten, 14.11.2026) ---

    def zuordnungen(self, quelle: str) -> dict[str, str]:
        with self.sitzung() as s:
            return {z.schluessel: z.quell_id for z in s.scalars(select(Zuordnung).where(Zuordnung.quelle == quelle))}

    def zuordnungen_merken(self, quelle: str, paare: list[tuple[str, str]]) -> None:
        """(Kennung im Portal, Quell-ID) eintragen bzw. überschreiben, in einer Transaktion."""
        if not paare:
            return
        zeit = jetzt()
        with self.sitzung() as s:
            vorhanden = {z.schluessel: z for z in s.scalars(select(Zuordnung).where(Zuordnung.quelle == quelle, Zuordnung.schluessel.in_([p[0] for p in paare])))}
            for schluessel, quell_id in paare:
                zeile = vorhanden.get(schluessel)
                if zeile is None:
                    s.add(Zuordnung(quelle=quelle, schluessel=schluessel, quell_id=quell_id, ermittelt_am=zeit))
                else:
                    zeile.quell_id, zeile.ermittelt_am = quell_id, zeit
            s.commit()

    def anzahl_fundstellen(self, quelle: str | None = None) -> int:
        with self.sitzung() as s:
            abfrage = select(func.count()).select_from(Fundstelle)
            if quelle:
                abfrage = abfrage.where(Fundstelle.quelle == quelle)
            return int(s.scalar(abfrage) or 0)

    def fundstellen_export(self) -> list[dict]:
        """Alle Fundstellen als JSON-fähige Dicts (Übergabe nach raw/incoming/_logs/fundstellen.jsonl)."""
        with self.sitzung() as s:
            return [
                {"quelle": z.quelle, "quell_id": z.quell_id, "bekannt_bei": z.bekannt_bei, "titel": z.titel,
                 "veroeffentlicht_am": _iso(z.veroeffentlicht_am), "erstmals_am": _iso(z.erstmals_am), "zuletzt_am": _iso(z.zuletzt_am)}
                for z in s.scalars(select(Fundstelle).order_by(Fundstelle.id))
            ]

    # --- Übergabe (Phase 5) ---

    def offene_uebergaben(self) -> list[Gesehen]:
        """Rohdateien mit Übergabestatus „offen“ (noch nicht vom Server bestätigt), älteste zuerst."""
        with self.sitzung() as s:
            s.expire_on_commit = False
            return list(s.scalars(select(Gesehen).where(Gesehen.uebergeben_am.is_(None), Gesehen.geloescht_am.is_(None)).order_by(Gesehen.id)))

    def uebergabe_bestaetigen(self, pfade: list[str], zeitpunkt: datetime | None = None) -> int:
        """Setzt den Übergabestatus der genannten Rohdateien (Pfad relativ zu raw/) auf „bestätigt“."""
        if not pfade:
            return 0
        zeitpunkt = zeitpunkt or jetzt()
        with self.sitzung() as s:
            zeilen = list(s.scalars(select(Gesehen).where(Gesehen.pfad.in_(pfade), Gesehen.uebergeben_am.is_(None))))
            for zeile in zeilen:
                zeile.uebergeben_am = zeitpunkt
            s.commit()
            return len(zeilen)

    def anzahl_uebergeben(self, quelle: str | None = None) -> tuple[int, int]:
        """(bestätigt, offen) je Quelle oder gesamt."""
        with self.sitzung() as s:
            basis = select(func.count()).select_from(Gesehen)
            if quelle:
                basis = basis.where(Gesehen.quelle == quelle)
            bestaetigt = int(s.scalar(basis.where(Gesehen.uebergeben_am.is_not(None))) or 0)
            offen = int(s.scalar(basis.where(Gesehen.uebergeben_am.is_(None), Gesehen.geloescht_am.is_(None))) or 0)
            return bestaetigt, offen

    def bestaetigt_vor(self, tage: int) -> list[Gesehen]:
        """Bestätigte, noch vorhandene Rohdateien, deren Bestätigung mindestens `tage` Tage zurückliegt (cleanup)."""
        grenze = jetzt() - timedelta(days=tage)
        with self.sitzung() as s:
            s.expire_on_commit = False
            zeilen = s.scalars(select(Gesehen).where(Gesehen.uebergeben_am.is_not(None), Gesehen.geloescht_am.is_(None)).order_by(Gesehen.id))
            # SQLite verliert die Zeitzone beim Lesen; der Vergleich läuft deshalb in Python.
            return [z for z in zeilen if z.uebergeben_am.replace(tzinfo=z.uebergeben_am.tzinfo or timezone.utc) <= grenze]

    def geloescht_markieren(self, pfade: list[str]) -> int:
        if not pfade:
            return 0
        with self.sitzung() as s:
            zeilen = list(s.scalars(select(Gesehen).where(Gesehen.pfad.in_(pfade), Gesehen.geloescht_am.is_(None))))
            for zeile in zeilen:
                zeile.geloescht_am = jetzt()
            s.commit()
            return len(zeilen)

    # --- Warnungen ---

    def warnung_eintragen(self, art: str, text_: str, quelle: str | None = None) -> None:
        with self.sitzung() as s:
            s.add(Warnung(zeitpunkt=jetzt(), art=art, quelle=quelle, text=text_))
            s.commit()

    def warnungen(self, limit: int = 20) -> list[Warnung]:
        with self.sitzung() as s:
            return list(s.scalars(select(Warnung).order_by(Warnung.id.desc()).limit(limit)))

    # --- Fortschritt ---

    def fortschritt(self, quelle: str, schluessel: str) -> Fortschritt | None:
        with self.sitzung() as s:
            return s.scalar(select(Fortschritt).where(Fortschritt.quelle == quelle, Fortschritt.schluessel == schluessel))

    def fortschritt_setzen(self, quelle: str, schluessel: str, status: str, anzahl: int) -> None:
        with self.sitzung() as s:
            zeile = s.scalar(select(Fortschritt).where(Fortschritt.quelle == quelle, Fortschritt.schluessel == schluessel))
            if zeile is None:
                s.add(Fortschritt(quelle=quelle, schluessel=schluessel, status=status, anzahl=anzahl, aktualisiert_am=jetzt()))
            else:
                zeile.status, zeile.anzahl, zeile.aktualisiert_am = status, anzahl, jetzt()
            s.commit()

    def fortschritt_setzen_viele(self, quelle: str, eintraege: list[tuple[str, str, int]]) -> None:
        """Wie ``fortschritt_setzen`` für viele Schlüssel in einer Transaktion (seltener sperren)."""
        if not eintraege:
            return
        with self.sitzung() as s:
            vorhanden = {z.schluessel: z for z in s.scalars(select(Fortschritt).where(Fortschritt.quelle == quelle, Fortschritt.schluessel.in_([e[0] for e in eintraege])))}
            zeit = jetzt()
            for schluessel, status, anzahl in eintraege:
                zeile = vorhanden.get(schluessel)
                if zeile is None:
                    zeile = vorhanden[schluessel] = Fortschritt(quelle=quelle, schluessel=schluessel, status=status, anzahl=anzahl, aktualisiert_am=zeit)
                    s.add(zeile)
                else:
                    zeile.status, zeile.anzahl, zeile.aktualisiert_am = status, anzahl, zeit
            s.commit()

    def schluessel_mit_status(self, quelle: str, status: str) -> set[str]:
        with self.sitzung() as s:
            return set(s.scalars(select(Fortschritt.schluessel).where(Fortschritt.quelle == quelle, Fortschritt.status == status)))

    def fertige_schluessel(self, quelle: str) -> set[str]:
        return self.schluessel_mit_status(quelle, "fertig")

    def letzter_fertiger_tag(self, quelle: str) -> date | None:
        tage = [t for t in self.fertige_schluessel(quelle) if len(t) == 10 and t[4] == "-" and t[7] == "-" and t[:4].isdigit()]
        return date.fromisoformat(max(tage)) if tage else None

    # --- Lauf ---

    def lauf_beginnen(self, art: str, quelle: str | None, modus: str | None) -> int:
        with self.sitzung() as s:
            lauf = Lauf(art=art, quelle=quelle, modus=modus, gestartet_am=jetzt(), status="laeuft")
            s.add(lauf)
            s.commit()
            return lauf.id

    def lauf_beenden(self, lauf_id: int, status: str, verarbeitet: int, neu: int, geaendert: int, fehler: int, details: dict | None = None) -> None:
        with self.sitzung() as s:
            lauf = s.get(Lauf, lauf_id)
            if lauf is None:
                return
            lauf.beendet_am = jetzt()
            lauf.status = status
            lauf.verarbeitet, lauf.neu, lauf.geaendert, lauf.fehler = verarbeitet, neu, geaendert, fehler
            lauf.details = details
            s.commit()

    def laeufe(self, quelle: str | None = None, limit: int = 20, art: str | None = None) -> list[Lauf]:
        with self.sitzung() as s:
            abfrage = select(Lauf).order_by(Lauf.id.desc()).limit(limit)
            if quelle:
                abfrage = abfrage.where(Lauf.quelle == quelle)
            if art:
                abfrage = abfrage.where(Lauf.art == art)
            return list(s.scalars(abfrage))

    def laeufe_export(self) -> list[dict]:
        """Alle Laufeinträge als JSON-fähige Dicts (Übergabe nach raw/incoming/_logs/, Abschnitt 6).
        Der Notebook-Name steht dabei, damit der Server Einträge mehrerer Quellen auseinanderhält."""
        notebook = socket.gethostname()
        with self.sitzung() as s:
            zeilen = s.scalars(select(Lauf).order_by(Lauf.id))
            return [
                {
                    "notebook": notebook,
                    "id": z.id,
                    "art": z.art,
                    "quelle": z.quelle,
                    "modus": z.modus,
                    "gestartet_am": _iso(z.gestartet_am),
                    "beendet_am": _iso(z.beendet_am),
                    "status": z.status,
                    "verarbeitet": z.verarbeitet,
                    "neu": z.neu,
                    "geaendert": z.geaendert,
                    "verknuepft": z.verknuepft,
                    "fehler": z.fehler,
                    "details": z.details,
                }
                for z in zeilen
            ]

    def quellen(self) -> list[str]:
        with self.sitzung() as s:
            return sorted(set(s.scalars(select(Gesehen.quelle).distinct())) | set(s.scalars(select(Lauf.quelle).distinct().where(Lauf.quelle.is_not(None)))))
