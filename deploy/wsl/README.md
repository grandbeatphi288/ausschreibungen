# Zeitplan auf dem Notebook (WSL)

Täglich um 19:00 (seit 03.12.2026, vorher 03:00) ruft das Notebook alle crawlbaren Plattformen ab, übergibt die
Rohdateien an srv-main und räumt bestätigte Rohdateien nach der Vorhaltefrist auf (GOAL.md Abschnitt 6). Danach lädt
der Unterlagen-Lauf die Vergabeunterlagen bis 09:00 und übergibt sie; gegen 10:00 ist alles fertig.

Zeitplan (Nutzer 03.12.2026: nacheinander, bis etwa 10:00 fertig):

| Zeit | Lauf |
|---|---|
| 19:00 – etwa 01:00 | Nachtlauf: Crawl (Fenster 4 h), Übergabe, Import, Validierung; hält `nachtlauf.lock` |
| 19:05 | Unterlagen-Timer; `scripts/unterlagen.sh` wartet auf `nachtlauf.lock` |
| etwa 01:00 – 09:00 | Unterlagen laden (`UNTERLAGEN_LADEN_BIS`, Standard 09:00) |
| 09:00 – etwa 09:45 | Übergabe der Unterlagen (hält `nachtlauf.lock`) |

Nacheinander statt parallel: Beide Läufe fragen dieselben Plattformen ab (der Mindestabstand je Host gilt nur je
Prozess), WSL hat 2 Kerne und knapp 3 GB, und der Import auf dem Server geht nur einzeln. Einspielen (Deploy) nur,
wenn `nachtlauf.lock` frei ist, also nicht zwischen 18:30 und etwa 01:00 und nicht während der Übergabe am Morgen.

| Datei | Zweck |
|---|---|
| `ausschreibungen-nacht.service` | oneshot-Dienst, führt `scripts/nachtlauf.sh` als Projektbenutzer aus (Platzhalter `@USER@`, `@HOME@`, `@PROJEKT@`) |
| `ausschreibungen-nacht.timer` | `OnCalendar=*-*-* 19:00:00`, `Persistent=true` (verpasster Lauf wird nachgeholt, sobald WSL wieder läuft) |
| `ausschreibungen-unterlagen.service` / `.timer` | `scripts/unterlagen.sh` um 19:05, wartet auf den Nachtlauf, lädt bis 09:00; `Persistent=false` |
| `install-timer.sh` | kopiert beide Units mit ersetzten Platzhaltern nach `/etc/systemd/system`, `daemon-reload`, `enable --now`; `--remove` entfernt sie |
| `wsl-keepalive.vbs` | hält die WSL-Instanz nach der Windows-Anmeldung am Laufen (unsichtbares `wsl.exe --exec sleep infinity`) und startet es nach jedem Ende nach 60 s neu; gehört in den Autostart-Ordner |

Einrichten in WSL im Projektordner:

```bash
bash deploy/wsl/install-timer.sh
```

Keep-alive in Windows (einmalig, PowerShell, im Projektordner): kopiert das Skript in den
Autostart-Ordner und startet es sofort. Dasselbe nach jeder Änderung am Skript; ein schon laufender
Keep-alive bleibt, der neue beendet sich dann sofort (nur eine Schleife je Anmeldung) – nach dem
Kopieren deshalb einmal ab- und wieder anmelden, damit die neue Fassung läuft.

```powershell
Copy-Item deploy\wsl\wsl-keepalive.vbs "$env:APPDATA\Microsoft\Windows\Start Menu\Programs\Startup\"; wscript "$env:APPDATA\Microsoft\Windows\Start Menu\Programs\Startup\wsl-keepalive.vbs"
```

Warum: Ohne offenen Client beendet Windows die WSL-VM nach kurzer Leerlaufzeit (am 9.11.2026
beobachtet: Uptime 0,0 h beim ersten Aufruf des Tages), und mit ihr systemd samt Timer. Der
Keep-alive hält einen Client offen, solange der Benutzer angemeldet ist.

Selbstheilung (11.11.2026): Am 10.11.2026 01:05 installierte Windows Update WSL 3.0.5.0; der
Restart Manager beendete dabei alle WSL-Prozesse samt Keep-alive und konnte sie nicht neu starten.
Bis zur nächsten Anmeldung fielen die Nachtläufe aus (systemd holte sie beim nächsten WSL-Start nach,
das Herunterfahren der Instanz beendete sie nach rund 25 s). Das Skript wartet deshalb auf
`wsl.exe` und startet es nach jedem Ende neu; jedes Ende steht mit Zeitpunkt in
`%LOCALAPPDATA%\wsl-keepalive.log`. Ein verpasster 19:00-Lauf wird über `Persistent=true` nachgeholt.

Hinweis „Das NAT-Netzwerk von WSL (172.17.x.x/20) steht im Konflikt mit dem Standardnetzwerk von
Docker“: Seit WSL 3.0.5.0 warnt WSL, wenn das zufällig gewählte interne Netz im Bereich 172.17.0.0/16
liegt, den Docker standardmäßig nutzt. Auf dem Notebook ist kein Docker installiert; der Hinweis ist
harmlos und verschwindet, sobald WSL beim nächsten Start ein anderes Netz wählt (11.11.2026 nach der
Neuanmeldung: 172.27.192.0/20).

Das Notebook darf zwischen
19:00 und 10:00 nicht im Ruhezustand sein (Windows-Energieoptionen, Netzbetrieb: „Energie sparen nach“ auf
„Nie“).

Prüfen:

```bash
systemctl list-timers ausschreibungen-nacht.timer
```

```bash
sudo systemctl start ausschreibungen-nacht.service   # Nachtlauf sofort ausführen (weckt den Server)
```

Protokolle: `~/daten/logs/nachtlauf-<Datum>.log` (Gesamtlauf), `~/daten/logs/sync.log` (eine
Zeile je Übergabe), Laufprotokoll in `~/daten/state/crawler.sqlite` (`ausschreibungen status`).

Die Plattformen laufen parallel, je Host eine Kette (`ausschreibungen config --crawlbar --gruppen`
zeigt die Ketten). Jede Zeile im Gesamtprotokoll beginnt mit `[<kennung>]`; nur eine Plattform
ansehen:

```bash
grep '^\[dtvp\]' ~/daten/logs/nachtlauf-$(date +%F).log | tail
```

Höchstzahl gleichzeitiger Ketten: Umgebungsvariable `NACHTLAUF_PARALLEL` (Standard 12), z. B. per
`sudo systemctl edit ausschreibungen-nacht.service` mit `Environment=NACHTLAUF_PARALLEL=6`.
Zeitbudget je Crawl `NACHTLAUF_CRAWL_MINUTEN` (Standard 180) und je PDF-Nachladen
`NACHTLAUF_NACHLADEN_MINUTEN` (Standard 60), dazu das Zeitfenster der ganzen Nacht
`NACHTLAUF_FENSTER_MINUTEN` (Standard 240): ein Rückstand wird über mehrere Nächte abgearbeitet, die
Übergabe läuft trotzdem (der Dienst selbst endet spätestens nach 8 Stunden). Die Startreihenfolge der
Ketten rotiert täglich (`NACHTLAUF_ROTATION=0` schaltet das ab).

12.11.2026: Der erste Lauf mit 45 Plattformen endete nach 4 Stunden im Zeitlimit des Dienstes. Der Crawl
war um 05:32 fertig, der Import auf dem Server dauerte 9 min. Die Validierung brauchte aber 76 min, weil
sie nacheinander lief und vier RLP-Plattformen in einer robots.txt-Weiterleitungsschleife hingen. Seitdem
gilt:

- Die Validierung prüft je Host parallel.
- Die robots.txt-Schleife ist behoben.
- Das Limit liegt bei 8 h, das Fenster bei 4 h, das Crawl-Budget bei 180 min.
- Ein SIGTERM beendet die Übergabe geordnet: Die Sperrdatei wird freigegeben, der Lauf wird
  abgeschlossen.
- Die Ausgabe ist ungepuffert (`PYTHONUNBUFFERED=1`).

Bei cosinex-Plattformen (`ausschreibungen config --crawlbar --verfahrensangaben`) folgt in der Kette nach
dem PDF-Nachladen `verfahren-nachladen` mit demselben Zeitbudget. Es lädt die Seite „Verfahrensangaben“ für
den Bestand nach; neue Bekanntmachungen bringt der Crawl mit.

Nach einer Änderung an `ausschreibungen-nacht.service` `bash deploy/wsl/install-timer.sh` erneut ausführen.
