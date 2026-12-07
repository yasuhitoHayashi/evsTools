"""Select an existing playback directory without changing acquisition settings."""
import os
from flask import jsonify, request


def register_playback_directory(app, default_root):
    selected = {"path": None}

    def root():
        return selected["path"] or (default_root() if callable(default_root) else default_root)

    @app.after_request
    def prevent_stale_playback_cache(response):
        if request.path.startswith("/recordings"):
            response.headers["Cache-Control"] = "no-store"
        return response

    @app.route("/playback-directory", methods=["GET", "POST"])
    def playback_directory():
        if request.method == "GET":
            return jsonify(status="success", path=root())
        manager = app.extensions.get("video_exports")
        if manager and manager.active():
            return jsonify(status="error", message="動画出力が終わってから再生フォルダーを変更してください。"), 409
        data = request.get_json(silent=True) or {}
        path = data.get("path")
        if not isinstance(path, str) or not path.strip():
            return jsonify(status="error", message="再生フォルダーを入力してください。"), 400
        path = os.path.realpath(os.path.abspath(os.path.expanduser(path.strip())))
        if not os.path.isdir(path):
            return jsonify(status="error", message="指定したフォルダーが見つかりません。"), 400
        session_id = None
        if os.path.isfile(os.path.join(path, "session.json")) or os.path.isdir(os.path.join(path, "frame")):
            session_id = os.path.basename(path)
            path = os.path.dirname(path)
        selected["path"] = path
        return jsonify(status="success", path=path, session_id=session_id)

    return root
