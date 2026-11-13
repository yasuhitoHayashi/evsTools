import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from bothviewer.api.frame import create_frame_app
from bothviewer.api.data import create_data_app


class ExtraEvsPlaybackTests(unittest.TestCase):
    def test_capture_and_review_can_read_additional_camera(self):
        with tempfile.TemporaryDirectory() as root:
            folder = Path(root)/'session/evs_b'
            folder.mkdir(parents=True)
            (folder/'events.raw').write_bytes(b'raw fixture')
            (folder/'evs_summary.json').write_text(json.dumps({
                'duration_seconds': 2, 'started_utc_ns': 1_000_000_000,
                'raw_files': ['events.raw']}))
            streamer = SimpleNamespace(save_location=root)
            capture = create_frame_app(lambda: streamer, bandwidth_presets={},
                default_trigger_source='Line1', default_trigger_activation='RisingEdge')
            review = create_data_app(root)
            for app, module in ((capture, 'frame'), (review, 'data')):
                client = app.test_client()
                with self.subTest(mode=module):
                    manifest = client.get('/recordings/session/evs/evs_b/playback')
                    self.assertEqual(manifest.status_code, 200)
                    self.assertEqual(manifest.get_json()['playback']['duration_us'], 2_000_000)
                    with patch(f'bothviewer.api.{module}.render_event_window_jpeg', return_value=b'jpeg') as render:
                        response = client.get('/recordings/session/evs/evs_b/0/500000.jpg')
                        self.assertEqual(response.status_code, 200)
                        self.assertEqual(response.mimetype, 'image/jpeg')
                        self.assertEqual(render.call_args.args[6], 'evs_b')
                    self.assertEqual(client.get('/recordings/session/evs/invalid/playback').status_code, 400)
                    self.assertEqual(client.get('/recordings/missing/evs/evs_b/playback').status_code, 404)
