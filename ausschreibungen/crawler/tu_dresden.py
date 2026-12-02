"""Adapter vergebene Aufträge der TU Dresden (Kennung ``tu-dresden-vergaben``), Welle 47 (2.12.2026).

Befund 1./2.12.2026 (Auswertung der Lücken bei evergabe.de, Entscheidung des Nutzers „Ja, anbinden“): Die Zentrale
Beschaffung (SG 1.2) veröffentlicht unter ``…/sachgebiet-1-2-zentrale-beschaffung/vergebener-auftrag`` die Ex-post-
Informationen nach § 19 Abs. 2 VOL/A als Nachrichten (Plone). Die Liste zeigt neun Einträge je Seite (``?b_start:int=9``,
neueste zuerst; 208 Einträge 2025/26 am 2.12.2026), jeder mit Datum (``div.news-date``), Überschrift (``div.h2``) und
Link auf die Detailseite. Die Detailseite gliedert sich in Felder „Auftraggeber/Beschaffungsstelle“, „Beauftragtes
Unternehmen“, „Vergabeart“, „Art und Umfang der Leistung“, „Zeitraum der Leistungserbringung“ und „Geschäftszeichen“ –
mal als ``<h3>``, mal als einfacher Absatz; manche Felder fehlen. Laufende Ausschreibungen stehen dort nicht (die TU
schreibt über evergabe.de und den Datenservice aus). 205 der 208 Einträge fehlten in der Datenbank.

Quell-ID: letzter Pfadteil der Detailseite (``az-050069-25-sequenzchemikalien``). Veröffentlichung: Datum der Nachricht
(``p.date`` der Detailseite, in der Liste dasselbe).
"""

from __future__ import annotations

import re
from collections.abc import Iterator
from datetime import date, datetime, time

from ausschreibungen.crawler import html_hilfen as h
from ausschreibungen.crawler.basis import Modus
from ausschreibungen.model.schema import Bekanntmachung

KENNUNG = "tu-dresden-vergaben"
LISTE = ("https://tu-dresden.de/tu-dresden/organisation/zentrale-universitaetsverwaltung/dezernat-1-finanzen-und-beschaffung/"
         "sachgebiet-1-2-zentrale-beschaffung/vergebener-auftrag")
JE_SEITE = 9
AUFTRAGGEBER = "Technische Universität Dresden"
TEASER = re.compile(r'<a class="teaser teaser-with-more" href="(' + re.escape(LISTE) + r'/([^"/?#]+))">(.*?)</a>', re.S)
FELDER = {
    "auftraggeber/beschaffungsstelle": "auftraggeber",
    "beauftragtes unternehmen": "unternehmen",
    "vergabeart": "vergabeart",
    "art und umfang der leistung": "leistung",
    "zeitraum der leistungserbringung": "zeitraum",
    "geschäftszeichen": "zeichen",
}


def _mitternacht(tag: date) -> datetime:
    return datetime.combine(tag, time.min, tzinfo=h.BERLIN)


def eintraege_der_liste(roh: bytes) -> list[tuple[str, str, date | None, str]]:
    """(Quell-ID, URL, Datum, Überschrift) je Teaser der Listenseite."""
    text = roh.decode("utf-8", "replace")
    ergebnis: dict[str, tuple[str, str, date | None, str]] = {}
    for url, quell_id, inhalt in TEASER.findall(text):
        datum = re.search(r'news-date">\s*([^<]+)<', inhalt)
        kopf = re.search(r'<div class="h2">(.*?)</div>', inhalt, re.S)
        ueberschrift = h.text(h.dokument(f"<div>{kopf.group(1)}</div>".encode())) if kopf else ""
        ergebnis.setdefault(quell_id, (quell_id, url, h.datum_de(datum.group(1)) if datum else None, ueberschrift or ""))
    return list(ergebnis.values())


def _inhalt(roh: bytes):
    dok = h.dokument(roh)
    return dok, h.erstes(dok, '//div[@id="content-core" and contains(@class, "news-content")]')


def felder(roh: bytes) -> dict[str, str]:
    """Feldname → Text (Zeilen mit „\\n“); Feldnamen als Überschrift oder Absatz, auch „Vergabeart: …“ in einer Zeile."""
    _, inhalt = _inhalt(roh)
    werte: dict[str, list[str]] = {}
    aktuell = None
    for zeile in h.zeilen(inhalt):
        z = h.norm(zeile) or ""
        if not z or z.startswith("Information nach"):
            continue
        name, _, rest = z.partition(":")
        schluessel = FELDER.get(z.rstrip(": ").lower()) or (FELDER.get(name.strip().lower()) if rest.strip() else None)
        if schluessel:
            aktuell = schluessel
            werte.setdefault(aktuell, [])
            if FELDER.get(z.rstrip(": ").lower()) is None:
                werte[aktuell].append(rest.strip())
            continue
        if aktuell:
            werte[aktuell].append(z)
    return {k: "\n".join(v) for k, v in werte.items() if v}


class TuDresdenAdapter(h.ListenAdapter):
    kennung = KENNUNG

    def seiten(self, abschnitt: str | None, modus: Modus, seit: date | None) -> Iterator[list[h.Eintrag]]:
        start = 0
        while True:
            url = LISTE if start == 0 else f"{LISTE}?b_start:int={start}"
            antwort = self.abrufer.get(url)
            h.antwort_pruefen(antwort, "Liste vergebene Aufträge")
            gefunden = eintraege_der_liste(antwort.content)
            if not gefunden:
                if start == 0:
                    raise RuntimeError(f"{KENNUNG}: keine Einträge auf {antwort.url} (Seite umgebaut?)")
                return
            yield [h.Eintrag(schluessel=q, veroeffentlicht_am=_mitternacht(d) if d else None, daten={"url": u, "titel": t}) for q, u, d, t in gefunden]
            if len(gefunden) < JE_SEITE:
                return
            start += JE_SEITE

    def detail(self, eintrag: h.Eintrag) -> tuple[bytes, str, str]:
        url = eintrag.daten.get("url") or self.einzel_url(eintrag.quell_id)
        antwort = self.abrufer.get(url)
        h.antwort_pruefen(antwort, f"Detailseite {eintrag.quell_id}")
        if b"news-content" not in antwort.content:
            raise RuntimeError(f"{KENNUNG}: Detailseite ohne Inhalt {antwort.url} (Seite umgebaut?)")
        return antwort.content, url, eintrag.quell_id

    @classmethod
    def einzel_url(cls, quell_id: str, version: int | None = None) -> str:
        return f"{LISTE}/{quell_id}"

    def einzel_laden(self, quell_id: str, version: int | None = None) -> tuple[bytes, str]:
        inhalt, url, _ = self.detail(h.Eintrag(schluessel=quell_id))
        return inhalt, url

    def gesamtzahl(self) -> tuple[int, str, int]:
        anzahl = sum(len(s) for s in self.seiten(None, "full", None))
        return anzahl, "Einträge der Liste „Vergebener Auftrag“ (alle Seiten)", 0

    @classmethod
    def parse(cls, rohdaten: bytes, abgerufen_am: datetime, quell_url: str, **kwargs) -> Bekanntmachung:
        return bekanntmachung_aus_datei(rohdaten, abgerufen_am, kwargs.get("veroeffentlicht_am"))


def bekanntmachung_aus_datei(rohdaten: bytes, abgerufen_am: datetime, veroeffentlicht_am: datetime | None = None, **_) -> Bekanntmachung:
    dok, inhalt = _inhalt(rohdaten)
    if inhalt is None:
        raise ValueError(f"{KENNUNG}: Detailseite ohne Inhaltsbereich")
    url = h.erstes(dok, '//link[@rel="canonical"]/@href') or h.erstes(dok, '//meta[@property="og:url"]/@content')
    pfad = h.erstes(dok, '//nav//li[@aria-current="page"]/@data-path')
    quell_id = (str(url or pfad or "").rstrip("/").rsplit("/", 1)[-1]) or None
    if not quell_id:
        raise ValueError(f"{KENNUNG}: Detailseite ohne Adresse")
    w = felder(rohdaten)
    kopf = h.text(h.erstes(dok, '//h1[contains(@class, "documentFirstHeadig")]')) or ""
    kopf = kopf.replace("\xad", "")
    zeichen = h.norm((w.get("zeichen") or "").replace("\n", " ")) or None
    az = re.match(r"^\s*AZ[\s_]*([0-9]{6}/[0-9]{2}X?)\s*[-–]?\s*", kopf, re.I)
    titel = h.norm(kopf[az.end():] if az else kopf) or h.norm((w.get("leistung") or "").replace("\n", " "))
    if not titel:
        raise ValueError(f"{KENNUNG}: {quell_id} ohne Titel")
    referenz = zeichen or (f"AZ {az.group(1)}" if az else None)
    tag = h.datum_de(h.text(h.erstes(dok, '//p[@class="date"]/span')))
    verfahren = h.norm((w.get("vergabeart") or "").split("\n")[0]) or None
    zeitraum = w.get("zeitraum") or ""
    # „21.07.2025 - 29.10.2025“, „bis 30.06.2025“, „27.03.-02.06.2025“ (Beginn ohne Jahr), „10.11.2025 - 2026“, „51. KW 2026“:
    # nur vollständige Daten; ein einzelnes Datum hinter „bis“ oder einem Strich ist das Ende
    daten = re.findall(r"(?<![\d.])\d{1,2}\.\d{1,2}\.\d{4}", zeitraum)
    beginn = ende = None
    # Erstabruf 2.12.2026: „Veranstaltung vom 17.05.2027 – 21.05.2027, vorbereitende Leistungen ab 16.12.2025“ (drei Daten,
    # frühestes bis spätestes); „29.11.2025-18.12.2024“ (Ende vor Beginn, Tippfehler der Seite) bleibt leer
    tage = sorted(d for d in (h.datum_de(x) for x in daten) if d)
    if len(daten) == 2 and h.datum_de(daten[0]) and h.datum_de(daten[1]) and h.datum_de(daten[1]) < h.datum_de(daten[0]):
        pass
    elif len(tage) >= 2:
        beginn, ende = tage[0], tage[-1]
    elif daten:
        vorher = zeitraum[: zeitraum.find(daten[0])]
        if re.search(r"bis|[-–]", vorher, re.I):
            ende = h.datum_de(daten[0])
        else:
            beginn = h.datum_de(daten[0])
    text = "\n".join(z for z in (h.norm(x) for x in h.zeilen(inhalt)) if z)
    leistung = h.norm((w.get("leistung") or "").replace("\n", " "))
    return h.bekanntmachung(
        rohdaten,
        quelle=KENNUNG,
        quell_id=quell_id,
        quell_url=f"{LISTE}/{quell_id}",
        abgerufen_am=abgerufen_am,
        bekanntmachungsart="vergabebekanntmachung",
        titel=titel,
        referenznummer=referenz,
        auftraggeber_name=AUFTRAGGEBER,
        auftraggeber=h.Adresse(strasse="Mommsenstraße 6", plz="01069", ort="Dresden", land="DE"),
        verfahrensart=verfahren,
        verfahrensart_eforms=h.verfahrensart_eforms(verfahren),
        vergabeordnung=h.vergabeordnung(verfahren, text[:200]) or "VOL/A",
        eu=False,
        auftragsart=h.auftragsart(leistung),
        kurzbeschreibung=leistung,
        ausfuehrungsbeginn=beginn,
        ausfuehrungsende=ende,
        veroeffentlicht_am=_mitternacht(tag) if tag else veroeffentlicht_am,
        volltext=text,
        volltext_quelle="seite",
        bundesland="SN",
        land="DE",
    )
