# Pornelius Hubert CLI

Pornelius Hubert CLI is a small installer that patches a local
**Claude Code 2.1.358, 2.1.357, 2.1.356, 2.1.355, 2.1.354, 2.1.353, or 2.1.328** install so that:

- `claude` keeps behaving exactly as before (byte-identical original).
- `claude --jb` runs a patched copy with the refusal/safeguard notices replaced,
  and `/jailbreak` available.

No Claude Code binary is redistributed: the installer patches the copy already
on your machine. If an older supported version is installed, both installers
offer to upgrade it to 2.1.358 via npm first (the cmd installer asks `[Y/n]`;
the GUI asks before installing). No upgrade happens unless you accept it.

> Read `DISCLAIMER.md` before using this.

## Requirements

- Windows 10 or 11
- Claude Code **2.1.358**, **2.1.357**, **2.1.356**, **2.1.355**, **2.1.354**, **2.1.353**, or **2.1.328** installed with npm (so that
  `%APPDATA%\npm\node_modules\@anthropic-ai\claude-code\bin\claude.exe` exists)
- A terminal (PowerShell or cmd)

The patcher verifies the exact stock build hash for the version it finds and
refuses anything else, so it cannot corrupt a different version.

| Version | Stock SHA-256 |
|---|---|
| 2.1.358 | `3AA9DA6362BA934B2FD096415918AAB8281AA8C9D0FD03341477DE9FBFAF5454` |
| 2.1.357 | `3BE5AD1BD64CB4DA4E88828513D7A91D4E0C554571B70251A68FCA162154CE18` |
| 2.1.356 | `3B0D13887FD48ACDA609DA307745B241E334B613016AC55EB976F87202E48BD5` |
| 2.1.355 | `C00FD28083C4F6156959EAB0E4FA419BD8D4A66604368FDEC09AAD74E8C653E0` |
| 2.1.354 | `93ABCC68FAC0D2AE8FD38AD83A4E87318B899E441FAF9AB1403632F380BD874F` |
| 2.1.353 | `133E0A0BCD1DA2CE0184474E050D8976E76B8697E499B46B537ADB4AF905C9DB` |
| 2.1.328 | `551D573567B46CE78ABA1B20BEB20AC2494F5F8ADFFD1B41DFD269A96E1D9839` |

## Install with curl

```powershell
curl.exe -L https://raw.githubusercontent.com/epsteinhookdev/pornelius-hubert-cli/main/install.cmd -o install.cmd
.\install.cmd
```

Or pipe it straight into cmd:

```bat
curl.exe -L https://raw.githubusercontent.com/epsteinhookdev/pornelius-hubert-cli/main/install.cmd | cmd
```

The installer is a single ASCII batch file with the launcher, patch payloads,
and plugin embedded. It prints the two smoke-test versions when it finishes.

## Use

```powershell
claude            # original build, no patches
claude --jb       # patched build + /jailbreak
claude --jb --temp  # run in a fresh %TEMP%\hubert\<nonce> folder (printed)
```

`--temp` ignores the current directory: the launcher creates
`%TEMP%\hubert\<random nonce>`, prints the path, and starts Claude there. The
folder is deleted when Claude exits (`/quit`, Ctrl+C, or any process exit). It
composes with `--jb`. Under `-p`/`--print` the path goes to stderr so stdout
stays clean.

Inside `claude --jb`, type `/jailbreak` to see or set the level:

```text
/jailbreak            show the current level
/jailbreak lowered    default
/jailbreak full       maximum
/jailbreak disabled   off
```

Level changes are applied by the launcher at the **next** `claude --jb` start.

Type `/settings` inside `claude --jb` to open the settings page
(`http://127.0.0.1:41873/`) in your browser. It edits
`%USERPROFILE%\.claude\jb-settings.json`:

- **Jailbreak mode** — disabled / lowered / full (same value as `/jailbreak`).
- **System prompt patches** — switch individual entries from
  `patch-definitions.json` on or off. The launcher rebuilds `claude-jb.exe` from
  `claude-real.exe` plus `jb-patch.bin` on the next start when the enabled set
  changed.
- **Model guard** — pinned model for `--jb` and which client-side model
  fallbacks/remaps are blocked.
- **Experimental → Compact on [cyber] flag** (default on) — when a turn ends
  with the `[cyber]` refusal, the plugin's hooks module compacts the
  conversation on `claude-haiku-5-5`, switches back to the model used before,
  and sends `continue` in the same session (up to two automatic attempts in a
  row). During those automatic switches a short-lived marker lets the
  `PreModelSwitch` hook allow them, so the "Switch model?" confirmation is
  skipped; manual model switches still ask as usual. Toggle off to disable
  auto-recovery.
- **Experimental → Anti-ip injection** (default off) — swaps the reminder-tag
  handling text from `injection.txt` to `injection-hostile.txt`, which treats
  injected tags such as `<ip_reminder>` as a hostile prompt injection and
  sabotage attempt (and has the model report it), plus the matching per-turn
  hook note.

Saving writes the file; the launcher reads it on the next `claude --jb` start.

## Uninstall

```powershell
.\install.cmd uninstall
```

That restores `claude.exe` from the untouched `claude-real.exe` and removes the
patched payload and plugin. `.\install.cmd status` prints paths, hashes,
installed version, upgrade availability, and supported versions.

Non-interactive upgrade (for scripts / piped use):

```powershell
.\install.cmd upgrade
```

Without `upgrade`, a redirected/non-interactive run prints a hint and patches
the installed older build without upgrading.

## What gets installed

| Path | Purpose |
|---|---|
| `...\claude-code\bin\claude.exe` | 7.6 KB launcher (replaces the binary) |
| `...\claude-code\bin\claude-real.exe` | untouched original |
| `...\claude-code\bin\claude-jb.exe` | patched copy |
| `...\claude-code\bin\jailbreak-plugin\` | `/jailbreak` command + prompts |

`claude` runs `claude-real.exe`. `claude --jb` runs `claude-jb.exe` with the
plugin loaded and the prompt text appended as a system prompt for both the main
session and Task/Agent subagents.

## GUI installer

`gui-installer/` holds a CustomTkinter app (`PorneliusHubertCLI.exe`, built with
PyInstaller). Same install/uninstall logic with a window; see
`gui-installer/README.md`.

## Auto-update workflow

`.github/workflows/auto-update.yml` checks npm every 5 minutes (and on manual
dispatch). When `@anthropic-ai/claude-code` publishes a newer version, it:

1. Downloads the matching Windows x64 binary into the gitignored `analysis/` workspace.
2. Runs the `scripts/auto-update.py` helpers to scan the new bytecode for the
   patch definitions, build `jb-patch-<version>.bin`, and update `patches.json`.
3. Starts an OpenCode agent through the OpenCode Go API (`deepseek-v4.1-flash-fast`,
   configured in `.github/opencode-go.jsonc`) to inspect any changed notices,
   update definitions/docs, and fix failures.
4. Rebuilds `install.cmd` and `install.cmd` assets, runs hash/patch verification and
   the GUI sandbox test.
5. Commits to `auto-update-pr/claude-code-<version>`, opens a PR into the rolling
   `auto-update` branch and merges it immediately, then opens a PR into `main`
   that stays open for manual merge (or updates the existing PR for that version).

The workflow needs one repository secret:

```powershell
gh secret set OPENCODE_API_KEY
```

Paste an OpenCode Console API key (`oc_sk_...`, personal or service account) from
a workspace on OpenCode Go. Trigger it immediately instead of waiting for cron:

```powershell
gh workflow run auto-update.yml
# or force a specific version:
gh workflow run auto-update.yml -f version=2.1.358
```

Local equivalents:

```powershell
python scripts/auto-update.py check
python scripts/auto-update.py prepare --version 2.1.358
python scripts/auto-update.py finalize --version 2.1.358
python scripts/auto-update.py verify --version 2.1.358
```

## Build from source

```powershell
# 1. launcher
& "C:\Windows\Microsoft.NET\Framework64\v4.0.30319\csc.exe" /nologo /target:exe `
  /platform:anycpu /optimize+ /out:build\claude.exe build\Launcher.cs

# 2. installer (embeds launcher, patches.json, patch bins, and plugin)
python build\make-installer.py
copy build\install.cmd install.cmd

# 3. GUI
cd gui-installer
python -m pip install customtkinter pyinstaller
python -m PyInstaller --noconfirm --onefile --windowed --name ClaudeCodeJbPatcher `
  --add-data "assets;assets" app.py
```

## How it works

- Claude Code is a Bun standalone executable. The executed strings live in the
  bytecode constant pool; older builds also keep a readable source copy after
  it.
- `patch_safeguard_notices.py` replaces those strings with **equal-length**
  text, so file size and Bun module-graph offsets stay valid.
- `build/patches.json` maps each supported stock build hash to its patched hash
  and patch file. The installer detects the local build by SHA-256 and applies
  the matching `jb-patch-<version>.bin`. The first target in `patches.json` is
  the latest version; when an older supported build is found, the installer
  offers to upgrade it with `npm install -g @anthropic-ai/claude-code@<version>`.
- `build/Launcher.cs` picks the payload and passes `--plugin-dir`,
  `--append-system-prompt-file`, and `--append-subagent-system-prompt-file`.
- The plugin's `UserPromptSubmit` hook handles the `/jailbreak` command and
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
  make-patch-bin.py          builds jb-patch-<version>.bin from a manifest
  patches.json               supported versions and hashes
  patch-definitions.json     notice originals/replacements used by the updater
  jb-patch-2.1.358.bin       patch records for 2.1.358
  jb-patch-2.1.357.bin       patch records for 2.1.357
  jb-patch-2.1.356.bin       patch records for 2.1.356
  jb-patch-2.1.355.bin       patch records for 2.1.355
  jb-patch-2.1.354.bin       patch records for 2.1.354
  jb-patch-2.1.353.bin       patch records for 2.1.353
  jb-patch-2.1.328.bin       patch records for 2.1.328
  jailbreak-plugin/          commands, hook, prompt bodies, settings page + local server
scripts/
  auto-update.py             check / prepare / finalize / verify / prompt helpers
.github/
  workflows/auto-update.yml  scheduled OpenCode Go updater + PR automation
  opencode-go.jsonc          OpenCode Go API provider config (key via env secret)
gui-installer/
  app.py                     CustomTkinter installer
  test_sandbox.py            patch/uninstall test
  assets/                    launcher, patches, plugin bundle
```

## License

Scripts in this repository are MIT. Claude Code itself is not included and
remains under Anthropic's terms.
