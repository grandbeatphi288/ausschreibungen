"""Auftragnehmer für Zuschlagsmeldungen ohne Gewinner über den Deeplink in die Healy-Hudson-Bieteranwendung (11.12.2026).

Befund 11.12.2026 (Frage des Nutzers: 1.183 Zuschlagsmeldungen von deutsche-evergabe und 150 von evergabe.bayern ohne Gewinner):
Die Vergabebekanntmachungen des Datenservice (``doe``, eForms-SDK 0.1 national) und ihre Spiegel bei ``service-bund`` nennen
keinen Gewinner, nur den Deeplink ``https://<host>/evergabe.bieter/api/supplier/external/deeplink/subproject/<GUID>/awardnotice?lot=<n>``
(Hosts ``bieterzugang.deutsche-evergabe.de`` und ``www.evergabe.bayern.de``). Der Deeplink leitet (HTTP 302) nur auf die
Trefferliste ``portal.deutsche-evergabe.de/dashboards/dashboard_off/<GUID>``, die die Ausschreibung zeigt, nicht den Zuschlag.

Dieselbe GUID steht bei ``bayvebe`` unter „Internetadresse“ der eigenen Zuschlagsbekanntmachung (``vergabeunterlagen_url``
``…/deeplink/subproject/<GUID>``); deren PDF nennt die Unternehmen im Block „Beauftragte(s) Unternehmen“, je Los mit der
Losnummer des Deeplinks (``felder.auftragnehmer_healy_hudson``). Stand 11.12.2026: 141 der 176 Meldungen über evergabe.bayern und
169 der 1.337 über bieterzugang.deutsche-evergabe (Bayern) haben so ein Gegenstück, alle mit diesem Block. Die übrigen
(deutsche-evergabe außerhalb Bayerns: Niedersachsen, Hamburg, Baden-Württemberg …) haben keins; Titelvergleich mit der Liste Z
von deutsche-evergabe: 27 von 1.337 gleichnamig, Stichprobe 25: einer.

Übernommen wird nur über die GUID (kein Titelvergleich) und nur, wenn eindeutig: alle Zuschläge zur GUID nennen dieselben
Unternehmen; bei ``lot=<n>`` nur die Unternehmen dieses Loses. Nennt das PDF keine Lose, gelten seine Unternehmen nur dann für ein
einzelnes Los, wenn es ein einziges Unternehmen ist oder zur GUID keine weiteren Lose gemeldet sind. Ein Los ohne Unternehmen im
PDF (nicht vergeben) bleibt leer. Läuft am Ende jedes Imports bzw. Reparse (der Parser von doe/service-bund setzt keinen
Auftragnehmer) und für den Bestand über ``ausschreibungen geo --zuschlag-deeplink``.

Zweiter Weg (11.12.2026, Nutzerentscheidung): die Zuschlagsliste der Bieteranwendung bieterzugang.deutsche-evergabe.de
(``crawler/zuschlag_nachladen.py``, Begleitdateien ``raw/bieterzugang-zuschlag/…/<GUID>.zuschlag.json``). Stichprobe 11.12.2026:
694 der 1.337 Meldungen über bieterzugang tragen eine GUID der Liste; mit der Losregel werden davon rund 313 gefüllt (zusätzlich
zu rund 160 über bayvebe), mehrere Unternehmen bei mehreren Losen bleiben leer (die Liste nennt kein Los).
"""

from __future__ import annotations

import html
import json
import re
from collections import Counter, defaultdict
from collections.abc import Callable
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from ausschreibungen.model.schema import Auftragnehmer, auftragnehmer_liste
from ausschreibungen.model.tabellen import BekanntmachungZeile, modell_aus_zeile, zeile_aus_modell

ZIELE = ("doe", "service-bund")
VERGABE = "vergabebekanntmachung"
DEEPLINK = re.compile(
    r"/evergabe\.bieter/api/supplier/external/deeplink/subproject/"
    r"(?P<guid>[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12})(?P<award>/awardnotice)?(?:\?(?:[^#]*&)?lot=(?P<los>\d*))?")
# Kennungen, nach denen der Import diesen Schritt ausführt (Ziele und Spender)
KENNUNGEN = (None, "doe", "service-bund", "bayvebe", "bieterzugang-zuschlag")


def deeplink(url: str | None) -> tuple[str, str | None, bool] | None:
    """(GUID, Los oder None, ist awardnotice) aus einem Deeplink der Bieteranwendung; None ohne Deeplink."""
    m = DEEPLINK.search(url or "")
    if m is None:
        return None
    return m.group("guid").lower(), m.group("los") or None, bool(m.group("award"))


def ist_ziel(quelle: str, art: str, url: str | None) -> bool:
    """Zuschlagsmeldung ohne eigenen Gewinner mit Deeplink ``…/awardnotice`` (doe, service-bund)."""
    d = deeplink(url)
    return quelle in ZIELE and art == VERGABE and d is not None and d[2]


def _liste(roh) -> list[Auftragnehmer]:
    return [Auftragnehmer.model_validate(a) for a in roh] if isinstance(roh, list) else []


def fuer_los(spender: list[Auftragnehmer], los: str | None, lose_der_guid: int) -> list[Auftragnehmer]:
    """Unternehmen eines Zuschlags für die Meldung eines Loses (``los`` aus ``lot=``; None = ganze Vergabe)."""
    if los is None:
        return spender
    mit_los = [a for a in spender if a.los_nr is not None]
    if mit_los:
        return [a.model_copy(update={"los_nr": None}) for a in mit_los if a.los_nr == los]
    if lose_der_guid <= 1 or len({a.name.casefold() for a in spender}) == 1:
        return spender
    return []  # mehrere Unternehmen ohne Losangabe, mehrere Lose gemeldet: Zuordnung wäre geraten


def _spender(sitzung: Session) -> dict[str, list[Auftragnehmer]]:
    """GUID → Unternehmen aus den Zuschlägen anderer Quellen mit Deeplink; GUIDs mit widersprüchlichen Zuschlägen fehlen."""
    B = BekanntmachungZeile
    neueste: dict[tuple[str, str], tuple[int, str, list]] = {}
    abfrage = select(B.quelle, B.quell_id, B.version, B.vergabeunterlagen_url, B.auftragnehmer).where(
        B.bekanntmachungsart == VERGABE, B.quelle.not_in(ZIELE), B.vergabeunterlagen_url.like("%/deeplink/subproject/%"))
    for quelle, quell_id, version, url, an in sitzung.execute(abfrage):
        d = deeplink(url)
        if d is None or not an:
            continue
        schluessel = (quelle, quell_id)
        if schluessel not in neueste or version > neueste[schluessel][0]:
            neueste[schluessel] = (version, d[0], an)
    je_guid: dict[str, list[list[Auftragnehmer]]] = defaultdict(list)
    for _, guid, an in neueste.values():
        if liste := auftragnehmer_liste(_liste(an)):
            je_guid[guid].append(liste)
    ergebnis = {}
    for guid, listen in je_guid.items():
        mengen = {frozenset((a.name.casefold(), a.los_nr) for a in liste) for liste in listen}
        if len(mengen) == 1:
            ergebnis[guid] = listen[0]
    return ergebnis


def aus_zuschlagsliste(roh: bytes | None) -> list[Auftragnehmer]:
    """Unternehmen eines Listeneintrags der Bieteranwendung (``awardedSuppliers``: Namen, HTML-kodiert wie „K&amp;K“)."""
    if not roh:
        return []
    try:
        daten = json.loads(roh)
    except ValueError:
        return []
    namen = daten.get("awardedSuppliers") if isinstance(daten, dict) else None
    return auftragnehmer_liste([Auftragnehmer(name=html.unescape(n)) for n in namen or [] if isinstance(n, str) and n.strip()])


def uebernehmen(sitzung: Session, probe: bool = False, melden=lambda _: None,
                zuschlagsliste: Callable[[str], bytes | None] | None = None) -> dict[str, int]:
    """Leere Auftragnehmer der Ziel-Meldungen aus dem Zuschlag derselben GUID füllen (siehe oben); jede Änderung als
    ``AENDERUNG {json}`` gemeldet. ``probe`` ändert nichts. Commit beim Aufrufer.

    ``zuschlagsliste`` (GUID → Listeneintrag der Bieteranwendung, ``Begleitindex.zuschlag``) ist der zweite Weg, wenn kein
    bayvebe-Zuschlag passt (11.12.2026, ``crawler/zuschlag_nachladen.py``): die Liste nennt die Unternehmen ohne Los und ohne
    Anschrift; für eine Losmeldung gilt dann die Regel von ``fuer_los`` (ein einziges Unternehmen bzw. nur ein Los gemeldet)."""
    B = BekanntmachungZeile
    zaehler: Counter = Counter()
    kandidaten = []
    lose: dict[str, set[str | None]] = defaultdict(set)
    abfrage = select(B.id, B.quelle, B.vergabeunterlagen_url, B.auftragnehmer).where(
        B.quelle.in_(ZIELE), B.bekanntmachungsart == VERGABE, B.vergabeunterlagen_url.like("%/deeplink/subproject/%awardnotice%"))
    for zeilen_id, quelle, url, an in sitzung.execute(abfrage):
        d = deeplink(url)
        if d is None or not d[2]:
            continue
        lose[d[0]].add(d[1])
        if not an:
            kandidaten.append((zeilen_id, quelle, d[0], d[1]))
    if not kandidaten:
        return {}
    spender = _spender(sitzung)
    for zeilen_id, quelle, guid, los in kandidaten:
        zaehler["ohne_gewinner"] += 1
        weg = spender.get(guid) or (aus_zuschlagsliste(zuschlagsliste(guid)) if zuschlagsliste is not None else [])
        if not weg:
            continue
        liste = fuer_los(weg, los, len(lose[guid] - {None}))
        if not liste:
            zaehler["los_ohne_unternehmen"] += 1
            continue
        zeile = sitzung.get(B, zeilen_id)
        modell = modell_aus_zeile(zeile)
        frisch = zeile_aus_modell(modell.model_copy(update={"auftragnehmer": liste}), importiert_am=zeile.importiert_am)
        neu = frisch.auftragnehmer
        zaehler[f"gefuellt {quelle}"] += 1
        melden("AENDERUNG " + json.dumps({"id": zeilen_id, "quelle": quelle, "guid": guid, "los": los, "neu": neu}, ensure_ascii=False))
        if not probe:
            zeile.auftragnehmer = neu
            zeile.felder = frisch.felder
    return dict(zaehler)


def bestand(url: str, probe: bool = False, melden=lambda _: None, daten: str | Path | None = None) -> dict[str, int]:
    """Bestand ohne Neu-Import (``geo --zuschlag-deeplink``); vorher ``geo --auftragnehmer-neu`` (liest die bayvebe-PDFs neu).
    Die Zuschläge der Bieteranwendung kommen aus ``raw/archive`` und ``raw/incoming`` des Datenverzeichnisses."""
    from ausschreibungen.crawler import begleit
    from ausschreibungen.crawler.ablage import datenverzeichnis
    from ausschreibungen.importer.volltext import Begleitindex
    from ausschreibungen.model import db

    raw = datenverzeichnis(daten) / "raw"
    index = Begleitindex([raw / "incoming", raw / "archive"], begleit.ZUSCHLAG_QUELLE)
    engine = db.engine_fuer(url)
    try:
        with Session(engine) as sitzung:
            zaehler = uebernehmen(sitzung, probe=probe, melden=melden, zuschlagsliste=index.zuschlag)
            if probe:
                sitzung.rollback()
            else:
                sitzung.commit()
    finally:
        engine.dispose()
    return zaehler
