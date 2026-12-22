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
                {"name": "qa_case", "case_id": "C03", "repeat": 1, "phase": "完整PD",
                 "input_len": 4096, "output_len": 2048, "data_num": 128, "concurrency": 32,
                 "request_rate": 0, "dp": 1, "seed": 1, "dataset_type": "normal", "prefix_ratio": 0,
                 "prefix_num": 0, "prefix_test": False, "enable_think": False, "ttft": 4, "tpot": 20}],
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

    def test_scene_limits_validation_concurrency_and_sqlite_backup(self):
        before = self.store.get(admin=True)
        preset = self.store.scene_limits()
        self.assertEqual(preset, {"revision": 0, "publishedAt": None,
                                  "limits": {"fastF": 5, "fastP": 20, "bulkF": 5, "bulkP": 50}})
        limits = {**preset["limits"], "fastF": 10, "bulkF": 10}
        send = self.store.publish_scene_limits
        for bad in (None, True, "", "5", 0, -1, float("nan"), float("inf"), 10_000_001):
            with self.assertRaises(InvalidWorkspace):
                send({"revision": 0, "limits": {**limits, "fastP": bad}})
        for bad in ({"limits": {}}, {"limits": {**limits, "min": 10}}, {"limits": limits, "workspace": {}},
                    {"restoreFrom": 0}, {"revision": False, "limits": limits}):
            with self.assertRaises(InvalidWorkspace):
                send({"revision": 0, **bad})
        barrier = Barrier(2)

        def concurrent(value):
            barrier.wait()
            try:
                return send({"revision": 0, "limits": {**limits, "fastF": value}})["revision"]
            except WorkspaceConflict:
                return "stale"

        with ThreadPoolExecutor(max_workers=2) as pool:
            self.assertCountEqual(pool.map(concurrent, [9.5, 10]), [1, "stale"])
        first = self.store.scene_limits()
        self.assertNotIn("history", first)
        self.assertEqual(send({"revision": 1, "limits": first["limits"]})["revision"], 1)
        self.assertEqual(send({"revision": 1, "restoreFrom": 0})["limits"], preset["limits"])
        latest = send({"revision": 2, "restoreFrom": 1})
        self.assertEqual(latest["limits"], first["limits"])
        self.assertEqual([v["revision"] for v in latest["history"]], [3, 2, 1, 0])
        self.assertEqual(latest["history"][0]["restoredFrom"], 1)
        self.assertEqual(self.store.get(admin=True), before)
        backup = self.root / "copy.sqlite"
        self.store.backup(backup)
        self.assertEqual(WorkspaceStore(backup).scene_limits(history=True), latest)

    def test_reject_unconfirmed_draft_fields(self):
        for field in ("pendingPlan", "editedFields"):
            workspace = deepcopy(self.state["workspace"])
            workspace["suites"][0]["profile"][field] = {"before": {}}
            with self.assertRaisesRegex(InvalidWorkspace, "运行计划尚未确认"):
                self.store.save(self.state["revision"], workspace, admin=True)
            self.assertEqual(self.store.get(admin=True)["revision"], self.state["revision"])

    def test_fixed_pressure_append_only(self):
        workspace = deepcopy(self.state['workspace'])
        change = dict(workloadId='W02', revision=1, default_data_num=256,
                      default_concurrency=16, default_request_rate=1.5)
        workspace['fixedPressureCatalog'] = dict(version=1, changes=[change])
        workspace['audit'].append(dict(id='AUD-test', action='修改默认压力', ids=['W02']))
        rev = self.state['revision']
        for publisher in (True, False):
            with self.assertRaises(ForbiddenChange):
                self.store.save(rev, workspace, publisher=publisher)
        for key, bad in [('workloadId','W07'), ('workloadId','W99'), ('revision',2),
                         ('default_data_num',True), ('default_data_num',2.5),
                         ('default_concurrency',257), ('default_concurrency',0),
                         ('default_request_rate',-1), ('default_request_rate',float('inf'))]:
            invalid = deepcopy(workspace)
            invalid['fixedPressureCatalog']['changes'][0][key] = bad
            with self.assertRaises(InvalidWorkspace):
                self.store.save(rev,invalid,admin=True)
        saved = self.store.save(rev,workspace,admin=True)
        version = saved['revision']
        self.assertEqual(self.store.get()['workspace']['fixedPressureCatalog'],workspace['fixedPressureCatalog'])
        with self.assertRaises(WorkspaceConflict):
            self.store.save(rev, self.state['workspace'],admin=True)
        rewrite = deepcopy(saved['workspace'])
        rewrite['fixedPressureCatalog']['changes'][0]['default_data_num']=300
        with self.assertRaises(InvalidWorkspace):
            self.store.save(version,rewrite,admin=True)
        old = deepcopy(saved['workspace'])
        del old['fixedPressureCatalog']
        old['seq'] += 1
        unchanged = self.store.save(version,old,admin=True)
        self.assertEqual(unchanged['workspace']['fixedPressureCatalog'],workspace['fixedPressureCatalog'])
        self.assertEqual(unchanged['workspace']['suites'],self.state['workspace']['suites'])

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

    def test_report_alias_conflict_is_atomic_and_historical_runs_are_preserved(self):
        state = deepcopy(self.state['workspace'])
        add_run(state)
        record = state['results'][0]
        for key, a, column, b in [
            ('total_req', 128, '总请求数（个）', 100), ('max_concurrency', 32, '最大并发数(个)', 10),
            ('actual_input', 128, '平均输入(Token)', 127), ('actual_output', 64, '平均输出', 128),
            ('request_rate', 0, '请求速率', 1), ('prefix_num', 0, '公共前缀数量', 2),
            ('actual_prefix_ratio', 0, '实测公共前缀比例', .3),
            ('test_suite_id', 'A', '测试套ID', 'B'), ('route', 'MA', '测试路径', '昇腾'),
            ('success_rate', .9, '请求成功率(%)', 95),
        ]:
            for raw in ({key:a, column:b}, {column:b, key:a}):
                record['raw'] = raw
                for role in ({}, {'admin':True}, {'publisher':True}):
                    with self.assertRaisesRegex(InvalidWorkspace, '同义列冲突'):
                        self.store.save(1, deepcopy(state), **role)
        self.assertEqual(self.store.get(admin=True), self.state)
        legacy = WorkspaceStore(self.root / 'legacy.sqlite')
        legacy.save(0, state, admin=True, seed=True)
        note = legacy.get()['workspace']
        note['suites'][0]['remark'] = 'notes only'
        legacy.save(1, note)
        self.assertEqual(legacy.get()['workspace']['results'][0]['raw'], record['raw'])
        record['raw'] = {'total_req': '1,024', '总请求数(个)': 1024, '请求速率': 0,
                         'request_rate': '', '请求成功率(%)': 95, 'success_rate': .95,
                         'route':'ASCEND_NATIVE', '测试路径':'昇腾', '平均输入':None, 'actual_input':0}
        self.assertEqual(self.store.save(1, state)['revision'], 2)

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
        dist = Path(__file__).resolve().parents[1] / "dist"
        public = make_app(self.store, dist)
        local = make_app(self.store, dist, admin=True)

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
