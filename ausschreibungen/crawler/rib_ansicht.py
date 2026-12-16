"""RIB-Ansichten der Landesportale (Welle 8, 14.11.2026): Schleswig-Holstein (e-vergabe-sh.de, Kennung
``e-vergabe-sh``) und Berlin (berlin.de/vergabeplattform, Kennung ``vergabeplattform-berlin``).

Befund 14.11.2026: Beide Portale führen eine eigene Liste der laufenden Verfahren, die Bekanntmachung selbst liegt
aber bei RIB meinauftrag. Jede Zeile verweist auf
``meinauftrag.rib.de/public/DetailsByPlatformIdAndTenderId/platformId/<p>/tenderId/<n>`` (SH Plattform 7, Berlin 2);
RIB leitet mit HTTP 302 auf ``/public/publications/<id>`` um, und ``<id>`` ist die Quell-ID von ``meinauftrag-rib``.
Stichproben: alle schon bei ``meinauftrag-rib`` geladen.

Die Portale sind deshalb Spiegel von ``meinauftrag-rib`` (``config.spiegel_von``): Der Adapter fragt je Zeile einmal
die Weiterleitung ab (ohne ihr zu folgen) und merkt sich die Zuordnung in der Status-Tabelle ``zuordnung``. Was
``meinauftrag-rib`` schon hat, wird nur als Fundstelle vermerkt; Unbekanntes lädt er wie ``meinauftrag-rib`` von der
RIB-Detailseite, unter der eigenen Kennung. Detail, Bekanntmachungs-PDF und Parser kommen von ``meinauftrag_rib``.

Eigene Inhalte der Portale (Befund 14.11.2026, angebunden am selben Tag) liegen nicht bei RIB und laufen als weitere
Abschnitte desselben Adapters, mit Quell-IDs ``<art>-<n>`` (RIB-IDs sind rein numerisch, Kollisionen ausgeschlossen):

* SH „Erteilte Aufträge“ (``/vergabeverfahren/erteilte-auftraege``, 524 Einträge, neueste zuerst, 10 je Seite):
  Detailseiten ``…/details/<n>/aut`` (aus der e-Vergabe, mit Formblatt-PDF der Vergabeinformation) und ``…/<n>/man``
  (von Hand erfasst, ohne PDF) → Vergabebekanntmachung (``aut-<n>``, ``man-<n>``).
* SH „Ankündigungen“ (``/vergabeverfahren/ankuendigungen``): Information nach § 20 Abs. 4 VOB/A über eine
  beabsichtigte Beschränkte Ausschreibung, mit PDF → Vorinformation (``ank-<n>``), wie „beabsichtigte“ bei DTVP.
* SH „Vorinformationen EU“: am 14.11.2026 leer, nicht angebunden.
* Berlin „Vorinformationen“ (``/vergabeplattform/veroeffentlichungen/vorinformationen/<n>``, mit eForms-PDF) →
  Vorinformation (``vi-<n>``).

Die Detailseiten nennen kein Veröffentlichungsdatum; es kommt aus der Liste („Online seit“) bzw. bei Berlin aus dem
„Zeitraum der Vorinformation“.
"""

from __future__ import annotations

import re
from collections.abc import Iterator
from datetime import date, datetime

from ausschreibungen.crawler import begleit
from ausschreibungen.crawler import html_hilfen as h
from ausschreibungen.crawler import meinauftrag_rib
from ausschreibungen.crawler.basis import Modus
from ausschreibungen.model.schema import Bekanntmachung

WEITERLEITUNG = "https://meinauftrag.rib.de/public/DetailsByPlatformIdAndTenderId/platformId/{plattform}/tenderId/{id}"
ZIEL = re.compile(r"/public/publications/(\d+)")
MAX_SEITEN = 100
EIGENE_ID = re.compile(r"^(aut|man|ank|vi)-(\d+)$")


def eigene_id(quell_id: str | None) -> tuple[str, str] | None:
    """(Art, Nummer) einer eigenen Portal-Bekanntmachung, sonst None (RIB-ID)."""
    m = EIGENE_ID.match(quell_id or "")
    return (m.group(1), m.group(2)) if m else None


class RibAnsichtAdapter(meinauftrag_rib.MeinauftragRibAdapter):
    """Gemeinsamer Teil: Zeilen der Portal-Liste → Quell-ID bei RIB → Einträge mit dieser Quell-ID; dazu die
    eigenen Abschnitte des Portals (``eigene_abschnitte``)."""

    kennung = ""
    plattform_id = 0
    eigene_abschnitte: tuple[str, ...] = ()

    def __init__(self, konfiguration, abrufer) -> None:
        super().__init__(konfiguration, abrufer)
        self._status = None
        self._zuordnung: dict[str, str] = {}
        self._abschnitt: str | None = None
        self._modus: Modus | None = None
        self.nicht_aufloesbar: list[str] = []
        self.abschnitt_fehler = []  # eigene Liste je Adapter (``_karten_seiten`` trägt einen Blätterabbruch ein)

    # Portale, deren RIB-Liste neueste zuerst führt und im inkrementellen Lauf an der ersten Seite ohne Neues endet (Berlin)
    rib_liste_inkrementell_sortiert = False

    @property
    def liste_sortiert(self) -> bool:
        # RIB-Liste: klein (SH 8 Seiten, Berlin 27), jede Nacht ganz gelesen, damit auch ältere Zeilen ihre Fundstelle
        # bekommen; abgefragt wird nur die Weiterleitung neuer Zeilen. Eigene Listen: neueste zuerst.
        # Berlin seit 16.12.2026 nur im vollen Lauf ganz (siehe ``VergabeplattformBerlinAdapter``)
        return self._abschnitt is not None or (self.rib_liste_inkrementell_sortiert and self._modus == "incremental")

    # --- portalspezifisch ---

    def listen_seiten(self) -> Iterator[bytes]:  # pragma: no cover - abstrakt
        raise NotImplementedError

    @staticmethod
    def zeilen(rohdaten: bytes) -> list[tuple[str, str | None, datetime | None]]:  # pragma: no cover - abstrakt
        """(Kennung im Portal, Titel, Online seit) je Zeile."""
        raise NotImplementedError

    def eigene_seiten(self, abschnitt: str) -> Iterator[list[h.Eintrag]]:  # pragma: no cover - abstrakt
        raise NotImplementedError

    @staticmethod
    def eigene_url(art: str, nummer: str) -> str:  # pragma: no cover - abstrakt
        raise NotImplementedError

    @staticmethod
    def eigene_pdf_links(inhalt: bytes) -> list[str]:  # pragma: no cover - abstrakt
        raise NotImplementedError

    @staticmethod
    def eigene_bekanntmachung(rohdaten: bytes, abgerufen_am: datetime, quell_id: str, veroeffentlicht_am: datetime | None = None) -> Bekanntmachung:  # pragma: no cover - abstrakt
        raise NotImplementedError

    eigene_kennzeichen = b""  # steht nur in der Detailansicht, nicht in Liste oder Fehlerseite

    # --- gemeinsam ---

    def abschnitte(self):
        return [None, *self.eigene_abschnitte]

    def list(self, status, modus: Modus, seit: date | None = None):
        self._status = status
        self._zuordnung = status.zuordnungen(self.kennung)
        yield from super().list(status, modus, seit)

    def detail(self, eintrag: h.Eintrag) -> tuple[bytes, str, str]:
        eigen = eigene_id(eintrag.quell_id)
        if eigen is None:
            return super().detail(eintrag)
        url = self.eigene_url(*eigen)
        antwort = self.abrufer.get(url)
        h.antwort_pruefen(antwort, f"Detail {eintrag.quell_id}")
        if self.eigene_kennzeichen not in antwort.content:
            raise RuntimeError(f"Detail {eintrag.quell_id}: keine Detailansicht (Antwort von {antwort.url}), Bekanntmachung nicht mehr abrufbar")
        return antwort.content, url, eintrag.quell_id

    def einzel_url(self, quell_id: str, version: int | None = None) -> str:
        eigen = eigene_id(quell_id)
        return self.eigene_url(*eigen) if eigen else super().einzel_url(quell_id, version)

    def begleitdateien(self, inhalt: bytes, quell_id: str) -> list[bytes]:
        if eigene_id(quell_id) is None:
            return super().begleitdateien(inhalt, quell_id)
        pdfs = []
        for url in self.eigene_pdf_links(inhalt):
            antwort = self.abrufer.get(url)
            h.antwort_pruefen(antwort, f"Bekanntmachungs-PDF {quell_id}")
            if not begleit.ist_pdf(antwort.content):
                raise RuntimeError(f"Bekanntmachungs-PDF {quell_id}: kein PDF ({antwort.headers.get('content-type')}): {antwort.text[:120]}")
            pdfs.append(antwort.content)
        return pdfs

    def begleitdateien_nachladen(self, rohdatei: bytes, quell_id: str) -> list[bytes]:
        # Die PDF-Links der Portale enthalten nur IDs (keine befristeten Schlüssel wie bei RIB)
        if eigene_id(quell_id) is None:
            return super().begleitdateien_nachladen(rohdatei, quell_id)
        return self.begleitdateien(rohdatei, quell_id)

    def weiterleitung_url(self, portal_id: str) -> str:
        return WEITERLEITUNG.format(plattform=self.plattform_id, id=portal_id)

    def aufloesen(self, portal_id: str) -> str | None:
        """Quell-ID bei RIB aus der Weiterleitung (ohne ihr zu folgen); None, wenn RIB nicht weiterleitet."""
        antwort = self.abrufer.get(self.weiterleitung_url(portal_id), follow_redirects=False)
        if antwort.status_code in (301, 302, 303, 307, 308):
            m = ZIEL.search(antwort.headers.get("location", ""))
            if m:
                return m.group(1)
        return None

    def seiten(self, abschnitt: str | None, modus: Modus, seit: date | None) -> Iterator[list[h.Eintrag]]:
        self._abschnitt, self._modus = abschnitt, modus
        if abschnitt is not None:
            yield from self.eigene_seiten(abschnitt)
            return
        for rohdaten in self.listen_seiten():
            eintraege, neu = [], []
            for portal_id, titel, online in self.zeilen(rohdaten):
                quell_id = self._zuordnung.get(portal_id)
                if quell_id is None:
                    quell_id = self.aufloesen(portal_id)
                    if quell_id is None:
                        self.nicht_aufloesbar.append(portal_id)
                        continue
                    self._zuordnung[portal_id] = quell_id
                    neu.append((portal_id, quell_id))
                eintraege.append(h.Eintrag(schluessel=quell_id, veroeffentlicht_am=online, daten={"titel": titel, "portal_id": portal_id}))
            if neu and self._status is not None:
                self._status.zuordnungen_merken(self.kennung, neu)
            yield eintraege

    @classmethod
    def eigene_id_aus_url(cls, url: str | None) -> str | None:  # pragma: no cover - abstrakt
        raise NotImplementedError

    @classmethod
    def parse(cls, rohdaten: bytes, abgerufen_am: datetime, quell_url: str, **kwargs) -> Bekanntmachung:
        eigen = cls.eigene_id_aus_url(quell_url)
        if eigen:
            return cls.eigene_bekanntmachung(rohdaten, abgerufen_am, eigen, kwargs.get("veroeffentlicht_am"))
        return meinauftrag_rib.bekanntmachung_aus_html(rohdaten, abgerufen_am, quell_url, kwargs.get("veroeffentlicht_am"), kennung=cls.kennung)

    @classmethod
    def aus_datei(cls, rohdaten: bytes, abgerufen_am: datetime, veroeffentlicht_am: datetime | None = None, dateiname: str | None = None, **_) -> Bekanntmachung:
        """Dateiparser für den Server-Import: eigene Bekanntmachungen tragen ihre Quell-ID im Dateinamen
        (``aut-<n>.html`` …), RIB-Detailseiten nennen sie selbst."""
        quell_id = dateiname.rsplit("/", 1)[-1].split(".", 1)[0] if dateiname else None
        if eigene_id(quell_id):
            return cls.eigene_bekanntmachung(rohdaten, abgerufen_am, quell_id, veroeffentlicht_am)
        return meinauftrag_rib.bekanntmachung_aus_datei(rohdaten, abgerufen_am, veroeffentlicht_am, kennung=cls.kennung)

    def gesamtzahl(self) -> tuple[int, str, int]:
        raise RuntimeError("Portal nennt keine Gesamtzahl der verlinkten RIB-Bekanntmachungen")


# --- Schleswig-Holstein ---------------------------------------------------------------------------------------------

SH_BASIS = "https://www.e-vergabe-sh.de"
SH_LISTE = f"{SH_BASIS}/vergabeverfahren/aktuelle-vergabeverfahren"
SH_ANZAHL = re.compile(r"Ergebnisse:\s*\d+\s*bis\s*\d+\s*von\s*(\d+)")


def sh_zeilen(rohdaten: bytes) -> list[tuple[str, str | None, datetime | None]]:
    doc = h.dokument(rohdaten)
    ergebnis = []
    for knoten in doc.xpath("//article[contains(@class,'data-table__row')]//*[@data-item-id]"):
        datum = h.erstes(knoten, ".//div[contains(@class,'data-table__date-row')][span[contains(@class,'date-label')][starts-with(normalize-space(),'Online seit')]]/span[contains(@class,'date-value')]")
        ergebnis.append((knoten.get("data-item-id"), h.text(h.erstes(knoten, ".//div[contains(@class,'data-table__cell--title')]")), h.zeitpunkt_de(h.text(datum))))
    return ergebnis


def sh_seitenlinks(rohdaten: bytes) -> dict[int, str]:
    doc = h.dokument(rohdaten)
    links = {}
    for a in doc.xpath("//nav[contains(@class,'pagination')]//a[contains(@class,'pagination__link')][@href]"):
        m = re.match(r"Seite (\d+)$", a.get("aria-label") or "")
        if m:
            links[int(m.group(1))] = SH_BASIS + a.get("href") if a.get("href").startswith("/") else a.get("href")
    return links


SH_ERTEILT = f"{SH_BASIS}/vergabeverfahren/erteilte-auftraege"
SH_ANKUENDIGUNGEN = f"{SH_BASIS}/vergabeverfahren/ankuendigungen"
SH_EIGENE_LISTEN = {"erteilt": SH_ERTEILT, "ankuendigung": SH_ANKUENDIGUNGEN}
SH_DETAIL_LINK = re.compile(r"/vergabeverfahren/(?:erteilte-auftraege/details/(\d+)/(aut|man)|ankuendigungen/details/(\d+))(?:[/?#]|$)")
SH_ONLINE = ".//div[contains(@class,'data-table__date-row')][span[contains(@class,'date-label')][starts-with(normalize-space(),'Online seit')]]/span[contains(@class,'date-value')]"


def sh_eigene_id(url: str | None) -> str | None:
    m = SH_DETAIL_LINK.search(url or "")
    if not m:
        return None
    return f"{m.group(2)}-{m.group(1)}" if m.group(1) else f"ank-{m.group(3)}"


def sh_eigene_url(art: str, nummer: str) -> str:
    return f"{SH_ANKUENDIGUNGEN}/details/{nummer}" if art == "ank" else f"{SH_ERTEILT}/details/{nummer}/{art}"


def sh_eigene_zeilen(rohdaten: bytes) -> list[h.Eintrag]:
    """Zeilen der Listen „Erteilte Aufträge“ und „Ankündigungen“ (je Zeile ein Link ``a.data-table__row``)."""
    eintraege = []
    for zeile in h.dokument(rohdaten).xpath("//a[contains(@class,'data-table__row')][@href]"):
        quell_id = sh_eigene_id(zeile.get("href"))
        if quell_id is None:
            continue
        titel = h.text(h.erstes(zeile, ".//div[contains(@class,'data-table__cell--title')]"))
        eintraege.append(h.Eintrag(schluessel=quell_id, veroeffentlicht_am=h.zeitpunkt_de(h.text(h.erstes(zeile, SH_ONLINE))), daten={"titel": titel}))
    return eintraege


def sh_pdf_links(inhalt: bytes) -> list[str]:
    """„Formulare“ (erteilte Aufträge aus der e-Vergabe) bzw. „Bekanntmachung“ (Ankündigungen): PDF-Links der Detailansicht."""
    links = h.dokument(inhalt).xpath("//div[contains(@class,'data-table--detail')]//a[contains(@class,'data-detail__file')]/@href")
    return [l for l in dict.fromkeys(links) if l.startswith("http")]


def _sh_felder(doc) -> dict[str, object]:
    """Beschriftung (ohne Doppelpunkt) → Wertzelle der Detailansicht."""
    felder = {}
    for zeile in doc.xpath("//div[contains(@class,'data-table--detail')]//div[contains(@class,'data-table__row--detail')]"):
        name = h.text(h.erstes(zeile, "./div[contains(@class,'data-table__cell--label')]"))
        wert = h.erstes(zeile, "./div[contains(@class,'data-table__cell--value')]")
        if name and wert is not None:
            felder.setdefault(name.rstrip(":").strip(), wert)
    return felder


def _sh_vergabestelle(zelle) -> tuple[str | None, object, object]:
    """Name, Anschrift, Kontakt aus der Zelle „Vergabestelle“ (Zeilen: Name, Straße, PLZ Ort, Telefon, Telefax, E-Mail)."""
    zeilen = [z for z in h.zeilen(zelle)] if zelle is not None else []
    werte = {}
    anschrift = []
    for z in zeilen:
        m = re.match(r"^(Telefon|Telefax|E-Mail)\s*:\s*(.*)$", z)
        if m:
            werte[m.group(1)] = m.group(2).strip() or None
        else:
            anschrift.append(z)
    name = anschrift[0] if anschrift else None
    return name, h.adresse_aus_zeilen(anschrift[1:]), h.kontakt(telefon=werte.get("Telefon"), email=werte.get("E-Mail"))


def sh_bekanntmachung_aus_html(rohdaten: bytes, abgerufen_am: datetime, quell_id: str, veroeffentlicht_am: datetime | None = None) -> Bekanntmachung:
    eigen = eigene_id(quell_id)
    if eigen is None or eigen[0] not in ("aut", "man", "ank"):
        raise ValueError(f"e-vergabe-sh: {quell_id!r} ist keine eigene Bekanntmachung (aut-, man-, ank-)")
    doc = h.dokument(rohdaten)
    tabelle = h.erstes(doc, "//div[contains(@class,'data-table--detail')]")
    if tabelle is None:
        raise ValueError(f"e-vergabe-sh {quell_id}: keine Detailansicht")
    f = _sh_felder(doc)
    name, anschrift, kontakt = _sh_vergabestelle(f.get("Vergabestelle"))
    ort = h.text(f.get("Ausführungsort"))
    if eigen[0] == "ank":
        # Information nach § 20 Abs. 4 VOB/A über eine beabsichtigte Beschränkte Ausschreibung (Hinweis der Liste,
        # Titel des PDFs „…_Ankuendigung_einer_beschraenkten_Ausschreibung…“); die Detailansicht nennt das Verfahren nicht
        pdf = " ".join(h.text(a) or "" for a in tabelle.xpath(".//a[contains(@class,'data-detail__file')]"))
        beschraenkt = bool(re.search(r"beschr(?:ae|ä)nkten?_?\s*Ausschreibung", pdf, re.I))
        art, verfahren, ordnung = "vorinformation", "Beschränkte Ausschreibung" if beschraenkt else None, "VOB/A" if beschraenkt else None
    else:
        verfahren = h.text(f.get("Vergabeverfahren"))
        art, ordnung = "vergabebekanntmachung", h.vergabeordnung(verfahren)
    return h.bekanntmachung(
        rohdaten,
        quelle=ESchleswigHolsteinAdapter.kennung,
        quell_id=quell_id,
        quell_url=sh_eigene_url(*eigen),
        abgerufen_am=abgerufen_am,
        bekanntmachungsart=art,
        titel=h.text(f.get("Leistung")) or h.text(h.erstes(doc, "//header[contains(@class,'data-detail__header')]//h2")),
        auftraggeber_name=name,
        auftraggeber=anschrift,
        kontakt=kontakt,
        referenznummer=h.text(f.get("Vergabenummer")),
        verfahrensart=verfahren,
        verfahrensart_eforms=None if art == "vorinformation" else h.verfahrensart_eforms(verfahren),
        vergabeordnung=ordnung,
        ausfuehrungsorte=[ort] if ort else [],
        ausfuehrungsbeginn=h.datum_de(h.text(f.get("Ausführungsfrist (Von)"))),
        ausfuehrungsende=h.datum_de(h.text(f.get("Ausführungsfrist (Bis)"))),
        # Die Detailansicht nennt keine Kategorie; VOB/A heißt Bauleistung, sonst bleibt sie offen
        auftragsart=h.auftragsart(ordnung if ordnung in ("VOB/A", "VOB/A-EU") else None),
        veroeffentlicht_am=veroeffentlicht_am,
        volltext=h.volltext(tabelle, entfernen=(".//div[contains(@class,'data-table__footer')]",)),
        volltext_quelle="seite",
        land="DE",
    )


class ESchleswigHolsteinAdapter(RibAnsichtAdapter):
    kennung = "e-vergabe-sh"
    plattform_id = 7
    eigene_abschnitte = ("erteilt", "ankuendigung")
    eigene_kennzeichen = b"data-table--detail"

    zeilen = staticmethod(sh_zeilen)
    eigene_url = staticmethod(sh_eigene_url)
    eigene_pdf_links = staticmethod(sh_pdf_links)
    eigene_bekanntmachung = staticmethod(sh_bekanntmachung_aus_html)

    @classmethod
    def eigene_id_aus_url(cls, url: str | None) -> str | None:
        return sh_eigene_id(url)

    def _seiten_ab(self, start: str) -> Iterator[bytes]:
        # Weitere Seiten liefern Zeilen nur mit Referer der vorigen Seite (Befund 14.11.2026: ohne ihn leer)
        url, vorige, nummer = start, None, 1
        for _ in range(MAX_SEITEN):
            antwort = self.abrufer.get(url, headers={"Referer": vorige} if vorige else None)
            h.antwort_pruefen(antwort, f"Liste {start} Seite {nummer}")
            yield antwort.content
            weiter = sh_seitenlinks(antwort.content).get(nummer + 1)
            if not weiter:
                return
            url, vorige, nummer = weiter, url, nummer + 1

    def listen_seiten(self) -> Iterator[bytes]:
        yield from self._seiten_ab(SH_LISTE)

    def eigene_seiten(self, abschnitt: str) -> Iterator[list[h.Eintrag]]:
        for rohdaten in self._seiten_ab(SH_EIGENE_LISTEN[abschnitt]):
            yield sh_eigene_zeilen(rohdaten)

    def gesamtzahl(self) -> tuple[int, str, int]:
        antwort = self.abrufer.get(SH_LISTE)
        h.antwort_pruefen(antwort, "Liste Seite 1")
        m = SH_ANZAHL.search(h.text(h.dokument(antwort.content)) or "")
        if not m:
            raise RuntimeError("Trefferzahl nicht gefunden")
        return int(m.group(1)), "aktuelle Vergabeverfahren laut Liste („Ergebnisse: … von n“)", 0


# --- Berlin ---------------------------------------------------------------------------------------------------------

BE_BASIS = "https://www.berlin.de"
BE_LISTE = f"{BE_BASIS}/vergabeplattform/veroeffentlichungen/bekanntmachungen/?start={{start}}"
BE_SEITE = 10
BE_INKREMENTELL_SEITEN = 8  # inkrementell höchstens 80 Zeilen je Liste (403 kam ab ?start=110, Befund 16.12.2026)
BE_LINK = re.compile(r"platformId/(\d+)/tenderId/(\d+)")


def be_zeilen(rohdaten: bytes) -> list[tuple[str, str | None, datetime | None]]:
    doc = h.dokument(rohdaten)
    ergebnis = []
    for karte in doc.xpath("//ol[contains(@class,'search-results')]/li/article[@data-id]"):
        link = h.erstes(karte, ".//*[@data-href][contains(@data-href,'tenderId')]/@data-href") or ""
        m = BE_LINK.search(link)
        if not m:
            continue
        online = h.text(h.erstes(karte, ".//div[contains(@class,'card__footer')]//div[contains(@class,'left')]"))
        ergebnis.append((m.group(2), h.text(h.erstes(karte, ".//h3[contains(@class,'title')]")), h.zeitpunkt_de(online)))
    return ergebnis


BE_VORINFORMATIONEN = f"{BE_BASIS}/vergabeplattform/veroeffentlichungen/vorinformationen/"
BE_VI_LINK = re.compile(r"/vergabeplattform/veroeffentlichungen/vorinformationen/(\d+)(?:[/?#]|$)")
BE_ZEITRAUM = re.compile(r"(\d{1,2}\.\d{1,2}\.\d{4})\s*-\s*(\d{1,2}\.\d{1,2}\.\d{4})")


def be_eigene_id(url: str | None) -> str | None:
    m = BE_VI_LINK.search(url or "")
    return f"vi-{m.group(1)}" if m else None


def be_eigene_url(art: str, nummer: str) -> str:
    return f"{BE_VORINFORMATIONEN}{nummer}"


def be_vi_zeilen(rohdaten: bytes) -> list[h.Eintrag]:
    """Karten der Liste „Vorinformationen“; die Liste nennt kein Datum (nur die voraussichtliche Ausführungsfrist)."""
    eintraege = []
    for karte in h.dokument(rohdaten).xpath("//ol[contains(@class,'search-results')]/li/article[@data-id]"):
        quell_id = f"vi-{karte.get('data-id')}" if (karte.get("data-id") or "").isdigit() else None
        if quell_id:
            eintraege.append(h.Eintrag(schluessel=quell_id, daten={"titel": h.text(h.erstes(karte, ".//h3[contains(@class,'title')]"))}))
    return eintraege


def be_pdf_links(inhalt: bytes) -> list[str]:
    links = h.dokument(inhalt).xpath("//div[@id='layout-grid__area--maincontent']//dl//a[contains(@href,'vorinformation.pdf')]/@href")
    return [l for l in dict.fromkeys(links) if l.startswith("http")]


def be_titel_aus_pdf(pdf_text: str) -> str | None:
    """Gegenstand aus dem eForms-PDF einer Vorinformation („2.1 Verfahren“ → „Titel :“), None ohne diese Angabe.

    09.12.2026: „Maßnahme“ der Portalseite ist eine Sammelbezeichnung der Vergabestelle („Einkauf 2026“, „Bauunterhaltsmaßnahmen
    FM“); der Gegenstand steht nur im PDF (vi-835: „MfN-41-2026, Trockenfischsammlung des Museums für Naturkunde Berlin“). Weiche
    Trennstriche stehen dort für Bindestriche."""
    zeilen = pdf_text.splitlines()
    for i, z in enumerate(zeilen):
        if z.strip() != "2.1 Verfahren":
            continue
        for j in range(i + 1, min(i + 4, len(zeilen))):
            if m := re.match(r"Titel\s*:\s*(.+)", zeilen[j].strip()):
                teile = [m.group(1)]
                for f in zeilen[j + 1:j + 4]:
                    if not f.strip() or re.match(r"[^:]{1,60}\s:\s", f.strip()):
                        break
                    teile.append(f.strip())
                return h.norm(" ".join(teile).replace("\xad", "-")) or None
    return None


def _be_felder(doc) -> dict[str, object]:
    felder = {}
    for dt in doc.xpath("//div[@id='layout-grid__area--maincontent']//dl/dt"):
        dd = h.erstes(dt, "following-sibling::dd[1]")
        name = h.text(dt)
        if name and dd is not None:
            felder.setdefault(name, dd)
    return felder


def be_bekanntmachung_aus_html(rohdaten: bytes, abgerufen_am: datetime, quell_id: str, veroeffentlicht_am: datetime | None = None) -> Bekanntmachung:
    eigen = eigene_id(quell_id)
    if eigen is None or eigen[0] != "vi":
        raise ValueError(f"vergabeplattform-berlin: {quell_id!r} ist keine eigene Bekanntmachung (vi-)")
    doc = h.dokument(rohdaten)
    bereich = h.erstes(doc, "//div[@id='layout-grid__area--maincontent']")
    if bereich is None or h.erstes(bereich, ".//dl") is None:
        raise ValueError(f"vergabeplattform-berlin {quell_id}: keine Detailansicht")
    f = _be_felder(doc)
    ort = h.text(f.get("Ort der Maßnahme"))
    frist = BE_ZEITRAUM.search(h.text(f.get("Voraussichtliche Ausführungsfrist")) or "")
    ueberschrift = h.text(h.erstes(bereich, ".//h1")) or ""
    return h.bekanntmachung(
        rohdaten,
        quelle=VergabeplattformBerlinAdapter.kennung,
        quell_id=quell_id,
        quell_url=be_eigene_url(*eigen),
        abgerufen_am=abgerufen_am,
        bekanntmachungsart="vorinformation",
        titel=h.text(f.get("Maßnahme")) or ueberschrift.removeprefix("Vorinformation - ") or None,
        auftraggeber_name=h.text(f.get("Vergabestelle")),
        ausfuehrungsorte=[ort] if ort else [],
        ausfuehrungsbeginn=h.datum_de(frist.group(1)) if frist else None,
        ausfuehrungsende=h.datum_de(frist.group(2)) if frist else None,
        # Die Liste nennt kein Datum; der Beginn des Zeitraums der Vorinformation ist keine Veröffentlichung (29.11.2026)
        veroeffentlicht_am=None,
        volltext=h.volltext(bereich, entfernen=(".//section",)),
        volltext_quelle="seite",
        land="DE",
    )


class VergabeplattformBerlinAdapter(RibAnsichtAdapter):
    kennung = "vergabeplattform-berlin"
    plattform_id = 2
    eigene_abschnitte = ("vorinformation",)
    eigene_kennzeichen = b"list--horizontal"
    # Befund 16.12.2026 (Nachtläufe 14./15.12.): Die Bekanntmachungsliste (rund 27 Seiten zu 10, „Online seit“ neueste zuerst) wurde
    # jede Nacht ganz gelesen; berlin.de antwortete ab ?start=110 (14.12.) bzw. ?start=190 (15.12.) mit HTTP 403 (BunnyCDN Shield),
    # Kette rc=1. Am 15.12. waren unter 179 gesehenen Zeilen 4 neue Fundstellen und 3 neue Bekanntmachungen. Jetzt endet der
    # inkrementelle Lauf an der ersten Seite ohne Neues und liest höchstens BE_INKREMENTELL_SEITEN Seiten (unter der früheren
    # 403-Grenze); der volle Lauf (``--full``) liest weiter alles. Keine Umgehung der Sperre.
    rib_liste_inkrementell_sortiert = True

    zeilen = staticmethod(be_zeilen)
    eigene_url = staticmethod(be_eigene_url)
    eigene_pdf_links = staticmethod(be_pdf_links)
    eigene_bekanntmachung = staticmethod(be_bekanntmachung_aus_html)

    @classmethod
    def eigene_id_aus_url(cls, url: str | None) -> str | None:
        return be_eigene_id(url)

    def _karten_seiten(self, vorlage: str, zeilen) -> Iterator:
        hoechstens = BE_INKREMENTELL_SEITEN if self._modus == "incremental" else MAX_SEITEN
        for nummer in range(hoechstens):
            antwort = self.abrufer.get(vorlage.format(start=nummer * BE_SEITE))
            if nummer and antwort.status_code != 200:
                # Befund 15.12.2026 (Nachtlauf 14.12.): ?start=110 kam mit HTTP 403 (BunnyCDN Shield), am Vormittag mit 200 und
                # 10 Einträgen – keine Blättergrenze. Vorher endete der ganze Lauf mit Traceback. Jetzt: nicht weiter blättern, die
                # schon gelesenen Seiten bleiben, der Abbruch steht als Abschnittsfehler im Lauf (Status ``fehler``), keine Umgehung.
                self.abschnitt_fehler.append(f"{self._abschnitt or 'bekanntmachungen'}: Liste ab {nummer * BE_SEITE}: HTTP {antwort.status_code} für {antwort.url}, Blättern beendet")
                return
            h.antwort_pruefen(antwort, f"Liste ab {nummer * BE_SEITE}")
            yield zeilen(antwort.content)
            karten = h.dokument(antwort.content).xpath("//ol[contains(@class,'search-results')]/li/article[@data-id]")
            if len(karten) < BE_SEITE:
                return

    def listen_seiten(self) -> Iterator[bytes]:
        yield from self._karten_seiten(BE_LISTE, lambda inhalt: inhalt)

    def eigene_seiten(self, abschnitt: str) -> Iterator[list[h.Eintrag]]:
        yield from self._karten_seiten(BE_VORINFORMATIONEN + "?start={start}", be_vi_zeilen)
