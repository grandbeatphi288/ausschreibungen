"""Leistungstext: die Beschreibung der geforderten Leistung, getrennt vom übrigen Bekanntmachungstext
(Entscheidung 10.11.2026; GOAL.md Abschnitt 7). Grundlage der Kategorien (Abschnitt 9) und später der
Extraktion fehlender Felder; der Volltext bleibt für Suche und Anzeige.

Herkunft (``leistungstext_quelle``):

* ``pdf``: Abschnitt des Bekanntmachungs-PDFs (Befund an 2.010 PDFs vom 10.11.2026):

  - VHB-/VOB-Formular: „f) Art und Umfang der Leistung, ggf. aufgeteilt nach Losen“ bis „g)“
  - UVgO-Formular (subreport): „d) Art, Umfang sowie Ort der Leistung …“ bis „e)“
  - nummerierte Formulare: „5. Art und Umfang der Leistung …“ bis zum nächsten Punkt
  - cosinex (dtvp): „Art und Umfang der Leistung“, „Art der Leistung“, „Umfang der Leistung“ mit dem
    Wert in derselben oder den folgenden Zeilen, bis „Zeitraum der Leistungserbringung“,
    „Leistungsort“, „Erfüllungsorte“, „Haupterfüllungsort“ …
  - eForms-PDF (TED-Layout): „Beschreibung: …“ bis „Kennung des Verfahrens“ bzw. zum nächsten Punkt

  Formular-PDFs, deren Feldwerte pypdf ans Ende stellt (RIB, VHB 121 als Formular), ergeben hier nur
  Feldbeschriftungen und damit keinen Leistungstext.
* ``beschreibung``: Kurz- und Langbeschreibung der Quelle (eForms-Beschreibung von Verfahren und Losen,
  „Art und Umfang der Leistung“ der HTML-Formulare, „Kurzbeschreibung der Leistung“ bei RIB).

Ein PDF-Abschnitt geht der Beschreibung vor, weil er die amtliche Bekanntmachung wiedergibt; unter 30
Zeichen gilt er als nicht gefunden.
"""

from __future__ import annotations

import re

MIN_ZEICHEN = 30
# Obergrenze (26.11.2026 von 6.000 angehoben: 902 Leistungstexte endeten mitten im Wort, Beschreibungen der Quellen
# bis 17.394 Zeichen); länger wird an einer Absatz-, Zeilen- oder Satzgrenze gekürzt und mit „ […]“ markiert
MAX_ZEICHEN = 20000
GEKUERZT = " […]"


def kuerzen(text: str, grenze: int = MAX_ZEICHEN) -> str:
    """``text`` unverändert bis ``grenze`` Zeichen; sonst bis zur letzten Absatz-, Zeilen- oder Satzgrenze in
    der zweiten Hälfte (ersatzweise Wortgrenze), mit ``GEKUERZT`` am Ende; höchstens ``grenze`` Zeichen."""
    if len(text) <= grenze:
        return text
    stueck = text[: grenze - len(GEKUERZT)]
    for muster in (r"\n\s*\n", r"\n", r"[.!?;:](?=\s)", r"\s"):
        enden = [m.end() for m in re.finditer(muster, stueck)]
        if enden and enden[-1] >= len(stueck) // 2:
            return stueck[: enden[-1]].rstrip() + GEKUERZT
    return stueck.rstrip() + GEKUERZT

_ANFANG = re.compile(
    r"^\s*(?P<kopf>(?:[a-z]\)\s*|\d+\.\s*(?:[a-z]\)\s*)?)?)"
    r"(?P<label>Art und Umfang der Leistung(?: sowie Ort der Leistungserbringung)?|Art,? (?:und )?Umfang sowie Ort der Leistung|"
    r"Art der Leistung|Umfang der Leistung|Beschreibung der Leistung|Beschreibung der Beschaffung|Beschreibung)"
    r"(?P<rest>.*)$",
    re.IGNORECASE,
)
# Ende eines Abschnitts: eine bekannte Überschrift; bei Formularen mit Buchstaben bzw. Nummern auch der
# nächste Buchstabe bzw. die nächste Nummer (nicht bei cosinex: dort stehen nummerierte Aufzählungen im Text)
_ENDE_BUCHSTABE = re.compile(r"^\s*[a-z]\)\s")
_ENDE_NUMMER = re.compile(r"^\s*\d+\.\s+[A-ZÄÖÜ]")
_ENDE = re.compile(
    r"^\s*(?:\d+\.\d+(?:\.\d+)*\s+[A-ZÄÖÜ]|"
    r"Zeitraum der|Leistungsort|Erfüllungsort|Haupterfüllungsort|Ausführungsfrist|Ausführungsort|Auftragsvergabe|Orte? der Leistung|"
    r"Verfahrensart|Zusätzliche Angaben|Angaben zu|Kennung des Verfahrens|Interne Kennung|Art des Auftrags|"
    r"Haupteinstufung|Zusätzliche Einstufung|Bedingungen|Nebenangebote|Vergabeunterlagen|Wirtschaftsteilnehmer|"
    r"Bekanntmachungs-ID|Generierungsdatum|Lose\b|Los \d|Fristen|Eignung|Zuschlagskriterien|Teilnahmebedingungen)",
)
# Zeilen ohne Inhalt: Feldbeschriftungen ohne Wert, Seitenköpfe/-füße
_LEER = re.compile(
    r"^\s*(?:Art der Leistung|Umfang der Leistung|Menge und Umfang|Zweck der baulichen Anlage|Zweck des Auftrags|Leistungsbeschreibung|"
    r"©.*Seite \d+ von \d+.*|https://ted\.europa\.eu/\S*\s+Page \d+/\d+|Seite \d+ von \d+)\s*:?\s*$",
    re.IGNORECASE,
)
_FORMULARKOPF_REST = re.compile(r"^\s*(?:,|\(|ggf\.|sowie|:)", re.IGNORECASE)
# angehängter Ort im Formular des Datenservice: „…; Orte der Leistungserbringung: Offizielle Bezeichnung: …“
_ORT_ANHANG = re.compile(r";\s*(?:Orte? der Leistungserbringung|Ort\(e\) der (?:Leistungserbringung|Ausführung)|Erfüllungsort)\s*:.*$", re.IGNORECASE | re.DOTALL)
# Beschreibung, die ein ganzes nationales Formular wiedergibt („a) Zur Angebotsabgabe auffordernde Stelle …“)
_FORMULAR_A = re.compile(r"^\s*a\)\s", re.MULTILINE)
_FORMULAR_B = re.compile(r"^\s*b\)\s", re.MULTILINE)
# nummerierte Fassung („1. Zur Angebotsabgabe auffordernde Stelle …“), nur mit dieser Überschrift, damit
# gewöhnliche Aufzählungen in Beschreibungen nicht als Formular gelten
_FORMULAR_NUMMERIERT = re.compile(r"^\s*1[.)]\s+(?:Zur Angebotsabgabe auffordernde Stelle|Allgemeine Informationen:)", re.MULTILINE | re.IGNORECASE)
# Leistung mitten in einer Formularzeile („4. Auftragsgegenstand: CPV-Code: …; Art und Umfang der Leistung: …“)
_INLINE = re.compile(r"Art und Umfang der Leistung:\s*(?P<wert>[^\n]+)", re.IGNORECASE)


def _ist_formular(text: str) -> bool:
    return bool(_FORMULAR_A.search(text) and _FORMULAR_B.search(text) or _FORMULAR_NUMMERIERT.search(text))


def leistung_aus_text(text: str | None) -> str | None:
    """Leistungstext aus einem Bekanntmachungstext (PDF), oder None."""
    if not text:
        return None
    zeilen = text.split("\n")
    teile: list[str] = []
    i = 0
    while i < len(zeilen):
        m = _ANFANG.match(zeilen[i])
        if not m or (m.group("label").lower() == "beschreibung" and (not m.group("rest").lstrip().startswith(":") or _ist_kriterium(zeilen, i))):
            i += 1
            continue
        rest = m.group("rest").strip()
        # Formularkopf („f) Art und Umfang der Leistung, ggf. aufgeteilt nach Losen“): der Rest ist Beschriftung;
        # nach einem Doppelpunkt steht der Wert in derselben Zeile (Formular im Datenservice)
        if (m.group("kopf") or _FORMULARKOPF_REST.match(rest)) and not rest.startswith(":"):
            rest = ""
        rest = rest.lstrip(": ").strip()
        abschnitt = [rest] if rest else []
        kopf = m.group("kopf").strip()
        ende_kopf = _ENDE_BUCHSTABE if kopf.endswith(")") else _ENDE_NUMMER if kopf else None
        i += 1
        while i < len(zeilen) and not _ENDE.match(zeilen[i]) and not (ende_kopf and ende_kopf.match(zeilen[i])):
            zeile = zeilen[i].strip()
            if _ANFANG.match(zeile) and not m.group("kopf"):
                break  # nächstes Feld im cosinex-Layout („Umfang der Leistung …“ nach „Art der Leistung …“)
            if zeile and not _LEER.match(zeile):
                abschnitt.append(zeile)
            i += 1
        stueck = _ORT_ANHANG.sub("", " ".join(abschnitt)).strip()
        if stueck and stueck not in teile:
            teile.append(stueck)
    ergebnis = "\n".join(t for t in teile if not any(t != a and t in a for a in teile))
    ergebnis = re.sub(r"[ \t]+", " ", ergebnis).strip()
    return kuerzen(ergebnis) if len(ergebnis) >= MIN_ZEICHEN else None


def _ist_kriterium(zeilen: list[str], i: int) -> bool:
    """„Beschreibung:“ eines Zuschlags- oder Eignungskriteriums im TED-Layout (vorher „Bezeichnung:“,
    „Art:“ oder „Kriterium:“), nicht der Leistung."""
    for j in range(i - 1, max(-1, i - 4), -1):
        vorher = zeilen[j].strip()
        if vorher:
            return vorher.startswith(("Bezeichnung:", "Art:", "Kriterium", "Gewichtung"))
    return False


def leistung_aus_beschreibung(kurz: str | None, lang: str | None) -> str | None:
    """Kurz- und Langbeschreibung als Leistungstext. Gibt eine Beschreibung ein ganzes nationales
    Formular wieder (Datenservice, Befund 11.11.2026: rund 920 Übernahmen mit „a) Zur Angebotsabgabe
    auffordernde Stelle … d) Art und Umfang der Leistung …“), zählt nur dessen Leistungsabschnitt.
    Wörtlich wiederholte Absätze (eine Losbeschreibung je Los) stehen nur einmal da."""
    teile = []
    for t in (kurz, lang):
        t = (t or "").strip()
        if t and _ist_formular(t):
            inline = _INLINE.search(t)
            t = leistung_aus_text(t) or (_ORT_ANHANG.sub("", inline.group("wert")).strip() if inline else "") or t
        if t:
            teile.append(t)
    absaetze: list[str] = []
    for t in teile:
        for absatz in re.split(r"\n\s*\n", t):
            absatz = absatz.strip()
            if absatz and absatz not in absaetze:
                absaetze.append(absatz)
    absaetze = [a for a in absaetze if not any(a != b and a in b for b in absaetze)]
    text = "\n\n".join(absaetze)
    return kuerzen(text) if text else None


ALTE_GRENZE = 6000


def bestand_nachberechnen(url: str, melden=lambda _: None) -> dict[str, int]:
    """Leistungstexte, die an der alten Grenze (6.000 Zeichen) abgeschnitten wurden, aus Beschreibung bzw.
    PDF-Volltext der Zeile neu berechnen, ohne Neu-Import (26.11.2026). Ersetzt nur, wenn der neue Text den
    alten fortsetzt (ein vom Datenservice übernommener Leistungstext bleibt so unberührt); danach neu
    kategorisieren. Liefert ``geprueft``, ``ersetzt``, ``kategorien_geaendert``."""
    from sqlalchemy import func, select
    from sqlalchemy.orm import Session

    from ausschreibungen.importer.volltext import _neu_kategorisieren
    from ausschreibungen.model import db
    from ausschreibungen.model.tabellen import BekanntmachungZeile as B

    zaehler = {"geprueft": 0, "ersetzt": 0, "kategorien_geaendert": 0}
    engine = db.engine_fuer(url)
    try:
        with Session(engine) as sitzung:
            zeilen = list(sitzung.scalars(select(B).where(func.length(B.leistungstext) == ALTE_GRENZE).order_by(B.id)))
            for zeile in zeilen:
                zaehler["geprueft"] += 1
                pdf = zeile.volltext if zeile.volltext_quelle == "pdf" else None
                text, herkunft = leistungstext_ermitteln(zeile.kurzbeschreibung, zeile.langbeschreibung, pdf)
                if not text or len(text) <= ALTE_GRENZE or not text.startswith(zeile.leistungstext[: ALTE_GRENZE - 200]):
                    continue
                vorher = list(zeile.kategorien or [])
                zeile.leistungstext, zeile.leistungstext_quelle = text, herkunft
                _neu_kategorisieren(zeile)
                zaehler["ersetzt"] += 1
                zaehler["kategorien_geaendert"] += list(zeile.kategorien or []) != vorher
            sitzung.commit()
            melden(f"  {zaehler['geprueft']} Leistungstexte mit {ALTE_GRENZE} Zeichen geprüft")
    finally:
        engine.dispose()
    return zaehler


def leistungstext_ermitteln(kurz: str | None, lang: str | None, pdf_text: str | None) -> tuple[str | None, str | None]:
    """(Leistungstext, Herkunft): PDF-Abschnitt vor Beschreibung der Quelle."""
    aus_pdf = leistung_aus_text(pdf_text)
    if aus_pdf:
        return aus_pdf, "pdf"
    aus_beschreibung = leistung_aus_beschreibung(kurz, lang)
    if aus_beschreibung:
        return aus_beschreibung, "beschreibung"
    return None, None
