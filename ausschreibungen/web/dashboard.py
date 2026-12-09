"""Daten der Dashboard-Seite (Phase 11, GOAL.md Abschnitt 11): Tageszahlen je Plattform mit Verlauf,
Warnungen, letzte Läufe, Stand von Import, Übergabe und Platz. Nur lesend; die Warnungen erzeugt
``ausschreibungen alerts`` (``dashboard/warnungen.py``)."""

from __future__ import annotations

import statistics
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
from html import escape

from markupsafe import Markup
from sqlalchemy import and_, func, or_, select
from sqlalchemy.orm import Session

from ausschreibungen.dashboard.kennzahlen import Tageswert, berliner_tag, tageszahlen
from ausschreibungen.dashboard.konfig import DashboardKonfig
from ausschreibungen.dashboard.warnungen import crawlbare_kennungen
from ausschreibungen.model.tabellen import BekanntmachungZeile, LaufprotokollZeile, WarnungZeile

WOCHENTAGE = ("Mo", "Di", "Mi", "Do", "Fr", "Sa", "So")


@dataclass
class Plattformzeile:
    quelle: str
    tage: list[date]
    werte: dict[date, Tageswert]
    messgroesse: str
    letzter_lauf: LaufprotokollZeile | None = None
    einbrueche: set[date] = field(default_factory=set)
    offene_warnungen: int = 0
    seitenreste: dict | None = None  # aus der letzten Validierung (vollstaendigkeit.seitenreste), 09.12.2026

    @property
    def letzter_tag(self) -> date | None:
        return max(self.werte) if self.werte else None

    @property
    def letzter_wert(self) -> Tageswert | None:
        return self.werte.get(self.letzter_tag) if self.letzter_tag else None

    def referenz(self, wochen: int) -> float | None:
        tag = self.letzter_tag
        if tag is None:
            return None
        werte = [self.werte[tag - timedelta(days=7 * k)].wert(self.messgroesse) for k in range(1, wochen + 1) if tag - timedelta(days=7 * k) in self.werte]
        return float(statistics.median(werte)) if werte else None

    def verlauf_svg(self) -> Markup:
        """Säulen je Tag (Messgröße), ein Tag ohne Lauf als graue Marke an der Grundlinie, ein Tag mit
        Einbruchswarnung in der Warnfarbe; Wert und Tag als Tooltip (title)."""
        breite, hoehe, oben = 12 * len(self.tage), 46, 4
        hoechst = max((w.wert(self.messgroesse) for w in self.werte.values()), default=0) or 1
        teile = [f'<svg class="verlauf" viewBox="0 0 {breite} {hoehe}" width="{breite}" height="{hoehe}" role="img" '
                 f'aria-label="{escape(self.quelle)}: {self.messgroesse} je Tag, {len(self.tage)} Tage, höchstens {hoechst}">']
        for i, tag in enumerate(self.tage):
            x = i * 12 + 1.5
            beschriftung = f"{WOCHENTAGE[tag.weekday()]} {tag:%d.%m.%Y}: "
            w = self.werte.get(tag)
            if w is None:
                teile.append(f'<rect class="leer" x="{x}" y="{hoehe - 3}" width="9" height="3" rx="1"><title>{beschriftung}kein Lauf</title></rect>')
                continue
            wert = w.wert(self.messgroesse)
            h = max(2.0, (hoehe - oben - 2) * wert / hoechst) if wert else 1.0
            klasse = "einbruch" if tag in self.einbrueche else "balken"
            text = f"{beschriftung}{self.messgroesse} {wert} · geladen {w.verarbeitet} · neu {w.neu} · geändert {w.geaendert} · Fehler {w.fehler}"
            if tag in self.einbrueche:
                text += " · Einbruchswarnung"
            teile.append(f'<rect class="{klasse}" x="{x}" y="{hoehe - h:.1f}" width="9" height="{h:.1f}" rx="2"><title>{escape(text)}</title></rect>')
        teile.append("</svg>")
        return Markup("".join(teile))


@dataclass
class Betriebstag:
    """Messwerte eines Tages (Phase 12): Momentaufnahme der letzten Warnungsprüfung des Tages, Summen
    und Höchstwerte der Läufe des Tages."""

    tag: date
    datenbank_bytes: int | None = None
    roh_server_bytes: int | None = None
    roh_notebook_bytes: int | None = None
    server_gestartet: str | None = None
    crawl_s: float = 0.0
    crawl_cpu_max: float | None = None
    uebergabe_s: float = 0.0
    uebergabe_bytes: int = 0
    import_s: float = 0.0
    import_cpu_max: float | None = None
    import_ram_max_mb: int | None = None


def _dauer(lauf: LaufprotokollZeile) -> float:
    if lauf.beendet_am is None:
        return 0.0
    a = lauf.gestartet_am if lauf.gestartet_am.tzinfo else lauf.gestartet_am.replace(tzinfo=timezone.utc)
    b = lauf.beendet_am if lauf.beendet_am.tzinfo else lauf.beendet_am.replace(tzinfo=timezone.utc)
    return max(0.0, (b - a).total_seconds())


def _max(alt, neu):
    return neu if alt is None else (alt if neu is None else max(alt, neu))


def _wandzeit(abschnitte: list[tuple[datetime, datetime]]) -> float:
    """Sekunden, in denen mindestens ein Abschnitt lief (Vereinigung der Zeiträume): Seit dem
    11.11.2026 crawlen die Plattformen parallel, die Summe der Laufdauern wäre länger als der Lauf."""
    gesamt, ende = 0.0, None
    for a, b in sorted(abschnitte):
        if ende is None or a > ende:
            gesamt += (b - a).total_seconds()
            ende = b
        elif b > ende:
            gesamt += (b - ende).total_seconds()
            ende = b
    return gesamt


def _utc(zeit: datetime) -> datetime:
    return zeit if zeit.tzinfo else zeit.replace(tzinfo=timezone.utc)


def betriebstage(sitzung: Session, seit: date) -> list[Betriebstag]:
    tage: dict[date, Betriebstag] = {}
    crawls: dict[date, list[tuple[datetime, datetime]]] = {}
    beginn = datetime.combine(seit, datetime.min.time(), tzinfo=timezone.utc)
    for lauf in sitzung.scalars(select(LaufprotokollZeile).where(LaufprotokollZeile.gestartet_am >= beginn).order_by(LaufprotokollZeile.gestartet_am)):
        t = tage.setdefault(berliner_tag(lauf.gestartet_am), Betriebstag(berliner_tag(lauf.gestartet_am)))
        details = lauf.details or {}
        last = details.get("last") or {}
        if lauf.art == "warnungen" and details.get("betrieb"):
            b = details["betrieb"]
            t.datenbank_bytes = b.get("datenbank_bytes")
            t.roh_server_bytes = (b.get("roh_archiv") or {}).get("bytes")
            t.server_gestartet = (b.get("system") or {}).get("gestartet")
        elif lauf.art == "crawl":
            if lauf.beendet_am is not None:
                crawls.setdefault(t.tag, []).append((_utc(lauf.gestartet_am), _utc(lauf.beendet_am)))
            t.crawl_cpu_max = _max(t.crawl_cpu_max, last.get("cpu_max_prozent"))
        elif lauf.art == "uebergabe" and lauf.status != "laeuft":
            t.uebergabe_s += details.get("dauer_s") or _dauer(lauf)
            t.uebergabe_bytes += details.get("uebertragen_bytes") or 0
            if details.get("roh_notebook"):
                t.roh_notebook_bytes = details["roh_notebook"].get("bytes")
        elif lauf.art == "import":
            t.import_s += details.get("dauer_s") or _dauer(lauf)
            t.import_cpu_max = _max(t.import_cpu_max, last.get("cpu_max_prozent"))
            t.import_ram_max_mb = _max(t.import_ram_max_mb, last.get("ram_max_mb"))
    for tag, abschnitte in crawls.items():
        tage[tag].crawl_s = _wandzeit(abschnitte)
    return sorted(tage.values(), key=lambda t: t.tag, reverse=True)


@dataclass
class Dashboard:
    jetzt: datetime
    konfig: DashboardKonfig
    plattformen: list[Plattformzeile]
    warnungen: list[WarnungZeile]
    laeufe: list[LaufprotokollZeile]
    letzter_import: LaufprotokollZeile | None
    letzte_uebergabe: LaufprotokollZeile | None
    letzte_pruefung: LaufprotokollZeile | None
    betrieb: list[Betriebstag] = field(default_factory=list)
    texte: dict[int, tuple[list[Textverweis], int]] = field(default_factory=dict)  # je Warnung (warnung_texte)

    @property
    def platz(self) -> dict[str, int | None]:
        details = (self.letzte_uebergabe.details or {}) if self.letzte_uebergabe else {}
        return {"Notebook": details.get("platz_notebook_prozent"), "Server": details.get("platz_server_prozent")}


@dataclass(frozen=True)
class Textverweis:
    """Text, den eine Warnung betrifft (04.12.2026): ``id`` der neuesten Version in der Datenbank oder None, wenn
    die Datei nie importiert wurde; ``kennung`` ist die Quell-ID (bzw. der Dateiname), ``pfad`` die Rohdatei."""

    id: int | None
    kennung: str
    pfad: str | None = None


TEXTE_JE_WARNUNG = 5


def _stamm(pfad: str) -> str:
    """Quell-ID aus dem Dateinamen der Rohdatei (``quelle/tag/<quell_id>[.<zähler>].<endung>``)."""
    name = pfad.rsplit("/", 1)[-1]
    stamm = name.rsplit(".", 1)[0] if "." in name else name
    vorne, punkt, zaehler = stamm.rpartition(".")
    return vorne if punkt and zaehler.isdigit() else stamm


def warnung_texte(sitzung: Session, warnungen: list[WarnungZeile]) -> dict[int, tuple[list[Textverweis], int]]:
    """{Warnungs-ID: (Texte, Zahl weiterer)} für Warnungen, deren Lauf einzelne Texte nennt: Import (nicht
    importierbare Rohdateien, Quellen ohne Pflichtangabe) und Golden-Set der Validierung (abweichende oder nicht
    geladene Einträge)."""
    lauf_ids = {w.lauf_id for w in warnungen if w.lauf_id and w.art in ("import", "validierung")}
    if not lauf_ids:
        return {}
    laeufe = {l.id: l for l in sitzung.scalars(select(LaufprotokollZeile).where(LaufprotokollZeile.id.in_(lauf_ids)))}
    roh: dict[int, tuple[list[tuple[str | None, str, str | None]], int]] = {}
    for w in warnungen:
        lauf = laeufe.get(w.lauf_id)
        if lauf is None:
            continue
        details = lauf.details or {}
        eintraege: list[tuple[str | None, str, str | None]] = []
        if w.art == "import":
            beispiele = details.get("quellenfehlerbeispiele" if "Pflichtangabe" in w.nachricht else "fehlerbeispiele") or []
            for b in beispiele:
                pfad = b.get("pfad") or ""
                quelle = pfad.split("/", 1)[0] if "/" in pfad else (w.quelle or lauf.quelle)
                eintraege.append((quelle, _stamm(pfad), pfad))
        elif w.art == "validierung" and w.nachricht.startswith("Golden-Set"):
            golden = details.get("golden") or {}
            gesehen: list[str] = []
            for e in (golden.get("abweichungen") or []) + (golden.get("nicht_geladen") or []):
                if e.get("quell_id") and e["quell_id"] not in gesehen:
                    gesehen.append(e["quell_id"])
            eintraege = [(w.quelle or lauf.quelle, i, None) for i in gesehen]
        if eintraege:
            roh[w.id] = (eintraege[:TEXTE_JE_WARNUNG], max(0, len(eintraege) - TEXTE_JE_WARNUNG))
    paare = {(q, i) for liste, _ in roh.values() for q, i, _ in liste if q}
    pfade = {p for liste, _ in roh.values() for _, _, p in liste if p}
    B = BekanntmachungZeile
    neueste: dict[tuple[str, str], tuple[int, int]] = {}
    if paare:
        bedingung = or_(*(and_(B.quelle == q, B.quell_id == i) for q, i in paare))
        for zid, q, i, version in sitzung.execute(select(B.id, B.quelle, B.quell_id, B.version).where(bedingung)):
            if (q, i) not in neueste or version > neueste[(q, i)][1]:
                neueste[(q, i)] = (zid, version)
    je_pfad = dict(sitzung.execute(select(B.rohdatei, B.id).where(B.rohdatei.in_(pfade))).all()) if pfade else {}
    ergebnis = {}
    for wid, (liste, weitere) in roh.items():
        verweise = []
        for q, i, p in liste:
            zid = neueste[(q, i)][0] if (q, i) in neueste else je_pfad.get(p)
            verweise.append(Textverweis(zid, i, p))
        ergebnis[wid] = (verweise, weitere)
    return ergebnis


VERWAIST_NACH = timedelta(hours=6)


def lauf_status(lauf: LaufprotokollZeile, jetzt: datetime) -> str:
    """Status zur Anzeige: ein Lauf, der seit über 6 Stunden „laeuft“, ist vermutlich abgebrochen
    (z. B. Nachtlauf beim Herunterfahren der WSL-Instanz beendet)."""
    start = lauf.gestartet_am if lauf.gestartet_am.tzinfo else lauf.gestartet_am.replace(tzinfo=timezone.utc)
    if lauf.status == "laeuft" and jetzt - start > VERWAIST_NACH:
        return "vermutlich abgebrochen"
    return lauf.status


def _letzter(sitzung: Session, art: str, **filter_) -> LaufprotokollZeile | None:
    abfrage = select(LaufprotokollZeile).where(LaufprotokollZeile.art == art)
    for spalte, wert in filter_.items():
        abfrage = abfrage.where(getattr(LaufprotokollZeile, spalte) == wert)
    return sitzung.scalar(abfrage.order_by(LaufprotokollZeile.gestartet_am.desc()).limit(1))


def seitenreste_je_quelle(sitzung: Session) -> dict[str, dict]:
    """Kennzahl Seitenreste (Punkt 11, 09.12.2026) aus der jeweils letzten Validierung je Plattform."""
    L = LaufprotokollZeile
    letzte = select(L.quelle, func.max(L.gestartet_am).label("t")).where(L.art == "validierung").group_by(L.quelle).subquery()
    abfrage = select(L.quelle, L.details).join(letzte, and_(L.quelle == letzte.c.quelle, L.gestartet_am == letzte.c.t)).where(L.art == "validierung")
    ergebnis = {}
    for quelle, details in sitzung.execute(abfrage):
        sr = ((details or {}).get("vollstaendigkeit") or {}).get("seitenreste")
        if sr:
            ergebnis[quelle] = sr
    return ergebnis


def dashboard_daten(sitzung: Session, konfig: DashboardKonfig, jetzt: datetime | None = None, warnungen_tage: int = 14) -> Dashboard:
    jetzt = jetzt or datetime.now(timezone.utc)
    heute = berliner_tag(jetzt)
    tage = [heute - timedelta(days=i) for i in range(konfig.verlauf_tage - 1, -1, -1)]
    # Referenz für den letzten Tag braucht die Wochen davor
    zahlen = tageszahlen(sitzung, tage[0] - timedelta(days=7 * konfig.einbruch.wochen), heute)
    seit = jetzt - timedelta(days=warnungen_tage)
    warnungen = []
    gesehen: set[tuple[str, str | None]] = set()
    for w in sitzung.scalars(select(WarnungZeile).where(WarnungZeile.erstellt_am >= seit).order_by(WarnungZeile.erstellt_am.desc()).limit(500)):
        # ``validate`` und ``import`` schreiben bei jedem Lauf eine Warnung ohne Schlüssel: nur die neueste
        # je Art und Plattform zeigen (alle stehen unter /dashboard/warnungen)
        if w.schluessel is None:
            if (w.art, w.quelle) in gesehen:
                continue
            gesehen.add((w.art, w.quelle))
        warnungen.append(w)
    warnungen.sort(key=lambda w: (w.stufe != "warnung", w.art == "validierung", -(w.erstellt_am.timestamp())))
    einbrueche: dict[str, set[date]] = {}
    for w in sitzung.scalars(select(WarnungZeile).where(WarnungZeile.art == "einbruch", WarnungZeile.stufe == "warnung", WarnungZeile.bezugstag >= tage[0])):
        einbrueche.setdefault(w.quelle, set()).add(w.bezugstag)
    quellen = sorted(set(crawlbare_kennungen()) | set(zahlen))
    seitenreste = seitenreste_je_quelle(sitzung)
    plattformen = []
    for q in quellen:
        zeile = Plattformzeile(q, tage, zahlen.get(q, {}), konfig.einbruch.messgroesse, einbrueche=einbrueche.get(q, set()), seitenreste=seitenreste.get(q))
        zeile.letzter_lauf = _letzter(sitzung, "crawl", quelle=q)
        # Zustand der Tageszahlen: nur Einbruch und Ausfall (Validierung und Übergabe stehen in der Warnliste)
        zeile.offene_warnungen = sum(1 for w in warnungen if w.quelle == q and w.stufe == "warnung" and w.art in ("einbruch", "ausfall", "import_wenig"))
        plattformen.append(zeile)
    return Dashboard(
        jetzt=jetzt,
        konfig=konfig,
        plattformen=plattformen,
        warnungen=warnungen,
        laeufe=list(sitzung.scalars(select(LaufprotokollZeile).order_by(LaufprotokollZeile.gestartet_am.desc()).limit(25))),
        letzter_import=_letzter(sitzung, "import"),
        # Die Übergabe exportiert ihr eigenes Laufprotokoll, während sie noch läuft: die jüngste steht hier
        # immer auf „laeuft“ und wird erst mit der nächsten Übergabe aktualisiert → letzte abgeschlossene zeigen
        letzte_uebergabe=sitzung.scalar(
            select(LaufprotokollZeile).where(LaufprotokollZeile.art == "uebergabe", LaufprotokollZeile.status != "laeuft")
            .order_by(LaufprotokollZeile.gestartet_am.desc()).limit(1)
        ),
        letzte_pruefung=_letzter(sitzung, "warnungen"),
        betrieb=betriebstage(sitzung, heute - timedelta(days=13)),
        texte=warnung_texte(sitzung, warnungen),
    )
