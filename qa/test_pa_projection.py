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
                assert not store.writes
                ctx.close()
            finally:
                server.shutdown();server.server_close()
        browser.close()
    print('PASS PA source scope, read-only actions and revision invalidation for three roles')

if __name__=='__main__':main()
