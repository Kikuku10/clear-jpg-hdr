"""Exercise body serial removal using disposable JPEG metadata."""
import os
from pathlib import Path
import tempfile
import unittest

from test_clear_hdr import clear_hdr, FIXTURES, IMAGES, image_payload


class BodySerialTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)
        self.picture = self.folder / "照片.jpg"
        self.pixels = image_payload((FIXTURES / IMAGES[0][0]).read_bytes())
        self.picture.write_bytes(self.pixels)

    def tagged(self, name, *options):
        path = self.folder / name
        path.write_bytes(self.pixels)
        result = clear_hdr.exiftool(path, "-overwrite_original", *options)
        self.assertEqual(result.returncode, 0, result.stderr)
        return path.read_bytes()

    def test_exif_and_xmp_selective_removal_and_backup(self):
        original = self.tagged("source.jpg", "-ExifIFD:SerialNumber=BODY-EXIF-007",
                               "-XMP-aux:SerialNumber=BODY-XMP-008", "-XMP-exifEX:SerialNumber=BODY-XMP-009",
                               "-ExifIFD:LensSerialNumber=LENS-001", "-XMP-aux:LensSerialNumber=LENS-002",
                               "-FocalLength=55", "-IFD0:Model=Model A")
        self.picture.write_bytes(original)
        os.utime(self.picture, ns=(1690000000123456789,) * 2)
        before = self.picture.stat()
        self.assertIsNone(clear_hdr.remove_body_serial(self.picture, before, True))
        cleaned = self.picture.read_bytes()
        self.assertEqual(self.picture.with_name(self.picture.name + "_original").read_bytes(), original)
        self.assertEqual(before.st_mtime_ns, self.picture.stat().st_mtime_ns)
        self.assertEqual(self.pixels, image_payload(cleaned))
        for serial in (b"BODY-EXIF-007", b"BODY-XMP-008", b"BODY-XMP-009"):
            self.assertNotIn(serial, cleaned)
        for retained in (b"LENS-001", b"LENS-002", b"Model A"):
            self.assertIn(retained, cleaned)
        self.assertEqual(clear_hdr.exiftool(self.picture, "-n", "-s3", "-FocalLength").stdout.strip(), "55")
        self.assertIn("未检测到", clear_hdr.remove_body_serial(self.picture, self.picture.stat(), True))

    def test_mpf_auxiliary_serial_is_removed_without_moving_any_image(self):
        main = self.tagged("main.jpg", "-ExifIFD:SerialNumber=BODY-A")
        preview = self.tagged("preview.jpg", "-ExifIFD:SerialNumber=BODY-B")
        gain = self.pixels
        kinds = [0x30000, 0x10002, 0x50000]
        mp_size = 8 + len(clear_hdr.mp_index("<", [(kind, 0, 0) for kind in kinds]))
        lengths = (len(main) + mp_size, len(preview), len(gain))
        starts = (0, lengths[0], lengths[0]+lengths[1])
        tiff = clear_hdr.mp_index("<", [(kind,size,offset - 10 if offset else 0)
                                        for kind,size,offset in zip(kinds,lengths,starts)])
        segment = b"\xff\xe2" + (len(tiff)+6).to_bytes(2,"big") + b"MPF\0" + tiff
        self.picture.write_bytes(main[:2] + segment + main[2:] + preview + gain)
        self.assertIsNone(clear_hdr.remove_body_serial(self.picture, self.picture.stat(), False))
        edited = self.picture.read_bytes()
        self.assertEqual(edited[2:2+len(segment)], segment)
        self.assertNotIn(b"BODY-A", edited)
        self.assertNotIn(b"BODY-B", edited)
        self.assertEqual(image_payload(edited[starts[1]:]), self.pixels)
        self.assertEqual(edited[starts[2]:], gain)
        tags = clear_hdr.metadata(self.picture)
        self.assertEqual(clear_hdr.values(tags,"MPImageStart"), list(starts))
        self.assertEqual(clear_hdr.values(tags,"MPImageLength"), list(lengths))

    def test_skip_and_backup_collision_preserve_original(self):
        self.assertIn("未检测到", clear_hdr.remove_body_serial(self.picture, self.picture.stat(), True))
        self.assertEqual(list(self.folder.iterdir()), [self.picture])
        original = self.tagged("source.jpg", "-ExifIFD:SerialNumber=BODY-010")
        self.picture.write_bytes(original)
        backup = self.picture.with_name(self.picture.name + "_original")
        backup.write_bytes(b"existing")
        with self.assertRaisesRegex(RuntimeError,"同名备份"):
            clear_hdr.remove_body_serial(self.picture, self.picture.stat(), True)
        self.assertEqual(self.picture.read_bytes(), original)
        self.assertEqual(backup.read_bytes(), b"existing")

    def test_existing_identifier_in_other_metadata_leaves_original_intact(self):
        original = self.tagged("source.jpg", "-ExifIFD:SerialNumber=BODY-999",
                               "-Comment=camera BODY-999")
        self.picture.write_bytes(original)
        reason = clear_hdr.remove_body_serial(self.picture, self.picture.stat(), True)
        self.assertIn("其他元数据", reason)
        self.assertEqual(self.picture.read_bytes(), original)
        self.assertFalse(self.picture.with_name(self.picture.name + "_original").exists())

    def test_short_or_shared_number_keeps_lens_identifier(self):
        for number, lens in (("1", "LENS100"), ("008173", "008173")):
            with self.subTest(number=number):
                data = self.tagged("source.jpg", "-ExifIFD:SerialNumber=" + number,
                                   "-ExifIFD:LensSerialNumber=" + lens)
                self.picture.write_bytes(data)
                self.assertIsNone(clear_hdr.remove_body_serial(self.picture, self.picture.stat(), False))
                result = clear_hdr.exiftool(self.picture, "-b", "-ExifIFD:LensSerialNumber", binary=True)
                self.assertEqual(result.stdout, lens.encode())
                self.assertFalse(clear_hdr.body_fields(clear_hdr.serial_metadata(self.picture)))

    def test_embedded_thumbnail_with_distinct_number_keeps_original_and_backup_absent(self):
        self.tagged("thumb.jpg", "-ExifIFD:SerialNumber=THUMB-MOCK-0007")
        self.tagged("nested.jpg", "-IFD1:ThumbnailImage<=" + str(self.folder / "thumb.jpg"))
        for tag, nested, primary in (("ThumbnailImage", "thumb.jpg", False),
                                    ("ThumbnailImage", "thumb.jpg", True),
                                    ("Photoshop:PhotoshopThumbnail", "thumb.jpg", True),
                                    ("ThumbnailImage", "nested.jpg", False)):
            with self.subTest(tag=tag, nested=nested, primary=primary):
                options = ["-" + tag + "<=" + str(self.folder / nested)]
                if primary:
                    options.append("-ExifIFD:SerialNumber=MAIN-MOCK-0001")
                original = self.tagged("source.jpg", *options)
                self.picture.write_bytes(original)
                reason = clear_hdr.remove_body_serial(self.picture, self.picture.stat(), True)
                self.assertIn("嵌入的缩略图含有机身序列号", reason)
                self.assertEqual(self.picture.read_bytes(), original)
                self.assertFalse(self.picture.with_name(self.picture.name + "_original").exists())
