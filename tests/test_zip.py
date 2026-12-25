import tempfile
import unittest
import zipfile
from pathlib import Path

from archiveentrygauge import analyze


class ZipMetadataTest(unittest.TestCase):
    def test_symlink(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d)
            info = zipfile.ZipInfo("link")
            info.create_system = 3
            info.external_attr = 0o120777 << 16
            with zipfile.ZipFile(p / "test.zip", "w") as z:
                z.writestr(info, "outside")
            r = analyze({"archive": "test.zip", "max_ratio": 100, "max_total_bytes": 1000}, p)
            self.assertIn("special_file", {x["reason"] for x in r["details"]["violations"]})
