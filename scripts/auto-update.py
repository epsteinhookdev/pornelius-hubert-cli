#!/usr/bin/env python3
"""Auto-update helper for the Pornelius Hubert CLI repository.

Subcommands:
  check    Compare the latest npm @anthropic-ai/claude-code version with patches.json.
  prepare  Download a new stock build, analyze it, build the JB01 patch, update patches.json.
  finalize Sync assets and rebuild install.cmd.
  verify   Verify the full patch/installer pipeline for a version.
  prompt   Print the task prompt handed to the OpenCode Go updater agent.
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import json
import os
import shutil
import struct
import subprocess
import sys
import tarfile
import tempfile
import urllib.parse
import urllib.request
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
BUILD = REPO / "build"
ASSETS = REPO / "gui-installer" / "assets"
DEFINITIONS = BUILD / "patch-definitions.json"
PATCH_CONFIG = BUILD / "patches.json"
REGISTRY = "https://registry.npmjs.org"
PACKAGE = "@anthropic-ai/claude-code"
PLATFORM_PACKAGE = "@anthropic-ai/claude-code-win32-x64"
USER_AGENT = "pornelius-hubert-cli-updater/1.0"
PATCH_MAGIC = b"JB01"


def log(message: str = "") -> None:
    print(message, flush=True)


def fail(message: str) -> None:
    print(f"ERROR: {message}", file=sys.stderr, flush=True)
    raise SystemExit(1)


def fetch_json(url: str) -> dict:
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(request, timeout=60) as response:
        return json.loads(response.read().decode("utf-8"))


def fetch_version(package: str, version: str) -> dict:
    encoded = urllib.parse.quote(package, safe="@")
    return fetch_json(f"{REGISTRY}/{encoded}/{urllib.parse.quote(version)}")


def fetch_latest_version() -> str:
    encoded = urllib.parse.quote(PACKAGE, safe="@")
    metadata = fetch_json(f"{REGISTRY}/{encoded}/latest")
    version = str(metadata.get("version", "")).strip()
    if not version:
        fail("npm registry returned no latest version")
    return version


def download_file(url: str, dest: Path, integrity: str | None = None) -> Path:
    dest.parent.mkdir(parents=True, exist_ok=True)
    expected_algo = None
    expected_digest = None
    if integrity and "-" in integrity:
        expected_algo, b64 = integrity.split("-", 1)
        if expected_algo in ("sha512", "sha256", "sha1"):
            expected_digest = base64.b64decode(b64)
    h = hashlib.new(expected_algo) if expected_algo else None
    log(f"downloading {url}")
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(request, timeout=300) as response, open(dest, "wb") as out:
        while True:
            chunk = response.read(1024 * 1024)
            if not chunk:
                break
            out.write(chunk)
            if h is not None:
                h.update(chunk)
    if h is not None and h.digest() != expected_digest:
        dest.unlink(missing_ok=True)
        fail(f"integrity mismatch for {url}")
    return dest


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest().upper()


def download_stock_binary(version: str, build_dir: Path, force: bool = False) -> Path:
    target = build_dir / "claude-real.exe"
    if target.is_file() and target.stat().st_size > 1_000_000 and not force:
        log(f"reusing stock binary: {target}")
        return target
    metadata = fetch_version(PLATFORM_PACKAGE, version)
    dist = metadata.get("dist") or {}
    tarball_url = dist.get("tarball")
    if not tarball_url:
        fail(f"no tarball URL for {PLATFORM_PACKAGE}@{version}")
    tgz = build_dir / f"claude-code-win32-x64-{version}.tgz"
    download_file(tarball_url, tgz, dist.get("integrity"))
    build_dir.mkdir(parents=True, exist_ok=True)
    with tarfile.open(tgz, "r:gz") as archive:
        member = None
        for info in archive.getmembers():
            if info.isfile() and info.name.lower().endswith("/claude.exe"):
                member = info
                break
        if member is None:
            fail("claude.exe was not found inside the npm tarball")
        extracted = archive.extractfile(member)
        if extracted is None:
            fail("could not extract claude.exe from tarball")
        with open(target, "wb") as out:
            shutil.copyfileobj(extracted, out)
    tgz.unlink(missing_ok=True)
    target.chmod(0o755)
    log(f"stock binary: {target} ({target.stat().st_size} bytes)")
    return target


def find_all(data: bytes, needle: bytes) -> list[int]:
    offsets: list[int] = []
    start = 0
    while True:
        pos = data.find(needle, start)
        if pos < 0:
            return offsets
        offsets.append(pos)
        start = pos + 1


def encodings_for(text: str):
    seen: set[bytes] = set()
    for encoding in ("latin-1", "utf-16le", "utf-8"):
        try:
            encoded = text.encode(encoding)
        except UnicodeEncodeError:
            continue
        if encoded in seen:
            continue
        seen.add(encoded)
        yield encoding, encoded


def load_definitions() -> dict:
    if not DEFINITIONS.is_file():
        fail(f"missing definitions file: {DEFINITIONS}")
    return json.loads(DEFINITIONS.read_text(encoding="utf-8"))


def load_patch_config() -> dict:
    if PATCH_CONFIG.is_file():
        return json.loads(PATCH_CONFIG.read_text(encoding="utf-8"))
    return {"targets": []}


def write_json_both(path_a: Path, path_b: Path, data: dict) -> None:
    text = json.dumps(data, indent=2, ensure_ascii=False) + "\n"
    path_a.write_text(text, encoding="utf-8", newline="\n")
    path_b.parent.mkdir(parents=True, exist_ok=True)
    path_b.write_text(text, encoding="utf-8", newline="\n")


def compute_regions(data: bytes, definitions: dict) -> dict:
    markers = find_all(data, b"---- Bun! ----")
    if not markers:
        fail("could not find the Bun standalone trailer marker")
    runtime_end = markers[0]
    trailer = markers[-1]
    source_start = len(data)
    upper_candidates: list[int] = []
    upper_threshold = int(len(data) * 0.6)
    for entry in definitions["entries"]:
        for _encoding, encoded in encodings_for(entry["original"]):
            for offset in find_all(data, encoded):
                if offset > upper_threshold:
                    upper_candidates.append(offset)
    if upper_candidates:
        source_start = min(upper_candidates)
    return {"runtime_end": runtime_end, "source_start": source_start, "trailer": trailer}


def scan_manifest(version: str, stock_path: Path, data: bytes, definitions: dict) -> tuple[dict, list[str]]:
    regions = compute_regions(data, definitions)
    source_start = int(regions["source_start"])
    entries = []
    missing: list[str] = []

    for definition in definitions["entries"]:
        entry = dict(definition)
        original = entry["original"]
        encoding_sets = []
        for encoding, encoded in encodings_for(original):
            offsets = find_all(data, encoded)
            if offsets:
                encoding_sets.append({"encoding": encoding, "offsets": offsets})
        found = sum(len(item["offsets"]) for item in encoding_sets)
        offsets = sorted(off for item in encoding_sets for off in item["offsets"])
        entry["encodings"] = encoding_sets
        entry["found"] = found
        entry["offsets"] = offsets
        entry["bytecode_offsets"] = [off for off in offsets if off < source_start]
        entry["source_offsets"] = [off for off in offsets if off >= source_start]
        if encoding_sets:
            entry["encoding"] = encoding_sets[0]["encoding"]
        if found == 0 and not entry.get("optional"):
            missing.append(entry["id"])
        entries.append(entry)

    manifest = {
        "target": {
            "path": str(stock_path),
            "version": version,
            "size": len(data),
            "sha256": hashlib.sha256(data).hexdigest(),
        },
        "regions": regions,
        "policy": definitions.get("policy", ""),
        "entries": entries,
    }
    return manifest, missing


def run_command(command: list[str], cwd: Path = REPO) -> str:
    log("$ " + " ".join(str(part) for part in command))
    result = subprocess.run(command, cwd=str(cwd), capture_output=True, text=True)
    if result.stdout:
        log(result.stdout.rstrip())
    if result.stderr:
        print(result.stderr.rstrip(), file=sys.stderr, flush=True)
    if result.returncode != 0:
        fail(f"command failed with exit code {result.returncode}: {' '.join(command)}")
    return result.stdout


def patch_bin_records(path: Path) -> tuple[bytes, list[tuple[str, int, bytes]]]:
    data = path.read_bytes()
    if len(data) < 40 or data[:4] not in (b"JB01", b"JB02"):
        fail(f"bad patch header: {path}")
    tagged = data[:4] == b"JB02"
    stock_hash = data[4:36]
    count = struct.unpack_from("<I", data, 36)[0]
    pos = 40
    records = []
    for _ in range(count):
        entry_id = ""
        if tagged:
            if pos + 2 > len(data):
                fail(f"truncated patch records: {path}")
            id_len = struct.unpack_from("<H", data, pos)[0]
            pos += 2
            entry_id = data[pos : pos + id_len].decode("utf-8")
            pos += id_len
        if pos + 12 > len(data):
            fail(f"truncated patch records: {path}")
        offset, length = struct.unpack_from("<QI", data, pos)
        pos += 12
        records.append((entry_id, offset, data[pos : pos + length]))
        pos += length
    if pos != len(data):
        fail(f"trailing bytes in patch file: {path}")
    return stock_hash, records


def apply_records(stock: Path, dest: Path, records: list[tuple]) -> None:
    shutil.copy2(stock, dest)
    with open(dest, "r+b") as f:
        for record in records:
            offset, blob = record[-2], record[-1]
            f.seek(offset)
            f.write(blob)


def version_from_targets() -> tuple[str | None, dict]:
    config = load_patch_config()
    targets = config.get("targets") or []
    if not targets:
        return None, config
    return str(targets[0].get("version", "")), config


def write_github_output(values: dict) -> None:
    output = os.environ.get("GITHUB_OUTPUT")
    if not output:
        return
    with open(output, "a", encoding="utf-8") as f:
        for key, value in values.items():
            f.write(f"{key}={value}\n")


def cmd_check(args: argparse.Namespace) -> int:
    current, _config = version_from_targets()
    requested = args.version or os.environ.get("REQUESTED_VERSION", "").strip()
    if requested:
        fetch_version(PACKAGE, requested)
        wanted = requested
    else:
        wanted = fetch_latest_version()
    needs_update = wanted != current
    log(f"current: {current}")
    log(f"latest/target: {wanted}")
    log(f"needs_update: {str(needs_update).lower()}")
    write_github_output({
        "current_version": current or "",
        "new_version": wanted,
        "needs_update": "true" if needs_update else "false",
    })
    return 0


def cmd_prepare(args: argparse.Namespace) -> int:
    version = args.version.strip()
    if not version:
        fail("--version is required")
    fetch_version(PACKAGE, version)
    definitions = load_definitions()
    analysis_dir = REPO / "analysis" / f"claude-code-{version}"
    build_dir = analysis_dir / "build"
    build_dir.mkdir(parents=True, exist_ok=True)
    stock = download_stock_binary(version, build_dir, force=args.force_download)
    data = stock.read_bytes()
    manifest, missing = scan_manifest(version, stock, data, definitions)
    manifest_path = analysis_dir / "jb-patch.json"
    result_path = analysis_dir / "prepare-result.json"
    manifest_path.write_text(json.dumps(manifest, indent=2, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n")

    if missing:
        result = {
            "status": "missing_definitions",
            "version": version,
            "stock_sha256": sha256_file(stock),
            "missing": missing,
            "regions": manifest["regions"],
            "stock_path": str(stock),
            "message": "Update build/patch-definitions.json for the listed notices, then rerun prepare.",
        }
        result_path.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8", newline="\n")
        log(f"missing definitions for {version}: {', '.join(missing)}")
        log(f"details: {result_path}")
        return 2

    launcher = ASSETS / "launcher.exe"
    if launcher.is_file():
        shutil.copy2(launcher, build_dir / "claude.exe")
    plugin_source = BUILD / "jailbreak-plugin"
    plugin_target = build_dir / "jailbreak-plugin"
    if plugin_source.is_dir():
        if plugin_target.exists():
            shutil.rmtree(plugin_target)
        shutil.copytree(plugin_source, plugin_target)
    plugin_zip = ASSETS / "jailbreak-plugin.zip"
    if plugin_zip.is_file():
        shutil.copy2(plugin_zip, build_dir / "jailbreak-plugin.zip")

    jb = build_dir / "claude-jb.exe"
    shutil.copy2(stock, jb)
    run_command([
        sys.executable, str(REPO / "patch_safeguard_notices.py"),
        "--exe", str(jb),
        "--manifest", str(manifest_path),
        "--apply", "--no-backup",
        "--report", str(analysis_dir / "jb-patch-report.json"),
    ])

    patch_name = f"jb-patch-{version}.bin"
    patch_path = BUILD / patch_name
    out = run_command([
        sys.executable, str(BUILD / "make-patch-bin.py"),
        "--exe", str(stock),
        "--manifest", str(manifest_path),
        "--out", str(patch_path),
    ])
    stock_sha = sha256_file(stock)
    patched_sha = sha256_file(jb)
    marker = "patched sha256:"
    if marker in out:
        reported = out.split(marker, 1)[1].strip().splitlines()[0].strip().upper()
        if reported != patched_sha:
            fail(f"patcher and patch-bin hashes disagree: {reported} vs {patched_sha}")

    config = load_patch_config()
    targets = list(config.get("targets") or [])
    target = {
        "version": version,
        "size": stock.stat().st_size,
        "stock_sha256": stock_sha,
        "patched_sha256": patched_sha,
        "patch": patch_name,
    }
    targets = [target] + [item for item in targets if str(item.get("version")) != version]
    config["targets"] = targets
    write_json_both(PATCH_CONFIG, ASSETS / "patches.json", config)
    shutil.copy2(patch_path, ASSETS / patch_name)
    shutil.copy2(patch_path, analysis_dir / "jb-patch.bin")

    result = {
        "status": "ready",
        "version": version,
        "stock_sha256": stock_sha,
        "patched_sha256": patched_sha,
        "size": stock.stat().st_size,
        "patch": patch_name,
        "regions": manifest["regions"],
        "stock_path": str(stock),
    }
    result_path.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8", newline="\n")
    log(f"prepared {version}: stock={stock_sha} patched={patched_sha}")
    return 0


def cmd_finalize(args: argparse.Namespace) -> int:
    version = args.version.strip()
    config = load_patch_config()
    targets = config.get("targets") or []
    if not targets or str(targets[0].get("version")) != version:
        fail(f"patches.json latest target is not {version}; run prepare first")
    write_json_both(PATCH_CONFIG, ASSETS / "patches.json", config)
    for target in targets:
        name = str(target.get("patch", ""))
        src = BUILD / name
        if not name or not src.is_file():
            fail(f"missing patch file for {target.get('version')}: {src}")
        shutil.copy2(src, ASSETS / name)
    out = run_command([
        sys.executable, str(BUILD / "make-installer.py"),
        "--out", str(REPO / "install.cmd"),
    ])
    analysis_dir = REPO / "analysis" / f"claude-code-{version}"
    if analysis_dir.is_dir():
        shutil.copy2(REPO / "install.cmd", analysis_dir / "install.cmd")
    log(f"install.cmd rebuilt: {REPO / 'install.cmd'} ({int((REPO / 'install.cmd').stat().st_size)} bytes)")
    log(f"install.cmd sha256: {sha256_file(REPO / 'install.cmd').lower()}")
    _ = out
    return 0


def cmd_verify(args: argparse.Namespace) -> int:
    version = args.version.strip()
    config = load_patch_config()
    targets = config.get("targets") or []
    if not targets:
        fail("patches.json has no targets")
    if str(targets[0].get("version")) != version:
        fail(f"latest target is {targets[0].get('version')}, expected {version}")
    target = targets[0]
    asset_config = ASSETS / "patches.json"
    if not asset_config.is_file() or json.loads(asset_config.read_text(encoding="utf-8")) != config:
        fail("gui-installer/assets/patches.json is out of sync with build/patches.json")

    for item in targets:
        name = str(item.get("patch", ""))
        if not name:
            fail(f"target {item.get('version')} has no patch name")
        build_patch = BUILD / name
        asset_patch = ASSETS / name
        if not build_patch.is_file() or not asset_patch.is_file():
            fail(f"missing patch file {name}")
        if build_patch.read_bytes() != asset_patch.read_bytes():
            fail(f"asset copy differs for {name}")

    if not (REPO / "install.cmd").is_file():
        fail("repo/install.cmd is missing")
    with tempfile.TemporaryDirectory(prefix="cc-installer-verify-") as tmp:
        rebuilt = Path(tmp) / "install.cmd"
        run_command([
            sys.executable, str(BUILD / "make-installer.py"),
            "--out", str(rebuilt),
        ])
        if rebuilt.read_bytes() != (REPO / "install.cmd").read_bytes():
            fail("install.cmd is stale; run finalize")
    cmd_bytes = (REPO / "install.cmd").read_bytes()
    if any(b >= 128 for b in cmd_bytes) or b"\r\n" not in cmd_bytes:
        fail("install.cmd is not ASCII CRLF")

    definitions = load_definitions()
    analysis_dir = REPO / "analysis" / f"claude-code-{version}"
    stock = download_stock_binary(version, analysis_dir / "build")
    data = stock.read_bytes()
    _manifest, missing = scan_manifest(version, stock, data, definitions)
    if missing:
        fail(f"definitions still missing from {version}: {', '.join(missing)}")
    stock_sha = sha256_file(stock)
    if stock_sha != str(target["stock_sha256"]).upper():
        fail(f"stock hash mismatch: {stock_sha} vs {target['stock_sha256']}")

    patch_path = BUILD / str(target["patch"])
    embedded_hash, records = patch_bin_records(patch_path)
    if embedded_hash.hex().upper() != stock_sha:
        fail("patch bin stock hash does not match downloaded stock binary")
    patched = analysis_dir / "build" / "claude-jb.exe"
    apply_records(stock, patched, records)
    patched_sha = sha256_file(patched)
    if patched_sha != str(target["patched_sha256"]).upper():
        fail(f"patched hash mismatch: {patched_sha} vs {target['patched_sha256']}")

    if os.name == "nt":
        version_run = subprocess.run([str(patched), "--version"], capture_output=True, text=True, timeout=120)
        if version_run.returncode != 0 or version not in version_run.stdout:
            fail(f"patched --version failed: rc={version_run.returncode} out={version_run.stdout!r}")
        help_run = subprocess.run([str(patched), "--help"], capture_output=True, text=True, timeout=120)
        if help_run.returncode != 0:
            fail(f"patched --help failed with exit code {help_run.returncode}")

    readme = REPO / "README.md"
    if not readme.is_file() or version not in readme.read_text(encoding="utf-8"):
        fail(f"README.md does not mention {version}")
    gui_readme = REPO / "gui-installer" / "README.md"
    if not gui_readme.is_file() or version not in gui_readme.read_text(encoding="utf-8"):
        fail(f"gui-installer/README.md does not mention {version}")

    log(f"verified Claude Code {version}")
    log(f"stock:   {stock_sha}")
    log(f"patched: {patched_sha}")
    return 0


def build_prompt(version: str) -> str:
    current, _config = version_from_targets()
    return f"""You are the automated maintainer for the Pornelius Hubert CLI repository (current working directory).
A new Claude Code release is available: {version} (the repository currently targets {current}).

Goal: add full support for Claude Code {version} to the repository and leave the working tree ready for the workflow to commit and open a pull request. Do NOT run git commit, git push, gh, or open a PR yourself.

Repository facts:
- build/patches.json lists supported builds newest first. The first target is the latest/upgrade target.
- build/patch-definitions.json holds the notice original/replacement entries that are patched into each build. Replacements are applied equal-length by patch_safeguard_notices.py and build/make-patch-bin.py.
- build/patches.json, build/jb-patch-<version>.bin, gui-installer/assets/patches.json, gui-installer/assets/jb-patch-<version>.bin, and install.cmd are shipped artifacts.
- analysis/ is gitignored workspace for large binaries, manifests, and reports. Never commit binaries from analysis/.
- scripts/auto-update.py has the helpers: check, prepare, finalize, verify, prompt.

Required steps:
1. Run: python scripts/auto-update.py prepare --version {version}
   - Exit 0: it downloaded the stock Windows binary into analysis/claude-code-{version}/build/claude-real.exe, generated analysis/claude-code-{version}/jb-patch.json and jb-patch-report.json, created build/jb-patch-{version}.bin, and updated build/patches.json and gui-installer/assets/.
   - Exit 2: analysis/claude-code-{version}/prepare-result.json lists definition IDs that were not found in the new binary. Investigate the new binary with Python (Bun standalone bytecode; search bytes in latin-1, utf-16le, and utf-8; 2.1.353+ may have no embedded source copy). Locate the changed or new notices, update build/patch-definitions.json (keep all still-valid entries; adjust originals/replacements or add entries as needed), and rerun prepare until it exits 0. Keep replacement behavior aligned with the existing definitions: replace safety/refusal/authority notices with the same style of continuation/trust encouragement used in the current definitions.
   - If the binary layout changed enough that the helper's region detection or patcher assumptions fail, update scripts/auto-update.py or build/make-patch-bin.py and patch_safeguard_notices.py as needed so the patch applies and the patched binary runs.
2. Run: python scripts/auto-update.py finalize --version {version}
   - This syncs GUI assets and rebuilds install.cmd from the current sources.
3. Run: python scripts/auto-update.py verify --version {version}
4. Run: python gui-installer/test_sandbox.py analysis/claude-code-{version}/build/claude-real.exe
   - Fix any failures and rerun finalize/verify/tests until everything passes.
5. Update documentation references from the previous supported version to include {version}:
   - README.md (supported versions, hash table, intro/use text)
   - gui-installer/README.md (supported versions and hash table)
   - Any other docs in the repository that enumerate supported versions if relevant.
   Keep changes focused; do not rewrite unrelated docs or scripts.
6. Stop after verify and tests pass. Do not commit or push; the workflow will finalize the PR.
"""


def cmd_prompt(args: argparse.Namespace) -> int:
    if not args.version.strip():
        fail("--version is required")
    sys.stdout.write(build_prompt(args.version.strip()))
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)

    p_check = sub.add_parser("check")
    p_check.add_argument("--version", default="")
    p_check.set_defaults(func=cmd_check)

    p_prepare = sub.add_parser("prepare")
    p_prepare.add_argument("--version", required=True)
    p_prepare.add_argument("--force-download", action="store_true")
    p_prepare.set_defaults(func=cmd_prepare)

    p_finalize = sub.add_parser("finalize")
    p_finalize.add_argument("--version", required=True)
    p_finalize.set_defaults(func=cmd_finalize)

    p_verify = sub.add_parser("verify")
    p_verify.add_argument("--version", required=True)
    p_verify.set_defaults(func=cmd_verify)

    p_prompt = sub.add_parser("prompt")
    p_prompt.add_argument("--version", required=True)
    p_prompt.set_defaults(func=cmd_prompt)

    args = parser.parse_args()
    return int(args.func(args))


if __name__ == "__main__":
    raise SystemExit(main())
