"""Abruf der Vergabeunterlagen je Plattformfamilie. Ohne Anmeldung, ohne Auspacken, mit Größengrenze."""

from __future__ import annotations

import hashlib
import html
import re
import zipfile
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath
from urllib.parse import unquote, urljoin, urlsplit

import httpx

from ausschreibungen.crawler.http import Abrufer, BotSperre, RobotsVerbot
from ausschreibungen.unterlagen.auftraege import Auftrag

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


def _seite(abrufer: Abrufer, url: str) -> httpx.Response:
    antwort = abrufer.get(url)
    if antwort.status_code in (401, 403, 418):
        raise BotSperre(f"HTTP {antwort.status_code} für {urlsplit(str(antwort.url)).netloc}")
    if antwort.status_code not in (200, 404, 410):
        raise NichtLadbar(f"HTTP {antwort.status_code}")
    return antwort


def _eo(abrufer: Abrufer, auftrag: Auftrag) -> tuple[list[str], str]:
    seite = _seite(abrufer, auftrag.url)
    m = re.search(r'href="([^"]*zipDownloadButton[^"]*)"', seite.text)
    return ([urljoin(str(seite.url), html.unescape(m.group(1)))] if m else []), str(seite.url)


def _cx(abrufer: Abrufer, auftrag: Auftrag) -> tuple[list[str], str]:
    seite = _seite(abrufer, auftrag.url)
    ziel = re.sub(r";jsessionid=[^?]*|\?.*", "", str(seite.url))
    if "/overview" in ziel:
        seite = _seite(abrufer, ziel.replace("/overview", "/documents"))
    elif re.search(r"/(?:Center|VMPCenter|Satellite|VMPSatellite)/notice/", ziel):
        teile = urlsplit(ziel)
        satellit = "/VMPSatellite" if "/VMP" in teile.path else "/Satellite"
        seite = _seite(abrufer, f"https://{teile.netloc}{satellit}/notice/{auftrag.schluessel}/documents")
    m = re.search(r'href="(\./documents/archive/[^"]+)"', seite.text)
    return ([urljoin(str(seite.url), html.unescape(m.group(1)))] if m else []), str(seite.url)


def _ns(abrufer: Abrufer, auftrag: Auftrag) -> tuple[list[str], str]:
    seite = _seite(abrufer, auftrag.url)
    links = list(dict.fromkeys(re.findall(r'href="(TenderingProcedureDetails\?function=_DownloadTenderDocument[^"]+)"', seite.text)))
    if not links:
        # so baut das Seitenskript die Adresse für „alles herunterladen“; die oberste Version ist die gültige
        oids = re.findall(r'zipFileContents"[^>]*data-oid="([\w-]+)"', seite.text)
        links = [f"TenderingProcedureDetails?function=_DownloadTenderDocuments&documentOID={o}" for o in oids]
    return [urljoin(str(seite.url), html.unescape(x)) for x in links[:1]], str(seite.url)


def rib_links(text: str) -> list[str]:
    teile = re.split(r"var (documents\w+)\s*=\s*", text)
    links: dict[str, None] = {}
    for name, inhalt in zip(teile[1::2], teile[2::2]):
        if name.startswith(("documentsNotices", "documentsAll")):
            continue
        for url in re.findall(r'https:[^"<> ]*?download\.php\?k=[0-9a-f]+', inhalt):
            links[url.replace("\\/", "/")] = None
    return list(links)


def _rib(abrufer: Abrufer, auftrag: Auftrag) -> tuple[list[str], str]:
    seite = _seite(abrufer, auftrag.url)
    return rib_links(seite.text), str(seite.url)


WEGE = {"eo": _eo, "cx": _cx, "ns": _ns, "rib": _rib}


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


def abrufen(abrufer: Abrufer, auftrag: Auftrag, ordner: Path, grenze: int = MAX_VERFAHREN) -> Abruf:
    """Unterlagen eines Auftrags in ``ordner``. Nie halb: außer bei ``geladen`` bleibt nichts liegen."""
    ordner.mkdir(parents=True, exist_ok=True)
    dateien: list[Datei] = []
    try:
        links, referer = WEGE[auftrag.familie](abrufer, auftrag)
        if not links:
            ergebnis = Abruf("keine", hinweis="keine offen abrufbaren Unterlagen")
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
