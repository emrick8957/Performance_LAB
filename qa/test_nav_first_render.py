"""HTTP navigation invariants. Run against an isolated LAB database and loopback listeners."""
from html.parser import HTMLParser
import json
from pathlib import Path
import time
import os
from tempfile import TemporaryDirectory
from threading import Thread
from urllib.request import Request, ProxyHandler, build_opener
from urllib.error import HTTPError

from playwright.sync_api import sync_playwright
from waitress import create_server

from serve_shared import make_app, reply
from shared_store import WorkspaceStore


class NavigationResponse(HTMLParser):
    """Only count elements. Script text and JSON contain some of the same labels."""
    def __init__(self, html):
        super().__init__()
        self.items = []
        self.groups = []
        self.active = []
        self.management = []
        self.aside = self.header = self.group = False
        self.feed(html)

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        classes = attrs.get("class", "").split()
        if tag == "aside":
            self.aside = "side" in classes
        if tag == "header":
            self.header = True
        if self.aside and "navgroup" in classes:
            self.group = True
        if self.aside and "nav" in classes:
            key = attrs.get("data-view") or attrs.get("data-key") or attrs.get("href")
            self.items.append(key)
            if "active" in classes:
                self.active.append(key)
        if self.header and (attrs.get("data-view") == "review" or attrs.get("href") == "admin.html"):
            self.management.append(tag)

    def handle_endtag(self, tag):
        if tag == "aside":
            self.aside = False
        if tag == "header":
            self.header = False
        if tag == "div":
            self.group = False

    def handle_data(self, text):
        if self.group:
            self.groups.append(text)


class WorkspaceResponse:
    def __init__(self, app):
        self.app = app
        self.delay = 0
        self.failure = None

    def __call__(self, env, start):
        if env["PATH_INFO"] == "/api/workspace" and env["REQUEST_METHOD"] == "GET":
            time.sleep(self.delay)
            if self.failure == "500":
                return reply(start, "500 Internal Server Error", {"error": "QA workspace unavailable"})
            if self.failure == "interrupted":
                start("200 OK", [("Content-Type", "application/json"), ("Content-Length", "200")])
                return [b"{"]
        return self.app(env, start)


OBSERVE = """() => {
    const items = () => [...document.querySelectorAll('.side .nav')];
    const key = n => n.dataset.view || n.dataset.key || n.getAttribute('href');
    window.navSnapshot = () => ({
        items: items().map(key),
        groups: [...document.querySelectorAll('.side .navgroup')].map(n => n.textContent),
        active: items().filter(n => n.classList.contains('active')).map(key),
        geometry: ['.side','.topbar','.content'].map(selector => {
            const r = document.querySelector(selector).getBoundingClientRect();
            return [r.x,r.y,r.width,selector === '.content' ? null : r.height];
        })
    });
    const open = XMLHttpRequest.prototype.open;
    XMLHttpRequest.prototype.open = function(method, url) {
        if (method === 'GET' && url === '/api/workspace' && !window.beforeWorkspace) {
            window.beforeWorkspace = navSnapshot();
            const content = document.getElementById('content');
            window.firstContentWrites = 0;
            new MutationObserver(records => {
                window.firstContentWrites += records.filter(r => r.addedNodes.length).length;
            }).observe(content, {childList:true});
            const nodes = items();
            window.sameItems = () => nodes.every((n,i) => n === items()[i]);
            window.navRemoved = false;
            new MutationObserver(records => {
                for (const r of records) for (const n of r.removedNodes) {
                    if (nodes.some(item => n.contains(item))) window.navRemoved = true;
                }
            }).observe(document.querySelector('.side'), {childList:true, subtree:true});
        }
        return open.apply(this,arguments);
    };
}"""


def check_navigation(context, endpoint, role, control):
    catalog = json.loads((Path(__file__).resolve().parents[1] / "src/navigation_catalog.json").read_text("utf8"))
    admin = role == "admin"
    sections = ("adminBase", "adminManaged") if admin else ("ordinary",)
    groups = [group for section in sections for group in catalog[section]]
    labels = [label for label, _ in groups]
    keys = [key for _, items in groups for key, *_ in items if role != "guest" or key != "design"]
    assert len(keys) == (9 if admin else 10 if role == "guest" else 11)
    assert ("scenarioSelection" in keys) is not admin
    if not admin:
        assert keys[keys.index("overview") + 1] == "scenarioSelection"
    assert "智算算力运营" not in labels
    url = endpoint + ("/admin.html" if admin else "/index.html")
    page = context.new_page()
    page.add_init_script("(" + OBSERVE + ")()")
    errors = []
    page.on("pageerror", lambda error: errors.append(str(error)))

    def verify(view, response=None):
        if response:
            raw = NavigationResponse(response.text())
            assert raw.items == keys and raw.groups == labels, (role, raw.items, keys)
            assert raw.active == [view], (role, raw.active)
            if role in ("guest", "lab"):
                assert not raw.management
        initial = page.evaluate("beforeWorkspace")
        final = page.evaluate("navSnapshot()")
        assert initial["items"] == keys and initial["groups"] == labels, (role, initial)
        assert initial["active"] == [view] and final["active"] == [view], (role, initial, final)
        if not control.failure and view == default and not admin:
            assert page.evaluate("firstContentWrites") == 1, (role, view, "repeated content write")
        assert final["items"] == keys and final["groups"] == labels
        assert page.evaluate("sameItems() && !navRemoved")
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
        assert not errors, errors
        return initial, final

    default = "published" if admin else "overview"
    try:
        verify(default, page.goto(url))
        assert page.evaluate("LAB_SHARED.sceneSummaryOnly") == (role in ("lab", "guest"))
        if admin:
            for key in keys:
                if key.startswith("/"):
                    continue
                page.locator('.side [data-key="' + key + '"]').click()
                assert page.evaluate("sameItems() && !navRemoved")
                assert page.evaluate("navSnapshot().active") == [key]
                assert page.evaluate("navSnapshot().items") == keys
        if not admin:
            assert "versions" in keys and "hardware" not in keys
            for alias in ("versions", "hardware"):
                verify("versions", page.goto(url+"?view="+alias))
                assert page.locator("#crumb strong").inner_text() == "版本与硬件分析"
        if role == "lab":
            for view in ("results", "history", "compare", "performanceAnalysis", "scenarioSelection"):
                verify(view, page.goto(url + "?view=" + view))
            page.goto(url)
            for width in (1440, 1280, 980, 390, 420):
                page.set_viewport_size({"width": width, "height": 1000})
                control.delay = {1440: 2, 390: 5}.get(width, 0)
                if width == 390:
                    session = context.new_cdp_session(page)
                    with page.expect_event("load"):
                        session.send("Page.reload", {"ignoreCache": True})
                    session.detach()
                    initial, final = verify(default)
                else:
                    initial, final = verify(default, page.reload())
                assert initial["geometry"] == final["geometry"], (width, initial, final)
        if role == "guest":
            verify(default, page.goto(url + "?view=design"))
        elif role == "local":
            verify(default, page.goto(url))
        control.delay = 0
        for failure in ("500", "interrupted"):
            control.failure = failure
            verify(default, page.reload())
            assert "无法读取共享工作区" in page.locator("#content").inner_text()
            assert not page.locator("#content table, #content .cards").count()
        control.failure = None
        assert not page.locator(".side [data-ops-link]").count()
        assert not errors, errors
        verify(default, page.goto(url))
    finally:
        control.delay = 0
        control.failure = None
        page.close()
    print("NAV_FIRST_RENDER_OK", role, flush=True)

def run():
    root = Path(__file__).resolve().parents[1]
    dist = root / "dist"
    assert {p.name for p in dist.iterdir()} == {"admin.html", "index.html"}
    manifest = json.loads((root / "build-support/nav-shell.json").read_text("utf8"))
    assert set(manifest["shells"]) == {"public", "guest", "local", "admin"}
    for name in manifest["pages"]:
        text = (dist / name).read_text("utf8")
        assert all(x not in text for x in ("智算算力运营", "/ops/", "data-ops-", "运营报告工作台"))
    with TemporaryDirectory() as directory, sync_playwright() as pw:
        store = WorkspaceStore(Path(directory) / "workspace.sqlite")
        browser = pw.chromium.launch(executable_path=os.environ.get("PLAYWRIGHT_CHROMIUM_EXECUTABLE"))
        for role in ("lab", "guest", "local", "admin"):
            control = WorkspaceResponse(make_app(store, dist, admin=role == "admin", publisher=role == "local"))

            def gateway(env, start):
                if role in ("lab", "guest"):
                    env["HTTP_X_PERFORMANCE_LAB_ACCESS"] = role
                return control(env, start)

            server = create_server(gateway, host="127.0.0.1", port=0, threads=3)
            worker = Thread(target=server.run, daemon=True)
            worker.start()
            endpoint = f"http://127.0.0.1:{server.effective_port}"
            context = browser.new_context(viewport={"width": 1440, "height": 1000})
            retired = []
            context.on("request", lambda req: retired.append(req.method) if "/ops/" in req.url else None)
            try:
                opener = build_opener(ProxyHandler({}))
                for path in ("/ops/analysis", "/ops/admin?view=report", "/ops/admin?view=config",
                             "/ops/report-renderer.js", "/analysis.html", "/analysis-guest.html",
                             "/operations-admin.html", "/api/ops/session", "/api/ops/catalog",
                             "/api/ops/admin/status", "/api/ops/query", "/api/ops/admin/publish"):
                    req = Request(endpoint + path, data=b"{}" if path.endswith(("/query", "/publish")) else None)
                    try:
                        with opener.open(req, timeout=5):
                            raise AssertionError((role, path))
                    except HTTPError as exc:
                        assert exc.code == (403 if role == "guest" else 404), (role, path, exc.code)
                        exc.close()
                check_navigation(context, endpoint, role, control)
                assert not retired, role
            finally:
                context.close()
                # Avoid closing a socket while Windows select() is polling it.
                # Finish requests, then close on the Waitress event-loop thread.
                server.task_dispatcher.shutdown()
                server.trigger.pull_trigger(server.close)
                worker.join(timeout=10)
                assert not worker.is_alive(), f"navigation server still running for {role}"
        browser.close()


if __name__ == "__main__":
    run()
    from team_acceptance import legacy_version_checks
    legacy_version_checks()
