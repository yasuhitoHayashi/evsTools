"""Derived MP4 exports. Acquisition files are never modified."""
from __future__ import annotations

from bisect import bisect_right
from functools import lru_cache
import csv
import json
import math
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import threading
import time
import uuid

import cv2
import numpy as np

from bothviewer.core.image_compression import stored_image_path
from bothviewer.core.recordings import (
    IMAGE_PATTERN, RAW_READER_MAX_EVENTS, _read_json, _safe_session_path,
    playback_manifest, read_frame_bgr,
)

PRESETS = {
    "compact": {"width": 960, "crf": 28, "maxrate_kbps": 1500},
    "standard": {"width": 1280, "crf": 23, "maxrate_kbps": 3000},
    "detail": {"width": 1920, "crf": 20, "maxrate_kbps": 6000},
}
EXPORT_NAME = re.compile(r"^[a-z0-9_-]+\.mp4$")
ACTIVE_STATES = ("queued", "running", "cancelling")


class ExportCancelled(Exception):
    pass


def ffmpeg_path():
    if sys.platform == 'win32':
        try:
            import imageio_ffmpeg
            binaries = Path(imageio_ffmpeg.__file__).parent / 'binaries'
            candidates = sorted(binaries.glob('ffmpeg-win*.exe'))
            if candidates:
                return str(candidates[0])
        except ImportError:
            pass
        raise ValueError('専用の動画圧縮ソフトがありません。Setup-Windows.cmdを実行してください。')
    local = Path(__file__).resolve().parents[3] / ".openeb-local/env/bin/ffmpeg"
    if not local.is_file() or not os.access(local, os.X_OK):
        raise ValueError("専用の動画圧縮ソフトがありません。evsToolsの setup-evstools.sh を実行してください。")
    return str(local)


def contained_path(root, *parts):
    root = os.path.realpath(root)
    path = os.path.realpath(os.path.join(root, *parts))
    if os.path.commonpath((root, path)) != root:
        raise ValueError("保存先の外は参照できません。")
    return path


@lru_cache(maxsize=8)
def frame_timeline(save_location, session_id):
    root = _safe_session_path(save_location, session_id)
    saved_path = contained_path(root, "frame", "saved_frames.csv")
    saved = None
    if os.path.isfile(saved_path):
        with open(saved_path, newline="", encoding="utf-8") as source:
            saved = {r["filename"] for r in csv.DictReader(source)
                     if r.get("write_ok", "").lower() in ("1", "true")}
    frames = []
    with open(contained_path(root, "frame", "frame_events.csv"), newline="", encoding="utf-8") as source:
        for row in csv.DictReader(source):
            name = row.get("filename", "")
            if (not IMAGE_PATTERN.fullmatch(name) or (saved is not None and name not in saved)
                    or not os.path.isfile(stored_image_path(contained_path(root, "frame", "images", name)))):
                continue
            try:
                frames.append({"filename": name, "sequence": int(row["sequence"]),
                               "mono": int(row.get("host_monotonic_ns") or 0),
                               "utc": int(row.get("host_utc_ns") or 0)})
            except (ValueError, KeyError):
                continue
    frames.sort(key=lambda row: row["sequence"])
    if not frames:
        raise ValueError("動画にできる保存フレームがありません。")
    clock = "mono" if all(f["mono"] > 0 for f in frames) else "utc"
    if not all(f[clock] > 0 for f in frames):
        raise ValueError("保存フレームの時刻情報が不足しています。")
    previous = 0.0
    for frame in frames:
        frame["time"] = max(previous, (frame[clock] - frames[0][clock]) / 1e9)
        previous = frame["time"]
    deltas = np.diff([f["time"] for f in frames])
    positive = deltas[deltas > 0]
    interval = float(np.median(positive)) if len(positive) else 1 / 30
    image = read_frame_bgr(save_location, session_id, frames[0]["filename"])
    return {"frames": frames, "times": [f["time"] for f in frames],
            "duration_seconds": frames[-1]["time"] + interval,
            "frame_interval_seconds": interval, "source_fps": 1 / interval,
            "width": image.shape[1], "height": image.shape[0],
            "clock": "host_monotonic_ns" if clock == "mono" else "host_utc_ns",
            "first_timestamp_ns": frames[0][clock]}


def source_info(save_location, session_id):
    timeline = frame_timeline(save_location, session_id)
    root = _safe_session_path(save_location, session_id)
    raw_dir = contained_path(root, "evs")
    has_events = os.path.isdir(raw_dir) and any(
        re.fullmatch(r"events(?:_\d+)?\.raw", name) for name in os.listdir(raw_dir))
    return {k: v for k, v in timeline.items() if k not in ("frames", "times")} | {
        "frame_count": len(timeline["frames"]), "has_events": has_events,
        "presets": PRESETS, "available": bool(ffmpeg_path()),
    }


def validate_options(payload, duration):
    if not isinstance(payload, dict):
        raise ValueError("書き出し設定が不正です。")
    options = {}
    for key, allowed, default in (
        ("layout", ("frame", "side_by_side", "overlay"), "frame"),
        ("quality", tuple(PRESETS), "standard"),
        ("palette", ("mono", "magenta_cyan"), "mono"),
        ("fps", (15, 30, 60), 30),
        ("speed", (0.1, 0.25, 0.5, 1, 2, 4), 1),
        ("window_us", (10_000, 33_000, 100_000), 33_000),
    ):
        val = payload.get(key, default)
        if isinstance(val, bool) or val not in allowed:
            raise ValueError(f"書き出し設定が不正です: {key}")
        options[key] = val
    for key, default in (("start_seconds", 0), ("end_seconds", duration)):
        try:
            val = float(payload.get(key, default))
        except (TypeError, ValueError):
            raise ValueError("開始・終了時刻を数値で指定してください。") from None
        if not math.isfinite(val):
            raise ValueError("開始・終了時刻を数値で指定してください。")
        options[key] = val
    # The UI displays milliseconds; accept only the rounding tolerance at EOF.
    if abs(options["end_seconds"] - duration) < 0.001:
        options["end_seconds"] = duration
    if not 0 <= options["start_seconds"] < options["end_seconds"] <= duration:
        raise ValueError("開始 < 終了となるように、記録の範囲内で指定してください。")
    try:
        options["opacity"] = float(payload.get("opacity", 0.82))
    except (TypeError, ValueError):
        raise ValueError("EVSの濃さが不正です。") from None
    if not math.isfinite(options["opacity"]) or not 0 <= options["opacity"] <= 1:
        raise ValueError("EVSの濃さは0〜1で指定してください。")
    options["timestamps"] = payload.get("timestamps", True)
    if not isinstance(options["timestamps"], bool):
        raise ValueError("時刻表示の設定が不正です。")
    count = math.ceil((options["end_seconds"] - options["start_seconds"]) / options["speed"] * options["fps"] - 1e-9)
    if count > 1_000_000:
        raise ValueError("動画が長すぎます。区間を短くするか、保存速度を上げてください。")
    options["output_frames"] = max(1, count)
    return options


def sample_time(options, index):
    return options["start_seconds"] + index * options["speed"] / options["fps"]


def frame_at(times, timestamp):
    return max(0, bisect_right(times, timestamp) - 1)


def event_position(frames, anchors, index, timestamp):
    """Interpolate only within one continuous RAW segment, never across a reset."""
    anchor = anchors.get(frames[index]["filename"])
    if not anchor:
        return None
    center = anchor["raw_time_us"]
    if index + 1 < len(frames):
        following = anchors.get(frames[index + 1]["filename"])
        span = frames[index + 1]["time"] - frames[index]["time"]
        if (following and span > 0 and following["stream_epoch"] == anchor["stream_epoch"]
                and following["raw_time_us"] >= center):
            fraction = min(1, max(0, (timestamp - frames[index]["time"]) / span))
            center += fraction * (following["raw_time_us"] - center)
    return int(anchor["stream_epoch"]), round(center)


class RollingEvents:
    """Dedicated reader retaining overlap, avoiding repeated decode from file start."""
    def __init__(self, path, reader_factory=None):
        if reader_factory is None:
            from metavision_core.event_io.raw_reader import RawReader
            reader_factory = RawReader
        self.path = path
        self.factory = reader_factory
        self.reader = None
        self.buffer = None
        self.last_start = -1
        self.reset()

    def reset(self):
        self.reader = self.factory(self.path, max_events=RAW_READER_MAX_EVENTS, do_time_shifting=True)
        self.height, self.width = self.reader.get_size()
        self.buffer = None
        self.last_start = -1

    def read(self, start, end):
        if start < self.last_start:
            self.reset()
        self.last_start = start
        if self.buffer is not None:
            self.buffer = self.buffer[self.buffer["t"] >= start]
        if start > self.reader.current_time:
            self.reader.seek_time(start)
        chunks = [] if self.buffer is None or not len(self.buffer) else [self.buffer]
        # Keep individual SDK requests bounded even when seeking a long distance.
        while self.reader.current_time < end and not self.reader.is_done():
            before = self.reader.current_time
            chunk = self.reader.load_delta_t(min(50_000, end - before)).copy()
            if len(chunk):
                chunks.append(chunk)
            if self.reader.current_time <= before:
                raise ValueError("EVS RAWの読み取りが進みませんでした。")
        if chunks:
            self.buffer = np.concatenate(chunks) if len(chunks) > 1 else chunks[0]
            self.buffer = self.buffer[(self.buffer["t"] >= start) & (self.buffer["t"] < end)]
        return self.buffer

    def image(self, center, window, palette):
        from metavision_sdk_core import BaseFrameGenerationAlgorithm, ColorPalette, ColorType, getColor
        start = max(0, center - window // 2)
        events = self.read(start, start + window)
        color = np.full((self.height, self.width, 3), 128, np.uint8)
        if events is not None and len(events):
            valid = (events["x"] < self.width) & (events["y"] < self.height)
            # This SDK's static Python binding always expects BGR, even for Gray.
            # Render natively in Dark, then map its exact palette to our display colors.
            BaseFrameGenerationAlgorithm.generate_frame(events[valid], color, 0, ColorPalette.Dark)
            lookup = np.full((256, 3), 128, np.uint8)
            negative = round(getColor(ColorPalette.Dark, ColorType.Negative)[0] * 255)
            positive = round(getColor(ColorPalette.Dark, ColorType.Positive)[0] * 255)
            lookup[negative] = (255, 255, 0) if palette == "magenta_cyan" else (0, 0, 0)
            lookup[positive] = (255, 0, 255) if palette == "magenta_cyan" else (255, 255, 255)
            color = lookup[color[:, :, 2]]
        return cv2.flip(color, 1)


def video_geometry(width, height, layout, quality):
    columns = 2 if layout == "side_by_side" else 1
    tile_width = max(2, int(min(width, PRESETS[quality]["width"] // columns)) // 2 * 2)
    tile_height = max(2, round(height * tile_width / width) // 2 * 2)
    return tile_width * columns, tile_height


def fit_image(image, width, height):
    factor = min(width / image.shape[1], height / image.shape[0])
    size = (max(1, round(image.shape[1] * factor)), max(1, round(image.shape[0] * factor)))
    resized = cv2.resize(image, size, interpolation=cv2.INTER_AREA)
    canvas = np.zeros((height, width, 3), np.uint8)
    x, y = (width - size[0]) // 2, (height - size[1]) // 2
    canvas[y:y + size[1], x:x + size[0]] = resized
    return canvas


def overlay_events(frame, events, opacity):
    """Blend event pixels only; neutral 128 background remains transparent."""
    height, width = frame.shape[:2]
    factor = min(width / events.shape[1], height / events.shape[0])
    size = (max(1, round(events.shape[1] * factor)), max(1, round(events.shape[0] * factor)))
    resized = cv2.resize(events, size, interpolation=cv2.INTER_NEAREST)
    canvas = np.full_like(frame, 128)
    x, y = (width - size[0]) // 2, (height - size[1]) // 2
    canvas[y:y + size[1], x:x + size[0]] = resized
    mask = np.any(canvas != 128, axis=2)
    output = frame.copy()
    output[mask] = np.rint(frame[mask] * (1 - opacity) + canvas[mask] * opacity).astype(np.uint8)
    return output


def caption(image, text, y=25):
    cv2.putText(image, text, (12, y), cv2.FONT_HERSHEY_SIMPLEX, .5, (0, 0, 0), 3, cv2.LINE_AA)
    cv2.putText(image, text, (12, y), cv2.FONT_HERSHEY_SIMPLEX, .5, (255, 255, 255), 1, cv2.LINE_AA)


class VideoExportManager:
    def __init__(self, save_location):
        self.save_location = save_location
        self.lock = threading.Lock()
        self.jobs = {}

    def snapshot(self, job_id):
        with self.lock:
            if job_id not in self.jobs:
                raise FileNotFoundError("書き出し処理が見つかりません。")
            return {k: v for k, v in self.jobs[job_id].items() if not k.startswith("_")}

    def update(self, job_id, **values):
        with self.lock:
            self.jobs[job_id].update(values)

    def active(self):
        with self.lock:
            key = next((key for key, job in self.jobs.items() if job["state"] in ACTIVE_STATES), None)
        return self.snapshot(key) if key else None

    def start(self, session_id, payload):
        info = source_info(self.save_location, session_id)
        options = validate_options(payload, info["duration_seconds"])
        if options["layout"] in ("side_by_side", "overlay") and not info["has_events"]:
            raise ValueError("BothView側のEVS RAWがありません。フレームのみを選んでください。")
        with self.lock:
            if any(job["state"] in ACTIVE_STATES for job in self.jobs.values()):
                raise RuntimeError("別の動画を書き出しています。完了または中止後に実行してください。")
            while len(self.jobs) >= 24:
                self.jobs.pop(next(iter(self.jobs)))
            job_id = uuid.uuid4().hex
            self.jobs[job_id] = {"id": job_id, "session_id": session_id, "state": "queued",
                                 "progress": 0, "options": options, "created_at": time.time(),
                                 "_cancel": threading.Event()}
        threading.Thread(target=self._run, args=(job_id,), daemon=True, name="video-export").start()
        return self.snapshot(job_id)

    def cancel(self, job_id):
        with self.lock:
            if job_id not in self.jobs:
                raise FileNotFoundError("書き出し処理が見つかりません。")
            job = self.jobs[job_id]
            if job["state"] in ACTIVE_STATES:
                job["_cancel"].set()
                job["state"] = "cancelling"
        return self.snapshot(job_id)

    def _run(self, job_id):
        with self.lock:
            job = self.jobs[job_id]
            cancel = job["_cancel"]
        options, session_id = job["options"], job["session_id"]
        process = None
        partial = metadata_partial = None
        terminal = None
        try:
            if cancel.is_set():
                raise ExportCancelled()
            self.update(job_id, state="running")
            root = _safe_session_path(self.save_location, session_id)
            folder = contained_path(root, "exports")
            os.makedirs(folder, exist_ok=True)
            name = f'{time.strftime("%Y%m%d-%H%M%S")}_{options["layout"]}_{job_id[:10]}.mp4'
            output = contained_path(folder, name)
            partial = output + ".part.mp4"
            metadata_partial = output + ".json.part"
            timeline = frame_timeline(self.save_location, session_id)
            frames, times = timeline["frames"], timeline["times"]
            manifest = playback_manifest(self.save_location, session_id) if options["layout"] in ("side_by_side", "overlay") else None
            anchors = {f["filename"]: f for f in manifest["frames"]} if manifest else {}
            width, height = video_geometry(timeline["width"], timeline["height"], options["layout"], options["quality"])
            tile_width = width // 2 if options["layout"] == "side_by_side" else width
            preset = PRESETS[options["quality"]]
            args = [ffmpeg_path(), "-hide_banner", "-loglevel", "error", "-nostdin", "-n",
                    "-f", "rawvideo", "-pixel_format", "bgr24", "-video_size", f"{width}x{height}",
                    "-framerate", str(options["fps"]), "-i", "pipe:0", "-an",
                    "-c:v", "libx264", "-preset", "veryfast", "-threads", "2",
                    "-crf", str(preset["crf"]), "-maxrate", f'{preset["maxrate_kbps"]}k',
                    "-bufsize", f'{preset["maxrate_kbps"] * 2}k', "-pix_fmt", "yuv420p",
                    "-movflags", "+faststart", partial]
            missing_events = 0
            last_index, last_frame = None, None
            reader, reader_epoch = None, None
            with tempfile.TemporaryFile() as errors:
                process = subprocess.Popen(args, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=errors)
                for index in range(options["output_frames"]):
                    if cancel.is_set():
                        raise ExportCancelled()
                    timestamp = sample_time(options, index)
                    source_index = frame_at(times, timestamp)
                    if source_index != last_index:
                        last_frame = fit_image(read_frame_bgr(self.save_location, session_id, frames[source_index]["filename"]), tile_width, height)
                        last_index = source_index
                    image = last_frame.copy()
                    if manifest:
                        position = event_position(frames, anchors, source_index, timestamp)
                        if position is None:
                            event_image = np.full((height, tile_width, 3), 64, np.uint8)
                            caption(event_image, "EVENT unavailable")
                            missing_events += 1
                        else:
                            epoch, center = position
                            if epoch != reader_epoch:
                                raw_name = manifest["raw_files"].get(epoch)
                                reader = RollingEvents(contained_path(root, "evs", raw_name))
                                reader_epoch = epoch
                            event_pixels = reader.image(center, options["window_us"], options["palette"])
                            event_image = fit_image(event_pixels, tile_width, height)
                            if options["timestamps"] and options["layout"] == "side_by_side":
                                caption(event_image, f"EVENT  {options['window_us'] / 1000:g} ms")
                        if options["layout"] == "side_by_side":
                            image = np.concatenate((image, event_image), axis=1)
                        elif position is not None:
                            image = overlay_events(image, event_pixels, options["opacity"])
                    if options["timestamps"]:
                        caption(image, f"FRAME  t={timestamp:.3f}s  {options['speed']:g}x")
                        if manifest:
                            caption(image, "Sync: estimated", height - 12)
                    process.stdin.write(image.tobytes())
                    if index % max(1, options["fps"] // 2) == 0:
                        self.update(job_id, progress=round((index + 1) / options["output_frames"] * 95, 1))
                process.stdin.close()
                while process.poll() is None:
                    if cancel.wait(.1):
                        raise ExportCancelled()
                if process.returncode:
                    errors.seek(0)
                    raise ValueError("動画の圧縮に失敗しました: " + errors.read(2000).decode(errors="replace"))
            metadata = {"filename": name, "session_id": session_id, "created_at": time.time(),
                        "size_bytes": os.path.getsize(partial), "width": width, "height": height,
                        "duration_seconds": options["output_frames"] / options["fps"], "options": options,
                        "source_clock": timeline["clock"], "frame_sampling": "hold_previous_no_motion_interpolation",
                        "event_source": "evs" if manifest else None, "event_horizontal_flip": bool(manifest),
                        "absolute_sync_verified": False, "sync_mode_counts": manifest["sync_mode_counts"] if manifest else {},
                        "raw_clock_alignment": manifest["raw_clock_alignment"] if manifest else {},
                        "missing_event_output_frames": missing_events, "event_rendering": "all_events_last_polarity" if manifest else None}
            with open(metadata_partial, "x", encoding="utf-8") as target:
                json.dump(metadata, target, ensure_ascii=False, indent=2)
            # Cancellation and publication are atomic with respect to the API.
            with self.lock:
                if cancel.is_set():
                    raise ExportCancelled()
                os.replace(partial, output)
                try:
                    os.replace(metadata_partial, output + ".json")
                except OSError:
                    os.unlink(output)
                    raise
                job.update(state="completed", progress=100, result=metadata)
        except ExportCancelled:
            terminal = {"state": "cancelled"}
        except Exception as exc:
            terminal = {"state": "cancelled" if cancel.is_set() else "failed", "message": str(exc)}
        finally:
            if process and process.poll() is None:
                process.terminate()
                try:
                    process.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait()
            if process and process.stdin and not process.stdin.closed:
                try:
                    process.stdin.close()
                except (BrokenPipeError, OSError):
                    pass
            for path in (partial, metadata_partial):
                if path and os.path.isfile(path):
                    try:
                        os.unlink(path)
                    except OSError as exc:
                        terminal = {"state": "failed", "message": f"未完成ファイルを除去できませんでした: {exc}"}
            if terminal:
                self.update(job_id, **terminal)

    def completed(self, session_id):
        root = _safe_session_path(self.save_location, session_id)
        folder = contained_path(root, "exports")
        if not os.path.isdir(folder):
            return []
        results = []
        for name in os.listdir(folder):
            if not EXPORT_NAME.fullmatch(name):
                continue
            path = contained_path(folder, name)
            metadata = _read_json(contained_path(folder, name + ".json"))
            if metadata.get("filename") == name and os.path.isfile(path):
                results.append(metadata | {"size_bytes": os.path.getsize(path)})
        return sorted(results, key=lambda item: item.get("created_at", 0), reverse=True)

    def download_path(self, session_id, name):
        if not EXPORT_NAME.fullmatch(name):
            raise ValueError("動画名が不正です。")
        if not any(result["filename"] == name for result in self.completed(session_id)):
            raise FileNotFoundError("書き出し済みの動画が見つかりません。")
        return contained_path(_safe_session_path(self.save_location, session_id), "exports", name)
