"""Sandbox test: patch/uninstall a copy, without touching the real install."""

import shutil
import tempfile
from pathlib import Path

import app as A

TARGET = A.find_claude_bin()
REAL = TARGET.parent / "claude-real.exe"
if not REAL.is_file():
    REAL = TARGET


def main() -> int:
    assert REAL.is_file(), "stock binary missing"
    assert A.sha256(REAL) == A.STOCK_SHA, "stock hash mismatch"

    sandbox = Path(tempfile.mkdtemp(prefix="ccpatch-"))
    fake = sandbox / "claude.exe"
    shutil.copy2(REAL, fake)
    print("sandbox:", sandbox)

    A.find_claude_bin = lambda: fake          # redirect discovery
    A.running_from_bin = lambda _d: []        # nothing runs from the sandbox

    inst = A.Installer(log=lambda s: print("  " + s))

    info = inst.status()
    assert info["state"] == "stock", info

    inst.install()
    info = inst.status()
    print("after install:", info["state"], info["sha"][:16], info["size"])
    assert info["state"] == "installed", info
    assert info["sha"] == A.LAUNCHER_SHA

    jb = sandbox / "claude-jb.exe"
    assert jb.is_file() and A.sha256(jb) == A.PATCHED_SHA
    assert (sandbox / "jailbreak-plugin/hooks/hooks.json").is_file()
    assert (sandbox / "claude-real.exe").is_file()

    inst.install()  # idempotent second run
    assert A.sha256(jb) == A.PATCHED_SHA

    inst.uninstall()
    info = inst.status()
    print("after uninstall:", info["state"], info["sha"][:16])
    assert info["state"] == "stock", info
    assert not jb.exists()
    assert not (sandbox / "jailbreak-plugin").exists()
    assert not (sandbox / "claude-real.exe").exists()

    shutil.rmtree(sandbox, ignore_errors=True)
    print("\nALL OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
