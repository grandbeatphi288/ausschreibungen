"""Ein Crawl-Lauf: list → fetch → Hash-Vergleich → Ablage → Status → Parse-Prüfung → Protokoll.

Erkennungslogik (GOAL.md Abschnitt 4, Phase 3):

1. Der Adapter liefert Aufträge (z. B. Veröffentlichungstage). Aufträge, die im Fortschritt als
   ``fertig`` stehen, werden übersprungen (Fortsetzbarkeit nach Abbruch).
2. Jede Rohdatei wird über (quelle, quell_id, version) im Status nachgeschlagen:
   unbekannt → ``neu``; bekannt mit gleichem Inhalts-Hash → ``unveraendert`` (nicht erneut
   gespeichert); bekannt mit anderem Hash → ``geaendert`` (neue Datei neben der alten, Status
   zeigt auf die neue, Übergabestatus zurückgesetzt).
3. Rohdateien werden vor jedem Parsen gespeichert. Das Parsen dient nur der Prüfung; ein
   Parse-Fehler wird im Status vermerkt, die Rohdatei bleibt.
4. Ein Auftrag gilt als ``fertig``, wenn alle seine Rohdateien verarbeitet wurden; bricht der
   Lauf vorher ab (Fehler oder ``limit``), bleibt er ``teilweise`` und wird beim nächsten Lauf
   wieder aufgenommen. Liefert ein Auftrag keine einzige Rohdatei, steht er auf ``leer`` und
   wird ebenfalls wieder aufgenommen, bis der Adapter ihn nicht mehr anbietet (beim
   Datenservice: Exporte erscheinen mit Verzögerung, siehe ``doe.py``).
5. Scheitert das Abrufen der Liste selbst (Host nicht erreichbar, Bot-Sperre, robots-Verbot; Befund
   aumass 13.11.2026), endet der Lauf mit Status ``fehler`` und einer klaren Meldung statt mit einem
   Traceback. Bis dahin Geladenes bleibt gespeichert, offene Aufträge folgen im nächsten Lauf.
6. Adapter für viele Stellen (``abschnitte_einzeln``, Kommunal-CMS; Befund Baden-Baden 16.11.2026) lesen nach
   einer gescheiterten Liste die übrigen weiter. Die Fehler stehen in ``details.abschnittsfehler``, der Status
   ist ``fehler``; scheitern alle Listen, gilt das wie ein Listenfehler (Punkt 5).
"""

from __future__ import annotations

import time
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date, datetime, timezone

from ausschreibungen.crawler import begleit
from ausschreibungen.crawler.ablage import Ablage
from ausschreibungen.crawler.basis import Adapter, Modus, Rohdatei
from ausschreibungen.crawler.http import AbrufFehler, BotSperre, RobotsVerbot, TagesbudgetErschoepft
from ausschreibungen.crawler.status import Status
from ausschreibungen.messung import Lastmesser
from ausschreibungen.model.eforms import felder_kurz, geaenderte_bekanntmachung, inhalts_hash

AUFGEBEN_NACH = 4  # Läufe mit demselben Inhaltsfehler, danach „aufgegeben“ (28.12.2026)


@dataclass
class Ergebnis:
    lauf_id: int
    verarbeitet: int = 0
    neu: int = 0
    geaendert: int = 0
    unveraendert: int = 0
    fehler: int = 0
    auftraege: int = 0
    begleitdateien: int = 0  # Bekanntmachungs-PDFs und Verfahrensangaben (zählen auch in verarbeitet und neu)
    entfallen: int = 0  # gelistet, Detailseite aber gelöscht (kein Fehler)
    aufgegeben: int = 0  # nach ``AUFGEBEN_NACH`` Läufen mit Inhaltsfehler nicht mehr versucht (28.12.2026; kein Fehler)
    quellenmaengel: int = 0  # Rohdatei ohne Pflichtangabe schon in der Quelle (``quellenmangel``, 16.12.2026; kein Fehler)
    fundstellen_gesehen: int | None = None  # nur Spiegel: gelistet, aber schon bei einer anderen Plattform geladen
    fundstellen_neu: int | None = None  # davon erstmals vermerkt
    abgebrochen: bool = False
    listenfehler: str | None = None  # Liste nicht abrufbar, Lauf vorzeitig beendet (Punkt 5)
    abschnittsfehler: list[str] = field(default_factory=list)  # einzelne Listen gescheitert, die übrigen gelesen (Punkt 6)
    meldungen: list[dict] = field(default_factory=list)

    @property
    def status(self) -> str:
        if self.listenfehler or self.abschnittsfehler:
            return "fehler"
        if self.abgebrochen:
            return "limit"  # planmäßig nach --limit N beendet, Auftrag bleibt 'teilweise'
        return "fehler" if self.fehler and not (self.neu or self.geaendert or self.unveraendert) else "ok"


def lauf_ausfuehren(
    adapter: Adapter,
    status: Status,
    ablage: Ablage,
    modus: Modus = "incremental",
    limit: int | None = None,
    seit: date | None = None,
    melden: Callable[[str], None] = lambda _: None,
    zeitbudget_s: float | None = None,
    uhr: Callable[[], float] = time.monotonic,
) -> Ergebnis:
    """``zeitbudget_s`` (Nachtlauf, 11.11.2026): nach so vielen Sekunden beginnt der Lauf keinen neuen
    Auftrag mehr und endet wie bei ``limit`` (Status ``limit``); der Rest folgt im nächsten Lauf. So
    hält ein großer Rückstand einer Plattform (Erstimport, Ausfall) die Übergabe der anderen nicht auf."""
    lauf_id = status.lauf_beginnen("crawl", adapter.kennung, modus)
    ergebnis = Ergebnis(lauf_id=lauf_id)
    fertig = (status.fertige_schluessel(adapter.kennung) | status.schluessel_mit_status(adapter.kennung, "entfallen")
              | status.schluessel_mit_status(adapter.kennung, "aufgegeben"))
    messer = Lastmesser().__enter__()  # CPU/RAM des Laufs (Phase 12, Messwerte)
    beginn = uhr()
    if hasattr(adapter, "frist_erreicht"):  # Listen-Adapter: Blättern endet nach der Seite, an der das Budget abläuft
        adapter.frist_erreicht = (lambda: uhr() - beginn >= zeitbudget_s) if zeitbudget_s is not None else (lambda: False)
        adapter.fundstellen_neu = adapter.fundstellen_gesehen = 0
    try:
        for auftrag in adapter.list(status, modus, seit):
            if auftrag.schluessel in fertig:
                continue
            if limit is not None and ergebnis.verarbeitet >= limit:
                ergebnis.abgebrochen = True
                break
            if zeitbudget_s is not None and uhr() - beginn >= zeitbudget_s:
                ergebnis.abgebrochen = True
                melden(f"Zeitbudget {zeitbudget_s / 60:.0f} min erreicht, Rest im nächsten Lauf")
                break
            ergebnis.auftraege += 1
            melden(f"Auftrag {auftrag.schluessel}: {auftrag.beschreibung}".rstrip(": "))
            try:
                rohdateien = adapter.fetch(auftrag)
            except begleit.NichtMehrVorhanden as hinweis:
                # Quelle listet den Eintrag noch, die Detailseite ist gelöscht (z. B. cosinex-Projektraum HTTP 404):
                # kein Fehler, nicht erneut versuchen (Stand ``entfallen``)
                ergebnis.entfallen += 1
                status.fortschritt_setzen(adapter.kennung, auftrag.schluessel, "entfallen", 0)
                melden(f"  nicht mehr vorhanden: {hinweis}")
                continue
            except TagesbudgetErschoepft as hinweis:
                # 17.12.2026: Budget des Hosts für heute verbraucht – kein Fehler des Auftrags (sonst stünden alle übrigen
                # als ``fehler`` und würden nach drei Läufen aufgegeben); er bleibt offen, der Rest folgt im nächsten Lauf
                if getattr(adapter, "tagesbudget_je_host", False):
                    # 18.12.2026: Quelle mit vielen Hosts (SessionNet mit Köln): nur dieser Host ist für heute fertig, die
                    # übrigen laufen weiter; weitere Aufträge des Hosts scheitern ohne Abruf schon an der Budgetprüfung
                    melden(f"  Tagesbudget erreicht, Auftrag bleibt offen: {hinweis}")
                    continue
                ergebnis.abgebrochen = True
                melden(f"Tagesbudget erreicht, Rest im nächsten Lauf: {hinweis}")
                break
            except Exception as fehler:  # Abruf-, Robots- oder Bot-Sperren-Fehler: Auftrag bleibt offen
                # 28.12.2026 (had 5-4911: seit 23.12. jede Nacht „keine Bekanntmachung in der Antwort“; als einziger Auftrag galt der
                # ganze Lauf als Fehler): scheitert ein Auftrag am Inhalt (kein Abruf-, Sperr- oder robots-Fehler) in
                # ``AUFGEBEN_NACH`` Läufen, wird er aufgegeben und nicht mehr versucht. Abruffehler bleiben offen wie bisher.
                frueher = status.fortschritt(adapter.kennung, auftrag.schluessel)
                versuche = (frueher.anzahl or 0) + 1 if frueher is not None and frueher.status == "fehler" else 1
                if not isinstance(fehler, (AbrufFehler, BotSperre, RobotsVerbot)) and versuche >= AUFGEBEN_NACH:
                    ergebnis.aufgegeben += 1
                    status.fortschritt_setzen(adapter.kennung, auftrag.schluessel, "aufgegeben", versuche)
                    melden(f"  aufgegeben nach {versuche} Läufen: {fehler}")
                    continue
                ergebnis.fehler += 1
                status.fortschritt_setzen(adapter.kennung, auftrag.schluessel, "fehler", versuche)
                melden(f"  Fehler: {fehler}")
                continue
            vollstaendig = True
            verarbeitet_im_auftrag = 0
            for roh in rohdateien:
                # Begleitdateien (PDF, Verfahrensangaben) gehören zur eben gespeicherten Bekanntmachung: das Limit
                # greift erst vor der nächsten Bekanntmachung, sonst bliebe der Auftrag „teilweise“ und würde neu geladen
                if limit is not None and ergebnis.verarbeitet >= limit and not roh.begleitdatei:
                    vollstaendig = False
                    ergebnis.abgebrochen = True
                    break
                _rohdatei_verarbeiten(adapter, status, ablage, roh, ergebnis, melden)
                verarbeitet_im_auftrag += 1
            if not rohdateien and getattr(adapter, "leer_ist_fertig", False) is True:
                # Welle 56 (Ratssysteme): eine Sitzung ohne Vergabe-Beschluss ist gelesen und erledigt
                stand = "fertig"
                melden("  keine Bekanntmachung in diesem Auftrag")
            elif not rohdateien:
                stand = "leer"
                melden("  keine Rohdateien (Export noch nicht bereitgestellt oder Tag ohne Bekanntmachungen)")
            else:
                stand = "fertig" if vollstaendig else "teilweise"
            status.fortschritt_setzen(adapter.kennung, auftrag.schluessel, stand, verarbeitet_im_auftrag)
            if not vollstaendig:
                break
    except (AbrufFehler, BotSperre, RobotsVerbot) as fehler:
        # Abruffehler von fetch fängt die Schleife selbst ab; hier landen nur solche aus dem Abrufen der Liste
        ergebnis.listenfehler = f"{type(fehler).__name__}: {fehler}"
        melden(f"Liste nicht abrufbar, Lauf beendet: {fehler}")
    finally:
        messer.__exit__(None, None, None)
        # 27.11.2026: Die Liste endete am Zeitbudget (``ListenAdapter.frist_abbruch``), auch ohne weiteren Auftrag danach –
        # der Lauf ist nicht vollständig (vorher nur erkannt, wenn noch ein Abschnitt folgte)
        if zeitbudget_s is not None and getattr(adapter, "frist_abbruch", False) is True and not ergebnis.abgebrochen:
            ergebnis.abgebrochen = True
            melden(f"Zeitbudget {zeitbudget_s / 60:.0f} min erreicht (Liste), Rest im nächsten Lauf")
        ergebnis.abschnittsfehler = list(getattr(adapter, "abschnitt_fehler", None) or [])
        for text in ergebnis.abschnittsfehler:
            melden(f"Liste nicht abrufbar, weiter mit den übrigen: {text}")
        leere_listen = list(getattr(adapter, "leere_listen", None) or [])
        for text in leere_listen:
            melden(f"Liste leer: {text}")
        begonnen = getattr(adapter, "abschnitte_gelesen", 0)
        if ergebnis.abschnittsfehler and not ergebnis.listenfehler and len(ergebnis.abschnittsfehler) >= begonnen and not ergebnis.abgebrochen:
            ergebnis.listenfehler = f"alle {begonnen} Listen nicht abrufbar"
            melden(f"Liste nicht abrufbar, Lauf beendet: {ergebnis.listenfehler}")
        # Sperrgedächtnis (03.12.2026): neu gesperrte, schon gesperrte und wieder freie Hosts dieses Laufs → Warnung im Dashboard
        sperren = {k: v for k, v in (getattr(getattr(adapter, "abrufer", None), "sperren_bericht", None) or {}).items() if v}
        if getattr(adapter, "spiegel_gruppe", ()):
            ergebnis.fundstellen_neu = adapter.fundstellen_neu
            ergebnis.fundstellen_gesehen = adapter.fundstellen_gesehen
        status.lauf_beenden(
            lauf_id,
            ergebnis.status,
            ergebnis.verarbeitet,
            ergebnis.neu,
            ergebnis.geaendert,
            ergebnis.fehler,
            details={"unveraendert": ergebnis.unveraendert, "auftraege": ergebnis.auftraege, "begleitdateien": ergebnis.begleitdateien, "entfallen": ergebnis.entfallen, "aufgegeben": ergebnis.aufgegeben, "limit": limit, "seit": seit.isoformat() if seit else None,
                     "zeitbudget_s": zeitbudget_s, "last": messer.ergebnis(),
                     **({"quellenmaengel": ergebnis.quellenmaengel} if ergebnis.quellenmaengel else {}),
                     **({"listenfehler": ergebnis.listenfehler} if ergebnis.listenfehler else {}),
                     **({"abschnittsfehler": ergebnis.abschnittsfehler} if ergebnis.abschnittsfehler else {}),
                     **({"leere_listen": leere_listen} if leere_listen else {}),
                     **({"sperren": sperren} if sperren else {}),
                     **({"fundstellen": {"gesehen": ergebnis.fundstellen_gesehen, "neu": ergebnis.fundstellen_neu}} if ergebnis.fundstellen_gesehen is not None else {})},
        )
    return ergebnis


def _auftraggeber_des_originals(adapter: Adapter, status: Status, ablage: Ablage, inhalt: bytes, abgerufen_am: datetime) -> tuple | None:
    """Auftraggeber (Name, Anschrift) der Bekanntmachung, die eine Änderungsmeldung laut BT-758 ändert, aus deren hier abgelegter
    Rohdatei – Gegenstück zu ``importer.pipeline.auftraggeber_des_originals`` (dort aus der Datenbank), damit der Nachtlauf solche
    Änderungen nicht als Parse-Fehler meldet (Befund 11.12.2026: doe-Änderungen von Immobilien Bremen ohne Organisations-Liste).
    Nur für Adapter mit ``auftraggeber_aus_original``; None, wenn die Erstmeldung hier nicht (mehr) liegt oder selbst keinen nennt."""
    if not getattr(adapter, "auftraggeber_aus_original", False):
        return None
    verweis = geaenderte_bekanntmachung(inhalt)
    if verweis is None or verweis[1] is None:
        return None
    try:
        bekannt = status.gesehen(adapter.kennung, verweis[0], verweis[1])
        pfad = ablage.raw / bekannt.pfad if bekannt is not None and bekannt.geloescht_am is None else None
        if pfad is None or not pfad.is_file():
            return None
        original = adapter.parse(pfad.read_bytes(), abgerufen_am, adapter.einzel_url(verweis[0], verweis[1]) if hasattr(adapter, "einzel_url") else "https://example.invalid/")
    except Exception:  # noqa: BLE001 - Ausweichweg; ohne ihn bleibt es beim ursprünglichen Fehler
        return None
    return original.auftraggeber_name, original.auftraggeber


def quellenmangel(fehler: Exception) -> str | None:
    """Bezeichnung, wenn der Parser ausdrücklich meldet, dass die Quelle selbst eine Pflichtangabe nicht nennt (``ValueError`` mit
    „kein Auftraggeber in der Quelle“ u. ä., wie ``importer.pipeline.quellenfehler``), sonst None.

    Befund 16.12.2026 (Nachtlauf 15.12.): service.bund tender/30490 und 30491 (Lose der Stadt Halle ohne Vergabestelle, dasselbe
    Verfahren steht mit Auftraggeber über ausschreibung-halle und doe im Bestand) erschienen als PARSE-FEHLER und zählten als Fehler
    des Laufs, obwohl der Import sie als Quellenfehler ohne Fehlerstatus führt. Nur ``ValueError`` des Parsers: ein
    Pydantic-Fehler wegen eines fehlenden Felds kann auch ein Parser-Mangel sein und bleibt PARSE-FEHLER."""
    if type(fehler) is not ValueError:
        return None
    from ausschreibungen.importer.pipeline import quellenfehler

    return quellenfehler(fehler)


def _rohdatei_verarbeiten(adapter: Adapter, status: Status, ablage: Ablage, roh: Rohdatei, ergebnis: Ergebnis, melden: Callable[[str], None]) -> None:
    ergebnis.verarbeitet += 1
    abgerufen_am = datetime.now(timezone.utc)
    hash_wert = inhalts_hash(roh.inhalt)
    bekannt = status.gesehen(adapter.kennung, roh.quell_id, roh.version)
    if bekannt is not None and bekannt.inhalts_hash == hash_wert:
        ergebnis.unveraendert += 1
        return
    pfad, _ = ablage.speichern(adapter.kennung, roh.tag, roh.dateiname, roh.inhalt, ohne_datum=roh.veroeffentlicht_am is None)
    parse_fehler: str | None = None
    mangel: str | None = None
    kurz: dict | None = None
    if roh.begleitdatei:
        # Bekanntmachungs-PDF oder Verfahrensangaben: kein eigener Datensatz; der Server-Import setzt den
        # PDF-Text als Volltext bzw. ergänzt die Felder aus den Verfahrensangaben
        parse_fehler = begleit.inhalt_pruefen(roh.dateiname, roh.inhalt)
        if parse_fehler:
            ergebnis.fehler += 1
        art = status.merken(adapter.kennung, roh.quell_id, roh.version, hash_wert, ablage.relativ(pfad), abgerufen_am, roh.geaendert_am, parse_fehler)
        ergebnis.begleitdateien += 1
        if art == "neu":
            ergebnis.neu += 1
        elif art == "geaendert":
            ergebnis.geaendert += 1
        else:
            ergebnis.unveraendert += 1
        melden(f"  {'begleit':11s} {roh.quell_id} {len(roh.inhalt)} Byte" + (f" FEHLER {parse_fehler}" if parse_fehler else ""))
        return
    try:
        try:
            modell = adapter.parse(roh.inhalt, abgerufen_am, roh.quell_url, veroeffentlicht_am=roh.veroeffentlicht_am)
        except ValueError:
            ersatz = _auftraggeber_des_originals(adapter, status, ablage, roh.inhalt, abgerufen_am)
            if ersatz is None:
                raise
            modell = adapter.parse(roh.inhalt, abgerufen_am, roh.quell_url, veroeffentlicht_am=roh.veroeffentlicht_am, auftraggeber_des_originals=ersatz)
        kurz = felder_kurz(modell)
    except Exception as fehler:  # Rohdatei bleibt, Fehler wird vermerkt
        parse_fehler = f"{type(fehler).__name__}: {str(fehler)[:500]}"
        mangel = quellenmangel(fehler)
        if mangel:
            ergebnis.quellenmaengel += 1
        else:
            ergebnis.fehler += 1
    art = status.merken(adapter.kennung, roh.quell_id, roh.version, hash_wert, ablage.relativ(pfad), abgerufen_am, roh.geaendert_am, parse_fehler)
    if art == "neu":
        ergebnis.neu += 1
    elif art == "geaendert":
        ergebnis.geaendert += 1
    else:
        ergebnis.unveraendert += 1
    if kurz:
        ergebnis.meldungen.append(kurz)
        melden(
            f"  {art:11s} {kurz['quell_id']} v{kurz['version']} {kurz['art']:22s} Ref={kurz['referenznummer'] or '-'} | "
            f"{(kurz['titel'] or '')[:50]} | {(kurz['auftraggeber'] or '')[:30]} | Frist={kurz['angebotsfrist'] or '-'}"
        )
    elif mangel:
        melden(f"  {art:11s} {roh.quell_id} v{roh.version} QUELLENMANGEL ({mangel}, kein Parse-Fehler) {parse_fehler}")
    else:
        melden(f"  {art:11s} {roh.quell_id} v{roh.version} PARSE-FEHLER {parse_fehler}")
