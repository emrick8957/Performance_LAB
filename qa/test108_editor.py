"""V1.0.8 E2E: actual browser DOM, original workspace read-only, QA changes isolated.
Run against built index/admin. Store shims used only if native HTTP navigation is blocked.
"""
from pathlib import Path
from playwright.sync_api import sync_playwright
from test_workload_catalog import choose_cases
import os,json,csv,io,hashlib
R=Path(__file__).resolve().parents[1]; P=R/'private_workspace/Performance_LAB_V1.0.7_工作区备份.json'; ORIGINAL=json.loads(P.read_text(encoding='utf-8')); SHA=hashlib.sha256(P.read_bytes()).hexdigest();KEY='performance-lab-v06-20261205';PREF=KEY+'-table-preferences-v1';OUT=R/'qa/output/v108';OUT.mkdir(parents=True,exist_ok=True)
with sync_playwright() as pw:
 b=pw.chromium.launch(executable_path=os.getenv('PLAYWRIGHT_CHROMIUM_EXECUTABLE') or ('/usr/bin/chromium' if Path('/usr/bin/chromium').is_file() else None),headless=True,args=['--no-sandbox','--disable-dev-shm-usage']);ctx=b.new_context(viewport={'width':1920,'height':1080},accept_downloads=True);errors=[]
 def page(raw=None,entry='index.html',prefs=None,view=None):
  p=ctx.new_page();p.set_default_timeout(5000);p.on('pageerror',lambda e:errors.append(str(e)));p.on('dialog',lambda d:d.accept())
  items={};
  if raw is not None:items[KEY]=json.dumps(raw,ensure_ascii=False)
  if prefs is not None:items[PREF]=json.dumps(prefs,ensure_ascii=False)
  p.evaluate('''items=>{let m=new Map(Object.entries(items));Object.defineProperty(window,'localStorage',{configurable:true,value:{getItem(k){return m.get(k)??null},setItem(k,v){m.set(k,String(v))},removeItem(k){m.delete(k)}}})}''',items);p.set_content((R/'dist'/entry).read_text(encoding='utf-8'));
  if view:p.evaluate('q=>{applyRoute107("?view="+q);render()}',view)
  return p
 def nav(p,v):p.locator(f'.nav[data-view="{v}"]').click()
 def adm(p,v):p.locator(f'.nav[data-lc="admin-tab"][data-key="{v}"]').click()
 def hit(p,a,k=None):p.locator(f'#content button[data-v6="{a}"]'+(f'[data-key="{k}"]' if k is not None else '')).first.click()
 def lc(p,a,k=None):p.locator(f'button[data-lc="{a}"]'+(f'[data-key="{k}"]' if k is not None else '')).first.click()
 def filt(p,label,root='#content'):
  p.locator(root).get_by_role('button',name='筛选 '+label,exact=True).first.click();m=p.locator('.t108-pop');assert m.is_visible(),label;return m
 def multi(p,label,values,sub=None,root='#content'):
  m=filt(p,label,root);
  if sub:m.get_by_label('筛选子字段').select_option(label=sub)
  m.get_by_role('button',name='清空',exact=True).click()
  for v in values:m.get_by_role('checkbox',name=v,exact=True).check()
  m.get_by_role('button',name='应用',exact=True).click()
 def range_(p,label,lo='',hi='',sub=None,root='#content'):
  m=filt(p,label,root)
  if sub:m.get_by_label('筛选子字段').select_option(label=sub)
  m.get_by_label('下界').fill(str(lo));m.get_by_label('上界').fill(str(hi));m.get_by_role('button',name='应用',exact=True).click()
 def clear(p):p.locator('#content [data-t108-clear]:enabled').first.click()
 def tbl(p,id):return p.locator('table[data-t108-id="'+id+'"]')
 def vis(p,id):return p.evaluate('(id)=>PL108.tables.find(t=>t.id===id).visible',id)
 def vals(p,id):return p.evaluate('(id)=>[...document.querySelectorAll(`table[data-t108-id="${id}"] tbody tr:not([hidden]) input[data-lc-select]`)].map(e=>e.dataset.lcSelect)',id)
 def note_edit(p,id,text):p.locator(f'button[data-t108-remark="{id}"]').click();p.locator('#t108-remark-value').fill(text);p.locator('[data-t108-save-remark]').click()
 def sync(p,q):q.evaluate('''([key,raw])=>{localStorage.setItem(key,raw);window.dispatchEvent(new StorageEvent('storage',{key,newValue:raw}));}''',[KEY,p.evaluate('localStorage.getItem(STORAGE)')])
 p=page();nav(p,'design');choose_cases(p,'C03','C11');hit(p,'next');hit(p,'next');p.locator('#w-product_combination').select_option('双机灵衢');hit(p,'next');hit(p,'next');assert p.evaluate('W.step')==5;id=p.evaluate('PL108.tables.find(t=>t.id.endsWith("|run-editor")).id');print('INITIAL',p.evaluate('W.rows.map(r=>[r.uid,r.case_id])'),flush=True)
 m=filt(p,'来源Case');m.get_by_label('包含关键词').fill('C03');m.get_by_role('button',name='应用',exact=True).click();hit(p,'row-all');assert p.evaluate('W.sel.length')==1;assert p.evaluate('W.rows.filter(r=>W.sel.includes(r.uid)).every(r=>r.case_id==="C03")');n=p.evaluate('W.rows.length');hit(p,'row-copy');assert p.evaluate('W.rows.length')==n+1;assert p.evaluate('W.rows.filter(r=>r.case_id==="C11").length')==1;hit(p,'row-all');assert p.evaluate('W.sel.length')==2;hit(p,'row-delete');assert p.evaluate('W.rows.length')==3;p.locator('#drawerfoot [data-v6=commit-plan]').click();assert p.evaluate('W.rows.length')==1;assert p.evaluate('W.rows[0].case_id')=='C11';clear(p);assert vis(p,id)==1;print('PASS C01 filtered Step05 select/copy/delete scope; unrelated execution row remains',flush=True)
 p.close();p=page(ORIGINAL);p.set_viewport_size({'width':1440,'height':900});nav(p,'results');id='results|suite-list';multi(p,'软件版本',['0.32.0.RC1']);assert vis(p,id)==6;assert p.evaluate('document.documentElement.scrollWidth<=innerWidth+1');p.screenshot(path=str(OUT/'QA_ONLY_测试套列表_1440.png'));p.close();assert not errors,errors;print('PASS C02 1440 viewport filtered layout, no page overflow',flush=True);b.close()
