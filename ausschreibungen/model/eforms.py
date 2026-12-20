"""Abbildung einer eForms-DE-Bekanntmachung (UBL-XML) auf das Modell ``Bekanntmachung``.

Reine Funktion, offline testbar (tests/fixtures/doe/*.xml). Grundlage sind die eForms-Dokumente
des Datenservice Öffentlicher Einkauf (``/api/notices/{id}?format=eforms`` bzw. der Tagesexport
``/api/notice-exports?pubDay=…&format=eforms.zip``). Die eForms-Geschäftsbegriffe (BT) stehen
als Kommentar an den Zugriffen; die Zuordnung zu den Modellfeldern ist in GOAL.md Abschnitt 5
dokumentiert.

Beobachtungen an den aufgezeichneten Fixtures (8.11.2026):

* Wurzelelement ist ContractNotice, PriorInformationNotice oder ContractAwardNotice.
* **Berichtigung** (Entscheidung 9.11.2026, GOAL.md Abschnitt 14): eine Bekanntmachung ist eine
  Berichtigung genau dann, wenn sie eForms-Änderungsangaben trägt (BT-758
  ``efbc:ChangedNoticeIdentifier`` nennt die geänderte Bekanntmachung, BT-140 ``ReasonCode`` den
  Grund; Hülle ``efac:Changes`` im SDK ≥ 1, ``efac:Change`` ohne Hülle im eforms-sdk-0.1, siehe
  ``aenderung``) oder den Typcode ``corr``. Befund an 2.829 Rohdateien vom 1. bis 5.11.2026:
  484 Berichtigungen (17,1 %), davon 427 eigenständige Änderungsbekanntmachungen mit neuer
  Notice-ID, ``VersionID`` 01 und Verweis ``<notice-id>-01`` auf das Original (Original-Nr. =
  Notice-ID ohne Versionssuffix) sowie 57 neue Fassungen derselben Notice-ID, deren Verweis nur
  die Vorfassung nennt (``1``; Original-Nr. = eigene Notice-ID; 43 davon Übernahmen aus
  service.bund.de). ``cbc:VersionID`` > 01 ohne Änderungsangaben (34 Dateien) ist eine neue
  Fassung derselben Art, keine Berichtigung; die Fassung steht im Feld ``version``. Ältere
  Fassungen sind über den Einzelabruf meist nicht mehr erreichbar (404), nur über den
  Tagesexport des jeweiligen Tages.
* **Teilnahmefrist** (BT-1311, ``cac:ParticipationRequestReceptionPeriod``) steht bei Verfahren
  mit Teilnahmewettbewerb anstelle der Angebotsfrist; das Modell nimmt wie bei der Angebotsfrist
  die früheste über alle Lose.
* Die nationale Rechtsgrundlage (BT-01) steht in ProcurementLegislationDocumentReference/ID
  (``vgv``, ``vob-a-eu`` …); ``cbc:RegulatoryDomain`` nennt die EU-Richtlinie.
* Angebotsfrist (BT-131), Unterlagen-URL (BT-15), Bindefrist (BT-98, Dauer in Tagen) und
  Eröffnungstermin (BT-132) stehen je Los; das Modell nimmt die früheste Frist über alle Lose.
"""

from __future__ import annotations

import calendar
import hashlib
import re
from datetime import date, datetime, timedelta, timezone
from typing import Any
from zoneinfo import ZoneInfo

from lxml import etree

from ausschreibungen.model.aufhebung import aus_ergebniscodes
from ausschreibungen.model.eu_status import EU_VERGABEORDNUNGEN
from ausschreibungen.model.schema import (
    AUFTRAGSWERT_MINDEST,
    Adresse,
    Auftragnehmer,
    Bekanntmachung,
    Kontakt,
    Los,
    VerfahrensartEforms,
    _AN_OEFFENTLICH,
    _AN_RF_WORT,
    auftragnehmer_liste,
    auftragswert_aus_auftragnehmern,
    ist_behoerde_ohne_rechtsform,
    ist_pruefstelle,
    ohne_auftraggeber,
)

NS = {
    "cbc": "urn:oasis:names:specification:ubl:schema:xsd:CommonBasicComponents-2",
    "cac": "urn:oasis:names:specification:ubl:schema:xsd:CommonAggregateComponents-2",
    "ext": "urn:oasis:names:specification:ubl:schema:xsd:CommonExtensionComponents-2",
    "efac": "http://data.europa.eu/p27/eforms-ubl-extension-aggregate-components/1",
    "efbc": "http://data.europa.eu/p27/eforms-ubl-extension-basic-components/1",
    "efext": "http://data.europa.eu/p27/eforms-ubl-extensions/1",
}

WURZELN = {"ContractNotice", "PriorInformationNotice", "ContractAwardNotice"}

SPRACHEN_3_ZU_2 = {"DEU": "de", "ENG": "en", "FRA": "fr", "NLD": "nl", "POL": "pl", "CES": "cs", "DAN": "da",
                    # 19.12.2026: übrige Amtssprachen; unbekannte fielen auf „de“ zurück (spanische TED-Dateien galten als deutsch)
                    "BUL": "bg", "ELL": "el", "EST": "et", "FIN": "fi", "GLE": "ga", "HRV": "hr", "HUN": "hu", "ITA": "it", "LAV": "lv", "LIT": "lt",
                    "MLT": "mt", "POR": "pt", "RON": "ro", "SLK": "sk", "SLV": "sl", "SPA": "es", "SWE": "sv", "NOR": "no", "ISL": "is"}
LAENDER_3_ZU_2 = {"DEU": "DE", "AUT": "AT", "CHE": "CH", "NLD": "NL", "FRA": "FR", "POL": "PL", "BEL": "BE", "LUX": "LU", "CZE": "CZ", "DNK": "DK",
                   # 19.12.2026: übrige EU- und EWR-Staaten und häufige Drittstaaten; unbekannte galten als Deutschland
                   "BGR": "BG", "GRC": "GR", "EST": "EE", "FIN": "FI", "IRL": "IE", "HRV": "HR", "HUN": "HU", "ITA": "IT", "LVA": "LV", "LTU": "LT",
                   "MLT": "MT", "PRT": "PT", "ROU": "RO", "SVK": "SK", "SVN": "SI", "ESP": "ES", "SWE": "SE", "CYP": "CY", "NOR": "NO", "ISL": "IS",
                   "LIE": "LI", "GBR": "GB", "USA": "US", "TUR": "TR", "UKR": "UA", "SRB": "RS"}
AUFTRAGSART = {"supplies": "lieferung", "services": "dienstleistung", "works": "bauleistung"}
VERGABEORDNUNG = {
    "vgv": "VgV", "uvgo": "UVgO", "vob-a": "VOB/A", "vob-a-eu": "VOB/A-EU", "vol-a": "VOL/A",
    "sektvo": "SektVO", "konzvgv": "KonzVgV", "vsvgv": "VSVgV",
    # Kurzformen aus RegulatoryDomain der Unterschwellen-Übernahmen (de-vob, de-uvgo, de-vol)
    "vob": "VOB/A", "vol": "VOL/A",
}
VERFAHREN_TEXT = {
    "open": "Offenes Verfahren",
    "restricted": "Nichtoffenes Verfahren",
    "neg-w-call": "Verhandlungsverfahren mit Teilnahmewettbewerb",
    "neg-wo-call": "Verhandlungsverfahren ohne Teilnahmewettbewerb",
    "comp-dial": "Wettbewerblicher Dialog",
    "innovation": "Innovationspartnerschaft",
    "comp-tend": "Verhandlungsvergabe",
    "oth-single": "Sonstiges einstufiges Verfahren",
    "oth-mult": "Sonstiges mehrstufiges Verfahren",
    # nationale Codes unterhalb der Schwelle (eforms-sdk-0.1 der Übernahmen aus service.bund.de);
    # nur de-open ist in den Fixtures belegt, die übrigen sind Annahmen nach UVgO/VOB/A.
    "de-open": "Öffentliche Ausschreibung",
    "de-restricted": "Beschränkte Ausschreibung mit Teilnahmewettbewerb",
    "de-restricted-wo-call": "Beschränkte Ausschreibung ohne Teilnahmewettbewerb",
    "de-neg": "Verhandlungsvergabe / Freihändige Vergabe",
}
VERFAHREN_CODES = set(VerfahrensartEforms.__args__)  # type: ignore[attr-defined]

CPV_TRENNER = re.compile(r"[\s,;]+")
DATUM_MUSTER = re.compile(r"^(\d{4}-\d{2}-\d{2})(Z|[+-]\d{2}:\d{2})?$")
ZEIT_MUSTER = re.compile(r"^(\d{2}:\d{2}:\d{2})(\.\d+)?(Z|[+-]\d{2}:\d{2})?$")
BERLIN = ZoneInfo("Europe/Berlin")
DEUTSCHE_OFFSETS = frozenset({"+01:00", "+02:00"})  # MEZ/MESZ: Uhrzeit gilt als deutsche Ortszeit, wenn der Offset nicht zum Tag passt


def inhalts_hash(rohdaten: bytes) -> str:
    return hashlib.sha256(rohdaten).hexdigest()


def _lokal(tag: str) -> str:
    return tag.split("}", 1)[1] if "}" in tag else tag


def _t(element: etree._Element | None, pfad: str) -> str | None:
    if element is None:
        return None
    treffer = element.xpath(pfad, namespaces=NS)
    if not treffer:
        return None
    wert = treffer[0] if isinstance(treffer[0], str) else treffer[0].text
    wert = (wert or "").strip()
    return wert or None


def _alle(element: etree._Element | None, pfad: str) -> list[str]:
    if element is None:
        return []
    ergebnis = []
    for e in element.xpath(pfad, namespaces=NS):
        wert = (e if isinstance(e, str) else e.text or "").strip()
        if wert:
            ergebnis.append(wert)
    return ergebnis


# --- Volltext ------------------------------------------------------------------------------------

# Blattelemente ohne Lesetext: Kennungen, Codes, Datums-/Zeitangaben, Wahrheitswerte, Zahlen,
# Rechtsgrundlage (``32014L0024``), Dokumentart (``non-restricted-document``); Adressen (URI) stehen
# in den Feldern und in der Organisationszeile.
CODEWORT = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)+")
_KEIN_TEXT_ENDUNGEN = ("ID", "Code", "Date", "Time", "Indicator", "Numeric", "Quantity", "Percent", "RegulatoryDomain", "DocumentType", "URI")


def _texte(element: etree._Element, nur_deutsch: bool, mit_ziffern: bool = False, ausser: frozenset[str] = frozenset()) -> list[str]:
    """Lesbare Blatt-Texte eines Teilbaums in Dokumentreihenfolge; ``ausser``: lokale Namen von
    Teilbäumen, die ein eigener Abschnitt sind."""
    return _texte_kinder(list(element), nur_deutsch, mit_ziffern, ausser)


def _texte_kinder(kinder: list, nur_deutsch: bool, mit_ziffern: bool = False, ausser: frozenset[str] = frozenset()) -> list[str]:
    ergebnis: list[str] = []
    for kind in kinder:
        if not isinstance(kind.tag, str):
            continue
        name = _lokal(kind.tag)
        if name in ausser or name == "UBLExtensions":
            continue
        if len(kind):
            ergebnis += _texte(kind, nur_deutsch, mit_ziffern, ausser)
            continue
        wert = " ".join((kind.text or "").split())
        if not wert or kind.get("listName") or wert.lower() in ("true", "false"):
            continue
        if name.endswith(_KEIN_TEXT_ENDUNGEN) and not (mit_ziffern and name.endswith("URI")):
            continue
        if not mit_ziffern and not any(z.isalpha() for z in wert):
            continue
        if CODEWORT.fullmatch(wert):  # Codewerte ohne listName, z. B. „buyer-categories“
            continue
        sprache = (kind.get("languageID") or "").upper()
        if nur_deutsch and sprache and sprache != "DEU":
            continue
        ergebnis.append(wert)
    return ergebnis


# Reihenfolge für Leser (Datenprüfung 26.11.2026, Schritt 4): UBL ordnet Bedingungen (Ausschlussgründe, Rechtsbehelf)
# und Verfahren vor den Auftrag; rund 2.000 Volltexte begannen so mit §§ 123/124 GWB oder § 160 GWB.
# Je Teil (Bekanntmachung, Los): Auftrag → Verfahren → Bedingungen → Übriges; Rechtsbehelf aller Teile am Schluss.
TEIL_REIHENFOLGE = ("ProcurementProject", "TenderingProcess", "TenderingTerms")
RECHTSBEHELF = "AppealTerms"


def _teil_texte(element: etree._Element, nur_deutsch: bool, ausser: frozenset[str]) -> list[tuple[str, list[str]]]:
    """Texte eines Teils (Wurzel oder Los) nach ``TEIL_REIHENFOLGE`` gruppiert, ohne Rechtsbehelf; (Name, Zeilen)."""
    kinder = [k for k in element if isinstance(k.tag, str) and _lokal(k.tag) not in ausser and _lokal(k.tag) != "UBLExtensions"]
    ohne = ausser | {RECHTSBEHELF}
    gruppen = []
    for name in TEIL_REIHENFOLGE:
        gruppen.append((name, _texte_kinder([k for k in kinder if _lokal(k.tag) == name], nur_deutsch, ausser=ohne)))
    gruppen.append(("", _texte_kinder([k for k in kinder if _lokal(k.tag) not in TEIL_REIHENFOLGE], nur_deutsch, ausser=ohne)))
    return gruppen


def eforms_abschnitte(wurzel: etree._Element) -> list[tuple[str, list[str]]]:
    """Abschnitte (Überschrift, Zeilen) des eForms-Volltexts in Lesereihenfolge: Auftrag (Titel, Beschreibung),
    Verfahren, Bedingungen, weitere Angaben, je Los ein Abschnitt (Auftrag des Loses zuerst), Änderungen, Ergebnis,
    Rechtsbehelf, Organisationen. Jede Zeile nur einmal (der Titel wiederholt sich in den Losen)."""
    nur_deutsch = bool(wurzel.xpath(".//*[@languageID='DEU']"))
    gesehen: set[str] = set()
    abschnitte: list[tuple[str, list[str]]] = []

    def abschnitt(ueberschrift: str, zeilen: list[str]) -> None:
        neu = []
        for zeile in zeilen:
            if zeile not in gesehen:
                gesehen.add(zeile)
                neu.append(zeile)
        if neu:
            abschnitte.append((ueberschrift, neu))

    ueberschriften = {"ProcurementProject": "Auftrag", "TenderingProcess": "Verfahren", "TenderingTerms": "Bedingungen", "": "Weitere Angaben"}
    for name, zeilen in _teil_texte(wurzel, nur_deutsch, frozenset({"ProcurementProjectLot"})):
        abschnitt(ueberschriften[name], zeilen)
    lose = wurzel.xpath("cac:ProcurementProjectLot", namespaces=NS)
    for los in lose:
        abschnitt(f"Los {_t(los, 'cbc:ID') or ''}".strip(), [z for _, zeilen in _teil_texte(los, nur_deutsch, frozenset()) for z in zeilen])
    erweiterung = wurzel.xpath("ext:UBLExtensions//*[local-name()='EformsExtension']", namespaces=NS)
    if erweiterung:
        for name, ueberschrift in (("Changes", "Änderungen"), ("NoticeResult", "Ergebnis")):
            for teil in erweiterung[0].xpath(f"*[local-name()='{name}']"):
                abschnitt(ueberschrift, _texte(teil, nur_deutsch))
    rechtsbehelf = []
    for teil in [wurzel, *lose]:
        for element in teil.xpath(f"cac:TenderingTerms/cac:{RECHTSBEHELF}", namespaces=NS):
            rechtsbehelf += _texte(element, nur_deutsch)
    abschnitt("Rechtsbehelf", rechtsbehelf)
    if erweiterung:
        organisationen = [
            ", ".join(_texte(org, nur_deutsch, mit_ziffern=True))
            for org in erweiterung[0].xpath("*[local-name()='Organizations']/*[local-name()='Organization']")
        ]
        abschnitt("Organisationen", [o for o in organisationen if o])
    return abschnitte


def volltext_aus_eforms(wurzel: etree._Element) -> str | None:
    """Lesbarer Volltext einer eForms-Bekanntmachung (Abschnitte aus ``eforms_abschnitte``; der erste ohne
    Überschrift, damit der Text mit dem Titel beginnt). Codes, Kennungen, Datumsangaben und Wahrheitswerte stehen
    in den Feldern, nicht im Volltext; bei mehrsprachigen Bekanntmachungen zählt nur der deutsche Text."""
    abschnitte = eforms_abschnitte(wurzel)
    return "\n\n".join("\n".join(([u] if i else []) + z) for i, (u, z) in enumerate(abschnitte)) or None


def volltext_html_aus_eforms(wurzel: etree._Element) -> str | None:
    """Anzeigefassung des eForms-Volltexts: je Abschnitt eine Überschrift und ein Absatz; dieselben Elemente wie
    ``importer/pdf_struktur.als_html`` (h4, p, br), jedes Textstück maskiert."""
    from html import escape

    abschnitte = eforms_abschnitte(wurzel)
    return "\n".join(f"<h4>{escape(u)}</h4>\n<p>" + "<br>".join(escape(z) for z in zeilen) + "</p>" for u, zeilen in abschnitte) or None


def zeitpunkt(datum: str | None, zeit: str | None = None) -> datetime | None:
    """Kombiniert eForms-Datum (``2026-12-08+01:00``) und -Zeit (``10:00:00+01:00``) zu einem
    zeitzonenbehafteten Zeitpunkt. Ohne Zeit gilt 00:00 Uhr; ohne Offset UTC."""
    if not datum:
        return None
    m = DATUM_MUSTER.match(datum.strip())
    if not m:
        return None
    tag, offset = m.group(1), m.group(2) or ""
    uhr, bruch = "00:00:00", ""
    if zeit:
        mz = ZEIT_MUSTER.match(zeit.strip())
        if mz:
            uhr, bruch = mz.group(1), (mz.group(2) or "")[:7]
            offset = mz.group(3) or offset
    offset = "+00:00" if offset in ("", "Z") else offset
    zp = datetime.fromisoformat(f"{tag}T{uhr}{bruch}{offset}")
    if offset in DEUTSCHE_OFFSETS:
        # Manche Vergabeplattformen schreiben die Uhrzeit mit dem Offset des Veröffentlichungstags (Sommerzeit) zu einem
        # Datum in der Winterzeit: „EndDate 2026-11-13+01:00“, „EndTime 09:00:00+02:00“ meint 09:00 Uhr deutscher Zeit
        # (deutsche-evergabe zeigt 09:00; Befund 28.11.2026, 13 von 1.224 Paaren mit doe um eine Stunde versetzt).
        lokal = datetime.fromisoformat(f"{tag}T{uhr}{bruch}").replace(tzinfo=BERLIN)
        if lokal.utcoffset() != zp.utcoffset():
            return lokal
    return zp


# e-VA-Bieterportale (CoinDMS): *.e-va.eu und die Charité unter eigener Adresse
EVA_ADRESSE = re.compile(r"^https?://(?:[a-z0-9-]+\.)*(?:e-va\.eu|vergabeplattform\.charite\.de)(?:[/:?]|$)", re.IGNORECASE)


def eva_doppelt_umgerechnet(wurzel: etree._Element) -> bool:
    """Unterschwellige Meldungen der e-VA-Portale (``eforms-sdk-0.1``, numerische DÖE-ID): Der Export hält die Ortszeit für
    UTC und rechnet sie noch einmal in deutsche Zeit um. Befund 28.11.2026: alle 12 gleich datierten Paare mit DFG und
    Charité eine Stunde zu spät, alle Meldungen derselben Portale im Format ``eforms-de`` minutengenau gleich."""
    if not (_t(wurzel, "cbc:CustomizationID") or "").startswith("eforms-sdk-0.1"):
        return False
    return any(EVA_ADRESSE.match((u or "").strip()) for u in wurzel.xpath("//cac:CallForTendersDocumentReference//cbc:URI/text()", namespaces=NS))


def eva_ortszeit(zp: datetime | None) -> datetime | None:
    """Nimmt die doppelte Umrechnung zurück: 13:00+01:00 → 12:00 deutscher Zeit, im Sommer 12:00+02:00 → 10:00."""
    return zp.astimezone(timezone.utc).replace(tzinfo=BERLIN) if zp else None


def datum(wert: str | None) -> date | None:
    zp = zeitpunkt(wert)
    return zp.date() if zp else None


def _gueltiger_nuts(code: str | None) -> str | None:
    """NUTS-Code, wie das Modell ihn prüft, oder None: Freitext statt Code in der Quelle (Befund
    10.11.2026: „UNTRANSLATED VALUE (Lutherschule Turnhalle …)“ im Los kostete den ganzen Datensatz)
    bleibt leer; die Rohdatei behält ihn (Invariante 6)."""
    if not code:
        return None
    from ausschreibungen.model.schema import _nuts_pruefen

    try:
        return _nuts_pruefen(code)
    except ValueError:
        return None


def _monate_addieren(d: date, monate: int) -> date:
    monat_index = d.month - 1 + monate
    jahr = d.year + monat_index // 12
    monat = monat_index % 12 + 1
    tag = min(d.day, calendar.monthrange(jahr, monat)[1])
    return date(jahr, monat, tag)


PLZ_HOECHSTENS = 16  # Spalte auftraggeber_plz
FUENFSTELLIG = re.compile(r"(?<!\d)\d{5}(?!\d)")


def postleitzahl(wert: str | None) -> str | None:
    """Inhalt von PostalZone, wie die Quelle ihn liefert, solange er in die Spalte passt (höchstens 16 Zeichen; auch
    Ortsnamen wie „Neuendettelsau“ bleiben, so steht es im Golden-Set). Längere Werte (Befund 18.11.2026: doe 57ac7eec…
    mit dem Namen der Einrichtung) geben ihre fünfstellige Zahl ab, sonst bleibt das Feld leer."""
    if not wert or len(wert) <= PLZ_HOECHSTENS:
        return wert or None
    m = FUENFSTELLIG.search(wert)
    return m.group(0) if m else None


def _adresse(element: etree._Element | None) -> Adresse | None:
    if element is None:
        return None
    land = _t(element, "cac:Country/cbc:IdentificationCode")
    adresse = Adresse(
        strasse=_t(element, "cbc:StreetName"),
        plz=postleitzahl(_t(element, "cbc:PostalZone")),
        ort=_t(element, "cbc:CityName"),
        land=LAENDER_3_ZU_2.get(land or "", land if land and len(land) == 2 else None),
    )
    return adresse if any(adresse.model_dump().values()) else None


def _betrag(el: etree._Element | None) -> float | None:
    if el is None or not (el.text or "").strip() or (el.get("currencyID") or "EUR") != "EUR":
        return None
    try:
        wert = float(el.text.strip())
    except ValueError:
        return None
    return wert if wert > 0 else None


def auftragnehmer_aus_eforms(wurzel: etree._Element, firmen: dict[str, etree._Element], mehrere_lose: bool) -> list[Auftragnehmer]:
    """Gewinner (07.12.2026): Ergebnis des Loses mit „selec-w“ (BT-142) → Angebot (LotTender) → Bieter (TenderingParty) →
    Organisation (BT-500, Name und Anschrift); Wert des Angebots (BT-720). Ohne Ergebniscode gelten die Angebote der
    geschlossenen Verträge (SettledContract). Ein Unternehmen je Los nur einmal."""
    ergebnis = wurzel.xpath(".//efac:NoticeResult", namespaces=NS)
    if not ergebnis:
        return []
    nr = ergebnis[0]
    parteien = {_t(p, "cbc:ID"): [x.strip() for x in p.xpath("efac:Tenderer/cbc:ID/text()", namespaces=NS)] for p in nr.xpath("efac:TenderingParty", namespaces=NS)}
    angebote = {
        _t(a, "cbc:ID"): (_t(a, "efac:TenderingParty/cbc:ID"), _t(a, "efac:TenderLot/cbc:ID"), _betrag(next(iter(a.xpath("cac:LegalMonetaryTotal/cbc:PayableAmount", namespaces=NS)), None)))
        for a in nr.xpath("efac:LotTender", namespaces=NS)
    }
    gewinner: list[str] = []
    ergebnisse = nr.xpath("efac:LotResult", namespaces=NS)
    if any(_t(r, "cbc:TenderResultCode") for r in ergebnisse):
        for r in ergebnisse:
            if _t(r, "cbc:TenderResultCode") == "selec-w":
                gewinner += [x.strip() for x in r.xpath("efac:LotTender/cbc:ID/text()", namespaces=NS)]
    else:
        gewinner = [x.strip() for x in nr.xpath("efac:SettledContract/efac:LotTender/cbc:ID/text()", namespaces=NS)]
    aus: list[Auftragnehmer] = []
    gesehen: set[tuple[str, str | None]] = set()
    for angebot in dict.fromkeys(gewinner):
        partei, los, wert = angebote.get(angebot, (None, None, None))
        for org in parteien.get(partei, []):
            firma = firmen.get(org)
            name = _t(firma, "cac:PartyName/cbc:Name") or _t(firma, "cac:PartyLegalEntity/cbc:RegistrationName") if firma is not None else None
            if not name or (name, los) in gesehen:
                continue
            gesehen.add((name, los))
            adresse = _adresse(next(iter(firma.xpath("cac:PostalAddress", namespaces=NS)), None)) or Adresse()
            aus.append(Auftragnehmer(name=name, plz=adresse.plz, ort=adresse.ort, land=adresse.land, los_nr=los if mehrere_lose else None,
                                     wert=wert if len(parteien.get(partei, [])) == 1 else None))
    return auftragnehmer_liste(aus)


def _kontakt(company: etree._Element | None) -> Kontakt | None:
    if company is None:
        return None
    email = _t(company, "cac:Contact/cbc:ElectronicMail")
    if email and "@" not in email:
        email = None
    kontakt = Kontakt(
        name=_t(company, "cac:Contact/cbc:Name"),
        telefon=_t(company, "cac:Contact/cbc:Telephone"),
        email=email,
        url=_t(company, "cbc:WebsiteURI"),
    )
    return kontakt if any(kontakt.model_dump().values()) else None


def _ort_text(adresse: etree._Element | None, beschreibung: str | None) -> str | None:
    if adresse is not None:
        teile = [_t(adresse, "cbc:StreetName"), _t(adresse, "cbc:PostalZone"), _t(adresse, "cbc:CityName")]
        text = ", ".join(t for t in teile if t)
        if text:
            return text
        region = _t(adresse, "cbc:Region")
        if region == "anyw":
            return beschreibung or "ohne Ortsangabe"
    return beschreibung


def bekanntmachungsart_aus_code(code: str | None, liste: str | None, hat_aenderung: bool = False) -> str:
    """Bekanntmachungsart aus eForms-Typcode (BT-02), Codeliste und Änderungsblock. Eine
    Versionsnummer > 1 allein macht keine Berichtigung (Entscheidung 9.11.2026)."""
    if hat_aenderung or (code or "").startswith("corr"):
        return "berichtigung"
    code = code or ""
    if code.startswith("pin-cfc"):
        return "auftragsbekanntmachung"
    # 19.12.2026: vorherige Marktkonsultation (``pmc``, Liste ``consultation``) kündigt an und fordert keine Angebote; galt bisher
    # als Auftragsbekanntmachung (TED 858902-2026, Universitätsklinikum Münster)
    if liste in ("planning", "consultation") or code.startswith("pin") or code == "pmc":
        return "vorinformation"
    if liste == "result" or code.startswith("can") or code.startswith("veat"):
        return "vergabebekanntmachung"
    return "auftragsbekanntmachung"


VERSIONSSUFFIX = re.compile(r"^(?P<id>.+)-(?P<version>\d{1,2})$")


def aenderung(wurzel: etree._Element) -> tuple[bool, str | None, str | None]:
    """Änderungsangaben in den UBL-Erweiterungen, in beiden vorkommenden Formen:
    (vorhanden, ChangedNoticeIdentifier BT-758, ReasonCode BT-140).

    * eForms-SDK ≥ 1: Hülle ``efac:Changes`` mit ``efbc:ChangedNoticeIdentifier``, ``efac:Change``
      und ``efac:ChangeReason/cbc:ReasonCode``.
    * eforms-sdk-0.1 (Übernahmen aus service.bund.de, einzelne Plattformen): kein ``efac:Changes``,
      sondern ``efac:Change`` direkt unter ``efext:EformsExtension`` mit ``efbc:ChangedNoticeIdentifier``
      und ``efac:ChangeReason/efbc:ReasonCode`` (Codes im efbc-Namensraum).
    """
    block = wurzel.xpath(".//efac:Changes | .//efext:EformsExtension/efac:Change", namespaces=NS)
    ident = wurzel.xpath(".//efbc:ChangedNoticeIdentifier", namespaces=NS)
    if not block and not ident:
        return False, None, None
    verweis = (ident[0].text or "").strip() if ident else None
    grund = _t(wurzel, ".//efac:ChangeReason/*[local-name()='ReasonCode']")
    return True, verweis or None, grund


def original_nr_aus_verweis(verweis: str | None, notice_id: str) -> str:
    """Quell-ID der berichtigten Bekanntmachung aus BT-758: ``<notice-id>-<version>`` → Notice-ID
    ohne Versionssuffix; nur eine Zahl (Fassung derselben Bekanntmachung) oder leer → eigene ID."""
    if not verweis or verweis.isdigit():
        return notice_id
    m = VERSIONSSUFFIX.match(verweis)
    return m.group("id") if m else verweis


def geaenderte_bekanntmachung(rohdaten: bytes) -> tuple[str, int | None] | None:
    """(Quell-ID, Version) der Bekanntmachung, die diese Änderungsmeldung laut BT-758 (ChangedNoticeIdentifier)
    ändert; None ohne Änderungsblock, ohne Verweis oder bei unlesbarer Datei. Grundlage für den Auftraggeber
    von Änderungsmeldungen ohne Organisations-Liste (``auftraggeber_des_originals``, Befund 11.12.2026)."""
    try:
        wurzel = etree.fromstring(rohdaten)
    except etree.XMLSyntaxError:
        return None
    if _lokal(wurzel.tag) not in WURZELN:
        return None
    hat_aenderung, verweis, _ = aenderung(wurzel)
    if not hat_aenderung or not verweis or verweis.isdigit():
        return None
    m = VERSIONSSUFFIX.match(verweis)
    return (m.group("id"), int(m.group("version"))) if m else (verweis, None)


def ist_eforms(rohdaten: bytes) -> bool:
    kopf = rohdaten[:600].lstrip()
    return kopf.startswith(b"<") and any(w.encode() in kopf for w in WURZELN)


def kennung_und_version(rohdaten: bytes) -> tuple[str, int]:
    """Notice-ID und Versionsnummer aus einer eForms-Datei (für Ablage und Status, ohne Vollparse)."""
    wurzel = etree.fromstring(rohdaten)
    notice_id = _t(wurzel, "cbc:ID[@schemeName='notice-id']") or _t(wurzel, "cbc:ID")
    version = _t(wurzel, "cbc:VersionID") or "1"
    return notice_id or "", int(version)


def _eu_weit(wurzel, vergabeordnung: str | None, domaene: str) -> bool | None:
    """EU-weit oder national (Befund 29.11.2026).

    * Formulartyp (OPP-070): E1 bis E5 sind national, Zahlen, T und X EU-weit. Er geht vor, weil „vob-a“ als
      Rechtsgrundlage auch in EU-Formularen steht (Abschnitt 2 ist mitgemeint).
    * Unterschwellen-Übernahmen (eforms-sdk-0.1) sind national, auch mit RegulatoryDomain 32014L0024: dort steht die
      Richtlinie als Vorbelegung, das Verfahren ist „de-open“ und die Ursprungsplattform nennt UVgO oder VOB/A.
    """
    if vergabeordnung in EU_VERGABEORDNUNGEN:
        return True
    untertyp = (_t(wurzel, ".//efac:NoticeSubType/cbc:SubTypeCode") or "").upper()
    if untertyp.startswith("E"):
        return False
    if (_t(wurzel, "cbc:CustomizationID") or "").startswith("eforms-sdk-0.1"):
        return False
    if domaene.startswith("3") and (untertyp or vergabeordnung in (None, "sonstige")):  # EU-Richtlinie (CELEX)
        return True
    if vergabeordnung and vergabeordnung != "sonstige":
        return False
    return False if domaene.startswith("de-") else None


# Rollen der Nachprüfung (BT-500 der Organisationen, auf die sie verweisen): Vergabekammer, Schlichtung, Auskunft über Rechtsbehelfe
_PRUEF_ROLLEN = ("AppealReceiverParty", "AppealInformationParty", "MediationParty")


def _org_name(company) -> str:
    return _t(company, "cac:PartyName/cbc:Name") or _t(company, "cac:PartyLegalEntity/cbc:RegistrationName") or ""


def _beschaffer_statt_pruefstelle(wurzel, firmen: dict, buyer):
    """Befund 14.12.2026: Beschaffer ist die Vergabekammer. doe 59575 (Auftragsänderung Kreis Recklinghausen): ContractingParty verweist
    auf ORG-0001 „Vergabekammer NRW“, die zugleich Nachprüfungsstelle ist; der Kreis (ORG-0000) steht ohne Verweis in der Liste. doe
    159424: ORG-0001 heißt „Vergabekammer Südbayern …“ (Ort Kochel a.See), als Bieter steht ORG-0003 „Gemeinde Kochel a.See“ – Namen
    vertauscht. Nur wenn der Beschaffer wie eine Prüfstelle heißt, und nur eindeutig: ist er zugleich Nachprüfungsstelle, genau eine
    übrige Organisation (keine Nachprüfungsrolle, kein Bieter, keine Prüfstelle); gibt es keine übrige, genau ein Bieter, der eine
    Behörde ohne Rechtsform ist – dann nur deren Name, Anschrift und Kontakt bleiben die des Beschaffers (in 159424 sind nur die Namen
    vertauscht: die Behörde steht in München). Sonst bleibt der Beschaffer, wie die Quelle ihn nennt (Pflichtfeld; kauft eine
    Vergabekammer selbst ein, steht sie zu Recht da). Rückgabe: (Organisation für den Namen, Organisation für Anschrift und Kontakt)."""
    if buyer is None or not ist_pruefstelle(_org_name(buyer)):
        return buyer, buyer
    pruef_ids = {x.strip() for rolle in _PRUEF_ROLLEN
                 for x in wurzel.xpath(f".//cac:{rolle}/cac:PartyIdentification/cbc:ID/text()", namespaces=NS)}
    buyer_id = _t(buyer, "cac:PartyIdentification/cbc:ID")
    bieter_ids = {x.strip() for x in wurzel.xpath(".//efac:TenderingParty/efac:Tenderer/cbc:ID/text()", namespaces=NS)}
    andere = [c for k, c in firmen.items() if k != buyer_id and k not in pruef_ids and k not in bieter_ids
              and _org_name(c) and not ist_pruefstelle(_org_name(c))]
    if buyer_id in pruef_ids and len(andere) == 1:
        return andere[0], andere[0]
    if not andere and buyer_id not in pruef_ids:
        behoerden = [firmen[k] for k in sorted(bieter_ids) if k in firmen and ist_behoerde_ohne_rechtsform(_org_name(firmen[k]))]
        if len(behoerden) == 1:
            return behoerden[0], buyer
    return buyer, buyer


def _beschaffer_statt_bieter(wurzel, firmen: dict, buyer_name_el, buyer):
    """Befund 15.12.2026 (doe 32540, Auftragsänderung „Schadstoffsanierung u. Abbruchmaßnahmen 2. BA“): ContractingParty verweist auf
    ORG-0002 „Linkamp Gmbh“ (USt-IdNr.), der einzige Bieter ist ORG-0000 „Kreis Recklinghausen, der Landrat“ (Leitweg-ID) – die
    Verweise sind vertauscht, Auftraggeber war „Linkamp Gmbh“, Gewinner fehlte. Nur eindeutig: der Beschaffer hat eine Rechtsform und ist
    keine Behörde, keine Prüfstelle; genau ein Bieter, und der ist eine Behörde ohne Rechtsform. Dann tauschen beide Organisationen ganz
    (Name, Anschrift, Kontakt). Ein Beschaffer mit Behördenwort im Namen bleibt („Kliniken Landkreis Heidenheim gGmbH“ an
    „Universitätsklinikum Ulm“, doe 27324). Rückgabe: (Organisation für den Namen, Organisation für Anschrift und Kontakt, Organisationen)."""
    if buyer is None or buyer_name_el is not buyer:
        return buyer_name_el, buyer, firmen
    name = _org_name(buyer)
    if not name or not (_AN_RF_WORT.search(name) or re.search(r"(?i)\bg?mbh\b", name)) or _AN_OEFFENTLICH.search(name) or ist_pruefstelle(name):
        return buyer_name_el, buyer, firmen
    bieter_ids = sorted({x.strip() for x in wurzel.xpath(".//efac:TenderingParty/efac:Tenderer/cbc:ID/text()", namespaces=NS)})
    if len(bieter_ids) != 1 or bieter_ids[0] not in firmen:
        return buyer_name_el, buyer, firmen
    bieter = firmen[bieter_ids[0]]
    if not ist_behoerde_ohne_rechtsform(_org_name(bieter)) or ist_pruefstelle(_org_name(bieter)):
        return buyer_name_el, buyer, firmen
    return bieter, bieter, {**firmen, bieter_ids[0]: buyer}


def bekanntmachung_aus_eforms(
    rohdaten: bytes,
    abgerufen_am: datetime,
    quell_url: str,
    quelle: str = "doe",
    veroeffentlicht_am: datetime | None = None,
    auftraggeber_des_originals: tuple[str, Adresse | None] | None = None,
) -> Bekanntmachung:
    """Baut aus einer eForms-DE-Datei das validierte Modell.

    ``veroeffentlicht_am`` kann der Aufrufer aus dem Export-Tag setzen; sonst gilt das
    Versanddatum der Bekanntmachung (BT-05, IssueDate/IssueTime).
    ``auftraggeber_des_originals``: (Name, Anschrift) der Bekanntmachung, die diese Änderungsmeldung laut BT-758
    ändert; gilt nur, wenn die Datei selbst keinen Auftraggeber-Namen nennt (Import bzw. Crawler reichen ihn herein).
    """
    wurzel = etree.fromstring(rohdaten)
    if _lokal(wurzel.tag) not in WURZELN:
        raise ValueError(f"Kein eForms-Dokument: Wurzel {_lokal(wurzel.tag)}")

    notice_id = _t(wurzel, "cbc:ID[@schemeName='notice-id']") or _t(wurzel, "cbc:ID") or ""
    version = int(_t(wurzel, "cbc:VersionID") or "1")
    code_el = wurzel.xpath("cbc:NoticeTypeCode", namespaces=NS)
    notice_code = code_el[0].text.strip() if code_el and code_el[0].text else None
    notice_liste = code_el[0].get("listName") if code_el else None
    hat_aenderung, geaenderte_bekanntmachung, _aenderungsgrund = aenderung(wurzel)
    art = bekanntmachungsart_aus_code(notice_code, notice_liste, hat_aenderung)

    # Organisationen (BT-500 ff.) und Auftraggeber
    firmen: dict[str, etree._Element] = {}
    for company in wurzel.xpath(".//efac:Organizations/efac:Organization/efac:Company", namespaces=NS):
        kennung = _t(company, "cac:PartyIdentification/cbc:ID")
        if kennung:
            firmen[kennung] = company
    buyer_id = _t(wurzel, "cac:ContractingParty/cac:Party/cac:PartyIdentification/cbc:ID")
    buyer = firmen.get(buyer_id or "") if buyer_id else None
    if buyer is None and firmen:
        buyer = next(iter(firmen.values()))
    buyer_name_el, buyer = _beschaffer_statt_pruefstelle(wurzel, firmen, buyer)
    buyer_name_el, buyer, firmen = _beschaffer_statt_bieter(wurzel, firmen, buyer_name_el, buyer)
    # Unterschwellige Übernahmen (z. B. service.bund.de) haben keine Organisations-Liste,
    # nur ContractingParty/Party/PartyName.
    # Fehlt der Name (Befund 9.11.2026: 3 von 2.830 Dateien), bleibt der Datensatz ungültig;
    # der Import protokolliert das als Fehler, die Rohdatei wandert trotzdem ins Archiv.
    auftraggeber_name = (
        _t(buyer_name_el, "cac:PartyName/cbc:Name")
        or _t(buyer_name_el, "cac:PartyLegalEntity/cbc:RegistrationName")
        or _t(wurzel, "cac:ContractingParty/cac:Party/cac:PartyName/cbc:Name")
        or ""
    )
    buyer_adresse = buyer.xpath("cac:PostalAddress", namespaces=NS) if buyer is not None else []
    buyer_adresse_el = buyer_adresse[0] if buyer_adresse else None
    auftraggeber_adresse = _adresse(buyer_adresse_el)
    # Änderungsmeldungen ohne Organisations-Liste (Befund 11.12.2026: Vorinformationen von Immobilien Bremen aus dem
    # „AI Vergabesystem“, 3 doe-Dateien im Nachtlauf 10./11.12.): ContractingParty verweist auf ORG-0001, die Liste
    # fehlt. Auftraggeber ist dann der der geänderten Bekanntmachung (BT-758, gleiches Verfahren), nie geraten.
    if not auftraggeber_name and auftraggeber_des_originals and auftraggeber_des_originals[0]:
        auftraggeber_name = auftraggeber_des_originals[0]
        auftraggeber_adresse = auftraggeber_adresse or auftraggeber_des_originals[1]

    # Rechtsgrundlage (BT-01) und EU-Bezug; ohne BT-01 hilft RegulatoryDomain
    # (EU-Richtlinie 32014L0024 … oder nationale Kennung de-vob / de-uvgo).
    rechtsgrundlage = (_t(wurzel, "cac:TenderingTerms/cac:ProcurementLegislationDocumentReference/cbc:ID") or "").lower()
    domaene = (_t(wurzel, "cbc:RegulatoryDomain") or "").lower()
    vergabeordnung = VERGABEORDNUNG.get(rechtsgrundlage) or ("sonstige" if rechtsgrundlage and rechtsgrundlage != "unused-id" else None)
    if vergabeordnung is None and domaene.startswith("de-"):
        vergabeordnung = VERGABEORDNUNG.get(domaene[3:])
    eu = _eu_weit(wurzel, vergabeordnung, domaene)

    # Verfahren (BT-105)
    verfahren_code = _t(wurzel, "cac:TenderingProcess/cbc:ProcedureCode")
    verfahren_eforms = verfahren_code if verfahren_code in VERFAHREN_CODES else None
    verfahrensart = VERFAHREN_TEXT.get(verfahren_code or "", verfahren_code)

    # Verfahrensebene (BT-21, BT-22, BT-24, BT-23, BT-262/263, BT-5071/5101)
    projekt = wurzel.xpath("cac:ProcurementProject", namespaces=NS)
    projekt_el = projekt[0] if projekt else None
    titel = _t(projekt_el, "cbc:Name") or ""
    referenznummer = _t(projekt_el, "cbc:ID")
    # Verfahrens-ID (BT-04), die Vorinformation, Ausschreibung und Vergabe teilen, und Verweise auf frühere
    # Bekanntmachungen (BT-125, meist die Vorinformation); Verfahrensketten, importer/gruppen.py (27.11.2026)
    verfahrenskennung = _t(wurzel, "cbc:ContractFolderID")
    vorgaenger = _eindeutig([
        v for v in (x.strip() for x in wurzel.xpath(".//cac:TenderingProcess/cac:NoticeDocumentReference/cbc:ID/text()", namespaces=NS))
        if v and v != notice_id
    ])
    kurz = _t(projekt_el, "cbc:Description")
    auftragsart = AUFTRAGSART.get(_t(projekt_el, "cbc:ProcurementTypeCode") or "", "unbekannt")

    def cpv_von(el: etree._Element | None) -> list[str]:
        # Einzelne Übernahmen tragen mehrere Codes in einem Feld („90911300-9 90919200-4“).
        werte: list[str] = []
        for feld in _alle(el, "cac:MainCommodityClassification/cbc:ItemClassificationCode") + _alle(el, "cac:AdditionalCommodityClassification/cbc:ItemClassificationCode"):
            werte += CPV_TRENNER.split(feld)
        return _eindeutig(werte)

    def orte_von(el: etree._Element | None) -> tuple[list[str], list[str]]:
        orte, nuts = [], []
        for loc in (el.xpath("cac:RealizedLocation", namespaces=NS) if el is not None else []):
            adr = loc.xpath("cac:Address", namespaces=NS)
            adr_el = adr[0] if adr else None
            text = _ort_text(adr_el, _t(loc, "cbc:Description"))
            if text:
                orte.append(text)
            code = _gueltiger_nuts(_t(adr_el, "cbc:CountrySubentityCode"))
            if code:
                nuts.append(code)
        return _eindeutig(orte), _eindeutig(nuts)

    cpv = cpv_von(projekt_el)
    orte, nuts = orte_von(projekt_el)

    # Lose (BT-137 ff.)
    lose: list[Los] = []
    fristen: list[datetime] = []
    teilnahmefristen: list[datetime] = []
    eroeffnungen: list[datetime] = []
    unterlagen_urls: list[str] = []
    eva_versatz = eva_doppelt_umgerechnet(wurzel)
    bindefrist_tage: list[tuple[str, int]] = []
    nebenangebote: bool | None = None
    elektronisch: bool | None = None
    schriftlich: bool | None = None
    signatur: tuple[bool | None, bool | None] = (None, None)
    echte_lose = 0
    for lot in wurzel.xpath("cac:ProcurementProjectLot", namespaces=NS):
        lot_id_el = lot.xpath("cbc:ID", namespaces=NS)
        lot_id = (lot_id_el[0].text or "").strip() if lot_id_el else ""
        if lot_id_el and lot_id_el[0].get("schemeName") == "Lot":
            echte_lose += 1
        lp = lot.xpath("cac:ProcurementProject", namespaces=NS)
        lp_el = lp[0] if lp else None
        l_orte, l_nuts = orte_von(lp_el)
        periode = lp_el.xpath("cac:PlannedPeriod", namespaces=NS) if lp_el is not None else []
        periode_el = periode[0] if periode else None
        lose.append(
            Los(
                los_nr=lot_id or f"LOT-{len(lose) + 1:04d}",
                titel=_t(lp_el, "cbc:Name"),
                beschreibung=_t(lp_el, "cbc:Description"),
                cpv_codes=cpv_von(lp_el),
                nuts_codes=l_nuts,
                ausfuehrungsbeginn=datum(_t(periode_el, "cbc:StartDate")),
                ausfuehrungsende=datum(_t(periode_el, "cbc:EndDate")),
            )
        )
        cpv = _eindeutig(cpv + cpv_von(lp_el))
        orte = _eindeutig(orte + l_orte)
        nuts = _eindeutig(nuts + l_nuts)

        tp = lot.xpath("cac:TenderingProcess", namespaces=NS)
        tp_el = tp[0] if tp else None
        frist = zeitpunkt(
            _t(tp_el, "cac:TenderSubmissionDeadlinePeriod/cbc:EndDate"),
            _t(tp_el, "cac:TenderSubmissionDeadlinePeriod/cbc:EndTime"),
        )
        if eva_versatz:
            frist = eva_ortszeit(frist)
        if frist:
            fristen.append(frist)
        teilnahmefrist_los = zeitpunkt(  # BT-1311
            _t(tp_el, "cac:ParticipationRequestReceptionPeriod/cbc:EndDate"),
            _t(tp_el, "cac:ParticipationRequestReceptionPeriod/cbc:EndTime"),
        )
        if teilnahmefrist_los:
            teilnahmefristen.append(teilnahmefrist_los)
        eroeffnung = zeitpunkt(_t(tp_el, "cac:OpenTenderEvent/cbc:OccurrenceDate"), _t(tp_el, "cac:OpenTenderEvent/cbc:OccurrenceTime"))
        if eroeffnung:
            eroeffnungen.append(eroeffnung)
        einreichung = _t(tp_el, "cbc:SubmissionMethodCode")  # BT-17
        if einreichung in ("required", "allowed"):
            elektronisch = True
            schriftlich = False if einreichung == "required" else (schriftlich if schriftlich is not None else None)
        elif einreichung == "not-allowed":
            elektronisch = False if elektronisch is None else elektronisch
            schriftlich = True

        tt = lot.xpath("cac:TenderingTerms", namespaces=NS)
        tt_el = tt[0] if tt else None
        variante = _t(tt_el, "cbc:VariantConstraintCode")  # BT-63
        if variante == "allowed":
            nebenangebote = True
        elif variante == "not-allowed" and nebenangebote is None:
            nebenangebote = False
        url = _t(tt_el, "cac:CallForTendersDocumentReference/cac:Attachment/cac:ExternalReference/cbc:URI") or _t(tp_el, "cbc:AccessToolsURI")  # BT-15
        if url:
            unterlagen_urls.append(url)
        dauer = tt_el.xpath("cac:TenderValidityPeriod/cbc:DurationMeasure", namespaces=NS) if tt_el is not None else []  # BT-98
        if dauer and (dauer[0].text or "").strip().isdigit():
            bindefrist_tage.append((dauer[0].get("unitCode") or "DAY", int(dauer[0].text.strip())))
        for req in _alle(tt_el, "cac:ContractExecutionRequirement[cbc:ExecutionRequirementCode/@listName='esignature-submission']/cbc:ExecutionRequirementCode"):
            if req in ("false", "none", "not-requ"):
                signatur = (False, False)
            elif req in ("adv", "advanced"):
                signatur = (True, False)
            elif req in ("qual", "qualified"):
                signatur = (False, True)

    if not nuts:  # wie die OCDS-Abbildung: ohne Ausführungsort-NUTS gilt der Sitz des Auftraggebers
        buyer_nuts = _gueltiger_nuts(_t(buyer_adresse_el, "cbc:CountrySubentityCode"))
        if buyer_nuts:
            nuts = [buyer_nuts]

    angebotsfrist = min(fristen) if fristen else None
    bindefrist: date | None = None
    if angebotsfrist and bindefrist_tage:
        einheit, zahl = bindefrist_tage[0]
        try:
            if einheit.upper() == "DAY":
                bindefrist = angebotsfrist.date() + timedelta(days=zahl)
            elif einheit.upper() == "MONTH":
                bindefrist = _monate_addieren(angebotsfrist.date(), zahl)
            elif einheit.upper() == "WEEK":
                bindefrist = angebotsfrist.date() + timedelta(weeks=zahl)
        except (OverflowError, ValueError):
            # Unsinnige Dauer in der Quelle (Befund 10.11.2026: Bindefristen von Millionen Monaten, die
            # den ganzen Datensatz kosteten): Bindefrist bleibt leer, der Datensatz bleibt
            bindefrist = None

    beginne = [l.ausfuehrungsbeginn for l in lose if l.ausfuehrungsbeginn]
    enden = [l.ausfuehrungsende for l in lose if l.ausfuehrungsende]
    lang = "\n\n".join(l.beschreibung for l in lose if l.beschreibung) or None
    if lang == kurz:
        lang = None

    # Auftragswert bei Vergabebekanntmachungen: BT-161 (Gesamtwert, ``TotalAmount``), sonst die Summe der Gewinner (BT-720 je Los).
    # Befund 10.12.2026: bisher nahm der Leser bei fehlendem oder 0-Gesamtwert das erste Angebot (bei mehreren Losen nur ein Los) und
    # brach bei TotalAmount 0 ganz ab; Platzhalter 0,01/1,00 EUR blieben stehen (734 doe-Vergaben unter 100 EUR, siehe schema).
    # 14.12.2026: Auftraggeber selbst bzw. vertauschte Rollen (doe 159424, 32540) wie im Bestand (``felder.bestand_auftragnehmer_neu``)
    an_liste = ohne_auftraggeber(auftragnehmer_aus_eforms(wurzel, firmen, echte_lose > 1), auftraggeber_name)
    wert: float | None = None
    for el in wurzel.xpath(".//efac:NoticeResult/cbc:TotalAmount", namespaces=NS):
        wert = _betrag(el)  # negativer bzw. 0-Wert in der Quelle (Befund 10.11.2026): zählt nicht
        if wert is not None:
            break
    if wert is None or wert < AUFTRAGSWERT_MINDEST:
        wert = auftragswert_aus_auftragnehmern(an_liste)
    if wert is None:
        angebote = {b for el in wurzel.xpath(".//efac:NoticeResult/efac:LotTender/cac:LegalMonetaryTotal/cbc:PayableAmount", namespaces=NS)
                    if (b := _betrag(el)) is not None}
        wert = next(iter(angebote)) if len(angebote) == 1 else None  # ein einziges Angebot: sein Wert

    if auftragsart == "unbekannt" and cpv:
        auftragsart = auftragsart_aus_cpv(cpv[0])

    sprache = SPRACHEN_3_ZU_2.get((_t(wurzel, "cbc:NoticeLanguageCode") or "DEU").upper(), "de")
    versand = zeitpunkt(_t(wurzel, "cbc:IssueDate"), _t(wurzel, "cbc:IssueTime")) or zeitpunkt(_t(wurzel, "cbc:RequestedPublicationDate"))  # BT-05 / BT-738
    buyer_land = (auftraggeber_adresse or Adresse()).land or "DE"
    volltext = volltext_aus_eforms(wurzel)
    volltext_html = volltext_html_aus_eforms(wurzel) if volltext else None

    return Bekanntmachung(
        quelle=quelle,
        quell_id=notice_id,
        quell_url=quell_url,
        abgerufen_am=abgerufen_am,
        inhalts_hash=inhalts_hash(rohdaten),
        version=version,
        bekanntmachungsart=art,
        titel=titel,
        auftraggeber_name=auftraggeber_name,
        sprache=sprache,
        eu=eu,
        original_nr=original_nr_aus_verweis(geaenderte_bekanntmachung, notice_id) if art == "berichtigung" else None,
        referenznummer=referenznummer,
        eforms_notice_type=notice_code,
        aufhebung=aus_ergebniscodes(wurzel.xpath(".//efac:NoticeResult/efac:LotResult/cbc:TenderResultCode/text()", namespaces=NS)),
        verfahrenskennung=verfahrenskennung,
        vorgaenger_bekanntmachungen=vorgaenger,
        auftraggeber=auftraggeber_adresse,
        kontakt=_kontakt(buyer),
        verfahrensart=verfahrensart,
        verfahrensart_eforms=verfahren_eforms,
        vergabeordnung=vergabeordnung,
        angebot_elektronisch=elektronisch,
        signatur_fortgeschritten=signatur[0],
        signatur_qualifiziert=signatur[1],
        angebot_schriftlich=schriftlich,
        ausfuehrungsorte=orte,
        nuts_codes=nuts,
        kurzbeschreibung=kurz,
        langbeschreibung=lang,
        cpv_codes=cpv,
        aufteilung_in_lose=echte_lose > 1 if echte_lose else None,
        lose=lose,
        los_nr=lose[0].los_nr if len(lose) == 1 else None,
        ausfuehrungsbeginn=min(beginne) if beginne else None,
        ausfuehrungsende=max(enden) if enden else None,
        nebenangebote=nebenangebote,
        vergabeunterlagen_url=unterlagen_urls[0] if unterlagen_urls else None,
        angebotsfrist=angebotsfrist,
        teilnahmefrist=min(teilnahmefristen) if teilnahmefristen else None,
        bindefrist=bindefrist,
        eroeffnungstermin=min(eroeffnungen) if eroeffnungen else None,
        veroeffentlicht_am=veroeffentlicht_am or versand,
        auftragswert=wert,
        auftragnehmer=an_liste,
        volltext=volltext,
        volltext_quelle="eforms" if volltext else None,
        volltext_html=volltext_html,
        auftragsart=auftragsart,
        land=buyer_land,
    )


def auftragsart_aus_cpv(cpv: str) -> str:
    """Grobe Ableitung, wenn BT-23 fehlt: Abteilung 45 = Bau, 50 bis 98 = Dienstleistung, sonst Lieferung."""
    if not cpv[:2].isdigit():
        return "unbekannt"
    abteilung = int(cpv[:2])
    if abteilung == 45:
        return "bauleistung"
    return "dienstleistung" if abteilung >= 50 else "lieferung"


def _eindeutig(werte: list[str]) -> list[str]:
    gesehen: dict[str, None] = {}
    for w in werte:
        if w:
            gesehen.setdefault(w, None)
    return list(gesehen)


def felder_kurz(modell: Bekanntmachung) -> dict[str, Any]:
    """Kernfelder und Referenznummer für Protokoll und Smoke-Ausgabe."""
    return {
        "quell_id": modell.quell_id,
        "version": modell.version,
        "art": modell.bekanntmachungsart,
        "original_nr": modell.original_nr,
        "referenznummer": modell.referenznummer,
        "titel": modell.titel,
        "auftraggeber": modell.auftraggeber_name,
        "angebotsfrist": modell.angebotsfrist.isoformat() if modell.angebotsfrist else None,
        "teilnahmefrist": modell.teilnahmefrist.isoformat() if modell.teilnahmefrist else None,
        "cpv": modell.cpv_codes[0] if modell.cpv_codes else None,
        "bundesland": modell.bundesland,
    }
