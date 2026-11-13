"""Build and cache the frame-to-EVS trigger synchronization audit.

The camera audit files are the source of truth.  The synchronization index is a
derived cache and can therefore be reconstructed after an interrupted stop.
"""

from __future__ import annotations

import csv
import json
import os
import tempfile


SYNCHRONIZATION_FIELDS = (
    "session_id", "sync_index", "match_status", "frame_sequence",
    "frame_stream_epoch", "camera_frame_id", "frame_status", "frame_filename",
    "frame_host_utc_ns", "trigger_stream_epoch", "trigger_index",
    "evs_timestamp_us", "trigger_polarity", "trigger_channel_id",
    "trigger_host_decode_utc_ns", "host_time_difference_ms",
    "match_confidence", "timing_residual_us", "camera_timestamp_ticks", "missing_frame_count",
)
INDEX_FILENAME = "synchronization.jsonl"
SUMMARY_FILENAME = "synchronization_summary.json"
LEGACY_CSV_FILENAME = "synchronization.csv"
ALGORITHM_VERSION = 3


def trigger_host_estimates(triggers):
    """Spread a decoded batch using sensor intervals, not its shared arrival time.

    The last edge still has unknown transport/decoding latency. These estimates
    propose a cycle offset; they never prove an absolute exposure time.
    """
    result = []
    batch = []
    previous_key = None
    previous_stamp = None

    def flush():
        if not batch:
            return
        last_stamp = _integer(batch[-1].get("evs_timestamp_us"))
        for trigger in batch:
            age_ns = (last_stamp - _integer(trigger.get("evs_timestamp_us"))) * 1000
            result.append({
                "monotonic_ns": max(0, _integer(trigger.get("host_decode_monotonic_ns")) - age_ns)
                    if trigger.get("host_decode_monotonic_ns") else 0,
                "utc_ns": max(0, _integer(trigger.get("host_decode_utc_ns")) - age_ns)
                    if trigger.get("host_decode_utc_ns") else 0,
                "batch_size": len(batch),
            })

    for trigger in triggers:
        stamp = _integer(trigger.get("evs_timestamp_us"), -1)
        key = (trigger.get("stream_epoch", "0"), trigger.get("channel_id", "0"),
               trigger.get("host_decode_monotonic_ns") or trigger.get("host_decode_utc_ns"))
        if key != previous_key or (previous_stamp is not None and stamp <= previous_stamp):
            flush()
            batch = []
        batch.append(trigger)
        previous_key, previous_stamp = key, stamp
    flush()
    return result


def _paths(session_root):
    return {
        "frames": os.path.join(session_root, "frame", "frame_events.csv"),
        "triggers": os.path.join(session_root, "evs", "triggers.csv"),
        "saved": os.path.join(session_root, "frame", "saved_frames.csv"),
        "settings": os.path.join(session_root, "frame", "camera_settings.json"),
    }


def _source_fingerprint(paths):
    fingerprint = {}
    for name, path in paths.items():
        try:
            stat = os.stat(path)
        except OSError:
            continue
        fingerprint[name] = {"size": stat.st_size, "mtime_ns": stat.st_mtime_ns}
    return fingerprint


def _read_csv(path):
    with open(path, newline="", encoding="utf-8") as source:
        return list(csv.DictReader(source))


def _integer(value, default=0):
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def _empty_row(session_id, output_index, status):
    row = {field: "" for field in SYNCHRONIZATION_FIELDS}
    row.update({
        "session_id": session_id,
        "sync_index": output_index,
        "match_status": status,
    })
    return row


def _reference_polarity(settings_path):
    try:
        with open(settings_path, encoding="utf-8") as source:
            settings = json.load(source)
    except (OSError, ValueError):
        return 1
    external_trigger = settings.get("external_trigger")
    if not isinstance(external_trigger, dict):
        external_trigger = {}
    output_inverter = settings.get(
        "LineInverter", external_trigger.get("output_inverter"))
    return 0 if output_inverter is True else 1


def build_synchronization_records(session_root, session_id):
    """Associate exposure markers conservatively; never equate USB arrival with exposure.

    Frame camera ticks and EVS microseconds are separate clocks. A unique host
    arrival anchor, adjusted for batch age, only proposes the absolute offset. Subsequent matches require
    camera-clock intervals to agree, allowing missing triggers without shifting
    every later frame. The initial cycle offset remains explicitly unverified.
    """
    from bisect import bisect_left
    from statistics import median

    paths = _paths(session_root)
    if not os.path.isfile(paths["frames"]) or not os.path.isfile(paths["triggers"]):
        return ({"generated": False, "reason": "frame_events.csv または triggers.csv がありません。",
                 "source": "primary_audit_logs"}, [])
    try:
        frames = _read_csv(paths["frames"])
        all_triggers = _read_csv(paths["triggers"])
        saved_rows = _read_csv(paths["saved"]) if os.path.isfile(paths["saved"]) else []
        try:
            with open(paths["settings"], encoding="utf-8") as source:
                settings = json.load(source)
        except (OSError, ValueError):
            settings = {}
    except (OSError, csv.Error) as exc:
        return ({"generated": False, "reason": str(exc), "source": "primary_audit_logs"}, [])

    policy = settings.get("synchronization", {})
    hz = float(policy.get("cameraTimestampFrequencyHz") or 0)
    channel = int(policy.get("triggerChannel", 0))
    anchor_limit_ns = float(policy.get("hostAnchorToleranceMs", 40)) * 1e6
    tolerance_us = float(policy.get("intervalToleranceUs", 3000))
    polarity = _reference_polarity(paths["settings"])
    triggers = [t for t in all_triggers if _integer(t.get("polarity"), -1) == polarity
                and _integer(t.get("channel_id"), -1) == channel]
    saved = {r.get("filename") for r in saved_rows if str(r.get("write_ok", "")).lower() in ("1", "true")}
    rows, used = [], set()
    # Split on explicit reconnect epochs AND unexpected sensor clock resets.
    groups = {}
    group = -1
    previous = None
    trigger_group = {}
    for i, t in enumerate(triggers):
        key = t.get("stream_epoch", "0")
        stamp = _integer(t.get("evs_timestamp_us"), -1)
        if previous is None or key != previous[0] or stamp <= previous[1]:
            group += 1
        groups.setdefault(group, []).append((stamp, i))
        trigger_group[i] = group
        previous = key, stamp
    periods = [b[0] - a[0] for values in groups.values() for a, b in zip(values, values[1:]) if b[0] > a[0]]
    period_us = median(periods) if periods else None
    if period_us:
        tolerance_us = min(tolerance_us, period_us * 0.15)
        anchor_limit_ns = min(anchor_limit_ns, period_us * 1000 * 0.4)
    group_times = {g: [v[0] for v in values] for g, values in groups.items()}

    host_estimates = trigger_host_estimates(triggers)

    def host_pair(frame, index):
        a = _integer(frame.get("host_monotonic_ns"))
        b = host_estimates[index]["monotonic_ns"]
        if a and b:
            return a, b, "host_monotonic"
        return (_integer(frame.get("host_utc_ns")), host_estimates[index]["utc_ns"], "host_utc_legacy")

    def batch_anchor_supported(frame_index, trigger_index):
        # A lone frame cannot validate the proposed batch ordering. Require at
        # least three interval-consistent pairs in this uninterrupted frame run.
        frame = frames[frame_index]
        ticks = _integer(frame.get("camera_timestamp_ticks"), -1)
        epoch = frame.get("stream_epoch", "0")
        group = trigger_group[trigger_index]
        times = group_times[group]
        supported = 1
        for direction in (-1, 1):
            previous_ticks = ticks
            previous_id = _integer(frame.get("camera_frame_id"), -1)
            for step in range(1, 4):
                j = frame_index + direction * step
                if not 0 <= j < len(frames):
                    break
                other = frames[j]
                other_ticks = _integer(other.get("camera_timestamp_ticks"), -1)
                other_id = _integer(other.get("camera_frame_id"), -1)
                if (other.get("stream_epoch", "0") != epoch or other_ticks < 0 or
                        direction * (other_ticks - previous_ticks) <= 0 or
                        (other_id >= 0 and previous_id >= 0 and
                         direction * (other_id - previous_id) <= 0)):
                    break
                expected = _integer(triggers[trigger_index].get("evs_timestamp_us")) + (other_ticks-ticks)*1e6/hz
                pos = bisect_left(times, expected)
                candidates = [stamp for stamp in times[max(0, pos-1):pos+2]
                              if abs(stamp-expected) <= tolerance_us]
                if len(candidates) == 1:
                    supported += 1
                previous_ticks, previous_id = other_ticks, other_id
        return supported >= 3

    def add_trigger(row, trigger):
        row.update(trigger_index=trigger.get("trigger_index", ""),
                   trigger_stream_epoch=trigger.get("stream_epoch", ""),
                   evs_timestamp_us=trigger.get("evs_timestamp_us", ""),
                   trigger_polarity=trigger.get("polarity", ""),
                   trigger_channel_id=trigger.get("channel_id", ""),
                   trigger_host_decode_utc_ns=trigger.get("host_decode_utc_ns", ""))

    anchor = None
    last_selected = -1
    last_epoch, last_ticks, last_id = None, None, None
    matched = missing_image = missing_trigger = id_gaps = unverified = 0
    frame_output_rows = []
    selected_indices = []
    for frame_index, frame in enumerate(frames):
        filename = frame.get("filename", "")
        has_image = bool(filename) and filename in saved
        missing_image += not has_image
        gaps = max(0, _integer(frame.get("missing_before")))
        id_gaps += gaps
        if gaps:
            row = _empty_row(session_id, len(rows), "frame_event_missing")
            row["missing_frame_count"] = gaps
            rows.append(row)
        ticks = _integer(frame.get("camera_timestamp_ticks"), -1)
        epoch = frame.get("stream_epoch", "0")
        frame_id = _integer(frame.get("camera_frame_id"), -1)
        if (epoch != last_epoch or (last_ticks is not None and ticks <= last_ticks) or
                (last_id is not None and frame_id >= 0 and frame_id <= last_id)):
            anchor = None
        last_epoch, last_ticks, last_id = epoch, ticks, frame_id
        selected, residual, confidence = None, None, "unverified"
        if hz > 0 and ticks >= 0:
            if anchor is not None:
                previous_ticks, previous_us, g, previous_i = anchor
                expected = previous_us + (ticks - previous_ticks) * 1e6 / hz
                values = groups[g]
                pos = bisect_left(group_times[g], expected)
                candidates = [(abs(stamp - expected), i, stamp) for stamp, i in values[max(0, pos-1):pos+2]
                              if i > previous_i and i not in used and abs(stamp - expected) <= tolerance_us]
                if len(candidates) == 1:
                    residual, selected, _ = candidates[0]
                    confidence = "sensor_interval_consistent"
                # Re-anchor only after the old trigger segment is exhausted, never on an internal gap.
                if expected > values[-1][0] + tolerance_us:
                    anchor = None
            if anchor is None and selected is None:
                candidates = []
                for i, trigger in enumerate(triggers):
                    if i in used or i <= last_selected:
                        continue
                    a, b, basis = host_pair(frame, i)
                    if a and b and abs(a-b) <= anchor_limit_ns:
                        candidates.append((abs(a-b), i, basis))
                candidates.sort()
                if candidates and (len(candidates) == 1 or candidates[1][0] - candidates[0][0] > 5_000_000):
                    _, candidate, basis = candidates[0]
                    if host_estimates[candidate]["batch_size"] == 1 or batch_anchor_supported(frame_index, candidate):
                        selected = candidate
                        confidence = ("batch_host_anchor_unverified" if host_estimates[candidate]["batch_size"] > 1
                                      else "host_anchor_unverified")
        status = "matched" if selected is not None else "unverified_alignment"
        if not triggers:
            status = "missing_trigger"
        if selected is not None and not has_image:
            status = "trigger_without_saved_image"
        row = _empty_row(session_id, len(rows), status)
        row.update(frame_sequence=frame.get("sequence", ""), frame_stream_epoch=epoch,
                   camera_frame_id=frame.get("camera_frame_id", ""), frame_status=frame.get("frame_status", ""),
                   frame_filename=filename, frame_host_utc_ns=frame.get("host_utc_ns", ""),
                   match_confidence=confidence, timing_residual_us=residual if residual is not None else "",
                   camera_timestamp_ticks=frame.get("camera_timestamp_ticks", ""))
        if selected is not None:
            trigger = triggers[selected]
            used.add(selected)
            last_selected = selected
            add_trigger(row, trigger)
            row["host_time_difference_ms"] = round((_integer(trigger.get("host_decode_utc_ns")) - _integer(frame.get("host_utc_ns"))) / 1e6, 3)
            anchor = (ticks, _integer(trigger.get("evs_timestamp_us")), trigger_group[selected], selected)
            matched += 1
        else:
            missing_trigger += 1
            unverified += status == "unverified_alignment"
        rows.append(row)
        frame_output_rows.append(row)
        selected_indices.append(selected)

    # An anchor found a few frames into a run also constrains its prefix. Work
    # backwards by sensor intervals, stopping at resets and actual gaps.
    for index in range(len(frames)-2, -1, -1):
        row, following = frame_output_rows[index:index+2]
        if row["match_status"] != "unverified_alignment" or following["match_status"] != "matched":
            continue
        frame, next_frame = frames[index:index+2]
        ticks = _integer(frame.get("camera_timestamp_ticks"), -1)
        next_ticks = _integer(next_frame.get("camera_timestamp_ticks"), -1)
        if (hz <= 0 or ticks < 0 or ticks >= next_ticks or
                frame.get("stream_epoch", "0") != next_frame.get("stream_epoch", "0") or
                _integer(frame.get("camera_frame_id"), -1) >= _integer(next_frame.get("camera_frame_id"), -1)):
            continue
        next_i = selected_indices[index+1]
        group = trigger_group[next_i]
        expected = _integer(following["evs_timestamp_us"]) - (next_ticks-ticks)*1e6/hz
        pos = bisect_left(group_times[group], expected)
        candidates = [(abs(stamp-expected), i) for stamp, i in groups[group][max(0,pos-1):pos+2]
                      if i < next_i and i not in used and abs(stamp-expected) <= tolerance_us]
        if len(candidates) != 1:
            continue
        residual, selected = candidates[0]
        add_trigger(row, triggers[selected])
        row.update(match_status="matched" if row["frame_filename"] in saved else "trigger_without_saved_image",
                   match_confidence="sensor_interval_backfilled", timing_residual_us=residual,
                   host_time_difference_ms=round((_integer(triggers[selected].get("host_decode_utc_ns")) -
                                                  _integer(frame.get("host_utc_ns")))/1e6, 3))
        used.add(selected)
        selected_indices[index] = selected
        matched += 1
        missing_trigger -= 1
        unverified -= 1

    used_bounds = {}
    for i in used:
        group = trigger_group[i]
        lower, upper = used_bounds.get(group, (i, i))
        used_bounds[group] = min(lower, i), max(upper, i)
    boundary = 0
    for i, trigger in enumerate(triggers):
        if i not in used:
            bounds = used_bounds.get(trigger_group[i])
            outside = bounds is not None and (i < bounds[0] or i > bounds[1])
            boundary += outside
            row = _empty_row(session_id, len(rows), "boundary_trigger" if outside else "trigger_without_frame_event")
            add_trigger(row, trigger)
            rows.append(row)
    summary = dict(generated=True, frame_events=len(frames), reference_trigger_edges=len(triggers),
                   matched=matched, frames_without_saved_image=missing_image,
                   frames_without_trigger=missing_trigger, unverified_frames=unverified,
                   frame_events_missing_from_id_gaps=id_gaps, unmatched_reference_triggers=len(triggers)-len(used),
                   boundary_reference_triggers=boundary,
                   internal_unmatched_reference_triggers=len(triggers)-len(used)-boundary,
                   batched_reference_triggers=sum(h["batch_size"] > 1 for h in host_estimates),
                   reference_trigger_polarity=polarity, reference_trigger_channel=channel,
                   excluded_trigger_edges=len(all_triggers)-len(triggers), reference_edge="ExposureActive start",
                   alignment="camera timestamp intervals; batch-adjusted host anchor (absolute cycle offset unverified)",
                   absolute_sync_verified=False, clocks_synchronized=False,
                   interval_tolerance_us=tolerance_us, camera_timestamp_frequency_hz=hz,
                   source="primary_audit_logs", index_format="jsonl", algorithm_version=ALGORITHM_VERSION)
    return summary, rows


def _atomic_write(path, writer):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    descriptor, temporary_path = tempfile.mkstemp(
        prefix=f".{os.path.basename(path)}.", dir=os.path.dirname(path), text=True)
    try:
        with os.fdopen(descriptor, "w", newline="", encoding="utf-8") as output:
            writer(output)
            output.flush()
            os.fsync(output.fileno())
        os.replace(temporary_path, path)
    except BaseException:
        try:
            os.unlink(temporary_path)
        except OSError:
            pass
        raise


def _persist_index(session_root, summary, rows, fingerprint, write_legacy_csv=True):
    metadata = {
        "record_type": "metadata",
        "schema_version": 2,
        "source_fingerprint": fingerprint,
        "summary": summary,
    }

    def write_jsonl(output):
        output.write(json.dumps(metadata, ensure_ascii=False) + "\n")
        for row in rows:
            output.write(json.dumps(
                {"record_type": "match", **row}, ensure_ascii=False) + "\n")

    _atomic_write(os.path.join(session_root, INDEX_FILENAME), write_jsonl)
    _atomic_write(
        os.path.join(session_root, SUMMARY_FILENAME),
        lambda output: json.dump(summary, output, ensure_ascii=False, indent=2),
    )
    if write_legacy_csv:
        def write_csv(output):
            writer = csv.DictWriter(output, fieldnames=SYNCHRONIZATION_FIELDS)
            writer.writeheader()
            writer.writerows(rows)
        _atomic_write(os.path.join(session_root, LEGACY_CSV_FILENAME), write_csv)


def build_synchronization_report(session_root, session_id, write_legacy_csv=True):
    """Rebuild and atomically persist the derived synchronization index.

    Cache write failures do not invalidate the in-memory report because the audit
    logs remain sufficient for later reconstruction.
    """
    summary, rows = build_synchronization_records(session_root, session_id)
    if not summary.get("generated"):
        return summary
    try:
        _persist_index(
            session_root, summary, rows, _source_fingerprint(_paths(session_root)),
            write_legacy_csv=write_legacy_csv)
        summary["cache_written"] = True
    except OSError as exc:
        summary["cache_written"] = False
        summary["cache_write_error"] = str(exc)
    return summary


def _load_jsonl_index(path, expected_fingerprint):
    try:
        with open(path, encoding="utf-8") as source:
            first_line = source.readline()
            metadata = json.loads(first_line)
            if (metadata.get("schema_version") != 2 or metadata.get("record_type") != "metadata" or
                    metadata.get("summary", {}).get("algorithm_version") != ALGORITHM_VERSION or
                    metadata.get("source_fingerprint") != expected_fingerprint):
                return None
            rows = []
            for line in source:
                if not line.strip():
                    continue
                record = json.loads(line)
                if record.pop("record_type", None) == "match":
                    rows.append(record)
            return metadata.get("summary", {}), rows
    except (OSError, ValueError):
        return None


def _load_legacy_csv(session_root):
    path = os.path.join(session_root, LEGACY_CSV_FILENAME)
    if not os.path.isfile(path):
        return None
    try:
        rows = _read_csv(path)
    except (OSError, csv.Error):
        return None
    return ({
        "generated": True,
        "matched": sum(row.get("match_status") == "matched" for row in rows),
        "source": "legacy_synchronization_csv",
        "index_format": "csv",
    }, rows)


def load_or_rebuild_synchronization(session_root, session_id, persist=True):
    """Load a current index or reconstruct it from the primary audit logs.

    The returned rows remain usable even when the recording directory is
    read-only or disk pressure prevents the rebuilt cache from being written.
    """
    paths = _paths(session_root)
    fingerprint = _source_fingerprint(paths)
    cached = _load_jsonl_index(os.path.join(session_root, INDEX_FILENAME), fingerprint)
    if cached is not None:
        summary, rows = cached
        return {**summary, "cache_written": True}, rows

    summary, rows = build_synchronization_records(session_root, session_id)
    if summary.get("generated"):
        summary = {**summary, "reconstructed": True}
        if persist:
            try:
                _persist_index(session_root, summary, rows, fingerprint)
                summary["cache_written"] = True
            except OSError as exc:
                summary["cache_written"] = False
                summary["cache_write_error"] = str(exc)
        return summary, rows

    legacy = _load_legacy_csv(session_root)
    if legacy is not None:
        return legacy
    return summary, []
