"""Browser acceptance for the workload library, simplified wizard and frozen Run detail."""
from copy import deepcopy
from functools import partial
from http.server import ThreadingHTTPServer
import json
import os
from pathlib import Path
import argparse

from playwright.sync_api import expect, sync_playwright
from shared_store import empty_workspace
from test_baseline_query_fields import fixture_pair, STORAGE
from test_workload_catalog import ROOT, QuietFiles, go, open_admin, running, save_load, wizard, column_filter, apply_filter


def records():
    db = empty_workspace()
    suite, run = fixture_pair("RUN-QA-01", 0, total=960, rate=0)
    suite["profile"].update(model="DeepSeek-V4-Flash", device="Atlas 800I A3")
    row = suite["rows"][0]
    row.update(input_len=131072, output_len=1024, prefix_ratio=0, concurrency=96, ecid="EC-QA-001")
    run.update(published=True, rowIndex=1, importId="IMP-QA-01", note="QA 已归档")
    run["values"].update(actual_input=131155.0484, actual_output=1024, max_concurrency=96,
                         system_concurrency=54, actual_cache_rate=.78, qps=9.5, ttft_avg=2450)
    suite["revisions"] = [{"snapshot": deepcopy(suite)}]
    suite["version"] = "1.1"
    suite["rows"][0].update(input_len=2048, concurrency=4)
    db['suites'].append(suite)
    db['results'].append(run)
    return db


def capture(page, out, name):
    if out:
        page.screenshot(path=out/(name+".png"))


def check_details(page, base, out):
    page.goto(base+"/?view=history")
    page.locator('[data-b7="detail"][data-key="RUN-QA-01"]').first.click()
    expect(page.locator('#drawerbody .run-comparison')).to_contain_text('冻结配置 V1.0')
    rows = page.locator('.run-comparison tbody tr').all_inner_texts()
    assert len(rows) == 7
    assert rows[0].split('\t')[1:] == ['131,072','131,155.0484','+0.06%'], rows[0]
    assert rows[1].endswith('一致')
    assert rows[2].endswith('0\t—\t—') and rows[3].endswith('0\t—\t—')
    assert rows[4].endswith('0\t0\t一致')
    assert rows[5].endswith('960\t960\t一致') and rows[6].endswith('96\t96\t一致')
    assert not page.locator('#drawerbody details[open]').count()
    capture(page, out, '01-Run-计划与实测')
    page.keyboard.press("Escape")
    for view in ('versions','hardware'):
        page.goto(base+'/?view='+view)
        assert page.evaluate('S.view')=='versions'
        page.select_option('[data-b7sel="report"][data-k="reportMetric"]','ttft')
        first=page.locator('.rc-row').first
        first.hover()
        expect(page.locator('.b7-point-tooltip')).to_have_count(0)
        first.click()
        assert page.locator('.run-comparison tbody tr').all_inner_texts() == rows
        page.keyboard.press('Escape')
        expect(first).to_be_focused()
    assert page.evaluate("""()=>{
      const s=DB.suites[0],r=DB.results[0], snap=s.revisions[0].snapshot;
      const fp=configFingerprint105(snap), match=runPlan(s,{...r,configFingerprint:fp});
      if(match.row?.concurrency!==96)return false;
      const bad=[{configVersion:null},{configVersion:'9.9'},{configFingerprint:'CFG-bad'},
        {caseId:'C99'},{raw:{suite_id:'other'}},{raw:{config_version:'1.1'}},
        {baselineBinding:{...snap.rows[0],data_num:123}}];
      if(bad.some(delta=>runPlan(s,{...r,...delta}).row))return false;
      const render=(record,phase)=>{
        const el=document.createElement('div');
        el.innerHTML=runComparison(match,record,phase);
        return [...el.querySelectorAll('tbody tr')].map(tr=>[...tr.cells].map(c=>c.textContent));
      };
      const alt=render({...r,values:{...r.values,request_rate:1.5},
        raw:{actual_prefix_ratio:0.9,prefix_num:2}},'完整PD');
      if(alt[2][2]!=='0.9'||alt[3][3]!=='+2'||alt[4][3]!=='+1.5')return false;
      const d=render({...r,raw:{request_rate:1,'请求速率':2}},'纯D');
      return d[2][1]==='不适用'&&d[4][2]==='待核'&&d[4][3]==='—';
    }"""
    )
    print("PASS version, fingerprint, ambiguous sources, zero, no QPS/cache substitution, three read paths")


def check_catalog(page, admin, base, out):
    open_admin(admin,base)
    save_load(admin,length=4096,ttft=3,name='问答场景')
    load=save_load(admin,length=2048,ttft=5,name='问答场景',edit='W08')
    assert load['revision']==2
    page.goto(base+'/?view=cases')
    assert 'R3-E' not in page.locator('#content').inner_text()
    directory=page.locator('#load-directory')
    assert directory.evaluate('el=>el.scrollHeight>el.clientHeight && el.clientHeight<240')
    capture(page,out,'02-标准用例库')
    loads='#load-directory'
    menu=column_filter(page,loads,'名称')
    menu.get_by_label('包含关键词').fill('问答')
    apply_filter(menu)
    assert page.locator('[data-load-id]:visible').count()==1
    page.locator('.load-directory [data-t108-clear]').click()
    for query in ('2K/1K','2048/1024'):
        menu=column_filter(page,loads,'seq')
        menu.get_by_role('searchbox').fill(query)
        menu.get_by_role('checkbox',name='2K / 1K',exact=True).check()
        apply_filter(menu)
        assert page.locator('[data-load-id]:visible').count()==1
        page.locator('.load-directory [data-t108-clear]').click()
    menu=column_filter(page,loads,'名称')
    menu.get_by_label('包含关键词').fill('not-found')
    apply_filter(menu)
    expect(directory.locator('.t108-empty')).to_be_visible()
    page.locator('.load-directory [data-t108-clear]').click()
    page.locator('button[data-action="workload-filter"][data-key="W08"]').first.click()
    assert page.locator('#case-points tbody tr:visible td:first-child').all_inner_texts()==load['caseIds']
    page.locator('#case-points [data-t108-clear]').click()
    page.locator('[data-load-toggle]').click()
    page.reload()
    expect(directory).to_be_hidden()
    page.locator('[data-load-toggle]').click()
    expect(directory).to_be_visible()
    expect(page.locator('#load-directory .t108-table')).to_be_visible()
    print("PASS searchable compact catalog, exact W08 association, persisted fold and revision history")


def check_design(p,out):
    go(p,'design')
    wizard(p,'new-draft')
    assert p.evaluate('W.selected')==[]
    expect(p.locator('[data-v6=next]')).to_be_disabled()
    assert not p.locator('#content .eyebrow,[data-v6=pick-replay],[data-v6=pick-p0]').count()
    assert '修订' not in p.locator('[data-scroll-key="standard-source"]').inner_text()
    capture(p,out,'03-Step01-用例选择')
    for key in ('C03','D01','D09'):
        if key!='C03':
            go(p,'design')
            wizard(p,'new-draft')
            p.locator('#drawerfoot [data-v6=commit-plan]').click()
        wizard(p,'pick-none')
        p.locator(f'[data-v6c="source"][data-key="{key}"]').check()
        wizard(p,'next')
        wizard(p,'next')
        assert p.evaluate('W.step')==3
        if key=='C03':
            assert not p.locator('#w-dMechanism').count()
        elif key=='D01':
            assert not p.locator('#w-maxSequenceKVConfirmed').count()
            p.select_option('#w-dMechanism','D-SYN-KV')
            capture(p,out,'04-Step03-纯D')
        else:
            assert p.locator('#w-maxSequenceKVConfirmed').count()==1
            assert not p.locator('#w-dMechanism option[value="D-SYN-KV"]').count()
            return
        wizard(p,'next')
        assert p.evaluate('W.step')==4
        assert not p.locator('#w-nativeUrl,#w-nativeCredential,#w-maUrl,#w-maCredential,#w-cacheMethod,#w-dMechanism').count()
        assert p.locator('[data-v6c="path"]').count()==2
        if key=='C03':
            capture(p,out,'05-Step04-测试策略')
        wizard(p,'next')
        assert p.evaluate('W.step')==5
        if key=='D01':
            assert p.evaluate('W.dMechanism')=='D-SYN-KV'
        assert p.evaluate("""()=>W.paths.every(route=>{
          const s={id:'QA',version:'1.0',rows:W.rows,profile:profileFromDraft(),route};
          const profile=profileExport(s);
          return !profile.infer_url&&!profile.credential_env_ref&&profile.decode_mechanism===W.dMechanism&&
            confFor(s).trim().split('\\n').every(line=>line.split(',').length===14);
        })""")


def main(out):
    if out:
        out.mkdir(parents=True,exist_ok=True)
    server=ThreadingHTTPServer(('127.0.0.1',0),partial(QuietFiles,directory=str(ROOT/'dist')))
    with running(server) as base, sync_playwright() as pw, pw.chromium.launch(
            executable_path=os.environ.get('PLAYWRIGHT_CHROMIUM_EXECUTABLE')) as browser:
        ctx=browser.new_context(viewport={'width':1440,'height':960})
        ctx.add_init_script(f"""if(location.origin==={json.dumps(base)}&&!localStorage.getItem({json.dumps(STORAGE)}))
            localStorage.setItem({json.dumps(STORAGE)},{json.dumps(json.dumps(records()))})""")
        page,admin=ctx.new_page(),ctx.new_page()
        errors=[]
        for tab in (page,admin):
            tab.on('pageerror',lambda e: errors.append(str(e)))
            tab.on('dialog',lambda d:d.accept())
            tab.set_default_timeout(10000)
        check_details(page,base,out)
        check_catalog(page,admin,base,out)
        check_design(page,out)
        assert not errors,errors
        print("PASS wizard cleanup, ordinary pure D vs W07, 14 column CONF and old metadata keys")


if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('--screens',type=Path)
    main(parser.parse_args().screens)
