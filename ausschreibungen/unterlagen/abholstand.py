"""Abholstand der Vergabeunterlagen je Bekanntmachung für Suche und Detailseite (Wunsch des Nutzers 08.12.2026: „bei allen
Auftragsbekanntmachungen die Vergabeunterlagen-URL sehen und wissen, ob das Abholen geklappt hat, bzw. warum nicht und wann“).

Grundlage: geladene Versionen (Tabelle ``unterlagen``), der letzte Versuch des Laufs (``unterlagen_stand``, Revision 0017) und
dieselbe Auswahl wie ``auftraege.auftraege`` (Art, Frist, erkannte Plattform), damit „noch nicht versucht“ den Grund nennt."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime, timezone

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from ausschreibungen.model.tabellen import UnterlagenStandZeile, UnterlagenZeile
from ausschreibungen.unterlagen.auftraege import MINDESTREST, _umweg, erkennen

ARTEN = ("auftragsbekanntmachung", "berichtigung")

# Zustand des Laufs → Klartext; Hinweis des Abrufs folgt nach einem Doppelpunkt
TEXTE = {
    "geladen": "geladen",
    "keine": "nicht geladen – keine Unterlagen abrufbar",
    "fehler": "nicht geladen – Fehler beim Abruf",
    "gesperrt": "nicht geladen – Plattform verweigert den Abruf",
    "zu_gross": "nicht geladen – zu groß",
    "ohne_plattform": "nicht geladen – Plattform nicht freigegeben",
}


@dataclass
class Abholstand:
    url: str | None  # Adresse der Vergabeunterlagen (aus der Bekanntmachung, sonst die erkannte Plattformseite)
    zustand: str  # geladen | keine | fehler | gesperrt | zu_gross | ohne_plattform | offen | nicht_versucht | nicht_unterstuetzt | ohne_adresse
    text: str
    wann: datetime | None = None  # geladen: letzter Abruf; sonst letzter Versuch
    unterlagen_id: int | None = None  # neueste geladene Version (Detailseite)

    @property
    def geladen(self) -> bool:
        return self.zustand == "geladen"


@dataclass(frozen=True)
class Zeile:
    """Was der Abholstand von einer Bekanntmachung braucht."""

    id: int
    quelle: str
    quell_id: str
    quell_url: str | None
    vergabeunterlagen_url: str | None
    bekanntmachungsart: str
    angebotsfrist: datetime | None
    teilnahmefrist: datetime | None


def _utc(t: datetime | None) -> datetime | None:
    return t.replace(tzinfo=timezone.utc) if t is not None and t.tzinfo is None else t


def schluessel_der_zeile(z: Zeile) -> tuple[str, str, str] | None:
    """Wie ``auftraege.auftraege``: eine direkte Unterlagen-Adresse schlägt den Umweg über service.bund."""
    aus_quelle, aus_unterlagen = erkennen(z.quell_url), erkennen(z.vergabeunterlagen_url)
    if aus_quelle is not None and _umweg(z.quell_url):
        return aus_unterlagen or aus_quelle
    return aus_quelle or aus_unterlagen


def berechnen(sitzung: Session, zeilen: Iterable[Zeile], jetzt: datetime | None = None) -> dict[int, Abholstand]:
    """Abholstand je Bekanntmachungs-ID; Bekanntmachungen anderer Art (Vergaben, Vorinformationen) fehlen im Ergebnis."""
    jetzt = jetzt or datetime.now(timezone.utc)
    zeilen = [z for z in zeilen if z.bekanntmachungsart in ARTEN]
    if not zeilen:
        return {}
    schluessel = {z.id: schluessel_der_zeile(z) for z in zeilen}
    paare = {(g[0], g[1]) for g in schluessel.values() if g}
    qids = {z.quell_id for z in zeilen}
    u, s = UnterlagenZeile, UnterlagenStandZeile
    bedingung = u.quell_id.in_(qids)
    if paare:
        bedingung = or_(bedingung, u.schluessel.in_({p[1] for p in paare}))
    geladen: dict[tuple, UnterlagenZeile] = {}
    for zeile in sitzung.scalars(select(u).where(bedingung).order_by(u.version, u.id)):
        geladen[("fs", zeile.familie, zeile.schluessel)] = zeile  # die neueste Version gewinnt
        geladen[("qi", zeile.quelle, zeile.quell_id)] = zeile
    versuche: dict[tuple, UnterlagenStandZeile] = {}
    if paare:
        for st in sitzung.scalars(select(s).where(s.schluessel.in_({p[1] for p in paare}))):
            versuche[(st.familie, st.schluessel)] = st
    ergebnis = {}
    for z in zeilen:
        g = schluessel[z.id]
        url = z.vergabeunterlagen_url if (z.vergabeunterlagen_url or "").startswith(("https://", "http://")) else (g[2] if g else None)
        fertig = (geladen.get(("fs", g[0], g[1])) if g else None) or geladen.get(("qi", z.quelle, z.quell_id))
        if fertig is not None:
            ergebnis[z.id] = Abholstand(url, "geladen", f"geladen ({len(fertig.dateien)} Datei{'en' if len(fertig.dateien) != 1 else ''}, "
                                        f"{fertig.bytes / 1e6:.1f} MB)".replace(".", ","), _utc(fertig.abgerufen_am), fertig.id)
            continue
        st = versuche.get((g[0], g[1])) if g else None
        if st is not None and st.zustand == "geladen":
            ergebnis[z.id] = Abholstand(url, "uebertragung", "geladen, Übertragung auf den Server steht noch aus", _utc(st.versucht_am))
            continue
        if st is not None and st.zustand in TEXTE:
            text = TEXTE[st.zustand] + (f": {st.hinweis}" if st.hinweis else "")
            if st.zustand in ("fehler", "gesperrt") and st.versuche:
                text += f" (Versuch {st.versuche})"
            ergebnis[z.id] = Abholstand(url, st.zustand, text, _utc(st.versucht_am))
            continue
        frist = _utc(z.angebotsfrist or z.teilnahmefrist)
        if g is None:
            if url:
                ergebnis[z.id] = Abholstand(url, "nicht_unterstuetzt", "nicht versucht – diese Plattform holt der Unterlagen-Lauf noch nicht ab")
            else:
                ergebnis[z.id] = Abholstand(None, "ohne_adresse", "nicht versucht – die Bekanntmachung nennt keine Adresse der Vergabeunterlagen")
        elif frist is None:
            ergebnis[z.id] = Abholstand(url, "nicht_versucht", "nicht versucht – die Bekanntmachung nennt keine Frist")
        elif frist <= jetzt + MINDESTREST:
            ergebnis[z.id] = Abholstand(url, "nicht_versucht", "nicht versucht – Frist abgelaufen oder zu knapp (unter 6 Stunden)")
        else:
            ergebnis[z.id] = Abholstand(url, "offen", "noch nicht versucht – kommt im nächsten Unterlagen-Lauf (nachts ab etwa 01:00)")
    return ergebnis


def anzahl_je_zustand(sitzung: Session) -> dict[str, int]:
    """Für Dashboard und Prüfung: Verfahren je Zustand des letzten Versuchs."""
    s = UnterlagenStandZeile
    return dict(sitzung.execute(select(s.zustand, func.count()).group_by(s.zustand)).all())
