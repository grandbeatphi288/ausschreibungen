"""Adapter xvergabe.de (AI Vergabeportal der Administration Intelligence AG, Kennung ``xvergabe``), Welle 9 (14.11.2026).

Befund 14.11.2026: Bundesweites Bieterportal der AI AG mit Verfahren mehrerer Vergabestellen (u. a. Fraport, LMBV,
BKK mkk, Bezirk Oberfranken, Landkreis Haßberge, promedtheus): Die Seite ``/notices`` lädt ihre Treffer per JS aus dem
Fragment ``/notices-search?page=<n>`` (serverseitig, 20 je Seite, neueste zuerst, „1-20 von 159 Ergebnissen“); jeder
Treffer verlinkt ``/awardProcedure/<Verfahren>#<Bekanntmachung>``.
Die Verfahrensseite lädt ihren Inhalt per ``GET /award-procedure-fragment?procedureId=<Verfahren>`` nach; das Fragment
enthält Kopfdaten (Titel, Abgabefrist, Vergabeart, Vergabestelle, Vergabenummer) und alle Bekanntmachungen des
Verfahrens als ``li.notice`` mit ``div#notice-<Bekanntmachung>``, jeweils in der eForms-Darstellung (Abschnitte
``div.publication-detail-header``, Zeilen ``div.publication-detail-proplabel`` mit Beschriftung und Wert) wie bei NetServer.

Quell-ID ist ``<Verfahren>/<Bekanntmachung>`` (Dateiname ``<Verfahren>_<Bekanntmachung>.html``), weil das Fragment die
Verfahrens-ID nicht immer nennt (Vorinformationen); Rohdatei ist das Fragment des Verfahrens, der Parser wählt die
Bekanntmachung über die Quell-ID. Kernfelder kommen aus den Kopfdaten (einheitlich für eForms, nationale und englische
Formulare), die Bekanntmachung ergänzt Anschrift, Kontakt, CPV und Vergabeordnung.

Familie (Welle 10, 16.11.2026): Dasselbe Produkt betreibt der Staatsanzeiger Baden-Württemberg unter
``https://evoportal.vergabe.staatsanzeiger.de/ui`` (Kennung ``staatsanzeiger-evoportal``, Pfade mit Präfix ``/ui``).
Basisadresse und Kennung sind deshalb Klassenattribute; der Parser bekommt beide als Parameter.

Behoben 16.11.2026: Die Listenseiten zählen ab 0 (``page=0`` = „1-20 von n“, ``page=1`` = „21-40“). Bis dahin begann
der Adapter bei ``page=1`` und übersprang die 20 neuesten Bekanntmachungen, bis sie auf die zweite Seite rutschten.
"""

from __future__ import annotations

import re
from collections.abc import Iterator
from datetime import date, datetime

from ausschreibungen.crawler import html_hilfen as h
from ausschreibungen.crawler.basis import Modus
from ausschreibungen.crawler.vergabe_landbw import RICHTLINIEN, _schluessel_werte
from ausschreibungen.model.schema import Bekanntmachung

KENNUNG = "xvergabe"
BASIS_URL = "https://xvergabe.de"
LISTE = f"{BASIS_URL}/notices-search?page={{seite}}"  # Fragment, das /notices per JS nachlädt
FRAGMENT = f"{BASIS_URL}/award-procedure-fragment?procedureId={{verfahren}}"
LINK = re.compile(r"/awardProcedure/([0-9a-f-]{36})#([0-9a-f-]{36})")
ANZAHL = re.compile(r"\d+\s*-\s*\d+\s+von\s+(\d+)\s+Ergebnissen")
SEITE = 20
MAX_SEITEN = 200
ARTEN = (("vergebener auftrag", "vergabebekanntmachung"), ("vorinformation", "vorinformation"), ("berichtigung", "berichtigung"),
         ("änderung", "berichtigung"), ("bekanntmachung", "auftragsbekanntmachung"))
BESCHAFFER = ("Beschaffer", "Öffentlicher Auftraggeber", "Sektorenauftraggeber", "Vertragspartei und Dienstleister")


def verfahrens_url(verfahren: str, bekanntmachung: str, basis: str = BASIS_URL) -> str:
    return f"{basis}/awardProcedure/{verfahren}#{bekanntmachung}"


def quell_id(verfahren: str, bekanntmachung: str) -> str:
    """Quell-ID ``<Verfahren>/<Bekanntmachung>`` (Dateiname ``<Verfahren>_<Bekanntmachung>.html``): Das Fragment
    nennt die Verfahrens-ID nicht immer (Vorinformationen ohne Teilnahmeformular), der Abruf braucht sie."""
    return f"{verfahren}/{bekanntmachung}"


def zerlegen(kennung: str | None) -> tuple[str, str] | None:
    m = re.fullmatch(r"([0-9a-f-]{36})[/_]([0-9a-f-]{36})", kennung or "")
    return (m.group(1), m.group(2)) if m else None


def trefferliste(rohdaten: bytes) -> list[h.Eintrag]:
    doc = h.dokument(rohdaten)
    eintraege: dict[str, h.Eintrag] = {}
    for a in doc.xpath("//a[contains(@href,'/awardProcedure/')]"):  # xvergabe ohne, Staatsanzeiger mit Präfix /ui
        m = LINK.search(a.get("href") or "")
        if not m or quell_id(m.group(1), m.group(2)) in eintraege:
            continue
        zeilen = h.zeilen(a)
        art = zeilen[0] if zeilen else None
        titel = zeilen[1] if len(zeilen) > 1 else None
        # „Veröffentlicht“ steht als ISO-Zeit in UTC (span.date), formatiert wird erst im Browser
        iso = h.text(h.erstes(a, ".//div[contains(@class,'notice-data-line')][contains(normalize-space(),'Veröffentlicht')]//span[contains(@class,'date')]"))
        veroeffentlicht = h.iso_zeitpunkt(iso)
        eintraege[quell_id(m.group(1), m.group(2))] = h.Eintrag(
            schluessel=quell_id(m.group(1), m.group(2)),
            veroeffentlicht_am=veroeffentlicht.astimezone(h.BERLIN) if veroeffentlicht else None,
            daten={"verfahren": m.group(1), "titel": titel, "art": art},
        )
    return list(eintraege.values())


def gesamt_aus_liste(rohdaten: bytes) -> int | None:
    m = ANZAHL.search(h.text(h.dokument(rohdaten)) or "")
    return int(m.group(1)) if m else None


class XvergabeAdapter(h.ListenAdapter):
    """AI Vergabeportal; je Instanz ``kennung`` und ``basis`` (mit Pfadpräfix, z. B. ``…/ui``)."""

    kennung = KENNUNG
    basis = BASIS_URL

    @classmethod
    def liste_url(cls, seite: int) -> str:
        return f"{cls.basis}/notices-search?page={seite}"

    @classmethod
    def fragment_url(cls, verfahren: str) -> str:
        return f"{cls.basis}/award-procedure-fragment?procedureId={verfahren}"

    def _seite(self, nummer: int) -> bytes:
        antwort = self.abrufer.get(self.liste_url(nummer))
        h.antwort_pruefen(antwort, f"Liste Seite {nummer}")
        return antwort.content

    def seiten(self, abschnitt: str | None, modus: Modus, seit: date | None) -> Iterator[list[h.Eintrag]]:
        for nummer in range(MAX_SEITEN):  # erste Seite ist page=0
            eintraege = trefferliste(self._seite(nummer))
            yield eintraege
            if len(eintraege) < SEITE:
                return

    def _fragment(self, verfahren: str, bekanntmachung: str) -> bytes:
        antwort = self.abrufer.get(self.fragment_url(verfahren))
        h.antwort_pruefen(antwort, f"Verfahren {verfahren}")
        if f'id="notice-{bekanntmachung}"'.encode() not in antwort.content:
            raise RuntimeError(f"Verfahren {verfahren}: Bekanntmachung {bekanntmachung} nicht im Fragment")
        return antwort.content

    def detail(self, eintrag: h.Eintrag) -> tuple[bytes, str, str]:
        verfahren, bekanntmachung = zerlegen(eintrag.quell_id)
        return self._fragment(verfahren, bekanntmachung), verfahrens_url(verfahren, bekanntmachung, self.basis), eintrag.quell_id

    def einzel_laden(self, kennung: str, version: int | None = None) -> tuple[bytes, str]:
        teile = zerlegen(kennung)
        if teile is None:
            raise LookupError(f"{kennung}: keine Quell-ID <Verfahren>/<Bekanntmachung>")
        try:
            return self._fragment(*teile), verfahrens_url(*teile, self.basis)
        except RuntimeError as fehler:
            raise LookupError(str(fehler)) from None

    def einzel_url(self, kennung: str, version: int | None = None) -> str:
        teile = zerlegen(kennung)
        return verfahrens_url(*teile, self.basis) if teile else f"{self.basis}/notices"

    def gesamtzahl(self) -> tuple[int, str, int]:
        zahl = gesamt_aus_liste(self._seite(0))
        if zahl is None:
            raise RuntimeError("Trefferzahl nicht gefunden")
        return zahl, "Bekanntmachungen laut Liste („1-20 von n Ergebnissen“)", 0

    @classmethod
    def parse(cls, rohdaten: bytes, abgerufen_am: datetime, quell_url: str, **kwargs) -> Bekanntmachung:
        m = LINK.search(quell_url or "")
        return bekanntmachung_aus_html(rohdaten, abgerufen_am, quell_id(m.group(1), m.group(2)) if m else None, kwargs.get("veroeffentlicht_am"),
                                       quelle=cls.kennung, basis=cls.basis)


# Welle 10 (16.11.2026): AI Vergabeportal des Staatsanzeigers Baden-Württemberg
EVOPORTAL_KENNUNG = "staatsanzeiger-evoportal"
EVOPORTAL_BASIS = "https://evoportal.vergabe.staatsanzeiger.de/ui"


class StaatsanzeigerEvoportalAdapter(XvergabeAdapter):
    kennung = EVOPORTAL_KENNUNG
    basis = EVOPORTAL_BASIS


def _zeilen(detail) -> list[tuple[str, str | None, object]]:
    """(Abschnitt, Beschriftung oder None, Wertzelle) in Dokumentreihenfolge, auch verschachtelt (eForms, nationale
    Formulare)."""
    ergebnis = []
    kopf = ""
    for kind in detail.xpath(".//div[contains(@class,'publication-detail-header') or contains(@class,'publication-detail-proplabel')]"):
        klasse = kind.get("class") or ""
        if "publication-detail-header" in klasse:
            kopf = h.text(kind) or ""
        elif "publication-detail-proplabel" in klasse:
            teile = kind.xpath("./div")
            if len(teile) >= 2:
                ergebnis.append((kopf, h.norm((teile[0].text_content() or "").replace("\xa0", " ")), teile[1]))
    return ergebnis


def _kopfdaten(doc) -> dict[str, str]:
    werte = {}
    for zeile in doc.xpath("//div[contains(@class,'award-info-right-data-row')]"):
        teile = zeile.xpath("./div")
        if len(teile) >= 2:
            werte[(h.text(teile[0]) or "").rstrip(":")] = teile[1]
    return werte


def bekanntmachung_aus_html(rohdaten: bytes, abgerufen_am: datetime, kennung: str | None, veroeffentlicht_am: datetime | None = None,
                            *, quelle: str = KENNUNG, basis: str = BASIS_URL) -> Bekanntmachung:
    teile = zerlegen(kennung)
    if teile is None:
        raise ValueError(f"{quelle}: Quell-ID <Verfahren>/<Bekanntmachung> fehlt (steht in URL bzw. Dateiname): {kennung!r}")
    verfahren, bekanntmachung = teile
    doc = h.dokument(rohdaten)
    bereich = h.erstes(doc, f"//div[@id='notice-{bekanntmachung}']")
    if bereich is None:
        raise ValueError(f"{quelle}: Bekanntmachung {bekanntmachung} nicht im Verfahren")
    notiz = bereich.getparent()
    art_text = (h.text(h.erstes(notiz, ".//h3")) or "").lower()
    art = next((wert for muster, wert in ARTEN if muster in art_text), "auftragsbekanntmachung")
    # Kopf der Bekanntmachung: xvergabe ``a.notice-head``, Staatsanzeiger ``a[data-toggle=collapse]`` („veröffentlicht am …“)
    kopfzeile = h.erstes(notiz, ".//a[contains(@class,'notice-head')]")
    if kopfzeile is None:
        kopfzeile = h.erstes(notiz, f".//a[@href='#notice-{bekanntmachung}']")
    datum = re.search(r"(\d{2}\.\d{2}\.\d{4}),?\s*(\d{1,2}:\d{2})?", h.text(kopfzeile) or "")
    # je Abschnitt ein eigenes div.publication-detail: die ganze Bekanntmachung ist der Bereich
    detail = bereich if h.erstes(bereich, ".//div[contains(@class,'publication-detail')]") is not None else None
    zeilen = _zeilen(detail) if detail is not None else []
    eintraege: dict[str, object] = {}
    for kopf, name, zelle in zeilen:
        if name:
            eintraege.setdefault(name, zelle)
    kopfdaten = {k: (None if (h.text(v) or "").strip() in ("", "—", "-") else v) for k, v in _kopfdaten(doc).items()}
    beschaffer = next((eintraege[n] for n in BESCHAFFER if n in eintraege), None)
    kw = _schluessel_werte(beschaffer) if beschaffer is not None else {}
    beschreibung = _schluessel_werte(eintraege["Beschreibung"]) if "Beschreibung" in eintraege else {}
    ort = re.match(r"^(\d{5})\s+(.+)$", kw.get("Postleitzahl / Ort", ""))
    anschrift = None
    if ort:
        anschrift = h.Adresse(strasse=kw.get("Postanschrift"), plz=ort.group(1), ort=ort.group(2), land="DE")
    elif "Name und Anschrift:" in eintraege or "Name und Anschrift" in eintraege:
        # nationales Formular („a) Öffentlicher Auftraggeber“): Name, Straße, PLZ Ort
        anschrift = h.adresse_aus_zeilen(h.zeilen(eintraege.get("Name und Anschrift:", eintraege.get("Name und Anschrift")))[1:])
    elif re.fullmatch(r"\d{5}", h.text(eintraege.get("Postleitzahl")) or "") and h.text(eintraege.get("Ort")):
        # eForms in Einzelzeilen: LMBV „Straße“/„Nummer“, Staatsanzeiger „Postanschrift“ (erste Organisation = Käufer)
        strasse = " ".join(x for x in (h.text(eintraege.get("Straße")), h.text(eintraege.get("Nummer"))) if x) or h.text(eintraege.get("Postanschrift"))
        anschrift = h.Adresse(strasse=strasse, plz=h.text(eintraege["Postleitzahl"]), ort=h.text(eintraege["Ort"]), land="DE")
    frist_kopf = h.iso_zeitpunkt((h.text(kopfdaten.get("Abgabefrist")) or "").split()[0] if kopfdaten.get("Abgabefrist") is not None else None)
    # Staatsanzeiger: „Rechtsgrundlage“ ist Abschnittskopf, die Zeilen heißen „Rechtsgrundlage des Verfahrens“ und
    # „Rechtsgrundlage des Verfahrens (ELI – CELEX)“ (dort die nationale Ordnung, z. B. VgV, UVgO, VOB/A)
    rechtsgrundlage = h.text(eintraege.get("Rechtsgrundlage")) or h.text(eintraege.get("Rechtsgrundlage des Verfahrens")) or ""
    richtlinie = next((v for k, v in RICHTLINIEN.items() if k in rechtsgrundlage), None)
    art_auftrag = beschreibung.get("Art des Auftrags") or h.text(eintraege.get("Art des Auftrags"))
    if richtlinie == "VgV" and art_auftrag and "bau" in art_auftrag.lower():
        richtlinie = "VOB/A-EU"
    verfahren_zeilen = [z for z in h.zeilen(eintraege.get("Verfahrensart")) if re.sub(r"^Verfahrensart:\s*", "", z).strip()]
    verfahrensart = re.sub(r"^Verfahrensart:\s*", "", verfahren_zeilen[0]).strip() if verfahren_zeilen else h.text(kopfdaten.get("Vergabeart"))
    alle_texte = " \n ".join(h.text(z) or "" for _, _, z in zeilen)
    klassifizierung = [h.text(z) or "" for _, n, z in zeilen if "CPV" in (h.text(z) or "") or (n or "").lower().endswith("klassifizierungscode")]
    cpv = h.cpv_codes(" ".join(klassifizierung))
    nuts = sorted(set(re.findall(r"NUTS-3-Code:\s*(DE[0-9A-G]{3})", " ".join(h.text(z) or "" for k, n, z in zeilen if (n or "").startswith("Erfüllungsort")))))
    if not nuts:  # Einzelzeilen „NUTS-3-Code“ im Abschnitt „Erfüllungsort“
        nuts = sorted({m.group(1) for k, n, z in zeilen if n == "NUTS-3-Code" and "Erfüllungsort" in (k or "") and (m := re.match(r"(DE[0-9A-G]{3})\b", h.text(z) or ""))})
    angebot = re.search(r"Frist für den Eingang der Angebote:\s*([^\n]+?)(?:\s+Frist|\s*\n|$)", alle_texte)
    teilnahme = re.search(r"Frist für den Eingang der Teilnahmeanträge:\s*([^\n]+?)(?:\s+Frist|\s*\n|$)", alle_texte)
    titel = h.text(h.erstes(doc, "//h1[contains(@class,'detail-title')]")) or beschreibung.get("Titel")
    verfahren_text = " ".join(h.text(z) or "" for _, n, z in zeilen if n and re.search(r"Vergabeverfahren|Verfahrensart|Vergabeart", n))
    celex = h.text(eintraege.get("Rechtsgrundlage des Verfahrens (ELI – CELEX)"))
    ordnung = richtlinie or h.vergabeordnung(verfahren_text) or h.vergabeordnung(verfahrensart) or (h.vergabeordnung(celex) if celex else None)
    telefon = kw.get("Telefon") or h.text(eintraege.get("Telefon:")) or h.text(eintraege.get("Telefonnummer"))
    email = kw.get("E-Mail") or h.text(eintraege.get("E-Mail:")) or h.text(eintraege.get("E-Mail"))
    return h.bekanntmachung(
        rohdaten,
        quelle=quelle,
        quell_id=quell_id(verfahren, bekanntmachung),
        quell_url=verfahrens_url(verfahren, bekanntmachung, basis),
        abgerufen_am=abgerufen_am,
        bekanntmachungsart=art,
        titel=titel,
        # Kopfdaten zuerst: einheitlich für alle Formulare (eForms, national, englisch)
        auftraggeber_name=kw.get("Offizielle Bezeichnung") or h.text(kopfdaten.get("Vergabestelle")),
        auftraggeber=anschrift,
        kontakt=h.kontakt(telefon=telefon, email=email, url=kw.get("Internet-Adresse (URL)")),
        eu=True if "Richtlinie" in rechtsgrundlage else None,
        referenznummer=h.text(kopfdaten.get("Vergabenummer")) or beschreibung.get("Interne Kennung"),
        verfahrensart=h.text(kopfdaten.get("Vergabeart")) or verfahrensart,
        verfahrensart_eforms=h.verfahrensart_eforms(h.text(kopfdaten.get("Vergabeart")) or verfahrensart),
        vergabeordnung=ordnung,
        nuts_codes=nuts,
        # Einzelzeilen (Staatsanzeiger): die erste Zeile „Beschreibung“ ist die des Verfahrens
        kurzbeschreibung=beschreibung.get("Beschreibung") or (h.text(eintraege.get("Beschreibung")) if not beschreibung else None),
        cpv_codes=cpv,
        auftragsart=h.auftragsart(art_auftrag or (ordnung if ordnung in ("VOB/A", "VOB/A-EU") else None), cpv),
        # Abgabefrist der Kopfdaten (ISO, UTC) nur für Auftragsbekanntmachungen; sonst die eForms-Frist
        angebotsfrist=(frist_kopf.astimezone(h.BERLIN) if frist_kopf and art == "auftragsbekanntmachung" else None) or (h.zeitpunkt_de(angebot.group(1)) if angebot else None),
        teilnahmefrist=h.zeitpunkt_de(teilnahme.group(1)) if teilnahme else None,
        veroeffentlicht_am=h.zeitpunkt_de(datum.group(1), datum.group(2)) if datum else veroeffentlicht_am,
        volltext=h.volltext(detail) if detail is not None else None,
        volltext_quelle="seite" if detail is not None else None,
        land="DE",
    )


def bekanntmachung_aus_datei(rohdaten: bytes, abgerufen_am: datetime, veroeffentlicht_am: datetime | None = None, dateiname: str | None = None,
                             *, quelle: str = KENNUNG, basis: str = BASIS_URL, **_) -> Bekanntmachung:
    """Server-Import: Die Quell-ID steht im Dateinamen (``<Verfahren>_<Bekanntmachung>.html``)."""
    kennung = dateiname.rsplit("/", 1)[-1].split(".", 1)[0] if dateiname else None
    return bekanntmachung_aus_html(rohdaten, abgerufen_am, kennung, veroeffentlicht_am, quelle=quelle, basis=basis)


def evoportal_aus_datei(rohdaten: bytes, abgerufen_am: datetime, veroeffentlicht_am: datetime | None = None, dateiname: str | None = None, **_) -> Bekanntmachung:
    return bekanntmachung_aus_datei(rohdaten, abgerufen_am, veroeffentlicht_am, dateiname, quelle=EVOPORTAL_KENNUNG, basis=EVOPORTAL_BASIS)
