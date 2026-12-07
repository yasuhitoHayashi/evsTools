"""Video export routes installed only in the offline review service."""
from flask import jsonify, request, send_file
from bothviewer.core.video_export import VideoExportManager, source_info


def register_video_exports(app, save_location):
    def root():
        return save_location() if callable(save_location) else save_location

    def current_manager():
        manager = app.extensions.get("video_exports")
        if manager is None or manager.save_location != root():
            manager = VideoExportManager(root())
            app.extensions["video_exports"] = manager
        return manager

    def failure(exc):
        code = 404 if isinstance(exc, FileNotFoundError) else 409 if isinstance(exc, RuntimeError) else 400
        return jsonify(status="error", message=str(exc)), code

    @app.route("/recordings/<session_id>/exports", methods=["GET", "POST"])
    def exports(session_id):
        try:
            if request.method == "POST":
                return jsonify(status="success", job=current_manager().start(session_id, request.get_json(silent=True)))
            return jsonify(status="success", source=source_info(root(), session_id),
                           exports=current_manager().completed(session_id), active_job=current_manager().active())
        except Exception as exc:
            return failure(exc)

    @app.route("/exports/<job_id>")
    def export_status(job_id):
        try:
            return jsonify(status="success", job=current_manager().snapshot(job_id))
        except Exception as exc:
            return failure(exc)

    @app.route("/exports/<job_id>/cancel", methods=["POST"])
    def cancel_export(job_id):
        try:
            return jsonify(status="success", job=current_manager().cancel(job_id))
        except Exception as exc:
            return failure(exc)

    @app.route("/recordings/<session_id>/exports/<filename>")
    def download_export(session_id, filename):
        try:
            return send_file(current_manager().download_path(session_id, filename), mimetype="video/mp4",
                             as_attachment=True, download_name=filename, conditional=True)
        except Exception as exc:
            return failure(exc)
