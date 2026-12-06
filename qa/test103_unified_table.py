"""QA-only mixed workspace, old process publication migration and unified read gate.
Run test103_final_invalidation.py first to generate the isolated scan fixture.
No runtime QA data is saved into the release or source assets.
"""
from pathlib import Path
from playwright.sync_api import sync_playwright
import json,copy,os,csv,io
root=Path(__file__).resolve().parents[1];out=root/'qa/output/v103';out.mkdir(parents=True,exist_ok=True)
fixture=out/'QA_ONLY_final_workspace.json'
db=json.loads(fixture.read_text(encoding='utf-8'));base=copy.deepcopy(db['results'][0]);old=db['results'][0];old.update(published=True,publicationKind='process',releaseId='PUB-QA-LEGACY',publishedAt='2026-12-01T01:00:00Z');old.pop('processSavedAt',None)
# Test migration/read eligibility using synthetic copies of the actual QA workflow fixture.
s=copy.deepcopy(next(s for s in db['suites'] if s['id']==base['suiteId']));c=copy.deepcopy(next(c for c in s['rows'] if c['name']==base['name']));s.update(id='TS-QA-FIXED',name='QA_ONLY fixed',rows=[c]);s['profile']['mode']='fixed';db['suites'].append(s)
r=copy.deepcopy(base);r.update(id='RUN-QA-FIXED',suiteId=s['id'],externalRun='QA-FIXED',identity='RUN:QA-FIXED',published=True,publicationKind='fixed',releaseId='PUB-QA-FIXED',publishedAt='2026-12-01T01:00:00Z');db['results'].append(r)
r=copy.deepcopy(base);r.update(id='RUN-QA-EXTERNAL',externalRun='QA-EXTERNAL',identity='RUN:QA-EXTERNAL',published=True,publicationKind='existing',baselineSource='QA_ONLY external benchmark',baselineBinding=copy.deepcopy(c),baselineProcessAvailable=False,releaseId='PUB-QA-EXTERNAL',publishedAt='2026-12-01T01:00:00Z');db['results'].append(r)
r=copy.deepcopy(r);r.update(id='RUN-QA-DELETED',externalRun='QA-DELETED',identity='RUN:QA-DELETED',publicationDeleted=True);db['results'].append(r)
r=copy.deepcopy(r);r.update(id='RUN-QA-UNPUBLISHED',externalRun='QA-UNPUBLISHED',identity='RUN:QA-UNPUBLISHED',publicationDeleted=False,published=False);db['results'].append(r)
expected={r['id'] for r in db['results'] if r.get('finalBaseline',{}).get('active')}|{'RUN-QA-FIXED','RUN-QA-EXTERNAL'};assert len(expected)==3
exe=os.getenv('PLAYWRIGHT_CHROMIUM_EXECUTABLE') or ('/usr/bin/chromium' if Path('/usr/bin/chromium').exists() else None)
with sync_playwright() as pw:
 b=pw.chromium.launch(executable_path=exe,headless=True,args=['--no-sandbox']);ctx=b.new_context(viewport={'width':1680,'height':1000},accept_downloads=True);errs=[]
 def open_page(file,raw):
  p=ctx.new_page();p.on('pageerror',lambda e:errs.append(str(e)));p.evaluate('''raw=>{let d=new Map([['performance-lab-v06-20261205',raw]]);Object.defineProperty(window,'localStorage',{configurable:true,value:{getItem(k){return d.get(k)??null},setItem(k,v){d.set(k,String(v))},removeItem(k){d.delete(k)}}})}''',raw);p.set_content((root/'dist'/file).read_text(encoding='utf-8'));p.set_default_timeout(5000);return p
 p=open_page('index.html',json.dumps(db,ensure_ascii=False));get=p.evaluate
 after=get('DB');assert len(after['results'])==len(db['results']);aftermap={r['id']:r for r in after['results']};
 for r in db['results']:
  assert aftermap[r['id']]['values']==r['values'] and aftermap[r['id']]['raw']==r['raw'],r['id']
 m=aftermap[old['id']];assert not m['published'] and m['publicationKind']=='process' and m['processPublicationHistory'][0]['releaseId']=='PUB-QA-LEGACY';assert m['processSavedAt'];assert len([a for a in after['audit'] if a['action']=='V1.0.3 旧过程发布迁移'])==1
 raw=get('localStorage.getItem(STORAGE)');assert not json.loads(raw)['results'][0]['published'];q=open_page('index.html',raw);assert q.evaluate('DB.audit.length')==len(after['audit']);q.close()
 print('PASS U01: migrate old published process, preserve every Run/metric/raw field, keep publication evidence, persist and idempotent reload (isolated storage)',flush=True)
 assert set(get('baselineTable103().map(h=>h.__result)'))==expected
 for scope in ['published','process','history','all']:
  assert set(get(f'visibleHistory9({json.dumps(scope)}).map(h=>h.__result)'))==expected
 for page in ['overview','history','compare','versions','hardware','features','caseCompare']:
  p.evaluate('(v)=>{go(v)}',page);assert p.locator('button[data-b7="scope"]').count()==0;assert set(get('v7rows().map(r=>r.r.__result)'))==expected,page
  if page=='compare':assert set(get('v7cmpRows().map(r=>r.r.__result)'))==expected
  if page in ('versions','hardware'):assert set(get('v7reportRows("'+('version' if page=='versions' else 'hardware')+'").map(r=>r.r.__result)'))==expected,page
  assert p.locator('#content').inner_text().strip(),page
 print('PASS U02: single table drives overview, LLM query, compare, version/hardware reports, features and case compare; old scope keys cannot expose process/archive',flush=True)
 p.evaluate('go("history")');assert get('v7queryRows().length')==3
 with p.expect_download() as d:p.locator('button[data-b7="export"]').first.click()
 dest=out/'QA_ONLY_unified_export.csv';d.value.save_as(dest);data=list(csv.reader(io.StringIO(dest.read_text(encoding='utf-8-sig'))));assert len(data)==4,len(data)
 p.screenshot(path=str(out/'QA_ONLY_统一基线表.png'))
 a=open_page('admin.html',raw);assert set(a.evaluate('lcAdminData().map(r=>r.id)'))==expected;assert not a.evaluate('isBaselinePublished103(DB.results[0])');assert not p.evaluate('canPublishRun103(DB.results[0])');assert not errs,errs
 print('PASS U03: CSV exactly 3 eligible baseline rows, admin exactly same Run IDs; ordinary process barred; no page errors',flush=True);b.close()
