from pathlib import Path
import importlib.util
import json
import signal
import subprocess
import sys
import tempfile
import types
import unittest
from unittest import mock

from launcher import child_process_options, request_process_stop
from bothviewer.core.evs_clock import apply_clock_mode
from bothviewer.core.video_export import ffmpeg_path

runtime_path=Path(__file__).resolve().parents[2]/'windows/evstools_windows_runtime.py'
spec=importlib.util.spec_from_file_location('windows_runtime_test',runtime_path)
runtime=importlib.util.module_from_spec(spec);spec.loader.exec_module(runtime)


class WindowsRuntimeTests(unittest.TestCase):
    def test_sdk_paths_are_explicit_and_only_existing_directories_are_used(self):
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder).resolve();sdk=root/'SDK with spaces';vimba=root/'Vimba X'
            for p in [sdk/'lib/python3/site-packages',sdk/'bin',sdk/'third_party/bin',sdk/'lib/metavision/hal/plugins',vimba/'api/bin',vimba/'cti']:
                p.mkdir(parents=True)
            (vimba/'api/bin/VmbC.dll').write_bytes(b'dll');(vimba/'cti/usb.cti').write_bytes(b'cti')
            layout=runtime.discover_layout({'sdkRoot':str(sdk),'vimbaRoot':str(vimba)},root)
            self.assertEqual(layout['python'],[sdk/'lib/python3/site-packages'])
            self.assertIn(vimba/'api/bin',layout['dll']);self.assertIn(vimba/'cti',layout['cti'])
            self.assertTrue(all(p.is_dir() for values in layout.values() for p in values))

    def test_no_sdk_still_has_a_valid_empty_layout(self):
        with tempfile.TemporaryDirectory() as root:
            self.assertFalse(runtime.discover_layout({},Path(root))['python'])

    def test_bom_settings_and_bad_path_types(self):
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder);(root/'.windows-local').mkdir()
            path=root/'.windows-local/settings.json'
            path.write_text(json.dumps({'sdkRoot':'','pythonPaths':[]}),encoding='utf-8-sig')
            self.assertEqual(runtime.load_settings(root)['sdkRoot'],'')
            path.write_text(json.dumps({'pythonPaths':'not a list'}))
            with self.assertRaises(ValueError):runtime.load_settings(root)

    def test_windows_stop_sends_break_instead_of_terminate_process(self):
        process=mock.Mock();process.poll.return_value=None
        with mock.patch('launcher.sys.platform','win32'),mock.patch.object(signal,'CTRL_BREAK_EVENT',1,create=True):
            request_process_stop(process)
        process.send_signal.assert_called_once_with(1);process.terminate.assert_not_called()

    def test_windows_services_use_distinct_process_groups(self):
        with mock.patch('launcher.sys.platform','win32'),mock.patch.object(subprocess,'CREATE_NEW_PROCESS_GROUP',512,create=True):
            self.assertEqual(child_process_options(),{'creationflags':512})

    def test_unix_stop_behavior_is_preserved(self):
        process=mock.Mock();process.poll.return_value=None
        with mock.patch('launcher.sys.platform','darwin'):request_process_stop(process)
        process.terminate.assert_called_once()

    def test_windows_encoder_comes_from_private_package_not_path(self):
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder);(root/'binaries').mkdir();expected=root/'binaries/ffmpeg-win-x86_64-test.exe';expected.write_bytes(b'exe')
            module=types.SimpleNamespace(__file__=str(root/'__init__.py'))
            with mock.patch.dict(sys.modules,{'imageio_ffmpeg':module}),mock.patch('bothviewer.core.video_export.sys.platform','win32'):
                self.assertEqual(ffmpeg_path(),str(expected))

    def test_missing_enum_readback_is_explicit_and_not_faked(self):
        device=mock.Mock();facility=device.get_i_camera_synchronization.return_value
        facility.set_mode_slave.return_value=True
        facility.get_mode.side_effect=TypeError('Unable to convert function return value to a Python type! I_CameraSynchronization::SyncMode')
        result=apply_clock_mode(device,'slave')
        self.assertTrue(result['applied']);self.assertIsNone(result['readback']);self.assertFalse(result['readback_verified']);self.assertIn('読戻し',result['warning'])

    def test_unrelated_sdk_failure_is_not_hidden(self):
        device=mock.Mock();device.get_i_camera_synchronization.return_value.get_mode.side_effect=TypeError('device disconnected')
        with self.assertRaisesRegex(TypeError,'disconnected'):apply_clock_mode(device,'master')

    def test_standard_powershell_is_available_for_the_windows_raw_picker(self):
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder).resolve();(root/'.windows-local').mkdir()
            (root/'.windows-local/settings.json').write_text('{}')
            shell=root/'Windows/System32/WindowsPowerShell/v1.0';shell.mkdir(parents=True)
            with mock.patch.dict(runtime.os.environ,{'SystemRoot':str(root/'Windows'),'PATH':'unrelated/global/tools'}), \
                 mock.patch.object(runtime.sys,'platform','win32'), \
                 mock.patch.object(runtime.platform,'machine',return_value='AMD64'), \
                 mock.patch.object(runtime.os,'add_dll_directory',create=True), \
                 mock.patch.object(runtime,'DLL_HANDLES',[]),mock.patch.object(runtime,'CONFIGURED',False):
                runtime.configure(root)
                self.assertIn(str(shell),runtime.os.environ['PATH'].split(runtime.os.pathsep))
                self.assertNotIn('unrelated/global/tools',runtime.os.environ['PATH'])
