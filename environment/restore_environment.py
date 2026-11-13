"""Restore the pinned native packages, using verified local archives if present."""
from pathlib import Path
import hashlib
import os
import subprocess
from urllib.parse import unquote

root = Path(__file__).resolve().parent.parent
local = root / '.openeb-local'
env = dict(os.environ)
env.update(MAMBA_ROOT_PREFIX=str(local/'mamba'),
           CONDA_PKGS_DIRS=str(local/'pkgs'), XDG_CACHE_HOME=str(local/'cache'))
if not (local/'tools/bin/micromamba').is_file():
    raise RuntimeError('Mac用配布アセットがありません。READMEのrestore_assets.py手順を先に実行してください。')
prefix = local/'env'
(prefix/'conda-meta').mkdir(parents=True, exist_ok=True)
(prefix/'conda-meta/history').touch(exist_ok=True)
lock = root/'environment/openeb-osx-arm64.lock.txt'
entries = [line.strip() for line in lock.read_text().splitlines()
           if line.strip() and not line.startswith(('#', '@'))]
offline = ['@EXPLICIT']
for entry in entries:
    url, checksum = entry.rsplit('#', 1)
    archive = local/'cache/https'/unquote(url.removeprefix('https://'))
    if not archive.is_file():
        break
    if hashlib.md5(archive.read_bytes()).hexdigest() != checksum:
        raise RuntimeError(f'Cached package checksum mismatch: {archive.name}')
    offline.append(archive.as_uri()+'#'+checksum)
else:
    lock = local/'cache/restore-explicit.txt'
    lock.parent.mkdir(parents=True, exist_ok=True)
    lock.write_text('\n'.join(offline)+'\n')
command = [str(local/'tools/bin/micromamba'), '--no-rc', 'install', '-y',
           '-p', str(prefix), '--file', str(lock)]
if len(offline) == len(entries)+1:
    command.append('--offline')
subprocess.run(command, env=env, check=True)
# Explicit locks are linked in file order. Refresh this cache after all
# libraries have been installed, so its post-link script sees every loader.
subprocess.run([str(prefix/'bin/gdk-pixbuf-query-loaders'), '--update-cache'], env=env, check=True)
