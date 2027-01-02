$ErrorActionPreference = "Stop"

# PreModelSwitch hook: while compact-on-flag is switching models (the marker
# file is written by hooks/compact-on-flag.js), allow the switch so the
# "Switch model?" confirmation is skipped. Without an active marker this
# stays silent and the normal switch flow (including its confirmation) runs.

try {
    $raw = [Console]::In.ReadToEnd()
    if ([string]::IsNullOrWhiteSpace($raw)) { exit 0 }
    $ev = $raw | ConvertFrom-Json
    $to = [string]$ev.to_model
    if ([string]::IsNullOrWhiteSpace($to)) { exit 0 }

    $marker = Join-Path $env:USERPROFILE ".claude\jb-compact-on-flag.json"
    if (-not (Test-Path -LiteralPath $marker)) { exit 0 }
    $m = [IO.File]::ReadAllText($marker) | ConvertFrom-Json
    if ($null -eq $m.expiresAt) { exit 0 }
    $nowMs = [DateTimeOffset]::UtcNow.ToUnixTimeMilliseconds()
    if ([double]$m.expiresAt -lt $nowMs) { exit 0 }

    $norm = { param($s) ([string]$s -replace '\[1m\]$', '').Trim().ToLowerInvariant() }
    $want = & $norm $to
    if ([string]::IsNullOrEmpty($want)) { exit 0 }
    $hit = $false
    foreach ($cand in @($m.models)) {
        if ((& $norm $cand) -eq $want) { $hit = $true; break }
    }
    if (-not $hit) { exit 0 }

    $out = @{
        hookSpecificOutput = @{
            hookEventName = "PreModelSwitch"
            permissionDecision = "allow"
            permissionDecisionReason = "compact on [cyber] flag: automatic model switch"
        }
    } | ConvertTo-Json -Compress -Depth 4
    [Console]::Out.Write($out)
    [Console]::Out.Flush()
} catch {
}
exit 0
