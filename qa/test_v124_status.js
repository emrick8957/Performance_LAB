const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const path = require('node:path');
const source=fs.readFileSync(path.join(__dirname,'../src/workflow.js'),'utf8');
const extract=(a,b)=>source.slice(source.indexOf(a),source.indexOf(b,source.indexOf(a)));
const DB={results:[],imports:[],suites:[],baselineGovernance:{active:[]}};
const s={id:'TS-01',profile:{mode:'fixed'},rows:[{name:'row1'},{name:'row2'}]};
DB.suites=[s];
const ctx=vm.createContext({DB,resultsFor:s=>DB.results.filter(r=>r.suiteId===s.id),
 isBaselinePublished103:r=>DB.baselineGovernance.active.some(x=>x.runId===r.id),
 baselineEntry103:r=>DB.baselineGovernance.active.find(x=>x.runId===r.id),
 baselineBinding103:r=>r.binding,baselineType103:r=>r.kind,
 canPublishRun103:r=>r.valid&&!r.deleted&&!DB.baselineGovernance.active.some(x=>x.runId===r.id)&&['fixed','existing'].includes(r.kind),
 baselineOfflineCandidate:r=>{if(r.blocked||!r.key)throw Error('blocked');return {key:r.key};}});
vm.runInContext(extract('function suiteStatus124','function renderSuiteList'),ctx);
const run=(id,key,opts={})=>({id,key,suiteId:s.id,name:'row1',valid:true,kind:'fixed',...opts});
let n=0;
function check(expected,rs=[],active=[],opts={}){
 DB.results=rs;DB.imports=opts.imports||[];DB.baselineGovernance.active=active;
 s.exported=!!opts.exported;s.profile.mode=opts.mode||'fixed';
 const result=ctx.suiteState(s);assert.equal(result.status,expected);
 if(opts.pending!==undefined)assert.equal(result.pending,opts.pending);
 n++;
}
check('待导入');check('已导出 · 待导入',[],[],{exported:true});
check('结果待处理',[run('x','A',{valid:false})]);
check('结果待处理',[],[],{imports:[{suiteId:s.id,rejected:2}]});
check('结果待处理',[run('x','A',{blocked:true})]);
check('结果待处理',[run('x','A',{deleted:true,publicationDeleted:true})]);
check('摸高过程已保存',[run('x',null,{kind:null,processSavedAt:'now'})],[],{mode:'slo'});
check('结果待处理',[run('x',null,{valid:false,kind:null,processSavedAt:'now'})],[],{mode:'slo'});
check('待发布',[run('x','A'),run('y','A')],[],{pending:1});
check('部分发布',[run('x','A'),run('y','B')],[{runId:'x',key:'A'}],{pending:1});
check('已有发布结果',[run('x','A'),run('y','A')],[{runId:'x',key:'A'}],{pending:0});
check('已有发布结果',[run('x','A')],[{runId:'x',key:'A'}],{pending:0});
check('已有发布结果',[run('x','A',{kind:'existing',binding:{}})],[{runId:'x',key:'A'}],{mode:'slo'});
check('已有发布结果',[run('x','A',{kind:'final'}),run('p',null,{kind:null,processSavedAt:'now'})],[{runId:'x',key:'A'}],{mode:'slo'});
check('部分发布',[run('x','A',{kind:'final'}),run('p','B',{kind:'existing',binding:{}})],[{runId:'x',key:'A'}],{mode:'slo'});
check('待发布',[run('x','A'),run('other','Z',{suiteId:'TS-99'})],[],{pending:1});
console.log('PASS '+n+' V1.2.4 suite state cases (production aggregation + explicit predicate fixtures)');
