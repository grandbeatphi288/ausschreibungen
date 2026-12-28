"""Kommandozeile ``ausschreibungen``.

Befehle: ``version``, ``config`` (Phase 0), ``db`` (Phase 2), ``crawl``, ``status`` (Phase 3),
``server`` (Phase 4), ``sync``, ``cleanup`` (Phase 5), ``import``, ``reparse`` (Phase 6, laufen
auf dem Server im app-Container), ``validate`` (Phase 7, Server; ``--nur-golden`` auch vom
Notebook). Spätere Phasen ergänzen weitere Befehle.
Live-Zugriffe auf Plattformen laufen ausschließlich über diese CLI, nie in pytest (GOAL.md
Abschnitt 13, Punkt 8).
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

from ausschreibungen import __version__
from ausschreibungen.config import lade_alle_plattformen

PROJEKT_WURZEL = Path(__file__).resolve().parent.parent
KONFIG_VERZEICHNIS = PROJEKT_WURZEL / "config"


def _cmd_version(_: argparse.Namespace) -> int:
    print(f"ausschreibungen {__version__}")
    return 0


def _cmd_config(args: argparse.Namespace) -> int:
    plattformen = lade_alle_plattformen(args.verzeichnis)
    if args.crawlbar:
        # Für den Nachtlauf: eine Kennung je Zeile, nur Plattformen mit Adapter, Freigabe und Befund.
        from ausschreibungen.dashboard.warnungen import crawl_gruppen, crawlbare_kennungen

        if args.gruppen:
            # eine Zeile je Host: der Nachtlauf startet die Zeilen parallel, eine Zeile nacheinander
            for gruppe in crawl_gruppen(args.verzeichnis, "tag" if args.tagsueber else "nacht"):
                print(" ".join(gruppe))
            return 0
        if args.verfahrensangaben:
            from ausschreibungen.crawler.doe import _fabriken
            from ausschreibungen.crawler.dtvp import CosinexAdapter

            klassen = _fabriken()
            for kennung in crawlbare_kennungen(args.verzeichnis):
                if isinstance(klassen.get(kennung), type) and issubclass(klassen[kennung], CosinexAdapter):
                    print(kennung)
            return 0
        for kennung in crawlbare_kennungen(args.verzeichnis):
            print(kennung)
        return 0
    if not plattformen:
        print(f"Keine Plattform-Konfigurationen in {args.verzeichnis}")
        return 0
    for kennung, konfiguration in plattformen.items():
        print(
            f"{kennung:<24} P{konfiguration.prioritaet} {konfiguration.status:<8} "
            f"{konfiguration.zugangsart:<4} {konfiguration.basis_url}"
        )
    print(f"{len(plattformen)} Plattform(en)")
    return 0


def _cmd_db(args: argparse.Namespace) -> int:
    from ausschreibungen.model import db

    try:
        url = db.datenbank_url(args.url)
    except ValueError as fehler:
        print(fehler, file=sys.stderr)
        return 2
    if args.aktion == "upgrade":
        revision = db.migrieren(url, args.ziel)
        print(f"Datenbank auf Revision {revision} ({url.split('@')[-1]})")
        return 0
    aktuell = db.aktuelle_revision(url)
    neueste = db.neueste_revision()
    print(f"aktuell: {aktuell or 'keine'}  neueste: {neueste}  {'aktuell' if aktuell == neueste else 'Migration nötig'}")
    return 0 if aktuell == neueste else 1


def _cmd_crawl(args: argparse.Namespace) -> int:
    from datetime import date

    from ausschreibungen.config import lade_plattform
    from ausschreibungen.crawler.ablage import Ablage
    from ausschreibungen.crawler.doe import adapter_fuer
    from ausschreibungen.crawler.http import Abrufer
    from ausschreibungen.crawler.lauf import lauf_ausfuehren
    from ausschreibungen.crawler.status import Status

    pfad = args.verzeichnis / f"{args.kennung}.yaml"
    if not pfad.exists():
        print(f"Keine Konfiguration {pfad}", file=sys.stderr)
        return 2
    konfiguration = lade_plattform(pfad)
    if konfiguration.freigabe == "keine":
        print(f"{args.kennung}: Freigabe 'keine', kein Abruf (GOAL.md Abschnitt 1)", file=sys.stderr)
        return 2
    if konfiguration.befund_datum is None:
        print(f"{args.kennung}: kein Befund-Datum, Plattform vor dem Abruf prüfen (Invariante 5)", file=sys.stderr)
        return 2
    ablage = Ablage(args.daten)
    status = Status(ablage.state / "crawler.sqlite")
    modus = "full" if args.full else "incremental"
    seit = date.fromisoformat(args.seit) if args.seit else None
    with Abrufer(konfiguration, gedaechtnis=_sperrgedaechtnis(ablage), melden=print) as abrufer:
        try:
            adapter = adapter_fuer(args.kennung, konfiguration, abrufer)
        except KeyError as fehler:
            print(fehler, file=sys.stderr)
            return 2
        budget = args.hoechstens_minuten * 60 if args.hoechstens_minuten else None
        if args.nachpruefen_seit:
            if not hasattr(adapter, "nachpruefen_seit"):
                print(f"{args.kennung}: --nachpruefen-seit gibt es nur für Tagesexporte (doe)", file=sys.stderr)
                return 2
            adapter.nachpruefen_seit = date.fromisoformat(args.nachpruefen_seit)
        if args.offene_aus_monaten:
            monate = tuple(m.strip() for m in args.offene_aus_monaten.split(",") if m.strip())
            if not hasattr(adapter, "offene_monate") or not all(re.fullmatch(r"\d{4}-(0[1-9]|1[0-2])", m) for m in monate):
                print(f"{args.kennung}: --offene-aus-monaten gibt es nur für doe, Monate als JJJJ-MM", file=sys.stderr)
                return 2
            adapter.offene_monate = monate
        from ausschreibungen.config import lade_alle_plattformen, spiegelgruppe

        gruppe = spiegelgruppe(args.kennung, lade_alle_plattformen(args.verzeichnis))
        if gruppe and hasattr(adapter, "spiegel_gruppe"):
            adapter.spiegel_gruppe = gruppe
            print(f"Spiegelgruppe: schon bei {', '.join(gruppe)} Geladenes wird nur als Fundstelle vermerkt")
        ergebnis = lauf_ausfuehren(adapter, status, ablage, modus=modus, limit=args.limit, seit=seit, melden=print, zeitbudget_s=budget)
    fundstellen = f"Fundstellen {ergebnis.fundstellen_gesehen} (neu {ergebnis.fundstellen_neu}), " if ergebnis.fundstellen_gesehen is not None else ""
    print(
        f"Lauf {ergebnis.lauf_id} ({modus}): Aufträge {ergebnis.auftraege}, verarbeitet {ergebnis.verarbeitet}, "
        f"neu {ergebnis.neu}, geändert {ergebnis.geaendert}, unverändert {ergebnis.unveraendert}, {fundstellen}Fehler {ergebnis.fehler}, "
        + (f"Quellenmängel {ergebnis.quellenmaengel}, " if ergebnis.quellenmaengel else "")
        + (f"aufgegeben {ergebnis.aufgegeben}, " if getattr(ergebnis, "aufgegeben", 0) else "")
        + f"Anfragen {abrufer.anfragen}, Status {ergebnis.status}; Rohdateien unter {ablage.raw / args.kennung}"
    )
    return 0 if ergebnis.status in ("ok", "limit") else 1


def _sperrgedaechtnis(ablage, hoechstens: dict[str, int] | None = None):
    """Sperrgedächtnis je Host im Zustandsordner (03.12.2026, ``crawler/sperren.py``)."""
    from ausschreibungen.crawler.sperren import Sperrgedaechtnis

    return Sperrgedaechtnis(ablage.state / "sperren.sqlite", hoechstens=hoechstens)


def _cmd_sperren(args: argparse.Namespace) -> int:
    from ausschreibungen.crawler.ablage import Ablage

    gedaechtnis = _sperrgedaechtnis(Ablage(args.daten))
    for host in args.freigeben or ():
        print(f"{host}: {'freigegeben' if gedaechtnis.freigeben(host) else 'war nicht gesperrt'}")
    eintraege = gedaechtnis.eintraege()
    if not eintraege:
        print("Keine gesperrten Hosts.")
    for e in eintraege:
        print(f"{e.host}: seit {e.seit.astimezone():%d.%m.%Y %H:%M} ({e.quelle or '–'}), {e.grund}; "
              f"{e.proben} Probe(n), nächste ab {e.naechster_versuch.astimezone():%d.%m.%Y %H:%M}")
    return 0


def _cmd_verfahren_nachladen(args: argparse.Namespace) -> int:
    from ausschreibungen.config import lade_plattform
    from ausschreibungen.crawler.ablage import Ablage
    from ausschreibungen.crawler.doe import adapter_fuer
    from ausschreibungen.crawler.http import Abrufer
    from ausschreibungen.crawler.status import Status
    from ausschreibungen.crawler.verfahren_nachladen import nachladen

    pfad = args.verzeichnis / f"{args.kennung}.yaml"
    if not pfad.exists():
        print(f"Keine Konfiguration {pfad}", file=sys.stderr)
        return 2
    konfiguration = lade_plattform(pfad)
    if konfiguration.freigabe == "keine" or konfiguration.befund_datum is None:
        print(f"{args.kennung}: keine Freigabe bzw. kein Befund-Datum, kein Abruf", file=sys.stderr)
        return 2
    ablage = Ablage(args.daten)
    status = Status(ablage.state / "crawler.sqlite")
    with Abrufer(konfiguration, gedaechtnis=_sperrgedaechtnis(ablage), melden=print) as abrufer:
        try:
            adapter = adapter_fuer(args.kennung, konfiguration, abrufer)
        except KeyError as fehler:
            print(fehler, file=sys.stderr)
            return 2
        if not hasattr(adapter, "verfahrensangaben"):
            print(f"{args.kennung}: Adapter ohne Verfahrensangaben (nur cosinex)", file=sys.stderr)
            return 2
        budget = args.hoechstens_minuten * 60 if args.hoechstens_minuten else None
        e = nachladen(adapter, status, ablage, limit=args.limit, melden=print, zeitbudget_s=budget)
    print(
        f"Verfahrensangaben-Nachladen {args.kennung} (Lauf {e.lauf_id}): geprüft {e.geprueft}, geladen {e.geladen}, ohne {e.ohne}, "
        f"robots-gesperrt {e.gesperrt}, nicht mehr da {e.weg}, Fehler {e.fehler} (davon aufgegeben {e.aufgegeben}), "
        f"Anfragen {abrufer.anfragen}, Status {e.status}" + (f" ({e.abgebrochen})" if e.abgebrochen else "")
    )
    return 0 if e.status == "ok" else 1


def _cmd_zuschlag_nachladen(args: argparse.Namespace) -> int:
    from ausschreibungen.crawler.ablage import Ablage
    from ausschreibungen.crawler.http import Abrufer
    from ausschreibungen.crawler.status import Status
    from ausschreibungen.crawler.zuschlag_nachladen import KONFIGURATION, nachladen

    ablage = Ablage(args.daten)
    status = Status(ablage.state / "crawler.sqlite")
    with Abrufer(KONFIGURATION, gedaechtnis=_sperrgedaechtnis(ablage), melden=print) as abrufer:
        e = nachladen(abrufer, status, ablage, melden=print)
    print(f"Zuschlag-Nachladen (Lauf {e.lauf_id}): {e.gelistet} Zuschläge in der Liste, {e.neu} neu, {e.geaendert} geändert, "
          f"Anfragen {abrufer.anfragen}, Status {e.status}" + (f" ({e.abgebrochen})" if e.abgebrochen else ""))
    return 0 if e.status == "ok" else 1


def _cmd_volltext_nachladen(args: argparse.Namespace) -> int:
    from ausschreibungen.config import lade_plattform
    from ausschreibungen.crawler.ablage import Ablage
    from ausschreibungen.crawler.doe import adapter_fuer
    from ausschreibungen.crawler.http import Abrufer
    from ausschreibungen.crawler.status import Status
    from ausschreibungen.crawler.volltext_nachladen import nachladen

    pfad = args.verzeichnis / f"{args.kennung}.yaml"
    if not pfad.exists():
        print(f"Keine Konfiguration {pfad}", file=sys.stderr)
        return 2
    konfiguration = lade_plattform(pfad)
    if konfiguration.freigabe == "keine" or konfiguration.befund_datum is None:
        print(f"{args.kennung}: keine Freigabe bzw. kein Befund-Datum, kein Abruf", file=sys.stderr)
        return 2
    ablage = Ablage(args.daten)
    status = Status(ablage.state / "crawler.sqlite")
    with Abrufer(konfiguration, gedaechtnis=_sperrgedaechtnis(ablage), melden=print) as abrufer:
        try:
            adapter = adapter_fuer(args.kennung, konfiguration, abrufer)
        except KeyError as fehler:
            print(fehler, file=sys.stderr)
            return 2
        if not hasattr(adapter, "begleitdateien_nachladen"):
            print(f"{args.kennung}: Adapter ohne Bekanntmachungs-PDFs", file=sys.stderr)
            return 2
        try:
            budget = args.hoechstens_minuten * 60 if args.hoechstens_minuten else None
            ergebnis = nachladen(adapter, status, ablage, limit=args.limit, melden=print, zeitbudget_s=budget)
        finally:
            # eigener Abrufer für eine zweite Plattform (doe → subreport): mitzählen und schließen
            zweiter = getattr(adapter, "_begleit_abrufer", None)
            anfragen = abrufer.anfragen + (zweiter.anfragen if zweiter is not None else 0)
            if zweiter is not None:
                zweiter.close()
    print(
        f"Volltext-Nachladen {args.kennung} (Lauf {ergebnis.lauf_id}): geprüft {ergebnis.geprueft}, mit PDF {ergebnis.mit_pdf} "
        f"({ergebnis.pdfs} Dateien), ohne PDF {ergebnis.ohne_pdf}, robots-gesperrt {ergebnis.gesperrt}, nicht mehr da {ergebnis.weg}, Fehler {ergebnis.fehler} (davon aufgegeben {ergebnis.aufgegeben}), Anfragen {anfragen}, Status {ergebnis.status}"
        + (f" ({ergebnis.abgebrochen})" if ergebnis.abgebrochen else "")
    )
    return 0 if ergebnis.status == "ok" else 1


def _cmd_status(args: argparse.Namespace) -> int:
    from ausschreibungen.crawler.ablage import Ablage
    from ausschreibungen.crawler.status import Status

    ablage = Ablage(args.daten)
    pfad = ablage.state / "crawler.sqlite"
    if not pfad.exists():
        print(f"Noch kein Status unter {pfad}")
        return 0
    status = Status(pfad)
    for quelle in status.quellen():
        fertig = status.fertige_schluessel(quelle)
        letzter = status.letzter_fertiger_tag(quelle)
        bestaetigt, offen = status.anzahl_uebergeben(quelle)
        print(
            f"{quelle}: {status.anzahl_gesehen(quelle)} Bekanntmachungsversionen, {len(fertig)} Tage fertig, "
            f"letzter fertiger Tag {letzter or '-'}, Übergabe: {bestaetigt} bestätigt, {offen} offen"
        )
    print("Letzte Läufe:")
    for lauf in status.laeufe(limit=args.limit):
        ende = lauf.beendet_am.strftime("%H:%M:%S") if lauf.beendet_am else "läuft"
        print(
            f"  #{lauf.id} {lauf.gestartet_am:%Y-%m-%d %H:%M:%S}–{ende} UTC {lauf.art} {lauf.quelle or '-'} {lauf.modus or '-':11s} "
            f"{lauf.status:10s} verarbeitet {lauf.verarbeitet} neu {lauf.neu} geändert {lauf.geaendert} Fehler {lauf.fehler}"
        )
    warnungen = status.warnungen(limit=5)
    if warnungen:
        print("Warnungen:")
        for w in warnungen:
            print(f"  {w.zeitpunkt:%Y-%m-%d %H:%M} {w.art}: {w.text}")
    return 0


def _cmd_unterlagen(args: argparse.Namespace) -> int:
    """Vergabeunterlagen (1.12.2026): ``auftraege`` und ``eintragen`` auf dem Server, ``lauf`` und ``stand`` auf dem Notebook."""
    import json
    import time
    from dataclasses import asdict

    if args.aktion in ("auftraege", "eintragen"):
        import os

        from sqlalchemy.orm import Session

        from ausschreibungen.model import db
        from ausschreibungen.unterlagen import auftraege, eintragen

        engine = db.engine_fuer(args.url or os.environ["AUSSCHREIBUNGEN_DB_URL"])
        with Session(engine) as sitzung:
            if args.aktion == "auftraege":
                for a in auftraege.auftraege(sitzung):
                    print(json.dumps(asdict(a), ensure_ascii=False))
            else:
                wurzel = Path(os.environ.get("AUSSCHREIBUNGEN_DATEN", "/daten")) / "unterlagen"
                print(f"{eintragen.eintragen(sitzung, wurzel)} Unterlagen eingetragen, Abholstand von {eintragen.stand_eintragen(sitzung, wurzel)} Verfahren")
        engine.dispose()
        return 0

    from ausschreibungen import server, sync
    from ausschreibungen.crawler.ablage import Ablage
    from ausschreibungen.unterlagen import lauf

    ablage = Ablage(args.daten)
    stand = lauf.Stand(ablage.state / "unterlagen.sqlite")
    if args.aktion == "stand":
        for (familie, zustand), n in sorted(stand.zaehlen().items()):
            print(f"{familie:4} {zustand:10} {n}")
        print(f"noch nicht übergeben: {len(stand.offen())}")
        return 0
    ziel, wurzel = sync.ziel_aus(args.ziel), ablage.wurzel / "unterlagen"
    wurzel.mkdir(parents=True, exist_ok=True)

    def melden(zeile: str) -> None:
        print(zeile, flush=True)

    sync.abbruch_bei_sigterm()
    try:
        if not args.nur_uebergabe:
            if server.wecken() != 0:
                raise sync.SyncFehler("Server nicht geweckt")
            liste = lauf.auftraege_holen(ziel)
            melden(f"{len(liste)} Aufträge")
            ende = time.time() + args.minuten * 60
            from ausschreibungen.crawler.http import Abrufer
            from ausschreibungen.crawler.sperren import UNTERLAGEN_HOECHSTENS

            gedaechtnis = _sperrgedaechtnis(ablage, UNTERLAGEN_HOECHSTENS)
            melden(f"Ergebnis: {dict(lauf.laden(liste, stand, wurzel, lade_alle_plattformen(args.verzeichnis), ende=ende, limit=args.limit, melden=melden, abrufer_fuer=lambda k: Abrufer(k, gedaechtnis=gedaechtnis, melden=melden)))}")
        if not args.nur_laden:
            if server.wecken() != 0:
                raise sync.SyncFehler("Server nicht geweckt")
            melden(f"{lauf.uebergeben(stand, wurzel, ziel, melden=melden)} Verfahren übergeben")
    except sync.SyncFehler as fehler:
        print(f"Abbruch: {fehler}", file=sys.stderr)
        return 1
    return 0


def _cmd_dab_links(args: argparse.Namespace) -> int:
    """Einfache DAB-Links (23.12.2026): ``liste`` auf dem Server, ``holen`` auf dem Notebook."""
    import json

    from ausschreibungen.crawler import dab_links

    if args.aktion == "liste":
        from sqlalchemy.orm import Session

        from ausschreibungen.model import db

        engine = db.engine_fuer(db.datenbank_url(args.url))
        with Session(engine) as sitzung:
            for z in dab_links.liste(sitzung):
                print(json.dumps(z, ensure_ascii=False))
        engine.dispose()
        return 0

    from ausschreibungen import server, sync
    from ausschreibungen.crawler.ablage import Ablage

    try:
        if server.wecken() != 0:
            raise sync.SyncFehler("Server nicht geweckt")
        print(f"DAB-Links: {dab_links.holen(sync.ziel_aus(args.ziel), Ablage(args.daten).state)} Nummern abgelegt")
    except sync.SyncFehler as fehler:
        print(f"Abbruch: {fehler}", file=sys.stderr)
        return 1
    return 0


def _cmd_sync(args: argparse.Namespace) -> int:
    from ausschreibungen import sync
    from ausschreibungen.crawler.ablage import Ablage
    from ausschreibungen.crawler.status import Status

    ablage = Ablage(args.daten)
    status = Status(ablage.state / "crawler.sqlite")
    ziel = sync.ziel_aus(args.ziel)
    sync.abbruch_bei_sigterm()
    ergebnis = sync.uebergeben(status, ablage, ziel, wecken=not args.no_wake, importieren=not args.no_import, modus=args.modus, melden=lambda z: print(z, flush=True))
    text = sync.zusammenfassung(ergebnis)
    sync.protokollieren(ablage, text)
    print(text)
    return 0 if ergebnis.status == "ok" else 1


def _cmd_cleanup(args: argparse.Namespace) -> int:
    from ausschreibungen import server, sync
    from ausschreibungen.crawler.ablage import Ablage
    from ausschreibungen.crawler.status import Status

    ablage = Ablage(args.daten)
    status = Status(ablage.state / "crawler.sqlite")
    ziel = sync.ziel_aus(args.ziel)
    # 16.12.2026: geweckt wird erst in ``aufraeumen`` und nur, wenn es Kandidaten gibt (Wecken dauert rund 6 min)
    wecker = None if args.no_wake or ziel.lokal else server.wecken
    ergebnis = sync.aufraeumen(status, ablage, ziel, tage=args.tage, probelauf=args.probelauf, melden=lambda z: print(z, flush=True), wecker=wecker)
    text = f"Aufräumen #{ergebnis.lauf_id}: {ergebnis.kandidaten} Kandidaten, {ergebnis.im_archiv} im Archiv, {ergebnis.geloescht} gelöscht{' (Probelauf)' if args.probelauf else ''}"
    if ergebnis.fehlermeldung:
        text += f", {ergebnis.fehlermeldung}"
    sync.protokollieren(ablage, text)
    print(text)
    return 0 if ergebnis.fehlermeldung is None else 1


def _cmd_import(args: argparse.Namespace) -> int:
    from ausschreibungen.importer import importieren, reparsen, zusammenfassung
    from ausschreibungen.model import db

    try:
        url = db.datenbank_url(args.url)
    except ValueError as fehler:
        print(fehler, file=sys.stderr)
        return 2
    lauf = reparsen if args.befehl == "reparse" else importieren
    ergebnis = lauf(url, args.daten, args.kennung, melden=print)
    print(zusammenfassung(ergebnis))
    return 0 if ergebnis.status == "ok" else 1


def _cmd_rohdateien(args: argparse.Namespace) -> int:
    from ausschreibungen.importer.pipeline import rohdateien_zuordnen
    from ausschreibungen.model import db

    try:
        url = db.datenbank_url(args.url)
    except ValueError as fehler:
        print(fehler, file=sys.stderr)
        return 2
    geprueft, gesetzt = rohdateien_zuordnen(url, args.daten, melden=print)
    print(f"Rohdateien: {geprueft} Dateien geprüft, {gesetzt} Datensätzen zugeordnet")
    return 0


def _cmd_alerts(args: argparse.Namespace) -> int:
    from ausschreibungen.dashboard.konfig import lade_konfig
    from ausschreibungen.dashboard.warnungen import pruefen
    from ausschreibungen.model import db

    try:
        url = db.datenbank_url(args.url)
        konfig = lade_konfig(args.konfig)
    except ValueError as fehler:
        print(fehler, file=sys.stderr)
        return 2
    ergebnis = pruefen(url, args.daten, konfig, args.verzeichnis, melden=print)
    return 1 if any(b.stufe == "warnung" for b in ergebnis.neu) else 0


def _cmd_categorize(args: argparse.Namespace) -> int:
    from ausschreibungen.categories.katalog import lade_katalog
    from ausschreibungen.categories.lauf import bericht, neu_zuordnen
    from ausschreibungen.model import db

    try:
        url = db.datenbank_url(args.url)
        katalog = lade_katalog(args.katalog)
    except ValueError as fehler:
        print(fehler, file=sys.stderr)
        return 2
    ergebnis = neu_zuordnen(url, kennung=args.kennung, alle=args.all, katalog=katalog, melden=print)
    for zeile in bericht(ergebnis, katalog):
        print(zeile)
    return 0


def _cmd_eu_status(args: argparse.Namespace) -> int:
    from sqlalchemy.orm import Session

    from ausschreibungen.model import db
    from ausschreibungen.model.tabellen import eu_status_bestand

    try:
        url = db.datenbank_url(args.url)
    except ValueError as fehler:
        print(fehler, file=sys.stderr)
        return 2
    engine = db.engine_fuer(url)
    try:
        with Session(engine) as sitzung:
            geprueft, geaendert = eu_status_bestand(sitzung, alle=args.alle, melden=lambda z: print(z, flush=True))
    finally:
        engine.dispose()
    print(f"EU-Status: {geprueft} Zeilen geprüft, {geaendert} geändert")
    return 0


def _cmd_trennstriche(args: argparse.Namespace) -> int:
    """Weiche Trennstriche und Zeichen ohne Breite in gespeicherten Texten (11.12.2026); ohne --schreiben nur Probelauf."""
    from sqlalchemy.orm import Session

    from ausschreibungen.importer.trennstriche import bestand_bereinigen
    from ausschreibungen.model import db

    try:
        url = db.datenbank_url(args.url)
    except ValueError as fehler:
        print(fehler, file=sys.stderr)
        return 2
    engine = db.engine_fuer(url)
    try:
        with Session(engine) as sitzung:
            zahlen = bestand_bereinigen(sitzung, schreiben=args.schreiben, kennung=args.kennung, beispiele=args.beispiele,
                                        melden=lambda z: print(z, flush=True))
    finally:
        engine.dispose()
    for schluessel, n in sorted(zahlen.items()):
        print(f"{schluessel}\t{n}")
    geaendert = sum(n for s, n in zahlen.items() if not s.endswith("unverändert"))
    print(f"{geaendert} Zeilen {'geändert' if args.schreiben else 'würden geändert (Probelauf, --schreiben zum Eintragen)'}")
    return 0


def _cmd_service_bund_alt(args: argparse.Namespace) -> int:
    """service.bund.de: Zeilen des alten Portals mit ihrer neuen Seite ``tender/<Nr>`` zusammenführen (13.12.2026); ohne --schreiben
    nur Probelauf. Gibt jedes Paar aus (``PAAR`` alt, neu, Art, Titel, gemeinsame Link-Schlüssel, Regel: link, los, frist oder
    ohne_link)."""
    from sqlalchemy.orm import Session

    from ausschreibungen.crawler.ablage import datenverzeichnis
    from ausschreibungen.importer import service_bund_alt
    from ausschreibungen.model import db

    if args.probe and args.schreiben:
        print("--probe und --schreiben schließen sich aus", file=sys.stderr)
        return 2
    try:
        url = db.datenbank_url(args.url)
    except ValueError as fehler:
        print(fehler, file=sys.stderr)
        return 2
    archiv = (args.daten or datenverzeichnis()) / "raw" / "archive"

    def lesen(rohdatei: str) -> bytes | None:
        try:
            return (archiv / rohdatei).read_bytes()
        except OSError:
            return None

    engine = db.engine_fuer(url)
    try:
        with Session(engine) as sitzung:
            paare, zahlen = service_bund_alt.bestand(sitzung, lesen, schreiben=args.schreiben, melden=lambda z: print(z, flush=True))
    finally:
        engine.dispose()
    for p in paare:
        print("\t".join(("PAAR", p.alt, p.neu, p.art, p.titel, " ".join(p.schluessel), p.regel)))
    for schluessel, n in sorted(zahlen.items()):
        print(f"{schluessel}\t{n}")
    print(f"{len(paare)} Paare {'zusammengeführt' if args.schreiben else 'zusammenzuführen (Probelauf, --schreiben zum Eintragen)'}"
          + ("; danach: ausschreibungen gruppen neu" if paare else ""))
    return 0


def _cmd_verschobene_dateien(args: argparse.Namespace) -> int:
    """Dieselbe Datei unter alter und neuer Adresse derselben Quelle (Kiel, 22.12.2026) zusammenführen; ohne --schreiben nur
    Probelauf. Gibt jedes Paar aus (``PAAR`` Quelle, alt, neu, Titel)."""
    from sqlalchemy.orm import Session

    from ausschreibungen.importer import verschoben
    from ausschreibungen.model import db

    if args.probe and args.schreiben:
        print("--probe und --schreiben schließen sich aus", file=sys.stderr)
        return 2
    try:
        url = db.datenbank_url(args.url)
    except ValueError as fehler:
        print(fehler, file=sys.stderr)
        return 2
    engine = db.engine_fuer(url)
    try:
        with Session(engine) as sitzung:
            paare, zahlen = verschoben.bestand(sitzung, schreiben=args.schreiben, melden=lambda z: print(z, flush=True))
    finally:
        engine.dispose()
    for p in paare:
        print("\t".join(("PAAR", p.quelle, p.alt, p.neu, p.titel)))
    for schluessel, n in sorted(zahlen.items()):
        print(f"{schluessel}\t{n}")
    print(f"{len(paare)} Paare {'zusammengeführt' if args.schreiben else 'zusammenzuführen (Probelauf, --schreiben zum Eintragen)'}"
          + ("; danach: ausschreibungen gruppen neu" if paare else ""))
    return 0


def _cmd_aufhebung(args: argparse.Namespace) -> int:
    """Merkmal „aufhebung“ im Bestand; ohne --schreiben nur Zahlen und Beispiele. Bei eForms-Quellen mit XML-Rohdatei (doe) kommt die
    Angabe der Quelle aus dem Archiv, ohne die Zeile neu zu lesen."""
    import collections
    import re

    from sqlalchemy.orm import Session

    from ausschreibungen.crawler.ablage import datenverzeichnis
    from ausschreibungen.model import db
    from ausschreibungen.model.aufhebung import aus_ergebniscodes
    from ausschreibungen.model.tabellen import aufhebung_bestand

    try:
        url = db.datenbank_url(args.url)
    except ValueError as fehler:
        print(fehler, file=sys.stderr)
        return 2
    archiv = (args.daten or datenverzeichnis()) / "raw" / "archive"
    code = re.compile(rb"<(?:\w+:)?TenderResultCode[^>]*>\s*([\w-]+)\s*<")
    fehlt = 0

    def angabe(z) -> str | None:
        nonlocal fehlt
        if z.bekanntmachungsart != "vergabebekanntmachung" or not (z.rohdatei or "").endswith(".xml"):
            return None
        try:
            return aus_ergebniscodes([c.decode() for c in code.findall((archiv / z.rohdatei).read_bytes())])
        except OSError:
            fehlt += 1
            return None

    engine = db.engine_fuer(url)
    try:
        with Session(engine) as sitzung:
            geprueft, aenderungen = aufhebung_bestand(sitzung, schreiben=args.schreiben, angabe=angabe, melden=lambda z: print(z, flush=True))
    finally:
        engine.dispose()
    for (quelle, art, neu, herkunft), n in sorted(collections.Counter((a[1], a[2], a[4], a[5]) for a in aenderungen).items()):
        print(f"{quelle}\t{art}\t{neu or 'leer'}\t{herkunft or '-'}\t{n}")
    if args.liste:
        for a in aenderungen:
            print("\t".join(str(x) for x in ("ZEILE", *a)))
    print(f"Aufhebung: {geprueft} Zeilen geprüft, {len(aenderungen)} {'eingetragen' if args.schreiben else 'einzutragen'}, {fehlt} Rohdateien nicht lesbar")
    if not args.schreiben:
        print("Probelauf, nichts geändert (--schreiben zum Eintragen)")
    return 0


def _cmd_datum(args: argparse.Namespace) -> int:
    from sqlalchemy.orm import Session

    from ausschreibungen.crawler.ablage import datenverzeichnis
    from ausschreibungen.importer import datum
    from ausschreibungen.model import db

    try:
        url = db.datenbank_url(args.url)
    except ValueError as fehler:
        print(fehler, file=sys.stderr)
        return 2
    archiv = datenverzeichnis(args.daten) / "raw" / "archive"
    engine = db.engine_fuer(url)
    try:
        with Session(engine) as sitzung:
            if args.eingang:
                print(f"Eingang: {datum.eingang_setzen(sitzung)} Zeilen gesetzt", flush=True)
                return 0
            if args.umgedeutet:
                bericht = datum.umgedeutete_finden(sitzung, args.umgedeutet, lambda rel: (archiv / rel).read_bytes(), melden=lambda z: print(z, flush=True))
                sitzung.rollback()
                for (quelle, host), zahlen in sorted(bericht.je_stelle.items()):
                    print(f"{quelle}\t{host or '-'}\tumgedeutet {zahlen['umgedeutet']}")
                for text in bericht.fehler[:20]:
                    print(f"  nicht lesbar: {text}")
                print(f"Datum: {bericht.geprueft} Zeilen geprüft, {len(bericht.herkunft)} umgedeutet, {len(bericht.fehler)} nicht lesbar")
                print(f"geschrieben, {datum.schreiben(sitzung, bericht)} Veröffentlichungsdaten geleert" if args.schreiben
                      else "Probelauf, nichts geändert (--schreiben zum Eintragen)")
                return 0
            angaben = datum.angaben_laden(sitzung, args.kennung)
            sitzung.rollback()
            nachweis = {}
            if args.nachweis:
                with open(args.nachweis, encoding="utf-8") as datei:
                    nachweis = datum.nachweis_lesen(datei)
            bericht = datum.entscheiden(angaben, lambda rel: (archiv / rel).read_bytes(), nachweis, melden=lambda z: print(z, flush=True))
            for (quelle, host), zahlen in sorted(bericht.je_stelle.items()):
                if zahlen["abruftag"] or zahlen["offen"]:
                    print(f"{quelle}\t{host or '-'}\tseite {zahlen['seite']}\tliste {zahlen['liste']}\tabruftag {zahlen['abruftag']}\toffen {zahlen['offen']}")
            for text in bericht.fehler[:20]:
                print(f"  nicht lesbar: {text}")
            print(f"Datum: {bericht.geprueft} Zeilen geprüft, {dict(bericht.zahlen())}, {len(bericht.fehler)} nicht lesbar")
            if args.schreiben:
                print(f"geschrieben, {datum.schreiben(sitzung, bericht)} Veröffentlichungsdaten geleert")
            else:
                print("Probelauf, nichts geändert (--schreiben zum Eintragen)")
    finally:
        engine.dispose()
    return 0


def _cmd_geo(args: argparse.Namespace) -> int:
    from ausschreibungen.geo import bestand_bundesland, bestand_verorten
    from ausschreibungen.model import db

    try:
        url = db.datenbank_url(args.url)
    except ValueError as fehler:
        print(fehler, file=sys.stderr)
        return 2
    if args.bundesland:
        b = bestand_bundesland(url, melden=print)
        laender = ", ".join(f"{k} {b[k]}" for k in sorted(b) if k not in ("geprueft", "gesetzt"))
        print(f"Bundesland: {b['geprueft']} Zeilen ohne Bundesland geprüft, {b['gesetzt']} aus der PLZ gesetzt ({laender})")
        return 0
    if args.leistungstext:
        from ausschreibungen.importer.leistung import bestand_nachberechnen

        z = bestand_nachberechnen(url, melden=print)
        print(f"Leistungstext: {z['geprueft']} an der alten Grenze gekürzte geprüft, {z['ersetzt']} neu berechnet, Kategorien bei {z['kategorien_geaendert']} geändert")
        return 0
    if args.auftragnehmer_neu:
        from ausschreibungen.importer.felder import bestand_auftragnehmer_neu

        z = bestand_auftragnehmer_neu(url, probe=args.probe, melden=print, vorher=args.vorher)
        print("Auftragnehmer neu" + (" (Probe, nichts geschrieben)" if args.probe else "") + ": " + ", ".join(f"{k} {n}" for k, n in z.items()))
        return 0
    if args.zuschlag_deeplink:
        from ausschreibungen.importer import zuschlag

        z = zuschlag.bestand(url, probe=args.probe, melden=print)
        print("Auftragnehmer über den Deeplink" + (" (Probe, nichts geschrieben)" if args.probe else "") + ": " + ", ".join(f"{k} {n}" for k, n in sorted(z.items())))
        return 0
    if args.auftragswert_neu:
        from ausschreibungen.importer.felder import bestand_auftragswert_neu

        z = bestand_auftragswert_neu(url, probe=args.probe, melden=print)
        print("Auftragswert neu" + (" (Probe, nichts geschrieben)" if args.probe else "") + ": " + ", ".join(f"{k} {n}" for k, n in sorted(z.items())))
        return 0
    if args.felder:
        from ausschreibungen.importer.felder import bestand_fuellen

        z = bestand_fuellen(url, probe=args.probe, melden=print)
        print("Felder aus dem Volltext" + (" (Probe, nichts geschrieben)" if args.probe else "") + ": " + ", ".join(f"{k} {n}" for k, n in z.items()))
        return 0
    z = bestand_verorten(url, alle=args.alle, melden=print)
    gesamt = sum(n for k, n in z.items() if k != "geaendert")
    teile = ", ".join(f"{k} {z[k]}" for k in ("ausfuehrungsort", "auftraggeber", "ohne"))
    print(f"Lage: {gesamt} Zeilen geprüft ({teile}), {z['geaendert']} geändert")
    return 0


def _cmd_bi_codes(args: argparse.Namespace) -> int:
    from datetime import datetime

    from sqlalchemy.orm import Session

    from ausschreibungen.model.bi_codes import codes_im_bestand
    from ausschreibungen.model import db

    try:
        url = db.datenbank_url(args.url)
    except ValueError as fehler:
        print(fehler, file=sys.stderr)
        return 2
    engine = db.engine_fuer(url)
    with Session(engine) as sitzung:
        for code in codes_im_bestand(sitzung, datetime.now().year):
            print(code)
    engine.dispose()
    return 0


def _cmd_aumass_av(args: argparse.Namespace) -> int:
    from sqlalchemy.orm import Session

    from ausschreibungen.model import db
    from ausschreibungen.model.aumass_av import av_im_bestand

    try:
        url = db.datenbank_url(args.url)
    except ValueError as fehler:
        print(fehler, file=sys.stderr)
        return 2
    engine = db.engine_fuer(url)
    with Session(engine) as sitzung:
        for av in av_im_bestand(sitzung):
            print(av)
    engine.dispose()
    return 0


def _cmd_fristen(args: argparse.Namespace) -> int:
    from ausschreibungen.importer.frist import bestand
    from ausschreibungen.model import db

    try:
        url = db.datenbank_url(args.url)
    except ValueError as fehler:
        print(fehler, file=sys.stderr)
        return 2
    z = bestand(url, probe=not args.schreiben, melden=print)
    print("Fristen und Einstufung" + ("" if args.schreiben else " (Probe, nichts geschrieben)") + ": " + ", ".join(f"{k} {n}" for k, n in sorted(z.items())))
    return 0


def _cmd_ted_abgleich(args: argparse.Namespace) -> int:
    from ausschreibungen.importer.ted_abgleich import bestand
    from ausschreibungen.model import db

    try:
        url = db.datenbank_url(args.url)
    except ValueError as fehler:
        print(fehler, file=sys.stderr)
        return 2
    z = bestand(url, args.daten, schreiben=args.schreiben, melden=print, grenze=args.grenze)
    print("TED-Abgleich" + ("" if args.schreiben else " (Probe, nichts geschrieben)") + ": " + ", ".join(f"{k} {n}" for k, n in sorted(z.items())))
    return 0


def _cmd_gruppen(args: argparse.Namespace) -> int:
    from datetime import datetime, timezone

    from sqlalchemy.orm import Session

    from ausschreibungen.importer.verbund import neu_aufbauen
    from ausschreibungen.model import db

    try:
        url = db.datenbank_url(args.url)
    except ValueError as fehler:
        print(fehler, file=sys.stderr)
        return 2
    engine = db.engine_fuer(url)
    try:
        with Session(engine) as sitzung:
            ergebnis = neu_aufbauen(sitzung, datetime.now(timezone.utc))
            if args.probe:
                sitzung.rollback()
                print("Probe: nichts gespeichert")
            else:
                sitzung.commit()
        for zeile in ergebnis.bericht():
            print(zeile)
    finally:
        engine.dispose()
    return 0


def _cmd_ueberschneidung(args: argparse.Namespace) -> int:
    from sqlalchemy.orm import Session

    from ausschreibungen.dashboard import ueberschneidung
    from ausschreibungen.model import db

    try:
        url = db.datenbank_url(args.url)
    except ValueError as fehler:
        print(fehler, file=sys.stderr)
        return 2
    engine = db.engine_fuer(url)
    try:
        with Session(engine) as sitzung:
            for zeile in ueberschneidung.bericht(ueberschneidung.auswerten(sitzung), args.partner):
                print(zeile)
    finally:
        engine.dispose()
    return 0


def _cmd_validate(args: argparse.Namespace) -> int:
    from datetime import datetime, timezone

    from ausschreibungen import validation
    from ausschreibungen.model import db

    kennungen = [args.kennung] if args.kennung else None
    if args.nur_golden:
        # Smoke vom Notebook: nur Golden-Sets und Gesamtzahl live, keine Datenbank, kein Laufprotokoll.
        try:
            plattformen = validation.aktive_plattformen(args.verzeichnis, kennungen)
        except KeyError as fehler:
            print(fehler, file=sys.stderr)
            return 2
        rc = 0
        for kennung, konfiguration in plattformen.items():
            golden, gesamt, hinweise = validation.golden_pruefen(kennung, konfiguration, args.golden, datetime.now(timezone.utc), melden=print)
            ergebnis = validation.PlattformErgebnis(kennung=kennung, golden=golden, gesamtzahl=gesamt, hinweise=hinweise)
            for zeile in validation.bericht(ergebnis, mit_status=False):
                print(zeile)
            if golden is None or golden.geladen < golden.anzahl:
                rc = 1
        return rc
    try:
        url = db.datenbank_url(args.url)
    except ValueError as fehler:
        print(fehler, file=sys.stderr)
        return 2
    try:
        ergebnisse = validation.validieren(url, kennungen, konfig_verzeichnis=args.verzeichnis, golden_verzeichnis=args.golden, live=not args.ohne_live, melden=print, parallel=args.parallel)
    except KeyError as fehler:
        print(fehler, file=sys.stderr)
        return 2
    if not ergebnisse:
        print("Keine aktive Plattform mit Adapter", file=sys.stderr)
        return 2
    return 0 if all(e.status == "ok" for e in ergebnisse) else 1


def _cmd_server(args: argparse.Namespace) -> int:
    from ausschreibungen import server

    if args.aktion == "wake":
        return server.wecken()
    if args.aktion == "status":
        return server.zustand()
    return server.abschalten(erzwingen=args.force)


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="ausschreibungen")
    sub = parser.add_subparsers(dest="befehl", required=True)

    p_crawl = sub.add_parser("crawl", help="Plattform abrufen (Live-Zugriff; nie in pytest)")
    p_crawl.add_argument("kennung", help="Plattform-Kennung, z. B. doe")
    gruppe = p_crawl.add_mutually_exclusive_group()
    gruppe.add_argument("--full", action="store_true", help="historischer Vollimport (fortsetzbar)")
    gruppe.add_argument("--incremental", action="store_true", help="nur Neues seit dem letzten Stand (Standard)")
    p_crawl.add_argument("--limit", type=int, help="höchstens N Bekanntmachungsversionen verarbeiten")
    p_crawl.add_argument("--hoechstens-minuten", type=float, help="nach so vielen Minuten keinen neuen Auftrag mehr beginnen (Rest im nächsten Lauf)")
    p_crawl.add_argument("--seit", help="Startdatum JJJJ-MM-TT (überschreibt den gespeicherten Stand)")
    p_crawl.add_argument("--nachpruefen-seit", help="nur doe: alle Tagesexporte ab JJJJ-MM-TT erneut holen; nur Fehlendes wird gespeichert (26.11.2026)")
    p_crawl.add_argument("--offene-aus-monaten", help="nur doe: Monatsexporte JJJJ-MM[,JJJJ-MM…] holen, davon nur Unbekanntes aus Verfahren mit Frist ab heute (2.12.2026)")
    p_crawl.add_argument("--daten", type=Path, help="Datenverzeichnis; sonst AUSSCHREIBUNGEN_DATEN oder ~/daten")
    p_crawl.add_argument("--verzeichnis", type=Path, default=KONFIG_VERZEICHNIS, help="Ordner mit <kennung>.yaml")
    p_crawl.set_defaults(func=_cmd_crawl)

    p_voll = sub.add_parser("volltext-nachladen", help="Bekanntmachungs-PDFs zu schon gespeicherten Bekanntmachungen laden (Live-Zugriff; nie in pytest)")
    p_voll.add_argument("kennung", help="Plattform-Kennung, z. B. dtvp oder meinauftrag-rib")
    p_voll.add_argument("--limit", type=int, help="höchstens N Bekanntmachungen prüfen")
    p_voll.add_argument("--hoechstens-minuten", type=float, help="nach so vielen Minuten keine weitere Bekanntmachung beginnen")
    p_voll.add_argument("--daten", type=Path, help="Datenverzeichnis; sonst AUSSCHREIBUNGEN_DATEN oder ~/daten")
    p_voll.add_argument("--verzeichnis", type=Path, default=KONFIG_VERZEICHNIS, help="Ordner mit <kennung>.yaml")
    p_voll.set_defaults(func=_cmd_volltext_nachladen)

    p_verf = sub.add_parser("verfahren-nachladen", help="Verfahrensangaben (cosinex) zu schon gespeicherten Bekanntmachungen laden (Live-Zugriff; nie in pytest)")
    p_verf.add_argument("kennung", help="Plattform-Kennung einer cosinex-Plattform, z. B. dtvp")
    p_verf.add_argument("--limit", type=int, help="höchstens N Bekanntmachungen prüfen")
    p_verf.add_argument("--hoechstens-minuten", type=float, help="nach so vielen Minuten keine weitere Bekanntmachung beginnen")
    p_verf.add_argument("--daten", type=Path, help="Datenverzeichnis; sonst AUSSCHREIBUNGEN_DATEN oder ~/daten")
    p_verf.add_argument("--verzeichnis", type=Path, default=KONFIG_VERZEICHNIS, help="Ordner mit <kennung>.yaml")
    p_verf.set_defaults(func=_cmd_verfahren_nachladen)

    p_zus = sub.add_parser("zuschlag-nachladen", help="Zuschlagsliste der Bieteranwendung der Deutschen eVergabe laden: Gewinner der "
                           "Zuschlagsmeldungen mit Deeplink …/awardnotice (Live-Zugriff, anonyme Sitzung; nie in pytest)")
    p_zus.add_argument("--daten", type=Path, help="Datenverzeichnis; sonst AUSSCHREIBUNGEN_DATEN oder ~/daten")
    p_zus.set_defaults(func=_cmd_zuschlag_nachladen)

    p_sperren = sub.add_parser("sperren", help="Sperrgedächtnis: Hosts, die uns sperren und bis zur nächsten Probe nicht abgerufen werden")
    p_sperren.add_argument("--freigeben", nargs="+", metavar="HOST", help="Sperre von Hand aufheben (z. B. nach Zusage des Betreibers)")
    p_sperren.add_argument("--daten", type=Path, help="Datenverzeichnis; sonst AUSSCHREIBUNGEN_DATEN oder ~/daten")
    p_sperren.set_defaults(func=_cmd_sperren)

    p_status = sub.add_parser("status", help="Stand der Status-Datenbank und letzte Läufe")
    p_status.add_argument("--daten", type=Path, help="Datenverzeichnis; sonst AUSSCHREIBUNGEN_DATEN oder ~/daten")
    p_status.add_argument("--limit", type=int, default=10, help="Anzahl Läufe")
    p_status.set_defaults(func=_cmd_status)

    sub.add_parser("version", help="Versionsnummer ausgeben").set_defaults(func=_cmd_version)

    p_config = sub.add_parser("config", help="Plattform-Konfigurationen prüfen und auflisten")
    p_config.add_argument(
        "--verzeichnis", type=Path, default=KONFIG_VERZEICHNIS, help="Ordner mit <kennung>.yaml"
    )
    p_config.add_argument("--crawlbar", action="store_true", help="nur Kennungen ausgeben, die der Nachtlauf abrufen soll")
    p_config.add_argument("--gruppen", action="store_true", help="mit --crawlbar: eine Zeile je Host (parallel abrufbare Gruppen)")
    p_config.add_argument("--tagsueber", action="store_true", help="mit --gruppen: die Plattformen des Tageslaufs (abruf: tag)")
    p_config.add_argument("--verfahrensangaben", action="store_true", help="mit --crawlbar: nur Plattformen mit Verfahrensangaben (cosinex)")
    p_config.set_defaults(func=_cmd_config)

    p_sync = sub.add_parser("sync", help="offene Rohdateien an den Server übergeben (wecken, rsync, Hash-Prüfung, Import)")
    p_sync.add_argument("--ziel", help="Benutzer@Host (sonst AUSSCHREIBUNGEN_SERVER) oder lokales Verzeichnis")
    p_sync.add_argument("--no-wake", action="store_true", help="Server nicht wecken (läuft bereits)")
    p_sync.add_argument("--no-import", action="store_true", help="Import auf dem Server nicht anstoßen")
    p_sync.add_argument("--modus", choices=("manuell", "zeitplan"), default="manuell", help="Kennzeichnung im Laufprotokoll")
    p_sync.add_argument("--daten", type=Path, help="Datenverzeichnis; sonst AUSSCHREIBUNGEN_DATEN oder ~/daten")
    p_sync.set_defaults(func=_cmd_sync)

    p_cleanup = sub.add_parser("cleanup", help="bestätigte Rohdateien nach der Vorhaltefrist löschen, wenn der Server sie im Archiv hat")
    p_cleanup.add_argument("--tage", type=int, help=f"Vorhaltefrist in Tagen; sonst AUSSCHREIBUNGEN_VORHALTETAGE oder {30}")
    p_cleanup.add_argument("--probelauf", action="store_true", help="nur anzeigen, nichts löschen")
    p_cleanup.add_argument("--ziel", help="Benutzer@Host (sonst AUSSCHREIBUNGEN_SERVER) oder lokales Verzeichnis")
    p_cleanup.add_argument("--no-wake", action="store_true", help="Server nicht wecken (läuft bereits)")
    p_cleanup.add_argument("--daten", type=Path, help="Datenverzeichnis; sonst AUSSCHREIBUNGEN_DATEN oder ~/daten")
    p_cleanup.set_defaults(func=_cmd_cleanup)

    for name, hilfe in (
        ("import", "Rohdateien aus raw/incoming/ in die Datenbank importieren und nach raw/archive/ verschieben (Server)"),
        ("reparse", "raw/archive/ neu parsen und die geparsten Felder ersetzen; Rohdateien bleiben unverändert (Server)"),
    ):
        p = sub.add_parser(name, help=hilfe)
        p.add_argument("--kennung", help="nur diese Plattform, z. B. doe")
        p.add_argument("--daten", type=Path, help="Datenverzeichnis mit raw/; sonst AUSSCHREIBUNGEN_DATEN oder ~/daten")
        p.add_argument("--url", help="Datenbank-URL; sonst Umgebungsvariable AUSSCHREIBUNGEN_DB_URL")
        p.set_defaults(func=_cmd_import)

    p_alerts = sub.add_parser("alerts", help="Warnungsprüfung: Notebook-Läufe übernehmen, Einbruch, Ausfall, Übergabe, Platz, Validierung (Server)")
    p_alerts.add_argument("--daten", type=Path, help="Datenverzeichnis mit raw/; sonst AUSSCHREIBUNGEN_DATEN oder ~/daten")
    p_alerts.add_argument("--konfig", type=Path, help="Dashboard-Konfiguration; sonst config/dashboard.yaml")
    p_alerts.add_argument("--verzeichnis", type=Path, default=KONFIG_VERZEICHNIS, help="Ordner mit <kennung>.yaml")
    p_alerts.add_argument("--url", help="Datenbank-URL; sonst Umgebungsvariable AUSSCHREIBUNGEN_DB_URL")
    p_alerts.set_defaults(func=_cmd_alerts)

    p_roh = sub.add_parser("rohdateien", help="Rohdatei-Verweise (Spalte rohdatei) für den Bestand nachtragen, ohne zu parsen (Server)")
    p_roh.add_argument("--daten", type=Path, help="Datenverzeichnis mit raw/; sonst AUSSCHREIBUNGEN_DATEN oder ~/daten")
    p_roh.add_argument("--url", help="Datenbank-URL; sonst Umgebungsvariable AUSSCHREIBUNGEN_DB_URL")
    p_roh.set_defaults(func=_cmd_rohdateien)

    p_kat = sub.add_parser("categorize", help="Kategorien und Auftragsart in der Datenbank neu zuordnen, ohne Neu-Import (Server)")
    p_kat.add_argument("--kennung", help="nur diese Plattform")
    p_kat.add_argument("--all", action="store_true", help="alle Datensätze (nach einer Katalogänderung); sonst nur solche ohne Kategorie")
    p_kat.add_argument("--katalog", type=Path, help="Katalogdatei; sonst config/kategorien.yaml")
    p_kat.add_argument("--url", help="Datenbank-URL; sonst Umgebungsvariable AUSSCHREIBUNGEN_DB_URL")
    p_kat.set_defaults(func=_cmd_categorize)

    p_eu = sub.add_parser("eu-status", help="EU-Status (EU-weit oder national) aus Verfahrensart, Vergabeordnung und Text ableiten, ohne Neu-Import (Server)")
    p_eu.add_argument("--alle", action="store_true", help="alle Zeilen (nach geänderten Regeln); sonst nur solche ohne Status")
    p_eu.add_argument("--url", help="Datenbank-URL; sonst Umgebungsvariable AUSSCHREIBUNGEN_DB_URL")
    p_eu.set_defaults(func=_cmd_eu_status)

    p_auf = sub.add_parser("aufhebung", help="Merkmal „aufhebung“ (ohne Zuschlag beendet) im Bestand ableiten, ohne Neu-Import (Server)")
    p_auf.add_argument("--schreiben", action="store_true", help="eintragen; sonst Probelauf")
    p_auf.add_argument("--liste", action="store_true", help="jede betroffene Zeile ausgeben")
    p_auf.add_argument("--daten", type=Path, help="Datenverzeichnis mit raw/; sonst AUSSCHREIBUNGEN_DATEN oder ~/daten")
    p_auf.add_argument("--url", help="Datenbank-URL; sonst Umgebungsvariable AUSSCHREIBUNGEN_DB_URL")
    p_auf.set_defaults(func=_cmd_aufhebung)

    p_sba = sub.add_parser("service-bund-alt", help="service.bund.de: Zeilen des alten Portals (bis 06.12.2026) mit derselben Bekanntmachung "
                           "des neuen (tender/<Nr>) zusammenführen, ohne Neu-Import (Server); ohne --schreiben nur Probelauf")
    p_sba.add_argument("--probe", action="store_true", help="nur Paare und Zahlen ausgeben (Standard)")
    p_sba.add_argument("--schreiben", action="store_true", help="alte Zeile auf die neue Quell-ID umschreiben, neue Zeile wird nächste Version")
    p_sba.add_argument("--daten", type=Path, help="Datenverzeichnis mit raw/archive; sonst AUSSCHREIBUNGEN_DATEN oder ~/daten")
    p_sba.add_argument("--url", help="Datenbank-URL; sonst Umgebungsvariable AUSSCHREIBUNGEN_DB_URL")
    p_sba.set_defaults(func=_cmd_service_bund_alt)

    p_vd = sub.add_parser("verschobene-dateien", help="Kiel u. a.: dieselbe PDF unter alter und neuer Adresse derselben Quelle zusammenführen "
                          "(ältere Zeile wird erste Version der neuen Adresse, Server); ohne --schreiben nur Probelauf")
    p_vd.add_argument("--probe", action="store_true", help="nur Paare und Zahlen ausgeben (Standard)")
    p_vd.add_argument("--schreiben", action="store_true", help="ältere Zeile auf die neue Quell-ID umschreiben, neue Zeile wird nächste Version")
    p_vd.add_argument("--url", help="Datenbank-URL; sonst Umgebungsvariable AUSSCHREIBUNGEN_DB_URL")
    p_vd.set_defaults(func=_cmd_verschobene_dateien)

    p_trenn = sub.add_parser("trennstriche", help="weiche Trennstriche und Zeichen ohne Breite in gespeicherten Volltexten auflösen, ohne "
                             "Neu-Import (Server); ohne --schreiben nur Probelauf")
    p_trenn.add_argument("--schreiben", action="store_true", help="eintragen; sonst Probelauf mit Zahlen und Beispielen")
    p_trenn.add_argument("--kennung", help="nur diese Plattform, z. B. doe")
    p_trenn.add_argument("--beispiele", type=int, default=3, help="Beispiele je Quelle und Art (Standard 3)")
    p_trenn.add_argument("--url", help="Datenbank-URL; sonst Umgebungsvariable AUSSCHREIBUNGEN_DB_URL")
    p_trenn.set_defaults(func=_cmd_trennstriche)

    p_datum = sub.add_parser("datum",help="Eingang bei uns und Veröffentlichung laut Quelle im Bestand trennen (Server); ohne --schreiben nur Probelauf")
    p_datum.add_argument("--eingang", action="store_true", help="nur eingang_am füllen (frühester Abruf)")
    p_datum.add_argument("--kennung", help="nur diese Plattform")
    p_datum.add_argument("--umgedeutet", nargs="+", metavar="KENNUNG", help="Zeilen dieser Plattformen prüfen, deren Parser kein Datum mehr liefert")
    p_datum.add_argument("--nachweis", help="Tage der Liste aus den Crawl-Protokollen: kette<TAB>schlüssel<TAB>tag oder -")
    p_datum.add_argument("--schreiben", action="store_true", help="Herkunft eintragen und Abruftage aus dem Veröffentlichungsdatum nehmen")
    p_datum.add_argument("--daten", help="Datenverzeichnis; sonst AUSSCHREIBUNGEN_DATEN")
    p_datum.add_argument("--url", help="Datenbank-URL; sonst Umgebungsvariable AUSSCHREIBUNGEN_DB_URL")
    p_datum.set_defaults(func=_cmd_datum)

    p_geo = sub.add_parser("geo", help="Lage (Breite, Länge) für die Umkreissuche aus dem Ortsverzeichnis setzen, ohne Neu-Import (Server)")
    p_geo.add_argument("--alle", action="store_true", help="alle Zeilen (nach einer neuen Ortsdatei); sonst nur solche ohne Lage")
    p_geo.add_argument("--url", help="Datenbank-URL; sonst Umgebungsvariable AUSSCHREIBUNGEN_DB_URL")
    p_geo.add_argument("--bundesland", action="store_true", help="statt der Lage: fehlendes Bundesland aus der PLZ von Auftraggeber bzw. Ausführungsort setzen")
    p_geo.add_argument("--leistungstext", action="store_true", help="statt der Lage: bei 6.000 Zeichen abgeschnittene Leistungstexte neu berechnen (26.11.2026)")
    p_geo.add_argument("--felder", action="store_true", help="statt der Lage: leere Referenznummer, CPV und Auftraggeber-Adresse aus dem Volltext füllen (28.11.2026); danach gruppen neu")
    p_geo.add_argument("--auftragnehmer-neu", action="store_true", help="statt der Lage: Auftragnehmer der Vergaben bereinigen bzw. aus dem Text neu lesen (07.12.2026)")
    p_geo.add_argument("--vorher", metavar="DATEI", default=None,
                       help="mit --auftragnehmer-neu: Ausgabe (AENDERUNG-Zeilen) eines früheren Laufs; Zeilen, die noch dessen neuen Wert tragen, "
                            "werden aus dem alten Wert neu bereinigt (Rücknahme zu kurz geschnittener Namen, 13.12.2026)")
    p_geo.add_argument("--auftragswert-neu", action="store_true", help="statt der Lage: Auftragswert der Vergaben prüfen (Platzhalter, Schwellen) bzw. aus Text und Auftragnehmern füllen (10.12.2026)")
    p_geo.add_argument("--zuschlag-deeplink", action="store_true", help="statt der Lage: Zuschlagsmeldungen (doe, service-bund) mit Deeplink "
                       "„…/awardnotice“ ohne Gewinner aus dem Zuschlag derselben GUID füllen (11.12.2026); vorher --auftragnehmer-neu")
    p_geo.add_argument("--probe", action="store_true", help="mit --felder, --auftragnehmer-neu, --auftragswert-neu bzw. --zuschlag-deeplink: nur melden, nichts schreiben")
    p_geo.set_defaults(func=_cmd_geo)

    p_validate = sub.add_parser("validate", help="Crawler-Validierung: Golden-Sets live, Gesamtzahl, Vollständigkeit und Füllgrad der letzten 30 Tage (Server)")
    p_validate.add_argument("--kennung", help="nur diese Plattform, z. B. doe (sonst alle aktiven mit Adapter)")
    p_validate.add_argument("--url", help="Datenbank-URL; sonst Umgebungsvariable AUSSCHREIBUNGEN_DB_URL")
    p_validate.add_argument("--verzeichnis", type=Path, default=KONFIG_VERZEICHNIS, help="Ordner mit <kennung>.yaml")
    p_validate.add_argument("--golden", type=Path, default=PROJEKT_WURZEL / "tests" / "golden", help="Ordner mit den Golden-Sets <kennung>.yaml")
    p_validate.add_argument("--ohne-live", action="store_true", help="keine Plattformabrufe (nur Datenbank-Kennzahlen)")
    p_validate.add_argument("--nur-golden", action="store_true", help="nur Golden-Sets und Gesamtzahl live prüfen, ohne Datenbank (Smoke vom Notebook)")
    p_validate.add_argument("--parallel", type=int, default=8, help="gleichzeitige Live-Prüfungen, je Host eine Kette (Standard 8)")
    p_validate.set_defaults(func=_cmd_validate)

    p_ueber = sub.add_parser("ueberschneidung", help="Texte je Plattform: nur dort, mit welchen Plattformen geteilt (Dubletten-Gruppen und Fundstellen, Server)")
    p_ueber.add_argument("--url", help="Datenbank-URL; sonst Umgebungsvariable AUSSCHREIBUNGEN_DB_URL")
    p_ueber.add_argument("--partner", type=int, default=5, help="so viele Plattformen mit den meisten gemeinsamen Texten je Zeile (Standard 5)")
    p_ueber.set_defaults(func=_cmd_ueberschneidung)

    p_bi = sub.add_parser("bi-codes", help="Kennungen auf bi-medien.de, die Links und Texte anderer Quellen nennen (Server; für den Crawl)")
    p_bi.add_argument("--url", help="Datenbank-URL; sonst Umgebungsvariable AUSSCHREIBUNGEN_DB_URL")
    p_bi.set_defaults(func=_cmd_bi_codes)

    p_av = sub.add_parser("aumass-av", help="AV-Nummern von aumass, die doe und service-bund schon führen (Server; für den Crawl von aumass-websuche)")
    p_av.add_argument("--url", help="Datenbank-URL; sonst Umgebungsvariable AUSSCHREIBUNGEN_DB_URL")
    p_av.set_defaults(func=_cmd_aumass_av)

    p_fri = sub.add_parser("fristen", help="Ausschreibungen ohne Frist: Einstufung korrigieren und Frist aus dem Volltext nachtragen (Server); ohne --schreiben nur Probelauf; danach „gruppen neu“")
    p_fri.add_argument("--schreiben", action="store_true", help="Änderungen speichern")
    p_fri.add_argument("--url", help="Datenbank-URL; sonst Umgebungsvariable AUSSCHREIBUNGEN_DB_URL")
    p_fri.set_defaults(func=_cmd_fristen)

    p_ta = sub.add_parser("ted-abgleich", help="EU-Ausschreibungen ohne eForms-Fassung bei TED suchen, TED-Nummer eintragen und die Meldung laden (Server); ohne --schreiben nur Probelauf; danach „gruppen neu“")
    p_ta.add_argument("--schreiben", action="store_true", help="TED-Nummern speichern, Dateien laden und importieren")
    p_ta.add_argument("--grenze", type=int, help="nur so viele Kandidaten (Probe)")
    p_ta.add_argument("--daten", help="Datenverzeichnis; sonst AUSSCHREIBUNGEN_DATEN")
    p_ta.add_argument("--url", help="Datenbank-URL; sonst Umgebungsvariable AUSSCHREIBUNGEN_DB_URL")
    p_ta.set_defaults(func=_cmd_ted_abgleich)

    p_gruppen = sub.add_parser("gruppen", help="Dubletten-Gruppen und Verfahren (Vorinformation → Ausschreibung → Vergabe) für den ganzen Bestand neu aufbauen (Server)")
    p_gruppen.add_argument("aktion", choices=("neu",))
    p_gruppen.add_argument("--probe", action="store_true", help="nur zählen, nichts speichern")
    p_gruppen.add_argument("--url", help="Datenbank-URL; sonst Umgebungsvariable AUSSCHREIBUNGEN_DB_URL")
    p_gruppen.set_defaults(func=_cmd_gruppen)

    p_unt = sub.add_parser("unterlagen", help="Vergabeunterlagen offener Ausschreibungen laden und auf dem Server ablegen")
    p_unt.add_argument("aktion", choices=("lauf", "stand", "auftraege", "eintragen"))
    p_unt.add_argument("--url", help="Datenbank-URL (auftraege, eintragen)")
    p_unt.add_argument("--ziel", help="wie bei sync")
    p_unt.add_argument("--daten", type=Path)
    p_unt.add_argument("--verzeichnis", type=Path, default=KONFIG_VERZEICHNIS)
    p_unt.add_argument("--minuten", type=int, default=480, help="Zeitfenster für das Laden (Standard 480)")
    p_unt.add_argument("--limit", type=int, help="höchstens so viele Verfahren je Familie (Probe)")
    p_unt.add_argument("--nur-laden", action="store_true")
    p_unt.add_argument("--nur-uebergabe", action="store_true")
    p_unt.set_defaults(func=_cmd_unterlagen)

    p_dab = sub.add_parser("dab-links", help="Vergabenummern mit einfachem DAB-Link und nur Kurztext: liste (Server, nur lesend), holen (Notebook, für den nächsten Lauf von dab-kommunal)")
    p_dab.add_argument("aktion", choices=("liste", "holen"))
    p_dab.add_argument("--url", help="Datenbank-URL (liste); sonst Umgebungsvariable AUSSCHREIBUNGEN_DB_URL")
    p_dab.add_argument("--ziel", help="wie bei sync (holen)")
    p_dab.add_argument("--daten", type=Path, help="Datenverzeichnis; sonst AUSSCHREIBUNGEN_DATEN oder ~/daten")
    p_dab.set_defaults(func=_cmd_dab_links)

    p_db = sub.add_parser("db", help="Datenbank migrieren oder Stand prüfen (SQLite oder PostgreSQL)")
    p_db.add_argument("aktion", choices=("upgrade", "status"))
    p_db.add_argument("--url", help="Datenbank-URL; sonst Umgebungsvariable AUSSCHREIBUNGEN_DB_URL")
    p_db.add_argument("--ziel", default="head", help="Alembic-Revision, Standard head")
    p_db.set_defaults(func=_cmd_db)

    p_server = sub.add_parser("server", help="srv-main wecken, Zustand anzeigen oder abschalten (SSH)")
    p_server.add_argument("aktion", choices=("wake", "status", "shutdown"))
    p_server.add_argument("--force", action="store_true", help="shutdown auch bei gesetzter Sperrdatei")
    p_server.set_defaults(func=_cmd_server)

    return parser


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
