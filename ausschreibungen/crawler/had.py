"""HAD – Hessische Ausschreibungsdatenbank (Kennung ``had``): Beschafferprofile „Vergebene Aufträge“ (Welle 9,
14.11.2026) und seit 26.11.2026 die Onlinesuche ohne Anmeldung.

Onlinesuche (26.11.2026, Hinweis des Nutzers; der Befund vom 14.11. „aktuelle Ausschreibungen nur nach Anmeldung“ war
falsch): ``POST /onlinesuche_einfach.html`` mit ``TYPE=003``, Kategorie ``L_CAT``, ``CNT``, ``startrow``, ``CMD=SE``
liefert ohne Konto die aktuellen Bekanntmachungen und die vergebenen Aufträge, neueste zuerst, je Abfrage höchstens 500.
Abschnitte sind deshalb einzelne Kategorien (``KATEGORIEN``): laufend Lieferung, Dienstleistung, Bau und zwei
Sonderverfahren (zusammen etwa 740 bei 685 laufenden insgesamt), vergeben Lieferung, Dienstleistung, Bau, Liefer- oder
Dienstleistung und Wettbewerbe (509, 703, 1.951, 818, 8 am 26.11.2026; je die neuesten 500, der Nachtlauf hält Schritt).
Die Trefferzeile nennt Verfahren, Auftragsart, Gegenstand, Veröffentlichung und Ablauf, Vergabestelle mit Ort und den Ort
der Leistung; die Detailseite (``TYPE=004``, nationale HVTG-Vorlage oder eForms-Ansicht) liefert Vergabenummer und
Volltext. Rohdatei ist ein ZIP (``zeile.html``, ``detail.html``, ``kategorie.txt``); Quell-ID ist wie bei den
Beschafferprofilen die HAD-Referenz ``<CLI>-<REC>``, ein Eintrag aus beiden Wegen wird nur einmal geladen.

Beschafferprofile, Befund 14.11.2026: „Vergebene Aufträge“ (Ex-post-Information hessischer Vergabestellen nach § 30
UVgO, § 20 VOB/A, HVTG) liefert ``POST /beschafferprofile-vergebeneauftraege.html`` mit ``TYPE=013`` und leeren Filtern:
„insgesamt 2006 Bekanntmachungen … (maximal 500 werden gelistet)“, neueste zuerst, Blättern über ``startrow``. Jede
Zeile trägt ein Formular ``TYPE=014, CLI_ID, REC_ID``; dessen POST liefert die Detailseite (HAD-Referenz, Vergabenummer,
Auftraggeber mit Anschrift und Kontakt, Rechtsgrundlage, Verfahren, Gegenstand, Zeitraum, beauftragtes Unternehmen,
Tag der Veröffentlichung). Die Einträge stehen rund drei Monate; jede Nacht werden die neuesten gelesen, ältere als die
500 neuesten sind über die Suche nicht erreichbar. „Beabsichtigte Ausschreibungen“ lieferte am 14.11.2026 keine Treffer.

Die Seiten mischen Kodierungen: feste Beschriftungen ISO-8859-1 bzw. Windows-1252, Datenbankinhalte UTF-8. Dekodiert
wird UTF-8, Bytes ohne gültige UTF-8-Folge als Windows-1252 („–“ = 0x96 in den eForms-Verfahrensnamen), nicht belegte
Bytes als ISO-8859-1. Quell-ID ist die HAD-Referenz ``<CLI>-<REC>``.
AGB der ABSt Hessen untersagen Robots (Befund 7.11.2026): nur Testphase.
"""

from __future__ import annotations

import codecs
import io
import re
import zipfile
from collections.abc import Iterator
from copy import deepcopy
from datetime import date, datetime

import lxml.html

from ausschreibungen.crawler import html_hilfen as h
from ausschreibungen.crawler.basis import Modus
from ausschreibungen.model.schema import Bekanntmachung

KENNUNG = "had"
BASIS_URL = "https://www.had.de"
LISTE = f"{BASIS_URL}/beschafferprofile-vergebeneauftraege.html"
SEITE = 20
MAX_ZEILEN = 500  # die Suche listet höchstens 500
QUELL_ID = re.compile(r"^(\d+)-(\d+)$")


ONLINE = f"{BASIS_URL}/onlinesuche_einfach.html"
ONLINE_SEITE = 100
# Kategorien der Onlinesuche → Auftragsart (None: gemischt); laufend bzw. vergeben (Auswahl ``L_CAT``, 26.11.2026)
LAUFEND = {"SQL9": "lieferung", "SQLB": "dienstleistung", "SQLA": "bauleistung", "SQL7": None, "SQLP": None}
VERGEBEN = {"SQLE": "lieferung", "SQLF": "dienstleistung", "SQLG": "bauleistung", "SQLH": None, "SQLJ": None}
KATEGORIEN = {**LAUFEND, **VERGEBEN}
ZIP_ZEIT = (2026, 1, 1, 0, 0, 0)


def _latin1_ersatz(fehler: UnicodeDecodeError):
    """Bytes, die kein UTF-8 sind (feste Beschriftungen der Seite), als Windows-1252 lesen, nicht belegte als ISO-8859-1."""
    teil = fehler.object[fehler.start:fehler.end]
    return "".join(bytes([b]).decode("cp1252", "strict") if b not in (0x81, 0x8D, 0x8F, 0x90, 0x9D) else chr(b) for b in teil), fehler.end


codecs.register_error("had_latin1", _latin1_ersatz)


def dokument(rohdaten: bytes):
    text = re.sub(r"^<\?xml[^>]*\?>", "", rohdaten.decode("utf-8", "had_latin1").lstrip("﻿").lstrip())
    return lxml.html.fromstring(text)


def listen_daten(startrow: int) -> dict[str, str]:
    return {"TYPE": "013", "lang": "de", "CNT": str(SEITE), "L_CAT": "SQLO", "startrow": str(startrow), "A_NAME": "", "PLZ_VON_A": "",
            "PLZ_BIS_A": "", "V_LOC": "", "SEARCH": "", "CPV": "", "DDAYS": "", "CMD": "SE"}


def detail_daten(quell_id: str) -> dict[str, str]:
    cli, rec = QUELL_ID.match(quell_id).groups()
    return {"TYPE": "014", "CLI_ID": cli, "REC_ID": rec, "L_CAT": "SQLO", "CNT": str(SEITE), "DDAYS": "", "lang": "de"}


def trefferliste(rohdaten: bytes) -> list[h.Eintrag]:
    doc = dokument(rohdaten)
    eintraege = []
    for form in doc.xpath("//form[input[@name='TYPE'][@value='014']]"):
        cli, rec = form.xpath("./input[@name='CLI_ID']/@value"), form.xpath("./input[@name='REC_ID']/@value")
        zeile = form.xpath("ancestor::tr[1]")
        if not cli or not rec or not zeile:
            continue
        zellen = zeile[0].xpath("./td")
        titel = h.text(zellen[1]) if len(zellen) > 1 else None
        datum = h.zeitpunkt_de(h.text(zellen[2])) if len(zellen) > 2 else None
        eintraege.append(h.Eintrag(schluessel=f"{cli[0]}-{rec[0]}", veroeffentlicht_am=datum, daten={"titel": titel}))
    return eintraege


def gesamt_aus_liste(rohdaten: bytes) -> int | None:
    m = re.search(r"insgesamt\s+(\d+)\s+Bekanntmachungen", h.text(dokument(rohdaten)) or "")
    return int(m.group(1)) if m else None


# --- Onlinesuche (26.11.2026) -------------------------------------------------------------------


def online_daten(kategorie: str, startrow: int) -> dict[str, str]:
    return {"TYPE": "003", "lang": "de", "L_CAT": kategorie, "SEARCH": "", "DDAYS": "", "CNT": str(ONLINE_SEITE),
            "startrow": str(startrow), "CMD": "SE"}


def online_detail_daten(quell_id: str, kategorie: str) -> dict[str, str]:
    cli, rec = QUELL_ID.match(quell_id).groups()
    return {"TYPE": "004", "CLI_ID": cli, "REC_ID": rec, "L_CAT": kategorie, "CNT": str(ONLINE_SEITE), "lang": "de"}


def _zeilen_der_suche(doc) -> list[tuple[str, object]]:
    """(HAD-Referenz, Trefferzeile) je Zeile mit Formular ``TYPE=004``: das erste Formular ist die Bekanntmachung, weitere
    in derselben Zelle sind die ersetzten („Ersatz für:“, 26.11.2026)."""
    aus = []
    for zeile in doc.xpath("//tr[contains(@class,'searchlist')][.//form[input[@name='TYPE'][@value='004']]]"):
        form = zeile.xpath(".//form[input[@name='TYPE'][@value='004']]")[0]
        cli, rec = form.xpath("./input[@name='CLI_ID']/@value"), form.xpath("./input[@name='REC_ID']/@value")
        if cli and rec:
            aus.append((f"{cli[0]}-{rec[0]}", zeile))
    return aus


def online_treffer(rohdaten: bytes, kategorie: str) -> list[h.Eintrag]:
    eintraege = []
    for quell_id, zeile in _zeilen_der_suche(dokument(rohdaten)):
        felder = zeilenfelder(zeile)
        eintraege.append(h.Eintrag(schluessel=quell_id, veroeffentlicht_am=felder["veroeffentlicht"],
                                   daten={"titel": felder["titel"], "kategorie": kategorie,
                                          "zeile": lxml.html.tostring(zeile, encoding="unicode")}))
    return eintraege


AUFTRAGSART_ZEILE = re.compile(r"^(?:Bauleistung|Lieferleistung|Lieferung|Dienstleistung|Liefer-/\s*Dienstleistung)(?:en)?$", re.I)


def zeilenfelder(zeile) -> dict:
    """Felder einer Trefferzeile: Verfahren (``div.small``), Auftragsart und Gegenstand (Text nach der Linie, ohne den
    aufklappbaren Langtext), Veröffentlichung und Ablauf, Vergabestelle mit PLZ und Ort, Ort der Leistung."""
    zellen = zeile.xpath("./td")
    leistung = deepcopy(zellen[1]) if len(zellen) > 1 else None
    verfahren = h.text(h.erstes(leistung, ".//div[contains(@class,'small')]")) if leistung is not None else None
    langtext = h.zeilen(h.erstes(leistung, ".//*[@id='contractdetails']")) if leistung is not None else []
    if leistung is not None:
        for weg in leistung.xpath(".//div[contains(@class,'small')] | .//a[contains(@class,'contractdetails')]"):
            weg.drop_tree()

    def _teile(zeilen: list[str]) -> list[str]:  # Teile ohne Buchstaben fallen weg (Hessen Mobil: „ , <br>Pflanzarbeiten …,“)
        return [z for z in zeilen if z and re.search(r"[^\W\d_]", z)]

    teile = _teile(h.zeilen(leistung) if leistung is not None else [])
    art_zeile = teile.pop(0) if teile and AUFTRAGSART_ZEILE.match(teile[0]) else None
    titel = teile[0] if teile else None
    if titel and re.search(r"(?:\.\.\.|…)$", titel) and (voll := _teile(langtext)):
        # sichtbar nur ein gekürzter Anriss („… Einfassu ...“): die erste Zeile des aufklappbaren Langtexts
        titel = voll[1] if AUFTRAGSART_ZEILE.match(voll[0]) and len(voll) > 1 else voll[0]
    gekuerzt = bool(titel and re.search(r"(?:\.\.\.|…)$", titel))
    titel = re.sub(r"\s*(?:\.\.\.|…)$", "", titel).strip(" ,;") if titel else None
    daten = h.zeilen(zellen[2]) if len(zellen) > 2 else []
    stelle = [z for z in (h.zeilen(zellen[3]) if len(zellen) > 3 else []) if z]
    plz_ort = re.match(r"^(\d{5})\s+(.+)$", stelle[-1]) if stelle else None
    ort = " ".join(z for z in (h.zeilen(zellen[4]) if len(zellen) > 4 else []) if z)
    if doppelt := re.fullmatch(r"(.{4,}?)\s+\1", ort):  # „Planckstraße 1 Darmstadt Planckstraße 1 Darmstadt“
        ort = doppelt.group(1)
    return {
        "verfahren": verfahren, "art_zeile": art_zeile, "titel": titel or None, "gekuerzt": gekuerzt,
        "veroeffentlicht": h.zeitpunkt_de(daten[0]) if daten else None,
        "ablauf": h.zeitpunkt_de(daten[1]) if len(daten) > 1 else None,
        "stelle": " ".join(stelle[:-1] if plz_ort else stelle) or None,
        "plz": plz_ort.group(1) if plz_ort else None, "ort": plz_ort.group(2) if plz_ort else None,
        "leistungsort": ort or None,
    }


def buendel(zeile: str, detail: bytes, kategorie: str) -> bytes:
    puffer = io.BytesIO()
    with zipfile.ZipFile(puffer, "w", zipfile.ZIP_DEFLATED) as archiv:
        for name, inhalt in (("zeile.html", zeile.encode("utf-8")), ("detail.html", detail), ("kategorie.txt", kategorie.encode("ascii"))):
            info = zipfile.ZipInfo(name, date_time=ZIP_ZEIT)
            info.compress_type = zipfile.ZIP_DEFLATED
            archiv.writestr(info, inhalt)
    return puffer.getvalue()


class HadAdapter(h.ListenAdapter):
    kennung = KENNUNG
    abschnitte_einzeln = True  # eine gescheiterte Kategorie hält die übrigen nicht auf

    def __init__(self, *args, **kwargs) -> None:
        super().__init__(*args, **kwargs)
        self._online: set[str] = set()  # Quell-IDs dieses Laufs aus der Onlinesuche (Rohdatei ZIP)

    def abschnitte(self) -> list[str | None]:
        return [None] + [f"online:{k}" for k in KATEGORIEN]

    def _liste(self, startrow: int) -> bytes:
        antwort = self.abrufer.post(LISTE, data=listen_daten(startrow), headers={"Referer": LISTE})
        h.antwort_pruefen(antwort, f"Liste ab {startrow}")
        return antwort.content

    def _online_liste(self, kategorie: str, startrow: int) -> bytes:
        antwort = self.abrufer.post(ONLINE, data=online_daten(kategorie, startrow), headers={"Referer": ONLINE})
        h.antwort_pruefen(antwort, f"Onlinesuche {kategorie} ab {startrow}")
        # leere Kategorie (Nachtlauf 04.12.2026, SQLP): „Es wurde keine passende Bekanntmachung gefunden.“; ein einziger Treffer
        # (Nachtlauf 16.12.2026, SQLP, live geprüft 17.12.): „Es wurde genau eine Bekanntmachung gefunden“ – keine Umgestaltung
        if not re.search(rb"Bekanntmachungen gefunden|(?:keine (?:passende )?|genau eine )Bekanntmachung(?:en)? gefunden", antwort.content, re.I):
            raise RuntimeError(f"Onlinesuche {kategorie} ab {startrow}: keine Trefferliste in der Antwort (Seite umgebaut?)")
        return antwort.content

    def seiten(self, abschnitt: str | None, modus: Modus, seit: date | None) -> Iterator[list[h.Eintrag]]:
        if abschnitt is None:
            for startrow in range(1, MAX_ZEILEN + 1, SEITE):
                eintraege = trefferliste(self._liste(startrow))
                yield eintraege
                if len(eintraege) < SEITE:
                    return
            return
        kategorie = abschnitt.removeprefix("online:")
        for startrow in range(1, MAX_ZEILEN + 1, ONLINE_SEITE):
            eintraege = online_treffer(self._online_liste(kategorie, startrow), kategorie)
            yield eintraege
            if len(eintraege) < ONLINE_SEITE:
                return

    def dateiname(self, quell_id: str) -> str:
        return super().dateiname(quell_id).rsplit(".", 1)[0] + (".zip" if quell_id in self._online else ".html")

    def _detail(self, quell_id: str) -> bytes:
        antwort = self.abrufer.post(LISTE, data=detail_daten(quell_id), headers={"Referer": LISTE})
        h.antwort_pruefen(antwort, f"Detail {quell_id}")
        if b"HAD-Referenz-Nr." not in antwort.content:
            raise RuntimeError(f"Detail {quell_id}: keine Bekanntmachung in der Antwort")
        return antwort.content

    def _online_detail(self, quell_id: str, kategorie: str) -> bytes:
        antwort = self.abrufer.post(ONLINE, data=online_detail_daten(quell_id, kategorie), headers={"Referer": ONLINE})
        h.antwort_pruefen(antwort, f"Detail {quell_id}")
        if b"HAD-Referenz-Nr." not in antwort.content:
            raise RuntimeError(f"Detail {quell_id}: keine Bekanntmachung in der Antwort")
        return antwort.content

    def detail(self, eintrag: h.Eintrag) -> tuple[bytes, str, str]:
        kategorie = eintrag.daten.get("kategorie")
        if kategorie:
            self._online.add(eintrag.quell_id)
            inhalt = buendel(eintrag.daten["zeile"], self._online_detail(eintrag.quell_id, kategorie), kategorie)
            return inhalt, f"{ONLINE}#{eintrag.quell_id}", eintrag.quell_id
        return self._detail(eintrag.quell_id), self.einzel_url(eintrag.quell_id), eintrag.quell_id

    def einzel_url(self, quell_id: str, version: int | None = None) -> str:
        # Die Detailseite gibt es nur per POST; die Adresse nennt die Liste und die HAD-Referenz
        return f"{LISTE}#{quell_id}"

    def einzel_laden(self, quell_id: str, version: int | None = None) -> tuple[bytes, str]:
        """Für die Golden-Prüfung: zuerst die Beschafferprofile, sonst die Kategorien der Onlinesuche. Die Detailabfrage
        der Profile (``TYPE=014``) liefert auch laufende Bekanntmachungen, aber in einer Vorlage, die nur zusammen mit
        der Trefferzeile lesbar ist (26.11.2026): der Profilweg gilt nur, wenn die Seite sich als Profil lesen lässt."""
        try:
            inhalt = self._detail(quell_id)
            bekanntmachung_aus_html(inhalt, h.jetzt_utc())
            return inhalt, self.einzel_url(quell_id)
        except (RuntimeError, ValueError):  # pydantic.ValidationError ist ein ValueError
            pass
        for kategorie in KATEGORIEN:
            for seite in self.seiten(f"online:{kategorie}", "full", None):
                for e in seite:
                    if e.schluessel == quell_id:
                        inhalt, url, _ = self.detail(e)
                        return inhalt, url
        raise LookupError(f"{quell_id}: weder in den Beschafferprofilen noch in der Onlinesuche")

    def gesamtzahl(self) -> tuple[int, str, int]:
        zahl = gesamt_aus_liste(self._liste(1))
        if zahl is None:
            raise RuntimeError("Trefferzahl nicht gefunden")
        return zahl, "vergebene Aufträge in den Beschafferprofilen laut Suche („insgesamt n Bekanntmachungen“)", 0

    @staticmethod
    def parse(rohdaten: bytes, abgerufen_am: datetime, quell_url: str, **kwargs) -> Bekanntmachung:
        return bekanntmachung_aus_datei(rohdaten, abgerufen_am, kwargs.get("veroeffentlicht_am"))


def _abschnitte(doc) -> dict[str, list[str]]:
    """Beschriftung (fett, ohne Doppelpunkt) → Zeilen der Zelle nach der Beschriftung."""
    werte: dict[str, list[str]] = {}
    for b in doc.xpath("//div[@id='innerframe']//table//td//b"):
        name = h.norm((b.text_content() or "").rstrip().rstrip(":").strip(" :"))
        zelle = b.getparent()
        if not name or zelle is None:
            continue
        zeilen = h.zeilen(zelle)
        kopf = h.norm(b.text_content()) or ""
        # Zeilen der Zelle ohne die Beschriftung selbst
        if zeilen and zeilen[0].startswith(kopf.split(":")[0]):
            rest = zeilen[0][len(kopf):].strip() if zeilen[0].startswith(kopf) else ""
            zeilen = ([rest] if rest else []) + zeilen[1:]
        werte.setdefault(name, zeilen)
    return werte


def _wert(werte: dict[str, list[str]], muster: str) -> list[str]:
    for name, zeilen in werte.items():
        if re.search(muster, name, re.I):
            return zeilen
    return []


def _auftraggeber_felder(werte: dict[str, list[str]]) -> dict[str, str]:
    """Zeilen „Beschriftung:Wert“ im Abschnitt Auftraggeber, Schlüssel = Beschriftung ohne Zeichen, gekürzt (``offiziellebe``,
    ``stadtort``, ``telefon`` …); Fortsetzungszeilen ohne Doppelpunkt gehören zum vorigen Wert."""
    auftraggeber: dict[str, str] = {}
    letzter = None
    for z in _wert(werte, r"^Auftraggeber"):
        k, doppelpunkt, v = z.partition(":")
        if not doppelpunkt:
            # Fortsetzungszeile („Hessen Mobil / Straßen- und Verkehrsmanagement / Fulda“)
            if letzter:
                auftraggeber[letzter] = f"{auftraggeber[letzter]} {z}".strip()
            continue
        letzter = re.sub(r"\W", "", k.lower())[:12]
        auftraggeber.setdefault(letzter, v.strip())
    return auftraggeber


def bekanntmachung_aus_html(rohdaten: bytes, abgerufen_am: datetime, veroeffentlicht_am: datetime | None = None) -> Bekanntmachung:
    doc = dokument(rohdaten)
    werte = _abschnitte(doc)
    referenz = " ".join(_wert(werte, r"^HAD-Referenz"))
    m = re.search(r"(\d+)\s*/\s*(\d+)", referenz)
    if not m:
        raise ValueError(f"{KENNUNG}: keine HAD-Referenz-Nr.")
    quell_id = f"{m.group(1)}-{m.group(2)}"
    art_text = (h.text(h.erstes(doc, "//div[@id='innerframe']//h3")) or "").lower()
    art = "vergabebekanntmachung" if "vergeben" in art_text else "vorinformation" if "beabsichtigt" in art_text else "vergabebekanntmachung"
    auftraggeber = _auftraggeber_felder(werte)
    ort = re.match(r"^(\d{5})\s+(.+)$", auftraggeber.get("stadtort", ""))
    strasse = next((v for k, v in auftraggeber.items() if k.startswith("stra")), None)
    rechtsgrundlage = next((n for n in werte if re.search(r"Vergebener Auftrag nach", n)), "")
    verfahren = " ".join(_wert(werte, r"Vergabeverfahren$")) or None
    ordnung = h.vergabeordnung(rechtsgrundlage, verfahren)
    tag = h.zeitpunkt_de(" ".join(_wert(werte, r"^Tag der Ver")))
    return h.bekanntmachung(
        rohdaten,
        quelle=KENNUNG,
        quell_id=quell_id,
        quell_url=f"{LISTE}#{quell_id}",
        abgerufen_am=abgerufen_am,
        bekanntmachungsart=art,
        titel=" ".join(_wert(werte, r"^Auftragsgegenstand")) or None,
        auftraggeber_name=auftraggeber.get("offiziellebe"),
        auftraggeber=h.Adresse(strasse=strasse or None, plz=ort.group(1), ort=ort.group(2), land="DE") if ort else None,
        kontakt=h.kontakt(telefon=auftraggeber.get("telefon"), email=auftraggeber.get("email"), url=auftraggeber.get("digitaleadre")),
        referenznummer=" ".join(_wert(werte, r"^Vergabenummer")) or None,
        verfahrensart=verfahren,
        verfahrensart_eforms=h.verfahrensart_eforms(verfahren),
        vergabeordnung=ordnung,
        auftragsart=h.auftragsart(art_text if ("bau" in art_text or "liefer" in art_text) and "dienst" not in art_text else ("bauleistung" if ordnung in ("VOB/A", "VOB/A-EU") else None)),
        veroeffentlicht_am=tag or veroeffentlicht_am,
        volltext=h.volltext(h.erstes(doc, "//div[@id='innerframe']"), entfernen=(".//tr[@id='dontprint']", ".//form")),
        volltext_quelle="seite",
        land="DE",
    )


VERGEBEN_TEXT = re.compile(r"Vergabebekanntmachung|Vergebener Auftrag|Zuschlagsbekanntmachung|vergebene Auftr", re.I)


EFORMS_TITEL = re.compile(r"\bVerfahren\s+Titel:\s*(.+?)\s+Beschreibung:", re.S)


def _voller_titel(titel: str | None, volltext: str | None) -> str | None:
    """Mehrzeiliger Titel: die Trefferzeile nennt nur die erste Zeile („… Abbruch Haus des Handwerks und“), die
    eForms-Ansicht der Detailseite den ganzen (10 von 1.024, 1.12.2026). Ein anderer Titel dort gilt nicht."""
    m = EFORMS_TITEL.search(volltext or "")
    voll = h.norm(m.group(1)) if m else None
    return voll if titel and voll and voll.startswith(h.norm(titel)) else titel


def bekanntmachung_aus_online(rohdaten: bytes, abgerufen_am: datetime, veroeffentlicht_am: datetime | None = None) -> Bekanntmachung:
    """Eintrag der Onlinesuche (ZIP): Kernfelder aus der Trefferzeile, Vergabenummer und Volltext aus der Detailseite."""
    try:
        with zipfile.ZipFile(io.BytesIO(rohdaten)) as archiv:
            zeile_html = archiv.read("zeile.html").decode("utf-8")
            detail = archiv.read("detail.html")
            kategorie = archiv.read("kategorie.txt").decode("ascii")
    except (zipfile.BadZipFile, KeyError) as fehler:
        raise ValueError(f"{KENNUNG}: Rohdatei der Onlinesuche unvollständig") from fehler
    tabelle = lxml.html.fromstring(f"<table>{zeile_html}</table>")
    zeile = h.erstes(tabelle, "./tr | ./tbody/tr")
    referenzen = _zeilen_der_suche(tabelle.getroottree()) or []
    if zeile is None or not referenzen:
        raise ValueError(f"{KENNUNG}: Trefferzeile ohne HAD-Referenz")
    quell_id = referenzen[0][0]
    f = zeilenfelder(zeile)
    doc = dokument(detail)
    werte = _abschnitte(doc)
    titel = f["titel"]
    if f["gekuerzt"] and (voll := " ".join(_wert(werte, r"^(?:Auftragsgegenstand|Bezeichnung des Auftrags)$"))):
        # die Zeile zeigt nur einen Anriss (nationale Vorlage „Vergebener Auftrag“ ohne Langtext); unverändert wie beim
        # Profil-Parser, damit ein Eintrag aus beiden Wegen denselben Titel trägt
        titel = voll
    if not titel and (bezug := h.norm(" ".join(_wert(werte, r"^Korrekturbekanntmachung zu HAD-Referenz")))):
        # Befund 15.12.2026 (2414/1295, Nachtlauf 14.12.): Korrektur ohne Gegenstand in Trefferzeile und Detailseite, nur mit
        # Verweis auf die Erstmeldung; Titel ist dieser Verweis, wie ihn die Seite nennt (kein Titel → ValidationError)
        titel = f"Korrekturbekanntmachung zu HAD-Referenz-Nr. {bezug}"
    verfahren_text = f["verfahren"] or ""
    # nationale vergebene Aufträge: Vorlage der Beschafferprofile („Vergebener Auftrag nach : §20 (3) VOB/A“,
    # „gewähltes Vergabeverfahren“); „Vergebener Auftrag“ in der Zeile ist kein Verfahren
    rechtsgrundlage = next((n for n in werte if re.search(r"Vergebener Auftrag nach", n)), "")
    gewaehlt = " ".join(_wert(werte, r"gewähltes Vergabeverfahren$")) or None
    # die Zeile kürzt lange Namen („…, Zentrale Vergabe“); die Detailseite der nationalen Vorlage nennt sie ganz
    name = _auftraggeber_felder(werte).get("offiziellebe") or f["stelle"]
    if kategorie in VERGEBEN or VERGEBEN_TEXT.search(verfahren_text):
        art = "vergabebekanntmachung"
    elif re.search(r"Vorinformation|Vorabinformation", verfahren_text, re.I):
        art = "vorinformation"
    else:
        art = "auftragsbekanntmachung"
    verfahren = re.sub(r"\s*\((?:Bau|Liefer|Dienst)[^)]*\)\s*$", "", verfahren_text).strip() or None
    if gewaehlt and (not verfahren or re.fullmatch(r"Vergebener Auftrag", verfahren)):
        verfahren = gewaehlt
    ordnung = h.vergabeordnung(verfahren_text, f["art_zeile"]) or h.vergabeordnung(rechtsgrundlage, gewaehlt)
    eu = True if re.search(r"Richtlinie|\bEU\b|VgV|SektVO|VSVgV", verfahren_text) else None
    volltext = h.volltext(h.erstes(doc, "//div[@id='innerframe']"), entfernen=(".//tr[@id='dontprint']", ".//form", ".//*[@id='dontprint']"))
    return h.bekanntmachung(
        rohdaten,
        quelle=KENNUNG,
        quell_id=quell_id,
        quell_url=f"{ONLINE}#{quell_id}",
        abgerufen_am=abgerufen_am,
        bekanntmachungsart=art,
        titel=_voller_titel(titel, volltext),
        auftraggeber_name=name,
        auftraggeber=h.Adresse(plz=f["plz"], ort=f["ort"], land="DE") if f["plz"] else None,
        referenznummer=" ".join(_wert(werte, r"^Vergabenummer")) or None,
        verfahrensart=verfahren,
        verfahrensart_eforms=h.verfahrensart_eforms(verfahren),
        vergabeordnung=ordnung,
        auftragsart=KATEGORIEN.get(kategorie) or h.auftragsart(f["art_zeile"] or verfahren_text),
        eu=eu,
        ausfuehrungsorte=[f["leistungsort"]] if f["leistungsort"] else [],
        angebotsfrist=f["ablauf"] if art == "auftragsbekanntmachung" else None,
        veroeffentlicht_am=f["veroeffentlicht"] or veroeffentlicht_am,
        volltext=volltext,
        volltext_quelle="seite",
        land="DE",
    )


def bekanntmachung_aus_datei(rohdaten: bytes, abgerufen_am: datetime, veroeffentlicht_am: datetime | None = None, **_) -> Bekanntmachung:
    if rohdaten[:4] == b"PK\x03\x04":  # 26.11.2026: Onlinesuche
        return bekanntmachung_aus_online(rohdaten, abgerufen_am, veroeffentlicht_am)
    return bekanntmachung_aus_html(rohdaten, abgerufen_am, veroeffentlicht_am)
