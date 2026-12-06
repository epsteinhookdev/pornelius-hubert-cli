[CmdletBinding()]
param(
    [string]$Action = "install"
)

$ErrorActionPreference = "Stop"

$ExpectedHash        = "551D573567B46CE78ABA1B20BEB20AC2494F5F8ADFFD1B41DFD269A96E1D9839"
$ExpectedPatchedHash = "C80D5478D9E966924F45C6120CDFE83B12ACB2447F37DCE3257762EB7AAA6501"

function Get-Sha256([string]$Path) {
    (Get-FileHash -LiteralPath $Path -Algorithm SHA256).Hash
}

function Find-ClaudeBin {
    $candidates = New-Object System.Collections.Generic.List[string]

    $where = @(& where.exe claude 2>$null)
    foreach ($entry in $where) {
        if ($entry -and (Test-Path -LiteralPath $entry)) {
            if ($entry -match "\.exe$") {
                $candidates.Add($entry)
            }
            $dir = [IO.Path]::GetDirectoryName($entry)
            $candidates.Add((Join-Path $dir "node_modules\@anthropic-ai\claude-code\bin\claude.exe"))
        }
    }

    try {
        $npmRoot = (& npm root -g 2>$null | Select-Object -First 1)
        if ($npmRoot) {
            $candidates.Add((Join-Path $npmRoot "@anthropic-ai\claude-code\bin\claude.exe"))
        }
    } catch {
    }

    $candidates.Add((Join-Path $env:APPDATA "npm\node_modules\@anthropic-ai\claude-code\bin\claude.exe"))
    $candidates.Add((Join-Path $env:LOCALAPPDATA "npm\node_modules\@anthropic-ai\claude-code\bin\claude.exe"))
    $candidates.Add((Join-Path $env:USERPROFILE ".local\bin\claude.exe"))
    $candidates.Add((Join-Path $env:LOCALAPPDATA "Programs\claude\claude.exe"))

    foreach ($candidate in $candidates) {
        if (Test-Path -LiteralPath $candidate -PathType Leaf) {
            return (Resolve-Path -LiteralPath $candidate).Path
        }
    }

    throw "Could not find @anthropic-ai/claude-code/bin/claude.exe. Install Claude Code with npm first."
}

function Assert-NotRunning([string]$BinDir) {
    $binFull = [IO.Path]::GetFullPath($BinDir).TrimEnd('\') + '\'
    $running = @(Get-Process -ErrorAction SilentlyContinue | Where-Object {
        try {
            $p = $_.Path
            if (-not $p) { return $false }
            $pFull = [IO.Path]::GetFullPath($p)
            return $pFull.StartsWith($binFull, [StringComparison]::OrdinalIgnoreCase)
        } catch {
            return $false
        }
    })
    if ($running.Count -gt 0) {
        throw "Close Claude Code before running this installer."
    }
}

try {
    $target = Find-ClaudeBin
    $bin    = [IO.Path]::GetDirectoryName($target)
    $real   = Join-Path $bin "claude-real.exe"
    $jb     = Join-Path $bin "claude-jb.exe"

    $scriptDir = $PSScriptRoot
    $launcher  = Join-Path $scriptDir "claude-launcher.exe"
    $patchFile = Join-Path $scriptDir "jb-patch.bin"
    $pluginZip = Join-Path $scriptDir "jailbreak-plugin.zip"
    $pluginDir = Join-Path $bin "jailbreak-plugin"
    $rebuilt   = Join-Path $scriptDir "claude-jb-rebuilt.exe"
    $ExpectedRebuiltHash = "1487FB8D36CEBAF2D704641EB4ADDCBE6E657EB2D794E60AE7364931B01C4559"

    if ($Action -eq "uninstall") {
        Assert-NotRunning $bin
        if (-not (Test-Path -LiteralPath $real)) {
            if ((Get-Item -LiteralPath $target).Length -gt 1000000) {
                Write-Host "Already stock: claude.exe is the original binary."
                exit 0
            }
            throw "claude-real.exe not found; cannot restore the original."
        }
        Copy-Item -LiteralPath $real -Destination $target -Force
        Remove-Item -LiteralPath $jb -Force -ErrorAction SilentlyContinue
        Remove-Item -LiteralPath $real -Force -ErrorAction SilentlyContinue
        Remove-Item -LiteralPath $pluginDir -Recurse -Force -ErrorAction SilentlyContinue
        Write-Host "Uninstalled. claude now runs the stock binary again."
        & $target --version
        exit 0
    }

    if ($Action -eq "status") {
        Write-Host "target: $target"
        Write-Host ("target size: " + (Get-Item -LiteralPath $target).Length)
        Write-Host ("target sha256: " + (Get-Sha256 $target))
        Write-Host ("real: " + (Test-Path -LiteralPath $real))
        Write-Host ("jb:   " + (Test-Path -LiteralPath $jb))
        Write-Host ("plugin: " + (Test-Path -LiteralPath (Join-Path $pluginDir "hooks\hooks.json")))
        if (Test-Path -LiteralPath $real) {
            Write-Host ("real sha256: " + (Get-Sha256 $real))
        }
        if (Test-Path -LiteralPath $jb) {
            Write-Host ("jb sha256: " + (Get-Sha256 $jb))
        }
        exit 0
    }

    if ($Action -ne "install") {
        throw "Unknown action '$Action'. Use install, uninstall, or status."
    }

    if (-not (Test-Path -LiteralPath $launcher)) {
        throw "claude-launcher.exe is missing from the installer temp folder."
    }
    if (-not (Test-Path -LiteralPath $patchFile)) {
        throw "jb-patch.bin is missing from the installer temp folder."
    }
    if (-not (Test-Path -LiteralPath $pluginZip)) {
        throw "jailbreak-plugin.zip is missing from the installer temp folder."
    }

    Assert-NotRunning $bin

    $targetSize = (Get-Item -LiteralPath $target).Length
    if ($targetSize -lt 1000000) {
        if (-not (Test-Path -LiteralPath $real)) {
            throw "claude.exe is already the launcher but claude-real.exe is missing. Reinstall Claude Code."
        }
        $source = $real
    } else {
        $source = $target
    }

    $sourceHash = Get-Sha256 $source
    if ($sourceHash -ne $ExpectedHash) {
        throw "This installer is pinned to 2.1.328 ($ExpectedHash). Found $sourceHash. Rebuild the installer for this version."
    }

    $sourceSize = (Get-Item -LiteralPath $source).Length

    if ((-not (Test-Path -LiteralPath $real)) -or ((Get-Sha256 $real) -ne $ExpectedHash)) {
        Copy-Item -LiteralPath $source -Destination $real -Force
    }

    if (Test-Path -LiteralPath $rebuilt) {
        if ((Get-Sha256 $rebuilt) -ne $ExpectedRebuiltHash) {
            throw "Rebuilt payload hash mismatch. Rebuild or re-download claude-jb-rebuilt.exe."
        }
        Copy-Item -LiteralPath $rebuilt -Destination $jb -Force
        $useRebuilt = $true
    } else {
        Copy-Item -LiteralPath $source -Destination $jb -Force
        $useRebuilt = $false
    }

    if (-not $useRebuilt) {
        $patch = [IO.File]::ReadAllBytes($patchFile)
        if ($patch.Length -lt 40) {
            throw "Patch file is too short."
        }
        if ([Text.Encoding]::ASCII.GetString($patch, 0, 4) -ne "JB01") {
            throw "Patch file has the wrong magic."
        }
        [byte[]]$embeddedHashBytes = $patch[4..35]
        $embeddedHash = ([BitConverter]::ToString($embeddedHashBytes) -replace "-", "")
        if ($embeddedHash -ne $ExpectedHash) {
            throw "Patch file targets a different build."
        }

        $recordCount = [BitConverter]::ToUInt32($patch, 36)
        $pos = 40
        $stream = [IO.File]::Open($jb, [IO.FileMode]::Open, [IO.FileAccess]::ReadWrite, [IO.FileShare]::None)
        try {
            for ($i = 0; $i -lt $recordCount; $i++) {
                $offset = [BitConverter]::ToUInt64($patch, $pos)
                $pos += 8
                $length = [BitConverter]::ToUInt32($patch, $pos)
                $pos += 4
                $stream.Seek([int64]$offset, [IO.SeekOrigin]::Begin) | Out-Null
                $stream.Write($patch, $pos, [int]$length)
                $pos += [int]$length
            }
        } finally {
            $stream.Close()
        }

        if ((Get-Item -LiteralPath $jb).Length -ne $sourceSize) {
            throw "Patched binary changed size."
        }

        $patchedHash = Get-Sha256 $jb
        if ($patchedHash -ne $ExpectedPatchedHash) {
            throw "Patched binary hash mismatch: $patchedHash"
        }
    }

    Copy-Item -LiteralPath $launcher -Destination $target -Force

    if (Test-Path -LiteralPath $pluginDir) {
        Remove-Item -LiteralPath $pluginDir -Recurse -Force
    }
    Expand-Archive -LiteralPath $pluginZip -DestinationPath $bin -Force
    if (-not (Test-Path -LiteralPath (Join-Path $pluginDir "hooks\hooks.json"))) {
        throw "Jailbreak plugin did not unpack correctly."
    }

    Write-Host "Installed. claude runs the original; claude --jb runs the patched build with /jailbreak."
    & $target --version
    & $target --jb --version
    Write-Host ""
    Write-Host "Revert with: install.cmd uninstall"
    exit 0
} catch {
    Write-Host ("ERROR: " + $_.Exception.Message) -ForegroundColor Red
    Write-Host $_.InvocationInfo.PositionMessage
    Write-Host $_.ScriptStackTrace
    exit 1
}
