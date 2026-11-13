"""Exercise the actual SDK return value, not a mocked string."""
from pathlib import Path
import os
import unittest
from unittest import mock

import metavision_hal as hal
from bothviewer.core.evs_clock import apply_clock_mode


class NativeClockBindingTests(unittest.TestCase):
    def test_native_clock_mode_enum_is_registered(self):
        modes = hal.I_CameraSynchronization.SyncMode
        self.assertEqual(str(modes.STANDALONE), 'SyncMode.STANDALONE')
        self.assertEqual(str(modes.MASTER), 'SyncMode.MASTER')
        self.assertEqual(str(modes.SLAVE), 'SyncMode.SLAVE')

    def test_actual_native_get_mode_is_usable_by_capture_initialization(self):
        sample = Path(hal.__file__).resolve().parents[1] / 'lib/metavision/hal/plugins/sample'
        plugins = os.pathsep.join(filter(None, [os.environ.get('MV_HAL_PLUGIN_PATH'), str(sample)]))
        with mock.patch.dict(os.environ, {'MV_HAL_PLUGIN_PATH': plugins}):
            device = hal.DeviceDiscovery.open('SampleIntegratorName:hal_toy_sample_plugin:000000')
            self.assertIsNotNone(device, 'Built-in synthetic camera plugin is required for this regression test')
            facility = device.get_i_camera_synchronization()
            self.assertEqual(facility.get_mode(), hal.I_CameraSynchronization.SyncMode.STANDALONE)
            status = apply_clock_mode(device, 'standalone')
            self.assertTrue(status['applied'])
            self.assertEqual(status['readback'], 'standalone')
            self.assertFalse(status['physical_sync_verified'])


if __name__ == '__main__':
    unittest.main()
