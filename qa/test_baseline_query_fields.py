"""Acceptance checks for read-only load fields on the baseline workbench."""
import argparse
import csv
from contextlib import ExitStack
from copy import deepcopy
from http.server import ThreadingHTTPServer
import io
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

from playwright.sync_api import sync_playwright

from shared_store import WorkspaceStore, empty_workspace
from test_baseline_governance import EVIDENCE, fixture_run, fixture_suite, scan_fixture
from test_v1093_config import actual_service, new_context, request_ok
from test_workload_catalog import QuietFiles, running


ROOT = Path(__file__).resolve().parents[1]
STORAGE = "performance-lab-v06-20261205"
FIELDS = (
    "model version scene phase path input output prefixRatio n c rate prefixCount product device deploy "
    "pi di pc dc cards quant parallel context cttft ctpot ain aout configured sysc ttft ttft90 tpot tpot90 "
    "time in perin out perout total pertotal qps reqIn reqOut prefill success joint actualcache config features "
    "caseid dataType goodput status source baselineSource baselineEvidence maxSequenceContext maxSequenceReserve "
    "maxSequenceLengthStatus"
).split()
TABLE = 'table[data-t108-id="baseline-query"]'
COMPARE = 'table[data-t108-id="baseline-compare"]'
RATE, COUNT = "请求速率(req/s)", "前缀数量"


def fixture_pair(name, count, *, rate=0, raw=None, binding=None, phase="完整PD", total=800, route="MA_SERVICE"):
    suite = fixture_suite("TS-QA-" + name, route=route, mode="slo" if binding else "fixed")
    suite.update(standard="Unified", created="2026-12-09T00:00:00Z")
    row = suite["rows"][0]
    row.update(name="CASE-" + name, phase=phase, prefix_num=count, prefix_ratio=.3, data_num=total,
               request_rate=rate if rate is not None else 2)
    kwargs = {}
    if binding is not None:
        kwargs.update(baselineBinding={**row, **binding}, baselineSource="QA 已核对的外部执行记录",
                      publicationKind="existing")
    run = fixture_run(name, suite, configVersion="1.0", file="QA.xlsx",
                      values={"qps":5.67, "request_rate":rate, "total_req":total, "max_concurrency":64},
                      raw={} if raw is None else raw, **kwargs)
    return suite, run


def old_fixture():
    pairs = [fixture_pair(f"BASE-{i:02d}", 0 if i in (0, 60) else 1, total=800+i) for i in range(62)]
    pairs += [
        fixture_pair("COUNT-32", 32, rate=1.125, raw={"请求频率(req/s)":"1.125", "计划请求速率(req/s)":2}),
        fixture_pair("COUNT-320", 320, raw={"Request-rate":0, "请求速率（req/s）":"0"}),
        fixture_pair("GROUPED-NUMBER", 1, rate=1125.5, raw={"Request-rate":"1,125.5"}),
        fixture_pair("PLAN", None, rate=None, raw={"计划请求速率(req/s)":2}),
        fixture_pair("BOUND", 1, rate=None, binding={"request_rate":2.5, "prefix_num":None}),
        fixture_pair("DIFFER", 1, rate=1.8, raw={"请求速率":1.8}, binding={"request_rate":2, "prefix_num":1}),
        fixture_pair("ALIASES", 1, rate=1.8, raw={"请求速率":1.8, "Request-rate":2}),
        fixture_pair("COUNT-CONFLICT", 1, raw={"公共前缀数量":32}),
        fixture_pair("INVALID", -1, rate=None, raw={"request_rate":"-2"}),
        fixture_pair("D-NA", "不适用", phase="纯D", rate=None, raw={"请求速率":"N/A"}),
        fixture_pair("D-EMPTY", None, phase="纯D"),
        fixture_pair("D-RECORDED", 1, phase="纯D"),
        fixture_pair("NORMAL", 1),
    ]
    pairs[-1][0]["rows"][0].update(dataset_type="normal", prefix_ratio=0)
    state = empty_workspace()
    state["suites"] = [suite for suite, _ in pairs]
    state["results"] = [{**run, "published":True} for _, run in pairs]
    return state


def read_column(page, table, key, run):
    return page.locator(table).evaluate("""(t,[field,id])=>{
      const th=t.querySelector('th[data-t108-field="'+field+'"]');
      return t.querySelector('tr[data-t108-row="'+id+'"]')?.cells[th.cellIndex].textContent.trim();
    }""", [key, run])


def export_query(page):
    from test_prefix_ratio import download_bytes
    content = download_bytes(page, lambda: page.locator('#content button[data-b7="export"]').click())
    return list(csv.DictReader(io.StringIO(content.decode("utf-8-sig"))))


def load_rows(page):
    return page.evaluate("""()=>Object.fromEntries(v7rows().map(r=>[r.key, {
      prefix:r.prefixCount,rate:r.rate,dataType:r.dataType,e:r.loadEvidence
    }]))""")


def read_only_resolution(page):
    result = page.evaluate("""()=>{
      const db=DB, cache=V7_CACHE, older=clone(DB.suites[0]), current=clone(older);
      const run=clone(DB.results[0]);
      const fact={key:run.id, path:older.route, r:{__result:run.id,__suite:older.id}};
      current.version='1.1';
      current.rows[0].prefix_num=999;
      const runOld={...run,configVersion:'V1.0',configFingerprint:configFingerprint105(older)};
      const resolve=(r=runOld,f=fact,s=[current,older])=>baselineLoadEvidence(f,r,current,s,new Map()).prefixCount;
      const bound={...older.rows[0],name:'BL-' + run.id,linkedExecutionName:run.name,prefix_num:1};
      const linkedRun={...runOld,baselineBinding:bound,baselineSource:'QA 已有摸高归类'};
      const resolveLink=(newBinding,snapshot=older)=>resolve({...linkedRun,configFingerprint:null,
        baselineBinding:newBinding},fact,[snapshot]);
      try {
        DB={...db,suites:[older],results:[run,{...run,id:'LINK-2',sourceKey:'legacy:7'}]};
        run.sourceKey='legacy:7';
        const legacy=baselineLoadRows([{...fact,key:'legacy:7',r:{}}])[0];
        const exact=baselineLoadRows([fact])[0];
        const dangling=baselineLoadRows([{...fact,key:'legacy:7',r:{__result:'absent'}}])[0];
        return {
          historic:resolve().value, justVersion:resolve({...runOld,configFingerprint:null}).value,
          justHash:resolve({...runOld,configVersion:null}).value,
          unproven:resolve({...runOld,configVersion:null,configFingerprint:null}).status,
          wrongHash:resolve({...runOld,configFingerprint:'bad'}).status,
          duplicateVersion:resolve(runOld,fact,[older,clone(older)]).status,
          malformedSnapshot:resolve(runOld,fact,[{...older,rows:undefined}]).status,
          wrongSuite:resolve(runOld,{...fact,r:{__result:run.id,__suite:'other'}}).status,
          wrongRoute:resolve(runOld,{...fact,path:'ASCEND_NATIVE'}).status,
          wrongName:resolve({...runOld,name:'other'}).status,
          wrongCase:resolve({...runOld,caseId:'other'}).status,
          conflictVersion:resolve({...runOld,raw:{config_version:'1.1'}}).status,
          linkedCount:resolve(linkedRun).value,
          linkedZero:resolveLink({...bound,prefix_num:0}).value,
          wrongLink:resolveLink({...bound,linkedExecutionName:'other'}).status,
          wrongLinkCase:resolveLink({...bound,case_id:'other'}).status,
          missingLinkRow:resolveLink(bound,{...older,rows:[]}).status,
          duplicateLinkRow:resolveLink(bound,{...older,rows:[older.rows[0],older.rows[0]]}).status,
          legacy:legacy.prefixCount, exact:exact.prefixCount, dangling:dangling.prefixCount,
        };
      } finally {DB=db; V7_CACHE=cache;}
    }""")
    assert [result[k] for k in ("historic","justVersion","justHash","exact")] == [0,0,0,0], result
    assert all(result[k] == "unknown" for k in (
        "unproven","wrongHash","duplicateVersion","malformedSnapshot","wrongSuite","wrongRoute","wrongName","wrongCase",
        "conflictVersion","wrongLink","wrongLinkCase","missingLinkRow","duplicateLinkRow"
    )), result
    assert [result["linkedZero"],result["linkedCount"]] == [0,1], result
    assert result["legacy"] is None and result["dangling"] is None, result
    print("PASS AT-08/09/10 historical snapshot, fingerprints, unique identity and binding rules", flush=True)


def filter_load(page, key, *, state="", lower=None, upper=None):
    page.locator(f'{TABLE} th[data-t108-field="{key}"] button[data-t108-filter]').click()
    menu = page.get_by_role("dialog", name="列筛选 " + (COUNT if key == "prefixCount" else RATE))
    menu.get_by_label("空值条件").select_option(state)
    if lower is not None:
        menu.get_by_label("下界").fill(str(lower))
    if upper is not None:
        menu.get_by_label("上界").fill(str(upper))
    menu.get_by_role("button", name="应用", exact=True).click()


def test_offline(browser, stack, previous):
    served = [previous or ROOT/"dist"]
    class Files(QuietFiles):
        def __init__(self,*args,**kwargs):
            super().__init__(*args, directory=str(served[0]), **kwargs)
    base = stack.enter_context(running(ThreadingHTTPServer(("127.0.0.1",0), Files)))
    state = old_fixture()
    errors = []
    ctx = new_context(stack,browser,errors)
    ctx.add_init_script(f"""
        if (location.origin === {json.dumps(base)} && !localStorage.getItem({json.dumps(STORAGE)})) {{
            localStorage.setItem({json.dumps(STORAGE)}, {json.dumps(json.dumps(state))});
        }}
    """)
    page = ctx.new_page()
    assert page.goto(base+"/index.html?view=history").ok
    if previous:
        page.evaluate("()=>{t108Prefs.widths['baseline-query']={rate:150,config:180}; t108Prefs.filters['baseline-query']={rate:{kind:'number',min:'0'}}; t108Save();}")
        served[0] = ROOT/"dist"
        page.reload()
        assert page.evaluate("()=>[t108Prefs.widths['baseline-query'].rate,t108Prefs.widths['baseline-query'].config,t108Prefs.filters['baseline-query'].rate.min]")==[150,180,"0"]
        page.locator('[data-t108-bar="baseline-query"] [data-t108-clear]').click()
    query = page.locator(TABLE)
    fields = query.locator("thead th").evaluate_all("(cells)=>cells.map(n=>n.dataset.t108Field)")
    assert fields == FIELDS, fields
    assert query.locator('th[data-t108-field="rate"]').inner_text().count(RATE)==1
    original = page.evaluate("()=>localStorage.getItem(STORAGE)")
    facts = load_rows(page)
    for name,expected in {"BASE-00":(0,0),"BASE-01":(1,0),"COUNT-32":(32,1.125),"COUNT-320":(320,0),
                          "GROUPED-NUMBER":(1,1125.5),
                          "PLAN":(None,None),"BOUND":(None,2.5),"DIFFER":(1,1.8),
                          "ALIASES":(1,None),"COUNT-CONFLICT":(None,0),"INVALID":(None,None),
                          "D-NA":(None,None),"D-EMPTY":(None,0),"D-RECORDED":(1,0),"NORMAL":(1,0)}.items():
        assert (facts[name]["prefix"],facts[name]["rate"]) == expected, (name,facts[name])
    assert facts["BOUND"]["e"]["rate"]["source"]=="已有基线绑定"
    assert facts["DIFFER"]["e"]["rate"]["status"]=="conflict"
    assert facts["ALIASES"]["e"]["rate"]["status"]=="conflict"
    assert facts["COUNT-CONFLICT"]["e"]["prefixCount"]["status"]=="conflict"
    assert facts["INVALID"]["e"]["rate"]["status"]=="invalid"
    assert facts["D-NA"]["e"]["prefixCount"]["status"]=="notApplicable"
    assert facts["D-EMPTY"]["e"]["prefixCount"]["status"]=="unknown"
    print("PASS AT-01/02/03/04/05/06/07/11 query headers and typed evidence", flush=True)
    read_only_resolution(page)

    filter_load(page,"prefixCount",lower=0,upper=0)
    assert query.locator("tbody tr[data-t108-row]").evaluate_all("rows=>rows.map(r=>r.dataset.t108Row)")==["BASE-00","BASE-60"]
    filter_load(page,"prefixCount",state="na")
    assert read_column(page,TABLE,"prefixCount","D-NA")=="不适用"
    assert not query.locator('tr[data-t108-row="D-EMPTY"]').count()
    filter_load(page,"prefixCount",state="empty")
    assert query.locator('tr[data-t108-row="D-EMPTY"]').count()
    assert not query.locator('tr[data-t108-row="D-NA"]').count()
    page.locator('[data-t108-bar="baseline-query"] [data-t108-clear]').click()
    query.locator('button[data-b7="sort"][data-k="prefixCount"]').click()
    assert page.evaluate("v7queryRows()[0].prefixCount") == 0
    query.locator('button[data-b7="sort"][data-k="prefixCount"]').click()
    assert page.evaluate("v7queryRows()[0].prefixCount") == 320
    assert page.evaluate("v7queryRows().at(-1).prefixCount") is None
    width = query.locator('[data-t108-resize="prefixCount"]')
    width.focus()
    width.press("ArrowRight")
    assert page.evaluate("t108Prefs.widths['baseline-query'].prefixCount") > 0
    page.reload()
    assert page.evaluate("t108Prefs.widths['baseline-query'].prefixCount") > 0
    filter_load(page,"rate",lower=0,upper=0)
    page.locator('button[data-b7="next"]').click()
    filtered = export_query(page)
    assert len(filtered)>50 and all(row[RATE]=="0" for row in filtered)
    page.locator('[data-t108-bar="baseline-query"] [data-t108-clear]').click()
    rows = export_query(page)
    assert len(rows)==len(facts) and len(rows[0])==58 and "特性开关" not in rows[0]
    headers = query.locator("thead th").evaluate_all("nodes=>nodes.map(t108Title)")
    assert list(rows[0])==[h for h in headers if h!="特性开关"]
    assert sum(row[COUNT]=="不适用" for row in rows)==1
    assert any(row[RATE]=="1.125" and row[COUNT]=="32" for row in rows)
    assert any(row[RATE]=="2.5" and row[COUNT]=="" for row in rows)
    print("PASS AT-12/13 numeric filters, separate states, preferences, sort and full CSV", flush=True)

    page.evaluate("()=>{B7.page=1;render();}")
    for action in ("config","feature"):
        query.locator(f'tr[data-t108-row="BASE-00"] button[data-b7="{action}"]').click()
        details=page.locator("#drawerbody").inner_text()
        assert RATE in details and COUNT in details and "冻结执行配置" in details and "结果报告" in details
        page.locator('#drawerfoot button[data-action="close-drawer"]').click()
    page.evaluate("()=>go('compare')")
    assert read_column(page,COMPARE,"prefixCount","BASE-00")=="0"
    page.locator(f'{COMPARE} tr[data-t108-row="BASE-00"] input').check()
    assert page.evaluate("B7.picked.has('BASE-00')")
    page.locator('button[data-b7="cmp-next"]').click()
    assert read_column(page,COMPARE,"prefixCount","BOUND")=="未知"
    assert read_column(page,COMPARE,"rate","DIFFER")=="1.8 · 证据冲突"
    page.locator('button[data-b7="case-compare"]').click()
    assert page.evaluate("S.view")=="caseCompare"
    assert page.evaluate("()=>localStorage.getItem(STORAGE)") == original
    assert not errors, errors
    print("PASS AT-14/15 read-only drawers, comparison, pagination and original workspace", flush=True)


def publish(store, operation, ids, **extra):
    params = {"operation":operation,"runIds":ids,**extra}
    preview = store.baseline({**params,"action":"preview"},admin=True)
    chosen = [{"runId":g["candidates"][0]["runId"],"expectedReleaseId":(g["current"] or {}).get("releaseId"),
               "reason":"QA fixture"} for g in preview["groups"]]
    assert len(chosen)==len(ids), preview
    return store.baseline({**params,"action":"commit","requestId":uuid4().hex,
                           "revision":preview["revision"],"choices":chosen},admin=True)


def test_shared(browser, stack, folder):
    fixed, run = fixture_pair("SHARED",1)
    external, old = fixture_pair("EXTERNAL",1, binding={"request_rate":0,"prefix_num":None},route="ASCEND_NATIVE")
    scan, repeats = scan_fixture("QA-FINAL",64)
    scan.update(standard="Unified",created="2026-12-09T00:00:00Z")
    scan["rows"][0]["prefix_num"]=32
    for r in repeats:
        r["configVersion"]="1.0"
    state=empty_workspace()
    state.update(suites=[fixed,external,scan],results=[run,old,*repeats])
    database=folder/"query.sqlite"
    store=WorkspaceStore(database)
    store.save(0,state,admin=True,seed=True)
    publish(store,"publish",["SHARED","EXTERNAL"])
    publish(store,"final",[repeats[1]["id"]],evidence=EVIDENCE)
    before=store.get(admin=True)
    with actual_service(folder,database) as (public, local, admin, _):
        errors=[]
        ctx=new_context(stack,browser,errors)
        attempted=[]
        def readonly(route):
            if route.request.method not in {"GET","HEAD"}:
                attempted.append(route.request.method)
                route.abort()
            else:
                route.continue_()
        ctx.route("**/*",readonly)
        page=ctx.new_page()
        for base,mode in ((public,"public"),(local,"local")):
            assert page.goto(base+"/?view=history").ok
            assert page.evaluate("LAB_SHARED.mode")==mode
            rows=load_rows(page)
            assert set(rows)=={"SHARED","EXTERNAL",repeats[1]["id"]},rows
            assert rows["SHARED"]["prefix"]==1 and rows["EXTERNAL"]["prefix"] is None
            assert rows[repeats[1]["id"]]["prefix"]==32
            assert len({item["dataType"] for item in rows.values()})==3
        assert page.goto(admin+"/admin.html").ok
        assert page.evaluate("LC_ADMIN && LAB_SHARED.mode==='admin'")
        assert len(page.evaluate("v7rows()"))==3
        assert not attempted and not errors,(attempted,errors)
        current=request_ok(ctx,admin)
        assert {key:current[key] for key in ("revision","workspace")}==before
        publish(store,"withdraw",["SHARED"])
        assert page.goto(local+"/?view=history").ok
        assert "SHARED" not in load_rows(page)
        publish(store,"publish",["SHARED"])
        page.reload()
        assert load_rows(page)["SHARED"]["rate"]==0
    assert store.get(admin=True)["workspace"]["results"]==before["workspace"]["results"]
    with actual_service(folder,database,name="restart") as (public, _, _, _):
        assert page.goto(public+"/?view=history").ok
        assert load_rows(page)["SHARED"]["prefix"]==1
    print("PASS AT-16/17/18/19 published classes, SQLite read-only integrity, withdrawal and restart", flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--previous", type=Path, help="Directory with the previous HTML build for preference migration")
    args = parser.parse_args()
    with ExitStack() as stack:
        folder=Path(stack.enter_context(TemporaryDirectory(prefix="lab-query-qa-")))
        playwright=stack.enter_context(sync_playwright())
        browser=stack.enter_context(playwright.chromium.launch(executable_path=os.environ.get("PLAYWRIGHT_CHROMIUM_EXECUTABLE")))
        test_offline(browser,stack,args.previous.resolve() if args.previous else None)
        test_shared(browser,stack,folder)


if __name__=="__main__":
    main()
