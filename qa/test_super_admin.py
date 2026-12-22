"""Exercise the administrator's credentials, sessions and HTTPS gateway."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack, closing
import json
import os
from pathlib import Path
import ssl
import subprocess
import socket
import sys
from tempfile import TemporaryDirectory
import time
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from playwright.sync_api import sync_playwright

from shared_store import WorkspaceStore
from super_admin import AdminState, COOKIE, IDLE, LOGIN, LOGOUT, MANAGEMENT, PREFIX, SESSION, STEP_UP, WORKBENCH, totp
from test_shared_web import ROOT, free_ports, ready, stop

USER = "qa-super-admin"
PASSWORD = "QA-only-super-admin-passphrase"
FACTOR = b"12345678901234567890"


def credentials_test(directory):
    clock = [3600]
    state = AdminState(directory, clock=lambda: clock[0])
    state.provision(USER, "https://localhost", PASSWORD, FACTOR)
    assert totp(FACTOR, 1) == "287082"  # RFC 6238 SHA-1 vector at 59 seconds, six digits.
    form = {"username": USER, "password": PASSWORD, "code": totp(FACTOR, clock[0] // 30)}
    result, _ = state.authenticate({**form, "password": "wrong"}, "qa")
    assert result == "denied"
    with ThreadPoolExecutor(max_workers=2) as executor:
        first, second = executor.map(lambda _: state.authenticate(form, "qa"), range(2))
    assert {first[0], second[0]} == {"ok", "denied"}, "TOTP must be consumed once across concurrent logins"
    token = (first if first[0] == "ok" else second)[1]
    assert state.session(token)["username"] == USER
    with closing(state.connect()) as connection:
        assert connection.execute("SELECT digest FROM sessions").fetchone()[0] != token.encode()
    for _ in range(5):
        assert state.authenticate(form, "qa")[0] == "denied"
    assert state.authenticate(form, "qa")[0] == "limited"
    clock[0] += IDLE
    assert state.session(token) is None
    form["code"] = totp(FACTOR, clock[0] // 30)
    result, token = state.authenticate(form, "qa")
    assert result == "ok"
    state.control("revoke")
    assert state.session(token) is None
    state.control("disable")
    clock[0] += 30
    form["code"] = totp(FACTOR, clock[0] // 30)
    assert state.authenticate(form, "qa")[0] == "denied"
    state.control("enable")
    # The login code was generated before the clock crossed a step boundary.
    clock[0] += 30
    result, token = state.authenticate(form, "qa")
    assert result == "ok"
    session = state.session(token)
    assert state.authenticate(form, "qa", session)[0] == "denied"
    assert state.authenticate({"code": totp(FACTOR, clock[0] // 30)}, "qa", session)[0] == "ok"
    print("PASS named account, TOTP vector, concurrent replay protection, throttling, idle expiry, revoke and disable")


def fill_login(page):
    page.locator('[name="username"]').fill(USER)
    page.locator('[name="password"]').fill(PASSWORD)
    step = int(time.time()) // 30
    page.locator('[name="code"]').fill(totp(FACTOR, step))
    page.get_by_role("button", name="登录", exact=True).click()
    return step


def launch(stack, command, log, env=None):
    handle = stack.enter_context(log.open("w+b"))
    child = subprocess.Popen(command, env=env, cwd=ROOT, stdout=handle, stderr=subprocess.STDOUT,
                             creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    stack.callback(stop, child)
    return child


def tls_ports():
    # The HTTPS listener needs the same port for TCP and QUIC. Windows may
    # reserve UDP ranges independently, even when a TCP bind succeeded.
    for _ in range(128):
        ports = free_ports(5)
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
            try:
                probe.bind(("127.0.0.1", ports[0]))
            except OSError:
                continue
            return ports
    raise RuntimeError("Cannot allocate a loopback TCP/UDP test port")


def gateway_test(directory):
    caddy = Path(os.environ["LAB_QA_CADDY"])
    engine = os.environ["PLAYWRIGHT_CHROMIUM_EXECUTABLE"]
    gateway_port, plain_port, editor_port, publisher_port, admin_port = tls_ports()
    origin = f"https://127.0.0.1:{gateway_port}"
    plain = f"http://127.0.0.1:{plain_port}"
    auth_dir = directory / "super-admin"
    auth_dir.mkdir()
    state = AdminState(auth_dir)
    state.provision(USER, origin, PASSWORD, FACTOR)
    db = directory / "workspace.sqlite"
    store = WorkspaceStore(db)
    initial = store.get(admin=True)
    gateway_hash = subprocess.check_output(
        [str(caddy), "hash-password", "--plaintext", "QA-only-gateway-passphrase"], text=True).strip()
    global_tls = directory / "global.caddy"
    global_tls.write_text("skip_install_trust\nauto_https disable_redirects\n", encoding="utf-8")
    site_tls = directory / "site.caddy"
    site_tls.write_text("tls internal\nbind 127.0.0.1\n", encoding="utf-8")
    direct = directory / "direct.caddy"
    direct.write_text(f"{plain} {{\n bind 127.0.0.1\n import lab_workbench\n}}\n", encoding="utf-8")
    env = {**os.environ, "LAB_SITE": origin, "LAB_GATEWAY_HASH": gateway_hash, "LAB_EDITOR_PORT": str(editor_port),
           "LAB_TLS_GLOBAL_IMPORT": str(global_tls), "LAB_TLS_CONFIG_IMPORT": str(site_tls),
           "LAB_HTTP_ACCESS_IMPORT": str(direct), "XDG_DATA_HOME": str(directory), "XDG_CONFIG_HOME": str(directory)}
    root_ca = directory / "caddy" / "pki" / "authorities" / "local" / "root.crt"
    with ExitStack() as stack:
        # Keep the source directory first with both embedded and regular Python runtimes.
        bootstrap = "import runpy,sys;sys.path.insert(0,sys.argv.pop(1));sys.argv[0]=sys.argv.pop(1);runpy.run_path(sys.argv[0],run_name='__main__')"
        api = launch(stack, [sys.executable, "-B", "-X", "utf8", "-c", bootstrap,
                     str(ROOT), str(ROOT / "serve_shared.py"), "--db", str(db), "serve",
                     "--editor-port", str(editor_port), "--admin-port", str(publisher_port),
                     "--catalog-port", str(admin_port), "--super-admin-origin", origin], directory / "api.log")
        gateway = launch(stack, [str(caddy), "run", "--config", str(ROOT / "deploy/Caddyfile"), "--adapter", "caddyfile"],
                         directory / "caddy.log", env)
        try:
            # Caddy serves the plain HTTP 404 itself, even before the upstream listens.
            ready(f"http://127.0.0.1:{editor_port}/healthz", 200, (api, gateway))
            ready(plain + LOGIN, 404, (api, gateway))
            # Verify the TLS handshake with the test CA before involving the browser.
            for _ in range(50):
                if root_ca.is_file():
                    break
                time.sleep(.1)
            context = ssl.create_default_context(cafile=str(root_ca))
            for attempt in range(50):
                try:
                    with urlopen(origin + LOGIN, context=context, timeout=5) as response:
                        assert response.status == 200 and b'name="code"' in response.read()
                    break
                except URLError as error:
                    if getattr(error.reason, "reason", None) != "TLSV1_ALERT_INTERNAL_ERROR" or attempt == 49:
                        raise
                    time.sleep(.1)

            def denied(url, status, headers=None):
                try:
                    urlopen(Request(url, headers=headers or {}), context=context, timeout=5).close()
                except HTTPError as error:
                    assert error.code == status, (url, error.code)
                else:
                    raise AssertionError(f"Authorization unexpectedly allowed {url}")

            spoof = {"X-Performance-LAB-Admin-TLS": "verified"}
            denied(plain + LOGIN, 404, spoof)
            denied(origin + PREFIX + "/manage/api/workspace", 401, spoof)
            denied(origin + PREFIX + "/api/scene-limits", 401, spoof)
            denied(origin + PREFIX + "/api/scene-advice", 401, spoof)
            denied(f"http://127.0.0.1:{editor_port}" + LOGIN, 404)
            denied(origin + "/admin.html", 401)

            with sync_playwright() as playwright:
                browser = playwright.chromium.launch(executable_path=engine, headless=True)
                # The loopback test certificate is private to this test. The trusted TLS probe is above.
                browser_context = browser.new_context(ignore_https_errors=True)
                page = browser_context.new_page()
                page.goto(origin + PREFIX + "/")
                assert page.url == origin + LOGIN
                bad = browser_context.request.post(origin + LOGIN,
                    form={"username": USER, "password": PASSWORD, "code": "000000"},
                    headers={"Origin": "https://unrelated.example"})
                assert bad.status == 403
                with page.expect_response(origin + LOGIN) as login:
                    login_step = fill_login(page)
                assert login.value.status == 303, login.value.status
                page.wait_for_url(origin + WORKBENCH)
                assert page.evaluate("LAB_SHARED.mode === 'local'")
                assert page.evaluate("LAB_SHARED.revision()") == initial["revision"]
                assert page.evaluate("LAB_SHARED.sceneLimits().revision") == 0
                limits_api = origin + PREFIX + "/api/scene-limits"
                limits = {"revision": 0, "versionId": "default", "limits": {"fastF": 10, "fastP": 20, "bulkF": 10, "bulkP": 50}}
                assert browser_context.request.post(limits_api, data=limits, headers={"Origin": origin}).status == 403
                first_limit = page.evaluate("(change) => LAB_SHARED.sceneLimits(change)", limits)
                assert first_limit["revision"] == 1 and first_limit["history"][0]["actor"] == USER
                advice_api = origin + PREFIX + "/api/scene-advice"
                advice = dict(revision=0, versionId="default", entries=[], workspaceRevision=initial["revision"],
                              limitVersionId=first_limit["versionId"])
                assert browser_context.request.post(advice_api, data=advice, headers={"Origin": origin}).status == 403
                assert page.evaluate("change => LAB_SHARED.sceneAdvice(change).revision", advice) == 0
                assert store.get(admin=True) == initial
                cookie = next(item for item in browser_context.cookies() if item["name"] == COOKIE)
                assert cookie["secure"] and cookie["httpOnly"] and cookie["sameSite"] == "Strict"
                assert cookie["path"] == PREFIX + "/"
                page.goto(origin + WORKBENCH + "?view=performanceAnalysis")
                assert page.locator('.side button[aria-current="page"]').get_attribute("data-view") == "performanceAnalysis"
                # Real HTTPS session and CSRF checks without binding or calling a provider.
                page.locator('#ai-settings [data-ai="settings"]').click()
                page.locator('#ai-secret').wait_for()
                page.locator('#ai-dialog [data-ai="close"]').first.click()
                assert page.evaluate("""async()=> (await fetch(document.body.dataset.labApi+'/api/ai/preferences',{
                    method:'POST',headers:{'X-Lab-AI':'1','Content-Type':'application/json'},body:'{}'
                })).status""")==403
                page.goto(origin + MANAGEMENT + "?view=review")
                assert page.evaluate("LAB_SHARED.mode") == "admin"
                assert page.get_by_role("link", name="身份复核").count() == 1
                assert page.evaluate("LAB_SHARED.backup()") == initial["workspace"]

                auth_api = origin + PREFIX + "/manage/api/workspace"
                csrf = page.locator("body").get_attribute("data-lab-csrf")
                assert browser_context.request.put(auth_api, data={}, headers={"Origin": origin}).status == 403
                assert browser_context.request.put(auth_api, data={}, headers={
                    "Origin": "https://unrelated.example", "X-LAB-CSRF": csrf}).status == 403
                with closing(state.connect()) as connection, connection:
                    connection.execute("UPDATE sessions SET verified=?", (state.now() - STEP_UP,))
                rollback = {"revision": 1, "versionId": first_limit["versionId"],
                            "restoreFrom": 0, "restoreVersionId": "default"}
                stale = browser_context.request.post(limits_api, data=rollback,
                    headers={"Origin": origin, "X-LAB-CSRF": csrf})
                assert stale.status == 403 and stale.json()["code"] == "STEP_UP_REQUIRED"
                assert store.scene_limits()["revision"] == 1
                expired = browser_context.request.post(advice_api, data=advice,
                    headers={"Origin": origin, "X-LAB-CSRF": csrf})
                assert expired.status == 403 and expired.json()["code"] == "STEP_UP_REQUIRED"
                before = browser_context.request.put(auth_api,
                    data={"revision": initial["revision"], "workspace": initial["workspace"], "restore": True},
                    headers={"Origin": origin, "X-LAB-CSRF": csrf})
                assert before.status == 403 and before.json()["code"] == "STEP_UP_REQUIRED"
                assert store.get(admin=True) == initial

                verify = browser_context.new_page()
                verify.goto(origin + SESSION)
                # Use the next accepted step if the test is still in the login interval.
                verify_step = max(login_step + 1, int(time.time()) // 30)
                verify.locator('[name="code"]').fill(totp(FACTOR, verify_step))
                verify.get_by_role("button", name="复核身份").click()
                assert "身份已复核" in verify.locator('[role="alert"]').inner_text()
                restored = browser_context.request.post(limits_api, data=rollback,
                    headers={"Origin": origin, "X-LAB-CSRF": csrf})
                assert restored.ok and restored.json()["revision"] == 2
                assert store.get(admin=True) == initial
                modified = {**initial["workspace"], "seq": initial["workspace"]["seq"] + 1}
                new_state = page.evaluate("(workspace) => LAB_SHARED.restore(workspace)", modified)
                assert new_state["seq"] == modified["seq"]
                copy, = auth_dir.glob("workspace-before-restore-*.json")
                assert json.loads(copy.read_text(encoding="utf-8")) == initial["workspace"]
                with closing(state.connect()) as connection:
                    assert [tuple(row) for row in connection.execute(
                        "SELECT actor,outcome FROM audit WHERE event='advice.publish' ORDER BY rowid"
                    )] == [(USER, "started"), (USER, "200"), (USER, "step_up_required")]
                    assert [tuple(row) for row in connection.execute(
                        "SELECT actor,event,outcome FROM audit WHERE event LIKE 'scene.%' ORDER BY rowid"
                    )] == [(USER, "scene.publish", "started"), (USER, "scene.publish", "200"),
                           (USER, "scene.rollback", "step_up_required"), (USER, "scene.rollback", "started"),
                           (USER, "scene.rollback", "200")]
                    assert [tuple(row) for row in connection.execute(
                        "SELECT actor,outcome FROM audit WHERE event='workspace.restore' ORDER BY rowid"
                    )] == [(USER, "step_up_required"), (USER, "started"), (USER, "200")]
                page.get_by_role("button", name="退出登录").click()
                assert page.url == origin + LOGIN
                assert browser_context.request.get(auth_api, headers={
                    "Cookie": COOKIE + "=" + cookie["value"]}).status == 401
                assert browser_context.request.get(origin + LOGOUT, max_redirects=0).status == 403
                browser.close()
        except Exception:
            for log in ("api.log", "caddy.log"):
                print((directory / log).read_text(encoding="utf-8", errors="replace"), file=sys.stderr)
            raise
    print("PASS HTTPS login, role views, authorization and CSRF, step-up, audited backup/restore, logout and HTTP blocking")


def run():
    with TemporaryDirectory(prefix="lab-super-admin-", dir=os.environ.get("LAB_QA_SCRATCH")) as scratch:
        directory = Path(scratch)
        state = directory / "state"
        state.mkdir()
        credentials_test(state)
        gateway_test(directory)


if __name__ == "__main__":
    run()
