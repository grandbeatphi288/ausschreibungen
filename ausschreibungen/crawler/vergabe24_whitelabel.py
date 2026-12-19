"""Adapter vergabe24-Whitelabel (Staatsanzeiger für Baden-Württemberg / Vergabe24 GmbH; Kennung ``vergabe24-whitelabel``),
Welle 20 (22.11.2026).

Befund 21./22.11.2026 (Kommunal-Scan-Sitzung über Friedrichshafen und Lörrach, in der Hauptsession live nachgeprüft):
vergabe24 selbst braucht für die Suche ein Konto, die **Whitelabel-Seiten** für Vergabestellen sind ohne Konto und ohne
Cookies lesbar („Für die Übersicht der Vergaben, die Suche und die Anzeige der Bekanntmachung werden keine Cookies …
erhoben“):

* Stelle ``https://whitelabel.vergabe24.de/index.php?id=<n>``: Reiter mit Zählern „Öffentliche Aufträge (n) /
  Vergebene Aufträge (n) / Vorinformationen (n)“, darunter alle laufenden Ausschreibungen (Art der Leistung,
  Veröffentlicht, Fristablauf). Gültig sind nur Vielfache von 10, am 22.11. 325 der 328 Kennungen von 580 bis 3850
  (darunter und darüber bis 6000 nichts; ungültige Kennungen liefern 57 Byte oder einen PHP-Fehler ohne Reiter).
* Volle Listen: ``POST index.php?id=<n>&site=viewSearchResults&view=OA|VA|VI`` mit leerem ``search`` liefert alle Zeilen
  auf einer Seite (Probe 22.11.: 70 von 70 vergebenen bei id=680; ein Suchwort wie „a“ filtert auf 0). Die Zahl der
  Zeilen muss dem Zähler des Reiters entsprechen, sonst endet die Stelle mit Fehler.
* Detail ``index.php?id=<n>&view=<OA|VA|VI>&site=viewDetails&tid=<tid>``: ``tid`` ist die globale vergabe24-Kennung,
  die Stellenkennung ist gleichgültig, der Reiter ``view`` aber nicht (mit ``view=OA`` zeigt eine vergebene Bekanntmachung
  eine andere Vorlage). Quell-ID deshalb ``<view>-<tid>`` (z. B. ``VA-7842868``). Gruppen-Stellen zeigen auch Einträge
  anderer Stellen (id 3700): dieselbe Quell-ID wird nur einmal geladen.

Die Detailseiten tragen den Bekanntmachungstext in sechs Vorlagen: eForms (Zeilen „Beschriftung: Wert“ oder je Feld eine
Zeile), VOB/A-Formular „a) … x)“, UVgO-Formular „1. … 14.“, zwei Kurzformen vergebener Aufträge und eForms-Vorinformation.
E-Mail-Adressen sind per Cloudflare verschlüsselt (``data-cfemail``, XOR mit dem ersten Byte, vom Browser per Skript
entschlüsselt); der Parser entschlüsselt sie ebenso.

Jeder Lauf liest alle Stellen (rund 350 Startseiten, dazu die Listen vergebener Aufträge und Vorinformationen), Details
nur für unbekannte Quell-IDs. Ein Host: streng nacheinander, 5 s Abstand (Durchlauf der Kommunal-Scan-Sitzung ohne Fehler
oder Sperre). Neue Stellen: 20 Kennungen über der höchsten bekannten werden mitgeprüft.

robots.txt ``Disallow: /``; die AGB des Staatsanzeiger-Verbunds verbieten das Einstellen der Bekanntmachungstexte in
Dritten zugängliche Datenbanken (Befund 7.11.2026): nur Testphase mit Freigabe des Nutzers (22.11.2026 „Ja, bitte“).
"""

from __future__ import annotations

import re
from collections.abc import Callable, Iterable, Iterator
from datetime import date, datetime
from pathlib import PurePath
from urllib.parse import parse_qs, urlsplit

from ausschreibungen.crawler import html_hilfen as h
from ausschreibungen.crawler.basis import Modus
from ausschreibungen.model.schema import Bekanntmachung, ist_pruefstelle

KENNUNG = "vergabe24-whitelabel"
BASIS = "https://whitelabel.vergabe24.de/index.php"
ERSTE, LETZTE_BEKANNT, SCHRITT, FENSTER = 580, 3850, 10, 20  # Befund 22.11.2026
EINZEL_STELLE = 680  # Detailabruf ohne Liste (Golden-Set): die Stelle ist gleichgültig, Hauptsache gültig
REITER = {"OA": "Öffentliche Aufträge", "VA": "Vergebene Aufträge", "VI": "Vorinformationen"}
ARTEN = {"OA": "auftragsbekanntmachung", "VA": "vergabebekanntmachung", "VI": "vorinformation"}
ZAEHLER = re.compile(r"(Öffentliche Aufträge|Vergebene Aufträge|Vorinformationen)\s*\((\d+)\)")
ZEILE = re.compile(r"view=(OA|VA|VI)&site=viewDetails(?:&query=[^&']*)?&tid=(\d+)")
QUELL_ID = re.compile(r"^(OA|VA|VI)-(\d+)$")
STELLE_IM_KOPF = re.compile(rb"index\.php\?id=(\d+)&(?:amp;)?site=viewSearchResults")
TITEL_REF = re.compile(r"^(.*?)\s*\(\s+(\S(?:.*\S)?)\s+\)$")  # „Titel ( Vergabenummer )“, Leerzeichen in der Klammer
ABSCHNITT = re.compile(r"^(?:[a-z]{1,2}\)|\d{1,2}\.)\s")
NUTS = re.compile(r"\b(DE[1-9A-G][0-9A-Z]{0,3})\b")
RICHTLINIE = re.compile(r"Richtlinie\s+(20\d\d/\d+/EU)")
UNTERLAGEN = re.compile(rb'https://www\.vergabe24\.de/vergabeunterlagen/[^"\s<]+')


# ---------------------------------------------------------------- Listen


def zaehler(rohdaten: bytes) -> dict[str, int]:
    """Zähler der drei Reiter ({"OA": 3, "VA": 70, "VI": 2}); leer, wenn die Seite keine gültige Stelle ist."""
    text = rohdaten.decode("utf-8", errors="replace")
    namen = {v: k for k, v in REITER.items()}
    return {namen[name]: int(n) for name, n in ZAEHLER.findall(text)}


def liste(rohdaten: bytes, stelle: str) -> list[h.Eintrag]:
    """Zeilen einer Trefferliste (Startseite oder Reiter); Quell-ID ``<view>-<tid>``."""
    doc = h.dokument(rohdaten)
    eintraege = []
    for tr in doc.xpath("//div[@id='wrapperResult']//tr[@onclick]"):
        m = ZEILE.search(tr.get("onclick") or "")
        if not m:
            continue
        zellen = {c: h.text(h.erstes(tr, f"./td[@class='td-{c}']")) for c in ("art-der-leistung", "veroeffentlicht", "fristablauf")}
        eintraege.append(h.Eintrag(schluessel=f"{m.group(1)}-{m.group(2)}", veroeffentlicht_am=h.zeitpunkt_de(zellen["veroeffentlicht"]),
                                   daten={"stelle": stelle, "titel": zellen["art-der-leistung"], "frist_liste": zellen["fristablauf"]}))
    return eintraege


# ---------------------------------------------------------------- Detail


_cf_email = h.cf_email
_emails_entschluesseln = h.emails_entschluesseln


def _ist_beschriftung(zeile: str) -> bool:
    """Beschriftung statt Wert: „…:“ am Ende, Abschnittskopf „a) …“/„1. …“ oder selbst „Beschriftung: Wert“ (eine
    Folgezeile „Angebotsfrist: 25.11.2026“ ist nicht der Wert von „… Angebots- und Bindefrist:“; Uhrzeiten wie
    „10:00“ zählen nicht)."""
    return zeile.endswith(":") or bool(ABSCHNITT.match(zeile)) or bool(re.match(r"^[^:]{2,70}:\s", zeile))


def _nach(z: list[str], label: str, ab: int = 0, bis: int | None = None, form: str = "beide",
          gilt: Callable[[str], bool] = bool) -> tuple[int, str] | None:
    """(Zeilennummer des Werts, Wert) zur Beschriftung ``label``: „label: Wert“ (auch mitten in der Zeile, eForms
    „Beschaffer  Offizielle Bezeichnung: …“), „label:“ mit dem Wert in der Folgezeile (VOB/A „b) Vergabeverfahren:“)
    oder die Zeile ``label`` allein mit dem Wert darunter (eForms-Ansicht mit einem Feld je Zeile; ``form="zeile"``
    nur diese, ``form="doppelpunkt"`` nur die beiden ersten). Erster Treffer, für den ``gilt(Wert)`` zutrifft."""
    muster = re.compile(r"(?:^|[\s)])" + re.escape(label) + r"\s*:\s*(.*)$")
    ende = len(z) if bis is None else min(bis, len(z))
    for i in range(ab, ende):
        zeile = z[i]
        if form != "doppelpunkt" and zeile == label:
            j = i + 1
            while j < len(z) and z[j] == label:  # „Verfahrensart / Verfahrensart / Offenes Verfahren“
                j += 1
            if j < len(z) and not _ist_beschriftung(z[j]) and gilt(z[j]):
                return j, z[j]
            continue
        if form == "zeile":
            continue
        m = muster.search(zeile)
        if not m:
            continue
        wert = m.group(1).strip()
        if wert and gilt(wert):
            return i, wert
        if not wert and i + 1 < len(z) and not _ist_beschriftung(z[i + 1]) and gilt(z[i + 1]):
            return i + 1, z[i + 1]
    return None


def _wert(z: list[str], *labels: str, **kw) -> str | None:
    for label in labels:
        t = _nach(z, label, **kw)
        if t:
            return t[1]
    return None


def _folgezeilen(z: list[str], i: int, wert: str) -> str:
    """Wert mit Fortsetzungszeilen bis zur nächsten Beschriftung (VOB/A „Umfang der Leistung“ mit Mengenliste)."""
    teile = [wert]
    for zeile in z[i + 1:i + 40]:
        if ":" in zeile or ABSCHNITT.match(zeile):
            break
        teile.append(zeile)
    return "\n".join(teile)


def _angabe(wert: str) -> bool:
    """echte Angabe, kein Platzhalter („-“, „- Keine -“)."""
    return bool(re.search(r"[0-9A-Za-zÄÖÜäöü@]", wert)) and not re.fullmatch(r"-\s*keine\s*-", wert, re.I)


def _datum_mit_uhrzeit(wert: str | None) -> datetime | None:
    return h.zeitpunkt_de(wert) if wert and h.DATUM.search(wert) else None


_NACHPRUEFUNG_KOPF = re.compile(r"(?i)nachprüf|rechtsbehelf|schlichtung|überprüfung")
_BIETER_KOPF = re.compile(r"(?i)bieter|gewinner|auftragnehmer|wirtschaftsteilnehmer|unterauftrag|zuschlagsempf")


def _ist_nachpruefung(z: list[str], treffer: tuple[int, str]) -> bool:
    """Bezeichnung einer Prüfstelle bzw. unter einer Nachprüfungsüberschrift (bis zu drei Zeilen davor)."""
    i, name = treffer
    return ist_pruefstelle(name) or any(_NACHPRUEFUNG_KOPF.search(x) for x in z[max(0, i - 3):i])


def _auftraggeber(z: list[str]) -> tuple[str | None, h.Adresse | None, list[str]]:
    """Name, Anschrift und Block des Auftraggebers: eForms „Offizielle Bezeichnung“ (erste Organisation, meist der
    Beschaffer) mit „Postanschrift“ und „Postleitzahl / Ort“ (oder je Feld eine Zeile), sonst „Name und Anschrift“ mit
    Straße und „PLZ Ort“ in den Folgezeilen."""
    treffer = _nach(z, "Offizielle Bezeichnung") or _nach(z, "Name und Anschrift")
    # Befund 14.12.2026 (dab-kommunal 100841 u. a., 6 Zeilen „Vergabekammer Rheinland …“): die erste „Offizielle Bezeichnung“ war die
    # der „Stelle für Rechtsbehelfs-/Nachprüfungsverfahren“. Eine Prüfstelle bzw. eine Bezeichnung unter einer Nachprüfungs- oder
    # Schlichtungsüberschrift gilt nur, wenn keine andere Organisation genannt ist
    if treffer and _ist_nachpruefung(z, treffer):
        ab = treffer[0] + 1
        while (t := _nach(z, "Offizielle Bezeichnung", ab=ab)) is not None:
            # nie der Bieter bzw. Gewinner (dab-kommunal 100841: „Beschaffer / Offizielle Bezeichnung:“ leer, danach Vergabekammer und
            # „Bieter / Offizielle Bezeichnung: Htec …“) – dann bleibt es bei der ersten Bezeichnung
            if _BIETER_KOPF.search(" ".join(z[max(0, t[0] - 3):t[0]])):
                break
            if not _ist_nachpruefung(z, t):
                treffer = t
                break
            ab = t[0] + 1
    if not treffer:
        return None, None, []
    i, name = treffer
    block = []
    for zeile in z[i + 1:i + 18]:
        if "Offizielle Bezeichnung" in zeile or zeile.startswith(("Kontaktstelle Bearbeiter", "Federführendes Mitglied")) or ABSCHNITT.match(zeile):
            break
        block.append(zeile)
    strasse = _wert(block, "Postanschrift")
    plz_ort = re.match(r"^(\d{5}),?\s+(.+)$", _wert(block, "Postleitzahl / Ort") or "")
    if plz_ort:
        return name, h.Adresse(strasse=strasse, plz=plz_ort.group(1), ort=plz_ort.group(2), land="DE"), block
    plz = _wert(block, "Postleitzahl", form="zeile")
    if plz and re.fullmatch(r"\d{5}", plz):
        return name, h.Adresse(strasse=strasse, plz=plz, ort=_wert(block, "Ort", form="zeile"), land="DE"), block
    anschrift = []
    for zeile in block:
        if ":" in zeile:
            break
        anschrift.append(zeile)
    return name, h.adresse_aus_zeilen(anschrift), block


KEV_KOPF = "Bezeichnung und Anschrift des Auftraggebers (Vergabestelle)"
_VERGIBT = re.compile(r"^(?:Die|Der|Das)\s+((?:Große Kreisstadt|Stadt|Gemeinde|Markt|Landkreis|Verbandsgemeinde|Samtgemeinde|Gemeindeverwaltungsverband|"
                      r"Zweckverband)\s+\S.*?)\s+(?:schreibt|vergibt)\b.*:$")


def _bis(z: list[str], ab: int, *enden: str) -> list[str]:
    """Zeilen ab ``ab`` bis zur ersten, die in ``enden`` steht."""
    return z[ab:next((i for i in range(ab, len(z)) if z[i] in enden), len(z))]


def _anschrift_felder(block: list[str]) -> tuple[str | None, str | None, str | None]:
    """(Straße mit Nummer, PLZ, Ort) aus je einer Zeile Beschriftung und Wert; Platzhalter „.“ und „-“ zählen nicht."""
    w = {k: _wert(block, k, form="zeile", gilt=_angabe) for k in ("Straße", "Nummer", "Postleitzahl", "Ort")}
    return " ".join(x for x in (w["Straße"], w["Nummer"]) if x) or None, w["Postleitzahl"], w["Ort"]


def kev_felder(z: list[str]) -> dict:
    """KEV-Formular des Staatsanzeigers (Kommunales Vergabehandbuch, nationale Bauaufträge; Befund 19.12.2026: OA-7856601 u. a.,
    Stadt Ilshofen): je Feld eine Zeile Beschriftung und eine Zeile Wert, ohne Kopf „Titel ( Nummer )“. Leer, wenn es ein anderes ist.
    Einen Titel nennt das Formular nicht; es gilt die Beschreibung unter „Art und Umfang der Leistung“."""
    if KEV_KOPF not in z[:4]:
        return {}
    ag = _bis(z, z.index(KEV_KOPF) + 1, "Vergabeverfahren")
    strasse, plz, ort = _anschrift_felder(ag)
    art = _wert(z, "Art des Auftrags", form="zeile")
    felder: dict = {
        "auftraggeber_name": _wert(ag, "Bezeichnung", form="zeile"),
        "auftraggeber": h.Adresse(strasse=strasse, plz=plz if re.fullmatch(r"\d{5}", plz or "") else None, ort=ort, land="DE"),
        "kontakt": h.kontakt(telefon=_wert(ag, "Telefonnummer", gilt=_angabe), email=_wert(ag, "E-Mail", gilt=_angabe)),
        "ausfuehrungsbeginn": h.datum_de(_wert(z, "Beginn der Bauleistungen", gilt=lambda w: bool(h.DATUM.search(w)))),
        "ausfuehrungsende": h.datum_de(_wert(z, "Ende der Bauleistungen", gilt=lambda w: bool(h.DATUM.search(w)))),
        "aufteilung_in_lose": h.ja_nein(_wert(z, "Aufteilung in Lose", form="zeile")),
    }
    if (verfahren := _wert(z, "Gewähltes Vergabeverfahren", form="zeile")):
        felder |= {"verfahrensart": verfahren, "verfahrensart_eforms": h.verfahrensart_eforms(verfahren)}
    if art:
        felder["auftragsart"] = h.auftragsart(art)
    if "bau" in (art or "").lower():
        felder |= {"vergabeordnung": "VOB/A", "eu": False}
    if "Ort der Ausführung" in z:
        o_strasse, o_plz, o_ort = _anschrift_felder(_bis(z, z.index("Ort der Ausführung"), "Leistung"))
        if (o := ", ".join(x for x in (o_strasse, " ".join(y for y in (o_plz, o_ort) if y)) if x)):
            felder["ausfuehrungsorte"] = [o]
    if (t := next((i for i, x in enumerate(z) if x.startswith("Elektronische Adresse, unter der die Vergabeunterlagen")), None)) is not None:
        url = _wert(z[t:t + 4], "URL", form="zeile")
        if url and url.startswith("http"):
            felder["vergabeunterlagen_url"] = url
    if "Art und Umfang der Leistung" in z:
        teile = _bis(z, z.index("Art und Umfang der Leistung") + 1, "Planungsleistungen", "Lose", "Ausführungsfrist")
        teile = teile[1:] if teile[:1] == ["Beschreibung"] else teile
        if teile:
            felder |= {"langbeschreibung": "\n".join(teile), "titel": ", ".join(teile) if len(", ".join(teile)) <= 250 else teile[0]}
    return {k: v for k, v in felder.items() if v is not None}


def anzeigen_felder(z: list[str]) -> dict:
    """Anzeige als Fließtext ohne Kopf und Felder (Befund 19.12.2026: OA-7854276, -7854279, -7854635, -7854997): Auftraggeber aus
    „Die Stadt … schreibt … aus:“ bzw. der Zeile unter „Auftraggeber:“, Titel aus der Zeile danach bzw. unter „Bauvorhaben:“ (mit
    Fortsetzung nach Komma oder Bindestrich). Fristen bleiben im Volltext: OA-7854276 nennt als Eröffnung den „09.12.2024“."""
    felder: dict = {}
    ab = None
    for i, zeile in enumerate(z):
        if (m := _VERGIBT.match(zeile)):
            felder["auftraggeber_name"], ab = m.group(1), i + 1
            break
        if zeile == "Bauvorhaben:" and ab is None:
            ab = i + 1
    if "auftraggeber_name" not in felder and "Auftraggeber:" in z[:-1]:
        felder["auftraggeber_name"] = z[z.index("Auftraggeber:") + 1]
    if ab is not None and ab < len(z):
        titel = z[ab]
        while titel.endswith((",", "-", "–")) and ab + 1 < len(z) and not z[ab + 1].endswith(":"):
            ab += 1
            titel += " " + z[ab]
        felder["titel"] = titel
    return felder if {"auftraggeber_name", "titel"} <= felder.keys() else {}


def _ordnung(z: list[str], text: str, verfahren: str | None, art_auftrag: str | None) -> tuple[str | None, bool | None]:
    """(Vergabeordnung, EU-weit) aus Rechtsgrundlage und Formularvorlage. Richtlinie 2014/24/EU: Bauleistungen nach
    VOB/A-EU, sonst VgV; 2014/25/EU SektVO; 2014/23/EU KonzVgV."""
    celex = _wert(z, "Rechtsgrundlage des Verfahrens (ELI – CELEX)")
    richtlinie = RICHTLINIE.search(text[:8000])
    ordnung = h.vergabeordnung(celex) or h.vergabeordnung(verfahren)
    if richtlinie:
        if not ordnung or ordnung in ("VOB/A", "VOL/A", "UVgO"):
            nr = richtlinie.group(1)
            bau = ordnung == "VOB/A" or "bau" in (art_auftrag or "").lower()
            ordnung = "SektVO" if nr == "2014/25/EU" else "KonzVgV" if nr == "2014/23/EU" else ("VOB/A-EU" if bau else "VgV")
        return ordnung, True
    if any(x.startswith("a) Name, Anschrift des Auftraggebers") for x in z) or "(§ 21 VOB/A)" in text:
        return ordnung or "VOB/A", False
    if any(x.startswith("1. Zur Angebotsabgabe auffordernde Stelle") for x in z):
        return ordnung or "UVgO", False
    if z and (z[0].startswith(("a) Öffentlicher Auftraggeber", "Auftraggeber")) or any(x.startswith("a) Öffentlicher Auftraggeber") for x in z[:3])):
        return ordnung, False  # Kurzform vergebener Aufträge nach nationalem Recht (§ 20 VOB/A, § 30 UVgO)
    return ordnung, None


def bekanntmachung_aus_html(rohdaten: bytes, abgerufen_am: datetime, quell_id: str,
                            veroeffentlicht_am: datetime | None = None) -> Bekanntmachung:
    m = QUELL_ID.match(quell_id or "")
    if not m:
        raise ValueError(f"{KENNUNG}: Quell-ID {quell_id!r} ist nicht <OA|VA|VI>-<tid>")
    view, tid = m.groups()
    doc = h.dokument(rohdaten)
    el = h.erstes(doc, "//div[@id='detailText']")
    if el is None:
        raise ValueError(f"{KENNUNG}: {quell_id} ohne Bekanntmachungstext")
    _emails_entschluesseln(el)
    stelle = STELLE_IM_KOPF.search(rohdaten)
    z = h.zeilen(el)
    text = "\n".join(z)

    # Kopf „Titel ( Vergabenummer )“ als erstes Element; die eForms-Ansicht je Feld eine Zeile beginnt mit „Metadaten“
    erstes = el[0] if len(el) else None
    kopf = h.text(erstes) if erstes is not None and erstes.tag == "p" else None
    titel, referenz = (kopf, None)
    if kopf and (t := TITEL_REF.match(kopf)):
        titel, referenz = t.group(1), t.group(2)
    if not titel:
        titel = _wert(z, "Titel")
    referenz = referenz or _wert(z, "Interne Kennung")
    if z and z[0] == kopf:
        z = z[1:]  # Kopfzeile nicht als Feld lesen

    f = formularfelder(z, text)
    if not titel or not f["auftraggeber_name"]:  # Formulare ohne Kopf, sonst Parse-Fehler (19.12.2026)
        zusatz = kev_felder(z) or anzeigen_felder(z)
        titel = titel or zusatz.pop("titel", None)
        f |= {k: v for k, v in zusatz.items() if k != "titel"}
        if re.search(r"(?i)ohne Anwendung der VOB", text):
            f["vergabeordnung"] = None
    # Vergabeunterlagen: Adresse im Text, sonst der Kiosk-Link über dem Text
    unterlagen_url = f.pop("vergabeunterlagen_url")
    if not unterlagen_url and (unterlagen := UNTERLAGEN.search(rohdaten)):
        unterlagen_url = unterlagen.group(0).decode()
    frist = f.pop("angebotsfrist")
    voll = h.volltext(el)
    return h.bekanntmachung(
        rohdaten,
        quelle=KENNUNG,
        quell_id=quell_id,
        quell_url=f"{BASIS}?id={stelle.group(1).decode() if stelle else EINZEL_STELLE}&view={view}&site=viewDetails&tid={tid}",
        abgerufen_am=abgerufen_am,
        # Änderungsbekanntmachungen (eForms „Hauptgrund für die Änderung“, id 3700) nennen die berichtigte Bekanntmachung
        # nicht: sie bleiben Auftragsbekanntmachungen wie bei evergabe.de (der Lauf erkennt Änderungen am Inhalts-Hash)
        bekanntmachungsart=ARTEN[view],
        titel=titel or None,
        referenznummer=referenz,
        vergabeunterlagen_url=unterlagen_url,
        angebotsfrist=frist if view == "OA" else None,
        veroeffentlicht_am=veroeffentlicht_am,
        volltext=voll,
        volltext_quelle="seite" if voll else None,
        **f,
    )


def formularfelder(z: list[str], text: str) -> dict:
    """Felder der Bekanntmachungsvorlagen (eForms, VOB/A „a) … x)“, UVgO „1. … 14.“, Ex-post-Kurzformen), gemeinsam
    für vergabe24-Whitelabel und den DAB-Kommunalbaustein (dieselben Vorlagen, Befund 22.11.2026). ``z`` sind die
    Textzeilen ohne Kopf; Ergebnis mit den Namen der Felder von ``Bekanntmachung`` (``angebotsfrist`` setzt der
    Aufrufer nur bei laufenden Ausschreibungen)."""
    ag, adresse, block = _auftraggeber(z)
    verfahren = _wert(z, "Verfahrensart") or _wert(z, "Vergabeverfahren", "Art der Vergabe", "Gewähltes Vergabeverfahren", form="doppelpunkt")
    art_auftrag = _wert(z, "Art des Auftrags")
    ordnung, eu = _ordnung(z, text, verfahren, art_auftrag)
    cpv = h.cpv_codes(*(z[i] + " " + (z[i + 1] if i + 1 < len(z) else "") for i in range(len(z)) if "CPV" in z[i]))
    nuts_wert = _wert(block, "NUTS-3-Code") or _wert(z, "NUTS-3-Code")
    nuts = NUTS.findall(nuts_wert or "")[:1]

    frist = None
    for label in ("Frist für den Eingang der Angebote", "Frist für den Eingang der Teilnahmeanträge",
                  "Ablauf der Frist für die Einreichung der Angebote", "Angebotsfrist", "Teilnahmefrist"):
        frist = _datum_mit_uhrzeit(_wert(z, label, gilt=lambda w: bool(h.DATUM.search(w))))
        if frist:
            break
    binde = h.datum_de(_wert(z, "Bindefrist", gilt=lambda w: bool(h.DATUM.search(w))))
    beginn = h.datum_de(_wert(z, "Datum des Beginns", "Beginn", gilt=lambda w: bool(h.DATUM.search(w))))
    ende = h.datum_de(_wert(z, "Enddatum der Laufzeit", "Ende", "Fertigstellung", gilt=lambda w: bool(h.DATUM.search(w))))
    if beginn and ende and ende < beginn:
        beginn = ende = None

    # Leistung: VOB/A und UVgO „Art der Leistung“ + „Umfang der Leistung“/„Menge und Umfang“, eForms „Beschreibung“ nach
    # dem Titel, Kurzformen „Auftragsgegenstand“ bzw. „Art und Umfang der Leistung“
    teile = []
    for label in ("Art der Leistung", "Umfang der Leistung", "Menge und Umfang"):
        if (t := _nach(z, label, form="doppelpunkt")):
            teile.append(_folgezeilen(z, *t))
    leistung = "\n".join(teile)
    if not leistung:
        titel_zeile = _nach(z, "Titel")
        t = _nach(z, "Beschreibung", ab=titel_zeile[0] + 1) if titel_zeile else None
        t = t or _nach(z, "Auftragsgegenstand", form="doppelpunkt") or _nach(z, "Art und Umfang der Leistung", form="doppelpunkt")
        leistung = _folgezeilen(z, *t) if t else ""

    ort = None
    for label in ("Ort der Ausführung", "Name und Anschrift (Ort der Lieferung)"):
        if (t := _nach(z, label, form="doppelpunkt")):
            ort = _folgezeilen(z, *t).replace("\n", ", ")  # „In den Kistenwiesen 4“ / „74564 Crailsheim“
            break
    if not ort:
        erfuellung = next((i for i, x in enumerate(z) if x.startswith("Erfüllungsort")), None)
        if erfuellung is not None:
            ort = _wert(z, "Postleitzahl / Ort", ab=erfuellung, bis=erfuellung + 6)
    lose = _wert(z, "Vergabe nach Losen", "Vergabe in Losen", form="doppelpunkt")
    neben = next((x for x in z if x.startswith(("Nebenangebote sind", "Nebenangebote Nebenangebote sind"))), None)
    nebenangebote = None
    if neben:
        nebenangebote = False if re.search(r"nicht zugelassen|:\s*Nein", neben) else True if re.search(r"zugelassen|zulässig:\s*Ja", neben) else None
    # Vergabeunterlagen: Adresse im Text („… direkten Zugang gebührenfrei unter …“ mit der Adresse in der Folgezeile,
    # eForms „Internetadresse der Auftragsunterlagen“)
    unterlagen_url = next((z[i + 1] for i in range(len(z) - 1) if "Auftragsunterlagen" in z[i] and "Zugang" in z[i]
                           and z[i + 1].startswith("http")), None) or _wert(z, "Internetadresse der Auftragsunterlagen", form="zeile")
    return {
        "auftraggeber_name": ag,
        "auftraggeber": adresse,
        "kontakt": h.kontakt(telefon=_wert(block, "Telefonnummer", "Telefon", gilt=_angabe),
                             email=_wert(block, "E-Mail", "E-Mailadresse", "E-Mail-Adresse", gilt=_angabe)),
        "eu": eu,
        "verfahrensart": verfahren,
        "verfahrensart_eforms": h.verfahrensart_eforms(verfahren),
        "vergabeordnung": ordnung,
        "ausfuehrungsorte": [ort] if ort else [],
        "nuts_codes": nuts,
        "cpv_codes": cpv,
        "langbeschreibung": leistung or None,
        "aufteilung_in_lose": h.ja_nein(lose) if lose else None,
        "nebenangebote": nebenangebote,
        "ausfuehrungsbeginn": beginn,
        "ausfuehrungsende": ende,
        "vergabeunterlagen_url": unterlagen_url,
        "angebotsfrist": frist,
        "bindefrist": binde,
        "auftragsart": h.auftragsart(art_auftrag or ("VOB" if (ordnung or "").startswith("VOB") else None), cpv),
    }


def bekanntmachung_aus_datei(rohdaten: bytes, abgerufen_am: datetime, veroeffentlicht_am: datetime | None = None,
                             dateiname: str | None = None, **_) -> Bekanntmachung:
    """Import: Quell-ID aus dem Dateinamen (``VA-7842868.html``), die Seite selbst nennt die ``tid`` nicht."""
    return bekanntmachung_aus_html(rohdaten, abgerufen_am, PurePath(dateiname or "").stem, veroeffentlicht_am)


def quell_id_aus_url(url: str) -> str:
    q = parse_qs(urlsplit(url).query)
    return f"{q.get('view', [''])[0]}-{q.get('tid', [''])[0]}"


# ---------------------------------------------------------------- Adapter


class Vergabe24WhitelabelAdapter(h.ListenAdapter):
    """Stellen (Kennungen 580, 590 … 3850 und 20 darüber) → Startseite mit Zählern und laufenden Ausschreibungen, Reiter
    „Vergebene Aufträge“ und „Vorinformationen“ per POST → Details nur für neue Quell-IDs."""

    kennung = KENNUNG
    liste_sortiert = False  # je Stelle eine Seite je Reiter, nach Frist sortiert: jede Stelle wird gelesen
    abschnitte_einzeln = True  # eine gescheiterte Stelle hält die übrigen nicht auf
    stellen: tuple[int, ...] | None = None  # Tests: Ausschnitt der Kennungen

    def __init__(self, konfiguration, abrufer) -> None:
        super().__init__(konfiguration, abrufer)
        self.gueltige_stellen: list[int] = []
        self.neue_stellen: list[int] = []  # gültig, aber über LETZTE_BEKANNT
        self.zeilen = 0

    def abschnitte(self) -> Iterable[str | None]:
        kennungen = self.stellen if self.stellen is not None else range(ERSTE, LETZTE_BEKANNT + SCHRITT * (FENSTER + 1), SCHRITT)
        return [str(k) for k in kennungen]

    def _reiter(self, stelle: str, view: str) -> bytes:
        antwort = self.abrufer.post(f"{BASIS}?id={stelle}&site=viewSearchResults&view={view}", data={"search": ""},
                                    headers={"Referer": f"{BASIS}?id={stelle}"})
        h.antwort_pruefen(antwort, f"Stelle {stelle} Reiter {view}")
        return antwort.content

    def seiten(self, abschnitt: str | None, modus: Modus, seit: date | None) -> Iterator[list[h.Eintrag]]:
        antwort = self.abrufer.get(f"{BASIS}?id={abschnitt}")
        h.antwort_pruefen(antwort, f"Stelle {abschnitt}")
        z = zaehler(antwort.content)
        if b"wrapperNavigation" not in antwort.content or not z:
            return  # keine gültige Stelle unter dieser Kennung (57 Byte oder PHP-Fehler)
        self.gueltige_stellen.append(int(abschnitt))
        if int(abschnitt) > LETZTE_BEKANNT:
            self.neue_stellen.append(int(abschnitt))
        for view in ("OA", "VA", "VI"):
            n = z.get(view, 0)
            if not n:
                continue
            eintraege = liste(antwort.content, abschnitt) if view == "OA" else []
            if len(eintraege) != n:
                eintraege = liste(self._reiter(abschnitt, view), abschnitt)
            if len(eintraege) != n:
                raise RuntimeError(f"Stelle {abschnitt} {REITER[view]}: {len(eintraege)} Zeilen, Zähler {n} (umgebaut?)")
            self.zeilen += n
            yield eintraege

    def detail(self, eintrag: h.Eintrag) -> tuple[bytes, str, str]:
        view, tid = QUELL_ID.match(eintrag.quell_id).groups()
        url = f"{BASIS}?id={eintrag.daten.get('stelle') or EINZEL_STELLE}&view={view}&site=viewDetails&tid={tid}"
        antwort = self.abrufer.get(url)
        h.antwort_pruefen(antwort, f"Detail {eintrag.quell_id}")
        if b'id="detailText"' not in antwort.content:
            raise RuntimeError(f"{eintrag.quell_id}: kein Bekanntmachungstext (Antwort von {antwort.url})")
        return antwort.content, url, eintrag.quell_id

    @classmethod
    def einzel_url(cls, quell_id: str, version: int | None = None) -> str:
        view, tid = QUELL_ID.match(quell_id).groups()
        return f"{BASIS}?id={EINZEL_STELLE}&view={view}&site=viewDetails&tid={tid}"

    def gesamtzahl(self) -> tuple[int, str, int]:
        schluessel = {e.schluessel for a in self.abschnitte() for s in self.seiten(a, "full", None) for e in s}
        return len(schluessel), (f"Einträge (laufend, vergeben, Vorinformation) bei {len(self.gueltige_stellen)} Whitelabel-Stellen, "
                                 f"{self.zeilen} Listenzeilen; neue Stellen über {LETZTE_BEKANNT}: {self.neue_stellen or 'keine'}"), 0

    @classmethod
    def parse(cls, rohdaten: bytes, abgerufen_am: datetime, quell_url: str, **kwargs) -> Bekanntmachung:
        return bekanntmachung_aus_html(rohdaten, abgerufen_am, quell_id_aus_url(quell_url), kwargs.get("veroeffentlicht_am"))
