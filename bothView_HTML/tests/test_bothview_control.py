import copy
import json
from pathlib import Path
import tempfile
import threading
import unittest
from unittest import mock

from bothviewer.core.bothview_control import BothViewController, control_settings
from bothviewer.cameras.frame import CameraThread
from launcher import ProcessSupervisor, create_launcher_app


class Services:
    def __init__(self, root, role='slave', extra=False):
        self.ports = dict(evs=5001, frame=5002)
        if extra: self.ports['extra'] = 5003
        self.events = []
        self.gate = False
        self.ready = True
        self.fail_start = None
        self.fail_stop = None
        self.role = role
        self.recording = set()
        self.root = root

    def call(self, name, path, data=None, **kwargs):
        self.events.append((name, path, data))
        if path in {'/status', '/bothview_signal'}:
            return dict(streaming=self.ready, trigger_in=True, frame_ready=self.role=='master',
                        trigger_monitor={'active':self.role=='master'},
                        last_frame_status='FrameStatus.Complete', camera_settings={'PixelFormat':'BayerRG8'},
                        save_location=self.root, save_filename='', recording=name in self.recording,
                        bothview_control=dict(role=self.role, applied=True, record_active=self.gate, signal_age_ms=0))
        if path == '/start_recording':
            if name == self.fail_start: raise RuntimeError(name+' start failed')
            self.recording.add(name)
            (Path(self.root)/data['session_id']/name).mkdir(parents=True)
        if path == '/stop_recording':
            if name == self.fail_stop: raise RuntimeError(name+' stop failed')
            self.recording.discard(name)
        return {}


class CoordinatorTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)

    def controller(self, role='slave', extra=False):
        service=Services(self.tmp.name,role,extra)
        controller=BothViewController({'role':role},service,wait=lambda seconds:False)
        return controller,service

    def test_slave_waits_for_inactive_then_starts_and_stops_all_cameras(self):
        c,s=self.controller(extra=True)
        s.gate=True; c.tick()
        self.assertEqual(c.state,'waiting_inactive')
        self.assertFalse(s.recording)
        s.gate=False; c.tick(); self.assertEqual(c.state,'armed')
        s.gate=True; c.tick(); self.assertEqual(c.state,'recording')
        starts=[event for event in s.events if event[1]=='/start_recording']
        self.assertEqual([e[0] for e in starts],['evs','extra','frame'])
        self.assertEqual(len({e[2]['session_id'] for e in starts}),1)
        session=c.session_id
        c.tick(); self.assertEqual(len([e for e in s.events if e[1]=='/start_recording']),3)
        s.gate=False; c.tick(); self.assertEqual(c.state,'armed')
        self.assertFalse(s.recording)
        self.assertEqual([e[0] for e in s.events if e[1]=='/stop_recording'],['frame','extra','evs'])
        meta=json.loads((Path(self.tmp.name)/session/'bothview_control.json').read_text())
        self.assertEqual(meta['stop_source'],'master_record_line')

    def test_pc_stop_disarms_slave_until_rearmed_and_a_new_gate_cycle(self):
        c,s=self.controller();c.tick();s.gate=True;c.tick();c.stop_recording()
        c.tick();self.assertEqual(c.state,'disarmed');self.assertFalse(s.recording)
        c.arm();c.tick();self.assertEqual(c.state,'waiting_inactive')
        s.gate=False;c.tick();s.gate=True;c.tick();self.assertTrue(s.recording)

    def test_slave_does_not_require_a_frame_or_an_exposure_trigger_before_start(self):
        c,s=self.controller();c.tick();s.gate=True;c.tick()
        self.assertEqual(c.state,'recording')

    def test_gate_polling_does_not_query_all_camera_features_on_every_tick(self):
        c,s=self.controller()
        for i in range(10): c.tick()
        self.assertEqual(len([e for e in s.events if e[:2]==('frame','/status')]),1)
        self.assertEqual(len([e for e in s.events if e[:2]==('frame','/bothview_signal')]),10)

    def test_disconnection_requires_an_inactive_gate_after_reconnection(self):
        c,s=self.controller();c.tick();s.gate=True;c.tick()
        s.ready=False;c.tick();self.assertFalse(s.recording)
        s.ready=True;c.tick();self.assertEqual(c.state,'waiting_inactive')
        self.assertFalse(s.recording)

    def test_master_pauses_then_prepares_recorders_before_asserting_gate(self):
        c,s=self.controller('master');c.start_recording()
        commands=[(name,path,(data or {}).get('action')) for name,path,data in s.events if path!='/status']
        self.assertEqual(commands,[('frame','/bothview_io','pause'),('evs','/start_recording',None),
                                   ('frame','/start_recording',None),('frame','/bothview_io','record_signal'),
                                   ('frame','/bothview_io','resume')])
        c.stop_recording();self.assertEqual(c.state,'idle');self.assertFalse(s.recording)

    def test_master_disconnection_stops_recorders_instead_of_silently_restarting_pulses(self):
        c,s=self.controller('master');c.start_recording();s.ready=False;c.tick()
        self.assertFalse(s.recording);self.assertEqual(c.state,'error')
        self.assertIn('接続',c.error)

    def test_failed_start_rolls_back_and_requires_a_new_slave_gate(self):
        c,s=self.controller(extra=True);s.fail_start='extra';c.tick();s.gate=True;c.tick()
        self.assertFalse(s.recording);self.assertIsNone(c.session_id)
        count=len([e for e in s.events if e[1]=='/start_recording'])
        c.tick();self.assertEqual(len([e for e in s.events if e[1]=='/start_recording']),count)

    def test_stop_failure_remains_recorded_and_retryable(self):
        c,s=self.controller();c.tick();s.gate=True;c.tick();s.fail_stop='evs';s.gate=False
        with self.assertRaisesRegex(RuntimeError,'stop failed'): c.tick()
        self.assertEqual(c.state,'stop_failed');self.assertIsNotNone(c.session_id)
        s.fail_stop=None;c.stop_recording();self.assertFalse(s.recording)

    def test_slave_rejects_pc_start(self):
        c,s=self.controller()
        with self.assertRaisesRegex(ValueError,'Masterの信号'): c.start_recording()

    def test_save_settings_are_serialized_against_automatic_recording(self):
        c,s=self.controller();c.tick();s.gate=True;c.tick()
        with self.assertRaisesRegex(ValueError,'保存先'): c.update_save_settings(self.tmp.name,'other')


class OfflineConfigurationTests(unittest.TestCase):
    def test_application_shutdown_closes_services_even_if_controller_stop_fails(self):
        supervisor=ProcessSupervisor.__new__(ProcessSupervisor)
        supervisor.controller=mock.Mock()
        supervisor.controller.shutdown.side_effect=RuntimeError('stop timeout')
        process=mock.Mock();process.poll.return_value=None
        supervisor.processes={'Frame':process};supervisor.commands={}
        supervisor.lock=threading.RLock();supervisor.monitor=mock.Mock()
        supervisor.shutdown()
        process.terminate.assert_called_once();process.wait.assert_called_once()
        self.assertEqual(supervisor.processes,{})

    def test_settings_can_be_saved_without_camera_services(self):
        supervisor=ProcessSupervisor.__new__(ProcessSupervisor)
        supervisor.controller=None
        app=create_launcher_app(supervisor).test_client()
        original={'recording':{'save_location':'auto'}}
        with mock.patch('launcher.load_config',return_value=copy.deepcopy(original)), mock.patch('launcher.save_config') as save:
            settings=control_settings({'role':'slave'})
            response=app.post('/api/bothview/settings',json=settings)
            self.assertEqual(response.status_code,200)
            self.assertEqual(save.call_args.args[0]['bothViewControl'],settings)
            self.assertEqual(save.call_args.args[0]['recording'],original['recording'])

    def test_invalid_lines_polarity_and_delay_are_rejected(self):
        for settings in [{'frameLine':'Line0'},{'recordLine':'Line1'},
                         {'recordActiveHigh':'false'},{'startDelayMs':True},
                         {'startDelayMs':0},{'role':'other'}]:
            with self.subTest(settings=settings), self.assertRaises(ValueError): control_settings(settings)


class Feature:
    def __init__(self,value=None):self.value=value
    def set(self,value):self.value=value
    def get(self):return self.value


class LineFeature:
    def __init__(self,camera,name): self.camera,self.name=camera,name
    def set(self,value):
        self.camera.lines.setdefault(self.camera.LineSelector.get(),{})[self.name]=value
    def get(self):
        return self.camera.lines.setdefault(self.camera.LineSelector.get(),{}).get(self.name)


class CameraIOTests(unittest.TestCase):
    def camera(self,role):
        c=CameraThread(bothview_settings={'role':role})
        c.cam=mock.Mock()
        c.cam.LineSelector=Feature('Line0')
        c.cam.lines={}
        for name in ['LineMode','LineSource','LineInverter','LineStatus']:
            setattr(c.cam,name,LineFeature(c.cam,name))
        return c

    def test_master_record_signal_uses_vendor_low_active_convention(self):
        c=self.camera('master');c.configure_bothview_io(c.cam)
        self.assertEqual(c.cam.lines['Line1'],dict(LineMode='Output',LineSource='ExposureActive',LineInverter=False))
        self.assertEqual(c.cam.lines['Line0'],dict(LineMode='Output',LineSource='ExposureActive',LineInverter=True))
        c.set_record_signal(True)
        self.assertEqual(c.cam.LineSelector.get(),'Line2');self.assertFalse(c.cam.LineInverter.get())
        c.set_record_signal(False);self.assertTrue(c.cam.LineInverter.get())

    def test_slave_polls_record_gate_separately_from_frame_trigger(self):
        c=self.camera('slave');c.configure_bothview_io(c.cam)
        self.assertTrue(c.external_trigger_enabled)
        self.assertEqual(c.external_trigger_source,'Line1')
        c.cam.lines['Line2']['LineStatus']=False;c.poll_record_signal();self.assertTrue(c.bothview_status()['record_active'])
        c.cam.lines['Line2']['LineStatus']=True;c.poll_record_signal();self.assertFalse(c.bothview_status()['record_active'])

    def test_evs_output_polarity_is_reported_even_after_polling_the_record_line(self):
        c=self.camera('slave');c.configure_bothview_io(c.cam)
        c.cam.lines['Line2']['LineStatus']=False;c.poll_record_signal()
        settings=c.read_camera_settings()
        self.assertEqual(settings['LineSelector'],'Line0');self.assertTrue(settings['LineInverter'])
        self.assertEqual(c.cam.LineSelector.get(),'Line2')

    def test_slave_configures_input_inverters_before_arming_trigger(self):
        c=self.camera('slave')
        c.cam.TriggerSelector=Feature('FrameStart')
        c.cam.TriggerMode=Feature('On')  # camera state retained from a previous run
        c.cam.TriggerSource=Feature('Line1')
        c.cam.TriggerActivation=Feature('RisingEdge')
        c.cam.AcquisitionFrameRateEnable=Feature(False)
        base=c.cam.LineInverter
        class TriggerLockedInverter:
            def set(self,value):
                if c.cam.TriggerMode.get()=='On' and c.cam.LineSelector.get()=='Line1':
                    raise RuntimeError('<VmbError.NotAvailable: -30>')
                base.set(value)
            def get(self):
                if c.cam.TriggerMode.get()=='On' and c.cam.LineSelector.get()=='Line1':
                    raise RuntimeError('<VmbError.NotAvailable: -30>')
                return base.get()
        c.cam.LineInverter=TriggerLockedInverter()
        # Reproduce the old order: arming first makes the next inverter access fail.
        c.apply_external_trigger_mode(c.cam,True,'Line1','RisingEdge')
        with self.assertRaisesRegex(RuntimeError,'LineInverter=False'):
            c.configure_bothview_io(c.cam)
        c.configure_capture_io(c.cam)
        self.assertTrue(c.bothview_applied)
        self.assertEqual(c.cam.TriggerMode.get(),'On')
        self.assertEqual(c.cam.lines['Line1']['LineInverter'],False)
        self.assertEqual(c.cam.lines['Line2']['LineInverter'],False)
        self.assertEqual(c.cam.lines['Line0']['LineInverter'],True)
        c.cam.lines['Line2']['LineStatus']=False
        c.poll_record_signal()
        self.assertTrue(c.record_signal_active)

    def test_slave_can_use_inputs_without_inverter_feature(self):
        c=self.camera('slave')
        base=c.cam.LineInverter
        class VmbFeatureError(RuntimeError):
            pass
        class OutputOnlyInverter:
            def set(self,value):
                if c.cam.LineMode.get()=='Input':
                    raise VmbFeatureError('<VmbError.NotAvailable: -30>')
                base.set(value)
            def get(self):
                if c.cam.LineMode.get()=='Input':
                    raise VmbFeatureError('<VmbError.NotAvailable: -30>')
                return base.get()
        c.cam.LineInverter=OutputOnlyInverter()
        c.configure_bothview_io(c.cam)
        self.assertTrue(c.bothview_applied)
        self.assertTrue(c.cam.lines['Line0']['LineInverter'])
        for line in ['Line1','Line2']:
            info=c.bothview_status()['input_line_inverters'][line]
            self.assertEqual(info['status'],'unavailable')
            self.assertIsNone(info['readback'])
            self.assertFalse(info['readback_verified'])
        c.cam.lines['Line2']['LineStatus']=False
        c.poll_record_signal();self.assertTrue(c.record_signal_active)
        c.cam.lines['Line2']['LineStatus']=True
        c.poll_record_signal();self.assertFalse(c.record_signal_active)

    def test_input_inverter_does_not_hide_disconnect_or_wrong_polarity(self):
        c=self.camera('slave');c.cam.LineInverter=mock.Mock()
        c.cam.LineInverter.set.side_effect=RuntimeError('device disconnected')
        c.cam.LineInverter.get.side_effect=RuntimeError('device disconnected')
        with self.assertRaisesRegex(RuntimeError,'device disconnected'):
            c.configure_input_line_inverter(c.cam,'Line1')
        class VmbFeatureError(RuntimeError):
            pass
        c.cam.LineInverter.set.side_effect=VmbFeatureError('<VmbError.NotAvailable: -30>')
        with self.assertRaisesRegex(RuntimeError,'device disconnected'):
            c.configure_input_line_inverter(c.cam,'Line1')
        c.cam.LineInverter.get.side_effect=None
        c.cam.LineInverter.get.return_value=True
        with self.assertRaisesRegex(RuntimeError,'現在値=True'):
            c.configure_input_line_inverter(c.cam,'Line1')

    def test_output_inverter_unavailable_is_still_fatal(self):
        c=self.camera('master');c.cam.LineInverter=mock.Mock()
        class VmbFeatureError(RuntimeError):
            pass
        c.cam.LineInverter.set.side_effect=VmbFeatureError('<VmbError.NotAvailable: -30>')
        c.cam.LineInverter.get.side_effect=VmbFeatureError('<VmbError.NotAvailable: -30>')
        with self.assertRaisesRegex(RuntimeError,'LineInverter=False'):
            c.configure_bothview_io(c.cam)

    def test_unavailable_setting_reports_name_and_original_failure(self):
        cam=mock.Mock()
        cam.LineInverter.set.side_effect=RuntimeError('write unavailable')
        cam.LineInverter.get.side_effect=RuntimeError('read unavailable')
        with self.assertRaisesRegex(RuntimeError,'LineInverter=False.*write unavailable.*read unavailable'):
            CameraThread.set_required_feature(cam,'LineInverter',False)

    def test_read_only_feature_must_match_required_value(self):
        cam=mock.Mock()
        cam.LineMode.set.side_effect=RuntimeError('read only')
        cam.LineMode.get.return_value='Input'
        CameraThread.set_required_feature(cam,'LineMode','Input')
        with self.assertRaisesRegex(RuntimeError,'LineMode=Output.*現在値=Input'):
            CameraThread.set_required_feature(cam,'LineMode','Output')

    def test_master_io_resume_is_available_while_streaming_is_paused(self):
        c=self.camera('master');c.bothview_applied=True;c.streaming_active=True
        self.assertTrue(c.control_bothview_io('pause')[0])
        self.assertFalse(c.streaming_active);self.assertTrue(c.master_capture_paused)
        c.start_camera_streaming=mock.Mock(side_effect=lambda:setattr(c,'streaming_active',True))
        self.assertTrue(c.control_bothview_io('resume')[0]);self.assertTrue(c.streaming_active)
