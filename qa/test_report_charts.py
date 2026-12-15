"""Offline and shared-entry checks for the two read-only report charts."""
from contextlib import ExitStack
from http.server import ThreadingHTTPServer
import argparse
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


def check_page(page, base, view, screens):
    page.goto(f"{base}/index.html?view={view}")
    choose(page,"reportMetric","ttft")
    frame = page.locator(FRAME)
    box = page.locator('[data-report-id="report-0-0"]')
    rows = frame.locator(".rc-row")
    expect(rows).to_have_count(31)
    assert not page.locator(".rc-box input[type=number],.rc-box [data-b7-point-key='REPORT-QA-30']").count()
    assert "列宽设置" not in page.inner_text("#content")
    original = [96,64,100,84,70]
    assert widths(frame)==original
    assert rows.first.locator(".rc-cell").all_text_contents()==["64K/1K","0","80/8","0","3/1"]
    assert rows.nth(1).locator(".rc-cell").all_text_contents()[2]=="80/20"
    assert rows.nth(2).locator(".rc-cell").all_text_contents()[3]=="1.8"
    assert rows.first.locator(".rc-value").inner_text()=="6,902.6"
    if screens:
        page.screenshot(path=screens/f"{view}.png")
    first_id = rows.first.get_attribute("data-b7-point-key")
    box.locator('[data-rc="duplicates"]').check()
    expect(rows).to_have_count(2)
    box.locator('[data-rc="old"]').click()
    assert rows.locator(".rc-cell").all_inner_texts()==["64K/1K @24.7ms, 前缀 0"]*2
    drag(page,frame,0,12)
    assert widths(frame)==[258]
    box.locator('[data-rc="new"]').click()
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
    target = [96,64,148,84,70]
    assert widths(frame)==target
    frame.locator(".rc-grip").nth(2).dblclick()
    drag(page,frame,2,-14,cancel=True)
    assert widths(frame)==target
    for i in (0,1,3,4):
        drag(page,frame,i,12)
        target[i]+=12
        assert widths(frame)==target
    box.locator('[data-b7zoom="x"]').fill('180')
    box.locator('[data-b7zoom="y"]').fill('120')
    frame.evaluate("f=>{f.scrollLeft=156; f.scrollTop=125}")
    assert frame.evaluate("""f=> f.scrollTop===125 && f.scrollLeft===156 &&
      f.querySelector('.rc-header').getBoundingClientRect().top===f.getBoundingClientRect().top+1 &&
      f.querySelector('.rc-fixed').getBoundingClientRect().x===f.getBoundingClientRect().x+1""")
    aligned(frame)
    png = chart_png(page,"report-0-0")
    w,h = struct.unpack(">II",png[16:24])
    assert png.startswith(b"\x89PNG") and h==(142+31*38)*2 and w>sum(target)*2
    if screens:
        (screens/f"{view}-export.png").write_bytes(png)
    box.locator('[data-rc="reset"]').click()
    assert widths(frame)==target
    choose(page,"reportLength","128K/1K")
    expect(rows).to_have_count(9)
    choose(page,"reportPrefix","0.9")
    expect(rows).to_have_count(1)
    choose(page,"reportLength","64K/1K")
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
    detail=panel.locator(".rc-frame").first
    expect(detail.locator(".rc-row")).to_have_count(31)
    expect(detail).to_have_css("--rc-left",str(sum(target))+"px")
    aligned(detail)
    drag(page,detail,0,10)
    target[0]+=10
    assert widths(frame)==target
    expect(panel.locator("table.b7table")).to_be_visible()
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
            for view in VIEWS:
                page.goto(f"{url}/?view={view}")
                assert page.evaluate("LAB_SHARED.guest")==guest
                choose(page,"reportMetric","ttft")
                frame=page.locator(FRAME)
                expect(frame.locator(".rc-row")).to_have_count(1)
                drag(page,frame,2,18)
                assert widths(frame)[2]==118
                assert bool(page.locator('[data-b7="png"]').count())!=guest
                frame.locator(".rc-row").click()
                expect(page.locator("#drawerbody")).to_contain_text("SHARED-QA")
                page.keyboard.press("Escape")
                page.locator('[data-rc="old"]').first.click()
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
        for view in VIEWS:
            check_page(page,base,view,screens)
        assert page.evaluate("localStorage.getItem(STORAGE)")==before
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
