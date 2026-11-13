"""Server-owned recording for EVS-only and two-BothView configurations."""
from datetime import datetime, timezone
from pathlib import Path
import os
import threading
import time
import uuid

from .bothview_control import BothViewController, CameraServices
from .capture_configuration import capture_configuration
from .session_summary import write_json_atomic


def session_identifier():
    return datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S.%fZ') + '_' + uuid.uuid4().hex[:6]


class CaptureController:
    def __init__(self, mode, configuration, root, services=None):
        self.mode = mode
        self.configuration = capture_configuration(mode, configuration)
        self.settings = dict(role=self.configuration['role'])
        self.root = root
        self.services = services or CameraServices()
        self.names = ['evs'] + (['extra'] if mode == 'capture_evs_dual' else [])
        self.services.ports = {name: port for name, port in self.services.ports.items() if name in self.names}
        if mode == 'capture_evs_dual':
            self.services.ports['extra'] = 5003
        self.operation_lock = threading.RLock()
        self.exit = threading.Event()
        self.thread = None
        self.session_id = None
        self.last_session_id = None
        self.state, self.error = 'idle', None
        self.metadata = {}
        self.last_health = self.last_lease = 0

    def snapshot(self):
        with self.operation_lock:
            return dict(state=self.state, error=self.error, session_id=self.session_id,
                        last_session_id=self.last_session_id, settings=dict(self.settings),
                        configuration=self.configuration, mode=self.mode, enabled=True,
                        save_location=self.root)

    def _statuses(self):
        return {n: self.services.call(n, '/status', timeout=2) for n in self.names}

    def _ready(self, statuses):
        return all(v.get('streaming') and v.get('clock_synchronization', {}).get('applied', True)
                   for v in statuses.values())

    def _preflight(self, statuses):
        if not self._ready(statuses):
            raise ValueError('全カメラの接続と時計設定の適用を確認してください。')
        if any(v.get('recording') or v.get('recording_finalizing') for v in statuses.values()):
            raise ValueError('録画中または保存処理中のカメラがあります。')
        roots = {v.get('save_location') for v in statuses.values()}
        if roots != {self.root}:
            raise ValueError('全カメラの保存先を揃えてください。')

    def _write(self, **values):
        self.metadata.update(values)
        folder = Path(self.root) / self.session_id
        folder.mkdir(parents=True, exist_ok=True)
        write_json_atomic(str(folder / 'capture_group.json'), self.metadata)

    def start_recording(self, source='pc'):
        with self.operation_lock:
            if self.session_id:
                raise ValueError('録画中または保存処理中です。')
            statuses = self._statuses()
            self._preflight(statuses)
            self.session_id = session_identifier()
            self.state, self.error = 'starting', None
            self.metadata = dict(session_id=self.session_id, mode=self.mode,
                                 configuration=self.configuration, start_source=source,
                                 requested_utc_ns=time.time_ns(), physical_sync_verified=False)
            attempted = []
            try:
                for name in self.names:
                    attempted.append(name)
                    self.services.call(name, '/start_recording', {'session_id': self.session_id})
                self._write(recorders_ready_utc_ns=time.time_ns())
                self.state = 'recording'
            except Exception as exc:
                errors = self._finish(attempted)
                self.error = str(exc) + (' / ' + '; '.join(errors) if errors else '')
                self.state = 'stop_failed' if errors else 'error'
                if not errors:
                    self.last_session_id, self.session_id = self.session_id, None
                raise RuntimeError(self.error) from exc
            return self.snapshot()

    def _finish(self, names):
        errors = []
        # Primary EVS finalizes session.json after the other EVS summaries exist.
        for name in reversed(names):
            try:
                self.services.call(name, '/stop_recording', {}, timeout=65)
            except Exception as exc:
                errors.append(str(exc))
        try:
            self._write(stopped_utc_ns=time.time_ns(), stop_errors=errors)
        except Exception as exc:
            errors.append(str(exc))
        return errors

    def stop_recording(self, source='pc'):
        with self.operation_lock:
            if not self.session_id:
                self.state = 'idle'
                return self.snapshot()
            self.state = 'stopping'
            self.metadata['stop_source'] = source
            errors = self._finish(self.names)
            if errors:
                self.state, self.error = 'stop_failed', '; '.join(errors)
                raise RuntimeError(self.error)
            self.last_session_id, self.session_id = self.session_id, None
            self.state, self.error = 'idle', None
            return self.snapshot()

    def update_save_settings(self, location, filename):
        from .config import normalize_save_settings, load_config, save_config
        with self.operation_lock:
            if self.session_id:
                raise ValueError('録画中または保存処理中は保存先を変更できません。')
            location, filename = normalize_save_settings(location, filename)
            original_config = load_config()
            statuses = self._statuses()
            attempted = []
            try:
                for name in self.names:
                    attempted.append(name)
                    self.services.call(name, '/set_save', dict(save_location=location, save_filename=filename))
                config = load_config()
                config.setdefault('recording', {}).update(save_location=location, file_prefix=filename)
                save_config(config)
                self.root = location
            except Exception as exc:
                errors = []
                for name in reversed(attempted):
                    previous = statuses[name]
                    try:
                        self.services.call(name, '/set_save', dict(save_location=previous['save_location'],
                                                                  save_filename=previous.get('save_filename', '')))
                    except Exception as rollback:
                        errors.append(str(rollback))
                try:
                    save_config(original_config)
                except Exception as rollback:
                    errors.append(str(rollback))
                raise RuntimeError(str(exc) + (' / 保存先を復元できません: ' + '; '.join(errors) if errors else '')) from exc
            return self.snapshot()

    def tick(self):
        with self.operation_lock:
            if self.state != 'recording':
                return
            try:
                statuses = self._statuses()
                healthy = self._ready(statuses) and all(v.get('recording') for v in statuses.values())
            except Exception:
                healthy = False
            if not healthy:
                self.stop_recording('connection_lost')
                self.state, self.error = 'error', '接続または録画状態が失われたため録画を停止しました。'

    def _loop(self):
        while not self.exit.wait(.2):
            try:
                if time.monotonic() - self.last_lease >= 3:
                    self.last_lease = time.monotonic()
                    for name in self.names:
                        try:
                            self.services.call(name, '/set_capture_active', {'active': True}, timeout=1)
                        except Exception:
                            pass
                if time.monotonic() - self.last_health >= 1:
                    self.last_health = time.monotonic()
                    self.tick()
            except Exception as exc:
                self.state, self.error = ('stop_failed' if self.session_id else 'error'), str(exc)

    def run(self):
        self.thread = threading.Thread(target=self._loop, daemon=True)
        self.thread.start()

    def shutdown(self):
        self.exit.set()
        if self.thread:
            self.thread.join(timeout=5)
        if self.session_id:
            self.stop_recording('shutdown')


class BothPairController(CaptureController):
    """Prepare both writers before releasing the master's physical frame pulses.

    Each unit retains the proven frame/evs recording format in its own root;
    both units use the same session identifier. No browser owns the transaction.
    """
    def __init__(self, configuration, root, units=None):
        super().__init__('capture_both_dual', configuration, root)
        self.units = units or {}
        self.master = 0 if configuration['masterUnit'] == 'a' else 1
        if not units:
            for index in (0, 1):
                settings = dict(self.configuration['bothview'], role='master' if index == self.master else 'slave')
                services = CameraServices()
                services.ports = dict(evs=5001 + index*2, frame=5002 + index*2)
                self.units[index] = BothViewController(settings, services)
        self.names = ['evs', 'frame', 'extra', 'frame_b']
        self.services.ports = dict(evs=5001, frame=5002, extra=5003, frame_b=5004)

    def snapshot(self):
        value = super().snapshot()
        value['units'] = {str(i): c.snapshot() for i, c in self.units.items()}
        return value

    def _statuses(self):
        return {i: c._statuses() for i, c in self.units.items()}

    def _ready(self, statuses):
        return all(self.units[i]._ready(s) for i, s in statuses.items())

    def _preflight(self, statuses):
        if not self._ready(statuses):
            raise ValueError('両BothViewのカメラ接続・トリガー設定を確認してください。')
        for index, status in statuses.items():
            if any(v.get('recording') or v.get('recording_finalizing') for v in status.values()):
                raise ValueError('録画中または保存処理中のカメラがあります。')
            root = os.path.join(self.root, 'bothview_' + ('a' if index == 0 else 'b'))
            if any(v.get('save_location') != root for v in status.values()):
                raise ValueError('各BothViewの保存先を揃えてください。')

    def start_recording(self, source='pc'):
        with self.operation_lock:
            if self.session_id:
                raise ValueError('録画中または保存処理中です。')
            statuses = self._statuses()
            self._preflight(statuses)
            self.session_id = session_identifier()
            self.state, self.error = 'starting', None
            self.metadata = dict(session_id=self.session_id, mode=self.mode,
                                 configuration=self.configuration, start_source=source,
                                 requested_utc_ns=time.time_ns(), physical_sync_verified=False,
                                 unit_roots=['bothview_a', 'bothview_b'])
            master, slave = self.units[self.master], self.units[1-self.master]
            try:
                # Pausing before preparing the slave avoids storing preview frames.
                master._io('pause')
                slave.start_recording('local_master', statuses[1-self.master], session_id=self.session_id)
                master.start_recording('pc', statuses[self.master], session_id=self.session_id, resume_preview_on_failure=False)
                self._write(recorders_ready_utc_ns=time.time_ns())
                self.state = 'recording'
            except Exception as exc:
                errors = self._finish(self.names)
                self.error = str(exc) + (' / ' + '; '.join(errors) if errors else '')
                self.state = 'stop_failed' if errors else 'error'
                if not errors:
                    self.last_session_id, self.session_id = self.session_id, None
                raise RuntimeError(self.error) from exc
            return self.snapshot()

    def _finish(self, names):
        errors = []
        master = self.units[self.master]
        for action, data in [('pause', {}), ('record_signal', {'active': False})]:
            try:
                master._io(action, **data)
            except Exception as exc:
                errors.append(str(exc))
        for index in (1-self.master, self.master):
            try:
                self.units[index].stop_recording('local_master', resume_preview=False)
            except Exception as exc:
                errors.append(str(exc))
        if not errors and not self.exit.is_set():
            self.exit.wait(self.configuration['bothview']['startDelayMs']/1000)
            try:
                master._io('resume')
            except Exception as exc:
                errors.append(str(exc))
        try:
            self._write(stopped_utc_ns=time.time_ns(), stop_errors=errors)
        except Exception as exc:
            errors.append(str(exc))
        return errors

    def tick(self):
        with self.operation_lock:
            if self.state != 'recording':
                return
            try:
                statuses = self._statuses()
                healthy = self._ready(statuses) and all(
                    v.get('recording') for s in statuses.values() for v in s.values())
            except Exception:
                healthy = False
            if not healthy:
                self.stop_recording('connection_lost')
                self.state, self.error = 'error', 'BothViewの接続または録画状態が失われたため、両方の録画を停止しました。'

    def update_save_settings(self, location, filename):
        from .config import normalize_save_settings, load_config, save_config
        with self.operation_lock:
            if self.session_id:
                raise ValueError('録画中または保存処理中は保存先を変更できません。')
            location, filename = normalize_save_settings(location, filename)
            original_config = load_config()
            statuses = self._statuses()
            attempted = []
            try:
                for index, unit in self.units.items():
                    root = os.path.join(location, 'bothview_' + ('a' if index == 0 else 'b'))
                    for name in [*unit.names, 'frame']:
                        attempted.append((index, name))
                        unit.services.call(name, '/set_save', dict(save_location=root, save_filename=filename))
                config = load_config()
                config.setdefault('recording', {}).update(save_location=location, file_prefix=filename)
                save_config(config)
                self.root = location
            except Exception as exc:
                errors = []
                for index, name in reversed(attempted):
                    previous = statuses[index][name]
                    try:
                        self.units[index].services.call(name, '/set_save', dict(
                            save_location=previous['save_location'], save_filename=previous.get('save_filename', '')))
                    except Exception as rollback:
                        errors.append(str(rollback))
                try:
                    save_config(original_config)
                except Exception as rollback:
                    errors.append(str(rollback))
                raise RuntimeError(str(exc) + (' / 保存先を復元できません: ' + '; '.join(errors) if errors else '')) from exc
            return self.snapshot()
