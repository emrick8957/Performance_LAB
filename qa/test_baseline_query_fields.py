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

from playwright.sync_api import expect, sync_playwright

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
TIP = ".b7-point-tooltip"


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
        fixture_pair("PLAN", None, rate=None, total=863, raw={"计划请求速率(req/s)":2}),
        fixture_pair("BOUND", 1, rate=None, binding={"request_rate":2.5, "prefix_num":None}),
        fixture_pair("DIFFER", 1, rate=1.8, raw={"请求速率":1.8}, binding={"request_rate":2, "prefix_num":1}),
        fixture_pair("ALIASES", 1, rate=1.8, raw={"请求速率":1.8, "Request-rate":2}),
        fixture_pair("COUNT-CONFLICT", 1, raw={"公共前缀数量":32}),
        fixture_pair("INVALID", -1, rate=None, raw={"request_rate":"-2"}),
        fixture_pair("D-NA", "不适用", phase="纯D", rate=None, raw={"请求速率":"N/A"}),
        fixture_pair("D-EMPTY", None, phase="纯D"),
        fixture_pair("D-RECORDED", 1, phase="纯D"),
        fixture_pair("MISSING-N", 1),
        fixture_pair("NORMAL", 1),
    ]
    pairs[-1][0]["rows"][0].update(dataset_type="normal", prefix_ratio=0)
    by_id = {run["id"]: (suite, run) for suite, run in pairs}
    first = by_id["BASE-00"][1]["values"]
    first.update(total_req=700, max_concurrency=70, output_tps_per_card=15.75, output_tps=2126.1,
                 total_tps=2301.25, e2e_tps_per_card=22, ttft_avg=2126.1, tpot_avg=8.7, ttft_p90=4800, tpot_p90=32, e2e=20.1,
                 input_token_throughput_avg=25, output_token_throughput_avg=30,
                 prefill_token_throughput=2050, input_tps_per_card=18.4)
    long_suite, long_run = by_id["BASE-02"]
    long_suite["profile"]["device"] = "设备甲" + ' <span data-qa="unsafe">' + "加长设备名" * 32
    long_run["values"]["ttft_avg"] = 3196.6
    by_id["BASE-60"][1]["values"]["ttft_avg"] = 0
    by_id["PLAN"][1]["values"]["max_concurrency"] = None
    by_id["MISSING-N"][1]["values"].update(total_req=None, max_concurrency=0)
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



def chart_fields(page):
    return page.locator("#drawerbody .b7-point-fields").evaluate("""list=>Object.fromEntries(Array.from(list.children,
        field=>[field.querySelector('dt').textContent, field.querySelector('dd').textContent]))""")


def chart_label(page, metric, run):
    return page.locator(f'#chart-cmp-{metric} [data-b7-detail-label][data-b7-point-key="{run}"]')


def chart_png(page, chart_id):
    from test_prefix_ratio import download_bytes
    button = page.locator(f'button[data-b7="png"][data-key="{chart_id}"]')
    return download_bytes(page, lambda: button.evaluate("button=>button.click()"))


def select_metric(page, metric):
    page.locator(f'input[data-b7check="metric"][data-value="{metric}"]').check()


def pick(page, run):
    page.locator(f'{COMPARE} tr[data-t108-row="{run}"] input[data-b7check="pick"]').check()


def assert_drawer_load(page, run, metric):
    label = chart_label(page, metric, run)
    label.hover()
    expect(page.locator(TIP)).to_have_count(0)
    label.click()
    fields = chart_fields(page)
    page.keyboard.press("Escape")
    for tip_field, table_column in (("请求数 / 最大并发", "requestConcurrency"), (RATE, "rate"),
                                    (COUNT, "prefixCount"), ("公共前缀比例(0-1)", "prefixRatio")):
        assert fields[tip_field] == read_column(page, COMPARE, table_column, run), (run, fields)
    return fields


def verify_chart_states(page):
    select_metric(page, "qps")
    page.locator('button[data-b7="cmp-clear"]').click()
    page.locator('button[data-b7="cmp-next"]').click()
    fixed = ["PLAN", "ALIASES", "COUNT-CONFLICT", "INVALID", "D-NA", "D-EMPTY", "D-RECORDED",
             "COUNT-32", "MISSING-N"]
    for key in fixed:
        pick(page, key)
    expected = {
        "PLAN": ("未知", "未知", "863 / 未知"),
        "ALIASES": ("未知 · 证据冲突", "1", "800 / 64"),
        "COUNT-CONFLICT": ("0", "未知 · 证据冲突", "800 / 64"),
        "INVALID": ("未知 · 值无效", "未知 · 值无效", "800 / 64"),
        "D-NA": ("不适用", "不适用", "800 / 64"),
        "D-EMPTY": ("0", "未知", "800 / 64"),
        "D-RECORDED": ("0", "1", "800 / 64"),
        "COUNT-32": ("1.125", "32", "800 / 64"),
        "MISSING-N": ("0", "1", "未知 / 0"),
    }
    for key, values in expected.items():
        fields = assert_drawer_load(page, key, "qps")
        assert (fields[RATE], fields[COUNT], fields["请求数 / 最大并发"]) == values, (key, fields)
    pick(page, "DIFFER")
    expect(page.locator('[data-compare-notice]')).to_contain_text("测试方法不同")
    assert page.locator("svg[data-b7-detail-chart]").count()
    assert assert_drawer_load(page, "DIFFER", "qps")[RATE] == "1.8 · 证据冲突"
    page.locator('button[data-b7="cmp-clear"]').click()
    for key in ("BOUND", "DIFFER"):
        pick(page, key)
    assert assert_drawer_load(page, "DIFFER", "qps")[RATE] == "1.8 · 证据冲突"
    assert assert_drawer_load(page, "BOUND", "qps")[RATE] == "2.5"
    assert not page.locator("#chart-cmp-qps title").count()


def pick_chart_rows(page):
    page.locator('button[data-b7="cmp-clear"]').click()
    page.locator('button[data-b7="cmp-next"]').click()
    pick(page, "BASE-60")
    page.locator('button[data-b7="cmp-prev"]').click()
    for key in ("BASE-02", "BASE-01", "BASE-00"):
        pick(page, key)


def verify_report_charts(page, *, reference=False):
    # An old report fixes the first device or version and draws the same points twice.
    # The unified report must include every old main-chart point exactly once.
    old = reference and page.locator('.side [data-view="hardware"]').count()
    points = {}
    for view in (("versions", "hardware") if old else ("versions",)):
        page.locator(f'button[data-view="{view}"]').click()
        assert page.locator('[data-b7sel="report"][data-k="reportMetric"] option').count() == 12
        charts = page.evaluate("""()=>Object.fromEntries(Object.entries(B7.chartDefs)
          .map(([id,c])=>[id,c.data.map(p=>[p.detail?.rowKey,p.label,p.value,c.unit])]))""")
        for panel in page.locator("details.b7accordion").all():
            if panel.get_attribute("open") is None:
                panel.locator("summary").click()
        ids = {("detail" if "-det-" in key else "model"): key for key,data in charts.items() if data}
        assert set(ids) == ({"model","detail"} if old else {"model"}), ids
        for chart_id,data in charts.items():
            if "-det-" in chart_id:
                continue
            for row_id,*receipt in data:
                if old and row_id is None:  # Older SVG charts have no detail binding.
                    continue
                assert row_id and (row_id not in points or (old and points[row_id]==receipt))
                points[row_id] = receipt
        for chart_id in ids.values():
            chart = page.locator(f"#chart-{chart_id}")
            if reference and chart.locator("svg").count():
                assert chart.locator("svg").get_attribute("role") == "img"
                assert chart.locator("title").count() and not chart.locator("[data-b7-point]").count()
            else:
                handles = chart.locator(".rc-grip").count()
                assert handles == 5 if old else 6 <= handles <= 8
                expect(chart.locator("[data-b7-point]")).to_have_count(len(charts[chart_id]))
            assert chart_png(page, chart_id).startswith(bytes.fromhex("89504e470d0a1a0a"))
    if not old:
        assert points
    return points


def comparison_points(page):
    return page.evaluate("""B7.chartDefs['cmp-ttft'].data.map(p=>[p.detail.rowKey,p.value,p.color])""")


def verify_chart_interactions(page, previous_png, previous_points):
    tip = page.locator(TIP)
    pick_chart_rows(page)
    chart = page.locator('#chart-cmp-ttft svg')
    baseline_png = chart_png(page, "cmp-ttft")
    if previous_png is not None:
        # The full model and load labels intentionally change PNG geometry.
        assert previous_png.startswith(bytes.fromhex("89504e470d0a1a0a"))
        assert comparison_points(page) == previous_points
        assert len(chart.locator("[data-b7-detail-label]").first.locator("text").all_text_contents()) >= 4
    assert baseline_png.startswith(bytes.fromhex("89504e470d0a1a0a"))
    bars = chart.locator("rect[data-b7-point]")
    assert bars.evaluate_all("nodes=>nodes.map(n=>[n.dataset.b7PointKey,n.getAttribute('fill')])") == [
        ["BASE-00", "#476bb6"], ["BASE-02", "#476bb6"], ["BASE-60", "#a51f30"]]
    assert chart.get_attribute("role") == "group"
    assert not chart.locator("title").count()
    assert tip.is_hidden()
    assert bars.nth(2).get_attribute("height") == "0"
    bars.first.hover()
    expect(tip).to_have_count(0)
    expect(bars.first).not_to_have_css("filter","none")
    expect(page.locator("#overlay")).to_be_hidden()
    bars.first.click()
    fields = chart_fields(page)
    assert fields["请求数 / 最大并发"]=="700 / 70"
    assert fields["TTFT平均"] == "2,126.1 ms" and fields[RATE] == fields[COUNT] == "0"
    first = chart_label(page, "ttft", "BASE-00")
    page.keyboard.press("Escape")
    expect(first).to_be_focused()
    first.hover()
    expect(tip).to_have_count(0)
    first.click()
    assert chart_fields(page)==fields
    page.keyboard.press("Escape")
    assert chart_png(page,"cmp-ttft")==baseline_png
    assert first.get_attribute("aria-label").endswith("TTFT平均 2,126.1 ms")
    page.mouse.move(0,0)
    first.press("Shift+Tab")
    page.keyboard.press("Tab")
    expect(first).to_be_focused()
    expect(tip).to_have_count(0)
    assert chart_png(page,"cmp-ttft")==baseline_png
    page.keyboard.press("Tab")
    long_label = chart_label(page,"ttft","BASE-02")
    expect(long_label).to_be_focused()
    long_label.press("Space")
    expect(page.locator("#drawerbody")).to_contain_text('<span data-qa="unsafe">')
    assert not page.locator("#drawerbody [data-qa]").count()
    page.keyboard.press("Escape")
    page.keyboard.press("Tab")
    zero = chart_label(page,"ttft","BASE-60")
    expect(zero).to_be_focused()
    expect(tip).to_have_count(0)
    page.keyboard.press("Enter")
    expect(page.locator("#overlay")).to_have_class("overlay open")
    assert chart_fields(page)["TTFT平均"]=="0 ms"
    page.keyboard.press("Escape")
    expect(page.locator("#overlay")).to_be_hidden()
    expect(zero).to_be_focused()
    for axis in ("x", "y"):
        first.hover()
        expect(tip).to_have_count(0)
        slider = page.locator(f'input[data-chart="cmp-ttft"][data-b7zoom="{axis}"]')
        cleared = slider.evaluate("""input=>{
            const chart = document.querySelector('#chart-cmp-ttft svg');
            input.value='130';
            input.dispatchEvent(new Event('input',{bubbles:true}));
            return !chart.isConnected && !document.querySelector('.b7-point-tooltip');
        }""")
        assert cleared
        first.hover()
        expect(tip).to_have_count(0)
    assert chart_png(page, "cmp-ttft") != baseline_png
    page.locator('button[data-b7="zoom-reset"][data-key="cmp-ttft"]').click()
    assert chart_png(page, "cmp-ttft") == baseline_png

    for size in ((390, 844), (520, 240)):
        page.set_viewport_size({"width": size[0], "height": size[1]})
        first.hover()
        expect(tip).to_have_count(0)
        expect(tip).to_have_count(0)
        first.click()
        drawer=page.locator("#drawerbody")
        expect(drawer).to_be_visible()
        assert drawer.evaluate("node=>node.scrollHeight>=node.clientHeight && node.clientHeight>0")
        assert chart_fields(page)["TTFT平均"]=="2,126.1 ms"
        page.keyboard.press("Escape")
    long_label.hover()
    expect(tip).to_have_count(0)
    long_label.click()
    expect(drawer).to_contain_text("前缀数量")
    expect(drawer).to_contain_text("3,196.6 ms")
    drawer.locator("summary").last.scroll_into_view_if_needed()
    assert drawer.evaluate("node=>node.scrollTop>0")
    page.keyboard.press("Escape")
    expect(page.locator("#overlay")).to_be_hidden()
    page.set_viewport_size({"width": 1440, "height": 940})
    selected = page.locator('[data-b7check="metric"]').evaluate_all("els=>els.map(el=>el.dataset.value)")
    assert selected == "perout out total pertotal ttft ttft90 tpot tpot90 time qps reqIn reqOut prefill perin".split()
    for metric in selected:
        select_metric(page, metric)
        label = chart_label(page, metric, "BASE-00")
        label.hover()
        expect(tip).to_have_count(0)
        name, unit, value = page.evaluate("""metric=>{
          const def=B7.chartDefs['cmp-'+metric];
          return [def.title,def.unit,def.data[0].value];
        }""", metric)
        label.click()
        assert chart_fields(page)[name] == f"{value:,.2f}".rstrip("0").rstrip(".") + " " + unit
        page.keyboard.press("Escape")
    page.locator('button[data-b7="compare-reset"]').evaluate("button=>button.click()")
    expect(tip).to_be_hidden()
    expect(page.locator("svg[data-b7-detail-chart]")).to_have_count(0)
    print("PASS hover highlight without tooltip, click details, filtered identities, all metrics, keyboard, positioning, zoom and reproducible PNG after reset", flush=True)


def verify_shared_chart(page, base):
    assert page.goto(base+"/?view=compare").ok
    for key in ("SHARED-ALT", "SHARED"):
        pick(page, key)
    select_metric(page, "qps")
    assert assert_drawer_load(page, "SHARED", "qps")[COUNT] == "1"
    assert assert_drawer_load(page, "SHARED-ALT", "qps")[COUNT] == "0"
    assert chart_png(page, "cmp-qps").startswith(bytes.fromhex("89504e470d0a1a0a"))
    page.locator('button[data-b7="case-compare"]').evaluate("button=>button.click()")
    expect(page.locator(TIP)).to_be_hidden()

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
        page.evaluate("""()=>{
          t108Prefs.widths['baseline-query']={rate:150,config:180};
          t108Prefs.filters['baseline-query']={rate:{kind:'number',min:'0'},
            input:{kind:'number',min:'16',max:'16'},output:{kind:'number',min:'1024',max:'1024'}};
          t108Save();
        }""")
        served[0] = ROOT/"dist"
        # The previous build can have a newer mtime and trigger a stale HTTP 304 on reload.
        assert page.goto(base+"/index.html?view=history&build=current").ok
        assert page.evaluate("()=>[t108Prefs.widths['baseline-query'].rate,t108Prefs.widths['baseline-query'].config,t108Prefs.filters['baseline-query'].rate.min]")==[150,180,"0"]
        expect(page.locator('[data-t108-remove="input"]')).to_contain_text("16 Token")
        expect(page.locator('[data-t108-remove="output"]')).to_contain_text("1K")
        page.locator(f'{TABLE} [data-t108-filter="input"]').click()
        expect(page.get_by_label("长度单位")).to_have_value("Token")
        expect(page.get_by_label("下界")).to_have_value("16")
        page.keyboard.press("Escape")
        page.get_by_role("button",name="改为 16K").click()
        assert page.evaluate("v7queryRows().length>0 && v7queryRows().every(r=>r.input===16384&&r.output===1024)")
        assert page.evaluate("t108Rules('baseline-query').output.min")=="1024"
        print("PASS old Token bounds retained until explicit correction, widths and other filters unchanged")
        page.locator('[data-t108-bar="baseline-query"] [data-t108-clear]').click()
    original_viewport = page.viewport_size
    for width in (1085, 390):
        page.set_viewport_size({"width": width, "height": 850})
        header = page.locator(".b7query-head")
        heading = header.get_by_role("heading", name="基线查询", level=1)
        expect(heading).to_be_visible()
        export = header.locator('button[data-b7="export"]').bounding_box()
        title = heading.bounding_box()
        bounds = header.bounding_box()
        toolbar = page.locator(".b7tablehead")
        pager = toolbar.locator(".b7pager").bounding_box()
        assert export and title and bounds and pager
        assert export["x"] >= bounds["x"]
        assert export["x"] + export["width"] <= bounds["x"] + bounds["width"] + 1
        assert title["x"] + title["width"] <= export["x"] or title["y"] + title["height"] <= export["y"] + 1
        assert export["y"] + export["height"] <= pager["y"]
        if width == 1085:
            assert toolbar.bounding_box()["height"] < 50
        assert page.evaluate("document.documentElement.scrollWidth<=innerWidth")
        assert page.locator(".baseline7 > .b7note").count() == 0
    page.set_viewport_size(original_viewport)
    print("PASS query export in the unified page header and no trailing note", flush=True)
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
    page.locator('button[data-b7="cmp-prev"]').click()
    previous_png = previous_points = None
    previous_reports = None
    if previous:
        served[0] = previous
        old_page = ctx.new_page()
        try:
            assert old_page.goto(base+"/?view=compare").ok
            pick_chart_rows(old_page)
            previous_png = chart_png(old_page, "cmp-ttft")
            previous_points = comparison_points(old_page)
            previous_reports = verify_report_charts(old_page, reference=True)
        finally:
            old_page.close()
            served[0] = ROOT/"dist"
    verify_chart_interactions(page, previous_png, previous_points)
    verify_chart_states(page)
    page.locator('button[data-b7="case-compare"]').evaluate("button=>button.click()")
    expect(page.locator(TIP)).to_be_hidden()
    assert page.evaluate("S.view")=="caseCompare"
    reports = verify_report_charts(page)
    if previous_reports is not None:
        assert all(reports.get(key)==point for key,point in previous_reports.items())
        print("PASS preserved prior report records, labels, metrics and units:", len(previous_reports))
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
    alt, alt_run = fixture_pair("SHARED-ALT",0,total=801)
    external, old = fixture_pair("EXTERNAL",1, binding={"request_rate":0,"prefix_num":None},route="ASCEND_NATIVE")
    scan, repeats = scan_fixture("QA-FINAL",64)
    scan.update(standard="Unified",created="2026-12-09T00:00:00Z")
    scan["rows"][0]["prefix_num"]=32
    for r in repeats:
        r["configVersion"]="1.0"
    state=empty_workspace()
    state.update(suites=[fixed,alt,external,scan],results=[run,alt_run,old,*repeats])
    database=folder/"query.sqlite"
    store=WorkspaceStore(database)
    store.save(0,state,admin=True,seed=True)
    publish(store,"publish",["SHARED","SHARED-ALT","EXTERNAL"])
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
        guest=stack.enter_context(browser.new_context(extra_http_headers={"X-Performance-LAB-Access":"guest"}))
        guest.route("**/*",readonly)
        visitor=guest.new_page()
        assert visitor.goto(public+"/?view=history").ok
        assert visitor.evaluate("LAB_SHARED.guest")
        assert visitor.locator(".b7tablehead .b7pager").is_visible()
        for action in ("prev", "next"):
            expect(visitor.locator(f'.b7pager [data-b7="{action}"]')).to_be_disabled()
        visitor.locator(f'{TABLE} [data-t108-filter="output"]').click()
        visitor.get_by_role("checkbox", name="1K", exact=True).check()
        visitor.get_by_role("button", name="应用", exact=True).click()
        expect(visitor.locator('[data-t108-remove="output"]')).to_contain_text("1K")
        assert visitor.evaluate("v7queryRows().length>0 && v7queryRows().every(r=>r.output===1024)")
        assert not visitor.locator('[data-b7="export"]').count()
        page=ctx.new_page()
        for base,mode in ((public,"public"),(local,"local")):
            assert page.goto(base+"/?view=history").ok
            assert page.evaluate("LAB_SHARED.mode")==mode
            rows=load_rows(page)
            assert set(rows)=={"SHARED","SHARED-ALT","EXTERNAL",repeats[1]["id"]},rows
            assert rows["SHARED"]["prefix"]==1 and rows["EXTERNAL"]["prefix"] is None
            assert rows[repeats[1]["id"]]["prefix"]==32
            assert len({item["dataType"] for item in rows.values()})==3
            verify_shared_chart(page, base)
            assert page.goto(base+"/?view=compare").ok
            select_metric(page, "qps")
            # Exercise the chart's defensive branch with an inconsistent read projection.
            # The normal publication workflow already excludes this process from the table.
            guarded=page.evaluate("""()=>{
              const process={...v7rows()[0],r:{__result:'QA-unpublished-process'}};
              const prior=compareMethod9;
              try {
                compareMethod9=row=>row===process.r?'slo_process':prior(row);
                return v7compareCharts([process,v7rows()[1]]);
              } finally {compareMethod9=prior;}
            }""")
            assert '摸高过程仅用于轨迹分析' in guarded and 'data-compare-metric' not in guarded
            for earlier in ("SHARED", "EXTERNAL"):
                page.locator('[data-b7="cmp-clear"]').click()
                pick(page, earlier)
                pick(page, repeats[1]["id"])
                expect(page.locator('[data-compare-notice]')).to_contain_text("测试方法不同")
                assert page.locator('#chart-cmp-qps [data-b7-detail-label]').count()==2
                pick(page, "EXTERNAL" if earlier=="SHARED" else "SHARED")
                assert page.locator('#chart-cmp-qps [data-b7-detail-label]').count()==3
                assert page.locator('[data-compare-metric="qps"] thead th').count()==4
            print("PASS CT-02/04 real published fixed/existing/final combinations",flush=True)
        assert page.goto(admin+"/admin.html").ok
        assert page.evaluate("LC_ADMIN && LAB_SHARED.mode==='admin'")
        assert len(page.evaluate("v7rows()"))==4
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
    # Existing consoles know the query entry point but may predate the dedicated AI job.
    if os.environ.get("LAB_QA_AI_SEPARATE") != "1":
        from test_ai_analysis import main as test_ai_analysis
        print("Running test_ai_analysis.py with baseline query acceptance", flush=True)
        test_ai_analysis()
