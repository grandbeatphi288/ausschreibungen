"""HTTP-Abruf mit Schonung (GOALS/GOAL.md Abschnitt 4): Browser-User-Agent, Mindestabstand je Host,
Backoff bei 429/5xx, robots.txt-Prüfung.

Hinweis: Der in GOALS/GOAL.md Abschnitt 4 und Invariante 10 geforderte identifizierende User-Agent
(„User-Agent mit optionalem Kontakt aus der Umgebung, nie fest im Code") ist hier durch einen
Browser-User-Agent ersetzt. Ein optionaler Kontakt aus ``AUSSCHREIBUNGEN_KONTAKT`` wird weiterhin
angehängt und macht die Kennung dann wieder als Nicht-Browser erkennbar. robots.txt wird mit dem
Browser-User-Agent geprüft (greift i. d. R. über ``User-agent: *``; host-spezifische Regeln für den
früheren Crawler-Namen greifen nicht mehr – siehe ``RobotFileParser.can_fetch``).

Der Mindestabstand kommt aus der Plattform-Konfiguration (``rate_limit_sekunden``, bei Freigabe
``testphase`` mindestens 5 s). robots.txt wird beachtet, außer ``konfiguration.robots_beachten``
ist False (Testphase mit robots-Befund, Entscheidung 8.11.2026). Logins, Captchas und
Bot-Sperren werden nie umgangen: Antworten mit Challenge-Kennzeichen führen zu einem Fehler.

Für Tests kann ein ``httpx.MockTransport`` und eine Schlaffunktion ohne Wartezeit übergeben werden.
"""

from __future__ import annotations

import os
import re
import time
import urllib.robotparser
from collections.abc import Callable
from urllib.parse import urlsplit

import httpx

from ausschreibungen import __version__
from ausschreibungen.config import PlattformKonfiguration
from ausschreibungen.crawler.sperren import SPERRE_403_FOLGE, Sperrgedaechtnis, host_schluessel, tagesbudget

# Aktueller Firefox 161 (Stand Ende November 2026)
FIREFOX_USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:161.0) "
    "Gecko/20100101 Firefox/161.0"
)

# Realistische Browser-Header passend zum Firefox-User-Agent
BROWSER_HEADERS = {
    "User-Agent": FIREFOX_USER_AGENT,
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "de-DE,de;q=0.9,en-US;q=0.8,en;q=0.7",
    "Accept-Encoding": "gzip, deflate, br, zstd",
    "DNT": "1",
    "Connection": "keep-alive",
    "Upgrade-Insecure-Requests": "1",
    "Sec-Fetch-Dest": "document",
    "Sec-Fetch-Mode": "navigate",
    "Sec-Fetch-Site": "none",
    "Sec-Fetch-User": "?1",
    "Priority": "u=0, i",
}

STANDARD_USER_AGENT = FIREFOX_USER_AGENT

# Eigene, identifizierende Kennung (bis 18.12.2026 für alle Hosts) für Hosts, die mit den Browser-Kopfzeilen nicht antworten.
# Befund Nachtlauf 18./19.12.2026: diese drei brachen jeden Verbindungsversuch ab („Connection reset by peer“), in den fünf Nächten
# davor nie; am 19.12. mit der eigenen Kennung je dreimal HTTP 200.
EIGENE_KENNUNG = f"ausschreibungen-crawler/{__version__} (Testphase; nicht-kommerziell; Heimnetz)"
EIGENE_KOPFZEILEN = {"User-Agent": EIGENE_KENNUNG, "Accept": "*/*", "Accept-Language": "de", "Accept-Encoding": "gzip, deflate"}
HOSTS_EIGENE_KENNUNG = frozenset({"alfter.de", "amt-mittelholstein.de", "md-nordrhein.de"})
UMGEBUNGSVARIABLE_KONTAKT = "AUSSCHREIBUNGEN_KONTAKT"
WIEDERHOLUNGEN = 3
# 28.12.2026 (aumass-Test, Nutzer über die Sperren-Sitzung): nach ConnectTimeout/ConnectError keine sofortige Wiederholung – bei diesen
# Hosts verlängerten die Wiederholungen eine Sperre nur (Muster seit 14.12.: nach 7–12 Abrufen 1–3 Tage ohne Verbindung)
OHNE_WIEDERHOLUNG_NACH_VERBINDUNGSFEHLER = frozenset({"plattform.aumass.de", "mp.aumass.de", "pnp.aumass.de", "sk.aumass.de", "vergabe-nord.aumass.de"})
BACKOFF_SEKUNDEN = (2.0, 5.0, 15.0)
# Längste Wartezeit (``Retry-After``), die ein Lauf absitzt (20.12.2026: der Unterlagen-Lauf stand ab 02:52 über acht Stunden bei
# meinauftrag.rib.de). Verlangt der Host mehr, wird er nicht früher gefragt, sondern bis dahin ausgelassen (``HostPause``).
RETRY_AFTER_HOECHSTENS = 300.0
# Sperrseite mit HTTP 5xx (Komm.ONE 04.12.2026: „Anfrage blockiert … Muster erkannt", HTTP 500): sofort Sperre, keine Wiederholung
SPERRSEITE_5XX = re.compile(rb"Anfrage\s+blockiert", re.I)


def user_agent() -> str:
    """Browser-User-Agent; optionaler Kontakt aus der Umgebung wird angehängt (macht die
    Kennung dann aber als Nicht-Browser erkennbar – bewusste Entscheidung des Betreibers)."""
    kontakt = os.environ.get(UMGEBUNGSVARIABLE_KONTAKT)
    if not kontakt:
        return STANDARD_USER_AGENT
    return f"{STANDARD_USER_AGENT} ({kontakt})"


def kennung_fuer(host: str) -> str:
    """User-Agent für ``host``: die eigene Kennung für ``HOSTS_EIGENE_KENNUNG``, sonst ``user_agent()``."""
    return EIGENE_KENNUNG if host_schluessel(host) in HOSTS_EIGENE_KENNUNG else user_agent()


def zwischenzertifikat_transporte() -> dict[str, httpx.BaseTransport] | None:
    """Welle 63 (10.12.2026, ris.laupheim.de): für Hosts, die ihr Zwischenzertifikat nicht mitsenden, ein eigener Transport mit
    den certifi-Wurzeln plus dem öffentlichen Zwischenzertifikat der CA (``zwischenzertifikate.py``). Die Prüfung bleibt an."""
    from ausschreibungen.crawler.zwischenzertifikate import ZWISCHENZERTIFIKATE

    if not ZWISCHENZERTIFIKATE:
        return None
    aus: dict[str, httpx.BaseTransport] = {}
    for host, pems in ZWISCHENZERTIFIKATE.items():
        kontext = httpx.create_ssl_context()
        for pem in pems:
            kontext.load_verify_locations(cadata=pem)
        aus[f"https://{host}"] = httpx.HTTPTransport(verify=kontext)
    return aus


class BotSperre(RuntimeError):
    """Die Plattform verlangt eine Challenge (Captcha, WAF); wird nicht umgangen."""


class RobotsVerbot(RuntimeError):
    """robots.txt untersagt den Pfad und die Freigabe erlaubt kein Übergehen."""


class AbrufFehler(RuntimeError):
    """Nach allen Wiederholungen keine brauchbare Antwort."""


class HostGesperrt(BotSperre):
    """Der Host sperrt uns (Sperrgedächtnis, ``sperren.py``): bis zur nächsten Probe keine Anfrage."""


class TagesbudgetErschoepft(AbrufFehler):
    """Das Tagesbudget des Hosts (``sperren.TAGESBUDGET``, 15.12.2026) ist verbraucht: bis Mitternacht keine Anfrage. Keine Sperre."""


class HostPause(AbrufFehler):
    """Der Host verlangt eine längere Pause (``Retry-After`` über ``RETRY_AFTER_HOECHSTENS``, z. B. Wartung): bis dahin keine
    Anfrage. Keine Sperre."""


class Abrufer:
    def __init__(
        self,
        konfiguration: PlattformKonfiguration,
        transport: httpx.BaseTransport | None = None,
        schlafen: Callable[[float], None] = time.sleep,
        uhr: Callable[[], float] = time.monotonic,
        zeitlimit: float = 60.0,
        gedaechtnis: Sperrgedaechtnis | None = None,
        melden: Callable[[str], None] | None = None,
    ) -> None:
        self.konfiguration = konfiguration
        # Sperrgedächtnis (03.12.2026): ohne Gedächtnis (Tests, Validierung) gilt die Sperre nur in diesem Abrufer
        self.gedaechtnis = gedaechtnis
        self.melden = melden or (lambda _: None)
        self._gesperrt: dict[str, str] = {}  # Host-Schlüssel → Grund (keine Anfrage mehr)
        self._entschieden: set[str] = set()  # Hosts, für die das Gedächtnis schon gefragt wurde
        self._probe_offen: set[str] = set()  # die nächste Anfrage an diesen Host ist die Probe
        self._antwortet: set[str] = set()  # Hosts mit mindestens einer regulären Antwort in diesem Abrufer
        self._folge_403: dict[str, int] = {}
        self._abrufe_je_host: dict[str, int] = {}
        self.sperren_bericht: dict[str, list[dict[str, str]]] = {"neu": [], "bekannt": [], "frei": []}
        self.mindestabstand = konfiguration.rate_limit_sekunden
        self.schlafen = schlafen
        self.uhr = uhr
        self._letzter_abruf: dict[str, float] = {}
        self._robots: dict[str, urllib.robotparser.RobotFileParser | None] = {}
        self._unerreichbar: dict[str, str] = {}  # Host → Verbindungsfehler (keine weiteren Versuche in diesem Abrufer)
        self._pause_bis: dict[str, float] = {}  # Host → Zeitpunkt (``uhr``), bis zu dem er Pause verlangt (Retry-After)
        self.anfragen = 0
        # Browser-Header als Default; User-Agent kommt aus user_agent(), damit ein optionaler
        # Kontakt aus AUSSCHREIBUNGEN_KONTAKT weiterhin angehängt werden kann.
        client_headers = {**BROWSER_HEADERS, "User-Agent": user_agent()}
        self.client = httpx.Client(
            headers=client_headers,
            timeout=zeitlimit,
            follow_redirects=True,
            transport=transport,
            # robots.txt auch für jedes Ziel einer Weiterleitung (Befund 10.11.2026: /Center/notice/<ID>
            # von dtvp.de leitet auf den Satelliten s2.dtvp.de, dessen robots.txt alles sperrt)
            event_hooks={"request": [self._eigene_kennung, self._robots_je_anfrage]},
            mounts=None if transport is not None else zwischenzertifikat_transporte(),
        )

    @staticmethod
    def _eigene_kennung(anfrage: httpx.Request) -> None:
        """Je Anfrage (auch robots.txt und Weiterleitungsziele): eigene Kopfzeilen für ``HOSTS_EIGENE_KENNUNG``."""
        if host_schluessel(anfrage.url.host) not in HOSTS_EIGENE_KENNUNG:
            return
        for name in BROWSER_HEADERS:
            if name != "Connection" and name in anfrage.headers:
                del anfrage.headers[name]
        anfrage.headers.update(EIGENE_KOPFZEILEN)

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
        return parser is None or parser.can_fetch(kennung_fuer(teile.netloc), url)

    # --- Abruf ---

    def get(self, url: str, **kwargs) -> httpx.Response:
        return self._anfrage("GET", url, **kwargs)

    def post(self, url: str, **kwargs) -> httpx.Response:
        """POST mit denselben Regeln wie GET (robots.txt, Mindestabstand, Wiederholung bei
        Verbindungsabbruch, 429 und 5xx, Abbruch bei WAF-Challenge). Nur für Abrufe, die die
        Plattform selbst so stellt (z. B. Nachladen einer Trefferliste), nie zum Absenden von Formularen."""
        return self._anfrage("POST", url, **kwargs)

    # --- Sperrgedächtnis (03.12.2026, sperren.py) ---

    def _sperre_vorab(self, schluessel: str, url: str) -> bool:
        """Vor jeder Anfrage: HostGesperrt, wenn der Host gesperrt ist; True, wenn diese Anfrage die Probe ist."""
        if schluessel in self._gesperrt:
            raise HostGesperrt(f"{url}: {schluessel} gesperrt ({self._gesperrt[schluessel]}), kein Abruf")
        if self.gedaechtnis is not None and schluessel not in self._entschieden:
            self._entschieden.add(schluessel)
            entscheidung = self.gedaechtnis.entscheiden(schluessel)
            sperre = entscheidung.sperre
            if entscheidung.art == "gesperrt" and sperre is not None:
                grund = f"seit {sperre.seit.astimezone():%d.%m.%Y}: {sperre.grund}; nächste Probe {sperre.naechster_versuch.astimezone():%d.%m. %H:%M}"
                self._gesperrt[schluessel] = grund
                self.sperren_bericht["bekannt"].append({"host": schluessel, "grund": sperre.grund, "seit": sperre.seit.isoformat()})
                self.melden(f"Sperrgedächtnis: {schluessel} gesperrt ({grund}), kein Abruf")
                raise HostGesperrt(f"{url}: {schluessel} gesperrt ({grund}), kein Abruf")
            if entscheidung.art == "probe" and sperre is not None:
                self._probe_offen.add(schluessel)
                self.melden(f"Sperrgedächtnis: Probe bei {schluessel} (gesperrt seit {sperre.seit.astimezone():%d.%m.%Y}: {sperre.grund})")
        return schluessel in self._probe_offen

    def _sperre_eintragen(self, schluessel: str, grund: str) -> None:
        probe = schluessel in self._probe_offen
        self._probe_offen.discard(schluessel)
        self._gesperrt[schluessel] = grund
        neu = self.gedaechtnis.sperren(schluessel, grund, self.konfiguration.kennung) if self.gedaechtnis is not None else not probe
        if neu:
            self.sperren_bericht["neu"].append({"host": schluessel, "grund": grund})
        self.melden(f"Sperrgedächtnis: {schluessel} {'neu gesperrt' if neu else 'weiter gesperrt (Probe gescheitert)'}: {grund}; bis zur nächsten Probe kein Abruf")

    # --- Tagesbudget (15.12.2026, sperren.TAGESBUDGET) ---

    def tagesbudget_rest(self, url: str) -> int | None:
        """Heute noch erlaubte Abrufe an den Host von ``url``; None ohne Budget oder ohne Sperrgedächtnis (Tests,
        Validierung: dort zählt nichts über den Abrufer hinaus, die Validierung ruft solche Hosts nicht ab)."""
        budget = tagesbudget(urlsplit(url).netloc)
        if budget is None or self.gedaechtnis is None:
            return None
        return max(0, budget[1] - self.gedaechtnis.abrufe_heute(budget[0]))

    def _abruf_buchen(self, schluessel: str, url: str) -> None:
        budget = tagesbudget(schluessel)
        if budget is None or self.gedaechtnis is None:
            return
        if self.gedaechtnis.abruf_buchen(*budget) is None:
            self.melden(f"Tagesbudget: {budget[0]} heute schon {budget[1]} Abrufe, kein weiterer bis morgen")
            raise TagesbudgetErschoepft(f"{url}: Tagesbudget von {budget[1]} Abrufen für {budget[0]} verbraucht, kein Abruf bis morgen")

    def sperre_melden(self, url: str, grund: str) -> None:
        """Der Adapter erkennt eine Sperrseite, die mit HTTP 200 kommt (Welle 58, 06.12.2026: ALLRIS „Zu viele Zugriffe aus Ihrem
        Netzwerk, Zugriff temporär gesperrt"): wie eine 429-Sperre eintragen, danach bis zur nächsten Probe kein Abruf. Wirft BotSperre."""
        schluessel = host_schluessel(urlsplit(url).netloc)
        self._sperre_eintragen(schluessel, grund)
        raise BotSperre(f"{url}: {grund}, keine Umgehung")

    def _antwort_einordnen(self, schluessel: str, antwort: httpx.Response) -> None:
        """Nach jeder Antwort mit Inhalt: zählt 403-Folgen, gibt nach gelungener Probe frei."""
        code = antwort.status_code
        if code == 403:
            self._folge_403[schluessel] = self._folge_403.get(schluessel, 0) + 1
            if schluessel in self._probe_offen:
                self._sperre_eintragen(schluessel, "HTTP 403 (auch bei der Probe)")
            elif schluessel not in self._antwortet and self._folge_403[schluessel] >= SPERRE_403_FOLGE:
                self._sperre_eintragen(schluessel, f"HTTP 403 auf die ersten {self._folge_403[schluessel]} Anfragen")
            return
        self._folge_403[schluessel] = 0
        self._antwortet.add(schluessel)
        if schluessel in self._probe_offen:
            self._probe_offen.discard(schluessel)
            if self.gedaechtnis is not None:
                self.gedaechtnis.freigeben(schluessel)
            self.sperren_bericht["frei"].append({"host": schluessel, "grund": f"Probe mit HTTP {code}"})
            self.melden(f"Sperrgedächtnis: {schluessel} wieder frei (Probe mit HTTP {code})")

    def _anfrage(self, methode: str, url: str, **kwargs) -> httpx.Response:
        host = urlsplit(url).netloc
        schluessel = host_schluessel(host)
        probe = self._sperre_vorab(schluessel, url)
        if not self._robots_erlaubt(url):
            raise RobotsVerbot(f"robots.txt von {urlsplit(url).netloc} untersagt {urlsplit(url).path}")
        if host in self._unerreichbar:
            raise AbrufFehler(f"{url}: Host nicht erreichbar ({self._unerreichbar[host]}), kein weiterer Versuch")
        if (rest := self._pause_bis.get(schluessel, 0.0) - self.uhr()) > 0:
            raise HostPause(f"{url}: {schluessel} verlangt noch {rest:.0f} s Pause (Retry-After), kein Abruf")
        letzter_fehler: Exception | None = None
        nur_verbindungsfehler = True
        versuche = 1 if probe else WIEDERHOLUNGEN + 1  # die Probe ist genau eine Anfrage
        antwort: httpx.Response | None = None
        for versuch in range(versuche):
            self._abruf_buchen(schluessel, url)  # jeder Versuch zählt (Tagesbudget, 15.12.2026)
            self._warten(host)
            try:
                antwort = self.client.request(methode, url, **kwargs)
                self.anfragen += 1
                self._abrufe_je_host[schluessel] = self._abrufe_je_host.get(schluessel, 0) + 1
            except httpx.HTTPError as fehler:
                letzter_fehler = fehler
                antwort = None
                nur_verbindungsfehler &= isinstance(fehler, (httpx.ConnectError, httpx.ConnectTimeout))
                if nur_verbindungsfehler and schluessel in OHNE_WIEDERHOLUNG_NACH_VERBINDUNGSFEHLER:
                    break
            if antwort is not None:
                nur_verbindungsfehler = False
                if antwort.headers.get("x-amzn-waf-action") == "challenge" or antwort.status_code == 202 and not antwort.content:
                    self._sperre_eintragen(schluessel, f"WAF-Challenge (HTTP {antwort.status_code})")
                    raise BotSperre(f"{host}: WAF-Challenge (HTTP {antwort.status_code}), keine Umgehung")
                if antwort.status_code == 418:
                    # Befund 26.11.2026: evergabe.de antwortet mit HTTP 418 der CloudWAF – eine Bot-Sperre
                    self._sperre_eintragen(schluessel, "HTTP 418 (Bot-Sperre der WAF)")
                    raise BotSperre(f"{host}: HTTP 418 (Bot-Sperre der WAF), keine Umgehung")
                if antwort.status_code >= 500 and SPERRSEITE_5XX.search(antwort.content[:20000]):
                    # Befund 04.12.2026 (Komm.ONE-Ratssysteme): „Anfrage blockiert … Muster erkannt" mit HTTP 500 – eine Sperre, kein
                    # Serverfehler; Wiederholungen würden sie nur verlängern (17.12.2026)
                    self._sperre_eintragen(schluessel, f"Sperrseite „Anfrage blockiert“ (HTTP {antwort.status_code})")
                    raise BotSperre(f"{host}: Sperrseite „Anfrage blockiert“ (HTTP {antwort.status_code}), keine Umgehung")
                if antwort.status_code == 429 or antwort.status_code >= 500:
                    letzter_fehler = AbrufFehler(f"HTTP {antwort.status_code} für {url}")
                else:
                    self._antwort_einordnen(schluessel, antwort)
                    return antwort
            if versuch < versuche - 1:
                pause = BACKOFF_SEKUNDEN[min(versuch, len(BACKOFF_SEKUNDEN) - 1)]
                if antwort is not None and antwort.headers.get("retry-after", "").isdigit():
                    pause = max(pause, float(antwort.headers["retry-after"]))
                    if pause > RETRY_AFTER_HOECHSTENS:
                        self._pause_bis[schluessel] = self.uhr() + pause
                        self.melden(f"Pause: {schluessel} verlangt {pause:.0f} s (HTTP {antwort.status_code}, Retry-After), bis dahin kein Abruf")
                        if antwort.status_code == 429:
                            self._sperre_eintragen(schluessel, f"HTTP 429, Retry-After {pause:.0f} s")
                        raise HostPause(f"{url}: HTTP {antwort.status_code}, {schluessel} verlangt {pause:.0f} s Pause (Retry-After)")
                self.schlafen(pause)
        if antwort is not None and antwort.status_code == 429:
            self._sperre_eintragen(schluessel, f"HTTP 429 nach {versuche} Versuchen")
        elif probe:
            grund = f"HTTP {antwort.status_code}" if antwort is not None else type(letzter_fehler).__name__
            self._sperre_eintragen(schluessel, f"{grund} (auch bei der Probe)")
        elif nur_verbindungsfehler and schluessel in self._antwortet:
            # Muster aumass (02.12.2026): erst Antworten, dann nimmt der Host keine Verbindung mehr an
            self._sperre_eintragen(schluessel, f"keine Verbindung mehr nach {self._abrufe_je_host.get(schluessel, 0)} Abrufen ({type(letzter_fehler).__name__})")
        if nur_verbindungsfehler:
            # Befund 12.11.2026: plattform.aumass.de nahm keine Verbindung an; jeder weitere Abruf hätte erneut
            # vier Versuche mit 60 s Zeitlimit gekostet (Validierung über 20 min für eine Plattform)
            self._unerreichbar[host] = type(letzter_fehler).__name__
        if probe:
            raise HostGesperrt(f"{url}: {schluessel} weiter gesperrt, Probe gescheitert ({letzter_fehler})")
        raise AbrufFehler(f"{url}: aufgegeben nach {versuche} Versuchen ({letzter_fehler})")