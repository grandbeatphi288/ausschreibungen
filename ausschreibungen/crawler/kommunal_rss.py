"""Vergaben von Kommunen über den RSS-Feed ihrer Nachrichtenkategorie (Joomla ``?format=feed&type=rss``), Welle 34
(28.11.2026): ``kommunal-rss``.

Befund der Recherche-Sitzung (Neubewertung der zurückgestellten Stellen, Notiz ``klein-expost-bauwege-2026-11-27.md``,
Nachtrag 28.11. abends): Bad Münder am Deister veröffentlicht vergebene Aufträge als Joomla-Kategorie-Blog
„Veröffentlichung erteilter Aufträge“. Die Seite zeigt kein Datum; der RSS-Feed der Kategorie liefert je Artikel Titel,
Link (``/<ID>-<Kurzname>.html``), ``pubDate`` und den vollen Text in ``description``. Die Artikel folgen festen Sätzen
(„Nach beschränkter Ausschreibung ist der Auftrag für … an die <Firma, Anschrift> vergeben worden. Auftragswert brutto …“);
Sammelartikel (Feuerwehrgerätehaus) nennen mehrere Gewerke mit je eigenem Auftragnehmer und bleiben ein Eintrag.

Rohdatei: das ``<item>`` byte-genau aus dem Feed (als eigenes XML-Dokument mit dem Link der Kategorie im Kommentar). Quell-ID
``<host>/<Artikel-ID>``. Art: vergeben (die Kategorie enthält nur Ex-post-Meldungen).
"""

from __future__ import annotations

import html as html_modul
import re
import xml.etree.ElementTree as ET
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from datetime import date, datetime
from email.utils import parsedate_to_datetime
from urllib.parse import urljoin, urlsplit

from ausschreibungen.crawler import begleit
from ausschreibungen.crawler import html_hilfen as h
from ausschreibungen.crawler import kommunal_weblication as wb
from ausschreibungen.crawler.basis import Modus
from ausschreibungen.model.schema import Bekanntmachung

KENNUNG = "kommunal-rss"
_V = "vergabebekanntmachung"
ITEM = re.compile(rb"<item\b.*?</item\s*>", re.S | re.I)
KOPF = b"<?xml version=\"1.0\" encoding=\"utf-8\"?>\n"


@dataclass(frozen=True)
class Stelle:
    host: str
    name: str
    land: str
    feed: str  # Pfad der Kategorie mit ``?format=feed&type=rss``
    titel_vorspann: str | None = None  # Regex am Anfang des Titels, der wegfällt („Auftragsvergabe: “)

    @property
    def basis(self) -> str:
        return f"https://www.{self.host}"


STELLEN: tuple[Stelle, ...] = (
    Stelle("bad-muender.de", "Stadt Bad Münder am Deister", "NI",
           "/rathaus/vergaben/veroeffentlichung-erteilter-auftraege.html?format=feed&type=rss",
           titel_vorspann=r"Auftragsvergaben?\s*:?\s*"),  # „Auftragsvergabe Rohmelbad: Breitwellenrutsche“ → „Rohmelbad: …“
)
NACH_HOST = {s.host: s for s in STELLEN}


def artikel_id(link: str) -> str | None:
    m = re.search(r"/(\d+)-[^/]+\.html$", urlsplit(link).path)
    return m.group(1) if m else None


def items(feed: bytes) -> list[bytes]:
    """Die ``<item>`` des Feeds byte-genau."""
    return [m.group(0) for m in ITEM.finditer(feed)]


def _item(roh: bytes) -> ET.Element:
    try:
        wurzel = ET.fromstring(roh)
    except ET.ParseError as fehler:
        raise ValueError(f"{KENNUNG}: Rohdatei ist kein RSS-Item ({fehler})") from None
    item = wurzel if wurzel.tag == "item" else wurzel.find(".//item")
    if item is None or not item.findtext("link"):
        raise ValueError(f"{KENNUNG}: Rohdatei ohne <item>/<link>")
    return item


def rohdatei(item: bytes) -> bytes:
    return KOPF + item


# 09.12.2026 (Bad Münder 1844): jDownloads-Platzhalter „{jd_file file==2167}“ statt Text; die Bekanntmachung ist die Datei
JD_FILE = re.compile(r"\{jd_file\s+file==(\d+)\}")


def text_der_beschreibung(beschreibung: str) -> list[str]:
    beschreibung = JD_FILE.sub(" ", beschreibung)  # der Platzhalter ist kein Text (Datei: ``begleitdateien``)
    t = re.sub(r"<br\s*/?>|</(?:p|div|li|h\d|tr)\s*>", "\n", beschreibung, flags=re.I)
    t = html_modul.unescape(re.sub(r"<[^>]+>", " ", t)).replace("\xa0", " ")
    return [z for z in (h.norm(x) for x in t.split("\n")) if z]


def bekanntmachung_aus_datei(rohdaten: bytes, abgerufen_am: datetime, veroeffentlicht_am: datetime | None = None, **_) -> Bekanntmachung:
    item = _item(rohdaten)
    link = item.findtext("link").strip()
    host = urlsplit(link).netloc.lower().removeprefix("www.")
    stelle = NACH_HOST.get(host)
    nummer = artikel_id(link)
    if stelle is None or nummer is None:
        raise ValueError(f"{KENNUNG}: {link} gehört zu keiner angebundenen Stelle")
    titel = h.norm(item.findtext("title")) or ""
    if stelle.titel_vorspann and (m := re.match(stelle.titel_vorspann, titel, re.I)) and titel[m.end():].strip():
        titel = titel[m.end():].strip()
    z = text_der_beschreibung(item.findtext("description") or "")
    text = "\n".join(z)
    verfahren = wb._verfahren(text[:800], titel)
    ordnung = h.vergabeordnung(text[:1500])
    datum = parsedate_to_datetime(item.findtext("pubDate")) if item.findtext("pubDate") else None
    return h.bekanntmachung(
        rohdaten,
        quelle=KENNUNG,
        quell_id=f"{host}/{nummer}",
        quell_url=link,
        abgerufen_am=abgerufen_am,
        bekanntmachungsart=_V,
        titel=titel,
        auftraggeber_name=stelle.name,
        verfahrensart=verfahren,
        verfahrensart_eforms=h.verfahrensart_eforms(verfahren),
        vergabeordnung=ordnung,
        auftragsart=wb._auftragsart(ordnung, titel, text[:800]),
        veroeffentlicht_am=datum or veroeffentlicht_am,
        volltext=text or None,
        volltext_quelle="seite" if text else None,
        bundesland=stelle.land,
        land="DE",
    )


class KommunalRssAdapter(h.ListenAdapter):
    """Stellen → RSS-Feed der Kategorie → je ``<item>`` ein Eintrag (Rohdatei = das Item)."""

    kennung = KENNUNG
    datei_endung = "xml"
    liste_sortiert = False
    listen_waechter = True
    abschnitte_einzeln = True

    def abschnitte(self) -> Iterable[str | None]:
        return [f"{s.basis}{s.feed}" for s in STELLEN]

    def _feed(self, url: str) -> list[bytes]:
        antwort = self.abrufer.get(url)
        h.antwort_pruefen(antwort, f"RSS {url}")
        if b"<rss" not in antwort.content[:2000]:
            raise RuntimeError(f"RSS {url}: kein RSS-Feed in der Antwort")
        return items(antwort.content)

    def seiten(self, abschnitt: str | None, modus: Modus, seit: date | None) -> Iterator[list[h.Eintrag]]:
        host = urlsplit(abschnitt).netloc.lower().removeprefix("www.")
        eintraege = []
        for roh in self._feed(abschnitt):
            item = _item(rohdatei(roh))
            nummer = artikel_id(item.findtext("link").strip())
            if nummer is None:
                continue
            datum = parsedate_to_datetime(item.findtext("pubDate")) if item.findtext("pubDate") else None
            eintraege.append(h.Eintrag(schluessel=f"{host}/{nummer}", veroeffentlicht_am=datum,
                                       daten={"item": roh.decode("utf-8", "surrogateescape"), "link": item.findtext("link").strip()}))
        yield eintraege

    def detail(self, eintrag: h.Eintrag) -> tuple[bytes, str, str]:
        return rohdatei(eintrag.daten["item"].encode("utf-8", "surrogateescape")), eintrag.daten["link"], eintrag.schluessel

    def begleitdateien(self, inhalt: bytes, quell_id: str) -> list[bytes]:
        """09.12.2026 (Bad Münder 1844): Der Artikel besteht nur aus dem jDownloads-Platzhalter ``{jd_file file==N}``; die
        Bekanntmachung ist die Datei. Ihr Link (``…/send/<Kategorie>/<N>-<Name>.html``) steht erst auf der Artikelseite."""
        item = _item(inhalt)
        nummern = JD_FILE.findall(item.findtext("description") or "")
        if not nummern:
            return []
        link = item.findtext("link").strip()
        seite = self.abrufer.get(link)
        h.antwort_pruefen(seite, f"Artikel {quell_id}")
        text = seite.content.decode("utf-8", "replace")
        pdfs = []
        for nummer in dict.fromkeys(nummern):
            m = re.search(rf'href="([^"]*/send/[^"]*/{nummer}-[^"]*)"', text)
            if not m:
                continue
            datei = self.abrufer.get(urljoin(link, html_modul.unescape(m.group(1))))
            h.antwort_pruefen(datei, f"Datei {nummer} zu {quell_id}")
            if begleit.ist_pdf(datei.content):
                pdfs.append(datei.content)
        return pdfs

    def einzel_url(self, qid: str, version: int | None = None) -> str:
        host = qid.partition("/")[0]
        if host not in NACH_HOST:
            raise LookupError(f"{qid}: keine Quell-ID von {KENNUNG}")
        return f"{NACH_HOST[host].basis}{NACH_HOST[host].feed}"

    def einzel_laden(self, qid: str, version: int | None = None) -> tuple[bytes, str]:
        for seite in self.seiten(self.einzel_url(qid), "full", None):
            for e in seite:
                if e.schluessel == qid:
                    inhalt, url, _ = self.detail(e)
                    return inhalt, url
        raise LookupError(f"{qid}: nicht (mehr) im RSS-Feed")

    def gesamtzahl(self) -> tuple[int, str, int]:
        ids = {e.schluessel for a in self.abschnitte() for seite in self.seiten(a, "full", None) for e in seite}
        return len(ids), f"Artikel der RSS-Feeds von {len(STELLEN)} Stellen", 0

    @classmethod
    def parse(cls, rohdaten: bytes, abgerufen_am: datetime, quell_url: str, **kwargs) -> Bekanntmachung:
        return bekanntmachung_aus_datei(rohdaten, abgerufen_am, kwargs.get("veroeffentlicht_am"))
