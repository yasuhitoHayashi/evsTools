"""Publish a shared recording manifest without competing EVS writers."""

import json
import os
import tempfile
import time

from bothviewer.core.synchronization import build_synchronization_report

EVS_ROLES = ("evs", "evs_a", "evs_b")


def write_json_atomic(path, data):
    """Readers see either a complete old document or a complete new one."""
    fd, temporary = tempfile.mkstemp(prefix=".summary-", suffix=".tmp", dir=os.path.dirname(path))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as output:
            json.dump(data, output, ensure_ascii=False, indent=2)
        os.replace(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def _read_json(path):
    try:
        with open(path, encoding="utf-8") as source:
            return json.load(source)
    except (FileNotFoundError, json.JSONDecodeError):
        return None


def finalize_session_summary(session_root, session_id, role, wait_seconds=30):
    """Only the first participating EVS writes session.json; others write their own summaries.

    The frontend stops both EVS concurrently after stopping frame acquisition.
    The bounded wait also supports application shutdown and incomplete recordings.
    The catalog can recover later per-camera summaries if a process failed to stop.
    """
    roles = [candidate for candidate in EVS_ROLES
             if os.path.isdir(os.path.join(session_root, candidate))]
    if not roles or role != roles[0]:
        return None
    frame_path = os.path.join(session_root, "frame", "frame_summary.json")
    has_frame = os.path.isfile(os.path.join(session_root, "frame", "frame_events.csv"))
    summary_paths = {candidate: os.path.join(session_root, candidate, "evs_summary.json")
                     for candidate in roles}
    if has_frame:
        summary_paths["frame"] = frame_path
    deadline = time.monotonic() + wait_seconds
    while True:
        summaries = {name: _read_json(path) for name, path in summary_paths.items()}
        missing = [name for name, summary in summaries.items() if summary is None]
        if not missing or time.monotonic() >= deadline:
            break
        time.sleep(0.1)
    if role == "evs":
        try:
            synchronization = build_synchronization_report(session_root, session_id)
        except Exception as exc:
            synchronization = {
                "generated": False, "reason": f"停止時の同期索引生成に失敗しました: {exc}",
                "recoverable": True, "source": "primary_audit_logs",
            }
    else:
        synchronization = {"generated": False, "reason": "EVS clock configuration is recorded per source; physical alignment is unverified"}
    evs_sources = {name: summary for name, summary in summaries.items()
                   if name in EVS_ROLES and summary is not None}
    frame = summaries.get("frame")
    data = {
        "schema_version": 2, "session_id": session_id,
        "frame": frame, "evs": evs_sources.get("evs"), "evs_sources": evs_sources,
        "synchronization": synchronization,
        "evs_clock_configuration": {name: summary.get("clock_synchronization", {}) for name, summary in evs_sources.items()},
        "physical_clock_sync_verified": False,
        "camera_combination": ("both_evs" if len(roles) > 1 else "both") if has_frame
                              else ("evs_dual" if len(roles) > 1 else "evs_single"),
        "finalized": not missing, "missing_summaries": missing,
    }
    if "evs" in roles and "evs_b" in roles:
        data["additional_evs_synchronization"] = {
            "role": "evs_b", "clocks_synchronized": False,
            "absolute_sync_verified": False, "playback_alignment": "host_time_estimate",
        }
    write_json_atomic(os.path.join(session_root, "session.json"), data)
    return data
