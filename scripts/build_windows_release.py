"""Build the Windows handoff ZIP; exclude local settings, data and Mac binaries."""
from pathlib import Path
import argparse
import hashlib
import json
import zipfile

APP_FILES = ('README.md','LICENSE','requirements.txt','config.example.yaml','launcher.py',
             'dataServer.py','evsStreamer.py','frameStreamer.py','modeSelector.html','bothViewer.html',
             'evsViewer.html','evsDataViewer.html','captureViewer.html','bothPairReview.html','syncComparison.html','SYNC_COMPARISON.md')
ROOT_FILES = ('Setup-Windows.cmd','evsTools.cmd','Check-Windows.cmd','Configure-SDKs.cmd',
              'Build-OpenEB.cmd','Install-Vimba-Windows.cmd','Collect-Windows-Logs.cmd','README-Windows.html','WINDOWS_SETUP.md','CAMERA_CONFIGURATIONS.txt')


def build_release(root, output):
    entries = {}
    def add(path):
        if not path.is_file() or path.is_symlink() or not path.resolve().is_relative_to(root.resolve()):
            raise ValueError('Expected an in-project regular file: '+str(path))
        entries[path.relative_to(root).as_posix()] = path.read_bytes()
    for name in ROOT_FILES: add(root/name)
    for name in APP_FILES: add(root/'bothView_HTML'/name)
    for folder, suffixes in [('bothView_HTML/bothviewer',{'.py'}),('bothView_HTML/static',{'.js','.css'}),
                             ('bothView_HTML/tests',{'.py','.js'}),('scripts',{'.py'}),
                             ('windows',{'.py','.ps1','.cmake','.json','.txt','.in','.whl','.zip'})]:
        for p in sorted((root/folder).rglob('*')):
            if '__pycache__' in p.parts or p.name=='settings.json': continue
            if p.is_file() and (p.suffix in suffixes or p.name.startswith('uv-LICENSE-')): add(p)
    entries['bothView_HTML/config.yaml'] = entries['bothView_HTML/config.example.yaml']
    guide = entries['CAMERA_CONFIGURATIONS.txt'].decode('utf-8').replace('接続中のSilkyEvCam 00011038で', 'Mac上のSilkyEvCam実機で')
    entries['CAMERA_CONFIGURATIONS.txt'] = ('この文書の実機検証記述はMacでの結果です。Windowsの検証範囲はWINDOWS_SETUP.mdを参照。\n\n' + guide).encode('utf-8')
    entries['MANIFEST.json']=(json.dumps(dict(version='2026.11.13.8',target='Windows 11 x64',
        status='Windows hardware and native build validation pending',
        includes=['application','Windows wheels','uv','patched OpenEB source','vcpkg source','private MinGit','automatic prerequisites setup'],
        excludes=['recordings','local camera IDs','Mac SDK binaries','installed vendor SDKs','drivers'],
        sha256={k:hashlib.sha256(v).hexdigest() for k,v in sorted(entries.items())}),ensure_ascii=False,indent=2)+'\n').encode()
    output.parent.mkdir(parents=True,exist_ok=True)
    with zipfile.ZipFile(output,'x',compression=zipfile.ZIP_DEFLATED) as dest:
        for name,data in sorted(entries.items()):
            info=zipfile.ZipInfo('evsTools-Windows/'+name,(2026,11,13,0,0,0))
            info.compress_type=zipfile.ZIP_DEFLATED;info.external_attr=0o100644<<16
            dest.writestr(info,data)
    digest=hashlib.sha256(output.read_bytes()).hexdigest()
    output.with_suffix('.zip.sha256').write_text(digest+'  '+output.name+'\n',encoding='utf-8')
    return len(entries),digest


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--root',type=Path,default=Path(__file__).resolve().parents[1])
    p.add_argument('--output',type=Path,required=True)
    args=p.parse_args();count,digest=build_release(args.root.resolve(),args.output.resolve())
    print(f'{args.output}: {count} files; SHA256 {digest}')
