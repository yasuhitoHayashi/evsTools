from pathlib import Path
import os
import runpy
import sys

import evstools_windows_runtime as runtime

root = Path(__file__).resolve().parents[1]
os.environ['EVSTOOLS_WINDOWS_RUNTIME'] = '1'
runtime.configure(root)
sys.path.insert(0, str(root/'bothView_HTML'))
action = sys.argv[1] if len(sys.argv)>1 else 'start'
if action == 'check':
    result = runtime.check(root, cameras='--cameras' in sys.argv[2:])
    # SDKs can be absent for initial setup; the report identifies individual features.
    raise SystemExit(0 if all(result['modules'][name]['ok'] for name in ['numpy','cv2','h5py','flask','yaml']) else 1)
if action != 'start':
    raise SystemExit('Unknown operation: '+action)
os.chdir(root/'bothView_HTML')
sys.argv = [str(root/'bothView_HTML/launcher.py'), *sys.argv[2:]]
runpy.run_path(sys.argv[0], run_name='__main__')
