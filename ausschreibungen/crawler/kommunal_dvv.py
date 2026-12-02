"""Vergabe-Meldungen baden-württembergischer Kommunen auf den dvv-Mastertemplates (Komm.ONE), Welle 9g (15.11.2026):
``kommunal-dvv-bw``.

Befund 15.11.2026 (Generator-Abgleich des Kommunal-Scans, ``scan_results.jsonl``): 154 Einheiten, alle in BW, melden
``<meta name="generator" content="dvv-Mastertemplates …">``. Ihre Vergabeseiten sind fast überall Freitext aus
Bausteinen (Überschrift, Text, Liste, PDF-Link). Strukturiert ist nur das Pressemodul: eine Rubrik-Übersicht
(``body.newsuebersicht``, ``div.rubrik-newsuebersicht``) mit je Meldung ``article.c-pm-meldung-wrapper`` (Datum
``.c-pm-meldung__datum .date``, Titel ``.c-pm-meldung__title``, Link ``a.c-pm-meldung-link`` oder ``a.pm-detaillink``),
30 je Seite, neueste zuerst, weitere Seiten mit ``?page=n``. Die Detailseite (``body.newsdetail``, ``div.pm-detail``)
trägt die Knotennummer in ``<body id="node<n>">``; unter ``https://<host>/<n>`` ist sie auch dann erreichbar, wenn die
Liste eine sprechende Adresse verlinkt (Baden-Baden ``/26-034`` = ``/3950607``). Die Quell-ID ist ``<host>/<n>``.

Unter den 154 Einheiten führen drei eine Vergabe-Rubrik im Pressemodul (die übrigen Rubriken sind allgemeine
Bekanntmachungen, z. B. Tengen und Hambrücken, oder leer): Baden-Baden (Informationspflicht nach VOB und UVgO,
beschriftete Abschnitte Auftraggeber, Vergabeverfahren, Auftragsgegenstand, Ort der Ausführung, beauftragtes
Unternehmen; dazu die zurzeit leere Rubrik „Vorinformation VOB“), Landkreis Konstanz (Ausschreibungen, Vorinformationen
und vergebene Aufträge gemischt, meist Titel und Bekanntmachungs-PDF) und Rems-Murr-Kreis (kurzer Text mit Verweis auf
Vergabe24). Probelauf 15.11.2026: 79 Meldungen, 18 PDFs, ohne Fehler (Baden-Baden 58 ex post, Konstanz 7
Ausschreibungen, 8 Vergaben, 3 Vorinformationen, Rems-Murr-Kreis 3).

robots.txt der drei Auftritte (dvv-Standard): ``Crawl-delay: 30`` für alle Bots, gesperrt nur Verwaltungspfade; der
Mindestabstand ist deshalb 30 s (``config/kommunal-dvv-bw.yaml``).

Bekanntmachungsart wie bei ``kommunal-ceasy-bw`` (ex post vor ex ante vor Ausschreibung); sagt die Meldung nichts, gilt
die Art der Rubrik, zu der die Detailseite zurückverweist (``div.pm-parentRubrik``), sonst die der Stelle.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Iterator
from copy import deepcopy
from dataclasses import dataclass
from datetime import date, datetime
from urllib.parse import urljoin, urlsplit

from ausschreibungen.crawler import begleit
from ausschreibungen.crawler import html_hilfen as h
from ausschreibungen.crawler import kommunal_ceasy as kc
from ausschreibungen.crawler.basis import Modus
from ausschreibungen.model.schema import Bekanntmachung

KENNUNG = "kommunal-dvv-bw"
KNOTEN = re.compile(r"^/(\d+)$")
MONATE = {m: i for i, m in enumerate(("januar", "februar", "märz", "april", "mai", "juni", "juli", "august", "september",
                                      "oktober", "november", "dezember"), start=1)}
DATUM_LANG = re.compile(r"(\d{1,2})\.\s*([A-Za-zäÄ]+)\s+(\d{4})")


@dataclass(frozen=True)
class Stelle:
    host: str  # ohne „www.“, Teil der Quell-ID
    name: str  # Auftraggeberin, wenn die Meldung keinen Auftraggeber nennt
    # (Pfad der Rubrik-Übersicht, Art der Rubrik): eine reine Rubrik (Baden-Baden „Informationspflicht“ = ex post nach
    # § 20 Abs. 3 VOB/A bzw. § 30 UVgO) legt die Art fest; None = gemischte Rubrik, Art je Meldung
    listen: tuple[tuple[str, str | None], ...]
    standard_art: str = "auftragsbekanntmachung"  # gemischte Rubrik, Meldung sagt nichts

    @property
    def basis(self) -> str:
        return f"https://www.{self.host}"


STELLEN: tuple[Stelle, ...] = (
    Stelle("baden-baden.de", "Stadt Baden-Baden", (
        ("/stadt-und-politik/aktuelles/ausschreibungen/informationspflicht+vob", "vergabebekanntmachung"),
        ("/stadt-und-politik/aktuelles/ausschreibungen/informationspflicht+uvgo", "vergabebekanntmachung"),
        ("/stadt-und-politik/aktuelles/ausschreibungen/vorinformation+vob", "vorinformation"),
    )),
    Stelle("lrakn.de", "Landkreis Konstanz", (("/ausschreibungen", None),)),
    Stelle("rems-murr-kreis.de", "Rems-Murr-Kreis", (("/aktuelles/ausschreibungen", None),)),
    # Welle 42 (01.12.2026): reine Rubrik „Zuschlagserteilungen gem. § 20 Abs. 3 VOB/A“
    Stelle("leinfelden-echterdingen.de", "Stadt Leinfelden-Echterdingen", (
        ("/Startseite/Rathaus/Zuschlagserteilungen+gem_+_20+Abs_+3+VOB_A.html", "vergabebekanntmachung"),)),
)
NACH_HOST = {s.host: s for s in STELLEN}

# Beschriftete Abschnitte (Baden-Baden): Überschrift → Feld
ABSCHNITT_AUFTRAGGEBER = re.compile(r"auftraggeber", re.I)
ABSCHNITT_VERFAHREN = re.compile(r"vergabeverfahren|verfahrensart|vergabeart", re.I)
ABSCHNITT_GEGENSTAND = re.compile(r"auftragsgegenstand|gegenstand\s+des\s+auftrags|art\s+und\s+umfang", re.I)
ABSCHNITT_ORT = re.compile(r"^ort\s+der\s+(?:ausführung|leistung)", re.I)
ABSCHNITT_ZEITRAUM = re.compile(r"zeitraum|ausführungsfrist|ausführungszeit|leistungszeit", re.I)
# „2026/115 Tiefbauarbeiten …“, „26-034 Turnus …“, „Nr.: 2026/101 Rahmenvereinbarung …“
NUMMER_TITEL = re.compile(r"^(?:Nr\.?\s*:?\s*)?(\d{2,4}[/-]\d{2,4}[a-z]?)\b")
# Seitentitel Rems-Murr-Kreis: „LKRM-2026-0028 Fahrzeugrückhaltesystem | Rems-Murr-Kreis“
NUMMER_SEITENTITEL = re.compile(r"^([A-Z]{2,}[-/]\d{2,4}[-/]\d{2,5})\b")


def quell_id(host: str, knoten: str) -> str:
    return f"{host}/{knoten}"


def zerlegen(qid: str) -> tuple[Stelle, str]:
    host, _, knoten = qid.rpartition("/")
    if host not in NACH_HOST or not knoten.isdigit():
        raise LookupError(f"{qid}: keine Quell-ID von {KENNUNG} (<host>/<Knotennummer>)")
    return NACH_HOST[host], knoten


def host_kurz(url: str) -> str:
    return urlsplit(url).netloc.lower().removeprefix("www.")


def datum_lang(wert: str | None) -> date | None:
    """„05. November 2026“ oder „12.11.2026“."""
    if not wert:
        return None
    m = DATUM_LANG.search(wert)
    if m and m.group(2).casefold() in MONATE:
        try:
            return date(int(m.group(3)), MONATE[m.group(2).casefold()], int(m.group(1)))
        except ValueError:
            return None
    return h.datum_de(wert)


def _berlin(tag: date | None) -> datetime | None:
    return datetime(tag.year, tag.month, tag.day, tzinfo=h.BERLIN) if tag else None


def trefferliste(inhalt: bytes, seiten_url: str) -> list[h.Eintrag]:
    """Meldungen einer Rubrik-Übersicht. Schlüssel ``<host>/<Pfad des Links>``; verlinkt die Liste die Knotennummer
    (``/3957715``), ist das zugleich die Quell-ID, sonst (sprechende Adresse) liefert sie die Detailseite."""
    doc = h.dokument(inhalt)
    host = host_kurz(seiten_url)
    eintraege: dict[str, h.Eintrag] = {}
    for meldung in doc.xpath("//article[contains(concat(' ',normalize-space(@class),' '),' c-pm-meldung-wrapper ')]"):
        href = h.erstes(meldung, ".//a[contains(@class,'c-pm-meldung-link') or contains(@class,'pm-detaillink')]/@href")
        titel = h.text(h.erstes(meldung, ".//*[contains(@class,'c-pm-meldung__title')]//*[self::h2 or self::h3 or self::h4]"))
        if not href or not titel:
            continue
        url = urljoin(seiten_url, href)
        if host_kurz(url) != host:
            continue
        pfad = urlsplit(url).path
        knoten = KNOTEN.match(pfad)
        schluessel = f"{host}{pfad}"
        tag = datum_lang(h.text(h.erstes(meldung, ".//*[contains(@class,'c-pm-meldung__datum')]//*[contains(@class,'date')]")))
        daten = {"titel": titel, "url": url}
        if not knoten:
            daten["quell_id_aus_detail"] = True
        eintraege.setdefault(schluessel, h.Eintrag(
            schluessel=schluessel,
            quell_id=quell_id(host, knoten.group(1)) if knoten else None,
            veroeffentlicht_am=_berlin(tag),
            daten=daten,
        ))
    return list(eintraege.values())


def naechste_seite(inhalt: bytes, seiten_url: str) -> str | None:
    """Link „weiter >>“ der Rubrik-Übersicht (``?page=n``)."""
    doc = h.dokument(inhalt)
    for a in doc.xpath("//a[@href][contains(@href,'page=')]"):
        if re.search(r"weiter|nächste|›|»|>>", h.text(a) or "", re.I):
            return urljoin(seiten_url, a.get("href"))
    return None


class KommunalDvvAdapter(h.ListenAdapter):
    kennung = KENNUNG
    max_seiten = 20
    listen_waechter = True
    abschnitte_einzeln = True  # jede Rubrik gehört einer anderen Stelle (Baden-Baden HTTP 503 am 16.11.2026)

    def abschnitte(self) -> Iterable[str | None]:
        return [f"{s.basis}{pfad}" for s in STELLEN for pfad, _art in s.listen]

    def _liste(self, url: str) -> bytes:
        antwort = self.abrufer.get(url)
        h.antwort_pruefen(antwort, f"Rubrik-Übersicht {url}")
        if b"rubrik-newsuebersicht" not in antwort.content:
            raise RuntimeError(f"Rubrik-Übersicht {url}: keine Meldungsliste des Pressemoduls")
        return antwort.content

    def seiten(self, abschnitt: str | None, modus: Modus, seit: date | None) -> Iterator[list[h.Eintrag]]:
        url: str | None = abschnitt
        gesehen: set[str] = set()
        while url and url not in gesehen and len(gesehen) < self.max_seiten:
            gesehen.add(url)
            inhalt = self._liste(url)
            yield trefferliste(inhalt, url)
            url = naechste_seite(inhalt, url)

    @staticmethod
    def einzel_url(qid: str, version: int | None = None) -> str:
        stelle, knoten = zerlegen(qid)
        return f"{stelle.basis}/{knoten}"

    def _meldung(self, url: str, was: str) -> tuple[bytes, str]:
        antwort = self.abrufer.get(url)
        if antwort.status_code in (404, 410):
            raise LookupError(f"{was}: HTTP {antwort.status_code}, nicht (mehr) veröffentlicht")
        h.antwort_pruefen(antwort, f"Meldung {was}")
        if b'class="pm-detail' not in antwort.content:
            raise LookupError(f"{was}: keine Meldung des Pressemoduls (nicht mehr veröffentlicht?)")
        return antwort.content, quell_id_aus_seite(antwort.content, url)

    def detail(self, eintrag: h.Eintrag) -> tuple[bytes, str, str]:
        url = eintrag.daten.get("url") or self.einzel_url(eintrag.quell_id)
        inhalt, qid = self._meldung(url, eintrag.quell_id or eintrag.schluessel)
        if eintrag.quell_id and qid != eintrag.quell_id:
            raise ValueError(f"{eintrag.schluessel}: Detailseite trägt {qid}")
        return inhalt, self.einzel_url(qid), qid

    def einzel_laden(self, qid: str, version: int | None = None) -> tuple[bytes, str]:
        url = self.einzel_url(qid)
        inhalt, gefunden = self._meldung(url, qid)
        if gefunden != qid:
            raise LookupError(f"{qid}: Adresse zeigt {gefunden}")
        return inhalt, url

    def begleitdateien(self, inhalt: bytes, qid: str) -> list[bytes]:
        pdfs = []
        for url in pdf_links(inhalt, self.einzel_url(qid)):
            antwort = self.abrufer.get(url)
            h.antwort_pruefen(antwort, f"Bekanntmachungs-PDF {qid}")
            if begleit.ist_pdf(antwort.content):
                pdfs.append(antwort.content)
        return pdfs

    def gesamtzahl(self) -> tuple[int, str, int]:
        schluessel = {e.schluessel for url in self.abschnitte() for seite in self.seiten(url, "full", None) for e in seite}
        return len(schluessel), f"Meldungen der {len(list(self.abschnitte()))} Vergabe-Rubriken von {len(STELLEN)} Stellen", 0

    @staticmethod
    def parse(rohdaten: bytes, abgerufen_am: datetime, quell_url: str, **kwargs) -> Bekanntmachung:
        return bekanntmachung_aus_html(rohdaten, abgerufen_am, kwargs.get("veroeffentlicht_am"))


def _knoten(doc) -> str:
    body = h.erstes(doc, "//body[starts-with(@id,'node')]")
    m = re.fullmatch(r"node(\d+)", body.get("id")) if body is not None else None
    if not m or h.erstes(doc, "//div[contains(concat(' ',normalize-space(@class),' '),' pm-detail ')]") is None:
        raise ValueError(f"{KENNUNG}: keine Meldung des Pressemoduls (body#node…, div.pm-detail)")
    return m.group(1)


def quell_id_aus_seite(inhalt: bytes, url: str) -> str:
    return quell_id(host_kurz(url), _knoten(h.dokument(inhalt)))


def _inhalt(doc):
    """Inhaltsbereich der Meldung (``#inhalt``, ersatzweise ``.l-content``)."""
    bereich = h.erstes(doc, "//*[@id='inhalt']")
    if bereich is None:
        bereich = h.erstes(doc, "//*[contains(concat(' ',normalize-space(@class),' '),' l-content ')]")
    if bereich is None:
        raise ValueError(f"{KENNUNG}: kein Inhaltsbereich (#inhalt)")
    return bereich


def pdf_links(inhalt: bytes, basis: str) -> list[str]:
    """PDF-Anhänge der Meldung (``/site/<Auftritt>/get/…pdf``) in der Reihenfolge der Seite."""
    bereich = _inhalt(h.dokument(inhalt))
    links = [urljoin(basis, a) for a in bereich.xpath(".//a/@href") if "/get/" in a and re.search(r"\.pdf(?:$|\?)", a, re.I)]
    return list(dict.fromkeys(links))


def abschnitte(bereich) -> tuple[list[tuple[str, list[str]]], list[str]]:
    """Überschrift (h2/h3) → Textzeilen (Absätze, Listenpunkte) bis zur nächsten Überschrift; dazu alle Zeilen der
    Meldung ohne Rubrik-Fuß (``div.pm-detail``) und Bedienelemente (``.noprint``)."""
    kopie = deepcopy(bereich)
    for weg in kopie.xpath(".//*[contains(@class,'pm-detail') or contains(@class,'noprint')] | .//script | .//style"):
        if weg.getparent() is not None:
            weg.drop_tree()
    teile: list[tuple[str, list[str]]] = []
    for el in kopie.xpath(".//*[self::h2 or self::h3 or self::p or self::li or self::table]"):
        if el.tag != "table" and el.xpath("ancestor::p | ancestor::li | ancestor::table"):
            continue
        zeilen = [z for z in h.zeilen(el) if z]
        if not zeilen:
            continue
        if el.tag in ("h2", "h3"):
            teile.append((" ".join(zeilen).rstrip(":").strip(), []))
        elif teile:
            teile[-1][1].extend(zeilen)
    return teile, [z for z in h.zeilen(kopie) if z]


def _abschnitt(teile: list[tuple[str, list[str]]], muster: re.Pattern) -> list[str]:
    return next((zeilen for ueberschrift, zeilen in teile if muster.search(ueberschrift) and zeilen), [])


def bekanntmachung_aus_html(rohdaten: bytes, abgerufen_am: datetime, veroeffentlicht_am: datetime | None = None) -> Bekanntmachung:
    doc = h.dokument(rohdaten)
    knoten = _knoten(doc)
    og = h.erstes(doc, "//meta[@name='og:url' or @property='og:url']/@content")
    if not og:
        raise ValueError(f"{KENNUNG}: keine Adresse der Meldung (meta og:url)")
    host = host_kurz(og)
    if host not in NACH_HOST:
        raise ValueError(f"{KENNUNG}: Auftritt {host} ist nicht angebunden")
    stelle = NACH_HOST[host]
    bereich = _inhalt(doc)
    titel = h.text(h.erstes(bereich, ".//h1")) or h.erstes(doc, "//meta[@name='og:title' or @property='og:title']/@content")
    teile, zeilen = abschnitte(bereich)
    text = " ".join(zeilen)
    tag = datum_lang(h.text(h.erstes(doc, "//div[contains(@class,'pm-from')]")))
    # Rubrik, zu der die Meldung zurückverweist: eine reine Rubrik legt die Art fest, sonst Art je Meldung
    rubrik = h.erstes(doc, "//div[contains(@class,'pm-detail')]//a[@href]")
    rubrik_pfad = urlsplit(urljoin(og, rubrik.get("href"))).path if rubrik is not None else ""
    rubrik_name = h.text(rubrik) or ""
    art = next((a for pfad, a in stelle.listen if pfad == rubrik_pfad and a), None)
    if kc.ex_post_beleg(titel, text):  # 24.11.2026: das Dokument selbst vor der Rubrik
        art = "vergabebekanntmachung"
    if art is None and len(stelle.listen) == 1:  # Welle 42 (Leinfelden-Echterdingen): eine einzige, reine Rubrik
        art = stelle.listen[0][1]
    if art is None:
        # Abschnitt „Name des beauftragten Unternehmens“ steht weit unten: Überschriften zählen wie der Kopf
        kopf = " ".join(u for u, _ in teile)
        art = "vergabebekanntmachung" if kc.EX_POST.search(kopf) else kc.bekanntmachungsart(titel or "", text, og, stelle.standard_art)

    auftraggeber = _abschnitt(teile, ABSCHNITT_AUFTRAGGEBER)
    # Baden-Baden 3892029: im Abschnitt „… des Auftraggebers“ erst „Vergabestelle:“ (Rechtsamt), dann „Auftraggeber:“
    marke = next((i for i, z in enumerate(auftraggeber) if re.fullmatch(r"Auftraggeber(?:in)?\s*:?", z, re.I)), None)
    if marke is not None:
        auftraggeber = auftraggeber[marke + 1:]
    while auftraggeber and auftraggeber[0].endswith(":"):
        auftraggeber = auftraggeber[1:]
    name = auftraggeber[0] if auftraggeber else None
    adresse = h.adresse_aus_zeilen(auftraggeber[1:5]) if auftraggeber else None
    if not name:
        satz = kc.SATZ_AUFTRAGGEBER.search(f"{titel or ''}\n{text}")
        name = satz.group(1).strip() if satz else None
    verfahren_text = " ".join(_abschnitt(teile, ABSCHNITT_VERFAHREN)) or f"{titel} {text}"
    verfahren = next((wert for muster, wert in kc.VERFAHREN if re.search(muster, verfahren_text, re.I)), None)
    gegenstand = " ".join(_abschnitt(teile, ABSCHNITT_GEGENSTAND)) or None
    orte = _abschnitt(teile, ABSCHNITT_ORT)
    nummer = (NUMMER_TITEL.match(titel or "") or NUMMER_SEITENTITEL.match(h.text(h.erstes(doc, "//head/title")) or "")
              or re.search(r"Vergabe-?\s*(?:Nr\.|nummer)\s*:?\s*([A-Za-z0-9][\w/.\-]*)", text))
    # „01.01.2027 bis 31.12.2027“ (Baden-Baden, Zeitraum der Leistungserbringung)
    zeitraum = re.findall(r"\d{1,2}\.\d{1,2}\.\d{4}", " ".join(_abschnitt(teile, ABSCHNITT_ZEITRAUM)))
    beginn, ende = (h.datum_de(zeitraum[0]), h.datum_de(zeitraum[1])) if len(zeitraum) >= 2 else (None, None)
    if beginn and ende and ende < beginn:
        beginn = ende = None
    # Rubrik „Informationspflicht VOB“ / „… UVgO“ nennt die Vergabeordnung, die Meldung selbst oft nicht
    ordnung = h.vergabeordnung(titel, text) or h.vergabeordnung(rubrik_name)
    if ordnung in ("VOB/A", "VOB/A-EU"):
        auftragsart = "bauleistung"
    elif re.search(r"\blieferung|\bbelieferung", f"{titel} {gegenstand or ''}", re.I):
        auftragsart = "lieferung"
    elif re.search(r"dienstleistung", f"{titel} {gegenstand or ''}", re.I):
        auftragsart = "dienstleistung"
    else:
        auftragsart = "unbekannt"
    unterlagen = next((a for a in bereich.xpath(".//a/@href") if re.match(r"^https?://[\w.-]+\.[a-z]{2,}(?:/\S*)?$", a, re.I)
                       and re.search(r"vergabe24\.de|subreport|dtvp\.de|vergabe\.|evergabe", a, re.I)), None)
    return h.bekanntmachung(
        rohdaten,
        quelle=KENNUNG,
        quell_id=quell_id(host, knoten),
        quell_url=f"{stelle.basis}/{knoten}",
        abgerufen_am=abgerufen_am,
        bekanntmachungsart=art,
        titel=titel,
        auftraggeber_name=name or stelle.name,
        auftraggeber=adresse,
        referenznummer=nummer.group(1).rstrip(".") if nummer else None,
        verfahrensart=verfahren,
        verfahrensart_eforms=h.verfahrensart_eforms(verfahren),
        vergabeordnung=ordnung,
        auftragsart=auftragsart,
        kurzbeschreibung=gegenstand,
        ausfuehrungsorte=[" ".join(orte)] if orte else [],
        ausfuehrungsbeginn=beginn,
        ausfuehrungsende=ende,
        angebotsfrist=kc._frist(text, r"Angebotsfrist|Eingang der Angebote|Angebotsabgabe|Ablauf der Angebotsfrist") if art == "auftragsbekanntmachung" else None,
        eroeffnungstermin=kc._frist(text, r"Öffnung|Eröffnungstermin|Submission") if art == "auftragsbekanntmachung" else None,
        vergabeunterlagen_url=unterlagen,
        veroeffentlicht_am=_berlin(tag) or veroeffentlicht_am,
        volltext="\n".join(zeilen) or None,
        volltext_quelle="seite",
        bundesland="BW",
        land="DE",
    )


def bekanntmachung_aus_datei(rohdaten: bytes, abgerufen_am: datetime, veroeffentlicht_am: datetime | None = None, **_) -> Bekanntmachung:
    return bekanntmachung_aus_html(rohdaten, abgerufen_am, veroeffentlicht_am)
