"""Adapter DAB-Kommunalbaustein (Deutsches Ausschreibungsblatt, ``wlp.php``; Kennung ``dab-kommunal``), Welle 21
(22.11.2026).

Befund 22.11.2026 (Kommunal-Scan-Sitzung, in der Hauptsession live nachgeprüft): Das Deutsche Ausschreibungsblatt zeigt
ohne Konto nur Kopfdaten; Auftraggeber und Text liegen hinter dem Tarif. Kommunen, die ihre Verfahren über die
DAB-eVergabe führen, binden aber auf ihrer Ausschreibungsseite einen Baustein ein:
``<script src="https://www.deutsches-ausschreibungsblatt.de/wlp.php?current|post|ante">``. Er schreibt die Liste der
laufenden Ausschreibungen (``current``), vergebenen Aufträge (``post``, Ex-post) bzw. Vorinformationen (``ante``) der
Kommune, je Zeile ``data-href='<Vergabenummer>' data-svar='<64 Hex>'``, Titel (auf 120 Zeichen gekürzt) und Datum. Ein
Klick führt auf ``/VN/<Vergabenummer>/scst<svar>``: das schaltet die Bekanntmachung in der Sitzung frei (Cookie
``PHPSESSID``) und leitet auf ``/ausschreibung#/<30 Hex>`` weiter; der Text kommt dann als JSON von
``/lookup/index.php?module=notices&method=displaySingle&params=<30 Hex>/txt/0`` (``payload`` = HTML), ohne Konto.

* **Mandant über den Referer:** ``wlp.php`` wählt die Kommune über den Referer der einbettenden Seite (ohne Referer
  7 Byte Platzhalter). Der Adapter setzt dafür die tatsächlich einbettende Seite der Kommune (``STELLEN``), so wie der
  Browser beim Laden dieser Seite; kein erfundener Referer, eigener User-Agent. **Entscheidung des Nutzers 22.11.2026:
  „Ja, Referer erlaubt“ / „Ja, DAB bauen“.**
* **Herkunftsmarken:** Der Text trägt eingestreute Marken ``<span class='noprint watermark'>Quelle: DABL, <Base64></span>``
  (je Leser verschieden). Die Rohdatei bleibt unverändert; der Parser entfernt die Marken vor dem Lesen.
* Die Texte folgen denselben Vorlagen wie bei vergabe24-Whitelabel (eForms, VOB/A „a) … x)“, UVgO „1. … 14.“,
  Ex-post-Kurzformen): Felder über ``vergabe24_whitelabel.formularfelder``.

Rohdatei = ZIP mit ``zeile.html`` (die Listenzeile, byte-genauer Ausschnitt der ``wlp.php``-Antwort), ``text.json``
(die ``displaySingle``-Antwort, unverändert) und ``abruf.json`` (Stelle, Liste, Vergabenummer, 30-Hex-Kennung aus der
Weiterleitung). Quell-ID ist die Vergabenummer.

Jeder Lauf liest alle Stellen (53 Stellen × 3 Listen ≈ 14 min bei 5 s), Freischaltung und Text nur für neue
Vergabenummern (2 Abrufe je Eintrag, der Weiterleitung auf die DAB-Seite wird nicht gefolgt). robots.txt und AGB: siehe ``config/dab-kommunal.yaml``; nur Testphase.
"""

from __future__ import annotations

import html
import io
import json
import re
import zipfile
from collections.abc import Iterable, Iterator
from datetime import date, datetime

from ausschreibungen.crawler import html_hilfen as h
from ausschreibungen.crawler import vergabe24_whitelabel as v24
from ausschreibungen.crawler.basis import Modus
from ausschreibungen.model.schema import Bekanntmachung, ist_pruefstelle

KENNUNG = "dab-kommunal"
DAB = "https://www.deutsches-ausschreibungsblatt.de"
LISTEN = {"current": "auftragsbekanntmachung", "post": "vergabebekanntmachung", "ante": "vorinformation"}
# Zwei Formen (22.11.2026): ``<tr data-href=… data-svar=…>`` und bei Gruppen (Kreis Viersen mit Schwalmtal …)
# ``<tr data-pgind=… data-pgall=… data-vstid='<Vergabestelle>' data-href=… data-svar=…>``
ZEILE = re.compile(rb"<tr\b[^>]*?\bdata-href='([^']+)'[^>]*?\bdata-svar='([0-9a-f]{64})'[^>]*>\s*<td class='fc'>[^<]*</td>"
                   rb"\s*<td><a[^>]*>(.*?)</a></td>\s*<td>([^<]*)</td>\s*</tr>", re.S)
ZEILEN_ROH = re.compile(rb"<tr\b[^>]*\bdata-href='")
WEITER = re.compile(r"#/([0-9a-f]{30})\b")
WASSERZEICHEN = re.compile(r"<span class='noprint watermark'>.*?</span>", re.S)
ZIP_ZEIT = (2026, 1, 1, 0, 0, 0)

# Stellen: Domain → tatsächlich einbettende Seite (Befund der Kommunal-Scan-Sitzung 22.11.2026, Datei
# dab-wlp-zaehlung-2026-11-22.tsv; je Seite im HTML ``<script src=".../wlp.php?…">`` nachgewiesen, die vier der Nachsuche
# und Alpen am 22.11. in der Hauptsession nachgeprüft). Nicht aufgenommen: Damme und Kreis Steinburg (betten den Baustein
# ein, DAB antwortet auf diese Seiten aber mit 0 Byte, kein Mandant).
STELLEN: dict[str, str] = {
    "alpen.de": "https://www.alpen.de/de/inhalt/vergebene-auftraege/",
    "amt-eider.de": "https://www.amt-eider.de/aktuelles/ausschreibungen-vergaben",
    "amt-eiderstedt.de": "https://www.amt-eiderstedt.de/Amt-und-Gemeinden/Amt-Eiderstedt/Ausschreibungen-VOB-UVGO/",
    "bad-segeberg.de": "https://www.bad-segeberg.de/rathaus-politik/informations-und-serviceangebote/informationen-zu-ausschreibungen-und-vergaben",
    "bad-zwischenahn.de": "https://www.bad-zwischenahn.de/de/rathaus/aktuelles/ausschreibungen.php?navid=980900980900",
    "bakum.de": "https://www.bakum.de/buergerinfos/ausschreibungen/",
    "barssel.de": "https://barssel.de/ausschreibungen/",
    "bbs-mannheim.de": "https://www.bbs-mannheim.de/unternehmen/ausschreibungen-bbs-mannheim/",
    "bedburg.de": "https://www.bedburg.de/Buergerservice-Rathaus-und-Politik/Anliegen-von-A-Z.htm/Dienstleistungen/Zentrale-Vergabestelle.html",
    "bernkastel-kues.de": "https://www.bernkastel-kues.de/wirtschaft/ausschreibungen-vergaben/",
    "bernkastel-wittlich.de": "https://www.bernkastel-wittlich.de/kreisverwaltung/vergaben/",
    "cloppenburg.de": "https://www.cloppenburg.de/portal/seiten/ausschreibungen-900000144-31040.html",
    "dinslaken.de": "https://www.dinslaken.de/stadt-buergerservice/aktuelles/ausschreibungen",
    "emmerich.de": "https://www.emmerich.de/stadt-rathaus/aktuelles/vergabeplattform",
    "friesoythe.de": "https://www.friesoythe.de/verwaltung-politik/aktuelles/aktuelle-ausschreibungen/",
    "garrel.de": "https://www.garrel.de/portal/seiten/auftragsvergabe-908000375-24300.html?rubrik=908000001",
    "geesthacht.de": "https://www.geesthacht.de/Unser-Geesthacht/Aktuelles/%C3%96ffentliche-Ausschreibungen/",
    "gevelsberg.de": "https://www.gevelsberg.de/Rathaus/Ausschreibungen-und-Vergabeverfahren/",
    "goch.de": "https://www.goch.de/ausschreibungen",
    "grossefehn.de": "https://www.grossefehn.de/gemeinde-politik/aktuelles/ausschreibungen-vob-uvgo/aktuelle-ausschreibungen/",
    "hameln.de": "https://www.hameln.de/de/buergerservice-verwaltung/die-stadtverwaltung/zentrale-vergabestelle/aktuelle-ausschreibungen",
    "hamminkeln.de": "https://www.hamminkeln.de/rathaus-buergerservice/buergerservice/ausschreibungen",
    "herten.de": "https://www.herten.de/rathaus/ausschreibungen",
    "hwk-bls.de": "https://www.hwk-bls.de/artikel/ausschreibungen-der-handwerkskammer-22,21,105.html",
    "kalkar.de": "https://www.kalkar.de/service-rathaus/fuer-unternehmen/vergabestelle-und-oeffentliche-auftraege",
    "kempen.de": "https://www.kempen.de/stadt-rathaus-politik/aktuelles/ausschreibungen",
    "kreis-oh.de": "https://www.kreis-oh.de/B%C3%BCrger-Kreis-Verwaltung/B%C3%BCrgerservice/Ausschreibungen-Vergabeverfahren/",
    "kreis-viersen.de": "https://www.kreis-viersen.de/landkreis/zentrale-vergabestelle",
    "landkreis-stade.de": "https://www.landkreis-stade.de/verwaltung-politik/kreisverwaltung/amtliche-meldungen/ausschreibungen/",
    "lkclp.de": "https://www.lkclp.de/ausschreibungen/aktuelle-ausschreibungen",
    "loeningen.de": "https://www.loeningen.de/buergerservice-stadt/aktuelles/bekanntmachungen-ausschreibungen/vergaben-bekanntmachungen/",
    "lotte.de": "https://www.lotte.de/bauen-wohnen/ausschreibungen",
    "moers.de": "https://www.moers.de/rathaus-politik/aktuelles/oeffentliche-ausschreibungen",
    "moormerland.de": "https://www.moormerland.de/rathaus/vergabeverfahren",
    "nettetal.de": "https://www.nettetal.de/rathaus-verwaltung/finanzen/kaemmerei/zentrale-vergabestelle",
    "neukirchen-vluyn.de": "https://www.neukirchen-vluyn.de/dienstleistungen/ausschreibungen-und-vergabeverfahren",
    "ostrhauderfehn.de": "https://www.ostrhauderfehn.de/wirtschaft-1/ausschreibungen",
    "rathaus.hesel.de": "https://rathaus.hesel.de/Aktuelles/Ausschreibungen---Vergaben",
    "rhauderfehn.de": "https://www.rhauderfehn.de/rathaus/ausschreibungen/abgeschlossene-vergabeverfahren",
    "rheinberg.de": "https://www.rheinberg.de/ausschreibungen-vergaben",
    "ruethen.de": "https://www.ruethen.de/rathaus/verwaltung/ausschreibungen-ab-15052023",
    "saterland.de": "https://www.saterland.de/Verwaltung-und-Politik/Aktuelles/Ausschreibungen-/",
    "stadt-rees.de": "https://www.stadt-rees.de/bauen-wirtschaft/oeffentliche-ausschreibungen/aktuelle-oeffentliche-ausschreibungen/",
    "stadt-stade.info": "https://www.stadt-stade.info/rathaus-politik/die-verwaltung/vergabewesen/",
    "swisttal.de": "https://www.swisttal.de/ausschreibungen/",
    "vechta.de": "https://www.vechta.de/vergabestelle/beabsichtigte-ausschreibungen",
    "vg-wittlich-land.de": "https://www.vg-wittlich-land.de/vg_wittlich_land/Aktuelles/%C3%96ffentliche%20Ausschreibungen/",
    "viersen.de": "https://www.viersen.de/rathaus-politik/vergabeplattform-der-stadt-viersen",
    "weener.de": "https://www.weener.de/stadtinfos/aktuelles/ausschreibungen",
    "westerstede.de": "https://www.westerstede.de/rathaus/aktuelles/ausschreibungen/",
    "wickede.de": "https://www.wickede.de/rathaus-service/ausschreibungen/aktuelle-ausschreibungen",
    "wittlich.de": "https://www.wittlich.de/de/rathaus/stadtverwaltung/ausschreibungen-vergaben/",
    "xanten.de": "https://www.xanten.de/rathaus-buergerservice/digitales-services/services-von-a-z/ausschreibungen-vergabe",
}


def _dekodieren(wert: bytes) -> str:
    """Die Antwort heißt immer ISO-8859-1, die Titel sind je Mandant aber UTF-8 (Kreis Viersen) oder Latin-1 (Geesthacht)."""
    try:
        return wert.decode("utf-8")
    except UnicodeDecodeError:
        return wert.decode("cp1252", errors="replace")


def zeilen_der_liste(rohdaten: bytes) -> list[tuple[str, str, str, str, bytes]]:
    """(Vergabenummer, svar, Titel, Datum, byte-genaue Zeile) je Zeile einer ``wlp.php``-Antwort."""
    ergebnis = []
    for m in ZEILE.finditer(rohdaten):
        vn, svar, titel, datum = (_dekodieren(x) for x in m.groups())
        ergebnis.append((vn.strip(), svar, h.norm(html.unescape(re.sub(r"<[^>]+>", "", titel))), datum.strip(), m.group(0)))
    return ergebnis


def buendel(zeile: bytes, text: bytes, abruf: dict) -> bytes:
    puffer = io.BytesIO()
    teile = (("zeile.html", zeile), ("text.json", text),
             ("abruf.json", json.dumps(abruf, ensure_ascii=False, sort_keys=True).encode("utf-8")))
    with zipfile.ZipFile(puffer, "w", zipfile.ZIP_DEFLATED) as archiv:
        for name, inhalt in teile:
            info = zipfile.ZipInfo(name, date_time=ZIP_ZEIT)
            info.compress_type = zipfile.ZIP_DEFLATED
            archiv.writestr(info, inhalt)
    return puffer.getvalue()


def entbuendeln(rohdaten: bytes) -> tuple[bytes, dict, dict]:
    with zipfile.ZipFile(io.BytesIO(rohdaten)) as archiv:
        return archiv.read("zeile.html"), json.loads(archiv.read("text.json")), json.loads(archiv.read("abruf.json"))


def freischalt_url(vn: str, svar: str) -> str:
    return f"{DAB}/VN/{vn}/scst{svar}"


def kurzlink(vn: str) -> str:
    """Fester Verweis auf die Bekanntmachung (der Schlüssel ``svar`` wechselt je Abruf der Liste, Befund 22.11.2026; ohne
    ihn zeigt das DAB nur die Kopfdaten)."""
    return f"{DAB}/VN/{vn}"


def text_url(kennung: str) -> str:
    return f"{DAB}/lookup/index.php?module=notices&method=displaySingle&params={kennung}/txt/0"


# ---------------------------------------------------------------- Detail


def _ist_datum(wert: str) -> bool:
    return bool(h.DATUM.search(wert))


def _unter_ueberschrift(z: list[str], muster: str, zeilen: int = 4) -> str | None:
    """Text der ``zeilen`` Zeilen unter einer Abschnittsüberschrift (DAB-VOB „o) Ablauf der Angebotsfrist / am: /
    25.11.2026 / um: / 11:30 Uhr“), zusammengefügt."""
    regex = re.compile(r"^(?:[a-z]{1,2}\)|\d{1,2}\.)\s*" + muster, re.I)
    i = next((i for i, x in enumerate(z) if regex.match(x)), None)
    return " ".join(z[i + 1:i + 1 + zeilen]) if i is not None else None


def _ort_unter_ueberschrift(z: list[str]) -> str | None:
    """VOB „e) Ort der Ausführung“ als eigene Zeile, darunter Name, Straße, PLZ Ort bis zum nächsten Abschnitt."""
    i = next((i for i, x in enumerate(z) if re.match(r"^(?:[a-z]{1,2}\)|\d{1,2}\.)\s*Ort der Ausführung$", x)), None)
    if i is None:
        return None
    teile = []
    for zeile in z[i + 1:i + 8]:
        if v24.ABSCHNITT.match(zeile) or zeile.endswith(":"):
            break
        teile.append(zeile)
    return ", ".join(teile) or None


def _dab_felder(z: list[str], f: dict) -> None:
    """Beschriftungen der DAB-Fassungen der Vorlagen, die ``formularfelder`` (vergabe24) nicht kennt; nur Lücken füllen.
    Ausnahme Auftraggeber: Nennt die UVgO-Vorlage unter „2. Zuschlagserteilende Stelle“ eine eigene Stelle (Kreis Viersen
    für Schwalmtal, Grefrath …), ist diese der Auftraggeber, nicht die auffordernde Zentrale Vergabestelle."""
    i = next((i for i, x in enumerate(z) if re.match(r"^\d{1,2}\.\s*Zuschlagserteilende Stelle", x)), None)
    if i is not None:
        name, adresse, block = v24._auftraggeber(z[i + 1:i + 12])
        if name and not re.match(r"(?i)siehe oben|wie (unter )?1", name) and adresse:
            f["auftraggeber_name"], f["auftraggeber"] = name, adresse
    if not f.get("angebotsfrist"):
        wert = v24._wert(z, "Angebote sind einzureichen bis", gilt=_ist_datum) or _unter_ueberschrift(z, r"Ablauf der Angebotsfrist")
        f["angebotsfrist"] = v24._datum_mit_uhrzeit(wert)
    if not f.get("bindefrist"):
        f["bindefrist"] = h.datum_de(v24._wert(z, "Ablauf der Bindefrist am", "Ablauf der Bindefrist", gilt=_ist_datum))
    f["eroeffnungstermin"] = v24._datum_mit_uhrzeit(_unter_ueberschrift(z, r"Eröffnungstermin"))
    if not f.get("ausfuehrungsorte"):
        t = v24._nach(z, "Ort der Leistung", form="doppelpunkt")
        ort = v24._folgezeilen(z, *t).replace("\n", ", ") if t else _ort_unter_ueberschrift(z)
        f["ausfuehrungsorte"] = [ort] if ort else []
    if f.get("aufteilung_in_lose") is None:
        lose = v24._wert(z, "Vergabe nach Losen", "Losweise Vergabe", gilt=lambda w: h.ja_nein(w) is not None)
        f["aufteilung_in_lose"] = h.ja_nein(lose) if lose else None
    if f.get("nebenangebote") is None:
        # VOB „j) Nebenangebote / nicht zugelassen“, UVgO „7. Nebenangebote sind / zugelassen“
        wert = _unter_ueberschrift(z, r"Nebenangebote(?: sind)?$", zeilen=1) or ""
        f["nebenangebote"] = False if wert.startswith("nicht zugelassen") else True if wert.startswith("zugelassen") else None
    if not f.get("ausfuehrungsbeginn"):
        f["ausfuehrungsbeginn"] = h.datum_de(v24._wert(z, "Beginn der Ausführungsfrist", "Beginn der Ausführung", gilt=_ist_datum))
    if not f.get("ausfuehrungsende"):
        f["ausfuehrungsende"] = h.datum_de(v24._wert(z, "Ende der Ausführungsfrist", "Fertigstellung der Leistungen bis",
                                                     "Fertigstellung oder Dauer der Leistungen", gilt=_ist_datum))
    if f["ausfuehrungsbeginn"] and f["ausfuehrungsende"] and f["ausfuehrungsende"] < f["ausfuehrungsbeginn"]:
        f["ausfuehrungsbeginn"] = f["ausfuehrungsende"] = None
    if not f.get("vergabeunterlagen_url"):
        # VOB „unter:“ / UVgO „unter (URL:)“ mit der Adresse in der Folgezeile; eForms „… gebührenfrei zur Verfügung“ /
        # „unter (URL): https://…“
        f["vergabeunterlagen_url"] = next((z[i + 1] for i in range(len(z) - 1)
                                           if z[i] in ("unter:", "unter (URL:)") and z[i + 1].startswith("http")), None) \
            or v24._wert(z, "unter (URL)", gilt=lambda w: w.startswith("http"))


# Befund 15.12.2026 (dab-kommunal 100841/100842, 100871, 100882, 104491/104492): „Beschaffer / Offizielle Bezeichnung:“ ist leer,
# die einzige weitere Bezeichnung vor dem Bieter ist die „Stelle für Rechtsbehelfs-/Nachprüfungsverfahren“ (Vergabekammer
# Rheinland) – ``vergabe24_whitelabel._auftraggeber`` behält sie dann (Regel vom 14.12.: Prüfstelle nur, wenn keine andere genannt
# ist). Der Beschaffer ist aber an E-Mail bzw. Internet-Adresse der Stelle zu erkennen („ausschreibungen@kempen.de“): dann gilt die
# Kommune der Stelle. Ihr Name steht im Text („Stadt Kempen“ in den „Zusätzlichen Informationen“) bzw., wo er fehlt, so wie die
# Quelle ihn in ihren übrigen Bekanntmachungen nennt (Bestand 15.12.2026: Stadt Kempen 8, Stadt Moers 14, Stadt Nettetal 14)
NAME_DER_STELLE = {"kempen.de": "Stadt Kempen", "moers.de": "Stadt Moers", "nettetal.de": "Stadt Nettetal"}
_KOMMUNE_IM_TEXT = re.compile(r"\b(?P<art>Stadt|Gemeinde|Samtgemeinde|Landkreis|Kreis)\s+(?P<ort>[A-ZÄÖÜ][\wäöüß\-]+)")


def _beschaffer_der_stelle(z: list[str], stelle: str | None) -> str | None:
    """Kommune der Stelle, wenn der Beschaffer-Block (bis „Verfahren“) ihre Domain in E-Mail bzw. Internet-Adresse nennt; sonst None."""
    if not stelle:
        return None
    i = next((i for i, x in enumerate(z) if x == "Beschaffer"), None)
    if i is None:
        return None
    block = []
    for x in z[i + 1:i + 30]:
        if x in ("Verfahren", "Bieter") or "Offizielle Bezeichnung: " in x:
            break
        block.append(x)
    if not any(re.search(rf"[@/.]{re.escape(stelle)}\b", x) for x in block if x.startswith(("E-Mail", "Internet-Adresse"))):
        return None
    stamm = stelle.split(".")[0].replace("ae", "ä").replace("oe", "ö").replace("ue", "ü")
    genannt = {f"{m.group('art')} {m.group('ort')}" for x in z for m in _KOMMUNE_IM_TEXT.finditer(x) if m.group("ort").lower() == stamm}
    if len(genannt) == 1:
        return genannt.pop()
    return NAME_DER_STELLE.get(stelle)


def bekanntmachung_aus_datei(rohdaten: bytes, abgerufen_am: datetime, veroeffentlicht_am: datetime | None = None, **_) -> Bekanntmachung:
    zeile, text, abruf = entbuendeln(rohdaten)
    payload = text.get("payload") if isinstance(text, dict) else None
    if not isinstance(payload, str) or "tender-" not in payload:
        raise ValueError(f"{KENNUNG}: {abruf.get('vn')} ohne Bekanntmachungstext (nicht freigeschaltet?)")
    vn, svar, listentitel, _datum, _ = zeilen_der_liste(zeile)[0]
    el = h.dokument(f"<div>{WASSERZEICHEN.sub('', payload)}</div>".encode("utf-8"))
    z = h.zeilen(el)
    text_ = "\n".join(z)
    f = v24.formularfelder(z, text_)
    _dab_felder(z, f)
    if ist_pruefstelle(f.get("auftraggeber_name")) and (name := _beschaffer_der_stelle(z, abruf.get("stelle"))):
        f["auftraggeber_name"], f["auftraggeber"] = name, None  # Anschrift und Kontakt waren die der Vergabekammer
        if "kontakt" in f:
            f["kontakt"] = None
    frist = f.pop("angebotsfrist")
    if abruf["liste"] != "current":
        f.pop("eroeffnungstermin")
    titel = v24._wert(z, "Titel") or listentitel
    referenz = v24._wert(z, "Interne Kennung") or vn
    voll = h.volltext(el)
    return h.bekanntmachung(
        rohdaten,
        quelle=KENNUNG,
        quell_id=vn,
        quell_url=kurzlink(vn),
        abgerufen_am=abgerufen_am,
        bekanntmachungsart=LISTEN[abruf["liste"]],
        titel=titel,
        referenznummer=referenz,
        angebotsfrist=frist if abruf["liste"] == "current" else None,
        veroeffentlicht_am=veroeffentlicht_am,
        volltext=voll,
        volltext_quelle="seite" if voll else None,
        **f,
    )


# ---------------------------------------------------------------- Adapter


class DabKommunalAdapter(h.ListenAdapter):
    """Stellen (einbettende Kommunalseiten) → drei ``wlp.php``-Listen mit dem Referer der Stelle → Freischaltung und
    Text nur für neue Vergabenummern."""

    kennung = KENNUNG
    datei_endung = "zip"
    liste_sortiert = False  # je Stelle und Liste eine Antwort mit allen Zeilen: jede Stelle wird gelesen
    abschnitte_einzeln = True  # eine gescheiterte Stelle hält die übrigen nicht auf
    stellen: dict[str, str] | None = None  # Tests: Ausschnitt

    def __init__(self, konfiguration, abrufer) -> None:
        super().__init__(konfiguration, abrufer)
        self.zeilen = 0
        self._listen: dict[tuple[str, str], list] = {}

    def _stellen(self) -> dict[str, str]:
        return self.stellen if self.stellen is not None else STELLEN

    def abschnitte(self) -> Iterable[str | None]:
        return list(self._stellen())

    def _liste(self, stelle: str, liste: str) -> list[tuple[str, str, str, str, bytes]]:
        if (stelle, liste) in self._listen:
            return self._listen[(stelle, liste)]
        antwort = self.abrufer.get(f"{DAB}/wlp.php?{liste}", headers={"Referer": self._stellen()[stelle]})
        h.antwort_pruefen(antwort, f"Stelle {stelle} Liste {liste}")
        if f"_{liste}".encode() not in antwort.content or b"wlp_" not in antwort.content:
            raise RuntimeError(f"Stelle {stelle} Liste {liste}: kein Baustein in der Antwort ({len(antwort.content)} Byte; Referer nicht mehr erkannt?)")
        zeilen = zeilen_der_liste(antwort.content)
        roh = len(ZEILEN_ROH.findall(antwort.content))
        if len(zeilen) != roh:
            raise RuntimeError(f"Stelle {stelle} Liste {liste}: {len(zeilen)} von {roh} Zeilen gelesen (umgebaut?)")
        self._listen[(stelle, liste)] = zeilen
        return zeilen

    def seiten(self, abschnitt: str | None, modus: Modus, seit: date | None) -> Iterator[list[h.Eintrag]]:
        for liste in LISTEN:
            zeilen = self._liste(abschnitt, liste)
            self.zeilen += len(zeilen)
            yield [h.Eintrag(schluessel=vn, daten={"stelle": abschnitt, "liste": liste, "svar": svar, "titel": titel,
                                                   "zeile": zeile.decode("iso-8859-1")})
                   for vn, svar, titel, _datum, zeile in zeilen]

    def _laden(self, stelle: str, liste: str, vn: str, svar: str, zeile: bytes) -> tuple[bytes, str]:
        url = freischalt_url(vn, svar)
        antwort = self.abrufer.get(url, headers={"Referer": self._stellen()[stelle]}, follow_redirects=False)
        m = WEITER.search(antwort.headers.get("location", ""))
        if antwort.status_code not in (301, 302, 303, 307) or not m:
            raise RuntimeError(f"{vn}: Freischaltung ohne Weiterleitung auf die Bekanntmachung (HTTP {antwort.status_code})")
        text = self.abrufer.get(text_url(m.group(1)), headers={"Referer": f"{DAB}/ausschreibung"})
        h.antwort_pruefen(text, f"Text {vn}")
        try:
            payload = json.loads(text.content).get("payload")
        except (ValueError, AttributeError):
            payload = None
        if not isinstance(payload, str) or "tender-" not in payload:
            raise RuntimeError(f"{vn}: kein Bekanntmachungstext (Freischaltung nicht angenommen?)")
        return buendel(zeile, text.content, {"stelle": stelle, "liste": liste, "vn": vn, "kennung": m.group(1)}), kurzlink(vn)

    def detail(self, eintrag: h.Eintrag) -> tuple[bytes, str, str]:
        d = eintrag.daten
        inhalt, url = self._laden(d["stelle"], d["liste"], eintrag.schluessel, d["svar"], d["zeile"].encode("iso-8859-1"))
        return inhalt, url, eintrag.schluessel

    def einzel_laden(self, quell_id: str, version: int | None = None) -> tuple[bytes, str]:
        """Golden-Set: die Vergabenummer in den Listen suchen (zuerst die Stelle mit demselben Präfix), dann laden."""
        praefix = "-".join(quell_id.split("-")[:2])
        reihenfolge = sorted(self._stellen(), key=lambda s: 0 if PRAEFIXE.get(praefix) == s else 1)
        for stelle in reihenfolge:
            for liste in LISTEN:
                for vn, svar, _titel, _datum, zeile in self._liste(stelle, liste):
                    if vn == quell_id:
                        return self._laden(stelle, liste, vn, svar, zeile)
        raise LookupError(f"{quell_id}: in keiner Liste der {len(reihenfolge)} Stellen")

    def gesamtzahl(self) -> tuple[int, str, int]:
        """Eindeutige Vergabenummern aller Stellen; eine gescheiterte Stelle wird wie im Lauf übersprungen und genannt."""
        schluessel: set[str] = set()
        fehler: list[str] = []
        stellen = list(self.abschnitte())
        for stelle in stellen:
            try:
                for seite in self.seiten(stelle, "full", None):
                    schluessel |= {e.schluessel for e in seite}
            except Exception as ausnahme:  # noqa: BLE001 - eine Stelle für sich (abschnitte_einzeln)
                fehler.append(f"{stelle}: {str(ausnahme)[:120]}")
        if fehler and len(fehler) == len(stellen):
            raise RuntimeError(f"keine Stelle lesbar: {fehler[0]}")
        text = f"Vergabenummern (laufend, vergeben, Vorinformation) bei {len(stellen) - len(fehler)} Stellen, {self.zeilen} Listenzeilen"
        return len(schluessel), text + (f"; Stellen mit Fehler: {'; '.join(fehler)}" if fehler else ""), 0

    @classmethod
    def parse(cls, rohdaten: bytes, abgerufen_am: datetime, quell_url: str, **kwargs) -> Bekanntmachung:
        return bekanntmachung_aus_datei(rohdaten, abgerufen_am, kwargs.get("veroeffentlicht_am"))


# Vergabenummern-Präfix → Stelle (nur für ``einzel_laden``: die Suche beginnt dort; Stand der Listen 22.11.2026, Kreis
# Viersen listet auch Brüggen, Grefrath, Niederkrüchten, Schwalmtal, Tönisvorst und Wegberg)
PRAEFIXE: dict[str, str] = {
    "K-BKSWIL": "bernkastel-wittlich.de", "K-CLP": "lkclp.de", "K-KOH": "kreis-oh.de", "K-LKS": "landkreis-stade.de",
    "K-VIERSEN": "kreis-viersen.de", "S-ALPEN": "alpen.de", "S-BARSSEL": "barssel.de", "S-BEDB": "bedburg.de",
    "S-BKS": "bernkastel-kues.de", "S-BRUE": "kreis-viersen.de", "S-BSB": "bad-segeberg.de", "S-BZW": "bad-zwischenahn.de",
    "S-CLP": "cloppenburg.de", "S-DIN4.4": "dinslaken.de", "S-DIN5.1": "dinslaken.de", "S-DIN5.4": "dinslaken.de",
    "S-EMMER": "emmerich.de", "S-FRIES": "friesoythe.de", "S-GARR": "garrel.de", "S-GEES": "geesthacht.de",
    "S-GEV": "gevelsberg.de", "S-GOCH": "goch.de", "S-GREF": "kreis-viersen.de", "S-GROSSEF": "grossefehn.de",
    "S-HAM": "hamminkeln.de", "S-HAMELN": "hameln.de", "S-HERTEN": "herten.de", "S-HESEL": "rathaus.hesel.de",
    "S-HSS": "stadt-stade.info", "S-KALKAR": "kalkar.de", "S-KEMPEN": "kempen.de", "S-KLGEIDER": "amt-eider.de",
    "S-LOENI": "loeningen.de", "S-MMLD": "moormerland.de", "S-MOERS": "moers.de", "S-NETTE": "nettetal.de",
    "S-NIED": "kreis-viersen.de", "S-NKV": "neukirchen-vluyn.de", "S-OSTRHA": "ostrhauderfehn.de", "S-RHEINB": "rheinberg.de",
    "S-RHF": "rhauderfehn.de", "S-RUETHEN": "ruethen.de", "S-SATER": "saterland.de", "S-SCHW": "kreis-viersen.de",
    "S-SWIST": "swisttal.de", "S-TOENI": "kreis-viersen.de", "S-VECHTA": "vechta.de", "S-VIERSEN": "viersen.de",
    "S-WEENER": "weener.de", "S-WEGB": "kreis-viersen.de", "S-WST": "westerstede.de", "X-BBS": "bbs-mannheim.de",
    "X-DBX2": "xanten.de", "X-HWKB": "hwk-bls.de", "X-SCHW": "kreis-viersen.de", "X-VGWIL": "vg-wittlich-land.de",
}
