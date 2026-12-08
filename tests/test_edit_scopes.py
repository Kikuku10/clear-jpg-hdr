"""Run scoped write actions on disposable photos and check every destination."""
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

from test_clear_hdr import FIXTURES, IMAGES, clear_hdr, image_payload, preview_fixture


class EditScopeTests(unittest.TestCase):
    def test_selected_shallow_and_recursive_edits(self):
        hdr, _ = preview_fixture()
        pixels = image_payload(hdr)
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            source = base / "serial.jpg"
            source.write_bytes(pixels)
            clear_hdr.exiftool(source, "-overwrite_original", "-ExifIFD:SerialNumber=BODY-MOCK-001",
                               "-ExifIFD:LensSerialNumber=LENS-MOCK-002").check_returncode()
            for action, original in [("clear-hdr", hdr), ("remove-body-serial", source.read_bytes())]:
                for scope, count, backup in [("selected", 1, False), ("shallow", 2, True), ("tree", 4, True)]:
                    with self.subTest(action=action, scope=scope):
                        root = base / action / scope
                        child = root / "子目录"
                        deep = child / "下一层"
                        deep.mkdir(parents=True)
                        photos = [root / "a.jpg", root / "b.JPEG", child / "a.jpg", deep / "a.JPG"]
                        for photo in photos:
                            photo.write_bytes(original)
                        skipped = root / "普通.jpg"
                        skipped.write_bytes(pixels)
                        outside = base / "其他文件夹"
                        outside.mkdir(exist_ok=True)
                        other = outside / "a.jpg"
                        other.write_bytes(original)
                        link = child / "link"
                        if os.name == "nt":
                            subprocess.run(["cmd.exe", "/d", "/c", "mklink", "/j", str(link), str(outside)],
                                           check=True, capture_output=True)
                        else:
                            link.symlink_to(outside, target_is_directory=True)
                        if scope == "selected":
                            targets = [photos[0], photos[0]]
                        else:
                            targets = [root, child, root] if scope == "tree" else [root]
                        result = clear_hdr.run(targets, action=action, backup=backup, recursive=scope == "tree",
                                               input_kind="files" if scope == "selected" else "folders")
                        self.assertEqual(result["failed"], [])
                        self.assertEqual(set(result["processed"]), set(map(str, photos[:count])))
                        self.assertEqual(len(result["processed"]), count)
                        self.assertEqual([p for p, _ in result["skipped"]], [] if scope == "selected" else [str(skipped)])
                        self.assertEqual(skipped.read_bytes(), pixels)
                        self.assertEqual(other.read_bytes(), original)
                        self.assertFalse(other.with_name(other.name + "_original").exists())
                        for index, photo in enumerate(photos):
                            edited = photo.read_bytes()
                            copy = photo.with_name(photo.name + "_original")
                            if index < count:
                                self.assertNotEqual(edited, original)
                                self.assertEqual(image_payload(edited), pixels)
                                if action == "remove-body-serial":
                                    self.assertNotIn(b"BODY-MOCK-001", edited)
                                    self.assertIn(b"LENS-MOCK-002", edited)
                                else:
                                    self.assertNotIn(0x50000, clear_hdr.values(clear_hdr.metadata(photo), "MPImageType"))
                            else:
                                self.assertEqual(edited, original)
                            if backup and index < count:
                                self.assertEqual(copy.read_bytes(), original)
                            else:
                                self.assertFalse(copy.exists())

    def test_wrong_input_type_cannot_broaden_an_edit(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp) / "原来是照片.jpg"
            folder.mkdir()
            photo = folder / "nested.jpg"
            original = (FIXTURES / IMAGES[0][0]).read_bytes()
            photo.write_bytes(original)
            for paths, kind in [([folder], "files"), ([photo], "folders")]:
                result = clear_hdr.run(paths, input_kind=kind)
                self.assertFalse(result["processed"])
                self.assertTrue(result["failed"] or result["skipped"])
                self.assertEqual(photo.read_bytes(), original)
            with self.assertRaises(ValueError):
                clear_hdr.run([folder], input_kind="files", recursive=True)
