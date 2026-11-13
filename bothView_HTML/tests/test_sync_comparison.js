const {test}=require('node:test');
const assert=require('node:assert/strict');
const vm=require('node:vm');
const fs=require('node:fs');
const path=require('node:path');
function setup(failed=false){
 const elements=new Map();const downloads=[];const requests=[];
 const ctx=new Proxy({}, {get:()=>()=>{}});
 function element(id){if(!elements.has(id))elements.set(id,{id,value:'',checked:false,hidden:true,disabled:false,textContent:'',children:[],listeners:{},
  addEventListener(type,fn){this.listeners[type]=fn;},append(...items){this.children.push(...items);},replaceChildren(){this.children=[];},
  getContext(){return ctx;},click(){downloads.push(this.download);},width:1100,height:310});return elements.get(id);}
 const report={mode:'relative',parameters:{master_anchor:1,slave_anchor:1,tolerance_us:3000},metrics:{matched_pairs:3,median_delta_us:0,p95_absolute_deviation_us:2,peak_to_peak_us:4,drift_us_per_s:0,detrended_p95_us:2,duration_s:.2},
  master:{epoch:1,reference_edges:3,frame_audit:{}},slave:{epoch:1,reference_edges:3,frame_audit:{}},master_unmatched:{internal_count:0,boundary_count:0},slave_unmatched:{internal_count:0,boundary_count:0},ambiguous_master_signals:[],warnings:['基準対応は未検証'],pairs:[{elapsed_s:0,delta_us:0},{elapsed_s:.1,delta_us:2},{elapsed_s:.2,delta_us:-2}]};
 const context=vm.createContext({document:{getElementById:element,querySelectorAll:()=>[],createElement:()=>element('created'+Math.random())},
  fetch:async(url,options)=>{requests.push(JSON.parse(options.body));return {ok:!failed,json:async()=>failed?{status:'error',message:'読戻し未確認'}:{status:'success',report}};},
  URL:{createObjectURL:()=>'',revokeObjectURL(){}},Blob,setTimeout:fn=>fn(),console});
 vm.runInContext(fs.readFileSync(path.join(__dirname,'../static/syncComparison.js'),'utf8'),context);
 return {element,downloads,requests};
}
test('comparison renders relative basis, unknown audit counts, and downloadable results',async()=>{
 const c=setup();await c.element('compareForm').listeners.submit({preventDefault(){}});
 assert.equal(c.element('results').hidden,false);assert.match(c.element('resultTitle').textContent,/絶対遅延は測定不可/);
 assert.equal(c.element('audit').children[0].children[4].textContent,'—');
 c.element('downloadJson').listeners.click();c.element('downloadCsv').listeners.click();
 assert.deepEqual(c.downloads,['sync-comparison.json','sync-comparison-pairs.csv']);
 assert.equal(c.element('compareButton').disabled,false);
});
test('validation error hides old results and restores compare button',async()=>{
 const c=setup(true);await c.element('compareForm').listeners.submit({preventDefault(){}});
 assert.equal(c.element('results').hidden,true);assert.equal(c.element('compareButton').disabled,false);
 assert.equal(c.element('message').textContent,'読戻し未確認');
});

test('common-clock auto mode disables manual anchors and sends explicit alignment',async()=>{
 const c=setup();c.element('autoAlign').checked=true;c.element('sharedClock').checked=true;
 c.element('sharedClock').listeners.change();
 assert.equal(c.element('masterAnchor').disabled,true);assert.equal(c.element('slaveAnchor').disabled,true);
 assert.equal(c.element('autoAlign').disabled,false);
 await c.element('compareForm').listeners.submit({preventDefault(){}});
 assert.equal(c.requests[0].alignment,'auto');assert.equal(c.requests[0].shared_clock,true);
 c.element('sharedClock').checked=false;c.element('sharedClock').listeners.change();
 assert.equal(c.element('masterAnchor').disabled,false);assert.equal(c.element('autoAlign').disabled,true);
});
