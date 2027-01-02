#!/usr/bin/env python3
"""Build a JB02 binary patch file from a stock Claude Code binary and manifest.

The record format is:

    "JB02" | 32-byte stock SHA-256 | uint32 LE record count
    repeated: uint16 LE id length | id (UTF-8) | uint64 LE file offset | uint32 LE length | equal-length bytes

Each record carries the id of the patch-definitions entry that produced it, so
the launcher can rebuild claude-jb.exe with only the entries the user kept on.
Readers also accept the older JB01 layout (no id per record).

Records are written in ascending offset order. Apply them with the installer
or the GUI app. Pass --apply-exe to also write the patched binary for testing.

Usage:
    python make-patch-bin.py --exe claude-real.exe --manifest jb-patch.json --out jb-patch.bin
"""

from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import struct
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent


def load_patcher():
    path = HERE.parent / "patch_safeguard_notices.py"
    spec = importlib.util.spec_from_file_location("patch_safeguard_notices", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def build(exe: Path, manifest_path: Path, out: Path, apply_exe: Path | None) -> int:
    psn = load_patcher()
    original = exe.read_bytes()
    data = bytearray(original)
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    regions = manifest["regions"]
    runtime_end = int(regions["runtime_end"])

    entries = sorted(manifest["entries"], key=lambda e: len(e["original"]), reverse=True)
    patched_ranges: list[tuple[int, int]] = []
    records: list[tuple[int, str, bytes]] = []

    for entry in entries:
        entry_id = str(entry["id"])
        original_text = entry["original"]
        replacement = entry["replacement"]
        for occurrence_set in entry["encodings"]:
            encoding = occurrence_set["encoding"]
            needle = original_text.encode(encoding)
            width = len(needle)
            fitted = psn.fit_text(replacement, encoding, width)
            for offset in psn.find_all(data, needle):
                if psn.overlap(offset, width, patched_ranges):
                    continue
                if not (runtime_end < offset < len(data)):
                    continue
                data[offset : offset + width] = fitted
                patched_ranges.append((offset, offset + width))
                records.append((offset, entry_id, fitted))

    records.sort(key=lambda item: item[0])
    stock_hash = hashlib.sha256(original).digest()
    blob = bytearray(b"JB02")
    blob += stock_hash
    blob += struct.pack("<I", len(records))
    for offset, entry_id, fitted in records:
        id_bytes = entry_id.encode("utf-8")
        blob += struct.pack("<H", len(id_bytes))
        blob += id_bytes
        blob += struct.pack("<QI", offset, len(fitted))
        blob += fitted
    out.write_bytes(blob)

    patched_hash = hashlib.sha256(data).hexdigest().upper()
    print(f"records: {len(records)}  stock: {stock_hash.hex().upper()}")
    print(f"patched sha256: {patched_hash}")
    print(f"wrote {out} ({len(blob)} bytes)")

    if apply_exe is not None:
        apply_exe.write_bytes(data)
        print(f"patched binary: {apply_exe}")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--exe", required=True, help="stock Claude Code binary")
    ap.add_argument("--manifest", required=True, help="jb-patch.json for that build")
    ap.add_argument("--out", required=True, help="output JB02 patch file")
    ap.add_argument("--apply-exe", default=None, help="also write the patched binary here")
    args = ap.parse_args()
    return build(Path(args.exe), Path(args.manifest), Path(args.out), Path(args.apply_exe) if args.apply_exe else None)


if __name__ == "__main__":
    raise SystemExit(main())
