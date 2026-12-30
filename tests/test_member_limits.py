"""Regressions for member limits."""

import json
import unittest
import zipfile
from pathlib import Path
from tempfile import TemporaryDirectory

from archiveentrygauge import analyze

ROOT = Path(__file__).resolve().parents[1] / "examples"


def example(name="member_limits"):
    return json.loads((ROOT / (name + ".json")).read_text(encoding="utf-8"))


class MemberLimitsTests(unittest.TestCase):
    def test_published_report_and_input_stability(self):
        data = example()
        self.assertEqual(analyze(data, ROOT), example("member_limits.report"))
        self.assertEqual(data, example())

    def test_exact_limits_and_zero(self):
        data = example()
        self.assertTrue(analyze(dict(data, max_member_bytes=5, max_path_depth=2), ROOT)["ok"])
        result = analyze(dict(data, max_member_bytes=0), ROOT)
        self.assertEqual(
            [v["reason"] for v in result["details"]["violations"]],
            ["member_size_limit", "path_depth_limit"],
        )

    def test_directory_alias_in_both_orders(self):
        for names in (["Docs/", "docs/a"], ["docs/a", "Docs/"]):
            with self.subTest(names=names), TemporaryDirectory() as d:
                with zipfile.ZipFile(Path(d) / "good.zip", "w") as z:
                    for name in names:
                        z.writestr(name, b"")
                data = dict(example(), max_member_bytes=0, max_path_depth=2)
                self.assertEqual(
                    analyze(data, Path(d))["details"]["violations"],
                    [{"entry": names[-1], "reason": "directory_alias"}],
                )

    def test_repeated_prefix_and_nested_conflict(self):
        with TemporaryDirectory() as d:
            prefix = "d/" * 2000
            with zipfile.ZipFile(Path(d) / "good.zip", "w") as z:
                z.writestr(prefix + "q", b"")
                z.writestr(prefix + "q/r", b"")
            got = analyze(example("clean"), Path(d))
            self.assertEqual(
                got["details"]["violations"],
                [{"entry": prefix + "q", "reason": "file_directory_conflict"}],
            )

    def test_invalid_limits(self):
        for key, bad in (
            ("max_member_bytes", -1),
            ("max_path_depth", 0),
            ("max_member_bytes", True),
            ("max_path_depth", None),
        ):
            with self.assertRaises(ValueError):
                analyze({**example(), key: bad}, ROOT)
