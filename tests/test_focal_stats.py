"""Exercise the read-only focal length menu on disposable JPEGs."""

import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from test_clear_hdr import ENGINE, FIXTURES, IMAGES, clear_hdr, image_payload


class FocalStatsTests(unittest.TestCase):
    def test_folder_scope_reads_subfolders_only_when_requested(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp) / "相册"
            child = root / "第一天"
            grandchild = child / "晚上"
            grandchild.mkdir(parents=True)
            pixels = image_payload((FIXTURES / IMAGES[0][0]).read_bytes())
            photos = {}
            for folder, name, mm in [(root, "a.jpg", 20), (root, "b.jpeg", 60),
                                     (child, "b.jpeg", 60), (grandchild, "c.JPG", 60)]:
                path = folder / name
                path.write_bytes(pixels)
                clear_hdr.exiftool(path, "-overwrite_original", f"-ExifIFD:FocalLength={mm}").check_returncode()
                photos[path] = path.read_bytes()
            (child / "忽略.txt").write_text("not a photo")
            loop = child / "返回上层"
            if os.name == "nt":
                subprocess.run(["cmd.exe", "/d", "/c", "mklink", "/j", str(loop), str(root)],
                               check=True, capture_output=True)
            else:
                loop.symlink_to(root, target_is_directory=True)

            def invoke(action, paths, *options):
                return subprocess.run([sys.executable, str(ENGINE), "--action", action, "--stdin-paths",
                                       "--progress", *options], input=json.dumps(list(map(str, paths))).encode(),
                                      capture_output=True, timeout=45)

            for paths, opts, count in [([root / "a.jpg"], [], 1), ([root], [], 2),
                                       ([root, child, root / "a.jpg"], ["--recursive"], 4)]:
                result = invoke("focal-stats", paths, *opts)
                self.assertEqual(result.returncode, 0, result.stderr)
                report = json.loads(result.stdout)
                self.assertEqual(len(report["processed"]), count)
                self.assertEqual(sum(len(row["photo_paths"]) for row in report["focal_lengths"]), count)
                self.assertIn(f"PROGRESS {count} {count}", result.stderr.decode().splitlines())
                if opts:
                    self.assertEqual(set(report["processed"]), set(map(str, photos)))
                    self.assertEqual({r["mm"]: r["count"] for r in report["focal_lengths"]}, {20: 1, 60: 3})
            for path, original in photos.items():
                self.assertEqual(path.read_bytes(), original)

    def test_separate_focal_groups_and_complementary_coverage(self):
        screenshot = [(20, 1), (27.5, 3), (29.3, 1), (34.9, 5), (40.2, 4),
                      (41.2, 1), (45.2, 3), (47.8, 2), (49.4, 2), (49.5, 1),
                      (49.7, 2), (50.4, 1), (50.5, 1), (50.6, 2), (50.7, 1),
                      (60, 3), (69.8, 2), (77.3, 1)]
        for values, expected in (
            (screenshot, [(35, 11), (50, 18)]),
            ([(24, 5), (50, 5), (135, 5)], [(24, 5), (50, 5), (135, 5)]),
            ([(50, 19), (200, 1)], [(50, 19)]),
        ):
            with self.subTest(values=values):
                rows = [{"mm": mm, "count": n} for mm, n in values]
                estimate = clear_hdr.estimate_prime(rows)
                self.assertEqual(len(expected), estimate.count("mm 定焦"))
                for mm, n in expected:
                    self.assertIn(f"{mm} mm 定焦　{n} 张", estimate)
                self.assertEqual(estimate, clear_hdr.estimate_prime(rows[::-1]))
        self.assertIn("29 / 36 张", clear_hdr.estimate_prime([{"mm": mm, "count": n} for mm, n in screenshot]))

    def test_prime_estimate_weights_photos_and_includes_range_edges(self):
        for values, prime, coverage in (
            ([(49.5, 3), (50, 3), (50.7, 3), (200, 1)], 50, "90.0%"),
            ([(40, 12), (85, 1), (90, 1), (100, 1)], 40, "80.0%"),
            ([(35, 1), (85, 1)], 35, "50.0%"),
            ([(25, 1), (30, 2), (36, 1)], 28, "75.0%"),
            ([(50, 1), (60, 12), (72, 1)], 60, "100.0%"),
        ):
            with self.subTest(values=values):
                rows = [{"mm": mm, "count": count} for mm, count in values]
                estimate = clear_hdr.estimate_prime(rows)
                self.assertIn(f"{prime} mm 定焦", estimate)
                self.assertIn(coverage, estimate)
                self.assertEqual(estimate, clear_hdr.estimate_prime(rows[::-1]))
        self.assertIsNone(clear_hdr.estimate_prime([]))
        self.assertIn("暂时无法推荐", clear_hdr.estimate_prime([{"mm": 2, "count": 1}]))

    def test_menu_counts_actual_lengths_and_preserves_files(self):
        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp)
            pixels = image_payload((FIXTURES / IMAGES[0][0]).read_bytes())
            photos = {}
            for name, tags in (
                ("广角.jpg", ("-ExifIFD:FocalLength=24", "-XMP-exif:FocalLength=35")),
                ("另一张.JPEG", ("-XMP-exif:FocalLength=24",)),
                ("长焦.jpg", ("-ExifIFD:FocalLength=85.5",)),
                ("等效.jpg", ("-ExifIFD:FocalLengthIn35mmFormat=50",)),
                ("未记录.jpg", ()),
                ("零值.jpg", ("-ExifIFD:FocalLength=0",)),
            ):
                path = folder / name
                path.write_bytes(pixels)
                if tags:
                    clear_hdr.exiftool(path, "-overwrite_original", *tags).check_returncode()
                photos[path] = (path.read_bytes(), path.stat().st_mtime_ns)
            bad = folder / "损坏.jpg"
            bad.write_bytes(b"\xff\xd8broken")
            result = subprocess.run(
                [sys.executable, str(ENGINE), "--action", "focal-stats", "--stdin-paths", "--progress", "--backup"],
                input=json.dumps([str(folder), str(folder / "广角.jpg")]).encode(),
                capture_output=True, timeout=60,
            )
            self.assertEqual(result.returncode, 1)
            report = json.loads(result.stdout)
            self.assertEqual(report["focal_lengths"], [
                {"mm": 24, "count": 2, "sample_path": str(folder / "另一张.JPEG"),
                 "photo_paths": [str(folder / "另一张.JPEG"), str(folder / "广角.jpg")]},
                {"mm": 85.5, "count": 1, "sample_path": str(folder / "长焦.jpg"),
                 "photo_paths": [str(folder / "长焦.jpg")]},
            ])
            self.assertEqual([len(report[key]) for key in ("processed", "skipped", "failed")], [3, 3, 1])
            self.assertIn("66.7%", report["message"])
            self.assertEqual(report["stats_summary"], "已统计 3 张，跳过 3 张，失败 1 张。")
            self.assertIn("损坏.jpg", report["stats_details"])
            self.assertIn("24 mm 定焦", report["prime_estimate"])
            self.assertIn("66.7%", report["prime_estimate"])
            self.assertIn("没有记录有效的实际焦距", report["message"])
            self.assertEqual(result.stderr.decode().splitlines(), [f"PROGRESS {i} 7" for i in range(8)])
            self.assertEqual(set(folder.iterdir()), {*photos, bad})
            for path, original in photos.items():
                self.assertEqual((path.read_bytes(), path.stat().st_mtime_ns), original)
