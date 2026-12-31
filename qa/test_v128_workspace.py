"""Workspace read contract at the WSGI boundary, on disposable data only."""
import json
import secrets
import unittest
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Barrier
from unittest.mock import patch
from uuid import uuid4

from qa.test_team_work import design, principal
from serve_shared import named_site
from shared_store import (InvalidWorkspace, WorkspaceStore, compatible_frozen,
                          config_fingerprint, javascript_json)
from super_admin import AdminState, COOKIE, TLS_HEADER, totp
from team_gateway import MEMBER_COOKIE
from team_work import read_fingerprints


class FingerprintTests(unittest.TestCase):
    def test_javascript_json_order_and_numbers(self):
        # Array indices precede ordinary keys. U+10000 sorts before U+E000 in UTF-16.
        keys = ["\ue000", "4294967295", "10", "02", "\U00010000", "2", "4294967294", "0"]
        self.assertEqual(javascript_json(dict.fromkeys(keys, 1)),
                         '{"0":1,"2":1,"10":1,"4294967294":1,"02":1,'
                         '"4294967295":1,"\U00010000":1,"\ue000":1}')
        values = [-0.0, True, 1e-7, 1e-6, 1e20, 1e21, 2**53 - 1, 2**53 + 1]
        self.assertEqual(javascript_json(values),
                         '[0,true,1e-7,0.000001,100000000000000000000,1e+21,'
                         '9007199254740991,9007199254740992]')
        for number in (float("nan"), float("inf"), float("-inf")):
            with self.assertRaises(InvalidWorkspace):
                javascript_json(number)

    def test_bounded_fingerprint_reuse(self):
        suites = [dict(id=str(i), version="1", profile={}, rows=[{"concurrency": 32}])
                  for i in range(257)]
        previous, current = {}, {}
        before = read_fingerprints(suites, {}, previous)
        self.assertEqual(len(previous), 256)
        suites[0]["rows"][0]["concurrency"] = 16
        with patch("shared_store.config_fingerprint", wraps=config_fingerprint) as compute:
            after = read_fingerprints(suites, previous, current)
            self.assertEqual(compute.call_count, 2)  # Changed suite and uncached overflow.
        self.assertEqual(len(current), 256)
        self.assertNotEqual(before["0"], after["0"])
        self.assertEqual(after, {s["id"]: config_fingerprint(compatible_frozen(s)) for s in suites})


def make_test_shell(root):
    # The WSGI app verifies both shells even though no page is requested.
    dist = root / "dist"
    dist.mkdir()
    (root / "build-support").mkdir()
    page = b"<body><!--lab-shell--><!--/lab-shell--></body>"
    pages = {}
    for name in ("index.html", "admin.html"):
        (dist / name).write_bytes(page)
        pages[name] = sha256(page).hexdigest()
    shells = {mode: {} for mode in ("public", "guest", "local", "admin")}
    manifest = {"pages": pages, "shells": shells}
    (root / "build-support/nav-shell.json").write_text(json.dumps(manifest), "utf8")
    return dist


class WorkspaceReads(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        self.store = WorkspaceStore(root / "bench.sqlite")
        origin = "https://localhost"
        (root / "super-admin").mkdir()
        self.auth = AdminState(root / "super-admin")
        self.factor = secrets.token_bytes(20)
        self.password = secrets.token_hex(20)
        self.auth.provision("qa-admin", origin, self.password, self.factor)
        self.app, self.gateway = named_site(self.store, make_test_shell(root), origin, create=True)
        self.team = self.gateway.state
        self.admin = principal("qa-admin", "admin", control=True)
        self.sid = self.activate("reader-a")

    def test_metrics_only_count_buffered_results_without_identities(self):
        tag, _ = self.read()
        self.read(tag, status=204)
        self.read(tag, query="projection=dual")
        self.read(tag, sid="invalid", status=401)
        self.read(query="secret=not-for-metrics")
        summary = self.app.snapshot()
        self.assertEqual((summary["arrivals"], summary["active"]), (5, 0))
        rows = summary["operations"]
        row = rows["workspace.light"]
        self.assertEqual((row["completed"], row["2xx"], row["unchanged"], row["4xx"]), (3, 2, 1, 1))
        self.assertGreater(row["bytes"], 0)
        self.assertGreater(row["holdUs"], 0)
        self.assertLessEqual(row["holdUs"] + row["waitUs"], row["totalUs"])
        self.assertEqual(sum(row["bins"]), 3)
        self.assertEqual(rows["workspace.dual"]["2xx"], 1)
        self.assertEqual(rows["workspace.other"]["2xx"], 1)
        for secret in (self.sid, tag, "invalid", "reader-a", "not-for-metrics"):
            self.assertNotIn(secret, json.dumps(summary))
        row["bins"].clear()
        self.assertEqual(sum(self.app.snapshot()["operations"]["workspace.light"]["bins"]), 3)

    def test_concurrent_metrics_and_errors_do_not_leak_across_threads(self):
        from serve_shared import _MeasuredSite
        from team_state import TeamLock
        lock = TeamLock()
        barrier = Barrier(4)

        def run(env, start):
            barrier.wait(timeout=10)
            with lock, lock:
                if env["fail"]:
                    raise RuntimeError("sensitive diagnostic")
                start("503 Service Unavailable", [])
                return [b"abc"]

        app = _MeasuredSite(run, lock)

        def request(i):
            env = {"PATH_INFO": "/member/api/work/imports/preview", "fail": i % 2}
            if env["fail"]:
                with self.assertRaisesRegex(RuntimeError, "sensitive"):
                    app(env, lambda *a: None)
            else:
                self.assertEqual(app(env, lambda *a: None), [b"abc"])

        with ThreadPoolExecutor(max_workers=4) as pool:
            list(pool.map(request, range(12)))
        summary = app.snapshot()
        self.assertEqual((summary["arrivals"], summary["active"]), (12, 0))
        row = summary["operations"]["import.preview"]
        self.assertEqual((row["5xx"], row["exception"], row["bytes"]), (6, 6, 18))
        self.assertEqual(sum(row["bins"]), 12)
        self.assertLessEqual(row["holdUs"] + row["waitUs"], row["totalUs"])
        self.assertNotIn("sensitive", json.dumps(summary))

    def activate(self, login, role="engineer"):
        data = dict(login=login, name=login, roster=login, role=role, confirmed=True)
        issued = self.team.manage(self.admin, "create", data)
        token, _ = self.team.authenticate("activate", dict(
            login=login, password=self.password, ticket=issued["ticket"]), "fixture")
        return token

    def read(self, tag=None, *, method="GET", query="projection=light", sid=None,
             prefix="/member", cookie=None, status=200):
        env = {"PATH_INFO": prefix + "/api/workspace", "QUERY_STRING": query,
               "REQUEST_METHOD": method, "HTTP_HOST": "localhost", TLS_HEADER: "verified"}
        if prefix:
            env["HTTP_COOKIE"] = cookie or MEMBER_COOKIE + "=" + (sid or self.sid)
        else:
            env["HTTP_X_PERFORMANCE_LAB_ACCESS"] = "guest"
        if tag is not None:
            env["HTTP_X_LAB_WORKSPACE_TAG"] = tag
        response = []

        def start(line, headers, exc_info=None):
            response.append((int(line.split()[0]), {k.lower(): v for k, v in headers}))

        body = b"".join(self.app(env, start))
        (code, headers), = response
        self.assertEqual(code, status)
        value = headers.get("x-lab-workspace-tag")
        self.assertIn("no-store", headers["cache-control"])
        if status == 204 or method == "HEAD":
            self.assertEqual(body, b"")
            if status == 204:
                self.assertEqual(value, tag)
                self.assertNotIn("content-length", headers)
            else:
                self.assertIsNone(value)
            return
        if status != 200:
            self.assertIsNone(value)
            return
        data = json.loads(body)
        if query == "projection=dual" and value is not None:
            self.assertEqual(value, tag)
            self.assertEqual(set(data), {"revision", "dualPath"})
            return value, data
        self.assertIn("workspace", data)
        if (prefix == "/member" and query == "projection=light"
                and data["workCapabilities"]["role"] in ("engineer", "analyst")):
            self.assertRegex(value or "", r"^[0-9a-f]{64}$")
            self.assertNotIn("dualPath", data)
        else:
            self.assertIsNone(value)
        return value, data

    def test_member_reads_and_other_routes(self):
        tag, data = self.read()
        self.assertEqual(data, self.gateway.work.read(self.team.session(self.sid), comparison=False))
        self.read(tag, status=204)
        for supplied in (None, "0" * 64, "not-a-tag"):
            self.assertEqual(self.read(supplied), (tag, data))
        self.read(tag, method="HEAD")
        _, full = self.read(tag, query="")
        self.assertIn("dualPath", full)
        self.assertEqual(data, {k: v for k, v in full.items() if k != "dualPath"})
        _, guest = self.read(tag, prefix="")
        self.assertEqual(guest["workCapabilities"]["role"], "visitor")
        _, visitor = self.read(tag, sid=self.activate("visitor-a", "visitor"))
        self.assertEqual(visitor["workCapabilities"]["role"], "visitor")
        form = dict(username="qa-admin", password=self.password,
                    code=totp(self.factor, self.auth.now() // 30))
        outcome, token = self.auth.authenticate(form, "fixture")
        self.assertEqual(outcome, "ok")
        for path in ("/super-admin", "/super-admin/manage"):
            _, response = self.read(tag, prefix=path, cookie=COOKIE + "=" + token)
            self.assertEqual(response["workCapabilities"]["role"], "admin")

    def test_comparison_requires_the_same_member_snapshot(self):
        tag, light = self.read()
        query = "projection=dual"
        _, full = self.read(query="")
        self.assertEqual(self.read(tag, query=query),
                         (tag, {"revision": light["revision"], "dualPath": full["dualPath"]}))
        for stale in (None, "not-a-tag", "0" * 64):
            self.assertEqual(self.read(stale, query=query), (None, full))
        self.read(tag, query=query, method="HEAD")
        visitor = self.activate("visitor-dual", "visitor")
        self.assertEqual(self.read(tag, query=query, sid=visitor), self.read(query="", sid=visitor))
        other = self.activate("reader-dual", "analyst")
        self.assertEqual(self.read(tag, query=query, sid=other), self.read(query="", sid=other))
        own, _ = self.read(sid=other)
        self.assertEqual(self.read(own, query=query, sid=other)[0], own)
        self.team.advance_restore()
        self.read(own, query=query, sid=other, status=401)
        new_sid, _ = self.team.authenticate(
            "login", dict(login="reader-dual", password=self.password), "fixture")
        self.assertEqual(self.read(own, query=query, sid=new_sid), self.read(query="", sid=new_sid))

    def test_role_change_and_revocation(self):
        tag, _ = self.read()
        other, _ = self.read(tag, sid=self.activate("reader-b"))
        self.assertNotEqual(other, tag)
        p = self.team.session(self.sid)
        self.team.manage(self.admin, "edit", dict(
            id=p["id"], epoch=p["epoch"], name=p["name"], role="analyst"))
        self.read(tag, status=401)
        credentials = dict(login=p["login"], password=self.password)
        self.sid, _ = self.team.authenticate("login", credentials, "fixture")
        changed, current = self.read(tag)
        self.assertNotEqual(tag, changed)
        self.assertFalse(current["workCapabilities"]["edit"])
        self.read(changed, status=204)
        self.team.advance_restore()
        self.read(changed, status=401)
        self.sid, _ = self.team.authenticate("login", credentials, "fixture")
        fresh, restored = self.read(changed)
        self.assertNotEqual(fresh, changed)
        self.assertEqual(restored["revision"], current["revision"])
        self.assertGreater(restored["workCapabilities"]["restoreEpoch"],
                           current["workCapabilities"]["restoreEpoch"])

    def test_concurrent_reads_observe_complete_snapshots(self):
        before = self.read()
        writer = self.team.session(self.sid)
        start = Barrier(4, timeout=10)

        def read_at_write():
            start.wait()
            return self.read()

        with ThreadPoolExecutor(max_workers=3) as pool:
            racing = [pool.submit(read_at_write) for _ in range(3)]
            start.wait()
            self.gateway.work.handle(writer, "suites/create", {
                "revision": before[1]["revision"], "requestId": uuid4().hex, "suites": [design()]})
            after = self.read(before[0])
            self.assertGreater(after[1]["revision"], before[1]["revision"])
            for request in racing:
                self.assertIn(request.result(), (before, after))
            for snapshot in pool.map(self.read, [before[0]] * 3):
                self.assertEqual(snapshot, after)
        self.read(after[0], status=204)

    def test_write_and_same_revision_metadata(self):
        tag, before = self.read()
        self.read(tag, status=204)
        result = self.gateway.work.handle(self.team.session(self.sid), "suites/create", {
            "revision": before["revision"], "requestId": uuid4().hex, "suites": [design()]})
        suite = result["suiteIds"][0]
        created, data = self.read(tag)
        self.assertNotEqual(created, tag)
        self.assertGreater(data["revision"], before["revision"])
        self.assertEqual(data["workspace"]["suites"][0]["id"], suite)
        self.read(created, status=204)
        # Exercise projection dependencies independent of workspace_meta.revision.
        with self.store.named_command() as db:
            db.execute("UPDATE work_owners SET name=? WHERE obj=?", ("QA-2", suite))
        self.assertEqual(self.read(created, query="projection=dual"), self.read(query=""))
        renamed, updated = self.read(created)
        self.assertEqual(updated["revision"], data["revision"])
        self.assertEqual(updated["workActors"][suite]["create"]["name"], "QA-2")
        self.assertNotEqual(renamed, created)
        with self.store.named_command() as db:
            db.execute("INSERT INTO work_frozen VALUES('lock',?,?)", (suite, "test"))
        self.assertEqual(self.read(renamed, query="projection=dual"), self.read(query=""))
        locked, latest = self.read(renamed)
        self.assertEqual(latest["revision"], data["revision"])
        self.assertIn(suite, latest["lockedSuites"])
        self.assertNotEqual(locked, renamed)
        self.read(locked, status=204)

        # A frozen configuration must not be inferred from suite ID and version alone.
        with self.store.named_command() as db:
            row = db.execute("SELECT payload FROM test_suites WHERE id=?", (suite,)).fetchone()
            changed = json.loads(row[0])
            changed["rows"][0]["concurrency"] = 16
            db.execute("UPDATE test_suites SET payload=? WHERE id=?", (json.dumps(changed), suite))
        new_tag, refreshed = self.read(locked)
        self.assertEqual(refreshed["revision"], data["revision"])
        self.assertNotEqual(locked, new_tag)
        self.assertNotEqual(refreshed["workFingerprints"], latest["workFingerprints"])


if __name__ == "__main__":
    unittest.main()
