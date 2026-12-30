<div align="center">

<img src="assets/banner.svg" alt="ArchiveEntryGauge · A five-byte file exceeds the four-byte cap and the one-level depth limit" width="100%">

**Check ZIP member sizes, path depth and filename conflicts before planning an extraction.**

English · [简体中文](README.zh-CN.md)

[Why](#why-archiveentrygauge) · [Quick Start](#quick-start) · [How It Works](#how-it-works) · [Integration Recipes](#integration-recipes) · [Input Contract](#input-contract) · [Output Contract](#output-contract) · [CLI Reference](#cli-reference) · [Scope and Limits](#scope-and-limits) · [Development](#development-and-verification)

</div>

A ZIP can fit in the staging directory and still fail a flat import. Check **each member** against the receiving system’s limits before unpacking.

## One minute · A ZIP can fit the quota and still fail

A flat importer accepts files up to 4 bytes. [good.zip](examples/good.zip) contains `docs/readme.txt` at 5 bytes. Its archive total passes, but both `max_member_bytes: 4` and `max_path_depth: 1` fail.

Run from the checkout with Python 3.11+. No install needed.

```bash
python archiveentrygauge.py examples/member_limits.json --json
```

[Input](examples/member_limits.json) · [Full report](examples/member_limits.report.json) · Exit `1` · `details.violations`

```json
[
  {
    "entry": "docs/readme.txt",
    "reason": "member_size_limit"
  },
  {
    "entry": "docs/readme.txt",
    "reason": "path_depth_limit"
  }
]
```

Optional limits are inclusive integers. `max_member_bytes` (0–10¹²) checks the declared size of each entry. `max_path_depth` (1–65535) counts components including the filename and ignores a trailing slash. Directory spellings are checked against explicit entries and inferred parents in either order. Metadata alone cannot verify the payload. No bytes are extracted.

<img src="assets/demo.svg" alt="member_limits.json · ArchiveEntryGauge terminal output and exit 1" width="100%">

## Why ArchiveEntryGauge?

Unpacking an untrusted or cross-platform ZIP archive directly onto disk exposes build pipelines, dataset loaders, and release verifiers to structural hazards before any payload validator even runs:

- **Path traversal and Windows filename traps.** Entries such as `../outside.txt`, leading slashes, embedded backslashes, trailing dots or spaces, or Windows reserved device stems (`CON`, `NUL.txt`, `COM1`, `LPT¹`) escape destination folders or break cross-platform extraction.
- **Case-fold and Unicode normalization overwrites.** Archives created on case-sensitive Linux filesystems can pack both `A.txt` and `a.txt`, `Docs/a.txt` and `docs/b.txt`, or decomposed vs. precomposed Unicode names (`e\u0301.txt` vs. `é.txt`). Extracting them on Windows or macOS silently clobbers files or merges distinct directories.
- **File-directory collisions and Unix special files.** Declaring a regular file at `app` alongside `app/` or `app/main.py` breaks extraction mid-stream, while Unix symlinks (`0o120000`), FIFOs, sockets, or device nodes stored in `external_attr` can redirect subsequent writes outside the target tree.
- **Declared compression bombs and encrypted members.** High expansion ratios (`file_size / compress_size`), zero-byte compressed headers with non-zero expanded size, excessive total expanded bytes, or encrypted entries (`flag_bits & 1`) exhaust quotas or stall unattended automation.

ArchiveEntryGauge reads only the ZIP central directory—never extracting or decompressing member bytes—and reports every structural or quota violation with deterministic JSON output and CI-ready exit codes.

<img src="assets/concept.svg" alt="A five-byte file exceeds the four-byte cap and the one-level depth limit" width="100%">

`docs/readme.txt` reaches depth **2**. Removing the directory would fix the depth violation alone. The file would still exceed the size cap by one byte.

### A single change that triggers review

Modify the passing example in memory. The original file stays intact.

```python
import json
from pathlib import Path
from archiveentrygauge import analyze

path = Path("examples/clean.json")
payload = json.loads(path.read_text(encoding="utf-8"))
assert analyze(payload, path.parent)["ok"]
payload["max_total_bytes"] = 4
report = analyze(payload, path.parent)
assert not report["ok"]
print(report["summary"])
```

Expected summary

```json
{
  "entries": 1,
  "expanded_bytes": 5,
  "violations": 1
}
```

## Quick Start

Python 3.11+, zero runtime dependencies, no network access, no GPU, no API keys.

```bash
python -m pip install .
archiveentrygauge examples/clean.json
archiveentrygauge examples/flagged.json --json
```

Or run directly from a source checkout without installing:

```bash
python archiveentrygauge.py examples/clean.json
python -m archiveentrygauge examples/flagged.json
```

## How It Works

Given a JSON policy manifest and its parent directory (`base_dir`), `analyze(data, base_dir)` enforces confinement first and then scans `zipfile.ZipFile.infolist()` in central-directory order:

1. **Confine the archive path.** `archive` must be a clean relative POSIX path (no `\`, `:`, empty segments, `.`, or `..`) whose resolved target stays inside `base_dir.resolve()` and does not exceed `100,000,000` bytes on disk.
2. **Canonicalize each entry path.** Every member `orig_filename` (with any trailing `/` stripped before splitting) is split on `/` and normalized per segment with `unicodedata.normalize("NFC", segment).casefold()`.
3. **Evaluate member and archive rules.** Total declared `file_size` is accumulated across all entries (capped in count by `max_entries`), parent prefixes are tracked for directory-spelling drift and file-vs-directory conflicts, and every triggered rule appends a violation record:

| Violation `reason` | Scope | Fires when |
| --- | --- | --- |
| `unsafe_path` | entry | any path segment is empty, `.`, `..`, ends with a space or `.`, matches a Windows reserved device name (`CON`, `PRN`, `AUX`, `NUL`, `COM1`–`COM9`, `COM¹²³`, `LPT1`–`LPT9`, `LPT¹²³`, with or without extension), or contains control chars (`ord < 32`) or `<>:"\|?*\` |
| `special_file` | entry | `create_system == 3` (Unix) and `stat.S_IFMT(external_attr >> 16)` is not `0`, `S_IFREG`, or `S_IFDIR` (for example symlinks, FIFOs, sockets, or device nodes) |
| `encrypted` | entry | ZIP general-purpose bit 0 (`flag_bits & 1`) is set |
| `ratio_limit` | entry | `file_size > 0` and either `compress_size == 0` or `file_size / compress_size > max_ratio` |
| `member_size_limit` | entry | `file_size > max_member_bytes` when the limit is set |
| `path_depth_limit` | entry | Path components exceed `max_path_depth`, counting the filename and ignoring trailing slashes |
| `duplicate_or_alias` | entry | the entry's NFC + case-folded path tuple matches an earlier entry in the archive |
| `directory_alias` | entry | an ancestor directory prefix matches an earlier NFC + case-folded prefix whose raw spelling differed (for example `Docs/a.txt` vs. `docs/b.txt`) |
| `total_size_limit` | archive | the sum of `file_size` across all entries exceeds `max_total_bytes` |
| `file_directory_conflict` | entry | a normalized path appears both as a regular file and as an explicit or implicit directory |

## Integration Recipes

### Python library

`analyze(data, base_dir)` accepts a parsed manifest dictionary and a `pathlib.Path` base directory, returning a JSON-serializable report dictionary. Invalid manifests, missing files, non-ZIP payloads, or archives exceeding `max_entries` raise `ValueError`, `KeyError`, or `OSError`.

```python
import json
from pathlib import Path

from archiveentrygauge import analyze

manifest = Path("examples/flagged.json")
report = analyze(json.loads(manifest.read_text(encoding="utf-8")), manifest.parent)

print(report["ok"], report["summary"])
for item in report["details"]["violations"]:
    target = item.get("entry", "<archive>")
    print(f"{target}: {item['reason']}")
```

### CI gate

Use the process exit code directly in release or ingestion pipelines (`0` = pass, `1` = policy violation, `2` = invalid input or I/O error):

```yaml
- name: Preflight release archive metadata
  run: |
    python -m pip install "git+https://github.com/llwwx/ArchiveEntryGauge.git"
    archiveentrygauge examples/clean.json --json > archive-preflight.json
```

In a shell script, gate extraction with `archiveentrygauge policy.json && unzip -q release.zip -d out/`.

## Input Contract

The CLI reads a single UTF-8 JSON object. Duplicate keys, `NaN` / `Infinity` constants, and non-object roots are rejected with exit code `2`.

| Field | Type | Constraints |
| --- | --- | --- |
| `archive` | string | required; non-empty relative POSIX path (`/` separator, no `\`, `:`, empty segments, `.`, or `..`); resolved file must stay inside `base_dir` and be `<= 100,000,000` bytes |
| `max_total_bytes` | integer | required; `1 <= max_total_bytes <= 1,000,000,000,000` (`10^12`; booleans rejected) |
| `max_ratio` | number | required; finite `int` or `float` with `max_ratio > 0` (booleans rejected) |
| `max_entries` | integer | optional; `1 <= max_entries <= 100,000`, default `10000` (booleans rejected); archives with more members fail with `entry limit` |
| `max_member_bytes` | integer | Optional, 0 to 10¹² declared uncompressed bytes per entry, inclusive. |
| `max_path_depth` | integer | Optional, 1 to 65535 path components per entry, inclusive. |

Example ([examples/clean.json](examples/clean.json)):

```json
{
  "archive": "good.zip",
  "max_total_bytes": 1000,
  "max_ratio": 100
}
```

## Output Contract

Reports are deterministic and ASCII-safe (`ensure_ascii=True`). Committed golden outputs live beside the example manifests: [clean.report.json](examples/clean.report.json) and [flagged.report.json](examples/flagged.report.json).

| Field | Meaning |
| --- | --- |
| `schema_version` | integer schema version, currently `1` |
| `ok` | `true` only when `details.violations` is empty |
| `summary.entries` | total number of central-directory entries inspected |
| `summary.expanded_bytes` | sum of declared `file_size` across all entries |
| `summary.violations` | total count of violation records in `details.violations` |
| `details.violations` | ordered list of `{"entry": ..., "reason": ...}` records (`total_size_limit` omits `entry`) |

Verbatim output from [examples/flagged.report.json](examples/flagged.report.json):

```json
{
  "schema_version": 1,
  "ok": false,
  "summary": {
    "entries": 3,
    "expanded_bytes": 3,
    "violations": 2
  },
  "details": {
    "violations": [
      {
        "entry": "../outside.txt",
        "reason": "unsafe_path"
      },
      {
        "entry": "a.txt",
        "reason": "duplicate_or_alias"
      }
    ]
  }
}
```

## CLI Reference

```text
archiveentrygauge [-h] [--version] [--json] input
```

| Argument | Description |
| --- | --- |
| `input` | path to the UTF-8 JSON policy manifest |
| `--json` | emit the full machine-readable JSON report instead of the human summary |
| `--version` | print package version (`0.1.0`) and exit |

| Exit code | Meaning |
| --- | --- |
| `0` | archive metadata passed every configured policy check (`ok: true`) |
| `1` | manifest and ZIP structure are readable, but at least one violation was flagged (`ok: false`) |
| `2` | invalid JSON or field types, path escape, oversized/corrupt ZIP, `entry limit` exceeded, or CLI usage error |

## Scope and Limits

- **Metadata preflight, not extraction or antivirus.** ArchiveEntryGauge never decompresses member streams, verifies CRCs, or scans file contents for malware.
- **ZIP headers can lie.** Declared `file_size`, `compress_size`, and `external_attr` values come from the central directory. A crafted archive can under-report expanded sizes in headers, so extraction code must still enforce streamed byte quotas and path confinement while unpacking.
- **ZIP format and hard safety ceilings.** Only ZIP containers supported by Python's `zipfile.ZipFile` are accepted; `.tar`, `.gz`, or truncated files fail with `invalid ZIP` (exit `2`). Compressed archive file size on disk is hard-capped at `100,000,000` bytes (`100 MB`), and `max_entries` is hard-capped at `100,000`.
- **Manifest directory confinement.** `archive` cannot point outside `base_dir`, even through relative symlinks inside `base_dir`.
- **Diff-friendly reports.** Output contains no timestamps, absolute host paths, or environment-dependent metadata.

## Development and Verification

<img src="assets/badges.svg" alt="python 3.11+, dependencies 0, version 0.1.0, ruff 0.17.8, license 0BSD" height="22">

The CI workflow ([.github/workflows/ci.yml](.github/workflows/ci.yml)) verifies Linux, Windows, and macOS across Python 3.11 and 3.12:

```bash
python -m pip install build "ruff==0.17.8"
ruff check .
ruff format --check .
python -m build
python -m pip install dist/*.whl
python -m unittest discover -s tests -v
python tools/check_release.py
```

`tools/check_release.py` invokes the installed `archiveentrygauge` executable from a temporary directory outside the repository and asserts exact equality against [clean.report.json](examples/clean.report.json) and [flagged.report.json](examples/flagged.report.json). See [CONTRIBUTING](CONTRIBUTING.md) and [CHANGELOG](CHANGELOG.md).

## License

Released under the [0BSD](LICENSE) license (public-domain equivalent, no attribution required).
