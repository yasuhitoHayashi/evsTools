import csv
import json
from pathlib import Path
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

import cv2
import numpy as np

from bothviewer.api.data import create_data_app
from bothviewer.core.video_export import (
    RollingEvents, VideoExportManager, event_position, ffmpeg_path,
    frame_at, frame_timeline, sample_time, source_info, validate_options, video_geometry,
)


class ExportTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.session = self.root / 'sample'
        self.images = self.session / 'frame/images'
        self.images.mkdir(parents=True)
        (self.session / 'frame/camera_settings.json').write_text('{"PixelFormat":"BayerRG8"}')
        with (self.session / 'frame/frame_events.csv').open('w') as file:
            writer = csv.DictWriter(file, fieldnames=['filename', 'sequence', 'host_monotonic_ns', 'host_utc_ns'])
            writer.writeheader()
            for index, (timestamp, brightness) in enumerate([(0, 30), (.1, 110), (.3, 220)]):
                name = f'frame{index}.pgm'
                cv2.imwrite(str(self.images / name), np.full((24, 32), brightness, np.uint8))
                writer.writerow(dict(filename=name, sequence=index, host_monotonic_ns=1_000_000_000 + round(timestamp * 1e9),
                                     host_utc_ns=10_000_000_000 + round(timestamp * 1e9)))
        self.manager = VideoExportManager(str(self.root))

    def tearDown(self):
        frame_timeline.cache_clear()
        self.tmp.cleanup()

    def wait_job(self, job, timeout=10):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            result = self.manager.snapshot(job['id'])
            if result['state'] not in ('queued', 'running', 'cancelling'):
                return result
            time.sleep(.01)
        self.fail('export did not finish')

    def test_timeline_preserves_gaps_and_extends_last_frame(self):
        timeline = frame_timeline(str(self.root), 'sample')
        self.assertEqual(timeline['times'], [0, .1, .3])
        self.assertAlmostEqual(timeline['duration_seconds'], .45)
        self.assertEqual(frame_at(timeline['times'], .25), 1)
        self.assertEqual(frame_at(timeline['times'], .3), 2)
        self.assertFalse(source_info(str(self.root), 'sample')['has_events'])

    def test_saved_failures_never_export_existing_partial_images(self):
        (self.session / 'frame/saved_frames.csv').write_text('filename,write_ok\nframe0.pgm,0\nframe1.pgm,0\n')
        with self.assertRaisesRegex(ValueError, '保存フレーム'):
            frame_timeline(str(self.root), 'sample')

    def test_options_and_slow_motion_sampling(self):
        options = validate_options(dict(start_seconds=.1, end_seconds=.3, speed=.25, fps=30), .45)
        self.assertEqual(options['output_frames'], 24)
        self.assertAlmostEqual(sample_time(options, 12), .2)
        for payload in ({'start_seconds': -1}, {'end_seconds': 1}, {'start_seconds': float('nan')},
                        {'end_seconds': 'inf'}, {'speed': 0}, {'fps': True}, {'layout': '../evs_b'},
                        {'timestamps': 'yes'}, {'fps': 300}, {'quality': []}):
            with self.subTest(payload=payload), self.assertRaises(ValueError):
                validate_options(payload, .45)

    def test_video_dimensions_even_and_preserve_source_size(self):
        self.assertEqual(video_geometry(1800, 1012, 'frame', 'standard'), (1280, 720))
        self.assertEqual(video_geometry(1800, 1012, 'side_by_side', 'standard'), (1280, 360))
        self.assertEqual(video_geometry(1800, 1012, 'frame', 'detail'), (1800, 1012))

    def test_event_interpolation_does_not_cross_reset(self):
        frames = [{'filename': 'a', 'time': 0}, {'filename': 'b', 'time': .1}]
        anchors = {'a': {'stream_epoch': 0, 'raw_time_us': 1000}, 'b': {'stream_epoch': 0, 'raw_time_us': 101000}}
        self.assertEqual(event_position(frames, anchors, 0, .05), (0, 51000))
        anchors['b']['stream_epoch'] = 1
        self.assertEqual(event_position(frames, anchors, 0, .05), (0, 1000))
        self.assertIsNone(event_position(frames, {}, 0, .05))

    def test_frame_only_real_mp4_needs_no_raw_and_keeps_trim_speed(self):
        job = self.manager.start('sample', dict(start_seconds=.1, end_seconds=.3, speed=.5, timestamps=False))
        result = self.wait_job(job)
        self.assertEqual(result['state'], 'completed', result)
        video = result['result']
        self.assertAlmostEqual(video['duration_seconds'], .4)
        self.assertEqual(video['options']['output_frames'], 12)
        path = self.manager.download_path('sample', video['filename'])
        cap = cv2.VideoCapture(path)
        frames = []
        while True:
            ok, image = cap.read()
            if not ok:
                break
            frames.append(image)
        cap.release()
        self.assertEqual(len(frames), 12)
        self.assertTrue(all(abs(float(image.mean()) - 110) < 8 for image in frames))
        self.assertEqual(len(self.manager.completed('sample')), 1)
        self.assertTrue((self.images / 'frame0.pgm').exists())
        self.assertFalse(video['absolute_sync_verified'])

    def test_overlay_export_uses_one_canvas_and_preserves_frame_background(self):
        primary = self.session / 'evs/events.raw'
        primary.parent.mkdir()
        primary.write_bytes(b'fixture raw')
        timeline = frame_timeline(str(self.root), 'sample')
        manifest = {'frames': [dict(filename=f['filename'], stream_epoch=0,
                                   raw_time_us=round(f['time'] * 1e6)) for f in timeline['frames']],
                    'raw_files': {0: 'events.raw'}, 'sync_mode_counts': {}, 'raw_clock_alignment': {}}
        class FakeEvents:
            def __init__(self, path):
                pass
            def image(self, *args):
                image = np.full((24, 32, 3), 128, np.uint8)
                image[6:18, 10:22] = (255, 0, 255)
                return image
        with patch('bothviewer.core.video_export.playback_manifest', return_value=manifest), \
                patch('bothviewer.core.video_export.RollingEvents', FakeEvents):
            result = self.wait_job(self.manager.start('sample', {
                'layout': 'overlay', 'opacity': 1, 'start_seconds': .1,
                'end_seconds': .3, 'timestamps': False}))
        self.assertEqual(result['state'], 'completed', result)
        self.assertEqual(result['result']['width'], 32)
        path = self.manager.download_path('sample', result['result']['filename'])
        video = cv2.VideoCapture(str(path))
        ok, image = video.read()
        video.release()
        self.assertTrue(ok)
        self.assertLess(abs(int(image[2, 2, 0]) - 110), 30)
        self.assertGreater(int(image[12, 16, 2]), int(image[12, 16, 1]) + 80)

    def test_bothview_plus_extra_exports_only_primary_pair(self):
        primary = self.session / 'evs/events.raw'
        extra = self.session / 'evs_b/events.raw'
        for path in (primary, extra):
            path.parent.mkdir()
            path.write_bytes(b'fixture raw')
        timeline = frame_timeline(str(self.root), 'sample')
        manifest = {'frames': [dict(filename=f['filename'], stream_epoch=0,
                                    raw_time_us=round(f['time'] * 1e6)) for f in timeline['frames']],
                    'raw_files': {0: 'events.raw'}, 'sync_mode_counts': {'trigger_candidate': 3},
                    'raw_clock_alignment': {}}
        opened = []
        class FakeEvents:
            def __init__(self, path):
                opened.append(Path(path))
            def image(self, *args):
                return np.full((24, 32, 3), (0, 255, 0), np.uint8)
        with patch('bothviewer.core.video_export.playback_manifest', return_value=manifest), \
                patch('bothviewer.core.video_export.RollingEvents', FakeEvents):
            result = self.wait_job(self.manager.start('sample', {
                'layout': 'side_by_side', 'start_seconds': .1, 'end_seconds': .3, 'timestamps': False}))
        self.assertEqual(result['state'], 'completed', result)
        self.assertEqual(opened, [primary.resolve()])
        video = result['result']
        self.assertEqual(video['event_source'], 'evs')
        self.assertEqual((video['width'], video['height']), (64, 24))
        cap = cv2.VideoCapture(self.manager.download_path('sample', video['filename']))
        ok, image = cap.read()
        cap.release()
        self.assertTrue(ok)
        self.assertLess(abs(float(image[:, :32].mean()) - 110), 8)
        self.assertGreater(float(image[:, 32:, 1].mean()), 240)
        self.assertLess(float(image[:, 32:, 2].mean()), 15)

    def test_missing_primary_raw_never_falls_back_to_extra_evs(self):
        extra = self.session / 'evs_b'
        extra.mkdir()
        (extra / 'events.raw').write_bytes(b'additional camera only')
        self.assertFalse(source_info(str(self.root), 'sample')['has_events'])
        with self.assertRaisesRegex(ValueError, 'BothView側のEVS RAW'):
            self.manager.start('sample', {'layout': 'side_by_side'})

    def test_single_job_cancel_and_no_partial_publish(self):
        entered, release = threading.Event(), threading.Event()
        # Populate the source timeline before intercepting the renderer.
        source_info(str(self.root), 'sample')
        def hold(*args):
            entered.set()
            release.wait(4)
            return np.zeros((24, 32, 3), np.uint8)
        with patch('bothviewer.core.video_export.read_frame_bgr', side_effect=hold):
            job = self.manager.start('sample', {})
            self.assertTrue(entered.wait(3))
            with self.assertRaises(RuntimeError):
                self.manager.start('sample', {})
            self.manager.cancel(job['id'])
            release.set()
            result = self.wait_job(job)
        self.assertEqual(result['state'], 'cancelled')
        # Publication is withheld before cleanup; allow worker finally to finish.
        deadline = time.monotonic() + 3
        while list((self.session / 'exports').iterdir()) and time.monotonic() < deadline:
            time.sleep(.01)
        self.assertEqual(list((self.session / 'exports').iterdir()), [])

    def test_encoder_failure_is_reported_and_not_downloadable(self):
        source_info(str(self.root), 'sample')
        with patch('bothviewer.core.video_export.subprocess.Popen', side_effect=OSError('disk full')):
            result = self.wait_job(self.manager.start('sample', {}))
        self.assertEqual(result['state'], 'failed')
        self.assertIn('disk full', result['message'])
        self.assertEqual(self.manager.completed('sample'), [])

    def test_api_and_paths_are_restricted(self):
        client = create_data_app(str(self.root)).test_client()
        result = client.get('/recordings/sample/exports')
        self.assertEqual(result.status_code, 200)
        self.assertFalse(result.json['source']['has_events'])
        self.assertEqual(client.post('/recordings/sample/exports', json={'layout': 'side_by_side'}).status_code, 400)
        self.assertEqual(client.get('/exports/missing').status_code, 404)
        with self.assertRaises(ValueError):
            self.manager.download_path('sample', '../frame0.pgm')
        with self.assertRaises(FileNotFoundError):
            self.manager.download_path('sample', 'unfinished.mp4')
        (self.session / 'exports').symlink_to(self.root.parent, target_is_directory=True)
        with self.assertRaises(ValueError):
            self.manager.completed('sample')


class RollingReaderTests(unittest.TestCase):
    def test_overlap_is_retained_without_reopening_and_polarity_is_last_event(self):
        from metavision_sdk_base import EventCD
        events = np.zeros(5, dtype=EventCD)
        events['x'] = [0, 1, 1, 2, 3]
        events['y'] = 2
        events['t'] = [5, 15, 25, 35, 45]
        events['p'] = [1, 1, 0, 1, 0]
        instances = []
        class Reader:
            def __init__(self, *args, **kwargs):
                self.current_time = 0
                instances.append(self)
            def get_size(self): return 5, 5
            def is_done(self): return self.current_time >= 50
            def seek_time(self, value): self.current_time = value
            def load_delta_t(self, delta):
                result = events[(events['t'] >= self.current_time) & (events['t'] < self.current_time + delta)]
                self.current_time += delta
                return result
        reader = RollingEvents('fake', Reader)
        self.assertEqual(reader.read(10, 30)['t'].tolist(), [15, 25])
        self.assertEqual(reader.read(20, 40)['t'].tolist(), [25, 35])
        self.assertEqual(len(instances), 1)
        self.assertEqual(reader.read(40, 60)['t'].tolist(), [45])
        image = reader.image(20, 30, 'magenta_cyan')  # Reset to [5,35)
        self.assertEqual(len(instances), 2)
        self.assertEqual(image[2, 3].tolist(), [255, 255, 0])  # x=1 mirrored, last event negative
        self.assertEqual(image[2, 4].tolist(), [255, 0, 255])
        self.assertEqual(image[0, 0].tolist(), [128, 128, 128])


if __name__ == '__main__':
    unittest.main()
