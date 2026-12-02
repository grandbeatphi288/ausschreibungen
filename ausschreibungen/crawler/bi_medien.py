"""Adapter B_I MEDIEN (bi-medien.de, Kennung ``bi-medien``), Welle 43 (1.12.2026).

Befund 1.12.2026 (Hinweis des Nutzers: Kastenwagen der Kommunalen Dienste Oldenburg in Holstein): bi-medien.de ist eine
Gatsby-Website; jede Seite liefert ihre Daten als ``/page-data/<Pfad>/page-data.json``, ohne Konto. robots.txt sperrt nur
``/upload``. Der Buchstabe der Kennung („B_I code“) nennt die Herkunft:

* **D…** eigene Vergabeplattform (B_I eVergabe): Bekanntmachungstext frei (``paywall_preview_type`` „free“). Nur diese.
* **A…** von anderen Plattformen gesammelt, **B…** private Bauvorhaben: Bezahlschranke. Der verdeckte Text steht teils in den
  Seitendaten; er wird nicht gelesen (``notiz_bereinigen`` verwirft jeden Text, der nicht ausdrücklich frei ist).

**Finden:** Eine vollständige Liste gibt es nicht. Die Länderseiten (je 150) und die 977 Ortsseiten nennen aktuelle Einträge
(1.12.: 115 mit D, davon 80 % in Schleswig-Holstein und Niedersachsen). Jede Nacht die Länder und die Orte in ``TAEGLICH``,
die übrigen Orte verteilt über sieben Nächte. Dazu die Kennungen, die andere Quellen nennen: ``service-bund``
(Einspeisequelle bi-medien-prod, aus dem Status) und die Datei ``bi-medien-codes.txt``, die die Übergabe nach dem Import aus der
Datenbank schreibt (``model/bi_codes.py``: Links des DÖE, Texte kommunaler Seiten).

**Stände:** Dieselbe Seite wechselt von Bekanntmachung zu „Vergebener Auftrag“ oder „Aufhebung“ (``NoticeTypeName`` der Liste).
Quell-ID ist die Kennung, bei den Ergebnissen mit Präfix (``vergeben-``, ``aufgehoben-``, ``vorinformation-``); so wird der
Zuschlag neben der Ausschreibung geladen. Abgelaufene Seiten verschwinden (HTTP 404) oder zeigen nur noch den Titel: entfallen.

Rohdatei: JSON mit ``zeile`` (Listeneintrag oder null) und ``notice`` (Seitendaten).
"""

from __future__ import annotations

import html
import json
import re
from collections.abc import Callable, Iterable, Iterator
from datetime import date, datetime, timezone

import lxml.html

from ausschreibungen.crawler import html_hilfen as h
from ausschreibungen.crawler.basis import Modus
from ausschreibungen.crawler.begleit import NichtMehrVorhanden
from ausschreibungen.crawler.service_bund import LAENDER
from ausschreibungen.model.schema import Adresse, Bekanntmachung

KENNUNG = "bi-medien"
BASIS = "https://bi-medien.de"
SITEMAP = f"{BASIS}/sitemap/sitemap-0.xml"
PFAD = "/ausschreibungsdienste/ausschreibungen"
CODE = re.compile(r"^D4\d{8}$")
CODE_DATEI = "bi-medien-codes.txt"
REGION = re.compile(rf"<loc>{re.escape(BASIS + PFAD)}/region/([a-z-]+)(?:/([a-z0-9-]+))?</loc>")
TAEGLICH = frozenset({"schleswig-holstein", "niedersachsen", "mecklenburg-vorpommern", "hamburg", "bremen", "berlin"})
NAECHTE = 7
# Listen-Art → (Präfix der Quell-ID, Bekanntmachungsart)
ARTEN = {
    "Bekanntmachung": ("", "auftragsbekanntmachung"),
    "Vergebener Auftrag": ("vergeben-", "vergabebekanntmachung"),
    "Aufhebung": ("aufgehoben-", "vergabebekanntmachung"),
    "Vorinformation": ("vorinformation-", "vorinformation"),
}
LEISTUNG = {"Bauleistung": "bauleistung", "Lieferleistung": "lieferung", "Dienstleistung": "dienstleistung"}
VERDECKT = ("Text freischalten", "ausschreibungsdatenbank-testen")
VERGEBEN = re.compile(r"^\s*Bekanntmachung vergebener Aufträge|Information nach § 20 Absatz 3 VOB/A|Formulartyp: Ergebnis|\b6 Ergebnisse\b")
AUFGEHOBEN = re.compile(r"^\s*Die Ausschreibung (?:der Stelle|mit dem Titel).{0,900}?\b(?:wurde|ist)\b.{0,200}?\baufgehoben\b", re.S)
VERGABENUMMER = re.compile(r"\bVergabe(?:nummer|-Nr\.?):?\s+([^\n,]{1,80}?)\s*(?:[.,]?\s*$|,)", re.M)
INTERN = re.compile(r"^Interne Kennung:\s*(.{1,100}?)\s*$", re.M)
VERFAHREN = re.compile(r"Kennung des Verfahrens:\s*([0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12})")
ANSCHRIFT = re.compile(r",\s*([^,\n]*\d[^,\n]*),\s*(\d{5})\s+([^,\n]+?)(?:,|\.\s|\n)")
ORG = re.compile(r"^8\.1\s+ORG-\d{4}\b(.*?)(?=^8\.1\s+ORG-\d{4}|\Z)", re.S | re.M)
NUTS = re.compile(r"NUTS-3-Code:[^\n(]*\((DE[0-9A-Z]{1,3})\)")


def seiten_url(code: str) -> str:
    return f"{BASIS}{PFAD}/{code}"


def daten_url(pfad: str) -> str:
    return f"{BASIS}/page-data{PFAD}{pfad}/page-data.json"


def eintraege_der_liste(rohdaten: bytes) -> list[dict]:
    """Alle Einträge mit D-Kennung einer Länder- oder Ortsseite."""
    daten = json.loads(rohdaten)["result"]["data"]
    aus: dict[str, dict] = {}

    def suchen(x) -> None:
        if isinstance(x, dict):
            code = x.get("RefIDStringBI")
            if isinstance(code, str) and CODE.match(code):
                aus.setdefault(code, x)
            for wert in x.values():
                suchen(wert)
        elif isinstance(x, list):
            for wert in x:
                suchen(wert)

    # Länderseiten „landingpageData“, Ortsseiten „cityLandingpageData“
    if not isinstance(daten.get("landingpageData") or daten.get("cityLandingpageData"), dict):
        raise RuntimeError("Länder-/Ortsseite ohne landingpageData (umgebaut?)")
    suchen(daten)
    return list(aus.values())


def notiz_bereinigen(notiz: dict) -> dict:
    """Nur frei gezeigter Text bleibt: alles andere liegt hinter der Bezahlschranke und wird nicht gelesen."""
    text = notiz.get("content_html_preview") or ""
    if notiz.get("paywall_preview_type") != "free" or any(v in text for v in VERDECKT):
        return {**notiz, "content_html_preview": None, "ScopeOfServices": None}
    return notiz


def text_der_notiz(notiz: dict) -> str | None:
    roh = notiz.get("content_html_preview")
    if not roh or not roh.strip():
        return None
    from ausschreibungen.importer.text import text_aus_html

    # <mark> ist die Hervorhebung des Suchportals und trennt keine Wörter
    return text_aus_html(re.sub(r"</?mark[^>]*>", "", roh)) or None


def _einfach(wert: str | None) -> str | None:
    if not wert:
        return None
    teile = [h.norm(html.unescape(re.sub(r"<[^>]+>", "", z))) for z in re.split(r"(?i)<br\s*/?>|</p>", wert)]
    return "\n".join(z for z in teile if z) or None


def art_der_notiz(zeile: dict | None, text: str | None) -> tuple[str, str]:
    """(Präfix, Bekanntmachungsart): die Liste nennt sie; ohne Listeneintrag (Kennung aus anderer Quelle) der Text."""
    if zeile is not None and zeile.get("NoticeTypeName") in ARTEN:
        return ARTEN[zeile["NoticeTypeName"]]
    if text and AUFGEHOBEN.search(text[:1500]):
        return ARTEN["Aufhebung"]
    if text and VERGEBEN.search(text):
        return ARTEN["Vergebener Auftrag"]
    return ARTEN["Bekanntmachung"]


def _zeitpunkt(wert) -> datetime | None:
    return datetime.fromtimestamp(wert, tz=timezone.utc).astimezone(h.BERLIN) if isinstance(wert, (int, float)) and wert > 0 else None


def _anschrift(text: str | None) -> Adresse | None:
    if not text:
        return None
    if bloecke := ORG.findall(text):
        # ORG-0001 ist nicht immer der Beschaffer: der Block mit dieser Rolle
        for block in bloecke:
            if not re.search(r"^Beschaffer$", block, re.M):
                continue
            werte = {k: h.norm(v) for k, v in re.findall(r"^(Postanschrift|Ort|Postleitzahl):\s*(.+)$", block, re.M)}
            if re.fullmatch(r"\d{5}", werte.get("Postleitzahl") or "") and werte.get("Ort"):
                return Adresse(strasse=werte.get("Postanschrift"), plz=werte["Postleitzahl"], ort=werte["Ort"], land="DE")
        return None
    if "eForms" in text or re.search(r"^1(?:\.1)? Beschaffer", text, re.M):
        return None
    # nationale Formulare: erster Abschnitt „Name, Straße 1, 12345 Ort, Telefon: …“
    if m := ANSCHRIFT.search(text[:700]):
        return Adresse(strasse=m.group(1).strip(), plz=m.group(2), ort=m.group(3).strip(), land="DE")
    return None


def bekanntmachung_aus_datei(rohdaten: bytes, abgerufen_am: datetime, veroeffentlicht_am: datetime | None = None, **_) -> Bekanntmachung:
    daten = json.loads(rohdaten)
    zeile, notiz = daten.get("zeile"), notiz_bereinigen(daten["notice"])
    code = notiz.get("RefIDStringBI") or ""
    if not CODE.match(code) or not notiz.get("bi_platform"):
        raise ValueError(f"{KENNUNG}: {code or 'ohne Kennung'} ist keine Bekanntmachung der B_I eVergabe")
    text = text_der_notiz(notiz)
    praefix, art = art_der_notiz(zeile, text)
    verfahren = notiz.get("TenderTypeName")
    weite = notiz.get("ZoneOfRequestName")
    eu = True if weite == "Europaweit" else False if weite == "National" else None
    kopf = (text or "")[:6000]
    # die Verfahrensart nennt die Ordnung („Öffentliche Ausschreibung nach VOB/A“), eForms die Rechtsgrundlage („vob-a-eu -“)
    m = re.search(r"\bnach (VOB/A|UVgO|VOL/A)|^\s*(vob-a-eu|vgv|sektvo|konzvgv|vsvgv)\b", kopf, re.M | re.I)
    ordnung = {"vob-a-eu": "VOB/A-EU", "vgv": "VgV", "sektvo": "SektVO", "konzvgv": "KonzVgV", "vsvgv": "VSVgV",
               "vob/a": "VOB/A", "uvgo": "UVgO", "vol/a": "VOL/A"}[(m.group(1) or m.group(2)).lower()] if m else None
    if eu and ordnung == "VOB/A":
        ordnung = "VOB/A-EU"
    teile = notiz.get("Parts") or []
    ausschreibung = art == "auftragsbekanntmachung"
    abgabe = [t["SubmissionDate"] for t in teile if t.get("SubmissionDate")]
    teilnahme = [t["ApplicationUntil"] for t in teile if t.get("ApplicationUntil")]
    if not abgabe and not teilnahme and notiz.get("ActBefore"):
        abgabe = [notiz["ActBefore"]]
    orte, land = [], None
    for o in notiz.get("places_of_delivery_struct") or []:
        ort = h.norm(" ".join(x for x in (o.get("PostalCode"), o.get("City")) if x))
        if ort and ort not in orte:
            orte.append(ort)
        land = land or LAENDER.get(o.get("State") or "")
    nummer = next((n for m in (VERGABENUMMER.search(kopf), INTERN.search(kopf)) if m and (n := h.norm(m.group(1).rstrip(". ")))
                   and not CODE.match(n) and n.strip("0- ")), None)
    aufgehoben = None
    if praefix == "aufgehoben-":
        aufgehoben = "teilweise" if text and re.search(r"\bhinsichtlich\s+(?:der\s+)?Los", text[:1500]) else "ganz"
    beschreibung = _einfach(notiz.get("ScopeOfServices"))
    if beschreibung is None and text and (b := re.search(r"^Beschreibung:\s*(.+)$", text, re.M)):
        beschreibung = b.group(1).strip()
    vk = VERFAHREN.search(text or "")
    return h.bekanntmachung(
        rohdaten,
        quelle=KENNUNG,
        quell_id=f"{praefix}{code}",
        quell_url=seiten_url(code),
        abgerufen_am=abgerufen_am,
        bekanntmachungsart=art,
        titel=h.norm(html.unescape(notiz.get("TitelOnline") or "")),
        auftraggeber_name=h.norm(html.unescape(notiz.get("buyer_string") or "")),
        auftraggeber=_anschrift(text),
        eu=eu,
        aufhebung=aufgehoben,
        referenznummer=nummer,
        verfahrenskennung=vk.group(1) if vk else None,
        vergabeordnung=ordnung,
        verfahrensart=verfahren,
        verfahrensart_eforms=h.verfahrensart_eforms(verfahren),
        auftragsart=LEISTUNG.get(notiz.get("ServiceTypeName") or "", "unbekannt"),
        ausfuehrungsorte=orte,
        bundesland=land if not any(re.match(r"\d{5}\b", o) for o in orte) else None,  # sonst aus der PLZ (Osdorf 22549 steht unter SH)
        nuts_codes=list(dict.fromkeys(NUTS.findall((text or "").split("8 Organisationen")[0]))),
        cpv_codes=h.cpv_codes(*re.findall(r"^(?:Hauptk|Zusätzlicher K)lassifizierungscode \(cpv\):.*$", text or "", re.M)),
        langbeschreibung=beschreibung,
        vergabeunterlagen_url=seiten_url(code),
        angebotsfrist=_zeitpunkt(min(abgabe)) if ausschreibung and abgabe else None,
        teilnahmefrist=_zeitpunkt(min(teilnahme)) if ausschreibung and teilnahme else None,
        veroeffentlicht_am=veroeffentlicht_am,
        volltext=text,
        volltext_quelle="seite" if text else None,
    )


class BiMedienAdapter(h.ListenAdapter):
    kennung = KENNUNG
    datei_endung = "json"
    liste_sortiert = False
    abschnitte_einzeln = True  # eine gescheiterte Ortsseite hält die übrigen nicht auf
    heute: Callable[[], date] = staticmethod(h.heute_berlin)  # Tests

    def __init__(self, konfiguration, abrufer) -> None:
        super().__init__(konfiguration, abrufer)
        self._status = None
        self._gesehen: set[str] = set()  # Kennungen dieses Laufs (Listen)

    def list(self, status, modus: Modus, seit: date | None = None):
        self._status = status
        self._gesehen = set()
        yield from super().list(status, modus, seit)

    def abschnitte(self) -> Iterable[str | None]:
        antwort = self.abrufer.get(SITEMAP)
        h.antwort_pruefen(antwort, "Sitemap")
        regionen = REGION.findall(antwort.content.decode("utf-8"))
        laender = [f"/region/{land}" for land, ort in regionen if not ort]
        if len(laender) != 16:
            raise RuntimeError(f"Sitemap: {len(laender)} statt 16 Länderseiten (umgebaut?)")
        taeglich = [f"/region/{land}/{ort}" for land, ort in regionen if ort and land in TAEGLICH]
        uebrige = sorted(f"/region/{land}/{ort}" for land, ort in regionen if ort and land not in TAEGLICH)
        # die Kennungen vor den Orten der übrigen Länder: bei knapper Zeit fällt nur die Wochenrunde aus
        return [*laender, *taeglich, "kennungen", *uebrige[self.heute().toordinal() % NAECHTE::NAECHTE]]

    def seiten(self, abschnitt: str | None, modus: Modus, seit: date | None) -> Iterator[list[h.Eintrag]]:
        entfallen = self._status.schluessel_mit_status(KENNUNG, "entfallen") if self._status is not None else set()
        if abschnitt == "kennungen":
            yield [h.Eintrag(schluessel=c, daten={"zeile": None}) for c in self._kennungen() if c not in entfallen]
            return
        antwort = self.abrufer.get(daten_url(abschnitt))
        h.antwort_pruefen(antwort, f"Liste {abschnitt}")
        seite = []
        for x in eintraege_der_liste(antwort.content):
            code = x["RefIDStringBI"]
            self._gesehen.add(code)
            schluessel = art_der_notiz(x, None)[0] + code
            if schluessel not in entfallen:
                seite.append(h.Eintrag(schluessel=schluessel, daten={"zeile": x, "titel": x.get("TitelOnline")}))
        yield seite

    def _kennungen(self) -> list[str]:
        """Kennungen aus anderen Quellen, die keine Liste nennt und die noch in keinem Stand geladen sind."""
        if self._status is None:
            return []
        codes = {q.rsplit("/", 1)[-1] for q in self._status.quell_ids(("service-bund",)) if q.startswith("bi-medien")}
        datei = self._status.pfad.parent / CODE_DATEI
        if datei.is_file():
            codes |= set(datei.read_text(encoding="utf-8").split())
        bekannt = self._gesehen | {q.rsplit("-", 1)[-1] for q in self._status.quell_ids((KENNUNG,))}
        return sorted(c for c in codes if CODE.match(c) and c not in bekannt)

    def _laden(self, code: str, zeile: dict | None) -> tuple[bytes, str, str]:
        antwort = self.abrufer.get(daten_url(f"/{code}"))
        if antwort.status_code == 404:
            raise NichtMehrVorhanden(f"{code}: HTTP 404")
        h.antwort_pruefen(antwort, f"Detail {code}")
        notiz = json.loads(antwort.content)["result"]["data"]["Notice"]
        if not notiz or not notiz.get("bi_platform"):
            raise NichtMehrVorhanden(f"{code}: keine Bekanntmachung der B_I eVergabe")
        notiz = notiz_bereinigen(notiz)
        if not notiz.get("buyer_string"):
            raise NichtMehrVorhanden(f"{code}: abgelaufen, nur noch der Titel")
        praefix, _ = art_der_notiz(zeile, text_der_notiz(notiz))
        inhalt = json.dumps({"zeile": zeile, "notice": notiz}, ensure_ascii=False, sort_keys=True).encode("utf-8")
        return inhalt, seiten_url(code), f"{praefix}{code}"

    def detail(self, eintrag: h.Eintrag) -> tuple[bytes, str, str]:
        return self._laden(eintrag.schluessel.rsplit("-", 1)[-1], eintrag.daten.get("zeile"))

    def einzel_laden(self, quell_id: str, version: int | None = None) -> tuple[bytes, str]:
        """Golden-Set: die Art aus der Quell-ID, wie die Liste sie nennt."""
        praefix, _, code = quell_id.rpartition("-")
        name = next(n for n, (p, _) in ARTEN.items() if p == (f"{praefix}-" if praefix else ""))
        inhalt, url, _ = self._laden(code, {"NoticeTypeName": name})
        return inhalt, url

    @staticmethod
    def parse(rohdaten: bytes, abgerufen_am: datetime, quell_url: str, **kwargs) -> Bekanntmachung:
        return bekanntmachung_aus_datei(rohdaten, abgerufen_am, kwargs.get("veroeffentlicht_am"))
