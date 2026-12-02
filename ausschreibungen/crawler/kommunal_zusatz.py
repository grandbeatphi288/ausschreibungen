"""Textblock-Seiten neben den Listen einer anderen Kennung (Welle 39, 29.11.2026).

Befund der Nachbarseiten (Recherche 29.11.2026): bei vielen angebundenen Stellen steht neben der Liste der Ausschreibungen eine Seite mit
vergebenen Aufträgen, die nur aus Text oder Tabellen besteht. Der Baustein ``kommunal_textbloecke`` liest solche Seiten, aber eine Stelle
steht nur in einer Kennung (ein Host, eine Kette, ein Abstand). Deshalb liest die Kennung der Stelle die Nachbarseite mit: ``ADAPTER``
und Dateiparser der Kennungen in ``kommunal_textbloecke.ZUSATZ`` werden hier um die Seiten erweitert. Rohdatei (``seite.url``,
``schluessel.txt``, ``block.html``) und Parser sind die der Textblöcke, die Quelle ist die Kennung der Stelle.
"""

from __future__ import annotations

import functools
import io
import itertools
import zipfile
from collections.abc import Iterable, Iterator
from datetime import date, datetime

from ausschreibungen.crawler import begleit
from ausschreibungen.crawler import html_hilfen as h
from ausschreibungen.crawler import kommunal_textbloecke as kt
from ausschreibungen.crawler.basis import Modus
from ausschreibungen.model.schema import Bekanntmachung


def ist_textblock(rohdaten: bytes) -> bool:
    """Rohdatei eines Textblocks (``schluessel.txt`` und ``block.html``); die Formate der anderen Kennungen haben beide nicht."""
    if not rohdaten.startswith(b"PK"):
        return False
    try:
        with zipfile.ZipFile(io.BytesIO(rohdaten)) as archiv:
            return {"schluessel.txt", "block.html"} <= set(archiv.namelist())
    except zipfile.BadZipFile:
        return False


def _seiten(kennung: str) -> dict[str, kt.Liste]:
    return {f"{s.basis}{l.pfad}": l for s in kt.ZUSATZ[kennung] for l in s.listen}


def _liste_der_quell_id(kennung: str, qid: str) -> tuple[kt.Stelle, kt.Liste] | None:
    if "#" not in qid or kt.QUELLE_NACH_HOST.get(qid.partition("/")[0]) != kennung:
        return None
    try:
        return kt.zerlegen(qid)
    except LookupError:
        return None  # Eintrag der eigenen Listen (``Liste.zeilen``: Quell-ID auch mit „#“)


@functools.lru_cache(maxsize=None)  # je Adapter eine Klasse, auch wenn die Fabriken mehrfach gelesen werden
def mit_textbloecken(klasse: type) -> type:
    """Adapterklasse, die auch die Textblock-Seiten ihrer Stellen liest."""
    kennung = klasse.kennung
    block = kt.KommunalTextbloeckeAdapter

    class MitTextbloecken(klasse):
        def abschnitte(self) -> Iterable[str | None]:
            return list(dict.fromkeys([*super().abschnitte(), *_seiten(kennung)]))

        def seiten(self, abschnitt: str | None, modus: Modus, seit: date | None) -> Iterator[list[h.Eintrag]]:
            if abschnitt not in _seiten(kennung):
                return super().seiten(abschnitt, modus, seit)
            bloecke = block.seiten(self, abschnitt, modus, seit)
            if abschnitt in super().abschnitte():  # Welle 45 (Dörpen, Malsch): Dateiliste und Textblöcke auf derselben Seite
                return itertools.chain(super().seiten(abschnitt, modus, seit), bloecke)
            return bloecke

        def detail(self, eintrag: h.Eintrag) -> tuple[bytes, str, str]:
            return block.detail(self, eintrag) if "block" in eintrag.daten else super().detail(eintrag)

        def einzel_url(self, qid: str, version: int | None = None) -> str:
            return block.einzel_url(self, qid, version) if _liste_der_quell_id(kennung, qid) else super().einzel_url(qid, version)

        def einzel_laden(self, qid: str, version: int | None = None) -> tuple[bytes, str]:
            return block.einzel_laden(self, qid, version) if _liste_der_quell_id(kennung, qid) else super().einzel_laden(qid, version)

        def begleitdateien(self, inhalt: bytes, qid: str) -> list[bytes]:
            return block.begleitdateien(self, inhalt, qid) if ist_textblock(inhalt) else super().begleitdateien(inhalt, qid)

        def dateiname(self, quell_id: str) -> str:  # cEasy: die eigenen Rohdateien sind HTML
            return f"{begleit.sicher(quell_id)}.zip" if _liste_der_quell_id(kennung, quell_id) else super().dateiname(quell_id)

        def gesamtzahl(self) -> tuple[int, str, int]:
            ids = {e.quell_id for url in self.abschnitte() for seite in self.seiten(url, "full", None) for e in seite}
            return len(ids), f"Einträge der {len(list(self.abschnitte()))} Vergabeseiten (mit Textblock-Seiten)", 0

        @classmethod
        def parse(cls, rohdaten: bytes, abgerufen_am: datetime, quell_url: str, **kwargs) -> Bekanntmachung:
            if ist_textblock(rohdaten):
                return kt.bekanntmachung_aus_zip(rohdaten, abgerufen_am, kwargs.get("veroeffentlicht_am"))
            return super().parse(rohdaten, abgerufen_am, quell_url, **kwargs)

    MitTextbloecken.__name__ = klasse.__name__
    MitTextbloecken.__qualname__ = klasse.__qualname__
    return MitTextbloecken


def adapter_erweitern(adapter: dict[str, type]) -> dict[str, type]:
    return {k: mit_textbloecken(a) if k in kt.ZUSATZ else a for k, a in adapter.items()}


def parser_erweitern(kennung: str, parser):
    """Dateiparser einer Kennung, der auch die Textblock-Rohdateien liest."""
    if kennung not in kt.ZUSATZ:
        return parser

    def mit(rohdaten: bytes, abgerufen_am: datetime, veroeffentlicht_am: datetime | None = None, **weitere) -> Bekanntmachung:
        if ist_textblock(rohdaten):
            return kt.bekanntmachung_aus_zip(rohdaten, abgerufen_am, veroeffentlicht_am)
        return parser(rohdaten, abgerufen_am, veroeffentlicht_am, **weitere)

    return mit
