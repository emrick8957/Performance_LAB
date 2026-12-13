"""Run the actual built OPS analysis documents against a synthetic, deterministic API.

No customer inputs or production data. This is a UI contract test, not an engine
oracle or a substitute for test_ops_integration.py with approved private inputs.
"""
import argparse
import csv
from datetime import date, timedelta
import hashlib
import json
from pathlib import Path
import struct
from tempfile import TemporaryDirectory

from playwright.sync_api import sync_playwright, expect

ROOT = Path(__file__).resolve().parents[1]
DAY = date(2026, 12, 8)


def spec(key, name, window, unit, group, op):
    return dict(key=key, id=key, name=name, window=window, unit=unit, group=group,
                op=op, grain="日粒度", agg={"SUM":"求和","OBS_AVG":"平均","MAX":"峰值","LATEST":"快照"}[op])


SPECS = [
    spec("qa-token-day", "Token 总量", "全天", "百万Token", "load", "SUM"),
    spec("qa-token-shift", "Token 总量", "8-18h", "百万Token", "load", "SUM"),
    spec("qa-ttft", "首 Token 时延", "全天", "s", "experience", "OBS_AVG"),
    spec("qa-util", "NPU 利用率", "全天", "%", "efficiency", "OBS_AVG"),
    spec("qa-peak", "QPS峰值", "QPM峰值窗口", "req/s", "load", "MAX"),
    spec("qa-cards", "关联卡数", "全天", "卡", "resource", "LATEST"),
]


def period(d, begin, end, calendar):
    start, stop = date.fromisoformat(begin), date.fromisoformat(end)
    points = []
    for i in range((stop-start).days+1):
        day = start+timedelta(days=i)
        eligible = calendar=="natural" or day.weekday()<5
        value = None if not eligible or i==1 else 0 if i==2 else 100+i
        status = "非统计日" if not eligible else "指标缺失" if value is None else "真实零" if value==0 else "有效"
        points.append(dict(date=day.isoformat(), eligible=eligible, status=status, value=value))
    expected = [p for p in points if p["eligible"]]
    used = [p for p in expected if p["value"] is not None]
    values = [p["value"] for p in used]
    lo,hi = (min(values),max(values)) if values else (None,None)
    value = None if not values else {"SUM":lambda:sum(values),"OBS_AVG":lambda:sum(values)/len(values),
                                      "MAX":lambda:max(values),"LATEST":lambda:values[-1]}[d["op"]]()
    summary=dict(expected=len(expected),observed=len(used),partial=len(expected)!=len(used),
                 last={k:used[-1][k] for k in ("date","value")} if used else None,value=value,
                 min=lo,max=hi,minDates=[p["date"] for p in used if p["value"]==lo],
                 maxDates=[p["date"] for p in used if p["value"]==hi],
                 direction="低" if d["key"]=="qa-ttft" and lo!=hi else "",
                 reasons=sorted({p["status"] for p in expected if p["value"] is None}))
    return dict(points=points,summary=summary)


def packet(q, snapshot):
    start,end=date.fromisoformat(q["start"]),date.fromisoformat(q["end"])
    size=(end-start).days+1
    bs=q.get("bStart",(start-timedelta(days=size)).isoformat())
    be=q.get("bEnd",(start-timedelta(days=1)).isoformat())
    result=[]
    for key in q["keys"]:
        d=next(s for s in SPECS if s["key"]==key)
        a,b=period(d,q["start"],q["end"],q["calendar"]),period(d,bs,be,q["calendar"])
        result.append(dict(spec=d,a=a,b=b,comparison=dict(delta=None,rate=None,deltaUnit=d["unit"],reasons=["覆盖不足"],zeroBase=False)))
    ident=hashlib.sha256(json.dumps(q,sort_keys=True).encode()).hexdigest()
    return dict(snapshot=snapshot,queryId=ident,stale=False,result=result)


class Fake:
    def __init__(self, role, html):
        self.role,self.html=role,html
        self.snapshot="QA-0001";self.revision=1;self.acl=1;self.allowed=role!="guest"
        self.revoked=False;self.query=[];self.exports=[];self.writes=[]
        self.extra_specs=[]
        self.templates=[dict(owner="preset",name="综合运营观察",revision=0,value={"keys":[SPECS[0]["key"],SPECS[2]["key"]]})]

    def catalog(self):
        groups=[]
        if not self.revoked:
            for source,model,subset in [("daily","QA Model A",SPECS+self.extra_specs),("daily","QA Model B",SPECS[:4]),
                                        ("master","QA Model A",SPECS[:4]),("master","QA Model B",SPECS[:4])]:
                groups.append(dict(source=source,model=model,raw=["QA native"] if self.role=="local" else [],
                                   keys=subset,**{"from":"2026-01-01","to":DAY.isoformat()}))
        return dict(snapshot=self.snapshot if groups else None,revision=self.revision,aclRevision=self.acl,
                    canExport=self.allowed and not self.revoked,items=groups)

    def route(self, route):
        req=route.request;path=req.url.split("ops-ui.test",1)[-1].split("?",1)[0]
        if path=="/ops/analysis":
            html=self.html.replace(b"<body>",f'<body data-ops-role="{self.role}">'.encode(),1)
            route.fulfill(status=200,content_type="text/html; charset=utf-8",body=html);return
        data=req.post_data_json if req.method=="POST" else None
        status=200
        if path=="/api/ops/session":result=dict(role=self.role,csrf="fixture")
        elif path=="/api/ops/catalog":result=self.catalog()
        elif path=="/api/ops/snapshot":result={k:self.catalog()[k] for k in ("snapshot","revision","aclRevision")}
        elif path=="/api/ops/analysis-templates":
            if data is not None:
                if self.role=="guest":status,result=403,{"error":"guest"}
                else:
                    self.writes.append(data)
                    self.templates=[t for t in self.templates if t["name"]!=data["name"] or t["owner"]!="lab"]
                    revision=data["revision"]+1
                    self.templates.append(dict(owner="lab",name=data["name"],revision=revision,
                                               value=data["value"],deleted=data["value"] is None))
                    result={"revision":revision}
            else:result=self.templates
        elif path=="/api/ops/query":
            if "cancel" in data:result={"cancelled":True}
            else:
                self.query.append(data);result=packet(data["query"],data["snapshot"])
        elif path=="/api/ops/visibility":
            status,result=(403,{"error":"revoked"}) if self.revoked else (200,{"stale":data["snapshot"]!=self.snapshot})
        elif path=="/api/ops/lineage":result={"result":[{"sheet":"QA-only","cell":"A1","value":0}]}
        elif path=="/api/ops/export":
            self.exports.append(data)
            if not self.allowed:status,result=403,{"error":"not authorized"}
            else:result=packet(data["query"],data["snapshot"])
        else:status,result=404,{"error":"unknown fixture route"}
        route.fulfill(status=status,content_type="application/json",body=json.dumps(result,ensure_ascii=False))


def assert_png(path):
    raw=path.read_bytes()
    assert raw[:8]==b"\x89PNG\r\n\x1a\n"
    width,height=struct.unpack(">II",raw[16:24])
    assert width==900 and height>450,(width,height)


def check_trend_layout(page, role):
    columns=page.locator("#columns")
    note=page.get_by_text("当前宽度仅支持单列",exact=True)
    def check_cards(count):
        cards=page.locator("#results .ops-trend-card")
        a,b=cards.first.bounding_box(),cards.nth(1).bounding_box()
        if count==2:
            assert a["y"]==b["y"] and a["x"]+a["width"]<=b["x"],(role,a,b)
        else:
            assert a["x"]==b["x"] and a["y"]+a["height"]<=b["y"],(role,a,b)

    expect(columns).to_have_value("2")
    check_cards(2)
    for width in (1024,980,901,390):
        page.set_viewport_size({"width":width,"height":900})
        expect(columns).to_be_hidden()
        expect(note).to_be_visible()
        expect(columns).to_have_value("2")
        check_cards(1)
        assert page.evaluate("document.documentElement.scrollWidth<=innerWidth")
    if role!="guest":
        with page.expect_download() as dl:
            page.locator("#png").click()
        png=Path(dl.value.path()).read_bytes()
        assert png[:8]==b"\x89PNG\r\n\x1a\n" and struct.unpack(">I",png[16:20])[0]==1800
    page.set_viewport_size({"width":1085,"height":900})
    expect(note).to_be_hidden()
    expect(columns).to_be_visible()
    expect(columns).to_have_value("2")
    check_cards(2)
    columns.select_option("1")
    check_cards(1)
    page.set_viewport_size({"width":980,"height":900})
    expect(columns).to_be_hidden()
    expect(note).to_be_visible()
    page.set_viewport_size({"width":1440,"height":1000})
    expect(columns).to_have_value("1")
    check_cards(1)
    columns.select_option("2")
    check_cards(2)


def check_compact_layout(page, role):
    page.set_viewport_size({"width":1406,"height":850})
    panel=page.locator(".ops-analysis-condition")
    assert panel.bounding_box()["height"]<=(220 if role=="local" else 180),role
    assert page.locator("#resultPanel").bounding_box()["height"]<=110,role
    expect(panel.locator(".panelhead #templates")).to_be_visible()
    expect(page.get_by_text("尚未执行分析",exact=True)).to_have_count(1)
    expect(page.locator("#resultActions")).to_be_hidden()
    expect(page.locator("#trendTools")).to_be_hidden()
    expect(page.locator("[data-tab=trend]")).to_be_disabled()
    for width in (1406,1085,390):
        page.set_viewport_size({"width":width,"height":850})
        quick=page.locator(".ops-quick").bounding_box()
        assert quick["y"]+quick["height"]<=page.locator("#start").bounding_box()["y"],(role,width)
        assert page.evaluate("document.documentElement.scrollWidth<=innerWidth"),(role,width)
    page.set_viewport_size({"width":1440,"height":1000})


def download_csv(page):
    with page.expect_download() as dl:
        page.locator("#csv").click()
    with Path(dl.value.path()).open(encoding="utf-8-sig",newline="") as stream:
        return list(csv.DictReader(stream))


def check(browser, htmls):
    evidence=[]
    for role in ("lab","guest","local"):
        fake=Fake(role,htmls["analysis-guest.html" if role=="guest" else "analysis.html"])
        ctx=browser.new_context(viewport={"width":1440,"height":1000},accept_downloads=True)
        page=ctx.new_page();errors=[];page.on("pageerror",lambda e:errors.append(str(e)))
        page.route("http://ops-ui.test/**",fake.route)
        page.goto("http://ops-ui.test/ops/analysis")
        page.wait_for_function("analysis.catalog !== null && analysis.templates.length > 0")
        expect(page.locator("#metricPicker")).not_to_have_attribute("open","")
        expect(page.locator("#raw")).to_be_visible() if role=="local" else expect(page.locator("#raw")).to_be_hidden()
        check_compact_layout(page,role)
        page.locator("#metricPicker summary").click()
        page.locator("#clearMetrics").click()
        page.locator("#metricGroup").select_option("load")
        page.locator("#metricSearch").fill("Token 总量")
        expect(page.locator("#metrics label:visible")).to_have_count(2)
        page.locator("#metrics label:visible input").nth(0).check()
        page.locator("#metrics label:visible input").nth(1).check()
        expect(page.locator("#selectedCount")).to_have_text("2")
        expect(page.locator("#metricChips")).to_contain_text("全天")
        expect(page.locator("#metricChips")).to_contain_text("8-18h")
        page.locator("#title").click()
        assert not page.locator("#metricPicker").evaluate("(n)=>n.open")
        page.locator("#metricPicker summary").click()
        page.keyboard.press("Escape")
        assert not page.locator("#metricPicker").evaluate("(n)=>n.open")
        page.locator("#model").select_option("QA Model B")
        assert page.evaluate("selectedKeys()")==["qa-token-day","qa-token-shift"]
        page.locator("#model").select_option("QA Model A")
        page.locator("#metricPicker summary").click()
        page.locator("#metricGroup").select_option("")
        page.locator("#metricSearch").fill("")
        for idx in (2,3,4,5):page.locator("#metrics input").nth(idx).check()
        page.locator("#finishMetrics").click()
        page.locator("#source").select_option("master")
        assert page.evaluate("selectedKeys()")==[s["key"] for s in SPECS[:4]]
        expect(page.locator("#selectionNotice")).to_contain_text("2 项")
        page.locator("#source").select_option("daily")
        assert page.evaluate("selectedKeys()")==[s["key"] for s in SPECS[:4]]
        page.locator("#metricChips [data-remove-metric]").nth(1).click()
        assert "qa-token-shift" not in page.evaluate("selectedKeys()")
        page.locator("#metricPicker summary").click()
        for idx in (1,4,5):page.locator("#metrics input").nth(idx).check()
        page.locator("#finishMetrics").click()
        page.locator("[data-recent='14']").click()
        expect(page.locator("#start")).to_have_value("2026-11-25")
        expect(page.locator("#end")).to_have_value("2026-12-08")
        page.locator("#customB").select_option("1")
        expect(page.locator("#bStart")).to_have_value("2026-11-11")
        expect(page.locator("#bEnd")).to_have_value("2026-11-24")
        page.locator("#customB").select_option("0")
        assert not fake.query
        page.locator("#execute").click()
        expect(page.locator("#results .ops-trend-card")).to_have_count(6,timeout=15000)
        first=page.locator("#results .ops-trend-card").first
        assert first.bounding_box()["y"]-page.locator("#resultPanel").bounding_box()["y"]<=90,role
        expect(page.locator("#trendTools")).to_be_visible()
        expect(page.locator("#detailTools")).to_be_hidden()
        check_trend_layout(page,role)
        expect(first.locator(".ops-stat")).to_have_count(4)
        expect(first.locator(".ops-stat").nth(1)).to_contain_text("周期累计（部分）")
        expect(page.locator("#results .ops-trend-card").nth(1)).to_contain_text("日值平均")
        expect(page.locator("#results .ops-trend-card")).to_have_count(6)
        labels=page.locator("#results .ops-stat-grid").all_inner_texts()
        assert any("周期最大值" in label for label in labels)
        assert any("期内最近快照" in label for label in labels)
        stats=page.locator("#results .ops-stat-grid").all_inner_texts()
        zero=first.locator("[data-value-point='2026-11-27']")
        expect(zero).to_have_count(1)
        original=page.evaluate("JSON.stringify(analysis.executed)")
        expect(page.locator("#sourceDates")).to_contain_text("2026-12-08")
        expect(page.locator("#executed")).to_contain_text("6 项指标")
        page.locator("[data-tab=compare]").click()
        expect(page.locator("#compareCount")).to_be_visible()
        expect(page.locator("#trendTools")).to_be_hidden()
        page.set_viewport_size({"width":1085,"height":850})
        assert page.locator(".ops-execution").bounding_box()["height"]<=36,role
        page.set_viewport_size({"width":1440,"height":1000})
        if role!="guest":
            expect(page.locator("#csv")).to_have_text("对比 CSV")
            rows=download_csv(page)
            assert len(rows)==6 and {"指标","窗口","单位","A期","B期"}<=rows[0].keys()
        expect(page.locator("#comparisonPeriods")).to_contain_text("2026-11-11")
        expect(page.locator("#comparisonPeriods")).to_contain_text("2026-11-24")
        expect(page.locator("#results th").filter(has_text="单位").first).to_be_visible()
        page.locator("[data-tab=detail]").click()
        expect(page.locator("#compareCount")).to_be_hidden()
        expect(page.locator("#detailTools")).to_be_visible()
        page.locator("#period").select_option("both")
        page.locator("#detailMetric").select_option("qa-token-shift")
        page.locator("#detailStatus").select_option("指标缺失")
        detail=page.locator("#results tbody tr")
        expect(detail).to_have_count(2)
        assert {row.locator("td").nth(1).inner_text() for row in detail.all()}=={"A","B"}
        assert all("8-18h" in row.inner_text() for row in detail.all())
        if role!="guest":
            rows=download_csv(page)
            assert len(rows)==2 and {r["期间"] for r in rows}=={"A","B"}
            assert all(r["状态"]=="指标缺失" and r["窗口"]=="8-18h" for r in rows)
        page.locator("[data-tab=trend]").click()
        assert first.locator("[data-axis-date]").count()>3
        page.locator("#hide").check()
        assert page.locator("#results .ops-stat-grid").all_inner_texts()==stats
        assert page.evaluate("JSON.stringify(analysis.executed)")==original
        page.locator("#zoom").select_option("7")
        assert page.locator("#results .ops-stat-grid").all_inner_texts()==stats
        first.locator("[data-expand]").click()
        expect(page.locator("#dialog[open] .ops-stat")).to_have_count(4)
        page.keyboard.press("Escape")
        first.locator("svg.chart").focus();page.keyboard.press("ArrowRight")
        assert first.locator(".cursor").get_attribute("visibility")=="visible"
        assert page.locator("#results .cursor[visibility=visible]").count()==6
        page.keyboard.press("Enter")
        expect(page.locator("#dialog[open]")).to_be_visible()
        page.keyboard.press("Escape")
        page.locator("[data-recent='7']").click()
        expect(page.locator("#draftStatus")).to_contain_text("条件已修改")
        expect(page.locator("#start")).to_have_value("2026-12-02")
        page.locator("#showConditions").click()
        facts=page.locator("#dialog[open] .ops-executed-facts")
        expect(facts).to_contain_text("2026-11-25")
        expect(facts).not_to_contain_text("2026-12-02")
        expect(facts).to_contain_text("QA-0001")
        expect(facts.locator("li")).to_have_count(6)
        page.keyboard.press("Escape")
        assert len(fake.query)==1 and page.evaluate("JSON.stringify(analysis.executed)")==original
        if role=="guest":
            assert not page.locator("#csv,#png,#saveTemplate,[data-chart-png]").count()
            assert not fake.exports
        else:
            with page.expect_download() as dl:first.locator("[data-chart-png]").click()
            assert_png(Path(dl.value.path()))
            assert fake.exports[-1]["query"]==fake.query[-1]["query"]
            svg=page.evaluate("chartExportSvg(analysis.executed.result[0],analysis.executed,{...layout})")
            for token in ("周期累计","周期覆盖","日值","可视日均","QA Model A","指标缺失","2026-11-25","QA-0001","SUM","中国工作日历"):
                assert token in svg,token
            page.locator("#templates").select_option("0")
            page.locator("#applyTemplate").click()
            assert page.evaluate("selectedKeys()")==["qa-token-day","qa-ttft"]
            page.once("dialog",lambda d:d.accept("QA saved"))
            page.locator("#saveTemplate").click()
            expect(page.locator("#templates option").last).to_have_text("QA saved")
            assert fake.writes[-1]["value"]["keys"]==["qa-token-day","qa-ttft"]
            assert fake.writes[-1]["value"]["layout"]["cols"]==2
            page.locator("#columns").select_option("1")
            page.set_viewport_size({"width":980,"height":900})
            page.locator("#applyTemplate").click()
            expect(page.locator("#columns")).to_be_hidden()
            expect(page.locator("#columns")).to_have_value("2")
            page.set_viewport_size({"width":1440,"height":1000})
            expect(page.locator("#columns")).to_be_visible()
            cards=page.locator("#results .ops-trend-card")
            assert cards.first.bounding_box()["y"]==cards.nth(1).bounding_box()["y"]
            page.once("dialog",lambda d:d.accept())
            page.locator("#deleteTemplate").click()
            expect(page.locator("#templates option").filter(has_text="QA saved")).to_have_count(0)
            assert fake.writes[-1]["revision"]==1 and fake.writes[-1]["value"] is None
            assert len(fake.query)==1
            fake.allowed=False;fake.acl+=1
            page.evaluate("poll()")
            assert not page.locator("#csv,#png,[data-chart-png]").count()
        fake.snapshot="QA-0002";fake.revision+=1
        saved_keys=page.evaluate("selectedKeys()")
        page.evaluate("poll()")
        assert page.evaluate("selectedKeys()")==saved_keys
        expect(page.locator("#draftStatus")).to_contain_text("已有新版本，当前结果仍使用上次分析的数据")
        for width in (1440,1280,980,390):
            page.set_viewport_size({"width":width,"height":1000})
            page.wait_for_function("""() => {const svg=document.querySelector('#results svg.chart');
                return svg && svg.viewBox.baseVal.width===chartWidth(svg)}""")
            tick=first.locator("[data-axis-date]").first
            assert tick.evaluate("n=>n.getBoundingClientRect().height")>=10,(role,width)
            page.locator("#metricPicker summary").click()
            assert page.evaluate("""() => {
                const p=document.querySelector('.ops-picker-panel').getBoundingClientRect();
                return p.left>=-1&&p.right<=innerWidth+1&&document.documentElement.scrollWidth<=innerWidth;
            }"""),(role,width)
            page.keyboard.press("Escape")
        if role=="guest":
            page.route("**/api/ops/visibility", lambda route:route.abort())
            page.evaluate("poll()")
            expect(page.locator("#notice")).to_contain_text("暂时无法核实访问权限")
            assert page.locator("#results .ops-trend-card").count()==0
            assert not page.locator("#dialog").is_visible()
            page.unroute("**/api/ops/visibility")
            page.locator("#execute").click()
            expect(page.locator("#results .ops-trend-card").first).to_be_visible()
        fake.revoked=True;fake.acl+=1
        page.evaluate("poll()")
        expect(page.locator("#executed")).to_have_text("尚未执行分析")
        expect(page.locator("#resultActions")).to_be_hidden()
        expect(page.locator("#trendTools")).to_be_hidden()
        assert page.locator("#results .ops-trend-card").count()==0
        if role=="lab":
            fake.revoked=False;fake.acl+=1
            fake.extra_specs=[spec(f"qa-limit-{i}",f"容量 {i}","全天","次","load","SUM") for i in range(30)]
            page.evaluate("poll()")
            page.locator("#resetAnalysis").click()
            assert page.evaluate("selectedKeys()")==["qa-token-day","qa-ttft"]
            page.locator("#metricPicker summary").click();page.locator("#clearMetrics").click()
            for choice in page.locator("#metrics input").all()[:33]:
                choice.click()
            expect(page.locator("#selectedCount")).to_have_text("32")
            expect(page.locator("#selectionNotice")).to_contain_text("32")
            assert len(page.evaluate("selectedKeys()"))==32
            page.locator("#clearMetrics").click();expect(page.locator("#execute")).to_be_disabled()
            page.keyboard.press("Escape")
            page.locator("#resetAnalysis").click()
            waiting=[];cancelled=[];held=[]
            def pending(route):
                data=route.request.post_data_json
                if "cancel" in data:
                    cancelled.append(data["cancel"]);fake.route(route)
                else:
                    waiting.append(data["requestId"])
                    held.append(route)
            page.route("**/api/ops/query",pending)
            page.locator("#execute").click()
            expect(page.locator("#cancel")).to_be_visible()
            with page.expect_response(lambda r:r.url.endswith("/api/ops/query") and "cancel" in (r.request.post_data_json or {})):
                page.locator("[data-recent='7']").click()
            assert cancelled==waiting and len(waiting)==1
            assert page.evaluate("analysis.executed===null && analysis.request===null")
            held.pop().abort()
        assert not errors,errors
        evidence.append(role+"：指标选择、草稿、统计卡、轴、联动、导出权限、快照及窄屏")
        ctx.close()
    return evidence


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--browser",type=Path,required=True)
    parser.add_argument("--receipt",type=Path)
    args=parser.parse_args()
    # Release pipeline has already built dist with its private input. Only OPS
    # documents are opened; mock API never receives LAB or customer data.
    htmls={n:(ROOT/"dist"/n).read_bytes() for n in ("analysis.html","analysis-guest.html")}
    with sync_playwright() as pw:
        browser=pw.chromium.launch(executable_path=str(args.browser),headless=True)
        evidence=check(browser,htmls)
        browser.close()
    if args.receipt:args.receipt.write_text(json.dumps(evidence,ensure_ascii=False,indent=2),encoding="utf8")
    print("OPS_ANALYSIS_UI_OK",len(evidence))
