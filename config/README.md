# Plattform-Konfigurationen

Eine Datei je Plattform: `<kennung>.yaml`. Der Dateiname muss mit dem Feld `kennung`
übereinstimmen. Felder und Prüfregeln stehen in `ausschreibungen/config.py`
(`PlattformKonfiguration`); ein Beispiel liegt unter `tests/fixtures/config/beispiel.yaml`.
Dateien mit führendem `_` werden ignoriert (Vorlagen).

Befund und Freigabe (GOAL.md Abschnitt 1, Entscheidung 8.11.2026): `befund_nutzung`
(frei / eingeschraenkt / verbot / unbekannt), `befund_robots` (erlaubt / teilweise / verbot / keine /
unbekannt), `befund_datum`, `befund_quelle` (URL der Nutzungsbedingungen) und `freigabe`:

- `frei`: keine Einschränkung gefunden, robots.txt wird beachtet.
- `testphase`: Befund spricht gegen den Abruf; in der Testphase wird zur Messung der Fragmentierung
  trotzdem gecrawlt. Pflicht: `rate_limit_sekunden` ≥ 5, Daten bleiben im Heimnetz.
- `keine`: nicht crawlen (Login, Captcha, Bot-Sperre oder vom Nutzer ausgeschlossen).

Ein Verbots-Befund ohne ausdrückliche Freigabe wird beim Laden abgelehnt; `status: welle` oder
`aktiv` verlangt ein `befund_datum` (Invariante 5).

Phase 1 legt die Dateien für Welle 0 und Welle 1 an (plus zwei Vormerkungen für Welle 2). Prüfen mit:

    ausschreibungen config
