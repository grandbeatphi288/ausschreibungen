# Server-Konsole: kleiner lokaler Helfer fuer index.html (nur localhost).
# Ein Browser kann kein Wake-on-LAN senden und die Health-Seite nicht ueber
# Ursprungsgrenzen abfragen; das uebernimmt dieses Skript.
#   GET  /              index.html
#   GET  /api/status    Health des Servers (Zeitlimit 2 s)
#   POST /api/wecken    Magic Packet an srv-main (wie ~/.local/bin/wake-srv)
#   GET  /api/wach      steht /srv/ausschreibungen/.keep-awake? (SSH aus WSL)
#   POST /api/wach?an=1 Sperrdatei setzen (Inhalt "konsole")
#   POST /api/wach?an=0 Sperrdatei nur entfernen, wenn die Konsole sie gesetzt hat
# Start: server-konsole.cmd (Doppelklick). Beenden: Fenster schliessen.
# Autostart (04.12.2026): autostart.vbs im Autostart-Ordner startet das Skript
# unsichtbar mit -OhneBrowser; es laeuft dann unabhaengig von Sitzungen und
# Fenstern bis zum Abmelden. Beenden: Prozess im Task-Manager beenden.
param([switch]$OhneBrowser)

$ErrorActionPreference = 'Stop'
$Port      = 8765
$ServerUrl = 'http://192.168.2.100:8000'
$SshZiel   = 'andreas@192.168.2.100'
$Sperre    = '/srv/ausschreibungen/.keep-awake'
$Mac       = [byte[]](0x00,0xe0,0x81,0xba,0xe4,0x4b)
$Html      = Join-Path $PSScriptRoot 'index.html'
$Praefix   = "http://localhost:$Port/"

function Send-Antwort($ctx, [int]$code, [string]$typ, [byte[]]$daten) {
    $r = $ctx.Response
    $r.StatusCode = $code
    $r.ContentType = $typ
    $r.Headers.Add('Cache-Control', 'no-store')
    $r.ContentLength64 = $daten.Length
    $r.OutputStream.Write($daten, 0, $daten.Length)
    $r.OutputStream.Close()
}

function Send-Json($ctx, $obj, [int]$code = 200) {
    $text = $obj | ConvertTo-Json -Depth 6 -Compress
    Send-Antwort $ctx $code 'application/json; charset=utf-8' ([Text.Encoding]::UTF8.GetBytes($text))
}

function Get-Health {
    try {
        $req = [Net.WebRequest]::Create("$ServerUrl/health")
        $req.Timeout = 2000
        $req.ReadWriteTimeout = 2000
        try { $resp = $req.GetResponse() } catch [Net.WebException] { $resp = $_.Exception.Response; if (-not $resp) { throw } }
        $code = [int]$resp.StatusCode
        $sr = New-Object IO.StreamReader($resp.GetResponseStream())
        $body = $sr.ReadToEnd(); $sr.Close(); $resp.Close()
        $health = $null
        try { $health = $body | ConvertFrom-Json } catch {}
        return @{ erreichbar = $true; code = $code; health = $health }
    } catch {
        return @{ erreichbar = $false; code = 0; health = $null }
    }
}

function Send-MagicPacket {
    $p = [byte[]](,0xFF * 6) + ($Mac * 16)
    $u = New-Object Net.Sockets.UdpClient
    $u.EnableBroadcast = $true
    foreach ($a in '192.168.2.255', '255.255.255.255') { [void]$u.Send($p, $p.Length, $a, 9) }
    $u.Close()
}

function Invoke-Ssh([string]$befehl) {
    $aus = & wsl.exe -e ssh -o BatchMode=yes -o ConnectTimeout=5 $SshZiel $befehl
    return @{ ok = ($LASTEXITCODE -eq 0); ausgabe = (($aus | Out-String).Trim()) }
}

$listener = New-Object Net.HttpListener
$listener.Prefixes.Add($Praefix)
try {
    $listener.Start()
} catch {
    Write-Host "Port $Port ist belegt - die Konsole laeuft vermutlich schon. Oeffne nur den Browser."
    if (-not $OhneBrowser) { Start-Process $Praefix }
    exit 0
}

Write-Host "Server-Konsole laeuft auf $Praefix (Fenster schliessen zum Beenden)"
if (-not $OhneBrowser) { Start-Process $Praefix }

while ($listener.IsListening) {
    $ctx = $listener.GetContext()
    $pfad = $ctx.Request.Url.AbsolutePath
    $methode = $ctx.Request.HttpMethod
    try {
        if ($pfad -eq '/' -and $methode -eq 'GET') {
            Send-Antwort $ctx 200 'text/html; charset=utf-8' ([IO.File]::ReadAllBytes($Html))
        }
        elseif ($pfad -eq '/api/status' -and $methode -eq 'GET') {
            Send-Json $ctx (Get-Health)
        }
        elseif ($pfad -eq '/api/wecken' -and $methode -eq 'POST') {
            Send-MagicPacket
            Write-Host ("Magic Packet gesendet {0:HH:mm:ss}" -f (Get-Date))
            Send-Json $ctx @{ ok = $true; zeit = (Get-Date).ToString('HH:mm:ss') }
        }
        elseif ($pfad -eq '/api/wach' -and $methode -eq 'GET') {
            $r = Invoke-Ssh "if [ -e $Sperre ]; then if grep -qx konsole $Sperre; then echo konsole; else echo fremd; fi; else echo nein; fi"
            Send-Json $ctx @{ ok = $r.ok; zustand = $r.ausgabe }
        }
        elseif ($pfad -eq '/api/wach' -and $methode -eq 'POST') {
            if ($ctx.Request.QueryString['an'] -eq '1') {
                $r = Invoke-Ssh "[ -e $Sperre ] || echo konsole > $Sperre; echo ok"
            } else {
                $r = Invoke-Ssh "if [ -e $Sperre ] && grep -qx konsole $Sperre; then rm $Sperre; echo entfernt; else echo fremd-oder-fehlt; fi"
            }
            Write-Host ("Wach halten: {0}" -f $r.ausgabe)
            Send-Json $ctx @{ ok = $r.ok; ausgabe = $r.ausgabe }
        }
        else {
            Send-Antwort $ctx 404 'text/plain; charset=utf-8' ([Text.Encoding]::UTF8.GetBytes('nicht gefunden'))
        }
    } catch {
        Write-Host "Fehler: $_"
        try { Send-Json $ctx @{ ok = $false; fehler = "$_" } 500 } catch {}
    }
}
