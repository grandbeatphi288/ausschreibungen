"""Deutsche Bezeichnungen und Formatierung für die Weboberfläche (Phase 10)."""

from __future__ import annotations

from datetime import date, datetime
from html import escape
from zoneinfo import ZoneInfo

from markupsafe import Markup

from ausschreibungen.web.suche import MARKE_AN, MARKE_AUS, UMKREISE  # noqa: F401 - UMKREISE für die Vorlage

BERLIN = ZoneInfo("Europe/Berlin")

BEKANNTMACHUNGSARTEN = {
    "vorinformation": "Vorinformation",
    "auftragsbekanntmachung": "Auftragsbekanntmachung",
    "berichtigung": "Berichtigung",
    "vergabebekanntmachung": "Vergabebekanntmachung",
}
AUFHEBUNG = {"ganz": "aufgehoben", "teilweise": "teilweise aufgehoben"}
AUFTRAGSARTEN = {"lieferung": "Lieferung", "dienstleistung": "Dienstleistung", "bauleistung": "Bauleistung", "unbekannt": "unbekannt"}
BUNDESLAENDER = {
    "BW": "Baden-Württemberg", "BY": "Bayern", "BE": "Berlin", "BB": "Brandenburg", "HB": "Bremen", "HH": "Hamburg",
    "HE": "Hessen", "MV": "Mecklenburg-Vorpommern", "NI": "Niedersachsen", "NW": "Nordrhein-Westfalen",
    "RP": "Rheinland-Pfalz", "SL": "Saarland", "SN": "Sachsen", "ST": "Sachsen-Anhalt", "SH": "Schleswig-Holstein", "TH": "Thüringen",
}
SORTIERUNGEN = {"relevanz": "Relevanz", "frist": "Frist (nächste zuerst)", "veroeffentlicht": "Veröffentlichung (neueste zuerst)", "entfernung": "Entfernung (mit Umkreis)"}
ORT_HERKUNFT = {"ausfuehrungsort": "Ausführungsort", "auftraggeber": "Sitz des Auftraggebers"}
TEXTQUELLEN = {"seite": "Seite der Plattform", "pdf": "Bekanntmachungs-PDF", "eforms": "eForms (Datenservice)", "beschreibung": "Beschreibung der Quelle"}

# Reihenfolge und Bezeichnung der Felder in der Detailansicht; die übrigen folgen unter „Weitere Angaben“
FELDER = {
    "bekanntmachungsart": "Bekanntmachungsart",
    "auftragsart": "Auftragsart",
    "auftraggeber_name": "Auftraggeber",
    "auftraggeber": "Anschrift",
    "kontakt": "Kontakt",
    "referenznummer": "Vergabenummer",
    "verfahrensart": "Verfahrensart",
    "verfahrensart_eforms": "Verfahrensart (eForms)",
    "vergabeordnung": "Vergabeordnung",
    "eu": "EU-weit",
    "ted_nummer": "TED-Nummer",
    "original_nr": "berichtigt",
    "veroeffentlicht_am": "Veröffentlicht",
    "angebotsfrist": "Angebotsfrist",
    "teilnahmefrist": "Teilnahmefrist",
    "frist_anforderung_unterlagen": "Frist Unterlagen",
    "bindefrist": "Bindefrist",
    "eroeffnungstermin": "Eröffnungstermin",
    "ausfuehrungsbeginn": "Ausführungsbeginn",
    "ausfuehrungsende": "Ausführungsende",
    "auftragswert": "Auftragswert (EUR)",
    "cpv_codes": "CPV-Codes",
    "nuts_codes": "NUTS-Codes",
    "ausfuehrungsorte": "Ausführungsorte",
    "bundesland": "Bundesland",
    "land": "Land",
    "vergabeunterlagen_url": "Vergabeunterlagen",
    "angebot_elektronisch": "elektronische Angebote",
    "angebot_schriftlich": "schriftliche Angebote",
    "signatur_fortgeschritten": "fortgeschrittene Signatur",
    "signatur_qualifiziert": "qualifizierte Signatur",
    "nebenangebote": "Nebenangebote",
    "aufteilung_in_lose": "Aufteilung in Lose",
    "los_nr": "Los",
    "sprache": "Originalsprache",
    "eforms_notice_type": "eForms-Bekanntmachungstyp",
}
NICHT_IN_TABELLE = frozenset({"aufhebung", "titel", "kurzbeschreibung", "langbeschreibung", "lose", "kategorien", "volltext", "volltext_quelle", "volltext_html",
                              "leistungstext", "leistungstext_quelle", "quelle", "quell_id", "quell_url", "abgerufen_am", "inhalts_hash", "version"})


def zeitpunkt(wert: datetime | date | None, mit_uhrzeit: bool = True) -> str:
    if wert is None:
        return ""
    if isinstance(wert, datetime):
        if wert.tzinfo is not None:
            wert = wert.astimezone(BERLIN)
        if mit_uhrzeit and (wert.hour, wert.minute) != (0, 0):
            return wert.strftime("%d.%m.%Y %H:%M")
        return wert.strftime("%d.%m.%Y")
    return wert.strftime("%d.%m.%Y")


def wert(feld: str, inhalt) -> str:
    """Lesbarer Text für einen Feldwert der Detailansicht."""
    if inhalt is None or inhalt == [] or inhalt == "":
        return ""
    if isinstance(inhalt, bool):
        return "ja" if inhalt else "nein"
    if feld == "bekanntmachungsart":
        return BEKANNTMACHUNGSARTEN.get(inhalt, inhalt)
    if feld == "auftragsart":
        return AUFTRAGSARTEN.get(inhalt, inhalt)
    if feld == "bundesland":
        return BUNDESLAENDER.get(inhalt, inhalt)
    if feld == "auftragswert":
        return f"{inhalt:,.2f}".replace(",", " ").replace(".", ",").replace(" ", ".")
    if isinstance(inhalt, (datetime, date)):
        return zeitpunkt(inhalt)
    if isinstance(inhalt, list):
        return ", ".join(str(x) for x in inhalt)
    if isinstance(inhalt, dict):
        return ", ".join(str(v) for v in inhalt.values() if v not in (None, ""))
    return str(inhalt)


def hervorheben(text: str) -> Markup:
    """Auszug mit den Markierungen aus ``ts_headline``: HTML maskieren, Treffer als <mark>."""
    return Markup(escape(text).replace(MARKE_AN, "<mark>").replace(MARKE_AUS, "</mark>"))


def volltext_html(html: str) -> Markup:
    """Anzeigefassung des PDF-Volltexts unmaskiert, aber nur, wenn sie ausschließlich aus den Elementen von
    ``pdf_struktur.als_html`` besteht; sonst maskiert (Schutz, falls die Spalte je anders befüllt wird)."""
    from ausschreibungen.importer.pdf_struktur import html_unbedenklich

    return Markup(html) if html_unbedenklich(html) else Markup(f'<pre class="text">{escape(html)}</pre>')
