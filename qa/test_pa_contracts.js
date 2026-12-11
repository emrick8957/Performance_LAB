'use strict';
// Exercise archived reference and authorization contracts independently of the current case catalogue.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const root = path.join(__dirname, '..', 'src');
const A = require(path.join(root, 'performance_analysis_core.js'));
let localCaps = [];
const context = vm.createContext({
  PerformanceAnalysis: A, LC_ADMIN: false, LAB_SHARED: {publicEntry: false},
  document: {getElementById: () => ({textContent: JSON.stringify(localCaps)})}
});
for (const name of ['max106_helpers.js','performance_analysis_data.js']) {
  vm.runInContext(fs.readFileSync(path.join(root,name),'utf8'),context);
}
const topo=(pc,dc,pi,di)=>context.paTopology({pc,dc,pi,di,parallel:'test'});
assert.equal(topo(2,0,1,0),topo(4,0,2,0));
assert.equal(topo(0,2,0,1),topo(0,4,0,2));
assert.notEqual(topo(4,4,1,1),topo(4,4,2,2));
assert.equal(topo(0,4,null,1),null);
assert.equal(topo(4,4,0,1),null);
const snapshot={standardVersion:'archived-v1'};
const row={phase:'完整PD',input_len:2048,output_len:64,prefix_ratio:0,case_id:'case-a',source_id:'case-a',
  ref_ttft:3,ref_tpot:50,evaluationTargets:[{case_id:'case-a',ttft:3,tpot:50}]};
const check=()=>context.paFrozenTargets(snapshot,row);
assert.equal(check().length,0);
context.D={cases:[{'Case ID':'case-a','输入Token':2048,'实际输出目标':64}]};
assert.equal(check().length,0);
const load={phase:'完整PD',input:2048,output:64,prefix:0};
snapshot.referenceCatalog={version:'archived-v1',targets:[{id:'case-a',load}]};
assert.equal(check()[0].ttft,3000);
row.input_len=4096;assert.equal(check().length,0);
snapshot.referenceCatalog.version='new';row.input_len=2048;assert.equal(check().length,0);
row.workloadId='W07';
row.maxSequence={purpose:'max',effectiveContext:2176,outputBudget:64,reserve:64,targetInput:2048};
assert.equal(check()[0].source,'冻结 W07 容量及预留');
row.maxSequence.reserve=65;assert.equal(check().length,0);
row.maxSequence.reserve=64;
const evidence=row.evaluationTargets[0];
evidence.version='other';assert.equal(check().length,0);
evidence.version='archived-v1';evidence.load={...load,workloadId:'W07'};
assert.equal(check().length,1);
evidence.load.phase='纯D';assert.equal(check().length,0);
evidence.load={...load,workloadId:'W06'};assert.equal(check().length,0);
row.maxSequence=null;evidence.load={...load,scene:'another'};assert.equal(check().length,0);
delete evidence.load.scene;assert.equal(check().length,1);
const pt={suiteId:'suite',caseId:'C13',fingerprint:'frozen',versionId:'1',method:'slo',g:0,sampleProfile:{}};
assert.equal(context.paSample(pt,8),null);
pt.sampleProfile={maxSequenceMinN:8,maxSequenceFactor:3};assert.equal(context.paSample(pt,8),24);
pt.caseId='C01';pt.sampleProfile={scanMinN:500,scanFactor:10};assert.equal(context.paSample(pt,12),500);
assert.equal(context.paSample({...pt,method:'fixed'},32),320);
pt.scanPlan={max:2048};assert.equal(context.paApprovedCap(pt),null);
localCaps=[{suiteId:'suite',caseId:'C01',fingerprint:'frozen',expires:'2099-01-01',approval:'test-only',max:40}];
assert.equal(context.paApprovedCap(pt).max,40);
assert.equal(context.paApprovedCap({...pt,fingerprint:'other'}),null);
localCaps[0].expires='2001-01-01';assert.equal(context.paApprovedCap(pt),null);
context.LAB_SHARED.publicEntry=true;assert.equal(context.paApprovedCap(pt),null);
console.log('PASS frozen ordinary/W07 targets, historical drift, verified sampling and scoped ceilings');

