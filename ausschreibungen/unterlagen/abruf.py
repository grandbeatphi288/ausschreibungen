"""Abruf der Vergabeunterlagen je Plattformfamilie. Ohne Anmeldung, ohne Auspacken, mit Größengrenze."""

from __future__ import annotations

import hashlib
import html
import re
import zipfile
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from pathlib import Path, PurePosixPath
from urllib.parse import unquote, urljoin, urlsplit

import httpx

from ausschreibungen.crawler.http import Abrufer, BotSperre, RobotsVerbot
from ausschreibungen.unterlagen.auftraege import Auftrag, erkennen

MAX_VERFAHREN = 300_000_000
MAX_DATEIEN = 150
VERSUCHE = 3
BLOCK = 1 << 16
VORUEBERGEHEND = (429, 500, 502, 503, 504)


class ZuGross(Exception):
    pass


class NichtLadbar(Exception):
    pass


@dataclass
class Datei:
    name: str  # Dateiname auf der Platte
    titel: str  # Name laut Plattform
    bytes: int
    sha256: str


@dataclass
class Abruf:
    zustand: str  # geladen, keine, zu_gross, gesperrt, robots, fehler
    dateien: list[Datei] = field(default_factory=list)
    hinweis: str = ""
    signatur: str = ""


def sicherer_name(text: str, nr: int) -> str:
    """Dateiname ohne Pfadanteile und Sonderzeichen; die laufende Nummer macht ihn eindeutig."""
    rein = PurePosixPath(text.replace("\\", "/")).name
    stamm, punkt, endung = rein.rpartition(".")
    if not punkt:
        stamm, endung = rein, "bin"
    stamm = re.sub(r"[^A-Za-z0-9äöüÄÖÜß_-]+", "_", stamm).strip("_")[:80] or "datei"
    endung = re.sub(r"[^A-Za-z0-9]", "", endung)[:8].lower() or "bin"
    return f"{nr:03}_{stamm}.{endung}"


def _titel(antwort: httpx.Response, url: str) -> str:
    kopf = antwort.headers.get("content-disposition", "")
    if m := re.search(r"filename\*=(?:UTF-8|utf-8)''([^;]+)", kopf):
        return unquote(m.group(1))
    if m := re.search(r'filename="?([^";]+)"?', kopf):
        return m.group(1)
    return unquote(urlsplit(url).path.rsplit("/", 1)[-1]) or "datei"


def datei_laden(abrufer: Abrufer, url: str, ordner: Path, nr: int, referer: str, rest: int) -> Datei:
    """Eine Datei im Strom laden; ``rest`` ist, was vom Größenrahmen des Verfahrens übrig ist."""
    if not abrufer._robots_erlaubt(url):
        raise RobotsVerbot(f"robots.txt von {urlsplit(url).netloc} untersagt {urlsplit(url).path}")
    letzter: Exception | None = None
    for _ in range(VERSUCHE):
        abrufer._warten(urlsplit(url).netloc)
        teil = ordner / f"{nr:03}.teil"
        try:
            with abrufer.client.stream("GET", url, timeout=120, headers={"Referer": referer}) as antwort:
                abrufer.anfragen += 1
                if antwort.headers.get("x-amzn-waf-action") == "challenge" or antwort.status_code in (418, 403, 401):
                    raise BotSperre(f"HTTP {antwort.status_code} für {urlsplit(url).netloc}")
                if antwort.status_code in VORUEBERGEHEND:
                    raise httpx.ReadError(f"HTTP {antwort.status_code}")
                if antwort.status_code != 200:
                    raise NichtLadbar(f"HTTP {antwort.status_code}")
                if "text/html" in antwort.headers.get("content-type", ""):
                    raise NichtLadbar("Seite statt Datei (Anmeldung?)")
                if int(antwort.headers.get("content-length") or 0) > rest:
                    raise ZuGross()
                pruefsumme, n = hashlib.sha256(), 0
                with teil.open("wb") as f:
                    for block in antwort.iter_bytes(BLOCK):
                        n += len(block)
                        if n > rest:
                            raise ZuGross()
                        pruefsumme.update(block)
                        f.write(block)
                titel = _titel(antwort, url)
            name = sicherer_name(titel, nr)
            teil.rename(ordner / name)
            return Datei(name, titel[:200], n, pruefsumme.hexdigest())
        except httpx.HTTPError as fehler:
            letzter = fehler
        finally:
            teil.unlink(missing_ok=True)
    raise NichtLadbar(f"{type(letzter).__name__}: {str(letzter)[:120]}")


# --- Adressen je Familie: (Dateilinks, Referer) ------------------------------------------------


@dataclass
class Fund:
    """Ergebnis der Suche nach Dateilinks; ohne Links sagt ``seite``, warum (siehe ``grund``)."""

    links: list[str]
    referer: str
    seite: httpx.Response | None = None
    extern: str = ""  # Host der fremden Plattform, wenn die Seite nur auf sie verweist
    weiter: Auftrag | None = None  # Verweis auf ein Verfahren einer bekannten Familie; ``abrufen`` folgt ihm einmal


def _seite(abrufer: Abrufer, url: str) -> httpx.Response:
    antwort = abrufer.get(url)
    if antwort.status_code in (401, 403, 418):
        raise BotSperre(f"HTTP {antwort.status_code} für {urlsplit(str(antwort.url)).netloc}")
    if antwort.status_code not in (200, 404, 410):
        raise NichtLadbar(f"HTTP {antwort.status_code}")
    return antwort


def _weiter(abrufer: Abrufer, auftrag: Auftrag, seite: httpx.Response, tiefe: int) -> Fund | None:
    """Verweis- oder Rahmenseite (2.12.2026): cosinex „externe Projekte“ nennen die Plattform, auf der das Verfahren
    läuft, had.de bettet vergabe.had.de per iframe ein, service.bund.de verlinkt die Plattform (3.12.2026). Führt das
    Ziel zu einer bekannten Familie, sucht ``abrufen`` dort weiter."""
    if tiefe > 0:
        return None
    for roh in re.findall(r'(?:href|src)="(https?://[^"]+)"', seite.text):
        url = html.unescape(roh)
        if (urlsplit(url).hostname or "") == (seite.url.host or ""):
            continue
        if (gefunden := erkennen(url)) and gefunden[0] != "sb":
            familie, schluessel, start = gefunden
            return Fund([], str(seite.url), seite, weiter=replace(auftrag, familie=familie, schluessel=schluessel, url=start))
    return None


def _extern_host(seite: httpx.Response) -> str:
    """Bei cosinex-Verweisseiten der Host hinter „Internetadresse zu weiteren Informationen“."""
    for roh in re.findall(r'href="(https?://[^"]+)"', seite.text):
        host = (urlsplit(html.unescape(roh)).hostname or "").removeprefix("www.")
        if host and host != (seite.url.host or "").removeprefix("www.") and not re.search(r"cosinex|service\.brandenburg|vergabe\.nrw\.de|land\.nrw|d-nrw", host):
            return host
    return ""


def _eo(abrufer: Abrufer, auftrag: Auftrag, tiefe: int = 0) -> Fund:
    seite = _seite(abrufer, auftrag.url)
    m = re.search(r'href="([^"]*zipDownloadButton[^"]*)"', seite.text)
    return Fund([urljoin(str(seite.url), html.unescape(m.group(1)))] if m else [], str(seite.url), seite)


def _cx(abrufer: Abrufer, auftrag: Auftrag, tiefe: int = 0) -> Fund:
    seite = _seite(abrufer, auftrag.url)
    ziel = re.sub(r";jsessionid=[^?]*|\?.*", "", str(seite.url))
    if "externalProject.do" in str(seite.url):
        return _weiter(abrufer, auftrag, seite, tiefe) or Fund([], str(seite.url), seite, _extern_host(seite) or "unbekannt")
    if "/overview" in ziel:
        seite = _seite(abrufer, ziel.replace("/overview", "/documents"))
    elif m := re.search(r"/([\w-]+)/notice/", urlsplit(ziel).path):
        teile = urlsplit(ziel)
        kontext = {"center": "Satellite", "vmpcenter": "VMPSatellite"}.get(m.group(1).lower(), m.group(1))
        seite = _seite(abrufer, f"https://{teile.netloc}{teile.path[: m.start()]}/{kontext}/notice/{auftrag.schluessel}/documents")
    m = re.search(r'href="(\./documents/archive/[^"]+)"', seite.text)
    return Fund([urljoin(str(seite.url), html.unescape(m.group(1)))] if m else [], str(seite.url), seite)


def _ns_links(text: str) -> list[str]:
    links = list(dict.fromkeys(re.findall(r'href="(TenderingProcedureDetails\?function=_DownloadTenderDocument[^"]+)"', text)))
    if not links:
        # so baut das Seitenskript die Adresse für „alles herunterladen“; die oberste Version ist die gültige
        # Hessen: „zipFileContents linkArea“, Hamburg Wasser: Kennung in href=…_ShowDocuments&documentOID= statt data-oid
        oids = [m.group(1) or m.group(2) for tag in re.findall(r"<a\b[^>]*\bzipFileContents\b[^>]*>", text)
                if (m := re.search(r'data-oid="([\w-]+)"|documentOID=([\w-]+)', tag))]
        links = [f"TenderingProcedureDetails?function=_DownloadTenderDocuments&documentOID={o}" for o in oids]
    return links


def _ns(abrufer: Abrufer, auftrag: Auftrag, tiefe: int = 0) -> Fund:
    seite = _seite(abrufer, auftrag.url)
    links = _ns_links(seite.text)
    if not links and re.search(r"<iframe[^>]+/NetServer/", seite.text) and (weiter := _weiter(abrufer, auftrag, seite, tiefe)):
        return weiter
    if not links and (seite.status_code == 404 or "Ein interner Fehler ist aufgetreten" in seite.text):
        # Befund 2.12.2026: je nach Verfahren kennt NetServer nur „Tender-“ oder nur „NetTender-“; die andere Schreibweise
        # endet in „HTTP-Fehler: 500“ (Hessen, Berlin, München, Hamburg Wasser)
        anders = re.sub(r"(TenderOID=54321-)(Net)?Tender-", lambda m: m.group(1) + ("Tender-" if m.group(2) else "NetTender-"), auftrag.url)
        if anders != auftrag.url:
            zweite = _seite(abrufer, anders)
            if zweite.status_code == 200 and "Ein interner Fehler ist aufgetreten" not in zweite.text:
                seite, links = zweite, _ns_links(zweite.text)
    return Fund([urljoin(str(seite.url), html.unescape(x)) for x in links[:1]], str(seite.url), seite)


def rib_links(text: str) -> list[str]:
    teile = re.split(r"var (documents\w+)\s*=\s*", text)
    links: dict[str, None] = {}
    for name, inhalt in zip(teile[1::2], teile[2::2]):
        if name.startswith(("documentsNotices", "documentsAll")):
            continue
        for url in re.findall(r'https:[^"<> ]*?download\.php\?k=[0-9a-f]+', inhalt):
            links[url.replace("\\/", "/")] = None
    return list(links)


def _rib(abrufer: Abrufer, auftrag: Auftrag, tiefe: int = 0) -> Fund:
    seite = _seite(abrufer, auftrag.url)
    return Fund(rib_links(seite.text), str(seite.url), seite)


_SB_FREMD = re.compile(r"(^|\.)(bund\.de|twitter\.com|x\.com|facebook\.com|linkedin\.com|xing\.com|instagram\.com|youtube\.com|mastodon\.social|bsky\.app)$")


def _sb(abrufer: Abrufer, auftrag: Auftrag, tiefe: int = 0) -> Fund:
    """Meldung auf service.bund.de: keine eigenen Unterlagen, nur der Verweis auf die Vergabeplattform."""
    seite = _seite(abrufer, auftrag.url)
    if seite.status_code != 200:
        return Fund([], str(seite.url), seite)
    if weiter := _weiter(abrufer, auftrag, seite, tiefe):
        return weiter
    hosts = [(urlsplit(html.unescape(u)).hostname or "").removeprefix("www.") for u in re.findall(r'href="(https?://[^"]+)"', seite.text)]
    return Fund([], str(seite.url), seite, next((h for h in hosts if h and not _SB_FREMD.search(h)), ""))


WEGE = {"eo": _eo, "cx": _cx, "ns": _ns, "rib": _rib, "sb": _sb}

_GRUENDE = (  # Reihenfolge zählt: das Genauere zuerst
    (r"Ein interner Fehler ist aufgetreten|HTTP-Fehler: 5\d\d", "Fehlerseite der Plattform"),
    (r"müssen Sie am Vergabeverfahren teilnehmen|nur für registrierte", "nur nach Anmeldung oder Teilnahme"),
    (r"Vergabeunterlagen nicht unentgeltlich, uneingeschränkt, vollständig und direkt abrufbar", "nicht frei abrufbar, nur über die Vergabestelle"),
    (r"Unterlagen befinden sich momentan noch nicht auf der Vergabeplattform", "Unterlagen noch nicht veröffentlicht"),
    (r"Diese Information steht aktuell nicht zur Verfügung", "Plattform zeigt die Unterlagen derzeit nicht an"),
    (r"Verfahren wurde aufgehoben", "Verfahren aufgehoben"),
    (r"können nicht mehr eingesehen werden|Teilnahmefrist des Verfahrens abgelaufen|Sichtbarkeitszeitraum dieser Vergabe ist abgelaufen",
     "nicht mehr einsehbar (Frist abgelaufen)"),
    (r"Bekanntmachung nicht gefunden|nicht (mehr )?gefunden werden|Seite konnte .{0,40}nicht gefunden", "Verfahren nicht mehr vorhanden"),
)


def grund(fund: Fund) -> str:
    """Warum keine Unterlagen: für die Auswertung und die Anzeige, nicht für die Steuerung."""
    if fund.extern:
        return f"nur Bekanntmachung, Verfahren auf {fund.extern}"
    seite = fund.seite
    if seite is None:
        return "keine offen abrufbaren Unterlagen"
    if seite.status_code in (404, 410):
        return "Verfahren nicht mehr vorhanden"
    if "/awardProcedure/" in str(seite.url):
        return "neue Oberfläche von xvergabe.de, noch nicht unterstützt"
    text = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", re.sub(r"<script.*?</script>", " ", seite.text, flags=re.S)))
    for muster, wort in _GRUENDE:
        if re.search(muster, text, re.I):
            return wort
    if "var documentsNotices" in seite.text:
        return "nur Bekanntmachung öffentlich"
    return "keine offen abrufbaren Unterlagen"


def signatur(ordner: Path, dateien: list[Datei]) -> str:
    """Inhalt der Unterlagen, unabhängig davon, dass Plattformen das ZIP je Abruf neu packen."""
    posten: list[str] = []
    for d in dateien:
        try:
            with zipfile.ZipFile(ordner / d.name) as z:
                posten += [f"{i.filename}|{i.file_size}|{i.CRC}" for i in z.infolist() if not i.is_dir() and not i.filename.startswith("_Hinweise")]
        except (zipfile.BadZipFile, OSError, ValueError):
            posten.append(d.sha256)
    return hashlib.sha256("\n".join(sorted(posten)).encode()).hexdigest()


def abrufen(abrufer: Abrufer, auftrag: Auftrag, ordner: Path, grenze: int = MAX_VERFAHREN,
            doppelt: Callable[[Auftrag], bool] = lambda ziel: False) -> Abruf:
    """Unterlagen eines Auftrags in ``ordner``. Nie halb: außer bei ``geladen`` bleibt nichts liegen.

    ``doppelt`` sagt, ob das Ziel eines Verweises schon als eigener Auftrag geführt wird; dann lädt dieser es."""
    ordner.mkdir(parents=True, exist_ok=True)
    dateien: list[Datei] = []
    try:
        fund = WEGE[auftrag.familie](abrufer, auftrag)
        if (ziel := fund.weiter) is not None:
            if doppelt(ziel):
                ordner.rmdir()
                return Abruf("doppelt", hinweis=f"gleiches Verfahren wie {ziel.familie} {ziel.schluessel}")
            fund = WEGE[ziel.familie](abrufer, ziel, 1)
        links, referer = fund.links, fund.referer
        if not links:
            ergebnis = Abruf("keine", hinweis=grund(fund))
        elif len(links) > MAX_DATEIEN:
            ergebnis = Abruf("zu_gross", hinweis=f"{len(links)} Dateien")
        else:
            rest = grenze
            for nr, url in enumerate(links, 1):
                d = datei_laden(abrufer, url, ordner, nr, referer, rest)
                dateien.append(d)
                rest -= d.bytes
            return Abruf("geladen", dateien, signatur=signatur(ordner, dateien))
    except ZuGross:
        ergebnis = Abruf("zu_gross", hinweis=f"über {grenze // 1_000_000} MB")
    except RobotsVerbot as fehler:
        ergebnis = Abruf("robots", hinweis=str(fehler)[:200])
    except BotSperre as fehler:
        ergebnis = Abruf("gesperrt", hinweis=str(fehler)[:200])
    except Exception as fehler:  # noqa: BLE001 - ein Verfahren hält die Kette nicht auf
        ergebnis = Abruf("fehler", hinweis=f"{type(fehler).__name__}: {str(fehler)[:180]}")
    for datei in ordner.iterdir():
        datei.unlink()
    ordner.rmdir()
    return ergebnis
