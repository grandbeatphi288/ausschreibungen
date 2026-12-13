"""Text-Aufbereitung aus HTML und PDF (GOAL.md Abschnitt 7, Phase 6).

``text_aus_html`` macht aus einer Bekanntmachungsseite lesbaren Text ohne Navigation,
Formularreste und Layoutartefakte; ``text_aus_pdf`` ist der Sonderfall für Plattformen mit
Zugangsart ``pdf`` (Seitenzahlen, Briefköpfe und Fußzeilen werden entfernt). Seit 27.11.2026 liest
``pdf_inhalt`` PDFs über ``pdf_struktur`` (PyMuPDF) und liefert neben dem Suchtext eine HTML-Anzeigefassung
mit Kästchen, Formularwerten und Tabellen; pypdf bleibt Rückfall.
``aufbereiten(rohdaten, zugangsart)`` wählt den Pfad nach der Zugangsart der Plattform; andere
Zugangsarten (API, RSS) liefern bereits strukturierte Felder und brauchen keine Aufbereitung.

Die Rohdatei bleibt unverändert im Archiv (Invariante 6); der Originaltext ist damit immer
abrufbar. Die Adapter der HTML-Plattformen füllen das Feld ``volltext`` mit dem Ergebnis dieser
Funktionen (``html_hilfen.volltext``, Entscheidung 10.11.2026); ``kurzbeschreibung`` und
``langbeschreibung`` bleiben die Beschreibungsfelder der Quelle.

Regeln für HTML (jede Regel ist mit den Fixtures unter ``tests/fixtures/html/`` belegt):

1. Nicht-Inhalt fällt weg: script, style, head, nav/header/footer/aside, Formular-Steuerelemente
   (input, select, textarea, button), versteckte Elemente (``hidden``, ``aria-hidden``,
   ``display:none``) und Blöcke, deren class/id nach Navigation, Menü, Brotkrumen, Cookie-Hinweis,
   Seitenleiste, Druck-/Teilen-Leiste aussieht.
2. Gibt es ``main``, ``role=main`` oder einen Block mit id/class ``content``/``main``, zählt nur
   dieser Bereich.
3. Checkbox/Radiobutton: das Label eines **nicht** gesetzten Kästchens fällt weg, das eines
   gesetzten bleibt; Unicode-Kästchen (☐ ☑ ☒ ○ ●) und Text-Kästchen (``[ ]``, ``[x]``, ``( )``,
   ``(x)``) werden nach derselben Logik behandelt.
4. Tabellenzeilen mit zwei Zellen werden zu „Label: Wert“, sonst mit „ | “ verbunden;
   Definitionslisten (dt/dd) ebenso. Listenpunkte, Tabellenzeilen und Spans mit Klassen wie
   ``label``/``wert`` stehen je in einer Zeile; Absätze, Überschriften, Tabellen und Listen sind
   durch eine Leerzeile getrennt.
5. Doppelte Labels (gleiche Zeile zweimal hintereinander, „Label: Label: Wert“, Label-Zeile
   gefolgt von „Label: Wert“) werden zusammengefasst.
6. Zeilen ab zehn Zeichen, die dreimal oder öfter vorkommen (wiederkehrende Kopf-/Fußzeilen
   einer Druckansicht), bleiben nur beim ersten Auftreten; Seitenzahlen („Seite 2 von 3“) fallen weg.
7. Leerzeichen und Leerzeilen werden normalisiert; Absätze bleiben durch eine Leerzeile getrennt.
"""

from __future__ import annotations

import re
from collections import Counter

from lxml import etree, html

ENTFERNEN = frozenset({
    "script", "style", "noscript", "template", "svg", "canvas", "iframe", "object", "embed", "head",
    "nav", "header", "footer", "aside", "input", "select", "textarea", "button", "datalist", "meta", "link", "title",
})
# Absatzblöcke trennen mit Leerzeile, Zeilenelemente (Listenpunkte, Tabellenzeilen, Label/Wert-Spans) nur mit Zeilenumbruch.
ABSAETZE = frozenset({
    "p", "div", "ul", "ol", "dl", "table", "thead", "tbody", "tfoot", "h1", "h2", "h3", "h4", "h5", "h6",
    "section", "article", "main", "body", "blockquote", "pre", "hr", "fieldset", "legend", "address", "figure",
    "figcaption", "caption", "summary", "details", "form",
})
ZEILEN = frozenset({"li", "dt", "dd", "label", "option"})
FELD_MUSTER = re.compile(r"(^|[\s_-])(label|labels|wert|value|feld|field|key|val|caption|bezeichner)([\s_-]|$)", re.IGNORECASE)
NAVIGATION_MUSTER = re.compile(
    r"(^|[\s_-])(nav|navi|navigation|menu|menue|breadcrumb|brotkrumen|footer|header|cookie|consent|skip|sidebar|toolbar|"
    r"banner|login|share|social|print-?bar|actions?|buttons?|pagination|topbar|logo|suchfeld|searchbox)([\s_-]|$)",
    re.IGNORECASE,
)
HAUPTBEREICH_MUSTER = re.compile(r"(^|[\s_-])(content|main|inhalt|bekanntmachung|detail)([\s_-]|$)", re.IGNORECASE)
KAESTCHEN_GESETZT = re.compile(r"^(?:[☑☒●◉✓✔✗✘]|\[[xX✓✔]\]|\([xX✓✔]\))\s*")
KAESTCHEN_LEER = re.compile(r"^(?:[☐○◯◻□⬜]|\[\s?\]|\(\s?\))\s*")
KAESTCHEN_IRGENDWO = re.compile(r"(?:[☐☑☒○●◉◯◻□⬜✓✔✗✘]|\[\s?[xX✓✔]?\s?\]|\(\s?[xX✓✔]?\s?\))")
AUFZAEHLUNG = re.compile(r"^[•·▪■◦‣–-]\s+")
NUR_ZEICHEN = re.compile(r"^[\W_]+$")
SEITENZAHL = re.compile(r"^(?:(?:seite|page|blatt)\s*\d+(?:\s*(?:von|of|/)\s*\d+)?|-?\s*\d{1,3}\s*-?|\d{1,3}\s*/\s*\d{1,3})$", re.IGNORECASE)
DOPPELLABEL = re.compile(r"^(.{2,80}?)\s*:\s*\1\s*:?\s+", re.IGNORECASE)  # „Label: Label: Wert“ / „Label: Label Wert“
LEERRAUM = re.compile(r"[ \t\r\f\v   ]+")
WIEDERHOLUNG_MINDESTLAENGE = 10
WIEDERHOLUNG_AB = 3
# Weiche Trennstriche (U+00AD) und Zeichen ohne Breite: seit 11.12.2026 in ``model/schema.py`` (für alle Quellen; eForms- und
# PDF-Texte, die U+00AD als Bindestrich verwenden, behalten „-“, siehe ``schema.WEICH_ALS_BINDESTRICH``)
from ausschreibungen.model.schema import UNSICHTBAR, WEICH_UMBRUCH, ohne_unsichtbare, trennstriche_aufgeloest, weich_als_bindestrich  # noqa: E402,F401

# Silbentrennung am Zeilenende eines PDFs („Ausschrei-\nbung“) – nicht vor „und/oder/bzw./sowie“: dort ist es ein Ergänzungsstrich
# („Hoch-\nund Tiefbau“, „Bau-\nund Liegenschaftsbetrieb“), der stehen bleibt (Befund 11.12.2026)
ERGAENZUNG_FOLGT = re.compile(r"(?:und|oder|bzw|sowie|bis|u)\b")


def aufbereiten(rohdaten: bytes, zugangsart: str) -> str:
    """Text nach Zugangsart der Plattform; nur ``html`` und ``pdf`` werden aufbereitet."""
    if zugangsart == "html" or zugangsart == "js":
        return text_aus_html(rohdaten)
    if zugangsart == "pdf":
        return text_aus_pdf(rohdaten)
    raise ValueError(f"Keine Text-Aufbereitung für Zugangsart {zugangsart!r} (nur html, js, pdf)")


# --- HTML --------------------------------------------------------------------------------------


def text_aus_html(rohdaten: bytes | str, hauptbereich: bool = True) -> str:
    """Lesbarer Text; ``hauptbereich=False`` nimmt den ganzen Körper (für einen Ausschnitt, den der
    Aufrufer schon auf den Bekanntmachungsbereich begrenzt hat, Regel 2 entfällt)."""
    try:
        baum = html.document_fromstring(rohdaten)
    except (etree.ParserError, ValueError):
        return ""
    if hauptbereich:
        wurzel = _hauptbereich(baum)
    else:
        koerper = baum.xpath("//body")
        wurzel = koerper[0] if koerper else baum
    teile: list[str] = []
    _sammeln(wurzel, teile)
    return _zeilen_bereinigen(re.sub(r"\n{3,}", "\n\n", "".join(teile)).split("\n"))


def _hauptbereich(baum: html.HtmlElement) -> html.HtmlElement:
    for xpath in ("//main", "//*[@role='main']", "//article"):
        treffer = baum.xpath(xpath)
        if treffer:
            return treffer[0]
    kandidaten = [e for e in baum.iter() if isinstance(e.tag, str) and e.tag in ("div", "section") and HAUPTBEREICH_MUSTER.search(_klassen(e))]
    if kandidaten:
        # den äußersten Treffer nehmen (nicht ein Detail innerhalb eines Detail-Blocks)
        return kandidaten[0]
    koerper = baum.xpath("//body")
    return koerper[0] if koerper else baum


def _klassen(element: html.HtmlElement) -> str:
    return f"{element.get('id', '')} {element.get('class', '')}"


def _versteckt(element: html.HtmlElement) -> bool:
    if element.get("hidden") is not None or element.get("aria-hidden") == "true":
        return True
    stil = (element.get("style") or "").replace(" ", "").lower()
    return "display:none" in stil or "visibility:hidden" in stil


def _ueberspringen(element: html.HtmlElement) -> bool:
    if not isinstance(element.tag, str):  # Kommentare, Verarbeitungsanweisungen
        return True
    if element.tag in ENTFERNEN or _versteckt(element):
        return True
    rolle = element.get("role") or ""
    if rolle in ("navigation", "banner", "contentinfo", "complementary", "search", "menu", "menubar", "toolbar", "dialog"):
        return True
    return bool(NAVIGATION_MUSTER.search(_klassen(element)))


def _kaestchen(element: html.HtmlElement) -> bool | None:
    """True = gesetztes, False = leeres Kästchen, None = kein Kästchen."""
    if element.tag == "input" and (element.get("type") or "").lower() in ("checkbox", "radio"):
        return element.get("checked") is not None
    return None


def _text_von(element: html.HtmlElement) -> str:
    teile: list[str] = []
    _sammeln(element, teile)
    return LEERRAUM.sub(" ", " ".join("".join(teile).split("\n"))).strip()


def _sammeln(element: html.HtmlElement, teile: list[str]) -> None:
    if _ueberspringen(element):
        return
    tag = element.tag
    if tag == "br":
        teile.append("\n")
        return
    if tag == "tr":
        zellen = [_text_von(z) for z in element if isinstance(z.tag, str) and z.tag in ("td", "th")]
        zellen = [z for z in zellen if z]
        if zellen:
            teile.append("\n" + _zelle_verbinden(zellen))
        return
    if tag == "dl":
        teile.append("\n\n")
        _definitionsliste(element, teile)
        teile.append("\n\n")
        return
    block = tag in ABSAETZE
    if block:
        teile.append("\n\n")
    elif tag in ZEILEN or FELD_MUSTER.search(_klassen(element)):
        teile.append("\n")
    if element.text:
        teile.append(_text_oder_leerzeichen(element.text))
    label_ueberspringen = False
    for kind in element:
        kaestchen = _kaestchen(kind) if isinstance(kind.tag, str) else None
        if kaestchen is not None:
            # Label eines leeren Kästchens fällt weg: als Tail oder als folgendes label-Element.
            if kaestchen:
                if kind.tail:
                    teile.append(_text_oder_leerzeichen(kind.tail))
            else:
                label_ueberspringen = not (kind.tail or "").strip()
            continue
        if label_ueberspringen and isinstance(kind.tag, str) and kind.tag in ("label", "span"):
            label_ueberspringen = False
            if kind.tail:
                teile.append(_text_oder_leerzeichen(kind.tail))
            continue
        label_ueberspringen = False
        _sammeln(kind, teile)
        if kind.tail:
            teile.append(_text_oder_leerzeichen(kind.tail))
    if block:
        teile.append("\n\n")


def _text_oder_leerzeichen(text: str) -> str:
    """Einrückungs-Whitespace zwischen Elementen wird zu einem Leerzeichen, sonst entstünden
    aus Quelltext-Zeilenumbrüchen zwischen Tabellenzeilen oder Listenpunkten Leerzeilen."""
    return text if text.strip() else " "


def _zelle_verbinden(zellen: list[str]) -> str:
    if len(zellen) == 2 and len(zellen[0]) <= 60:
        return f"{zellen[0].rstrip(': ')}: {zellen[1]}"
    return " | ".join(zellen)


def _definitionsliste(element: html.HtmlElement, teile: list[str]) -> None:
    begriff: str | None = None
    for kind in element:
        if not isinstance(kind.tag, str):
            continue
        if kind.tag == "dt":
            begriff = _text_von(kind)
        elif kind.tag == "dd":
            wert = _text_von(kind)
            if wert:
                teile.append("\n" + (f"{begriff.rstrip(': ')}: {wert}" if begriff else wert))
            begriff = None
        elif kind.tag == "div":  # dt/dd in Gruppen-div
            _definitionsliste(kind, teile)


def _zeilen_bereinigen(zeilen: list[str]) -> str:
    """Artefakte entfernen, Doppelungen zusammenfassen, Wiederholungen tilgen, Absätze normalisieren."""
    roh: list[str] = []
    for zeile in zeilen:
        z = LEERRAUM.sub(" ", UNSICHTBAR.sub("", zeile)).strip()
        if not z:
            roh.append("")
            continue
        if KAESTCHEN_LEER.match(z):
            # „☐ Ja“ als eigene Zeile: Option nicht gewählt → weg; „☐ Ja ☒ Nein“: nur Gewähltes bleibt
            z = _kaestchen_text(z)
        elif KAESTCHEN_GESETZT.match(z) or KAESTCHEN_IRGENDWO.search(z):
            z = _kaestchen_text(z)
        z = AUFZAEHLUNG.sub("", z).strip()
        if not z or NUR_ZEICHEN.match(z) or SEITENZAHL.match(z):
            continue
        z = DOPPELLABEL.sub(r"\1: ", z)
        roh.append(z)

    # doppelte Labels zusammenfassen (Vergleich mit der letzten Textzeile, Leerzeilen dazwischen zählen nicht)
    ohne_doppel: list[str] = []
    letzte_idx: int | None = None
    for z in roh:
        if not z:
            ohne_doppel.append(z)
            continue
        vorherige = ohne_doppel[letzte_idx] if letzte_idx is not None else None
        if vorherige is not None and vorherige == z:
            continue
        if vorherige is not None and _ist_label_von(vorherige, z):
            ohne_doppel[letzte_idx] = z
            continue
        ohne_doppel.append(z)
        letzte_idx = len(ohne_doppel) - 1

    # wiederkehrende Kopf-/Fußzeilen: nur das erste Auftreten
    haeufigkeit = Counter(z for z in ohne_doppel if len(z) >= WIEDERHOLUNG_MINDESTLAENGE and not z.endswith(":"))
    gesehen: set[str] = set()
    ergebnis: list[str] = []
    for z in ohne_doppel:
        if z and haeufigkeit.get(z, 0) >= WIEDERHOLUNG_AB:
            if z in gesehen:
                continue
            gesehen.add(z)
        ergebnis.append(z)

    # Leerzeilen: höchstens eine in Folge, keine am Rand
    text_zeilen: list[str] = []
    for z in ergebnis:
        if not z and (not text_zeilen or not text_zeilen[-1]):
            continue
        text_zeilen.append(z)
    while text_zeilen and not text_zeilen[-1]:
        text_zeilen.pop()
    return "\n".join(text_zeilen)


def _kaestchen_text(zeile: str) -> str:
    """Zerlegt „☐ Ja ☒ Nein“ in Optionen und behält nur gesetzte; ohne Kästchen bleibt die Zeile."""
    stuecke = KAESTCHEN_IRGENDWO.split(zeile)
    marken = KAESTCHEN_IRGENDWO.findall(zeile)
    if not marken:
        return zeile
    behalten = [stuecke[0].strip()] if stuecke[0].strip() else []
    for marke, text in zip(marken, stuecke[1:]):
        if KAESTCHEN_GESETZT.match(marke) and text.strip():
            behalten.append(text.strip())
    return " ".join(behalten)


def _ist_label_von(label: str, zeile: str) -> bool:
    """„Label“ gefolgt von „Label: Wert“ (nur mit Doppelpunkt; „Nebenangebote“ vor „Nebenangebote
    sind nicht zugelassen.“ ist Fachtext und bleibt)."""
    kern = label.rstrip(": ").lower()
    if not kern or len(kern) > 80 or ":" in kern:
        return False
    return zeile.lower().startswith(kern + ":")


# --- PDF ---------------------------------------------------------------------------------------

KOPF_FUSS_ZEILEN = 3
SILBENTRENNUNG = re.compile(r"(\w)-$")


def text_aus_pdf(rohdaten: bytes) -> str:
    """Text einer PDF-Bekanntmachung ohne Seitenzahlen, Briefköpfe und Fußzeilen (Zugangsart pdf).

    Seit 27.11.2026 über ``pdf_struktur`` (PyMuPDF: angekreuzte Kästchen, Formularwerte, Tabellen); kann
    PyMuPDF das PDF nicht lesen, bleibt der bisherige Weg über pypdf."""
    return pdf_inhalt(rohdaten)[0]


def pdf_inhalt(rohdaten: bytes) -> tuple[str, str | None]:
    """(Suchtext, HTML für die Anzeige) einer PDF-Bekanntmachung; HTML ist None beim Rückfall auf pypdf. Ein PDF, das
    nur auf eine andere Seite verweist (bayvebe: „Bitte folgen Sie folgendem Link: https://plattform.aumass.de/…“),
    ist kein Volltext: dann ("", None)."""
    text, html = _pdf_inhalt(rohdaten)
    # eForms-PDFs (meinauftrag-rib, vergabeplattform-berlin) schreiben Bindestriche als U+00AD (11.12.2026): dann „-“
    bindestrich = weich_als_bindestrich(text)
    text = trennstriche_aufgeloest(text, bindestrich)
    html = trennstriche_aufgeloest(html, bindestrich) if html else html
    if NUR_VERWEIS.fullmatch(text.strip()):
        return "", None
    return text, html


# Datenprüfung 26.11.2026, Schritt 3: 700 bayvebe-PDFs bestehen nur aus diesem Verweis (aumass ist pausiert/gesperrt)
NUR_VERWEIS = re.compile(r"Bitte folgen Sie (?:dem )?folgendem Link:?\s*\S+", re.I)


def _pdf_inhalt(rohdaten: bytes) -> tuple[str, str | None]:
    try:
        from ausschreibungen.importer.pdf_struktur import pdf_auswerten

        inhalt = _erkannt(rohdaten) or pdf_auswerten(rohdaten)
        # NUL kann über Tabellenzellen und Formularwerte kommen; PostgreSQL lehnt es in Textspalten ab
        text = inhalt.text.replace("\x00", "")
        if text.strip():
            return text, inhalt.html.replace("\x00", "") if inhalt.html else inhalt.html
    except Exception:  # noqa: BLE001 - defektes oder ungewöhnliches PDF: Rückfall auf pypdf
        pass
    return _text_aus_pdf_pypdf(rohdaten), None


def _erkannt(rohdaten: bytes):
    """Texterkennung, wo der Text des PDFs nicht lesbar ist (01.12.2026); scheitert sie, gilt der Text des PDFs."""
    from ausschreibungen.importer import texterkennung

    try:
        return texterkennung.lesen(rohdaten)
    except Exception:  # noqa: BLE001
        return None


def _text_aus_pdf_pypdf(rohdaten: bytes) -> str:
    import io

    from pypdf import PdfReader

    leser = PdfReader(io.BytesIO(rohdaten))
    seiten = [(seite.extract_text() or "") for seite in leser.pages]
    return seiten_bereinigen(seiten)


def seiten_bereinigen(seiten: list[str]) -> str:
    """Entfernt Seitenzahlen sowie Zeilen, die am Kopf oder Fuß von mindestens der Hälfte der
    Seiten (und mindestens zwei) wiederkehren; verbindet Silbentrennungen am Zeilenende."""
    zeilen_je_seite: list[list[str]] = []
    for seite in seiten:
        # pypdf gibt Glyphen ohne Unicode-Zuordnung (meist Aufzählungspunkte) als NUL aus;
        # PostgreSQL lehnt NUL in Textfeldern ab (Import #447, 14.11.2026)
        seite = seite.replace("\x00", "")
        zeilen = [LEERRAUM.sub(" ", z).strip() for z in seite.split("\n")]
        zeilen_je_seite.append([z for z in zeilen if z and not SEITENZAHL.match(z)])

    wiederkehrend: set[str] = set()
    if len(zeilen_je_seite) >= 2:
        zaehler: Counter[str] = Counter()
        for zeilen in zeilen_je_seite:
            rand = set(zeilen[:KOPF_FUSS_ZEILEN]) | set(zeilen[-KOPF_FUSS_ZEILEN:])
            zaehler.update(rand)
        schwelle = max(2, (len(zeilen_je_seite) + 1) // 2)
        wiederkehrend = {z for z, n in zaehler.items() if n >= schwelle}

    absaetze: list[str] = []
    for zeilen in zeilen_je_seite:
        inhalt = [z for z in zeilen if z not in wiederkehrend]
        if not inhalt:
            continue
        verbunden: list[str] = []
        for z in inhalt:
            if verbunden and SILBENTRENNUNG.search(verbunden[-1]) and z[:1].islower() and not ERGAENZUNG_FOLGT.match(z):
                verbunden[-1] = verbunden[-1][:-1] + z
            else:
                verbunden.append(z)
        absaetze.append("\n".join(verbunden))
    return "\n\n".join(absaetze)
