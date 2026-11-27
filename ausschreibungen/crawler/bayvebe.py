"""Adapter BayVeBe – Bayerische Vergabebekanntmachungsplattform (bayvebe.bayern.de, Kennung
``bayvebe``), Healy-Hudson-Familie, Welle 2 (11.11.2026). Freigabe frei: keine robots.txt (404),
Nutzungsbedingungen ohne Klausel zu Abruf oder Datenbanken (Befund 7.11.2026).

Zugang (Befund 11.11.2026, ohne Browser): wie das Zentralportal deutsche-evergabe, aber eigene
Endpunkte der Landesinstanz:

* Liste ``/verfahren/GetPresentationTenderList_Bayern?id=<Art>&BL=&CPV=`` als JSON, je Art die
  vollständige Liste (``V`` 263 Ausschreibungen, ``I`` 305 Vorinformationen, ``Z`` 5.106
  Zuschlagsbekanntmachungen am 11.11.2026, fast alle aus 2026). Felder wie beim Zentralportal plus
  ``Aktenzeichen`` und ``CPVCodes``; ``VTYP_KEY`` ist hier der Regierungsbezirk (``091`` Oberbayern …
  ``097`` Schwaben), die ersten zwei Ziffern sind das Land (``09`` Bayern).
* Detail ``/verfahren/BekSummaryModal_Bayern/<GUID>?isProd=true`` (HTML, rund 7 KB): Titel und
  T_ID im ``h4.modal-title``, Vergabestelle und Verfahrensart im Kopf, Tabelle „Termine“ (Datum der
  Publikation, Angebots- bzw. Teilnahmefrist, Ende der Publikation), CPV-Liste, „sonstige Angaben“
  (Aktenzeichen, Internetadresse = Verfahren auf der Herkunftsplattform, z. B. evergabe.bayern.de oder
  deutsche-evergabe.de) und der Reiter „Bekanntmachung“ mit dem Dokumentbetrachter
  ``/Documentviewer/DocViewerIframe/<Dokument-GUID>``.
* Bekanntmachungstext als PDF: ``/Documentviewer/docdownload?isProd=True&TempData=False&id=<Dokument-GUID>``
  (Begleitdatei, Volltext Schritt 2).

Rohdatei = ZIP aus Listeneintrag und Modal wie bei deutsche-evergabe (``buendel``). Keine der
5.674 GUIDs stand am 11.11.2026 bei deutsche-evergabe oder als Notice-ID im Datenservice; die
Verbindung zur Herkunftsplattform zeigt der Link unter „Internetadresse“.
"""

from __future__ import annotations

import re
from datetime import datetime

from ausschreibungen.crawler import begleit
from ausschreibungen.crawler import deutsche_evergabe as de
from ausschreibungen.crawler import html_hilfen as h
from ausschreibungen.model.schema import Bekanntmachung

KENNUNG = "bayvebe"
BASIS_URL = "https://bayvebe.bayern.de"
LISTE = f"{BASIS_URL}/verfahren/GetPresentationTenderList_Bayern?id={{art}}&BL=&CPV="
MODAL = f"{BASIS_URL}/verfahren/BekSummaryModal_Bayern/{{guid}}?isProd=true"
DOKUMENT = f"{BASIS_URL}/Documentviewer/docdownload?isProd=True&TempData=False&id={{dok}}"
DOKUMENT_GUID = re.compile(r"/Documentviewer/DocViewerIframe/([0-9a-fA-F-]{36})")


def detail_url(guid: str) -> str:
    return MODAL.format(guid=guid)


def dokument_ids(modal: bytes) -> list[str]:
    """Dokument-GUIDs des Reiters „Bekanntmachung“ (in der Reihenfolge der Seite, ohne Doppelte)."""
    return list(dict.fromkeys(DOKUMENT_GUID.findall(modal.decode("utf-8", "replace"))))


class BayvebeAdapter(de.DeutscheEvergabeAdapter):
    kennung = KENNUNG

    def _liste(self, art: str) -> list[tuple[dict, bytes]]:
        if art not in self._listen:
            antwort = self.abrufer.get(LISTE.format(art=art))
            h.antwort_pruefen(antwort, f"Liste {art}")
            self._listen[art] = de.eintraege_aus_liste(antwort.content)
        return self._listen[art]

    def detail(self, eintrag: h.Eintrag) -> tuple[bytes, str, str]:
        guid = eintrag.quell_id
        antwort = self.abrufer.get(detail_url(guid))
        h.antwort_pruefen(antwort, f"Modal {guid}")
        return de.buendel(eintrag.daten["art"], eintrag.daten["liste"].encode("utf-8"), antwort.content), detail_url(guid), guid

    def einzel_url(self, quell_id: str, version: int | None = None) -> str:
        return detail_url(quell_id)

    def begleitdateien(self, inhalt: bytes, quell_id: str) -> list[bytes]:
        _, _, modal = de.entbuendeln(inhalt)
        pdfs = []
        for dok in dokument_ids(modal):
            antwort = self.abrufer.get(DOKUMENT.format(dok=dok))
            h.antwort_pruefen(antwort, f"Bekanntmachungs-PDF {quell_id}")
            if not begleit.ist_pdf(antwort.content):
                raise RuntimeError(f"Bekanntmachungs-PDF {quell_id}: kein PDF ({antwort.headers.get('content-type')})")
            pdfs.append(antwort.content)
        return pdfs

    @staticmethod
    def parse(rohdaten: bytes, abgerufen_am: datetime, quell_url: str, **kwargs) -> Bekanntmachung:
        return bekanntmachung_aus_buendel(rohdaten, abgerufen_am, quell_url, kwargs.get("veroeffentlicht_am"))


def _termine_und_angaben(doc) -> dict[str, tuple[str | None, object]]:
    ergebnis = {}
    for zeile in doc.xpath("//div[@id='tab-Summary']//table//tr"):
        zellen = zeile.xpath("./td")
        if len(zellen) >= 2:
            name = h.text(zellen[0])
            if name:
                ergebnis.setdefault(name, (h.text(zellen[1]), zellen[1]))
    return ergebnis


def bekanntmachung_aus_buendel(rohdaten: bytes, abgerufen_am: datetime, quell_url: str | None = None, veroeffentlicht_am: datetime | None = None) -> Bekanntmachung:
    art, liste, modal = de.entbuendeln(rohdaten)
    doc = h.dokument(modal)
    guid = liste["TIDGUID"]
    if not de.GUID.match(guid):
        raise ValueError(f"bayvebe: ungültige GUID {guid!r}")
    titel = h.norm("".join(doc.xpath("//h4[contains(@class,'modal-title')]/text()"))) or de._titel_aus_liste(liste.get("Titel"))
    kopf = h.erstes(doc, "//div[contains(@class,'modal-header')]/span")
    vergabestelle = (h.text(h.erstes(kopf, "./strong")) if kopf is not None else None) or h.norm(liste.get("VSTName"))
    kopf_texte = [t for t in (h.norm(x) for x in (kopf.xpath("./text()") if kopf is not None else [])) if t]
    verfahren = (kopf_texte[0] if kopf_texte else None) or h.norm(liste.get("TTLongName"))
    angaben = _termine_und_angaben(doc)
    frist_name = next((k for k in angaben if k.startswith("Angebotsfrist")), None)
    teilnahme_name = next((k for k in angaben if "Teilnahme" in k or "Bewerbung" in k), None)
    cpv = h.cpv_codes(*doc.xpath("//ul[contains(@class,'tag-list')]//badge//small/text()"), *(liste.get("CPVCodes") or "").split(","))
    link = h.erstes(angaben.get("Internetadresse", (None, None))[1], ".//a/@href") if "Internetadresse" in angaben else None
    v = (verfahren or "").lower()
    eu_merkmale = ("offenes verfahren", "nichtoffen", "nicht offen", "verhandlungsverfahren", "(eu)", "wettbewerblicher dialog", "innovationspartnerschaft")
    national_merkmale = ("öffentliche ausschreibung", "beschränkte ausschreibung", "freihändig", "verhandlungsvergabe", "direktauftrag", "preisanfrage")
    eu = True if any(m in v for m in eu_merkmale) else False if any(m in v for m in national_merkmale) else None
    ordnung = h.vergabeordnung(liste.get("POVord"), liste.get("POVord"))
    if ordnung == "VOB/A" and eu:
        ordnung = "VOB/A-EU"
    frist = h.zeitpunkt_de(angaben[frist_name][0]) if frist_name else None
    teilnahmefrist = h.zeitpunkt_de(angaben[teilnahme_name][0]) if teilnahme_name else None
    if "teilnahme" in v and teilnahmefrist is None:
        # Teilnahmewettbewerb: die Tabelle nennt die Frist „Angebotsfrist“, gemeint ist der Teilnahmeantrag (wie dtvp)
        frist, teilnahmefrist = None, frist
    aktenzeichen = angaben.get("Aktenzeichen", (None,))[0] or h.norm(liste.get("Aktenzeichen"))
    if aktenzeichen in ("-", "–", "—"):
        aktenzeichen = None
    return h.bekanntmachung(
        rohdaten,
        quelle=KENNUNG,
        quell_id=guid,
        quell_url=quell_url or detail_url(guid),
        abgerufen_am=abgerufen_am,
        bekanntmachungsart=de.ARTEN.get(art, "auftragsbekanntmachung"),
        titel=titel,
        auftraggeber_name=vergabestelle,
        eu=eu,
        referenznummer=aktenzeichen,
        verfahrensart=verfahren,
        verfahrensart_eforms=h.verfahrensart_eforms(verfahren),
        vergabeordnung=ordnung,
        ausfuehrungsorte=[f"PLZ {liste['APLZ']}"] if liste.get("APLZ") else [],
        cpv_codes=cpv,
        angebotsfrist=frist,
        teilnahmefrist=teilnahmefrist,
        veroeffentlicht_am=h.zeitpunkt_de(angaben.get("Datum der Publikation", (None,))[0]) or h.iso_zeitpunkt(liste.get("Public_DateStr")) or veroeffentlicht_am,
        auftragsart=h.auftragsart(None, cpv),
        bundesland=h.AGS_LAND.get(str(liste.get("VTYP_KEY") or "")[:2]),
        vergabeunterlagen_url=link if link and link.startswith("http") else None,
    )


def bekanntmachung_aus_datei(rohdaten: bytes, abgerufen_am: datetime, veroeffentlicht_am: datetime | None = None, **_) -> Bekanntmachung:
    return bekanntmachung_aus_buendel(rohdaten, abgerufen_am, None, veroeffentlicht_am)
