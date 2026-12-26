"""Team AI browser contracts with a synthetic workspace, real TeamAI and no provider network.

Run with python -X utf8 qa/test_team_ai_ui.py. A page-local binding replaces the
authenticated HTTP adapter. Identity, HTTPS and navigation have separate tests.
"""

import argparse
import json
import os
from datetime import datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from uuid import uuid4

from playwright.sync_api import expect, sync_playwright
from test_ai_analysis import MARKUP_SAMPLE, SECRET, Protocol, check_markup, fixture_scope, populate

from team_ai import TeamAI
from team_state import TeamState

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"


class LocalProtocol(Protocol):
    def __init__(self):
        super().__init__()
        self.models.append("gpt-5.4-mini")
        self.calls = 0
        self.hold_receipt = False

    def __call__(self, provider, key, path, body=None, progress=None):
        doc, ref = super().__call__(provider, key, path, body, progress)
        if body is not None:
            self.calls += 1
            if self.hold_receipt:
                doc.pop("usage")
            ref = "fixture-" + uuid4().hex
        return doc, ref


def actor(uid, role="analyst", ai=True, control=False):
    return {
        "id": uid,
        "login": uid,
        "billing": uid,
        "name": uid,
        "role": role,
        "ai": ai,
        "export": role == "analyst",
        "session": uuid4().hex,
        "epoch": 1,
        "control": control,
        "admin": role == "admin",
        "verified": control,
    }


# Only business page selection and routing are synthetic. The two JS controllers,
# styles, scope builder, conversation store, accounting and provider parser are real.
SETUP = r"""
const esc=x=>String(x??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const LC_ADMIN=LAB_TEAM.control, LAB_SHARED={mode:'public',publicEntry:true,revision:()=>fixture.revision};
const S={view:'history'}, B7={picked:new Set(),cmpPage:1};
const rows=fixture.ids.map((key,i)=>({key,release:fixture.releases[i],input:4096,c:[1,2,4,8][i%4],path:i<4?'MA':'ASC',model:'fixture'}));
const v7rows=()=>rows, v7cmpRows=()=>rows, v7route=r=>r.path, v7short=String, v7disp=String, V7FIELDS=[];
let filtered=false;
const v7queryRows=()=>filtered?rows.slice(1):rows;
const paState={source:'baseline',axis:'c',slo:{mode:'off'},rules:{gain:10,delay:6},strict:false};
const paActive=[{group:{points:rows.slice(0,4)},levels:rows.slice(0,4).map(r=>({points:[{runId:r.key}],rep:{runId:r.key}}))}];
const baselineHeatmap={analysis:()=>({selected:false,ids:fixture.ids,scene:'path',sameG:false,tolerance:1,
    pairs:rows.slice(0,4).map((r,i)=>[r.key,rows[i+4].key])})};
const toast=msg=>document.querySelector('#notice').textContent=msg;
const render=()=>{
  const select=window.labAI?.enabled&&S.view==='history'?v7queryRows().map(labAI.queryCell).join(''):'';
  document.querySelector('#content').innerHTML='<div class="b7card"><div class="b7tablehead"></div>'+select+
    '</div><div class="hm-ops"></div><div class="pa-head"><div></div></div><div class="pa-tools"></div>';
};
const go=view=>{S.view=view;render()};
LAB_TEAM.post=async (path,data)=>{
  const res=await routeAI(path,data??{});
  if(res.err)throw Object.assign(Error(res.err),{status:res.status});
  return res.value;
};
"""


class Harness:
    def __init__(self, browser, store, screens):
        self.fixture = fixture_scope(store)
        self.browser = browser
        self.screens = screens
        self.protocol = LocalProtocol()
        self.team = TeamState(store, create=True)
        if os.name != "nt":
            # This isolated test exercises the UI, not platform credential storage.
            self.team.seal = self.team.unseal = lambda value: value
        self.service = TeamAI(self.team, self.protocol)
        self.errors = []
        self.requests = []

    def operation(self, p, path, data):
        prefix = "/api/team/ai/" if p["control"] else "/api/ai/"
        assert path.startswith(prefix)
        op = ("admin/" if p["control"] else "") + path[len(prefix) :]
        self.requests.append(op)
        try:
            return {"value": self.service.handle(p, op, data, lambda: True)}
        except Exception as exc:
            if not getattr(exc, "status", None):
                raise
            return {"err": str(exc), "status": exc.status}

    def page(self, p):
        page = self.browser.new_page(viewport={"width": 1440, "height": 900})
        page.set_default_timeout(12000)
        page.on("pageerror", lambda e: self.errors.append(str(e)))
        html = '<!doctype html><meta charset="utf-8"><div class="topright"></div><div id="content"></div><div id="notice"></div>'
        page.route(
            "**/*",
            lambda r: (
                r.fulfill(body=html, content_type="text/html")
                if r.request.url == "https://isolated.invalid/"
                else r.abort()
            ),
        )
        page.goto("https://isolated.invalid/")
        page.expose_function("routeAI", lambda path, data: self.operation(p, path, data))
        for name in ("styles.css", "ai_analysis.css", "scene_ai.css", "team_ai.css"):
            page.add_style_tag(path=SRC / name)
        page.add_script_tag(
            content=f"window.LAB_TEAM={json.dumps(p)};window.fixture={json.dumps(self.fixture)};"
        )
        page.add_script_tag(content=SETUP)
        for name in ("team_ai.js", "vendor/katex.min.js", "ai_markup.js", "scene_ai.js", "ai_analysis.js"):
            page.add_script_tag(path=SRC / name)
        page.evaluate("render()")
        assert not self.errors, self.errors
        return page

    def screen(self, page, name):
        if self.screens:
            self.screens.mkdir(exist_ok=True, parents=True)
            page.screenshot(path=self.screens / f"{name}.png")


def click(page, name):
    page.locator(f'[data-ta="{name}"]:visible').first.click()


def ai(page, name):
    page.locator(f'[data-ai="{name}"]:visible').first.click()


def fill(page, field, value):
    page.locator(f'#team-ai [name="{field}"]').fill(str(value))


def opening(page, name):
    page.evaluate("name=>labTeamAI.open(name)", name)
    expect(page.locator("#team-ai")).to_be_visible()
    expect(page.locator(".tai-error")).to_be_empty()


def set_price(page):
    # Fully synthetic ceilings and rates, independent of any live catalog.
    for name, val in {
        "source": "QA-only v1",
        "until": (datetime.now() + timedelta(days=3)).strftime("%Y-%m-%dT12:30"),
        "inputLimit": 400000,
        "outputLimit": 8192,
        "inputRate": "0.75",
        "cachedRate": "0.075",
        "outputRate": "4.50",
    }.items():
        fill(page, name, val)
    page.locator('input[name="verified"]').check()


def choose_model(p, model):
    fill(p, "secret", SECRET)
    click(p, "bind")
    p.locator('select[name="model"]').select_option(model)
    expect(p.locator('input[name="secret"]')).to_have_count(0)
    assert SECRET not in p.locator("#team-ai").inner_html()


def setup(h):
    p = h.page(actor("root", "admin", control=True))
    opening(p, "cost")
    click(p, "usage-tab:limits")
    for scope in ("team", "default", "shared", "test", "root"):
        p.locator('select[name="pool"]').select_option(scope)
        fill(p, "day", 7)
        fill(p, "month", 50)
        click(p, "set-limit")
        expect(p.locator('#team-ai [name="day"]')).to_have_value("7.00")
    click(p, "inherit")
    expect(p.locator('[data-ta="inherit"]')).to_be_disabled()
    click(p, "close")
    opening(p, "model")
    choose_model(p, "gpt-5.4-mini")
    p.locator('select[name="effort"]').select_option("high")
    set_price(p)
    h.screen(p, "team-model")
    click(p, "quote")
    expect(p.locator("#team-ai")).to_contain_text("$0.336864")
    assert h.protocol.calls == 0
    click(p, "test")
    expect(p.locator(".tai-proof")).to_contain_text("测试通过")
    assert h.protocol.calls == 2
    p.locator('select[name="effort"]').select_option("low")
    expect(p.locator('[data-ta="publish"]')).to_be_disabled()
    expect(p.locator('[data-ta="publish"]')).to_have_text("请先测试连接")
    click(p, "quote")
    click(p, "test")
    click(p, "publish")
    click(p, "activate")
    expect(p.locator(".tai-live")).to_contain_text("gpt-5.4-mini")
    expect(p.locator('[data-ta="publish"]')).to_have_text("当前配置已生效")
    expect(p.locator('[data-ta="publish"]')).to_be_disabled()
    click(p, "close")
    opening(p, "model")
    expect(p.locator('[data-ta="publish"]')).to_have_text("当前配置已生效")
    p.locator('select[name="effort"]').select_option("medium")
    expect(p.locator('[data-ta="publish"]')).to_have_text("请先测试连接")
    p.locator('select[name="effort"]').select_option("low")
    expect(p.locator('[data-ta="publish"]')).to_have_text("当前配置已生效")
    h.protocol.offline = True
    click(p, "catalog")
    expect(p.locator("#team-ai")).to_contain_text("目录读取失败")
    expect(p.locator('select[name="model"]')).to_have_value("gpt-5.4-mini")
    expect(p.locator('[data-ta="quote"]')).to_be_disabled()
    h.protocol.offline = False
    click(p, "provider:kimi")
    choose_model(p, "kimi-k2.7-code")
    expect(p.locator('select[name="effort"]')).to_have_value("fixed")
    expect(p.locator('select[name="effort"]')).to_be_disabled()
    click(p, "close")
    print("PASS budget pools, inheritance, GPT quote/test/proof/publish, stale catalog and Kimi mode")
    print("PASS model status distinguishes active, changed and tested candidates")
    return p


def ask(p, question, expected):
    p.locator("#ai-question").fill(question)
    ai(p, "send")
    expect(p.locator("#ai-dialog")).not_to_be_visible()
    expect(p.locator("#ai-body .ai-content")).to_have_count(expected)
    expect(p.locator("#ai-body img")).to_have_count(0)


def pause_preview(p):
    # Hold only the local preview reply to exercise cancellation/races without a model call.
    p.evaluate("""()=>{
      const original=LAB_TEAM.post;
      window.qaResumePreview=null;
      LAB_TEAM.post=async (path,data,...rest)=>{
        const reply=await original(path,data,...rest);
        if(path==='/api/ai/preview'){
          window.qaPreview={data,reply};
          await new Promise(resolve=>window.qaResumePreview=resolve);
        }
        return reply;
      };
      window.qaRestorePreview=()=>{
        LAB_TEAM.post=original;
        window.qaResumePreview();
      };
    }""")


def resume_preview(p):
    p.evaluate("qaRestorePreview()")


def direct_budget(h):
    admin = actor("root", "admin", control=True)
    def limits(day, month):
        h.service.handle(admin, "admin/limits",
                         dict(scope="default", dayMicros=day, monthMicros=month), lambda: True)
    limits(750000, 2000000)
    p = h.page(actor("auto-budget"))
    try:
        p.locator("[data-ai-id]").first.check()
        ai(p, "open")
        expect(p.locator('[data-ai="target"],[data-ai="temporary"],[data-ai-check="once"]')).to_have_count(0)
        p.locator(".ai-send-details summary").click()
        expect(p.locator("[data-ai-budget]")).to_have_text("$0.75")
        h.screen(p, "team-direct-details")
        pause_preview(p)
        before = h.protocol.calls
        starts = h.requests.count("start")
        p.locator("#ai-question").fill("取消尚未发送的请求")
        p.locator("#ai-question").press("Enter")
        p.wait_for_function("typeof qaResumePreview==='function'")
        quote = p.evaluate("qaPreview")
        assert quote["data"]["autoLimit"] and quote["reply"]["turnMicros"] == 750000
        expect(p.locator("#ai-live")).to_contain_text("核对范围和额度")
        expect(p.locator("#ai-dialog")).not_to_be_visible()
        assert h.protocol.calls == before
        previews = h.requests.count("preview")
        p.locator("#ai-question").evaluate(
            """el=>el.dispatchEvent(new KeyboardEvent('keydown',{key:'Enter',bubbles:true}))"""
        )
        assert h.requests.count("preview") == previews
        ai(p, "stop")
        expect(p.locator("#ai-body .ai-note")).to_contain_text("已取消发送")
        resume_preview(p)
        p.wait_for_timeout(200)
        assert h.requests.count("start") == starts and h.protocol.calls == before
        ask(p, "直接发送并保存", 1)
        ai(p, "new")
        expect(p.locator("#ai-body .ai-content")).to_have_count(0)
        ask(p, "独立新对话", 1)
        assert "直接发送并保存" not in json.dumps(h.protocol.requests[-1], ensure_ascii=False)
        ai(p, "history")
        expect(p.locator(".tai-history")).to_have_count(2)
        click(p, "close")
        limits(0, 2000000)
        before = h.protocol.calls
        p.locator("#ai-question").fill("额度不足仍保留草稿")
        ai(p, "send")
        expect(p.locator("#ai-body .ai-note")).to_contain_text("额度不足")
        expect(p.locator("#ai-question")).to_have_value("额度不足仍保留草稿")
        assert h.protocol.calls == before
    finally:
        p.close()
        limits(7000000, 50000000)
    print("PASS direct send, automatic budget, stop before dispatch and simple controls")


def conversation(h):
    p = h.page(actor("alice"))
    expect(p.locator('[data-ai="settings"]')).to_have_count(0)
    p.locator("[data-ai-id]").first.check()
    p.locator("[data-ai-id]").nth(1).check()
    p.evaluate("filtered=true;render()")
    ai(p, "open")
    expect(p.locator("#ai-dialog")).to_contain_text("筛选外")
    ai(p, "accept")
    before = h.protocol.calls
    expect(p.locator("#lab-ai .ai-range")).to_contain_text("基线查询 · 2 条")
    assert h.protocol.calls == before
    expect(p.locator('[data-ai="target"],[data-ai="temporary"],[data-ai-check="once"]')).to_have_count(0)
    ask(p, "本人独有问题", 1)
    expect(p.locator("#ai-body svg")).to_have_count(1)
    ask(p, "连续第二轮", 2)
    assert "本人独有问题" in json.dumps(h.protocol.requests[-1], ensure_ascii=False)
    ai(p, "again")
    expect(p.locator("#ai-body .ai-content")).to_have_count(3)
    assert "本人独有问题" not in json.dumps(h.protocol.requests[-1], ensure_ascii=False)
    expect(p.locator("#ai-dialog")).not_to_be_visible()
    ai(p, "history")
    expect(p.locator(".tai-history")).to_have_count(1)
    click(p, "pin:0")
    expect(p.locator("#team-ai h3")).to_have_text("置顶")
    click(p, "rename:0")
    fill(p, "title", "小样本 <img src=x>")
    click(p, "save-title:0")
    expect(p.locator(".ta-title")).to_have_text("小样本 <img src=x>")
    expect(p.locator("#team-ai img")).to_have_count(0)
    fill(p, "query", "仅此一题")
    click(p, "search")
    expect(p.locator(".tai-history")).to_have_count(0)
    fill(p, "query", "本人独有问题")
    click(p, "search")
    expect(p.locator(".tai-history")).to_have_count(1)
    h.screen(p, "team-history")
    click(p, "read:0")
    expect(p.locator("#team-ai")).not_to_be_visible()
    expect(p.locator("#ai-body svg")).to_have_count(2)
    ai(p, "ref:R01")
    expect(p.locator("#ai-dialog")).not_to_contain_text("基线查询原表")
    ai(p, "close")
    ask(p, "跨端续问", 3)
    ai(p, "hide")
    assert p.evaluate("labAI.selected()") == h.fixture["ids"][:2]
    p.evaluate("filtered=false;render()")
    ai(p, "open")
    ai(p, "new")
    expect(p.locator("#ai-body .ai-content")).to_have_count(0)
    ai(p, "hide")
    opening(p, "history")
    expect(p.locator(".tai-history")).to_have_count(1)
    click(p, "close")
    p.evaluate("labTeamAI.clear()")
    assert "本人独有问题" not in p.locator("body").inner_text()
    assert p.evaluate("localStorage.length+sessionStorage.length") == 0
    p.close()
    print(
        "PASS direct questions, regeneration, continuous history, edit/search and restored charts"
    )


def isolation(h):
    before = h.protocol.calls
    b = h.page(actor("bob"))
    opening(b, "history")
    expect(b.locator(".tai-history")).to_have_count(0)
    click(b, "close")
    assert b.evaluate("labTeamAI.open('cost');document.querySelector('#team-ai').open") is False
    b.close()
    visitor = h.page(actor("charlie", "visitor", False))
    assert visitor.evaluate("labTeamAI===null&&!labAI.enabled")
    visitor.close()
    shared = h.page(actor("shared:lab", "shared"))
    expect(shared.locator('[data-ai="history"]')).to_have_count(0)
    shared.locator("[data-ai-id]").first.check()
    ai(shared, "open")
    expect(shared.locator("#lab-ai")).to_contain_text("共享临时分析")
    ask(shared, "临时共享", 1)
    ai(shared, "hide")
    shared.close()
    assert h.protocol.calls == before + 2
    p = h.page(actor("alice", ai=False))
    expect(p.locator('[data-ai="open"]')).to_have_count(0)
    p.locator("[data-ai-id]").first.check()
    assert p.evaluate("labAI.selected().length") == 1
    opening(p, "history")
    expect(p.locator('[data-ta="pin:0"]')).to_have_count(0)
    click(p, "read:0")
    expect(p.locator("#ai-body .ai-content")).to_have_count(3)
    expect(p.locator("#ai-question")).to_have_count(0)
    ai(p, "history")
    click(p, "remove:0")
    expect(p.locator("#team-ai")).to_contain_text("删除历史会话")
    click(p, "confirm-delete")
    expect(p.locator(".tai-history")).to_have_count(0)
    assert h.protocol.calls == before + 2
    p.close()
    print("PASS private ownership, visitor, shared temporary mode and AI-off read/delete/summary selection")


def entrypoints(h):
    p = h.page(actor("alex", "engineer"))
    p.evaluate("B7.picked=new Set(fixture.ids.slice(0,2));go('compare')")
    ai(p, "open")
    ai(p, "range")
    expect(p.locator("#ai-dialog")).to_contain_text("第 2 项相对第 1 项")
    ai(p, "close")
    ask(p, "普通对比", 1)
    ai(p, "hide")
    before = h.protocol.calls
    p.evaluate("go('heatmap')")
    ai(p, "open")
    expect(p.locator("#ai-dialog")).to_contain_text("新增 6 条")
    p.keyboard.press("Escape")
    assert p.evaluate("B7.picked.size") == 2
    ai(p, "open")
    ai(p, "accept")
    expect(p.locator("#lab-ai")).to_contain_text("4 对")
    assert p.evaluate("B7.picked.size") == 8 and h.protocol.calls == before
    ask(p, "全图", 1)
    ai(p, "range")
    expect(p.locator("#ai-dialog")).to_contain_text("有效配对数")
    ai(p, "close")
    ai(p, "hide")
    p.evaluate("go('performanceAnalysis')")
    ai(p, "open")
    expect(p.locator("#lab-ai")).to_contain_text("1 组 · 4 条")
    ask(p, "性能分析", 1)
    p.evaluate("go('heatmap')")
    opening(p, "history")
    p.locator('[name="entry"]').select_option("performanceAnalysis")
    click(p, "search")
    click(p, "read:0")
    expect(p.locator("#lab-ai")).to_contain_text("1 组 · 4 条")
    ai(p, "new")
    expect(p.locator("#ai-dialog")).to_contain_text("8 条 · 4 对")
    ai(p, "close")
    assert p.evaluate("B7.picked.size") == 8
    ai(p, "history")
    expect(p.locator(".tai-history")).to_have_count(3)
    p.locator("[data-ta-pick]").first.check()
    click(p, "batch")
    click(p, "confirm-delete")
    expect(p.locator(".tai-history")).to_have_count(2)
    click(p, "delete-all")
    expect(p.locator("#team-ai")).to_contain_text("2 个会话")
    click(p, "confirm-delete")
    expect(p.locator(".tai-history")).to_have_count(0)
    p.close()
    print(
        "PASS ordinary comparison, independent map range confirmation, performance groups and history selection isolation"
    )


def two_devices(h):
    x = h.page(actor("two-devices"))
    y = h.page(actor("two-devices"))
    x.locator("[data-ai-id]").first.check()
    ai(x, "open")
    ask(x, "第一轮", 1)
    ai(x, "history")
    click(x, "pin:0")
    expect(x.locator("#team-ai h3")).to_have_text("置顶")
    click(x, "close")
    ask(x, "置顶后无需重开", 2)
    opening(y, "history")
    click(y, "read:0")
    expect(y.locator("#ai-body .ai-content")).to_have_count(2)
    ai(x, "history")
    click(x, "remove:0")
    expect(x.locator("#team-ai tbody td").first).to_have_text("2")
    ask(y, "另一设备新增", 3)
    click(x, "confirm-delete")
    expect(x.locator("#team-ai")).to_contain_text("上次确认未执行")
    expect(x.locator("#team-ai tbody td").first).to_have_text("3")
    click(x, "confirm-delete")
    expect(x.locator(".tai-history")).to_have_count(0)
    ai(y, "range")
    expect(y.locator("#lab-ai")).not_to_be_visible()
    expect(y.locator("#ai-dialog")).not_to_be_visible()
    x.close()
    y.close()
    print("PASS second-device restore, refreshed deletion counts and stale chart access")


def billing(h, admin):
    opening(admin, "cost")
    expect(admin.locator("#team-ai")).not_to_contain_text("本人独有问题")
    admin.locator('[name="subject"]').select_option("test")
    click(admin, "filter")
    expect(admin.locator(".tai-scroll tbody tr")).to_have_count(4)
    click(admin, "attempt:0")
    expect(admin.locator("#team-ai")).to_contain_text("QA-only v1")
    click(admin, "close")
    p = h.page(actor("fee-user"))
    p.locator("[data-ai-id]").first.check()
    ai(p, "open")
    h.protocol.hold_receipt = True
    p.locator("#ai-question").fill("不完整回执")
    ai(p, "send")
    expect(p.locator("#ai-body .ai-note")).to_contain_text("回执")
    h.protocol.hold_receipt = False
    expect(p.locator("#ai-question")).to_have_value("不完整回执")
    opening(p, "usage")
    expect(p.locator("#team-ai")).to_contain_text("待核")
    expect(p.locator('[data-ta="usage-tab:limits"]')).to_have_count(0)
    click(p, "attempt:0")
    expect(p.locator('[data-ta^="reconcile"]')).to_have_count(0)
    p.close()
    opening(admin, "cost")
    h.screen(admin, "team-cost")
    click(admin, "attempt:0")
    fill(admin, "billed", "0.02")
    fill(admin, "evidence", "fixture-reference-01")
    click(admin, "reconcile:0")
    click(admin, "settle")
    expect(admin.locator(".tai-scroll tbody tr").first).to_contain_text("$0.02")
    click(admin, "close")
    print("PASS private usage, admin filtering, pending receipt reconciliation and retained draft")


def model_change(h, admin):
    """A different provider must never inherit an existing conversation."""
    p = h.page(actor("team-switch"))
    p.locator("[data-ai-id]").first.check()
    ai(p, "open")
    ask(p, "旧型号的私有问题", 1)
    pause_preview(p)
    p.locator("#ai-question").fill("旧型号待发送")
    ai(p, "send")
    p.wait_for_function("typeof qaResumePreview==='function'")
    assert p.evaluate("qaPreview.reply.provider") == "gpt"
    opening(admin, "model")
    click(admin, "provider:kimi")
    choose_model(admin, "kimi-k2.6")
    admin.locator('[name="effort"]').select_option("disabled")
    admin.locator('[name="tools"]').uncheck()
    set_price(admin)
    before = h.protocol.calls
    click(admin, "quote")
    expect(admin.locator("#team-ai")).not_to_contain_text("回交")
    click(admin, "test")
    click(admin, "publish")
    click(admin, "activate")
    expect(admin.locator(".tai-live")).to_contain_text("Kimi")
    click(admin, "close")
    assert h.protocol.calls == before + 1
    resume_preview(p)
    expect(p.locator("#lab-ai")).to_contain_text("模型已变化")
    expect(p.locator("#ai-question")).to_have_count(0)
    assert h.protocol.calls == before + 1
    ai(p, "new")
    ai(p, "accept")
    expect(p.locator("#lab-ai")).to_contain_text("Kimi")
    ask(p, "新型号首问", 1)
    assert h.protocol.calls == before + 2
    ask(p, "再问一次", 2)
    assert h.protocol.calls == before + 3
    assert "旧型号" not in json.dumps(h.protocol.requests[-1], ensure_ascii=False)
    expect(p.locator("#lab-ai")).not_to_contain_text("工具调用")
    ai(p, "hide")
    p.close()
    opening(admin, "model")
    click(admin, "pause")
    click(admin, "suspend")
    expect(admin.locator(".tai-live")).to_contain_text("已暂停")
    click(admin, "close")
    print("PASS stale direct GPT preview, isolated Kimi direct-mode branch, one call per turn and pause")


def bundled(h):
    """Exercise the built shell and POST routes, replacing only the session boundary."""
    from io import BytesIO
    from types import SimpleNamespace
    from urllib.parse import urlsplit

    from serve_shared import make_app
    from team_gateway import Gateway
    from team_work import Work

    class FixtureGateway(Gateway):
        def __init__(self, who):
            self.state = h.team
            self.ai = h.service
            self.work = Work(h.team)
            self.origin = "https://isolated.invalid"
            self.who = dict(who, csrf=uuid4().hex)
            self.next_cleanup = float("inf")

        def principal(self, env, grant, control):
            return self.who, lambda: True

    def bench(who, view):
        gateway = FixtureGateway(who)
        admin = who["admin"]
        control = who["control"]
        prefix = (
            "/super-admin/manage"
            if control
            else "/super-admin"
            if admin
            else "/member"
            if who["id"].startswith("member:")
            else ""
        )
        app = make_app(
            h.team.store,
            ROOT / "dist",
            admin=control,
            publisher=admin and not control,
            remote=admin,
            gateway=gateway,
        )

        def respond(route):
            request = route.request
            url = urlsplit(request.url)
            if url.netloc != "isolated.invalid" or not url.path.startswith(prefix + "/"):
                return route.abort()
            data = request.post_data_buffer or b""
            env = {
                "REQUEST_METHOD": request.method,
                "QUERY_STRING": url.query,
                "PATH_INFO": url.path[len(prefix) :],
                "HTTP_HOST": url.netloc,
                "CONTENT_LENGTH": str(len(data)),
                "wsgi.input": BytesIO(data),
                "CONTENT_TYPE": request.headers.get("content-type", ""),
                "HTTP_ORIGIN": request.headers.get("origin", ""),
                "HTTP_X_LAB_CSRF": request.headers.get("x-lab-csrf", ""),
            }
            if admin:
                env["lab.super_admin"] = SimpleNamespace(csrf=gateway.who["csrf"])
            response = {}

            def start(status, headers):
                response.update(status=int(status[:3]), headers=dict(headers))

            response["body"] = b"".join(app(env, start))
            route.fulfill(**response)

        page = h.browser.new_page(viewport={"width": 1440, "height": 910})
        page.on("pageerror", lambda e: h.errors.append(str(e)))
        page.set_default_timeout(12000)
        page.route("**/*", respond)
        page.goto(gateway.origin + prefix + ("/admin.html" if control else "/index.html") + "?view=" + view)
        page.wait_for_function("window.labReady === true")
        return page

    panel = bench(actor("admin:qa", "admin", control=True), "published")
    panel.locator('.side [data-team-action="model"]').click()
    expect(panel.locator(".tai-live")).to_contain_text("gpt-5.4-mini")
    h.screen(panel, "bundle-admin")
    click(panel, "close")
    panel.locator('.side [data-team-action="cost"]').click()
    expect(panel.locator("#team-ai")).to_contain_text("额度设置")
    panel.close()
    reader = bench(actor("member:viewer"), "history")
    expect(reader.locator(".lab-page-head h1")).to_have_text("基线查询")
    expect(reader.locator("[data-ai-id]")).to_have_count(8)
    expect(reader.locator('[data-ai="settings"]')).to_have_count(0)
    expect(reader.locator("[data-tw-summary]")).to_have_count(1)
    reader.locator("[data-ai-id]").first.check()
    ai(reader, "open")
    prompt = reader.locator("#ai-body .tai-empty")
    expect(prompt).to_be_visible()
    assert "已选择" not in prompt.inner_text()
    assert prompt.evaluate("el=>getComputedStyle(el).marginTop") == "0px"
    assert reader.locator("#lab-ai .ai-range").is_visible()
    with patch.object(h.protocol, "reply", MARKUP_SAMPLE + "\n[[chart:1]]"):
        ask(reader, "集成页验证", 1)
    answer = reader.locator("#ai-body .ai-content")
    check_markup(answer)
    reader.locator("#ai-body").evaluate("el=>el.scrollTop=0")
    h.screen(reader, "bundle-member")
    ai(reader, "hide")
    expect(reader.locator('.topright [data-team-action="history"]')).to_have_count(0)
    reader.locator('.side [data-team-action="history"]').click()
    expect(reader.locator(".tai-history")).to_have_count(1)
    calls = h.protocol.calls
    click(reader, "read:0")
    expect(reader.locator("#ai-body svg")).to_have_count(1)
    reader.set_viewport_size({"width": 390, "height": 800})
    check_markup(answer)
    assert h.protocol.calls == calls
    assert reader.locator("#ai-body").evaluate("el=>el.scrollWidth<=el.clientWidth")
    reader.locator("#ai-body").evaluate("el=>el.scrollTop=0")
    h.screen(reader, "bundle-mobile")
    print("PASS bundled member response, 390px history replay with MathML and code, no new provider calls")
    ai(reader, "history")
    expect(reader.locator("#team-ai")).to_be_visible()
    assert reader.locator("#team-ai").evaluate("el=>el.scrollWidth<=el.clientWidth")
    click(reader, "close")
    ai(reader, "hide")
    reader.set_viewport_size({"width": 1440, "height": 910})
    reader.locator('.side [data-view="compare"]').click()
    reader.locator('[data-b7check="pick"]').nth(0).check()
    reader.locator('[data-b7check="pick"]').nth(1).check()
    ai(reader, "open")
    expect(reader.locator("#lab-ai")).to_contain_text("基线对比 · 2 条")
    ai(reader, "hide")
    ai(reader, "all")
    reader.locator("[data-heat-selection]").click()
    ai(reader, "open")
    expect(reader.locator("#lab-ai")).to_contain_text("8 条 · 4 对")
    ai(reader, "hide")
    reader.locator('.side [data-view="performanceAnalysis"]').click()
    reader.locator("[data-pa=multiOnly]").click()
    ai(reader, "open")
    expect(reader.locator("#lab-ai")).to_contain_text("2 组 · 8 条")
    ai(reader, "hide")
    reader.locator('.side [data-team-action="usage"]').click()
    expect(reader.locator("#team-ai")).to_contain_text("我的用量")
    reader.close()
    visitor = bench(actor("member:visitor", "visitor", ai=False), "history")
    expect(
        visitor.locator('[data-ai], [data-ai-id], [data-team-action="usage"], [data-team-action="history"]')
    ).to_have_count(0)
    visitor.close()
    for who in (
        actor("member:engineer", "engineer"),
        actor("admin:qa", "admin"),
        actor("shared:lab", "shared"),
    ):
        person = bench(who, "history")
        person.locator("[data-ai-id]").first.check()
        ai(person, "open")
        expect(person.locator("#lab-ai .ai-range")).to_contain_text("基线查询 · 1 条")
        if who["role"] == "shared":
            expect(person.locator('[data-team-action="history"]')).to_have_count(0)
        else:
            ai(person, "history")
            expect(person.locator(".tai-history")).to_have_count(0)
        person.close()
    print("PASS bundled LAB menus, all 4 roles, shared lab, actual 4 business scopes and 390px history")

    # Load the same bundled entry through each authenticated gateway. Only the
    # model transport is synthetic, including tool round-trips and receipts.
    from test_v130_service import SceneWire, REPO

    wire = SceneWire()
    wire.state = REPO
    h.service.transport = wire
    try:
        for who in (actor("member:scene"), actor("member:eng2", "engineer"),
                    actor("admin:qa", "admin"), actor("shared:lab", "shared"),
                    actor("member:visitor", "visitor", ai=False), actor("member:off", ai=False)):
            person = bench(who, "scenarioSelection")
            entry = person.locator('[data-act="sceneAI"]:visible')
            if not who["ai"]:
                expect(entry).to_have_count(0)
                person.close()
                continue
            entry.first.click()
            expect(person.locator(".sai-welcome")).to_be_visible()
            ai(person, "scene-start:3")
            person.locator("#ai-question").fill("请核对全仓分析")
            ai(person, "send")
            expect(person.locator("#ai-body .sai-trace")).to_have_count(1)
            person.locator('#ai-body [data-ai="scene-detail:0"]').click()
            expect(person.locator('#ai-dialog [data-ai="scene-plan"]')).to_have_count(int(who["admin"]))
            expect(person.locator('#ai-dialog [data-ai="scene-summary"]')).to_be_visible()
            if not who["admin"]:
                assert "example" not in json.dumps(wire.prompts[-1])
                assert not person.locator('#ai-dialog [data-ai^="ref:"]').count()
                with person.expect_download() as downloaded:
                    ai(person, "scene-summary")
                summary = downloaded.value.path().read_text(encoding="utf-8-sig")
                assert "example" not in summary and "R01" not in summary
                assert summary.split("下一步")[-1].strip() and "全仓代码分析" in summary
            ai(person, "close")
            ai(person, "hide")
            if who["role"] == "analyst":
                person.locator('.side [data-team-action="history"]').click()
                click(person, "read:0")
                expect(person.locator("#ai-body .sai-trace")).to_have_count(1)
                person.locator("#ai-question").fill("接上轮，继续核对")
                ai(person, "send")
                expect(person.locator("#ai-body .sai-trace")).to_have_count(2)
                assert "请核对全仓分析" in json.dumps(wire.prompts[-1], ensure_ascii=False)
            person.close()
    finally:
        h.service.transport = h.protocol
    print("PASS bundled scene assistant, authorized scopes, role-specific exports and saved continuation")


def main():
    expect.set_options(timeout=12000)
    parser = argparse.ArgumentParser()
    parser.add_argument("--screens", type=Path)
    parser.add_argument("--bundle", action="store_true", help="Also verify the existing dist build")
    args = parser.parse_args()
    with TemporaryDirectory() as folder, sync_playwright() as playwright:
        store = populate(folder)
        before = store.get(publisher=True)
        browser = playwright.chromium.launch(executable_path=os.environ.get("PLAYWRIGHT_CHROMIUM_EXECUTABLE"))
        h = Harness(browser, store, args.screens)
        try:
            admin = setup(h)
            if args.bundle:
                bundled(h)
            direct_budget(h)
            conversation(h)
            isolation(h)
            entrypoints(h)
            two_devices(h)
            billing(h, admin)
            model_change(h, admin)
            assert before == store.get(publisher=True)
            assert not h.errors, h.errors
        except Exception:
            print("ERRORS", h.errors, h.requests[-10:])
            for ctx in browser.contexts:
                for p in ctx.pages:
                    print("LAST VIEW", p.locator("body").inner_text()[-900:])
            raise
        finally:
            browser.close()
    print("TEAM_AI_UI_OK")


if __name__ == "__main__":
    main()
