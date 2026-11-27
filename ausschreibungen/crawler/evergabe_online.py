"""Adapter e-Vergabe des Bundes (evergabe-online.de, Kennung ``evergabe-online``), Phase 8.

Zugang (Befund 9.11.2026, ohne Browser): Wicket-Anwendung mit Cookie-Pflicht. Die öffentliche
Suche ``/search.html`` zeigt die laufenden Verfahren (1.030 am 9.11.2026) als Tabelle
``#datatable``, zehn je Seite, nach Veröffentlichung absteigend. Geblättert wird über den
sitzungsgebundenen Link ``navigator-next``; der Server verlangt dafür den Referer der
Trefferseite (ohne Referer HTTP 403). Detailseite ``/tenderdetails.html?id=<n>`` (stabile
numerische ID) mit Kopfangaben (Abgabefrist, Geschäftszeichen, Vergabestelle, letzte Änderung)
und dem Bekanntmachungsformular (``#htmlDocument``, Kapitel mit Überschrift und Inhalt).
robots.txt sperrt PDF, XML, ``/ws-suche/`` und ``*jsessionid*``; geladen werden nur Suche und
Detailseite.

list: Trefferseiten blättern (inkrementell bis zur ersten Seite ohne neue ID). fetch:
Detailseite unverändert. parse: Formularkapitel → Modell.

Vergebene Aufträge (Nachtrag 24.11.2026, Ex-post gleichberechtigt): ``/search/awardedProcedure.html`` listet
die vergebenen Aufträge (1.924 am 24.11.2026) in derselben Wicket-Tabelle (Bezeichnung, Geschäftszeichen,
Vergabestelle; kein Datum), geblättert wie die Suche. Detailseite ``/contractAward.html?id=<n>``: Kopf wie bei
der Ausschreibung (Veröffentlichungsdatum und Abgabefrist der ursprünglichen Bekanntmachung), darunter die
Abschnitte Auftraggeber, Verfahren und Vergebene Leistung als ``dl`` (beauftragtes Unternehmen, Zeitraum der
Leistungserbringung). Die Nummer gehört zum Verfahren (``tenderdetails.html`` mit derselben Nummer zeigt nach
der Vergabe nichts mehr), deshalb Quell-ID ``vergeben-<n>``: die Vergabe ist eine eigene Bekanntmachung neben
der früher geladenen Ausschreibung.
"""

from __future__ import annotations

import re
from collections.abc import Iterator
from datetime import date, datetime
from urllib.parse import urljoin

from ausschreibungen.crawler import html_hilfen as h
from ausschreibungen.crawler.basis import Modus
from ausschreibungen.model.schema import Bekanntmachung

KENNUNG = "evergabe-online"
BASIS_URL = "https://www.evergabe-online.de"
SUCHE = f"{BASIS_URL}/search.html"
ID_MUSTER = re.compile(r"tender(?:details|documents)\.html\?(?:[^\"'&]*&(?:amp;)?)?id=(\d+)")
VERGEBEN = f"{BASIS_URL}/search/awardedProcedure.html"
VERGEBEN_ABSCHNITT = "vergeben"
VERGEBEN_PRAEFIX = "vergeben-"
VERGEBEN_MUSTER = re.compile(r"contractAward\.html\?(?:[^\"'&]*&(?:amp;)?)?id=(\d+)")
MAX_SEITEN = 500


def detail_url(quell_id: str) -> str:
    if quell_id.startswith(VERGEBEN_PRAEFIX):
        return f"{BASIS_URL}/contractAward.html?id={quell_id.removeprefix(VERGEBEN_PRAEFIX)}"
    return f"{BASIS_URL}/tenderdetails.html?id={quell_id}"


def _trefferzahl(text: str) -> int:
    m = re.search(r"Zeige \d+ bis \d+ von ([\d.]+)", text)
    if not m:
        raise RuntimeError("Trefferzahl nicht gefunden")
    return int(m.group(1).replace(".", ""))


class EvergabeOnlineAdapter(h.ListenAdapter):
    kennung = KENNUNG

    # --- list ---

    def abschnitte(self) -> list[str | None]:
        return [None, VERGEBEN_ABSCHNITT]  # laufende Verfahren, dann vergebene Aufträge

    def seiten(self, abschnitt: str | None, modus: Modus, seit: date | None) -> Iterator[list[h.Eintrag]]:
        vergeben = abschnitt == VERGEBEN_ABSCHNITT
        antwort = self.abrufer.get(VERGEBEN if vergeben else SUCHE)
        h.antwort_pruefen(antwort, "Vergebene Aufträge" if vergeben else "Suche")
        for _ in range(MAX_SEITEN):
            doc = h.dokument(antwort.content)
            yield vergebenliste(doc) if vergeben else trefferliste(doc)
            weiter = h.erstes(doc, "//table[@id='datatable']//a[contains(@class,'next') and @href]/@href")
            if not weiter:
                return
            referer = str(antwort.url)
            antwort = self.abrufer.get(urljoin(referer, weiter), headers={"Referer": referer})
            h.antwort_pruefen(antwort, "Trefferseite")

    # --- fetch ---

    def _sitzung(self) -> None:
        if not any(c.name == "COOKIES_SUPPORTED" for c in self.abrufer.client.cookies.jar):
            h.antwort_pruefen(self.abrufer.get(SUCHE), "Suche (Sitzung)")

    def detail(self, eintrag: h.Eintrag) -> tuple[bytes, str, str]:
        self._sitzung()
        antwort = self.abrufer.get(detail_url(eintrag.quell_id))
        h.antwort_pruefen(antwort, f"Detail {eintrag.quell_id}")
        return antwort.content, detail_url(eintrag.quell_id), eintrag.quell_id

    def einzel_url(self, quell_id: str, version: int | None = None) -> str:
        return detail_url(quell_id)

    def einzel_laden(self, quell_id: str, version: int | None = None) -> tuple[bytes, str]:
        inhalt, url, _ = self.detail(h.Eintrag(schluessel=quell_id))
        return inhalt, url

    def gesamtzahl(self) -> tuple[int, str, int]:
        summe = 0
        for url, was in ((SUCHE, "Suche"), (VERGEBEN, "Vergebene Aufträge")):
            antwort = self.abrufer.get(url)
            h.antwort_pruefen(antwort, was)
            summe += _trefferzahl(antwort.text)
        return summe, "laufende Verfahren und vergebene Aufträge laut Suche (Zeige … von N)", 0

    # --- parse ---

    @staticmethod
    def parse(rohdaten: bytes, abgerufen_am: datetime, quell_url: str, **kwargs) -> Bekanntmachung:
        return bekanntmachung_aus_html(rohdaten, abgerufen_am, quell_url, kwargs.get("veroeffentlicht_am"))


def trefferliste(doc) -> list[h.Eintrag]:
    eintraege = []
    for zeile in doc.xpath("//table[@id='datatable']/tbody/tr"):
        zellen = zeile.xpath("./td")
        link = h.erstes(zeile, ".//a[contains(@href,'tenderdetails.html')]/@href")
        m = ID_MUSTER.search(link or "")
        if not m or len(zellen) < 7:
            continue
        eintraege.append(
            h.Eintrag(
                schluessel=m.group(1),
                veroeffentlicht_am=h.zeitpunkt_de(h.text(zellen[6])),
                daten={"titel": h.text(zellen[0]), "referenznummer": h.text(zellen[1]), "vergabestelle": h.text(zellen[2])},
            )
        )
    return eintraege


def vergebenliste(doc) -> list[h.Eintrag]:
    """Trefferseite der vergebenen Aufträge: Bezeichnung (Link), Geschäftszeichen, Vergabestelle."""
    eintraege = []
    for zeile in doc.xpath("//table[@id='datatable']/tbody/tr"):
        zellen = zeile.xpath("./td")
        m = VERGEBEN_MUSTER.search(h.erstes(zeile, ".//a[contains(@href,'contractAward.html')]/@href") or "")
        if not m or len(zellen) < 3:
            continue
        eintraege.append(
            h.Eintrag(
                schluessel=f"{VERGEBEN_PRAEFIX}{m.group(1)}",
                daten={"titel": h.text(zellen[0]), "referenznummer": h.text(zellen[1]), "vergabestelle": h.text(zellen[2])},
            )
        )
    return eintraege


def _kapitel(doc) -> dict[str, object]:
    """Formularkapitel: Überschrift → Inhaltselement (erstes Vorkommen gewinnt)."""
    ergebnis: dict[str, object] = {}
    for kapitel in doc.xpath("//div[@id='htmlDocument']//div[contains(concat(' ',@class,' '),' chapter ')]"):
        kopf = h.erstes(kapitel, "./h4/div[@class='chapter-headline'] | ./div[@class='chapter-headline']")
        inhalt = h.erstes(kapitel, "./div[@class='chapter-content']")
        name = h.text(kopf)
        if name and inhalt is not None:
            ergebnis.setdefault(name, inhalt)
    return ergebnis


def _kopf(doc) -> dict[str, str]:
    ergebnis = {}
    for gruppe in doc.xpath("//div[contains(@class,'form-group')][label][.//p[contains(@class,'form-control-static')]]"):
        name = (h.text(h.erstes(gruppe, "./label")) or "").rstrip(":")
        wert = h.text(h.erstes(gruppe, ".//p[contains(@class,'form-control-static')]"))
        if name and wert:
            ergebnis.setdefault(name, wert)
    return ergebnis


def _paare(element) -> dict[str, str]:
    """``content-left``/``content-right``-Paare eines Kapitels (Anschrift des Auftraggebers)."""
    ergebnis = {}
    if element is None:
        return ergebnis
    for links in element.xpath(".//span[@class='content-left']"):
        rechts = h.erstes(links, "./following-sibling::span[1][@class='content-right' or @class='content-long']")
        name = (h.text(links) or "").rstrip(":")
        if name:
            ergebnis.setdefault(name, h.text(rechts))
    return ergebnis


# --- eForms-Darstellung ------------------------------------------------------------------------
# Seit eForms zeigt die Detailseite das Formular im Viewer-Format: verschachtelte
# ``<section title="block…">`` mit ``span.label`` und Werten in ``span.value``/``span.dynamic-label``.
# Die Block-Nummern verschieben sich je nach Formular (block04 ist mal Los, mal Organisationen),
# deshalb wird nach Beschriftungen gesucht. Befund 9.11.2026: 612 von 1.029 Seiten.

RECHTSGRUNDLAGE = {"vgv": "VgV", "vsvgv": "VSVgV", "vob-a-eu": "VOB/A-EU", "sektvo": "SektVO", "konzvgv": "KonzVgV", "uvgo": "UVgO", "vob-a": "VOB/A", "vol-a": "VOL/A"}
FORMULARTYP = {"wettbewerb": "auftragsbekanntmachung", "planung": "vorinformation", "ergebnis": "vergabebekanntmachung"}
EFORMS_DATUM = re.compile(r"(\d{2})/(\d{2})/(\d{4})(?:\D+(\d{1,2}):(\d{2}))?")
NUTS = re.compile(r"\(\s*(DE[0-9A-Z]{1,3})\s*\)")


def _label(sektion) -> str:
    return " ".join(sektion.xpath("string(./span[@class='label'][1])").split())


def _werte(sektion) -> str | None:
    """Werte eines Abschnitts (ohne Beschriftung und Füllzeichen), mit Leerzeichen verbunden."""
    teile = [" ".join(s.text_content().split()) for s in sektion.xpath("./span[@class='value' or @class='dynamic-label']")]
    return h.norm(" ".join(t for t in teile if t)) or None


def _kinder(sektion, label: str | None = None) -> list:
    return [s for s in sektion.xpath("./section[@title]") if label is None or _label(s) == label]


def _suche(sektion, label: str) -> list:
    return [s for s in sektion.xpath(".//section[@title]") if _label(s) == label]


def _erster_wert(sektion, label: str) -> str | None:
    return next((w for s in _suche(sektion, label) if (w := _werte(s))), None) if sektion is not None else None


def _eforms_zeitpunkt(wert: str | None) -> datetime | None:
    m = EFORMS_DATUM.search(wert or "")
    if not m:
        return None
    try:
        return datetime(int(m.group(3)), int(m.group(2)), int(m.group(1)), int(m.group(4) or 0), int(m.group(5) or 0), tzinfo=h.BERLIN)
    except ValueError:
        return None


def _zulaessig(wert: str | None) -> bool | None:
    t = (wert or "").lower()
    if t.startswith(("nicht zulässig", "nein")):
        return False
    if t.startswith(("zulässig", "erforderlich", "ja")):
        return True
    return None


def eforms_angaben(doc) -> dict | None:
    """Felder aus der eForms-Darstellung; None, wenn die Seite das alte Formular zeigt."""
    wurzeln = doc.xpath("//div[@id='htmlDocument']/section[@title]")
    if not wurzeln:
        return None
    nach_label = {}
    for w in wurzeln:
        nach_label.setdefault(_label(w), w)
    verfahren_w = nach_label.get("Verfahren")
    verfahren = next(iter(_kinder(verfahren_w, "Verfahren")), verfahren_w) if verfahren_w is not None else None
    lose_w = nach_label.get("Los")
    lose = _kinder(lose_w) if lose_w is not None else []
    info = nach_label.get("Informationen zur Bekanntmachung")

    # Auftraggeber: erste Organisation mit Rolle „Beschaffer“ (Name wie in Abschnitt 1)
    orgs = _kinder(nach_label["Organisationen"]) if "Organisationen" in nach_label else []
    beschaffer_name = _erster_wert(nach_label.get("Beschaffer"), "Offizielle Bezeichnung")
    mit_rolle = [o for o in orgs if any(_label(r) == "Beschaffer" for r in _suche(o, "Beschaffer"))]
    org = next((o for o in mit_rolle if _erster_wert(o, "Offizielle Bezeichnung") == beschaffer_name), mit_rolle[0] if mit_rolle else None)

    def org_wert(label: str) -> str | None:
        return next((_werte(s) for s in _kinder(org, label)), None) if org is not None else None

    land = org_wert("Land")
    auftraggeber = None
    if org is not None and (org_wert("Ort") or org_wert("Postleitzahl")):
        auftraggeber = h.Adresse(strasse=org_wert("Postanschrift"), plz=org_wert("Postleitzahl"), ort=org_wert("Ort"), land="DE" if land in (None, "Deutschland") else None)

    # Rechtsgrundlage: Richtlinie und Code (vgv, vsvgv, vob-a-eu …) im Abschnitt nach der Beschriftung
    ordnung = None
    eu = None
    for s in _suche(verfahren_w, "Rechtsgrundlage") if verfahren_w is not None else []:
        folgende = " ".join(" ".join(f.text_content().split()) for f in s.xpath("following-sibling::section[position() <= 2]"))
        eu = True if "Richtlinie" in folgende else eu
        code = next((RECHTSGRUNDLAGE[t] for t in re.findall(r"[a-z][a-z-]+", folgende) if t in RECHTSGRUNDLAGE), None)
        ordnung = ordnung or code

    cpv_texte = [_werte(s) for s in (_suche(verfahren_w, "Hauptklassifizierungscode") + _suche(verfahren_w, "Zusätzlicher Klassifizierungscode") if verfahren_w is not None else [])]
    for los in lose:
        cpv_texte += [_werte(s) for s in _suche(los, "Hauptklassifizierungscode") + _suche(los, "Zusätzlicher Klassifizierungscode")]
    orte, nuts = [], []
    for s in (_suche(verfahren_w, "Erfüllungsort") if verfahren_w is not None else []) + [x for los in lose for x in _suche(los, "Erfüllungsort")]:
        ort = next((_werte(k) for k in _kinder(s, "Ort")), None)
        if ort and ort not in orte:
            orte.append(ort)
        for k in _kinder(s, "NUTS-3-Code"):
            for code in NUTS.findall(k.text_content()):
                if code not in nuts:
                    nuts.append(code)

    los_texte = []
    for los in lose:
        titel = next((_werte(s) for s in _kinder(los, "Titel")), None)
        beschreibung = next((_werte(s) for s in _kinder(los, "Beschreibung")), None)
        if beschreibung:
            los_texte.append(f"{titel}: {beschreibung}" if titel and len(lose) > 1 else beschreibung)

    def los_wert(label: str) -> str | None:
        return next((w for los in lose if (w := _erster_wert(los, label))), None)

    formular = (_erster_wert(info, "Formulartyp") or "").lower()
    return {
        "bekanntmachungsart": FORMULARTYP.get(formular),
        "auftraggeber_name": beschaffer_name or (org_wert("Offizielle Bezeichnung") if org is not None else None),
        "auftraggeber": auftraggeber,
        "kontakt": h.kontakt(telefon=org_wert("Telefon"), email=org_wert("E-Mail"), url=org_wert("Internet-Adresse")),
        "referenznummer": next((_werte(s) for s in _kinder(verfahren, "Interne Kennung")), None) if verfahren is not None else None,
        "kurzbeschreibung": next((_werte(s) for s in _kinder(verfahren, "Beschreibung")), None) if verfahren is not None else None,
        "langbeschreibung": "\n\n".join(los_texte) or None,
        "verfahrensart": next((_werte(s) for s in _kinder(verfahren, "Verfahrensart")), None) if verfahren is not None else None,
        "vergabeordnung": ordnung,
        "eu": eu,
        "art_des_auftrags": _erster_wert(verfahren_w, "Art des Auftrags"),
        "cpv_codes": h.cpv_codes(*cpv_texte),
        "ausfuehrungsorte": orte,
        "nuts_codes": nuts,
        "lose_anzahl": len(lose) or None,
        "angebotsfrist": _eforms_zeitpunkt(los_wert("Frist für den Eingang der Angebote")),
        "teilnahmefrist": _eforms_zeitpunkt(los_wert("Frist für den Eingang der Teilnahmeanträge")),
        "ausfuehrungsbeginn": d.date() if (d := _eforms_zeitpunkt(los_wert("Datum des Beginns"))) else None,
        "ausfuehrungsende": d.date() if (d := _eforms_zeitpunkt(los_wert("Enddatum der Laufzeit"))) else None,
        "nebenangebote": _zulaessig(los_wert("Nebenangebote")),
        "angebot_elektronisch": _zulaessig(los_wert("Elektronische Einreichung")),
        "vergabeunterlagen_url": los_wert("Internetadresse der Auftragsunterlagen"),
    }


ARTEN = (
    ("vorinformation", ("vorinformation",)),
    ("vergabebekanntmachung", ("vergebene", "vergabebekanntmachung", "ex-post", "zuschlag")),
)


def _art(ueberschrift: str | None) -> str:
    t = (ueberschrift or "").lower()
    for art, merkmale in ARTEN:
        if any(m in t for m in merkmale):
            return art
    return "auftragsbekanntmachung"


def bekanntmachung_aus_html(rohdaten: bytes, abgerufen_am: datetime, quell_url: str | None = None, veroeffentlicht_am: datetime | None = None) -> Bekanntmachung:
    doc = h.dokument(rohdaten)
    text = rohdaten.decode("utf-8", "replace")
    m = ID_MUSTER.search(text)
    if not m and (v := VERGEBEN_MUSTER.search(text)):
        return vergabe_aus_html(doc, rohdaten, abgerufen_am, f"{VERGEBEN_PRAEFIX}{v.group(1)}")
    if not m:
        raise ValueError("evergabe-online: keine Verfahrens-ID in der Detailseite")
    quell_id = m.group(1)
    kopf = _kopf(doc)
    kap = _kapitel(doc)

    def k(*namen: str) -> str | None:
        for name in namen:
            if name in kap:
                return h.text(kap[name])
        return None

    def beginnt(praefix: str):
        return next((el for name, el in kap.items() if name.startswith(praefix)), None)

    titel = h.text(h.erstes(doc, "//title"))
    if titel:
        titel = titel.split(" - Ausschreibungsdetails")[0]
    hauptauftraggeber = kap.get("Hauptauftraggeber (zur Angebotsabgabe auffordernde Stelle)")
    anschrift = _paare(hauptauftraggeber if hauptauftraggeber is not None else kap.get("Öffentlicher Auftraggeber (Vergabestelle)"))
    name = anschrift.get("Name") or kopf.get("Vergabestelle")
    art_text = h.text(h.erstes(doc, "//div[@id='htmlDocument']//div[@class='procedure-header']/h2"))
    verfahren_kopf = next((n for n in kap if n.startswith("Verfahrensart ")), None)
    verfahren = k("Verfahrensart") or (re.sub(r"^Verfahrensart\s*[„\"]?|[“\"]$", "", verfahren_kopf) if verfahren_kopf else None) or h.text(h.erstes(doc, "//div[@id='htmlDocument']//div[@class='procedure-header']/h3"))
    ordnung = h.vergabeordnung(verfahren)
    form = (k("Form der Angebote", "Zugelassene Angebotsabgabe") or "").lower()
    cpv = h.cpv_codes(k("CPV-Codes"))
    lose_text = k("Anzahl, Größe und Art der Lose")
    lose_anzahl = int(lose_text.split()[0]) if lose_text and lose_text.split()[0].isdigit() else 1 if lose_text and lose_text.lower().startswith("keine") else None
    frist_text = k("Bestimmungen über die Ausführungsfrist") or ""
    beginn = k("Beginn der Ausführung") or (re.search(r"Beginn:\s*(\d{1,2}\.\d{1,2}\.\d{4})", frist_text) or [None, None])[1]
    ende = k("Fertigstellung oder Dauer der Leistungen") or (re.search(r"Ende:\s*(\d{1,2}\.\d{1,2}\.\d{4})", frist_text) or [None, None])[1]
    teilnahme = next((v for n, v in kopf.items() if "Teilnahme" in n), None) or k("Ablauf der Teilnahmefrist", "Ablauf der Bewerbungsfrist")
    unterlagen_el = kap.get("Vertraulichkeit")
    if unterlagen_el is None:
        unterlagen_el = beginnt("Vergabeunterlagen werden")
    unterlagen = h.erstes(unterlagen_el, ".//a/@href") if unterlagen_el is not None else None
    sprache = k("Sprache") or h.text(beginnt("Sprache")) or "deutsch"
    leistung = k("Art und Umfang der Leistung") or h.text(beginnt("Art und Umfang der Leistung"))
    ort = k("Ort der Leistungserbringung", "Ort der Ausführung")
    # eForms-Darstellung (Viewer-Abschnitte) ergänzt, was das alte Formular nicht liefert; die Werte
    # des alten Formulars und des Seitenkopfs haben Vorrang (Golden-Sets der UVgO-/VOB-Formulare).
    e = eforms_angaben(doc) or {}

    def oder(wert, schluessel: str):
        return wert if wert not in (None, "", []) else e.get(schluessel)

    name = anschrift.get("Name") or e.get("auftraggeber_name") or kopf.get("Vergabestelle")
    verfahren = oder(verfahren, "verfahrensart")
    ordnung = oder(ordnung, "vergabeordnung") or h.vergabeordnung(verfahren)
    cpv = oder(cpv, "cpv_codes")
    lose_anzahl = oder(lose_anzahl, "lose_anzahl")
    eu = True if ordnung in ("VgV", "SektVO", "KonzVgV", "VSVgV", "VOB/A-EU") else False if ordnung in ("UVgO", "VOB/A", "VOL/A") else e.get("eu")
    plz, ort_ag = anschrift.get("Postleitzahl (PLZ)"), anschrift.get("Ort")
    adresse = h.Adresse(strasse=anschrift.get("Straße, Hausnummer"), plz=plz, ort=ort_ag, land="DE") if (plz or ort_ag) else e.get("auftraggeber")
    kontakt = h.kontakt(telefon=anschrift.get("Telefon"), email=anschrift.get("E-Mail")) or e.get("kontakt")
    return h.bekanntmachung(
        rohdaten,
        quelle=KENNUNG,
        quell_id=quell_id,
        quell_url=detail_url(quell_id),  # kanonisch; Wicket hängt Seitenzähler an (?3&id=…)
        abgerufen_am=abgerufen_am,
        bekanntmachungsart=e.get("bekanntmachungsart") or _art(art_text),
        titel=titel,
        auftraggeber_name=name,
        sprache="de" if sprache.lower().startswith("deutsch") else None,
        eu=eu,
        referenznummer=kopf.get("Geschäftszeichen") or k("Geschäftszeichen") or e.get("referenznummer"),
        auftraggeber=adresse,
        kontakt=kontakt,
        verfahrensart=verfahren,
        verfahrensart_eforms=h.verfahrensart_eforms(verfahren),
        vergabeordnung=ordnung,
        angebot_elektronisch=("elektronisch" in form) if form else e.get("angebot_elektronisch"),
        signatur_fortgeschritten=("fortgeschritten" in form) if form else None,
        signatur_qualifiziert=("qualifiziert" in form) if form else None,
        angebot_schriftlich=any(w in form for w in ("schriftlich", "postalisch", "papier")) if form else None,
        ausfuehrungsorte=[x for x in [ort] if x] or e.get("ausfuehrungsorte", []),
        nuts_codes=e.get("nuts_codes", []),
        kurzbeschreibung=e.get("kurzbeschreibung"),
        langbeschreibung=oder(leistung, "langbeschreibung"),
        cpv_codes=cpv,
        aufteilung_in_lose=(lose_anzahl > 1) if lose_anzahl else h.ja_nein(k("Losweise Vergabe")),
        nebenangebote=h.ja_nein(k("Zulassung von Nebenangeboten", "Nebenangebote")) if k("Zulassung von Nebenangeboten", "Nebenangebote") else e.get("nebenangebote"),
        ausfuehrungsbeginn=h.datum_de(beginn) or e.get("ausfuehrungsbeginn"),
        ausfuehrungsende=h.datum_de(ende) or e.get("ausfuehrungsende"),
        vergabeunterlagen_url=unterlagen or e.get("vergabeunterlagen_url"),
        frist_anforderung_unterlagen=h.zeitpunkt_de(k("Anforderungsfrist")),
        angebotsfrist=h.zeitpunkt_de(k("Ablauf der Angebotsfrist") or kopf.get("Abgabefrist Angebot")) or e.get("angebotsfrist"),
        teilnahmefrist=h.zeitpunkt_de(teilnahme) or e.get("teilnahmefrist"),
        bindefrist=h.datum_de(k("Ablauf der Bindefrist")),
        veroeffentlicht_am=h.zeitpunkt_de(kopf.get("Veröffentlichungsdatum")) or veroeffentlicht_am,
        auftragsart=h.auftragsart(k("Vertragsart") or e.get("art_des_auftrags") or art_text, cpv),
        volltext=(voll := h.volltext(doc, entfernen=(".//a[@title='Teilnahme aktivieren']",), hauptbereich=True, ohne_zeilen=OHNE_ZEILEN)),
        volltext_quelle="seite" if voll else None,
    )


def _abschnitte_dl(doc) -> dict[str, dict[str, str]]:
    """Seite eines vergebenen Auftrags: Abschnitt (``h4``) → Beschriftung (``dt``) → Wert (``dd``); „-“ zählt als leer."""
    ergebnis: dict[str, dict[str, str]] = {}
    for sektion in doc.xpath("//div[@id='htmlDocument']/section"):
        felder: dict[str, str] = {}
        for dt in sektion.xpath(".//dt"):
            name = (h.text(dt) or "").rstrip(":")
            wert = h.text(h.erstes(dt, "./following-sibling::dd[1]"))
            if name and wert and wert.strip("-. "):
                felder.setdefault(name, wert)
        ergebnis.setdefault(h.text(h.erstes(sektion, "./h4")) or "", felder)
    return ergebnis


def _eu(verfahren: str | None) -> bool | None:
    """„National …“ (unterhalb der EU-Schwelle) bzw. „EU …“ vor der Verfahrensart."""
    if not verfahren:
        return None
    if verfahren.startswith("National"):
        return False
    return True if re.match(r"(EU|Europaweit)\b", verfahren) else None


def vergabe_aus_html(doc, rohdaten: bytes, abgerufen_am: datetime, quell_id: str) -> Bekanntmachung:
    """Vergebener Auftrag (``contractAward.html``); das beauftragte Unternehmen steht im Volltext."""
    kopf = _kopf(doc)
    teile = _abschnitte_dl(doc)
    ag, verfahren_t, leistung = teile.get("Auftraggeber", {}), teile.get("Verfahren", {}), teile.get("Vergebene Leistung", {})
    titel = h.text(h.erstes(doc, "//div[@class='procedure-infos']/section/h4")) or verfahren_t.get("Auftragsgegenstand")
    referenz = kopf.get("Geschäftszeichen") or verfahren_t.get("Geschäftszeichen")
    verfahren = verfahren_t.get("Verfahrensart")
    umfang = leistung.get("Art und Umfang der Leistung")
    # Zeitraum: „30.10.2026 bis 31.12.2026“ oder „bis 31.12.2026“; ein einzelnes Datum ohne „bis“ bleibt offen
    zeitraum_text = leistung.get("Zeitraum der Leistungserbringung") or ""
    zeitraum = re.findall(r"\d{1,2}\.\d{1,2}\.\d{4}", zeitraum_text)
    if len(zeitraum) == 1:
        zeitraum = [None, zeitraum[0]] if re.match(r"bis\s", zeitraum_text) else []
    plz, ort = ag.get("Postleitzahl"), ag.get("Ort")
    return h.bekanntmachung(
        rohdaten,
        quelle=KENNUNG,
        quell_id=quell_id,
        quell_url=detail_url(quell_id),
        abgerufen_am=abgerufen_am,
        bekanntmachungsart="vergabebekanntmachung",
        titel=titel,
        auftraggeber_name=ag.get("Name") or kopf.get("Vergabestelle"),
        sprache="de",
        eu=_eu(verfahren),
        referenznummer=referenz,
        auftraggeber=h.Adresse(strasse=ag.get("Straße, Hausnummer"), plz=plz, ort=ort, land="DE") if (plz or ort) else None,
        kontakt=h.kontakt(telefon=ag.get("Telefon"), email=ag.get("E-Mail")),
        verfahrensart=verfahren,
        verfahrensart_eforms=h.verfahrensart_eforms(re.sub(r"\bTW\b", "Teilnahmewettbewerb", verfahren or "")),
        vergabeordnung=h.vergabeordnung(verfahren),
        kurzbeschreibung=umfang if umfang not in (None, titel, referenz) else None,
        ausfuehrungsbeginn=h.datum_de(zeitraum[0]) if len(zeitraum) == 2 and zeitraum[0] else None,
        ausfuehrungsende=h.datum_de(zeitraum[1]) if len(zeitraum) == 2 else None,
        # Datum der ursprünglichen Bekanntmachung; die Seite nennt kein Vergabedatum
        veroeffentlicht_am=h.zeitpunkt_de(kopf.get("Veröffentlichungsdatum")),
        auftragsart=h.auftragsart(verfahren_t.get("Vertragsart")),
        volltext=(voll := h.volltext(doc, hauptbereich=True, ohne_zeilen=OHNE_ZEILEN)),
        volltext_quelle="seite" if voll else None,
    )


# Bedienhinweise der Detailseite, die nicht zur Bekanntmachung gehören (Volltext); die Schaltfläche
# „Teilnahme aktivieren“ entfällt als Element
OHNE_ZEILEN = (
    "Zur Einhaltung der Teilnahmefrist wählen Sie vor deren Ablauf 'Teilnahme aktivieren' und laden mit Hilfe des AnA-Web die Vergabeunterlagen herunter.",
    "HTML PDF XML",
    "PDF XML",
)


def bekanntmachung_aus_datei(rohdaten: bytes, abgerufen_am: datetime, veroeffentlicht_am: datetime | None = None, **_) -> Bekanntmachung:
    """Dateiparser für den Server-Import: Verfahrens-ID steht in der Seite."""
    return bekanntmachung_aus_html(rohdaten, abgerufen_am, None, veroeffentlicht_am)
