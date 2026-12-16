from pathlib import Path
from http.server import ThreadingHTTPServer, SimpleHTTPRequestHandler
from functools import partial
import threading, os, zipfile, json, shutil
from playwright.sync_api import sync_playwright
from test_workload_catalog import choose_cases
ROOT=Path(__file__).resolve().parents[1]
OUT=ROOT/'qa'/'output'; OUT.mkdir(parents=True,exist_ok=True)
server=ThreadingHTTPServer(('127.0.0.1',0),partial(SimpleHTTPRequestHandler,directory=str(ROOT/'dist')))
thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
url='http://127.0.0.1:%d/'%server.server_port
exe=os.getenv('PLAYWRIGHT_CHROMIUM_EXECUTABLE') or ('/usr/bin/chromium' if Path('/usr/bin/chromium').exists() else None)
try:
 with sync_playwright() as pw:
  b=pw.chromium.launch(executable_path=exe,headless=True,args=['--no-sandbox'])
  ctx=b.new_context(accept_downloads=True,viewport={'width':1600,'height':1000});page=ctx.new_page();errors=[];page.on('pageerror',lambda e:errors.append(str(e)))
  page.goto(url,wait_until='load');assert page.evaluate('PL07.historyCount')==626
  page.locator('.nav[data-view="design"]').click()
  def hit(a):page.locator(f'#content button[data-v6="{a}"]').first.click();page.wait_for_timeout(50)
  choose_cases(page,'C03','C11')
  for _ in range(2):hit('next')
  page.locator('#w-product_combination').select_option('双机灵衢')
  for _ in range(2):hit('next')
  assert len(page.evaluate('PL06.draft.rows'))==2
  hit('next');hit('next');hit('create-suite');hit('next')
  suites=page.evaluate('PL06.suites');assert len(suites)==2
  for s in suites:
   with page.expect_download() as d:page.locator(f'button[data-v6="export-package"][data-key="{s["id"]}"]').first.click()
   f=OUT/(s['route']+'_C03_C11_配置包示例.zip');d.value.save_as(f)
   with zipfile.ZipFile(f) as z:
    assert z.testzip() is None
    expected={'tests.conf','run_profile.json','slo_policy.json','case_mapping.csv','suite_snapshot.json','export_manifest.json','README.txt'};assert expected.issubset(z.namelist())
    conf=z.read('tests.conf').decode();assert len([x for x in conf.splitlines() if x and not x.startswith('#')])==2
    assert all(len(x.split(','))==14 for x in conf.splitlines() if x and not x.startswith('#'))
    policy=json.loads(z.read('slo_policy.json'));assert policy['search']['enabled'] is False
    print('配置包验证',s['route'], sorted(z.namelist()),flush=True)
  page.reload(wait_until='load');assert len(page.evaluate('PL06.suites'))==2
  assert page.evaluate('PL07.historyCount')==626
  assert page.evaluate('PL06.results.length')==0
  print('HTTP 启动、双路径配置包及同源刷新恢复 PASS；未写入虚构结果。',flush=True)
  assert not errors,errors
  b.close()
finally:
 server.shutdown();server.server_close()
