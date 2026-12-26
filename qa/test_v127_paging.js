// Offline integration test. Build with the synthetic C03/C11 fixture and use jsdom 26.1.0.
'use strict';
const assert = require('node:assert/strict');
const fs = require('node:fs');
const {JSDOM, VirtualConsole} = require('jsdom');
const html = fs.readFileSync('dist/index.html', 'utf8');
assert(html.includes('SYNTH-C03') && html.includes('SYNTH-C11'), 'Use the isolated QA build');
const errors = [];
const {window: w} = new JSDOM(html, {
  runScripts: 'dangerously', pretendToBeVisual: true, url: 'http://localhost/index.html?view=history',
  virtualConsole: new VirtualConsole().on('jsdomError', e => errors.push(e.detail || e)),
  beforeParse(win) {
    Object.assign(win, {
      matchMedia: () => ({matches: false, addEventListener() {}, removeEventListener() {}}),
      TextEncoder, TextDecoder, structuredClone, scrollTo() {}, confirm: () => true,
      ResizeObserver: class {observe() {} unobserve() {} disconnect() {}}, CSS: {escape: s => s}
    });
    // jsdom has no layout. Exercise the saved-width path for a visible table.
    win.HTMLTableElement.prototype.getBoundingClientRect = () => new win.DOMRect(0, 0, 960, 600);
    // SVG labels need a text measurement, not a graphics backend.
    win.HTMLCanvasElement.prototype.getContext = () => ({measureText: s => ({width: String(s).length * 8})});
    win.HTMLElement.prototype.scrollIntoView = () => {};
  }
});
const q = sel => w.document.querySelector(sel);
const all = sel => [...w.document.querySelectorAll(sel)];
const run = src => w.eval(src);
const settle = () => new Promise(resolve => w.requestAnimationFrame(resolve));
const table = () => q('table[data-t108-id="baseline-query"], table[data-t108-id="baseline-compare"]');
const keys = () => [...table().tBodies[0].rows].map(row => row.dataset.t108Row);
async function click(sel) {
  const el = q(sel);
  assert(el && !el.disabled, sel);
  el.click();
  await settle();
}
function seed() {
  const suite = {id: 'TS-QA', name: 'QA', version: 'v1', route: 'MA_SERVICE', rows: [],
    profile: {mode: 'fixed', model: 'QA', device: 'A3', version: 'v1', quant: 'W8A8', context: 1048576,
      cards: 32, p: 3, d: 1, pcards: 24, dcards: 8, deploy: 'PD分离', prefixContract: 'prefix_ratio_v1'}};
  const db = {version: 6, suites: [suite], results: [], imports: [], baselineGovernance: {active: [], bindings: {}}};
  for (let n = 1; n <= 53; n++) {
    const name = 'QA-' + n, id = 'R-' + n;
    suite.rows.push({name, case_id: 'C03', phase: '完整PD', input_len: 16384, output_len: 1024,
      prefix_ratio: 0.3, prefix_num: 2, data_num: 80, concurrency: 8, request_rate: 0, ttft: 5, tpot: 20});
    db.results.push({id, name, suiteId: suite.id, valid: true, caseId: 'C03', configVersion: 'v1',
      file: 'QA.csv', raw: {}, note: n <= 48 ? 'keep' : 'other',
      values: {qps: n, total_req: 80, max_concurrency: 8, actual_input: 16384, actual_output: 1024}});
    db.baselineGovernance.active.push({runId: id, kind: 'fixed', releaseId: 'BL-' + n});
  }
  run('DB=' + JSON.stringify(db) + '; updateHistory(); B7.size=20; S.view="history"; render()');
}
function snapshot() {
  const t = table();
  return {
    rows: [...t.tBodies[0].rows].map(row => row.outerHTML),
    fields: [...t.tHead.rows[0].cells].map(th => [th.dataset.t108Field, th.textContent, th.style.width]),
    summary: q('.b7tablehead').textContent.trim(),
    controls: all('.b7pager button, [data-ai-page], [data-ai-id], [data-b7check="pick"]')
      .map(el => [el.disabled, el.checked, el.indeterminate]),
    visible: w.PL108.tables.find(x => x.id === t.dataset.t108Id)?.visible
  };
}
async function checkPage(first, count, step = 1) {
  assert.deepEqual(keys(), Array.from({length: count}, (_, n) => 'R-' + (first + step * n)));
  const actual = snapshot();
  assert.equal(actual.visible, count);
  run('render()');
  await settle();
  assert.deepEqual(actual, snapshot(), 'Page update differs from a fresh full render');
}
// Deferred responses let us test races deterministically without a server.
async function memberChecks() {
  const pending = [];
  const session = {id: 'member:test', role: 'engineer', epoch: 4, revision: 5, restoreEpoch: 1};
  const post = path => new Promise((resolve, reject) => pending.push({path, resolve, reject}));
  w.LAB_TEAM = {...session, member: true, post};
  run(`LAB_SHARED.revision=()=>5; LAB_SHARED.restoreEpoch=()=>1;
       B7.page=1; B7.size=20; S.view='history'; render()`);
  await settle();
  for (const field of ['id', 'role', 'epoch', 'restoreEpoch', 'revision']) {
    assert.equal(w.memberContext107({...session, [field]: null}), false, field);
  }
  let fullChecks = 0;
  w.lcFresh = () => { fullChecks++; return false; };
  const next = () => q('[data-b7="next"]').click();
  const answer = async (value = session) => {
    const req = pending.shift();
    assert.equal(req.path, '/api/account/view');
    req.resolve(value);
    await settle();
  };
  const current = table();
  next(); next();
  assert.equal(pending.length, 1);
  assert.equal(keys()[0], 'R-48');
  await answer();
  assert.equal(keys()[0], 'R-48');
  await answer();
  assert.equal(keys()[0], 'R-8');
  assert(table() === current);
  assert.equal(fullChecks, 0);
  const prev = () => q('[data-b7="prev"]').click();
  prev();
  pending.shift().reject(new Error('offline'));
  await settle();
  assert.equal(keys()[0], 'R-8');
  prev();
  await answer({...session, revision: 6});
  assert.equal(fullChecks, 1);
  assert.equal(keys()[0], 'R-8');
  prev();
  run('render()'); // A replaced pager must not commit an obsolete response.
  await answer();
  assert.equal(keys()[0], 'R-8');
  prev();
  await answer();
  assert.equal(keys()[0], 'R-28');
  assert.equal(pending.length, 0);
  q('[data-b7="reset"]').click();
  assert.equal(fullChecks, 2, 'Other actions must still call lcFresh');
  console.log('PASS member revision checks, identity guards, rapid paging, failed read, stale revision and superseded response');
}
async function main() {
  await new Promise(resolve => w.addEventListener('load', resolve, {once: true}));
  seed();
  await settle();
  assert(q('[data-b7="prev"]').disabled);
  q('[data-t108-resize="qps"]').dispatchEvent(new w.KeyboardEvent('keydown', {key: 'ArrowRight', bubbles: true}));
  assert(q('[data-t108-field="qps"]').style.width);
  await click('[data-ai-id="R-1"]');
  const sized = table();
  await click('[data-b7="next"]');
  assert(table() !== sized, 'Saved widths require a fresh table layout');
  assert.match(q('.b7tablehead').textContent, /第 2 \/ 3 页[\s\S]*非当前页 1 条/);
  assert(q('[data-t108-field="qps"]').style.width);
  await checkPage(21, 20);
  await click('[data-t108-widthreset]');
  assert(!q('[data-t108-field="qps"]').style.width);
  await click('[data-ai-page]');
  assert(q('[data-ai-page]').checked);
  const query = table(), header = query.tHead;
  const firstQps = () => query.tBodies[0].rows[0].cells[q('[data-t108-field="qps"]').cellIndex].textContent;
  assert.equal(firstQps(), '21');
  await click('[data-b7="prev"]');
  assert(table() === query && query.tHead === header);
  assert.equal(firstQps(), '1');
  assert(q('[data-ai-page]').indeterminate && q('[data-ai-id="R-1"]').checked);
  assert.match(q('.b7tablehead').textContent, /已选 21 条 · 非当前页 20 条/);
  await click('[data-b7="next"]');
  assert(table() === query && query.tHead === header);
  assert.equal(firstQps(), '21');
  assert(q('[data-ai-page]').checked);
  await click('[data-b7="next"]');
  assert(q('[data-b7="next"]').disabled && !q('[data-ai-page]').checked);
  await checkPage(41, 13);
  await click('[data-ai="clear"]');

  const input = q('[data-b7input="q"]');
  input.value = 'keep';
  input.dispatchEvent(new w.Event('input', {bubbles: true}));
  await click('[data-b7="query"]');
  await click('[data-b7="sort"][data-k="qps"]');
  await click('[data-b7="sort"][data-k="qps"]');
  await click('[data-t108-filter="qps"]');
  q('[aria-label="下界"]').value = '8';
  await click('.t108-pop-foot .primary');
  assert.match(q('.b7tablehead').textContent, /共 41 条/);
  await click('[data-b7="next"]');
  await checkPage(28, 20, -1);
  await click('[data-b7="next"]');
  await checkPage(8, 1);
  assert.equal(q('[data-b7input="q"]').value, 'keep');
  assert.equal(q('[data-t108-filter="qps"]').getAttribute('aria-pressed'), 'true');

  const size = q('[data-b7sel="pagesize"]');
  size.value = '50';
  size.dispatchEvent(new w.Event('change', {bubbles: true}));
  await settle();
  assert(q('[data-b7="next"]').disabled && q('[data-b7="prev"]').disabled);
  await checkPage(48, 41, -1);

  run("B7.metrics=['qps']; go('compare')");
  await settle();
  await click('[data-b7check="pick"][data-key="R-1"]');
  const unpaired = table();
  await click('[data-b7="cmp-next"]');
  assert(table() === unpaired);
  await checkPage(51, 3);
  await click('[data-b7check="pick"][data-key="R-53"]');
  const paired = table(), chart = q('#chart-cmp-qps svg'), drawing = chart.outerHTML;
  await click('[data-b7="cmp-prev"]');
  assert(table() === paired && q('#chart-cmp-qps svg') === chart);
  assert.equal(chart.outerHTML, drawing);
  assert(q('[data-b7check="pick"][data-key="R-1"]').checked);
  assert.match(q('.b7tablehead').textContent, /已选 2 条/);
  await checkPage(1, 50);
  // Withdraw the old last row between renders. A retained page must re-check its snapshot.
  run('DB.baselineGovernance.active.pop(); updateHistory()');
  await click('[data-b7="cmp-next"]');
  await checkPage(51, 2);
  await memberChecks();
  assert.equal(errors.length, 0, String(errors));
  console.log('PASS query paging, partial and full page selection, width fallback, retained headers and charts, sort, keyword and header filters, page size, comparison, withdrawal, full-render parity');
}
main().catch(e => { console.error(e); process.exitCode = 1; }).finally(() => w.close());
