"""Vergabeunterlagen offener Ausschreibungen laden und auf dem Server ablegen (Nutzerauftrag 1.12.2026).

Ablauf (``ausschreibungen unterlagen lauf`` auf dem Notebook, Timer ``ausschreibungen-unterlagen``):

1. ``auftraege`` läuft auf dem Server und nennt je offenem Verfahren (Angebots- oder, ohne sie, Teilnahmefrist) der Familien
   (evergabe-online, cosinex, NetServer, RIB, service.bund als Verweis, Deutsche eVergabe samt eVergabe Bayern, subreport,
   seit 07.12.2026 Staatsanzeiger eServices „sa“) einen Auftrag, ohne Wiederholung derselben Unterlagen.
2. ``laden`` ruft sie auf dem Notebook ab, eine Kette je Familie, nach Fristende sortiert. Ohne Anmeldung; nichts wird
   ausgepackt oder ausgeführt. Stand je Auftrag in ``state/unterlagen.sqlite``.
3. ``uebergabe`` überträgt, prüft die Hashes, trägt in die Tabelle ``unterlagen`` ein und löscht erst dann lokal.

Messung vorab: docs/versuch-vergabeunterlagen-2026-12-01.md.
"""
