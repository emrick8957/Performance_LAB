"""Offline and shared-entry checks for the unified read-only report and its two URLs."""
from contextlib import ExitStack
from http.server import ThreadingHTTPServer
import argparse
import csv
import json
import os
from pathlib import Path
import struct
from tempfile import TemporaryDirectory

from playwright.sync_api import expect, sync_playwright
from shared_store import WorkspaceStore, empty_workspace
from test_baseline_query_fields import STORAGE, chart_png, fixture_pair, old_fixture, publish
from test_v1093_config import actual_service, new_context
from test_workload_catalog import QuietFiles, running

ROOT = Path(__file__).resolve().parents[1]
VIEWS = ("versions", "hardware")
FRAME = "#chart-report-0-0"


def fixture():
    state = empty_workspace()
    for i in range(32):
        n, c = (80, 8 if i == 0 else 20) if i < 2 else ((i+2)*80, (i+2)*8)
        suite, run = fixture_pair(f"REPORT-QA-{i:02}", int(i == 1), total=n, rate=1.8 if i == 2 else 0)
        suite["rows"][0].update(input_len=65536 if i < 22 else 131072, prefix_ratio=.9 if i == 31 else 0)
        suite["profile"].update(p=3, d=1, pcards=24, dcards=8, cards=32, parallel="QA DP4 / DP16")
        run["values"].update(max_concurrency=c, output_tps_per_card=150+i, qps=20+i,
                             ttft_avg=[6902.6,8000.3][i] if i<2 else 7400+i*600,
                             tpot_avg=24.7 if i<2 else 25+i/10)
        state["suites"].append(suite)
        state["results"].append({**run, "published":i != 30})
    return state


def widths(frame):
    return frame.locator(".rc-header .rc-cell").evaluate_all(
        "cells=>cells.map(el=>el.getBoundingClientRect().width)")


def aligned(frame):
    assert frame.evaluate("""f=>{
      const heads=[...f.querySelectorAll('.rc-header .rc-cell')].map(c=>c.getBoundingClientRect());
      const axis=f.querySelector('.rc-axis').getBoundingClientRect();
      return heads.length>0 && [...f.querySelectorAll('.rc-row')].every(row=>{
        const plot=row.querySelector('.rc-plot').getBoundingClientRect();
        return Math.abs(plot.x-axis.x)<.5 && Math.abs(plot.width-axis.width)<.5 &&
          [...row.querySelectorAll('.rc-cell')].every((c,i)=>{
            const box=c.getBoundingClientRect();
            return Math.abs(heads[i].x-box.x)<.5&&Math.abs(heads[i].width-box.width)<.5;
          });
      });
    }""")


def drag(page, frame, i, dx, cancel=False, capture=None):
    handle = frame.locator(".rc-grip").nth(i)
    handle.scroll_into_view_if_needed()
    box = handle.bounding_box()
    x, y = box["x"]+box["width"]/2, box["y"]+box["height"]/2
    page.mouse.move(x,y)
    page.mouse.down()
    page.mouse.move(x+dx,y+10,steps=5)
    expect(page.locator(".rc-guide")).to_have_text(f"{widths(frame)[i]} px")
    aligned(frame)
    if capture:
        page.screenshot(path=capture)
    if cancel:
        page.keyboard.press("Escape")
    page.mouse.up()
    expect(page.locator(".rc-guide")).to_have_count(0)


def choose(page, field, value):
    page.locator(f'[data-b7sel="report"][data-k="{field}"]').select_option(value)


def pick(page, field, *values):
    page.locator(f'[data-rc-pick="{field}"]').click()
    pop = page.locator(".rc-popup")
    pop.locator("[data-rc-all]").check()
    for text in values:
        pop.locator("label").filter(has_text=text).locator("input").check()
    pop.locator("[data-rc-apply]").click()


def check_page(page, base, view, screens):
    page.goto(f"{base}/index.html?view={view}")
    choose(page,"reportMetric","ttft")
    frame = page.locator(FRAME)
    box = page.locator('[data-report-id="report-0-0"]')
    rows = frame.locator(".rc-row")
    expect(rows).to_have_count(31)
    assert not page.locator(".rc-box input[type=number],.rc-box [data-b7-point-key='REPORT-QA-30']").count()
    assert "列宽设置" not in page.inner_text("#content")
    original = [96,66,100,79,74,88]
    assert widths(frame)==original
    assert rows.first.locator(".rc-cell").all_text_contents()==["64K/1K","0%","80/8","0","3/1","MA / 32"]
    assert rows.nth(1).locator(".rc-cell").all_text_contents()[2]=="80/20"
    assert rows.nth(2).locator(".rc-cell").all_text_contents()[3]=="1.8"
    assert rows.first.locator(".rc-value").inner_text()=="6,902.6"
    if screens:
        page.screenshot(path=screens/f"{view}.png")
    first_id = rows.first.get_attribute("data-b7-point-key")
    box.locator('[data-rc="duplicates"]').check()
    expect(rows).to_have_count(2)
    box.locator('[data-rc="label"]').click()
    assert rows.locator(".rc-cell").all_inner_texts()==["64K/1K @24.7ms, 前缀 0"]*2
    drag(page,frame,0,12)
    assert widths(frame)==[258]
    box.locator('[data-rc="label"]').click()
    assert widths(frame)==original
    frame.locator('[data-rc="sort"]').click()
    assert rows.first.locator(".rc-load").inner_text().replace("\n","")=="80/20"
    rows.first.hover()
    tip = page.locator(".b7-point-tooltip")
    expect(tip).to_have_count(0)
    expect(page.locator('#overlay')).to_be_hidden()
    expect(rows.first.locator('.rc-bar')).not_to_have_css('filter','none')
    rows.first.locator('.rc-bar').click()
    expect(page.locator('#drawerbody')).to_contain_text("REPORT-QA-01")
    expect(page.locator('#drawerbody')).to_contain_text("QA DP4 / DP16")
    expect(page.locator('#drawerbody .run-comparison tbody tr')).to_have_count(7)
    expect(page.locator("#drawerbody")).to_contain_text("24.7")
    expect(page.locator("#drawerbody")).to_contain_text("80 / 20")
    if screens:
        page.screenshot(path=screens/f"{view}-detail.png")
    page.keyboard.press("Escape")
    expect(page.locator("#overlay.open")).to_have_count(0)
    rows.first.focus()
    page.keyboard.press("Enter")
    expect(page.locator("#drawerbody")).to_contain_text("REPORT-QA-01")
    page.keyboard.press("Escape")
    box.locator('[data-rc="duplicates"]').uncheck()
    frame.locator('[data-rc="sort"]').click()
    assert rows.first.get_attribute("data-b7-point-key")==first_id
    drag(page,frame,2,48,capture=screens/f"{view}-drag.png" if screens else None)
    target = [96,66,148,79,74,88]
    assert widths(frame)==target
    frame.locator(".rc-grip").nth(2).dblclick()
    drag(page,frame,2,-14,cancel=True)
    assert widths(frame)==target
    for i in (0,1,3,4,5):
        drag(page,frame,i,12)
        target[i]+=12
        assert widths(frame)==target
    box.locator('[data-b7zoom="x"]').fill('180')
    box.locator('[data-b7zoom="y"]').fill('120')
    frame.evaluate("f=>{f.scrollLeft=156; f.scrollTop=125}")
    # The browser snaps to device pixels. Compare the sticky positions to the
    # actual CSS border width, including fractional borders at 125% scaling.
    assert frame.evaluate("""f=>{
      const rect=f.getBoundingClientRect(), style=getComputedStyle(f);
      return Math.abs(f.scrollTop-125)<.5 && Math.abs(f.scrollLeft-156)<.5 &&
        Math.abs(f.querySelector('.rc-header').getBoundingClientRect().top-rect.top-parseFloat(style.borderTopWidth))<.5 &&
        Math.abs(f.querySelector('.rc-fixed').getBoundingClientRect().x-rect.x-parseFloat(style.borderLeftWidth))<.5;
    }""")
    aligned(frame)
    png = chart_png(page,"report-0-0")
    w,h = struct.unpack(">II",png[16:24])
    assert png.startswith(b"\x89PNG") and h==(142+31*38)*2 and w>sum(target)*2
    if screens:
        (screens/f"{view}-export.png").write_bytes(png)
    box.locator('[data-rc="reset"]').click()
    assert widths(frame)==target
    pick(page,"seq","128K/1K")
    expect(rows).to_have_count(9)
    pick(page,"prefixRatio","90%")
    expect(rows).to_have_count(1)
    pick(page,"seq","64K/1K")
    expect(page.locator(".b7empty")).to_contain_text("暂无匹配记录")
    page.locator("[data-rc-clear]").click()
    expect(rows).to_have_count(31)
    assert widths(frame)==target
    choose(page,"reportMetric","qps")
    assert rows.first.locator('.rc-value').inner_text()=="51"
    assert widths(frame)==target
    panel=page.locator('details.b7accordion').first
    if panel.get_attribute("open") is None:
        panel.locator("summary").click()
    expect(panel.locator(".rc-frame")).to_have_count(0)
    expect(panel.locator("table.b7table tbody tr")).to_have_count(31)
    expect(panel.locator("table.b7table")).to_be_visible()
    panel.locator('button[data-b7="config"]').first.click()
    expect(page.locator('#drawerbody')).to_contain_text("配置来源")
    page.keyboard.press('Escape')
    panel.locator('button[data-b7="detail"]').first.click()
    expect(page.locator('#overlay')).to_be_visible()
    page.keyboard.press('Escape')
    page.reload()
    assert widths(frame)==target
    for w in (1085,800,390,360):
        page.set_viewport_size({"width":w,"height":850})
        page.wait_for_timeout(100)
        assert page.evaluate("document.documentElement.scrollWidth<=innerWidth"),w
        aligned(frame)
    mobile=widths(frame)
    drag(page,frame,2,24)
    assert widths(frame)[2]==mobile[2]+24
    if screens:
        page.screenshot(path=screens/f"{view}-mobile.png")
    page.set_viewport_size({"width":1486,"height":974})
    expect(frame).to_have_css("--rc-left",str(sum(target))+"px")
    print("PASS",view,"projection, sorting, duplicate labels, detail, filters, drag, zoom, export, responsive, reload")


def check_png_legend(page, series, warning):
    """Compare the actual canvas draw calls to the chart's named color keys."""
    expected = page.locator(".rc-keys>span").evaluate_all(r"""keys => {
        const ctx = document.createElement('canvas').getContext('2d');
        return keys.map(key => {
            ctx.fillStyle = key.querySelector('i').style.background;
            return [key.textContent.trim().replace(/ (\d+ 条)$/, ' · $1'), ctx.fillStyle];
        });
    }""")
    assert sorted(name for name,_ in expected) == sorted(series), expected
    page.evaluate("""() => {
        const proto = CanvasRenderingContext2D.prototype;
        const {fillText,fillRect} = proto, texts = [], colors = [];
        proto.fillText = function(...a) {
            texts.push(a[0]);
            return fillText.apply(this,a);
        };
        proto.fillRect = function(...a) {
            if (a[2]===12 && a[3]===12) colors.push(this.fillStyle);
            return fillRect.apply(this,a);
        };
        window.finishLegend = () => {
            Object.assign(proto,{fillText,fillRect});
            delete window.finishLegend;
            return [texts,colors];
        };
    }""")
    try:
        png = chart_png(page,"report-0-0")
    finally:
        texts, colors = page.evaluate("finishLegend()")
    assert png.startswith(b"\x89PNG") and "软件版本 / 硬件设备" in texts
    assert [s for s in texts if s.endswith(" 条")] == [s for s,_ in expected]
    assert colors == [c for _,c in expected]
    assert any("测试路径、卡数有差异" in s for s in texts) == warning


def check_unified(page, screens):
    """Vary hardware and software independently with the same model and load."""
    db = empty_workspace()
    for i, (version, device) in enumerate([
        ("0.30.0","设备甲"), ("0.30.0","设备乙"), ("0.34.0","设备甲"),
        ("0.34.0","设备乙"), ("0.34.0","设备乙"), ("0.35.0","设备丙")
    ]):
        suite, run = fixture_pair(f"VHW-{i}",0,route="MA_SERVICE" if i!=1 else "ASCEND_NATIVE")
        suite["profile"].update(device=device,version=version,cards=16 if i==1 else 32)
        run["values"].update(qps=0 if i==0 else 5+i,ttft_avg=None if i==4 else 10+i,
                             tpot_avg=21 if i==1 else 20)
        db["suites"].append(suite)
        db["results"].append({**run,"published":True})
    page.evaluate("s=>localStorage.setItem(STORAGE,s)",json.dumps(db))
    page.reload()
    before=page.evaluate("localStorage.getItem(STORAGE)")
    expect(page.locator('.side button[data-view="hardware"],.rc-modes,[role="tab"]')).to_have_count(0)
    expect(page.locator(".side .nav.active")).to_contain_text("版本与硬件分析")
    expect(page.locator("[data-rc-pick]")).to_have_count(8)
    choose(page,"reportMetric","qps")
    frame=page.locator(FRAME)
    rows=frame.locator(".rc-row")
    expect(page.locator(".rc-frame")).to_have_count(1)
    expect(rows).to_have_count(6)
    expect(rows.last.locator(".rc-value")).to_have_text("0")
    expect(frame.locator(".rc-grip")).to_have_count(8)
    expect(page.locator(".rc-keys>span")).to_have_count(5)
    expect(page.locator(".rc-keys")).to_contain_text("测试路径、卡数有差异")
    aligned(frame)
    drag(page,frame,7,15)
    scale=page.locator('[data-b7zoom="x"]').first
    scale.fill("160")
    page.locator('[data-rc-pick="version"]').click()
    page.locator(".rc-options label").last.click()
    expect(rows).to_have_count(6)
    page.keyboard.press("Escape")
    expect(page.locator(".rc-popup")).to_have_count(0)
    expect(scale).to_have_value("160")
    pick(page,"version","0.30.0","0.34.0")
    expect(scale).to_have_value("100")
    pick(page,"device","设备甲","设备乙")
    expect(rows).to_have_count(5)
    assert len(set(rows.locator('.rc-bar').evaluate_all("a=>a.map(x=>x.style.background)")))==4
    series = ["0.30.0 · 设备甲 · 1 条", "0.30.0 · 设备乙 · 1 条",
              "0.34.0 · 设备甲 · 1 条", "0.34.0 · 设备乙 · 2 条"]
    check_png_legend(page,series,True)
    legacy = page.locator('[data-rc="label"]').first
    duplicates = page.locator('[data-rc="duplicates"]').first
    legacy.check()
    check_png_legend(page,series,True)
    duplicates.check()
    expect(rows).to_have_count(4)
    expect(page.locator(".rc-keys")).not_to_contain_text("有差异")
    check_png_legend(page,[series[0],*series[2:]],False)
    duplicates.uncheck()
    legacy.uncheck()
    expect(page.locator(".rc-keys>span")).to_have_count(4)
    if screens:
        page.screenshot(path=screens/"multi-device-version.png")
    pick(page,"version","0.30.0")
    expect(rows).to_have_count(2)
    expect(page.locator(".rc-constant")).to_have_text("软件版本 0.30.0")
    expect(frame.locator(".rc-header .rc-cell").last).to_have_text("硬件设备")
    pick(page,"device","设备乙")
    expect(rows).to_have_count(1)
    expect(frame.locator(".rc-grip")).to_have_count(6)
    expect(page.locator(".rc-keys")).to_have_count(0)
    pick(page,"version")
    expect(rows).to_have_count(3)
    expect(page.locator(".rc-constant")).to_have_text("设备乙")
    expect(frame.locator(".rc-header .rc-cell").last).to_have_text("软件版本")
    choose(page,"reportMetric","ttft")
    expect(rows).to_have_count(2)
    expect(page.locator(".rc-group-head")).to_contain_text("2 / 3 条有值")
    expect(page.locator(".b7accordion tbody tr")).to_have_count(3)
    with page.expect_download() as exported:
        page.locator("[data-rc-export]").click()
    with exported.value.path().open(encoding="utf-8-sig",newline="") as f:
        exported_rows=list(csv.DictReader(f))
    assert len(exported_rows)==3 and all(r["设备"]=="设备乙" for r in exported_rows)
    assert {r["软件版本"] for r in exported_rows}=={"0.30.0","0.34.0"}
    pick(page,"cards","16 卡")
    expect(rows).to_have_count(1)
    pick(page,"path","MA")
    expect(page.locator(".rc-report .b7empty")).to_contain_text("暂无匹配记录")
    expect(page.locator("[data-rc-export]")).to_be_disabled()
    page.locator('[data-rc-remove="path"]').click()
    expect(rows).to_have_count(1)
    page.locator("[data-rc-clear]").click()
    expect(page.locator(".rc-selected")).to_have_count(0)
    expect(page.locator(".rc-counts strong")).to_have_text("6")
    assert page.evaluate("localStorage.getItem(STORAGE)")==before
    print("PASS multi-select, dynamic columns, missing and zero values, filtered CSV, recovery, no writes")



def shared(browser,stack,folder):
    suite,run=fixture_pair("SHARED-QA",0)
    run["values"]["ttft_avg"]=20
    state=empty_workspace()
    state.update(suites=[suite],results=[run])
    db=folder/"reports.sqlite"
    store=WorkspaceStore(db)
    store.save(0,state,admin=True,seed=True)
    publish(store,"publish",[run["id"]])
    before=store.get(admin=True)
    errors=[]
    with actual_service(folder,db) as (public,local,_,_):
        for url,guest in ((public,True),(public,False),(local,False)):
            ctx=new_context(stack,browser,errors)
            if guest:
                ctx.set_extra_http_headers({"X-Performance-LAB-Access":"guest"})
            page=ctx.new_page()
            for i,view in enumerate(VIEWS,1):
                page.goto(f"{url}/?view={view}")
                assert page.evaluate("LAB_SHARED.guest")==guest
                choose(page,"reportMetric","ttft")
                frame=page.locator(FRAME)
                expect(frame.locator(".rc-row")).to_have_count(1)
                drag(page,frame,2,18)
                assert widths(frame)[2]==100+18*i
                assert bool(page.locator('[data-b7="png"]').count())!=guest
                assert bool(page.locator('[data-rc-export]').count())!=guest
                pick(page, "model", "模型甲")
                expect(frame.locator(".rc-row")).to_have_count(1)
                page.locator("[data-rc-clear]").click()
                frame.locator(".rc-row").click()
                expect(page.locator("#drawerbody")).to_contain_text("SHARED-QA")
                page.keyboard.press("Escape")
                page.locator('[data-rc="label"]').first.click()
                assert widths(frame)==[246]
    after=store.get(admin=True)
    assert before["workspace"]==after["workspace"] and before["revision"]==after["revision"]
    assert not errors,errors
    print("PASS guest/ordinary/local roles, read-only SQLite and guest export restriction")


def main(screens):
    if screens:
        screens.mkdir(exist_ok=True,parents=True)
    with ExitStack() as stack:
        class Files(QuietFiles):
            def __init__(self,*args,**kwargs):
                super().__init__(*args,directory=str(ROOT/"dist"),**kwargs)
        base=stack.enter_context(running(ThreadingHTTPServer(("127.0.0.1",0),Files)))
        browser=stack.enter_context(stack.enter_context(sync_playwright()).chromium.launch(
            executable_path=os.environ.get("PLAYWRIGHT_CHROMIUM_EXECUTABLE")))
        errors=[]
        ctx=new_context(stack,browser,errors)
        ctx.add_init_script(f"""if(location.origin==={json.dumps(base)}&&!localStorage.getItem({json.dumps(STORAGE)}))
            localStorage.setItem({json.dumps(STORAGE)},{json.dumps(json.dumps(fixture()))})""")
        page=ctx.new_page()
        page.set_viewport_size({"width":1486,"height":974})
        page.goto(base+"/index.html?view=versions")
        before=page.evaluate("localStorage.getItem(STORAGE)")
        check_page(page,base,"versions",screens)
        page.goto(base+"/index.html?view=hardware")
        expect(page.locator('.side [data-view="versions"]')).to_have_attribute("aria-current","page")
        assert page.evaluate("S.view")=="versions"
        expect(page.locator('.rc-row')).to_have_count(31)
        assert page.evaluate("localStorage.getItem(STORAGE)")==before
        check_unified(page,screens)
        page.evaluate("s=>localStorage.setItem(STORAGE,s)",json.dumps(old_fixture()))
        page.reload()
        choose(page,"reportMetric","qps")
        for key,expected in (("D-NA","不适用"),("PLAN","未知"),("ALIASES","未知 · 证据冲突")):
            row=page.locator(f'.b7card .rc-row[data-b7-point-key="{key}"]').first
            expect(row.locator(".rc-cell").nth(3)).to_have_text(expected)
        assert not errors,errors
        print("PASS explicit zero, unknown, not applicable and conflicting evidence")
        shared(browser,stack,Path(stack.enter_context(TemporaryDirectory(prefix="lab-reports-"))))


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--screens",type=Path)
    main(parser.parse_args().screens)
