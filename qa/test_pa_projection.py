"""PA read-only scope and revision invalidation through the normal shared routes."""
import json
import os
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from threading import Thread
from wsgiref.simple_server import make_server, WSGIRequestHandler
from playwright.sync_api import sync_playwright
from serve_shared import make_app
from shared_store import snapshot
from test_pa_browser import fixture, ROOT

class ReadSource:
    def __init__(self):
        self.state=fixture()
        self.revision=1
        self.writes=[]
    def get(self, admin=False, publisher=False, comparison=False):
        return snapshot(self.revision,deepcopy(self.state),admin,publisher)
    def put(self,*args,**kwargs):
        self.writes.append('put')
        raise AssertionError('PA changed the workspace')

class Quiet(WSGIRequestHandler):
    def log_message(self,*args):pass

def mixed_fixture():
    """Fixed-load runs in two shared card pools, with and without split-role leftovers."""
    state=fixture()
    for i,(suite,run) in enumerate(zip(state['suites'],state['results'])):
        c=2**(i%2)
        suite['route']='ASCEND_NATIVE' if i<2 else 'MA_SERVICE'
        profile=suite['profile']
        profile.update(deploy='PD混部',cards=1,parallel='TP1')
        if c==1:
            for key in ('p','d','pcards','dcards'):
                del profile[key]
        suite['rows'][0].update(input_len=4096,output_len=1024,concurrency=c,data_num=4*c,prefix_num=c)
        run['values'].update(total_req=4*c,max_concurrency=c)
    return state


def check_mixed(page,store):
    original=store.state
    store.state=mixed_fixture()
    store.revision+=1
    page.reload()
    page.wait_for_selector('#pa-groups-v2 tbody tr')
    assert page.evaluate("paAll.map(g=>[g.grade,g.points.length,g.buckets.size])")==[['B',2,2]]*2, \
        page.evaluate('paAll.map(g=>g.issues)')
    assert page.evaluate("paAll.every(g=>g.variedPrefix&&!g.blockers.length&&new Set(g.points.map(p=>p.path)).size===1)")
    assert not page.locator('[data-check]:checked').count()
    assert '路径 昇腾原生' in page.locator('#pa-groups-v2').inner_text()
    assert page.locator('[data-pa-filter=deployment]').count()==1
    assert 'PD混部 · 1卡' in page.locator('[data-pa-filter=deployment]').locator('..').text_content()
    page.locator('[data-field=path] summary').click()
    page.locator('[data-pa-filter=path][value=ASCEND_NATIVE]').check()
    assert page.evaluate("paAll.length===1&&paAll[0].points.every(p=>p.path==='ASCEND_NATIVE')")
    assert '昇腾原生' in page.locator('[data-field=path] summary').inner_text()

    # The split fields do not apply, but the parallel strategy remains mandatory.
    store.state['suites'][0]['profile']['parallel']=''
    store.revision+=1
    page.reload()
    badge=page.locator('#pa-groups-v2 .grade.C').first
    badge.focus()
    bubble=page.locator('#pag-bubble')
    assert '缺少并行策略' in bubble.inner_text() and 'P 实例' not in bubble.inner_text()
    assert badge.get_attribute('aria-label')==bubble.inner_text()
    page.keyboard.press('Escape')
    assert not bubble.is_visible()
    row=badge.locator('xpath=ancestor::tr')
    for selected in (False,True):
        if selected:
            row.locator('[data-check]').check()
        row.locator('[data-pa-levels]').first.click()
        page.locator('.pa-levels [data-pa-point]').first.click()
        details=page.locator('#drawerbody').inner_text()
        assert '缺少并行策略' in details and '昇腾原生 / PD混部' in details,details
        assert '不适用（固定负载）' in details and '仅代表该次实测' not in details
        page.keyboard.press('Escape')
    store.state=original
    store.revision+=1


def main():
    store=ReadSource()
    with TemporaryDirectory() as tmp, sync_playwright() as pw:
        limits=Path(tmp)/'approved.json'
        limits.write_text(json.dumps([dict(suiteId='qa',caseId='C01',fingerprint='qa-frozen',max=80,
                                           expires='2099-01-01',approval='qa-local-approval')]),encoding='utf-8')
        browser=pw.chromium.launch(executable_path=os.environ.get('PLAYWRIGHT_CHROMIUM_EXECUTABLE'))
        for role in ('guest','lab','local'):
            with patch.dict(os.environ,{'LAB_PA_APPROVED_CAPS':str(limits)}):
                server=make_server('127.0.0.1',0,make_app(store,ROOT/'dist',publisher=role=='local'),handler_class=Quiet)
            thread=Thread(target=server.serve_forever,daemon=True);thread.start()
            try:
                ctx=browser.new_context(extra_http_headers={'X-Performance-Lab-Access':'guest'} if role=='guest' else {})
                page=ctx.new_page()
                response=page.goto('http://127.0.0.1:'+str(server.server_port)+'/index.html?view=performanceAnalysis')
                assert ('qa-local-approval' in response.text())==(role=='local')
                page.locator('#pa-summary table').wait_for()
                assert page.evaluate('paCache.points.length')==4
                assert page.evaluate('!paActive.length')
                page.locator('[data-pa-levels]').first.click()
                assert '档位' in page.locator('.pa-levels').inner_text()
                page.keyboard.press('Escape')
                page.click('[data-pa=multiOnly]')
                assert page.locator('[data-pa-column=model]').is_visible()
                assert page.is_checked('[data-pa=sync]')
                page.locator('[data-pa-zoom=x]').first.press('End')
                assert page.locator('[data-pa-zoom=x][aria-valuetext="1600%"]').count()==4
                page.locator('[data-pa-reset]').last.click()
                assert page.locator('[data-pa-zoom=x][aria-valuetext="100%"]').count()==4
                page.locator('[data-pa-key]').first.click()
                assert page.locator('[data-pa-key][aria-pressed=true]').count()==1
                assert page.locator('[data-pa=source] option').count()==(2 if role=='local' else 0)
                assert bool(page.locator('[data-pa-export]').count())==(role=='local')
                assert page.locator('.pa-source').count()==int(role=='local')
                if role!='local':
                    assert page.evaluate("!paPlans.length&&!paCollect('trajectory').length&&paCache.points.every(p=>!p.frozenLoad&&!p.file&&!p.fingerprint&&!p.approval)")
                    assert not page.locator('#pa-plans').count()
                assert page.evaluate("paCache.points.every(p=>p.status==='PUBLISHED'&&p.versionId==='1.0')")
                page.locator('#pa-intervals').locator('..').locator('summary').click()
                page.locator('[data-pa-calc=gain]').first.click()
                assert '计算公式' in page.locator('#drawerbody').inner_text()
                page.keyboard.press('Escape')
                page.locator('[data-pa=showOverall]').check()
                page.locator('[data-pa-calc=overall]').first.click()
                assert '吞吐保持率' in page.locator('#drawerhead').inner_text()
                assert bool(page.locator('[data-pa-export]').count())==(role=='local')
                page.keyboard.press('Escape')
                before=page.evaluate('paCache.stamp')
                store.revision+=1
                if role=='local':
                    page.locator('[data-pa-export=summary]').click()
                else:
                    page.evaluate("window.dispatchEvent(new Event('focus'))")
                assert page.evaluate('paCache.stamp')==before+1
                assert page.evaluate('!paActive.length && !paState.reps.size')
                check_mixed(page,store)
                assert not store.writes
                ctx.close()
            finally:
                server.shutdown();server.server_close()
        browser.close()
    print('PASS PA source scope, read-only actions and revision invalidation for three roles')

if __name__=='__main__':main()
