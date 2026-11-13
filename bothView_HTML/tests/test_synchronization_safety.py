"""Regression cases for real missing packets, separate clocks and ambiguous anchors."""
import csv
import json
import tempfile
import unittest
from pathlib import Path
from bothviewer.core.synchronization import build_synchronization_records, _load_jsonl_index, ALGORITHM_VERSION


class SynchronizationSafetyTests(unittest.TestCase):
    def test_old_algorithm_cache_is_rebuilt_even_when_source_files_are_unchanged(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder)/'synchronization.jsonl'
            metadata = {'schema_version':2,'record_type':'metadata','source_fingerprint':{},
                        'summary':{'algorithm_version':2,'matched':0}}
            path.write_text(json.dumps(metadata)+'\n')
            self.assertIsNone(_load_jsonl_index(path,{}))
            metadata['summary']['algorithm_version']=ALGORITHM_VERSION
            path.write_text(json.dumps(metadata)+'\n')
            self.assertIsNotNone(_load_jsonl_index(path,{}))

    def run_case(self, frames, triggers, *, settings=None):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root/'frame').mkdir(); (root/'evs').mkdir()
            config = {'LineInverter': True, 'synchronization': {
                'cameraTimestampFrequencyHz': 1_000_000_000, 'triggerChannel': 0}}
            if settings is not None:
                config = settings
            (root/'frame/camera_settings.json').write_text(json.dumps(config))
            def write(path, rows):
                fields = sorted({k for row in rows for k in row}) or ['sequence']
                with path.open('w', newline='') as out:
                    writer = csv.DictWriter(out, fieldnames=fields)
                    writer.writeheader(); writer.writerows(rows)
            write(root/'frame/frame_events.csv',frames)
            write(root/'evs/triggers.csv',triggers)
            write(root/'frame/saved_frames.csv',[{'filename': f['filename'], 'write_ok':1} for f in frames])
            return build_synchronization_records(str(root),'test')

    def frame(self, i, **kwargs):
        return dict(sequence=i, stream_epoch=0, camera_frame_id=100+i,
                    camera_timestamp_ticks=10_000_000_000 + i*100_000_000,
                    host_monotonic_ns=20_000_000_000+i*100_000_000,
                    host_utc_ns=100_000_000_000+i*100_000_000,
                    filename=f'{i}.pgm', frame_status='FrameStatus.Complete', **kwargs)

    def trigger(self, i):
        return dict(trigger_index=i, stream_epoch=0, polarity=0, channel_id=0,
                    evs_timestamp_us=1_000_000+i*100_000,
                    host_decode_monotonic_ns=20_000_000_000+i*100_000_000+2_000_000,
                    host_decode_utc_ns=100_000_000_000+i*100_000_000+2_000_000)

    def test_lost_trigger_does_not_shift_all_following_frames(self):
        summary, rows = self.run_case([self.frame(i) for i in range(4)], [self.trigger(i) for i in (0,2,3)])
        pairs={int(r['frame_sequence']): int(r['trigger_index']) for r in rows if r['match_status']=='matched'}
        self.assertEqual(pairs,{0:0,2:2,3:3})
        self.assertEqual(summary['unverified_frames'],1)
        self.assertFalse(summary['absolute_sync_verified'])

    def test_frame_id_gap_uses_sensor_time_not_sequence_position(self):
        summary,rows=self.run_case([self.frame(0),self.frame(2,missing_before=1)], [self.trigger(i) for i in range(3)])
        self.assertEqual(summary['frame_events_missing_from_id_gaps'],1)
        self.assertEqual([int(r['trigger_index']) for r in rows if r['match_status']=='matched'],[0,2])

    def test_wrong_polarity_and_other_channel_are_not_used(self):
        trigger=self.trigger(0); trigger['polarity']=1
        other=self.trigger(0); other['channel_id']=1
        summary,rows=self.run_case([self.frame(0)],[trigger,other])
        self.assertEqual(summary['matched'],0)
        self.assertEqual(summary['excluded_trigger_edges'],2)

    def test_batched_host_arrivals_do_not_create_arbitrary_anchor(self):
        a,b=self.trigger(0),self.trigger(1)
        b['host_decode_monotonic_ns']=a['host_decode_monotonic_ns']
        summary,_=self.run_case([self.frame(0)],[a,b])
        self.assertEqual(summary['matched'],0)

    def batched(self, indices):
        triggers = [self.trigger(i) for i in indices]
        for start in range(0, len(triggers), 3):
            batch = triggers[start:start+3]
            for t in batch:
                for field in ('host_decode_monotonic_ns','host_decode_utc_ns'):
                    t[field] = batch[-1][field]
        return triggers

    def test_sensor_intervals_resolve_three_edge_batches(self):
        summary, rows = self.run_case([self.frame(i) for i in range(9)], self.batched(range(9)))
        pairs = [(int(r['frame_sequence']),int(r['trigger_index'])) for r in rows if r['match_status']=='matched']
        self.assertEqual(pairs,[(i,i) for i in range(9)])
        self.assertEqual(summary['batched_reference_triggers'],9)
        self.assertFalse(summary['absolute_sync_verified'])

    def test_missing_edge_in_batch_is_not_hidden_by_alignment(self):
        summary, rows = self.run_case([self.frame(i) for i in range(6)], self.batched([0,2,3,4,5]))
        self.assertEqual([int(r['frame_sequence']) for r in rows if r['match_status']=='matched'],[0,2,3,4,5])
        self.assertEqual(summary['frames_without_trigger'],1)

    def test_later_anchor_recovers_prefix_from_sensor_intervals(self):
        triggers = self.batched(range(9))
        for t in triggers[:3]:
            t['host_decode_monotonic_ns'] += 50_000_000
            t['host_decode_utc_ns'] += 50_000_000
        summary,rows = self.run_case([self.frame(i) for i in range(9)],triggers)
        self.assertEqual(summary['matched'],9)
        self.assertEqual(rows[0]['match_confidence'],'sensor_interval_backfilled')
        self.assertEqual(int(rows[0]['trigger_index']),0)

    def test_prefix_backfill_does_not_cross_reconnect(self):
        frame = self.frame(0)
        frame['stream_epoch'] = -1
        triggers = self.batched(range(6))
        # No host anchor is available for the lone earlier camera epoch.
        frame['host_monotonic_ns'] = 1
        frame['host_utc_ns'] = 1
        summary,rows = self.run_case([frame]+[self.frame(i) for i in range(1,6)],triggers)
        self.assertEqual(rows[0]['match_status'],'unverified_alignment')

    def test_unused_edges_inside_and_outside_paired_range_are_distinct(self):
        frames = [self.frame(i) for i in (1,2,4)]
        summary, _ = self.run_case(frames, [self.trigger(i) for i in range(6)])
        self.assertEqual(summary['unmatched_reference_triggers'],3)
        self.assertEqual(summary['boundary_reference_triggers'],2)
        self.assertEqual(summary['internal_unmatched_reference_triggers'],1)

    def test_wall_clock_adjustment_does_not_affect_matching(self):
        frames=[self.frame(i) for i in range(3)]
        frames[1]['host_utc_ns']-=30_000_000_000
        summary,_=self.run_case(frames,[self.trigger(i) for i in range(3)])
        self.assertEqual(summary['matched'],3)

    def test_reconnection_creates_a_new_anchor(self):
        f=self.frame(1); f.update(stream_epoch=1,camera_frame_id=0,camera_timestamp_ticks=0)
        t=self.trigger(1); t.update(stream_epoch=1,evs_timestamp_us=0)
        summary,rows=self.run_case([self.frame(0),f],[self.trigger(0),t])
        self.assertEqual(summary['matched'],2)
        self.assertEqual(rows[1]['match_confidence'],'host_anchor_unverified')

    def test_unknown_clock_units_do_not_claim_matches(self):
        summary,_=self.run_case([self.frame(0)],[self.trigger(0)],settings={'LineInverter':True})
        self.assertEqual(summary['matched'],0)

    def test_slow_clock_drift_is_tracked_without_host_arrival_dependence(self):
        triggers=[self.trigger(i) for i in range(100)]
        for i,t in enumerate(triggers):
            t['evs_timestamp_us']+=i*10  # 100 ppm
            if i: t['host_decode_monotonic_ns']+=500_000_000
        summary,rows=self.run_case([self.frame(i) for i in range(100)],triggers)
        self.assertEqual(summary['matched'],100)
        self.assertLessEqual(max(r['timing_residual_us'] or 0 for r in rows),10)
