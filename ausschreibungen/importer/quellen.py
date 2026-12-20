"""Parser je Plattform für den Server-Import (GOAL.md Abschnitt 7, Phase 6).

Der Import kennt von einer Rohdatei nur Kennung (Ordnername unter ``raw/incoming/``),
Veröffentlichungstag (Unterordner), Dateinamen und Inhalt. Jede Plattform stellt deshalb einen
*Dateiparser* bereit: ``parser(rohdaten, abgerufen_am, veroeffentlicht_am, dateiname=…) ->
Bekanntmachung``, der Quell-ID, Version und Quell-URL selbst aus der Datei ableitet (bei
vergabe-landbw steht die OID nur im Dateinamen). Der Parser ist eine reine Funktion ohne
Netzzugriff (Invariante 8) und derselbe wie im Crawler (Phase 3), nur ohne die Zwischenschicht
``Rohdatei``.

Phase 8 registriert die Parser der Welle 1; Tests können Testquellen anmelden. Parser, die den
Dateinamen nicht brauchen, werden mit ``mit_dateiname=False`` angemeldet und ohne ihn aufgerufen.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime

from ausschreibungen.crawler import (
    aok_ausschreibungen,
    aumass_websuche,
    bayvebe,
    bi_medien,
    bsr_einkauf,
    dab_kommunal,
    deutsche_evergabe,
    doe,
    dtvp,
    eva_coindms,
    evergabe_de,
    evergabe_online,
    evergabe_sachsen_anhalt,
    had,
    kommunal_ceasy,
    kommunal_cross7,
    kommunal_dvv,
    kommunal_geocms,
    kommunal_links,
    kommunal_rss,
    kommunal_sammelpdf,
    kommunal_textbloecke,
    kommunal_zusatz,
    kommunal_weblication,
    lingen_vergaben,
    lmbv_einkauf,
    meinauftrag_rib,
    plattform_aumass,
    ratssysteme,
    ratssysteme_allris,
    ratssysteme_kommone,
    ratssysteme_oparl,
    kommunal_amtsblatt,
    kommunal_wittich,
    rib_ansicht,
    rib_informationen,
    service_bund,
    stadtwerke_jena,
    staatsanzeiger_eservices,
    swm_einkauf,
    ted,
    tu_dresden,
    vergabe24_whitelabel,
    vergabe_ahw,
    vergabe_landbw,
    vergabe_niedersachsen,
    vergabemarktplatz_brandenburg,
    xvergabe,
)
from ausschreibungen.model.schema import Bekanntmachung

Dateiparser = Callable[..., Bekanntmachung]

_PARSER: dict[str, tuple[Dateiparser, bool]] = {}


def registrieren(kennung: str, parser: Dateiparser, mit_dateiname: bool = False) -> None:
    _PARSER[kennung] = (parser, mit_dateiname)


def parser_fuer(kennung: str) -> Dateiparser:
    try:
        return _PARSER[kennung][0]
    except KeyError:
        raise KeyError(f"Kein Parser für Plattform {kennung!r}; Rohdateien bleiben im Eingang") from None


# Parser, die den Auftraggeber einer Änderungsmeldung ohne Organisations-Liste aus der geänderten Bekanntmachung
# übernehmen können (``auftraggeber_des_originals``, Befund 11.12.2026; der Import schlägt ihn in der Datenbank nach)
MIT_AUFTRAGGEBER_DES_ORIGINALS = frozenset({doe.KENNUNG})


def parsen(kennung: str, rohdaten: bytes, abgerufen_am: datetime, veroeffentlicht_am: datetime | None, dateiname: str | None = None,
           auftraggeber_des_originals=None) -> Bekanntmachung:
    parser = parser_fuer(kennung)
    zusatz = {"auftraggeber_des_originals": auftraggeber_des_originals} if auftraggeber_des_originals is not None and kennung in MIT_AUFTRAGGEBER_DES_ORIGINALS else {}
    if _PARSER[kennung][1]:
        return parser(rohdaten, abgerufen_am, veroeffentlicht_am, dateiname=dateiname, **zusatz)
    return parser(rohdaten, abgerufen_am, veroeffentlicht_am, **zusatz)


def bekannte_quellen() -> frozenset[str]:
    return frozenset(_PARSER)


registrieren(doe.KENNUNG, doe.bekanntmachung_aus_datei)
registrieren(evergabe_online.KENNUNG, evergabe_online.bekanntmachung_aus_datei)
registrieren(dtvp.KENNUNG, dtvp.bekanntmachung_aus_datei)
registrieren(deutsche_evergabe.KENNUNG, deutsche_evergabe.bekanntmachung_aus_datei)
registrieren(meinauftrag_rib.KENNUNG, meinauftrag_rib.bekanntmachung_aus_datei)
registrieren(vergabe_landbw.KENNUNG, vergabe_landbw.bekanntmachung_aus_datei, mit_dateiname=True)
registrieren(vergabe_niedersachsen.KENNUNG, vergabe_niedersachsen.bekanntmachung_aus_datei)
registrieren(bayvebe.KENNUNG, bayvebe.bekanntmachung_aus_datei)
registrieren(vergabemarktplatz_brandenburg.KENNUNG, vergabemarktplatz_brandenburg.bekanntmachung_aus_datei)
registrieren(plattform_aumass.KENNUNG, plattform_aumass.bekanntmachung_aus_datei)
registrieren(evergabe_sachsen_anhalt.KENNUNG, evergabe_sachsen_anhalt.bekanntmachung_aus_datei, mit_dateiname=True)
registrieren(rib_informationen.KENNUNG, rib_informationen.bekanntmachung_aus_datei)
registrieren(xvergabe.KENNUNG, xvergabe.bekanntmachung_aus_datei, mit_dateiname=True)
registrieren(xvergabe.EVOPORTAL_KENNUNG, xvergabe.evoportal_aus_datei, mit_dateiname=True)
registrieren(swm_einkauf.KENNUNG, swm_einkauf.bekanntmachung_aus_datei)
registrieren(bsr_einkauf.KENNUNG, bsr_einkauf.bekanntmachung_aus_datei)
registrieren(stadtwerke_jena.KENNUNG, stadtwerke_jena.bekanntmachung_aus_datei)  # Welle 11
registrieren(vergabe_ahw.KENNUNG, vergabe_ahw.bekanntmachung_aus_datei)
registrieren(staatsanzeiger_eservices.KENNUNG, staatsanzeiger_eservices.bekanntmachung_aus_datei)
registrieren(lmbv_einkauf.KENNUNG, lmbv_einkauf.bekanntmachung_aus_datei)
registrieren(lingen_vergaben.KENNUNG, lingen_vergaben.bekanntmachung_aus_datei)  # Welle 12
for _kennung, _familie in kommunal_links.FAMILIEN.items():  # Kommunal-Linklisten (Wellen 10 bis 12)
    registrieren(_kennung, kommunal_zusatz.parser_erweitern(_kennung, kommunal_links.dateiparser(_familie)))
registrieren(had.KENNUNG, had.bekanntmachung_aus_datei)
registrieren(kommunal_ceasy.KENNUNG, kommunal_zusatz.parser_erweitern(kommunal_ceasy.KENNUNG, kommunal_ceasy.bekanntmachung_aus_datei))
registrieren(kommunal_dvv.KENNUNG, kommunal_dvv.bekanntmachung_aus_datei)
registrieren(kommunal_weblication.KENNUNG, kommunal_zusatz.parser_erweitern(kommunal_weblication.KENNUNG, kommunal_weblication.bekanntmachung_aus_datei))
registrieren(kommunal_geocms.KENNUNG, kommunal_geocms.bekanntmachung_aus_datei)
registrieren(kommunal_textbloecke.KENNUNG, kommunal_textbloecke.bekanntmachung_aus_datei)  # Welle 17
registrieren(evergabe_de.KENNUNG, evergabe_de.bekanntmachung_aus_datei)  # Welle 19
registrieren(aumass_websuche.KENNUNG, aumass_websuche.bekanntmachung_aus_datei)
registrieren(vergabe24_whitelabel.KENNUNG, vergabe24_whitelabel.bekanntmachung_aus_datei, mit_dateiname=True)  # Welle 20: Quell-ID im Dateinamen
registrieren(dab_kommunal.KENNUNG, dab_kommunal.bekanntmachung_aus_datei)  # Welle 21
registrieren(service_bund.KENNUNG, service_bund.bekanntmachung_aus_datei)  # Welle 22
registrieren(bi_medien.KENNUNG, bi_medien.bekanntmachung_aus_datei)  # Welle 43
registrieren(tu_dresden.KENNUNG, tu_dresden.bekanntmachung_aus_datei)  # Welle 47
registrieren(ted.KENNUNG, ted.bekanntmachung_aus_datei)  # Welle 66: eForms-Datei mit TED-Nummer
registrieren(aok_ausschreibungen.KENNUNG, aok_ausschreibungen.bekanntmachung_aus_datei)  # Welle 23: DTVP-Projektraum
registrieren(kommunal_cross7.KENNUNG, kommunal_cross7.bekanntmachung_aus_datei)  # Welle 31: Meldung als JSON
registrieren(kommunal_sammelpdf.KENNUNG, kommunal_sammelpdf.bekanntmachung_aus_datei)  # Welle 32: Tabellenzeile im Sammel-PDF
registrieren(kommunal_rss.KENNUNG, kommunal_rss.bekanntmachung_aus_datei)  # Welle 34: RSS-Item der Kategorie
registrieren(ratssysteme.KENNUNG, ratssysteme.bekanntmachung_aus_datei)  # Welle 56: Vergabebeschluss aus SessionNet (ZIP mit Vorlage)
registrieren(ratssysteme_allris.KENNUNG, ratssysteme_allris.bekanntmachung_aus_datei)  # Welle 58: Vergabebeschluss aus ALLRIS 4 (ZIP mit Vorlage)
registrieren(ratssysteme_oparl.KENNUNG, ratssysteme_oparl.bekanntmachung_aus_datei)  # Welle 64: Vergabebeschluss aus OParl (ZIP mit Paper-Objekt)
registrieren(ratssysteme_kommone.KENNUNG, ratssysteme_kommone.bekanntmachung_aus_datei)  # 17.12.2026: Vergabebeschluss aus SessionNet bei Komm.ONE
registrieren(kommunal_amtsblatt.KENNUNG, kommunal_amtsblatt.bekanntmachung_aus_datei)  # Welle 59: Vergabebeschluss aus einem Amtsblatt (ZIP mit Seite)
registrieren(kommunal_wittich.KENNUNG, kommunal_wittich.bekanntmachung_aus_datei)  # 14.12.2026: Vergabe aus einem RLP-Amtsblatt (Wittich-ePaper, ZIP mit Seite)
for _eva in eva_coindms.ADAPTER:  # e-VA-Bieterportale (Welle 9): Rohdatei ist die Tabellenzeile
    registrieren(_eva.kennung, _eva.aus_datei, mit_dateiname=True)  # 24.11.2026: „vergeben-…“ im Dateinamen
# RIB-Ansichten der Landesportale (Welle 8): RIB-Detailseiten unter der Kennung des Portals, dazu die eigenen
# Bekanntmachungen der Portale (Quell-ID mit Präfix im Dateinamen)
for _adapter in (rib_ansicht.ESchleswigHolsteinAdapter, rib_ansicht.VergabeplattformBerlinAdapter):
    registrieren(_adapter.kennung, _adapter.aus_datei, mit_dateiname=True)

# Welle 3: weitere Instanzen bekannter Familien (crawler/instanzen.py)
from ausschreibungen.crawler import instanzen  # noqa: E402

for _kennung, (_parser, _mit_dateiname) in instanzen.dateiparser().items():
    registrieren(_kennung, _parser, mit_dateiname=_mit_dateiname)

# 03.12.2026: neues AI-Vergabeportal (Flughafen Hamburg); liest auch die alten NetServer-Rohdateien
from ausschreibungen.crawler import ai_vergabeportal  # noqa: E402

for _kennung, (_parser, _mit_dateiname) in ai_vergabeportal.dateiparser().items():
    registrieren(_kennung, _parser, mit_dateiname=_mit_dateiname)
