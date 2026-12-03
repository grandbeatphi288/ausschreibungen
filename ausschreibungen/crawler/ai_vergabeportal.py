"""AI-Vergabeportal (neue Portal-Generation der Administration Intelligence AG), Familie; erste Instanz
``vergabe-flughafen-hamburg`` (03.12.2026).

Befund 03.12.2026 (eingebauter Browser, Netzwerkanfragen; danach mit dem User-Agent des Crawlers geprüft): Der Flughafen
Hamburg ist vom AI-NetServer (``/NetServer/PublicationSearchControllerServlet``, seit dem 02.12.2026 HTTP 404) auf das
neue Vergabeportal an der Wurzel desselben Hosts umgezogen. Beide Teile rendern serverseitig, Daten vom selben Host:

* Liste: ``GET /notices-search?sort=-publicationDate&page=<n>`` (HTML-Fragment, das ``/notices`` per Skript nachlädt).
  Je Treffer ein ``li > a.card-layout`` mit ``href="/awardProcedure/<Verfahrens-ID>#<Bekanntmachungs-ID>"`` (UUIDs), dem
  Bekanntmachungstyp, dem Titel (``h2``), ``span.date`` = Veröffentlichung (ISO, UTC) und der Vergabestelle. Blättern über
  die Schaltflächen ``name="page" value="<n>"`` (ab 0).
* Detail: ``GET /award-procedure-fragment?procedureId=<Verfahrens-ID>`` (lädt ``/awardProcedure/<id>`` nach). Kopf mit
  Abgabefrist (``span.date-midnight``, UTC), Vergabeart, Vergabestelle, Vergabenummer; darunter je Bekanntmachung
  ``li.notice`` mit ``id="notice-<Bekanntmachungs-ID>"``: Typ, „veröffentlicht am“ und die eForms-Darstellung als
  ``div.publication-detail-proplabel`` (Beschriftung, Wert mit „Name: Wert“-Zeilen).

Quell-ID ``<Verfahrens-ID>/<Bekanntmachungs-ID>``: Ein Verfahren hat mehrere Bekanntmachungen (Auftragsbekanntmachung,
später vergebener Auftrag). Rohdatei: ZIP mit ``meta.json`` (Basis, IDs), ``karte.html`` (Listeneintrag) und
``verfahren.html`` (Fragment). Rohdateien des alten NetServers derselben Kennung (``<oid>.html``) liest weiter der
NetServer-Parser (Reparse).

Robots: Die robots.txt sperrt alles (``Disallow: /``); die Testphase setzt den Befund aus (config ``befund_robots: verbot``).
"""

from __future__ import annotations

import io
import json
import re
import zipfile
from collections.abc import Iterable, Iterator
from datetime import date, datetime, timezone

from ausschreibungen.crawler import html_hilfen as h
from ausschreibungen.crawler import vergabe_landbw
from ausschreibungen.crawler.basis import Modus
from ausschreibungen.model.schema import Bekanntmachung

# Kennung → Basis des neuen Portals (ohne Schrägstrich am Ende); die NetServer-Basis bleibt für alte Rohdateien
INSTANZEN: dict[str, str] = {
    "vergabe-flughafen-hamburg": "https://fham-vp-prod.ai-hosting.de",
}
NETSERVER_ALT: dict[str, str] = {
    "vergabe-flughafen-hamburg": "https://fham-vp-prod.ai-hosting.de/NetServer",
}
BUNDESLAND = {"vergabe-flughafen-hamburg": "HH"}
MAX_SEITEN = 200
UUID = r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}"
KARTE_LINK = re.compile(rf"^/awardProcedure/({UUID})#({UUID})$")
ARTEN = (
    ("vorinformation", "vorinformation"),
    ("auftragsbekanntmachung", "auftragsbekanntmachung"),
    ("qualifizierungssystem", "auftragsbekanntmachung"),
    ("vergebener auftrag", "vergabebekanntmachung"),
    ("vergabebekanntmachung", "vergabebekanntmachung"),
    ("bekanntmachung vergebener", "vergabebekanntmachung"),
    ("änderung", "berichtigung"),
    ("berichtigung", "berichtigung"),
)
RICHTLINIE = {"2014/23/EU": "KonzVgV", "2014/24/EU": "VgV", "2014/25/EU": "SektVO", "2009/81/EG": "VSVgV"}


def art_aus_typ(typ: str | None) -> str | None:
    t = (typ or "").lower()
    return next((art for wort, art in ARTEN if wort in t), None)


def _utc(wert: str | None) -> datetime | None:
    """„2026-10-27T23:00:05Z“ → Zeitpunkt in Europe/Berlin."""
    if not wert:
        return None
    try:
        return datetime.fromisoformat(wert.strip().replace("Z", "+00:00")).astimezone(h.BERLIN)
    except ValueError:
        return None


# --- Liste ---------------------------------------------------------------------------------------


def karten(roh: bytes) -> list[dict]:
    """Treffer der Liste: Verfahrens- und Bekanntmachungs-ID, Typ, Titel, Veröffentlichung, Vergabestelle, HTML der Karte."""
    doc = h.dokument(roh)
    ergebnis = []
    for a in doc.xpath("//a[contains(concat(' ', normalize-space(@class), ' '), ' card-layout ')]"):
        m = KARTE_LINK.match(a.get("href") or "")
        if not m:
            continue
        zeilen = {h.text(z.xpath("./div[1]")[0] if z.xpath("./div[1]") else None): z for z in a.xpath(".//div[contains(@class, 'notice-data-line')]")}
        stelle = next((h.text(z.xpath("./div[2]")[0]) for k, z in zeilen.items() if k and k.startswith("Vergabestelle")), None)
        typ = h.text(h.erstes(a, "./div/div[1]/div[1]"))
        ergebnis.append({
            "verfahren": m.group(1), "bekanntmachung": m.group(2), "typ": typ, "titel": h.text(h.erstes(a, ".//h2")),
            "veroeffentlicht": h.text(h.erstes(a, ".//span[@class='date']")), "vergabestelle": stelle,
            "karte": lxml_html(a),
        })
    return ergebnis


def lxml_html(element) -> str:
    import lxml.html
    return lxml.html.tostring(element, encoding="unicode")


def naechste_seite(roh: bytes, aktuell: int) -> bool:
    werte = {int(v) for v in re.findall(rb'name="page"\s+value="(\d+)"', roh)}
    return any(v > aktuell for v in werte)


# --- Rohdatei ------------------------------------------------------------------------------------


def buendel(meta: dict, karte: str, verfahren: bytes) -> bytes:
    puffer = io.BytesIO()
    with zipfile.ZipFile(puffer, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("meta.json", json.dumps(meta, ensure_ascii=False, sort_keys=True))
        z.writestr("karte.html", karte)
        z.writestr("verfahren.html", verfahren)
    return puffer.getvalue()


def entbuendeln(rohdaten: bytes) -> tuple[dict, bytes, bytes]:
    with zipfile.ZipFile(io.BytesIO(rohdaten)) as z:
        return json.loads(z.read("meta.json")), z.read("karte.html"), z.read("verfahren.html")


# --- Adapter -------------------------------------------------------------------------------------


class AiVergabeportalAdapter(h.ListenAdapter):
    """Je Instanz gesetzt (``adapter_klassen``): ``kennung`` und ``basis``."""

    kennung = ""
    basis = ""
    datei_endung = "zip"
    liste_sortiert = True  # neueste zuerst (``sort=-publicationDate``)

    def liste_url(self, seite: int) -> str:
        return f"{self.basis}/notices-search?sort=-publicationDate&page={seite}"

    def abschnitte(self) -> Iterable[str | None]:
        return [None]

    def seiten(self, abschnitt: str | None, modus: Modus, seit: date | None) -> Iterator[list[h.Eintrag]]:
        for nummer in range(MAX_SEITEN):
            antwort = self.abrufer.get(self.liste_url(nummer))
            h.antwort_pruefen(antwort, f"Liste Seite {nummer}")
            if b"search-result-info" not in antwort.content and b"card-layout" not in antwort.content:
                raise RuntimeError(f"{self.kennung}: Liste Seite {nummer} ohne Trefferbereich (Portal umgebaut?)")
            treffer = karten(antwort.content)
            yield [h.Eintrag(schluessel=f"{k['verfahren']}/{k['bekanntmachung']}", veroeffentlicht_am=_utc(k["veroeffentlicht"]), daten=k)
                   for k in treffer]
            if not treffer or not naechste_seite(antwort.content, nummer):
                return

    def _verfahren(self, verfahren: str) -> bytes:
        antwort = self.abrufer.get(f"{self.basis}/award-procedure-fragment?procedureId={verfahren}")
        h.antwort_pruefen(antwort, f"Verfahren {verfahren}")
        if b'id="notice-' not in antwort.content:
            raise RuntimeError(f"Verfahren {verfahren}: keine Bekanntmachung in der Antwort")
        return antwort.content

    def detail(self, eintrag: h.Eintrag) -> tuple[bytes, str, str]:
        d = eintrag.daten
        roh = self._verfahren(d["verfahren"])
        if f'id="notice-{d["bekanntmachung"]}"'.encode() not in roh:
            raise RuntimeError(f"{eintrag.quell_id}: Bekanntmachung fehlt im Verfahren")
        meta = {"basis": self.basis, "verfahren": d["verfahren"], "bekanntmachung": d["bekanntmachung"], "veroeffentlicht": d.get("veroeffentlicht")}
        return buendel(meta, d.get("karte") or "", roh), self.einzel_url(eintrag.quell_id), eintrag.quell_id

    def einzel_url(self, quell_id: str, version: int | None = None) -> str:
        return einzel_url(self.basis, quell_id)

    def einzel_laden(self, quell_id: str, version: int | None = None) -> tuple[bytes, str]:
        for seite in self.seiten(None, "full", None):
            for e in seite:
                if e.schluessel == quell_id:
                    inhalt, url, _ = self.detail(e)
                    return inhalt, url
        # nicht mehr gelistet: das Verfahren selbst kann noch erreichbar sein
        verfahren, _, bekanntmachung = quell_id.partition("/")
        roh = self._verfahren(verfahren)
        if f'id="notice-{bekanntmachung}"'.encode() not in roh:
            raise LookupError(f"{quell_id}: nicht (mehr) veröffentlicht")
        meta = {"basis": self.basis, "verfahren": verfahren, "bekanntmachung": bekanntmachung, "veroeffentlicht": None}
        return buendel(meta, "", roh), self.einzel_url(quell_id)

    def gesamtzahl(self) -> tuple[int, str, int]:
        antwort = self.abrufer.get(self.liste_url(0))
        h.antwort_pruefen(antwort, "Liste Seite 0")
        m = re.search(rb'search-result-info">\s*([\d.]+)\s+Ergebnis', antwort.content)
        return (int(m.group(1).replace(b".", b"")) if m else 0), "Bekanntmachungen laut Liste („n Ergebnisse“)", 0

    @classmethod
    def parse(cls, rohdaten: bytes, abgerufen_am: datetime, quell_url: str, **kwargs) -> Bekanntmachung:
        return bekanntmachung_aus_datei(rohdaten, abgerufen_am, kwargs.get("veroeffentlicht_am"), kennung=cls.kennung)


def einzel_url(basis: str, quell_id: str) -> str:
    verfahren, _, bekanntmachung = quell_id.partition("/")
    return f"{basis}/awardProcedure/{verfahren}#{bekanntmachung}"


def adapter_klassen() -> dict[str, type]:
    return {k: type(f"AiVergabeportal_{k.replace('-', '_')}", (AiVergabeportalAdapter,), {"kennung": k, "basis": b}) for k, b in INSTANZEN.items()}


# --- Parser --------------------------------------------------------------------------------------


def _eigenschaften(bekanntmachung) -> list[tuple[str, list[str]]]:
    """(Beschriftung, Zeilen des Werts) je ``publication-detail-proplabel``; Abschnittsköpfe (``h4``) als (Kopf, [])."""
    ergebnis: list[tuple[str, list[str]]] = []
    for el in bekanntmachung.xpath(".//div[contains(@class, 'publication-detail-header')]//h4 | .//div[contains(@class, 'publication-detail-proplabel')]"):
        if el.tag == "h4":
            ergebnis.append((h.text(el) or "", []))
            continue
        teile = el.xpath("./div")
        if len(teile) >= 2:
            ergebnis.append((h.text(teile[0]) or "", h.zeilen(teile[1])))
    return ergebnis


def _wert(zeilen: Iterable[str], *namen: str) -> str | None:
    for z in zeilen:
        for n in namen:
            if z.startswith(n + ":"):
                return h.norm(z[len(n) + 1:])
    return None


def _kopf(doc, beschriftung: str):
    for zeile in doc.xpath("//div[contains(@class, 'award-info-right-data-row')]"):
        teile = zeile.xpath("./div")
        if len(teile) >= 2 and (h.text(teile[0]) or "").startswith(beschriftung):
            return teile[1]
    return None


def bekanntmachung_aus_datei(rohdaten: bytes, abgerufen_am: datetime, veroeffentlicht_am: datetime | None = None, dateiname: str | None = None,
                             kennung: str = "vergabe-flughafen-hamburg", **_) -> Bekanntmachung:
    if not rohdaten.startswith(b"PK"):  # Rohdatei des alten NetServers (vor dem Umzug)
        return vergabe_landbw.bekanntmachung_aus_datei(rohdaten, abgerufen_am, veroeffentlicht_am, dateiname=dateiname,
                                                       kennung=kennung, basis=NETSERVER_ALT[kennung])
    meta, karte, verfahren = entbuendeln(rohdaten)
    basis, bid = meta["basis"], meta["bekanntmachung"]
    quell_id = f"{meta['verfahren']}/{bid}"
    doc = h.dokument(verfahren)
    li = h.erstes(doc, f"//li[contains(@class, 'notice')][.//div[@id='notice-{bid}']]")
    if li is None:
        raise ValueError(f"{kennung}: Bekanntmachung {bid} fehlt in der Rohdatei")
    typ = h.text(h.erstes(li, "./a//h3"))
    art = art_aus_typ(typ)
    if art is None:
        raise ValueError(f"{kennung}: unbekannter Bekanntmachungstyp {typ!r}")
    koerper = h.erstes(li, f".//div[@id='notice-{bid}']")
    props = _eigenschaften(koerper)
    alle = [z for _, zs in props for z in zs]

    def block(name: str) -> list[str]:
        return next((zs for n, zs in props if n == name and zs), [])

    beschaffer = block("Beschaffer") or block("Öffentlicher Auftraggeber") or block("Sektorenauftraggeber")
    vergabestelle = h.text(_kopf(doc, "Vergabestelle"))
    name = _wert(beschaffer, "Offizielle Bezeichnung") or vergabestelle
    plz_ort = _wert(beschaffer, "Postleitzahl / Ort") or ""
    m_ort = re.match(r"(\d{5})\s+(.+)", plz_ort)
    auftraggeber = h.Adresse(strasse=_wert(beschaffer, "Postanschrift"), plz=m_ort.group(1) if m_ort else None,
                             ort=m_ort.group(2) if m_ort else (plz_ort or None), land="DE") if beschaffer else None
    titel = _wert(alle, "Titel") or h.text(h.erstes(doc, "//h1"))
    nummer = h.text(_kopf(doc, "Vergabenummer")) or _wert(alle, "Interne Kennung")
    cpv = [c for c in (re.sub(r"-\d$", "", w) for w in [_wert(alle, "CPV-Code Hauptteil")] + [z.split(":", 1)[1].strip() for z in alle if z.startswith("CPV-Code Zusatzteil:")] if w) if re.fullmatch(r"\d{8}", c)]
    nuts = list(dict.fromkeys(z.split(":", 1)[1].strip() for z in alle if z.startswith("NUTS-3-Code:")))
    text = h.text(koerper) or ""
    ordnung = next((o for r, o in RICHTLINIE.items() if f"Richtlinie {r}" in text), None)
    verfahren_text = _wert(alle, "Verfahrensart") or h.text(_kopf(doc, "Vergabeart"))
    # die Abgabefrist im Kopf gehört zum Verfahren; nur die Auftragsbekanntmachung bekommt sie
    kopf_frist = _kopf(doc, "Abgabefrist")
    frist = _utc(h.text(h.erstes(kopf_frist, ".//span[contains(@class, 'date')]"))) if art == "auftragsbekanntmachung" and kopf_frist is not None else None
    veroeff = veroeffentlicht_am or _utc(meta.get("veroeffentlicht")) or h.zeitpunkt_de(h.text(h.erstes(li, "./a//div[contains(@class, 'padding-top-1')]")))
    beschreibung = _wert(alle, "Beschreibung")
    voll = h.volltext(koerper)
    return h.bekanntmachung(
        rohdaten,
        quelle=kennung,
        quell_id=quell_id,
        quell_url=einzel_url(basis, quell_id),
        abgerufen_am=abgerufen_am,
        bekanntmachungsart=art,
        titel=titel,
        auftraggeber_name=name,
        auftraggeber=auftraggeber,
        kontakt=h.kontakt(name=_wert(beschaffer, "Kontaktstelle"), telefon=_wert(beschaffer, "Telefon"), email=_wert(beschaffer, "E-Mail"),
                          url=_wert(beschaffer, "Internet-Adresse (URL)")),
        referenznummer=nummer,
        verfahrenskennung=meta["verfahren"],
        eu=True if ordnung else None,
        vergabeordnung=ordnung,
        verfahrensart=verfahren_text,
        verfahrensart_eforms=h.verfahrensart_eforms(verfahren_text),
        kurzbeschreibung=beschreibung,
        cpv_codes=list(dict.fromkeys(cpv)),
        nuts_codes=nuts,
        auftragsart=h.auftragsart(_wert(alle, "Art des Auftrags"), cpv),
        angebotsfrist=frist,
        veroeffentlicht_am=veroeff,
        volltext=voll,
        volltext_quelle="seite" if voll else None,
        bundesland=BUNDESLAND.get(kennung),
        land="DE",
    )


def dateiparser() -> dict[str, tuple[object, bool]]:
    from functools import partial
    return {k: (partial(bekanntmachung_aus_datei, kennung=k), True) for k in INSTANZEN}
