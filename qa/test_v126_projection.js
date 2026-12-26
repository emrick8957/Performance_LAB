// Synthetic, in-memory tests. Run with node qa/test_v126_projection.js [reference-repo] [--bench].
// Both repos must be trusted. No build, dashboard, workspace, provider or network is required.
'use strict';
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const {performance} = require('node:perf_hooks');

function load(repo) {
  const read = name => fs.readFileSync(path.join(repo, 'src', name), 'utf8');
  const elements = {
    dataset: {textContent: JSON.stringify({history: [], facts: [], cases: [], raw: {}})},
    'legacy-data': {textContent: '[]'},
    'config-catalog-seed': {textContent: read('config_catalog_seed.json')}
  };
  const noop = () => {};
  const storage = {getItem: () => null, setItem: noop, removeItem: noop};
  const context = vm.createContext({
    TextEncoder, TextDecoder, URL, URLSearchParams, structuredClone, console,
    localStorage: storage, sessionStorage: storage,
    location: new URL('http://localhost/index.html?view=history'),
    document: {body: {dataset: {}}, getElementById: id => elements[id] || null,
      querySelector: () => null, querySelectorAll: () => [], addEventListener: noop},
    addEventListener: noop, matchMedia: () => ({matches: false, addEventListener: noop}),
    ResizeObserver: class {observe() {} disconnect() {}},
  });
  context.window = context;
  const run = (src, filename = 'qa') => vm.runInContext(src, context, {filename});
  // Load the unedited projections and all of their version wrappers in product order.
  for (const [, name] of read('index.template.html').matchAll(/@@INCLUDE:src\/([\w_]+\.js)@@/g)) {
    if (name === 'bootstrap.js' || name === 'ai_analysis.js' || name === 'scene_ai.js') continue;
    run(read(name), name);
  }
  return run(`({
    seed(db, historical = []) {
      DB = JSON.parse(JSON.stringify(db));
      BASE_HISTORY.splice(0, BASE_HISTORY.length, ...historical);
      S.view = 'history'; B7.page = 1; B7.sort = ''; B7.dir = 1;
      B7.applied = {...B7.h}; V7_CACHE = null; V7_DEVICES = null;
      updateHistory();
    },
    data: () => JSON.stringify(DB),
    callbacks() {
      const h = visibleHistory9().slice(0, 3);
      const runs = h.map(lcSourceRun);
      return [h.map(v7fact), h.map(PL07.v7fact), h.map(overviewRun107),
        runs.map(lcKind), runs.map(PL102.kind), runs.map(goodput10)];
    },
    cold() { V7_CACHE = null; V7_DEVICES = null; },
    rows: v7rows, history: v7history, overview: v7overview,
    query() {
      const page = v7history(), overview = v7overview();
      B7.sort = 'qps'; B7.dir = -1; B7.applied.path = 'MA_SERVICE';
      const csv = v7queryRows().map(row => V7FIELDS.map(([key]) => baselineCsvValue(row, key)));
      B7.sort = ''; B7.dir = 1; B7.applied = {...B7.h};
      return {page, overview, csv, compare: v7cmpRows()};
    },
    refreshChecks() {
      // Exercise the real refresh entry without mounting a DOM or rendering the chart widgets.
      const previous = render, original = v7rows();
      let current;
      render = () => { v7RenderStart(); current = v7rows(); };
      try {
        B7.page = 2; v7refresh();
        const reused = current === original;
        DB.results[0].values.qps = 101;
        updateHistory(); v7refresh();
        const fresh = current !== original && current[0].qps === 101;
        DB.baselineGovernance.active = DB.baselineGovernance.active.slice(1);
        v7refresh();
        const withdrawn = !current.some(row => row.key === 'R-0');
        const before = current;
        render();
        const reset = current !== before, changed = [];
        for (const action of [
          () => {S.view = 'compare';},
          () => {DB = {...DB};},
          () => {DB.baselineGovernance.revision = 2;},
          () => {window.LAB_TEAM = {role: 'analyst'};},
          () => {LAB_SHARED.snapshotToken = () => 'new-snapshot';},
          () => {LAB_SHARED.restoreEpoch = () => 2;},
          () => {LAB_SHARED.revision = () => 3;},
          () => {S.view = 'overview';},
          () => {}
        ]) {
          const prior = current;
          action(); v7refresh(); changed.push(current !== prior);
        }
        return {reused, fresh, withdrawn, reset, changed};
      } finally { render = previous; }
    },
  })`);
}
// The count-matched case uses 380 MA and 78 Ascend Runs, with 312 and 58 active.
// The stress case varies size with 20 rows per suite. These are not customer measurements.
function fixture(n = 458) {
  const db = {version: 6, suites: [], results: [], imports: [], baselineGovernance: {active: [], bindings: {}}};
  const suites = n === 458 ? 35 : Math.ceil(n / 20);
  for (let i = 0; i < suites; i++) {
    const route = n === 458 && i >= 29 ? 'ASCEND_NATIVE' : 'MA_SERVICE';
    const suite = {
      id: 'TS-' + i, name: 'QA ' + i, version: '1.0', route, rows: [],
      profile: {mode: 'fixed', model: 'QA', device: 'A3', version: 'v1', quant: 'W8A8', context: 1048576,
        cards: 32, p: 3, d: 1, pcards: 24, dcards: 8, deploy: 'PD分离', prefixContract: 'prefix_ratio_v1'}
    };
    db.suites.push(suite);
    const size = n === 458 ? (i < 3 ? 14 : 13) : Math.min(n - i * 20, 20);
    for (let j = 0; j < size; j++) {
      const k = db.results.length, c = (k % 12 + 1) * 8;
      const row = {name: 'QA-' + j, case_id: 'C03', phase: '完整PD', input_len: 16384, output_len: 1024,
        prefix_ratio: 0.3, prefix_num: 2, data_num: 10*c, concurrency: c, request_rate: 0, ttft: 5, tpot: 20};
      suite.rows.push(row);
      const run = {id: 'R-' + k, suiteId: suite.id, name: row.name, caseId: row.case_id, configVersion: suite.version,
        valid: true, file: 'QA.csv', raw: {}, slo: 'QA', publishedAt: new Date(1700000000000 + (k*137 % n)*1000).toISOString(),
        values: {qps: k / 100, total_req: c*10, max_concurrency: c, actual_input: 16384, actual_output: 1024,
          request_rate: 0, ttft_p90: 3000, tpot_p90: 18, success_rate: 0.995, joint_slo_rate: 0, actual_cache_rate: 0.3}};
      db.results.push(run);
      if (n !== 458 || k < 312 || (k >= 380 && k < 438))
        db.baselineGovernance.active.push({runId: run.id, kind: 'fixed', releaseId: 'BL-' + k, at: run.publishedAt});
    }
  }
  return db;
}

const args = process.argv.slice(2);
const candidate = load(path.resolve(__dirname, '..'));
const roots = args.filter(a => a !== '--bench');
assert(roots.length <= 1 && !roots[0]?.startsWith('--'), 'Usage: node qa/test_v126_projection.js [reference-repo] [--bench]');
const root = roots[0];
const reference = root ? load(root) : null;
const versions = reference ? [reference, candidate] : [candidate];

// structuredClone preserves undefined and non-finite values but removes cross-realm prototype differences.
function check(db, historical) {
  const outputs = versions.map(app => {
    app.seed(db, historical);
    const before = app.data();
    const rows = app.rows();
    const query = app.query();
    assert.equal(app.data(), before, 'render changed the workspace');
    return structuredClone({rows, ...query, callbacks: app.callbacks()});
  });
  if (reference) assert.deepEqual(outputs[1], outputs[0]);
  return outputs.at(-1);
}

const main = check(fixture());
assert.equal(main.rows.length, 370);
assert.equal(main.csv.length, 312);
assert.equal(main.rows.filter(r => r.path === 'ASCEND_NATIVE').length, 58);
assert.match(main.page, /第 1 \/ 8 页/);
assert.equal(main.rows[0].rate, 0);
assert.equal(main.rows[0].joint, '0.00%');
assert.equal(main.rows[0].success, '99.50%');
assert.equal(main.rows[0].prefixRatio, 0.3);
assert.equal(main.rows[0].prefixCount, 2);

const edge = fixture(11);
const {results, suites: [suite], baselineGovernance: {active}} = edge;
const historical = [{'交付页签': 'QA', '交付行号': 2, '请求频率': 123, '测试方式': '完整PD'}];
for (const run of results.slice(0, 2)) {
  run.name = results[0].name;
  run.sourceKey = 'QA:2';
  delete run.values.request_rate;
}
results[2].sourceKey = 'QA:9999';
results[2].raw = {prefix_num: 4, request_rate: 0, '请求频率': 1};
results[3].configVersion = '9.9'; // unresolvable snapshot, no derived row
suite.rows[4].phase = '纯D';
suite.rows[5].maxSequence = {purpose: 'formal', effectiveContext: 1048576, reserve: 512};
active[6].kind = 'final';
active[6].certificate = {representative_goodput: 1.25};
active[7].kind = 'existing';
active[7].binding = {...suite.rows[7], prefix_num: 4};
const snapshot = structuredClone(suite);
snapshot.version = '0.9';
snapshot.rows[8].prefix_ratio = 0.6;
suite.revisions = [{snapshot}];
results[8].configVersion = snapshot.version;
results[9].published = true; // withdrawn
active.splice(9, 1);
results[10].raw = {suite_id: 'wrong-suite'};
const rows = check(edge, historical).rows;
assert.deepEqual(rows.map(r => r.key), ['R-0','R-1','R-2','R-4','R-5','R-6','R-7','R-8','R-10']);
assert.deepEqual(rows.slice(0, 2).map(r => [r.qps, r.rate]), [[0, null], [0.01, null]]);
assert.equal(rows[2].loadEvidence.rate.status, 'conflict');
assert.equal(rows[2].loadEvidence.prefixCount.status, 'conflict');
assert.equal(rows[3].prefixRatio, null);
assert.equal(rows[4].maxSequenceContext, 1048576);
assert.equal(rows[5].goodput, 1.25);
assert.equal(rows[6].prefixCount, 4);
assert.equal(rows[7].prefixRatio, 0.6);
assert.equal(rows[8].loadEvidence.rate.status, 'unknown');

const legacy = fixture(3);
delete legacy.baselineGovernance;
for (const r of legacy.results) r.published = true;
legacy.results[0].sourceKey = 'QA:2';
legacy.results[2].publicationDeleted = true;
const legacyRows = check(legacy, historical).rows;
assert.deepEqual(legacyRows.map(r => r.key), ['QA:2', 'R-1']);
assert.equal(legacyRows[0].prefixRatio, 0.3);
legacy.results[1].sourceKey = 'QA:2';
assert.equal(check(legacy, historical).rows[0].loadEvidence.rate.status, 'unknown');

const scan = fixture(5);
delete scan.baselineGovernance;
scan.suites[0].profile.mode = 'slo';
for (const r of scan.results) r.published = true;
scan.results[0].publicationKind = 'process';
scan.results[1].finalBaseline = {active: true, representative_goodput: 7};
scan.results[2].publicationKind = 'existing';
scan.results[2].baselineBinding = {...scan.suites[0].rows[2]};
scan.results[2].baselineSource = 'QA declaration';
scan.results[3].finalBaseline = {active: false};
scan.results[4].finalBaseline = {active: true};
scan.suites[0].rows[4].maxSequence = {purpose: 'probe'};
const scanRows = check(scan).rows;
assert.deepEqual(scanRows.map(row => row.key), ['R-1', 'R-2']);
assert.equal(scanRows[0].goodput, 7);
assert.equal(scanRows[1].baselineSource, 'QA declaration');

// Legacy/offline conflicts must not silently replace the first displayed run.
const duplicate = fixture(3);
duplicate.results[1].id = duplicate.results[0].id;
duplicate.results[1].file = 'different.csv';
const duplicateSuite = structuredClone(duplicate.suites[0]);
duplicateSuite.profile.model = 'different';
duplicate.suites.push(duplicateSuite);
const collided = check(duplicate).rows;
assert.equal(collided[0].source, 'QA.csv');
assert.equal(collided[0].model, 'QA');

// Invalid offline imports can contain a draft before an active Run with the same ID.
// The published row must never borrow that draft's measurement.
const badImport = fixture(2);
delete badImport.baselineGovernance;
badImport.results[1].id = badImport.results[0].id;
badImport.results[0].values.system_concurrency = 111;
badImport.results[1].values.system_concurrency = 222;
badImport.results[1].published = true;
candidate.seed(badImport);
assert.deepEqual(Array.from(candidate.rows(), r => r.sysc), [222]);

const mixed = fixture(2);
mixed.suites[0].profile.deploy = 'PD混部';
assert.equal(check(mixed).rows[0].pi, null);
assert.equal(check(fixture(0)).rows.length, 0);
console.log('PASS synthetic baseline eligibility, historical and multi-Run evidence, topology, display and query outputs');
if (reference) console.log('PASS reference match: full rows, query and overview HTML, CSV values, comparison');
const refresh = load(path.resolve(__dirname, '..'));
refresh.seed(fixture(60));
const resultsChecks = structuredClone(refresh.refreshChecks());
assert.deepEqual(resultsChecks, {
  reused: true, fresh: true, withdrawn: true, reset: true, changed: Array(9).fill(true)
});
console.log('PASS page refresh reused projection, write/withdrawal/role/view/epoch/revision change rebuilt it');

// Round-trip setup, updateHistory, assertions and cloning are deliberately outside the timed region.
// In particular these samples do not measure navigation, DOM work, authentication or persistence.
function benchmark(size, method, warmup, samples) {
  const db = fixture(size);
  for (const app of versions) app.seed(db);
  const times = versions.map(() => []);
  for (let i = 0; i < warmup + samples; i++) {
    const values = [];
    const order = versions.map((_, j) => j);
    if (i % 2) order.reverse();
    for (const j of order) {
      const app = versions[j];
      app.cold();
      const start = performance.now();
      const value = app[method]();
      const elapsed = performance.now() - start;
      if (i >= warmup) times[j].push(elapsed);
      values[j] = value;
    }
    if (reference) assert.deepEqual(structuredClone(values[1]), structuredClone(values[0]));
    if (method === 'rows') assert.equal(values[0].length, db.baselineGovernance.active.length);
  }
  const round = n => Number(n.toFixed(3));
  const stats = times.map(ms => {
    const sorted = ms.slice().sort((a, b) => a - b), mid = Math.floor(sorted.length/2);
    const median = sorted.length % 2 ? sorted[mid] : (sorted[mid-1] + sorted[mid]) / 2;
    return {medianMs: round(median), samplesMs: ms.map(round)};
  });
  console.log(JSON.stringify({
    method, node: process.version, synthetic: true, runs: size, active: db.baselineGovernance.active.length,
    suites: db.suites.length, warmup, samples, candidate: stats.at(-1),
    ...(reference ? {reference: stats[0], ratio: round(stats[0].medianMs/stats[1].medianMs)} : {})
  }));
}
if (args.includes('--bench')) {
  for (const method of ['rows', 'history', 'overview']) benchmark(458, method, 2, 30);
  benchmark(1200, 'rows', 2, 12);
}
