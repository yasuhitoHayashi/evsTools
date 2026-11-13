"""Mode-selecting process launcher for bothViewer."""

import argparse
import json
import signal
import importlib.util
import os
from pathlib import Path
import subprocess
import sys
import threading
import time
import webbrowser

if __name__ == "__main__":
    local_launcher = Path(__file__).resolve().parent.parent / "bothview-html-run.sh"
    if (sys.platform == "darwin" and local_launcher.is_file() and
            os.environ.get("EVSTOOLS_ROOT") != str(local_launcher.parent)):
        os.execv("/bin/bash", ["/bin/bash", str(local_launcher), *sys.argv[1:]])

from flask import Flask, jsonify, request, send_file
from werkzeug.serving import make_server

from bothviewer.core.config import load_config, save_config, resolve_recording_directory
from bothviewer.core.capture_configuration import CAPTURE_MODES, capture_configuration, evs_sync_roles
from bothviewer.core.capture_control import CaptureController, BothPairController
from bothviewer.core.bothview_control import (
    BothViewController, CameraServices, control_settings,
)


BASE_DIRECTORY = os.path.dirname(os.path.abspath(__file__))
LAUNCHER_PORT = 5050
MODE_VIEWERS = {
    "capture_both": ("bothViewer.html", "mode=capture"),
    "capture_both_evs": ("bothViewer.html", "mode=capture&extra_evs=1"),
    "capture_evs_single": ("captureViewer.html", "mode=capture_evs_single"),
    "capture_evs_dual": ("captureViewer.html", "mode=capture_evs_dual"),
    "capture_both_dual": ("captureViewer.html", "mode=capture_both_dual"),
    "review_both_dual": ("bothPairReview.html", "mode=review"),
    "review_both": ("bothViewer.html", "mode=review"),
    "review_both_evs": ("bothViewer.html", "mode=review&extra_evs=1"),
    "review_evs_single": ("evsDataViewer.html", "count=1"),
    "review_evs_dual": ("evsDataViewer.html", "count=2"),
}
COMMON_MODULES = {
    "cv2": "opencv-python", "flask": "Flask", "h5py": "h5py",
    "metavision_core": "OpenEB / Metavision SDK", "numpy": "numpy", "yaml": "PyYAML",
    "metavision_core.event_io": "OpenEB event I/O",
    "metavision_sdk_base": "OpenEB base",
    "metavision_sdk_core": "OpenEB core",
    "metavision_sdk_stream": "OpenEB stream",
    "metavision_hal": "OpenEB HAL",
}


def configure_local_openeb_environment():
    """Expose a neighbouring OpenEB build to this process and child services.

    A pyenv environment selects Python and pip packages, but a source-built
    OpenEB also needs its build/py3 package directory and HAL plugin directory.
    Prefer an explicitly configured root, then discover the common workspace
    layout ``../openeb/openeb-*`` used by this project.
    """
    candidates = []
    for variable in ("OPENEB_ROOT", "METAVISION_SDK_DIR"):
        configured = os.environ.get(variable)
        if configured:
            candidates.append(Path(configured).expanduser())
    workspace = Path(BASE_DIRECTORY).parent
    candidates.extend(sorted(
        (workspace / "openeb").glob("openeb-*"), reverse=True))

    candidates.append(workspace / "openeb")
    root = next((path.resolve() for path in candidates
                 if (path / "build" / "py3").is_dir() or
                 (path == workspace / "openeb" and (workspace / ".openeb-local/build/py3").is_dir())), None)
    if root is None:
        return None

    build = root / "build"
    if not (build / "py3").is_dir():
        build = workspace / ".openeb-local/build"
    python_paths = [
        build / "py3",
        root / "sdk" / "modules" / "ml" / "python" / "pypkg",
        root / "sdk" / "modules" / "core_ml" / "python" / "pypkg",
        root / "sdk" / "modules" / "core" / "python" / "pypkg",
        root / "utils" / "python",
    ]
    existing_pythonpath = [
        item for item in os.environ.get("PYTHONPATH", "").split(os.pathsep)
        if item]
    available_python_paths = [str(path) for path in python_paths if path.is_dir()]
    combined_pythonpath = list(dict.fromkeys(
        available_python_paths + existing_pythonpath))
    os.environ["PYTHONPATH"] = os.pathsep.join(combined_pythonpath)
    for path in reversed(available_python_paths):
        if path not in sys.path:
            sys.path.insert(0, path)

    plugin_path = build / "lib" / "metavision" / "hal" / "plugins"
    if plugin_path.is_dir():
        existing_plugins = [
            item for item in os.environ.get("MV_HAL_PLUGIN_PATH", "").split(os.pathsep)
            if item]
        os.environ["MV_HAL_PLUGIN_PATH"] = os.pathsep.join(
            list(dict.fromkeys([str(plugin_path)] + existing_plugins)))
    hdf5_path = build / "lib" / "hdf5" / "plugin"
    if hdf5_path.is_dir():
        os.environ.setdefault("HDF5_PLUGIN_PATH", str(hdf5_path))
    binary_path = build / "bin"
    if binary_path.is_dir():
        os.environ["PATH"] = os.pathsep.join(
            list(dict.fromkeys([str(binary_path)] + os.environ.get("PATH", "").split(os.pathsep))))
    return str(root)


OPENEB_ROOT = configure_local_openeb_environment()


def check_dependencies(mode=None):
    required = dict(COMMON_MODULES)
    if mode in {"capture_both", "capture_both_evs", "capture_both_dual"}:
        required["vmbpy"] = "Vimba X SDK付属のVmbPy wheel"
    missing = []
    for module, package in required.items():
        try:
            if importlib.util.find_spec(module) is None:
                missing.append(package)
                continue
            importlib.import_module(module)
        except (ImportError, OSError) as exc:
            missing.append(f"{package}: {exc}")
    return missing


def request_process_stop(process):
    if process.poll() is None:
        if sys.platform == 'win32':
            process.send_signal(signal.CTRL_BREAK_EVENT)
        else:
            process.terminate()


def child_process_options():
    # CTRL_BREAK_EVENT reaches the service handler on Windows, allowing RAW and
    # frame writers to finalize instead of TerminateProcess discarding buffers.
    return {'creationflags': subprocess.CREATE_NEW_PROCESS_GROUP} if sys.platform == 'win32' else {}


def wait_process_stop(process):
    if process.poll() is not None:
        return
    try:
        process.wait(timeout=60)
    except subprocess.TimeoutExpired:
        process.kill()
        process.wait()


class ProcessSupervisor:
    def __init__(self, save_location):
        self.save_location = save_location
        self.lock = threading.RLock()
        self.lifecycle_lock = threading.RLock()
        self.mode = None
        self.controller = None
        self.commands = {}
        self.processes = {}
        self.running = True
        self.monitor = threading.Thread(target=self._monitor_loop, daemon=True)
        self.monitor.start()

    def _command_map(self, mode, selectors, bothview_role=None, configuration=None):
        if configuration is not None:
            c = capture_configuration(mode, configuration, require_cameras=True)
            if mode == 'capture_both_dual':
                commands = {}
                clocks = evs_sync_roles(mode, c)
                for index, letter in enumerate(('a', 'b')):
                    root = os.path.join(self.save_location, 'bothview_' + letter)
                    role = 'master' if c['masterUnit'] == letter else 'slave'
                    settings = dict(c['bothview'], role=role)
                    suffix = '' if index == 0 else '-B'
                    commands['EVS'+suffix] = [sys.executable, os.path.join(BASE_DIRECTORY, 'evsStreamer.py'),
                        '--port', str(5001+index*2), '--save_location', root,
                        '--camera-selector', c['evs'+str(index+1)], '--role', 'evs', '--clock-mode', clocks[index]]
                    commands['Frame'+suffix] = [sys.executable, os.path.join(BASE_DIRECTORY, 'frameStreamer.py'),
                        '--port', str(5002+index*2), '--save_location', root,
                        '--camera-selector', c['frame'+str(index+1)], '--bothview-settings', json.dumps(settings)]
                return commands
            commands = self._command_map(mode, [c['evs1'], c['evs2']], c['role'] if CAPTURE_MODES[mode][2] else None)
            clocks = evs_sync_roles(mode, c)
            evs_commands = [args for args in commands.values() if os.path.basename(args[1]) == 'evsStreamer.py']
            for args, clock in zip(evs_commands, clocks):
                args.extend(['--clock-mode', clock])
            if CAPTURE_MODES[mode][2]:
                commands['Frame'].extend(['--camera-selector', c['frame1'],
                                          '--bothview-settings', json.dumps(dict(c['bothview'], role=c['role']))])
            return commands
        if mode == 'review_both_dual':
            return {'Data-A': [sys.executable, os.path.join(BASE_DIRECTORY, 'dataServer.py'),
                              '--port', '5002', '--save_location', os.path.join(self.save_location, 'bothview_a')],
                    'Data-B': [sys.executable, os.path.join(BASE_DIRECTORY, 'dataServer.py'),
                              '--port', '5004', '--save_location', os.path.join(self.save_location, 'bothview_b')]}
        python = sys.executable
        evs = os.path.join(BASE_DIRECTORY, "evsStreamer.py")
        frame = os.path.join(BASE_DIRECTORY, "frameStreamer.py")
        data = os.path.join(BASE_DIRECTORY, "dataServer.py")
        common = ["--save_location", self.save_location]
        if mode in {"capture_evs_dual", "capture_both_evs"}:
            if not selectors[0] or not selectors[1] or selectors[0] == selectors[1]:
                raise ValueError("EVSを2台使う構成では異なる2つのシリアル番号を指定してください。")
        if mode in {"capture_both", "capture_both_evs"}:
            commands = {
                "EVS": [python, evs, "--port", "5001", *common,
                        "--camera-selector", selectors[0], "--role", "evs"],
                "Frame": [python, frame, "--port", "5002", *common],
            }
            if bothview_role:
                commands['Frame'].extend(['--bothview-role', bothview_role])
            if mode == "capture_both_evs":
                commands["EVS-extra"] = [
                    python, evs, "--port", "5003", *common,
                    "--camera-selector", selectors[1], "--role", "evs_b"]
            return commands
        if mode == "capture_evs_single":
            return {"EVS": [python, evs, "--port", "5001", *common,
                            "--camera-selector", selectors[0], "--role", "evs"]}
        if mode == "capture_evs_dual":
            return {
                "EVS-A": [python, evs, "--port", "5001", *common,
                          "--camera-selector", selectors[0], "--role", "evs_a"],
                "EVS-B": [python, evs, "--port", "5003", *common,
                          "--camera-selector", selectors[1], "--role", "evs_b"],
            }
        if mode.startswith("review_"):
            return {"Data": [python, data, "--port", "5002", *common]}
        raise ValueError("起動モードが不正です。")

    def stop_services(self, force=False):
        controller = getattr(self, 'controller', None)
        if controller:
            try:
                controller.shutdown()
            except Exception as exc:
                if not force:
                    raise
                print(f'録画制御の停止に失敗したため、各カメラを終了します: {exc}', file=sys.stderr)
            self.controller = None
        with self.lock:
            processes = list(self.processes.values())
            self.processes = {}
            self.commands = {}
            self.mode = None
        for process in processes:
            request_process_stop(process)
        for process in processes:
            wait_process_stop(process)

    def launch(self, mode, selectors, bothview=None, configuration=None):
        with getattr(self, 'lifecycle_lock', self.lock):
            if mode not in MODE_VIEWERS:
                raise ValueError('起動モードが不正です。')
            missing = check_dependencies(mode)
            if missing:
                raise RuntimeError('不足モジュール: ' + ', '.join(missing))
            settings = None
            c = None
            if mode in CAPTURE_MODES:
                if configuration is None:
                    stored = load_config().get('captureConfigurations', {}).get(mode, {})
                    c = capture_configuration(mode, {**stored, 'evs1': selectors[0], 'evs2': selectors[1],
                        'bothview': bothview or stored.get('bothview') or load_config().get('bothViewControl'),
                        'role': (bothview or stored).get('role', 'master')})
                else:
                    c = capture_configuration(mode, configuration, require_cameras=True)
                if CAPTURE_MODES[mode][2]:
                    settings = dict(c['bothview'], role=c['role'])
                commands = self._command_map(mode, selectors, configuration=c)
            else:
                commands = self._command_map(mode, selectors)
            # Invalid assignments never stop an existing capture.
            self.stop_services()
            if c:
                config = load_config()
                config.setdefault('captureConfigurations', {})[mode] = c
                if settings:
                    config['bothViewControl'] = settings
                save_config(config)
            with self.lock:
                self.mode, self.commands, self.processes = mode, commands, {}
                self.configuration = c
                try:
                    for name, command in commands.items():
                        self.processes[name] = subprocess.Popen(command, cwd=BASE_DIRECTORY, **child_process_options())
                    if mode == 'capture_both_dual':
                        self.controller = BothPairController(c, self.save_location)
                    elif settings:
                        self.controller = BothViewController(settings, CameraServices(mode == 'capture_both_evs'))
                    elif c:
                        self.controller = CaptureController(mode, c, self.save_location)
                    if c:
                        self.controller.run()
                except Exception:
                    self.stop_services(force=True)
                    raise
            filename, query = MODE_VIEWERS[mode]
            if settings and mode != 'capture_both_dual':
                query += '&role=' + settings['role']
            return f'http://127.0.0.1:{LAUNCHER_PORT}/{filename}?{query}'

    def _monitor_loop(self):
        while self.running:
            with self.lock:
                for name, process in list(self.processes.items()):
                    if process.poll() is not None and name in self.commands:
                        print(f"{name} サーバー終了 ({process.returncode})。再起動します。", file=sys.stderr)
                        self.processes[name] = subprocess.Popen(
                            self.commands[name], cwd=BASE_DIRECTORY, **child_process_options())
            time.sleep(1)

    def shutdown(self):
        self.running = False
        self.stop_services(force=True)
        self.monitor.join(timeout=2)


def create_launcher_app(supervisor):
    app = Flask(
        "bothviewer.launcher",
        static_folder=os.path.join(BASE_DIRECTORY, "static"),
        static_url_path="/static",
    )

    from bothviewer.api.sync_comparison import register_sync_comparison
    register_sync_comparison(app)

    @app.route("/")
    def index():
        return send_file(os.path.join(BASE_DIRECTORY, "modeSelector.html"))

    @app.route("/<viewer_name>")
    def viewer(viewer_name):
        allowed = {filename for filename, _query in MODE_VIEWERS.values()} | {"syncComparison.html"}
        if viewer_name not in allowed:
            return jsonify({"status": "error", "message": "画面が見つかりません。"}), 404
        return send_file(os.path.join(BASE_DIRECTORY, viewer_name))

    @app.after_request
    def cors(response):
        response.headers["Access-Control-Allow-Origin"] = "*"
        response.headers["Access-Control-Allow-Headers"] = "Content-Type"
        response.headers["Access-Control-Allow-Methods"] = "GET,POST,OPTIONS"
        response.headers["Cache-Control"] = "no-store"
        return response

    @app.route("/api/cameras")
    def cameras():
        try:
            from metavision_hal import DeviceDiscovery
            values = [str(value) for value in DeviceDiscovery.list()]
            return jsonify({"status": "success", "cameras": values})
        except Exception as exc:
            return jsonify({"status": "error", "message": str(exc), "cameras": []}), 503

    @app.route("/api/launch", methods=["POST"])
    def launch():
        data = request.get_json(silent=True) or {}
        selectors = [str(data.get("evs1") or "").strip(), str(data.get("evs2") or "").strip()]
        try:
            viewer_url = supervisor.launch(str(data.get("mode") or ""), selectors, data.get('bothview'), data.get('configuration'))
            return jsonify({"status": "success", "viewer_url": viewer_url})
        except (RuntimeError, ValueError, OSError) as exc:
            return jsonify({"status": "error", "message": str(exc)}), 400

    @app.route('/api/frame-cameras')
    def frame_cameras():
        try:
            from vmbpy import VmbSystem
            with VmbSystem.get_instance() as vmb:
                values = [dict(id=c.get_id(), serial=c.get_serial(), name=c.get_name())
                          for c in vmb.get_all_cameras()]
            return jsonify(status='success', cameras=values)
        except Exception as exc:
            return jsonify(status='error', message=str(exc), cameras=[]), 503

    @app.route('/api/capture/configuration', methods=['GET', 'POST'])
    def configuration():
        try:
            data = request.get_json(silent=True) or {} if request.method == 'POST' else {}
            mode = data.get('mode') or request.args.get('mode')
            with getattr(supervisor, 'lifecycle_lock', threading.RLock()):
                config = load_config()
                stored = config.get('captureConfigurations', {}).get(mode)
                if stored is None and mode in {'capture_both', 'capture_both_evs', 'capture_both_dual'}:
                    io = control_settings(config.get('bothViewControl'))
                    stored = dict(bothview=io, role=io['role'])
                if request.method == 'POST':
                    controller = getattr(supervisor, 'controller', None)
                    if controller and controller.session_id:
                        raise ValueError('録画中または保存処理中は構成を変更できません。')
                    c = capture_configuration(mode, data.get('configuration'))
                    if controller and controller.settings['role'] == 'slave':
                        controller.stop_recording('pc')
                    config.setdefault('captureConfigurations', {})[mode] = c
                    save_config(config)
                else:
                    c = capture_configuration(mode, stored)
            return jsonify(status='success', configuration=c)
        except (ValueError, OSError, TypeError) as exc:
            return jsonify(status='error', message=str(exc)), 400

    @app.route('/api/capture/status')
    def capture_status():
        controller = getattr(supervisor, 'controller', None)
        return jsonify(status='success', control=controller.snapshot() if controller else None,
                       mode=supervisor.mode, configuration=getattr(supervisor, 'configuration', None),
                       save_location=supervisor.save_location)

    @app.route('/api/capture/action', methods=['POST'])
    def capture_action():
        controller = getattr(supervisor, 'controller', None)
        if not controller:
            return jsonify(status='error', message='撮影モードを起動してください。'), 409
        data = request.get_json(silent=True) or {}
        try:
            with getattr(supervisor, 'lifecycle_lock', threading.RLock()):
                controller = getattr(supervisor, 'controller', None)
                if not controller:
                    return jsonify(status='error', message='撮影モードを起動してください。'), 409
                action = data.get('action')
                if action == 'start':
                    value = controller.start_recording()
                elif action == 'stop':
                    value = controller.stop_recording()
                elif action == 'arm' and hasattr(controller, 'arm'):
                    value = controller.arm()
                elif action == 'save':
                    value = controller.update_save_settings(data.get('save_location'), data.get('save_filename'))
                    supervisor.save_location = os.path.abspath(os.path.expanduser(data['save_location'])) if not hasattr(controller, 'root') else controller.root
                else:
                    raise ValueError('不正な録画操作です。')
            return jsonify(status='success', control=value)
        except (ValueError, RuntimeError, OSError) as exc:
            return jsonify(status='error', message=str(exc), control=controller.snapshot()), 400

    @app.route('/api/bothview/settings', methods=['GET', 'POST'])
    def bothview_settings():
        try:
            if request.method == 'POST':
                controller = getattr(supervisor, 'controller', None)
                if controller and controller.session_id:
                    raise ValueError('録画中または保存処理中は設定を変更できません。')
                settings = control_settings(request.get_json(silent=True))
                if controller and controller.settings['role'] == 'slave':
                    controller.stop_recording('pc')
                config = load_config()
                config['bothViewControl'] = settings
                save_config(config)
            else:
                settings = control_settings(load_config().get('bothViewControl'))
            return jsonify(status='success', settings=settings)
        except (ValueError, OSError) as exc:
            return jsonify(status='error', message=str(exc)), 400

    @app.route('/api/bothview/status')
    def bothview_status():
        controller = getattr(supervisor, 'controller', None)
        return jsonify(status='success', control=controller.snapshot() if controller else None)

    @app.route('/api/bothview/action', methods=['POST'])
    def bothview_action():
        return capture_action()

    @app.route("/api/status")
    def status():
        with supervisor.lock:
            processes = {
                name: process.poll() is None for name, process in supervisor.processes.items()
            }
            return jsonify({"status": "success", "mode": supervisor.mode, "processes": processes})

    return app


def main():
    parser = argparse.ArgumentParser(description="BothView HTML local launcher")
    parser.add_argument("--check", action="store_true", help="Verify SDK imports without opening cameras")
    parser.add_argument("--no-browser", action="store_true", help="Start without opening the browser")
    args = parser.parse_args()
    if args.check:
        missing = check_dependencies("capture_both")
        if missing:
            print("Missing: " + ", ".join(missing))
            return 1
        for name in (*COMMON_MODULES, "metavision_hal", "vmbpy"):
            importlib.import_module(name)
        print("OpenEB / SilkyEvCam plugin path:", os.environ.get("MV_HAL_PLUGIN_PATH"))
        print("BothView HTML imports OK; cameras were not opened.")
        return 0
    if importlib.util.find_spec("flask") is None:
        print("Flaskが必要です。python -m pip install -r requirements.txt", file=sys.stderr)
        return 1
    config = load_config()
    configured = config.get("recording", {}).get("save_location", "./records")
    save_location = resolve_recording_directory(
        configured, application_directory=BASE_DIRECTORY)
    os.makedirs(save_location, exist_ok=True)
    supervisor = ProcessSupervisor(save_location)
    app = create_launcher_app(supervisor)
    try:
        # SDKのカメラ列挙が長引いても、モード起動APIを待たせない。
        http_server = make_server("127.0.0.1", LAUNCHER_PORT, app, threaded=True)
    except OSError as exc:
        supervisor.shutdown()
        print(f"起動モードサーバーを開始できません: {exc}", file=sys.stderr)
        return 1
    server = threading.Thread(target=http_server.serve_forever, daemon=True)
    server.start()
    if not args.no_browser:
        webbrowser.open(f"http://127.0.0.1:{LAUNCHER_PORT}/")
    print("モード選択画面を起動しました。CTRL+Cで終了します。")
    stop = threading.Event()
    signal.signal(signal.SIGTERM, lambda *_: stop.set())
    if hasattr(signal, 'SIGBREAK'):
        signal.signal(signal.SIGBREAK, lambda *_: stop.set())
    try:
        while not stop.wait(1):
            pass
    except KeyboardInterrupt:
        print("終了処理中...")
    finally:
        http_server.shutdown()
        supervisor.shutdown()
    return 0


if __name__ == "__main__":
    sys.exit(main())
