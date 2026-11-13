"""Restore only declared build assets from a SHA256-verified local release ZIP."""
import argparse
import hashlib
import json
from pathlib import Path, PurePosixPath
import shutil
import tempfile
import zipfile


def digest(path):
    h=hashlib.sha256()
    with Path(path).open('rb') as f:
        for b in iter(lambda:f.read(1024*1024),b''):h.update(b)
    return h.hexdigest()


def restore(root,archive):
    root=Path(root).resolve();archive=Path(archive)
    manifest=json.loads((root/'distribution-assets.json').read_text())
    checksum=digest(archive)
    matches=[v for v in manifest['bundles'] if v['sha256']==checksum]
    if len(matches)!=1:raise ValueError('Unknown release ZIP / checksum mismatch; no files changed')
    bundle=matches[0]
    assets=bundle['assets']
    allowed=('windows/vendor/','windows/wheels/','environment/wheels/')
    for name in assets:
        path=PurePosixPath(name)
        if (path.is_absolute() or '..' in path.parts or '\\' in name or ':' in name
                or not (name.startswith(allowed) or name=='.openeb-local/tools/bin/micromamba')):
            raise ValueError('Unexpected asset path: '+name)
        destination=root.joinpath(*path.parts)
        if not destination.resolve().is_relative_to(root):raise ValueError('Asset path escapes repository')
        if destination.exists() and digest(destination)!=assets[name]:
            raise ValueError('Existing asset differs: '+name+'; no files changed')
    with zipfile.ZipFile(archive) as z, tempfile.TemporaryDirectory(prefix='evstools-assets-') as temp:
        if z.testzip() is not None:raise ValueError('Corrupt ZIP')
        # Verify every selected payload before installing any asset.
        for name,expected in assets.items():
            info=z.getinfo(bundle['prefix']+name)
            if info.file_size>150*1024*1024:raise ValueError('Asset too large: '+name)
            output=Path(temp)/name;output.parent.mkdir(parents=True,exist_ok=True)
            with z.open(info) as src,output.open('wb') as dst:shutil.copyfileobj(src,dst)
            if digest(output)!=expected:raise ValueError('Asset checksum mismatch: '+name)
        for name in assets:
            dest=root/name
            if not dest.exists():
                dest.parent.mkdir(parents=True,exist_ok=True);shutil.copy2(Path(temp)/name,dest)
            if name=='.openeb-local/tools/bin/micromamba':dest.chmod(dest.stat().st_mode|0o111)
    print('Verified/restored',len(assets),'assets for',bundle['platform'],'; app settings and recordings unchanged.')


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('archive',type=Path);p.add_argument('--root',type=Path,default=Path(__file__).resolve().parents[1]);a=p.parse_args()
    restore(a.root,a.archive)
