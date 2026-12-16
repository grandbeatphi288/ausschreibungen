"""Übergabe der Rohdateien vom Notebook an den Server und Aufräumen bestätigter Dateien
(Phase 5, GOAL.md Abschnitt 6).

Ablauf von ``uebergeben``: Server wecken (``wake-srv --wait``) → Sperrdatei setzen → offene
Rohdateien (``gesehen.uebergeben_am IS NULL``) per rsync nach ``raw/incoming/<kennung>/…``
übertragen, Laufprotokoll als ``raw/incoming/_logs/laeufe.jsonl`` dazu → Empfang per
``sha256sum -c`` auf dem Server prüfen → bestätigte Dateien im Status markieren → Import
anstoßen → Lauf protokollieren → Sperrdatei freigeben, sofern wir sie gesetzt haben.

Idempotenz: Nur offene Dateien werden angeboten; rsync überträgt nach Pfad und Prüfsumme nichts
doppelt. Retry: alles, was nicht bestätigt wurde, bleibt offen und kommt beim nächsten Lauf
wieder dran; nach drei fehlgeschlagenen Übergaben in Folge entsteht eine Warnung. Löschung nur
über ``aufraeumen``: bestätigt, älter als die Vorhaltefrist und auf dem Server im Archiv.

Das Ziel ist ``Benutzer@Host`` (SSH, Wurzel ``/srv/ausschreibungen``) oder ein lokales
Verzeichnis (Tests; dann laufen die Fernbefehle über ``bash -c`` und rsync ohne SSH).
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import shlex
import shutil
import signal
import subprocess
import sys
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

from ausschreibungen import server
from ausschreibungen.crawler.ablage import Ablage
from ausschreibungen.crawler.status import Status
from ausschreibungen.messung import Lastmesser, volumen

VORHALTETAGE_STANDARD = 30
UMGEBUNGSVARIABLE_VORHALTETAGE = "AUSSCHREIBUNGEN_VORHALTETAGE"
PLATZ_WARNSCHWELLE_PROZENT = 80
FEHLSCHLAEGE_BIS_WARNUNG = 3
LOGDATEI = "laeufe.jsonl"
FUNDSTELLENDATEI = "fundstellen.jsonl"
BI_CODES_DATEI = "bi-medien-codes.txt"
AUMASS_AV_DATEI = "aumass-av-bestand.txt"  # crawler/aumass_websuche.AV_DATEI (15.12.2026)

Starter = Callable[..., subprocess.CompletedProcess]


class SyncFehler(Exception):
    """Übergabe abgebrochen; alle nicht bestätigten Dateien bleiben offen."""


class SyncAbbruch(SyncFehler):
    """Von außen beendet (SIGTERM, z. B. Zeitlimit des Dienstes): Sperrdatei freigeben, Lauf abschließen."""


def abbruch_bei_sigterm() -> None:
    """SIGTERM als ``SyncAbbruch`` auslösen, damit ``finally`` die Sperrdatei entfernt und der Lauf im Status
    endet (Befund 12.11.2026: systemd beendete den Dienst nach 4 h, Sperrdatei und Lauf #104 blieben stehen)."""

    def behandeln(signalnummer, _rahmen):
        raise SyncAbbruch(f"von außen beendet (Signal {signalnummer})")

    signal.signal(signal.SIGTERM, behandeln)


@dataclass(frozen=True)
class Ziel:
    adresse: str | None  # Benutzer@Host; None = lokales Verzeichnis (Tests)
    wurzel: str

    @property
    def lokal(self) -> bool:
        return self.adresse is None

    @property
    def incoming(self) -> str:
        return f"{self.wurzel}/raw/incoming"

    @property
    def archiv(self) -> str:
        return f"{self.wurzel}/raw/archive"

    @property
    def sperrdatei(self) -> str:
        return f"{self.wurzel}/.keep-awake"

    def rsync_ziel(self, pfad: str) -> str:
        return f"{pfad}/" if self.lokal else f"{self.adresse}:{pfad}/"

    def fernbefehl(self, skript: str) -> list[str]:
        if self.lokal:
            return ["bash", "-c", skript]
        return server.ssh_befehl(skript, self.adresse)

    def __str__(self) -> str:
        return self.wurzel if self.lokal else f"{self.adresse}:{self.wurzel}"


def ziel_aus(text: str | None) -> Ziel:
    """``Benutzer@Host`` → SSH-Ziel mit Wurzel /srv/ausschreibungen; alles andere ist ein lokales Verzeichnis."""
    text = text or server.ziel()
    if "@" in text and "/" not in text:
        return Ziel(text, server.SERVER_WURZEL)
    return Ziel(None, str(Path(text).expanduser().resolve()))


def _starten(befehl: Sequence[str], eingabe: str | None = None) -> subprocess.CompletedProcess:
    return subprocess.run(list(befehl), input=eingabe, capture_output=True, text=True, check=False)


def datei_hash(pfad: Path) -> str:
    h = hashlib.sha256()
    with pfad.open("rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


@dataclass
class Ergebnis:
    lauf_id: int
    ziel: str
    angeboten: int = 0
    uebertragen_bytes: int = 0
    bestaetigt: int = 0
    fehlgeschlagen: int = 0
    lokal_fehlend: int = 0
    wecken_s: float | None = None
    dauer_s: float = 0.0
    import_rc: int | None = None
    import_ausgabe: str = ""
    validate_rc: int | None = None
    validate_ausgabe: str = ""
    alerts_rc: int | None = None
    platz_notebook_prozent: int | None = None
    platz_server_prozent: int | None = None
    last: dict | None = None  # CPU/RAM des Notebooks während der Übergabe (Phase 12)
    roh_notebook: dict | None = None  # {"bytes", "dateien"} unter raw/ nach der Übergabe (Phase 12)
    fehlermeldung: str | None = None
    warnungen: list[str] = field(default_factory=list)

    @property
    def status(self) -> str:
        if self.fehlermeldung or self.fehlgeschlagen or self.lokal_fehlend:
            return "fehler"
        return "ok"

    def details(self) -> dict:
        return {
            "ziel": self.ziel,
            "uebertragen_bytes": self.uebertragen_bytes,
            "lokal_fehlend": self.lokal_fehlend,
            "wecken_s": self.wecken_s,
            "dauer_s": round(self.dauer_s, 1),
            "import_rc": self.import_rc,
            "import_ausgabe": self.import_ausgabe[-500:],
            "validate_rc": self.validate_rc,
            "alerts_rc": self.alerts_rc,
            "validate_ausgabe": self.validate_ausgabe[-1500:],
            "platz_notebook_prozent": self.platz_notebook_prozent,
            "platz_server_prozent": self.platz_server_prozent,
            "last": self.last,
            "roh_notebook": self.roh_notebook,
            "fehlermeldung": self.fehlermeldung,
            "warnungen": self.warnungen,
        }


# Läuft auf dem Server (oder lokal): Sperrdatei setzen, Zielordner anlegen, Platz melden.
def _vorbereitung_skript(ziel: Ziel) -> str:
    return (
        "set -u\n"
        f"mkdir -p {shlex.quote(ziel.incoming)}/_logs {shlex.quote(ziel.archiv)} || exit 3\n"
        f"if [ -e {shlex.quote(ziel.sperrdatei)} ]; then echo SPERRE=vorhanden; else touch {shlex.quote(ziel.sperrdatei)} && echo SPERRE=gesetzt; fi\n"
        f"echo PLATZ=$(df -P {shlex.quote(ziel.wurzel)} | awk 'NR==2 {{sub(\"%\",\"\",$5); print $5}}')\n"
    )


def _pruef_skript(ziel: Ziel) -> str:
    # sha256sum liest "hash  pfad"-Zeilen von stdin und meldet je Datei "pfad: OK" bzw. "FAILED".
    return f"cd {shlex.quote(ziel.incoming)} && sha256sum -c --strict -"


def _import_befehl() -> str:
    return f"docker compose -f {server.COMPOSE_DATEI} exec -T app ausschreibungen import"


def _validate_befehl() -> str:
    # Täglicher Validierungslauf nach dem Import (GOAL.md Abschnitt 8, Phase 7).
    return f"docker compose -f {server.COMPOSE_DATEI} exec -T app ausschreibungen validate"


def _alerts_befehl() -> str:
    # Warnungsprüfung nach Import und Validierung (GOAL.md Abschnitt 11, Phase 11): übernimmt dabei
    # das eben übertragene Laufprotokoll des Notebooks.
    return f"docker compose -f {server.COMPOSE_DATEI} exec -T app ausschreibungen alerts"


def _bi_codes_befehl() -> str:
    # B_I-Kennungen im Bestand für den nächsten Crawl (1.12.2026, crawler/bi_medien.py)
    return f"docker compose -f {server.COMPOSE_DATEI} exec -T app ausschreibungen bi-codes"


def _aumass_av_befehl() -> str:
    # AV-Nummern, die doe und service-bund schon führen: Reihenfolge der Detailseiten von aumass-websuche (15.12.2026)
    return f"docker compose -f {server.COMPOSE_DATEI} exec -T app ausschreibungen aumass-av"


def _archiv_skript(ziel: Ziel) -> str:
    # Gibt die Pfade (stdin, einer je Zeile) aus, die im Archiv des Servers als Datei vorliegen.
    return f"cd {shlex.quote(ziel.archiv)} && while IFS= read -r p; do [ -f \"$p\" ] && printf '%s\\n' \"$p\"; done; true"


def platz_prozent(pfad: Path) -> int:
    belegung = shutil.disk_usage(pfad)
    return round(100 * (belegung.total - belegung.free) / belegung.total) if belegung.total else 0


def uebergeben(
    status: Status,
    ablage: Ablage,
    ziel: Ziel,
    *,
    wecken: bool = True,
    importieren: bool = True,
    modus: str = "manuell",
    starten: Starter = _starten,
    wecker: Callable[[], int] = server.wecken,
    melden: Callable[[str], None] = lambda _: None,
) -> Ergebnis:
    beginn = time.monotonic()
    lauf_id = status.lauf_beginnen("sync", None, modus)
    ergebnis = Ergebnis(lauf_id=lauf_id, ziel=str(ziel))
    sperre_von_uns = False
    messer = Lastmesser().__enter__()

    # 1. Offene Dateien lokal prüfen (vorhanden, Hash unverändert; Invariante 6).
    offen = status.offene_uebergaben()
    ergebnis.angeboten = len(offen)
    dateien: list[tuple[str, str]] = []  # (pfad relativ zu raw/, sha256)
    for eintrag in offen:
        pfad = ablage.raw / eintrag.pfad
        if not pfad.is_file():
            ergebnis.lokal_fehlend += 1
            melden(f"  fehlt lokal: {eintrag.pfad}")
            continue
        hash_wert = datei_hash(pfad)
        if hash_wert != eintrag.inhalts_hash:
            ergebnis.lokal_fehlend += 1
            melden(f"  Hash weicht vom Status ab, nicht übertragen: {eintrag.pfad}")
            continue
        dateien.append((eintrag.pfad, hash_wert))
        ergebnis.uebertragen_bytes += pfad.stat().st_size
    melden(f"{len(dateien)} offene Rohdatei(en), {ergebnis.uebertragen_bytes / 1e6:.1f} MB, Ziel {ziel}")

    # 2. Laufprotokoll exportieren (geht immer mit, auch ohne neue Rohdateien).
    logdatei = ablage.logs / LOGDATEI
    with logdatei.open("w", encoding="utf-8") as f:
        for zeile in status.laeufe_export():
            f.write(json.dumps(zeile, ensure_ascii=False) + "\n")
    # Fundstellen der Spiegel (12.11.2026): vollständig bei jeder Übergabe, der Server übernimmt sie neu
    fundstellendatei = ablage.logs / FUNDSTELLENDATEI
    with fundstellendatei.open("w", encoding="utf-8") as f:
        for zeile in status.fundstellen_export():
            f.write(json.dumps(zeile, ensure_ascii=False) + "\n")

    ergebnis.platz_notebook_prozent = platz_prozent(ablage.wurzel)

    try:
        # 3. Server wecken.
        if wecken and not ziel.lokal:
            melden("Server wecken …")
            t0 = time.monotonic()
            if wecker() != 0:
                raise SyncFehler("Server nicht geweckt (wake-srv --wait fehlgeschlagen)")
            ergebnis.wecken_s = round(time.monotonic() - t0, 1)
            melden(f"Server erreichbar nach {ergebnis.wecken_s} s")

        # 4. Sperrdatei, Zielordner, Platz.
        vorbereitung = starten(ziel.fernbefehl(_vorbereitung_skript(ziel)))
        if vorbereitung.returncode != 0:
            raise SyncFehler(f"{ziel} nicht erreichbar oder nicht beschreibbar (rc={vorbereitung.returncode}): {(vorbereitung.stderr or '').strip()[:300]}")
        for zeile in (vorbereitung.stdout or "").splitlines():
            if zeile.startswith("SPERRE="):
                sperre_von_uns = zeile == "SPERRE=gesetzt"
            elif zeile.startswith("PLATZ=") and zeile[6:].isdigit():
                ergebnis.platz_server_prozent = int(zeile[6:])
        melden(f"Sperrdatei {'gesetzt' if sperre_von_uns else 'war bereits gesetzt'}")

        # 5. Übertragen: Rohdateien (Liste relativ zu raw/) und das Laufprotokoll.
        bestaetigt: set[str] = set()
        if dateien:
            liste = ablage.state / "sync-liste.txt"
            liste.write_text("".join(f"{pfad}\n" for pfad, _ in dateien), encoding="utf-8")
            rsync = starten(["rsync", "-a", "--files-from", str(liste), f"{ablage.raw}/", ziel.rsync_ziel(ziel.incoming)])
            if rsync.returncode != 0:
                raise SyncFehler(f"rsync Rohdateien rc={rsync.returncode}: {(rsync.stderr or '').strip()[:300]}")
            # 6. Empfang prüfen: Hash jeder Datei auf dem Server.
            pruefung = starten(ziel.fernbefehl(_pruef_skript(ziel)), "".join(f"{h}  {p}\n" for p, h in dateien))
            for zeile in (pruefung.stdout or "").splitlines():
                if zeile.endswith(": OK"):
                    bestaetigt.add(zeile[: -len(": OK")])
            fehlgeschlagen = [p for p, _ in dateien if p not in bestaetigt]
            ergebnis.fehlgeschlagen = len(fehlgeschlagen)
            for p in fehlgeschlagen[:10]:
                melden(f"  Hash-Prüfung fehlgeschlagen oder Datei nicht angekommen: {p}")
            ergebnis.bestaetigt = status.uebergabe_bestaetigen(sorted(bestaetigt))
            melden(f"Hash-Prüfung: {ergebnis.bestaetigt} bestätigt, {ergebnis.fehlgeschlagen} offen geblieben")
        rsync_log = starten(["rsync", "-a", str(logdatei), str(fundstellendatei), ziel.rsync_ziel(f"{ziel.incoming}/_logs")])
        if rsync_log.returncode != 0:
            ergebnis.warnungen.append(f"Laufprotokoll nicht übertragen (rc={rsync_log.returncode})")

        # 7. Import anstoßen (Phase 6 liefert den Befehl; bis dahin meldet der Server Exit 2).
        if importieren and not ziel.lokal:
            imp = starten(ziel.fernbefehl(_import_befehl()))
            ergebnis.import_rc = imp.returncode
            ergebnis.import_ausgabe = ((imp.stdout or "") + (imp.stderr or "")).strip()
            letzte = ergebnis.import_ausgabe.splitlines()[-1] if ergebnis.import_ausgabe else ""
            melden(f"Import angestoßen: Exit {imp.returncode}{' – ' + letzte[:160] if letzte else ''}")
            if imp.returncode != 0:
                ergebnis.warnungen.append(f"Import auf dem Server Exit {imp.returncode}")
            # 7b. Validierung nach dem Import (Phase 7): Golden-Sets, Vollständigkeit, Füllgrad.
            val = starten(ziel.fernbefehl(_validate_befehl()))
            ergebnis.validate_rc = val.returncode
            ergebnis.validate_ausgabe = ((val.stdout or "") + (val.stderr or "")).strip()
            for zeile in ergebnis.validate_ausgabe.splitlines():
                if any(marke in zeile for marke in ("Validierung #", "Trefferquote", "Schwelle", "Gesamtzahl")):
                    melden(f"  {zeile[:220]}")
            melden(f"Validierung angestoßen: Exit {val.returncode}")
            if val.returncode != 0:
                ergebnis.warnungen.append(f"Validierung auf dem Server Exit {val.returncode}")
            # 7b2. Kennungen auf bi-medien.de, die andere Quellen nennen; scheitert das, bleibt die Datei der letzten Nacht
            bi = starten(ziel.fernbefehl(_bi_codes_befehl()))
            kennungen = sorted({z.strip() for z in (bi.stdout or "").splitlines() if re.fullmatch(r"D4\d{8}", z.strip())})
            if bi.returncode == 0 and kennungen:
                (ablage.state / BI_CODES_DATEI).write_text("".join(f"{k}\n" for k in kennungen), encoding="utf-8")
                melden(f"Kennungen bi-medien.de: {len(kennungen)}")
            # 7c. Warnungsprüfung (Phase 11); Exit 1 = neue Warnungen, siehe /dashboard
            alerts = starten(ziel.fernbefehl(_alerts_befehl()))
            ergebnis.alerts_rc = alerts.returncode
            for zeile in ((alerts.stdout or "") + (alerts.stderr or "")).splitlines():
                if zeile.startswith(("Warnungen:", "  [warnung]")):
                    melden(f"  {zeile[:220]}")
            if alerts.returncode not in (0, 1):
                ergebnis.warnungen.append(f"Warnungsprüfung auf dem Server Exit {alerts.returncode}")
            # 7d. AV-Nummern von aumass im Bestand anderer Quellen (15.12.2026); scheitert das, bleibt die Datei der letzten Nacht
            av = starten(ziel.fernbefehl(_aumass_av_befehl()))
            nummern = sorted({z.strip() for z in (av.stdout or "").splitlines() if re.fullmatch(r"AV[0-9A-F]{6}(?:-[A-Z]{1,3})?", z.strip())})
            if av.returncode == 0 and nummern:
                (ablage.state / AUMASS_AV_DATEI).write_text("".join(f"{n}\n" for n in nummern), encoding="utf-8")
                melden(f"AV-Nummern aumass im Bestand anderer Quellen: {len(nummern)}")
    except SyncFehler as fehler:
        ergebnis.fehlermeldung = str(fehler)
        melden(f"Abbruch: {fehler}")
    finally:
        if sperre_von_uns:
            freigabe = starten(ziel.fernbefehl(f"rm -f {shlex.quote(ziel.sperrdatei)}"))
            melden("Sperrdatei entfernt" if freigabe.returncode == 0 else "Sperrdatei konnte nicht entfernt werden!")
            if freigabe.returncode != 0:
                ergebnis.warnungen.append("Sperrdatei nicht entfernt")
        ergebnis.dauer_s = time.monotonic() - beginn
        messer.__exit__(None, None, None)
        ergebnis.last = messer.ergebnis()
        ergebnis.roh_notebook = volumen(ablage.raw)
        # 8. Platzwarnungen und Protokoll.
        for ort, prozent in (("Notebook", ergebnis.platz_notebook_prozent), ("Server", ergebnis.platz_server_prozent)):
            if prozent is not None and prozent >= PLATZ_WARNSCHWELLE_PROZENT:
                text = f"Platz {ort}: {prozent} % belegt (Schwelle {PLATZ_WARNSCHWELLE_PROZENT} %)"
                ergebnis.warnungen.append(text)
                status.warnung_eintragen("platz", text)
        status.lauf_beenden(lauf_id, ergebnis.status, ergebnis.angeboten, ergebnis.bestaetigt, 0, ergebnis.fehlgeschlagen + ergebnis.lokal_fehlend, details=ergebnis.details())
        letzte = status.laeufe(limit=FEHLSCHLAEGE_BIS_WARNUNG, art="sync")
        if len(letzte) >= FEHLSCHLAEGE_BIS_WARNUNG and all(l.status == "fehler" for l in letzte):
            text = f"Übergabe {FEHLSCHLAEGE_BIS_WARNUNG}-mal in Folge fehlgeschlagen (zuletzt Lauf #{lauf_id}: {ergebnis.fehlermeldung or 'Hash-Prüfung'})"
            ergebnis.warnungen.append(text)
            status.warnung_eintragen("uebergabe", text)
        for warnung in ergebnis.warnungen:
            melden(f"WARNUNG: {warnung}")
    return ergebnis


@dataclass
class AufraeumErgebnis:
    lauf_id: int
    kandidaten: int = 0
    im_archiv: int = 0
    geloescht: int = 0
    probelauf: bool = False
    fehlermeldung: str | None = None


def vorhaltetage(wert: int | None = None) -> int:
    if wert is not None:
        return wert
    aus_umgebung = os.environ.get(UMGEBUNGSVARIABLE_VORHALTETAGE)
    return int(aus_umgebung) if aus_umgebung and aus_umgebung.isdigit() else VORHALTETAGE_STANDARD


def aufraeumen(
    status: Status,
    ablage: Ablage,
    ziel: Ziel,
    *,
    tage: int | None = None,
    probelauf: bool = False,
    starten: Starter = _starten,
    melden: Callable[[str], None] = lambda _: None,
    wecker: Callable[[], int] | None = None,
) -> AufraeumErgebnis:
    """Löscht Rohdateien vom Notebook, die bestätigt, älter als die Vorhaltefrist und im Archiv des
    Servers vorhanden sind (GOAL.md Abschnitt 6, Invariante 7). Nie etwas anderes.

    ``wecker`` (Befund 16.12.2026): weckt den Server vor der Archivprüfung, aber nur, wenn es Kandidaten gibt. Seit 13.12.
    (erste Rohdateien älter als 30 Tage) scheiterte die Archivprüfung jede Nacht mit „ssh: … Connection timed out“: Der
    Nachtlauf rief ``cleanup --no-wake`` gut zehn Minuten nach der Übergabe auf, der Server hatte sich nach dem Entfernen
    der Sperrdatei schon abgeschaltet (13.12. 42.506, 14.12. 54.362, 15.12. 64.841 Kandidaten, nichts gelöscht)."""
    tage = vorhaltetage(tage)
    lauf_id = status.lauf_beginnen("cleanup", None, f"{tage} Tage{' (Probelauf)' if probelauf else ''}")
    ergebnis = AufraeumErgebnis(lauf_id=lauf_id, probelauf=probelauf)
    kandidaten = [z for z in status.bestaetigt_vor(tage) if (ablage.raw / z.pfad).is_file()]
    ergebnis.kandidaten = len(kandidaten)
    melden(f"{len(kandidaten)} bestätigte Rohdatei(en) älter als {tage} Tage")
    try:
        if kandidaten and wecker is not None:
            melden("Server wecken …")
            t0 = time.monotonic()
            if wecker() != 0:
                raise SyncFehler("Server nicht geweckt (wake-srv --wait fehlgeschlagen), nichts gelöscht")
            melden(f"Server erreichbar nach {time.monotonic() - t0:.1f} s")
        if kandidaten:
            antwort = starten(ziel.fernbefehl(_archiv_skript(ziel)), "".join(f"{z.pfad}\n" for z in kandidaten))
            if antwort.returncode != 0:
                raise SyncFehler(f"Archivprüfung auf {ziel} fehlgeschlagen (rc={antwort.returncode}): {(antwort.stderr or '').strip()[:300]}")
            im_archiv = {zeile.strip() for zeile in (antwort.stdout or "").splitlines() if zeile.strip()}
            ergebnis.im_archiv = len(im_archiv)
            zu_loeschen = [z.pfad for z in kandidaten if z.pfad in im_archiv]
            for pfad in zu_loeschen:
                melden(f"  {'würde löschen' if probelauf else 'lösche'}: {pfad}")
                if not probelauf:
                    (ablage.raw / pfad).unlink()
            if not probelauf:
                ergebnis.geloescht = status.geloescht_markieren(zu_loeschen)
            melden(f"{len(im_archiv)} im Server-Archiv, {ergebnis.geloescht} gelöscht, {len(kandidaten) - len(im_archiv)} bleiben (noch nicht archiviert)")
    except SyncFehler as fehler:
        ergebnis.fehlermeldung = str(fehler)
        melden(f"Abbruch: {fehler}")
    finally:
        status.lauf_beenden(
            lauf_id,
            "fehler" if ergebnis.fehlermeldung else "ok",
            ergebnis.kandidaten,
            0,
            ergebnis.geloescht,
            1 if ergebnis.fehlermeldung else 0,
            details={"tage": tage, "im_archiv": ergebnis.im_archiv, "probelauf": probelauf, "fehlermeldung": ergebnis.fehlermeldung},
        )
    return ergebnis


def zusammenfassung(ergebnis: Ergebnis) -> str:
    teile = [f"Übergabe #{ergebnis.lauf_id} {ergebnis.status}: {ergebnis.angeboten} angeboten, {ergebnis.bestaetigt} bestätigt"]
    if ergebnis.fehlgeschlagen or ergebnis.lokal_fehlend:
        teile.append(f"{ergebnis.fehlgeschlagen + ergebnis.lokal_fehlend} offen geblieben")
    teile.append(f"{ergebnis.uebertragen_bytes / 1e6:.1f} MB")
    if ergebnis.wecken_s is not None:
        teile.append(f"Wecken {ergebnis.wecken_s:.0f} s")
    teile.append(f"Dauer {ergebnis.dauer_s:.0f} s")
    if ergebnis.import_rc is not None:
        teile.append(f"Import Exit {ergebnis.import_rc}")
    if ergebnis.validate_rc is not None:
        teile.append(f"Validierung Exit {ergebnis.validate_rc}")
    if ergebnis.fehlermeldung:
        teile.append(ergebnis.fehlermeldung)
    return ", ".join(teile)


def protokollieren(ablage: Ablage, text: str) -> None:
    """Eine Zeile je Lauf in logs/sync.log (zusätzlich zur Status-Datenbank)."""
    with (ablage.logs / "sync.log").open("a", encoding="utf-8") as f:
        f.write(f"{datetime.now(timezone.utc).isoformat(timespec='seconds')} {text}\n")


if __name__ == "__main__":  # pragma: no cover
    sys.exit("Aufruf über: ausschreibungen sync")
