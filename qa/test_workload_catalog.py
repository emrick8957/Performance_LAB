"""Exercise workload maintenance in an isolated browser and shared SQLite workspace."""
import argparse
from contextlib import contextmanager
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from threading import Thread
from wsgiref.simple_server import WSGIRequestHandler, make_server

from playwright.sync_api import sync_playwright, expect

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from serve_shared import make_app
from shared_store import WorkspaceStore, ForbiddenChange


class QuietFiles(SimpleHTTPRequestHandler):
    def log_message(self, *_):
        pass


class QuietWSGI(WSGIRequestHandler):
    def log_message(self, *_):
        pass


@contextmanager
def running(server):
    worker = Thread(target=server.serve_forever, daemon=True)
    worker.start()
    try:
        yield f"http://127.0.0.1:{server.server_port}"
    finally:
        server.shutdown()
        server.server_close()
        worker.join()


def go(page, view):
    page.locator(f'.side button[data-view="{view}"]').click()


def wizard(page, action, key=None):
    suffix = f'[data-key="{key}"]' if key else ''
    control = page.locator(f'#content button[data-v6="{action}"]' + suffix).first
    if action == 'pick-none' and control.is_disabled():
        assert page.evaluate("W.selected.length") == 0
        return
    control.click()


def choose_cases(page, *ids):
    for case_id in ids:
        page.locator(f'input[data-v6c="source"][data-key="{case_id}"]').check()


def column_filter(page, table, field):
    page.locator(f'{table} [data-t108-filter="{field}"]').click()
    menu = page.locator('.t108-pop')
    expect(menu).to_be_visible()
    return menu


def apply_filter(menu):
    menu.get_by_role('button', name='应用', exact=True).click()
    expect(menu).to_be_hidden()


def open_admin(page, base):
    page.goto(base + '/admin.html?view=workloads')
    page.get_by_role('heading', name='基础负载库', exact=True).wait_for()


def save_load(page, *, length, ttft, name=None, edit=None, copy=None, phases=()):
    trigger = 'edit' if edit else 'copy' if copy else 'new'
    key = f'[data-key="{edit or copy}"]' if edit or copy else ''
    page.locator(f'[data-workload="{trigger}"]'+key).click()
    page.locator('#wl-input').fill(str(length))
    page.locator('#wl-ttft').fill(str(ttft) if ttft is not None else '')
    if name:
        page.locator('#wl-name').fill(name)
    for phase in phases:
        page.locator(f'#wl-editor input[value="{phase}"]').check()
    page.locator('[data-workload="preview"]').click()
    page.locator('[data-workload="save"]').wait_for()
    page.locator('[data-workload="save"]').click()
    page.get_by_role('heading',name='基础负载库',exact=True).wait_for()
    return page.evaluate('DB.workloadCatalog.definitions.at(-1)')


def original_projection(page):
    return page.evaluate("""() => ({
        suites:DB.suites, results:DB.results, imports:DB.imports, releases:DB.baselineReleases,
        fingerprints:DB.suites.map(configFingerprint105), baseline:baselineTable103(),
        facts:D.facts, history:D.history.filter(row=>!row.__result)
    })""")


def frozen_catalog_suites(page, case_ids, lengths, mode, workloads=('W08','W09')):
    go(page,'design')
    wizard(page,'new-draft')
    confirmation=page.locator('#overlay.open #drawerfoot [data-v6=commit-plan]')
    if confirmation.is_visible():
        confirmation.click()
    assert page.evaluate('W.selected')==[]
    choose_cases(page,*case_ids)
    wizard(page,'next')
    wizard(page,'next')
    page.locator('#w-product_combination').select_option('双机灵衢')
    wizard(page,'next')
    if mode == 'slo':
        wizard(page,'choose-mode','slo')
    wizard(page,'next')
    assert page.evaluate('W.step') == 5, page.locator('#toast').inner_text()
    assert sorted(set(page.evaluate('W.rows.map(row=>row.input_len)'))) == sorted(lengths)
    wizard(page,'next')
    wizard(page,'next')
    assert page.evaluate('W.step') == 7, page.locator('#toast').inner_text()
    for route in ('ASCEND_NATIVE','MA_SERVICE'):
        page.locator('#suite109-'+route).fill(f'QA work catalog {mode} {route}')
    wizard(page,'create-suite')
    ids=page.evaluate('W.generated')
    suites=page.evaluate('(ids)=>JSON.parse(JSON.stringify(ids.map(suiteOf)))',ids)
    assert {s['route'] for s in suites} == {'ASCEND_NATIVE','MA_SERVICE'}
    for suite in suites:
        assert suite['profile']['mode'] == mode
        assert sorted({row['input_len'] for row in suite['rows']}) == sorted(lengths)
        assert {row['workloadRevision'] for row in suite['rows']} == {1}
        assert {row['workloadId'] for row in suite['rows']} == set(workloads)
        conf=page.evaluate('(id)=>confFor(suiteOf(id))',suite['id'])
        lines=[line for line in conf.splitlines() if line and not line.startswith('#')]
        assert len(lines)==len(suite['rows']) and all(len(line.split(','))==14 for line in lines)
    return suites


def check_pressure_defaults(page, admin):
    """Exercise actual browser forms without installing or rewriting historical fixtures."""
    original = admin.evaluate("DB.workloadCatalog || null")
    generate = """({mode, paths}) => {
      const old=W;
      try {
        W=Object.assign(defaultDraft(),{mode,paths,selected:['C03','C04','C11'],
          product_combination:'双机灵衢',model:'DeepSeek-V4.1-Flash',device:'Atlas 800I A3',
          version:'0.32.0.RC1',quant:'W4A8C16',deploy:'PD分离'});
        makeRows();
        return W.rows.map(r=>[r.case_id,r.data_num,r.concurrency,r.request_rate,
                              r.pressureSource.kind,r.pressureSource.pressureRevision]);
      } finally { W=old; }
    }"""
    paths = ['ASCEND_NATIVE','MA_SERVICE']
    for selected in (paths, paths[:1], paths[1:]):
        assert page.evaluate(generate, dict(mode='fixed',paths=selected)) == [
            ['C03',128,32,0,'workloadDefault',0], ['C11',128,32,0,'workloadDefault',0]]
    scans = page.evaluate(generate, dict(mode='slo',paths=paths))
    assert scans and all(row[4]=='scan' for row in scans)
    admin.locator('[data-workload="edit"][data-key="W02"]').click()
    admin.locator('#wl-default_concurrency').fill('129')
    admin.locator('[data-workload="preview"]').click()
    assert '不能超过' in admin.locator('#wl-error').inner_text()
    for field, value in [('data_num','256'), ('concurrency','16'), ('request_rate','1.5')]:
        admin.locator('#wl-default_'+field).fill(value)
    admin.locator('[data-workload="preview"]').click()
    assert '标准用例编号与负载修订不变' in admin.locator('#drawerbody').inner_text()
    admin.locator('[data-workload="save"]').click()
    admin.reload()
    assert admin.evaluate("DB.workloadCatalog || null") == original
    page.reload()
    assert page.evaluate(generate,dict(mode='fixed',paths=paths)) == [
        ['C03',256,16,1.5,'workloadDefault',1], ['C11',128,32,0,'workloadDefault',0]]
    assert page.evaluate(generate,dict(mode='slo',paths=paths)) == scans
    go(page, 'cases')
    directory = page.locator('#load-directory')
    assert '默认 N / C / R' in directory.locator('th').all_inner_texts()
    for key, value in [('W01', '128 / 32 / 0'), ('W02', '256 / 16 / 1.5'), ('W07', '8 / 1 / 0')]:
        assert directory.locator(f'[data-load-pressure="{key}"]').inner_text() == value
    print('PASS fixed pressure, route isolation, independent pressure revisions, SLO samples',flush=True)


def test_offline(browser, fixture):
    server=ThreadingHTTPServer(('127.0.0.1',0),partial(QuietFiles,directory=str(ROOT/'dist')))
    with running(server) as base, browser.new_context(accept_downloads=True) as context:
        page=context.new_page()
        errors=[]
        page.on('pageerror',lambda error: errors.append(str(error)))
        page.goto(base)
        if fixture is not None:
            page.evaluate('(backup)=>localStorage.setItem(STORAGE,JSON.stringify(backup))',fixture)
            page.reload()
        before=original_projection(page)
        if fixture is not None:
            assert before['suites'] and before['results'] and before['baseline']
        go(page,'cases')
        expected=[f'C{n:02}' for n in range(1,15)]+[f'P{n:02}' for n in range(1,8)]+[f'D{n:02}' for n in range(1,11)]
        case_cells=page.locator('#case-points table tbody tr td:first-child')
        grouped = [[f'C{2*n-1:02}',f'C{2*n:02}',f'P{n:02}'] for n in range(1,8)]
        for pair,load in enumerate((1,2,3,4,7)):
            grouped[load-1].extend([f'D{2*pair+1:02}',f'D{2*pair+2:02}'])
        assert sorted(case_cells.all_inner_texts()) == sorted(expected)
        assert case_cells.all_inner_texts() == sum(grouped,[])
        with page.expect_download() as download:
            page.get_by_role('button',name='导出31个评价点').click()
        csv=Path(download.value.path()).read_text(encoding='utf-8-sig')
        assert csv.index('C12') < csv.index('C13') < csv.index('C14') < csv.index('P01')
        print('PASS workload-grouped screen and canonical CSV: C01–C14, P01–P07, D01–D10',flush=True)

        admin=context.new_page()
        admin.on('pageerror',lambda error: errors.append(str(error)))
        open_admin(admin,base)
        check_pressure_defaults(page, admin)
        eight=save_load(admin,length=8192,ttft=4,name='QA 8K')
        thirty_two=save_load(admin,length=32768,ttft=7,name='QA 32K',phases=('纯P','纯D'))
        assert (eight['id'],thirty_two['id']) == ('W08','W09')
        assert len(eight['caseIds']) == 2 and len(thirty_two['caseIds']) == 5
        admin.reload()
        admin.get_by_text('QA 32K',exact=True).wait_for()
        page.reload()
        assert original_projection(page) == before
        go(page,'cases')
        page.get_by_role('button',name='导出38个评价点').wait_for()
        assert page.locator('[data-load-pressure="W08"]').inner_text() == '128 / 32 / 0'
        assert page.evaluate("catalogMatrix().filter(r=>r['Case ID']==='C15').every(r=>r['人工确认测试数']===0)")
        chosen=[eight['caseIds'][0],thirty_two['caseIds'][0]]
        frozen=frozen_catalog_suites(page,chosen,[8192,32768],'fixed')
        frozen+=frozen_catalog_suites(page,chosen,[8192,32768],'slo')
        print('PASS 8K / 32K form, reload, fixed load and fixed SLO, four dual-path suites, 14-column CONF',flush=True)

        admin.reload()
        updated=save_load(admin,length=12288,ttft=5,edit='W08')
        builtin=save_load(admin,length=17408,ttft=4,edit='W02')
        assert updated['revision']==2 and set(updated['caseIds']).isdisjoint(eight['caseIds'])
        assert builtin['revision']==2 and 'C03' not in builtin['caseIds']
        page.reload()
        assert page.evaluate('(ids)=>JSON.parse(JSON.stringify(ids.map(suiteOf)))',[s['id'] for s in frozen]) == frozen
        after=original_projection(page)
        assert after['suites'][:len(before['suites'])] == before['suites']
        assert after['fingerprints'][:len(before['fingerprints'])] == before['fingerprints']
        for key in ('results','imports','releases','baseline','facts','history'):
            assert after[key]==before[key], key
        assert page.evaluate("catalogCase('C03')['输入Token']")==16384
        assert page.evaluate("(id)=>catalogCase(id)['输入Token']",eight['caseIds'][0])==8192
        assert page.evaluate("(id)=>catalogCases().some(c=>c['Case ID']===id)",updated['caseIds'][0])
        assert not page.evaluate("(id)=>catalogCases().some(c=>c['Case ID']===id)",eight['caseIds'][0])
        assert not errors, errors
        print(f"PASS revision/immutability: {len(before['suites'])} prior suites, {len(before['results'])} Run records, "
              f"{len(before['baseline'])} published baselines unchanged",flush=True)


def test_shared(browser):
    with TemporaryDirectory(prefix='lab-catalog-shared-') as folder:
        path=Path(folder)
        store=WorkspaceStore(path/'workspace.sqlite')
        public=make_server('127.0.0.1',0,make_app(store,ROOT/'dist'),handler_class=QuietWSGI)
        admin=make_server('127.0.0.1',0,make_app(store,ROOT/'dist',admin=True),handler_class=QuietWSGI)
        with running(public) as public_base, running(admin) as admin_base, browser.new_context() as context:
            admin_page=context.new_page()
            open_admin(admin_page,admin_base)
            ordinary=context.new_page()
            ordinary.goto(public_base)
            check_pressure_defaults(ordinary, admin_page)
            saved=save_load(admin_page,length=8192,ttft=None,name='QA shared 8K')
            updated=store.get(admin=True)
            assert updated['workspace']['workloadCatalog']['definitions'] == [saved]
            ordinary.reload()
            go(ordinary,'cases')
            ordinary.get_by_text('QA shared 8K',exact=True).wait_for()
            assert ordinary.locator('button[data-workload]').count()==0
            public_state=store.get(admin=False)
            public_state['workspace']['workloadCatalog']['disabled'].append('W08')
            try:
                store.save(public_state['revision'],public_state['workspace'],admin=False)
            except ForbiddenChange:
                pass
            else:
                raise AssertionError('public write to the standard workload catalog was allowed')
            assert store.get(admin=True)==updated
            store.backup(path/'backup.sqlite')
            assert WorkspaceStore(path/'backup.sqlite').get(admin=True)==updated
            print('PASS shared admin write, public read, public write blocked, SQLite backup',flush=True)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--workspace',type=Path,help='Optional read-only historical schema-6 fixture')
    args=parser.parse_args()
    if args.workspace:
        original=args.workspace.read_bytes()
        fixture=json.loads(original)
    else:
        fixture=None

    executable=os.getenv('PLAYWRIGHT_CHROMIUM_EXECUTABLE')
    with sync_playwright() as playwright:
        browser=playwright.chromium.launch(executable_path=executable,headless=True)
        test_offline(browser,fixture)
        test_shared(browser)
        browser.close()
    if args.workspace:
        assert args.workspace.read_bytes()==original


if __name__=='__main__':
    main()
