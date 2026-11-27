"""Adapter Vergabemarktplatz Brandenburg (vergabemarktplatz.brandenburg.de, Kennung
``vergabemarktplatz-brandenburg``), cosinex, Welle 2 (11.11.2026). Familienadapter aus ``dtvp``.

Freigabe ``testphase`` (Nutzerentscheidung 8.11. und 11.11.2026): robots.txt sperrt alles
(„User-agent: * / Disallow: /“); in der Testphase wird trotzdem abgerufen, mit 5 s Abstand und
identifizierendem User-Agent, Daten nur im Heimnetz.

Zugang (Befund 11.11.2026, ohne Browser): wie DTVP, aber mit eigenen Pfadpräfixen. Die
Bekanntmachungsübersicht ``/VMPCenter/company/announcements/categoryOverview.do`` (44 CPV-Abteilungen,
2.181 Tabellenzeilen) ist nach Veröffentlichung sortiert (neueste zuerst, anders als
vergabe-niedersachsen). Weiterleitung ``/VMPCenter/public/company/projectForwarding.do?pid=<n>`` auf
den Projektraum ``/VMPSatellite/public/company/project/<ID>/de/overview``; kanonische URL
``/VMPCenter/notice/<ID>`` (leitet dorthin). Der Projektraum hat den DTVP-Aufbau.
"""

from __future__ import annotations

from datetime import datetime

from ausschreibungen.crawler import dtvp
from ausschreibungen.model.schema import Bekanntmachung

KENNUNG = "vergabemarktplatz-brandenburg"
BASIS_URL = "https://vergabemarktplatz.brandenburg.de"


class VergabemarktplatzBrandenburgAdapter(dtvp.CosinexAdapter):
    kennung = KENNUNG
    basis = BASIS_URL
    praefix = "/VMPCenter"
    notice_praefix = "/VMPCenter"
    satellit_praefix = "/VMPSatellite"


def notice_url(quell_id: str) -> str:
    return VergabemarktplatzBrandenburgAdapter.notice_url(quell_id)


def bekanntmachung_aus_datei(rohdaten: bytes, abgerufen_am: datetime, veroeffentlicht_am: datetime | None = None, **_) -> Bekanntmachung:
    return dtvp.bekanntmachung_aus_html(rohdaten, abgerufen_am, None, veroeffentlicht_am, kennung=KENNUNG, notice=notice_url)
