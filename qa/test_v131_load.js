'use strict';
// Node-only, deterministic, no workspace, browser or model calls.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const A = require('../src/performance_analysis_core.js');
const source = name => fs.readFileSync(path.join(__dirname, '../src', name), 'utf8');
const point = (id,n,c,extra={}) => ({
  id,n,c,source:'baseline',method:'fixed',phase:'完整PD',scene:'固定负载',
  model:'QA',weights:'QA',version:'1',device:'A3',path:'MA_SERVICE',deploy:'PD混部',
  quant:'FP16',parallel:'TP8',context:131072,input:16384,output:1024,prefix:0,g:0,
  rate:0.5,durationPolicy:60,cards:32,dataset:'normal',dp:1,prefixTest:false,think:false,
  env:Array(9).fill('QA'),issues:[],qps:c/16,ttft90:1000,tpot90:10,
  scopes:{qps:'rate',ttft90:'first',tpot90:'next'},targets:[],repeat:1,seed:0,
  warmup:1,file:'QA.csv',suiteId:'QA',...extra
});
const slo={mode:'custom',ttft:5000,tpot:20};
const analyze=(group,axis)=>A.analyze(group,axis,new Map(),{gain:60,delay:50},slo);
for (const axis of Object.keys(A.axes)) for (const strict of [false,true]) {
  const rows=[point('bad1',16,32),point('bad2',32,64),point('equal',32,32)];
  const before=JSON.stringify(rows);
  const groups=A.groups(rows,axis,strict);
  assert.equal(groups.length,3);
  for (const r of rows.slice(0,2)) {
    const g=groups.find(x=>x.points.includes(r)), a=analyze(g,axis);
    assert.equal(g.grade,'C');
    assert(g.blockers.includes(A.shortLoadReason));
    assert.equal(A.nc(r),null);
    assert.equal(A.reference(r,slo).state,'待核');
    assert.equal(a.lastPass,null);
    assert.equal(a.boundary,A.shortLoadReason);
    assert.deepEqual([a.levels,a.peaks,a.intervals,A.suggestions(a,axis,128,()=>1)],[[],[],[],[]]);
  }
  assert.equal(JSON.stringify(rows),before);
}
for(const rate of [0,0.5,1000]) {
  const controls=[point('eq',32,32,{rate}),point('eq2',64,64,{rate})];
  const result=analyze(A.groups(controls,'c',true)[0],'c');
  assert.equal(result.lastPass.x,64);
  assert.equal(result.intervals[0].gain,100);
}
const rateSweep=[point('low',16,2),point('higher',32,2,{rate:1})];
assert.equal(analyze(A.groups(rateSweep,'rate')[0],'rate').lastPass.x,1);
assert.equal(A.shortLoad(null,32),false);
assert.equal(A.shortLoad(0,32),true);

// Exercise the actual heatmap eligibility and offline / legacy dual-path projection.
const inert={addEventListener(){}};
const ctx=vm.createContext({PerformanceAnalysis:A,window:inert,document:inert,go(){},
  BASELINE_RATE_HEADERS:[],BASELINE_COUNT_HEADERS:[],PREFIX_LABEL:'prefix',M8:{},METRICS8:[],
  baselineBinding103:()=>null,pendingPrefixConflict:()=>false,prefixRatio:x=>x,
  frozenPrefixRatio:(_,row)=>row.prefix_ratio,normHeader8:x=>x,DB:{}
});
vm.runInContext(source('baseline_key.js'),ctx);
vm.runInContext(source('dual_path_compare.js'),ctx);
vm.runInContext(source('baseline_heatmap.js').replace('function eligible(r) {',
  'globalThis.checkHeat = eligible; function eligible(r) {'),ctx);
for (const [n,c,ok] of [[16,32,false],[0,32,false],[32,32,true],[320,32,true],['','32',false]]) {
  assert.equal(ctx.checkHeat({...point('id',n,c),prefixRatio:'0'}),ok);
}
for (const [n,c,ok] of [[16,32,false],[0,32,false],['1,000','1,001',false],[32,32,true],
                       [640,64,true],[4,2,true],[4,null,true],[null,2,true]]) {
  const route='MA_SERVICE';
  const profile={mode:'fixed',model:'QA',quant:'FP16',device:'A3',cards:32,version:'1',deploy:'PD混部',context:131072};
  const row={name:'case',case_id:'C',phase:'完整PD',input_len:16384,output_len:1024,
    data_num:640,concurrency:64,request_rate:0.5,prefix_ratio:0,prefix_num:0};
  const suite={id:'s',version:'1',profile,route,rows:[row]};
  const run={id:'r',suiteId:'s',caseId:'C',name:'case',values:{total_req:n,max_concurrency:c}};
  ctx.DB={suites:[suite],results:[run]};
  const key=vm.runInContext('BASELINE_KEY.make(DB.suites[0].profile, DB.suites[0].rows[0], "MA_SERVICE", 0).key',ctx);
  assert(key);
  ctx.DB.baselineGovernance={version:'baseline_key_v1',active:[{key,runId:'r',releaseId:'rel',kind:'fixed'}]};
  const before=JSON.stringify(ctx.DB);
  const packet=ctx.dualOfflineProjection(), record=packet.records[0];
  assert.equal(record.issues.length,ok?0:1);
  assert.equal(record.observed.total_req,n);
  assert.equal(record.observed.max_concurrency,c);
  assert.equal(ctx.dualGroups(packet).groups.length,Number(ok));
  record.issues=[]; // prior-version shared projection
  assert.equal(ctx.dualGroups(packet).pending.length,Number(!ok));
  assert.equal(JSON.stringify(ctx.DB),before);
}
console.log('PASS I05: 6 axes × 2 strict modes, N=C, low rate, heatmap, dual offline and legacy projection');
