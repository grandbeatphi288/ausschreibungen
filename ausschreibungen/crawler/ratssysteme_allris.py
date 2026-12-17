"""Vergabebeschlüsse aus Ratsinformationssystemen ALLRIS 4 (CC e-gov, ``*.sitzung-online.de``), Welle 58 (06.12.2026):
``ratssysteme-allris``.

Befund der Recherche-Sitzung (Probelauf ALLRIS/RIM 06.12.2026, Notiz ``allris-rim-probelauf-2026-12-06.md``): 61 ALLRIS-4-Systeme
gelesen (September bis November), 86 von 140 Vergabe-Vorlagen nennen einen Auftragnehmer (Regeln aus ``ratssysteme``), hochgerechnet
rund 800 echte Vergaben im Jahr; nur 4 von 88 standen schon in der Datenbank. Angebunden sind die 31 Systeme mit Auftragnehmer im
Probelauf. Vergaben aus Ratsberichten zählen als vergebene Aufträge (Nutzer 26.11.2026).

Ablauf je System (``Stelle``, Basis ``https://<host>/public/``; Apache Wicket):

* Abschnitt = Monat: ``si010?MM=M&YY=J`` lädt die Sitzungen nicht selbst, sondern per Ajax nach (``Wicket.Timer`` mit
  ``./si010?<Seite>-1.0-&MM=…``, Kopfzeilen ``Wicket-Ajax``/``X-Requested-With``; die Sitzung hält das Cookie des Abrufers).
  Sitzungen ``to010?SILFDNR=N`` mit Tag aus dem Tooltip („am Di., 03.11.2026 um 18:00 Uhr“). Auftrag = vergangene Sitzung.
* Sitzung (``to010``): Zeilen mit ``td.tonr`` („Ö 4.1“), ``td.tobetreff``, ``td.tovonr`` (Vorlage ``vo020?VOLFDNR=…&TOLFDNR=…``,
  Linktext = Vorlagen-Nummer), ``data-tt-id``/``data-tt-parent-id`` (Unterpunkte). Kandidat: öffentlicher Punkt mit Vorlage, dessen
  Betreff nach Vergabe klingt (``ratssysteme.KANDIDAT``) oder der unter einem Sammelpunkt „Auftragsvergaben“ steht (die Unterpunkte
  heißen oft nur „Beschaffung eines …“, „Dachsanierung …“).
* Vorlage (``vo020``): Sachverhalt und Beschlussvorschlag stehen als HTML-Text darin (``div.docPart``); nur diese Abschnitte zählen
  (sonst stünden Menü und Beratungsfolge im ersten Satz). Die festen Regeln aus ``ratssysteme`` suchen den Auftragnehmer; nur Punkte mit
  Auftragnehmer werden Bekanntmachungen. Das TOP-Protokoll (``to020``) ist ohne Anmeldung nicht sichtbar und wird nicht gelesen.

Sperre (Befund 06.12.2026): Die Systeme antworten nach einigen Dutzend Anfragen mit HTTP 200 und „Zu viele Zugriffe aus Ihrem Netzwerk,
Zugriff temporär gesperrt“ (Bingen nach 22 Anfragen um 16:03 und 6 weiteren um 16:56; im Probelauf trave, bad-bramstedt, bitburgerland).
Daher: höchstens ``BUDGET_JE_SERVER`` Anfragen je Server (``Stelle.gruppe`` = IP-Adresse) und Lauf, Hosts eines Servers nur nacheinander;
die Sperrseite trägt den Host ins Sperrgedächtnis ein (``Abrufer.sperre_melden``, nächste Probe in der folgenden Nacht). Umgangen wird
nichts. Damit die Monatslisten nicht jede Nacht das Budget aufbrauchen, gilt ein abgeschlossener Monat, dessen Sitzungen alle gelesen
sind, als erledigt (Fortschritt ``<host>/monat/JJJJ-MM``) und wird nicht mehr abgerufen.

Quell-ID ``<host>/vo/<VOLFDNR>`` (dieselbe Vorlage in Ausschuss und Rat ist eine Bekanntmachung). Rohdatei: ZIP mit ``eintrag.json``
(Stelle, Sitzung, Punkt) und ``vorlage.html``. Kein Veröffentlichungsdatum: der Sitzungstag ist der Tag des Beschlusses (Volltext).
"""

from __future__ import annotations

import html as html_modul
import io
import json
import re
import time
import zipfile
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from urllib.parse import urljoin, urlsplit

from ausschreibungen.crawler import html_hilfen as h
from ausschreibungen.crawler import kommunal_weblication as wb
from ausschreibungen.crawler import ratssysteme as rs
from ausschreibungen.crawler.basis import Auftrag, Modus, Rohdatei
from ausschreibungen.crawler.http import BotSperre
from ausschreibungen.model.schema import Bekanntmachung

KENNUNG = "ratssysteme-allris"
_V = "vergabebekanntmachung"
START = (2026, 1)  # erster Monat (wie SessionNet: Sitzungen ab Januar 2026)
BUDGET_JE_SERVER = 20  # Anfragen je Server und Lauf (Sperre „Zu viele Zugriffe“, Befund 06.12.2026)
SPERRTEXT = "Zu viele Zugriffe"
MONAT_FERTIG_NACH = timedelta(days=7)  # ein Monat gilt frühestens eine Woche nach seinem Ende als abgeschlossen


@dataclass(frozen=True)
class Stelle:
    host: str
    name: str  # Körperschaft (Auftraggeber)
    land: str
    gruppe: str  # IP-Adresse des Servers (06.12.2026): Budget und Abstand gelten je Server

    @property
    def basis(self) -> str:
        return f"https://{self.host}/public/"


# Die 31 ALLRIS-4-Systeme mit Auftragnehmer im Probelauf der Recherche-Sitzung (``allris-rim-probelauf-systeme.tsv``), sortiert nach
# erwarteten Vergaben im Jahr (Kommentar; kleine Stichproben, große Streuung). Namen ohne Angabe in der Tabelle aus Gremien und
# Tagesordnungen (km = Korntal-Münchingen, ratsinfo-sulzbach = Sulzbach/Saar mit Schnappach). Gruppe = IP-Adresse am 06.12.2026.
STELLEN: tuple[Stelle, ...] = (
    Stelle("www.lauenburgische-seen.sitzung-online.de", "Amt Lauenburgische Seen", "SH", "193.148.165.113"),  # ~152/Jahr
    Stelle("www.haddeby.sitzung-online.de", "Amt Haddeby", "SH", "45.129.41.156"),  # ~108/Jahr
    Stelle("www.vgdiez.sitzung-online.de", "Verbandsgemeinde Diez", "RP", "45.129.41.218"),  # ~96/Jahr
    Stelle("www.bingen.sitzung-online.de", "Stadt Bingen am Rhein", "RP", "45.135.245.187"),  # ~60/Jahr
    Stelle("www.schluechtern.sitzung-online.de", "Stadt Schlüchtern", "HE", "193.148.177.218"),  # ~57/Jahr
    Stelle("www.konz.sitzung-online.de", "Verbandsgemeinde Konz", "RP", "45.129.47.195"),  # ~53/Jahr
    Stelle("www.schwaebischhall.sitzung-online.de", "Landkreis Schwäbisch Hall", "BW", "192.214.161.161"),  # ~52/Jahr
    Stelle("www.schwalbach.sitzung-online.de", "Gemeinde Schwalbach", "SL", "45.129.41.108"),  # ~44/Jahr
    Stelle("www.wesendorf.sitzung-online.de", "Samtgemeinde Wesendorf", "NI", "192.214.170.209"),  # ~40/Jahr
    Stelle("www.amt-leezen.sitzung-online.de", "Amt Leezen", "SH", "45.129.40.245"),  # ~40/Jahr
    Stelle("www.vg-lingenfeld.sitzung-online.de", "Verbandsgemeinde Lingenfeld", "RP", "45.129.42.179"),  # ~38/Jahr
    Stelle("www.groemitz.sitzung-online.de", "Gemeinde Grömitz", "SH", "45.129.47.120"),  # ~36/Jahr
    Stelle("www.amt-schrevenborn.sitzung-online.de", "Amt Schrevenborn", "SH", "45.129.47.209"),  # ~27/Jahr
    Stelle("www.ratsinfo-sulzbach.sitzung-online.de", "Stadt Sulzbach/Saar", "SL", "45.129.46.222"),  # ~22/Jahr
    Stelle("www.bv-pfalz.sitzung-online.de", "Bezirksverband Pfalz", "RP", "45.129.46.110"),  # ~20/Jahr
    Stelle("www.vg-hagenbach.sitzung-online.de", "Verbandsgemeinde Hagenbach", "RP", "45.135.247.163"),  # ~20/Jahr
    Stelle("www.losheim.sitzung-online.de", "Gemeinde Losheim am See", "SL", "45.129.46.110"),  # ~20/Jahr
    Stelle("www.limbach.sitzung-online.de", "Gemeinde Limbach", "BW", "45.129.41.248"),  # ~16/Jahr
    Stelle("www.ostholstein-mitte.sitzung-online.de", "Amt Ostholstein-Mitte", "SH", "45.135.245.85"),  # ~16/Jahr
    Stelle("www.sinn.sitzung-online.de", "Gemeinde Sinn", "HE", "45.129.42.179"),  # ~16/Jahr
    Stelle("www.kreis-germersheim.sitzung-online.de", "Landkreis Germersheim", "RP", "193.148.177.218"),  # ~12/Jahr
    Stelle("www.rodgau.sitzung-online.de", "Stadt Rodgau", "HE", "45.129.46.248"),  # ~12/Jahr
    Stelle("www.km.sitzung-online.de", "Stadt Korntal-Münchingen", "BW", "45.135.247.1"),  # ~8/Jahr
    Stelle("www.langenselbold.sitzung-online.de", "Stadt Langenselbold", "HE", "45.129.40.245"),  # ~8/Jahr
    Stelle("www.bopfingen.sitzung-online.de", "Stadt Bopfingen", "BW", "45.129.41.41"),  # ~8/Jahr
    Stelle("www.gemeinde.fischbachau.sitzung-online.de", "Gemeinde Fischbachau", "BY", "192.214.168.108"),  # ~8/Jahr
    Stelle("www.kreis-badkreuznach.sitzung-online.de", "Landkreis Bad Kreuznach", "RP", "193.148.177.62"),  # ~8/Jahr
    Stelle("www.planegg.sitzung-online.de", "Gemeinde Planegg", "BY", "45.129.47.7"),  # ~8/Jahr
    Stelle("www.regionalverband-braunschweig.sitzung-online.de", "Regionalverband Großraum Braunschweig", "NI", "45.129.40.245"),  # ~8/Jahr
    Stelle("www.amelinghausen.sitzung-online.de", "Samtgemeinde Amelinghausen", "NI", "45.129.47.7"),  # ~4/Jahr
    Stelle("www.lra-mue.sitzung-online.de", "Landkreis Mühldorf a.Inn", "BY", "193.148.177.62"),  # ~4/Jahr
)
NACH_HOST = {s.host: s for s in STELLEN}
QUELL_ID = re.compile(r"^(?P<host>[^/]+)/vo/(?P<nr>\d+)$")


def stelle_der_url(url: str) -> Stelle:
    return NACH_HOST[urlsplit(url).netloc.lower()]


# --- Monatsliste -------------------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Sitzung:
    silfdnr: str
    tag: date
    gremium: str


def monats_url(stelle: Stelle, jahr: int, monat: int) -> str:
    return f"{stelle.basis}si010?MM={monat}&YY={jahr}"


LAZY = re.compile(r'"u":"\./(si010\?\d+-\d+\.0-&[^"]*)"')
LINK = re.compile(r"<a\b([^>]*)>(.*?)</a\s*>", re.S | re.I)


def lazy_url(roh: bytes, url: str) -> str | None:
    """Adresse des Ajax-Nachladens der Sitzungen (``Wicket.Timer`` der Monatsseite)."""
    m = LAZY.search(roh.decode("utf-8", "replace"))
    return urljoin(url, html_modul.unescape(m.group(1))) if m else None


def ajax_kopf(monatsurl: str) -> dict[str, str]:
    return {"Wicket-Ajax": "true", "Wicket-Ajax-BaseURL": monatsurl.rsplit("/", 1)[-1], "X-Requested-With": "XMLHttpRequest"}


def _attr(attribute: str, name: str) -> str | None:
    m = re.search(rf'\b{name}="([^"]*)"', attribute)
    return html_modul.unescape(m.group(1)) if m else None


def sitzungen(roh: bytes) -> list[Sitzung]:
    """Sitzungen der nachgeladenen Monatsliste: Link ``to010?SILFDNR=N`` mit Tooltip „ am Di., 03.11.2026 um 18:00 Uhr.“"""
    aus: dict[str, Sitzung] = {}
    for attribute, text in LINK.findall(roh.decode("utf-8", "replace")):
        ziel = _attr(attribute, "href") or ""
        m = re.search(r"to010\?SILFDNR=(\d+)", ziel)
        tag = re.search(r"(\d{2})\.(\d{2})\.(\d{4})", _attr(attribute, "data-simpletooltip-text") or "")
        if m and tag:
            aus.setdefault(m.group(1), Sitzung(m.group(1), date(int(tag.group(3)), int(tag.group(2)), int(tag.group(1))), rs._text(text)))
    return list(aus.values())


# --- Tagesordnung ------------------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Punkt:
    nummer: str  # „Ö 4.1“
    titel: str
    oeffentlich: bool
    tt_id: str | None = None
    eltern_id: str | None = None
    volfdnr: str | None = None
    vo_url: str | None = None
    vo_nr: str | None = None  # Vorlagen-Nummer der Kommune („1219/2026/10“)


ZEILE = re.compile(r"<tr\b([^>]*)>(.*?)</tr\s*>", re.S | re.I)


def _zelle(zeile: str, klasse: str) -> str | None:
    m = re.search(rf'<td\b[^>]*class="{klasse}\b[^"]*"[^>]*>(.*?)</td\s*>', zeile, re.S | re.I)
    return m.group(1) if m else None


def punkte(roh: bytes, url: str) -> list[Punkt]:
    """Tagesordnung (``to010``): je ``<tr>`` mit Zelle ``tonr`` ein Punkt."""
    aus = []
    for attribute, zeile in ZEILE.findall(roh.decode("utf-8", "replace")):
        nr = _zelle(zeile, "tonr")
        nummer = rs._text(nr) if nr is not None else ""
        if not nummer:
            continue
        titel = rs._text(_zelle(zeile, "tobetreff") or "")
        volfdnr = vo_url = vo_nr = None
        for a, t in LINK.findall(_zelle(zeile, "tovonr") or ""):
            ziel = _attr(a, "href") or ""
            if m := re.search(r"vo020\?VOLFDNR=(\d+)", ziel):
                volfdnr, vo_url, vo_nr = m.group(1), urljoin(url, ziel), rs._text(t) or None
                break
        aus.append(Punkt(nummer, titel, nummer.upper().startswith("Ö"), _attr(attribute, "data-tt-id"), _attr(attribute, "data-tt-parent-id"),
                         volfdnr, vo_url, vo_nr))
    return aus


# Sammelpunkte (Probelauf: Bingen „Ö 4 Auftragsvergaben“ mit 4.1, 4.2 …): kurzer Betreff, nur der Sammelbegriff
SAMMEL = re.compile(r"^(?:auftragsvergaben?|vergaben|vergabe von aufträgen|vergabeangelegenheiten|auftragsvergaben und beschaffungen|"
                    r"vergaben und beschaffungen|beschaffungen und vergaben)\b", re.I)


def ist_sammelpunkt(p: Punkt) -> bool:
    return bool(SAMMEL.match(p.titel)) and len(p.titel) < 80


def kandidaten(ps: Iterable[Punkt]) -> list[tuple[Punkt, str | None]]:
    """Öffentliche Punkte mit Vorlage, deren Betreff nach Vergabe klingt oder die unter einem Sammelpunkt stehen; dazu der Betreff
    des Sammelpunkts (None ohne)."""
    ps = list(ps)
    sammel = {p.tt_id: p.titel for p in ps if p.tt_id and ist_sammelpunkt(p)}
    aus = []
    for p in ps:
        if not (p.oeffentlich and p.volfdnr):
            continue
        eltern = sammel.get(p.eltern_id) if p.eltern_id else None
        vergabe = bool(rs.KANDIDAT.search(p.titel)) and not rs.KEIN_KANDIDAT.search(p.titel)
        if vergabe or (eltern and not rs.KEIN_KANDIDAT.search(p.titel)):
            aus.append((p, eltern))
    return aus


# --- Vorlage -----------------------------------------------------------------------------------------------------------


def _bloecke(seite: str, klasse: str) -> list[str]:
    """Inhalt aller ``<div class="…klasse…">`` (geschachtelte ``div`` mitgezählt)."""
    aus = []
    for m in re.finditer(rf'<div\b[^>]*class="[^"]*\b{klasse}\b[^"]*"[^>]*>', seite):
        tiefe, pos = 1, m.end()
        for t in re.finditer(r"<(/?)div\b[^>]*>", seite[m.end():]):
            tiefe += -1 if t.group(1) else 1
            if tiefe == 0:
                aus.append(seite[m.end():m.end() + t.start()])
                pos = -1
                break
        if pos != -1:
            aus.append(seite[m.end():])
    return aus


# Befund 17.12.2026 (ratssysteme-allris 155237, Groß Grönau: „an die Fa. Kemp, Groß Grö nau, mit einer Auftragssumme in Hö he von 1
# 96.170,62 €“ → Auftragnehmer „Kemp, Groß Grö“ ohne Betrag): Word-Ausgaben trennen Wörter in mehrere ``<span>`` („Gr<span>ö</span>
# <span>nau</span>“ als „…Grö</span><span>nau…“). Inline-Elemente trennen kein Wort, nur Block-Elemente werden Leerraum
_INLINE = re.compile(r"(?i)</?(?:span|a|b|i|u|em|strong|font|sup|sub|small|big|mark|abbr|s|strike|ins|del|o:p)\b[^>]*>")


def _absaetze(block: str) -> str:
    t = re.sub(r"(?is)<(script|style)\b.*?</\1>", " ", block)
    t = re.sub(r"(?i)<(?:br|/p|/div|/tr|/h\d|/li)\b[^>]*>", "\n", t)
    t = _INLINE.sub("", t)
    t = html_modul.unescape(re.sub(r"<[^>]+>", " ", t))
    return "\n".join(z for z in (h.norm(x) for x in t.split("\n")) if z)


@dataclass(frozen=True)
class Vorlage:
    art_nr: str | None  # „Beschlussvorlage - 1219/2026/10“
    betreff: str | None
    oeffentlich: bool
    text: str  # Sachverhalt, Beschlussvorschlag … (div.docPart)


def vorlage(roh: bytes) -> Vorlage:
    seite = roh.decode("utf-8", "replace")
    kopf = re.search(r'<h1\b[^>]*class="title"[^>]*>(.*?)</h1>', seite, re.S)
    betreff = re.search(r'<span\b[^>]*id="vobetreff"[^>]*>(.*?)</span>', seite, re.S)
    status = re.search(r'<span\b[^>]*id="vostatus"[^>]*>(.*?)</span>', seite, re.S)
    text = "\n\n".join(t for t in (_absaetze(b) for b in _bloecke(seite, "docPart")) if t)
    return Vorlage(rs._text(kopf.group(1)) or None if kopf else None,
                   " ".join(_absaetze(betreff.group(1)).split("\n")) or None if betreff else None,
                   not status or rs._text(status.group(1)).lower().startswith("öffentlich"), text)


def regel_titel(titel: str, eltern: str | None) -> str:
    """Betreff für die Regeln: unter einem Sammelpunkt mit dessen Betreff davor („Auftragsvergaben: Dachsanierung …“)."""
    return f"{eltern}: {titel}" if eltern else titel


# Fachwörter mit „Vergabe“, die keine Vergabe ausdrücken (Probelauf Groß Grönau: „… die Vergabevermerke vom Ingenieurbüro PROKOM
# vorliegen werden“ – das Planungsbüro wurde zum Auftragnehmer). „Vergabevorschlag“/„-empfehlung“ bleiben: dort steht oft der Bieter.
_FACHWORT = re.compile(r"\w*vergabe(?:vermerk|unterlage|verfahren|stelle|recht|ordnung|kammer|plattform|portal|kriterien|richtlinie)\w*|"
                       r"vergaberechtlich\w*", re.I)


# … außer der Satz nennt den Bestbieter (Schwalbach: „… durch die zentrale Vergabestelle Saarlouis …, hat die Firma Baggerbetrieb
# Hagenburg, Überherrn, das wirtschaftlichste Angebot abgegeben“ – in der Datenbank als Vergabe bestätigt)
_BESTBIETER = re.compile(r"wirtschaftlichst|günstigst|annehmbarst", re.I)


def auftragnehmer(text: str, titel: str) -> list[rs.Ergebnis]:
    """Die Regeln aus ``ratssysteme`` (``alle_auftragnehmer``), ohne Sätze, deren einziges Vergabe-Wort ein Fachwort ist."""
    return [e for e in rs.alle_auftragnehmer(text, titel) if rs.VERB.search(_FACHWORT.sub(" ", e.satz)) or _BESTBIETER.search(e.satz)]


# --- Rohdatei ----------------------------------------------------------------------------------------------------------


def buendel(meta: dict, vorlage_html: bytes) -> bytes:
    puffer = io.BytesIO()
    with zipfile.ZipFile(puffer, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("eintrag.json", json.dumps(meta, ensure_ascii=False, sort_keys=True, indent=1))
        z.writestr("vorlage.html", vorlage_html)
    return puffer.getvalue()


def entbuendeln(roh: bytes) -> tuple[dict, bytes]:
    with zipfile.ZipFile(io.BytesIO(roh)) as z:
        return json.loads(z.read("eintrag.json")), z.read("vorlage.html")


# --- Parser ------------------------------------------------------------------------------------------------------------


def bekanntmachung_aus_datei(rohdaten: bytes, abgerufen_am: datetime, veroeffentlicht_am: datetime | None = None, **_) -> Bekanntmachung:
    meta, roh = entbuendeln(rohdaten)
    stelle = NACH_HOST.get(meta["host"])
    if stelle is None:
        raise ValueError(f"{KENNUNG}: {meta['host']} ist keine angebundene Stelle")
    v = vorlage(roh)
    if not v.oeffentlich:
        raise ValueError(f"{KENNUNG}: {meta['quell_id']} ist keine öffentliche Vorlage")
    titel = v.betreff or meta.get("titel") or ""
    alle = auftragnehmer(v.text, regel_titel(meta.get("titel") or titel, meta.get("eltern")))
    if not alle:
        raise ValueError(f"{KENNUNG}: {meta['quell_id']} ohne Auftragnehmer im Beschluss(vorschlag)")
    e = alle[0]
    kopf = [f"Beauftragtes Unternehmen: {x.auftragnehmer}" + (f", {x.ort}" if x.ort else "") for x in alle]
    kopf += [f"Beschluss: {s}" for s in dict.fromkeys(x.satz for x in alle)]
    if meta.get("sitzung"):
        kopf.append(f"Sitzung: {meta['gremium']} am {date.fromisoformat(meta['sitzung']).strftime('%d.%m.%Y')}, Tagesordnungspunkt {meta['nummer']}"
                    + (f" (unter „{meta['eltern']}“)" if meta.get("eltern") else ""))
    if v.art_nr:
        kopf.append(f"Vorlage: {v.art_nr}")
    volltext = "\n".join(kopf) + ("\n\n" + v.text if v.text else "")
    ordnung = h.vergabeordnung(rs.fliesstext(v.text)[:3000])
    return h.bekanntmachung(
        rohdaten,
        quelle=KENNUNG,
        quell_id=meta["quell_id"],
        quell_url=meta.get("vo_url") or f"{stelle.basis}vo020?VOLFDNR={meta['quell_id'].rsplit('/', 1)[-1]}",
        abgerufen_am=abgerufen_am,
        bekanntmachungsart=_V,
        titel=titel,
        auftraggeber_name=stelle.name,
        referenznummer=meta.get("vo_nr") or (v.art_nr.rsplit(" - ", 1)[-1] if v.art_nr and " - " in v.art_nr else None),
        vergabeordnung=ordnung,
        auftragsart=wb._auftragsart(ordnung, titel, e.satz),
        auftragswert=e.betrag if len(alle) == 1 else None,  # mehrere Aufträge: kein gemeinsamer Wert
        veroeffentlicht_am=None,  # Sitzungstag = Beschluss, keine Veröffentlichung (steht im Volltext)
        volltext=volltext,
        volltext_quelle="seite",
        bundesland=stelle.land,
        land="DE",
    )


# --- Adapter -----------------------------------------------------------------------------------------------------------


def _monate(bis: date) -> list[tuple[int, int]]:
    j, m = START
    aus = []
    while (j, m) <= (bis.year, bis.month):
        aus.append((j, m))
        j, m = (j + 1, 1) if m == 12 else (j, m + 1)
    return aus


def monat_schluessel(stelle: Stelle, jahr: int, monat: int) -> str:
    return f"{stelle.host}/monat/{jahr:04d}-{monat:02d}"


def monat_abgeschlossen(jahr: int, monat: int, heute: date) -> bool:
    ende = date(jahr + (monat == 12), monat % 12 + 1, 1)  # erster Tag des Folgemonats
    return heute >= ende + MONAT_FERTIG_NACH


class AllrisAdapter(h.ListenAdapter):
    """Monat → Sitzungen (Auftrag je Sitzung) → Vergabe-Vorlagen mit Auftragnehmer (je Vorlage eine Rohdatei); Budget je Server."""

    kennung = KENNUNG
    datei_endung = "zip"
    liste_sortiert = False
    abschnitte_einzeln = True
    leer_ist_fertig = True  # eine Sitzung ohne Vergabe ist gelesen und erledigt

    def __init__(self, *a, **k) -> None:
        super().__init__(*a, **k)
        self._gruppe_zuletzt: dict[str, float] = {}
        self._abrufe: dict[str, int] = {}  # Server → Anfragen in diesem Lauf
        self._gesperrt: set[str] = set()  # Hosts, die in diesem Lauf gesperrt sind
        self._gesehen: set[str] = set()
        self._status = None
        self._fertig: set[str] = set()

    # Abruf ------------------------------------------------------------------------------------------------------------

    def budget_frei(self, stelle: Stelle, reserve: int = 0) -> bool:
        return stelle.host not in self._gesperrt and self._abrufe.get(stelle.gruppe, 0) + reserve < BUDGET_JE_SERVER

    def _get(self, url: str, **kwargs):
        """Abruf über den Abrufer (Abstand je Host); zusätzlich Abstand über alle Hosts desselben Servers, Zählung fürs Budget und
        Erkennung der Sperrseite (HTTP 200 mit „Zu viele Zugriffe …“)."""
        stelle = stelle_der_url(url)
        if stelle.host in self._gesperrt:
            raise BotSperre(f"{stelle.host}: in diesem Lauf gesperrt, kein Abruf")
        uhr = getattr(self.abrufer, "uhr", time.monotonic)
        rest = self.abrufer.mindestabstand - (uhr() - self._gruppe_zuletzt.get(stelle.gruppe, -1e9))
        if rest > 0:
            getattr(self.abrufer, "schlafen", time.sleep)(rest)
        self._gruppe_zuletzt[stelle.gruppe] = uhr()
        self._abrufe[stelle.gruppe] = self._abrufe.get(stelle.gruppe, 0) + 1
        try:
            antwort = self.abrufer.get(url, **kwargs)
        except BotSperre:  # Sperrgedächtnis: Host gesperrt bis zur nächsten Probe
            self._gesperrt.add(stelle.host)
            raise
        if antwort.status_code == 200 and SPERRTEXT in antwort.content.decode("utf-8", "replace"):
            self._gesperrt.add(stelle.host)
            grund = "ALLRIS: „Zu viele Zugriffe aus Ihrem Netzwerk, Zugriff temporär gesperrt“ (HTTP 200)"
            melden = getattr(self.abrufer, "sperre_melden", None)
            if melden is not None:
                melden(url, grund)  # trägt ins Sperrgedächtnis ein und wirft BotSperre
            raise BotSperre(f"{url}: {grund}, keine Umgehung")
        return antwort

    # Liste ------------------------------------------------------------------------------------------------------------

    def abschnitte(self) -> Iterable[str | None]:
        # Monat für Monat über alle Stellen (älteste zuerst): der Rückstand wird über mehrere Nächte abgearbeitet
        return [monats_url(s, j, m) for j, m in _monate(h.heute_berlin()) for s in STELLEN]

    def seiten(self, abschnitt: str | None, modus: Modus, seit: date | None) -> Iterator[list[h.Eintrag]]:
        stelle = stelle_der_url(abschnitt)
        jahr, monat = int(re.search(r"YY=(\d+)", abschnitt).group(1)), int(re.search(r"MM=(\d+)", abschnitt).group(1))
        schluessel = monat_schluessel(stelle, jahr, monat)
        if schluessel in self._fertig or not self.budget_frei(stelle, reserve=2):
            yield []  # erledigt bzw. Budget des Servers für diesen Lauf aufgebraucht oder Host gesperrt
            return
        antwort = self._get(abschnitt)
        h.antwort_pruefen(antwort, f"Monat {abschnitt}")
        nachladen = lazy_url(antwort.content, abschnitt)
        if nachladen is None:
            raise RuntimeError(f"Monat {abschnitt}: kein Nachladen der Sitzungen gefunden (Seite umgebaut?)")
        antwort = self._get(nachladen, headers=ajax_kopf(abschnitt))
        h.antwort_pruefen(antwort, f"Sitzungen {abschnitt}")
        heute = h.heute_berlin()
        vergangen = [s for s in sitzungen(antwort.content) if s.tag < heute]
        if self._status is not None and monat_abgeschlossen(jahr, monat, heute) and all(
                f"{stelle.host}/si/{s.silfdnr}" in self._fertig for s in vergangen):
            self._status.fortschritt_setzen(self.kennung, schluessel, "fertig", 0)
            self._fertig.add(schluessel)
        yield [h.Eintrag(schluessel=f"{stelle.host}/si/{s.silfdnr}",
                         daten={"host": stelle.host, "silfdnr": s.silfdnr, "tag": s.tag.isoformat(), "gremium": s.gremium,
                                "url": f"{stelle.basis}to010?SILFDNR={s.silfdnr}", "quell_id_aus_detail": True})
               for s in vergangen]

    def list(self, status, modus, seit=None) -> Iterator[Auftrag]:
        self._status = status
        self._fertig = set(status.fertige_schluessel(self.kennung))
        self._gesehen = set(status.quell_ids((self.kennung,)))
        for auftrag in super().list(status, modus, seit):
            # Sitzung nur, solange der Server noch Budget für Tagesordnung und einige Vorlagen hat; der Rest folgt im nächsten Lauf
            if self.budget_frei(NACH_HOST[auftrag.daten["host"]], reserve=3):
                yield auftrag

    # Abruf je Sitzung -------------------------------------------------------------------------------------------------

    def fetch(self, auftrag: Auftrag) -> list[Rohdatei]:
        d = auftrag.daten
        stelle = NACH_HOST[d["host"]]
        antwort = self._get(d["url"])
        h.antwort_pruefen(antwort, f"Sitzung {auftrag.schluessel}")
        aus = []
        for p, eltern in kandidaten(punkte(antwort.content, d["url"])):
            qid = f"{stelle.host}/vo/{p.volfdnr}"
            if qid in self._gesehen:
                continue
            a = self._get(p.vo_url)
            h.antwort_pruefen(a, f"Vorlage {qid}")
            self._gesehen.add(qid)
            v = vorlage(a.content)
            if not v.oeffentlich or not auftragnehmer(v.text, regel_titel(p.titel, eltern)):
                continue  # kein Auftragnehmer im Beschluss(vorschlag): keine Bekanntmachung
            meta = {"quell_id": qid, "host": stelle.host, "titel": p.titel, "eltern": eltern, "nummer": p.nummer, "vo_nr": p.vo_nr,
                    "vo_url": p.vo_url, "sitzung": d["tag"], "gremium": d["gremium"], "sitzung_url": d["url"]}
            aus.append(Rohdatei(quell_id=qid, version=1, inhalt=buendel(meta, a.content), dateiname=self.dateiname(qid),
                                quell_url=p.vo_url, tag=date.fromisoformat(d["tag"])))
        return aus

    def detail(self, eintrag: h.Eintrag) -> tuple[bytes, str, str]:  # pragma: no cover - fetch ist überschrieben
        raise NotImplementedError

    def einzel_url(self, qid: str, version: int | None = None) -> str:
        m = QUELL_ID.match(qid)
        if m is None:
            raise ValueError(f"{KENNUNG}: Quell-ID {qid!r} unbekannter Form")
        return f"{NACH_HOST[m['host']].basis}vo020?VOLFDNR={m['nr']}"

    def einzel_laden(self, qid: str, version: int | None = None) -> tuple[bytes, str]:
        """Golden-Prüfung: eine Anfrage (die Vorlage); ohne Sitzung, Regeln mit dem Betreff der Vorlage."""
        url = self.einzel_url(qid, version)
        antwort = self._get(url)
        h.antwort_pruefen(antwort, f"Vorlage {qid}")
        meta = {"quell_id": qid, "host": QUELL_ID.match(qid)["host"], "titel": vorlage(antwort.content).betreff, "vo_url": url}
        return buendel(meta, antwort.content), url

    def gesamtzahl(self) -> tuple[int, str, int]:
        return 0, f"Ratssysteme (ALLRIS 4), {len(STELLEN)} Systeme: keine Gesamtzahl (Vergaben nur über die Tagesordnungen)", 0

    @classmethod
    def parse(cls, rohdaten: bytes, abgerufen_am: datetime, quell_url: str, **kwargs) -> Bekanntmachung:
        return bekanntmachung_aus_datei(rohdaten, abgerufen_am, kwargs.get("veroeffentlicht_am"))
