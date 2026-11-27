' Haelt die WSL-Instanz Ubuntu-24.04 nach der Windows-Anmeldung dauerhaft am Laufen (Phase 5,
' GOAL.md Abschnitt 6). Windows beendet die WSL-VM, sobald kein Client mehr offen ist; dann feuert
' der systemd-Timer um 03:00 nicht. Dieses Skript haelt unsichtbar einen Client offen.
'
' Selbstheilend (11.11.2026): Am 10.11.2026 01:05 hat Windows Update WSL 3.0.5.0 installiert und
' dabei alle WSL-Prozesse beendet, auch den Keep-alive; danach fielen die Nachtlaeufe aus. Das
' Skript wartet deshalb auf "wsl.exe ... sleep infinity" und startet es nach jedem Ende (Update,
' wsl --shutdown, Absturz) nach 60 Sekunden neu. Jeder Neustart steht mit Zeitpunkt in
' %LOCALAPPDATA%\wsl-keepalive.log. Laeuft das Skript schon, beendet sich ein zweiter Aufruf.
'
' Installation: Kopie in den Autostart-Ordner des Benutzers (Win+R, shell:startup), siehe
' deploy/wsl/README.md. Beenden: im Task-Manager "Microsoft Windows Based Script Host" (wscript.exe)
' beenden, dann wsl.exe --terminate Ubuntu-24.04; oder Abmelden.
Option Explicit

Const BEFEHL = "wsl.exe -d Ubuntu-24.04 --exec sleep infinity"
Const PAUSE_MS = 60000

Dim shell, fso, wmi, laeufe, logpfad, start, dauer
Set shell = CreateObject("WScript.Shell")
Set fso = CreateObject("Scripting.FileSystemObject")
Set wmi = GetObject("winmgmts:\\.\root\cimv2")

' nur eine Schleife je Anmeldung
Set laeufe = wmi.ExecQuery("SELECT ProcessId FROM Win32_Process WHERE (Name='wscript.exe' OR Name='cscript.exe') AND CommandLine LIKE '%wsl-keepalive.vbs%'")
If laeufe.Count > 1 Then WScript.Quit 0

logpfad = shell.ExpandEnvironmentStrings("%LOCALAPPDATA%") & "\wsl-keepalive.log"

Sub Protokoll(text)
    Dim datei
    On Error Resume Next
    Set datei = fso.OpenTextFile(logpfad, 8, True)
    datei.WriteLine Now() & "  " & text
    datei.Close
    On Error GoTo 0
End Sub

Protokoll "Keep-alive gestartet"
Do
    start = Now()
    shell.Run BEFEHL, 0, True   ' wartet, bis wsl.exe endet
    dauer = DateDiff("s", start, Now())
    Protokoll "wsl.exe beendet nach " & dauer & " s, Neustart in " & (PAUSE_MS / 1000) & " s"
    WScript.Sleep PAUSE_MS
Loop
