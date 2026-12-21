"""Sandbox test: patch/uninstall a copy, without touching the real install."""

import shutil
import sys
import tempfile
from pathlib import Path

import app as A


def main() -> int:
    if len(sys.argv) > 1:
        source = Path(sys.argv[1]).resolve()
    else:
        target = A.find_claude_bin()
        real = target.parent / "claude-real.exe"
        source = real if real.is_file() else target

    assert source.is_file(), f"stock binary missing: {source}"
    src_sha = A.sha256(source)
    patch_target = A.find_target(src_sha)
    assert patch_target is not None, f"stock hash not supported: {src_sha}"
    print("testing Claude Code", patch_target["version"], "source:", source)

    sandbox = Path(tempfile.mkdtemp(prefix="ccpatch-"))
    fake = sandbox / "claude.exe"
    shutil.copy2(source, fake)
    print("sandbox:", sandbox)

    A.find_claude_bin = lambda: fake          # redirect discovery
    A.running_from_bin = lambda _d: []        # nothing runs from the sandbox

    inst = A.Installer(log=lambda s: print("  " + s))

    info = inst.status()
    assert info["state"] == "stock", info
    assert info["version"] == patch_target["version"], info
    assert info["latest_version"] == A.latest_target()["version"], info
    assert info["upgrade_available"] == (
        patch_target["version"] != A.latest_target()["version"]
    ), info

    inst.install()
    info = inst.status()
    print("after install:", info["state"], info["sha"][:16], info["size"])
    assert info["state"] == "installed", info
    assert info["sha"] == A.LAUNCHER_SHA

    jb = sandbox / "claude-jb.exe"
    assert jb.is_file() and A.sha256(jb) == patch_target["patched_sha256"].upper()
    assert (sandbox / "jailbreak-plugin/hooks/hooks.json").is_file()
    assert (sandbox / "claude-real.exe").is_file()

    inst.install()  # idempotent second run
    assert A.sha256(jb) == patch_target["patched_sha256"].upper()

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
