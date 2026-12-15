"""Browser + SQLite regression for the Unified design contract. Synthetic data only."""
from copy import deepcopy
from functools import partial
from http.server import ThreadingHTTPServer
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from wsgiref.simple_server import make_server

from playwright.sync_api import sync_playwright
from test_workload_catalog import (ROOT, QuietFiles, QuietWSGI, go, make_app,
                                   open_admin, running, wizard as hit)
from shared_store import WorkspaceStore, InvalidWorkspace, ForbiddenChange, WorkspaceConflict


def screenshot(page, name):
    folder = os.getenv('LAB_W07_SCREENS')
    if folder:
        output = Path(folder)
        output.mkdir(parents=True, exist_ok=True)
        page.screenshot(path=str(output / (name+'.png')), full_page=True)


def change(page, selector, value):
    el = page.locator(selector).first
    el.fill(str(value))
    el.dispatch_event('change')


def defaults(page, ttft, n, invalid=False):
    page.locator('[data-workload="edit"][data-key="W07"]').click()
    assert not page.locator('#wl-input').count()
    page.locator('#wl-name').fill('QA 动态最长')
    page.locator('#wl-conditions').fill('QA 合成环境')
    page.locator('#wl-ttft').fill(str(ttft))
    page.locator('#wl-default_data_num').fill(str(n))
    page.locator('#wl-default_concurrency').fill('2')
    page.locator('#wl-default_request_rate').fill('0.5')
    if invalid:
        page.locator('#wl-ttft').fill('-1')
        page.locator('[data-workload="preview"]').click()
        assert page.locator('#wl-error').inner_text()
        page.locator('#wl-ttft').fill(str(ttft))
    page.locator('[data-workload="preview"]').click()
    assert page.locator('[data-workload="save"]').count(), page.locator('#drawerbody').inner_text()
    if invalid:
        screenshot(page,'01-W07-defaults')
    page.locator('[data-workload="save"]').click()
    assert page.evaluate("longestDefaults().ttft") == (float(ttft) if ttft != '' else None), page.locator('#toast').inner_text()


def design(p, ids, mode):
    go(p, 'design')
    hit(p, 'new-draft')
    hit(p, 'pick-none')
    for key in ids:
        p.locator('input[data-v6c="source"][data-key="'+key+'"]').check()
    hit(p, 'next')
    hit(p, 'next')
    change(p, '#w-maxSequenceNativeContext', 1048576)
    change(p, '#w-maxSequenceMAContext', 524288)
    hit(p, 'next')
    assert p.evaluate('W.step') == 4
    hit(p, 'choose-mode', mode)
    if mode == 'slo':
        hit(p, 'choose-level', 'low')
    assert not p.locator('#w-maxSequenceTTFT, #w-maxSequencePurpose').count()
    text = p.locator('#content').inner_text()
    assert '序列边界探索' not in text and '522240' in text.replace(',', ''), text[-380:]
    if ids == ['C13', 'P07']:
        screenshot(p,'02-Step04-'+mode)
        assert ('预计共 '+('32' if mode == 'slo' else '4')+' 条') in text, text[-380:]
    hit(p, 'next')
    assert p.evaluate('W.step') == 5, p.locator('#toast').inner_text()
    return p.evaluate('W.rows')


def create(p):
    for step in (6, 7):
        hit(p, 'next')
        assert p.evaluate('W.step') == step, p.locator('#toast').inner_text()
    hit(p, 'create-suite')
    ids = p.evaluate('W.generated')
    assert len(ids) == 2, p.locator('#toast').inner_text()
    return ids


def bulk(p, ttft, tpot):
    if not p.evaluate('W.sel.length'):
        hit(p, 'row-all')
    hit(p, 'bulk')
    for k, v in [('ttft', ttft), ('tpot', tpot)]:
        p.locator('#bulk-on-'+k).check()
        p.locator('#bulk-'+k).fill(str(v))
    p.locator('#drawerfoot button[data-v6="apply-bulk"]').click()


def rejected(store, operation, err=InvalidWorkspace):
    before = store.get(admin=True)
    try:
        operation()
    except err:
        assert store.get(admin=True) == before
    else:
        raise AssertionError('Invalid write accepted')


def check_store(store):
    data = store.get(admin=True)
    db = data['workspace']
    assert len(db['suites']) == 4
    assert len(db['fixedPressureCatalog']['changes']) == 2
    assert len(db['workloadCatalog']['dynamicDefaults']) == 2
    assert sum(a['action'] == '修改动态负载默认值' for a in db['audit']) == 2
    rev = data['revision']
    stale = deepcopy(db)
    stale['workloadCatalog']['disabled'].append('W07')
    rejected(store, lambda: store.save(rev-1, stale, admin=True), WorkspaceConflict)
    fake = deepcopy(db)
    fake['workloadCatalog']['dynamicDefaults'][0]['ttft'] = 90
    rejected(store, lambda: store.save(rev, fake, admin=True))
    public = store.get(admin=False)['workspace']
    public['workloadCatalog']['dynamicDefaults'][0]['ttft'] = 65
    rejected(store, lambda: store.save(rev, public), ForbiddenChange)
    for change_row in (dict(tpot=None), dict(ttft=0), dict(input_len=10), dict(defaultRevision=42),
                       dict(seed=None), dict(ttft=91), dict(prefix_ratio=0.2), dict(sloSource=None),
                       dict(inheritGroup='fake', inheritSignature='fake', searchGroup='fake')):
        fake = deepcopy(db)
        target = next(s for s in fake['suites'] if s['profile']['mode'] == 'slo')
        target['rows'][0].update(change_row)
        rejected(store, lambda: store.save(rev, fake, admin=True))
    fake = deepcopy(db)
    hist = fake['workloadCatalog']['dynamicDefaults']
    hist.append(dict(hist[-1], revision=3, ttft=70))
    fake['audit'].append(dict(fake['audit'][-1], action='修改动态负载默认值', ids=['W07'], id='QA-rollback'))
    pressures = fake['fixedPressureCatalog']['changes']
    pressures.append(dict(pressures[-1], revision=3, default_concurrency=1000))
    rejected(store, lambda: store.save(rev, fake, admin=True))
    print('PASS shared access, stale revision, invalid combinations, partial grids and transactional rollback')


def exercise(browser, public, admin, store=None):
    errors = []
    with browser.new_context(viewport={'width': 1560, 'height': 1000}) as context:
        a, p = context.new_page(), context.new_page()
        for page in [a, p]:
            page.set_default_timeout(6000)
            page.on('pageerror', lambda e: errors.append(str(e)))
            page.on('dialog', lambda d: d.accept())
        open_admin(a, admin)
        original = a.evaluate("D.cases.filter(c=>c['基础负载ID']==='W07')")
        assert len(original) == 5
        defaults(a, 120, 16, True)
        defaults(a, 120, 24)
        assert a.evaluate('longestDefaults().revision') == 1
        assert a.evaluate("D.cases.filter(c=>c['基础负载ID']==='W07')") == original
        p.goto(public)
        go(p, 'cases')
        assert p.locator('[data-load-pressure="W07"]').inner_text() == '24 / 2 / 0.5'
        rows = design(p, ['C13','P07'], 'fixed')
        assert len(rows) == 2
        assert all([r['input_len'],r['data_num'],r['concurrency'],r['request_rate'],r['ttft'],
                    r['defaultRevision'],r['repeat']] == [522240,24,2,.5,120,1,3] for r in rows)
        assert [r['output_len'] for r in rows] == [1024,1]
        change(p,'[data-edit="ttft"]',1.25)
        change(p,'[data-edit="data_num"]',25)
        p.reload()
        go(p,'design')
        assert p.evaluate('W.rows[0].ttft===1.25 && W.rows[0].data_num===25')
        fixed = create(p)[0]
        snapshot = p.evaluate('id=>JSON.parse(JSON.stringify(suiteOf(id)))',fixed)
        assert p.evaluate('id=>policyFor(suiteOf(id)).cases[0].evaluation_ttft_ms',fixed) == 1250
        assert p.evaluate('id=>profileExport(suiteOf(id)).max_sequence.ttft_design_s',fixed) is None
        rows = design(p,['C13','P07'],'slo')
        assert len(rows)==16 and rows[0]['data_num']==8 and rows[0]['concurrency']==1
        change(p,'[data-edit="ttft"]',90)
        issues = p.evaluate("validateRows(W.rows).errors.join(' ')")
        screenshot(p,'03-Step05-grid')
        assert '1/8' in issues and '7/8' in issues, issues
        hit(p,'next')
        assert p.evaluate('W.step===5 && !W.confirmed')
        bulk(p,90,25)
        assert p.evaluate("W.rows.every(r=>r.ttft===90&&r.tpot===(r.phase==='纯P'?null:25))")
        change(p,'[data-edit="tpot"]','')
        hit(p,'next')
        p.reload()
        go(p,'design')
        assert p.evaluate("W.step===5 && W.rows[0].tpot===null && !W.confirmed")
        change(p,'[data-edit="tpot"]',25)
        a.reload()
        defaults(a,'',24)
        p.reload()
        go(p,'design')
        assert p.evaluate("W.rows.every(r=>r.ttft===90&&r.defaultRevision===1)")
        scan = create(p)[0]
        assert p.evaluate("""id=>{
          const s=suiteOf(id), m=templateMatrix8(s), idx=m.headers.indexOf('卡TTFT(s)');
          return idx>=0 && m.rows.every(r=>r[idx]===90) &&
            profileExport(s).max_sequence.ttft_design_s===90 &&
            policyFor(s).cases.every(c=>c.ttft_limit_ms===90000 && c.scan_plan.max===8);
        }""",scan)
        assert p.evaluate("""id=>{
          const s=clone(suiteOf(id)), add=s.rows.slice(0,8).map(r=>({...r,name:r.name+'_B',ttft:80}));
          s.rows.push(...add);
          return !scanCoverageErrors(s.rows,s.profile).length &&
            profileExport(s).max_sequence.ttft_design_s===null &&
            new Set(policyFor(s).cases.map(c=>c.ttft_limit_ms)).size===2 &&
            groupFor(s,add[0])!==groupFor(s,s.rows[0]);
        }""",scan)
        assert p.evaluate("""id=>{
          const s=suiteOf(id), r={name:s.rows[0].name,errors:[]};
          return !applyRevisionValidation105(s,[r],[{ttft_limit:120}])[0].valid;
        }""",scan)
        actual = p.evaluate('id=>JSON.parse(JSON.stringify(suiteOf(id)))',fixed)
        assert actual == snapshot
        a.reload()
        for action in ['disable','enable']:
            a.locator('[data-workload="'+action+'"][data-key="W07"]').click()
            assert a.evaluate("workloadCatalogView().disabled.has('W07')") == (action=='disable')
        p.reload()
        actual = p.evaluate('id=>JSON.parse(JSON.stringify(suiteOf(id)))',fixed)
        assert actual == snapshot
        rows = design(p,['C03','C13'],'fixed')
        assert [(r['data_num'],r['ttft']) for r in rows] == [(128,4),(24,None)]
        assert not p.evaluate('formalValidation(W.rows,W).errors')
        assert '达标' not in p.evaluate('sloAssessment(W.rows[1],{tpot_p90:10})')
        assert not errors, errors
        if store:
            check_store(store)
        print('PASS', 'shared' if store else 'offline', 'defaults, dual path 4/32, 1/8+7/8, drafts, batch, frozen targets, mixed workloads')


def main():
    with sync_playwright() as pw, pw.chromium.launch(
            executable_path=os.environ['PLAYWRIGHT_CHROMIUM_EXECUTABLE']) as browser:
        http = ThreadingHTTPServer(('127.0.0.1',0),partial(QuietFiles,directory=str(ROOT/'dist')))
        with running(http) as base:
            exercise(browser,base,base)
        with TemporaryDirectory() as tmp:
            store = WorkspaceStore(Path(tmp)/'qa.sqlite')
            def server(admin):
                return make_server('127.0.0.1',0,make_app(store,ROOT/'dist',admin=admin),handler_class=QuietWSGI)
            with running(server(False)) as editor, running(server(True)) as admin:
                exercise(browser,editor,admin,store)


if __name__ == '__main__':
    main()
