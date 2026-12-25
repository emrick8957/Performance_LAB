// Run from the repository root with node qa/test_v125_pd.js.
const assert=require('node:assert/strict');
const vm=require('node:vm'), fs=require('node:fs');
const source=fs.readFileSync('src/pd_topology.js','utf8');
const pd=vm.runInNewContext(source+'\nPdTopology');
const original={deploy:'PD分离',cards:32,p:3,d:1,pcards:24,dcards:8};
let valid=0,invalid=0;
for(let cards=1;cards<=128;cards++)for(let p=1;p<=8;p++)for(let d=1;d<=8;d++){
  const x={...original,p,d,pdMode:'equal'};
  pd.change(x,'cards',cards);
  if(cards%(p+d)){
    assert(pd.issue(x));
    assert.equal(x.pcards,null);assert.equal(x.dcards,null);
    invalid++;
  }else{
    assert.equal(pd.issue(x),'');
    assert.equal(x.pcards+x.dcards,cards);
    assert.equal(x.pcards*d,x.dcards*p);
    assert.equal(pd.infer(pd.freeze({...x})).pdMode,'equal');
    valid++;
  }
}
console.log('PASS equal allocation matrix',valid,'valid',invalid,'invalid');
let custom=0;
for(let p=1;p<=4;p++)for(let d=1;d<=4;d++)for(let a=1;a<=8;a++)for(let b=1;b<=8;b++){
  const x={...original,p,d,pdMode:'custom',pdPerP:a,pdPerD:b};
  pd.change(x,'cards',p*a+d*b);
  assert.equal(pd.issue(x),'');
  assert.equal(x.pcards,p*a);assert.equal(x.dcards,d*b);
  const frozen=pd.freeze({...x});
  assert.deepEqual(Object.keys(frozen).sort(),Object.keys(original).sort());
  const restored=pd.restore({...frozen},Object.freeze(frozen));
  assert.equal(restored.pdMode,a===b?'equal':'custom');
  assert.equal(pd.issue(restored),'');
  pd.change(restored,'cards',x.cards+1);
  assert(pd.issue(restored));custom++;
}
console.log('PASS custom allocation matrix, freeze and restore',custom);
for(const k of ['p','d','cards','pdPerP','pdPerD']){
  for(const value of [null,undefined,0,-1,0.5,NaN,Infinity,2**53,'2',true]){
    const x={...original,pdMode:'custom',pdPerP:8,pdPerD:8};
    pd.change(x,k,value);assert(pd.issue(x));assert.equal(x.pcards,null);assert.equal(x.dcards,null);
  }
}
const resumed={...original,p:2,pcards:16,dcards:16};
pd.change(resumed,'pdPerP',4);
assert.equal(resumed.pdPerP,4);assert(pd.issue(resumed));
pd.change(resumed,'pdPerD',24);
assert.equal(resumed.pcards,8);assert.equal(resumed.dcards,24);
const old=Object.freeze({...original,deploy:'PD混部'});
const x=pd.restore({...original},old);
assert.equal(pd.issue(x),'');
assert.equal(pd.roleValue(old,'p'),null);
assert.equal(old.p,3);
pd.change(x,'deploy','PD分离');
assert(pd.issue(x));
pd.change(x,'p',3);pd.change(x,'d',1);
assert.equal(pd.issue(x),'');assert.equal(x.pcards,24);
pd.change(x,'deploy','PD混部');
for(const k of ['p','d','pcards','dcards'])assert.equal(x[k],null);
for(const override of [{p:undefined},{p:5},{cards:33},{pcards:null},{d:0}]){
  const before=Object.freeze({...original,...override});
  const copy=pd.restore({...original},before);
  assert.equal(copy.pdMode,'review');assert(pd.issue(copy));
  assert.equal(copy.pcards,before.pcards??null);
  assert.equal(copy.p,before.p??null);
  pd.change(copy,'pdMode','equal');
  assert.deepEqual(before,{...original,...override});
}
console.log('PASS invalid inputs, mixed/split reset, preserved legacy evidence and explicit review');
