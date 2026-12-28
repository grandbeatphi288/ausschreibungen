"""Leere Felder aus dem Volltext füllen: Referenznummer, CPV-Codes, PLZ und Ort des Auftraggebers
(Datenprüfung 26.11.2026, Schritt 6; gemessen an 78.177 Volltexten); seit 07.12.2026 bei Vergaben das beauftragte
Unternehmen und der Auftragswert, wenn die Quelle sie beschriftet nennt (Arbeitsplan des Nutzers, Punkt 2).

Gefüllt wird nur, was die Quelle leer lässt; im Zweifel bleibt das Feld leer (mehrere Vergabenummern, Name des
Auftraggebers kommt im Adressblock nicht vor). Eine falsche Referenznummer würde fremde Bekanntmachungen zu einer
Gruppe verbinden (``gruppen.py``), deshalb nur beschriftete Werte am Zeilenanfang und in Formularköpfen.
"""

from __future__ import annotations

import html
import re

from ausschreibungen.importer.texterkennung import MARKE, echter_text
from ausschreibungen.importer.gruppen import kennwoerter, normalisieren, referenz
from ausschreibungen.model.schema import (
    _AN_AUS_ORT,
    _AN_NUR_CO,
    AN_FELDNAME,
    AUFTRAGSWERT_MINDEST,
    CPV_ABTEILUNGEN,
    Adresse,
    Auftragnehmer,
    Bekanntmachung,
    auftragnehmer_liste,
    auftragnehmer_name,
    auftragswert_aus_auftragnehmern,
    ohne_auftraggeber,
)

# --- Referenznummer ---------------------------------------------------------------------------

_VERGABENR = r"Vergabe\s?-?\s?(?:/\s?Projekt-?)?(?:nummer|Nr\b\.?)"
# vor der Beschriftung: Zeilenanfang, Buchstabe bzw. Nummer eines Formulars, Formularkopf mit Verfahrensart
_VOR = (r"^\s*(?:(?:[a-z]|\d{1,2})[.)]?\)?\s+)?(?:Nationale Ausschreibung nach [^:;]{2,60}? |(?:Verfahrens|Vergabe)art:? [^:;]{3,70}?[ ,;] ?|"
        r"UVgO;\s|Öffentliche Ausschreibung,\s|ggf\.\s?Losnummer,\s)?")
REFERENZ_STUFEN = tuple(
    re.compile(_VOR + label + r"(?P<trenner>\s*:\s*|\s+|$)(?P<wert>.*)$", re.I)
    for label in (_VERGABENR, r"Referenznummer der Bekanntmachung", r"(?:Ihre )?interne Kennung", r"Aktenzeichen")
)
# Kommunen, deren „Vergabenummer“ eine Haushaltsstelle ist (mehrere Vorhaben unter 787200 bzw. 21100500): kein Verfahren
NUMMER_IST_HAUSHALTSSTELLE = frozenset({"Stadt Walsrode", "Stadt Haslach im Kinzigtal"})
_AKTENPLAN = re.compile(r"\d{1,3}(?:\.\d{1,3}){1,5}")  # „01.09.03.11“: Aktenplan, kein einzelnes Verfahren
# was im selben Absatz auf die Nummer folgt
_REST = re.compile(
    r"\s*(?:;|\||\s[a-z]\)\s|\s\d{1,2}[.)]\s+[A-ZÄÖÜ]|\s(?:Bezeichnung|Maßnahme|Baumaßnahme|Titel|Auftragsgegenstand|Auftraggeber|Vergabeart|Leistung|Beschreibung|Gegenstand)\b"
    r"|\s(?:Aktenzeichen|Projekt|Bekanntmachungs-ID|Datum|Ort)\s*:).*$", re.I | re.S)
_BESCHRIFTUNG = re.compile(r"^[A-ZÄÖÜ][\w./ -]{2,40}:")


def _referenz_wert(text: str) -> str | None:
    wert = _REST.sub("", text.replace(" ", " ").replace(" ", " ") + " ").strip(" \t_.,:;*„“\"")
    wert = re.sub(r"\s*\(Veröffentlicht am.*$", "", wert, flags=re.I)
    if wert.startswith("(") and wert.endswith(")"):
        wert = wert[1:-1].strip()
    if not 4 <= len(wert) <= 60 or len(wert.split()) > 7 or not re.search(r"\d{2}", wert) or not referenz(wert):
        return None
    # Satz statt Nummer („sowie der Vergabenummer zu erfolgen“), Datum, Leerfeld, Verweis
    if len(re.findall(r"\b[a-zäöü]{4,}\b", wert)) > 1 or re.fullmatch(r"\d{1,2}\.\d{1,2}\.(?:20)?\d\d", wert) or re.fullmatch(r"(?:LOT|PAR|GLO)-\d+", wert) or ".." in wert or "@" in wert or "http" in wert:
        return None
    return wert


def referenz_aus_text(text: str) -> str | None:
    """Vergabenummer aus beschrifteten Zeilen; mehrere verschiedene in der besten Stufe (Lose, Sammeltexte) → None."""
    zeilen = text.split("\n")
    for muster in REFERENZ_STUFEN:
        werte: dict[str, str] = {}
        for i, zeile in enumerate(zeilen):
            m = muster.match(zeile)
            if not m:
                continue
            roh = m.group("wert").strip()
            if not roh and i + 1 < len(zeilen):
                roh = zeilen[i + 1].strip()
                if _BESCHRIFTUNG.match(roh):
                    continue
            wert = _referenz_wert(roh)
            if wert and not (muster is REFERENZ_STUFEN[-1] and _AKTENPLAN.fullmatch(wert)):
                werte.setdefault(normalisieren(wert, kompakt=True), wert)
        if len(werte) == 1:
            return next(iter(werte.values()))
        if werte:
            return None
    return None


# --- CPV --------------------------------------------------------------------------------------

_CPV_LABEL = re.compile(r"\bcpv\b[^\d\n;]{0,45}?(?:\(?BT-\d+\)?\s*)?[:)\s]\s*(?=\d{8})", re.I)
_CPV_CODE = re.compile(r"(?<![\d-])(\d{8})(-\d)?(?![\d])")
_CPV_HAUPT = re.compile(r"Haupt", re.I)
_CPV_WEITERE = re.compile(r"\s*(?:[^\d\n:;]{0,90}?)[,;]?\s*")


def cpv_aus_text(text: str) -> list[str]:
    """CPV-Codes hinter einer CPV-Beschriftung, Hauptcode zuerst. Weitere Codes zählen, solange zwischen ihnen nur
    Bezeichnungen ohne Doppelpunkt und Ziffern stehen („45112500 Erdbewegungsarbeiten, 45112200 Bodenabtrag“)."""
    haupt: list[str] = []
    weitere: list[str] = []
    zeilen_text = re.sub(r"(\bcpv[^\n\d]{0,40})\n(?=\d{8})", r"\1 ", text, flags=re.I)
    for m in _CPV_LABEL.finditer(zeilen_text):
        davor = zeilen_text[max(0, m.start() - 25) : m.end()]
        ziel = haupt if _CPV_HAUPT.search(davor) and not re.search(r"Weitere|Zusätzlich", davor, re.I) else weitere
        pos = m.end()
        while (c := _CPV_CODE.match(zeilen_text, pos)) is not None:
            if c.group(1)[:2] in CPV_ABTEILUNGEN:
                ziel.append(c.group(1) + (c.group(2) or ""))
            naechster = re.compile(r"[^\d\n:;]{0,90}?[, \n]\s*(?=\d{8}(?!\d))").match(zeilen_text, c.end())
            if naechster is None:
                break
            pos = naechster.end()
    ergebnis: list[str] = []
    for code in haupt + weitere:
        if code[:8] not in {e[:8] for e in ergebnis}:
            ergebnis.append(code)
    return ergebnis[:30]


# --- Auftraggeber-Adresse -----------------------------------------------------------------------

_ANKER = re.compile(
    r"Auftraggeber|Vergabestelle|auffordernde(?:n)? Stelle|Zuschlag erteilende(?:n)? Stelle|^\W*Bezeichnung\b|Beschaffer\b", re.I)
_STOPP = re.compile(
    r"Auftragnehmer|beauftragte[sn]? Unternehme|Zuschlagsempfänger|Bieter|Ort der (?:Ausführung|Leistung)|Ausführungsort|Erfüllungsort|Leistungsort|"
    r"Leistungserbringung|Nachprüf|Vergabekammer|Rechtsbehelf|Gegenstand|Verfahrensart|Vergabeart|Vergabeverfahren\b|Art und Umfang|Baumaßnahme|Maßnahme\b", re.I)
_PLZ_ORT = re.compile(r"(?<![\d.,/-])(?:D-)?(?P<plz>\d{5})\s+(?P<ort>[A-ZÄÖÜ][^\d\n|:;,]{1,60})")
_ORT_ENDE = re.compile(r"\s+(?:Tel|Fax|E-?Mail|Deutschland|Germany|Land\b|www|Internet|Straße|Telefon|NUTS|Postfach|Kontakt|Ansprech|Öffnungs|Postanschrift|Beschreibung|Gemeinde\b|\(Stufen|Name des|Auftragnehmer|Beauftragt|einzureichen|FD\b|mit de[nr]\b|i\.\s?A\.|Sachgebiet|Ingolstädter|\S*@|- Hochwasser|b\)|2\.).*$", re.I)
ADRESSE_ZEILEN = 9
_NICHT_NAME = re.compile(
    r"\bc/o\b[^\n]*|^\s*(?:Straße|Postanschrift|Anschrift)\b[^\n]*|\S+@\S+|(?:https?://|www\.)\S+|"
    r"(?:\b[A-ZÄÖÜ][\w-]*er[ \t]+)?(?:\b[A-ZÄÖÜ][\w-]*)?(?:[Ss]tr\.|[Ss]tra(?:ß|ss)e|[Aa]llee|[Cc]haussee|[Gg]asse)[ \t]*\d*", re.M)
# andere Art von Stelle als im Namen des Auftraggebers („Wasser- und Abwasserverband Osterholz“ / Landkreis Osterholz)
_ANDERE_STELLE = re.compile(r"Samtgemeinde|Zweckverband|(?:Ab)?[Ww]asserverband|Stadtwerke|Flecken\b", re.I)


def _kennwoerter_im(name: str, text: str) -> bool:
    woerter = kennwoerter(name)
    if any(len(w) >= 6 for w in woerter):
        woerter = {w for w in woerter if len(w) > 3}  # „Ems“ in „Ems-Nordsee“ kennzeichnet nichts
    # nur der Name zählt: ohne Vertretung („Samtgemeinde Weser-Aue c/o Landkreis Nienburg/Weser“), Straße („Altöttinger
    # Str. 1“) und E-Mail (Befund Sichtprüfung 28.11.2026)
    namen = _NICHT_NAME.sub(" ", text)
    if not re.search(r"\bZV\b", name) and any(m.group(0).lower()[:8] not in name.lower() for m in _ANDERE_STELLE.finditer(namen)):
        return False
    return bool(woerter & {w[:6] for w in normalisieren(namen).split()})


def adresse_aus_text(text: str, auftraggeber_name: str, gueltig=None) -> tuple[str, str] | None:
    """(PLZ, Ort) aus dem ersten Adressblock eines Auftraggebers, der ein Kennwort seines Namens enthält; ``gueltig``
    prüft die PLZ (Ortsverzeichnis). Ein anderer Name im Block (Bedarfsträger, Partneramt) ergibt nichts."""
    zeilen = text.split("\n")
    for i, zeile in enumerate(zeilen):
        anker = _ANKER.search(zeile)
        if anker is None:
            continue
        # „Bezeichnung“ steht auch im Block des Auftragnehmers und des Leistungsorts
        if anker.group(0).strip().endswith("Bezeichnung") and any(_STOPP.search(z) for z in [z for z in zeilen[max(0, i - 4) : i] if z.strip()][-2:]):
            continue
        block = ""
        for j in range(i, min(len(zeilen), i + ADRESSE_ZEILEN)):
            stueck = zeilen[j][anker.end() :] if j == i else zeilen[j]
            treffer = _PLZ_ORT.search(stueck)
            stopp = _STOPP.search(stueck)
            if stopp and (treffer is None or stopp.start() < treffer.start()):
                break
            if treffer is None:
                block += "\n" + stueck
                if len(block) > 600:
                    break
                continue
            vor = block + "\n" + stueck[: treffer.start()]
            ort = re.split(r"(?<=[a-zäöüß]{3})\. ", treffer.group("ort"))[0]
            ort = _ORT_ENDE.sub("", " " + re.sub(r"\s{2,}", " ", ort)).strip(" .-–_(")
            ort = re.sub(r"\s+T$", "", ort)  # „Haiterbach T 0 74 56“
            if len(vor) <= 600 and "@" not in ort and 2 <= len(ort) <= 60 and _kennwoerter_im(auftraggeber_name, vor) and (gueltig is None or gueltig(treffer.group("plz"))):
                return treffer.group("plz"), ort
            break
    return None


# --- Auftragnehmer und Auftragswert (Vergaben) ------------------------------------------------------
#
# Formen der Quellen (Stichprobe 07.12.2026, je Quelle gelesen):
#   „e) Name und Anschrift des Auftragnehmers Bezeichnung Gerüstbau Obermeier GmbH Postanschrift Am Fort 42 85055 Ingolstadt f)“
#   „e) beauftragtes Unternehmen: 1. Auftragnehmer: Kispert Bau GmbH Industriestraße 16 74838 Limbach“ (auch 2., 3. …)
#   „e beauftragtes Unternehmen Name Bucher Metallbautechnik GmbH Straße Etzelweg 241 PLZ, Ort 66482 Zweibrücken f …“
#   „f): Name des beauftragten Unternehmens: Firma Walter Feickert GmbH … 35781 Weilburg-Gaudernbach Tag der …“
#   „Auftragnehmer: Stendebach Stahlkonstruktionen, 56412 Ruppach-Goldhausen“, „Beauftragtes Unternehmen: X, Ort“ (Ratssysteme)

_AN_LABEL = re.compile(
    r"(?i:name\s+und\s+anschrift\s+des\s+(?:haupt)?auftragnehmers(?:\s+bezeichnung)?|name\s+des\s+(?:beauftragten\s+unternehmens|auftragnehmers|erfolgreichen\s+bieters)"
    r"(?:\s+mit\s+anschrift)?"  # kommunal-ikiss 139386: „Name des beauftragten Unternehmens mit Anschrift: Firstcom Europe AG, Damme“ (14.12.2026)
    # „Beauftragtes Unternehmen (Name und Firmensitz):“ (Amt Schenefeld, 10.12.2026: 31 Vergaben hießen „(Name und“)
    r"|(?:beauftragte[sn]?|beauftr\.)\s+unternehmen(?:s)?(?:\s*\((?:name|firma|bezeichnung)[^)]{0,40}\))?(?:\s+name)?|zuschlagsempfänger|firmenname(?=\s*:)"
    # TED-Formular (deutsche-evergabe, 21 Vergaben ohne Auftragnehmer, 13.12.2026): „V.2.3) Name und Anschrift des Wirtschaftsteilnehmers,
    # zu dessen Gunsten der Zuschlag erteilt wurde Offizielle Bezeichnung: Bucher Municipal GmbH Ort: Hannover NUTS-Code: …“
    r"|zu\s+dessen\s+gunsten\s+der\s+zuschlag\s+erteilt\s+wurde(?:\s+offizielle\s+bezeichnung)?"
    # evergabe-online: „Beauftragtes Unternehmen: 1. Firma: Gurobi GmbH; Zeitraum …“, „1. Firma (Los 1): BilSE Institut;“
    r"|(?<![\w-])(?:(?:\d\.\s*)?auftragnehmer(?:in)?|\d{1,2}\.\s*firma)(?:\s*\((?:für\s+)?Los(?:/Lose)?\s*(?P<los>[\w, .-]{1,20})\))?(?=\s*:))\s*:?\s*")
# Buchstaben- und Nummernmarken nur in ihrer Schreibung („e) “, „e Name“, „3. Beauftragt“): ohne Groß-/Kleinschreibung schnitt
# „B & H Bau GmbH“ nach „B &“ ab (Befund 07.12.2026)
_AN_STOPP = re.compile(
    r"\s(?:(?-i:[a-h]\)|[a-h]\s+(?=[A-ZÄÖÜ][a-zäöü]{2,})|\d{1,2}\.\s+[A-ZÄÖÜ][a-zäöü])|\d\.\s*Auftragnehmer|\d{1,2}\.\s*Firma\b|Datum der Information|Tag der Veröffentlichung|"
    r"Weitere (?:Angaben|Informationen)|Vergabeart|Verfahrensart|Vergabeverfahren|Art (?:und Umfang|der Auftragsvergabe)|Zeitraum|Beschluss:|Sitzung:|Fundstelle:|"
    r"Publikationsdatum|Ort der Ausführung|Auftragswert|Wert des|Telefon|Tel\.|E-Mail|www\.|Auftragsgegenstand|Leistungsart|Firmensitz|zurück|nach oben|"
    r"Klicken Sie|\d{1,2}\.\d{1,2}\.\d{2,4}|[A-ZÄÖÜ][\wäöüß\-]+,\s+den\b|Auftrag erteilt|Auftragserteilung|Vertragsbeginn|"
    # 10.12.2026: NOLIS „MaBo GmbH, Neustrelitz Zuschlagserteilung am …“, RIB „… GmbH Formular(e) V_341F …“, service.bund „… Es handelt sich um …“
    r"Zuschlag(?:s)?erteilung|Zuschlag für|Formular\(e\)|Es handelt sich|"
    # 11.12.2026 (Probelauf Nachzug): hirsch-woelfl „… GmbH Veröffentlicht am …“, kommunal-sonstige „… GmbH Voraussichtlicher Beginn …“
    r"Veröffentlicht\b|Voraussichtliche[rnms]?\b)|\s*;\s*(?=Firmensitz|Gewerk)", re.I)
_STRASSE = r"(?i:straße|strasse|str\.|weg|platz|allee|gasse|ring|damm|ufer|chaussee|steig|pfad|markt)"
# Ende der Namenszeile (cosinex-Seite, siehe ``_COSINEX_NAME``); kein Leerraum, damit das Zusammenfassen der Leerzeichen es nicht schluckt
_ZEILENENDE = "⁣"
# cosinex „Verfahrensangaben“ als Volltext: Name und nationale Identifikationsnummer stehen je auf einer eigenen Zeile („KLEUSBERG GmbH &
# Co. KG“ / „3206 Montabaur“, „Iveco Magirus AG“ / „DE144“); zusammengezogen wurde die Nummer Teil des Namens (Befund 10.12.2026)
_COSINEX_NAME = re.compile(r"(Name und Anschrift des Hauptauftragnehmers[ \t]*\n\s*[^\n]+)\n")
# Datenschutzhinweis der Vordrucke vor dem Namen: „(Falls AN eine natürliche Person ist, entweder Einwilligung einholen oder
# anonymisieren!)“, „(bei Privatpersonen Angaben anonymisieren)“, „soweit es sich um eine natürliche Person handelt, … zu anonymisieren)“
_AN_HINWEIS = re.compile(r"^\s*\(?[^()]{0,200}?(?:anonymisier\w*|Einwilligung\s+einzuholen)(?:[^()]{0,40}?\)!?|[^()]*$)\s*", re.I)
_AN_ANSCHRIFT = re.compile(
    r"\s*,?\s*(?:Postanschrift|Anschrift|Postfach|Straße(?=\s|:|$)|PLZ,?\s*Ort)\b|\s*⁣"  # _ZEILENENDE
    r"|\s+(?=(?:Ort|NUTS-Code|Postleitzahl)\s*:\s)"  # TED „… GmbH Ort: Hannover NUTS-Code: DE929“ (13.12.2026)
    # cosinex: „Ergosign GmbH DE232766076 Größe des Wirtschaftsteilnehmers … 66113 Ort Saarbrücken“, „Phaesun GmbH HRB11402“
    r"|\s(?=(?:HR[AB]|FN\s?\d|UStID|USt-?Id|Größe des Wirtschaftsteilnehmers|(?i:keine\s+Angaben?|nicht\s+(?:bekannt|vorhanden)|liegt\s+nicht\s+vor)|https?://)|(?i:de|at)\s?\d{3}\s?\d{3}\s?\d{3}\b|\d{6,}\b)"
    # „Bochumer Str. 4“, „Industriestraße 16“, „Hermann-Stoll-Straße 1“; das Beiwort nur vor einem eigenen Straßenwort („Metallbau Dräger
    # Sterkenhofweg 24“ hieß sonst „Metallbau“, 10.12.2026)
    r"|\s*,?\s(?=(?:[A-ZÄÖÜ][\wäöüß\-]*(?:er|e)\s(?=" + _STRASSE + r"))?(?:[A-ZÄÖÜ][\wäöüß\-]*)?" + _STRASSE + r"\s*,?\s*\d)"
    # „Am Fort 42“, „Hinter der Anker 4“, „In den Langen Lehden 12“
    r"|\s*,?\s(?=(?:Am|An\s+der|An\s+den|Auf\s+dem|Auf\s+der|Im|In\s+der|In\s+den|Zum|Zur|Hinter\s+der|Unter\s+den|Alte|Alter|Obere|Untere|Große|Kleine)"
    r"\s[A-ZÄÖÜ][\wäöüß\-]+(?:\s[A-ZÄÖÜ][\wäöüß\-]+)?\s\d{1,4}[a-z]?\b)"
    r"|\s*,?\s*(?=(?:D-)?\d{5}\s+[A-ZÄÖÜ])")
# 15.12.2026: auch „St.Georgen“ ohne Leerzeichen und „Ostseebad …“ (vergabe24-whitelabel 104048 „78112 St“, vergabemarktplatz-mv
# 54358 „18211 Ostseebad“)
_AN_PLZ_ORT = re.compile(r"(?<![\d\w-])(?:DE?-)?(\d{5})\s+(?:Ort\s+)?((?:(?:Bad|Neu|Sankt|Groß|Klein|Alt|Hansestadt|Lutherstadt|Markt|Ostseebad|Nordseebad|Seebad|"
                         r"Ostseeheilbad)\s+|St\.\s*)[A-ZÄÖÜ][\w\-]+|[A-ZÄÖÜ][\w\-]*isch\s+[A-ZÄÖÜ][\w\-]+"
                         r"|[A-ZÄÖÜ][\w\-]+(?:\s+(?:am|an der|im|in der|bei|ob der|a\.\s?d\.)\s+[A-ZÄÖÜ][\w\-]+)?(?:/(?!OT\b)[A-ZÄÖÜ][\w\-]+)?)")  # nicht „Laage/OT“
# Beiwort einer Straße aus Beiwort und Straßenwort („Vogel-Bau GmbH Dinglinger Hauptstraße 5“, „Georg Völz GmbH Hastedter Heerstraße“,
# „… Fußbodentechnik, Alte Landstraße 3“, „… Knierim Hinterer Mühlweg 2“): nur hinter Rechtsform oder Komma bzw. als typisches
# Beiwort, damit „Metallbau Dräger Sterkenhofweg 24“ den Namen behält (Probelauf Bestand 10.12.2026, rund 80 Namen)
_AN_STRASSE_BEIWORT = re.compile(
    r"(?:(?<=\bGmbH)|(?<=\bmbH)|(?<=\bAG)|(?<=\bKG)|(?<=KG\))|(?<=\bSE)|(?<=\beG)|(?<=\bUG)|(?<=\bOHG)|(?<=\bGbR)|(?<=\bK\.)|(?<=\bCo\.)|\s*,)"
    r"\s+[A-ZÄÖÜ][\wäöüß\-]*(?:er|e)$"
    r"|\s+(?:Obere|Oberer|Untere|Unterer|Mittlere|Mittlerer|Hintere|Hinterer|Vordere|Vorderer|Alte|Alter|Große|Großer|Kleine|Kleiner|Neue|Neuer|Hohe|Hoher)$")
# dasselbe hinter einem Firmenzusatz („STRABAG AG Direktion Nord Segeberger Landstr. 54-58“, kommunal-typo3 110919; 13.12.2026)
_AN_STRASSE_BEIWORT_ZUSATZ = re.compile(
    r"^(?P<n>.*\b(?:Direktion|Niederlassung|Zweigniederlassung|Filiale|Bereich|Region|NL)\s+[A-ZÄÖÜ][\wäöüß\-]*)\s+[A-ZÄÖÜ][\wäöüß\-]*(?:er|e)$")
_AN_VORSPANN = re.compile(r"^(?:(?:Bezeichnung|Name|Firma(?:/Bezeichnung)?|Fa\.)\s*:?\s+)+", re.I)
# Leeres Feld: hinter der Beschriftung folgt gleich die nächste („Name des beauftragten Unternehmens: Verfahrensart: Verhandlungsvergabe
# ohne Teilnahmewettbewerb nach UVgO Art und Umfang …“, DLR über doe und service-bund, Befund 14.12.2026: Gewinner „Verfahrensart“)
# Nicht „Gewerk:“, „Los:“, „Leistung:“, „Preis:“: dahinter kann der Name noch folgen („1. Preis: …“ bei Wettbewerben)
_AN_FELD_LEER = re.compile(r"^[\s:;,–-]*(?:[a-h]\)\s*)?(?!(?:gewerk|los|leistung|preis)\s*:)" + AN_FELDNAME + r"\s*:", re.I)
_AN_KEIN_NAME = re.compile(r"^(?:keine|kein|siehe|entfällt|n\.\s?a\.|nicht|wird|wurde|ist|sind|der|die|das|den|dem|des|ein|eine|vergabe|auftrag|los\s+\d|"
                           r"\(nur|datum|gemeinde|stadt|landkreis|kreis|amt|samtgemeinde|verbandsgemeinde|gewerk)\b|_{3,}|\.{4,}|…|:", re.I)
_KEIN_ORT = frozenset({"Ort", "Straße", "Strasse", "Hausnummer", "PLZ", "Deutschland", "Telefon", "Name", "Land", "Größe", "Amtsgericht", "Registergericht",
                       "Kleines", "Mittleres", "Großes", "Kleinstunternehmen", "NUTS"})
_RECHTSFORM = re.compile(r"\b(?:GmbH|mbH|AG|KG|e\.\s?K\.|GbR|OHG|UG|eG|e\.\s?V\.|PartG|SE|Inc\.|Ltd\.?|N\.V\.|B\.V\.|S\.A\.)(?![\wäöü])")
_AN_ORT_NACH_RF = re.compile(r"^(?P<n>.*\b(?:GmbH|mbH|AG|KG|GbR|OHG|UG|eG|SE|e\.\s?K\.)\)?)\s+(?P<o>[A-ZÄÖÜ][\wäöüß\-]+)$")
_KEIN_ORT_NACH_RF = frozenset({"Nord", "Süd", "Ost", "West", "Mitte", "Deutschland", "Germany", "Holding", "Niederlassung", "Gruppe"})
# Befund 17.12.2026 (Halle-RIS 184357/184358/184365/184374/184377/184378/184379: „HASTRA-Service GmbH, Halle (Saale)“ blieb ganz der
# Name): Zusatz des Orts in Klammern („Halle (Saale)“, „Frankfurt (Oder)“) gehört zum Ort
_AN_ORT_HINTEN = re.compile(r"^(?P<n>.*\S)\s*[,;]\s*(?P<o>[A-ZÄÖÜ][\wäöüß\-]+(?:\s(?:am|an der|im|bei|ob der)\s[A-ZÄÖÜ][\wäöüß\-]+|\s[A-ZÄÖÜ][\wäöüß\-]+)?"
                            r"(?:\s\([A-ZÄÖÜ][\wäöüß.\-]+\))?)$")
# nicht „Heinrich Hünicke Lübeck, Zweigniederlassung der Hugo Hamann GmbH & Co. KG“ (dahinter steht die Gesellschaft selbst)
_AN_ZUSATZ_HINTEN = re.compile(r"^(?P<n>.*\S)\s*,\s*(?:Zweigniederlassung|Niederlassung|NL|Direktion|Filiale|Standort|Geschäftsstelle|Betriebsstätte)\b"
                               r"(?!\s+(?:der|des|von)\b)(?:\s+(?P<r>[^;]{1,80}))?\s*$")


def _ort_bekannt(name: str) -> bool:
    from ausschreibungen.geo import lade_verzeichnis

    return bool(lade_verzeichnis().kandidaten(name) or lade_verzeichnis().kandidaten(re.sub(r"\s*\([^)]*\)$", "", name)))


def _an_name_ort(name: str) -> tuple[str, str | None]:
    """„S-F Straßenbau GmbH, Mühbrook“, „Lambach & Haase GmbH; Mielkendorf“: Ort hinter Komma bzw. Semikolon ohne PLZ."""
    # Befund 17.12.2026 (kommunal-textbloecke 133274 „Ingeniuergesellschaft KEMPA mbH, Niederlassung Halle (Saale)“; nach 862642b
    # vergabe-autobahn 49371 „SWARCO V.S.M. GmbH, Niederlassung Luschendorf“, vergabe-landbw 10143 „Ed. Züblin AG, Direktion
    # Bauwerkserhaltung“, 70781 „…, Zweigniederlassung Süd“, amt-barth 90367 „…, NL Nord“): ein Firmenzusatz hinter dem Komma gehört nie
    # zum Namen und nie zum Ort. Ist der Rest ein bekannter Ort, wird er der Ort, sonst fällt der Zusatz ganz weg (ein Ort mit
    # Postleitzahl dahinter gilt weiter, ``_an_eintrag``)
    # (ohne erkannte Rechtsform mindestens zwei Wörter ohne Komma: „PKF Fasselt mbB, NL Frankfurt“)
    if (z := _AN_ZUSATZ_HINTEN.match(name)) is not None and (_RECHTSFORM.search(z.group("n")) or ("," not in z.group("n") and len(z.group("n").split()) >= 2)):
        teile = [t.strip() for t in (z.group("r") or "").split(",") if t.strip()]
        ort = next((t for t in reversed(teile) if re.fullmatch(r"[A-ZÄÖÜ][\wäöüß\-]+(?:\s[A-ZÄÖÜ][\wäöüß\-]+)?(?:\s\([A-ZÄÖÜ][\wäöüß.\-]+\))?", t)
                    and t not in _KEIN_ORT and _ort_bekannt(t)), None)
        return z.group("n").strip(" ,;"), ort
    if ";" in name:
        name, rest = (t.strip() for t in name.split(";", 1))
        if re.fullmatch(r"[A-ZÄÖÜ][\wäöüß\-]+(?:\s[A-ZÄÖÜ][\wäöüß\-]+)?", rest) and rest not in _KEIN_ORT:
            return name, rest
    if (m := _AN_ORT_HINTEN.match(name)) and not _RECHTSFORM.search(m.group("o")) and m.group("o") not in _KEIN_ORT:
        # ohne Rechtsform nur ein bekannter Ort hinter zwei Wörtern bzw. einem längeren („Mezger Bau, Hüttlingen“, „Bortolazzi,
        # Bopfingen“, „Brandt&Brandt, Munkbrarup“; Probelauf Nachzug 11.12.2026), nicht „Agrarservice Lohnunternehmen, Mario Tschaut“
        n = m.group("n")
        # 15.12.2026 (OParl Montabaur/Enkenbach-Alsenborn: „Dietz, Nentershausen“, „Broc, Sandhausen“, „Regab, Herxheim“ aus „Firma Dietz aus
        # Nentershausen“ – der Ratssystem-Leser schreibt „Name, Ort“): auch ein kurzer Familienname ab vier Zeichen
        if _RECHTSFORM.search(n) or ((len(n.split()) >= 2 or len(n) >= 4) and "," not in n and _ort_bekannt(m.group("o"))):
            return m.group("n").strip(" ,;"), m.group("o")
    # Ort ohne Komma hinter der Rechtsform, nur ein bekannter Ort („Umwelttechnik Bornemann GmbH Bentwisch“, Probelauf 13.12.2026); ein
    # Zusatz bleibt („Lösch GmbH & Co. KG Blitzschutzbau“)
    if (m := _AN_ORT_NACH_RF.match(name)) and m.group("o") not in _KEIN_ORT and m.group("o") not in _KEIN_ORT_NACH_RF and _ort_bekannt(m.group("o")):
        return m.group("n").strip(" ,;"), m.group("o")
    hälfte = name.split()
    if len(hälfte) % 2 == 0 and hälfte[: len(hälfte) // 2] == hälfte[len(hälfte) // 2:]:
        name = " ".join(hälfte[: len(hälfte) // 2])  # „Eurofins … GmbH Eurofins … GmbH“
    return name, None


# Zuschlagsbekanntmachung der Healy-Hudson-Bieteranwendung (``evergabe.bieter``; PDF z. B. über bayvebe, Befund 11.12.2026: 367
# bayvebe-Vergaben mit diesem Block, keine davon mit Auftragnehmer, weil „Beauftragte(s)“ die Klammer trägt). Je Zeile:
#   Beauftragte(s) Unternehmen
#   • Sturm Feuerschutz GmbH              ← Kurzliste nur mit Namen (bei mehreren Losen)
#   1 - Schläuche                         ← Los: Nummer wie im Deeplink „…/awardnotice?lot=1“, dann der Losname (auch umbrochen)
#   • Stirner GmbH                        ← Unternehmen, darunter Straße und „PLZ  Ort“
#   Hauptstraße 23
#   84567  Perach
#   … am Ende noch einmal Los und Name ohne Anschrift; danach „Vergabeart“.
# Lose ohne Unternehmen (nicht vergeben) haben keinen Punkt. Die Texterkennung des PDFs verliert vereinzelt den Punkt vor dem Namen
# („22 - … / Berliner Allee 125“): dann trägt die Wiederholung am Ende den Namen, die Anschrift kommt von demselben Namen.
_HH_MARKE = re.compile(r"^\s*Beauftragte\(s\) Unternehmen\s*$", re.M)
_HH_ENDE = re.compile(r"^(?:Vergabeart|Auftragsgegenstand|Ort der Ausführung|Zeitraum der Ausführung|Weitere Angaben|Datum)$")
_HH_LOS = re.compile(r"^(\d{1,3}) - \S")
_HH_PUNKT = re.compile(r"^[•●▪]\s*(?P<name>\S.*)$")
_HH_PLZ_ORT = re.compile(r"^(?P<plz>\d{4,5})\s+(?P<ort>[A-ZÄÖÜ].*)$")


def auftragnehmer_healy_hudson(text: str) -> list[Auftragnehmer]:
    """Unternehmen aus dem Block „Beauftragte(s) Unternehmen“ (Healy Hudson, siehe oben); je Los mit ``los_nr``, wenn das PDF
    mehrere Lose nennt. Leer, wenn der Block fehlt."""
    m = _HH_MARKE.search(text)
    if m is None:
        return []
    eintraege: list[list[str | None]] = []  # [Los, Name, PLZ, Ort]
    los: str | None = None
    offen: int | None = None  # Eintrag, dessen Anschrift noch folgen kann
    seit_name = 0
    for roh in text[m.end():].splitlines():
        zeile = re.sub(r"\s+", " ", roh.replace(" ", " ")).strip()
        if not zeile:
            continue
        if _HH_ENDE.match(zeile):
            break
        if (lm := _HH_LOS.match(zeile)) is not None:
            los, offen = lm.group(1), None
            continue
        if (pm := _HH_PUNKT.match(zeile)) is not None:
            eintraege.append([los, pm.group("name"), None, None])
            offen, seit_name = len(eintraege) - 1, 0
            continue
        if offen is None:
            continue  # umbrochener Losname bzw. Anschrift ohne Namen
        seit_name += 1
        if (om := _HH_PLZ_ORT.match(zeile)) is not None:
            eintraege[offen][2:] = [om.group("plz"), om.group("ort").strip()]
            offen = None
        elif seit_name >= 3:
            offen = None
    lose = {e[0] for e in eintraege if e[0] is not None}
    anschrift: dict[str, tuple[str, str]] = {}
    for _, name, plz, ort in eintraege:
        if plz and name:
            anschrift.setdefault(name.casefold(), (plz, ort))
    aus = []
    for e_los, name, plz, ort in eintraege:
        if lose and e_los is None:
            continue  # Kurzliste vor den Losen: dieselben Namen stehen bei ihren Losen
        if not plz:
            plz, ort = anschrift.get((name or "").casefold(), (None, None))
        aus.append(Auftragnehmer(name=name, plz=plz, ort=ort, land="DE" if plz and len(plz) == 5 else None,
                                 los_nr=e_los if len(lose) > 1 else None))
    return auftragnehmer_liste(aus)


# eForms-Darstellung als PDF („Dies ist eine unverbindliche Darstellung …“, Datenservice bzw. Deutsche eVergabe; Befund 13.12.2026:
# 422 der 498 deutsche-evergabe-Vergaben ohne Auftragnehmer). Der Gewinner steht im Ergebnis nur als „Wettbewerbsgewinner : Offizielle
# Bezeichnung : X Angebot : …“ bzw. „Offizielle Bezeichnung : [ X ] --- Bieter :“, vollständig aber im Abschnitt Organisationen:
#   8.1 ORG-0004
#   Offizielle Bezeichnung : Ihre Tagungsprofis! Michaela      ← Name, auch umbrochen
#   Schnecke & Anja Schüßler GbR
#   Unternehmensgröße : micro … Ort : Merseburg  Postleitzahl : 6217 (führende Null fehlt)  Land : Deutschland …
#   Rollen dieser Organisation : Bieter  Gewinner dieser Lose : LOT-0002 LOT-0003
#
# Blockgrenze ist jeder Organisationskopf, nicht nur einer mit „Offizielle Bezeichnung“ (Befund 13.12.2026, kommunal-sonstige 150372):
# „8.1. ORG-9000 Größe des Wirtschaftsteilnehmers: Großunternehmen … Rollen dieser Organisation: Bieter Wirtschaftlicher Eigentümer:
# Offizielle Bezeichnung: Simacek GmbH … Gewinner dieser Lose: LOT-0000“ hing sonst an der Überprüfungsstelle davor („Vergabekammer
# Südbayern“ wurde Gewinner). Ein Gewinner ohne eigene „Offizielle Bezeichnung“ am Blockanfang bleibt ohne Namen (der Name unter
# „Wirtschaftlicher Eigentümer“ ist der des Eigentümers, oft eine Person); dann liest der übrige Textleser.
# Nicht als Wert eines Feldes („Registrierungsnummer: ORG-0003 Postanschrift: …“, staatsanzeiger-eservices)
_EF_ORG = re.compile(r"(?<!:)(?<!:\s)\bORG-\d{3,4}\s+(?=[A-ZÄÖÜ][\wäöüß\-]*(?:\s+[\wäöüß\-()]+){0,5}?\s*:)")
_EF_NAME = re.compile(r"Offizielle Bezeichnung\s*:\s*")
# zweite Fassung der Darstellung (had, staatsanzeiger-eservices): „… GmbH Größe des Wirtschaftsteilnehmers: Mittleres Unternehmen
# Registrierungsnummer: DE131187182 Stadt: Taucha“
_EF_NAME_ENDE = re.compile(r"\s(?:Unternehmensgröße|Größe des Wirtschaftsteilnehmers|Identifikationsnummer|Registrierungsnummer|Abteilung|Postanschrift|"
                           r"Ort|Stadt|Postleitzahl|NUTS-3-Code|Land|E-Mail|Telefon|Internet-Adresse|Rollen dieser Organisation)\s*:")
_EF_GEWINNER = re.compile(r"Rollen dieser Organisation\s*:.*?\bGewinner dieser Lose\s*:\s*(?P<lose>(?:LOT-\d{4}[\s,]*)+)")


def auftragnehmer_eforms_organisationen(text: str) -> list[Auftragnehmer]:
    """Gewinner aus dem Abschnitt Organisationen der eForms-Darstellung (siehe oben): jede Organisation mit „Gewinner dieser Lose“,
    je Los ein Eintrag, wenn die Gewinner mehrere Lose nennen. Leer ohne diesen Abschnitt."""
    if "Gewinner dieser Lose" not in text:
        return []
    flach = re.sub(r"\s+", " ", text.replace(" ", " "))
    starts = [m.end() for m in _EF_ORG.finditer(flach)]
    gewinner: list[tuple[str, str | None, str | None, list[str]]] = []
    for i, beginn in enumerate(starts):
        block = flach[beginn: starts[i + 1] if i + 1 < len(starts) else len(flach)]
        if (g := _EF_GEWINNER.search(block)) is None or (nm := _EF_NAME.match(block)) is None:
            continue
        ende = _EF_NAME_ENDE.search(block, nm.end())
        name = block[nm.end(): ende.start() if ende else nm.end() + 150].strip(" []")
        ort = (m.group(1).strip() if (m := re.search(r"\s(?:Ort|Stadt)\s*:\s*(.+?)\s+(?:Postleitzahl|NUTS-3-Code|NUTS|Land|E-Mail|Telefon|Rollen|Postanschrift)\b", block))
               else None)
        plz = m.group(1) if (m := re.search(r"\sPostleitzahl\s*:\s*(\d{4,5})\b", block)) else None
        de = bool(re.search(r"\sLand\s*:\s*Deutschland\b", block))
        if plz and len(plz) == 4 and de:
            plz = "0" + plz  # „Postleitzahl : 6217“ (Merseburg 06217): die Darstellung verliert die führende Null
        gewinner.append((name, plz, ort, de, re.findall(r"LOT-\d{4}", g.group("lose"))))
    mehrere = len({los for *_, lose in gewinner for los in lose}) > 1
    aus = []
    for name, plz, ort, de, lose in gewinner:
        if not name:
            continue
        for los in (lose if mehrere else [None]):
            aus.append(Auftragnehmer(name=name, plz=plz, ort=ort, land="DE" if de else None, los_nr=los))
    return auftragnehmer_liste(aus)


# Zeilengebundene Vordrucke kommunaler PDFs (iKISS, Nachladen 25.12.2026, Prüfung der Sperren-Sitzung 28.12.2026: 78 Vergaben mit
# Unternehmen im Text, aber ohne Auftragnehmer). Der flache Textleser verliert hier den Zeilenbezug:
#   Amt Lütjenburg:   „Verfahrensart: Auftragserteilung an:; Bauleistung (VOB): Zimmerei Steen GmbH“ / „Bauleistung (VOB): Karkdoor 1, 24321 …“
#                     (aufgehoben: „…: Das Verfahren wurde aufgrund § 17 … aufgehoben.“ – kein Name)
#   Amt Stralendorf:  „Ausführendes Unternehmen: TSS … GmbH“, „Auftragsvergabe: Räber Elektrotechnik GmbH & Co.KG,“ / „Eugen-Langen-Straße 8,
#                     19061 Schwerin“, „Bauausführung: Hoorter Brunnenbau GmbH“ / „19230 Hoort“, und die Beschriftung um den Namen herum:
#                     „Bezeichnung des Hagenower Putz GmbH“ / „Wirtschaftsteilnehmers“ / „PLZ 19230“ / „Ort Hagenow“
#   Gemeinde Giesen:  „Name und Anschrift des Kuhn & Witte GmbH & Co.KG“ / „Auftragnehmers: Lüneburger Straße 9“ / „21244 Buchholz …“
#   Stadt Haan:       „Name des beauftragten Unternehmens; soweit es sich um eine natürliche Person handelt, ist deren Name anonymisiert; Die
#                     Gartenstadt Haan, … 42781 Haan: Raddatronik Schaltanlagen Hansestraße 87d 59425 Unna“ (Auftraggeber, dann der Wert)
#   Stadt Wittenburg: „Beauftragtes Unternehmen:  Kleinfeldt GmbH Limburg-Eschhofen“ (flach lief der folgende Absatz in den Namen)
# Nur wenn der flache Leser nichts findet.
_VZ_FOLGE = r"(?P<folge>(?:(?:[ \t]*\n){1,2}[^\n]{0,120}(?:\n[^\n]{0,120})?)?)"
# (Muster, eindeutig): bei „Auftragsvergabe:“ und „Bauausführung:“ kann auch die Vergabeart folgen („Auftragsvergabe: Freihändige
# Vergabe“), dort zählt der Name nur mit Rechtsform oder Postleitzahl in der Folgezeile
_VZ_MUSTER = (
    (re.compile(r"Auftragserteilung an:;?[ \t]*[^:\n]{0,40}:[ \t]*(?P<name>[^\n]{3,150})\n(?:[^:\n]{0,40}:[ \t]*)?(?P<folge>[^\n]{0,150})"), True),
    (re.compile(r"(?m)^[ \t]*(?:(?:Ausführende[sn]?|Beauftragte[sn]?)\s+Unternehmen|Bauausführung(?:/Unternehmen)?)[ \t]*:[ \t]*(?P<name>\S[^\n]{2,200})"
                + _VZ_FOLGE), True),
    (re.compile(r"(?m)^[ \t]*Auftragsvergabe[ \t]*:[ \t]*(?P<name>\S[^\n]{2,150})" + _VZ_FOLGE), False),
    (re.compile(r"Bezeichnung des[ \t]+(?P<name>[^\n]{3,150})\n[ \t]*Wirtschaftsteilnehmers[ \t]*\n(?P<folge>(?:[^\n]*\n?){0,4})"), True),
    (re.compile(r"Name und Anschrift des[ \t]+(?P<name>[^\n]{3,150})\n[ \t]*Auftragnehmers[ \t]*:(?P<folge>(?:[^\n]*\n?){0,4})"), True),
)
_VZ_HAAN = re.compile(r"Name des beauftragten Unternehmens;\s*soweit es sich um eine natürliche Person handelt,\s*ist deren Name anonymisiert;"
                      r"[^:]{0,300}?\b\d{5}\s+[A-ZÄÖÜ][^:\n]{1,40}:\s*(?P<rest>[^\n]{3,250})")
_VZ_KEIN = re.compile(r"(?i)aufgehoben|verfahren wurde|keine[rn]?\s+(?:zuschlag|vergabe)|entfällt|siehe\s|^\s*(?:vom|bis|am)\s|^\s*\d|^\s*Lose?\s+[IVX]+\s*$")
# Platzhalter-Rahmen im Formular („XXXEnergieservice Sandmann GmbHXXX“, Bestandsvergleich 28.12.2026)
_VZ_RAHMEN = re.compile(r"^X{3,}(.+?)X{3,}$")


def auftragnehmer_vordruck_zeilen(text: str) -> list[Auftragnehmer]:
    """Unternehmen aus den zeilengebundenen Vordrucken (siehe oben): Name aus der Zeile, PLZ und Ort aus den Folgezeilen."""
    aus: list[Auftragnehmer] = []
    gesehen: set = set()
    for muster, eindeutig in _VZ_MUSTER:
        for m in muster.finditer(text):
            name = m.group("name").strip(" ,;:–-")
            name = _VZ_RAHMEN.sub(r"\1", name).strip()
            if _VZ_KEIN.search(name):
                continue
            name = re.sub(r"\s{2,}", " ", name)
            folge = re.sub(r"\s+", " ", m.group("folge") or "")
            # „Ausführende Unternehmen: Los 1: Hoorter Brunnenbau GmbH Los 2: Seemann Tiefbau GmbH“ (Stralendorf): je Los ein Eintrag
            if (teile := an_lose_teilen(name)) is not None:
                for teil, los in teile:
                    if (a := _an_eintrag(teil, los, gesehen)) is not None:
                        aus.append(a)
                continue
            # Ort ohne PLZ hinter der Rechtsform („Kleinfeldt GmbH Limburg-Eschhofen“) bzw. hinter dem Komma
            name, ort_hinten = _an_name_ort(name)
            if (a := _an_eintrag(name, None, gesehen)) is None:
                continue
            # „21244 Buchholz …“, „37170: Uslar“ (Giesen), „PLZ 19057 Ort Schwerin“ (Stralendorf; dort einmal „Ort DE“: kein Ort)
            folge = re.sub(r"\b(\d{5}):\s+(?=[A-ZÄÖÜ])", r"\1 ", folge)
            po = next((p for p in _AN_PLZ_ORT.finditer(folge) if re.search(r"[a-zäöüß]", p.group(2)) and p.group(2) not in _KEIN_ORT), None)
            plz = po.group(1) if po else (pm.group(1) if (pm := re.search(r"PLZ\s+(\d{5})\b", folge)) else None)
            if not eindeutig and not plz and not _RECHTSFORM.search(a.name):
                continue
            ort = po.group(2) if po else (om.group(1).strip() if (om := re.search(r"Ort\s+([A-ZÄÖÜ][a-zäöüß][^\n]{0,40}?)(?:\s+Land\b|$)", folge)) else ort_hinten)
            aus.append(Auftragnehmer(name=a.name, plz=plz, ort=ort or a.ort, land="DE" if plz else None))
    for m in _VZ_HAAN.finditer(text):
        if (a := _an_eintrag(m.group("rest"), None, gesehen)) is not None:
            aus.append(a)
    return auftragnehmer_liste(aus)


def auftragnehmer_aus_text(text: str) -> list[Auftragnehmer]:
    """Beauftragte Unternehmen aus beschrifteten Angaben (Formulare nach § 20 VOB/A bzw. § 30 UVgO, Kommunal- und Länderseiten,
    Ratssysteme); mehrere, wenn die Quelle mehrere nennt (1., 2. Auftragnehmer). Name bis zur Anschrift, PLZ und Ort dahinter."""
    if hh := auftragnehmer_healy_hudson(text):
        return hh
    if ef := auftragnehmer_eforms_organisationen(text):
        return ef
    # evergabe-online: „Guggemos Elektrotechnik GmbH &amp; Co. KG“ steht unaufgelöst im Volltext, das Semikolon trennte dort
    text = _COSINEX_NAME.sub(r"\1" + _ZEILENENDE + "\n", html.unescape(text))
    flach = re.sub(r"\s+", " ", text.replace(" ", " "))
    aus: list[Auftragnehmer] = []
    gesehen: set[str] = set()
    for m in _AN_LABEL.finditer(flach):
        abschnitt = flach[m.end(): m.end() + 300]
        if _AN_LABEL.match(abschnitt):
            continue  # „beauftragtes Unternehmen: 1. Auftragnehmer: …“ – die nächste Beschriftung trägt den Eintrag
        if (weiter := _AN_LABEL.search(abschnitt, 1)) is not None:
            abschnitt = abschnitt[: weiter.start()]
        abschnitt = _AN_HINWEIS.sub("", abschnitt, count=1)
        if _AN_FELD_LEER.match(abschnitt):
            continue  # das Feld ist leer, die nächste Beschriftung folgt (14.12.2026)
        # Formularfeld „Bezeichnung“ (Datenservice-PDF, 13.12.2026: „Bezeichnung elektro-ahrens Postanschrift …“, „win gGmbH“, „rasterclean“):
        # dort darf der Name klein beginnen
        feld = (re.match(r"\s*:?\s*Bezeichnung\s+\S", abschnitt) is not None
                or re.search(r"bezeichnung\s*:?\s*$", m.group(0), re.I) is not None)
        if (s := _AN_STOPP.search(abschnitt)) is not None:
            abschnitt = abschnitt[: s.start()]
        abschnitt = _AN_VORSPANN.sub("", abschnitt.strip(" :;-–"))
        abschnitt = re.split(r"\sName\s*:?\s+(?=[A-ZÄÖÜ0-9])", abschnitt)[-1]  # „Planungsleistungen nach § 34 HOAI Name Lemke-Uphaus GmbH“
        # Thüringer Vordruck (kommunal-verwaltungsportal, 11.12.2026): „AIT – Ingenieurbau Thüringen GmbH Name des Unternehmens …“
        abschnitt = re.sub(r"\s*\bName des (?:beauftragten )?Unternehmens\b", "", abschnitt)
        los_label = (m.group("los") or "").strip(" ,") or None
        for teil, los in an_lose_teilen(abschnitt) or [(abschnitt, los_label)]:
            if (a := _an_eintrag(teil, los, gesehen, feld)) is not None:
                aus.append(a)
        if len(aus) >= 20:
            break
    flach_liste = auftragnehmer_liste(aus)
    zeilen = auftragnehmer_vordruck_zeilen(text) if not flach_liste or "\n" in text else []
    if not flach_liste:
        return zeilen
    # flach lief der folgende Absatz in den Namen („Kleinfeldt GmbH Limburg-Eschhofen Die Beschaffung von …“, Wittenburg): die Zeile gilt
    # – nur wenn der Überhang ein Satz ist (mindestens vier Wörter, keine Rechtsform), nicht „… GmbH“ + „& Co. KG“ (Ratssysteme)
    def _satz_ueberhang(f, z) -> bool:
        rest = f.name[len(z.name) + 1:] if f.name.startswith(z.name + " ") else ""
        return len(rest.split()) >= 4 and not _RECHTSFORM.search(rest)

    if zeilen and all(any(_satz_ueberhang(f, z) for z in zeilen) for f in flach_liste):
        return zeilen
    return flach_liste


# Mehrere Unternehmen mit Losen in einem Feld (Probelauf Nachzug 11.12.2026): hinter dem Namen („ASS Einrichtungssysteme GmbH – Los 1 &
# Los 5 Firma FLS Lernräume GmbH – Los 3 & Los 7“, kommunal-hirsch-woelfl) bzw. davor („Los 10 – Holz & Raum (Innentüren) Los 11 – Benter
# Maler GmbH (Maler- und Bodenbelagsarbeiten) Los 12 – TILES ART (Fliesenarbeiten)“, kommunal-sonstige). Zusammengezogen war das ein Name.
_LOS_NR = r"\d{1,3}(?:\.\d{1,2})?"
_LOS_NACH = re.compile(r"\s+[–-]\s*(Lose?\s+" + _LOS_NR + r"(?:\s*(?:&|,|und|u\.)\s*(?:Los\s+)?" + _LOS_NR + r")*)(?=\s|$)")
_LOS_VOR = re.compile(r"(?:^|\s)Lose?\s+(" + _LOS_NR + r"(?:\s*(?:&|,|und|u\.)\s*(?:Los\s+)?" + _LOS_NR + r")*)\s*[–:-]\s+")
_GEWERK_KLAMMER = re.compile(r"\s*\((?![^)]*\b(?:GmbH|mbH|AG|KG|GbR)\b)[^()]*\)\s*$")


def an_lose_teilen(abschnitt: str) -> list[tuple[str, str]] | None:
    """(Teil, Los) je Unternehmen, wenn ein Feld mehrere Unternehmen mit Losen nennt (mindestens zwei Losmarken, siehe oben); sonst None.
    Was hinter der letzten Marke „Name – Los n“ steht, gehört zu keinem Los und fällt weg."""
    nach = list(_LOS_NACH.finditer(abschnitt))
    if len(nach) >= 2:
        teile, start = [], 0
        for m in nach:
            for nr in re.findall(_LOS_NR, m.group(1)):
                teile.append((abschnitt[start: m.start()], nr))
            start = m.end()
        return teile
    vor = list(_LOS_VOR.finditer(abschnitt))
    if len(vor) >= 2:
        teile = [(abschnitt[: vor[0].start()], None)] if abschnitt[: vor[0].start()].strip() else []
        for i, m in enumerate(vor):
            for nr in re.findall(_LOS_NR, m.group(1)):  # „Los 2 und Los 3: Tecpoles GmbH“ (hhva.de)
                teile.append((abschnitt[m.end(): vor[i + 1].start() if i + 1 < len(vor) else len(abschnitt)], nr))
        return teile
    return None


def _an_eintrag(abschnitt: str, los: str | None, gesehen: set, feld: bool = False) -> Auftragnehmer | None:
    """Ein Unternehmen aus dem Text hinter der Beschriftung: Name bis zur Anschrift, PLZ und Ort dahinter."""
    abschnitt = _AN_VORSPANN.sub("", abschnitt.strip(" :;-–&,"))
    if re.match(r"(?:[A-ZÄÖÜ][\wäöüß\-]*)?" + _STRASSE + r"\s*\d", abschnitt):
        return None  # nur die Anschrift, der Name stand vor der Beschriftung („Leipp Tief- und Straßenbau / Beauftragtes Unternehmen Robert-Bosch-Straße 5“)
    a = _AN_ANSCHRIFT.search(abschnitt)
    name, rest = (abschnitt[: a.start()], abschnitt[a.start():]) if a else (abschnitt, "")
    if re.match(r"\s*,?\s*(?:[A-ZÄÖÜ][\wäöüß\-]*)?" + _STRASSE + r"\s*,?\s*\d", rest):
        name = _AN_STRASSE_BEIWORT_ZUSATZ.sub(r"\g<n>", _AN_STRASSE_BEIWORT.sub("", name.rstrip()))
    if los is not None:
        name = _GEWERK_KLAMMER.sub("", name)  # „Benter Maler GmbH (Maler- und Bodenbelagsarbeiten)“
    ort_aus = None
    if (ao := _AN_AUS_ORT.match(name.strip())) is not None:  # „A.R.T. GmbH aus Magdeburg Vergaben im April …“ (13.12.2026)
        name, ort_aus = ao.group("n"), ao.group("o")
    name, ort_hinten = _an_name_ort(name.strip(" ,;:-–/"))
    ort_hinten = ort_hinten or ort_aus
    if _AN_NUR_CO.match(name):
        # Rest eines zerlegten „… GmbH & Co. KG“ (Ratssysteme, 16.12.2026): ``auftragnehmer_liste`` hängt ihn an den Eintrag davor
        return Auftragnehmer(name=name.strip(), ort=ort_hinten, los_nr=los)
    name = auftragnehmer_name(name) or ""
    # Befund 14.12.2026 (fehler1412c, evergabe 108529 „1. Auftragnehmer: Die Glaser GmbH“ wurde leer): seit der Artikel am Namensanfang
    # bleibt (``schema._AN_DAVOR``), traf ``_AN_KEIN_NAME`` („die …“) den ganzen Namen. Groß geschriebener Artikel mit Rechtsform und ohne
    # Satzverb ist ein Firmenname
    firma_mit_artikel = bool(re.match(r"(?:Der|Die|Das)\s+[A-ZÄÖÜ]", name) and _RECHTSFORM.search(name)
                             and not re.search(r"\s(?:wird|wurde|werden|wurden|ist|sind|hat|haben|erfolgt\w*|erhält|erhielt|an|mit)\s", name))
    if not firma_mit_artikel and re.match(r"(?:Der|Die|Das)\s+[A-ZÄÖÜ]", name):
        name = re.sub(r"^(?:Der|Die|Das)\s+", "", name)  # sonst wie bis 1412b ohne Artikel, nie ganz leer
    if (not 3 <= len(name) <= 150 or not re.search(r"[a-zäöüß]", name, re.I) or (_AN_KEIN_NAME.search(name) and not firma_mit_artikel)
            or not (re.match(r"[A-ZÄÖÜ0-9„\"(]", name) or _RECHTSFORM.search(name) or (feld and re.match(r"[a-zäöü]", name)))):
        return None
    kern = (re.sub(r"[^a-z0-9äöüß]", "", name.lower()), los)
    if kern in gesehen:
        return None
    gesehen.add(kern)
    po = next((p for p in _AN_PLZ_ORT.finditer(rest) if re.search(r"[a-zäöüß]", p.group(2)) and p.group(2) not in _KEIN_ORT), None)
    return Auftragnehmer(name=name, plz=po.group(1) if po else None, ort=po.group(2) if po else ort_hinten, los_nr=los)


# Auftragswert (07.12.2026; 10.12.2026 neu gefasst nach der Stichprobe von 1.253 Vergaben ohne und 292 mit Wert, je Quelle bis 25).
# Befund 10.12.2026: Vergaben mit Wert je Quelle fast nur doe (37,8 %), Ratssysteme und einzelne Kommunalseiten; die cosinex-Quellen
# 0,0 % (dtvp 0 von 3.499), obwohl ihre Verfahrensangaben „Wert aller im Rahmen dieses Verfahrens vergebenen Aufträge ohne MwSt.“
# nennen. Der alte Leser kannte die eForms-Beschriftungen nicht (cosinex, Datenservice-PDF der Deutschen eVergabe, HAD, bi-medien:
# „Wert aller in dieser Bekanntmachung vergebenen Verträge“, „Wert der Ausschreibung“), keine Zahlen mit Leerzeichen als
# Tausendertrenner („1 008 780,55 Euro“, „472 416.75 EUR“) und keine Fügungen wie „Auftragssumme beträgt“, „zum Angebotspreis von
# brutto …“. Fehltreffer des alten Lesers in der Stichprobe: Schwellen („… der Auftragswert 25.000 € ohne Umsatzsteuer übersteigt“,
# kommunal-hirsch-woelfl, -nolis, -wordpress), Wertklassen („Auftragswert: 20.000€ - 30.0000 € netto“, service-bund) und
# Schätzungen („Geschätzter Gesamtauftragswert: 55.100 €“, „ab Gesamtauftragssumme 250.000,00 Euro“).
# Drei Stufen: (1) Gesamtwert der Bekanntmachung, (2) Werte je Vertrag bzw. Los (Summe, je Los höchstens ein Wert), (3) freie
# Beschriftungen der Kommunal- und Ratsseiten (nur ein eindeutiger Wert). Nur vergebene Werte, keine Schätzung, keine Schwelle.
WERT_MINDEST = AUFTRAGSWERT_MINDEST  # „Auftragswert: 1“ (Losnummer, Zählung), Platzhalter 0,01 bzw. 1,00 EUR der Formulare sind kein Betrag

# Tausender mit Punkt oder Leerzeichen, englisch mit Komma („124,450 Euro“, „460,000 Euro“: Datenservice-PDF), sonst ohne Trenner
_ZAHL = r"(?P<b>\d{1,3}(?:[.  ]\d{3})+(?:[,.]\d{1,2}(?!\d))?|\d{1,3}(?:,\d{3})+(?![\d,])|\d+(?:[,.]\d{1,2}(?!\d))?)(?!\d)(?![.,]\d)"
_EINHEIT = r"(?:\s*(?P<mio>Mio\.?|Millionen))?"
# Zusätze zwischen Beschriftung und Betrag: „(brutto)“, „ohne MwSt.“, „(in Euro)“, „in €“, „:“, „beträgt“, „i.H.v.“, „von brutto“
_ZWISCHEN = (r"(?:\s*\((?:brutto|netto|inkl\.?[^)]{0,25}|ohne\s+mwst\.?|in\s+(?:euro|eur|€))\))*(?:\s+(?:ohne|inkl\.?|zzgl\.?)\s+(?:mwst|ust|umsatzsteuer)\.?)?"
             r"(?:\s*\((?:in\s+)?(?:euro|eur|€)\))?(?:\s+in\s+(?:euro|eur|€))?"
             r"(?:\s*:|\s+(?:i\.\s?H\.\s?v\.|in\s+höhe\s+von|von|beträgt|betragen|betrug|beläuft\s+sich\s+auf|lautet|liegt\s+bei))?"
             r"(?:\s+(?:brutto|netto)\b)?\s*:?\s*(?:(?:EUR|€|Euro)\s*)?")
_WERT_STUFEN = (
    ("gesamt", r"wert\s+aller\s+(?:im\s+rahmen\s+dieses\s+verfahrens|in\s+dieser\s+bekanntmachung)\s+vergebenen\s+(?:aufträge|verträge)"
               r"|gesamtwert\s+der\s+beschaffung(?:\s*\(ohne\s+mwst\.?\))?(?:\s+gesamtbeschaffungswert)?(?:\s+wert)?(?:\s+ohne\s+mwst\.?)?"),
    ("vertrag", r"wert\s+des\s+bezuschlagten\s+angebots|wert\s+der\s+ausschreibung|wert\s+des\s+angebots|wert\s+des\s+ergebnisses"
                r"|gesamtwert\s+des\s+auftrags\s*/\s*(?:des\s+)?loses(?:\s+wert)?"),
    ("frei", r"(?:gesamt|netto|brutto)?(?:auftragswert|auftrags-?\s?summe|auftragsvolumen|vergabesumme|zuschlagssumme|angebotssumme|angebotspreis"
             r"|bruttoendsumme|endsumme)|wert\s+des\s+(?:auftrags|zuschlags|vertrags)|zum\s+(?:gesamt)?preis"),
)
_WERT_MUSTER = re.compile(
    r"(?i)(?<![a-zäöüß])(?P<label>" + "|".join(f"(?P<{art}>{m})" for art, m in _WERT_STUFEN) + r")" + _ZWISCHEN + _ZAHL + _EINHEIT)
# davor: Schwelle bzw. Schätzung („ab einem Auftragswert von“, „Geschätzter Gesamtauftragswert“, „ursprünglich veranschlagter …“)
_WERT_DAVOR_NICHT = re.compile(
    r"(?i)(?:\b(?:ab|über|unter|oberhalb|unterhalb|bis(?:\s+zu)?|mindestens|höchstens|maximal|max\.|mehr\s+als|weniger\s+als|sobald|wenn|falls|sofern|soweit)"
    r"\s+(?:(?:ein|einem|einen|einer|eines|der|die|den|dem|des|das)\s+)?(?:(?:geschätzten|gesamten|voraussichtlichen)\s+)?"
    r"|\b(?:geschätzt|voraussichtlich|ursprünglich|veranschlagt|kalkuliert|gesamt|maximal|höchst|neu\s+geschätzt)\w*\s+)(?:netto-?|brutto-?)?$")
# Bedingungssatz davor („…, wenn bei Beschränkter Ausschreibung ohne Teilnehmerwettbewerb der Auftragswert 25.000,00 € … und bei
# freihändiger Vergabe der Auftragswert 15.000,00 € ohne Umsatzsteuer übersteigt“, kommunal-typo3, -wordpress): Vordruck, keine Angabe
_WERT_BEDINGUNG = re.compile(r"(?i)\b(?:wenn|weil|falls|sofern|soweit|sobald)\b(?:[^.;:!?]|(?<=\d)\.|\.(?=\s?\d))*$")
# dahinter: Schwelle („… übersteigt“, auch über Aufzählungen „1. … 2. …“ hinweg), Spanne („20.000€ - 30.0000 €“, „bis 40.000“), Satz
# je Zeiteinheit oder Stück, Prozent und Mengen („Auftragssumme von 450 PT“, „Angebotspreis: 100%“, doe)
_WERT_DAHINTER_NICHT = re.compile(
    r"(?i)^(?:[^.;]|(?<=\d)\.|\.(?=\d))*?\b(?:übersteig|überschreit|unterschreit|nicht\s+überschr|erreicht)|^\s*(?:€|eur|euro)?\s*(?:netto|brutto)?\s*(?:[-–]\s*\d|bis\s+\d)"
    r"|^\s*(?:%|prozent|pt\b|personentage|stunden|std\b|tage\b|monate\b|jahre\b|stück|m2|m²|km\b|kg\b|t\b)"
    r"|^\s*(?:€|eur|euro)?\s*(?:netto|brutto)?\s*(?:\(\s*)?(?:pro|je|per)\s+(?:jahr|monat|stunde|stück|tag|anno|einheit)|^\s*(?:€|eur|euro)?\s*/\s*(?:std|stunde|monat|jahr|stück)")
_LOS_KENNUNG = re.compile(r"\b(?:LOT|Los)[- ]?(\d{1,4})\b")


def betrag_de(roh: str) -> float | None:
    """Betrag in deutscher oder englischer Schreibweise: „1.008.780,55“, „1 008 780,55“, „472 416.75“, „99.270“, „22656,89“."""
    s = re.sub(r"[\s  ]", "", roh)
    if re.fullmatch(r"\d{1,3}(?:,\d{3})+", s):
        s = s.replace(",", "")  # „124,450“: englische Tausender (drei Nachkommastellen gibt es beim Euro nicht)
    elif "," in s:
        s = s.replace(".", "").replace(",", ".")
    elif re.search(r"\.\d{3}(?:\.|$)", s):
        s = s.replace(".", "")  # „99.270“, „1.234.567“: Tausenderpunkte
    try:
        return float(s)
    except ValueError:
        return None


def wert_kandidaten(text: str) -> list[tuple[str, float, str | None, str | None]]:
    """Beschriftete Beträge des Textes als (Stufe, Wert, Los, Grund der Ablehnung oder None); Stufen ``gesamt``, ``vertrag``, ``frei``."""
    flach = re.sub(r"\s+", " ", html.unescape(text).replace(" ", " "))
    aus: list[tuple[str, float, str | None, str | None]] = []
    for m in _WERT_MUSTER.finditer(flach):
        wert = betrag_de(m.group("b"))
        if wert is None:
            continue
        if m.group("mio"):
            wert *= 1_000_000
        stufe = next(art for art, _ in _WERT_STUFEN if m.group(art))
        grund = None
        if _WERT_DAVOR_NICHT.search(flach[max(0, m.start() - 40): m.start()]) or _WERT_BEDINGUNG.search(flach[max(0, m.start() - 140): m.start()]):
            grund = "schwelle_oder_schaetzung"
        elif _WERT_DAHINTER_NICHT.search(flach[m.end(): m.end() + 100]):
            grund = "schwelle_spanne_oder_satz"
        elif wert < WERT_MINDEST:
            grund = "zu_klein"
        los = None
        if stufe == "vertrag":
            vor = list(_LOS_KENNUNG.finditer(flach[max(0, m.start() - 250): m.start()]))
            los = vor[-1].group(1).lstrip("0") or "0" if vor else None
        aus.append((stufe, round(wert, 2), los, grund))
    return aus


def auftragswert_aus_text(text: str) -> float | None:
    """Vergebener Wert aus beschrifteten Angaben (Stufen siehe oben). Mehrere verschiedene Gesamtwerte, mehrere Werte für dasselbe Los
    oder mehrere freie Angaben (Lose, Schätzung und Zuschlag) → None; Schwellen, Schätzungen, Spannen und Platzhalter zählen nicht."""
    gueltig = [k for k in wert_kandidaten(text) if k[3] is None]
    gesamt = {w for s, w, _, _ in gueltig if s == "gesamt"}
    je_los: dict[str | None, set[float]] = {}
    for s, w, los, _ in gueltig:
        if s == "vertrag":
            je_los.setdefault(los, set()).add(w)
    summe = None if not je_los or any(len(w) > 1 for w in je_los.values()) else round(sum(next(iter(w)) for w in je_los.values()), 2)
    if gesamt:
        if len(gesamt) > 1:
            return None
        wert = next(iter(gesamt))
        # Gesamtwert und Verträge weit auseinander (Datenservice-PDF: „459.22 Euro“ gesamt, „460,000 Euro“ je Los): Schreibweise unklar
        return None if summe and not 0.02 <= wert / summe <= 50 else wert
    if je_los:
        return summe  # None bei zwei Beträgen für dasselbe Los (Bieterliste, Rangfolge): nicht entscheidbar
    frei = {w for s, w, _, _ in gueltig if s == "frei"}
    return next(iter(frei)) if len(frei) == 1 else None


def wert_ist_verworfen(text: str, wert: float) -> bool:
    """True, wenn ``wert`` im Text nur als Schwelle, Schätzung, Spanne oder Platzhalter vorkommt (Bestandskorrektur 10.12.2026)."""
    kandidaten = [k for k in wert_kandidaten(text) if abs(k[1] - wert) < 0.005]
    return bool(kandidaten) and all(k[3] is not None for k in kandidaten)


# --- Anwenden ---------------------------------------------------------------------------------


def _plz_bekannt(plz: str) -> bool:
    from ausschreibungen.geo import lade_verzeichnis

    return lade_verzeichnis().plz(plz) is not None


# Titel nur ein Aktenzeichen (Befund 16.12.2026, Kevelaer über kommunal-ionas 180026 „3.3-03-25“): die Liste nennt nur den Dateinamen,
# der Gegenstand steht im Vordruck des PDFs („Objekt: Lieferung eines Pritschenfahrzeuges mit Müllsammelaufbau für den Betriebshof der
# Wallfahrtsstadt Kevelaer“; Vergabe-Informationen: „Maßnahme: …“). Nur Kommunalseiten und nur diese Beschriftungen am Zeilenanfang:
# „Bezeichnung:“ bzw. „Leistung:“ sind in eForms-Texten Felder der Zuschlagskriterien („Bezeichnung: Preis“)
_NUR_AKTENZEICHEN = re.compile(r"(?=.*\d)(?!.*[A-Za-zÄÖÜäöüß]{4})[\w.\-/ ]{3,30}")
_GEGENSTAND_FELD = re.compile(r"^\s*(?:Objekt|Maßnahme|Auftragsgegenstand|Gegenstand\s+des\s+Auftrag(?:e)?s)\s*:\s*(?P<rest>.*)$")
_FELD_ZEILE = re.compile(r"^\s*[A-ZÄÖÜ][\wäöüß\-/ ().]{1,40}:\s*$")  # Beschriftung allein auf der Zeile („Auftraggeber:“)


def gegenstand_aus_vordruck(text: str) -> str | None:
    """Gegenstand aus „Objekt:“/„Maßnahme:“ eines Vordrucks (auch über bis zu vier Zeilen bis zur nächsten Beschriftung); None, wenn
    keiner dasteht oder er nur ein Platzhalter ist."""
    zeilen = text.split("\n")
    for i, z in enumerate(zeilen):
        if (m := _GEGENSTAND_FELD.match(z)) is None:
            continue
        teile = [m.group("rest")]
        for weiter in zeilen[i + 1: i + 5]:
            if _FELD_ZEILE.match(weiter):
                break
            teile.append(weiter)
        g = re.sub(r"\s+", " ", " ".join(teile)).strip(" ,;:-–")
        g = re.sub(r"(?<=[a-zäöüß])- (?!(?:und|oder|bzw|sowie|u)\b)(?=[a-zäöüß])", "", g)  # Trennung am Zeilenende („Vergabenum- mer“)
        if 8 <= len(g) <= 180 and re.search(r"[A-Za-zÄÖÜäöüß]{4}", g) and "./." not in g:
            return g
        return None
    return None


def fehlende_felder(modell: Bekanntmachung) -> dict:
    """Modellfelder, die der Volltext füllt; leer, wenn nichts fehlt oder nichts zu finden ist."""
    text = modell.volltext
    if MARKE in (modell.volltext_html or ""):  # erkannter Text (texterkennung): einzelne Ziffern können falsch sein
        text = echter_text(modell.volltext_html)
    if not text:
        if (getattr(modell, "bekanntmachungsart", None) == "vergabebekanntmachung" and getattr(modell, "auftragswert", None) is None
                and getattr(modell, "auftragnehmer", None)):
            wert = auftragswert_aus_auftragnehmern(modell.auftragnehmer)
            return {"auftragswert": wert} if wert is not None else {}
        return {}
    neu: dict = {}
    if (modell.quelle.startswith("kommunal-") and _NUR_AKTENZEICHEN.fullmatch(modell.titel.strip())
            and (g := gegenstand_aus_vordruck(text)) is not None):
        neu["titel"] = f"{modell.titel.strip()} {g}"  # „3.3-03-25 Lieferung eines Pritschenfahrzeuges …“ (16.12.2026)
    if not modell.referenznummer and modell.auftraggeber_name not in NUMMER_IST_HAUSHALTSSTELLE:
        wert = referenz_aus_text(text)
        if wert:
            neu["referenznummer"] = wert
    if not modell.cpv_codes:
        codes = cpv_aus_text(text)
        if codes:
            neu["cpv_codes"] = codes
    adresse = modell.auftraggeber
    if modell.land == "DE" and not (adresse and (adresse.plz or adresse.ort or adresse.land not in (None, "DE"))):
        fund = adresse_aus_text(text, modell.auftraggeber_name, _plz_bekannt)
        if fund:
            neu["auftraggeber"] = ((adresse or Adresse()).model_dump() | {"plz": fund[0], "ort": fund[1]})
    if modell.bekanntmachungsart == "vergabebekanntmachung":
        if not modell.auftragnehmer and (liste := ohne_auftraggeber(auftragnehmer_aus_text(text), modell.auftraggeber_name)):
            neu["auftragnehmer"] = [a.model_dump() for a in liste]
        if modell.auftragswert is None:
            # beschrifteter Wert, sonst die Summe der Werte je Auftragnehmer (eForms, cosinex-Verfahrensangaben; 10.12.2026). Nicht aus
            # dem eForms-Text des Datenservice: dort steht der Wert in Feldern, der Text nennt nur Schwellen und Höchstmengen
            wert = auftragswert_aus_text(text) if not modell.quelle.startswith(WERT_NIE_AUS_TEXT) else None
            if wert is None and modell.auftragnehmer:
                wert = auftragswert_aus_auftragnehmern(modell.auftragnehmer)
            if wert is not None:
                neu["auftragswert"] = wert
    return neu


def zeile_ergaenzen(zeile) -> dict:
    """Leere Felder einer Tabellenzeile aus ihrem Volltext füllen (samt Lage, Bundesland, Kategorien); liefert, was
    neu ist. Gruppe und Verfahren ordnet der Aufrufer neu zu."""
    from ausschreibungen.categories.katalog import standard_katalog
    from ausschreibungen.categories.lauf import zeile_zuordnen
    from ausschreibungen.model.tabellen import modell_aus_zeile, zeile_aus_modell

    if not zeile.volltext:
        return {}
    modell = modell_aus_zeile(zeile)
    neu = fehlende_felder(modell)
    if not neu:
        return {}
    modell = Bekanntmachung.model_validate(modell.model_dump(mode="json") | neu)
    frisch = zeile_aus_modell(modell, importiert_am=zeile.importiert_am)
    for spalte in ("titel", "referenznummer", "auftraggeber_plz", "auftraggeber_ort", "cpv_haupt", "cpv_codes", "breite", "laenge", "ort_herkunft", "auftragnehmer", "auftragswert"):
        setattr(zeile, spalte, getattr(frisch, spalte))
    zeile.bundesland = zeile.bundesland or frisch.bundesland
    zeile.felder = frisch.felder
    if "cpv_codes" in neu:
        zeile_zuordnen(standard_katalog(), zeile)
    return neu


STAPEL = 1000


def bestand_fuellen(url: str, probe: bool = False, melden=lambda _: None) -> dict[str, int]:
    """Bestand ohne Neu-Import füllen; danach ``gruppen neu``. Jede Änderung wird als Zeile ``AENDERUNG {json}``
    gemeldet (Grundlage einer Rücknahme). ``probe`` schreibt nichts."""
    import json
    from collections import Counter

    from sqlalchemy import select
    from sqlalchemy.orm import Session

    from ausschreibungen.model import db
    from ausschreibungen.model.tabellen import BekanntmachungZeile as B

    zaehler: Counter = Counter()
    engine = db.engine_fuer(url)
    try:
        with Session(engine) as sitzung:
            ids = list(sitzung.scalars(select(B.id).where(B.volltext.is_not(None)).order_by(B.id)))
            for beginn in range(0, len(ids), STAPEL):
                for zeile in sitzung.scalars(select(B).where(B.id.in_(ids[beginn : beginn + STAPEL]))):
                    zaehler["geprueft"] += 1
                    try:
                        with sitzung.no_autoflush:
                            neu = zeile_ergaenzen(zeile)
                    except ValueError as fehler:
                        zaehler["ungueltig"] += 1
                        sitzung.expire(zeile)
                        melden(f"  UNGUELTIG {zeile.id}: {str(fehler)[:150]}")
                        continue
                    for feld in neu:
                        zaehler[feld] += 1
                    if neu:
                        zaehler["geaendert"] += 1
                        melden("AENDERUNG " + json.dumps({"id": zeile.id, "quelle": zeile.quelle} | neu, ensure_ascii=False))
                if probe:
                    sitzung.rollback()
                else:
                    sitzung.commit()
                sitzung.expunge_all()
    finally:
        engine.dispose()
    return dict(zaehler)


def an_quellfelder_mit_text() -> frozenset[str]:
    """Quellen, deren Parser die Auftragnehmer aus eigenen Feldern setzt und deren alter Textleser sie ergänzt haben kann: doe
    (eForms-Gewinner), cosinex (Verfahrensangaben, 10.12.2026). Fällt bei der Bereinigung ein Eintrag weg, liest der Bestand den Text neu."""
    from ausschreibungen.importer.volltext import COSINEX

    return frozenset({"doe", "ted"} | COSINEX)


def an_quellfelder_ohne_text() -> frozenset[str]:
    """Quellen, deren Auftragnehmer nur aus Feldern stammen, nie aus dem Text (11.12.2026): die eva-Bieterportale (``awardedSuppliers`` der
    Zuschlagsantwort, ``crawler/eva_bieterportal.py``). Ihr Text nennt keinen Gewinner; der Bestand bereinigt nur."""
    from ausschreibungen.crawler.instanzen import EVA

    return frozenset(EVA)


def _kern(text: str) -> str:
    return re.sub(r"[^a-z0-9äöüß]", "", html.unescape(text).lower())


def an_ohne_textbeleg(liste: list[Auftragnehmer], text: str | None) -> bool:
    """True, wenn ein Name im Text nicht vorkommt: dann stammt er nicht vom Textleser, sondern aus Feldern der Quelle bzw. aus einem
    Zuschlag derselben GUID (Schutz für Quellen, die ``an_quellfelder_*`` nicht kennt; 11.12.2026)."""
    kern_text = _kern(text or "")
    return any(_kern(a.name) not in kern_text for a in liste)


def lade_vorher(pfad) -> dict[int, tuple[list, list | None]]:
    """id → (alter Wert, neuer Wert) aus den ``AENDERUNG {json}``-Zeilen eines früheren Laufs (nur Zeilen mit altem Wert)."""
    import json

    vorher: dict[int, tuple[list, list | None]] = {}
    with open(pfad, encoding="utf-8") as datei:
        for zeile in datei:
            if zeile.startswith("AENDERUNG "):
                d = json.loads(zeile[len("AENDERUNG "):])
                if d.get("alt") and d.get("neu"):  # geleerte bleiben geleert
                    vorher[d["id"]] = (d["alt"], d["neu"])
    return vorher


def bestand_auftragnehmer_neu(url: str, probe: bool = False, melden=lambda _: None, vorher=None) -> dict[str, int]:
    """Auftragnehmer im Bestand neu bestimmen (07.12.2026, nach der Bereinigung): doe behält die eForms-Gewinner, die cosinex-Quellen
    (10.12.2026) die der Verfahrensangaben, jeweils bereinigt (ohne verbliebene → aus dem Text); die übrigen Quellen lesen ihren Text neu. Jede Änderung als ``AENDERUNG {json}`` mit
    altem und neuem Wert (Grundlage einer Rücknahme). ``probe`` schreibt nichts.

    11.12.2026 (Probelauf: 587 Gewinner der eva-Bieterportale geleert): Auftragnehmer, die nicht aus dem Text stammen, werden nur bereinigt,
    nie aus dem Text ersetzt oder geleert – die eva-Bieterportale (``an_quellfelder_ohne_text``), die per Deeplink übernommenen Gewinner der
    Zuschlagsmeldungen (``zuschlag.ist_ziel``) und jeder Eintrag, dessen Name im Text nicht vorkommt (``an_ohne_textbeleg``).

    13.12.2026: ``vorher`` (Pfad der Ausgabe eines früheren Laufs): trägt eine Zeile noch genau den damals geschriebenen Wert, gilt dessen
    alter Wert als bisheriger (Lauf vom 13.12.2026 schnitt „Alpha IC GmbH Platz der Menschenrechte 1“ zu „Alpha IC GmbH Platz der“; bei doe,
    cosinex und den eva-Bieterportalen wird nur bereinigt, der volle Name stand nur noch im alten Wert)."""
    import json
    from collections import Counter

    from sqlalchemy import null as sa_null
    from sqlalchemy import or_, select
    from sqlalchemy.orm import Session

    from ausschreibungen.model import db
    from ausschreibungen.model.tabellen import BekanntmachungZeile as B
    from ausschreibungen.model.tabellen import modell_aus_zeile, zeile_aus_modell
    from ausschreibungen.importer import zuschlag

    mit_text = an_quellfelder_mit_text()
    ohne_text = an_quellfelder_ohne_text()
    frueher = lade_vorher(vorher) if vorher else {}
    zaehler: Counter = Counter()
    engine = db.engine_fuer(url)
    try:
        with Session(engine) as sitzung:
            # 14.12.2026: auch übrige Bekanntmachungen, die schon Auftragnehmer tragen (doe-Auftragsänderungen „berichtigung“, 2.670 Zeilen,
            # darunter 5 mit der Vergabestelle „SIB Fachverwaltung E-Vergabe“ als Gewinner); ohne Auftragnehmer bleiben sie unberührt
            ids = list(sitzung.scalars(select(B.id).where(or_(B.bekanntmachungsart == "vergabebekanntmachung", B.auftragnehmer.is_not(None)))
                                       .order_by(B.id)))
            for beginn in range(0, len(ids), STAPEL):
                for zeile in sitzung.scalars(select(B).where(B.id.in_(ids[beginn : beginn + STAPEL]))):
                    zaehler["geprueft"] += 1
                    alt = zeile.auftragnehmer or None
                    if zeile.bekanntmachungsart != "vergabebekanntmachung" and alt is None:
                        continue  # JSON-null
                    try:
                        with sitzung.no_autoflush:
                            modell = modell_aus_zeile(zeile)
                            text = echter_text(modell.volltext_html) if MARKE in (modell.volltext_html or "") else modell.volltext
                            bisher = modell.auftragnehmer
                            if (f := frueher.get(zeile.id)) is not None and f[1] == alt:
                                bisher = [Auftragnehmer.model_validate(a) for a in f[0]]
                                zaehler["aus_vorher"] += 1
                            if zeile.quelle in mit_text:
                                liste = auftragnehmer_liste(bisher)
                                if text and (not liste or len(liste) < len(bisher)):
                                    # doe/cosinex: fiel ein Eintrag weg, stammte er meist aus dem Text (alter Leser) → Text neu lesen
                                    liste = auftragnehmer_aus_text(text) or liste
                            elif bisher and (zeile.quelle in ohne_text or an_ohne_textbeleg(bisher, text)
                                             # Zuschlagsmeldungen mit Deeplink: Unternehmen aus dem Zuschlag derselben GUID (``zuschlag.py``)
                                             or zuschlag.ist_ziel(zeile.quelle, zeile.bekanntmachungsart, zeile.vergabeunterlagen_url)):
                                liste = auftragnehmer_liste(bisher)  # nicht aus dem Text: nur bereinigen
                                zaehler["aus_feldern_behalten"] += 1
                            else:
                                liste = auftragnehmer_aus_text(text) if text else []
                            liste = ohne_auftraggeber(liste, zeile.auftraggeber_name)  # 13.12.2026: Auftraggeber selbst nie als Auftragnehmer
                            neu = [a.model_dump(mode="json") for a in liste] or None
                            if neu == alt:
                                continue
                            frisch = zeile_aus_modell(modell.model_copy(update={"auftragnehmer": liste}), importiert_am=zeile.importiert_am)
                            # leer: SQL-NULL, nicht JSON-null (07.12.2026: 19 geleerte Zeilen trugen JSON-null)
                            zeile.auftragnehmer = frisch.auftragnehmer if neu is not None else sa_null()
                            zeile.felder = frisch.felder
                    except ValueError as fehler:
                        zaehler["ungueltig"] += 1
                        sitzung.expire(zeile)
                        melden(f"  UNGUELTIG {zeile.id}: {str(fehler)[:150]}")
                        continue
                    zaehler["geaendert"] += 1
                    zaehler["geleert" if neu is None else "neu" if alt is None else "ersetzt"] += 1
                    melden("AENDERUNG " + json.dumps({"id": zeile.id, "quelle": zeile.quelle, "alt": alt, "neu": neu}, ensure_ascii=False))
                if probe:
                    sitzung.rollback()
                else:
                    sitzung.commit()
                sitzung.expunge_all()
    finally:
        engine.dispose()
    return dict(zaehler)


# Quellen, deren Parser den Wert aus eigenen Feldern setzt (eForms, Ratssysteme, Amtsblätter, Landesportal BW): dort korrigiert der
# Bestand nur Platzhalter unter 100 EUR, keinen Wert, den der Textleser anders lesen würde
WERT_AUS_QUELLFELDERN = ("doe", "ted", "ratssysteme-", "kommunal-amtsblatt", "vergabe-landbw", "kommunal-wittich")
# Quellen, deren leerer Wert nie aus dem Text gefüllt wird: doe (eForms-Felder; der Text nennt nur Schwellen und Höchstmengen) und
# kommunal-wittich (Befund 16.12.2026, Waldlaubersheim 466_50_2026 S. 18): der Volltext trägt um den Beschluss bis zu 1.200 Zeichen
# Umfeld; „Vergabe zur Installation des Schließsystems an EB Sicherheitssysteme GmbH“ (ohne Betrag im Satz) bekam so den
# „Angebotspreis von 24.212,93 €“ der Vergabe an Teschner aus dem Tagesordnungspunkt davor (ebenso Trockenbau Münch, Schweich 49/2026,
# 128.090,05 €). Der Parser liest den Betrag nur aus dem Satz bzw. Listenpunkt des Auftragnehmers (``kommunal_wittich.betrag_nach``).
WERT_NIE_AUS_TEXT = ("doe", "ted", "kommunal-wittich")


def neuer_auftragswert(quelle: str, alt: float | None, text: str | None, auftragnehmer: list[Auftragnehmer]) -> tuple[float | None, str | None]:
    """(neuer Wert, Grund) einer Vergabe im Bestand (10.12.2026); Grund None, wenn der Wert bleibt. Platzhalter unter 100 EUR fallen
    weg; ein Wert, der im Text nur als Schwelle, Schätzung oder Spanne steht (alter Textleser), ebenso; ein leerer Wert wird aus dem
    Text bzw. der Summe der Werte je Auftragnehmer gefüllt (eForms zuerst die Gewinner, sonst zuerst der Text)."""
    eigene = quelle.startswith(WERT_AUS_QUELLFELDERN)
    grund = None
    if alt is not None and alt < AUFTRAGSWERT_MINDEST:
        alt, grund = None, "platzhalter"
    elif alt is not None and not eigene and text and wert_ist_verworfen(text, alt):
        alt, grund = None, "schwelle_schaetzung_spanne"
    if alt is not None:
        return alt, None
    aus_text = auftragswert_aus_text(text) if text and not quelle.startswith(WERT_NIE_AUS_TEXT) else None  # siehe ``WERT_NIE_AUS_TEXT``
    aus_an = auftragswert_aus_auftragnehmern(auftragnehmer)
    neu = aus_text if aus_text is not None else aus_an
    if neu is not None:
        grund = (grund + "+" if grund else "") + ("text" if neu == aus_text else "auftragnehmer")
    return neu, grund


def bestand_auftragswert_neu(url: str, probe: bool = False, melden=lambda _: None) -> dict[str, int]:
    """Auftragswert der Vergaben im Bestand neu bestimmen (10.12.2026, ``geo --auftragswert-neu``): Platzhalter und Schwellen leeren,
    Leeres aus dem Text bzw. den Werten je Auftragnehmer füllen (``neuer_auftragswert``). Jede Änderung als ``AENDERUNG {json}`` mit
    altem und neuem Wert und Grund (Grundlage einer Rücknahme); am Ende eine Zusammenfassung. ``probe`` schreibt nichts. Vorher
    die cosinex-Quellen neu einlesen (Verfahrensangaben mit Wert, Auftragsänderungen als Vergabe)."""
    import json
    from collections import Counter

    from sqlalchemy import select
    from sqlalchemy.orm import Session

    from ausschreibungen.model import db
    from ausschreibungen.model.tabellen import BekanntmachungZeile as B
    from ausschreibungen.model.tabellen import modell_aus_zeile, zeile_aus_modell

    zaehler: Counter = Counter()
    engine = db.engine_fuer(url)
    try:
        with Session(engine) as sitzung:
            ids = list(sitzung.scalars(select(B.id).where(B.bekanntmachungsart == "vergabebekanntmachung").order_by(B.id)))
            for beginn in range(0, len(ids), STAPEL):
                for zeile in sitzung.scalars(select(B).where(B.id.in_(ids[beginn : beginn + STAPEL]))):
                    zaehler["geprueft"] += 1
                    alt = zeile.auftragswert
                    try:
                        with sitzung.no_autoflush:
                            modell = modell_aus_zeile(zeile)
                            text = echter_text(modell.volltext_html) if MARKE in (modell.volltext_html or "") else modell.volltext
                            neu, grund = neuer_auftragswert(zeile.quelle, alt, text, modell.auftragnehmer)
                            if grund is None or neu == alt:
                                continue
                            frisch = zeile_aus_modell(modell.model_copy(update={"auftragswert": neu}), importiert_am=zeile.importiert_am)
                            zeile.auftragswert = neu
                            zeile.felder = frisch.felder
                    except ValueError as fehler:
                        zaehler["ungueltig"] += 1
                        sitzung.expire(zeile)
                        melden(f"  UNGUELTIG {zeile.id}: {str(fehler)[:150]}")
                        continue
                    zaehler["geaendert"] += 1
                    zaehler["geleert" if neu is None else "neu" if alt is None else "ersetzt"] += 1
                    for teil in grund.split("+"):
                        zaehler["grund_" + teil] += 1
                    melden("AENDERUNG " + json.dumps({"id": zeile.id, "quelle": zeile.quelle, "alt": alt, "neu": neu, "grund": grund}, ensure_ascii=False))
                if probe:
                    sitzung.rollback()
                else:
                    sitzung.commit()
                sitzung.expunge_all()
    finally:
        engine.dispose()
    return dict(zaehler)


def ergaenzen(modell: Bekanntmachung) -> Bekanntmachung:
    neu = fehlende_felder(modell)
    return Bekanntmachung.model_validate(modell.model_dump(mode="json") | neu) if neu else modell
