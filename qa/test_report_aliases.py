"""Cross-check the installed header dictionary and XLSX import through the real UI."""
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from wsgiref.simple_server import make_server

from playwright.sync_api import sync_playwright
from shared_store import REPORT_HEADERS, WorkspaceStore
from test_workload_catalog import choose_cases, ROOT, QuietWSGI, go, make_app, running, wizard
from test_prefix_ratio import measurement


def run():
    with TemporaryDirectory() as directory, sync_playwright() as pw, pw.chromium.launch(
            executable_path=os.environ['PLAYWRIGHT_CHROMIUM_EXECUTABLE']) as browser:
        store = WorkspaceStore(Path(directory) / 'tested.sqlite')
        server = make_server('127.0.0.1', 0, make_app(store, ROOT/'dist'), handler_class=QuietWSGI)
        with running(server) as url:
            page = browser.new_page(viewport={'width': 1440, 'height': 960})
            errors = []
            page.on('pageerror', lambda e: errors.append(str(e)))
            page.on('dialog', lambda d: d.accept())
            page.set_default_timeout(12000)
            page.goto(url)
            assert page.evaluate('Object.fromEntries(reportHeaders)') == REPORT_HEADERS
            go(page, 'design')
            wizard(page, 'new-draft')
            choose_cases(page,'C03','C11')
            for _ in range(3):
                wizard(page, 'next')
            wizard(page, 'choose-mode', 'fixed')
            for _ in range(3):
                wizard(page, 'next')
            wizard(page, 'create-suite')
            assert page.evaluate('DB.suites.length') == 2, page.locator('#toast').inner_text()
            suite = page.evaluate("DB.suites.find(s=>s.route==='ASCEND_NATIVE')")
            sample = measurement(suite['rows'][0], 'QA-alias')
            sample.update(suite_id=suite['id'], route=suite['route'], request_rate=0,
                          prefix_num=0, actual_prefix_ratio=0)
            page.evaluate("id=>{selectedSuite=id;go('resultDetail')}", suite['id'])
            issues = page.evaluate("""raw=>{
                const s=suiteOf(raw.suite_id),fail=[];
                for (const [key,header,other,index] of [
                    ['actual_input','平均输入(Token)',23,0], ['actual_output','平均输出',17,1],
                    ['actual_prefix_ratio','实测公共前缀比例',.3,2], ['prefix_num','前缀数量(组)',5,3],
                    ['request_rate','请求速率',2,4], ['total_req','总请求数（个）',100,5],
                    ['max_concurrency','最大并发数(个)',10,6], ['suite_id','测试套ID','other',-1],
                    ['route','测试路径','MA',-1], ['runtime_name','运行名称','other',-1]
                ]){
                    for (const row of [{...raw,[header]:other},{[header]:other,...raw}]){
                        const record=validateImport(s,[row],'qa.csv','test')[0];
                        const baseline=lcExistingValidate(s,[{...row,baseline_source:'QA'}],'qa.csv','test')[0];
                        for (const item of [record,baseline]){
                            if(item.valid||!item.errors.some(e=>e.includes('同义列冲突')&&e.includes(header)&&e.includes(key)))
                                fail.push([key,'preview',item.errors]);
                        }
                        const r={...resultRevisionFields105(s),raw:row,values:metricValues(raw),
                            name:raw.runtime_name,suiteId:s.id,caseId:raw.case_id};
                        const cfg=runPlan(s,r);
                        if(index<0){
                            if(cfg.row)fail.push([key,'plan']);
                        }else{
                            const div=document.createElement('div');
                            div.innerHTML=runComparison(cfg,r,'完整PD');
                            const cells=div.querySelectorAll('tbody tr')[index].cells;
                            if(cells[2].textContent!=='待核'||cells[3].textContent!=='—')
                                fail.push([key,'history',cells[2].textContent,cells[3].textContent]);
                        }
                    }
                }
                // Planned columns never supply observed metrics. A new import must
                // additionally match the frozen case, even if every actual alias agrees.
                const plan=s.rows[0];
                const good={...raw,'测试路径':'昇腾','请求速率(req/s)':0,'总请求数(个)':String(raw.total_req),
                    '请求成功率(%)':95,success_rate:.95, '实际缓存复用率(%)':'42%', '系统并发数(个)':3,
                    '计划总请求数(个)':plan.data_num,'计划请求速率(req/s)':plan.request_rate,
                    '公共前缀比例(0-1)':plan.prefix_ratio};
                const observed=metricValues({...good,'计划总请求数(个)':900,'计划请求速率(req/s)':10});
                if(observed.total_req!==raw.total_req||observed.request_rate!==0)fail.push(['plan-as-actual']);
                for(const [header,value] of [['计划总请求数(个)',plan.data_num],['计划请求速率(req/s)',plan.request_rate]]){
                    const item=validateImport(s,[{...good,[header]:Number(value)+1}],'qa.csv','test')[0];
                    if(item.valid||!item.errors.some(e=>e.includes('回填与冻结不符')&&e.includes(header)))
                        fail.push(['frozen',header,item.errors]);
                }
                for (const row of [good,{total_req:'',...Object.fromEntries(Object.entries(good).filter(
                    ([k])=>k!=='total_req'))},{...good,'请求速率(req/s)':null}]){
                    const item=validateImport(s,[row],'qa.csv','test')[0];
                    if(!item.valid||item.values.total_req!==raw.total_req||item.values.request_rate!==0||
                        item.values.success_rate!==.95||item.values.actual_cache_rate!==.42)
                        fail.push(['agree',item.errors]);
                }
                return fail;
            }""", sample)
            assert not issues, issues
            print('PASS alias parity, reversed columns, empty, zero, units, baseline binding and historical display')

            before = store.get(admin=True)
            for first in (False, True):
                conflict = {'总请求数(个)': 100}
                sample_row = {**conflict, **sample} if first else {**sample, **conflict}
                matrix = [list(sample_row), list(sample_row.values())]
                if first:
                    good = {**sample_row, 'run_id':'QA-valid', '总请求数(个)':sample['total_req']}
                    matrix.append(list(good.values()))
                buf = bytes(page.evaluate("""async rows=>{
                    const x=xlsx8([['QA',rows]]);
                    return [...new Uint8Array(x instanceof Blob?await x.arrayBuffer():x)];
                }""", matrix))
                page.locator('#result-file').set_input_files({
                    'name':'QA.xlsx', 'mimeType':'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
                    'buffer':buf})
                page.wait_for_function("importStage!==null")
                preview = page.evaluate('importStage.preview')
                assert not preview[0]['valid'] and '同义列冲突' in page.locator('#content').inner_text()
                assert store.get(admin=True) == before
                if not first:
                    assert page.locator('[data-v6=commit-import]').first.is_disabled()
                    wizard(page, 'cancel-import')
                else:
                    assert preview[1]['valid'], preview[1]['errors']
                    wizard(page, 'commit-import')
            page.reload()
            after = store.get(admin=True)
            assert after['revision'] == before['revision'] + 1, page.locator('#toast').inner_text()
            state = after['workspace']
            assert len(state['results']) == 1 and state['results'][0]['externalRun'] == 'QA-valid'
            assert state['results'][0]['values']['total_req'] == sample['total_req']
            assert state['imports'][0]['accepted'] == state['imports'][0]['rejected'] == 1
            assert not errors, errors
            print('PASS XLSX conflict-only refusal, mixed valid row saved, rejected row recorded, SQLite reload')


if __name__ == '__main__':
    run()
