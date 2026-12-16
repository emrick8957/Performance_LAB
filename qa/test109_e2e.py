"""Actual Chromium DOM, downloads, isolated storage, no field-test calls."""
from pathlib import Path
import json,os,zipfile,hashlib,csv
from playwright.sync_api import sync_playwright
from test_workload_catalog import choose_cases
R=Path(__file__).resolve().parents[1]; P=R/'private_workspace/Performance_LAB_V1.0.7_工作区备份.json'; ORIGINAL=json.loads(P.read_text(encoding='utf-8')); SHA=hashlib.sha256(P.read_bytes()).hexdigest(); KEY='performance-lab-v06-20261205'; OUT=R/'qa/output/v109';OUT.mkdir(parents=True,exist_ok=True)
FIELDS=['dataset_type','seed','dp','repeat','prefix_test','enable_think']
with sync_playwright() as pw:
 b=pw.chromium.launch(executable_path=os.getenv('PLAYWRIGHT_CHROMIUM_EXECUTABLE') or ('/usr/bin/chromium' if Path('/usr/bin/chromium').is_file() else None),headless=True,args=['--no-sandbox','--disable-dev-shm-usage']);ctx=b.new_context(viewport={'width':1440,'height':900},accept_downloads=True); errors=[]
 def page(raw=ORIGINAL):
  p=ctx.new_page();p.set_default_timeout(10000);p.on('pageerror',lambda e:errors.append(str(e)));p.on('dialog',lambda d:d.accept());p.evaluate('''([k,v])=>{let m=new Map(v?[[k,v]]:[]);Object.defineProperty(window,'localStorage',{configurable:true,value:{getItem(k){return m.get(k)??null},setItem(k,v){m.set(k,String(v))},removeItem(k){m.delete(k)}}})}''',[KEY,json.dumps(raw,ensure_ascii=False) if raw is not None else None]);p.set_content((R/'dist/index.html').read_text(encoding='utf-8'));return p
 def hit(p,a,k=None,root='#content'):p.locator(f'{root} button[data-v6="{a}"]'+(f'[data-key="{k}"]' if k is not None else '')).first.click()
 def nav(p,v):p.locator(f'.nav[data-view="{v}"]').click()
 def start(p):
  nav(p,'design');hit(p,'new-draft');choose_cases(p,'C03','C11');hit(p,'next');hit(p,'next');p.locator('#w-product_combination').select_option('双机灵衢');hit(p,'next');hit(p,'next');assert p.evaluate('W.step')==5
 def row(p,case):return p.evaluate('(c)=>W.rows.find(r=>r.case_id===c)',case)
 def select(p,case):p.locator(f'input[data-v6c="exec"][data-key="{row(p,case)["uid"]}"]').check()
 def conf(p,edits):
  hit(p,'conf109');
  for k,v in edits.items():
   p.locator('#conf109-on-'+k).check();el=p.locator('#conf109-'+k)
   if k in ('dataset_type','prefix_test','enable_think'):el.select_option(str(v).lower())
   else:el.fill(str(v))
 def apply(p):hit(p,'conf109-apply',root='#drawerfoot')
 def names(p,n1,n2):p.locator('#suite109-ASCEND_NATIVE').fill(n1);p.locator('#suite109-MA_SERVICE').fill(n2)
 p=page();assert p.evaluate('DB')==ORIGINAL;start(p);r0=row(p,'C03');r1=row(p,'C11');assert [r0[k] for k in FIELDS]==['normal',1001,4,3,False,False];assert [r1[k] for k in FIELDS]==['prefix_cache',1002,4,3,True,False];assert p.locator('[data-v6="conf109"]').is_disabled();print('PASS A01 original workspace exact and defaults preserved',flush=True)
 select(p,'C03');ed={'dataset_type':'prefix_cache','seed':0,'dp':7,'repeat':2,'prefix_test':True,'enable_think':True};conf(p,ed);p.screenshot(path=str(OUT/'QA_ONLY_六参数集中编辑.png'));apply(p);assert all(row(p,'C03')[k]==v for k,v in ed.items());assert row(p,'C11')==r1;print('PASS A02 six fields, typed values, selected row only',flush=True)
 conf(p,{'dp':0});apply(p);assert p.locator('#conf109-dp').is_visible() and row(p,'C03')['dp']==7;hit(p,'close6',root='#drawerfoot');conf(p,{'seed':22});hit(p,'close6',root='#drawerfoot');assert row(p,'C03')['seed']==0;print('PASS A03 invalid integer and cancel',flush=True)
 # Inline and common multi-row editing; no mutation of unselected fields.
 hit(p,'row-all');conf(p,{'repeat':5});apply(p);assert all(r['repeat']==5 for r in p.evaluate('W.rows'));assert row(p,'C11')['dataset_type']=='prefix_cache';assert row(p,'C11')['seed']==1002;p.locator(f'input[data-edit="seed"][data-id="{r1["uid"]}"]').fill('88');p.locator(f'input[data-edit="seed"][data-id="{r1["uid"]}"]').dispatch_event('change');assert row(p,'C11')['seed']==88;print('PASS A04 selective bulk and existing inline editor',flush=True)
 hit(p,'next');hit(p,'next');assert p.evaluate('W.step===7&&W.confirmed');assert p.locator('#suite109-ASCEND_NATIVE').input_value();n=len(ORIGINAL['suites']);names(p,'','QA_ONLY MA');hit(p,'create-suite');assert p.evaluate('DB.suites.length')==n;names(p,'QA_ONLY 重名','QA_ONLY 重名');hit(p,'create-suite');assert p.evaluate('DB.suites.length')==n;names(p,ORIGINAL['suites'][0]['name'],'QA_ONLY MA');hit(p,'create-suite');assert p.evaluate('DB.suites.length')==n;print('PASS A05 blank, within-pair and existing names blocked',flush=True)
 names(p,'QA_ONLY 昇腾 <A>','QA_ONLY MA <B>');hit(p,'suite109-auto','MA_SERVICE');assert p.locator('#suite109-MA_SERVICE').input_value()!='QA_ONLY MA <B>';names(p,'QA_ONLY 昇腾 <A>','QA_ONLY MA <B>');saved=p.evaluate('DB');q=page(saved);nav(q,'design');assert q.locator('#suite109-ASCEND_NATIVE').input_value()=='QA_ONLY 昇腾 <A>';assert q.locator('#suite109-MA_SERVICE').input_value()=='QA_ONLY MA <B>';q.close();p.locator('#toast').wait_for(state='hidden',timeout=6000);p.screenshot(path=str(OUT/'QA_ONLY_Step07_测试套命名.png'));hit(p,'create-suite');ss=p.evaluate('JSON.parse(JSON.stringify(DB.suites.slice(-2)))');assert [s['name'] for s in ss]==['QA_ONLY 昇腾 <A>','QA_ONLY MA <B>'];assert ss[0]['group']==ss[1]['group'] and ss[0]['id']!=ss[1]['id'];assert all('suiteNames109' not in s['profile'] for s in ss);assert p.locator('#suite109-ASCEND_NATIVE').count()==0;print('PASS A06 path names independent, default reset, draft restore, atomic freeze, profile unchanged',flush=True)
 hit(p,'next');
 for s in ss:
  with p.expect_download() as dl:hit(p,'export-conf',s['id'])
  lines=Path(dl.value.path()).read_text(encoding='utf-8').splitlines();assert len(lines)==3 and all(len(x.split(','))==14 for x in lines[1:]);assert [lines[1].split(',')[i] for i in [6,9,10,11,12,13]]==['prefix_cache','0','7','5','true','true'];assert lines[2].split(',')[9]=='88'
  with p.expect_download() as dl:hit(p,'export-package',s['id'])
  with zipfile.ZipFile(dl.value.path()) as z:
   assert z.read('tests.conf').decode().splitlines()==lines; snap=json.loads(z.read('suite_snapshot.json'));assert snap['name']==s['name'];assert json.loads(z.read('run_profile.json'))['suite_id']==s['id']
 print('PASS A07 actual CONF and ZIP downloads both paths exact 14 columns',flush=True)
 nav(p,'suites');p.locator(f'button[data-rev105="edit"][data-key="{ss[0]["id"]}"]').first.click();select(p,'C03');conf(p,{'dp':9,'enable_think':False});apply(p);hit(p,'next');hit(p,'next');p.locator('#edit105-reason').fill('QA_ONLY 参数修订');p.locator('button[data-rev105="save"]').click();changed=p.evaluate('(id)=>suiteOf(id)',ss[0]['id']);assert changed['version']=='1.1';assert changed['rows'][0]['dp']==9 and changed['rows'][0]['enable_think'] is False;assert changed['revisions'][0]['snapshot']['rows']==ss[0]['rows'];assert p.evaluate('(id)=>JSON.parse(JSON.stringify(suiteOf(id).rows))',ss[1]['id'])==ss[1]['rows'];print('PASS A08 revision and snapshot preservation, peer unchanged',flush=True)
 # Copy revised suite, ensure edited fields persist and single-path naming works.
 nav(p,'suites');hit(p,'open-suite',ss[0]['id']);hit(p,'clone-suite',ss[0]['id'],root='#drawerfoot');assert row(p,'C03')['dp']==9;hit(p,'next');hit(p,'next');assert p.locator('[data-suite109-name]').count()==1;p.locator('#suite109-ASCEND_NATIVE').fill('QA_ONLY 独立复制');hit(p,'create-suite');assert p.evaluate('DB.suites.at(-1).name')=='QA_ONLY 独立复制';assert p.evaluate('DB.suites.at(-1).rows[0].dp')==9;print('PASS A09 copy retains execution fields and single-path naming',flush=True)
 assert p.evaluate('DB.suites.slice(0,8)')==ORIGINAL['suites'];assert p.evaluate('DB.results')==ORIGINAL['results'];assert p.evaluate('DB.imports')==ORIGINAL['imports'];assert p.evaluate('DB.trash')==ORIGINAL['trash'];assert hashlib.sha256(P.read_bytes()).hexdigest()==SHA;assert not errors,errors;print('PASS A10 original suite, Run, import, trash and snapshot bytes preserved; no page errors',flush=True);b.close()
