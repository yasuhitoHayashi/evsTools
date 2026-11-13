import unittest
from types import SimpleNamespace
from unittest.mock import patch

import cv2
import numpy as np

from bothviewer.core.preview import LatestFramePreview
from bothviewer.api.evs import create_evs_app
from bothviewer.api.frame import create_frame_app
from bothviewer.cameras.evs import EVSStreamer
from bothviewer.cameras.frame import FrameStreamer


class FocusPreviewTests(unittest.TestCase):
    def make_preview(self, kind='evs', preset='record_priority'):
        return LatestFramePreview('test', kind, lambda *_: b'jpeg', preset=preset)

    def test_only_selected_camera_changes_resolution_and_never_increases_fps(self):
        primary, frame, extra = self.make_preview(), self.make_preview('frame'), self.make_preview()
        extra.set_focus(True, 'extra-window')
        self.assertEqual([p.status()['scale'] for p in (primary, frame, extra)], [.5, .45, 1.0])
        self.assertEqual([p.status()['target_fps'] for p in (primary, frame, extra)], [10, 10, 10])
        self.assertEqual(extra.status()['requested_preset'], 'record_priority')
        extra.set_focus(False, 'extra-window')
        self.assertEqual(extra.status()['scale'], .5)
        self.assertEqual(extra.status()['jpeg_quality'], 70)

    def test_disconnect_expires_lease_and_restores_previous_preset(self):
        p = self.make_preview(preset='standard')
        with patch('bothviewer.core.preview.time.monotonic', return_value=100):
            p.set_focus(True, 'window')
            self.assertEqual(p.status()['target_fps'], 10)
        with patch('bothviewer.core.preview.time.monotonic', return_value=113):
            self.assertFalse(p.status()['focus_active'])
            self.assertEqual(p.status()['scale'], .75)
            self.assertEqual(p.status()['target_fps'], 20)

    def test_stale_close_does_not_clear_new_focus_window(self):
        p = self.make_preview()
        p.set_focus(True, 'old')
        p.set_focus(True, 'new')
        p.set_focus(False, 'old')
        self.assertTrue(p.status()['focus_active'])
        p.set_focus(False, 'new')
        self.assertFalse(p.status()['focus_active'])

    def test_full_resolution_jpegs_use_original_sensor_data(self):
        for kind, shape, encoder, payload in (
            ('evs', (720, 1280), EVSStreamer.encode_preview_frame,
             np.zeros((720, 1280), dtype=np.uint8)),
            ('frame', (1012, 1800), FrameStreamer.encode_preview_frame,
             (np.zeros((1012, 1800), dtype=np.uint8), 'BayerRG8')),
        ):
            with self.subTest(kind=kind):
                p = self.make_preview(kind)
                small = cv2.imdecode(np.frombuffer(encoder(payload, p.current_settings()), np.uint8), 0)
                self.assertLess(small.shape[1], shape[1])
                p.set_focus(True, 'window')
                large = cv2.imdecode(np.frombuffer(encoder(payload, p.current_settings()), np.uint8), 0)
                self.assertEqual(large.shape, shape)

    def test_focus_api_validates_input_and_is_allowed_during_recording(self):
        for factory in (create_evs_app, lambda getter: create_frame_app(
                getter, bandwidth_presets={}, default_trigger_source='Line1',
                default_trigger_activation='RisingEdge')):
            streamer = SimpleNamespace(preview=self.make_preview(), recording=True, recording_finalizing=False)
            client = factory(lambda: streamer).test_client()
            for bad in ({'active': 'yes', 'lease_id': 'test'}, {'active': True},
                        {'active': True, 'lease_id': 'x' * 81}):
                self.assertEqual(client.post('/set_focus_preview', json=bad).status_code, 400)
            response = client.post('/set_focus_preview', json={'active': True, 'lease_id': 'test'})
            self.assertEqual(response.status_code, 200)
            self.assertTrue(response.get_json()['preview']['focus_active'])
            self.assertTrue(streamer.recording)
            response = client.post('/set_focus_preview', json={'active': False, 'lease_id': 'test'})
            self.assertFalse(response.get_json()['preview']['focus_active'])
