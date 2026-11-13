"""bothViewer application package."""
import os
from pathlib import Path
import sys

# Every child service must register its own DLL directories before SDK imports.
if sys.platform == 'win32' and os.environ.get('EVSTOOLS_WINDOWS_RUNTIME') == '1':
    sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'windows'))
    import evstools_windows_runtime
    evstools_windows_runtime.configure()
