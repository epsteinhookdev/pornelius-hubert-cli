"""Claude Code --jb patcher, GUI + CLI.

GUI: CustomTkinter. CLI: app.py --cli install|uninstall|status

The tool patches the *locally installed* @anthropic-ai/claude-code binary.
Nothing is downloaded except an explicit optional npm upgrade when an older
supported version is installed. The patched payload is a byte-for-byte copy of
the stock binary with equal-length string replacements, plus a launcher and a
plugin.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import zipfile
from pathlib import Path

LAUNCHER_SHA = "5E703F22625B0D2DD129FDEE116A4D17768F561DB4C5D29828E33ED15BBE5636"

PATCH_MAGIC = b"JB01"
TARGET_VERSION = "2.1.358"


# ---------------------------------------------------------------- resources

def asset_dir() -> Path:
    if getattr(sys, "frozen", False):
        return Path(getattr(sys, "_MEIPASS", Path(sys.executable).parent))
    return Path(__file__).resolve().parent


def asset(name: str) -> Path:
    return asset_dir() / "assets" / name


def load_targets() -> list[dict]:
    data = json.loads(asset("patches.json").read_text(encoding="utf-8"))
    targets = data.get("targets", [])
    if not targets:
        raise ValueError("patches.json contains no supported builds")
    return targets


def find_target(sha: str) -> dict | None:
    needle = sha.upper()
    for target in load_targets():
        if target["stock_sha256"].upper() == needle:
            return target
    return None


def latest_target() -> dict:
    return load_targets()[0]


# ---------------------------------------------------------------- discovery

def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest().upper()


def find_claude_bin() -> Path:
    candidates: list[Path] = []

    try:
        out = subprocess.run(
            ["where.exe", "claude"], capture_output=True, text=True, timeout=20
        ).stdout
        for line in out.splitlines():
            p = Path(line.strip())
            if p.is_file():
                if p.suffix.lower() == ".exe":
                    candidates.append(p)
                candidates.append(p.parent / "node_modules/@anthropic-ai/claude-code/bin/claude.exe")
    except Exception:
        pass

    try:
        root = subprocess.run(
            ["npm", "root", "-g"], capture_output=True, text=True, timeout=20
        ).stdout.strip().splitlines()
        if root:
            candidates.append(Path(root[0]) / "@anthropic-ai/claude-code/bin/claude.exe")
    except Exception:
        pass

    for env in ("APPDATA", "LOCALAPPDATA"):
        base = os.environ.get(env)
        if base:
            candidates.append(Path(base) / "npm/node_modules/@anthropic-ai/claude-code/bin/claude.exe")

    candidates.append(Path.home() / ".local/bin/claude.exe")

    seen = set()
    for c in candidates:
        key = str(c).lower()
        if key in seen:
            continue
        seen.add(key)
        if c.is_file():
            return c
    raise FileNotFoundError("Claude Code not found (looked in PATH, npm -g, APPDATA)")


def is_launcher(path: Path) -> bool:
    try:
        return path.stat().st_size < 1_000_000
    except OSError:
        return False


def running_from_bin(bin_dir: Path) -> list[str]:
    """Names of processes whose executable lives in bin_dir."""
    hits = []
    try:
        out = subprocess.run(
            ["powershell", "-NoProfile", "-Command",
             "Get-Process | Where-Object { $_.Path } | Select-Object -ExpandProperty Path"],
            capture_output=True, text=True, timeout=20,
        ).stdout
        prefix = str(bin_dir.resolve()).lower().rstrip("\\") + "\\"
        for line in out.splitlines():
            p = line.strip()
            if p and p.lower().startswith(prefix):
                hits.append(Path(p).name)
    except Exception:
        pass
    return sorted(set(hits))


# ---------------------------------------------------------------- patching

def read_patch(path: Path, expected_stock_sha: str | None = None) -> list[tuple[int, bytes]]:
    data = path.read_bytes()
    if len(data) < 40 or data[:4] not in (PATCH_MAGIC, b"JB02"):
        raise ValueError("patch file has a bad header")
    tagged = data[:4] == b"JB02"
    embedded = data[4:36].hex().upper()
    if expected_stock_sha is not None and embedded != expected_stock_sha.upper():
        raise ValueError("patch file targets a different build")
    count = int.from_bytes(data[36:40], "little")
    pos = 40
    records = []
    for _ in range(count):
        if tagged:
            id_len = int.from_bytes(data[pos:pos + 2], "little")
            pos += 2 + id_len
        offset = int.from_bytes(data[pos:pos + 8], "little")
        pos += 8
        length = int.from_bytes(data[pos:pos + 4], "little")
        pos += 4
        records.append((offset, data[pos:pos + length]))
        pos += length
    return records


def apply_patch(target: Path, records: list[tuple[int, bytes]]) -> None:
    with open(target, "r+b") as f:
        for offset, blob in records:
            f.seek(offset)
            f.write(blob)


def upgrade_claude(target: Path, version: str, log=print) -> None:
    """Upgrade the installed npm package to `version` and verify the stock hash."""
    wanted = next((t for t in load_targets() if t["version"] == version), None)
    if wanted is None:
        raise RuntimeError(f"no patch metadata for Claude Code {version}")
    expected = wanted["stock_sha256"].upper()

    npm = shutil.which("npm.cmd") or shutil.which("npm")
    if not npm:
        raise RuntimeError("npm was not found on PATH")

    log(f"upgrading Claude Code to {version} via npm...")
    args = [
        "install", "-g", f"@anthropic-ai/claude-code@{version}",
        "--no-audit", "--no-fund", "--foreground-scripts",
    ]
    if os.name == "nt" and npm.lower().endswith((".cmd", ".bat")):
        command = f'"{npm}" ' + " ".join(args)
        result = subprocess.run(
            command, shell=True, capture_output=True, text=True,
            errors="replace", timeout=900,
        )
    else:
        result = subprocess.run(
            [npm] + args, capture_output=True, text=True,
            errors="replace", timeout=900,
        )
    if result.returncode != 0:
        detail = (result.stderr or result.stdout or "").strip()
        raise RuntimeError(f"npm install failed (exit {result.returncode}): {detail[-1000:]}")

    installed = sha256(target) if target.is_file() else "missing"
    if installed != expected:
        pkg_root = target.parent.parent
        install_cjs = pkg_root / "install.cjs"
        node = shutil.which("node.exe") or shutil.which("node")
        if node and install_cjs.is_file():
            log("running Claude Code postinstall...")
            result = subprocess.run(
                [node, str(install_cjs)], capture_output=True, text=True,
                errors="replace", timeout=900,
            )
            if result.returncode != 0:
                detail = (result.stderr or result.stdout or "").strip()
                raise RuntimeError(
                    f"Claude Code postinstall failed (exit {result.returncode}): {detail[-1000:]}"
                )
            installed = sha256(target) if target.is_file() else "missing"

    if installed != expected:
        raise RuntimeError(
            f"upgrade did not produce Claude Code {version} (found {installed[:16]})"
        )
    log(f"upgraded to Claude Code {version}")


# ---------------------------------------------------------------- actions

class Installer:
    def __init__(self, log=print):
        self.log = log

    def status(self) -> dict:
        target = find_claude_bin()
        bin_dir = target.parent
        real = bin_dir / "claude-real.exe"
        jb = bin_dir / "claude-jb.exe"
        latest_version = latest_target()["version"]

        info = {
            "target": str(target),
            "bin_dir": str(bin_dir),
            "size": target.stat().st_size,
            "sha": sha256(target),
            "launcher": is_launcher(target),
            "real": real.is_file(),
            "jb": jb.is_file(),
            "plugin": (bin_dir / "jailbreak-plugin/hooks/hooks.json").is_file(),
            "running": running_from_bin(bin_dir),
            "state": "unknown",
            "version": None,
            "latest_version": latest_version,
            "upgrade_available": False,
        }
        target_info = find_target(info["sha"])
        if target_info:
            info["version"] = target_info["version"]
        if info["launcher"]:
            info["state"] = "installed" if (info["real"] and info["jb"]) else "broken"
            if real.is_file():
                real_info = find_target(sha256(real))
                if real_info:
                    info["version"] = real_info["version"]
        elif target_info:
            info["state"] = "stock"
        else:
            info["state"] = "unsupported"
        if info["version"] and info["version"] != latest_version:
            info["upgrade_available"] = True
        return info

    def install(self, upgrade: bool = False) -> None:
        target = find_claude_bin()
        bin_dir = target.parent
        real = bin_dir / "claude-real.exe"
        jb = bin_dir / "claude-jb.exe"
        plugin_dir = bin_dir / "jailbreak-plugin"

        self.log(f"target: {target}")

        busy = running_from_bin(bin_dir)
        if busy:
            raise RuntimeError(f"close Claude Code first ({', '.join(busy)})")

        if is_launcher(target):
            if not real.is_file():
                raise RuntimeError("claude.exe is already the launcher but claude-real.exe is missing")
            source = real
        else:
            source = target

        src_sha = sha256(source)
        patch_target = find_target(src_sha)
        if patch_target is None:
            supported = ", ".join(t["version"] for t in load_targets())
            raise RuntimeError(
                f"expected Claude Code {supported} (unsupported build {src_sha[:12]}...)"
            )

        latest = latest_target()
        if patch_target["version"] != latest["version"]:
            self.log(
                f"Claude Code {patch_target['version']} is installed; "
                f"newer {latest['version']} is available"
            )
            if upgrade:
                try:
                    upgrade_claude(target, latest["version"], self.log)
                except Exception as exc:
                    self.log(f"upgrade failed: {exc}")
                    self.log(f"continuing with installed Claude Code {patch_target['version']}")
                if is_launcher(target):
                    if not real.is_file():
                        raise RuntimeError(
                            "claude.exe is the launcher but claude-real.exe is missing after upgrade"
                        )
                    source = real
                else:
                    source = target
                src_sha = sha256(source)
                patch_target = find_target(src_sha)
                if patch_target is None:
                    supported = ", ".join(t["version"] for t in load_targets())
                    raise RuntimeError(
                        f"expected Claude Code {supported} after upgrade (found {src_sha[:12]}...)"
                    )

        self.log(f"building patch for Claude Code {patch_target['version']}")
        self.log("copying clean original")
        if (not real.is_file()) or sha256(real) != patch_target["stock_sha256"].upper():
            shutil.copy2(source, real)

        self.log("building patched payload")
        shutil.copy2(source, jb)
        records = read_patch(asset(patch_target["patch"]), patch_target["stock_sha256"])
        apply_patch(jb, records)
        if jb.stat().st_size != source.stat().st_size:
            raise RuntimeError("patched binary changed size")
        if sha256(jb) != patch_target["patched_sha256"].upper():
            raise RuntimeError("patched binary hash mismatch")
        shutil.copy2(asset(patch_target["patch"]), bin_dir / "jb-patch.bin")
        applied = bin_dir / "claude-jb.applied"
        if applied.exists():
            applied.unlink()

        self.log("installing jailbreak plugin")
        if plugin_dir.is_dir():
            shutil.rmtree(plugin_dir)
        with zipfile.ZipFile(asset("jailbreak-plugin.zip")) as z:
            z.extractall(bin_dir)
        if not (plugin_dir / "hooks/hooks.json").is_file():
            raise RuntimeError("plugin did not unpack correctly")

        self.log("installing launcher")
        launcher = asset("launcher.exe")
        if sha256(launcher) != LAUNCHER_SHA:
            raise RuntimeError("embedded launcher hash mismatch")
        try:
            shutil.copy2(launcher, target)
        except PermissionError:
            # A running claude holds the file; renaming works on Windows.
            prev = bin_dir / "claude.exe.prev"
            if prev.exists():
                prev.unlink()
            target.rename(prev)
            shutil.copy2(launcher, target)

        self.log("done")

    def uninstall(self) -> None:
        target = find_claude_bin()
        bin_dir = target.parent
        real = bin_dir / "claude-real.exe"
        jb = bin_dir / "claude-jb.exe"
        plugin_dir = bin_dir / "jailbreak-plugin"

        busy = running_from_bin(bin_dir)
        if busy:
            raise RuntimeError(f"close Claude Code first ({', '.join(busy)})")

        if not is_launcher(target):
            self.log("already stock; nothing to restore")
            return

        if not real.is_file():
            raise RuntimeError("claude-real.exe missing; reinstall Claude Code")

        self.log("restoring original binary")
        shutil.copy2(real, target)
        for path in (jb, real, bin_dir / "jb-patch.bin", bin_dir / "claude-jb.applied"):
            if path.exists():
                path.unlink()
        if plugin_dir.is_dir():
            shutil.rmtree(plugin_dir)
        self.log("done")


# ---------------------------------------------------------------- GUI

def run_gui() -> None:
    import customtkinter as ctk
    from tkinter import messagebox

    ctk.set_appearance_mode("dark")
    ctk.set_default_color_theme("dark-blue")

    app = ctk.CTk()
    app.title("Claude Code \u2014 jb patcher")
    app.geometry("760x620")
    app.minsize(680, 560)

    log_queue: list[str] = []
    busy = {"v": False}
    current_info = {"v": None}

    header = ctk.CTkLabel(
        app, text="Pornelius Hubert CLI",
        font=ctk.CTkFont(size=24, weight="bold"),
    )
    header.pack(padx=24, pady=(22, 2), anchor="w")

    sub = ctk.CTkLabel(
        app,
        text="Patches your local Claude Code 2.1.328 / 2.1.353 / 2.1.354 / 2.1.355 / 2.1.356 / 2.1.357 / 2.1.358 install. Optional upgrade via npm.",
        font=ctk.CTkFont(size=13),
        text_color="#9aa0aa",
    )
    sub.pack(padx=24, anchor="w")

    card = ctk.CTkFrame(app, corner_radius=12)
    card.pack(fill="x", padx=20, pady=16)

    state_label = ctk.CTkLabel(card, text="checking...", font=ctk.CTkFont(size=15, weight="bold"))
    state_label.pack(anchor="w", padx=18, pady=(14, 2))

    path_label = ctk.CTkLabel(card, text="", font=ctk.CTkFont(size=12), text_color="#9aa0aa", wraplength=690, justify="left")
    path_label.pack(anchor="w", padx=18)

    hash_label = ctk.CTkLabel(card, text="", font=ctk.CTkFont(size=11), text_color="#6f7682")
    hash_label.pack(anchor="w", padx=18, pady=(2, 14))

    bar = ctk.CTkProgressBar(app, mode="indeterminate")
    bar.pack(fill="x", padx=24, pady=(0, 8))
    bar.set(0)

    buttons = ctk.CTkFrame(app, fg_color="transparent")
    buttons.pack(fill="x", padx=20)

    btn_install = ctk.CTkButton(buttons, text="Install patch", height=40, corner_radius=10)
    btn_install.pack(side="left", padx=(0, 10), expand=True, fill="x")

    btn_remove = ctk.CTkButton(buttons, text="Uninstall", height=40, corner_radius=10,
                               fg_color="#3a3f4b", hover_color="#4a505e")
    btn_remove.pack(side="left", padx=(0, 10), expand=True, fill="x")

    btn_refresh = ctk.CTkButton(buttons, text="Refresh", height=40, corner_radius=10,
                                fg_color="#2b2f38", hover_color="#3a3f4b")
    btn_refresh.pack(side="left", expand=True, fill="x")

    log_box = ctk.CTkTextbox(app, corner_radius=10, font=ctk.CTkFont(family="Consolas", size=12))
    log_box.pack(fill="both", expand=True, padx=20, pady=(14, 18))
    log_box.configure(state="disabled")

    def log(text: str) -> None:
        log_queue.append(text)

    installer = Installer(log=log)

    def drain() -> None:
        if log_queue:
            log_box.configure(state="normal")
            for line in log_queue:
                log_box.insert("end", line + "\n")
            log_queue.clear()
            log_box.see("end")
            log_box.configure(state="disabled")
        app.after(120, drain)

    def set_busy(value: bool) -> None:
        busy["v"] = value
        state = "disabled" if value else "normal"
        for b in (btn_install, btn_remove, btn_refresh):
            b.configure(state=state)
        if value:
            bar.start()
        else:
            bar.stop()
            bar.set(0)

    def refresh() -> None:
        def work():
            try:
                info = installer.status()
            except Exception as exc:
                current_info["v"] = None
                state_label.configure(text="Claude Code not found", text_color="#ff6b6b")
                path_label.configure(text=str(exc))
                hash_label.configure(text="")
                btn_install.configure(text="Install patch")
                return
            current_info["v"] = info
            version = info.get("version") or "supported"
            latest = info.get("latest_version") or version
            if info.get("upgrade_available"):
                stock_text = f"Original {version} — upgrade to {latest} available"
                installed_text = f"Patched {version} — upgrade to {latest} available"
            else:
                stock_text = f"Original {version} — not patched"
                installed_text = "Patched — ready"
            mapping = {
                "stock": (stock_text, "#f0b429"),
                "installed": (installed_text, "#4ade80"),
                "broken": ("Broken install — run Install again", "#ff6b6b"),
                "unsupported": ("Unsupported binary version", "#ff6b6b"),
                "unknown": ("Unknown", "#9aa0aa"),
            }
            text, colour = mapping.get(info["state"], ("Unknown", "#9aa0aa"))
            if info["running"]:
                text += "  (Claude Code is running)"
            state_label.configure(text=text, text_color=colour)
            path_label.configure(text=info["target"])
            hash_label.configure(text=f"sha256 {info['sha'][:32]}…   {info['size']:,} bytes")
            btn_install.configure(text="Upgrade + install patch" if info.get("upgrade_available") else "Install patch")

        threading.Thread(target=work, daemon=True).start()

    def run_action(kind: str) -> None:
        if busy["v"]:
            return

        upgrade = False
        if kind == "install":
            info = current_info.get("v")
            if info and info.get("upgrade_available"):
                upgrade = messagebox.askyesno(
                    "Upgrade Claude Code?",
                    f"Claude Code {info.get('version')} is installed.\n\n"
                    f"Upgrade to {info.get('latest_version')} via npm, then install the patch?\n\n"
                    f"Choose No to patch Claude Code {info.get('version')} without upgrading.",
                    parent=app,
                )

        def work():
            set_busy(True)
            try:
                if kind == "install":
                    installer.install(upgrade=upgrade)
                else:
                    installer.uninstall()
                log("")
                log("finished successfully")
            except Exception as exc:
                log(f"ERROR: {exc}")
                app.after(0, lambda: messagebox.showerror("Failed", str(exc)))
            finally:
                set_busy(False)
                refresh()

        threading.Thread(target=work, daemon=True).start()

    btn_install.configure(command=lambda: run_action("install"))
    btn_remove.configure(command=lambda: run_action("uninstall"))
    btn_refresh.configure(command=refresh)

    drain()
    refresh()
    app.mainloop()


# ---------------------------------------------------------------- main

def _attach_console() -> None:
    """A windowed exe has no stdout; reuse the inherited handle for --cli."""
    if sys.platform != "win32":
        return
    try:
        import ctypes
        import msvcrt

        k32 = ctypes.windll.kernel32

        # A pipe or an existing console both arrive as an inherited handle.
        for std_id, name in ((-11, "stdout"), (-12, "stderr")):
            handle = k32.GetStdHandle(std_id)
            if not handle or handle == ctypes.c_void_p(-1).value:
                continue
            try:
                fd = msvcrt.open_osfhandle(handle, 0)
                stream = open(fd, "w", encoding="utf-8", buffering=1, closefd=False)
            except OSError:
                continue
            if name == "stdout":
                sys.stdout = stream
            else:
                sys.stderr = stream

        if sys.stdout is None:
            if k32.AttachConsole(-1):
                sys.stdout = open("CONOUT$", "w", encoding="utf-8", buffering=1)
                sys.stderr = open("CONOUT$", "w", encoding="utf-8", buffering=1)
    except Exception:
        pass

    if sys.stdout is None:
        sys.stdout = open(os.devnull, "w")
    if sys.stderr is None:
        sys.stderr = open(os.devnull, "w")


def main() -> int:
    argv = sys.argv[1:]
    if argv and argv[0] == "--cli":
        _attach_console()
        action = argv[1] if len(argv) > 1 else "status"
        upgrade = action == "upgrade" or "--upgrade" in argv[2:]
        if action == "upgrade":
            action = "install"
        inst = Installer(log=lambda s: print(s, flush=True))
        try:
            if action == "install":
                inst.install(upgrade=upgrade)
                print("OK installed")
                return 0
            if action == "uninstall":
                inst.uninstall()
                print("OK uninstalled")
                return 0
            info = inst.status()
            for k, v in info.items():
                print(f"{k}: {v}")
            return 0
        except Exception as exc:
            print(f"ERROR: {exc}", file=sys.stderr)
            return 1

    run_gui()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
