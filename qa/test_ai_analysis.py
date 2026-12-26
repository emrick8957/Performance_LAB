"""V1.2.0. Real LAB, HTTP, SQLite and browser. No network provider or private fixture."""

import io
import json
import os
import subprocess
import sys
import threading
import time
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from uuid import uuid4
from wsgiref.simple_server import make_server, WSGIRequestHandler

from playwright.sync_api import sync_playwright, expect

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import ai_provider
import ai_service
from ai_scope import AIError, batch_labels, build_scope, compact, compute, digest
from shared_store import WorkspaceStore, empty_workspace
from serve_shared import make_app
from test_baseline_query_fields import fixture_pair, publish

MA, ASC = "MA_SERVICE", "ASCEND_NATIVE"
GPT = "gpt-6.2-sol"
SECRET = "synthetic-key-for-test"

# Reproduce the reported formatting using synthetic replies only. These strings
# never become workspace records or replace the numbers used by the chart tool.
BARS = "TTFT  " + "█" * 37 + "  729.71%\nTPOT  █████   97.00%\n      └───┘\n       100%"
MARKUP_SAMPLE = (
    "## 性能指标示例\n依据 R01\n```text\n" + BARS + "\n```\n"
    r"""单卡输出吞吐
\[
2776.95 \div 24 = 115.71\ \text{Token/s/card}
\]
单请求完成时间估算
\[
T_{\text{request}}\approx TTFT+(1024-1)\times TPOT
\]"""
)
LITERAL = "  R01  [[chart:1]] **literal** $x$\n\n    <img src=x>"
MARKUP_PARTIAL = MARKUP_SAMPLE + "\n~~~text\n" + LITERAL
MARKUP_REPLY = MARKUP_PARTIAL + r"""
~~~
行内 `R01  [[chart:1]] $x$` 和 \(\text{R01}\)，以及 $x^2$。
$$\frac{a}{b}$$
| 项目 | 单位 |
| --- | --- |
| TTFT | ms |
[[chart:1]]
<img src=x onerror=alert(1)>
\[
T_unfinished

## 后续段落
\[97.00% + 2.00\% = 99.00%\]
费用 $5 和 $10，保留原文 \(\unknownLAB{a}\)"""


def populate(folder, lengths=(4096,), concurrencies=(1, 2, 4, 8), mixed_rates=False):
    db = empty_workspace()
    for route in (MA, ASC):
        for length in lengths:
            for x in concurrencies:
                rate = 2 if mixed_rates and x == 1 else 0
                suite, run = fixture_pair(f"{route}-{length}-{x}", 1, rate=rate, route=route, total=4 * x)
                suite["profile"].update(model="example", version="0.34.0", quant="FP16", parallel="TP8")
                suite["rows"][0].update(input_len=length, output_len=1024, concurrency=x, prefix_ratio=0)
                run["values"].update(
                    max_concurrency=x,
                    ttft_p90=80 if route == MA else 100,
                    tpot_p90=12,
                    total_tps=x * (110 if route == MA else 100),
                )
                db["suites"].append(suite)
                db["results"].append(run)
    store = WorkspaceStore(Path(folder) / "workspace.sqlite")
    store.save(0, db, admin=True, seed=True)
    publish(store, "publish", [r["id"] for r in db["results"]])
    return store


def fixture_scope(store):
    snapshot = store.get(publisher=True)
    active = snapshot["workspace"]["baselineGovernance"]["active"]
    return dict(
        entry="history",
        revision=snapshot["revision"],
        ids=[r["runId"] for r in active],
        releases=[r["releaseId"] for r in active],
    )


@contextmanager
def server(store, transport, publisher=True):
    class Quiet(WSGIRequestHandler):
        def log_message(self, *args):
            pass

    service = ai_service.Service(store, transport)
    with patch.object(ai_service, "Service", return_value=service):
        app = make_app(store, ROOT / "dist", publisher=publisher)
    with make_server("127.0.0.1", 0, app, handler_class=Quiet) as wsgi:
        thread = threading.Thread(target=wsgi.serve_forever, daemon=True)
        thread.start()
        try:
            yield "http://127.0.0.1:" + str(wsgi.server_port), service
        finally:
            wsgi.shutdown()
            thread.join(3)


class Protocol:
    """Exercise both wire formats, including server-only tool continuation."""

    def __init__(self):
        self.requests = []
        self.catalogs = 0
        self.models = [GPT, "gpt-5.4", "gpt-unlisted", "text-embedding-3"]
        self.wait = None
        self.offline = False
        self.reply = "## 测试回答\n依据 R01\n\n[[chart:1]]\n<img src=x onerror=alert(1)>"
        self.pause_stream = None

    def __call__(self, provider, key, path, body=None, progress=None):
        assert key == SECRET
        gpt = provider == "gpt"
        if body is None:
            assert path == "/v1/models"
            self.catalogs += 1
            if self.offline:
                raise AIError("目录超时", 502)
            names = self.models if gpt else ["kimi-k2.6", "kimi-k3", "kimi-k2.7-code"]
            return {"data": [dict(id=name) for name in names]}, "directory"
        assert all(x not in compact(body) for x in ["QA.xlsx", "TS-QA-", "BL-", SECRET, MA + "-", ASC + "-"])
        assert path == ("/v1/responses" if gpt else "/v1/chat/completions")
        if gpt:
            assert not body["store"]
            if body["model"] == GPT:
                assert body["reasoning"]["effort"] == "xhigh"
        elif body["model"] == "kimi-k2.6":
            assert body["thinking"] == {"type": "disabled"}
        messages = body["input" if gpt else "messages"]
        first = messages[-1].get("role") == "user"
        probe = not progress
        if first and not probe:
            self.requests.append(json.loads(compact(body)))
            if self.wait:
                self.wait.wait(6)
        uses_tools = bool(body.get("tools"))
        if not first:
            if gpt:
                assert messages[-1]["type"] == "function_call_output"
            else:
                assert messages[-1]["role"] == "tool" and messages[-2]["reasoning_content"] == "private"
        text = "7" if probe else self.reply
        name = "lab_probe" if probe else "lab_chart"
        args = dict(value=7) if probe else dict(ids=[], x="c", y="total", title="吞吐量", kind="line")
        doc = dict(model=body["model"], usage={"input_tokens": 112, "output_tokens": 18})
        call = first and uses_tools
        if progress and not call:
            if self.pause_stream:
                cut, resume = self.pause_stream
                progress(text[:cut])
                resume.wait(20)
                progress(text[cut:])
            else:
                progress(text)
        if gpt:
            item = (
                dict(type="function_call", call_id="call", name=name, arguments=compact(args))
                if call
                else dict(type="message", content=[dict(type="output_text", text=text)])
            )
            doc.update(status="completed", output=[item])
        else:
            msg = dict(role="assistant", content="" if call else text)
            if call:
                msg.update(
                    reasoning_content="private",
                    tool_calls=[
                        dict(id="call", type="function", function=dict(name=name, arguments=compact(args)))
                    ],
                )
            doc.update(choices=[dict(finish_reason="tool_calls" if call else "stop", message=msg)])
        return doc, "fixture"


def denial(fn):
    try:
        fn()
    except AIError:
        return
    raise AssertionError("Invalid input accepted")


def stream_test():
    chunks = [
        {
            "model": "kimi-k3",
            "choices": [
                {
                    "delta": {
                        "reasoning_content": "private",
                        "tool_calls": [
                            {
                                "index": 0,
                                "id": "tool",
                                "function": {"name": "lab_probe", "arguments": '{"value":'},
                            }
                        ],
                    }
                }
            ],
        },
        {
            "choices": [
                {
                    "delta": {"tool_calls": [{"index": 0, "function": {"arguments": "7}"}}]},
                    "finish_reason": "tool_calls",
                }
            ]
        },
        {"choices": [], "usage": {"completion_tokens": 8}},
    ]
    seen = []
    wire = "".join("data: " + compact(d) + "\n\n" for d in chunks) + "data: [DONE]\n"
    doc = ai_provider.read_stream(io.BytesIO(wire.encode()), "kimi", seen.append)
    assert not seen and doc["usage"]["completion_tokens"] == 8
    _, calls, cont = ai_provider.unpack("kimi", doc)
    assert calls == [("tool", "lab_probe", '{"value":7}')] and cont[0]["reasoning_content"] == "private"
    denial(lambda: ai_provider.read_stream(io.BytesIO(b"data: [DONE]\n"), "gpt", seen.append))
    for effort in ("low", "high", "max"):
        assert (
            ai_provider.payload(dict(provider="kimi", model="kimi-k3", effort=effort), [], [], True)[
                "reasoning_effort"
            ]
            == effort
        )
    assert "thinking" not in ai_provider.payload(
        dict(provider="kimi", model="kimi-k2.7-code", effort="fixed"), [], [], True
    )
    assert "reasoning" not in ai_provider.payload(
        dict(provider="gpt", model="gpt-unlisted", effort="auto"), [], [], True
    )
    pages = [{"has_more": True, "last_id": "p1", "data": [{"id": "gpt-5.4"}]}, {"data": [{"id": GPT}]}]

    def feed(*args):
        return pages.pop(0), ""

    assert len(ai_provider.catalog("gpt", SECRET, feed)) == 2 and not pages
    print(
        "PASS Kimi segmented SSE, thinking, reasoning, private tool handoff, catalog pagination and incomplete GPT stream"
    )


def batch_test():
    imports = [dict(id=k, suiteId="suite", file="results.xlsx") for k in ("first", "second")]
    runs = {
        str(i): dict(suiteId="suite", importId=k, file="results.xlsx")
        for i, k in enumerate(("first", "first", "second", None, None, "missing"))
    }
    runs["6"] = dict(suiteId="wrong", importId="first", file="results.xlsx")
    refs = {k: "R" + k for k in runs}
    labels = batch_labels(imports, runs, refs)
    assert list(labels.values()) == ["B1", "B1", "B2", "待核-R3", "待核-R4", "待核-R5", "待核-R6"]
    material = dict(records=[dict(id=refs[k], batch=labels[k], qps=10 + int(k)) for k in runs])
    stats = compute(material, "lab_slice", dict(group="batch", ids=[], metrics=["qps"]), [])
    assert len(stats) == 6 and stats["B1"]["qps"]["mean"] == 10.5 and stats["B2"]["qps"]["mean"] == 12
    assert all(v["qps"]["count"] == 1 for k, v in stats.items() if k != "B1")
    print("PASS same file across imports, shared import, missing and mismatched batch ownership")


def check_reopen(store, active):
    # A new interpreter has no access to the service's in-memory account cache.
    code = """
import sys
from pathlib import Path
sys.path[:0] = [sys.argv[1], sys.argv[1] + '/qa']
from test_ai_analysis import Protocol, SECRET, WorkspaceStore, ai_service, digest
service = ai_service.Service(WorkspaceStore(Path(sys.argv[2])), Protocol())
actor = digest('QA')
assert service.handle(actor, 'preferences', {})['active'] == sys.argv[3]
assert not service.handle(digest('other'), 'preferences', {})['bindings']
if sys.argv[3]:
    assert service.account(actor)['bindings']['gpt']['key'] == SECRET
else:
    assert not service.account(actor)['bindings']
"""
    subprocess.run([sys.executable, "-B", "-X", "utf8", "-c", code, ROOT, store.path, active],
                   check=True, timeout=25)


def credential_replace_test():
    with TemporaryDirectory() as folder:
        target = Path(folder) / "synthetic"
        target.write_bytes(b"old")
        replace = os.replace
        errors = []
        for code in (5, 32, 33, 112):
            failure = OSError()
            failure.winerror = code
            errors.append(failure)

        def busy(src, dst):
            if pending:
                raise pending.pop(0)
            replace(src, dst)

        pending = errors[:3]
        with patch.object(ai_service.os, "replace", side_effect=busy) as call:
            ai_service.save_encrypted(target, b"updated")
            assert call.call_count == 4 and target.read_bytes() == b"updated"
        for exc, attempts in ((errors[0], 6), (errors[-1], 1)):
            with patch.object(ai_service.os, "replace", side_effect=exc) as call:
                try:
                    ai_service.save_encrypted(target, b"discard")
                except AIError as error:
                    assert error.status == 503 and str(target) not in str(error)
                else:
                    raise AssertionError("Failed write reported success")
                assert call.call_count == attempts
            assert target.read_bytes() == b"updated" and list(target.parent.iterdir()) == [target]
    print("PASS credential replace retry, bounded failure, unrelated IO error and original file retained")


def backend_test(store):
    transport = Protocol()
    service = ai_service.Service(store, transport)
    actor = digest("QA")

    def api(op, **kw):
        return service.handle(actor, op, kw)

    intent = fixture_scope(store)
    scope = build_scope(store, intent)
    raw = scope["material"]
    assert len(raw["fields"]) == 24 and len(raw["records"]) == 8
    assert {r["rate"] for r in raw["records"]} == {0}
    assert not any(x in compact(raw) for x in (SECRET, "TS-QA-", "QA.xlsx", "BL-"))
    for patch_ in [
        dict(ids=["not-published"]),
        dict(ids=intent["ids"] * 2),
        dict(revision=-1),
        dict(releases=[]),
        dict(entry="heatmap", scene="path", pairs=[]),
    ]:
        denial(lambda: build_scope(store, {**intent, **patch_}))
    denial(lambda: compute(raw, "lab_slice", dict(group="", metrics=["qps"], ids=["R90"]), []))
    denial(lambda: compute(raw, "lab_delta", dict(ids=["R01", "R01"], metrics=["qps"]), []))
    denial(lambda: compute(raw, "exec", {}, []))
    assert compute(raw, "lab_slice", dict(group="", ids=[], metrics=["c"]), [])["全部"]["c"]["count"] == 8
    assert set(compute(raw, "lab_screen", dict(ids=[], ttftMs=90, tpotMs=20), []).values()) == {
        "通过初筛",
        "超限",
    }
    assert len(compute(raw, "lab_delta", dict(ids=["R01", "R02"], metrics=["total"]), [])) == 1
    cfg = dict(provider="gpt", version=0)
    draft = api("catalog", **cfg, key=SECRET)["draft"]
    selected = dict(**cfg, draft=draft, model=GPT, effort="xhigh", tools=True)
    denial(lambda: service.handle("other", "activate", selected))
    denial(lambda: api("activate", **{**selected, "effort": "bogus"}))
    api("test", **selected)
    assert not api("preferences")["active"]
    api("activate", **selected)
    denial(lambda: api("activate", **selected))
    assert SECRET not in compact(api("preferences"))
    if os.name == "nt":
        assert SECRET.encode() not in (service.dir / actor).read_bytes()
        check_reopen(store, "gpt")
    data = dict(
        generation=1, messageId=uuid4().hex, question="请比较", intent=intent, scopeId=scope["scopeId"]
    )
    denial(lambda: api("start", **{**data, "scopeId": "wrong"}))
    denial(lambda: service.handle(actor, "start", data, lambda: False))
    transport.wait = threading.Event()
    job = api("start", **data)["job"]
    denial(lambda: service.handle("other", "poll", dict(job=job)))
    denial(lambda: api("start", **data))
    api("cancel", job=job)
    transport.wait.set()
    for _ in range(200):
        if service.jobs[job]["status"] != "running":
            break
        time.sleep(0.01)
    assert not service.sessions and service.jobs[job]["status"] == "failed"
    denial(lambda: api("poll", job=job))
    # A transient refresh failure and an unchanged health check must both
    # preserve the saved configuration. Old drafts cannot be replayed.
    transport.offline = True
    denial(lambda: api("catalog", provider="gpt", version=1))
    transport.offline = False
    assert not api("preferences")["bindings"]["gpt"]["blocked"]
    stale = api("catalog", provider="gpt", version=1)["draft"]
    fresh = api("catalog", provider="gpt", version=1)["draft"]
    denial(lambda: api("activate", **{**selected, "version": 1, "draft": stale}))
    api("test", **{**selected, "version": 1, "draft": fresh})
    assert api("preferences")["generation"] == 1
    transport.models = ["gpt-5.4"]
    assert api("catalog", provider="gpt", version=1)["prefs"]["bindings"]["gpt"]["blocked"]
    denial(lambda: api("start", **data))
    if os.name == "nt":
        before = api("preferences")
        protected = (service.dir / actor).read_bytes()
        with patch.object(ai_service.os, "replace", side_effect=PermissionError()):
            denial(lambda: api("delete", provider="gpt", version=2, confirm=True))
        assert api("preferences") == before and (service.dir / actor).read_bytes() == protected
        assert not list(service.dir.glob("*.tmp"))
        print("PASS failed credential deletion retains protected file and current settings")
    assert not api("delete", provider="gpt", version=2, confirm=True)["bindings"]
    if os.name == "nt":
        check_reopen(store, "")
        print("PASS Windows CurrentUser DPAPI save, fresh process reopen, actor isolation and deletion")
    print(
        "PASS frozen rows, tool scope, isolated credentials, no replay, stop, late response, revocation and deletion"
    )


def click(page, k):
    page.locator('[data-ai="' + k + '"]:visible').first.click()


def ready(page):
    expect(page.locator("#ai-dialog")).not_to_be_visible(timeout=10000)


def bind(page):
    click(page, "settings")
    page.locator("#ai-secret").fill(SECRET)
    click(page, "bind")
    dropdown = page.locator("#ai-model")
    expect(dropdown).to_have_value(GPT)
    assert dropdown.locator("option").count() == 3
    dropdown.select_option("gpt-5.4")
    click(page, "level:high")
    click(page, "refresh")
    expect(page.locator('[data-ai="level:high"]')).to_be_enabled()
    expect(dropdown).to_have_value("gpt-5.4")
    dropdown.select_option(GPT)
    click(page, "level:xhigh")
    click(page, "activate")
    ready(page)


def finished(page, n=1):
    expect(page.locator("#lab-ai")).to_be_visible()
    expect(page.locator("#lab-ai .ai-content")).to_have_count(n, timeout=12000)
    expect(page.locator("#lab-ai .ai-content svg")).to_have_count(n)
    assert not page.locator("#lab-ai img").count()


def check_markup(content):
    # text_content is intentional. Playwright's string text matcher collapses
    # whitespace, hiding broken indentation and incorrectly joined rows.
    code = content.locator("pre > code").first
    expect(code).to_be_visible()
    assert code.text_content().removesuffix("\n") == BARS
    assert code.evaluate("el=>getComputedStyle(el).whiteSpace") == "pre"
    math = content.locator(".ai-math math")
    expect(math.first).to_be_visible()
    assert math.first.evaluate("el=>el.namespaceURI") == "http://www.w3.org/1998/Math/MathML"
    expect(math.first.locator("mo")).to_contain_text(["÷", "="])
    expect(math.nth(1).locator("msub")).to_have_count(1)
    expect(math.nth(1).locator("mo")).to_contain_text(["≈", "×"])
    expect(content.locator("img, iframe, script, a, code [data-ai], .ai-math [data-ai]")).to_have_count(0)


def streamed_markup(page, transport):
    resume = threading.Event()
    with patch.object(transport, "reply", MARKUP_REPLY), patch.object(
        transport, "pause_stream", (len(MARKUP_PARTIAL), resume)
    ):
        try:
            click(page, "open")
            live = page.locator("#ai-live")
            expect(live).to_contain_text("<img src=x>")
            check_markup(live)
            expect(live.locator("figure")).to_have_count(0)
        finally:
            resume.set()
        finished(page)
    answer = page.locator("#ai-body .ai-content")
    check_markup(answer)
    expect(answer.locator("pre > code")).to_have_count(2)
    assert answer.locator("pre > code").last.text_content().removesuffix("\n") == LITERAL
    assert answer.locator("p code").filter(has_text="R01").text_content() == "R01  [[chart:1]] $x$"
    expect(answer.locator(".ai-math math")).to_have_count(6)
    expect(answer.locator("math").last.locator("mn")).to_contain_text(["97.00", "2.00", "99.00"])
    expect(answer.locator("h3").last).to_have_text("后续段落")
    expect(answer).to_contain_text(r"费用 $5 和 $10，保留原文 \(\unknownLAB{a}\)")
    expect(answer.locator("math msup, math mfrac")).to_have_count(2)
    expect(answer.locator("p [data-ai='ref:R01']")).to_have_count(1)
    expect(answer.locator("td")).to_contain_text(["TTFT", "ms"])
    expect(answer).to_contain_text("T_unfinished")
    # Intercept the clipboard at the page boundary. Never touch the user's clipboard.
    page.evaluate("""() => {
        Object.defineProperty(navigator, 'clipboard', {configurable:true,
            value:{writeText:async text=>{window.copiedReply=text}}});
    }""")
    click(page, "copy:0")
    assert page.evaluate("window.copiedReply") == MARKUP_REPLY
    page.evaluate("delete navigator.clipboard")
    print("PASS streamed and final code blocks, MathML, chart isolation, escaped HTML and original copy")


def browser_tests(browser, store):
    transport = Protocol()
    before = store.get(publisher=True)
    with server(store, transport) as (base, service), server(store, transport, False) as (public, _):
        page = browser.new_page(viewport=dict(width=1500, height=910))
        page.set_default_timeout(6500)
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        headers = {"X-Lab-AI": "1", "Origin": public}
        assert page.request.post(public + "/api/ai/preferences", headers=headers, data={}).status == 403
        assert page.request.post(base + "/api/ai/preferences", headers=headers, data={}).status == 403
        page.goto(base + "/?view=history")
        expect(page.locator("[data-ai=open]")).to_be_disabled()
        bind(page)
        page.locator("[data-ai-id]").first.check()
        streamed_markup(page, transport)
        assert page.locator(".ai-brief tbody tr").count() == 1
        click(page, "ref:R01")
        expect(page.locator("#ai-dialog")).to_contain_text("基线查询原表")
        click(page, "close")
        click(page, "settings")
        expect(page.locator("#ai-model")).to_have_value(GPT)
        click(page, "close")
        finished(page)
        page.locator("#ai-question").fill("第一个追问")
        click(page, "send")
        finished(page, 2)
        assert len(transport.requests[-1]["input"]) == 5
        page.locator("[data-ai-check=once]").check()
        page.locator("#ai-question").fill("不应写入后续历史")
        click(page, "send")
        finished(page, 3)
        assert len(transport.requests[-1]["input"]) == 3
        page.locator("#ai-question").fill("接上一次")
        click(page, "send")
        finished(page, 4)
        assert "不应写入" not in compact(transport.requests[-1])
        click(page, "target")
        page.locator("#ai-limit").fill("2319")
        click(page, "trial")
        finished(page)
        assert "2319" in compact(transport.requests[-1]) and "第一个追问" not in compact(
            transport.requests[-1]
        )
        click(page, "target")
        click(page, "unset")
        click(page, "suggest:0")
        finished(page)
        assert "2319" not in compact(transport.requests[-1])
        click(page, "expand")
        page.locator("[data-ai-id]").nth(1).check()
        expect(page.locator("#lab-ai")).not_to_be_visible()
        assert not page.evaluate("k=>JSON.stringify(localStorage).includes(k)", SECRET)
        print(
            "PASS browser query, clickable chart and source, multi-turn, ask once, target reset, membership change"
        )
        page.goto(base + "/?view=compare")
        click(page, "all")
        click(page, "open")
        finished(page)
        material = json.loads(transport.requests[-1]["input"][1]["content"])["LAB"]
        assert len(material["view"]["columns"]) == 14 and len(material["records"]) == 8
        click(page, "hide")
        page.locator("[data-heat-selection]").click()
        click(page, "open")
        finished(page)
        material = json.loads(transport.requests[-1]["input"][1]["content"])["LAB"]
        assert len(material["view"]["pairs"]) == 4 and not material["view"]["unpaired"]
        stats = compute(material, "lab_pairs", dict(exclude=["P02"], tolerance=1), [])
        assert stats["total"]["count"] == 3 and stats["total"]["mean"] == 10
        charts = []
        compute(material, "lab_heatmap", dict(exclude=["P02"], metric="ttft90"), charts)
        assert len(charts[0]["cells"]) == 3 and charts[0]["cells"][0]["value"] == 20
        click(page, "range")
        click(page, "ref:P01")
        expect(page.locator("#ai-dialog")).to_contain_text("基准侧 B")
        click(page, "close")
        page.goto(base + "/?view=performanceAnalysis")
        page.locator("[data-pa=multiOnly]").click()
        click(page, "open")
        finished(page)
        material = json.loads(transport.requests[-1]["input"][1]["content"])["LAB"]
        assert len(material["view"]["groups"]) == 2 and all(
            len(g["levels"]) == 4 for g in material["view"]["groups"]
        )
        assert all(len(g["adjacent"]) == 3 for g in material["view"]["groups"])
        click(page, "settings")
        click(page, "tab:kimi")
        page.locator("#ai-secret").fill(SECRET)
        click(page, "bind")
        dropdown = page.locator("#ai-model")
        dropdown.select_option("kimi-k3")
        click(page, "level:max")
        dropdown.select_option("kimi-k2.7-code")
        expect(page.locator('[data-ai="level:fixed"]')).to_be_disabled()
        dropdown.select_option("kimi-k2.6")
        click(page, "level:disabled")
        click(page, "activate")
        ready(page)
        expect(page.locator("#lab-ai")).not_to_be_visible()
        click(page, "open")
        finished(page)
        assert transport.requests[-1]["model"] == "kimi-k2.6"
        assert "private" not in page.locator("#lab-ai").inner_text()
        click(page, "settings")
        expect(page.locator("#ai-model")).to_be_enabled()
        click(page, "tab:gpt")
        expect(page.locator("#ai-model")).to_have_value(GPT)
        click(page, "remove")
        click(page, "delete")
        ready(page)
        finished(page)
        assert transport.catalogs >= 5
        click(page, "hide")
        page.locator("select[data-pa=axis]").select_option("rate")
        page.locator("[data-pa=all]").first.click()
        expect(page.locator("[data-ai=open]")).to_be_disabled()
        expect(page.locator(".pa-tools .ai-zone")).to_contain_text("8 条记录均无可分析档位")
        page.close()
        assert not errors, errors
    assert before == store.get(publisher=True)
    assert all(SECRET not in p.read_text(encoding="utf8") for p in service.dir.glob("usage.jsonl"))
    print(
        "PASS 14 comparison metrics, heatmap A/B, PA groups, GPT/Kimi, per-model settings, no workspace writes"
    )


def mixed_rates_test(browser, store):
    transport = Protocol()
    with server(store, transport) as (base, _):
        page = browser.new_page(viewport=dict(width=1500, height=910))
        page.goto(base + "/?view=performanceAnalysis")
        bind(page)
        axis = page.locator("select[data-pa=axis]")
        axis.select_option("rate")
        page.locator("[data-pa=all]").first.click()
        expect(page.locator(".pa-tools .ai-zone")).to_contain_text("2 组 · 2 条 · 已排除 6 条")
        click(page, "open")
        finished(page)
        material = json.loads(transport.requests[-1]["input"][1]["content"])["LAB"]
        assert len(material["view"]["groups"]) == len(material["records"]) == 2
        assert all(r["rate"] == 2 for r in material["records"])
        click(page, "hide")
        axis.select_option("c")
        page.locator("[data-pa=all]").first.click()
        expect(page.locator(".pa-tools .ai-zone")).to_contain_text("8 条")
        expect(page.locator(".pa-tools .ai-zone")).not_to_contain_text("已排除")
        page.close()
    print("PASS zero and mixed request rate, filtered AI scope and axis change")


def cross_page(browser, store):
    transport = Protocol()
    with server(store, transport) as (base, _):
        page = browser.new_page()
        page.set_default_timeout(8000)
        page.goto(base + "/?view=compare")
        bind(page)
        click(page, "all")
        click(page, "open")
        expect(page.locator("#ai-dialog")).to_contain_text("非当前页 6 条")
        click(page, "close")
        assert not transport.requests
        page.locator("[data-heat-selection]").click()
        click(page, "open")
        finished(page)
        material = json.loads(transport.requests[-1]["input"][1]["content"])["LAB"]
        assert len(material["records"]) == 56 and len(material["view"]["pairs"]) == 28
        page.goto(base + "/?view=compare")
        page.evaluate(
            "()=>{B7.picked=new Set(v7rows().filter(r=>r.path==='MA_SERVICE').map(r=>r.key));render()}"
        )
        page.locator("[data-heat-selection]").click()
        expect(page.locator("[data-ai=open]")).to_be_disabled()
        click(page, "full")
        click(page, "open")
        expect(page.locator("#ai-dialog")).to_contain_text("将加入 28 条")
        click(page, "close")
        assert page.evaluate("B7.picked.size") == 28 and len(transport.requests) == 1
        click(page, "open")
        click(page, "accept")
        finished(page)
        assert page.evaluate("B7.picked.size") == 56 and len(transport.requests) == 2
        page.goto(base + "/?view=compare")
        page.evaluate("()=>{B7.picked=new Set(v7rows().slice(1).map(r=>r.key));render()}")
        page.locator("[data-heat-selection]").click()
        click(page, "open")
        finished(page)
        reduced = json.loads(transport.requests[-1]["input"][1]["content"])["LAB"]
        assert len(reduced["records"]) == 55 and len(reduced["view"]["pairs"]) == 27
        assert len(reduced["view"]["unpaired"]) == 1
        assert reduced["view"]["unpaired"][0] not in {
            p[k] for p in reduced["view"]["pairs"] for k in ("A", "B")
        }
        page.goto(base + "/?view=compare")
        page.evaluate(
            "()=>{B7.picked=new Set(v7rows().filter(r=>r.path==='MA_SERVICE').slice(0,15).map(r=>r.key));render()}"
        )
        page.locator("[data-heat-selection]").click()
        expect(page.locator("[data-ai=open]")).to_be_disabled()
        assert len(transport.requests) == 3
        page.close()
    print(
        "PASS 56 synthetic records, 50+6 confirmation, one side 0 pairs, cancel, 28-pair full map, 55/27+1, 15/0"
    )


def main():
    stream_test()
    batch_test()
    credential_replace_test()
    with TemporaryDirectory() as folder, sync_playwright() as pw:
        store = populate(folder)
        backend_test(store)
        browser = pw.chromium.launch(executable_path=os.environ.get("PLAYWRIGHT_CHROMIUM_EXECUTABLE"))
        try:
            browser_tests(browser, store)
            with TemporaryDirectory() as mixed:
                mixed_rates_test(browser, populate(mixed, mixed_rates=True))
            with TemporaryDirectory() as larger:
                cross_page(browser, populate(larger, (1024, 2048, 4096, 8192), (1, 2, 4, 8, 16, 32, 64)))
        finally:
            browser.close()
    print("AI_ANALYSIS_OK synthetic-only, no paid calls")


if __name__ == "__main__":
    main()
