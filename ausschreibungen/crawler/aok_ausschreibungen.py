"""Adapter Ausschreibungen und Aufträge der AOK-Krankenkassen (Liste im Fachportal für Arbeitgeber,
``aok.de/fk/tools/weitere-inhalte/ausschreibungen/``, Kennung ``aok-ausschreibungen``), Welle 23 (24.11.2026).

Befund 24.11.2026 (Fundort: Nachlese der Unternehmen, Klasse D, Kommunal-Scan): Die Seite ist eine Tabelle mit allen
386 Veröffentlichungen der AOKs, ohne Seitenwechsel im HTML (das „Mehr anzeigen“ blendet nur ein). Spalten:
Veröffentlicht, Frist, Bezeichnung, Typ („VgV Ausschreibung“, „VOB/A Vergebener Auftrag“, „VgV Beabsichtigte
Ausschreibung“ …), Veröffentlichende (die einzelne AOK). Jede Zeile verweist mit genau einem Link auf die Bekanntmachung
bei DTVP (``https://www.dtvp.de/Satellite/notice/<Ausschreibungs-ID>``); andere Ziele gab es nicht. Die Liste reicht bis
2019 zurück (155 Zeilen aus 2025), weil Zulassungsverfahren und „Open house“-Rabattverträge lange offen bleiben.

Abgleich mit dem Crawler-Stand vom 24.11.2026: 96 der 386 IDs lagen schon bei ``dtvp``, 290 nicht (DTVP zeigt in seiner
Übersicht nur einen Teil). Stichprobe 2019, 2024, 2025, 2026, kurze und lange IDs, ex ante und ex post: Jeder Projektraum
öffnet ohne Anmeldung. Die Liste ist deshalb ein Spiegel von ``dtvp`` (``config.spiegel_von``): Was die DTVP-Gruppe schon
hat, wird nur als Fundstelle vermerkt; das Übrige lädt der Adapter wie ``dtvp`` über ``/Center/notice/<ID>`` (Projektraum,
Verfahrensangaben, Bekanntmachungs-PDF) unter der eigenen Kennung, gelesen vom DTVP-Parser. Die Abrufe beim Projektraum
gehen an www.dtvp.de; der Spiegel läuft deshalb in der Kette von ``dtvp`` (keine eigene Kette, kein paralleler Zugriff).
"""

from __future__ import annotations

import re
from collections.abc import Iterator
from datetime import date, datetime

from ausschreibungen.crawler import begleit, dtvp
from ausschreibungen.crawler import html_hilfen as h
from ausschreibungen.crawler.basis import Modus
from ausschreibungen.model.schema import Bekanntmachung

KENNUNG = "aok-ausschreibungen"
LISTE = "https://www.aok.de/fk/tools/weitere-inhalte/ausschreibungen/"
VERWEIS = re.compile(r"^https?://(?:www\.)?dtvp\.de/(?:Satellite|Center)/notice/([A-Z0-9]{6,})(?:[/?#]|$)")
ANZAHL = re.compile(r"(\d[\d.]*)\s+Veröffentlichungen")


def zeilen(rohdaten: bytes) -> tuple[list[h.Eintrag], list[str]]:
    """Tabellenzeilen → (Einträge mit der DTVP-ID als Quell-ID, Bezeichnungen der Zeilen ohne DTVP-Verweis)."""
    doc = h.dokument(rohdaten)
    eintraege: list[h.Eintrag] = []
    fremd: list[str] = []
    for zeile in doc.xpath("//table//tr[td]"):
        zellen = zeile.xpath("./td")
        if len(zellen) < 5:
            continue
        titel = h.text(zellen[2])
        ziele = [VERWEIS.match(a) for a in zeile.xpath(".//a/@href")]
        treffer = next((m for m in ziele if m), None)
        if treffer is None:
            fremd.append(titel or "(ohne Bezeichnung)")
            continue
        eintraege.append(h.Eintrag(
            schluessel=treffer.group(1),
            veroeffentlicht_am=h.zeitpunkt_de(h.text(zellen[0])),
            daten={"titel": titel, "typ": h.text(zellen[3]), "veroeffentlichende": h.text(zellen[4])},
        ))
    return eintraege, fremd


def anzahl(rohdaten: bytes) -> int | None:
    m = ANZAHL.search(h.text(h.dokument(rohdaten)) or "")
    return int(m.group(1).replace(".", "")) if m else None


class AokAusschreibungenAdapter(dtvp.CosinexAdapter):
    """Liste von aok.de, Projektraum und Parser von DTVP (``basis``/``notice_praefix`` wie ``dtvp``)."""

    kennung = KENNUNG
    basis = dtvp.BASIS_URL
    notice_praefix = "/Center"
    # Das HTML ist nicht nach Datum geordnet (sortiert wird erst im Browser über ``data-order``); eine einzige Seite,
    # jedes Mal ganz gelesen
    liste_sortiert = False

    def __init__(self, konfiguration, abrufer) -> None:
        super().__init__(konfiguration, abrufer)
        self.ohne_dtvp: list[str] = []  # Zeilen, die nicht auf DTVP verweisen (24.11.2026: keine)

    def abschnitte(self):
        return [None]

    def seiten(self, abschnitt: str | None, modus: Modus, seit: date | None) -> Iterator[list[h.Eintrag]]:
        antwort = self.abrufer.get(LISTE)
        h.antwort_pruefen(antwort, "AOK-Liste")
        eintraege, fremd = zeilen(antwort.content)
        if not eintraege:
            raise RuntimeError(f"AOK-Liste ohne Zeilen mit DTVP-Verweis ({antwort.url}): Seite umgebaut?")
        self.ohne_dtvp = fremd
        yield eintraege

    def detail(self, eintrag: h.Eintrag) -> tuple[bytes, str, str]:
        quell_id = eintrag.quell_id
        antwort = self.abrufer.get(self.notice_url(quell_id))
        if "id.dtvp.de" in str(antwort.url) or "openid-connect" in str(antwort.url):
            raise RuntimeError(f"{quell_id}: Projektraum nur mit Anmeldung (keine Umgehung)")
        if antwort.status_code in dtvp.GELOESCHT:
            raise begleit.NichtMehrVorhanden(f"Projektraum {quell_id}: HTTP {antwort.status_code} für {antwort.url}")
        h.antwort_pruefen(antwort, f"Projektraum {quell_id}")
        gefunden = dtvp.ausschreibungs_id(antwort.content)
        if gefunden != quell_id:
            raise RuntimeError(f"{quell_id}: Projektraum nennt die Ausschreibungs-ID {gefunden!r} ({antwort.url})")
        if "Satellite/public/company/project/" in str(antwort.url):
            self._projekt_urls[quell_id] = str(antwort.url)
        self._letzte_url[quell_id] = str(antwort.url)
        return antwort.content, self.notice_url(quell_id), quell_id

    def gesamtzahl(self) -> tuple[int, str, int]:
        antwort = self.abrufer.get(LISTE)
        h.antwort_pruefen(antwort, "AOK-Liste")
        zahl = anzahl(antwort.content)
        if zahl is None:
            raise RuntimeError("Zahl der Veröffentlichungen nicht gefunden")
        return zahl, "Veröffentlichungen laut AOK-Liste („n Veröffentlichungen“), alle mit Verweis auf DTVP", 0


def notice_url(quell_id: str) -> str:
    return AokAusschreibungenAdapter.notice_url(quell_id)


def bekanntmachung_aus_datei(rohdaten: bytes, abgerufen_am: datetime, veroeffentlicht_am: datetime | None = None, **_) -> Bekanntmachung:
    return dtvp.bekanntmachung_aus_html(rohdaten, abgerufen_am, None, veroeffentlicht_am, kennung=KENNUNG, notice=notice_url)
