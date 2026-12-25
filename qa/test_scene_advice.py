"""R20: browser controls, admin/public boundaries and versioned advice on isolated SQLite."""
import csv
import os
from pathlib import Path
from uuid import uuid4
from tempfile import TemporaryDirectory
from concurrent.futures import ThreadPoolExecutor

from playwright.sync_api import sync_playwright
from shared_store import SCENE_LOADS, InvalidWorkspace, WorkspaceConflict, WorkspaceStore, empty_workspace
from test_scene_selection import actual_service, fixture_pair, fixtures, publish


def command(store):
    current = store.scene_advice()
    return dict(revision=current["revision"], versionId=current["versionId"],
                workspaceRevision=store.get(admin=True)["revision"],
                limitVersionId=store.scene_limits()["versionId"])


def storage_checks(folder):
    fixtures(folder)
    store = WorkspaceStore(folder / "scenes.sqlite")
    before = store.get(admin=True)
    release = {a["runId"]: a["releaseId"] for a in before["workspace"]["baselineGovernance"]["active"]}
    entry = dict(scene="repair", goal="bulk", context="solo", c=48, g=48, releaseId=release["RUN-48"])
    change = dict(**command(store), entries=[entry])

    def reject(req):
        old = store.scene_advice(history=True)
        try:
            store.publish_scene_advice(req)
        except (InvalidWorkspace, WorkspaceConflict):
            assert store.scene_advice(history=True) == old
        else:
            raise AssertionError(req)

    for bad in (dict(c=True), dict(c=32), dict(g=0), dict(context="none"), dict(goal="other"), dict(scene="logs"),
                dict(releaseId="no-such-release"), dict(file="private"),
                dict(scene="repo", c=32, g=32, releaseId=release["SLOW"])):
        reject(dict(change, entries=[dict(entry, **bad)]))
    reject(dict(change, entries=[entry, entry]))
    for bad in (dict(revision=False), dict(versionId="other"), dict(limitVersionId="other"),
                dict(workspaceRevision=-1), dict(workspace={})):
        reject(dict(change, **bad))

    def send(_):
        try:
            store.publish_scene_advice(change, actor="QA-private")
            return True
        except WorkspaceConflict:
            return False
    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sum(pool.map(send, range(2))) == 1
    first = store.scene_advice()
    assert first["revision"] == 1 and first["entries"] == [entry]
    assert "history" not in first and "QA-private" not in str(first)
    assert WorkspaceStore(store.path).scene_advice() == first
    reject(dict(command(store), restoreFrom=0, restoreVersionId="other"))
    store.publish_scene_advice(dict(command(store), restoreFrom=0, restoreVersionId="default"))
    assert store.scene_advice()["entries"] == []
    restore = dict(command(store), restoreFrom=1, restoreVersionId=first["versionId"])
    reject(dict(restore, restoreVersionId="other"))
    store.publish_scene_advice(restore)
    assert store.scene_advice()["entries"] == [entry] and before == store.get(admin=True)
    assert store.scene_limits()["revision"] == 0
    stale = dict(command(store), entries=[])
    publish(store, "withdraw", ["RUN-48"])
    reject(stale)
    store.publish_scene_advice(dict(command(store), entries=[]))
    reject(dict(command(store), restoreFrom=1, restoreVersionId=first["versionId"]))
    print("PASS advice validation, concurrent writes, stale versions, restart, rollback and withdrawal")


def batch_fixture(folder):
    """One legacy publication with two levels and a second sample at the same C/G."""
    db = empty_workspace()
    for name, c, ratio in (("A", 48, 4), ("B", 64, 4), ("C", 48, 10)):
        suite, run = fixture_pair(name, c, total=ratio * c)
        suite["rows"][0].update(input_len=65536, output_len=1024, prefix_ratio=0.6, concurrency=c)
        run.update(published=True, publicationKind="fixed", releaseId="PUB-BATCH")
        run["values"].update(max_concurrency=c, ttft_p90=3000 if name == "C" else 1600,
                             tpot_p90=19, output_tps=c * 30, output_tps_per_card=c * 30 / 16)
        run["raw"].update(run["values"])
        db["suites"].append(suite)
        db["results"].append(run)
    store = WorkspaceStore(folder / "scenes.sqlite")
    store.save(0, db, admin=True, seed=True)
    cmd = dict(operation="migrate", runIds=[])
    preview = store.baseline(dict(cmd, action="preview"), admin=True)
    choices = [dict(runId=name, expectedReleaseId=None) for name in ("A", "B", "C")]
    store.baseline(dict(cmd, action="commit", choices=choices, revision=preview["revision"],
                        requestId=uuid4().hex, acknowledgedPending=[]), admin=True)
    refs = store.get()["sceneRefs"]
    assert refs == store.get(publisher=True)["sceneRefs"] and len(set(refs.values())) == 3
    assert {a["releaseId"] for a in store.get()["workspace"]["baselineGovernance"]["active"]} == {"PUB-BATCH"}
    return store


def check_sampling(folder):
    store = batch_fixture(folder)
    refs = store.get()["sceneRefs"]
    entry = dict(scene="repair", goal="bulk", context="auto", c=48, g=48, releaseId=refs["A"])

    def reject(**change):
        old = store.scene_advice(history=True)
        try:
            store.publish_scene_advice(dict(command(store), **change))
        except (InvalidWorkspace, WorkspaceConflict):
            assert old == store.scene_advice(history=True)
        else:
            raise AssertionError("Ambiguous or non-default evidence was published")

    for ref in ("PUB-BATCH", refs["C"], refs["B"]):
        reject(entries=[dict(entry, releaseId=ref)])
    first = store.publish_scene_advice(dict(command(store), entries=[entry]))
    store.publish_scene_advice(dict(command(store), entries=[]))
    # The reference is still active, but N/C=10 now wins on equal level counts.
    publish(store, "withdraw", ["B"])
    reject(entries=[entry])
    reject(restoreFrom=1, restoreVersionId=first["versionId"])
    publish(store, "withdraw", ["A"])
    assert store.get()["sceneRefs"] == {"C": refs["C"]}
    reject(entries=[entry])
    reject(entries=[dict(entry, releaseId="PUB-BATCH")])
    assert store.publish_scene_advice(dict(command(store), entries=[dict(entry, releaseId=refs["C"])]))["revision"] == 3


def check_batch_change(browser, folder):
    store = batch_fixture(folder)
    with actual_service(folder, store.path) as (public, local, _, _), browser.new_page() as p:
        p.set_default_timeout(8000)
        p.on("dialog", lambda d: d.accept())
        loc = p.locator
        p.goto(local + "/?view=scenarioSelection")
        loc('[data-act="bookMode"][data-id="supply"]').click()
        loc("#bSearch").fill("跨文件修复")
        for c, name in [(48, "A"), (64, "B")]:
            loc('#matrix [data-scene="repair"][data-goal="bulk"] .baction button').click()
            loc(f'#evidence [aria-label="将 {c} 设为建议并发"]').click()
            loc('#tools [data-act="deskApply"]').click()
            loc('[data-quick="publish"]').click()
            assert loc(".adviceItem").count() == 1 and f"→ {c} 并发" in loc(".adviceItem").inner_text()
            loc(".adviceItem input").check()
            loc('[data-quick="confirmAdvice"][value="publish"]').click()
            selected, = store.scene_advice()["entries"]
            assert selected["c"] == c and selected["releaseId"] == store.get()["sceneRefs"][name]
        previous = store.scene_advice(history=True)["history"][1]
        store.publish_scene_advice(dict(command(store), restoreFrom=1, restoreVersionId=previous["versionId"]))
        publish(store, "withdraw", ["A"])
        p.goto(public + "/?view=scenarioSelection")
        loc('[data-act="bookMode"][data-id="supply"]').click()
        loc("#bSearch").fill("跨文件修复")
        row = report(p)[1]
        assert row["建议并发"] == "—" and row["TTFT P90（s）"] == "3", row
    print("PASS legacy batch level change, sample revalidation, no rebinding after withdrawal")


def data(folder):
    db = empty_workspace()
    # C=16,24,32 and two deployments at C=16. Keep ratio=0 even when G is positive.
    for i, (model, c, g, tpot) in enumerate([
        ("DeepSeek-V4.1-Flash", 16, 0, 19), ("DeepSeek-V4-Flash", 16, 0, 26),
        ("DeepSeek-V4.1-Flash", 24, 0, 25), ("DeepSeek-V4-Flash", 32, 0, 21),
        ("DeepSeek-V4-Flash", 64, 0, 80), ("高度共享模型", 16, 1, 18),
        ("中等共享模型", 16, 4, 18), ("独立模型", 16, 16, 18),
    ]):
        suite, run = fixture_pair("Q-" + str(i), g, total=10 * c)
        suite["profile"].update(model=model, version="0.30.0" if "4.1" in model else "0.21.0",
                                device="Atlas 800I A3")
        suite["rows"][0].update(input_len=65536, output_len=1024, prefix_ratio=0, concurrency=c)
        run["values"].update(max_concurrency=c, ttft_p90=1600 + i, tpot_p90=tpot, output_tps=900-i,
                             output_tps_per_card=(900-i)/16, qps=3)
        run["raw"].update(run["values"])
        db["suites"].append(suite)
        db["results"].append(run)
    store = WorkspaceStore(folder / "choices.sqlite")
    store.save(0, db, admin=True, seed=True)
    publish(store, "publish", [r["id"] for r in db["results"]])
    return store


def screenshot(page, name):
    if os.getenv("LAB_SCENE_SCREENS"):
        page.screenshot(path=Path(os.environ["LAB_SCENE_SCREENS"]) / (name + ".png"))


def report(page):
    with page.expect_download() as file:
        page.locator('#boardtools [data-act="exportBook"]').click()
    with file.value.path().open(encoding="utf-8-sig", newline="") as stream:
        return list(csv.DictReader(stream))


def select_config(page, label):
    select = page.locator("#bConf")
    select.select_option(label=next(s for s in select.locator("option").all_inner_texts() if label in s))


def check_choices(browser, folder, errors):
    store = data(folder)
    before = store.get(admin=True)
    with actual_service(folder, store.path) as (public, _, _, _), browser.new_page(
            viewport={"width": 1560, "height": 950}, extra_http_headers={"X-Performance-LAB-Access": "guest"}) as p:
        p.set_default_timeout(5500)
        p.on("pageerror", lambda e: errors.append(e))
        writes = []
        p.on("request", lambda r: writes.append(r.method) if r.method != "GET" else None)
        assert p.goto(public + "/?view=scenarioSelection").ok
        loc = p.locator
        choices = ["auto", "none", "high", "quarter", "solo"]
        entry = loc("#globalContext")
        low = loc('[data-quick="context"][data-row="logs/fast"]')
        high = loc('[data-quick="context"][data-row="logs/bulk"]')
        for el in (entry, low, high):
            assert el.locator("option").evaluate_all("opts=>opts.map(o=>o.value)") == choices
        # Check that published workloads use the same definitions as the actual table.
        catalog = p.evaluate("""() => Object.fromEntries([...document.querySelector('#scene-selection').shadowRoot
          .querySelectorAll('#matrix tr:has(.bload)')].map(tr => {
            const key = tr.querySelector('[data-row]').dataset.row.split('/')[0];
            const parts = tr.querySelector('.bload').innerText.match(/[0-9]+K?/g);
            return [key, parts.map((v,i) => String(i===2 ? Number(v)/100 :
              v.endsWith('K') ? parseInt(v)*1024 : Number(v)))];
          }))""")
        assert catalog == {k: list(v) for k, v in SCENE_LOADS.items()}, catalog
        entry.select_option("quarter")
        assert "G 非整数" in loc('tr:has([data-row="clarify/fast"]) .baction').inner_text()
        entry.select_option("none")
        assert high.input_value() == low.input_value() == "none"
        bulk = loc('tr:has([data-quick="context"][data-row="logs/bulk"])')
        fast = loc('tr:has([data-quick="context"][data-row="logs/fast"])')
        level = bulk.locator(".bnum select")
        assert level.locator("option").all_inner_texts() == ["16", "24", "32"]
        assert fast.locator(".bnum").inner_text() == "16"
        loc("#bSearch").fill("日志诊断")
        screenshot(p, "按需求选配置")
        bulk.locator(".bmodel button").click()
        assert loc("#quickDialog tbody tr").count() == 2
        assert not any(k in loc("#quickDialog").inner_text() for k in
                       ("QA.xlsx", "Q-0", "TS-QA", "同配置看并发", "未通过门限", "请求速率"))
        screenshot(p, "同并发看配置")
        loc('#quickDialog button[data-quick="choose"]').click()
        assert "DeepSeek-V4-Flash" in bulk.locator(".bmodel").inner_text()
        assert "DeepSeek-V4.1-Flash" in fast.locator(".bmodel").inner_text()
        assert bulk.locator(".meas").first.inner_text() == "899.00"
        bulk.locator(".baction button").click()
        loc('#quickDialog [value="24"]').click()
        assert loc("#quickDialog tbody tr").count() == 1 and level.input_value() == "24"
        p.keyboard.press("Escape")
        level.select_option("32")
        assert "DeepSeek-V4-Flash" in bulk.locator(".bmodel").inner_text()
        assert fast.locator(".bnum").inner_text() == "16"
        rows = report(p)
        assert [r["目标并发"] for r in rows] == ["16", "32"]
        assert [r["实测前缀数量 G"] for r in rows] == ["0", "0"]
        low.select_option("high")
        assert high.input_value() == "none" and "高度共享模型" in fast.inner_text()
        entry.select_option("quarter")
        assert low.input_value() == "high" and high.input_value() == "quarter"
        assert "缺对应 G" in bulk.inner_text()
        bulk.locator(".bnum select").select_option("16")
        assert "中等共享模型" in bulk.inner_text()
        loc('[data-act="bookMode"][data-id="supply"]').click()
        assert low.input_value() == "high" and high.input_value() == "quarter"
        high.select_option("solo")
        assert low.input_value() == "high"
        loc('[data-quick="inherit"][data-row="logs/fast"]').click()
        assert low.input_value() == "quarter" and high.input_value() == "solo"
        loc('[data-quick="follow"]').click()
        assert low.input_value() == high.input_value() == "quarter"
        for width in (390, 768, 1085, 1216, 1440, 1680):
            p.set_viewport_size({"width": width, "height": 900})
            assert p.evaluate("document.documentElement.scrollWidth <= innerWidth"), width
        loc("#bSearch").clear()
        for mode in ("supply", "ask"):
            loc(f'[data-act="bookMode"][data-id="{mode}"]').click()
            for choice in choices:
                entry.select_option(choice)
                rows = report(p)
                assert len(rows) == 26 and "手动指定" not in str(rows)
                assert all(v == choice for v in loc("#matrix .contextCell select").evaluate_all(
                    "els=>els.map(e=>e.value)"))
                for r in rows:
                    g = r["实测前缀数量 G"]
                    if g == "—":
                        continue
                    c = int(r.get("目标并发", r.get("指标对应并发")))
                    assert int(g) == dict(auto=int(g), none=0, high=1, quarter=c/4, solo=c)[choice]
                if mode == "supply":
                    assert not loc(".baction :is([tabindex],a,button,svg)").count()
                    bulk.locator(".baction").click()
                    assert not loc("dialog[open],#work,#modal").count()
        assert not writes and before == store.get(admin=True)
        assert not p.evaluate("Object.keys(sessionStorage).some(k=>k.startsWith('performanceLAB.scene.'))")
    print("PASS five contexts, goal isolation, both tabs, matching, configuration switch, static results, 260 CSV rows")


def check_publication(browser, folder, errors):
    fixtures(folder)
    store = WorkspaceStore(folder / "scenes.sqlite")
    before = store.get(admin=True)
    with actual_service(folder, store.path) as (public, local, _, _), browser.new_page(
            viewport={"width": 1700, "height": 940}) as admin, browser.new_page(
            viewport={"width": 1700, "height": 940}, extra_http_headers={"X-Performance-LAB-Access": "lab"}) as guest:
        for page, base in ((admin, local), (guest, public)):
            page.set_default_timeout(6000)
            page.on("pageerror", lambda e: errors.append(e))
            page.on("dialog", lambda dialog: dialog.accept())
            assert page.goto(base + "/?view=scenarioSelection").ok
            page.locator('[data-act="bookMode"][data-id="supply"]').click()
            select_config(page, "模型甲")
            page.locator("#bSearch").fill("跨文件修复")
        assert not guest.locator('[data-quick="publish"]').count()
        assert not guest.locator(".staticResult :is(button,svg,a,[tabindex])").count()
        result = guest.locator(".staticResult").first
        background = result.evaluate("el => getComputedStyle(el).backgroundColor")
        result.hover()
        assert result.evaluate("el => getComputedStyle(el).backgroundColor") == background
        assert result.evaluate("el => getComputedStyle(el).cursor") == "default"
        result.click()
        guest.keyboard.press("Enter")
        assert not guest.locator("#quickDialog,#work,#modal").count()
        loc = admin.locator
        loc('#matrix [data-scene="repair"][data-goal="bulk"] .baction button').click()
        loc('#evidence [aria-label="将 48 设为建议并发"]').click()
        loc('#tools [data-act="deskApply"]').click()
        assert "手动指定" in loc("#matrix").inner_text()
        assert store.scene_advice()["revision"] == 0
        loc('[data-quick="publish"]').click()
        assert loc(".adviceItem input:enabled").count() == 1, loc("#quickDialog").inner_text()
        loc(".adviceItem input").check()
        screenshot(admin, "发布建议并发")
        loc('[data-quick="confirmAdvice"][value="publish"]').click()
        assert store.scene_advice()["revision"] == 1, loc("#adviceError").all_inner_texts()
        # Stale page must refresh before export.
        exported = []
        guest.on("download", lambda d: exported.append(d.suggested_filename))
        guest.locator('#boardtools [data-act="exportBook"]').click()
        guest.get_by_text("公网门限或建议并发已更新", exact=False).wait_for()
        assert guest.locator("#limitStamp").is_hidden() and not guest.locator("#limitStamp").text_content()
        assert not exported
        guest.locator('[data-act="bookMode"][data-id="supply"]').click()
        select_config(guest, "模型甲")
        guest.locator("#bSearch").fill("跨文件修复")
        cells = guest.locator("#matrix .bnum")
        assert cells.all_inner_texts() == ["—", "48"], cells.all_inner_texts()
        assert "手动指定" not in guest.locator("#workspace").inner_text()
        guest.locator('[data-quick="online"]').check()
        assert "240 人" in cells.last.inner_text()
        guest.locator("#toast.on").wait_for(state="detached")
        screenshot(guest, "按资源查承载")
        rows = report(guest)
        assert "手动指定" not in str(rows) and rows[1]["指标对应并发"] == "48"
        assert rows[1]["实测前缀数量 G"] == "48" and rows[1]["输出吞吐（Token/s）"] == "1440"
        guest.locator("#globalContext").select_option("solo")
        assert cells.last.inner_text() == "—"
        guest.locator("#globalContext").select_option("auto")
        assert "48" in cells.last.inner_text()
        loc('[data-quick="publish"]').click()
        loc('[data-quick="confirmAdvice"][value="restore"]').click()
        assert store.scene_advice()["entries"] == [] and store.scene_advice()["revision"] == 2
        assert store.get(admin=True) == before and store.scene_limits()["revision"] == 0
        # Re-publish the still valid version, then withdraw its exact baseline.
        old = store.scene_advice(history=True)["history"][1]
        store.publish_scene_advice(dict(command(store), restoreFrom=1, restoreVersionId=old["versionId"]))
        publish(store, "withdraw", ["RUN-48"])
        assert store.scene_advice()["revision"] == 3
        guest.reload()
        guest.locator('[data-act="bookMode"][data-id="supply"]').click()
        select_config(guest, "模型甲")
        guest.locator("#bSearch").fill("跨文件修复")
        assert cells.last.inner_text() == "—" and report(guest)[1]["指标对应并发"] != "48"
    print("PASS admin level selection, explicit publish, stale CSV, read-only projection, online estimate, rollback")


def run():
    with TemporaryDirectory() as d, sync_playwright() as pw:
        folder = Path(d)
        errors = []
        browser = pw.chromium.launch(executable_path=os.getenv("PLAYWRIGHT_CHROMIUM_EXECUTABLE") or None)
        try:
            storage_checks(folder / "storage")
            check_sampling(folder / "sampling")
            check_batch_change(browser, folder / "batch")
            check_choices(browser, folder / "demand", errors)
            check_publication(browser, folder / "publish", errors)
            assert not errors, errors
        finally:
            browser.close()


if __name__ == "__main__":
    run()
