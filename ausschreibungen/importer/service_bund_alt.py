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

**Nachtrag (Befund 13.12.2026, Zweitlauf nach dem Einspielen: 0 Paare, 369 Titel ohne gemeinsamen Link, 91 mehrdeutige Gruppen).**

* *Vergabe24 (abc, dabl).* Beide Portale verlinken ``https://bund.vergabe24.de/?hash=<32 Hex>`` – eine Adresse ohne Pfad, die
  ``link_schluessel`` als Startseite verwarf. Eine Abfrage mit Kennung (``KENNUNG_IN_ABFRAGE``) macht sie zum Schlüssel; Startseiten
  ohne Kennung (``www.vergabe24.de``, ``index.html?nav_pos=0``) zählen weiter nicht. Probelauf auf dem Auszug 13.12.: 186 Paare
  (126 vergebene Aufträge, 60 Ausschreibungen).
* *Lose (Healy Hudson).* Das alte Portal führte jedes Los als eigene Seite (``healyhudson/2026/11/<GUID>_<Los>``), das neue
  ebenso (``tender/11678`` … ``11684``); beide verlinken ``…/subproject/<GUID>/awardnotice?lot=<Los>``. Die GUID verband bisher jedes
  alte Los mit jedem neuen (45 Gruppen, 275 alte Lose mehrdeutig). Jetzt gilt die Losnummer (``lot=`` im Link, beim alten Portal
  zusätzlich die Endung der Quell-ID; widersprechen sie sich, gibt es kein Paar): kennen beide Seiten ihr Los, muss es gleich sein.
  Probelauf: 275 Paare.
* *Gleiche Frist als Entscheid.* Bleibt eine Gruppe mehrdeutig (z. B. evergabe.de: zwei alte Bekanntmachungen desselben Verfahrens
  mit verlängerter Frist, beide verlinken dasselbe Verfahren bei evergabe.de), zählen nur Kanten mit gleichem Fristtag – und nur,
  wenn alle Beteiligten eine Frist haben. Probelauf: 15 Paare (13 evergabe.de, je 1 ai-ag-prod und ai-dabl).
* *Ohne Link (Ersatzschlüssel).* Haben beide Seiten keinen Link-Schlüssel (hessen, editor), gilt ein Paar nur bei gleichem Titel,
  gleicher Art, gleichem Auftraggeber (ohne Groß-/Kleinschreibung) und gleichem Fristtag bzw. – ohne Frist – gleichem
  Veröffentlichungstag; dieser Schlüssel muss auf beiden Seiten genau einmal vorkommen. Ohne beides kein Paar. Im Bestand vom
  13.12. greift das nicht: die übrigen 77 alten hessen-Zeilen ohne Link sind vergebene Aufträge, deren neue Seite kein
  Veröffentlichungsdatum nennt (Auftraggeber und gleiche Beschreibung wären bei 31 eindeutig – bewusst nicht übernommen).
* Eine neue Quell-ID, die schon eine Version des alten Portals trägt (früher zusammengeführt), nimmt keine zweite alte auf.

**Nachtrag 21.12.2026 (Befund nach dem Neueinlesen mit Veröffentlichungsdatum).** Seit der Adapter das Datum der neuen Liste liest
(``service_bund.NeueZeile.veroeffentlicht``), trägt der Ersatzschlüssel auch bei vergebenen Aufträgen. Getrennt blieben aber 544
neue Vergaben mit einem Zwilling des alten Portals (gleicher Titel, Auftraggeber, Art und Veröffentlichungstag), 279 davon 1:1:
die alte Seite (svb, obb, gmsh, asp, editor) verlinkte nur die Startseite der Plattform oder nichts, die neue nennt die
Bekanntmachung (``berlin.de/vergabeplattform/…/649030``, ``vergabe.bayern.de/…?details=1089794``) – „ohne Link auf beiden Seiten“
galt also nicht. Stichprobe 7 Paare: 6 dieselbe Vergabe (Titel, Stelle, Datum, Frist, Ort, Text gleich), wo beide einen
Auftragnehmer nennen, 57 von 60 gleich. Darum genügt jetzt die alte Seite ohne Link (Regel ``alt_ohne_link``); hat die alte einen
Link, muss er weiterhin gemeinsam sein.
"""

from __future__ import annotations

import re
import zipfile
from collections import defaultdict
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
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
# Adresse ohne Pfad, aber mit Kennung in der Abfrage: ``bund.vergabe24.de/?hash=5dfef789cb195189ed9ca6e690f844ce`` (Befund 13.12.2026)
KENNUNG_IN_ABFRAGE = re.compile(r"^(?:[0-9a-f]{16,}|[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})$", re.I)
# Los im Link (Healy Hudson ``…/awardnotice?lot=3``) und in der alten Quell-ID (``healyhudson/2026/11/<GUID>_3``)
LOS_IM_LINK = re.compile(r"^lot=(\d+)$", re.I)
LOS_IN_QUELL_ID = re.compile(r"^healyhudson/\d{4}/\d{2}/[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}_(\d+)$", re.I)
LOS = "los:"
ALT_PORTAL = "www.service.bund.de/IMPORTE/"

Lesen = Callable[[str], bytes | None]  # Rohdatei relativ zu raw/archive → Inhalt (None: nicht lesbar)


def ist_neu(quell_id: str) -> bool:
    return quell_id.startswith(NEU)


def ist_alt_url(quell_url: str | None) -> bool:
    """Adresse einer Seite des alten Portals (``https://www.service.bund.de/IMPORTE/Ausschreibungen/…``)."""
    return ALT_PORTAL in (quell_url or "")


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
    abfrage_teile = sorted(x for x in teile.query.split("&") if x)
    if not host or any(host == f or host.endswith("." + f) for f in FREMD):
        return set()
    if (not pfad or STARTSEITE.search(pfad)) and not any(KENNUNG_IN_ABFRAGE.match(x.partition("=")[2]) for x in abfrage_teile):
        return set()
    abfrage = "&".join(abfrage_teile)
    ergebnis = {"url:" + (f"{host}{pfad or '/'}" + (f"?{abfrage}" if abfrage else "")).lower()}
    ergebnis |= {"cx:" + m.upper() for m in CX.findall(url)}
    ergebnis |= {"guid:" + m.lower() for m in GUID.findall(url)}
    if "subreport" in host:
        ergebnis |= {"sr:" + m for m in SUBREPORT_NR.findall(url)}
    ergebnis |= {LOS + m.group(1) for x in abfrage_teile if (m := LOS_IM_LINK.match(x))}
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


def _tag(wert: datetime | None) -> date | None:
    """Kalendertag in Berlin (SQLite liefert ohne Zeitzone: gilt als UTC wie in ``pipeline._eingang``)."""
    if wert is None:
        return None
    return (wert if wert.tzinfo else wert.replace(tzinfo=timezone.utc)).astimezone(h.BERLIN).date()


# ------------------------------------------------------------------ Paare finden


@dataclass
class Eintrag:
    """Eine Quell-ID (alle Versionen) für den Abgleich."""

    quell_id: str
    titel: str
    art: str
    rohdateien: list[str]  # neueste Version zuerst
    ids: list[int] = field(default_factory=list)
    auftraggeber: str | None = None
    frist: date | None = None  # Angebotsfrist der neuesten Version mit Frist (Tag)
    veroeffentlicht: date | None = None  # Veröffentlichung laut Quelle, früheste Version (Tag)
    hat_alt: bool = False  # eine Version stammt vom alten Portal (neue Quell-ID schon zusammengeführt)


@dataclass
class Paar:
    alt: str
    neu: str
    titel: str
    art: str
    schluessel: list[str]
    regel: str = "link"  # link | los | frist | ohne_link


def _eintraege(zeilen: Iterable[BekanntmachungZeile]) -> dict[str, Eintrag]:
    ergebnis: dict[str, Eintrag] = {}
    for z in sorted(zeilen, key=lambda z: -z.version):
        e = ergebnis.setdefault(z.quell_id, Eintrag(z.quell_id, z.titel, z.bekanntmachungsart, []))
        e.ids.append(z.id)
        if z.rohdatei:
            e.rohdateien.append(z.rohdatei)
        if e.auftraggeber is None:
            e.auftraggeber = z.auftraggeber_name
        if e.frist is None:
            e.frist = _tag(z.angebotsfrist)
        if z.veroeffentlicht_am is not None:  # absteigend: die früheste Version gewinnt
            e.veroeffentlicht = _tag(z.veroeffentlicht_am)
        e.hat_alt = e.hat_alt or ist_alt_url(z.quell_url)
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
    """Eindeutige Paare (alte Quell-ID, neue Quell-ID) mit gleichem Titel, gleicher Art und gemeinsamem Link-Schlüssel (bei Losen
    gleichem Los; mehrdeutig: gleicher Fristtag), ohne Link auf der alten Seite mit gleichem Ersatzschlüssel. ``zahlen`` sammelt die
    Paare je Regel und die Gründe, aus denen Kandidaten kein Paar werden."""
    zahlen = zahlen if zahlen is not None else {}
    je_titel: dict[tuple[str, str], tuple[list[Eintrag], list[Eintrag]]] = defaultdict(lambda: ([], []))
    for e in alte:
        je_titel[(titel_schluessel(e.titel), e.art)][0].append(e)
    for e in neue:
        je_titel[(titel_schluessel(e.titel), e.art)][1].append(e)
    paare: list[Paar] = []
    gepaart: set[str] = set()

    def zaehlen(grund: str, n: int = 1) -> None:
        zahlen[grund] = zahlen.get(grund, 0) + n

    def annehmen(a: Eintrag, n: Eintrag, gemeinsam: Iterable[str], regel: str) -> None:
        if n.hat_alt:  # schon mit einer alten Quell-ID zusammengeführt: keine zweite
            zaehlen("neu_schon_zusammengefuehrt")
            return
        paare.append(Paar(a.quell_id, n.quell_id, a.titel, a.art, sorted(gemeinsam), regel))
        gepaart.update((a.quell_id, n.quell_id))
        zaehlen(f"paare_{regel}")

    for (_, art), (a_liste, n_liste) in sorted(je_titel.items()):
        if not a_liste or not n_liste:
            continue
        kanten: list[Kante] = []
        for a in a_liste:
            for n in n_liste:
                gemeinsam = {k for k in schluessel(a) & schluessel(n) if not k.startswith(LOS)}
                if not gemeinsam:
                    continue
                if not _los_passt(a, schluessel(a), n, schluessel(n)):
                    zaehlen("anderes_los")
                    continue
                kanten.append((a, n, gemeinsam))
        vergeben: set[str] = set()
        if kanten:
            eindeutig, rest = _eindeutig(kanten)
            for a, n, gemeinsam in eindeutig:
                annehmen(a, n, gemeinsam, "los" if _lose(a, schluessel(a)) and _lose(n, schluessel(n)) else "link")
            # Gleichstand: dieselbe Frist entscheidet, wenn alle Beteiligten eine haben (evergabe.de: zwei alte Bekanntmachungen
            # desselben Verfahrens mit verlängerter Frist, die neue Seite hat die letzte)
            if rest and all(a.frist and n.frist for a, n, _ in rest):
                eindeutig2, rest = _eindeutig([k for k in rest if k[0].frist == k[1].frist])
                for a, n, gemeinsam in eindeutig2:
                    annehmen(a, n, gemeinsam, "frist")
                rest_ids = {x.quell_id for a, n, _ in rest for x in (a, n)}
                rest = [k for k in kanten if k[0].quell_id in rest_ids or k[1].quell_id in rest_ids]
            zaehlen("mehrdeutig", len(rest))
            vergeben = {x.quell_id for a, n, _ in rest for x in (a, n)}
        # Ohne Link auf beiden Seiten: Ersatzschlüssel Auftraggeber + Frist- bzw. Veröffentlichungstag, auf beiden Seiten eindeutig
        # (gezählt über alle noch offenen Einträge des Titels, auch solche mit Link)
        offen_a = [a for a in a_liste if a.quell_id not in vergeben and a.quell_id not in gepaart]
        offen_n = [n for n in n_liste if n.quell_id not in vergeben and n.quell_id not in gepaart]
        ersatz: dict[tuple, tuple[list[Eintrag], list[Eintrag]]] = defaultdict(lambda: ([], []))
        for a in offen_a:
            if (k := _ersatz(a)) is not None:
                ersatz[k][0].append(a)
        for n in offen_n:
            if (k := _ersatz(n)) is not None:
                ersatz[k][1].append(n)
        ersatz_paare = 0
        for (ag, merkmal, tag), (ea, en) in ersatz.items():
            # die alte Seite ohne Link genügt (Nachtrag 21.12.2026): svb, obb, gmsh, asp verlinkten im alten Portal nur ihre
            # Startseite, die neue Seite nennt die Bekanntmachung der Plattform; hat die alte einen Link, muss er gemeinsam sein
            if len(ea) == 1 and len(en) == 1 and not schluessel(ea[0]):
                annehmen(ea[0], en[0], [f"{merkmal}:{tag.isoformat()}"], "alt_ohne_link" if schluessel(en[0]) else "ohne_link")
                ersatz_paare += 1
        if not kanten and not ersatz_paare:
            zaehlen("titel_ohne_gemeinsamen_link")
    zahlen["paare"] = len(paare)
    return paare


Kante = tuple[Eintrag, Eintrag, set[str]]


def _eindeutig(kanten: list[Kante]) -> tuple[list[Kante], list[Kante]]:
    """Kanten, deren beide Enden genau eine Kante haben, und der Rest."""
    grad_a: dict[str, int] = defaultdict(int)
    grad_n: dict[str, int] = defaultdict(int)
    for a, n, _ in kanten:
        grad_a[a.quell_id] += 1
        grad_n[n.quell_id] += 1
    eindeutig = [k for k in kanten if grad_a[k[0].quell_id] == 1 and grad_n[k[1].quell_id] == 1]
    return eindeutig, [k for k in kanten if not (grad_a[k[0].quell_id] == 1 and grad_n[k[1].quell_id] == 1)]


def _lose(e: Eintrag, schluessel: set[str]) -> set[str]:
    """Losnummern eines Eintrags: aus den Links (``lot=``) und, beim alten Portal, aus der Endung der Quell-ID."""
    lose = {k.removeprefix(LOS) for k in schluessel if k.startswith(LOS)}
    if m := LOS_IN_QUELL_ID.match(e.quell_id):
        lose.add(str(int(m.group(1))))
    return {str(int(x)) for x in lose}


def _los_passt(a: Eintrag, sa: set[str], n: Eintrag, sn: set[str]) -> bool:
    """Kennen beide Seiten ihr Los, muss es dasselbe sein; mehrere (widersprüchliche) Losnummern auf einer Seite: kein Paar."""
    la, ln = _lose(a, sa), _lose(n, sn)
    if len(la) > 1 or len(ln) > 1:
        return False
    return not (la and ln) or la == ln


def _ersatz(e: Eintrag) -> tuple[str, str, date] | None:
    """Ersatzschlüssel ohne Link: Auftraggeber und Fristtag, ohne Frist der Veröffentlichungstag; ohne beides keiner."""
    ag = titel_schluessel(e.auftraggeber)
    if not ag:
        return None
    if e.frist:
        return ag, "frist", e.frist
    if e.veroeffentlicht:
        return ag, "veroeffentlicht", e.veroeffentlicht
    return None


# ------------------------------------------------------------------ Umschreiben


def umschreiben(sitzung: Session, alt: str, neu: str, quelle: str = KENNUNG) -> int:
    """Alte Quell-ID ``alt`` wird ``neu``: ihre Versionen behalten ihre Nummern (zuerst), die schon vorhandenen Versionen von
    ``neu`` rücken dahinter. Unterlagen (und ihr Abholstand) wandern mit; der Eingang aller Versionen ist der früheste. Liefert
    die Zahl der umgeschriebenen alten Zeilen. ``quelle``: auch für verschobene Dateien anderer Quellen (``verschoben.py``)."""
    B = BekanntmachungZeile
    alte = list(sitzung.scalars(select(B).where(B.quelle == quelle, B.quell_id == alt).order_by(B.version)))
    if not alte:
        return 0
    versatz = max(z.version for z in alte)
    neue = list(sitzung.scalars(select(B).where(B.quelle == quelle, B.quell_id == neu).order_by(B.version.desc())))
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
        sitzung.execute(update(tabelle).where(tabelle.quelle == quelle, tabelle.quell_id == alt).values(quell_id=neu))
    sitzung.flush()
    return len(alte)


# ------------------------------------------------------------------ Import


def beim_import(sitzung: Session, modell: Bekanntmachung, rohdaten: bytes, lesen: Lesen | None) -> str | None:
    """Neue Seite (``tender/<Nr>``), deren Quell-ID noch nicht in der Datenbank steht: passt genau eine alte Zeile (Titel, Art,
    gemeinsamer Link und gleiches Los, ohne Link auf beiden Seiten der Ersatzschlüssel) und keine andere neue Zeile zu ihr, wird die
    alte auf ``tender/<Nr>`` umgeschrieben; der Import ordnet die Seite danach als nächste Version ein. Liefert die alte Quell-ID
    oder None."""
    if lesen is None or modell.quelle != KENNUNG or not ist_neu(modell.quell_id):
        return None
    B = BekanntmachungZeile
    if sitzung.scalar(select(B.id).where(B.quelle == KENNUNG, B.quell_id == modell.quell_id).limit(1)) is not None:
        return None
    # ohne Link nur über den Ersatzschlüssel (Auftraggeber + Frist- bzw. Veröffentlichungstag, Nachtrag 13.12.2026)
    eigene = schluessel_der_rohdatei(rohdaten)
    # Kandidaten mit gleichem Titel (beide Parser normalisieren ihn gleich: Leerraum, weiche Trennstriche)
    kandidaten = sitzung.scalars(select(B).where(B.quelle == KENNUNG, B.bekanntmachungsart == modell.bekanntmachungsart,
                                                 B.titel == modell.titel))
    eintraege = _eintraege(kandidaten)
    speicher = Schluesselspeicher(lesen)
    neue_seite = Eintrag(modell.quell_id, modell.titel, modell.bekanntmachungsart, [], auftraggeber=modell.auftraggeber_name,
                         frist=_tag(modell.angebotsfrist), veroeffentlicht=_tag(modell.veroeffentlicht_am))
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
