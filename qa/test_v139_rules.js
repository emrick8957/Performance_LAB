// Use the same isolated DOM as the existing scene regressions. No production artifacts.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const path = require('node:path');
const {rules, row, series} = require('./test_v131_scene.js');
const stats = ['fastFStat', 'fastPStat', 'bulkFStat', 'bulkPStat'];
const rows = series.map(r => Object.freeze({...r, batchVerified:true, avgF: 800, avgP: 14, total: 32000,
  perTotal: 1000, f: r.c >= 32 ? 6200 : 1000, t: r.c === 64 ? 60 : 17}));

function decisions() {
  const lab = rules(rows);
  const input = (mode, extra) => ({...lab.base(mode), i:65536, p:.6, reserve:0, ...extra});
  for (let mask = 0; mask < 16; mask++) {
    const config = Object.fromEntries(stats.map((k, i) => [k, mask & (1<<i) ? 'avg' : 'p90']));
    const answer = lab.calculate(input('supply', config));
    for (const a of answer.pair) {
      const g = a.goal, f = config[g+'FStat'] === 'avg', p = config[g+'PStat'] === 'avg';
      const peak = !f ? 16 : !p ? 32 : 64;
      assert.equal(a.highest.c, peak);
      assert.equal(a.pick.c, peak);
      assert.equal(a.rows[3].f, f ? 800 : 6200);
      assert.equal(a.rows[3].t, p ? 14 : 60);
      assert.equal(!!lab.tailWarning(a.rows[3], a.L), f || p);
      for (const r of rows)
        assert.equal(!!lab.calculate(input('ask', {...config, goal:g, c:r.c})).pick, r.c <= peak);
    }
  }
  assert.equal(lab.calculate(input('supply')).chosen.highest.c, 16);
  assert.equal(lab.calculate(input('supply',{reserve:20,fastP:20})).pair[0].pick, null);
  assert.equal(lab.calculate(input('supply',{reserve:20,fastPStat:'avg'})).pair[0].pick.c, 16);
  assert.equal(lab.calculate(input('supply',{min:9000,fastFStat:'avg'})).pair[0].highest, null);
  assert(lab.validate(input('supply',{fastFStat:'p95'})));
  const k = rules([row(8,{batchVerified:true,avgF:900}),row(16,{batchVerified:true,row:2,f:1800,avgF:920})]);
  const knee = input('supply',{chartGoal:'fast',delayOn:true,kMode:'strict',bulkFStat:'avg'});
  assert.deepEqual(Array.from(k.calculate(knee).pair, a => a.pick?.c), [8,16]);
  for (const [extra, option, missing] of [
    [{avgF:null}, {fastFStat:'avg'}, 'TTFT 平均'],
    [{avgP:null}, {fastPStat:'avg'}, 'TPOT 平均'],
    [{f:null,avgF:500}, {}, 'TTFT P90'],
    [{t:null,avgP:15}, {}, 'TPOT P90'],
  ]) {
    const z = rules([row(32,extra)]);
    const a = z.calculate(input('supply',{chartGoal:'fast', ...option})).chosen;
    assert.equal(a.highest, null);
    assert.match(z.status(a.rows[0],a.L).reasons.join(),new RegExp(missing));
    assert(!z.calculate(input('ask',option)).pick);
  }
  const z=rules([row(32,{f:null,t:null,avgF:5000,avgP:20})]);
  assert(z.calculate(input('ask',{fastFStat:'avg',fastPStat:'avg'})).pick);
  console.log('PASS 16 policies × both goals × both paths, reserve, minimum, knee, missing, legacy, boundary');
}

function projection() {
  const source = fs.readFileSync(path.join(__dirname,'../src/scene_selection.js'),'utf8').split('// Shadow DOM')[0];
  const run = {id:'R',suiteId:'S',values:{}}, suite = {id:'S'};
  let snap = {profile:{cards:32, deploy:'PD分离', p:3, d:1, pcards:24, dcards:8}};
  const f = {r:{__result:'R'}, scene:'固定负载', dataType:'固定负载结果', baselineEvidence:'原始结果',
    phase:'完整PD', cards:32, pc:24, dc:8, pi:3, di:1, deploy:'PD分离', total:32000, ttft:1234, ttft90:1650,
    loadEvidence:{rate:{},prefixCount:{}}};
  const read=vm.runInNewContext(source+'\nsceneBaselineRows', {
    LC_ADMIN:false, DB:{suites:[suite], results:[run]}, paCapabilities:()=>({export:false}),
    METRICS8:['qps','ttft90','ttft'].map(baseKey=>({baseKey})), isBaselinePublished103:()=>true,
    v7rows:()=>[f], baselineReadConfig:()=>({snapshot:snap}), baselineEntry103:()=>null,
    LAB_SHARED:{sceneReference:()=>null}, v7route:()=>'', M8:{total_req:{},max_concurrency:{}},
    alias:{}, normHeader8:String, numericCompareText:v=>v ? Number(v) : null, paScope:()=>null,
  });
  const get=()=>read()[0];
  assert.equal(get().avgF,1234); assert.equal(get().f,1650);
  assert.equal(get().perTotal,1000); assert.match(get().cardSource,/派生计算/);
  assert.equal(run.values.e2e_tps_per_card,undefined);
  f.pertotal=987; assert.equal(get().perTotal,987); assert.match(get().cardSource,/原始单卡值/);
  f.pertotal=0; assert.equal(get().perTotal,0);
  f.pertotal=null; f.dc=16; assert.equal(get().perTotal,null);
  f.dc=8; f.cards=0; assert.equal(get().perTotal,null);
  f.cards=32; f.deploy='PD混部'; assert.equal(get().perTotal,null);
  snap.profile.deploy='PD混部'; assert.equal(get().perTotal,1000);
  run.metricProvenance={e2e_tps_per_card:{type:'派生计算',denominator:16}};
  f.pertotal=2000; assert.equal(get().perTotal,null);
  run.metricProvenance={}; f.pertotal=null;
  f.total=null; assert.equal(get().perTotal,null);
  f.total=32000; snap=null; assert.equal(get().perTotal,null);
  console.log('PASS raw precedence, legitimate zero, frozen split and mixed topology, missing and stale data');
}

module.exports = {rows, stats};
if (require.main === module) {
  decisions();
  projection();
}
