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

from ausschreibungen.crawler.http import Abrufer, BotSperre, HostPause, RobotsVerbot, TagesbudgetErschoepft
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


class SeiteStattDatei(NichtLadbar):
    """HTML statt der Datei (Anmeldeseite oder Fehlerseite der Plattform); ``Fund.ersatz`` kann einen zweiten Weg nennen."""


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


def datei_laden(abrufer: Abrufer, url: str, ordner: Path, nr: int, referer: str, rest: int, formular: dict | None = None,
                html_datei: bool = False) -> Datei:
    """Eine Datei im Strom laden; ``rest`` ist, was vom Größenrahmen des Verfahrens übrig ist. Mit ``formular`` als POST,
    wie die Plattform selbst den Download auslöst (subreport ELViS)."""
    if not abrufer._robots_erlaubt(url):
        raise RobotsVerbot(f"robots.txt von {urlsplit(url).netloc} untersagt {urlsplit(url).path}")
    letzter: Exception | None = None
    for _ in range(VERSUCHE):
        abrufer._warten(urlsplit(url).netloc)
        teil = ordner / f"{nr:03}.teil"
        try:
            with abrufer.client.stream("POST" if formular else "GET", url, timeout=120, headers={"Referer": referer}, data=formular) as antwort:
                abrufer.anfragen += 1
                if antwort.headers.get("x-amzn-waf-action") == "challenge" or antwort.status_code in (418, 403, 401):
                    raise BotSperre(f"HTTP {antwort.status_code} für {urlsplit(url).netloc}")
                if antwort.status_code in VORUEBERGEHEND:
                    raise httpx.ReadError(f"HTTP {antwort.status_code}")
                if antwort.status_code != 200:
                    raise NichtLadbar(f"HTTP {antwort.status_code}")
                if "text/html" in antwort.headers.get("content-type", "") and not html_datei:
                    raise SeiteStattDatei("Seite statt Datei (Anmeldung?)")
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
    formular: dict | None = None  # Downloads als POST mit diesen Feldern
    grund: str = ""  # Grund für „keine“, wenn ihn die Familie selbst kennt
    html_datei: bool = False  # HTML-Antworten sind Dateien (sonst Zeichen einer Anmeldeseite)
    # 22.12.2026 (subreport ELViS): Link → zweite Adresse derselben Datei, versucht nur, wenn der Link HTML statt der Datei liefert
    ersatz: dict[str, str] = field(default_factory=dict)


# 28.12.2026 (Nachtlauf 25.-27.12., je 2–3 Fehler „Hostname mismatch“ bzw. ConnectError): das Zertifikat von vergabe.rlp.de gilt seit
# dem 10.12. nur noch für www.vergabe.rlp.de. Links ohne „www.“ (Datenservice, service.bund) gehen auf den Host mit gültigem
# Zertifikat; die Zertifikatsprüfung bleibt an.
HOST_ERSATZ = {"vergabe.rlp.de": "www.vergabe.rlp.de"}


def host_ersetzen(url: str) -> str:
    teile = urlsplit(url)
    if (neu := HOST_ERSATZ.get(teile.netloc.lower())) is not None:
        return teile._replace(netloc=neu).geturl()
    return url


def _seite(abrufer: Abrufer, url: str) -> httpx.Response:
    antwort = abrufer.get(host_ersetzen(url))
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
    ziele = [urlsplit(html.unescape(u)) for u in re.findall(r'href="(https?://[^"]+)"', seite.text)]
    ziele = [z for z in ziele if z.hostname and not _SB_FREMD.search(z.hostname.removeprefix("www."))]
    # ein Link mit Pfad (das Verfahren) vor dem auf eine Startseite
    ziel = next((z for z in ziele if z.path.strip("/")), ziele[0] if ziele else None)
    return Fund([], str(seite.url), seite, ziel.hostname.removeprefix("www.") if ziel else "")


DE_PORTAL = "https://portal.deutsche-evergabe.de"
_DE_GUID = re.compile(r"/dashboards/dashboard_off/([0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})", re.I)


def _de(abrufer: Abrufer, auftrag: Auftrag, tiefe: int = 0) -> Fund:
    """Deutsche eVergabe (Befund 4.12.2026): das Detailfenster sagt „Sie können die Unterlagen ohne Anmeldung
    herunterladen“; die Dateiliste kommt als JSON, jede Datei über den Addon-Dienst mit dem Schlüssel ``o`` aus dem
    Fenster. Deeplinks des Bieterzugangs leiten auf die GUID der Bekanntmachung weiter."""
    guid = auftrag.schluessel
    if "/subproject/" in auftrag.url:
        seite = _seite(abrufer, auftrag.url)
        m = _DE_GUID.search(str(seite.url))
        if m is None:
            return Fund([], str(seite.url), seite)
        guid = m.group(1).lower()
        if tiefe == 0:
            return Fund([], str(seite.url), seite, weiter=replace(auftrag, schluessel=guid, url=f"{DE_PORTAL}/dashboards/dashboard_off/{guid}"))
        # schon Ziel eines Verweises (service.bund → Bieterzugang): direkt weiter, ohne zweiten Verweis
    # erst die Dateiliste (08.12.2026: bei rund 50 Verfahren je Nacht antwortet das Fenster mit HTTP 500 der Plattform, die
    # Liste ist leer; ohne Dateien wird das Fenster nicht mehr abgerufen)
    liste = _seite(abrufer, f"{DE_PORTAL}/Verfahren/dxVUFilesForSupplier/{guid}")
    try:
        dateien = liste.json() if liste.status_code == 200 else []
    except ValueError:
        dateien = []
    if not isinstance(dateien, list) or not dateien:
        return Fund([], auftrag.url, liste, grund="keine Dateien freigegeben")
    fenster = _seite(abrufer, f"{DE_PORTAL}/verfahren/BekSummaryModal/{guid}?isProd=true&FullSize=false&DashOff=true&UID=")
    if fenster.status_code != 200:
        return Fund([], auftrag.url, fenster)
    schluessel = re.search(r"DirectDocload/\?o=([^&\"'\s]+)", fenster.text)
    if schluessel is None:
        return Fund([], auftrag.url, fenster)
    ids = dict.fromkeys(d["DokIDStr"] for d in dateien if isinstance(d, dict) and re.fullmatch(r"[0-9A-Fa-f-]{36}", str(d.get("DokIDStr", ""))))
    # zu den Unterlagen gehören auch Nachrichten an alle Bieter als HTML-Datei (Befund 4.12.2026)
    return Fund([f"https://addon-service.deutsche-evergabe.de/home/DirectDocload/?o={schluessel.group(1)}&id={i}" for i in ids], auftrag.url, fenster, html_datei=True)


# subreport ELViS (Befund 4.12.2026): GWT-Anwendung; ohne Anmeldung bietet sie „Download ohne vorherige Anmeldung“ an.
# Kennungen der ausgelieferten Programmversion: ändert subreport die Anwendung, antwortet die Schnittstelle mit einem
# Fehler (Abruf „fehler“, Hinweis nennt die Antwort) – dann Permutation und Policy aus dem Browser neu ablesen.
SR_MODUL = "https://www.subreport-elvis.de/elvisOther/"
SR_PERMUTATION = "81B62A942E827A0B6A78A15288F04F10"
SR_POLICY = "94D3AC453B6F30545E482AC42CF900A3"
_SR_INTEGER = "java.lang.Integer/3438268394"


class SrAbgelehnt(Exception):
    pass


def _sr_rpc(abrufer: Abrufer, xsrf: str, aktion: str, zusatz: list[str], rest: str) -> tuple[list[int], list[str]]:
    """Eine Aktion der ELViS-Schnittstelle; Rückgabe: Ganzzahlen der Antwort (in Antwortreihenfolge) und Zeichenketten."""
    tabelle = [SR_MODUL, SR_POLICY, "de.subreport.elvis.shared.action.ActionInvocationHandlerService", "invokeAction",
               "de.subreport.elvis.shared.model.AuthUserOnClientDto/166963219", "net.customware.gwt.dispatch.shared.Action",
               "java.lang.String/2004016611", aktion, *zusatz]
    rumpf = f"7|0|{len(tabelle)}|{'|'.join(tabelle)}|1|2|3|4|3|5|6|7|5|0|0|8|{rest}"
    antwort = abrufer.post(SR_MODUL + "actionService", content=rumpf.encode(), headers={
        "X-XSRF-TOKEN": xsrf, "Content-Type": "text/x-gwt-rpc; charset=utf-8", "X-GWT-Permutation": SR_PERMUTATION, "X-GWT-Module-Base": SR_MODUL})
    text = antwort.text
    if antwort.status_code == 200 and text.startswith("//EX") and "ActionInvocationException" in text:
        raise SrAbgelehnt(text[:100])  # die Anwendung lehnt die Aktion für dieses Verfahren ab (Befund 4.12.2026)
    if antwort.status_code != 200 or not text.startswith("//OK"):
        raise NichtLadbar(f"ELViS-Schnittstelle HTTP {antwort.status_code}: {text[:100]}")
    m = re.search(r",\[((?:\"(?:[^\"\\]|\\.)*\",?)*)\],\d+,\d+\]$", text)
    namen = re.findall(r'"((?:[^"\\]|\\.)*)"', m.group(1)) if m else []
    if _SR_INTEGER not in namen:
        return [], namen
    typ = str(namen.index(_SR_INTEGER) + 1)
    teile = text[len("//OK["): m.start()].split(",") if m else []
    return [int(a) for a, b in zip(teile, teile[1:]) if b == typ and re.fullmatch(r"\d+", a)], namen


def _sr(abrufer: Abrufer, auftrag: Auftrag, tiefe: int = 0) -> Fund:
    """ELViS-ID → Los (``FetchLoseAction``) → Dokumente (``FetchLvdokumenteAction``) → alle Unterlagen als ein ZIP."""
    seite = _seite(abrufer, auftrag.url)  # setzt das XSRF-Cookie
    xsrf = next((c.value for c in abrufer.client.cookies.jar if c.name == "XSRF-TOKEN"), "")
    if seite.status_code != 200 or not xsrf:
        return Fund([], str(seite.url), seite)
    try:
        lose, _ = _sr_rpc(abrufer, xsrf, "de.subreport.elvis.shared.action.ausschreibung.FetchLoseAction/1643441335", [auftrag.schluessel], "9|0|0|")
        lose = [z for z in lose if z > 1000]
        if not lose:
            return Fund([], str(seite.url), seite, grund="keine Unterlagen bei subreport hinterlegt")
        zahlen, namen = _sr_rpc(abrufer, xsrf, "de.subreport.elvis.shared.action.ausschreibung.FetchLvdokumenteAction/2168697805", [_SR_INTEGER], f"9|{lose[0]}|0|0|")
    except SrAbgelehnt:
        return Fund([], str(seite.url), seite, grund="subreport gibt zu diesem Verfahren keine Unterlagen heraus")
    zahlen = [z for z in zahlen if z > 1000]
    if not zahlen or not any(n.lower().endswith(".zip") for n in namen):
        return Fund([], str(seite.url), seite, grund="keine Unterlagen bei subreport hinterlegt")
    # die erste Ganzzahl der Antwort ist das Archiv „alle Dokumente der Vergabeunterlagen als ZIP-Datei“. Befund 22.12.2026 (Sitzung
    # Kommunal-Scan, 166 Fehler „Seite statt Datei“): je Verfahren liefert nur ``archiv=true`` ODER nur ``archiv=false`` das ZIP, der
    # andere Wert die Seite „Ungültiger Seitenaufruf“ (E87213171 Peine: false, E71726665: true); woran man es vorher erkennt, ist
    # offen – deshalb erst ``true``, bei HTML einmal ``false``
    url = f"https://www.subreport-elvis.de/bewerber/securedownload.pl?archiv=true&DokumentID={zahlen[0]}&lvId={lose[0]}&Passwort=null"
    return Fund([url], "https://www.subreport-elvis.de/browseVerdingungsunterlagen.html", seite, formular={"_csrf": xsrf},
                ersatz={url: url.replace("archiv=true", "archiv=false")})


SA_BASIS = "https://www.staatsanzeiger-eservices.de/aJs/"


def _sa(abrufer: Abrufer, auftrag: Auftrag, tiefe: int = 0) -> Fund:
    """Staatsanzeiger eServices (Befund 07.12.2026): die Seite „Download von Vergabeunterlagen“ bietet „Anonym als Zip“ an
    (Formular ohne Eingaben, nur die Kennung); die Antwort „Download Vergabeunterlagen ohne Registrierung“ verlinkt das ZIP."""
    if "/nJs/NatBekVuFind" in auftrag.url:
        return _sa_national(abrufer, auftrag)
    seite = _seite(abrufer, auftrag.url)
    if seite.status_code != 200 or "DownlAsAnonym" not in seite.text:
        return Fund([], str(seite.url), seite)
    antwort = abrufer.post(SA_BASIS + "DownlAsAnonym", data={"z_param": auftrag.schluessel}, headers={"Referer": str(seite.url)})
    if antwort.status_code != 200:
        return Fund([], str(seite.url), antwort)
    links = [html.unescape(u) for u in re.findall(r'href="(https?://[^"]+\.zip)"', antwort.text)]
    return Fund(list(dict.fromkeys(links)), str(antwort.url), antwort)


SA_NICHTS = "Es wurden keine Vergabeunterlagen gefunden"


def _versteckt(text: str, name: str) -> str | None:
    m = re.search(rf'name="{name}"[^>]*\bvalue="([^"]*)"', text) or re.search(rf'value="([^"]*)"[^>]*\bname="{name}"', text)
    return html.unescape(m.group(1)) if m else None


def _sa_national(abrufer: Abrufer, auftrag: Auftrag) -> Fund:
    """Nationale Bekanntmachungen des Staatsanzeigers (Befund 08.12.2026): ``NatBekVuFind`` bietet „Anonym als Zip“
    (``NatBekVuAnonStart`` mit der verdeckten Kennung ``z_param1``), die Folgeseite die Bekanntmachungsnummer schon ausgefüllt
    („Unterlagen suchen“, ``NatBekVuAnonInfo``). Keine persönlichen Angaben. Liegen die Unterlagen beim Ausschreiber, meldet
    die Seite „Es wurden keine Vergabeunterlagen gefunden … elektronisch abgewickelt“."""
    seite = _seite(abrufer, auftrag.url)
    z1 = _versteckt(seite.text, "z_param1") if seite.status_code == 200 else None
    if not z1 or "NatBekVuAnonStart" not in seite.text:
        return Fund([], str(seite.url), seite)
    start = abrufer.post(SA_BASIS + "NatBekVuAnonStart", data={"z_param1": z1}, headers={"Referer": str(seite.url)})
    felder = {n: _versteckt(start.text, n) for n in ("z_check", "z_bek_nr_1", "z_bek_nr_2", "z_bek_nr_3", "z_bek_nr_4")}
    if start.status_code != 200 or not all(felder.values()):
        return Fund([], str(seite.url), start)
    info = abrufer.post(SA_BASIS + "NatBekVuAnonInfo", data={**felder, "z_action": "Unterlagen suchen"}, headers={"Referer": str(start.url)})
    if info.status_code != 200:
        return Fund([], str(start.url), info)
    if SA_NICHTS in info.text:
        return Fund([], str(info.url), info, grund="keine Unterlagen beim Staatsanzeiger (laut Ausschreiber elektronisch abgewickelt)")
    links = [html.unescape(u) for u in re.findall(r'href="(https?://[^"]+\.zip)"', info.text)]
    if links:
        return Fund(list(dict.fromkeys(links)), str(info.url), info)
    # 10.12.2026 (Lauf 09./10.12.: 0 von 50 geladen, alle „keine“): die Antwort verlinkt die Dokumentenliste relativ
    # („NatAnonVu?z_param1=…&z_check=…“), dort jede Datei einzeln („GetFileDfAnon?param=<n>“, nur mit dem Sitzungs-Cookie; der
    # „Sammeldownload“ führt anonym nur auf die Werbeseite für Bewerber). Live geprüft an 155583: 28 Dateien, PDF mit 41 Seiten.
    liste_link = re.search(r'href="(NatAnonVu\?[^"]+)"', info.text)
    if liste_link is None:
        return Fund([], str(info.url), info)
    liste = abrufer.get(urljoin(str(info.url), html.unescape(liste_link.group(1))), headers={"Referer": str(info.url)})
    if liste.status_code != 200:
        return Fund([], str(info.url), liste)
    links = [urljoin(str(liste.url), html.unescape(u)) for u in re.findall(r'href="(GetFileDfAnon\?param=\d+)"', liste.text)]
    return Fund(list(dict.fromkeys(links)), str(liste.url), liste)


WEGE = {"eo": _eo, "cx": _cx, "ns": _ns, "rib": _rib, "sb": _sb, "de": _de, "sr": _sr, "sa": _sa}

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
    if fund.grund:
        return fund.grund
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
                try:
                    d = datei_laden(abrufer, url, ordner, nr, referer, rest, fund.formular, fund.html_datei)
                except SeiteStattDatei:
                    if url not in fund.ersatz:
                        raise
                    d = datei_laden(abrufer, fund.ersatz[url], ordner, nr, referer, rest, fund.formular, fund.html_datei)
                dateien.append(d)
                rest -= d.bytes
            return Abruf("geladen", dateien, signatur=signatur(ordner, dateien))
    except ZuGross:
        ergebnis = Abruf("zu_gross", hinweis=f"über {grenze // 1_000_000} MB")
    except RobotsVerbot as fehler:
        ergebnis = Abruf("robots", hinweis=str(fehler)[:200])
    except (TagesbudgetErschoepft, HostPause) as fehler:  # 19./20.12.2026: kein Fehlversuch, der Auftrag bleibt fällig (``lauf.laden``)
        ergebnis = Abruf("budget", hinweis=str(fehler)[:200])
    except BotSperre as fehler:
        ergebnis = Abruf("gesperrt", hinweis=str(fehler)[:200])
    except Exception as fehler:  # noqa: BLE001 - ein Verfahren hält die Kette nicht auf
        ergebnis = Abruf("fehler", hinweis=f"{type(fehler).__name__}: {str(fehler)[:180]}")
    for datei in ordner.iterdir():
        datei.unlink()
    ordner.rmdir()
    return ergebnis
