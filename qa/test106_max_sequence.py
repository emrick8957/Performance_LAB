"""Isolated browser acceptance; no inference requests or mutations of real backup."""
from pathlib import Path
import json,os,zipfile,csv,io,sys
from playwright.sync_api import sync_playwright
R=Path(__file__).resolve().parents[1];KEY='performance-lab-v06-20261205';ORIG=json.loads((R/'private_workspace/Performance_LAB_V1.0.3_工作区备份.json').read_text(encoding='utf-8'));group=sys.argv[1] if len(sys.argv)>1 else 'fixed'
(R/'qa/output').mkdir(parents=True, exist_ok=True)
from test_workload_catalog import running, ThreadingHTTPServer, QuietFiles, partial
with running(ThreadingHTTPServer(('127.0.0.1',0),partial(QuietFiles,directory=str(R/'dist')))) as base, sync_playwright() as pw:
 b=pw.chromium.launch(executable_path=os.getenv('PLAYWRIGHT_CHROMIUM_EXECUTABLE') or ('/usr/bin/chromium' if Path('/usr/bin/chromium').is_file() else None),headless=True,args=['--no-sandbox']);ctx=b.new_context(viewport={'width':1600,'height':950},accept_downloads=True);errors=[]
 def page(raw=None):
  p=b.new_page(viewport={'width':1600,'height':950},accept_downloads=True)
  p.on('pageerror',lambda e:errors.append(str(e)));p.set_default_timeout(8000);p.on('dialog',lambda d:d.accept())
  if raw is not None:
   p.add_init_script('localStorage.setItem('+json.dumps(KEY)+','+json.dumps(json.dumps(raw,ensure_ascii=False))+')')
  p.goto(base)
  return p
 def targets(p):
  hit(p,'row-all');hit(p,'bulk')
  p.locator('#bulk-on-ttft').check();p.locator('#bulk-ttft').fill('120')
  p.locator('#drawerfoot button[data-v6="apply-bulk"]').click()
  return p.evaluate('W.rows')
 def nav(p,v):p.locator(f'.nav[data-view="{v}"]').click()
 def hit(p,a,k=None):p.locator(f'#content button[data-v6="{a}"]'+(f'[data-key="{k}"]' if k else '')).first.click()
 def fill(p,k,v):
  p.locator('#w-'+k).fill(str(v));p.locator('#w-'+k).dispatch_event('change')
 def design(p,ids,native=None,ma=None,reserve=1024):
  nav(p,'design');hit(p,'new-draft');assert not p.evaluate('W.selected');
  for k in ids:p.locator(f'input[data-v6c="source"][data-key="{k}"]').check()
  hit(p,'next');hit(p,'next');assert p.evaluate('W.step')==3
  if native is not None:fill(p,'maxSequenceNativeContext',native)
  if ma is not None:fill(p,'maxSequenceMAContext',ma)
  fill(p,'maxSequenceReserve',reserve);hit(p,'next');assert p.evaluate('W.step')==4
 def gen(p):
  hit(p,'next');assert p.evaluate('W.step')==5,p.locator('#toast').inner_text();return p.evaluate('W.rows')
 def create(p):
  hit(p,'next');assert p.evaluate('W.step')==6,p.locator('#toast').inner_text();hit(p,'next');assert p.evaluate('W.step')==7;hit(p,'create-suite');ids=p.evaluate('W.generated');assert ids;return ids
 def suite(p,id):return p.evaluate('(id)=>JSON.parse(JSON.stringify(suiteOf(id)))',id)
 def open_suite(p,id):nav(p,'results');hit(p,'open-suite',id)
 def payload(p,id,row=0,run='QA106'):
  c=suite(p,id)['rows'][row];return {'runtime_name':c['name'],'case_id':c['case_id'],'run_id':run,'suite_id':id,'actual_input':c['input_len'],'actual_output':c['output_len'],'total_req':c['data_num'],'max_concurrency':c['concurrency'],'request_rate':c['request_rate'],'ttft_avg_ms':3500,'ttft_p90_ms':3900,'tpot_avg_ms':15,'tpot_p90_ms':18,'qps':2.2,'output_tps':2200,'success_rate':1,'joint_slo_rate':.95,'actual_cache_rate':0}
 def imp(p,rows,valid=True,commit=True):
  p.locator('#result-file').set_input_files({'name':'QA_ONLY_106.json','mimeType':'application/json','buffer':json.dumps(rows,ensure_ascii=False).encode()});p.wait_for_function('importStage!==null');a=p.evaluate('importStage.preview');assert any(r['valid'] for r in a)==valid,a;hit(p,'commit-import' if commit and valid else 'cancel-import');return a
 def publish(p):
  before=p.evaluate('PL07.visibleCount')
  hit(p,'publish');p.locator('button[data-v6="publish-now"]').click()
  p.wait_for_function('before=>PL07.visibleCount>before',arg=before)
 if group=='fixed':
  p=page(ORIG);assert p.evaluate('DB')==ORIG;assert p.evaluate('PL07.visibleCount')==4;assert p.evaluate('PL106.cases().length')==5;print('PASS W01 real workspace unchanged; 4 published',flush=True);p.close()
  p=page();design(p,['C13','C14','P07'],1048576,None);hit(p,'next');assert p.evaluate('W.step')==4 and not p.evaluate('W.rows.length');hit(p,'back');fill(p,'maxSequenceMAContext',524288);hit(p,'next');rows=gen(p);assert len(rows)==2,rows;assert all((r['input_len'],r['data_num'],r['concurrency'],r['request_rate'],r['repeat'])==(522240,8,1,0,3) for r in rows);assert sorted(r['output_len'] for r in rows)==[1,1024];assert all(r['ttft'] is None for r in rows);print('PASS W02 missing cap blocked, shared 522240 input, PD/P, fixed default',flush=True)
  ids=create(p);assert len(ids)==2;ss=[suite(p,id) for id in ids];assert ss[0]['standardVersion']=='V0.5';assert [r['maxSequence'] for r in ss[0]['rows']]==[r['maxSequence'] for r in ss[1]['rows']];open_suite(p,ids[0]);p.screenshot(path=str(R/'qa/output/V1.0.6_W07_测试套.png'))
  with p.expect_download() as dl:hit(p,'export-package',ids[0])
  with zipfile.ZipFile(dl.value.path()) as z:
   conf=z.read('tests.conf').decode();assert all(len(x.split(','))==14 for x in conf.splitlines() if x.strip());assert json.loads(z.read('run_profile.json'))['max_sequence']['plans'][0]['effectiveContext']==524288;assert json.loads(z.read('slo_policy.json'))['cases'][0]['max_sequence']['targetInput']==522240
  with p.expect_download() as dl:hit(p,'result-template')
  a=list(csv.DictReader(io.StringIO(Path(dl.value.path()).read_text(encoding='utf-8-sig'))));assert len(a[0])==54 and '公共前缀比例(0-1)' in a[0] and a[0]['有效上下文容量(Token)']=='524288';print('PASS W03 export config, 14 CONF, 54 columns, shared frozen budget',flush=True)
  r=payload(p,ids[0]);imp(p,[{**r,'actual_input':1000,'run_id':'QA-MISMATCH'},{**r,'max_sequence_truncation':'truncated','run_id':'QA-TRUNCATED'},r]);assert p.evaluate('DB.results.length')==3;assert p.evaluate('DB.results.map(r=>canPublishRun103(r))')==[False,False,True];publish(p);assert p.evaluate('PL07.visibleCount')==1;print('PASS W04 mismatch/truncated save only, matching mean reference visible',flush=True);p.close()
 elif group=='probe':
  p=page();design(p,['C13'],1048576,524288)
  assert not p.locator('#w-maxSequencePurpose').count()
  rows=gen(p);assert len(rows)==1 and rows[0]['input_len']==522240
  ids=create(p)
  # Simulate a legacy frozen observation exclusively in this disposable context.
  p.evaluate('''id=>{const s=suiteOf(id);s.profile.maxSequencePurpose='probe';
    const c=s.rows[0];c.maxSequence.purpose='probe';c.repeat=1;delete c.sloSource;delete c.defaultRevision;
    c.pressureSource.kind='maximum';}''',ids[0])
  open_suite(p,ids[0]);rr=payload(p,ids[0]);fail={k:rr[k] for k in ['runtime_name','case_id','suite_id']}
  fail.update(run_id='QA-OOM',max_sequence_execution='OOM',max_sequence_evidence='QA_ONLY synthetic failure log')
  imp(p,[rr,fail]);assert p.evaluate('DB.results.length')==2 and p.evaluate('DB.results[1].values.output_tps') is None
  assert not p.evaluate('canPublishRun103(DB.results[0])') and p.evaluate('PL07.visibleCount')==0
  assert p.evaluate("id=>!!editBlock105(suiteOf(id))",ids[0])
  print('PASS W05 no new length probes, legacy failure remains unpublishable',flush=True);p.close()
 elif group=='slo':
  p=page();design(p,['C13','P07'],1048576,524288);hit(p,'choose-mode','slo');assert not p.locator('#w-maxSequenceTTFT').count();p.screenshot(path=str(R/'qa/output/V1.0.6_W07_测试策略.png'));rows=gen(p);assert all(r['ttft'] is None for r in rows)
  hit(p,'next');assert p.evaluate('W.step')==5
  rows=targets(p);assert len(rows)==16,[(r['case_id'],r['concurrency']) for r in rows];assert [r['concurrency'] for r in rows[:8]]==list(range(1,9));assert [r['data_num'] for r in rows[:8]]==[8,8,9,12,15,18,21,24];assert all(r['ttft']==120 and r['repeat']==1 and r['input_len']==522240 for r in rows);ids=create(p);open_suite(p,ids[0]);r=payload(p,ids[0]);imp(p,[r]);assert not p.evaluate('canPublishRun103(DB.results[0])');assert p.evaluate('PL07.visibleCount')==0;print('PASS W06 draft TTFT and bulk confirmation gate, 16 independent W07 scan rows and process isolation',flush=True)
  p.locator('button[data-lc="import-mode"][data-key="existing"]').click();r=payload(p,ids[0],run='QA-EXTERNAL');r.pop('runtime_name');r['baseline_source']='QA_ONLY source';r['公共前缀比例(0-1)']=0;imp(p,[r]);publish(p);assert p.evaluate('PL07.visibleCount')==1;print('PASS W07 external W07 baseline no process evidence, reference publication',flush=True);p.close()
 elif group=='rate':
  p=page();design(p,['C13'],1048576,None,0);p.locator('input[data-v6c="path"][data-key="MA_SERVICE"]').uncheck();hit(p,'choose-mode','slo');p.locator('#w-searchAxis').select_option('request_rate');rows=gen(p);assert len(rows)==8;assert [r['request_rate'] for r in rows]==[.05,.1,.15,.2,.25,.3,.35,.4];assert rows[-1]['data_num']==48 and all(r['concurrency']==8 and r['input_len']==1047552 for r in rows);targets(p);create(p);print('PASS W08 single path, reserve0, independent rate scan',flush=True);p.close()
 elif group=='d':
  p=page();design(p,['D09'],1048576,1048576);hit(p,'next');assert p.evaluate('W.step')==4;hit(p,'back');p.locator('#w-dMechanism').select_option('D-REAL-KV');p.locator('#w-maxSequenceKVConfirmed').select_option('confirmed')
  fill(p,'maxSequenceReserve',0)
  assert not p.locator('#w-maxSequenceKVConfirmed').input_value() and not p.evaluate('W.maxSequenceKVConfirmed')
  fill(p,'maxSequenceReserve',1024)
  p.locator('#w-maxSequenceKVConfirmed').select_option('confirmed');hit(p,'next');rows=gen(p);assert len(rows)==1 and rows[0]['prefix_ratio'] is None and p.evaluate('W.dMechanism')=='D-REAL-KV' and rows[0]['input_len']==1046528;v=p.evaluate('validateRows(W.rows)');assert not v['errors'] and v['pending']
  hit(p,'next');assert p.evaluate('W.step')==5
  p.locator('[data-edit="dataset_type"]').select_option('prefix_cache')
  p.locator('[data-edit="prefix_num"]').fill('1')
  p.locator('[data-edit="prefix_test"]').select_option('true')
  ids=create(p)
  assert len(ids)==2 and suite(p,ids[0])['rows'][0]['ttft'] is None
  print('PASS W09 pure D resets KV after capacity changes; incomplete rows refused; explicit bindings freeze',flush=True);p.close()
 elif group=='edges':
  p=page();design(p,['C13'],1048576,524288);rows=gen(p);ids=create(p);old=suite(p,ids[0]);open_suite(p,ids[0]);p.locator(f'button[data-rev105="edit"][data-key="{ids[0]}"]').first.click();assert p.evaluate('W.maxSequenceScope')=='both';hit(p,'jump','3');fill(p,'maxSequenceReserve',0);hit(p,'next')
  assert p.evaluate('W.rows[0].input_len')==522240
  hit(p,'next');assert p.evaluate('W.step')==4 and '局部更新' in p.locator('#drawerbody').inner_text()
  p.locator('#drawerfoot button[data-v6="regen-now"]').click()
  rows=p.evaluate('W.rows');assert rows[0]['input_len']==523264;hit(p,'next');hit(p,'next');p.locator('#edit105-reason').fill('QA_ONLY reserve change');p.locator('button[data-rev105="save"]').click();new=suite(p,ids[0]);print('EDIT',new['version'],new['rows'][0]['input_len'],p.locator('#toast').inner_text(),p.evaluate('W.confirmed'),p.evaluate('W.step'),flush=True);print('DIFF',[(k,old['rows'][0].get(k),new['revisions'][0]['snapshot']['rows'][0].get(k)) for k in set(old['rows'][0])|set(new['revisions'][0]['snapshot']['rows'][0]) if old['rows'][0].get(k)!=new['revisions'][0]['snapshot']['rows'][0].get(k)],flush=True);assert new['version']=='1.1' and new['rows'][0]['input_len']==523264 and new['revisions'][0]['snapshot']['rows']==old['rows'];assert suite(p,ids[1])['rows'][0]['input_len']==522240
  r=payload(p,ids[0],run='QA-EDIT');a=imp(p,[r],False,False);assert any('配置版本' in x for x in a[0]['errors']);r.update(config_version='1.1',config_fingerprint=p.evaluate('(id)=>PL105.fingerprint(id)',ids[0]));imp(p,[r]);publish(p);open_suite(p,ids[1]);imp(p,[payload(p,ids[1],run='QA-PEER')]);publish(p);assert p.evaluate('PL07.visibleCount')==2;chart=p.evaluate('v7compareCharts(v7rows())');assert '最长序列' in chart and 'data-compare-metric' in chart;print('PASS W10 edit preserves common scope, old snapshot, version gate and qualified length difference notice and chart',flush=True);p.close()
  p=page();nav(p,'design');hit(p,'new-draft');hit(p,'pick-all');assert p.evaluate('W.selected.length')==31;hit(p,'next');hit(p,'next');fill(p,'maxSequenceNativeContext',1048576);fill(p,'maxSequenceMAContext',1048576);hit(p,'next');hit(p,'back');p.locator('#w-dMechanism').select_option('D-REAL-KV');p.locator('#w-maxSequenceKVConfirmed').select_option('confirmed');hit(p,'next');assert p.evaluate('expandedUnified().length')==19;rows=gen(p);assert len(rows)==19;assert [sum(r['phase']==x for r in rows) for x in ['完整PD','纯P','纯D']]==[7,7,5];hit(p,'back');hit(p,'choose-mode','slo');hit(p,'choose-level','both');assert p.evaluate('expandedUnified().length')==31;print('PASS W11 actual all-selection fixed 19 / SLO 31',flush=True);p.close()
 elif group=='final':
  p=page();design(p,['C13'],1048576,524288);hit(p,'choose-mode','slo');p.locator('input[data-scan-override="C13"][data-part="max"]').fill('1');p.locator('input[data-scan-override="C13"][data-part="max"]').dispatch_event('change');rows=gen(p);assert len(rows)==1;targets(p);ids=create(p);open_suite(p,ids[0]);r=payload(p,ids[0]);r['e2e']=8;imp(p,[r]);p.locator('button[data-v6="scan-tab"][data-key="analysis"]').click();assert p.evaluate('scanAnalysis(scanGroupSelected).groups[0].status')=='证据不足';assert p.locator('button[data-v6="scan-confirm"]').is_disabled();open_suite(p,ids[1]);r=payload(p,ids[1],run='QA-GOOD');r.update(e2e=8,max_sequence_truncation='verified_no_truncation',max_sequence_evidence='QA_ONLY synthetic evidence');imp(p,[r]);p.locator('button[data-v6="scan-tab"][data-key="analysis"]').click();key=p.evaluate('scanGroupSelected');assert p.evaluate('scanAnalysis(scanGroupSelected).groups[0].status')=='数值门禁通过';hit(p,'scan-retest');assert p.evaluate('W.rows[0].repeat')==3;assert p.evaluate('W.rows[0].input_len')==522240;sid=create(p)[0];open_suite(p,sid);r=payload(p,sid);r.update(e2e=8,max_sequence_truncation='verified_no_truncation',max_sequence_evidence='QA_ONLY synthetic evidence');imp(p,[{**r,'run_id':'QA-C-'+str(i)} for i in range(3)]);p.locator('button[data-v6="scan-tab"][data-key="analysis"]').click();assert p.evaluate('scanGroupSelected')==key;hit(p,'scan-confirm');
  for k in ['env','steady','cache','goodput']:p.locator('#scan-ev-'+k).check()
  p.locator('#scan-evidence-note').fill('QA_ONLY mock evidence');p.locator('#drawerfoot button[data-v6="scan-confirm-now"]').click();p.wait_for_function('PL07.visibleCount===1');assert p.evaluate('DB.results.length')==5;print('PASS W12 missing length evidence blocks final; verified declaration plus independent retests and existing gates publishes one final',flush=True);p.close()
 assert not errors,errors;b.close()
