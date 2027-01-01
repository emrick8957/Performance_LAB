"""Validate scene matching on isolated published Runs, never user workspace records."""

import csv
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from playwright.sync_api import Error as PlaywrightError, expect, sync_playwright
from test_baseline_query_fields import STORAGE, actual_service, fixture_pair, publish

from test_shared_web import free_ports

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
            currentOnly:rows.every(x=>!('status' in x || 'goalF' in x || 'goalP' in x)) &&
                ask([r,{...r,status:'P90超限',goalF:1,goalP:1}]) === 'PICK',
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
        "currentOnly": True,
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


def open_offline_scenes(page, db):
    # Seed the workspace once. Reload the browser's own normalized copy on subsequent visits.
    page.add_init_script(
        f"if (localStorage.getItem({json.dumps(STORAGE)}) === null) "
        f"localStorage.setItem({json.dumps(STORAGE)}, {json.dumps(json.dumps(db))})"
    )
    page.goto((ROOT / "dist/index.html").as_uri() + "?view=scenarioSelection")
    wait_scene_table(page, 26)


def saved_scene_settings(page):
    saved = page.evaluate("""() => JSON.parse(localStorage.getItem(
        Object.keys(localStorage).find(k => k.startsWith('performanceLAB.scene.'))))""")
    assert saved and "RUN-" not in str(saved) and "QA-private" not in str(saved)
    return saved


def wait_scene_table(page, expected, *, custom=False):
    """Navigation may return before the selected view has restored its rows."""
    try:
        page.wait_for_function("window.labReady === true && S.view === 'scenarioSelection'", timeout=12000)
        expect(page.locator("#matrix .sceneLine")).to_have_count(expected, timeout=12000)
        expect(page.locator('#boardtools [data-act="exportBook"]')).to_be_enabled()
        if custom:
            expect(page.locator("#matrix .tier3")).to_contain_text(["=自定义任务"])
            expect(page.locator("#matrix")).to_contain_text("<b>自定义描述</b>")
    except (AssertionError, PlaywrightError):
        state = page.evaluate("""() => {
            const root = document.querySelector('#scene-selection')?.shadowRoot;
            const info = {document:document.readyState, ready:!!window.labReady,
                rows:root?.querySelectorAll('#matrix .sceneLine').length,
                recover:!!root?.querySelector('[data-act="recover"]')};
            try {
                const keys = Object.keys(localStorage).filter(k => k.startsWith('performanceLAB.scene.'));
                info.preferenceCount = keys.length;
                if (keys.length === 1) info.customCount = JSON.parse(localStorage.getItem(keys[0])).custom?.length;
            } catch { info.unreadable = true; }
            return info;
        }""")
        print("Scene table readiness failure", expected, state)
        raise


def verify_scene_keyboard(page, summary):
    matrix = page.locator("#matrix")
    anchor = ".tier2 .fold" if summary else '[data-act="noteEdit"]'
    matrix.locator(anchor).first.focus()

    def scroll_right():
        matrix.evaluate("m => { m.scrollTop = 0; m.scrollLeft = m.scrollWidth; }")

    def tab(key, selector, *, at_top=True):
        page.keyboard.press(key)
        position = matrix.evaluate("""(m, selector) => {
            const root = m.getRootNode(), el = root.activeElement;
            if (!el?.matches(selector)) return {wrongFocus:el?.tagName};
            const r = el.getBoundingClientRect(), bounds = m.getBoundingClientRect();
            const hit = root.elementFromPoint(r.left + r.width/2, r.top + r.height/2);
            const frozen = el.closest('.noteCell');
            const left = frozen ? bounds.left : m.querySelector('.h1 th').getBoundingClientRect().right;
            return {visible:r.left >= left - 1 && r.right <= bounds.left + m.clientLeft + m.clientWidth + 1 &&
                r.top >= m.querySelector('.h2 th').getBoundingClientRect().bottom - 1 &&
                r.bottom <= bounds.top + m.clientTop + m.clientHeight + 1,
                hit:el.contains(hit), atTop:m.scrollTop === 0};
        }""", selector)
        assert position == {"visible": True, "hit": True, "atTop": at_top}, (key, selector, position)

    scroll_right()
    if not summary:
        tab("Tab", ".bload button")
        scroll_right()
    tab("Tab", ".contextCell select")
    if not summary:
        scroll_right()
        tab("Shift+Tab", ".bload button")
    # Return to a control covered by the two sticky header rows, including a frozen note.
    selector = ".contextCell select" if summary else ".noteCell button"
    controls = matrix.locator(selector)
    target = controls.nth(controls.count() // 2)
    target.focus()
    page.keyboard.press("Tab")
    covered = target.evaluate("""el => {
        const m = el.closest('#matrix'), bottom = m.querySelector('.h2 th').getBoundingClientRect().bottom;
        const r = el.getBoundingClientRect();
        m.scrollTop += r.bottom - bottom + 3;
        return el.getBoundingClientRect().bottom < bottom;
    }""")
    assert covered
    tab("Shift+Tab", selector, at_top=False)
    expect(target).to_be_focused()
    matrix.evaluate("m => { m.scrollLeft = 0; m.scrollTop = 0; }")


def verify_scene_notes(page, expected, *, summary=False):
    """Every expanded scene must show its own note, not just a tooltip or edit icon."""
    matrix = page.locator("#matrix")
    expect(matrix.locator(".tier3 .task")).to_have_count(expected)
    expect(matrix.locator(".noteCell")).to_have_count(expected)
    missing = matrix.evaluate("""(m, summary) => {
        const tasks = Array.from(m.querySelectorAll('.tier3 .task'));
        const selector = summary ? '.noteCell span.inlineNote' : '.noteCell button.inlineNote';
        return tasks.filter(task => {
            const note = task.closest('tr').querySelector(selector);
            const text = note?.querySelector('span');
            const box = text?.getBoundingClientRect();
            return !box?.width || !box.height || !text.innerText.trim() || text.innerText !== note.title ||
                (summary && task.title !== note.title);
        }).map(task => task.innerText);
    }""", summary)
    assert not missing, (page.viewport_size, missing)


def verify_scene_scroll(page, width, *, summary=False):
    """Header geometry alone misses a later sticky cell painting over the title."""
    original = page.viewport_size
    page.set_viewport_size({"width": width, "height": 950})
    try:
        errors = page.locator("#matrix").evaluate("""async m => {
            const frame = () => new Promise(resolve => requestAnimationFrame(resolve));
            await frame();
            await frame();
            const root = m.getRootNode(), group = m.querySelector('.h1 th');
            const headings = m.querySelector('.h2').cells;
            const cells = m.querySelector('.sceneLine').cells;
            const count = 4;
            const max = m.scrollWidth - m.clientWidth;
            if (max <= 0 || group.colSpan !== count || !cells[count]?.matches('.bload') ||
                !headings[3]?.textContent.includes('场景描述') || !cells[3]?.matches('.noteCell'))
                return [{max, columns:group.colSpan, fourth:headings[3]?.textContent}];
            const issues = [], rect = cell => cell.getBoundingClientRect();
            const hit = (cell, y) => {
                const r = rect(cell);
                return root.elementFromPoint(r.left + r.width / 2, y)?.closest('th,td') === cell;
            };
            for (const x of [0, Math.min(112, max / 2), max, 0]) {
                m.scrollLeft = x;
                m.scrollTop = x === max ? 8 : 0;
                await frame();
                const y = rect(cells[2]).top + rect(cells[2]).height / 2;
                let left = rect(group).left;
                for (let i = 0; i < count; i++) {
                    const h = rect(headings[i]), b = rect(cells[i]);
                    if (h.width < 1 || (i === 3 && h.width < 100) ||
                        Math.abs(left - h.left) > 1 || Math.abs(left - b.left) > 1 ||
                        Math.abs(h.right - b.right) > 1 || !hit(headings[i], h.top + h.height/2) ||
                        !hit(cells[i], y)) issues.push({x, i, left, title:headings[i].innerText});
                    left = h.right;
                }
                if (Math.abs(left - rect(group).right) > 1 ||
                    Math.abs(rect(cells[count]).left + m.scrollLeft - left) > 1 ||
                    Math.abs(rect(headings[count]).left - rect(cells[count]).left) > 1)
                    issues.push({x, left, column:'输入 / 输出'});
            }
            return issues;
        }""")
        assert not errors, (width, errors)
        verify_scene_notes(page, 13, summary=summary)
        verify_scene_keyboard(page, summary)
    finally:
        page.set_viewport_size(original)
    print(f"PASS scene header and body stay aligned and unobstructed at {width}px")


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

    main_table(26)
    for width in (1180, 731, 1215, 1216, 1336):
        verify_scene_scroll(page, width)
    tap("bGoal", "bulk", "#bFilter")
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
    verify_scene_scroll(page, 1085)
    verify_scene_scroll(page, 1580)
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
    assert len(data) == 2 and all(len(row) == 20 for row in data) and data[1][2] == "跨文件修复", data
    assert data[0][-5:-1] == ["TTFT 统计口径", "TPOT 统计口径", "TTFT 门限 s", "TPOT 门限 ms"]
    assert data[1][-5:-3] == ["P90", "P90"]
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
    assert len(data) == 27 and all(len(r)==21 for r in data) and data[0][-1]=="初筛结果"
    tap("foldAll")
    for width in [1085, 731, 730, 390, 1450]:
        page.set_viewport_size({"width": width, "height": 900})
        verify_scene_notes(page, 13)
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
    wait_scene_table(page, 14, custom=True)
    saved = saved_scene_settings(page)
    assert any(item["name"] == "=自定义任务" for item in saved["custom"])
    page.reload()
    wait_scene_table(page, 14, custom=True)
    assert saved_scene_settings(page) == saved
    data = download("exportBook", "#boardtools")
    assert "'=自定义任务" in str(data) and data[0][-1] == "初筛结果"
    for width in [1085, 390, 1450]:
        page.set_viewport_size({"width": width, "height": 900})
        verify_scene_notes(page, 14)
        expect(loc("#matrix .noteCell").get_by_text("<b>自定义描述</b>", exact=True)).to_be_visible()
        assert page.evaluate("document.documentElement.scrollWidth<=innerWidth"), width
        assert loc("#matrix").evaluate("el=>el.clientWidth>0")
    page.locator('.side [data-view="history"]').click()
    loc('.side [data-view="history"].active').wait_for()
    assert not loc("#scene-selection").count()
    page.locator('.side [data-view="scenarioSelection"]').click()
    wait_scene_table(page, 14, custom=True)
    assert not page.evaluate("""() => Object.keys(localStorage).filter(k=>k.startsWith('performanceLAB.scene.'))
        .some(k=>/QA-private|TS-QA|RUN-|PICK/.test(localStorage[k]))""")
    print(
        "PASS both scene tabs, detail-only comparisons, responsive layout, strategy trial, CSV and preferences"
    )


def verify_current_limits_and_manual(browser, db, errors):
    """Exercise the actual cards, saved preferences and CSV on both sides of a gate."""
    with browser.new_page(viewport={"width": 1395, "height": 974}) as page:
        page.on("pageerror", lambda exc: errors.append(exc))
        page.set_default_timeout(5000)
        open_offline_scenes(page, db)
        loc = page.locator

        def control(action, scope="", item=None):
            selector = f'{scope} [data-act="{action}"]'
            if item:
                selector += f'[data-id="{item}"]'
            return loc(selector).first

        def gate(value):
            field = loc('#bFilter [data-gate="bulkF"]')
            field.fill(str(value))
            field.press("Tab")

        def export(action="export", scope="#workspace #tools"):
            with page.expect_download() as event:
                control(action, scope).click()
            with event.value.path().open(encoding="utf-8-sig", newline="") as src:
                rows = list(csv.DictReader(src))
            assert rows and all(None not in row and None not in row.values() for row in rows)
            assert not any(word in str(rows) for word in ("原测试", "原门限", "原判定"))
            return rows

        def repair():
            control("scene", "#matrix .tier3", "repair").click()

        def close():
            page.keyboard.press("Escape")

        def choose(c):
            loc(f'#evidence [aria-label="将 {c} 设为建议并发"]').click()

        def check_supply_reload(manual):
            before = saved_scene_settings(page)
            assert before["method"] == "supply" and before["supplyGoal"] == "bulk"
            assert list(before["manual"].values()) == manual
            page.reload()
            wait_scene_table(page, 13)
            assert saved_scene_settings(page) == before

        def check_trial(expected, share=None):
            control("refSettings", "#checkCapacity").click()
            if share is not None:
                loc("#zshare").fill(str(share))
            trial = loc("#onlineTry").inner_text()
            assert expected in trial, trial
            close()

        control("bGoal", "#bFilter", "bulk").click()
        gate(20)
        control("scene", "#matrix .tier3", "repo").click()
        assert "3 套达标配置" in loc("#checkDemand").inner_text()
        assert not loc(".past5").count() and "原测试" not in loc("#work").inner_text()
        control("row", "#checkDemand .newRank").click()
        assert "当前门限" in loc("#workspace #drawerbody").inner_text()
        assert "原测试" not in loc("#workspace #drawerbody").inner_text()
        close()
        assert all("超" not in r["当前门限判定"] for r in export())
        close()
        gate(1.5)
        control("scene", "#matrix .tier3", "repo").click()
        assert all("首字超" in r["当前门限判定"] for r in export())
        close()
        gate(5)
        control("bookMode", item="supply").click()
        loc("#bConf").select_option(label=next(v for v in loc("#bConf option").all_inner_texts() if "模型甲" in v))
        control("bGoal", "#bFilter", "bulk").click()
        control("settings", "#bFilter").click()
        loc("#zgainOn").check()
        loc("#zkGain").fill("50")
        loc("#zestimate").check()
        control("applySettings", "#workspace #drawerfoot").click()
        row = loc('#matrix .sceneLine[data-scene="repair"]')
        cap = loc("#checkCapacity")
        advice = cap.locator(".r7advice")
        assert "80" in row.locator(".bnum").inner_text()
        repair()
        assert "只看此 G" not in loc("#evidence").inner_text()
        choose(64)
        assert "64" in advice.last.inner_text() and "手动指定" not in advice.first.inner_text()
        check_trial("64 ÷ 20% = 320 人")
        check_trial("64 ÷ 25% = 256 人", 25)
        assert "约 400 人" in row.inner_text()
        assert cap.locator("#g").input_value() == "*"
        cap.locator("#g").select_option("32")
        assert "手动指定" not in cap.inner_text()
        cap.locator("#g").select_option("*")
        assert "64" in advice.last.inner_text()
        control("deskClose", "#tools").click()
        assert "手动指定" not in row.inner_text()
        repair()
        control("row", "#evidence .r5Levels").click()
        assert control("toAsk", "#workspace #drawerfoot").is_visible()
        control("manualChoose", "#workspace #drawerfoot").click()
        assert cap.is_visible() and "手动指定" in advice.last.inner_text()
        choose(64)
        exported = export()[1]
        assert exported["建议并发"] == exported["实测并发"] == "64"
        assert exported["选型意见"] == "手动指定" and exported["最高实测达标并发"] == "96"
        control("deskApply", "#tools").click()
        expect(row).to_contain_text("手动指定")
        check_supply_reload([{"c": 64, "g": 64}])
        assert "手动指定" in row.inner_text() and "约 320 人" in row.inner_text()
        assert row.locator(".bpeak").inner_text() == "96"
        item = next(r for r in export("exportBook", "#boardtools") if "跨文件修复" in r.values())
        assert item["指标对应并发"] == "64" and "手动指定" in item["初筛结果"]
        gate(1.5)
        assert "首字超限" in row.inner_text() and "约 320" not in row.inner_text()
        repair()
        choose(96)
        assert "首字超限" in loc("#workspace #drawerbody").inner_text()
        close()
        assert "64" in advice.last.inner_text()
        choose(96)
        control("manualConfirm", "#workspace #drawerfoot").click()
        assert "96" in advice.last.inner_text() and "首字超限" in cap.inner_text()
        check_trial("手动档未通过门限，不估算人数")
        assert export()[1]["当前门限判定"] == "首字超限"
        close()
        gate(5)
        repair()
        control("manualAuto", "#checkCapacity").click()
        assert advice.last.inner_text() == "80"
        check_trial("80 ÷ 20% = 400 人")
        assert "约 320 人" in row.inner_text()
        control("deskApply", "#tools").click()
        expect(row).to_contain_text("约 400 人")
        check_supply_reload([])
        assert "手动指定" not in row.inner_text() and "约 400 人" in row.inner_text()
    print("PASS current gates only, manual levels, isolation, cancel, persistence, risks, CSV and automatic restore")


def verify_import_evidence(browser, db):
    """Keep level verdicts across imports without extrapolating a trend or recommendation."""
    records = json.loads(json.dumps(db))
    suite = records["suites"][0]["id"]
    ids = ["QA-import-A", "QA-import-B"]
    records["imports"] = [{"id": name, "suiteId": suite} for name in ids]
    for run in records["results"]:
        if run["suiteId"] == suite:
            run["importId"] = ids[int(run["id"] == "RUN-96")]
            if run["id"] == "RUN-8":
                run["importId"] = "unmatched"
    with browser.new_page(viewport={"width": 1448, "height": 974}) as page:
        page.set_default_timeout(5000)
        page.add_init_script(
            f"localStorage.setItem({json.dumps(STORAGE)}, {json.dumps(json.dumps(records))})"
        )
        page.goto((ROOT / "dist/index.html").as_uri() + "?view=scenarioSelection")
        loc = page.locator
        loc('[data-act="bookMode"][data-id="supply"]').first.click()
        loc("#bConf").select_option(label=next(v for v in loc("#bConf option").all_inner_texts() if "模型甲" in v))
        loc('#bFilter [data-act="bGoal"][data-id="bulk"]').click()
        loc('#matrix .tier3 [data-id="repair"]').first.click()
        cap = loc("#checkCapacity")
        table = loc("#evidence .r5Levels")
        assert "导入批次不同" in cap.locator(".r5Cap").inner_text()
        assert not cap.locator(".intro.warn").count()
        assert cap.locator(".r5Cap tbody td:nth-child(2)").all_inner_texts() == ["96", "96"]
        assert cap.locator(".r5Cap tr.activeRow td").nth(3).inner_text() == "8、16、24、32、48、64、80、96"
        assert loc('#matrix .sceneLine[data-scene="repair"] .bpeak').first.inner_text() == "96"
        with page.expect_download() as event:
            loc('#workspace #tools [data-act="export"]').click()
        with event.value.path().open(encoding="utf-8-sig", newline="") as src:
            detail = list(csv.DictReader(src))
        assert len(detail) == 2 and all(row["最高实测达标并发"] == "96" for row in detail)
        assert all(row["预留后通过点"].endswith("、96") and not row["建议并发"] for row in detail)
        assert set(cap.locator(".r7advice").all_inner_texts()) == {"—"}
        assert table.locator("th").nth(2).inner_text() == "测试批次"
        batches = table.locator("tbody td:nth-child(3)").all_inner_texts()
        assert batches[0] == "—" and len(set(batches[1:-1])) == 1 and batches[1] != batches[-1]
        assert all("待核" in value and "导入" in value for value in batches[1:])
        assert "QA-import" not in table.inner_html() and "QA-private" not in table.inner_html()
        cap.locator("#g").select_option("96")
        assert table.locator("tbody td:nth-child(3)").all_inner_texts() == [batches[-1]]
        assert "导入批次不同" not in cap.inner_text()
        cap.locator("#g").select_option("*")
        assert table.locator("tbody tr").count() == 8
        table.locator('[aria-label="将 80 设为建议并发"]').click()
        assert "80" in cap.locator(".r7advice").last.inner_text() and "跨导入批次" in cap.inner_text()
        assert cap.locator(".r5Cap tbody td:nth-child(2)").all_inner_texts() == ["96", "96"]
        cap.locator('[data-act="manualAuto"]').click()
        assert set(cap.locator(".r7advice").all_inner_texts()) == {"—"}
        table.locator('[aria-label="将 80 设为建议并发"]').click()
        loc('#workspace #tools [data-act="deskApply"]').click()
        gate = loc('#bFilter [data-gate="bulkF"]')
        gate.fill("1.5")
        gate.press("Tab")
        with page.expect_download() as event:
            loc('#boardtools [data-act="exportBook"]').click()
        with event.value.path().open(encoding="utf-8-sig", newline="") as src:
            row = next(r for r in csv.DictReader(src) if r["三级场景"] == "跨文件修复")
        assert row["建议并发"] == "80"
        assert row["初筛结果"] == "手动指定 · 首字超限 · 跨导入批次，仅供趋势参考", row["初筛结果"]
        # A new import may belong to a new suite. The deployment, load and N/C must still match.
        audit = page.evaluate("""() => {
          const seed = sceneBaselineRows().find(r => r.runId === 'RUN-16');
          const data = [[16, 3500, 19], [24, 4500, 21], [176, 14000, 28],
                        [192, 18000, 28], [208, 44000, 27]].map(([c, f, t], index) => ({
            ...seed, row:index+1, runId:'TEST-'+c, c, n:c*10, g:c, f, t, out:c*10,
            batchId:c<100?'first':'second', frozenId:c<100?'s1':'s2', file:c<100?'a':'b'
          }));
          const run = (rows, settings={}) => {
            const z = createSceneRules(rows);
            const s = {...z.base('supply'), conf:z.ident(rows[0]), i:65536, p:.6,
              chartGoal:'bulk', fastF:20, bulkF:20, estimate:true, gainOn:true, ...settings};
            const {chosen:a, pair} = z.calculate(s);
            return [pair[0].highest?.c ?? null, a.highest?.c ?? null, a.usable.at(-1)?.c ?? null,
              !!(a.suggested || a.pick || z.onlineRef(s,a) || a.scan?.first || a.scan?.spans.length)];
          };
          const edit = fields => data.map(r=>r.c===192 ? {...r,...fields} : r);
          return {
            reversed:run([...data].reverse()),
            reserve:run(data,{reserve:20}),
            noPass:run(data,{min:99999}),
            separate:['n','rate','i','quant'].map((key,i)=>run(edit({[key]:[192*4,1,16384,'W4A8'][i]}))[1]),
            bad:[run(edit({f:null})),run(edit({configConflict:true})),
                 run([...data,{...data[3],runId:'dup'}])].every(x=>x[1]===null)
          };
        }""")
        assert audit == {
            "reversed": [16, 192, 192, False],
            "reserve": [16, 192, 176, False],
            "noPass": [None, None, None, False],
            "separate": [176] * 4,
            "bad": True,
        }, audit
    print("PASS cross-import levels, reserves, CSV, eligibility, G filters and no cross-import recommendation")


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
            assert loc('#matrix .sceneLine[data-scene="repair"] .bnum select').first.input_value() == "32"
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


def verify_summary(page, user):
    loc = page.locator
    export = loc('#boardtools [data-act="exportBook"]')
    assert loc('#boardtools button').count() == 3 and export.is_enabled()
    assert loc('#boardtools [data-act="exportBoardCols"]').is_enabled()
    assert not loc('#workspace [data-act="settings"], #work, #modal').count()
    loc('#boardtools [data-act="boardColumns"]').click()
    assert loc('#columnChoices [data-column-toggle]').count() == 30
    assert not loc('#columnChoices [data-column-toggle="runId"], #columnChoices [data-column-toggle="batch"]').count()
    loc('#columnViews [data-id="efficiency"]').click()
    loc('#drawerfoot [data-act="saveCols"]').click()
    assert loc('#matrix .testGroup').get_attribute("colspan") == "4"
    assert loc('#matrix th[data-col="perTotal"]').count() == 1
    assert not loc('#matrix th[data-col="out"], #modal, #work').count()
    loc('#boardtools [data-act="boardColumns"]').click()
    loc('#drawerfoot [data-act="resetCols"]').click()
    loc('#drawerfoot [data-act="saveCols"]').click()
    assert loc('#matrix .testGroup').get_attribute("colspan") == "6"
    assert loc('.nav[data-view="design"]').is_visible() == (user == "lab")
    for mode in ("ask", "supply"):
        loc(f'#bControls [data-id="{mode}"]').click()
        verify_scene_scroll(page, 1180, summary=True)
        verify_scene_scroll(page, 1336 if mode == "ask" else 1580, summary=True)
        if mode == "supply":
            page.set_viewport_size({"width": 1085, "height": 850})
            loc("#bConf").select_option(label=next(v for v in loc("#bConf option").all_inner_texts() if "模型甲" in v))
        assert not loc('#workspace :is([data-gate], #boardRank, #bReserve, [data-scene], [role=dialog])').count()
        actions = loc('#workspace [data-act]').evaluate_all("els=>els.map(e=>e.dataset.act)")
        assert set(actions) == {"exportBook", "fold", "foldAll", "bookMode", "bGoal",
                                "boardColumns", "exportBoardCols"}
        assert loc('#matrix :is(.tier3,.bload,.noteCell) :is(button,a,[tabindex])').count() == 0
        if mode == "supply":
            assert loc('#matrix .baction :is(button,a,[tabindex],svg)').count() == 0
        else:
            assert loc('#matrix .baction [data-quick="compare"]').count() > 0
        for goal in ("fast", "bulk", "both"):
            loc(f'#bFilter [data-id="{goal}"]').click()
            assert loc('#matrix .sceneLine').count() == (26 if goal == "both" else 13)
            verify_scene_notes(page, 13, summary=True)
        loc("#bStatus").select_option(label="待补测")
        assert 0 < loc('#matrix .sceneLine').count() < 26
        loc("#bStatus").select_option(label="全部结果")
        loc("#bSearch").fill("没有该场景")
        assert export.is_disabled()
        assert loc('#boardtools [data-act="exportBoardCols"]').is_disabled()
        loc('#matrix [data-act="clearSearch"]').click()
        loc("#bSearch").fill("跨文件修复")
        assert loc("#matrix .sceneLine").count() == 2
        description = loc("#matrix .noteCell .inlineNote span").inner_text()
        assert description
        for cell in (".tier3", ".bload", ".bnum", ".meas", ".baction"):
            loc("#matrix " + cell).first.click()
            if loc('#quickDialog[open]').count():
                assert mode == "ask" and cell == ".baction"
                page.keyboard.press("Escape")
        loc("#matrix").press("Enter")
        # A stale UI action must not reach a detail/edit handler even when dispatched directly.
        loc("#matrix").evaluate("""matrix => {
          const b = document.createElement('button');
          matrix.append(b);
          b.dataset.id='repair';
          for (const act of ['scene','noteEdit','addScene','settings','source','export']) {
            b.dataset.act=act;
            b.click();
          }
          b.remove();
        }""")
        assert not loc('#workspace :is(#work,#modal,#evidence,#result,#drawerbody)').count()
        loc("#foldAll").click()
        assert not loc("#matrix .sceneLine").count()
        with page.expect_download() as download:
            export.click()
        file = download.value
        assert "业务场景表" in file.suggested_filename and file.suggested_filename.endswith(".csv")
        with file.path().open(encoding="utf-8-sig", newline="") as src:
            rows = list(csv.DictReader(src))
        assert len(rows) == 2 and all(r["三级场景"] == "跨文件修复" for r in rows)
        assert all(r["场景描述"] == description for r in rows)
        assert {r["模式"] for r in rows} == {"低时延", "高吞吐"}
        assert ("目标并发" if mode == "ask" else "建议并发") in rows[0]
        assert all(key not in str(rows) for key in ("QA-private", "TS-QA", "RUN-", "测试批次"))
        with page.expect_download() as current:
            loc('#boardtools [data-act="exportBoardCols"]').click()
        with current.value.path().open(encoding="utf-8-sig", newline="") as src:
            chosen = list(csv.DictReader(src))
        assert len(chosen) == 2 and "单卡 E2E 吞吐（Token/s/卡）" in chosen[0]
        assert all(key not in str(chosen) for key in ("QA-private", "TS-QA", "RUN-", "测试批次", "Run ID"))
        loc("#foldAll").click()
        verify_scene_notes(page, 1, summary=True)
        loc("#bSearch").clear()
    loc('.nav[data-view="overview"]').click()
    page.wait_for_function("window.labReady === true && S.view === 'overview'", timeout=12000)
    loc('.nav[data-view="scenarioSelection"]').click()
    wait_scene_table(page, 26)
    assert not loc('#workspace [data-act="scene"]').count()
    print(f"PASS {user}: table-only navigation, both tabs, filters, folded CSV, no details or editing")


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
        for base, user in [(public, "guest"), (public, "lab"), (public, "reviewer"), (public, ""), (local, "lab")]:
            headers = {"X-Performance-LAB-Access": user} if user else {}
            summary = base == public and user in {"guest", "lab"}
            with browser.new_context(extra_http_headers=headers) as context:
                context.route("**/*", readonly)
                page = context.new_page()
                page.on("pageerror", lambda e: errors.append(e))
                page.set_default_timeout(6000)
                loc = page.locator
                assert page.goto(base + "/?view=scenarioSelection").ok
                wait_scene_table(page, 26)
                assert page.evaluate("LAB_SHARED.guest") == (user == "guest")
                assert page.evaluate("LAB_SHARED.sceneSummaryOnly") == summary
                if summary:
                    verify_summary(page, user)
                    assert not page.evaluate("""() => [localStorage, sessionStorage].some(store=>
                        Object.keys(store).some(k=>k.startsWith('performanceLAB.scene.')))""")
                    # A restricted login must ignore and preserve data left by an earlier user.
                    pref = "performanceLAB.scene.v1.public./"
                    page.evaluate("k=>sessionStorage.setItem(k,'prior-account')", pref)
                    page.reload()
                    wait_scene_table(page, 26)
                    assert not loc("#work").count()
                    assert page.evaluate("k=>sessionStorage.getItem(k)", pref) == "prior-account"
                    continue
                for action in ["exportBook", "addScene", "taxonomy", "help"]:
                    assert loc(f'#boardtools [data-act="{action}"]').is_visible()
                loc('#matrix .tier3 [data-id="repo"]').first.click()
                loc('#checkDemand .newRank [data-act="row"]').first.click()
                assert ("QA-private" in loc("#workspace #drawerbody").inner_text()) == (base == local)
                assert "TS-QA-PICK" in loc("#workspace #drawerbody").inner_text()
                page.keyboard.press("Escape")
                page.keyboard.press("Escape")
                loc('[data-act="bookMode"][data-id="supply"]').first.click()
                loc("#bConf").select_option(label=next(v for v in loc("#bConf option").all_inner_texts() if "模型甲" in v))
                loc('#matrix .tier3 [data-id="repair"]').first.click()
                assert loc("#evidence .r5Levels tbody tr").count() == 8
                assert loc('#evidence [data-act="manualChoose"]').count() == 8
                loc('#evidence [aria-label="将 48 设为建议并发"]').click()
                loc('#tools [data-act="deskApply"]').click()
                assert ("手动指定" in loc("#matrix").inner_text()) == (base == local)
                if base == public:
                    assert "本页试算" in loc("#matrix").inner_text()
                    loc("#matrix .baction").first.click()
                    assert not loc("#work").is_visible()
                assert page.evaluate("""() => [localStorage,sessionStorage].map(store=>
                    Object.keys(store).some(k=>k.startsWith('performanceLAB.scene.')))""") == [
                    base == local,
                    base == public,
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
            with browser.new_page(extra_http_headers={"X-Performance-LAB-Access": "lab"}) as summary_page:
                summary_page.on("pageerror", lambda e: errors.append(e))
                summary_page.on("download", lambda file: downloads.append(file.suggested_filename))
                assert summary_page.goto(public + "/?view=scenarioSelection").ok
                assert summary_page.evaluate("sceneBaselineRows().some(r=>r.runId==='PICK')")
                publish(store, "withdraw", ["PICK"])
                summary_page.locator('#boardtools [data-act="exportBook"]').click()
                summary_page.wait_for_function("!sceneBaselineRows().some(r=>r.runId==='PICK')", timeout=6000)
                assert not summary_page.locator('#workspace [data-act="scene"]').count()
            page.locator('#boardtools [data-act="exportBook"]').click()
            page.wait_for_function("!sceneBaselineRows().some(r=>r.runId==='PICK')", timeout=6000)
            assert not downloads, downloads
            page.reload()
            assert not page.evaluate("sceneBaselineRows().some(r=>r.runId==='PICK')")
            page.locator('#matrix .tier3 [data-id="repo"]').first.click()
            assert "模型甲" not in page.locator("#checkDemand .decCard").first.inner_text()
    print("PASS scenes on shared server, local and guest boundaries, read-only workspace and withdrawal")


def published_limit_checks(browser, folder, errors):
    # Only the 6 s record is left for the 128K demand. Changing the TTFT limit
    # must affect both recommendations and their CSV, not just the caption.
    folder.mkdir()
    fixtures(folder)
    store = WorkspaceStore(folder / "scenes.sqlite")
    publish(store, "withdraw", ["PICK", "ALT"])
    before = store.get(admin=True)
    path = "/index.html?view=scenarioSelection"

    def csv_result(page):
        with page.expect_download() as download:
            page.locator('#boardtools [data-act="exportBook"]').click()
        with download.value.path().open(encoding="utf-8-sig", newline="") as stream:
            return next(row for row in csv.DictReader(stream) if row["三级场景"] == "全仓代码分析")

    def settings(page):
        page.locator('#bFilter [data-act="settings"]').first.click()

    with actual_service(folder, store.path) as (public, local, _, _), browser.new_page() as admin, \
            browser.new_page(extra_http_headers={"X-Performance-LAB-Access": "lab"}) as lab, \
            browser.new_page() as other:
        for page, base in ((admin, local), (lab, public), (other, local)):
            page.set_default_timeout(6500)
            page.on("pageerror", lambda e: errors.append(e))
            assert page.goto(base + path).ok
            page.locator('#bFilter [data-id="fast"]').click()
        assert "首字超限" in csv_result(lab)["初筛结果"]
        settings(other)
        other.locator("#zfastF").fill("7")
        other.locator('[data-act="applySettings"]').click()
        settings(other)
        other.locator('[data-act="reviewLimits"]').click()
        settings(admin)
        loc = admin.locator
        loc("#zfastF").fill("0")
        loc('[data-act="reviewLimits"]').click()
        assert "大于 0" in loc("#limitError").inner_text()
        for field in ("fastF", "bulkF"):
            loc("#z" + field).fill("10")
        loc("#zmin").fill("42")
        loc('[data-act="applySettings"]').click()
        assert "本地试算" in loc("#limitStamp").inner_text() and store.scene_limits()["revision"] == 0
        assert "模型丙" in csv_result(admin)["模型 / 版本"]
        settings(admin)
        loc('[data-act="reviewLimits"]').click()
        assert "10 s / 20 ms" in loc("#limitReview").inner_text()
        loc('[data-act="cancelLimits"]').click()
        assert loc("#zfastF").input_value() == "10" and store.scene_limits()["revision"] == 0
        loc('#drawerfoot [data-act="reviewLimits"]').click()
        loc('#drawerfoot [data-act="commitLimits"]').click()
        assert loc("#limitStamp").is_hidden() and not loc("#limitStamp").text_content() and store.scene_limits()["revision"] == 1
        assert store.scene_limits()["limits"] == {"fastF": 10, "fastP": 20, "bulkF": 10, "bulkP": 50}
        with browser.new_page() as reviewer:
            reviewer.goto(public + path)
            settings(reviewer)
            assert not reviewer.locator('[data-act="reviewLimits"]').count()
            reviewer.locator("#zfastF").fill("3")
            reviewer.locator('[data-act="applySettings"]').click()
            assert "本地试算" in reviewer.locator("#limitStamp").inner_text()
            reviewer.reload()
            reviewer.locator('#bFilter [data-id="both"]').click()
            assert "10 s / 20 ms" in reviewer.locator("#bFilter .bothcap").inner_text()
        other.locator('[data-act="commitLimits"]').click()
        assert "其他管理员" in other.locator("#limitFailure").inner_text()
        downloads = []
        lab.on("download", lambda file: downloads.append(file.suggested_filename))
        lab.locator('#boardtools [data-act="exportBook"]').click()
        lab.get_by_text("公网门限或建议并发已更新", exact=False).wait_for()
        assert lab.locator("#limitStamp").is_hidden() and not lab.locator("#limitStamp").text_content() and not downloads
        lab.reload()
        lab.locator('#bFilter [data-id="fast"]').click()
        assert "10 s" in lab.locator('#bFilter .bothcap').inner_text()
        hit = csv_result(lab)
        assert "模型丙" in hit["模型 / 版本"] and hit["TTFT P90（s）"] == "6"
        lab.locator('#bControls [data-id="supply"]').click()
        lab.locator("#bConf").select_option(label=next(x for x in lab.locator("#bConf option").all_inner_texts()
                                                        if "模型丙" in x))
        assert "10 s / 50 ms" in lab.locator('#bFilter .bothcap').inner_text()
        supply = csv_result(lab)
        assert supply["最高实测达标并发"] == "32"
        # One measured level is still insufficient for a capacity recommendation.
        assert supply["建议并发"] == "—" and "仅供趋势参考" in supply["初筛结果"]
        settings(admin)
        loc(".limitPanel summary").click()
        loc('[data-act="reviewRollback"][data-id="0"]').click()
        loc('[data-act="commitLimits"]').click()
        assert loc("#limitStamp").is_hidden() and not loc("#limitStamp").text_content() and store.scene_limits()["revision"] == 2
        lab.reload()
        assert "首字超限" in csv_result(lab)["初筛结果"]
        lab.route("**/api/scene-limits", lambda route: route.fulfill(status=503, json={}))
        lab.reload()
        assert "无法读取公网门限" in lab.locator("#workspace").inner_text()
        assert not lab.locator('#boardtools [data-act="exportBook"]').count()
        lab.unroute("**/api/scene-limits")
        lab.get_by_role("button", name="重新读取").click()
        assert lab.locator("#limitStamp").is_hidden() and not lab.locator("#limitStamp").text_content()
        other.reload()
        settings(other)
        assert other.locator("#zfastF").input_value() == "5"
        assert store.get(admin=True) == before
    print("PASS isolated scene trial, confirmation, concurrent publish, stale CSV, both tabs, rollback and retry")


def restored_limit_checks(browser, folder, errors):
    """Keep tabs open while restarting on a backup with a different v1."""
    folder.mkdir()
    fixtures(folder)
    first = WorkspaceStore(folder / "scenes.sqlite")
    publish(first, "withdraw", ["PICK", "ALT"])
    before = first.get(admin=True)
    backup = folder / "backup.sqlite"
    first.backup(backup)
    second = WorkspaceStore(backup)
    for store, ttft in ((first, 5), (second, 10)):
        default = store.scene_limits()
        store.publish_scene_limits({"revision": 0, "versionId": default["versionId"],
                                    "limits": {**default["limits"], "fastF": ttft, "bulkP": 55}})
    prior, current = first.scene_limits(), second.scene_limits()
    assert prior["revision"] == current["revision"] == 1 and prior["versionId"] != current["versionId"]

    def exported_name(page):
        with page.expect_download() as event:
            page.locator('#boardtools [data-act="exportBook"]').click()
        return event.value.suggested_filename

    with patch("test_v1093_config.free_ports", return_value=free_ports()), \
            browser.new_page(extra_http_headers={"X-Performance-LAB-Access": "lab"}) as lab, \
            browser.new_page() as admin, browser.new_page() as trial:
        with actual_service(folder, first.path) as (public, local, _, _):
            for page, origin in ((lab, public), (admin, local), (trial, local)):
                page.on("pageerror", lambda e: errors.append(e))
                assert page.goto(origin + "/index.html?view=scenarioSelection").ok
                page.locator('#bFilter [data-id="fast"]').click()
            assert prior["versionId"] in exported_name(lab)
            trial.locator('#bFilter [data-act="settings"]').first.click()
            trial.locator("#zfastF").fill("3")
            trial.locator("#zmin").fill("42")
            trial.locator('[data-act="applySettings"]').click()
            assert "本地试算" in exported_name(trial)
            admin.locator('#bFilter [data-act="settings"]').first.click()
            admin.locator(".limitPanel summary").click()
            admin.locator('[data-act="reviewRollback"][data-id="0"]').click()
            admin.locator("#limitReview").wait_for()

        with actual_service(folder, backup, name="restarted") as (new_public, new_local, _, _):
            assert (public, local) == (new_public, new_local)
            with admin.expect_response(lambda r: r.url.endswith("/api/scene-limits") and
                                       r.request.method == "POST") as reply:
                admin.locator('[data-act="commitLimits"]').click()
            assert reply.value.status == 409 and second.scene_limits() == current
            downloads = []
            lab.on("download", lambda d: downloads.append(d.suggested_filename))
            lab.locator('#boardtools [data-act="exportBook"]').click()
            lab.get_by_text("公网门限或建议并发已更新", exact=False).wait_for()
            assert lab.locator("#limitStamp").is_hidden() and not lab.locator("#limitStamp").text_content()
            assert not downloads
            assert current["versionId"] in exported_name(lab)
            trial.reload()
            trial.locator('#bFilter [data-act="settings"]').first.click()
            assert trial.locator("#zfastF").input_value() == "10"
            assert trial.locator("#zmin").input_value() == "42"
            assert second.get(admin=True) == first.get(admin=True) == before
    print("PASS restored SQLite same revision, stale confirmation, CSV and trial preferences")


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
                open_offline_scenes(page, db)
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
            verify_current_limits_and_manual(browser, db, errors)
            verify_import_evidence(browser, db)
            shared_checks(browser, folder, errors)
            published_limit_checks(browser, folder / "limits", errors)
            restored_limit_checks(browser, folder / "restored", errors)
            assert not errors, errors
        finally:
            browser.close()


if __name__ == "__main__":
    run()
