"""HTTP navigation invariants. Invoked with the isolated servers in test_ops_integration."""
from html.parser import HTMLParser
import json
from pathlib import Path
import time

from serve_shared import reply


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
    sections = ("adminBase", "adminManaged", "opsAdmin") if admin else ("ordinary", "opsNormal")
    groups = [group for section in sections for group in catalog[section]]
    labels = [label for label, _ in groups]
    keys = [key for _, items in groups for key, *_ in items if role != "guest" or key != "design"]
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
        assert final["items"] == keys and final["groups"] == labels
        assert page.evaluate("sameItems() && !navRemoved")
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
        assert not errors, errors
        return initial, final

    default = "published" if admin else "overview"
    try:
        verify(default, page.goto(url))
        if admin:
            for key in keys:
                if key.startswith("/"):
                    continue
                page.locator('.side [data-key="' + key + '"]').click()
                assert page.evaluate("sameItems() && !navRemoved")
                assert page.evaluate("navSnapshot().active") == [key]
                assert page.evaluate("navSnapshot().items") == keys
        if role == "lab":
            for view in ("results", "history", "compare", "performanceAnalysis"):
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
        control.delay = 0
        for failure in ("500", "interrupted"):
            control.failure = failure
            verify(default, page.reload())
            assert "无法读取共享工作区" in page.locator("#content").inner_text()
            assert not page.locator("#content table, #content .cards").count()
        control.failure = None
        page.locator(".side [data-ops-link]").first.click()
        page.wait_for_selector(".ops-nav [aria-current=page]")
        assert not errors, errors
        verify(default, page.goto(url))
    finally:
        control.delay = 0
        control.failure = None
        page.close()
    print("NAV_FIRST_RENDER_OK", role, flush=True)


def check_ops_failure(context, endpoint, role):
    """OPS navigation must survive a slow or failed API even when boot cannot finish."""
    page = context.new_page()
    admin = role == "admin"
    paths = ("session", "admin/status") if admin else ("session", "catalog")
    for path in paths:
        pending = []
        page.route("**/api/ops/" + path, lambda route: pending.append(route), times=1)
        view = "config" if path == "admin/status" else "report"
        url = "/ops/admin?view=" + view if admin else "/ops/analysis"
        with page.expect_request("**/api/ops/" + path):
            page.goto(endpoint + url, wait_until="domcontentloaded")
        page.wait_for_selector('.side .nav[aria-current="page"]')
        expected = "?view=" + view if admin else url
        assert page.locator(".side .active").get_attribute("href") == expected
        before = page.locator(".side .nav").all_text_contents()
        assert pending, (role, path)
        pending.pop().fulfill(status=500, json={"error": "QA unavailable"})
        page.wait_for_function("document.querySelector('#notice').textContent.includes('检查连接后重试')")
        assert "QA unavailable" not in page.locator("body").inner_text()
        assert page.locator(".side .nav").all_text_contents() == before
        assert page.locator(".side .active").get_attribute("href") == expected
    page.close()
