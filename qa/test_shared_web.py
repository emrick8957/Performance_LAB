"""Exercise the real Caddy, two independent browsers and local administration."""
import base64
from contextlib import ExitStack
import csv
import gzip
import hashlib
from http.client import HTTPConnection
from io import StringIO
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
from tempfile import TemporaryDirectory
import time
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from playwright.sync_api import sync_playwright
from test_workload_catalog import choose_cases

ROOT = Path(__file__).resolve().parents[1]


def free_ports(count=4):
    with ExitStack() as stack:
        listeners = [stack.enter_context(socket.socket()) for _ in range(count)]
        for listener in listeners:
            listener.bind(("127.0.0.1", 0))
        return [item.getsockname()[1] for item in listeners]


def ready(url, status, processes):
    deadline = time.monotonic() + 15
    while time.monotonic() < deadline:
        if any(p.poll() is not None for p in processes):
            raise AssertionError("A test service exited")
        try:
            with urlopen(url, timeout=1) as response:
                if response.status == status:
                    return
        except HTTPError as error:
            if error.code == status:
                return
        # A socket can already be listening while the first HTTP read still times out.
        except (URLError, TimeoutError, ConnectionError):
            pass
        time.sleep(0.1)
    raise AssertionError(f"Service not ready: {url}")


def check_compression(site, credentials, guest):
    for path in ("/", "/index.html?view=results", "/api/workspace"):
        def fetch(encoding):
            req = Request(site + path, headers={**credentials, "Accept-Encoding": encoding})
            with urlopen(req, timeout=8) as response:
                assert response.status == 200
                assert response.headers["Cache-Control"] == "no-store"
                assert response.headers.get("Content-Encoding", "identity") == encoding
                if encoding == "gzip":
                    assert "accept-encoding" in response.headers["Vary"].lower()
                return response.read()

        original = fetch("identity")
        compressed = fetch("gzip")
        assert len(compressed) < len(original) and gzip.decompress(compressed) == original
        if path != "/api/workspace":
            assert (b'data-guest="true"' in original) == guest


def stop(process):
    if process.poll() is None:
        process.terminate()
        try:
            process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()


def hit(page, action, key=None, area="#content"):
    selector = f'{area} button[data-v6="{action}"]'
    if key is not None:
        selector += f'[data-key="{key}"]'
    page.locator(selector).first.click()


def nav(page, view):
    page.locator(f'.nav[data-view="{view}"]').click()


def open_suite(page, suite_id):
    nav(page, "results")
    hit(page, "open-suite", suite_id)


def test_browser(site, local, credentials, guest_credentials, reviewer_credentials, engine):
    issues = []
    with sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path=engine, headless=True,
                                     args=["--no-sandbox", "--disable-dev-shm-usage"])
        first = browser.new_context(http_credentials=credentials, accept_downloads=True)
        second = browser.new_context(http_credentials=credentials)
        private = browser.new_context()
        operator, viewer, admin = first.new_page(), second.new_page(), private.new_page()
        for page in (operator, viewer, admin):
            page.on("pageerror", lambda error: issues.append(str(error)))
            page.on("dialog", lambda dialog: dialog.accept())
            page.set_default_timeout(10000)
        for page in (operator, viewer):
            assert page.goto(site).ok
            assert page.evaluate("LAB_SHARED.publicEntry && LAB_SHARED.sceneSummaryOnly && !LAB_SHARED.guest && DB.suites.length===0")
            assert page.locator('a[href="admin.html"]').count() == 0

        nav(operator, "design")
        hit(operator, "new-draft")
        choose_cases(operator, "C03", "C11")
        hit(operator, "next")
        hit(operator, "next")
        operator.locator("#w-product_combination").select_option("双机灵衢")
        for _ in range(4):
            hit(operator, "next")
        operator.locator("#suite109-ASCEND_NATIVE").fill("QA shared native")
        operator.locator("#suite109-MA_SERVICE").fill("QA shared MA")
        hit(operator, "create-suite")
        assert operator.evaluate("DB.suites.length") == 2, operator.locator("#toast").inner_text()
        suite_id = operator.evaluate("DB.suites[0].id")
        viewer.reload()
        assert viewer.evaluate("DB.suites.length") == 2

        nav(operator, "suites")
        operator.locator(f'button[data-rev105="edit"][data-key="{suite_id}"]').first.click()
        operator.locator('input[data-edit="seed"]').first.fill("123")
        operator.locator('input[data-edit="seed"]').first.dispatch_event("change")
        hit(operator, "next")
        hit(operator, "next")
        operator.locator("#edit105-reason").fill("QA shared revision")
        operator.locator('button[data-rev105="save"]').click()
        state = operator.evaluate("(id)=>suiteOf(id)", suite_id)
        assert state["version"] == "1.1", operator.locator("#toast").inner_text()
        assert state["rows"][0]["seed"] == 123
        viewer.reload()
        assert viewer.evaluate("(id)=>suiteOf(id).version", suite_id) == "1.1"

        open_suite(operator, suite_id)
        row = state["rows"][0]
        fingerprint = operator.evaluate("(id)=>PL105.fingerprint(id)", suite_id)
        payload = {"runtime_name": row["name"], "case_id": row["case_id"], "run_id": "QA-shared-run",
                   "suite_id": suite_id, "config_version": state["version"], "config_fingerprint": fingerprint,
                   "actual_input": row["input_len"], "actual_output": row["output_len"], "total_req": row["data_num"],
                   "max_concurrency": row["concurrency"], "request_rate": row["request_rate"],
                   "ttft_avg_ms": 3500, "tpot_avg_ms": 15, "qps": 2.2, "output_tps": 2200}
        stream = StringIO()
        writer = csv.DictWriter(stream, fieldnames=payload)
        writer.writeheader()
        writer.writerow(payload)
        operator.locator("#result-file").set_input_files(
            {"name": "QA-shared.csv", "mimeType": "text/csv", "buffer": stream.getvalue().encode()})
        operator.wait_for_function("importStage!==null")
        assert operator.evaluate("importStage.preview[0].valid"), operator.evaluate("importStage.preview")
        hit(operator, "commit-import")
        assert operator.evaluate("DB.results.length") == 1, operator.locator("#toast").inner_text()
        assert operator.evaluate("(id)=>PL105.lock(id)", suite_id)
        assert operator.evaluate("baselineTable103().length") == 0
        run_id = operator.evaluate("DB.results[0].id")
        viewer.reload()
        assert viewer.evaluate("DB.results.length===1 && baselineTable103().length===0")
        print("PASS real HTTP two browsers: dual-path freeze, revision, versioned CSV, lock, shared data", flush=True)

        assert admin.goto(local + "/index.html").ok
        open_suite(admin, suite_id)
        hit(admin, "publish")
        hit(admin, "publish-now", area="#drawerfoot")
        assert admin.evaluate("baselineTable103().length") == 1, admin.locator("#toast").inner_text()
        viewer.reload()
        assert viewer.evaluate("baselineTable103().length") == 1
        guest = browser.new_page(http_credentials=guest_credentials)
        reviewer = browser.new_page(http_credentials=reviewer_credentials)
        for page in (guest, reviewer):
            page.on("pageerror", lambda error: issues.append(str(error)))
            page.set_default_timeout(10000)
            assert page.goto(site + "/index.html?view=scenarioSelection").ok
        nav(viewer, "scenarioSelection")
        nav(admin, "scenarioSelection")
        admin.locator('#bFilter [data-act="settings"]').first.click()
        for field in ("fastF", "bulkF"):
            admin.locator("#z" + field).fill("10")
        admin.locator('#drawerfoot [data-act="reviewLimits"]').click()
        admin.locator('#drawerfoot [data-act="commitLimits"]').click()
        assert admin.locator("#limitStamp").is_hidden() and not admin.locator("#limitStamp").text_content()
        for page in (viewer, guest):
            page.reload()
            page.locator('#bFilter [data-id="both"]').click()
            assert page.locator('#bFilter .bothcap').inner_text().count("10 s") == 2
            page.locator('#bFilter [data-id="bulk"]').click()
            rows = page.locator("#matrix .sceneLine")
            rows.first.wait_for()
            assert rows.count() == 13, (page.url, rows.count(), issues)
            page.locator("#matrix .tier3").first.click()
            assert not page.locator('#workspace :is([role=dialog],[data-act="scene"])').count()
            with page.expect_download() as download:
                page.locator('#boardtools [data-act="exportBook"]').click()
            assert "业务场景表" in download.value.suggested_filename
        assert reviewer.evaluate("!LAB_SHARED.sceneSummaryOnly && !LAB_SHARED.guest")
        reviewer.locator('#matrix .tier3 [data-act="scene"]').first.click()
        assert reviewer.locator("#work").is_visible()
        reviewer.close()
        print("PASS authenticated lab/guest CSV and table only, reviewer details", flush=True)
        assert admin.goto(local + "/admin.html").ok
        admin.evaluate("(id)=>lcAsk('withdraw',[id])", run_id)
        admin.locator("#lc-reason").fill("QA shared withdrawal")
        admin.locator('button[data-lc="confirm-lc"]').click()
        viewer.reload()
        assert viewer.evaluate("DB.results.length===1 && baselineTable103().length===0")
        assert guest.goto(site + "/?view=design").ok
        assert guest.evaluate("LAB_SHARED.guest && LAB_SHARED.sceneSummaryOnly && S.view==='overview' && DB.results.length===1")
        assert guest.get_by_text("游客 · 只读", exact=True).is_visible()
        assert guest.locator('.nav[data-view="design"], a[href="admin.html"]').count() == 0
        nav(guest, "cases")
        guest.locator('#load-directory [data-t108-filter="workloadId"]').click()
        guest.locator(".t108-pop").get_by_role("checkbox",name="W02 · 中等上下文交互",exact=True).check()
        guest.locator(".t108-pop").get_by_role("button",name="应用",exact=True).click()
        assert guest.locator("[data-load-id]:visible").count()==1
        guest.get_by_role("button",name="查看 W02 关联用例").click()
        assert guest.locator("#case-points tbody tr:visible").count()==5
        nav(guest, "history")
        nav(guest, "compare")
        nav(guest, "suites")
        guest.locator('[data-t108-filter="suite_name"]').click()
        guest.locator(".t108-pop").get_by_label("筛选子字段").select_option("sub:suiteSearch")
        guest.locator(".t108-pop").get_by_label("包含关键词").fill("QA")
        guest.locator(".t108-pop").get_by_label("包含关键词").press("Enter")
        assert guest.locator('input[data-lc-select], [data-lc="delete-selected-suite"]').count()==0
        open_suite(guest, suite_id)
        assert guest.evaluate("(id) => selectedSuite===id && resultsFor(suiteOf(id)).length===1", suite_id)
        assert guest.get_by_text("测试套详情", exact=True).first.is_visible()
        hit(guest, "suite-snapshot")
        assert guest.locator("#overlay").is_visible()
        assert guest.locator('input[type="file"], [data-v6="publish"], [data-v6="clone-suite"], [data-t108-save-remark]').count() == 0
        assert not issues, issues
        print("PASS guest browses shared data with editing controls hidden", flush=True)
        print("PASS only local publish and withdrawal update the public baseline; original Run retained", flush=True)
        browser.close()


def main():
    caddy = Path(os.environ["LAB_QA_CADDY"])
    engine = os.environ["PLAYWRIGHT_CHROMIUM_EXECUTABLE"]
    gateway_port, editor_port, admin_port, catalog_port, secondary_port, compat_port = free_ports(6)
    compat = f"http://127.0.0.1:{compat_port}"
    secondary = f"http://127.0.0.1:{secondary_port}"
    site, local = f"http://127.0.0.1:{gateway_port}", f"http://127.0.0.1:{admin_port}"
    username, password = "lab", "QA-only-shared-gateway-password"
    guest_password = "QA-only-shared-guest-password"
    hashed = subprocess.check_output([str(caddy), "hash-password", "--plaintext", password], text=True).strip()
    env = {**os.environ, "LAB_SITE": site, "LAB_GATEWAY_HASH": hashed, "LAB_EDITOR_PORT": str(editor_port)}
    headers = {"Authorization": "Basic " + base64.b64encode(f"{username}:{password}".encode()).decode()}
    with TemporaryDirectory() as directory, ExitStack() as stack:
        env.update(XDG_CONFIG_HOME=directory, XDG_DATA_HOME=directory)
        guest_hash = subprocess.check_output([str(caddy), "hash-password", "--plaintext", guest_password],
                                             text=True).strip()
        guest_auth = Path(directory) / "guest-account.caddy"
        guest_auth.write_text(f"guest {guest_hash}\nreviewer {hashed}\n", encoding="utf-8")
        env["LAB_GUEST_AUTH_IMPORT"] = str(guest_auth)
        extra_site = Path(directory) / "lab-http.caddy"
        extra_site.write_text(secondary + " {\n bind 127.0.0.1\n import lab_workbench\n}\n", encoding="utf-8")
        env["LAB_HTTP_ACCESS_IMPORT"] = str(extra_site)
        env["LAB_HTTP_COMPAT_SITE"] = compat
        env["LAB_HTTP_COMPAT_IMPORT"] = "lab_http_compat"
        redirect = Path(directory) / "legacy.caddy"
        redirect.write_text(f"http://:{compat_port} {{\n bind 127.0.0.1\n redir {site}{{uri}} 308\n}}\n",
                            encoding="utf-8")
        env["LAB_LEGACY_REDIRECT_IMPORT"] = str(redirect)
        guest_headers = {"Authorization": "Basic " + base64.b64encode(f"guest:{guest_password}".encode()).decode()}
        api_log = stack.enter_context(open(Path(directory) / "api.log", "w+b"))
        gateway_log = stack.enter_context(open(Path(directory) / "gateway.log", "w+b"))
        backend = subprocess.Popen([sys.executable, "-X", "utf8", str(ROOT / "serve_shared.py"),
                                    "--db", str(Path(directory) / "test.sqlite"), "serve",
                                    "--editor-port", str(editor_port), "--admin-port", str(admin_port), "--catalog-port", str(catalog_port)],
                                   stdout=api_log, stderr=subprocess.STDOUT)
        stack.callback(stop, backend)
        config = Path(directory) / "Caddyfile"
        template = (ROOT / "deploy/Caddyfile").read_text(encoding="utf-8")
        template = template.replace("{$LAB_HTTP_COMPAT_SITE:http://127.0.0.1:8080} {",
                                    "{$LAB_HTTP_COMPAT_SITE:http://127.0.0.1:8080} {\n\t\tbind 127.0.0.1")
        config.write_text(template.replace("{$LAB_SITE:http://:8080} {",
                                           "{$LAB_SITE:http://:8080} {\n\tbind 127.0.0.1"), encoding="utf-8")
        gateway = subprocess.Popen([str(caddy), "run", "--config", str(config), "--adapter", "caddyfile"],
                                   env=env, stdout=gateway_log, stderr=subprocess.STDOUT)
        stack.callback(stop, gateway)
        try:
            ready(local + "/healthz", 200, (backend, gateway))
            ready(site, 401, (backend, gateway))
            ready(secondary, 401, (backend, gateway))
            ready(compat + "/index.html", 401, (backend, gateway))
            probe = HTTPConnection("127.0.0.1", compat_port, timeout=5)
            try:
                probe.request("GET", "/?view=results")
                response = probe.getresponse()
                assert response.status == 308 and response.getheader("Location") == site + "/?view=results"
            finally:
                probe.close()
            for path in ("/index.html", "/api/workspace"):
                for login in (headers, guest_headers):
                    with urlopen(Request(compat + path, headers=login), timeout=8) as response:
                        assert response.status == 200 and response.geturl() == compat + path
                        if path == "/index.html":
                            assert (b'data-guest="true"' in response.read()) == (login is guest_headers)
            check_compression(secondary, headers, False)
            check_compression(secondary, guest_headers, True)
            for path, creds, expected in (("/admin.html", headers, 404), ("/admin.html", guest_headers, 403)):
                try:
                    urlopen(Request(secondary + path, headers=creds), timeout=5).close()
                except HTTPError as error:
                    assert error.code == expected
                else:
                    raise AssertionError("Secondary gateway exposed administration")
            check_compression(site, headers, False)
            check_compression(site, guest_headers, True)
            for path in ("/admin.html", "/build-support/nav-shell.json", "/workspace.sqlite", "/private_workspace/backup.json"):
                try:
                    urlopen(Request(site + path, headers=headers), timeout=3).close()
                except HTTPError as error:
                    assert error.code == 404, (path, error.code)
                else:
                    raise AssertionError(f"Unexpected public access: {path}")
            try:
                urlopen(Request(site + "/api/config-catalog", headers={**headers,"Content-Type":"application/json"},
                                data=b'{}', method="POST"), timeout=3).close()
            except HTTPError as error:
                assert error.code == 403
            else:
                raise AssertionError("Public gateway must deny configuration changes")
            print("PASS Caddy denies unauthenticated clients, private routes and public configuration writes", flush=True)
            with urlopen(Request(site, headers=guest_headers), timeout=8) as page:
                assert b'data-guest="true"' in page.read()
            for target, method in (("/api/workspace", "PUT"), ("/api/workspace", "DELETE"),
                                   ("/api/config-catalog", "POST"), ("/admin.html", "GET")):
                try:
                    urlopen(Request(site + target, method=method, headers=guest_headers), timeout=8).close()
                except HTTPError as error:
                    assert error.code == 403, (target, method, error.code)
                else:
                    raise AssertionError(f"Guest access was allowed: {method} {target}")
            # All public listeners must use the login, not the access header sent by a client.
            reviewer = {"Authorization": "Basic " + base64.b64encode(f"reviewer:{password}".encode()).decode()}
            # Test-Release verifies the bytes returned at / after lab authentication.
            hashes = json.loads((ROOT / "build-support/nav-shell.json").read_bytes())["public"]
            for role, login in (("lab", headers), ("public", reviewer)):
                with urlopen(Request(site + "/", headers=login), timeout=8) as page:
                    actual = hashlib.sha256(page.read()).hexdigest()
                assert actual == hashes.get(role), (role, actual, hashes.get(role))
            assert hashes["lab"] != hashes["public"]
            print("PASS authenticated lab and public homepage hashes match the release manifest", flush=True)
            for base in (site, secondary, compat):
                for login, spoofed, is_guest, summary in ((headers, "guest", False, True),
                                                          (guest_headers, "reviewer", True, True),
                                                          (reviewer, "lab", False, False)):
                    request = Request(base + "/index.html?view=scenarioSelection",
                                      headers={**login, "X-Performance-LAB-Access": spoofed})
                    with urlopen(request, timeout=8) as page:
                        body = page.read().split(b"<body ", 1)[1].split(b">", 1)[0]
                        assert b'data-shared-lab="public"' in body
                        assert (b'data-guest="true"' in body) == is_guest
                        assert (b'data-scene-summary="true"' in body) == summary
                    with urlopen(Request(base + "/api/scene-advice", headers=login), timeout=8) as response:
                        assert set(json.load(response)) == {"revision", "versionId", "entries", "publishedAt"}
                    try:
                        urlopen(Request(base + "/api/scene-advice", data=b"{}", headers=login), timeout=8).close()
                    except HTTPError as error:
                        assert error.code == 403
                    else:
                        raise AssertionError("Public accounts cannot publish scene advice")
                    with urlopen(Request(base + "/api/scene-limits", headers=login), timeout=8) as response:
                        assert set(json.load(response)) == {"revision", "versionId", "limits", "publishedAt"}
                    try:
                        urlopen(Request(base + "/api/scene-limits", data=b"{}", headers=login), timeout=8).close()
                    except HTTPError as error:
                        assert error.code == 403
                    else:
                        raise AssertionError("Shared accounts must never publish scene limits")
            print("PASS authenticated scene access on all gateway listeners", flush=True)
            test_browser(site, local, {"username": username, "password": password},
                         {"username": "guest", "password": guest_password},
                         {"username": "reviewer", "password": password}, engine)
        except Exception:
            for log in (api_log, gateway_log):
                log.flush()
                log.seek(0)
                print(log.read().decode("utf-8", errors="replace"), file=sys.stderr)
            raise


if __name__ == "__main__":
    from test_super_admin import run as test_super_admin
    test_super_admin()
    main()
    from team_acceptance import legacy_team_checks
    legacy_team_checks("gateway")
