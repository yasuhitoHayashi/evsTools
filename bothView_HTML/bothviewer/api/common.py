"""Shared Flask API helpers."""

from flask import jsonify, request


def register_focus_preview(app, get_streamer):
    @app.route("/set_focus_preview", methods=["POST"])
    def set_focus_preview():
        streamer = get_streamer()
        if streamer is None:
            return jsonify({"status": "error", "message": "カメラを初期化していません。"}), 503
        data = request.get_json(silent=True) or {}
        try:
            preview = streamer.preview.set_focus(data.get("active"), data.get("lease_id"))
        except ValueError as exc:
            return jsonify({"status": "error", "message": str(exc)}), 400
        return jsonify({"status": "success", "preview": preview})


def add_cors_headers(response):
    response.headers.add("Access-Control-Allow-Origin", "*")
    response.headers.add("Access-Control-Allow-Headers", "Content-Type,Authorization")
    response.headers.add("Access-Control-Allow-Methods", "GET,PUT,POST,DELETE,OPTIONS")
    return response
