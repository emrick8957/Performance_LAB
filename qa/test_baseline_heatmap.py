"""Browser regression for baseline heatmaps, with synthetic runs only."""
import csv
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory

from playwright.sync_api import sync_playwright

from shared_store import WorkspaceStore, empty_workspace
from test_baseline_query_fields import STORAGE, actual_service, fixture_pair, publish

ROOT = Path(__file__).resolve().parents[1]
MA, ASC = "MA_SERVICE", "ASCEND_NATIVE"


def build_fixture():
    db = empty_workspace()

    def add(route, length=4096, output=1024, c=1, model="甲", version="0.34.0", p=1,
            rate=0, g=1, total=None, phase="完整PD", nc=4, prefix=0):
        rid = f"HM-{len(db['results']):03d}"
        suite, run = fixture_pair(rid, g, total=nc*c, route=route, rate=rate, phase=phase)
        suite["profile"].update(model=model, version=version, p=p, quant="FP16" if route == MA else "W8A8")
        suite["rows"][0].update(input_len=length, output_len=output, concurrency=c, prefix_ratio=prefix)
        run["values"].update(max_concurrency=c, ttft_p90=80 if route == MA else 100,
                             tpot_p90=12, total_tps=total if total is not None else (110 if route == MA else 100))
        db["suites"].append(suite)
        db["results"].append(run)

    for route in [MA, ASC]:
        for j, k in enumerate([4, 8, 16, 32, 64]):
            for c in [1, 2, 4, 8, 16, 32, 48][:max(5, 7-j)]:
                add(route, k*1024, c=c)
        for c in [1, 2, 4, 8]:
            add(route, output=512, c=c)
        add(route, length=3000)  # not a fixed axis tick
    add(MA, output=256)  # one-sided alternate
    add(MA, version="0.33.0", g=2)
    add(MA, model="乙", version="0.32.0")
    add(MA, model="丙", p=3)
    add(MA, model="丁", rate=2)
    add(MA, model="戊", nc=10)
    add(MA, model="己", prefix=.3)
    # The dual-path model picker reads releases from the active baseline catalog.
    with TemporaryDirectory() as temp:
        store = WorkspaceStore(Path(temp) / 'fixture.sqlite')
        store.save(0, db, admin=True, seed=True)
        publish(store, 'publish', [r['id'] for r in db['results']])
        return store.get(admin=True)['workspace']


def download(page, action):
    with page.expect_download() as event:
        page.locator(f"[data-hm={action}]").click()
    return event.value.path().read_bytes()


def check_pairs(page, count):
    actual = page.locator('#pick-grid tr.picked [data-part=pairs]').inner_text()
    assert actual.split()[:2] == [str(count), '对'], actual


def scene_choices(page):
    """Compare the actual candidate combinations and default selection across entry points."""
    loc = page.locator
    choices = {}
    for scene in ('path', 'version', 'model'):
        loc(f'[data-scene={scene}]').click()
        header = loc('.hm-top').inner_text()
        assert not any(text in header for text in ('基线筛选', '双路径模型筛选', '全部基线', '固定负载',
                                                  '轴内', '轴外', '关键字段不全或无效')), header
        assert not loc('[data-hm=all], [data-hm=outside], .pick-summary, .pool-key').count()
        assert not loc('#bh-view .hm-note.warning').count()
        assert loc('.hm-card').count() == 4
        loc('[data-hm=find]').click()
        choices[scene] = (loc('.matchList button').all_inner_texts(), loc('.ab-caption').inner_text())
        loc('[data-hm=close]').first.click()
    loc('[data-scene=path]').click()
    check_pairs(page, 28)
    return choices


def exercise(browser, errors):
    db = build_fixture()
    page = browser.new_page(viewport={"width": 1440, "height": 920})
    page.set_default_timeout(5500)
    page.on("pageerror", lambda exc: errors.append(exc.stack))
    page.add_init_script(f"localStorage.setItem({json.dumps(STORAGE)}, {json.dumps(json.dumps(db))})")
    page.goto((ROOT/"dist/index.html").as_uri()+"?view=compare")
    loc = page.locator
    original = page.evaluate("localStorage.getItem(STORAGE)")
    assert page.evaluate("v7cmpRows().length") > 50
    loc("[data-heat-open]").click()
    expected = scene_choices(page)
    assert loc("#pick-grid tbody tr").count() == 1
    assert loc(".hm-card").count() == 4
    assert loc(".hm-card").first.locator("[data-y]").all_inner_texts() == [
        "1K", "2K", "4K", "8K", "16K", "32K", "64K", "128K"]
    assert loc(".hm-card").first.locator("[data-x]").all_inner_texts() == ["1","2","4","8","16","32","48"]
    cell = loc('[data-hm-cell="14"]')
    assert cell.all_inner_texts()[:2] == ["+10.0", "+20.0"], cell.all_inner_texts()
    cell.first.scroll_into_view_if_needed()
    page.mouse.move(0, 0)
    cell.first.hover()
    assert loc(".hc.lit").count() == 4
    cell.first.click()
    assert "HM-000" in loc("#bh-detail").inner_text()
    loc("[data-hm=close]").first.click()
    loc("[data-hm=rules]").click()
    assert "1K、2K、4K、8K、16K、32K、64K、128K" in loc("#bh-detail").inner_text()
    page.keyboard.press("Escape")
    loc("[data-part=pairs]").click()
    loc('[data-openpart="1"]').click()
    assert "8K" in loc("#group-focus").inner_text()
    loc("[data-hm=close]").first.click()
    loc("[data-hm=find]").click()
    loc("#matchSearch").fill("0.33.0")
    assert loc(".matchList button:visible").count() == 1
    loc(".matchList button:visible").click()
    assert "0.33.0" in loc(".ab-caption").inner_text()
    assert not loc("#bh-view .hm-note.warning").count()
    cell.first.click()
    assert "跨版本" in loc("#bh-detail").inner_text()
    assert "不能单独归因" not in loc("#bh-detail").inner_text()
    loc("[data-hm=close]").first.click()
    loc("[data-hm=reset]").click()
    print("PASS all active baselines, axes, metrics, hover, run, search and cross-version details")

    button = loc('#pick-grid [data-input="4096"]')
    button.click()
    option = loc('input[name=new-output][value="512"]')
    assert loc('input[name=new-output][value="256"]').is_disabled()
    option.check()
    assert "25 对" in loc("#io-preview").inner_text()
    page.keyboard.press("Escape")
    check_pairs(page, 28)
    button.click()
    option.check()
    loc(".io-apply").click()
    check_pairs(page, 25)
    assert loc('.pick-actions [data-hm=undoOutput]').is_visible()
    assert loc("#pick-grid tbody tr").count() == 1
    assert loc('.hm-card [data-y="4096"]').all_inner_texts() == ["4K/512"]*4
    assert loc('.hm-card [data-y="8192"]').all_inner_texts() == ["8K/1K"]*4
    assert loc('[data-hm-cell="18"]').all_inner_texts() == ["—"]*4
    loc("[data-hm=swap]").click()
    assert cell.first.inner_text() == "−9.1"
    loc("[data-hm=rotate]").click()
    assert loc('.hm-card [data-y="4096"]').all_inner_texts() == ["4K/512"]*4
    lines = list(csv.DictReader(download(page, "export").decode("utf-8-sig").splitlines()))
    assert len(lines) == 8*7*4
    assert len([d for d in lines if d["改善率(%)"]]) == 25*4
    assert {r["输出Token"] for r in lines if r["输入Token"]=="4096"} == {"512"}
    assert {r["输出Token"] for r in lines if r["输入Token"]=="8192"} == {"1024"}
    assert all(r["模型A"]=="甲" and r["模型B"]=="甲" for r in lines)
    assert download(page,"png").startswith(b"\x89PNG\r\n\x1a\n")
    loc("[data-hm-field=output]").select_option("1024")
    check_pairs(page, 28)
    loc("[data-hm-field=output]").select_option("*")
    check_pairs(page, 25)
    print("PASS output preview, disabled single side, cancel, 28 to 25, no fallback, swaps, CSV/PNG")

    loc("[data-scene=version]").click()
    assert "0.34.0" in loc(".ab-caption").inner_text() and "0.33.0" in loc(".ab-caption").inner_text()
    loc("[data-hm-field=g]").select_option("same")
    check_pairs(page, 0)
    assert "档输入" not in loc("#bh-view").inner_text()
    assert "前缀数量不同或缺失" in loc("#bh-view").inner_text()
    loc("[data-hm=first]").first.click()
    loc("[data-scene=model]").click()
    assert "乙" in loc(".ab-caption").inner_text()
    loc("[data-hm=rules]").click()
    assert "P/D 实例数不同" in loc("#bh-detail").inner_text()
    assert "无唯一匹配的负载" in loc("#bh-detail").inner_text()
    loc("[data-hm=close]").first.click()
    loc("[data-scene=path]").click()
    check_pairs(page, 25)
    loc("[data-hm=undoOutput]").click()
    check_pairs(page, 28)
    assert not loc('[data-hm=undoOutput]').count()
    loc("[data-fil=inp]").click()
    loc("[data-mini=none]").click()
    loc('.mini-list input[value="4096"]').check()
    loc("[data-mini=apply]").click()
    check_pairs(page, 7)
    loc("[data-hm=clearCols]").click()
    grab = loc('[data-hm-grab=inp]')
    grab.press("ArrowRight")
    assert loc("[data-hm=widths]").is_enabled()
    loc("[data-hm=widths]").click()
    loc("[data-hm=fold]").click()
    loc('[data-hm-slot="0"]').select_option("qps")
    assert loc('[data-hm-slot="3"]').input_value() == "total"
    loc('[data-zoom="0"]').click()
    assert loc(".hm-card").count() == 1
    page.keyboard.press("Escape")
    assert loc(".hm-card").count() == 4
    loc("[data-hm-mode=a]").click()
    loc("[data-hm-mode=b]").click()
    loc("[data-hm=backHome]").click()
    assert page.evaluate("S.view") == "compare"
    page.evaluate("B7.compare.model=['乙'];render()")
    assert page.evaluate("v7cmpRows().length") == 1
    loc("[data-heat-open]").click()
    assert scene_choices(page) == expected
    loc("[data-hm=backHome]").click()
    assert page.evaluate("B7.compare.model") == ["乙"]
    page.evaluate("""() => {
        B7.compare.model=[];
        t108Prefs.filters['baseline-compare']={model:{kind:'multi',values:['乙']}};
        render();
    }""")
    assert page.evaluate("v7cmpRows().map(r=>r.model)") == ["乙"]
    loc("[data-heat-open]").click()
    assert scene_choices(page) == expected
    loc("[data-hm=backHome]").click()
    assert page.evaluate("v7cmpRows().map(r=>r.model)") == ["乙"]
    loc("[data-b7=case-compare]").click()
    model = loc('[data-dual-quick=model]')
    model.select_option('乙')
    loc("[data-heat-open]").click()
    assert scene_choices(page) == expected
    loc("[data-hm=backHome]").click()
    assert page.evaluate("S.view") == "caseCompare"
    assert model.input_value() == '乙'
    assert page.evaluate("localStorage.getItem(STORAGE)") == original
    print("PASS version/model locks, G, filters, widths, metrics, zoom, both entries and state preservation")
    page.close()


def shared(browser, errors, folder):
    db = empty_workspace()
    for i, route in enumerate((MA, ASC)):
        suite, run = fixture_pair(f"SHARED-{i}", 1, route=route, total=256)
        db["suites"].append(suite)
        db["results"].append(run)
    target = folder/"heatmap.sqlite"
    store = WorkspaceStore(target)
    store.save(0,db,admin=True,seed=True)
    publish(store,"publish",[r["id"] for r in db["results"]])
    before = store.get(admin=True)
    with actual_service(folder,target) as (public,local,admin,_):
        for base, guest in [(public,True),(public,False),(local,False)]:
            headers = {"X-Performance-LAB-Access":"guest"} if guest else {}
            with browser.new_context(extra_http_headers=headers) as ctx:
                page = ctx.new_page()
                page.set_default_timeout(5000)
                page.on("pageerror", lambda exc: errors.append(exc.stack))
                assert page.goto(base+"/?view=compare").ok
                assert page.evaluate("LAB_SHARED.guest") == guest
                page.locator("[data-heat-open]").click()
                check_pairs(page, 1)
                assert page.locator("[data-hm=export],[data-hm=png]").count() == (0 if guest else 2)
                page.locator('[data-hm-cell="4"]').first.click()
                detail = page.locator("#bh-detail").inner_text()
                assert "SHARED-0" in detail and "SHARED-1" in detail
                assert ("原始来源" in detail) == (base == local)
                page.locator("[data-hm=close]").first.click()
                page.locator("[data-hm=backHome]").click()
        after = store.get(admin=True)
        for key in ["revision","workspace"]:
            assert after[key] == before[key]
    print("PASS isolated shared service, active projection, public/local/guest roles, no writes")

def edge_cases(browser, errors):
    """Preserve genuine zero, reject incomplete, duplicate and unaligned observations."""
    db = empty_workspace()
    for c, routes in [(1, [MA, ASC]), (2, [MA, ASC]), (4, [MA, MA, ASC]),
                      (8, [ASC]), (16, [MA, ASC]), (32, [MA, ASC])]:
        for route in routes:
            suite, run = fixture_pair(f"EDGE-{len(db['results'])}", 1, route=route, total=c*4)
            suite["rows"][0]["concurrency"] = c
            run["values"].update(max_concurrency=c, total_tps=10)
            if c == 1 and route == ASC or c == 2 and route == MA:
                run["values"]["total_tps"] = 0
            if c == 16 and route == ASC:
                del run["values"]["total_tps"]
            if c == 32:
                run["published"] = False
            db["suites"].append(suite)
            run.setdefault("published", True)
            db["results"].append(run)
    page = browser.new_page(viewport={"width": 1085, "height": 850})
    page.on("pageerror", lambda exc: errors.append(exc.stack))
    page.set_default_timeout(4500)
    page.add_init_script(f"localStorage.setItem({json.dumps(STORAGE)}, {json.dumps(json.dumps(db))})")
    page.goto((ROOT/"dist/index.html").as_uri()+"?view=heatmap")
    assert page.locator(".hm-card").first.locator("[data-x]").all_inner_texts() == ["1","2","4","8","16"]
    results = list(csv.DictReader(download(page,"export").decode("utf-8-sig").splitlines()))
    hits = [row for row in results if row["输入Token"]=="16384" and row["指标"]=="E2E 吞吐"]
    assert [r["对比结果"] for r in hits] == ["基准为零", "B较优", "多条候选", "缺少 A", "指标缺失"], hits
    assert [r["改善率(%)"] for r in hits] == ["", "-100", "", "", ""]
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    page.close()
    print("PASS direct link, unpublished/zero/null/duplicate/single-sided and narrow viewport")


def run():
    with sync_playwright() as pw:
        with pw.chromium.launch(executable_path=os.environ.get("PLAYWRIGHT_CHROMIUM_EXECUTABLE")) as browser:
            errors = []
            exercise(browser, errors)
            edge_cases(browser, errors)
            with TemporaryDirectory() as temp:
                shared(browser, errors, Path(temp))
            assert not errors, errors


if __name__ == "__main__":
    run()
