// Public member controls use only the summary projection. All evidence is synthetic.
const assert = require('node:assert/strict');
const {board} = require('./test_v131_scene.js');
const {rows} = require('./test_v139_rules.js');

function fixture(role, allow, stats = {}) {
  const reads = [], writes = [], downloads = [];
  const advice = {revision:1, versionId:'V1', history:[], entries:['fast','bulk'].map(goal =>
    ({scene:'repair', goal, context:'auto', c:8, g:1, releaseId:'A8'}))};
  function prepare(w, limits) {
    Object.assign(limits.limits, stats);
    function read(kind, value) {
      return (...args) => {
        if (args.length) writes.push(kind);
        reads.push(kind);
        return structuredClone(value);
      };
    }
    w.LAB_TEAM = {id:'member:qa', role, member:true, epoch:7};
    Object.assign(w.LAB_SHARED, {
      publicEntry:true, guest:role!=='engineer', mode:'public', sceneSummaryOnly:true, named:true,
      sceneLimitsAsync:async()=>structuredClone(limits), sceneAdviceAsync:async()=>structuredClone(advice),
      sceneLimits:read('limits',limits), sceneAdvice:read('advice',advice)
    });
    w.labTeamWork = {allowFile:k=>{downloads.push(k);return allow && k==='scene.summary';}};
    w.render = () => { throw Error('unexpected version refresh'); };
  }
  return {prepare, reads, writes, downloads};
}

async function member(role) {
  const publicSite = fixture(role, true);
  await board(rows, async ({q,w,act,click,text,file,root}) => {
    const visible = () => Array.from(root.querySelectorAll('#matrix th[data-col]'), th=>th.dataset.col);
    const ask = () => click('#bFilter [data-act="settings"]');
    assert.equal(text('.bnum'), '8');
    assert.equal(text('.bpeak'), '16');
    assert(!q('#work,#modal,[data-quick=publish],[data-act=reviewLimits]'));
    assert.deepEqual(visible(),['out','f','t','qps','total','perTotal']);
    ask();
    assert.deepEqual(Array.from(q('#drawerfoot').children,b=>b.textContent),['恢复默认','取消','应用到全表']);
    assert(!q('[data-act=reviewLimits],[data-act=reviewRollback],[data-act=commitLimits]'));
    q('#zfastFStat').value = 'avg';
    act('applySettings');
    assert.equal(text('.bnum'), '32');
    assert.equal(text('.bnum','bulk'), '8');
    assert.match(text('.baction'), /已发布 8 并发.*符合本次门限/);
    assert.match(q('#matrix th[data-col="f"]').textContent,/按行口径/);
    assert.match(q('#limitStamp').textContent,/个人试算/);
    ask(); act('allStats','avg'); act('applySettings');
    assert.equal(text('.bnum'), '64');
    assert.match(text('.baction'), /P90 超限/);
    ask(); act('trialReset'); click('#drawerfoot [data-act="close"]');
    assert.equal(text('.bnum'), '64');
    act('exportBook');
    const original = await file();
    click('#matrix .testGroup [data-act="boardColumns"]');
    assert.equal(root.querySelectorAll('#columnChoices input').length, 30);
    assert(!q('[data-column-toggle=runId],[data-column-toggle=batch]'));
    const search = q('#findMetric');
    search.value = 'TTFT'; search.dispatchEvent(new w.Event('input',{bubbles:true}));
    assert(q('[data-column-toggle=f]') && q('[data-column-toggle=p90F]'));
    act('columnPreset','efficiency'); act('columnUp','perTotal'); act('saveCols');
    assert.deepEqual(visible(), ['cards','perIn','perTotal','per']);
    const width = () => parseInt(q('#matrix col[data-width-id="perTotal"]').style.width);
    const before = width();
    q('#matrix th[data-col="perTotal"] .columnGrip').dispatchEvent(
      new w.KeyboardEvent('keydown',{key:'ArrowRight',bubbles:true}));
    assert.equal(width(), before+8);
    assert.equal(text('.bnum'), '64');
    act('exportBook'); assert.equal(await file(), original);
    act('exportBoardCols');
    const current = await file();
    assert.match(current.split('\r\n')[0],/总卡数.*单卡输入.*单卡 E2E.*单卡输出/);
    assert.doesNotMatch(current,/Run ID|测试批次|QA-private|RUN-/);
    assert.deepEqual(publicSite.downloads,Array(3).fill('scene.summary'));
    ask(); act('trialReset'); act('applySettings');
    assert.equal(text('.bnum'),'8');
    assert.equal(width(), before+8);
    assert.match(q('#limitStamp').textContent,/公网默认/);
    assert(!q('#modal,#work'));
    act('boardColumns'); act('resetCols'); act('saveCols');
    assert.equal(visible().length,6);
    act('bookMode','ask');
    ask(); act('allStats','avg'); act('applySettings');
    assert.match(q('#matrix th[data-col="t"]').textContent,/平均/);
    act('bookMode','supply');
    assert.equal(text('.bnum'),'64');
    assert.deepEqual(publicSite.writes,[]);
    assert(publicSite.reads.includes('limits') && publicSite.reads.includes('advice'));
  }, publicSite.prepare);
}

// Switching between rules can temporarily leave both off. A strict choice
// must still block recommendations when a single measurement cannot show a knee.
async function switchRule(role) {
  const site = fixture(role, true, {
    fastFStat:'avg', fastPStat:'avg', bulkFStat:'avg', bulkPStat:'avg'
  });
  await board(rows.slice(0,1), async ({q,act,click,text,file}) => {
    act('settings');
    click('#zgainOn');
    act('kChoice','strict');
    act('applySettings');
    assert.equal(text('.bnum'), '—');
    act('settings');
    click('#zgainOn');
    assert(q('#kPolicy').hidden);
    click('#zdelayOn');
    assert.equal(q('#kSelector [aria-pressed=true]').dataset.id, 'strict');
    assert.match(q('#kExplain').textContent, /暂缓推荐/);
    act('applySettings');
    for (const goal of ['fast','bulk']) assert.equal(text('.bnum',goal), '—');
    act('exportBoardCols');
    const line = (await file()).split('\r\n').find(row => row.includes('跨文件修复'));
    assert.match(line, /严格限制在拐点前 · TTFT 增幅/);
    act('settings');
    click('#zdelayOn');
    act('applySettings');
    assert.equal(text('.bnum'), '8');
    act('settings');
    click('#zgainOn');
    assert.equal(q('#kSelector [aria-pressed=true]').dataset.id, 'prefer');
  }, role ? site.prepare : undefined);
  assert.deepEqual(site.writes, []);
}

async function main() {
  for (const role of ['engineer','analyst',null]) await switchRule(role);
  for (const role of ['engineer','analyst']) await member(role);
  const restricted = fixture('visitor',false);
  await board(rows, async ({w,q,act}) => {
    assert(!q('#bFilter [data-act=settings]'));
    act('boardColumns'); act('columnPreset','latency'); act('saveCols');
    assert.equal(q('#matrix .testGroup').colSpan,5);
    assert.equal(w.localStorage.length+w.sessionStorage.length,0);
    act('exportBoardCols');
    assert.deepEqual(restricted.downloads,['scene.summary']);
    assert.deepEqual(restricted.writes,[]);
    assert(!q('#work,#modal'));
  },restricted.prepare);
  const mixed = fixture('analyst',true,{fastFStat:'avg',bulkPStat:'avg'});
  await board(rows,async ({q,act,text}) => {
    act('settings'); act('allStats','avg'); act('applySettings');
    assert.equal(text('.bnum'),'64');
    act('settings'); act('trialReset');
    assert.equal(q('#zfastFStat').value,'avg');
    assert.equal(q('#zfastPStat').value,'p90');
    assert.equal(q('#zbulkPStat').value,'avg');
    act('applySettings'); assert.equal(text('.bnum'),'8');
  },mixed.prepare);
  console.log('PASS member trials, publication comparison, role restrictions, board metrics and export');
}
main().catch(err=>{ console.error(err);process.exitCode=1; });
