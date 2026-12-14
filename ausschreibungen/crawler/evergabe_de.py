"""Adapter evergabe.de (AI AG; Kennung ``evergabe``) über das öffentliche Ausschreibungsverzeichnis, Welle 19 (21.11.2026).

Befund 21.11.2026 (Kommunal-Scan-Sitzung, im Browser nachgeprüft): Die Auftragssuche von evergabe.de braucht ein Konto,
das **Ausschreibungsverzeichnis** ist ohne Anmeldung lesbar:

* Buchstabenseite ``/auftraege/suche-ueber-vergabestellen?l=<a…z>``: je Vergabestelle ein Link (Pfad doppelt
  URL-kodiert), keine Paginierung; am 21.11. 647 Vergabestellen (S 215, L 88, G 73 …), vor allem Sachsen,
  Sachsen-Anhalt und Thüringen.
* Vergabestelle ``…/suche-ueber-vergabestellen/<Stelle>``: „Alle Veröffentlichungen der Vergabestelle … mit anonymen
  Zugang“, je Vergabe ein ``li.result-list-item[@data-href]`` mit Vergabenummer, Titel und Vergabe-ID; keine Paginierung.
* Detail ``…/<Stelle>/<Vergabe-ID>`` (``…/-/<Vergabe-ID>`` liefert dieselbe Seite): Titel ``h1``, Eckdaten ``dl.dl-row``
  (Vergabeart, Vergabe-ID, Vergabenummer, Veröffentlicht am, Auftraggeber, Angebots-/Teilnahmefrist), Reiter
  ``.tab-pane`` mit dem Formulartext (VOB/A „a) … b) …“ oder UVgO „1. … 2. …“).

Nur laufende Ausschreibungen mit anonymem Zugang; vergebene Aufträge stehen nicht im Verzeichnis. Die Liste ist nach
Vergabestellen geordnet, nicht nach Veröffentlichung: jeder Lauf liest alle Stellen (rund 673 Abrufe), Details nur für
unbekannte Vergabe-IDs. Rohdatei ist die Detailseite unverändert, Quell-ID die Vergabe-ID.

robots.txt sperrt nur einzelne namentlich genannte Bots und drei Pfade, ``/auftraege`` ist erlaubt. Die AGB untersagen
automatisierten Abruf ohne Vereinbarung: nur Testphase mit Freigabe des Nutzers (8.11., 11.11. und 21.11.2026), 5 s Abstand.
Die Seiten laden reCAPTCHA v3 nur für Formulare; das Verzeichnis antwortet ohne Token (keine Umgehung).
"""

from __future__ import annotations

import copy
import re
import urllib.parse
from collections.abc import Iterable, Iterator
from datetime import date, datetime

from ausschreibungen.crawler import html_hilfen as h
from ausschreibungen.crawler.basis import Modus
from ausschreibungen.model.eu_status import aus_verfahrensart
from ausschreibungen.model.schema import Bekanntmachung, ist_pruefstelle

KENNUNG = "evergabe"
BASIS_URL = "https://www.evergabe.de"
VERZEICHNIS = f"{BASIS_URL}/auftraege/suche-ueber-vergabestellen"
BUCHSTABEN = "abcdefghijklmnopqrstuvwxyz"
LEER = "Aktuell gibt es keine ausschreibende Vergabestelle"
ID_AM_ENDE = re.compile(r"/(\d{5,})/?$")
EU_ORDNUNGEN = ("VgV", "SektVO", "KonzVgV", "VSVgV", "VOB/A-EU")


def _norm(s: str | None) -> str:
    return re.sub(r"\s+", " ", (s or "").replace("\xad", "")).strip()


# ---------------------------------------------------------------- Listen


def vergabestellen(rohdaten: bytes) -> list[tuple[str, str]]:
    """(Name, Pfad) der Vergabestellen einer Buchstabenseite."""
    doc = h.dokument(rohdaten)
    stellen: dict[str, str] = {}
    for a in doc.xpath("//a[contains(@href,'/suche-ueber-vergabestellen/')]"):
        href = a.get("href") or ""
        if ID_AM_ENDE.search(href) or href in stellen.values():
            continue
        name = _norm(a.text_content()) or urllib.parse.unquote(urllib.parse.unquote(href.rsplit("/", 1)[-1]))
        if name in stellen:  # gleicher Anzeigename, andere Adresse (Befund 21.11.2026: 647 Stellen, 646 Namen)
            name = f"{name} [{urllib.parse.unquote(urllib.parse.unquote(href.rsplit('/', 1)[-1]))}]"
        stellen[name] = href
    return list(stellen.items())


def auftraege(rohdaten: bytes) -> list[h.Eintrag]:
    """Einträge einer Vergabestellen-Seite (Quell-ID = Vergabe-ID)."""
    doc = h.dokument(rohdaten)
    eintraege = []
    for li in doc.xpath("//li[contains(@class,'result-list-item')][@data-href]"):
        href = li.get("data-href")
        m = ID_AM_ENDE.search(href)
        if not m:
            continue
        zellen = {}
        for cell in li.xpath(".//div[contains(@class,'result-list-item-cell')]"):
            kopf_el = h.erstes(cell, ".//div[contains(@class,'result-list-item-cell-header')]")
            kopf = _norm(kopf_el.text_content()) if kopf_el is not None else ""
            wert = _norm(cell.text_content())
            if kopf:
                zellen[kopf] = wert[len(kopf):].strip() if wert.startswith(kopf) else wert
        eintraege.append(h.Eintrag(schluessel=m.group(1), daten={"pfad": href, "titel": zellen.get("Titel"), "vergabenummer": zellen.get("Vergabenummer")}))
    return eintraege


# ---------------------------------------------------------------- Detail


def _zeilen(el) -> list[str]:
    el = copy.deepcopy(el)
    for br in el.iter("br"):
        br.tail = "\n" + (br.tail or "")
    for blk in el.iter("p", "div", "li", "tr"):
        blk.tail = "\n" + (blk.tail or "")
    return [_norm(z) for z in el.text_content().split("\n")]


# Abschnittsköpfe: „a) …“ (VOB/A-Formular) oder „1. …“ (UVgO-Formular); Text kann mit „:“ enden
ABSCHNITT = re.compile(r"^(?:([a-z]{1,2})\)|(\d{1,2})\.(?=\s))\s*(.*?)\s*:?$")
LABEL = re.compile(r"^([^:]{2,90}):$")
INLINE = re.compile(r"^([^:]{2,70}):\s+(.+)$")


def formular(el) -> dict[str, list[str]]:
    """Formulartext → {Beschriftung: [Werte]}; zusätzlich ``<Abschnitt>/<Beschriftung>`` für mehrdeutige Beschriftungen.
    Ein Abschnittskopf ohne eigene Beschriftung („j) Nebenangebote“) sammelt die folgenden Zeilen selbst. Zeilen vor dem
    ersten Abschnitt (z. B. „Nationale Ausschreibung nach VOB/A“) stehen unter ``_kopfzeilen``."""
    werte: dict[str, list[str]] = {}
    abschnitt, label = "", "_kopfzeilen"

    def add(name: str, wert: str) -> None:
        werte.setdefault(name, []).append(wert)
        if abschnitt:
            werte.setdefault(f"{abschnitt}/{name}", []).append(wert)

    for z in _zeilen(el):
        if not z:
            continue
        m = ABSCHNITT.match(z)
        if m:
            text = (m.group(3) or "").strip()
            # VOB/A-Kurzform „d) Art des Auftrages: Erneuerung …“: Beschriftung und Wert in einer Zeile
            inline = INLINE.match(text) if text and not z.endswith(":") else None
            if inline and not inline.group(1).lower().startswith("http"):
                abschnitt = label = inline.group(1)
                add(label, inline.group(2))
                continue
            abschnitt = text or m.group(1) or m.group(2)
            label = text or None
            if label:
                werte.setdefault(label, [])
            continue
        m = LABEL.match(z)
        if m:
            label = m.group(1)
            werte.setdefault(label, [])
            if abschnitt:
                werte.setdefault(f"{abschnitt}/{label}", [])
            continue
        m = INLINE.match(z)
        if m and not z.lower().startswith("http"):
            add(m.group(1), m.group(2))
            continue
        if label:
            add(label, z)
    return werte


def kopf(doc) -> dict[str, str]:
    werte = {}
    for dl in doc.xpath("//dl[contains(@class,'dl-row')]"):
        for dt in dl.xpath("./dt"):
            dd = dt.getnext()
            if dd is not None and dd.tag == "dd":
                werte[_norm(dt.text_content())] = _norm(dd.text_content())
    return werte


OFFIZIELL = re.compile(r"Offizielle Bezeichnung:\s*([^;]+?)\s*(?:;|$)")
INLINE_PLZ = re.compile(r"Postleitzahl:\s*(\d{5})\s*;\s*Ort:\s*([^;]+?)\s*(?:;|$)")
INLINE_STRASSE = re.compile(r"Straße, Hausnummer:\s*([^;]+?)\s*(?:;|$)")
NUTS = re.compile(r"\b(DE[1-9A-G][0-9A-Z]{0,3})\b")
CPV8 = re.compile(r"\b(\d{8})\b")
DATUM = re.compile(r"\b(\d{1,2}\.\d{1,2}\.\d{4})\b")
BEGINN = re.compile(r"Ausführungsfristen?:.*?Beginn:?\s*(\d{1,2}\.\d{1,2}\.\d{4})")
ENDE = re.compile(r"Ausführungsfristen?:.*?(?:Ende|Fertigstellung):?\s*(\d{1,2}\.\d{1,2}\.\d{4})")
BINDE = re.compile(r"Bindefrist(?:\s+(?:am|endet am))?:?\s*(\d{1,2}\.\d{1,2}\.\d{4})")
RICHTLINIE = re.compile(r"Richtlinie\s+20\d\d/\d+/EU")


def _suche(muster: re.Pattern, text: str) -> str | None:
    m = muster.search(text)
    return m.group(1) if m else None


def _datum(wert: str | None) -> str | None:
    """erstes Datum TT.MM.JJJJ im Wert („Montag, 02.03.2026“ → „02.03.2026“)."""
    m = DATUM.search(wert or "")
    return m.group(1) if m else None


def _ort_kurz(wert: str) -> str:
    """„Offizielle Bezeichnung: …; Straße, Hausnummer: …; Postleitzahl: 01877; Ort: Schmölln-Putzkau“ → „01877 Schmölln-Putzkau“."""
    m = INLINE_PLZ.search(wert)
    return f"{m.group(1)} {m.group(2)}" if m else wert


def _auftraggeber(f: dict[str, list[str]], zeilen: list[str]) -> tuple[str | None, h.Adresse | None]:
    """Name und Anschrift des Auftraggebers aus den drei Formularvarianten: VOB/A-Langform und UVgO („Name und
    Anschrift“ mit Folgezeilen), VOB/A-Kurzform („a) Auftraggeber: Offizielle Bezeichnung: …; Postleitzahl: …; Ort: …“)
    und eForms-Ansicht („Offizielle Bezeichnung“, „Postanschrift“, „Postleitzahl“, „Ort“ der ersten Organisation)."""
    anschrift = [z for z in f.get("Name und Anschrift", []) if z]
    if anschrift:
        plz_ort = next((m for z in anschrift if (m := re.match(r"^(\d{5})\s+(.+)$", z))), None)
        strasse = next((z for z in anschrift[1:] if not re.match(r"^\d{5}\s", z) and z != "Deutschland"), None)
        return anschrift[0], h.Adresse(strasse=strasse, plz=plz_ort.group(1), ort=plz_ort.group(2), land="DE") if plz_ort else None
    name = None
    # Befund 14.12.2026 (evergabe 97131): die eForms-Ansicht nannte zuerst ORG-0005 „Kategorie: andere“ (1. Vergabekammer des Freistaates
    # Sachsen), dann ORG-0004 „Kategorie: Käufer“ (Landratsamt Erzgebirgskreis) – genommen wurde die Vergabekammer. Der Block mit
    # „Kategorie: Käufer“ geht vor, eine Prüfstelle kommt nur, wenn sonst keine Organisation genannt ist
    kandidaten = [i for i, z in enumerate(zeilen) if OFFIZIELL.search(z)]
    kaeufer = [i for i in kandidaten if any(re.match(r"Kategorie:\s*Käufer\b", x) for x in zeilen[max(0, i - 3):i])]
    ohne_pruef = [i for i in kandidaten if not ist_pruefstelle(OFFIZIELL.search(zeilen[i]).group(1))]
    reihenfolge = kaeufer + [i for i in (ohne_pruef or kandidaten) if i not in kaeufer]
    for i in reihenfolge:
        z = zeilen[i]
        m = OFFIZIELL.search(z)
        if (p := INLINE_PLZ.search(z)):
            s = INLINE_STRASSE.search(z)
            return m.group(1), h.Adresse(strasse=s.group(1) if s else None, plz=p.group(1), ort=p.group(2), land="DE")
        if name is None:
            name = m.group(1)
        if m.group(1) != name:
            continue
        # eForms-Ansicht: Block bis zur nächsten Organisation; der Beschaffer steht oft zweimal (Kopf nur mit E-Mail,
        # Organisationen am Ende mit Anschrift), genommen wird der erste Block des Namens mit Postleitzahl
        block: dict[str, str] = {}
        for folge in zeilen[i + 1:i + 16]:
            if folge.startswith("Offizielle Bezeichnung:"):
                break
            if (b := INLINE.match(folge)):
                block.setdefault(b.group(1), b.group(2))
        plz_ort = re.match(r"^(\d{5})\s+(.+)$", block.get("Postleitzahl / Ort", ""))
        plz, ort = (plz_ort.group(1), plz_ort.group(2)) if plz_ort else (block.get("Postleitzahl"), block.get("Ort") or block.get("Stadt"))
        if plz and re.fullmatch(r"\d{5}", plz):
            return name, h.Adresse(strasse=block.get("Postanschrift"), plz=plz, ort=ort, land="DE")
    return name, None


ARTEN = (("vorinformation", ("vorinformation",)), ("vergabebekanntmachung", ("vergebene", "vergabebekanntmachung", "ex-post", "ex post", "zuschlag")))


def _art(reiter: str | None) -> str:
    """Art nach dem Reitertitel („Auftragsbekanntmachung“, „Vorinformation“ …). Berichtigungen ersetzen auf evergabe.de
    den Text derselben Vergabe-ID; ohne Nummer der berichtigten Bekanntmachung bleiben sie Auftragsbekanntmachungen
    (der Lauf erkennt die Änderung am Inhalts-Hash)."""
    t = (reiter or "").lower()
    for art, merkmale in ARTEN:
        if any(m in t for m in merkmale):
            return art
    return "auftragsbekanntmachung"


def bekanntmachung_aus_html(rohdaten: bytes, abgerufen_am: datetime, quell_url: str | None = None,
                            veroeffentlicht_am: datetime | None = None) -> Bekanntmachung:
    doc = h.dokument(rohdaten)
    k = kopf(doc)
    vid = k.get("Vergabe-ID")
    if not vid or not vid.isdigit():
        raise ValueError(f"{KENNUNG}: keine Vergabe-ID ({vid!r})")
    pane = h.erstes(doc, "//div[contains(@class,'tab-pane') and contains(@class,'active')]")
    if pane is None:
        pane = h.erstes(doc, "//div[contains(@class,'tab-pane')]")
    reiter_el = h.erstes(doc, "//ul[contains(@class,'nav-tabs')]//a[contains(@class,'active')]")
    reiter = _norm(reiter_el.text_content()) if reiter_el is not None else ""
    f = formular(pane) if pane is not None else {}

    def w(*namen: str) -> str | None:
        for n in namen:
            v = [x for x in f.get(n, []) if x]
            if v:
                return " ".join(v)
        return None

    def erster(*namen: str) -> str | None:
        """nur der erste Wert (Kontaktangaben kommen in mehreren Abschnitten vor)."""
        for n in namen:
            v = [x for x in f.get(n, []) if x]
            if v:
                return v[0]
        return None

    def wb(*praefixe: str) -> str | None:
        """erster gefüllter Wert, dessen Beschriftung mit einem der Präfixe beginnt (Formularvarianten)."""
        for p in praefixe:
            for name, v in f.items():
                v = [x for x in v if x]
                if v and name.lower().startswith(p.lower()):
                    return " ".join(v)
        return None

    zeilen = [z for z in _zeilen(pane) if z] if pane is not None else []
    text = "\n".join(zeilen)
    ag, adresse = _auftraggeber(f, zeilen)
    if not ag and k.get("Auftraggeber") not in (None, "", "-"):
        ag = k["Auftraggeber"]  # Name der Vergabestelle aus der Adresse (über „-/<ID>“ nur „-“)
    kopfzeilen = " ".join(f.get("_kopfzeilen", []))  # „Nationale Ausschreibung nach VOB/A“ / „… nach UVgO“
    verfahren_voll = w("Vergabeverfahren", "Gewähltes Vergabeverfahren", "Verfahrensart", "Vergabeart") or k.get("Vergabeart")
    # eForms-Varianten: „Rechtsgrundlage des Verfahrens (ELI – CELEX): VgV“ oder „Rechtsgrundlage:“ mit „vgv -“
    rechtsgrundlage = re.sub(r"\bvgv\b", "VgV", w("Rechtsgrundlage des Verfahrens (ELI – CELEX)", "Rechtsgrundlage") or "")
    ordnung = h.vergabeordnung(verfahren_voll) or h.vergabeordnung(kopfzeilen) or h.vergabeordnung(rechtsgrundlage)
    if ordnung == "VOB/A" and re.search(r"europaweit|EU-weit|\bEU\b", kopfzeilen, re.I):
        ordnung = "VOB/A-EU"
    eu_richtlinie = bool(RICHTLINIE.search(text[:6000]))
    verfahren = (verfahren_voll or "").split(",")[0].strip() or None
    if aus_verfahrensart(verfahren) is False:
        eu_richtlinie = False  # Richtlinie nur als Förder- oder Datenschutzhinweis im Text (JobStart, 29.11.2026)
    leistung = "\n".join(x for x in (w("Art der Leistung"), w("Umfang der Leistung", "Menge und Umfang")) if x) or w(
        "Art und Umfang der Leistung, ggf. aufgeteilt nach Losen", "Art und Umfang der Leistung") or erster("Beschreibung")
    unterlagen = next((z for zs in f.values() for z in zs if z.startswith("https://www.evergabe.de/unterlagen/")), None)
    neben = w("Nebenangebote", "Nebenangebote sind")
    lose = w("Vergabe nach Losen", "Losweise Vergabe", "Aufteilung in mehrere Lose")
    titel = _norm(h.text(h.erstes(doc, "//h1")))
    beginn = h.datum_de(_datum(wb("Beginn der Ausführung", "Datum des Beginns") or _suche(BEGINN, text)))
    ende = h.datum_de(_datum(wb("Fertigstellung", "Ende der Ausführung", "Enddatum der Laufzeit") or _suche(ENDE, text)))
    if beginn and ende and ende < beginn:
        beginn = ende = None
    cpv = list(dict.fromkeys(m for v in (f.get("Hauptklassifizierungscode", []) + f.get("Haupteinstufung (cpv)", [])
                                         + f.get("Zusätzliche Einstufung (cpv)", [])) for m in CPV8.findall(v)))
    # NUTS nur der erste Wert (Beschaffer bzw. Erfüllungsort); spätere gehören zu Vergabekammern und Schlichtungsstellen
    nuts = next((NUTS.findall(v)[:1] for v in f.get("NUTS-3-Code", []) + f.get("Land, Gliederung (NUTS)", []) if NUTS.search(v)), [])
    orte = [_ort_kurz(x) for x in [wb("Ort der Ausführung", "Ort(e) der Ausführung", "Ort der Leistung")] if x]
    voll = h.volltext(pane) if pane is not None else None
    return h.bekanntmachung(
        rohdaten,
        quelle=KENNUNG,
        quell_id=vid,
        quell_url=quell_url or f"{VERZEICHNIS}/-/{vid}",
        abgerufen_am=abgerufen_am,
        bekanntmachungsart=_art(reiter),
        titel=titel or None,
        auftraggeber_name=ag,
        auftraggeber=adresse,
        kontakt=h.kontakt(telefon=erster("Telefon", "Telefonnummer"), email=erster("E-Mail", "E-Mail-Adresse")),
        eu=True if ordnung in EU_ORDNUNGEN or eu_richtlinie else False if ordnung in ("UVgO", "VOB/A", "VOL/A") or "national" in kopfzeilen.lower() else None,
        referenznummer=k.get("Vergabenummer") or w("Vergabenummer"),
        verfahrensart=verfahren,
        verfahrensart_eforms=h.verfahrensart_eforms(verfahren_voll),
        vergabeordnung=ordnung,
        ausfuehrungsorte=orte,
        nuts_codes=nuts,
        cpv_codes=cpv,
        langbeschreibung=leistung or None,
        aufteilung_in_lose=h.ja_nein(lose) if lose else None,
        nebenangebote=(False if neben and "nicht" in neben.lower() else True if neben else None),
        ausfuehrungsbeginn=beginn,
        ausfuehrungsende=ende,
        vergabeunterlagen_url=unterlagen,
        angebotsfrist=h.zeitpunkt_de(k.get("Angebots-/Teilnahmefrist")),
        bindefrist=h.datum_de(_datum(w("Ablauf der Bindefrist am") or _suche(BINDE, text))),
        veroeffentlicht_am=h.zeitpunkt_de(k.get("Veröffentlicht am")) or veroeffentlicht_am,
        auftragsart=h.auftragsart(wb("Art des Auftrag", "Art des Auftrages/Art") or kopfzeilen, cpv),
        # Kopf „Aktualisiert am“ (z. B. LASuV) kennt das Schema nicht; Änderungen erkennt der Lauf am Inhalts-Hash
        volltext=voll,
        volltext_quelle="seite" if voll else None,
    )


def bekanntmachung_aus_datei(rohdaten: bytes, abgerufen_am: datetime, veroeffentlicht_am: datetime | None = None, **_) -> Bekanntmachung:
    return bekanntmachung_aus_html(rohdaten, abgerufen_am, None, veroeffentlicht_am)


# ---------------------------------------------------------------- Adapter


class EvergabeDeAdapter(h.ListenAdapter):
    """Buchstabenseiten → Vergabestellen (je Stelle ein Abschnitt) → Details (nur neue Vergabe-IDs)."""

    kennung = KENNUNG
    liste_sortiert = False  # nach Vergabestellen geordnet: jede Stelle wird gelesen, Details nur für Unbekanntes
    abschnitte_einzeln = True  # eine gescheiterte Stelle hält die übrigen nicht auf
    buchstaben = BUCHSTABEN

    def __init__(self, konfiguration, abrufer) -> None:
        super().__init__(konfiguration, abrufer)
        self._pfade: dict[str, str] = {}

    def abschnitte(self) -> Iterable[str | None]:
        for b in self.buchstaben:
            try:
                antwort = self.abrufer.get(f"{VERZEICHNIS}?l={b}")
                h.antwort_pruefen(antwort, f"Verzeichnis {b}")
                if LEER.encode() in antwort.content:
                    # Buchstabe ohne Vergabestelle (Befund Nachtlauf 22.11.2026, „j“): die Seite meldet das selbst
                    # und hat dann auch keine Buchstabenleiste
                    continue
                if b"suche-ueber-vergabestellen" not in antwort.content:
                    raise RuntimeError(f"Verzeichnis {b}: Seite ohne Vergabestellen-Links (umgebaut?)")
            except Exception as fehler:  # noqa: BLE001 - ein Buchstabe für sich, wie ein Abschnitt
                self.abschnitt_fehler.append(f"Buchstabe {b}: {type(fehler).__name__}: {str(fehler)[:300]}")
                continue
            for name, pfad in vergabestellen(antwort.content):
                if self._pfade.get(name, pfad) != pfad:
                    name = f"{name} [{pfad}]"
                self._pfade[name] = pfad
                yield name

    def seiten(self, abschnitt: str | None, modus: Modus, seit: date | None) -> Iterator[list[h.Eintrag]]:
        pfad = self._pfade[abschnitt]
        seite = self.abrufer.get(urllib.parse.urljoin(BASIS_URL, pfad))
        h.antwort_pruefen(seite, f"Vergabestelle {abschnitt}")
        if b"Alle Ver" not in seite.content and b"result-list-item" not in seite.content:
            raise RuntimeError(f"Vergabestelle {abschnitt}: Seite ohne Trefferliste (umgebaut?)")
        yield auftraege(seite.content)

    def detail(self, eintrag: h.Eintrag) -> tuple[bytes, str, str]:
        url = urllib.parse.urljoin(BASIS_URL, eintrag.daten["pfad"])
        antwort = self.abrufer.get(url)
        h.antwort_pruefen(antwort, f"Detail {eintrag.quell_id}")
        if b"dl-row" not in antwort.content:
            raise RuntimeError(f"{eintrag.quell_id}: keine Eckdaten (Antwort von {antwort.url})")
        return antwort.content, url, eintrag.quell_id

    @classmethod
    def einzel_url(cls, quell_id: str, version: int | None = None) -> str:
        return f"{VERZEICHNIS}/-/{quell_id}"  # Befund 21.11.2026: „-“ statt Stellenname liefert dieselbe Detailseite

    def gesamtzahl(self) -> tuple[int, str, int]:
        n = sum(len(s) for a in self.abschnitte() for s in self.seiten(a, "full", None))
        return n, f"Vergaben mit anonymem Zugang bei {len(self._pfade)} Vergabestellen des Ausschreibungsverzeichnisses", 0

    @classmethod
    def parse(cls, rohdaten: bytes, abgerufen_am: datetime, quell_url: str, **kwargs) -> Bekanntmachung:
        # Quell-URL wie im Import (Dateiparser ohne Adresse): die Kurzform mit „-“ statt Stellenname
        return bekanntmachung_aus_html(rohdaten, abgerufen_am, None, kwargs.get("veroeffentlicht_am"))
