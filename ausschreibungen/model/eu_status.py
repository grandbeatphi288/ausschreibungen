"""EU-Status einer Bekanntmachung: EU-weit (oberhalb der Schwelle) oder national.

Nur wenige Quellen nennen den Status. ``ableiten`` bestimmt ihn aus dem, was rechtlich nur auf einer der
beiden Ebenen vorkommt, in dieser Reihenfolge (die erste eindeutige Stufe entscheidet):

1. ``quelle``      Kennzeichen der Quelle (Feld ``eu``)
2. ``ted``         TED-Nummer
3. ``ordnung``     EU-Vergabeordnung (VgV, VOB/A-EU, SektVO, KonzVgV, VSVgV)
4. ``verfahren``   Verfahrensart: „Öffentliche/Beschränkte Ausschreibung“, „Freihändige Vergabe“,
                   „Verhandlungsvergabe“ und „Direktauftrag“ gibt es nur national, „Offenes/Nichtoffenes Verfahren“,
                   „Verhandlungsverfahren“, „Wettbewerblicher Dialog“, „Innovationspartnerschaft“ nur EU-weit
5. ``ordnung``     nationale Vergabeordnung (UVgO, VOL/A, VOB/A); nach der Verfahrensart, weil „VOB/A“ auch
                   bei EU-Vergaben (Abschnitt 2) oft ohne den Zusatz „EU“ genannt wird
6. ``text``        im Text beschriftete Verfahrensart („Vergabeart: …“), sonst Rechtsgrundlagen, sonst eine nationale
                   Verfahrensart irgendwo im Text, wenn nichts auf EU hindeutet

Eine EU-Verfahrensart gilt nicht, wenn UVgO oder VOL/A genannt ist oder der Text
ausdrücklich eine nationale Verfahrensart nennt; umgekehrt gilt eine nationale nicht, wenn der Text ausdrücklich
(beschriftet) nur eine EU-Verfahrensart nennt. Das Vergabeverfahren nach § 75a GO NRW ist national, auch wenn es
„(Dynamisch –) Offenes Verfahren“ heißt. Bloßes „VOB/A“ ist kein Beleg für national, wenn der Text EU-weit ergibt oder
die Art ein EU-Formular ist (cosinex „Vergabebekanntmachung“: 2.311 von 2.370 mit EU-Verfahren im Text, 29.11.2026).
Nennt eine Stufe beides, entscheidet sie nicht. Allgemeine Wörter (GWB, Vergabekammer, TED) genügen nicht: sie
stehen auch in nationalen Bekanntmachungen. Ohne Beleg bleibt der Status offen (None); es wird nicht geraten.
"""

from __future__ import annotations

import re

EU_VERGABEORDNUNGEN = frozenset({"VgV", "VOB/A-EU", "SektVO", "KonzVgV", "VSVgV"})
NATIONALE_VERGABEORDNUNGEN = frozenset({"UVgO", "VOL/A", "VOB/A"})
TEXTGRENZE = 60_000

_VERFAHREN_NATIONAL = (
    r"(?:öffentlich|beschränkt)e[nrsm]?\s+ausschreibung|freihändige[nrsm]?\s+vergabe|verhandlungs-?vergabe|"
    r"direktauftrag|direktkauf|direktvergabe"
)
_VERFAHREN_EU = (
    r"\boffene[nrsm]?\s+verfahren|\bnicht[\s-]?offene[nrsm]?\s+verfahren|verhandlungsverfahren|"
    r"wettbewerbliche[nrsm]?\s+dialog|innovationspartnerschaft"
)
VERFAHREN_NATIONAL = re.compile(_VERFAHREN_NATIONAL + r"|nicht\s?förmlich|^freih|^beschränkt\b|^de-(?:comp|restricted|open|neg)|^ex[\s-]?(?:post|ante)\s+veröffentlichung", re.I)
EU_ZUSATZ = re.compile(r"\bEU-?weit|europaweit|\bEU-?(?:Vergabe|Ausschreibung|Verfahren)\b", re.I)  # „Öffentliche Ausschreibung EU-Vergabe“
VERFAHREN_EU = re.compile(_VERFAHREN_EU, re.I)
TEXT_NATIONAL = re.compile(_VERFAHREN_NATIONAL, re.I)
TEXT_EU = re.compile(_VERFAHREN_EU, re.I)

# „Verfahrensart: …“, „b) Vergabeverfahren Öffentliche Ausschreibung, VOB/A“, „gewähltes Vergabeverfahren: …“
BESCHRIFTET = re.compile(r"(?:verfahrensart|vergabeart|vergabeverfahren|art\s+der\s+vergabe|art\s+des\s+verfahrens)\s*:?(?=\s)(.{1,70})", re.I)

# Unterschwellenverfahren in NRW (seit 2026) mit EU-Wortlaut; „Dynamisches Beschaffungssystem“ ist dagegen EU-weit
VERFAHREN_75A = re.compile(r"^dynamisch\s*[-–]|unterschwell", re.I)
TEXT_75A = re.compile(r"(?:nach|gemäß|gem\.|auf\s+Grundlage\s+(?:von|des)|i\.?\s?S\.?\s?d\.?)\s+§+\s*75\s?a\s+(?:Abs(?:atz|\.)?\s*\d\s+)?(?:der\s+)?(?:GO\b|Gemeindeordnung)", re.I)
# Formulare, die es nur EU-weit gibt; die Auftragsänderung sagt nichts (bleibt ohne Beleg offen)
FORMULAR_EU = re.compile(r"^(?:Vergabebekanntmachung$|Bekanntmachung vergebener Aufträge|Vorinformation zur Verkürzung der Frist)", re.I)
# VHB-Formblatt 121 „Bekanntmachung Öffentliche Ausschreibung“ (§ 12 VOB/A), nur national; EU-weit gilt 123
FORMBLATT_121 = re.compile(r"^\W*121\s*[-–]?\s*\(?Bekanntmachung\s+Öffentliche\s+Ausschreibung", re.I)
FORMULAR_OFFEN = re.compile(r"^Bekanntmachung einer Auftragsänderung", re.I)

BELEG_NATIONAL = re.compile(
    r"§\s*(?:19\s*(?:\(\s*5\s*\)|Abs(?:atz|\.)?\s*5)|20\s*(?:\(\s*[34]\s*\)|Abs(?:atz|\.)?\s*[34]))(?:\s*(?:Satz|S\.|Nr\.)\s*\d+)?,?\s*(?:der\s+)?VOB"
    r"|VOB\s*[/_]?\s*A,?\s*(?:§\s*)?(?:19\s*Abs\.?\s*5|20\s*Abs\.?\s*[34])"
    r"|§\s*\d+[a-z]?\s*(?:\(\s*\d\s*\)|Abs(?:atz|\.)?\s*\d)?\s*(?:der\s+)?UVgO"
    r"|(?:nach|gemäß|gem\.)\s+(?:der\s+)?(?:UVgO|VOL\s*/\s*A|Unterschwellenvergabeordnung)"
    r"|§\s*9\s+Abs(?:atz|\.)?\s*2\s+der\s+Schleswig-Holsteinischen\s+Vergabeverordnung"
    r"|unterhalb\s+(?:der|des)\s+(?:gültigen\s+|jeweiligen\s+)?(?:EU\s*[-–]?\s*)?Schwellenwert"
    r"|nationale\s+(?:Ausschreibung|Bekanntmachung|Vergabe)\b",
    re.I,
)
BELEG_EU = re.compile(
    r"§\s*\d+[a-z]?\s*EU\b|VOB\s*/\s*A\s*[-–]?\s*\(?EU\b|\bEU\s*[-–]?\s*VOB\s*/\s*A"
    r"|§\s*\d+\s*(?:\(\s*\d\s*\)|Abs(?:atz|\.)?\s*\d)?\s*VgV\b|(?:nach|gemäß|gem\.)\s+(?:der\s+)?(?:VgV|SektVO|KonzVgV|VSVgV)\b"
    r"|Bekanntmachung\s+im\s+(?:Supplement\s+zum\s+)?Amtsblatt\s+der\s+Europ"
    r"|\b(?:EU-?weite[nrsm]?|europaweite[nrsm]?)\s+(?:\w+\s+)?(?:Ausschreibung|Vergabe|Bekanntmachung|Verfahren)"
    r"|oberhalb\s+(?:der|des)\s+(?:EU\s*[-–]?\s*)?Schwellenwert",
    re.I,
)


def _eindeutig(eu: bool, national: bool) -> bool | None:
    """True/False, wenn genau eine Seite belegt ist."""
    return eu if eu != national else None


def aus_verfahrensart(verfahrensart: str | None) -> bool | None:
    if not verfahrensart:
        return None
    if VERFAHREN_75A.search(verfahrensart):
        return False
    eu = bool(VERFAHREN_EU.search(verfahrensart) or EU_ZUSATZ.search(verfahrensart))
    return _eindeutig(eu, bool(VERFAHREN_NATIONAL.search(verfahrensart)))


def _beschriftet(text: str) -> tuple[bool, bool]:
    """(EU, national) aus den beschrifteten Verfahrensarten eines Textes mit einfachen Leerzeichen."""
    stellen = [m.group(1) for m in BESCHRIFTET.finditer(text)]
    return any(TEXT_EU.search(s) or EU_ZUSATZ.search(s) for s in stellen), any(TEXT_NATIONAL.search(s) for s in stellen)


def _glatt(text: str) -> str:
    return " ".join(text[:TEXTGRENZE].split())


def aus_text(text: str | None) -> bool | None:
    """Beschriftete Verfahrensart, sonst Rechtsgrundlagen, sonst die genannte Verfahrensart ohne Beschriftung
    (nur national, EU-Begriffe dürfen dann nirgends stehen); bei Widersprüchen bleibt es offen."""
    if not text:
        return None
    text = _glatt(text)
    verfahren_eu, verfahren_national = _beschriftet(text)
    if verfahren_eu and verfahren_national:
        return None
    verfahren = _eindeutig(verfahren_eu, verfahren_national)
    beleg_eu, beleg_national = bool(BELEG_EU.search(text)), bool(BELEG_NATIONAL.search(text))
    if verfahren is False and beleg_eu and not beleg_national:
        return None
    if verfahren is not None:
        return verfahren
    if beleg_eu or beleg_national:
        return _eindeutig(beleg_eu, beleg_national)
    if TEXT_NATIONAL.search(text) and not TEXT_EU.search(text) and not EU_ZUSATZ.search(text):
        return False
    return None


def ableiten(
    eu: bool | None,
    ted_nummer: str | None,
    vergabeordnung: str | None,
    verfahrensart: str | None,
    texte: tuple[str | None, ...] = (),
) -> tuple[bool | None, str | None]:
    """(EU-weit?, Herkunft des Status); (None, None) ohne Beleg."""
    if eu is not None:
        return eu, "quelle"
    if ted_nummer:
        return True, "ted"
    if any(t and FORMBLATT_121.search(t) for t in texte):
        return False, "text"  # Kyffhäuserkreis: Liste „(VOB/A EU)“, veröffentlicht ist das nationale Formblatt
    if vergabeordnung in EU_VERGABEORDNUNGEN:
        return True, "ordnung"
    art = aus_verfahrensart(verfahrensart)
    if art and vergabeordnung in ("UVgO", "VOL/A"):
        return False, "ordnung"  # Bahn: „Verhandlungsverfahren ohne ÖT“ nach UVgO
    text = _glatt(" ".join(t for t in texte if t))
    if art and TEXT_75A.search(text):
        return False, "text"
    if art is False and VERFAHREN_75A.search(verfahrensart):
        return False, "verfahren"
    if art is False and vergabeordnung is None and not TEXT_75A.search(text) and _beschriftet(text) == (True, False):
        return True, "text"  # Leuna, Iserlohn: Liste „Öffentliche Ausschreibung“, im PDF „Offenes Verfahren gemäß VgV“
    if art and _beschriftet(text) == (False, True):
        return False, "text"  # Datenservice: Code „Nichtoffenes Verfahren“, im Text „Beschränkte Ausschreibung, UVgO“
    if art is not None:
        return art, "verfahren"
    if vergabeordnung == "VOB/A":
        status = aus_text(text)
        if status:
            return True, "text"
        if verfahrensart and status is None:
            if FORMULAR_EU.search(verfahrensart):
                return True, "verfahren"
            if FORMULAR_OFFEN.search(verfahrensart):
                return None, None
    if vergabeordnung in NATIONALE_VERGABEORDNUNGEN:
        return False, "ordnung"
    status = aus_text(text)
    return status, ("text" if status is not None else None)
