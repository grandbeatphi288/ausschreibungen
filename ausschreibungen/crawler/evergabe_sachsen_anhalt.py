"""Adapter eVergabe-Portal Sachsen-Anhalt (evergabe.sachsen-anhalt.de, Kennung ``evergabe-sachsen-anhalt``),
Welle 8 (14.11.2026).

Zugang (Befund 14.11.2026, ohne Browser): Das Landesportal (TYPO3) bindet die Recherche des Bürger- und
Unternehmensservice (BUS) ein, Elemente mit Klassen ``tsaid_*``. Alle Abrufe laufen über
``/recherche-aktueller-vergaben?idp=<Base64>``; ``idp`` ist der base64-kodierte Pfad mit Abfrage der Recherche,
etwa ``/215085405?tsaid_show04=20&tsaid_index04=20&…`` (Liste) oder ``/215085407?tsaid_p010t00=<id>&tsaid_c=00
&tsaid_s=01`` (Einzelansicht, so verlinkt die Startseite des Portals). Ohne Suchbegriff liefert die Recherche
alle aktuellen Vergaben, 20 je Seite („1 - 20 / 650“), neueste zuerst; die Seitenlinks (``a.tsaid_page``,
``aria-label="Seite n"``) tragen eine Prüfsumme und werden deshalb aus der Seite übernommen, nicht gebaut.
Weder Liste noch Einzelansicht brauchen eine Sitzung.

Die Einzelansicht (``tsaid_QueryElementSingleViewEvTender``) nennt nur Eckdaten: Ausschreibungsgegenstand,
Verfallsdatum (Angebotsfrist), Bewerbungsfrist, Vergabestelle, Ort der Leistungserbringung, Verfahrensart,
Veröffentlichungsdatum und „Weiterführende Informationen“, einen Link auf die Vergabeplattform des Verfahrens
(Befund 14.11.: meist evergabe.de, Klasse ``tsaid_TenderSourceXVergabe``, daneben evergabe-online.de; in der
Liste stehen auch Vorinformationen, Verfahrensart „Vorinformation“). Vergabenummer, Beschreibung und CPV-Codes
fehlen in der Quelle. Die Ansicht enthält ihre eigene Kennung nicht; der Dateiname der Rohdatei ist deshalb die
Kennung (wie bei vergabe-landbw), der Server-Import übergibt ihn dem Parser.

Zweiter Abschnitt (24.11.2026, Ex-post gleichberechtigt): vergebene Aufträge aus den beiden Sammel-PDFs der Seite
``/auftragserteilungen-binnenmarktrelevanz`` (§ 20 VOB/A, § 30 UVgO), je Tabellenzeile eine Vergabebekanntmachung;
Lesen, Quell-ID ``zuschlag-…`` und Rohdatei (ZIP) in ``sachsen_anhalt_zuschlag``.

Dritter Abschnitt (25.11.2026): Ankündigungen beabsichtigter Vergaben (ex ante, Binnenmarktrelevanz) auf derselben Seite,
je Datei eine Vorinformation; Lesen, Quell-ID ``ankuendigung-…`` und Rohdatei (ZIP) in ``sachsen_anhalt_ankuendigung``.
"""

from __future__ import annotations

import base64
import re
from collections.abc import Iterable, Iterator
from datetime import date, datetime
from urllib.parse import parse_qs, urlsplit

from ausschreibungen.crawler import begleit
from ausschreibungen.crawler import html_hilfen as h
from ausschreibungen.crawler import kommunal_dvv as kd
from ausschreibungen.crawler import sachsen_anhalt_ankuendigung as sa
from ausschreibungen.crawler import sachsen_anhalt_zuschlag as sz
from ausschreibungen.crawler.basis import Modus
from ausschreibungen.model.schema import Bekanntmachung

KENNUNG = "evergabe-sachsen-anhalt"
BASIS_URL = "https://evergabe.sachsen-anhalt.de"
RECHERCHE = f"{BASIS_URL}/recherche-aktueller-vergaben"
# Erste Seite ohne Suchbegriff (wie das abgeschickte, leere Suchformular)
ERSTE_SEITE = "/215085405?CHARSET=&tsaid_p010s00=&tsaid_c=00&tsaid_s=01&tsaid_qid=215085405"
EINZEL = "/215085407?tsaid_p010t00={id}&tsaid_c=00&tsaid_s=01"
ID = re.compile(r"tsaid_p0[14]0t00=(\d+)")
ANZAHL = re.compile(r"(\d+)\s*-\s*(\d+)\s*/\s*(\d+)")
ANSICHT = b"tsaid_QueryElementSingleViewEvTender"
MAX_SEITEN = 200


def idp(pfad: str) -> str:
    return base64.b64encode(pfad.encode("utf-8")).decode("ascii")


def idp_lesen(url: str) -> str | None:
    """Pfad mit Abfrage aus dem ``idp``-Parameter einer Recherche-URL."""
    wert = (parse_qs(urlsplit(url).query).get("idp") or [None])[0]
    if not wert:
        return None
    try:
        return base64.b64decode(wert + "=" * (-len(wert) % 4)).decode("utf-8")
    except ValueError:
        return None


def recherche_url(pfad: str) -> str:
    return f"{RECHERCHE}?idp={idp(pfad)}"


def detail_url(quell_id: str) -> str:
    return recherche_url(EINZEL.format(id=quell_id))


def quell_id_aus_url(url: str | None) -> str | None:
    m = ID.search(idp_lesen(url) or "") if url else None
    return m.group(1) if m else None


def trefferliste(rohdaten: bytes) -> list[h.Eintrag]:
    doc = h.dokument(rohdaten)
    eintraege: dict[str, h.Eintrag] = {}
    for zeile in doc.xpath("//div[contains(@class,'tsaid_QueryElementListEvTender')]//tbody/tr[td[contains(@class,'tsaid_TOPIC')]]"):
        link = h.erstes(zeile, "./td[contains(@class,'tsaid_TOPIC')]//a/@href")
        quell_id = quell_id_aus_url(f"{BASIS_URL}{link}") if link else None
        if not quell_id or quell_id in eintraege:
            continue
        eintraege[quell_id] = h.Eintrag(
            schluessel=quell_id,
            veroeffentlicht_am=h.zeitpunkt_de(h.text(h.erstes(zeile, "./td[contains(@class,'tsaid_RELEASEDATE')]"))),
            daten={"titel": h.text(h.erstes(zeile, "./td[contains(@class,'tsaid_TOPIC')]"))},
        )
    return list(eintraege.values())


def seitenlinks(rohdaten: bytes) -> dict[int, str]:
    """Seitennummer → absolute URL der Seitenlinks unter der Liste."""
    doc = h.dokument(rohdaten)
    links = {}
    for a in doc.xpath("//div[contains(@class,'tsaid_pager')]//a[contains(@class,'tsaid_page')]"):
        nummer = h.text(a)
        if nummer and nummer.isdigit() and a.get("href"):
            links[int(nummer)] = f"{BASIS_URL}{a.get('href')}" if a.get("href").startswith("/") else a.get("href")
    return links


def gesamt_aus_liste(rohdaten: bytes) -> int | None:
    doc = h.dokument(rohdaten)
    m = ANZAHL.search(h.text(h.erstes(doc, "//div[contains(@class,'tsaid_pageDescription')]")) or "")
    return int(m.group(3)) if m else None


class EvergabeSachsenAnhaltAdapter(h.ListenAdapter):
    kennung = KENNUNG
    # Die Liste ist klein (rund 33 Seiten); sie wird jede Nacht ganz gelesen, Details nur für Unbekanntes.
    liste_sortiert = False
    abschnitte_einzeln = True  # scheitert ein Abschnitt (Recherche, Sammel-PDFs, Ankündigungen), laufen die anderen weiter

    def abschnitte(self) -> Iterable[str | None]:
        return [None, sz.SEITE, sa.ABSCHNITT]

    def _ankuendigungen(self) -> list[sa.Listeneintrag]:
        antwort = self.abrufer.get(sa.SEITE)
        h.antwort_pruefen(antwort, "Seite Auftragserteilungen (Ankündigungen)")
        eintraege = sa.listeneintraege(antwort.content, str(antwort.url))
        if not eintraege:
            raise RuntimeError(f"{sa.SEITE}: keine Dateien im Ordner Binnenmarktrelevanz (Aufbau geändert?)")
        return eintraege

    def _ankuendigung_laden(self, e: sa.Listeneintrag) -> bytes:
        antwort = self.abrufer.get(e.datei)
        if antwort.status_code in (404, 410):
            raise begleit.NichtMehrVorhanden(f"{e.datei}: HTTP {antwort.status_code}")
        h.antwort_pruefen(antwort, f"Ankündigung {e.datei}")
        if not (begleit.ist_pdf(antwort.content) or sa.ist_docx(antwort.content)):
            raise RuntimeError(f"{e.datei}: weder PDF noch Word-Dokument ({antwort.headers.get('content-type')})")
        return sa.buendel(e, antwort.content)

    def _pdf(self, url: str) -> bytes:
        antwort = self.abrufer.get(url)
        h.antwort_pruefen(antwort, f"Sammel-PDF {url}")
        if not begleit.ist_pdf(antwort.content):
            raise RuntimeError(f"Sammel-PDF {url}: kein PDF ({antwort.headers.get('content-type')})")
        return antwort.content

    def _zuschlag_seiten(self) -> Iterator[list[h.Eintrag]]:
        antwort = self.abrufer.get(sz.SEITE)
        h.antwort_pruefen(antwort, "Seite Auftragserteilungen")
        links = sz.pdf_links(antwort.content, str(antwort.url))
        if not links:
            raise RuntimeError(f"{sz.SEITE}: keine Sammel-PDFs „vergebene Aufträge“ (Aufbau geändert?)")
        for link in links:
            pdf = self._pdf(link)
            zeilen = sz.eindeutig(sz.zeilen_des_pdfs(pdf))
            if not zeilen:
                raise RuntimeError(f"{link}: keine Tabellenzeilen gelesen (Aufbau geändert?)")
            self.__dict__.setdefault("_pdfs", {})[link] = pdf
            yield [h.Eintrag(schluessel=qid, veroeffentlicht_am=kd._berlin(z.datum), daten={"liste": link, "titel": z.text("gegenstand")})
                   for qid, z in zeilen.items()]

    def seiten(self, abschnitt: str | None, modus: Modus, seit: date | None) -> Iterator[list[h.Eintrag]]:
        if abschnitt == sz.SEITE:
            yield from self._zuschlag_seiten()
            return
        if abschnitt == sa.ABSCHNITT:
            yield [h.Eintrag(schluessel=e.quell_id,  # ohne Datum: es steht nur im Dateinamen (29.11.2026)
                             daten={"ankuendigung": e.html, "basis": sa.SEITE, "titel": e.gegenstand})
                   for e in self._ankuendigungen()]
            return
        url, nummer = recherche_url(ERSTE_SEITE), 1
        for _ in range(MAX_SEITEN):
            antwort = self.abrufer.get(url)
            h.antwort_pruefen(antwort, f"Liste Seite {nummer}")
            yield trefferliste(antwort.content)
            weiter = seitenlinks(antwort.content).get(nummer + 1)
            if not weiter:
                return
            url, nummer = weiter, nummer + 1

    def detail(self, eintrag: h.Eintrag) -> tuple[bytes, str, str]:
        if li := eintrag.daten.get("ankuendigung"):  # Datei im Ordner Binnenmarktrelevanz
            a = sa.aus_html(li, eintrag.daten.get("basis") or sa.SEITE)
            if a is None or a.quell_id != eintrag.quell_id:
                raise RuntimeError(f"{eintrag.quell_id}: Listeneintrag nicht lesbar")
            return self._ankuendigung_laden(a), a.datei, a.quell_id
        if liste := eintrag.daten.get("liste"):  # Zeile eines Sammel-PDFs
            pdf = self.__dict__.get("_pdfs", {}).get(liste) or self._pdf(liste)
            return sz.buendel(liste, eintrag.quell_id, pdf), f"{liste}#{eintrag.quell_id}", eintrag.quell_id
        url = detail_url(eintrag.quell_id)
        antwort = self.abrufer.get(url)
        h.antwort_pruefen(antwort, f"Detail {eintrag.quell_id}")
        if ANSICHT not in antwort.content:
            raise RuntimeError(f"Detail {eintrag.quell_id}: keine Einzelansicht in der Antwort")
        return antwort.content, url, eintrag.quell_id

    def dateiname(self, quell_id: str) -> str:
        if quell_id.startswith((sz.PRAEFIX, sa.PRAEFIX)):
            return f"{begleit.sicher(quell_id)}.zip"
        return super().dateiname(quell_id)

    def einzel_url(self, quell_id: str, version: int | None = None) -> str:
        if quell_id.startswith((sz.PRAEFIX, sa.PRAEFIX)):
            return f"{sz.SEITE}#{quell_id}"
        return detail_url(quell_id)

    def einzel_laden(self, quell_id: str, version: int | None = None) -> tuple[bytes, str]:
        if quell_id.startswith(sa.PRAEFIX):
            e = next((e for e in self._ankuendigungen() if e.quell_id == quell_id), None)
            if e is None:
                raise LookupError(f"{quell_id}: auf der Seite nicht (mehr) verlinkt")
            return self._ankuendigung_laden(e), e.datei
        if not quell_id.startswith(sz.PRAEFIX):
            antwort = self.abrufer.get(detail_url(quell_id))
            h.antwort_pruefen(antwort, f"Detail {quell_id}")
            return antwort.content, detail_url(quell_id)
        for seite in self._zuschlag_seiten():
            for e in seite:
                if e.schluessel == quell_id:
                    inhalt, url, _ = self.detail(e)
                    return inhalt, url
        raise LookupError(f"{quell_id}: in den Sammel-PDFs nicht (mehr) enthalten")

    def gesamtzahl(self) -> tuple[int, str, int]:
        antwort = self.abrufer.get(recherche_url(ERSTE_SEITE))
        h.antwort_pruefen(antwort, "Liste Seite 1")
        zahl = gesamt_aus_liste(antwort.content)
        if zahl is None:
            raise RuntimeError("Trefferzahl nicht gefunden")
        zeilen = sum(len(s) for s in self._zuschlag_seiten())
        dateien = len(self._ankuendigungen())
        return (zahl + zeilen + dateien, "aktuelle Vergaben laut Recherche („1 - 20 / n“), Zeilen der Sammel-PDFs vergebener "
                "Aufträge und Dateien der Ankündigungen (Binnenmarktrelevanz)", 0)

    @staticmethod
    def parse(rohdaten: bytes, abgerufen_am: datetime, quell_url: str, **kwargs) -> Bekanntmachung:
        if rohdaten.startswith(b"PK\x03\x04"):
            if sa.ist_buendel(rohdaten):
                return sa.bekanntmachung_aus_zip(rohdaten, abgerufen_am, KENNUNG, kwargs.get("veroeffentlicht_am"))
            return sz.bekanntmachung_aus_zip(rohdaten, abgerufen_am, KENNUNG, kwargs.get("veroeffentlicht_am"))
        return bekanntmachung_aus_html(rohdaten, abgerufen_am, quell_id_aus_url(quell_url), kwargs.get("veroeffentlicht_am"))


def _felder(ansicht) -> dict[str, object]:
    """Klassenname des Feldes (``tsaid_TOPIC`` …) → Wertzelle."""
    felder = {}
    for feld in ansicht.xpath("./div[contains(@class,'tsaid_')]"):
        name = (feld.get("class") or "").split()[0].removeprefix("tsaid_")
        wert = h.erstes(feld, "./div[contains(@class,'tsaid_data')]")
        if name and wert is not None:
            felder.setdefault(name, wert)
    return felder


def bekanntmachung_aus_html(rohdaten: bytes, abgerufen_am: datetime, quell_id: str | None, veroeffentlicht_am: datetime | None = None) -> Bekanntmachung:
    if not quell_id:
        raise ValueError("Kennung der Bekanntmachung fehlt (steht nur in URL bzw. Dateiname)")
    doc = h.dokument(rohdaten)
    ansicht = h.erstes(doc, "//div[contains(@class,'tsaid_QueryElementSingleViewEvTender')]")
    if ansicht is None:
        raise ValueError(f"{quell_id}: keine Einzelansicht")
    f = _felder(ansicht)
    verfahren = h.text(f.get("PROCESSTYPE"))
    frist = h.zeitpunkt_de(h.text(f.get("DEADLINE")))
    bewerbung = h.zeitpunkt_de(h.text(f.get("APPLICATIONPERIOD")))
    mit_teilnahme = bool(verfahren and re.search(r"teilnahmewettbewerb|nicht\s*offen|nichtoffen", verfahren, re.I))
    ort = h.text(f.get("AREA"))
    weiter = h.erstes(f["URL"], ".//a/@href") if f.get("URL") is not None else None
    # Befund 11.12.2026: 26 Einzelansichten seit 14.10. (zuletzt 115342922/115342923 im Nachtlauf 10./11.12.) haben kein Feld
    # „Vergabestelle“ (tsaid_MANDANT); alle verweisen auf ausschreibung.halle.de (Stadt Halle, eigener Adapter ausschreibung-halle,
    # dort mit Auftraggeber). Der Portalbetreiber ist nicht der Auftraggeber – kein Datensatz, aber als Mangel der Quelle benannt
    # (der Import zählt das als Quellenfehler, nicht als Parser-Fehler)
    if not h.text(f.get("MANDANT")):
        ziel = urlsplit(weiter).hostname if weiter and weiter.startswith("http") else None
        raise ValueError(f"{quell_id}: Einzelansicht ohne „Vergabestelle“, kein Auftraggeber in der Quelle" + (f" (Verfahren auf {ziel})" if ziel else ""))
    # Befund 14.11.2026: Vorinformationen stehen in derselben Liste, die Verfahrensart lautet dann „Vorinformation“
    vorinformation = (verfahren or "").strip().lower() == "vorinformation"
    return h.bekanntmachung(
        rohdaten,
        quelle=KENNUNG,
        quell_id=quell_id,
        quell_url=detail_url(quell_id),
        abgerufen_am=abgerufen_am,
        bekanntmachungsart="vorinformation" if vorinformation else "auftragsbekanntmachung",
        titel=h.text(f.get("TOPIC")),
        auftraggeber_name=h.text(f.get("MANDANT")),
        verfahrensart=None if vorinformation else verfahren,
        verfahrensart_eforms=h.verfahrensart_eforms(verfahren),
        vergabeordnung=h.vergabeordnung(verfahren),
        ausfuehrungsorte=[ort] if ort else [],
        # „Kategorie“ (z. B. Bauleistungen) und „Zuschlagsfrist“ zeigen nur manche Verfahren (Befund 14.11.2026)
        auftragsart=h.auftragsart(h.text(f.get("CATEGORY"))),
        bindefrist=h.datum_de(h.text(f.get("SURCHARGEPERIOD"))),
        angebotsfrist=None if mit_teilnahme and frist == bewerbung else frist,
        teilnahmefrist=bewerbung if mit_teilnahme else None,
        veroeffentlicht_am=h.zeitpunkt_de(h.text(f.get("RELEASEDATE"))) or veroeffentlicht_am,
        # „Weiterführende Informationen“: das Verfahren auf seiner Vergabeplattform (Unterlagen, Teilnahme)
        vergabeunterlagen_url=weiter if weiter and weiter.startswith("http") else None,
        volltext=h.volltext(ansicht, entfernen=(".//div[contains(@class,'tsaid_QueryElementCommonNavigation')]",)),
        volltext_quelle="seite",
        land="DE",
    )


def bekanntmachung_aus_datei(rohdaten: bytes, abgerufen_am: datetime, veroeffentlicht_am: datetime | None = None, dateiname: str | None = None, **_) -> Bekanntmachung:
    """Dateiparser für den Server-Import: Die Kennung steht im Dateinamen (``<id>.html``); Zeilen der Sammel-PDFs sind ZIPs
    mit der Quell-ID darin, Ankündigungen ZIPs mit dem Listeneintrag."""
    if rohdaten.startswith(b"PK\x03\x04"):
        if sa.ist_buendel(rohdaten):
            return sa.bekanntmachung_aus_zip(rohdaten, abgerufen_am, KENNUNG, veroeffentlicht_am)
        return sz.bekanntmachung_aus_zip(rohdaten, abgerufen_am, KENNUNG, veroeffentlicht_am)
    quell_id = dateiname.rsplit("/", 1)[-1].split(".", 1)[0] if dateiname else None
    return bekanntmachung_aus_html(rohdaten, abgerufen_am, quell_id, veroeffentlicht_am)
