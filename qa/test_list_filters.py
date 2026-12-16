"""Browser regression for the consolidated list filters and source case selection."""
import argparse
from functools import partial
from http.server import ThreadingHTTPServer
import json
import os
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

from shared_store import empty_workspace
from test_shared_store import suite
from test_workload_catalog import (
    ROOT, QuietFiles, apply_filter, choose_cases, column_filter, go, running, wizard,
)


STORAGE = "performance-lab-v06-20261205"
OLD_PREFS = STORAGE + "-table-preferences-v1"
CURRENT_PREFS = STORAGE + "-table-preferences-v2"
SOURCE = '[data-scroll-key="standard-source"]'
LOADS = '#load-directory'
POINTS = '#case-points'
HISTORY = '[data-t108-id="suites|suite-list"]'
RESULTS = '[data-t108-id="results|suite-list"]'


def fixture():
    data = empty_workspace()
    for index, (route, created) in enumerate([
        ("MA_SERVICE", "2026-12-14T16:25:00Z"),
        ("ASCEND_NATIVE", "2026-12-14T17:10:00Z"),
        ("MA_SERVICE", "2026-12-14T15:55:00Z"),
    ], 1):
        record = suite(f"TS-{index:06}", f"筛选测试套 {index}")
        record.update(route=route, created=created, remark="QA 夜间复测" if index < 3 else "QA 首次测试")
        record["profile"].update(model="DeepSeek-V4-Flash", device="Atlas 800I A3", version="0.30.0", cards=24)
        data["suites"].append(record)
    data["workloadCatalog"] = dict(version=1, definitions=[], disabled=[], displayOrder=["W02","W01","W03","W04","W05","W06","W07"],
                                   tagsById={"W01":["基础长度场景","前缀复用场景"],"W02":["基础长度场景"],"W05":["前缀复用场景"]})
    return data


def set_prefill(context, items):
    payload = json.dumps(items, ensure_ascii=False)
    context.add_init_script(f"for (const [key,value] of Object.entries({payload})) if(localStorage.getItem(key)===null) localStorage.setItem(key,JSON.stringify(value))")


def rows(page, selector):
    return page.locator(selector + ' tbody tr:not(.t108-empty):visible')


def select_menu(page, table, field, label):
    menu = column_filter(page, table, field)
    menu.get_by_role("checkbox", name=label, exact=True).check()
    apply_filter(menu)


def clear_point_filters(page):
    page.locator(POINTS + " [data-t108-clear]").click()


def check_catalog(page, shot):
    assert page.locator('[data-load-search],[data-load-tag],[data-filter=caseWorkload]').count()==0
    loads = rows(page, LOADS)
    assert loads.count()==7
    expect(loads.first).to_have_attribute("data-load-id", "W02")
    assert rows(page, POINTS).count()==31
    with page.expect_download() as initial:
        page.locator('[data-action=export-cases]').click()
    all_cases = initial.value.path().read_bytes()
    menu = column_filter(page, LOADS, "workloadTags")
    menu.get_by_role("checkbox", name="前缀复用场景", exact=True).check()
    menu.get_by_role("checkbox", name="基础长度场景", exact=True).check()
    apply_filter(menu)
    assert loads.count()==3
    menu = column_filter(page, LOADS, "workloadTags")
    menu.get_by_label("多标签匹配方式").select_option("all")
    apply_filter(menu)
    expect(loads).to_have_count(1)
    expect(loads.first).to_have_attribute("data-load-id", "W01")
    assert rows(page, POINTS).count()==31
    menu = column_filter(page, LOADS, "workloadTags")
    menu.get_by_role("checkbox", name="未打标签", exact=True).check()
    assert not menu.get_by_role("checkbox", name="前缀复用场景", exact=True).is_checked()
    apply_filter(menu)
    assert loads.count()==4
    page.locator('.load-directory [data-t108-clear]').click()
    menu = column_filter(page, LOADS, "seq")
    menu.get_by_role("searchbox").fill("16K / 1K")
    menu.get_by_role("checkbox", name="16K / 1K", exact=True).check()
    apply_filter(menu)
    assert loads.count()==1
    page.locator('[data-load-toggle]').click()
    expect(page.locator(LOADS)).to_be_hidden()
    page.locator('[data-load-toggle]').click()
    expect(loads.first).to_have_attribute("data-load-id", "W02")
    select_menu(page, POINTS, "phase", "纯P")
    assert rows(page, POINTS).count()==7
    page.get_by_role("button", name="查看 W02 关联用例", exact=True).click()
    assert rows(page, POINTS).count()==5
    assert not page.evaluate("Object.hasOwn(PL108.preferences.filters['cases|standard-points'],'phase')")
    assert loads.count()==1
    select_menu(page, POINTS, "phase", "完整PD")
    assert rows(page, POINTS).count()==2
    with page.expect_download() as narrowed:
        page.locator('[data-action=export-cases]').click()
    assert narrowed.value.path().read_bytes()==all_cases
    shot("01-目录与评价点联动")
    clear_point_filters(page)
    menu=column_filter(page,POINTS,"input")
    menu.get_by_role("button",name="自定义范围").click()
    menu.get_by_label("下界").fill("16K")
    menu.get_by_label("上界").fill("16K")
    apply_filter(menu)
    assert rows(page,POINTS).count()==5
    clear_point_filters(page)
    page.locator(LOADS+' [data-t108-resize="workloadId"]').press("ArrowRight")
    assert page.evaluate("PL108.preferences.widths['cases|load-directory'].workloadId")>0
    page.locator('.load-directory [data-t108-widthreset]').click()
    assert 'cases|load-directory' not in page.evaluate("PL108.preferences.widths")
    print("PASS directory tags, K/Token, folding, column widths, exact related-case scope and identical complete export",flush=True)


def check_design(page, shot):
    go(page,"design")
    assert page.evaluate("W.selected")==[]
    expect(page.locator('[data-v6="next"]')).to_be_disabled()
    shot("00-Step01默认空选")
    assert page.locator('.wl-filters').count()==0
    assert page.locator(SOURCE+' th[data-t108-field="phase"]').inner_text().strip()=="测试方式"
    assert page.locator(SOURCE+' th[data-t108-field="workloadId"]').inner_text().strip()=="基础负载"
    wizard(page,"pick-suite","Core")
    assert page.evaluate("W.selected.length")>0
    wizard(page,"pick-suite","Unified")
    assert page.evaluate("W.selected")==[]
    choose_cases(page,"C03","C11")
    before=page.evaluate("JSON.stringify(W)")
    select_menu(page,SOURCE,"workloadTags","前缀复用场景")
    select_menu(page,SOURCE,"phase","纯P")
    assert page.evaluate("JSON.stringify(W)")==before
    assert page.locator("input[data-v6c=source]:visible").count()==2
    expect(page.locator("#source-count104")).to_contain_text("隐藏已选 2")
    wizard(page,"pick-all")
    assert page.evaluate("[...W.selected].sort()")==["C03","C11","P01","P05"]
    wizard(page,"pick-none")
    assert page.evaluate("W.selected")==["C03","C11"]
    shot("02-Step01筛选与保留选择")
    page.locator("[data-wl-only]").check()
    assert not page.locator('input[data-v6c=source]:visible').count()
    page.reload()
    assert page.evaluate("W.selected")==["C03","C11"]
    print("PASS empty Unified defaults, explicit selection, filter-only state and retained draft choices",flush=True)


def check_suites(page, shot):
    go(page,"suites")
    assert rows(page,HISTORY).count()==3
    assert page.locator('[data-suitefrom],[data-suitefilter],[data-suitesearch]').count()==0
    page.get_by_role("checkbox",name="选择测试套 TS-000002",exact=True).check()
    select_menu(page,HISTORY,"route","MA")
    assert rows(page,HISTORY).count()==2
    assert page.evaluate("lcSelected.size")==0
    menu=column_filter(page,HISTORY,"created")
    menu.get_by_label("下界").fill("2026-12-16")
    menu.get_by_label("上界").fill("2026-12-15")
    menu.get_by_role("button",name="应用",exact=True).click()
    expect(menu.locator(".t108-error")).to_contain_text("下界不能大于上界")
    menu.get_by_label("下界").fill("2026-12-15")
    apply_filter(menu)
    assert rows(page,HISTORY).count()==1
    expect(rows(page,HISTORY).first).to_contain_text("2026-12-15 00:25:00")
    page.locator('button[data-lc="select-all"]').click()
    assert page.evaluate("[...lcSelected]")==["TS-000001"]
    shot("03-历史测试套按路径和北京时间筛选")
    page.locator('button[data-lc="clear-selection"]').click()
    assert page.evaluate("lcSelected.size")==0
    go(page,"results")
    assert rows(page,RESULTS).count()==3
    menu=column_filter(page,RESULTS,"suite_name")
    menu.get_by_label("筛选子字段").select_option("sub:suiteSearch")
    menu.get_by_label("包含关键词").fill("夜间复测")
    menu.get_by_label("包含关键词").press("Enter")
    assert rows(page,RESULTS).count()==2
    shot("04-测试套与结果跨字段筛选")
    go(page,"suites")
    assert rows(page,HISTORY).count()==1
    page.locator('[data-t108-clear]').click()
    assert rows(page,HISTORY).count()==3
    print("PASS Beijing date boundaries, combined keyword scope, separate views and visible-only governance selection",flush=True)


def check_old_preferences(browser, base):
    points_old="cases|标准评价点 · 26 / 26|0"
    points_scoped="cases|标准评价点 · 5 / 31|0"
    source="design|1|Unified|standard-source"
    prefs=dict(filters={
        points_old: {"基础负载":dict(kind="multi",values=["W02"])},
        points_scoped: {"测试方式":dict(kind="multi",values=["纯P"])},
        source: {"方式 / 基础负载":dict(kind="text",q="wrong"),"标准用例":dict(kind="multi",values=["C03"])},
    }, widths={points_old: {"基础负载":121}, points_scoped: {"基础负载":155,"输入Token":189}})
    with browser.new_context() as context:
        set_prefill(context,{STORAGE:fixture(),OLD_PREFS:prefs})
        page=context.new_page()
        page.goto(base+"/?view=cases")
        old_bytes=page.evaluate("key=>localStorage.getItem(key)",OLD_PREFS)
        assert page.evaluate("PL108.key")==CURRENT_PREFS
        assert rows(page,POINTS).count()==5
        assert page.evaluate("PL108.preferences.widths['cases|standard-points'].workloadId")==121
        assert page.evaluate("PL108.preferences.widths['cases|standard-points'].input")==189
        page.get_by_role("button",name="恢复旧筛选").click()
        assert page.get_by_label("基础负载",exact=True).input_value()=="W02"
        page.get_by_role("button",name="应用旧筛选").click()
        assert rows(page,POINTS).count()==1
        assert page.evaluate("PL108.preferences.filters['cases|standard-points'].phase.values")==["纯P"]
        clear_point_filters(page)
        page.reload()
        assert rows(page,POINTS).count()==31
        page.goto(base+"/?view=design")
        expect(page.locator('[data-v6c=source]:visible')).to_have_attribute("data-key","C03")
        assert page.evaluate("!Object.hasOwn(PL108.preferences.filters['design|1|Unified|standard-source'],'方式 / 基础负载')")
        assert page.evaluate("key=>localStorage.getItem(key)",OLD_PREFS)==old_bytes
        upgrade_state=page.evaluate("key=>localStorage.getItem(key)",CURRENT_PREFS)
        previous=context.new_page()
        previous.goto(base+"/?view=cases")
        previous.evaluate("key=>localStorage.setItem(key,JSON.stringify({filters:{},widths:{}}))",OLD_PREFS)
        page.reload()
        expect(page.locator('[data-v6c=source]:visible')).to_have_attribute("data-key","C03")
        assert page.evaluate("key=>localStorage.getItem(key)",CURRENT_PREFS)==upgrade_state
    print("PASS isolated preference keys, one-time migration, scoped filter recovery and saved widths",flush=True)


def main(screens):
    if screens:
        screens.mkdir(parents=True,exist_ok=True)
    server=ThreadingHTTPServer(("127.0.0.1",0),partial(QuietFiles,directory=str(ROOT/"dist")))
    with running(server) as base, sync_playwright() as pw:
        with pw.chromium.launch(executable_path=os.getenv("PLAYWRIGHT_CHROMIUM_EXECUTABLE"),headless=True) as browser:
            with browser.new_context(viewport={"width":1085,"height":850},accept_downloads=True,locale="zh-CN") as ctx:
                set_prefill(ctx,{STORAGE:fixture()})
                page=ctx.new_page()
                page.set_default_timeout(8000)
                issues=[]
                page.on("pageerror",lambda e:issues.append(str(e)))
                page.goto(base+"/?view=cases")
                frozen=page.evaluate("JSON.stringify([DB.suites,DB.results,DB.workloadCatalog])")

                def shot(name):
                    if screens:
                        page.screenshot(path=str(screens/(name+".png")),animations="disabled")

                check_catalog(page,shot)
                check_design(page,shot)
                check_suites(page,shot)
                assert page.evaluate("JSON.stringify([DB.suites,DB.results,DB.workloadCatalog])")==frozen
                for width in (768,1085,1440,2234):
                    page.set_viewport_size({"width":width,"height":850})
                    for view in ("cases","design","suites","results"):
                        go(page,view)
                        assert page.evaluate("document.documentElement.scrollWidth<=innerWidth+1"),(view,width)
                assert not issues,issues
            check_old_preferences(browser,base)
    print("PASS frozen catalog and suites unchanged, four viewport widths, no browser errors",flush=True)


if __name__=="__main__":
    args=argparse.ArgumentParser()
    args.add_argument("--screens",type=Path)
    main(args.parse_args().screens)
