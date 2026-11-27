"""Vergebene Aufträge im Landesportal Sachsen-Anhalt (24.11.2026, Ex-post gleichberechtigt), Teil der Kennung
``evergabe-sachsen-anhalt``.

Befund 24.11.2026: Die Seite ``/auftragserteilungen-binnenmarktrelevanz`` verlinkt zwei Sammel-PDFs im Ordner
``vergebene_Aufträge``: „§ 20 VOB/A – nach Zuschlagserteilung“ und „§ 30 UVgO – nach Zuschlagserteilung“ (Word-Tabellen,
je 12 Seiten; der Dateiname trägt den Stand, z. B. ``20_11_2026_VOB-Vorlage.pdf``, die Datei wird also laufend ersetzt).
Je Zeile ein vergebener Auftrag gut 20 meldender Stellen (Landkreise, Städte, AIB Magdeburg, Uniklinikum Halle …):

* VOB: Auftraggeber (mit Anschrift und darunter dem Veröffentlichungsdatum), Vergabeart, Auftragsgegenstand, Ort,
  Beauftragtes Unternehmen;
* UVgO: Vergabestelle, Vergabeart, Gegenstand der Ausschreibung, Beauftragtes Unternehmen, Zeitraum (mit
  „Veröffentl: TT.MM.JJJJ“).

Gelesen werden die Textläufe mit ihren Koordinaten (pypdf, ``visitor_text``): Die linke Kante jeder Spalte ist die
häufigste Anfangsposition unter ihrer Überschrift, eine Tabellenzeile beginnt mit dem ersten Wort einer Vergabeart
(„Freihändige“, „Beschränkte“, „Verhandlungsve…“), Zeilen dürfen über den Seitenwechsel laufen. Der Layout-Modus von
pypdf taugt hier nicht, er verschiebt Spalten gegeneinander (UVgO: „… Merseburg 80333München“).

Die Einträge haben keine Nummer. Quell-ID ``zuschlag-<vob|uvgo>-<Datum>-<Prüfsumme>``; die Prüfsumme geht über
Auftraggeber, Gegenstand und Unternehmen, nur Buchstaben und Ziffern (Zeilenumbrüche und Trennungen ändern sie nicht).
Rohdatei: ZIP mit ``liste.url`` (das PDF), ``eintrag.txt`` (Quell-ID) und ``liste.pdf`` (unverändert), wie
``lmbv-einkauf``.
"""

from __future__ import annotations

import hashlib
import io
import re
import zipfile
from collections import Counter
from dataclasses import dataclass, field
from datetime import date, datetime

from ausschreibungen.crawler import html_hilfen as h
from ausschreibungen.crawler import kommunal_dvv as kd
from ausschreibungen.model.schema import Bekanntmachung

SEITE = "https://evergabe.sachsen-anhalt.de/auftragserteilungen-binnenmarktrelevanz"
PRAEFIX = "zuschlag-"
ZIP_ZEIT = (2026, 1, 1, 0, 0, 0)
# Links der Sammel-PDFs auf der Seite (``…/vergebene_Aufträge/20_11_2026_VOB-Vorlage.pdf``)
PDF_LINK = re.compile(r'href="([^"]*/vergebene_Auftr(?:%C3%A4|ä)ge/[^"]*(?:VOB|UVgO)[^"]*\.pdf)"', re.I)
# Spaltenköpfe (erste Kopfzeile) → Feld
KOEPFE = (
    (r"^Auftraggeber|^Vergabestelle", "auftraggeber"),
    (r"^Vergabeart", "verfahren"),
    (r"^(?:Auftrags)?[Gg]egenstand", "gegenstand"),
    (r"^Ort\b", "ort"),
    (r"^Beauftragte", "unternehmen"),
    (r"^Zeitraum", "zeitraum"),
)
# nicht „Wettbewerb“: Folgezeile von „Beschränkte Ausschreibung ohne Teilnahme-“ (ZV Ostharz)
VERGABEART_ANFANG = re.compile(r"^(?:Freih|Beschr|Verhandl|Öffentl|Offene|Nicht|Direkt|Dringl|Wettbewerblich)", re.I)
DATUM = re.compile(r"\d{2}\.\d{2}\.\d{4}")
VEROEFFENTLICHT = re.compile(r"Ver[öo]ffentl\w*\.?\s*:?\s*(\d{2}\.\d{2}\.\d{4})", re.I)
ANSCHRIFT = re.compile(r"\d{5}|\bTel\b|\bFax\b|@|\d+\s*[a-z]?\s*,?\s*$|^\d{2}\.\d{2}\.\d{4}", re.I)
STRASSE_NACH_KOMMA = re.compile(r"^\s*(?:[A-ZÄÖÜ][\w.\-]*(?:[Ss]tra(?:ß|ss)e|[Ss]tr\.|[Pp]latz|[Ww]eg|[Rr]ing|[Aa]llee|[Dd]amm|[Gg]asse|[Mm]arkt|[Uu]fer)\s*\d|\d{5})")
BINDEWORT = re.compile(r"^(?:und|oder|bzw\.?|sowie)\b")
# kleine Wörter am Zeilenanfang, die ein eigenes Wort sind (keine Fortsetzung eines getrennten Worts)
KLEINWORT = re.compile(r"^(?:und|oder|bzw|sowie|für|fur|den|der|die|das|des|dem|ein|eine|einer|eines|einem|einen|in|im|ins|zur|zum|zu"
                       r"|von|vom|mit|ohne|nach|gem|gemäß|bis|bei|an|am|auf|aus|über|unter|vor|als|sowie|inkl|einschl|incl|ca|i(?=\.)|u(?=\.)|d(?=\.)"
                       r"|v(?=\.)|z(?=\.)|ehem|öffentl|öffentliche[nrs]?|einschließlich|zwischen|gegenüber|neben|hinter|wegen|durch|um)\b")


@dataclass
class Lauf:
    t: float  # Abstand vom oberen Seitenrand
    x: float
    text: str
    groesse: float


@dataclass
class Zeile:
    ordnung: str  # VOB/A bzw. UVgO
    zellen: dict[str, list[list[Lauf]]] = field(default_factory=dict)  # Feld → Textzeilen der Zelle
    namen: dict[str, str] = field(default_factory=dict)  # Feld → Spaltenkopf

    def text(self, feld: str) -> str:
        return zelltext(self.zellen.get(feld, []))

    def zeilen(self, feld: str) -> list[str]:
        return [z for z in (h.norm(_zeile(l)) for l in self.zellen.get(feld, [])) if z]

    @property
    def datum(self) -> date | None:
        for feld in self.zellen:
            if m := VEROEFFENTLICHT.search(self.text(feld)):
                return h.datum_de(m.group(1))
        if m := re.search(r"(\d{2}\.\d{2}\.\d{4})\s*$", self.text("auftraggeber")):
            return h.datum_de(m.group(1))
        return None

    @property
    def auftraggeber(self) -> str:
        """Name ohne Anschrift: die Zeilen bis zur ersten mit Straße, PLZ, Telefon oder Mail; ein Komma vor der Straße
        („(AIB Magdeburg), Otto-Hahn-Straße 1“) beendet ihn auch."""
        alle = self.zeilen("auftraggeber")
        name: list[str] = []
        for z in alle:
            if name and ANSCHRIFT.search(z):
                break
            name.append(z)
        text = _verbinden(name)
        voll = _verbinden(alle)
        for m in re.finditer(r",", text):
            if STRASSE_NACH_KOMMA.match(voll[m.end():]):
                return text[:m.start()].strip()
        return DATUM.sub("", text).strip(" ,")

    @property
    def schluessel(self) -> str:
        roh = "|".join(re.sub(r"[^0-9a-zäöüß]", "", self.text(f).lower()) for f in ("auftraggeber", "gegenstand", "unternehmen"))
        pruef = hashlib.sha1(roh.encode()).hexdigest()[:10]
        tag = self.datum.isoformat() if self.datum else "ohne-datum"
        return f"{PRAEFIX}{'vob' if self.ordnung.startswith('VOB') else 'uvgo'}-{tag}-{pruef}"


def _zeile(laeufe: list[Lauf]) -> str:
    """Läufe einer Textzeile: Word setzt Bindestriche als eigene Läufe und Leerzeichen danach nur als Abstand
    („Immobilien“ „-“ „und “); ein Abstand von mehr als einem Punkt hinter dem Strich ist ein Leerzeichen."""
    text = ""
    for i, l in enumerate(laeufe):
        if i and l.text and not l.text[0].isspace() and text and not text[-1].isspace():
            vor = laeufe[i - 1]
            if vor.text.strip() in ("-", "–") and l.x - (vor.x + (0.333 if vor.text.strip() == "-" else 0.5) * vor.groesse) > 1.0:
                text += " "
        text += l.text
    return text


def _verbinden(zeilen: list[str]) -> str:
    """Zeilen einer Zelle, in der Regel mit Leerzeichen. Ohne: „Verhandlungs-“ + „vergabe“ (Strich fällt weg), „Otto-Hahn-“ +
    „Straße“ (Strich bleibt) und Wörter, die die schmalen UVgO-Spalten ohne Strich trennen („Verhandlungsve“ + „rgabe“,
    „Fachplanungsleistunge“ + „n TGA“): die Folgezeile beginnt klein und nicht mit einem eigenen kleinen Wort („und“, „für“ …)."""
    text, leer_davor = "", False
    for roh in zeilen:
        z = roh.strip()
        if not z:
            continue
        if not text:
            text = z
        elif leer_davor:
            text += " " + z  # Word hat das Leerzeichen am Zeilenende mitgeschrieben („Netzgesellschaft Strom “ + „mbH“)
        elif text.endswith(("-", "–")) and len(text) > 1 and text[-2].isspace():
            text += " " + z  # „Netzanschluss -“ + „Mittelspannungsnetz“
        elif text.endswith("-") and BINDEWORT.match(z):
            text += " " + z  # „Maler-“ + „und Lackierarbeiten“
        elif text.endswith("-") and z[:1].islower():
            text = text[:-1] + z
        elif text.endswith("-") or (z[:1].islower() and text[-1].isalpha() and not KLEINWORT.match(z)):
            text += z
        else:
            text += " " + z
        leer_davor = roh[-1:].isspace()
    text = re.sub(r",(?=[A-Za-zÄÖÜäöü(])", ", ", text)  # „GmbH,“ am Zeilenende vor „Brienner Straße“
    return h.norm(text) or ""


def zelltext(zeilen: list[list[Lauf]]) -> str:
    return _verbinden([_zeile(l) for l in zeilen])


def _laeufe(seite) -> list[Lauf]:
    laeufe: list[Lauf] = []

    def besucher(text, cm, tm, font, groesse):
        if text and text.strip():
            x = tm[4] * cm[0] + tm[5] * cm[2] + cm[4]
            y = tm[4] * cm[1] + tm[5] * cm[3] + cm[5]
            laeufe.append(Lauf(round(-y, 1), round(x, 1), text.replace("\xa0", " "), (groesse or 10) * abs(tm[0] or 1) * abs(cm[0] or 1)))

    seite.extract_text(visitor_text=besucher)
    return laeufe


def _textzeilen(laeufe: list[Lauf]) -> list[list[Lauf]]:
    """Läufe einer Spalte nach Textzeilen (gleiche Höhe ±2 Punkte), je Zeile nach x."""
    zeilen: list[list[Lauf]] = []
    for l in sorted(laeufe, key=lambda l: (l.t, l.x)):
        if zeilen and abs(zeilen[-1][0].t - l.t) <= 2:
            zeilen[-1].append(l)
        else:
            zeilen.append([l])
    return [sorted(z, key=lambda l: l.x) for z in zeilen]


def ordnung_des_pdfs(text: str) -> str | None:
    if re.search(r"§\s*20\s*VOB", text):
        return "VOB/A"
    if re.search(r"§\s*30\s*UVgO", text):
        return "UVgO"
    return None


_ZWISCHENSPEICHER: dict[str, list[Zeile]] = {}


def zeilen_des_pdfs(pdf: bytes) -> list[Zeile]:
    """Tabellenzeilen des PDFs; je PDF einmal gelesen (Import und Reparse parsen dasselbe PDF für jede seiner Zeilen)."""
    schluessel = hashlib.sha256(pdf).hexdigest()
    if schluessel not in _ZWISCHENSPEICHER:
        if len(_ZWISCHENSPEICHER) >= 4:
            _ZWISCHENSPEICHER.pop(next(iter(_ZWISCHENSPEICHER)))
        _ZWISCHENSPEICHER[schluessel] = _zeilen_lesen(pdf)
    return _ZWISCHENSPEICHER[schluessel]


def _zeilen_lesen(pdf: bytes) -> list[Zeile]:
    from pypdf import PdfReader

    leser = PdfReader(io.BytesIO(pdf))
    ordnung = None
    ergebnis: list[Zeile] = []
    offen: Zeile | None = None
    for seite in leser.pages:
        laeufe = _laeufe(seite)
        ordnung = ordnung or ordnung_des_pdfs(" ".join(l.text for l in sorted(laeufe, key=lambda l: (l.t, l.x))[:40]))
        kopf = next((l for l in laeufe if re.match(r"^\s*Vergabeart", l.text)), None)
        if kopf is None:
            continue
        kopfzeile = [l for l in laeufe if abs(l.t - kopf.t) <= 2]
        spalten: list[tuple[float, str, str]] = []  # (linke Kante, Feld, Kopf)
        daten = [l for l in laeufe if l.t > kopf.t + 15]
        # Seitenzahl unten (allein in der letzten Zeile)
        if daten:
            unten = max(l.t for l in daten)
            letzte = [l for l in daten if abs(l.t - unten) <= 2]
            if re.fullmatch(r"\d{1,3}", "".join(l.text for l in letzte).strip()):
                daten = [l for l in daten if l not in letzte]
        haeufig = Counter(l.x for l in daten)
        for l in sorted(kopfzeile, key=lambda l: l.x):
            feld = next((f for muster, f in KOEPFE if re.search(muster, l.text.strip())), None)
            if feld is None or any(f == feld for _, f, _ in spalten):
                continue
            kandidaten = [(n, x) for x, n in haeufig.items() if l.x - 35 < x <= l.x + 1]
            kante = 0.0 if not spalten else (max(kandidaten)[1] if kandidaten else l.x - 6)
            spalten.append((kante, feld, l.text.strip()))
        if not any(f == "verfahren" for _, f, _ in spalten):
            continue
        spalten.sort()
        zuordnung: dict[str, list[Lauf]] = {f: [] for _, f, _ in spalten}
        for l in daten:
            # 4 Punkte Spiel: manche Zellen beginnen etwas weiter links (UVgO, MLU „prefrontal cortex GmbH“ bei 372,3 statt 375,7)
            feld = next((f for kante, f, _ in reversed(spalten) if l.x + 4 >= kante), spalten[0][1])
            zuordnung[feld].append(l)
        # Beginn einer Tabellenzeile: erste Textzeile einer Vergabeart; steht die Vergabeart erst in der zweiten Zeile
        # (MLU „Kapillarelektrophoreseg-erät“, Vergabeart „Direktauftrag“ eine Zeile tiefer), beginnt die Zeile mit der
        # Textzeile direkt darüber, wenn dort schon Stelle und Gegenstand stehen (nicht das Datum der Zeile davor, VOB)
        anfaenge = []
        for z in _textzeilen(zuordnung["verfahren"]):
            if VERGABEART_ANFANG.match(_zeile(z).strip()):
                a = z[0].t
                oben = [l.t for l in zuordnung["gegenstand"] if a - 11.5 < l.t < a - 2]
                if oben:
                    t = min(oben)
                    stelle = "".join(l.text for l in zuordnung["auftraggeber"] if abs(l.t - t) <= 2).strip()
                    if stelle and not DATUM.fullmatch(stelle) and not any(abs(l.t - t) <= 2 for l in zuordnung["verfahren"]):
                        a = t
                anfaenge.append(a)
        for feld, ll in zuordnung.items():
            for l in ll:
                vorher = [a for a in anfaenge if a - 3 <= l.t]
                nr = anfaenge.index(max(vorher)) if vorher else -1
                l.__dict__["nr"] = nr
        for nr in range(-1, len(anfaenge)):
            if nr >= 0:
                offen = Zeile(ordnung or "", namen={f: k for _, f, k in spalten})
                ergebnis.append(offen)
            if offen is None:
                continue  # Text vor der ersten Zeile der ersten Seite
            for feld, ll in zuordnung.items():
                teil = [l for l in ll if l.__dict__["nr"] == nr]
                if teil:
                    offen.zellen.setdefault(feld, []).extend(_textzeilen(teil))
    for z in ergebnis:
        z.ordnung = ordnung or ""
    return [z for z in ergebnis if z.text("gegenstand")]


def eindeutig(zeilen: list[Zeile]) -> dict[str, Zeile]:
    """Quell-ID → Zeile; doppelte Zeilen (VG Seehausen „Fachplanungsleistungen TGA Elektro“ zweimal) zählen einmal."""
    ergebnis: dict[str, Zeile] = {}
    for z in zeilen:
        ergebnis.setdefault(z.schluessel, z)
    return ergebnis


def pdf_links(seite: bytes, basis: str = SEITE) -> list[str]:
    from urllib.parse import urljoin

    text = seite.decode("utf-8", "replace")
    return list(dict.fromkeys(urljoin(basis, m.group(1).replace("&amp;", "&")) for m in PDF_LINK.finditer(text)))


def buendel(liste: str, quell_id: str, pdf: bytes) -> bytes:
    puffer = io.BytesIO()
    with zipfile.ZipFile(puffer, "w", zipfile.ZIP_DEFLATED) as archiv:
        for name, inhalt in (("liste.url", liste.encode()), ("eintrag.txt", quell_id.encode()), ("liste.pdf", pdf)):
            info = zipfile.ZipInfo(name, date_time=ZIP_ZEIT)
            info.compress_type = zipfile.ZIP_DEFLATED
            archiv.writestr(info, inhalt)
    return puffer.getvalue()


def entbuendeln(rohdaten: bytes) -> tuple[str, str, bytes]:
    try:
        with zipfile.ZipFile(io.BytesIO(rohdaten)) as archiv:
            if not {"liste.url", "eintrag.txt", "liste.pdf"} <= set(archiv.namelist()):
                raise ValueError("evergabe-sachsen-anhalt: ZIP ohne liste.url/eintrag.txt/liste.pdf")
            return archiv.read("liste.url").decode(), archiv.read("eintrag.txt").decode(), archiv.read("liste.pdf")
    except zipfile.BadZipFile as fehler:
        raise ValueError("evergabe-sachsen-anhalt: Rohdatei ist kein ZIP") from fehler


def bekanntmachung_aus_zip(rohdaten: bytes, abgerufen_am: datetime, kennung: str, veroeffentlicht_am: datetime | None = None) -> Bekanntmachung:
    liste, quell_id, pdf = entbuendeln(rohdaten)
    zeile = eindeutig(zeilen_des_pdfs(pdf)).get(quell_id)
    if zeile is None:
        raise ValueError(f"{kennung}: Zeile {quell_id} nicht in {liste}")
    verfahren = zeile.text("verfahren") or None
    titel = zeile.text("gegenstand")
    teile = [f"{zeile.namen.get(f, f)}: {zeile.text(f)}" for f in zeile.zellen if zeile.text(f) and f != "unternehmen"]
    if zeile.text("unternehmen"):
        teile.append(f"Beauftragtes Unternehmen: {zeile.text('unternehmen')}")
    ort = zeile.text("ort")
    return h.bekanntmachung(
        rohdaten,
        quelle=kennung,
        quell_id=quell_id,
        quell_url=f"{liste}#{quell_id}",
        abgerufen_am=abgerufen_am,
        bekanntmachungsart="vergabebekanntmachung",
        titel=titel,
        auftraggeber_name=zeile.auftraggeber or None,
        verfahrensart=verfahren,
        verfahrensart_eforms=h.verfahrensart_eforms(verfahren),
        vergabeordnung=zeile.ordnung or None,
        auftragsart="bauleistung" if zeile.ordnung == "VOB/A" else h.auftragsart(titel),
        ausfuehrungsorte=[ort] if ort else [],
        veroeffentlicht_am=kd._berlin(zeile.datum) or veroeffentlicht_am,
        volltext=f"{'§ 20 VOB/A' if zeile.ordnung == 'VOB/A' else '§ 30 UVgO'} – nach Zuschlagserteilung\n" + "\n".join(teile),
        volltext_quelle="pdf",
        bundesland="ST",
        land="DE",
    )
