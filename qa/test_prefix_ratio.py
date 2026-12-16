"""V1.0.9.2 browser acceptance. All writes stay in isolated workspaces."""
import argparse
import csv
from functools import partial
from http.server import ThreadingHTTPServer
from io import BytesIO, StringIO
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from wsgiref.simple_server import make_server
import zipfile

from playwright.sync_api import sync_playwright

from test_workload_catalog import choose_cases, ROOT, QuietFiles, QuietWSGI, go, running, wizard
from serve_shared import make_app
from shared_store import WorkspaceStore

PREFIX = "公共前缀比例(0-1)"


def download_bytes(page, action):
    with page.expect_download() as event:
        action()
    return Path(event.value.path()).read_bytes()


def export_rows(page, action):
    return list(csv.DictReader(StringIO(download_bytes(page, action).decode("utf-8-sig"))))


def verify_catalog(page):
    go(page, "cases")
    assert not page.get_by_text("复用率目标", exact=False).count()
    rows = export_rows(page, lambda: page.get_by_role("button", name="导出31个评价点").click())
    by_case = {row["Case ID"]: row for row in rows}
    assert [by_case[case][PREFIX] for case in ("C03", "C11", "P06", "D01")] == ["0", "0.9", "0.9", ""]
    assert all(name not in rows[0] for name in ("目标缓存条件(%)", "目标复用率(%)", "prefix_ratio"))
    assert [row["Case ID"] for row in rows][10:15] == ["C11", "C12", "C13", "C14", "P01"]
    assert "不适用" in page.locator('tr:has([data-key="D01"])').first.inner_text()
    print("PASS AT01–AT03 and AT07–AT08: standard PD/P/D, one field, ordered cases", flush=True)


def change_prefix(page, field, value):
    field.fill(str(value))
    field.dispatch_event("change")


def make_dual_suite(page):
    go(page, "design")
    wizard(page, "new-draft")
    choose_cases(page,"C03","C11")
    wizard(page, "next")
    wizard(page, "next")
    page.locator("#w-product_combination").select_option("双机灵衢")
    wizard(page, "next")
    assert len(page.evaluate("W.paths")) == 2
    wizard(page, "next")
    assert page.evaluate("W.rows.map(r=>r.prefix_ratio)") == [0, 0.9]
    assert not page.get_by_text("目标复用/KV %", exact=True).count()
    uid = page.evaluate("W.rows.find(r=>r.case_id==='C11').uid")
    field = page.locator(f'input[data-edit="prefix_ratio"][data-id="{uid}"]')
    for number in (-0.1, 1.01, 0, 1, 0.3):
        change_prefix(page, field, number)
        errors = page.evaluate("validateRows(W.rows).errors")
        assert bool(errors) == (number < 0 or number > 1), errors
    assert page.evaluate("catalogCase('C11').prefix_ratio") == 0.9
    wizard(page, "next")
    assert page.get_by_role("cell",name="0.3",exact=True).count() == 1
    wizard(page, "next")
    for route in ("MA_SERVICE", "ASCEND_NATIVE"):
        page.locator("#suite109-" + route).fill("QA PREFIX " + route)
    wizard(page, "create-suite")
    suites = page.evaluate("W.generated.map(suiteOf)")
    assert {s["route"] for s in suites} == {"ASCEND_NATIVE", "MA_SERVICE"}
    assert len({s["group"] for s in suites}) == 1
    for suite in suites:
        assert [r["prefix_ratio"] for r in suite["rows"]] == [0, 0.3]
        assert all("target_cache" not in r and "design_prefix_ratio" not in r for r in suite["rows"])
        assert suite["rows"][1]["derived"]
    ma = next(s for s in suites if s["route"] == "MA_SERVICE")
    archive = download_bytes(page, lambda: page.evaluate("(id)=>exportSuite(suiteOf(id),'zip')", ma["id"]))
    with zipfile.ZipFile(BytesIO(archive)) as package:
        conf = package.read("tests.conf").decode()
        rows = list(csv.reader(line for line in conf.splitlines() if line and not line.startswith("#")))
        assert len(rows) == 2 and all(len(row) == 14 for row in rows)
        assert rows[1][7] == "0.3"
        policy = json.loads(package.read("slo_policy.json"))
        assert policy["cases"][1]["prefix_ratio"] == 0.3
        assert "target_cache_pct" not in policy["cases"][1]
        assert "cache_tolerance" not in policy["formal_policy"]
    print("PASS AT04–AT06 and AT10: edit/confirm/freeze, endpoints, dual path, real CONF ZIP", flush=True)
    return ma, next(s for s in suites if s["route"] == "ASCEND_NATIVE"), archive


def inspect_template(page, suite):
    template = export_rows(page, lambda: page.evaluate("(id)=>templateFor(suiteOf(id),'csv')", suite["id"]))
    assert len(template[0]) == 48
    assert template[1][PREFIX] == "0.3"
    assert "目标缓存条件(%)" not in template[0]
    assert "实际缓存复用率(%)" in template[0]


def measurement(row, identity):
    return {
        "runtime_name":row["name"], "case_id":row["case_id"], "run_id":identity,
        "actual_input":row["input_len"], "actual_output":row["output_len"],
        "total_req":row["data_num"], "max_concurrency":row["concurrency"],
        "ttft_avg_ms":3400, "tpot_avg_ms":15, "qps":2.2, "output_tps":2200,
        "actual_cache_rate":0.42,
    }


def preview(page, rows, name):
    page.locator("#result-file").set_input_files({
        "name":name, "mimeType":"application/json", "buffer":json.dumps(rows).encode(),
    })
    page.wait_for_function("importStage!==null")
    return page.evaluate("importStage.preview")


def check_import_identities(page, suite, original):
    """Inspect both download generations and a real-looking external number, without writing."""
    result = page.evaluate("""([id,raw])=>{
      const suite=suiteOf(id);
      const inspect=rows=>validateImport(suite,rows,'qa.json',stableHash(JSON.stringify(rows)));
      const batch=inspect([raw, {...raw,qps:4}, {...raw,run_id:'QA-DISTINCT'}]);
      const unnumbered=inspect([{...raw,run_id:''}])[0];
      const looksLikeSystem=inspect([{...raw,run_id:'RUN-000001'}])[0];
      const duplicate=inspect([raw,raw]);
      return {counts:importActions(batch),conflicts:batch.map(r=>!r.valid&&!!r.errors.length),
        ordinary:unnumbered.valid&&unnumbered.identity.startsWith('FILE:')&&!unnumbered.run,
        external:looksLikeSystem.valid&&looksLikeSystem.identity==='RUN:RUN-000001',
        duplicate:duplicate[0].valid&&duplicate[1].duplicate&&!duplicate[1].valid};
    }""", [suite["id"], original])
    assert all(result[k] for k in ("ordinary", "external", "duplicate")), result
    assert result["conflicts"] == [True, True, False], result
    assert [result["counts"][k] for k in ("n", "errors", "duplicates")] == [1, 2, 0]


def check_result_download(page, suite):
    record = page.evaluate("DB.results.at(-1)")
    assert record["validationWarnings"] and record["note"] == ""
    rows = export_rows(page, lambda: page.evaluate("id=>suiteResultExport(suiteOf(id))", suite["id"]))
    assert rows and all(row["导出类型"] == "LAB完整测试结果" for row in rows)
    assert {row["Run ID"] for row in rows} == {"QA-ZERO", "QA-CONFLICT"}
    assert all(row["系统测试记录编号"] != row["Run ID"] for row in rows)
    legacy = [dict(r) for r in rows]
    for r in legacy:
        del r["导出类型"]
        r["Run ID"] = r.pop("系统测试记录编号")
    for batch in (rows, legacy):
        checks = page.evaluate("""([id,rows])=>validateImport(suiteOf(id),rows,'download.csv','new')
          .map(r=>!r.valid && r.errors.some(message=>message.includes('导出表')))""", [suite["id"], batch])
        assert all(checks), checks
    print("PASS import identity, conflict quarantine, legacy and current downloads", flush=True)


def backfill(page, suite):
    inspect_template(page, suite)
    go(page, "results")
    wizard(page, "open-suite", suite["id"])
    first, second = suite["rows"]
    old = measurement(first, "QA-ZERO")
    check_import_identities(page, suite, old)
    old["目标缓存条件(%)"] = 0
    report = measurement(second, "QA-CONFLICT")
    report[PREFIX] = 0.9
    staged = preview(page, [report], "QA_ONLY_conflict.json")
    assert staged[0]["prefixConflict"]["expected"] == 0.3 and not staged[0]["valid"]
    assert page.get_by_role("button", name="保存配置异常").is_enabled()
    wizard(page, "commit-import")
    saved = page.evaluate("DB.imports.at(-1)")
    assert saved["accepted"] == 0 and saved["issues"][0]["raw"] == report
    assert page.evaluate("(id)=>resultsFor(suiteOf(id)).length", suite["id"]) == 0
    assert all(button.is_disabled() for button in page.locator('[data-v6="publish"]').all())

    report.pop(PREFIX)
    assert preview(page, [report], "QA_ONLY_empty_retry.json")[0]["prefixConflict"]
    wizard(page, "cancel-import")
    report["公共前缀比例(0~1)"] = 0.3
    staged = preview(page, [old, report], "QA_ONLY_verified.json")
    assert all(row["valid"] for row in staged), staged
    wizard(page, "commit-import")
    saved = page.evaluate("(id)=>resultsFor(suiteOf(id))", suite["id"])
    check_result_download(page, suite)
    assert {row["caseId"]:row["prefix_ratio"] for row in saved} == {"C03":0, "C11":0.3}
    assert page.evaluate("DB.imports.at(-2).issues[0].raw['公共前缀比例(0-1)']") == 0.9
    rows = export_rows(page, lambda: page.locator('[data-v6="export-suite-results"]').click())
    assert {row["Case ID"]:row[PREFIX] for row in rows} == {"C03":"0", "C11":"0.3"}
    assert not any("设计值" in key for key in rows[0])
    prior = next(row for row in saved if row["caseId"] == "C03")
    late = {**old, PREFIX:0.9}
    assert preview(page,[late],"QA_ONLY_late_conflict.json")[0]["prefixConflict"]
    wizard(page,"commit-import")
    assert not page.evaluate("(id)=>canPublishRun103(DB.results.find(r=>r.id===id))",prior["id"])
    checked = {**old, PREFIX:0}
    correction = preview(page,[checked],"QA_ONLY_late_verified.json")[0]
    assert correction["duplicate"] and correction["prefixVerified"] and not correction["errors"]
    wizard(page,"commit-import")
    assert page.evaluate("(run)=>JSON.stringify(DB.results.find(r=>r.id===run.id))===JSON.stringify(run)",prior)
    assert page.evaluate("(id)=>canPublishRun103(DB.results.find(r=>r.id===id))",prior["id"])
    wizard(page, "publish")
    page.locator('[data-v6="publish-now"]').click()
    print("PASS AT11: current/old backfill aliases, prior conflict evidence, zero inheritance and publication gate", flush=True)
    return {row["caseId"]:row["id"] for row in saved}


def query(page, ids):
    go(page, "history")
    table = page.locator('table[data-t108-id="baseline-query"]')
    header = table.locator('th[data-t108-field="prefixRatio"]')
    header.get_by_role("button", name="筛选 " + PREFIX).click()
    page.get_by_label("下界", exact=True).fill("0.3")
    page.get_by_label("上界", exact=True).fill("0.3")
    page.get_by_role("button", name="应用", exact=True).click()
    assert table.locator(f'tr[data-t108-row="{ids["C11"]}"]').count() == 1
    assert table.locator(f'tr[data-t108-row="{ids["C03"]}"]').count() == 0
    rows = export_rows(page, lambda: page.locator('[data-b7="export"]').click())
    assert [row[PREFIX] for row in rows if row["原始来源"] == "QA_ONLY_verified.json"] == ["0.3"]


def verify_scan(page, ma, peer):
    cases = page.evaluate("""([ma,peer])=>{
      const s=clone(ma), pairCase=clone(peer.rows[1]);
      s.profile.mode='slo';s.id='QA-SCAN';
      const c={...s.rows[1],searchGroup:'QA_SCANGROUP',scanAxis:'concurrency'};
      const d={...c,name:c.name+'_other',prefix_ratio:0.9};
      s.rows=[c,d];
      const values={ttft_p90:5,tpot_p90:5,success_rate:1,joint_slo_rate:1,
        actual_input:c.input_len,actual_output:c.output_len,total_req:c.data_num,
        max_concurrency:c.concurrency,request_rate:c.request_rate,e2e:20,qps:1};
      const run={suiteId:s.id,name:c.name,values,externalRun:'QA-SCAN-1'};
      const e={s,c};
      const next=scanCheck(e,run).state;
      const legacy=clone(s);delete legacy.profile.prefixContract;
      const oldRow={...c,target_cache:90};
      legacy.rows[0]=oldRow;
      const historical=scanCheck({s:legacy,c:oldRow},{...run,values:{...values,actual_cache_rate:.30}}).state;
      const shareA={name:ma.rows[1].name},shareB={name:pairCase.name};
      const both=pairMismatch105(ma,peer,shareA,shareB);
      const changed={...peer,rows:[peer.rows[0],{...pairCase,prefix_ratio:.9}]};
      return [next,historical,groupFor(s,c)!==groupFor(s,d),
        trajectoryRunMatches(e,{...run,prefix_ratio:.9}),both,pairMismatch105(ma,changed,shareA,shareB)];
    }""", [ma,peer])
    assert cases == ["PASS", "FAIL", True, False, False, True], cases
    print("PASS AT09/AT12: independent scan groups, old threshold preserved, new gate, dual-path comparability and query", flush=True)


def verify_load_revision(context, base, suite, ids):
    admin=context.new_page()
    admin.goto(base+"/admin.html?view=workloads")
    admin.locator('[data-workload="edit"][data-key="W06"]').click()
    field=admin.locator("#wl-prefix_ratio")
    assert field.input_value() == "0.9"
    field.fill("0.5")
    admin.locator('[data-workload="preview"]').click()
    admin.locator('[data-workload="save"]').click()
    values=admin.evaluate("""([suiteId,runId])=>{
      const next=catalogCases().find(c=>c['基础负载ID']==='W06'&&c['测试方式']==='完整PD');
      const suite=suiteOf(suiteId),run=DB.results.find(r=>r.id===runId);
      return [next.prefix_ratio,catalogCase('C11').prefix_ratio,
        suite.rows[1].prefix_ratio,resultPrefixRatio(suite,run),isBaselinePublished103(run)];
    }""",[suite["id"],ids["C11"]])
    assert values == [0.5,0.9,0.3,0.3,True], values
    print("PASS AT13: changing W06 to 0.5 keeps old Case 0.9 and frozen Run/baseline 0.3",flush=True)


def verify_archived_conf(context, base, suite, archive):
    page = context.new_page()
    page.goto(base)
    page.evaluate("""id=>{
      const suite=suiteOf(id);
      suite.rows[1].prefix_ratio=null;
      persist();
    }""", suite["id"])
    admin = context.new_page()
    admin.goto(base+"/admin.html?view=review")
    # This is an isolated synthetic archive using the real export with suite identity.
    admin.locator("#archived-prefix-conf").set_input_files({
        "name":"QA_ONLY_verified_CONF.zip","mimeType":"application/zip","buffer":archive,
    })
    admin.wait_for_function("DB.prefixConfEvidence?.length===1 || document.querySelector('#toast').innerText.includes('登记失败')")
    assert admin.evaluate("DB.prefixConfEvidence?.length===1"), admin.locator('#toast').inner_text()
    resolved = admin.evaluate("""id=>{
      const s=suiteOf(id),row=s.rows[1];
      const run={name:row.name,raw:{'公共前缀比例(%)':'90%'}};
      const throughConf=resultPrefixRatio(s,run);
      const repeat=resultPrefixRatio(s,run);
      const throughFrozen=resultPrefixRatio({...s,rows:[s.rows[0],{...row,prefix_ratio:0}]},run);
      const percent=resultPrefixRatio({...s,id:'QA-GAP'},run);
      const unknown=resultPrefixRatio({...s,id:'QA-GAP'},{name:row.name,raw:{
        target_cache:90,'PrefixCache(%)':90,actual_cache_rate:.9}});
      const pureD=resultPrefixRatio({...s,rows:[{...row,phase:'纯D',prefix_ratio:1}]},run);
      return [throughConf,repeat,row.prefix_ratio,throughFrozen,percent,unknown,pureD,DB.prefixConfEvidence[0].rows[0].source];
    }""", suite["id"])
    assert resolved == [0.3,0.3,None,0,0.9,None,None,"QA_ONLY_verified_CONF.zip"], resolved
    admin.locator('#archived-prefix-conf').set_input_files({
        'name':'QA_ONLY_verified_CONF.zip','mimeType':'application/zip','buffer':archive,
    })
    admin.wait_for_function("document.querySelector('#toast').innerText.includes('前缀证据已登记')")
    assert admin.evaluate('DB.prefixConfEvidence[0].rows.length') == 1
    print("PASS AT14–AT15: frozen→historical CONF→explicit percent; zero, unknown and pure D", flush=True)


def verify_old_backups(browser, base, files):
    for file in files:
        content=file.read_bytes()
        source=json.loads(content)
        with browser.new_context() as context:
            page=context.new_page()
            page.on("dialog",lambda message:message.accept())
            page.goto(base+"/admin.html?view=review")
            page.locator('button[data-v6="restore"]').click()
            page.locator("#restore-file").set_input_files(str(file))
            page.wait_for_function("(n)=>DB.suites.length===n",arg=len(source["suites"]))
            initial=page.evaluate("()=>({suites:DB.suites,results:DB.results,imports:DB.imports,audit:DB.audit,trash:DB.trash,releases:DB.baselineReleases,fingerprints:DB.suites.map(configFingerprint105)})")
            assert [s["rows"] for s in initial["suites"]] == [s["rows"] for s in source["suites"]]
            assert initial["results"] == source["results"]
            assert initial["audit"] == source["audit"]
            assert initial["trash"] == source["trash"]
            assert initial["releases"] == source["baselineReleases"]
            assert initial["imports"] == source["imports"]
            page.reload()
            assert page.evaluate("DB.suites.map(configFingerprint105)") == initial["fingerprints"]
        assert file.read_bytes() == content
        print(f"PASS restore {file.name}: {len(source['suites'])} suites / {len(source['results'])} runs exact",flush=True)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workspace", type=Path, action="append", default=[])
    args=parser.parse_args()
    server=ThreadingHTTPServer(("127.0.0.1",0),partial(QuietFiles,directory=str(ROOT/"dist")))
    with running(server) as base, sync_playwright() as playwright:
        browser=playwright.chromium.launch(executable_path=os.getenv("PLAYWRIGHT_CHROMIUM_EXECUTABLE"),headless=True)
        with browser.new_context(accept_downloads=True,viewport={"width":1600,"height":950}) as context:
            page=context.new_page()
            page.set_default_timeout(10000)
            errors=[]
            page.on("pageerror",lambda error:errors.append(str(error)))
            page.goto(base)
            verify_catalog(page)
            suite, peer, archive = make_dual_suite(page)
            ids=backfill(page,suite)
            query(page,ids)
            verify_scan(page,suite,peer)
            verify_load_revision(context,base,suite,ids)
            saved=page.evaluate("JSON.parse(JSON.stringify(DB))")
            verify_archived_conf(context,base,suite,archive)
            assert not errors,errors
        verify_old_backups(browser,base,args.workspace)
        with TemporaryDirectory(prefix="lab-prefix-shared-") as folder:
            store=WorkspaceStore(Path(folder)/"test.sqlite")
            store.save(0,saved,admin=True,seed=True)
            shared=make_server("127.0.0.1",0,make_app(store,ROOT/"dist"),handler_class=QuietWSGI)
            with running(shared) as url, browser.new_context(accept_downloads=True) as context:
                page=context.new_page()
                page.goto(url)
                query(page,ids)
        browser.close()
    print("PASS shared SQLite/HTTP projection and query",flush=True)


if __name__=="__main__":
    main()
