"""Restore the pinned, locally patched SDK without changing an existing checkout."""
import argparse
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import tempfile


def prepare(root):
    root=Path(root).resolve()
    manifest=json.loads((root/'vendor/openeb/source.json').read_text())
    patch=root/'vendor/openeb/evstools.patch'
    if hashlib.sha256(patch.read_bytes()).hexdigest()!=manifest['patch_sha256']:
        raise ValueError('OpenEB patch checksum mismatch')
    target=root/'openeb'
    def verify(path):
        head=subprocess.check_output(['git','-C',str(path),'rev-parse','HEAD'],text=True).strip()
        if head!=manifest['commit']:raise ValueError('Existing OpenEB revision differs; nothing was overwritten')
        for name,digest in manifest['patched_files'].items():
            p=path/name
            if not p.is_file() or hashlib.sha256(p.read_bytes()).hexdigest()!=digest:
                raise ValueError('OpenEB local patch differs: '+name+'; nothing was overwritten')
        for name,commit in manifest['submodules'].items():
            actual=subprocess.check_output(['git','-C',str(path/name),'rev-parse','HEAD'],text=True).strip()
            if actual!=commit:raise ValueError('OpenEB submodule revision differs: '+name)
    if target.exists():
        verify(target);print('Existing patched OpenEB verified; no files changed.');return
    local=root/'.openeb-local';local.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='source-prepare-',dir=local) as tmp:
        source=Path(tmp)/'openeb'
        subprocess.run(['git','clone','--no-checkout',manifest['upstream'],str(source)],check=True)
        subprocess.run(['git','-C',str(source),'checkout','--detach',manifest['commit']],check=True)
        subprocess.run(['git','-C',str(source),'submodule','update','--init','--recursive'],check=True)
        subprocess.run(['git','-C',str(source),'apply','--check',str(patch)],check=True)
        subprocess.run(['git','-C',str(source),'apply',str(patch)],check=True)
        verify(source)
        shutil.move(str(source),str(target))
    print('Pinned, patched OpenEB prepared:',target)


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--root',type=Path,default=Path(__file__).resolve().parents[1])
    prepare(p.parse_args().root)
