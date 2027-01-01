// Deterministic tests without a browser. Release pipelines may also run the separate DOM suite.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const {rules} = require('./test_v131_scene.js');
const {rows,stats} = require('./test_v139_rules.js');
const source = fs.readFileSync(path.join(__dirname,'..','src','scene_selection.js'),'utf8');
const {access,changed,columns} = vm.runInNewContext(source +
  '\n({access:sceneBoardAccess,changed:sceneTrialChanges,columns:sceneBoardColumns})');
const publicPage = {publicEntry:true,sceneSummaryOnly:true,named:true};
const user = {member:true,id:'member:01',role:'engineer'};
const engineer = access(publicPage,user);
const analyst = access({...publicPage,guest:true},{...user,role:'analyst'});
assert(engineer.member && analyst.member);
assert.notEqual(engineer.scope,analyst.scope);
assert.notEqual(engineer.scope,access(publicPage,{...user,id:'member:02'}).scope);
for (const actor of [null,{}, {...user,role:'visitor'}, {...user,role:'admin'}, {...user,admin:true},
                     {...user,control:true}, {...user,member:false}, {...user,id:'shared:lab'}]) {
  const a = access(publicPage,actor);
  assert.equal(a.member,false);
  assert.equal(a.rememberColumns,false);
}
const list = new Set(['out','qps','total']);
const fallback = ['out','total'];
const clean = raw => JSON.parse(JSON.stringify(columns(raw,list,fallback)));
assert.deepEqual(clean(null),{ids:fallback,widths:{}});
assert.deepEqual(clean({ids:['batch','runId']}),{ids:fallback,widths:{}});
assert.deepEqual(clean({ids:['qps','out','qps','runId','batch','constructor','__proto__'],
  widths:{qps:64,total:360,out:63,runId:100}}),{ids:['qps','out'],widths:{qps:64,total:360}});
assert.deepEqual(clean({ids:['out'],widths:{out:360.5,qps:'90',total:400}}),{ids:['out'],widths:{}});
const z = rules(rows);
const initial = {fastF:5,fastP:20,bulkF:5,bulkP:50};
for (let mask=0; mask<16; ++mask) {
  const p = {...z.base('supply'), i:65536,p:.6,...Object.fromEntries(stats.map((k,i)=>[k,mask&(1<<i)?'avg':'p90']))};
  for (const goal of ['fast','bulk']) {
    const f=p[goal+'FStat']==='avg', t=p[goal+'PStat']==='avg';
    assert.equal(changed(p,initial,goal),f||t);
    assert.equal(changed(p,p,goal),false);
    assert.equal(changed({...p,estimate:true,share:30},p,goal),false);
    for(const change of [{reserve:5},{min:1},{gainOn:true},{delayOn:true},{[goal+'P']:22}])
      assert.equal(changed({...p,...change},p,goal),true);
    const c=z.calculate({...p,goal,chartGoal:goal});
    assert.equal(c.chosen.suggested.c, !f?16:!t?32:64);
    assert.equal(c.chosen.highest.c, c.chosen.suggested.c);
  }
}
console.log('PASS member and guest access, column sanitization, per-goal comparison with old and new limits');
