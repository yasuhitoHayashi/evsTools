const API = { evs: 'http://127.0.0.1:5001', frame: 'http://127.0.0.1:5002', extraEvs: 'http://127.0.0.1:5003' };
const pageOptions = new URLSearchParams(window.location.search);
const hasExtraEvs = pageOptions.get('extra_evs') === '1';
const reviewOnly = pageOptions.get('mode') === 'review';
if (reviewOnly && pageOptions.get('frame_port') === '5004') API.frame = 'http://127.0.0.1:5004';
const bothviewRole = pageOptions.get('role');
const managedBothview = !reviewOnly && ['master', 'slave'].includes(bothviewRole);
const CONTROL_API = (window.location.origin?.startsWith('http') ? window.location.origin : 'http://127.0.0.1:5050') + '/api/bothview';
const captureApis = hasExtraEvs ? [API.evs, API.frame, API.extraEvs] : [API.evs, API.frame];
const evsApis = hasExtraEvs ? [API.evs, API.extraEvs] : [API.evs];
let startingRecording = false;
let previousExtraEvsOnline = false;
let selectedHasExtraEvs = false;
let extraPlaybackManifest = null;
let intervalTimer = null;
let recordingTimeout = null;
let recording = false;
let stoppingRecording = false;
let activeSessionId = null;
let saveLocationInitialized = false;
let imageStorageInitialized = false;
let triggerOptionsLoaded = false;
let playbackDirectoryChanged = false;
let previousFrameOnline = false;
let previousEvsOnline = false;
let previousAutoFallbackCount = 0;
let previousEvsPreviewFallbacks = 0;
let previousFramePreviewFallbacks = 0;
let capturePageActive = true;
let focusPreviewSession = null;
let focusPreviewSequence = 0;
let recordingSessions = [];
let selectedRecordingId = null;
let selectedRecordingPath = '';
let playbackManifest = null;
let playbackIndex = 0;
let playbackRunning = false;
let playbackAnimationFrame = null;
let playbackWallStart = 0;
let playbackTimelineStart = 0;
let lastPlaybackEvsMs = -Infinity;
let lastPlaybackEvsEpoch = null;
let lastPlaybackRenderAt = -Infinity;
let synchronizedPreviewManifest = null;
let synchronizedPreviewObserver = null;
let synchronizedPreviewPage = 0;
let triggerAnalysis = null;
let triggerPlotPoints = [];
let triggerPlotRange = null;
const SYNCHRONIZED_PREVIEW_PAGE_SIZE = 60;

const $ = (id) => document.getElementById(id);

function showToast(message, type = 'success') {
  const toast = document.createElement('div');
  toast.className = `toast ${type}`;
  toast.textContent = message;
  $('toastRegion').appendChild(toast);
  window.setTimeout(() => toast.remove(), 3800);
}

async function requestJson(url, options = {}) {
  const response = await fetch(url, options);
  let data;
  try { data = await response.json(); } catch { data = { message: `HTTP ${response.status}` }; }
  if (!response.ok || data.status === 'error') {
    const error = new Error(data.message || `HTTP ${response.status}`);
    error.httpStatus = response.status;
    throw error;
  }
  return data;
}

const post = (url, body) => requestJson(url, {
  method: 'POST',
  headers: body === undefined ? undefined : { 'Content-Type': 'application/json' },
  body: body === undefined ? undefined : JSON.stringify(body)
});

async function runAction(button, action) {
  button.disabled = true;
  try { await action(); } catch (error) { showToast(error.message || '操作に失敗しました。', 'error'); }
  finally { button.disabled = false; }
}

function value(id) { return $(id).value.trim(); }
function finiteNumber(id, label) {
  const rawValue = value(id);
  if (!rawValue) throw new Error(`${label}を入力してください。`);
  const number = Number(rawValue);
  if (!Number.isFinite(number)) throw new Error(`${label}を入力してください。`);
  return number;
}

function recordsDirectoryBesideHtml() {
  let path = decodeURIComponent(window.location.pathname || '');
  // file:///C:/... is exposed with a leading slash even on Windows.
  if (/^\/[A-Za-z]:\//.test(path)) path = path.slice(1);
  const directory = path.slice(0, path.lastIndexOf('/'));
  return directory ? `${directory}/records` : './records';
}

async function initializeSaveLocation() {
  $('save_location').value = recordsDirectoryBesideHtml();
  try {
    const data = await requestJson(`${API.frame}/status`);
    applyInitialSaveLocation(data);
  } catch { /* サーバー起動直後はHTML位置から求めた既定値を使う */ }
}

function applyInitialSaveLocation(data) {
  if (!saveLocationInitialized && data.save_location && document.activeElement !== $('save_location')) {
    $('save_location').value = data.save_location;
    saveLocationInitialized = true;
  }
  if (!imageStorageInitialized && data.image_storage) { $('imageStorage').value = data.image_storage; imageStorageInitialized = true; }
}

function formatBytes(bytes) {
  const value = Number(bytes) || 0;
  if (value < 1000) return `${value} B`;
  const units = ['KB', 'MB', 'GB', 'TB'];
  let scaled = value;
  let unit = 'B';
  for (const candidate of units) {
    scaled /= 1000;
    unit = candidate;
    if (scaled < 1000) break;
  }
  return `${scaled.toFixed(scaled >= 100 ? 0 : scaled >= 10 ? 1 : 2)} ${unit}`;
}

function formatSessionDate(value) {
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return '日時不明';
  return date.toLocaleString('ja-JP', {
    month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit',
    second: '2-digit', hour12: false
  });
}

function setActivePage(page) {
  const showData = page === 'data';
  capturePageActive = !showData;
  $('capturePage').hidden = showData;
  $('dataPage').hidden = !showData;
  $('captureTabButton').classList.toggle('active', !showData);
  $('dataTabButton').classList.toggle('active', showData);
  $('captureTabButton').toggleAttribute('aria-current', !showData);
  $('dataTabButton').toggleAttribute('aria-current', showData);
  if (showData) loadRecordings();
  else {
    pausePlayback();
    reconnectVideo('evsVideo', `${API.evs}/video_feed`);
    reconnectVideo('frameVideo', `${API.frame}/video_feed`);
    if (hasExtraEvs) reconnectVideo('extraEvsVideo', `${API.extraEvs}/video_feed`);
  }
  syncCaptureActivity();
}

function isCaptureUiActive() {
  return !reviewOnly && capturePageActive && document.visibilityState === 'visible';
}

async function syncCaptureActivity() {
  if (reviewOnly) return;
  const active = isCaptureUiActive();
  if (!active) {
    if ($('videoDialog').open) $('videoDialog').close();
    releaseFocusPreview();
  }
  await Promise.allSettled([
    ...captureApis.map(api => post(`${api}/set_capture_active`, { active })),
    active ? refreshFocusPreview() : Promise.resolve()
  ]);
}

function sendFocusPreview(session, active) {
  return requestJson(`${session.api}/set_focus_preview`, {
    method: 'POST', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({active, lease_id: session.leaseId}), keepalive: !active
  });
}

function releaseFocusPreview() {
  const session = focusPreviewSession;
  focusPreviewSession = null;
  $('dialogVideo').removeAttribute('src');
  // Expiring leases also restore normal quality after a closed tab or lost connection.
  return session ? sendFocusPreview(session, false).catch(() => {}) : Promise.resolve();
}

async function refreshFocusPreview() {
  const session = focusPreviewSession;
  if (!session || session.pending) return;
  session.pending = true;
  try {
    const data = await sendFocusPreview(session, true);
    if (focusPreviewSession !== session) {
      await sendFocusPreview(session, false).catch(() => {});
      return;
    }
    if (!data.preview?.focus_active) throw new Error('高解像度表示を確認できません。');
    if (!session.ready) {
      $('dialogVideo').src = `${session.api}/video_feed?focus_preview=${session.leaseId}`;
      session.ready = true;
    }
    $('dialogStatus').textContent = '高解像度・最大10 fps · 録画とほかの画面の設定はそのまま';
  } catch (error) {
    if (focusPreviewSession === session) {
      $('dialogStatus').textContent = `通常画質で表示中 · 高解像度へ切り替えられません: ${error.message}`;
      $('dialogVideo').src = session.normalSource;
      session.ready = false;
    }
  } finally {
    session.pending = false;
  }
}

async function openFocusPreview(image) {
  const api = {evsVideo: API.evs, frameVideo: API.frame, extraEvsVideo: API.extraEvs}[image.id];
  if (!api || !isCaptureUiActive()) return;
  releaseFocusPreview();
  focusPreviewSession = {
    api, leaseId: `${Date.now().toString(36)}-${Math.random().toString(36).slice(2)}-${++focusPreviewSequence}`,
    normalSource: image.src, ready: false, pending: false
  };
  $('dialogVideo').src = image.src;
  $('dialogTitle').textContent = `${image.alt} · ピント調整`;
  $('dialogStatus').textContent = '高解像度へ切り替え中…';
  $('dialogBody').classList.toggle('pixel-view', false);
  $('dialogZoomButton').textContent = '等倍で見る';
  $('dialogZoomButton').setAttribute('aria-pressed', 'false');
  if (!$('videoDialog').open) $('videoDialog').showModal();
  await refreshFocusPreview();
}

function connectionStateLabel(connection) {
  if (connection.state === 'retry_paused') return '待機（撮影タブ外）';
  return connection.state || 'offline';
}

function renderRecordingList() {
  const query = value('recordingSearch').toLowerCase();
  const filtered = recordingSessions.filter((session) =>
    `${session.session_id} ${session.started_utc}`.toLowerCase().includes(query));
  $('recordingList').replaceChildren();
  if (!filtered.length) {
    const empty = document.createElement('div');
    empty.className = 'session-list-empty';
    empty.textContent = recordingSessions.length ? '条件に一致するセッションはありません。' : '保存済みセッションはありません。';
    $('recordingList').appendChild(empty);
    return;
  }
  for (const session of filtered) {
    const button = document.createElement('button');
    button.type = 'button';
    button.className = `session-item${session.session_id === selectedRecordingId ? ' active' : ''}`;
    const heading = document.createElement('span');
    heading.className = 'session-item-heading';
    const title = document.createElement('strong');
    title.textContent = session.session_id;
    const date = document.createElement('time');
    date.textContent = formatSessionDate(session.started_utc);
    heading.append(title, date);
    const meta = document.createElement('span');
    meta.className = 'session-item-meta';
    meta.textContent = `${Number(session.duration_seconds || 0).toFixed(1)} s · ${session.saved_frames || 0} frames · edge ${session.reference_edges || 0}`;
    const badge = document.createElement('span');
    const lossTotal = Number(session.losses?.total || 0);
    badge.className = `quality-badge${lossTotal ? ' loss' : (!session.complete ? ' incomplete' : '')}`;
    const unpaired = Number(session.losses?.frames_without_trigger || 0);
    badge.textContent = lossTotal ? `画像保存 要確認 ${lossTotal}件` :
      (!session.complete ? '記録未完了' : (unpaired ? `画像保存OK · 同期未確定 ${unpaired}枚` : '画像保存OK · 同期は推定'));
    button.append(heading, meta, badge);
    button.addEventListener('click', () => selectRecording(session.session_id));
    $('recordingList').appendChild(button);
  }
}

async function loadRecordings(preferredSession = null) {
  $('recordingRootMeta').textContent = '保存先を読み込み中…';
  try {
    const data = await requestJson(`${API.frame}/recordings`);
    if (document.activeElement !== $('playbackDirectory')) $('playbackDirectory').value = data.save_location || '';
    recordingSessions = (data.sessions || []).filter(session =>
      hasExtraEvs ? session.kind === 'both_evs' : ['both', 'both_evs'].includes(session.kind));
    $('recordingRootMeta').textContent = `${data.save_location} · ${recordingSessions.length} セッション`;
    renderRecordingList();
    const selectedStillExists = recordingSessions.some((item) => item.session_id === selectedRecordingId);
    if (!selectedStillExists) selectedRecordingId = null;
    if (!selectedRecordingId && recordingSessions.length) {
      const requestedSession = preferredSession || (!playbackDirectoryChanged && pageOptions.get('session'));
      const selected = recordingSessions.find(s => s.session_id === requestedSession);
      if (requestedSession && !selected) throw new Error('指定したセッションがこのBothViewに見つかりません。');
      await selectRecording((selected || recordingSessions[0]).session_id);
    } else if (!recordingSessions.length) {
      $('dataEmpty').hidden = false;
      $('dataDetail').hidden = true;
    }
  } catch (error) {
    $('recordingRootMeta').textContent = '保存先を取得できません';
    $('recordingList').replaceChildren();
    const empty = document.createElement('div');
    empty.className = 'session-list-empty';
    empty.textContent = error.message;
    $('recordingList').appendChild(empty);
  }
}

function pausePlayback() {
  playbackRunning = false;
  if (playbackAnimationFrame !== null) window.cancelAnimationFrame(playbackAnimationFrame);
  playbackAnimationFrame = null;
  $('playbackPlayButton').textContent = '▶ 再生';
}

function resetPlayback() {
  extraPlaybackManifest = null;
  selectedHasExtraEvs = false;
  $('extraEvsPlayback').hidden = true;
  $('extraEvsPlaybackImage').removeAttribute('src');
  pausePlayback();
  playbackDirectoryChanged = true;
  playbackManifest = null;
  synchronizedPreviewManifest = null;
  synchronizedPreviewPage = 0;
  if (synchronizedPreviewObserver) synchronizedPreviewObserver.disconnect();
  synchronizedPreviewObserver = null;
  $('previewPreviousButton').disabled = true;
  $('previewNextButton').disabled = true;
  playbackIndex = 0;
  lastPlaybackEvsMs = -Infinity;
  lastPlaybackEvsEpoch = null;
  $('playbackPlaceholder').hidden = false;
  $('playbackContent').hidden = true;
  $('playbackMessage').textContent = 'EVS RAWと保存フレームを同じ時刻で再生します。';
  $('preparePlaybackButton').hidden = false;
  $('playbackEvsImage').removeAttribute('src');
  $('playbackFrameImage').removeAttribute('src');
  triggerAnalysis = null;
  triggerPlotPoints = [];
  triggerPlotRange = null;
  $('triggerPlaybackCursor').hidden = true;
}

function triggerTimeMs(item) {
  if (Number.isFinite(Number(item.host_relative_ms))) return Number(item.host_relative_ms);
  return Number(item.sequence || 0) * Number(triggerAnalysis?.expected_period_ms || 0);
}

function updateTriggerPlaybackCursor(relativeMs) {
  const cursor = $('triggerPlaybackCursor');
  if (!triggerPlotRange || !Number.isFinite(relativeMs)) { cursor.hidden = true; return; }
  const ratio = Math.max(0, Math.min(1,
    (relativeMs - triggerPlotRange.xMin) / Math.max(1e-9, triggerPlotRange.xMax - triggerPlotRange.xMin)));
  cursor.style.left = `${triggerPlotRange.canvasLeft + triggerPlotRange.plotLeft + ratio * triggerPlotRange.plotWidth}px`;
  cursor.hidden = false;
}

function renderTriggerChart() {
  if (!triggerAnalysis?.available) return;
  const canvas = $('triggerTimingChart');
  const bounds = canvas.getBoundingClientRect();
  const width = Math.max(320, Math.round(bounds.width));
  const height = Math.max(180, Math.round(bounds.height));
  const dpr = Math.min(2, window.devicePixelRatio || 1);
  canvas.width = Math.round(width * dpr);
  canvas.height = Math.round(height * dpr);
  const context = canvas.getContext('2d');
  context.scale(dpr, dpr);
  context.clearRect(0, 0, width, height);
  const margin = {left: 48, right: 14, top: 10, bottom: 25};
  const plotWidth = width - margin.left - margin.right;
  const plotHeight = height - margin.top - margin.bottom;
  const intervals = triggerAnalysis.intervals || [];
  const times = intervals.map(triggerTimeMs);
  const xMin = Math.min(0, ...times);
  const xMax = Math.max(xMin + 1, ...times);
  const expected = Number(triggerAnalysis.expected_period_ms) || 1;
  const yMax = Math.max(expected * 1.8, Number(triggerAnalysis.upper_period_ms) * 1.2, 0.1);
  const x = value => margin.left + (value - xMin) / (xMax - xMin) * plotWidth;
  const y = value => margin.top + (1 - Math.min(yMax, Math.max(0, value)) / yMax) * plotHeight;

  context.fillStyle = '#15181a';
  context.fillRect(margin.left, margin.top, plotWidth, plotHeight);
  context.fillStyle = 'rgba(72,213,151,.08)';
  context.fillRect(margin.left, y(Number(triggerAnalysis.upper_period_ms)), plotWidth,
    y(Number(triggerAnalysis.lower_period_ms)) - y(Number(triggerAnalysis.upper_period_ms)));
  context.strokeStyle = '#303638'; context.lineWidth = 1;
  context.fillStyle = '#7f898a'; context.font = '10px ui-monospace, monospace';
  for (let step = 0; step <= 4; step += 1) {
    const value = yMax * step / 4;
    const py = y(value);
    context.beginPath(); context.moveTo(margin.left, py); context.lineTo(width - margin.right, py); context.stroke();
    context.fillText(`${value.toFixed(value < 10 ? 2 : 1)}`, 4, py + 3);
  }
  context.strokeStyle = '#d5dbda'; context.setLineDash([5, 4]);
  context.beginPath(); context.moveTo(margin.left, y(expected)); context.lineTo(width - margin.right, y(expected)); context.stroke();
  context.setLineDash([]);

  const colors = {normal: '#75808b', early: '#55c2d0', late: '#f4be5b', missing_suspected: '#ff6474'};
  triggerPlotPoints = [];
  intervals.forEach(item => {
    const px = x(triggerTimeMs(item));
    const py = y(Number(item.interval_ms));
    context.fillStyle = colors[item.status] || colors.normal;
    context.beginPath();
    context.arc(px, py, item.status === 'normal' ? 1.4 : 3.2, 0, Math.PI * 2);
    context.fill();
    triggerPlotPoints.push({x: px, y: py, item});
  });
  context.fillStyle = '#7f898a';
  context.fillText('Δt ms', 4, 10);
  context.fillText(`${(xMin / 1000).toFixed(1)} s`, margin.left, height - 5);
  const endLabel = `${(xMax / 1000).toFixed(1)} s`;
  context.fillText(endLabel, width - margin.right - context.measureText(endLabel).width, height - 5);
  triggerPlotRange = {
    xMin, xMax, plotLeft: margin.left, plotWidth,
    canvasLeft: canvas.offsetLeft,
  };
  if (playbackManifest?.frames?.[playbackIndex]) {
    updateTriggerPlaybackCursor(playbackManifest.frames[playbackIndex].relative_ms);
  }
}

function nearestTriggerPoint(event) {
  if (!triggerPlotPoints.length) return null;
  const rect = $('triggerTimingChart').getBoundingClientRect();
  const px = event.clientX - rect.left;
  return triggerPlotPoints.reduce((best, point) =>
    Math.abs(point.x - px) < Math.abs(best.x - px) ? point : best, triggerPlotPoints[0]);
}

async function seekToTrigger(item) {
  if (!item) return;
  if (!playbackManifest?.frames?.length) await preparePlayback();
  if (!playbackManifest?.frames?.length) return;
  const target = Math.max(0, triggerTimeMs(item));
  const frames = playbackManifest.frames;
  let low = 0, high = frames.length - 1;
  while (low < high) {
    const middle = Math.floor((low + high) / 2);
    if (frames[middle].relative_ms < target) low = middle + 1; else high = middle;
  }
  if (low > 0 && Math.abs(frames[low - 1].relative_ms - target) < Math.abs(frames[low].relative_ms - target)) low -= 1;
  pausePlayback();
  renderPlaybackFrame(low, true);
}

function anomalyLabel(status) {
  return {early: '早すぎ', late: '遅延', missing_suspected: '欠落疑い'}[status] || status;
}

function renderTriggerAnalysis(analysis) {
  triggerAnalysis = analysis;
  $('triggerDiagnosticPanel').hidden = !analysis.available;
  $('triggerDiagnosticEmpty').hidden = analysis.available;
  if (!analysis.available) {
    $('triggerDiagnosticEmpty').textContent = analysis.reason || 'トリガー情報を解析できません。';
    $('triggerDiagnosticRange').textContent = '解析対象なし';
    return;
  }
  $('triggerExpectedMetric').textContent = `${Number(analysis.expected_period_ms).toFixed(3)} ms / ${Number(analysis.expected_frequency_hz).toFixed(2)} Hz`;
  $('triggerJitterMetric').textContent = `±${Number(analysis.p95_deviation_us).toFixed(0)} µs`;
  $('triggerAnomalyMetric').textContent = `${analysis.anomaly_count} / ${analysis.interval_count}`;
  $('triggerMissingMetric').textContent = analysis.estimated_missing_edges;
  $('triggerDiagnosticRange').textContent = `正常範囲 ${Number(analysis.lower_period_ms).toFixed(3)}–${Number(analysis.upper_period_ms).toFixed(3)} ms · 自動判定`;
  const list = $('triggerAnomalyList');
  list.replaceChildren();
  const anomalies = analysis.anomalies || [];
  if (!anomalies.length) {
    const empty = document.createElement('div');
    empty.className = 'session-list-empty'; empty.textContent = '異常なトリガー間隔は検出されませんでした。';
    list.append(empty);
  } else {
    anomalies.slice(0, 200).forEach(item => {
      const button = document.createElement('button');
      button.type = 'button'; button.className = 'trigger-anomaly-item';
      const time = Number.isFinite(Number(item.host_relative_ms)) ? `${(Number(item.host_relative_ms) / 1000).toFixed(3)} s` : `#${item.trigger_index}`;
      const missing = item.estimated_missing ? ` · ${item.estimated_missing} edge欠落推定` : '';
      button.innerHTML = `<span>${time}</span><span>${Number(item.interval_ms).toFixed(3)} ms</span><span>${Number(item.deviation_us) >= 0 ? '+' : ''}${Number(item.deviation_us).toFixed(0)} µs</span><span class="${item.status}">${anomalyLabel(item.status)}${missing}</span>`;
      button.addEventListener('click', () => seekToTrigger(item).catch(error => showToast(error.message, 'error')));
      list.append(button);
    });
    if (anomalies.length > 200) {
      const note = document.createElement('div'); note.className = 'session-list-empty';
      note.textContent = `先頭200件を表示（全${anomalies.length}件）`; list.append(note);
    }
  }
  window.requestAnimationFrame(renderTriggerChart);
}

async function loadTriggerAnalysis(sessionId) {
  $('triggerDiagnosticPanel').hidden = true;
  $('triggerDiagnosticEmpty').hidden = false;
  $('triggerDiagnosticEmpty').textContent = 'トリガー間隔を解析中…';
  $('triggerDiagnosticRange').textContent = '基準周期を解析中…';
  try {
    const data = await requestJson(`${API.frame}/recordings/${encodeURIComponent(sessionId)}/trigger-analysis`);
    if (selectedRecordingId !== sessionId) return;
    renderTriggerAnalysis(data.analysis);
  } catch (error) {
    if (selectedRecordingId !== sessionId) return;
    renderTriggerAnalysis({available: false, reason: error.message});
  }
}

function playbackPalette() {
  return $('playbackPalette').value || 'mono';
}

function eventOverlayUrl(sessionId, frame, width, maxEvents) {
  const windowUs = Number($('playbackWindow').value) || 33000;
  return `${API.frame}/recordings/${encodeURIComponent(sessionId)}/events/${frame.stream_epoch}/${frame.raw_time_us}.png` +
    `?window_us=${windowUs}&width=${width}&max_events=${maxEvents}&palette=${playbackPalette()}`;
}

function playbackEvsSettings() {
  return {
    light: { fps: 5, maxEvents: 20000 },
    standard: { fps: 10, maxEvents: 50000 },
    dense: { fps: 15, maxEvents: 100000 },
    all: { fps: 0, maxEvents: 0 }
  }[$('playbackEvsLoad').value] || { fps: 10, maxEvents: 50000 };
}

async function loadExtraPlayback(sessionId) {
  if (!selectedHasExtraEvs || extraPlaybackManifest?.session_id === sessionId) return;
  $('extraEvsPlayback').hidden = false;
  try {
    const data = await requestJson(`${API.frame}/recordings/${encodeURIComponent(sessionId)}/evs/evs_b/playback`);
    if (selectedRecordingId !== sessionId) return;
    extraPlaybackManifest = data.playback;
  } catch (error) {
    if (selectedRecordingId === sessionId) $('extraEvsPlaybackMeta').textContent = `追加EVSを読み込めません: ${error.message}`;
  }
}

function renderExtraPlayback(frame, sessionId) {
  if (!selectedHasExtraEvs) return;
  $('extraEvsPlayback').hidden = false;
  const manifest = extraPlaybackManifest;
  if (!manifest || manifest.session_id !== sessionId) return;
  // RAW reader shifts each file to its own first timestamp. This is only a host-time estimate.
  const elapsedUs = Math.round((frame.host_utc_ns - manifest.started_utc_ns) / 1000);
  const segment = (manifest.segments || []).find(item => elapsedUs >= item.start_us && elapsedUs < item.end_us);
  if (!manifest.started_utc_ns || !frame.host_utc_ns || !segment || elapsedUs < 0 || elapsedUs >= manifest.duration_us) {
    $('extraEvsPlaybackImage').removeAttribute('src');
    $('extraEvsPlaybackMeta').textContent = '追加EVSの記録範囲外、または時刻情報なし';
    return;
  }
  const rawTimeUs = Math.max(0, elapsedUs - segment.start_us);
  $('extraEvsPlaybackImage').src = `${API.frame}/recordings/${encodeURIComponent(sessionId)}/evs/evs_b/${segment.epoch}/${rawTimeUs}.jpg` +
    `?window_us=${Number($('playbackWindow').value) || 33000}&width=640&palette=${playbackPalette()}`;
  $('extraEvsPlaybackMeta').textContent = `記録開始から ${(elapsedUs / 1e6).toFixed(3)} s · 区間 ${segment.epoch} · PC記録時刻からの推定`;
}

function renderPlaybackFrame(index, forceEvs = false) {
  if (!playbackManifest?.frames?.length) return;
  playbackIndex = Math.max(0, Math.min(Number(index) || 0, playbackManifest.frames.length - 1));
  const frame = playbackManifest.frames[playbackIndex];
  const sessionId = playbackManifest.session_id;
  $('playbackSlider').value = playbackIndex;
  $('playbackFrameImage').src = `${API.frame}/recordings/${encodeURIComponent(sessionId)}/preview/${encodeURIComponent(frame.filename)}`;
  $('playbackEvsImage').style.visibility = value('playbackDisplay') === 'frame' ? 'hidden' : 'visible';
  const evsSettings = playbackEvsSettings();
  const evsIntervalMs = evsSettings.fps ? 1000 / evsSettings.fps : 0;
  const updateEvs = forceEvs || !playbackRunning || frame.stream_epoch !== lastPlaybackEvsEpoch ||
    frame.relative_ms - lastPlaybackEvsMs >= evsIntervalMs - 0.5;
  if (updateEvs) {
    $('playbackEvsImage').src = eventOverlayUrl(sessionId, frame, 960, evsSettings.maxEvents);
    renderExtraPlayback(frame, sessionId);
    lastPlaybackEvsMs = frame.relative_ms;
    lastPlaybackEvsEpoch = frame.stream_epoch;
  }
  $('playbackTime').textContent = `${(frame.relative_ms / 1000).toFixed(3)} / ${(playbackManifest.duration_ms / 1000).toFixed(3)} s`;
  const syncLabel = {
    paired_trigger: '旧形式のTrigger対応（精度未検証）',
    trigger_candidate: 'Trigger対応候補（開始位置は推定）',
    host_time_interpolated: 'ホスト時刻補間',
    segment_time_estimated: 'RAW開始時刻から概算'
  }[frame.sync_mode] || '同期情報なし';
  const anchorText = Number.isFinite(Number(frame.trigger_anchor_distance_ms))
    ? ` · anchor ${Number(frame.trigger_anchor_distance_ms).toFixed(1)} ms` : '';
  $('playbackFrameMeta').textContent =
    `seq ${String(frame.sequence).padStart(6, '0')} · camera ID ${frame.camera_frame_id || '—'} · ` +
    `EVS ${frame.raw_time_us} µs · epoch ${frame.stream_epoch} · ${syncLabel}${anchorText}`;
  updateTriggerPlaybackCursor(frame.relative_ms);
}

function playbackTick(now) {
  if (!playbackRunning || !playbackManifest) return;
  const speed = Number($('playbackSpeed').value) || 1;
  const targetMs = playbackTimelineStart + (now - playbackWallStart) * speed;
  const frames = playbackManifest.frames;
  let nextIndex = playbackIndex;
  while (nextIndex + 1 < frames.length && frames[nextIndex + 1].relative_ms <= targetMs) {
    nextIndex += 1;
  }
  const finalFrame = nextIndex >= frames.length - 1;
  if (nextIndex !== playbackIndex && (now - lastPlaybackRenderAt >= 1000 / 30 || finalFrame)) {
    renderPlaybackFrame(nextIndex);
    lastPlaybackRenderAt = now;
  }
  if (playbackIndex >= frames.length - 1 && targetMs >= playbackManifest.duration_ms) {
    pausePlayback();
    return;
  }
  playbackAnimationFrame = window.requestAnimationFrame(playbackTick);
}

function togglePlayback() {
  if (!playbackManifest?.frames?.length) return;
  if (playbackRunning) {
    pausePlayback();
    return;
  }
  if (playbackIndex >= playbackManifest.frames.length - 1) renderPlaybackFrame(0);
  playbackRunning = true;
  playbackWallStart = performance.now();
  playbackTimelineStart = playbackManifest.frames[playbackIndex].relative_ms;
  lastPlaybackRenderAt = -Infinity;
  $('playbackPlayButton').textContent = 'Ⅱ 一時停止';
  playbackAnimationFrame = window.requestAnimationFrame(playbackTick);
}

async function preparePlayback() {
  if (!selectedRecordingId) throw new Error('再生するセッションを選択してください。');
  pausePlayback();
  $('playbackMessage').textContent = '同期時刻とEVS RAWを読み込み中…';
  $('preparePlaybackButton').hidden = true;
  try {
    if (synchronizedPreviewManifest?.session_id === selectedRecordingId) {
      playbackManifest = synchronizedPreviewManifest;
    } else {
      const data = await requestJson(
        `${API.frame}/recordings/${encodeURIComponent(selectedRecordingId)}/playback`);
      if (selectedRecordingId !== data.playback.session_id) return;
      playbackManifest = data.playback;
    }
    await loadExtraPlayback(playbackManifest.session_id);
    if (selectedRecordingId !== playbackManifest?.session_id) return;
    playbackIndex = 0;
    $('playbackSlider').max = Math.max(0, playbackManifest.frames.length - 1);
    $('playbackPlaceholder').hidden = true;
    $('playbackContent').hidden = false;
    renderPlaybackFrame(0, true);
  } catch (error) {
    $('playbackMessage').textContent = error.message;
    $('preparePlaybackButton').hidden = false;
    throw error;
  }
}

function refreshSynchronizedPreviewEvents() {
  document.querySelectorAll('.saved-preview .event-overlay').forEach((image) => {
    if (image.dataset.loaded === 'true') {
      image.src = eventOverlayUrl(
        image.dataset.sessionId,
        {
          stream_epoch: image.dataset.epoch,
          raw_time_us: image.dataset.rawTimeUs
        },
        360,
        12000
      );
    }
  });
}

function renderSynchronizedPreviews(manifest, page = synchronizedPreviewPage) {
  if (synchronizedPreviewObserver) synchronizedPreviewObserver.disconnect();
  $('savedPreviewGrid').replaceChildren();
  const pageCount = Math.max(1, Math.ceil(manifest.frames.length / SYNCHRONIZED_PREVIEW_PAGE_SIZE));
  synchronizedPreviewPage = Math.max(0, Math.min(Number(page) || 0, pageCount - 1));
  const start = synchronizedPreviewPage * SYNCHRONIZED_PREVIEW_PAGE_SIZE;
  const end = Math.min(manifest.frames.length, start + SYNCHRONIZED_PREVIEW_PAGE_SIZE);
  $('dataPreviewMeta').textContent = `${start + 1}–${end} / ${manifest.frames.length}`;
  $('previewPreviousButton').disabled = synchronizedPreviewPage === 0;
  $('previewNextButton').disabled = synchronizedPreviewPage >= pageCount - 1;
  synchronizedPreviewObserver = new IntersectionObserver((entries) => {
    entries.forEach((entry) => {
      if (!entry.isIntersecting) return;
      const image = entry.target;
      image.src = eventOverlayUrl(
        image.dataset.sessionId,
        {stream_epoch: image.dataset.epoch, raw_time_us: image.dataset.rawTimeUs},
        360,
        12000
      );
      image.dataset.loaded = 'true';
      synchronizedPreviewObserver.unobserve(image);
    });
  }, {rootMargin: '500px 0px'});
  const fragment = document.createDocumentFragment();
  manifest.frames.slice(start, end).forEach((frame, localIndex) => {
    const figure = document.createElement('div');
    figure.className = 'saved-preview synchronized';
    const stage = document.createElement('div');
    stage.className = 'saved-preview-stage';
    const frameImage = document.createElement('img');
    frameImage.loading = 'lazy';
    frameImage.alt = `Frame seq ${frame.sequence}`;
    frameImage.src = `${API.frame}/recordings/${encodeURIComponent(manifest.session_id)}/preview/${encodeURIComponent(frame.filename)}`;
    const eventImage = document.createElement('img');
    eventImage.className = 'event-overlay';
    eventImage.alt = `EVS seq ${frame.sequence}`;
    eventImage.dataset.sessionId = manifest.session_id;
    eventImage.dataset.epoch = frame.stream_epoch;
    eventImage.dataset.rawTimeUs = frame.raw_time_us;
    stage.append(frameImage, eventImage);
    stage.addEventListener('click', () => {
      playbackManifest = manifest;
      $('playbackPlaceholder').hidden = true;
      $('playbackContent').hidden = false;
      $('playbackSlider').max = manifest.frames.length - 1;
      renderPlaybackFrame(start + localIndex, true);
    });
    const caption = document.createElement('span');
    caption.textContent = `seq ${String(frame.sequence).padStart(6, '0')} · ${frame.relative_ms.toFixed(3)} ms`;
    figure.append(stage, caption);
    fragment.appendChild(figure);
    synchronizedPreviewObserver.observe(eventImage);
  });
  $('savedPreviewGrid').appendChild(fragment);
}

async function loadSynchronizedPreviews(sessionId) {
  try {
    const data = await requestJson(
      `${API.frame}/recordings/${encodeURIComponent(sessionId)}/playback`);
    if (selectedRecordingId !== sessionId) return;
    synchronizedPreviewManifest = data.playback;
    synchronizedPreviewPage = 0;
    renderSynchronizedPreviews(data.playback, 0);
  } catch (error) {
    if (selectedRecordingId !== sessionId) return;
    $('dataPreviewMeta').textContent = '同期プレビューを生成できません';
    $('savedPreviewGrid').textContent = error.message;
  }
}

async function selectRecording(sessionId) {
  if (selectedRecordingId !== sessionId) resetPlayback();
  selectedRecordingId = sessionId;
  renderRecordingList();
  $('dataEmpty').hidden = false;
  $('dataEmpty').textContent = 'セッションを読み込み中…';
  $('dataDetail').hidden = true;
  try {
    const data = await requestJson(`${API.frame}/recordings/${encodeURIComponent(sessionId)}`);
    if (selectedRecordingId !== sessionId) return;
    const session = data.session;
    selectedHasExtraEvs = Boolean(session.evs_sources?.evs_b);
    if (selectedHasExtraEvs) loadExtraPlayback(sessionId);
    const frame = session.frame || {};
    const sync = session.synchronization || {};
    const losses = session.losses || {};
    const roi = session.recording_roi || {};
    selectedRecordingPath = session.path || '';
    $('dataSessionTitle').textContent = session.session_id;
    $('dataSessionPath').textContent = selectedRecordingPath;
    $('dataDurationMetric').textContent = `${Number(session.duration_seconds || 0).toFixed(1)} s`;
    $('dataFrameMetric').textContent = frame.saved_frames || 0;
    $('dataTriggerMetric').textContent = sync.reference_trigger_edges || 0;
    $('dataMatchedMetric').textContent = `${sync.matched || 0} / ${sync.frame_events || 0}`;
    $('dataRoiMetric').textContent = roi.width && roi.height ? `${roi.width}×${roi.height}` : '—';
    $('dataLossMetric').textContent = losses.total || 0;
    $('dataLossMetricBox').classList.toggle('alert', Boolean(losses.total));
    $('dataSyncMeta').textContent = `同期照合の未確定 ${sync.frames_without_trigger || 0}枚 · ` +
      `対応範囲内の未対応トリガー ${losses.internal_unmatched_triggers ?? losses.unmatched_triggers ?? 0}個 · ` +
      `対応範囲外のトリガー ${losses.boundary_triggers || 0}個（画像の欠落数には含めません） · 開始位置は推定、絶対精度は未検証`;
    $('dataPreviewMeta').textContent = '同期情報を読み込み中…';
    $('dataSizeMeta').textContent = `合計 ${formatBytes(session.total_size_bytes)}`;
    $('savedPreviewGrid').replaceChildren();
    loadSynchronizedPreviews(session.session_id);
    loadTriggerAnalysis(session.session_id);
    loadVideoExports(session.session_id);
    $('dataFileList').replaceChildren(...session.files.map((file) => {
      const row = document.createElement('div');
      row.className = 'file-row';
      const path = document.createElement('span');
      path.textContent = file.path;
      const count = document.createElement('span');
      count.textContent = file.count === null || file.count === undefined ? '—' : `${file.count.toLocaleString()} ${file.path.includes('*') ? 'files' : file.path.endsWith('.csv') ? 'rows' : 'file'}`;
      const size = document.createElement('span');
      size.textContent = formatBytes(file.size_bytes);
      row.append(path, count, size);
      return row;
    }));
    $('dataEmpty').hidden = true;
    $('dataDetail').hidden = false;
  } catch (error) {
    $('dataEmpty').textContent = error.message;
    showToast(error.message, 'error');
  }
}

async function setImageStorage() {
  imageStorageInitialized = true;
  const data = await post(`${API.frame}/set_image_storage`, {mode: value('imageStorage')});
  showToast('次の録画から画像の保存方法を変更します。');
  return data;
}

async function applyPlaybackDirectory() {
  if (exportIsBusy()) throw new Error('動画出力が終わってから変更してください。');
  const data = await post(`${API.frame}/playback-directory`, {path: value('playbackDirectory')});
  pausePlayback();
  playbackManifest = null;
  synchronizedPreviewManifest = null;
  selectedRecordingId = null;
  selectedRecordingPath = null;
  exportSource = null;
  exportSourceSession = null;
  exportJob = null;
  if (exportPollTimer) clearTimeout(exportPollTimer);
  $('playbackFrameImage').removeAttribute('src');
  $('playbackEvsImage').removeAttribute('src');
  $('dataDetail').hidden = true;
  $('dataEmpty').hidden = false;
  await loadRecordings(data.session_id);
  showToast('再生フォルダーを変更しました。');
}

async function updateSave() {
  saveLocationInitialized = true;
  const saveLocation = value('save_location');
  if (!saveLocation) throw new Error('保存先フォルダを入力してください。');
  const payload = { save_location: saveLocation, save_filename: value('save_filename') };
  if (managedBothview) {
    const data = await post(`${CONTROL_API}/action`, {action:'save', ...payload});
    showToast('保存設定を反映しました。');
    return data;
  }
  const results = await Promise.all(captureApis.map(api => post(`${api}/set_save`, payload)));
  showToast(hasExtraEvs ? '保存設定を反映しました（BothView + EVS）' : '保存設定を反映しました（EVS / Frame）');
  return results;
}

function displayBias(bias, extra = false) {
  const prefix = extra ? 'extra_bias_' : 'bias_';
  const values = bias.values || {};
  for (const suffix of ['on', 'off']) {
    const name = `bias_diff_${suffix}`, input = $(prefix + suffix);
    input.value = values[name] ?? '';
    const range = bias.ranges?.[name];
    input.disabled = !range?.modifiable;
    if (range) { input.min = range.min; input.max = range.max; }
  }
  const ranges = bias.ranges || {};
  const rangeText = ['on', 'off'].map(suffix => {
    const range = ranges[`bias_diff_${suffix}`];
    return range ? `${suffix.toUpperCase()} ${range.min}〜${range.max}` : '';
  }).filter(Boolean).join(' / ');
  $(extra ? 'extraBiasReadback' : 'biasReadback').textContent =
    `SDK現在値 ON=${values.bias_diff_on ?? '—'} / OFF=${values.bias_diff_off ?? '—'} · 設定範囲 ${rangeText}`;
}

async function readCameraBias(extra = false) {
  const label = $(extra ? 'extraBiasReadback' : 'biasReadback');
  try {
    const data = await requestJson(`${extra ? API.extraEvs : API.evs}/get_bias`);
    displayBias(data.bias, extra);
  } catch (error) {
    label.textContent = `現在値を取得できません: ${error.message}`;
    throw error;
  }
}

async function setCameraBias(extra = false) {
  const prefix = extra ? 'extra_bias_' : 'bias_';
  const payload = { bias_diff_on: finiteNumber(prefix + 'on', 'Diff ON'), bias_diff_off: finiteNumber(prefix + 'off', 'Diff OFF') };
  if (!Object.values(payload).every(Number.isInteger)) throw new Error('Biasは整数で指定してください。');
  try {
    const data = await post(`${extra ? API.extraEvs : API.evs}/set_bias`, payload);
    displayBias(data.bias, extra);
    showToast(`${extra ? '追加EVS' : 'BothView側EVS'}: ${data.message}`);
  } catch (error) {
    // A rejected partial update must never leave requested values looking applied.
    await readCameraBias(extra).catch(() => {});
    throw error;
  }
}

const setBias = () => setCameraBias(false);
const setExtraBias = () => setCameraBias(true);
const readBias = () => readCameraBias(false);
const readExtraBias = () => readCameraBias(true);

async function reconnectEvs() {
  const data = await post(`${API.evs}/reconnect`);
  showToast(data.message);
  $('evsConnectionMeta').textContent = 'EVS · reconnecting';
}

async function reconnectExtraEvs() {
  const data = await post(`${API.extraEvs}/reconnect`);
  showToast(data.message);
  $('extraEvsConnectionMeta').textContent = '追加EVS · 再接続中';
}

async function setPreview() {
  const payload = {
    preset: value('preview_preset'),
    auto_degrade: $('preview_auto_degrade').checked
  };
  const frameResult = await post(`${API.frame}/set_preview`, { ...payload, persist: true });
  await Promise.all(evsApis.map(api => post(`${api}/set_preview`, { ...payload, persist: false })));
  showToast(frameResult.message.replace('Frame', '全カメラの'));
}

async function setTrigger() {
  const data = await post(`${API.frame}/set_external_trigger`, {
    enabled: $('frame_trigger_enabled').checked,
    source: value('trigger_source'),
    activation: value('trigger_activation')
  });
  showToast(data.message);
  applyTriggerConfiguration(data.configuration);
}

function populateSelect(id, entries, selected) {
  const select = $(id);
  select.replaceChildren(...entries.map((entry) => {
    const option = document.createElement('option');
    option.value = option.textContent = entry;
    return option;
  }));
  if (entries.includes(selected)) select.value = selected;
}

function applyTriggerConfiguration(configuration = {}, updateInputs = true) {
  const enabled = Boolean(configuration.enabled);
  if (updateInputs) {
    $('frame_trigger_enabled').checked = enabled;
    if (configuration.source) $('trigger_source').value = configuration.source;
    if (configuration.activation) $('trigger_activation').value = configuration.activation;
  }
  $('fps_manual_value').disabled = enabled;
  $('fpsButton').disabled = enabled;
  $('fpsTriggerHelp').hidden = !enabled;
}

async function loadTriggerOptions() {
  try {
    const data = await requestJson(`${API.frame}/trigger_options`);
    populateSelect('trigger_source', data.sources || [], data.configuration?.source);
    populateSelect('trigger_activation', data.activations || [], data.configuration?.activation);
    applyTriggerConfiguration(data.configuration);
    triggerOptionsLoaded = Boolean(data.sources?.length && data.activations?.length);
  } catch { /* カメラ接続後の状態更新で再試行する */ }
}

async function setFrameMode(endpoint, mode, valueKey, valueId) {
  const payload = { mode };
  if (valueKey) payload[valueKey] = finiteNumber(valueId, '設定値');
  const data = await post(`${API.frame}/${endpoint}`, payload);
  showToast(data.message);
  await refreshFrameSettings();
}

async function setFramerate() {
  const fps = finiteNumber('fps_manual_value', 'フレームレート');
  if (fps <= 0) throw new Error('フレームレートは 0 より大きい値にしてください。');
  const data = await post(`${API.frame}/set_framerate`, { fps });
  showToast(data.message, data.persisted ? 'success' : 'error');
  await refreshFrameSettings();
}

async function setBandwidth() {
  const data = await post(`${API.frame}/set_bandwidth_preset`, {
    preset: value('bandwidth_preset')
  });
  showToast(data.message);
  await refreshFrameSettings();
}

function applyFpsCapabilities(data) {
  const minimum = Number(data.fps_min);
  const maximum = Number(data.fps_max);
  const increment = Number(data.fps_increment);
  if (Number.isFinite(minimum)) $('fps_manual_value').min = minimum;
  if (Number.isFinite(maximum)) $('fps_manual_value').max = maximum;
  if (Number.isFinite(increment) && increment > 0) $('fps_manual_value').step = increment;
  $('fpsRangeHelp').textContent = Number.isFinite(minimum) && Number.isFinite(maximum)
    ? `設定可能範囲 ${minimum.toFixed(2)}〜${maximum.toFixed(2)} fps`
    : '設定可能範囲を取得できません。';
}

function updateFpsReadout(configured, measured, exposure) {
  const configuredNumber = Number(configured);
  const measuredNumber = Number(measured);
  $('fpsActualHelp').textContent =
    `設定 ${Number.isFinite(configuredNumber) ? configuredNumber.toFixed(2) : '—'} fps · ` +
    `実測 ${Number.isFinite(measuredNumber) ? measuredNumber.toFixed(2) : '—'} fps`;
  const exposureNumber = Number(exposure);
  const periodUs = configuredNumber > 0 ? 1_000_000 / configuredNumber : Infinity;
  const exposureLimited = Number.isFinite(exposureNumber) && exposureNumber > periodUs;
  $('fpsActualHelp').classList.toggle('warning', exposureLimited);
  if (exposureLimited) {
    $('fpsActualHelp').textContent += ` · 露光 ${exposureNumber.toFixed(0)} µsが周期を超えています`;
  }
}

async function refreshFrameSettings() {
  try {
    const data = await requestJson(`${API.frame}/get_settings`);
    $('exposure_manual_value').value = data.exposure;
    $('gain_manual_value').value = data.gain;
    $('fps_manual_value').value = data.fps;
    applyFpsCapabilities(data);
    updateFpsReadout(data.fps, data.fps_measured, data.exposure);
  } catch { /* 起動直後やカメラ未接続時は状態表示に任せる */ }
}

function updateRecordingUi(active, finalizing = false) {
  recording = active;
  $('recordStatus').hidden = !active;
  $('recordButton').disabled = active || finalizing;
  $('stopButton').disabled = !active;
  $('bandwidthButton').disabled = active || finalizing;
}

async function stopCameraRecording(api) {
  try { return await post(`${api}/stop_recording`); }
  catch (error) {
    // Allow retrying a partially failed stop without reporting already stopped cameras as failures.
    if (error.httpStatus === 409 && error.message.includes('録画中ではありません')) return;
    throw error;
  }
}

async function stopCaptureApis(apis) {
  const results = [];
  if (apis.includes(API.frame)) results.push(...await Promise.allSettled([stopCameraRecording(API.frame)]));
  // Stop both EVS concurrently. The primary EVS collects the per-camera summaries afterwards.
  results.push(...await Promise.allSettled(apis.filter(api => api !== API.frame).map(stopCameraRecording)));
  return results.filter(result => result.status === 'rejected').map(result => result.reason);
}

async function startRecording() {
  if (managedBothview) return controlledRecordingAction(bothviewRole === 'slave' ? 'arm' : 'start');
  if (reviewOnly || recording || startingRecording || stoppingRecording) throw new Error('録画中または保存処理中です。');
  startingRecording = true;
  const attempted = [];
  try {
    await updateSave();
    const preflight = await Promise.all(captureApis.map(api => requestJson(`${api}/status`)));
    if (preflight.some(status => status.recording || status.recording_finalizing)) {
      throw new Error('録画中または保存処理中のカメラがあります。停止と保存完了を確認してください。');
    }
    const pixelFormat = preflight[1].camera_settings?.PixelFormat || '';
    const externallyTriggered = Boolean(preflight[1].trigger_configuration?.enabled);
    const frameHasData = preflight[1].frame_ready && preflight[1].last_frame_status === 'FrameStatus.Complete';
    if (!preflight[0].streaming || !preflight[0].trigger_in || !preflight[1].streaming ||
        (!externallyTriggered && !frameHasData)) {
      throw new Error('BothViewの両カメラとEVS Trigger Inを確認し、フリーラン時は映像受信後に録画してください。');
    }
    if (hasExtraEvs && !preflight[2].streaming) throw new Error('追加EVSが未接続です。2台目のEVSを確認してください。');
    if (!/Bayer..8/.test(pixelFormat)) throw new Error(`フレームカメラが8-bit Bayerではありません（${pixelFormat || '不明'}）。`);
    if (!externallyTriggered && !preflight[0].trigger_monitor?.active) {
      throw new Error('露光トリガーがEVSへ届いていません。Line0 → Trigger Inの配線と受信表示を確認してください。');
    }
    const now = new Date().toISOString().replace(/[-:]/g, '');
    const label = value('save_filename').replace(/[^A-Za-z0-9_.-]+/g, '-').replace(/^-+|-+$/g, '');
    const random = Math.random().toString(36).slice(2, 8);
    activeSessionId = `${now}${label ? `_${label}` : ''}_${random}`;
    // EVS logging is active before accepting frame images; shared ID does not imply clock synchronization.
    for (const api of [...evsApis, API.frame]) {
      attempted.push(api);
      await post(`${api}/start_recording`, { session_id: activeSessionId });
    }
    updateRecordingUi(true);
    $('sessionLabel').textContent = activeSessionId;
    showToast('計測セッションを開始しました。');
  } catch (error) {
    if (attempted.length) {
      const failures = await stopCaptureApis(attempted);
      updateRecordingUi(failures.length > 0);
      if (failures.length) throw new Error(`${error.message} / 一部の停止を確認できません。停止ボタンで再試行してください。`);
      activeSessionId = null;
    }
    throw error;
  } finally { startingRecording = false; }
}

async function stopRecording() {
  if (managedBothview) return controlledRecordingAction('stop');
  if (startingRecording || stoppingRecording) return;
  stoppingRecording = true;
  try {
    const failures = await stopCaptureApis(captureApis);
    if (failures.length) {
      updateRecordingUi(true);
      throw new Error(`一部の停止を確認できません。再試行してください: ${failures[0].message}`);
    }
    updateRecordingUi(false);
    $('sessionLabel').textContent = `完了 · ${activeSessionId || ''}`;
    activeSessionId = null;
    showToast('計測セッションを保存しました。');
  } finally { stoppingRecording = false; }
}

async function startIntervalRecording() {
  if (managedBothview && bothviewRole === 'slave') throw new Error('Slaveの録画はMasterの信号に従います。');
  if (intervalTimer !== null) throw new Error('インターバル録画はすでに実行中です。');
  const intervalSec = finiteNumber('interval_sec', '録画間隔');
  const durationSec = finiteNumber('duration_sec', '録画時間');
  if (intervalSec <= 0 || durationSec <= 0) throw new Error('録画間隔と録画時間は 0 より大きい値にしてください。');
  if (durationSec > intervalSec) throw new Error('録画時間は録画間隔以下にしてください。');
  await startRecording();
  recordingTimeout = window.setTimeout(stopRecordingSafely, durationSec * 1000);
  intervalTimer = window.setInterval(async () => {
    try {
      await startRecording();
      recordingTimeout = window.setTimeout(stopRecordingSafely, durationSec * 1000);
    } catch (error) { showToast(error.message, 'error'); }
  }, intervalSec * 1000);
  showToast(`${intervalSec} 秒間隔のインターバル録画を開始しました。`);
}

async function stopRecordingSafely() { try { await stopRecording(); } catch (error) { showToast(error.message, 'error'); } }

async function stopIntervalRecording() {
  if (intervalTimer !== null) window.clearInterval(intervalTimer);
  if (recordingTimeout !== null) window.clearTimeout(recordingTimeout);
  intervalTimer = recordingTimeout = null;
  if (recording) await stopRecording();
  else showToast('インターバル録画を停止しました。');
}

async function refreshStatus() {
  if (reviewOnly) return;
  const checks = await Promise.allSettled(captureApis.map(api => requestJson(`${api}/status`)));
  if (checks[1].status === 'fulfilled') applyInitialSaveLocation(checks[1].value);
  if (hasExtraEvs) {
    const extra = checks[2].status === 'fulfilled' ? checks[2].value : {};
    const online = Boolean(extra.streaming);
    $('extraEvsVideo').hidden = !online;
    $('extraEvsEmpty').hidden = online;
    ['extraEvsStatusDot', 'extraEvsCardDot'].forEach(id => $(id).classList.toggle('online', online));
    $('extraEvsConnectionMeta').textContent = `${extra.camera_selector || '追加EVS'} · ${connectionStateLabel(extra.connection || {})}`;
    const processing = extra.processing || {};
    $('extraEvsMetrics').textContent = `${extra.recording ? '録画中' : '待機'} · ${(Number(processing.event_rate_per_second || 0) / 1e6).toFixed(2)} Mev/s · ` +
      `処理遅延 ${Number(processing.decode_lag_ms || 0).toFixed(1)} ms · 復旧 ${extra.connection?.successful_reconnections || 0}`;
    $('extraEvsMetrics').classList.toggle('warning', Boolean(processing.overloaded));
    if (online && !previousExtraEvsOnline && isCaptureUiActive()) reconnectVideo('extraEvsVideo', `${API.extraEvs}/video_feed`);
    if (online && !previousExtraEvsOnline) readExtraBias().catch(() => {});
    if (!online) $('extraBiasReadback').textContent = '未接続 · 現在値は未確認';
    previousExtraEvsOnline = online;
  }
  const evsOnline = checks[0].status === 'fulfilled' && checks[0].value.streaming;
  const frameOnline = checks[1].status === 'fulfilled' && checks[1].value.streaming;
  ['evsStatusDot', 'evsCardDot'].forEach((id) => $(id).classList.toggle('online', evsOnline));
  ['frameStatusDot', 'frameCardDot'].forEach((id) => $(id).classList.toggle('online', frameOnline));
  const evsConnection = checks[0].status === 'fulfilled' ? checks[0].value.connection || {} : {};
  const frameConnection = checks[1].status === 'fulfilled' ? checks[1].value.connection || {} : {};
  const evsClock = checks[0].status === 'fulfilled' ? checks[0].value.clock_synchronization : null;
  $('evsConnectionMeta').textContent = `EVS · ${connectionStateLabel(evsConnection)} · 復旧${evsConnection.successful_reconnections || 0}` +
    (evsClock ? ` · 時計 ${evsClock.applied ? (evsClock.readback || `${evsClock.requested}（読戻し未確認）`) : '未適用'}` : '');
  $('frameConnectionMeta').textContent = `FRAME · ${connectionStateLabel(frameConnection)} · 復旧${frameConnection.successful_reconnections || 0}`;
  if (evsOnline && !previousEvsOnline) reconnectVideo('evsVideo', `${API.evs}/video_feed`);
  if (evsOnline && !previousEvsOnline) readBias().catch(() => {});
  if (!evsOnline) $('biasReadback').textContent = '未接続 · 現在値は未確認';
  if (frameOnline && !previousFrameOnline) {
    reconnectVideo('frameVideo', `${API.frame}/video_feed`);
    refreshFrameSettings();
    loadTriggerOptions();
  }
  previousEvsOnline = evsOnline;
  previousFrameOnline = frameOnline;
  if (frameOnline && !triggerOptionsLoaded) loadTriggerOptions();
  if (checks[0].status === 'fulfilled' && checks[1].status === 'fulfilled') {
    const backendRecording = checks.some(check => check.status === 'fulfilled' && check.value.recording);
    const frameFinalizing = Boolean(checks[1].value.recording_finalizing);
    const recordingWasActive = recording;
    if (!managedBothview && !startingRecording && !stoppingRecording && checks.every(check => check.status === 'fulfilled')) updateRecordingUi(backendRecording, frameFinalizing);
    if (!managedBothview && !startingRecording && checks.every(check => check.status === 'fulfilled') && recordingWasActive && !backendRecording && activeSessionId && !stoppingRecording) {
      showToast('バックエンド再起動により録画が停止しました。保存済みセグメントを確認してください。', 'error');
      $('sessionLabel').textContent = `中断 · ${activeSessionId}`;
      activeSessionId = null;
    }
    const evsQuality = checks[0].value.recording_quality || {};
    const frameQuality = checks[1].value.recording_quality || {};
    const triggerMonitor = checks[0].value.trigger_monitor || {};
    const frameTriggerMonitor = checks[1].value.external_trigger_monitor || {};
    const evsPreview = checks[0].value.preview || {};
    const framePreview = checks[1].value.preview || {};
    const evsProcessing = checks[0].value.processing || {};
    const bandwidth = checks[1].value.bandwidth || {};
    const recordingRoi = checks[1].value.recording_roi || {};
    if (framePreview.requested_preset && document.activeElement !== $('preview_preset')) {
      $('preview_preset').value = framePreview.requested_preset;
    }
    if (document.activeElement !== $('preview_auto_degrade')) {
      $('preview_auto_degrade').checked = Boolean(framePreview.auto_degrade);
    }
    const previewReduced =
      evsPreview.effective_preset !== evsPreview.requested_preset ||
      framePreview.effective_preset !== framePreview.requested_preset ||
      Boolean(evsProcessing.overloaded);
    $('previewStatusHelp').classList.toggle('warning', previewReduced);
    $('previewStatusHelp').textContent =
      `EVS ${evsPreview.label || '—'} ${Number(evsPreview.measured_fps || 0).toFixed(1)}/${Number(evsPreview.target_fps || 0).toFixed(0)}fps ` +
      `(${Number(evsPreview.encode_duration_ms || 0).toFixed(1)}ms, 遅延${Number(evsProcessing.decode_lag_ms || 0).toFixed(1)}ms, ` +
      `${(Number(evsProcessing.event_rate_per_second || 0) / 1_000_000).toFixed(2)}Mev/s, 間引き${evsPreview.skipped_source_frames || 0}) · ` +
      `Frame ${framePreview.label || '—'} ${Number(framePreview.measured_fps || 0).toFixed(1)}/${Number(framePreview.target_fps || 0).toFixed(0)}fps ` +
      `(${Number(framePreview.encode_duration_ms || 0).toFixed(1)}ms, 間引き${framePreview.skipped_source_frames || 0})`;
    if ((evsPreview.auto_degrade_count || 0) > previousEvsPreviewFallbacks ||
        (framePreview.auto_degrade_count || 0) > previousFramePreviewFallbacks) {
      showToast('処理負荷が高いため、記録を優先してライブ表示品質を自動的に下げました。', 'error');
    }
    previousEvsPreviewFallbacks = evsPreview.auto_degrade_count || 0;
    previousFramePreviewFallbacks = framePreview.auto_degrade_count || 0;
    if (bandwidth.preset && document.activeElement !== $('bandwidth_preset')) {
      $('bandwidth_preset').value = bandwidth.preset;
    }
    $('bandwidthHelp').textContent =
      `${Number(bandwidth.limit_bytes_per_second || 0) / 1_000_000} MB/s · ` +
      `自動復帰 ${bandwidth.auto_fallback_count || 0}回`;
    if ((bandwidth.auto_fallback_count || 0) > previousAutoFallbackCount) {
      showToast(`不完全フレームを検出し、帯域を「${bandwidth.preset}」へ下げました。`, 'error');
    }
    previousAutoFallbackCount = bandwidth.auto_fallback_count || 0;
    updateFpsReadout(
      checks[1].value.camera_settings?.AcquisitionFrameRate,
      checks[1].value.measured_fps,
      checks[1].value.camera_settings?.ExposureTime
    );
    $('completeMetric').textContent = frameQuality.complete || 0;
    $('savedMetric').textContent = frameQuality.saved || 0;
    $('incompleteMetric').textContent = frameQuality.incomplete || 0;
    $('gapMetric').textContent = frameQuality.frame_id_missing || 0;
    $('dropMetric').textContent = frameQuality.queue_drops || 0;
    if (frameQuality.writer_error || frameQuality.audit_errors) {
      $('sessionLabel').textContent = '保存エラーあり：監査ログを確認してください';
    }
    $('triggerMetric').textContent = checks[1].value.camera_settings?.LineInverter
      ? (evsQuality.falling_edges || 0)
      : (evsQuality.rising_edges || 0);
    const referenceIsFalling = Boolean(checks[1].value.camera_settings?.LineInverter);
    const triggerRate = Number(referenceIsFalling
      ? triggerMonitor.falling_hz : triggerMonitor.rising_hz) || 0;
    const triggerPeriod = referenceIsFalling
      ? triggerMonitor.falling_period_ms : triggerMonitor.rising_period_ms;
    $('triggerActivityDot').classList.toggle('online', Boolean(triggerMonitor.active));
    $('triggerActivityText').textContent = !triggerMonitor.enabled
      ? '無効' : (triggerMonitor.active ? '受信中' : '待機中');
    $('triggerRateText').textContent = triggerRate
      ? `${triggerMonitor.active ? '' : '最終 '}${triggerRate.toFixed(2)} Hz · ${Number(triggerPeriod).toFixed(2)} ms`
      : '— Hz · — ms';
    $('triggerCountsText').textContent =
      `${triggerMonitor.rising_edges || 0} / ${triggerMonitor.falling_edges || 0}`;
    const lastPolarity = triggerMonitor.last_polarity === 1
      ? '立上り' : (triggerMonitor.last_polarity === 0 ? '立下り' : '未受信');
    const edgeAgeValue = triggerMonitor.last_edge_age_ms;
    const edgeAge = Number(edgeAgeValue);
    $('triggerLastText').textContent = edgeAgeValue !== null && edgeAgeValue !== undefined && Number.isFinite(edgeAge)
      ? `${lastPolarity} · ${edgeAge.toFixed(0)} ms前` : lastPolarity;
    const frameTriggerEnabled = Boolean(frameTriggerMonitor.enabled);
    const frameTriggerActive = Boolean(frameTriggerMonitor.active);
    const frameTriggerAgeValue = frameTriggerMonitor.last_frame_age_ms;
    const frameTriggerAge = Number(frameTriggerAgeValue);
    const frameTriggerAgeText = frameTriggerAgeValue !== null && frameTriggerAgeValue !== undefined && Number.isFinite(frameTriggerAge)
      ? ` · ${frameTriggerAge.toFixed(0)} ms前` : '';
    const activationSymbol = {
      RisingEdge: '↑ RisingEdge', FallingEdge: '↓ FallingEdge', AnyEdge: '↕ AnyEdge'
    }[frameTriggerMonitor.activation] || frameTriggerMonitor.activation || '—';
    $('frameTriggerPanel').classList.toggle('inactive', !frameTriggerEnabled);
    $('frameTriggerActivityDot').classList.toggle('online', frameTriggerActive);
    $('frameTriggerActivityText').textContent = !frameTriggerEnabled
      ? 'フリーラン' : (frameTriggerActive ? `受信中${frameTriggerAgeText}` : '入力待ち');
    $('frameTriggerInputText').textContent = frameTriggerEnabled
      ? `${frameTriggerMonitor.source || '—'} · ${activationSymbol}` : '外部Trigger OFF';
    const frameTriggerHz = Number(frameTriggerMonitor.measured_hz) || 0;
    $('frameTriggerFramesText').textContent =
      `${frameTriggerMonitor.complete_frames || 0} / ${frameTriggerMonitor.incomplete_frames || 0} · ` +
      (frameTriggerHz ? `${frameTriggerHz.toFixed(2)} Hz` : '— Hz');
    const evsReferenceHz = referenceIsFalling
      ? Number(triggerMonitor.falling_hz) : Number(triggerMonitor.rising_hz);
    const frameToEvsActive = frameTriggerEnabled && frameTriggerActive && Boolean(triggerMonitor.active);
    $('frameToEvsTriggerText').textContent = frameTriggerEnabled
      ? `${frameTriggerMonitor.evs_output_line || 'Line0'} ExposureActive → EVS · ` +
        (frameToEvsActive ? `${(evsReferenceHz || 0).toFixed(2)} Hz` : '待機')
      : 'Line0 ExposureActive → EVS';
    $('queueMetric').textContent = frameQuality.queue_depth || 0;
    $('saveFpsMetric').textContent = Number(frameQuality.save_fps || 0).toFixed(1);
    $('writeRateMetric').textContent = Number(
      frameQuality.write_megabytes_per_second || 0).toFixed(1);
    $('writeFailureMetric').textContent = frameQuality.write_failures || 0;
    $('elapsedMetric').textContent = Number(frameQuality.elapsed_seconds || evsQuality.elapsed_seconds || 0).toFixed(1);
    $('frameReconnectMetric').textContent = frameConnection.successful_reconnections || 0;
    $('evsReconnectMetric').textContent = evsConnection.successful_reconnections || 0;
    $('roiMetric').textContent = recordingRoi.width && recordingRoi.height
      ? `${recordingRoi.width}×${recordingRoi.height}` : '—';
    $('incompleteMetricBox').classList.toggle('alert', Boolean(frameQuality.incomplete));
    $('gapMetricBox').classList.toggle('alert', Boolean(frameQuality.frame_id_missing));
    $('dropMetricBox').classList.toggle('alert', Boolean(frameQuality.queue_drops));
    $('writeFailureMetricBox').classList.toggle('alert', Boolean(frameQuality.write_failures));
    const sessionId = frameQuality.session_id || evsQuality.session_id;
    applyTriggerConfiguration(checks[1].value.trigger_configuration, false);
    if (sessionId && !managedBothview) {
      activeSessionId = sessionId;
      $('sessionLabel').textContent = frameFinalizing ? `保存・圧縮処理中 · ${sessionId}` : sessionId;
    }
  }
  if (managedBothview) {
    try { await refreshBothviewControl(); }
    catch (error) { $('bothviewControlError').textContent = `録画制御に接続できません: ${error.message}`; }
  }
}

function renderBothviewControl(control) {
  if (!control) throw new Error('BothViewの起動状態を確認してください。');
  if (control.settings.role !== bothviewRole) throw new Error('役割が変更されています。全体メニューからBothViewを開き直してください。');
  const state = control.state;
  const busy = ['starting', 'recording', 'stopping', 'stop_failed'].includes(state);
  updateRecordingUi(busy, state === 'stopping');
  activeSessionId = control.session_id || null;
  $('bothviewRolePanel').hidden = false;
  $('bothviewRoleTitle').textContent = bothviewRole === 'slave' ? 'Slave' : 'Master';
  const labels = {idle:'PCの録画操作を待っています',waiting_camera:'カメラ接続・設定適用待ち',
    waiting_signal:'録画信号の取得待ち',waiting_inactive:'Masterの停止信号を確認待ち',
    armed:'Masterの録画信号待ち',starting:'録画準備中',recording:'録画中',
    stopping:'保存・圧縮処理中',disarmed:'トリガー待機を解除しました',
    error:'操作を完了できませんでした',stop_failed:'停止・保存の確認が必要です'};
  $('bothviewControlState').textContent = labels[state] || state;
  const settings = control.settings;
  $('bothviewControlHelp').textContent =
    `${settings.frameLine}：撮像パルス / ${settings.recordLine}：${settings.recordActiveHigh ? 'High' : 'Low'}で録画ON。` +
    (bothviewRole === 'slave' ? '開始・停止はMasterに連動します。停止ボタンで待機も解除できます。' : `PC操作で録画・停止します。Slaveの準備待ち ${settings.startDelayMs} ms。`) +
    ' 条件の変更は全体メニューのBothView設定から行えます。';
  $('bothviewControlError').textContent = control.error || '';
  $('recordButton').textContent = bothviewRole === 'slave' ? 'トリガー待機を再開' : '録画開始';
  $('recordButton').disabled = busy || (bothviewRole === 'slave' && control.enabled);
  $('stopButton').disabled = !busy && !(bothviewRole === 'slave' && control.enabled);
  $('sessionLabel').textContent = control.session_id ||
    (control.last_session_id ? `前回の記録 · ${control.last_session_id}` : (labels[state] || state));
}

async function refreshBothviewControl() {
  const data = await requestJson(`${CONTROL_API}/status`);
  renderBothviewControl(data.control);
}

async function controlledRecordingAction(action) {
  if (startingRecording || stoppingRecording) throw new Error('録画操作の完了を待ってください。');
  if (action === 'stop') stoppingRecording = true;
  else startingRecording = true;
  try {
    if (action !== 'stop') await updateSave();
    const data = await post(`${CONTROL_API}/action`, {action});
    renderBothviewControl(data.control);
    showToast(action === 'stop' ? '停止処理が完了しました。' :
      (action === 'arm' ? 'Masterの信号を待っています。' : '録画を開始しました。'));
  } finally {
    startingRecording = stoppingRecording = false;
    await refreshBothviewControl().catch(() => {});
  }
}

let exportSource = null;
let exportSourceSession = null;
let exportJob = null;
let exportPollTimer = null;
let exportStarting = false;

function exportIsBusy() {
  return exportStarting || ['queued', 'running', 'cancelling'].includes(exportJob?.state);
}

function videoExportOptions() {
  if (!exportSource || exportSourceSession !== selectedRecordingId) throw new Error('記録情報を読み込み中です。');
  const options = {
    layout: value('exportLayout'), quality: value('exportQuality'),
    start_seconds: finiteNumber('exportStart', '開始時刻'),
    end_seconds: finiteNumber('exportEnd', '終了時刻'),
    speed: Number(value('exportSpeed')), fps: Number(value('exportFps')),
    timestamps: $('exportTimestamps').checked,
    window_us: Number(value('playbackWindow')) || 33000,
    palette: playbackPalette(), opacity: Number(value('playbackOpacity')) || 0.82
  };
  if (!(options.start_seconds >= 0 && options.end_seconds > options.start_seconds &&
      options.end_seconds <= exportSource.duration_seconds + .001)) {
    throw new Error('記録の範囲内で、開始より後の終了時刻を指定してください。');
  }
  return options;
}

function updateExportEstimate() {
  const sideBySide = value('exportLayout') === 'side_by_side';
  const overlay = value('exportLayout') === 'overlay';
  $('exportEventNote').hidden = !(sideBySide || overlay);
  $('exportScopeNote').textContent = (sideBySide
    ? '左：BothViewのフレーム ／ 右：BothViewのEVS。'
    : overlay ? 'BothViewのフレームにEVSを重ねます。濃さ・配色・積算時間は再生設定を使います。' : 'BothViewのフレームだけを書き出します。') +
    (selectedHasExtraEvs ? '追加EVSは動画に含めません。' : '');
  try {
    const options = videoExportOptions();
    const duration = (Math.min(options.end_seconds, exportSource.duration_seconds) - options.start_seconds) / options.speed;
    const preset = exportSource.presets[options.quality];
    const columns = options.layout === 'side_by_side' ? 2 : 1;
    const tileWidth = Math.floor(Math.min(exportSource.width, preset.width / columns) / 2) * 2;
    const height = Math.floor(Math.round(exportSource.height * tileWidth / exportSource.width) / 2) * 2;
    const size = preset.maxrate_kbps * 1000 / 8 * duration;
    $('exportEstimate').textContent = `保存後 約${duration.toFixed(2)}秒 · ${tileWidth * columns}×${height} · ${options.fps} fps` +
      ` · 容量の目安 ${formatBytes(size)} 前後まで（映像によって変動）` +
      ` · 元の記録 約${exportSource.source_fps.toFixed(1)} fps`;
    $('exportStartButton').disabled = exportIsBusy();
  } catch (error) {
    $('exportEstimate').textContent = error.message;
    $('exportStartButton').disabled = true;
  }
}

function fullExportRange() {
  if (!exportSource) return;
  $('exportStart').value = '0.000';
  $('exportEnd').value = exportSource.duration_seconds.toFixed(3);
  updateExportEstimate();
}

function markExportRange(end = false) {
  const frame = playbackManifest?.frames?.[playbackIndex];
  if (!frame || !exportSource) throw new Error('上の同期再生で位置を選んでください。');
  // Find source-relative time even if the synchronized subset starts later.
  const offset = (frame[exportSource.clock] - exportSource.first_timestamp_ns) / 1e9;
  const seconds = Math.max(0, offset) + (end ? exportSource.frame_interval_seconds : 0);
  $(end ? 'exportEnd' : 'exportStart').value = Math.min(exportSource.duration_seconds, seconds).toFixed(3);
  updateExportEstimate();
}

function stepPlayback(direction) {
  pausePlayback();
  renderPlaybackFrame(playbackIndex + direction, true);
}

function renderExportFiles(files, sessionId) {
  $('exportFiles').replaceChildren(...files.map(file => {
    const row = document.createElement('div');
    row.className = 'export-file';
    const info = document.createElement('span');
    const layout = file.options.layout === 'overlay' ? 'フレーム＋EVS（重ね合わせ）' : file.options.layout === 'side_by_side' ? 'BothViewのフレーム＋EVS（横並び）' : 'BothViewのフレームのみ';
    info.textContent = `${layout} · ${file.options.speed}× · ${file.duration_seconds.toFixed(2)}秒 · ${file.width}×${file.height} · ${formatBytes(file.size_bytes)}\n${file.filename}`;
    const link = document.createElement('a');
    link.className = 'btn';
    link.href = `${API.frame}/recordings/${encodeURIComponent(sessionId)}/exports/${encodeURIComponent(file.filename)}`;
    link.textContent = 'MP4をダウンロード';
    link.download = file.filename;
    row.append(info, link);
    return row;
  }));
}

function renderExportJob(job) {
  exportJob = job;
  const busy = exportIsBusy();
  $('exportCancelButton').hidden = !busy;
  $('exportCancelButton').disabled = job?.state === 'cancelling' || exportStarting;
  $('exportProgress').hidden = !busy;
  $('exportProgress').value = job?.progress || 0;
  const other = job && job.session_id !== selectedRecordingId ? '別の記録を' : '';
  const messages = {
    queued: `${other}準備中…`, running: `${other}書き出し中… ${job?.progress || 0}%`,
    cancelling: '中止しています…', cancelled: '書き出しを中止しました。',
    completed: other ? '別の記録の書き出しが完了しました。該当の記録からダウンロードできます。' : '保存しました。下のリンクからダウンロードできます。',
    failed: `書き出せませんでした: ${job?.message || ''}`
  };
  $('exportStatus').textContent = job ? messages[job.state] || '' : '';
  updateExportEstimate();
}

async function loadVideoExports(sessionId, preserveSettings = false) {
  if (!reviewOnly) return;
  if (exportPollTimer !== null) window.clearTimeout(exportPollTimer);
  exportPollTimer = null;
  if (!preserveSettings) {
    exportSource = null;
    exportSourceSession = null;
    $('exportFiles').replaceChildren();
    $('exportStartButton').disabled = true;
    $('exportEstimate').textContent = '記録情報を読み込み中…';
  }
  try {
    const data = await requestJson(`${API.frame}/recordings/${encodeURIComponent(sessionId)}/exports`);
    if (selectedRecordingId !== sessionId) return;
    exportSource = data.source;
    exportSourceSession = sessionId;
    $('exportSideOption').disabled = !exportSource.has_events;
    $('exportOverlayOption').disabled = !exportSource.has_events;
    if (!exportSource.has_events) $('exportLayout').value = 'frame';
    if (!preserveSettings) fullExportRange();
    renderExportFiles(data.exports, sessionId);
    renderExportJob(data.active_job || (preserveSettings ? exportJob : null));
    if (data.active_job) scheduleExportPoll(data.active_job.id, sessionId);
  } catch (error) {
    if (selectedRecordingId !== sessionId) return;
    $('exportEstimate').textContent = error.message;
    $('exportStartButton').disabled = true;
  }
}

function scheduleExportPoll(jobId, sessionId) {
  exportPollTimer = window.setTimeout(async () => {
    exportPollTimer = null;
    if (selectedRecordingId !== sessionId) return;
    try {
      const data = await requestJson(`${API.frame}/exports/${jobId}`);
      if (selectedRecordingId !== sessionId) return;
      renderExportJob(data.job);
      if (exportIsBusy()) scheduleExportPoll(jobId, sessionId);
      else await loadVideoExports(sessionId, true);
    } catch (error) {
      if (selectedRecordingId !== sessionId) return;
      // The job can still be running. Never infer cancellation from a lost response.
      $('exportStatus').textContent = `進捗を再確認中: ${error.message}`;
      scheduleExportPoll(jobId, sessionId);
    }
  }, 1000);
}

async function startVideoExport() {
  const options = videoExportOptions();
  const sessionId = selectedRecordingId;
  exportStarting = true;
  pausePlayback();
  updateExportEstimate();
  $('exportStatus').textContent = '準備中…';
  try {
    const data = await post(`${API.frame}/recordings/${encodeURIComponent(sessionId)}/exports`, options);
    if (selectedRecordingId !== sessionId) return;
    exportStarting = false;
    renderExportJob(data.job);
    scheduleExportPoll(data.job.id, sessionId);
  } catch (error) {
    showToast(error.message, 'error');
    if (selectedRecordingId === sessionId) await loadVideoExports(sessionId, true);
  } finally {
    exportStarting = false;
    updateExportEstimate();
  }
}

async function cancelVideoExport() {
  if (!exportJob) return;
  const sessionId = selectedRecordingId;
  const data = await post(`${API.frame}/exports/${exportJob.id}/cancel`);
  if (selectedRecordingId === sessionId) renderExportJob(data.job);
}


const actions = {
  updateSave, setImageStorage, setBias, setExtraBias, readBias, readExtraBias, reconnectEvs, reconnectExtraEvs, setPreview, setTrigger,
  exposureOnce: () => setFrameMode('set_exposure', 'Once'),
  exposureContinuous: () => setFrameMode('set_exposure', 'Continuous'),
  setExposureManual: () => setFrameMode('set_exposure', 'Manual', 'value', 'exposure_manual_value'),
  gainOnce: () => setFrameMode('set_gain', 'Once'),
  gainContinuous: () => setFrameMode('set_gain', 'Continuous'),
  setGainManual: () => setFrameMode('set_gain', 'Manual', 'value', 'gain_manual_value'),
  wbOnce: () => setFrameMode('set_whitebalance', 'Once'),
  wbContinuous: () => setFrameMode('set_whitebalance', 'Continuous'),
  setFramerate, setBandwidth, startRecording, stopRecording,
  startInterval: startIntervalRecording,
  stopInterval: stopIntervalRecording
};

document.querySelectorAll('[data-action]').forEach((button) => {
  button.addEventListener('click', () => runAction(button, actions[button.dataset.action]));
});

$('captureTabButton').addEventListener('click', () => setActivePage('capture'));
$('dataTabButton').addEventListener('click', () => setActivePage('data'));
$('mainMenuLink').addEventListener('click', (event) => {
  if (!recording && !startingRecording && !stoppingRecording) return;
  event.preventDefault();
  showToast('録画を停止して保存完了を確認してから、全体メニューへ戻ってください。', 'error');
});
$('applyPlaybackDirectory').addEventListener('click', () => runAction($('applyPlaybackDirectory'), applyPlaybackDirectory));
$('playbackDisplay').addEventListener('change', () => renderPlaybackFrame(playbackIndex, true));
$('recordingSearch').addEventListener('input', renderRecordingList);
$('save_location').addEventListener('input', () => { saveLocationInitialized = true; });
$('refreshRecordingsButton').addEventListener('click', () =>
  runAction($('refreshRecordingsButton'), loadRecordings));
$('triggerTimingChart').addEventListener('pointermove', (event) => {
  const point = nearestTriggerPoint(event);
  if (!point) return;
  const item = point.item;
  $('triggerCursorText').textContent =
    `${(triggerTimeMs(item) / 1000).toFixed(3)} s · Δt ${Number(item.interval_ms).toFixed(3)} ms · ${item.status === 'normal' ? '正常' : anomalyLabel(item.status)}`;
});
$('triggerTimingChart').addEventListener('pointerleave', () => {
  $('triggerCursorText').textContent = '点を選ぶと同期再生位置へ移動します';
});
$('triggerTimingChart').addEventListener('click', (event) => {
  const point = nearestTriggerPoint(event);
  seekToTrigger(point?.item).catch(error => showToast(error.message, 'error'));
});
window.addEventListener('resize', () => {
  if (triggerAnalysis?.available && !$('dataPage').hidden) renderTriggerChart();
});
$('copySessionPathButton').addEventListener('click', async () => {
  if (!selectedRecordingPath) return;
  try {
    await navigator.clipboard.writeText(selectedRecordingPath);
    showToast('セッションのパスをコピーしました。');
  } catch {
    showToast('パスをコピーできませんでした。表示されたパスを選択してください。', 'error');
  }
});
$('preparePlaybackButton').addEventListener('click', () =>
  runAction($('preparePlaybackButton'), preparePlayback));
$('playbackPlayButton').addEventListener('click', togglePlayback);
$('playbackPreviousFrame').addEventListener('click', () => stepPlayback(-1));
$('playbackNextFrame').addEventListener('click', () => stepPlayback(1));
['exportLayout', 'exportQuality', 'exportSpeed', 'exportFps', 'exportStart', 'exportEnd'].forEach(id =>
  $(id).addEventListener('input', updateExportEstimate));
$('exportFullRange').addEventListener('click', fullExportRange);
$('exportMarkStart').addEventListener('click', () => runAction($('exportMarkStart'), () => markExportRange(false)));
$('exportMarkEnd').addEventListener('click', () => runAction($('exportMarkEnd'), () => markExportRange(true)));
$('exportStartButton').addEventListener('click', () => startVideoExport().catch(error => showToast(error.message, 'error')));
$('exportCancelButton').addEventListener('click', () => cancelVideoExport().catch(error => showToast(error.message, 'error')));
$('videoExportSection').hidden = !reviewOnly;
$('playbackSlider').addEventListener('input', () => {
  pausePlayback();
  renderPlaybackFrame(Number($('playbackSlider').value), true);
});
$('playbackSpeed').addEventListener('change', () => {
  if (!playbackRunning || !playbackManifest) return;
  playbackWallStart = performance.now();
  playbackTimelineStart = playbackManifest.frames[playbackIndex].relative_ms;
});
$('playbackWindow').addEventListener('change', () => {
  renderPlaybackFrame(playbackIndex, true);
  refreshSynchronizedPreviewEvents();
});
$('playbackEvsLoad').addEventListener('change', () => {
  lastPlaybackEvsMs = -Infinity;
  renderPlaybackFrame(playbackIndex, true);
});
$('playbackOpacity').addEventListener('input', () => {
  $('playbackEvsImage').style.opacity = $('playbackOpacity').value;
});
$('playbackPalette').addEventListener('change', () => {
  $('playbackPaletteLabel').textContent = playbackPalette() === 'magenta_cyan'
    ? 'FRAME + EVS · 負 シアン / 正 マゼンタ'
    : 'FRAME + EVS · 負 黒 / 正 白';
  renderPlaybackFrame(playbackIndex, true);
  refreshSynchronizedPreviewEvents();
});
$('previewPreviousButton').addEventListener('click', () => {
  if (synchronizedPreviewManifest) renderSynchronizedPreviews(
    synchronizedPreviewManifest, synchronizedPreviewPage - 1);
});
$('previewNextButton').addEventListener('click', () => {
  if (synchronizedPreviewManifest) renderSynchronizedPreviews(
    synchronizedPreviewManifest, synchronizedPreviewPage + 1);
});

const dialog = $('videoDialog');
document.querySelectorAll('.stream-stage img').forEach((image) => {
  image.addEventListener('click', () => openFocusPreview(image));
});
$('dialogZoomButton').addEventListener('click', () => {
  const actualSize = $('dialogBody').classList.toggle('pixel-view');
  $('dialogZoomButton').textContent = actualSize ? '全体を見る' : '等倍で見る';
  $('dialogZoomButton').setAttribute('aria-pressed', String(actualSize));
});
$('dialogVideo').addEventListener('error', () => {
  const session = focusPreviewSession;
  if (session) window.setTimeout(() => {
    if (focusPreviewSession === session && isCaptureUiActive()) {
      session.ready = false;
      refreshFocusPreview();
    }
  }, 1500);
});

function reconnectVideo(id, baseUrl) {
  const image = $(id);
  image.src = `${baseUrl}?reconnect=${Date.now()}`;
}

$('evsVideo').addEventListener('error', () => {
  if (isCaptureUiActive()) {
    window.setTimeout(() => {
      if (isCaptureUiActive()) reconnectVideo('evsVideo', `${API.evs}/video_feed`);
    }, 1500);
  }
});
$('frameVideo').addEventListener('error', () => {
  if (isCaptureUiActive()) {
    window.setTimeout(() => {
      if (isCaptureUiActive()) reconnectVideo('frameVideo', `${API.frame}/video_feed`);
    }, 1500);
  }
});
$('extraEvsVideo').addEventListener('error', () => {
  if (hasExtraEvs && isCaptureUiActive()) window.setTimeout(() => {
    if (isCaptureUiActive()) reconnectVideo('extraEvsVideo', `${API.extraEvs}/video_feed`);
  }, 1500);
});
document.addEventListener('visibilitychange', syncCaptureActivity);
window.addEventListener('pagehide', () => {
  capturePageActive = false;
  syncCaptureActivity();
});
document.querySelector('.dialog-close').addEventListener('click', () => dialog.close());
dialog.addEventListener('click', (event) => { if (event.target === dialog) dialog.close(); });
dialog.addEventListener('close', releaseFocusPreview);

if (hasExtraEvs) {
  $('videoGrid').classList.add('three-cameras');
  document.title = 'BothView + EVS';
  $('viewerTitle').textContent = 'BothView + EVS · ライブビュー';
  ['extraEvsStatus', 'extraEvsCard', 'extraEvsReconnectButton', 'extraBiasPanel'].forEach(id => $(id).hidden = false);
  $('sessionLabel').textContent = '待機中 · フレーム1台 + EVS2台を同じセッションに記録';
  if (!reviewOnly) reconnectVideo('extraEvsVideo', `${API.extraEvs}/video_feed`);
}
if (reviewOnly) {
  $('captureTabButton').hidden = true;
  ['evsVideo', 'frameVideo'].forEach(id => $(id).removeAttribute('src'));
  setActivePage('data');
}
if (managedBothview) {
  $('bothviewRolePanel').hidden = false;
  $('externalTriggerControls').hidden = true;
  $('intervalControls').hidden = bothviewRole === 'slave';
  document.title = `BothView · ${bothviewRole === 'slave' ? 'Slave' : 'Master'}`;
}
syncCaptureActivity();
initializeSaveLocation();
updateRecordingUi(false);
if (!reviewOnly) { refreshFrameSettings(); loadTriggerOptions(); }
refreshStatus();
window.setInterval(refreshStatus, 3000);
window.setInterval(syncCaptureActivity, 5000);
