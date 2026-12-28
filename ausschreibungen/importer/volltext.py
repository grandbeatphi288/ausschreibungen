"""Volltext aus Begleitdateien und vom Datenservice (Schritt 2, Entscheidung 10.11.2026; GOAL.md
Abschnitt 7).

* ``Begleitindex``: findet die Bekanntmachungs-PDFs (``crawler/begleit.py``) einer Plattform unter
  den Rohdatei-Wurzeln (Eingang und Archiv) und liefert ihren Text (``text.text_aus_pdf``), mehrere
  PDFs einer Bekanntmachung in ihrer Reihenfolge, je Nummer die zuletzt abgelegte Fassung. Der
  PDF-Text ersetzt beim Parsen den Volltext der Seite (Herkunft ``pdf``); ein PDF ohne Textebene
  (Scan) lässt den Seitentext stehen.
* ``vom_datenservice``: Bekanntmachungen ohne eigenen Volltext übernehmen den eForms-Volltext der
  Datenservice-Bekanntmachung desselben Verfahrens (Herkunft ``eforms``):

  - deutsche-evergabe: die GUID ist die eForms-Notice-ID (``quell_id`` gleich) oder steht im Link
    auf die Vergabeunterlagen (``deutsche-evergabe.de/…/<GUID>``);
  - cosinex (dtvp, vergabe-niedersachsen): der Datenservice nennt die Ausschreibungs-ID in der
    Unterlagen-URL (``https://www.dtvp.de/Satellite/notice/<ID>/documents``, ebenso andere
    Satelliten); die IDs sind im cosinex-Nummernkreis eindeutig, der Host spielt keine Rolle;
  - sonst (beide): dieselbe Verfahrensgruppe und Bekanntmachungsart, wenn es beim Datenservice genau
    eine solche Bekanntmachung gibt (Vergabebekanntmachungen haben dort eine eigene Notice-ID).

  Je Ziel zählt die höchste Version beim Datenservice. Der Durchgang läuft am Ende jedes Imports
  und Reparse; eine später importierte Datenservice-Bekanntmachung füllt so auch ältere Datensätze.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from datetime import datetime, timezone
from pathlib import Path

from sqlalchemy import func, select
from sqlalchemy.orm import Session, load_only

from ausschreibungen.crawler import begleit
from ausschreibungen.crawler.instanzen import COSINEX as COSINEX_INSTANZEN
from ausschreibungen.model.tabellen import BekanntmachungZeile, aufhebung_setzen, eu_status_setzen

DATENSERVICE = "doe"
DTVP_KENNUNG = re.compile(r"Satellite/(?:public/company/project|notice)/(CX[A-Z0-9]{6,})")  # /Satellite/, /VMPSatellite/
# alle cosinex-Instanzen (Befund 26.11.2026: evergabe-nrw, vergabe-westfalen, vergabe-rlp u. a. fehlten, 4.200 Zeilen
# ohne Volltext); ihr Seitentext (Verfahrensangaben, Herkunft ``seite``) weicht dem eForms-Text des Datenservice
COSINEX = {"dtvp", "vergabe-niedersachsen", "vergabemarktplatz-brandenburg"} | set(COSINEX_INSTANZEN)
ZIELE = {"deutsche-evergabe"} | COSINEX
SERVICE_BUND = "service-bund"
BI_MEDIEN = "bi-medien"
LAENGER = 1.5  # so viel länger muss ein fremder Text sein, um den eigenen zu ersetzen
RANG = {"pdf": 3, "eforms": 2, "seite": 1}
DE_GUID = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")


class Begleitindex:
    def __init__(self, wurzeln: list[Path], kennung: str | None = None) -> None:
        self._pfade: dict[tuple[str, str], dict[int, tuple[int, Path]]] = {}
        self._texte: dict[tuple[str, str], tuple[str | None, str | None]] = {}
        self._verfahren: dict[tuple[str, str], tuple[int, Path]] = {}  # Verfahrensangaben (cosinex), je ID die jüngste Fassung
        # Zuschläge der Bieteranwendung (11.12.2026, ``begleit.ZUSCHLAG_QUELLE``), je GUID die jüngste Fassung; unabhängig von
        # ``kennung``, weil sie Meldungen anderer Quellen (doe, service-bund) ergänzen
        self._zuschlag: dict[str, tuple[int, Path]] = {}
        self.fehler: dict[str, str] = {}
        for wurzel in wurzeln:
            if not wurzel.is_dir():
                continue
            for quelle in wurzel.iterdir():
                if quelle.is_dir() and quelle.name == begleit.ZUSCHLAG_QUELLE:
                    for pfad in quelle.rglob(f"*.{begleit.ZUSCHLAG_ART}*.json"):
                        teile = begleit.zuschlag_zerlegen(pfad.name)
                        if teile is not None and pfad.is_file():
                            guid = teile[0].lower()
                            if guid not in self._zuschlag or teile[1] >= self._zuschlag[guid][0]:
                                self._zuschlag[guid] = (teile[1], pfad)
                    continue
                if not quelle.is_dir() or (kennung and quelle.name != kennung):
                    continue
                for pfad in quelle.rglob(f"*.{begleit.VERFAHREN_ART}*.html"):
                    teile = begleit.verfahren_zerlegen(pfad.name)
                    if teile is None or not pfad.is_file():
                        continue
                    schluessel = (quelle.name, teile[0])
                    if schluessel not in self._verfahren or teile[1] >= self._verfahren[schluessel][0]:
                        self._verfahren[schluessel] = (teile[1], pfad)
                for pfad in quelle.rglob(f"*.{begleit.BEGLEIT_ART}-*"):
                    teile = begleit.zerlegen(pfad.name)
                    if teile is None or not pfad.is_file():
                        continue
                    quell_id, nr, zaehler = teile
                    je_nr = self._pfade.setdefault((quelle.name, quell_id), {})
                    if nr not in je_nr or zaehler >= je_nr[nr][0]:
                        je_nr[nr] = (zaehler, pfad)

    def __len__(self) -> int:
        return sum(len(v) for v in self._pfade.values())

    def text(self, quelle: str, quell_id: str, umgezogen: Callable[[Path], Path] | None = None) -> str | None:
        """Text aller Bekanntmachungs-PDFs zu (quelle, quell_id) oder None. ``umgezogen`` liefert
        den neuen Ort einer Datei, die der Import inzwischen ins Archiv verschoben hat."""
        return self.inhalt(quelle, quell_id, umgezogen)[0]

    def inhalt(self, quelle: str, quell_id: str, umgezogen: Callable[[Path], Path] | None = None) -> tuple[str | None, str | None]:
        """(Suchtext, HTML-Anzeigefassung) aller Bekanntmachungs-PDFs zu (quelle, quell_id); HTML ist None, wenn
        ein PDF nur über den pypdf-Rückfall lesbar war (dann gibt es keine verlässliche Anzeigefassung)."""
        schluessel = (quelle, begleit.sicher(quell_id))
        if schluessel in self._texte:
            return self._texte[schluessel]
        from ausschreibungen.importer.text import pdf_inhalt

        texte: list[str] = []
        htmls: list[str | None] = []
        for nr in sorted(self._pfade.get(schluessel, {})):
            pfad = self._pfade[schluessel][nr][1]
            if not pfad.exists() and umgezogen is not None:
                pfad = umgezogen(pfad)
            try:
                daten = pfad.read_bytes()
                if not begleit.ist_pdf(daten):
                    continue
                text, html = pdf_inhalt(daten)
                if text.strip():
                    texte.append(text.strip())
                    htmls.append(html)
            except Exception as fehler:  # noqa: BLE001 - defektes PDF: kein Volltext daraus, Fehler wird berichtet
                self.fehler[pfad.name] = f"{type(fehler).__name__}: {str(fehler)[:200]}"
        text = "\n\n".join(texte) or None
        html = "\n<hr>\n".join(htmls) if htmls and all(htmls) else None  # type: ignore[arg-type]
        self._texte[schluessel] = (text, html)
        return text, html


    def verfahrensangaben(self, quelle: str, quell_id: str, umgezogen: Callable[[Path], Path] | None = None) -> bytes | None:
        """Inhalt der jüngsten Verfahrensangaben-Datei zu (quelle, quell_id) oder None."""
        eintrag = self._verfahren.get((quelle, begleit.sicher(quell_id)))
        if eintrag is None:
            return None
        pfad = eintrag[1]
        if not pfad.exists() and umgezogen is not None:
            pfad = umgezogen(pfad)
        return pfad.read_bytes() if pfad.exists() else None

    def zuschlag(self, guid: str, umgezogen: Callable[[Path], Path] | None = None) -> bytes | None:
        """Inhalt der jüngsten Zuschlagsdatei zur GUID oder None."""
        eintrag = self._zuschlag.get(guid.lower())
        if eintrag is None:
            return None
        pfad = eintrag[1]
        if not pfad.exists() and umgezogen is not None:
            pfad = umgezogen(pfad)
        return pfad.read_bytes() if pfad.exists() else None


def begleitdatei_anwenden(sitzung: Session, quelle: str, quell_id: str, text: str | None, html: str | None = None) -> int:
    """Setzt den PDF-Text als Volltext (und ``html`` als Anzeigefassung) aller Versionen von (quelle, quell_id);
    liefert die Zahl der Zeilen. Ohne Text (Scan, defekt) bleibt der bisherige Volltext."""
    if not text:
        return 0
    from ausschreibungen.importer.leistung import leistung_aus_text

    zeilen = list(sitzung.scalars(select(BekanntmachungZeile).where(BekanntmachungZeile.quelle == quelle, BekanntmachungZeile.quell_id == quell_id)))
    if not zeilen:
        zeilen = zeilen_zum_dateinamen(sitzung, quelle, quell_id)
    leistung = leistung_aus_text(text)
    for zeile in zeilen:
        zeile.volltext, zeile.volltext_quelle, zeile.volltext_html = text, "pdf", html
        eu_status_setzen(zeile)
        aufhebung_setzen(zeile)
        if leistung:
            zeile.leistungstext, zeile.leistungstext_quelle = leistung, "pdf"
        _neu_kategorisieren(zeile)
        _felder_fuellen(sitzung, zeile)
    return len(zeilen)


_LIKE_SONDER = re.compile(r"([%\\])")
_GEKUERZT = re.compile(r"^(.+)-[0-9a-f]{16}$")


def zeilen_zum_dateinamen(sitzung: Session, quelle: str, name: str) -> list[BekanntmachungZeile]:
    """Zeilen, deren Quell-ID im Dateinamen ``name`` ergibt (``begleit.sicher``). Fehler 25.12.2026 (iKISS-Nachladen): der
    Import kennt bei einer nachgeladenen Begleitdatei nur den Dateinamen; Quell-IDs mit ``?``, ``=``, ``&`` oder ``/`` heißen
    dort mit ``_``, der Vergleich auf Gleichheit traf keine Zeile, das PDF blieb ohne Wirkung. Jedes ``_`` des Namens steht für
    genau ein Zeichen der Quell-ID; als LIKE-Muster (``_`` = ein beliebiges Zeichen) findet die Datenbank die Kandidaten,
    ``sicher`` entscheidet. Gekürzte Namen (über ``SICHER_HOECHSTENS`` Zeichen, mit Prüfsumme) über ihren Anfang."""
    gekuerzt = _GEKUERZT.match(name) if len(name) == begleit.SICHER_HOECHSTENS else None
    muster = _LIKE_SONDER.sub(r"\\\1", gekuerzt.group(1) if gekuerzt else name) + ("%" if gekuerzt else "")
    kandidaten = sitzung.scalars(select(BekanntmachungZeile).where(BekanntmachungZeile.quelle == quelle, BekanntmachungZeile.quell_id.like(muster, escape="\\")))
    return [z for z in kandidaten if begleit.sicher(z.quell_id) == name]


def _felder_fuellen(sitzung: Session, zeile: BekanntmachungZeile) -> None:
    """Leere Felder aus dem neuen Volltext (``felder.py``); mit neuer Referenznummer oder PLZ wird neu gruppiert."""
    from ausschreibungen.importer import felder, verbund
    from ausschreibungen.importer.gruppen import Angaben

    neu = felder.zeile_ergaenzen(zeile)
    if "referenznummer" in neu or "auftraggeber" in neu:
        verbund.zuordnen(sitzung, zeile, Angaben.aus(zeile), datetime.now(timezone.utc))


def _neu_kategorisieren(zeile: BekanntmachungZeile) -> None:
    """Ein neuer Leistungstext kann die Kategorien ändern (Phase 9)."""
    from ausschreibungen.categories.katalog import standard_katalog
    from ausschreibungen.categories.lauf import zeile_zuordnen

    zeile_zuordnen(standard_katalog(), zeile)


Texte = tuple[str, str | None, str | None, str | None]  # (Volltext, Leistungstext, Herkunft des Leistungstexts, Anzeigefassung)


def _datenservice_texte(sitzung: Session, bedingung) -> list[tuple[str, int, Texte, str | None]]:
    abfrage = select(
        BekanntmachungZeile.quell_id, BekanntmachungZeile.version, BekanntmachungZeile.volltext, BekanntmachungZeile.leistungstext,
        BekanntmachungZeile.leistungstext_quelle, BekanntmachungZeile.volltext_html, BekanntmachungZeile.vergabeunterlagen_url,
    ).where(BekanntmachungZeile.quelle == DATENSERVICE, BekanntmachungZeile.volltext.is_not(None), bedingung)
    return [(q, v, (t, lt, ltq, html), url) for q, v, t, lt, ltq, html, url in sitzung.execute(abfrage)]


def _merken(texte: dict[str, tuple[int, Texte]], schluessel: str, version: int, text: Texte) -> None:
    if schluessel not in texte or version > texte[schluessel][0]:
        texte[schluessel] = (version, text)


def _uebernehmen(sitzung: Session, zeile: BekanntmachungZeile, texte: Texte) -> None:
    """Volltext (und, wenn die Zeile keinen hat, Leistungstext) der Datenservice-Bekanntmachung übernehmen."""
    zeile.volltext, zeile.volltext_quelle, zeile.volltext_html = texte[0], "eforms", texte[3]
    eu_status_setzen(zeile)
    aufhebung_setzen(zeile)
    if texte[1] and not zeile.leistungstext:
        zeile.leistungstext, zeile.leistungstext_quelle = texte[1], texte[2]
    _neu_kategorisieren(zeile)
    _felder_fuellen(sitzung, zeile)


def _offen(sitzung: Session, ziel: str) -> list[BekanntmachungZeile]:
    """Zeilen ohne Volltext; bei cosinex auch die mit dem Seitentext der Verfahrensangaben. Dazu übernommene
    eForms-Texte ohne Anzeigefassung (vor dem 28.11.2026 in alter Reihenfolge übernommen; einmalig neu). Nur die
    Spalten des Abgleichs werden geladen, der Rest erst bei einer Übernahme."""
    bedingung = BekanntmachungZeile.volltext.is_(None) | ((BekanntmachungZeile.volltext_quelle == "eforms") & BekanntmachungZeile.volltext_html.is_(None))
    if ziel in COSINEX:
        bedingung = bedingung | (BekanntmachungZeile.volltext_quelle == "seite")
    spalten = (BekanntmachungZeile.id, BekanntmachungZeile.quelle, BekanntmachungZeile.quell_id, BekanntmachungZeile.gruppe_id, BekanntmachungZeile.bekanntmachungsart)
    return list(sitzung.scalars(select(BekanntmachungZeile).options(load_only(*spalten)).where(BekanntmachungZeile.quelle == ziel, bedingung)))


def _cosinex_texte(sitzung: Session, ids: set[str]) -> dict[str, tuple[int, Texte]]:
    """eForms-Texte des Datenservice je cosinex-Ausschreibungs-ID (nur für ``ids``): erst die Kennungen aus den
    Unterlagen-URLs, dann die Texte der Treffer (je ID die höchste Version)."""
    beste: dict[str, tuple[int, int]] = {}  # ID → (Version, Zeilen-ID)
    abfrage = select(BekanntmachungZeile.id, BekanntmachungZeile.version, BekanntmachungZeile.vergabeunterlagen_url).where(
        BekanntmachungZeile.quelle == DATENSERVICE, BekanntmachungZeile.volltext.is_not(None), BekanntmachungZeile.vergabeunterlagen_url.like("%Satellite/%")
    )
    for zeilen_id, version, url in sitzung.execute(abfrage):
        treffer = DTVP_KENNUNG.search(url or "")
        if treffer and treffer.group(1) in ids and (treffer.group(1) not in beste or version > beste[treffer.group(1)][0]):
            beste[treffer.group(1)] = (version, zeilen_id)
    texte: dict[str, tuple[int, Texte]] = {}
    nach_zeile = {z: (cx, v) for cx, (v, z) in beste.items()}
    zeilen_ids = sorted(nach_zeile)
    for start in range(0, len(zeilen_ids), 500):
        abfrage = select(
            BekanntmachungZeile.id, BekanntmachungZeile.volltext, BekanntmachungZeile.leistungstext, BekanntmachungZeile.leistungstext_quelle, BekanntmachungZeile.volltext_html,
        ).where(BekanntmachungZeile.id.in_(zeilen_ids[start : start + 500]))
        for zeilen_id, text, lt, ltq, html in sitzung.execute(abfrage):
            cx, version = nach_zeile[zeilen_id]
            texte[cx] = (version, (text, lt, ltq, html))
    return texte


def vom_datenservice(sitzung: Session, kennung: str | None = None) -> dict[str, int]:
    """Füllt leere Volltexte von deutsche-evergabe und den cosinex-Plattformen aus dem Datenservice (bei
    cosinex ersetzt er auch den Seitentext der Verfahrensangaben); liefert die Zahl der gefüllten Zeilen je
    Plattform (``<kennung> über Gruppe`` für den Weg über die Verfahrensgruppe). ``kennung`` beschränkt auf
    eine Plattform (doe = alle)."""
    ergebnis: dict[str, int] = {}
    ziele = ZIELE if kennung in (None, DATENSERVICE) else {kennung} & ZIELE
    je_ziel = {ziel: _offen(sitzung, ziel) for ziel in sorted(ziele)}
    cosinex_ids = {z.quell_id for ziel, offen in je_ziel.items() if ziel in COSINEX for z in offen}
    cosinex_texte = _cosinex_texte(sitzung, cosinex_ids) if cosinex_ids else {}
    for ziel, offen in je_ziel.items():
        if not offen:
            continue
        texte: dict[str, tuple[int, Texte]] = {}
        if ziel == "deutsche-evergabe":
            ids = sorted({z.quell_id for z in offen} | {z.quell_id.lower() for z in offen})
            for start in range(0, len(ids), 500):
                for quell_id, version, text, _ in _datenservice_texte(sitzung, BekanntmachungZeile.quell_id.in_(ids[start : start + 500])):
                    _merken(texte, quell_id.lower(), version, text)
            # Befund 10.11.2026: bei 630 von 869 Auftragsbekanntmachungen steht die GUID im Link auf die
            # Vergabeunterlagen (deutsche-evergabe.de/…/<GUID>), nur bei 262 ist sie die Notice-ID
            for _, version, text, url in _datenservice_texte(sitzung, BekanntmachungZeile.vergabeunterlagen_url.ilike("%deutsche-evergabe.de%")):
                for guid in set(DE_GUID.findall((url or "").lower())):
                    _merken(texte, guid, version, text)
            schluessel = lambda z: z.quell_id.lower()  # noqa: E731
        else:
            texte = cosinex_texte
            schluessel = lambda z: z.quell_id  # noqa: E731
        gefuellt = 0
        rest = []
        for zeile in offen:
            treffer = texte.get(schluessel(zeile))
            if treffer:
                _uebernehmen(sitzung, zeile, treffer[1])
                gefuellt += 1
            else:
                rest.append(zeile)
        if gefuellt:
            ergebnis[ziel] = gefuellt
        ueber_gruppe = _ueber_gruppe(sitzung, rest)
        if ueber_gruppe:
            ergebnis[f"{ziel} über Gruppe"] = ueber_gruppe
    if kennung in (None, DATENSERVICE, SERVICE_BUND) and (gefuellt := service_bund_fuellen(sitzung)):
        ergebnis[SERVICE_BUND] = gefuellt
    return ergebnis


def service_bund_fuellen(sitzung: Session) -> int:
    """service.bund.de zeigt oft nur einen Steckbrief („Bekanntmachung (PDF-Dokument)“, 30.11.2026). Steht dieselbe
    Bekanntmachung (gleiche Gruppe, Art und gleicher Titel) bei einer anderen Quelle mit deutlich längerem Text, gilt
    dieser: PDF vor eForms vor Seitentext, zuerst der Datenservice, dann der längste. Hat eine Quelle dort mehrere
    Vergabenummern oder Lose, bleibt sie außen vor: welche gemeint ist, wäre geraten. Ein anderer Fristtag heißt, dass der Text einen anderen Stand
    der Bekanntmachung zeigt (verlängerte Frist)."""
    from ausschreibungen.importer.gruppen import fristtag, normalisieren, vergleichstitel

    B = BekanntmachungZeile
    offen = sitzung.execute(select(B.id, B.gruppe_id, B.bekanntmachungsart, B.titel, B.angebotsfrist, func.length(B.volltext), B.vergabeunterlagen_url).where(
        B.quelle == SERVICE_BUND, B.volltext_quelle == "seite", B.gruppe_id.is_not(None))).all()
    gruppen = sorted({z.gruppe_id for z in offen})
    kandidaten: dict[tuple, list] = {}
    for start in range(0, len(gruppen), 500):
        abfrage = select(
            B.id, B.gruppe_id, B.bekanntmachungsart, B.titel, B.quelle, B.volltext_quelle, B.referenznummer, B.angebotsfrist, B.felder["los_nr"].label("los"),
            func.length(B.volltext).label("laenge"), B.vergabeunterlagen_url)
        for z in sitzung.execute(abfrage.where(B.gruppe_id.in_(gruppen[start : start + 500]), B.quelle != SERVICE_BUND, B.volltext.is_not(None))):
            kandidaten.setdefault((z.gruppe_id, z.bekanntmachungsart, normalisieren(vergleichstitel(z.quelle, z.titel))), []).append(z)
            # B_I MEDIEN: dieselbe Kennung im Link, auch wenn der Titel anders lautet („Baumpflege: Totholz entfernen“)
            if z.quelle == BI_MEDIEN:
                kandidaten.setdefault((z.gruppe_id, z.bekanntmachungsart, z.vergabeunterlagen_url), []).append(z)
    zahl = 0
    for zeilen_id, gruppe_id, art, titel, frist, laenge, url in offen:
        je_quelle: dict[str, list] = {}
        gleiche = kandidaten.get((gruppe_id, art, normalisieren(titel)), [])
        for k in gleiche + [x for x in kandidaten.get((gruppe_id, art, url), []) if x not in gleiche]:
            je_quelle.setdefault(k.quelle, []).append(k)
        wahl = [k for ks in je_quelle.values() if len({(k.referenznummer, str(k.los)) for k in ks}) == 1
                for k in ks if k.laenge > LAENGER * (laenge or 0)
                and (frist is None or k.angebotsfrist is None or fristtag(frist) == fristtag(k.angebotsfrist))]
        if not wahl:
            continue
        bester = max(wahl, key=lambda k: (RANG.get(k.volltext_quelle, 0), k.quelle == DATENSERVICE, k.laenge, k.id))
        _von_zeile(sitzung, sitzung.get(B, zeilen_id), sitzung.get(B, bester.id))
        zahl += 1
    return zahl


def _von_zeile(sitzung: Session, zeile: BekanntmachungZeile, geber: BekanntmachungZeile) -> None:
    if geber.vergabeunterlagen_url and not zeile.vergabeunterlagen_url:
        zeile.vergabeunterlagen_url = geber.vergabeunterlagen_url
        zeile.felder = {**zeile.felder, "vergabeunterlagen_url": geber.vergabeunterlagen_url}
    if geber.leistungstext and len(geber.leistungstext) > len(zeile.leistungstext or ""):
        zeile.leistungstext, zeile.leistungstext_quelle = geber.leistungstext, geber.leistungstext_quelle
    _uebernehmen(sitzung, zeile, (geber.volltext, None, None, geber.volltext_html))
    zeile.volltext_quelle = geber.volltext_quelle


def _ueber_gruppe(sitzung: Session, offen: list[BekanntmachungZeile]) -> int:
    """Ohne gemeinsame Kennung: die Datenservice-Bekanntmachung derselben Verfahrensgruppe
    (``gruppen.py``: Vergabenummer + Auftraggeber, ersatzweise Titel + Frist + Auftraggeber) und derselben
    Bekanntmachungsart, aber nur, wenn es dort genau eine solche Bekanntmachung gibt (Befund
    10.11.2026: Vergabebekanntmachungen von deutsche-evergabe tragen beim Datenservice eine eigene
    Notice-ID ohne Bezug zur GUID)."""
    gruppen = sorted({z.gruppe_id for z in offen if z.gruppe_id is not None})
    if not gruppen:
        return 0
    kandidaten: dict[tuple[int, str], dict[str, tuple[int, int]]] = {}  # (Gruppe, Art) → Quell-ID → (Version, Zeilen-ID)
    for start in range(0, len(gruppen), 500):
        abfrage = select(
            BekanntmachungZeile.gruppe_id, BekanntmachungZeile.bekanntmachungsart, BekanntmachungZeile.quell_id, BekanntmachungZeile.version, BekanntmachungZeile.id,
        ).where(BekanntmachungZeile.quelle == DATENSERVICE, BekanntmachungZeile.volltext.is_not(None), BekanntmachungZeile.gruppe_id.in_(gruppen[start : start + 500]))
        for gruppe_id, art, quell_id, version, zeilen_id in sitzung.execute(abfrage):
            je_id = kandidaten.setdefault((gruppe_id, art), {})
            if quell_id not in je_id or version > je_id[quell_id][0]:
                je_id[quell_id] = (version, zeilen_id)
    zuordnung = {}
    for zeile in offen:
        je_id = kandidaten.get((zeile.gruppe_id, zeile.bekanntmachungsart), {})
        if len(je_id) == 1:
            zuordnung[zeile] = next(iter(je_id.values()))[1]
    texte: dict[int, Texte] = {}
    zeilen_ids = sorted(set(zuordnung.values()))
    for start in range(0, len(zeilen_ids), 500):
        abfrage = select(
            BekanntmachungZeile.id, BekanntmachungZeile.volltext, BekanntmachungZeile.leistungstext, BekanntmachungZeile.leistungstext_quelle, BekanntmachungZeile.volltext_html,
        ).where(BekanntmachungZeile.id.in_(zeilen_ids[start : start + 500]))
        texte |= {zeilen_id: (text, lt, ltq, html) for zeilen_id, text, lt, ltq, html in sitzung.execute(abfrage)}
    for zeile, zeilen_id in zuordnung.items():
        _uebernehmen(sitzung, zeile, texte[zeilen_id])
    return len(zuordnung)
