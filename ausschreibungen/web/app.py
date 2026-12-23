"""FastAPI-Anwendung des app-Containers.

* ``/health`` (Phase 4): prüft die Datenbankverbindung und ob der Alembic-Stand der neuesten
  Revision entspricht; der Compose-Healthcheck ruft ihn auf.
* Suche und Anzeige (Phase 10, GOAL.md Abschnitt 10): ``/`` Liste mit Freitext und Filtern,
  ``/bekanntmachung/<id>`` Detailansicht, ``/bekanntmachung/<id>/rohdatei`` und
  ``/bekanntmachung/<id>/begleit/<datei>`` die archivierten Rohdateien; dieselben Daten als JSON
  unter ``/api/suche`` und ``/api/bekanntmachung/<id>``. Nur lesend, ohne Anmeldung (Heimnetz).

Start im Container (deploy/docker-compose.yml)::

    uvicorn ausschreibungen.web.app:app --host 0.0.0.0 --port 8000
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
from functools import lru_cache
from pathlib import Path
from urllib.parse import urlencode

from alembic.runtime.migration import MigrationContext
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse, Response
from fastapi.templating import Jinja2Templates
from sqlalchemy import Engine, func, or_, select, text
from sqlalchemy.orm import Session

from ausschreibungen import __version__
from ausschreibungen.categories.katalog import Katalog, standard_katalog
from ausschreibungen.crawler import begleit
from ausschreibungen.crawler.ablage import datenverzeichnis
from ausschreibungen.model import db
from ausschreibungen.model.tabellen import BekanntmachungZeile, WarnungZeile, modell_aus_zeile, UnterlagenZeile
from ausschreibungen.unterlagen import abholstand
from ausschreibungen.unterlagen.eintragen import zu_bekanntmachung
from ausschreibungen.web import anzeige
from ausschreibungen.web.suche import EU_FILTER, SEITENGROESSE, UMKREISE, Suchanfrage, direkt, frist_vor_eingang, optionen, suchen

app = FastAPI(title="Ausschreibungen", version=__version__, docs_url=None, redoc_url=None)
vorlagen = Jinja2Templates(directory=str(Path(__file__).parent / "vorlagen"))
vorlagen.env.filters["zeitpunkt"] = anzeige.zeitpunkt
vorlagen.env.filters["hervorheben"] = anzeige.hervorheben
vorlagen.env.filters["volltext_html"] = anzeige.volltext_html
vorlagen.env.globals.update(anzeige=anzeige, version=__version__, frist_vor_eingang=frist_vor_eingang)

ROHDATEI_KOEPFE = {"X-Content-Type-Options": "nosniff", "Content-Security-Policy": "sandbox; default-src 'none'"}


def gesundheit() -> tuple[int, dict]:
    """Liefert (HTTP-Status, Antwort). 200 nur, wenn die Datenbank antwortet und migriert ist."""
    antwort: dict = {"version": __version__, "neueste_revision": db.neueste_revision()}
    try:
        url = db.datenbank_url()
    except ValueError as fehler:
        antwort.update(status="keine_datenbank_url", fehler=str(fehler))
        return 503, antwort
    engine = db.engine_fuer(url)
    try:
        with engine.connect() as verbindung:
            verbindung.execute(text("SELECT 1"))
            antwort["revision"] = MigrationContext.configure(verbindung).get_current_revision()
            antwort["dialekt"] = engine.dialect.name
    except Exception as fehler:  # noqa: BLE001 - jede Verbindungsstörung ist hier "nicht gesund"
        antwort.update(status="datenbank_fehler", fehler=type(fehler).__name__)
        return 503, antwort
    finally:
        engine.dispose()
    if antwort["revision"] != antwort["neueste_revision"]:
        antwort["status"] = "migration_noetig"
        return 503, antwort
    antwort["status"] = "ok"
    return 200, antwort


@app.get("/health")
def health() -> JSONResponse:
    status, antwort = gesundheit()
    return JSONResponse(antwort, status_code=status)


# --- Datenbank, Katalog, Anfrage --------------------------------------------------------------


@lru_cache(maxsize=4)
def _engine(url: str) -> Engine:
    return db.engine_fuer(url)


def _sitzung() -> Session:
    try:
        url = db.datenbank_url()
    except ValueError as fehler:
        raise HTTPException(503, str(fehler)) from fehler
    return Session(_engine(url))


def _katalog() -> Katalog:
    return standard_katalog()


def _anfrage(request: Request) -> Suchanfrage:
    p = request.query_params

    def feld(name: str) -> str | None:
        return (p.get(name) or "").strip()[:200] or None

    try:
        frist_ab = date.fromisoformat(p["frist_ab"]) if p.get("frist_ab") else None
    except ValueError:
        frist_ab = None
    try:
        seite = min(10_000, max(1, int(p.get("seite") or 1)))
    except ValueError:
        seite = 1
    try:
        umkreis = int(p.get("umkreis") or 0)
    except ValueError:
        umkreis = 0
    return Suchanfrage(
        q=(p.get("q") or "").strip()[:300],
        art=feld("art"),
        auftragsart=feld("auftragsart"),
        bundesland=feld("bundesland"),
        land=feld("land"),
        kategorie=feld("kategorie"),
        frist_ab=frist_ab,
        quelle=feld("quelle"),
        ort=feld("ort"),
        umkreis=umkreis if umkreis in UMKREISE else None,
        sortierung=feld("sortierung"),
        eu=feld("eu") if feld("eu") in EU_FILTER else None,
        aufhebung=feld("aufhebung") if feld("aufhebung") in EU_FILTER else None,  # „ohne“ und „nur“ wie beim EU-Filter
        unscharf=p.get("unscharf") in ("1", "on", "ja"),
        seite=seite,
    )


def _katalog_auswahl(katalog: Katalog) -> list[tuple[str, str, list[tuple[str, str]]]]:
    """(id, Name, [(id, Name) der Unterkategorien]) je Oberkategorie, nach Namen sortiert."""
    ober = sorted((k for k in katalog.kategorien.values() if k.eltern is None), key=lambda k: k.name.lower())
    return [
        (o.id, o.name, sorted(((k.id, k.name) for k in katalog.kategorien.values() if k.eltern == o.id), key=lambda x: x[1].lower()))
        for o in ober
    ]


def _seitenlink(request: Request, seite: int) -> str:
    werte = {k: v for k, v in request.query_params.items() if v and k != "seite"}
    werte["seite"] = str(seite)
    return "?" + urlencode(werte)


def _ortlink(request: Request, ort: str) -> str:
    """Dieselbe Suche mit anderem Mittelpunkt (Auswahl bei mehrdeutigem Ortsnamen), ab Seite 1."""
    werte = {k: v for k, v in request.query_params.items() if v and k not in ("seite", "ort")}
    werte["ort"] = ort
    return "?" + urlencode(werte)


# --- Seiten -----------------------------------------------------------------------------------


@app.get("/", response_class=HTMLResponse)
def startseite(request: Request) -> Response:
    anfrage = _anfrage(request)
    katalog = _katalog()
    with _sitzung() as sitzung:
        gefunden, als_nummer = direkt(sitzung, anfrage.q) if anfrage.q and anfrage.seite == 1 else ([], False)
        if als_nummer and len(gefunden) == 1:  # „Nr. 58518“: gleich zur Bekanntmachung
            return RedirectResponse(f"/bekanntmachung/{gefunden[0].id}", status_code=303)
        ergebnis = suchen(sitzung, anfrage, katalog)
        auswahl = optionen(sitzung)
    return vorlagen.TemplateResponse(
        request,
        "liste.html",
        {
            "anfrage": anfrage,
            "ergebnis": ergebnis,
            "direkt": gefunden,
            "nummer_unbekannt": als_nummer and not gefunden,
            "auswahl": auswahl,
            "katalog": katalog,
            "kategorien_auswahl": _katalog_auswahl(katalog),
            "seitengroesse": SEITENGROESSE,
            "seitenlink": lambda s: _seitenlink(request, s),
            "ortlink": lambda o: _ortlink(request, o),
        },
    )


def _zeile(sitzung: Session, zeile_id: int) -> BekanntmachungZeile:
    zeile = sitzung.get(BekanntmachungZeile, zeile_id)
    if zeile is None:
        raise HTTPException(404, "Bekanntmachung nicht gefunden")
    return zeile


def _versionen(sitzung: Session, zeile: BekanntmachungZeile) -> list[BekanntmachungZeile]:
    return list(
        sitzung.scalars(
            select(BekanntmachungZeile)
            .where(BekanntmachungZeile.quelle == zeile.quelle, BekanntmachungZeile.quell_id == zeile.quell_id)
            .order_by(BekanntmachungZeile.version)
        )
    )


VERGLEICHSFELDER = {"titel": "Titel", **anzeige.FELDER, "kurzbeschreibung": "Kurzbeschreibung", "langbeschreibung": "Langbeschreibung", "lose": "Lose"}


def _unterschiede(versionen: list[BekanntmachungZeile]) -> dict[int, list[tuple[str, str, str]]]:
    """Je Version (ab der zweiten) die geänderten Felder gegenüber der vorigen: (Bezeichnung, alt, neu);
    lange Texte nur als „geändert“."""
    ergebnis: dict[int, list[tuple[str, str, str]]] = {}
    vorher = None
    for zeile in versionen:
        daten = modell_aus_zeile(zeile).model_dump()
        if vorher is not None:
            liste = []
            for feld, bez in VERGLEICHSFELDER.items():
                if daten.get(feld) != vorher.get(feld):
                    alt, neu = anzeige.wert(feld, vorher.get(feld)), anzeige.wert(feld, daten.get(feld))
                    if len(alt) > 120 or len(neu) > 120 or feld == "lose":
                        alt, neu = "", "geändert"
                    liste.append((bez, alt, neu))
            ergebnis[zeile.id] = liste
        vorher = daten
    return ergebnis


def _dubletten(sitzung: Session, zeile: BekanntmachungZeile) -> list[BekanntmachungZeile]:
    """Neueste Version je anderer (quelle, quell_id) derselben Gruppe."""
    if not zeile.gruppe_id:
        return []
    neueste: dict[tuple[str, str], BekanntmachungZeile] = {}
    for andere in sitzung.scalars(select(BekanntmachungZeile).where(BekanntmachungZeile.gruppe_id == zeile.gruppe_id)):
        schluessel = (andere.quelle, andere.quell_id)
        if schluessel != (zeile.quelle, zeile.quell_id) and (schluessel not in neueste or andere.version > neueste[schluessel].version):
            neueste[schluessel] = andere
    return sorted(neueste.values(), key=lambda z: (z.quelle, z.quell_id))


def _verfahren(sitzung: Session, zeile: BekanntmachungZeile) -> list[tuple[str, list[BekanntmachungZeile]]]:
    """Andere Bekanntmachungen desselben Verfahrens außerhalb der eigenen Gruppe, je Stufe (Vorinformation,
    Ausschreibung, Vergabe) die neueste Version je (quelle, quell_id), nach Veröffentlichung."""
    from ausschreibungen.importer.gruppen import STUFE, STUFEN_BEZEICHNUNG

    if not zeile.verfahren_id:
        return []
    neueste: dict[tuple[str, str], BekanntmachungZeile] = {}
    for andere in sitzung.scalars(select(BekanntmachungZeile).where(BekanntmachungZeile.verfahren_id == zeile.verfahren_id)):
        schluessel = (andere.quelle, andere.quell_id)
        if schluessel == (zeile.quelle, zeile.quell_id) or (zeile.gruppe_id and andere.gruppe_id == zeile.gruppe_id):
            continue
        if schluessel not in neueste or andere.version > neueste[schluessel].version:
            neueste[schluessel] = andere
    je_stufe: dict[str, list[BekanntmachungZeile]] = {}
    for z in sorted(neueste.values(), key=lambda z: (z.veroeffentlicht_am is None, z.veroeffentlicht_am or z.abgerufen_am, z.quelle)):
        je_stufe.setdefault(STUFE[z.bekanntmachungsart], []).append(z)
    return [(STUFEN_BEZEICHNUNG[s], je_stufe[s]) for s in ("exante", "ausschreibung", "expost") if s in je_stufe]


# Art eines Textes in der Gruppenübersicht (04.12.2026): Stufe im Vergabeverfahren in der Sprache des Projekts
ARTEN_GRUPPE = {
    "vorinformation": "ex ante · Vorinformation",
    "auftragsbekanntmachung": "Ausschreibung",
    "berichtigung": "Ausschreibung · Berichtigung",
    "vergabebekanntmachung": "ex post · Vergabe",
}
_REIHENFOLGE = {"vorinformation": 0, "auftragsbekanntmachung": 1, "berichtigung": 2, "vergabebekanntmachung": 3}


@dataclass
class Gruppeneintrag:
    art: str
    quelle: str
    titel: str
    datum: datetime | date | None
    id: int | None = None  # Bekanntmachung; None bei Vergabeunterlagen
    selbst: bool = False
    beziehung: str = ""  # „dieselbe Ausschreibung“ (Dubletten-Gruppe) oder „dasselbe Verfahren“
    dateien: list[tuple[str, str]] = field(default_factory=list)  # Vergabeunterlagen: (Titel, Adresse)


def _gruppe(sitzung: Session, zeile: BekanntmachungZeile, unterlagen: list[UnterlagenZeile]) -> list[Gruppeneintrag]:
    """Alle Texte, die zu dieser Bekanntmachung gehören: der Text selbst, seine Dubletten (gleiche Gruppe) und die
    übrigen Texte desselben Verfahrens (ex ante, Ausschreibung, ex post), je (quelle, quell_id) die neueste Version,
    nach Stufe und Datum; danach die Vergabeunterlagen."""
    B = BekanntmachungZeile
    bedingungen = []
    if zeile.gruppe_id:
        bedingungen.append(B.gruppe_id == zeile.gruppe_id)
    if zeile.verfahren_id:
        bedingungen.append(B.verfahren_id == zeile.verfahren_id)
    neueste: dict[tuple[str, str], BekanntmachungZeile] = {}
    if bedingungen:
        for andere in sitzung.scalars(select(B).where(or_(*bedingungen))):
            schluessel = (andere.quelle, andere.quell_id)
            if schluessel not in neueste or andere.version > neueste[schluessel].version:
                neueste[schluessel] = andere
    neueste.pop((zeile.quelle, zeile.quell_id), None)

    def eintrag(z: BekanntmachungZeile, selbst: bool = False) -> Gruppeneintrag:
        beziehung = "dieser Text" if selbst else "dieselbe Ausschreibung" if zeile.gruppe_id and z.gruppe_id == zeile.gruppe_id else "dasselbe Verfahren"
        return Gruppeneintrag(ARTEN_GRUPPE.get(z.bekanntmachungsart, z.bekanntmachungsart), z.quelle, z.titel, z.veroeffentlicht_am or z.eingang_am,
                              z.id, selbst, beziehung)

    def ordnung(z: BekanntmachungZeile):
        zeit = z.veroeffentlicht_am or z.eingang_am or z.importiert_am
        zeit = zeit if zeit is None or zeit.tzinfo else zeit.replace(tzinfo=timezone.utc)
        return (_REIHENFOLGE.get(z.bekanntmachungsart, 9), zeit is None, zeit or datetime.min.replace(tzinfo=timezone.utc), z.quelle)

    texte = sorted([zeile, *neueste.values()], key=ordnung)
    liste = [eintrag(z, z is zeile) for z in texte]
    for u in unterlagen:
        liste.append(Gruppeneintrag("Vergabeunterlagen", u.quelle, f"Version {u.version}, {len(u.dateien)} Datei(en), {u.bytes / 1e6:.1f} MB".replace(".", ","),
                                    u.abgerufen_am, beziehung="Unterlagen",
                                    dateien=[(d.get("titel") or d.get("name") or f"Datei {n + 1}", f"/unterlagen/{u.id}/{n}") for n, d in enumerate(u.dateien)]))
    return liste


def _archiv() -> Path:
    return datenverzeichnis() / "raw" / "archive"


def _rohdatei_pfad(zeile: BekanntmachungZeile) -> Path | None:
    """Archivierte Rohdatei der Zeile, geprüft über den Inhalts-Hash (bei gleichem Namen und anderem
    Inhalt vergibt das Archiv Zählsuffixe ``name.2.xml``)."""
    if not zeile.rohdatei:
        return None
    archiv = _archiv().resolve()
    pfad = (archiv / zeile.rohdatei).resolve()
    if not pfad.is_relative_to(archiv):
        return None
    stamm, punkt, endung = pfad.name.rpartition(".")
    kandidaten = [pfad] + [pfad.with_name(f"{stamm}.{n}.{endung}" if punkt else f"{pfad.name}.{n}") for n in range(2, 10)]
    for kandidat in kandidaten:
        if kandidat.is_file() and hashlib.sha256(kandidat.read_bytes()).hexdigest() == zeile.inhalts_hash:
            return kandidat
    return None


def _begleitdateien(zeile: BekanntmachungZeile) -> list[str]:
    """Bekanntmachungs-PDFs (Begleitdateien) zur Quell-ID: Dateinamen im Archiv der Quelle."""
    ordner = _archiv() / zeile.quelle
    if not ordner.is_dir():
        return []
    muster = f"{begleit.sicher(zeile.quell_id)}.{begleit.BEGLEIT_ART}-*"
    return sorted({p.name for p in ordner.glob(f"*/{muster}") if begleit.zerlegen(p.name)})


@app.get("/bekanntmachung/{zeile_id}", response_class=HTMLResponse)
def detail(request: Request, zeile_id: int) -> HTMLResponse:
    katalog = _katalog()
    with _sitzung() as sitzung:
        zeile = _zeile(sitzung, zeile_id)
        modell = modell_aus_zeile(zeile)
        daten = modell.model_dump()
        felder = [(bez, anzeige.wert(name, daten.get(name))) for name, bez in anzeige.FELDER.items()]
        weitere = [(name, anzeige.wert(name, v)) for name, v in daten.items() if name not in anzeige.FELDER and name not in anzeige.NICHT_IN_TABELLE]
        kontext = {
            "zeile": zeile,
            "modell": modell,
            "felder": [f for f in felder if f[1]],
            "weitere": [w for w in weitere if w[1]],
            "kategorien": [(k, katalog.kategorien[k].name if k in katalog.kategorien else k) for k in modell.kategorien],
            "versionen": (versionen := _versionen(sitzung, zeile)),
            "unterschiede": _unterschiede(versionen) if len(versionen) > 1 else {},
            "rohdatei_da": _rohdatei_pfad(zeile) is not None,
            "begleitdateien": _begleitdateien(zeile),
            "unterlagen": (unterlagen := zu_bekanntmachung(sitzung, zeile)),
            "gruppe": _gruppe(sitzung, zeile, unterlagen),
            "abholstand": _abholstand(sitzung, zeile, unterlagen),
        }
        return vorlagen.TemplateResponse(request, "detail.html", kontext)


def _abholstand(sitzung: Session, zeile: BekanntmachungZeile, unterlagen: list[UnterlagenZeile]) -> abholstand.Abholstand | None:
    """Abholstand der Vergabeunterlagen (09.12.2026); Unterlagen, die über eine andere Meldung desselben Verfahrens geladen
    wurden, zählen mit."""
    if zeile.bekanntmachungsart not in abholstand.ARTEN:
        return None
    eigen = abholstand.berechnen(sitzung, [abholstand.Zeile(zeile.id, zeile.quelle, zeile.quell_id, zeile.quell_url, zeile.vergabeunterlagen_url,
                                                            zeile.bekanntmachungsart, zeile.angebotsfrist, zeile.teilnahmefrist)]).get(zeile.id)
    if unterlagen and (eigen is None or not eigen.geladen):
        neu = max(unterlagen, key=lambda u: (u.abgerufen_am, u.version))
        anzahl = len(neu.dateien)
        text = f"geladen ({anzahl} Datei{'en' if anzahl != 1 else ''}, {neu.bytes / 1e6:.1f} MB) über {neu.quelle}".replace(".", ",")
        return abholstand.Abholstand(eigen.url if eigen else None, "geladen", text, neu.abgerufen_am, neu.id)
    return eigen


@app.get("/unterlagen/{unterlagen_id}/{nr}")
def unterlagen_datei(unterlagen_id: int, nr: int) -> Response:
    """Vergabeunterlagen immer als Download, nie im Browser angezeigt (fremde Dateien)."""
    from fastapi.responses import FileResponse

    from ausschreibungen.unterlagen.eintragen import dateipfad

    with _sitzung() as sitzung:
        zeile = sitzung.get(UnterlagenZeile, unterlagen_id)
        # 09.12.2026: Unterlagen abgelaufener Verfahren liegen im Archiv auf dem RAID (scripts/unterlagen_archivieren.sh), gleicher Ordner
        pfad = next((p for w in ("unterlagen", "unterlagen-archiv") if (p := dateipfad(datenverzeichnis() / w, zeile, nr))), None) if zeile else None
    if pfad is None:
        raise HTTPException(404, "Datei nicht gefunden")
    return FileResponse(pfad, media_type="application/octet-stream", filename=pfad.name, headers={"X-Content-Type-Options": "nosniff"})


@app.get("/bekanntmachung/{zeile_id}/rohdatei")
def rohdatei(zeile_id: int) -> Response:
    with _sitzung() as sitzung:
        pfad = _rohdatei_pfad(_zeile(sitzung, zeile_id))
    if pfad is None:
        raise HTTPException(404, "Rohdatei nicht im Archiv")
    return _datei_antwort(pfad)


@app.get("/bekanntmachung/{zeile_id}/begleit/{name}")
def begleitdatei(zeile_id: int, name: str) -> Response:
    with _sitzung() as sitzung:
        zeile = _zeile(sitzung, zeile_id)
        quelle, namen = zeile.quelle, _begleitdateien(zeile)
    if name not in namen:
        raise HTTPException(404, "Begleitdatei nicht gefunden")
    return _datei_antwort(sorted((_archiv() / quelle).glob(f"*/{name}"))[0])


def _datei_antwort(pfad: Path) -> Response:
    """Rohdateien nie als HTML ausliefern (fremde Skripte): PDFs als application/pdf, alles andere als
    text/plain in einer Sandbox."""
    inhalt = pfad.read_bytes()
    if begleit.ist_pdf(inhalt):
        return Response(inhalt, media_type="application/pdf", headers={"X-Content-Type-Options": "nosniff", "Content-Disposition": f'inline; filename="{pfad.name}"'})
    return Response(inhalt, media_type="text/plain; charset=utf-8", headers=ROHDATEI_KOEPFE)


# --- Dashboard (Phase 11) ---------------------------------------------------------------------


def _dashboard_konfig():
    from ausschreibungen.dashboard.konfig import lade_konfig

    return lade_konfig()


def _importlink(request: Request, von: date, bis: date) -> str:
    werte = {k: v for k, v in request.query_params.items() if v and k not in ("imp_von", "imp_bis")}
    werte |= {"imp_von": von.isoformat(), "imp_bis": bis.isoformat()}
    return "?" + urlencode(werte) + "#importe"


@app.get("/dashboard", response_class=HTMLResponse)
def dashboard(request: Request) -> HTMLResponse:
    from ausschreibungen.dashboard.importe import importdiagramm, zeitraum
    from ausschreibungen.dashboard.kennzahlen import berliner_tag
    from ausschreibungen.web.dashboard import dashboard_daten, lauf_status

    p = request.query_params
    with _sitzung() as sitzung:
        daten = dashboard_daten(sitzung, _dashboard_konfig())
        heute = berliner_tag(daten.jetzt)
        von, bis = zeitraum(p.get("imp_von"), p.get("imp_bis"), heute)
        diagramm = importdiagramm(sitzung, von, bis, (p.get("imp_quelle") or "").strip() or None)
        schnell = [(f"{n} Tage", _importlink(request, heute - timedelta(days=n - 1), heute)) for n in (7, 30, 90, 365)]
        return vorlagen.TemplateResponse(request, "dashboard.html", {"d": daten, "lauf_status": lauf_status, "importe": diagramm, "schnell": schnell})


@app.get("/api/importe")
def api_importe(request: Request) -> JSONResponse:
    """Importierte Texte je Tag (``von``, ``bis`` als JJJJ-MM-TT, höchstens ein Jahr; ``quelle`` optional)."""
    from ausschreibungen.dashboard.importe import importdiagramm, zeitraum
    from ausschreibungen.dashboard.kennzahlen import berliner_tag

    p = request.query_params
    von, bis = zeitraum(p.get("von"), p.get("bis"), berliner_tag(datetime.now(timezone.utc)))
    with _sitzung() as sitzung:
        d = importdiagramm(sitzung, von, bis, (p.get("quelle") or "").strip() or None)
    return JSONResponse({"von": von.isoformat(), "bis": bis.isoformat(), "quelle": d.quelle, "gesamt": d.gesamt,
                         "tage": {t.isoformat(): d.werte.get(t, 0) for t in d.tage}, "ohne_import": sorted(t.isoformat() for t in d.tage if t not in d.lauftage),
                         "auffaellig_wenig": {t.isoformat(): g for t, g in sorted(d.wenig.items())}})


@app.get("/dashboard/warnungen", response_class=HTMLResponse)
def warnungen_seite(request: Request) -> HTMLResponse:
    """Alle gespeicherten Warnungen (historisch), neueste zuerst, je 100; Filter art und quelle."""
    p = request.query_params
    try:
        seite = max(1, int(p.get("seite") or 1))
    except ValueError:
        seite = 1
    abfrage = select(WarnungZeile)
    if p.get("art"):
        abfrage = abfrage.where(WarnungZeile.art == p["art"])
    if p.get("quelle"):
        abfrage = abfrage.where(WarnungZeile.quelle == p["quelle"])
    from ausschreibungen.web.dashboard import warnung_texte

    with _sitzung() as sitzung:
        gesamt = sitzung.scalar(select(func.count()).select_from(abfrage.subquery())) or 0
        warnungen = list(sitzung.scalars(abfrage.order_by(WarnungZeile.erstellt_am.desc(), WarnungZeile.id.desc()).limit(100).offset((seite - 1) * 100)))
        texte = warnung_texte(sitzung, warnungen)
        arten = sorted(sitzung.scalars(select(WarnungZeile.art).distinct()))
        quellen = sorted(q for q in sitzung.scalars(select(WarnungZeile.quelle).distinct()) if q)
        return vorlagen.TemplateResponse(
            request, "warnungen.html",
            {"warnungen": warnungen, "texte": texte, "gesamt": gesamt, "seite": seite, "seiten": max(1, -(-gesamt // 100)), "arten": arten, "quellen": quellen,
             "art": p.get("art") or "", "quelle": p.get("quelle") or "", "seitenlink": lambda s: _seitenlink(request, s)},
        )


@app.get("/api/dashboard")
def api_dashboard() -> JSONResponse:
    from ausschreibungen.web.dashboard import dashboard_daten

    with _sitzung() as sitzung:
        d = dashboard_daten(sitzung, _dashboard_konfig())
        return JSONResponse({
            "stand": d.jetzt.isoformat(),
            "plattformen": [
                {
                    "quelle": p.quelle,
                    "letzter_lauf": _iso(p.letzter_lauf.gestartet_am) if p.letzter_lauf else None,
                    "tage": {t.isoformat(): {"laeufe": w.laeufe, "geladen": w.verarbeitet, "neu": w.neu, "geaendert": w.geaendert, "fehler": w.fehler}
                             for t, w in sorted(p.werte.items()) if t >= p.tage[0]},
                    "referenzmedian": p.referenz(d.konfig.einbruch.wochen),
                }
                for p in d.plattformen
            ],
            "warnungen": [
                {"id": w.id, "erstellt_am": _iso(w.erstellt_am), "stufe": w.stufe, "art": w.art, "quelle": w.quelle, "bezugstag": _iso(w.bezugstag),
                 "erwartet": w.erwartet, "tatsaechlich": w.tatsaechlich, "grund": w.grund, "nachricht": w.nachricht,
                 "texte": [{"id": t.id, "kennung": t.kennung, "pfad": t.pfad} for t in d.texte.get(w.id, ([], 0))[0]]}
                for w in d.warnungen
            ],
        })


# --- JSON -------------------------------------------------------------------------------------


def _iso(wert) -> str | None:
    return wert.isoformat() if wert else None


@app.get("/api/suche")
def api_suche(request: Request) -> JSONResponse:
    anfrage = _anfrage(request)
    with _sitzung() as sitzung:
        ergebnis = suchen(sitzung, anfrage, _katalog())
        gefunden, _ = direkt(sitzung, anfrage.q) if anfrage.q else ([], False)
    return JSONResponse(
        {
            "direkt": [{"id": d.id, "titel": d.titel, "quelle": d.quelle, "quell_id": d.quell_id, "aeltere": d.aeltere} for d in gefunden],
            "gesamt": ergebnis.gesamt,
            "gelockert": ergebnis.gelockert,
            "seite": anfrage.seite,
            "seiten": ergebnis.seiten,
            "sortierung": anfrage.wirksame_sortierung,
            "treffer": [
                {
                    "id": t.id, "quelle": t.quelle, "quell_id": t.quell_id, "version": t.version, "titel": t.titel,
                    "auftraggeber": t.auftraggeber_name, "ort": t.auftraggeber_ort, "bekanntmachungsart": t.bekanntmachungsart,
                    "auftragsart": t.auftragsart, "kategorien": t.kategorien, "bundesland": t.bundesland,
                    "angebotsfrist": _iso(t.angebotsfrist), "teilnahmefrist": _iso(t.teilnahmefrist),
                    "veroeffentlicht_am": _iso(t.veroeffentlicht_am), "eingang_am": _iso(t.eingang_am), "auch_bei": t.auch_bei, "eu": t.eu,
                    "aufhebung": t.aufhebung, "frist_vor_eingang": t.frist_vor_eingang,
                    "unterlagen": None if t.unterlagen is None else {
                        "url": t.unterlagen.url, "zustand": t.unterlagen.zustand, "text": t.unterlagen.text, "wann": _iso(t.unterlagen.wann)},
                }
                for t in ergebnis.treffer
            ],
        }
    )


@app.get("/api/bekanntmachung/{zeile_id}")
def api_bekanntmachung(zeile_id: int) -> JSONResponse:
    with _sitzung() as sitzung:
        zeile = _zeile(sitzung, zeile_id)
        daten = modell_aus_zeile(zeile).model_dump(mode="json")
        daten["_id"] = zeile.id
        daten["_versionen"] = [{"id": v.id, "version": v.version, "bekanntmachungsart": v.bekanntmachungsart} for v in _versionen(sitzung, zeile)]
        daten["_dubletten"] = [{"id": d.id, "quelle": d.quelle, "quell_id": d.quell_id} for d in _dubletten(sitzung, zeile)]
        daten["_verfahren"] = [
            {"id": d.id, "quelle": d.quelle, "quell_id": d.quell_id, "stufe": stufe, "bekanntmachungsart": d.bekanntmachungsart}
            for stufe, liste in _verfahren(sitzung, zeile) for d in liste
        ]
    return JSONResponse(daten)
