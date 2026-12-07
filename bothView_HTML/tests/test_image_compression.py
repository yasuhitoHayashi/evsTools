import gzip
import errno
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest import mock

import cv2
import numpy as np

from bothviewer.core.image_compression import compress_pgm, compress_recording_images
from bothviewer.core.recordings import read_frame_bgr, session_detail, playback_manifest
import test_recording_catalog as catalog_tests


class ImageCompressionTests(unittest.TestCase):
    def test_preserves_full_original_and_pixels(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "frame.pgm"
            pixels = np.tile(np.arange(128, dtype=np.uint8), (128, 1))
            cv2.imwrite(str(path), pixels)
            original = path.read_bytes()
            result = compress_pgm(path)
            self.assertTrue(result["compressed"])
            self.assertFalse(path.exists())
            restored = gzip.decompress(Path(str(path) + ".gz").read_bytes())
            self.assertEqual(restored, original)
            np.testing.assert_array_equal(cv2.imdecode(np.frombuffer(restored, np.uint8), -1), pixels)

    def test_incompressible_file_keeps_original(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "frame.pgm"
            original = b"P5\n8 8\n255\n" + os.urandom(64)
            path.write_bytes(original)
            self.assertFalse(compress_pgm(path)["compressed"])
            self.assertEqual(path.read_bytes(), original)
            self.assertFalse(Path(str(path) + ".gz").exists())

    def test_corrupt_existing_destination_never_deletes_original(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "frame.pgm"
            original = b"P5\n64 64\n255\n" + bytes(4096)
            path.write_bytes(original)
            Path(str(path) + ".gz").write_bytes(b"damaged")
            result = compress_recording_images(folder)
            self.assertEqual(result["failed_frames"], 1)
            self.assertEqual(path.read_bytes(), original)

    def test_failed_publication_preserves_original_and_removes_temporary(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "frame.pgm"
            original = b"P5\n64 64\n255\n" + bytes(4096)
            path.write_bytes(original)
            with mock.patch("bothviewer.core.image_compression.os.link", side_effect=OSError("disk failure")):
                result = compress_recording_images(folder)
            self.assertEqual(result["failed_frames"], 1)
            self.assertEqual(path.read_bytes(), original)
            self.assertEqual(list(Path(folder).iterdir()), [path])

    def test_exfat_style_disk_without_hard_links(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "frame.pgm"
            original = b"P5\n64 64\n255\n" + bytes(4096)
            path.write_bytes(original)
            with mock.patch("bothviewer.core.image_compression.os.link",
                            side_effect=OSError(errno.EOPNOTSUPP, "unsupported")):
                self.assertTrue(compress_pgm(path)["compressed"])
            self.assertEqual(gzip.decompress(Path(str(path) + ".gz").read_bytes()), original)
            self.assertFalse(path.exists())

    def test_resume_with_valid_destination(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "frame.pgm"
            original = b"P5\n64 64\n255\n" + bytes(4096)
            path.write_bytes(original)
            Path(str(path) + ".gz").write_bytes(gzip.compress(original))
            self.assertTrue(compress_pgm(path)["compressed"])
            self.assertFalse(path.exists())

    def test_catalog_preview_and_playback_accept_original_audit_names(self):
        with tempfile.TemporaryDirectory() as folder:
            session_id = catalog_tests.RecordingCatalogTests().make_session(folder)
            images = Path(folder) / session_id / "frame" / "images"
            before = read_frame_bgr(folder, session_id, "frame_000.pgm")
            path = images / "frame_000.pgm"
            Path(str(path) + ".gz").write_bytes(gzip.compress(path.read_bytes()))
            path.unlink()
            np.testing.assert_array_equal(read_frame_bgr(folder, session_id, "frame_000.pgm"), before)
            np.testing.assert_array_equal(read_frame_bgr(folder, session_id, "frame_000.pgm.gz"), before)
            detail = session_detail(folder, session_id)
            self.assertIn("frame_000.pgm.gz", detail["preview_images"])
            with mock.patch("bothviewer.core.recordings._raw_clock_alignment", return_value={"offset_us": 999900}):
                manifest = playback_manifest(folder, session_id)
            self.assertEqual(len(manifest["frames"]), 2)
