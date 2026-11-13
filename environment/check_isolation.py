"""Check actual native imports, linked libraries and MP4 encoding, without cameras."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import ctypes
import importlib
import json
import os
import subprocess
import sys
import tempfile

root = Path(__file__).resolve().parent.parent
local = root/'.openeb-local'
prefix = local/'env'
assert Path(sys.prefix).resolve() == prefix.resolve(), sys.prefix
modules = ['numpy', 'cv2', 'flask', 'h5py', 'yaml', 'vmbpy', 'ffmpeg',
           'metavision_hal', 'metavision_sdk_base', 'metavision_sdk_core',
           'metavision_sdk_stream', 'metavision_sdk_ui', 'metavision_core.event_io']
origins = {}
for name in modules:
    module = importlib.import_module(name)
    path = Path(module.__file__).resolve()
    assert path.is_relative_to(root), (name, str(path))
    origins[name] = str(path)
for path in sys.path:
    assert not path or Path(path).resolve().is_relative_to(root), path

# Inspect the images actually loaded into this process, including transitive
# dependencies such as OpenCV -> FFmpeg and the Vimba frameworks.
dyld = ctypes.CDLL(None)
dyld._dyld_image_count.restype = ctypes.c_uint32
dyld._dyld_get_image_name.argtypes = [ctypes.c_uint32]
dyld._dyld_get_image_name.restype = ctypes.c_char_p
images = [dyld._dyld_get_image_name(i).decode() for i in range(dyld._dyld_image_count())]
allowed = (str(root)+'/', '/System/', '/usr/lib/', '/Library/Apple/System/',
           '/Library/Frameworks/VmbC.framework/',
           '/Library/Frameworks/VmbImageTransform.framework/')
unexpected = [path for path in images if not path.startswith(allowed)]
assert not unexpected, 'External libraries loaded: '+repr(unexpected)

magic = {b'\xcf\xfa\xed\xfe', b'\xce\xfa\xed\xfe', b'\xca\xfe\xba\xbe', b'\xca\xfe\xba\xbf'}
paths = set()
for directory in [prefix/'lib', prefix/'bin', local/'build/lib',
                  local/'build/py3', local/'build/bin']:
    for path in directory.rglob('*'):
        if not path.is_file() or path.is_symlink():
            continue
        if path.suffix not in {'.so', '.dylib'} and path.parent != directory:
            continue
        with path.open('rb') as source:
            if source.read(4) in magic:
                paths.add(str(path))
forbidden = ['/opt/homebrew/', '/usr/local/',
             str(Path.home()/'.pyenv')+'/', str(root.parent/'openeb')+'/']
batches = [sorted(paths)[i:i+30] for i in range(0, len(paths), 30)]
def inspect(batch):
    result = subprocess.run(['/usr/bin/otool', '-L', '-l', *batch],
                            check=True, capture_output=True, text=True)
    # Only dependency and LC_RPATH paths are relevant. Source debug strings
    # and build metadata are deliberately not treated as runtime dependencies.
    return [line.strip() for line in result.stdout.splitlines()
            if ('compatibility version' in line or line.strip().startswith('path '))
            and any(value in line for value in forbidden)]
with ThreadPoolExecutor(max_workers=4) as workers:
    invalid = [line for result in workers.map(inspect, batches) for line in result]
assert not invalid, 'Forbidden link paths: '+repr(invalid)

with tempfile.TemporaryDirectory(dir=local/'cache', prefix='encode-check-') as temp:
    video = Path(temp)/'test.mp4'
    subprocess.run([str(prefix/'bin/ffmpeg'), '-v', 'error', '-f', 'lavfi',
                    '-i', 'color=c=gray:s=64x48:r=10', '-frames:v', '3',
                    '-c:v', 'libx264', '-pix_fmt', 'yuv420p', str(video)], check=True)
    result = subprocess.run([str(prefix/'bin/ffprobe'), '-v', 'error',
                             '-count_frames', '-show_entries',
                             'stream=codec_name,width,height,nb_read_frames',
                             '-of', 'json', str(video)], capture_output=True,
                            text=True, check=True)
    stream = json.loads(result.stdout)['streams'][0]
    assert stream['codec_name'] == 'h264' and stream['nb_read_frames'] == '3', stream

report = dict(isolated=True, python=sys.executable, module_origins=origins,
              loaded_library_count=len(images), inspected_native_files=len(paths),
              forbidden_link_paths=invalid, mp4_encoding=stream,
              allowed_external_libraries=[path for path in images
                                          if not path.startswith(str(root)+'/')])
destination = local/'logs/isolation-latest.json'
destination.write_text(json.dumps(report, indent=2)+'\n')
print(f'Isolation OK: {len(paths)} native files, {len(images)} loaded libraries; H.264 encoding OK.')
print('Report:', destination)
