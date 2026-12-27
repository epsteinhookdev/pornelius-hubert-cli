# PorneliusHubertCLI.exe

Single-file Windows installer for the patched Claude Code 2.1.358 / 2.1.357 / 2.1.356 / 2.1.355 / 2.1.354 / 2.1.353 / 2.1.328,
built with PyInstaller (packed Python) + CustomTkinter.

## Run

Double-click `dist\PorneliusHubertCLI.exe`.

- **Install patch** - patches the local `@anthropic-ai/claude-code` install.
- **Uninstall** - restores the stock binary and removes the plugin.
- **Refresh** - re-reads the install state.

No downloads except an optional npm upgrade. If an older supported build is
installed, the status line shows the newer 2.1.358 available, the Install button
becomes **Upgrade + install patch**, and clicking it asks whether to upgrade via
npm before patching. Choosing No patches the installed build without upgrading.
The stock binary is used as the source; the patch is applied to a copy.

## CLI (for scripting)

```cmd
PorneliusHubertCLI.exe --cli status
PorneliusHubertCLI.exe --cli install
PorneliusHubertCLI.exe --cli upgrade
PorneliusHubertCLI.exe --cli uninstall
```

`--cli upgrade` (or `--cli install --upgrade`) upgrades an older supported build
to 2.1.358 via npm before patching. Plain `--cli install` patches the installed
build without upgrading.

A windowed build has no inherited console, so redirect to see output:

```cmd
PorneliusHubertCLI.exe --cli status > status.txt 2>&1
```

## What it changes

| Path | Result |
|---|---|
| `bin\claude-real.exe` | byte-identical copy of the original |
| `bin\claude-jb.exe` | patched copy (equal-length replacements) |
| `bin\claude.exe` | 7.6 KB launcher |
| `bin\jailbreak-plugin\` | `/jailbreak` hook + prompt bodies |

`claude` runs the original; `claude --jb` runs the patched build.

The launcher appends the jailbreak prompt as a real system prompt
(`--append-system-prompt-file` and `--append-subagent-system-prompt-file`), so it
is injected inline for the main session and Task/Agent subagents instead of being
spilled to a file by the hook-size limit.

## Safety

- Verifies the source hash and the patched hash for the detected version before
  installing:

  | Version | Stock | Patched |
  |---|---|---|
  | 2.1.358 | `3AA9DA63...` | `EDA60B33...` |
  | 2.1.357 | `3BE5AD1B...` | `A8752B24...` |
  | 2.1.356 | `3B0D1388...` | `56CA2BCE...` |
  | 2.1.355 | `C00FD280...` | `EBE0B765...` |
  | 2.1.354 | `93ABCC68...` | `EB2D0DAA...` |
  | 2.1.353 | `133E0A0B...` | `0911ACB6...` |
  | 2.1.328 | `551D5735...` | `C80D5478...` |

- Refuses to run while a Claude process is using the install folder.
- Uninstall restores from `claude-real.exe`.

## Build

```powershell
python -m pip install customtkinter pyinstaller
python -m PyInstaller --noconfirm --onefile --windowed `
  --name ClaudeCodeJbPatcher --add-data "assets;assets" `
  --exclude-module numpy --exclude-module pandas `
  --exclude-module matplotlib --exclude-module scipy app.py
```

Assets come from `..\build\`:

| Asset | Source |
|---|---|
| `assets/launcher.exe` | `..\build\claude.exe` |
| `assets/patches.json` | `..\build\patches.json` |
| `assets/jb-patch-2.1.358.bin` | `..\build\jb-patch-2.1.358.bin` |
| `assets/jb-patch-2.1.357.bin` | `..\build\jb-patch-2.1.357.bin` |
| `assets/jb-patch-2.1.356.bin` | `..\build\jb-patch-2.1.356.bin` |
| `assets/jb-patch-2.1.355.bin` | `..\build\jb-patch-2.1.355.bin` |
| `assets/jb-patch-2.1.354.bin` | `..\build\jb-patch-2.1.354.bin` |
| `assets/jb-patch-2.1.353.bin` | `..\build\jb-patch-2.1.353.bin` |
| `assets/jb-patch-2.1.328.bin` | `..\build\jb-patch-2.1.328.bin` |
| `assets/jailbreak-plugin.zip` | `..\build\jailbreak-plugin.zip` |

## Test

`python test_sandbox.py [path-to-stock-claude.exe]` copies the stock binary to a
temp folder, patches it, verifies hashes and the plugin, runs install twice
(idempotent) and uninstalls. Without an argument it uses the local installed
build.
