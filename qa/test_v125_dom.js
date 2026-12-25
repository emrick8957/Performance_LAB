// Integration checks for a build containing only the C03/C11 QA fixture.
// Use jsdom 26.1.0 from a QA environment. No network or live data.
const assert=require('node:assert/strict');
const {JSDOM,VirtualConsole}=require('jsdom');
const fs=require('node:fs');
const errors=[];
const log=new VirtualConsole().on('jsdomError',e=>errors.push(e.detail||e));
const html=fs.readFileSync('dist/index.html','utf8');
assert(html.includes('SYNTH-C03')&&html.includes('SYNTH-C11'),'Use the isolated QA build');
const {window:w}=new JSDOM(html,{runScripts:'dangerously',pretendToBeVisual:true,
  url:'http://localhost/index.html?view=design',virtualConsole:log,
  beforeParse(win){
    Object.assign(win,{matchMedia:()=>({matches:false,addEventListener(){},removeEventListener(){}}),
      TextEncoder,TextDecoder,structuredClone,scrollTo(){},confirm:()=>true,
      ResizeObserver:class{observe(){}unobserve(){}disconnect(){}},CSS:{escape:s=>s}});
    win.HTMLElement.prototype.scrollIntoView=function(){};
  }
});
const run=s=>w.eval(s);
const val=s=>JSON.parse(run('JSON.stringify('+s+')'));
const q=sel=>w.document.querySelector(sel);
function fill(k,v){
  const el=q('#w-'+k);
  assert(el,k);
  el.value=String(v);
  for(const name of ['input','change'])el.dispatchEvent(new w.Event(name,{bubbles:true}));
}
function checkRoles(roles){assert.deepEqual(val('[W.p,W.d,W.pcards,W.dcards]'),roles);}
async function main(){
  await new Promise(r=>w.addEventListener('load',r,{once:true}));
  assert.equal(errors.length,0,String(errors));
  run("W.selected=['C03']; W.paths=['MA_SERVICE'];stepMove(2)");
  assert(!q('#w-pcards,#w-dcards'));fill('cards',32);
  run('nextStep()');
  assert.deepEqual([...w.document.querySelectorAll('.wizardbody [data-w]')].slice(0,8).map(e=>e.dataset.w),
    ['version','product_combination','deploy','p','d','pdMode','parallel','context']);
  fill('p',3);checkRoles([3,1,24,8]);
  run('W.confirmed=true; W.maxStep=7');
  fill('p',2);checkRoles([2,1,null,null]);
  run('stepMove(6);nextStep()');
  assert.equal(run('W.step'),3);assert(!run('W.confirmed'));
  fill('pdMode','custom');fill('pdPerP',8);fill('pdPerD',12);
  assert.match(q('[data-pd-result]').textContent,/28 张/);
  fill('pdPerD',16);checkRoles([2,1,16,16]);
  run('saveDraft(); W=clone(DB.draft);render()');
  assert.equal(q('#w-pdPerD').value,'16');
  run('stepMove(2)');fill('cards',33);checkRoles([2,1,null,null]);
  fill('cards',32);run('nextStep()');checkRoles([2,1,16,16]);
  console.log('PASS Step 02/03 order, reactive totals, invalid forward jump, custom quotas, draft restore');
  fill('deploy','PD混部');checkRoles([null,null,null,null]);
  assert(!q('#w-p,#w-d,#w-pdMode,#w-pdPerP,#w-pdPerD'));
  assert.equal(q('#w-parallel').value,'');
  fill('deploy','PD分离');checkRoles([null,null,null,null]);
  fill('p',3);fill('d',1);checkRoles([3,1,24,8]);
  run('nextStep();nextStep();nextStep();nextStep();createSuites()');
  assert.equal(run('DB.suites.length'),1,q('#toast')?.textContent);
  const profile=val('DB.suites[0].profile');
  assert(!Object.keys(profile).some(k=>k.startsWith('pd')));
  assert.equal(profile.pcards,24);assert.equal(profile.dcards,8);
  for(const view of ['suites','results']){
    run("go('"+view+"')");
    assert(q('.suite-title'));assert(!q('.suite-title').parentElement.textContent.includes('V1.0'));
  }
  console.log('PASS mixed reset and switch back; suite generation; both list titles');
  run("window.legacy=clone(DB.suites[0]);Object.assign(legacy.profile,{deploy:'PD混部',p:1,d:1,pcards:8,dcards:8})");
  const before=run('JSON.stringify(legacy)'), hash=run('configFingerprint105(legacy)');
  assert.deepEqual(val('profileExport(legacy)').p_cards,null);
  const template=val('templateMatrix8(legacy)');
  assert.equal(template.headers.length,template.rows[0].length);
  for(const key of ['P卡数(张)','D卡数(张)']){
    assert.equal(template.rows[0][template.headers.indexOf(key)],null);
  }
  run('Object.assign(W,legacy.profile);saveDraft()');
  assert.deepEqual(val('[DB.draft.p,DB.draft.d,DB.draft.pcards,DB.draft.dcards]'),[null,null,null,null]);
  run('W=loadEditDraft105(legacy)');checkRoles([null,null,null,null]);
  assert.equal(run('profileFromDraft().pcards'),null);
  for(const phase of ['纯P','纯D','完整PD']){
    const input=val("(()=>{const values={input_tps:320,output_tps:64};enrich8(legacy,{phase:'"+phase+"'},values,{});return values})()");
    if(phase==='完整PD')assert.equal(input.input_tps_per_card,10);
    else assert.equal(phase==='纯P'?input.input_tps_per_card:input.output_tps_per_card,undefined);
  }
  assert.equal(run('JSON.stringify(legacy)'),before);
  assert.equal(run('configFingerprint105(legacy)'),hash);
  run("Object.assign(legacy.profile,{deploy:'PD分离',p:2,d:1,pcards:16,dcards:16});W=loadEditDraft105(legacy)");
  assert.deepEqual(val('[W.pdMode,W.pdPerP,W.pdPerD]'),['custom',8,16]);
  run('delete legacy.profile.p;W=loadEditDraft105(legacy)');
  assert.equal(run('W.pdMode'),'review');assert.equal(run('W.p'),null);
  assert(run('formalValidation(W.rows,{...W}).errors.length')>0);
  console.log('PASS legacy mixed profile/template, pure and full PD denominators, snapshot, fingerprint, asymmetric and incomplete revisions');
  assert.equal(errors.length,0,String(errors));
}
main().then(()=>process.exit(0)).catch(e=>{console.error(e,errors.slice(0,2));process.exit(1);});
