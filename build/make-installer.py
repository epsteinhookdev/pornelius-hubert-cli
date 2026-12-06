#!/usr/bin/env python3
"""Build the self-contained install.cmd.

Inputs (next to this script):
  claude.exe           - the 6 KB launcher
  jb-patch.bin         - equal-length patch records for 2.1.328
  install.ps1          - the installer logic
  jailbreak-plugin.zip - /jailbreak hook, command, and prompt bodies

Output:
  install.cmd          - one ASCII batch file that embeds all four as base64.

Host install.cmd anywhere; it downloads nothing else.

Usage:
  python make-installer.py
  python make-installer.py --out C:/path/install.cmd
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import textwrap
from pathlib import Path

HERE = Path(__file__).resolve().parent


def b64_lines(path: Path) -> list[str]:
    data = path.read_bytes()
    return textwrap.wrap(base64.b64encode(data).decode("ascii"), 76)


def build(out: Path) -> None:
    launcher = b64_lines(HERE / "claude.exe")
    patch = b64_lines(HERE / "jb-patch.bin")
    ps1 = b64_lines(HERE / "install.ps1")
    plugin = b64_lines(HERE / "jailbreak-plugin.zip")

    lines: list[str] = [
        "@echo off",
        "setlocal EnableExtensions",
        "title Pornelius Hubert CLI installer",
        'set "T=%TEMP%\\claude-jb-%RANDOM%%RANDOM%"',
        'md "%T%" >nul 2>&1',
        'if not exist "%T%" echo ERROR: could not create a temp folder.',
        'if not exist "%T%" exit /b 1',
        'set "ACT=install"',
        'if "%1"=="uninstall" set "ACT=uninstall"',
        'if "%1"=="status" set "ACT=status"',
        "",
    ]

    for line in launcher:
        lines.append(f'echo({line}>>"%T%\\launcher.b64"')
    for line in patch:
        lines.append(f'echo({line}>>"%T%\\patch.b64"')
    for line in ps1:
        lines.append(f'echo({line}>>"%T%\\install-ps1.b64"')
    for line in plugin:
        lines.append(f'echo({line}>>"%T%\\plugin.b64"')

    lines += [
        "",
        'certutil -f -decode "%T%\\launcher.b64" "%T%\\claude-launcher.exe" >nul 2>&1',
        "if errorlevel 1 echo ERROR: could not decode the launcher payload.",
        "if errorlevel 1 exit /b 1",
        'certutil -f -decode "%T%\\patch.b64" "%T%\\jb-patch.bin" >nul 2>&1',
        "if errorlevel 1 echo ERROR: could not decode the patch payload.",
        "if errorlevel 1 exit /b 1",
        'certutil -f -decode "%T%\\install-ps1.b64" "%T%\\install.ps1" >nul 2>&1',
        "if errorlevel 1 echo ERROR: could not decode the PowerShell installer.",
        "if errorlevel 1 exit /b 1",
        'certutil -f -decode "%T%\\plugin.b64" "%T%\\jailbreak-plugin.zip" >nul 2>&1',
        "if errorlevel 1 echo ERROR: could not decode the jailbreak plugin.",
        "if errorlevel 1 exit /b 1",
        "",
        'if exist "%~dp0claude-jb-rebuilt.exe" copy /y "%~dp0claude-jb-rebuilt.exe" "%T%\\claude-jb-rebuilt.exe" >nul 2>&1',
        'if not "%JB_PAYLOAD_URL%"=="" powershell -NoProfile -Command "Invoke-WebRequest -UseBasicParsing \'%JB_PAYLOAD_URL%\' -OutFile \'%T%\\claude-jb-rebuilt.exe\'"',
        "",
        'powershell -NoProfile -ExecutionPolicy Bypass -File "%T%\\install.ps1" %ACT%',
        'set "RC=%ERRORLEVEL%"',
        'rd /s /q "%T%" >nul 2>&1',
        "exit /b %RC%",
    ]

    text = "\r\n".join(lines) + "\r\n"
    out.write_text(text, encoding="ascii", newline="")
    digest = hashlib.sha256(out.read_bytes()).hexdigest()
    print(f"wrote {out} ({out.stat().st_size} bytes)")
    print(f"sha256 {digest}")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out", default=str(HERE / "install.cmd"))
    args = ap.parse_args()
    build(Path(args.out))


if __name__ == "__main__":
    main()
