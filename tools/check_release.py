import json
import shutil
import subprocess
import tempfile
from pathlib import Path

root = Path(__file__).resolve().parents[1]
exe = shutil.which("archiveentrygauge")
if not exe:
    raise SystemExit("installed CLI not found")
with tempfile.TemporaryDirectory() as d:
    for name, code in [("clean", 0), ("flagged", 1)]:
        p = subprocess.run(
            [exe, str(root / "examples" / (name + ".json")), "--json"],
            cwd=d,
            capture_output=True,
            text=True,
            encoding="utf-8",
        )
        if p.returncode != code:
            raise SystemExit(p.stderr or f"unexpected exit {p.returncode}")
        assert json.loads(p.stdout) == json.loads(
            (root / "examples" / (name + ".report.json")).read_text(encoding="utf-8")
        )
print("Installed CLI: positive and negative fixture matched")
