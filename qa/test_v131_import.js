// Use only the isolated C03 / C11 synthetic build. To verify the same rows
// with Python, set LAB_TEST_VECTORS before both this script and its .py peer.
const assert=require('node:assert/strict');
const {JSDOM,VirtualConsole}=require('jsdom');
const fs=require('node:fs');
const errors=[];
const html=fs.readFileSync(process.env.LAB_TEST_HTML||'dist/index.html','utf8');
assert(html.includes('SYNTH-C03')&&html.includes('SYNTH-C11'),'Use the isolated QA build');
const {window:w}=new JSDOM(html,{
  runScripts:'dangerously',pretendToBeVisual:true,url:'http://localhost/index.html?view=design',
  virtualConsole:new VirtualConsole().on('jsdomError',e=>errors.push(e.detail||e)),
  beforeParse(win){
    Object.assign(win,{matchMedia:()=>({matches:false,addEventListener(){},removeEventListener(){}}),
      TextEncoder,TextDecoder,structuredClone,scrollTo(){},confirm:()=>true,
      ResizeObserver:class{observe(){}unobserve(){}disconnect(){}},CSS:{escape:s=>s}});
    win.HTMLElement.prototype.scrollIntoView=function(){};
  }
});
const run=s=>w.eval(s);
const data=s=>JSON.parse(run('JSON.stringify('+s+')'));
const vectors=[];
function makeSuites(axis){
  w.axis=axis;
  run(`W=defaultDraft();W.selected=['C03'];W.paths=['MA_SERVICE','ASCEND_NATIVE'];
    PdTopology.change(W,'cards',32);PdTopology.change(W,'p',3);
    if(axis){W.mode='slo';W.searchAxis=axis;}
    stepMove(4);nextStep();nextStep();nextStep();createSuites()`);
  assert.equal(run('W.generated.length'),2,w.document.querySelector('#toast')?.textContent);
  return data('W.generated');
}
async function roundTrip(suiteId,axis){
  w.sid=suiteId;
  run(`window.s=suiteOf(sid);selectedSuite=s.id;window.t=templateMatrix8(s);
    t.rows.forEach((r,i)=>{
      r[t.headers.indexOf('Run ID')]='QA-'+s.id+'-'+i;
      r[t.headers.indexOf(M8.ttft_p90.header)]=4000;
      r[t.headers.indexOf(M8.tpot_p90.header)]=12;
      r[t.headers.indexOf(M8.input_tps.header)]=3200;
    });
    window.recordsQA=objectsFromMatrix([t.headers,...t.rows]);`);
  const n=axis==='concurrency'?8:axis==='request_rate'?10:1;
  assert.equal(run('t.rows.length'),n);
  w.workbook=await run("parseXLSX(xlsx8([['01_结果回填',[t.headers,t.notes,...t.rows]]]))");
  for(const type of ['csv','xlsx']){
    w.ext=type;
    run(`prepImport(s,'qa.'+ext,ext==='csv'?parseCSV(csv(recordsQA)):objectsFromMatrix(workbook[0].matrix))`);
    assert.equal(run('importStage.preview.length'),n);
    assert.deepEqual(data('importStage.preview.filter(r=>!r.valid).map(r=>r.errors)'),[]);
    vectors.push(data('({suite:s,kind:importStage.kind,file:"qa."+ext,rows:importStage.rows})'));
  }
  const check=(patch,ok,reason)=>{
    w.patch=patch;
    const p=data(`validateImport(s,[{...recordsQA[0],...patch}],'qa.csv','hash')[0]`);
    assert.equal(p.valid,ok,JSON.stringify([patch,p.errors]));
    if(reason)assert.match(p.errors.join(' '),reason);
    if(!ok&&reason===cardError)assert.equal(p.values.input_tps_per_card,null);
  };
  const cardError=/冻结.*文件 16，测试套 (32|24|8)/;
  for(const alias of ['总卡数(张)','总卡数（张）','总卡数','cards','card_count','P 卡数（张）','pcards','d_cards']){
    check({[alias]:16},false,cardError);
  }
  check({cards:32,p_cards:'24.0',d_cards:8},true);
  check({'目标输入(Token)':8192},false,/冻结/);
  check({'计划最大并发数（个）':999},false,/冻结/);
  check({'平均输入(Token)':8192},true);
  if(!axis){
    run('commitImport()');
    assert.equal(run('resultsFor(s).length'),1);
    assert.equal(run('resultsFor(s)[0].values.input_tps_per_card'),100);
    assert.equal(run("baselineOfflinePlan({operation:'publish',runIds:[resultsFor(s)[0].id]}).groups.length"),1);
    // Simulate an old mismatched run without altering the frozen case or persisted data.
    assert.throws(()=>run("baselineOfflineCandidate({...resultsFor(s)[0],raw:{cards:16}},'publish',{})"),/冻结/);
    return;
  }
  const base=run('s.rows[0].searchGroup'),full=run("recordsQA[0]['摸高组ID']");
  assert.match(full,/~[0-9a-f]{8}$/);
  check({'摸高组ID':base},true);
  check({'摸高组ID':''},true);
  check({'摸高组ID':base+'~bad'},false,/摸高组ID/);
  check({search_group_id:'other'},false,/摸高组ID/);
  check({scan_axis:'wrong'},false,/摸高变量/);
  check({scan_level:999},false,/摸高档位/);
}
async function main(){
  await new Promise(r=>w.addEventListener('load',r,{once:true}));
  for(const axis of ['concurrency','request_rate',null]){
    for(const id of makeSuites(axis))await roundTrip(id,axis);
  }
  assert.deepEqual(errors,[]);
  if(process.env.LAB_TEST_VECTORS)fs.writeFileSync(process.env.LAB_TEST_VECTORS,JSON.stringify(vectors));
  console.log('PASS fixed and both scan axes, MA/Ascend CSV+XLSX, group IDs, card aliases, publication,',
    vectors.length,'batches,',vectors.reduce((n,v)=>n+v.rows.length,0),'rows');
}
main().then(()=>w.close()).catch(e=>{console.error(e,errors.slice(0,2));w.close();process.exitCode=1;});
