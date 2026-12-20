"""Ausschreibungen ohne Frist (19.12.2026): richtig einstufen und die Frist aus dem Volltext lesen.

Von 5.919 Ausschreibungen ohne Angebots- und Teilnahmefrist waren rund 2.000 schon vergeben (eForms ``can-modif``: Auftragsänderung,
berichtigte Vergaben, „Information nach § 20 Abs. 3 VOB/A …“), rund 1.100 Ankündigungen (DÖE „beabsichtigte Beschränkte
Ausschreibung“) und bei rund 1.600 stand die Frist im gespeicherten Text („Angebote sind einzureichen bis: 24.11.2026 10:00“).

``nachtrag`` gilt beim Import (``pipeline.datei_verarbeiten``) und für den Bestand (``ausschreibungen fristen``). Es ändert nur leere
Fristen und rät nicht: Nennt der Text für dieselbe Frist verschiedene Tage (Sammelseiten, Lose), bleibt sie leer."""

from __future__ import annotations

import re
from collections import Counter
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from ausschreibungen.crawler.kommunal_ceasy import art_nach_dokument
from ausschreibungen.model.schema import Bekanntmachung

BERLIN = ZoneInfo("Europe/Berlin")
AUSSCHREIBUNG = ("auftragsbekanntmachung", "berichtigung")
FRISTEN = ("angebotsfrist", "teilnahmefrist")
EFORMS = ("doe", "ted")  # Frist in eigenen Feldern; fehlt sie dort, nennt der Text nur Rechtsbehelfe und Rückfragen

_MONATE = {m: i for i, m in enumerate(
    "januar februar märz april mai juni juli august september oktober november dezember".split(), start=1)}
_DATUM = re.compile(
    r"(?<![\d./])(\d{1,2})\s?[./]\s?(?:(\d{1,2})\s?[./]\s?|(" + "|".join(_MONATE) + r")\s+)(20\d\d|\d\d)(?![\d./]*\d)", re.I)
_UHRZEIT = re.compile(r"^\s*(?:[,;|–-]|\(|um:?|bis|spätestens|Uhrzeit:?|\s)*\s*(\d{1,2})(?:\s?[:.]\s?(\d{2})(?::\d{2})?\s*(?:Uhr|h\b)?|\s*Uhr)(?![\d.])", re.I)

# Beschriftungen der Frist; die letzte vor dem Datum zählt
_EINREICHEN = r"(?:Eingang|Einreichung|Abgabe|Einsendung)"
_FRIST = re.compile(
    r"(?P<teilnahme>Teilnahmefrist|Bewerbungsfrist|Bewerbungsschluss|(?:Schlusstermin|Frist|Ablauf)[^.:]{0,60}?Teilnahmeantr[äa]ge?n?"
    r"|Teilnahmeanträge?[^.:]{0,60}?\bbis\b|Interessen(?:s)?bekundung(?:en)?[^.:]{0,80}?\bbis\b)"
    r"|(?P<angebot>Angebots-?\s?(?:/\s?Teilnahme)?frist|Abgabefrist|Einreichungsfrist|Angebotsabgabefrist|Abgabetermin|Einreichungstermin|Angebotsschluss"
    r"|(?:sind|ist)\s+einzureichen\s+bis|Angebote\s+bis|Schlusstermin|Ende\s+der\s+Angebotsfrist"
    rf"|Frist\s+(?:für|zur)\s+(?:den\s+|die\s+|der\s+)?{_EINREICHEN}|{_EINREICHEN}\s+der\s+Angebote[^.:]{{0,40}}?\bbis\b"
    r"|Angebote?\b[^.:]{0,80}?\bbis\s+(?:zum|spätestens|am)\b)"
    r"|(?P<eroeffnung>Angebotseröffnung|Eröffnungstermin|Submissions?(?:termin)?\b|Subission|(?:Er)?[öÖ]ffnung\s+der\s+Angebote)", re.I)
# zwischen Beschriftung und Datum: gehört das Datum zu etwas anderem?
_FREMD = re.compile(
    r"binde|zuschlag|ausführ|beginn|\bende\b|laufzeit|fertig|rechtsbehelf|fragen|auskünfte|vertrag|stand\b|veröffentlich|ortstermin|besichtig|leistungs|baubeginn|absendung|versand", re.I)
_UND_BINDEFRIST = re.compile(r"(?:und|/|,)\s*(?:die\s+|der\s+)?(?:Zuschlags-?\s*(?:und|/)\s*)?Bindefrist", re.I)
_ABSTAND = 110  # Zeichen zwischen Beschriftung und Datum
VERGANGEN = timedelta(days=5)  # so weit darf die Frist vor der Veröffentlichung liegen (Datum der Liste ist oft der Pflegetag)
VORAUS = timedelta(days=270)


def _zeitpunkt(m: re.Match, text: str) -> datetime | None:
    jahr = int(m.group(4))
    try:
        tag = date(jahr + 2000 if jahr < 100 else jahr, int(m.group(2)) if m.group(2) else _MONATE[m.group(3).lower()], int(m.group(1)))
    except ValueError:
        return None
    stunde = minute = 0
    if u := _UHRZEIT.match(text[m.end() : m.end() + 40]):
        stunde, minute = int(u.group(1)), int(u.group(2) or 0)
        if stunde == 24 and minute == 0:
            stunde, minute = 23, 59
        if stunde > 23 or minute > 59:
            stunde = minute = 0
    return datetime(tag.year, tag.month, tag.day, stunde, minute, tzinfo=BERLIN)


def fristen_aus_text(text: str | None, bezug: datetime | None, abruf: datetime, teilnahmewettbewerb: bool = False) -> dict[str, datetime]:
    """Angebots- und Teilnahmefrist laut Beschriftung im Text. ``bezug``: Veröffentlichung laut Quelle; ohne sie gilt nur die
    Obergrenze ab dem Abruf (Altbestand kommunaler Seiten). Der Eröffnungstermin zählt nur, wenn keine Angebotsfrist genannt ist."""
    text = re.sub(r"\s+", " ", text or "")
    funde: dict[str, list[datetime]] = {}
    ende_davor = 0
    for m in _DATUM.finditer(text):
        davor = text[max(ende_davor, m.start() - _ABSTAND - 90) : m.start()]
        ende_davor = m.end()
        beschriftung = None
        for beschriftung in _FRIST.finditer(davor):
            pass
        if beschriftung is None:
            continue
        rest = _UND_BINDEFRIST.sub(" ", davor[beschriftung.end() :])
        if len(rest) > _ABSTAND or _FREMD.search(rest):
            continue
        wert = _zeitpunkt(m, text)
        if wert is None or wert > max(bezug or abruf, abruf) + VORAUS or (bezug is not None and wert < bezug - VERGANGEN) or wert.year < 2005:
            continue
        art = beschriftung.lastgroup
        ganz = beschriftung.group(0) + rest
        if art != "eroeffnung" and re.search(r"teilnahme", ganz, re.I) and re.search(r"angebot", ganz, re.I):
            art = "teilnahme" if teilnahmewettbewerb else "angebot"
        funde.setdefault(art, []).append(wert)
    ergebnis: dict[str, datetime] = {}
    for feld, arten in (("teilnahmefrist", ("teilnahme",)), ("angebotsfrist", ("angebot", "eroeffnung"))):
        for art in arten:
            if werte := funde.get(art):
                if feld == "angebotsfrist" and art == "eroeffnung" and "teilnahme" in funde:
                    break
                if len({w.date() for w in werte}) == 1:  # verschiedene Tage: Lose oder Sammelseite, nicht raten
                    ergebnis[feld] = max(werte)  # derselbe Tag mit und ohne Uhrzeit
                break
    return ergebnis


def _art(modell: Bekanntmachung) -> str:
    """Einstufung einer als Ausschreibung geführten Bekanntmachung nach eForms-Typ, Verfahrensart und eigener Überschrift."""
    art, typ = modell.bekanntmachungsart, modell.eforms_notice_type or ""
    if art == "berichtigung" and typ.startswith("can"):  # Auftragsänderung (can-modif) und berichtigte Vergabe: schon vergeben
        return "vergabebekanntmachung"
    if art == "berichtigung" and typ in ("pin-only", "pin-buyer", "pin-rtl", "pmc"):
        return "vorinformation"
    if any(getattr(modell, f) is not None for f in FRISTEN):
        return art
    if re.match(r"\s*beabsichtigte\b", modell.verfahrensart or "", re.I):  # DÖE: Ankündigung nach § 20 Abs. 4 VOB/A
        return "vorinformation"
    if art == "auftragsbekanntmachung":
        return art_nach_dokument(art, modell.titel, modell.volltext or "")
    return art


def nachtrag(modell: Bekanntmachung) -> dict:
    """Geänderte Felder: ``bekanntmachungsart`` und, bei Ausschreibungen ohne jede Frist, ``angebotsfrist``/``teilnahmefrist``."""
    if modell.bekanntmachungsart not in AUSSCHREIBUNG:
        return {}
    neu: dict = {}
    art = _art(modell)
    if art != modell.bekanntmachungsart:
        neu["bekanntmachungsart"] = art
    if art in AUSSCHREIBUNG and all(getattr(modell, f) is None for f in FRISTEN) and modell.quelle not in EFORMS:
        wettbewerb = "teilnahmewettbewerb" in (modell.verfahrensart or "").lower() and "ohne" not in (modell.verfahrensart or "").lower()
        neu |= fristen_aus_text(modell.volltext, modell.veroeffentlicht_am, modell.abgerufen_am, wettbewerb)
    return neu


def ergaenzen(modell: Bekanntmachung) -> Bekanntmachung:
    neu = nachtrag(modell)
    return Bekanntmachung.model_validate(modell.model_dump(mode="json") | neu) if neu else modell


SPALTEN = ("bekanntmachungsart", "angebotsfrist", "teilnahmefrist", "felder")
STAPEL = 1000


def bestand(url: str, probe: bool = False, melden=lambda _: None) -> dict[str, int]:
    """Bestand ohne Neu-Import nachtragen; danach ``gruppen neu``. Jede Änderung kommt als Zeile ``AENDERUNG {json}`` mit dem alten
    Wert (Grundlage einer Rücknahme). ``probe`` schreibt nichts."""
    import json

    from sqlalchemy import and_, or_, select
    from sqlalchemy.orm import Session

    from ausschreibungen.model import db
    from ausschreibungen.model.tabellen import BekanntmachungZeile as B
    from ausschreibungen.model.tabellen import modell_aus_zeile, zeile_aus_modell

    zaehler: Counter = Counter()
    engine = db.engine_fuer(url)
    try:
        with Session(engine) as sitzung:
            ids = list(sitzung.scalars(select(B.id).where(
                B.bekanntmachungsart.in_(AUSSCHREIBUNG),
                or_(and_(B.angebotsfrist.is_(None), B.teilnahmefrist.is_(None)), and_(B.bekanntmachungsart == "berichtigung", B.eforms_notice_type.is_not(None))),
            ).order_by(B.id)))
            for beginn in range(0, len(ids), STAPEL):
                for zeile in sitzung.scalars(select(B).where(B.id.in_(ids[beginn : beginn + STAPEL]))):
                    zaehler["geprueft"] += 1
                    try:
                        modell = modell_aus_zeile(zeile)
                        neu = nachtrag(modell)
                        if not neu:
                            continue
                        frisch = zeile_aus_modell(Bekanntmachung.model_validate(modell.model_dump(mode="json") | neu), importiert_am=zeile.importiert_am)
                    except ValueError as fehler:
                        zaehler["ungueltig"] += 1
                        melden(f"  UNGUELTIG {zeile.id}: {str(fehler)[:150]}")
                        continue
                    alt = {f: getattr(zeile, f) for f in SPALTEN if f != "felder"}
                    for spalte in SPALTEN:
                        setattr(zeile, spalte, getattr(frisch, spalte))
                    for feld in neu:
                        zaehler[f"{feld} {frisch.bekanntmachungsart}" if feld == "bekanntmachungsart" else feld] += 1
                    melden("AENDERUNG " + json.dumps({"id": zeile.id, "quelle": zeile.quelle, "neu": neu, "alt": {f: alt[f] for f in alt if alt[f] is not None}}, ensure_ascii=False, default=str))
                if probe:
                    sitzung.rollback()
                else:
                    sitzung.commit()
                sitzung.expunge_all()
    finally:
        engine.dispose()
    return dict(zaehler)
