"""I05. Read-only, synthetic legacy snapshots; no database, network or model."""
from copy import deepcopy
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import ai_scope
from baseline_key import VERSION, make_key
from dual_path_projection import SHORT_LOAD, projection
from qa.test_baseline_governance import fixture_run, fixture_suite
from shared_store import config_fingerprint, empty_workspace


class Fixture:
    def __init__(self, n, c, rate=0):
        self.state = empty_workspace()
        active = []
        self.state["baselineGovernance"] = dict(version=VERSION, active=active)
        for key, route in (("A", "MA_SERVICE"), ("B", "ASCEND_NATIVE")):
            suite = fixture_suite(key, route=route)
            row = suite["rows"][0]
            row.update(prefix_num=1, request_rate=rate)
            run = fixture_run(key, suite, configVersion="1.0", values=dict(
                qps=3, ttft_p90=1000, tpot_p90=10, total_req=n, max_concurrency=c, request_rate=rate))
            self.state["suites"].append(suite)
            self.state["results"].append(run)
            active.append(dict(runId=key, releaseId="R"+key, kind="fixed",
                               key=make_key(suite["profile"], row, route, 0.9)))

    def get(self, publisher):
        return dict(workspace=self.state, revision=1)

    def scope(self, entry):
        intent = dict(entry=entry, ids=["A", "B"], releases=["RA", "RB"], revision=1)
        if entry == "heatmap":
            intent.update(pairs=[["A", "B"]], scene="path")
        if entry == "performanceAnalysis":
            intent.update(axis="c", groups=[[dict(ids=[k], rep=k)] for k in intent["ids"]],
                          rules=dict(gain=60, delay=50), slo=dict(mode="off"))
        return ai_scope.build_scope(self, intent)["material"]


class RequestCountTests(unittest.TestCase):
    def test_unattainable_concurrency_only_for_diagnostics(self):
        for n, c in ((16, 32), (0, 32), ("1,000", "1,001")):
            with self.subTest(n=n, c=c):
                store = Fixture(n, c)
                before = deepcopy(store.state)
                item = projection(store.state, config_fingerprint)["records"][0]
                self.assertEqual(item["issues"], [SHORT_LOAD])
                self.assertEqual(item["load"]["data_num"]["value"], "640")
                self.assertEqual(item["observed"]["total_req"], n)
                self.assertFalse(ai_scope._eligible(item, store.state["results"][0]))
                for entry in ("history", "compare"):
                    scope = store.scope(entry)
                    record = scope["records"][0]
                    self.assertEqual((record["n"], record["c"]), (ai_scope.number(n), ai_scope.number(c)))
                    self.assertIn(SHORT_LOAD, record["loadIssue"])
                    self.assertEqual(record["screen"], "待核")
                    self.assertEqual(ai_scope.compute(scope, "lab_screen",
                        dict(ids=[], ttftMs=5000, tpotMs=20), []), {"R01":"待核", "R02":"待核"})
                for entry in ("heatmap", "performanceAnalysis"):
                    with self.assertRaisesRegex(ai_scope.AIError, "总请求数小于最大并发数"):
                        store.scope(entry)
                self.assertEqual(store.state, before)

    def test_low_rate_not_compared_to_planned_concurrency_cap(self):
        for n, c in ((4, 2), (4, 4), (640, 64)):
            with self.subTest(n=n, c=c):
                store = Fixture(n, c, rate=0.5)
                self.assertEqual(len(store.scope("heatmap")["view"]["pairs"]), 1)
                self.assertEqual(len(store.scope("performanceAnalysis")["view"]["groups"]), 2)
                self.assertEqual(store.scope("history")["records"][0]["screen"], "通过初筛")

    def test_missing_observation_does_not_change_evidence(self):
        for n, c in ((None, 64), (4, None), (None, None)):
            store = Fixture(n, c)
            item = projection(store.state, config_fingerprint)["records"][0]
            self.assertEqual(item["issues"], [])
            self.assertEqual(item["observed"]["total_req"], n)
            self.assertEqual(item["observed"]["max_concurrency"], c)
            self.assertEqual(item["load"]["concurrency"]["value"], "64")

    def test_other_projection_failures_stay_blocked(self):
        store = Fixture(16, 32)
        store.state["results"][0]["configVersion"] = "missing"
        with self.assertRaisesRegex(ai_scope.AIError, "冻结执行依据"):
            store.scope("history")


if __name__ == "__main__":
    unittest.main()
