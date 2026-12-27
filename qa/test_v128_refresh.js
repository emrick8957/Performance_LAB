// Offline transport contract. Run with node qa/test_v128_refresh.js.
'use strict';
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const src = fs.readFileSync(path.join(__dirname, '../src/shared.js'), 'utf8');
const TAG = 'X-LAB-Workspace-Tag', A = 'a1'.repeat(32), B = 'b2'.repeat(32);
const full = '/member/api/workspace', light = full + '?projection=light';
const state = revision => ({
  revision, workCapabilities: {restoreEpoch: 3},
  workspace: {version: 6, suites: [{id: 'TS-' + revision}], results: [], imports: []}
});
const reply = (tag, body = state(7), status = 200) => ({
  status, headers: new Headers(tag ? {[TAG]: tag} : {}),
  text: status === 204 ? '' : typeof body === 'string' ? body : JSON.stringify(body)
});

function harness({member = true, guest = false, admin = false, view = 'history', role = 'engineer'} = {}) {
  const requests = [], content = {textContent: ''};
  const team = {id: 'member:test', member, admin, control: admin, role: admin ? 'admin' : role, epoch: 1};
  const window = {LAB_TEAM: team, labTeamWork: {expire() { window.expired = true; }}};
  const dataset = {sharedLab: admin ? 'admin' : 'public', labApi: '/member', guest: String(guest)};
  const responses = [], writes = [], db = {};
  function respond(url, headers) {
    requests.push([url, headers.get(TAG)]);
    return responses.shift();
  }
  class MockXHR {
    open(method, url, async) {
      if (method === 'POST') assert.equal(url, '/member/api/work/suites/note');
      else assert.equal(method, 'GET');
      assert.equal(async, false);
      this.url = url;
      this.sent = new Headers();
    }
    setRequestHeader(k, v) { this.sent.append(k, v); }
    getResponseHeader(k) { return this.received.get(k); }
    send(body) {
      if (body) writes.push(JSON.parse(body));
      const r = respond(this.url, this.sent);
      this.status = r.status;
      this.received = r.headers;
      this.responseText = r.text;
    }
  }
  const context = vm.createContext({
    crypto: require('node:crypto').webcrypto, DB: db, migrate8: s => s, updateHistory() {}, lcStoredRaw: '',
    window, LAB_TEAM: team, document: {body: {dataset}, getElementById: () => content},
    location: {href: 'https://qa.invalid/member/index.html?view=' + view},
    URL, Headers, setTimeout, clearTimeout, AbortController, XMLHttpRequest: MockXHR,
    async fetch(url, options) {
      assert.equal(options.credentials, 'same-origin');
      assert.equal(options.cache, 'no-store');
      const r = respond(url, new Headers(options.headers));
      return {status: r.status, headers: r.headers, json: async () => JSON.parse(r.text)};
    }
  });
  vm.runInContext(src, context, {filename: 'shared.js'});
  return {lab: vm.runInContext('LAB_SHARED', context), requests, responses, window, content, writes, db};
}

async function main() {
  const dual = full + '?projection=dual';
  const extra = {revision: 7, dualPath: {state: 'governed', records: [{id: 3}]}};
  for (const role of ['engineer', 'analyst']) {
    const c = harness({role, guest: role === 'analyst'});
    c.responses.push(reply(A), reply(A, extra));
    await c.lab.loadAsync();
    assert.equal(c.lab.refresh('dual'), null);
    assert.equal(c.lab.comparison().records[0].id, 3);
    assert.deepEqual(c.requests, [[light, null], [dual, A]]);
  }
  for (const bad of [reply(B, extra), reply(null, extra), reply(A, null, 204),
                     reply(A, {...extra, revision: 8}), reply(A, {...extra, dualPath: {}})]) {
    const c = harness();
    c.responses.push(reply(A), bad);
    await c.lab.loadAsync();
    const token = c.lab.snapshotToken();
    assert.throws(() => c.lab.refresh('dual'), {code: 'VERIFY_UNAVAILABLE'});
    assert.equal(c.lab.snapshotToken(), token);
    assert.equal(c.lab.comparison(), undefined);
  }
  const stale = harness();
  stale.responses.push(reply(A), reply(null, {...state(8), dualPath: extra.dualPath}));
  await stale.lab.loadAsync();
  assert.equal(stale.lab.refresh('dual').suites[0].id, 'TS-8');
  assert.equal(stale.lab.comparison().records.length, 1);
  console.log('PASS dual projection requires a matching member snapshot or a complete response');

  const note = {suiteId: 'TS-7', version: 2, remark: 'confirmed'};
  const change = {before: A, after: B, id: 'TS-7', version: 2, remarkUpdatedAt: '2026-03-02T10:11:12Z'};
  const initial = state(7);
  initial.workspace.suites[0].version = 2;
  for (const patch of [change, {...change, before: B}, {...change, version: 3}, {...change, after: 'x'},
                       {...change, remarkUpdatedAt: undefined}, undefined]) {
    const c = harness();
    c.responses.push(reply(A, initial), reply(null, {revision: 8, noteSync: patch}));
    await c.lab.loadAsync();
    const token = c.lab.snapshotToken();
    const candidate = c.lab.saveNote(note);
    assert.equal(c.lab.revision(), 7);
    assert.equal(c.lab.snapshotToken(), token);
    assert.equal(c.writes[0].syncNote, true);
    if (patch !== change) {
      assert.equal(candidate, true);
      continue;
    }
    c.responses.push(reply(B, null, 204));
    c.lab.reconcile(candidate);
    assert.equal(c.lab.revision(), 8);
    assert.equal(c.db.suites[0].remark, note.remark);
    assert.equal(c.db.suites[0].remarkUpdatedAt, change.remarkUpdatedAt);
    assert.deepEqual(c.requests, [[light, null], ['/member/api/work/suites/note', null], [light, B]]);
  }
  const race = harness();
  race.responses.push(reply(A, initial), reply(null, {revision: 8, noteSync: change}), reply(A, state(9)));
  await race.lab.loadAsync();
  race.lab.reconcile(race.lab.saveNote(note));
  assert.equal(race.db.suites[0].id, 'TS-9');
  console.log('PASS committed note requires reauthorization and accepts superseding changes');

  const h = harness(), {lab} = h;
  h.responses.push(reply(A), reply(A, null, 204), reply(B, state(8)), reply(B, null, 204),
    reply(null, state(8)), reply(A, state(8)), reply(B, state(9)));
  assert.equal((await lab.loadAsync()).suites[0].id, 'TS-7');
  const first = lab.snapshotToken();
  assert.equal(lab.refresh(false), null);
  assert.equal(lab.snapshotToken(), first);
  assert.equal(lab.refresh().suites[0].id, 'TS-8');
  assert.equal(lab.revision(), 8);
  const second = lab.snapshotToken();
  assert.notEqual(second, first);
  assert.equal(lab.refresh(), null);
  assert.equal(lab.snapshotToken(), second);
  assert.equal(lab.refresh(), null); // Untagged 200, same revision. Forget the previous tag.
  assert.equal(lab.refresh(), null);
  assert.equal((await lab.loadAsync()).suites[0].id, 'TS-9');
  assert.deepEqual(h.requests, [null, A, A, B, B, null, null].map(t => [light, t]));
  // Lock metadata may change without moving the workspace revision.
  h.responses.push(reply(A, {...state(9), lockedSuites: ['TS-9']}), reply(A, null, 204));
  assert.equal(lab.refresh(), null);
  assert.equal(lab.isLocked('TS-9'), true);
  assert.equal(lab.refresh(), null);
  assert.deepEqual(h.requests.slice(-2), [[light, B], [light, A]]);
  console.log('PASS initial and repeated boot, echoed 204, new revision, tag rotation and legacy 200');

  for (const bad of [reply(B, null, 204), reply(null, null, 204), reply(A, null, 304), reply(A, '{'), reply(B, {}),
                     reply(A, {code: 'SESSION_REQUIRED'}, 401), reply(A, null, 403)]) {
    const c = harness();
    c.responses.push(reply(A), bad);
    await c.lab.loadAsync();
    const token = c.lab.snapshotToken();
    assert.throws(() => c.lab.refresh());
    assert.equal(c.lab.snapshotToken(), token);
    assert.equal(c.lab.revision(), 7);
    assert.deepEqual(c.requests, [[light, null], [light, A]]);
    if (bad.status === 401) assert.equal(c.window.expired, true);
  }
  for (const invalid of [null, 'a'.repeat(63), 'g'.repeat(64), A.toUpperCase()]) {
    const c = harness();
    c.responses.push(reply(invalid), reply(A, null, 204));
    assert.ok(await c.lab.loadAsync());
    assert.throws(() => c.lab.refresh());
    assert.deepEqual(c.requests, [[light, null], [light, null]]);
  }
  const empty = harness();
  empty.responses.push(reply(A, null, 204));
  assert.equal(await empty.lab.loadAsync(), null);
  assert.match(empty.content.textContent, /无法读取/);
  console.log('PASS denied, malformed, missing, invalid, unsolicited and mismatched responses fail closed');

  const f = harness();
  f.responses.push(reply(A), reply(B, {...state(7), dualPath: {records: []}}), reply(A));
  await f.lab.loadAsync();
  assert.equal(f.lab.refresh(true), null);
  assert.ok(f.lab.comparison());
  f.lab.refresh();
  assert.deepEqual(f.requests, [[light, null], [full, null], [light, null]]);
  f.responses.push(reply(A, null, 204));
  assert.throws(() => f.lab.refresh(true));
  assert.deepEqual(f.requests.at(-1), [full, null]);
  const analyst = harness({guest: true, role: 'analyst'});
  analyst.responses.push(reply(A), reply(A, null, 204), reply(B, state(8)), reply(B, null, 403));
  assert.ok(await analyst.lab.loadAsync());
  assert.equal(analyst.lab.guest, true);
  assert.equal(analyst.lab.refresh(), null);
  assert.equal(analyst.lab.refresh().suites[0].id, 'TS-8');
  assert.throws(() => analyst.lab.refresh());
  assert.deepEqual(analyst.requests, [[light, null], [light, A], [light, A], [light, B]]);
  console.log('PASS read-only analyst reuses a tagged snapshot and rechecks changes and denial');
  for (const opts of [{view: 'caseCompare'}, {member: false}, {guest: true}, {admin: true, member: false},
                      {role: 'visitor', guest: true}, {role: 'visitor'}, {role: 'shared', member: false},
                      {role: 'analyst', guest: true, member: false}, {role: 'unknown'}]) {
    const c = harness(opts);
    c.responses.push(reply(A), reply(B, state(8)));
    assert.ok(await c.lab.loadAsync());
    assert.equal(c.lab.refresh().suites[0].id, 'TS-8');
    const url = opts.view ? full : light;
    assert.deepEqual(c.requests, [[url, null], [url, null]]);
  }
  console.log('PASS full comparison, guest, administrator and non-member reads never send a member tag');
}
main().catch(error => { console.error(error); process.exitCode = 1; });
