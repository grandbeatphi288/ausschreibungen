"""Zuordnung einer Bekanntmachung zu Kategorien und Ableitung der Auftragsart (Phase 9).

Kategorien (``kategorisieren``), in dieser Reihenfolge:

1. Jeder CPV-Code (Haupt-CPV zuerst) ergibt die Kategorie seines längsten passenden Präfixes; ein
   reiner Abteilungscode (``xx000000``) zählt nur als Haupt-CPV (Pauschallisten der Übernahmen).
2. Stichwörter ergeben weitere Kategorien. Trägt schon ein CPV-Code eine Unterkategorie, zählen nur
   Stichwörter im Titel und nur innerhalb derselben Oberkategorien; sonst der Titel und, nur wenn
   er nichts ergibt, der Leistungstext (``importer/leistung.py``; die ersten drei Kategorien). Bei
   einem groben CPV-Code wie ``45000000`` zählen Treffer innerhalb seiner Oberkategorie; gibt es nur
   fachfremde Treffer, gilt der Code als Pauschalangabe und entfällt. Ohne CPV-Code ohne
   Einschränkung. Ist ein gefundenes Stichwort Teil eines längeren gefundenen Stichworts („möbel“ in
   „büromöbel“), zählt nur das längere.
3. Der Volltext zählt nicht (Entscheidung 10.11.2026, Leistungstext statt Volltext).
4. Schwache Stichwörter (``~neubau``) zählen nur, wenn sonst keine Unterkategorie gefunden wurde
   (Stichprobe: „Neubau der Radwegebrücke“ ist kein Hochbau).
   Eine Oberkategorie entfällt, wenn eine ihrer Unterkategorien zugeordnet ist; höchstens fünf
   Kategorien (in der Reihenfolge CPV, Titel, Leistungstext).
5. Ganz ohne Treffer: ``nicht-zugeordnet``.

Auftragsart (``auftragsart_ableiten``, keine Kategorie): Ein Wert der Quelle bleibt. Sonst VOB →
Bauleistung, dann die CPV-Abteilung des Haupt-CPV (45 Bau, 50–98 Dienstleistung, sonst Lieferung),
dann Wörter im Titel, zuletzt die CPV-Abteilung der ersten zugeordneten Kategorie.
"""

from __future__ import annotations

import re
from collections.abc import Iterable

from ausschreibungen.categories.katalog import NICHT_ZUGEORDNET, Katalog
from ausschreibungen.model.eforms import auftragsart_aus_cpv

LEERRAUM = re.compile(r"\s+")
ADRESSEN = re.compile(r"\S+@\S+|https?://\S+|www\.\S+")
STICHWORT_HOECHSTENS = 3  # ohne Unterkategorie aus dem CPV-Code: die ersten drei Stichwort-Kategorien
HOECHSTENS = 5  # Kategorien je Bekanntmachung
TITEL_BAU = ("bauarbeiten", "bauleistung", "neubau", "umbau", "sanierung", "rückbau", "abbruch", "erneuerung der", "instandsetzung der", "ausbau der", "erschließung")
TITEL_LIEFERUNG = ("lieferung", "beschaffung", "kauf von", "ankauf", "leasing")
TITEL_DIENST = ("dienstleistung", "leistungen", "beratung", "wartung", "reinigung", "betrieb", "planung", "gutachten", "pflege", "beförderung", "schulung")


def _norm(texte: Iterable[str | None]) -> str:
    return LEERRAUM.sub(" ", " ".join(t for t in texte if t)).lower()


def stichwort_treffer(katalog: Katalog, text: str, schwach: set[str] | None = None) -> list[str]:
    """Kategorien der Stichwörter in ``text`` (klein, normalisiert); ein Stichwort, das in einem
    längeren gefundenen Stichwort steckt, zählt nicht. ``schwach`` sammelt Kategorien, die hier nur
    über schwache Stichwörter (``~wort``) gefunden wurden."""
    if not text:
        return []
    gefunden = [w for w in katalog.stichwoerter if w in text]
    gefunden = [w for w in gefunden if not any(w != l and w in l for l in gefunden)]
    gefunden.sort(key=text.find)
    if schwach is not None:
        stark = {katalog.stichwoerter[w] for w in gefunden if w not in katalog.schwache_stichwoerter}
        schwach |= {katalog.stichwoerter[w] for w in gefunden if w in katalog.schwache_stichwoerter} - stark
    return [katalog.stichwoerter[w] for w in gefunden]


def kategorisieren(
    katalog: Katalog,
    cpv_codes: Iterable[str] = (),
    titel: str | None = None,
    leistungstext: str | None = None,
    pauschal_cpv: bool = False,
) -> list[str]:
    """``pauschal_cpv``: die CPV-Codes sind eine Pauschalangabe (Übernahmen aus service.bund.de,
    ``ist_uebernahme``); dann verdrängen fachfremde Stichwörter einen groben Code."""
    treffer: list[str] = []
    for nr, code in enumerate(cpv_codes):
        ziffern = code.split("-", 1)[0].strip()
        if nr > 0 and ziffern[2:8] == "000000":
            # Reine Abteilungscodes als Zusatz-CPV sind eine Pauschalliste, keine Angabe zur Leistung
            # (Übernahmen aus service.bund.de: „45000000, 43000000, 44000000, 71…“ bei jedem Bauauftrag)
            continue
        k = katalog.fuer_cpv(code)
        if k:
            treffer.append(k)
    aus_cpv = set(treffer)
    schwach: set[str] = set()
    if any(katalog.kategorien[k].eltern for k in treffer):
        # Der CPV-Code trägt schon eine Unterkategorie: Stichwörter nur aus dem Titel und nur innerhalb
        # derselben Oberkategorien (Probe 10.11.2026: Beschreibungen brachten fachfremde Kategorien,
        # z. B. „Fahrräder“ bei einem Leitsystem, „Hochbau“ bei Planungsleistungen)
        ober = {katalog.oberkategorie(k) for k in treffer}
        treffer += [k for k in stichwort_treffer(katalog, _norm([titel]), schwach) if katalog.oberkategorie(k) in ober]
    else:
        # Nur grober CPV-Code (z. B. 45000000): Stichwörter innerhalb seiner Oberkategorie; ohne CPV frei
        ober = {katalog.oberkategorie(k) for k in treffer}
        # Titel vor Leistungstext: der Leistungstext nur, wenn der Titel nichts ergibt. Der Volltext zählt
        # nicht mehr (Entscheidung 10.11.2026: Behördennamen, Adressen und Standardtexte darin brachten
        # die meisten Fehlzuordnungen der Stichproben); ohne E-Mail-Adressen und Links
        leistung = ADRESSEN.sub(" ", leistungstext or "")
        s_titel, s_leistung = set(), set()
        w_titel = stichwort_treffer(katalog, _norm([titel]), s_titel)
        w_leistung = stichwort_treffer(katalog, _norm([leistung]), s_leistung)
        woerter, schwach = (w_titel, s_titel) if w_titel else (w_leistung, s_leistung)
        innen = [k for k in woerter if katalog.oberkategorie(k) in ober]
        if ober and not innen and w_titel:
            # Titel nur fachfremd (z. B. „~neubau“ bei „…-Neubau – ELT-Planung“, CPV 71300000): der
            # Leistungstext darf die Unterkategorie innerhalb der CPV-Oberkategorie liefern
            innen = [k for k in w_leistung if katalog.oberkategorie(k) in ober]
            if innen:
                schwach = s_leistung
        if ober and innen:
            # grober Code (z. B. 45000000) und passende Stichwörter: nur diese („Schieberkappen“ bleibt Tiefbau)
            woerter = innen
        elif ober and woerter and pauschal_cpv:
            # nur fachfremde Stichwörter bei einer Übernahme: der grobe Code ist eine Pauschalangabe
            # (Übernahme „Einlass- und Kontrolldienste“ mit CPV 50000000 Reparatur/Wartung) und entfällt
            treffer = []
        elif ober:
            # eigener grober Code des Auftraggebers (z. B. 71000000 bei einer Radweg-Planung): bleibt,
            # fachfremde Stichwörter zählen nicht
            woerter = []
        treffer += woerter[:STICHWORT_HOECHSTENS]
    eindeutig = list(dict.fromkeys(treffer))
    nur_schwach = schwach - aus_cpv
    if any(katalog.kategorien[k].eltern and k not in nur_schwach for k in eindeutig):
        # schwache Stichwörter („~neubau“) zählen nur, wenn sonst keine Unterkategorie gefunden wurde
        eindeutig = [k for k in eindeutig if k not in nur_schwach]
    mit_unterkategorie = {katalog.kategorien[k].eltern for k in eindeutig if katalog.kategorien[k].eltern}
    ergebnis = [k for k in eindeutig if k not in mit_unterkategorie]
    return ergebnis[:HOECHSTENS] or [NICHT_ZUGEORDNET]


def auftragsart_ableiten(
    auftragsart: str | None,
    vergabeordnung: str | None,
    cpv_codes: list[str] | None,
    titel: str | None,
    kategorien: list[str] | None = None,
    katalog: Katalog | None = None,
) -> str:
    """Wert der Quelle, sonst VOB, CPV-Abteilung, Titelwörter und zuletzt die CPV-Abteilung der
    ersten zugeordneten Kategorie (Stichprobe 10.11.2026: „Beschaffung eines Kommunalschleppers“,
    „Bodenbelagsarbeiten“ ohne CPV)."""
    if auftragsart and auftragsart != "unbekannt":
        return auftragsart
    if vergabeordnung in ("VOB/A", "VOB/A-EU"):
        return "bauleistung"
    if cpv_codes:
        art = auftragsart_aus_cpv(cpv_codes[0])
        if art != "unbekannt":
            return art
    t = _norm([titel])
    for woerter, art in ((TITEL_BAU, "bauleistung"), (TITEL_LIEFERUNG, "lieferung"), (TITEL_DIENST, "dienstleistung")):
        if any(w in t for w in woerter):
            return art
    if katalog is not None:
        for k in kategorien or []:
            ober = katalog.kategorien.get(katalog.oberkategorie(k)) if k in katalog.kategorien else None
            if ober is not None and ober.cpv:
                return auftragsart_aus_cpv(ober.cpv[0] + "000000")
    return "unbekannt"


def ist_uebernahme(quelle: str, quell_id: str) -> bool:
    """Übernahme des Datenservice aus service.bund.de (numerische Notice-ID, wie in der Validierung)."""
    return quelle == "doe" and quell_id.isdigit()


def fuer_modell(katalog: Katalog, modell) -> tuple[list[str], str]:
    """(Kategorien, Auftragsart) für ein ``Bekanntmachung``-Modell."""
    kategorien = kategorisieren(katalog, modell.cpv_codes, modell.titel, modell.leistungstext, ist_uebernahme(modell.quelle, modell.quell_id))
    return kategorien, auftragsart_ableiten(modell.auftragsart, modell.vergabeordnung, modell.cpv_codes, modell.titel, kategorien, katalog)
