"""Aufträge aus der Datenbank (Server): je offener Ausschreibung die Adresse ihrer Vergabeunterlagen."""

from __future__ import annotations

import re
from dataclasses import asdict, dataclass
from datetime import datetime, timedelta, timezone
from urllib.parse import parse_qs, urlsplit

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ausschreibungen.model.tabellen import BekanntmachungZeile

FAMILIEN = ("eo", "cx", "ns", "rib", "sb", "de", "sr", "sa")
_DE = re.compile(r"/dashboards/dashboard_off/([0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})", re.I)
_DE_DEEPLINK = re.compile(r"/subproject/([0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})", re.I)
_SR = re.compile(r"(E\d{6,})")
MINDESTREST = timedelta(hours=6)  # kürzer vor Fristende nicht mehr anfangen
# Kontext meist Center/Satellite (mit VMP-Vorsilbe); BLB NRW: /Vergabe/notice/ (3.12.2026)
_CX = re.compile(r"/[\w-]+/notice/(CX[A-Z0-9]+)", re.I)
_SB = re.compile(r"^/IMPORTE/Ausschreibungen/((?:[\w-]+/)*[\w-]+)\.html$")
_NS = re.compile(r"^54321-(?:Net)?Tender-([0-9a-f]+-[0-9a-f]+)$", re.I)
_RIB = re.compile(r"^/public/publications/(\d+)")
# Befund 07.12.2026: bayerische Ausschreibungen verweisen auf „…/DetailsByPlatformIdAndTenderId/platformId/101/tenderId/26008“; RIB leitet
# auf /public/publications/<n> weiter (die Nummer kennt erst die Weiterleitung, Schlüssel deshalb Plattform und Ausschreibung)
_RIB_TENDER = re.compile(r"^/public/DetailsByPlatformIdAndTenderId/platformId/(\d+)/tenderId/(\d+)", re.I)
# Staatsanzeiger eServices (Befund 07.12.2026): „EFormsBekVuUrl?z_param=<n>“ bietet „Anonym als Zip“ an
_SA = re.compile(r"^/aJs/EFormsBekVu(?:Url|Info2?)$", re.I)
# eVergabe Bayern (Befund 07.12.2026): der Deeplink leitet über auftraege.bayern.de auf die Bekanntmachung der Deutschen eVergabe
# mit derselben GUID
_BAYERN = ("evergabe.bayern.de", "auftraege.bayern.de")


@dataclass(frozen=True)
class Auftrag:
    familie: str
    schluessel: str
    quelle: str
    quell_id: str
    url: str
    frist: str  # ISO, UTC


def erkennen(url: str | None) -> tuple[str, str, str] | None:
    """(Familie, Schlüssel, Adresse zum Anfangen) oder None."""
    try:
        teile = urlsplit((url or "").strip())
        host = (teile.hostname or "").removeprefix("www.")
    except ValueError:
        return None
    if teile.scheme not in ("http", "https") or not host:
        return None
    werte = parse_qs(teile.query)
    if host == "evergabe-online.de":
        nummer = (werte.get("id") or [""])[0]
        if nummer.isdigit() and teile.path in ("/tenderdetails.html", "/tenderdocuments.html"):
            return "eo", nummer, f"https://www.evergabe-online.de/tenderdocuments.html?id={nummer}"
        return None
    if m := _CX.search(teile.path):
        return "cx", m.group(1).upper(), f"https://{teile.netloc}{teile.path[: m.end()]}"
    if "/NetServer" in teile.path:
        oid = (werte.get("TOID") or werte.get("TenderOID") or werte.get("TWOID") or [""])[0]
        if m := _NS.match(oid):
            basis = f"https://{teile.netloc}{teile.path[: teile.path.index('/NetServer')]}/NetServer/"
            return "ns", m.group(1).lower(), f"{basis}TenderingProcedureDetails?function=_Details&TenderOID={oid}&thContext=publications"
        return None
    if host == "meinauftrag.rib.de" and (m := _RIB.match(teile.path)):
        return "rib", m.group(1), f"https://meinauftrag.rib.de/public/publications/{m.group(1)}"
    if host == "meinauftrag.rib.de" and (m := _RIB_TENDER.match(teile.path)):
        return "rib", f"p{m.group(1)}-t{m.group(2)}", f"https://meinauftrag.rib.de{m.group(0)}"
    if host == "staatsanzeiger-eservices.de" and _SA.match(teile.path) and (z := (werte.get("z_param") or [""])[0]).isdigit():
        return "sa", z, f"https://www.staatsanzeiger-eservices.de/aJs/EFormsBekVuUrl?z_param={z}"
    # nationale Bekanntmachungen (08.12.2026): „nJs/NatBekVuFind?z_paramI=<n>“, eigener Nummernkreis → Schlüssel „n<n>“
    if host == "staatsanzeiger-eservices.de" and teile.path.lower() == "/njs/natbekvufind" and (z := (werte.get("z_paramI") or [""])[0]).isdigit():
        return "sa", f"n{z}", f"https://www.staatsanzeiger-eservices.de/nJs/NatBekVuFind?z_paramI={z}"
    if host in _BAYERN and ((m := _DE_DEEPLINK.search(teile.path)) or (m := _DE.search(teile.path))):
        return "de", m.group(1).lower(), f"https://portal.deutsche-evergabe.de/dashboards/dashboard_off/{m.group(1).lower()}"
    if host == "service.bund.de" and (m := _SB.match(teile.path)):
        # Meldung von service.bund.de: die Unterlagen liegen auf der Plattform, die die Seite verlinkt (Weg „sb“);
        # Importe aus der e-Vergabe des Bundes tragen die Nummer von evergabe-online.de
        if e := re.fullmatch(r"eVergabe/(\d+)", m.group(1)):
            return "eo", e.group(1), f"https://www.evergabe-online.de/tenderdocuments.html?id={e.group(1)}"
        return "sb", m.group(1), f"https://www.service.bund.de{teile.path}"
    # Deutsche eVergabe (4.12.2026): Detail per GUID; der Bieterzugang leitet über einen eigenen Deeplink dorthin
    if host in ("portal.deutsche-evergabe.de", "deutsche-evergabe.de") and (m := _DE.search(teile.path)):
        return "de", m.group(1).lower(), f"https://portal.deutsche-evergabe.de/dashboards/dashboard_off/{m.group(1).lower()}"
    if host == "bieterzugang.deutsche-evergabe.de" and (m := _DE_DEEPLINK.search(teile.path)):
        return "de", m.group(1).lower(), f"https://bieterzugang.deutsche-evergabe.de{teile.path}"
    # subreport ELViS (4.12.2026): www.subreport.de/E… oder …subreport-elvis.de/…#ELVISID:E…
    if host in ("subreport.de", "subreport-elvis.de"):
        if (m := _SR.fullmatch(teile.path.strip("/"))) or (m := re.search(r"ELVISID:(E\d{6,})", teile.fragment)):
            return "sr", m.group(1), f"https://www.subreport.de/{m.group(1)}"
    return None


def _umweg(url: str | None) -> bool:
    """Adressen, die nur auf die eigentliche Plattform verweisen: deren Zeile ist nicht „plattformeigen“."""
    return (urlsplit((url or "").strip()).hostname or "").removeprefix("www.") == "service.bund.de"


def auftraege(sitzung: Session, jetzt: datetime | None = None) -> list[Auftrag]:
    """Offene Ausschreibungen und Berichtigungen, je Schlüssel einer; die späteste Frist zählt (Fristverlängerung). Frist ist die
    Angebotsfrist, ohne sie die Teilnahmefrist (07.12.2026: rund 1.750 laufende Verfahren mit Teilnahmewettbewerb fielen sonst heraus)."""
    jetzt = jetzt or datetime.now(timezone.utc)
    z = BekanntmachungZeile
    frist = func.coalesce(z.angebotsfrist, z.teilnahmefrist)
    abfrage = (
        select(z.quelle, z.quell_id, z.quell_url, z.vergabeunterlagen_url, frist)
        .where(z.bekanntmachungsart.in_(("auftragsbekanntmachung", "berichtigung")), frist > jetzt + MINDESTREST)
        .order_by(frist, z.id)
    )
    ergebnis: dict[tuple[str, str], Auftrag] = {}
    for quelle, quell_id, quell_url, unterlagen_url, frist in sitzung.execute(abfrage):
        aus_quelle, aus_unterlagen = erkennen(quell_url), erkennen(unterlagen_url)
        umweg = aus_quelle is not None and _umweg(quell_url)
        # eine direkte Unterlagen-Adresse schlägt den Umweg über die Meldungsseite
        gefunden = (aus_unterlagen or aus_quelle) if umweg else (aus_quelle or aus_unterlagen)
        if gefunden is None:
            continue
        familie, schluessel, url = gefunden
        if frist.tzinfo is None:
            frist = frist.replace(tzinfo=timezone.utc)
        alt = ergebnis.get((familie, schluessel))
        # die plattformeigene Zeile behält Quelle und Quell-ID, nur die Frist rückt nach
        eigen = aus_quelle is not None and not umweg
        spaeteste = frist.isoformat()  # aufsteigend gelesen: die letzte ist die späteste
        if alt is None or eigen:
            ergebnis[familie, schluessel] = Auftrag(familie, schluessel, quelle, quell_id, url, spaeteste)
        else:
            ergebnis[familie, schluessel] = Auftrag(**(asdict(alt) | {"frist": spaeteste}))
    return sorted(ergebnis.values(), key=lambda a: a.frist)
