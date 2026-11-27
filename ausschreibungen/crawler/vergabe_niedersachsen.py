"""Adapter Niedersächsische Vergabeplattform (vergabe.niedersachsen.de, Kennung
``vergabe-niedersachsen``), cosinex-Satellit, Welle 2 (11.11.2026). Familienadapter aus ``dtvp``.

Zugang (Befund 11.11.2026, ohne Browser, robots.txt „Allow: /“): Die Bekanntmachungsübersicht liegt
unter ``/Satellite/company/announcements/categoryOverview.do`` (bei DTVP ``/Center/…``), gegliedert
nach 38 CPV-Abteilungen mit zusammen 2.327 Tabellenzeilen (eine Bekanntmachung kann in mehreren
Abteilungen stehen); 20 Zeilen je Seite, absteigend nach Veröffentlichung. Die öffentliche
Weiterleitung ``/Satellite/public/company/projectForwarding.do?pid=<n>`` führt ohne Anmeldung auf den
Projektraum ``/Satellite/public/company/project/<Ausschreibungs-ID>/de/overview``; ``pid`` ist ein
eigener Nummernkreis der Instanz (nicht der von DTVP). Kanonische URL ``/Satellite/notice/<ID>``
(leitet auf den Projektraum). Der Projektraum hat denselben Aufbau wie bei DTVP; der DTVP-Parser
liest ihn unverändert. Die Ausschreibungs-IDs teilen den cosinex-Nummernkreis: Ein Teil der
Bekanntmachungen erscheint auch in der DTVP-Übersicht (Stichprobe 11.11.: 1 von 2).
"""

from __future__ import annotations

from datetime import datetime

from ausschreibungen.crawler import dtvp
from ausschreibungen.model.schema import Bekanntmachung

KENNUNG = "vergabe-niedersachsen"
BASIS_URL = "https://vergabe.niedersachsen.de"


class VergabeNiedersachsenAdapter(dtvp.CosinexAdapter):
    kennung = KENNUNG
    basis = BASIS_URL
    praefix = "/Satellite"
    notice_praefix = "/Satellite"
    # Die Tabelle ignoriert ``tableSortPROJECT_RESULT=2`` (Befund 11.11.2026: Reihenfolge 12.10., 21.10.,
    # 30.10., 03.11., 14.10., 07.05. …): jede Seite lesen, statt an der ersten ohne Neues aufzuhören
    liste_sortiert = False


def notice_url(quell_id: str) -> str:
    return VergabeNiedersachsenAdapter.notice_url(quell_id)


def bekanntmachung_aus_datei(rohdaten: bytes, abgerufen_am: datetime, veroeffentlicht_am: datetime | None = None, **_) -> Bekanntmachung:
    return dtvp.bekanntmachung_aus_html(rohdaten, abgerufen_am, None, veroeffentlicht_am, kennung=KENNUNG, notice=notice_url)
