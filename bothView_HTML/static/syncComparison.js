'use strict';
const el=id=>document.getElementById(id);
let report=null;
const number=(v,d=3)=>v===null||v===undefined?'—':Number(v).toLocaleString('ja-JP',{maximumFractionDigits:d});
async function post(url,body){
  const response=await fetch(url,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)});
  const data=await response.json();
  if(!response.ok||data.status==='error')throw new Error(data.message||'比較に失敗しました。');
  return data;
}
for(const button of document.querySelectorAll('[data-browse]'))button.addEventListener('click',async()=>{
  button.disabled=true;
  try{const data=await post('/api/sync-comparison/folder',{});if(data.path)el(button.dataset.browse+'Path').value=data.path;}
  catch(error){el('message').textContent=error.message;el('message').className='error';}
  finally{button.disabled=false;}
});
function updateAlignmentControls(){
  const shared=el('sharedClock').checked;el('autoAlign').disabled=!shared;
  for(const side of ['master','slave'])el(side+'Anchor').disabled=shared&&el('autoAlign').checked;
}
el('sharedClock').addEventListener('change',updateAlignmentControls);
el('autoAlign').addEventListener('change',updateAlignmentControls);
updateAlignmentControls();
el('compareForm').addEventListener('submit',async event=>{
  event.preventDefault();el('compareButton').disabled=true;el('results').hidden=true;report=null;
  el('message').className='';el('message').textContent='露光信号と保存監査を比較しています…';
  const options={master_path:el('masterPath').value,slave_path:el('slavePath').value,
    master_epoch:el('masterEpoch').value===''?null:Number(el('masterEpoch').value),slave_epoch:el('slaveEpoch').value===''?null:Number(el('slaveEpoch').value),
    master_anchor:Number(el('masterAnchor').value),slave_anchor:Number(el('slaveAnchor').value),shared_clock:el('sharedClock').checked,
    alignment:el('sharedClock').checked&&el('autoAlign').checked?'auto':'manual'};
  if(el('tolerance').value!=='')options.tolerance_us=Number(el('tolerance').value);
  try{report=(await post('/api/sync-comparison',options)).report;render(report);el('message').textContent='比較完了。同期の成立判定には、下の前提も確認してください。';}
  catch(error){el('message').textContent=error.message;el('message').className='error';}
  finally{el('compareButton').disabled=false;}
});
function render(r){
  el('results').hidden=false;
  el('resultTitle').textContent=r.mode==='shared_clock'?(r.alignment_method==='automatic_common_clock'?'共通時計で自動照合（時刻補正なし）':'共通時計での時刻差（手動対応）'):'相対比較（絶対遅延は測定不可）';
  el('basis').textContent=`${r.alignment_method==='automatic_common_clock'?'自動で選択した最初の対応':'基準信号'} Master #${r.parameters.master_anchor} ↔ Slave #${r.parameters.slave_anchor} ／ 許容差 ${number(r.parameters.tolerance_us)} µs ／ 使用epoch ${r.master.epoch}・${r.slave.epoch}`;
  el('metrics').replaceChildren();
  for(const [label,value,unit] of [
    ['対応した露光信号',r.metrics.matched_pairs,'組'],['時刻差の中央値',r.metrics.median_delta_us,'µs'],
    ['中央値からの偏差・95%',r.metrics.p95_absolute_deviation_us,'µs'],['最大 − 最小',r.metrics.peak_to_peak_us,'µs'],
    ['ずれの変化率',r.metrics.drift_us_per_s,'µs/秒'],['直線傾向を除いた揺らぎ・95%',r.metrics.detrended_p95_us,'µs']]){
    const box=document.createElement('div');box.className='metric';const strong=document.createElement('strong');strong.textContent=`${number(value)} ${unit}`;
    const span=document.createElement('span');span.textContent=label;box.append(strong,span);el('metrics').append(box);
  }
  el('audit').replaceChildren();
  for(const side of ['master','slave']){
    const s=r[side],a=s.frame_audit,u=r[side+'_unmatched'];const tr=document.createElement('tr');
    for(const value of [side==='master'?'Master':'Slave',s.reference_edges,u.internal_count,u.boundary_count,a.frame_id_missing,a.incomplete_frames,a.queue_dropped,a.save_failures]){
      const td=document.createElement('td');td.textContent=typeof value==='string'?value:number(value,0);tr.append(td);
    }el('audit').append(tr);
  }
  el('unmatched').textContent=JSON.stringify({master:r.master_unmatched,slave:r.slave_unmatched,ambiguous_master_signals:r.ambiguous_master_signals},null,2);
  el('warnings').replaceChildren();for(const warning of r.warnings){const li=document.createElement('li');li.textContent=warning;el('warnings').append(li);}
  draw(r);
}
function draw(r){
  const c=el('chart'),ctx=c.getContext('2d'),w=c.width,h=c.height,pad=65;
  ctx.clearRect(0,0,w,h);const rows=r.pairs;
  let xmin=Infinity,xmax=-Infinity,ymin=Infinity,ymax=-Infinity;
  for(const row of rows){xmin=Math.min(xmin,row.elapsed_s);xmax=Math.max(xmax,row.elapsed_s);ymin=Math.min(ymin,row.delta_us);ymax=Math.max(ymax,row.delta_us);}
  if(ymax===ymin){ymin-=1;ymax+=1;}const margin=(ymax-ymin)*.12;ymin-=margin;ymax+=margin;
  const x=v=>pad+(v-xmin)/(xmax-xmin||1)*(w-pad-20),y=v=>h-pad-(v-ymin)/(ymax-ymin)*(h-pad-20);
  ctx.font='13px system-ui';ctx.lineWidth=1;
  for(let i=0;i<=4;i++){const yy=ymin+(ymax-ymin)*i/4;ctx.strokeStyle='#2c3d52';ctx.beginPath();ctx.moveTo(pad,y(yy));ctx.lineTo(w-20,y(yy));ctx.stroke();ctx.fillStyle='#bccde0';ctx.fillText(number(yy,2),3,y(yy)+4);
    const xx=xmin+(xmax-xmin)*i/4;ctx.fillText(number(xx,2),x(xx)-10,h-28);}
  // Min/max envelope per bucket preserves narrow excursions on long recordings.
  const stride=Math.max(1,Math.ceil(rows.length/1000));ctx.fillStyle='#80d7ff';
  for(let i=0;i<rows.length;i+=stride){let low=rows[i],high=rows[i];for(let j=i+1;j<Math.min(i+stride,rows.length);j++){if(rows[j].delta_us<low.delta_us)low=rows[j];if(rows[j].delta_us>high.delta_us)high=rows[j];}
    for(const row of [low,high]){ctx.beginPath();ctx.arc(x(row.elapsed_s),y(row.delta_us),2,0,Math.PI*2);ctx.fill();}}
  el('chartMeta').textContent=`全${number(rows.length,0)}組、比較時間 ${number(r.metrics.duration_s)}秒。長い記録は区間ごとの最小・最大を表示。全対応と未対応の情報はJSONに保存できます。`;
}
function download(name,type,text){const url=URL.createObjectURL(new Blob([text],{type}));const a=document.createElement('a');a.href=url;a.download=name;a.click();setTimeout(()=>URL.revokeObjectURL(url),1000);}
el('downloadJson').addEventListener('click',()=>{if(report)download('sync-comparison.json','application/json',JSON.stringify(report,null,2));});
el('downloadCsv').addEventListener('click',()=>{if(!report)return;const keys=Object.keys(report.pairs[0]);const quote=v=>'"'+String(v??'').replaceAll('"','""')+'"';
  download('sync-comparison-pairs.csv','text/csv;charset=utf-8','\uFEFF'+[keys,...report.pairs.map(r=>keys.map(k=>r[k]))].map(row=>row.map(quote).join(',')).join('\r\n'));});
