from pathlib import Path
from playwright.sync_api import sync_playwright
from test_workload_catalog import choose_cases
import json,os,io,openpyxl
root=Path(__file__).resolve().parents[1];out=root/'qa/output/v103';out.mkdir(parents=True,exist_ok=True)
exe=os.getenv('PLAYWRIGHT_CHROMIUM_EXECUTABLE') or ('/usr/bin/chromium' if Path('/usr/bin/chromium').is_file() else None)
key='performance-lab-v06-20261205'
with sync_playwright() as pw:
 b=pw.chromium.launch(executable_path=exe,headless=True,args=['--no-sandbox']);ctx=b.new_context(viewport={'width':1680,'height':1000},accept_downloads=True);errs=[]
 def page(entry,raw=None):
  p=ctx.new_page();p.on('pageerror',lambda e:errs.append(str(e)));p.set_default_timeout(6000)
  p.evaluate('''([key,raw])=>{let d=new Map(raw?[[key,raw]]:[]);Object.defineProperty(window,'localStorage',{configurable:true,value:{getItem(k){return d.get(k)??null},setItem(k,v){d.set(k,String(v))},removeItem(k){d.delete(k)}}})}''',[key,raw]);p.set_content((root/'dist'/entry).read_text(encoding='utf-8'));return p
 p=page('index.html');assert p.evaluate('PL102.storage');assert p.evaluate('PL07.sourceCount')==626
 def nav(v):p.locator(f'.nav[data-view="{v}"]').click()
 def hit(a):p.locator(f'#content button[data-v6="{a}"]').first.click()
 def lc(a,k=None,q=None):
  q=q or p;sel=f'button[data-lc="{a}"]'+(f'[data-key="{k}"]' if k is not None else '');q.locator(sel).first.click()
 def confirm(q=None):
  q=q or p;q.locator('#lc-reason').fill('QA_ONLY / 来源：验收模拟报告');q.locator('button[data-lc="confirm-lc"]').click()
 def sync(src,dst):
  raw=src.evaluate('(k)=>localStorage.getItem(k)',key);dst.evaluate('''([k,v])=>{localStorage.setItem(k,v);window.dispatchEvent(new StorageEvent('storage',{key:k,newValue:v}))}''',[key,raw]);return raw
 def open_suite(s):nav('results');p.locator(f'#content button[data-v6="open-suite"][data-key="{s}"]').first.click()
 def imp(rows,name='QA_ONLY.json',valid=True):
  p.locator('#result-file').set_input_files({'name':name,'mimeType':'application/json','buffer':json.dumps(rows,ensure_ascii=False).encode()});p.wait_for_function('importStage!==null');x=p.evaluate('importStage.preview');assert any(r['valid'] for r in x)==valid,x
  if valid:hit('commit-import')
  else:hit('cancel-import')
 def pub():hit('publish');p.locator('button[data-v6="publish-now"]').click()
 nav('design');choose_cases(p,'C03','C11');hit('next');hit('next');p.locator('#w-product_combination').select_option('双机灵衢');hit('next');p.locator('button[data-v6="choose-mode"][data-key="slo"]').click();hit('next');hit('next');hit('next');hit('create-suite');ss=p.evaluate('W.generated.map(suiteOf)');hit('next');native=next(s for s in ss if s['route']=='ASCEND_NATIVE');ma=next(s for s in ss if s['route']=='MA_SERVICE');sid=native['id'];assert len(native['rows'])==16
 open_suite(sid);lc('import-mode','existing');
 with p.expect_download() as d:lc('existing-xlsx')
 d.value.save_as(out/'V1.0.3_已有基线空白回填模板.xlsx');w=openpyxl.load_workbook(out/'V1.0.3_已有基线空白回填模板.xlsx');sh=w.worksheets[0];headers=[c.value for c in sh[1]];assert '基线来源说明' in headers and sh.max_row==4
 def ext(case,run,c,il,ol):return {'case_id':case,'run_id':run,'route':native['route'],'baseline_source':'QA_ONLY 模拟来源报告 第1行','actual_input':il,'actual_output':ol,'total_req':c*10,'max_concurrency':c,'request_rate':0,'ttft_avg_ms':3500,'tpot_avg_ms':18,'qps':3.1,'output_tps':3174.4}
 rows=[ext('C03','QA-EXT1',70,16384,1024),ext('C11','QA-EXT2',96,131072,1024),ext('C11','QA-EXT3',96,131072,1024)];imp([{**rows[0],'baseline_source':''}],valid=False);imp([{**rows[0],'route':'MA_SERVICE'}],valid=False);imp([{**rows[0],'case_id':'BAD'}],valid=False);imp(rows);assert p.evaluate('DB.results.length')==3;assert p.evaluate('DB.suites[0].rows.length')==16;assert p.evaluate('DB.results[0].values.max_concurrency')==70;pub();assert p.evaluate('PL07.visibleCount')==3;assert p.evaluate('DB.results.every(r=>r.publicationKind==="existing"&&r.published&&!r.finalBaseline?.active)');
 print('PASS E01: external off-grid baseline, three distinct Run, missing source/route/case blocked, publish default, plan frozen',flush=True)
 lc('view-release');assert p.evaluate('B7.h.suite')==sid;assert len(p.evaluate('v7queryRows()'))==3;p.screenshot(path=str(out/'V1.0.3_已有基线查询_QA_ONLY.png'))
 open_suite(sid);lc('import-mode','existing');imp(rows,valid=False);assert p.evaluate('DB.results.length')==3
 # actual XLSX import through the downloaded template: use a different source run and a nonplanned load.
 header={h:i+1 for i,h in enumerate(headers)}
 for k,v in {'Run ID':'QA-EXT-XLSX','基线来源说明':'QA_ONLY XLSX报告','平均输入(Token)':16384,'平均输出(Token)':1024,'总请求数(个)':720,'最大并发数(个)':72,'TTFT平均(ms)':3500,'TPOT平均(ms)':18,'QPS(req/s)':3.2}.items():
  if k not in header: print('header missing',k,headers,flush=True)
  else:sh.cell(3,header[k],v)
 sh.delete_rows(4,1);f=io.BytesIO();w.save(f);p.locator('#result-file').set_input_files({'name':'QA_ONLY.xlsx','mimeType':'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet','buffer':f.getvalue()});p.wait_for_function('importStage!==null');assert p.evaluate('importStage.preview[0].valid'),p.evaluate('importStage.preview');hit('commit-import');assert p.evaluate('DB.results.length')==4
 # Delete one unpublished run, preserve published; then classify a legacy process result.
 rid=p.evaluate('DB.results.find(r=>!r.published).id');lc('delete-run',rid);confirm();assert p.evaluate('DB.results.length')==3;assert p.evaluate('PL102.trash.length')==1
 rid=p.evaluate('DB.results[0].id');lc('delete-run',rid);assert p.locator('button[data-lc="confirm-lc"]').count()==0;p.locator('#drawerhead button').click();lc('delete-suite',sid);assert p.locator('button[data-lc="confirm-lc"]').count()==0;p.locator('#drawerhead button').click()
 lc('import-mode','process');c=next(c for c in native['rows'] if c['case_id']=='C03');imp([{**ext('C03','QA-PROC',c['concurrency'],c['input_len'],c['output_len']),'runtime_name':c['name'],'total_req':c['data_num']}]);assert p.locator('#content button[data-v6="publish"]').first.is_disabled();lc('save-process');assert p.evaluate('PL07.visibleCount')==3;assert p.evaluate('DB.results.filter(r=>r.publicationKind==="process"&&r.published).length')==0;proc=p.evaluate('DB.results.find(r=>r.externalRun==="QA-PROC").id');lc('classify',proc);confirm();assert p.evaluate('PL07.visibleCount')==4;assert p.evaluate('DB.results.length')==4
 print('PASS E02: template XLSX roundtrip, duplicate prevention, unpublished deletion, published dependency protection, save process without publication; reclassify original process Run',flush=True)
 assert p.evaluate('visibleHistory9("process").length===visibleHistory9("history").length&&visibleHistory9("all").length===4');nav('history');assert p.locator('button[data-b7="scope"]').count()==0;assert p.evaluate('v7rows().every(r=>r.dataType!=="摸高过程")');a=page('admin.html',p.evaluate('(k)=>localStorage.getItem(k)',key));assert a.evaluate('PL102.admin&&PL102.storage');assert a.evaluate('lcAdminData().length')==4
 lc('deletepub',rid,a);confirm(a);assert a.evaluate('DB.results.length')==4 and a.evaluate('lcAdminData().length')==3;sync(a,p);assert p.evaluate('PL07.visibleCount')==3
 # Deleted publication not eligible for ordinary republish.
 assert not p.evaluate(f'lcPublishedEligible(suiteOf("{sid}")).some(r=>r.id==="{rid}")');lc('admin-tab','trash',a);tid=a.evaluate('DB.trash.find(x=>x.type==="publication").id');lc('restore-trash',tid,a);confirm(a);sync(a,p);assert p.evaluate('PL07.visibleCount')==4
 lc('admin-tab','published',a);lc('withdraw',proc,a);confirm(a);sync(a,p);assert p.evaluate('PL07.visibleCount')==3;assert p.evaluate(f'lcPublishedEligible(suiteOf("{sid}")).some(r=>r.id==="{proc}")')
 print('PASS E03: admin separate entry, delete retains Run, restore, withdraw, simulated cross-page storage event',flush=True)
 # Ordinary delete of empty suite, restore via admin; missing source Run restore after deletion.
 open_suite(ma['id']);lc('delete-suite',ma['id']);confirm();assert p.evaluate(f'!suiteOf("{ma["id"]}")');sync(p,a);lc('admin-tab','trash',a);tid=a.evaluate('DB.trash.find(x=>x.type==="suite").id');lc('restore-trash',tid,a);confirm(a);sync(a,p);assert p.evaluate(f'!!suiteOf("{ma["id"]}")');assert p.evaluate('PL102.audit.length')>=8
 a.screenshot(path=str(out/'V1.0.3_管理员回收站_QA_ONLY.png'))
 # Restore deleted unpublished Run and check a mixed batch does not delete published dependencies.
 tid=a.evaluate('DB.trash.find(x=>x.type==="run"&&!x.restoredAt).id');lc('restore-trash',tid,a);confirm(a);sync(a,p);assert p.evaluate('DB.results.length')==5
 nav('suites');p.locator(f'input[data-lc-select="{sid}"]').check();p.locator(f'input[data-lc-select="{ma["id"]}"]').check();lc('delete-selected-suite');assert p.locator('button[data-lc="confirm-lc"]').count()==0;p.locator('#drawerhead button').click();assert p.evaluate('DB.suites.length')==2
 # Reopen stored state in a fresh page with the legacy schema fields omitted.
 old=p.evaluate('JSON.stringify({...DB,trash:undefined,audit:undefined})');legacy=page('index.html',old);assert legacy.evaluate('DB.results.length')==5 and legacy.evaluate('DB.suites.length')==2 and legacy.evaluate('PL102.trash.length')==0
 print('PASS E04: suite/Run deletion and restore, mixed batch protected, old-schema migration, audit records and source facts retained',flush=True)
 assert not errs,errs;fresh=page('index.html');assert fresh.evaluate('DB.results.length')==0 and fresh.evaluate('PL07.sourceCount')==626
 print('PASS E05: clean distribution, no test data or browser script error',flush=True);b.close()
