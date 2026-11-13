const API = /^https?:$/.test(location.protocol) ? location.origin : 'http://127.0.0.1:5050';
const $ = id => document.getElementById(id);
const MODES = {
  capture_evs_single: {title:'EVS×1', evs:1, frame:0},
  capture_evs_dual: {title:'EVS–EVS', evs:2, frame:0},
  capture_both: {title:'BothView×1', evs:1, frame:1},
  capture_both_evs: {title:'BothView–EVS', evs:2, frame:1},
  capture_both_dual: {title:'BothView–BothView', evs:2, frame:2},
};
let pendingMode = null;
let inventory = {evs:[], frame:[]};
let loadingSetup = 0;
async function json(url, options) {
  const response = await fetch(url, options);
  const data = await response.json();
  if (!response.ok || data.status === 'error') throw new Error(data.message || `HTTP ${response.status}`);
  return data;
}
const post = (path, body, signal) => json(API + path, {method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify(body), signal});
function fillCameraDefaults() {
  if (!pendingMode) return;
  const mode = MODES[pendingMode];
  for (const [prefix, values, count] of [['evs', inventory.evs, mode.evs], ['frame', inventory.frame, mode.frame]]) {
    for (let i=1; i<=count; i++) {
      const field = $(prefix+i);
      if (!field.value && values[i-1]) field.value = values[i-1];
    }
  }
}
async function loadCameras() {
  $('cameraMessage').textContent = 'カメラを検出しています…';
  $('refreshCameras').disabled = true;
  const results = await Promise.allSettled([json(API+'/api/cameras'), json(API+'/api/frame-cameras')]);
  inventory.evs = results[0].status === 'fulfilled' ? results[0].value.cameras : [];
  inventory.frame = results[1].status === 'fulfilled' ? results[1].value.cameras.map(c=>c.id) : [];
  for (const [id, values] of [['evsCameras',inventory.evs], ['frameCameras',inventory.frame]]) {
    $(id).replaceChildren(...values.map(value => {const option=document.createElement('option'); option.value=value; return option;}));
  }
  const errors = results.filter(r=>r.status==='rejected').map(r=>r.reason.message);
  $('cameraMessage').textContent = `EVS ${inventory.evs.length}台 · フレーム ${inventory.frame.length}台。未接続でも構成設定の保存と保存データの確認ができます。` + (errors.length ? ' 検出情報: '+errors.join(' / ') : '');
  $('refreshCameras').disabled = false;
  fillCameraDefaults();
}
function showRoleHelp() {
  if (!pendingMode) return;
  const mode = MODES[pendingMode];
  const slave = $('captureRole').value === 'slave';
  if (!mode.frame) {
    $('roleHelp').textContent = 'EVSのMaster／Slaveは時計同期の役割です。録画開始・終了は、このPCのボタンで操作します。別PCの録画には連動しません。' + (mode.evs===2?' A・BはこのPCでまとめて録画します。':'');
  } else if (mode.evs===1) {
    $('roleHelp').textContent = slave
      ? 'Slave：外部Masterの撮像パルスで撮像し、録画ON/OFF信号で保存を開始・停止します。PCの停止ボタンで待機も解除できます。'
      : 'Master：PCで録画開始・停止を操作します。外部Slaveには撮像パルスと録画ON/OFF信号を出します。';
  } else if (mode.frame===2) {
    $('roleHelp').textContent = 'A・Bのカメラ対応を指定してください。選択したMasterをPCで操作し、Slaveの保存準備が整ってから撮像を開始します。両フレームカメラ間の信号配線が必要です。';
  } else {
    $('roleHelp').textContent = 'BothViewがMaster、追加EVSがSlaveです。このPCのボタンで両方の録画を開始・停止します。EVSの時計を揃える場合は時計同期を有効にしてください。';
  }
  $('launchCapture').textContent = mode.evs===1 ? `${slave?'Slave':'Master'}で起動` : 'この構成で起動';
}
function configuration() {
  return {role:$('captureRole').value, masterUnit:$('masterUnit').value,
    evs1:$('evs1').value.trim(), evs2:$('evs2').value.trim(), frame1:$('frame1').value.trim(), frame2:$('frame2').value.trim(),
    evsClockSync:$('evsClockSync').checked,
    bothview:{role:$('captureRole').value, frameLine:$('bothviewFrameLine').value,
      frameActivation:$('bothviewFrameEdge').value, recordLine:$('bothviewRecordLine').value,
      recordActiveHigh:$('bothviewRecordHigh').value==='true', startDelayMs:Number($('bothviewDelay').value)}};
}
async function openSetup(mode) {
  const requestId = ++loadingSetup;
  pendingMode = mode;
  const m = MODES[mode];
  $('captureSetup').hidden = false;
  $('captureSetupTitle').textContent = m.title+' · 構成設定';
  $('captureSetupMessage').textContent = '保存済みの設定を読み込み中…';
  $('launchCapture').disabled = $('saveCaptureSettings').disabled = true;
  $('singleRoleLabel').hidden = m.evs!==1;
  $('masterUnitLabel').hidden = !(m.evs===2 && mode!=='capture_both_evs');
  $('unitB').hidden = m.evs!==2;
  $('frame1Label').hidden = m.frame===0;
  $('frame2Label').hidden = m.frame!==2;
  $('evs1').placeholder = m.evs===2 ? 'EVSのIDを指定' : '単体構成では自動選択可';
  $('frame1').placeholder = m.frame===2 ? 'フレームカメラのIDを指定' : '1台だけなら自動選択可';
  $('bothviewFields').hidden = !m.frame;
  $('unitATitle').textContent = m.frame ? 'BothView A：フレーム＋EVSの組' : 'EVS A';
  $('unitBTitle').textContent = m.frame===2 ? 'BothView B：フレーム＋EVSの組' : 'EVS B（追加側）';
  $('masterUnit').options[0].textContent = m.frame===2 ? 'BothView A' : 'EVS A';
  $('masterUnit').options[1].textContent = m.frame===2 ? 'BothView B' : 'EVS B';
  try {
    const data = await json(API+'/api/capture/configuration?mode='+encodeURIComponent(mode));
    if (requestId !== loadingSetup) return;
    const c = data.configuration, io = c.bothview;
    $('captureRole').value=c.role; $('masterUnit').value=c.masterUnit;
    for(const id of ['evs1','evs2','frame1','frame2']) $(id).value=c[id];
    $('evsClockSync').checked=c.evsClockSync;
    $('bothviewFrameLine').value=io.frameLine; $('bothviewFrameEdge').value=io.frameActivation;
    $('bothviewRecordLine').value=io.recordLine; $('bothviewRecordHigh').value=String(io.recordActiveHigh); $('bothviewDelay').value=io.startDelayMs;
    fillCameraDefaults(); showRoleHelp();
    $('captureSetupMessage').textContent='';
    $('launchCapture').disabled=$('saveCaptureSettings').disabled=false;
  } catch(error) {if(requestId===loadingSetup) $('captureSetupMessage').textContent=error.message;}
  $('captureSetup').scrollIntoView({behavior:'smooth',block:'start'});
}
async function saveConfiguration() {
  $('saveCaptureSettings').disabled=true;
  try {
    await post('/api/capture/configuration', {mode:pendingMode, configuration:configuration()});
    $('captureSetupMessage').textContent='設定を保存しました。この構成を次に起動するときに適用します。';
  } catch(error) {$('captureSetupMessage').textContent=error.message;}
  finally {$('saveCaptureSettings').disabled=false;}
}
async function launch(mode, config=null) {
  document.querySelectorAll('.mode-card').forEach(b=>b.disabled=true);
  $('launchMessage').textContent='サービスを準備しています…';
  const controller=new AbortController(); const timeout=setTimeout(()=>controller.abort(),90000);
  try {
    const data=await post('/api/launch',{mode, configuration:config},controller.signal);
    window.location.href=data.viewer_url;
  } catch(error) {
    $('launchMessage').textContent=error.name==='AbortError'?'起動処理の応答を確認できません。状態を確認してから再操作してください。':error.message;
    document.querySelectorAll('.mode-card').forEach(b=>b.disabled=false);
  } finally {clearTimeout(timeout);}
}
document.querySelectorAll('.mode-card[data-mode]').forEach(button=>button.addEventListener('click',()=>{
  if (MODES[button.dataset.mode]) openSetup(button.dataset.mode); else launch(button.dataset.mode);
}));
$('captureRole').addEventListener('change',showRoleHelp);
$('saveCaptureSettings').addEventListener('click',saveConfiguration);
$('launchCapture').addEventListener('click',()=>launch(pendingMode,configuration()));
$('cancelCapture').addEventListener('click',()=>{$('captureSetup').hidden=true;loadingSetup++;});
$('refreshCameras').addEventListener('click',loadCameras);
loadCameras();
