"""Fachliches Datenmodell einer Bekanntmachung (GOALS/GOAL.md Abschnitt 5).

Drei Feldgruppen:

* **Kernfelder** (Pflicht): ohne sie ist der Datensatz ungültig. Sie beschreiben Herkunft und
  Identität (quelle, quell_id, quell_url, abgerufen_am, inhalts_hash, version) sowie das
  Minimum an Inhalt (bekanntmachungsart, titel, auftraggeber_name, sprache).
* **Zielfelder** (27 fachliche Felder, optional): typgeprüft, dürfen leer sein, wenn die Quelle
  sie nicht liefert. Die Liste ``ZIELFELDER`` zählt sie auf; der Test prüft, dass es 27 sind.
* **Abgeleitete Felder**: auftragsart, kategorien, bundesland, land. Sie werden beim Parsen
  oder Import gesetzt, nicht aus der Quelle gelesen.

eForms-Kompatibilität ist keine zweite Feldgruppe, sondern eine Zuordnung: ``notice_type``,
``procedure_type``, ``lot_count`` und ``publication_date`` sind Eigenschaften, die aus
bekanntmachungsart (bzw. eforms_notice_type), verfahrensart_eforms, lose und veroeffentlicht_am
abgeleitet werden.

Validierungsregeln (Abschnitt 5, Regeln; Phase 2):

* Ohne Titel oder Quell-ID ist der Datensatz ungültig; ohne Bindefrist ist er gültig.
* Zeitpunkte (abgerufen_am, veroeffentlicht_am, angebotsfrist, frist_anforderung_unterlagen,
  eroeffnungstermin) tragen eine Zeitzone; naive datetime-Werte werden abgelehnt.
* CPV-Codes: acht Ziffern, optional Prüfziffer ``-n``; die zweistellige Abteilung muss im
  CPV-2008-Vokabular existieren. Kurzformen mit zwei bis sieben Ziffern (Abteilung, Gruppe,
  Klasse, Kategorie; der Datenservice liefert sie bei Übernahmen aus service.bund.de) werden
  rechts mit Nullen zum Vollcode aufgefüllt (``45`` → ``45000000``; Entscheidung Phase 6,
  9.11.2026, GOAL.md Abschnitt 14).
* NUTS-Codes: zwei Großbuchstaben Land, bis zu drei weitere Zeichen (NUTS 1 bis 3); deutsche
  Codes nur mit gültiger NUTS-1-Stelle oder ``Z`` (Extra-Regio ``DEZ``/``DEZZ``/``DEZZZ``, ohne
  Bundesland).
* Eine Berichtigung trägt die Original-Nr. der berichtigten Bekanntmachung. Berichtigung ist
  eine Bekanntmachung nur mit eForms-Änderungsblock oder Typcode ``corr`` (Entscheidung
  9.11.2026); eine höhere Versionsnummer allein ist eine neue Fassung derselben Art.
* ``teilnahmefrist`` (BT-1311) ist ein Zusatzfeld neben der Angebotsfrist: bei Verfahren mit
  Teilnahmewettbewerb gilt sie als die Frist der Bekanntmachung (Validierung, Abschnitt 8).
* ``volltext`` ist der vollständige, aufbereitete Bekanntmachungstext (nicht die
  Vergabeunterlagen), ``volltext_quelle`` sagt, woraus er stammt: ``seite`` (Detailseite der
  Plattform), ``pdf`` (Bekanntmachungs-PDF) oder ``eforms`` (eForms-XML). Ohne Volltext bleiben
  beide leer (Entscheidung 10.11.2026, GOAL.md Abschnitt 7).
"""

from __future__ import annotations

import html as html_modul
import re
from datetime import date, datetime, timedelta
from typing import Annotated, Literal

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, model_validator

# --- Wertebereiche ---------------------------------------------------------------------------

Bekanntmachungsart = Literal[
    "vorinformation",  # eForms Planning (PIN), ex ante
    "auftragsbekanntmachung",  # eForms Competition (CN)
    "berichtigung",  # Änderungsbekanntmachung / Berichtigung (eForms change notice)
    "vergabebekanntmachung",  # eForms Result (CAN), ex post; auch Auftragsänderung (CM)
]
BEKANNTMACHUNGSARTEN: tuple[str, ...] = (
    "vorinformation",
    "auftragsbekanntmachung",
    "berichtigung",
    "vergabebekanntmachung",
)

Auftragsart = Literal["lieferung", "dienstleistung", "bauleistung", "unbekannt"]

# eForms-Codeliste procurement-procedure-type (Auszug der in Deutschland genutzten Werte)
VerfahrensartEforms = Literal[
    "open",  # Offenes Verfahren / Öffentliche Ausschreibung
    "restricted",  # Nichtoffenes Verfahren / Beschränkte Ausschreibung mit Teilnahmewettbewerb
    "neg-w-call",  # Verhandlungsverfahren mit Teilnahmewettbewerb
    "neg-wo-call",  # Verhandlungsverfahren ohne Teilnahmewettbewerb / Freihändige Vergabe
    "comp-dial",  # Wettbewerblicher Dialog
    "innovation",  # Innovationspartnerschaft
    "comp-tend",  # Verhandlungsvergabe / Competitive tendering (Unterschwelle)
    "oth-single",  # Sonstiges einstufiges Verfahren
    "oth-mult",  # Sonstiges mehrstufiges Verfahren
]

LeistungstextQuelle = Literal["pdf", "beschreibung"]

Vergabeordnung = Literal[
    "VgV", "UVgO", "VOB/A", "VOB/A-EU", "VOL/A", "SektVO", "KonzVgV", "VSVgV", "sonstige"
]

VolltextQuelle = Literal["seite", "pdf", "eforms"]

Bundesland = Literal[
    "BW", "BY", "BE", "BB", "HB", "HH", "HE", "MV", "NI", "NW", "RP", "SL", "SN", "ST", "SH", "TH"
]

# NUTS-1-Kennung (dritte Stelle) -> Bundesland
NUTS1_BUNDESLAND: dict[str, str] = {
    "1": "BW", "2": "BY", "3": "BE", "4": "BB", "5": "HB", "6": "HH", "7": "HE", "8": "MV",
    "9": "NI", "A": "NW", "B": "RP", "C": "SL", "D": "SN", "E": "ST", "F": "SH", "G": "TH",
}

# Die 45 Abteilungen (zwei führende Ziffern) des CPV-Hauptvokabulars 2008.
CPV_ABTEILUNGEN: frozenset[str] = frozenset(
    "03 09 14 15 16 18 19 22 24 30 31 32 33 34 35 37 38 39 41 42 43 44 45 48 50 51 55 60 63 "
    "64 65 66 70 71 72 73 75 76 77 79 80 85 90 92 98".split()
)

# eForms-Codeliste notice-type: Standardwert je Bekanntmachungsart, falls die Quelle keinen
# genaueren Code liefert (z. B. pin-buyer, cn-social, can-modif).
NOTICE_TYPE_STANDARD: dict[str, str] = {
    "vorinformation": "pin-only",
    "auftragsbekanntmachung": "cn-standard",
    "berichtigung": "corr",
    "vergabebekanntmachung": "can-standard",
}

KENNUNG_MUSTER = re.compile(r"^[a-z][a-z0-9_-]{1,62}$")
CPV_MUSTER = re.compile(r"^(\d{2,8})(?:-(\d))?$")
NUTS_EXTRA_REGIO = "Z"  # DEZ / DEZZ / DEZZZ: Extra-Regio (nicht regional zuordenbar), kein Bundesland
NUTS_MUSTER = re.compile(r"^[A-Z]{2}[A-Z0-9]{0,3}$")
SHA256_MUSTER = re.compile(r"^[0-9a-f]{64}$")
SPRACHE_MUSTER = re.compile(r"^[a-z]{2}$")
LAND_MUSTER = re.compile(r"^[A-Z]{2}$")
TED_MUSTER = re.compile(r"^\d{1,8}-\d{4}$")
EMAIL_MUSTER = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


# --- Validatoren -----------------------------------------------------------------------------


def _mit_zeitzone(wert: datetime) -> datetime:
    if wert.tzinfo is None or wert.utcoffset() is None:
        raise ValueError("Zeitpunkt ohne Zeitzone; Datumsfelder mit Uhrzeit tragen immer eine Zeitzone")
    return wert


def _cpv_pruefen(wert: str) -> str:
    wert = wert.strip()
    treffer = CPV_MUSTER.match(wert)
    if not treffer:
        raise ValueError(f"CPV-Code {wert!r}: erwartet zwei bis acht Ziffern, optional Prüfziffer '-n'")
    ziffern = treffer.group(1)
    if ziffern[:2] not in CPV_ABTEILUNGEN:
        raise ValueError(f"CPV-Code {wert!r}: Abteilung {ziffern[:2]} gibt es im CPV 2008 nicht")
    if len(ziffern) < 8:
        # Kurzform (Abteilung/Gruppe/Klasse/Kategorie) → Vollcode ohne Prüfziffer; das Original
        # bleibt in der Rohdatei (Invariante 6).
        return ziffern.ljust(8, "0")
    return wert


def _nuts_pruefen(wert: str) -> str:
    wert = wert.strip().upper()
    if not NUTS_MUSTER.match(wert):
        raise ValueError(f"NUTS-Code {wert!r}: erwartet zwei Buchstaben Land plus bis zu drei Zeichen")
    if wert.startswith("DE") and len(wert) >= 3 and wert[2] not in NUTS1_BUNDESLAND and wert[2] != NUTS_EXTRA_REGIO:
        raise ValueError(f"NUTS-Code {wert!r}: {wert[2]} ist kein deutsches NUTS-1-Gebiet")
    return wert


def _nicht_leer(wert: str) -> str:
    if not wert or not wert.strip():
        raise ValueError("darf nicht leer sein")
    return wert.strip()


def _muster(muster: re.Pattern[str], beschreibung: str):
    def pruefen(wert: str) -> str:
        if not muster.match(wert):
            raise ValueError(f"{wert!r}: {beschreibung}")
        return wert

    return pruefen


Zeitpunkt = Annotated[datetime, AfterValidator(_mit_zeitzone)]
CpvCode = Annotated[str, AfterValidator(_cpv_pruefen)]
NutsCode = Annotated[str, AfterValidator(_nuts_pruefen)]
NichtLeer = Annotated[str, AfterValidator(_nicht_leer)]
Kennung = Annotated[str, AfterValidator(_muster(KENNUNG_MUSTER, "Plattform-Kennung wie in config/<kennung>.yaml"))]
Sha256 = Annotated[str, AfterValidator(_muster(SHA256_MUSTER, "SHA-256 als 64 Hex-Zeichen (klein)"))]
Sprache = Annotated[str, AfterValidator(_muster(SPRACHE_MUSTER, "ISO-639-1, zwei Kleinbuchstaben"))]
Land = Annotated[str, AfterValidator(_muster(LAND_MUSTER, "ISO-3166-Alpha-2, zwei Großbuchstaben"))]
TedNummer = Annotated[str, AfterValidator(_muster(TED_MUSTER, "TED-Nummer wie 123456-2026"))]
Email = Annotated[str, AfterValidator(_muster(EMAIL_MUSTER, "keine E-Mail-Adresse"))]


ENTITAET = re.compile(r"&(?:#\d{1,6}|#x[0-9a-fA-F]{1,6}|[a-zA-Z]{2,8});")
PLZ_MIT_ORT = re.compile(r"^(?:D|DE)?-?\s*(\d{5})\.?(?:\s+(\S.*))?$")


def plz_ort_getauscht(plz: str | None, ort: str | None) -> bool:
    """PLZ-Feld ohne Ziffernfolge, Ort-Feld mit fünf Ziffern (Quelle hat die Felder vertauscht). Das Modell behält die
    Quelle (Golden-Sets dokumentieren sie); erst die Spalten der Datenbank tauschen (``tabellen.zeile_aus_modell``)."""
    return bool(plz and ort and not re.fullmatch(r"\d{5}", plz.strip()) and re.fullmatch(r"\d{5}", ort.strip()))


def plz_normalisieren(adresse: "Adresse") -> None:
    """„D-80805“, „DE-83022“, „53119.“ → 80805 usw.; „40878 Ratingen“ im PLZ-Feld → PLZ und (fehlender) Ort.
    Ausländische PLZ bleiben, wie sie sind; vertauschte Felder siehe ``plz_ort_getauscht``."""
    plz, ort = (adresse.plz or "").strip(), (adresse.ort or "").strip()
    if plz_ort_getauscht(plz, ort):
        return
    treffer = PLZ_MIT_ORT.match(plz)
    if treffer and (adresse.land in (None, "DE")):
        plz = treffer.group(1)
        if treffer.group(2) and (not ort or re.search(r"\d|str\.|straße", ort, re.I)):
            ort = treffer.group(2).strip()
    if plz in ("-", "."):
        plz = ""
    if ort in ("-", "."):
        ort = ""
    adresse.plz, adresse.ort = plz or None, ort or None


# --- Teilmodelle -----------------------------------------------------------------------------


class Adresse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    strasse: str | None = None
    plz: str | None = None
    ort: str | None = None
    land: Land | None = Field(default=None, description="ISO-3166-Alpha-2, z. B. DE")


class Kontakt(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str | None = None
    telefon: str | None = None
    email: Email | None = None
    url: str | None = None


class Auftragnehmer(BaseModel):
    """Beauftragtes Unternehmen einer Vergabe (07.12.2026): aus eForms (Gewinner des Loses) oder beschriftet im Text der Quelle."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    name: NichtLeer
    plz: str | None = None
    ort: str | None = None
    land: Land | None = Field(default=None, description="ISO-3166-Alpha-2")
    los_nr: str | None = Field(default=None, description="Los, für das der Zuschlag gilt (nur bei mehreren Losen)")
    wert: float | None = Field(default=None, ge=0, description="Wert des Zuschlags in EUR, wenn die Quelle ihn je Auftragnehmer nennt")


# Bereinigung (Befund 07.12.2026 nach dem ersten Nachtrag, rund 400 von 46.000 Namen): Platzhalter statt Name („keine Angabe“,
# „Siehe im Feld …“, „Einwilligung des Bieters nicht erteilt“), Aufzählung davor („1. Firma …“, „6. …“), das Folgefeld dahinter
# („… GmbH Keine Angabe“, „… GmbH August“ aus der Monatsspalte), angehängte Sätze („… Die Information wird drei Monate …
# vorgehalten“) und US-Anschriften („10X Genomics, Inc. 6230 Stoneridge Mall Road …“).
_AN_PLATZHALTER = re.compile(
    r"(?i)^(?:keine?\b.*|k\.\s?a\.?|n\.?\s?/?\s?a\.?|-+|siehe\b.*|nicht\b.*|entfällt|unbekannt|anonym\w*|einwilligung\b.*|(?:die\s+)?ausschreibung\s+(?:wurde\s+|ist\s+)?aufgehoben\b.*|"
    r"aufgehoben\b.*|es wurde\b.*|kein zuschlag\b.*|xxx+|test|neu|aufgrund\b.*|(?:geprüfte\s+)?angebotssumme\b.*)$")
# Nicht-Namen (Stichprobe 10.12.2026, je Quelle gezählt): Feldbezeichnungen aus eForms-Formularen und Vordrucken („Größe des
# Wirtschaftsteilnehmers Kleines Unternehmen“ bei cosinex, „Offizielle Bezeichnung“, „Auftragnehmer, Firma“), die Größenklasse allein
# („Kleines Unternehmen“ – „Kleines Unternehmen GmbH“ bleibt), Datenschutzhinweise der Vordrucke („(Name und“, „(Falls AN eine
# natürliche Person ist … anonymisieren!)“), nur Straße und Hausnummer („Herdweg 10“), abgeschnittene Kürzel („Gebr“, „Joh“ aus
# „Firma Gebr. Stumpp“), Register- und Steuernummern allein („DE144“, „HRB 1234“)
_AN_FELD = (r"größe\s+des\s+wirtschaftsteilnehmers|nationale\s+identifikationsnummer|offizielle\s+bezeichnung|staatsangehörigkeit|"
            r"unternehmen\s+ist\s+börsennotiert|bezuschlagte\s+wirtschaftsteilnehmer|name\s+und\s+anschrift|postanschrift|nuts-code|"
            r"kennung\s+des\s+angebots|angaben\s+zu[mr]?\b|gewinnerauswahlstatus|identifikationsnummer|wirtschaftsidentifikationsnummer")
_AN_ROLLE = r"(?:auftragnehmer(?:in)?|firma|bieter(?:in)?|unternehmen|name|bezeichnung|anschrift|ort|land|plz|straße|zuschlagsempfänger)"
_AN_GROESSE = r"(?:kleinst|kleines|kleine|mittleres|mittlere|großes|große|groß)[\s-]*unternehmen|kleinstunternehmen|großunternehmen|kmu"
_STRASSE_WORT = r"(?i:straße|strasse|str\.|weg|allee|platz|gasse|ring|damm|ufer|chaussee|steig|pfad)"
# Feldbezeichnungen der Formulare und Tabellenköpfe, die nie ein Firmenname sind (Befund 14.12.2026): leeres Feld „Name des beauftragten
# Unternehmens:“, dahinter gleich „Verfahrensart: Verhandlungsvergabe …“ (DLR über doe 96199/96200 und service-bund 127224/127225, § 30
# UVgO), der Vordruck selbst („c) Verfahrensart,“, kommunal-ikiss 139386), Tabellenkopf „Gewerk Firma Auftragssumme (brutto)“ bzw.
# „… Summe“ (ratssysteme-allris 152456, ratssysteme-sessionnet 152726). ``felder.auftragnehmer_aus_text`` überspringt ein Feld, das mit
# einer dieser Bezeichnungen und Doppelpunkt beginnt; hier fällt ein Name weg, der nur aus einer Bezeichnung besteht
AN_FELDNAME = (r"(?:verfahrensart|vergabeverfahren|verfahren|vergabeart|ausschreibungsart|art\s+(?:des\s+auftrags|der\s+(?:vergabe|leistung|auftragsvergabe)"
               r"|und\s+umfang(?:\s+der\s+leistung(?:en)?)?)|auftragsart|vergabeordnung|ausschreibungsweite|angebots(?:end)?summe|auftragssumme|gesamtsumme"
               r"|endsumme|summe|auftragswert|wert|betrag|preis|auftraggeber(?:in)?|vergabestelle|beschaffungsstelle|ausschreibende\s+stelle|telefon|"
               r"telefax|e-?mail(?:-adresse)?|kontakt|ansprechpartner(?:in)?|datum|zeitraum(?:\s+der\s+(?:leistungserbringung|ausführung))?"
               r"|leistungszeitraum|ausführungszeitraum|ort\s+der\s+(?:ausführung|leistungserbringung)|erfüllungsort|leistung|gewerk|los|cpv(?:-code)?"
               r"|nuts(?:-code)?|vergabenummer|aktenzeichen|auftragsgegenstand|kurzbeschreibung|beschreibung|status|bemerkung(?:en)?|hinweis(?:e)?)")
_AN_NICHT_NAME = re.compile(
    r"(?i)^(?:\(?\s*(?:" + _AN_FELD + r")\b.*|" + _AN_ROLLE + r"(?:\s*[,/]\s*" + _AN_ROLLE + r")*|(?:" + _AN_GROESSE + r")|" + AN_FELDNAME
    + r"|\(\s*(?:name|firma|bezeichnung)\b[^)]*\)?|gebr|joh|fa|dipl"
    r"|(?:de|at|ch)[\s\-]?\d[\s\d.\-]*|hr\s?[ab]\s*\d.*|[\wäöüß.\-]*" + _STRASSE_WORT + r"\s*\d+\s*[a-z]?"
    # nur Anschrift mit Vorwort („Am Spargelacker 9-10“, 10.12.2026)
    r"|(?:am|an\s+der|an\s+den|auf\s+dem|auf\s+der|im|in\s+der|in\s+den|zum|zur)\s+[\wäöüß\-]+\s+\d{1,4}\s?[a-z]?(?:\s*[-–/]\s*\d{1,4})?)$"
    r"|anonymis|natürliche\s+person|privatperson|einwilligung\s+(?:einholen|einzuholen|des)"
    # Bedienhinweis statt Name (vergabe-tk: „Unter dem unten genannten Link bitte „Weitere“ auswählen …“)
    r"|\bbitte\b.{0,80}\b(?:auswählen|eingeben|beachten|klicken)"
    # Probelauf Nachzug 11.12.2026: Tabellenspalten verschränkt (kommunal-dvv-dokumente: „Lieferung und Montage von LED‐ Netze BW GmbH
    # Straßenleuchten Hahnweide 44“) und mehrere Firmen mit Losen in einem Namen („ASS … GmbH – Los 1 & Los 5 Firma FLS … GmbH – Los 3 …“,
    # „Holz & Raum (Innentüren) Los 11 – Benter Maler GmbH …“): der Leser teilt Lose auf (``felder``), was übrig bleibt, ist kein Name
    r"|^(?:lieferung|montage|ausführung|erneuerung|sanierung|herstellung)\s+(?:und|von|der|des|eines?)\s"
    r"|\S\s+[–-]\s*lose?\s+\d|\S\s+lose?\s+\d{1,3}(?:\.\d+)?\s*[–-]\s+\S"
    # Betrag statt Name („Los 2 - 28.812,07 € Brutto“, Gemeinde Mulda)
    r"|€|\d,\d{2}\s*(?:eur|euro)\b")
_RECHTSFORM = r"(?:GmbH|mbH|AG|KG|SE|e\.\s?K\.?|GbR|OHG|UG|eG|e\.\s?V\.|Inc\.|Ltd\.?)"
# je Durchgang eine Vorsilbe: „6. Los 1 Firma Mercedes Benz AG“, „1. Gewerk Holzbauarbeiten Holzbau Hafner“, „4. Die Wüstenrot … GmbH“,
# „1. Preis: …“ (Wettbewerbe), „Los 18.1 - Marlower Möbel GmbH“, „Angeben für Gewinner: Siemens …“ (Datenservice)
# Probelauf Nachzug 11.12.2026 (kommunal-dvv-dokumente, Tabelle mit Nummer, Leistung und Auftragnehmer ineinander): „1 Kanalisations-,
# Georg Moll Tief- + Straßenbau GmbH & Co.KG“, „1 Kanal-, Wasserleitungs- u. Georg Moll …“, „1 Straßen- u. Galabauarbeiten Hans Prengel
# GmbH“ – vor dem Namen nur Bruchstücke der Leistung (Wort mit Bindestrich, „…arbeiten“), nur hinter einer Nummer
_AN_DAVOR = re.compile(r"^(?:\d{1,2}\s+(?:[A-ZÄÖÜ][\wäöüß]*-,?\s+(?:(?:u\.|und|\+)\s+)?)+(?:[A-ZÄÖÜ][\wäöüß]*arbeiten\s+)?(?=[A-ZÄÖÜ])"
                       r"|\d{1,2}\s+[A-ZÄÖÜ][\wäöüß]*arbeiten\s+(?=[A-ZÄÖÜ])|(?:Lose?\s+)?\d{1,2}\s+und\s+\d{1,2}\s+(?=[A-ZÄÖÜ])|\d{1,2}\.\s*(?:(?:Die|Der|Das)\s+(?=[A-ZÄÖÜ]))?"
                       r"|\d{1,2}\s+(?=[A-ZÄÖÜ][a-zäöüß]{2,}\s)|Los\s+\d+(?:\.\d+)?\s*[:\-–]?\s*|(?:Firma|Fa\.)\s*:?\s+|Preis\s*:\s*"
                       # Artikel am Anfang fällt weg („Der Holzwurm“ → „Holzwurm“). Befund 14.12.2026 (fehler1412b/c): nur vor ein bis drei groß
                       # geschriebenen Wörtern und Rechtsform gehört er zum Firmennamen und bleibt („Die Werkbank GmbH“ doe 22553, „Das Metallwerk
                       # GmbH“ doe 88398, „Die Glaser GmbH“ evergabe 108529). In fehler1412b blieb er immer – dann verwarfen Textleser, die mit
                       # Artikel beginnende Sätze ausschließen (``felder._AN_KEIN_NAME``), 31 Namen ganz; deshalb wieder eng
                       r"|Gewerk\s+[\wäöüß\-]+(?:\s+\([^)]*\))?\s+|(?:Die|Der|Das)\s+(?=[A-ZÄÖÜ])(?!(?!(?:Firma|Fa\.)\s)[A-ZÄÖÜ][\wäöüß\-]*(?:\s+[A-ZÄÖÜ][\wäöüß\-]*){0,2}\s+"
                       r"(?:GmbH|mbH|AG|KG|GbR|OHG|UG|eG|SE)(?![\wäöü]))|Ang[ae]ben\s+für\s+(?:den\s+)?Gewinner\s*:\s*"
                       # Befund 14.12.2026: Bieternummer der Quelle („Bieter 2 - VS Vereinigte Spezialmöbelfabriken GmbH …“, „Bieter 10 Fliesenbau24GmbH“,
                       # doe, 6 Namen) und Tabellenkopf „Firma, Ort“ vor dem Namen („Ort Henkel GmbH“, ratssysteme-sessionnet 155532/156833, 4 Namen)
                       r"|Bieter\s+\d{1,3}\s*[-–:]?\s*(?=\S)|Ort\s+(?=[A-ZÄÖÜ].*\b" + _RECHTSFORM + r"(?![\wäöü]))"
                       # Befund 15.12.2026: Rang bzw. Platz der Bietertabelle („Rang 1 TEMSA Deutschland GmbH“, ratssysteme-sessionnet Eberbach,
                       # 6 Zeilen); „Platz Sicherheit GmbH“ ohne Zahl ist ein Name
                       r"|(?:Bieter(?:in)?\s+)?(?:auf\s+)?(?:Rang|Platz)\s*\d{1,2}\.?\s*[:\-–]?\s+(?=[A-ZÄÖÜ0-9]))")
_MONATE = r"Januar|Februar|März|April|Mai|Juni|Juli|August|September|Oktober|November|Dezember"
# Folgefeld dahinter: „… GmbH Keine Angabe“, „… GmbH August“, „… Zuschlagserteilung am“ (NOLIS), „BaBaTec GmbH Datum“, Telefon
# „Ferrovac AG +41 44 273 16 38“
_AN_DAHINTER = re.compile(
    r"\s+(?:(?i:keine(?:\s+Angaben?)?|nicht\s+(?:bekannt|vorhanden)|liegt\s+nicht\s+vor|k\.\s?A\.?)(?:\s+[A-ZÄÖÜ][\wäöüß\-]+)?|" + _MONATE
    + r"|\d{5}\s*[A-ZÄÖÜ][\wäöüß\-]+|Zuschlag(?:s)?erteilung(?:\s+am)?|Datum|\+\d[\d\s/\-]{6,}"
    # Probelauf Nachzug 11.12.2026: Folgefeld „Veröffentlicht am“ (kommunal-hirsch-woelfl, 8 Namen), „Voraussichtlicher Beginn“
    # (kommunal-sonstige), Ortsteil der Anschrift („Forstdienstleistung D. Esins OT Vogtshagen“, „… GmbH OT Mühlengeez Tarnower“)
    r"|Veröffentlicht(?:\s+am)?|Voraussichtliche[rnms]?|Übersteigt\s+der|(?:OT|Ortsteil)\s+[A-ZÄÖÜ][\wäöüß\-]+(?:\s+[A-ZÄÖÜ][\wäöüß\-]+)?"
    # Bestand 13.12.2026: Folgespalte bzw. Beschriftung („Landratsamt Oberallgäu Angebotssumme“, „Rudolf Schrader GmbH Auftraggeber“),
    # Satzrest („Safe T Service von der Verwaltung“ aus „… wurde die Firma Safe T Service von der Verwaltung … beauftragt“), Abteilung des
    # Auftraggebers („Ausbau Mügeln GmbH, Mügeln Team Zentrale Vergabeangelegenheiten“, Region Hannover), Länderkürzel („RWTH Aachen
    # University DE“)
    r"|Angebotssumme|Auftraggeber(?:in)?|von\s+der\s+Verwaltung|Team\s+Zentrale\s+Vergabe\w*|DE)$")
# Anschrift ohne Hausnummer bzw. nur die Hausnummer hinter einem Komma: „EAB Barth, W.-Rathenau-Straße“, „Lahner Forst GmbH, 2“; an die
# Rechtsform geklebt: „AVS Abrechnungs- und Verwaltungs-Systeme GmbHAn der“ (Probelauf Nachzug 11.12.2026)
_AN_ANSCHRIFT_REST = re.compile(
    # 15.12.2026: auch an „KG“ bzw. „mbH“ geklebt, dort nur Straße mit Hausnummer („Dieter Kohl GmbH & Co. KGAuenweg 492265 Edelsfeld“,
    # staatsanzeiger-eservices 86684/86686; „Eliquo KGStulz GmbH“ bleibt)
    r"\s*,\s*(?:[\wäöüß.\-]*(?i:straße|strasse|str\.)|\d{1,3}\s?[a-z]?\.?)$|(?<=GmbH)[A-ZÄÖÜ][a-zäöüß].*$"
    r"|(?:(?<=mbH)|(?<=\bKG))[A-ZÄÖÜ][a-zäöüß][\wäöüß\-]*\s*\d.*$|\s*\^+$|\s+\.$"
    # spanische Anschrift („IMPETUX OPTICS S.L. c/Mallorca 93“, „C/ Mayor“ = calle; „c/o“ bleibt) und Bestellnummer an der Rechtsform
    # („VAT Deutschland GmbH(4500172906/0273#0360/Z.841ha)“, 13.12.2026)
    r"|\s+[cC]/\s?(?![oO]\b)[A-ZÄÖÜ].*$|\s*\(\d[\w/#.\-]*\)$")
# Straße und Hausnummer am Ende, wenn der Leser dahinter PLZ und Ort fand (``auftragnehmer_bereinigt`` mit PLZ): „Harald Hiller
# Verkehrseinrichtungen Ritzenweiler 40“, „Bertram Packersweide 19“, „Vermessungsunternehmen u. Zeh Blaue Wiese 28“, „Norbert Bloß,
# Industrie und Gewerbegebiet 23“, „OTTE ARCHITEKTUR GMBH von-Galen-Platz 1A“ (Probelauf Nachzug 11.12.2026: 13 Namen aus Kommunalseiten).
# Höchstens dreistellige Hausnummer („Bau 2000“ bleibt), ein Wort bzw. Beiwort und Wort, hinter einem Komma auch mehrere Wörter
_STRASSE_BEIWORT_ADJ = r"(?:Blaue|Breite|Grüne|Hohe|Krumme|Kurze|Lange|Rote|Schwarze|Weiße|Tiefe|Alte|Neue|Obere|Untere|Große|Kleine|Hintere|Vordere|Mittlere)"
# Ort mit „Bad“ hinter der Rechtsform ohne Komma (kommunal-hirsch-woelfl: „Bauunternehmen Schmid GmbH Bad Säckingen“, „Beul + Weis GbR Bad
# Säckingen“, 6 Namen): nur „Bad …“, ein anderes Wort hinter der Rechtsform ist oft ein Zusatz („… GmbH & Co. KG Blitzschutzbau“)
_AN_BAD_HINTEN = re.compile(r"^(?P<n>.*\b(?:GmbH|mbH|AG|KG|GbR|OHG|UG|eG|SE|e\.\s?K\.)\)?)\s+(?P<o>Bad\s+[A-ZÄÖÜ][\wäöüß\-]+)$")
# ohne Rechtsform nur hinter mindestens zwei Wörtern („M+G Werbung Bad Säckingen“, Probelauf 13.12.2026); „Stadtwerke Bad Säckingen“ bleibt
_AN_BAD_HINTEN_2 = re.compile(r"^(?P<n>[^\s,]+(?:\s+[^\s,]+)+)\s+(?P<o>Bad\s+[A-ZÄÖÜ][\wäöüß\-]+)$")
_AN_BAD_KEIN_NAME = re.compile(r"(?i)\b(?:stadt|gemeinde|stadtwerke|kur\w*|kirchengemeinde|sparkasse|volksbank|\w*bank|verein|verband|amt|landkreis|klinik\w*|schule"
                               r"|aus|in|im|bei|von|heizung|sanitär|wellness)$")
# Hausnummer auch als Bereich („Segeberger Landstr. 54-58“, „Industriestraße 40-42“; 13.12.2026)
_HAUSNUMMER = r"\s+\d{1,3}\s?[a-zA-Z]?(?:\s?[-–/]\s?\d{1,3}\s?[a-zA-Z]?)?\.?$"
# ohne Straßenwort keine „Hausnummer“ aus einer Ziffer und „D“ (Befund 14.12.2026: „Amberg Infra 7D“, doe 112769 mit PLZ 8105
# Regensdorf, hieß „Amberg“ – „7D“ wie „3D“ gehört zum Namen). fehler1412c: in fehler1412b galt jeder Großbuchstabe als Name, dann
# blieben „Contrescarpe 75A“, „Alt Moabit 101B“, „Burg 7A“ im Namen; „Ritzenweiler 40“, „Packersweide 19a“, „Burg 7A“ sind Straßen
_HAUSNUMMER_OHNE_WORT = r"\s+(?!\d[Dd]$)\d{1,3}\s?[a-zA-Z]?(?:\s?[-–/]\s?\d{1,3}\s?[a-zA-Z]?)?\.?$"
# Vorwort zweiwortiger Straßen („Aufm Brauke 1“, „Beim Breitenstein 30“, „Überm Meeschen 3“); ein beliebiges erstes Wort („Waller See 104“,
# „Grube Weiß 22“) nur hinter einer Rechtsform (sonst wäre „Elektro Müller Lindenhof 5“ nur „Elektro“; ein Zusatz wie „Eckle GmbH
# Bauunternehmen Kiesgräble 16“ fällt dabei mit weg)
_STRASSE_PRAEP = r"(?:Am|An|Im|In|Zum|Zur|Auf|Aufm|Beim|Bei|Überm|Unterm|Hinterm|Vorm|Hinter|Unter|Vor)(?:\s+(?:der|den|dem))?"
_AN_STRASSE_HINTEN = (
    re.compile(r"^(?P<n>.*[\wäöüß.)])\s*,\s*[^,&+]{3,60}?" + _HAUSNUMMER),  # hinter dem letzten Komma
    re.compile(r"^(?P<n>.*?[\wäöüß.)])\s+(?:(?:" + _STRASSE_BEIWORT_ADJ + "|" + _STRASSE_PRAEP + r")\s+)?[\wäöüß.\-]+" + _HAUSNUMMER_OHNE_WORT),
)
_AN_STRASSE_HINTEN_RF = re.compile(
    r"^(?P<n>.*?\b" + _RECHTSFORM + r"(?:\b.*?[\wäöüß.)])?)\s+[A-ZÄÖÜ][\wäöüß\-]*\s+[\wäöüß.\-]+" + _HAUSNUMMER_OHNE_WORT)
# Straßenwort im letzten Wort: nur dieses Wort ist die Straße („Fiedler GmbH & Co. KG Garten- und Landschaftsbau Niebelungenstraße 57“).
# Probelauf 13.12.2026: steht das Straßenwort allein, gehört das Beiwort davor dazu („HSP - Hoffmann Seifert Partner, Neundorfer Straße 2“
# hieß „…, Neundorfer“); Strich-Straßen mit Titel („OCS Dr. -Hans-Wilhelmi-Weg 1“ hieß „OCS Dr.“)
_STRASSE_ALLEIN = r"(?:Straße|Strasse|Str\.|Weg|Allee|Platz|Gasse|Ring|Damm|Ufer|Chaussee|Steig|Pfad)"
_AN_STRASSE_HINTEN_WORT = re.compile(
    r"^(?P<n>.*?[\wäöüß.),])\s+(?:(?:" + _STRASSE_BEIWORT_ADJ + "|" + _STRASSE_PRAEP + r")\s+|[A-ZÄÖÜ][\wäöüß\-]*(?:er|e)\s+(?=" + _STRASSE_ALLEIN
    + _HAUSNUMMER + r")|(?:(?:Dr|Prof|St)\.\s?-?\s?)+)?[\wäöüß.\-]*" + _STRASSE_WORT + _HAUSNUMMER)
# Mehrwortige Straße mit Präposition bzw. Artikel (Probelauf 13.12.2026: „Alpha IC GmbH Platz der Menschenrechte 1“ → „Alpha IC GmbH Platz
# der“, „Eliquo KGStulz GmbH Beim Signauer Schachen 7“ → „… Beim“): die Straße beginnt beim ersten Wort der Präposition („Beim“, „Unter
# dem“, „In den“, „Auf der“) bzw. beim Straßenwort vor dem Artikel („Platz der“, „Straße des“); bis zu drei Wörter vor der Hausnummer,
# keine Rechtsform darunter
_STRASSE_ANFANG = (r"(?:(?:Am|An|Im|In|Zu|Zum|Zur|Auf|Aufm|Beim|Bei|Überm|Unterm|Hinterm|Vorm|Hinter|Unter|Vor|Ober|Neben|Über)(?:\s+(?:der|den|dem|die|das))?"
                   r"|(?:Platz|Straße|Strasse|Str\.|Allee|Weg|Ring|Markt|Damm|Ufer|Gasse|Hof|Park|Brücke|Tor|Boulevard)"
                   r"\s+(?:der|des|den|dem|d\.|vom|zum|zur|am|im|an\s+der|vor\s+dem|hinter\s+dem|auf\s+dem|auf\s+der))")
_STRASSE_WOERTER = r"(?:\s+(?!(?:GmbH|mbH|AG|KG|Co|GbR|OHG|UG|eG|SE|und|u)\b)(?:[A-ZÄÖÜ0-9][\wäöüß.\-]*|der|des|den|dem)){1,4}"
_AN_STRASSE_HINTEN_PRAEP = re.compile(r"^(?P<n>.*?[\wäöüß.)])\s*,?\s+" + _STRASSE_ANFANG + _STRASSE_WOERTER + _HAUSNUMMER)
# halber Name: „… Garten- und“, „… Platz der“, „OCS Dr.“, „… Beim“
_AN_HALB = re.compile(r"(?:-|\bund|\bu\.|&|\+|\b(?:der|den|dem|des|die|das|Dr\.|Prof\.|St\.|Am|Im|An|In|Auf|Aufm|Beim|Bei|Zum|Zur|Unter|Hinter|Vor))$")


# Beiwort auf -er bzw. -e vor einem zusammengesetzten Straßenwort („STRABAG AG Direktion Nord Segeberger Landstr. 54-58“ hieß „… Direktion Nord
# Segeberger“, 13.12.2026): nur direkt hinter einer Rechtsform bzw. einem Firmenzusatz („Direktion Nord“, „Niederlassung Hamburg“), damit
# Familiennamen bleiben („Elektro Müller Lindenstraße 5“ → „Elektro Müller“)
_AN_ZUSATZ = r"(?:Direktion|Niederlassung|Zweigniederlassung|Filiale|Bereich|Region|NL)\s+[A-ZÄÖÜ][\wäöüß\-]*"
_AN_STRASSE_HINTEN_ZUSATZ = re.compile(
    r"^(?P<n>.*\b(?:" + _RECHTSFORM + r"\)?|" + _AN_ZUSATZ + r"))\s*,?\s+[A-ZÄÖÜ][\wäöüß\-]*(?:er|e)\s+[\wäöüß.\-]*" + _STRASSE_WORT + _HAUSNUMMER)


def _ohne_strasse(name: str) -> str:
    for muster in (_AN_STRASSE_HINTEN_ZUSATZ, _AN_STRASSE_HINTEN_WORT,_AN_STRASSE_HINTEN[0], _AN_STRASSE_HINTEN_PRAEP, _AN_STRASSE_HINTEN_RF, _AN_STRASSE_HINTEN[1]):
        if ((m := muster.match(name)) and (len(n := m.group("n").strip(" ,;:-–/")) >= 4 or re.fullmatch(r"[A-ZÄÖÜ0-9&+]{3}", n))
                and re.search(r"[A-Za-zÄÖÜäöüß]{2}", n) and not _AN_HALB.search(n)):
            return n
    return name
# Anschrift bzw. Kennnummer hinter der Rechtsform: „… GmbH,Siemensstr. 20“, „… Co.KG Melitta-Bentz-Str. 5“, „Elektro Schnurr GmbH
# Steinhof 4“; cosinex (nationale Identifikationsnummer): „KLEUSBERG GmbH & Co. KG 3206 Montabaur“, „Lausitzer Grün GmbH Cottbus 7886“,
# „Iveco Magirus AG DE144“
# Zweiwortige Straße nur mit typischem Vorwort („Am Stöckleinsbrunnen 2“, „Tiefe Äcker 5“, „Oldenfelder Bogen 13“), damit ein Zusatz des
# Namens bleibt („Swietelsky-Faber GmbH Kanalsanierung Westerholz 2“ → „… GmbH Kanalsanierung“)
_STRASSE_VORWORT = (r"(?:Am|An|Im|In|Zum|Zur|Auf|Hinter|Unter|Vor|Bei|Lange|Langer|Tiefe|Alte|Alter|Obere|Untere|Große|Kleine|Neue|Wester|Oster|"
                    r"Gewerbegebiet|Gewerbepark|Industriegebiet|Industriepark|[A-ZÄÖÜ][\wäöüß\-]*er)(?:\s+(?:der|den|dem))?")
_AN_RF_REST = re.compile(
    r"^(?P<n>.*\b" + _RECHTSFORM + r")(?:\s*,\s*|\s+)(?:(?:" + _STRASSE_VORWORT + r"\s+)?[A-ZÄÖÜ][\wäöüß.\-]*\s+\d{1,4}\s?[a-zA-Z]?(?:\s*[-–/]\s*\d{1,4})?"
    r"|(?:[A-ZÄÖÜ][\wäöüß\-]+\s+)?[\wäöüß.\-]*" + _STRASSE_WORT + r"\s*\d{1,4}\s?[a-zA-Z]?|\d{3,6}\s+[A-ZÄÖÜ][\wäöüß\-]+|(?:DE|AT|CH)-?\d[\d.\-]{2,}|HR\s?[AB]\s*\d+.*"
    # Leistung hinter der Rechtsform (kommunal-dvv-dokumente: „Georg Moll Tief- u. Straßenbau GmbH & Co. KG Straßenbauarbeiten“, 11.12.2026)
    r"|[A-ZÄÖÜ][\wäöüß\-]*arbeiten)\.?$")
# Anfang einer Straße bzw. eines Satzes hinter der Rechtsform, Rest abgeschnitten (Bestand 13.12.2026: „Bauhof H. GmbH An der“, „Robert King
# GmbH, Dr.“, „Karl Heinz Weber GmbH & CO KG Prof.“, „Stotz Bau GmbH & Co. KG Übersteigt der“ aus kommunal-dvv-dokumente)
_AN_RF_HALB = re.compile(
    r"^(?P<n>.*\b" + _RECHTSFORM + r"\)?)\s*,?\s+(?:Dr\.|Prof\.|(?:Am|An|Im|In|Zu|Zum|Zur|Auf|Aufm|Beim|Bei|Unter|Hinter|Vor)(?:\s+(?:der|den|dem))?"
    r"|(?:Platz|Straße|Strasse|Str\.|Boulevard|Allee)\s+(?:der|des|d\.|vor\s+dem)|Übersteigt\s+der)$")
_AN_SATZ = re.compile(
    r"\s+(?:(?:Die|Diese|Das|Der)\s+[A-ZÄÖÜ]\w+\s+(?:wird|wurde|erfolgte)\b|(?:hat|wird|wurde)\s+(?:den\s+)?(?:Auftrag|Zuschlag)\b"
    # Folgespalte Vergabeart bzw. Überschrift (Bestand 13.12.2026): „Arnold Baugesellschaft mbH 1 Vergabe- und Vertragsordnung für
    # Bauleistungen – Teil A“ (kommunal-ikiss), „Barthel HF Technik GmbH Verhandlungsvergabe ohne Teilnahmewettbewerbnach § 8 …“
    # (service-bund, doe), „TK Aufzüge GmbH Berlin Vergaben im April und Mai 2023“ (kommunal-textbloecke)
    r"|\d{0,2}\s*Vergabe-\s*und\s+Vertragsordnung\b|(?:Verhandlungsvergabe|Freihändige\s+Vergabe|Beschränkte\s+Ausschreibung|Öffentliche\s+Ausschreibung)\s+(?:ohne|mit|nach)\b"
    r"|(?:aus\s+[A-ZÄÖÜ][\wäöüß\-]+(?:\s+[A-ZÄÖÜ][\wäöüß\-]+)?\s+)?Vergaben?\s+(?:im\s+|vom\s+)?(?:" + _MONATE + r")\b"
    r"|Es\s+handelt\s+sich\b|Formular\(e\)|Name\s+des\s+(?:beauftragten\s+)?Unternehmens\b|eingetragen\s+im\s+Handelsregister|BLZ\b|IBAN\b|Kto\.|(?:Nationale\s+|Wirtschafts)?[Ii]dentifikationsnummer\b"
    r"|,?\s*\d{2,6}\s?[A-Z][\w .]*?\b(?:Road|Street|Avenue|Ave\.|Drive|Blvd\.?|Boulevard)\b|[A-Z]\w*(?: [A-Z]\w*)* (?:Road|Street|Avenue|Drive|Boulevard)\s+\d).*$")
_KAESTCHEN = re.compile(r"[☐☑☒□■✓✔✗✘]")
_PLZ_PLATZHALTER = frozenset({"00000", "11111", "12345", "99999"})
# Prüf- und Vergabestellen, Ministerien: nie Auftragnehmer (Befund 13.12.2026, Durchsicht aller 67.920 Namen der DB): „Vergabekammer
# Südbayern“ (kommunal-sonstige 150372: eine Organisation ohne „Offizielle Bezeichnung“ verschob die Blockgrenze der eForms-Darstellung,
# siehe ``felder.auftragnehmer_eforms_organisationen``), „SIB Fachverwaltung E-Vergabe“ (doe 12002, Vergabestelle des Auftraggebers),
# „Bundesministerium des Inneren“ (kommunal-sonstige 114852, im Text so beschriftet), „Stadtbauamt“ (kommunal-dvv-dokumente)
_AN_STELLE = re.compile(
    r"(?i)\bvergabekammer\b|\bvergabesenat\b|vergabeprüfstelle|nachprüfungs(?:stelle|behörde)|überprüfungsstelle|\bbundeskartellamt\b"
    r"|^(?:zentrale\s+)?(?:vergabe|submissions)stelle\b|fachverwaltung\s+e-?vergabe|^(?:stadt|gemeinde|kreis|hoch|tief)?bauamt$"
    r"|^(?:bundes|landes|staats)?ministerium\b|^[a-zäöüß]+(?:isches|es)\s+staatsministerium\b|^senatsverwaltung\b|^rechnungsprüfungsamt\b")
# Bietergemeinschaft hinter dem Namen (Bestand 13.12.2026, deutsche-evergabe 37461: „BüchnerBarella Versicherungsdienst GmbH im Rahmen der
# Bietergemeinschaft: Signal Iduna Allgemeine Versicherung AG und AXA Versicherung AG“; doe: „Carl Zeiss Microscopy GmbH (Bietergemeinschaft
# Molecular Machines & Industries GmbH)“): der Eintrag trägt Anschrift und Kennung des führenden Unternehmens (eForms: dessen Organisation),
# die übrigen Mitglieder stehen ohne Anschrift nur im Namen; aufgeteilt bekämen sie die Anschrift des führenden. Deshalb auf das führende
# Unternehmen gekürzt. Namen, die mit „Bietergemeinschaft …“/„ARGE …“ beginnen, bleiben: das ist die Bezeichnung des Auftragnehmers selbst
_AN_BIEGE_HINTEN = re.compile(
    r"^(?P<n>.*?\b" + _RECHTSFORM + r"(?![\wäöü])[^()]*?)\s*,?\s*(?:\bim\s+Rahmen\s+(?:der|einer)\s+Bietergemeinschaft\b.*|\([^()]*\bBietergemeinschaft\b[^()]*\))$")


def auftragnehmer_ist_stelle(name: str) -> bool:
    """True für Prüf- und Vergabestellen, Ministerien (``_AN_STELLE``): nie ein Auftragnehmer."""
    return bool(_AN_STELLE.search(name))


def auftragnehmer_name(name: str | None) -> str | None:
    """Name eines beauftragten Unternehmens bereinigt; None, wenn kein Name übrig bleibt (Platzhalter, nur Rest)."""
    if not name:
        return None
    name = re.sub(r"\s+", " ", _KAESTCHEN.sub(" ", html_modul.unescape(name))).strip(" ,;:-–/")
    name = re.sub(r"(?i)\b(Co)\s?:\s?(KG)\b", r"\1.\2", name)  # „Heiko Andresen GmbH&CO:KG“, „Raulf GmbH & Co:KG“ (13.12.2026)
    if _AN_PLATZHALTER.match(name) or _AN_NICHT_NAME.search(name) or _AN_STELLE.search(name):
        return None
    if _AN_NUR_CO.match(name):
        return None  # „Co. KG“ allein: Rest eines zerlegten „… GmbH & Co. KG“ (16.12.2026, siehe ``_co_zurueck``)
    name = _AN_BIEGE_HINTEN.sub(r"\g<n>", name)
    name = _AN_SATZ.sub("", name)
    vorher = None
    while vorher != name:
        vorher = name
        name = _AN_DAVOR.sub("", name, count=1).strip(" ,;:-–/")
        name = _AN_DAHINTER.sub("", name).strip(" ,;:-–/")
        name = _AN_RF_REST.sub(r"\g<n>", name).strip(" ,;:-–/")
        name = _AN_RF_HALB.sub(r"\g<n>", name).strip(" ,;:-–/")
        name = _AN_ANSCHRIFT_REST.sub("", name).strip(" ,;:-–/")
    if re.search(r"[&+]$", name):  # abgeschnitten („Zimmer Architekten &“): der Rest trägt noch, „B &“ nicht
        name = name[:-1].strip(" ,;:-–/")
        if len(name) < 6:
            return None
    # Befund 15.12.2026: Bindewort am Ende („Rosenbauer Deutschland und“, ratssysteme-sessionnet 155552; „VGR Bau und“, e-vergabe-sh,
    # meinauftrag-rib): fällt weg. Nach einem Wortteil mit Strich („Carl Beutlhauser Kommunal- und“) bliebe nur ein halbes Wort – bleibt so
    # Folgefeld „Art und Umfang“ angeklebt („Axians IT Security GmbH Art und“, kommunal-sonstige 132632/132654/132675): fällt mit weg
    if (u := re.search(r"(?<![-‐])(?:\s+Art)?\s+(?:und|u\.)$", name)) and len(name[:u.start()].strip()) >= 6:
        name = name[:u.start()].strip(" ,;:-–/")
    if (len(name) < 2 or not re.search(r"[A-Za-zÄÖÜäöüß]", name) or _AN_PLATZHALTER.match(name) or _AN_NICHT_NAME.search(name)
            or _AN_STELLE.search(name)):
        return None
    return name


# Straße im Ortsfeld (Befund 13.12.2026, 227 Einträge mit Ziffer bzw. Straßenwort im Ort): eForms „Ort: Boxberger Straße 19 Postleitzahl:
# 12681“ (bi-medien 132165, doe 40845), „Hörvelsinger Weg 23“, „Rodewisch August-Bebel-Straße“, „Koenigsteiner Str. 98 65812 Bad Soden …“.
# Straßenwort mit Hausnummer ist nie ein Ort; ein Straßenname ohne Nummer nur, wenn das Ortsverzeichnis ihn nicht kennt („Neustadt an der
# Weinstraße“, „Ilmtal-Weinstraße“ bleiben). Ersatz ist der Ort der PLZ, nur wenn sie genau einen Ort hat, sonst leer
_ORT_STRASSE_NR = re.compile(r"(?i)(?:straße|strasse|str\.|weg|allee|platz|gasse|ring|damm|ufer|chaussee)\s*\d")
_ORT_STRASSE_NAME = re.compile(r"(?i)(?:^|\s)[\wäöüß\-]*(?:straße|strasse|str\.|platz|allee|gasse|chaussee)$")
# PLZ vor dem Ort („67069 Ludwigshafen am Rhein“, „72414, Rangendingen, Deutschland“), Land dahinter
_ORT_PLZ_VORN = re.compile(r"^(?:D-)?(\d{5})\s*,?\s+(?=\S)")
_ORT_LAND_HINTEN = re.compile(r"\s*[,/]\s*(?:Deutschland|Germany)$", re.I)
# Ort hinter „aus“ vor der Überschrift („A.R.T. GmbH aus Magdeburg Vergaben im April bis Juni 2026“, kommunal-textbloecke, 13.12.2026)
_AN_AUS_ORT = re.compile(r"^(?P<n>.+?)\s+aus\s+(?P<o>[A-ZÄÖÜ][\wäöüß\-]+(?:\s+[A-ZÄÖÜ][\wäöüß\-]+)?)\s+Vergaben?\s+(?:im\s+|vom\s+)?(?:" + _MONATE + r")\b.*$")
# Ort hinter Rechtsform und Komma („Ausbau Mügeln GmbH, Mügeln“), nur ein bekannter Ort
_AN_RF_KOMMA_ORT = re.compile(r"^(?P<n>.*\b(?:GmbH|mbH|AG|KG|GbR|OHG|UG|eG|SE|e\.\s?K\.)\)?)\s*,\s*(?P<o>[A-ZÄÖÜ][\wäöüß\-]+)$")


def _verzeichnis():
    from ausschreibungen.geo import lade_verzeichnis

    return lade_verzeichnis()


def auftragnehmer_ort(plz: str | None, ort: str | None, land: str | None) -> str | None:
    """Ort eines Auftragnehmers ohne PLZ davor, Land dahinter und ohne Straße (siehe ``_ORT_STRASSE_NR``); None, wenn nur eine Straße
    dastand und die PLZ keinen eindeutigen Ort hat."""
    if not ort:
        return ort
    o = _ORT_LAND_HINTEN.sub("", _ORT_PLZ_VORN.sub("", ort.strip())).strip(" ,;")
    deutsch = land in (None, "DE") and plz is not None and re.fullmatch(r"\d{5}", plz) is not None
    if _ORT_STRASSE_NR.search(o):
        return _verzeichnis().ort_der_plz(plz) if deutsch else None
    if _ORT_STRASSE_NAME.search(o) and not _verzeichnis().kandidaten(o):
        # ohne Hausnummer nur mit eindeutiger PLZ ersetzt („Schindler-Platz“ 12105 → Berlin); sonst bleibt der Ort („Ilmtal-Weinstraße“, 99510)
        return (_verzeichnis().ort_der_plz(plz) if deutsch else None) or o
    return o or None


def auftragnehmer_bereinigt(a: Auftragnehmer) -> Auftragnehmer | None:
    """Name bereinigen, Platzhalter in PLZ und Ort leeren, angehängten Ort aus dem Namen nehmen, Wert unter 100 EUR (Zählung,
    Platzhalter 1,00) weglassen; None, wenn kein Name bleibt."""
    roh, ort_aus = a.name, None
    if (m := _AN_AUS_ORT.match(roh or "")) is not None:
        roh, ort_aus = m.group("n"), m.group("o")
    name = auftragnehmer_name(roh)
    if name is None:
        return None
    plz_roh, ort_roh = a.plz, a.ort
    if plz_roh and ort_roh and not re.search(r"\d", plz_roh) and re.fullmatch(r"\d{4,5}", ort_roh.strip()):
        plz_roh, ort_roh = ort_roh.strip(), plz_roh  # vertauscht („Herford“ / „32051“, doe; 13.12.2026)
    plz = m.group(0) if plz_roh and (m := re.search(r"\d{4,5}", plz_roh)) else plz_roh
    if plz in _PLZ_PLATZHALTER:
        plz = None
    if plz and (ohne := _ohne_strasse(name)) != name:
        name = auftragnehmer_name(ohne)  # Straße und Hausnummer vor PLZ und Ort (siehe ``_AN_STRASSE_HINTEN``)
        if name is None:
            return None
    ort = auftragnehmer_ort(plz, ort_roh, a.land) if ort_roh else None
    if ort and auftragnehmer_name(ort) is None:
        ort = None
    ort = ort or ort_aus
    if ort is None and (rk := _AN_RF_KOMMA_ORT.match(name)) is not None and _verzeichnis().kandidaten(rk.group("o")):
        name, ort = rk.group("n"), rk.group("o")
    bad = _AN_BAD_HINTEN.match(name)
    if (bad is None and (b2 := _AN_BAD_HINTEN_2.match(name)) is not None and not _AN_BAD_KEIN_NAME.search(b2.group("n"))
            and ort in (None, b2.group("o"))):  # „Gauß Heizung Bad Klima“ mit Ort Altensteig bleibt
        bad = b2
    if bad is not None:
        name, ort = bad.group("n"), ort or bad.group("o")  # „Ecovent GmbH Bad Säckingen“ (kommunal-hirsch-woelfl, 11.12.2026)
    if ort and name.endswith(", " + ort) and len(name) - len(ort) > 5:
        name = name[: -len(ort)].strip(" ,;:-–/")  # „Steinberg-Elektroanlagen, Grabow“ (nicht „Stadtwerke Unna“)
    wert = a.wert if a.wert is not None and a.wert >= 100 else None
    if (name, plz, ort, wert) == (a.name, a.plz, a.ort, a.wert):
        return a
    return a.model_copy(update={"name": name, "plz": plz, "ort": ort, "wert": wert})


AUFTRAGSWERT_MINDEST = 100.0  # darunter Platzhalter bzw. Zählung (eForms 0,01 und 1,00 EUR; Befund 10.12.2026: 734 doe-Vergaben unter 100 EUR)


def auftragswert_aus_auftragnehmern(liste: list[Auftragnehmer]) -> float | None:
    """Vergebener Gesamtwert als Summe der Werte je Auftragnehmer (10.12.2026), wenn jeder einen Wert trägt und kein Los zweimal
    vorkommt (mehrere Gewinner desselben Loses, z. B. Rahmenvereinbarung mit drei Partnern: deren Angebote addieren sich nicht)."""
    if not liste or any(a.wert is None or a.wert < AUFTRAGSWERT_MINDEST for a in liste):
        return None
    lose = [a.los_nr for a in liste]
    if len(set(lose)) != len(lose):
        return None
    return round(sum(a.wert for a in liste), 2)


# Befund 16.12.2026: „GmbH & Co. KG“ bzw. „GmbH u. Co. KG“ am „&“/„u.“ in zwei Auftragnehmer zerlegt (ratssysteme-sessionnet 152541
# „Sportstättenbau Garten-Moser GmbH“ + „Co. KG“, 152576 „Rossaro Bauunternehmung GmbH“ + „Co. KG“, 180388 „Wilhelm Barth GmbH“ +
# „Co. KG“; 3 Zeilen im Bestand, alle aus dem Ratssystem-Leser, der den Namen an der ersten Rechtsform beendet und „Co. KG“ als eigene
# Rechtsform findet). Ein Eintrag, der nur aus „Co. KG“ (KGaA, OHG) besteht, ist der Rest des Eintrags davor: dorthin zurück, mit
# „&“ verbunden; ohne passenden Eintrag davor ist er kein Name. „&“ in anderen Namen trennt nie („Kälte- & Klimatechnik Beichler GmbH“).
_AN_NUR_CO = re.compile(r"(?i)^\s*(?:&|\+|und|u\.)?\s*(?P<co>Co\.?\s*(?:KGaA|KG|OHG))\s*$")
_AN_VOR_CO = re.compile(r"\b(?:GmbH|mbH|AG|SE|UG(?:\s*\(haftungsbeschränkt\))?|Verwaltungs-?\s*GmbH)\s*(?:&|\+|und|u\.)?$")


def _co_zurueck(liste: list[Auftragnehmer]) -> list[Auftragnehmer]:
    """„X GmbH“ + „Co. KG“ (gleiches Los) → „X GmbH & Co. KG“ (siehe ``_AN_NUR_CO``)."""
    aus: list[Auftragnehmer] = []
    for a in liste:
        m = _AN_NUR_CO.match(a.name or "")
        if m and aus and aus[-1].los_nr == a.los_nr and _AN_VOR_CO.search((aus[-1].name or "").strip()):
            v = aus[-1]
            stamm = re.sub(r"\s*(?:&|\+|und|u\.)$", "", (v.name or "").strip())
            aus[-1] = v.model_copy(update={"name": f"{stamm} & {m.group('co')}", "plz": v.plz or a.plz, "ort": v.ort or a.ort,
                                           "land": v.land or a.land, "wert": v.wert if v.wert is not None else a.wert})
            continue
        aus.append(a)
    return aus


def auftragnehmer_liste(liste: list[Auftragnehmer]) -> list[Auftragnehmer]:
    """Bereinigte Liste ohne Leere und ohne Doppelte (gleicher Name und Los); „Co. KG“ allein gehört zum Eintrag davor."""
    aus: list[Auftragnehmer] = []
    gesehen: set[tuple[str, str | None]] = set()
    for a in _co_zurueck(liste):
        b = auftragnehmer_bereinigt(a)
        if b is None or (b.name.casefold(), b.los_nr) in gesehen:
            continue
        gesehen.add((b.name.casefold(), b.los_nr))
        aus.append(b)
    return aus


# Auftraggeber selbst als Auftragnehmer (Bestand 13.12.2026): „Landratsamt Oberallgäu“ bei Landratsamt Oberallgäu (meinauftrag-rib, bayvebe),
# „RWTH Aachen University DE“ bei RWTH Aachen University (evergabe-nrw, 2), „J Stadt Barth Forstbetrieb …“ bei Stadt Barth. Nur Namen einer
# Behörde bzw. Körperschaft ohne Rechtsform: „Osel Bohr GmbH“ bei „Osel Bohr GmbH“ (staatsanzeiger 89968) ist der richtige Gewinner, dort
# ist der Auftraggeber falsch gelesen; „Mobil ISC GmbH“ (doe, Inhouse-Zusammenarbeit) steht so in der Quelle
_AN_OEFFENTLICH = re.compile(r"(?i)amt\b|ämter|\bstadt\b|gemeinde|landkreis|\bkreis\b|universit|hochschule|ministeri|verwaltung|behörde|regierung|"
                             r"\bbezirk|freistaat|zweckverband|landesbetrieb|staatsbetrieb")
_AN_RF_WORT = re.compile(r"\b(?:GmbH|mbH|AG|KG|SE|GbR|OHG|UG|eG|gGmbH|e\.\s?K\.?|e\.\s?V\.|Inc\.|Ltd\.?)(?![\wäöü])")


def _an_kern(text: str) -> str:
    return re.sub(r"[^a-z0-9äöüß]", "", html_modul.unescape(text or "").lower())


def _rollen_vertauscht(a: Auftragnehmer, auftraggeber_name: str) -> bool:
    """Behörde als Gewinner, weil die Quelle Auftraggeber und Gewinner vertauscht (siehe ``_AN_BEHOERDE_ALS_AG``)."""
    if _AN_RF_WORT.search(a.name):
        return False
    if _AG_PRUEFSTELLE.search(auftraggeber_name):
        return bool(_AN_OEFFENTLICH.search(a.name))
    return bool(_AG_RECHTSFORM.search(auftraggeber_name) and _AN_BEHOERDE_ALS_AG.search(a.name))


# Vertauschte Rollen in eForms (Befund 14.12.2026): doe 159424 nennt als Beschaffer die „Vergabekammer Südbayern bei der Regierung von
# Oberbayern“ und als Bieter die „Gemeinde Kochel a.See“ (Gigabit-Konzession der Gemeinde); doe 32540 (Auftragsänderung) als Beschaffer
# „Linkamp Gmbh“ und als Bieter „Kreis Recklinghausen, der Landrat“ (Schadstoffsanierung des Kreises). Der Gewinner ist dann in Wahrheit der
# Auftraggeber; er fällt weg (der wahre Gewinner steht nirgends bzw. ist der falsche Auftraggeber, der bleibt, wie die Quelle ihn nennt).
# Nur in zwei engen Fällen: Auftraggeber ist eine Prüfstelle (``_AG_PRUEFSTELLE``; ein Ministerium vergibt zu Recht an eine Hochschule) und
# der Gewinner eine Behörde ohne Rechtsform;
# Auftraggeber mit Rechtsform und der Gewinner in der Amtsbezeichnung eines Auftraggebers („…, der Landrat“, „Landratsamt …“). Eine
# Hochschule bzw. ein Klinikum als Gewinner einer GmbH bleibt (doe 27324 „Universitätsklinikum Ulm“, service-bund 131072).
_AN_BEHOERDE_ALS_AG = re.compile(r"(?i)\bder\s+(?:landrat|landrätin|oberbürgermeister(?:in)?|bürgermeister(?:in)?|oberkreisdirektor)\b"
                                 r"|^(?:landratsamt|kreisverwaltung|stadtverwaltung|gemeindeverwaltung|kreisausschuss|magistrat\s+der)\b")
_AG_PRUEFSTELLE = re.compile(r"(?i)\bvergabekammer\b|\bvergabesenat\b|vergabeprüfstelle|nachprüfungs(?:stelle|behörde)|überprüfungsstelle|\bbundeskartellamt\b")
_AG_RECHTSFORM = re.compile(r"\b(?:(?i:gmbh|mbh|ggmbh)|AG|KG|SE|GbR|OHG|UG)(?![\wäöü])")


def ist_pruefstelle(name: str | None) -> bool:
    """Vergabekammer, Vergabesenat, Nachprüfungsstelle … (``_AG_PRUEFSTELLE``): nie Auftraggeber einer Vergabe (Befund 14.12.2026)."""
    return bool(name and _AG_PRUEFSTELLE.search(name))


def ist_behoerde_ohne_rechtsform(name: str | None) -> bool:
    """Behörde bzw. Körperschaft (``_AN_OEFFENTLICH``) ohne Rechtsform („Gemeinde Kochel a.See“, nicht „Stadtwerke … GmbH“)."""
    return bool(name and _AN_OEFFENTLICH.search(name) and not _AN_RF_WORT.search(name))


_AG_TITEL_BEHOERDE = re.compile(r"(?i)(?:stadt|gemeinde|kreis|amt|verband|bezirk|universität|hochschule)\b")


def auftraggeber_aus_titel(titel: str | None) -> str | None:
    """Behörde vor dem Doppelpunkt des Titels („Bundesstadt Bonn: Ernst-Moritz-Arndt-Gymnasium …“), höchstens acht Wörter, ohne
    Rechtsform und keine Prüfstelle; sonst None."""
    if not titel or ":" not in titel:
        return None
    kopf = titel.split(":", 1)[0].strip()
    if (4 <= len(kopf) <= 80 and len(kopf.split()) <= 8 and _AG_TITEL_BEHOERDE.search(kopf) and not _AN_RF_WORT.search(kopf)
            and not ist_pruefstelle(kopf) and not re.search(r"\d", kopf)):
        return kopf
    return None


def ohne_auftraggeber(liste: list[Auftragnehmer], auftraggeber_name: str | None) -> list[Auftragnehmer]:
    """Liste ohne Einträge, die der Auftraggeber selbst sind (``_AN_OEFFENTLICH``, siehe oben): Name gleich dem Auftraggeber oder ihn
    enthaltend, eine Behörde bzw. Körperschaft, keine Rechtsform; ohne Behörden bei vertauschten Rollen (``_rollen_vertauscht``, 14.12.2026)."""
    ag = _an_kern(auftraggeber_name)
    if len(ag) < 6:
        return liste
    return [a for a in liste
            if not (ag in _an_kern(a.name) and _AN_OEFFENTLICH.search(a.name) and not _AN_RF_WORT.search(a.name))
            and not _rollen_vertauscht(a, html_modul.unescape(auftraggeber_name))]


class Los(BaseModel):
    model_config = ConfigDict(extra="forbid")

    los_nr: NichtLeer = Field(description="Losnummer oder Los-Kennung der Quelle, z. B. LOT-0001 oder 3")
    titel: str | None = None
    beschreibung: str | None = None
    cpv_codes: list[CpvCode] = Field(default_factory=list)
    nuts_codes: list[NutsCode] = Field(default_factory=list)
    ausfuehrungsbeginn: date | None = None
    ausfuehrungsende: date | None = None


# --- Hauptmodell -----------------------------------------------------------------------------

KERNFELDER: tuple[str, ...] = (
    "quelle",
    "quell_id",
    "quell_url",
    "abgerufen_am",
    "inhalts_hash",
    "version",
    "bekanntmachungsart",
    "titel",
    "auftraggeber_name",
    "sprache",
)

# Die 27 fachlichen Zielfelder (PROJEKTPLAN.md Abschnitt 5, GOAL.md Abschnitt 5), in der
# Reihenfolge der Vorlage. Bekanntmachungsart und Titel sind zugleich Kernfelder; Kategorien
# sind abgeleitet. Die übrigen 24 sind optionale Modellfelder.
ZIELFELDER: tuple[str, ...] = (
    "bekanntmachungsart",  # 1 (Kernfeld)
    "eu",  # 2
    "ted_nummer",  # 3
    "original_nr",  # 4
    "referenznummer",  # 5
    "auftraggeber",  # 6 (Name als Kernfeld auftraggeber_name, Anschrift hier)
    "kontakt",  # 7
    "verfahrensart",  # 8
    "vergabeordnung",  # 9
    "angebot_elektronisch",  # 10
    "signatur",  # 11 (fortgeschritten / qualifiziert)
    "angebot_schriftlich",  # 12
    "ausfuehrungsorte",  # 13
    "nuts_codes",  # 14
    "titel",  # 15 (Kernfeld)
    "beschreibung",  # 16 (kurzbeschreibung / langbeschreibung)
    "cpv_codes",  # 17
    "lose",  # 18 (aufteilung_in_lose, lose, los_nr)
    "ausfuehrungsbeginn",  # 19
    "ausfuehrungsende",  # 20
    "nebenangebote",  # 21
    "vergabeunterlagen_url",  # 22
    "frist_anforderung_unterlagen",  # 23
    "angebotsfrist",  # 24
    "bindefrist",  # 25
    "eroeffnungstermin",  # 26
    "kategorien",  # 27 (abgeleitet)
)

ABGELEITETE_FELDER: tuple[str, ...] = ("auftragsart", "kategorien", "bundesland", "land")


BI_START = re.compile(r"^https?://(?:www\.|abruf\.)?bi-?medien\.de/?(?:start/?)?$", re.I)
# Bedienwörter der Quellseiten, die als eigene Zeile im Volltext stehen (Volltext-Stichprobe 08.12.2026: „Bitte warten...“ bei
# cosinex rund 7.400-mal, „Sie finden hier den Bekanntmachungstext … Drucken“ bei vergabe-hessen 388 und service-bund 17,
# „Zurück zur Übersicht“ 214, „Zur Übersicht Seite teilen“ erfurt, „Details Ausschreibungsunterlagen Login Registrierung“ bsr,
# „Vorlesen“). Nur ganze Zeilen, damit kein Satz der Bekanntmachung angeschnitten wird.
BEDIENZEILE = re.compile(
    r"^(?:Bitte warten\s*(?:\.{3}|…)?|Zurück zur Übersicht|Zur Übersicht(?: Seite teilen)?|Seite teilen|Teilen|"
    r"(?:Seite(?:ninhalt)? )?[Vv]orlesen|Seiteninhalt|(?:Seite )?[Dd]rucken|Ausdrucken|Zum Seitenanfang|Nach oben|back-to-top|"
    r"Details Ausschreibungsunterlagen Login Registrierung|Unterlagen & Nachrichten Drucken|"
    r"Sie finden hier den Bekanntmachungstext (?:des ausgewählten vergebenen Auftrags|zur ausgewählten Ausschreibung)\.?"
    r"(?: Unterlagen & Nachrichten)?(?: Drucken)?)$", re.I)
# dieselben Bedienwörter vorn in einer Zeile („Sie finden hier den Bekanntmachungstext … Drucken a) Öffentlicher Auftraggeber …“)
BEDIENVORSPANN = re.compile(r"^(?:Sie finden hier den Bekanntmachungstext (?:des ausgewählten vergebenen Auftrags|zur ausgewählten Ausschreibung)\.?"
                            r"(?: Unterlagen & Nachrichten)? Drucken |Bitte warten\s*(?:\.{3}|…) )", re.I)
BSR_BEDIENUNG = re.compile(r"(?m)^Details\nAusschreibungsunterlagen\nLogin\nRegistrierung$\n?")

# Volltext-Stichprobe 10.12.2026: weiche Trennstriche (U+00AD) und Zeichen ohne Breite trennen Wörter für die Suche
# („Ma­ler­ar­bei­ten“, service.bund 9.177 Einträge); sie fallen weg, ein weicher Trennstrich am Zeilenende verbindet die Silben.
# Seit 11.12.2026 hier (vorher ``importer/text.py``), damit das Modell sie für alle Quellen anwenden kann.
UNSICHTBAR = re.compile("[\u00ad\u200b\u200c\u200d\u2060\ufeff]")
WEICH_UMBRUCH = re.compile("\u00ad[ \t]*\n[ \t]*(?=[a-zäöüß])")
# ein unsichtbares Zeichen zwischen zwei Leerzeichen („hiervon \u200b Betriebs-“, doe): ein Leerzeichen bleibt
UNSICHTBAR_ZWISCHEN_LEER = re.compile("(?<=[ \u00a0])[\u00ad\u200b\u200c\u200d\u2060\ufeff]+[ \u00a0]")
# Befund 11.12.2026: Manche Vergabeplattformen schreiben in ihren eForms-Texten JEDEN Bindestrich als U+00AD. Stichprobe
# Datenservice (doe) 02.–10.12.2026: 20 von 5.844 Volltexten mit 1.374 Zeichen, fast alle sichtbare Bindestriche („PAK­Belastungen“,
# „Sanktions­VO“, „E­Mail“, „Mehr­ und Minderkosten“, „Teilnahme­bzw. Angebotsfrist“, „2­4 Wochen“, Aufzählungen „ ­ die
# Überprüfung“), nur 6 Silbentrennungen („Vergabever­fahren“); eForms-PDFs von meinauftrag-rib und vergabeplattform-berlin (51 von
# 243 jüngsten): „zentrale­vergabestelle@stadt.wuppertal.de“, „www.rheda­wiedenbrueck.de“, „Rheda­Wiedenbrück“, GUIDs
# „464b1bb7­2388­44c4…“, „MfN­41­2026“, „Bewerber­\nbzw.“. Wegnehmen machte daraus Müll („RhedaWiedenbrück“, falsche E-Mail-Adressen
# und Links, „Bewerberbzw.“).
# 13.12.2026 (Probelauf ``trennstriche`` auf dem Server, 832 Zeilen): Die Entscheidung je Text verlor in Texten ohne eindeutiges
# Signal echte Bindestriche („Vergabe­Nr.: 2026­UvgO­012“ → „VergabeNr.: 2026UvgO012“, „Stadt Erkelenz ­ Der Bürgermeister“,
# „Mo­ Fr“). Seitdem entscheidet jedes Vorkommen für sich (``trennstriche_aufgeloest``):
# * zwischen zwei Kleinbuchstaben (auch über einen Zeilenumbruch) ist es eine Silbentrennung und fällt weg („Ver­pflichtungen“,
#   „Ausschrei­\nbung“) – außer vor „und/oder/bzw./sowie“ (Ergänzungsstrich „Teilnahme­bzw.“) und in E-Mail-Adressen, Links und
#   Kennungen aus Hexziffern („zentrale­vergabestelle@…“, „www.rheda­wiedenbrueck.de“, GUIDs), dort „-“;
# * überall sonst (neben Ziffer, Leerzeichen, Satzzeichen, HTML-Tag, vor einem Großbuchstaben, am Zeilen- oder Textende) „-“:
#   „PAK­Belastungen“, „E­Mail“, „Rheda­Wiedenbrück“, „2­4 Wochen“, „Mehr­ und“, „ ­ die Überprüfung“ → „ - die Überprüfung“.
# Für Seitentexte (HTML ``&shy;``, 158 Fixtures, auch „Ki­Ta“, „Ga­La­Bau“) gilt das nicht: dort bleibt ``ohne_unsichtbare``.
WEICH = re.compile("\xad(?:[ \t]*\n[ \t]*(?=\\w))?")
ERGAENZUNG_DANACH = re.compile("(?:und|oder|bzw|sowie)\\b")
_ADRESSTEIL = re.compile("[^\\s<>\"'()\\[\\]„“,;&]*")
_ADRESSTEIL_VORN = re.compile("[^\\s<>\"'()\\[\\]„“,;&]*\\Z")
_ADRESSE = re.compile("@|://|^www\\.|\\w\\.(?:de|com|org|net|eu|info|nrw|bayern|berlin)(?:[/:]|$)|^[0-9a-f\xad-]*\\d[0-9a-f\xad-]*$", re.I)


def ohne_unsichtbare(text: str) -> str:
    """Text ohne weiche Trennstriche und Zeichen ohne Breite (Silben über einen weichen Zeilenumbruch verbunden)."""
    if not text:
        return text
    return UNSICHTBAR.sub("", UNSICHTBAR_ZWISCHEN_LEER.sub("", WEICH_UMBRUCH.sub("", text)))


# Nachrechnung 13.12.2026 (226 RIB-PDFs): auch zwischen Kleinbuchstaben ist U+00AD ein Bindestrich, wenn dasselbe Wort an anderer
# Stelle einen Bindestrich trägt („Ad­hoc­Kommunikationskanal“, „in­the-Loop“), in eForms-Codes („für:other­sme#“) und in Kürzeln
# aus lauter kurzen Teilen („vob­a­eu“)
_BINDESTRICH_WORT = re.compile("(?<![a-zäöüß\xad])\xad|\xad(?![a-zäöüß\xad])|-(?=\\w)|(?<=\\w)[:#_=](?=\\w)")


def _in_adresse(text: str, start: int, ende: int) -> bool:
    """Steht die Stelle in einer E-Mail-Adresse, einem Link, einer Kennung aus Hexziffern (GUID), einem Code oder einem Wort, das
    sonst einen Bindestrich trägt (``_BINDESTRICH_WORT``)?"""
    vorn = _ADRESSTEIL_VORN.search(text, max(0, start - 120), start)
    links, rechts = (vorn.group() if vorn else ""), _ADRESSTEIL.match(text, ende).group()
    teil = links + rechts
    if _ADRESSE.search(teil) or _BINDESTRICH_WORT.search(teil):
        return True
    teile = (links + "\xad" + rechts).split("\xad")
    # „vob­a­eu“: Teile aus höchstens drei Buchstaben, einer davon nur einer (nicht „Ma­ler­ar­bei­ten“)
    return len(teile) >= 3 and all(len(t) <= 3 for t in teile) and any(len(t) == 1 for t in teile)


def trennstriche_aufgeloest(text: str) -> str:
    """Weiche Trennstriche eines eForms- oder PDF-Texts (auch der HTML-Anzeigefassung) je Vorkommen: zwischen zwei Kleinbuchstaben
    eine Silbentrennung (fällt weg), sonst ein Bindestrich „-“ (siehe oben); Zeichen ohne Breite fallen immer weg."""
    if not text:
        return text
    if "\xad" in text:
        text = re.sub("-\xad+|\xad+-", "-", text)

        def ersetzen(m: re.Match[str]) -> str:
            vor = text[m.start() - 1] if m.start() else ""
            nach = text[m.end()] if m.end() < len(text) else ""
            if (vor.isalpha() and vor.islower() and nach.isalpha() and nach.islower()
                    and not ERGAENZUNG_DANACH.match(text, m.end()) and not _in_adresse(text, m.start(), m.end())):
                return ""
            return "-" + m.group()[1:]  # Zeilenumbruch bleibt

        text = WEICH.sub(ersetzen, text)
    return ohne_unsichtbare(text)


def volltext_bereinigt(text: str) -> str:
    """Volltext ohne Bedienwörter der Quellseite und mit aufgelösten HTML-Entitäten (``&amp;`` bei evergabe-online)."""
    if ENTITAET.search(text):
        text = html_modul.unescape(text)
    text = ohne_unsichtbare(text)  # 11.12.2026: auch für Seitentexte, die nicht über ``html_hilfen.bekanntmachung`` kommen
    text = BSR_BEDIENUNG.sub("", text)
    zeilen = [BEDIENVORSPANN.sub("", z) for z in text.split("\n") if not BEDIENZEILE.match(z.strip())]
    return re.sub(r"\n{3,}", "\n\n", "\n".join(zeilen)).strip()


SUBREPORT_PDF = re.compile(r"^https?://www\.subreport-elvis\.de/download/bund/(E\d+)/\d+/bekanntmachung\.pdf$")


class Bekanntmachung(BaseModel):
    """Eine Version einer Bekanntmachung, wie sie der Parser einer Plattform liefert."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    # Kernfelder (Pflicht)
    quelle: Kennung = Field(description="Plattform-Kennung aus platforms.md bzw. config/<kennung>.yaml")
    quell_id: NichtLeer = Field(description="Stabile ID der Bekanntmachung auf der Plattform")
    quell_url: str = Field(pattern=r"^https?://", description="URL der Bekanntmachung")
    abgerufen_am: Zeitpunkt
    inhalts_hash: Sha256 = Field(description="SHA-256 der Rohdatei")
    version: int = Field(ge=1, description="Laufende Nummer je (quelle, quell_id); Berichtigungen erhöhen sie")
    bekanntmachungsart: Bekanntmachungsart
    titel: NichtLeer
    auftraggeber_name: NichtLeer
    sprache: Sprache = Field(description="Originalsprache, ISO-639-1")

    # Zielfelder: Kopf / Identifikation
    eu: bool | None = Field(default=None, description="EU-weite Bekanntmachung (oberhalb der Schwelle)")
    ted_nummer: TedNummer | None = None
    original_nr: str | None = Field(default=None, description="Quell-ID der berichtigten Bekanntmachung (nur Berichtigung)")
    referenznummer: str | None = Field(default=None, description="Referenz-/Vergabenummer des Auftraggebers")
    eforms_notice_type: str | None = Field(default=None, description="eForms-Code notice-type, falls die Quelle ihn liefert")
    # Aufhebung (29.11.2026, model/aufhebung.py); nicht Teil der 27 Zielfelder
    aufhebung: Literal["ganz", "teilweise"] | None = Field(default=None, description="Lose ohne Zuschlag laut Quelle (eForms BT-142)")
    # Verfahrensketten (27.11.2026, importer/gruppen.py); nicht Teil der 27 Zielfelder
    verfahrenskennung: str | None = Field(default=None, description="Verfahrens-ID der Quelle (eForms BT-04, ContractFolderID)")
    vorgaenger_bekanntmachungen: list[str] = Field(default_factory=list, description="IDs früherer Bekanntmachungen desselben Verfahrens (eForms BT-125)")

    # Zielfelder: Auftraggeber & Verfahren
    auftraggeber: Adresse | None = None
    kontakt: Kontakt | None = None
    verfahrensart: str | None = Field(default=None, description="Verfahrensart im Wortlaut der Quelle")
    verfahrensart_eforms: VerfahrensartEforms | None = Field(default=None, description="eForms-Code procurement-procedure-type")
    vergabeordnung: Vergabeordnung | None = None

    # Zielfelder: Angebotsabgabe
    angebot_elektronisch: bool | None = None
    signatur_fortgeschritten: bool | None = None
    signatur_qualifiziert: bool | None = None
    angebot_schriftlich: bool | None = None

    # Zielfelder: Ort & Inhalt
    ausfuehrungsorte: list[str] = Field(default_factory=list)
    nuts_codes: list[NutsCode] = Field(default_factory=list)
    kurzbeschreibung: str | None = None
    langbeschreibung: str | None = None
    cpv_codes: list[CpvCode] = Field(default_factory=list, description="Erster Eintrag ist der Haupt-CPV")
    aufteilung_in_lose: bool | None = None
    lose: list[Los] = Field(default_factory=list)
    los_nr: str | None = Field(default=None, description="Los-Nr., wenn die Bekanntmachung nur ein Los betrifft")

    # Zielfelder: Termine & Fristen
    ausfuehrungsbeginn: date | None = None
    ausfuehrungsende: date | None = None
    nebenangebote: bool | None = None
    vergabeunterlagen_url: str | None = None
    frist_anforderung_unterlagen: Zeitpunkt | None = None
    angebotsfrist: Zeitpunkt | None = None
    bindefrist: date | None = None
    eroeffnungstermin: Zeitpunkt | None = None

    # Weitere Angaben der Quelle (nicht Teil der 27, aber für Abgleich und Anzeige nötig)
    teilnahmefrist: Zeitpunkt | None = Field(default=None, description="Frist für Teilnahmeanträge (BT-1311) bei Verfahren mit Teilnahmewettbewerb")
    veroeffentlicht_am: Zeitpunkt | None = Field(default=None, description="Veröffentlichung auf der Plattform")
    auftragswert: float | None = Field(default=None, ge=0, description="Geschätzter oder vergebener Wert in EUR")
    # Ex post (07.12.2026, Arbeitsplan des Nutzers Punkt 2): beauftragte Unternehmen; nicht Teil der 27 Zielfelder
    auftragnehmer: list[Auftragnehmer] = Field(default_factory=list, description="Beauftragte Unternehmen einer Vergabe")

    # Volltext der Bekanntmachung (Suche, Anzeige, Kategorien); nicht Teil der 27 Zielfelder
    volltext: str | None = Field(default=None, description="Vollständiger, aufbereiteter Bekanntmachungstext")
    volltext_quelle: VolltextQuelle | None = Field(default=None, description="Herkunft des Volltexts: seite, pdf oder eforms")
    # Anzeigefassung des Bekanntmachungs-PDFs (importer/pdf_struktur.py, 27.11.2026): alle Optionen mit ☒/☐,
    # Formularwerte, Tabellen; bei Herkunft eforms (28.11.2026) die Abschnitte mit Überschriften (model/eforms.py)
    volltext_html: str | None = Field(default=None, description="HTML-Anzeigefassung des PDF- oder eForms-Volltexts")
    # Leistungstext: die Beschreibung der Leistung, getrennt vom übrigen Text (importer/leistung.py);
    # beim Import ermittelt, Grundlage der Kategorien
    leistungstext: str | None = Field(default=None, description="Beschreibung der geforderten Leistung")
    leistungstext_quelle: LeistungstextQuelle | None = Field(default=None, description="Herkunft: pdf (Abschnitt des Bekanntmachungs-PDFs) oder beschreibung (Beschreibung der Quelle)")

    # Abgeleitet
    auftragsart: Auftragsart = "unbekannt"
    kategorien: list[str] = Field(default_factory=list, description="Kategorien aus dem Katalog (Abschnitt 9)")
    bundesland: Bundesland | None = None
    land: Land = "DE"

    @model_validator(mode="after")
    def _regeln(self) -> "Bekanntmachung":
        if self.bekanntmachungsart == "berichtigung" and not self.original_nr:
            raise ValueError("Eine Berichtigung braucht die Original-Nr. der berichtigten Bekanntmachung")
        if self.ted_nummer and self.eu is False:
            raise ValueError("TED-Nummer gesetzt, aber eu = False")
        if not self.volltext:
            self.volltext, self.volltext_quelle = None, None
        elif self.volltext_quelle is None:
            raise ValueError("Volltext ohne Angabe der Herkunft (volltext_quelle)")
        if self.volltext_quelle not in ("pdf", "eforms") or not self.volltext_html:
            self.volltext_html = None
        self._bereinigen()
        if not self.leistungstext:
            self.leistungstext, self.leistungstext_quelle = None, None
        elif self.leistungstext_quelle is None:
            raise ValueError("Leistungstext ohne Angabe der Herkunft (leistungstext_quelle)")
        if self.aufteilung_in_lose is None and len(self.lose) > 1:
            self.aufteilung_in_lose = True
        if self.bundesland is None and self.land == "DE":
            self.bundesland = bundesland_aus_nuts(self.nuts_codes)
        # 04.12.2026 (RIB 621047 „11.01.2027 bis 28.07.2026“): Ein Zeitraum, dessen Ende vor dem Beginn liegt, ist ein Fehler der
        # Quelle; welches Datum falsch ist, lässt sich nicht sagen. Wie bei Sachsen-Anhalt (25.11.2026) gilt keins von beiden,
        # statt die ganze Bekanntmachung zu verwerfen. Die Rohdatei und der Volltext behalten den Originalwert.
        if (
            self.ausfuehrungsbeginn
            and self.ausfuehrungsende
            and self.ausfuehrungsende < self.ausfuehrungsbeginn
        ):
            self.ausfuehrungsbeginn, self.ausfuehrungsende = None, None
        return self

    def _bereinigen(self) -> None:
        """Allgemeine Korrekturen für alle Quellen (Datenprüfung 26.11.2026); die Rohdatei behält den Originalwert."""
        for name in ("titel", "auftraggeber_name", "kurzbeschreibung", "langbeschreibung", "verfahrensart"):
            wert = getattr(self, name)
            if wert and ENTITAET.search(wert):
                setattr(self, name, html_modul.unescape(wert).strip())
        if self.volltext and self.volltext_quelle == "seite":
            self.volltext = volltext_bereinigt(self.volltext) or None
            if not self.volltext:
                self.volltext_quelle = None
        elif self.volltext:
            # eForms (doe) und PDF (11.12.2026, seit 13.12. je Vorkommen): weiche Trennstriche nach ``trennstriche_aufgeloest``, ebenso in
            # der Anzeigefassung und bei eForms in den Beschreibungen derselben Bekanntmachung
            self.volltext = trennstriche_aufgeloest(self.volltext).strip() or None
            if self.volltext_html:
                self.volltext_html = trennstriche_aufgeloest(self.volltext_html)
            if self.volltext_quelle == "eforms":
                for name in ("kurzbeschreibung", "langbeschreibung", "leistungstext"):
                    wert = getattr(self, name)
                    if wert and UNSICHTBAR.search(wert):
                        setattr(self, name, trennstriche_aufgeloest(wert).strip() or None)
            if not self.volltext:
                self.volltext_quelle, self.volltext_html = None, None
        if self.auftraggeber is not None:
            for name in ("strasse", "ort"):
                wert = getattr(self.auftraggeber, name)
                if wert and ENTITAET.search(wert):
                    setattr(self.auftraggeber, name, html_modul.unescape(wert).strip())
            plz_normalisieren(self.auftraggeber)
        # Befund 14.12.2026: die Quelle nennt die Vergabekammer als Auftraggeber (vmp-rheinland 55414–55416: Projektraum und
        # Verfahrensangaben „Vergabekammer Westfalen“, Titel „Bundesstadt Bonn: Ernst-Moritz-Arndt-Gymnasium …“). Steht vor dem Titel
        # eine Behörde mit Doppelpunkt, ist sie der Auftraggeber; die Anschrift gehört zur Vergabekammer und fällt weg
        if ist_pruefstelle(self.auftraggeber_name) and (ag := auftraggeber_aus_titel(self.titel)):
            self.auftraggeber_name, self.auftraggeber = ag, None
        # Übernahmen von subreport ELViS nennen statt der Vergabeunterlagen das Bekanntmachungs-PDF (2.309 Meldungen des
        # Datenservice, 30.11.2026); die Unterlagen liegen unter derselben Nummer bei subreport.de (so steht es im PDF)
        if self.vergabeunterlagen_url and (m := SUBREPORT_PDF.match(self.vergabeunterlagen_url)):
            self.vergabeunterlagen_url = f"https://www.subreport.de/{m.group(1)}"
        # Kennung auf bi-medien.de nur im Text („unter dem Code D463584918“) oder Link nur auf die Startseite (1.12.2026)
        if not self.vergabeunterlagen_url or BI_START.match(self.vergabeunterlagen_url):
            from ausschreibungen.model.bi_codes import unterlagen_url

            self.vergabeunterlagen_url = unterlagen_url(self.volltext) or self.vergabeunterlagen_url
        # eForms meldet 0, wenn kein Wert veröffentlicht wird (1.430 Datensätze des Datenservice); 10.12.2026: ebenso Platzhalter unter
        # 100 EUR (0,01 bzw. 1,00 EUR „fiktiver Wert“, 734 doe-Vergaben, 15 vergabeplattform-bwi), wie beim Wert je Auftragnehmer
        if self.auftragswert is not None and self.auftragswert < AUFTRAGSWERT_MINDEST:
            self.auftragswert = None
        # Veröffentlichung in der Zukunft ist ein Lesefehler (z. B. Leistungsbeginn statt Datum)
        # (14 Tage Spielraum für Zeitzonen und Dateizeiten; Düsseldorf lag Monate voraus)
        if self.veroeffentlicht_am is not None and self.veroeffentlicht_am > self.abgerufen_am + timedelta(days=14):
            self.veroeffentlicht_am = None
        # Fristen mehr als fünf Jahre nach Veröffentlichung bzw. Abruf: Tippfehler (3036) oder Platzhalter (2099)
        bezug = max(self.veroeffentlicht_am or self.abgerufen_am, self.abgerufen_am)
        for name in ("angebotsfrist", "teilnahmefrist", "eroeffnungstermin", "frist_anforderung_unterlagen"):
            wert = getattr(self, name)
            if wert is not None and wert > bezug + timedelta(days=5 * 366):
                setattr(self, name, None)
        # 09.12.2026 (Hinweis des Nutzers, 145668): Eine Vergabebekanntmachung, deren Angebots- oder Teilnahmefrist erst nach ihrer
        # Veröffentlichung und dem Abruf endet, trägt einen Platzhalter (Staatsanzeiger-Meldungen an den Datenservice: Frist drei
        # Monate nach der Meldung, 126 Datensätze). Ein vergebener Auftrag hat keine offene Frist.
        if self.bekanntmachungsart == "vergabebekanntmachung":
            for name in ("angebotsfrist", "teilnahmefrist"):
                wert = getattr(self, name)
                if wert is not None and wert > bezug + timedelta(days=1):
                    setattr(self, name, None)

    # --- eForms-Zuordnung (keine eigenen Felder) ---

    @property
    def notice_type(self) -> str:
        """eForms notice-type: Code der Quelle oder Standardwert je Bekanntmachungsart."""
        return self.eforms_notice_type or NOTICE_TYPE_STANDARD[self.bekanntmachungsart]

    @property
    def procedure_type(self) -> str | None:
        """eForms procurement-procedure-type (Zuordnung von verfahrensart_eforms)."""
        return self.verfahrensart_eforms

    @property
    def lot_count(self) -> int:
        """Anzahl der Lose; 1, wenn die Quelle keine Lose ausweist."""
        return len(self.lose) or 1

    @property
    def publication_date(self) -> datetime | None:
        return self.veroeffentlicht_am

    @property
    def schluessel(self) -> tuple[str, str, int]:
        return (self.quelle, self.quell_id, self.version)


def bundesland_aus_nuts(nuts_codes: list[str]) -> str | None:
    """Bundesland aus dem ersten regional zuordenbaren deutschen NUTS-Code (dritte Stelle, NUTS 1);
    Extra-Regio (``DEZ…``) wird übersprungen."""
    for code in nuts_codes:
        if code.startswith("DE") and len(code) >= 3 and code[2] in NUTS1_BUNDESLAND:
            return NUTS1_BUNDESLAND[code[2]]
    return None


def optionale_zielfelder() -> list[str]:
    """Namen der Modellfelder, die zu den 27 Zielfeldern gehören und optional sind."""
    felder = set(Bekanntmachung.model_fields)
    ergebnis = []
    for name in ZIELFELDER:
        if name in KERNFELDER or name in ABGELEITETE_FELDER:
            continue
        if name == "signatur":
            ergebnis += ["signatur_fortgeschritten", "signatur_qualifiziert"]
        elif name == "beschreibung":
            ergebnis += ["kurzbeschreibung", "langbeschreibung"]
        elif name == "lose":
            ergebnis += ["aufteilung_in_lose", "lose", "los_nr"]
        else:
            ergebnis.append(name)
    fehlend = [n for n in ergebnis if n not in felder]
    if fehlend:
        raise RuntimeError(f"Zielfelder ohne Modellfeld: {fehlend}")
    return ergebnis
