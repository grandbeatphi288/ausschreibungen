"""Welche Texte gibt es auf welchen Plattformen? (Testphase, 12.11.2026)

Ein „Text“ ist eine Ausschreibung über Plattformen hinweg:

* Bekanntmachungen derselben Dubletten-Gruppe (``gruppen.py``: Referenznummer + Auftraggeber oder
  Titel + Frist + Auftraggeber) sind ein Text, auch wenn sie auf verschiedenen Plattformen geladen wurden.
* Eine Bekanntmachung ohne Gruppe ist ein Text für sich.
* Eine Fundstelle (``fundstelle``) heißt: Die Plattform listet den Text, geladen ist er unter
  ``bekannt_bei`` (Spiegelgruppe); sie zählt für die Plattform mit, ohne eigenen Datensatz.

``auswerten`` liefert je Plattform die Zahl der Texte, davon nur dort vorhanden, und mit welchen
Plattformen sie wie viele teilt. Grundlage für den Machbarkeitsbericht am Ende der Testphase.
"""

from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import dataclass, field

from sqlalchemy import select
from sqlalchemy.orm import Session

from ausschreibungen.model.tabellen import BekanntmachungZeile, FundstelleZeile


@dataclass
class Plattformvergleich:
    quelle: str
    texte: int = 0
    eigene: int = 0  # mit eigenem Datensatz
    fundstellen: int = 0  # nur als Fundstelle (Spiegelgruppe)
    nur_hier: int = 0
    geteilt: Counter = field(default_factory=Counter)  # andere Plattform → gemeinsame Texte


def auswerten(sitzung: Session) -> dict[str, Plattformvergleich]:
    # je Bekanntmachung (alle Versionen) der Text: die Gruppe einer Version, sonst sie selbst
    text_von: dict[tuple[str, str], object] = {}
    for quelle, quell_id, gruppe_id in sitzung.execute(select(BekanntmachungZeile.quelle, BekanntmachungZeile.quell_id, BekanntmachungZeile.gruppe_id)):
        if gruppe_id is not None:
            text_von[(quelle, quell_id)] = gruppe_id
        else:
            text_von.setdefault((quelle, quell_id), ("einzeln", quelle, quell_id))
    orte: dict[object, set[str]] = defaultdict(set)
    eigen: dict[str, set] = defaultdict(set)
    for (quelle, _), text in text_von.items():
        orte[text].add(quelle)
        eigen[quelle].add(text)
    fund: dict[str, set] = defaultdict(set)
    for quelle, quell_id, bekannt_bei in sitzung.execute(select(FundstelleZeile.quelle, FundstelleZeile.quell_id, FundstelleZeile.bekannt_bei)):
        text = text_von.get((bekannt_bei, quell_id), ("einzeln", bekannt_bei, quell_id))
        orte[text].add(quelle)
        orte[text].add(bekannt_bei)
        fund[quelle].add(text)
    ergebnis: dict[str, Plattformvergleich] = {}
    for quelle in sorted(set(eigen) | set(fund)):
        texte = eigen[quelle] | fund[quelle]
        v = Plattformvergleich(quelle=quelle, texte=len(texte), eigene=len(eigen[quelle]), fundstellen=len(fund[quelle] - eigen[quelle]))
        for text in texte:
            andere = orte[text] - {quelle}
            if not andere:
                v.nur_hier += 1
            v.geteilt.update(andere)
        ergebnis[quelle] = v
    return ergebnis


def _tsd(zahl: int) -> str:
    return f"{zahl:,}".replace(",", ".")


def bericht(vergleich: dict[str, Plattformvergleich], partner: int = 5) -> list[str]:
    zeilen = [f"Texte je Plattform ({len(vergleich)} Plattformen; Text = Dubletten-Gruppe, sonst Einzelbekanntmachung; Fundstellen der Spiegel zählen mit)"]
    for v in sorted(vergleich.values(), key=lambda v: -v.texte):
        anteil = f"{100 * v.nur_hier / v.texte:.0f} %" if v.texte else "–"
        teile = ", ".join(f"{q} {_tsd(n)}" for q, n in v.geteilt.most_common(partner)) or "keine"
        fund = f", davon {_tsd(v.fundstellen)} nur als Fundstelle" if v.fundstellen else ""
        zeilen.append(f"  {v.quelle:34} {_tsd(v.texte):>8} Texte{fund}; nur hier {_tsd(v.nur_hier)} ({anteil}); geteilt mit: {teile}")
    return zeilen
