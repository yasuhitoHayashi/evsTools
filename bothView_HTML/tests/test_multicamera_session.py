import json
from pathlib import Path
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

from bothviewer.core.session_summary import finalize_session_summary, write_json_atomic
from bothviewer.core.recordings import list_sessions, evs_playback_manifest
from bothviewer.api.data import create_data_app


class MultiCameraSessionTests(unittest.TestCase):
    def make_session(self, root):
        session = Path(root) / 'three-cameras'
        for role in ('frame', 'evs', 'evs_b'):
            (session / role).mkdir(parents=True)
        (session / 'frame/frame_events.csv').write_text('sequence,status\n')
        write_json_atomic(str(session / 'frame/frame_summary.json'), {
            'started_utc_ns': 1_000_000_000, 'saved_frames': 3, 'duration_seconds': 1})
        for role in ('evs', 'evs_b'):
            (session / role / 'events.raw').write_bytes(b'raw')
        self.write_evs(session, 'evs')
        return session

    def write_evs(self, session, role):
        write_json_atomic(str(session / role / 'evs_summary.json'), {
            'role': role, 'camera_selector': role + '-serial',
            'started_utc_ns': 1_000_000_000, 'duration_seconds': 1})

    def test_primary_waits_for_extra_and_extra_cannot_overwrite_manifest(self):
        with tempfile.TemporaryDirectory() as root:
            session = self.make_session(root)
            result = []
            with patch('bothviewer.core.session_summary.build_synchronization_report',
                       return_value={'generated': True, 'matched': 3}):
                worker = threading.Thread(target=lambda: result.append(finalize_session_summary(
                    str(session), session.name, 'evs', wait_seconds=2)))
                worker.start()
                time.sleep(0.05)
                self.assertFalse((session / 'session.json').exists())
                self.write_evs(session, 'evs_b')
                self.assertIsNone(finalize_session_summary(str(session), session.name, 'evs_b', wait_seconds=0))
                worker.join(3)
            self.assertFalse(worker.is_alive())
            data = json.loads((session / 'session.json').read_text())
            self.assertTrue(data['finalized'])
            self.assertEqual(set(data['evs_sources']), {'evs', 'evs_b'})
            self.assertEqual(data['camera_combination'], 'both_evs')
            self.assertEqual(data['synchronization']['matched'], 3)
            self.assertFalse(data['additional_evs_synchronization']['absolute_sync_verified'])
            before = (session / 'session.json').read_bytes()
            finalize_session_summary(str(session), session.name, 'evs_b', wait_seconds=0)
            self.assertEqual((session / 'session.json').read_bytes(), before)
            self.assertEqual(list_sessions(root)[0]['kind'], 'both_evs')
            manifest = evs_playback_manifest(root, session.name, 'evs_b')
            self.assertEqual(manifest['duration_us'], 1_000_000)
            response = create_data_app(root).test_client().get(f'/recordings/{session.name}/evs/evs_b/playback')
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.get_json()['playback']['role'], 'evs_b')

    def test_missing_camera_summary_is_reported_as_incomplete(self):
        with tempfile.TemporaryDirectory() as root:
            session = self.make_session(root)
            with patch('bothviewer.core.session_summary.build_synchronization_report', return_value={'generated': True}):
                data = finalize_session_summary(str(session), session.name, 'evs', wait_seconds=0)
            self.assertFalse(data['finalized'])
            self.assertEqual(data['missing_summaries'], ['evs_b'])
            self.assertFalse(list_sessions(root)[0]['complete'])
            self.assertEqual(list_sessions(root)[0]['kind'], 'both_evs')

    def test_dual_evs_keeps_a_single_manifest_owner(self):
        with tempfile.TemporaryDirectory() as root:
            session = Path(root)
            for role in ('evs_a', 'evs_b'):
                (session / role).mkdir()
                self.write_evs(session, role)
            self.assertIsNone(finalize_session_summary(root, 'dual', 'evs_b', wait_seconds=0))
            data = finalize_session_summary(root, 'dual', 'evs_a', wait_seconds=0)
            self.assertEqual(data['camera_combination'], 'evs_dual')
            self.assertFalse(data['synchronization']['generated'])
            self.assertTrue(data['finalized'])
