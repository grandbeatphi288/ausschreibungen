"""Vergabeseiten von Kommunen auf dem CMS Weblication, Welle 9h (15.11.2026): ``kommunal-weblication``.

Befund 15.11.2026 (Generator-Abgleich des Kommunal-Scans, ``scan_results.jsonl``): 84 Einheiten melden Weblication
(NRW 34, BW 19, BY 10, HE 9, NI 5, RLP 3, SN 2, MV 1, SH 1). Anders als cEasy und die dvv-Mastertemplates hat
Weblication kein Vergabemodul; jede Kommune baut ihre Seiten aus den allgemeinen Listen-Bausteinen
(``div.elementList`` mit ``id="list_<hash>"``, je Eintrag ``li.listEntry``). Brauchbar sind acht Stellen, deren
Listen einen Eintrag je Vergabe führen; ihre Einträge folgen drei Mustern, die der Adapter je Eintrag erkennt:

* **Detailseite** (Landkreis Emsland, Stadt Peine): ``div.listEntryInner[data-url]`` verweist auf eine eigene Seite
  derselben Site; Listentitel ist die Verfahrensart („Öffentliche Ausschreibung nach UVgO“), die Beschreibung der
  Gegenstand. Der Text steht in ``#blockContentInner`` (ohne die Teaser- und Kontaktabschnitte am Fuß): bei Peine
  als beschriftete Angaben nach VOB/UVgO-Muster (a) Vergabestelle … m) Zuschlagskriterien bzw. Auftraggeber, Art
  und Umfang, Zeitraum, Auftragnehmer), bei Emsland als Freitext mit Datum in ``p.subline``.
* **Beschrifteter Eintrag** (Gemeinde Kronau, ältere Weblication-Fassung): ``<p>Vergabegegenstand: …</p>``,
  Vergabeart, Auftraggeber, Veröffentlichungsdatum, Auftragnehmer; ``onclick="wOpenURL('…/data/<n>.php')"``
  öffnet eine Datenseite, die den Pfad des Ausschreibungs-PDFs nennt. 10 je Seite, weitere mit
  ``?pageId<hash>=n``.
* **PDF-Liste** (Mühlacker, Pfullendorf, Verbandsgemeinde Alzey-Land, Landkreis Mainz-Bingen): je Eintrag nur Titel
  (bei Pfullendorf nur der Dateiname) und Link auf ein PDF unter ``…-wAssets/docs/…``, ohne Datum. Die PDFs sind
  Formblätter, deren Aufbau je Stelle wechselt (Mühlacker: Feldwerte stehen im Text hinter allen Beschriftungen);
  Felder werden deshalb nicht aus dem PDF gelesen. Das PDF ist Begleitdatei und damit Volltext und Leistungstext.

Rohdatei ist ein ZIP wie bei ``deutsche-evergabe``: ``seite.url`` (Adresse der Listenseite, aus der der Eintrag
stammt; sie bestimmt Stelle und Rubrik), ``eintrag.html`` (das ``<li>`` byte-genau aus der Listenseite) und, wo es
eine gibt, ``bekanntmachung.html`` (die Detail- bzw. Datenseite unverändert). Quell-ID ist ``<host><Pfad>`` der
Detailseite bzw. des PDFs (``peine.de/de/wirtschaft/…/Lieferung-Feuerwehrequipment.php``,
``muehlacker.de/stadt-wAssets/docs/…/v_1b_….pdf``).

Bekanntmachungsart: eine reine Rubrik (Peine „Ex-post-Transparenz“, Mühlacker „Beabsichtigte Vergabeverfahren“) legt
sie fest, sonst wie bei ``kommunal-ceasy-bw`` aus Titel und Text. Mainz-Bingen mischt auf beiden Seiten Vergaben mit
Sitzungs-, Satzungs- und Wahlbekanntmachungen: dort zählen nur die genannten Listen und in gemischten Listen nur
Einträge, deren Titel eine Vergabe nennt. Fehlt eine konfigurierte Liste, bricht der Abruf ab (Seite umgebaut).

robots.txt (15.11.2026): kein Crawl-delay, gesperrt nur Such- und Verwaltungspfade; Emsland und Mühlacker ohne
robots.txt (404). Mindestabstand 5 s (Testphase). Probelauf 15.11.2026: 14 Vergabeseiten, 132 Einträge, 115 PDFs,
ohne Fehler.
"""

from __future__ import annotations

import io
import re
import zipfile
from collections.abc import Iterable, Iterator
from copy import deepcopy
from dataclasses import dataclass, field, replace
from datetime import date, datetime
from urllib.parse import unquote, urljoin, urlsplit

from ausschreibungen.crawler import begleit
from ausschreibungen.crawler import html_hilfen as h
from ausschreibungen.crawler import kommunal_ceasy as kc
from ausschreibungen.crawler import kommunal_dvv as kd
from ausschreibungen.crawler.basis import Modus
from ausschreibungen.model.schema import Adresse, Bekanntmachung

KENNUNG = "kommunal-weblication"
ZIP_ZEIT = (2026, 1, 1, 0, 0, 0)
MAX_SEITEN = 15  # Blättern je Listenseite (Kronau: 7 Seiten zu 10)


@dataclass(frozen=True)
class Liste:
    pfad: str
    art: str | None = None  # reine Rubrik: Art fest; None = Art je Eintrag
    ids: tuple[str, ...] = ()  # nur diese Listen-Elemente (leer: alle Listen der Seite)
    gefiltert: tuple[str, ...] = ()  # gemischte Listen: nur Einträge, deren Titel eine Vergabe nennt
    # Welle 14 (Worms: Rubriken A/B/C als Listen-Bausteine einer Seite, Dateien in den Ordnern ``2026``, ``B2``, ``C1``):
    # (Regex auf die Adresse des Eintrags, Art), erster Treffer gilt; ``titel_muster``: nur Einträge, deren Listentitel
    # passt (Worms „Nr. 43-2026“; der Lageplan in derselben Liste fällt weg)
    art_muster: tuple[tuple[str, str], ...] = ()
    titel_muster: str | None = None


@dataclass(frozen=True)
class Stelle:
    host: str  # ohne „www.“, Teil der Quell-ID
    name: str  # Auftraggeberin, wenn der Eintrag keinen Auftraggeber nennt
    land: str  # Bundesland (Kürzel)
    listen: tuple[Liste, ...]
    www: bool = True

    @property
    def basis(self) -> str:
        return f"https://www.{self.host}" if self.www else f"https://{self.host}"


STELLEN: tuple[Stelle, ...] = (
    Stelle("emsland.de", "Landkreis Emsland", "NI", (Liste("/de/buerger-und-behoerde/fb30/Ausschreibungen.php"),), www=False),
    Stelle("peine.de", "Stadt Peine", "NI", (
        Liste("/de/wirtschaft/wirtschaftsstandort/ausschreibungen/bekanntmachungen/", "auftragsbekanntmachung"),
        Liste("/de/wirtschaft/wirtschaftsstandort/ausschreibungen/ex_post_transparenz/", "vergabebekanntmachung"),
        Liste("/de/wirtschaft/wirtschaftsstandort/ausschreibungen/ex_ante_transparenz/", "vorinformation"),
    )),
    Stelle("kronau.de", "Gemeinde Kronau", "BW", (
        Liste("/web/wirtschaft/ausschreibungen/"),
        Liste("/web/wirtschaft/ausschreibungen/Vergangene-Ausschreibungen.php"),
    )),
    Stelle("muehlacker.de", "Stadt Mühlacker", "BW", (
        Liste("/stadt/bauen-wirtschaft-verkehr/wirtschaft/ausschreibungen/aktuelle-ausschreibungen.php", "auftragsbekanntmachung"),
        Liste("/stadt/bauen-wirtschaft-verkehr/wirtschaft/ausschreibungen/beabsichtigte-vergabeverfahren.php", "vorinformation"),
        Liste("/stadt/bauen-wirtschaft-verkehr/wirtschaft/ausschreibungen/vergebene-auftraege.php", "vergabebekanntmachung"),
    )),
    Stelle("pfullendorf.de", "Stadt Pfullendorf", "BW", (
        Liste("/stadt/rathaus/bauausschreibungen/erteilte-auftraege/", "vergabebekanntmachung"),
    )),
    Stelle("alzey-land.de", "Verbandsgemeinde Alzey-Land", "RP", (
        Liste("/vg/rathaus-buergerservice/ausschreibungen.php", "auftragsbekanntmachung"),
        Liste("/vg/rathaus-buergerservice/vergebene-auftraege.php", "vergabebekanntmachung"),
    )),
    Stelle("mainz-bingen.de", "Landkreis Mainz-Bingen", "RP", (
        Liste("/de/Politik-Verwaltung/oeffentliche-Ausschreibungen-Finanzen/", ids=("list_e3ba0824",), gefiltert=("list_e3ba0824",)),
        Liste("/de/Politik-Verwaltung/oeffentliche-Ausschreibungen-Finanzen/archiv.php", ids=("list_dae8c282", "list_78497b96"),
              gefiltert=("list_78497b96",)),
    )),
    # Welle 14 (17.11.2026, Fundort Beschafferprofil im Datenservice): eine Seite mit den Rubriken A) Öffentliche
    # Ausschreibungen, B) Vorinformation nach VOB/A, C) Bekanntmachung Auftragsvergaben; die Rubrik zeigt der Ordner der Datei
    Stelle("worms.de", "Stadt Worms", "RP", (
        Liste("/neu-de/zukunft-gestalten/planen-und-bauen/ausschreibungen/index.php", titel_muster=r"^(?:Nr\.?\s*)?\d+-\d{4}",
              art_muster=((r"/ausschreibungen/B\d/", "vorinformation"), (r"/ausschreibungen/C\d/", "vergabebekanntmachung"),
                          (r".", "auftragsbekanntmachung"))),
    )),
    # 25.11.2026 (Zweckverbands-Nachlese mit Sitemap): vergebene Aufträge nach § 30 UVgO bzw. VOB als Detailseiten.
    # Verband Region Südlicher Oberrhein (vrso.de, Kanonisch region-suedlicher-oberrhein.de; abgerufen wird vrso.de)
    Stelle("vrso.de", "Verband Region Südlicher Oberrhein", "BW", (
        Liste("/de/verband/vergebene-auftraege/", "vergabebekanntmachung"),
    )),
    # Zweckverband Ammertal-Schönbuchgruppe: Vergaben als Nachrichtenliste auf der Verbandsseite (``/de/asg/``, dort auch
    # Mitgliedsgemeinden, Satzungen und Geschäftsberichte als Listen; nur der Baustein mit den Vergaben zählt)
    Stelle("asg-wasser.de", "Zweckverband Ammertal-Schönbuchgruppe", "BW", (
        Liste("/de/asg/", "vergabebekanntmachung", ids=("list_b9df53ac",)),
    )),
)
NACH_HOST = {s.host: s for s in STELLEN}

# Listen-Bausteine ohne Einträge je Vergabe (Bildergalerie, Banner)
LISTE_FREMD = re.compile(r"elementList-(?:gallery|bannerSlider)", re.I)
# gemischte Listen (Mainz-Bingen): Titel nennt eine Vergabe
VERGABE_EINTRAG = re.compile(
    r"vergebene[nr]?\s+auftr|auftragsbekanntmachung|ausschreibung|\b(?:auftrags)?vergabe\b|\bUVgO\b|\bVOB\b|\bVgV\b|§\s*(?:20|28|30)\b", re.I)
LABEL = re.compile(r"^([^:]{3,60}?)\s*:\s*(.*)$")
UNTERLAGEN = re.compile(r"subreport|vergabe24\.de|dtvp\.de|vergabe\.niedersachsen|vergabe\.|evergabe|vergabemarktplatz", re.I)
# Emsland: „… (Angebotsfrist: 25.11.2026)“, „… (Angebotsfrist: 25.11.2026, 10:00 Uhr)“
FRIST_TITEL = re.compile(r"\s*\(\s*Angebotsfrist\s*:?\s*(\d{1,2}\.\d{1,2}\.\d{4}[^)]*)\)\s*$", re.I)
TED_LINK = re.compile(r"ted\.europa\.eu/\S*?(\d{5,8}-\d{4})\b")
PRIVAT = re.compile(r"[-]")  # Symbolschrift-Aufzählungszeichen (Emsland: U+F0D8)
NUR_NUMMER = re.compile(r"^(?:Nr\.?\s*)?\d+-\d{4}(?:-EU)?$")  # Welle 14, Worms
BIS_DATUM = re.compile(r"\bbis\s+(?:zum\s+)?(\d{1,2}\.\d{1,2}\.\d{4})\s*$", re.I)
# Emsland: „3093-2026_73 Gehölzbeseitigung …“, „3093-VMS-2026-062-Neubau …“
NUMMER_TITEL = re.compile(r"^(\d{3,4}-(?:[A-Z]{2,5}-)?\d{4}[-_]\d{2,3}[a-z]?)\b[\s-]*")
NUMMER_TEXT = re.compile(r"Vergabe-?\s*(?:nummer|nr\.?)\s*:?\s*([A-Za-z0-9][\w/.\-]*\d[\w/.\-]*)", re.I)


def host_kurz(url: str) -> str:
    return urlsplit(url).netloc.lower().removeprefix("www.")


def quell_id(url: str) -> str:
    return f"{host_kurz(url)}{urlsplit(url).path}"


def stelle_und_liste(seiten_url: str) -> tuple[Stelle, Liste]:
    stelle = NACH_HOST.get(host_kurz(seiten_url))
    pfad = urlsplit(seiten_url).path
    liste = next((l for l in stelle.listen if l.pfad == pfad), None) if stelle else None
    if stelle is None or liste is None:
        raise ValueError(f"{KENNUNG}: {seiten_url} ist keine angebundene Vergabeseite")
    return stelle, liste


def zerlegen(qid: str) -> tuple[Stelle, str]:
    host, _, pfad = qid.partition("/")
    if host not in NACH_HOST or not pfad:
        raise LookupError(f"{qid}: keine Quell-ID von {KENNUNG} (<host>/<Pfad>)")
    return NACH_HOST[host], "/" + pfad


# --- Rohdatei (ZIP) -----------------------------------------------------------------------------


def buendel(seiten_url: str, eintrag: bytes, seite: bytes | None) -> bytes:
    puffer = io.BytesIO()
    with zipfile.ZipFile(puffer, "w", zipfile.ZIP_DEFLATED) as archiv:
        teile = [("seite.url", seiten_url.encode("utf-8")), ("eintrag.html", eintrag)]
        if seite is not None:
            teile.append(("bekanntmachung.html", seite))
        for name, inhalt in teile:
            info = zipfile.ZipInfo(name, date_time=ZIP_ZEIT)
            info.compress_type = zipfile.ZIP_DEFLATED
            archiv.writestr(info, inhalt)
    return puffer.getvalue()


def entbuendeln(rohdaten: bytes) -> tuple[str, bytes, bytes | None]:
    try:
        with zipfile.ZipFile(io.BytesIO(rohdaten)) as archiv:
            namen = set(archiv.namelist())
            if not {"seite.url", "eintrag.html"} <= namen:
                raise ValueError(f"{KENNUNG}: ZIP ohne seite.url/eintrag.html")
            seite = archiv.read("bekanntmachung.html") if "bekanntmachung.html" in namen else None
            return archiv.read("seite.url").decode("utf-8"), archiv.read("eintrag.html"), seite
    except zipfile.BadZipFile as fehler:
        raise ValueError(f"{KENNUNG}: Rohdatei ist kein ZIP") from fehler


# --- Listenseite --------------------------------------------------------------------------------

_SKRIPT = re.compile(rb"<script\b.*?</script\s*>", re.I | re.S)


def _skriptbereiche(roh: bytes) -> list[tuple[int, int]]:
    return [(m.start(), m.end()) for m in _SKRIPT.finditer(roh)]


def _im_skript(pos: int, bereiche: list[tuple[int, int]]) -> bool:
    return any(a <= pos < e for a, e in bereiche)


def _ende(roh: bytes, start: int, tag: bytes, skripte: list[tuple[int, int]]) -> int:
    """Ende des bei ``start`` beginnenden Elements ``tag`` (öffnende und schließende Tags gezählt, Skripte übergangen)."""
    tiefe = 0
    for m in re.compile(rb"<(/?)" + tag + rb"\b[^>]*>", re.I).finditer(roh, start):
        if _im_skript(m.start(), skripte):
            continue
        if m.group(0).endswith(b"/>"):
            continue
        tiefe += -1 if m.group(1) else 1
        if tiefe == 0:
            return m.end()
    return len(roh)


@dataclass
class Rohliste:
    id: str
    eintraege: list[bytes] = field(default_factory=list)  # <li> byte-genau


def listen_der_seite(roh: bytes) -> list[Rohliste]:
    """Listen-Bausteine (``div.elementList#list_<hash>``) mit ihren ``li.listEntry``-Elementen, byte-genau; ohne
    Galerie und Banner, ohne eingebettete RSS-Listen (Alzey-Land: Subreport-Feed)."""
    skripte = _skriptbereiche(roh)
    listen: list[Rohliste] = []
    for m in re.finditer(rb'<div\b[^>]*\bclass="[^"]*\belementList\b[^"]*"[^>]*>', roh):
        if _im_skript(m.start(), skripte) or LISTE_FREMD.search(m.group(0).decode("ascii", "replace")):
            continue
        kennung = re.search(rb'\bid="(list_[0-9a-zA-Z]+)"', m.group(0))
        if not kennung:
            continue
        ende = _ende(roh, m.start(), b"div", skripte)
        rss = [(r.start(), _ende(roh, r.start(), b"ul", skripte)) for r in re.compile(rb"<ul\b[^>]*listRss[^>]*>").finditer(roh, m.start(), ende)]
        liste = Rohliste(kennung.group(1).decode("ascii"))
        pos = m.end()
        for li in re.compile(rb'<li\b[^>]*\bclass="listEntry\b[^"]*"[^>]*>').finditer(roh, m.end(), ende):
            if li.start() < pos or _im_skript(li.start(), skripte):
                continue
            if any(a <= li.start() < e for a, e in rss):
                continue
            li_ende = _ende(roh, li.start(), b"li", skripte)
            liste.eintraege.append(roh[li.start():li_ende])
            pos = li_ende
        listen.append(liste)
    return listen


@dataclass
class Listeneintrag:
    muster: str  # "seite", "eintrag" (beschriftet, Kronau) oder "pdf"
    url: str  # Detailseite, Datenseite oder PDF
    titel: str
    listentitel: str | None = None  # „Öffentliche Ausschreibung nach UVgO“ (Muster seite)
    beschreibung: str | None = None
    felder: dict[str, str] = field(default_factory=dict)  # Kronau, Schlüssel klein geschrieben
    datum: date | None = None
    zeilen: list[str] = field(default_factory=list)


def titel_aus_dateiname(name: str) -> str | None:
    """„20260806_SKA_Sanierung-der-Belebungsbecken_Elektrotechnische-Arbeiten.pdf“ → „SKA Sanierung der
    Belebungsbecken Elektrotechnische Arbeiten“ (Pfullendorf nennt nur den Dateinamen)."""
    stamm = re.sub(r"\.pdf$", "", unquote(name).strip(), flags=re.I)
    stamm = re.sub(r"^\d{8}[_-]", "", stamm)
    return h.norm(re.sub(r"[_-]+", " ", stamm))


def _k(name: str) -> str:
    """XPath-Bedingung für die Klasse ``name`` als ganzes Wort (``listEntryTitle`` ≠ ``listEntryTitleDate``)."""
    return f"contains(concat(' ',normalize-space(@class),' '),' {name} ')"


def _link(li) -> str | None:
    for xpath in (f".//*[{_k('listEntryInner')}]/@data-url", f".//a[{_k('listEntryInner')}]/@href",
                  f".//*[{_k('listEntryLink')}]//a/@href", f".//*[{_k('listEntryTitle')}]//a/@href"):
        wert = h.erstes(li, xpath)
        if wert and not wert.startswith(("#", "tel:", "mailto:", "javascript:")):
            return wert
    m = re.search(r"wOpenURL\('([^']+)'", li.get("onclick") or "")
    return m.group(1) if m else None


def eintrag_lesen(fragment: bytes, seiten_url: str) -> Listeneintrag | None:
    """Ein ``li.listEntry`` einer Vergabeliste; None für Einträge ohne eigene Vergabe (Ansprechpartner, leere
    Kronau-Einträge, Links auf fremde Sites)."""
    li = h.erstes(h.dokument(fragment), "//li")
    if li is None or "contactPerson" in (li.get("class") or ""):
        return None
    zeilen = [z for z in h.zeilen(li) if z]
    absaetze = li.xpath("./p")
    felder = {}
    for p in absaetze:
        m = LABEL.match(h.text(p) or "")
        if m:
            felder[m.group(1).casefold()] = m.group(2).strip()
    link = _link(li)
    if not link:
        return None
    url = urljoin(seiten_url, link.strip())
    if host_kurz(url) != host_kurz(seiten_url) or urlsplit(url).scheme not in ("http", "https"):
        return None
    if "vergabegegenstand" in felder:
        if not felder["vergabegegenstand"]:
            return None  # Kronau: Einträge ohne Angaben (nur Datum)
        return Listeneintrag("eintrag", url, felder["vergabegegenstand"], felder=felder,
                             datum=h.datum_de(felder.get("veröffentlichungsdatum")), zeilen=zeilen)
    titel = h.text(h.erstes(li, f".//*[{_k('listEntryTitle')}]"))
    beschreibung = h.text(h.erstes(li, f".//*[{_k('listEntryDescription')}]"))
    if re.search(r"\.pdf$", urlsplit(url).path, re.I):
        dateiname = h.text(h.erstes(li, f".//*[{_k('listEntryName')}]")) or urlsplit(url).path.rsplit("/", 1)[-1]
        titel = re.sub(r"\s*\(PDF\)\s*$", "", titel or "", flags=re.I).strip() or titel_aus_dateiname(dateiname)
        if not titel:
            return None
        return Listeneintrag("pdf", url, titel, beschreibung=beschreibung, zeilen=[z for z in (titel, beschreibung) if z])
    if not titel and not beschreibung:
        return None
    return Listeneintrag("seite", url, beschreibung or titel, listentitel=titel, beschreibung=beschreibung,
                         zeilen=[z for z in (titel, beschreibung) if z])


def naechste_seite(roh: bytes, seiten_url: str, ids: Iterable[str]) -> str | None:
    """Blätter-Link „>“ einer der verwendeten Listen (``?pageId<hash>=n#list_<hash>``)."""
    ids = set(ids)
    for a in h.dokument(roh).xpath("//a[@href][contains(@href,'pageId')]"):
        href = a.get("href")
        if urlsplit(href).fragment in ids and (h.text(a) or "").strip() in (">", "›", "»", "weiter", "Weiter", "nächste Seite"):
            return urljoin(seiten_url, href).split("#", 1)[0]
    return None


# --- Adapter ------------------------------------------------------------------------------------


class KommunalWeblicationAdapter(h.ListenAdapter):
    kennung = KENNUNG
    datei_endung = "zip"
    liste_sortiert = False  # Listen nach Redaktion sortiert (Mühlacker, Mainz-Bingen), nicht nach Datum
    listen_waechter = True
    abschnitte_einzeln = True  # eine gescheiterte Vergabeseite hält die übrigen Stellen nicht auf

    def abschnitte(self) -> Iterable[str | None]:
        return [f"{s.basis}{l.pfad}" for s in STELLEN for l in s.listen]

    def _seite(self, url: str) -> bytes:
        antwort = self.abrufer.get(url)
        h.antwort_pruefen(antwort, f"Vergabeseite {url}")
        return antwort.content

    def _eintraege(self, roh: bytes, url: str, liste: Liste) -> tuple[list[h.Eintrag], list[str]]:
        listen = listen_der_seite(roh)
        if liste.ids:
            fehlend = [i for i in liste.ids if i not in {l.id for l in listen}]
            if fehlend:
                raise RuntimeError(f"Vergabeseite {url}: Liste {', '.join(fehlend)} fehlt (Seite umgebaut?)")
            listen = [l for l in listen if l.id in liste.ids]
        elif not listen:
            raise RuntimeError(f"Vergabeseite {url}: kein Listen-Baustein (Seite umgebaut?)")
        eintraege: dict[str, h.Eintrag] = {}
        for rohliste in listen:
            for fragment in rohliste.eintraege:
                e = eintrag_lesen(fragment, url)
                if e is None or (rohliste.id in liste.gefiltert and not VERGABE_EINTRAG.search(e.titel)):
                    continue
                if liste.titel_muster and not re.search(liste.titel_muster, e.titel):
                    continue
                qid = quell_id(e.url)
                eintraege.setdefault(qid, h.Eintrag(
                    schluessel=qid,
                    veroeffentlicht_am=kd._berlin(e.datum),
                    daten={"titel": e.titel, "seite": url, "muster": e.muster, "url": e.url,
                           "li": fragment.decode("utf-8", "surrogateescape")},
                ))
        return list(eintraege.values()), [l.id for l in listen]

    def seiten(self, abschnitt: str | None, modus: Modus, seit: date | None) -> Iterator[list[h.Eintrag]]:
        _stelle, liste = stelle_und_liste(abschnitt)
        url: str | None = abschnitt
        gesehen: set[str] = set()
        while url and url not in gesehen and len(gesehen) < MAX_SEITEN:
            gesehen.add(url)
            roh = self._seite(url)
            eintraege, ids = self._eintraege(roh, url, liste)
            yield eintraege
            url = naechste_seite(roh, url, ids)

    @staticmethod
    def einzel_url(qid: str, version: int | None = None) -> str:
        stelle, pfad = zerlegen(qid)
        return f"{stelle.basis}{pfad}"

    def detail(self, eintrag: h.Eintrag) -> tuple[bytes, str, str]:
        daten = eintrag.daten
        fragment = daten["li"].encode("utf-8", "surrogateescape")
        seite = None
        if daten["muster"] in ("seite", "eintrag"):
            antwort = self.abrufer.get(daten["url"])
            if antwort.status_code in (404, 410):
                raise LookupError(f"{eintrag.schluessel}: HTTP {antwort.status_code}, nicht (mehr) veröffentlicht")
            h.antwort_pruefen(antwort, f"Detailseite {eintrag.schluessel}")
            seite = antwort.content
        return buendel(daten["seite"], fragment, seite), daten["url"], eintrag.quell_id

    def einzel_laden(self, qid: str, version: int | None = None) -> tuple[bytes, str]:
        """Für die Golden-Prüfung: die Vergabeseiten der Stelle nach dem Eintrag durchsuchen."""
        stelle, _ = zerlegen(qid)
        for liste in stelle.listen:
            for seite in self.seiten(f"{stelle.basis}{liste.pfad}", "full", None):
                for e in seite:
                    if e.schluessel == qid:
                        inhalt, url, _ = self.detail(e)
                        return inhalt, url
        raise LookupError(f"{qid}: auf den Vergabeseiten von {stelle.name} nicht (mehr) gelistet")

    def begleitdateien(self, inhalt: bytes, qid: str) -> list[bytes]:
        pdfs = []
        for url in pdf_links(inhalt):
            antwort = self.abrufer.get(url)
            h.antwort_pruefen(antwort, f"Bekanntmachungs-PDF {qid}")
            if not begleit.ist_pdf(antwort.content):
                raise RuntimeError(f"Bekanntmachungs-PDF {qid}: kein PDF ({antwort.headers.get('content-type')})")
            pdfs.append(antwort.content)
        return pdfs

    def gesamtzahl(self) -> tuple[int, str, int]:
        schluessel = {e.schluessel for url in self.abschnitte() for seite in self.seiten(url, "full", None) for e in seite}
        return len(schluessel), f"Einträge der {len(list(self.abschnitte()))} Vergabeseiten von {len(STELLEN)} Stellen", 0

    @staticmethod
    def parse(rohdaten: bytes, abgerufen_am: datetime, quell_url: str, **kwargs) -> Bekanntmachung:
        return bekanntmachung_aus_zip(rohdaten, abgerufen_am, kwargs.get("veroeffentlicht_am"))


# --- Detail- und Datenseiten --------------------------------------------------------------------


def _inhalt(doc):
    """Text der Bekanntmachung in ``#blockContentInner`` ohne Abschnitte mit Listen (Teaser „Themen in diesem
    Bereich“, Ansprechpartner), Bildern, Galerie, Teilen-Leiste und Skripten. Der Abschnitt mit der Überschrift der Seite
    (``h1``) bleibt (25.11.2026, ASG: „Beschreibung“ und „Vergabe an“ als zwei Spalten im Nachrichten-Abschnitt)."""
    bereich = h.erstes(doc, "//*[@id='blockContentInner']")
    if bereich is None:
        raise ValueError(f"{KENNUNG}: kein Inhaltsbereich (#blockContentInner)")
    kopie = deepcopy(bereich)
    for weg in kopie.xpath(
        ".//div[contains(@class,'elementSection')][not(.//h1)][.//li[contains(@class,'listEntry')] or .//*[contains(@class,'elementSocialButton')]"
        " or .//*[contains(@class,'elementContainerStandard')]]"
        " | .//*[contains(@class,'elementList')] | .//*[contains(@class,'elementPicture')] | .//*[contains(@class,'errorMessages')]"
        " | .//script | .//style | .//noscript"
    ):
        if weg.getparent() is not None:
            weg.drop_tree()
    return kopie


def pdf_links(rohdaten: bytes) -> list[str]:
    """Bekanntmachungs-PDFs zum Eintrag: das PDF selbst (PDF-Liste), der PDF-Pfad der Kronauer Datenseite bzw. die
    PDF-Links im Text der Detailseite."""
    seiten_url, fragment, seite = entbuendeln(rohdaten)
    e = eintrag_lesen(fragment, seiten_url)
    if e is None:
        return []
    if e.muster == "pdf":
        return [e.url]
    if seite is None:
        return []
    bereich = _inhalt(h.dokument(seite))
    if e.muster == "eintrag":
        # Kronau: Pfad „/web/wirtschaft/ausschreibungen/dokumente/….pdf“, ältere Datenseiten nur den Dateinamen
        # („1942-c242126bc5fc.pdf“), der im selben Ordner „dokumente“ liegt
        pfade = [t if t.startswith("/") else f"../dokumente/{t}"
                 for t in (h.text(p) for p in bereich.xpath(".//p")) if t and re.fullmatch(r"\S+\.pdf", t, re.I)]
    else:
        pfade = [a for a in bereich.xpath(".//a/@href") if re.search(r"\.pdf(?:$|\?)", a, re.I)]
    links = [urljoin(e.url, p) for p in pfade]
    return list(dict.fromkeys(l for l in links if host_kurz(l) == host_kurz(e.url)))


def _wert(zeilen: list[str], muster: str) -> str | None:
    """Wert hinter der ersten Beschriftung ``muster`` (auf derselben Zeile oder, bei leerem Wert, die nächste Zeile)."""
    for i, z in enumerate(zeilen):
        m = re.match(rf"^(?:[a-z]\d?\)\s*)?(?:{muster})\s*:\s*(.*)$", z, re.I)
        if m:
            wert = m.group(1).strip()
            if not wert and i + 1 < len(zeilen) and not zeilen[i + 1].endswith(":"):
                wert = zeilen[i + 1]
            return wert or None
    return None


def _auftraggeber(zeilen: list[str]) -> tuple[str | None, Adresse | None]:
    """„Auftraggeber: Kulturring Peine (…), Anna-…-Platz 1, 31224 Peine“ oder Block „Name: … / Straße: … / PLZ, Ort: …“
    (VOB/UVgO-Muster der Vergabestelle)."""
    # Welle 14 (Neumünster): „Auftraggeber:in“ ist die gegenderte Beschriftung, kein Wert „in“
    wert = _wert(zeilen, r"Auftraggeber(?:in|:in|\*in|/-in)?(?!:in\b|\*in\b)")
    if wert:
        teile = [t.strip() for t in wert.split(",")]
        return teile[0] or None, h.adresse_aus_zeilen(teile[1:])
    name = _wert(zeilen, r"Name")
    if name:
        strasse, plz_ort = _wert(zeilen, r"Straße"), _wert(zeilen, r"PLZ,?\s*Ort")
        m = h.PLZ_ORT.match(plz_ort or "")
        return name, Adresse(strasse=strasse, plz=m.group(1), ort=m.group(2), land="DE") if m else None
    return None, None


def _verfahren(*texte: str | None) -> str | None:
    t = " ".join(x for x in texte if x)
    return next((wert for muster, wert in kc.VERFAHREN if re.search(muster, t, re.I)), None)


def _auftragsart(ordnung: str | None, *texte: str | None) -> str:
    t = " ".join(x for x in texte if x)
    if ordnung in ("VOB/A", "VOB/A-EU"):
        return "bauleistung"
    if re.search(r"\blieferung|\bbelieferung|\bbeschaffung|\bkauf\b", t, re.I):
        return "lieferung"
    if re.search(r"dienstleistung|\bpflege\b|wartung|reinigung|beratung|transport", t, re.I):
        return "dienstleistung"
    return "unbekannt"


def bekanntmachung_aus_zip(rohdaten: bytes, abgerufen_am: datetime, veroeffentlicht_am: datetime | None = None) -> Bekanntmachung:
    seiten_url, fragment, seite = entbuendeln(rohdaten)
    stelle, liste = stelle_und_liste(seiten_url)
    e = eintrag_lesen(fragment, seiten_url)
    if e is None:
        raise ValueError(f"{KENNUNG}: Listeneintrag ohne Vergabe ({seiten_url})")
    felder: dict = {}
    if e.muster == "seite":
        if seite is None:
            raise ValueError(f"{KENNUNG}: Detailseite fehlt im ZIP ({e.url})")
        felder = _aus_detailseite(e, seite, stelle, liste)
    elif e.muster == "eintrag":
        felder = _aus_beschriftung(e, stelle, liste)
    else:
        felder = _aus_pdf_eintrag(e, stelle, liste)
    return h.bekanntmachung(
        rohdaten,
        quelle=KENNUNG,
        quell_id=quell_id(e.url),
        quell_url=e.url,
        abgerufen_am=abgerufen_am,
        bundesland=stelle.land,
        land="DE",
        **{"veroeffentlicht_am": veroeffentlicht_am, **{k: v for k, v in felder.items() if v is not None}},
    )


def _aus_detailseite(e: Listeneintrag, seite: bytes, stelle: Stelle, liste: Liste) -> dict:
    doc = h.dokument(seite)
    bereich = _inhalt(doc)
    zeilen = [z for z in (h.norm(PRIVAT.sub("", z)) for z in h.zeilen(bereich)) if z]
    text = "\n".join(zeilen)
    titel = e.titel
    frist_titel = FRIST_TITEL.search(titel)
    titel = FRIST_TITEL.sub("", titel).strip()
    nummer = NUMMER_TITEL.match(titel)
    if nummer and len(titel) > nummer.end() + 3:
        titel = titel[nummer.end():].strip()
    art = ("vergabebekanntmachung" if kc.ex_post_beleg(titel, text) else  # 24.11.2026: das Dokument vor der Liste
           liste.art or kc.bekanntmachungsart(f"{e.listentitel or ''} {titel}", text, e.url, "auftragsbekanntmachung"))
    name, adresse = _auftraggeber(zeilen)
    verfahren_text = _wert(zeilen, r"Vergabeverfahren|Verfahrensart|Vergabeart")
    verfahren = _verfahren(e.listentitel, verfahren_text) or _verfahren(text[:1500])
    ordnung = h.vergabeordnung(e.listentitel, verfahren_text) or h.vergabeordnung(titel, text[:1500])
    gegenstand = _wert(zeilen, r"Art und Umfang[^:]*|Art der Leistung|Umfang der Leistung|Hauptleistungen|Auftragsgegenstand")
    ort = _wert(zeilen, r"Ort der (?:Leistung|Ausführung)")
    ref = nummer.group(1) if nummer else None
    if not ref:
        m = NUMMER_TEXT.search(text)
        ref = m.group(1).rstrip(".") if m else None
    unterlagen = next((a for a in bereich.xpath(".//a/@href") if re.match(r"^https?://[\w.-]+\.[a-z]{2,}(?:/\S*)?$", a, re.I)
                       and UNTERLAGEN.search(a)), None)
    tag = kd.datum_lang(h.text(h.erstes(bereich, ".//p[contains(@class,'subline')]")))
    ausschreibung = art == "auftragsbekanntmachung"
    frist = None
    if ausschreibung:
        # die Angabe im Listentitel nennt die Uhrzeit, wo der Text nur das Datum hat (Emsland)
        frist = (h.zeitpunkt_de(frist_titel.group(1)) if frist_titel else None) or kc._frist(
            text, r"Ablauf der Angebotsfrist|Angebotsfrist|Eingang der Angebote")
    ted = next((m.group(1) for a in bereich.xpath(".//a/@href") if (m := TED_LINK.search(a))), None)
    return {
        "bekanntmachungsart": art,
        "titel": titel,
        "auftraggeber_name": name or stelle.name,
        "auftraggeber": adresse,
        "referenznummer": ref,
        "verfahrensart": verfahren,
        "verfahrensart_eforms": h.verfahrensart_eforms(verfahren),
        "vergabeordnung": ordnung,
        "auftragsart": _auftragsart(ordnung, titel, gegenstand),
        "kurzbeschreibung": gegenstand,
        "ausfuehrungsorte": [ort] if ort else [],
        "angebotsfrist": frist,
        "teilnahmefrist": kc._frist(text, r"Frist zur Einreichung der Teilnahmeanträge|Teilnahmefrist|Ablauf der Teilnahmefrist") if ausschreibung else None,
        "eroeffnungstermin": kc._frist(text, r"Submission erfolgt am|Eröffnungstermin|Öffnung der Angebote") if ausschreibung else None,
        "ted_nummer": ted,
        "eu": True if ted else None,
        # VOB/UVgO-Muster (Peine): „e) Aufteilung in Lose: nein“, „f) Zulassung von Nebenangeboten: nein“, „Ablauf der Bindefrist: am …“
        "aufteilung_in_lose": h.ja_nein(_wert(zeilen, r"Aufteilung in Lose")),
        "nebenangebote": h.ja_nein(_wert(zeilen, r"Zulassung von Nebenangeboten")),
        "bindefrist": h.datum_de(_wert(zeilen, r"Ablauf der Bindefrist")),
        "vergabeunterlagen_url": unterlagen,
        "veroeffentlicht_am": kd._berlin(tag),
        "volltext": text or None,
        "volltext_quelle": "seite",
    }


def _aus_beschriftung(e: Listeneintrag, stelle: Stelle, liste: Liste) -> dict:
    f = e.felder
    vergabeart = f.get("vergabeart") or None
    teile = [t.strip() for t in (f.get("auftraggeber") or "").split(",") if t.strip()]
    verfahren = _verfahren(vergabeart)
    ordnung = h.vergabeordnung(vergabeart)
    # Kronau: ist ein Auftragnehmer eingetragen, ist der Eintrag die Information über den vergebenen Auftrag
    art = liste.art or ("vergabebekanntmachung" if f.get("auftragnehmer") else
                        kc.bekanntmachungsart(f"{vergabeart or ''} {e.titel}", "", e.url, "auftragsbekanntmachung"))
    return {
        "bekanntmachungsart": art,
        "titel": e.titel,
        "auftraggeber_name": teile[0] if teile else stelle.name,
        "auftraggeber": h.adresse_aus_zeilen(teile[1:]),
        "verfahrensart": verfahren or vergabeart,
        "verfahrensart_eforms": h.verfahrensart_eforms(vergabeart),
        "vergabeordnung": ordnung,
        "auftragsart": _auftragsart(ordnung, e.titel),
        "veroeffentlicht_am": kd._berlin(e.datum),
        "volltext": "\n".join(e.zeilen) or None,
        "volltext_quelle": "seite",
    }


def _aus_pdf_eintrag(e: Listeneintrag, stelle: Stelle, liste: Liste) -> dict:
    datei = re.sub(r"[_\-]+", " ", unquote(urlsplit(e.url).path.rsplit("/", 1)[-1]))
    nummer = None
    if NUR_NUMMER.match(e.titel) and e.beschreibung:
        # Worms: Listentitel ist die Vergabenummer („Nr. 109-2026-EU“), der Gegenstand steht in der Beschreibung
        nummer = re.sub(r"^Nr\.?\s*", "", e.titel)
        e = replace(e, titel=e.beschreibung)
    art = (liste.art or next((a for m, a in liste.art_muster if re.search(m, e.url)), None)
           or kc.bekanntmachungsart(e.titel, e.beschreibung or "", e.url, "auftragsbekanntmachung"))
    # Mühlacker „v_1b_beabsichtigte_vergabeverfahren_uvgo_…pdf“: Vergabeordnung oft nur im Dateinamen
    ordnung = h.vergabeordnung(e.titel, e.beschreibung) or h.vergabeordnung(re.sub(r"\b(uvgo|vob|vgv|vol)\b", lambda m: m.group(1).upper(), datei, flags=re.I))
    bis = BIS_DATUM.search(e.titel) if art == "auftragsbekanntmachung" else None
    return {
        "bekanntmachungsart": art,
        "titel": e.titel,
        "referenznummer": nummer,
        "auftraggeber_name": stelle.name,
        "vergabeordnung": ordnung,
        "verfahrensart": _verfahren(e.titel, e.beschreibung),
        "verfahrensart_eforms": h.verfahrensart_eforms(_verfahren(e.titel, e.beschreibung)),
        "auftragsart": _auftragsart(ordnung, e.titel, e.beschreibung),
        "angebotsfrist": h.zeitpunkt_de(bis.group(1)) if bis else None,
        "volltext": "\n".join(e.zeilen) or None,
        "volltext_quelle": "seite",
    }


def bekanntmachung_aus_datei(rohdaten: bytes, abgerufen_am: datetime, veroeffentlicht_am: datetime | None = None, **_) -> Bekanntmachung:
    return bekanntmachung_aus_zip(rohdaten, abgerufen_am, veroeffentlicht_am)
