import tempfile
import unittest
import zipfile
from pathlib import Path

from archiveentrygauge import analyze


def _analyze_zip(
    base: Path, name: str = "test.zip", max_ratio: float = 100, max_total_bytes: int = 10000
):
    return analyze(
        {"archive": name, "max_ratio": max_ratio, "max_total_bytes": max_total_bytes},
        base,
    )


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

    def test_empty_and_clean_nested_archive(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d)
            with zipfile.ZipFile(p / "empty.zip", "w"):
                pass
            empty_res = _analyze_zip(p, "empty.zip")
            self.assertTrue(empty_res["ok"])
            self.assertEqual(
                empty_res["summary"],
                {"entries": 0, "expanded_bytes": 0, "violations": 0},
            )

            with zipfile.ZipFile(p / "clean.zip", "w") as z:
                z.writestr("docs/", b"")
                z.writestr("docs/guide.md", b"# Guide\n")
                z.writestr("docs/empty.txt", b"")
            clean_res = _analyze_zip(p, "clean.zip")
            self.assertTrue(clean_res["ok"])
            self.assertEqual(
                clean_res["summary"],
                {"entries": 3, "expanded_bytes": 8, "violations": 0},
            )

    def test_unsafe_path_variants(self):
        unsafe_names = [
            "../outside.txt",
            "nested/../outside.txt",
            "./current.txt",
            "nested/./current.txt",
            "/leading_slash.txt",
            "double//slash.txt",
            "trailing_dot./file.txt",
            "file_trailing_dot.",
            "trailing_space /file.txt",
            "file_trailing_space ",
            "CON",
            "nul.txt",
            "sub/com1.log",
            "LPT9.cfg",
            "COM\u00b9.txt",
            "LPT\u00b3",
            "back\\slash.txt",
            "colon:name.txt",
            "wild*card.txt",
            "quest?ion.txt",
            'quote"name.txt',
            "angle<tag>.txt",
            "pipe|name.txt",
            "ctrl\x07bell.txt",
        ]
        with tempfile.TemporaryDirectory() as d:
            p = Path(d)
            for idx, bad_name in enumerate(unsafe_names):
                archive_name = f"case_{idx}.zip"
                with self.subTest(entry=bad_name):
                    info = zipfile.ZipInfo("placeholder.txt")
                    info.filename = bad_name
                    with zipfile.ZipFile(p / archive_name, "w") as z:
                        z.writestr(info, b"x")
                    res = _analyze_zip(p, archive_name)
                    self.assertFalse(res["ok"])
                    self.assertEqual(
                        res["details"]["violations"],
                        [{"entry": bad_name, "reason": "unsafe_path"}],
                    )

    def test_unix_special_files_vs_regular_and_non_unix_modes(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d)
            special_modes = [
                ("fifo_entry", 0o010644),
                ("chardev_entry", 0o020644),
                ("blkdev_entry", 0o060644),
                ("symlink_entry", 0o120777),
                ("socket_entry", 0o140755),
            ]
            with zipfile.ZipFile(p / "special.zip", "w") as z:
                for name, mode in special_modes:
                    info = zipfile.ZipInfo(name)
                    info.create_system = 3
                    info.external_attr = mode << 16
                    z.writestr(info, b"meta")
            res = _analyze_zip(p, "special.zip")
            self.assertFalse(res["ok"])
            self.assertEqual(
                res["details"]["violations"],
                [{"entry": name, "reason": "special_file"} for name, _ in special_modes],
            )

            # Regular Unix modes (0, S_IFREG, S_IFDIR) and non-Unix create_system=0 pass
            with zipfile.ZipFile(p / "normal_modes.zip", "w") as z:
                reg = zipfile.ZipInfo("reg.txt")
                reg.create_system = 3
                reg.external_attr = 0o100644 << 16
                z.writestr(reg, b"ok")

                zero_mode = zipfile.ZipInfo("zero.txt")
                zero_mode.create_system = 3
                zero_mode.external_attr = 0
                z.writestr(zero_mode, b"ok")

                unix_dir = zipfile.ZipInfo("dir/")
                unix_dir.create_system = 3
                unix_dir.external_attr = 0o040755 << 16
                z.writestr(unix_dir, b"")

                dos_entry = zipfile.ZipInfo("dos.txt")
                dos_entry.create_system = 0
                dos_entry.external_attr = 0o120777 << 16
                z.writestr(dos_entry, b"ok")

            normal_res = _analyze_zip(p, "normal_modes.zip")
            self.assertTrue(normal_res["ok"])

    def test_encrypted_flag_and_ratio_limits(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d)
            with zipfile.ZipFile(p / "enc.zip", "w") as z:
                z.writestr("secret.bin", b"payload")
                z.filelist[0].flag_bits |= 1
            enc_res = _analyze_zip(p, "enc.zip")
            self.assertFalse(enc_res["ok"])
            self.assertEqual(
                enc_res["details"]["violations"],
                [{"entry": "secret.bin", "reason": "encrypted"}],
            )

            # Genuine high-ratio deflate member triggers ratio_limit
            with zipfile.ZipFile(p / "bomb.zip", "w", compression=zipfile.ZIP_DEFLATED) as z:
                z.writestr("zeros.bin", b"0" * 4096)
            bomb_res = _analyze_zip(p, "bomb.zip", max_ratio=5.0)
            self.assertFalse(bomb_res["ok"])
            self.assertEqual(
                bomb_res["details"]["violations"],
                [{"entry": "zeros.bin", "reason": "ratio_limit"}],
            )

            # Forged zero compress_size with positive file_size triggers ratio_limit
            with zipfile.ZipFile(p / "zero_comp.zip", "w") as z:
                z.writestr("forged.bin", b"1234")
                z.filelist[0].compress_size = 0
            zero_comp_res = _analyze_zip(p, "zero_comp.zip", max_ratio=1000.0)
            self.assertFalse(zero_comp_res["ok"])
            self.assertEqual(
                zero_comp_res["details"]["violations"],
                [{"entry": "forged.bin", "reason": "ratio_limit"}],
            )

    def test_unicode_nfc_casefold_duplicates_and_directory_aliases(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d)
            # NFD 'e\u0301.txt' vs NFC '\u00e9.txt', plus casefold collision
            with zipfile.ZipFile(p / "unicode.zip", "w") as z:
                z.writestr("Cafe\u0301/Readme.txt", b"a")
                z.writestr("Caf\u00e9/readme.txt", b"b")
                z.writestr("caf\u00e9/other.txt", b"c")
            res = _analyze_zip(p, "unicode.zip")
            self.assertFalse(res["ok"])
            self.assertEqual(
                res["details"]["violations"],
                [
                    {"entry": "Caf\u00e9/readme.txt", "reason": "directory_alias"},
                    {"entry": "Caf\u00e9/readme.txt", "reason": "duplicate_or_alias"},
                    {"entry": "caf\u00e9/other.txt", "reason": "directory_alias"},
                ],
            )

    def test_file_directory_conflict_and_combined_violations(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d)
            # Regular file 'App' conflicts with implicit parent directory of 'app/config.json'
            with zipfile.ZipFile(p / "conflict.zip", "w") as z:
                z.writestr("App", b"binary")
                z.writestr("app/config.json", b"{}")
            conflict_res = _analyze_zip(p, "conflict.zip")
            self.assertFalse(conflict_res["ok"])
            self.assertEqual(
                conflict_res["details"]["violations"],
                [{"entry": "App", "reason": "file_directory_conflict"}],
            )

            # Single entry triggering multiple member rules plus archive total_size_limit
            with zipfile.ZipFile(p / "multi.zip", "w", compression=zipfile.ZIP_DEFLATED) as z:
                info = zipfile.ZipInfo("../bad_link")
                info.create_system = 3
                info.external_attr = 0o120777 << 16
                info.compress_type = zipfile.ZIP_DEFLATED
                z.writestr(info, b"A" * 2048)
                z.filelist[0].flag_bits |= 1
            multi_res = _analyze_zip(p, "multi.zip", max_ratio=2.0, max_total_bytes=100)
            self.assertFalse(multi_res["ok"])
            self.assertEqual(
                multi_res["details"]["violations"],
                [
                    {"entry": "../bad_link", "reason": "unsafe_path"},
                    {"entry": "../bad_link", "reason": "special_file"},
                    {"entry": "../bad_link", "reason": "encrypted"},
                    {"entry": "../bad_link", "reason": "ratio_limit"},
                    {"reason": "total_size_limit"},
                ],
            )
