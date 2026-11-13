"""Inspect Git's index for local data, unexpected binaries, and common secret formats."""
import json
from pathlib import Path
import re
import subprocess


def check(root):
    root=Path(root).resolve()
    files=subprocess.check_output(['git','-C',str(root),'ls-files','-z']).decode().split('\0')
    files=[n for n in files if n]
    banned=('.openeb-local/','.windows-local/','.bothview-local/','.bothview-html-local/',
            '.migration/','dist/','openeb/','BothView_V5_3/','SilkyEvCam_plugin_Source_for_MV500/',
            'bothView_HTML/records/','bothView_HTML/recordings/','records/','recordings/')
    patterns=[re.compile(rb'-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----'),
              re.compile(rb'\bgh[pousr]_[A-Za-z0-9]{30,}\b'),
              re.compile(rb'\bAKIA[A-Z0-9]{16}\b')]
    issues=[];total=0
    for name in files:
        if (name.startswith(banned) or name=='bothView_HTML/config.yaml'
                or name=='environment/other-project-consumers.json'
                or Path(name).suffix.lower() in {'.raw','.pgm','.whl','.zip','.ckpt','.key','.pem'}
                or Path(name).name in {'.env','credentials.json'}):
            issues.append(dict(path=name,reason='local data / distribution asset / credential file'))
        # Read staged bytes, not a potentially different working copy.
        data=subprocess.check_output(['git','-C',str(root),'show',':'+name])
        total+=len(data)
        if len(data)>5*1024*1024:issues.append(dict(path=name,reason='unexpected large file'))
        if any(p.search(data) for p in patterns):issues.append(dict(path=name,reason='possible secret format'))
        if any(b'/Users/'+n+b'/' in data for n in [b'yasu',b'teshima']):
            issues.append(dict(path=name,reason='machine-specific home path'))
    report=dict(files=len(files),bytes=total,issues=issues)
    print(json.dumps(report,ensure_ascii=False,indent=2))
    return not issues and bool(files)


if __name__=='__main__':
    raise SystemExit(0 if check(Path(__file__).resolve().parents[1]) else 1)
