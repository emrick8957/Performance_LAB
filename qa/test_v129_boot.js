// Verify both completion orders without a browser or network connection.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const source = file => fs.readFileSync(path.join(__dirname, '../src', file), 'utf8');
const template = source('index.template.html');
const before = template.indexOf('@@INCLUDE:src/bootstrap.js@@');
const business = template.indexOf('<template id="lab-business">');
assert(before > template.indexOf('@@INCLUDE:src/shared.js@@') && before < business);
assert(template.indexOf('labStartWorkbench();') > template.lastIndexOf('</template>'));

function harness(mode = 'public', named = true, fragments = null) {
  const content = {isConnected: true, setAttribute(key, value) { this[key] = value; }};
  const buttons = [{disabled: false}, {disabled: true}];
  const calls = [];
  let release, ready = false;
  const read = new Promise(resolve => { release = resolve; });
  const context = vm.createContext({
    window: {}, S: {view: 'history'}, LC_ADMIN: false,
    document: {
      getElementById(id) {
        if (id === 'content') return content;
        if (id === 'lab-business' && ready) return {content: {querySelectorAll: () => []}, remove() {}};
        return null;
      },
      querySelectorAll: sel => sel.includes('.topright') ? buttons : []
    },
    LAB_SHARED: {mode, named, loadAsync() { calls.push('read'); return read; },
                 load() { calls.push('sync'); return {}; }},
    render() { calls.push('render'); }
  });
  if (fragments) {
    const {dataset, view, fetch} = fragments;
    Object.assign(context, {fetch, URL, location: {href: 'https://localhost/member/index.html?view='+view},
                            AbortController, setTimeout, clearTimeout, btoa});
    context.document.body = {dataset, append(node) {
      calls.push(node.textContent);
      if (node.textContent === 'scene') context.scenarioSelection = {};
      if (node.textContent === 'math') context.window.katex = {};
    }};
    context.document.createElement = () => ({
      set innerHTML(textContent) {
        this.content = {
          querySelector: sel => ({textContent:sel}), querySelectorAll: () => [{textContent}]
        };
      }
    });
  }
  vm.runInContext(source('bootstrap.js'), context);
  return {content, buttons, calls, release, context,
          finish() { ready = true; return context.labStartWorkbench(); }};
}

async function memberFragments() {
  const dataset = {labCore:'12'.repeat(32),labScene:'23'.repeat(32),labMath:'34'.repeat(32)};
  const reads = [];
  const fetch = (url, options) => new Promise(resolve => {
    const hash = url.split('=')[1];
    reads.push({url, hash, options, reply(text, type = 'text/plain') {
      resolve({status:200, headers:{get:() => type}, text:async () => text});
    }});
  });
  const h = harness('public', true, {dataset, fetch, view:'scenarioSelection'});
  assert.deepEqual(reads.map(r => r.hash), [dataset.labCore, dataset.labScene]);
  const finish = h.finish();
  h.release({});
  reads[0].reply('core');
  await new Promise(setImmediate);
  assert.deepEqual(h.calls, ['read']);
  assert(h.buttons.every(b => b.disabled));
  assert(!h.context.window.labReady);
  reads[1].reply('scene');
  await finish;
  assert(h.context.window.labReady);
  assert.deepEqual(h.calls, ['read', '#scene-template', 'scene', 'core', 'render']);
  const load = h.context.labLoadFeature;
  await load('scene');
  const math = load('math');
  assert.equal(load('math'), math);
  reads[2].reply('login', 'text/html');
  await assert.rejects(math);
  assert(!h.context.window.katex);
  const retry = load('math');
  reads[3].reply('math');
  await retry;
  assert(h.context.window.katex);
  const denied = harness('public', true, {dataset, fetch, view:'overview'});
  denied.release({});
  reads[4].reply('login', 'text/html');
  await denied.finish();
  assert.equal(denied.content.role, 'alert');
  assert(!denied.context.window.labReady && denied.buttons.every(b => b.disabled));
  assert.deepEqual(denied.calls, ['read']);
  assert.equal(reads.length, 5);
  for (const {url, hash, options} of reads) {
    assert.equal(url, '/member/index.html?asset='+hash);
    assert.equal(options.integrity, 'sha256-'+Buffer.from(hash, 'hex').toString('base64'));
    assert.equal(options.redirect, 'error');
    assert.equal(options.mode, 'same-origin');
    assert.equal(options.headers['X-LAB-Passive'], '1');
  }
}

async function main() {
  await memberFragments();
  for (const early of [true, false]) {
    const h = harness();
    assert.deepEqual(h.calls, ['read']);
    assert(h.buttons.every(b => b.disabled));
    if (early) h.release({});
    await Promise.resolve();
    assert.deepEqual(h.calls, ['read']);
    const finish = h.finish();
    if (!early) {
      assert.deepEqual(h.calls, ['read']);
      h.release({});
    }
    await finish;
    await h.finish();
    assert.deepEqual(h.calls, ['read', 'render']);
    assert.deepEqual(h.buttons.map(b => b.disabled), [false, true]);
  }
  const denied = harness();
  denied.release(null);
  await denied.finish();
  assert.equal(denied.content.role, 'alert');
  assert(denied.buttons.every(b => b.disabled));
  assert.deepEqual(denied.calls, ['read']);
  const stale = harness();
  const finish = stale.finish();
  stale.content.isConnected = false;
  stale.release({});
  await finish;
  assert.deepEqual(stale.calls, ['read']);
  assert(stale.buttons.every(b => b.disabled));
  for (const mode of ['', 'public']) {
    const h = harness(mode, false);
    assert.deepEqual(h.calls, []);
    await h.finish();
    assert.deepEqual(h.calls, mode ? ['sync', 'render'] : ['render']);
  }
  console.log('PASS both boot orders, one read, disabled controls, denial, replaced page and offline boot');
}
main().catch(error => { console.error(error); process.exitCode = 1; });
