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

function harness(mode = 'public', named = true) {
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
  vm.runInContext(source('bootstrap.js'), context);
  return {content, buttons, calls, release, finish() { ready = true; return context.labStartWorkbench(); }};
}

async function main() {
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
