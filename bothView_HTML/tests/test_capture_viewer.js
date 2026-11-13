const {test}=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs');
const vm=require('node:vm');
const path=require('node:path');
function setup(mode='capture_evs_single',options={}){
  const elements=new Map();
  function element(id){if(!elements.has(id))elements.set(id,{value:'',textContent:'',disabled:false,children:[],addEventListener(){},append(...children){this.children.push(...children);},replaceChildren(...children){this.children=children;}});return elements.get(id);}
  const config={role:'slave',masterUnit:'b',evs1:'E1',evs2:'E2',frame1:'F1',frame2:'F2',evsClockSync:false};
  const control={state:'idle',session_id:null,configuration:config};
  const calls=[];
  const context=vm.createContext({URLSearchParams,Date,console,
    location:{origin:'http://127.0.0.1:5050',search:'?mode='+mode},
    document:{getElementById:element,createElement:()=>element('new'+Math.random())},
    fetch:async(url,request={})=>{
      const parsed=new URL(url);const body=request.body?JSON.parse(request.body):null;calls.push({path:parsed.pathname,body});
      let status=200,data={status:'success'};
      if(parsed.pathname==='/api/capture/status')data={...data,mode:options.serverMode||mode,control,configuration:config,save_location:'/Volumes/captures'};
      if(parsed.pathname==='/status')data={...data,streaming:!options.offline,clock_synchronization:{applied:true,readback:'standalone'}};
      if(body?.action==='start'){control.state='recording';control.session_id='session-one';}
      if(body?.action==='stop'){
        if(options.failStop){status=400;data.message='stop failed';control.state='stop_failed';control.error='stop failed';}
        else{control.state='idle';control.session_id=null;}
      }
      return {ok:status===200,status,json:async()=>data};
    },setInterval(){},
  });
  const source=fs.readFileSync(path.join(__dirname,'../static/captureViewer.js'),'utf8').replace('refresh();setInterval(refresh,2000);','');
  vm.runInContext(source,context);
  return {element,calls,options,control,run:code=>vm.runInContext(code,context)};
}

test('EVS Slave uses normal PC start and stop through the controller',async()=>{
 const c=setup();await c.run('refresh()');assert.equal(c.element('recordButton').disabled,false);
 await c.run("action('start')");assert.equal(c.control.state,'recording');
 assert.equal(c.calls.some(c=>c.body?.action==='arm'),false);
 await c.run("action('stop')");assert.equal(c.control.state,'idle');
});
test('configured save root is loaded without replacing it with a browser URL path',async()=>{
 const c=setup();await c.run('refresh()');assert.equal(c.element('saveLocation').value,'/Volumes/captures');
 await c.run("action('start')");assert.equal(c.calls.some(c=>c.body?.action==='save'),false);
});
test('edited save root is applied before recording starts',async()=>{
 const c=setup();await c.run('refresh()');c.element('saveLocation').value='/Volumes/new';c.run('dirty=true');await c.run("action('start')");
 assert.deepEqual(c.calls.filter(c=>c.body).map(c=>c.body.action),['save','start']);
});
test('stop failure preserves the session and enables retry',async()=>{
 const c=setup('capture_evs_dual',{failStop:true});await c.run('refresh()');await c.run("action('start')");await c.run("action('stop')");
 assert.equal(c.control.session_id,'session-one');assert.equal(c.element('stopButton').disabled,false);assert.equal(c.element('recordButton').disabled,true);
});
test('four camera cards retain the unit assignment and selected master',async()=>{
 const c=setup('capture_both_dual');await c.run('refresh()');assert.equal(c.run('layout.length'),4);
 assert.match(c.element('roleSummary').textContent,/BothView B：Master/);
 assert.match(c.element('storageHelp').textContent,/bothview_a/);
});
test('disconnected cameras prevent a PC start',async()=>{
 const c=setup('capture_evs_single',{offline:true});await c.run('refresh()');assert.equal(c.element('recordButton').disabled,true);
});
test('a different active mode is reported rather than controlling it',async()=>{
 const c=setup('capture_evs_single',{serverMode:'capture_both_dual'});await c.run('refresh()');assert.equal(c.element('recordButton').disabled,true);assert.match(c.element('message').textContent,/構成が変更/);
});
test('video is reattached after connection becomes available',async()=>{
 const c=setup('capture_evs_single',{offline:true});await c.run('refresh()');c.options.offline=false;await c.run('refresh()');assert.match(c.element('view0').src,/connected=/);
});
