# Ortsverzeichnis für die Umkreissuche

`geonames-plz-de.txt` ist die unveränderte Datei `DE.txt` aus
<https://download.geonames.org/export/zip/DE.zip> (abgerufen am 25.11.2026, 23.296 Zeilen,
10.815 Postleitzahlen).

Quelle: [GeoNames](https://www.geonames.org/), Lizenz
[Creative Commons Attribution 4.0](https://creativecommons.org/licenses/by/4.0/). Die Suchseite nennt
GeoNames als Quelle der Ortsdaten.

Spalten (tabgetrennt, UTF-8): Land, PLZ, Ortsname, Bundesland, Bundesland-Kürzel, Regierungsbezirk,
Regierungsbezirk-Schlüssel, Kreis, Kreisschlüssel, Breite, Länge, Genauigkeit. Großkunden-PLZ
(Ortsname ist ein Firmen- oder Behördenname) zählen nur für die PLZ, nicht für die Suche nach
Ortsnamen. Erkannt werden sie am fehlenden Regierungsbezirk-Schlüssel (auch nicht „00“) oder an
leerer Genauigkeit zusammen mit einem Wort wie „Agentur“, „GmbH“ oder „Magistrat“; eine leere
Genauigkeit allein reicht nicht (z. B. Potsdam, Lutherstadt Wittenberg).

Gelesen von `ausschreibungen/geo.py`. Aktualisieren: neue `DE.txt` an diese Stelle legen und danach
`ausschreibungen geo --alle` auf dem Server laufen lassen.

Im GitHub-Export (`scripts/github_export.sh`) fehlt die Datei (2,3 MB, Daten statt Code). Einrichten:

```bash
curl -fsSL -o /tmp/DE.zip https://download.geonames.org/export/zip/DE.zip
unzip -p /tmp/DE.zip DE.txt > config/orte/geonames-plz-de.txt
```
