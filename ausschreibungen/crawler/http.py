"""HTTP-Abruf mit Schonung (GOALS/GOAL.md Abschnitt 4): identifizierender User-Agent,
Mindestabstand je Host, Backoff bei 429/5xx, robots.txt-Prüfung.

Der Mindestabstand kommt aus der Plattform-Konfiguration (``rate_limit_sekunden``, bei Freigabe
``testphase`` mindestens 5 s). robots.txt wird beachtet, außer ``konfiguration.robots_beachten``
ist False (Testphase mit robots-Befund, Entscheidung 8.11.2026). Logins, Captchas und
Bot-Sperren werden nie umgangen: Antworten mit Challenge-Kennzeichen führen zu einem Fehler.

Für Tests kann ein ``httpx.MockTransport`` und eine Schlaffunktion ohne Wartezeit übergeben werden.
"""

from __future__ import annotations

import os
import time
import urllib.robotparser
from collections.abc import Callable
from urllib.parse import urlsplit

import httpx

from ausschreibungen import __version__
from ausschreibungen.config import PlattformKonfiguration

STANDARD_USER_AGENT = f"ausschreibungen-crawler/{__version__} (Testphase; nicht-kommerziell; Heimnetz)"
UMGEBUNGSVARIABLE_KONTAKT = "AUSSCHREIBUNGEN_KONTAKT"
WIEDERHOLUNGEN = 3
BACKOFF_SEKUNDEN = (2.0, 5.0, 15.0)


def user_agent() -> str:
    """User-Agent mit optionalem Kontakt aus der Umgebung (nie fest im Code, Invariante 10)."""
    kontakt = os.environ.get(UMGEBUNGSVARIABLE_KONTAKT)
    return f"{STANDARD_USER_AGENT[:-1]}; {kontakt})" if kontakt else STANDARD_USER_AGENT


class BotSperre(RuntimeError):
    """Die Plattform verlangt eine Challenge (Captcha, WAF); wird nicht umgangen."""


class RobotsVerbot(RuntimeError):
    """robots.txt untersagt den Pfad und die Freigabe erlaubt kein Übergehen."""


class AbrufFehler(RuntimeError):
    """Nach allen Wiederholungen keine brauchbare Antwort."""


class Abrufer:
    def __init__(
        self,
        konfiguration: PlattformKonfiguration,
        transport: httpx.BaseTransport | None = None,
        schlafen: Callable[[float], None] = time.sleep,
        uhr: Callable[[], float] = time.monotonic,
        zeitlimit: float = 60.0,
    ) -> None:
        self.konfiguration = konfiguration
        self.mindestabstand = konfiguration.rate_limit_sekunden
        self.schlafen = schlafen
        self.uhr = uhr
        self._letzter_abruf: dict[str, float] = {}
        self._robots: dict[str, urllib.robotparser.RobotFileParser | None] = {}
        self._unerreichbar: dict[str, str] = {}  # Host → Verbindungsfehler (keine weiteren Versuche in diesem Abrufer)
        self.anfragen = 0
        self.client = httpx.Client(
            headers={"User-Agent": user_agent(), "Accept-Language": "de"},
            timeout=zeitlimit,
            follow_redirects=True,
            transport=transport,
            # robots.txt auch für jedes Ziel einer Weiterleitung (Befund 10.11.2026: /Center/notice/<ID>
            # von dtvp.de leitet auf den Satelliten s2.dtvp.de, dessen robots.txt alles sperrt)
            event_hooks={"request": [self._robots_je_anfrage]},
        )

    def _robots_je_anfrage(self, anfrage: httpx.Request) -> None:
        if anfrage.url.path == "/robots.txt":
            return
        url = str(anfrage.url)
        if not self._robots_erlaubt(url):
            raise RobotsVerbot(f"robots.txt von {anfrage.url.host} untersagt {anfrage.url.path} (Weiterleitungsziel)")

    def close(self) -> None:
        self.client.close()

    def __enter__(self) -> "Abrufer":
        return self

    def __exit__(self, *_: object) -> None:
        self.close()

    # --- Schonung ---

    def _warten(self, host: str) -> None:
        letzter = self._letzter_abruf.get(host)
        if letzter is not None:
            rest = self.mindestabstand - (self.uhr() - letzter)
            if rest > 0:
                self.schlafen(rest)
        self._letzter_abruf[host] = self.uhr()

    def _robots_erlaubt(self, url: str) -> bool:
        if not self.konfiguration.robots_beachten:
            return True
        teile = urlsplit(url)
        host = f"{teile.scheme}://{teile.netloc}"
        if host not in self._robots:
            parser = urllib.robotparser.RobotFileParser()
            # Platzhalter vor dem Abruf: leitet robots.txt weiter (Befund 12.11.2026: vergabe.rlp.de/robots.txt
            # → 301 /VMPCenter), prüft der Anfrage-Hook das Weiterleitungsziel; ohne Platzhalter holte er
            # robots.txt desselben Hosts erneut – Endlosschleife bis RecursionError, je Runde 5 s Wartezeit.
            self._robots[host] = None
            try:
                self._warten(teile.netloc)
                antwort = self.client.get(f"{host}/robots.txt")
                self.anfragen += 1
                if antwort.status_code == 200 and "text/plain" in antwort.headers.get("content-type", "text/plain"):
                    parser.parse(antwort.text.splitlines())
                    self._robots[host] = parser
                else:
                    self._robots[host] = None  # keine robots.txt: alles erlaubt
            except httpx.HTTPError:
                self._robots[host] = None
        parser = self._robots[host]
        return parser is None or parser.can_fetch(user_agent(), url)

    # --- Abruf ---

    def get(self, url: str, **kwargs) -> httpx.Response:
        return self._anfrage("GET", url, **kwargs)

    def post(self, url: str, **kwargs) -> httpx.Response:
        """POST mit denselben Regeln wie GET (robots.txt, Mindestabstand, Wiederholung bei
        Verbindungsabbruch, 429 und 5xx, Abbruch bei WAF-Challenge). Nur für Abrufe, die die
        Plattform selbst so stellt (z. B. Nachladen einer Trefferliste), nie zum Absenden von Formularen."""
        return self._anfrage("POST", url, **kwargs)

    def _anfrage(self, methode: str, url: str, **kwargs) -> httpx.Response:
        if not self._robots_erlaubt(url):
            raise RobotsVerbot(f"robots.txt von {urlsplit(url).netloc} untersagt {urlsplit(url).path}")
        host = urlsplit(url).netloc
        if host in self._unerreichbar:
            raise AbrufFehler(f"{url}: Host nicht erreichbar ({self._unerreichbar[host]}), kein weiterer Versuch")
        letzter_fehler: Exception | None = None
        nur_verbindungsfehler = True
        for versuch in range(WIEDERHOLUNGEN + 1):
            self._warten(host)
            try:
                antwort = self.client.request(methode, url, **kwargs)
                self.anfragen += 1
            except httpx.HTTPError as fehler:
                letzter_fehler = fehler
                antwort = None
                nur_verbindungsfehler &= isinstance(fehler, (httpx.ConnectError, httpx.ConnectTimeout))
            if antwort is not None:
                nur_verbindungsfehler = False
                if antwort.headers.get("x-amzn-waf-action") == "challenge" or antwort.status_code == 202 and not antwort.content:
                    raise BotSperre(f"{host}: WAF-Challenge (HTTP {antwort.status_code}), keine Umgehung")
                if antwort.status_code == 429 or antwort.status_code >= 500:
                    letzter_fehler = AbrufFehler(f"HTTP {antwort.status_code} für {url}")
                else:
                    return antwort
            if versuch < WIEDERHOLUNGEN:
                pause = BACKOFF_SEKUNDEN[min(versuch, len(BACKOFF_SEKUNDEN) - 1)]
                if antwort is not None and antwort.headers.get("retry-after", "").isdigit():
                    pause = max(pause, float(antwort.headers["retry-after"]))
                self.schlafen(pause)
        if nur_verbindungsfehler:
            # Befund 12.11.2026: plattform.aumass.de nahm keine Verbindung an; jeder weitere Abruf hätte erneut
            # vier Versuche mit 60 s Zeitlimit gekostet (Validierung über 20 min für eine Plattform)
            self._unerreichbar[host] = type(letzter_fehler).__name__
        raise AbrufFehler(f"{url}: aufgegeben nach {WIEDERHOLUNGEN + 1} Versuchen ({letzter_fehler})")
