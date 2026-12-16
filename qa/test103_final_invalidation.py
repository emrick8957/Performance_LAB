from pathlib import Path
from playwright.sync_api import sync_playwright
from test_workload_catalog import choose_cases
import json,zipfile,csv,io,os
root=Path(__file__).resolve().parents[1];out=root/'qa/output/v103';out.mkdir(parents=True,exist_ok=True)
exe=os.getenv('PLAYWRIGHT_CHROMIUM_EXECUTABLE') or ('/usr/bin/chromium' if Path('/usr/bin/chromium').exists() else None)
with sync_playwright() as pw:
 b=pw.chromium.launch(executable_path=exe,headless=True,args=['--no-sandbox']);ctx=b.new_context(viewport={'width':1680,'height':1000},accept_downloads=True);p=ctx.new_page();errs=[];p.on('pageerror',lambda e:errs.append(str(e)));p.evaluate('''()=>{let d=new Map();Object.defineProperty(window,'localStorage',{configurable:true,value:{getItem(k){return d.get(k)??null},setItem(k,v){d.set(k,String(v))},removeItem(k){d.delete(k)}}})}''');p.set_content((root/'dist/index.html').read_text(encoding='utf-8'));p.set_default_timeout(5000)
 def nav(v):p.locator(f'.nav[data-view="{v}"]').click()
 def btn(a):return p.locator(f'#content button[data-v6="{a}"]').first
 def hit(a):btn(a).click()
 def scope(k):p.locator(f'button[data-b7="scope"][data-key="{k}"]').click()
 def get(expr):return p.evaluate(expr)
 def fill(key,v):
  loc=p.locator('#w-'+key);loc.fill(str(v));loc.press('Tab')
 def generate():
  assert get('W.step')==5
  hit('next');assert get('W.step')==6
  hit('next');assert get('W.step')==7
  hit('create-suite');assert get('W.generated.length')>0
  ss=get('W.generated.map(suiteOf)');hit('next');assert get('W.step')==8;return ss
 def open_suite(s):
  nav('results');p.locator(f'#content button[data-v6="open-suite"][data-key="{s["id"]}"]').first.click()
 def imp(rows,filename):
  p.locator('#result-file').set_input_files({'name':filename,'mimeType':'application/json','buffer':json.dumps(rows,ensure_ascii=False).encode()});p.wait_for_timeout(100);assert not btn('commit-import').is_disabled(),p.locator('#content').inner_text()[-3000:];hit('commit-import')
 def pub():
  hit('publish');p.locator('button[data-v6="publish-now"]').click()
 def fixture(s,c,run,tp=18,tt=3500,qps=3.0,missing=False):
  r={'runtime_name':c['name'],'case_id':c['case_id'],'run_id':run,'route':s['route'],'actual_input':c['input_len'],'actual_output':c['output_len'],'total_req':c['data_num'],'max_concurrency':c['concurrency'],'request_rate':c['request_rate'],'ttft_p90_ms':tt,'tpot_p90_ms':tp,'ttft_avg_ms':tt*.9,'tpot_avg_ms':tp*.9,'qps':qps,'output_tps':qps*c['output_len'],'success_rate':1,'joint_slo_rate':.95,'actual_cache_rate':.42,'e2e':c['data_num']/qps}
  if missing:r.pop('joint_slo_rate')
  return r
 assert get('PL07.visibleCount')==0 and get('PL07.historyCount')==626
 assert get('PL10.levels({min:16,max:130,step:16},"concurrency")')==[16,32,48,64,80,96,112,128,130]
 assert get('PL10.levels({min:.5,max:1.6,step:.5},"request_rate")')==[.5,1,1.5,1.6]
 nav('design');choose_cases(p,'C03','C11');hit('next');hit('next');p.locator('#w-product_combination').select_option('双机灵衢');hit('next');p.locator('button[data-v6="choose-mode"][data-key="slo"]').click()
 assert get('scanCount()')==16, get('scanCount()');assert get('W.searchStep')==16
 p.locator('.scan-config').scroll_into_view_if_needed();p.screenshot(path=str(out/'V1.0.3_摸高策略.png'))
 # per-case suggestion override and restore; invalid step rejected
 p.locator('button[data-v6="scan-recommend"][data-key="C03"]').click();assert get('scanCfg("C03")')=={'min':32,'max':128,'step':8};assert get('scanCount()')==21
 p.locator('button[data-v6="scan-reset"][data-key="C03"]').click();assert get('scanCount()')==16
 fill('searchStep',0);hit('next');assert get('W.step')==4
 fill('searchStep',16);hit('next');assert get('W.step')==5
 rows=get('W.rows');assert len(rows)==16 and len(set(r['name'] for r in rows))==16
 assert [r['concurrency'] for r in rows if r['case_id']=='C03']==list(range(16,129,16));assert all(r['data_num']==max(500,10*r['concurrency']) for r in rows)
 assert len(set(r['seed'] for r in rows if r['case_id']=='C03'))==1
 p.screenshot(path=str(out/'V1.0.3_生成摸高用例.png'))
 ss=generate();assert len(ss)==2 and all(len(s['rows'])==16 for s in ss);native=next(s for s in ss if s['route']=='ASCEND_NATIVE');ma=next(s for s in ss if s['route']=='MA_SERVICE')
 assert len(get('PL10.groups'))==4
 for s in ss:
  with p.expect_download() as d:p.locator(f'button[data-v6="export-package"][data-key="{s["id"]}"]').click()
  dest=out/(s['route']+'_V1.0.3_摸高配置包示例.zip');d.value.save_as(dest)
  with zipfile.ZipFile(dest) as z:
   assert not z.testzip();pol=json.loads(z.read('slo_policy.json'));mp=list(csv.DictReader(io.StringIO(z.read('case_mapping.csv').decode('utf-8-sig'))));assert len(mp)==16 and len(set(r['search_group_id'] for r in mp))==2 and pol['search']['method']=='preset_grid' and pol['search']['dynamic_executor']==False;assert all(len(l.split(','))==14 for l in z.read('tests.conf').decode().splitlines() if l and not l.startswith('#'))
 print('PASS: default grid, bound validation, override, 16 rows/path, group IDs and 14-column CONF',flush=True)
 # Upload isolated QA-only C03 points; C11 remains untested. Goodput candidate at C=80.
 open_suite(native);assert get('scanGroupList(suiteOf(selectedSuite)).length')==2
 with p.expect_download() as d:hit('result-template-xlsx')
 d.value.save_as(out/'V1.0.3_摸高回填模板示例.xlsx')
 with p.expect_download() as d:hit('result-template')
 d.value.save_as(out/'V1.0.3_摸高回填模板示例.csv');hdr=list(csv.reader(io.StringIO((out/'V1.0.3_摸高回填模板示例.csv').read_text(encoding='utf-8-sig'))))[0];assert len(hdr)==53 and '公共前缀比例(0-1)' in hdr and '目标缓存条件(%)' not in hdr and '摸高组ID' in hdr
 rs=[]
 for c in native['rows']:
  if c['case_id']!='C03':continue
  n=c['concurrency'];rs.append(fixture(native,c,'QA-EXP-'+str(n),tp=12+n*.09 if n<=80 else 25,tt=3500 if n<=80 else 5000,qps=n*.04))
 imp(rs,'QA_ONLY_SCAN.json');assert get('DB.results.length')==8
 assert btn('publish').is_disabled();p.locator('button[data-lc="save-process"]').click();assert get('DB.results.every(r=>!r.published)');nav('history');assert get('PL07.visibleCount')==0 and get('PL07.historyCount')==626;assert p.locator('button[data-b7="scope"]').count()==0;assert get('visibleHistory9("process").length===0&&visibleHistory9("all").length===0')
 open_suite(native);p.locator('button[data-v6="scan-tab"][data-key="analysis"]').click();assert '摸高组' in p.locator('#content').inner_text();key=get('scanGroupSelected');a=get('scanAnalysis(scanGroupSelected)');assert a['best']['level']==80 and not a['best']['ready'];assert btn('scan-confirm').is_disabled()
 p.locator('#scan-metric').select_option('tpot_p90');p.screenshot(path=str(out/'V1.0.3_摸高轨迹_验收模拟.png'));assert p.locator('svg.scan-chart').count()==1
 print('PASS: process saved only; trajectory, candidate 80, final blocked without repeats',flush=True)
 # Refine 80-96 step4, skip already tested endpoints.
 hit('scan-refine');assert get('W.step')==5 and [r['concurrency'] for r in get('W.rows')]==[84,88,92]
 rfs=generate();rf=rfs[0];assert get('groupFor(suiteOf(W.generated[0]),suiteOf(W.generated[0]).rows[0])')==key
 open_suite(rf);rr=[fixture(rf,c,'QA-REF-'+str(c['concurrency']),tp=19.5 if c['concurrency']==84 else 24,tt=3800 if c['concurrency']==84 else 4200,qps=c['concurrency']*.04) for c in rf['rows']];imp(rr,'QA_ONLY_REFINE.json');assert btn('publish').is_disabled();p.locator('button[data-lc="save-process"]').click();p.locator('button[data-v6="scan-tab"][data-key="analysis"]').click();assert get('scanAnalysis(scanGroupSelected).best.level')==84
 hit('scan-retest');assert get('W.rows.length')==1 and get('W.rows[0].concurrency')==84 and get('W.rows[0].repeat')==3
 cf=generate()[0];open_suite(cf);assert get('groupFor(suiteOf(selectedSuite),suiteOf(selectedSuite).rows[0])')==key
 c=cf['rows'][0];rs=[fixture(cf,c,'QA-CONF-'+str(i),tp=19.2+i*.1,tt=3650+i*10,qps=3.36+i*.01) for i in range(3)];imp(rs,'QA_ONLY_CONFIRM.json');p.locator('button[data-v6="scan-tab"][data-key="analysis"]').click();assert not btn('scan-confirm').is_disabled(),get('scanAnalysis(scanGroupSelected).best')
 hit('scan-confirm');p.locator('#drawerfoot button[data-v6="scan-confirm-now"]').click();assert get('PL10.baselineReleases.length')==0
 for k in ['env','steady','cache','goodput']:p.locator('#scan-ev-'+k).check()
 p.locator('#scan-evidence-note').fill('QA_ONLY 模拟数据，仅验证确认门禁，不进入交付')
 p.locator('#drawerfoot button[data-v6="scan-confirm-now"]').click();assert get('PL10.baselineReleases.length')==1;assert get('DB.results.filter(r=>r.finalBaseline?.active).length')==1
 p.screenshot(path=str(out/'V1.0.3_最终基线_验收模拟.png'))
 nav('history');assert get('PL07.visibleCount')==1;assert get('v7rows()[0].dataType')=='最终基线';assert get('v7rows()[0].goodput')>0
 p.locator('button[data-v6="scan-open"]').click();assert get('scanGroupSelected')==key
 nav('history');assert get('PL07.visibleCount')==1 and get('PL07.historyCount')==627;assert get('DB.results.length')==14 and get('DB.results.filter(r=>r.published).length')==1;assert get('visibleHistory9("process").length===1&&visibleHistory9("history").length===1&&visibleHistory9("all").length===1');assert get('v7rows()[0].dataType')=='最终基线';assert p.locator('button[data-b7="scope"]').count()==0
 (out/'QA_ONLY_final_workspace.json').write_text(get('JSON.stringify(DB)'),encoding='utf-8')
 print('PASS: refine/retest linked group, explicit evidence gate, one final representative, 13 retained non-baseline Run, one published baseline, no duplicate',flush=True)
 # Admin deletes confirmed representative publication; no automatic next-best elevation; restore only process.
 a=ctx.new_page();a.on('pageerror',lambda e:errs.append(str(e)));raw=p.evaluate('localStorage.getItem(STORAGE)');a.evaluate('''raw=>{let d=new Map([['performance-lab-v06-20261205',raw]]);Object.defineProperty(window,'localStorage',{configurable:true,value:{getItem(k){return d.get(k)??null},setItem(k,v){d.set(k,String(v))},removeItem(k){d.delete(k)}}})}''',raw);a.set_content((root/'dist/admin.html').read_text(encoding='utf-8'));a.set_default_timeout(5000);rid=a.evaluate('DB.results.find(r=>r.finalBaseline?.active).id');count=a.evaluate('DB.results.length');a.locator(f'button[data-lc="deletepub"][data-key="{rid}"]').click();a.locator('#lc-reason').fill('QA_ONLY 删除最终基线');a.locator('button[data-lc="confirm-lc"]').click();assert a.evaluate('DB.results.length')==count and a.evaluate('DB.results.filter(r=>r.finalBaseline?.active).length')==0
 a.locator('button[data-lc="admin-tab"][data-key="trash"]').click();a.locator('button[data-lc="restore-trash"]').click();a.locator('#lc-reason').fill('QA_ONLY 恢复原始过程，不恢复正式资格');a.locator('button[data-lc="confirm-lc"]').click();assert a.evaluate('DB.results.filter(r=>r.finalBaseline?.active).length')==0 and a.evaluate(f'DB.results.find(r=>r.id==="{rid}").publicationKind')=='process';assert a.evaluate('!DB.results.find(r=>r.id==="'+rid+'").published&&lcAdminData().length===0&&PL07.visibleCount===0');print('PASS E06: final deletion invalidates confirmation, no automatic replacement, restore only process',flush=True);a.close()
 # Rate axis generation, ensure no mixed C/R search; test missing evidence and nonmonotonic data.
 nav('design');hit('new-draft');choose_cases(p,'C03','C11');hit('next');hit('next');hit('next');p.locator('button[data-v6="choose-mode"][data-key="slo"]').click();p.locator('#w-searchAxis').select_option('request_rate');fill('searchRateMax',1.6);fill('scanRateCap',64);hit('next');assert get('W.rows.length')==8 and all(r['concurrency']==64 and r['request_rate'] in [.5,1,1.5,1.6] for r in get('W.rows'));assert all(r['data_num']>=500 for r in get('W.rows'))
 print('PASS: rate grid including upper endpoint, fixed cap and sample size',flush=True)
 assert not errs,errs
 fresh=b.new_context().new_page();fresh.set_content((root/'dist/index.html').read_text(encoding='utf-8'));assert fresh.evaluate('PL07.visibleCount')==0 and fresh.evaluate('PL07.sourceCount')==626 and fresh.evaluate('PL06.results.length')==0
 print('PASS: clean release, no synthetic results, page errors=0',flush=True);b.close()
