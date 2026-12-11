"""Zuschlagsliste der Bieteranwendung der Deutschen eVergabe nachladen (11.12.2026; Befehl ``ausschreibungen zuschlag-nachladen``,
Live-Zugriff, nie in pytest).

Zweck: Die Zuschlagsmeldungen des Datenservice (``doe``) und von ``service-bund`` mit Deeplink
``https://bieterzugang.deutsche-evergabe.de/evergabe.bieter/api/supplier/external/deeplink/subproject/<GUID>/awardnotice?lot=<n>``
nennen keinen Gewinner. Die Bieteranwendung dahinter ist ein eVergabe-4.9-Bieterportal von Healy Hudson wie Hamburg und DB
(``eva_bieterportal.py``): Ihre Liste ``/api/supplier/project/award`` nennt je Zuschlag (``identifier`` = GUID des Deeplinks) die
bezuschlagten Unternehmen (``awardedSuppliers``, nur Namen, ohne Los). Zugang über dieselbe anonyme Sitzung (``auth_token`` der
Startseite ``/eva/supplierportal/``, keine Anmeldung, kein Konto); Nutzerentscheidung 11.12.2026 „Ja, probieren“.

Befund 11.12.2026: Liste mit 887 Zuschlägen (15.06. bis 11.12.2026, 9 Seiten à 100), alle mit Unternehmen; 694 der 1.337
Meldungen ohne Gewinner tragen eine GUID aus der Liste (keine der 176 über evergabe.bayern.de: deren Bieteranwendung antwortet
auf ``/eva/supplierportal/`` mit HTTP 500). Das Einzel-Detail ``/api/supplier/subproject/<GUID>/award`` antwortet nur für
gelistete GUIDs (sonst HTTP 401) und nennt auch keine Lose; geladen wird deshalb nur die Liste. Abgleich mit den PDFs von
bayvebe (``felder.auftragnehmer_healy_hudson``): 72 von 72 gemeinsamen GUIDs mit denselben Namen.

Rohdatei je Zuschlag: der Listeneintrag byte-genau als Ausschnitt der Listenantwort (wie ``eva_bieterportal.buendel``), als
Begleitdatei ``<GUID>.zuschlag.json`` unter ``raw/bieterzugang-zuschlag/<Tag der Veröffentlichung>/`` (Status-ID
``<GUID>#zuschlag``, ``begleit.py``). Der Import ordnet sie über die GUID im Deeplink zu (``importer/zuschlag.py``); eine eigene
Bekanntmachung wird daraus nicht. Je Lauf 9 bis 10 Abrufe (Startseite und Listenseiten), 5 s Abstand.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date, datetime, timezone

from ausschreibungen.config import PlattformKonfiguration
from ausschreibungen.crawler import begleit
from ausschreibungen.crawler import eva_bieterportal as eva
from ausschreibungen.crawler import html_hilfen as h
from ausschreibungen.crawler.ablage import Ablage
from ausschreibungen.crawler.status import Status
from ausschreibungen.model.eforms import inhalts_hash

KENNUNG = begleit.ZUSCHLAG_QUELLE
BASIS = "https://bieterzugang.deutsche-evergabe.de/evergabe.bieter"
KONFIGURATION = PlattformKonfiguration(
    kennung=KENNUNG,
    name="Deutsche eVergabe – Zuschlagsliste der Bieteranwendung (Gewinner zu Zuschlagsmeldungen mit Deeplink)",
    basis_url=f"{BASIS}/eva/supplierportal/",
    zugangsart="api",
    produktfamilie="Healy Hudson (Deutsche eVergabe)",
    rate_limit_sekunden=5.0,
    prioritaet=3,
    befund_robots="keine",  # robots.txt: HTTP 404 (11.12.2026)
    befund_datum=date(2026, 12, 11),
    freigabe="testphase",
)


class Zuschlagsliste(eva.EvaBieterportalAdapter):
    """Nur die Liste ``award``; die Startseite liegt ohne Mandanten unter ``/eva/supplierportal/``."""

    kennung = KENNUNG
    basis = BASIS
    mandant = ""

    @classmethod
    def startseite_url(cls) -> str:
        return f"{cls.basis}/eva/supplierportal/"


@dataclass
class ZuschlagErgebnis:
    lauf_id: int
    gelistet: int = 0
    neu: int = 0
    geaendert: int = 0
    abgebrochen: str | None = None
    fehlerbeispiele: list[str] = field(default_factory=list)

    @property
    def status(self) -> str:
        return "abgebrochen" if self.abgebrochen else "ok"


def nachladen(abrufer, status: Status, ablage: Ablage, melden: Callable[[str], None] = lambda _: None) -> ZuschlagErgebnis:
    adapter = Zuschlagsliste(KONFIGURATION, abrufer)
    ergebnis = ZuschlagErgebnis(lauf_id=status.lauf_beginnen("crawl", KENNUNG, "zuschlag-nachladen"))
    try:
        for eintraege in adapter.seiten("award", "full", None):
            for e in eintraege:
                guid = e.quell_id.lower()
                roh = e.daten["liste"].encode("utf-8")
                daten = json.loads(roh)
                if not eva.GUID.match(guid) or not daten.get("awardedSuppliers"):
                    continue
                ergebnis.gelistet += 1
                tag = (h.iso_zeitpunkt(daten.get("publicationDate")) or datetime.now(timezone.utc)).date()
                ziel, _ = ablage.speichern(KENNUNG, tag, begleit.zuschlag_dateiname(guid), roh)
                art = status.merken(KENNUNG, begleit.zuschlag_status_id(guid), 1, inhalts_hash(roh), ablage.relativ(ziel), datetime.now(timezone.utc), None, None)
                if art == "neu":
                    ergebnis.neu += 1
                elif art == "geaendert":
                    ergebnis.geaendert += 1
            melden(f"  … {ergebnis.gelistet} Zuschläge gelesen, {ergebnis.neu} neu")
    except RuntimeError as fehler:
        # AbrufFehler (HTTP 401 auch mit neuer Sitzung), BotSperre/HostGesperrt, andere HTTP-Fehler der Startseite oder Liste:
        # keine Umgehung, der Lauf endet; schon abgelegte Zuschläge bleiben
        ergebnis.abgebrochen = f"{type(fehler).__name__}: {str(fehler)[:200]}"
        melden(f"  Abbruch: {ergebnis.abgebrochen}")
    finally:
        status.lauf_beenden(ergebnis.lauf_id, ergebnis.status, ergebnis.gelistet, ergebnis.neu, ergebnis.geaendert, 1 if ergebnis.abgebrochen else 0,
                            details={"abgebrochen": ergebnis.abgebrochen})
    return ergebnis
