"""Two-line BothView recording control, independent of camera SDKs and browsers."""
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import threading
import time
import urllib.error
import urllib.request
import uuid

from .session_summary import write_json_atomic

DEFAULT_CONTROL = dict(role='master', frameLine='Line1', frameActivation='RisingEdge',
                       recordLine='Line2', recordActiveHigh=False, startDelayMs=2000)


def control_settings(values=None):
    if values is not None and not isinstance(values, dict):
        raise ValueError('BothView設定はオブジェクトで指定してください。')
    result = {**DEFAULT_CONTROL, **(values or {})}
    if set(result) != set(DEFAULT_CONTROL):
        raise ValueError('不明なBothView設定です。')
    if result['role'] not in {'master', 'slave'}:
        raise ValueError('Master または Slave を選択してください。')
    for key in ('frameLine', 'recordLine'):
        if result[key] not in {'Line1', 'Line2', 'Line3'}:
            raise ValueError('ラインはLine1〜Line3を指定してください。Line0はEVS同期出力に使用します。')
    if result['frameLine'] == result['recordLine']:
        raise ValueError('撮像用と録画用には異なるラインを指定してください。')
    if result['frameActivation'] not in {'RisingEdge', 'FallingEdge'}:
        raise ValueError('撮像エッジが不正です。')
    if not isinstance(result['recordActiveHigh'], bool):
        raise ValueError('録画信号の極性が不正です。')
    delay = result['startDelayMs']
    if isinstance(delay, bool) or not isinstance(delay, int) or not 200 <= delay <= 10000:
        raise ValueError('Masterの準備待ち時間は200〜10000msの整数にしてください。')
    return result


class CameraServices:
    def __init__(self, extra=False):
        self.ports = dict(evs=5001, frame=5002)
        if extra:
            self.ports['extra'] = 5003

    def call(self, name, path, data=None, timeout=25):
        body = json.dumps(data).encode() if data is not None else None
        request = urllib.request.Request(
            f'http://127.0.0.1:{self.ports[name]}{path}', data=body,
            headers={'Content-Type': 'application/json'} if body is not None else {})
        try:
            with urllib.request.urlopen(request, timeout=timeout) as response:
                result = json.load(response)
        except urllib.error.HTTPError as exc:
            try:
                message = json.load(exc).get('message', str(exc))
            except Exception:
                message = str(exc)
            # A retry after a partial stop is allowed.
            if path == '/stop_recording' and exc.code == 409 and '録画中ではありません' in message:
                return {}
            raise RuntimeError(f'{name}: {message}') from exc
        if result.get('status') == 'error':
            raise RuntimeError(f"{name}: {result.get('message', '操作に失敗しました。')}")
        return result


class BothViewController:
    """A server-side owner serializes PC actions and the slave's record gate.

    The recording gate is distinct from frame pulses. A slave must see an
    inactive gate after launch/reconnection/manual stop before accepting a new
    active gate. Saving never depends on a browser polling a trigger counter.
    """
    def __init__(self, settings, services, *, wait=None):
        self.settings = control_settings(settings)
        self.services = services
        self.names = ['evs'] + (['extra'] if 'extra' in services.ports else [])
        self.operation_lock = threading.RLock()
        self.state_lock = threading.RLock()
        self.exit = threading.Event()
        self.wait = wait or self.exit.wait
        self.thread = None
        self.enabled = True
        self.need_inactive = True
        self.state = 'waiting_camera' if self.settings['role'] == 'slave' else 'idle'
        self.error = None
        self.session_id = None
        self.last_session_id = None
        self.folder = None
        self.metadata = {}
        self.gate = None
        self.last_lease = 0.0
        self.last_health_check = 0.0
        self.cached_statuses = None

    def snapshot(self):
        with self.state_lock:
            return dict(settings=dict(self.settings), state=self.state,
                        enabled=self.enabled, session_id=self.session_id,
                        last_session_id=self.last_session_id, error=self.error,
                        record_signal_active=self.gate)

    def _state(self, state, error=None):
        with self.state_lock:
            self.state, self.error = state, error

    def _statuses(self):
        return {name: self.services.call(name, '/status', timeout=2)
                for name in [*self.names, 'frame']}

    def _ready(self, statuses):
        frame = statuses['frame']
        io = frame.get('bothview_control', {})
        return (all(statuses[name].get('streaming') and statuses[name].get('trigger_in')
                    and statuses[name].get('clock_synchronization', {}).get('applied', True)
                    for name in self.names) and frame.get('streaming') and io.get('applied')
                and io.get('role') == self.settings['role'])

    def _io(self, action, **data):
        return self.services.call('frame', '/bothview_io', dict(action=action, **data))

    def _write_metadata(self, **fields):
        self.metadata.update(fields)
        if self.folder and Path(self.folder).is_dir():
            write_json_atomic(os.path.join(self.folder, 'bothview_control.json'), self.metadata)

    def start_recording(self, source='pc', statuses=None, session_id=None, resume_preview_on_failure=True):
        with self.operation_lock:
            if source == 'pc' and self.settings['role'] != 'master':
                raise ValueError('Slaveでは録画開始はMasterの信号で行います。')
            if self.state in {'starting', 'recording', 'stopping', 'stop_failed'}:
                raise ValueError('録画中または保存処理中です。')
            statuses = statuses or self._statuses()
            if not self._ready(statuses):
                raise ValueError('BothViewのカメラ接続とトリガー設定の適用を確認してください。')
            if any(value.get('recording') or value.get('recording_finalizing') for value in statuses.values()):
                raise ValueError('録画中または保存処理中のカメラがあります。')
            frame = statuses['frame']
            pixel = frame.get('camera_settings', {}).get('PixelFormat', '')
            if not pixel.startswith('Bayer') or not pixel.endswith('8'):
                raise ValueError('フレームカメラは8-bit Bayer形式にしてください。')
            if self.settings['role'] == 'master' and (
                    not frame.get('frame_ready') or frame.get('last_frame_status') != 'FrameStatus.Complete'):
                raise ValueError('Masterのフレーム映像を受信してから録画してください。')
            if self.settings['role'] == 'master' and not statuses['evs'].get('trigger_monitor', {}).get('active'):
                raise ValueError('Masterの露光トリガーがEVSに届いていません。Line0 → Trigger Inの配線を確認してください。')
            save_location = frame.get('save_location')
            if not save_location or any(statuses[name].get('save_location') != save_location for name in self.names):
                raise ValueError('全カメラの保存先を揃えてください。')
            label = str(frame.get('save_filename') or '')
            label = ''.join(c if c.isascii() and (c.isalnum() or c in '_.-') else '-' for c in label)[:40]
            session = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S.%fZ')
            self.session_id = session_id or (session + ('_'+label if label else '') + '_'+uuid.uuid4().hex[:6])
            self.folder = os.path.join(save_location, self.session_id)
            self.metadata = dict(settings=self.settings, session_id=self.session_id,
                                 start_source=source, requested_utc_ns=time.time_ns(),
                                 sensor_clock_synchronization_verified=False,
                                 gate_detection=('local_coordinator' if source == 'local_master' else 'frame_camera_LineStatus_host_polling'))
            self._state('starting')
            attempted = []
            try:
                if self.settings['role'] == 'master':
                    self._io('pause')
                for name in [*self.names, 'frame']:
                    attempted.append(name)
                    self.services.call(name, '/start_recording', {'session_id': self.session_id})
                self._write_metadata(recorders_ready_utc_ns=time.time_ns())
                if self.settings['role'] == 'master':
                    self._io('record_signal', active=True)
                    self._write_metadata(master_gate_asserted_utc_ns=time.time_ns())
                    if self.wait(self.settings['startDelayMs']/1000):
                        raise RuntimeError('終了要求により録画開始を中止しました。')
                    self._io('resume')
                self._write_metadata(capture_started_utc_ns=time.time_ns())
                self._state('recording')
            except Exception as exc:
                errors = self._finish(attempted, resume_preview=resume_preview_on_failure)
                self._state('stop_failed' if errors else 'error', str(exc) + (' / '+ '; '.join(errors) if errors else ''))
                if not errors:
                    self.last_session_id = self.session_id
                    self.session_id = self.folder = None
                self.need_inactive = True
                raise RuntimeError(self.error) from exc
            return self.snapshot()

    def _finish(self, names, resume_preview=True):
        errors = []
        if self.settings['role'] == 'master':
            for action, data in [('pause', {}), ('record_signal', {'active': False})]:
                try:
                    self._io(action, **data)
                except Exception as exc:
                    errors.append(str(exc))
        for name in ['frame', *reversed(self.names)]:
            if name not in names:
                continue
            try:
                self.services.call(name, '/stop_recording', {})
                if name == 'frame':
                    deadline = time.monotonic()+60
                    while self.services.call(name, '/status').get('recording_finalizing'):
                        if time.monotonic() > deadline:
                            raise RuntimeError('フレーム保存の完了を確認できません。')
                        time.sleep(.05)
            except Exception as exc:
                errors.append(str(exc))
        if self.settings['role'] == 'master' and not errors and resume_preview:
            # Slave has time to observe the inactive gate before preview pulses resume.
            self.wait(self.settings['startDelayMs']/1000)
            try:
                if not self.exit.is_set():
                    self._io('resume')
            except Exception as exc:
                errors.append(str(exc))
        try:
            self._write_metadata(stopped_utc_ns=time.time_ns(), stop_errors=errors)
        except Exception as exc:
            errors.append(str(exc))
        return errors

    def stop_recording(self, source='pc', resume_preview=True):
        with self.operation_lock:
            if source == 'pc' and self.settings['role'] == 'slave':
                self.enabled = False
            self.need_inactive = True
            if not self.session_id:
                self._state('idle' if self.settings['role'] == 'master' else
                            ('disarmed' if not self.enabled else 'waiting_inactive'))
                return self.snapshot()
            self._state('stopping')
            self._write_metadata(stop_source=source)
            errors = self._finish([*self.names, 'frame'], resume_preview=resume_preview)
            if errors:
                self._state('stop_failed', '; '.join(errors))
                raise RuntimeError(self.error)
            self.last_session_id = self.session_id
            self.session_id = self.folder = None
            self._state('idle' if self.settings['role'] == 'master' else
                        ('waiting_inactive' if self.enabled else 'disarmed'))
            return self.snapshot()

    def arm(self):
        with self.operation_lock:
            if self.session_id:
                raise ValueError('先に録画を停止してください。')
            self.enabled, self.need_inactive = True, True
            self._state('waiting_camera')
            return self.snapshot()

    def update_save_settings(self, location, filename):
        with self.operation_lock:
            if self.session_id or self.state in {'starting', 'stopping', 'stop_failed'}:
                raise ValueError('録画中または保存処理中は保存先を変更できません。')
            self.need_inactive = True
            for name in [*self.names, 'frame']:
                self.services.call(name, '/set_save', {'save_location': location, 'save_filename': filename})
            if self.settings['role'] == 'slave' and self.enabled:
                self._state('waiting_inactive')
            return self.snapshot()

    def tick(self):
        if not self.enabled:
            return
        with self.operation_lock:
            if self.settings['role'] == 'master':
                if self.state == 'recording' and time.monotonic()-self.last_health_check >= 1:
                    self.last_health_check = time.monotonic()
                    try:
                        ready = self._ready(self._statuses())
                    except Exception:
                        ready = False
                    if not ready:
                        self.stop_recording('connection_lost')
                        self._state('error', 'カメラ接続が失われたため録画を停止しました。保存済みデータを確認してください。')
                return
            if self.state == 'stop_failed':
                return
            try:
                if self.cached_statuses is None or time.monotonic()-self.last_health_check >= 1:
                    self.cached_statuses = self._statuses()
                    self.last_health_check = time.monotonic()
                statuses = self.cached_statuses
                # This endpoint reads cached GPIO values, without querying all
                # GenICam features at the 10 Hz gate-monitor frequency.
                statuses['frame'].update(self.services.call('frame', '/bothview_signal', timeout=2))
            except Exception:
                if self.session_id:
                    self.stop_recording('connection_lost')
                self.need_inactive = True
                self._state('waiting_camera')
                return
            if not self._ready(statuses):
                if self.session_id:
                    self.stop_recording('connection_lost')
                self.need_inactive = True
                io = statuses['frame'].get('bothview_control', {})
                self._state('waiting_camera', io.get('error'))
                return
            io = statuses['frame']['bothview_control']
            if io.get('signal_age_ms') is None or io['signal_age_ms'] > 2000:
                if self.session_id:
                    self.stop_recording('signal_unavailable')
                self.need_inactive = True
                self._state('waiting_signal')
                return
            self.gate = io.get('record_active')
            if not isinstance(self.gate, bool):
                self._state('waiting_signal')
            elif not self.gate:
                if self.session_id:
                    self.stop_recording('master_record_line')
                self.need_inactive = False
                self._state('armed')
            elif self.need_inactive:
                if self.state != 'error':
                    self._state('waiting_inactive')
            elif not self.session_id and self.state != 'error':
                try:
                    self.start_recording('master_record_line')
                except Exception:
                    self.need_inactive = True

    def _loop(self):
        while not self.exit.wait(.1):
            try:
                if time.monotonic()-self.last_lease >= 3:
                    self.last_lease = time.monotonic()
                    for name in [*self.names, 'frame']:
                        try:
                            self.services.call(name, '/set_capture_active', {'active': True}, timeout=1)
                        except Exception:
                            pass
                self.tick()
            except Exception as exc:
                self._state('stop_failed' if self.session_id else 'error', str(exc))

    def run(self):
        self.thread = threading.Thread(target=self._loop, daemon=True)
        self.thread.start()

    def shutdown(self):
        self.exit.set()
        if self.thread:
            self.thread.join(timeout=5)
        if self.session_id:
            self.stop_recording('shutdown')
