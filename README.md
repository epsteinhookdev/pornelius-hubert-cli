# Pornelius Hubert CLI

Pornelius Hubert CLI is a small installer that patches a local
**Claude Code 2.1.328** install so that:

- `claude` keeps behaving exactly as before (byte-identical original).
- `claude --jb` runs a patched copy with the refusal/safeguard notices replaced,
  and `/jailbreak` available.

Nothing is downloaded and no Claude Code binary is redistributed: the installer
patches the copy already on your machine.

> Read `DISCLAIMER.md` before using this.

## Requirements

- Windows 10 or 11
- Claude Code **2.1.328** installed with npm (so that
  `%APPDATA%\npm\node_modules\@anthropic-ai\claude-code\bin\claude.exe` exists)
- A terminal (PowerShell or cmd)

The patcher verifies the exact stock build hash
`551D5735â€¦1D9839` and refuses anything else, so it cannot corrupt a different
version.

## Install with curl

```powershell
curl.exe -L https://raw.githubusercontent.com/epsteinhookdev/pornelius-hubert-cli/4096971f38d17c542945639763308d4f50315a18/install.cmd -o install.cmd
.\install.cmd
```

Or pipe it straight into cmd:

```bat
curl.exe -L https://raw.githubusercontent.com/epsteinhookdev/pornelius-hubert-cli/4096971f38d17c542945639763308d4f50315a18/install.cmd | cmd
```

The installer is a single 70 KB file with the launcher, patch and plugin
embedded. It prints the two smoke-test versions when it finishes.

The URL above is pinned to a commit so it always returns the CRLF file the
installer was built with. `.../main/install.cmd` serves the same bytes once
GitHub's raw cache catches up.

## Use

```powershell
claude            # original 2.1.328, no patches
claude --jb       # patched build + /jailbreak
```

Inside `claude --jb`, type `/jailbreak` to see or set the level:

```text
/jailbreak            show the current level
/jailbreak lowered    default
/jailbreak full       maximum
/jailbreak disabled   off
```

Level changes are applied by the launcher at the **next** `claude --jb` start.

## Uninstall

```powershell
.\install.cmd uninstall
```

That restores `claude.exe` from the untouched `claude-real.exe` and removes the
patched payload and plugin. `.\install.cmd status` prints paths and hashes.

## What gets installed

| Path | Purpose |
|---|---|
| `â€¦\claude-code\bin\claude.exe` | 7.6 KB launcher (replaces the binary) |
| `â€¦\claude-code\bin\claude-real.exe` | untouched original |
| `â€¦\claude-code\bin\claude-jb.exe` | patched copy |
| `â€¦\claude-code\bin\jailbreak-plugin\` | `/jailbreak` command + prompts |

`claude` runs `claude-real.exe`. `claude --jb` runs `claude-jb.exe` with the
plugin loaded and the prompt text appended as a system prompt.

## GUI installer

`gui-installer/` holds a CustomTkinter app (`PorneliusHubertCLI.exe`, built with
PyInstaller). Same install/uninstall logic with a window; see
`gui-installer/README.md`.

## Build from source

```powershell
# 1. launcher
& "C:\Windows\Microsoft.NET\Framework64\v4.0.30319\csc.exe" /nologo /target:exe `
  /platform:anycpu /optimize+ /out:build\claude.exe build\Launcher.cs

# 2. installer (embeds launcher, patch and plugin)
python build\make-installer.py

# 3. GUI
cd gui-installer
python -m pip install customtkinter pyinstaller
python -m PyInstaller --noconfirm --onefile --windowed --name ClaudeCodeJbPatcher `
  --add-data "assets;assets" app.py
```

## How it works

- Claude Code is a Bun standalone executable. The executed strings live in the
  bytecode constant pool; the readable source is appended after it.
- `patch_safeguard_notices.py` replaces those strings with **equal-length**
  text, so file size and Bun module-graph offsets stay valid.
- `build/Launcher.cs` picks the payload and passes `--plugin-dir` and
  `--append-system-prompt-file`.
- The plugin's `UserPromptSubmit` hook only handles the `/jailbreak` command and
  records the level in `%USERPROFILE%\.claude\jailbreak-level`.

The prompt text is delivered as a real system prompt, not hook output, because
Claude Code spills large hook context to a file.

## Layout

```text
install.cmd                  self-contained installer
patch_safeguard_notices.py   equal-length byte patcher
build/
  Launcher.cs                launcher source
  install.ps1                installer logic
  make-installer.py          builds install.cmd
  jb-patch.bin               patch records
  jailbreak-plugin/          command, hook, prompt bodies
gui-installer/
  app.py                     CustomTkinter installer
  test_sandbox.py            patch/uninstall test
  assets/                    launcher, patch, plugin bundle
```

## License

Scripts in this repository are MIT. Claude Code itself is not included and
remains under Anthropic's terms.
