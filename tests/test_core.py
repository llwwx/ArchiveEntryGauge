import contextlib
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock

import archiveentrygauge
from archiveentrygauge import analyze, integer, main, num, report, rows

REPO_ROOT = Path(__file__).resolve().parents[1]
ROOT = REPO_ROOT / "examples"
GOOD = json.loads((ROOT / "clean.json").read_text(encoding="utf-8"))
BAD = json.loads((ROOT / "flagged.json").read_text(encoding="utf-8"))


def _make_zip(path: Path, members: list[tuple[str, bytes]]) -> None:
    with zipfile.ZipFile(path, "w") as zf:
        for name, payload in members:
            zf.writestr(name, payload)


class AcceptanceTest(unittest.TestCase):
    def test_positive(self):
        self.assertTrue(analyze(GOOD, ROOT)["ok"])

    def test_negative(self):
        self.assertFalse(analyze(BAD, ROOT)["ok"])

    def test_deterministic(self):
        self.assertEqual(analyze(GOOD, ROOT), analyze(GOOD, ROOT))
        self.assertEqual(analyze(BAD, ROOT), analyze(BAD, ROOT))

    def test_golden_reports_match_examples(self):
        clean_expected = json.loads((ROOT / "clean.report.json").read_text(encoding="utf-8"))
        flagged_expected = json.loads((ROOT / "flagged.report.json").read_text(encoding="utf-8"))
        self.assertEqual(analyze(GOOD, ROOT), clean_expected)
        self.assertEqual(analyze(BAD, ROOT), flagged_expected)

    def test_cli_positive_negative(self):
        for name, code in [("clean", 0), ("flagged", 1)]:
            with self.subTest(name=name):
                p = subprocess.run(
                    [
                        sys.executable,
                        "-m",
                        "archiveentrygauge",
                        str(ROOT / (name + ".json")),
                        "--json",
                    ],
                    capture_output=True,
                    text=True,
                )
                self.assertEqual(p.returncode, code, p.stderr)
                self.assertEqual(json.loads(p.stdout), analyze(GOOD if code == 0 else BAD, ROOT))

    def test_cli_human_summary_and_direct_script(self):
        clean_proc = subprocess.run(
            [sys.executable, str(REPO_ROOT / "archiveentrygauge.py"), str(ROOT / "clean.json")],
            capture_output=True,
            text=True,
        )
        self.assertEqual(clean_proc.returncode, 0, clean_proc.stderr)
        self.assertIn("ArchiveEntryGauge  |  PASS", clean_proc.stdout)
        self.assertIn("entries                    1", clean_proc.stdout)
        self.assertIn("expanded_bytes             5", clean_proc.stdout)
        self.assertIn("violations                 0", clean_proc.stdout)
        self.assertIn("use --json for diagnostic details", clean_proc.stdout)

        flagged_proc = subprocess.run(
            [sys.executable, "-m", "archiveentrygauge", str(ROOT / "flagged.json")],
            capture_output=True,
            text=True,
        )
        self.assertEqual(flagged_proc.returncode, 1, flagged_proc.stderr)
        self.assertIn("ArchiveEntryGauge  |  REVIEW", flagged_proc.stdout)
        self.assertIn("violations                 2", flagged_proc.stdout)

    def test_cli_version(self):
        proc = subprocess.run(
            [sys.executable, "-m", "archiveentrygauge", "--version"],
            capture_output=True,
            text=True,
        )
        self.assertEqual(proc.returncode, 0)
        self.assertEqual(proc.stdout.strip(), archiveentrygauge.__version__)

    def test_invalid_json(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "bad.json"
            p.write_text('{"x":1,"x":2}', encoding="utf-8")
            r = subprocess.run(
                [sys.executable, "-m", "archiveentrygauge", str(p), "--json"],
                capture_output=True,
                text=True,
            )
            self.assertEqual(r.returncode, 2)
            self.assertIn("duplicate JSON key", r.stderr)

    def test_cli_validation_and_io_errors_exit_2(self):
        bad_payloads = [
            ("malformed.json", "{not-valid-json", "input error:"),
            ("nan.json", '{"archive":"a.zip","max_total_bytes":10,"max_ratio":NaN}', "NaN"),
            (
                "inf.json",
                '{"archive":"a.zip","max_total_bytes":10,"max_ratio":Infinity}',
                "Infinity",
            ),
            ("array_root.json", "[1, 2, 3]", "input must be JSON object"),
            ("missing_key.json", '{"archive":"a.zip"}', "max_total_bytes"),
            (
                "missing_zip.json",
                '{"archive":"absent.zip","max_total_bytes":10,"max_ratio":5}',
                "input error:",
            ),
        ]
        with tempfile.TemporaryDirectory() as d:
            base = Path(d)
            for filename, content, expected_err in bad_payloads:
                with self.subTest(case=filename):
                    manifest = base / filename
                    manifest.write_text(content, encoding="utf-8")
                    err_buf = io.StringIO()
                    with contextlib.redirect_stderr(err_buf):
                        code = main([str(manifest), "--json"])
                    self.assertEqual(code, 2)
                    self.assertIn(expected_err, err_buf.getvalue())
                    proc = subprocess.run(
                        [sys.executable, "-m", "archiveentrygauge", str(manifest)],
                        capture_output=True,
                        text=True,
                    )
                    self.assertEqual(proc.returncode, 2)
                    self.assertIn(expected_err, proc.stderr)

            nonexistent = base / "does_not_exist.json"
            with contextlib.redirect_stderr(io.StringIO()):
                self.assertEqual(main([str(nonexistent)]), 2)

            corrupt_zip = base / "corrupt.zip"
            corrupt_zip.write_bytes(b"not a zip archive")
            corrupt_manifest = base / "corrupt.json"
            corrupt_manifest.write_text(
                '{"archive":"corrupt.zip","max_total_bytes":100,"max_ratio":10}',
                encoding="utf-8",
            )
            err_buf = io.StringIO()
            with contextlib.redirect_stderr(err_buf):
                self.assertEqual(main([str(corrupt_manifest), "--json"]), 2)
            self.assertIn("invalid ZIP", err_buf.getvalue())

    def test_helpers_validation(self):
        self.assertEqual(num(3), 3.0)
        self.assertEqual(num(2.5), 2.5)
        for bad_num in [True, False, "3", None, float("nan"), float("inf"), -float("inf")]:
            with self.subTest(bad_num=bad_num), self.assertRaises(ValueError):
                num(bad_num)

        self.assertEqual(integer(1, 1, 10), 1)
        self.assertEqual(integer(10, 1, 10), 10)
        for bad_int in [True, False, 0, 11, 2.0, "5", None]:
            with self.subTest(bad_int=bad_int), self.assertRaises(ValueError):
                integer(bad_int, 1, 10)

        self.assertEqual(rows({"items": [{"a": 1}]}, "items"), [{"a": 1}])
        with self.assertRaises(KeyError):
            rows({}, "items")
        for bad_rows in ["not-a-list", [1], [{"ok": 1}, "bad"]]:
            with self.subTest(bad_rows=bad_rows), self.assertRaises(ValueError):
                rows({"items": bad_rows}, "items")

        rep = report(1, {"entries": 0}, {"violations": []})
        self.assertEqual(
            rep,
            {
                "schema_version": 1,
                "ok": True,
                "summary": {"entries": 0},
                "details": {"violations": []},
            },
        )

    def test_manifest_field_boundaries_and_invalid_archive_paths(self):
        with tempfile.TemporaryDirectory() as d:
            base = Path(d)
            sub = base / "nested"
            sub.mkdir()
            _make_zip(sub / "ok.zip", [("a.txt", b"12345")])

            exact = analyze(
                {
                    "archive": "nested/ok.zip",
                    "max_total_bytes": 5,
                    "max_ratio": 1.0,
                    "max_entries": 1,
                },
                base,
            )
            self.assertTrue(exact["ok"])
            self.assertEqual(exact["summary"], {"entries": 1, "expanded_bytes": 5, "violations": 0})

            over_bytes = analyze(
                {"archive": "nested/ok.zip", "max_total_bytes": 4, "max_ratio": 10},
                base,
            )
            self.assertFalse(over_bytes["ok"])
            self.assertEqual(over_bytes["details"]["violations"], [{"reason": "total_size_limit"}])

            _make_zip(sub / "two.zip", [("a.txt", b"1"), ("b.txt", b"2")])
            with self.assertRaisesRegex(ValueError, "entry limit"):
                analyze(
                    {
                        "archive": "nested/two.zip",
                        "max_total_bytes": 100,
                        "max_ratio": 10,
                        "max_entries": 1,
                    },
                    base,
                )

            invalid_paths = [
                "",
                123,
                None,
                "nested\\ok.zip",
                "C:ok.zip",
                "/nested/ok.zip",
                "nested/ok.zip/",
                "nested//ok.zip",
                "./nested/ok.zip",
                "nested/./ok.zip",
                "../ok.zip",
                "nested/../ok.zip",
            ]
            for bad_path in invalid_paths:
                with (
                    self.subTest(bad_path=bad_path),
                    self.assertRaisesRegex(ValueError, "invalid archive input"),
                ):
                    analyze({"archive": bad_path, "max_total_bytes": 100, "max_ratio": 10}, base)

            for bad_ratio in [0, -1, -0.0001]:
                with (
                    self.subTest(bad_ratio=bad_ratio),
                    self.assertRaisesRegex(ValueError, "invalid archive input"),
                ):
                    analyze(
                        {
                            "archive": "nested/ok.zip",
                            "max_total_bytes": 100,
                            "max_ratio": bad_ratio,
                        },
                        base,
                    )

            for bad_cap in [0, -5, 10**12 + 1, True, 10.5]:
                with self.subTest(bad_cap=bad_cap), self.assertRaises(ValueError):
                    analyze(
                        {"archive": "nested/ok.zip", "max_total_bytes": bad_cap, "max_ratio": 10},
                        base,
                    )

            for bad_entries in [0, 100001, False, "10"]:
                with self.subTest(bad_entries=bad_entries), self.assertRaises(ValueError):
                    analyze(
                        {
                            "archive": "nested/ok.zip",
                            "max_total_bytes": 100,
                            "max_ratio": 10,
                            "max_entries": bad_entries,
                        },
                        base,
                    )

    def test_archive_confinement_and_size_ceiling(self):
        with tempfile.TemporaryDirectory() as outer_dir:
            outer = Path(outer_dir)
            base = outer / "workspace"
            base.mkdir()
            outside_zip = outer / "outside.zip"
            _make_zip(outside_zip, [("hello.txt", b"world")])
            inside_zip = base / "inside.zip"
            _make_zip(inside_zip, [("hello.txt", b"world")])

            # Oversized archive (> 100,000,000 bytes) rejected before opening ZipFile
            resolved_inside = inside_zip.resolve()
            real_stat = Path.stat

            def fake_stat(self_path, *args, **kwargs):
                st = real_stat(self_path, *args, **kwargs)
                if self_path == resolved_inside:
                    return os.stat_result(
                        (
                            st.st_mode,
                            st.st_ino,
                            st.st_dev,
                            st.st_nlink,
                            st.st_uid,
                            st.st_gid,
                            100_000_001,
                            st.st_atime,
                            st.st_mtime,
                            st.st_ctime,
                        )
                    )
                return st

            with (
                mock.patch.object(Path, "stat", fake_stat),
                self.assertRaisesRegex(ValueError, "unsafe/large archive"),
            ):
                analyze({"archive": "inside.zip", "max_total_bytes": 100, "max_ratio": 10}, base)

            # Symlink inside base_dir pointing outside base_dir is rejected
            link_path = base / "escape.zip"
            try:
                os.symlink(outside_zip, link_path)
            except OSError:
                pass
            else:
                with self.assertRaisesRegex(ValueError, "unsafe/large archive"):
                    analyze(
                        {"archive": "escape.zip", "max_total_bytes": 100, "max_ratio": 10},
                        base,
                    )

    def test_path(self):
        self.assertIn(
            "unsafe_path", {x["reason"] for x in analyze(BAD, ROOT)["details"]["violations"]}
        )

    def test_alias(self):
        self.assertIn(
            "duplicate_or_alias", {x["reason"] for x in analyze(BAD, ROOT)["details"]["violations"]}
        )

    def test_size(self):
        self.assertFalse(analyze(dict(GOOD, max_total_bytes=1), ROOT)["ok"])
