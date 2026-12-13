"""Browser regression for length filters. All data is generated in a new context."""
from contextlib import ExitStack
from http.server import ThreadingHTTPServer
import json
import os
from pathlib import Path

from playwright.sync_api import expect, sync_playwright
from shared_store import empty_workspace
from test_baseline_query_fields import TABLE, STORAGE, export_query, fixture_pair
from test_v1093_config import new_context
from test_workload_catalog import QuietFiles, running

ROOT = Path(__file__).resolve().parents[1]


def sample():
    state = empty_workspace()
    for i in range(80):
        suite, run = fixture_pair(f"LEN-{i:02d}", 1, total=800+i)
        row = suite["rows"][0]
        row["input_len"] = [131072, 16384, 65536, 131072, 1024000][i % 5]
        row["output_len"] = 1024 if i < 79 else 512
        suite["profile"]["context"] = 262144 if i % 5 != 4 else 1048576
        state["suites"].append(suite)
        state["results"].append({**run, "published": True})
    return state


def menu(page, key):
    page.locator(f'table.b7table [data-t108-filter="{key}"]').first.click()
    return page.locator(".t108-pop")


def button(parent, label):
    return parent.get_by_role("button", name=label, exact=True)


def bounds(pop, low, high, unit="K"):
    button(pop, "自定义范围").click()
    pop.get_by_label("长度单位").select_option(unit)
    pop.get_by_label("下界").fill(low)
    pop.get_by_label("上界").fill(high)


def count(page, n):
    expect(page.locator(".t108-count").first).to_contain_text(f"显示 {n} / 80 条")
    assert page.evaluate("v7queryRows().length") == n


def clear(page):
    button(page, "清除列筛选").first.click()


def check_ranges(page):
    pop = menu(page, "input")
    expect(pop.get_by_label("长度单位")).to_have_value("K")
    expect(pop.locator(".t108-options input")).to_have_count(4)
    for width, height in ((390,760), (360,520), (1085,850)):
        page.keyboard.press("Escape")
        page.set_viewport_size({"width":width, "height":height})
        pop = menu(page, "input")
        assert pop.evaluate("""el=>{
          const r=el.getBoundingClientRect();
          return r.left>=0 && r.right<=innerWidth && r.bottom<=innerHeight &&
                 el.scrollWidth<=el.clientWidth+1 && document.documentElement.scrollWidth<=innerWidth;
        }"""),width
    bounds(pop, "128", "128")
    expect(pop.locator(".t108-preview")).to_contain_text("131,072 Token")
    pop.get_by_label("长度单位").select_option("Token")
    expect(pop.get_by_label("下界")).to_have_value("131072")
    pop.get_by_label("长度单位").select_option("K")
    expect(pop.get_by_label("上界")).to_have_value("128")
    button(pop,"应用").click()
    count(page,32)
    expect(page.locator(".t108-chip")).to_contain_text("输入长度：128K")
    assert set(page.locator(TABLE+" tbody td:nth-child(6)").all_text_contents())=={"128K"}
    page.reload()
    count(page,32)
    pop=menu(page,"input")
    expect(pop.get_by_label("下界")).to_have_value("128")
    for low, high in (("129","128"), ("-1",""), ("0.001",""), ("128MB",""), ("9007199254740992","")):
        bounds(pop,low,high)
        button(pop,"应用").click()
        expect(pop.locator(".t108-error")).to_be_visible()
        count(page,32)
    bounds(pop,"128k","128K","Token")
    pop.get_by_label("上界").press("Enter")
    count(page,32)
    pop=menu(page,"input")
    bounds(pop,"64","128")
    button(pop,"应用").click()
    count(page,48)
    pop=menu(page,"input")
    bounds(pop,"128","")
    button(pop,"应用").click()
    count(page,48)
    assert min(page.evaluate("v7queryRows().map(r=>r.input)"))==131072
    pop=menu(page,"input")
    bounds(pop,"","64")
    button(pop,"应用").click()
    count(page,32)
    assert max(page.evaluate("v7queryRows().map(r=>r.input)"))==65536
    clear(page)
    print("PASS 128K = 131072 Tokens, 32/80, ranges, invalid entries, responsive popup and reload")


def check_options(page):
    pop=menu(page,"output")
    expect(pop.locator(".t108-options")).to_contain_text("512 Token")
    bounds(pop,"1","1")
    button(pop,"应用").click()
    count(page,79)
    page.locator('button[data-b7="next"]').click()
    rows=export_query(page)
    assert len(rows)==79 and all(r["输出长度"]=="1024" for r in rows)
    pop=menu(page,"input")
    search=pop.get_by_label("搜索筛选值")
    search.fill("131,072")
    expect(pop.locator(".t108-options input")).to_have_count(1)
    button(pop,"全选").click()
    search.fill("16k")
    pop.get_by_role("checkbox",name="16K",exact=True).check()
    button(pop,"应用").click()
    count(page,48)
    assert page.evaluate("B7.page")==1
    expect(page.locator(".t108-chip").filter(has_text="输入长度")).to_contain_text("16K、128K")
    pop=menu(page,"input")
    button(pop,"清空").click()
    button(pop,"取消").click()
    count(page,48)
    page.locator('.t108-chip[data-t108-remove="input"]').click()
    count(page,79)
    clear(page)
    pop=menu(page,"context")
    pop.get_by_role("checkbox",name="256K",exact=True).check()
    button(pop,"应用").click()
    count(page,64)
    pop=menu(page,"context")
    bounds(pop,"262144","262144","Token")
    button(pop,"应用").click()
    count(page,64)
    clear(page)
    pop=menu(page,"output")
    bounds(pop,"512","512","Token")
    pop.get_by_label("长度单位").select_option("K")
    expect(pop.get_by_label("上界")).to_have_value("0.5")
    button(pop,"应用").click()
    count(page,1)
    expect(page.locator(".t108-chip")).to_contain_text("512 Token")
    pop=menu(page,"input")
    bounds(pop,"128","128","Token")
    button(pop,"应用").click()
    count(page,0)
    expect(page.locator(".t108-length-empty")).to_be_visible()
    expect(button(page,"改为 128K")).to_have_count(0)
    page.locator('.t108-chip[data-t108-remove="output"]').click()
    button(page,"改为 128K").click()
    count(page,32)
    clear(page)
    for key in ("n","c","qps","rate","prefixRatio","ain","aout"):
        pop=menu(page,key)
        expect(pop.locator(".t108-length")).to_have_count(0)
        button(pop,"取消").click()
    print("PASS 1K = 1024 Tokens, 79/80, full CSV, multi-select, context, non-K and scoped recovery")


def check_related(page,base):
    for view in ("compare","versions","hardware"):
        page.goto(base+"/index.html?view="+view)
        if view!="compare":
            page.locator("details.b7accordion summary").first.click()
        pop=menu(page,"seq")
        expect(pop.locator(".t108-options")).to_contain_text("128K / 1K")
        pop.get_by_label("筛选子字段").select_option(label="输入长度")
        bounds(pop,"128","128")
        button(pop,"应用").click()
        expect(page.locator(".t108-count").first).to_contain_text("显示 32 / 80")
        pop=menu(page,"seq")
        pop.get_by_label("筛选子字段").select_option(label="输出长度")
        bounds(pop,"1","1")
        button(pop,"应用").click()
        expect(page.locator(".t108-chip")).to_have_count(2)
        expect(page.locator("table.b7table tbody tr:visible")).to_have_count(32)
        clear(page)
    print("PASS independent input/output filters in comparison, version and hardware detail tables")


def check():
    with sync_playwright() as pw, ExitStack() as stack:
        browser=pw.chromium.launch(executable_path=os.environ.get("PLAYWRIGHT_CHROMIUM_EXECUTABLE"))
        stack.callback(browser.close)
        class Files(QuietFiles):
            def __init__(self,*args,**kwargs):
                super().__init__(*args,directory=str(ROOT/"dist"),**kwargs)
        base=stack.enter_context(running(ThreadingHTTPServer(("127.0.0.1",0),Files)))
        errors=[]
        ctx=new_context(stack,browser,errors)
        ctx.add_init_script(f"""if(location.origin==={json.dumps(base)}&&!localStorage.getItem({json.dumps(STORAGE)}))
            localStorage.setItem({json.dumps(STORAGE)},{json.dumps(json.dumps(sample()))})""")
        page=ctx.new_page()
        page.goto(base+"/index.html?view=history")
        original=page.evaluate("localStorage.getItem(STORAGE)")
        check_ranges(page)
        check_options(page)
        check_related(page,base)
        assert not errors,errors
        assert page.evaluate("localStorage.getItem(STORAGE)")==original
        print("PASS workspace unchanged")


if __name__=="__main__":
    check()
