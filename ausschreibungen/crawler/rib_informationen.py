"""Adapter RIB „Informationen“ (Ex-post-Vergabeinformationen auf meinauftrag.rib.de, Kennung
``meinauftrag-rib-informationen``), Welle 9 (14.11.2026).

Befund 14.11.2026: Neben den Bekanntmachungen (``/public/publications``, Adapter ``meinauftrag_rib``) führt RIB einen
eigenen Bereich mit Informationen über vergebene Aufträge (§ 20 Abs. 3 VOB/A, § 30 UVgO) aller Mandanten (Berlin,
GMSH, Hannover, Bayern, RIB eVergabe, Stuttgart, Wuppertal): ``/public/InformationsFrame``, 3.832 Einträge,
20 je Seite nach Publikationsdatum absteigend, weitere per ``POST /public/nextInformation`` (``offset``, ``filter=0``,
``collapse=true``, ``YII_CSRF_TOKEN`` aus der Seite; Antwort JSON ``{"success": true, "items": "<li …>"}``), wie bei
den Bekanntmachungen. Vergabestellen wie vergabe.bayern.de binden denselben Frame mit Mandantenfilter ein.

Es gibt keine Detailseite: Jeder Eintrag (``<li id="<n>">``) enthält alles, was RIB zeigt – Vergabenummer und
Bezeichnung (zusammen fett), Vergabestelle, Vergabeverfahren, Maßnahme, Ausführungsort, Anschrift und Kontakt des
Auftraggebers, beauftragtes Unternehmen, Publikationsdatum und oft ein Formblatt-PDF (z. B.
``my.vergabe.bayern.de/remote/vergabeinformation.pdf.php?id=…``). Rohdatei ist deshalb das unveränderte
``<li>``-Element aus der Listenantwort; das PDF ist Begleitdatei (Volltext).

Das Publikationsdatum nennt nur Tag und Monat. Das Jahr leitet der Adapter aus der Reihenfolge ab (die Liste ist
absteigend sortiert: springt der Monat nach oben, beginnt das Vorjahr); der Server-Import nimmt das Datum aus dem
Ablagepfad. Vergabenummer und Bezeichnung lassen sich nicht verlässlich trennen („T 12382 B 2026 VOB …“, „26 1279603
0030 …“); der Titel ist deshalb die ganze fette Zeile, die Vergabenummer bleibt leer.
"""

from __future__ import annotations

import json
import re
from collections.abc import Iterator
from datetime import date, datetime

from ausschreibungen.crawler import begleit
from ausschreibungen.crawler import html_hilfen as h
from ausschreibungen.crawler import meinauftrag_rib as mr
from ausschreibungen.crawler.basis import Modus
from ausschreibungen.model.schema import Bekanntmachung

KENNUNG = "meinauftrag-rib-informationen"
BASIS_URL = mr.BASIS_URL
LISTE = f"{BASIS_URL}/public/InformationsFrame"
NACHLADEN = f"{BASIS_URL}/public/nextInformation"
EINZEL = f"{BASIS_URL}/public/informations/{{id}}"
LI_ANFANG = re.compile(r'<li id="(\d+)">')
MAX_SEITEN = 250
EINZEL_SEITEN = 25  # Golden-Prüfung: so viele Listenseiten (je 20) durchsuchen
# Beschriftungen deutsch (Accept-Language: de) und englisch
FELDER = {
    "vergabeverfahren": ("Vergabeverfahren", "Tender Procedures"),
    "massnahme": ("Massnahme", "Maßnahme", "Project"),
    "ort": ("Ausführungsort", "Execution place"),
    "auftraggeber": ("Auftraggeber Daten", "Client data"),
    "unternehmen": ("Beauftragtes Unternehmen", "Awarded Company"),
}
MONATE = {**mr.MONATE, **{m: i for i, m in enumerate(("january", "february", "march", "april", "may", "june", "july", "august", "september", "october", "november", "december"), start=1)}}


def einzel_url(quell_id: str) -> str:
    return EINZEL.format(id=quell_id)


def li_elemente(text: str) -> list[tuple[str, str]]:
    """(Kennung, unverändertes ``<li id="<n>">…</li>``) in der Reihenfolge der Antwort."""
    ergebnis = []
    for m in LI_ANFANG.finditer(text):
        ende = text.find("</li>", m.end())
        if ende >= 0:
            ergebnis.append((m.group(1), text[m.start(): ende + len("</li>")]))
    return ergebnis


def tag_und_monat(fragment: str) -> tuple[int, int] | None:
    li = h.dokument(fragment.encode("utf-8"))
    tag = h.text(h.erstes(li, "//div[contains(@class,'meta')]/div[@class='date']"))
    monat = (h.text(h.erstes(li, "//div[contains(@class,'meta')]/div[@class='month']")) or "").split()
    if tag and tag.isdigit() and monat and monat[0].lower() in MONATE:
        return int(tag), MONATE[monat[0].lower()]
    return None


class JahrAusReihenfolge:
    """Jahr zu (Tag, Monat) in einer absteigend sortierten Liste: Start im laufenden Jahr (liegt der erste Monat nach
    dem heutigen, im Vorjahr); steigt der Monat gegenüber dem vorigen Eintrag, beginnt das Vorjahr."""

    def __init__(self, heute: date) -> None:
        self.heute, self.jahr, self.voriger = heute, None, None

    def datum(self, tag: int, monat: int) -> datetime | None:
        if self.jahr is None:
            self.jahr = self.heute.year if (monat, tag) <= (self.heute.month, self.heute.day) else self.heute.year - 1
        elif monat > self.voriger:
            self.jahr -= 1
        self.voriger = monat
        try:
            return datetime(self.jahr, monat, tag, tzinfo=h.BERLIN)
        except ValueError:
            return None


class RibInformationenAdapter(h.ListenAdapter):
    kennung = KENNUNG

    def _trefferliste(self):
        antwort = self.abrufer.get(LISTE)
        h.antwort_pruefen(antwort, "Informationen")
        return antwort, mr.CSRF.search(antwort.text)

    def _nachladen(self, offset: int, token: str) -> str:
        antwort = self.abrufer.post(
            NACHLADEN,
            data={"offset": str(offset), "filter": "0", "search": "", "collapse": "true", "YII_CSRF_TOKEN": token},
            headers={"Referer": LISTE, "X-Requested-With": "XMLHttpRequest"},
        )
        h.antwort_pruefen(antwort, f"Nachladen ab {offset}")
        return mr.nachladen_items(antwort.text, offset, antwort.status_code, antwort.headers.get("content-type", ""))

    def _seiten_roh(self) -> Iterator[list[tuple[str, str]]]:
        antwort, token = self._trefferliste()
        gesamt = int(mr.GESAMT.search(antwort.text).group(1)) if mr.GESAMT.search(antwort.text) else None
        elemente = li_elemente(antwort.text)
        geladen = len(elemente)
        yield elemente
        for _ in range(MAX_SEITEN):
            if not token or not elemente or (gesamt is not None and geladen >= gesamt):
                return
            try:
                items = self._nachladen(geladen, token.group(1))
            except RuntimeError:
                # wie bei den Bekanntmachungen: abgelaufene Sitzung → Liste neu laden, Offset wiederholen
                _, token = self._trefferliste()
                if not token:
                    raise
                items = self._nachladen(geladen, token.group(1))
            elemente = li_elemente(items)
            geladen += len(elemente)
            yield elemente

    def seiten(self, abschnitt: str | None, modus: Modus, seit: date | None) -> Iterator[list[h.Eintrag]]:
        jahr = JahrAusReihenfolge(h.heute_berlin())
        for elemente in self._seiten_roh():
            eintraege = []
            for quell_id, fragment in elemente:
                tm = tag_und_monat(fragment)
                eintraege.append(h.Eintrag(schluessel=quell_id, veroeffentlicht_am=jahr.datum(*tm) if tm else None, daten={"li": fragment}))
            yield eintraege

    def detail(self, eintrag: h.Eintrag) -> tuple[bytes, str, str]:
        # Keine Detailseite: Rohdatei ist das <li>-Element der Liste
        return eintrag.daten["li"].encode("utf-8"), einzel_url(eintrag.quell_id), eintrag.quell_id

    def einzel_url(self, quell_id: str, version: int | None = None) -> str:
        return einzel_url(quell_id)

    def einzel_laden(self, quell_id: str, version: int | None = None) -> tuple[bytes, str]:
        """Für die Golden-Prüfung: die neuesten Listenseiten nach dem Eintrag durchsuchen."""
        for nummer, elemente in enumerate(self._seiten_roh()):
            for kennung, fragment in elemente:
                if kennung == quell_id:
                    return fragment.encode("utf-8"), einzel_url(quell_id)
            if nummer + 1 >= EINZEL_SEITEN:
                break
        raise LookupError(f"{quell_id}: in den neuesten {EINZEL_SEITEN * 20} Informationen nicht gefunden")

    def begleitdateien(self, inhalt: bytes, quell_id: str) -> list[bytes]:
        pdfs = []
        for url in pdf_links(inhalt):
            antwort = self.abrufer.get(url)
            h.antwort_pruefen(antwort, f"Formblatt-PDF {quell_id}")
            if not begleit.ist_pdf(antwort.content):
                raise RuntimeError(f"Formblatt-PDF {quell_id}: kein PDF ({antwort.headers.get('content-type')})")
            pdfs.append(antwort.content)
        return pdfs

    def gesamtzahl(self) -> tuple[int, str, int]:
        antwort, _ = self._trefferliste()
        m = mr.GESAMT.search(antwort.text)
        if not m:
            raise RuntimeError("Trefferzahl nicht gefunden")
        return int(m.group(1)), "Informationen über vergebene Aufträge laut Liste (totalEntries)", 0

    @staticmethod
    def parse(rohdaten: bytes, abgerufen_am: datetime, quell_url: str, **kwargs) -> Bekanntmachung:
        return bekanntmachung_aus_html(rohdaten, abgerufen_am, kwargs.get("veroeffentlicht_am"))


def pdf_links(inhalt: bytes) -> list[str]:
    links = h.dokument(inhalt).xpath("//div[contains(@class,'InformationFileList')]//a[@href]/@href")
    return [l for l in dict.fromkeys(links) if l.startswith("https://") and ".pdf" in l]


def _felder(li) -> dict[str, list[str]]:
    """Beschriftung (``div.info-label``) → Zeilen bis zur nächsten Beschriftung."""
    felder: dict[str, list[str]] = {}
    for label in li.xpath(".//div[contains(@class,'info-label')]"):
        name = h.text(label)
        zeilen = []
        for geschwister in label.itersiblings():
            if "info-label" in (geschwister.get("class") or ""):
                break
            zeilen.extend(h.zeilen(geschwister))
        if name:
            felder.setdefault(name, zeilen)
    return felder


def _feld(felder: dict[str, list[str]], schluessel: str) -> list[str]:
    for name in FELDER[schluessel]:
        if name in felder:
            return felder[name]
    return []


def bekanntmachung_aus_html(rohdaten: bytes, abgerufen_am: datetime, veroeffentlicht_am: datetime | None = None) -> Bekanntmachung:
    doc = h.dokument(rohdaten)
    li = h.erstes(doc, "//li[@id]")
    if li is None or not (li.get("id") or "").isdigit() or h.erstes(li, ".//div[contains(@class,'item-left')]") is None:
        raise ValueError(f"{KENNUNG}: kein Informationseintrag (li mit numerischer id)")
    quell_id = li.get("id")
    f = _felder(li)
    verfahren = " ".join(_feld(f, "vergabeverfahren")) or None
    ordnung = h.vergabeordnung(verfahren)
    auftraggeber_zeilen = _feld(f, "auftraggeber")
    kontakt = {}
    anschrift = []
    for z in auftraggeber_zeilen:
        m = re.match(r"^(Telefon|Phone|Tel\.?|Fax|E-Mail|Email)\s*:\s*(.*)$", z, re.I)
        if m:
            kontakt[m.group(1).lower()] = m.group(2).strip() or None
        else:
            anschrift.append(z)
    # Vergabestelle: erster Text der grauen Zeile (dahinter das Menü „Weitere Aufträge von …“)
    stelle = h.erstes(li, ".//div[contains(@class,'text-muted')]")
    name = h.norm(stelle.text) if stelle is not None else None
    ort = " ".join(_feld(f, "ort")) or None
    massnahme = " ".join(_feld(f, "massnahme")) or None
    return h.bekanntmachung(
        rohdaten,
        quelle=KENNUNG,
        quell_id=quell_id,
        quell_url=einzel_url(quell_id),
        abgerufen_am=abgerufen_am,
        bekanntmachungsart="vergabebekanntmachung",
        titel=h.text(h.erstes(li, ".//div[contains(@class,'item-left')]//strong")),
        auftraggeber_name=name,
        auftraggeber=h.adresse_aus_zeilen(anschrift),
        kontakt=h.kontakt(telefon=kontakt.get("telefon") or kontakt.get("phone") or kontakt.get("tel") or kontakt.get("tel."), email=kontakt.get("e-mail") or kontakt.get("email")),
        verfahrensart=verfahren,
        verfahrensart_eforms=h.verfahrensart_eforms(verfahren),
        vergabeordnung=ordnung,
        ausfuehrungsorte=[ort] if ort else [],
        kurzbeschreibung=massnahme,
        auftragsart=h.auftragsart(ordnung if ordnung in ("VOB/A", "VOB/A-EU") else None),
        veroeffentlicht_am=veroeffentlicht_am,
        volltext=h.volltext(li, entfernen=(".//div[contains(@class,'dropdown-menu')]",)),
        volltext_quelle="seite",
        land="DE",
    )


def bekanntmachung_aus_datei(rohdaten: bytes, abgerufen_am: datetime, veroeffentlicht_am: datetime | None = None, **_) -> Bekanntmachung:
    return bekanntmachung_aus_html(rohdaten, abgerufen_am, veroeffentlicht_am)
