"""Configure only this process and its children; never write system settings."""
from pathlib import Path
import importlib
import json
import os
import platform
import sys

ROOT = Path(__file__).resolve().parents[1]
DLL_HANDLES = []
CONFIGURED = False


def load_settings(root=ROOT):
    path = root / '.windows-local/settings.json'
    if not path.is_file():
        raise RuntimeError('初回セットアップを実行してください: Setup-Windows.cmd')
    values = json.loads(path.read_text(encoding='utf-8-sig'))
    for key in ('pythonPaths', 'dllPaths', 'pluginPaths', 'ctiPaths'):
        if not isinstance(values.get(key, []), list) or any(not isinstance(v, str) for v in values.get(key, [])):
            raise ValueError(f'{key} はフォルダの一覧で指定してください。')
    for key in ('sdkRoot', 'vimbaRoot', 'vmbpyWheel'):
        if not isinstance(values.get(key, ''), str):
            raise ValueError(f'{key} はパスで指定してください。')
    return values


def unique_directories(paths):
    result = []
    seen = set()
    for path in paths:
        if not path:
            continue
        path = Path(path).expanduser().resolve()
        key = str(path).casefold()
        if path.is_dir() and key not in seen:
            seen.add(key)
            result.append(path)
    return result


def discover_layout(settings, root=ROOT):
    sdk = Path(settings['sdkRoot']) if settings.get('sdkRoot') else None
    vimba = Path(settings['vimbaRoot']) if settings.get('vimbaRoot') else None
    python_paths = list(settings.get('pythonPaths', []))
    dll_paths = list(settings.get('dllPaths', []))
    plugins = list(settings.get('pluginPaths', []))
    cti = list(settings.get('ctiPaths', []))
    if sdk:
        python_paths += [sdk/'lib/python3/site-packages', sdk/'lib/python3.11/site-packages',
                         sdk/'build/py3/Release', sdk/'build/py3', sdk/'py3/Release', sdk/'py3']
        python_paths += [sdk/'sdk/modules'/name/'python/pypkg' for name in ('base', 'core', 'stream')]
        dll_paths += [sdk/'bin', sdk/'lib', sdk/'third_party/bin', sdk/'build/bin/Release',
                      sdk/'build/lib/Release', sdk/'build/bin', sdk/'build/lib',
                      sdk/'bin/Release', sdk/'lib/Release', sdk/'build/3rdparty/lib/Release']
        plugins += [sdk/'lib/metavision/hal/plugins', sdk/'lib/metavision/hal/plugins/Release',
                    sdk/'build/lib/metavision/hal/plugins', sdk/'build/lib/metavision/hal/plugins/Release']
    # Dependencies built privately with vcpkg are loaded only from this project's prefix.
    dll_paths += [root/'.windows-local/vcpkg/installed/x64-windows/bin',
                  root/'.windows-local/openeb-build/third_party/bin']
    if vimba:
        for folder in [vimba/'bin', vimba/'api', vimba/'cti', vimba/'TransportLayers']:
            if folder.is_dir():
                dll_paths += [p.parent for p in folder.rglob('*.dll')]
                cti += [p.parent for p in folder.rglob('*.cti')]
    plugin_dirs = unique_directories(plugins)
    # The camera plugin's companion hardware layer DLL lives in the plugin directory.
    dll_paths += plugin_dirs
    return dict(python=unique_directories(python_paths), dll=unique_directories(dll_paths),
                plugins=plugin_dirs, cti=unique_directories(cti),
                hdf=unique_directories([sdk/'lib/hdf5/plugin'] if sdk else []))


def configure(root=ROOT):
    global CONFIGURED
    if CONFIGURED or sys.platform != 'win32':
        return
    if platform.machine().lower() not in ('amd64', 'x86_64') or sys.maxsize <= 2**32:
        raise RuntimeError('この配布物はWindows x64版Python用です。')
    settings = load_settings(root)
    layout = discover_layout(settings, root)
    os.environ['PYTHONNOUSERSITE'] = '1'
    for path in reversed(layout['python']):
        if str(path) not in sys.path:
            sys.path.insert(0, str(path))
    # Preserve handles for the entire process lifetime (Python 3.8+ DLL loading).
    for path in unique_directories([Path(sys.base_prefix), Path(sys.base_prefix)/'DLLs', *layout['dll']]):
        DLL_HANDLES.append(os.add_dll_directory(str(path)))
    win = Path(os.environ.get('SystemRoot', r'C:\Windows'))
    path_dirs = unique_directories([Path(sys.executable).parent, sys.base_prefix, *layout['dll'],
                                    win/'System32', win, win/'System32/Wbem', win/'System32/WindowsPowerShell/v1.0'])
    os.environ['PATH'] = os.pathsep.join(map(str, path_dirs))
    os.environ['PYTHONPATH'] = os.pathsep.join(map(str, [root/'bothView_HTML', *layout['python']]))
    for variable, key in [('MV_HAL_PLUGIN_PATH', 'plugins'), ('HDF5_PLUGIN_PATH', 'hdf'),
                          ('GENICAM_GENTL64_PATH', 'cti')]:
        os.environ[variable] = os.pathsep.join(map(str, layout[key]))
    for variable in ('PYTHONHOME', 'PYTHONUSERBASE', 'GENICAM_GENTL32_PATH', 'OPENEB_ROOT', 'METAVISION_SDK_DIR'):
        os.environ.pop(variable, None)
    if settings.get('vimbaRoot'):
        os.environ['VIMBA_X_HOME'] = settings['vimbaRoot']
    else:
        os.environ.pop('VIMBA_X_HOME', None)
    os.environ['EVSTOOLS_WINDOWS_RUNTIME'] = '1'
    CONFIGURED = True


def check(root=ROOT, cameras=False):
    configure(root)
    report = dict(platform=platform.platform(), python=sys.version, executable=sys.executable,
                  sdk_settings=load_settings(root), modules={}, camera_scan_requested=cameras)
    for name in ['numpy', 'cv2', 'h5py', 'flask', 'yaml', 'metavision_hal',
                 'metavision_core.event_io', 'metavision_sdk_base', 'metavision_sdk_core',
                 'metavision_sdk_stream', 'vmbpy']:
        try:
            module = importlib.import_module(name)
            report['modules'][name] = dict(ok=True, path=str(getattr(module, '__file__', '')))
        except Exception as exc:
            report['modules'][name] = dict(ok=False, error=str(exc))
    try:
        from bothviewer.core.video_export import ffmpeg_path
        report['ffmpeg'] = dict(ok=True, path=ffmpeg_path())
    except Exception as exc:
        report['ffmpeg'] = dict(ok=False, error=str(exc))
    if cameras:
        for name in ['evs', 'frame']:
            try:
                if name == 'evs':
                    from metavision_hal import DeviceDiscovery
                    ids = [str(c) for c in DeviceDiscovery.list()]
                else:
                    from vmbpy import VmbSystem
                    with VmbSystem.get_instance() as vmb:
                        ids = [c.get_id() for c in vmb.get_all_cameras()]
                report[name+'_cameras'] = dict(ids=ids)
            except Exception as exc:
                report[name+'_cameras'] = dict(error=str(exc))
    logs = root/'.windows-local/logs'
    logs.mkdir(parents=True, exist_ok=True)
    (logs/'check-latest.json').write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
    for name, result in report['modules'].items():
        print(('OK  ' if result['ok'] else '未準備  ')+name+(': '+result['error'] if not result['ok'] else ''), flush=True)
    if cameras:
        for name, label in [('evs', 'EVS'), ('frame', 'フレーム')]:
            scan = report[name+'_cameras']
            if 'error' in scan:
                print(f'{label}カメラの検出: '+scan['error'], flush=True)
            elif scan['ids']:
                print(f'{label}カメラ: '+', '.join(scan['ids']), flush=True)
            else:
                print(f'{label}カメラ: 未検出（接続・USBドライバーを確認）', flush=True)
    print('検証記録: '+str(logs/'check-latest.json'), flush=True)
    return report
