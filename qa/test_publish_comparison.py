"""Exercise the publish drawer against isolated offline and shared workspaces."""
from contextlib import ExitStack
from copy import deepcopy
from functools import partial
from http.server import ThreadingHTTPServer
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory

from playwright.sync_api import sync_playwright

from shared_store import WorkspaceStore, empty_workspace
from test_baseline_governance import EVIDENCE, fixture_suite, fixture_run, scan_fixture
from test_baseline_query_fields import publish
from test_v1093_config import actual_service, new_context
from test_workload_catalog import QuietFiles, running

ROOT = Path(__file__).resolve().parents[1]
STORAGE = 'performance-lab-v06-20261205'
TABLE = '#drawerbody .bg-compare'


def fixture():
    state = empty_workspace()
    for batch in ('OLD', 'NEW'):
        suite = fixture_suite(batch)
        suite.update(standard='Unified', created='2026-12-01T00:00:00Z')
        state['suites'].append(suite)
        template = suite['rows'].pop()
        for c in (32, 48, 64, 80):
            row = dict(template, name=f'case-{c}', concurrency=c, data_num=c*10)
            suite['rows'].append(row)
            run = fixture_run(f'{batch}-{c}', suite, name=row['name'], configVersion='1.0',
                              file=f'QA-{batch}.xlsx', slo='P90超限' if batch=='NEW' else '仅记录性能',
                              values={'qps':2.0, 'ttft_p90':5000, 'tpot_p90':22})
            state['results'].append(run)
    by_id = {r['id']:r for r in state['results']}
    by_id['NEW-32']['values'].update(qps=2.1, ttft_p90=4950, tpot_p90=22)
    by_id['NEW-48']['values'].update(qps=1.98, ttft_p90=4900, tpot_p90=23.1)
    for c in (32,80):
        state['results'].append(dict(by_id[f'NEW-{c}'], id=f'ALT-{c}', identity=f'alt-{c}', externalRun=f'alt-{c}',
                                     values={'qps':1.8, 'ttft_p90':4500, 'tpot_p90':21}))
    return state


def select(page, identity):
    page.locator(f'{TABLE} input[type=radio][value="{identity}"]').check()


def verify_drawer(page):
    assert page.locator('#drawerbody .t108-bar, #drawerbody [data-t108-filter]').count() == 0
    assert page.locator(f'{TABLE} tbody').count() == 2
    assert page.locator(f'{TABLE} .bg-option').count() == 4
    assert page.locator(f'{TABLE} input:checked[value=""]').count() == 2
    assert page.locator('#bg-confirm').is_disabled()
    assert page.locator('.bg-replace:visible').count() == 0
    assert '保留 2 条' in page.locator('#bg-status').inner_text()
    assert page.locator('#bg-locate').is_hidden()
    values = page.locator(f'{TABLE} .bg-delta').evaluate_all(
        'els=>els.map(el=>[el.textContent.trim(),el.className.split(" ").pop()])')
    assert values == [['+0.1000+5.00%','bg-better'], ['−50.0−1.00%','bg-better'], ['持平','bg-delta'],
                      ['−0.0200−1.00%','bg-worse'], ['−100.0−2.00%','bg-better'],
                      ['+1.1+5.00%','bg-worse']], values
    for width in [320,390,710,711,780,960,1440]:
        page.set_viewport_size({'width':width,'height':810})
        assert page.evaluate("""() => ['#drawerbody','.drawerfoot','.bg-compare', '.bg-compare table']
            .every(s=>{const e=document.querySelector(s);return e.scrollWidth<=e.clientWidth+1})"""), width
    page.locator('[data-bg-details]').first.click()
    details = page.locator('#bg-details-0').inner_text()
    assert 'QA-NEW.xlsx' in details and 'QA-OLD.xlsx' in details and 'BL-' in details
    page.locator('[data-bg-details]').first.click()
    assert page.locator('#bg-confirm').is_disabled()
    page.locator(f'{TABLE} tbody').first.locator('[data-bg-metric="qps"]').last.click()
    assert page.locator('.bg-replace:visible').count() == 1
    assert page.locator('#bg-confirm').is_disabled()
    reason = page.locator('[data-bg-reason="0"]')
    reason.fill('   ')
    assert page.locator('#bg-confirm').is_disabled()
    reason.fill('测试替换')
    assert page.locator('#bg-confirm').is_enabled()
    assert '替换 1 条 · 保留 1 条' in page.locator('#bg-status').inner_text()
    locate_exceeded(page,['NEW-32'])
    page.locator('input[name=bg-0][value=""]').check()
    assert page.locator('#bg-confirm').is_disabled() and not reason.is_visible()
    assert page.locator('#bg-locate').is_hidden()


def locate_exceeded(page, ids):
    button = page.locator('#bg-locate')
    assert button.is_visible() and f'P90 超限 {len(ids)} 条' in button.inner_text()
    before = page.evaluate('baselineSelection()')
    for identity in [*ids,ids[0]]:
        button.click()
        assert page.evaluate('document.activeElement.value') == identity
        assert page.evaluate('document.activeElement.checked')
        assert page.evaluate('baselineSelection()') == before


def shared(browser, stack, folder):
    db = folder/'compare.sqlite'
    store = WorkspaceStore(db)
    store.save(0,fixture(),admin=True,seed=True)
    publish(store,'publish',['OLD-32','OLD-48'])
    before = store.get(admin=True)
    original = before['workspace']
    releases = {r['runId']:r for r in original['baselineGovernance']['active']}
    errors, commits = [], []
    with actual_service(folder,db) as (public,local,_,_):
        ctx = new_context(stack,browser,errors)
        page = ctx.new_page()
        page.on('request',lambda r:commits.append(r.post_data_json)
                if r.url.endswith('/api/baselines') and r.post_data_json['action']=='commit' else None)
        page.goto(local+'/?view=results')
        page.locator('button[data-v6=open-suite][data-key=NEW]').first.click()
        page.locator('[data-lc-select="ALT-32"]').check()
        for identity in ('NEW-32','NEW-48'):
            page.locator(f'[data-v6c=result][data-key="{identity}"]').check()
        page.locator('#content [data-v6=publish]').first.click()
        verify_drawer(page)
        assert page.locator('[data-lc-select="ALT-32"]').is_checked()
        page.locator('#drawerfoot [data-v6=close6]').click()
        assert not commits and store.get(admin=True) == before
        page.locator('#content [data-v6=publish]').last.click()
        select(page,'NEW-32')
        assert page.locator('[data-bg-reason="0"]').input_value() == ''
        page.locator('[data-bg-reason="0"]').fill('复测确认')
        page.locator('#bg-confirm').click()
        page.wait_for_selector('#overlay.open',state='hidden')
        assert len(commits)==1 and commits[0]['runIds']==['NEW-32','NEW-48'], commits
        assert commits[0]['revision']==before['revision'] and commits[0]['requestId']
        assert commits[0]['choices']==[dict(runId='NEW-32',reason='复测确认',reviewApproved=False,
                reviewEvidence='',expectedReleaseId=releases['OLD-32']['releaseId'])]
        after = store.get(admin=True)
        assert after['revision']==before['revision']+1
        saved = after['workspace']
        entries = {r['runId']:r for r in saved['baselineGovernance']['active']}
        assert set(entries)=={'NEW-32','OLD-48'} and entries['OLD-48']==releases['OLD-48']
        events = saved['baselineGovernance']['events']
        assert events[:-1]==original['baselineGovernance']['events']
        assert events[-1]['previousRunId']=='OLD-32' and events[-1]['reason']=='复测确认'
        assert saved['suites']==original['suites'] and saved['imports']==original['imports']
        # The new representative can only gain the established publication fields.
        runs = deepcopy(saved['results'])
        for r in runs:
            if r['id']=='NEW-32':
                for field in ('published','publishedAt','releaseId','publicationKind'):
                    r.pop(field)
        assert runs==original['results']

        page.evaluate("doPublish(['NEW-48'])")
        select(page,'NEW-48')
        page.locator('[data-bg-reason="0"]').fill('过期提交')
        publish(store,'publish',['NEW-48'])
        newer = store.get(admin=True)
        page.locator('#bg-confirm').click()
        # lcFresh intercepts stale actions before the commit handler can run.
        assert store.get(admin=True)==newer and len(commits)==1
        assert '共享工作区已更新' in page.locator('#toast').text_content()
        viewer = ctx.new_page()
        viewer.goto(public+'/?view=results')
        viewer.evaluate("doPublish(['ALT-32'])")
        assert not viewer.locator(TABLE).count() and store.get(admin=True)==newer
        # Publish OLD-32 again, then replace it. A Run keeps its first ID in shared storage.
        repeat = publish(store,'publish',['OLD-32'])['receipt']['publications'][0]
        current = publish(store,'publish',['NEW-32'])['receipt']['publications'][0]
        page.reload()
        page.evaluate("doPublish(['OLD-32','ALT-32'])")
        page.locator('[data-bg-details]').click()
        prior, historical, unused = page.locator('.bg-details dd').all_text_contents()
        assert '当前发布编号 '+current in prior
        assert '历史发布编号' in historical and current not in historical
        for release in (releases['OLD-32']['releaseId'],repeat):
            assert historical.count(release)==1
        assert '发布编号' not in unused
        assert page.locator('#bg-confirm').is_disabled()
        assert not errors,errors
    print('PASS shared selection and cancellation, one replacement, original records, conflict and public boundary')


def offline(browser, stack):
    server = ThreadingHTTPServer(('127.0.0.1',0),partial(QuietFiles,directory=str(ROOT/'dist')))
    origin = stack.enter_context(running(server))
    state = fixture()
    errors = []
    ctx = new_context(stack,browser,errors)
    page = ctx.new_page()
    page.add_init_script(f'localStorage.setItem("{STORAGE}",{json.dumps(json.dumps(state))})')
    page.goto(origin+'/index.html')
    page.evaluate("doPublish(['NEW-32','NEW-48'])")
    locate_exceeded(page,['NEW-32','NEW-48'])
    page.locator('#drawerfoot [data-v6=close6]').click()
    page.evaluate("doPublish(['OLD-32','OLD-48'])")
    assert not page.locator(TABLE).count()
    assert page.locator('#drawerbody .checkline input:checked').count()==2
    page.locator('#bg-confirm').click()
    page.wait_for_function("()=>DB.baselineGovernance?.active.length===2")
    snapshot = page.evaluate("()=>[localStorage.getItem(STORAGE),localStorage.getItem(BASELINE_STORAGE)]")
    page.evaluate("doPublish(['NEW-32','ALT-32','NEW-48','NEW-64','NEW-80','ALT-80','OLD-32'])")
    assert '1 条暂不可选' in page.locator('#drawerhead').inner_text()
    assert '当前代表' in page.locator('#drawerbody').inner_text()
    assert page.locator(f'{TABLE} input:checked').evaluate_all('els=>els.map(e=>e.value)')==['','','NEW-64']
    locate_exceeded(page,['NEW-64'])
    assert page.locator('#bg-confirm').is_disabled()
    assert not page.locator(f'{TABLE} tbody').nth(2).locator('.bg-delta').count()
    # Both candidates must be compared to the current representative, never to each other.
    assert page.locator(f'{TABLE} tbody').first.locator('[data-bg-metric=qps] .bg-rate').all_text_contents()==['+5.00%','−10.00%']
    select(page,'ALT-80')
    assert page.locator('#bg-confirm').is_enabled()
    select(page,'NEW-32')
    reason = page.locator('[data-bg-reason="0"]')
    reason.fill('第一个候选')
    select(page,'ALT-32')
    assert reason.input_value()=='' and page.locator('#bg-confirm').is_disabled()
    reason.fill('第二个候选')
    select(page,'NEW-32')
    assert reason.input_value()=='第一个候选'
    assert '新增 2 条 · 替换 1 条 · 保留 1 条' in page.locator('#bg-status').inner_text()
    locate_exceeded(page,['NEW-32','NEW-64','ALT-80'])
    assert snapshot == page.evaluate("()=>[localStorage.getItem(STORAGE),localStorage.getItem(BASELINE_STORAGE)]")
    page.locator('#bg-confirm').click()
    page.wait_for_function("()=>DB.baselineGovernance.active.length===4")
    assert page.evaluate("()=>localStorage.getItem(STORAGE)")==snapshot[0]
    active = page.evaluate("()=>baselineReadOffline()")
    assert {v['runId'] for v in active['active']}=={'NEW-32','OLD-48','NEW-64','ALT-80'}
    assert len(active['events'])==5 and active['events'][2]['reason']=='第一个候选'
    assert page.evaluate("()=>DB.results.length")==len(state['results'])
    page.evaluate("doPublish(['OLD-32'])")
    page.locator('[data-bg-details]').click()
    assert active['events'][0]['releaseId'] in page.locator('.bg-details dd').last.inner_text()
    assert not errors,errors
    print('PASS offline first publish, blocked, multi-candidate drafts, mixed changes, original storage')


def metric_edges(browser, stack):
    state = empty_workspace()
    old, new = [], []
    for kind, phase, output in [('D','纯D',64),('P','纯P',64),('ONE','完整PD',1),('ZERO','完整PD',64)]:
        for previous in (True,False):
            name = ('OLD-' if previous else 'NEW-')+kind
            (old if previous else new).append(name)
            suite = fixture_suite(name)
            suite.update(standard='Unified',created='2026-12-01T00:00:00Z')
            suite['rows'][0].update(phase=phase,output_len=output,ttft=4 if previous else 6)
            values = dict(qps=0 if previous else 2,ttft_p90=5000,tpot_p90=19)
            if kind=='ZERO' and not previous:
                values.update(ttft_p90=None,tpot_p90=-1)
            state['suites'].append(suite)
            state['results'].append(fixture_run(name,suite,configVersion='1.0',values=values,
                                                file='<b>QA</b>.xlsx'))
    server = ThreadingHTTPServer(('127.0.0.1',0),partial(QuietFiles,directory=str(ROOT/'dist')))
    origin = stack.enter_context(running(server))
    errors = []
    page = new_context(stack,browser,errors).new_page()
    page.add_init_script(f'localStorage.setItem("{STORAGE}",{json.dumps(json.dumps(state))})')
    page.goto(origin+'/index.html')
    page.evaluate("ids=>doPublish(ids)",old)
    page.locator('#bg-confirm').click()
    page.wait_for_function("()=>DB.baselineGovernance?.active.length===4")
    page.evaluate("ids=>doPublish(ids)",new)
    rows = page.locator(f'{TABLE} tbody')
    assert rows.count()==4
    for index,key in [(0,'ttft_p90'),(1,'tpot_p90'),(2,'tpot_p90')]:
        cells = rows.nth(index).locator(f'[data-bg-metric={key}]')
        assert [s.strip() for s in cells.all_text_contents()]==['不适用','不适用']
    zero = rows.last
    assert not zero.locator('.bg-rate').count()
    assert zero.locator('[data-bg-metric=qps] .bg-delta').inner_text().strip()=='+2.0000'
    assert zero.locator('[data-bg-metric=ttft_p90]').last.inner_text()=='—'
    assert zero.locator('[data-bg-metric=tpot_p90]').last.inner_text()=='值无效'
    assert 'TTFT 目标' in zero.locator('.bg-subhead').inner_text()
    zero.locator('[data-bg-details]').click()
    assert '<b>QA</b>.xlsx' in zero.locator('.bg-details').inner_text()
    assert not zero.locator('.bg-details b').count()
    assert not errors,errors
    print('PASS applicability, missing, invalid, zero, target differences and escaped sources')


def slo_loads(browser,stack,folder):
    state = empty_workspace()
    for name,axis,concurrency,rate in [
        ('R1','request_rate',64,13),('R2','request_rate',64,19),
        ('C1','concurrency',64,0),('C2','concurrency',96,0),
        ('C3','concurrency',64,0),('C4','concurrency',None,None)]:
        suite, runs = scan_fixture(name,64,True)
        suite.update(standard='Unified',created='2026-12-01T00:00:00Z')
        run = runs[0]
        run['baselineBinding']['externalScanStrategy'] = dict(axis=axis,value=64 if axis=='request_rate' else 0)
        run['values'].update(total_req=640,max_concurrency=concurrency,request_rate=rate)
        state['suites'].append(suite)
        state['results'].append(run)
    db = folder/'loads.sqlite'
    store = WorkspaceStore(db)
    store.save(0,state,admin=True,seed=True)
    publish(store,'publish',['R1-external','C1-external'])
    before = store.get(admin=True)
    errors = []
    with actual_service(folder,db,name='loads') as (_,local,_,_):
        page = new_context(stack,browser,errors).new_page()
        page.goto(local+'/?view=results')
        page.evaluate("doPublish(['R2-external','C2-external'])")
        rate, concurrency = page.locator(f'{TABLE} tbody').all()
        assert '实测负载不同（发送速率）' in rate.inner_text()
        assert '实测负载不同（最大并发）' in concurrency.inner_text()
        for group, values in [(rate,[(64,13),(64,19)]),(concurrency,[(64,0),(96,0)])]:
            loads = group.locator('.bg-load').all_inner_texts()
            assert len(loads)==2
            for text,(c,r) in zip(loads,values):
                assert '请求数 640' in text and f'最大并发 {c}' in text and f'发送速率 {r} req/s' in text
        page.locator('#drawerfoot [data-v6=close6]').click()
        page.evaluate("doPublish(['C3-external','C4-external'])")
        text = page.locator(TABLE).inner_text()
        assert '实测负载不同' not in text and '部分实测负载未登记' in text
        assert '发送速率 未登记' in text and '最大并发 未登记' in text
        assert store.get(admin=True)==before and not errors, errors
    print('PASS SLO load levels, zero and missing values, history IDs and selected P90 navigation')


def review_gate(browser,stack,folder):
    db = folder/'review.sqlite'
    store = WorkspaceStore(db)
    a, runs = scan_fixture('VERIFIED',64)
    b, external = scan_fixture('EXTERNAL',96,True)
    for suite in (a,b):
        suite.update(standard='Unified',created='2026-12-01T00:00:00Z')
    state = empty_workspace()
    state.update(suites=[a,b],results=runs+external)
    store.save(0,state,admin=True,seed=True)
    publish(store,'final',[runs[1]['id']],evidence=EVIDENCE)
    before = store.get(admin=True)
    errors = []
    with actual_service(folder,db,name='review') as (_,local,admin,_):
        ctx = new_context(stack,browser,errors)
        for url,authorized in [(local+'/index.html',False),(admin+'/admin.html',True)]:
            page = ctx.new_page()
            page.goto(url)
            page.evaluate("id=>doPublish([id])",external[0]['id'])
            assert 'Goodput' in page.locator(TABLE).inner_text()
            assert '固定 SLO' in page.locator(TABLE).inner_text()
            select(page,external[0]['id'])
            page.locator('[data-bg-reason]').fill('专项复核')
            assert page.locator('#bg-confirm').is_disabled()
            page.locator('[data-bg-approval]').check()
            assert page.locator('#bg-confirm').is_disabled()
            page.locator('[data-bg-evidence]').fill('QA 证据')
            assert page.locator('#bg-confirm').is_enabled()==authorized
            assert store.get(admin=True)==before
            if authorized:
                page.locator('#bg-confirm').click()
                page.wait_for_selector('#overlay.open',state='hidden')
        saved = store.get(admin=True)['workspace']
        assert saved['baselineGovernance']['active'][0]['kind']=='existing'
        assert saved['results'][1]['finalBaseline']==before['workspace']['results'][1]['finalBaseline']
        assert not errors,errors
    print('PASS SLO certificate, administrator review and original evidence')


def run():
    with TemporaryDirectory() as temp, ExitStack() as stack:
        pw = stack.enter_context(sync_playwright())
        browser = stack.enter_context(pw.chromium.launch(executable_path=os.getenv('PLAYWRIGHT_CHROMIUM_EXECUTABLE')))
        offline(browser,stack)
        metric_edges(browser,stack)
        review_gate(browser,stack,Path(temp))
        shared(browser,stack,Path(temp))
        slo_loads(browser,stack,Path(temp))


if __name__=='__main__':
    run()
