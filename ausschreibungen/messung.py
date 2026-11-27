"""Betriebsmesswerte für den Machbarkeitsbericht (Phase 12, GOAL.md Abschnitt 12): Last, Volumen,
Datenbankgröße, Laufzeit. Gemessen wird nebenbei in den vorhandenen Läufen; die Werte stehen in
``details`` des jeweiligen Laufprotokolls (Notebook: Status-SQLite, übergeben mit ``laeufe.jsonl``;
Server: ``laufprotokoll``).

* ``Lastmesser``: CPU- und RAM-Last während eines Laufs aus ``/proc/stat`` und ``/proc/meminfo``
  (Probe alle ``takt`` Sekunden in einem Hintergrund-Thread). Im app-Container zeigen beide Dateien
  die Werte des Server-Hosts, auf dem Notebook die der WSL-VM (``.wslconfig``: 2 Kerne, 3 GB).
  Ohne ``/proc`` (Windows) liefert er ``None``.
* ``volumen``: Bytes und Dateien unter einem Verzeichnis.
* ``datenbank_bytes``: Größe der Datenbank (PostgreSQL ``pg_database_size``, SQLite Seiten).
* ``systemstand``: Startzeit des Rechners (``btime``), Laufzeit, Boot-ID und Lastmittel.
"""

from __future__ import annotations

import os
import threading
import time
from datetime import datetime, timezone
from pathlib import Path

from sqlalchemy import text
from sqlalchemy.orm import Session

PROC = Path("/proc")


def _cpu_zeiten(proc: Path) -> tuple[int, int] | None:
    """(beschäftigt, gesamt) in Jiffies aus der ``cpu``-Zeile von /proc/stat."""
    try:
        zeile = (proc / "stat").read_text().splitlines()[0].split()
    except (OSError, IndexError):
        return None
    werte = [int(x) for x in zeile[1:]]
    leerlauf = werte[3] + (werte[4] if len(werte) > 4 else 0)  # idle + iowait
    return sum(werte) - leerlauf, sum(werte)


def _speicher_mb(proc: Path) -> tuple[float, float] | None:
    """(belegt, gesamt) in MB aus /proc/meminfo (belegt = MemTotal - MemAvailable)."""
    try:
        felder = dict(z.split(":", 1) for z in (proc / "meminfo").read_text().splitlines() if ":" in z)
        gesamt = int(felder["MemTotal"].split()[0]) / 1024
        frei = int(felder["MemAvailable"].split()[0]) / 1024
    except (OSError, KeyError, ValueError):
        return None
    return gesamt - frei, gesamt


class Lastmesser:
    """Kontextmanager: misst CPU- und RAM-Last, solange der Block läuft.

    ``ergebnis()`` → ``{"cpu_mittel_prozent", "cpu_max_prozent", "ram_max_mb", "ram_gesamt_mb",
    "kerne", "proben", "dauer_s"}`` oder ``None`` ohne /proc."""

    def __init__(self, takt: float = 5.0, proc: Path = PROC) -> None:
        self.takt = takt
        self.proc = proc
        self._stopp = threading.Event()
        self._faden: threading.Thread | None = None
        self._cpu: list[float] = []
        self._ram: list[float] = []
        self._ram_gesamt: float | None = None
        self._start = 0.0
        self._dauer = 0.0
        self._letzte: tuple[int, int] | None = None
        self._beginn_cpu: tuple[int, int] | None = None

    def _probe(self) -> None:
        jetzt = _cpu_zeiten(self.proc)
        if jetzt and self._letzte and jetzt[1] > self._letzte[1]:
            self._cpu.append(100 * (jetzt[0] - self._letzte[0]) / (jetzt[1] - self._letzte[1]))
        if jetzt:
            self._letzte = jetzt
        speicher = _speicher_mb(self.proc)
        if speicher:
            self._ram.append(speicher[0])
            self._ram_gesamt = speicher[1]

    def _schleife(self) -> None:
        while not self._stopp.wait(self.takt):
            self._probe()

    def __enter__(self) -> "Lastmesser":
        self._start = time.monotonic()
        self._letzte = self._beginn_cpu = _cpu_zeiten(self.proc)
        speicher = _speicher_mb(self.proc)
        if speicher:
            self._ram.append(speicher[0])
            self._ram_gesamt = speicher[1]
        if self._letzte is not None:
            self._faden = threading.Thread(target=self._schleife, name="lastmesser", daemon=True)
            self._faden.start()
        return self

    def __exit__(self, *_: object) -> None:
        if self._stopp.is_set():
            return  # schon beendet (wiederholter Aufruf in einem finally)
        self._stopp.set()
        if self._faden is not None:
            self._faden.join(timeout=self.takt + 1)
        self._probe()
        self._dauer = time.monotonic() - self._start

    def ergebnis(self) -> dict | None:
        if self._beginn_cpu is None and not self._ram:
            return None
        ende = _cpu_zeiten(self.proc)
        mittel = None
        if self._beginn_cpu and ende and ende[1] > self._beginn_cpu[1]:
            mittel = 100 * (ende[0] - self._beginn_cpu[0]) / (ende[1] - self._beginn_cpu[1])
        return {
            "cpu_mittel_prozent": round(mittel, 1) if mittel is not None else None,
            "cpu_max_prozent": round(max(self._cpu), 1) if self._cpu else None,
            "ram_max_mb": round(max(self._ram)) if self._ram else None,
            "ram_gesamt_mb": round(self._ram_gesamt) if self._ram_gesamt else None,
            "kerne": os.cpu_count(),
            "proben": len(self._cpu),
            "dauer_s": round(self._dauer, 1),
        }


def volumen(pfad: Path) -> dict:
    """``{"bytes", "dateien"}`` aller Dateien unter ``pfad`` (ohne Symlinks); fehlt er, 0."""
    groesse = anzahl = 0
    stapel = [Path(pfad)]
    while stapel:
        ordner = stapel.pop()
        try:
            eintraege = list(os.scandir(ordner))
        except OSError:
            continue
        for e in eintraege:
            try:
                if e.is_dir(follow_symlinks=False):
                    stapel.append(Path(e.path))
                elif e.is_file(follow_symlinks=False):
                    groesse += e.stat(follow_symlinks=False).st_size
                    anzahl += 1
            except OSError:
                continue
    return {"bytes": groesse, "dateien": anzahl}


def datenbank_bytes(sitzung: Session) -> int | None:
    dialekt = sitzung.get_bind().dialect.name
    if dialekt == "postgresql":
        return int(sitzung.scalar(text("SELECT pg_database_size(current_database())")))
    if dialekt == "sqlite":
        seiten = sitzung.scalar(text("PRAGMA page_count"))
        groesse = sitzung.scalar(text("PRAGMA page_size"))
        return int(seiten * groesse) if seiten is not None and groesse is not None else None
    return None


def systemstand(proc: Path = PROC) -> dict | None:
    """Startzeit (ISO, UTC), Laufzeit in Sekunden, Boot-ID und Lastmittel (1/5/15 min)."""
    try:
        btime = next(int(z.split()[1]) for z in (proc / "stat").read_text().splitlines() if z.startswith("btime "))
        laufzeit = float((proc / "uptime").read_text().split()[0])
        last = [float(x) for x in (proc / "loadavg").read_text().split()[:3]]
    except (OSError, StopIteration, ValueError, IndexError):
        return None
    try:
        boot_id = (proc / "sys" / "kernel" / "random" / "boot_id").read_text().strip()
    except OSError:
        boot_id = None
    return {
        "gestartet": datetime.fromtimestamp(btime, timezone.utc).isoformat(),
        "laufzeit_s": round(laufzeit),
        "boot_id": boot_id,
        "lastmittel": last,
    }
