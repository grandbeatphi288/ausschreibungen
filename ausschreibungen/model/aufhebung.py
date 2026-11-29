"""Aufhebung: das Verfahren endete ganz oder für einzelne Lose ohne Zuschlag (Entscheidung des Nutzers, 29.11.2026).

Das Datenmodell kennt vier Arten (eForms: Planung, Wettbewerb, Änderung, Ergebnis). Eine Aufhebung ist dort ein Ergebnis ohne
Zuschlag und steht deshalb als Vergabebekanntmachung in der Datenbank; manche Quellen führen sie als Auftragsbekanntmachung. Damit
Aufhebungen nicht als vergebene Aufträge zählen, tragen sie ein eigenes Merkmal. Die Art bleibt, wie die Quelle sie liefert.

``ableiten`` liefert (Umfang, Herkunft); die erste Stufe mit Beleg entscheidet, ohne Beleg (None, None), es wird nicht geraten:

1. ``quelle``  Ergebnis je Los im eForms-XML (BT-142 ``clos-nw`` gegen ``selec-w``), vom Parser (Feld ``aufhebung``)
2. ``eforms``  dieselbe Angabe im Text der eForms-Ansichten („Es wurde kein Wettbewerbsgewinner ermittelt, und der Wettbewerb ist
               abgeschlossen“ je Los); ein leeres Kästchen davor („[ ] Es wurde kein …“) ist nur die Vorlage des Formulars
3. ``titel``   der Titel nennt die Aufhebung selbst („Aufhebung: …“, „… (Aufhebung)“, „[AUFGEHOBEN] …“, „Verfahrenseinstellung …“)
4. ``kopf``    das Dokument beginnt als „Information über (die) Aufhebung“ bzw. „Einstellung des Vergabeverfahrens“
5. ``text``    „… gibt bekannt, dass die Ausschreibung „…“ aufgehoben wurde“; an der Stelle des Unternehmens steht „Ausschreibung
               wurde aufgehoben“

Bewusst nicht ausgewertet: Aufhebungen irgendwo im Text. Meist sind es Klauseln („behält sich die Aufhebung vor“), frühere
Verfahren („nachdem das Verfahren aufgehoben wurde“) oder Sätze zu anderen Losen (Probe am Bestand, 29.11.2026).
"""

from __future__ import annotations

import re

UMFANG = ("ganz", "teilweise")
TEXTGRENZE = 200_000

OHNE_GEWINNER = re.compile(r"(?<!\[ \] )(?<!\[ \]\n)(?<!☐ )(?<!☐\n)\bEs wurde kein (?:Wettbewerbsg|G)ewinner ermittelt", re.I)
MIT_GEWINNER = re.compile(r"(?<!\[ \] )(?<!\[ \]\n)(?<!☐ )(?<!☐\n)\bEs wurde mindestens ein (?:Wettbewerbsg|G)ewinner ermittelt", re.I)
TITEL = re.compile(
    r"^\W*(?:Aufhebung|Aufgehoben|Verfahrenseinstellung|Einstellung (?:des|eines) (?:Vergabe)?verfahrens)\b"
    r"|^\W*(?:Information|Entscheidung|Bekanntmachung) (?:über |zur )?(?:die |eine |der )?(?:Aufhebung|Einstellung)\b"
    r"|(?<!nach )\bAufhebung\W*$|[-–/_]\s*Aufhebung\b|\bLink zur Aufhebung\b|[(\[]\s*(?:Aufhebung|aufgehoben)\s*[)\]]|\baufgehoben\W*$",
    re.I,
)
KOPF = re.compile(r"(?:^|\n|\s{2})\W*(?:Information über (?:die |eine )?(?:Aufhebung|Einstellung)|Einstellung (?:des|eines) Vergabeverfahrens)\b", re.I)
TEXT = re.compile(
    r"\b(?:dass|daß) (?:die|das|der) (?:Ausschreibung|Verfahren|Vergabeverfahren|Teilnahmewettbewerb)\b[^.]{0,20}(?:[„\"“].{0,400}?[“\"”].{0,160}?)?\baufgehoben (?:wurde|worden ist|ist)\b"
    r"|(?:Beauftragtes Unternehmen|Auftragsvergabe an|Auftragnehmer)\s*:\s*Ausschreibung (?:wurde )?aufgehoben",
    re.I | re.S,
)
BEKANNT = re.compile(r"gib(?:t|en)?\b[^.]{0,60}bekannt|geben\s+(?:wir\s+)?bekannt|teil(?:t|en)\b[^.]{0,40}\bmit\b|bekannt\s*gegeben", re.I)


def ableiten(angabe: str | None, titel: str | None, volltext: str | None) -> tuple[str | None, str | None]:
    """(Umfang ``ganz``/``teilweise`` oder None, Herkunft)."""
    if angabe:
        return angabe, "quelle"
    text = (volltext or "")[:TEXTGRENZE]
    if OHNE_GEWINNER.search(text):
        return ("teilweise" if MIT_GEWINNER.search(text) else "ganz"), "eforms"
    if TITEL.search(titel or ""):
        return "ganz", "titel"
    if KOPF.search(text[:300]):
        return "ganz", "kopf"
    m = TEXT.search(text)
    if m and (m.group(0).lower().startswith(("beauftragt", "auftrags", "auftragn")) or BEKANNT.search(text[max(0, m.start() - 160): m.start()])):
        return "ganz", "text"
    return None, None


def aus_ergebniscodes(codes: list[str]) -> str | None:
    """Umfang aus den Ergebniscodes der Lose (eForms BT-142: ``selec-w`` Gewinner, ``clos-nw`` ohne Gewinner beendet, ``open-nw``
    noch offen): ``ganz``, wenn jedes Los ohne Gewinner endete, ``teilweise``, wenn nur einige."""
    ohne = codes.count("clos-nw")
    if not ohne:
        return None
    return "ganz" if ohne == len(codes) else "teilweise"
