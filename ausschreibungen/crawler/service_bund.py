"""Adapter service.bund.de (Ausschreibungen des Bundesportals; Kennung ``service-bund``), Welle 22 (22.11.2026),
seit 08.12.2026 für das neu gebaute Portal.

**Neubau (Befund 08.12.2026, Fehlerbericht des Nachtlaufs 07./08.12.):** Das Portal läuft seit dem 07.12.2026 auf TYPO3
(Erweiterungen ``tx_solr`` für die Listen, ``tx_tenders`` für die Detailseiten). Die alten Adressen (``Content/DE/
Ausschreibungen/Suche/Formular.html``, ``IMPORTE/Ausschreibungen/…``) leiten auf ``service.bund.de`` ohne ``www`` und
enden dort mit HTTP 404; der Nachtlauf vom 07.12. lud 0 Einträge.

* **Listen:** ``/ausschreibungen?tx_solr[tenderType]=open|awarded&tx_solr[sort]=created desc&tx_solr[page]=<Seite>``,
  15 Zeilen je Seite (08.12.2026: 8.732 laufende, 13.863 vergebene Einträge), Zahl der Seiten im Link „Letzte
  Suchergebnisseite“. Je Zeile Titel, Vergabestelle, Leistung, Vergabeordnung, Ort (mit PLZ), Angebotsfrist und der Link
  zur Detailseite. Bis 10.12.2026 kein Veröffentlichungsdatum (``veroeffentlicht_am`` bleibt dann leer, es wird nichts
  geschätzt); seit 11.12.2026 trägt jede Zeile „Veröffentlichungsdatum: TT.MM.JJJJ“ (``results-list__publication-date``),
  das als ``veroeffentlicht_am`` gilt (Befund 21.12.2026: 12.000 Zeilen seit dem Neubau ohne Datum, darum ohne Gruppe).
* **Detailseite:** ``/ausschreibungen/ausschreibungen-detail?…[tenderUid]=<Nr>&cHash=<Prüfsumme>``. Ohne die Prüfsumme
  liefert TYPO3 eine andere, zwischengespeicherte Ausschreibung (Befund 08.12.: Nr. 23822 ohne ``cHash`` zeigte Nr. 23641);
  der Adapter nimmt deshalb nur Links aus der Liste und prüft die Nummer der geladenen Seite. Inhalt: Titel, Vergabestelle
  (teils mit Land davor, „Thüringen: …“), Merkmale (Leistung, „National“/„EU-Weit“, Verfahren oder „Vergebener Auftrag“,
  Vergabeordnung), CPV-Code, Erfüllungsort, Ausschreibungsfrist, Beschreibung und der Link zur Quellplattform.
* **Quell-ID:** ``tender/<Nr>``. Die Nummern des Neubaus haben keinen Bezug zu den alten Pfaden; dieselbe Bekanntmachung
  kann im Bestand also unter der alten und der neuen Quell-ID stehen. Die alten Links werden umgeschrieben (Entscheidung des
  Nutzers 08.12.2026): seit 13.12.2026 führt der Import eine neue Seite als nächste Version der alten Zeile fort, wenn beide
  dieselbe Bekanntmachung der Quellplattform verlinken, und ``ausschreibungen service-bund-alt`` holt das für den Bestand nach
  (``importer/service_bund_alt.py``).
* **Umfang und Abstand (Entscheidung des Nutzers 08.12.2026):** alles nachholen, neueste zuerst, mit 5 s Abstand. Jeder
  Lauf liest beide Listen im Wechsel von vorn, bis eine Seite nichts Unbekanntes mehr hat, und setzt danach den Rückstand
  an der gemerkten Seite fort (Fortschritt ``neu-<Liste>``), bis die letzte Seite erreicht ist.
* **Anriss nachladen (09.12.2026):** Das Bekanntmachungs-PDF der verlinkten Quellplattform (Staatsanzeiger, subreport ELViS,
  cosinex-Projektraum, Deutsche eVergabe) wird Begleitdatei, beim Crawl und mit ``volltext-nachladen service-bund``; eigener
  Abrufer mit 5 s je Host, gesperrte Hosts nie (Abschnitt „Bekanntmachungs-PDFs der Quellplattform“ unten).

Die Rohdateien des alten Portals (bis 06.12.2026) bleiben lesbar (Neueinlesen des Bestands); ihr Aufbau steht unten.

--- Altes Portal (Government Site Builder, bis 06.12.2026) ---

Befund 22.11.2026 (Kommunal-Scan-Sitzung, Notiz ``landes-pflichtmedien-2026-11-22.md``; in der Hauptsession live
nachgeprüft): service.bund.de ist der bundesweite Anker für unterschwellige Bekanntmachungen (§ 28 Abs. 1 UVgO, in
Schleswig-Holstein für Bau Pflicht). Das Portal übernimmt die Bekanntmachungen vieler Plattformen (Pfad
``IMPORTE/Ausschreibungen/<Einspeisequelle>/<Jahr>/<Monat>/<Kennung>.html``; ``editor`` = direkt im bund.de-Editor
eingestellt, mit einer Ebene für die Organisation). Der Datenservice übernimmt bund.de schon (Übernahmen mit numerischer
Kennung), aber nicht vollständig: Im Fenster ab 1.10.2026 fehlten uns 750 von 15.482 Einträgen (4,8 %), vor allem
``editor`` (Bundesforschung, NATO), vergebene Aufträge von ``healyhudson``, ``aumass``, Bayern (``obb``, ``asp``,
``baysol``), Berlin ``svb`` und subreport. Der Adapter ist der Lückenfüller dafür; das Übrige ist Überschneidung und dient
der Messung.

* **Listen** (ohne Konto): ``Content/DE/Ausschreibungen/Suche/Formular.html?nn=4641482&resultsPerPage=100&gtp=
  4642258_list=<Seite>``, laufende Ausschreibungen (``type=0``, Standard) und vergebene Aufträge (``&type=1&searchResult
  =true``), 100 Zeilen je Seite, Anzeige „<Seite> von <Seiten>“, streng nach Veröffentlichung absteigend (Befund
  22.11.2026, 31.210 Zeilen ohne Ausreißer). Je Zeile Pfad, voller Titel (``title``-Attribut; die Überschrift ist
  gekürzt), Vergabestelle, Veröffentlichung (TT.MM.JJ) und Angebotsfrist. Die dritte Liste (``type=2``, vergebene
  Aufträge von evergabe-online.de) bleibt weg: evergabe-online ist selbst angebunden, seit 24.11.2026 auch mit seiner
  Liste der vergebenen Aufträge (``/search/awardedProcedure.html``).
* **Detailseite** ``IMPORTE/…html``: Titel, „Vergabestelle:“, Kurzinfo (Leistungen und Erzeugnisse,
  Ausschreibungsweite, Vergabeverfahren, Vergabeart, Angebotsfrist, Erfüllungsort, CPV-Code), Beschreibung und der Link
  „Bekanntmachung“ zur Quellplattform. Bei vergebenen Aufträgen heißt die Vergabeart „Vergebener Auftrag“.
* **Doppelt:** subreport speist jede Bekanntmachung zweimal ein (``subreport`` und ``subreport15``, gleicher Rest des
  Pfads, 1.437 Fälle am 22.11.2026). Die Quell-ID nennt beide ``subreport/…``; geladen wird die zuerst gelistete.
* **Zeitraum (Entscheidung des Nutzers 22.11.2026):** nur Einträge ab ``AB`` (1.10.2026), dem Fenster, in dem die DB auch
  die Datenservice-Daten hat. Der erste Durchgang liest jede Liste bis dorthin und vermerkt das im Status
  (``rueckstand-<Liste>``); danach liest der inkrementelle Lauf nur ``NACHLAUF_TAGE`` zurück (späte Übernahmen mit älterem
  Datum) und darüber hinaus nur, solange eine Seite noch Unbekanntes enthält.
* **Reihenfolge (Entscheidung des Nutzers 27.11.2026):** Beide Listen im Wechsel, Seite um Seite. Bis dahin las jeder
  Lauf erst die laufenden Ausschreibungen; das Zeitbudget (3 h, ~1.000 Detailseiten bei 10 s) endete immer im Rückstand
  von Liste 0, die vergebenen Aufträge kamen nie an (Befund der Kommunal-Scan-Sitzung 27.11.: 1 Vergabe bei 4.274
  Ausschreibungen). Im Rückstand zuerst ein Vorrang-Durchgang je Liste: nur Einspeisequellen mit eigenem Bestand
  (``VORRANG``) und Einträge der letzten ``NACHLAUF_TAGE`` Tage; die Übernahmen, die der Datenservice schon hat, folgen im
  vollen Durchgang (Status ``vorrang-<Liste>`` bzw. ``rueckstand-<Liste>``).
* **Abstand (Entscheidung des Nutzers 22.11.2026):** 10 s, obwohl die robots.txt 30 s verlangt und die Suche sperrt
  (Testphase, ``config/service-bund.yaml``).

Rohdatei = ZIP mit ``zeile.html`` (die Listenzeile, byte-genauer Ausschnitt; leer beim Einzelabruf des Golden-Sets),
``seite.html`` (die Detailseite, unverändert) und ``abruf.json`` (Liste, Pfad). Quell-ID ist der Pfad ohne
``IMPORTE/Ausschreibungen/`` und ``.html``.
"""

from __future__ import annotations

import html
import io
import json
import re
import time
import zipfile
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from datetime import date, datetime
from urllib.parse import urljoin, urlsplit

import httpx

from ausschreibungen.config import PlattformKonfiguration
from ausschreibungen.crawler import begleit
from ausschreibungen.crawler import deutsche_evergabe as de
from ausschreibungen.crawler import doe
from ausschreibungen.crawler import dtvp
from ausschreibungen.crawler import html_hilfen as h
from ausschreibungen.crawler.basis import Modus
from ausschreibungen.crawler.http import Abrufer, HostGesperrt
from ausschreibungen.model.schema import Adresse, Bekanntmachung

KENNUNG = "service-bund"
BASIS = "https://www.service.bund.de/"  # altes Portal (Quell-URLs des Bestands bis 06.12.2026)
DOPPELT = {"subreport15": "subreport"}
PFAD =re.compile(r"^IMPORTE/Ausschreibungen/([^;?#\s]+?)\.html")
SUBREPORT = re.compile(r"^subreport/\d+/\d+/(E\d{6,})$")
BI_MEDIEN = re.compile(r"^bi-medien[a-z-]*/\d+/\d+/(D4\d{8})$")
ZEILE = re.compile(rb"<li>\s*<a href=\"IMPORTE/Ausschreibungen/.*?</li>", re.S)
SEITEN = re.compile(r"(\d+)\s+von\s+(\d+)")
NUTS = re.compile(r",?\s*NUTS(?:-Code)?:?\s*(DE[0-9A-G][0-9A-Z]{0,2})\b")
ZIP_ZEIT = (2026, 1, 1, 0, 0, 0)
LAENDER = {
    "Baden-Württemberg": "BW", "Bayern": "BY", "Berlin": "BE", "Brandenburg": "BB", "Bremen": "HB", "Hamburg": "HH",
    "Hessen": "HE", "Mecklenburg-Vorpommern": "MV", "Niedersachsen": "NI", "Nordrhein-Westfalen": "NW",
    "Rheinland-Pfalz": "RP", "Saarland": "SL", "Sachsen": "SN", "Sachsen-Anhalt": "ST", "Schleswig-Holstein": "SH",
    "Thüringen": "TH",
}
LEISTUNG = {"Bauleistungen": "bauleistung", "Lieferleistungen": "lieferung", "Dienstleistungen": "dienstleistung",
            "Forschung und Entwicklung": "dienstleistung"}
# Vergabeart der vergebenen Aufträge: „Vergebener Auftrag“ (fast alle), „Auftragsvergabe“ (Berlin svb); kein Verfahren
VERGEBEN = ("Vergebener Auftrag", "Auftragsvergabe")
# Ex-post-Texte, die als laufende Ausschreibung eingestellt sind (DLR im Editor: „§ 30 UVgO Vergabebekanntmachung bereits
# vergebener Aufträge“ mit Vergabeart „Verhandlungsvergabe“, Befund 22.11.2026)
EXPOST = re.compile(r"Vergabebekanntmachung bereits vergebener Aufträge|Name des beauftragten Unternehmens|"
                    r"Information über (?:die )?(?:beschränkte Ausschreibungen|freihändige Vergaben|erteilte Aufträge)", re.I)


def quell_id(pfad: str) -> str:
    """``IMPORTE/Ausschreibungen/subreport15/2026/11/E15689262.html`` → ``subreport/2026/11/E15689262``."""
    m = PFAD.match(pfad)
    if not m:
        raise ValueError(f"kein bund.de-Pfad: {pfad[:120]}")
    quelle, _, rest = m.group(1).partition("/")
    return f"{DOPPELT.get(quelle, quelle)}/{rest}"


def detail_url(pfad: str) -> str:
    m = PFAD.match(pfad)
    if not m:
        raise ValueError(f"kein bund.de-Pfad: {pfad[:120]}")
    return f"{BASIS}IMPORTE/Ausschreibungen/{m.group(1)}.html"


def einspeisequelle(qid: str) -> str:
    return qid.split("/", 1)[0]


def _tag(wert: date | None) -> datetime | None:
    return datetime(wert.year, wert.month, wert.day, tzinfo=h.BERLIN) if wert else None


def _weich(wert: str | None) -> str | None:
    """Text ohne weiche Trennstriche (die Überschriften tragen ``&shy;`` in jedem Wort)."""
    return h.norm(wert.replace("\xad", "")) if wert else None


# ---------------------------------------------------------------- Liste


@dataclass
class Zeile:
    pfad: str
    quell_id: str
    titel: str | None
    vergabestelle: str | None
    veroeffentlicht: date | None
    frist: date | None
    roh: bytes


def zeilen_der_liste(rohdaten: bytes) -> tuple[list[Zeile], int | None]:
    """Zeilen einer Listenseite und die Zahl der Seiten („1 von 136“); ``None``, wenn die Seitenzahl fehlt."""
    doc = h.dokument(rohdaten)
    seiten = SEITEN.search(h.text(h.erstes(doc, "//div[contains(@class,'pager')]/p")) or "")
    roh = ZEILE.findall(rohdaten)
    knoten = doc.xpath("//ul[@class='result-list']/li")
    if len(roh) != len(knoten):
        raise RuntimeError(f"Liste: {len(roh)} Zeilen in den Bytes, {len(knoten)} im Dokument (umgebaut?)")
    zeilen = []
    for li, bytes_ in zip(knoten, roh):
        a = h.erstes(li, "./a[@href]")
        if a is None:
            raise RuntimeError("Listenzeile ohne Verweis (umgebaut?)")
        pfad = a.get("href")
        m = re.match(r"(?s)Zur Ausschreibung\s*'(.*)'$", a.get("title") or "")  # mit geschütztem Leerzeichen
        titel = _weich(html.unescape(m.group(1))) if m else _weich(re.sub(r"^Ausschreibung\s*", "", h.text(h.erstes(a, ".//h3")) or ""))
        stelle = h.text(h.erstes(a, ".//p[em[normalize-space()='Vergabestelle']]"))
        zeilen.append(Zeile(
            pfad=pfad,
            quell_id=quell_id(pfad),
            titel=titel,
            vergabestelle=_weich(re.sub(r"^Vergabestelle\s*", "", stelle)) if stelle else None,
            veroeffentlicht=h.datum_de(h.text(h.erstes(a, ".//div[@aria-labelledby='date']/p"))),
            frist=h.datum_de(h.text(h.erstes(a, ".//div[@aria-labelledby='location']/p"))),
            roh=bytes_,
        ))
    return zeilen, int(seiten.group(2)) if seiten else None


# ---------------------------------------------------------------- Rohdatei


def buendel(zeile: bytes, seite: bytes, abruf: dict) -> bytes:
    puffer = io.BytesIO()
    teile = (("zeile.html", zeile), ("seite.html", seite),
             ("abruf.json", json.dumps(abruf, ensure_ascii=False, sort_keys=True).encode("utf-8")))
    with zipfile.ZipFile(puffer, "w", zipfile.ZIP_DEFLATED) as archiv:
        for name, inhalt in teile:
            info = zipfile.ZipInfo(name, date_time=ZIP_ZEIT)
            info.compress_type = zipfile.ZIP_DEFLATED
            archiv.writestr(info, inhalt)
    return puffer.getvalue()


def entbuendeln(rohdaten: bytes) -> tuple[bytes, bytes, dict]:
    with zipfile.ZipFile(io.BytesIO(rohdaten)) as archiv:
        return archiv.read("zeile.html"), archiv.read("seite.html"), json.loads(archiv.read("abruf.json"))


# ---------------------------------------------------------------- Detail


def kurzinfo(doc) -> dict[str, list[str]]:
    """``dt`` → Zeilen des ``dd`` aus „Kurzinfo“ (Erfüllungsort: PLZ, Ort, Land je eine Zeile)."""
    ergebnis: dict[str, list[str]] = {}
    for dt in doc.xpath("//section[contains(@class,'shortlist')]//dl/dt"):
        dd = h.erstes(dt, "following-sibling::dd[1]")
        if dd is None:
            continue
        for a in dd.xpath(".//a[contains(@class,'map')]"):
            a.drop_tree()
        # Zeilen nach den Umbrüchen im Quelltext: „73230 / Kirchheim unter Teck / Baden-Württemberg“ steht ohne Tags
        ergebnis.setdefault(_weich(h.text(dt)) or "", [z for z in (_weich(x) for x in dd.text_content().split("\n")) if z])
    return ergebnis


def _beschreibung(inhalt) -> str | None:
    """Text zwischen dem Hinweiskasten und „Weitere Informationen“: Kinder von ``div.text`` zwischen den Kommentaren
    ``Ausschreibung einfügen`` und ``Ausschreibung ende``."""
    text_ = h.erstes(inhalt, ".//div[@class='text']")
    if text_ is None:
        return None
    teile: list[str] = []
    drin = False
    for kind in text_:
        if not isinstance(kind.tag, str):  # Kommentar
            text = kind.text or ""
            if "Ausschreibung einfügen" in text:
                drin = True
            elif "Ausschreibung ende" in text:
                drin = False
            if drin and kind.tail and kind.tail.strip():
                teile.append(kind.tail.strip())
            continue
        if drin:
            teile.append("\n".join(h.zeilen(kind)))
            if kind.tail and kind.tail.strip():
                teile.append(kind.tail.strip())
    return "\n".join(t for t in teile if t.strip()) or None


def _auftraggeber(name: str | None) -> tuple[str | None, Adresse | None]:
    """„Deutsches Zentrum für Luft- und Raumfahrt, Linder Höhe, 51147 Köln“ (Editor) → Name und Anschrift."""
    if not name:
        return None, None
    m = re.match(r"^(.+?),\s*([^,]+),\s*(\d{5})\s+([^,]+)$", name)
    if m:
        return m.group(1).strip(), Adresse(strasse=m.group(2).strip(), plz=m.group(3), ort=m.group(4).strip(), land="DE")
    return name, None


def bekanntmachung_aus_datei(rohdaten: bytes, abgerufen_am: datetime, veroeffentlicht_am: datetime | None = None, **_) -> Bekanntmachung:
    """Rohdatei des neuen Portals (``abruf.json`` mit ``uid``, ab 08.12.2026) oder des alten (``pfad``)."""
    zeile_roh, seite, abruf = entbuendeln(rohdaten)
    if "uid" in abruf:
        return _neu_bekanntmachung(rohdaten, zeile_roh, seite, abruf, abgerufen_am, veroeffentlicht_am)
    return _alt_bekanntmachung(rohdaten, zeile_roh, seite, abruf, abgerufen_am, veroeffentlicht_am)


def _alt_bekanntmachung(rohdaten: bytes, zeile_roh: bytes, seite: bytes, abruf: dict, abgerufen_am: datetime,
                        veroeffentlicht_am: datetime | None) -> Bekanntmachung:
    doc = h.dokument(seite)
    inhalt = h.erstes(doc, "//div[@class='content-box']")
    if inhalt is None or h.erstes(inhalt, ".//section[contains(@class,'shortlist')]") is None:
        raise ValueError(f"{KENNUNG}: {abruf.get('pfad')} ohne Kurzinfo (keine Ausschreibungsseite?)")
    qid = quell_id(abruf["pfad"])
    zeile = zeilen_der_liste(b"<ul class=\"result-list\">" + zeile_roh + b"</ul>")[0][0] if zeile_roh else None
    titel = _weich(h.text(h.erstes(inhalt, "./section[1]/h1"))) or (zeile.titel if zeile else None)
    stelle = _weich(re.sub(r"^Vergabestelle:\s*", "", h.text(h.erstes(inhalt, ".//p[@class='arbeitgeber']")) or ""))
    name, adresse = _auftraggeber(stelle or (zeile.vergabestelle if zeile else None))
    k = kurzinfo(doc)

    def wert(schluessel: str) -> str | None:
        return " ".join(k.get(schluessel, [])) or None

    beschreibung = _beschreibung(inhalt)
    vergabeart = wert("Vergabeart")
    vergeben = abruf.get("liste") == "1" or vergabeart in VERGEBEN or bool(beschreibung and EXPOST.search(beschreibung))
    # aumass „beabsichtigte Beschränkte Ausschreibung“ (Ankündigung nach § 20 Abs. 4 VOB/A): Vorinformation wie bei
    # e-Vergabe SH (Welle 8d)
    angekuendigt = not vergeben and bool(vergabeart and re.match(r"(?i)beabsichtigte\b", vergabeart))
    weite = wert("Ausschreibungsweite")
    eu = True if weite == "EU-Ausschreibung" else False if weite == "Nationale Ausschreibung" else None
    ordnung = h.vergabeordnung(wert("Vergabeverfahren"))
    if eu and ordnung == "VOB/A":
        ordnung = "VOB/A-EU"
    verfahren = vergabeart if vergabeart and vergabeart not in VERGEBEN else None
    # Erfüllungsort: „PLZ / Ort / Land“ je eine Zeile, beim Editor auch „Ort (Land) / Land“ oder nur „Berlin“
    ort = k.get("Erfüllungsort", [])
    land = next((LAENDER[x] for x in reversed(ort) if x in LAENDER), None)
    ort_ohne_land = ort[:-1] if len(ort) > 1 and ort[-1] in LAENDER else list(ort)
    # Autobahn GmbH (ai-ag-prod): „Köln, NUTS-Code: DEA23“ im Ort
    nuts = [m.group(1) for x in ort_ohne_land for m in NUTS.finditer(x)]
    ort_ohne_land = [y for y in (h.norm(NUTS.sub("", x).strip(" ,;")) for x in ort_ohne_land) if y]
    if len(ort_ohne_land) >= 2 and re.fullmatch(r"\d{5}", ort_ohne_land[0]):
        ort_ohne_land = [f"{ort_ohne_land[0]} {ort_ohne_land[1]}", *ort_ohne_land[2:]]
    cpv = h.cpv_codes(wert("CPV-Code"))
    leistung = wert("Leistungen und Erzeugnisse")
    frist = h.zeitpunkt_de(wert("Angebotsfrist")) if not (vergeben or angekuendigt) else None
    if veroeffentlicht_am is None and zeile is not None:
        veroeffentlicht_am = _tag(zeile.veroeffentlicht)
    voll = h.volltext(inhalt, entfernen=(
        ".//div[@class='page-functions']", ".//div[@class='hint']", ".//section[contains(@class,'newsletter')]",
        ".//section[contains(@class,'additionalOffer')]", ".//section[contains(@class,'c-share')]",
        ".//div[contains(@class,'gsb-map-container')]", ".//a[contains(@class,'map')]", ".//a[img]",
        ".//h1[normalize-space()='Kartenansicht']",
        # Volltext-Stichprobe 10.12.2026: Linkliste „Weitere Informationen – Bekanntmachung (HTML-Seite) – Mehr Informationen“
        # am Ende (7.998 Einträge) und der Mailto-Link „Kontakt: Mailkontakt“ der Kurzinfo (225)
        ".//section[h1[normalize-space()='Weitere Informationen']]",
        ".//dt[normalize-space()='Kontakt'][following-sibling::dd[1][normalize-space()='Mailkontakt']]",
        ".//dd[normalize-space()='Mailkontakt']"))
    return h.bekanntmachung(
        rohdaten,
        quelle=KENNUNG,
        quell_id=qid,
        quell_url=detail_url(abruf["pfad"]),
        abgerufen_am=abgerufen_am,
        bekanntmachungsart="vergabebekanntmachung" if vergeben else "vorinformation" if angekuendigt else "auftragsbekanntmachung",
        titel=titel,
        auftraggeber_name=name,
        auftraggeber=adresse,
        eu=eu,
        vergabeordnung=ordnung,
        verfahrensart=verfahren,
        verfahrensart_eforms=None if angekuendigt else h.verfahrensart_eforms(
            verfahren.replace("mit öffentlichem Teilnahmewettbewerb", "mit Teilnahmewettbewerb") if verfahren else None),
        auftragsart=LEISTUNG.get(leistung or "", "unbekannt"),
        ausfuehrungsorte=[", ".join(ort_ohne_land)] if ort_ohne_land else [],
        nuts_codes=nuts,
        bundesland=land,
        cpv_codes=cpv,
        langbeschreibung=beschreibung,
        # Link „Bekanntmachung“ = PDF bei subreport ELViS; die Unterlagen liegen unter derselben Nummer (30.11.2026)
        vergabeunterlagen_url=f"https://www.subreport.de/{nummer.group(1)}" if (nummer := SUBREPORT.match(qid))
        else f"https://bi-medien.de/ausschreibungsdienste/ausschreibungen/{bi.group(1)}" if (bi := BI_MEDIEN.match(qid)) else None,
        angebotsfrist=frist,
        veroeffentlicht_am=veroeffentlicht_am,
        volltext=voll,
        volltext_quelle="seite" if voll else None,
    )


# ---------------------------------------------------------------- Neues Portal (ab 07.12.2026): Liste


NEU_BASIS = "https://service.bund.de"
NEU_LISTE = (NEU_BASIS + "/ausschreibungen?tx_solr%5Bq%5D=&tx_solr%5BtenderType%5D={liste}&tx_solr%5Bsort%5D=created+desc"
             "&tx_solr%5Bpage%5D={seite}")
LISTEN = {"open": "laufende Ausschreibungen", "awarded": "vergebene Aufträge"}
JE_SEITE = 15
UID = re.compile(r"tx_tenders_tenders(?:%5B|\[)tenderUid(?:%5D|\])=(\d+)")
NEU_ZEILE = re.compile(rb'<li class="results-list__item">.*?(?=<li class="results-list__item">|</ol>)', re.S)
LETZTE = re.compile(r'class="page-link page-last[^"]*"\s+href="[^"]*tx_solr%5Bpage%5D=(\d+)')
ANGEBOTE = re.compile(r"([\d.]+)\s+Angebote")
LAND_VORN = re.compile(r"^(" + "|".join(re.escape(x) for x in LAENDER) + r"):\s*")
BUNDESLAND_KUERZEL = re.compile(r"\bBundesland:\s*(" + "|".join(LAENDER.values()) + r")\b")
SUBREPORT_NR = re.compile(r"subreport(?:-elvis)?\.de/(?:.*/)?(E\d{6,})\b")
ORDNUNGEN = {"VOB", "VOL", "VgV", "UVgO", "UVgo", "VOF", "SektVO", "KonzVgV", "VSVgV", "sonstige", "andere"}
NEU_LEISTUNG = {**LEISTUNG, "soziale und besondere Dienstleistungen": "dienstleistung", "Arbeitsmarktdienstleistungen": "dienstleistung"}


def neue_quell_id(uid: str) -> str:
    return f"tender/{uid}"


def neue_liste_url(liste: str, seite: int) -> str:
    return NEU_LISTE.format(liste=liste, seite=seite)


@dataclass
class NeueZeile:
    uid: str
    href: str  # Pfad der Detailseite mit ``cHash`` (ohne ihn zeigt TYPO3 eine andere Ausschreibung)
    titel: str | None
    vergabestelle: str | None
    leistung: str | None
    ordnung: str | None
    ort: str | None
    frist: date | None
    roh: bytes
    veroeffentlicht: date | None = None  # seit 11.12.2026 in der Zeile

    @property
    def quell_id(self) -> str:
        return neue_quell_id(self.uid)

    @property
    def url(self) -> str:
        return NEU_BASIS + self.href


def _meta(li, label: str) -> str | None:
    """Wert hinter der Beschriftung („Leistung:“, „Vergabeart:“, „Ort:“) einer Listenzeile."""
    for el in li.xpath(".//li[contains(@class,'results-list__meta')]"):
        beschriftung = h.erstes(el, "./span[contains(@class,'results-list__meta-label')]")
        if beschriftung is not None and h.norm(beschriftung.text_content()) == label:
            return h.norm(el.text_content().replace(beschriftung.text_content(), "", 1)) or None
    return None


def neue_zeilen(rohdaten: bytes) -> tuple[list[NeueZeile], int, int | None]:
    """Zeilen einer Listenseite, Zahl der Seiten (ohne Seitenleiste 1) und Gesamtzahl („8732 Angebote“)."""
    text = rohdaten.decode("utf-8", "replace")
    doc = h.dokument(rohdaten)
    knoten = doc.xpath("//ol[contains(@class,'results-list--tenders')]/li[contains(@class,'results-list__item')]")
    roh = NEU_ZEILE.findall(rohdaten)
    if len(roh) != len(knoten):
        raise RuntimeError(f"Liste: {len(roh)} Zeilen in den Bytes, {len(knoten)} im Dokument (umgebaut?)")
    zeilen = []
    for li, bytes_ in zip(knoten, roh):
        a = h.erstes(li, ".//h3[contains(@class,'results-list__title')]/a[@href]")
        m = UID.search(a.get("href") or "") if a is not None else None
        if m is None or "cHash=" not in (a.get("href") or ""):
            raise RuntimeError("Listenzeile ohne Link mit Nummer und Prüfsumme (umgebaut?)")
        frist = h.erstes(li, ".//*[contains(@class,'results-list__deadline')]")
        datum = h.erstes(li, ".//*[contains(@class,'results-list__publication-date')]")
        zeilen.append(NeueZeile(
            uid=m.group(1),
            href=a.get("href"),
            titel=h.norm(a.text_content()) or None,
            vergabestelle=h.norm(h.text(h.erstes(li, ".//p[contains(@class,'results-list__meta--provider')]"))) or None,
            leistung=_meta(li, "Leistung:"),
            ordnung=_meta(li, "Vergabeart:"),
            ort=_meta(li, "Ort:"),
            frist=h.datum_de(frist.text_content()) if frist is not None else None,
            roh=bytes_,
            veroeffentlicht=h.datum_de(datum.text_content()) if datum is not None else None,
        ))
    letzte = LETZTE.search(text)
    gesamt = ANGEBOTE.search(text)
    return zeilen, int(letzte.group(1)) if letzte else 1, int(gesamt.group(1).replace(".", "")) if gesamt else None


# ---------------------------------------------------------------- Neues Portal: Detailseite


def _ort_bereinigt(ort: str | None) -> str | None:
    """„32832 32832 Augustdorf (Lippe)“ → „32832 Augustdorf (Lippe)“; „- Stadt Dortmund (…)“ ohne Strich."""
    if not ort:
        return None
    ort = re.sub(r"^(\d{5})\s+\1\b", r"\1", h.norm(ort)).lstrip("-– ").strip()
    ort = re.sub(r"^0{5}\s+", "", ort)  # „00000 Hamburg“ (Platzhalter-PLZ)
    return ort or None


def _quell_links(beschreibung_el) -> list[str]:
    """Links der Beschreibung auf Quellplattformen (ohne service.bund.de), in der Reihenfolge der Seite."""
    links = [a.get("href") for a in beschreibung_el.xpath(".//a[@href]")] if beschreibung_el is not None else []
    return [x for x in links if re.match(r"https?://", x or "") and "service.bund.de" not in x]


def quell_links(seite: bytes) -> list[str]:
    """Links auf die Quellplattform in einer Detailseite des neuen Portals (ohne Doppelte)."""
    detail = h.erstes(h.dokument(seite), "//div[contains(@class,'results-detail--tenders')]")
    if detail is None:
        return []
    return list(dict.fromkeys(_quell_links(h.erstes(detail, ".//div[contains(@class,'results-detail__description')]"))))


def _neu_bekanntmachung(rohdaten: bytes, zeile_roh: bytes, seite: bytes, abruf: dict, abgerufen_am: datetime,
                        veroeffentlicht_am: datetime | None) -> Bekanntmachung:
    doc = h.dokument(seite)
    detail = h.erstes(doc, "//div[contains(@class,'results-detail--tenders')]")
    titel = h.norm(h.text(h.erstes(detail, ".//h1[contains(@class,'results-detail__title')]"))) if detail is not None else None
    if detail is None or not titel:
        raise ValueError(f"{KENNUNG}: Nr. {abruf.get('uid')} ohne Ausschreibung (keine Detailseite?)")
    zeile = neue_zeilen(b'<ol class="results-list results-list--tenders">' + zeile_roh + b"</ol>")[0][0] if zeile_roh else None
    if veroeffentlicht_am is None and zeile is not None:
        veroeffentlicht_am = _tag(zeile.veroeffentlicht)
    stelle = h.norm(h.text(h.erstes(detail, ".//p[contains(@class,'results-detail__employer')]"))) or (zeile.vergabestelle if zeile else None)
    land_vorn = LAND_VORN.match(stelle or "")
    name, adresse = _auftraggeber(LAND_VORN.sub("", stelle) if stelle else None)
    merkmale = [h.norm(x.text_content()) for x in detail.xpath(".//li[contains(@class,'results-detail__tag')]")]
    fakten = {h.norm(h.text(dt)): h.norm(h.erstes(dt, "following-sibling::dd[1]").text_content())
              for dt in detail.xpath(".//div[contains(@class,'results-detail__fact')]/dt") if h.erstes(dt, "following-sibling::dd[1]") is not None}
    bloecke = {h.norm(h.text(h.erstes(b, ".//p[contains(@class,'results-detail__label')]"))): h.norm(h.text(h.erstes(b, ".//p[contains(@class,'results-detail__value')]")))
               for b in detail.xpath(".//div[contains(@class,'results-detail__apply-block')]")}
    beschreibung_el = h.erstes(detail, ".//div[contains(@class,'results-detail__description')]")
    links = _quell_links(beschreibung_el)
    if not name:
        # Befund 13.12.2026 (Nachtläufe 10.–12.12.: tender/26174, 26173, 26169, 13098, 13097, 13095): Stadt Halle liefert über
        # „Lieferant stadt-halle“ Lose ohne Vergabestelle – „results-detail__employer“ leer, auch die Listenzeile ohne Anbieter;
        # das Verfahren steht mit Auftraggeber auf ausschreibung.halle.de (eigener Adapter ausschreibung-halle). Mangel der
        # Quelle, nicht des Parsers (wie evergabe-sachsen-anhalt; der Import zählt es als Quellenfehler)
        ziel = next((urlsplit(x).hostname for x in links), None)
        raise ValueError(f"{KENNUNG}: Nr. {abruf.get('uid')} ohne Vergabestelle, kein Auftraggeber in der Quelle"
                         + (f" (Verfahren auf {ziel})" if ziel else ""))
    beschreibung = h.volltext(beschreibung_el, entfernen=("./h2",)) if beschreibung_el is not None else None

    weite = next((m for m in merkmale if m in ("National", "EU-Weit") or m.startswith("EU")), None)
    ordnung_text = next((m for m in merkmale if m in ORDNUNGEN), None) or (zeile.ordnung if zeile else None)
    leistung = next((m for m in merkmale if m in NEU_LEISTUNG), None) or (zeile.leistung if zeile else None) or (merkmale[0] if merkmale else None)
    verfahren = next((m for m in merkmale if m not in (weite, ordnung_text, leistung)), None)
    vergeben = (abruf.get("liste") == "awarded" or verfahren in VERGEBEN or "Vergebener Auftrag" in merkmale
                or bool(beschreibung and EXPOST.search(beschreibung)))
    angekuendigt = not vergeben and bool(verfahren and re.match(r"(?i)beabsichtigte\b", verfahren))
    verfahren = verfahren if verfahren and verfahren not in VERGEBEN else None
    eu = None if weite is None else weite != "National"
    ordnung = h.vergabeordnung((ordnung_text or "").replace("UVgo", "UVgO")) if ordnung_text else None
    if eu and ordnung == "VOB/A":
        ordnung = "VOB/A-EU"
    cpv = h.cpv_codes(fakten.get("CPV-Code"))
    # Ort: aus der Listenzeile (mit PLZ), sonst aus dem Abschnitt unter der Karte („63073 Offenbach“), sonst die Kopfangabe
    karte = h.erstes(doc, "//section[contains(@class,'results-detail__map-section')]")
    karten_ort = None
    if karte is not None:
        teile = [h.norm(t) for t in karte.xpath(".//text()[not(ancestor::h2) and not(ancestor::gsb-map) and not(ancestor::svg)]")]
        karten_ort = h.norm(" ".join(t for t in teile if t)) or None
    ort = _ort_bereinigt(zeile.ort if zeile else None) or _ort_bereinigt(karten_ort) or _ort_bereinigt(bloecke.get("Erfüllungsort"))
    kuerzel = BUNDESLAND_KUERZEL.search(beschreibung or "")
    land = LAENDER[land_vorn.group(1)] if land_vorn else kuerzel.group(1) if kuerzel else None
    frist = h.zeitpunkt_de(bloecke.get("Ausschreibungsfrist")) if not (vergeben or angekuendigt) else None
    unterlagen = next((f"https://www.subreport.de/{m.group(1)}" for x in links if (m := SUBREPORT_NR.search(x))), None) or (links[0] if links else None)
    # Volltext aus den Angaben der Seite und der Beschreibung (ohne Karte, Hinweiskasten, „Weitere Ausschreibungen dieses
    # Auftraggebers“, Weiterempfehlen und Ausschreibungs-Alarm)
    kopf = [titel, f"Vergabestelle: {stelle}" if stelle else "", " · ".join(merkmale),
            *(f"{k}: {v}" for k, v in fakten.items() if k and v), *(f"{k}: {v}" for k, v in bloecke.items() if k and v)]
    voll = "\n".join([*(x for x in kopf if x), "", beschreibung or ""]).strip() or None
    return h.bekanntmachung(
        rohdaten,
        quelle=KENNUNG,
        quell_id=neue_quell_id(abruf["uid"]),
        quell_url=abruf["url"],
        abgerufen_am=abgerufen_am,
        bekanntmachungsart="vergabebekanntmachung" if vergeben else "vorinformation" if angekuendigt else "auftragsbekanntmachung",
        titel=titel,
        auftraggeber_name=name,
        auftraggeber=adresse,
        eu=eu,
        vergabeordnung=ordnung,
        verfahrensart=verfahren,
        verfahrensart_eforms=None if angekuendigt else h.verfahrensart_eforms(
            verfahren.replace("mit öffentlichem Teilnahmewettbewerb", "mit Teilnahmewettbewerb") if verfahren else None),
        auftragsart=NEU_LEISTUNG.get(leistung or "", "unbekannt"),
        ausfuehrungsorte=[ort] if ort else [],
        bundesland=land,
        cpv_codes=cpv,
        langbeschreibung=beschreibung,
        vergabeunterlagen_url=unterlagen,
        angebotsfrist=frist,
        veroeffentlicht_am=veroeffentlicht_am,
        volltext=voll,
        volltext_quelle="seite" if voll else None,
    )


# ---------------------------------------------------------------- Bekanntmachungs-PDFs der Quellplattform (09.12.2026)
#
# Anriss nachladen: Viele Detailseiten des neuen Portals tragen nur einen Steckbrief (Stand 09.12.2026: 427 von 1.009 neuen
# Vergabebekanntmachungen unter 800 Zeichen, 810 ohne Auftragnehmer). Die Beschreibung verlinkt die Quellplattform. Wo diese
# das Bekanntmachungs-PDF ohne Anmeldung ausliefert, wird es Begleitdatei (``begleit.py``); der Import setzt seinen Text als
# Volltext und liest daraus u. a. den Auftragnehmer (``importer/felder.py``). Je Link-Art ein Weg, alle aus vorhandenen
# Adaptern übernommen:
#
# * ``subreport``: Link direkt auf das PDF bei subreport ELViS (wie ``doe.subreport_pdf``).
# * ``staatsanzeiger``: Landeseite ``besuJs/BekLanding4Bund`` → Rahmen → PDF (wie ``doe.staatsanzeiger_pdf``).
# * ``cosinex``: ``https://<Satellit>/<Präfix>/notice/<CX…>`` leitet auf den Projektraum; dessen Bekanntmachungs-PDFs
#   (``./announcements/<n>/<Datei>.pdf``, ohne „Hinweis auf Bekanntmachungsorte“) wie bei ``dtvp.CosinexAdapter``.
#   Probe 09.12.2026: EU-Verfahren (dtvp, evergabe.nrw) haben nur den Verweis, ihr Text kommt über den Datenservice.
# * ``deutsche-evergabe``: Deeplink ``bieterzugang…/subproject/<GUID>`` bzw. ``www.deutsche-evergabe.de/dashboards/
#   dashboard_off/<GUID>``; die GUID ist die der Ausschreibung im Portal, das Modal ``BekSummaryModal/<GUID>`` verlinkt das
#   PDF wie bei ``deutsche_evergabe``. **Nicht** für ``…/awardnotice`` (vergebene Aufträge): das Modal zeigt dann die
#   Ausschreibung, nicht die Vergabe (Probe 09.12.2026: Text der Ausschreibung mit Angebotsfrist, kein Auftragnehmer); die
#   Zuschläge haben im Portal eigene GUIDs und Nummern (6.389 Rohdateien: keine Nummer in V und Z zugleich), und nur 4 von 214
#   Vergaben fanden einen gleichnamigen Zuschlag in der Liste Z. Der Deeplink selbst führt in die Bieter-Anwendung (am
#   09.12.2026 HTTP 503 „Wartungsarbeiten“ mit ``Retry-After: 3600``; 11.12.2026: HTTP 302 auf die Trefferliste
#   ``dashboard_off/<GUID>``). Den Gewinner übernimmt ``importer/zuschlag.py`` aus dem bayvebe-Zuschlag derselben GUID bzw. aus
#   der Zuschlagsliste der Bieteranwendung (``crawler/zuschlag_nachladen.py``).
#
# Nicht abgerufen: gesperrte Hosts (``GESPERRT``, ``docs/sperren.md``), Hosts im Sperrgedächtnis, Bieter-Anwendungen mit
# Anmeldung bzw. JavaScript (Healy Hudson ``evergabe.bieter``: Hamburg, DB, evergabe.bayern, KfW …) und AI-NetServer-Seiten
# (``PublicationControllerServlet``): die liefern nur HTML, und der Import kennt keine HTML-Begleitdateien (die Plattformen
# sind meist selbst angebunden; ``importer/volltext.service_bund_fuellen`` übernimmt deren Text über die Gruppe).

QUELLEN = PlattformKonfiguration(
    kennung="service-bund-quellen",
    name="Quellplattformen der service.bund.de-Bekanntmachungen (Bekanntmachungs-PDFs)",
    basis_url="https://service.bund.de/",
    zugangsart="pdf",
    produktfamilie="verschiedene (cosinex, Deutsche eVergabe, Staatsanzeiger, subreport)",
    rate_limit_sekunden=5.0,  # je Host (der Abrufer hält den Abstand je Host)
    prioritaet=2,
    befund_robots="teilweise",  # je Host verschieden (z. B. subreport-elvis und Staatsanzeiger: Disallow /), Testphase
    befund_datum=date(2026, 12, 9),
    freigabe="testphase",
)
# Hosts (und ihre Unterdomains), die nicht abgerufen werden: IP-Sperre, WAF, pausiert auf Nutzerwunsch (docs/sperren.md und
# config/*.yaml mit Status ``pausiert``)
GESPERRT = (
    "aumass.de",  # plattform.aumass.de: IP-Sperre, plattform-aumass und aumass-websuche pausiert
    "auftragsboerse.de",
    "evergabe.de",  # CloudWAF HTTP 418, evergabe pausiert (nicht deutsche-evergabe.de)
    "deutsches-ausschreibungsblatt.de",  # verweigert die Verbindung, dab-kommunal pausiert
    "sachsen-vergabe.de",  # AWS-WAF-Challenge
    "deutsche-rentenversicherung-bund.de",  # Tagesbudget (seit 17.12.2026), nur über die eigene Quelle abrufen
    "wsv.de",  # HTTP 403
)
WARTEN_HOECHSTENS = 60.0  # s; ``Retry-After: 3600`` (Wartungsseite) hielte sonst den ganzen Lauf eine Stunde an
COSINEX_NOTICE = re.compile(r"^https?://[^/?#]+/[A-Za-z]+/notice/CX[A-Z0-9]{6,}(?:[/?#]|$)")
DE_LINK = re.compile(r"^https?://(?:bieterzugang|www|portal)\.deutsche-evergabe\.de/[^?#]*?(?:subproject|dashboard_off)/"
                     r"([0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12})(/awardnotice)?", re.I)
ANMELDUNG = ("id.dtvp.de", "openid-connect", "/login", "keycloak")


def gesperrt(url: str) -> bool:
    host = (urlsplit(url).hostname or "").lower()
    return any(host == g or host.endswith("." + g) for g in GESPERRT)


def begleit_ziele(seite: bytes) -> list[tuple[str, str]]:
    """(Weg, Ziel) je verwertbarem Link der Detailseite: ``subreport``/``staatsanzeiger``/``cosinex`` mit der URL,
    ``deutsche-evergabe`` mit der GUID. Gesperrte Hosts und Links ohne Weg fehlen."""
    ziele: list[tuple[str, str]] = []
    for url in quell_links(seite):
        if gesperrt(url):
            continue
        if doe.SUBREPORT_PDF.fullmatch(url.encode()):
            ziele.append(("subreport", url))
        elif doe.STAATSANZEIGER_LANDING.fullmatch(url.encode()):
            ziele.append(("staatsanzeiger", url))
        elif COSINEX_NOTICE.match(url):
            ziele.append(("cosinex", url))
        elif (m := DE_LINK.match(url)) and not m.group(2):
            ziele.append(("deutsche-evergabe", m.group(1).lower()))
    return list(dict.fromkeys(ziele))


def _kurz_schlafen(sekunden: float) -> None:
    time.sleep(min(sekunden, WARTEN_HOECHSTENS))


# ---------------------------------------------------------------- Adapter (neues Portal)


class ServiceBundAdapter(h.ListenAdapter):
    """Zwei Listen (laufend, vergeben) im Wechsel: von vorn bis zur ersten Seite ohne Unbekanntes, danach der Rückstand
    ab der gemerkten Seite bis zur letzten → Detailseite nur für Neues."""

    kennung = KENNUNG
    datei_endung = "zip"
    # Die Listen sind nach Einstellung sortiert, der Abbruch steht aber in ``seiten`` (Kopf, dann Rückstand)
    liste_sortiert = False
    je_seite = JE_SEITE  # Tests: kleinere Seiten
    ruecksprung = 2  # Seiten vor der gemerkten Rückstandsseite (neue Einträge verschieben die Liste)

    def __init__(self, konfiguration, abrufer, begleit_abrufer: Abrufer | None = None) -> None:
        super().__init__(konfiguration, abrufer)
        self._status = None
        self._seiten: dict[tuple[str, int], tuple[list[NeueZeile], int, int | None]] = {}
        # eigener Abrufer für die Quellplattformen (QUELLEN: testphase, 5 s je Host); der Name zählt in ``volltext-nachladen`` mit
        self._begleit_abrufer = begleit_abrufer

    # --- Bekanntmachungs-PDFs der Quellplattform (Anriss nachladen, 09.12.2026) ---

    @property
    def begleit_abrufer(self) -> Abrufer:
        if self._begleit_abrufer is None:
            # Tests: läuft der Hauptabrufer gegen einen MockTransport, dann auch dieser (nie ins Netz aus pytest)
            transport = getattr(getattr(self.abrufer, "client", None), "_transport", None)
            mock = isinstance(transport, httpx.MockTransport)
            self._begleit_abrufer = Abrufer(QUELLEN, transport=transport if mock else None, schlafen=self.abrufer.schlafen if mock else _kurz_schlafen,
                                            gedaechtnis=getattr(self.abrufer, "gedaechtnis", None), melden=getattr(self.abrufer, "melden", None))
        return self._begleit_abrufer

    def begleitdateien(self, inhalt: bytes, quell_id: str) -> list[bytes]:
        """Beim Crawl keine: der Rückstand des neuen Portals (Nutzer 08.12.2026: alles nachholen, neueste zuerst) soll nicht auf
        Fremdhosts warten. Die PDFs holt ``volltext-nachladen service-bund`` im Nachtlauf nach dem Crawl (``scripts/nachtlauf.sh``)."""
        return []

    def begleitdateien_nachladen(self, inhalt: bytes, quell_id: str) -> list[bytes]:
        """Bekanntmachungs-PDFs der Quellplattform zur Rohdatei ``inhalt`` (ZIP des neuen Portals; das alte Portal: keine)."""
        try:
            _, seite, abruf = entbuendeln(inhalt)
        except (zipfile.BadZipFile, KeyError, ValueError):
            return []
        if "uid" not in abruf:
            return []
        pdfs: list[bytes] = []
        for weg, ziel in begleit_ziele(seite):
            try:
                if weg == "subreport":
                    neu = [doe.subreport_pdf(self.begleit_abrufer, ziel, quell_id)]
                elif weg == "staatsanzeiger":
                    neu = [p for p in [doe.staatsanzeiger_pdf(self.begleit_abrufer, ziel, quell_id)] if p is not None]
                elif weg == "cosinex":
                    neu = self._cosinex_pdfs(ziel, quell_id)
                else:
                    neu = self._deutsche_evergabe_pdfs(ziel, quell_id)
            except HostGesperrt:
                continue  # Host im Sperrgedächtnis: kein Abruf, keine Umgehung; der Lauf geht weiter
            pdfs.extend(p for p in neu if p not in pdfs)
        return pdfs

    def _holen(self, url: str, was: str):
        antwort = self.begleit_abrufer.get(url)
        if gesperrt(str(antwort.url)):
            raise HostGesperrt(f"{was}: Weiterleitung auf den gesperrten Host {antwort.url}")
        return antwort

    def _pdf(self, url: str, was: str) -> bytes:
        antwort = self._holen(url, was)
        h.antwort_pruefen(antwort, was)
        if not begleit.ist_pdf(antwort.content):
            raise RuntimeError(f"{was}: kein PDF ({antwort.headers.get('content-type')})")
        return antwort.content

    def _cosinex_pdfs(self, url: str, quell_id: str) -> list[bytes]:
        """Projektraum über ``…/notice/<CX…>`` (Weiterleitung auf den Satelliten), dann dessen Bekanntmachungs-PDFs."""
        antwort = self._holen(url, f"Projektraum {quell_id}")
        if any(x in str(antwort.url) for x in ANMELDUNG):
            return []  # Projektraum nur mit Anmeldung: keine Umgehung
        if antwort.status_code in dtvp.GELOESCHT:
            raise begleit.NichtMehrVorhanden(f"Projektraum {quell_id}: HTTP {antwort.status_code} für {antwort.url}")
        h.antwort_pruefen(antwort, f"Projektraum {quell_id}")
        return [self._pdf(urljoin(str(antwort.url), href), f"Bekanntmachungs-PDF {quell_id}") for href in dtvp.bekanntmachungs_links(antwort.content)]

    def _deutsche_evergabe_pdfs(self, guid: str, quell_id: str) -> list[bytes]:
        """Modal der Ausschreibung im Portal der Deutschen eVergabe, dann die PDFs seines Reiters „Bekanntmachung“."""
        antwort = self._holen(de.MODAL.format(guid=guid), f"Modal {quell_id}")
        if antwort.status_code == 404:
            raise begleit.NichtMehrVorhanden(f"Modal {quell_id}: HTTP 404 für {antwort.url}")
        h.antwort_pruefen(antwort, f"Modal {quell_id}")
        pdfs = []
        for dok in de.dokument_ids(antwort.content):
            datei = self._holen(de.DOKUMENT.format(dok=dok), f"Bekanntmachungs-PDF {quell_id}")
            h.antwort_pruefen(datei, f"Bekanntmachungs-PDF {quell_id}")
            if de.DOKUMENT_WEG.match(datei.content):
                continue  # Dokument nicht mehr im Portal
            if not begleit.ist_pdf(datei.content):
                raise RuntimeError(f"Bekanntmachungs-PDF {quell_id}: kein PDF ({datei.headers.get('content-type')})")
            pdfs.append(datei.content)
        return pdfs

    def abschnitte(self) -> Iterable[str | None]:
        return [None]

    def list(self, status, modus: Modus, seit: date | None = None):
        self._status = status
        self._seiten = {}  # jeder Lauf liest die Listen neu
        yield from super().list(status, modus, seit)

    def _seite(self, liste: str, nr: int) -> tuple[list[NeueZeile], int, int | None]:
        if (liste, nr) in self._seiten:
            return self._seiten[(liste, nr)]
        antwort = self.abrufer.get(neue_liste_url(liste, nr))
        h.antwort_pruefen(antwort, f"Liste {liste} Seite {nr}")
        zeilen, seiten, gesamt = neue_zeilen(antwort.content)
        if nr < seiten and len(zeilen) != self.je_seite:
            raise RuntimeError(f"Liste {liste} Seite {nr} von {seiten}: {len(zeilen)} statt {self.je_seite} Zeilen (umgebaut?)")
        if nr <= seiten and not zeilen:
            raise RuntimeError(f"Liste {liste} Seite {nr} von {seiten}: keine Zeilen (umgebaut?)")
        self._seiten[(liste, nr)] = (zeilen, seiten, gesamt)
        return zeilen, seiten, gesamt

    def _bekannt(self, qid: str) -> bool:
        return self._status is not None and self._status.gesehen(self.kennung, qid, 1) is not None

    def seiten(self, abschnitt: str | None, modus: Modus, seit: date | None) -> Iterator[list[h.Eintrag]]:
        """Ohne Abschnitt beide Listen im Wechsel, Seite um Seite; mit Abschnitt nur diese Liste."""
        if abschnitt is not None:
            yield from self._liste(abschnitt, modus)
            return
        laeufe = [self._liste(liste, modus) for liste in LISTEN]
        while laeufe:
            for lauf in list(laeufe):
                try:
                    yield next(lauf)
                except StopIteration:
                    laeufe.remove(lauf)

    def _eintraege(self, liste: str, zeilen: list[NeueZeile]) -> list[h.Eintrag]:
        return [h.Eintrag(schluessel=z.quell_id, daten={"liste": liste, "uid": z.uid, "href": z.href, "titel": z.titel,
                                                         "zeile": z.roh.decode("utf-8")}) for z in zeilen]

    def _merken(self, merker: str, status: str, nr: int) -> None:
        if self._status is not None:
            self._status.fortschritt_setzen(self.kennung, merker, status, nr)

    def _liste(self, liste: str, modus: Modus) -> Iterator[list[h.Eintrag]]:
        """Kopf: ab Seite 1 bis zur ersten Seite ohne Unbekanntes (bzw. bis zur letzten). Rückstand, solange der Fortschritt
        ``neu-<Liste>`` nicht „erreicht“ ist: ab der gemerkten Seite (minus ``ruecksprung``) bis zur letzten. Gemerkt wird
        die begonnene Seite (vor ihren Aufträgen: endet der Lauf im Zeitbudget, kehrt der Rahmen nicht mehr in die Liste
        zurück); der Rücksprung holt im nächsten Lauf nach, was auf ihr noch fehlte. ``full`` liest alles."""
        merker = f"neu-{liste}"
        stand = self._status.fortschritt(self.kennung, merker) if self._status is not None else None
        erreicht = modus != "full" and stand is not None and stand.status == "erreicht"
        gemerkt = 0 if modus == "full" or stand is None else stand.anzahl
        nr = 0
        while True:
            nr += 1
            zeilen, seiten, _ = self._seite(liste, nr)
            eintraege = self._eintraege(liste, zeilen)
            unbekannt = any(not self._bekannt(e.schluessel) for e in eintraege)  # vor dem Laden der Seite
            if not erreicht and nr > gemerkt:
                gemerkt = nr
                self._merken(merker, "laeuft", nr)
            yield eintraege
            if nr >= seiten:
                self._merken(merker, "erreicht", nr)
                return
            if not unbekannt and modus != "full":
                break
        if erreicht:
            return
        nr = max(nr, gemerkt - self.ruecksprung)
        while True:
            nr += 1
            zeilen, seiten, _ = self._seite(liste, nr)
            if not zeilen:  # die Liste ist seit dem letzten Lauf kürzer geworden
                self._merken(merker, "erreicht", nr)
                return
            if nr > gemerkt:
                gemerkt = nr
                self._merken(merker, "laeuft", nr)
            yield self._eintraege(liste, zeilen)
            if nr >= seiten:
                self._merken(merker, "erreicht", nr)
                return

    def _laden(self, uid: str, href: str, liste: str | None, zeile: bytes) -> tuple[bytes, str]:
        url = NEU_BASIS + href
        antwort = self.abrufer.get(url)
        h.antwort_pruefen(antwort, f"Detail {neue_quell_id(uid)}")
        # ohne gültige Prüfsumme zeigt TYPO3 eine andere Ausschreibung: die Nummer der Seite muss passen
        kopie = re.search(rb'data-copy-url="[^"]*tenderUid%5D=(\d+)', antwort.content)
        if b"results-detail--tenders" not in antwort.content or kopie is None:
            raise RuntimeError(f"{neue_quell_id(uid)}: Detailseite ohne Ausschreibung (umgebaut?)")
        if kopie.group(1).decode() != uid:
            raise RuntimeError(f"{neue_quell_id(uid)}: Seite zeigt Nr. {kopie.group(1).decode()} (Prüfsumme ungültig?)")
        return buendel(zeile, antwort.content, {"liste": liste, "uid": uid, "url": url}), url

    def detail(self, eintrag: h.Eintrag) -> tuple[bytes, str, str]:
        d = eintrag.daten
        inhalt, url = self._laden(d["uid"], d["href"], d["liste"], d["zeile"].encode("utf-8"))
        return inhalt, url, eintrag.schluessel

    def einzel_laden(self, quell_id_: str, version: int | None = None) -> tuple[bytes, str]:
        """Das neue Portal braucht zur Nummer die Prüfsumme aus der Liste; ein Einzelabruf über die Quell-ID allein ist nicht
        möglich (Golden-Set: ``einzel_laden_adresse``), und die alten Pfade enden seit dem Neubau mit HTTP 404."""
        raise RuntimeError(f"{quell_id_}: Einzelabruf nur über die Adresse mit Prüfsumme (service.bund.de seit 07.12.2026 neu gebaut)")

    def einzel_laden_adresse(self, url: str) -> tuple[bytes, str]:
        """Golden-Set (08.12.2026): Detailseite über die im Browser geprüfte Adresse mit ``cHash``, ohne Listenzeile; die Art
        kommt aus der Seite („Vergebener Auftrag“)."""
        teile = urlsplit(url)
        m = UID.search(teile.query)
        if teile.hostname != "service.bund.de" or m is None or "cHash=" not in teile.query:
            raise ValueError(f"keine Detailadresse des neuen Portals mit Prüfsumme: {url[:160]}")
        return self._laden(m.group(1), f"{teile.path}?{teile.query}", None, b"")

    def gesamtzahl(self) -> tuple[int, str, int]:
        """Summe der Angebote beider Listen („8732 Angebote“), ohne Zeitfenster."""
        teile, summe = [], 0
        for liste, name in LISTEN.items():
            _, _, gesamt = self._seite(liste, 1)
            if gesamt is None:
                raise RuntimeError(f"Liste {liste}: ohne Gesamtzahl (umgebaut?)")
            summe += gesamt
            teile.append(f"{name} {gesamt}")
        return summe, f"Einträge in beiden Listen ({', '.join(teile)})", 0

    @classmethod
    def parse(cls, rohdaten: bytes, abgerufen_am: datetime, quell_url: str, **kwargs) -> Bekanntmachung:
        return bekanntmachung_aus_datei(rohdaten, abgerufen_am, kwargs.get("veroeffentlicht_am"))
