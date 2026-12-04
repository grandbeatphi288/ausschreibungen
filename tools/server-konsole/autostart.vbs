' Startet die Server-Konsole (http://localhost:8765/) unsichtbar und ohne Browserfenster und haelt
' sie am Laufen: endet sie (Fehler, Netzwechsel, Ruhezustand), startet sie nach 30 Sekunden neu.
' Jeder Neustart steht mit Zeitpunkt in %LOCALAPPDATA%\server-konsole.log. Laeuft das Skript schon,
' beendet sich ein zweiter Aufruf. Unabhaengig von Claude-Sitzungen und Fenstern.
'
' Installation (04.12.2026): Verknuepfung "Server-Konsole" im Autostart-Ordner (Win+R, shell:startup)
' auf wscript.exe mit diesem Skript. Beenden: im Task-Manager den "Microsoft Windows Based Script
' Host" mit autostart.vbs beenden, danach die PowerShell mit server-konsole.ps1; oder Abmelden.
Option Explicit

Const PAUSE_MS = 30000

Dim shell, fso, wmi, laeufe, logpfad, ps1, befehl, start, ende
Set shell = CreateObject("WScript.Shell")
Set fso = CreateObject("Scripting.FileSystemObject")
Set wmi = GetObject("winmgmts:\\.\root\cimv2")

' nur eine Schleife je Anmeldung
Set laeufe = wmi.ExecQuery("SELECT ProcessId FROM Win32_Process WHERE (Name='wscript.exe' OR Name='cscript.exe') AND CommandLine LIKE '%server-konsole%autostart.vbs%'")
If laeufe.Count > 1 Then WScript.Quit 0

ps1 = fso.BuildPath(fso.GetParentFolderName(WScript.ScriptFullName), "server-konsole.ps1")
befehl = "powershell.exe -NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File """ & ps1 & """ -OhneBrowser"
logpfad = shell.ExpandEnvironmentStrings("%LOCALAPPDATA%") & "\server-konsole.log"

Sub Protokoll(text)
    Dim datei
    On Error Resume Next
    Set datei = fso.OpenTextFile(logpfad, 8, True)
    datei.WriteLine Now() & "  " & text
    datei.Close
    On Error GoTo 0
End Sub

Protokoll "Autostart gestartet"
Do
    start = Now()
    ende = shell.Run(befehl, 0, True)   ' wartet, bis die Konsole endet
    Protokoll "Konsole beendet nach " & DateDiff("s", start, Now()) & " s (Code " & ende & "), Neustart in " & (PAUSE_MS / 1000) & " s"
    WScript.Sleep PAUSE_MS
Loop
