"""Local, read-only comparison of explicitly selected session directories."""
import os
import platform
import subprocess
from flask import jsonify, request
from bothviewer.core.sync_comparison import compare_recordings


def choose_directory():
    if platform.system() == 'Darwin':
        args=['osascript', '-e', 'POSIX path of (choose folder with prompt "比較するセッションフォルダーを選択")']
    elif platform.system() == 'Windows':
        ps=os.path.join(os.environ.get('SystemRoot', r'C:\Windows'), 'System32', 'WindowsPowerShell', 'v1.0', 'powershell.exe')
        args=[ps, '-NoProfile', '-STA', '-Command',
              "Add-Type -AssemblyName System.Windows.Forms;$d=New-Object System.Windows.Forms.FolderBrowserDialog;"
              "$d.Description='Select recorded session folder (frame + evs)';"
              "if($d.ShowDialog() -eq 'OK'){[Console]::OutputEncoding=[Text.Encoding]::UTF8;[Console]::Write($d.SelectedPath)}"]
    else:
        raise ValueError('この環境ではパスを直接入力してください。')
    result=subprocess.run(args, capture_output=True, encoding='utf-8', check=False)
    return result.stdout.strip() if result.returncode == 0 else ''


def register_sync_comparison(app):
    def local_request():
        # No CORS-based access to arbitrary local recording directories.
        origin=request.headers.get('Origin')
        if origin and origin.rstrip('/') != request.host_url.rstrip('/'):
            return jsonify(status='error', message='アプリ内の同期検証画面から実行してください。'), 403
        if request.remote_addr not in (None, '127.0.0.1', '::1'):
            return jsonify(status='error', message='このPCで実行してください。'), 403
        return None

    @app.route('/api/sync-comparison/folder', methods=['POST'])
    def sync_comparison_folder():
        rejection=local_request()
        if rejection:return rejection
        try:
            path=choose_directory()
            return jsonify(status='success' if path else 'cancelled', path=path)
        except (ValueError, OSError) as exc:
            return jsonify(status='error', message=str(exc)), 400

    @app.route('/api/sync-comparison', methods=['POST'])
    def sync_comparison():
        rejection=local_request()
        if rejection:return rejection
        try:
            report=compare_recordings(request.get_json(silent=True))
            return jsonify(status='success', report=report)
        except FileNotFoundError as exc:
            return jsonify(status='error', message='記録ファイルが見つかりません: '+str(exc.filename)), 404
        except (ValueError, TypeError, OSError) as exc:
            return jsonify(status='error', message=str(exc)), 400
