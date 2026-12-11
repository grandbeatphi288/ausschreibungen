"""Adapter-Familie eVergabe 4.9 Bieterportal (Healy Hudson, Oberfläche ``/evergabe.bieter/eva/supplierportal/<Mandant>``),
Welle 7 (14.11.2026). Instanzen in ``instanzen.EVA``: Deutsche Bahn und Hamburg.

Zugang (Befund 13./14.11.2026, ohne Anmeldung): Die Seite ist eine Angular-App. Sie holt ihre Daten als JSON
von ``<basis>/api/supplier/…`` und schickt dabei das Sitzungs-Cookie und den Header ``__RequestVerificationToken``
mit. Das Token steht als ``auth_token`` in der HTML-Startseite des Mandanten, die jeder Besucher bekommt
(ASP.NET-Fälschungsschutz, keine Anmeldung, kein Konto). Ohne beides antwortet die Schnittstelle mit 401.
Der Nutzer hat das Nachbilden dieser anonymen Sitzung am 14.11.2026 freigegeben.

* Listen ``/api/supplier/project/<art>?cultureName=de-DE&pageIndex=<n>&pageSize=100&sortExpression=publicationDate desc``
  mit ``results`` und ``totalCount``, neueste zuerst. ``public``: offene Verfahren (DB 236, Hamburg 86 am
  13.11.2026), ``award``: Zuschlagsbekanntmachungen (205, 279), ``prior``: Vorinformationen (76, 3). Keine
  GUID steht in zwei Listen.
* Detail ``/api/supplier/subproject/<GUID>/details/<Mandant>`` (offene Verfahren, Vorinformationen) mit CPV-Codes,
  Anschrift des Auftraggebers, Fristen und Laufzeit; ``/api/supplier/subproject/<GUID>/award`` (Zuschläge) mit
  Anschrift, Kontakt und den bezuschlagten Bietern. Die Vergabeart steht dort nur als Schlüssel
  (``Workflow.VOB_DiscretionaryBidding``); ihr Wortlaut kommt aus der Übersetzungstabelle des Mandanten
  ``/api/supplier/language/translation/?language=de-DE.default`` (je Mandant verschieden: dieselbe
  ``PublicBidding`` heißt bei der DB „Offenes Verfahren“, in Hamburg „Öffentliche Ausschreibung“).
* Bekanntmachungstext als PDF: ``/api/supplier/subproject/<GUID>/attachment/contractnotice``, sofern das Detail
  unter ``projectAttachments.publication`` die Datei ``Core.ContractNoticeFileName`` nennt (Begleitdatei,
  Volltext Schritt 2). Bei Zuschlägen antwortet der Pfad mit 401; dort gibt es kein PDF.

Rohdatei = ZIP mit ``liste_<art>.json`` (der Listeneintrag, byte-genauer Ausschnitt der Listenantwort),
``detail.json`` (die Detailantwort, unverändert) und ``uebersetzung.json`` (die Einträge der
Übersetzungstabelle zu den Schlüsseln dieser Bekanntmachung, als Ausschnitt). Feste Zeitstempel machen den
Hash reproduzierbar (wie ``deutsche_evergabe.buendel``).
"""

from __future__ import annotations

import html
import io
import json
import re
import zipfile
from collections.abc import Iterable, Iterator
from datetime import date, datetime

from ausschreibungen.crawler import begleit
from ausschreibungen.crawler import html_hilfen as h
from ausschreibungen.crawler.basis import Modus
from ausschreibungen.crawler.http import AbrufFehler
from ausschreibungen.model.schema import Auftragnehmer, Bekanntmachung, auftragnehmer_liste

ARTEN = {"public": "auftragsbekanntmachung", "award": "vergabebekanntmachung", "prior": "vorinformation"}
SEITENGROESSE = 100
TOKEN = re.compile(rb"auth_token\s*=\s*'([^']+)'")
EINTRAG = re.compile(rb"\{[^{}]*\}")
GUID = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")
ZIP_ZEIT = (2026, 1, 1, 0, 0, 0)
BEKANNTMACHUNG_PDF = "Core.ContractNoticeFileName"
SPRACHE = "de-DE.default"

# Lookup.ProjectType.<X> → Vergabeordnung (EU-Bauvergaben werden zu VOB/A-EU)
ORDNUNG = {
    "VOB": "VOB/A", "VOL": "VOL/A", "VgV": "VgV", "VOF": "VgV", "UVgO": "UVgO", "SektorenVerordnung": "SektVO",
    "ConcessionAward": "KonzVgV", "KonzVgV": "KonzVgV", "VSVgV": "VSVgV",
}
# Lookup.ActivityType.<X> → Auftragsart
AUFTRAGSART = {
    "Construction": "bauleistung", "ConstructionConcession": "bauleistung",
    "ServiceSupplyContract": "lieferung", "SupplyContract": "lieferung",
    "Service": "dienstleistung", "FreelanceService": "dienstleistung", "ArchitectureEngineer": "dienstleistung",
    "ServiceConcession": "dienstleistung", "Maintenance": "dienstleistung", "BuildingAffine": "dienstleistung",
}
# Workflow-Schlüssel mit Teilnahmewettbewerb: die „Einreichungsfrist“ ist die Frist für den Teilnahmeantrag
TEILNAHME = ("WithCompetition", "RestrictedProcedureEU", "WithPublication", "CompetitiveDialog", "InnovationPartnership")


def buendel(art: str, listeneintrag: bytes, detail: bytes, uebersetzung: dict[str, str]) -> bytes:
    puffer = io.BytesIO()
    teile = (
        (f"liste_{art}.json", listeneintrag),
        ("detail.json", detail),
        ("uebersetzung.json", json.dumps(uebersetzung, ensure_ascii=False, sort_keys=True).encode("utf-8")),
    )
    with zipfile.ZipFile(puffer, "w", zipfile.ZIP_DEFLATED) as archiv:
        for name, inhalt in teile:
            info = zipfile.ZipInfo(name, date_time=ZIP_ZEIT)
            info.compress_type = zipfile.ZIP_DEFLATED
            archiv.writestr(info, inhalt)
    return puffer.getvalue()


def entbuendeln(rohdaten: bytes) -> tuple[str, dict, dict, dict[str, str]]:
    with zipfile.ZipFile(io.BytesIO(rohdaten)) as archiv:
        namen = archiv.namelist()
        liste = next(n for n in namen if n.startswith("liste_"))
        art = liste.removeprefix("liste_").removesuffix(".json")
        uebersetzung = json.loads(archiv.read("uebersetzung.json")) if "uebersetzung.json" in namen else {}
        return art, json.loads(archiv.read(liste)), json.loads(archiv.read("detail.json")), uebersetzung


def eintraege_aus_liste(rohdaten: bytes) -> list[tuple[dict, bytes]]:
    """Listenantwort → (Eintrag, byte-genauer Ausschnitt) je Bekanntmachung (Einträge sind flache Objekte)."""
    ergebnis = []
    for m in EINTRAG.finditer(rohdaten):
        daten = json.loads(m.group(0))
        if isinstance(daten, dict) and daten.get("identifier"):
            ergebnis.append((daten, m.group(0)))
    return ergebnis


def flach(daten: object, praefix: str = "") -> dict[str, str]:
    """Verschachtelte Übersetzungstabelle → ``Schlüssel.Pfad`` → Text."""
    ergebnis: dict[str, str] = {}
    if isinstance(daten, dict):
        for k, v in daten.items():
            ergebnis.update(flach(v, f"{praefix}.{k}" if praefix else k))
    elif isinstance(daten, str):
        ergebnis[praefix] = daten
    return ergebnis


def _schluessel(liste: dict, detail: dict) -> list[str]:
    info = detail.get("projectInfo") or detail
    werte = [info.get("awardingType"), info.get("projectType") or liste.get("projectType"), info.get("activityType") or liste.get("activityType")]
    return [w for w in werte if isinstance(w, str) and "." in w]


class EvaBieterportalAdapter(h.ListenAdapter):
    """Je Instanz gesetzt (``instanzen._eva_klasse``): ``kennung``, ``basis`` (``https://<host>/evergabe.bieter``), ``mandant``."""

    datei_endung = "zip"
    basis = ""
    mandant = ""

    def __init__(self, konfiguration, abrufer) -> None:
        super().__init__(konfiguration, abrufer)
        self._token: str | None = None
        self._uebersetzung: dict[str, str] | None = None
        self._listen: dict[str, dict[str, bytes]] = {}

    # --- Adressen ---

    @classmethod
    def startseite_url(cls) -> str:
        return f"{cls.basis}/eva/supplierportal/{cls.mandant}/tabs/home"

    @classmethod
    def liste_url(cls, art: str, seite: int, groesse: int = SEITENGROESSE) -> str:
        return f"{cls.basis}/api/supplier/project/{art}?cultureName=de-DE&pageIndex={seite}&pageSize={groesse}&sortExpression=publicationDate%20desc"

    @classmethod
    def detail_api_url(cls, art: str, guid: str) -> str:
        if art == "award":
            return f"{cls.basis}/api/supplier/subproject/{guid}/award"
        return f"{cls.basis}/api/supplier/subproject/{guid}/details/{cls.mandant}"

    @classmethod
    def detail_url(cls, art: str, guid: str) -> str:
        """Ansicht im Browser (kanonische Quell-URL)."""
        return f"{cls.basis}/eva/supplierportal/{cls.mandant}/subproject/{guid}/{'award' if art == 'award' else 'details'}"

    @classmethod
    def pdf_url(cls, guid: str) -> str:
        return f"{cls.basis}/api/supplier/subproject/{guid}/attachment/contractnotice"

    @classmethod
    def uebersetzung_url(cls) -> str:
        return f"{cls.basis}/api/supplier/language/translation/?language={SPRACHE}"

    # --- anonyme Sitzung ---

    def _sitzung(self) -> str:
        if self._token is None:
            antwort = self.abrufer.get(self.startseite_url())
            h.antwort_pruefen(antwort, "Startseite")
            treffer = TOKEN.search(antwort.content)
            if not treffer:
                raise RuntimeError(f"{self.kennung}: Startseite ohne auth_token ({antwort.url})")
            self._token = treffer.group(1).decode("ascii")
        return self._token

    def _api(self, url: str, was: str):
        for versuch in range(2):
            antwort = self.abrufer.get(url, headers={"Accept": "application/json, text/plain, */*", "__RequestVerificationToken": self._sitzung()})
            if antwort.status_code == 401:
                self._token = None  # Sitzung abgelaufen: einmal neu holen
                continue
            h.antwort_pruefen(antwort, was)
            return antwort
        # keine Umgehung: ohne gültige anonyme Sitzung endet der Lauf (lauf.py fängt AbrufFehler der Liste ab)
        raise AbrufFehler(f"{was}: HTTP 401 auch mit neuer Sitzung ({url})")

    def _texte(self) -> dict[str, str]:
        if self._uebersetzung is None:
            self._uebersetzung = flach(self._api(self.uebersetzung_url(), "Übersetzungstabelle").json())
        return self._uebersetzung

    # --- list ---

    def abschnitte(self) -> Iterable[str | None]:
        return list(ARTEN)

    def seiten(self, abschnitt: str | None, modus: Modus, seit: date | None) -> Iterator[list[h.Eintrag]]:
        art = abschnitt or "public"
        gesehen = 0
        seite = 0
        while True:
            antwort = self._api(self.liste_url(art, seite), f"Liste {art} Seite {seite}")
            gesamt = antwort.json().get("totalCount") or 0
            eintraege = []
            for daten, roh in eintraege_aus_liste(antwort.content):
                self._listen.setdefault(art, {})[daten["identifier"]] = roh
                eintraege.append(h.Eintrag(
                    schluessel=daten["identifier"],
                    veroeffentlicht_am=h.iso_zeitpunkt(daten.get("publicationDate")),
                    daten={"art": art, "liste": roh.decode("utf-8"), "titel": h.norm(daten.get("title"))},
                ))
            if not eintraege:
                return
            yield eintraege
            gesehen += len(eintraege)
            if gesehen >= gesamt:
                return
            seite += 1

    # --- fetch ---

    def detail(self, eintrag: h.Eintrag) -> tuple[bytes, str, str]:
        guid, art = eintrag.quell_id, eintrag.daten["art"]
        liste = eintrag.daten["liste"].encode("utf-8")
        antwort = self._api(self.detail_api_url(art, guid), f"Detail {guid}")
        detail = antwort.json()
        texte = self._texte()
        auszug = {k: texte[k] for k in _schluessel(json.loads(liste), detail) if k in texte}
        return buendel(art, liste, antwort.content, auszug), self.detail_url(art, guid), guid

    def begleitdateien(self, inhalt: bytes, quell_id: str) -> list[bytes]:
        art, _, detail, _ = entbuendeln(inhalt)
        anhaenge = ((detail.get("projectAttachments") or {}).get("publication") or []) if art != "award" else []
        if not any(a.get("fileName") == BEKANNTMACHUNG_PDF for a in anhaenge):
            return []
        antwort = self._api(self.pdf_url(quell_id), f"Bekanntmachungs-PDF {quell_id}")
        if not begleit.ist_pdf(antwort.content):
            raise RuntimeError(f"Bekanntmachungs-PDF {quell_id}: kein PDF ({antwort.headers.get('content-type')})")
        return [antwort.content]

    def einzel_url(self, quell_id: str, version: int | None = None) -> str:
        art = next((a for a, ids in self._listen.items() if quell_id in ids), "public")
        return self.detail_url(art, quell_id)

    def einzel_laden(self, quell_id: str, version: int | None = None) -> tuple[bytes, str]:
        """Golden-Prüfung: die Listen lesen, bis die GUID auftaucht, dann wie im Lauf laden."""
        for art in ARTEN:
            if quell_id not in self._listen.get(art, {}):
                for _ in self.seiten(art, "full", None):
                    if quell_id in self._listen.get(art, {}):
                        break
            roh = self._listen.get(art, {}).get(quell_id)
            if roh is not None:
                inhalt, url, _ = self.detail(h.Eintrag(schluessel=quell_id, daten={"art": art, "liste": roh.decode("utf-8")}))
                return inhalt, url
        raise RuntimeError(f"{quell_id} steht in keiner der Listen {', '.join(ARTEN)} (nicht mehr angezeigt)")

    def gesamtzahl(self) -> tuple[int, str, int]:
        summe = sum(self._api(self.liste_url(art, 0, 1), f"Liste {art}").json().get("totalCount") or 0 for art in ARTEN)
        return summe, "angezeigte Bekanntmachungen der Listen public, award und prior", 0

    # --- parse ---

    @classmethod
    def parse(cls, rohdaten: bytes, abgerufen_am: datetime, quell_url: str, **kwargs) -> Bekanntmachung:
        return bekanntmachung_aus_buendel(rohdaten, abgerufen_am, quell_url, kwargs.get("veroeffentlicht_am"), kennung=cls.kennung, klasse=cls)


def _zeit(wert: str | None) -> datetime | None:
    """Zeitpunkt der Schnittstelle (Europe/Berlin, ohne Zone) auf ganze Sekunden wie in der Ansicht der Plattform
    (die JSON-Werte tragen teils Millisekunden, z. B. ``2026-11-13T17:12:35.893``)."""
    zp = h.iso_zeitpunkt(wert)
    return zp.replace(microsecond=0) if zp else None


def _letzter(schluessel: str | None) -> str | None:
    return schluessel.rsplit(".", 1)[-1] if schluessel else None


def _datum(wert: str | None) -> date | None:
    zp = h.iso_zeitpunkt(wert)
    return zp.date() if zp else None


def _ort(plz: str | None, ort: str | None) -> str | None:
    plz, ort = h.norm(plz), h.norm(ort)
    if plz and ort and plz != ort:
        return f"{plz} {ort}"
    return ort or plz


def bekanntmachung_aus_buendel(rohdaten: bytes, abgerufen_am: datetime, quell_url: str | None = None, veroeffentlicht_am: datetime | None = None, *, kennung: str, klasse: type | None = None) -> Bekanntmachung:
    art, liste, detail, texte = entbuendeln(rohdaten)
    guid = liste["identifier"]
    if not GUID.match(guid):
        raise ValueError(f"{kennung}: ungültige GUID {guid!r}")
    zuschlag = art == "award"
    info = detail if zuschlag else (detail.get("projectInfo") or {})
    stelle = info.get("contractingAuthority") if zuschlag else None
    stelle = stelle if isinstance(stelle, dict) else {}
    schluessel_verfahren = info.get("awardingType") or liste.get("awardingTypeTranslationKey")
    # Wortlaut wie angezeigt: aus der Übersetzungstabelle des Mandanten (DB: „EU: Verhandlungsverfahren mit ÖT“), sonst
    # der allgemeine Wortlaut der Liste („Verhandlungsverfahren mit Teilnahmewettbewerb (EU)“), der auch den eForms-Code liefert
    allgemein = h.norm(liste.get("awardingType")) if art == "public" else None
    verfahren = h.norm(texte.get(schluessel_verfahren or "")) or allgemein
    if info.get("isAwardingTypeEU") is not None:
        eu = bool(info["isAwardingTypeEU"])
    elif schluessel_verfahren:
        eu = schluessel_verfahren.endswith("EU") or "WithPublication" in schluessel_verfahren
    else:
        eu = None
    ordnung = ORDNUNG.get(_letzter(info.get("projectType") or liste.get("projectType")) or "", None)
    if ordnung is None and (info.get("projectType") or liste.get("projectType")):
        ordnung = "sonstige"
    if ordnung == "VOB/A" and eu:
        ordnung = "VOB/A-EU"
    cpv = h.cpv_codes(*(c.get("code") for c in info.get("classifications") or [] if c.get("classificationSystemKey") == "CPV2008"))
    aktivitaet = _letzter(info.get("activityType") or liste.get("activityTypeEnum") or liste.get("activityType"))
    frist = _zeit(info.get("deadline") or liste.get("biddingPeriod")) if art == "public" else None
    teilnahme = None
    if frist and schluessel_verfahren and any(t in schluessel_verfahren for t in TEILNAHME):
        frist, teilnahme = None, frist
    if zuschlag:
        adresse = h.Adresse(strasse=h.norm(stelle.get("street")), plz=h.norm(stelle.get("zipCode")), ort=h.norm(stelle.get("city")), land="DE") if stelle.get("city") else None
        kontakt = h.kontakt(telefon=stelle.get("phone"), email=stelle.get("email"))
        name = h.norm(stelle.get("name")) or h.norm(liste.get("contractingAuthority"))
    else:
        adresse = h.Adresse(strasse=h.norm(info.get("contractingAuthorityStreet")), plz=h.norm(info.get("contractingAuthorityZipCode")), ort=h.norm(info.get("contractingAuthorityCity")), land="DE") if info.get("contractingAuthorityCity") else None
        kontakt = None
        name = h.norm(info.get("contractingAuthority")) or h.norm(liste.get("contractingAuthority"))
    ort = _ort(info.get("placeOfDeliveryZipCode") or liste.get("placeOfDeliveryZipCode"), info.get("placeOfDelivery") or liste.get("placeOfDelivery"))
    beschreibung = (info.get("info") or liste.get("info") or "").replace("\r\n", "\n").strip() or None
    url = quell_url or (klasse.detail_url(art, guid) if klasse is not None else None)
    # Bezuschlagte Bieter (10.12.2026): die Zuschlags-Detailantwort nennt sie in ``awardedSuppliers`` (Name, Straße, PLZ, Ort), die
    # Liste als Namen (HTML-kodiert: „K&amp;K“). Befund: 582 Vergaben von Hamburg, DB und Fürstenfeldbruck ohne Auftragnehmer, und
    # die 1.634 Zuschlagsmeldungen dieser Portale beim Datenservice und service.bund („…/awardnotice?lot=“) nennen keinen; einen
    # Wert liefert keine der beiden Antworten.
    gewinner = [a for a in (detail.get("awardedSuppliers") or []) if isinstance(a, dict)] if zuschlag else []
    if zuschlag and not gewinner:
        gewinner = [{"name": n} for n in liste.get("awardedSuppliers") or [] if isinstance(n, str)]
    auftragnehmer = auftragnehmer_liste([
        Auftragnehmer(name=html.unescape(g["name"]), plz=h.norm(g.get("zipCode")), ort=h.norm(g.get("city")), land="DE" if g.get("zipCode") or g.get("city") else None)
        for g in gewinner if h.norm(g.get("name"))
    ])
    return h.bekanntmachung(
        rohdaten,
        quelle=kennung,
        quell_id=guid,
        quell_url=url,
        abgerufen_am=abgerufen_am,
        bekanntmachungsart=ARTEN.get(art, "auftragsbekanntmachung"),
        titel=h.norm(info.get("title") or liste.get("title")),
        auftraggeber_name=name,
        auftraggeber=adresse,
        kontakt=kontakt,
        eu=eu,
        referenznummer=h.norm(info.get("projectNumber") or liste.get("projectNumber")),
        verfahrensart=verfahren,
        verfahrensart_eforms=h.verfahrensart_eforms(allgemein) or h.verfahrensart_eforms(verfahren),
        vergabeordnung=ordnung,
        ausfuehrungsorte=[ort] if ort else [],
        kurzbeschreibung=beschreibung,
        cpv_codes=cpv,
        angebotsfrist=frist,
        teilnahmefrist=teilnahme,
        bindefrist=_datum(info.get("bindingPeriod")),
        ausfuehrungsbeginn=_datum(info.get("validityPeriodBegin")),
        ausfuehrungsende=_datum(info.get("validityPeriodEnd")),
        veroeffentlicht_am=_zeit(info.get("publicationDate") or liste.get("publicationDate")) or veroeffentlicht_am,
        auftragsart=AUFTRAGSART.get(aktivitaet or "") or h.auftragsart(None, cpv),
        auftragnehmer=auftragnehmer,
    )


def bekanntmachung_aus_datei(rohdaten: bytes, abgerufen_am: datetime, veroeffentlicht_am: datetime | None = None, *, kennung: str, klasse: type | None = None, **_) -> Bekanntmachung:
    return bekanntmachung_aus_buendel(rohdaten, abgerufen_am, None, veroeffentlicht_am, kennung=kennung, klasse=klasse)
