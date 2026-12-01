"""Adapter service.bund.de (Ausschreibungen des Bundesportals; Kennung ``service-bund``), Welle 22 (22.11.2026).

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
import zipfile
from collections.abc import Callable, Iterable, Iterator
from dataclasses import dataclass
from datetime import date, datetime, timedelta

from ausschreibungen.crawler import html_hilfen as h
from ausschreibungen.crawler.basis import Modus
from ausschreibungen.model.schema import Adresse, Bekanntmachung

KENNUNG = "service-bund"
BASIS = "https://www.service.bund.de/"
SUCHE = f"{BASIS}Content/DE/Ausschreibungen/Suche/Formular.html?nn=4641482&resultsPerPage=100&gtp=4642258_list={{seite}}"
LISTEN = {"0": "laufende Ausschreibungen", "1": "vergebene Aufträge"}
AB = date(2026, 10, 1)
NACHLAUF_TAGE = 14
GESAMT_TAGE = 3
JE_SEITE = 100
DOPPELT = {"subreport15": "subreport"}
# Einspeisequellen mit eigenem Bestand (27.11.2026): Im Abgleich vom 22.11. (Kommunal-Scan-Sitzung) fehlten von ihnen
# mindestens 6 % in der DB, laufend oder vergeben (editor 19/23 %, aumass 10/20 %, healyhudson vergeben 11 %, obb 24 %,
# svb 23 %, asp 16 % …); die übrigen kommen fast vollständig über den Datenservice oder eigene Crawler. Im Rückstand des
# ersten Durchgangs zuerst geladen (``ServiceBundAdapter._durchgang``).
VORRANG = frozenset({"editor", "healyhudson", "aumass", "obb", "asp", "svb", "abc", "baysol", "gmsh", "ai-fhb", "bi-medien-prod",
                     "sib", "hsvv", "hessen", "hbm", "subreport"})
PFAD = re.compile(r"^IMPORTE/Ausschreibungen/([^;?#\s]+?)\.html")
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


def listen_url(liste: str, seite: int) -> str:
    return SUCHE.format(seite=seite) + ("&type=1&searchResult=true" if liste == "1" else "")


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
    zeile_roh, seite, abruf = entbuendeln(rohdaten)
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
        ".//h1[normalize-space()='Kartenansicht']"))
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


# ---------------------------------------------------------------- Adapter


class ServiceBundAdapter(h.ListenAdapter):
    """Zwei Listen (laufend, vergeben) seitenweise bis zum Stichtag bzw. Nachlauf → Detailseite nur für Neues."""

    kennung = KENNUNG
    datei_endung = "zip"
    # Die Listen sind sortiert, der Abbruch steht aber in ``seiten``: der Rahmen hörte sonst an der ersten Seite ohne
    # Neues auf, auch mitten im Rückstand des ersten Durchgangs und vor späten Übernahmen.
    liste_sortiert = False
    heute: Callable[[], date] = staticmethod(h.heute_berlin)  # Tests
    je_seite = JE_SEITE  # Tests: kleinere Seiten

    def __init__(self, konfiguration, abrufer) -> None:
        super().__init__(konfiguration, abrufer)
        self._status = None
        self._seiten: dict[tuple[str, int], tuple[list[Zeile], int]] = {}

    def abschnitte(self) -> Iterable[str | None]:
        # 27.11.2026: ein gemeinsamer Abschnitt, die Listen im Wechsel (``seiten``); bis dahin las jeder Lauf erst Liste 0
        # und kam im Zeitbudget nie bis zu den vergebenen Aufträgen
        return [None]

    def list(self, status, modus: Modus, seit: date | None = None):
        self._status = status
        self._seiten = {}  # jeder Lauf liest die Listen neu
        yield from super().list(status, modus, seit)

    def _seite(self, liste: str, nr: int) -> tuple[list[Zeile], int]:
        if (liste, nr) in self._seiten:
            return self._seiten[(liste, nr)]
        antwort = self.abrufer.get(listen_url(liste, nr))
        h.antwort_pruefen(antwort, f"Liste {liste} Seite {nr}")
        zeilen, seiten = zeilen_der_liste(antwort.content)
        if seiten is None:
            raise RuntimeError(f"Liste {liste} Seite {nr}: ohne Seitenzahl (umgebaut?)")
        if nr < seiten and len(zeilen) != self.je_seite:
            raise RuntimeError(f"Liste {liste} Seite {nr} von {seiten}: {len(zeilen)} statt {self.je_seite} Zeilen (umgebaut?)")
        if nr <= seiten and not zeilen:
            raise RuntimeError(f"Liste {liste} Seite {nr} von {seiten}: keine Zeilen (umgebaut?)")
        self._seiten[(liste, nr)] = (zeilen, seiten)
        return zeilen, seiten

    def _bekannt(self, qid: str) -> bool:
        return self._status is not None and self._status.gesehen(self.kennung, qid, 1) is not None

    def seiten(self, abschnitt: str | None, modus: Modus, seit: date | None) -> Iterator[list[h.Eintrag]]:
        """Ohne Abschnitt beide Listen im Wechsel, Seite um Seite (laufende und vergebene Aufträge kommen in jedem Lauf
        voran); mit Abschnitt nur diese Liste."""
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

    def _stand(self, merker: str) -> bool:
        stand = self._status.fortschritt(self.kennung, merker) if self._status is not None else None
        return stand is not None and stand.status == "erreicht"

    def _liste(self, liste: str, modus: Modus) -> Iterator[list[h.Eintrag]]:
        """Eine Liste: im Rückstand erst der Vorrang-Durchgang (``VORRANG``), dann der volle Durchgang bis ``AB``; ist der
        Rückstand erreicht, nur der Nachlauf."""
        nachlauf = modus == "incremental" and self._stand(f"rueckstand-{liste}")
        if not nachlauf and not self._stand(f"vorrang-{liste}"):
            yield from self._durchgang(liste, f"vorrang-{liste}", AB, vorrang=True)
        yield from self._durchgang(liste, f"rueckstand-{liste}", max(AB, self.heute() - timedelta(days=NACHLAUF_TAGE)) if nachlauf else AB)

    def _durchgang(self, liste: str, merker: str, grenze: date, vorrang: bool = False) -> Iterator[list[h.Eintrag]]:
        """Seiten der Liste bis zum Stichtag ``AB`` (dann ``merker`` erreicht) bzw. bis vor ``grenze``, solange eine Seite
        Unbekanntes hat. Im Vorrang-Durchgang nur Einträge der Einspeisequellen in ``VORRANG`` und die der letzten
        ``NACHLAUF_TAGE`` Tage (Neues aller Quellen bleibt aktuell); die übrigen holt der volle Durchgang danach."""
        frisch = self.heute() - timedelta(days=NACHLAUF_TAGE)
        nr = 0
        while True:
            nr += 1
            zeilen, seiten = self._seite(liste, nr)
            eintraege = [h.Eintrag(schluessel=z.quell_id, veroeffentlicht_am=_tag(z.veroeffentlicht),
                                   daten={"liste": liste, "pfad": z.pfad, "titel": z.titel, "zeile": z.roh.decode("utf-8")})
                         for z in zeilen if (z.veroeffentlicht is None or z.veroeffentlicht >= AB)
                         and (not vorrang or einspeisequelle(z.quell_id) in VORRANG or z.veroeffentlicht is None or z.veroeffentlicht >= frisch)]
            unbekannt = any(not self._bekannt(e.schluessel) for e in eintraege)  # vor dem Laden der Seite
            yield eintraege
            daten = [z.veroeffentlicht for z in zeilen if z.veroeffentlicht]
            aelteste = min(daten) if daten else None
            am_ende = nr >= seiten or (aelteste is not None and aelteste < AB)
            if am_ende:
                if self._status is not None:
                    self._status.fortschritt_setzen(self.kennung, merker, "erreicht", nr)
                return
            if not vorrang and aelteste is not None and aelteste < grenze and not unbekannt:
                return  # Nachlauf erreicht und auf dieser Seite war nichts Unbekanntes

    def _laden(self, pfad: str, liste: str | None, zeile: bytes) -> tuple[bytes, str]:
        url = detail_url(pfad)
        antwort = self.abrufer.get(url)
        h.antwort_pruefen(antwort, f"Detail {quell_id(pfad)}")
        if b"class=\"shortlist\"" not in antwort.content:
            raise RuntimeError(f"{quell_id(pfad)}: Detailseite ohne Kurzinfo (umgebaut?)")
        return buendel(zeile, antwort.content, {"liste": liste, "pfad": pfad}), url

    def detail(self, eintrag: h.Eintrag) -> tuple[bytes, str, str]:
        d = eintrag.daten
        inhalt, url = self._laden(d["pfad"], d["liste"], d["zeile"].encode("utf-8"))
        return inhalt, url, eintrag.schluessel

    def einzel_laden(self, quell_id_: str, version: int | None = None) -> tuple[bytes, str]:
        """Golden-Set: die Detailseite direkt über den Pfad (ohne Listenzeile; die Art kommt aus der Seite)."""
        return self._laden(f"IMPORTE/Ausschreibungen/{quell_id_}.html", None, b"")

    def gesamtzahl(self) -> tuple[int, str, int]:
        """Verschiedene Quell-IDs beider Listen mit Veröffentlichung in den letzten ``GESAMT_TAGE`` Tagen (subreport
        zählt einmal, wie in der Datenbank); liest die Seiten bis vor den Stichtag (~10 Seiten je Liste)."""
        tag = self.heute() - timedelta(days=GESAMT_TAGE)
        ids: set[str] = set()
        teile = []
        for liste, name in LISTEN.items():
            vorher, nr = len(ids), 0
            while True:
                nr += 1
                zeilen, seiten = self._seite(liste, nr)
                ids |= {z.quell_id for z in zeilen if z.veroeffentlicht and z.veroeffentlicht > tag}
                daten = [z.veroeffentlicht for z in zeilen if z.veroeffentlicht]
                if nr >= seiten or not daten or min(daten) <= tag:
                    break
            teile.append(f"{name} {len(ids) - vorher}")
        return len(ids), f"Einträge mit Veröffentlichung nach dem {tag:%d.%m.%Y} ({', '.join(teile)})", GESAMT_TAGE

    @classmethod
    def parse(cls, rohdaten: bytes, abgerufen_am: datetime, quell_url: str, **kwargs) -> Bekanntmachung:
        return bekanntmachung_aus_datei(rohdaten, abgerufen_am, kwargs.get("veroeffentlicht_am"))
