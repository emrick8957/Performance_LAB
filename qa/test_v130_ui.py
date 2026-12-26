"""Three open-ended entry points against the built LAB app, real local API, simulated provider."""
import json
import os
from pathlib import Path
import re
import sys
from tempfile import TemporaryDirectory
import threading

from playwright.sync_api import sync_playwright, expect

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "qa")]
from shared_store import WorkspaceStore
from test_scene_selection import fixtures
from test_ai_analysis import server, bind, click
from test_v130_service import REPO, SceneWire, limits


def exercise_page(browser, path, empty=False):
    if not empty:
        fixtures(path)
    store = WorkspaceStore(path / "scenes.sqlite")
    before = store.get(publisher=True)
    wire, errors = SceneWire(), []
    with server(store, wire) as (url, _), browser.new_page(viewport=dict(width=1470, height=920)) as page:
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.set_default_timeout(9000)

        def screen(name):
            if os.getenv("LAB_QA_EVIDENCE"):
                page.screenshot(path=Path(os.environ["LAB_QA_EVIDENCE"]) / (name + ".png"), animations="disabled")

        def send(question, state, n, answer, wait=False):
            wire.state, wire.answer = state, answer
            page.locator("#ai-question").fill(question)
            if wait:
                wire.delay = threading.Event()
            try:
                click(page, "send")
                if wait:
                    notice = page.locator("#ai-live .ai-wait")
                    expect(notice).to_contain_text("请保留当前页面，结果返回后再继续。")
                    expect(notice.locator("[data-ai-elapsed]")).to_have_text(re.compile(r"[1-9]\d* 秒"))
                    expect(page.locator("#ai-question")).to_be_disabled()
                    screen("02_等待模型答复")
            finally:
                if wait:
                    wire.delay.set()
                    wire.delay = None
            expect(page.locator("#ai-body .ai-content")).to_have_count(n)
            expect(page.locator("#ai-live")).to_have_count(0)
            expect(page.locator("#ai-body")).to_contain_text(answer)
            assert wire.prompts[-1]["input"][-1]["content"] == question

        def download(name):
            with page.expect_download() as info:
                click(page, "scene-" + name)
            item = info.value
            assert item.failure() is None
            value = item.path().read_text(encoding="utf-8-sig")
            assert "QA-private" not in value and "BL-" not in value
            return value

        try:
            page.goto(url + "/?view=history")
            bind(page)
            page.goto(url + "/?view=scenarioSelection")
            page.locator('[data-act="sceneAI"]:visible').first.click()
            expect(page.locator(".sai-welcome")).to_be_visible()
            screen("00_无基线" if empty else "01_入口")
            click(page, "scene-start:0")
            assert not wire.prompts and page.locator("#ai-question").input_value()
            if empty:
                send("不懂并发，只知道法务在查合同。", {}, 1, "他们通常等第一句话，还是等整篇答案？")
                assert not json.loads(wire.prompts[0]["input"][1]["content"])["availableRecords"]
                print("PASS zero records and novice guidance")
                return
            click(page, "scene-start:1")
            assert not wire.prompts
            send("查制度和合同，怎么知道该测什么？", {}, 1,
                 "先看一次实际操作。坐席是等第一行出来，还是需要等完整答复再转述？", True)
            click(page, "scene-suggest:0")
            assert len(wire.prompts) == 1
            doc = dict(scenes=["doc"], c=100, i=16384, o=1024, f=2, t=50)
            send("先看第一行。长文档 16K/1K，100 并发，首字 2 秒，每字 50 毫秒。", doc,
                 2, "当前没有同档证据，先按目标负载补测。")
            click(page, "scene-detail:1")
            expect(page.locator("#ai-dialog")).to_contain_text("100 并发")
            screen("03_按需求选配置")
            assert "100 并发" in download("summary")
            click(page, "close")
            click(page, "new")
            click(page, "scene-start:2")
            coverage = dict(scenes=["fn", "inline", "review", "repair", "repo"], cards=32, f=5, t=20)
            send("32 卡想覆盖五项编程任务，首字 5 秒、逐字 20 毫秒。", coverage, 1,
                 "逐项核对后再决定优先补测哪些任务。")
            click(page, "scene-detail:0")
            expect(page.locator("#ai-dialog")).to_contain_text("行内补全")
            screen("04_按资源查覆盖")
            click(page, "scene-edit")
            page.locator("#sai-t").fill("22")
            count = len(wire.prompts)
            click(page, "scene-evaluate")
            expect(page.locator('[data-ai="scene-apply"]')).to_be_visible()
            assert "22 ms" in download("plan")
            page.locator('#ai-dialog [data-ai="scene-detail:0"]').click()
            assert "20 ms" in download("plan")
            assert count == len(wire.prompts)
            click(page, "close")
            send("改成只查全仓，最多24卡，模型甲不换。", REPO, 2, "只保留全仓代码分析，按新上限重新核查。")
            assert json.loads(wire.prompts[-1]["input"][1]["content"])["previous"]["cards"] == 32
            click(page, "scene-detail:1")
            expect(page.locator("#ai-dialog")).to_contain_text("24 卡")
            assert "行内补全" not in download("summary")
            click(page, "close")
            # Hold the next scope open. A fast send must never continue the 24-card session.
            held = []
            count = len(wire.prompts)
            page.locator("#ai-question").fill("保留草稿")
            page.route("**/api/ai/scope", lambda route: held.append(route))
            for failure in (True, False):
                with page.expect_request("**/api/ai/scope"):
                    click(page, "new")
                expect(page.locator("#ai-body[role=status]")).to_contain_text("正在准备新对话")
                expect(page.locator('#lab-ai [data-ai="send"], #ai-question')).to_have_count(0)
                assert len(held) == 1 and len(wire.prompts) == count
                if failure:
                    held.pop().fulfill(status=503, json={"error": "范围读取失败"})
                    expect(page.locator("#ai-body .ai-content")).to_have_count(2)
                else:
                    held.pop().continue_()
                    expect(page.locator(".sai-welcome")).to_be_visible()
                expect(page.locator("#ai-question")).to_have_value("保留草稿")
            page.unroute("**/api/ai/scope")
            send("保留 DeepSeek-R1 名称，按一张卡试算。",
                 dict(REPO, cards=1, model="DeepSeek-R1", config="R01", window="R2 夜间"),
                 1, "核查手选条件。")
            assert len(wire.prompts) == count + 1
            assert not json.loads(wire.prompts[-1]["input"][1]["content"]).get("previous")
            print("PASS scene restart blocks stale sends, preserves draft and clears prior conditions")
            click(page, "scene-detail:0")
            exported = download("summary")
            assert "DeepSeek-R1" in exported and "R2 夜间" in exported
            assert "R01" not in exported and "配置依据" not in exported
            assert "R01" in download("plan")
            print("PASS model and window labels retained, only plan includes the record ID")
            click(page, "close")
            click(page, "new")
            click(page, "scene-start:3")
            state = dict(REPO, original_cards=32, once=True, goal="unknown")
            send("全仓从 32 卡减到 24 卡，只能测一次，型号甲不换，还没决定要证明什么。", state,
                 1, "先查原配置有没有可复用对照，验证目的仍待确认。")
            send("别再问了，实际只有16卡。", dict(state, cards=16, stopped=True),
                 2, "按 16 卡核对，保留一次测试的限制。")
            expect(page.locator('[data-ai="scene-suggest:0"]')).to_have_count(0)
            click(page, "scene-detail:1")
            expect(page.locator("#ai-dialog")).to_contain_text("16 卡")
            screen("05_减卡与替代")
            assert "16 卡" in download("summary")
            click(page, "close")
            page.set_viewport_size(dict(width=390, height=844))
            expect(page.locator("#lab-ai")).to_be_visible()
            assert page.locator("#lab-ai").evaluate("el=>el.scrollWidth<=el.clientWidth+1")
            screen("06_窄屏")
            # A separate limits publication must be recoverable without a page reload.
            limits(store)
            count = len(wire.prompts)
            page.locator("#ai-question").fill("保留我的草稿")
            click(page, "new")
            expect(page.locator("#lab-ai .ai-range")).to_contain_text("门限 v1")
            expect(page.locator("#ai-question")).to_have_value("保留我的草稿")
            assert count == len(wire.prompts)
            send("请按新门限分析。", REPO, 1, "新门限已经生效。")
            assert json.loads(wire.prompts[-1]["input"][1]["content"])["limits"]["fastF"] == 9.75
            assert not errors, errors
            print("PASS live local API, three starts, cross-task continuation, clock, trials and downloads")
        except Exception:
            print(errors, page.locator("body").inner_text()[-1300:])
            screen("debug")
            raise
        finally:
            assert store.get(publisher=True) == before
            assert not errors, errors


if __name__ == "__main__":
    expect.set_options(timeout=9000)
    with sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path=os.environ.get("PLAYWRIGHT_CHROMIUM_EXECUTABLE"))
        try:
            for empty in (False, True):
                with TemporaryDirectory() as folder:
                    exercise_page(browser, Path(folder), empty)
        finally:
            browser.close()
