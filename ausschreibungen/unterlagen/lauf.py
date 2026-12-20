"""Lauf auf dem Notebook: Aufträge laden, Stand führen, an den Server übergeben (siehe Paketbeschreibung)."""

from __future__ import annotations

import hashlib
import json
import re
import shlex
import shutil
import sqlite3
import threading
import time
from collections import Counter
from collections.abc import Callable, Iterable
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urlsplit

from ausschreibungen import server, sync
from ausschreibungen.config import PlattformKonfiguration
from ausschreibungen.crawler.http import Abrufer
from ausschreibungen.unterlagen import abruf
from ausschreibungen.unterlagen.auftraege import FAMILIEN, Auftrag

PLATZ_SERVER_HALT = 70  # Prozent; darüber wird nichts mehr übertragen
PLATZ_NOTEBOOK_HALT = 80
MENGE_JE_LAUF = 60_000_000_000
NEU_VOR_FRIST = timedelta(days=3)  # zweiter Abruf kurz vor Fristende (geänderte Unterlagen)
MINDESTALTER = timedelta(days=2)
VERSUCHE = 4
SPERREN_BIS_ABBRUCH = 3  # so viele Sperrantworten in Folge beenden die Kette
# kein Abruf, weil keine freigegebene Plattform zum Host passt; vermerkt nur für die Anzeige, der nächste Lauf versucht es wieder
OHNE_PLATTFORM = "ohne_plattform"
STAND_DATEI = "_stand.jsonl"  # auf dem Server unter unterlagen/, liest ``eintragen.stand_eintragen``
Melden = Callable[[str], None]


class Stand:
    """``state/unterlagen.sqlite``: je Auftrag der letzte Abruf, je Version die Dateien bis zur Übergabe."""

    def __init__(self, pfad: Path) -> None:
        pfad.parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(pfad, check_same_thread=False, timeout=60)
        self.sperre = threading.Lock()
        with self.db:
            self.db.execute("create table if not exists auftrag (familie text, schluessel text, quelle text, quell_id text, zustand text, hinweis text,"
                            " signatur text, version integer not null default 0, versuche integer not null default 0, abgerufen_am text, frist text,"
                            " primary key (familie, schluessel))")
            self.db.execute("create table if not exists ablage (pfad text primary key, familie text, schluessel text, version integer, zeile text not null, uebergeben_am text)")

    def lesen(self, a: Auftrag) -> dict | None:
        with self.sperre:
            zeiger = self.db.execute("select zustand, signatur, version, versuche, abgerufen_am from auftrag where familie=? and schluessel=?", (a.familie, a.schluessel))
            zeile = zeiger.fetchone()
        return dict(zip(("zustand", "signatur", "version", "versuche", "abgerufen_am"), zeile)) if zeile else None

    def schreiben(self, a: Auftrag, zustand: str, hinweis: str, signatur: str, version: int, versuche: int, jetzt: datetime, ablage: dict | None = None) -> None:
        with self.sperre, self.db:
            self.db.execute("insert or replace into auftrag values (?,?,?,?,?,?,?,?,?,?,?)",
                            (a.familie, a.schluessel, a.quelle, a.quell_id, zustand, hinweis, signatur, version, versuche, jetzt.isoformat(), a.frist))
            if ablage:
                self.db.execute("insert or replace into ablage values (?,?,?,?,?,null)", (ablage["ordner"], a.familie, a.schluessel, version, json.dumps(ablage, ensure_ascii=False)))

    def offen(self) -> list[dict]:
        with self.sperre:
            return [json.loads(z) for (z,) in self.db.execute("select zeile from ablage where uebergeben_am is null order by pfad")]

    def bestaetigen(self, ordner: Iterable[str], jetzt: datetime) -> None:
        with self.sperre, self.db:
            self.db.executemany("update ablage set uebergeben_am=? where pfad=?", [(jetzt.isoformat(), o) for o in ordner])

    def alle(self) -> list[dict]:
        """Alle Aufträge mit letztem Versuch, für die Anzeige des Abholstands auf dem Server (9.12.2026)."""
        spalten = ("familie", "schluessel", "quelle", "quell_id", "zustand", "hinweis", "abgerufen_am", "versuche", "version")
        with self.sperre:
            return [dict(zip(spalten, z)) for z in self.db.execute(f"select {', '.join(spalten)} from auftrag order by familie, schluessel")]

    def zaehlen(self) -> Counter:
        with self.sperre:
            return Counter({(f, z): n for f, z, n in self.db.execute("select familie, zustand, count(*) from auftrag group by 1, 2")})


def faellig(a: Auftrag, stand: dict | None, jetzt: datetime) -> bool:
    if stand is None or stand["zustand"] == OHNE_PLATTFORM:
        return True
    alter = jetzt - datetime.fromisoformat(stand["abgerufen_am"])
    if stand["zustand"] in ("fehler", "gesperrt") and stand["versuche"] < VERSUCHE:
        return alter > timedelta(hours=12)
    if stand["zustand"] in ("geladen", "keine"):
        return datetime.fromisoformat(a.frist) - jetzt < NEU_VOR_FRIST and alter > MINDESTALTER
    return False


def ordnername(a: Auftrag, version: int) -> str:
    rein = re.sub(r"[^A-Za-z0-9-]+", "_", a.schluessel)[:60]
    kurz = hashlib.sha256(f"{a.familie}/{a.schluessel}".encode()).hexdigest()[:8]
    return f"{a.familie}/{kurz[:2]}/{rein}_{kurz}/v{version}"


# Plattformen, die nur für die Vergabeunterlagen abgefragt werden (kein Crawler, keine Konfigurationsdatei im Inventar).
# Befund und Freigabe stehen hier wie sonst in config/<kennung>.yaml.
NUR_UNTERLAGEN = {
    # subreport ELViS (4.12.2026): robots.txt von subreport-elvis.de „Disallow: /“, subreport.de ohne robots.txt;
    # die Seite bietet ausdrücklich „Download ohne vorherige Anmeldung“ an. Testphasen-Freigabe (Nutzer 21.11.2026:
    # alle Plattformen im Test, robots vermerkt), Mindestabstand 5 s.
    "subreport-elvis": PlattformKonfiguration(
        kennung="subreport-elvis", name="subreport ELViS (nur Vergabeunterlagen)", basis_url="https://www.subreport.de/", zugangsart="js",
        produktfamilie="subreport ELViS", rate_limit_sekunden=5.0, prioritaet=2, status="aktiv", befund_nutzung="unbekannt",
        befund_robots="verbot", befund_datum=date(2026, 12, 4), befund_quelle="https://www.subreport-elvis.de/robots.txt",
        freigabe="testphase", weitere_hosts=["subreport-elvis.de"]),
    # Vergabeplattform sachsen-vergabe.de (NetServer, 07.12.2026): keine robots.txt (HTTP 404), Unterlagen über den offenen
    # Download der Verfahrensseite; 76 laufende Verfahren aus doe und service.bund verweisen dorthin. Testphasen-Freigabe, 5 s.
    "sachsen-vergabe": PlattformKonfiguration(
        kennung="sachsen-vergabe", name="Vergabeplattform sachsen-vergabe.de (nur Vergabeunterlagen)", basis_url="https://www.sachsen-vergabe.de/NetServer/",
        zugangsart="html", produktfamilie="NetServer (Administration Intelligence)", rate_limit_sekunden=5.0, prioritaet=2, status="aktiv",
        befund_nutzung="unbekannt", befund_robots="keine", befund_datum=date(2026, 12, 7), befund_quelle="https://www.sachsen-vergabe.de/robots.txt",
        freigabe="testphase"),
}


def konfiguration_fuer(a: Auftrag, plattformen: dict[str, PlattformKonfiguration]) -> PlattformKonfiguration | None:
    """Plattform mit Freigabe zum Host der Adresse; ohne Konfiguration wird nichts abgerufen (Invariante 5)."""
    host = (urlsplit(a.url).hostname or "").removeprefix("www.")
    alle = [*plattformen.values(), *(p for k, p in NUR_UNTERLAGEN.items() if k not in plattformen)]
    passend = [p for p in alle if host in p.hosts and p.freigabe != "keine" and p.befund_datum is not None and p.status in ("welle", "aktiv")]
    # mehrere Plattformen auf einem Host: die vorsichtigste (größter Abstand) gilt
    return max(passend, key=lambda p: (p.rate_limit_sekunden, p.kennung == a.quelle), default=None)


def laden(auftraege: list[Auftrag], stand: Stand, wurzel: Path, plattformen: dict[str, PlattformKonfiguration], *, ende: float, menge: int = MENGE_JE_LAUF,
          limit: int | None = None, abrufer_fuer: Callable[[PlattformKonfiguration], Abrufer] = Abrufer, uhr: Callable[[], float] = time.time,
          jetzt: Callable[[], datetime] = lambda: datetime.now(timezone.utc), melden: Melden = print) -> Counter:
    ergebnis: Counter = Counter()
    sperre = threading.Lock()
    # Mindestabstand je Host gilt über alle Plattformen und Ketten: Verweisseiten führen auf Hosts anderer Familien
    letzte: dict[str, float] = {}
    eigene = {(a.familie, a.schluessel) for a in auftraege}

    def doppelt(ziel: Auftrag) -> bool:
        """Ziel eines Verweises: wird es selbst geführt oder ist schon geladen, lädt es nicht der Verweis noch einmal."""
        if (ziel.familie, ziel.schluessel) in eigene:
            return True
        alt = stand.lesen(ziel)
        return bool(alt and alt["version"])

    def kette(familie: str) -> None:
        abrufer: dict[str, Abrufer] = {}
        gesperrt, n = Counter(), 0
        try:
            for a in auftraege:
                if a.familie != familie:
                    continue
                p = konfiguration_fuer(a, plattformen)
                if p is None:
                    with sperre:
                        ergebnis["ohne Plattform"] += 1
                    alt = stand.lesen(a)
                    if alt is None or alt["zustand"] == OHNE_PLATTFORM:
                        host = (urlsplit(a.url).hostname or "?").removeprefix("www.")
                        stand.schreiben(a, OHNE_PLATTFORM, f"keine freigegebene Plattform für {host}", "", 0, 0, jetzt())
                    continue
                alt = stand.lesen(a)
                if not faellig(a, alt, jetzt()) or gesperrt[p.kennung] >= SPERREN_BIS_ABBRUCH:
                    continue
                if uhr() > ende or ergebnis["bytes"] > menge or (limit is not None and n >= limit):
                    break
                belegung = shutil.disk_usage(wurzel)
                if 100 * belegung.used / belegung.total >= PLATZ_NOTEBOOK_HALT:
                    melden(f"{familie}: Notebook über {PLATZ_NOTEBOOK_HALT} % belegt, Halt")
                    break
                if p.kennung not in abrufer:
                    abrufer[p.kennung] = abrufer_fuer(p)
                    abrufer[p.kennung]._letzter_abruf = letzte
                n += 1
                version = (alt["version"] if alt else 0) + 1
                ordner = ordnername(a, version)
                if (wurzel / ordner).exists():
                    shutil.rmtree(wurzel / ordner)  # Rest eines abgebrochenen Laufs
                r = abruf.abrufen(abrufer[p.kennung], a, wurzel / ordner, doppelt=doppelt)
                if r.zustand == "budget":
                    # Tagesbudget des Hosts verbraucht (19.12.2026): Stand unverändert, sonst gälte der Auftrag nach VERSUCHE
                    # Nächten als aufgegeben; der nächste Lauf versucht es wieder
                    with sperre:
                        ergebnis["budget"] += 1
                    melden(f"{familie} {a.schluessel} {p.kennung}: bleibt offen ({'Host verlangt Pause' if 'Retry-After' in r.hinweis else 'Tagesbudget verbraucht'})")
                    continue
                gesperrt[p.kennung] = gesperrt[p.kennung] + 1 if r.zustand == "gesperrt" else 0
                zustand, ablage, versuche = r.zustand, None, (alt["versuche"] if alt else 0)
                if r.zustand == "geladen" and alt and alt["signatur"] == r.signatur:
                    shutil.rmtree(wurzel / ordner)
                    version -= 1
                    zustand_zaehlung = "unverändert"
                elif r.zustand == "geladen":
                    ablage = {"familie": a.familie, "schluessel": a.schluessel, "quelle": a.quelle, "quell_id": a.quell_id, "version": version, "zustand": "geladen",
                              "abgerufen_am": jetzt().isoformat(), "ordner": ordner, "dateien": [vars(d) for d in r.dateien], "bytes": sum(d.bytes for d in r.dateien), "url": a.url}
                    zustand_zaehlung = "geladen"
                else:
                    version -= 1
                    zustand_zaehlung = r.zustand
                    if alt and alt["version"]:
                        zustand = "geladen"  # schon Geladenes bleibt gültig, wenn der zweite Abruf nichts bringt
                versuche = versuche + 1 if r.zustand in ("fehler", "gesperrt") else 0
                stand.schreiben(a, zustand, r.hinweis, r.signatur or (alt["signatur"] if alt else ""), version, versuche, jetzt(), ablage)
                with sperre:
                    ergebnis[zustand_zaehlung] += 1
                    ergebnis["bytes"] += ablage["bytes"] if ablage else 0
                melden(f"{familie} {a.schluessel} {p.kennung}: {zustand_zaehlung}{' ' + str(ablage['bytes'] // 1000) + ' kB' if ablage else ''} {r.hinweis}")
        except Exception as fehler:  # noqa: BLE001 - eine Kette hält die anderen nicht auf
            melden(f"{familie}: Kette abgebrochen: {type(fehler).__name__}: {fehler}")
            with sperre:
                ergebnis["Kettenfehler"] += 1
        finally:
            for offen in abrufer.values():
                offen.close()

    ketten = [threading.Thread(target=kette, args=(f,), name=f) for f in FAMILIEN]
    for t in ketten:
        t.start()
    for t in ketten:
        t.join()
    return ergebnis


def auftraege_holen(ziel: sync.Ziel, starten: sync.Starter = sync._starten) -> list[Auftrag]:
    antwort = starten(ziel.fernbefehl(f"docker compose -f {server.COMPOSE_DATEI} exec -T app ausschreibungen unterlagen auftraege </dev/null"))
    if antwort.returncode != 0:
        raise sync.SyncFehler(f"Aufträge nicht lesbar (rc={antwort.returncode}): {(antwort.stderr or '')[:300]}")
    return [Auftrag(**json.loads(z)) for z in antwort.stdout.splitlines() if z.startswith("{")]


def uebergeben(stand: Stand, wurzel: Path, ziel: sync.Ziel, *, starten: sync.Starter = sync._starten, eintragen: bool = True, melden: Melden = print) -> int:
    """Überträgt Offenes, prüft die Hashes, trägt ein und löscht lokal nur Bestätigtes. Rückgabe: bestätigte Verfahren.
    Dazu jedes Mal den ganzen Stand (``_stand.jsonl``) für die Anzeige des Abholstands, auch wenn nichts Neues geladen ist."""
    offen = [z for z in stand.offen() if (wurzel / z["ordner"]).is_dir()]
    alle = stand.alle()
    if not offen and not alle:
        melden("nichts zu übergeben")
        return 0
    ablage = f"{ziel.wurzel}/unterlagen"
    vorher = starten(ziel.fernbefehl(sync._vorbereitung_skript(ziel) + f"mkdir -p {shlex.quote(ablage)}/_listen || exit 3\n"))
    if vorher.returncode != 0:
        raise sync.SyncFehler(f"{ziel} nicht bereit (rc={vorher.returncode}): {(vorher.stderr or '')[:300]}")
    sperre_von_uns = "SPERRE=gesetzt" in vorher.stdout
    try:
        platz = re.search(r"PLATZ=(\d+)", vorher.stdout)
        if offen and (platz is None or int(platz.group(1)) >= PLATZ_SERVER_HALT):
            raise sync.SyncFehler(f"Serverplatte {platz.group(1) if platz else '?'} % belegt (Grenze {PLATZ_SERVER_HALT} %), nichts übertragen")
        stand_datei = shlex.quote(f"{ablage}/{STAND_DATEI}")
        antwort = starten(ziel.fernbefehl(f"cat > {stand_datei}.neu && mv {stand_datei}.neu {stand_datei}"),
                          "".join(json.dumps(z, ensure_ascii=False) + "\n" for z in alle))
        if antwort.returncode != 0:
            raise sync.SyncFehler(f"Stand nicht geschrieben (rc={antwort.returncode})")
        if not offen:
            melden(f"nichts zu übergeben, Stand von {len(alle)} Verfahren übertragen")
        name = f"{datetime.now(timezone.utc):%Y%m%dT%H%M%S}.jsonl"
        bestaetigt: list[dict] = []
        for i in range(0, len(offen), 200):
            block = offen[i : i + 200]
            liste = "".join(f"{z['ordner']}/{d['name']}\n" for z in block for d in z["dateien"])
            rsync = starten(["rsync", "-a", "--files-from=-", f"{wurzel}/", ziel.rsync_ziel(ablage)], liste)
            if rsync.returncode != 0:
                raise sync.SyncFehler(f"rsync rc={rsync.returncode}: {(rsync.stderr or '')[:300]}")
            pruefung = starten(ziel.fernbefehl(f"cd {shlex.quote(ablage)} && sha256sum -c -"), "".join(f"{d['sha256']}  {z['ordner']}/{d['name']}\n" for z in block for d in z["dateien"]))
            gut = {x[: -len(": OK")] for x in (pruefung.stdout or "").splitlines() if x.endswith(": OK")}
            fertig = [z for z in block if all(f"{z['ordner']}/{d['name']}" in gut for d in z["dateien"])]
            # erst die Liste auf dem Server, dann eintragen, dann lokal löschen
            schreiben = starten(ziel.fernbefehl(f"cat >> {shlex.quote(ablage)}/_listen/{name}"), "".join(json.dumps(z, ensure_ascii=False) + "\n" for z in fertig))
            if schreiben.returncode != 0:
                raise sync.SyncFehler(f"Liste nicht geschrieben (rc={schreiben.returncode})")
            stand.bestaetigen([z["ordner"] for z in fertig], datetime.now(timezone.utc))
            bestaetigt += fertig
            for z in fertig:
                shutil.rmtree(wurzel / z["ordner"])
            melden(f"übergeben {len(bestaetigt)} von {len(offen)}")
        if eintragen and not ziel.lokal:
            antwort = starten(ziel.fernbefehl(f"docker compose -f {server.COMPOSE_DATEI} exec -T app ausschreibungen unterlagen eintragen </dev/null"))
            melden((antwort.stdout or "").strip() or (antwort.stderr or "").strip()[:300])
            if antwort.returncode != 0:
                raise sync.SyncFehler(f"Eintragen auf dem Server Exit {antwort.returncode}")
        return len(bestaetigt)
    finally:
        if sperre_von_uns:
            starten(ziel.fernbefehl(f"rm -f {shlex.quote(ziel.sperrdatei)}"))
