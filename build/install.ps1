[CmdletBinding()]
param(
    [string]$Action = "install"
)

$ErrorActionPreference = "Stop"

$ExpectedRebuiltHash = "1487FB8D36CEBAF2D704641EB4ADDCBE6E657EB2D794E60AE7364931B01C4559"
$RebuiltVersion      = "2.1.328"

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

function Read-PatchTargets([string]$ScriptDir) {
    $patchesFile = Join-Path $ScriptDir "patches.json"
    if (-not (Test-Path -LiteralPath $patchesFile)) {
        throw "patches.json is missing from the installer temp folder."
    }
    $data = Get-Content -LiteralPath $patchesFile -Raw | ConvertFrom-Json
    $targets = @($data.targets)
    if ($targets.Count -eq 0) {
        throw "patches.json contains no supported builds."
    }
    return $targets
}

function Find-PatchTarget($Targets, [string]$Sha256) {
    $needle = $Sha256.ToUpperInvariant()
    foreach ($target in $Targets) {
        if ([string]$target.stock_sha256 -and ([string]$target.stock_sha256).ToUpperInvariant() -eq $needle) {
            return $target
        }
    }
    return $null
}

function Get-InstallSource([string]$Target, [string]$Real) {
    if ((Get-Item -LiteralPath $Target).Length -lt 1000000) {
        if (-not (Test-Path -LiteralPath $Real)) {
            throw "claude.exe is already the launcher but claude-real.exe is missing. Reinstall Claude Code."
        }
        return $Real
    }
    return $Target
}

function Invoke-ClaudeUpgrade([string]$Target, $LatestTarget) {
    $version = [string]$LatestTarget.version
    $expect = ([string]$LatestTarget.stock_sha256).ToUpperInvariant()
    $npm = Get-Command npm -ErrorAction SilentlyContinue
    if (-not $npm) {
        throw "npm was not found on PATH."
    }
    Write-Host ("Upgrading Claude Code to " + $version + " via npm...")
    & $npm.Source install -g ("@anthropic-ai/claude-code@" + $version) --no-audit --no-fund --foreground-scripts
    if ($LASTEXITCODE -ne 0) {
        throw ("npm install failed with exit code " + $LASTEXITCODE + ".")
    }
    $ok = (Test-Path -LiteralPath $Target) -and ((Get-Sha256 $Target) -eq $expect)
    if (-not $ok) {
        $pkgRoot = Split-Path -Parent (Split-Path -Parent $Target)
        $installCjs = Join-Path $pkgRoot "install.cjs"
        $node = Get-Command node -ErrorAction SilentlyContinue
        if ($node -and (Test-Path -LiteralPath $installCjs)) {
            Write-Host "Running Claude Code postinstall..."
            & $node.Source $installCjs
            if ($LASTEXITCODE -ne 0) {
                throw ("Claude Code postinstall failed with exit code " + $LASTEXITCODE + ".")
            }
        }
    }
    if (-not (Test-Path -LiteralPath $Target)) {
        throw "Claude Code binary is missing after upgrade."
    }
    $newHash = Get-Sha256 $Target
    if ($newHash -ne $expect) {
        throw ("Upgrade did not produce the expected " + $version + " build (found " + $newHash + ").")
    }
    Write-Host ("Upgraded to Claude Code " + $version + ".")
}

try {
    $target = Find-ClaudeBin
    $bin    = [IO.Path]::GetDirectoryName($target)
    $real   = Join-Path $bin "claude-real.exe"
    $jb     = Join-Path $bin "claude-jb.exe"

    $scriptDir = $PSScriptRoot
    $launcher  = Join-Path $scriptDir "claude-launcher.exe"
    $pluginZip = Join-Path $scriptDir "jailbreak-plugin.zip"
    $patchesFile = Join-Path $scriptDir "patches.json"
    $pluginDir = Join-Path $bin "jailbreak-plugin"
    $rebuilt   = Join-Path $scriptDir "claude-jb-rebuilt.exe"

    $targets = @()
    if (Test-Path -LiteralPath $patchesFile) {
        $targets = Read-PatchTargets $scriptDir
    } elseif ($Action -eq "install" -or $Action -eq "upgrade" -or $Action -eq "status") {
        throw "patches.json is missing from the installer temp folder."
    }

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
        Remove-Item -LiteralPath (Join-Path $bin "jb-patch.bin") -Force -ErrorAction SilentlyContinue
        Remove-Item -LiteralPath (Join-Path $bin "claude-jb.applied") -Force -ErrorAction SilentlyContinue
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
        $statusSource = $null
        if ((Test-Path -LiteralPath $real) -and ((Get-Item -LiteralPath $target).Length -lt 1000000)) {
            $statusSource = $real
        } elseif ((Get-Item -LiteralPath $target).Length -ge 1000000) {
            $statusSource = $target
        }
        if ($statusSource -and $targets.Count -gt 0) {
            $statusMatch = Find-PatchTarget $targets (Get-Sha256 $statusSource)
            if ($statusMatch) {
                Write-Host ("installed version: " + $statusMatch.version)
                $latestTarget = @($targets)[0]
                if ([string]$statusMatch.version -ne [string]$latestTarget.version) {
                    Write-Host ("upgrade available: " + $statusMatch.version + " -> " + [string]$latestTarget.version)
                }
            }
        }
        foreach ($supported in $targets) {
            Write-Host ("supported: " + $supported.version + " (" + $supported.stock_sha256 + ")")
        }
        exit 0
    }

    if ($Action -ne "install" -and $Action -ne "upgrade") {
        throw "Unknown action '$Action'. Use install, upgrade, uninstall, or status."
    }

    if (-not (Test-Path -LiteralPath $launcher)) {
        throw "claude-launcher.exe is missing from the installer temp folder."
    }
    if (-not (Test-Path -LiteralPath $pluginZip)) {
        throw "jailbreak-plugin.zip is missing from the installer temp folder."
    }

    Assert-NotRunning $bin

    $source = Get-InstallSource $target $real

    $sourceHash = Get-Sha256 $source
    $match = Find-PatchTarget $targets $sourceHash
    if (-not $match) {
        $supported = ($targets | ForEach-Object { $_.version }) -join ", "
        throw "Unsupported Claude Code build ($sourceHash). This installer supports: $supported. Rebuild the installer for this version."
    }

    $latest = @($targets)[0]
    $doUpgrade = $false
    if ([string]$match.version -ne [string]$latest.version) {
        Write-Host ""
        Write-Host ("Claude Code " + $match.version + " is installed. Newer version " + $latest.version + " is available.")
        if ($Action -eq "upgrade") {
            $doUpgrade = $true
        } elseif ([Console]::IsInputRedirected) {
            Write-Host ("Run 'install.cmd upgrade' to upgrade to " + $latest.version + " automatically.")
        } else {
            $valid = $false
            do {
                $answer = Read-Host ("Upgrade to " + $latest.version + " via npm and then install the patch? [Y/n]")
                if ([string]::IsNullOrWhiteSpace($answer)) {
                    $doUpgrade = $true
                    $valid = $true
                } elseif ($answer -match "^(?i)y") {
                    $doUpgrade = $true
                    $valid = $true
                } elseif ($answer -match "^(?i)n") {
                    $doUpgrade = $false
                    $valid = $true
                } else {
                    Write-Host "Please answer y or n."
                }
            } while (-not $valid)
        }
    }
    if ($doUpgrade) {
        try {
            Invoke-ClaudeUpgrade $target $latest
        } catch {
            Write-Host ("WARNING: upgrade failed: " + $_.Exception.Message) -ForegroundColor Yellow
            Write-Host ("Continuing with the installed build (" + $match.version + ").")
        }
        $source = Get-InstallSource $target $real
        $sourceHash = Get-Sha256 $source
        $match = Find-PatchTarget $targets $sourceHash
        if (-not $match) {
            throw ("Unsupported Claude Code build after upgrade (" + $sourceHash + ").")
        }
    }

    $patchFile = Join-Path $scriptDir ([string]$match.patch)
    if (-not (Test-Path -LiteralPath $patchFile)) {
        throw ("Patch payload is missing: " + $match.patch)
    }

    $sourceSize = (Get-Item -LiteralPath $source).Length

    if ((-not (Test-Path -LiteralPath $real)) -or ((Get-Sha256 $real) -ne ([string]$match.stock_sha256).ToUpperInvariant())) {
        Copy-Item -LiteralPath $source -Destination $real -Force
    }

    if ((Test-Path -LiteralPath $rebuilt) -and ([string]$match.version -eq $RebuiltVersion)) {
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
        $magic = [Text.Encoding]::ASCII.GetString($patch, 0, 4)
        if ($magic -ne "JB01" -and $magic -ne "JB02") {
            throw "Patch file has the wrong magic."
        }
        $tagged = ($magic -eq "JB02")
        [byte[]]$embeddedHashBytes = $patch[4..35]
        $embeddedHash = ([BitConverter]::ToString($embeddedHashBytes) -replace "-", "")
        if ($embeddedHash -ne ([string]$match.stock_sha256).ToUpperInvariant()) {
            throw "Patch file targets a different build."
        }

        $recordCount = [BitConverter]::ToUInt32($patch, 36)
        $pos = 40
        $stream = [IO.File]::Open($jb, [IO.FileMode]::Open, [IO.FileAccess]::ReadWrite, [IO.FileShare]::None)
        try {
            for ($i = 0; $i -lt $recordCount; $i++) {
                if ($tagged) {
                    $idLen = [BitConverter]::ToUInt16($patch, $pos)
                    $pos += 2 + $idLen
                }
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
        if ($patchedHash -ne ([string]$match.patched_sha256).ToUpperInvariant()) {
            throw "Patched binary hash mismatch: $patchedHash"
        }
    }

    Copy-Item -LiteralPath $patchFile -Destination (Join-Path $bin "jb-patch.bin") -Force
    Remove-Item -LiteralPath (Join-Path $bin "claude-jb.applied") -Force -ErrorAction SilentlyContinue

    Copy-Item -LiteralPath $launcher -Destination $target -Force

    if (Test-Path -LiteralPath $pluginDir) {
        Remove-Item -LiteralPath $pluginDir -Recurse -Force
    }
    Expand-Archive -LiteralPath $pluginZip -DestinationPath $bin -Force
    if (-not (Test-Path -LiteralPath (Join-Path $pluginDir "hooks\hooks.json"))) {
        throw "Jailbreak plugin did not unpack correctly."
    }

    Write-Host ("Installed for Claude Code " + $match.version + ". claude runs the original; claude --jb runs the patched build with /jailbreak.")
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
