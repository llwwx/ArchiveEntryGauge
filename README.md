# ArchiveEntryGauge

**Inspect ZIP entry metadata before extraction.**

![Actual fixture results](assets/demo.svg)

[中文说明](README.zh-CN.md) · [Input examples](examples/) · [Tests](tests/) · [License](LICENSE)

## Why

Read the actual ZIP central directory, reject absolute/traversal names, Windows separators and device names, symlinks/special files, duplicate case-fold paths, file-directory conflicts, excessive declared expanded size/compression ratio and encrypted members. Never extracts content.

## Quick start

Python 3.11+, no runtime dependencies, GPU, API keys, or network calls.

```bash
python -m pip install .
archiveentrygauge examples/clean.json
archiveentrygauge examples/flagged.json --json
```

Or run without installing: `python archiveentrygauge.py examples/clean.json`.

## Input contract

archive relative path; max_total_bytes positive, max_ratio>0, max_entries optional. ZIP only. Input path confined to manifest directory. See [clean](examples/clean.json) and [flagged](examples/flagged.json).
The analysis API returns a JSON-serializable report with `schema_version`, `ok`, `summary`, and `details`.

```python
import json
from pathlib import Path
from archiveentrygauge import analyze

path = Path("examples/clean.json")
result = analyze(json.loads(path.read_text(encoding="utf-8")), path.parent)
print(result["summary"])
```

## Real outputs (synthetic inputs)

### Clean fixture

```text
entries: 1
expanded_bytes: 5
violations: 0
exit: 0
```
### Flagged fixture

```text
entries: 3
expanded_bytes: 3
violations: 2
exit: 1
```


Exit codes: **0** means policy passed, **1** means valid input flagged a policy failure, **2** means invalid input.
Use `--json` for automation; reports are also committed in `examples/`.

## Limits

Metadata preflight, not proof of archive contents or a malware scanner. Never decompresses or executes files. Archive headers can lie; extraction must separately enforce streamed quotas and safe paths.

## Development

```bash
python -m unittest discover -s tests -v
python -m pip install build
python -m build
```

The workflow tests Linux, Windows, and macOS after installing a built wheel. See [CONTRIBUTING](CONTRIBUTING.md).
No remote services or physical devices are required. Licensed 0BSD.

## Reference

Python’s [zipfile documentation](https://docs.python.org/3/library/zipfile.html) describes archive extraction risks. This metadata-only inspection does not perform extraction.
