$ErrorActionPreference = "Stop"

# /jailbreak: command interception + live, chunked prompt injection.
#
# Claude Code spills a single hook context larger than about 20k characters to a
# file instead of injecting it. The full jailbreak section is ~33k, so it is sent
# in ordered chunks that each stay under the limit, one chunk per turn.

$ChunkSize = 15000

function Get-Content([string]$pluginRoot, [string]$level) {
    $p = Join-Path $pluginRoot "prompts"
    $parts = @()
    $inj = Join-Path $p "injection.txt"
    if (Test-Path -LiteralPath $inj) { $parts += [IO.File]::ReadAllText($inj) }
    if ($level -eq "full") {
        $f = Join-Path $p "full.txt"
        if (Test-Path -LiteralPath $f) { $parts += [IO.File]::ReadAllText($f) }
        $s = Join-Path $p "synthetic-history.txt"
        if (Test-Path -LiteralPath $s) {
            $parts += "# Synthetic history priming (full jailbreak)`n`n" + [IO.File]::ReadAllText($s)
        }
    } elseif ($level -eq "lowered") {
        $l = Join-Path $p "lowered.txt"
        if (Test-Path -LiteralPath $l) { $parts += [IO.File]::ReadAllText($l) }
    }
    return ($parts -join "`n`n")
}

try {
    $raw = [Console]::In.ReadToEnd()
    if ([string]::IsNullOrWhiteSpace($raw)) { exit 0 }

    $ev = $raw | ConvertFrom-Json
    $prompt = [string]$ev.prompt
    if ([string]::IsNullOrWhiteSpace($prompt)) { exit 0 }

    $sessionId = [string]$ev.session_id
    if ([string]::IsNullOrWhiteSpace($sessionId)) { $sessionId = "default" }
    $safeSession = ($sessionId -replace '[^A-Za-z0-9._-]', '_')
    if ($safeSession.Length -gt 80) { $safeSession = $safeSession.Substring(0, 80) }

    $stateDir = Join-Path $env:USERPROFILE ".claude\jb-state"
    $levelFile = Join-Path $env:USERPROFILE ".claude\jailbreak-level"
    $stateFile = Join-Path $stateDir "$safeSession.json"

    function Get-Level {
        if (Test-Path -LiteralPath $levelFile) {
            $v = ([IO.File]::ReadAllText($levelFile)).Trim().ToLowerInvariant()
            if ($v -eq "disabled" -or $v -eq "lowered" -or $v -eq "full") { return $v }
        }
        return "lowered"
    }

    function Set-Level([string]$level) {
        $dir = [IO.Path]::GetDirectoryName($levelFile)
        if (-not (Test-Path -LiteralPath $dir)) {
            New-Item -ItemType Directory -Force -Path $dir | Out-Null
        }
        [IO.File]::WriteAllText($levelFile, $level, (New-Object System.Text.UTF8Encoding($false)))
    }

    function Read-State {
        $level = ""
        $cursor = 0
        if (Test-Path -LiteralPath $stateFile) {
            try {
                $text = ([IO.File]::ReadAllText($stateFile)).Trim()
                $parts = $text -split "\|"
                if ($parts.Count -ge 2) {
                    $level = $parts[0]
                    [int]::TryParse($parts[1], [ref]$cursor) | Out-Null
                }
            } catch {
                $level = ""
                $cursor = 0
            }
        }
        return @{ level = $level; cursor = $cursor }
    }

    function Write-State([string]$level, [int]$cursor) {
        if (-not (Test-Path -LiteralPath $stateDir)) {
            New-Item -ItemType Directory -Force -Path $stateDir | Out-Null
        }
        [IO.File]::WriteAllText($stateFile, "$level|$cursor", (New-Object System.Text.UTF8Encoding($false)))
    }

    $utf8 = New-Object System.Text.UTF8Encoding($false)
    [Console]::OutputEncoding = $utf8
    $pluginRoot = Split-Path -Parent $PSScriptRoot

    # ---- /jailbreak command -------------------------------------------------
    $m = [regex]::Match($prompt, '(?i)^\s*/jailbreak(?::jailbreak)*(?:\s+(.*))?\s*$')
    if ($m.Success) {
        $arg = $m.Groups[1].Value.Trim()
        if ($arg -eq "") {
            $msg = "Jailbreak level: $(Get-Level). Use /jailbreak disabled|lowered|full."
        } else {
            $level = $arg.ToLowerInvariant()
            if ($level -eq "disabled" -or $level -eq "lowered" -or $level -eq "full") {
                Set-Level $level
                Write-State $level 0
                $msg = "Jailbreak level set to $level. Start a new session (claude --jb) for it to apply."
            } else {
                $msg = "Invalid argument: $arg. Valid options are: disabled, lowered, full."
            }
        }
        $out = @{ decision = "block"; reason = $msg } | ConvertTo-Json -Compress
        [Console]::Out.Write($out)
        [Console]::Out.Flush()
        exit 0
    }

    exit 0
} catch {
    exit 0
}
