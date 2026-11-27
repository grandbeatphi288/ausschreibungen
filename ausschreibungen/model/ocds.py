"""Abbildung eines OCDS-Release (Datenservice Öffentlicher Einkauf) auf das Modell ``Bekanntmachung``.

Reine Funktion, offline testbar. Phase 2 nutzt sie für die Beispieldatensätze unter
tests/fixtures/model/, Phase 3 im Referenzcrawler als ``parse``-Schritt.

Beobachtungen aus den 1.349 OCDS-Beispielen (8.11.2026, nur lesend):

* ``tag`` ist ``planning`` (3), ``tender`` (817), ``award`` (461) oder fehlt (68; dann sind es
  Vergabebekanntmachungen mit ``awards``/``contracts``).
* Eine Berichtigung erscheint als ``tender`` mit ``tender.amendments`` und höherer
  ``noticeVersion`` in der URI (``-2``/``-02``); die Original-Nr. ist dieselbe Quell-ID.
* Der Export enthält keine Angebotsfrist (``tenderPeriod``), keine Vergabeordnung
  (``legalBasis``), keinen Eröffnungstermin und keine Referenznummer; diese Felder bleiben leer
  und müssen in Phase 3 aus dem eForms-Format der API oder der verlinkten Plattformseite kommen
  (GOAL.md Abschnitt 14).
* ``tender.awardPeriod.endDate`` (125 Fälle) ist die Bindefrist.
"""

from __future__ import annotations

import hashlib
import json
import re
from datetime import date, datetime
from typing import Any

from ausschreibungen.model.schema import Adresse, Bekanntmachung, Kontakt, Los

QUELLE = "doe"
NOTICE_VERSION_MUSTER = re.compile(r"[?&]noticeVersion=(\d+)")

SPRACHEN_3_ZU_2 = {"DEU": "de", "ENG": "en", "FRA": "fr", "NLD": "nl", "POL": "pl", "CES": "cs", "DAN": "da"}
LAENDER_3_ZU_2 = {"DEU": "DE", "AUT": "AT", "CHE": "CH", "NLD": "NL", "FRA": "FR", "POL": "PL", "BEL": "BE", "LUX": "LU", "CZE": "CZ", "DNK": "DK"}
AUFTRAGSART = {"goods": "lieferung", "services": "dienstleistung", "works": "bauleistung"}
VERFAHREN_EFORMS = {"open": "open", "selective": "restricted", "limited": "neg-wo-call"}
VERFAHREN_DETAILS_EFORMS = {
    "open": "open",
    "restricted": "restricted",
    "negotiated with prior publication of a call for competition / competitive with negotiation": "neg-w-call",
    "negotiated without prior call for competition": "neg-wo-call",
    "competitive dialogue": "comp-dial",
    "innovation partnership": "innovation",
    "competitive tendering (article 5(3) of regulation 1370/2007)": "comp-tend",
    "other single stage procedure": "oth-single",
    "other multiple stage procedure": "oth-mult",
}


def inhalts_hash(rohdaten: bytes) -> str:
    return hashlib.sha256(rohdaten).hexdigest()


def _zeitpunkt(wert: str | None) -> datetime | None:
    if not wert:
        return None
    return datetime.fromisoformat(wert.replace("Z", "+00:00"))


def _datum(wert: str | None) -> date | None:
    zp = _zeitpunkt(wert)
    return zp.date() if zp else None


def _adresse(daten: dict[str, Any] | None) -> Adresse | None:
    if not daten:
        return None
    land = daten.get("countryName")
    return Adresse(
        strasse=daten.get("streetAddress"),
        plz=daten.get("postalCode"),
        ort=daten.get("locality"),
        land=LAENDER_3_ZU_2.get(land, land if land and len(land) == 2 else None),
    )


def _kontakt(daten: dict[str, Any] | None) -> Kontakt | None:
    if not daten:
        return None
    email = daten.get("email")
    if email and "@" not in email:
        email = None
    return Kontakt(name=daten.get("name"), telefon=daten.get("telephone"), email=email, url=daten.get("url"))


def bekanntmachungsart_aus_release(release: dict[str, Any]) -> str:
    tags = set(release.get("tag") or [])
    tender = release.get("tender") or {}
    if "planning" in tags:
        return "vorinformation"
    if tender.get("amendments"):
        return "berichtigung"
    if "award" in tags or release.get("awards") or release.get("contracts"):
        return "vergabebekanntmachung"
    return "auftragsbekanntmachung"


def _eindeutig(werte: list[str]) -> list[str]:
    gesehen: dict[str, None] = {}
    for w in werte:
        if w:
            gesehen.setdefault(w, None)
    return list(gesehen)


def bekanntmachung_aus_ocds(rohdaten: bytes, abgerufen_am: datetime, quell_url: str | None = None) -> Bekanntmachung:
    """Baut aus einer OCDS-Rohdatei (API-Antwort ``?format=ocds``) das validierte Modell."""
    dokument = json.loads(rohdaten.decode("utf-8"))
    releases = dokument.get("releases") or [dokument]
    release = releases[0]
    tender = release.get("tender") or {}
    buyer = release.get("buyer") or {}
    uri = dokument.get("uri") or quell_url or ""
    treffer = NOTICE_VERSION_MUSTER.search(uri)
    version = int(treffer.group(1)) if treffer else 1
    quell_id = str(release.get("id") or dokument.get("id") or "")

    items = tender.get("items") or []
    lots = tender.get("lots") or []
    items_je_los: dict[str, list[dict[str, Any]]] = {}
    for item in items:
        items_je_los.setdefault(item.get("relatedLot") or "", []).append(item)

    def cpv_aus_items(liste: list[dict[str, Any]]) -> list[str]:
        codes: list[str] = []
        for item in liste:
            klass = item.get("classification") or {}
            if klass.get("scheme") == "CPV" and klass.get("id"):
                codes.append(klass["id"])
            for zusatz in item.get("additionalClassifications") or []:
                if zusatz.get("scheme") == "CPV" and zusatz.get("id"):
                    codes.append(zusatz["id"])
        return _eindeutig(codes)

    def nuts_aus_items(liste: list[dict[str, Any]]) -> list[str]:
        return _eindeutig([(item.get("deliveryAddress") or {}).get("region") or "" for item in liste])

    lose: list[Los] = []
    for lot in lots:
        periode = lot.get("contractPeriod") or {}
        lose.append(
            Los(
                los_nr=str(lot.get("id")),
                titel=lot.get("title"),
                beschreibung=lot.get("description"),
                cpv_codes=cpv_aus_items(items_je_los.get(lot.get("id"), [])),
                nuts_codes=nuts_aus_items(items_je_los.get(lot.get("id"), [])),
                ausfuehrungsbeginn=_datum(periode.get("startDate")),
                ausfuehrungsende=_datum(periode.get("endDate")),
            )
        )

    orte: list[str] = []
    for item in items:
        adresse = item.get("deliveryAddress") or {}
        ort = ", ".join(t for t in (adresse.get("streetAddress"), adresse.get("postalCode"), adresse.get("locality")) if t)
        beschreibung = (item.get("deliveryLocation") or {}).get("description")
        orte.append(ort or beschreibung or "")
    nuts = nuts_aus_items(items)
    if not nuts and (buyer.get("address") or {}).get("region"):
        nuts = [buyer["address"]["region"]]

    beginne = [l.ausfuehrungsbeginn for l in lose if l.ausfuehrungsbeginn]
    enden = [l.ausfuehrungsende for l in lose if l.ausfuehrungsende]

    lang = "\n\n".join(l.beschreibung for l in lose if l.beschreibung) or None
    if lang and lang == tender.get("description"):
        lang = None

    art = bekanntmachungsart_aus_release(release)
    details = (tender.get("procurementMethodDetails") or "").strip().lower()
    verfahren_eforms = VERFAHREN_DETAILS_EFORMS.get(details) or VERFAHREN_EFORMS.get(tender.get("procurementMethod") or "")

    wert = None
    for quelle_wert in (tender.get("value"), *[c.get("value") for c in release.get("contracts") or []]):
        if quelle_wert and quelle_wert.get("currency") == "EUR" and quelle_wert.get("amount") is not None:
            wert = float(quelle_wert["amount"])
            break

    dokumente = tender.get("documents") or []
    sprache = SPRACHEN_3_ZU_2.get((release.get("language") or "DEU").upper(), "de")
    land_code = (_adresse(buyer.get("address")) or Adresse()).land or "DE"

    return Bekanntmachung(
        quelle=QUELLE,
        quell_id=quell_id,
        quell_url=uri,
        abgerufen_am=abgerufen_am,
        inhalts_hash=inhalts_hash(rohdaten),
        version=version,
        bekanntmachungsart=art,
        titel=tender.get("title") or "",
        auftraggeber_name=buyer.get("name") or (tender.get("procuringEntity") or {}).get("name") or "",
        sprache=sprache,
        original_nr=quell_id if art == "berichtigung" else None,
        auftraggeber=_adresse(buyer.get("address")),
        kontakt=_kontakt(buyer.get("contactPoint")),
        verfahrensart=tender.get("procurementMethodDetails"),
        verfahrensart_eforms=verfahren_eforms,
        ausfuehrungsorte=_eindeutig(orte),
        nuts_codes=nuts,
        kurzbeschreibung=tender.get("description"),
        langbeschreibung=lang,
        cpv_codes=cpv_aus_items(items),
        aufteilung_in_lose=len(lots) > 1 if lots else None,
        lose=lose,
        los_nr=lose[0].los_nr if len(lose) == 1 else None,
        ausfuehrungsbeginn=min(beginne) if beginne else None,
        ausfuehrungsende=max(enden) if enden else None,
        vergabeunterlagen_url=dokumente[0].get("url") if dokumente else None,
        bindefrist=_datum((tender.get("awardPeriod") or {}).get("endDate")),
        veroeffentlicht_am=_zeitpunkt(release.get("date") or dokument.get("publishedDate")),
        auftragswert=wert,
        auftragsart=AUFTRAGSART.get(tender.get("mainProcurementCategory") or "", "unbekannt"),
        land=land_code,
    )
