// Exercise the real viewer's recording coordinator with simulated HTTP cameras.
const {test} = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const path = require('node:path');
const source = fs.readFileSync(path.join(__dirname, '../static/bothViewer.js'), 'utf8').split('const actions =')[0];

function setup(extra = true, overrides = {}) {
  const elements = new Map();
  function element(id) {
    if (!elements.has(id)) elements.set(id, {
      value: id === 'save_location' ? '/tmp/records' : '', textContent: '', hidden: false,
      classList: {toggle() {}}, removeAttribute(name) { delete this[name]; },
      setAttribute(name, value) { this[name] = value; },
      showModal() { this.open = true; }, close() { this.open = false; }
    });
    return elements.get(id);
  }
  const calls = [];
  const recording = new Set();
  const options = {...overrides};
  options.control = {settings:{role:options.role || 'master',frameLine:'Line1',recordLine:'Line2',recordActiveHigh:false,startDelayMs:2000},state:options.role === 'slave' ? 'armed' : 'idle',enabled:true,session_id:null};
  const context = vm.createContext({
    URLSearchParams, console,
    document: {getElementById: element, visibilityState: 'visible'},
    window: {location: {search: (extra ? '?mode=capture&extra_evs=1' : '?mode=capture') + (options.role ? '&role='+options.role : '')}},
    fetch: async (url, request = {}) => {
      const parsed = new URL(url), port = parsed.port, endpoint = parsed.pathname;
      calls.push({port, endpoint, body: request.body ? JSON.parse(request.body) : null});
      let status = 200, data = {status: 'success'};
      if (endpoint === '/api/bothview/status') {
        data.control = options.control;
      } else if (endpoint === '/api/bothview/action') {
        const action=JSON.parse(request.body).action;
        if(action==='start') Object.assign(options.control,{state:'recording',session_id:'managed-session'});
        if(action==='stop') {
          if(options.failControllerStop) { status=503;data.message='stop failed'; }
          else Object.assign(options.control,{state:options.role==='slave'?'disarmed':'idle',session_id:null,enabled:options.role!=='slave'});
        }
        if(action==='arm') Object.assign(options.control,{state:'armed',enabled:true});
        data.control=options.control;
      } else if (endpoint === '/status') {
        data = {
          streaming: options.offline !== port, recording: recording.has(port), trigger_in: true,
          frame_ready: true, last_frame_status: 'FrameStatus.Complete',
          trigger_monitor: {active: port === '5001'}, camera_settings: {PixelFormat: 'BayerRG8'}
        };
      } else if (endpoint === '/start_recording') {
        if (options.failStart === port) { status = 503; data = {message: 'start failed'}; }
        else recording.add(port);
      } else if (endpoint === '/stop_recording') {
        if (options.failStop === port) { status = 503; data = {message: 'stop failed'}; }
        else if (!recording.delete(port)) { status = 409; data = {message: 'カメラは録画中ではありません。'}; }
      } else if (endpoint === '/set_bias' || endpoint === '/get_bias') {
        data.bias = {
          values: endpoint === '/set_bias' ? JSON.parse(request.body) : {bias_diff_on: 3, bias_diff_off: 5},
          ranges: {bias_diff_on: {min: -35, max: 140, modifiable: true}, bias_diff_off: {min: -35, max: 140, modifiable: true}}
        };
      } else if (endpoint === '/set_focus_preview') {
        const body = JSON.parse(request.body);
        if (body.active && options.focusWait) await options.focusWait;
        if (options.failFocus) { status = 503; data = {message: 'focus failed'}; }
        else data.preview = {focus_active: body.active};
      }
      return {ok: status < 400, status, json: async () => data};
    }
  });
  vm.runInContext(source + '\nshowToast = () => {};', context);
  return {calls, options, recording, element, run: code => vm.runInContext(code, context)};
}

test('three-camera capture uses one session and stops frame before both EVS', async () => {
  const c = setup(); await c.run('startRecording()');
  const starts = c.calls.filter(c => c.endpoint === '/start_recording');
  assert.deepEqual(starts.map(c => c.port), ['5001', '5003', '5002']);
  assert.equal(new Set(starts.map(c => c.body.session_id)).size, 1);
  assert.equal(c.recording.size, 3);
  assert.deepEqual(c.calls.filter(c => c.endpoint === '/set_save').map(c => c.port), ['5001', '5002', '5003']);
  await c.run('stopRecording()');
  assert.deepEqual(c.calls.filter(c => c.endpoint === '/stop_recording').map(c => c.port), ['5002', '5001', '5003']);
  assert.equal(c.recording.size, 0);
  assert.equal(c.run('recording'), false);
});

test('Master uses server-owned start and stop with a serialized save update', async () => {
  const c=setup(false,{role:'master'});await c.run('startRecording()');
  assert.deepEqual(c.calls.filter(e=>e.endpoint==='/api/bothview/action').map(e=>e.body.action),['save','start']);
  assert.equal(c.calls.some(e=>e.endpoint==='/start_recording'),false);
  assert.equal(c.run('recording'),true);
  await c.run('stopRecording()');assert.equal(c.run('recording'),false);
});

test('Slave PC start only arms; PC stop cancels waiting without a frame', async () => {
  const c=setup(false,{role:'slave'});await c.run('startRecording()');
  assert.deepEqual(c.calls.filter(e=>e.endpoint==='/api/bothview/action').map(e=>e.body.action),['save','arm']);
  assert.equal(c.calls.some(e=>e.endpoint==='/start_recording'),false);
  assert.equal(c.element('stopButton').disabled,false);
  await c.run('stopRecording()');assert.equal(c.element('recordButton').disabled,false);
  assert.equal(c.element('stopButton').disabled,true);
});

test('managed stop failure preserves the active session for retry', async () => {
  const c=setup(false,{role:'master',failControllerStop:true});await c.run('startRecording()');
  await assert.rejects(c.run('stopRecording()'),/stop failed/);
  assert.equal(c.run('recording'),true);assert.equal(c.run('activeSessionId'),'managed-session');
});

test('a delayed frame service restores the actual configured recording path', () => {
  const c=setup(false,{role:'slave'});
  c.run("applyInitialSaveLocation({save_location:'/Volumes/recordings'})");
  assert.equal(c.element('save_location').value,'/Volumes/recordings');
  c.element('save_location').value='/Volumes/user-choice';
  c.run("applyInitialSaveLocation({save_location:'/Volumes/old-path'})");
  assert.equal(c.element('save_location').value,'/Volumes/user-choice');
});

test('normal BothView never accesses the additional EVS', async () => {
  const c = setup(false); await c.run('startRecording()'); await c.run('syncCaptureActivity()'); await c.run('stopRecording()');
  assert.equal(c.calls.some(c => c.port === '5003'), false);
});

test('offline additional EVS prevents every recording from starting', async () => {
  const c = setup(true, {offline: '5003'});
  await assert.rejects(c.run('startRecording()'), /追加EVSが未接続/);
  assert.equal(c.calls.some(c => c.endpoint === '/start_recording'), false);
});

test('additional EVS start failure rolls back primary and never starts frame', async () => {
  const c = setup(true, {failStart: '5003'});
  await assert.rejects(c.run('startRecording()'), /start failed/);
  assert.equal(c.recording.size, 0);
  assert.equal(c.calls.some(c => c.port === '5002' && c.endpoint === '/start_recording'), false);
  assert.equal(c.run('activeSessionId'), null);
});

test('frame start failure rolls back both EVS', async () => {
  const c = setup(true, {failStart: '5002'});
  await assert.rejects(c.run('startRecording()'), /start failed/);
  assert.equal(c.recording.size, 0);
  assert.deepEqual(c.calls.filter(c => c.endpoint === '/stop_recording').map(c => c.port), ['5002', '5001', '5003']);
});

test('failed stop remains retryable and never reports completion', async () => {
  const c = setup(true); await c.run('startRecording()'); c.options.failStop = '5003';
  await assert.rejects(c.run('stopRecording()'), /停止を確認できません/);
  assert.equal(c.run('recording'), true);
  assert.ok(c.run('activeSessionId'));
  c.options.failStop = null; await c.run('stopRecording()');
  assert.equal(c.recording.size, 0); assert.equal(c.run('recording'), false);
});

test('heartbeat includes all three cameras', async () => {
  const c = setup();
  await c.run('syncCaptureActivity()');
  assert.deepEqual(c.calls.filter(c => c.endpoint === '/set_capture_active').map(c => c.port), ['5001', '5002', '5003']);
});

test('additional playback uses its own epoch and host time, and clears out-of-range image', () => {
  const c = setup();
  c.run(`selectedHasExtraEvs = true; extraPlaybackManifest = {session_id:'sample',started_utc_ns:1000000000,duration_us:2000000,segments:[{epoch:0,start_us:0,end_us:1000000},{epoch:1,start_us:1000000,end_us:2000000}]};
    renderExtraPlayback({host_utc_ns:2500000000, raw_time_us:999999}, 'sample');`);
  assert.match(c.element('extraEvsPlaybackImage').src, /evs\/evs_b\/1\/500000.jpg/);
  c.run("renderExtraPlayback({host_utc_ns:4000000000}, 'sample')");
  assert.equal(c.element('extraEvsPlaybackImage').src, undefined);
  assert.match(c.element('extraEvsPlaybackMeta').textContent, /記録範囲外/);
});

test('bias controls target the chosen camera and display SDK readback including zero', async () => {
  const c = setup();
  c.element('extra_bias_on').value = '0'; c.element('extra_bias_off').value = '10';
  await c.run('setExtraBias()');
  const writes = c.calls.filter(c => c.endpoint === '/set_bias');
  assert.equal(writes.length, 1);
  assert.equal(writes[0].port, '5003');
  assert.deepEqual(writes[0].body, {bias_diff_on: 0, bias_diff_off: 10});
  assert.match(c.element('extraBiasReadback').textContent, /ON=0 \/ OFF=10/);
  await c.run('readBias()');
  assert.equal(c.calls.at(-1).port, '5001');
  assert.equal(c.element('bias_on').value, 3);
  assert.equal(c.element('bias_on').min, -35);
});

test('fractional biases never reach a camera', async () => {
  const c = setup();
  c.element('extra_bias_on').value = '0.5'; c.element('extra_bias_off').value = '10';
  await assert.rejects(c.run('setExtraBias()'), /整数/);
  assert.equal(c.calls.some(c => c.endpoint === '/set_bias'), false);
});

test('focus open, renewal and close affect only the selected camera', async () => {
  const c = setup();
  await c.run("openFocusPreview({id:'extraEvsVideo',src:'normal.jpg',alt:'追加EVS'})");
  assert.equal(c.element('videoDialog').open, true);
  assert.match(c.element('dialogVideo').src, /5003\/video_feed\?focus_preview=/);
  assert.match(c.element('dialogStatus').textContent, /高解像度/);
  await c.run('refreshFocusPreview()');
  await c.run('releaseFocusPreview()');
  assert.equal(c.element('dialogVideo').src, undefined);
  assert.deepEqual(c.calls.map(c => c.port), ['5003', '5003', '5003']);
  assert.deepEqual(c.calls.map(c => c.body.active), [true, true, false]);
  assert.equal(new Set(c.calls.map(c => c.body.lease_id)).size, 1);
});

test('late focus response after close releases the lease without reopening the image', async () => {
  let resolve;
  const c = setup(true, {focusWait: new Promise(r => { resolve = r; })});
  const open = c.run("openFocusPreview({id:'frameVideo',src:'normal.jpg',alt:'FRAME'})");
  await c.run('releaseFocusPreview()');
  resolve(); await open;
  assert.equal(c.element('dialogVideo').src, undefined);
  assert.equal(c.calls.at(-1).body.active, false);
});

test('failed focus request retains normal stream and shows the failure', async () => {
  const c = setup(true, {failFocus: true});
  await c.run("openFocusPreview({id:'evsVideo',src:'normal.jpg',alt:'EVS'})");
  assert.equal(c.element('dialogVideo').src, 'normal.jpg');
  assert.match(c.element('dialogStatus').textContent, /通常画質/);
});

test('export estimate uses duration, slow speed and total side-by-side width', () => {
  const c = setup(false);
  c.run(`selectedRecordingId = exportSourceSession = 'sample'; exportSource = {
    duration_seconds: 8, width: 1800, height: 1012, source_fps: 52,
    presets: {standard: {width: 1280, maxrate_kbps: 3000}}
  };`);
  for (const [id, value] of Object.entries({exportStart:'2', exportEnd:'6', exportSpeed:'0.25', exportFps:'30', exportQuality:'standard', exportLayout:'side_by_side'})) c.element(id).value = value;
  c.run('updateExportEstimate()');
  assert.match(c.element('exportEstimate').textContent, /16.00秒.*1280×360/);
  assert.equal(c.element('exportStartButton').disabled, false);
  c.element('exportEnd').value = '1';
  c.run('updateExportEstimate()');
  assert.equal(c.element('exportStartButton').disabled, true);
});

test('export range marks use source clock and include final frame duration', () => {
  const c = setup(false);
  c.run(`selectedRecordingId = exportSourceSession = 'sample';
    exportSource = {duration_seconds: 3, frame_interval_seconds: .02, clock: 'host_monotonic_ns', first_timestamp_ns: 1000000000};
    playbackManifest = {frames: [{relative_ms: 0, host_monotonic_ns: 2500000000}]}; playbackIndex = 0;
    updateExportEstimate = () => {}; markExportRange(false);`);
  assert.equal(c.element('exportStart').value, '1.500');
  c.run('markExportRange(true)');
  assert.equal(c.element('exportEnd').value, '1.520');
});

test('export job disables double submission and preserves failure detail', () => {
  const c = setup(false);
  c.run(`updateExportEstimate = () => {}; renderExportJob({id: 'one', session_id: 's', state: 'running', progress: 24});`);
  assert.equal(c.run('exportIsBusy()'), true);
  assert.equal(c.element('exportCancelButton').hidden, false);
  c.run(`renderExportJob({id: 'one', state: 'failed', message: 'disk full'});`);
  assert.equal(c.run('exportIsBusy()'), false);
  assert.match(c.element('exportStatus').textContent, /disk full/);
});


test('export scope follows selected recording and excludes additional EVS', () => {
  const c = setup(true);
  c.element('exportLayout').value = 'side_by_side';
  c.run('selectedHasExtraEvs = true; updateExportEstimate();');
  assert.match(c.element('exportScopeNote').textContent, /左：BothViewのフレーム.*右：BothViewのEVS/);
  assert.match(c.element('exportScopeNote').textContent, /追加EVSは動画に含めません/);
  c.run('selectedHasExtraEvs = false; updateExportEstimate();');
  assert.doesNotMatch(c.element('exportScopeNote').textContent, /追加EVS/);
  assert.equal(c.calls.length, 0);
});


test('overlay export uses playback opacity and one-frame geometry', () => {
  const c = setup(false);
  c.element('exportLayout').value = 'overlay';
  c.element('exportQuality').value = 'standard';
  c.element('exportStart').value = '0'; c.element('exportEnd').value = '1';
  c.element('exportSpeed').value = '1'; c.element('exportFps').value = '30';
  c.element('playbackOpacity').value = '.45'; c.element('playbackWindow').value = '33000';
  c.element('playbackPalette').value = 'magenta_cyan';
  c.run("selectedRecordingId = 'sample'; exportSourceSession = 'sample'; exportSource = {duration_seconds:1, width:1800,height:1012,source_fps:10,presets:{standard:{width:1280,maxrate_kbps:3000}}}");
  const options = c.run('videoExportOptions()');
  assert.equal(options.layout, 'overlay'); assert.equal(options.opacity, .45);
  c.run('updateExportEstimate()');
  assert.match(c.element('exportEstimate').textContent, /1280×720/);
  assert.match(c.element('exportScopeNote').textContent, /重ね/);
});

test('image storage selection is sent only to the frame service', async () => {
  const c = setup(true);
  c.element('imageStorage').value = 'compact_quarter';
  await c.run('setImageStorage()');
  const requests = c.calls.filter(e => e.endpoint === '/set_image_storage');
  assert.equal(requests.length, 1); assert.equal(requests[0].port, '5002');
  assert.equal(requests[0].body.mode, 'compact_quarter');
});


test('capture save path initialization does not read the playback directory', async () => {
  const c = setup(false);
  await c.run('initializeSaveLocation()');
  assert.equal(c.calls.some(e => e.endpoint === '/status'), true);
  assert.equal(c.calls.some(e => e.endpoint === '/recordings'), false);
});
