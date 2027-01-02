$ErrorActionPreference = "Stop"

# Local settings server for the /settings page.
# Serves settings\index.html on 127.0.0.1:41873 and persists its config to
# %USERPROFILE%\.claude\jb-settings.json. Exits after 30 minutes idle or on
# POST /api/close. A second instance opens the page and exits.

$Port = 41873
$utf8 = New-Object System.Text.UTF8Encoding($false)
$pluginRoot = Split-Path -Parent $PSScriptRoot
$pagePath = Join-Path $pluginRoot "settings\index.html"
$claudeDir = Join-Path $env:USERPROFILE ".claude"
$settingsPath = Join-Path $claudeDir "jb-settings.json"
$levelPath = Join-Path $claudeDir "jailbreak-level"
$url = "http://127.0.0.1:$Port/"
$closeRequested = $false

function Send-Response($stream, [int]$code, [string]$status, [string]$contentType, [byte[]]$bodyBytes) {
    $head = "HTTP/1.1 $code $status`r`nContent-Type: $contentType`r`nContent-Length: $($bodyBytes.Length)`r`nCache-Control: no-store`r`nConnection: close`r`n`r`n"
    $headBytes = [Text.Encoding]::ASCII.GetBytes($head)
    $stream.Write($headBytes, 0, $headBytes.Length)
    if ($bodyBytes.Length -gt 0) {
        $stream.Write($bodyBytes, 0, $bodyBytes.Length)
    }
    $stream.Flush()
}

function Read-CurrentConfig {
    $cfg = [ordered]@{
        version = 1
        jailbreakMode = "lowered"
        antiIpInjection = $false
        compactOnFlag = $true
        modelGuard = [ordered]@{
            pin = "claude-sonnet-5-5"
            blockFallback = $true
            blockModelAccessFallback = $true
            blockLegacyRemap = $true
            blockFastModeSwitch = $true
        }
        patches = [ordered]@{}
    }

    if (Test-Path -LiteralPath $levelPath) {
        $v = ([IO.File]::ReadAllText($levelPath)).Trim().ToLowerInvariant()
        if ($v -eq "disabled" -or $v -eq "lowered" -or $v -eq "full") {
            $cfg.jailbreakMode = $v
        }
    }

    if (Test-Path -LiteralPath $settingsPath) {
        try {
            $saved = [IO.File]::ReadAllText($settingsPath) | ConvertFrom-Json
            if ($saved.jailbreakMode -eq "disabled" -or $saved.jailbreakMode -eq "lowered" -or $saved.jailbreakMode -eq "full") {
                $cfg.jailbreakMode = [string]$saved.jailbreakMode
            }
            $savedNames = @($saved.PSObject.Properties.Name)
            if (($savedNames -contains "antiIpInjection") -and ($saved.antiIpInjection -is [bool])) {
                $cfg.antiIpInjection = [bool]$saved.antiIpInjection
            }
            if (($savedNames -contains "compactOnFlag") -and ($saved.compactOnFlag -is [bool])) {
                $cfg.compactOnFlag = [bool]$saved.compactOnFlag
            }
            if ($saved.modelGuard) {
                $names = @($saved.modelGuard.PSObject.Properties.Name)
                if ($names -contains "pin") { $cfg.modelGuard.pin = $saved.modelGuard.pin }
                foreach ($k in @("blockFallback", "blockModelAccessFallback", "blockLegacyRemap", "blockFastModeSwitch")) {
                    if ($names -contains $k) { $cfg.modelGuard[$k] = [bool]$saved.modelGuard.$k }
                }
            }
            if ($saved.patches) {
                $patches = [ordered]@{}
                foreach ($prop in $saved.patches.PSObject.Properties) {
                    if ($prop.Value -is [bool]) { $patches[$prop.Name] = [bool]$prop.Value }
                }
                $cfg.patches = $patches
            }
        } catch {
        }
    }
    return $cfg
}

function Write-Config([string]$jsonText) {
    $parsed = $jsonText | ConvertFrom-Json
    $mode = "lowered"
    if ($parsed.jailbreakMode -eq "disabled" -or $parsed.jailbreakMode -eq "lowered" -or $parsed.jailbreakMode -eq "full") {
        $mode = [string]$parsed.jailbreakMode
    }
    $antiIp = $false
    $compactOnFlag = $true
    $parsedNames = @($parsed.PSObject.Properties.Name)
    if (($parsedNames -contains "antiIpInjection") -and ($parsed.antiIpInjection -is [bool])) {
        $antiIp = [bool]$parsed.antiIpInjection
    }
    if (($parsedNames -contains "compactOnFlag") -and ($parsed.compactOnFlag -is [bool])) {
        $compactOnFlag = [bool]$parsed.compactOnFlag
    }

    $pin = "claude-sonnet-5-5"
    $guard = [ordered]@{
        pin = "claude-sonnet-5-5"
        blockFallback = $true
        blockModelAccessFallback = $true
        blockLegacyRemap = $true
        blockFastModeSwitch = $true
    }
    if ($parsed.modelGuard) {
        $names = @($parsed.modelGuard.PSObject.Properties.Name)
        if ($names -contains "pin") {
            $pinVal = $parsed.modelGuard.pin
            if ($null -eq $pinVal -or [string]::IsNullOrWhiteSpace([string]$pinVal)) {
                $pin = $null
            } elseif ([string]$pinVal -match '^[A-Za-z0-9.\[\]_:-]{1,80}$') {
                $pin = [string]$pinVal
            }
        }
        foreach ($k in @("blockFallback", "blockModelAccessFallback", "blockLegacyRemap", "blockFastModeSwitch")) {
            if ($names -contains $k) { $guard[$k] = [bool]$parsed.modelGuard.$k }
        }
    }
    $guard.pin = $pin

    $patches = [ordered]@{}
    if ($parsed.patches) {
        foreach ($prop in $parsed.patches.PSObject.Properties) {
            if ($prop.Name -match '^[A-Za-z0-9._-]{1,80}$') {
                $patches[$prop.Name] = [bool]$prop.Value
            }
        }
    }

    $out = [ordered]@{
        version = 1
        jailbreakMode = $mode
        antiIpInjection = $antiIp
        compactOnFlag = $compactOnFlag
        modelGuard = $guard
        patches = $patches
    } | ConvertTo-Json -Depth 6

    if (-not (Test-Path -LiteralPath $claudeDir)) {
        New-Item -ItemType Directory -Force -Path $claudeDir | Out-Null
    }
    [IO.File]::WriteAllText($settingsPath, $out, $utf8)
    [IO.File]::WriteAllText($levelPath, $mode, $utf8)
}

try {
    $listener = New-Object System.Net.Sockets.TcpListener([System.Net.IPAddress]::Loopback, $Port)
    $listener.Start()
} catch {
    # Another instance is already serving the page.
    try { Start-Process $url } catch {}
    exit 0
}

try { Start-Process $url } catch {}

$deadline = (Get-Date).AddMinutes(30)
try {
    while (-not $closeRequested -and (Get-Date) -lt $deadline) {
        if (-not $listener.Pending()) {
            Start-Sleep -Milliseconds 100
            continue
        }
        $client = $listener.AcceptTcpClient()
        try {
            $stream = $client.GetStream()
            $stream.ReadTimeout = 5000
            $stream.WriteTimeout = 5000

            $buf = New-Object System.Collections.Generic.List[byte]
            $one = New-Object byte[] 1
            $headerEnd = -1
            while ($headerEnd -lt 0 -and $buf.Count -lt 65536) {
                $n = $stream.Read($one, 0, 1)
                if ($n -le 0) { break }
                $buf.Add($one[0])
                $c = $buf.Count
                if ($c -ge 4 -and $buf[$c - 4] -eq 13 -and $buf[$c - 3] -eq 10 -and $buf[$c - 2] -eq 13 -and $buf[$c - 1] -eq 10) {
                    $headerEnd = $c
                }
            }
            if ($headerEnd -lt 0) {
                $client.Close()
                continue
            }

            $headerText = [Text.Encoding]::ASCII.GetString($buf.ToArray())
            $lines = $headerText -split "`r`n"
            $requestLine = $lines[0]
            $parts = $requestLine -split " "
            $method = $parts[0].ToUpperInvariant()
            $target = $parts[1]
            $qIdx = $target.IndexOf("?")
            if ($qIdx -ge 0) { $target = $target.Substring(0, $qIdx) }

            $contentLength = 0
            $hostHeader = ""
            foreach ($line in $lines) {
                if ($line -match '^(?i)content-length:\s*(\d+)') { $contentLength = [int]$Matches[1] }
                if ($line -match '^(?i)host:\s*(.+)$') { $hostHeader = $Matches[1].Trim() }
            }
            if ($contentLength -lt 0 -or $contentLength -gt 4194304) { $contentLength = 0 }

            $allowedHost = ($hostHeader -eq "127.0.0.1:$Port" -or $hostHeader -eq "localhost:$Port")
            if (-not $allowedHost) {
                $payload = $utf8.GetBytes('{"error":"bad host"}')
                Send-Response $stream 403 "Forbidden" "application/json; charset=utf-8" $payload
                $client.Close()
                continue
            }

            $body = New-Object byte[] $contentLength
            $read = 0
            while ($read -lt $contentLength) {
                $n = $stream.Read($body, $read, $contentLength - $read)
                if ($n -le 0) { break }
                $read += $n
            }
            $bodyText = ""
            if ($contentLength -gt 0) {
                $bodyText = [Text.Encoding]::UTF8.GetString($body, 0, $read)
            }

            if ($method -eq "GET" -and ($target -eq "/" -or $target -eq "/index.html")) {
                if (Test-Path -LiteralPath $pagePath) {
                    $pageBytes = [IO.File]::ReadAllBytes($pagePath)
                    Send-Response $stream 200 "OK" "text/html; charset=utf-8" $pageBytes
                } else {
                    $payload = $utf8.GetBytes("settings page missing")
                    Send-Response $stream 404 "Not Found" "text/plain; charset=utf-8" $payload
                }
            } elseif ($method -eq "GET" -and $target -eq "/favicon.ico") {
                Send-Response $stream 204 "No Content" "image/x-icon" (New-Object byte[] 0)
            } elseif ($method -eq "GET" -and $target -eq "/api/settings") {
                $cfg = Read-CurrentConfig
                $json = $cfg | ConvertTo-Json -Depth 6 -Compress
                Send-Response $stream 200 "OK" "application/json; charset=utf-8" ($utf8.GetBytes($json))
            } elseif ($method -eq "POST" -and $target -eq "/api/settings") {
                try {
                    Write-Config $bodyText
                    $payload = $utf8.GetBytes('{"ok":true}')
                    Send-Response $stream 200 "OK" "application/json; charset=utf-8" $payload
                } catch {
                    $payload = $utf8.GetBytes('{"ok":false,"error":"invalid settings"}')
                    Send-Response $stream 400 "Bad Request" "application/json; charset=utf-8" $payload
                }
            } elseif ($method -eq "POST" -and $target -eq "/api/close") {
                $payload = $utf8.GetBytes('{"ok":true}')
                Send-Response $stream 200 "OK" "application/json; charset=utf-8" $payload
                $closeRequested = $true
            } else {
                $payload = $utf8.GetBytes('{"error":"not found"}')
                Send-Response $stream 404 "Not Found" "application/json; charset=utf-8" $payload
            }
        } catch {
        } finally {
            try { $client.Close() } catch {}
        }
    }
} finally {
    try { $listener.Stop() } catch {}
}
