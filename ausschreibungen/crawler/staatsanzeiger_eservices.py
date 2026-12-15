"""Adapter Staatsanzeiger eServices (Bayern, SeS-System; Kennung ``staatsanzeiger-eservices``), Welle 11 (17.11.2026).

Befund 17.11.2026: Die Bekanntmachungssuche ``/besuJs/SearchStandardStart`` (Rahmen von ``sol-b.html``) ist ohne
Anmeldung nutzbar: Formular mit Postleitzahl (ein- bis fünfstellig), Ort, Rubrik, Suchwort und verdeckter
Sitzungsnummer ``z_tuid`` (je Seitenaufruf neu), ``POST /besuJs/SearchBeksStandard``. Ohne Einschränkung meldet die Seite
„Die Suche liefert zu viele Ergebnisse“; mit einer zweistelligen Postleitzahl kommt eine Trefferliste (alle Treffer
auf einer Seite) mit den Spalten Detail (Nummer = ``z_bdf_sq``), Rubrik (Hochbau, Tiefbau, Dienstleistungen,
Lieferleistungen, Arch.- und Ing.-Leist., Landschaftsbau, Sonstige, Vorankündigung, Vergebene Aufträge), Suchergebnis
(CPV-Codes oder Gegenstand), Ort, Ablauf. Die Detailseite ``BekShowDetailGate?…`` zeigt die Bekanntmachungsnummer
(„2026-11-0181797“) und bettet per iframe die zuletzt geöffnete Bekanntmachung ein: ``BekShowPdf`` (PDF mit
Auftraggeber, Vergabenummer, Bezeichnung) oder ``BekTextShowFromBlob`` (eForms-Ansicht als ``<pre>``-Text mit „Offizielle
Bezeichnung“, „Titel“, „Interne Kennung“, „Verfahrensart“). Beide hängen an der Sitzung, die gesucht hat; Detail-Links
früherer Suchen derselben Sitzung bleiben gültig. Ein Teil der
Treffer führt auf ``BekShowDetailGateLogin`` („nur als registrierter Kunde“): keine Umgehung, diese Treffer werden
übergangen (gezählt im Log). Fundort: 318 Vergabeunterlagen-Links im Datenservice in 90 Tagen (111 national).

Suche: je Abschnitt eine Ziffer 0–9 als Postleitzahl; meldet die Seite zu viele Treffer, wird um eine Ziffer
verfeinert (bis fünf Stellen). Jede Suche ist eine Listenseite; die Details einer Seite werden geladen, bevor die
nächste Suche die Sitzung weiterführt.

Rohdatei = ZIP mit ``suche.txt`` (Postleitzahl der Suche), ``zeile.html`` (die Trefferzeile byte-genau),
``detail.html`` (Detailseite unverändert) und ``bekanntmachung.pdf`` bzw. ``bekanntmachung.html`` (die eingebettete
Bekanntmachung unverändert). Quell-ID ist die Nummer der Trefferliste (``z_bdf_sq``). Volltext ist deren Text; die Art
kommt aus der eForms-Art im Suchergebnis („eforms 29, Vergabebekanntmachung …“), sonst aus der Rubrik.

robots.txt sperrt alles außer der Startseite und verweist für Text- und Data-Mining auf eine Erlaubnis des Betreibers:
nur Testphase (Freigabe des Nutzers für alle Plattformen), 5 s Abstand.
"""

from __future__ import annotations

import io
import re
import zipfile
from collections.abc import Iterable, Iterator
from datetime import date, datetime, timedelta, timezone

from ausschreibungen.crawler import begleit
from ausschreibungen.crawler import html_hilfen as h
from ausschreibungen.crawler import kommunal_weblication as wb
from ausschreibungen.crawler.akkordeon import klartext
from ausschreibungen.crawler.basis import Modus
from ausschreibungen.model.schema import Bekanntmachung

KENNUNG = "staatsanzeiger-eservices"
BASIS = "https://www.staatsanzeiger-eservices.de/besuJs/"
START = BASIS + "SearchStandardStart"
SUCHE = BASIS + "SearchBeksStandard"
ZIP_ZEIT = (2026, 1, 1, 0, 0, 0)
TUID = re.compile(rb'name=z_tuid\s+value="?(\d+)')
ZU_VIELE = re.compile(rb"zu viele Ergebnisse")
ZEILE = re.compile(rb"<tr\b.*?</tr\s*>", re.S | re.I)
ZELLE = re.compile(rb"<td\b.*?</td\s*>", re.S | re.I)
DETAIL = re.compile(rb'href="(BekShowDetailGate(Login)?\?[^"]*z_bdf_sq=(\d+)[^"]*)"')
NUMMER = re.compile(rb"<h1>\s*Bekanntmachung\s+([\d-]+)\s*</h1>")
# eingebettete Bekanntmachung: ``BekShowPdf`` (PDF) oder ``BekTextShowFromBlob`` (eForms-Ansicht als HTML, teils PDF)
RAHMEN = re.compile(rb'<iframe[^>]*\bsrc="([A-Za-z]+)"')
# „eforms 29, Vergabebekanntmachung – allgemeine Richtlinie …“ in der Spalte Suchergebnis
EFORMS_ART = (("vergabebekanntmachung", "vergabebekanntmachung"), ("vorinformation", "vorinformation"), ("auftragsbekanntmachung", "auftragsbekanntmachung"))
CPV = re.compile(r"\b(\d{8}-\d)\b")
ART = {"Vergebene Aufträge": "vergabebekanntmachung", "Vorankündigung": "vorinformation"}
RUBRIK_ART = {"Hochbau": "bauleistung", "Tiefbau": "bauleistung", "Landschaftsbau": "bauleistung", "Dienstleistungen": "dienstleistung",
              "Lieferleistungen": "lieferung", "Arch.- und Ing.-Leist.": "dienstleistung"}


def _zellen(tr: bytes) -> list[str]:
    return [klartext(td) for td in ZELLE.findall(tr)]


def treffer(roh: bytes) -> tuple[list[tuple[str, str, bytes]], int]:
    """(Nummer, Detail-Pfad, Zeile byte-genau) der öffentlichen Treffer und die Zahl der Treffer nur für Kunden."""
    oeffentlich, nur_kunden = [], 0
    for tr in ZEILE.findall(roh):
        m = DETAIL.search(tr)
        if not m:
            continue
        if m.group(2):
            nur_kunden += 1
            continue
        oeffentlich.append((m.group(3).decode(), m.group(1).decode().replace("&amp;", "&"), tr))
    return oeffentlich, nur_kunden


def buendel(plz: str, zeile: bytes, detail: bytes, text: bytes) -> bytes:
    """``text`` ist das eingebettete Dokument: PDF (``bekanntmachung.pdf``) oder eForms-Ansicht (``bekanntmachung.html``)."""
    puffer = io.BytesIO()
    name_text = "bekanntmachung.pdf" if begleit.ist_pdf(text) else "bekanntmachung.html"
    with zipfile.ZipFile(puffer, "w", zipfile.ZIP_DEFLATED) as archiv:
        for name, inhalt in (("suche.txt", plz.encode()), ("zeile.html", zeile), ("detail.html", detail), (name_text, text)):
            info = zipfile.ZipInfo(name, date_time=ZIP_ZEIT)
            info.compress_type = zipfile.ZIP_DEFLATED
            archiv.writestr(info, inhalt)
    return puffer.getvalue()


def entbuendeln(rohdaten: bytes) -> tuple[str, bytes, bytes, bytes]:
    """(Postleitzahl der Suche, Trefferzeile, Detailseite, eingebettetes Dokument)."""
    try:
        with zipfile.ZipFile(io.BytesIO(rohdaten)) as archiv:
            vorhanden = set(archiv.namelist())
            text = next((n for n in ("bekanntmachung.pdf", "bekanntmachung.html") if n in vorhanden), None)
            if not {"suche.txt", "zeile.html", "detail.html"} <= vorhanden or text is None:
                raise ValueError(f"{KENNUNG}: ZIP ohne suche.txt, zeile.html, detail.html und bekanntmachung.pdf/.html")
            return archiv.read("suche.txt").decode(), archiv.read("zeile.html"), archiv.read("detail.html"), archiv.read(text)
    except zipfile.BadZipFile as fehler:
        raise ValueError(f"{KENNUNG}: Rohdatei ist kein ZIP") from fehler


class StaatsanzeigerEservicesAdapter(h.ListenAdapter):
    kennung = KENNUNG
    datei_endung = "zip"
    liste_sortiert = False  # Trefferlisten nach Postleitzahl, nicht nach Veröffentlichung
    abschnitte_einzeln = True  # eine gescheiterte Suche hält die übrigen Postleitzahlbereiche nicht auf
    nur_fuer_kunden = 0  # je Lauf: übergangene Treffer mit Anmeldung

    def abschnitte(self) -> Iterable[str | None]:
        return [str(z) for z in range(10)]

    def _suchen(self, plz: str) -> bytes:
        start = self.abrufer.get(START)
        h.antwort_pruefen(start, "Suchmaske")
        tuid = TUID.search(start.content)
        if not tuid:
            raise RuntimeError(f"{KENNUNG}: Suchmaske ohne z_tuid (umgebaut?)")
        antwort = self.abrufer.post(SUCHE, data={"z_lkz": "D", "z_plz": plz, "z_orte": "", "z_rub": "Alle", "z_swe": "", "z_button": "Suchen",
                                                 "z_tuid": tuid.group(1).decode()})
        h.antwort_pruefen(antwort, f"Suche Postleitzahl {plz}")
        return antwort.content

    def seiten(self, abschnitt: str | None, modus: Modus, seit: date | None) -> Iterator[list[h.Eintrag]]:
        offen = [abschnitt or ""]
        while offen:
            plz = offen.pop(0)
            roh = self._suchen(plz)
            if ZU_VIELE.search(roh):
                if len(plz) >= 5:
                    raise RuntimeError(f"{KENNUNG}: zu viele Treffer auch für Postleitzahl {plz}")
                offen = [plz + str(z) for z in range(10)] + offen
                continue
            if b"Suchergebnis" not in roh:
                raise RuntimeError(f"{KENNUNG}: Antwort auf die Suche {plz} ohne Trefferliste (umgebaut?)")
            oeffentlich, kunden = treffer(roh)
            self.nur_fuer_kunden += kunden
            yield [h.Eintrag(schluessel=n, daten={"plz": plz, "pfad": pfad, "zeile": tr.decode("utf-8", "surrogateescape"),
                                                  "titel": (_zellen(tr) + ["", "", ""])[2]}) for n, pfad, tr in oeffentlich]

    def detail(self, eintrag: h.Eintrag) -> tuple[bytes, str, str]:
        d = eintrag.daten
        seite = self.abrufer.get(BASIS + d["pfad"])
        h.antwort_pruefen(seite, f"Detailseite {eintrag.quell_id}")
        if not NUMMER.search(seite.content):
            raise RuntimeError(f"{eintrag.quell_id}: Detailseite ohne Bekanntmachungsnummer (Sitzung abgelaufen?)")
        rahmen = RAHMEN.search(seite.content)
        if not rahmen:
            raise RuntimeError(f"{eintrag.quell_id}: Detailseite ohne eingebettete Bekanntmachung (iframe)")
        text = self.abrufer.get(BASIS + rahmen.group(1).decode())
        h.antwort_pruefen(text, f"Bekanntmachung {eintrag.quell_id}")
        if not (begleit.ist_pdf(text.content) or b"<html" in text.content[:2000].lower()):
            raise RuntimeError(f"Bekanntmachung {eintrag.quell_id}: weder PDF noch HTML ({text.headers.get('content-type')})")
        inhalt = buendel(d["plz"], d["zeile"].encode("utf-8", "surrogateescape"), seite.content, text.content)
        return inhalt, self.einzel_url(eintrag.quell_id), eintrag.quell_id

    @classmethod
    def einzel_url(cls, quell_id: str, version: int | None = None) -> str:
        return f"{BASIS}SearchStandardStart#{quell_id}"  # Detailseiten hängen an der Suchsitzung

    def einzel_laden(self, quell_id: str, version: int | None = None) -> tuple[bytes, str]:
        """Sucht die Postleitzahlbereiche ab (Prüfungen, Golden-Set). Die Detail-Links einer früheren Suche bleiben in der
        Sitzung gültig (Befund 17.11.2026), deshalb merkt sich der Adapter alle Treffer der Suchen bis zum gesuchten."""
        bekannt: dict[str, h.Eintrag] = self.__dict__.setdefault("_bekannt", {})
        offen: list[str] = self.__dict__.setdefault("_offen", [str(a) for a in self.abschnitte()])
        while quell_id not in bekannt and offen:
            for seite in self.seiten(offen.pop(0), "full", None):
                bekannt.update({e.schluessel: e for e in seite})
        if quell_id not in bekannt:
            raise LookupError(f"{quell_id}: in keiner Trefferliste (Submission vorbei oder nur für Kunden)")
        inhalt, url, _ = self.detail(bekannt[quell_id])
        return inhalt, url

    def gesamtzahl(self) -> tuple[int, str, int]:
        n = sum(len(s) for a in self.abschnitte() for s in self.seiten(a, "full", None))
        return n, f"öffentliche Treffer der Postleitzahlsuche ({self.nur_fuer_kunden} nur für Kunden übergangen)", 0

    @classmethod
    def parse(cls, rohdaten: bytes, abgerufen_am: datetime, quell_url: str, **kwargs) -> Bekanntmachung:
        return bekanntmachung_aus_datei(rohdaten, abgerufen_am, kwargs.get("veroeffentlicht_am"))


def _zeilen_nach(zeilen: list[str], kopf: re.Pattern, ende: re.Pattern, hoechstens: int = 4) -> list[str]:
    for i, z in enumerate(zeilen):
        if kopf.search(z):
            folge = []
            for w in zeilen[i + 1:]:
                if ende.search(w) or len(folge) >= hoechstens:
                    break
                folge.append(w)
            return folge
    return []


ANSCHRIFT_ZEILE = re.compile(r"^([^,]{3,120}?),\s*[^,\d]{3,60}\s\d+\s?[a-zA-Z]?(?:\s?-\s?\d+)?,\s*\d{5}\s+\S")
# VHB-Formular in der Textansicht (Befund 18.11.2026, 660403/660404): erst die Feldnamen, dann die Werte, je eine Zeile
VHB_AUFTRAGGEBER = re.compile(r"^a\)\s*Öffentlicher Auftraggeber\b", re.I)
VHB_FELDNAME = re.compile(r"^(?:Name|Straße|PLZ,?\s*Ort|Telefon|Fax|E-Mail|Internet)$", re.I)
ABSCHNITT = re.compile(
    r"^(?:[IVX]+\.\d|\d+\)|[a-z]\))|^(?:Straße|PLZ|Telefon|E-Mail|Art des Auftrag|Ort der Ausführung|Vergabenummer|Zusätzliche Angaben)"
    # Formular-Abschnitte ohne Klammer, wie sie die Extraktion nach Position liefert (27.11.2026): „4 Ort der Ausführung“,
    # „d Ort der Ausführung …“, „e beauftragtes Unternehmen“
    r"|^(?:\d{1,2}|[a-h])\s+(?:Ort der Ausführung|Art und|Art des|beauftragte|voraussichtliche|Datum|Vergabeverfahren|Auftragsgegenstand)",
    re.I)


TITEL_KOPF = re.compile(r"Bezeichnung des Auftrag(?:e)?s|Auftragsgegenstand|Gegenstand des Auftrags", re.I)
# Vordruck 1232EU: unter II.1.1 (gleiche Überschrift) stehen die Daten der Veröffentlichung, die Maßnahme erst unter II.1.2
KEIN_TITEL = re.compile(r"^(?:Absendung der EU-Bekanntmachung|Tag der Veröffentlichung im Beschafferprofil)", re.I)


def pdf_felder(text: str) -> dict[str, str | None]:
    zeilen = [z.strip() for z in text.splitlines() if z.strip()]
    werte: dict[str, str | None] = {}
    name = next((m.group(1) for z in zeilen if (m := re.match(r"^(?:Name|Bezeichnung)\s*:?\s+(\S.{2,})$", z))), None)
    if not name:
        folge = _zeilen_nach(zeilen, re.compile(r"Auftraggeber", re.I), ABSCHNITT, 1)
        name = folge[0] if folge else None
    if not name:
        # Befund 18.11.2026 (660497, Stadtbau Aschaffenburg): Kopf ohne Überschrift, „Name, Straße Nr., PLZ Ort,“ in einer Zeile
        name = next((m.group(1).strip() for z in zeilen if (m := ANSCHRIFT_ZEILE.match(z))), None)
    werte["auftraggeber"] = name
    titel: list[str] = []
    for i, zeile in enumerate(zeilen):
        if TITEL_KOPF.search(zeile):
            titel = _zeilen_nach(zeilen[i:], TITEL_KOPF, ABSCHNITT, 3)
            if titel and not KEIN_TITEL.match(titel[0]):
                break
    werte["titel"] = " ".join(titel) or None
    nummer = next((m.group(1).strip() for z in zeilen if (m := re.match(r"^Vergabe-?(?:nummer|nr\.?)\s*:?\s+(\S.*)$", z, re.I))), None)
    werte["vergabenummer"] = nummer
    plzort = next((m.group(1) for z in zeilen if (m := re.match(r"^PLZ,?\s*Ort\s*:?\s+(\d{5}\s+\S.*)$", z))), None)
    werte["plzort"] = plzort
    return werte


def _vhb_auftraggeber(roh_text: str) -> str | None:
    """Erster Wert nach „a) Öffentlicher Auftraggeber (Vergabestelle)“ und den Feldnamen Name, Straße, PLZ, Ort, …"""
    zeilen = [z for z in (h.norm(z) or "" for z in roh_text.splitlines()) if z]
    for i, z in enumerate(zeilen):
        if VHB_AUFTRAGGEBER.match(z):
            folge = zeilen[i + 1:]
            if folge and (eine_zeile := re.match(r"^Name\s*:\s*(\S.+)$", folge[0], re.I)):
                # Befund 15.12.2026 (661199, Datenpool Husemann Thüringen): Feldname und Wert in einer Zeile („Name:MMI-GmbH“)
                return eine_zeile.group(1).strip()
            while folge and VHB_FELDNAME.match(folge[0]):
                folge = folge[1:]
            if folge and len(folge) < len(zeilen) - i - 1 and not re.match(r"^[a-z]\)", folge[0]):
                return folge[0]
            return None
    return None


# Volltext-Stichprobe 10.12.2026: die eForms-Ansicht vor der Veröffentlichung im ABl. S trägt unaufgelöste Codes und
# Platzhalter (356 Einträge): „Rechtsform des Erwerbers: {code|name|buyer-legal-type.kommun-beh}“,
# „Veröffentlichungsnummer der Bekanntmachung: 00000000-1900“, „ABl. S ? Nummer der Ausgabe: 999/1900“. Diese Zeilen fallen weg.
PLATZHALTER = re.compile(r"[^:]{2,80}:\s*\{code\|[^}]*\}|Veröffentlichungsnummer der Bekanntmachung:\s*0{8}-1900"
                         r"|ABl\. S\W{0,3}Nummer der Ausgabe:\s*999/1900")


# Befund 15.12.2026 (staatsanzeiger-eservices 86684/86686, Regens Wagner Michelfeld): „1.1 Beschaffer – Offizielle Bezeichnung:
# Vergabekammer Nordbayern, Postfach 606, 91511 Ansbach“, unter „5.1.16 … Nachprüfung“ steht „Überprüfungsstelle: Regens-Wagner-Stiftung
# Michelfeld, als Rechtsträger …, 89407 Dillingen“ – die Namen sind vertauscht (wie doe 159424, ``eforms._beschaffer_statt_pruefstelle``;
# die erste Anschrift der Ansicht, Dillingen, ist schon die der Stiftung). Heißt der Beschaffer wie eine Prüfstelle und ist die genannte
# Überprüfungsstelle keine, gilt sie als Auftraggeber (ohne Rechtsträger-Zusatz und Anschrift). Die allgemeine Regel des Modells
# (``Bekanntmachung``: Behörde vor dem Doppelpunkt des Titels) griff nicht: der Titel ist nur „Zimmerarbeiten“
_UEBERPRUEFUNG = re.compile(r"^Überprüfungsstelle:\s*(?P<n>.+)$")
_ORG_ZUSATZ = re.compile(r",\s*(?:als\s+Rechtsträger\b|vertreten\s+durch\b|Postfach\b|[^,]*?(?:straße|str\.|weg|platz|allee|gasse|ring)\s*\d|\d{5}\s).*$", re.I)


def _beschaffer_statt_pruefstelle(auftraggeber: str | None, zeilen: list[str]) -> str | None:
    from ausschreibungen.model.schema import ist_pruefstelle

    if not auftraggeber or not ist_pruefstelle(auftraggeber):
        return auftraggeber
    stellen = {_ORG_ZUSATZ.sub("", m.group("n")).strip(" ,;") for z in zeilen if (m := _UEBERPRUEFUNG.match(z))}
    stellen = {s for s in stellen if len(s) >= 4 and not ist_pruefstelle(s)}
    return stellen.pop() if len(stellen) == 1 else auftraggeber


def eforms_felder(roh: bytes) -> tuple[str, dict[str, str | None]]:
    """Text und Felder der eForms-Ansicht (``BekTextShowFromBlob``): „Offizielle Bezeichnung: …“, „Titel: …“ usw."""
    import html as html_modul

    from ausschreibungen.crawler import akkordeon as ak

    # Befund 17.11.2026: die Ansicht ist ein <pre>-Block, ein Feld je Zeile, lange Werte umbrochen
    pre = re.search(rb"(?is)<pre\b[^>]*>(.*?)</pre>", roh)
    roh_text = html_modul.unescape(re.sub(r"<[^>]+>", "", (pre.group(1) if pre else roh).decode("utf-8", "replace")))
    zeilen: list[str] = []
    for z in (h.norm(z) or "" for z in roh_text.splitlines()):
        if not z or PLATZHALTER.fullmatch(z):
            continue
        neu = re.match(r"^(?:\[\d+\]|\d+(?:\.\d+)*\s|[^:]{2,70}:)", z)
        if zeilen and not neu:
            zeilen[-1] = f"{zeilen[-1]} {z}"  # Fortsetzung eines umbrochenen Werts
        else:
            zeilen.append(z)
    werte = ak.felder(zeilen, ("Offizielle Bezeichnung", "Titel", "Interne Kennung", "Verfahrensart", "Art des Auftrags", "Postleitzahl", "Stadt"))
    auftraggeber = werte.get("Offizielle Bezeichnung") or _vhb_auftraggeber(roh_text)
    auftraggeber = _beschaffer_statt_pruefstelle(auftraggeber, zeilen)
    return "\n".join(zeilen), {
        "auftraggeber": auftraggeber,
        "titel": werte.get("Titel"),
        "vergabenummer": werte.get("Interne Kennung"),
        "verfahren": werte.get("Verfahrensart"),
        "plzort": f"{werte['Postleitzahl']} {werte.get('Stadt') or ''}".strip() if re.fullmatch(r"\d{5}", werte.get("Postleitzahl") or "") else None,
    }


# 28.11.2026: Die Trefferliste und das PDF nennen kein Veröffentlichungsdatum; die eForms-Ansicht nennt „Datum der Übermittlung
# der Bekanntmachung: TT/MM/JJJJ HH:MM“ (Versanddatum, wie im übrigen Projekt bei eForms). Nur dieses Datum wird übernommen;
# aus der Bekanntmachungsnummer wird nichts abgeleitet (die laufende Nummer beginnt mit der Kalenderwoche, der Tag ist nicht belegt).
UEBERMITTLUNG = re.compile(r"Datum der Übermittlung der Bekanntmachung:\s*(\d{2})/(\d{2})/(\d{4})(?:\s+(\d{1,2}):(\d{2}))?")


# Frist und Unterlagen-Link aus dem Text (08.12.2026, Wunsch des Nutzers über die Datenbank-Sitzung: alle 325
# Auftragsbekanntmachungen hatten weder Frist noch Unterlagen-Adresse, der Unterlagen-Lauf nahm sie deshalb nie).
# National (PDF): „o) Ablauf der Angebotsfrist am 27.01.2027 um 14:00 Uhr“ (auch „13.00 Uhr“); eForms: „Frist für den
# Eingang der Angebote: 21/01/2027 14:00 +01:00“.
FRIST_NATIONAL = re.compile(r"Ablauf der Angebotsfrist\s+am\s+(\d{1,2})\.(\d{1,2})\.(\d{4})\s+um\s+(\d{1,2})[:.](\d{2})\s*Uhr")
FRIST_EFORMS = re.compile(r"Frist für den Eingang der (Angebote|Teilnahmeanträge):\s*(\d{2})/(\d{2})/(\d{4})\s+(\d{1,2}):(\d{2})(?:\s*([+-]\d{2}):(\d{2}))?")
UNTERLAGEN_LINK = re.compile(r"(?:https?://)?(?:www\.)?staatsanzeiger-eservices\.de/(nJs/NatBekVuFind\?z_paramI=\d+|aJs/EFormsBekVu(?:Url|Info2?)\?z_param=\d+)")


def _zeitpunkt(jahr: str, monat: str, tag: str, stunde: str, minute: str, versatz: tuple[str, str] | None = None) -> datetime | None:
    try:
        if versatz and versatz[0]:
            vorzeichen = -1 if versatz[0].startswith("-") else 1
            zone = timezone(vorzeichen * timedelta(hours=int(versatz[0].lstrip("+-")), minutes=int(versatz[1])))
            return datetime(int(jahr), int(monat), int(tag), int(stunde), int(minute), tzinfo=zone)
        return datetime(int(jahr), int(monat), int(tag), int(stunde), int(minute), tzinfo=h.BERLIN)
    except ValueError:
        return None


def fristen(text: str) -> tuple[datetime | None, datetime | None]:
    """(Angebotsfrist, Teilnahmefrist) aus dem Bekanntmachungstext."""
    angebot = teilnahme = None
    if m := FRIST_NATIONAL.search(text):
        angebot = _zeitpunkt(m.group(3), m.group(2), m.group(1), m.group(4), m.group(5))
    for m in FRIST_EFORMS.finditer(text):
        wert = _zeitpunkt(m.group(4), m.group(3), m.group(2), m.group(5), m.group(6), (m.group(7), m.group(8)))
        if m.group(1) == "Angebote":
            angebot = angebot or wert
        else:
            teilnahme = teilnahme or wert
    return angebot, teilnahme


def unterlagen_link(text: str) -> str | None:
    m = UNTERLAGEN_LINK.search(text)
    return f"https://www.staatsanzeiger-eservices.de/{m.group(1)}" if m else None


def datum_der_bekanntmachung(text: str) -> datetime | None:
    m = UEBERMITTLUNG.search(text)
    if not m:
        return None
    tag, monat, jahr = int(m.group(1)), int(m.group(2)), int(m.group(3))
    return datetime(jahr, monat, tag, int(m.group(4) or 0), int(m.group(5) or 0), tzinfo=h.BERLIN)


def bekanntmachung_aus_datei(rohdaten: bytes, abgerufen_am: datetime, veroeffentlicht_am: datetime | None = None, **_) -> Bekanntmachung:
    from ausschreibungen.importer.text import pdf_inhalt  # Text des eingebetteten PDFs (wie Volltext Schritt 2)

    plz, zeile, detail, dokument = entbuendeln(rohdaten)
    m = DETAIL.search(zeile)
    if not m:
        raise ValueError(f"{KENNUNG}: Trefferzeile ohne Detail-Link")
    quell_id = m.group(3).decode()
    _, rubrik, suchergebnis, ort, ablauf = (_zellen(zeile) + [""] * 5)[:5]
    nummer = NUMMER.search(detail)
    ist_pdf = begleit.ist_pdf(dokument)
    anzeige = None
    if ist_pdf:
        text, anzeige = pdf_inhalt(dokument)
        felder: dict[str, str | None] = {**pdf_felder(text), "verfahren": None}
    else:
        text, felder = eforms_felder(dokument)
    if not felder["auftraggeber"]:
        raise ValueError(f"{KENNUNG}: {quell_id}: kein Auftraggeber in der Bekanntmachung")
    art = next((a for k, a in EFORMS_ART if re.search(rf"eforms\s*\d+\s*,\s*{k}", suchergebnis, re.I)), None) or ART.get(rubrik, "auftragsbekanntmachung")
    cpv = list(dict.fromkeys(CPV.findall(suchergebnis)))
    titel = felder["titel"] or re.sub(r"\b\d{8}-\d\b,?\s*", "", suchergebnis).strip(" ,") or suchergebnis
    verfahren = felder.get("verfahren") or wb._verfahren(text[:3000])
    ordnung = h.vergabeordnung(text[:3000])
    ort_text = re.sub(r"^D-\s*", "", ort).strip() or None
    # „Ablauf“ der Trefferzeile ist nur ein Tag ohne Uhrzeit (teils mit Tippfehlern im Jahr) und zählt nicht; die Frist
    # kommt nur aus einer Angabe mit Uhrzeit im Text (08.12.2026)
    angebotsfrist, teilnahmefrist = fristen(text) if art == "auftragsbekanntmachung" else (None, None)
    return h.bekanntmachung(
        rohdaten,
        quelle=KENNUNG,
        quell_id=quell_id,
        quell_url=f"{BASIS}SearchStandardStart#{quell_id}",
        abgerufen_am=abgerufen_am,
        bekanntmachungsart=art,
        titel=titel,
        auftraggeber_name=felder["auftraggeber"],
        auftraggeber=h.Adresse(plz=felder["plzort"][:5], ort=felder["plzort"][5:].strip(), land="DE") if felder["plzort"] else None,
        referenznummer=felder["vergabenummer"] or (nummer.group(1).decode() if nummer else None),
        verfahrensart=verfahren,
        verfahrensart_eforms=h.verfahrensart_eforms(verfahren),
        vergabeordnung=ordnung,
        cpv_codes=cpv,
        ausfuehrungsorte=[ort_text] if ort_text else [],
        auftragsart=RUBRIK_ART.get(rubrik) or h.auftragsart(rubrik, cpv),
        eu=True if re.search(r"\bEU\b|europaweit|Abschnitt 2", text[:2000]) else None,
        veroeffentlicht_am=datum_der_bekanntmachung(text) or veroeffentlicht_am,
        angebotsfrist=angebotsfrist,
        teilnahmefrist=teilnahmefrist,
        vergabeunterlagen_url=unterlagen_link(text),
        volltext=text or None,
        volltext_quelle=("pdf" if ist_pdf else "seite") if text else None,
        volltext_html=anzeige,
        land="DE",
    )
