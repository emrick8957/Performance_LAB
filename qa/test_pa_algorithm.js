'use strict';
const assert=require('node:assert/strict');
const A=require('../src/performance_analysis_core.js');
const rules={gain:60,delay:50},slo={mode:'custom',ttft:12,tpot:5};
const point=(c,qps,ttft90=10,extra={})=>({id:String(c),source:'baseline',method:'fixed',phase:'完整PD',scene:'固定负载',
  model:'QA',weights:'QA-weights',version:'1',device:'QA',path:'local',deploy:'shared',quant:'QA',parallel:'1',context:500,
  input:64,output:8,prefix:0,g:0,c,rate:0,cards:2,dataset:'normal',dp:1,prefixTest:false,think:false,pc:1,dc:1,
  pi:1,di:1,topology:'1:1',env:['QA'],scanGroup:null,issues:[],qps,ttft90,tpot90:2,scopes:{qps:'rate',ttft90:'first',tpot90:'next'},targets:[],n:c*10,repeat:1,seed:0,file:'test',ain:64,aout:8,...extra});
const calc=(ps,axis='c',reps=new Map(),r=rules,s=slo)=>A.analyze(A.groups(ps,axis)[0],axis,reps,r,s);
const z=calc([point(10,.07),point(20,.112,15)]).intervals[0];
assert.equal(z.yieldFlag,false);assert.equal(z.delayFlag,false);
assert.equal(calc([point(10,.07),point(20,.1119999,15.01)]).intervals[0].yieldFlag,true);
for(const v of [null,'',' ','unknown',NaN,Infinity,-1,false])assert.equal(A.num(v),null);
assert.equal(A.num('0'),0);
for(const [q,expect] of [[0,-100],[2,0]])assert.equal(calc([point(1,2),point(2,q)]).intervals[0].gain,expect);
assert.equal(calc([point(1,0),point(2,3)]).intervals[0].gain,null);
const ps=[point(32,4),point(70,5),point(96,5),point(70,9,10,{id:'repeat'})],a=calc([...ps,ps[0]]);
assert.deepEqual(a.levels.map(l=>l.x),[32,70,96]);assert.equal(a.group.points.length,4);
assert(a.intervals.every(i=>i.gain===null));assert.equal(a.peaks.length,1);
const b=calc(ps,'c',new Map([[a.levels[1].key,'70']]));
assert.deepEqual(b.peaks.map(p=>p.x),[70,96]);assert.equal(b.intervals[0].slope,0);
assert.equal(calc([point(1,1),point(2,.5)]).drop.x,1);
const sparse=[point(2,1,10,{weights:null}),point(3,2,10,{weights:null})];
assert.equal(A.groups(sparse,'c').length,1);
assert.equal(A.groups(sparse,'c')[0].grade,'B');
assert.equal(A.groups(sparse,'c',true).length,2);
const conflict=[point(2,1),point(3,2,10,{weights:null}),point(4,3,10,{weights:'other'})];
for (const rows of [conflict,[...conflict].reverse()]) {
  const isolated=A.groups(rows,'c');
  assert.equal(isolated.length,3);
  assert(isolated.some(g=>g.grade==='C' && g.points[0].weights===null));
}
const unknown=calc([point(2,1,10,{scopes:{ttft90:'first'}}),point(3,2,18,{scopes:{ttft90:'first'}})]).intervals[0];
assert.equal(unknown.gain,null);assert(unknown.status.includes('时延劣化')&&unknown.status.includes('收益待核'));
assert.equal(A.groups([point(2,1),point(3,1,10,{path:'other'})],'c').length,2);
assert.equal(A.groups([point(2,1),point(3,2)],'c',true).length,2);
assert.equal(A.groups([point(1,1)],'rate')[0].buckets.size,0);
for(const axis of ['input','output','prefix'])assert.equal(A.pressure.has(axis),false);
assert.equal(A.reference(point(1,1,null,{phase:'纯D',tpot90:6}),slo).state,'超限');
assert.equal(A.reference(point(1,1,11,{output:1,tpot90:null}),slo).state,'达标');
assert.equal(A.reference(point(1,1,13,{tpot90:null}),slo).state,'超限');
assert.equal(A.reference(point(1,1,null),slo).state,'待核');
assert.equal(calc([point(1,1,13),point(2,2,11)]).boundary,'非单调，需复测');
assert.equal(calc([point(1,1,10),point(2,2,null),point(3,3,14)]).boundary,'更高档证据不足');
assert.equal(calc([point(1,1,13),point(2,2,15)]).boundary,'无已测达标档');
assert.equal(calc([point(1,1),point(2,2)]).boundary,'上界未测');
const levels=calc([point(16,2,13),point(32,4,14)]);
const plans=A.suggestions(levels,'c',32,(_,c)=>Math.max(128,10*c));assert.deepEqual(plans.map(p=>p.c),[1,4,8,24]);
assert.deepEqual(A.suggestions(levels,'input',32,()=>0),[]);
for(const blank of ['未指定','未登记','unknown']){
  const pts=[point(32,1,10,{model:blank}),point(64,2,10,{model:blank})];
  assert(A.groups(pts,'c').every(g=>g.grade==='C' && g.points.length===1));
}
for(const mech of [null,'D-PD-OBS','D-REAL-KV']){
  const pts=[10,20].map(c=>point(c,1,10,{phase:'纯D',prefix:'不适用',g:'不适用',env:[1,1,1,1,1,1,1,1,mech]}));
  assert.equal(A.groups(pts,'c').length,mech==='D-REAL-KV'?1:2);
}
const pref=(ratio,valid)=>point(10,1,10,{id:'prefix-'+ratio,prefix:ratio,g:2,frozenPrefixConfig:true,dataset:valid?'prefix_cache':'normal',prefixTest:valid});
assert(A.groups([pref(.3,false),pref(.9,false)],'prefix').every(g=>g.grade==='C'));
assert.equal(A.groups([pref(.3,true),pref(.9,true)],'prefix')[0].buckets.size,2);
const mixed=calc([point(32,1,10,{approval:{max:40,expires:'2099-01-01'}}),point(96,2)]);
assert(!A.suggestions(mixed,'c',null,(_,c)=>c*10).some(plan=>plan.ref.c===32&&plan.c>40));


// NC is applied inside the original partition, including in strict mode.
const amb=[point(2,1),point(3,2,10,{weights:null,n:12}),point(4,3,10,{weights:'other',n:16})];
const partition=rows=>A.groups(rows,'c').map(g=>[g.key,g.grade,g.issues]);
assert.deepEqual(partition(amb),partition([...amb].reverse()));
assert(A.groups(amb,'c').some(g=>g.grade==='C'&&g.points[0].c===3));
const strict=c=>point(c,1,10,{warmup:1,env:Array(9).fill('verified'),suiteId:'s'});
{
// Mixed PD shares the card pool. There is no split topology even on the card axis.
const mix=(c,extra={})=>({...strict(c),deploy:'PD混部',cards:1,pi:null,di:null,pc:null,dc:null,
  topology:null,n:4*c,input:4096,output:1024,g:c,path:'ASCEND_NATIVE',...extra});
const sweep=[mix(1),mix(2,{pi:3,di:1,pc:24,dc:8}),mix(4)];
const mixed=A.groups(sweep,'c');
assert.equal(mixed.length,1);
assert.equal(mixed[0].buckets.size,3);
assert.equal(mixed[0].grade,'B');
assert(mixed[0].variedPrefix && !mixed[0].blockers.length);
assert.equal(A.groups(sweep,'c',true).length,3);
assert.equal(A.groups([mix(1),mix(2,{g:1})],'c',true)[0].grade,'A');
for(const extra of [{cards:2},{path:'MA_SERVICE'},{model:'other'},{parallel:'other'},{n:10}])
  assert.equal(A.groups([mix(1),mix(2,extra)],'c').length,2);
for(const cards of [null,0,-1,1.5]){
  for(const axis of ['c','cards']){
    const [bad]=A.groups([mix(1,{cards})],axis);
    assert.equal(bad.grade,'C');assert(bad.blockers.some(x=>x.includes('总卡数')));
  }
}
const byCard=A.groups([mix(1),mix(1,{cards:2,id:'more'})],'cards');
assert.equal(byCard.length,1);assert.equal(byCard[0].buckets.size,2);
for(const extra of [{deploy:'PD分离'},{deploy:null},{parallel:null},{ncConflict:true},{g:null},{issues:['冻结配置待核']}]){
  const [bad]=A.groups([mix(1,extra)],'c');
  assert.equal(bad.grade,'C');assert(bad.blockers.length);
}
assert(A.groups([mix(1,{deploy:'PD分离'})],'cards')[0].blockers.includes('缺少P/D 角色拓扑'));
}
const pair=[strict(12),strict(16)];
assert.equal(A.groups(pair,'c',true)[0].grade,'A');
for(const k of ['suiteId','file','seed','repeat','warmup'])assert.equal(A.groups([pair[0],{...pair[1],[k]:'other'}],'c',true).length,2);
const regroup=A.groups([pair[0],{...pair[1],n:64}],'c');
assert(regroup.every(g=>g.grade==='A'&&JSON.parse(g.key)[0]==='PA-ALG-3'));
const n=Number.MAX_SAFE_INTEGER;
const close=[point(n-1,1,10,{n}),point(n-2,1,10,{n:n-1})];
assert.equal(close[0].n/close[0].c,close[1].n/close[1].c);
assert.equal(A.groups(close,'c').length,2);
assert.equal(A.nc({n:15,c:6}),'5/2');
assert.equal(A.nc({n:25,c:10}),'5/2');
for(const v of [0,-1,1.1,n+1,Infinity,NaN,null,'',undefined]){
 for(const k of ['c','n']){
  const g=A.groups([point(2,1,10,{[k]:v})],'c')[0];
  assert.equal(g.grade,'C');assert.equal(g.buckets.size,k==='c'?0:1);
 }
}
assert.equal(A.groups([point(12,1,10,{ncConflict:true})],'c')[0].grade,'C');
const frozen=(_,c)=>Math.max(128,10*c);
assert.deepEqual(plans.filter(p=>!p.issue).map(p=>p.c),[24]);
assert(plans.filter(p=>p.issue).every(p=>p.n===null));
assert(A.suggestions(levels,'c',null,frozen).some(p=>p.c===24&&p.n===240));
for(const change of [{n:17},{n:8},{g:251},{g:null},{templateIssue:'设计不符'},{n:64},{n:null},{n:Number.MAX_SAFE_INTEGER}])
 assert(A.planIssue({...levels.levels[0].rep,...change},25,frozen));
const grant={max:48,approval:'qa',expires:'2099-01-01',suiteId:'s',caseId:'t',fingerprint:'f'};
const upper=(cap,changes={})=>{
 const src=[16,32].map(c=>point(c,c,10,{suiteId:'s',caseId:'t',fingerprint:'f',approval:{...grant,...changes}}));
 return A.suggestions(calc(src),'c',cap,frozen).filter(p=>p.c>32);
};
assert.equal(upper(48)[0].n,480);
for(const a of [upper(null),upper(40),upper(48,{expires:'2020-01-01'}),upper(48,{fingerprint:'x'}),upper(48,{max:40})])assert.equal(a.length,0);
// Eight prefix counts on one sampling ratio. Actual concurrency is independent of G.
const sweep=[16,24,32,48,64,8,80,96].map((g,i)=>({...strict((i+1)*5),
  g,prefix:.3,input:16384,output:1024,rate:0,version:'0.30.0',dataset:'prefix_cache',prefixTest:true}));
const nine=[...sweep,{...sweep[2],id:'other-nc',n:60}];
const merged=A.groups(nine,'c');
assert.equal(merged.length,2);
const trend=merged.find(g=>g.variedPrefix);
assert.equal(trend.grade,'B');
assert.equal(trend.points.length,8);
assert.deepEqual([...trend.buckets.keys()].sort((a,b)=>a-b),[5,10,15,20,25,30,35,40]);
assert.equal(A.nc(merged.find(g=>!g.variedPrefix).points[0]),'4/1');
assert.equal(A.groups(nine,'c',true).length,9);
assert(A.groups(nine,'c',true).every(g=>g.grade==='A'));
assert.deepEqual(partition(nine),partition([...nine].reverse()));
const result=A.analyze(trend,'c',new Map(),rules,slo);
assert.equal(result.intervals.length,7);
assert.equal(result.lastPass,null);
assert.match(result.boundary,/趋势/);
assert.deepEqual(A.suggestions(result,'c',null,frozen),[]);
const duplicate=calc([...sweep.slice(0,-1),{...sweep.at(-1),c:5,n:50}]);
assert.equal(duplicate.levels.length,7);
assert.equal(duplicate.levels[0].rep,undefined);
assert.equal(duplicate.levels[0].points.length,2);
for(const g of [null,-1,1.2,NaN]){
  const groups=A.groups([sweep[0],{...sweep[1],g}],'c');
  assert.equal(groups.length,2);
  assert(groups.some(x=>x.grade==='C'));
}
for(const change of [{model:'x'},{version:'v'},{path:'x'},{pi:2},{rate:1},{prefix:.6},{input:20},
                      {output:30},{env:['different']},{phase:'纯P'},{method:'slo'},{maxBudget:'x'}]){
  assert.equal(A.groups([sweep[0],{...sweep[1],...change}],'c').length,2);
}
for(const axis of ['input','output','cards','rate','prefix']){
  assert.equal(A.groups([sweep[0],{...sweep[0],id:'g2',g:3}],axis).length,2);
}
console.log('PASS PA-ALG-1/3 mixed prefix counts, thresholds, isolation, strict sampling, exact fractions, representatives, SLO and ceilings');
