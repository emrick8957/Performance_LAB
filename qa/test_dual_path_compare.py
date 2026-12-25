"""DT01–22 comparison acceptance against real reads, local files and isolated publications."""
import csv
import io
import json
import os
from contextlib import ExitStack
from copy import deepcopy
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

from playwright.sync_api import sync_playwright

from dual_path_projection import LOAD, cell, projection
from shared_store import WorkspaceStore, config_fingerprint, empty_workspace
from test_baseline_governance import EVIDENCE, fixture_run, fixture_suite, scan_fixture
from test_v1093_config import actual_service
from test_workload_catalog import running


ROOT = Path(__file__).resolve().parents[1]
STORAGE = "performance-lab-v06-20261205"
PROBE = 'DO_NOT_EXPORT_PRIVATE_QA'
FIXED = 'FIXED-MA'
NATIVE = 'FIXED-NATIVE'
FINAL = 'FINAL-MA-1'


def fixture():
    suites, runs = [], []
    def add(suite_id, run_id, *, path="MA_SERVICE", cards=16, count=1, total=640,
            phase="完整PD", qps=5, ttft=100, tpot=20, external=False, **profile):
        suite = fixture_suite(suite_id, route=path, mode="slo" if external else "fixed",
                              cards=cards, pcards=cards//2, dcards=cards//2, **profile)
        row = suite["rows"][0]
        row.update(name="CASE-"+suite_id, data_num=total, concurrency=min(64,total), prefix_num=count, phase=phase)
        kwargs = {}
        if external:
            kwargs.update(baselineBinding={**row, 'origin':'已有基线归集；不属于计划执行档位'},
                          publicationKind="existing", baselineSource="核对样本")
        rate = {"qps":qps, "ttft_avg":ttft, "tpot_avg":tpot, "request_rate":0, "actual_input":123.5,
                "total_req":total-1, "max_concurrency":8, "output_tps_per_card":100 if path=="MA_SERVICE" else 120}
        provenance={"output_tps_per_card":(
            {"type":"原始导入","field":"单卡输出吞吐(tps/card)"} if path=="MA_SERVICE" else
            {"type":"派生计算","denominatorType":"总卡","denominator":cards})}
        run = fixture_run(run_id,suite,configVersion="1.0",values=rate,
                          metricProvenance=provenance,
                          raw={"api_key":PROBE,"内部证据路径":"C:/private/"+PROBE},
                          **kwargs)
        suites.append(suite)
        runs.append(run)
    add("SMA",FIXED,qps=8,ttft=100,product_combination="=2+3",build="https://host/"+PROBE)
    add("SNATIVE",NATIVE,path="ASCEND_NATIVE",qps=6,ttft=80)
    add("ALT","SIDE-ALT",cards=32,qps=4,ttft=135)
    add("G8","GROUP-G8",path="ASCEND_NATIVE",count=8,cards=24)
    add("PD","PURE-D",phase="纯D",count="NA")
    add("EX","EXTERNAL",path="ASCEND_NATIVE",count=None,external=True)
    for index in range(14):
        add(f"P{index:02d}",f"PAGE-{index:02d}",total=800+index)
    for index in range(12):
        add(f"E{index:02d}",f"ENV-{index:02d}",cards=48+index*2,qps=index+1,model="新增环境 "+str(index))
    scan, variants = scan_fixture("FINAL-MA",64)
    scan["rows"][0]["prefix_num"]=1
    for row in variants:
        row.update(configVersion="1.0")
    suites.append(scan)
    runs.extend(variants)
    for suite in suites:
        suite.update(standard="Unified",created="2026-12-09T00:00:00Z")
    for r in runs:
        r.update(file="DualPathQA.xlsx")
    unpub=fixture_run("NOT-PUBLISHED",suites[0],configVersion="1.0",file="DualPathQA.xlsx")
    runs.append(unpub)
    return suites,runs


def baseline(store, ids, operation="publish", admin=False, **extra):
    request={"operation":operation,"runIds":ids,**extra}
    preview=store.baseline({**request,"action":"preview"},admin=admin,publisher=not admin)
    choices=[]
    for identity in ids:
        group=next((g for g in preview["groups"] if any(c["runId"]==identity for c in g["candidates"])),None)
        assert group is not None,(identity,preview)
        choices.append({"runId":identity,"expectedReleaseId":(group["current"] or {}).get("releaseId"),"reason":"QA"})
    return store.baseline({**request,"action":"commit","choices":choices,
                           "revision":preview["revision"],"requestId":uuid4().hex},
                          admin=admin,publisher=not admin)


def publish_fixture(store):
    suites,runs=fixture()
    state=empty_workspace()
    state.update(suites=suites,results=runs)
    store.save(0,state,admin=True,seed=True)
    baseline(store,[r["id"] for r in runs if not r["id"].startswith("FINAL-MA") and r["id"]!="NOT-PUBLISHED"])
    baseline(store,[FINAL],"final",evidence=EVIDENCE)
    return store.get(admin=True)


def open_filter(page, side, field):
    page.locator(f'[data-dual-table="{side}"] th[data-t108-field="{field}"] button').click()
    return page.locator('.t108-pop')


def set_range(page, side, field, low='', high=''):
    pop=open_filter(page,side,field)
    if low!='':
        pop.get_by_label("下界").fill(str(low))
    if high!='':
        pop.get_by_label("上界").fill(str(high))
    pop.get_by_role("button",name="应用",exact=True).click()


def check_projection(packet):
    p=projection(packet["workspace"],config_fingerprint)
    records={r["runId"]:r for r in p["records"]}
    assert p["state"]=="governed" and len(records)==len(packet["workspace"]["baselineGovernance"]["active"])
    a,b,c=(records[i] for i in (FIXED,NATIVE,FINAL))
    assert a["slot"]==b["slot"]!=c["slot"],(a,b,c)
    assert [a["load"][k]["value"] for k in LOAD]==[c["load"][k]["value"] for k in LOAD]
    assert [a["load"][k]["value"] for k in LOAD]==["完整PD","16384","1024","0.9","640","64","0","1"]
    assert a["observed"]["total_req"]==639 and a["observed"]["max_concurrency"]==8 and a["observed"]["actual_input"]==123.5
    assert records["GROUP-G8"]["load"]["prefix_num"]["value"]=="8"
    assert records["PURE-D"]["load"]["prefix_ratio"]["status"]=="na" and records["PURE-D"]["load"]["prefix_num"]["status"]=="na"
    assert records["EXTERNAL"]["load"]["prefix_num"]["status"]=="unknown"
    assert records["EXTERNAL"]["load"]["concurrency"]["status"]=="unknown"
    assert "NOT-PUBLISHED" not in records and "FINAL-MA-0" not in records
    assert PROBE not in json.dumps(p)
    assert cell(0,"request_rate","s")["value"]=="0" and cell("oops","prefix_num","s")["status"]=="invalid"
    altered=deepcopy(packet["workspace"])
    target=next(r for r in altered["results"] if r["id"]==FIXED)
    target["raw"]["本次执行配置请求数(个)"]=5
    probe=next(r for r in projection(altered,config_fingerprint)["records"] if r["runId"]==FIXED)
    assert probe["load"]["data_num"]["status"]=="conflict"
    altered=deepcopy(packet["workspace"])
    target=next(r for r in altered["results"] if r["id"]==FIXED)
    target["configVersion"]="9"
    probe=next(r for r in projection(altered,config_fingerprint)["records"] if r["runId"]==FIXED)
    assert probe["issues"]
    print("PASS DT02–06/08 frozen fields, cross-mode keys, G, 0/NA/conflict, authority and stats",flush=True)
    return p


def check_linked_loads(page, workspace):
    external = next(r for r in workspace["results"] if r["id"]=="EXTERNAL")
    suite = deepcopy(next(s for s in workspace["suites"] if s["id"]==external["suiteId"]))
    run = deepcopy(external)
    run["baselineBinding"].update(name="BL-C03-EXTERNAL",linkedExecutionName=run["name"],prefix_num=1)
    run["configFingerprint"] = config_fingerprint(suite)
    run["raw"].update({"运行名称":run["name"],"Case ID":run["caseId"],"测试套ID":suite["id"],"测试路径":"昇腾",
                       "计划总请求数（个）":640,"计划最大并发数(个)":64})
    entry = next(e for e in workspace["baselineGovernance"]["active"] if e["runId"]==run["id"])
    base = {**workspace,"results":[run],"suites":[suite],
            "baselineGovernance":{**workspace["baselineGovernance"],"active":[entry]}}
    variants = {}
    def vary(name):
        state = variants[name] = deepcopy(base)
        return state["suites"][0], state["results"][0]

    vary("linked")
    _,r = vary("observed corroborates")
    r["raw"].pop("计划总请求数（个）")
    r["raw"].pop("计划最大并发数(个)")
    r["values"].update(total_req=640,max_concurrency=64)
    _,r = vary("template only")
    r["values"].pop("total_req")
    r["values"].pop("max_concurrency")
    _,r = vary("executed config disagrees")
    r["raw"].update(executed_data_num=630,executed_concurrency=32)
    _,r = vary("reported plan disagrees")
    r["raw"]["计划最大并发数(个)"] = 63
    _,r = vary("duplicate output columns")
    r["raw"].update({"executed_concurrency":64,"实际配置最大并发数(个)":32})
    _,r = vary("wrong report identity")
    r["raw"]["Case ID"] = "unknown"
    _,r = vary("wrong binding identity")
    r["baselineBinding"].update(name=r["name"],linkedExecutionName="unrelated")
    _,r = vary("wrong fingerprint")
    r["configFingerprint"] = "CFG-bad"
    s,r = vary("missing original")
    s["rows"].clear()
    r["configFingerprint"] = config_fingerprint(s)
    s,r = vary("ambiguous original")
    s["rows"].append(deepcopy(s["rows"][0]))
    r["configFingerprint"] = config_fingerprint(s)
    s,r = vary("explicit without original")
    s["rows"].clear()
    r["configFingerprint"] = config_fingerprint(s)
    r["raw"].update(executed_data_num=640,executed_concurrency=64)
    s,r = vary("historical version")
    s["revisions"] = [{"snapshot":deepcopy(s)}]
    s["version"] = "1.1"
    s["rows"][0].update(data_num=999,concurrency=99)
    sourced = {name:projection(state,config_fingerprint)["records"][0] for name,state in variants.items()}
    offline = page.evaluate("""variants=>{
      const saved=DB;
      try {
        return Object.fromEntries(Object.entries(variants).map(([name,state])=>{
          DB=state;return [name,dualOfflineProjection().records[0]];
        }));
      } finally {DB=saved;}
    }""",variants)
    assert offline==sourced, [key for key in sourced if sourced[key]!=offline[key]]
    def nc(name):
        return [sourced[name]["load"][k] for k in ("data_num","concurrency")]
    for name in ("linked","observed corroborates","historical version"):
        assert [(c["value"],c["source"]) for c in nc(name)]==[("640","原冻结执行行"),("64","原冻结执行行")]
        assert sourced[name]["load"]["prefix_num"]["value"]=="1"
    assert [c["source"] for c in nc("explicit without original")]==["执行报告","执行报告"]
    for name in ("template only","missing original","ambiguous original"):
        assert [c["status"] for c in nc(name)]==["unknown","unknown"], nc(name)
    for name in ("executed config disagrees","wrong report identity"):
        assert [c["status"] for c in nc(name)]==["conflict","conflict"],nc(name)
    for name in ("reported plan disagrees","duplicate output columns"):
        assert nc(name)[1]["status"]=="conflict",nc(name)
    for name in ("wrong binding identity","wrong fingerprint"):
        assert sourced[name]["issues"] and "load" not in sourced[name],sourced[name]
    print("PASS BUG-V1.0.12-01 linked frozen execution, report corroboration, conflicts and offline parity",flush=True)


def check_model_filter(page):
    model=page.locator('[data-dual-quick="model"]')
    reset=page.locator('[data-dual-action="reset-work"]')
    options=model.locator('option').all_text_contents()
    assert options[0]=='全部模型' and len(set(options))==len(options)
    assert '新增环境 1' in options and '新增环境 10' in options
    assert page.locator('.dual-filters select').first.get_attribute('data-dual-quick')=='model'
    total=page.evaluate('dual.view.ordered.length')
    page.locator('[data-dual-work]').first.check()
    identity=page.evaluate('[dual.work,dual.view.work.label]')
    for side,run in [('MA',FIXED),('昇腾',NATIVE)]:
        page.get_by_role("radio",name=f"选择 {side} {run}",exact=True).check()
    model.select_option('模型甲')
    assert page.locator('[data-dual-run]:checked').count()==2
    assert page.locator('.dual-chart').count()==4
    page.locator('[data-dual-action="next"]').click()
    set_range(page,'native','qps',900,1000)
    assert page.evaluate('dual.view.rows.length')==0
    model.select_option('新增环境 1')
    assert page.evaluate('[dual.page,dual.view.ordered.length,dual.work,dual.view.work.label]')==[1,1,*identity]
    assert page.evaluate('[dual.view.work.ma,dual.view.work.native,dual.ma,dual.native]')==[1,0,None,None]
    assert page.evaluate('dual.view.work.records.map(r=>r.env.model)')==['新增环境 1']
    assert page.locator('[data-dual-run]').count()==1
    native=page.locator('[data-dual-pane=native]')
    assert '该模型在此路径暂无记录' in native.inner_text() and '0 / 0 条' in native.inner_text()
    assert not native.locator('[data-dual-row],.t108-bar').count()
    assert not page.locator('.dual-chart').count() and page.locator('[data-dual-action=export]').is_disabled()
    assert page.evaluate('t108Active(DUAL_TABLE.native)')
    model.select_option('模型甲')
    assert page.evaluate('dual.view.rows.length===0 && t108Active(DUAL_TABLE.native)')
    model.select_option('新增环境 1')
    assert page.locator('[data-dual-run]').count()==1
    print('PASS unavailable-side filter suspended for single-sided model and restored on return',flush=True)
    for field in ['phase','input_len','prefix_ratio']:
        value=page.evaluate('field=>String(dual.view.work.load[field].value)',field)
        page.locator(f'[data-dual-quick="{field}"]').select_option(value)
    page.fill('[data-dual-quick=query]','16K')
    page.press('[data-dual-quick=query]','Enter')
    set_range(page,'work','ma',1,1)
    assert page.locator('[data-dual-work]').count()==1
    page.locator('[data-dual-run]').check()
    set_range(page,'work','native',1)
    assert page.evaluate('[dual.view.ordered.length,dual.work,dual.ma]')==[0,None,None]
    reset.click()
    assert model.input_value()=='' and page.evaluate('dual.view.ordered.length')==total
    print('PASS exact model, single path, counts, pagination, filters, reset and invalidated selections',flush=True)


def check_work_controls(page):
    errors = []
    page.on("pageerror", lambda error: errors.append(str(error)))
    original = page.viewport_size
    size = page.get_by_role("combobox", name="每页条数")
    assert size.locator("option").evaluate_all("opts=>opts.map(o=>[o.value,o.text])") == [
        [str(n), f"{n} 条/页"] for n in (6, 12, 24, 50)]
    assert size.input_value() == "12"
    for width in (1440, 1085, 980, 390):
        page.set_viewport_size({"width": width, "height": 850})
        labels = page.locator(".dual-filters label").evaluate_all("""labels=>labels.map(label=>{
            const range=document.createRange();
            range.selectNodeContents(label.firstChild);
            return [...range.getClientRects()].filter(rect=>rect.width).length;
        })""")
        assert labels == [1, 1, 1, 1, 1], (width, labels)
        assert page.evaluate("document.documentElement.scrollWidth<=innerWidth")
        assert page.locator(".dual-pager").bounding_box()["height"] <= 31
        if width == 1440:
            assert page.locator(".dual-filters").bounding_box()["height"] <= 31
        else:
            search = page.locator('[data-dual-quick="query"]').bounding_box()
            assert search["y"] > page.locator('[data-dual-quick="phase"]').bounding_box()["y"]
            assert abs(search["y"] - page.locator('[data-dual-action="search"]').bounding_box()["y"]) <= 1
    page.set_viewport_size(original)
    size.select_option("6")
    assert page.locator("[data-dual-work]").count() == 6
    page.locator('[data-dual-action="next"]').click()
    assert page.locator(".dual-pager span").inner_text().startswith("2 / ")
    size.select_option("12")
    assert page.locator("[data-dual-work]").count() == 12
    assert page.locator('[data-dual-action="previous"]').is_disabled()
    search = page.locator('[data-dual-quick="query"]')
    search.fill("工况 001")
    page.locator('[data-dual-action="search"]').click()
    assert page.locator("[data-dual-work]").count() == 1
    search.fill("无匹配的工况")
    search.press("Enter")
    assert page.locator("[data-dual-work]").count() == 0
    search.fill("工况 002")
    page.locator('[data-dual-action="reset-work"]').click()
    assert search.input_value() == ""
    assert page.locator("[data-dual-work]").count() == 12
    search_button = page.locator('[data-dual-action="search"]')
    reset = page.locator('[data-dual-action="reset-work"]')
    pending = page.locator('[data-dual-action="pending"]')

    def check_search(text, count):
        page.wait_for_function("([q,n])=>dual.quick.query===q && dual.view.ordered.length===n",
                               arg=[text, count], timeout=3000)
        assert search.input_value() == text
        assert page.locator("[data-dual-work]").count() == min(12, count)

    total = page.evaluate("dual.view.ordered.length")
    search.fill("16k")
    search.press("Enter")
    check_search("16k", total)
    search.fill("128K")
    search.press("Enter")
    check_search("128K", 0)
    reset.click()
    for field, value in (("input_len","16"), ("output_len","1")):
        pop=open_filter(page,"work",field)
        pop.get_by_role("button",name="自定义范围").click()
        pop.get_by_label("长度单位").select_option("K")
        pop.get_by_label("下界").fill(value)
        pop.get_by_label("上界").fill(value)
        pop.get_by_role("button",name="应用",exact=True).click()
        check_search("",total)
        assert page.evaluate("key=>t108Rules(DUAL_TABLE.work)[key].min",field)==str(int(value)*1024)
    set_range(page,"work","output_len","2","2")
    check_search("",0)
    reset.click()
    check_search("",total)
    print("PASS dual input/output K search, ranges, existing Token projection and reset",flush=True)
    search.fill("工况 001")
    search.dispatch_event("keydown", {"key": "Enter", "isComposing": True})
    assert page.evaluate("dual.quick.query") == ""
    search.press("Tab")
    assert search_button.evaluate("el=>el===document.activeElement")
    page.keyboard.press("Tab")
    assert reset.evaluate("el=>el===document.activeElement")
    assert page.evaluate("dual.quick.query") == ""
    page.keyboard.press("Tab")
    check_search("工况 001", 1)
    assert pending.evaluate("el=>el===document.activeElement")
    search.fill("工况 002")
    search.press("Tab")
    page.locator(".dual-work-panel .dual-summary").click()
    check_search("工况 002", 1)
    search.fill("工况 003")
    search.press("Shift+Tab")
    check_search("工况 003", 1)
    assert page.locator('[data-dual-quick="prefix_ratio"]').evaluate("el=>el===document.activeElement")
    search.fill("工况 001")
    search.press("Tab")
    page.keyboard.press("Enter")
    check_search("工况 001", 1)
    search.fill("未提交")
    search.press("Tab")
    page.keyboard.press("Tab")
    page.keyboard.press("Enter")
    check_search("", total)
    # A held mouse press must reach the outside control even if the search changed.
    search.fill("工况")
    page.locator('[data-dual-action="next"]').click(delay=120)
    assert page.evaluate("dual.page") == 2
    assert page.evaluate("dual.quick.query") == "工况"
    reset.click()
    check_search("", total)
    assert not errors, errors
    print("PASS filter labels, responsive search, Enter, reset and numeric page sizes", flush=True)
    print("PASS dual search focus exit, Shift+Tab, IME, keyboard actions and held page click", flush=True)


def offline(browser,stack,packet,projection_for_shared):
    server=ThreadingHTTPServer(("127.0.0.1",0),partial(SimpleHTTPRequestHandler,directory=ROOT/"dist"))
    base=stack.enter_context(running(server))
    context=stack.enter_context(browser.new_context())
    page=context.new_page()
    page.goto(base+"/?view=caseCompare")
    assert "基线管理尚未启用" in page.locator("#content").inner_text()
    page.evaluate("""([key,state])=>{localStorage.setItem(key,JSON.stringify(state));}""",[STORAGE,packet["workspace"]])
    page.reload()
    actual=page.evaluate("()=>dualOfflineProjection()")
    assert actual==projection_for_shared, [(a,b) for a,b in zip(actual["records"],projection_for_shared["records"]) if a!=b][:2]
    assert page.locator('[data-dual-work]').count()>0
    assert page.locator('[data-dual-action="pending"]').inner_text()=="负载参数待核 1 条"
    check_model_filter(page)
    check_work_controls(page)
    check_linked_loads(page,packet["workspace"])
    boundaries=page.evaluate("""([fixed,native])=>{
      const records=dualOfflineProjection().records;
      const a=records.find(r=>r.runId===fixed), b=records.find(r=>r.runId===native);
      const splits=DUAL_LOAD.map(([key])=>{
        const other=structuredClone(b); other.load[key].value=key==='phase'?'纯D':'99';
        return dualGroups({records:[a,other]}).groups.length;
      });
      const original=dualGroups({records:[a,b]}).groups[0].records;
      const ma=structuredClone(original.find(r=>r.side==='ma')), asc=structuredClone(original.find(r=>r.side==='native'));
      const metric=k=>DUAL_METRICS.find(m=>m.key===k);
      asc.run.values.qps=0;
      const denom=dualMetricResult(ma,asc,metric('qps'));
      ma.run.raw={...ma.run.raw,ttft_p90_scope:'A'};
      asc.run.raw={...asc.run.raw,ttft_p90_scope:'B'};
      ma.run.values.ttft_p90=20;asc.run.values.ttft_p90=30;
      const scope=dualMetricResult(ma,asc,metric('ttft_p90'));
      ma.kind=asc.kind='final';
      for(const r of [ma,asc]){
        r.active.certificate={representative_goodput:3}; r.run.values.joint_slo_rate=.9;
        r.strategy={mode:'slo',ttft:8,tpot:20,policy:'p',axis:'c',nonAxis:'rate',nonValue:0};
      }
      asc.strategy.tpot=50;
      const slo=['goodput','joint_slo_rate'].map(k=>dualMetricResult(ma,asc,metric(k)).reason);
      return [splits,denom.difference,scope.reason,slo];
    }""",[FIXED,NATIVE])
    assert boundaries[0]==[2]*8 and boundaries[1] is None
    assert "统计口径" in boundaries[2] and all("门限" in r for r in boundaries[3])
    print("PASS CT-16/18 all eight grouping keys, denominator zero, scopes and SLO metrics",flush=True)
    print("PASS offline/public projection parity, old ungoverned workspace and governed workspace",flush=True)


def shared(browser,stack,folder,store,packet,p):
    public,local,admin,_=stack.enter_context(actual_service(folder,store.path))
    writes,errors=[],[]
    ctx=stack.enter_context(browser.new_context(accept_downloads=True,viewport={"width":1440,"height":930}))
    def route_only(route):
        if route.request.method not in ("GET","HEAD"):
            writes.append(route.request.method)
            route.abort()
        else:
            route.continue_()
    ctx.route("**/*",route_only)
    page=ctx.new_page()
    page.on("pageerror",lambda e:errors.append(str(e)))
    page.goto(public+"/?view=compare")
    page.locator('[data-b7="case-compare"]').click()
    assert page.locator("#content h1").inner_text()=="双路径对比"
    assert page.locator(".side .nav.active").get_attribute("data-view")=="compare"
    assert page.locator(".dual-panel h2").all_inner_texts()==["工况选择","双路径数据选择","性能指标对比"]
    assert page.locator('[data-dual-work]:checked,[data-dual-run]:checked').count()==0
    for base in (public,local,admin):
        pack=ctx.request.get(base+"/api/workspace").json()
        assert pack["dualPath"]==p and "dualPath" not in pack["workspace"]
    guest=stack.enter_context(browser.new_context(extra_http_headers={"X-Performance-LAB-Access":"guest"}))
    guest.route("**/*",route_only)
    visitor=guest.new_page()
    visitor.goto(public+"/?view=compare")
    assert visitor.evaluate("LAB_SHARED.guest")
    assert visitor.locator('[data-b7check="metric"]').count()==14
    for key in ("model","prefixRatio","version"):
        visitor.locator(f'details[data-b7menu="{key}"] summary').click()
        visitor.locator('#content .lab-page-head h1:text-is("基线对比")').click()
        assert visitor.locator('details.b7multi[open]').count()==0
    visitor.locator('[data-b7="case-compare"]').click()
    assert visitor.locator("[data-dual-work]").count()>0
    check_model_filter(visitor)
    visitor.locator("[data-dual-work]").first.check()
    assert visitor.locator('[data-dual-table="ma"] button[data-t108-filter]').count()>0
    assert guest.request.get(public+"/api/workspace").json()["dualPath"]==p
    assert guest.request.get(public+"/api/baselines").status==403
    print("PASS DT01/02/21 entry, role parity, app boundary and guest browse",flush=True)

    check_model_filter(page)
    select=page.locator('[data-dual-work]').first
    workkey=select.get_attribute("data-dual-work")
    assert page.locator('[data-dual-action="next"]').is_enabled()
    set_range(page,"work","data_num",813,813)
    assert page.locator('[data-dual-work]').count()==1 and "813" in page.locator('[data-dual-table="work"] tbody').inner_text()
    page.locator('[data-dual-action="reset-work"]').click()
    page.locator('[data-dual-work]').first.check()
    assert page.locator('[data-dual-work]:checked').get_attribute("data-dual-work")==workkey
    page.locator('[data-dual-action="next"]').click()
    assert page.evaluate("dual.work")==workkey
    page.locator('[data-dual-action="previous"]').click()
    assert "待补" in page.locator('[data-dual-pane="native"]').inner_text()
    mode=page.locator('[data-dual-table="ma"] tbody').inner_text()
    assert "固定负载" in mode and "固定 SLO" in mode
    choose=lambda side,identity: page.get_by_role("radio",name=f"选择 {side} {identity}",exact=True).check()
    choose("MA",FIXED)
    choose("昇腾",NATIVE)
    assert page.locator(".dual-chart").count()==4
    wins=page.locator(".dual-chart .dual-better").all_inner_texts()
    assert len(wins)==3 and wins[0].startswith("MA") and wins[1].startswith("昇腾") and wins[2].startswith("昇腾"),wins
    assert page.locator(".dual-chart .dual-better .dual-bar").first.evaluate("x=>getComputedStyle(x).backgroundColor")=="rgb(165, 31, 48)"
    with page.expect_download() as token:
        page.locator('[data-dual-action="export"]').click()
    text=token.value.path().read_text(encoding="utf-8-sig")
    export=list(csv.reader(io.StringIO(text)))
    assert ["代表 Run",FIXED,NATIVE] in export
    assert PROBE not in text and "'=2+3" in text
    qps=next(row for row in export if row and row[0]=="QPS")
    assert qps[2:4]==["8","6"] and abs(float(qps[4])-100/3)<1e-10,qps
    percard=next(row for row in export if row and row[0]=="单卡输出吞吐")
    assert percard[2:4]==["100","120"] and percard[5]=="昇腾"
    choose("MA",FINAL)
    assert page.locator(".dual-chart").count()==4 and "配置或测试策略存在登记差异" in page.locator("#content").inner_text()
    page.locator('[data-dual-action="differences"]').click()
    assert FINAL in page.locator("#drawerbody").inner_text() and PROBE not in page.locator("#drawerbody").inner_text()
    page.locator('#drawerfoot [data-action="close-drawer"]').click()
    page.locator('[data-dual-action="no-metrics"]').click()
    assert page.locator(".dual-chart").count()==0 and page.locator('[data-dual-action="export"]').is_disabled()
    page.locator('[data-dual-action="all-metrics"]').click()
    assert page.locator(".dual-chart").count()>4
    print("PASS DT07/09/12–14/16–19 pagination, alternatives, mixed modes, chart color, detail and CSV",flush=True)

    aligned=page.evaluate("""() => JSON.stringify([...document.querySelectorAll('[data-dual-table="ma"] tr[data-dual-row]')].map(r=>r.dataset.dualRow))
         ===JSON.stringify([...document.querySelectorAll('[data-dual-table="native"] tr[data-dual-row]')].map(r=>r.dataset.dualRow))""")
    assert aligned
    for width in (1440,1024,680):
        page.set_viewport_size({"width":width,"height":950})
        sizes=page.evaluate("""()=>{
          const panes=[...document.querySelectorAll('[data-dual-pane] .dual-table-wrap')], a=panes[0].querySelector('tbody tr'), b=panes[1].querySelector('tbody tr');
          return [Math.abs(a.getBoundingClientRect().top-b.getBoundingClientRect().top),document.documentElement.scrollWidth-innerWidth];
        }""")
        assert sizes[0]<=1 and sizes[1]<=1,sizes
    page.set_viewport_size({"width":1440,"height":950})
    mawrap=page.locator('[data-dual-pane="ma"] .dual-table-wrap')
    nativewrap=page.locator('[data-dual-pane="native"] .dual-table-wrap')
    mawrap.evaluate("x=>{x.scrollTop=65;x.scrollLeft=125;}")
    # Edge can quantize 65 CSS pixels to 64.8 at 125% display scaling.
    # Verify both the requested displacement and exact synchronization.
    page.wait_for_function("""()=>{
        const y=side=>document.querySelector('[data-dual-pane="'+side+'"] .dual-table-wrap').scrollTop;
        return Math.abs(y("ma")-65)<0.5 && y("native")===y("ma");
    }""")
    assert nativewrap.evaluate("x=>x.scrollLeft")==0
    mawrap.evaluate("x=>{x.scrollTop=0;x.scrollLeft=0;}")
    grip=page.locator('[data-dual-table="ma"] th[data-t108-field="model"] .t108-resize')
    grip.focus()
    grip.press("ArrowRight")
    assert page.evaluate("()=>Object.keys(t108Prefs.widths['dual-path-ma']).includes('model')")
    pop=open_filter(page,"ma","qps")
    pop.get_by_role("button",name="降序",exact=True).click()
    assert page.locator('[data-dual-table="ma"] th[data-t108-field="qps"]').get_attribute("aria-sort")=="descending"
    set_range(page,"ma","qps",8,8)
    assert page.locator('[data-dual-table="native"] tbody [data-dual-run]').count()==1
    assert page.locator('[data-dual-run]:checked').count()==1
    set_range(page,"native","qps",900,1000)
    assert "已过滤" in page.locator('[data-dual-table="native"] tbody').inner_text()
    assert page.locator(".dual-chart").count()==0
    assert page.locator('[data-dual-table="ma"] tbody [data-dual-run]').count()==2
    assert page.evaluate("()=>t108Prefs.filters['baseline-query']===undefined")
    print("PASS DT10/11/12 two-side union, shared order, width preferences, actual scroll and invalid selection",flush=True)

    cases=page.evaluate("""() => {
      const m=dual.view.work.records.find(r=>r.runId==='FIXED-MA'), n=dual.view.work.records.find(r=>r.runId==='FIXED-NATIVE');
      const q=M8.qps, t=M8.ttft_avg;
      const r=(source,key,value)=>({...source,run:{...source.run,values:{...source.run.values,[key]:value}}});
      const zero=dualMetricResult(r(m,'ttft_avg',0),n,t);
      const base=dualMetricResult(m,r(n,'qps',0),q);
      const eq=dualMetricResult(r(m,'qps',6),n,q);
      const missing=dualMetricResult(r(m,'qps',null),n,q);
      const bad=dualMetricResult(r(m,'qps',-1),n,q);
      const success=(record,value)=>({...r(record,'success_rate',value),run:{...r(record,'success_rate',value).run,
        metricProvenance:{success_rate:{type:'原始导入',field:'请求成功率(%)'}}}});
      const percentage=dualMetricResult(success(m,.9),success(n,.95),M8.success_rate);
      const authority=LAB_SHARED.comparison();
      const entries=['FIXED-MA','FIXED-NATIVE'].map(id=>authority.records.find(record=>record.runId===id));
      const parts=['纯D','16385','1025','0.8','641','63','1','2'];
      const breaks=DUAL_LOAD.every(([field],i)=>{
        const alternative=structuredClone(entries[1]);alternative.load[field].value=parts[i];
        return dualGroups({records:[entries[0],alternative]}).groups.length===2;
      });
      const group=dual.view.work, one=dual.view.all.find(row=>row.ma.some(x=>x.runId==='FIXED-MA')).ma[0];
      const duplicate=dualPairRows({...group,records:[one,{...one,identity:'duplicate'}]});
      return {cases:[zero.winner,base.winner,base.difference,eq.winner,eq.difference,missing.winner,bad.winner],
        percentage,breaks,duplicate:duplicate.all[0].ma.length===2&&duplicate.choices.ma.length===0};
    }""")
    assert cases["cases"]==["ma","ma",None,None,0,None,None],cases
    assert cases["breaks"] and cases["duplicate"],cases
    assert cases["percentage"]["winner"]=="native" and abs(cases["percentage"]["difference"]+100/19)<1e-10
    for side in ("ma","native"):
        page.locator(f'[data-t108-bar="dual-path-{side}"] [data-t108-clear]').click()
    choose("MA",FIXED)
    choose("昇腾",NATIVE)
    assert page.locator(".dual-chart").count()>0
    assert store.get(admin=True)==packet and not writes and not errors,(writes,errors)
    baseline(store,[NATIVE],"withdraw",admin=True)
    page.locator('[data-dual-action="refresh"]').click()
    assert page.evaluate("()=>dual.view.all.every(r=>r.native.every(x=>x.runId!=='FIXED-NATIVE'))")
    assert page.locator(".dual-chart").count()==0
    # If a release disappears while the page is open, do not silently switch to all models.
    model=page.locator('[data-dual-quick=model]')
    model.select_option('新增环境 1')
    page.locator('[data-dual-work]').first.check()
    page.locator('[data-dual-run]').check()
    baseline(store,['ENV-01'],"withdraw",admin=True)
    page.locator('[data-dual-action=refresh]').click()
    assert model.input_value()=='新增环境 1'
    assert page.evaluate('[dual.view.ordered.length,dual.work,dual.ma,dual.native]')==[0,None,None,None]
    page.locator('[data-dual-action=reset-work]').click()
    assert model.input_value()=='' and page.locator('[data-dual-work]').count()
    page.goto(public+"/?view=caseCompare&model=模型甲&case=C03")
    assert page.locator("#content h1").inner_text()=="双路径对比"
    print("PASS DT15/20/21 zero/invalid values, active refresh, old route, no writes or mutation",flush=True)


def main():
    with TemporaryDirectory(prefix="lab-dual-path-") as directory, sync_playwright() as p, ExitStack() as stack:
        folder=Path(directory)
        store=WorkspaceStore(folder/"qa.sqlite")
        packet=publish_fixture(store)
        projected=check_projection(packet)
        browser=p.chromium.launch(executable_path=os.environ.get("PLAYWRIGHT_CHROMIUM_EXECUTABLE"),args=["--no-sandbox"])
        offline(browser,stack,packet,projected)
        shared(browser,stack,folder,store,packet,projected)
        print("DUAL_PATH_ACCEPTANCE_OK",flush=True)


if __name__=="__main__":
    main()
