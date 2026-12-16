"""Regression for adjacent-level explanations. Only isolated, synthetic Run records are used."""
import argparse
import csv
import io
import json
import os
from functools import partial
from http.server import ThreadingHTTPServer
from pathlib import Path

from playwright.sync_api import sync_playwright
from test_pa_browser import ROOT, STORAGE, fixture
from test_workload_catalog import QuietFiles, running


def sample():
    data = fixture()
    for suite, run, (level, qps, latency) in zip(data["suites"], data["results"], [
        (48, 1.25, 12000), (64, 1.585, 13124.1), (80, 1.8038, 13448.5), (96, 1.8989, 22647.7)
    ]):
        suite["rows"][0].update(concurrency=level, data_num=level*10)
        run["values"].update(max_concurrency=level, total_req=level*10, qps=qps, ttft_p90=latency)
    return data


def screenshot(page, screens, name):
    if screens:
        screens.mkdir(exist_ok=True, parents=True)
        page.screenshot(path=screens / (name+".png"), animations="disabled")


def check_table(page, screens):
    table = page.locator("#pa-intervals")
    table.locator("..").locator("summary").click()
    toggle = page.locator("[data-pa=showOverall]")
    assert not toggle.is_checked() and not table.locator('[data-pa-calc=overall]').count()
    assert table.locator("th").all_inner_texts() == [
        "并发档位", "并发增幅", "QPS 增幅", "并发增长收益率", "TTFT P90 增幅", "TPOT P90 增幅", "分析结论"]
    assert not page.locator('#pa-help').evaluate('e=>e.open')
    page.locator('#pa-help summary').click()
    assert "低于 6%" in page.locator("#pa-rule-example").inner_text()
    insight = page.locator("#pa-insights").inner_text()
    assert all(s in insight for s in ("64 → 80", "55.2%", "80 → 96", "68.4%", "优先复测", "64～80")), insight
    row = table.locator("tbody tr").nth(1)
    gain = row.locator("[data-pa-calc=gain]")
    assert gain.inner_text() == "55.2%" and "pa-warning" in gain.get_attribute("class")
    page.locator('#pa-summary').evaluate("e=>e.closest('section').scrollIntoView({block:'center'})")
    screenshot(page, screens, "intervals")
    gain.focus()
    gain.press("Enter")
    calc = page.locator("#drawerbody .pa-calc")
    assert "55.218%" in page.locator("#drawerhead").inner_text()
    assert all(s in calc.inner_text() for s in [
        "QPS 增幅 ÷ 并发增幅", "1.585", "1.8038", "0.39625", "0.2188", "55.218%", "低于 60%", "收益递减候选"])
    assert calc.locator("button[data-pa-point]").count() == 2
    assert not page.locator("#drawerbody .t108-bar").count()
    screenshot(page, screens, "calculation")
    page.keyboard.press("Escape")
    assert gain.evaluate("e=>document.activeElement===e")
    toggle.check()
    assert "单位并发吞吐保持率" in table.inner_text()
    for key, expected in [("dx","25.000%"), ("q","13.804%"), ("overall","91.044%"),
                          ("delay","2.472%"), ("tpot","0.000%")]:
        row.locator(f"[data-pa-calc={key}]").click()
        assert expected in calc.inner_text(), (key, calc.inner_text())
        if key == "overall":
            assert "1.98125" in calc.inner_text()
            screenshot(page, screens, "overall")
        if key == "delay":
            assert "20.275" in calc.inner_text()
        page.locator("#drawerhead button").click()
    row.locator("[data-pa-calc=runs]").click()
    calc.locator("button[data-pa-point]").first.click()
    assert "Run 明细" in page.locator("#drawerhead").inner_text()
    page.keyboard.press("Escape")
    toggle.uncheck()
    with page.expect_download() as dl:
        page.locator("[data-pa-export=intervals]").click()
    rows = list(csv.DictReader(io.StringIO(dl.value.path().read_text(encoding="utf-8-sig"))))
    assert len(rows) == 3
    assert round(float(rows[1]["整体效率百分比"]), 3) == 91.044
    assert round(float(rows[1]["新增效率百分比"]), 3) == 55.218
    threshold = page.locator("[data-pa=gain]")
    threshold.fill("50")
    assert "低于 5%" in page.locator("#pa-rule-example").inner_text()
    assert "pa-warning" not in gain.get_attribute("class") and "64～80" not in page.locator("#pa-insights").inner_text()
    gain.click()
    assert "未低于 50%" in calc.inner_text()
    page.keyboard.press("Escape")
    threshold.fill("60")
    page.locator("#toast").wait_for(state="hidden")
    for width in (1440,1280,1024,980,768,420,390,320):
        page.set_viewport_size({"width":width,"height":880})
        assert page.evaluate("document.documentElement.scrollWidth<=innerWidth"), width
        assert width < 1200 or table.locator(".b7scroll").evaluate("e=>e.scrollWidth<=e.clientWidth")
        gain.click()
        assert calc.evaluate("e=>e.scrollWidth<=e.clientWidth"), width
        assert page.locator("#drawerbody").evaluate("e=>e.scrollWidth<=e.clientWidth"), width
        if width == 390:
            screenshot(page, screens, "mobile")
        page.keyboard.press("Escape")
    page.set_viewport_size({"width":1280,"height":900})
    print("PASS default layout, all 6 calculations, Run trace, threshold refresh, CSV, keyboard and 8 widths")


def check_axes(page):
    # Read projections are kept in this test page, never written to the stored workspace.
    page.evaluate("""() => {
        const seed = paSnapshot().points[0];
        window.makeLevels = (values) => {
          paCache.points = values.map((v,i)=>({...seed, id:'test-'+i, runId:'pair-'+i,n:v.c?v.c*10:seed.n, ...v}));
          paState.chosen.clear();paState.reps.clear();paState.intervalPage=0;paRefreshGroups();paGrid.batch('all');
        };
    }""")
    table = page.locator("#pa-intervals")
    toggle = page.locator("[data-pa=showOverall]")
    axis = page.locator("[data-pa=axis]")
    for key, label, overall, left, right in [
        ("rate","请求速率","单位请求速率吞吐保持率",.5,1),
        ("cards","卡数","单卡吞吐保持率",4,8),
        ("input","输入长度",None,4096,8192),
        ("output","输出长度",None,50,100),
        ("prefix","公共前缀比例",None,.2,.4)]:
        axis.select_option(key)
        page.evaluate("""([key,x,y])=>makeLevels([x,y].map((v,i)=>({
            [key]:v,topology:"QA",qps:10+5*i,...(key==='prefix'?{g:1,prefixTest:true,dataset:'QA'}:{})
        })))""", [key,left,right])
        assert label+"增幅" in table.inner_text(), (key,table.inner_text())
        if overall:
            assert not toggle.is_checked() and label+"增长收益率" in table.inner_text()
            toggle.check()
            assert overall in table.inner_text()
            table.locator("[data-pa-calc=gain]").click()
            assert label+"增幅" in page.locator(".pa-formula").inner_text()
            assert "50.000%" in page.locator("#drawerhead").inner_text()
            page.keyboard.press("Escape")
        else:
            assert not toggle.count() and "增长收益率" not in table.inner_text()
            assert not page.locator("#pa-insights").inner_text()
            assert page.locator("[data-pa=gain]").is_disabled()
            assert "负载敏感性" in page.locator("#pa-sensitivity").inner_text()
    axis.select_option("c")
    print("PASS request rate, cards, input, output and prefix axes")


def check_edges(page):
    table = page.locator("#pa-intervals")
    page.evaluate("""()=>makeLevels([{c:10,qps:1,ttft90:100},{c:20,qps:1.6,ttft90:150}])""")
    assert not table.locator(".pa-warning").count()
    assert table.locator("[data-pa-calc=gain]").inner_text() == "60.0%"
    page.evaluate("""()=>makeLevels([{c:10,qps:1,ttft90:100},{c:20,qps:1.599999,ttft90:150.0001}])""")
    assert table.locator("button.pa-warning").count() == 2
    assert table.locator("[data-pa-calc=gain]").inner_text() == "59.9999%"
    assert table.locator("[data-pa-calc=delay]").inner_text() == "50.0001%"
    page.evaluate("""()=>makeLevels([{c:10,qps:0},{c:20,qps:3},{c:30,qps:null}])""")
    assert not table.locator("[data-pa-calc=gain]").count() and "起点为零" in table.inner_text()
    assert "缺少原值" in table.inner_text()
    page.evaluate("""()=>makeLevels([{c:10,qps:1},{c:20,qps:0},{c:30,qps:3},{c:30,qps:4}])""")
    assert table.locator("[data-pa-calc=gain]").inner_text()=="-100.0%"
    assert "待选代表" in table.inner_text()
    page.evaluate("""()=>makeLevels([{c:10,qps:2},{c:20,qps:3,scopes:{qps:'conflicting'}}])""")
    assert not table.locator("[data-pa-calc=gain]").count()
    assert "统计口径" in table.inner_text() and not page.locator("#pa-insights").inner_text()
    page.evaluate("""()=>makeLevels(Array.from({length:64},(_,i)=>({c:i+1,qps:i+1})))""")
    page.locator("[data-pa=intervalPageNext]").click()
    table.locator("[data-pa-calc=gain]").first.click()
    assert "61 → 62" in page.locator("#drawerhead").inner_text()
    assert "pair-60" in page.locator(".pa-pair-table").inner_text()
    page.keyboard.press("Escape")
    page.evaluate("""()=>makeLevels(['A','B'].flatMap((model,i)=>[
        {model,c:1,qps:10},{model,c:2,qps:12+i*3}]))""")
    table.locator("[data-pa-calc=gain]").last.click()
    assert "50.000%" in page.locator("#drawerhead").inner_text()
    assert "pair-3" in page.locator(".pa-pair-table").inner_text()
    page.keyboard.press("Escape")
    page.locator("[data-pa=none]").click()
    assert not page.locator("#pa-insights").inner_text() and not table.locator("button").count()
    print("PASS equality, near-boundary rounding, zero, missing, decline, conflicting scope, pending, pagination and group isolation")


def main(screens):
    with running(ThreadingHTTPServer(("127.0.0.1",0),partial(QuietFiles,directory=str(ROOT/"dist")))) as base, sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path=os.environ.get("PLAYWRIGHT_CHROMIUM_EXECUTABLE"))
        context = browser.new_context(accept_downloads=True, viewport={"width":1280,"height":900})
        context.add_init_script(f"localStorage.setItem({json.dumps(STORAGE)}, {json.dumps(json.dumps(sample()))})")
        page = context.new_page()
        errors = []
        page.on("pageerror", lambda exc:errors.append(str(exc)))
        page.set_default_timeout(6000)
        page.goto(base+"/index.html?view=performanceAnalysis")
        page.locator("#pa-summary table").wait_for()
        initial = page.evaluate("localStorage.getItem(STORAGE)")
        page.click('[data-pa=multiOnly]')
        check_table(page,screens)
        check_axes(page)
        check_edges(page)
        assert page.evaluate("localStorage.getItem(STORAGE)") == initial
        assert not errors, errors
        context.close()
        browser.close()
    print("PASS no workspace changes or script errors")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--screens",type=Path)
    main(parser.parse_args().screens)
