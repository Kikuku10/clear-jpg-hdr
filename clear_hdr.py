#!/usr/bin/python3
"""Photo actions for selected JPEGs and folders in Finder and Explorer."""

import argparse
import base64
from bisect import bisect_right
from collections import Counter
import ctypes
import errno
from itertools import combinations
import json
import math
import os
from pathlib import Path
import re
import stat as stat_flags
import struct
import subprocess
import sys
import tempfile
from xml.etree import ElementTree


# The installed app must be independent of the developer's Homebrew environment.
RESOURCES = Path(__file__).resolve().parent
BUNDLED = os.name == "nt" or (RESOURCES.name == "Resources" and RESOURCES.parent.name == "Contents")
if os.name == "nt":
    EXIFTOOL = str(RESOURCES / "exiftool/exiftool.exe")
elif BUNDLED:
    EXIFTOOL = str(RESOURCES / "exiftool/bin/exiftool")
else:
    EXIFTOOL = next((path for path in (
        "/opt/homebrew/bin/exiftool", "/usr/local/bin/exiftool", "/opt/local/bin/exiftool",
    ) if os.path.isfile(path) and os.access(path, os.X_OK)), None)
READ_TAGS = [
    "-FileType", "-NumberOfImages", "-MPImageType", "-MPImageLength",
    "-MPImageStart", "-MPImageFormat", "-XMP-hdrgm:All", "-XMP-GContainer:All",
    "-XMP-HDRGainMap:All", "-Warning", "-Error",
]


def exiftool(path, *options, binary=False):
    if os.name == "nt":
        # ExifTool's Windows launcher uses the system code page for argv. Give it
        # the filename through a UTF-8 argument file on stdin, even for reads.
        if any(c in str(path) for c in ("\r", "\n", "\0")):
            raise ValueError("文件名含有不支持的字符")
        result = subprocess.run(
            [EXIFTOOL, "-config", "", "-charset", "filename=utf8", *options, "-@", "-"],
            input=(str(path) + "\n").encode("utf-8"), capture_output=True,
            creationflags=subprocess.CREATE_NO_WINDOW,
        )
        if not binary:
            result.stdout = result.stdout.decode("utf-8")
        result.stderr = result.stderr.decode("utf-8", errors="replace")
        return result
    return subprocess.run([EXIFTOOL, *options, str(path)], capture_output=True, text=not binary)


def metadata(path, tags=READ_TAGS):
    result = exiftool(path, "-j", "-a", "-G1:4", "-n", *tags)
    if result.returncode:
        raise RuntimeError(result.stderr.strip() or "无法读取图片")
    record = json.loads(result.stdout)[0]
    errors = values(record, "Error") + values(record, "Warning")
    if errors:
        raise RuntimeError("；".join(str(error) for error in errors))
    return record


def values(record, tag):
    return [value for key, value in record.items() if key.split(":")[-1] == tag]


def jpeg_markers(data, offset=0):
    """Yield absolute (marker, start, end) positions within the JPEG starting at offset."""
    if data[offset:offset + 2] != b"\xff\xd8":
        return
    position = offset + 2
    while position < len(data):
        if data[position] != 0xff:
            return
        while position < len(data) and data[position] == 0xff:
            position += 1
        if position >= len(data):
            return
        start = position - 1  # Keep any marker fill bytes outside the segment.
        marker = data[position]
        position += 1
        if marker == 0xd9:
            yield marker, start, position
            return
        if marker in (0, 1, 0xd8) or 0xd0 <= marker <= 0xd7 or position + 2 > len(data):
            return
        length = int.from_bytes(data[position:position + 2], "big")
        if length < 2 or position + length > len(data):
            return
        position += length
        yield marker, start, position
        if marker == 0xda:
            while position < len(data):
                position = data.find(b"\xff", position)
                if position < 0:
                    return
                following = position + 1
                while following < len(data) and data[following] == 0xff:
                    following += 1
                if following >= len(data):
                    return
                if data[following] != 0 and not 0xd0 <= data[following] <= 0xd7:
                    break
                position = following + 1


def jpeg_end(data):
    """Locate the first image's EOI, excluding embedded EXIF thumbnails."""
    for marker, _, end in jpeg_markers(data):
        if marker == 0xd9:
            return end
    return None


def skip_reason(path, record):
    if values(record, "FileType") != ["JPEG"]:
        return "不是 JPEG 文件"
    types = values(record, "MPImageType")
    if 0x50000 not in types:
        semantics = values(record, "DirectoryItemSemantic")
        has_gain_map_tag = any(key.startswith(("XMP-hdrgm:", "XMP-HDRGainMap:")) for key in record)
        if has_gain_map_tag or any(item == "GainMap" or isinstance(item, list) and "GainMap" in item
                                   for item in semantics):
            return "发现 HDR 信息，但无法确认哪张附图是增益图"
        if 0 in types:
            return "含有用途不明的附图，无法确认是否有 HDR 增益图"
        return "未检测到 HDR 增益图（原图不含，或已清除）"
    images = {}
    for key, value in record.items():
        parts = key.split(":")
        group, tag = parts[0], parts[-1]
        if re.fullmatch(r"MPImage[1-9][0-9]*", group):
            images.setdefault(group, {})[tag] = value
    # The separate preview-preserving path handles supported three-image files.
    if (values(record, "NumberOfImages") != [2]
            or set(images) != {"MPImage1", "MPImage2"}
            or images["MPImage1"].get("MPImageType") != 0x30000
            or images["MPImage1"].get("MPImageStart") != 0
            or images["MPImage2"].get("MPImageType") != 0x50000
            or any(image.get("MPImageFormat") != 0 for image in images.values())):
        return "包含其他附图或不支持的多图结构"
    if any(str(value).lower() in ("true", "1")
           for value in values(record, "BaseRenditionIsHDR")):
        return "主图本身为 HDR，不能直接移除增益图"
    semantics = values(record, "DirectoryItemSemantic")
    if semantics and semantics != [["Primary", "GainMap"]]:
        return "XMP 容器包含其他附加内容"
    start = images["MPImage2"].get("MPImageStart")
    length = images["MPImage2"].get("MPImageLength")
    if (not isinstance(start, int) or not isinstance(length, int)
            or start < 4 or length < 4 or start + length != path.stat().st_size):
        return "增益图边界不明确或含有额外尾部数据"
    data = path.read_bytes()
    primary_end = jpeg_end(data)
    if (primary_end is None or primary_end > start
            or any(data[primary_end:start]) or jpeg_end(data[start:]) != length):
        return "增益图边界不明确"
    return None


XMP_ID = b"http://ns.adobe.com/xap/1.0/\0"
ISO_GAIN_ID = b"urn:iso:std:iso:ts:21496:-1\0"
HDRGM = "{http://ns.adobe.com/hdr-gain-map/1.0/}"
RDF = "{http://www.w3.org/1999/02/22-rdf-syntax-ns#}"
XMP = "{adobe:ns:meta/}"


class UnsupportedLayout(ValueError):
    pass


def check_layout(condition, reason="三图索引或增益图边界不明确"):
    if not condition:
        raise UnsupportedLayout(reason)


def gain_segments(data):
    """Collect header declarations and reject real ones between later scans."""
    sections = {}
    saw_scan = False
    for marker, pos, end in jpeg_markers(data):
        if marker == 0xda:
            saw_scan = True
        elif marker == 0xd9:
            check_layout(saw_scan and end == len(data))
            return sections
        if marker not in (0xe1, 0xe2):
            continue
        payload = data[pos + 4:end]
        if marker == 0xe1:
            check_layout(not payload.startswith(b"http://ns.adobe.com/xmp/extension/\0"))
        for kind, code, prefix in (("xmp", 0xe1, XMP_ID), ("iso", 0xe2, ISO_GAIN_ID),
                                   ("mpf", 0xe2, b"MPF\0")):
            if marker == code and payload.startswith(prefix):
                check_layout(not saw_scan and kind not in sections)
                sections[kind] = (pos, end, payload[len(prefix):])
    raise UnsupportedLayout("JPEG 段不完整或缺少结束标记")


def check_gain_declarations(sections, primary):
    check_layout("xmp" in sections and "iso" in sections)
    # Version 0, single-channel ISO metadata, using the base colour space and
    # zero base headroom. Keep unfamiliar versions and HDR base renditions.
    iso = sections["iso"][2]
    check_layout(len(iso) == 61 and iso[:13] == bytes.fromhex("00000000400000000000000001"),
                 "主图 HDR 状态或增益图声明不受支持")
    raw = sections["xmp"][2]
    check_layout(b"<!" not in raw)
    try:
        root = ElementTree.fromstring(raw)
    except ElementTree.ParseError as error:
        raise UnsupportedLayout("无法识别增益图 XMP") from error
    descriptions = root.findall("./" + RDF + "RDF/" + RDF + "Description")
    check_layout(len(descriptions) == 1)
    desc = descriptions[0]
    check_layout(desc.get(HDRGM + "Version") == "1.0")
    if primary:
        # Remove a packet only if every property belongs to the HDR declaration.
        check_layout(root.tag == XMP + "xmpmeta" and len(root) == 1 and len(root[0]) == 1
                     and set(root.attrib) <= {XMP + "xmptk"} and not root[0].attrib
                     and len(desc) == 0 and set(desc.attrib) <= {
                         RDF + "about", HDRGM + "Version", HDRGM + "BaseRenditionIsHDR"}
                     and not desc.get(RDF + "about") and
                     all(not (el.text or "").strip() and not (el.tail or "").strip() for el in root.iter()),
                     "主图 XMP 含有其他信息")
    check_layout(desc.get(HDRGM + "BaseRenditionIsHDR", "False" if primary else "").lower()
                 in ("false", "0"), "主图本身为 HDR 或主图 HDR 状态不明确")


def mp_index(order, entries):
    """A single standard MP Index IFD: version, image count, then MP entries."""
    def pack(fmt, *args):
        return struct.pack(order + fmt, *args)
    count = len(entries)
    tiff = (b"II" if order == "<" else b"MM") + pack("HIH", 42, 8, 3)
    tiff += pack("HHI", 0xb000, 7, 4) + b"0100"
    tiff += pack("HHII", 0xb001, 4, 1, count)
    tiff += pack("HHIII", 0xb002, 7, 16 * count, 50, 0)
    return tiff + b"".join(pack("IIIHH", kind, size, offset, 0, 0) for kind, size, offset in entries)


def keep_preview(path, record):
    kinds = [0x30000, 0x10002, 0x50000]
    check_layout(values(record, "NumberOfImages") == [3] and values(record, "FileType") == ["JPEG"])
    rows = []
    for index, kind in enumerate(kinds, 1):
        tags = {key.split(":")[-1]: val for key, val in record.items()
                if key.split(":")[0] == "MPImage" + str(index)}
        check_layout(tags.get("MPImageFormat") == 0 and tags.get("MPImageType") == kind)
        start, length = tags.get("MPImageStart"), tags.get("MPImageLength")
        check_layout(isinstance(start, int) and isinstance(length, int) and start >= 0 and length >= 4)
        rows.append((start, length))
    data = path.read_bytes()
    images, previous = [], 0
    for start, length in rows:
        check_layout(start >= previous and start + length <= len(data) and not any(data[previous:start]))
        images.append(data[start:start + length])
        previous = start + length
    check_layout(rows[0][0] == 0 and previous == len(data))
    primary, preview, gain = images
    sections = gain_segments(primary)
    check_layout(set(sections) == {"xmp", "iso", "mpf"} and not gain_segments(preview))
    check_gain_declarations(sections, True)
    gain_tags = gain_segments(gain)
    check_layout(set(gain_tags) == {"xmp", "iso"})
    check_gain_declarations(gain_tags, False)
    pos, _, original = sections["mpf"]
    origin = pos + 8   # FF E2, length, "MPF\0", then TIFF offset zero
    order = "<" if original.startswith(b"II") else ">"
    check_layout(rows[1][0] >= origin and rows[2][0] >= origin)
    entries = [(k, size, start - origin if start else 0) for k, (start, size) in zip(kinds, rows)]
    # Exact comparison rejects extra IFD tags, dependency flags/indices and
    # unaccounted data in the index rather than silently discarding them.
    check_layout(original == mp_index(order, entries), "多图索引含有其他标记或依赖")
    primary_size = len(primary) - 16
    new_origin = origin
    for kind in ("xmp", "iso"):
        a, b, _ = sections[kind]
        primary_size -= b - a
        if a < pos:
            new_origin -= b - a
    tiff = mp_index(order, [(kinds[0], primary_size, 0), (kinds[1], len(preview), primary_size - new_origin)])
    marker = b"\xff\xe2" + struct.pack(">H", len(tiff) + 6) + b"MPF\0" + tiff
    for a, b, _ in sorted(sections.values(), reverse=True):
        primary = primary[:a] + (marker if a == pos else b"") + primary[b:]
    check_layout(len(primary) == primary_size)
    return primary + preview


def clear_file(path, stat):
    result = exiftool(path, "-MPF:All=", "-Trailer:All=", "-XMP-hdrgm:All=",
                      "-XMP-GContainer:All=", "-XMP-HDRGainMap:All=", "-overwrite_original_in_place")
    if result.returncode or result.stderr.strip():
        raise RuntimeError(result.stderr.strip() or "ExifTool 写入失败")
    if values(metadata(path), "MPImageType"):
        raise RuntimeError("写入后仍检测到多图数据")
    if os.name == "nt":
        # ExifTool's Windows timestamp conversion rounds creation times.
        restore_windows_creation_time(path, stat)
    # ExifTool's -P truncates sub-second timestamps on this Mac.
    os.utime(path, ns=(stat.st_atime_ns, stat.st_mtime_ns))


def restore_windows_creation_time(path, stat):
    import msvcrt
    from ctypes import wintypes
    # Windows timestamps count 100 ns ticks from 1601 (UNIX time begins in 1970).
    birth = getattr(stat, "st_birthtime_ns", stat.st_ctime_ns) // 100 + 116444736000000000
    creation = wintypes.FILETIME(birth & 0xffffffff, birth >> 32)
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    with path.open("r+b") as stream:
        handle = wintypes.HANDLE(msvcrt.get_osfhandle(stream.fileno()))
        if not kernel.SetFileTime(handle, ctypes.byref(creation), None, None):
            raise ctypes.WinError(ctypes.get_last_error())


def copy_original(path, destination, stat):
    if os.name == "nt":
        # CopyFileW also copies NTFS alternate data streams and file attributes.
        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        if not kernel.CopyFileW(str(path), str(destination), True):
            raise ctypes.WinError(ctypes.get_last_error())
        restore_windows_creation_time(destination, stat)
    else:
        # macOS cp -cp preserves Finder metadata and uses APFS clones when available.
        result = subprocess.run(["/bin/cp", "-cp", str(path), str(destination)],
                                capture_output=True, text=True)
        if result.returncode:
            raise RuntimeError(result.stderr.strip() or "无法复制原图")


def clear_staged(path, stat, backup_enabled, preview_output=None, edit_copy=None):
    backup = path.with_name(path.name + "_original")
    if backup_enabled and os.path.lexists(backup):
        raise RuntimeError("同名备份已存在，原图未修改")
    if not os.access(path, os.W_OK):
        raise PermissionError("无法写入图片")
    with tempfile.TemporaryDirectory(prefix=".clear-jpg-hdr-", dir=path.parent) as scratch:
        work = Path(scratch) / "work.jpg"
        original = Path(scratch) / "original"
        copy_original(path, work, stat)
        if backup_enabled:
            copy_original(path, original, stat)
        if edit_copy is not None:
            edit_copy(work)
            os.utime(work, ns=(stat.st_atime_ns, stat.st_mtime_ns))
        elif preview_output is None:
            clear_file(work, stat)
        else:
            with work.open("wb") as stream:
                stream.write(preview_output)
            checked = metadata(work)
            primary_end = jpeg_end(preview_output)
            if (values(checked, "NumberOfImages") != [2]
                    or values(checked, "MPImageType") != [0x30000, 0x10002]
                    or primary_end is None or values(checked, "MPImageStart") != [0, primary_end]
                    or values(checked, "MPImageLength") != [primary_end, len(preview_output) - primary_end]
                    or work.read_bytes() != preview_output):
                raise RuntimeError("写入后预览图校验失败")
            os.utime(work, ns=(stat.st_atime_ns, stat.st_mtime_ns))
        current = path.lstat()
        if (current.st_dev, current.st_ino, current.st_ctime_ns, current.st_mtime_ns, current.st_size) != (
                stat.st_dev, stat.st_ino, stat.st_ctime_ns, stat.st_mtime_ns, stat.st_size):
            raise RuntimeError("处理期间原图已改变，已停止写入")

        if os.name == "nt":
            # Windows rename refuses to replace an existing backup. ReplaceFileW
            # merges the original file's ACLs, creation time and named streams.
            if backup_enabled:
                os.rename(original, backup)
            kernel = ctypes.WinDLL("kernel32", use_last_error=True)
            if not kernel.ReplaceFileW(str(path), str(work), None, 0, None, None):
                raise ctypes.WinError(ctypes.get_last_error())
            # Merging NTFS named streams can update the replacement's last-write time.
            os.utime(path, ns=(stat.st_atime_ns, stat.st_mtime_ns))
            return
        # Darwin RENAME_EXCL publishes the completed backup without overwriting a collision.
        if backup_enabled:
            libc = ctypes.CDLL(None, use_errno=True)
            if libc.renamex_np(os.fsencode(original), os.fsencode(backup), 0x00000004) != 0:
                code = ctypes.get_errno()
                if code == errno.EEXIST:
                    raise RuntimeError("同名备份已存在，原图未修改")
                raise OSError(code, os.strerror(code), str(backup))
        os.replace(work, path)


BODY_SERIAL_TAGS = {"BodySerialNumber", "CameraSerialNumber", "SerialNumber",
                    "InternalSerialNumber", "InternalSerialNumber2"}
CAMERA_MAKERS = {"Sigma", "Canon", "Nikon", "Sony", "Pentax", "Olympus", "FujiFilm",
                 "Panasonic", "Leica", "GoPro"}


def serial_metadata(path, full=False, previews=False, include_mpf=False):
    options = ("-EXIF:all", "-MakerNotes:all", "-XMP:all", "-ThumbnailImage", "-PreviewImage",
               "-JpgFromRaw") if full else ("-ee", "-*SerialNumber*")
    if previews:
        # Photoshop thumbnails and some vendor previews are generated only on request.
        options += ("-api", "RequestAll=3", "-Preview:all")
        if not include_mpf:
            options += ("--MPF:all",)
    read = exiftool(path, "-j", "-a", "-u", "-b", "-n", "-G0:1:2:4", "-api", "structformat=jsonq",
                    *options, "-Warning", "-Error")
    if read.returncode:
        raise RuntimeError("无法读取照片元数据")
    record = json.loads(read.stdout)[0]
    # Some Sigma previews carry an opaque APP14. We preserve it byte for byte.
    warnings = [message for message in values(record, "Warning")
                if message != "[minor] Unknown APP14 segment"]
    if warnings or values(record, "Error"):
        raise UnsupportedLayout("元数据存在读取警告，无法安全去除机身序列号")
    record.pop("SourceFile", None)
    return record


def body_fields(record):
    return {key: val for key, val in record.items()
            if key.split(":")[-1] in BODY_SERIAL_TAGS and str(val).strip()}


def check_serial_previews(record, scratch, depth=0):
    """ExifTool -ee does not descend into JPEGs in EXIF or Photoshop thumbnails."""
    for key, value in record.items():
        if "Preview" not in key.split(":")[:-1]:
            continue
        tag = key.split(":")[-1]
        kind = "缩略图" if "Thumbnail" in tag else "预览图"
        if not value:
            continue
        if depth >= 5 or not isinstance(value, str) or not value.startswith("base64:"):
            raise UnsupportedLayout(f"无法完整检查嵌入的{kind}，原图已保留")
        embedded = scratch / f"preview-{depth}.bin"
        embedded.write_bytes(base64.b64decode(value[7:], validate=True))
        try:
            nested = serial_metadata(embedded, previews=True, include_mpf=True)
        except (UnsupportedLayout, RuntimeError):
            raise UnsupportedLayout(f"无法完整检查嵌入的{kind}，原图已保留") from None
        if body_fields(nested):
            raise UnsupportedLayout(f"嵌入的{kind}含有机身序列号，原图已保留")
        check_serial_previews(nested, scratch, depth + 1)


def cleaned_serial_block(block, payload):
    block.write_bytes(payload)
    before = serial_metadata(block, full=True)
    targets = body_fields(before)
    if not targets:
        return None
    edits = set()
    exif_fields = set()
    for key in targets:
        groups = key.split(":")
        family, group, tag = groups[0], groups[1], groups[-1]
        if family == "MakerNotes" and group in CAMERA_MAKERS:
            # MakerNote tags are generally permanent but can hold an empty value.
            edits.add(f"-{group}:{tag}^=")
        elif family == "EXIF":
            exif_fields.add(f"-{group}:{tag}")
        elif group in {"XMP-aux", "XMP-exif", "XMP-exifEX", "XMP-tiff"}:
            edits.add(f"-{group}:{tag}=")
        else:
            raise UnsupportedLayout("无法确认此厂商字段能否单独清除")
    if block.suffix == ".xmp":
        edits.add("-XMP-x:XMPToolkit=" + next(iter(values(before, "XMPToolkit")), ""))
    options = ("-api", "Compact=All", "-overwrite_original_in_place", *sorted(edits))
    result = exiftool(block, *options, *(name + "=" for name in sorted(exif_fields)))
    if exif_fields and "Can't delete all meta information from EXIF file" in result.stderr:
        # The body number was the only optional tag. Keep mandatory fields by blanking it.
        block.write_bytes(payload)
        result = exiftool(block, *options, *(name + "^=" for name in sorted(exif_fields)))
    if result.returncode or result.stderr.strip():
        raise UnsupportedLayout("机身序列号字段无法单独清除")
    after = serial_metadata(block, full=True)
    if body_fields(after):
        raise UnsupportedLayout("厂商元数据中仍有机身序列号，原图已保留")
    def kept_tags(record):
        # ThumbnailOffset may move inside the EXIF segment. Compare the thumbnail bytes instead.
        return Counter((key.split(":")[0], key.split(":")[1], key.split(":")[-1], json.dumps(val))
                       for key, val in record.items() if key.split(":")[-1] not in
                       BODY_SERIAL_TAGS | {"ThumbnailOffset"})
    if kept_tags(before) != kept_tags(after):
        raise UnsupportedLayout("无法在保留其他拍摄信息的同时清除机身序列号")
    return block.read_bytes(), {str(value) for value in targets.values()}


def serial_images(data):
    """Locate each consecutive JPEG and its metadata, including the outer MPF previews."""
    start = 0
    while start < len(data):
        if data[start:start + 2] != b"\xff\xd8":
            raise UnsupportedLayout("含有无法检查的附加数据，原图已保留")
        segments = []
        for marker, pos, end in jpeg_markers(data, start):
            if 0xe0 <= marker <= 0xef or marker == 0xfe:
                segments.append((marker, pos + 4, end))
            elif marker == 0xd9:
                break
        else:
            raise UnsupportedLayout("JPEG 图像不完整，无法安全清除")
        yield start, end, segments
        start = end
        while start < len(data) and data[start] == 0:
            start += 1


def remove_body_serial(path, stat, backup_enabled):
    original = path.read_bytes()
    if not original.startswith(b"\xff\xd8"):
        return "不是 JPEG 文件"
    try:
        segments = []
        replacements = []
        previous_values = set()
        with tempfile.TemporaryDirectory(prefix="jpg-serial-") as temp:
            scratch = Path(temp)
            for start, end, headers in serial_images(original):
                image = path
                if start:
                    image = scratch / "aux.jpg"
                    image.write_bytes(original[start:end])
                info = serial_metadata(image, previews=True)
                check_serial_previews(info, scratch)
                previous_values.update(str(val) for val in body_fields(info).values())
                segments.extend(headers)
            for marker, start, end in segments:
                if marker != 0xe1:
                    continue
                if original.startswith(b"Exif\0\0", start, end):
                    offset, suffix, pad = start + 6, ".exif", b"\0"
                elif original.startswith(XMP_ID, start, end):
                    offset, suffix, pad = start + len(XMP_ID), ".xmp", b" "
                else:
                    continue
                block = scratch / ("metadata" + suffix)
                old = original[offset:end]
                edited = cleaned_serial_block(block, old)
                if edited is None:
                    continue
                new, old_values = edited
                previous_values.update(old_values)
                if len(new) > len(old):
                    raise UnsupportedLayout("清除后元数据过长，无法保留原有图片索引")
                replacements.append((offset, end, new.ljust(len(old), pad)))
        if not replacements:
            return ("序列号位于不支持的元数据中，原图已保留" if previous_values
                    else "未检测到机身序列号（原图不含，或已去除）")

        def write_verified(work):
            with work.open("r+b") as stream:
                for start, end, new in replacements:
                    stream.seek(start)
                    stream.write(new)
            verification = serial_metadata(work)
            if body_fields(verification):
                raise UnsupportedLayout("仍检测到机身序列号，原图已保留")
            # A lens may legitimately have the same identifier. Keep its separate field.
            lens = {str(val) for val in values(verification, "LensSerialNumber")}
            patterns = []
            for number in previous_values - lens:
                token = re.escape(number.encode("utf-8"))
                # Short values (e.g. 1) also occur inside dates, focal lengths, JPEG
                # tables, etc. Check them as delimited TIFF strings or XML values.
                patterns.append(re.compile(token if len(number) >= 6 else
                    b"(?:^|[\x00'\" >])" + token + b"(?=$|[\x00'\" <])"))
            with work.open("rb") as stream:
                for _, start, end in segments:
                    stream.seek(start)
                    payload = stream.read(end - start)
                    if any(pattern.search(payload) for pattern in patterns):
                        raise UnsupportedLayout("其他元数据仍含有相同的序列号，原图已保留")

        clear_staged(path, stat, backup_enabled, edit_copy=write_verified)
    except UnsupportedLayout as error:
        return str(error)
    return None


def is_link(path):
    if os.name == "nt":
        return bool(path.lstat().st_file_attributes & stat_flags.FILE_ATTRIBUTE_REPARSE_POINT)
    return path.is_symlink()


def recursive_jpegs(root, visited, report):
    def read_error(error):
        report["failed"].append([str(error.filename or root), str(error)])

    for current, folders, files in os.walk(root, onerror=read_error, followlinks=False):
        folder = Path(current)
        try:
            info = folder.lstat()
            identity = (info.st_dev, info.st_ino) if info.st_ino else folder
            if identity in visited or is_link(folder):
                folders.clear()
                continue
            visited.add(identity)
        except OSError as error:
            folders.clear()
            read_error(error)
            continue
        # Windows junctions can point back to an ancestor or outside the selected tree.
        if os.name == "nt":
            descend = []
            for name in folders:
                try:
                    if not is_link(folder / name):
                        descend.append(name)
                except OSError as error:
                    read_error(error)
            folders[:] = descend
        folders.sort()
        for name in sorted(files):
            if name.lower().endswith((".jpg", ".jpeg")):
                yield folder / name


def selected_files(paths, report, recursive=False, input_kind=None):
    candidates = []
    visited = set()
    for path in dict.fromkeys(Path(raw).absolute() for raw in paths):
        try:
            if input_kind == "files":
                # An explicit photo selection never expands, even if a path is replaced by a directory.
                candidates.append(path)
                continue
            if not is_link(path) and path.is_dir():
                if recursive:
                    candidates.extend(recursive_jpegs(path, visited, report))
                    continue
                candidates.extend(sorted(
                    (child for child in path.iterdir()
                     if child.suffix.lower() in (".jpg", ".jpeg")),
                    key=lambda item: item.name,
                ))
            elif input_kind == "folders":
                report["failed"].append([str(path), "所选位置不是普通文件夹或已不可用"])
            else:
                candidates.append(path)
        except OSError as error:
            report["failed"].append([str(path), str(error)])

    # Deduplicate before edits: writing with a backup can replace a file's inode.
    unique = {}
    for path in dict.fromkeys(candidates):
        try:
            stat = path.lstat()
            identity = (stat.st_dev, stat.st_ino) if stat.st_ino else path
        except OSError:
            identity = path  # The per-file check below reports unreadable or missing items.
        unique.setdefault(identity, path)
    return unique


def emit_progress(done, total):
    print(f"PROGRESS {done} {total}", file=sys.stderr, flush=True)


def collect_focal_length(path, groups):
    record = metadata(path, ("-FileType", "-ExifIFD:FocalLength", "-XMP-exif:FocalLength", "-Warning", "-Error"))
    if values(record, "FileType") != ["JPEG"]:
        return "不是 JPEG 文件"
    for group in ("ExifIFD", "XMP-exif"):
        for key, value in record.items():
            if key.startswith(group + ":") and key.endswith(":FocalLength"):
                if isinstance(value, (int, float)) and math.isfinite(value) and value > 0:
                    if value not in groups:
                        groups[value] = {"mm": value, "sample_path": str(path), "photo_paths": []}
                    row = groups[value]
                    row["photo_paths"].append(str(path))
                    row["count"] = len(row["photo_paths"])
                    return None
    return "没有记录有效的实际焦距"


def clear_gain_map(path, stat, backup):
    record = metadata(path)
    preview_output = None
    image_types = values(record, "MPImageType")
    if image_types == [0x30000, 0x10002, 0x50000]:
        try:
            preview_output = keep_preview(path, record)
            reason = None
        except UnsupportedLayout as error:
            reason = str(error)
    else:
        reason = skip_reason(path, record)
    if reason:
        if 0x50000 in image_types and values(record, "FileType") == ["JPEG"]:
            return f"检测到 HDR 增益图，但无法安全清除（{reason}）"
        return reason
    if os.name == "nt" and stat.st_file_attributes & stat_flags.FILE_ATTRIBUTE_READONLY:
        raise PermissionError("图片为只读文件")
    if backup or preview_output is not None:
        clear_staged(path, stat, backup, preview_output)
    else:
        clear_file(path, stat)
    return None


ACTIONS = ("clear-hdr", "focal-stats", "remove-body-serial")


PRIME_FOCAL_LENGTHS = (8, 10, 12, 14, 16, 18, 20, 24, 28, 35, 40, 45, 50, 55, 60,
                       65, 75, 85, 90, 100, 105, 135, 180, 200, 300, 400, 500, 600, 800)


def estimate_prime(rows):
    if not rows:
        return None
    rows = sorted(rows, key=lambda row: row["mm"])
    lengths = [row["mm"] for row in rows]
    total = sum(row["count"] for row in rows)
    # Adjacent primes split their photos at the geometric mean (equal focal-length ratios).
    splits = {(a, b): bisect_right(lengths, math.sqrt(a * b)) for a, b in combinations(PRIME_FOCAL_LENGTHS, 2)}
    prefix = {}
    for prime in PRIME_FOCAL_LENGTHS:
        cutoffs = {index for pair, index in splits.items() if prime in pair}
        cumulative = {0: (0, 0.0)}
        start = covered = 0
        distance = 0.0
        for end in sorted(cutoffs | {len(rows)}):
            for row in rows[start:end]:
                mm, count = row["mm"], row["count"]
                if prime * 5 <= mm * 6 and mm * 5 <= prime * 6:
                    covered += count
                distance += count * abs(math.log(mm) - math.log(prime))
            cumulative[end] = (covered, distance)
            start = end
        if covered:
            prefix[prime] = cumulative
    if not prefix:
        return "这批照片的实际焦距都超出了候选定焦的覆盖范围，暂时无法推荐。"

    def score(kit):
        boundaries = [0] + [splits[pair] for pair in zip(kit, kit[1:])] + [len(rows)]
        counts = []
        distance = 0.0
        for prime, start, end in zip(kit, boundaries, boundaries[1:]):
            before_count, before_distance = prefix[prime][start]
            after_count, after_distance = prefix[prime][end]
            counts.append(after_count - before_count)
            distance += after_distance - before_distance
        return -sum(counts), round(distance / total, 12), kit, counts

    best = min(score((prime,)) for prime in prefix)
    min_gain = max(2, (15 * total + 99) // 100)
    for size in range(2, min(3, len(prefix)) + 1):
        candidate = min(score(kit) for kit in combinations(prefix, size))
        if best[0] - candidate[0] < min_gain:
            break
        best = candidate
    negative_covered, _, kit, counts = best
    lines = [f"{prime} mm 定焦　{count} 张（{count / total:.1%}）" for prime, count in zip(kit, counts)]
    if len(kit) > 1:
        covered = -negative_covered
        lines.append(f"合计覆盖 {covered} / {total} 张（{covered / total:.1%}）")
    return "\n".join(lines)


def run(paths, backup=False, progress=None, action="clear-hdr", recursive=False, input_kind=None):
    if action not in ACTIONS:
        raise ValueError("未知的照片操作")
    if input_kind not in (None, "files", "folders"):
        raise ValueError("未知的文件范围")
    if recursive and input_kind == "files":
        raise ValueError("只有文件夹范围可以包含子文件夹")
    report = {"processed": [], "skipped": [], "failed": []}
    focal_groups = {}
    if not EXIFTOOL or not os.access(EXIFTOOL, os.X_OK):
        reason = "App 内的 ExifTool 缺失，请重新安装小工具" if BUNDLED else "未找到已安装的 ExifTool"
        report["failed"].append(["ExifTool", reason])
        files = {}
    else:
        files = selected_files(paths, report, recursive=recursive, input_kind=input_kind)
    checked = len(report["failed"])
    total = checked + len(files)
    if progress:
        progress(0, total)
        if checked:
            progress(checked, total)
    for done, (identity, path) in enumerate(files.items(), start=checked + 1):
        try:
            if is_link(path):
                report["skipped"].append([str(path), "不处理链接或重解析点"])
                continue
            if not path.is_file() or path.suffix.lower() not in (".jpg", ".jpeg"):
                report["skipped"].append([str(path), "只处理 JPG/JPEG 普通文件"])
                continue
            stat = path.stat()
            if isinstance(identity, tuple) and identity != (stat.st_dev, stat.st_ino):
                raise RuntimeError("图片在准备期间已被替换")
            # In-place writes also affect other hard links, outside the Finder selection.
            if action != "focal-stats" and stat.st_nlink > 1:
                report["skipped"].append([str(path), "文件存在硬链接"])
                continue
            if action == "focal-stats":
                reason = collect_focal_length(path, focal_groups)
            elif action == "remove-body-serial":
                reason = remove_body_serial(path, stat, backup)
            else:
                reason = clear_gain_map(path, stat, backup)
            if reason:
                report["skipped"].append([str(path), reason])
            else:
                report["processed"].append(str(path))
        except (OSError, ValueError, RuntimeError) as error:
            report["failed"].append([str(path), str(error)])
        finally:
            if progress:
                progress(done, total)
    if action == "focal-stats":
        report["focal_lengths"] = [focal_groups[mm] for mm in sorted(focal_groups)]
    return report


def menu_result(report, action="clear-hdr"):
    processed, skipped, failed = (len(report[key]) for key in ("processed", "skipped", "failed"))
    title = "清除成功" if processed else "处理完成"
    if failed:
        title = "部分照片清除失败" if processed else "清除失败"
    message = f"成功 {processed} 个，跳过 {skipped} 个，失败 {failed} 个。"
    result = dict(report)
    if action == "focal-stats":
        title = "焦距统计"
        message = f"已统计 {processed} 张，跳过 {skipped} 张，失败 {failed} 张。"
        lengths = report.get("focal_lengths", [])
        result.update(stats_summary=message, prime_estimate=estimate_prime(lengths), focal_lengths=lengths)
        if processed:
            rows = [
                f"{item['mm']} mm　·　{item['count']} 张　·　{item['count'] / processed:.1%}"
                for item in lengths
            ]
            message += "\n\n实际焦距 · 张数 · 占已统计照片\n" + "\n".join(rows)
    elif action == "remove-body-serial":
        title = "去除机身序列号"
    details = []
    if skipped:
        reasons = Counter(reason for _, reason in report["skipped"])
        details.append("跳过原因\n" + "\n".join(
            f"{count} 个 · {reason}" for reason, count in reasons.most_common()
        ))
    if failed:
        failures = "\n".join(
            f"{Path(path).name}：{reason}" for path, reason in report["failed"][:5]
        )
        if failed > 5:
            failures += f"\n另有 {failed - 5} 个失败项。"
        details.append("失败原因\n" + failures)
    if not (processed or skipped or failed):
        details.append("所选位置没有 JPG/JPEG 图片。")
    detail_text = "\n\n".join(details)
    if detail_text:
        message += "\n\n" + detail_text
    if action == "focal-stats":
        result["stats_details"] = detail_text
    return dict(result, title=title, message=message)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--action", choices=ACTIONS, default="clear-hdr")
    parser.add_argument("--backup", action="store_true", help="keep an original beside each edited JPEG")
    parser.add_argument("--stdin-paths", action="store_true", help="read a UTF-8 JSON array of absolute paths")
    parser.add_argument("--progress", action="store_true", help="write per-item progress to stderr")
    parser.add_argument("--input-kind", choices=("files", "folders"), help="restrict menu inputs to photos or folders")
    parser.add_argument("--recursive", action="store_true", help="include JPEGs in all descendant folders")
    parser.add_argument("paths", nargs="*")
    options = parser.parse_args()
    try:
        paths = options.paths
        if options.stdin_paths:
            if paths:
                raise ValueError("输入来源重复")
            paths = json.loads(sys.stdin.buffer.read().decode("utf-8-sig"))
            if not isinstance(paths, list) or not all(
                isinstance(p, str) and os.path.isabs(p) and "\x00" not in p for p in paths
            ):
                raise ValueError("菜单请求必须包含绝对文件路径")
        outcome = run(paths, backup=options.backup, progress=emit_progress if options.progress else None,
                      action=options.action, recursive=options.recursive, input_kind=options.input_kind)
    except ValueError as error:
        outcome = {"processed": [], "skipped": [], "failed": [["菜单请求", str(error)]]}
        if options.progress:
            emit_progress(0, 1)
            emit_progress(1, 1)
    sys.stdout.reconfigure(encoding="utf-8")
    print(json.dumps(menu_result(outcome, options.action), ensure_ascii=False))
    raise SystemExit(1 if outcome["failed"] else 0)
