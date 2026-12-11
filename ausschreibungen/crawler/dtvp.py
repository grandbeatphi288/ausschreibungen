"""Adapter Deutsches Vergabeportal (dtvp.de, Kennung ``dtvp``), cosinex-Familie, Phase 8.

Zugang (Befund 9.11.2026, ohne Browser): Die öffentliche Bekanntmachungsübersicht
``/Center/company/announcements/categoryOverview.do`` gliedert nach CPV-Abteilungen
(``method=showCategoryOverview`` listet sie, ``method=showTable&cpvCode=<Abteilung>`` zeigt die
Bekanntmachungen einer Abteilung, 20 je Seite über ``selectedTablePagePROJECT_RESULT=n``,
absteigend nach Veröffentlichung mit ``tableSortPROJECT_RESULT=2&
tableSortAttributePROJECT_RESULT=publicationDate``). Jede Zeile trägt Veröffentlichung
(``abbr title='TT.MM.JJJJ um HH:MM Uhr'``), Frist, Kurzbezeichnung, Vergabeordnung/Art,
Vergabestelle und einen Weiterleitungslink:

* ``/Center/public/company/projectForwarding.do?pid=<n>`` leitet ohne Anmeldung auf den
  Projektraum des zuständigen cosinex-Satelliten weiter (dtvp.de selbst oder z. B.
  vergabeportal-bw.de), Seite ``…/Satellite/public/company/project/<Ausschreibungs-ID>/de/overview``.
* ``/Center/secured/company/projectForwarding.do?pid=<n>`` verlangt eine Anmeldung (Keycloak
  ``id.dtvp.de``). Diese Bekanntmachungen werden nicht geladen (keine Umgehung von Logins);
  der Adapter zählt sie nur.

Die Übersichtsseite des Projektraums ist die Rohdatei (Titel, Vergabeordnung, Vergabeart,
Status, Auftraggeber, Abgabefrist, Abgabewege, Ausschreibungs-ID, CPV-Codes); die
Verfahrensangaben (``processdata``) bleiben ungenutzt (zweiter Abruf je Bekanntmachung).
Volltext (Schritt 2, Entscheidung 10.11.2026): das verlinkte Bekanntmachungs-PDF
(``./announcements/<n>/<Datei>.pdf``) als Begleitdatei; ohne PDF übernimmt der Import den
eForms-Volltext des Datenservice (Unterlagen-URL ``dtvp.de/Satellite/notice/<ID>/…``).
Quell-ID ist die Ausschreibungs-ID (z. B. ``CXP4YE3MWL5``), ``/Center/notice/<ID>`` leitet auf
den richtigen Satelliten. Seiten sind ISO-8859-1.

Familienadapter (Welle 2, 11.11.2026): ``CosinexAdapter`` trägt Basisadresse und Pfadpräfix der
Bekanntmachungsübersicht (``/Center`` bei DTVP, ``/Satellite`` bei Landesinstanzen wie
vergabe.niedersachsen.de). Die Ausschreibungs-IDs stammen aus einem gemeinsamen cosinex-Nummernkreis;
dieselbe Ausschreibung kann deshalb unter mehreren Kennungen erscheinen (gewollt: Fragmentierungsmessung).
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Iterator
from datetime import date, datetime
from urllib.parse import urljoin

from ausschreibungen.crawler import begleit
from ausschreibungen.crawler import html_hilfen as h
from ausschreibungen.crawler.basis import Auftrag, Modus, Rohdatei
from ausschreibungen.model.schema import Auftragnehmer, Bekanntmachung, auftragnehmer_liste

KENNUNG = "dtvp"
BASIS_URL = "https://www.dtvp.de"
GELOESCHT = (404, 410)  # Projektraum gelöscht: kein Fehler, Stand „entfallen“
UEBERSICHT = f"{BASIS_URL}/Center/company/announcements/categoryOverview.do?method=showCategoryOverview"
TABELLE = (
    f"{BASIS_URL}/Center/company/announcements/categoryOverview.do?method=showTable&cpvCode={{cpv}}&fromSearch=1"
    "&tableSortPROJECT_RESULT=2&tableSortAttributePROJECT_RESULT=publicationDate&selectedTablePagePROJECT_RESULT={seite}"
)
WEITERLEITUNG = f"{BASIS_URL}/Center/public/company/projectForwarding.do?pid={{pid}}"
ABTEILUNG = re.compile(r"method=showTable&(?:amp;)?cpvCode=(\d{8}-\d)")
FORWARD = re.compile(r"/[A-Za-z]+/(public|secured)/company/projectForwarding\.do\?pid=(\d+)")
PROJEKT = re.compile(r"/project/([A-Z0-9]{6,})/")
MAX_SEITEN = 2500


def notice_url(quell_id: str) -> str:
    return f"{BASIS_URL}/Center/notice/{quell_id}"


def projekt_url(quell_id: str) -> str:
    """Projektraum auf dtvp.de (die meisten; Projekträume anderer Satelliten wie
    vergabe.niedersachsen.de oder s2.dtvp.de findet die Weiterleitung über ``notice_url``)."""
    return f"{BASIS_URL}/Satellite/public/company/project/{quell_id}/de/overview"


VERFAHREN_LINK = re.compile(r'href="([^"]*/de/processdata)(?:;jsessionid=[^"?#]*)?"')


def verfahren_link(rohdaten: bytes) -> str | None:
    """Relative Verknüpfung „Verfahrensangaben“ der Projektraum-Übersicht (z. B. ``../../../../<ID>/de/processdata``)."""
    treffer = VERFAHREN_LINK.search(rohdaten.decode("cp1252", "replace"))
    return treffer.group(1) if treffer else None


ANKUENDIGUNG = re.compile(r'href="(\./announcements/\d+/[^"]+)"')
SITZUNG = re.compile(r";jsessionid=[^?#]*", re.I)
# Nur ein Verweis auf die Veröffentlichungsorte (EU-Bekanntmachungen), kein Bekanntmachungstext
NUR_VERWEIS = ("Hinweis+auf+Bekanntmachungsorte",)


def bekanntmachungs_links(rohdaten: bytes) -> list[str]:
    """Relative Links der Bekanntmachungs-PDFs im Projektraum (Tabelle der Bekanntmachungen,
    ``./announcements/<n>/<Datei>``), ohne Verweis-PDFs und Doppelte, in der Reihenfolge der Seite.
    Befund 10.11.2026 an 3.945 Projekträumen: 1.715 mit Bekanntmachungs-PDF, 660 nur mit dem
    Verweis „Hinweis auf Bekanntmachungsorte“, 1.570 ganz ohne (meist EU-Bekanntmachungen, deren
    Text der Datenservice als eForms liefert)."""
    links: list[str] = []
    for href in ANKUENDIGUNG.findall(rohdaten.decode("cp1252", "replace")):
        # Sitzungskennung im Pfad („….pdf;jsessionid=…“, Befund 12.11.2026) gehört nicht zum Link
        href = SITZUNG.sub("", href)
        if href.lower().endswith(".pdf") and not any(v in href for v in NUR_VERWEIS) and href not in links:
            links.append(href)
    return links


class CosinexAdapter(h.ListenAdapter):
    """cosinex-Vergabemarktplatz: Bekanntmachungsübersicht unter ``<basis><praefix>/company/announcements/``,
    öffentliche Weiterleitung ``<praefix>/public/company/projectForwarding.do``, Projektraum auf dem Satelliten."""

    kennung = KENNUNG
    basis = BASIS_URL
    praefix = "/Center"
    notice_praefix = "/Center"  # leitet auf den zuständigen Satelliten
    satellit_praefix = "/Satellite"  # Projektraum (Brandenburg: /VMPSatellite)

    def __init__(self, konfiguration, abrufer) -> None:
        super().__init__(konfiguration, abrufer)
        self.nur_mit_anmeldung = 0
        self._projekt_urls: dict[str, str] = {}  # Quell-ID → tatsächliche Projektraum-URL (Satellit)
        self._letzte_url: dict[str, str] = {}  # Quell-ID → URL der zuletzt geladenen Übersicht (Basis der Verknüpfungen)

    # --- Adressen ---

    @classmethod
    def uebersicht_url(cls) -> str:
        return f"{cls.basis}{cls.praefix}/company/announcements/categoryOverview.do?method=showCategoryOverview"

    @classmethod
    def tabelle_url(cls, cpv: str, seite: int) -> str:
        return (
            f"{cls.basis}{cls.praefix}/company/announcements/categoryOverview.do?method=showTable&cpvCode={cpv}&fromSearch=1"
            f"&tableSortPROJECT_RESULT=2&tableSortAttributePROJECT_RESULT=publicationDate&selectedTablePagePROJECT_RESULT={seite}"
        )

    @classmethod
    def weiterleitung_url(cls, pid: str) -> str:
        return f"{cls.basis}{cls.praefix}/public/company/projectForwarding.do?pid={pid}"

    @classmethod
    def notice_url(cls, quell_id: str) -> str:
        return f"{cls.basis}{cls.notice_praefix}/notice/{quell_id}"

    @classmethod
    def projekt_url(cls, quell_id: str) -> str:
        return f"{cls.basis}{cls.satellit_praefix}/public/company/project/{quell_id}/de/overview"

    # --- list ---

    def abschnitte(self) -> Iterable[str | None]:
        antwort = self.abrufer.get(self.uebersicht_url())
        h.antwort_pruefen(antwort, "Kategorienübersicht")
        return abteilungen(antwort.content)

    def seiten(self, abschnitt: str | None, modus: Modus, seit: date | None) -> Iterator[list[h.Eintrag]]:
        for seite in range(1, MAX_SEITEN + 1):
            antwort = self.abrufer.get(self.tabelle_url(abschnitt, seite))
            h.antwort_pruefen(antwort, f"Tabelle {abschnitt} Seite {seite}")
            eintraege, gesperrt, letzte = tabelle(antwort.content)
            self.nur_mit_anmeldung += gesperrt
            yield eintraege
            if seite >= letzte or not (eintraege or gesperrt):
                return

    # --- fetch ---

    def detail(self, eintrag: h.Eintrag) -> tuple[bytes, str, str]:
        antwort = self.abrufer.get(self.weiterleitung_url(eintrag.daten["pid"]))
        if "id.dtvp.de" in str(antwort.url) or "openid-connect" in str(antwort.url):
            raise RuntimeError(f"pid {eintrag.daten['pid']}: Projektraum nur mit Anmeldung (keine Umgehung)")
        if antwort.status_code in GELOESCHT:
            # Übersicht listet noch, Projektraum ist gelöscht (Befund 12.11.2026: 49 Fälle auf 4 Instanzen mit 404;
            # 13.11.2026: 7 Fälle mit 410 Gone auf evergabe-nrw, Brandenburg, Metropole Ruhr)
            raise begleit.NichtMehrVorhanden(f"Projektraum pid {eintrag.daten['pid']}: HTTP {antwort.status_code} für {antwort.url}")
        h.antwort_pruefen(antwort, f"Projektraum pid {eintrag.daten['pid']}")
        quell_id = ausschreibungs_id(antwort.content) or (PROJEKT.search(str(antwort.url)) or [None, None])[1]
        if not quell_id:
            raise RuntimeError(f"pid {eintrag.daten['pid']}: keine Ausschreibungs-ID in {antwort.url}")
        if "Satellite/public/company/project/" in str(antwort.url):  # /Satellite/ oder /VMPSatellite/
            self._projekt_urls[quell_id] = str(antwort.url)
        self._letzte_url[quell_id] = str(antwort.url)
        return antwort.content, self.notice_url(quell_id), quell_id

    def fetch(self, auftrag: Auftrag) -> list[Rohdatei]:
        """Übersicht (+ Bekanntmachungs-PDFs) wie bisher, dazu die Verfahrensangaben als Begleitdatei. Scheitert
        deren Abruf, zählt die Bekanntmachung trotzdem; ``verfahren-nachladen`` holt die Seite später."""
        rohdateien = super().fetch(auftrag)
        haupt = rohdateien[0]
        try:
            inhalt = self.verfahrensangaben(haupt.inhalt, haupt.quell_id, self._letzte_url.get(haupt.quell_id))
        except Exception as fehler:  # noqa: BLE001 - die Bekanntmachung zählt, die Verfahrensangaben holt das Nachladen
            self.begleit_fehler.append(f"{haupt.quell_id} (Verfahrensangaben): {type(fehler).__name__}: {str(fehler)[:200]}")
            return rohdateien
        if inhalt:
            rohdateien.append(
                Rohdatei(
                    quell_id=begleit.verfahren_status_id(haupt.quell_id), version=1, inhalt=inhalt, dateiname=begleit.verfahren_dateiname(haupt.quell_id),
                    quell_url=haupt.quell_url, tag=haupt.tag, veroeffentlicht_am=haupt.veroeffentlicht_am, begleitdatei=True,
                )
            )
        return rohdateien

    # --- Verfahrensangaben (12.11.2026) ---

    def verfahrensangaben(self, inhalt: bytes, quell_id: str, basis: str | None = None) -> bytes | None:
        """Seite „Verfahrensangaben“ zum Projektraum ``inhalt`` (Übersicht) oder None, wenn die Übersicht keine
        verlinkt (Variante „nur veröffentlichte Bekanntmachung“). Liegt der Projektraum auf einem anderen
        Satelliten als vermutet (HTTP 404 oder, bei vergabe-rlp, Weiterleitung auf die Startseite ``welcome.do``
        ohne Formularfelder, Befund 13.11.2026), führt ``/…/notice/<ID>`` dorthin."""
        href = verfahren_link(inhalt)
        if not href:
            return None
        basis = basis or self._projekt_urls.get(quell_id) or self.projekt_url(quell_id)
        antwort = self.abrufer.get(urljoin(basis, href))
        falscher_ort = antwort.status_code == 404 or (antwort.status_code == 200 and b"control-label" not in antwort.content)
        if falscher_ort and quell_id not in self._projekt_urls:
            weiter = self.abrufer.get(self.notice_url(quell_id))
            if weiter.status_code == 404:
                raise begleit.NichtMehrVorhanden(f"Projektraum {quell_id}: HTTP 404 für {weiter.url}")
            h.antwort_pruefen(weiter, f"Projektraum {quell_id}")
            self._projekt_urls[quell_id] = str(weiter.url)
            antwort = self.abrufer.get(urljoin(str(weiter.url), verfahren_link(weiter.content) or href))
        if antwort.status_code == 404:
            raise begleit.NichtMehrVorhanden(f"Verfahrensangaben {quell_id}: HTTP 404 für {antwort.url}")
        h.antwort_pruefen(antwort, f"Verfahrensangaben {quell_id}")
        if b"control-label" not in antwort.content:
            raise RuntimeError(f"Verfahrensangaben {quell_id}: keine Formularfelder ({antwort.url})")
        return antwort.content

    # --- Bekanntmachungs-PDF (Volltext, Schritt 2) ---

    def begleitdateien(self, inhalt: bytes, quell_id: str) -> list[bytes]:
        links = bekanntmachungs_links(inhalt)
        if not links:
            return []
        basis = self._projekt_urls.get(quell_id) or self.projekt_url(quell_id)
        pdfs = []
        for href in links:
            antwort = self.abrufer.get(urljoin(basis, href))
            if (antwort.status_code != 200 or not begleit.ist_pdf(antwort.content)) and quell_id not in self._projekt_urls:
                # Projektraum auf einem anderen Satelliten: /Center/notice/<ID> leitet dorthin
                weiter = self.abrufer.get(self.notice_url(quell_id))
                if weiter.status_code == 404:
                    raise begleit.NichtMehrVorhanden(f"Projektraum {quell_id}: HTTP 404 für {weiter.url}")
                h.antwort_pruefen(weiter, f"Projektraum {quell_id}")
                self._projekt_urls[quell_id] = basis = str(weiter.url)
                frisch = bekanntmachungs_links(weiter.content)
                if href not in frisch:
                    # Link der gespeicherten Seite veraltet (Befund 12.11.2026: zehn Projekträume lieferten jede
                    # Nacht HTML statt PDF): die Links des aktuellen Projektraums gelten
                    return [self._pdf(urljoin(basis, f), quell_id) for f in frisch]
                antwort = self.abrufer.get(urljoin(basis, href))
            h.antwort_pruefen(antwort, f"Bekanntmachungs-PDF {quell_id}")
            if not begleit.ist_pdf(antwort.content):
                raise RuntimeError(f"Bekanntmachungs-PDF {quell_id}: kein PDF ({antwort.headers.get('content-type')})")
            pdfs.append(antwort.content)
        return pdfs

    def _pdf(self, url: str, quell_id: str) -> bytes:
        antwort = self.abrufer.get(url)
        h.antwort_pruefen(antwort, f"Bekanntmachungs-PDF {quell_id}")
        if not begleit.ist_pdf(antwort.content):
            raise RuntimeError(f"Bekanntmachungs-PDF {quell_id}: kein PDF ({antwort.headers.get('content-type')})")
        return antwort.content

    def einzel_url(self, quell_id: str, version: int | None = None) -> str:
        return self.notice_url(quell_id)

    # --- parse ---

    @classmethod
    def parse(cls, rohdaten: bytes, abgerufen_am: datetime, quell_url: str, **kwargs) -> Bekanntmachung:
        return bekanntmachung_aus_html(rohdaten, abgerufen_am, quell_url, kwargs.get("veroeffentlicht_am"), kennung=cls.kennung, notice=cls.notice_url)


class DtvpAdapter(CosinexAdapter):
    kennung = KENNUNG


def verfahrensangaben_eintraege(rohdaten: bytes) -> list[tuple[str, str, str, object]]:
    """(Abschnitt ``h2``, Gruppe ``legend``, Feld ``label.control-label`` bzw. ``h4.sub-headline``, Wert-Element
    ``.read-only``) in Dokumentreihenfolge. Gilt für beide Darstellungen der Seite: national (``…/processdata/generic``,
    Feld und Wert in einer ``control-group``) und eForms (Überschrift ``h4`` in einem Geschwister-Element)."""
    doc = h.dokument(rohdaten)
    abschnitt = gruppe = name = ""
    aus: list[tuple[str, str, str, object]] = []
    for el in doc.iter():
        if not isinstance(el.tag, str):
            continue
        klasse = el.get("class") or ""
        if el.tag == "h2":
            abschnitt, gruppe, name = h.text(el) or "", "", ""
        elif el.tag == "legend":
            gruppe, name = h.text(el) or "", ""
        elif (el.tag == "label" and "control-label" in klasse) or (el.tag == "h4" and "sub-headline" in klasse):
            name = h.text(el) or ""
        elif "read-only" in klasse.split() and not any("read-only" in (v.get("class") or "").split() for v in el.iterancestors()):
            if h.text(el):
                aus.append((abschnitt, gruppe, name, el))
    return aus


NICHT_AUFTRAGGEBER_GRUPPE = ("Rechtsbehelf", "Nachprüfung", "Schlichtung", "Mediation")
LAND_DE = ("Deutschland", "DE", "Germany")


def verfahrensangaben_felder(rohdaten: bytes) -> dict[str, object]:
    """Felder der Seite „Verfahrensangaben“ (cosinex, Befund 12.11.2026 an dtvp, vergabe-niedersachsen,
    evergabe-nrw, vergabemarktplatz-brandenburg, vergabe-rlp, vmp-rheinland, ausschreibungen-giz), als Werte für
    ``Bekanntmachung``: Anschrift und Kontakt des Auftraggebers, Beschreibung, Erfüllungsort, CPV, NUTS, Laufzeit,
    Verfahrensart, Fristen und (10.12.2026) die bezuschlagten Wirtschaftsteilnehmer samt vergebenem Wert. Eine Vergabenummer zeigt die Seite nicht.
    Leere Werte fehlen im Ergebnis."""
    auftraggeber: dict[str, str] = {}
    gegenstand: dict[str, str] = {}
    erfuellung: dict[str, str] = {}
    werte: dict[str, str] = {}
    nuts: list[str] = []
    cpv_texte: list[str] = []
    letzter_schluessel = None
    for abschnitt, gruppe, name, el in verfahrensangaben_eintraege(rohdaten):
        text = h.text(el) or ""
        schluessel = (abschnitt, gruppe, name)
        if schluessel == letzter_schluessel and name in werte:
            # Datum und Uhrzeit als zwei Werte desselben Feldes („Schlusstermin …“: „23.11.2026“ „10:00“)
            werte[name] = f"{werte[name]} {text}"
            continue
        letzter_schluessel = schluessel
        if abschnitt.endswith("Auftraggeber") and not any(x in gruppe for x in NICHT_AUFTRAGGEBER_GRUPPE):
            # nur die erste Stelle (die zur Angebotsabgabe auffordernde bzw. der Beschaffer)
            if name == "Offizielle Bezeichnung" and "Offizielle Bezeichnung" in auftraggeber:
                abschnitt = ""
            else:
                auftraggeber.setdefault(name, text)
                continue
        if abschnitt == "Auftragsgegenstand":
            if gruppe.startswith("Erfüllungsort"):
                erfuellung.setdefault(name, text)
                if name == "NUTS-Code":
                    nuts.append(text)
                continue
            if "CPV" in name:
                cpv_texte.append(text)
                continue
            if name.startswith(("Art und Umfang der Leistung", "Beschreibung der Beschaffung", "Kurze Beschreibung")):
                if gruppe.startswith("Umfang der Beschaffung") or name.startswith(("Beschreibung der Beschaffung", "Kurze Beschreibung")):
                    werte.setdefault(name.split(" (")[0], "\n".join(h.zeilen(el)) or text)
                continue
            if gruppe.startswith("Umfang der Beschaffung"):
                gegenstand.setdefault(name, text)
            continue
        werte.setdefault(name, text)

    land = auftraggeber.get("Land")
    adresse = None
    if auftraggeber.get("Postleitzahl") or auftraggeber.get("Ort"):
        adresse = h.Adresse(
            strasse=h.norm(auftraggeber.get("Postanschrift")), plz=h.norm(auftraggeber.get("Postleitzahl")), ort=h.norm(auftraggeber.get("Ort")),
            land="DE" if land in LAND_DE else None,
        )
    ort = erfuellung or {k: v for k, v in gegenstand.items() if k in ("Offizielle Bezeichnung", "Postanschrift", "Postleitzahl", "Ort")}
    ort_text = " ".join(x for x in (ort.get("Postleitzahl"), ort.get("Ort")) if x)
    if ort.get("Offizielle Bezeichnung") and ort.get("Offizielle Bezeichnung") != auftraggeber.get("Offizielle Bezeichnung"):
        ort_text = f"{ort['Offizielle Bezeichnung']}, {ort_text}".strip(", ")
    frist = werte.get("Schlusstermin für den Eingang der Angebote") or werte.get("Angebotsfrist")
    teilnahme = next((v for k, v in werte.items() if "Teilnahmeantr" in k and ("Schlusstermin" in k or "Frist" in k)), None)
    ergebnis: dict[str, object] = {
        "auftraggeber_name": h.norm(auftraggeber.get("Offizielle Bezeichnung")),
        "auftraggeber": adresse,
        "kontakt": h.kontakt(
            name=auftraggeber.get("Kontaktstelle"), telefon=auftraggeber.get("Telefon"), email=auftraggeber.get("E-Mail"),
            url=auftraggeber.get("Internet-Adresse (URL)") or auftraggeber.get("Hauptadresse (URL)"),
        ),
        "kurzbeschreibung": werte.get("Kurze Beschreibung"),
        "langbeschreibung": werte.get("Art und Umfang der Leistung") or werte.get("Beschreibung der Beschaffung"),
        "cpv_codes": h.cpv_codes(*cpv_texte),
        "nuts_codes": sorted({n for n in nuts if re.fullmatch(r"DE[0-9A-G]{1,3}", n)}),
        "ausfuehrungsorte": [ort_text] if ort_text else [],
        "ausfuehrungsbeginn": h.datum_de(gegenstand.get("Beginn")),
        "ausfuehrungsende": h.datum_de(gegenstand.get("Ende")),
        "verfahrensart": h.norm(werte.get("Verfahrensart")),
        "angebotsfrist": h.zeitpunkt_de(frist) if frist else None,
        "teilnahmefrist": h.zeitpunkt_de(teilnahme) if teilnahme else None,
        "auftragnehmer": [a.model_dump() for a in verfahrensangaben_auftragnehmer(rohdaten)],
        "auftragswert": verfahrensangaben_auftragswert(rohdaten, next((v for k, v in gegenstand.items() if k.startswith(GESAMTWERT_FELD)), "")),
    }
    return {k: v for k, v in ergebnis.items() if v not in (None, [], "")}


GEWINNER_GRUPPE = "Bezuschlagte Wirtschaftsteilnehmer"
_BETRAG = re.compile(r"\d{1,3}(?:\.\d{3})+(?:,\d{1,2})?|\d+(?:,\d{1,2})?")
GESAMTWERT_FELD = "Wert aller im Rahmen dieses Verfahrens vergebenen Aufträge"
WERT_MINDEST = 100.0  # Platzhalter der Formulare: 0,01 EUR („Wert aller … vergebenen Aufträge ohne MwSt. 0,01“, Stichprobe 10.12.2026)


def _betrag(text: str) -> float | None:
    return float(b.group(0).replace(".", "").replace(",", ".")) if (b := _BETRAG.search(text or "")) else None


def _vertraege(rohdaten: bytes) -> list[dict]:
    """Abschnitt „Vertrag“ der Verfahrensangaben: je Vertrag Los, Wert des bezuschlagten Angebots und die Gewinner."""
    vertraege: list[dict] = []
    for abschnitt, gruppe, name, el in verfahrensangaben_eintraege(rohdaten):
        if abschnitt != "Vertrag":
            continue
        text = h.norm(h.text(el)) or ""
        if gruppe == "Allgemeine Angaben" and name == "Auftrags-Nr." or not vertraege:
            vertraege.append({"los": None, "wert": None, "an": []})
        v = vertraege[-1]
        if gruppe == "Allgemeine Angaben" and name == "Los":
            v["los"] = v["los"] or text
        elif name.startswith("Wert des bezuschlagten Angebots") and v["wert"] is None:
            v["wert"] = _betrag(text)
        elif gruppe == GEWINNER_GRUPPE:
            if name == "Offizielle Bezeichnung":
                v["an"].append({"name": text})
            elif v["an"] and name in ("Postleitzahl", "Ort", "Land"):
                v["an"][-1].setdefault(name, text)
    return vertraege


def verfahrensangaben_auftragswert(rohdaten: bytes, gesamt_text: str | None = None) -> float | None:
    """Vergebener Wert (10.12.2026): „Wert aller im Rahmen dieses Verfahrens vergebenen Aufträge ohne MwSt.“ (eForms BT-161), sonst die
    Summe der Verträge („Wert des bezuschlagten Angebots ohne MwSt.“, BT-720), wenn jeder Vertrag einen Wert nennt. Befund: 4.133
    cosinex-Vergaben trugen den Wert je Auftragnehmer, keine den Auftragswert (dtvp 0 von 3.499). Platzhalter unter 100 EUR zählen nicht."""
    if gesamt_text is None:
        gesamt_text = next((h.text(el) for a, g, n, el in verfahrensangaben_eintraege(rohdaten) if a == "Auftragsgegenstand" and n.startswith(GESAMTWERT_FELD)), None)
    if (gesamt := _betrag(gesamt_text or "")) is not None and gesamt >= WERT_MINDEST:
        return gesamt
    werte = [v["wert"] for v in _vertraege(rohdaten) if v["an"] or v["wert"] is not None]
    if werte and all(w is not None and w >= WERT_MINDEST for w in werte):
        return round(sum(werte), 2)
    return None


def verfahrensangaben_auftragnehmer(rohdaten: bytes) -> list[Auftragnehmer]:
    """Bezuschlagte Wirtschaftsteilnehmer der Seite „Verfahrensangaben“ (eForms-Darstellung, Abschnitt „Vertrag“, je Vertrag eine
    Gruppe „Bezuschlagte Wirtschaftsteilnehmer“ mit „Offizielle Bezeichnung“, „Postleitzahl“, „Ort“, „Land“), ohne Unterauftragnehmer.

    Befund 10.12.2026: Der Volltext der Seite trägt den Namen oft nicht mehr – er steht dort bis zu viermal („Auftrags-Nr.“,
    „Bezeichnung“, „Offizielle Bezeichnung“, „Nationale Identifikationsnummer“) und fällt als wiederkehrende Zeile weg
    (``importer/text.py`` Regel 6); der Textleser las dann das Folgefeld („Größe des Wirtschaftsteilnehmers Kleines Unternehmen“).
    Hier zählen die Felder selbst. Los nur bei mehreren Losen, Wert nur bei einem Auftragnehmer je Vertrag."""
    vertraege = _vertraege(rohdaten)
    lose = {v["los"] for v in vertraege if v["an"]}
    aus: list[Auftragnehmer] = []
    for v in vertraege:
        for a in v["an"]:
            if not a["name"]:
                continue
            plz = m.group(0) if (m := re.search(r"\d{4,5}", a.get("Postleitzahl") or "")) else None
            aus.append(Auftragnehmer(
                name=a["name"], plz=plz, ort=a.get("Ort") or None, land="DE" if a.get("Land") in LAND_DE else None,
                los_nr=v["los"] if len(lose) > 1 else None, wert=v["wert"] if len(v["an"]) == 1 else None))
    return auftragnehmer_liste(aus)


VERFAHREN_TEXT_MIN = 200


def verfahrensangaben_volltext(rohdaten: bytes) -> str | None:
    """Text der Seite „Verfahrensangaben“ als Ersatz-Volltext (Herkunft ``seite``; Befund 26.11.2026: 6.513
    cosinex-Zeilen ohne Volltext, u. a. dtvp 1.600, evergabe-nrw 2.479, meist Vergabebekanntmachungen ohne
    Bekanntmachungs-PDF). Der Bereich ist das Formular des Projektraums (``form.csx-project-form``), sonst der
    Hauptbereich ``#content`` (ältere Darstellung, z. B. dtvp für die AOK: ein ``div.csx-project-form`` je
    Abschnitt); ohne Bedienelemente. Ein Bekanntmachungs-PDF und der eForms-Text des Datenservice gehen vor."""
    doc = h.dokument(rohdaten)
    bereich = h.erstes(doc, "//form[contains(concat(' ', normalize-space(@class), ' '), ' csx-project-form ')]")
    if bereich is None:
        bereich = h.erstes(doc, "//*[@id='content']")
    text = h.volltext(bereich, entfernen=(".//*[contains(@class,'hidden-fields')]", ".//button", ".//script", ".//noscript", ".//*[@hidden]"))
    return text if text and len(text) >= VERFAHREN_TEXT_MIN else None


def abteilungen(rohdaten: bytes) -> list[str]:
    gefunden: dict[str, None] = {}
    for m in ABTEILUNG.finditer(rohdaten.decode("cp1252", "replace")):
        gefunden.setdefault(m.group(1), None)
    return list(gefunden)


def tabelle(rohdaten: bytes) -> tuple[list[h.Eintrag], int, int]:
    """Zeilen einer CPV-Tabelle: (öffentlich erreichbare Einträge, Zahl der Anmelde-Einträge, letzte Seite)."""
    doc = h.dokument(rohdaten)
    eintraege, gesperrt = [], 0
    for zeile in doc.xpath("//tr[td//a[contains(@href,'projectForwarding.do')]]"):
        link = h.erstes(zeile, ".//a[contains(@href,'projectForwarding.do')]/@href")
        m = FORWARD.search(link or "")
        if not m:
            continue
        if m.group(1) == "secured":
            gesperrt += 1
            continue
        zellen = zeile.xpath("./td")
        veroeffentlicht = h.zeitpunkt_de(h.erstes(zeile, "./td[1]//abbr/@title"))
        eintraege.append(
            h.Eintrag(
                schluessel=f"p{m.group(2)}",
                veroeffentlicht_am=veroeffentlicht,
                daten={"pid": m.group(2), "quell_id_aus_detail": True, "titel": h.text(zellen[2]) if len(zellen) > 2 else None},
            )
        )
    letzte = max((int(x) for x in re.findall(r"selectedTablePagePROJECT_RESULT=(\d+)", rohdaten.decode("cp1252", "replace"))), default=1)
    return eintraege, gesperrt, letzte


def ausschreibungs_id(rohdaten: bytes) -> str | None:
    """Ausschreibungs-ID des Projektraums bzw. „Bekanntmachungs-ID“ der Variante „nur veröffentlichte
    Bekanntmachung“ (externalProject.do, Befund 11.11.2026: evergabe-nrw, vergabemarktplatz-brandenburg)."""
    doc = h.dokument(rohdaten)
    qid = _abschnitte(doc).get("Ausschreibungs-ID", [None])[0]
    if qid:
        return qid
    for g in doc.xpath("//fieldset//div[contains(@class,'control-group')][label[contains(normalize-space(.),'Bekanntmachungs-ID')]]"):
        wert = h.text(h.erstes(g, ".//*[contains(@class,'controls')]"))
        if wert:
            return wert
    return None


def _abschnitte(doc) -> dict[str, list]:
    """Unterüberschrift (h4.sub-headline) → Texte der folgenden control-group-Elemente."""
    ergebnis: dict[str, list] = {}
    for kopf in doc.xpath("//h4[contains(@class,'sub-headline')]"):
        name = h.text(h.erstes(kopf, "./span[1]")) or h.text(kopf)
        behaelter = kopf.getparent().getparent() if kopf.getparent() is not None and "sub-headline-container" in (kopf.getparent().get("class") or "") else None
        if not name or behaelter is None:
            continue
        gruppen = behaelter.xpath("./div[contains(@class,'control-group')]")
        ergebnis.setdefault(name, [h.text(g) for g in gruppen])
        ergebnis.setdefault(f"_{name}", gruppen)
    return ergebnis


def _kopfdaten(doc) -> dict[str, tuple[str | None, object]]:
    """Kopf des Projektraums: Bezeichnung (VO, Vergabeart, Status) → (Text, Zelle)."""
    ergebnis = {}
    for zelle in doc.xpath("//div[@id='projectRoomContent']//td[contains(@class,'tdLabel')]"):
        name = (h.text(zelle) or "").rstrip(":")
        wert = h.erstes(zelle, "./following-sibling::td[not(contains(@class,'tdSpace'))][1]")
        ergebnis[name] = (h.text(wert), wert)
    return ergebnis


def bekanntmachung_aus_html(
    rohdaten: bytes,
    abgerufen_am: datetime,
    quell_url: str | None = None,
    veroeffentlicht_am: datetime | None = None,
    kennung: str = KENNUNG,
    notice=notice_url,
) -> Bekanntmachung:
    doc = h.dokument(rohdaten)
    abschnitte = _abschnitte(doc)
    kopf = _kopfdaten(doc)
    quell_id = (abschnitte.get("Ausschreibungs-ID") or [None])[0]
    if not quell_id and doc.xpath("//fieldset//label[contains(normalize-space(.),'Bekanntmachungs-ID')]"):
        return _nur_bekanntmachung(doc, rohdaten, abgerufen_am, veroeffentlicht_am, kennung, notice, kopf)
    if not quell_id:
        raise ValueError(f"{kennung}: keine Ausschreibungs-ID im Projektraum")
    titel = h.norm(h.erstes(doc, "//div[@id='projectRoomTitleText']/span/@title")) or h.text(h.erstes(doc, "//div[@id='projectRoomTitleText']"))
    vo = kopf.get("VO", (None, None))[0]
    vergabeart, vergabeart_zelle = kopf.get("Vergabeart", (None, None))
    status = kopf.get("Status", (None, None))[0]
    flagge = (h.erstes(vergabeart_zelle, ".//span[contains(@class,'flagIcon')]/@class") or "") if vergabeart_zelle is not None else ""
    eu = True if re.search(r"flag(EU|Europe)", flagge) else False if "flagGerman" in flagge else None
    ordnung = h.vergabeordnung(vo)
    if ordnung == "VOB/A" and eu:
        ordnung = "VOB/A-EU"
    abgabe_kopf = next((n for n in abschnitte if not n.startswith("_") and "Abgabe" in n and "möglich" in n), None)
    wege = {}
    for gruppe in abschnitte.get(f"_{abgabe_kopf}", []) if abgabe_kopf else []:
        label = h.text(h.erstes(gruppe, ".//span[@class='label-inside-label']"))
        if label:
            wege[label] = bool(gruppe.xpath(".//span[contains(@class,'checked-element')]"))
    elektronisch = any(v for k, v in wege.items() if k.startswith("Elektronisch")) if wege else None
    frist = h.zeitpunkt_de((abschnitte.get("Abgabefrist") or [None])[0])
    teilnahme = "Teilnahme" in (vergabeart or "") or (abgabe_kopf is not None and "Teilnahmeantr" in abgabe_kopf)
    cpv = h.cpv_codes(*(abschnitte.get("Auftragsgegenstand") or []))
    # „Vergabebekanntmachung“ (§ 39 VgV) ist die Bekanntmachung des vergebenen Auftrags; Befund 11.11.2026:
    # 1.078 von 4.300 dtvp-Projekträumen tragen sie als Vergabeart und galten bis dahin als Auftragsbekanntmachung.
    # Der Hinweis der Seite geht vor: „… auf eine beabsichtigte Ausschreibung bezieht“ (auch bei „Ex ante
    # Veröffentlichung“, Befund 11.11.2026 lbm-vergabe-rlp) = Vorinformation, „… bereits vergeben“ = vergeben.
    seite = h.text(h.erstes(doc, "//body")) or ""
    if "beabsichtigte Ausschreibung" in seite:
        art = "vorinformation"
    elif "bereits vergeben" in seite:
        art = "vergabebekanntmachung"
    else:
        art = _art_aus_text(f"{vergabeart or ''} {status or ''}".lower())
    return h.bekanntmachung(
        rohdaten,
        quelle=kennung,
        quell_id=quell_id,
        quell_url=notice(quell_id),  # kanonisch; die Satelliten-URL trägt Sitzungs- und Seitenzähler
        abgerufen_am=abgerufen_am,
        bekanntmachungsart=art,
        titel=titel,
        auftraggeber_name=(abschnitte.get("Auftraggeber / Ausschreibende Stelle") or [None])[0],
        eu=eu,
        verfahrensart=vergabeart,
        verfahrensart_eforms=h.verfahrensart_eforms(vergabeart),
        vergabeordnung=ordnung,
        angebot_elektronisch=elektronisch,
        signatur_fortgeschritten=next((v for k, v in wege.items() if "Fortgeschritten" in k), None),
        signatur_qualifiziert=next((v for k, v in wege.items() if "Qualifiziert" in k), None),
        angebot_schriftlich=next((v for k, v in wege.items() if "Postalisch" in k or "schriftlich" in k.lower()), None),
        cpv_codes=cpv,
        angebotsfrist=None if teilnahme else frist,
        teilnahmefrist=frist if teilnahme else None,
        veroeffentlicht_am=veroeffentlicht_am,
        auftragsart=h.auftragsart(None, cpv),
    )


def _art_aus_text(art_text: str) -> str:
    """Bekanntmachungsart aus Vergabeart und Status (klein geschrieben). „Ex ante Veröffentlichung“
    bleibt Auftragsbekanntmachung wie seit Phase 8 (Einordnung als Vorinformation offen).

    „Bekanntmachung einer Auftragsänderung“ (eForms ``can-modif``, Befund 10.12.2026: 196 cosinex-Einträge, alle mit genanntem
    Hauptauftragnehmer im Abschnitt „Vertrag“, 176 ohne weitere Bekanntmachung in Gruppe oder Verfahren) betrifft einen vergebenen
    Auftrag: Vergabebekanntmachung wie beim Datenservice (``eforms.bekanntmachungsart_aus_code``) und laut ``schema.ARTEN``. Es ist
    eine eigene Bekanntmachung mit eigener Ausschreibungs-ID; die Ausschreibung des Verfahrens bleibt, was sie ist."""
    if "vorinformation" in art_text or "beabsichtigte" in art_text:
        return "vorinformation"
    if any(w in art_text for w in ("vergeben", "zuschlag", "ex-post", "ex post", "vergabebekanntmachung", "ergebnis des wettbewerbs", "auftragsänderung")):
        return "vergabebekanntmachung"
    return "auftragsbekanntmachung"


def _nur_bekanntmachung(doc, rohdaten: bytes, abgerufen_am: datetime, veroeffentlicht_am, kennung: str, notice, kopf) -> Bekanntmachung:
    """Variante „nur veröffentlichte Bekanntmachung“ (Befund 11.11.2026, vergabemarktplatz-brandenburg,
    ``/VMPCenter/public/company/externalProject.do?method=show&pid=<n>``): Verfahren ohne E-Vergabe auf der
    Plattform. Statt der Unterüberschriften Feldgruppen (``fieldset`` mit ``legend``: Ausschreibende
    Stelle, Beschreibung der Leistung, Hauptleistungsort, Fristen, Auftragsgegenstand, Weiterführende
    Informationen mit „Bekanntmachungs-ID“). Das verlinkte „PDF“ (``externalProject.do?method=showPDF``)
    lieferte am 11.11.2026 nur 6 Byte und führt seit November 2026 auf die Anmeldung (Keycloak, Probe 28.11.2026):
    nicht laden. Volltext (Herkunft ``seite``, Datenprüfung Schritt 5): die Feldgruppen als „Bezeichnung: Wert“ je
    Gruppe; rund 500 Ex-post- und Ex-ante-Meldungen von evergabe-nrw, vergabe-rlp und Brandenburg hatten keinen."""
    gruppen: dict[str, dict[str, str | None]] = {}
    cpv_texte: list[str] = []
    abschnitte: list[str] = []
    for fs in doc.xpath("//fieldset[legend]"):
        name = h.text(h.erstes(fs, "./legend"))
        felder = {}
        zeilen: list[str] = []
        for g in fs.xpath(".//div[contains(@class,'control-group')]"):
            label = (h.text(h.erstes(g, "./label")) or "").rstrip(":").rstrip(" 1)").strip()
            wert = h.text(h.erstes(g, ".//*[contains(@class,'controls')]")) or h.text(g)
            if label:
                felder.setdefault(label, wert)
            if name == "Auftragsgegenstand":
                cpv_texte.append(h.text(g) or "")
            if label and wert and wert != label and name != "Weiterführende Informationen":
                zeilen.append(f"{label}: {wert}")
            elif not label and wert and name != "Weiterführende Informationen":
                zeilen.append(wert)
        if zeilen:
            abschnitte.append("\n".join([name or ""] + zeilen).strip())
        gruppen[name or ""] = felder
        if name == "Fristen":
            gruppen["_fristen_text"] = {"text": h.text(fs)}
    quell_id = gruppen.get("Weiterführende Informationen", {}).get("Bekanntmachungs-ID")
    if not quell_id:
        raise ValueError(f"{kennung}: keine Bekanntmachungs-ID")
    stelle = gruppen.get("Ausschreibende Stelle", {})
    leistung = gruppen.get("Beschreibung der Leistung", {})
    fristen = gruppen.get("Fristen", {})
    titel = h.norm(h.erstes(doc, "//div[@id='projectRoomTitleText']/span/@title")) or leistung.get("Bezeichnung")
    vergabeart = kopf.get("Vergabeart", (None, None))[0]
    ordnung = h.vergabeordnung(kopf.get("VO", (None, None))[0])
    cpv = h.cpv_codes(*cpv_texte)
    angebot = next((v for k, v in fristen.items() if k.startswith("Angebot") or "Angebotsfrist" in k), None)
    teilnahme = next((v for k, v in fristen.items() if "Teilnahme" in k or "Bewerbung" in k), None)
    ort = gruppen.get("Hauptleistungsort", {})
    return h.bekanntmachung(
        rohdaten,
        quelle=kennung,
        quell_id=quell_id,
        quell_url=notice(quell_id),
        abgerufen_am=abgerufen_am,
        bekanntmachungsart=_art_aus_text((vergabeart or "").lower()),
        titel=titel,
        auftraggeber_name=stelle.get("Bezeichnung"),
        auftraggeber=h.Adresse(strasse=stelle.get("Postanschrift"), plz=stelle.get("Postleitzahl"), ort=stelle.get("Ort"), land=stelle.get("Land") or "DE") if stelle.get("Ort") else None,
        referenznummer=kopf.get("Vergabe-Nr.", (None, None))[0],
        verfahrensart=vergabeart,
        verfahrensart_eforms=h.verfahrensart_eforms(vergabeart),
        vergabeordnung=ordnung,
        kurzbeschreibung=leistung.get("Beschreibung"),
        ausfuehrungsorte=[f"PLZ {ort['Postleitzahl']}"] if ort.get("Postleitzahl") else [],
        cpv_codes=cpv,
        angebotsfrist=h.zeitpunkt_de(angebot),
        teilnahmefrist=h.zeitpunkt_de(teilnahme),
        veroeffentlicht_am=veroeffentlicht_am,
        auftragsart=h.auftragsart(leistung.get("Art der Leistung"), cpv),
        volltext="\n\n".join(abschnitte) or None,
        volltext_quelle="seite" if abschnitte else None,
    )


def bekanntmachung_aus_datei(rohdaten: bytes, abgerufen_am: datetime, veroeffentlicht_am: datetime | None = None, **_) -> Bekanntmachung:
    return bekanntmachung_aus_html(rohdaten, abgerufen_am, None, veroeffentlicht_am)
