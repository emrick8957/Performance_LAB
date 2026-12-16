"""Isolated controlled-table and permission tests. No user workspace or published fixtures."""
import os
from pathlib import Path
from functools import partial
from http.server import ThreadingHTTPServer

from playwright.sync_api import sync_playwright
from test_pa_browser import fixture, ROOT, STORAGE, json, running, QuietFiles


def verify(page):
    page.locator('#pa-summary table').wait_for()
    assert page.locator('#pa-groups-v2 th').count() == 12
    assert page.locator('#pa-groups-v2 th').evaluate_all('els=>els.slice(0,3).map(e=>e.dataset.k)') == ['check','model','input']
    assert page.evaluate("""() => {
      const seed=paCache.points[0];
      window.setProjection=rows=>{
        paGrid.reset();paState.chosen.clear();paState.reps.clear();
        paCache.points=rows.map((r,i)=>({...seed,id:'point'+i,runId:'run'+i,...r}));
        paRefreshGroups();
        if(paActive.length)throw Error('unexpected default selection');
      };
      const run=DB.results[0], key='total_req';
      const raw={...run,raw:{[key]:run.values[key]+1}};
      return paActualConflict(raw,key,run.values[key])&&paActualConflict(run,key,run.values[key]+1);
    }""")
    page.evaluate("""()=>setProjection(Array.from({length:560},(_,i)=>({
      version:'1.'+(560-i),input:1024*(i%2+1),n:100,c:10
    })))""")
    assert page.locator('[data-check]').count() == 560
    page.click('[data-pa=all]')
    assert page.evaluate('paRows().length') == 560
    page.click('[data-sort=version]')
    assert page.locator('#pa-groups-v2 tbody tr:nth-child(2) td[data-k=version]').inner_text() == '1.2'
    page.click('[data-pa-column=input]')
    page.fill('#pag-lo','2048')
    page.click('#pag-apply')
    assert page.evaluate('[paActive.length,paState.chosen.size]') == [280,560]
    page.click('#pag-master')
    assert page.evaluate('[paActive.length,paState.chosen.size]') == [0,280]
    page.click('#pag-clear')
    assert page.evaluate('paActive.length') == 280
    page.click('[data-pa=none]')
    assert not page.evaluate('paState.chosen.size')
    print('PASS 560 / full matched selection, hidden intent, raw Token filtering, natural sort')
    page.evaluate("""()=>setProjection([
      {n:15,c:6,g:0},{n:25,c:10,g:0},{n:151,c:60,g:0},
      {g:null},{g:'不适用',phase:'纯D',prefix:'不适用'},{g:0,n:null},
      {g:null,load:{prefixCount:{status:'conflict'}}}
    ])""")
    assert page.evaluate('paAll.length') == 6
    page.click('[data-pa=multiOnly]')
    page.click('[data-pa-column=nc]')
    page.fill('#pag-lo','1/0')
    page.click('#pag-apply')
    assert page.locator('#pag-msg').inner_text()
    page.fill('#pag-lo','2.500')
    page.fill('#pag-hi','10/4')
    page.click('#pag-apply')
    assert page.locator('[data-check]').count() == 1
    assert page.evaluate('paRows().length') == 2
    page.click('#pag-clear')
    page.click('[data-pa-column=g]')
    assert set(page.locator('#pag-options input').evaluate_all('xs=>xs.map(e=>e.dataset.opt)')) == {'待核','不适用','冲突','0'}
    page.uncheck('#pag-checkopts')
    page.check('[data-opt="不适用"]')
    page.click('#pag-apply')
    assert page.locator('[data-check]').count() == 1
    page.click('#pag-clear')
    page.select_option('[data-pa=axis]','input')
    page.evaluate("""()=>setProjection([{n:40,c:10,input:1024},{n:100,c:10,input:2048}])""")
    page.click('[data-pa=multiOnly]')
    assert page.evaluate('paAll.length===1 && paAll[0].label.includes("变化（4、10）")')
    page.click('[data-pa-column=nc]')
    page.uncheck('[data-opt="10/1"]')
    page.fill('#pag-lo','5')
    page.click('#pag-apply')
    assert page.locator('[data-check]').count() == 0
    page.click('#pag-clear')
    assert page.evaluate('paRows().length') == 2
    print('PASS exact fractional ranges, same member, unknown, conflict, pure D and 0')
    page.select_option('[data-pa=axis]','c')
    page.evaluate("""()=>setProjection([{c:10,n:100},{c:10,n:100},{c:20,n:200}])""")
    page.click('[data-pa=multiOnly]')
    assert page.evaluate('!paActive[0].levels[0].rep')
    page.select_option('[data-pa-rep]',index=2)
    assert page.evaluate('paActive[0].levels[0].rep.id') == 'point1'
    page.evaluate('paCache.points.reverse();paRefreshGroups()')
    assert page.evaluate('paActive[0].levels[0].rep.id') == 'point1'
    assert 'PA-ALG' not in page.locator('.pa-workbench').inner_html()
    page.evaluate("""()=>{const previous=paCache;paRegroup(false);
      if(previous!==paCache||!paState.reps.size)throw Error('lost selection');
      paState.source='invalid';paRegroup(false);}""")
    assert page.evaluate('paState.source==="baseline"&&!paState.reps.size')
    page.evaluate("""()=>{window.origCaps=paCapabilities;
      window.origCollect=paCollect;
      paCollect=s=>s==='trajectory'?[{...paCacheSeed,id:'test-trajectory',source:s,scanGroup:'qa'}]:origCollect(s);
      window.paCacheSeed=paCache.points[0];}""")
    page.select_option('[data-pa=source]','trajectory')
    assert page.evaluate('!paActive.length')
    page.click('[data-pa=all]')
    assert page.evaluate('paRows()[0].source')=='trajectory'
    page.click('[data-pa-column=g]')
    page.evaluate("""()=>{paCapabilities=()=>({plans:false,export:false,trajectory:false});paExport('summary')}""")
    assert page.evaluate("""paCache.source==='baseline'&&paPlans.length===0&&
      !document.querySelector('.pa-source,[data-pa-export],#pag-pop:not([hidden])')&&
      !paCache.points.some(p=>p.file||p.fingerprint||p.frozenLoad||p.approval||p.source!=='baseline')""")
    page.evaluate("paState.source='trajectory';paRegroup(false)")
    assert page.evaluate("paCache.source==='baseline'&&paState.source==='baseline'")
    page.evaluate("paCapabilities=origCaps;paCollect=origCollect;render()")
    assert page.locator('[data-pa=source] option').count() == 2
    print('PASS duplicate level selection, reverse input, hot capability downgrade, illegal source and recovery')


if __name__ == '__main__':
    with running(ThreadingHTTPServer(('127.0.0.1',0),partial(QuietFiles,directory=str(ROOT/'dist')))) as base, sync_playwright() as api:
        browser=api.chromium.launch(executable_path=os.environ.get('PLAYWRIGHT_CHROMIUM_EXECUTABLE'))
        ctx=browser.new_context(viewport={'width':1440,'height':980})
        ctx.add_init_script('localStorage.setItem('+json.dumps(STORAGE)+','+json.dumps(json.dumps(fixture()))+');')
        p=ctx.new_page()
        errors=[]
        p.on('pageerror',lambda e:errors.append(str(e)))
        p.set_default_timeout(12000)
        p.goto(base+'/index.html?view=performanceAnalysis')
        verify(p)
        assert not errors,errors
        browser.close()
