import unittest
from unittest import mock

from launcher import check_dependencies
from bothviewer.core.video_export import ffmpeg_path


class EnvironmentFailureTests(unittest.TestCase):
    def test_existing_module_with_a_broken_native_dependency_is_reported(self):
        def import_module(name):
            if name == 'metavision_sdk_core':
                raise ImportError('Library not loaded: libavformat.62.dylib')
            return object()
        with mock.patch('launcher.importlib.util.find_spec', return_value=object()), \
                mock.patch('launcher.importlib.import_module', side_effect=import_module):
            errors = check_dependencies('capture_evs_single')
        self.assertEqual(len(errors), 1)
        self.assertIn('libavformat.62.dylib', errors[0])

    def test_missing_private_encoder_does_not_use_a_global_encoder(self):
        with mock.patch('bothviewer.core.video_export.Path.is_file', return_value=False), \
                mock.patch.dict('os.environ', {'PATH': '/opt/homebrew/bin:/usr/bin'}):
            with self.assertRaisesRegex(ValueError, 'setup-evstools.sh'):
                ffmpeg_path()


if __name__ == '__main__':
    unittest.main()
