import json
from pathlib import Path
from types import SimpleNamespace
import tempfile
import unittest
from unittest import mock

import cv2
import numpy as np

from bothviewer.api.data import create_data_app
from bothviewer.api.frame import create_frame_app
from bothviewer.core.image_storage import compact_recording_images
from bothviewer.core.recordings import read_frame_bgr
from bothviewer.core.video_export import frame_timeline, overlay_events, validate_options
import test_recording_catalog as catalog_tests


class StoragePlaybackTests(unittest.TestCase):
    def test_compact_modes_resize_color_and_keep_audit_playback(self):
        for mode, divisor in (("compact_half", 2), ("compact_quarter", 4)):
            with self.subTest(mode=mode), tempfile.TemporaryDirectory() as folder:
                sid = catalog_tests.RecordingCatalogTests().make_session(folder)
                frame = Path(folder) / sid / "frame"
                csv_before = (frame / "frame_events.csv").read_bytes()
                result = compact_recording_images(frame, mode)
                self.assertEqual(result["failed_frames"], 0)
                self.assertEqual(result["converted_frames"], 2)
                image = read_frame_bgr(folder, sid, "frame_000.pgm")
                self.assertEqual(image.shape, (8 // divisor, 8 // divisor, 3))
                self.assertFalse((frame / "images/frame_000.pgm").exists())
                self.assertEqual((frame / "frame_events.csv").read_bytes(), csv_before)
                self.assertEqual(frame_timeline(folder, sid)["width"], 8 // divisor)
                frame_timeline.cache_clear()

    def test_jpeg_failure_preserves_original(self):
        with tempfile.TemporaryDirectory() as folder:
            sid = catalog_tests.RecordingCatalogTests().make_session(folder)
            frame = Path(folder) / sid / "frame"
            before = (frame / "images/frame_000.pgm").read_bytes()
            with mock.patch("bothviewer.core.image_storage.cv2.imencode", return_value=(False, None)):
                result = compact_recording_images(frame, "compact_half")
            self.assertEqual(result["failed_frames"], 2)
            self.assertEqual((frame / "images/frame_000.pgm").read_bytes(), before)

    def test_playback_directory_is_independent_and_accepts_session_path(self):
        with tempfile.TemporaryDirectory() as capture, tempfile.TemporaryDirectory() as playback:
            sid = catalog_tests.RecordingCatalogTests().make_session(playback)
            app = create_data_app(capture)
            client = app.test_client()
            response = client.post("/playback-directory", json={"path": str(Path(playback) / sid)})
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.json["session_id"], sid)
            self.assertEqual(client.get("/recordings").json["save_location"], str(Path(playback).resolve()))
            detail = client.get(f"/recordings/{sid}")
            self.assertEqual(detail.status_code, 200)
            self.assertEqual(detail.headers["Cache-Control"], "no-store")
            self.assertEqual(client.get(f"/recordings/{sid}/preview/frame_000.pgm").status_code, 200)
            self.assertEqual(client.get(f"/recordings/{sid}/exports").status_code, 200)
            self.assertEqual(app.extensions["video_exports"].save_location, str(Path(playback).resolve()))
            self.assertEqual(client.post("/playback-directory", json={"path": str(Path(playback) / "missing")}).status_code, 400)
            self.assertEqual(client.get("/playback-directory").json["path"], str(Path(playback).resolve()))
            app.extensions["video_exports"].jobs["job"] = {"id": "job", "state": "running"}
            self.assertEqual(client.post("/playback-directory", json={"path": capture}).status_code, 409)

    def test_capture_directory_unchanged_and_mode_settings_guarded(self):
        with tempfile.TemporaryDirectory() as capture, tempfile.TemporaryDirectory() as playback:
            streamer = SimpleNamespace(save_location=capture, recording=False, recording_finalizing=False)
            app = create_frame_app(lambda: streamer, bandwidth_presets={},
                                   default_trigger_source="Line1", default_trigger_activation="RisingEdge")
            client = app.test_client()
            self.assertEqual(client.post("/playback-directory", json={"path": playback}).status_code, 200)
            self.assertEqual(streamer.save_location, capture)
            self.assertEqual(client.post("/set_image_storage", json={"mode": "invalid"}).status_code, 400)
            with mock.patch("bothviewer.api.frame.load_config", return_value={}), mock.patch("bothviewer.api.frame.save_config") as save:
                self.assertEqual(client.post("/set_image_storage", json={"mode": "compact_half"}).status_code, 200)
                self.assertEqual(save.call_args.args[0]["recording"]["imageStorage"], "compact_half")
            streamer.recording = True
            self.assertEqual(client.post("/set_image_storage", json={"mode": "lossless"}).status_code, 409)

    def test_overlay_preserves_background_and_blends_positive_negative_events(self):
        frame = np.full((8, 8, 3), 100, np.uint8)
        events = np.full_like(frame, 128)
        events[1, 1] = 0
        events[2, 2] = 255
        image = overlay_events(frame, events, .5)
        self.assertEqual(image[0, 0].tolist(), [100] * 3)
        self.assertEqual(image[1, 1].tolist(), [50] * 3)
        self.assertEqual(image[2, 2].tolist(), [178] * 3)
        options = validate_options({"layout": "overlay", "opacity": .5}, 1)
        self.assertEqual(options["layout"], "overlay")
        for opacity in (-.1, 1.1, float("nan")):
            with self.assertRaises(ValueError):
                validate_options({"layout": "overlay", "opacity": opacity}, 1)
