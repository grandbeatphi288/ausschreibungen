"""Weitere Instanzen bekannter Produktfamilien (Welle 3, 11.11.2026).

Eine neue Instanz einer Familie, deren Adapter es schon gibt, braucht nur eine Zeile hier, ihre
Konfiguration ``config/<kennung>.yaml``, Fixtures und ein Golden-Set. Die Klassen entstehen aus der
Tabelle; ``doe._fabriken`` und ``importer/quellen.py`` übernehmen sie.

* cosinex (``dtvp.CosinexAdapter``): Basisadresse, Pfadpräfix der Übersicht, Präfix der kanonischen
  URL ``…/notice/<ID>``, Präfix des Projektraums, Sortierung der Tabelle (Befund je Instanz).
* AI NetServer (``vergabe_landbw.NetServerAdapter``): Basisadresse ``…/NetServer``.
* aumass (``plattform_aumass.PlattformAumassAdapter``): Basisadresse des Regionalportals (Welle 5).
* eVergabe 4.9 Bieterportal (``eva_bieterportal.EvaBieterportalAdapter``, Healy Hudson): Basisadresse
  ``…/evergabe.bieter`` und Mandant (Welle 7).

Spiegel (Welle 5, 12.11.2026) sind gewöhnliche Instanzen; ``spiegel_von`` in ihrer Konfiguration macht sie zur
Spiegelgruppe (``config.spiegelgruppe``, ``html_hilfen.ListenAdapter.list``).

Die Befunde je Instanz (robots.txt, Umfang, Besonderheiten) stehen in ``docs/platforms-ergaenzungen.yaml``.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from functools import partial

from ausschreibungen.crawler import dtvp, eva_bieterportal, plattform_aumass, vergabe_landbw


@dataclass(frozen=True)
class Cosinex:
    basis: str
    praefix: str = "/Satellite"
    notice_praefix: str | None = None  # Standard: wie praefix
    satellit_praefix: str = "/Satellite"
    sortiert: bool = True


_SAT = dict(praefix="/Satellite", satellit_praefix="/Satellite", sortiert=False)  # Satellit: Tabelle unsortiert (Befund 11.11.2026)
_VMPSAT = dict(praefix="/VMPSatellite", satellit_praefix="/VMPSatellite", sortiert=False)
_VMPCENTER = dict(praefix="/VMPCenter", satellit_praefix="/VMPSatellite", sortiert=True)

# Befund 11.11.2026 (Erkundung je Host): Präfix der Übersicht, Sortierung der größten Abteilung
COSINEX: dict[str, Cosinex] = {
    "evergabe-nrw": Cosinex("https://www.evergabe.nrw.de", **_VMPCENTER),
    "vmp-rheinland": Cosinex("https://vmp-rheinland.de", **_VMPSAT),
    "vergaben-wirtschaftsregion-aachen": Cosinex("https://vergaben-wirtschaftsregion-aachen.de", **_VMPSAT),
    "ausschreibungen-landbw": Cosinex("https://ausschreibungen.landbw.de", **_SAT),
    "vergabeportal-bw": Cosinex("https://vergabeportal-bw.de", **_SAT),
    "evergabe-mv": Cosinex("https://evergabe-mv.de", **_SAT),
    # Befund 13.12.2026 (Nachtläufe 10.–12.12.: „Hostname mismatch“, 0 Einträge): das neue Zertifikat vom 10.12. (Let's Encrypt)
    # gilt nur noch für www.vergabe.rlp.de; gleicher Server (83.243.49.71), die Seiten verweisen selbst auf www. – TLS-Prüfung bleibt an
    "vergabe-rlp": Cosinex("https://www.vergabe.rlp.de", **_VMPCENTER),
    "ausschreibungen-giz": Cosinex("https://ausschreibungen.giz.de", **_SAT),
    "rlp-vergabekommunal": Cosinex("https://rlp.vergabekommunal.de", **_SAT),
    "landesverwaltung-vergabe-rlp": Cosinex("https://landesverwaltung.vergabe.rlp.de", **_VMPSAT),
    "vergabe-tk": Cosinex("https://vergabe.tk.de", **_SAT),
    "lbm-vergabe-rlp": Cosinex("https://lbm.vergabe.rlp.de", **_VMPSAT),
    "vergabe-hilgmbh": Cosinex("https://vergabe.hilgmbh.de", **_VMPCENTER),
    "lbb-vergabe-rlp": Cosinex("https://lbb.vergabe.rlp.de", **_VMPSAT),
    "vergabe-ihk": Cosinex("https://vergabe.ihk.de", **_SAT),
    "evergabe-bundesverkehrsverwaltung": Cosinex("https://evergabe.bundesverkehrsverwaltung.de", **_VMPCENTER),
    # Welle 4 (12.11.2026): am 11.11. ohne Verbindung, am 12.11. erreichbar
    "vergabe-westfalen": Cosinex("https://www.vergabe-westfalen.de", **_VMPSAT),
    "vergabe-metropoleruhr": Cosinex("https://www.vergabe.metropoleruhr.de", **_VMPSAT),
    # Welle 6 (13.11.2026): Übersicht und Projektraum unter /Vergabe, Tabelle unsortiert
    "evergabe-blb-nrw": Cosinex("https://evergabe.blb.nrw.de", praefix="/Vergabe", satellit_praefix="/Vergabe", sortiert=False),
}

# Kennung → Basisadresse …/NetServer (Befund 11.11.2026: Listen und Detailseiten wie vergabe-landbw)
NETSERVER: dict[str, str] = {
    "vergabe-autobahn": "https://vergabe.autobahn.de/NetServer",
    "tender24": "https://tender24.de/NetServer",
    "vergabe-vmstart": "https://vergabe.vmstart.de/NetServer",
    "vergabekooperation-berlin": "https://vergabekooperation.berlin/NetServer",
    "evergabe-sachsen": "https://evergabe.sachsen.de/NetServer",
    "vergabe-saarland": "https://vergabe.saarland/NetServer",
    "vergabe-muenchen": "https://vergabe.muenchen.de/NetServer",
    "vergabemarktplatz-mv": "https://vergabemarktplatz-mv.de/NetServer",
    "vergabe-bremen": "https://vergabe.bremen.de/NetServer",
    "vergabe-stadt-frankfurt": "https://vergabe.stadt-frankfurt.de/NetServer",
    "vergabe-lvr": "https://vergabe.lvr.de/NetServer",
    "vergabeplattform-stadt-koeln": "https://vergabeplattform.stadt-koeln.de/NetServer",
    "ausschreibung-halle": "https://ausschreibung.halle.de/NetServer",
    "vergabe-fraunhofer": "https://vergabe.fraunhofer.de/NetServer",
    "vergabe-deges": "https://vergabe.deges.de/NetServer",
    "vergabe-duesseldorf": "https://vergabe.duesseldorf.de/NetServer",
    "vergabe-brw-haan": "https://vergabe.brw-haan.de/NetServer",
    "ausschreibung-swh": "https://ausschreibung.swh.de/NetServer",
    "vergabe-uksh": "https://vergabe.uksh.de/NetServer",
    # vergabeplattform.smaby.de: am 11.11.2026 nur 3 Bekanntmachungen, zu wenig für ein Golden-Set (später)
    # Welle 4 (12.11.2026). hamburgwasser: der RecursionError vom 11.11. war die robots.txt-Weiterleitungsschleife.
    # Nicht aufgenommen, weil nur andere Adressen schon angebundener Instanzen (erste Listenseiten fast ganz bekannt):
    # saarvpsl.vmstart.de = vergabe-saarland, sbvpbw.vmstart.de = vergabe-landbw, vergabe.versorgungskassen.de =
    # vergabe-lvr, frh-vp-prod.ai-hosting.de = vergabe-fraunhofer, auftragsboerse.de → vergabe.vmstart.de.
    "vergabe-stuttgart-vpbw": "https://lhs-vpbw.vmstart.de/NetServer",
    # vergabe-flughafen-hamburg: seit 02.12.2026 neues AI-Vergabeportal (crawler/ai_vergabeportal.py), dort auch die alte Basis
    "vergabe-erzbistum-muenchen": "https://eom-vp-prod.ai-hosting.de/NetServer",
    "vergabe-hamburgwasser": "https://vergabe.hamburgwasser.de/NetServer",
    "ausschreibungen-ls-brandenburg": "https://www.ausschreibungen.ls.brandenburg.de/NetServer",
    "beschaffungen-barmer": "https://beschaffungen.barmer.de/NetServer",
    # Welle 5 (12.11.2026): Spiegel (config ``spiegel_von``). Schon bei der Spiegelgruppe Geladenes wird nur als
    # Fundstelle vermerkt, Neues voll geladen. auftragsboerse.de leitet auf vergabe.vmstart.de (dieselbe Plattform).
    "vergabe-saarland-vpsl": "https://saarvpsl.vmstart.de/NetServer",
    "vergabe-landbw-sbvpbw": "https://sbvpbw.vmstart.de/NetServer",
    "vergabe-versorgungskassen": "https://vergabe.versorgungskassen.de/NetServer",
    "vergabe-fraunhofer-aih": "https://frh-vp-prod.ai-hosting.de/NetServer",
    # Welle 8 (14.11.2026): Einkaufskoordination der DRV Bund (NetServer unter einem Unterpfad) und
    # Bw Bekleidungsmanagement; vergabe.dresden.de ist der neuere AI Vergabemanager ohne NetServer (404).
    "deutsche-rentenversicherung-bund": "https://www.deutsche-rentenversicherung-bund.de/einkaufskoordination/NetServer",
    "vergabe-bwbm": "https://vergabe.bwbm.de/NetServer",
    # Welle 9 (14.11.2026): Land Hessen (Listen als Karten ``div[role=listitem]``, 50 je Seite), Zentrale
    # Einkaufskoordination des LWL, BWI GmbH (Startseite leitet per meta refresh auf /NetServer)
    "vergabe-hessen": "https://vergabe.hessen.de/NetServer",
    "vergabe-lwl": "https://www.lwl.org/NetServer",
    "vergabeplattform-bwi": "https://vergabeplattform.bwi.de/NetServer",
    # Welle 10 (16.11.2026): VEA Beratungs-GmbH (Energie für Kommunen und Verbände), Fundort Datenservice-Links
    "vergabe-vea": "https://www.vea-ausschreibungen.de/NetServer",
    # Stadtwerke Essen (Entwässerung Essen u. a.); vergabe.mv-regierung.de als Spiegel von vergabemarktplatz-mv (erste
    # Listenseiten ganz bekannt). Nicht aufgenommen (16.11.): auftragsboerse.de (= vergabe-vmstart), vergabeplattform.ai-ilv.de
    # (1 Bekanntmachung), *.vmstart.de-Unterportale sbvmbw/hbvmbw/hrs/asp und vm-sachsen/ukh-bauseg.evergabe.de (NetServer 404),
    # portal.vs-extern.ai-hosting.de (401), ehad.de/ostallgaeu/ibsh/koeln.ai-hosting/prego/bietercockpit (keine Verbindung).
    "vergabe-stadtwerke-essen": "https://vergabe.stadtwerke-essen.de/NetServer",
    "vergabe-mv-regierung": "https://vergabe.mv-regierung.de/NetServer",
}

# aumass-Regionalportale (Welle 5, 12.11.2026): Spiegel von plattform-aumass, gleiche Datenbank und Endpunkte.
# Angebunden ist eine Instanz erst mit Fixtures und Golden-Set; am 12.11. nachmittags antwortete das gemeinsame
# Backend nicht mehr (alle aumass-Hosts ohne Antwort, Ausfall wird nicht umgangen). Bis dahin vorgemerkt
# (Konfiguration mit status ``geplant``); zum Anbinden die Zeile nach AUMASS verschieben.
AUMASS: dict[str, str] = {}
AUMASS_VORGEMERKT: dict[str, str] = {
    "aumass-mp": "https://mp.aumass.de",
    "aumass-pnp": "https://pnp.aumass.de",
    "aumass-sk": "https://sk.aumass.de",
    "aumass-vergabe-nord": "https://vergabe-nord.aumass.de",
}



@dataclass(frozen=True)
class Eva:
    basis: str  # https://<host>/evergabe.bieter
    mandant: str  # Alias in /eva/supplierportal/<mandant>


# eVergabe-4.9-Bieterportale (Welle 7, 14.11.2026). Nicht aufgenommen: bieter./einkauf.ehealth-evergabe.de (nur
# Anmeldeseiten). ausschreibungen.kfw.de hatte am 13.11. nur 1 Bekanntmachung (zu wenig für ein Golden-Set) und ist
# seit Welle 23 (24.11.2026, 7 offene EU-Verfahren) dabei.
EVA: dict[str, Eva] = {
    "bieterportal-noncd-db": Eva("https://bieterportal.noncd.db.de/evergabe.bieter", "portal"),
    # bieterportal.hamburg.de leitet hierher weiter
    "bieterportal-hamburg": Eva("https://fbhh-evergabe.web.hamburg.de/evergabe.bieter", "fhh"),
    # Welle 10 (16.11.2026): Große Kreisstadt Fürstenfeldbruck, Fundort Datenservice-Links. Nicht als eigene Instanz:
    # evergabe.bayern.de und bieterzugang.deutsche-evergabe.de, deren Deeplinks auf die Deutsche eVergabe umleiten
    # (Stichproben alle schon bei deutsche-evergabe). 11.12.2026: Gewinner bayerischer Verfahren über bayvebe, die übrigen von
    # bieterzugang über dessen Zuschlagsliste (crawler/zuschlag_nachladen.py, anonyme Sitzung, Nutzerentscheidung 11.12.2026).
    "bieterportal-ffb": Eva("https://ffb.healyhudson.biz/evergabe.bieter", "ffb"),
    # Welle 23 (24.11.2026): KfW Bankengruppe, Fundort Nachlese der Unternehmen (Klasse D)
    "bieterportal-kfw": Eva("https://ausschreibungen.kfw.de/evergabe.bieter", "kfw"),
}


def _cosinex_klasse(kennung: str, c: Cosinex) -> type:
    return type(
        f"Cosinex_{kennung.replace('-', '_')}",
        (dtvp.CosinexAdapter,),
        {"kennung": kennung, "basis": c.basis, "praefix": c.praefix, "notice_praefix": c.notice_praefix or c.praefix,
         "satellit_praefix": c.satellit_praefix, "liste_sortiert": c.sortiert},
    )


# NetServer-Instanzen, deren Host ein Tagesbudget hat (``sperren.TAGESBUDGET``): die Validierung auf dem Server prüft das
# Golden-Set aus den Rohdateien und ruft nichts ab (17.12.2026, DRV Bund; wie aumass seit 15.12.)
NETSERVER_OHNE_ABRUF_VALIDIERUNG = frozenset({"deutsche-rentenversicherung-bund"})


def _netserver_klasse(kennung: str, basis: str) -> type:
    attribute = {"kennung": kennung, "basis": basis}
    if kennung in NETSERVER_OHNE_ABRUF_VALIDIERUNG:
        attribute["validierung_ohne_abruf"] = True
    return type(f"NetServer_{kennung.replace('-', '_')}", (vergabe_landbw.NetServerAdapter,), attribute)


def _aumass_klasse(kennung: str, basis: str) -> type:
    return type(f"Aumass_{kennung.replace('-', '_')}", (plattform_aumass.PlattformAumassAdapter,), {"kennung": kennung, "basis": basis})


def _eva_klasse(kennung: str, e: Eva) -> type:
    return type(f"Eva_{kennung.replace('-', '_')}", (eva_bieterportal.EvaBieterportalAdapter,), {"kennung": kennung, "basis": e.basis, "mandant": e.mandant})


def adapter_klassen() -> dict[str, type]:
    klassen = {k: _cosinex_klasse(k, c) for k, c in COSINEX.items()}
    klassen.update({k: _netserver_klasse(k, b) for k, b in NETSERVER.items()})
    klassen.update({k: _aumass_klasse(k, b) for k, b in AUMASS.items()})
    klassen.update({k: _eva_klasse(k, e) for k, e in EVA.items()})
    return klassen


def _cosinex_datei(kennung: str, rohdaten: bytes, abgerufen_am: datetime, veroeffentlicht_am: datetime | None = None, **_):
    klasse = adapter_klassen()[kennung]
    return dtvp.bekanntmachung_aus_html(rohdaten, abgerufen_am, None, veroeffentlicht_am, kennung=kennung, notice=klasse.notice_url)


def dateiparser() -> dict[str, tuple[object, bool]]:
    """Kennung → (Dateiparser, braucht Dateinamen) für den Server-Import."""
    parser: dict[str, tuple[object, bool]] = {k: (partial(_cosinex_datei, k), False) for k in COSINEX}
    for k, basis in NETSERVER.items():
        parser[k] = (partial(vergabe_landbw.bekanntmachung_aus_datei, kennung=k, basis=basis), True)
    for k, basis in AUMASS.items():
        parser[k] = (partial(plattform_aumass.bekanntmachung_aus_datei, kennung=k, basis=basis), False)
    for k, e in EVA.items():
        parser[k] = (partial(eva_bieterportal.bekanntmachung_aus_datei, kennung=k, klasse=_eva_klasse(k, e)), False)
    return parser
