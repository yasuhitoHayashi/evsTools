const $=id=>document.getElementById(id);
const API=location.origin;
const mode=new URLSearchParams(location.search).get('mode');
const modes={capture_evs_single:'EVS×1',capture_evs_dual:'EVS–EVS',capture_both_dual:'BothView–BothView'};
let config=null, layout=[], actionPending=false, busy=false, initialized=false, dirty=false, polling=false, ready=false;
async function json(path,options){const response=await fetch(path,options);const data=await response.json();if(!response.ok||data.status==='error')throw new Error(data.message||`HTTP ${response.status}`);return data;}
const post=body=>json(API+'/api/capture/action',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)});
function buildLayout(c){
  config=c;
  const pair=mode==='capture_both_dual';
  layout=pair?[{port:5001,title:'BothView A · EVS',id:c.evs1},{port:5002,title:'BothView A · フレーム',id:c.frame1},{port:5003,title:'BothView B · EVS',id:c.evs2},{port:5004,title:'BothView B · フレーム',id:c.frame2}]
    :[{port:5001,title:'EVS A',id:c.evs1},...(mode==='capture_evs_dual'?[{port:5003,title:'EVS B',id:c.evs2}]:[])];
  $('modeTitle').textContent=$('captureTitle').textContent=modes[mode]; document.title=modes[mode]+' · 撮影';
  const master=c.masterUnit==='a'?'A':'B';
  $('roleSummary').textContent=pair?`BothView ${master}：Master → BothView ${master==='A'?'B':'A'}：Slave。PCのボタンで両方の録画を操作します。`
    :`時計同期の役割：${mode==='capture_evs_single'?(c.role==='slave'?'Slave':'Master'):`EVS ${master}：Master → EVS ${master==='A'?'B':'A'}：Slave`}。録画開始・終了はこのPCで操作します。別PCの録画には連動しません。`;
  $('syncSummary').textContent=(c.evsClockSync?'EVS時計同期：有効。Sync配線が必要です。':'EVS時計同期：無効。EVSの時計は独立しています。')+(pair?' フレームの撮像にはMaster→Slaveの撮像信号配線を使用します。':'');
  $('storageHelp').textContent=pair?'保存先の bothview_a と bothview_b に、同じセッションIDで保存します。':'このPCにつながるEVSを同じセッションIDで保存します。';
  $('liveGrid').replaceChildren();
  layout.forEach((camera,index)=>{
    const article=document.createElement('article'); article.className='camera-card';
    const head=document.createElement('div');head.className='camera-head';
    const title=document.createElement('b');title.textContent=camera.title; const state=document.createElement('span');state.id='state'+index;state.textContent='接続待ち';head.append(title,state);
    const image=document.createElement('img');image.className='camera-view';image.id='view'+index;image.alt=camera.title;image.src=`http://127.0.0.1:${camera.port}/video_feed`;
    const meta=document.createElement('p');meta.className='meta';meta.id='meta'+index;meta.textContent=camera.id||'自動選択';article.append(head,image,meta);$('liveGrid').append(article);
  });
}
function render(control){
  busy=!!control.session_id||['starting','recording','stopping','stop_failed'].includes(control.state);
  $('recordButton').disabled=!initialized||!ready||busy||actionPending;
  $('stopButton').disabled=!busy||actionPending;
  $('saveButton').disabled=$('saveLocation').disabled=busy||actionPending||!initialized;
  const labels={idle:'待機中',starting:'保存を準備しています',recording:'録画中',stopping:'保存を終了しています',stop_failed:'停止を確認できません。「停止」で再試行してください。',error:'録画制御エラー'};
  $('sessionText').textContent=(labels[control.state]||control.state)+(control.session_id?' · '+control.session_id:(control.last_session_id?' · 前回 '+control.last_session_id:''));
  if(control.error)$('message').textContent=control.error;
}
async function refresh(){
  if(polling)return; polling=true;
  try{
    const data=await json(API+'/api/capture/status');
    if(data.mode!==mode||!data.control||!data.configuration)throw new Error('撮影構成が変更されています。構成選択から開き直してください。');
    if(!config)buildLayout(data.configuration);
    if(!initialized){if(!dirty)$('saveLocation').value=data.save_location;initialized=true;}
    const statuses=await Promise.allSettled(layout.map(c=>json(`http://127.0.0.1:${c.port}/status`)));
    ready=statuses.every(r=>r.status==='fulfilled'&&r.value.streaming&&r.value.clock_synchronization?.applied!==false&&r.value.bothview_control?.applied!==false);
    statuses.forEach((result,index)=>{
      const s=result.status==='fulfilled'?result.value:null;
      $('state'+index).textContent=s?(s.recording?'録画中':s.streaming?'接続中':'接続待ち'):'オフライン';
      if(s?.streaming&&!layout[index].online) $('view'+index).src=`http://127.0.0.1:${layout[index].port}/video_feed?connected=${Date.now()}`;
      layout[index].online=!!s?.streaming;
      const clock=s?.clock_synchronization;
      $('meta'+index).textContent=(layout[index].id||s?.camera_selector||'自動選択')+(clock?` · 時計 ${clock.applied?(clock.readback||`${clock.requested}（読戻し未確認）`):'未適用'}`:'')+(s?.connection?.last_error?' · '+s.connection.last_error:'');
    });
    render(data.control);
  }catch(error){ready=false;$('message').textContent=error.message;$('recordButton').disabled=true;}
  finally{polling=false;}
}
async function action(name){
  if(actionPending)return;actionPending=true;$('message').textContent='';
  $('recordButton').disabled=$('stopButton').disabled=$('saveButton').disabled=true;
  try{
    if(name==='save'||(name==='start'&&dirty)){
      await post({action:'save',save_location:$('saveLocation').value,save_filename:''});dirty=false;
    }
    if(name!=='save')await post({action:name});
  }catch(error){$('message').textContent=error.message;}
  finally{actionPending=false;await refresh();}
}
$('saveLocation').addEventListener('input',()=>{dirty=true;});
$('recordButton').addEventListener('click',()=>action('start'));
$('stopButton').addEventListener('click',()=>action('stop'));
$('saveButton').addEventListener('click',()=>action('save'));
refresh();setInterval(refresh,2000);
