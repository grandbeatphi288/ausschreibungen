"""Adapter Vergabeplattform Baden-Württemberg (vergabe.landbw.de, Kennung ``vergabe-landbw``),
AI-NetServer-Familie, Phase 8.

Zugang (Befund 9.11.2026, ohne Browser): Die NetServer-Oberfläche rendert serverseitig.
Listen je Kategorie über ``/NetServer/PublicationSearchControllerServlet?function=SearchPublications
&Category=<Kategorie>&Start=<n>&Max=<m>`` (``InvitationToTender`` Ausschreibungen,
``ContractAward`` vergebene Aufträge, ``PriorInformation`` Vorinformationen; neueste zuerst).
Zeilen ``tr.publicationDetail`` mit ``data-oid`` (stabile Kennung wie
``54321-NetTender-1a1bfe1acfe-6cdf6c8c38c7f4c1``), ``data-category``, Erscheinungsdatum, Titel mit
Vergabenummer in Klammern, Vergabestelle, Verfahrensart, Rechtsrahmen und Frist. Der Klick auf
eine Zeile fragt per ``POST DataProvider`` (``param=Redirect``) nach dem Ziel; die Antwort ist
``PublicationControllerServlet?function=Detail&TOID=<oid>&Category=<Kategorie>``, dieser Pfad wird
direkt geladen. Die Detailseite enthält die Bekanntmachung als Tabellen (national nach VOB/A § 12
mit den Buchstaben a bis x, EU-Formulare als eForms-Darstellung mit „Bezeichnung: Wert“-Zeilen),
aber die OID nur auf Ausschreibungsseiten (Teilnahme-Formular). Der Dateiname der Rohdatei ist
deshalb die OID; der Server-Import übergibt ihn dem Parser. Bei Wellenschutz-Cookies
(Huawei-WAF) antwortet der Server ohne Challenge.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Iterator
from datetime import date, datetime
from urllib.parse import parse_qs, urlsplit

from ausschreibungen.crawler import begleit
from ausschreibungen.crawler import html_hilfen as h
from ausschreibungen.crawler.basis import Modus
from ausschreibungen.model.schema import Bekanntmachung

KENNUNG = "vergabe-landbw"
BASIS_URL = "https://vergabe.landbw.de/NetServer"
SEITE = 50
LISTE = f"{BASIS_URL}/PublicationSearchControllerServlet?function=SearchPublications&Category={{kategorie}}&Start={{start}}&Max={SEITE}&OrderBy=Publishing&Order=desc"
DETAIL = f"{BASIS_URL}/PublicationControllerServlet?function=Detail&TOID={{oid}}&Category={{kategorie}}"
KATEGORIEN = {"InvitationToTender": "auftragsbekanntmachung", "ContractAward": "vergabebekanntmachung", "PriorInformation": "vorinformation"}
UEBERSCHRIFT = {"bekanntmachung": "InvitationToTender", "vergebener auftrag": "ContractAward", "vorinformation": "PriorInformation"}
OID = re.compile(r"^\d+-NetTender-[0-9a-f]+-[0-9a-f]+$")
MAX_SEITEN = 400
SICHTBARKEIT_ABGELAUFEN = re.compile(rb"Sichtbarkeitszeitraum dieser Vergabe ist abgelaufen")
INTERNER_FEHLER = re.compile(rb"Ein interner Fehler ist aufgetreten")


def detail_url(oid: str, kategorie: str = "InvitationToTender", basis: str = BASIS_URL) -> str:
    return f"{basis}/PublicationControllerServlet?function=Detail&TOID={oid}&Category={kategorie}"


class NetServerAdapter(h.ListenAdapter):
    """AI-NetServer-Familie (Welle 3, 11.11.2026): Basisadresse ``.../NetServer`` als Klassenattribut;
    Liste, Detail und Parser gemeinsam."""

    kennung = KENNUNG
    basis = BASIS_URL

    @classmethod
    def liste_url(cls, kategorie: str, start: int) -> str:
        return f"{cls.basis}/PublicationSearchControllerServlet?function=SearchPublications&Category={kategorie}&Start={start}&Max={SEITE}&OrderBy=Publishing&Order=desc"

    @classmethod
    def detail_url(cls, oid: str, kategorie: str = "InvitationToTender") -> str:
        return detail_url(oid, kategorie, cls.basis)

    # --- list ---

    def abschnitte(self) -> Iterable[str | None]:
        return list(KATEGORIEN)

    def seiten(self, abschnitt: str | None, modus: Modus, seit: date | None) -> Iterator[list[h.Eintrag]]:
        for nummer in range(MAX_SEITEN):
            antwort = self.abrufer.get(self.liste_url(abschnitt, nummer * SEITE))
            h.antwort_pruefen(antwort, f"Liste {abschnitt} ab {nummer * SEITE}")
            eintraege = trefferliste(antwort.content)
            yield eintraege
            if len(eintraege) < SEITE:
                return

    # --- fetch ---

    def detail(self, eintrag: h.Eintrag) -> tuple[bytes, str, str]:
        kategorie = eintrag.daten.get("kategorie") or "InvitationToTender"
        url = self.detail_url(eintrag.quell_id, kategorie)
        antwort = self.abrufer.get(url)
        h.antwort_pruefen(antwort, f"Detail {eintrag.quell_id}")
        if (b"contractNoticeHeader" not in antwort.content and b'id="PubDetTab"' not in antwort.content and INTERNER_FEHLER.search(antwort.content)
                and not eintrag.daten.get("andere_kategorie")):
            # Befund 14.12.2026 (Nachtlauf 13./14.12., Lauf vergabe-landbw-sbvpbw „fehler“, Kette mit rc=1): die Liste „vergebene
            # Aufträge“ führt 54321-NetTender-19ede8c053d-66ceeaacdb748b4c, die Detailseite mit Category=ContractAward ist die Fehlerseite
            # der Plattform („Ein interner Fehler ist aufgetreten. HTTP-Fehler: 500“, mit HTTP 200), mit Category=InvitationToTender kommt
            # der Hinweis „Sichtbarkeitszeitraum … abgelaufen“ (so geprüft am 14.12.). Deshalb einmal je übrige Kategorie nachsehen:
            # Bekanntmachung → nehmen, Sichtbarkeit abgelaufen → ``entfallen``; sonst bleibt es ein Fehler
            for andere in (k for k in KATEGORIEN if k != kategorie):
                try:
                    return self.detail(h.Eintrag(schluessel=eintrag.quell_id, daten={"kategorie": andere, "andere_kategorie": True}))
                except begleit.NichtMehrVorhanden:
                    raise
                except RuntimeError:
                    continue
            raise RuntimeError(f"Detail {eintrag.quell_id}: Fehlerseite der Plattform (interner Fehler) in allen Kategorien")
        if b"contractNoticeHeader" not in antwort.content and b'id="PubDetTab"' not in antwort.content and SICHTBARKEIT_ABGELAUFEN.search(antwort.content):
            # Befund 13.12.2026 (Nachtläufe 08.–12.12., beide Läufe der Spiegelgruppe landbw/sbvpbw): die Liste führt
            # 54321-NetTender-19ede8c053d-66ceeaacdb748b4c weiter, die Detailseite sagt nur „Der Sichtbarkeitszeitraum dieser
            # Vergabe ist abgelaufen oder noch nicht erreicht.“ – wie ein gelöschter Projektraum (Stand ``entfallen``), kein Fehler
            raise begleit.NichtMehrVorhanden(f"Detail {eintrag.quell_id}: Sichtbarkeitszeitraum abgelaufen oder noch nicht erreicht")
        if b"contractNoticeHeader" not in antwort.content and b'id="PubDetTab"' not in antwort.content:
            raise RuntimeError(f"Detail {eintrag.quell_id}: keine Bekanntmachung in der Antwort")
        return antwort.content, url, eintrag.quell_id

    def einzel_url(self, quell_id: str, version: int | None = None) -> str:
        return self.detail_url(quell_id)

    def einzel_laden(self, quell_id: str, version: int | None = None) -> tuple[bytes, str]:
        letzter = None
        for kategorie in KATEGORIEN:
            try:
                inhalt, url, _ = self.detail(h.Eintrag(schluessel=quell_id, daten={"kategorie": kategorie}))
                return inhalt, url
            except RuntimeError as fehler:
                letzter = fehler
        raise RuntimeError(str(letzter))

    # --- parse ---

    @classmethod
    def parse(cls, rohdaten: bytes, abgerufen_am: datetime, quell_url: str, **kwargs) -> Bekanntmachung:
        oid = (parse_qs(urlsplit(quell_url).query).get("TOID") or [None])[0]
        return bekanntmachung_aus_html(rohdaten, abgerufen_am, oid, kwargs.get("veroeffentlicht_am"), kennung=cls.kennung, basis=cls.basis)


class VergabeLandbwAdapter(NetServerAdapter):
    kennung = KENNUNG
    basis = BASIS_URL


def trefferliste(rohdaten: bytes) -> list[h.Eintrag]:
    doc = h.dokument(rohdaten)
    gesehen: dict[str, h.Eintrag] = {}
    # Zwei Fassungen der Tabellenzeile: ``tr.publicationDetail`` mit ``data-oid``/``data-category``, und (neuere
    # Version, DRV Bund 14.11.2026) ``tr.clickable-row`` mit ``data-href`` auf die Detailseite; deren Kennung steht
    # dann nur im Link. Die mobile Fassung (``tbody.publicationDetail``) wird nicht gelesen.
    for zeile in doc.xpath("//tr[contains(@class,'clickable-row')][@data-oid or contains(@data-href,'TOID=')]"):
        oid, kategorie = zeile.get("data-oid"), zeile.get("data-category")
        if not oid:
            abfrage = parse_qs(urlsplit(zeile.get("data-href")).query)
            oid, kategorie = abfrage["TOID"][0], (abfrage.get("Category") or [None])[0]
        if oid in gesehen:
            continue
        erschienen = h.erstes(zeile, "./td[1]")
        gesehen[oid] = h.Eintrag(
            schluessel=oid,
            veroeffentlicht_am=h.zeitpunkt_de(h.text(erschienen)),
            daten={"kategorie": kategorie, "titel": h.text(h.erstes(zeile, "./td[contains(@class,'tender')]"))},
        )
    # Dritte Fassung (Land Hessen, 14.11.2026): Karten ``div[role=listitem]`` mit ``data-oid``/``data-category``,
    # Titel fett, ohne Veröffentlichungsdatum (das nennt die Detailseite)
    for karte in doc.xpath("//div[@role='listitem'][@data-oid]"):
        oid = karte.get("data-oid")
        if oid in gesehen:
            continue
        gesehen[oid] = h.Eintrag(schluessel=oid, daten={"kategorie": karte.get("data-category"), "titel": h.text(h.erstes(karte, ".//strong"))})
    return list(gesehen.values())


def _tabellen(doc) -> list[tuple[str, list[tuple[str | None, object]]]]:
    """Abschnitte der Bekanntmachung: (Überschrift, [(Bezeichnung oder None, Wertzelle)])."""
    ergebnis = []
    # Land Hessen (14.11.2026): Tabellen ``table.tableNoBorder`` in ``div#PubDetTab``, Kopfzeile ``tr.table-heading``
    for tabelle in doc.xpath("//table[contains(@class,'tableContractNotice')] | //div[@id='PubDetTab']//table"):
        kopf = h.text(h.erstes(tabelle, ".//tr[contains(@class,'tableNoticeHead') or contains(@class,'table-heading')]/td")) or ""
        zeilen = []
        for tr in tabelle.xpath(".//tr[not(contains(@class,'tableNoticeHead') or contains(@class,'table-heading'))]"):
            zellen = tr.xpath("./td")
            if len(zellen) == 2:
                links, rechts = h.text(zellen[0]), zellen[1]
                if links and h.text(rechts):
                    zeilen.append((links.rstrip(":"), rechts))
                elif links:
                    zeilen.append((None, zellen[0]))
                elif h.text(rechts):
                    zeilen.append((None, rechts))
        ergebnis.append((kopf, zeilen))
    return ergebnis


def _schluessel_werte(zelle) -> dict[str, str]:
    """eForms-Darstellung: Zeilen „Bezeichnung: Wert“; Zeilen ohne Doppelpunkt hängen am vorigen Wert."""
    ergebnis: dict[str, str] = {}
    letzter = None
    for zeile in h.zeilen(zelle):
        m = re.match(r"^([^:]{2,80}?):\s*(.*)$", zeile)
        if m and not re.match(r"^\(?https?$", m.group(1)):
            letzter = m.group(1).strip()
            if letzter in ergebnis:
                letzter = f"{letzter}#{sum(1 for k in ergebnis if k.split('#')[0] == letzter) + 1}"
            ergebnis[letzter] = m.group(2).strip()
        elif letzter:
            ergebnis[letzter] = f"{ergebnis[letzter]} {zeile}".strip()
    return ergebnis


RICHTLINIEN = {"2014/24": "VgV", "2014/25": "SektVO", "2014/23": "KonzVgV", "2009/81": "VSVgV"}


ALLGEMEIN = re.compile(r"(?i)(vergabe|ausschreibung|bekanntmachung|auftrag|vergabeverfahren|verfahren|vorinformation)")
# Hauptüberschrift „<Art> <Titel>“ (Befund 12.11.2026, Fraunhofer: „Ausschreibung Reparatur Raith Velion“, „Vergebener
# Auftrag AQ6376E …“); sonst steht dort nur die Art („Bekanntmachung“, „Vergebener Auftrag“, „Vorinformation“)
H1_ARTEN = (("vergebener auftrag", "ContractAward"), ("vorinformation", "PriorInformation"), ("ausschreibung", "InvitationToTender"),
            ("bekanntmachung", "InvitationToTender"))


def _kategorie_und_titel(h1: str) -> tuple[str, str | None]:
    """Kategorie aus der Hauptüberschrift und, falls sie einen Titel nach der Art trägt, dieser Titel."""
    klein = h1.lower()
    if klein in UEBERSCHRIFT:
        return UEBERSCHRIFT[klein], None
    for praefix, kategorie in H1_ARTEN:
        if klein.startswith(praefix + " "):
            return kategorie, h1[len(praefix):].strip() or None
    return "InvitationToTender", None


def _titel_und_nummer(ueberschrift: str | None, nummer: str | None, ersatz: str | None = None) -> tuple[str | None, str | None]:
    """Titel und Vergabenummer aus der Unterzeile ``h2``. Bleibt nach dem Abtrennen der Nummer nur ein allgemeines Wort
    („Vergabe PR1301758-2270-W“, Befund 12.11.2026, Fraunhofer), ist ``ersatz`` (Titel der Hauptüberschrift, wie in
    der Trefferliste) der Titel, ohne ihn die ganze Unterzeile."""
    titel, nummer = _titel_und_nummer_roh(ueberschrift, nummer)
    if titel and ueberschrift and ALLGEMEIN.fullmatch(titel):
        return ersatz or ueberschrift, nummer
    return titel, nummer


def _titel_und_nummer_roh(ueberschrift: str | None, nummer: str | None) -> tuple[str | None, str | None]:
    if not ueberschrift:
        return None, nummer
    if nummer and ueberschrift.endswith(nummer):
        return ueberschrift[: -len(nummer)].strip() or ueberschrift, nummer
    # „… 26-16384“, „… BEK-2026-0089“, „… A0340100636“ (Befund 11.11.2026, vergabe-autobahn: Vergabenummer nur in
    # der Überschrift, keine Zeile „Vergabenummer“/„Interne Kennung“)
    # auch „AD1031E109“ (DEGES) und „PR-020085“ (Befund 12.11.2026, vergabe-erzbistum-muenchen)
    m = re.match(r"^(.*\S)\s+(\S*\d{2}-\d{2,}\S*|[A-Z]{1,4}\d{3,}[A-Z]?\d{2,}|[A-Z]{1,4}-\d{4,})$", ueberschrift)
    if m and not nummer:
        # „… V 46-26“: kurzes Großbuchstaben-Kürzel vor der Nummer gehört dazu (Befund 11.11.2026, tender24)
        k = re.match(r"^(.*\S)\s+([A-Z]{1,3})$", m.group(1))
        if k and re.match(r"^\d", m.group(2)):
            return k.group(1), f"{k.group(2)} {m.group(2)}"
        return m.group(1), m.group(2)
    # „… 4581/26“, „… V0583/2026“, „… Abt. IT-L-47/2026“ (Befund 11.11.2026: vergabemarktplatz-mv, vergabe-bremen,
    # ausschreibung-halle); kürzeste passende Nummer am Ende, wahlweise mit Kürzel „Abt.“ davor
    m = re.match(r"^(.*?\S)\s+((?:[A-ZÄÖÜ][a-zäöü]{1,4}\.\s+)?[A-Z0-9][\w.\-]*\d/\d{2,4})$", ueberschrift)
    if m and not nummer:
        return m.group(1), m.group(2)
    return ueberschrift, nummer


def bekanntmachung_aus_html(
    rohdaten: bytes, abgerufen_am: datetime, oid: str | None, veroeffentlicht_am: datetime | None = None, kennung: str = KENNUNG, basis: str = BASIS_URL
) -> Bekanntmachung:
    doc = h.dokument(rohdaten)
    if not oid:
        feld = h.erstes(doc, "//input[@name='TOID']/@value")
        oid = feld
    if not oid or not OID.match(oid):
        raise ValueError(f"{kennung}: keine gültige OID ({oid!r})")
    kopf = h.erstes(doc, "//div[contains(@class,'contractNoticeHeader')] | //div[@id='content-section'][div[@id='PubDetTab']]")
    # München (Befund 24.11.2026): ``h1`` in einem ``div.h1-border-bottom`` des Kopfes; mit „./h1“ fiel jede Seite
    # „Vergebener Auftrag“ auf die Ausschreibung zurück
    kategorie, h1_titel = _kategorie_und_titel((h.text(h.erstes(kopf, "./h1 | ./div/h1")) if kopf is not None else None) or "")
    art = KATEGORIEN[kategorie]
    h2 = h.text(h.erstes(kopf, "./h2")) if kopf is not None else None
    abschnitte = _tabellen(doc)
    felder: dict[str, object] = {}
    eintraege: dict[str, object] = {}
    for kopf, zeilen in abschnitte:
        for name, zelle in zeilen:
            if name:
                eintraege.setdefault(name, zelle)
                eintraege.setdefault(f"{kopf}|{name}", zelle)

    def wert(*namen: str) -> str | None:
        for n in namen:
            if n in eintraege:
                return h.text(eintraege[n])
        return None

    def abschnitt_text(merkmal: str, ohne: tuple[str, ...] = ()) -> str | None:
        for kopf, zeilen in abschnitte:
            if merkmal in kopf and not any(o in kopf for o in ohne):
                texte = [h.text(z) for name, z in zeilen if name is None]
                return h.norm(" ".join(t for t in texte if t)) or None
        return None

    def im_abschnitt(merkmal: str, name: str) -> str | None:
        for kopf, zeilen in abschnitte:
            if merkmal in kopf:
                for n, z in zeilen:
                    if n == name:
                        return h.text(z)
        return None

    # eForms-Darstellung (EU): Auftraggeber unter „Beschaffer“ (vergebene Aufträge) oder als Zeile
    # „Vertragspartei und Dienstleister“ (Vorinformation, Befund 9.11.2026)
    # „Öffentlicher Auftraggeber“/„Sektorenauftraggeber“ als Zeile unter der Überschrift „Vertragspartei und
    # Dienstleister“ (Befund 12.11.2026, rund 60 Seiten auf 10 NetServer-Instanzen ohne Auftraggeber)
    beschaffer = next((eintraege[n] for n in BESCHAFFER_ZEILEN if n in eintraege), None)
    if beschaffer is not None:
        kw = _schluessel_werte(beschaffer)
        beschreibung = _schluessel_werte(eintraege["Beschreibung"]) if "Beschreibung" in eintraege else {}
        ort = re.match(r"^(\d{5})\s+(.+)$", kw.get("Postleitzahl / Ort", ""))
        rechtsgrundlage = wert("Rechtsgrundlage") or ""
        richtlinie = next((v for k, v in RICHTLINIEN.items() if k in rechtsgrundlage), None)
        art_auftrag = beschreibung.get("Art des Auftrags")
        if richtlinie == "VgV" and art_auftrag and "bau" in art_auftrag.lower():
            richtlinie = "VOB/A-EU"
        cpv_zeilen = " ".join(h.text(z) or "" for n, z in sum((zs for _, zs in abschnitte), []) if "CPV" in (h.text(z) or ""))
        nuts = sorted(set(re.findall(r"NUTS-3-Code:\s*(DE[0-9A-G]{3})", " ".join(h.text(eintraege[n]) or "" for n in eintraege if n.startswith("Erfüllungsort") or n == "Erfüllungsort"))))
        laufzeit = wert("Geschätzte Laufzeit") or ""
        # erste Zeile: dahinter folgt z. B. „Begründung des beschleunigten Verfahrens: …“ (Befund 12.11.2026, Flughafen Hamburg)
        verfahren_zeilen = [z for z in h.zeilen(eintraege.get("Verfahrensart")) if re.sub(r"^Verfahrensart:\s*", "", z).strip()]
        # München (Befund 24.11.2026, Reparse-Fehler „value too long“): davor steht „Zentrale Elemente des Verfahrens: …“
        # als langer Absatz; die Zeile „Verfahrensart: …“ hat Vorrang
        verfahren_zeilen = [z for z in verfahren_zeilen if z.startswith("Verfahrensart:")] or verfahren_zeilen
        verfahren = re.sub(r"^Verfahrensart:\s*", "", verfahren_zeilen[0]).strip() if verfahren_zeilen else None
        wert_text = next((h.text(z) for n, z in sum((zs for _, zs in abschnitte), []) if "Wert aller in dieser Bekanntmachung vergebenen" in (h.text(z) or "")), None)
        auftragswert = None
        if wert_text:
            betrag = re.search(r":\s*([\d.]+,\d{2}|[\d.]+)", wert_text)
            auftragswert = float(betrag.group(1).replace(".", "").replace(",", ".")) if betrag else None
        cpv = h.cpv_codes(cpv_zeilen)
        # Fristen stehen als Textzeilen unter „Fristen“ (Befund 9.11.2026: 73 von 138 Ausschreibungen
        # ohne Frist, alle in eForms-Darstellung)
        alle_texte = " \n ".join(h.text(z) or "" for _, zs in abschnitte for _, z in zs)
        angebot = re.search(r"Frist für den Eingang der Angebote:\s*([^\n]+?)(?:\s+Frist|\s*\n|$)", alle_texte)
        teilnahme = re.search(r"Frist für den Eingang der Teilnahmeanträge:\s*([^\n]+?)(?:\s+Frist|\s*\n|$)", alle_texte)
        name = kw.get("Offizielle Bezeichnung")
        nummer = beschreibung.get("Interne Kennung")
        nummer = None if nummer and "$%" in nummer else nummer  # Platzhalter der Plattform
        # Unterzeile nur „Vorinformation“ (Befund 14.11.2026, Land Hessen): dann der eForms-Titel der Beschreibung
        titel, nummer = _titel_und_nummer(h2, nummer, h1_titel or beschreibung.get("Titel"))
        felder.update(
            auftraggeber_name=name,
            eu=True if "Richtlinie" in rechtsgrundlage else None,
            referenznummer=nummer,
            titel=titel,
            auftraggeber=h.Adresse(strasse=kw.get("Postanschrift"), plz=ort.group(1) if ort else None, ort=ort.group(2) if ort else None, land="DE") if ort else None,
            kontakt=h.kontakt(telefon=kw.get("Telefon"), email=kw.get("E-Mail"), url=kw.get("Internet-Adresse (URL)")),
            verfahrensart=verfahren,
            verfahrensart_eforms=h.verfahrensart_eforms(verfahren),
            vergabeordnung=richtlinie,
            nuts_codes=nuts,
            langbeschreibung=re.sub(r"^Beschreibung:\s*", "", wert("Beschreibung der Beschaffung") or "") or beschreibung.get("Beschreibung"),
            kurzbeschreibung=beschreibung.get("Beschreibung"),
            cpv_codes=cpv,
            ausfuehrungsbeginn=h.datum_de(re.search(r"Beginns:\s*(\S+)", laufzeit).group(1)) if re.search(r"Beginns:\s*(\S+)", laufzeit) else None,
            ausfuehrungsende=h.datum_de(re.search(r"Enddatum[^:]*:\s*(\S+)", laufzeit).group(1)) if re.search(r"Enddatum[^:]*:\s*(\S+)", laufzeit) else None,
            auftragswert=auftragswert,
            auftragsart=h.auftragsart(art_auftrag, cpv),
            angebotsfrist=h.zeitpunkt_de(angebot.group(1)) if angebot else None,
            teilnahmefrist=h.zeitpunkt_de(teilnahme.group(1)) if teilnahme else None,
        )
    else:  # nationale Darstellung (VOB/A § 12) und Vorinformation
        # „Name, Adressen und Kontaktstelle(n)“: Markterkundung (Befund 12.11.2026, beschaffungen-barmer)
        anschrift = eintraege.get("Name und Anschrift")
        if anschrift is None:
            anschrift = next((z for n, z in eintraege.items() if n.startswith("Name, Adresse")), None)
        anschrift_zeilen = h.zeilen(anschrift)
        # UVgO-Formulare anderer Instanzen (Befund 11.11.2026): „Verfahrensart:“ und „Vergabenr.“
        # Wupperverband auf vergabe-brw-haan (Befund 2.12.2026, Importfehler „value too long“): Die Überschrift „Angaben zum
        # elektronischen Vergabeverfahren und zur Ver- und Entschlüsselung …“ ist kein Abschnitt zur Verfahrensart
        verfahren_text = wert("Vergabeverfahren") or abschnitt_text("Vergabeverfahren", ohne=("elektronischen Vergabeverfahren",)) or wert("Verfahrensart")
        verfahren, _, ordnung_text = (verfahren_text or "").partition(",")
        nummer = wert("Vergabenummer", "Vergabenr.", "Vergabe-Nr.", "Aktenzeichen")
        titel, nummer = _titel_und_nummer(h2, nummer, h1_titel)
        ordnung = h.vergabeordnung(ordnung_text or verfahren_text)
        eu = True if ordnung in ("VgV", "SektVO", "VOB/A-EU") else False if ordnung in ("VOB/A", "UVgO", "VOL/A") else None
        if ordnung is None and art == "vorinformation":
            ordnung, eu = None, None
        art_text = abschnitt_text("Art des Auftrags")
        frist_tag, frist_uhr = im_abschnitt("Ablauf der Angebotsfrist", "am"), im_abschnitt("Ablauf der Angebotsfrist", "um")
        teil_tag, teil_uhr = im_abschnitt("Teilnahme", "am"), im_abschnitt("Teilnahme", "um")
        eroeff_tag, eroeff_uhr = im_abschnitt("Eröffnungstermin", "am"), im_abschnitt("Eröffnungstermin", "um")
        zeitraum = abschnitt_text("Zeitraum der Ausführung") or ""
        beginn = wert("Beginn der Ausführung") or (re.search(r"Beginn der Ausführung:\s*(\S+)", zeitraum) or [None, None])[1]
        ende = wert("Fertigstellung oder Dauer der Leistungen") or (re.search(r"Fertigstellung der Leistungen bis:\s*(\S+)", zeitraum) or [None, None])[1]
        unterlagen = h.erstes(eintraege["unter"], ".//a/@href") if "unter" in eintraege else None
        felder.update(
            auftraggeber_name=anschrift_zeilen[0] if anschrift_zeilen else None,
            eu=eu,
            referenznummer=nummer,
            titel=titel,
            auftraggeber=h.adresse_aus_zeilen(anschrift_zeilen[1:]),
            kontakt=h.kontakt(telefon=wert("Telefon", "Telefonnummer"), email=wert("E-Mail"), url=wert("Internet")),
            verfahrensart=h.norm(verfahren) or None,
            verfahrensart_eforms=h.verfahrensart_eforms(verfahren),
            vergabeordnung=ordnung,
            ausfuehrungsorte=[x for x in [abschnitt_text("Ort der Ausführung")] if x],
            # „c) Art und Umfang der Leistung“: nationale Ex-post-Information zu vergebenen Aufträgen
            # (Befund 9.11.2026: 133 von 471 Seiten, sonst ohne Beschreibung)
            kurzbeschreibung=wert("Art der Leistung") or abschnitt_text("Auftragsgegenstand") or abschnitt_text("Art und Umfang der Leistung"),
            langbeschreibung=wert("Umfang der Leistung") or abschnitt_text("Art und voraussichtlicher Umfang"),
            aufteilung_in_lose=h.ja_nein(wert("Vergabe nach Losen")),
            ausfuehrungsbeginn=h.datum_de(beginn),
            ausfuehrungsende=h.datum_de(ende),
            vergabeunterlagen_url=unterlagen,
            angebotsfrist=h.zeitpunkt_de(frist_tag, frist_uhr),
            teilnahmefrist=h.zeitpunkt_de(teil_tag, teil_uhr) if teil_tag else None,
            bindefrist=h.datum_de(wert("Ablauf der Bindefrist am")),
            eroeffnungstermin=h.zeitpunkt_de(eroeff_tag, eroeff_uhr),
            auftragsart=h.auftragsart(art_text or ordnung_text),
        )
    if not felder.get("auftraggeber_name"):
        name, adresse = _auftraggeber_ersatz(eintraege)
        if name:
            felder["auftraggeber_name"] = name
            felder["auftraggeber"] = felder.get("auftraggeber") or adresse
    if not felder.get("auftraggeber_name") and not AUFTRAGGEBER_MERKMALE.search(PLATTFORM_HINWEISBOX.sub(b"", rohdaten)):
        # Befund 16.12.2026 (Nachtlauf 15.12., vergabe-landbw 54321-NetTender-1a18824decf-2e7396a2b2a36635, „Einfache BW-Prüfung an
        # STWe SM Spaichngen …“): Die Seite „Vergebener Auftrag“ hat nur „b) Vergabeverfahren“ und „e) beauftragtes Unternehmen“,
        # kein „a)“ mit Name und Anschrift, und nennt nirgends Auftraggeber oder Vergabestelle (nur die Trefferliste, die nicht
        # gespeichert wird). Mangel der Quelle, kein Parser-Fehler (der Import zählt es als Quellenfehler). Nennt die Seite ein
        # solches Merkmal, bleibt es beim Validierungsfehler (dann könnte der Parser etwas übersehen haben).
        raise ValueError(f"{kennung}: {oid} ohne Angaben zur Vergabestelle, kein Auftraggeber in der Quelle (Detailseite ohne „Name und Anschrift“)")
    # Unausgefüllte Platzhalter der Plattform („$%string%VIRTUAL_PUBLISHING_PROCESS%aktenzeichen$“, Befund
    # 11.11.2026 bei Vorinformationen von tender24 und vergabe-vmstart) sind kein Wert
    felder = {k: (None if isinstance(v, str) and "$%" in v else v) for k, v in felder.items()}
    voll = h.volltext(doc, hauptbereich=True, ohne_zeilen=OHNE_ZEILEN, entfernen=OHNE_BEREICHE)
    return h.bekanntmachung(
        rohdaten,
        quelle=kennung,
        quell_id=oid,
        quell_url=detail_url(oid, kategorie, basis),
        abgerufen_am=abgerufen_am,
        bekanntmachungsart=art,
        veroeffentlicht_am=veroeffentlicht_am,
        volltext=voll,
        volltext_quelle="seite" if voll else None,
        **felder,
    )


# Wörter, an denen eine Detailseite Angaben zum Auftraggeber erkennen lässt (16.12.2026; ohne sie: Quellenmangel, siehe oben)
AUFTRAGGEBER_MERKMALE = re.compile(rb"Auftraggeber|Vergabestelle|Beschaffer|Bezeichnung|Official name|Anschrift|Adresse|Kontaktstelle", re.I)
# Befund 17.12.2026 (Nachtlauf 16.12., vergabe-hessen 54321-NetTender-1a2115aea7a-6ac60d95d4bdcdb5, „B 49 Taubensteinbrücke bei
# Wetzlar“, nur „b)“ und „e)“): Die Hessen-Instanz setzt auf jede Detailseite (476 von 476 Rohdateien, keine bei vergabe-landbw) eine
# feste Hinweisbox der Plattform („Hinweise zum vergebenen Auftrag“ / „zur Bekanntmachung“ / „zur Vorinformation“: „… reine
# Auskunft der Vergabestellen …“). Deren Wort „Vergabestelle“ ist kein Hinweis auf einen Auftraggeber in der Bekanntmachung; ohne
# diese Box zu prüfen, blieb die Seite PARSE-FEHLER statt Quellenmangel. Die Box enthält nie ein weiteres <div> (476 geprüft).
PLATTFORM_HINWEISBOX = re.compile(rb'<div class="row rounded section bg-info b-info">.*?</div>', re.S)
BESCHAFFER_ZEILEN = ("Beschaffer", "Vertragspartei und Dienstleister", "Öffentlicher Auftraggeber", "Sektorenauftraggeber")
# Abschnitte mit „Offizielle Bezeichnung“, die nicht den Auftraggeber nennen
NICHT_AUFTRAGGEBER = ("Nachprüfung", "Rechtsbehelf", "Schlichtung", "Review", "review", "Mediation", "mediation")


def _auftraggeber_ersatz(eintraege: dict) -> tuple[str | None, h.Adresse | None]:
    """Auftraggeber weiterer Formulare (Befund 12.11.2026, 32 von 56 NetServer-Seiten ohne Auftraggeber):
    UVgO-Formular mit eigener Zeile „Offizielle Bezeichnung“ (vergabe-stadt-frankfurt), TED-Formular 2014
    („I.1) Name und Adressen“ mit „Offizielle Bezeichnung: …“, vergabe-autobahn), englische eForms-Seiten
    („Official name: …“, vergabe-fraunhofer) und Zeilen „Name“/„Straße“/„Postleitzahl“/„Ort“
    (vergabemarktplatz-mv). Die übrigen Seiten nennen in der Quelle keinen Auftraggeber."""
    kandidaten = [(n, z) for n, z in eintraege.items() if "|" not in n and not any(x in n for x in NICHT_AUFTRAGGEBER)]
    for name, zelle in kandidaten:
        if name.startswith("Offizielle Bezeichnung"):
            zeilen = h.zeilen(zelle)
            return (zeilen[0] if zeilen else None), h.adresse_aus_zeilen(zeilen[1:])
    for _, zelle in kandidaten:
        kw = _schluessel_werte(zelle)
        offiziell = kw.get("Offizielle Bezeichnung") or kw.get("Official name")
        if offiziell:
            ort = re.match(r"^(\d{5})\s+(.+)$", kw.get("Postleitzahl / Ort") or kw.get("Postcode / Town") or "")
            strasse = kw.get("Postanschrift") or kw.get("Postal address")
            return offiziell, h.Adresse(strasse=strasse, plz=ort.group(1), ort=ort.group(2), land="DE") if ort else None
    if "Name" in eintraege:
        plz, ort = h.text(eintraege.get("Postleitzahl")), h.text(eintraege.get("Ort"))
        adresse = h.Adresse(strasse=h.text(eintraege.get("Straße")), plz=plz, ort=ort, land="DE") if plz or ort else None
        return h.text(eintraege["Name"]), adresse
    return None, None

# Bedienelemente der Detailseite, die nicht zur Bekanntmachung gehören (Volltext)
OHNE_ZEILEN = ("Unterlagen zur Ansicht herunterladen", "Druckansicht",
               # Volltext-Stichprobe 10.12.2026: Vorinformationen bei vergabe-hessen (die übrigen Fassungen tilgt ``schema.BEDIENZEILE``)
               "Sie finden hier den Bekanntmachungstext der ausgewählten beabsichtigten Auftragsvergabe.")
# Volltext-Stichprobe 10.12.2026: Supporthinweis des AI-Bietercockpits über dem Text (vergabe-fraunhofer 279 von 279, dazu
# 40 über service.bund) und die Schaltflächenleiste „Unterlagen & Nachrichten“ (vergabe-hessen 171; ``hideInPrint``: auch
# in der Druckansicht der Plattform nicht Teil der Bekanntmachung)
OHNE_BEREICHE = (".//div[contains(@class,'publication-support-hinweis')]",
                 ".//*[contains(concat(' ',normalize-space(@class),' '),' hideInPrint ')]")


def bekanntmachung_aus_datei(rohdaten: bytes, abgerufen_am: datetime, veroeffentlicht_am: datetime | None = None, dateiname: str | None = None,
                             kennung: str = KENNUNG, basis: str = BASIS_URL, **_) -> Bekanntmachung:
    """Dateiparser für den Server-Import: Die OID steht im Dateinamen (``<oid>.html``), auf
    Ausschreibungsseiten zusätzlich im Teilnahme-Formular."""
    oid = dateiname.rsplit("/", 1)[-1].split(".", 1)[0] if dateiname else None
    return bekanntmachung_aus_html(rohdaten, abgerufen_am, oid, veroeffentlicht_am, kennung=kennung, basis=basis)
