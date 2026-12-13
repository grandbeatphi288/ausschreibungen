"""service.bund.de: alte und neue Quell-ID derselben Bekanntmachung zusammenführen (Befund 13.12.2026).

Das Portal wurde am 07.12.2026 neu gebaut (``crawler/service_bund.py``). Der Adapter holt seitdem alles nach (Nutzer 08.12.2026:
„alles nachholen mit 5 s, alte Links später umschreiben“), unter der neuen Quell-ID ``tender/<Nr>``. Was das alte Portal schon
geliefert hatte, stand danach zweimal in der Quelle ``service-bund``: mit der alten Quell-ID (``vmp-nds/2026/11/137535``,
Einspeisequelle/Jahr/Monat/Kennung) und mit der neuen (``tender/17202``). Stand 13.12.2026: 14.187 alte und 7.961 neue Zeilen,
5.455 Titel+Auftraggeber-Paare genau 1:1; die Gruppenbildung vom 13.12. trennte 530 solcher Paare (zwei Zeilen derselben Quelle
mit verschiedener Quell-ID gelten dort als verschiedene Bekanntmachungen).

**Schlüssel alt ↔ neu.** Die neue Seite nennt die alte Kennung nicht (die ``tenderUid`` hat keinen Bezug zum alten Pfad), aber
beide Seiten verlinken die Bekanntmachung auf der Quellplattform: die alte im Abschnitt „Weitere Informationen“ („Bekanntmachung“),
die neue in der Beschreibung (``service_bund.quell_links``), z. B. beide ``https://vergabe.niedersachsen.de/Satellite/notice/
CXTBYY6DY5AC669G`` („Dienstleistungskontingent d.velop AG“, Stadt Osnabrück). Ein Paar gilt nur, wenn

* beide Rohdateien mindestens einen gemeinsamen Link-Schlüssel haben (``link_schluessel``: Adresse ohne Schema/``www.``/
  Schrägstrich am Ende, Abfrage sortiert; dazu cosinex-Kennung ``CX…``, GUID und subreport-Nummer ``E…``; Startseiten zählen nicht),
* der Titel gleich ist (ohne Groß-/Kleinschreibung, weiche Trennstriche, Leerraum) und die Art der Bekanntmachung gleich ist,
* und die Zuordnung eindeutig ist: genau eine alte Quell-ID zu genau einer neuen (Lose mit gleichem Titel und gleichem Link
  bleiben getrennt).

**Zusammenführen statt Gruppenregel.** Die alte Zeile bekommt die neue Quell-ID und behält Version 1 (bzw. ihre Versionen),
die neue Zeile wird die nächste Version derselben Bekanntmachung. So gilt künftig alles, was an ``tender/<Nr>`` hängt
(Crawl-Status, Begleitdateien ``tender_<Nr>.bekanntmachung-<n>.pdf``, Unterlagen, Folgeimporte), für beide, und die Gruppenbildung
hält Versionen ohnehin zusammen (``verbund``: „Versionen bleiben zusammen“). Nichts geht verloren: jede Zeile behält ihre Felder,
ihre Rohdatei, ihren Eingang und ihre ``quell_url`` (die alte Zeile die tote Adresse des alten Portals, aus der sich die alte
Quell-ID ergibt: ``alte_quell_id``), ihr ``veroeffentlicht_am`` aus der alten Liste bleibt an Version 1. Ein Reparse ändert daran
nichts (Quell-ID und Version der Zeile bleiben, ``pipeline.datei_verarbeiten``). Die Alternative – zwei Zeilen derselben Quelle
in einer Gruppe zulassen – ließe die Dublette in der Quelle stehen (zwei Treffer in Suche und Zählung, Unterlagen und Begleitdateien
nur an einer) und bräuchte eine Ausnahme im Schutz gegen vermischte Lose.

* ``beim_import``: der Import (``pipeline.datei_verarbeiten``) schreibt die alte Zeile um, bevor er eine neue Seite einordnet, deren
  ``tender/<Nr>`` noch unbekannt ist – die Seite wird dann Version 2 statt einer neuen Zeile.
* ``bestand``: dasselbe für den Bestand (Befehl ``ausschreibungen service-bund-alt``, ``--probe`` bzw. ``--schreiben``).
"""

from __future__ import annotations

import re
import zipfile
from collections import defaultdict
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from datetime import timezone
from urllib.parse import urlsplit

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from ausschreibungen.crawler import html_hilfen as h
from ausschreibungen.crawler import service_bund as sb
from ausschreibungen.model.schema import Bekanntmachung
from ausschreibungen.model.tabellen import BekanntmachungZeile, UnterlagenStandZeile, UnterlagenZeile

KENNUNG = sb.KENNUNG
NEU = "tender/"
CX = re.compile(r"\b(CX[A-Z0-9]{8,})\b", re.I)
GUID = re.compile(r"\b([0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})\b", re.I)
SUBREPORT_NR = re.compile(r"\b(E\d{7,})\b")
# Teilen-Links der alten Seite (Facebook, Twitter …) nennen service.bund.de in der Abfrage, nicht die Quellplattform
FREMD = ("service.bund.de", "facebook.com", "twitter.com", "x.com", "linkedin.com", "xing.com", "whatsapp.com", "bund.de")
# Übersichtsseiten der Plattform („vergabe.bayern.de/ausschreibungen/index.html“ bei obb, „…/index.html?nav_pos=0“ bei svb) nennen
# keine bestimmte Bekanntmachung
STARTSEITE = re.compile(r"(?:^|/)(?:index|default|start)\.(?:html?|php|aspx?)$", re.I)

Lesen = Callable[[str], bytes | None]  # Rohdatei relativ zu raw/archive → Inhalt (None: nicht lesbar)


def ist_neu(quell_id: str) -> bool:
    return quell_id.startswith(NEU)


def alte_quell_id(quell_url: str) -> str | None:
    """Alte Quell-ID aus der Adresse des alten Portals (``https://www.service.bund.de/IMPORTE/Ausschreibungen/<…>.html``)."""
    pfad = urlsplit(quell_url or "").path.lstrip("/")
    try:
        return sb.quell_id(pfad)
    except ValueError:
        return None


def link_schluessel(url: str) -> set[str]:
    """Schlüssel eines Links auf die Quellplattform: normalisierte Adresse und die Kennungen darin (leer für Startseiten und
    service.bund.de selbst)."""
    teile = urlsplit((url or "").strip())
    host = (teile.hostname or "").lower().removeprefix("www.")
    pfad = re.sub(r"/+$", "", teile.path)
    if not host or not pfad or any(host == f or host.endswith("." + f) for f in FREMD) or STARTSEITE.search(pfad):
        return set()
    abfrage = "&".join(sorted(x for x in teile.query.split("&") if x))
    ergebnis = {"url:" + (f"{host}{pfad}" + (f"?{abfrage}" if abfrage else "")).lower()}
    ergebnis |= {"cx:" + m.upper() for m in CX.findall(url)}
    ergebnis |= {"guid:" + m.lower() for m in GUID.findall(url)}
    if "subreport" in host:
        ergebnis |= {"sr:" + m for m in SUBREPORT_NR.findall(url)}
    return ergebnis


def _alte_links(seite: bytes) -> list[str]:
    """Links der alten Detailseite auf die Quellplattform: Abschnitt „Weitere Informationen“ („Bekanntmachung“) und Beschreibung."""
    doc = h.dokument(seite)
    inhalt = h.erstes(doc, "//div[@class='content-box']")
    if inhalt is None:
        return []
    knoten = inhalt.xpath(".//section[h1[normalize-space()='Weitere Informationen']]//a[@href] | .//div[@class='text']//a[@href]")
    return [a.get("href") for a in knoten if re.match(r"https?://", a.get("href") or "")]


def schluessel_der_rohdatei(rohdaten: bytes) -> set[str]:
    """Link-Schlüssel einer Rohdatei von service-bund (ZIP des alten oder neuen Portals); leer, wenn unlesbar."""
    try:
        _, seite, abruf = sb.entbuendeln(rohdaten)
    except (zipfile.BadZipFile, KeyError, ValueError):
        return set()
    links = sb.quell_links(seite) if "uid" in abruf else _alte_links(seite)
    return {s for url in links for s in link_schluessel(url)}


def titel_schluessel(titel: str | None) -> str:
    return (h.norm((titel or "").replace("\xad", "")) or "").casefold()


# ------------------------------------------------------------------ Paare finden


@dataclass
class Eintrag:
    """Eine Quell-ID (alle Versionen) für den Abgleich."""

    quell_id: str
    titel: str
    art: str
    rohdateien: list[str]  # neueste Version zuerst
    ids: list[int] = field(default_factory=list)


@dataclass
class Paar:
    alt: str
    neu: str
    titel: str
    art: str
    schluessel: list[str]


def _eintraege(zeilen: Iterable[BekanntmachungZeile]) -> dict[str, Eintrag]:
    ergebnis: dict[str, Eintrag] = {}
    for z in sorted(zeilen, key=lambda z: -z.version):
        e = ergebnis.setdefault(z.quell_id, Eintrag(z.quell_id, z.titel, z.bekanntmachungsart, []))
        e.ids.append(z.id)
        if z.rohdatei:
            e.rohdateien.append(z.rohdatei)
    return ergebnis


class Schluesselspeicher:
    """Link-Schlüssel je Quell-ID, aus der neuesten lesbaren Rohdatei (einmal gelesen)."""

    def __init__(self, lesen: Lesen) -> None:
        self.lesen = lesen
        self._cache: dict[str, set[str]] = {}
        self.unlesbar = 0

    def __call__(self, e: Eintrag) -> set[str]:
        if e.quell_id not in self._cache:
            werte: set[str] = set()
            for pfad in e.rohdateien:
                inhalt = self.lesen(pfad)
                if inhalt:
                    werte = schluessel_der_rohdatei(inhalt)
                    break
            else:
                self.unlesbar += 1
            self._cache[e.quell_id] = werte
        return self._cache[e.quell_id]


def paare_finden(alte: Iterable[Eintrag], neue: Iterable[Eintrag], schluessel: Callable[[Eintrag], set[str]],
                 zahlen: dict[str, int] | None = None) -> list[Paar]:
    """Eindeutige Paare (alte Quell-ID, neue Quell-ID) mit gleichem Titel, gleicher Art und gemeinsamem Link-Schlüssel.
    ``zahlen`` sammelt die Gründe, aus denen Kandidaten kein Paar werden."""
    zahlen = zahlen if zahlen is not None else {}
    je_titel: dict[tuple[str, str], tuple[list[Eintrag], list[Eintrag]]] = defaultdict(lambda: ([], []))
    for e in alte:
        je_titel[(titel_schluessel(e.titel), e.art)][0].append(e)
    for e in neue:
        je_titel[(titel_schluessel(e.titel), e.art)][1].append(e)
    paare: list[Paar] = []
    for (_, art), (a_liste, n_liste) in sorted(je_titel.items()):
        if not a_liste or not n_liste:
            continue
        kanten: list[tuple[Eintrag, Eintrag, set[str]]] = []
        for a in a_liste:
            for n in n_liste:
                gemeinsam = schluessel(a) & schluessel(n)
                if gemeinsam:
                    kanten.append((a, n, gemeinsam))
        if not kanten:
            zahlen["titel_ohne_gemeinsamen_link"] = zahlen.get("titel_ohne_gemeinsamen_link", 0) + 1
            continue
        grad_a: dict[str, int] = defaultdict(int)
        grad_n: dict[str, int] = defaultdict(int)
        for a, n, _ in kanten:
            grad_a[a.quell_id] += 1
            grad_n[n.quell_id] += 1
        for a, n, gemeinsam in kanten:
            if grad_a[a.quell_id] == 1 and grad_n[n.quell_id] == 1:
                paare.append(Paar(a.quell_id, n.quell_id, a.titel, art, sorted(gemeinsam)))
            else:
                zahlen["mehrdeutig"] = zahlen.get("mehrdeutig", 0) + 1
    zahlen["paare"] = len(paare)
    return paare


# ------------------------------------------------------------------ Umschreiben


def umschreiben(sitzung: Session, alt: str, neu: str) -> int:
    """Alte Quell-ID ``alt`` wird ``neu``: ihre Versionen behalten ihre Nummern (zuerst), die schon vorhandenen Versionen von
    ``neu`` rücken dahinter. Unterlagen (und ihr Abholstand) wandern mit; der Eingang aller Versionen ist der früheste. Liefert
    die Zahl der umgeschriebenen alten Zeilen."""
    B = BekanntmachungZeile
    alte = list(sitzung.scalars(select(B).where(B.quelle == KENNUNG, B.quell_id == alt).order_by(B.version)))
    if not alte:
        return 0
    versatz = max(z.version for z in alte)
    neue = list(sitzung.scalars(select(B).where(B.quelle == KENNUNG, B.quell_id == neu).order_by(B.version.desc())))
    for z in neue:  # absteigend, damit keine Nummer zweimal belegt ist
        z.version += versatz
        sitzung.flush()
    for z in alte:
        z.quell_id = neu
    sitzung.flush()
    eingaenge = [x for x in (z.eingang_am or z.abgerufen_am for z in alte + neue) if x is not None]
    if eingaenge:  # SQLite (Tests) liefert ohne Zeitzone: gilt als UTC wie in ``pipeline._eingang``
        frueh = min(eingaenge, key=lambda x: x if x.tzinfo else x.replace(tzinfo=timezone.utc))
        for z in alte + neue:
            z.eingang_am = frueh
    for tabelle in (UnterlagenZeile, UnterlagenStandZeile):
        sitzung.execute(update(tabelle).where(tabelle.quelle == KENNUNG, tabelle.quell_id == alt).values(quell_id=neu))
    sitzung.flush()
    return len(alte)


# ------------------------------------------------------------------ Import


def beim_import(sitzung: Session, modell: Bekanntmachung, rohdaten: bytes, lesen: Lesen | None) -> str | None:
    """Neue Seite (``tender/<Nr>``), deren Quell-ID noch nicht in der Datenbank steht: passt genau eine alte Zeile (Titel, Art,
    gemeinsamer Link) und keine andere neue Zeile zu ihr, wird die alte auf ``tender/<Nr>`` umgeschrieben; der Import ordnet die
    Seite danach als nächste Version ein. Liefert die alte Quell-ID oder None."""
    if lesen is None or modell.quelle != KENNUNG or not ist_neu(modell.quell_id):
        return None
    B = BekanntmachungZeile
    if sitzung.scalar(select(B.id).where(B.quelle == KENNUNG, B.quell_id == modell.quell_id).limit(1)) is not None:
        return None
    eigene = schluessel_der_rohdatei(rohdaten)
    if not eigene:
        return None
    # Kandidaten mit gleichem Titel (beide Parser normalisieren ihn gleich: Leerraum, weiche Trennstriche)
    kandidaten = sitzung.scalars(select(B).where(B.quelle == KENNUNG, B.bekanntmachungsart == modell.bekanntmachungsart,
                                                 B.titel == modell.titel))
    eintraege = _eintraege(kandidaten)
    speicher = Schluesselspeicher(lesen)
    neue_seite = Eintrag(modell.quell_id, modell.titel, modell.bekanntmachungsart, [])
    paare = paare_finden([e for e in eintraege.values() if not ist_neu(e.quell_id)],
                         [neue_seite, *(e for e in eintraege.values() if ist_neu(e.quell_id))],
                         lambda e: eigene if e is neue_seite else speicher(e))
    paar = next((p for p in paare if p.neu == modell.quell_id), None)
    if paar is None:
        return None
    umschreiben(sitzung, paar.alt, paar.neu)
    return paar.alt


# ------------------------------------------------------------------ Bestand


def bestand(sitzung: Session, lesen: Lesen, *, schreiben: bool = False, melden: Callable[[str], None] = print) -> tuple[list[Paar], dict[str, int]]:
    """Alle Paare im Bestand (alte Quell-ID ↔ ``tender/<Nr>``); mit ``schreiben`` umschreiben (je 200 Paare ein Commit)."""
    B = BekanntmachungZeile
    zeilen = list(sitzung.scalars(select(B).where(B.quelle == KENNUNG)))
    eintraege = _eintraege(zeilen)
    alte = [e for e in eintraege.values() if not ist_neu(e.quell_id)]
    neue = [e for e in eintraege.values() if ist_neu(e.quell_id)]
    melden(f"service-bund: {len(zeilen)} Zeilen, {len(alte)} alte und {len(neue)} neue Quell-IDs")
    zahlen: dict[str, int] = {"alte_quell_ids": len(alte), "neue_quell_ids": len(neue)}
    speicher = Schluesselspeicher(lesen)
    paare = paare_finden(alte, neue, speicher, zahlen)
    zahlen["rohdatei_unlesbar"] = speicher.unlesbar
    if schreiben:
        for i, p in enumerate(paare, 1):
            zahlen["umgeschrieben"] = zahlen.get("umgeschrieben", 0) + umschreiben(sitzung, p.alt, p.neu)
            if i % 200 == 0:
                sitzung.commit()
                melden(f"  … {i} Paare umgeschrieben")
        sitzung.commit()
    return paare, zahlen
