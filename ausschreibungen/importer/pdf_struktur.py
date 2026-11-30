"""PDF-Bekanntmachung → strukturierte Blöcke → Suchtext und HTML für die Anzeige (Datenprüfung 26.11.2026).

pypdf lieferte nur den Text und verlor dabei, was in Formular-PDFs entscheidend ist: welches Kästchen
angekreuzt ist und was in ausfüllbaren Feldern steht. PyMuPDF liefert jedes Textstück mit Position,
Schrift und Farbe, dazu Zeichnungen, Bilder und Formularfelder. Daraus entstehen hier Zeilen und Blöcke
(Überschrift, Absatz, Tabelle) und zwei Fassungen:

* ``text``: Suchtext für ``volltext``. Nur angekreuzte Optionen (mit ☒), nicht gewählte Optionen samt
  ihren umbrochenen Folgezeilen fallen weg, damit die Suche nicht bei Nicht-Gewähltem trifft. Tabellen
  werden zu Zeilen „Spalte: Wert; …“.
* ``html``: Anzeige für ``volltext_html``. Alle Optionen bleiben sichtbar (☒ gewählt, ☐ grau),
  ausgefüllte Formularwerte sind hervorgehoben, Tabellen sind echte Tabellen. Jedes Textstück ist
  maskiert; das HTML enthält nur die hier erzeugten Elemente und Klassen.

Kästchen kommen in vier Bauarten vor (Befund an den Beispielen vom 26.11.2026):

1. gezeichnet (VHB-Vordrucke aus Word/Aspose): Quadrat 5–15 pt, Kreuz = Linien darin;
2. als Bildchen (VMP/DTVP-Ausdrucke): zwei 9-pt-Bilder, angekreuzt = dunkle Pixel im Inneren;
3. als Zeichen (☐/☒ in MS Gothic, ✘ in AdobePi, Wingdings/ZapfDingbats in der Private-Use-Area);
4. als Formularfeld (AcroForm-Kästchen; Textfelder liefern ihren Wert, sofern er nicht schon im
   Seiteninhalt steht).

Kopf- und Fußzeilen: Zeilen im oberen und unteren Rand (7,5 % der Seitenhöhe), die mit Ziffern als
Platzhalter auf mindestens der Hälfte der Seiten (mindestens zwei) vorkommen, sowie Seitenzahlen und
©-Zeilen im Rand.
"""

from __future__ import annotations

import html as h
import os
import re
from collections import Counter
from dataclasses import dataclass, field

# PyMuPDF empfiehlt bei find_tables einmal das neuronale Layout-Paket (pymupdf_layout); bewusst nicht genutzt
# (onnxruntime, ~4× langsamer, Server ohne AVX), die Empfehlung verschmutzt sonst die Import-Protokolle
os.environ.setdefault("PYMUPDF_SUGGEST_LAYOUT_ANALYZER", "0")

RAND = 0.075
KOPF_FUSS_ZEILEN = 3
SEITENZAHL = re.compile(r"(?:seite|page|blatt)\s*#+\s*(?:von|of|/)\s*#+|\b#+\s+von\s+#+\s*$|^\s*-?\s*#+\s*-?\s*$|^#+\s*/\s*#+$", re.I)
FUSS_MUSTER = re.compile(r"^©|powered by|gedruckt am|druckdatum", re.I)
# Portaltext am Dokumentanfang: bayvebe „Informationsdienst der Deutschen eVergabe 05.10.2026 16:09 Uhr“, eVergabe-Bieterportale
# (DB, Hamburg, KfW, FFB) „Dies ist eine unverbindliche Darstellung der eForms-formatierten Bekanntmachung.“ + eForms-Version
PORTALKOPF = re.compile(
    r"Informationsdienst der Deutschen eVergabe\b"
    r"|Dies ist eine unverbindliche Darstellung der eForms-formatierten\b"
    r"|Die Darstellung beruht auf der verwendeten eForms-Version\b"
)
PORTALKOPF_FORTSETZUNG = re.compile(r"Bekanntmachung\.?")
PORTALKOPF_BLOECKE = 4
GESETZT = "☒☑✘✔✓✗■◼⊠"
LEER = "☐□❏❑◻⬜"
KAESTCHEN_ZEICHEN = re.compile(f"([{GESETZT}{LEER}])")
# Symbolschriften: Zeichen der Private-Use-Area (Wingdings, Symbol) bzw. Buchstaben (ZapfDingbats, AdobePi)
WINGDINGS = {0x6F: "☐", 0xA8: "☐", 0x71: "☐", 0x78: "☒", 0xFD: "☒", 0xFE: "☑", 0xFC: "✔", 0x6E: "■"}
ZAPF = {"4": "✔", "8": "✘", "n": "■", "o": "❏", "q": "❏", "3": "✓"}
MIN_KAESTCHEN, MAX_KAESTCHEN = 5.0, 15.0
SPALTENLUECKE = 25.0  # pt: größere Lücke zwischen Textstücken einer Zeile = neue Spalte (Formular „Name   Wert“)


@dataclass
class Teil:
    x0: float
    y0: float
    x1: float
    y1: float
    text: str
    fett: bool = False
    wert: bool = False               # ausgefüllter Formularwert (farbiger Text oder Formularfeld)
    kaestchen: bool | None = None    # True angekreuzt, False leer, None kein Kästchen


@dataclass
class Block:
    art: str                                         # absatz | ueberschrift | tabelle
    zeilen: list[list[Teil]] = field(default_factory=list)
    tabelle: list[list[str]] | None = None


@dataclass
class PdfInhalt:
    text: str
    html: str
    seiten: int
    entfernt: list[str]  # entfernte Kopf-/Fußzeilen (für Tests und Diagnose)


# --- Lesen ---------------------------------------------------------------------------------------


def _symbol(zeichen: str, schrift: str) -> str:
    s = schrift.lower()
    o = ord(zeichen)
    if 0xF000 <= o <= 0xF0FF and ("wing" in s or "symbol" in s):
        return WINGDINGS.get(o - 0xF000, zeichen)
    if "wing" in s and o < 0x100:
        return WINGDINGS.get(o, zeichen)
    if "zapf" in s or "dingbat" in s or "adobepi" in s:
        return ZAPF.get(zeichen, zeichen)
    return zeichen


def _farbig(farbe: int) -> bool:
    r, g, b = (farbe >> 16) & 255, (farbe >> 8) & 255, farbe & 255
    return max(r, g, b) - min(r, g, b) > 60  # deutlich bunt: im VHB-Vordruck blau eingetragene Werte


def _quadratisch(breite: float, hoehe: float) -> bool:
    return MIN_KAESTCHEN <= breite <= MAX_KAESTCHEN and MIN_KAESTCHEN <= hoehe <= MAX_KAESTCHEN and abs(breite - hoehe) < 2


def _farbflaechen(zeichnungen: list[dict]) -> list:
    """Gefüllte, nicht weiße Flächen (Hintergrund für weiße Schrift, z. B. Tabellenköpfe)."""
    flaechen = []
    for d in zeichnungen:
        fuellung = d.get("fill")
        if fuellung is not None and sum(fuellung[:3]) < 2.7:
            flaechen.append(d["rect"])
    return flaechen


def _unsichtbar(sp: dict, flaechen: list) -> bool:
    """Weiße Schrift ohne farbige Fläche dahinter (Staatsanzeiger: Werbetext weiß auf weiß, 1.180 Volltexte)
    oder Schrift im Darstellungsmodus „unsichtbar“ (Textebene über Scans bleibt: sie hat keine Farbe)."""
    if sp.get("alpha", 255) == 0:
        return True
    if sp["color"] & 0xFFFFFF != 0xFFFFFF:
        return False
    x0, y0, x1, y1 = sp["bbox"]
    mx, my = (x0 + x1) / 2, (y0 + y1) / 2
    return not any(r.x0 <= mx <= r.x1 and r.y0 <= my <= r.y1 for r in flaechen)


def _textteile(seite, zeichnungen: list[dict]) -> list[Teil]:
    teile: list[Teil] = []
    flaechen: list | None = None
    for block in seite.get_text("dict")["blocks"]:
        for zeile in block.get("lines", []):
            for sp in zeile["spans"]:
                text = "".join(_symbol(c, sp["font"]) for c in sp["text"]).replace("\x00", "")
                if not text.strip():
                    continue
                if sp["color"] & 0xFFFFFF == 0xFFFFFF or sp.get("alpha", 255) == 0:
                    if flaechen is None:
                        flaechen = _farbflaechen(zeichnungen)
                    if _unsichtbar(sp, flaechen):
                        continue
                x0, y0, x1, y1 = sp["bbox"]
                fett = bool(sp["flags"] & 16) or "bold" in sp["font"].lower()
                wert = _farbig(sp["color"])
                stuecke = [s for s in KAESTCHEN_ZEICHEN.split(text) if s and s.strip()]
                breite = (x1 - x0) / max(1, len(text))
                pos = x0
                for stueck in stuecke:
                    if len(stueck) == 1 and stueck in GESETZT + LEER:
                        teile.append(Teil(pos, y0, pos + breite, y1, "", kaestchen=stueck in GESETZT))
                        pos += breite
                    else:
                        ende = x1 if stueck is stuecke[-1] else pos + breite * len(stueck)
                        teile.append(Teil(pos, y0, ende, y1, stueck.strip(), fett=fett, wert=wert))
                        pos = ende
    return teile


def _gezeichnete_kaestchen(zeichnungen: list[dict]) -> list[Teil]:
    import pymupdf

    gruppen: list = []  # Rahmen und innerer Rahmen eines Kästchens zählen einmal (größter Rahmen)

    def aufnehmen(r) -> None:
        mx, my = (r.x0 + r.x1) / 2, (r.y0 + r.y1) / 2
        for i, g in enumerate(gruppen):
            if abs((g.x0 + g.x1) / 2 - mx) < 3 and abs((g.y0 + g.y1) / 2 - my) < 3:
                if r.width > g.width:
                    gruppen[i] = pymupdf.Rect(r)
                return
        gruppen.append(pymupdf.Rect(r))

    kanten_h: list[tuple[float, float, float]] = []  # (y, x0, x1) einzelner waagrechter Kanten
    kanten_v: list[tuple[float, float, float]] = []  # (x, y0, y1) einzelner senkrechter Kanten
    for d in zeichnungen:
        r = d["rect"]
        # Nur gestrichene Rahmen (Rechteck oder drei/vier Linien). Buchstaben als Pfade („Microsoft Print to PDF“, Amt
        # Plau 27.11.2026) sind gefüllte Kurven- oder Vielecke und ergaben sonst lauter „angekreuzte Kästchen“.
        arten = [item[0] for item in d["items"]]
        if d.get("type") not in ("s", "fs"):
            continue
        rahmen = arten == ["re"] or arten == ["qu"] or (len(arten) in (3, 4) and set(arten) == {"l"})  # RIB: drei Linien + Schließen
        if rahmen and _quadratisch(r.width, r.height):
            aufnehmen(r)
        elif arten == ["l"]:
            # Staatsanzeiger/VHB Bayern: jede Kante eine eigene Zeichnung
            a, b = d["items"][0][1], d["items"][0][2]
            if abs(a.y - b.y) < 0.5 and MIN_KAESTCHEN <= abs(a.x - b.x) <= MAX_KAESTCHEN:
                kanten_h.append((a.y, min(a.x, b.x), max(a.x, b.x)))
            elif abs(a.x - b.x) < 0.5 and MIN_KAESTCHEN <= abs(a.y - b.y) <= MAX_KAESTCHEN:
                kanten_v.append((a.x, min(a.y, b.y), max(a.y, b.y)))
    if kanten_h and kanten_v:
        for y, x0, x1 in kanten_h:
            laenge = x1 - x0
            unten = any(abs(y2 - (y + laenge)) < 1.5 and abs(a0 - x0) < 1 and abs(a1 - x1) < 1 for y2, a0, a1 in kanten_h)
            links = any(abs(x - x0) < 1 and abs(v0 - y) < 1.5 and abs(v1 - (y + laenge)) < 1.5 for x, v0, v1 in kanten_v)
            rechts = any(abs(x - x1) < 1 and abs(v0 - y) < 1.5 and abs(v1 - (y + laenge)) < 1.5 for x, v0, v1 in kanten_v)
            if unten and links and rechts:
                aufnehmen(pymupdf.Rect(x0, y, x1, y + laenge))
    teile = []
    for r in gruppen:
        # RIB (meinauftrag): Das Kreuz ragt bis 1,2 pt über den Rahmen hinaus (Befund 29.11.2026: 60 Kästchen in 48 Zeilen)
        aussen = r + (-KREUZ_UEBERSTAND, -KREUZ_UEBERSTAND, KREUZ_UEBERSTAND, KREUZ_UEBERSTAND)
        markiert = False
        for d in zeichnungen:
            dr = d["rect"]
            if not aussen.contains(dr):
                continue
            for item in d["items"]:
                if item[0] == "c":  # Haken
                    markiert = True
                elif item[0] == "l" and abs(item[1].x - item[2].x) > 1 and abs(item[1].y - item[2].y) > 1:  # Kreuz: Diagonale
                    markiert = True
            if d.get("fill") not in (None, (1.0, 1.0, 1.0)) and dr.width < r.width * 0.8:  # gefülltes inneres Quadrat
                markiert = True
        teile.append(Teil(r.x0, r.y0, r.x1, r.y1, "", kaestchen=markiert))
    return teile


def _innen_tinte(doc, xref: int, zwischenspeicher: dict[int, float]) -> float:
    """Anteil dunkler Pixel in der inneren Hälfte eines Kästchen-Bilds (der Rahmen zählt nicht)."""
    if xref in zwischenspeicher:
        return zwischenspeicher[xref]
    import pymupdf

    wert = 0.0
    try:
        pix = pymupdf.Pixmap(doc, xref)
        if pix.alpha or pix.n > 3:
            pix = pymupdf.Pixmap(pymupdf.csRGB, pix)
        w, hh, n = pix.width, pix.height, pix.n
        daten = pix.samples
        k = min(n, 3)
        dunkel = gesamt = 0
        for y in range(hh // 4, hh - hh // 4):
            for x in range(w // 4, w - w // 4):
                i = (y * w + x) * n
                gesamt += 1
                dunkel += sum(daten[i:i + k]) / k < 128
        wert = dunkel / gesamt if gesamt else 0.0
    except Exception:  # noqa: BLE001 - unlesbares Bild: kein Kreuz
        pass
    zwischenspeicher[xref] = wert
    return wert


def _bild_kaestchen(seite, zwischenspeicher: dict[int, float]) -> list[Teil]:
    teile = []
    for info in seite.get_image_info(xrefs=True):
        x0, y0, x1, y1 = info["bbox"]
        if info.get("xref") and _quadratisch(x1 - x0, y1 - y0):
            teile.append(Teil(x0, y0, x1, y1, "", kaestchen=_innen_tinte(seite.parent, info["xref"], zwischenspeicher) > 0.12))
    return teile


X_ZEICHEN = frozenset("Xx✗×")
KREUZ_UEBERSTAND = 1.2  # pt: so weit darf ein Kreuz über den Rahmen seines Kästchens ragen


def _x_im_rahmen(teile: list[Teil]) -> list[Teil]:
    """Ein einzelnes „X“ bzw. „x“ als Buchstabe im Rahmen eines Kästchens ist das Kreuz (Apache FOP bei bayvebe und NOLIS,
    ausgefüllte KEV-Vordrucke): Das Kästchen gilt als angekreuzt, der Buchstabe gehört nicht zum Text. Befund 29.11.2026: neun
    Bekanntmachungen mit 103 Kästchen galten als leer, die gewählten Optionen fehlten im Volltext."""
    rahmen = [t for t in teile if t.kaestchen is not None and not t.text]
    weg: set[int] = set()
    for i, t in enumerate(teile):
        if t.kaestchen is not None or t.text.strip() not in X_ZEICHEN:
            continue
        mx, my = (t.x0 + t.x1) / 2, (t.y0 + t.y1) / 2
        treffer = next((r for r in rahmen if r.x0 - 0.5 <= t.x0 and t.x1 <= r.x1 + 0.5 and r.x0 <= mx <= r.x1 and r.y0 <= my <= r.y1), None)
        if treffer is not None:
            treffer.kaestchen = True
            weg.add(i)
    return [t for i, t in enumerate(teile) if i not in weg]


def _uebereinander(teile: list[Teil]) -> list[Teil]:
    """Zwei Kästchen an derselben Stelle (Kreuz als Zeichen oder Feld, dazu ein gezeichneter Rahmen) sind eines; angekreuzt
    gewinnt. Befund 29.11.2026: Aus „☒ ☐ Freihändige Vergabe“ fiel die gewählte Option weg, weil der leere Rahmen zuletzt stand
    (190 Bekanntmachungen von bayvebe und RIB). Nebeneinanderliegende Kästchen überdecken sich nicht und bleiben getrennt."""
    aus: list[Teil] = []
    kaestchen: list[Teil] = []
    for t in teile:
        if t.kaestchen is None or t.text:
            aus.append(t)
            continue
        gleich = next((u for u in kaestchen if abs((u.y0 + u.y1) - (t.y0 + t.y1)) < 8 and abs((u.x0 + u.x1) - (t.x0 + t.x1)) < 16
                       and min(u.x1, t.x1) - max(u.x0, t.x0) > 1 and min(u.y1, t.y1) - max(u.y0, t.y0) > 1), None)
        if gleich is None:
            kaestchen.append(t)
            aus.append(t)
        else:
            gleich.kaestchen = bool(gleich.kaestchen or t.kaestchen)
    return aus


def _formularfelder(seite) -> list[Teil]:
    teile = []
    for w in seite.widgets() or []:
        r = w.rect
        art = w.field_type_string
        if art in ("CheckBox", "RadioButton"):
            teile.append(Teil(r.x0, r.y0, r.x1, r.y1, "", kaestchen=w.field_value not in (False, "Off", "", None)))
        elif art in ("Text", "ComboBox", "ListBox") and str(w.field_value or "").strip():
            wert = str(w.field_value)
            vorhanden = re.sub(r"\s+", "", seite.get_text("text", clip=r + (-2, -2, 2, 2)))
            if re.sub(r"\s+", "", wert) in vorhanden:
                continue  # abgeflachtes Formular: Wert steht schon im Seiteninhalt
            for i, z in enumerate(z for z in wert.splitlines() if z.strip()):
                teile.append(Teil(r.x0, r.y0 + i * 10, r.x1, r.y0 + i * 10 + 9, z.strip(), wert=True))
    return teile


def _tabellenlinien(zeichnungen: list[dict]) -> tuple[int, int]:
    """(senkrechte, waagrechte) Linien bzw. Rechteckkanten, die als Tabellenraster in Frage kommen."""
    senkrecht = waagrecht = 0
    for d in zeichnungen:
        for item in d["items"]:
            if item[0] == "l":
                a, b = item[1], item[2]
                if abs(a.x - b.x) < 1 and abs(a.y - b.y) > 8:
                    senkrecht += 1
                elif abs(a.y - b.y) < 1 and abs(a.x - b.x) > 20:
                    waagrecht += 1
            elif item[0] == "re":
                r = item[1]
                if r.width < 2 and r.height > 8:
                    senkrecht += 1
                elif r.height < 2 and r.width > 20:
                    waagrecht += 1
                elif r.width > 20 and r.height > 8:  # Zellenrahmen
                    senkrecht += 2
                    waagrecht += 2
    return senkrecht, waagrecht


def _tabellen(seite, zeichnungen: list[dict]) -> list[tuple[object, list[list[str]]]]:
    import pymupdf

    # find_tables kostet ~0,3 s je Seite; ohne Raster aus mindestens drei senkrechten und drei waagrechten Linien
    # findet es ohnehin nichts (Strategie „lines“)
    senkrecht, waagrecht = _tabellenlinien(zeichnungen)
    if senkrecht < 3 or waagrecht < 3:
        return []
    try:
        gefunden = seite.find_tables().tables
    except Exception:  # noqa: BLE001 - Tabellenerkennung ist Zusatz; ohne sie bleibt der Text
        return []
    ergebnis = []
    for tab in gefunden:
        daten = [[(c or "").replace("\n", " ").strip() for c in z] for z in tab.extract()]
        daten = [z for z in daten if any(z)]
        spalten = max((len(z) for z in daten), default=0)
        gefuellt = sum(1 for z in daten for c in z if c)
        # Formular-Raster aussortieren: echte Tabellen haben ≥ 2 Zeilen, ≥ 2 Spalten, überwiegend gefüllte Zellen
        if len(daten) < 2 or spalten < 2 or gefuellt < 0.5 * len(daten) * spalten:
            continue
        behalten = [i for i in range(spalten) if any(i < len(z) and z[i] for z in daten)]
        daten = [[z[i] if i < len(z) else "" for i in behalten] for z in daten]
        if len(behalten) < 2:
            continue
        ergebnis.append((pymupdf.Rect(tab.bbox), daten))
    return ergebnis


def _zeilen(teile: list[Teil]) -> list[list[Teil]]:
    """Textstücke mit gleicher Höhe (Mitte innerhalb der halben Zeilenhöhe) bilden eine Zeile."""
    teile = sorted(teile, key=lambda t: ((t.y0 + t.y1) / 2, t.x0))
    zeilen: list[list[Teil]] = []
    for t in teile:
        mitte = (t.y0 + t.y1) / 2
        if zeilen:
            letzte = zeilen[-1]
            lm = sum((u.y0 + u.y1) / 2 for u in letzte) / len(letzte)
            toleranz = max(3.0, min(t.y1 - t.y0, letzte[0].y1 - letzte[0].y0) * 0.5)
            if abs(mitte - lm) <= toleranz:
                letzte.append(t)
                continue
        zeilen.append([t])
    for z in zeilen:
        z.sort(key=lambda t: t.x0)
    return zeilen


def _zeilentext(zeile: list[Teil]) -> str:
    return " ".join(t.text for t in zeile if t.text)


def _im_rand(zeile: list[Teil], hoehe: float) -> bool:
    return min(t.y0 for t in zeile) < hoehe * RAND or max(t.y1 for t in zeile) > hoehe * (1 - RAND)


def _normiert(zeile: list[Teil]) -> str:
    return re.sub(r"\d+", "#", _zeilentext(zeile)).strip().lower()


def bloecke_aus_pdf(rohdaten: bytes) -> tuple[list[Block], list[str], int]:
    import pymupdf

    doc = pymupdf.open(stream=rohdaten, filetype="pdf")
    zwischenspeicher: dict[int, float] = {}
    seiten = []
    for seite in doc:
        zeichnungen = seite.get_drawings()
        tabellen = _tabellen(seite, zeichnungen)
        teile = (_textteile(seite, zeichnungen) + _gezeichnete_kaestchen(zeichnungen) + _bild_kaestchen(seite, zwischenspeicher)
                 + _formularfelder(seite))
        teile = _uebereinander(_x_im_rahmen(teile))
        teile = [t for t in teile if not any(r.contains(pymupdf.Point((t.x0 + t.x1) / 2, (t.y0 + t.y1) / 2)) for r, _ in tabellen)]
        seiten.append((seite.rect.height, _zeilen(teile), tabellen))

    # Randzeilen: im Randband der Seite oder unter den ersten/letzten drei Textzeilen (kurze Seiten, deren Kopf und Fuß
    # nicht am Seitenrand stehen)
    def randzeilen(hoehe: float, zeilen: list[list[Teil]]) -> set[int]:
        mit_text = [i for i, z in enumerate(zeilen) if _zeilentext(z)]
        rand = set(mit_text[:KOPF_FUSS_ZEILEN]) | set(mit_text[-KOPF_FUSS_ZEILEN:])
        return rand | {i for i in mit_text if _im_rand(zeilen[i], hoehe)}

    zaehler: Counter[str] = Counter()
    for hoehe, zeilen, _ in seiten:
        zaehler.update({_normiert(zeilen[i]) for i in randzeilen(hoehe, zeilen)})
    schwelle = max(2, (len(seiten) + 1) // 2)

    entfernt: list[str] = []
    bloecke: list[Block] = []
    for hoehe, zeilen, tabellen in seiten:
        elemente: list[tuple[float, str, object]] = []
        rand = randzeilen(hoehe, zeilen)
        for i, z in enumerate(zeilen):
            text = _zeilentext(z)
            hat_kaestchen = any(t.kaestchen is not None for t in z)
            if not text and not hat_kaestchen:
                continue
            if i in rand:
                n = _normiert(z)
                wiederkehrend = len(seiten) > 1 and zaehler[n] >= schwelle
                # Seitenzahl/©-Zeile: im Randband oder als eine der letzten drei Zeilen (einseitige Vordrucke, deren Fuß
                # unter dem Formular steht: „© VHB Bayern 2008 - Stand Mai 2010 1 von 1“)
                letzte = i in [j for j, w in enumerate(zeilen) if _zeilentext(w)][-KOPF_FUSS_ZEILEN:]
                muster = (_im_rand(z, hoehe) or letzte) and (SEITENZAHL.search(n) or FUSS_MUSTER.search(n))
                if wiederkehrend or muster or SEITENZAHL.fullmatch(n.strip()):
                    entfernt.append(text)
                    continue
            elemente.append((min(t.y0 for t in z), "zeile", z))
        elemente += [(r.y0, "tabelle", daten) for r, daten in tabellen]
        elemente.sort(key=lambda e: e[0])
        letzte_y: float | None = None  # je Seite neu: eine neue Seite beginnt einen neuen Absatz
        for y, art, inhalt in elemente:
            if art == "tabelle":
                bloecke.append(Block("tabelle", tabelle=inhalt))  # type: ignore[arg-type]
                letzte_y = None
                continue
            z: list[Teil] = inhalt  # type: ignore[assignment]
            hoehe_z = max(t.y1 - t.y0 for t in z)
            text = _zeilentext(z)
            ueberschrift = (text and all(t.fett for t in z if t.text) and len(text) < 120
                            and not any(t.kaestchen is not None for t in z) and not any(t.wert for t in z))
            if ueberschrift:
                vorige = bloecke[-1] if bloecke else None
                if vorige is not None and vorige.art == "ueberschrift" and letzte_y is not None and y - letzte_y < hoehe_z * 1.6:
                    vorige.zeilen[0] = vorige.zeilen[0] + z  # zweizeilige Überschrift
                else:
                    bloecke.append(Block("ueberschrift", [z]))
                letzte_y = y
                continue
            neuer_absatz = letzte_y is None or y - letzte_y > hoehe_z * 1.6 or not bloecke or bloecke[-1].art != "absatz"
            if neuer_absatz:
                bloecke.append(Block("absatz", [z]))
            else:
                bloecke[-1].zeilen.append(z)
            letzte_y = y
    return bloecke, entfernt, len(seiten)


# --- Ausgabe -------------------------------------------------------------------------------------


def _schluessel_wert(tabelle: list[list[str]]) -> bool:
    """Zwei Spalten mit kurzen Bezeichnungen links: Formular-Raster, keine Datentabelle."""
    return all(len(z) == 2 for z in tabelle) and sum(len(z[0]) for z in tabelle) / len(tabelle) < 40


def _nicht_gewaehlt(zeile: list[Teil]) -> bool:
    kaestchen = [t for t in zeile if t.kaestchen is not None]
    return len(kaestchen) == 1 and zeile[0].kaestchen is False


def als_text(bloecke: list[Block]) -> str:
    aus: list[str] = []
    for b in bloecke:
        if b.art == "tabelle":
            assert b.tabelle is not None
            if _schluessel_wert(b.tabelle):
                aus.extend(f"{k.rstrip(': ')}: {v}" if k and v else (k or v) for k, v in b.tabelle)
            else:
                kopf, *rumpf = b.tabelle
                aus.extend("; ".join(f"{k}: {v}" if k else v for k, v in zip(kopf, z) if v) for z in rumpf)
            aus.append("")
            continue
        if b.art == "ueberschrift":
            aus += [_zeilentext(b.zeilen[0]), ""]
            continue
        option_aus_x: float | None = None  # Textanfang der letzten nicht gewählten Option (Folgezeilen)
        for z in b.zeilen:
            if _nicht_gewaehlt(z):
                text_teile = [t for t in z if t.text]
                option_aus_x = text_teile[0].x0 if text_teile else None
                continue
            if option_aus_x is not None and all(t.kaestchen is None for t in z) and abs(z[0].x0 - option_aus_x) < 3:
                continue
            option_aus_x = None
            teile: list[str] = []
            ueberspringen = False
            for t in z:
                if t.kaestchen is not None:
                    ueberspringen = not t.kaestchen
                    if t.kaestchen:
                        teile.append("☒")
                    continue
                if not ueberspringen:
                    teile.append(t.text)
            zeile = " ".join(teile).strip()
            if zeile and zeile != "☒":
                aus.append(zeile)
        aus.append("")
    text = "\n".join(aus)
    text = re.sub(r"(\w)-\n([a-zäöüß])", r"\1\2", text)  # Silbentrennung am Zeilenende
    return re.sub(r"\n{3,}", "\n\n", text).strip()


def _zeile_html(zeile: list[Teil]) -> str:
    aus = []
    vorher: Teil | None = None
    for t in zeile:
        if vorher is not None and t.x0 - vorher.x1 > SPALTENLUECKE:
            aus.append('<span class="vt-luecke"></span>')
        if t.kaestchen is not None:
            aus.append('<span class="vt-kx vt-an">☒</span>' if t.kaestchen else '<span class="vt-kx">☐</span>')
        elif t.wert:
            aus.append(f'<span class="vt-wert">{h.escape(t.text)}</span>')
        else:
            aus.append(h.escape(t.text))
        vorher = t
    inhalt = " ".join(aus)
    erstes = next((t for t in zeile if t.kaestchen is not None), None)
    if erstes is not None and erstes is zeile[0]:
        return f'<span class="vt-option{" vt-gewaehlt" if erstes.kaestchen else ""}">{inhalt}</span>'
    return inhalt


def als_html(bloecke: list[Block]) -> str:
    aus = []
    for b in bloecke:
        if b.art == "tabelle":
            assert b.tabelle is not None
            if _schluessel_wert(b.tabelle):
                aus.append('<dl class="vt-kv">' + "".join(f"<dt>{h.escape(k)}</dt><dd>{h.escape(v)}</dd>" for k, v in b.tabelle) + "</dl>")
            else:
                kopf, *rumpf = b.tabelle
                aus.append('<div class="vt-tabelle"><table><thead><tr>' + "".join(f"<th>{h.escape(c)}</th>" for c in kopf) + "</tr></thead><tbody>"
                           + "".join("<tr>" + "".join(f"<td>{h.escape(c)}</td>" for c in z) + "</tr>" for z in rumpf) + "</tbody></table></div>")
        elif b.art == "ueberschrift":
            aus.append(f"<h4>{h.escape(_zeilentext(b.zeilen[0]))}</h4>")
        else:
            aus.append("<p>" + "<br>".join(_zeile_html(z) for z in b.zeilen) + "</p>")
    return "\n".join(aus)


ERLAUBTE_TAGS = re.compile(
    r'</?(?:p|br|h4|hr|dl|dt|dd|table|thead|tbody|tr|th|td)>'
    r'|<(?:span|div|dl) class="vt-[a-z]+(?: vt-[a-z]+)?">|</(?:span|div)>'
)


def html_unbedenklich(html: str) -> bool:
    """True, wenn ``html`` nur aus Elementen besteht, die ``als_html`` erzeugt (ohne Attribute außer vt-Klassen);
    die Weboberfläche gibt die Spalte nur dann unmaskiert aus."""
    return "<" not in ERLAUBTE_TAGS.sub("", html)


def _portalkopf_entfernen(bloecke: list[Block], entfernt: list[str]) -> list[Block]:
    """Portaltext am Anfang (Datenprüfung 26.11.2026, Schritt 3): Kopfzeile der bayvebe-PDFs und der Hinweis der
    eVergabe-Bieterportale auf die „unverbindliche Darstellung“ der eForms-Bekanntmachung. Nur in den ersten Blöcken."""
    fortsetzung = False
    for block in bloecke[:PORTALKOPF_BLOECKE]:
        if block.art == "tabelle":
            break
        behalten = []
        for z in block.zeilen:
            text = _zeilentext(z).strip()
            if PORTALKOPF.match(text) or (fortsetzung and PORTALKOPF_FORTSETZUNG.fullmatch(text)):
                entfernt.append(text)
                fortsetzung = text.endswith("formatierten")
                continue
            fortsetzung = False
            behalten.append(z)
        block.zeilen = behalten
    return [b for b in bloecke if b.art == "tabelle" or b.zeilen]


def pdf_auswerten(rohdaten: bytes) -> PdfInhalt:
    bloecke, entfernt, seiten = bloecke_aus_pdf(rohdaten)
    bloecke = _portalkopf_entfernen(bloecke, entfernt)
    return PdfInhalt(text=als_text(bloecke), html=als_html(bloecke), seiten=seiten, entfernt=entfernt)
