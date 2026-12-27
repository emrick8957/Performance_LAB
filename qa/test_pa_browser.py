"""Exercise the built PA route with an isolated, deliberately constructed LAB workspace."""
import csv
import io
import json
import os
from functools import partial
from http.server import ThreadingHTTPServer
from pathlib import Path
from time import perf_counter

from playwright.sync_api import sync_playwright
from test_baseline_query_fields import STORAGE, fixture_pair
from test_workload_catalog import QuietFiles, running

ROOT=Path(__file__).resolve().parents[1]

def fixture():
    data=dict(version=6,seq=0,suites=[],results=[],imports=[],draft=None,trash=[],audit=[])
    for number,(level,rate,ttft) in enumerate([(10,1,100),(20,1.55,151),(30,1.8,160),(30,2.0,180)]):
        suite,run=fixture_pair('PA-QA-'+str(number),0)
        suite['profile'].update(weights='qa-weights',parallel='qa-tp2',tokenizer='qa')
        suite['rows'][0].update(dataset_type='normal',prefix_ratio=0,dp=1,prefix_test=False,enable_think=False,
                                seed=0,repeat=1,concurrency=level,data_num=level*10)
        run.update(published=True,values={**run['values'],'max_concurrency':level,'total_req':level*10,'qps':rate,'ttft_p90':ttft,
                   'tpot_p90':8,'total_tps':level*9,'e2e_tps_per_card':level*2})
        run['metricProvenance']={key:{'type':'原始导入','field':key} for key in run['values']}
        data['suites'].append(suite);data['results'].append(run)
    return data

def check_rule_updates(page):
    # Same axes, second interval page, two QPS panels. A threshold moves a
    # candidate in all 90 groups without replacing series or measured dots.
    result = page.evaluate("""() => {
        const seed=paSnapshot().points[0];
        paCache.points=Array.from({length:360},(_,i)=>{
          const j=i%4, c=10*(j+1);
          return {...seed,id:'rule-'+i,runId:'rule-'+i,model:'QA-'+Math.floor(i/4),c,n:c*10,
            qps:[1,1.55,1.8,1.88][j],ttft90:[100,151,180,270][j],tpot90:2};
        });
        paState=paInitial();
        paState.metrics[3]='qps';
        paRefreshGroups();
        paGrid.batch('multiOnly');
        paState.intervalPage=1;
        paState.plots.highlight=paActive[1].group.key;
        paState.plots.views.forEach(view=>Object.assign(view,{x:200,offset:.4}));
        paRenderResults();
        const all=s=>Array.from(document.querySelectorAll(s));
        const retained=all('#pa-plots svg,[data-pa-dot],[data-pa-series="qps"],#pa-summary tr,#pa-intervals tr');
        const pan=all('.pa-pan').map(el=>el.scrollLeft);
        const observer=new MutationObserver(()=>{});
        observer.observe($('content'),{childList:true,subtree:true});
        function setRule(k,v){
          const input=document.querySelector('[data-pa="'+k+'"]');
          input.focus();
          input.value=v;
          input.dispatchEvent(new Event('input',{bubbles:true}));
          if(document.activeElement!==input)throw Error('rule focus lost');
        }
        setRule('gain',50);
        setRule('delay',51);
        const added=observer.takeRecords().flatMap(r=>[...r.addedNodes])
          .reduce((n,el)=>n+(el.nodeType===1?1+el.querySelectorAll('*').length:0),0);
        observer.disconnect();
        const output=()=>['pa-summary','pa-rule-summary','pa-insights','pa-intervals','pa-plans','pa-plots']
          .map(id=>$(id)?.innerHTML);
        const current=output(), bands=all('[data-pa-band]');
        const kept=retained.every(e=>e.isConnected)&&all('.pa-pan').every((e,i)=>e.scrollLeft===pan[i]);
        const moved=bands.length===180 && bands.every(el=>el.dataset.paBand==='qps'&&el.textContent.includes('20～30'));
        $('pa-insights').replaceChildren();
        paRegroup(false);
        paRenderResults();
        const fresh=output();
        return {groups:paActive.length,kept,moved,added,different:current.map((s,i)=>s===fresh[i]?null:i).filter(i=>i!==null)};
    }""")
    assert result['groups']==90 and result['kept'] and result['moved'], result
    assert result['added']<=77 and not result['different'], result
    print('PASS threshold updates match a fresh render',result,flush=True)


def main():
    with running(ThreadingHTTPServer(('127.0.0.1',0),partial(QuietFiles,directory=str(ROOT/'dist')))) as base, sync_playwright() as pw:
        br=pw.chromium.launch(executable_path=os.environ.get('PLAYWRIGHT_CHROMIUM_EXECUTABLE'))
        ctx=br.new_context(accept_downloads=True,viewport={'width':1440,'height':1000})
        state=json.dumps(fixture(),ensure_ascii=False)
        ctx.add_init_script('if(!localStorage.getItem('+json.dumps(STORAGE)+'))localStorage.setItem('+json.dumps(STORAGE)+','+json.dumps(state)+');')
        p=ctx.new_page();errors=[];p.on('pageerror',lambda exc:errors.append(str(exc)));p.set_default_timeout(6000)
        p.goto(base+'/index.html?view=history')
        initialized=p.evaluate('localStorage.getItem(STORAGE)')
        p.locator('[data-view=performanceAnalysis]').click()
        p.locator('#pa-summary table').wait_for()
        scope_check=p.evaluate("""()=>{const calc=(key,raw)=>paScope({values:{[key]:1},raw,
          metricProvenance:{[key]:{field:M8[key].header}}},M8[key],'完整PD');
          const per='e2e_tps_per_card',by=type=>calc(per,{[per+'_denominator_type']:type});
          return ['unknown','待核','未指定','未核验'].every(v=>calc('qps',{qps_scope:v})===null) &&
            calc(per,{})===by('总卡') && by('总卡')!==by('P卡')}""")
        assert scope_check
        assert p.evaluate('!paActive.length && !paState.chosen.size && !paPlans.length')
        p.click('[data-pa=multiOnly]')
        assert p.evaluate('S.view')=='performanceAnalysis'
        assert p.evaluate('paActive[0].levels.length')==3,p.evaluate('paAll.map(g=>g.issues)')
        assert p.evaluate('paActive[0].yieldAt.y')==20
        assert '收益递减' in p.locator('#pa-intervals').text_content()
        assert p.locator('.pa-chart').count()==4 and p.locator('.pa-advanced').get_attribute('open') is None
        p.locator('#pa-intervals').locator('..').locator('summary').click()
        gain=p.locator('[data-pa=gain]');gain.fill('50')
        assert p.evaluate('!paActive[0].yieldAt && document.activeElement.dataset.pa==="gain"')
        counts=p.locator('#pa-plot-count').inner_text()
        assert '2 个档位已选分析记录 / 1 待选' in counts and '4 实测' in counts,counts
        select=p.locator('[data-pa-rep]').first;select.select_option(index=1)
        assert '3 个档位已选分析记录 / 0 待选' in p.locator('#pa-plot-count').inner_text()
        assert p.evaluate('paActive[0].yieldAt.y')==30
        gain.fill('60');assert p.evaluate('paActive[0].yieldAt.y')==20
        assert p.locator('#pa-intervals').is_visible()
        dot=p.locator('[data-pa-dot]').first;dot.focus();dot.press('Enter');assert p.locator('#overlay.open').is_visible()
        p.keyboard.press('Escape');assert dot.evaluate('e=>document.activeElement===e')
        p.locator('[data-pa=table]').click();assert p.locator('#pa-plots table').is_visible()
        assert p.locator('#pa-plots th').first.inner_text()=='工况'
        assert p.locator('#pa-plots tbody tr td:first-child').first.inner_text()
        p.locator('[data-pa=chart]').click()
        for width in (1440,1280,980,420,390):
            p.set_viewport_size({'width':width,'height':900})
            assert p.evaluate('document.documentElement.scrollWidth<=innerWidth'),width
        p.set_viewport_size({'width':1440,'height':900})
        for name in ('summary','intervals','raw','plans'):
            if name=='raw':p.locator('#pa-raw-title').click()
            if name=='plans':
                plan=p.locator('[data-pa-plan]:enabled').first
                plan.check()
                chosen=p.evaluate('[...paState.checks]')
                for value in ('50','60'):
                    gain.fill(value)
                    assert plan.is_checked() and p.evaluate('[...paState.checks]')==chosen
                    assert p.locator('[data-pa-export=plans]').is_enabled()
            with p.expect_download() as dl:p.locator('[data-pa-export='+name+']').click()
            raw=dl.value.path().read_bytes();assert raw.startswith(b'\xef\xbb\xbf')
            rows=list(csv.DictReader(io.StringIO(raw.decode('utf-8-sig'))))
            assert rows and all(r['算法']=='PA-ALG-3' and r['收益阈值']=='60' for r in rows)
        menu=p.locator('.pa-menu').first;menu.locator('summary').click();menu.locator('input').first.check()
        assert menu.get_attribute('open') is not None
        p.keyboard.press('Escape');assert menu.get_attribute('open') is None
        p.locator('[data-pa=none]').click();assert p.evaluate('paActive.length')==0
        p.locator('[data-pa=reset]').click();p.select_option('[data-pa=axis]','input')
        assert gain.is_disabled()
        p.select_option('[data-pa=slo]','off',force=True)
        assert '参考边界' not in p.locator('#pa-summary').inner_text()
        p.go_back();assert p.evaluate('S.view')=='history'
        p.go_forward();assert p.evaluate('S.view')=='performanceAnalysis'
        assert p.evaluate('localStorage.getItem(STORAGE)')==initialized
        # Exercise full algorithm and rendered controls with a larger QA-only in-memory read projection.
        ms=p.evaluate("""()=>{const seed=paSnapshot().points[0];paCache.points=Array.from({length:360},(_,i)=>({...seed,
          id:'qa-large-'+i,runId:'qa-large-'+i,model:'QA-'+Math.floor(i/120),c:i%120+1,n:(i%120+1)*10,qps:1+i%120,
          ttft90:10+i%120,tpot90:2}));paState.chosen.clear();const t=performance.now();paRefreshGroups();paGrid.batch('multiOnly');
          return {draw:performance.now()-t,count:paActive.reduce((n,a)=>n+a.levels.length,0),nodes:document.querySelectorAll('.pa-workbench *').length};}""")
        assert ms['count']==360,ms
        timings=[]
        for v in ['48','50','55','60','65']*4:
            start=perf_counter();gain.fill(v);p.evaluate('()=>new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve)))')
            timings.append(round(1000*(perf_counter()-start)))
        assert len(timings)==20 and ms['count']==360
        print('PA browser benchmark',ms,'input-to-frame wall ms',timings,flush=True)
        check_rule_updates(p)
        assert not errors,errors
        ctx.close();br.close()

if __name__=='__main__':main()
