const $=id=>document.getElementById(id);
let refreshing=false, retries=0;
function openPair(){const id=$('pairSession').value;if(!id)return;for(const [name,port] of [['A',5002],['B',5004]])$('review'+name).src=`bothViewer.html?mode=review&frame_port=${port}&session=${encodeURIComponent(id)}`;}
async function refreshPair(){
  if(refreshing)return;refreshing=true;$('openPair').disabled=true;
  try{
    const data=await Promise.all([5002,5004].map(async port=>{const response=await fetch(`http://127.0.0.1:${port}/recordings`);if(!response.ok)throw new Error('保存データを取得できません。');return response.json();}));
    const ids=new Set(data[1].sessions.filter(s=>['both','both_evs'].includes(s.kind)).map(s=>s.session_id));
    const common=data[0].sessions.filter(s=>ids.has(s.session_id)&&['both','both_evs'].includes(s.kind));
    const options=common.map(s=>{const o=document.createElement('option');o.value=o.textContent=s.session_id;return o;});
    if(!options.length){const o=document.createElement('option');o.value='';o.textContent='共通のセッションがありません';options.push(o);}
    $('pairSession').replaceChildren(...options);
    $('pairMessage').textContent=`共通 ${common.length} セッション · A: ${data[0].save_location} · B: ${data[1].save_location}`;
    $('openPair').disabled=!common.length;retries=0;
    if(common.length)openPair();
  }catch(error){
    if(retries++<10){$('pairMessage').textContent='保存データのサービスを準備しています…';setTimeout(refreshPair,1000);}
    else $('pairMessage').textContent='保存データを取得できません。一覧を更新して再試行してください。 '+error.message;
  }finally{refreshing=false;}
}
$('openPair').addEventListener('click',openPair);$('refreshPair').addEventListener('click',()=>{retries=0;refreshPair();});refreshPair();
