"""Inspect ZIP entry metadata before extraction."""

from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path

__version__ = "0.1.0"


def num(value):
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        raise ValueError("expected finite number")
    return float(value)


def integer(value, lo, hi):
    if isinstance(value, bool) or not isinstance(value, int) or not lo <= value <= hi:
        raise ValueError(f"expected integer between {lo} and {hi}")
    return value


def rows(data, key):
    value = data[key]
    if not isinstance(value, list) or any(not isinstance(row, dict) for row in value):
        raise ValueError(f"{key} must be a list of objects")
    return value


def report(ok, summary, details):
    return {"schema_version": 1, "ok": bool(ok), "summary": summary, "details": details}


def _object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"duplicate JSON key: {key}")
        result[key] = value
    return result


def _constant(value):
    raise ValueError(f"invalid JSON constant: {value}")


PROJECT = "ArchiveEntryGauge"
TAGLINE = "Inspect ZIP entry metadata before extraction."


class _PathIndex:
    """Index implicit and explicit folders without copying each parent path."""

    def __init__(self):
        self.children = {}
        self.directories = {}
        self.files = {}

    def visit(self, parts, normalized, entry, is_directory):
        parent = 0
        alias = False
        for index, (raw, folded) in enumerate(zip(parts, normalized, strict=True)):
            node = self.children.setdefault((parent, folded), len(self.children) + 1)
            if is_directory or index + 1 < len(parts):
                original = self.directories.setdefault(node, raw)
                if original != raw:
                    alias = True
            else:
                self.files[node] = (normalized, entry)
            parent = node
        return alias

    def conflicts(self):
        for _, entry in sorted(
            self.files[node] for node in self.files.keys() & self.directories.keys()
        ):
            yield {"entry": entry, "reason": "file_directory_conflict"}


def analyze(data, base_dir):
    import stat
    import unicodedata
    import zipfile

    p = data["archive"]
    cap = integer(data["max_total_bytes"], 1, 10**12)
    ratio = num(data["max_ratio"])
    limit = integer(data.get("max_entries", 10000), 1, 100000)
    member_cap = (
        integer(data["max_member_bytes"], 0, 10**12) if "max_member_bytes" in data else None
    )
    depth_cap = integer(data["max_path_depth"], 1, 65535) if "max_path_depth" in data else None
    if (
        ratio <= 0
        or not isinstance(p, str)
        or not p
        or any(x in p for x in ("\\", ":"))
        or any(x in ("", ".", "..") for x in p.split("/"))
    ):
        raise ValueError("invalid archive input")
    base = base_dir.resolve()
    path = (base / p).resolve()
    if not path.is_relative_to(base) or path.stat().st_size > 100_000_000:
        raise ValueError("unsafe/large archive")
    issues = []
    total = 0
    seen = {}
    paths = _PathIndex()
    reserved = {
        "CON",
        "PRN",
        "AUX",
        "NUL",
        *[f"COM{i}" for i in "123456789¹²³"],
        *[f"LPT{i}" for i in "123456789¹²³"],
    }
    try:
        with zipfile.ZipFile(path) as z:
            rr = z.infolist()
            if len(rr) > limit:
                raise ValueError("entry limit")
            for r in rr:
                n = r.orig_filename
                parts = n.rstrip("/").split("/")
                normal = tuple(unicodedata.normalize("NFC", c).casefold() for c in parts)
                total += r.file_size
                reasons = []
                if any(
                    c in ("", ".", "..")
                    or c.rstrip(" .") != c
                    or c.split(".")[0].upper() in reserved
                    or any(ord(x) < 32 or x in '<>:"|?*\\' for x in c)
                    for c in parts
                ):
                    reasons.append("unsafe_path")
                mode = (r.external_attr >> 16) & 0xFFFF
                if r.create_system == 3 and stat.S_IFMT(mode) not in (
                    0,
                    stat.S_IFREG,
                    stat.S_IFDIR,
                ):
                    reasons.append("special_file")
                if r.flag_bits & 1:
                    reasons.append("encrypted")
                if r.file_size > 0 and (
                    r.compress_size == 0 or r.file_size / r.compress_size > ratio
                ):
                    reasons.append("ratio_limit")
                if member_cap is not None and r.file_size > member_cap:
                    reasons.append("member_size_limit")
                if depth_cap is not None and len(parts) > depth_cap:
                    reasons.append("path_depth_limit")
                if normal in seen:
                    reasons.append("duplicate_or_alias")
                seen[normal] = n
                if paths.visit(parts, normal, n, r.is_dir()):
                    issues.append({"entry": n, "reason": "directory_alias"})
                issues.extend({"entry": n, "reason": reason} for reason in reasons)
    except zipfile.BadZipFile as e:
        raise ValueError("invalid ZIP") from e
    if total > cap:
        issues.append({"reason": "total_size_limit"})
    issues.extend(paths.conflicts())
    return report(
        not issues,
        {"entries": len(rr), "expanded_bytes": total, "violations": len(issues)},
        {"violations": issues},
    )


def main(argv=None):
    parser = argparse.ArgumentParser(description=TAGLINE)
    parser.add_argument("--version", action="version", version=__version__)
    parser.add_argument("input", type=Path, help="UTF-8 JSON input")
    parser.add_argument("--json", action="store_true", help="machine-readable JSON")
    ns = parser.parse_args(argv)
    try:
        data = json.loads(
            ns.input.read_text(encoding="utf-8"),
            object_pairs_hook=_object,
            parse_constant=_constant,
        )
        if not isinstance(data, dict):
            raise ValueError("input must be JSON object")
        result = analyze(data, ns.input.parent)
        rendered = json.dumps(result, ensure_ascii=True, allow_nan=False, indent=2)
    except (ValueError, KeyError, TypeError, OverflowError, OSError, RecursionError) as exc:
        print(f"input error: {exc}", file=sys.stderr)
        return 2
    if ns.json:
        print(rendered)
    else:
        print(f"{PROJECT}  |  {'PASS' if result['ok'] else 'REVIEW'}")
        for key, val in result["summary"].items():
            print(f"  {key:<26} {val}")
        print("  use --json for diagnostic details")
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
