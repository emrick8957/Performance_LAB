"""Validate scene matching on isolated published Runs, never user workspace records."""

import csv
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory

from playwright.sync_api import sync_playwright
from test_baseline_query_fields import STORAGE, actual_service, fixture_pair, publish

from shared_store import WorkspaceStore, empty_workspace

ROOT = Path(__file__).resolve().parents[1]


def fixtures(folder):
    db = empty_workspace()

    def add(
        name,
        *,
        length=65536,
        prefix=0.6,
        nc=10,
        model="模型甲",
        c=32,
        g=None,
        output=1000,
        qps=3,
        ttft=1600,
        tpot=19,
        mixed=False,
        phase="完整PD",
    ):
        suite, run = fixture_pair(name, c if g is None else g, total=nc * c, phase=phase)
        suite["profile"].update(model=model, version="1.0", device="Atlas 800I A3")
        if mixed:
            suite["profile"].update(cards=1, p=None, d=None, pcards=None, dcards=None, deploy="PD混部")
        suite["rows"][0].update(input_len=length, output_len=1024, prefix_ratio=prefix, concurrency=c)
        run["values"].update(
            max_concurrency=c,
            ttft_p90=ttft,
            tpot_p90=tpot,
            output_tps=output,
            output_tps_per_card=output / (1 if mixed else 16),
            qps=qps,
        )
        run["raw"].update(run["values"])
        run["file"] = "QA-private.xlsx"
        if name.startswith("RUN-") and db["suites"]:
            db["suites"][0]["rows"].append(suite["rows"][0])
            run["suiteId"] = db["suites"][0]["id"]
        else:
            db["suites"].append(suite)
        db["results"].append(run)

    for c in [8, 16, 24, 32, 48, 64, 80, 96]:
        add("RUN-" + str(c), c=c, output=c * 30 if c != 96 else 2450, qps=c / 32 if c != 96 else 2.56)
    add("NC4", nc=4)
    add("PICK", length=131072, prefix=0.9, output=1500)
    add("ALT", length=131072, prefix=0.9, model="模型乙", output=1100)
    add("SLOW", length=131072, prefix=0.9, model="模型丙", ttft=6000)
    add("MIXED", length=4096, prefix=0, model="混部", c=2, nc=4, mixed=True)
    add("PURE-P", phase="纯P", length=131072, prefix=0.9, model="纯 P")
    add("UNPUBLISHED", length=131072, prefix=0.9, model="未发布", output=9999)
    store = WorkspaceStore(folder / "scenes.sqlite")
    store.save(0, db, admin=True, seed=True)
    publish(store, "publish", [r["id"] for r in db["results"][:-1]])
    return store.get(admin=True)["workspace"]


def verify_rules(page):
    # Use published rows for field names/units. Only the following in-memory copies are varied.
    checks = page.evaluate("""() => {
        const rows = sceneBaselineRows(), r = rows.find(x => x.runId === 'PICK');
        const ask = input => {
            const z = createSceneRules(input);
            return z.calculate({...z.base('ask'),i:131072,p:.9,c:32,goal:'bulk'}).pick?.runId || null;
        };
        const changed = overrides => ask([{...r,...overrides}]);
        const rules = createSceneRules(rows);
        const settings = {...rules.base('supply'),conf:rules.ident(r),chartGoal:'bulk',
                          i:65536,p:.6,estimate:true,gainOn:true,kGain:50,delayOn:true};
        const c = rules.calculate(settings), a=c.chosen;
        const only = rules.calculate({...settings,g:'32'}).chosen;
        const lock = rules.calculate({...settings,kMode:'strict'}).chosen;
        return {
            published:rows.length, original:ask(rows), mixed:rows.filter(x=>x.deploy==='PD混部' &&
                !rules.facts.issues.has(x)).length,
            conflicts:[changed({f:null}),changed({g:null}),changed({rate:null}),changed({p:null}),
                changed({n:null}),changed({active:false}),changed({ncConflict:true}),
                changed({configConflict:true}),changed({pc:30}),changed({out:null}),
                changed({t:51}),changed({c:16}),ask([r,{...r,out:100}]),
                ask([r,{...r,runId:'other'}])].every(x=>!x),
            identical:ask([r,{...r}]), zero:changed({rate:0,g:0,p:.9}), groups:c.series.length,
            levels:c.rows.length, trend:a.trendOnly, top:a.highest?.c, first:[a.scan.first?.x,a.scan.first?.y],
            suggested:a.suggested?.c, estimate:rules.onlineRef(settings,a)?.count,
            noEstimate:!rules.onlineRef({...settings,estimate:false},a),
            single:only.highest?.c===32 && !only.suggested && !rules.onlineRef(settings,only),
            strict:!lock.pick && lock.trendOnly && lock.suggested?.c===80,
            reserve:!rules.calculate({...settings,bulkF:2,reserve:25}).chosen.suggested,
            rounded:rules.req({...rules.base('ask'),byUsers:true,people:11,share:20})
        }
    }""")
    assert checks == {
        "published": 13,
        "original": "PICK",
        "mixed": 1,
        "conflicts": True,
        "identical": "PICK",
        "zero": "PICK",
        "groups": 2,
        "levels": 8,
        "trend": True,
        "top": 96,
        "first": [80, 96],
        "suggested": 80,
        "estimate": 400,
        "noEstimate": True,
        "single": True,
        "strict": True,
        "reserve": True,
        "rounded": 3,
    }, checks
    print(
        "PASS scene eligibility, exact match, conflicts, no interpolation, units, reserve, knee and estimation"
    )


def verify_book(page):
    loc = page.locator

    def tap(act, item=None, scope=""):
        selector = f'{scope} [data-act="{act}"]'
        if item is not None:
            selector += f'[data-id="{item}"]'
        loc(selector).first.click()

    def download(act, scope):
        with page.expect_download() as event:
            tap(act, scope=scope)
        with event.value.path().open(encoding="utf-8-sig", newline="") as src:
            return list(csv.reader(src))

    def save(name):
        if os.getenv("LAB_SCENE_SCREENS"):
            screen = Path(os.environ["LAB_SCENE_SCREENS"])
            screen.mkdir(parents=True, exist_ok=True)
            page.screenshot(path=str(screen / (name + ".png")))

    def main_table(rows=13):
        assert loc("#bFilter").evaluate("el=>el.nextElementSibling.id") == "matrix"
        assert loc("#matrix .sceneLine").count() == rows
        assert not loc("#spot:visible,#checkDemand:visible,#checkCapacity:visible").count()
        assert page.evaluate("document.documentElement.scrollWidth<=innerWidth")

    def esc():
        page.keyboard.press("Escape")

    main_table()
    save("01-按需求选配置")
    tap("scene", "repo", "#matrix .tier3")
    assert "2 套达标配置" in loc("#checkDemand").inner_text()
    assert loc("#checkDemand .decCard").first.inner_text().find("模型甲") >= 0
    assert "模型乙" in loc("#checkDemand .decCard").last.inner_text()
    save("02-方案对照")
    tap("row", scope="#checkDemand .newRank")
    assert "TS-QA-PICK" in loc("#workspace #drawerbody").inner_text()
    esc()
    detail = download("export", "#workspace #tools")
    assert "PICK" in str(detail)
    esc()
    tap("bookMode", "supply")
    main_table(26)
    loc("#bConf").select_option(
        label=next(v for v in loc("#bConf option").all_inner_texts() if "模型甲" in v)
    )
    tap("bGoal", "bulk", "#bFilter")
    repair = loc('#matrix .sceneLine[data-scene="repair"]')
    assert repair.locator(".bpeak").inner_text() == "96"
    assert repair.locator(".bnum").inner_text() == "—"
    assert "G 随并发变化" in repair.locator(".baction").inner_text()
    assert loc("#matrix .h2").inner_text().count("最高实测") == 1
    save("03a-实测达标与未建议原因")
    tap("settings", scope="#bFilter")
    assert not any(loc("#" + k).is_checked() for k in ["zgainOn", "zdelayOn", "zestimate"])
    loc("#zgainOn").check()
    loc("#zdelayOn").check()
    loc("#zkGain").fill("50")
    tap("applySettings", scope="#workspace #drawerfoot")
    data = download("exportBook", "#boardtools")
    row = dict(zip(data[0], next(r for r in data if r[2] == "跨文件修复"), strict=True))
    assert row["最高实测达标并发"] == "96" and row["建议并发"] == row["指标对应并发"] == "80"
    assert "仅供趋势参考" in row["初筛结果"]
    tap("settings", scope="#bFilter")
    loc("#zestimate").check()
    tap("applySettings", scope="#workspace #drawerfoot")
    assert "约 400 人" in repair.inner_text() and "仅供趋势参考" in repair.inner_text()
    assert "实测 32" not in loc("#matrix").inner_text()
    save("03-按资源查承载")
    tap("scene", "repair", "#matrix .tier3")
    info = loc("#checkCapacity").inner_text()
    assert all(v in info for v in ["80", "96", "400", "仅供趋势参考", "N/C 4", "N/C 10", "20%"]), info
    save("04-承载核对")
    tap("checkTrial", scope="#checkCapacity")
    assert "试算" in loc("#shotTrial").inner_text()
    esc()
    esc()
    loc("#bSearch").fill("跨文件修复")
    data = download("exportBook", "#boardtools")
    assert len(data) == 2 and all(len(row) == 14 for row in data) and data[1][2] == "跨文件修复", data
    assert (
        data[1][5].startswith("80（在线约 400 人")
        and "仅供趋势参考" in data[1][5]
        and "PICK" not in str(data)
        and "QA-private" not in str(data)
    )
    loc("#bSearch").fill("")
    tap("bGoal", "both", "#bFilter")
    tap("foldAll")
    data = download("exportBook", "#boardtools")
    assert len(data) == 27 and all(len(r)==15 for r in data) and data[0][-1]=="初筛结果"
    tap("foldAll")
    for width in [1085, 390, 1450]:
        page.set_viewport_size({"width": width, "height": 900})
        assert page.evaluate("document.documentElement.scrollWidth<=innerWidth")
        assert repair.first.locator(".bpeak").is_visible()
        assert repair.first.locator(".bnum").is_visible()
        save(f"04a-承载对照-{width}")
    tap("bookMode", "ask")
    tap("addScene", scope="#boardtools")
    loc("#addName").fill("=自定义任务")
    loc("#addNote").fill("<b>自定义描述</b>")
    tap("commitTask", scope="#workspace #drawerfoot")
    esc()
    assert loc("#matrix .sceneLine").count() == 14
    page.reload()
    loc("#matrix .sceneLine").first.wait_for()
    assert loc("#matrix .sceneLine").count() == 14
    assert "<b>自定义描述</b>" in loc("#matrix").inner_text()
    data = download("exportBook", "#boardtools")
    assert "'=自定义任务" in str(data) and data[0][-1] == "初筛结果"
    for width in [1085, 390, 1450]:
        page.set_viewport_size({"width": width, "height": 900})
        assert page.evaluate("document.documentElement.scrollWidth<=innerWidth"), width
        assert loc("#matrix").evaluate("el=>el.clientWidth>0")
    page.locator('.side [data-view="history"]').click()
    loc('.side [data-view="history"].active').wait_for()
    assert not loc("#scene-selection").count()
    page.locator('.side [data-view="scenarioSelection"]').click()
    loc("#matrix .sceneLine").first.wait_for()
    assert loc("#matrix .sceneLine").count() == 14
    assert not page.evaluate("""() => Object.keys(localStorage).filter(k=>k.startsWith('performanceLAB.scene.'))
        .some(k=>/QA-private|TS-QA|RUN-|PICK/.test(localStorage[k]))""")
    print(
        "PASS both scene tabs, detail-only comparisons, responsive layout, strategy trial, CSV and preferences"
    )


def verify_people_restore(page):
    """Changing the demand unit must not persist the discarded concurrency."""
    loc = page.locator
    key = page.evaluate("Object.keys(localStorage).find(k=>k.startsWith('performanceLAB.scene.'))")
    for scene, value in [("fn", "64"), ("repair", ""), ("repair", "0")]:
        loc(f'#matrix .tier3 [data-id="{scene}"]').first.click()
        form = loc("#workspace #form")
        if scene == "repair":
            form.locator("#needType").select_option("c")
        form.locator("#c").fill(value)
        if scene == "repair":
            form.locator("#needType").select_option("people")
            form.locator("#people").fill("159")
            form.locator("#share").fill("20")
        loc('#workspace #tools [data-act="deskApply"]').click()
        page.reload()
        saved = page.evaluate("k=>JSON.parse(localStorage.getItem(k)).adjustments", key)
        assert saved["fn"]["c"] == 64
        if scene == "repair":
            assert saved["repair"]["c"] == 32 and saved["repair"]["people"] == 159
            assert loc('#matrix .sceneLine[data-scene="repair"] .bnum').first.inner_text().startswith("32")
            assert loc('#boardtools [data-act="exportBook"]').is_enabled()
    original = page.evaluate("k=>localStorage.getItem(k)", key)
    for bad in [None, 0, 16]:
        prefs = json.loads(original)
        prefs["adjustments"]["repair"]["c"] = bad
        page.evaluate("([k,v])=>localStorage.setItem(k,v)", [key, json.dumps(prefs)])
        page.reload()
        assert loc('#matrix .sceneLine[data-scene="fn"] .bnum').first.inner_text() == "64"
        assert "159 人" in loc('#matrix .sceneLine[data-scene="repair"] .bnum').first.inner_text()
    prefs["adjustments"]["repair"]["share"] = 0
    page.evaluate("([k,v])=>localStorage.setItem(k,v)", [key, json.dumps(prefs)])
    page.reload()
    assert loc('#matrix [data-act="recover"]').is_visible() and not loc('#boardtools [data-act="exportBook"]').count()
    page.evaluate("([k,v])=>localStorage.setItem(k,v)", [key, original])
    page.reload()
    print("PASS scene demand unit switch, old preferences, unaffected rows and invalid share protection")


def shared_checks(browser, folder, errors):
    database = folder / "scenes.sqlite"
    store = WorkspaceStore(database)
    before = store.get(admin=True)
    writes = []

    def readonly(route):
        if route.request.method not in {"GET", "HEAD"}:
            writes.append(route.request.method)
            route.abort()
        else:
            route.continue_()

    with actual_service(folder, database) as (public, local, admin, _):
        for base, guest in [(public, True), (public, False), (local, False)]:
            headers = {"X-Performance-LAB-Access": "guest"} if guest else {}
            with browser.new_context(extra_http_headers=headers) as context:
                context.route("**/*", readonly)
                page = context.new_page()
                page.on("pageerror", lambda e: errors.append(e))
                page.set_default_timeout(6000)
                loc = page.locator
                assert page.goto(base + "/?view=scenarioSelection").ok
                assert page.evaluate("LAB_SHARED.guest") == guest
                assert loc("#matrix .sceneLine").count() == 13
                for action in ["exportBook", "addScene"]:
                    assert loc(f'#boardtools [data-act="{action}"]').is_visible() != guest
                loc('#matrix .tier3 [data-id="repo"]').first.click()
                loc('#checkDemand .newRank [data-act="row"]').first.click()
                assert ("QA-private" in loc("#workspace #drawerbody").inner_text()) == (base == local)
                assert "TS-QA-PICK" in loc("#workspace #drawerbody").inner_text()
                page.keyboard.press("Escape")
                page.keyboard.press("Escape")
                loc('[data-act="bookMode"][data-id="supply"]').first.click()
                assert page.evaluate("""() => [localStorage,sessionStorage].map(store=>
                    Object.keys(store).some(k=>k.startsWith('performanceLAB.scene.')))""") == [
                    base == local,
                    base == public and not guest,
                ]
        assert not writes and before == store.get(admin=True), writes
        with browser.new_page() as page:
            assert page.goto(admin + "/admin.html").ok
            assert not page.locator('.side [data-view="scenarioSelection"]').count()
            assert page.goto(public + "/?view=scenarioSelection").ok
            assert page.evaluate("sceneBaselineRows().some(r=>r.runId==='PICK')")
            # An export on a stale tab must refresh first and must not contain withdrawn data.
            downloads = []
            page.on("download", lambda file: downloads.append(file.suggested_filename))
            publish(store, "withdraw", ["PICK"])
            page.locator('#boardtools [data-act="exportBook"]').click()
            page.wait_for_function("!sceneBaselineRows().some(r=>r.runId==='PICK')", timeout=6000)
            assert not downloads, downloads
            page.reload()
            assert not page.evaluate("sceneBaselineRows().some(r=>r.runId==='PICK')")
            page.locator('#matrix .tier3 [data-id="repo"]').first.click()
            assert "模型甲" not in page.locator("#checkDemand .decCard").first.inner_text()
    print("PASS scenes on shared server, local and guest boundaries, read-only workspace and withdrawal")


def run():
    with TemporaryDirectory() as d, sync_playwright() as p:
        folder = Path(d)
        db = fixtures(folder)
        errors = []
        browser = p.chromium.launch(executable_path=os.getenv("PLAYWRIGHT_CHROMIUM_EXECUTABLE") or None)
        try:
            with browser.new_page(viewport={"width": 1450, "height": 974}) as page:
                page.set_default_timeout(6000)
                page.on("pageerror", lambda e: errors.append(e))
                page.on("dialog", lambda d: d.accept())
                page.add_init_script(
                    f"localStorage.setItem({json.dumps(STORAGE)}, {json.dumps(json.dumps(db))})"
                )
                page.goto((ROOT / "dist/index.html").as_uri() + "?view=scenarioSelection")
                # LAB normalizes legacy storage once on load. Check that no scene interaction mutates it.
                snapshot = page.evaluate(f"localStorage.getItem({json.dumps(STORAGE)})")
                verify_rules(page)
                verify_book(page)
                verify_people_restore(page)
                assert page.evaluate(f"localStorage.getItem({json.dumps(STORAGE)})") == snapshot
            with browser.new_page() as page:
                page.on("pageerror", lambda e: errors.append(e))
                page.add_init_script(
                    f"localStorage.setItem({json.dumps(STORAGE)}, {json.dumps(json.dumps(empty_workspace()))})"
                )
                page.goto((ROOT / "dist/index.html").as_uri() + "?view=scenarioSelection")
                assert "暂无可用于选型的基线" in page.locator("#workspace").inner_text()
                assert not page.locator('#boardtools [data-act="exportBook"]').count()
            shared_checks(browser, folder, errors)
            assert not errors, errors
        finally:
            browser.close()


if __name__ == "__main__":
    run()
