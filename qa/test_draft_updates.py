"""Synthetic end-to-end checks for workload defaults and non-destructive design updates."""
import argparse
import csv
from functools import partial
from http.server import ThreadingHTTPServer
import io
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from wsgiref.simple_server import make_server

from playwright.sync_api import sync_playwright, expect

from test_w07_defaults import defaults, change, create, design
from test_workload_catalog import (ROOT, QuietFiles, QuietWSGI, WorkspaceStore, go,
                                   make_app, open_admin, running, wizard, column_filter, apply_filter)


def check(browser, base, screens, admin_base):
    ctx = browser.new_context(viewport={'width':1440, 'height':960})
    admin, page = ctx.new_page(), ctx.new_page()
    errors, dialogs = [], []
    for p in (admin, page):
        p.set_default_timeout(12000)
        p.on('pageerror', lambda error: errors.append(str(error)))
        p.on('dialog', lambda d: (dialogs.append(d.message), d.dismiss()))
    get = page.evaluate
    loc = page.locator

    def hit(action, key=None):
        wizard(page, action, key)

    def drawer(action):
        loc(f'#drawerfoot [data-v6="{action}"]').click()

    def rows():
        return get('W.rows')

    def capture(name):
        if screens:
            page.screenshot(path=screens/(name+'.png'))

    open_admin(admin,admin_base)
    defaults(admin,100,16)
    page.goto(base+'/?view=cases')
    assert get("D.cases.find(c=>c['Case ID']==='C13')['TTFT上限(s)']==null")
    assert get("workloadCatalogView().allWorkloads.slice(0,6).map(w=>w['名称'])")==[
        '短输入长生成','中等上下文交互','长上下文分析','超长上下文分析','长上下文复用','超长上下文复用']
    assert get("!D.workloads.some(w=>w['基础负载ID']==='W09')")
    assert loc('[data-load-pressure="W07"]').inner_text()=='16 / 2 / 0.5'
    point_rows = [r.split('\t') for r in loc('#case-points tbody tr').all_inner_texts() if 'W07' in r]
    assert [r[7] for r in point_rows]==['100','100','100','—','—'],point_rows
    menu=column_filter(page,'#load-directory','名称')
    menu.get_by_label('包含关键词').fill('上下文')
    apply_filter(menu)
    assert loc('[data-load-id]:visible').count()==5
    loc('.load-directory [data-t108-clear]').click()
    capture('01-基础负载名称与压力')
    loc('[data-action="workload-filter"][data-key="W07"]').first.click()
    loc('#load-directory').evaluate('el=>el.scrollTop=el.scrollHeight')
    capture('02-动态负载默认目标')
    loc('[data-action="case-detail"][data-key="C13"]').first.click()
    assert '待标定' not in loc('#drawerbody').inner_text()
    expect(loc('#drawerbody')).to_contain_text('100')
    page.keyboard.press('Escape')
    with page.expect_download() as dl:
        loc('[data-action="export-cases"]').click()
    standard=list(csv.DictReader(io.StringIO(dl.value.path().read_text(encoding='utf-8-sig'))))
    assert [r['TTFT上限(s)'] for r in standard if r['基础负载ID']=='W07']==['100','100','100','','']
    go(page,'design')
    dynamic_case=loc('[data-v6c=source][data-key=C13]').locator('xpath=ancestor::tr')
    assert dynamic_case.locator('td').all_text_contents()[-2:]==['100','20']
    current=design(page,['C03','C13','C14','P07'],'fixed')
    assert len(current)==3 and [r['ttft'] for r in current]==[4,100,100]
    assert [t['ttft'] for t in current[1]['evaluationTargets']]==[100,100]
    change(page,'[data-edit=ttft][data-id="2"]',77)
    change(page,'[data-edit=data_num][data-id="1"]',196)
    before=rows()
    hit('jump',1)
    loc('[data-v6c=source][data-key=C11]').check()
    assert rows()==before and get('DB.draft.rows')==before
    hit('jump',4)
    hit('next')
    expect(loc('#drawerhead')).to_contain_text('确认更新')
    page.keyboard.press('Escape')
    assert rows()==before and get("!W.selected.includes('C11') && !W.pendingPlan")
    hit('jump',1)
    loc('[data-v6c=source][data-key=C11]').check()
    hit('jump',4)
    hit('next')
    drawer('regen-now')
    assert rows()[:3]==before and rows()[-1]['case_id']=='C11'
    hit('jump',1)
    loc('[data-v6c=source][data-key=C11]').uncheck()
    loc('[data-v6c=source][data-key=C14]').uncheck()
    hit('jump',4)
    hit('next')
    drawer('regen-now')
    assert len(rows())==3 and rows()[0]==before[0] and rows()[1]['ttft']==77
    assert [t['case_id'] for t in rows()[1]['evaluationTargets']]==['C13']
    before=rows()
    hit('jump',3)
    change(page,'#w-maxSequenceReserve',512)
    hit('next')
    hit('next')
    expect(loc('#drawerbody')).to_contain_text('TTFT')
    loc('.plan-details summary').click()
    capture('03-局部更新预览')
    drawer('regen-now')
    assert rows()[0]==before[0] and rows()[1]['ttft']==77 and rows()[1]['input_len']==522752
    assert rows()[2]['input_len']==522752
    assert not get("'pendingPlan' in profileFromDraft() || 'editedFields' in profileFromDraft()")
    assert get("policyFor({profile:profileFromDraft(),rows:W.rows}).cases[1].evaluation_ttft_ms")==77000
    print('PASS names, W07 CSV, reference targets, selective add/remove, merged points, capacity and edited values')
    before=rows()
    hit('new-draft')
    drawer('close6')
    assert rows()==before
    hit('row-all')
    hit('row-delete')
    expect(loc('#drawerbody')).to_contain_text('TTFT')
    drawer('close6')
    assert rows()==before and get('W.sel.length')==3
    hit('regen')
    drawer('close6')
    assert rows()==before
    ids=create(page)
    serialized=get('id=>JSON.stringify(suiteOf(id))',ids[0])
    frozen=get('id=>suiteOf(id)',ids[0])
    assert 'editedFields' not in frozen['profile'] and frozen['rows'][1]['ttft']==77
    design(page,['C03','C13','P07'],'slo')
    before=rows()
    go(page,'suites')
    loc(f'[data-v6=clone-suite][data-key="{ids[0]}"]').first.click()
    drawer('close6')
    assert rows()==before
    go(page,'design')
    assert len(before)==24
    change(page,'[data-edit=ttft]',12)
    before=rows()
    hit('back')
    loc('[data-sampling] summary').click()
    change(page,'#w-scanConfirmRepeat',5)
    hit('next')
    assert get('W.step===5 && W.scanConfirmRepeat===5') and rows()==before
    hit('back')
    dialogs.clear()
    loc('#w-scanLongMax').fill('0')
    assert not get('W.pendingPlan')
    page.keyboard.press('Tab')
    hit('next')
    assert get('W.step')==4 and not loc('#overlay.open').count() and rows()==before
    hit('undo-plan')
    assert loc('#w-scanLongMax').input_value()=='8' and not dialogs
    change(page,'[data-scan-override=C13][data-part=max]',6)
    page.reload()
    go(page,'design')
    assert get('W.step===4 && !!W.pendingPlan') and rows()==before
    hit('next')
    assert loc('.plan-counts b').all_text_contents()==['24','16','0','8','6','22']
    capture('04-扫描组更新')
    drawer('regen-now')
    after=rows()
    assert [r for r in after if r['case_id']!='C13']==[r for r in before if r['case_id']!='C13']
    assert len({r['uid'] for r in after})==len({r['name'] for r in after})==22
    assert len(get('Object.keys(W.scanRequirements)'))==3
    change(page,'[data-edit=ttft]',4)
    assert get('scanCoverageErrors(W.rows,W)')==[]
    hit('back')
    hit('choose-mode','fixed')
    hit('next')
    expect(loc('#drawerbody')).to_contain_text('TTFT')
    drawer('close6')
    assert get("W.mode==='slo'") and len(rows())==22
    assert get('id=>JSON.stringify(suiteOf(id))',ids[0])==serialized
    assert not errors and not dialogs,(errors,dialogs)
    print('PASS draft guards, cancel, confirm repeats, invalid number rollback, reload and partial scan re-generation')
    ctx.close()


if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('--screens',type=Path)
    parser.add_argument('--shared', action='store_true')
    args=parser.parse_args()
    if args.screens:
        args.screens.mkdir(parents=True,exist_ok=True)
    with sync_playwright() as pw, pw.chromium.launch(
            executable_path=os.environ.get('PLAYWRIGHT_CHROMIUM_EXECUTABLE')) as browser:
        if args.shared:
            with TemporaryDirectory() as tmp:
                store = WorkspaceStore(Path(tmp)/'updates.sqlite')
                def server(admin):
                    app = make_app(store,ROOT/'dist',admin=admin)
                    return make_server('127.0.0.1',0,app,handler_class=QuietWSGI)
                with running(server(False)) as base, running(server(True)) as admin:
                    check(browser,base,args.screens,admin)
                saved=store.get(admin=True)['workspace']
                assert len(saved['suites'])==2
                assert all('pendingPlan' not in s['profile'] and 'editedFields' not in s['profile']
                           for s in saved['suites'])
                print('PASS shared independent roles, dual-path freeze and draft metadata isolation')
        else:
            server=ThreadingHTTPServer(('127.0.0.1',0),partial(QuietFiles,directory=str(ROOT/'dist')))
            with running(server) as base:
                check(browser,base,args.screens,base)
