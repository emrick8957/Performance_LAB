// Offline scenario checks using the real rules, controls and CSV code, with synthetic evidence only.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const read = name => fs.readFileSync(path.join(__dirname, '..', 'src', name), 'utf8');
const rules = vm.runInNewContext(read('scene_rules.js') + '\ncreateSceneRules');

function row(c, extra = {}) {
  return {row: 1, active: true, runId: 'Q' + c, releaseId: 'BL' + c, adviceRef: 'A' + c,
    batchId: 'batch', file: 'QA', frozenId: 'QA', model: 'QA', dev: 'A3', ver: '1.0', path: 'MA',
    cards: 32, deploy: 'PD分离', pi: 2, di: 2, pc: 16, dc: 16, i: 65536, o: 1024, p: .6,
    n: 10 * c, c, rate: 0, g: 1, f: 1000, t: 17, qps: ({8: 1, 16: 1.7, 32: 2, 64: 2.2})[c],
    out: 100 * c, ...extra};
}
const series = [8, 16, 32, 64].map((c, i) => row(c, {row: i + 1}));

function ruleChecks() {
  for (const [extra, valid] of [
    [{}, true], [{pc: 24, dc: 8}, true], [{pc: 17, dc: 15}, false],
    [{pi: 3}, false], [{di: 3}, false], [{pi: 0}, false], [{dc: 12}, false],
    [{pc: null}, false], [{di: 1.5}, false], [{deploy: 'PD混部', pc: 17, dc: 15}, true],
  ]) {
    const r = Object.freeze(row(32, extra)), z = rules([r]);
    const calc = mode => z.calculate({...z.base(mode), i: r.i, p: r.p, c: r.c});
    assert.equal(!!calc('ask').pick, valid, JSON.stringify(extra));
    assert.equal(!!calc('supply').chosen.highest, valid);
    assert.equal(z.facts.issues.has(r), !valid);
    if (extra.pc === 17 && !valid) assert.match(z.facts.issues.get(r), /整除/);
  }
  function check(rows, expected, options = {}) {
    const z = rules(rows);
    const s = {...z.base('supply'), i: 65536, p: .6, gainOn: true, kMode: 'strict', ...options};
    const a = z.calculate(s).chosen;
    assert.deepEqual(rows.map(r => !z.strictKneeReason(a, r)), expected);
  }
  check(series, [true, true, false, false]);
  check(series, [true, true, true, true], {kGain: 0});
  check(series, [true, true, true, true], {kMode: 'prefer'});
  check(series, [true, true, true, true], {gainOn: false});
  check([row(32)], [false]);
  check([row(8, {qps: 0}), row(16)], [false, false]);
  check([row(8), row(16, {batchId: 'other'})], [false, false]);
  check([row(8, {t: 21}), row(16)], [false, false]);
  check([row(8), row(16, {f: 1600})], [true, false], {gainOn: false, delayOn: true});
  console.log('PASS split/mixed evidence and strict gain, TTFT, missing, reversal, split-batch and disabled rules');
}

async function board(rows, exercise, prepare = () => {}) {
  const {JSDOM, VirtualConsole} = require('jsdom');
  const errors = [], log = new VirtualConsole().on('jsdomError', e => errors.push(e.detail || e));
  const {window: w} = new JSDOM('<main></main><style id="lab-module-styles"></style>' +
    '<template id="scene-template">' + read('scene_selection.html') + '</template>',
    {runScripts: 'outside-only', pretendToBeVisual: true, url: 'http://localhost/', virtualConsole: log});
  const limits = {limits: {fastF: 5, fastP: 20, bulkF: 5, bulkP: 50}, versionId: 'default', revision: 0, history: []};
  const advice = {revision: 1, versionId: 'v1', history: [], entries: ['fast','bulk'].map((goal, i) => {
    const c = i ? 64 : 32;
    return {scene: 'repair', goal, context: 'auto', c, g: 1, releaseId: 'A' + c};
  })};
  const before = JSON.stringify({rows, advice});
  let download;
  Object.assign(w, {DB: {}, S: {view: 'scenarioSelection'}, Blob, getRows: () => rows, structuredClone,
    LAB_SHARED: {mode: 'local', revision: () => 1, sceneSummaryOnly: false, publicEntry: false,
      sceneLimits: () => limits, sceneAdvice: () => advice}, lcFresh: () => true,
    matchMedia: () => ({matches: false, addEventListener(){}, removeEventListener(){}}),
    ResizeObserver: class{observe(){} disconnect(){}}, CSS: {escape: String}});
  w.HTMLElement.prototype.scrollIntoView = function(){};
  w.HTMLDialogElement.prototype.showModal = function(){this.open = true;};
  w.HTMLAnchorElement.prototype.click = function(){};
  w.URL.createObjectURL = data => { download = data; return 'blob:qa'; };
  w.URL.revokeObjectURL = () => {};
  try {
    prepare(w, limits);
    w.eval(read('scene_rules.js') + '\n' + read('scene_selection.js') +
      '\nsceneBaselineRows=getRows; window.lab=scenarioSelection;');
    await w.lab.mount(w.document.querySelector('main'));
    const root = w.document.getElementById('scene-selection').shadowRoot;
    const q = selector => root.querySelector(selector);
    const click = selector => { const el = q(selector); assert(el, selector); el.click(); };
    const act = (name, id) => click('[data-act="' + name + '"]' + (id ? '[data-id="' + id + '"]' : ''));
    const line = (goal = 'fast') => q('[data-quick=context][data-row="repair/' + goal + '"]').closest('tr');
    const text = (selector, goal) => line(goal).querySelector(selector).textContent;
    const strict = () => {
      act('settings'); click('#zgainOn'); act('kChoice', 'strict'); act('applySettings');
    };
    const csv = async () => { act('exportBook'); return (await download.text()).split('\r\n')
      .filter(v => v.includes('跨文件修复')); };
    act('bookMode', 'supply');
    await exercise({q, click, act, text, strict, csv, w, root, limits, file: () => download.text()});
    assert.deepEqual(errors, []);
    assert.equal(JSON.stringify({rows, advice}), before);
  } finally { w.close(); }
}
async function main() {
  ruleChecks();
  // Original 01–06 report, case 04. Default 60% gain threshold and 20% active ratio.
  await board([row(16, {qps: 1}), row(32), row(64)], async ({click, text, strict, csv}) => {
    click('[data-quick=online]');
    assert.equal(text('.bnum', 'bulk'), '64约 320 人');
    strict();
    assert.equal(text('.bpeak', 'bulk'), '64');
    assert.equal(text('.bnum', 'bulk'), '32约 160 人');
    assert.equal(text('.bnum'), '32约 160 人');
    assert.match(text('.baction', 'bulk'), /已发布建议.*严格模式未采用/);
    assert((await csv()).every(line => line.includes('32（在线约 160 人')));
    console.log('PASS 16/32/64 at 1/2/2.2 QPS: strict 32 and 160 users, published 64 excluded');
  });
  await board(series, async ({q, act, click, text, strict, csv}) => {
    assert.equal(text('.bnum'), '32');
    assert.equal(text('.bnum', 'bulk'), '64');
    click('[data-quick=online]');
    strict();
    for (const goal of ['fast','bulk']) {
      assert.equal(text('.bpeak', goal), '64');
      assert.equal(text('.bnum', goal), '16约 80 人');
      assert.match(text('.baction', goal), /已发布建议.*严格模式未采用/);
    }
    const lines = await csv();
    assert.equal(lines.length, 2);
    for (const line of lines) {
      assert.match(line, /16（在线约 80 人/);
      assert.match(line, /"64","16"/);
      assert.match(line, /严格模式未采用/);
    }
    act('scene', 'repair');
    assert(q('#evidence [aria-label="将 16 设为建议并发"]'));
    assert(!q('#evidence [aria-label="将 32 设为建议并发"]'));
    assert(!q('#evidence [aria-label="将 64 设为建议并发"]'));
    act('deskClose');
    act('settings'); click('#zgainOn'); act('applySettings');
    assert.equal(text('.bnum'), '32约 160 人');
    console.log('PASS old 32/64 suggestions → strict 16, 80 users, peak 64, CSV, detail and toggle back');
  });
  await board(series, async ({act, click, q, strict, text}) => {
    act('scene', 'repair');
    click('#evidence [aria-label="将 64 设为建议并发"]');
    act('deskApply');
    assert.match(text('.bnum'), /64手动指定/);
    strict();
    assert.equal(text('.bnum'), '16');
    assert.match(text('.baction'), /手动指定.*严格模式未采用/);
    click('[data-quick=publish]');
    const draft = q('#quickDialog .adviceItem');
    assert.match(draft.textContent, /64 并发.*严格模式暂缓/);
    assert(draft.querySelector('input').disabled);
    console.log('PASS stale manual override cannot replace the safe level or be submitted in strict mode');
  });
  await board([row(32)], async ({strict, text}) => {
    strict();
    assert.equal(text('.bpeak'), '32');
    assert.equal(text('.bnum'), '—');
    assert.match(text('.baction'), /拐点待核/);
  });
  await board([row(32, {pc: 17, dc: 15})], async ({text, csv}) => {
    assert.equal(text('.bnum'), '—');
    assert.equal(text('.bpeak'), '—');
    assert.match((await csv())[0], /整除/);
  });
  console.log('PASS no override on pending knees or on old non-integral split allocations');
}
module.exports = {rules, row, series, board};
if (require.main === module) main().catch(e => {console.error(e); process.exitCode = 1;});
