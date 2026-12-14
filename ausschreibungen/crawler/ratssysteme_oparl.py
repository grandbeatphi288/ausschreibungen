"""Vergabebeschlüsse aus Ratsinformationssystemen mit OParl-Schnittstelle (JSON, OParl 1.0/1.1), Welle 14.12.2026:
``ratssysteme-oparl``.

Befund der Recherche-Sitzung vom 13.12.2026 (``ratssysteme-weitere-2026-12-13-systeme.tsv``/``-vergaben.tsv``): rund 100 lebende
OParl-Systeme, Stichproben der Vorlagen 2026 mit den festen Regeln aus ``ratssysteme`` ergaben 254 Vergaben mit Auftragnehmer, am
meisten bei more!rubin (``*.gremien.info``, VG Kirchberg) in RLP-Verbandsgemeinden, dazu SessionNet-OParl der Landeshauptstadt
Dresden und SD.NET RIM (ekom21). Vergaben aus Ratsberichten zählen als vergebene Aufträge (Nutzer 26.11.2026). Systeme, die die
Recherche wegen der Sperrregeln des Projekts nicht abgerufen hat (``*.sitzung-online.de``, Komm.ONE, Köln), und Systeme, die schon
ein anderer Ratssystem-Baustein liest, sind nicht dabei.

Ablauf je System (``Stelle``, OParl-``System``):

* ``System`` → ``body``-Liste → je ``Body`` mit Vorlagenliste (``paper``) ein Abschnitt. Die Filter ``modified_since`` beachten nicht
  alle Systeme (more!rubin liefert alles, ``modified`` ist dort bei allen Objekten der Tag des letzten Exports), die Sortierung ist
  verschieden: more!rubin und SD.NET RIM älteste zuerst (Seite 1 = 2017 bzw. 2022), SessionNet-OParl (Dresden) neueste zuerst.
  Die erste Seite entscheidet: älteste zuerst → ab der letzten Seite rückwärts (``links.prev``), sonst vorwärts (``links.next``).
* Je Vorlage (``Paper``) mit Datum ab 01.01.2026 ein Auftrag (Quell-ID = ``id`` ohne Schema). Erst ``REIF_NACH`` nach dem Datum der
  Vorlage (Beschluss gefasst, Beschlussausfertigung angehängt – Dresden hängt sie rund zwei Wochen nach der Vorlage an); jüngere
  folgen in einer späteren Nacht. Das Blättern endet nach zwei Seiten ohne Vorlage von 2026 (more!rubin sortiert nach der ID,
  nicht nach dem Datum) bzw. (inkrementell, wenn die Liste einmal bis 2025 gelesen ist) an der ersten Seite, deren reife Vorlagen
  alle schon gelesen sind.
* Nur Vorlagen, deren Betreff nach Vergabe klingt (``ist_kandidat``), werden gelesen. Text: more!rubin liefert den Text des
  Vorlage-PDF im Objekt (``mainFile.text``) – keine weitere Anfrage; sonst wird das PDF geladen (``mainFile`` bzw.
  „Beschluss…“/„Vorlage…“ aus ``auxiliaryFile``). Die festen Regeln aus ``ratssysteme``/``ratssysteme_allris`` suchen den
  Auftragnehmer im Beschluss(vorschlag);
  nur Vorlagen mit Auftragnehmer werden Bekanntmachungen. Dazu die beschließende Sitzung (``consultation`` → ``Meeting``, eine
  Anfrage je Treffer) für die Volltextzeile „Sitzung: … am …“.

Rohdatei: ZIP mit ``eintrag.json`` (Stelle, Körperschaft, das ``Paper``-Objekt, Sitzung) und ggf. ``vorlage.pdf``. Kein
Veröffentlichungsdatum: Vorlagen- und Sitzungstag stehen im Volltext (Nutzerentscheidung 05.12.2026 wie SessionNet/ALLRIS).
Auftraggeber ist die Körperschaft des ``Body`` (more!rubin: Verbandsgemeinde, Ortsgemeinden, Zweckverbände je eigener Body), bei
Platzhalternamen („Instance 0001“, Dresden) und in der Golden-Prüfung (das einzelne ``Paper`` nennt den Body in OParl 1.0 nicht)
der Name der Stelle. Je Server höchstens alle ``rate_limit_sekunden`` eine Anfrage, auch über Hosts derselben ``gruppe`` (alle
``*.gremien.info`` und ``ris.kirchberg-hunsrueck.de`` liegen auf 167.235.84.194).
"""

from __future__ import annotations

import io
import json
import re
import time
import zipfile
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from urllib.parse import urlsplit

from ausschreibungen.crawler import html_hilfen as h
from ausschreibungen.crawler import kommunal_weblication as wb
from ausschreibungen.crawler import ratssysteme as rs
from ausschreibungen.crawler import ratssysteme_allris as ra
from ausschreibungen.crawler.basis import Auftrag, Modus, Rohdatei
from ausschreibungen.crawler.http import BotSperre
from ausschreibungen.model.schema import Bekanntmachung

KENNUNG = "ratssysteme-oparl"
_V = "vergabebekanntmachung"
START = date(2026, 1, 1)  # Vorlagen ab 2026 (wie SessionNet/ALLRIS: Sitzungen ab Januar 2026)
REIF_NACH = timedelta(days=28)  # Vorlage erst lesen, wenn der Beschluss gefasst und angehängt sein dürfte
# Obergrenze der Listenseiten je Body und Lauf, nur als Sicherung. Probelauf 14.12.2026: Dresden liefert 10 Vorlagen je Seite, 2026
# sind es rund 90 Seiten – die erste Grenze von 80 Seiten endete vor Januar, die Marke „#ab-2026“ fehlte
SEITEN_JE_BODY = 300
BODY_SEITEN = 5  # Seiten der Body-Liste
MIN_TEXT = 200  # kürzerer Text im Objekt gilt als leer (Scan ohne Texterkennung)
MARKE = "#ab-2026"  # Fortschritt „<Vorlagenliste>#ab-2026“: die Liste ist einmal bis zu den Vorlagen vor 2026 gelesen
# Befund 14.12.2026 (Enkenbach-Alsenborn): more!rubin sortiert nach der ID, nicht nach dem Datum – auf der letzten Seite der VG stehen
# 54 Vorlagen von 2026 neben 35 von 2024/2025. Das Blättern endet erst nach so vielen Seiten nacheinander ganz ohne Vorlage von 2026
# (die erste Fassung hörte an der ersten Vorlage vor 2026 auf; in Enkenbach-Alsenborn fehlten so 18 der 42 Vergaben der Recherche)
SEITEN_OHNE_2026 = 2


@dataclass(frozen=True)
class Stelle:
    schluessel: str  # Host bzw. Host/Mandant („rim.ekom21.de/guxhagen“): Anfang der Quell-IDs
    name: str  # Körperschaft des Systems (Rückfall für den Auftraggeber, Golden-Prüfung)
    land: str
    system: str  # Adresse des OParl-Objekts ``System``
    gruppe: str | None = None  # gemeinsamer Server: Abstand über alle Hosts der Gruppe
    text_im_objekt: bool = False  # more!rubin: Text des Vorlage-PDF in ``mainFile.text``


# Stufe 1 (14.12.2026): die Systeme, in denen die Recherche vom 13.12.2026 Vergaben mit Auftragnehmer gefunden hat
# (``ratssysteme-weitere-2026-12-13-vergaben.tsv``). Kommentar: Vergaben mit Auftragnehmer im Probelauf vom 14.12.2026 (Vorlagen
# vom 01.01. bis 16.11.2026). Namen = Name des Haupt-Body im OParl-System (Rückfall für den Auftraggeber). Nicht dabei: Systeme ohne
# Vorlagen 2026 oder ohne Treffer in der Stichprobe (Weida-Land, Ulm, Düsseldorf/Neuss/Mönchengladbach über itk-rheinland, ekom21
# Aarbergen, Cölbe, Ehringshausen, Fernwald, Glashütten, Willingen, Hessisch Lichtenau), Rödinghausen (ein unsicherer Treffer),
# Endpunkte ohne Body (nicht freigeschaltet) und die Listen mit Zeitüberschreitung (kdvz-frechen). Nach dem Probelauf vom 14.12.2026
# (alle Vorlagen ab Januar) entfallen Darmstadt, Merseburg und Homberg (Ohm): keine Vergabe mit Auftragnehmer im Betreff-Sinn (die
# Treffer der Recherche waren Bestellung eines Abschlussprüfers bzw. Mitteilungen ohne Vergabe-Betreff, Homberg eine Vorlage vom
# 17.12.).
_RUBIN = "167.235.84.194"  # more!rubin-Cloud (more! software), alle *.gremien.info und ris.kirchberg-hunsrueck.de
_RESCALED = "waf.rescaled.com"  # *.ratsinfomanagement.net hinter demselben Eingang (SD.NET RIM)
STELLEN: tuple[Stelle, ...] = (
    Stelle("ris.kirchberg-hunsrueck.de", "Verbandsgemeinde Kirchberg", "RP", "https://ris.kirchberg-hunsrueck.de/oparl/system", _RUBIN, True),  # 72
    Stelle("enkenbach-alsenborn.gremien.info", "Verbandsgemeinde Enkenbach-Alsenborn", "RP", "https://enkenbach-alsenborn.gremien.info/oparl/system", _RUBIN, True),  # 38
    Stelle("montabaur.gremien.info", "Verbandsgemeinde Montabaur", "RP", "https://montabaur.gremien.info/oparl/system", _RUBIN, True),  # 42
    Stelle("rheinlahnkreis.gremien.info", "Rhein-Lahn-Kreis", "RP", "https://rheinlahnkreis.gremien.info/oparl/system", _RUBIN, True),  # 12
    Stelle("westerburg.gremien.info", "Verbandsgemeinde Westerburg", "RP", "https://westerburg.gremien.info/oparl/system", _RUBIN, True),  # 10
    Stelle("herxheim.gremien.info", "Verbandsgemeinde Herxheim", "RP", "https://herxheim.gremien.info/oparl/system", _RUBIN, True),  # 9
    Stelle("bad-kreuznach-stadt.gremien.info", "Stadt Bad Kreuznach", "RP", "https://bad-kreuznach-stadt.gremien.info/oparl/system", _RUBIN, True),  # 8
    Stelle("emmelshausen.gremien.info", "Verbandsgemeinde Hunsrück-Mittelrhein", "RP", "https://emmelshausen.gremien.info/oparl/system", _RUBIN, True),  # 8
    Stelle("castroprauxel.gremien.info", "Stadt Castrop-Rauxel", "NW", "https://castroprauxel.gremien.info/oparl", _RUBIN, True),  # 1
    Stelle("oparl.dresden.de", "Landeshauptstadt Dresden", "SN", "https://oparl.dresden.de/system"),  # 158
    Stelle("oparl.stadt-muenster.de", "Stadt Münster", "NW", "https://oparl.stadt-muenster.de/system"),  # 1
    Stelle("oparl.stadt-pirmasens.de", "Stadt Pirmasens", "RP", "https://oparl.stadt-pirmasens.de/oparl/system"),  # 1
    Stelle("rim.ekom21.de/guxhagen", "Gemeinde Guxhagen", "HE", "https://rim.ekom21.de/guxhagen/webservice/oparl/v1.1/system", "rim.ekom21.de"),  # 8
    Stelle("rim.ekom21.de/grossalmerode", "Stadt Großalmerode", "HE", "https://rim.ekom21.de/grossalmerode/webservice/oparl/v1.1/system", "rim.ekom21.de"),  # 4
    Stelle("rim.ekom21.de/schmitten", "Gemeinde Schmitten im Taunus", "HE", "https://rim.ekom21.de/schmitten/webservice/oparl/v1.1/system", "rim.ekom21.de"),  # 3
    Stelle("soegel.ratsinfomanagement.net", "Samtgemeinde Sögel", "NI", "https://soegel.ratsinfomanagement.net/webservice/oparl/v1.1/system", _RESCALED),  # 5
    Stelle("kronberg.ratsinfomanagement.net", "Stadt Kronberg im Taunus", "HE", "https://kronberg.ratsinfomanagement.net/webservice/oparl/v1.1/system", _RESCALED),  # 1
)
NACH_SCHLUESSEL = {s.schluessel: s for s in STELLEN}


def ohne_schema(url: str) -> str:
    return url.split("://", 1)[-1]


def stelle_der_quell_id(qid: str) -> Stelle:
    """Stelle zu einer Quell-ID bzw. Adresse (ohne Schema): der längste passende Schlüssel."""
    ohne = ohne_schema(qid).lower()
    passend = [s for s in STELLEN if ohne == s.schluessel or ohne.startswith(s.schluessel + "/")]
    if not passend:
        raise KeyError(f"{KENNUNG}: keine Stelle für {qid!r}")
    return max(passend, key=lambda s: len(s.schluessel))


def quell_id(paper_id: str) -> str:
    """Quell-ID einer Vorlage: ihre OParl-``id`` ohne Schema (Dresden liefert ``http://``, die anderen ``https://``)."""
    return ohne_schema(paper_id.strip())


# --- Objekte -----------------------------------------------------------------------------------------------------------


def papier_datum(p: dict) -> date | None:
    """Datum der Vorlage (``date``), sonst der Tag der Anlage (``created``)."""
    for wert in (p.get("date"), p.get("created")):
        if isinstance(wert, str) and re.match(r"\d{4}-\d{2}-\d{2}", wert):
            try:
                return date.fromisoformat(wert[:10])
            except ValueError:
                continue
    return None


def papiere(seite: dict) -> list[dict]:
    """Vorlagen einer Listenseite (ohne gelöschte und ohne Vorlagen ohne Betreff)."""
    return [p for p in (seite.get("data") or []) if isinstance(p, dict) and not p.get("deleted") and p.get("id") and h.norm(p.get("name") or "")]


def aelteste_zuerst(seite: dict) -> bool:
    """Liste älteste zuerst (more!rubin, SD.NET RIM): die erste Seite steigt an oder endet vor 2026 und es gibt weitere Seiten."""
    links = seite.get("links") or {}
    if not links.get("last") or links.get("last") == links.get("self"):
        return False
    tage = [d for d in (papier_datum(p) for p in papiere(seite)) if d]
    return bool(tage) and (tage[0] < tage[-1] or max(tage) < START)


def _seite_davor(url: str | None) -> str | None:
    """Vorige Seite aus der Seitenzahl (``…/page/11`` bzw. ``?page=11``), wenn ``links.prev`` fehlt."""
    m = re.search(r"(page[/=])(\d+)", url or "")
    if not m or int(m.group(2)) <= 1:
        return None
    return url[:m.start(2)] + str(int(m.group(2)) - 1) + url[m.end(2):]


def titel_der_vorlage(p: dict) -> str:
    return h.norm(p.get("name") or "") or ""


# „Vergabenummer: 2026-863-00010, …“ (Dresden), „Vergabe der Fenster …“, „Auftragserteilung“; dazu Anschaffung/Kauf/Lieferung
# (Recherche 13.12.: „Anschaffung eines Feuerwehrfahrzeugs“ ohne „Vergabe“ im Betreff)
_KANDIDAT_EXTRA = re.compile(r"anschaffung|\bankauf\b|\bkauf\s+(?:eines|einer|von)\b|lieferung\s+(?:eines|einer|von)\b|\bauftrag\b", re.I)


def ist_kandidat(titel: str) -> bool:
    """Betreff nach Vergabe (``ratssysteme.KANDIDAT`` bzw. Anschaffung/Kauf/Auftrag) ohne Ausschluss (``KEIN_KANDIDAT``). Probelauf
    14.12.2026 (Kirchberg, Montabaur): Vorlagen, die nur im Text ein Vergabe-Wort haben, brachten 30 Treffer, fast alle frühere
    Beauftragungen aus dem Sachverhalt („wurde im August 2024 das Architekturbüro … mit einer Machbarkeitsstudie beauftragt“,
    dieselbe Mitteilung zur Wärmeplanung in neun Ortsgemeinden) – deshalb zählt nur der Betreff."""
    return (not rs.KEIN_KANDIDAT.search(titel) and not _KEIN_KANDIDAT_EXTRA.search(titel)
            and bool(rs.KANDIDAT.search(titel) or _KANDIDAT_EXTRA.search(titel)))


# Dresden 14.12.2026: „Verkauf des Flurstücks 317/2 … und Vergabe eines Erbbaurechts“ ist keine Auftragsvergabe
_KEIN_KANDIDAT_EXTRA = re.compile(r"flurstück|erbbaurecht|\bverkauf\s+(?:des|der|von)\b", re.I)


def text_im_objekt(p: dict) -> str:
    """Text des Vorlage-PDF im Objekt (more!rubin ``mainFile.text``), leer unter ``MIN_TEXT`` Zeichen."""
    f = p.get("mainFile")
    t = (f.get("text") or "") if isinstance(f, dict) else ""
    return t if len(t.strip()) >= MIN_TEXT else ""


def vorlage_datei(p: dict) -> str | None:
    """Adresse des Dokuments mit dem Beschluss(vorschlag): ``mainFile``, sonst aus ``auxiliaryFile`` „Beschluss…“/„Vorlage…“ (Dresden
    „Beschlussausfertigung_…“), sonst das erste PDF."""
    def url(f: dict) -> str | None:
        return f.get("accessUrl") or f.get("downloadUrl")

    haupt = p.get("mainFile")
    if isinstance(haupt, dict) and url(haupt):
        return url(haupt)
    neben = [f for f in (p.get("auxiliaryFile") or []) if isinstance(f, dict) and url(f)]
    for f in neben:
        if re.search(r"beschluss|vorlage", f.get("name") or "", re.I) and not re.search(r"anlage", f.get("name") or "", re.I):
            return url(f)
    pdf = [f for f in neben if "pdf" in (f.get("mimeType") or "").lower()]
    return url(pdf[0]) if pdf else None


def beschliessende_beratung(p: dict) -> str | None:
    """Sitzung, die über die Vorlage beschließt: Beratung mit Rolle „beschließend“ bzw. ``authoritative``, sonst die letzte."""
    beratungen = [c for c in (p.get("consultation") or []) if isinstance(c, dict) and c.get("meeting")]
    for c in beratungen:
        if c.get("authoritative") is True or re.match(r"beschlie", c.get("role") or "", re.I):
            return c["meeting"]
    return beratungen[-1]["meeting"] if beratungen else None


# --- Regeln ------------------------------------------------------------------------------------------------------------


# Befund 14.12.2026 (Großalmerode, Vorlage zur Totalunternehmerleistung mit Lücke „… an die Firma ____________ zu vergeben“): nach
# „Firma“ gilt auch ein klein geschriebener Name (``ratssysteme._name``), so wurde der Unterstrich zum Auftragnehmer. Ein Name braucht
# zwei Buchstaben
_BUCHSTABEN = re.compile(r"[^\W\d_]{2}")


# Befund 14.12.2026 (Dresden, Beschlussausfertigung mit Losliste „Die Leistung erhält die Firma Lose 1, 5 GLF Garten- und
# Landschaftsbau Dresden GmbH Ringstrasse 17 01468 Moritzburg Lose 2, 3 grünerleben … 01257 Dresden Los 4 Lucia …“): vor dem Namen
# stehen Losnummern bzw. PLZ und Ort des vorigen Bieters („Lose 1“, „5 GLF …“, „01257 Dresden Los 4 Lucia …“). In Sätzen mit „Los“
# fallen sie vorn weg; was danach kein Name ist, zählt nicht
_LOS_SATZ = re.compile(r"\bLos(?:e|g|l)?\b")
_LOS_VORN = re.compile(r"^(?:\d{5}\s+[A-ZÄÖÜ][\wäöüß\-]+\s+|[A-ZÄÖÜ][\wäöüß\-]+\s+(?:für\s+)?(?=Los(?:e|g|l)?\b)|(?:Lose?|Losg|Losl)\b[\s\d,/\-]*(?:und\s+\d+\s*)?|"
                       r"\d{1,3}\s+(?=\S))")
# Dresden (Beschlussausfertigungen, teils per Texterkennung): Anschrift hinter dem Namen („Elektro Schimmang Lindenstroße 18“,
# „Tino Kittner-Baumberger Robert-Matzke-Strasse 36“, „ELEKTRO DRESDEN-WEST Gewerbepork 4“), Anschrift als Name („Südstrasse 15B“),
# „Firmen“ vor einer Liste, Satzreste („Anteils der DVB AG“)
_ANSCHRIFT_HINTEN = re.compile(r"\s+[\wäöüßÄÖÜ.\-]*(?:stra(?:ß|ss|s)e|stroße|str\.|gewerbep[ao]rk|weg|platz|ring|allee)\s*\d+\s*[a-zA-Z]?(?:\s*-\s*\d+)?$", re.I)
_NUR_ANSCHRIFT = re.compile(r"^[\wäöüßÄÖÜ.\-]*(?:stra(?:ß|ss|s)e|stroße|str\.|weg|platz)\s*\d", re.I)
_KEIN_NAME = re.compile(r"^(?:Anteils?|Niederlassung|Zweigniederlassung)\b")


def _bereinigt(e: rs.Ergebnis) -> rs.Ergebnis | None:
    """Name ohne Losnummern davor (nur in Sätzen mit „Los“), ohne „Firmen“ davor und Anschrift dahinter; None, wenn kein Name bleibt."""
    name, vorher = e.auftragnehmer, None
    if _LOS_SATZ.search(e.satz):
        while name != vorher:
            vorher, name = name, _LOS_VORN.sub("", name, count=1).strip(" ,;")
    name = _ANSCHRIFT_HINTEN.sub("", re.sub(r"^Firmen\s+", "", name)).strip(" ,;")
    # Aufzählung bzw. Kopf davor (Schmitten „2. Die ATUS GmbH“, Mehlingen „Ortsgemeinderat Mehlingen15.09.2026 Beschlussvorschlag Die
    # Otto Reisig GmbH“)
    name = re.sub(r"^(?:\d{1,2}[.)]\s+|.*\bBeschlussvorschlag\b:?\s+)(?:(?:Die|Der|Das)\s+)?", "", name).strip(" ,;")
    if not re.match(r"[^\W_]", name) or not _BUCHSTABEN.search(name) or len(name) < 3 or _NUR_ANSCHRIFT.match(name) or _KEIN_NAME.match(name):
        return None
    return e if name == e.auftragnehmer else rs.Ergebnis(name, e.ort, e.betrag, e.satz)


def treffer(text: str, titel: str) -> list[rs.Ergebnis]:
    """Die Regeln aus ``ratssysteme`` ohne Sätze, deren einziges Vergabe-Wort ein Fachwort ist (``ratssysteme_allris.auftragnehmer``),
    ohne Lücken des Formulars als Namen und ohne Losnummern vor dem Namen."""
    if not text.strip():
        return []
    aus: list[rs.Ergebnis] = []
    for e in ra.auftragnehmer(text, titel):
        e = _bereinigt(e) if _BUCHSTABEN.search(e.auftragnehmer) else None
        if e is not None and e.auftragnehmer not in [x.auftragnehmer for x in aus]:
            aus.append(e)
    return aus


# Befund 14.12.2026 (more!rubin, VG Kirchberg): im Text des Objekts fehlt das Euro-Zeichen („zur Angebotssumme in Höhe von 136.040,80
# (brutto), zu vergeben“), ``ratssysteme.BETRAG`` verlangt es. Nur nach „Angebots-/Auftragssumme“ bzw. „-preis“ und nur mit Cent
_BETRAG_OHNE_EURO = re.compile(r"(?:Angebots|Auftrags|Brutto(?:angebots)?|Gesamt)(?:summe|preis)\s+(?:in\s+Höhe\s+)?von\s+(?:insgesamt\s+)?"
                               r"(?P<b>\d{1,3}(?:\.\d{3})*,\d{2})(?![\d,])", re.I)


# Befund 14.12.2026 (Probelauf Kirchberg/Montabaur): als Ort kamen „Inh“ („MPB Bau, Inh. …“), „In“ und „Heidelberg im Rechtssinne“
# („… der beauftragten Weber Ingenieure GmbH aus Heidelberg im Rechtssinne“) – Rest des Satzes, kein Ort
_KEIN_ORT = re.compile(r"^(?:Inh|In|Inhaber|Niederlassung|NL)$")


def ort(e: rs.Ergebnis) -> str | None:
    if not e.ort or _KEIN_ORT.match(e.ort):
        return None
    return re.sub(r"\s+im\s+Rechtssinne$", "", e.ort)


def betrag(e: rs.Ergebnis) -> float | None:
    """Betrag des Treffers (``ratssysteme.BETRAG``), sonst die Angebots-/Auftragssumme ohne Euro-Zeichen im selben Satz."""
    if e.betrag is not None:
        return e.betrag
    m = _BETRAG_OHNE_EURO.search(e.satz)
    return float(m.group("b").replace(".", "").replace(",", ".")) if m else None


# --- Rohdatei ----------------------------------------------------------------------------------------------------------


def buendel(meta: dict, pdf: bytes | None) -> bytes:
    puffer = io.BytesIO()
    with zipfile.ZipFile(puffer, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("eintrag.json", json.dumps(meta, ensure_ascii=False, sort_keys=True, indent=1))
        if pdf is not None:
            z.writestr("vorlage.pdf", pdf)
    return puffer.getvalue()


def entbuendeln(roh: bytes) -> tuple[dict, bytes | None]:
    with zipfile.ZipFile(io.BytesIO(roh)) as z:
        return json.loads(z.read("eintrag.json")), (z.read("vorlage.pdf") if "vorlage.pdf" in z.namelist() else None)


def text_des_eintrags(p: dict, pdf: bytes | None) -> str:
    """Text im Objekt (more!rubin), sonst der Text des PDF (höchstens 8 Seiten)."""
    return text_im_objekt(p) or (rs.pdf_text(pdf) if pdf else "")


def _koerperschaft(meta: dict, stelle: Stelle) -> str:
    body = h.norm(meta.get("body") or "")
    return stelle.name if not body or re.match(r"(?i)instance\b|mandant\b", body) else body


# --- Parser ------------------------------------------------------------------------------------------------------------


def bekanntmachung_aus_datei(rohdaten: bytes, abgerufen_am: datetime, veroeffentlicht_am: datetime | None = None, **_) -> Bekanntmachung:
    meta, pdf = entbuendeln(rohdaten)
    stelle = NACH_SCHLUESSEL.get(meta.get("stelle") or "")
    if stelle is None:
        raise ValueError(f"{KENNUNG}: {meta.get('stelle')} ist keine angebundene Stelle")
    p = meta["paper"]
    titel = titel_der_vorlage(p)
    text = text_des_eintrags(p, pdf)
    alle = treffer(text, titel)
    if not alle:
        raise ValueError(f"{KENNUNG}: {meta['quell_id']} ohne Auftragnehmer im Beschluss(vorschlag)")
    e = alle[0]
    kopf = [f"Beauftragtes Unternehmen: {x.auftragnehmer}" + (f", {o}" if (o := ort(x)) else "") for x in alle]
    kopf += [f"Beschluss: {s}" for s in dict.fromkeys(x.satz for x in alle)]
    sitzung = meta.get("sitzung") or {}
    if (beginn := papier_datum({"date": sitzung.get("start")})) is not None:
        kopf.append(f"Sitzung: {h.norm(sitzung.get('name') or '') or 'Sitzung'} am {beginn.strftime('%d.%m.%Y')}")
    vom = papier_datum(p)
    kopf.append(" ".join(x for x in (h.norm(p.get("paperType") or "") or "Vorlage", h.norm(p.get("reference") or ""),
                                       f"vom {vom.strftime('%d.%m.%Y')}" if vom else "") if x))
    if meta.get("body") and _koerperschaft(meta, stelle) != stelle.name:
        kopf.append(f"Ratsinformationssystem: {stelle.name}")
    volltext = "\n".join(kopf) + ("\n\n" + text.strip() if text.strip() else "")
    ordnung = h.vergabeordnung(rs.fliesstext(text)[:3000])
    haupt = p.get("mainFile") if isinstance(p.get("mainFile"), dict) else {}
    return h.bekanntmachung(
        rohdaten,
        quelle=KENNUNG,
        quell_id=meta["quell_id"],
        quell_url=p.get("web") or meta.get("datei_url") or haupt.get("accessUrl") or p["id"],
        abgerufen_am=abgerufen_am,
        bekanntmachungsart=_V,
        titel=titel,
        auftraggeber_name=_koerperschaft(meta, stelle),
        referenznummer=h.norm(p.get("reference") or "") or None,
        vergabeordnung=ordnung,
        auftragsart=wb._auftragsart(ordnung, titel, e.satz),
        auftragswert=betrag(e) if len(alle) == 1 else None,  # mehrere Aufträge: kein gemeinsamer Wert
        veroeffentlicht_am=None,  # Vorlagen- und Sitzungstag sind keine Veröffentlichung (Volltext)
        volltext=volltext,
        volltext_quelle="pdf",  # Text des Vorlage-PDF (vom System im Objekt geliefert oder selbst gelesen)
        bundesland=stelle.land,
        land="DE",
    )


# --- Adapter -----------------------------------------------------------------------------------------------------------


class OparlAdapter(h.ListenAdapter):
    """System → Bodies (Abschnitt je Vorlagenliste) → Vorlagen ab 2026 (Auftrag je Vorlage) → Vergabe mit Auftragnehmer."""

    kennung = KENNUNG
    datei_endung = "zip"
    liste_sortiert = False  # das Ende der Liste bestimmt ``seiten`` selbst (rückwärts gelesene Listen, unreife Vorlagen)
    abschnitte_einzeln = True
    leer_ist_fertig = True  # eine Vorlage ohne Vergabe ist gelesen und erledigt

    def __init__(self, *a, **k) -> None:
        super().__init__(*a, **k)
        self._gruppe_zuletzt: dict[str, float] = {}
        self._bodies: dict[str, tuple[Stelle, str]] = {}  # Vorlagenliste → (Stelle, Name des Body)
        self._papiere: dict[str, dict] = {}  # Quell-ID → Objekt aus der Liste (für fetch, ohne zweite Anfrage)
        self._bekannt: set[str] = set()  # erledigte Vorlagen und Listen-Marken
        self._mit_fehler: set[str] = set()
        self._status = None

    # Abruf ------------------------------------------------------------------------------------------------------------

    def _get(self, url: str):
        """Abruf über den Abrufer (Abstand je Host); zusätzlich Abstand über alle Hosts derselben Gruppe (gemeinsamer Server)."""
        try:
            stelle = stelle_der_quell_id(url)
        except KeyError:
            stelle = None
        if stelle is not None and stelle.gruppe:
            uhr = getattr(self.abrufer, "uhr", time.monotonic)
            rest = self.abrufer.mindestabstand - (uhr() - self._gruppe_zuletzt.get(stelle.gruppe, -1e9))
            if rest > 0:
                getattr(self.abrufer, "schlafen", time.sleep)(rest)
            self._gruppe_zuletzt[stelle.gruppe] = uhr()
        return self.abrufer.get(url)

    def _json(self, url: str, was: str) -> dict:
        antwort = self._get(url)
        h.antwort_pruefen(antwort, was)
        try:
            daten = antwort.json()
        except ValueError as fehler:
            raise RuntimeError(f"{was}: kein JSON ({str(fehler)[:80]}) für {url}") from fehler
        if not isinstance(daten, dict):
            raise RuntimeError(f"{was}: unerwartete Antwort für {url}")
        return daten

    def bodies(self, stelle: Stelle) -> list[tuple[str, str]]:
        """(Name, Vorlagenliste) je Body des Systems mit Vorlagen."""
        system = self._json(stelle.system, f"System {stelle.schluessel}")
        url, aus, n = system.get("body"), [], 0
        while url and n < BODY_SEITEN:
            seite = self._json(url, f"Bodies {stelle.schluessel}")
            n += 1
            for b in seite.get("data") or []:
                if isinstance(b, dict) and not b.get("deleted") and b.get("paper"):
                    aus.append((h.norm(b.get("name") or "") or stelle.name, b["paper"]))
            url = (seite.get("links") or {}).get("next")
        return aus

    # Liste ------------------------------------------------------------------------------------------------------------

    def abschnitte(self) -> Iterable[str | None]:
        for stelle in STELLEN:
            try:
                liste = self.bodies(stelle)
            except Exception as fehler:  # ein System ohne Antwort hält die übrigen nicht auf (``abschnitte_einzeln``)
                self.abschnitt_fehler.append(f"{stelle.system}: {type(fehler).__name__}: {str(fehler)[:300]}")
                continue
            for name, url in liste:
                if url not in self._bodies:
                    self._bodies[url] = (stelle, name)
                    yield url

    def seiten(self, abschnitt: str | None, modus: Modus, seit: date | None) -> Iterator[list[h.Eintrag]]:
        stelle, body = self._bodies[abschnitt]
        erste = self._json(abschnitt, f"Vorlagen {abschnitt}")
        rueckwaerts = aelteste_zuerst(erste)
        url = (erste.get("links") or {}).get("last") if rueckwaerts else None
        seite: dict | None = None if rueckwaerts else erste
        heute = h.heute_berlin()
        # Die Liste ist bis 2026 zurück gelesen (Fortschritt ``<Liste>#ab-2026``): erst dann endet ein inkrementeller Lauf an einer
        # Seite mit lauter gelesenen Vorlagen. Sonst (Erstlauf am Zeitbudget abgebrochen) blieben ältere Seiten für immer ungelesen
        marke = abschnitt + MARKE
        bis_2026_gelesen = marke in self._bekannt
        ohne_2026 = 0  # Seiten nacheinander ohne Vorlage von 2026
        for _ in range(SEITEN_JE_BODY):
            if seite is None:
                seite = erste if url == (erste.get("links") or {}).get("self") else self._json(url, f"Vorlagen {url}")
            eintraege, alt, alle_bekannt = self._auswerten(stelle, body, seite, heute)
            ohne_2026 = ohne_2026 + 1 if alt else 0
            yield eintraege  # danach sind die Aufträge der Seite abgearbeitet (der Lauf holt die nächste Seite erst nach ihnen)
            links = seite.get("links") or {}
            url = (links.get("prev") or _seite_davor(links.get("self"))) if rueckwaerts else links.get("next")
            if ohne_2026 >= SEITEN_OHNE_2026 or not url:
                if self._status is not None and not bis_2026_gelesen:
                    self._status.fortschritt_setzen(self.kennung, marke, "fertig", 0)
                return
            if modus == "incremental" and bis_2026_gelesen and alle_bekannt:
                return
            seite = None

    def _auswerten(self, stelle: Stelle, body: str, seite: dict, heute: date) -> tuple[list[h.Eintrag], bool, bool]:
        """Einträge der reifen Vorlagen ab 2026; ob die Seite nur Vorlagen vor 2026 hat; ob alle reifen Vorlagen der Seite (mindestens
        eine) schon gelesen sind (auch mit Fehler: die kommen als Auftrag wieder, halten das Blättern aber nicht auf)."""
        aus: list[h.Eintrag] = []
        alt = neu = 0
        reif = bekannt = 0
        for p in papiere(seite):
            tag = papier_datum(p)
            if tag is None:
                continue
            if tag < START:
                alt += 1
                continue
            neu += 1
            if tag > heute - REIF_NACH:
                continue  # noch nicht reif: in einer späteren Nacht
            reif += 1
            qid = quell_id(p["id"])
            if qid in self._bekannt or qid in self._mit_fehler:
                bekannt += 1
            if qid in self._bekannt:
                continue
            kandidat = ist_kandidat(titel_der_vorlage(p))
            if kandidat:
                self._papiere[qid] = p
            aus.append(h.Eintrag(schluessel=qid, quell_id=qid,
                                 daten={"stelle": stelle.schluessel, "body": body, "url": p["id"], "tag": tag.isoformat(), "kandidat": kandidat,
                                        "quell_id_aus_detail": True}))
        return aus, neu == 0 and (alt > 0 or not papiere(seite)), reif > 0 and bekannt == reif

    def list(self, status, modus, seit=None) -> Iterator[Auftrag]:
        self._status = status
        self._bekannt = set(status.fertige_schluessel(self.kennung)) | set(status.quell_ids((self.kennung,)))
        self._mit_fehler = set(status.schluessel_mit_status(self.kennung, "fehler"))
        yield from super().list(status, modus, seit)

    # Abruf je Vorlage -------------------------------------------------------------------------------------------------

    def fetch(self, auftrag: Auftrag) -> list[Rohdatei]:
        d = auftrag.daten
        qid = auftrag.schluessel
        if not d.get("kandidat"):
            return []  # Betreff und Text ohne Vergabe: gelesen, erledigt
        stelle = NACH_SCHLUESSEL[d["stelle"]]
        p = self._papiere.pop(qid, None) or self._json(d["url"], f"Vorlage {qid}")
        roh = self._rohdatei(stelle, d.get("body"), p)
        return [roh] if roh is not None else []

    def _rohdatei(self, stelle: Stelle, body: str | None, p: dict) -> Rohdatei | None:
        """Text bzw. PDF der Vorlage, Regeln, beschließende Sitzung; None ohne Auftragnehmer."""
        qid, titel = quell_id(p["id"]), titel_der_vorlage(p)
        text, pdf, datei = (text_im_objekt(p) if stelle.text_im_objekt else ""), None, None
        if not text:
            datei = vorlage_datei(p)
            if not datei:
                return None
            a = self._get(datei)
            h.antwort_pruefen(a, f"Dokument {qid}")
            if a.content[:5] != b"%PDF-":
                return None
            pdf = a.content
            text = rs.pdf_text(pdf)
        if not treffer(text, titel):
            return None  # kein Auftragnehmer im Beschluss(vorschlag): keine Bekanntmachung
        sitzung = None
        if (m := beschliessende_beratung(p)) is not None:
            try:
                s = self._json(m, f"Sitzung {qid}")
                sitzung = {"url": m, "name": s.get("name"), "start": s.get("start")}
            except BotSperre:
                raise
            except Exception:  # noqa: BLE001 - ohne Sitzung fehlt nur die Volltextzeile
                sitzung = None
        meta = {"quell_id": qid, "stelle": stelle.schluessel, "body": body, "paper": p, "sitzung": sitzung, "datei_url": datei}
        tag = papier_datum(p) or h.heute_berlin()
        return Rohdatei(quell_id=qid, version=1, inhalt=buendel(meta, pdf), dateiname=self.dateiname(qid), quell_url=p.get("web") or p["id"], tag=tag)

    def detail(self, eintrag: h.Eintrag) -> tuple[bytes, str, str]:  # pragma: no cover - fetch ist überschrieben
        raise NotImplementedError

    def einzel_url(self, qid: str, version: int | None = None) -> str:
        stelle = stelle_der_quell_id(qid)
        return f"{urlsplit(stelle.system).scheme}://{ohne_schema(qid)}"

    def einzel_laden(self, qid: str, version: int | None = None) -> tuple[bytes, str]:
        """Golden-Prüfung: das einzelne ``Paper`` (eine Anfrage), Dokument und Sitzung wie im Lauf; Auftraggeber = Name der Stelle
        (OParl 1.0 nennt den Body am einzelnen Objekt nicht)."""
        stelle = stelle_der_quell_id(qid)
        url = self.einzel_url(qid, version)
        p = self._json(url, f"Vorlage {qid}")
        roh = self._rohdatei(stelle, None, p)
        if roh is None:
            raise RuntimeError(f"{qid}: keine Vergabe mit Auftragnehmer")
        return roh.inhalt, roh.quell_url

    def gesamtzahl(self) -> tuple[int, str, int]:
        return 0, f"Ratssysteme (OParl), {len(STELLEN)} Systeme: keine Gesamtzahl (Vergaben nur über die Vorlagen)", 0

    @classmethod
    def parse(cls, rohdaten: bytes, abgerufen_am: datetime, quell_url: str, **kwargs) -> Bekanntmachung:
        return bekanntmachung_aus_datei(rohdaten, abgerufen_am, kwargs.get("veroeffentlicht_am"))
