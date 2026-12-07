# bothViewer

## evsTools on this Mac

Use `../bothview-html-run.sh` or double-click `../evsTools.command`. These entry
points select the private Python, OpenEB, plugins and FFmpeg in this project.
The recording directory defaults to `records` beside this application.

Restore the pinned environment with `../setup-evstools.sh`; run
`../evstools-check.sh` to verify native dependencies, encoding and regressions.
See `../EVSTOOLS_SETUP.txt` for the external Vimba SDK requirement, backups and
relocation procedure. The generic installation instructions below also describe
standalone deployments; this Mac uses the private environment above.

bothViewer provides a web-based control console for simultaneously viewing and recording data from an event camera and a frame camera. It runs two local Flask servers and opens a responsive, dependency-free HTML interface for monitoring both streams and changing camera settings.

## Project layout

- `launcher.py`: dependency check, shared recording-directory resolution, and process supervision
- `modeSelector.html`: five camera configurations, capture/review selection, and persisted camera assignments
- `captureViewer.html`: server-managed EVS and two-BothView capture console
- `bothPairReview.html`: matching-session review for two BothView units
- `evsDataViewer.html`: single/dual EVS synchronized RAW playback
- `dataServer.py`: read-only recording browser service
- `frameStreamer.py`, `evsStreamer.py`: backward-compatible executable entry points
- `bothviewer/cameras/frame.py`: frame-camera lifecycle, Bayer recording, and controls
- `bothviewer/cameras/evs.py`: EVS lifecycle, RAW recording, and Trigger In monitoring
- `bothviewer/api/evs.py`: hardware-independent port 5001 HTTP API factory
- `bothviewer/api/frame.py`: hardware-independent port 5002 HTTP API factory
- `bothviewer/api/data.py`: read-only session catalog and EVS/combined playback API
- `bothviewer/api/common.py`: API response helpers shared by both servers
- `bothviewer/core/geometry.py`: physical field-of-view and camera-ROI calculations
- `bothviewer/core/preview.py`: recording-priority latest-frame JPEG workers
- `bothviewer/core/synchronization.py`: frame/trigger audit and rebuildable synchronization index
- `bothviewer/core/recordings.py`: saved-session catalog, Bayer preview, and synchronized playback rendering
- `bothviewer/core/config.py`: configuration, save-path validation, and session-directory helpers
- `bothViewer.html`: UI markup only
- `static/bothViewer.css`, `static/bothViewer.js`: UI presentation and behavior
- `tests/`: hardware-independent regression tests
- `records/`: generated experiment data; created at launch and excluded from Git

The root streamer scripts remain executable entry points for compatibility, but
their Flask routes live under `bothviewer/api`. Each API receives a callable that
returns the current streamer instance, so camera recovery can replace internal
state without leaving the web layer with a stale reference. The API modules do
not import VmbPy or OpenEB and can therefore be regression-tested without camera
hardware.

The live frame preview demosaics Bayer data with crop-phase correction; recorded PGM values remain untouched. The EVS preview uses a grayscale event palette: gray background, positive events white, and negative events black.

## Installation

Install the Python dependencies with:

```bash
python -m pip install -r requirements.txt
```

Camera access also requires the vendor SDKs for your hardware:

- Prophesee OpenEB / Metavision SDK (event camera)
- Allied Vision Vimba X Python API (`vmbpy`) (frame camera)

Install and verify those SDKs using the manufacturers' instructions before launching bothViewer. Frame-camera recordings are captured as uncompressed lossless 8-bit Bayer PGM (P5) files and compressed losslessly after recording; FFmpeg is not required. PGM removes the per-frame PNG compression bottleneck during capture. Uncompressed files can be read with `cv2.imread(path, cv2.IMREAD_UNCHANGED)`; gzip-compressed files must first be decompressed (see below).

On macOS, Vimba X installs its matching VmbPy wheel separately. Install that wheel into the same environment used to launch bothViewer. A typical installation is:

```bash
python -m pip install "/Users/Shared/Allied Vision/Vimba X/VmbPy/vmbpy-1.0.4-py3-none-any.whl"
```

Use the wheel version present on your machine; it must match the installed Vimba X SDK.

## Usage

Open the mode selector with:

```bash
python launcher.py
```

`launcher.py` first opens a mode-selection screen. It starts only the services
required by the selected mode:

- **BothView×1 capture**: synchronized capture using EVS on port 5001 and Frame on 5002
- **BothView–EVS capture**: the paired EVS (5001), Frame (5002), and an additional EVS (5003), with three live views and a shared recording session
- **EVS×1 capture**: one EVS service on port 5001
- **EVS–EVS capture**: EVS A on port 5001 and EVS B on port 5003
- **BothView–BothView capture**: two explicitly assigned frame/EVS pairs on ports 5001–5004, with selectable Master and server-owned recording transactions
- **BothView×1 review**: synchronized frame/event overlay through the read-only data server
- **BothView + EVS review**: frame/event overlay plus additional-EVS playback estimated from host recording times; the additional camera is not assumed hardware synchronized
- **Single EVS review**: event-only real-time RAW playback
- **Dual EVS review**: two RAW streams aligned by recording-start host UTC
- **BothView–BothView review**: open the same session ID from both units; each view has independent playback controls

The launcher screen and control API use port 5050. In dual EVS and BothView + EVS capture modes, two distinct EVS
serial numbers must be selected. Two-BothView capture also requires two distinct frame camera IDs. Camera assignments and roles can be saved without attached hardware under `captureConfigurations` in `config.yaml`. Returning to the mode-selection page and
choosing another mode stops the previous services cleanly before starting the
new set.

Press `Ctrl+C` in the terminal to stop the services cleanly. Restart the launcher after updating its source.

For **BothView + EVS**, choose the EVS wired to the frame camera as **EVS 1 (BothView)**,
and the additional sensor as **EVS 2 (extra)**. Data is separated into `frame/`, `evs/`,
and `evs_b/` below one session ID. Both EVS begin logging before frame recording starts.
If any start fails, already attempted recordings are stopped; stop failures remain
visible and can be retried. Each EVS writes its own summary atomically; only the
primary EVS publishes the shared session summary after waiting for the other cameras.
Missing summaries are explicitly marked incomplete. Primary trigger matching remains
limited to Frame and `evs/`. EVS clock synchronization is opt-in and requires separate Sync wiring. The SDK mode is applied before event acquisition and checked by readback, including on reconnection; physical synchronization remains unverified. Additional-EVS replay still uses a host-time estimate, including USB delay and RAW-start uncertainty.

Single-unit configurations offer Master/Slave selection. For EVS, these roles apply only to optional clock synchronization: recording start/stop remains a local PC operation on either role, including on separate PCs. BothView Slave follows the external frame pulses and recording gate, with a PC stop that disarms waiting. BothView–EVS uses BothView as Master. No network recording control is introduced.

Two-BothView capture stores each unit in `records/bothview_a/<session_id>/` and `records/bothview_b/<session_id>/`, retaining the existing frame/EVS format. A parent `records/<session_id>/capture_group.json` records the assignments and group outcome. Slave writers are prepared before the Master releases frame pulses. Failures stop all attempted writers; an unconfirmed stop retains the session for retry. See `../CAMERA_CONFIGURATIONS.txt` for the Japanese operating and wiring guide.

## Recording output

By default, `launcher.py` creates a `records` directory beside `bothViewer.html` and passes its absolute path to both camera servers. This rule is the same on macOS and Windows (for example, `/path/to/bothViewer/records` or `C:/path/to/bothViewer/records`). The GUI may still be used to select a different absolute recording directory for the current run.

Each recording creates one timestamped session directory shared by both cameras:

- `frame/images/*.pgm` or `*.pgm.gz`: lossless 8-bit Bayer frames with UTC time, sequence, and camera frame ID in each filename
- `frame/frame_events.csv`: every camera callback, including incomplete frames, frame-ID gaps, and queue results
- `frame/saved_frames.csv`: actual disk-write result and latency for every image
- `frame/camera_settings.json`: camera settings read back at recording start
- `evs/events.raw`, `events_001.raw`, ...: native EVS event-stream segments split at reconnections
- `evs/triggers.csv`: external-trigger edges with EVS and host timestamps
- `evs/camera_settings.json`: EVS bias, trigger, and sensor settings at recording start
- `frame/connection_events.csv`, `evs/connection_events.csv`: disconnect and reconnect audit trail
- `synchronization.jsonl`: rebuildable frame-to-exposure-start index and unmatched records (the reference edge follows `LineInverter`)
- `synchronization_summary.json`: synchronization quality summary used by the recording browser
- `synchronization.csv`: optional compatibility export of the same derived index
- `session.json`: session-wide quality summary

`frame/frame_events.csv`, `frame/saved_frames.csv`, and `evs/triggers.csv` are the
primary audit records. Synchronization files are derived indexes: if recording
shutdown is interrupted or disk/bandwidth pressure prevents them from being
written, the browser and synchronized player reconstruct the index on demand.
Index and summary updates use an atomic replacement so a partially written file
is never treated as complete.

Single-EVS recordings use `evs/`. Dual-EVS recordings use separate `evs_a/`
and `evs_b/` directories so RAW, trigger, connection, and settings files never
collide. Their summaries retain camera selector, role, and host UTC start time;
dual playback uses that host time to place both streams on one experiment
timeline.

The recording panel shows incomplete frames, ID gaps, queue drops, and write failures while an experiment is running. Any non-zero loss counter should be treated as a quality warning.

Stopping a session first closes frame acceptance, then stops EVS while the frame writer drains in the background. `duration_seconds` therefore reports the actual capture interval; `writer_drain_seconds` separately reports post-capture save time. The GUI also reports measured save fps and MB/s. A manual **EVSを再接続** control is available; during recording, reconnection continues into a new EVS RAW segment.

The EVS view includes a live Trigger In monitor even when no recording is active. It shows recent activity, the reference-edge frequency and period, cumulative rising/falling edges, and the age and polarity of the latest edge. Frequency history resets after EVS reconnection so timestamps from different sensor epochs are never mixed.

The frame view has a corresponding external-trigger monitor. When external drive is enabled it shows the selected input line and activation edge, complete/incomplete trigger-driven frame callbacks, measured frame frequency, latest-frame age, and the `Line0 ExposureActive -> EVS Trigger In` synchronization state. Thus an external input starts the frame exposure, and that exposure simultaneously produces the timing edge recorded by EVS.

The frame camera is configured with a hardware ROI matching the EVS sensor's physical field of view (1800×1012 at the default sensor specifications, with the configured frame shift applied). This avoids transferring the unused border pixels. If the camera rejects hardware ROI control, the application restores full-sensor acquisition and automatically falls back to the same software crop. The actual mode, size, and sensor offset are stored in `camera_settings.json`, `frame_summary.json`, `/status`, and the frame audit CSV.

## Saved-data browser and synchronized playback

The **保存データ** tab reads completed and interrupted sessions from the configured recording directory. It shows recording duration, saved-frame and reference-edge counts, synchronization matches, ROI, loss counters, file sizes, and on-demand Bayer previews without modifying the source data.

Synchronized playback uses each `matched` record in the derived synchronization index. If that index is absent or stale, it is rebuilt from the primary audit records before playback; the legacy CSV is not required. Frame images retain their measured host-time spacing, while the paired EVS sensor timestamp selects a short window from the corresponding RAW stream epoch. EVS background pixels are transparent and the events are overlaid directly on the Bayer frame, with positive events in white and negative events in black. Controls provide overlay opacity, pause/resume, seeking, 0.25×–4× playback speed, and 10/33/100 ms EVS accumulation windows. At 1×, display updates may skip intermediate frames if decoding cannot keep up; the player preserves experimental time instead of accumulating playback delay.

Playback does not stop when frame-to-trigger correspondence is incomplete. It
uses paired triggers where their host-time offset remains consistent, falls back
to EVS sensor/host-time interpolation after a trigger-source change or missing
edge, and finally estimates position from the RAW segment start when no trigger
anchor is available. Each displayed frame reports which synchronization mode was
used, so approximate regions remain distinguishable from precisely paired ones.

In **EVS 1台データ確認**, `RAWファイルを開く` can play a standalone
Metavision `.raw` file without a bothViewer session directory or summary files.
The local native picker is used on macOS and Windows, so large RAW files are read
directly by the data service rather than uploaded through the browser. The first
open scans the file to determine its duration, event count, and sensor geometry;
subsequent time-window rendering uses the same playback controls and palettes as
session recordings.

Playback offers monochrome and negative-cyan/positive-magenta event palettes.
The main synchronized player is capped at 30 display fps even when the recorded
frame rate is higher; experimental time remains authoritative and intermediate
display frames are skipped. The full synchronized frame/event sequence remains
available below in 60-frame pages. Only the visible page and nearby thumbnails
are rendered, avoiding an unbounded RAW-decoding burst for long recordings.

EVS playback rendering has four load presets. **軽量** updates the overlay at up to 5 fps with 20,000 events per window, **標準** uses 10 fps and 50,000 events, **高密度** uses 15 fps and 100,000 events, and **全描画** updates on every saved frame without event thinning. Thinning is uniform and display-only: the RAW file and synchronization timeline are never modified, and frame playback continues at its measured real-time cadence.

EVS windows and Bayer previews are generated only when requested and cached in memory/browser cache. Source PGM and RAW files remain unchanged.

## Recording-priority live preview

JPEG preview generation is isolated from both camera callback paths. Each camera callback only replaces a single latest-preview slot; demosaicing, resize, flip, and JPEG encoding run in dedicated best-effort workers. Superseded preview frames and duplicate MJPEG sends are intentionally skipped, while Bayer/RAW recording and trigger auditing are never thinned by the preview manager.

The GUI provides three shared preview presets:

- **記録優先**: 10 fps, EVS 0.5×, Frame 0.45×, JPEG quality 70
- **標準**: 20 fps, EVS 0.75×, Frame 0.6×, JPEG quality 75
- **高画質**: 30 fps, EVS 1.0×, Frame 0.8×, JPEG quality 80

With automatic degradation enabled, sustained JPEG utilization or EVS decode lag above 100 ms lowers only the effective preview preset. After 30 seconds of stable low utilization it recovers one level toward the requested preset. `/status` and the GUI report requested/effective presets, actual/target preview fps, encode time, skipped preview sources, EVS event rate, decode lag, and automatic degradation/recovery counts. The selected upper limit is persisted under `preview` in `config.yaml`.

## Trigger topology

The EVS Trigger In and the frame camera's `Line0 = ExposureActive` output remain enabled at all times. The trigger panel controls only how the frame camera is driven:

```text
External trigger -> frame camera input line -> frame exposure
                                              -> Line0 ExposureActive -> EVS Trigger In
```

In external-trigger mode, the selected input edge determines each frame timing and the internal frame-rate limiter is disabled. Recording can be armed before the first external pulse arrives. Disable external-trigger mode to return to the configured free-run frame rate.

## Free-run frame rate

In normal free-run mode, the GUI reads the camera's supported fps range and allows the target rate to be changed directly. The stream is restarted safely, the applied value is read back from the camera, and the setting is persisted to `config.yaml`. If the camera rejects the value, the previous fps and stream are restored. The GUI shows both the configured fps and the measured callback rate, and warns when exposure time exceeds the requested frame period. Frame-rate controls are disabled in external-trigger mode.

## Bandwidth and recovery

The frame-camera GUI provides Safe (100 MB/s), Standard (150 MB/s), and High (200 MB/s) transport presets. If three incomplete frames occur within five seconds, the application automatically steps down one preset and persists the safer value. Camera disconnects are retried with exponential backoff up to five seconds. Frame recording continues in the same image directory with a new `stream_epoch`; EVS recording starts a new RAW segment because appending safely across device reconnection is not guaranteed. The browser MJPEG views also reconnect automatically.

Connection initialization and retry are active only while the capture tab is visible.
The browser renews a short activity lease for both camera services; switching to
saved data, hiding or closing the page, or losing the browser connection lets the
lease expire and changes a disconnected camera to `retry_paused`. A healthy
camera connection is left running, and retry resumes immediately when the
capture tab becomes visible again.

## Performance

You can further reduce CPU usage by lowering the display scale factor. Pass
`--display-factor 0.3` (for example) when starting `frameStreamer.py` or
`evsStreamer.py` to downscale frames before encoding.

## License

This project is licensed under the [Apache License 2.0](LICENSE).

### Lossless compression after recording

After the frame writer drains, frames are automatically compressed individually as
`frame/images/*.pgm.gz` (gzip level 6). Resolution, Bayer phase and every pixel value
are preserved. Each restored PGM is checked against the original using its byte
count and SHA-256 before the smaller compressed copy replaces the original.
Incompressible frames and frames with compression errors retain their original PGM.
The recording remains in the finalizing state until compression ends; wait for this
state to clear before closing the app or starting another recording.

The saved-data catalog, previews and synchronized playback support mixed PGM and
PGM.gz sessions. Original audit CSV filenames and capture-time byte counts remain
unchanged; readers resolve `.pgm` references to `.pgm.gz` automatically. Actual
stored size is shown by the catalog; compression results and errors are recorded in
`frame/frame_summary.json` under `post_compression`. This applies to new recordings;
existing sessions are not automatically modified. Set `recording.postCompression:
false` in config.yaml to disable it. No extra Python package is required.

External analysis can restore the exact original PGM with Python's `gzip` module
or any gzip decompressor. For example: `gzip.open(path, "rb").read()` returns the
original PGM bytes (including its header); use `cv2.imdecode` to read the pixels.

### Compact image storage and playback folders

In **保存設定 → 画像の保存方法**, choose lossless storage (the default),
compact JPEG with half width/height (one quarter as many pixels), or compact JPEG
with quarter width/height (one sixteenth as many pixels). Apply before recording.
The selection is saved as `recording.imageStorage` (`lossless`, `compact_half`, or
`compact_quarter`) and captured in each recording's metadata.

Compact mode first records full-resolution Bayer PGM during acquisition, then
converts it to color, resizes with area interpolation and saves JPEG quality 90
when recording stops. Thus capture-time disk requirements are unchanged. A JPEG
must be written, flushed and successfully decoded at the expected dimensions
before its original PGM is removed. This mode is intentionally lossy: the original
resolution and pixel values cannot be recovered. Conversion failures leave the
original PGM in place; the viewer supports mixed PGM, PGM.gz and JPEG recordings.
Original audit filenames still resolve correctly, including in MP4 exports.

In **保存データ → 再生するフォルダー**, enter either the directory containing
sessions or one session directory, and press **フォルダーを開く**. This selection
is independent of the acquisition save directory and applies to previews, replay,
timing analysis and video exports. It lasts until the review/camera service is
restarted. Finish or cancel an active video export before switching directories.

During replay choose **フレーム＋イベント重ね合わせ** or **フレームのみ**.
For MP4 export, the **映像** selector now offers **重ね合わせ** as well as frame
only and side by side. Overlay exports use the replay controls' EVS opacity,
palette and integration window; neutral event background is transparent.
No additional spatial calibration is inferred: the existing EVS-matching frame
ROI and event orientation are used. Timestamp alignment remains estimated where
the original session did not verify synchronization. Exports contain the primary
BothView pair; an additional EVS is still displayed separately.
