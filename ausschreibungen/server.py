"""Steuerung des Servers srv-main aus WSL: wecken, Zustand anzeigen, abschalten (Phase 4).

Ziel (Benutzer@Host) kommt aus ``AUSSCHREIBUNGEN_SERVER``, Standard ``andreas@192.168.2.100``
(docs/server.md; kein Geheimnis, der Zugang läuft über den SSH-Schlüssel des WSL-Benutzers).
Geweckt wird ausschließlich über ``~/.local/bin/wake-srv --wait`` (Invariante 9; ``wakeonlan``
bleibt im WSL-NAT hängen). Alle Funktionen nehmen den Prozessstarter als Parameter, damit die
Tests offline bleiben.
"""

from __future__ import annotations

import os
import subprocess
import sys
from collections.abc import Callable, Sequence
from pathlib import Path

STANDARD_ZIEL = "andreas@192.168.2.100"
UMGEBUNGSVARIABLE = "AUSSCHREIBUNGEN_SERVER"
WAKE_SKRIPT = Path.home() / ".local" / "bin" / "wake-srv"
SERVER_WURZEL = "/srv/ausschreibungen"
SPERRDATEI = f"{SERVER_WURZEL}/.keep-awake"
COMPOSE_DATEI = f"{SERVER_WURZEL}/app/deploy/docker-compose.yml"
VERBINDUNGS_ZEITLIMIT = 10

Starter = Callable[[Sequence[str]], subprocess.CompletedProcess]

# Läuft auf dem Server in dessen Login-Shell (bash). Nur lesende Befehle.
STATUS_SKRIPT = f"""set -u
echo "Host: $(hostname)   Uptime: $(uptime -p)   Zeit: $(date '+%Y-%m-%d %H:%M:%S %Z')"
echo "Last: $(cut -d' ' -f1-3 /proc/loadavg)   RAM verfügbar: $(free -h | awk '/Mem:/ {{print $7}}')"
if [ -e {SPERRDATEI} ]; then
  echo "Sperrdatei: gesetzt seit $(stat -c %y {SPERRDATEI} | cut -d. -f1) ({SPERRDATEI})"
else
  echo "Sperrdatei: nicht gesetzt, Selbstabschaltung nach 30 Minuten Inaktivität aktiv"
fi
echo "Platte {SERVER_WURZEL}: $(df -h {SERVER_WURZEL} | awk 'NR==2 {{print $3" belegt, "$4" frei ("$5")"}}')"
echo "Platte /: $(df -h / | awk 'NR==2 {{print $3" belegt, "$4" frei ("$5")"}}')"
if [ -f {SERVER_WURZEL}/app/deploy/AUSGEROLLT ]; then echo "Ausgerollt: $(cat {SERVER_WURZEL}/app/deploy/AUSGEROLLT)"; fi
if [ -f {COMPOSE_DATEI} ]; then
  echo "Compose-Dienste:"
  docker compose -f {COMPOSE_DATEI} ps --format 'table {{{{.Service}}}}\\t{{{{.Status}}}}\\t{{{{.Ports}}}}' 2>&1 | sed 's/^/  /'
else
  echo "Compose: noch nicht ausgerollt (deploy/deploy.sh)"
fi
"""


def ziel() -> str:
    return os.environ.get(UMGEBUNGSVARIABLE, STANDARD_ZIEL)


def ssh_befehl(fernbefehl: str, ziel_: str | None = None) -> list[str]:
    """ssh ohne Passwortabfrage; bricht nach VERBINDUNGS_ZEITLIMIT Sekunden ab, wenn der Server aus ist."""
    return [
        "ssh",
        "-o",
        "BatchMode=yes",
        "-o",
        f"ConnectTimeout={VERBINDUNGS_ZEITLIMIT}",
        ziel_ or ziel(),
        fernbefehl,
    ]


def wecken_befehl() -> list[str]:
    return [str(WAKE_SKRIPT), "--wait"]


def _starten(befehl: Sequence[str]) -> subprocess.CompletedProcess:
    return subprocess.run(list(befehl), check=False)


def wecken(starten: Starter = _starten) -> int:
    """Magic Packet senden und bis zu 8 Minuten auf SSH warten (wake-srv --wait)."""
    if not WAKE_SKRIPT.exists():
        print(f"{WAKE_SKRIPT} fehlt; Einrichtung siehe docs/server.md", file=sys.stderr)
        return 2
    return starten(wecken_befehl()).returncode


def zustand(starten: Starter = _starten) -> int:
    """Uptime, Sperrdatei, Plattenbelegung, Compose-Dienste. Exit 255, wenn der Server nicht antwortet."""
    ergebnis = starten(ssh_befehl(STATUS_SKRIPT))
    if ergebnis.returncode == 255:
        print(f"{ziel()} antwortet nicht (aus oder noch beim Starten; 'ausschreibungen server wake')", file=sys.stderr)
    return ergebnis.returncode


def sperrdatei_gesetzt(starten: Starter = _starten) -> bool:
    return starten(ssh_befehl(f"test -e {SPERRDATEI}")).returncode == 0


def abschalten(starten: Starter = _starten, erzwingen: bool = False) -> int:
    """Geordnet herunterfahren. Verweigert, solange die Sperrdatei gesetzt ist (eine andere Aufgabe
    hält den Server wach), außer mit erzwingen=True."""
    if not erzwingen and sperrdatei_gesetzt(starten):
        print(
            f"Sperrdatei {SPERRDATEI} ist gesetzt; nicht abgeschaltet. Mit --force trotzdem abschalten.",
            file=sys.stderr,
        )
        return 1
    ergebnis = starten(ssh_befehl("sudo -n systemctl poweroff"))
    # Die SSH-Verbindung bricht beim Herunterfahren oft mit 255 ab; das ist dann kein Fehler.
    if ergebnis.returncode in (0, 255):
        print(f"{ziel()} fährt herunter")
        return 0
    return ergebnis.returncode
