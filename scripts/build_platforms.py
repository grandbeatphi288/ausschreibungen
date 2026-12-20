"""Erzeugt docs/platforms.md (Plattform-Inventar, GOAL.md Abschnitt 3).

Quellen (nur lesend):
  Crawler/Plattformrecherche/master.json                 Teil A (Instanzen), B (Auftraggeber-Websites), C (kommunale Seiten)
  Crawler/Plattformrecherche/tendigo-katalog-abgleich.md  Nutzungszahlen (Verweise) je Domain
  docs/platforms-ergaenzungen.yaml                       kuratierte Ergänzungen: Produktfamilien, Aliase,
                                                         Prüfbefunde (Lizenz, robots.txt), Wellen, neue Plattformen, Texte

Aufruf (in WSL, im Projektordner):  uv run python scripts/build_platforms.py
"""

from __future__ import annotations

import json
import re
import sys
from collections import Counter, defaultdict
from datetime import date
from pathlib import Path

import yaml

WURZEL = Path(__file__).resolve().parent.parent
RECHERCHE = WURZEL / "Crawler" / "Plattformrecherche"
ERGAENZUNGEN = WURZEL / "docs" / "platforms-ergaenzungen.yaml"
ZIEL = WURZEL / "docs" / "platforms.md"

LAND_NAMEN = {
    "DE": "DE (bundesweit)", "EU": "EU", "BW": "Baden-Württemberg", "BY": "Bayern", "Bayern": "Bayern",
    "BE": "Berlin", "Berlin": "Berlin", "BB": "Brandenburg", "HB": "Bremen", "HH": "Hamburg",
    "Hessen": "Hessen", "HE": "Hessen", "MV": "Mecklenburg-Vorpommern", "NI": "Niedersachsen",
    "NRW": "Nordrhein-Westfalen", "RLP": "Rheinland-Pfalz", "RP": "Rheinland-Pfalz", "SL": "Saarland",
    "Saarland": "Saarland", "SN": "Sachsen", "Sachsen": "Sachsen", "ST": "Sachsen-Anhalt",
    "SH": "Schleswig-Holstein", "TH": "Thüringen", "BW/SL": "Baden-Württemberg / Saarland",
    "AT": "Österreich", "CH": "Schweiz", "NL": "Niederlande", "LU": "Luxemburg", "BE-Land": "Belgien",
}

TYP_A = {
    "Bund": "zentrale Plattform", "Land": "Landesportal", "Privat": "kommerzielle Plattform",
    "Region": "regionale Plattform", "Kommune": "kommunale Seite", "Sonderauftraggeber": "Auftraggeber-Website",
    "Sektorenauftraggeber": "Auftraggeber-Website", "unbekannt": "Auftraggeber-Website",
}
TYP_B = {"Kommune": "kommunale Seite", "Bund/Land": "Auftraggeber-Website", "Sonderauftraggeber": "Auftraggeber-Website"}
KOMMUNAL_C = ("Gemeinde", "Stadt", "Landkreis", "Kreis", "Verbandsgemeinde", "Samtgemeinde", "Amt", "VG (Amt)",
              "Kreis (Regionalverband)", "Sonstige (Bezirk)", "Stadt/Stadtwerke")

WEBSITE_FAMILIEN = {"Website (keine Plattform)", "unbekannt", "unbekannt (nicht geprüft)", "Amtsblatt/Verlag"}


def lade_quellen():
    master = json.loads((RECHERCHE / "master.json").read_text(encoding="utf-8"))
    erg = yaml.safe_load(ERGAENZUNGEN.read_text(encoding="utf-8"))
    tendigo = {}
    muster = re.compile(r"^\|\s*(\d+)\s*\|\s*([^|]+?)\s*\|\s*([^|]*?)\s*\|\s*([^|]*?)\s*\|\s*([\d.]+)\s*\|\s*([^|]*?)\s*\|\s*([^|]*?)\s*\|")
    for zeile in (RECHERCHE / "tendigo-katalog-abgleich.md").read_text(encoding="utf-8").splitlines():
        m = muster.match(zeile)
        if m:
            tendigo[m.group(2).strip().lower()] = dict(
                rang=int(m.group(1)), typ=m.group(3), land=m.group(4),
                verweise=int(m.group(5).replace(".", "")), status=m.group(6).strip(), notiz=m.group(7).strip(),
            )
    return master, erg, tendigo


def familie_aus_software(sw: str, regeln: list[dict]) -> str:
    for regel in regeln:
        if re.search(regel["muster"], sw, re.IGNORECASE):
            return regel["familie"]
    return "unbekannt"


def kennung_aus_domain(domain: str) -> str:
    k = domain.lower()
    if k.endswith(".de"):
        k = k[:-3]
    k = re.sub(r"[^a-z0-9-]", "-", k.replace(".", "-"))
    k = re.sub(r"-{2,}", "-", k).strip("-")
    if not re.match(r"^[a-z]", k):
        k = "x-" + k
    return k[:63]


def land_name(code: str | None) -> str:
    if not code:
        return "DE (nicht bestimmt)"
    return LAND_NAMEN.get(code, code)


def md(text) -> str:
    """Zellinhalt für Markdown-Tabellen: Pipes und Zeilenumbrüche entschärfen."""
    if text is None or text == "":
        return "–"
    return str(text).replace("|", "\\|").replace("\n", " ").strip()


def baue_eintraege(master, erg, tendigo):
    regeln = erg["familien_regeln"]
    aliase = {a.lower(): z.lower() for a, z in (erg.get("aliase") or {}).items()}
    overrides = {d.lower(): (v or {}) for d, v in (erg.get("plattformen") or {}).items()}
    zugang_default = erg["zugangsart_je_familie"]

    # Tendigo-Verweise auf Master-Domains umlegen (Aliase summieren)
    verweise: dict[str, int] = defaultdict(int)
    tendigo_notizen: dict[str, list[str]] = defaultdict(list)
    for dom, t in tendigo.items():
        ziel = aliase.get(dom, dom)
        verweise[ziel] += t["verweise"]
        if ziel != dom:
            tendigo_notizen[ziel].append(f"{dom} ({t['verweise']:,} Verweise, Alias)".replace(",", "."))

    eintraege = []
    gesehen = set()

    def push(e):
        d = e["domain"]
        if d in gesehen:
            # Recherche führt dieselbe Domain in zwei Teilen (z. B. B und C); der erste Eintrag gewinnt.
            print(f"Hinweis: Domain doppelt in der Recherche, zweiter Eintrag (Teil {e['teil']}) übersprungen: {d}")
            return
        gesehen.add(d)
        o = overrides.get(d, {})
        e["kennung"] = o.get("kennung") or kennung_aus_domain(d)
        e["basis_url"] = o.get("basis_url") or e.get("basis_url") or f"https://{d}/"
        e["familie"] = o.get("familie") or e["familie"]
        e["typ"] = o.get("typ") or e["typ"]
        e["zugangsart"] = o.get("zugangsart") or e.get("zugangsart") or zugang_default.get(e["familie"], "html (vermutet)")
        e["verweise"] = verweise.get(d, 0)
        if "prioritaet" in o:
            e["prioritaet"] = o["prioritaet"]
        e["welle"] = o.get("welle")
        e["status"] = o.get("status") or e.get("status") or "geplant"
        e["freigabe"] = o.get("freigabe") or e.get("freigabe")
        e["lizenz"] = o.get("lizenz") or e.get("lizenz") or "nicht geprüft"
        e["robots"] = o.get("robots") or e.get("robots") or "nicht geprüft"
        e["tagesvolumen"] = o.get("tagesvolumen") or (f"~{max(1, round(e['verweise'] / 365))}/Tag (grob: Tendigo-Verweise/365)" if e["verweise"] else "–")
        e["bekanntmachungsarten"] = o.get("bekanntmachungsarten") or e.get("bekanntmachungsarten")
        notizen = [n for n in [e.get("notiz"), o.get("notiz")] if n]
        if e["verweise"]:
            notizen.append(f"Tendigo: {e['verweise']:,} Verweise".replace(",", "."))
        notizen += tendigo_notizen.get(d, [])
        e["notiz"] = "; ".join(notizen)
        eintraege.append(e)

    # Teil A
    for a in master["A"]:
        d = a["domain"].lower()
        if d == "ted.europa.eu":
            continue  # steht seit 19.12.2026 als „ted“ in den Ergänzungen (Invariante 1: nur Deutschland)
        fam = familie_aus_software(a["sw"], regeln)
        plattform = fam not in WEBSITE_FAMILIEN
        if verweise.get(d, 0) >= 10000:
            prio = 1
        elif plattform and (a["typ"] in ("Bund", "Land", "Privat", "Region") or verweise.get(d, 0) >= 1000):
            prio = 2
        else:
            prio = 3
        notiz = a.get("note") or ""
        if a.get("crawler"):
            notiz = (notiz + "; " if notiz else "") + f"fremdes Crawler-System: {a['crawler']}"
        push(dict(
            teil="A", domain=d, name=a["name"], software=a["sw"], typ=TYP_A.get(a["typ"], "Auftraggeber-Website"),
            land=land_name(a["land"]), familie=fam, prioritaet=prio, quelle=a["q"], notiz=notiz,
            bekanntmachungsarten="alle Arten der Plattform (Ober-/Unterschwelle, Berichtigungen, vergebene Aufträge)" if plattform else "nach Angabe der Seite (nicht geprüft)",
        ))

    # Teil B
    for b in master["B"]:
        d = b["domain"].lower()
        hint = (b.get("hint") or "").strip()
        push(dict(
            teil="B", domain=d, name=f"Auftraggeber-Website {d}" + (f" ({hint})" if hint else ""), software="unbekannt",
            typ=TYP_B.get(b.get("typ"), "Auftraggeber-Website"), land=land_name(None), familie="unbekannt (nicht geprüft)",
            prioritaet=3, quelle=b["q"], notiz="aus Aggregator-Liste, nicht einzeln geprüft",
            bekanntmachungsarten="nicht geprüft",
        ))

    # Teil C
    for c in master["C"]:
        d = c["domain"].lower()
        typ = "kommunale Seite" if c["typ"] in KOMMUNAL_C else "Auftraggeber-Website"
        push(dict(
            teil="C", domain=d, name=c["traeger"], software="Website", typ=typ, land=land_name(c["land"]),
            familie="Website (keine Plattform)", prioritaet=3, quelle="Kommunal-Tabelle", basis_url=c.get("url") or f"https://{d}/",
            notiz=f"Abgabe über: {c.get('abgabe') or '–'}; Beleg: {c.get('beleg') or '–'}",
            bekanntmachungsarten=c.get("was") or "nicht geprüft", zugangsart="html/pdf (vermutet)",
        ))

    # Neu identifizierte Plattformen (Phase 1)
    for n in erg.get("neu") or []:
        d = n["domain"].lower()
        fam = n.get("familie") or familie_aus_software(n.get("software", "unbekannt"), regeln)
        push(dict(
            teil="N", domain=d, name=n["name"], software=n.get("software", "unbekannt"), typ=n["typ"], land=land_name(n.get("land")),
            familie=fam, prioritaet=n["prioritaet"], quelle=n.get("quelle", "R"), notiz=n.get("notiz", ""),
            bekanntmachungsarten=n.get("bekanntmachungsarten", "nicht geprüft"), zugangsart=n.get("zugangsart"),
            basis_url=n.get("basis_url"), lizenz=n.get("lizenz"), robots=n.get("robots"), status=n.get("status"),
            freigabe=n.get("freigabe"),
        ))

    kennungen = Counter(e["kennung"] for e in eintraege)
    doppelt = [k for k, n in kennungen.items() if n > 1]
    if doppelt:
        raise SystemExit(f"Kennungen doppelt: {doppelt}")
    return eintraege


SPALTEN = ["Kennung", "Name", "Basis-URL", "Land/Region", "Typ", "Produktfamilie", "Bekanntmachungsarten",
           "Zugangsart", "Tagesvolumen", "Prio", "Status", "Lizenz / Nutzungsbedingungen", "robots.txt", "Funktionsfähigkeit / Notiz"]


def zeile(e) -> str:
    status = e["status"] + (f" (Welle {e['welle']})" if e.get("welle") is not None else "")
    if e.get("freigabe"):
        status += f"; Freigabe: {e['freigabe']}"
    return "| " + " | ".join(md(x) for x in [
        f"`{e['kennung']}`", e["name"], e["basis_url"], e["land"], e["typ"], e["familie"], e["bekanntmachungsarten"],
        e["zugangsart"], e["tagesvolumen"], e["prioritaet"], status, e["lizenz"], e["robots"], e["notiz"],
    ]) + " |"


def tabelle(eintraege) -> str:
    kopf = "| " + " | ".join(SPALTEN) + " |\n|" + "---|" * len(SPALTEN)
    return kopf + "\n" + "\n".join(zeile(e) for e in eintraege)


def schreibe(eintraege, erg):
    texte = erg["texte"]
    heute = erg.get("stand") or date.today().isoformat()
    prio = Counter(e["prioritaet"] for e in eintraege)
    typen = Counter(e["typ"] for e in eintraege)
    teile = Counter(e["teil"] for e in eintraege)

    # Familienübersicht
    fam_gruppen: dict[str, list] = defaultdict(list)
    for e in eintraege:
        fam_gruppen[e["familie"]].append(e)
    fam_zeilen = []
    for fam, liste in sorted(fam_gruppen.items(), key=lambda kv: (-sum(x["verweise"] for x in kv[1]), -len(kv[1]))):
        summe = sum(x["verweise"] for x in liste)
        top = sorted(liste, key=lambda x: -x["verweise"])[:4]
        beispiele = ", ".join(x["domain"] for x in top)
        wellen = sorted({x["welle"] for x in liste if x.get("welle") is not None})
        fam_zeilen.append("| " + " | ".join(md(x) for x in [
            fam, len(liste), f"{summe:,}".replace(",", "."), beispiele,
            ", ".join(f"Welle {w}" for w in wellen) or "–", erg.get("familien_hinweise", {}).get(fam, ""),
        ]) + " |")
    fam_tabelle = ("| Produktfamilie | Instanzen im Inventar | Tendigo-Verweise (Summe) | Beispiele (nach Nutzung) | Welle | Hinweis |\n"
                   "|---|---|---|---|---|---|\n" + "\n".join(fam_zeilen))

    wellen_alle = [e for e in eintraege if e.get("welle") is not None]
    wellen_alle.sort(key=lambda e: (e["welle"], -e["verweise"]))
    wellen = [e for e in wellen_alle if e["welle"] <= 1]
    vormerkungen = [e for e in wellen_alle if e["welle"] >= 2]

    def abschnitt(titel, liste):
        liste = sorted(liste, key=lambda e: (-e["verweise"], e["domain"]))
        return f"### {titel} ({len(liste)} Einträge)\n\n" + tabelle(liste) + "\n"

    teile_text = (f"Teil A (Plattforminstanzen) {teile['A']}, Teil B (Auftraggeber-Websites aus Aggregatoren) {teile['B']}, "
                  f"Teil C (geprüfte kommunale Seiten) {teile['C']}, neu in Phase 1 identifiziert {teile['N']}")

    out = [f"# Plattform-Inventar\n\nStand: {heute}. Erzeugt von `scripts/build_platforms.py` aus `Crawler/Plattformrecherche/master.json`, "
           f"`tendigo-katalog-abgleich.md` und den kuratierten Ergänzungen in `docs/platforms-ergaenzungen.yaml`. "
           f"**Nicht von Hand bearbeiten**, sondern die YAML-Datei ändern und das Skript neu laufen lassen.\n",
           texte["einleitung"].strip() + "\n",
           "## Zusammenfassung\n",
           f"Gesamt: **{len(eintraege)} Einträge** ({teile_text}). TED steht als `ted` darin, nur für Deutschland (Invariante 1).\n",
           "| Prioritätsstufe | Bedeutung | Einträge |\n|---|---|---|",
           f"| 1 | meistgenutzte deutsche Plattformen (Tendigo ≥ 10.000 Verweise) | {prio[1]} |",
           f"| 2 | weitere deutsche Plattforminstanzen mit bekannter Software | {prio[2]} |",
           f"| 3 | Auftraggeber- und kommunale Seiten | {prio[3]} |",
           f"| 4 | EU-Ausland | {prio[4]} |\n",
           "| Typ | Einträge |\n|---|---|\n" + "\n".join(f"| {t} | {n} |" for t, n in typen.most_common()) + "\n",
           "## Familienübersicht\n", texte["familien"].strip() + "\n", fam_tabelle + "\n",
           "## Welle 0 und Welle 1\n", texte["wellen"].strip() + "\n",
           tabelle(wellen) + "\n",
           "### Vormerkungen für Welle 2\n", texte["vormerkungen"].strip() + "\n",
           tabelle(vormerkungen) + "\n",
           "## Neu identifizierte Plattformen\n", texte["neu"].strip() + "\n",
           tabelle([e for e in eintraege if e["teil"] == "N"]) + "\n",
           "## Vollständiges Inventar\n", texte["inventar"].strip() + "\n",
           abschnitt("Prioritätsstufe 1", [e for e in eintraege if e["prioritaet"] == 1]),
           abschnitt("Prioritätsstufe 2", [e for e in eintraege if e["prioritaet"] == 2]),
           abschnitt("Prioritätsstufe 3", [e for e in eintraege if e["prioritaet"] == 3]),
           abschnitt("Prioritätsstufe 4", [e for e in eintraege if e["prioritaet"] == 4]),
           ]
    ZIEL.write_text("\n".join(out), encoding="utf-8", newline="\n")

    print(f"{ZIEL.relative_to(WURZEL)}: {len(eintraege)} Einträge")
    print("Einträge je Prioritätsstufe: " + ", ".join(f"P{p}={prio[p]}" for p in (1, 2, 3, 4)))
    print("Einträge je Teil: " + ", ".join(f"{t}={n}" for t, n in sorted(teile.items())))
    print("Instanzen je Produktfamilie:")
    for fam, liste in sorted(fam_gruppen.items(), key=lambda kv: -len(kv[1])):
        print(f"  {len(liste):4d}  {fam}")
    print("Wellen: " + ", ".join(f"{e['kennung']} (Welle {e['welle']}, {e.get('freigabe') or 'ohne Freigabe-Angabe'})" for e in wellen_alle))
    print("Freigaben: " + ", ".join(f"{f}={n}" for f, n in sorted(Counter(e.get("freigabe") or "–" for e in eintraege).items())))


def main() -> int:
    master, erg, tendigo = lade_quellen()
    eintraege = baue_eintraege(master, erg, tendigo)
    schreibe(eintraege, erg)
    return 0


if __name__ == "__main__":
    sys.exit(main())
