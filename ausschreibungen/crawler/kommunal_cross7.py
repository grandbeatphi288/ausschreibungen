"""Nachrichtenmodul cross-7 (cm city media) als Quelle für Vergaben von Kommunen, Welle 31 (28.11.2026):
``kommunal-cross7``.

Befund der Recherche-Sitzung 28.11.2026 (Notiz ``cross7-2026-11-28.md``, in der Hauptsession live nachgeprüft): Kommunen
mit TYPO3 und der Erweiterung ``cm_package`` binden Meldungen über ``<script src="https://components.cross-7.de/
components.js" data-c7-page="<n>">`` und Komponenten wie ``<c7-news-list-default categories="<id>">`` ein; das HTML der
Seite enthält die Meldungen nicht. Der Browser lädt sie aus einer öffentlichen Schnittstelle ohne Anmeldung:

* ``GET https://api.cross-7.de/public/news/<n>/categories`` – Rubriken (id, name, itemsCount);
* ``GET …/public/news/<n>/articles?pageNumber=<p>&pageSize=50&categoryIds=<id>`` – Liste (items mit name, created,
  teaserText, link.targetId; totalCount, hasNextPage), neueste zuerst;
* ``GET …/public/news/<n>/articles/<targetId>`` – die Meldung: ``name``, ``teaserText``, ``document`` (ProseMirror/TipTap-
  JSON mit Absätzen, Überschriften, Listen; Dateien als Marke ``reference`` mit ``fileId``), ``categoryNames``,
  ``created``, ``shareLink`` (Adresse der Meldung auf der Seite der Kommune, ``…?c7-item=<targetId>``);
* ``GET https://api.cross-7.de/public/files/<fileId>`` – die Datei (PDF der Mitteilung; Bilder in ``gallery``-Knoten sind
  eingescannte Seiten und werden nicht geladen).

Von 92 bekannten cross-7-Kommunen führen nur vier eine eigene Rubrik für vergebene Aufträge (``STELLEN``); ihre übrigen
Vergabe-Rubriken (Ausschreibungen, Vorabinformationen nach § 20 Abs. 4 VOB/A) kommen mit. Eine Suche über alle rund 4.300
Seitennummern lohnt nicht (Stichprobe 100 Nummern: keine weitere Stelle).

Rohdatei ist die Antwort der Meldung (JSON, unverändert); Stelle und Rubrik ergeben sich aus ``shareLink`` und
``categoryNames``. Quell-ID ``<host>/<targetId>`` (``oberkirch.de/47111812``). Art: fest je Rubrik (ein Ex-post-Beleg im
Text geht vor) oder bei gemischten Rubriken (Waldachtal „Bauausschreibungen“: § 20 Abs. 3 nach Zuschlagserteilung neben
§ 20 Abs. 4 beabsichtigt) aus Titel und Text (``kommunal_ceasy.bekanntmachungsart``). PDFs der Meldung sind
Begleitdateien (bei Oberkirch steht der Auftragnehmer nur dort).
"""

from __future__ import annotations

import json
import re
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from datetime import date, datetime
from typing import Any

from ausschreibungen.crawler import begleit
from ausschreibungen.crawler import html_hilfen as h
from ausschreibungen.crawler import kommunal_ceasy as kc
from ausschreibungen.crawler import kommunal_weblication as wb
from ausschreibungen.crawler.basis import Modus
from ausschreibungen.model.schema import Bekanntmachung

KENNUNG = "kommunal-cross7"
API = "https://api.cross-7.de/public/news"
DATEIEN = "https://api.cross-7.de/public/files"
SEITENGROESSE = 50
_A, _V, _P = "auftragsbekanntmachung", "vergabebekanntmachung", "vorinformation"


@dataclass(frozen=True)
class Rubrik:
    kategorie: int
    art: str | None  # None: gemischte Rubrik, Art je Meldung aus Titel und Text


@dataclass(frozen=True)
class Stelle:
    host: str
    name: str
    land: str
    seite: int  # data-c7-page
    rubriken: tuple[Rubrik, ...]


STELLEN: tuple[Stelle, ...] = (
    # „Vergebene Aufträge“ (Titel „… – Mitteilung vergebener Auftrag“, Auftragnehmer im PDF), „Öffentliche Ausschreibungen“,
    # „Beabsichtigte beschränkte Ausschreibungen“ (28.11.2026 leer)
    Stelle("oberkirch.de", "Stadt Oberkirch", "BW", 264, (Rubrik(18341333, _V), Rubrik(18304333, _A), Rubrik(18342333, _P))),
    # „Vergebene Ausschreibungen (Ausschreibungen)“ (Text mit Auftraggeber, Verfahren, Auftragsgegenstand, beauftragtem
    # Unternehmen), „Vorabinfo nach §20 Abs. 4 VOB/A“, „VOB (Ausschreibungen)“ (28.11.2026 leer)
    Stelle("waldshut-tiengen.de", "Stadt Waldshut-Tiengen", "BW", 1679, (Rubrik(174977, _V), Rubrik(174976, _P), Rubrik(174946, _A))),
    # „Bauausschreibungen“ gemischt (§ 20 Abs. 3 nach Zuschlagserteilung, § 20 Abs. 4 beabsichtigt, Ausschreibungen)
    Stelle("waldachtal.de", "Gemeinde Waldachtal", "BW", 912, (Rubrik(128783, None),)),
    # Hohentengen im Landkreis Sigmaringen (PLZ 88367, nicht Hohentengen am Hochrhein): „Veröffentlichung beauftragte
    # ‚Beschränkte Ausschreibungen‘“ (§ 20 Abs. 3), „Vergabe und Ausschreibungen“ (Bekanntmachung als PDF)
    Stelle("hohentengen-goege.de", "Gemeinde Hohentengen", "BW", 4190, (Rubrik(392620, _V), Rubrik(392619, None))),
)
NACH_HOST = {s.host: s for s in STELLEN}

# Kurztexte, die nichts über den Gegenstand sagen (Anrede, Art der Mitteilung, Anschrift)
TEASER_ALLGEMEIN = re.compile(
    r"^(?:Sehr geehrte|Informationen?\s+(?:über|gem)|Veröffentlichung|Öffentliche Ausschreibung|Bei dieser Veröffentlichung)", re.I)
TITEL_ALLGEMEIN = re.compile(r"^(?:Information|Veröffentlichung|Bekanntmachung|Mitteilung)\b", re.I)
# Waldachtal: „Veröffentlichung Auftrag nach beschränkter Ausschreibung Jahresbau 2025“ (ohne Text, nur ein Scan) ist
# ex post; „nach beschränkter Ausschreibung“ allein hielte ``kc.bekanntmachungsart`` für eine Ausschreibung
EX_POST_TITEL = re.compile(
    r"^Veröffentlichung\s+(?:der\s+)?Auftr(?:ag|äge|agsvergaben?)\b|Auftr(?:ag|äge|agsvergaben?)\s+nach\s+(?:beschränkter|öffentlicher|freihändiger)",
    re.I)
# Beschriftungen der Textvorlagen (Waldshut-Tiengen mit Doppelpunkt, Hohentengen als Überschrift ohne)
AUFTRAGGEBER = re.compile(r"^(?:Vergabestelle\s*/\s*Auftraggeber|Auftraggeber|Bauherr,?\s*Vergabestelle)\s*:?$", re.I)
VERFAHREN = re.compile(r"^(?:Gewähltes\s+)?(?:Vergabeverfahren|Verfahrensart)\s*:?\s*(.*)$", re.I)
ORT = re.compile(r"^Ort der Ausführung\s*:?$", re.I)
BESCHRIFTUNG = re.compile(
    r"^(?:Vergabestelle|Auftraggeber|Auftragnehmer|Bauherr|Planung und Bauleitung|Gewähltes Vergabeverfahren|Vergabeverfahren"
    r"|Verfahrensart|Auftragsgegenstand|Art und Ort des Auftrags|Ort der Ausführung|Name de[rs] beauftragten|Voraussichtlicher"
    r"|Zeitraum)\b[^:]{0,60}:?$", re.I)


def quell_id(host: str, artikel: int | str) -> str:
    return f"{host}/{artikel}"


def zerlegen(qid: str) -> tuple[Stelle, int]:
    host, _, artikel = qid.partition("/")
    if host not in NACH_HOST or not artikel.isdigit():
        raise LookupError(f"{qid}: keine Quell-ID von {KENNUNG} (<host>/<Meldung>)")
    return NACH_HOST[host], int(artikel)


def listen_url(stelle: Stelle, rubrik: Rubrik, seite: int = 1) -> str:
    return f"{API}/{stelle.seite}/articles?pageNumber={seite}&pageSize={SEITENGROESSE}&categoryIds={rubrik.kategorie}"


def artikel_url(stelle: Stelle, artikel: int) -> str:
    return f"{API}/{stelle.seite}/articles/{artikel}"


def _zeit(wert: str | None) -> datetime | None:
    if not wert:
        return None
    return datetime.fromisoformat(wert.replace("Z", "+00:00"))


# --- Dokument (ProseMirror/TipTap) -------------------------------------------------------------

_BLOCK = {"paragraph", "heading", "listItem", "blockquote", "panelInfo", "tableRow", "tableCell", "codeBlock"}


def zeilen(dokument: dict | None) -> list[str]:
    """Textzeilen des Dokuments: je Absatz, Überschrift oder Listenpunkt eine Zeile, harter Umbruch = neue Zeile."""
    aus: list[str] = []
    puffer: list[str] = []

    def schliessen() -> None:
        zeile = h.norm("".join(puffer))
        if zeile:
            aus.append(zeile)
        puffer.clear()

    def lauf(knoten: dict) -> None:
        typ = knoten.get("type")
        if typ == "text":
            puffer.append(knoten.get("text") or "")
            return
        if typ == "hardBreak":
            schliessen()
            return
        for kind in knoten.get("content") or []:
            lauf(kind)
            if kind.get("type") in _BLOCK:
                schliessen()

    if dokument:
        lauf(dokument)
        schliessen()
    return aus


def datei_ids(dokument: dict | None) -> list[str]:
    """Dateien der Meldung (Marke ``reference`` mit ``fileId``) in der Reihenfolge des Dokuments, ohne Doppelte."""
    ids: list[str] = []

    def lauf(knoten: dict) -> None:
        for marke in knoten.get("marks") or []:
            attrs = marke.get("attrs") or {}
            if marke.get("type") == "reference" and attrs.get("fileId") and attrs.get("type", "file") == "file":
                ids.append(attrs["fileId"])
        for kind in knoten.get("content") or []:
            lauf(kind)

    if dokument:
        lauf(dokument)
    return list(dict.fromkeys(ids))


# --- Parser -------------------------------------------------------------------------------------


def _meldung(rohdaten: bytes) -> dict:
    try:
        d = json.loads(rohdaten)
    except ValueError as fehler:
        raise ValueError(f"{KENNUNG}: keine JSON-Antwort ({fehler})") from None
    if not isinstance(d, dict) or not d.get("id") or not d.get("name"):
        raise ValueError(f"{KENNUNG}: keine Meldung (id, name fehlen)")
    return d


def stelle_und_rubrik(d: dict) -> tuple[Stelle, Rubrik]:
    host = kc.host_kurz(d.get("shareLink") or "")
    stelle = NACH_HOST.get(host)
    if stelle is None:
        raise ValueError(f"{KENNUNG}: Meldung {d.get('id')} gehört zu keiner angebundenen Stelle ({host or 'ohne shareLink'})")
    kategorien = {c.get("id") for c in d.get("categoryNames") or []}
    rubrik = next((r for r in stelle.rubriken if r.kategorie in kategorien), None)
    if rubrik is None:
        raise ValueError(f"{KENNUNG}: Meldung {d.get('id')} steht in keiner angebundenen Rubrik von {stelle.name}")
    return stelle, rubrik


def _teaser_zusatz(teaser: str | None, titel: str) -> str | None:
    """Kurztext als Gegenstand („- Dachabdichtungs- und Blechnerarbeiten / - WDVS …“ → „Dachabdichtungs- und
    Blechnerarbeiten, WDVS …“), wenn er etwas über den Titel hinaus sagt und keine Anrede, Mitteilungsart oder Anschrift ist."""
    teile = [h.norm(re.sub(r"^\s*[-–•]\s*", "", z)) for z in (teaser or "").splitlines()]
    teile = [t for t in teile if t]
    if not teile or TEASER_ALLGEMEIN.match(teile[0]) or re.search(r"\b\d{5}\b", teile[0]):
        return None
    zusatz = ""
    for t in teile:
        zusatz = t if not zusatz else (f"{zusatz} {t}" if re.search(r"[.,;:]$", zusatz) else f"{zusatz}, {t}")
    zusatz = zusatz.rstrip(" .")
    if len(zusatz) > 300 or kc._enthalten(zusatz, titel):
        return None
    return zusatz


def _titel(d: dict, rubrik: Rubrik) -> str:
    """Titel der Meldung; der Kurztext kommt dazu, wenn der Titel nur die Art nennt (Waldachtal „Information gemäß § 20
    Abs. 3 VOB/ A nach Zuschlagserteilung“) oder die Rubrik Vorabinformationen mit Gewerken im Kurztext führt
    (Waldshut-Tiengen: drei Meldungen „Teilsanierung Mehrfamilienhaus Badstraße“ für verschiedene Gewerke)."""
    titel = h.norm(d["name"]) or ""
    zusatz = _teaser_zusatz(d.get("teaserText"), titel)
    if zusatz and (TITEL_ALLGEMEIN.match(titel) or rubrik.art == _P):
        titel = f"{titel} – {zusatz}"
    return titel


def _art(rubrik: Rubrik, titel: str, text: str, adresse: str) -> str:
    if rubrik.art == _V or kc.ex_post_beleg(titel, text) or EX_POST_TITEL.search(titel):
        return _V
    if rubrik.art:
        return rubrik.art
    return kc.bekanntmachungsart(titel, text, adresse, _A)


def _block_nach(z: list[str], muster: re.Pattern) -> list[str]:
    """Zeilen unter einer Beschriftung bis zur nächsten Beschriftung."""
    i = next((i for i, x in enumerate(z) if muster.match(x)), None)
    if i is None:
        return []
    aus = []
    for x in z[i + 1:i + 10]:
        if BESCHRIFTUNG.match(x) or x.endswith(":"):
            break
        aus.append(x)
    return aus


def _auftraggeber(z: list[str], stelle: Stelle) -> tuple[str, Any]:
    block = [x for x in _block_nach(z, AUFTRAGGEBER) if not re.search(r"@|^(?:Tel|Fax|www\.|E-Mail)", x, re.I)]
    if block and re.match(r"(?:Große Kreisstadt|Stadt|Gemeinde)\b", block[0]):
        return block[0], h.adresse_aus_zeilen(block[1:])
    return stelle.name, None


def bekanntmachung_aus_datei(rohdaten: bytes, abgerufen_am: datetime, veroeffentlicht_am: datetime | None = None, **_) -> Bekanntmachung:
    d = _meldung(rohdaten)
    stelle, rubrik = stelle_und_rubrik(d)
    adresse = d["shareLink"]
    z = zeilen(d.get("document"))
    teaser = [x for x in (h.norm(t) for t in (d.get("teaserText") or "").splitlines()) if x]
    titel = _titel(d, rubrik)
    # Kurztext vor dem Text, wenn der Text ihn nicht schon enthält (gescannte Meldungen haben nur Titel und Kurztext)
    text = "\n".join([t for t in teaser if t not in z] + z)
    art = _art(rubrik, titel, f"{' '.join(teaser)}\n{text}", adresse)
    name, anschrift = _auftraggeber(z, stelle)
    verfahren_wert = next((m.group(1) or (z[i + 1] if i + 1 < len(z) else "") for i, x in enumerate(z) if (m := VERFAHREN.match(x))), None)
    verfahren = wb._verfahren(verfahren_wert, titel, text[:1500])
    ordnung = h.vergabeordnung(titel, text[:1500])
    ort = ", ".join(_block_nach(z, ORT)) or None
    frist = kc._frist(text, r"Ablauf der Angebotsfrist|Angebotsfrist|Eingang der Angebote|Submission|Eröffnungstermin") if art == _A else None
    return h.bekanntmachung(
        rohdaten,
        quelle=KENNUNG,
        quell_id=quell_id(stelle.host, d["id"]),
        quell_url=adresse,
        abgerufen_am=abgerufen_am,
        bekanntmachungsart=art,
        titel=titel,
        auftraggeber_name=name,
        auftraggeber=anschrift,
        verfahrensart=verfahren,
        verfahrensart_eforms=h.verfahrensart_eforms(verfahren),
        vergabeordnung=ordnung,
        auftragsart=wb._auftragsart(ordnung, titel, text[:800]),
        ausfuehrungsorte=[ort] if ort else [],
        angebotsfrist=frist,
        veroeffentlicht_am=_zeit(d.get("created")) or veroeffentlicht_am,
        volltext=text or None,
        volltext_quelle="seite" if text else None,
        bundesland=stelle.land,
        land="DE",
    )


# --- Adapter ------------------------------------------------------------------------------------


class KommunalCross7Adapter(h.ListenAdapter):
    """Stellen × Rubriken → Listen der Schnittstelle (Seiten zu 50) → Meldung als JSON → PDFs als Begleitdateien."""

    kennung = KENNUNG
    datei_endung = "json"
    liste_sortiert = False  # kleine Listen: jede wird ganz gelesen, Meldungen nur für Unbekanntes
    abschnitte_einzeln = True  # eine gescheiterte Rubrik hält die übrigen nicht auf

    def abschnitte(self) -> Iterable[str | None]:
        return [f"{s.host}#{r.kategorie}" for s in STELLEN for r in s.rubriken]

    @staticmethod
    def _abschnitt(abschnitt: str) -> tuple[Stelle, Rubrik]:
        host, _, kategorie = abschnitt.partition("#")
        stelle = NACH_HOST[host]
        return stelle, next(r for r in stelle.rubriken if str(r.kategorie) == kategorie)

    def _liste(self, stelle: Stelle, rubrik: Rubrik) -> Iterator[list[dict]]:
        seite = 1
        while True:
            url = listen_url(stelle, rubrik, seite)
            antwort = self.abrufer.get(url, headers={"Accept": "application/json"})
            h.antwort_pruefen(antwort, f"Rubrik {rubrik.kategorie} von {stelle.name}")
            try:
                daten = json.loads(antwort.content)
                eintraege = daten["items"]
            except (ValueError, KeyError, TypeError):
                raise RuntimeError(f"Rubrik {rubrik.kategorie} von {stelle.name}: keine Liste in der Antwort ({url})") from None
            yield eintraege
            if not daten.get("hasNextPage") or not eintraege or seite >= 40:
                return
            seite += 1

    def seiten(self, abschnitt: str | None, modus: Modus, seit: date | None) -> Iterator[list[h.Eintrag]]:
        stelle, rubrik = self._abschnitt(abschnitt)
        for eintraege in self._liste(stelle, rubrik):
            yield [h.Eintrag(schluessel=quell_id(stelle.host, e["link"]["targetId"]), veroeffentlicht_am=_zeit(e.get("created")),
                             daten={"host": stelle.host, "artikel": e["link"]["targetId"]})
                   for e in eintraege if (e.get("link") or {}).get("targetId")]

    def _laden(self, qid: str) -> tuple[bytes, str]:
        stelle, artikel = zerlegen(qid)
        antwort = self.abrufer.get(artikel_url(stelle, artikel), headers={"Accept": "application/json"})
        if antwort.status_code in (404, 410):
            raise LookupError(f"{qid}: Meldung nicht (mehr) veröffentlicht")
        h.antwort_pruefen(antwort, f"Meldung {qid}")
        d = _meldung(antwort.content)
        if d["id"] != artikel:
            raise RuntimeError(f"{qid}: Antwort für Meldung {d['id']}")
        stelle_und_rubrik(d)  # gehört die Meldung (noch) zu einer angebundenen Rubrik der Stelle?
        return antwort.content, d["shareLink"]

    def detail(self, eintrag: h.Eintrag) -> tuple[bytes, str, str]:
        inhalt, url = self._laden(eintrag.schluessel)
        return inhalt, url, eintrag.schluessel

    def einzel_url(self, qid: str, version: int | None = None) -> str:
        stelle, artikel = zerlegen(qid)
        return artikel_url(stelle, artikel)

    def einzel_laden(self, qid: str, version: int | None = None) -> tuple[bytes, str]:
        return self._laden(qid)

    def begleitdateien(self, inhalt: bytes, qid: str) -> list[bytes]:
        pdfs = []
        for datei in datei_ids(_meldung(inhalt).get("document")):
            antwort = self.abrufer.get(f"{DATEIEN}/{datei}")
            if antwort.status_code in (404, 410):
                continue
            h.antwort_pruefen(antwort, f"Datei {datei} zu {qid}")
            if begleit.ist_pdf(antwort.content):  # Anhänge sind auch Bilder
                pdfs.append(antwort.content)
        return pdfs

    def gesamtzahl(self) -> tuple[int, str, int]:
        ids = {e.schluessel for a in self.abschnitte() for seite in self.seiten(a, "full", None) for e in seite}
        rubriken = sum(len(s.rubriken) for s in STELLEN)
        return len(ids), f"Meldungen der {rubriken} Vergabe-Rubriken von {len(STELLEN)} Stellen (Schnittstelle cross-7)", 0

    @classmethod
    def parse(cls, rohdaten: bytes, abgerufen_am: datetime, quell_url: str, **kwargs) -> Bekanntmachung:
        return bekanntmachung_aus_datei(rohdaten, abgerufen_am, kwargs.get("veroeffentlicht_am"))

