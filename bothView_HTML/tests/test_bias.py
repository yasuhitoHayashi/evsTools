import threading
import unittest
from types import SimpleNamespace

from bothviewer.core.bias import BiasController
from bothviewer.api.evs import create_evs_app


class FakeBias:
    def __init__(self):
        self.values = {"bias_diff_on": 3, "bias_diff_off": 5}
        self.calls = []
        self.reject = None
        self.ignore = None

    def get_all_biases(self):
        return dict(self.values)

    def get_bias_info(self, name):
        return SimpleNamespace(get_bias_range=lambda: (-35, 140), is_modifiable=lambda: True)

    def get(self, name):
        return self.values[name]

    def set(self, name, value):
        self.calls.append((name, value))
        if (name, value) == self.reject:
            return False
        if (name, value) != self.ignore:
            self.values[name] = value
        return True


class BiasTests(unittest.TestCase):
    def setUp(self):
        self.hardware = FakeBias()
        self.bias = BiasController()
        self.bias.bind(self.hardware)

    def test_defaults_are_read_from_camera_without_writes(self):
        state = self.bias.read()
        self.assertEqual(state['values'], self.hardware.values)
        self.assertIsNone(state['requested'])
        self.assertEqual(self.hardware.calls, [])

    def test_both_cameras_apply_shared_startup_values_but_keep_runtime_changes_separate(self):
        config = {'eventCam': {'bias': {'diff_on': 20, 'diff_off': 20}}}
        primary = BiasController.from_config(config)
        extra = BiasController.from_config(config)
        for controller in (primary, extra):
            controller.bind(FakeBias())
            self.assertEqual(controller.read()['values'], {'bias_diff_on': 20, 'bias_diff_off': 20})
        extra.update(0, 0)
        extra.bind(FakeBias())
        self.assertEqual(extra.read()['values'], {'bias_diff_on': 0, 'bias_diff_off': 0})
        self.assertEqual(primary.read()['values'], {'bias_diff_on': 20, 'bias_diff_off': 20})
        restarted = BiasController.from_config(config)
        restarted.bind(FakeBias())
        self.assertEqual(restarted.read()['values'], {'bias_diff_on': 20, 'bias_diff_off': 20})

    def test_missing_config_defaults_to_twenty_and_explicit_zero_is_honored(self):
        for config, expected in (({}, 20), ({'eventCam': {'bias': {'diff_on': 0, 'diff_off': 0}}}, 0)):
            controller = BiasController.from_config(config)
            controller.bind(FakeBias())
            self.assertEqual(controller.read()['values'], {'bias_diff_on': expected, 'bias_diff_off': expected})

    def test_accepted_values_are_read_back_and_zero_restored_on_reconnect(self):
        self.bias.update(0, 0)
        self.bias.bind(None)
        with self.assertRaises(RuntimeError):
            self.bias.read()
        replacement = FakeBias()
        self.bias.bind(replacement)
        self.assertEqual(self.bias.read()['values'], {'bias_diff_on': 0, 'bias_diff_off': 0})
        self.assertEqual(len(replacement.calls), 2)

    def test_false_return_rolls_back_partial_update_and_does_not_remember_it(self):
        self.hardware.reject = ('bias_diff_off', 20)
        with self.assertRaisesRegex(RuntimeError, '拒否'):
            self.bias.update(10, 20)
        self.assertEqual(self.hardware.values, {'bias_diff_on': 3, 'bias_diff_off': 5})
        self.assertIsNone(self.bias.requested)

    def test_success_return_with_wrong_readback_is_failure(self):
        self.hardware.ignore = ('bias_diff_off', 20)
        with self.assertRaisesRegex(RuntimeError, '一致しません'):
            self.bias.update(10, 20)
        self.assertEqual(self.hardware.values, {'bias_diff_on': 3, 'bias_diff_off': 5})

    def test_invalid_values_never_write_hardware(self):
        for value in (True, 1.5, '10', -36, 141):
            with self.subTest(value=value), self.assertRaises(ValueError):
                self.bias.update(value, 5)
        self.assertEqual(self.hardware.calls, [])

    def test_two_camera_controllers_keep_independent_values(self):
        other = BiasController()
        other.bind(FakeBias())
        self.bias.update(80, 80)
        other.update(10, 20)
        self.assertEqual(self.bias.read()['values']['bias_diff_on'], 80)
        self.assertEqual(other.read()['values']['bias_diff_on'], 10)

    def test_api_reports_actual_values_and_rejection_and_blocks_recording_changes(self):
        streamer = SimpleNamespace(recording=False, get_bias=self.bias.read, update_bias=self.bias.update)
        client = create_evs_app(lambda: streamer).test_client()
        self.assertEqual(client.get('/get_bias').get_json()['bias']['values']['bias_diff_on'], 3)
        self.hardware.reject = ('bias_diff_off', 20)
        response = client.post('/set_bias', json={'bias_diff_on': 10, 'bias_diff_off': 20})
        self.assertEqual(response.status_code, 503)
        self.assertEqual(response.get_json()['status'], 'error')
        self.assertEqual(client.post('/set_bias', json={'bias_diff_on': 0.5, 'bias_diff_off': 0}).status_code, 400)
        streamer.recording = True
        self.assertEqual(client.post('/set_bias', json={'bias_diff_on': 0, 'bias_diff_off': 0}).status_code, 409)
        self.assertEqual(client.get('/get_bias').status_code, 200)

    def test_recording_snapshot_uses_readback(self):
        # Exercise the actual recording method with SDK acquisition replaced only.
        import tempfile
        import json
        from pathlib import Path
        from unittest.mock import patch
        from bothviewer.cameras.evs import EVSStreamer
        with tempfile.TemporaryDirectory() as folder:
            s = EVSStreamer.__new__(EVSStreamer)
            s.device = object()
            s.events_stream = SimpleNamespace(log_raw_data=lambda path: True)
            s.recording_lock = threading.RLock()
            s.bias = self.bias
            s.recording = False
            s.save_location = folder
            s.role = 'evs_b'
            s.event_file_path = 'test-evk4'
            s.trigger_in = True
            s.event_rate_control = {}
            s.orig_width, s.orig_height = 1280, 720
            s.fixed_accumulation_time_us, s.fixed_fps = 33000, 10
            s.preview = SimpleNamespace(status=lambda: {})
            s.successful_reconnections = 0
            s.stream_epoch = 0
            with patch('bothviewer.cameras.evs.load_config', return_value={}):
                self.assertTrue(s.start_recording('bias-check'))
            try:
                metadata = json.loads((Path(folder)/'bias-check/evs_b/camera_settings.json').read_text())
                self.assertEqual(metadata['bias_diff_on'], 3)
                self.assertEqual(metadata['bias_diff_off'], 5)
                self.assertEqual(metadata['bias_readback']['source'], 'camera_sdk')
            finally:
                s.trigger_file.close()
                s.connection_file.close()
