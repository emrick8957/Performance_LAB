"""Isolated catalog lifecycle and three read surfaces. No external services or real workspace."""
import argparse
from copy import deepcopy
from functools import partial
from http.server import ThreadingHTTPServer
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from wsgiref.simple_server import make_server

from playwright.sync_api import sync_playwright, expect
from test_workload_catalog import (ROOT, QuietFiles, QuietWSGI, running, open_admin,
                                   go, wizard, save_load, frozen_catalog_suites, choose_cases,
                                   column_filter, apply_filter)
from serve_shared import make_app
from shared_store import (WorkspaceStore, InvalidWorkspace, WorkspaceConflict,
                          empty_workspace, validate_workspace)
from test_shared_store import suite


def reject(fn, error=InvalidWorkspace):
    try:
        fn()
    except error:
        return
    raise AssertionError("expected rejected update")


def deleted(db, key):
    cat = db['workloadCatalog']
    cat['deletedIds'] = [*cat.get('deletedIds', []), key]
    if key not in cat['disabled']:
        cat['disabled'].append(key)
    cat.get('tagsById', {}).pop(key, None)
    if 'displayOrder' in cat:
        cat['displayOrder'].remove(key)
    db['audit'].append(dict(id="QA-remove-"+key, action="删除基础负载", ids=[key]))
    return db


def contract(folder):
    for n, source in enumerate(('row','source','merged','revision','trash','draft','scan','import','release','history','governance','legacy')):
        store = WorkspaceStore(folder/f'guard{n}.sqlite')
        db = empty_workspace()
        d = dict(id='W08',revision=1,name='QA',input=1024,output=32,ttft=1,
                 prefix_ratio=0,conditions='',phases=['完整PD'],caseIds=['C15','C16'],source_type='USER_INPUT')
        db['workloadCatalog'] = dict(version=1,definitions=[d,dict(d, revision=2,caseIds=['C17','C18'])],disabled=[])
        item=suite()
        if source=='row':
            item['rows'][0]['workloadId']='W08'
        if source=='source':
            item['rows'][0]['source_id']='C15'
        if source=='merged':
            item['rows'][0]['evaluationTargets']=[{'case_id':'C15'}]
        if source=='revision':
            item['revisions']=[{'snapshot':{'rows':[{'case_id':'C16'}]}}]
        if source=='trash':
            db['trash']=[{'id':'DEL-1','type':'suite','payload':{'suite':{'rows':[{'case_id':'C16'}]}}}]
        if source=='draft':
            db['draft']={'suite':'Unified','selected':['C17']}
        if source=='scan':
            item['profile']['scanRequirements']={'001':{'id':'C15'}}
        if source=='import':
            db['imports']=[{'id':'IMP-1','case_id':'C16'}]
        if source=='release':
            db['baselineReleases']=[{'id':'PUB-1','rows':[{'case_id':'C16'}]}]
        if source=='history':
            db['workloadUsageHistory']=['W08']
        if source=='governance':
            db['trash']=[{'id':'DEL-2','payload':{'run':{'workloadId':'W08'}}}]
        if source=='legacy':
            item.update(standard='Core')
            item['rows'][0]['case_id']='C15'
        db['suites']=[item]
        first=store.save(0,db,admin=True,seed=True)
        rev=first['revision']
        db=first['workspace']
        def commit():
            return store.save(rev,deleted(deepcopy(db),'W08'),admin=True)
        if source=='legacy':
            assert commit()['workspace']['workloadCatalog']['deletedIds']==['W08']
            continue
        reject(commit)
        assert store.get(admin=True)==first, source
        if source=='row':
            revised=deepcopy(db)
            revised['suites']=[]
            cleared=store.save(rev,revised,admin=True)
            assert 'W08' in cleared['workspace']['workloadUsageHistory']
            reject(lambda:store.save(cleared['revision'],deleted(cleared['workspace'],'W08'),admin=True))
    for key,value in [('displayOrder',['W08']*8),('tagsById',{'W99':['x']}),
                      ('tagsById',{'W08':['Code','code']}),('tagsById',{'W08':['a'*21]}),
                      ('deletedIds',['W01']),('deletedIds',['W08'])]:
        invalid=deepcopy(db)
        invalid['workloadCatalog'][key]=value
        reject(lambda:validate_workspace(invalid))
    print('PASS server case ownership, old revisions, archived usage, draft, trash, imports, scope, invalid metadata')


def check(context, base, admin_url, store, screens):
    admin=context.new_page()
    editor=context.new_page()
    errors=[]
    for p in (admin,editor):
        p.on('pageerror',lambda e:errors.append(str(e)))
        p.set_default_timeout(5000)
        p.set_viewport_size({'width':1560,'height':940})
    def click(action,key=''):
        sel=f'[data-workload="{action}"]'+(f'[data-key="{key}"]' if key else '')
        admin.locator(sel).click()
    def shot(p,name):
        if screens and store:
            screens.mkdir(exist_ok=True,parents=True)
            p.locator('#toast').wait_for(state='hidden',timeout=5500)
            p.screenshot(path=screens/(name+'.png'))
    def tag(key,label):
        click('edit',key)
        admin.locator('#wl-tag').fill(label)
        admin.locator('#wl-tag').press('Enter')
        click('preview')
        click('back')
        click('preview')
        click('save')
        expect(admin.locator('#overlay')).not_to_have_class('overlay open')
    def export():
        with editor.expect_download() as dl:
            editor.locator('[data-action="export-cases"]').click()
        return Path(dl.value.path()).read_bytes()
    open_admin(admin,admin_url)
    saved=save_load(admin,length=8192,ttft=3,name='QA 8K',phases=('纯P','纯D'))
    old=admin.evaluate('JSON.stringify(DB.workloadCatalog.definitions)')
    tag('W08','基础长度场景；前缀复用场景;基础长度场景')
    assert admin.evaluate("workloadTags('W08')")==['基础长度场景','前缀复用场景']
    tag('W01','基础长度场景')
    tag('W07','前缀复用场景')
    assert admin.evaluate('JSON.stringify(DB.workloadCatalog.definitions)')==old
    assert admin.evaluate('longestDefaults().revision')==0
    click('copy','W08')
    assert admin.locator('#wl-chips button').count()==2
    admin.locator('[data-tag-remove="1"]').click()
    admin.locator('#wl-tag').fill("QA Coding")
    click('preview');click('save')
    assert admin.evaluate("workloadTags('W09')")==['基础长度场景','QA Coding']
    admin.locator('[data-wl-filter=tag][data-value="QA Coding"]').click()
    assert admin.locator('[data-wl-id]').count()==1
    click('order')
    assert admin.locator('[data-wl-item]').count()==9
    admin.locator('[data-wl-item="W08"] [data-wl-move=top]').click()
    admin.keyboard.press('Escape')
    assert admin.evaluate('displayWorkloads()[0]["基础负载ID"]')=='W01'
    admin.locator('[data-wl-filter=reset]').click()
    editor.goto(base+'/?view=cases')
    before=export()
    click('order')
    handle=admin.locator('[data-wl-item="W08"] .wl-handle')
    handle.scroll_into_view_if_needed()
    start=handle.bounding_box()
    end=admin.locator('[data-wl-item="W01"] .wl-handle').bounding_box()
    admin.mouse.move(start['x']+8,start['y']+9)
    admin.mouse.down()
    admin.mouse.move(end['x']+5,end['y']+2,steps=15)
    admin.mouse.up()
    assert admin.locator('[data-wl-item]').first.get_attribute('data-wl-item')=='W08'
    shot(admin,'01-管理员拖动调序')
    with context.expect_page() as popup:
        click('order-view')
    preview=popup.value
    preview.wait_for_load_state()
    expect(preview.locator('[data-load-id]').first).to_have_attribute('data-load-id','W08')
    preview.close()
    editor.reload()
    expect(editor.locator('[data-load-id]').first).to_have_attribute('data-load-id','W08')
    assert editor.locator('#case-points tbody tr td:first-child').all_inner_texts()[:5]==saved['caseIds']
    menu=column_filter(editor,'#case-points','workloadId')
    assert menu.locator('.t108-options label').first.inner_text().startswith('W08')
    editor.keyboard.press('Escape')
    assert export()==before
    shot(editor,'02-公网标准用例库')
    menu=column_filter(editor,'#load-directory','workloadTags')
    menu.get_by_role('checkbox',name='前缀复用场景',exact=True).check()
    apply_filter(menu)
    assert editor.locator('[data-load-id]:visible').count()==2
    menu=column_filter(editor,'#load-directory','seq')
    menu.get_by_role('searchbox').fill('8K/1K')
    menu.get_by_role('checkbox',name='8K / 1K',exact=True).check()
    apply_filter(menu)
    assert editor.locator('[data-load-id]:visible').count()==1
    editor.locator('[data-action=workload-filter][data-key=W08]').first.click()
    assert editor.locator('#case-points tbody tr:visible td:first-child').all_inner_texts()==saved['caseIds']
    go(editor,'design')
    source='[data-scroll-key=standard-source]'
    assert editor.locator('[data-v6c=source]').first.get_attribute('data-key')==saved['caseIds'][0]
    assert editor.evaluate('W.selected')==[]
    choose_cases(editor,'C03','C11')
    previous=editor.evaluate('JSON.stringify(W)')
    menu=column_filter(editor,source,'workloadTags')
    for label in ('基础长度场景','前缀复用场景'):
        menu.get_by_role('checkbox',name=label,exact=True).check()
    apply_filter(menu)
    assert editor.locator('[data-v6c=source]:visible').count()==20
    menu=column_filter(editor,source,'workloadTags')
    menu.get_by_label('多标签匹配方式').select_option('all')
    apply_filter(menu)
    assert editor.locator('[data-v6c=source]:visible').count()==5
    assert editor.evaluate('JSON.stringify(W)')==previous
    wizard(editor,'pick-all')
    assert set(editor.evaluate('W.selected'))=={'C03','C11',*saved['caseIds']}
    shot(editor,'03-Step01多标签筛选')
    wizard(editor,'pick-none')
    assert set(editor.evaluate('W.selected'))=={'C03','C11'}
    menu=column_filter(editor,source,'phase')
    menu.get_by_role('checkbox',name='完整PD',exact=True).check()
    apply_filter(menu)
    menu=column_filter(editor,source,'标准用例')
    menu.get_by_role('checkbox',name='C15',exact=True).check()
    apply_filter(menu)
    assert editor.locator('[data-v6c=source]:visible').count()==1
    wizard(editor,'pick-all')
    assert editor.evaluate('W.selected')==['C03','C11','C15']
    wizard(editor,'pick-none')
    assert editor.evaluate('W.selected')==['C03','C11']
    editor.locator('[data-t108-clear]').first.click()
    menu=column_filter(editor,source,'workloadId')
    menu.get_by_role('searchbox').fill('W02')
    menu.locator('.t108-options input[type=checkbox]').check()
    apply_filter(menu)
    assert editor.locator('[data-v6c=source]:visible').count()==5
    editor.locator('[data-wl-only]').check()
    assert editor.locator('[data-v6c=source]:visible').count()==1
    editor.locator('[data-wl-only]').uncheck()
    editor.locator('[data-t108-clear]').first.click()
    admin.reload()
    assert admin.locator('[data-wl-id]').first.get_attribute('data-wl-id')=='W08'
    for action in ('disable','enable'):
        admin.once('dialog',lambda d:d.accept())
        click(action,'W08')
        editor.reload()
        go(editor,'cases')
        assert editor.locator('[data-load-id]').first.get_attribute('data-load-id')==('W01' if action=='disable' else 'W08')
    print('PASS tags, W07, drag/cancel, public directory, step 01, enable position, selected IDs and CSV equality')
    frozen=frozen_catalog_suites(editor,saved['caseIds'][:1],[8192],'fixed',workloads=['W08'])
    admin.reload()
    click('protection','W08')
    assert frozen[0]['id'] in admin.locator('#drawerbody').inner_text()
    shot(admin,'04-引用保护')
    admin.keyboard.press('Escape')
    tag('W08','额外分类')
    assert admin.evaluate('JSON.parse(JSON.stringify(DB.suites))')==frozen
    click('delete','W09')
    admin.keyboard.press('Escape')
    assert admin.evaluate("!!catalogCase('C17')")
    click('delete','W09')
    if store:
        snap=store.get(admin=True)
        for role in ('public','publisher'):
            user=store.get(admin=False,publisher=role=='publisher')
            user['workspace']['workloadCatalog']['tagsById']['W08']=['未授权']
            reject(lambda:store.save(user['revision'],user['workspace'],publisher=role=='publisher'))
        assert store.get(admin=True)==snap
        other=deepcopy(snap['workspace'])
        other['workloadCatalog']['disabled'].append('W09')
        store.save(snap['revision'],other,admin=True)
        reject(lambda:store.save(snap['revision'],deleted(snap['workspace'],'W09'),admin=True),WorkspaceConflict)
        click('delete-confirm','W09')
        assert not store.get(admin=True)['workspace']['workloadCatalog'].get('deletedIds')
        admin.reload()
        click('delete','W09')
    click('delete-confirm','W09')
    admin.reload()
    assert not admin.locator('[data-wl-id=W09]').count()
    assert admin.evaluate("workloadCatalog().deletedIds.includes('W09') && !!catalogCase('C17')")
    assert admin.evaluate("""()=>{
        wlValidateRestore(DB);
        const bad=clone(DB);
        bad.workloadCatalog.deletedIds=[];
        try{wlValidateRestore(bad);return false}catch(e){return e.message.includes('保护记录')}
    }""")
    if store:
        snap=store.get(admin=True)
        bypass=deepcopy(snap['workspace'])
        bypass['workloadCatalog']['deletedIds']=[]
        reject(lambda:store.save(snap['revision'],bypass,admin=True))
        assert store.get(admin=True)==snap
    new=save_load(admin,length=4096,ttft=2,name='QA 4K')
    assert new['id']=='W10' and new['caseIds']==['C19','C20'], (new,admin.locator('#toast').inner_text())
    assert admin.evaluate("displayWorkloads().at(-1)['基础负载ID']")=='W10'
    editor.reload()
    go(editor,'design')
    editor.evaluate("""()=>{W=defaultDraft();W.selected=['C03','C17'];saveDraft();render()}""")
    editor.reload()
    go(editor,'design')
    expect(editor.locator('[data-v6=remove-invalid-loads]')).to_be_visible()
    wizard(editor,'next')
    assert editor.evaluate('W.step===1 && W.selected.includes("C17")')
    wizard(editor,'remove-invalid-loads')
    assert editor.evaluate('W.selected')==['C03']
    if store:
        snap=store.get(admin=True)
        state=deepcopy(snap['workspace'])
        state['suites'].append(suite('TS-999999'))
        state['suites'][-1]['rows'][0].update(case_id='C17',workloadId='W09')
        reject(lambda:store.save(snap['revision'],state,admin=True))
        assert store.get(admin=True)==snap
    admin.reload()
    admin.once('dialog',lambda d:d.accept())
    click('disable','W08')
    editor.goto(base+'/?view=suites')
    parent=next(s for s in frozen if s['route']=='ASCEND_NATIVE')
    wizard(editor,'clone-suite',parent['id'])
    confirm=editor.locator('#overlay.open #drawerfoot [data-v6=commit-plan]')
    if confirm.is_visible():
        confirm.click()
    assert editor.evaluate('W.step===5 && wlInvalidCases().length===0')
    inherited=editor.evaluate('W.rows')
    wizard(editor,'jump',4)
    wizard(editor,'regen')
    assert '停用' in editor.locator('#toast').inner_text()
    assert editor.evaluate('W.rows')==inherited
    editor.locator('[data-v6c=path][data-key=MA_SERVICE]').check()
    wizard(editor,'next')
    assert editor.evaluate('W.step===5 && W.paths.includes("MA_SERVICE")')
    assert editor.evaluate('W.rows')==inherited
    wizard(editor,'next')
    wizard(editor,'next')
    wizard(editor,'create-suite')
    assert editor.evaluate('W.generated.length')==2,editor.locator('#toast').inner_text()
    if store:
        snap=store.get(admin=True)
        state=deepcopy(snap['workspace'])
        copy=next(s for s in state['suites'] if s.get('copyOf')==parent['id'])
        copy['rows'][0]['data_num']+=1
        reject(lambda:store.save(snap['revision'],state,admin=True))
        assert store.get(admin=True)==snap
    assert not errors,errors
    print('PASS disabled load copy preserves frozen rows and path changes, explicit rebuild and altered rows refused')
    print('PASS frozen suites, delete protection, conflict, rollback, tombstones and monotonic IDs')


if __name__=='__main__':
    ap=argparse.ArgumentParser()
    ap.add_argument('--screens',type=Path)
    ap.add_argument('--mode',choices=['offline','shared','both'],default='both')
    args=ap.parse_args()
    with TemporaryDirectory() as tmp, sync_playwright() as pw:
        root=Path(tmp)
        contract(root)
        with pw.chromium.launch(executable_path=os.environ.get('PLAYWRIGHT_CHROMIUM_EXECUTABLE')) as browser:
            store=WorkspaceStore(root/'shared.sqlite')
            def server(**options):
                return make_server('127.0.0.1',0,make_app(store,ROOT/'dist',**options),handler_class=QuietWSGI)
            if args.mode!='offline':
                with running(server()) as base, running(server(admin=True,normal_url=base+'/index.html')) as local:
                    with browser.new_context() as ctx:
                        check(ctx,base,local,store,args.screens)
            if args.mode!='shared':
                files=ThreadingHTTPServer(('127.0.0.1',0),partial(QuietFiles,directory=str(ROOT/'dist')))
                with running(files) as base,browser.new_context() as ctx:
                    check(ctx,base,base,None,args.screens)
