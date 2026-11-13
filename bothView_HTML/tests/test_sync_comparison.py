import csv
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from flask import Flask
from bothviewer.api.sync_comparison import register_sync_comparison
from bothviewer.core.sync_comparison import compare_recordings


class SyncComparisonTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.m = self.source('master', [100000+i*100000 for i in range(12)], 'master')
        self.s = self.source('slave', [100025+i*100000 for i in range(12)], 'slave')
        self.options = dict(master_path=str(self.m), slave_path=str(self.s))

    def tearDown(self):
        self.temp.cleanup()

    def csv(self, path, rows):
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open('w', newline='') as f:
            writer = csv.DictWriter(f, fieldnames=list(rows[0]))
            writer.writeheader(); writer.writerows(rows)

    def source(self, name, times, mode, epoch=0, frame_epoch=0):
        root = self.root / name
        (root/'frame').mkdir(parents=True, exist_ok=True)
        (root/'evs').mkdir(exist_ok=True)
        (root/'frame/camera_settings.json').write_text(json.dumps(dict(external_trigger=dict(output_inverter=True))))
        (root/'evs/camera_settings.json').write_text(json.dumps(dict(clock_synchronization=dict(
            applied=True, readback_verified=True, readback=mode))))
        self.csv(root/'evs/triggers.csv', [dict(evs_timestamp_us=t, polarity=0, channel_id=0,
                   stream_epoch=epoch, trigger_index=i, host_decode_utc_ns=999999999+i*600000)
                   for i,t in enumerate(times)])
        self.csv(root/'frame/frame_events.csv', [dict(stream_epoch=frame_epoch, camera_frame_id=i,
                   frame_status='FrameStatus.Complete', missing_before=0, queue_result='enqueued') for i in range(len(times))])
        return root

    def test_shared_clock_keeps_constant_offset_relative_mode_removes_it(self):
        relative = compare_recordings(self.options)
        absolute = compare_recordings(self.options | dict(shared_clock=True))
        self.assertEqual(relative['metrics']['median_delta_us'], 0)
        self.assertEqual(absolute['metrics']['median_delta_us'], 25)
        self.assertFalse(absolute['absolute_sync_verified'])
        self.assertFalse(absolute['anchor_correspondence_verified'])
        self.assertEqual(absolute['metrics']['matched_pairs'], 12)

    def test_missing_internal_pulse_does_not_shift_later_pairs(self):
        times=[100025+i*100000 for i in range(12) if i != 5]
        self.source('slave', times, 'slave')
        report=compare_recordings(self.options | dict(shared_clock=True))
        self.assertEqual(report['metrics']['matched_pairs'],11)
        self.assertEqual(report['master_unmatched']['internal_count'],1)
        self.assertEqual(report['slave_unmatched']['internal_count'],0)
        self.assertEqual(report['pairs'][-1]['delta_us'],25)
        self.assertEqual(report['pairs'][-1]['master_signal'],12)
        self.assertEqual(report['pairs'][-1]['slave_signal'],11)

    def test_start_end_differences_are_boundary_not_internal_loss(self):
        self.source('slave',[100025+i*100000 for i in range(2,10)],'slave')
        report=compare_recordings(self.options | dict(master_anchor=3,slave_anchor=1))
        self.assertEqual(report['master_unmatched']['boundary_count'],4)
        self.assertEqual(report['master_unmatched']['internal_count'],0)
        self.assertEqual(report['metrics']['matched_pairs'],8)

    def test_drift_and_jitter_ignore_pc_arrival_time(self):
        times=[100025+i*100010+(2 if i%2 else -2) for i in range(12)]
        self.source('slave',times,'slave')
        report=compare_recordings(self.options)
        self.assertAlmostEqual(report['metrics']['drift_us_per_s'],100,delta=1)
        self.assertLess(report['metrics']['detrended_p95_us'],3)
        self.assertGreater(report['metrics']['p95_absolute_deviation_us'],40)

    def test_common_clock_requires_recorded_verified_roles(self):
        (self.s/'evs/camera_settings.json').write_text('{}')
        with self.assertRaisesRegex(ValueError,'読戻し'):
            compare_recordings(self.options | dict(shared_clock=True))
        self.assertEqual(compare_recordings(self.options)['mode'],'relative')

    def test_epochs_must_not_be_concatenated_and_frame_epoch_is_independent(self):
        self.source('slave',[100025+i*100000 for i in range(12)],'slave',epoch=3,frame_epoch=7)
        with self.assertRaisesRegex(ValueError,'利用可能epoch: \\[3\\]'):
            compare_recordings(self.options | dict(slave_epoch=0))
        r=compare_recordings(self.options | dict(slave_epoch=3))
        self.assertEqual(r['slave']['frame_audit']['frame_events'],12)
        self.assertEqual(r['slave']['frame_audit']['frame_epochs'],['7'])

    def test_reset_and_duplicate_timestamps_are_rejected(self):
        for times in [[100,200,150,300],[100,200,200,300]]:
            self.source('slave',times,'slave')
            with self.assertRaisesRegex(ValueError,'逆行・重複'):
                compare_recordings(self.options)

    def test_invalid_tolerance_and_anchor_are_rejected(self):
        for extra in [dict(tolerance_us='nan'),dict(tolerance_us=-1),dict(tolerance_us=50000),
                      dict(master_anchor=99),dict(master_anchor=True),dict(shared_clock='true')]:
            with self.subTest(extra=extra),self.assertRaises(ValueError):
                compare_recordings(self.options|extra)

    def test_saved_frame_failures_and_queue_drops_reported_separately(self):
        self.csv(self.s/'frame/frame_events.csv',[
            dict(stream_epoch=0,camera_frame_id=1,frame_status='FrameStatus.Incomplete',missing_before=2,queue_result='queue_full'),
            dict(stream_epoch=1,camera_frame_id=8,frame_status='FrameStatus.Complete',missing_before=0,queue_result='enqueued')])
        self.csv(self.s/'frame/saved_frames.csv',[dict(write_ok='False'),dict(write_ok='True')])
        a=compare_recordings(self.options)['slave']['frame_audit']
        self.assertEqual([a[k] for k in ['frame_id_missing','incomplete_frames','queue_dropped','save_failures']],[2,1,1,1])

    def test_polarity_and_channel_filter_other_edges(self):
        with (self.s/'evs/triggers.csv').open('a') as f:
            f.write('1,1,0,0,90,0\n2,0,1,0,91,0\n')
        self.assertEqual(compare_recordings(self.options)['slave']['reference_edges'],12)

    def test_unknown_polarity_is_not_guessed(self):
        (self.s/'frame/camera_settings.json').write_text('{}')
        with self.assertRaisesRegex(ValueError,'反転設定'):
            compare_recordings(self.options)

    def test_same_record_is_rejected(self):
        with self.assertRaisesRegex(ValueError,'異なる記録'):
            compare_recordings(self.options|dict(slave_path=str(self.m)))

    def test_ambiguous_close_pulses_are_not_counted_as_matches(self):
        self.source('slave',[100025,200025,300025,399025,401025,500025,600025,700025], 'slave')
        r=compare_recordings(self.options)
        self.assertIn(4,r['ambiguous_master_signals'])
        self.assertNotIn(4,[p['master_signal'] for p in r['pairs']])

    def test_csv_limit_is_explicit_instead_of_truncating(self):
        with patch('bothviewer.core.sync_comparison.MAX_ROWS',2):
            with self.assertRaisesRegex(ValueError,'短い試験記録'):
                compare_recordings(self.options)

    def test_changed_recording_is_rejected(self):
        from bothviewer.core import sync_comparison as module
        original=module.fingerprint
        def changing(path):
            data=original(path)
            if path.endswith('triggers.csv'):
                with open(path,'a') as f:f.write('\n')
            return data
        with patch.object(module,'fingerprint',side_effect=changing):
            with self.assertRaisesRegex(ValueError,'記録が変更'):
                compare_recordings(self.options)

    def test_launcher_serves_comparison_without_camera_services(self):
        from launcher import create_launcher_app
        client=create_launcher_app(object()).test_client()
        response=client.get('/syncComparison.html')
        self.assertEqual(response.status_code,200)
        self.assertIn('Master・Slave 同期検証',response.get_data(as_text=True))
        response.close()
        self.assertEqual(client.post('/api/sync-comparison',json=self.options).status_code,200)

    def test_automatic_common_clock_finds_overlap_without_start_anchor(self):
        self.source('slave',[100025+i*100000 for i in range(3,10)],'slave')
        r=compare_recordings(self.options|dict(shared_clock=True,master_anchor=999,slave_anchor=999))
        self.assertEqual(r['alignment_method'],'automatic_common_clock')
        self.assertEqual(r['parameters']['master_anchor'],4)
        self.assertEqual(r['parameters']['slave_anchor'],1)
        self.assertEqual(r['parameters']['matching_offset_us'],0)
        self.assertEqual(r['metrics']['matched_pairs'],7)
        self.assertEqual(r['metrics']['median_delta_us'],25)
        self.assertEqual(r['master_unmatched']['boundary_count'],5)
        self.assertTrue(all(p['matching_offset_us']==0 for p in r['pairs']))
        self.assertFalse(r['absolute_sync_verified'])

    def test_automatic_mode_does_not_fit_a_false_clock_offset(self):
        self.source('slave',[112025+i*100000 for i in range(12)],'slave')
        with self.assertRaisesRegex(ValueError,'時刻をずらしての自動補正は行いません'):
            compare_recordings(self.options|dict(shared_clock=True))
        # Manual matching remains available, visibly marked as such.
        r=compare_recordings(self.options|dict(shared_clock=True,alignment='manual'))
        self.assertEqual(r['metrics']['median_delta_us'],12025)
        self.assertEqual(r['alignment_method'],'manual_anchor')

    def test_automatic_common_clock_keeps_missing_pulse_and_time_jitter(self):
        times=[100025+i*100000+(i%3-1)*2 for i in range(12) if i!=5]
        self.source('slave',times,'slave')
        r=compare_recordings(self.options|dict(shared_clock=True))
        self.assertEqual(r['metrics']['matched_pairs'],11)
        self.assertEqual(r['master_unmatched']['internal_count'],1)
        self.assertEqual(r['metrics']['min_delta_us'],23)
        self.assertEqual(r['metrics']['max_delta_us'],27)
        self.assertEqual(r['pairs'][-1]['delta_us'],27)

    def test_automatic_requires_shared_clock_and_supported_alignment(self):
        for extra in [dict(alignment='auto'),dict(alignment='guess')]:
            with self.assertRaises(ValueError):compare_recordings(self.options|extra)

    def test_automatic_clock_matching_rejects_multiple_candidate_edges(self):
        self.source('slave',[100025,200025,300025,399025,401025,500025,600025,700025],'slave')
        r=compare_recordings(self.options|dict(shared_clock=True))
        self.assertIn(4,r['ambiguous_master_signals'])
        self.assertNotIn(4,[p['master_signal'] for p in r['pairs']])

    def test_api_success_validation_and_cross_origin_rejection(self):
        app=Flask(__name__);register_sync_comparison(app);client=app.test_client()
        r=client.post('/api/sync-comparison',json=self.options)
        self.assertEqual(r.status_code,200)
        self.assertEqual(r.json['report']['metrics']['matched_pairs'],12)
        self.assertEqual(client.post('/api/sync-comparison',json={}).status_code,400)
        self.assertEqual(client.post('/api/sync-comparison',json=self.options,headers={'Origin':'https://example.org'}).status_code,403)
        with patch('bothviewer.api.sync_comparison.choose_directory',return_value=str(self.m)):
            self.assertEqual(client.post('/api/sync-comparison/folder').json['path'],str(self.m))


if __name__=='__main__':unittest.main()
