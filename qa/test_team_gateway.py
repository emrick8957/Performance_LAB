"""V1.2.1 end-to-end gateway checks. Loopback HTTPS, disposable SQLite, synthetic data."""

import hashlib
import json
import os
import re
import sqlite3
import ssl
import subprocess
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack, closing, contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from urllib.error import URLError
from urllib.request import urlopen
from uuid import uuid4

from playwright.sync_api import expect, sync_playwright
from waitress import create_server

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from test_ai_analysis import GPT, SECRET, fixture_scope, populate
from test_shared_web import ready
from test_super_admin import (
    FACTOR,
    LOGIN,
    MANAGEMENT,
    PASSWORD,
    USER,
    WORKBENCH,
    AdminState,
    fill_login,
    launch,
    tls_ports,
)
from test_team_ai import ADMIN, PRICE, Wire

from ai_scope import AIError
from serve_shared import named_site
from team_gateway import CLEANUP_INTERVAL, CLEANUP_RETRY, Gateway, exclusive, personal_enabled
from team_state import CLEANUP_BATCH, digest, event

PW = "temporary-qa-only"
BASIC = "QA-only-gateway-passphrase"


@contextmanager
def site(transport, *, paging=False):
    """An actual AdminState, member gateway and Caddy configuration. No changes to system trust."""
    caddy = Path(os.environ["LAB_QA_CADDY"])
    tls, http, upstream, *_ = tls_ports()
    origin = f"https://127.0.0.1:{tls}"
    plain = f"http://127.0.0.1:{http}"
    with (
        TemporaryDirectory(
            prefix="team-qa-", dir=os.environ.get("LAB_QA_SCRATCH")
        ) as tmp,
        ExitStack() as stack,
    ):
        path = Path(tmp)
        (path / "super-admin").mkdir()
        AdminState(path / "super-admin").provision(USER, origin, PASSWORD, FACTOR)
        store = (
            populate(tmp, (1024, 2048, 4096, 8192), (1, 2, 4, 8, 16, 32, 64))
            if paging else populate(tmp)
        )
        assert not personal_enabled(store)
        stack.enter_context(exclusive(store))
        app, gateway = named_site(
            store, ROOT / "dist", origin, create=True, transport=transport
        )
        assert personal_enabled(store)
        server = create_server(app, host="127.0.0.1", port=upstream, threads=8)
        worker = threading.Thread(target=server.run, daemon=True)
        worker.start()
        stack.callback(worker.join, 3)
        stack.callback(server.close)
        hashed = subprocess.check_output(
            [str(caddy), "hash-password", "--plaintext", BASIC], text=True
        ).strip()
        files = {
            "LAB_TLS_GLOBAL_IMPORT": "skip_install_trust\nauto_https disable_redirects\n",
            "LAB_TLS_CONFIG_IMPORT": "tls internal\nbind 127.0.0.1\n",
            "LAB_HTTP_ACCESS_IMPORT": plain
            + " {\n bind 127.0.0.1\n import lab_workbench\n}\n",
            "LAB_GUEST_AUTH_IMPORT": "guest " + hashed + "\n",
        }
        env = {k: v for k, v in os.environ.items() if not k.startswith("LAB_")}
        env.update(
            LAB_SITE=origin,
            LAB_GATEWAY_HASH=hashed,
            LAB_EDITOR_PORT=str(upstream),
            XDG_DATA_HOME=tmp,
            XDG_CONFIG_HOME=tmp,
            APPDATA=tmp,
        )
        for name, text in files.items():
            file = path / (name + ".caddy")
            file.write_text(text, encoding="utf8")
            env[name] = str(file)
        caddy_process = launch(
            stack,
            [
                str(caddy),
                "run",
                "--config",
                str(ROOT / "deploy/Caddyfile"),
                "--adapter",
                "caddyfile",
            ],
            path / "caddy.log",
            env,
        )
        ready(plain + "/member/login", 404, [caddy_process])
        root = path / "caddy/pki/authorities/local/root.crt"
        for i in range(60):
            try:
                context = ssl.create_default_context(cafile=str(root))
                with urlopen(origin + "/member/login", context=context, timeout=5) as r:
                    assert r.status == 200 and b"password" in r.read()
                break
            except (OSError, URLError):
                if i == 59:
                    raise
                time.sleep(0.1)
        pw = stack.enter_context(sync_playwright())
        browser = pw.chromium.launch(
            executable_path=os.environ["PLAYWRIGHT_CHROMIUM_EXECUTABLE"]
        )
        stack.callback(browser.close)
        yield origin, browser, store, gateway, plain


def tab(browser, errors, account=None):
    params = (
        {"http_credentials": {"username": account, "password": BASIC}}
        if account
        else {}
    )
    page = browser.new_page(
        ignore_https_errors=True, viewport={"width": 1480, "height": 960}, **params
    )
    page.set_default_timeout(8000)
    page.on("pageerror", lambda exc: errors.append(str(exc)))
    return page


def control(browser, origin, errors):
    p = tab(browser, errors)
    p.goto(origin + LOGIN)
    fill_login(p)
    p.wait_for_url(origin + WORKBENCH)
    p.goto(origin + MANAGEMENT)
    expect(p.locator('[data-team-action="users"]')).to_be_visible()
    return p


def send(p, op, data=None, status=200):
    result = p.evaluate(
        """async ([op,data])=>{
      const res=await fetch(LAB_TEAM.api+'/api/'+op,{method:'POST',headers:{'X-LAB-CSRF':LAB_TEAM.csrf,'Content-Type':'application/json'},body:JSON.stringify(data)});
      return [res.status,await res.json()];
    }""",
        [op, data or {}],
    )
    assert result[0] == status, (op, result[0], result[1].get("error"))
    return result[1]


def button(p, action):
    p.locator('[data-team-action="' + action + '"]:visible').first.click()


def create(admin, login, role):
    button(admin, "users")
    button(admin, "create")
    for k, v in {
        "login": login,
        "name": "测试成员 " + login,
        "roster": "staff-" + login,
    }.items():
        admin.locator("#tm-" + k).fill(v)
    admin.locator("#tm-role").select_option(role)
    admin.locator("#tm-confirmed").check()
    admin.locator("#tm-form [type=submit]").click()
    ticket = admin.locator("#tm-form code").first.inner_text()
    button(admin, "close")
    return ticket


def member(browser, origin, errors, login, ticket=None, recovery=None, password=PW):
    p = tab(browser, errors)
    op = "recover" if recovery else "activate" if ticket else "login"
    p.goto(origin + "/member/" + op)
    values = {"login": login, "password": password}
    if ticket:
        values.update(ticket=ticket, repeat=password)
    if recovery:
        values.update(recovery=recovery)
    for k, v in values.items():
        p.locator('[name="' + k + '"]').fill(v)
    p.locator("#submit").click()
    new = None
    if ticket:
        expect(p.locator("#secret")).to_be_visible()
        new = p.locator("#secret").inner_text()
        p.locator("#saved").check()
        p.locator("#go").click()
    p.wait_for_url(origin + "/member/index.html")
    expect(p.locator('[data-team-action="profile"]')).to_be_visible()
    p.wait_for_function("window.labReady === true")
    return p, new


def publish(admin, model=GPT, effort="xhigh", price=PRICE):
    for pool in ("team", "default", "shared", "test"):
        send(
            admin,
            "team/ai/limits",
            {"scope": pool, "dayMicros": 2_000_000, "monthMicros": 2_000_000},
        )
    v = send(admin, "team/ai/state")["version"]
    draft = send(
        admin, "team/ai/catalog", {"provider": "gpt", "key": SECRET, "version": v}
    )
    cfg = {
        "provider": "gpt",
        "model": model,
        "effort": effort,
        "tools": True,
        "draft": draft["draft"],
        "version": draft["version"],
        "price": price,
    }
    proof = send(admin, "team/ai/test", cfg)["proof"]
    send(admin, "team/ai/publish", dict(cfg, proof=proof, confirm=True))
    return cfg


def analyze(a, intent):
    scope = send(a, "ai/scope", {"intent": intent})
    payload = {
        "messageId": uuid4().hex,
        "question": "QA_PRIVATE_TEAM_121",
        "once": False,
        "temporary": False,
        "target": None,
        "version": 0,
        "session": None,
        "generation": send(a, "ai/preferences")["generation"],
        "intent": intent,
        "scopeId": scope["scopeId"],
    }
    payload.update(ticket=send(a, "ai/preview", payload)["ticket"])
    job = send(a, "ai/start", payload)
    for _ in range(100):
        r = send(a, "ai/poll", {"job": job["job"]})
        if r["status"] != "running":
            assert r["status"] == "done", r.get("error")
            return {"session": r["result"]["session"]}
        a.wait_for_timeout(70)
    raise AssertionError("analysis timed out")


def check_paging(page, origin, role, member_account):
    prefix = "/member" if member_account else ""
    base = origin + prefix
    light = base + "/api/workspace?projection=light"
    validated = member_account and role in ("analyst", "engineer")
    page.set_default_timeout(15000)
    for view, stem in (("history", ""), ("compare", "cmp-")):
        with page.expect_response(light) as loaded:
            page.goto(base + "/index.html?view=" + view)
        page.wait_for_function("window.labReady === true")
        assert page.evaluate("LAB_TEAM.role") == role
        assert loaded.value.status == 200
        assert bool(loaded.value.headers.get("x-lab-workspace-tag")) == validated
        if view == "history":
            with page.expect_response(light) as refreshed:
                page.locator('.b7table [data-b7="sort"][data-k="qps"]').click()
            response = refreshed.value
            assert response.status == (204 if validated else 200)
            assert bool(response.request.headers.get("x-lab-workspace-tag")) == validated
            if validated:
                assert response.headers["x-lab-workspace-tag"] == loaded.value.headers["x-lab-workspace-tag"]
            if role in ("visitor", "shared"):
                expect(page.locator('[data-b7="export"]')).to_have_count(0)
        rows = page.locator(".b7table tbody tr[data-t108-row]")
        previous = page.locator(f'.b7pager [data-b7="{stem}prev"]')
        following = page.locator(f'.b7pager [data-b7="{stem}next"]')
        expect(previous).to_be_disabled()
        expect(following).to_be_enabled()
        expect(rows).to_have_count(50)
        if view == "compare":
            rows.first.locator('input[data-b7check="pick"]').check()
        keys = "rows => rows.map(r => r.dataset.t108Row)"
        first = rows.evaluate_all(keys)
        check = base + "/api/account/view" if validated else light
        with page.expect_response(check) as next_read:
            following.click()
        assert next_read.value.status == 200
        expect(rows).to_have_count(6)
        expect(following).to_be_disabled()
        assert len(set(first + rows.evaluate_all(keys))) == 56
        with page.expect_response(check) as prev_read:
            previous.click()
        assert prev_read.value.status == 200
        expect(rows).to_have_count(50)
        assert rows.evaluate_all(keys) == first
        if view == "compare":
            expect(rows.first.locator('input[data-b7check="pick"]')).to_be_checked()
        if role in ("visitor", "shared"):
            expect(page.locator('[data-ai-id],[data-ai-page]')).to_have_count(0)


def check_member_navigation(page, origin, store):
    """Continue from compare with a picked row, then set a history sort."""
    base = origin + "/member"
    stamp = page.evaluate("performance.timeOrigin")
    revision = page.evaluate("LAB_SHARED.revision()")
    selected = page.evaluate("Array.from(B7.picked)")
    assert len(selected) == 1

    def move(view, travel=None):
        with (
            page.expect_response(base + "/api/account/view") as account,
            page.expect_response(lambda r: r.url == base + "/api/workspace?projection=light"
                                 and r.request.resource_type == "fetch") as light,
        ):
            if travel:
                travel()
            else:
                page.locator(f'.side button[data-view="{view}"]').click()
        assert account.value.status == 200
        response = light.value
        assert response.status == 204
        tag = response.request.headers["x-lab-workspace-tag"]
        assert tag and response.headers["x-lab-workspace-tag"] == tag
        page.wait_for_function("view => S.view === view", arg=view)
        assert page.evaluate("performance.timeOrigin") == stamp
        expect(page).to_have_url(base + "/index.html?view=" + view)
        expect(page.locator(f'.side [data-view="{view}"]')).to_have_attribute("aria-current", "page")

    move("performanceAnalysis")
    move("history")
    page.locator('.b7table [data-b7="sort"][data-k="qps"]').click()
    move("performanceAnalysis", page.go_back)
    move("history", page.go_forward)
    assert page.evaluate("B7.sort") == "qps"
    move("performanceAnalysis")
    # Two synchronous gestures, real gateway responses in arbitrary order.
    page.evaluate("Promise.all([go('history'), go('compare')])")
    assert page.evaluate("S.view") == "compare"
    assert page.evaluate("Array.from(B7.picked)") == selected
    move("scenarioSelection")
    move("compare")

    # A lock change without a new revision invalidates the light snapshot.
    key = "qa-" + uuid4().hex
    with store.named_command() as db:
        db.execute("INSERT INTO work_frozen VALUES('lock',?,?)", (key, "test"))
    try:
        with page.expect_response(lambda r: r.request.resource_type == "document"
                                  and r.url == base + "/index.html?view=performanceAnalysis"):
            page.locator('.side button[data-view="performanceAnalysis"]').click()
        page.wait_for_function(
            "old => performance.timeOrigin !== old && window.labReady && S.view === 'performanceAnalysis'",
            arg=stamp,
        )
        assert page.evaluate("LAB_SHARED.revision()") == revision
    finally:
        with store.named_command() as db:
            db.execute("DELETE FROM work_frozen WHERE kind='lock' AND obj=?", (key,))
    # The previous page had a lock. Start from a new, validated light read.
    page.goto(base + "/index.html?view=compare")
    page.wait_for_function("window.labReady && S.view==='compare'")
    assert page.evaluate("!!document.body.dataset.labCore && !window.katex")
    calls = []

    def record(response):
        if response.url.startswith(base + "/api/workspace"):
            calls.append(response)

    page.on("response", record)
    try:
        page.locator('[data-b7="case-compare"]').first.click()
        page.wait_for_function("S.view==='caseCompare' && !!LAB_SHARED.comparison()")
    finally:
        page.remove_listener("response", record)
    assert len(calls) == 1
    response = calls[0]
    assert response.status == 200 and response.url == base + "/api/workspace?projection=dual"
    assert response.request.headers["x-lab-workspace-tag"] == response.headers["x-lab-workspace-tag"]
    assert set(response.json()) == {"revision", "dualPath"}
    # Render a synthetic expression without sending an AI request.
    page.evaluate(r"""() => {
        const el = document.createElement('aside');
        el.id = 'qa-math';
        document.body.append(el);
        el.innerHTML = labAnswerMarkup('\\(x^2+1\\)', {escape:esc});
    }""")
    page.wait_for_selector("#qa-math .katex", state="attached")
    print("PASS member dual transfer and deferred formula rendering")
    print("PASS validated member table navigation, selection, race, history and lock invalidation")


def test_paging_roles():
    errors = []
    with site(Wire(), paging=True) as (origin, browser, store, _, _):
        admin = control(browser, origin, errors)
        before = store.get(admin=True)
        for role in ("engineer", "analyst", "visitor"):
            login = "qa-" + role
            page, _ = member(browser, origin, errors, login, create(admin, login, role))
            check_paging(page, origin, role, True)
            if role in ("analyst", "engineer"):
                check_member_navigation(page, origin, store)
            page.close()
        for login, role in (("lab", "shared"), ("guest", "visitor")):
            page = tab(browser, errors, login)
            check_paging(page, origin, role, False)
            page.close()
        assert not errors, errors
        assert store.get(admin=True) == before
    print("PASS member and shared paging, selections, conditional refresh and read-only controls")


def check_cleanup_schedule(gateway):
    entered, release = threading.Event(), threading.Event()

    def slow(*, scheduled):
        assert scheduled
        entered.set()
        assert release.wait(10)
        return False

    with patch("team_gateway.time") as clock:
        due = gateway.next_cleanup
        clock.monotonic.return_value = due
        with (
            patch.object(gateway.state, "cleanup", side_effect=slow) as state,
            patch.object(gateway.ai, "cleanup", return_value=False) as ai,
            ThreadPoolExecutor(max_workers=4) as pool,
        ):
            owner = pool.submit(gateway._maintenance)
            try:
                assert entered.wait(5)
                followers = [pool.submit(gateway._maintenance) for _ in range(3)]
                for task in followers:
                    task.result(5)
                assert not pool.submit(gateway.maintenance_stats).result(5)["ai"]["ok"]
            finally:
                release.set()
            owner.result(5)
            state.assert_called_once_with(scheduled=True)
            ai.assert_called_once_with(scheduled=True)
        due += CLEANUP_INTERVAL
        clock.monotonic.return_value = due
        # A busy business database defers only that scheduled job.
        store = gateway.state.store
        with gateway.state.transaction() as db:
            assert db.execute("PRAGMA busy_timeout").fetchone()[0] == 8000
            db.execute("UPDATE team_meta SET cleanup=0")
        with closing(store.connect()) as blocker:
            blocker.execute("BEGIN IMMEDIATE")
            started = time.monotonic()
            gateway._maintenance()
            assert time.monotonic() - started < 3
        assert gateway.next_cleanup == due + CLEANUP_RETRY
        for _ in range(5):
            gateway._maintenance()
        counts = gateway.maintenance_stats()
        assert counts["state"] == dict(ok=1, deferred=1, failed=0, more=0)
        assert counts["ai"] == dict(ok=2, deferred=0, failed=0, more=0)
        clock.monotonic.return_value = gateway.next_cleanup
        gateway._maintenance()
        assert gateway.maintenance_stats()["state"]["ok"] == 2
        assert gateway.maintenance_stats()["ai"]["ok"] == 2
        assert counts["state"]["ok"] == 1

        # A competing writer on either private file leaves both watermarks intact.
        for i, path in enumerate((gateway.state.path, gateway.state.watermark), 1):
            clock.monotonic.return_value = gateway._cleanup_due["ai"]
            with closing(sqlite3.connect(path)) as blocker:
                blocker.execute("BEGIN IMMEDIATE")
                started = time.monotonic()
                gateway._maintenance()
                assert time.monotonic() - started < 3
            assert gateway.maintenance_stats()["ai"]["deferred"] == i
            assert gateway._cleanup_due["ai"] == clock.monotonic.return_value + CLEANUP_RETRY
        with gateway.state.transaction() as db:
            assert db.execute("PRAGMA busy_timeout").fetchone()[0] == 8000


def check_cleanup_batches(gateway):
    team, ai = gateway.state, gateway.ai
    login = "cleanup-qa"
    info = team.manage(ADMIN, "create", dict(
        name="QA", role="analyst", roster=login, login=login, confirmed=True, ai=True
    ))
    sid, _ = team.authenticate("activate", dict(login=login, password=PW, ticket=info["ticket"]), "qa")
    actor = team.session(sid)
    expired = {digest(raw): raw for raw in (f"{i:043d}" for i in range(CLEANUP_BATCH + 1))}
    with team.transaction() as db:
        db.execute("UPDATE team_meta SET cleanup=0")
        for key in expired:
            db.execute("INSERT INTO member_sessions VALUES(?,?,?,0,0,'qa')", (key, actor["id"], actor["epoch"]))
            db.execute("INSERT INTO ai_thread(wid,owner,tid,expires) VALUES(?,?,?,0)", (team.wid, actor["id"], key))
            ai.tickets[key] = {"expires": 0}
        db.execute("INSERT INTO ai_thread(wid,owner,tid,expires) VALUES(?,?,'live',?)",
                   (team.wid, actor["id"], int(time.time()) + 3600))
    with closing(team.store.connect()) as db, db:
        for _ in expired:
            event(db, actor, "QA")
        db.execute("UPDATE team_events SET at=0 WHERE action='QA'")
    with patch("team_gateway.time") as clock:
        clock.monotonic.return_value = max(gateway._cleanup_due.values())
        gateway._maintenance()
        assert gateway.maintenance_stats()["state"]["more"] == gateway.maintenance_stats()["ai"]["more"] == 1
        assert gateway.next_cleanup == clock.monotonic.return_value + CLEANUP_RETRY
        assert team.session(sid) and len(ai.tickets) == 1
        with closing(team.connect()) as db:
            stale, = db.execute("SELECT sid FROM member_sessions WHERE seen=0")
            assert not team.session(expired[stale[0]])
            leftover, = db.execute("SELECT tid FROM ai_thread WHERE expires=0")
            deleted = {row[0] for row in db.execute("SELECT tid FROM ai_deleted")}
            assert deleted == set(expired) - {leftover[0]}
            try:
                ai._thread(db, actor, leftover[0])
            except AIError as error:
                assert error.status == 404
            else:
                raise AssertionError("Expired history visible during batched cleanup")
        clock.monotonic.return_value = gateway.next_cleanup
        gateway._maintenance()
        with closing(team.store.connect()) as db:
            assert not db.execute("SELECT 1 FROM team_events WHERE action='QA'").fetchone()
        with closing(team.connect()) as db:
            assert not db.execute("SELECT 1 FROM member_sessions WHERE seen=0").fetchone()
            assert {row[0] for row in db.execute("SELECT tid FROM ai_deleted")} == set(expired)
            assert ai._thread(db, actor, "live") and not ai.tickets
        # Corrupt a disposable fence. The gateway must propagate this error.
        with closing(sqlite3.connect(team.watermark)) as db, db:
            db.execute("UPDATE high_water SET position=position+1")
        clock.monotonic.return_value = gateway.next_cleanup
        try:
            gateway._maintenance()
        except RuntimeError as error:
            assert "水位" in str(error)
            assert gateway.maintenance_stats()["ai"]["failed"] == 1
        else:
            raise AssertionError("Private watermark failure was deferred")


def test_maintenance():
    with TemporaryDirectory(dir=os.environ.get("LAB_QA_SCRATCH")) as tmp:
        origin = "https://localhost"
        root = Path(tmp) / "super-admin"
        root.mkdir()
        auth = AdminState(root)
        auth.provision(USER, origin, PASSWORD, FACTOR)
        gateway = Gateway(populate(tmp), auth, origin, create=True, transport=Wire())
        check_cleanup_schedule(gateway)
        check_cleanup_batches(gateway)
    print("PASS scheduled cleanup single runner, busy retry, expiry, tombstones and watermark")


def run():
    test_maintenance()
    test_paging_roles()
    wire = Wire()
    errors = []
    with site(wire) as (origin, browser, store, gateway, plain):
        admin = control(browser, origin, errors)
        admin.set_default_timeout(15000)
        ticket = create(admin, "alice", "analyst")
        a, recovery = member(browser, origin, errors, "alice", ticket)
        b, _ = member(browser, origin, errors, "bob", create(admin, "bob", "engineer"))
        visitor, _ = member(
            browser, origin, errors, "carol", create(admin, "carol", "visitor")
        )
        a2, _ = member(browser, origin, errors, "alice")
        assert a.evaluate("LAB_TEAM.role") == "analyst"
        for p in (a, b, visitor):
            v = send(p, "account/view")
            assert [v["revision"], v["restoreEpoch"], v["epoch"]] == p.evaluate(
                "[LAB_SHARED.revision(), LAB_SHARED.restoreEpoch(), LAB_TEAM.epoch]"
            )
        for path in ("/member/", "/member/index.html", "/member/api/workspace"):
            zipped = a.request.get(origin + path, headers={"Accept-Encoding": "gzip"})
            plain_body = a.request.get(origin + path, headers={"Accept-Encoding": "identity"})
            assert zipped.status == plain_body.status == 200
            assert zipped.headers.get("content-encoding") == "gzip"
            assert "no-store" in zipped.headers["cache-control"]
            assert zipped.body() == plain_body.body()
        assert "content-encoding" not in a.request.get(origin + "/member/login").headers
        stamp = a.evaluate("performance.timeOrigin")
        a.locator('button[data-view="performanceAnalysis"]').first.click()
        a.wait_for_function("S.view==='performanceAnalysis'")
        a.go_back()
        a.wait_for_function("S.view==='overview'")
        a.go_forward()
        a.wait_for_function("S.view==='performanceAnalysis'")
        a.locator('button[data-view="overview"]').first.click()
        a.wait_for_function("S.view==='overview'")
        assert a.evaluate("performance.timeOrigin") == stamp
        a.evaluate("window.qaPersonalNav=document.querySelector('.side [data-team-action=history]')")
        a.locator('button[data-view="scenarioSelection"]').click()
        a.wait_for_function("S.view==='scenarioSelection'")
        assert a.evaluate("performance.timeOrigin") == stamp
        assert a.evaluate("qaPersonalNav===document.querySelector('.side [data-team-action=history]')")
        assert a.locator('.topright [data-team-action="history"]').count() == 0
        a.locator('button[data-view="overview"]').click()
        a.wait_for_function("S.view==='overview'")
        assert a.evaluate("performance.timeOrigin") == stamp
        for path in ("/super-admin/index.html","/super-admin/admin.html","/super-admin/api/workspace","/super-admin/manage/api/workspace"):
            zipped=admin.request.get(origin+path,headers={"Accept-Encoding":"gzip"})
            identity_response=admin.request.get(origin+path,headers={"Accept-Encoding":"identity"})
            assert zipped.status==identity_response.status==200,(path,zipped.status,identity_response.status)
            assert zipped.headers.get("content-encoding")=="gzip"
            assert "no-store" in zipped.headers["cache-control"]
            if "workspace" in path: assert zipped.body()==identity_response.body()
        print("PASS member/admin compression, checked history and same-document scenario navigation")
        assert b.evaluate("LAB_TEAM.role") == "engineer"
        for p in (a, b, visitor):
            expect(
                p.locator('[data-team-action="users"],[data-team-action="model"]')
            ).to_have_count(0)
            send(p, "team/users/list", status=403)
            send(p, "team/ai/state", status=403)
            send(p, "work/audit/list", status=403)
        send(visitor, "ai/history", status=403)
        login = a.request.post(
            origin + "/member/activate",
            headers={"Origin": origin},
            data={"login": "alice", "password": PW, "ticket": ticket},
        )
        assert login.status == 401
        for cookie in a.context.cookies():
            if cookie["name"] == "__Secure-LabMember":
                assert (
                    cookie["secure"]
                    and cookie["httpOnly"]
                    and cookie["sameSite"] == "Strict"
                )
        assert (
            a.request.post(
                origin + "/member/api/account/check",
                headers={"Origin": origin},
                data={},
            ).status
            == 403
        )
        assert a.request.get(plain + "/member/index.html").status == 404
        for user, role in (("lab", "shared"), ("guest", "visitor")):
            p = tab(browser, errors, user)
            response = p.goto(origin + "/index.html")
            plain_page, count = re.subn(
                rb'<body data-team="[^"]+" data-lab-api="" data-lab-csrf="[a-z0-9.]+" ',
                b"<body ",
                response.body(),
            )
            manifest = json.loads((ROOT / "build-support/nav-shell.json").read_bytes())
            assert (
                count == 1
                and hashlib.sha256(plain_page).hexdigest()
                == manifest["public"]["personal"]
            )
            assert p.evaluate("LAB_TEAM.role") == role
            assert p.evaluate("!LAB_TEAM.ai")
            for path in (
                "workspace",
                "team/users/list",
                "ai/preferences",
                "work/suite/create",
            ):
                assert (
                    p.request.post(
                        origin + "/api/" + path,
                        data={},
                        headers={
                            "Origin": origin,
                            "X-LAB-CSRF": p.evaluate("LAB_TEAM.csrf"),
                        },
                    ).status
                    == 403
                )
            assert p.request.put(origin + "/api/workspace", data={}).status == 403
        print(
            "PASS HTTPS admin, personal roles, single-use credentials, CSRF, HTTP, lab and guest"
        )
        publish(admin)
        policy = send(admin, "team/users/list")
        send(
            admin, "team/users/shared", {"version": policy["version"], "enabled": True}
        )
        shared = tab(browser, errors, "lab")
        shared.goto(origin + "/index.html")
        assert shared.evaluate("LAB_TEAM.ai")
        assert send(shared, "ai/preferences")["shared"]
        send(shared, "ai/history", status=403)
        send(shared, "work/audit/list", status=403)
        policy = send(admin, "team/users/list")
        send(
            admin, "team/users/shared", {"version": policy["version"], "enabled": False}
        )
        send(shared, "ai/preferences", status=403)
        sid = analyze(a, fixture_scope(store))
        assert send(a2, "ai/read", sid)["rounds"] == 1
        # The two routes share the same x-values. Each dot must still open its own record.
        button(a2, "history")
        a2.locator('[data-ta="read:0"]').click()
        markers = a2.locator('#ai-body svg [data-ai^="ref:"] :is(circle,rect)')
        expect(markers).to_have_count(8)
        ids = set()
        for i in range(8):
            dot = markers.nth(i)
            name = dot.evaluate("e=>e.parentElement.dataset.ai.split(':')[1]")
            dot.click()
            expect(a2.locator("#ai-dialog[open]")).to_contain_text(name)
            a2.locator('[data-ai="close"]:visible').first.click()
            ids.add(name)
        assert len(ids) == 8
        send(b, "ai/read", sid, status=404)
        assert "QA_PRIVATE_TEAM_121" not in str(send(admin, "team/ai/usage"))
        admin.goto(origin + WORKBENCH)
        send(admin, "ai/read", sid, status=404)
        admin.goto(origin + MANAGEMENT)
        print(
            "PASS team publication, private history on second device, denied for peer and administrator"
        )

        def ref():
            u = next(
                x
                for x in send(admin, "team/users/list")["users"]
                if x["login"] == "alice"
            )
            return {"id": u["id"], "epoch": u["epoch"]}

        target = ref()
        send(
            admin,
            "team/users/edit",
            dict(**target, role="analyst", name="Alice", ai=False, export=True),
        )
        send(admin, "team/users/disable", target, status=409)
        send(a, "account/check", status=401)
        send(a2, "account/check", status=401)
        send(a2, "account/view", status=401)
        new, _ = member(browser, origin, errors, "alice")
        assert new.evaluate("LAB_TEAM.export && !LAB_TEAM.ai")
        assert send(new, "ai/read", sid)["rounds"] == 1
        reset = send(admin, "team/users/reset", dict(**ref(), confirmed=True))
        send(new, "account/check", status=401)
        reset_page, rotated = member(
            browser, origin, errors, "alice", reset["ticket"], recovery
        )
        assert rotated != recovery and send(reset_page, "ai/read", sid)["rounds"] == 1
        send(reset_page, "account/password", {"old": PW, "password": " " + PW + " "})
        changed, _ = member(browser, origin, errors, "alice", password=" " + PW + " ")
        assert (
            send(changed, "account/recovery", {"old": " " + PW + " "})["recovery"]
            != rotated
        )
        send(admin, "team/users/disable", ref())
        send(changed, "account/check", status=401)
        fresh = send(
            admin,
            "team/users/replace",
            dict(**ref(), confirmed=True, login="new-alice", name="Alice"),
        )
        replaced, _ = member(browser, origin, errors, "new-alice", fresh["ticket"])
        send(replaced, "ai/read", sid, status=404)
        ids = {
            x["billing"]
            for x in gateway.state.members()
            if x["login"] in ("alice", "new-alice")
        }
        assert len(ids) == 1
        backup = send(admin, "backup")
        assert "QA_PRIVATE_TEAM_121" not in str(backup) and SECRET not in str(backup)
        assert all(
            k not in backup["workspace"]
            for k in ("members", "member_sessions", "ai_thread", "ai_attempt")
        )

        def restore(payload):
            return admin.evaluate(
                """async data=>(await fetch(LAB_TEAM.api+'/api/workspace',
              {method:'PUT',headers:{'X-LAB-CSRF':LAB_TEAM.csrf,'Content-Type':'application/json'},body:JSON.stringify(data)})).status""",
                payload,
            )

        before = gateway.state.restore_epoch
        assert (
            restore({"revision": backup["revision"], "workspace": backup["workspace"]})
            == 403
        )
        assert restore(
            {"revision": backup["revision"], "workspace": {}, "restore": True}
        ) in {400, 409, 422}
        assert gateway.state.restore_epoch == before and send(b, "account/check")["ok"]
        assert restore({**backup, "restore": True}) == 200
        assert gateway.state.restore_epoch == before
        # A real restoration crosses the evidence boundary. Sessions must be
        # revoked, including when the new business revision still has the same IDs.
        suite = backup["workspace"]["suites"][0]
        original = suite["name"]
        suite["name"] += "-restored"
        assert restore({**backup, "restore": True}) == 409
        assert gateway.state.restore_epoch == before
        suite["name"] = original
        # Capture the authenticated request context before the old page can redirect.
        check_url = origin + "/member/api/account/check"
        headers = {"Origin": origin, "X-LAB-CSRF": b.evaluate("LAB_TEAM.csrf")}
        with browser.new_context(
            ignore_https_errors=True, storage_state=b.context.storage_state()
        ) as stale_session:
            live = stale_session.request.post(check_url, data={}, headers=headers)
            assert live.status == 200 and live.json()["ok"]
            backup["workspace"]["seq"] += 1
            assert restore({**backup, "restore": True}) == 200
            assert gateway.state.restore_epoch == before + 1
            expired = stale_session.request.post(check_url, data={}, headers=headers)
            assert expired.status == 401 and expired.json()["code"] == "SESSION_REQUIRED"
        print(
            "PASS committed restore advances the evidence epoch and revokes previous sessions"
        )
        print(
            "PASS business-only backup, restore validation and no-op restoration retain account epoch"
        )
        assert not errors, errors
        print(
            "PASS permission epoch, old tab expiry, reset, recovery rotation, retirement and budget continuity"
        )


if __name__ == "__main__":
    run()
