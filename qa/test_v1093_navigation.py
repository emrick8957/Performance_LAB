"""Navigation acceptance against the V1.0.9.2 reference on one isolated browser origin."""
import argparse
from contextlib import ExitStack
from copy import deepcopy
import csv
from functools import partial
from http.server import ThreadingHTTPServer
from io import StringIO
import json
import os
from pathlib import Path
import re
from tempfile import TemporaryDirectory

from playwright.sync_api import sync_playwright

from start_local import APP_VERSION
from test_prefix_ratio import download_bytes
from test_v1093_config import (Evidence, MODEL, ROOT, QuietFiles, WorkspaceStore, actual_service,
                               digest, go, new_context, request_ok, running)

NAVIGATION = {"overview":"基线总览","history":"基线查询","compare":"基线对比",
              "versions":"版本分析","hardware":"硬件分析","features":"配置明细"}
ICONS = ["▥","☷","⇄","≋","▧","⌘"]
LEGACY_CONFIG_TABLE = "features|配置与特性明细|0"
QUERY = 'table[data-t108-id="baseline-query"]'
COMPARE = 'table[data-t108-id="baseline-compare"]'


def nav_summary(page):
    return page.locator('.side button[data-view]').evaluate_all("""(buttons,keys)=>buttons.filter(
      button=>keys.includes(button.dataset.view)).map(button=>({
        key:button.dataset.view,icon:button.querySelector('.navico').innerText.trim(),
        text:[...button.childNodes].filter(node=>node.nodeType===3).map(node=>node.textContent).join('').trim()
      }))""",list(NAVIGATION))


def header(page):
    return page.locator("#crumb strong").inner_text()


def panel_headers(page, selector):
    return page.locator(selector+" thead th").evaluate_all("cells=>cells.map(th=>th.dataset.t108Field??null)")


def app_assets(page):
    data = page.evaluate("""()=>({
      suites:DB.suites,runs:DB.results,imports:DB.imports,releases:DB.baselineReleases,trash:DB.trash,audit:DB.audit,
      sources:BASE_HISTORY,activeBaselines:baselineTable103(),snapshots:DB.suites.flatMap(suite=>suite.revisions||[])
    })""")
    return {key:{"count":len(value),"sha256":digest(value)} for key,value in data.items()}


def csv_bytes(page):
    return download_bytes(page,lambda:page.locator('button[data-b7="export"]').click())


def add_pagination(workspace):
    state = deepcopy(workspace)
    # This test compares layout using the same legacy view on both builds.
    # Governed membership and duplicate publication have their own V1.0.10 checks.
    state.pop("baselineGovernance",None)
    origin = next(row for row in state["results"] if (row.get("externalRun") or "").startswith("QA_SYNTHETIC_1093"))
    for number in range(54):
        run = deepcopy(origin)
        synthetic_id = f"QA_ONLY_PAGINATION_{number:03d}"
        run.update(id=synthetic_id,externalRun=synthetic_id,identity=synthetic_id)
        state["results"].append(run)
    return state


def baseline_geometry(page):
    return page.locator('.baseline7 .lab-page-head,.baseline7 > .b7back').first.evaluate("""node=>({
      gap:Math.round(node.nextElementSibling.getBoundingClientRect().top-node.getBoundingClientRect().bottom),
      next:node.nextElementSibling.className,horizontal:document.querySelectorAll('nav.b7tabs,.b7group').length
    })""")


def overview_receipt(page):
    go(page,"overview")
    cards = page.locator(".b7stat b").all_inner_texts()
    assert len(cards)==4 and not page.locator(".b7stat button,.b7stat a").count()
    checks = []
    for selector in ('.r2dist [data-k="version"]','.r2dist [data-k="path"]',
                     '.b7vers [data-k="model"]','.b7vers [data-k="device"]','.b7hw [data-k="model"]'):
        go(page,"overview")
        tag = page.locator(selector).first
        params = tag.evaluate("node=>({...node.dataset})")
        tag.click()
        assert page.evaluate("S.view") == "history"
        filters = page.evaluate("B7.applied")
        assert filters[params["k"]] == params["value"]
        for key in ("version","device"):
            if key in params:
                assert filters[key] == params[key]
        checks.append({"selector":selector,"filters":filters,"IDs":page.evaluate("v7queryRows().map(row=>row.key)")})
    go(page,"overview")
    page.locator('.r2recent button[data-b7="detail"]').first.click()
    assert page.locator("#overlay").evaluate("node=>node.classList.contains('open')")
    page.evaluate("closeDrawer()")
    page.locator("[data-release-all]").first.click()
    assert page.evaluate("S.view==='history'&&Object.values(B7.applied).every(value=>!value)")
    return {"statistics":cards,"drillDown":checks}


def query_receipt(page):
    go(page,"history")
    page.locator('[data-b7="reset"]').click()
    page.locator('[data-b7sel="h"][data-k="model"]').select_option(MODEL)
    page.locator('[data-b7="query"]').click()
    page.locator('button[data-b7="sort"][data-k="n"]').click()
    first = page.locator(QUERY+" tbody tr[data-t108-row]").evaluate_all("rows=>rows.map(row=>row.dataset.t108Row)")
    page.locator('button[data-b7="next"]').click()
    second = page.locator(QUERY+" tbody tr[data-t108-row]").evaluate_all("rows=>rows.map(row=>row.dataset.t108Row)")
    assert len(first)==50 and len(second)>0 and not set(first)&set(second)
    exported = csv_bytes(page)
    rows = list(csv.DictReader(StringIO(exported.decode("utf-8-sig"))))
    assert len(rows) == len(first)+len(second)
    assert set(row["模型"] for row in rows)=={MODEL}
    old_values = [{k:v for k,v in row.items() if k!="前缀数量"} for row in rows]
    return {"page1":first,"page2":second,"columns":list(rows[0]),"recordCount":len(rows),
            "csvSHA256":digest(exported),"preservedValueSHA256":digest(old_values)}


def compare_receipt(page, ids):
    go(page,"compare")
    page.locator('button[data-b7="compare-reset"]').click()
    for run in ids:
        page.locator(f'{COMPARE} input[data-key="{run}"]').check()
    columns = panel_headers(page,COMPARE)
    index = columns.index("prefixRatio")
    assert columns[index+1:index+4] == ["requestConcurrency","rate","prefixCount"]
    rows = page.evaluate("""ids=>Object.fromEntries(v7cmpRows().filter(row=>ids.includes(row.key))
      .map(row=>[row.key,{n:row.n,c:row.c,rate:row.rate,phase:row.phase}]))""",ids)
    actual = page.locator(COMPARE).evaluate("""(table,ids)=>Object.fromEntries(ids.map(id=>{
      const tr=[...table.querySelectorAll('tr[data-t108-row]')].find(row=>row.dataset.t108Row===id);
      const fields=[...table.tHead.rows[0].cells].map(cell=>cell.dataset.t108Field);
      return [id,Object.fromEntries(['requestConcurrency','rate','prefixCount'].map(key=>[key,tr.cells[fields.indexOf(key)].innerText.trim()]))];
    }))""",ids)
    assert len(actual)==2
    # Drive one of the top-level comparison filters, then confirm both runs are still layout/chart inputs.
    page.locator('details[data-b7menu="model"] summary').click()
    menu = page.locator('details[data-b7menu="model"]')
    menu.locator('input[data-value="'+MODEL+'"]').check()
    assert page.evaluate("value=>B7.compare.model.includes(value)",MODEL)
    chart_ids = page.evaluate("Object.keys(B7.chartDefs)")
    assert chart_ids and page.locator(".b7chartviewport svg").count()>0
    graph = download_bytes(page,lambda:page.locator('[data-b7="png"]').first.click())
    assert graph.startswith(b"\x89PNG\r\n\x1a\n")
    return {"fields":columns,"raw":rows,"display":actual,"chart":page.evaluate("B7.chartDefs"),"pngBytes":len(graph)}


def report_receipt(page, view):
    go(page,view)
    boxes = page.locator('#content details.b7accordion')
    assert boxes.count()
    for item in boxes.all():
        if item.get_attribute('open') is None:
            item.locator('summary').click()
    layouts = page.locator('#content table.b7table').evaluate_all("""tables=>tables.map(table=>({
      fields:[...table.tHead.rows[0].cells].map(th=>th.dataset.t108Field),
      ids:[...table.querySelectorAll('tr[data-t108-row]')].map(row=>row.dataset.t108Row)
    }))""")
    assert layouts and all("requestConcurrency" not in table["fields"] and "prefixCount" not in table["fields"] for table in layouts)
    # The device detail chart switched to horizontal bars in V1.1.9.
    series = page.evaluate("""()=>Object.fromEntries(Object.entries(B7.chartDefs).map(([id,c])=>
        [id,{title:c.title,unit:c.unit,data:c.data.map(p=>[p.label,p.value,p.color])}]))""")
    return {"tables":layouts,"charts":series}


def feature_drawers(page, *, has_load=False):
    go(page,"features")
    details = {}
    for key in ("config","feature"):
        page.locator(f'button[data-b7="{key}"]').first.click()
        text = page.locator("#drawerbody").inner_text()
        assert "配置来源" in text
        if key=="feature":
            assert "场景与约束" in text and "组网与量化" in text
        if has_load:
            load_rows = page.locator("#drawerbody .kv > div").filter(
                has=page.locator("span").filter(has_text=re.compile(r"^(请求速率\(req/s\)|前缀数量)$")))
            assert load_rows.count()==2
            load_rows.evaluate_all("rows=>rows.forEach(row=>row.remove())")
        content = page.locator("#drawerbody").inner_text()
        # Only the two approved labels differ from the 1.0.9.2 snapshot.
        # Require their exact replacements and retain the full digest for all other text.
        labels = [("参照补图33–37的配置浮窗交互重建。已知字段来自V1.2或用户发布结果。"
                   "没有逐条绑定证据的开关显示未采集，不将截图中某条记录的开关复制给其他行。",
                   "未记录的开关显示为未采集。")]
        if key == "feature":
            labels.append(("PCP / DCP / DSA-CP（原图特性字段）", "PCP / DCP / DSA-CP"))
        for previous, current in labels:
            if has_load:
                assert previous not in content and content.count(current) == 1
            else:
                assert content.count(previous) == 1
                content = content.replace(previous, current)
        details[key] = digest(content.encode())
        page.evaluate("closeDrawer()")
    return details


def storage_preference(page, move=False):
    selector = lambda table,field: f'table[data-t108-id="{table}"] th[data-t108-field="{field}"]'
    headers = {}
    for view,table,field,width in (("history","baseline-query","model",241),
                                  ("compare","baseline-compare","model",237),
                                  ("features",LEGACY_CONFIG_TABLE,"device",239)):
        go(page,view)
        header_sel = page.locator(selector(table,field))
        assert header_sel.count()==1
        if move:
            if view in ("history","compare"):
                page.locator('button[data-b7="'+("reset" if view=="history" else "compare-reset")+'"]').click()
            page.evaluate("""([table,field,width])=>{
              const keep=t108Prefs;
              keep.widths[table]??={};
              keep.widths[table][field]=width;
              t108Save();render();
            }""",[table,field,width])
            header_sel.locator("button[data-t108-filter]").click()
            menu = page.get_by_role("dialog")
            menu.get_by_role("button",name="清空",exact=True).click()
            menu.get_by_role("checkbox",name=MODEL if field=="model" else "QA-Device A",exact=True).check()
            menu.get_by_role("button",name="应用",exact=True).click()
        info = page.evaluate("""([table,field])=>{
          const el=[...document.querySelectorAll('table[data-t108-id]')].find(node=>node.dataset.t108Id===table);
          const column=[...el.tHead.rows[0].cells].find(node=>node.dataset.t108Field===field);
          return {width:Math.round(column.getBoundingClientRect().width), saved:t108Prefs.widths[table][field],
            rule:t108Prefs.filters[table][field], rows:[...el.querySelectorAll('tr[data-t108-row]')]
              .filter(row=>!row.hidden&&getComputedStyle(row).display!=='none').map(row=>row.dataset.t108Row)};
        }""",[table,field])
        assert info["saved"]==width and info["rows"]
        headers[table] = info
    return headers


def run_navigation(args,result,browser,stack,errors):
    state = json.loads(args.workspace.read_text(encoding="utf-8-sig"))
    fixture = add_pagination(state)
    ids = [run["id"] for run in state["results"] if (run.get("externalRun") or "").startswith("QA_SYNTHETIC_1093")]
    assert len(ids)==2
    build = [args.reference]

    class SwitchBuild(QuietFiles):
        def __init__(self,*values,**options):
            super().__init__(*values,directory=str(build[0]),**options)

    base = stack.enter_context(running(ThreadingHTTPServer(('127.0.0.1',0),SwitchBuild)))
    context = new_context(stack,browser,errors)
    page = context.new_page()
    page.goto(base)
    page.evaluate("(state)=>localStorage.setItem(STORAGE,JSON.stringify(state))",fixture)
    page.reload()
    assert "V1.0.9.2" in page.locator(".sidefoot").inner_text()
    old_shell = nav_summary(page)
    old_assets = app_assets(page)
    old_topology = {}
    for view in NAVIGATION:
        go(page,view)
        old_topology[view] = baseline_geometry(page)
    go(page,"overview")
    result.image(page,"AT03_整改前_横栏.png")
    old_jumps = overview_receipt(page)
    old_query = query_receipt(page)
    old_compare = compare_receipt(page,ids)
    old_reports = {view:report_receipt(page,view) for view in ("versions","hardware")}
    old_features = feature_drawers(page)
    old_exports = page.evaluate("()=>DB.suites.map(s=>[s.id,configFingerprint105(s),confFor(s),profileExport(s)])")
    old_prefs = storage_preference(page,move=True)

    build[0] = ROOT/"dist"
    page.goto(base+"/?view=overview")
    now = nav_summary(page)
    assert [row["key"] for row in now] == list(NAVIGATION)
    assert [row["icon"] for row in now] == [row["icon"] for row in old_shell] == ICONS
    assert [row["text"] for row in now] == list(NAVIGATION.values())
    result.pass_("AT01",now)
    result.image(page,"AT03_整改后_基线总览.png")
    geometry = {}
    names = {}
    for view,label in NAVIGATION.items():
        go(page,view)
        assert header(page)==label
        assert page.locator(".side .nav.active").count()==1
        assert page.locator(".side .nav.active").get_attribute("data-view")==view
        assert page.evaluate("S.view")==view
        names[view] = {"label":label,"active":view}
        geometry[view] = baseline_geometry(page)
        assert geometry[view]["horizontal"]==0 and geometry[view]["gap"]<40
        assert old_topology[view]["horizontal"]>0
    assert page.locator("#content h2").first.inner_text()=="配置明细"
    result.pass_("AT04",names)
    for width in (1440,680):
        page.set_viewport_size({"width":width,"height":940})
        go(page,"compare")
        page.locator('[data-b7="case-compare"]').click()
        assert not page.locator("nav.b7tabs,.b7group,.baseline7 > .b7back").count()
        assert page.locator('[data-b7="goto-compare"]').inner_text()=="‹ 返回基线对比"
        assert page.locator(".side .nav.active").get_attribute("data-view")=="compare"
    page.set_viewport_size({"width":1440,"height":940})
    result.pass_("AT03",{"old":old_topology,"new":geometry,"caseCompareWidths":[1440,680]})
    result.pass_("AT02",{"names":names,"secondary":header(page),"return":page.locator('[data-b7="goto-compare"]').inner_text(),
                         "title":page.locator("#content h1").inner_text()})
    assert header(page)==page.locator("#content h1").inner_text()=="双路径对比"

    page.locator('[data-b7="goto-compare"]').click()
    retained = storage_preference(page)
    assert retained==old_prefs
    feature_scroll = page.locator('#content [data-scroll-key=".b7scroll|配置与特性明细"]')
    assert feature_scroll.count()==1
    scroll_top=feature_scroll.evaluate("node=>{node.scrollTop=240;return node.scrollTop;}")
    assert scroll_top>0
    page.evaluate("render()")
    page.wait_for_function("value=>document.querySelector('.baseline7 .b7scroll').scrollTop===value",arg=scroll_top)
    result.pass_("AT11",{"old":old_prefs,"new":retained,"scrollKey":feature_scroll.get_attribute("data-scroll-key"),
                         "restoredVerticalOffset":scroll_top})
    for table in (LEGACY_CONFIG_TABLE,"baseline-compare","baseline-query"):
        page.evaluate("key=>t108Clear(key)",table)

    jumps = overview_receipt(page)
    assert jumps==old_jumps
    result.pass_("AT05",jumps)
    query = query_receipt(page)
    assert {k:v for k,v in query.items() if k not in ("columns","csvSHA256")} == {
        k:v for k,v in old_query.items() if k not in ("columns","csvSHA256")}
    assert len(query["columns"])==58 and set(query["columns"])==set(old_query["columns"])|{"前缀数量"}
    result.pass_("AT06",query)

    comparison = compare_receipt(page,ids)
    # V1.0.13 added a point-level detail payload to the original chart contract.
    current = deepcopy(comparison)
    for chart in current["chart"].values():
        for point in chart["data"]:
            detail = point.pop("detail")
            assert detail["rowKey"] in ids and detail["heading"].startswith("#")
            assert {label for label, _ in detail["fields"]} >= {"请求数 / 最大并发", "前缀数量"}
    assert {key:value for key,value in current.items() if key!="pngBytes"} == {
        key:value for key,value in old_compare.items() if key!="pngBytes"}
    result.pass_("AT07",comparison)
    result.image(page,"AT07_勾选对比_三列与图表.png")

    page.locator('[data-b7="case-compare"]').click()
    assert page.locator("#content h1").inner_text()=="双路径对比"
    assert page.locator(".dual-panel h2").all_inner_texts()==["工况选择","双路径数据选择","性能指标对比"]
    assert page.locator(".side .nav.active").get_attribute("data-view")=="compare"
    page.locator('[data-b7="goto-compare"]').click()
    assert header(page)=="基线对比"
    result.pass_("AT08",{"return":header(page),"picksAfterReturn":page.evaluate("[...B7.picked]")})

    reports = {view:report_receipt(page,view) for view in ("versions","hardware")}
    assert reports==old_reports
    result.pass_("AT09",reports)
    after_features = feature_drawers(page,has_load=True)
    assert after_features==old_features
    result.pass_("AT10",{"before":old_features,"after":after_features})

    for view,label in NAVIGATION.items():
        page.goto(base+"/?view="+view)
        page.reload()
        assert header(page)==label and page.evaluate("S.view")==view
    page.goto(base+"/?view=caseCompare&model=DeepSeek-V4.1-Flash&case=C11")
    assert page.evaluate("[S.view,S.compareModel,S.compareCase]")==["caseCompare","DeepSeek-V4.1-Flash","C11"]
    actual_assets = app_assets(page)
    assert actual_assets==old_assets
    after_exports = page.evaluate("()=>DB.suites.map(s=>[s.id,configFingerprint105(s),confFor(s),profileExport(s)])")
    assert after_exports==old_exports
    result.pass_("AT14",{"before":old_assets,"after":actual_assets,"fixtureSHA256":digest(fixture),
                         "frozenExportReceipts":[{"id":row[0],"fingerprint":row[1],"confSHA256":digest(row[2].encode()),
                                                   "profileSHA256":digest(row[3])} for row in after_exports],
                         "unchangedFixtureFileSHA256":digest(args.workspace.read_bytes())})

    with TemporaryDirectory(prefix="perf-lab-v1093-nav-") as folder:
        db = Path(folder)/"acceptance.sqlite"
        WorkspaceStore(db).save(0,state,admin=True,seed=True)
        with actual_service(result.directory,db,"AT-three-entries") as (public,local,admin,_process):
            for base_url in (public,local):
                for view,title in NAVIGATION.items():
                    page.goto(base_url+"/?view="+view)
                    assert header(page)==title and baseline_geometry(page)["horizontal"]==0
                assert not page.locator(".side [data-key='config']").count()
                assert page.locator(".sidefoot").inner_text()==APP_VERSION
            assert context.request.get(public+"/admin.html").status==404
            assert page.goto(local+"/admin.html?view=config").ok
            assert page.url.startswith(admin) and page.locator(".side [data-key='config']").count()==1
            assert page.locator(".topright a").get_attribute("href")==local+"/index.html"
            result.pass_("AT12",{"ordinarySixPages":True,"adminIsolated":True,"publicAdminHTTP":404,
                                 "newAdminMenu":"配置管理"})
            page.locator(".topright a").click()
            assert page.url==local+"/index.html"
    result.pass_("AT13",{"deepLinks":[f"?view={view}" for view in NAVIGATION],
                         "caseLink":{"model":"DeepSeek-V4.1-Flash","case":"C11"},"legacyAdminLink":True})


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--reference",type=Path,required=True)
    parser.add_argument("--workspace",type=Path,required=True)
    parser.add_argument("--output",type=Path,default=ROOT/"qa"/"output"/"v1093")
    args=parser.parse_args()
    result=Evidence(args.output,"AT")
    with ExitStack() as stack:
        playwright=stack.enter_context(sync_playwright())
        browser=stack.enter_context(playwright.chromium.launch(executable_path=os.environ.get("PLAYWRIGHT_CHROMIUM_EXECUTABLE")))
        errors=[]
        run_navigation(args,result,browser,stack,errors)
        assert not errors,errors
    assert set(result.results)=={f"AT{i:02d}" for i in range(1,15)}
    print("PASS AT01–AT14, fix and reference share one browser origin",flush=True)


if __name__=="__main__":
    main()
