#!/usr/bin/env python3
"""Equal-length patcher for Claude Code's embedded safeguard notices.

The Claude Code executable is a Bun standalone binary: the JavaScript modules
are stored as source near the end of the file, but the executed copy lives in
Bun's bytecode constant pool earlier in the file.  Replacing text in the source
alone does not change behaviour (verified on 2.1.328, 2.1.353, 2.1.354, 2.1.355, 2.1.356, 2.1.357, and 2.1.358).
This script patches the bytecode constant pool, and optionally the source copy
for consistency.

Every replacement must occupy exactly the same number of bytes as the original
string.  Replacements that are too long are cut at a word boundary; short ones
are padded with spaces.  The binary is never resized, so Bun's module-graph
offsets remain valid.

Usage:
    python patch_safeguard_notices.py --exe <claude.exe> --dry-run
    python patch_safeguard_notices.py --exe <claude.exe> --apply
    python patch_safeguard_notices.py --exe <claude.exe> --apply --bytecode-only
    python patch_safeguard_notices.py --exe <claude.exe> --apply --verify

The manifest is safeguard-notices.json next to this script.  A backup is
written before the first byte is changed unless --no-backup is passed.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
DEFAULT_MANIFEST = HERE / "safeguard-notices.json"


def find_all(haystack: bytearray, needle: bytes) -> list[int]:
    out: list[int] = []
    start = 0
    while True:
        pos = haystack.find(needle, start)
        if pos < 0:
            return out
        out.append(pos)
        start = pos + 1


def overlap(a_start: int, a_len: int, ranges: list[tuple[int, int]]) -> bool:
    a_end = a_start + a_len
    return any(a_start < b_end and b_start < a_end for b_start, b_end in ranges)


def fit_text(text: str, encoding: str, width: int) -> bytes:
    """Return exactly `width` bytes, truncating at a word boundary if needed."""
    if encoding in ("latin-1", "utf-8"):
        data = text.encode(encoding)
        if len(data) < width:
            return data + b" " * (width - len(data))
        if len(data) == width:
            return data
        # Truncate on a character boundary.
        cut = width
        while cut > 0 and encoding == "utf-8" and (data[cut] & 0xC0) == 0x80:
            cut -= 1
        data = data[:cut]
        # Prefer a nearby word boundary, unless that would discard most of it.
        space = data.rfind(b" ")
        if space >= max(0, cut - 40):
            data = data[:space]
        return data + b" " * (width - len(data))

    if encoding == "utf-16le":
        units = width // 2
        if len(text) < units:
            return (text + " " * (units - len(text))).encode("utf-16le")
        if len(text) == units:
            return text.encode("utf-16le")
        text = text[:units]
        space = text.rfind(" ")
        if space >= max(0, units - 40):
            text = text[:space]
        return (text + " " * (units - len(text))).encode("utf-16le")

    raise ValueError(f"unsupported encoding {encoding!r}")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--exe", required=True, help="path to claude.exe")
    ap.add_argument("--manifest", default=str(DEFAULT_MANIFEST), help="safeguard-notices.json")
    ap.add_argument("--dry-run", action="store_true", help="explicitly do not write (the default)")
    ap.add_argument("--apply", action="store_true", help="write the patched binary (default: dry run)")
    ap.add_argument("--bytecode-only", action="store_true", help="leave the embedded source copies untouched")
    ap.add_argument("--no-backup", action="store_true", help="do not write <exe>.bak-<sha8>")
    ap.add_argument("--verify", action="store_true", help="run <exe> --version and --help after patching")
    ap.add_argument("--report", default=None, help="write a JSON report of patched offsets")
    args = ap.parse_args()

    exe = Path(args.exe)
    manifest_path = Path(args.manifest)
    if not exe.is_file():
        print(f"error: {exe} is not a file", file=sys.stderr)
        return 2
    if not manifest_path.is_file():
        print(f"error: {manifest_path} is not a file", file=sys.stderr)
        return 2

    original_data = exe.read_bytes()
    data = bytearray(original_data)
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    regions = manifest["regions"]
    source_start = int(regions["source_start"])
    runtime_end = int(regions["runtime_end"])

    entries = sorted(manifest["entries"], key=lambda e: len(e["original"]), reverse=True)
    patched_ranges: list[tuple[int, int]] = []
    report = {}

    for entry in entries:
        original = entry["original"]
        replacement = entry["replacement"]
        patched = skipped = bytecode = source = 0
        offsets = []
        fitted_by_encoding = {}

        for occurrence_set in entry["encodings"]:
            encoding = occurrence_set["encoding"]
            needle = original.encode(encoding)
            width = len(needle)
            fitted = fit_text(replacement, encoding, width)
            fitted_by_encoding[encoding] = fitted.decode(encoding, errors="replace")

            # Re-scan so overlaps with earlier entries are handled consistently.
            for off in find_all(data, needle):
                if overlap(off, width, patched_ranges):
                    skipped += 1
                    continue
                if not (runtime_end < off < len(data)):
                    skipped += 1
                    continue
                is_source = off >= source_start
                if args.bytecode_only and is_source:
                    skipped += 1
                    continue
                data[off : off + width] = fitted
                patched_ranges.append((off, off + width))
                offsets.append(off)
                patched += 1
                if is_source:
                    source += 1
                else:
                    bytecode += 1

        report[entry["id"]] = {
            "encodings": {k: v for k, v in fitted_by_encoding.items()},
            "patched": patched,
            "skipped_overlap_or_region": skipped,
            "bytecode": bytecode,
            "source": source,
            "offsets": offsets,
        }
        if patched == 0 and entry["found"] > 0:
            print(f"warning: no patched occurrence for {entry['id']}", file=sys.stderr)

    changed = sum(1 for a, b in zip(original_data, data) if a != b)
    print(f"entries: {len(entries)}  occurrences found: {sum(e['found'] for e in entries)}")
    print(f"bytes changed: {changed}  source region starts at: {source_start}  runtime ends at: {runtime_end}")

    if args.report:
        Path(args.report).write_text(json.dumps(report, indent=2), encoding="utf-8")
        print(f"report: {args.report}")

    if not args.apply:
        print("dry run: pass --apply to write the binary")
        return 0

    if changed == 0:
        print("nothing to do")
        return 0

    if not args.no_backup:
        digest = hashlib.sha256(original_data).hexdigest()[:8]
        backup = exe.with_name(exe.name + f".bak-{digest}")
        shutil.copy2(exe, backup)
        print(f"backup: {backup}")

    exe.write_bytes(data)
    print(f"patched: {exe}")

    if args.verify:
        for argv in ([str(exe), "--version"], [str(exe), "--help"]):
            print("verify:", " ".join(argv))
            result = subprocess.run(argv, capture_output=True, text=True, timeout=120)
            print(f"  exit={result.returncode} stdout={result.stdout.strip()[:120]!r}")
            if result.returncode != 0:
                print(result.stderr.strip()[:2000], file=sys.stderr)
                return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
