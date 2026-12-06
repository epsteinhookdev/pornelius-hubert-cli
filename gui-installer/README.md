# ClaudeCodeJbPatcher.exe

Single-file Windows installer for the patched Claude Code 2.1.328, built with
PyInstaller (packed Python) + CustomTkinter.

## Run

Double-click `dist\ClaudeCodeJbPatcher.exe`.

- **Install patch** — patches the local `@anthropic-ai/claude-code` install.
- **Uninstall** — restores the stock binary and removes the plugin.
- **Refresh** — re-reads the install state.

No downloads. The stock binary is used as the source; the patch is applied to a
copy.

## CLI (for scripting)

```cmd
ClaudeCodeJbPatcher.exe --cli status
ClaudeCodeJbPatcher.exe --cli install
ClaudeCodeJbPatcher.exe --cli uninstall
```

A windowed build has no inherited console, so redirect to see output:

```cmd
ClaudeCodeJbPatcher.exe --cli status > status.txt 2>&1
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
(`--append-system-prompt-file`), so it is injected inline instead of being spilled
to a file by the hook-size limit.

## Safety

- Verifies the source hash (`551D…`) and the patched hash (`C80D…`) before installing.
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
| `assets/jb-patch.bin` | `..\build\jb-patch.bin` |
| `assets/jailbreak-plugin.zip` | `..\build\jailbreak-plugin.zip` |

## Test

`python test_sandbox.py` copies the stock binary to a temp folder, patches it,
verifies hashes and the plugin, runs install twice (idempotent) and uninstalls.
