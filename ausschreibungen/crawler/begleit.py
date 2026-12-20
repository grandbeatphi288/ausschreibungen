"""Begleitdateien: das Bekanntmachungs-PDF einer Bekanntmachung neben ihrer Rohdatei (Volltext,
Schritt 2, Entscheidung 10.11.2026; GOAL.md Abschnitt 7).

Eine Begleitdatei ist eine eigene, unveränderte Rohdatei (Invariante 6) im Tagesordner der
Bekanntmachung: ``<quell_id>.bekanntmachung-<n>.pdf`` (Quell-ID mit denselben Ersetzungen wie im
Dateinamen der Rohdatei, ``n`` ab 1 in der Reihenfolge der Plattform). Im Status des Notebooks
steht sie unter der Quell-ID ``<quell_id>#bekanntmachung-<n>``, damit sie neben der Bekanntmachung
übergeben wird, ohne deren Eintrag zu berühren. Der Server-Import erkennt sie am Dateinamen und
setzt den PDF-Text als ``volltext`` (Herkunft ``pdf``) der Bekanntmachung mit dieser Quell-ID.

Vergabeunterlagen (Leistungsverzeichnis, Formblätter, Pläne) sind keine Begleitdateien.

Verfahrensangaben (12.11.2026): Bei cosinex-Plattformen ist die Seite „Verfahrensangaben“ des
Projektraums (``…/de/processdata``) eine zweite Begleitdatei ``<quell_id>.verfahrensangaben.html``
(Status-ID ``<quell_id>#verfahrensangaben``). Sie trägt Beschreibung, Anschrift und Kontakt des
Auftraggebers, Erfüllungsort und bei EU-Bekanntmachungen CPV, NUTS und Laufzeit, die die Übersicht
des Projektraums nicht zeigt. Der Server-Import ergänzt damit die leeren Felder der Bekanntmachung.
"""

from __future__ import annotations

import hashlib
import json
import re

BEGLEIT_ART = "bekanntmachung"
# ``.2`` usw. vor der Endung: Ablage-Zählsuffix, falls dieselbe Begleitdatei mit anderem Inhalt erneut geladen wurde
BEGLEIT_MUSTER = re.compile(rf"^(?P<id>.+)\.{BEGLEIT_ART}-(?P<nr>\d+)(?:\.(?P<zaehler>\d+))?\.(?P<endung>pdf)$")
PDF_KOPF = b"%PDF"


SICHER_HOECHSTENS = 150  # Zeichen; Dateisysteme erlauben 255 Byte je Name, dazu kommen Endung und Begleit-Zusatz


def sicher(quell_id: str) -> str:
    """Quell-ID wie im Dateinamen der Rohdatei (``ListenAdapter.dateiname``). Überlange Quell-IDs (Welle 11, Befund
    17.11.2026: PDF-Adressen von Kommunen mit über 250 Zeichen) werden gekürzt und mit einer Prüfsumme der ganzen
    Quell-ID eindeutig gemacht; kürzere bleiben unverändert, das Ergebnis ist selbst wieder ``sicher`` (unverändert)."""
    name = re.sub(r"[^A-Za-z0-9._-]", "_", quell_id)
    if len(name) <= SICHER_HOECHSTENS:
        return name
    return f"{name[:SICHER_HOECHSTENS - 17]}-{hashlib.sha256(quell_id.encode('utf-8')).hexdigest()[:16]}"


def dateiname(quell_id: str, nr: int, endung: str = "pdf") -> str:
    return f"{sicher(quell_id)}.{BEGLEIT_ART}-{nr}.{endung}"


def status_id(quell_id: str, nr: int) -> str:
    return f"{quell_id}#{BEGLEIT_ART}-{nr}"


def ist_status_id(quell_id: str) -> bool:
    return f"#{BEGLEIT_ART}-" in quell_id


def zerlegen(name: str) -> tuple[str, int, int] | None:
    """(Quell-ID im Dateinamen, Nummer, Zählsuffix) oder None, wenn keine Begleitdatei."""
    treffer = BEGLEIT_MUSTER.match(name)
    if not treffer:
        return None
    return treffer.group("id"), int(treffer.group("nr")), int(treffer.group("zaehler") or 1)


VERFAHREN_ART = "verfahrensangaben"
VERFAHREN_MUSTER = re.compile(rf"^(?P<id>.+)\.{VERFAHREN_ART}(?:\.(?P<zaehler>\d+))?\.html$")


def verfahren_dateiname(quell_id: str) -> str:
    return f"{sicher(quell_id)}.{VERFAHREN_ART}.html"


def verfahren_status_id(quell_id: str) -> str:
    return f"{quell_id}#{VERFAHREN_ART}"


def ist_verfahren_status_id(quell_id: str) -> bool:
    return quell_id.endswith(f"#{VERFAHREN_ART}")


# Zuschlag der Bieteranwendung der Deutschen eVergabe (11.12.2026, ``zuschlag_nachladen.py``): der Listeneintrag mit den
# bezuschlagten Unternehmen als ``<GUID>.zuschlag.json`` unter ``raw/bieterzugang-zuschlag/`` (Status-ID ``<GUID>#zuschlag``).
# Keine eigene Bekanntmachung: der Import ordnet ihn über die GUID im Deeplink der Zuschlagsmeldungen zu (``importer/zuschlag.py``).
ZUSCHLAG_ART = "zuschlag"
ZUSCHLAG_QUELLE = "bieterzugang-zuschlag"
ZUSCHLAG_MUSTER = re.compile(rf"^(?P<id>.+)\.{ZUSCHLAG_ART}(?:\.(?P<zaehler>\d+))?\.json$")


def zuschlag_dateiname(guid: str) -> str:
    return f"{sicher(guid)}.{ZUSCHLAG_ART}.json"


def zuschlag_status_id(guid: str) -> str:
    return f"{guid}#{ZUSCHLAG_ART}"


def ist_zuschlag_status_id(quell_id: str) -> bool:
    return quell_id.endswith(f"#{ZUSCHLAG_ART}")


def zuschlag_zerlegen(name: str) -> tuple[str, int] | None:
    """(GUID im Dateinamen, Zählsuffix) einer Zuschlagsdatei oder None."""
    treffer = ZUSCHLAG_MUSTER.match(name)
    if not treffer:
        return None
    return treffer.group("id"), int(treffer.group("zaehler") or 1)


# Trefferliste von TED (19.12.2026, ``ted.py``): eForms-Kennung, Fassung und TED-Nummer je Bekanntmachung eines Erscheinungstags als
# ``liste-<Tag>-<n>.nummern.json`` (Status-ID ``liste-<Tag>-<n>#nummern``). Keine eigene Bekanntmachung: der Import trägt die Nummern an
# den Zeilen des Datenservice nach (``importer/ted_nummern.py``).
NUMMERN_ART = "nummern"
NUMMERN_MUSTER = re.compile(rf"^(?P<id>.+)\.{NUMMERN_ART}(?:\.(?P<zaehler>\d+))?\.json$")


def nummern_dateiname(name: str) -> str:
    return f"{sicher(name)}.{NUMMERN_ART}.json"


def nummern_status_id(name: str) -> str:
    return f"{name}#{NUMMERN_ART}"


def ist_nummern_status_id(quell_id: str) -> bool:
    return quell_id.endswith(f"#{NUMMERN_ART}")


def nummern_zerlegen(name: str) -> tuple[str, int] | None:
    """(Name der Liste, Zählsuffix) einer Trefferliste von TED oder None."""
    treffer = NUMMERN_MUSTER.match(name)
    if not treffer:
        return None
    return treffer.group("id"), int(treffer.group("zaehler") or 1)


def ist_begleit_id(quell_id: str) -> bool:
    """Status-ID einer Begleitdatei jeder Art (PDF, Verfahrensangaben, Zuschlag, TED-Nummern), keine Bekanntmachung."""
    return ist_status_id(quell_id) or ist_verfahren_status_id(quell_id) or ist_zuschlag_status_id(quell_id) or ist_nummern_status_id(quell_id)


def verfahren_zerlegen(name: str) -> tuple[str, int] | None:
    """(Quell-ID im Dateinamen, Zählsuffix) einer Verfahrensangaben-Datei oder None."""
    treffer = VERFAHREN_MUSTER.match(name)
    if not treffer:
        return None
    return treffer.group("id"), int(treffer.group("zaehler") or 1)


def ist_begleitdatei(name: str) -> bool:
    return any(f(name) is not None for f in (zerlegen, verfahren_zerlegen, zuschlag_zerlegen, nummern_zerlegen))


def inhalt_pruefen(dateiname: str, inhalt: bytes) -> str | None:
    """Fehlertext, wenn der Inhalt nicht zur Art der Begleitdatei passt, sonst None."""
    if zuschlag_zerlegen(dateiname) is not None:
        try:
            daten = json.loads(inhalt)
        except ValueError:
            return "Zuschlag ist kein JSON"
        return None if isinstance(daten, dict) and isinstance(daten.get("awardedSuppliers"), list) else "Zuschlag ohne awardedSuppliers"
    if nummern_zerlegen(dateiname) is not None:
        try:
            daten = json.loads(inhalt)
        except ValueError:
            return "Trefferliste ist kein JSON"
        return None if isinstance(daten, dict) and isinstance(daten.get("notices"), list) else "Trefferliste ohne notices"
    if verfahren_zerlegen(dateiname) is not None:
        return None if b"<html" in inhalt[:4096].lower() else "Verfahrensangaben sind keine HTML-Seite"
    return None if ist_pdf(inhalt) else "Begleitdatei ist kein PDF"


class NichtMehrVorhanden(RuntimeError):
    """Die Bekanntmachung ist auf der Plattform nicht mehr abrufbar (Projektraum 404, zurückgezogen);
    das Nachladen merkt sie als ``weg`` und versucht es nicht erneut."""


def ist_pdf(inhalt: bytes) -> bool:
    return inhalt[:1024].lstrip().startswith(PDF_KOPF)
