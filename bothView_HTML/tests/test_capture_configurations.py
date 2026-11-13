import copy
import json
from pathlib import Path
import tempfile
import threading
import unittest
from unittest import mock

from bothviewer.core.capture_configuration import CAPTURE_MODES, capture_configuration, evs_sync_roles
from bothviewer.core.capture_control import CaptureController, BothPairController
from bothviewer.core.bothview_control import BothViewController
from bothviewer.core.evs_clock import apply_clock_mode
from bothviewer.cameras.frame import CameraThread, FrameStreamer
from launcher import ProcessSupervisor, create_launcher_app
from test_bothview_control import Services


class ConfigurationTests(unittest.TestCase):
    def configuration(self, mode, **values):
        return capture_configuration(mode, dict(evs1='E1', evs2='E2', frame1='F1', frame2='F2', **values))

    def test_five_configurations_save_without_hardware_or_assigned_ids(self):
        s=ProcessSupervisor.__new__(ProcessSupervisor);s.controller=None
        client=create_launcher_app(s).test_client()
        for mode in CAPTURE_MODES:
            with self.subTest(mode=mode), mock.patch('launcher.load_config', return_value={}), mock.patch('launcher.save_config') as save:
                r=client.post('/api/capture/configuration', json=dict(mode=mode, configuration={}))
                self.assertEqual(r.status_code,200)
                self.assertIn(mode,save.call_args.args[0]['captureConfigurations'])

    def test_assignments_remain_separate_and_master_can_be_b(self):
        c=self.configuration('capture_both_dual',masterUnit='b',evsClockSync=True)
        self.assertEqual(evs_sync_roles('capture_both_dual',c),['slave','master'])
        s=ProcessSupervisor.__new__(ProcessSupervisor);s.save_location='/tmp/root'
        commands=s._command_map('capture_both_dual',[],configuration=c)
        self.assertEqual(len(commands),4)
        for suffix,index,role in [('',0,'slave'),('-B',1,'master')]:
            evs=commands['EVS'+suffix]; frame=commands['Frame'+suffix]
            self.assertEqual(evs[evs.index('--camera-selector')+1],f'E{index+1}')
            self.assertEqual(frame[frame.index('--camera-selector')+1],f'F{index+1}')
            self.assertEqual(evs[evs.index('--clock-mode')+1],role)
            self.assertEqual(json.loads(frame[frame.index('--bothview-settings')+1])['role'],role)
            self.assertIn('/tmp/root/bothview_'+('a' if index==0 else 'b'),frame)

    def test_invalid_or_missing_camera_assignments_fail_before_existing_services_stop(self):
        s=ProcessSupervisor.__new__(ProcessSupervisor);s.save_location='/tmp/root';s.lock=threading.RLock();s.stop_services=mock.Mock()
        for fields in [dict(evs1='E1',evs2='E1',frame1='F1',frame2='F2'),dict(evs1='E1',evs2='E2',frame1='F1',frame2='F1'),dict(evs1='E1',evs2='E2')]:
            with self.subTest(fields=fields), mock.patch('launcher.check_dependencies',return_value=[]), self.assertRaises(ValueError):
                s.launch('capture_both_dual',[],configuration=fields)
            s.stop_services.assert_not_called()

    def test_clock_sync_is_opt_in_and_slave_keeps_pc_record_controls(self):
        c=self.configuration('capture_evs_single',role='slave')
        self.assertEqual(c['role'],'slave')
        self.assertEqual(evs_sync_roles('capture_evs_single',c),['standalone'])
        c['evsClockSync']=True
        self.assertEqual(evs_sync_roles('capture_evs_single',c),['slave'])

    def test_bothview_evs_master_is_bothview(self):
        c=self.configuration('capture_both_evs',role='slave',masterUnit='b',evsClockSync=True)
        self.assertEqual((c['role'],c['masterUnit']),('master','a'))
        self.assertEqual(evs_sync_roles('capture_both_evs',c),['master','slave'])

    def test_bad_types_and_unknown_fields_are_rejected(self):
        for values in [[],dict(evs1=[]),dict(evsClockSync='false'),dict(masterUnit='c'),dict(other=True),dict(bothview={'frameLine':'Line0'})]:
            with self.subTest(values=values), self.assertRaises(ValueError):capture_configuration('capture_evs_single',values)

    def test_dual_review_uses_both_saved_roots(self):
        s=ProcessSupervisor.__new__(ProcessSupervisor);s.save_location='/tmp/root'
        commands=s._command_map('review_both_dual',[])
        self.assertIn('/tmp/root/bothview_a',commands['Data-A'])
        self.assertIn('/tmp/root/bothview_b',commands['Data-B'])
        self.assertIn('5004',commands['Data-B'])

    def test_capture_api_uses_server_owned_transaction(self):
        s=ProcessSupervisor.__new__(ProcessSupervisor);s.controller=mock.Mock();s.controller.snapshot.return_value={};s.controller.start_recording.return_value={}
        client=create_launcher_app(s).test_client()
        self.assertEqual(client.post('/api/capture/action',json={'action':'start'}).status_code,200)
        s.controller.start_recording.assert_called_once_with()

    def test_partially_spawned_processes_are_cleaned_up(self):
        s=ProcessSupervisor.__new__(ProcessSupervisor);s.lock=threading.RLock();s.save_location='/tmp/root';s.controller=None;s.processes={};s.commands={}
        process=mock.Mock();process.poll.return_value=None
        with mock.patch('launcher.check_dependencies',return_value=[]), mock.patch('launcher.load_config',return_value={}), mock.patch('launcher.save_config'), mock.patch('launcher.subprocess.Popen',side_effect=[process,OSError('spawn failed')]):
            with self.assertRaises(OSError):s.launch('capture_evs_dual',[],configuration=self.configuration('capture_evs_dual'))
        process.terminate.assert_called_once();self.assertEqual(s.processes,{})


class ClockTests(unittest.TestCase):
    def test_applied_mode_is_read_back(self):
        device=mock.Mock();facility=device.get_i_camera_synchronization.return_value
        facility.set_mode_slave.return_value=True;facility.get_mode.return_value='SyncMode.SLAVE'
        status=apply_clock_mode(device,'slave')
        facility.set_mode_slave.assert_called_once();self.assertTrue(status['applied']);self.assertFalse(status['physical_sync_verified'])

    def test_unsupported_does_not_silently_accept_slave(self):
        device=mock.Mock();device.get_i_camera_synchronization.return_value=None
        with self.assertRaisesRegex(RuntimeError,'対応していません'):apply_clock_mode(device,'slave')
        self.assertTrue(apply_clock_mode(device,'standalone')['applied'])

    def test_failed_apply_and_readback_mismatch_are_rejected(self):
        device=mock.Mock();f=device.get_i_camera_synchronization.return_value
        f.set_mode_master.return_value=False
        with self.assertRaises(RuntimeError):apply_clock_mode(device,'master')
        f.set_mode_master.return_value=True;f.get_mode.return_value='SyncMode.STANDALONE'
        with self.assertRaisesRegex(RuntimeError,'読戻し'):apply_clock_mode(device,'master')

    def test_clock_is_applied_before_iterator_creation(self):
        from bothviewer.cameras.evs import EVSStreamer
        s=EVSStreamer.__new__(EVSStreamer);s.event_file_path='E1';s.clock_mode='slave'
        device=mock.Mock();events=[]
        def clock(*args):events.append('clock');return {}
        def iterator(**kwargs):events.append('iterator');raise RuntimeError('test complete')
        with mock.patch('bothviewer.cameras.evs.initiate_device',return_value=device),mock.patch('bothviewer.cameras.evs.apply_clock_mode',side_effect=clock),mock.patch('bothviewer.cameras.evs.EventsIterator.from_device',side_effect=iterator):
            with self.assertRaisesRegex(RuntimeError,'test complete'):s.connect_live_device()
        self.assertEqual(events,['clock','iterator'])


class CameraAssignmentTests(unittest.TestCase):
    def test_frame_id_or_serial_selects_exact_camera_and_missing_id_does_not_fallback(self):
        a=mock.Mock();a.get_id.return_value='F1';a.get_serial.return_value='S1'
        b=mock.Mock();b.get_id.return_value='F2';b.get_serial.return_value='S2'
        self.assertIs(CameraThread.select_camera([a,b],'F2'),b)
        self.assertIs(CameraThread.select_camera([a,b],'S1'),a)
        with self.assertRaises(RuntimeError):CameraThread.select_camera([a,b],'unknown')
        with self.assertRaises(RuntimeError):CameraThread.select_camera([a,b],'')

    def test_camera_selection_survives_reconnect(self):
        s=FrameStreamer.__new__(FrameStreamer);s.camera_selector='F2';s.bothview_settings={'role':'slave'}
        thread=s.create_camera_thread(1)
        self.assertEqual(thread.camera_selector,'F2');self.assertEqual(thread.bothview_settings['role'],'slave')


class EVSCaptureTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.s=Services(self.tmp.name,extra=True)
        self.c=CaptureController('capture_evs_dual',dict(evs1='E1',evs2='E2'),self.tmp.name,self.s)

    def test_slave_role_still_accepts_pc_record_start(self):
        c=CaptureController('capture_evs_single',{'role':'slave'},self.tmp.name,self.s)
        c.start_recording();self.assertEqual(c.state,'recording');c.stop_recording()

    def test_both_evss_share_session_and_extra_stops_before_primary(self):
        self.c.start_recording();self.assertEqual(self.s.recording,{'evs','extra'})
        ids={event[2]['session_id'] for event in self.s.events if event[1]=='/start_recording'}
        self.assertEqual(len(ids),1)
        self.c.stop_recording();self.assertFalse(self.s.recording)
        self.assertEqual([e[0] for e in self.s.events if e[1]=='/stop_recording'],['extra','evs'])

    def test_start_failure_rolls_back_all_attempted_cameras(self):
        self.s.fail_start='extra'
        with self.assertRaises(RuntimeError):self.c.start_recording()
        self.assertFalse(self.s.recording);self.assertIsNone(self.c.session_id)

    def test_stop_failure_retains_session_until_retry(self):
        self.c.start_recording();self.s.fail_stop='extra'
        with self.assertRaises(RuntimeError):self.c.stop_recording()
        self.assertEqual(self.c.state,'stop_failed');self.assertIsNotNone(self.c.session_id)
        self.s.fail_stop=None;self.c.stop_recording();self.assertIsNone(self.c.session_id)

    def test_save_changes_are_blocked_during_recording(self):
        self.c.start_recording()
        with self.assertRaisesRegex(ValueError,'保存先'):self.c.update_save_settings(self.tmp.name+'/new','')
        self.c.stop_recording()

    def test_recorder_restart_stops_remaining_recorder(self):
        self.c.start_recording();self.s.recording.remove('evs');self.c.tick()
        self.assertFalse(self.s.recording);self.assertEqual(self.c.state,'error')


class BothPairTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.config=capture_configuration('capture_both_dual',dict(evs1='E1',evs2='E2',frame1='F1',frame2='F2',masterUnit='b'))
        self.services={i:Services(str(Path(self.tmp.name)/('bothview_a' if i==0 else 'bothview_b')),role='master' if i==1 else 'slave') for i in (0,1)}
        self.units={i:BothViewController({'role':s.role},s,wait=lambda _:False) for i,s in self.services.items()}
        self.c=BothPairController(self.config,self.tmp.name,self.units)
        self.c.configuration['bothview']['startDelayMs']=200
        self.events=[]
        for i,s in self.services.items():
            original=s.call
            def call(name,path,data=None,_i=i,_original=original,**kwargs):
                self.events.append((_i,name,path,data));return _original(name,path,data,**kwargs)
            s.call=call

    def test_slave_writers_ready_before_master_gate_and_same_session_for_both_units(self):
        self.c.start_recording()
        starts=[e for e in self.events if e[2]=='/start_recording']
        self.assertEqual([e[:2] for e in starts],[(0,'evs'),(0,'frame'),(1,'evs'),(1,'frame')])
        self.assertEqual(len({e[3]['session_id'] for e in starts}),1)
        gate=next(i for i,e in enumerate(self.events) if e[2]=='/bothview_io' and e[3]==dict(action='record_signal',active=True))
        self.assertTrue(all(self.events.index(e)<gate for e in starts))
        self.c.stop_recording();self.assertTrue(all(not s.recording for s in self.services.values()))
        self.assertIsNone(self.c.session_id)

    def test_failure_does_not_resume_pulses_until_both_units_have_stopped(self):
        self.services[1].fail_start='frame'
        with self.assertRaises(RuntimeError):self.c.start_recording()
        resumes=[i for i,e in enumerate(self.events) if e[2]=='/bothview_io' and e[3].get('action')=='resume']
        last_stop=max(i for i,e in enumerate(self.events) if e[2]=='/stop_recording')
        self.assertTrue(all(i>last_stop for i in resumes))
        self.assertFalse(any(s.recording for s in self.services.values()))

    def test_slave_stop_failure_preserves_group_and_can_be_retried(self):
        self.c.start_recording();self.services[0].fail_stop='evs'
        with self.assertRaises(RuntimeError):self.c.stop_recording()
        self.assertEqual(self.c.state,'stop_failed');self.assertIsNotNone(self.c.session_id)
        self.services[0].fail_stop=None;self.c.stop_recording();self.assertIsNone(self.c.session_id)

    def test_disconnect_stops_both_units(self):
        self.c.start_recording();self.services[0].ready=False;self.c.tick()
        self.assertEqual(self.c.state,'error');self.assertFalse(any(s.recording for s in self.services.values()))

    def test_preflight_failure_does_not_start_either_unit(self):
        self.services[0].ready=False
        with self.assertRaises(ValueError):self.c.start_recording()
        self.assertFalse(any(e[2]=='/start_recording' for e in self.events))

class SaveRollbackTests(unittest.TestCase):
    def test_partial_pair_save_failure_restores_all_attempted_paths_and_parent_config(self):
        with tempfile.TemporaryDirectory() as root:
            config=capture_configuration('capture_both_dual',dict(evs1='E1',evs2='E2',frame1='F1',frame2='F2'))
            services={i:Services(str(Path(root)/('bothview_a' if i==0 else 'bothview_b')),role='master' if i==0 else 'slave') for i in (0,1)}
            units={i:BothViewController({'role':s.role},s) for i,s in services.items()}
            c=BothPairController(config,root,units)
            original=services[1].call;failed=[False]
            def call(name,path,data=None,**kwargs):
                if path=='/set_save' and name=='frame' and not failed[0]:
                    failed[0]=True;raise RuntimeError('save failed')
                return original(name,path,data,**kwargs)
            services[1].call=call
            previous={'recording':{'save_location':root},'unrelated':123}
            with mock.patch('bothviewer.core.config.load_config',return_value=copy.deepcopy(previous)), mock.patch('bothviewer.core.config.save_config') as save:
                with self.assertRaisesRegex(RuntimeError,'save failed'):c.update_save_settings(root+'/new','')
                self.assertEqual(save.call_args.args[0],previous)
            self.assertEqual(c.root,root)
            restore=[e for e in services[1].events if e[1]=='/set_save' and e[0]=='frame']
            self.assertEqual(restore[-1][2]['save_location'],root+'/bothview_b')
