"""Texterkennung (Tesseract) für PDFs, deren Text nicht oder nur zum Teil lesbar ist (Entscheidung des Nutzers, 01.12.2026).

Zwei Arten, beide an 214 PDFs der Datenbank erprobt (29.11.2026):

* ``werte``: Formblätter, die mit „Microsoft: Print To PDF“ gedruckt wurden. Die Beschriftung ist Text, die ausgefüllten Werte sind
  nur gezeichnet. Erkannt wird das ganze Blatt, übernommen werden nur Wörter, an deren Stelle kein Text steht.
* ``alles``: Schriften ohne Zeichentabelle (Ghostscript, Acrobat Distiller); der Text besteht aus fremden Zeichen. Seit 09.12.2026
  auch „Print To PDF“ ganz ohne Textschicht, dessen Schrift nur als Pfade gezeichnet ist (Stadt Eisenberg).

Seit 09.12.2026 (Nutzer: „Texterkennung für Bild-Scans bauen“) auch reine Bild-Scans (``alles``): kein Text im ganzen PDF (höchstens
``SCAN_ZEICHEN_JE_SEITE`` je Seite, etwa ein Stempel) und auf mindestens der Hälfte der Seiten ein Bild über ``SCAN_BILDANTEIL`` der
Fläche (Scanner, Fax; Bad Münder). PDFs mit Text und eingefügten Scan-Seiten bleiben, wie sie sind. Ohne Tesseract auf dem Rechner
bleibt alles wie bisher.

Kästchen: Der Zustand kommt nie aus dem erkannten Text (aus Haken werden dort Buchstaben). Die Kästchen werden vor der Erkennung
geweißt und danach mit ihrem Zustand eingesetzt. Zwei unabhängige Messungen, PDF-Objekte und Bild, müssen übereinstimmen; bei
Widerspruch oder wenig Tinte wird nichts behauptet. Ist nur eine Messung da, zählt sie.

Wörter: zwei Durchgänge (400 und 300 dpi). Ein Wort, das nur ein Durchgang mit geringem Vertrauen liest, fällt weg. Erkannter Text
trägt die Klasse ``vt-erkannt`` in der Anzeige; Postleitzahl, Vergabenummer und andere Felder werden daraus nicht abgeleitet
(``felder.fehlende_felder``), weil einzelne Ziffern falsch sein können. Bei ``werte`` gilt für die Felder der echte Text
(``echter_text``).

Ein Blatt dauert auf dem Server (ohne AVX) rund 25 Sekunden; das Ergebnis je Prüfsumme liegt deshalb unter
``state/texterkennung`` und gilt, bis sich ``STAND`` ändert.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
from functools import cache
from html import unescape

from ausschreibungen.importer import pdf_struktur as ps

DPI, DPI_ZWEI = 400, 300
DPI_KAESTCHEN = 300
ZEITGRENZE = 240  # Sekunden je Seite und Durchgang
SEITEN_HOECHSTENS = 12
WERTE_MINDESTENS = 8  # erkannte Wörter ohne Text an ihrer Stelle
PRINT_TO_PDF = "Microsoft: Print To PDF"
STAND = 1  # erhöhen, wenn sich das Ergebnis ändert: der Zwischenspeicher gilt je Stand
RAND_OBEN, RAND_UNTEN = 0.16, 0.92  # Anteil der Seitenhöhe: Wappen, Logos und Fußzeilen liegen außerhalb
HINWEIS = '<div class="vt-erkannt">Text per Texterkennung gelesen, einzelne Zeichen können falsch sein.</div>'
MARKE = 'class="vt-erkannt'
HINWEIS_WERTE = HINWEIS.replace('"vt-erkannt"', '"vt-erkannt vt-werte"')
# Zeichen einer Schrift ohne Zeichentabelle: Steuerzeichen (Zeichennummern) oder Latin-1 jenseits der deutschen Buchstaben. Gemessen an
# 5.761 kommunalen PDFs und 2.500 der Plattformen: außer den 99 erprobten nur drei Dateien über der Schwelle, alle drei unlesbar
STEUERZEICHEN = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f\ufffd]")
FREMD = re.compile(r"[\u00a1-\u00a6\u00a8-\u00af\u00b1\u00b4-\u00c3\u00c5-\u00d5\u00d7-\u00db\u00dd\u00de\u00e0-\u00e3\u00e5-\u00f5\u00f7-\u00fb\u00fd-\u00ff]")
STEUER_ANTEIL, FREMD_ANTEIL = 0.05, 0.4
SCAN_ZEICHEN_JE_SEITE = 20  # Bild-Scan: so wenig Text je Seite höchstens (Stempel, Seitenzahl)
SCAN_BILDANTEIL = 0.5  # Bild-Scan: das größte Bild deckt mindestens diesen Anteil der Seite


@cache
def verfuegbar() -> bool:
    if os.environ.get("AUSSCHREIBUNGEN_OHNE_TEXTERKENNUNG"):
        return False
    try:
        import numpy  # noqa: F401
    except Exception:  # noqa: BLE001 - fehlt oder passt nicht zur CPU
        return False
    return shutil.which("tesseract") is not None


def unlesbar(text: str) -> bool:
    """Der Text besteht zu einem merklichen Teil aus Zeichen ohne Bedeutung."""
    zeichen = len(re.sub(r"\s", "", text))
    if zeichen < 60:
        return False
    return len(STEUERZEICHEN.findall(text)) / zeichen >= STEUER_ANTEIL or len(FREMD.findall(text)) / zeichen >= FREMD_ANTEIL


def art(rohdaten: bytes) -> str | None:
    """``alles``, ``werte`` oder None (der Text ist lesbar oder die Bauart ist nicht erprobt)."""
    import pymupdf

    with pymupdf.open(stream=rohdaten, filetype="pdf") as doc:
        if len(doc) > SEITEN_HOECHSTENS:
            return None
        text = " ".join(seite.get_text() for seite in doc)
        druck = (doc.metadata or {}).get("producer", "").startswith(PRINT_TO_PDF)
        if druck and text.strip():
            return "werte"
        # 09.12.2026 (Eisenberg): „Print To PDF“ ganz ohne Textschicht – die Schrift ist nur gezeichnet (Pfade, kein Wort); das
        # ganze Blatt wird erkannt. Reine Bild-Scans bleiben weiter außen vor.
        if druck and not text.strip() and any(seite.get_drawings() for seite in doc):
            return "alles"
        if bild_scan(doc, text):
            return "alles"
        return "alles" if unlesbar(text) else None


def bild_scan(doc, text: str) -> bool:
    """Reiner Bild-Scan: kaum Text und auf mindestens der Hälfte der Seiten ein Bild über den größten Teil der Fläche."""
    if not len(doc) or len(re.sub(r"\s", "", text)) > SCAN_ZEICHEN_JE_SEITE * len(doc):
        return False
    gescannt = 0
    for seite in doc:
        flaeche = max(1.0, seite.rect.width * seite.rect.height)
        bilder = [b["bbox"] for b in seite.get_image_info()]
        anteil = max(((x1 - x0) * (y1 - y0) / flaeche for x0, y0, x1, y1 in bilder), default=0.0)
        gescannt += anteil >= SCAN_BILDANTEIL
    return gescannt * 2 >= len(doc)


def lesen(rohdaten: bytes) -> ps.PdfInhalt | None:
    """Inhalt mit erkanntem Text; None, wenn das PDF keine Erkennung braucht oder sie nichts Neues bringt."""
    if not verfuegbar() or (a := art(rohdaten)) is None:
        return None
    speicher = _speicher(rohdaten)
    if (alt := _gespeichert(speicher)) is not None:
        return ps.PdfInhalt(**alt) if alt else None
    sammler = _Erkenner(alles=a == "alles")
    bloecke, entfernt, seiten = ps.bloecke_aus_pdf(rohdaten, sammler)
    inhalt = None
    if sammler.neu >= WERTE_MINDESTENS:
        hinweis = HINWEIS if a == "alles" else HINWEIS_WERTE
        inhalt = ps.PdfInhalt(text=ps.als_text(bloecke), html=hinweis + ps.als_html(bloecke), seiten=seiten, entfernt=entfernt)
    _speichern(speicher, {} if inhalt is None else {"text": inhalt.text, "html": inhalt.html, "seiten": inhalt.seiten, "entfernt": inhalt.entfernt})
    return inhalt


def echter_text(html: str) -> str | None:
    """Text einer Anzeigefassung ohne die erkannten Wörter (``werte``); None, wenn alles erkannt ist."""
    if "vt-werte" not in html[:200]:
        return None
    ohne = re.sub(r'<span class="vt-wert">.*?</span>', " ", html[html.find("</div>") + 6:], flags=re.S)
    return unescape(re.sub(r"<[^>]+>", " ", re.sub(r"<br>|</p>|</h4>|</tr>|</dd>", "\n", ohne)))


def _speicher(rohdaten: bytes):
    from ausschreibungen.crawler.ablage import datenverzeichnis

    try:
        return datenverzeichnis(None) / "state" / "texterkennung" / str(STAND) / f"{hashlib.sha256(rohdaten).hexdigest()}.json"
    except Exception:  # noqa: BLE001 - ohne Datenverzeichnis (Tests) wird jedes Mal erkannt
        return None


def _gespeichert(pfad) -> dict | None:
    try:
        return json.loads(pfad.read_text(encoding="utf-8")) if pfad is not None and pfad.is_file() else None
    except (OSError, ValueError):
        return None


def _speichern(pfad, inhalt: dict) -> None:
    if pfad is None or os.environ.get("PYTEST_CURRENT_TEST"):
        return
    try:
        pfad.parent.mkdir(parents=True, exist_ok=True)
        vorlaeufig = pfad.with_name(f"{pfad.name}.{os.getpid()}.neu")
        vorlaeufig.write_text(json.dumps(inhalt, ensure_ascii=False), encoding="utf-8")
        vorlaeufig.replace(pfad)
    except OSError:
        pass


class _Erkenner:
    """Textstücke und Kästchen einer Seite; merkt sich, wie viele Wörter neu sind."""

    def __init__(self, *, alles: bool) -> None:
        self.alles = alles
        self.neu = 0

    def __call__(self, seite, zeichnungen: list, textteile: list[ps.Teil], kaestchen: list[ps.Teil]) -> list[ps.Teil]:
        grau = _bild(seite, DPI)
        orte = _kaestchen_fusion(kaestchen, _kaestchen_bild(_bild(seite, DPI_KAESTCHEN), DPI_KAESTCHEN / 72))
        erste, zweite = _woerter(grau, DPI, orte), _woerter(_bild(seite, DPI_ZWEI), DPI_ZWEI, orte)
        vorhanden = [tuple(w[:4]) for w in seite.get_text("words")] if not self.alles else []
        gut = []
        for w in erste:
            if any(_ueberdeckung(w, v) > 0.35 for v in vorhanden):
                continue
            if any(o[0] - 1 <= (w[0] + w[2]) / 2 <= o[2] + 1 and o[1] - 1 <= (w[1] + w[3]) / 2 <= o[3] + 1 for o in orte):
                continue
            if not (re.search(r"\w", w[4]) or len(w[4]) > 2 or w[4] in "-–—/&+§€"):
                continue
            gegen = sorted((z for z in zweite if _ueberdeckung(w, z) > 0.4 or _ueberdeckung(z, w) > 0.6), key=lambda z: z[0])
            if not gegen and w[5] < 75:
                continue  # nur ein Durchgang, schwach: meist Wappen oder Linien
            gut.append(w)
        if self.alles:
            self.neu += sum(1 for w in gut if re.search(r"\w\w", w[4]))
        else:  # nur Wörter zwischen Kopf und Fuß zählen: ein Briefkopf allein ist kein gezeichneter Wert
            hoehe = seite.rect.height
            self.neu += sum(1 for w in gut if re.search(r"\w\w", w[4]) and hoehe * RAND_OBEN < w[1] < hoehe * RAND_UNTEN)
        teile = [t for t in textteile if t.kaestchen is None] if not self.alles else []
        return teile + _spannen(gut, wert=not self.alles) + [ps.Teil(o[0], o[1], o[2], o[3], "", kaestchen=o[4]) for o in orte if o[4] is not None]


def _ueberdeckung(a, b) -> float:
    return max(0.0, min(a[2], b[2]) - max(a[0], b[0])) * max(0.0, min(a[3], b[3]) - max(a[1], b[1])) / max(0.1, (a[2] - a[0]) * (a[3] - a[1]))


def _spannen(woerter: list[tuple], *, wert: bool) -> list[ps.Teil]:
    """Wörter einer Zeile mit normalem Abstand werden ein Textstück. Erkannte Wörter sind niedriger als Schriftzeilen: ohne
    Zuschlag (22 %) begänne mitten im Absatz ein neuer, und die zweite Zeile einer nicht gewählten Option bliebe stehen."""
    aus: list[ps.Teil] = []
    for zeile in ps._zeilen([ps.Teil(w[0], w[1], w[2], w[3], w[4]) for w in woerter]):
        letzter: ps.Teil | None = None
        for t in zeile:
            if letzter is not None and t.x0 - letzter.x1 < 1.1 * (t.y1 - t.y0) + 2:
                letzter.x1, letzter.y0, letzter.y1 = max(letzter.x1, t.x1), min(letzter.y0, t.y0), max(letzter.y1, t.y1)
                letzter.text += " " + t.text
            else:
                letzter = t
                aus.append(t)
    for t in aus:
        rand = (t.y1 - t.y0) * 0.22
        t.y0, t.y1, t.wert, t.text = t.y0 - rand, t.y1 + rand, wert, _berichtigt(t.text)
    return [t for t in aus if t.text]


def _berichtigt(text: str) -> str:
    """Feste Verwechslungen: „§“ wird als 8 oder $ gelesen, „Teilnahme…“ als „Teilnanme…“; Platzhalter leerer Felder fallen weg."""
    text = re.sub(r"(?<!\d)[8$] (?=\d\d? (?:Abs|VOB|UVgO))", "§ ", text)
    text = re.sub(r"\bTeilnanme", "Teilnahme", text)
    return re.sub(r"Klicken Sie hier,? um Text einzugeben\.?", "", text).strip()


# --- Bild ----------------------------------------------------------------------------------------


def _bild(seite, dpi: int):
    import numpy as np
    import pymupdf

    p = seite.get_pixmap(dpi=dpi, colorspace=pymupdf.csGRAY, alpha=False)
    return np.frombuffer(p.samples, dtype=np.uint8).reshape(p.height, p.stride)[:, : p.width].copy()


def _laeufe(zeile):
    import numpy as np

    d = np.diff(np.concatenate(([0], zeile.astype(np.int8), [0])))
    return np.flatnonzero(d == 1), np.flatnonzero(d == -1)


def _kaestchen_bild(g, f: float, schwelle: int = 150) -> list[tuple[float, float, float, float, float]]:
    """Quadratische Rahmen (6,8–24 pt) im Bild: (x0, y0, x1, y1 in pt, Anteil Tinte im Inneren)."""
    import numpy as np

    b = g < schwelle
    klein, gross = int(6.8 * f), int(24 * f) + 3
    kanten = []
    for y in np.flatnonzero(b.sum(axis=1) >= klein):
        for x0, x1 in zip(*_laeufe(b[y])):
            if klein <= x1 - x0 <= gross:
                kanten.append((int(y), int(x0), int(x1)))
    nach_x: dict[int, list] = {}
    for k in kanten:
        nach_x.setdefault(k[1] // 3, []).append(k)
    roh = []
    for y, x0, x1 in kanten:
        w = x1 - x0
        for q in (x0 // 3 - 1, x0 // 3, x0 // 3 + 1):
            for y2, a0, a1 in nach_x.get(q, ()):
                hoehe = y2 - y
                if abs(a0 - x0) > 3 or abs(a1 - x1) > 3 or hoehe < klein - 4 or not w * 0.85 - 3 <= hoehe <= w * 1.15 + 3:
                    continue
                t = max(3, w // 10)  # gerade Seiten: an den Rundungen von B, D, O, P scheitert eine durchgehend dunkle Spalte
                if (b[y:y2 + 1, max(0, x0 - 1):x0 + t].mean(axis=0).max() < 0.96 or b[y:y2 + 1, x1 - t:x1 + 1].mean(axis=0).max() < 0.96):
                    continue
                if not (b[y:y + 2, x0:x0 + 2].any() and b[y:y + 2, x1 - 2:x1].any() and b[y2 - 1:y2 + 1, x0:x0 + 2].any() and b[y2 - 1:y2 + 1, x1 - 2:x1].any()):
                    continue
                k = b[y:y2 + 1, x0:x1]
                dick = [float(np.median([(np.argmin(z) if not z.all() else len(z)) for z in s])) for s in (k, k[:, ::-1], k.T, k.T[:, ::-1])]
                if sorted(dick)[2] > 1.35 * f:  # dünner Rahmen an mindestens drei Seiten, sonst fetter Buchstabe
                    continue
                m = max(4, int(w * 0.22))
                roh.append((x0, y, x1, y2, float(b[y + m:y2 - m + 1, x0 + m:x1 - m].mean()) if hoehe > 2 * m + 2 else 0.0))
    roh.sort(key=lambda r: -(r[2] - r[0]))
    aus: list[tuple] = []
    for r in roh:
        x0, y0, x1, y1, _ = r
        if any(abs((q[0] + q[2]) / 2 - (x0 + x1) / 2) < 3.4 * f and abs((q[1] + q[3]) / 2 - (y0 + y1) / 2) < 3.4 * f for q in aus):
            continue
        d = 5  # freistehend: ringsum fast keine Tinte (sonst Tabellenzelle oder Buchstabe)
        ring = [s.mean() for s in (b[max(0, y0 - d - 2):max(0, y0 - d) + 1, x0:x1], b[y1 + d:y1 + d + 3, x0:x1],
                                   b[y0:y1, max(0, x0 - d - 2):max(0, x0 - d) + 1], b[y0:y1, x1 + d:x1 + d + 3]) if s.size]
        if not ring or max(ring) <= 0.45:
            aus.append(r)
    return [(x0 / f, y0 / f, x1 / f, y1 / f, t) for x0, y0, x1, y1, t in aus]


def _kaestchen_fusion(pdf: list[ps.Teil], bild: list[tuple]) -> list[tuple[float, float, float, float, bool | None]]:
    """Ein Kästchen je Ort; Zustand None, wenn sich die Messungen widersprechen oder das Bild unsicher ist."""
    orte: list[list] = []
    quellen = [("pdf", t.x0, t.y0, t.x1, t.y1, bool(t.kaestchen)) for t in pdf]
    quellen += [("bild", *k[:4], True if k[4] > 0.15 else False if k[4] < 0.03 else None) for k in bild]
    for q, x0, y0, x1, y1, an in quellen:
        for o in orte:
            if abs((o[0] + o[2]) / 2 - (x0 + x1) / 2) < 4 and abs((o[1] + o[3]) / 2 - (y0 + y1) / 2) < 4:
                o[4].append((q, an))
                break
        else:
            orte.append([x0, y0, x1, y1, [(q, an)]])
    aus = []
    for x0, y0, x1, y1, belege in orte:
        p, g = {a for q, a in belege if q == "pdf"}, {a for q, a in belege if q == "bild"}
        if None in g or len(p) > 1 or len(g) > 1 or (p and g and p != g):
            zustand = None
        else:
            zustand = next(iter(p or g))
        aus.append((x0, y0, x1, y1, zustand))
    return aus


def _woerter(grau, dpi: int, orte: list[tuple]) -> list[tuple]:
    """(x0, y0, x1, y1 in pt, Wort, Vertrauen 0–100); die Kästchen sind vorher geweißt."""
    f = dpi / 72
    h = grau.copy()
    rand = int(1.2 * f)
    for x0, y0, x1, y1, _ in orte:
        h[max(0, int(y0 * f) - rand):int(y1 * f) + rand, max(0, int(x0 * f) - rand):int(x1 * f) + rand] = 255
    pgm = b"P5\n%d %d\n255\n" % (h.shape[1], h.shape[0]) + h.tobytes()
    lauf = subprocess.run(["tesseract", "stdin", "stdout", "-l", "deu", "--dpi", str(dpi), "--psm", "4", "-c", "preserve_interword_spaces=1", "tsv"],
                          input=pgm, capture_output=True, timeout=ZEITGRENZE, env={**os.environ, "OMP_THREAD_LIMIT": "1"})
    lauf.check_returncode()
    aus = []
    for zeile in lauf.stdout.decode("utf-8", "replace").splitlines()[1:]:
        s = zeile.split("\t")
        if len(s) == 12 and s[0] == "5" and s[11].strip():
            x, y, b, hoehe = map(int, s[6:10])
            aus.append((x / f, y / f, (x + b) / f, (y + hoehe) / f, s[11], float(s[10])))
    return aus
