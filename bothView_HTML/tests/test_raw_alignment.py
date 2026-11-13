import unittest
from bothviewer.core.recordings import align_raw_trigger_sample, _loss_counts


class RawAlignmentTests(unittest.TestCase):
    def logged(self, times):
        return [dict(evs_timestamp_us=t,polarity=i%2,channel_id=0) for i,t in enumerate(times)]

    def test_csv_edges_before_raw_do_not_shift_playback(self):
        logged = self.logged([0,900,19000,19900,38001,38901,57003,57903,76004,76904])
        raw = [(int(t['evs_timestamp_us'])-36000,t['polarity'],0) for t in logged[4:]]
        result = align_raw_trigger_sample(raw, logged)
        self.assertEqual(result['offset_us'],36000)
        self.assertEqual(result['csv_prefix_edges'],4)

    def test_periodic_sequence_with_two_cycle_offsets_remains_unresolved(self):
        logged = self.logged(range(0,12000,1000))
        raw = [(i*1000,i%2,0) for i in range(6)]
        result = align_raw_trigger_sample(raw, logged)
        self.assertIsNone(result['offset_us'])
        self.assertEqual(result['reason'],'ambiguous_trigger_sequence')

    def test_evt3_decoder_quantum_rejects_false_periodic_offsets(self):
        logged = self.logged([4096+i*1000 for i in range(12)])
        raw = [(i*1000,i%2,0) for i in range(6)]
        result = align_raw_trigger_sample(raw,logged,4096)
        self.assertEqual(result['offset_us'],4096)

    def test_wrong_channel_or_short_sequence_cannot_prove_raw_alignment(self):
        logged = self.logged(range(4))
        self.assertIsNone(align_raw_trigger_sample([(i,i%2,1) for i in range(4)],logged)['offset_us'])
        self.assertIsNone(align_raw_trigger_sample([(0,0,0)],logged)['offset_us'])

    def test_synchronization_uncertainty_is_not_counted_as_storage_loss(self):
        counts = _loss_counts({'queue_drop_count':2},{'frames_without_trigger':689,
                              'unmatched_reference_triggers':702,'boundary_reference_triggers':13,
                              'internal_unmatched_reference_triggers':689})
        self.assertEqual(counts['total'],2)
        self.assertEqual(counts['frames_without_trigger'],689)
        self.assertEqual(counts['boundary_triggers'],13)
