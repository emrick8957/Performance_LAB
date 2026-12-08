"""Shared SQLite contracts and workbench/admin HTTP boundaries."""
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from io import BytesIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Barrier
import unittest

from serve_shared import make_app
from shared_store import (ForbiddenChange, InvalidWorkspace, WorkspaceConflict, WorkspaceStore,
                          config_fingerprint, empty_workspace)


def suite(key="TS-000001", name="QA suite"):
    return {"id": key, "name": name, "route": "ASCEND_NATIVE", "group": "CG-000001", "version": "1.0",
            "profile": {"mode": "fixed", "product_combination": ""}, "rows": [
                {"name": "qa_case", "case_id": "C03", "repeat": 1}],
            "standard": "Unified", "standardVersion": "V0.4", "created": "2026-01-01T00:00:00Z"}


def add_run(state, serial=1):
    item = state["suites"][0]
    run = {"id": f"RUN-{serial}", "suiteId": item["id"], "importId": f"IMP-{serial}",
           "identity": f"qa-run-{serial}", "name": "qa_case", "caseId": "C03",
           "valid": True, "published": False, "publicationKind": "fixed", "values": {"ttft_ms": 10},
           "configVersion": item["version"], "configFingerprint": config_fingerprint(item)}
    state["results"].append(run)
    state["imports"].append({"id": run["importId"], "suiteId": item["id"], "accepted": 1})
    state["seq"] += 2


class SharedTest(unittest.TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.store = WorkspaceStore(self.root / "workspace.sqlite")
        state = empty_workspace()
        state["suites"].append(suite())
        self.state = self.store.save(0, state, admin=True, seed=True)

    def test_migration_and_backup(self):
        initial = self.state["workspace"]
        self.assertEqual(self.store.save(0, initial, admin=True, seed=True), self.state)
        changed = deepcopy(initial)
        add_run(changed)
        with self.assertRaises(WorkspaceConflict):
            self.store.save(0, changed, admin=True, seed=True)
        target = self.root / "backup.sqlite"
        self.store.backup(target)
        self.assertEqual(WorkspaceStore(target).get(admin=True), self.state)
        with self.assertRaises(FileExistsError):
            self.store.backup(target)

    def test_concurrent_saves(self):
        start = Barrier(2)

        def update(remark):
            state = deepcopy(self.state["workspace"])
            state["suites"][0]["remark"] = remark
            start.wait(timeout=5)
            try:
                self.store.save(1, state)
                return True
            except WorkspaceConflict:
                return False

        with ThreadPoolExecutor(max_workers=2) as pool:
            self.assertEqual(sorted(pool.map(update, ["A", "B"])), [False, True])
        self.assertIn(self.store.get()["workspace"]["suites"][0]["remark"], {"A", "B"})
        self.assertEqual(self.store.get()["revision"], 2)

    def test_unpublished_import_and_retry(self):
        state = deepcopy(self.state["workspace"])
        add_run(state)
        committed = self.store.save(1, state)
        self.assertEqual(self.store.save(1, state), committed)
        self.assertEqual(len(committed["workspace"]["results"]), 1)
        self.assertEqual(committed["lockedSuites"], [state["suites"][0]["id"]])
        state["results"][0]["published"] = True
        with self.assertRaises(ForbiddenChange):
            self.store.save(2, state)
        local = self.store.get(admin=True)["workspace"]
        local["results"][0]["published"] = True
        with self.assertRaises(ForbiddenChange):
            self.store.save(2, local, admin=True)
        visible = self.store.get()
        self.assertFalse(visible["workspace"]["results"][0]["published"])
        self.assertEqual(visible["workspace"]["audit"], [])

    def test_frozen_suite_and_stale_fingerprint(self):
        state = deepcopy(self.state["workspace"])
        add_run(state)
        state["results"][0]["configFingerprint"] = "CFG-12345678"
        with self.assertRaises(InvalidWorkspace):
            self.store.save(1, state)
        state["results"][0]["configFingerprint"] = config_fingerprint(state["suites"][0])
        self.store.save(1, state)
        state["suites"][0]["rows"][0]["repeat"] = 2
        with self.assertRaises(ForbiddenChange):
            self.store.save(2, state)
        self.assertEqual(self.store.get()["workspace"]["suites"][0]["rows"][0]["repeat"], 1)

    def test_public_endpoint_allowlist_and_local_host(self):
        (self.root / "index.html").write_bytes(b"<body>public</body>")
        (self.root / "admin.html").write_bytes(b'<body data-admin-entry="true">admin</body>')
        public = make_app(self.store, self.root)
        local = make_app(self.store, self.root, admin=True)

        def request(app, path, method="GET", host="127.0.0.1:8080", origin=None):
            statuses = []
            environ = {"REQUEST_METHOD": method, "PATH_INFO": path, "HTTP_HOST": host,
                       "CONTENT_LENGTH": "2", "CONTENT_TYPE": "application/json", "wsgi.input": BytesIO(b"{}")}
            if origin:
                environ["HTTP_ORIGIN"] = origin
            response = app(environ, lambda status, headers: statuses.append(status))
            return statuses[0], b"".join(response)

        for path in ["/admin.html", "/dist/admin.html", "/workspace.sqlite", "/private_workspace"]:
            self.assertTrue(request(public, path)[0].startswith("404"), path)
        self.assertIn(b'data-shared-lab="public"', request(public, "/")[1])
        self.assertTrue(request(local, "/admin.html", host="example.com")[0].startswith("403"))
        self.assertIn(b'data-admin-entry="true"', request(local, "/admin.html")[1])
        self.assertTrue(request(public, "/api/workspace", "PUT", origin="http://example.org")[0].startswith("403"))
        self.assertEqual(json.loads(request(public, "/api/workspace")[1])["revision"], 1)


if __name__ == "__main__":
    unittest.main()
