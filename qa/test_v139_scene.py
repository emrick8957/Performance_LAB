"""R1–R4. Synthetic Runs, SQLite version history and deterministic scene trials."""
from copy import deepcopy
from itertools import product
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "qa")]

import ai_scope
from scene_coach import AIError, _check_claims
from scene_eval import clean_state, evaluate
from shared_store import (SCENE_DEFAULTS, SCENE_STATS, InvalidWorkspace, WorkspaceConflict,
                          WorkspaceStore, empty_workspace, validated_scene_limits)
from test_baseline_governance import fixture_suite, fixture_run
from test_v130_eval import record, trial


def set_limits(store, **params):
    version = store.scene_limits()
    return store.publish_scene_limits(dict(revision=version["revision"], versionId=version["versionId"], **params))


def store_example(folder):
    suite = fixture_suite("TS-QA-CASE")
    suite["rows"][0].update(input_len=65536, output_len=1024, prefix_ratio=0.6,
                            concurrency=48, data_num=480, prefix_num=48)
    run = fixture_run("CASE", suite, configVersion="1.0", file="QA.xlsx",
                      values=dict(qps=5.67, request_rate=0, total_req=480))
    run["values"].update(max_concurrency=48, ttft_p90=6000, ttft_avg=1300, tpot_p90=19,
                         tpot_avg=11, output_tps=1440, output_tps_per_card=90, total_tps=32000)
    run["raw"].update(run["values"])
    db = empty_workspace()
    db["suites"].append(suite)
    db["results"].append(run)
    store = WorkspaceStore(Path(folder) / "trial.sqlite")
    store.save(0, db, admin=True, seed=True)
    request = dict(operation="publish", runIds=["CASE"])
    preview = store.baseline(dict(request, action="preview"), admin=True)
    store.baseline(dict(request, action="commit", requestId=uuid4().hex,
                        choices=[dict(runId="CASE", expectedReleaseId=None, reason="QA fixture")],
                        revision=preview["revision"]), admin=True)
    return store


def submit(store):
    current = store.scene_advice()
    version = store.get()
    return store.publish_scene_advice(dict(
        revision=current["revision"], versionId=current["versionId"],
        workspaceRevision=version["revision"], limitVersionId=store.scene_limits()["versionId"],
        entries=[dict(scene="repair", goal="bulk", context="solo", c=48, g=48,
                      releaseId=version["sceneRefs"]["CASE"])]))


class SceneStatistics(unittest.TestCase):
    def test_all_policies_and_explicit_trial(self):
        data = [record(1, "doc", c=32, ttft90=6100, ttft=5000, tpot90=60, tpot=20)]
        for stats in product(("p90", "avg"), repeat=4):
            config = dict(SCENE_DEFAULTS, **dict(zip(SCENE_STATS, stats)))
            for profile in ("fast", "bulk"):
                state = dict(scenes=["doc"], c=32, profile=profile)
                result = evaluate(state, data, {"limits": config})["rows"][0]
                passing = all(config[profile + k + "Stat"] == "avg" for k in "FP")
                self.assertIs(result["passed"], passing, (config, profile))
                if passing:
                    self.assertIn("平均达标，P90 超限", result["reason"])
                self.assertFalse(evaluate(dict(state, percentile="P90"), data, {"limits": config})["rows"][0]["passed"])

    def test_per_scene_override_and_missing_values(self):
        data = [record(1, "doc", c=32, ttft90=None, tpot90=None, ttft=1000, tpot=13)]
        args = dict(scenes=["doc"], c=32, f=1, t=13)
        for v in ("AVG", "平均", "均值"):
            self.assertTrue(trial(data, **args, ttft_stat="P90", per={"doc": {"percentile": v}})["rows"][0]["passed"])
        for k, label in (("ttft", "TTFT"), ("tpot", "TPOT")):
            for value in (None, -1, True, "2", float("inf")):
                r = dict(data[0], ttft90=900, tpot90=10, **{k: value})
                check = trial([r], **args, percentile="AVG")["rows"][0]
                self.assertIsNone(check["passed"])
                self.assertIn(label + " 平均值", check["reason"])
                self.assertTrue(trial([r], **args)["rows"][0]["passed"])
        with self.assertRaises(ValueError):
            clean_state(dict(ttft_stat="P97"))

    def test_choice_recomputed_without_changing_input(self):
        data = [record(1, "doc", c=32, ttft90=5800, ttft=900, tpot=12, out=320, cards=16),
                record(2, "doc", c=32, ttft90=3100, ttft=2100, tpot=13, out=140, cards=32)]
        before = deepcopy(data)
        args = dict(scenes=["doc"], c=32, f=4, t=20)
        self.assertIn("32 卡", trial(data, **args)["rows"][0]["config"])
        self.assertIn("16 卡", trial(data, **args, ttft_stat="avg")["rows"][0]["config"])
        self.assertEqual(before, data)

    def test_claims_do_not_relabel_a_percentile(self):
        evidence = {"R01": {"ttft": 1800, "ttft90": 9200, "tpot": 15, "tpot90": 51}}
        for term in ("R01 首字平均 1.8 秒", "R01 逐 Token AVG 15 ms", "R01 TPOT P90 51 ms"):
            _check_claims(term, evidence, [], {})
        for term in ("R01 首字平均 9.2 秒", "R01 逐 Token AVG 51 ms", "R01 TPOT P90 15 ms"):
            with self.assertRaises(AIError):
                _check_claims(term, evidence, [], {})

    def test_missing_stat_is_not_a_conflicting_measurement(self):
        # Same configuration and concurrency, two distinct sample sizes.
        full = record(1, "doc", c=32, ttft=1000, tpot=15)
        other = dict(full, id="R02", n=640)
        for stat, key in (("AVG", "ttft"), ("P90", "tpot90")):
            with self.subTest(stat=stat):
                args = dict(scenes=["doc"], c=32, percentile=stat)
                missing = dict(other, **{key: None})
                row = trial([missing, full], **args)["rows"][0]
                self.assertTrue(row["passed"])
                self.assertIn("缺少有效的", row["reason"])
                self.assertNotIn("结果有分歧", row["reason"])
                excess = dict(other, **{key: 7000})
                self.assertIn("结果有分歧", trial([full, excess], **args)["rows"][0]["reason"])

    def test_published_advice_rechecked_with_incomplete_trial_metrics(self):
        state = dict(scenes=["doc"], c=32, g="solo", profile="bulk", ttft_stat="AVG")
        cfg = dict(limits=SCENE_DEFAULTS, advice=[
            dict(scene="doc", goal="bulk", context="solo", ref="R02", c=32, g=32)])
        neighbor = record(1, "doc", c=16, ttft=1000)
        published = record(2, "doc", c=32, ttft=None)
        row = evaluate(state, [neighbor, published], cfg)["rows"][0]
        self.assertIsNone(row["passed"])
        self.assertEqual(row["verdict"], "指标待核")
        self.assertIn("已发布建议为 32 并发（R02），指标待核", row["reason"])
        self.assertNotIn("按本轮指标超限", row["reason"])
        excess = dict(published, ttft=7000)
        self.assertIn("按本轮指标超限", evaluate(state, [neighbor, excess], cfg)["rows"][0]["reason"])

    def test_no_cross_run_completion(self):
        data = [record(1, "doc", c=32, ttft=900), record(2, "doc", c=32, tpot=10, cards=16)]
        self.assertIsNone(trial(data, scenes=["doc"], c=32, percentile="avg")["rows"][0]["passed"])

    def test_atomic_publication_and_restore(self):
        with TemporaryDirectory() as directory:
            store = store_example(directory)
            workspace = store.get(admin=True)["workspace"]
            mixed = dict(SCENE_DEFAULTS, **SCENE_STATS)
            self.assertEqual(set_limits(store, limits=mixed)["revision"], 0)
            for item in [dict(SCENE_DEFAULTS, fastFStat="avg"), dict(mixed, bulkFStat="P95"),
                         dict(mixed, bulkP=True), dict(mixed, columns=["qps"]), dict(mixed, fastF=0)]:
                with self.assertRaises(InvalidWorkspace):
                    set_limits(store, limits=item)
                self.assertEqual(store.scene_limits()["revision"], 0)
            with self.assertRaises(InvalidWorkspace):
                submit(store)
            mixed["bulkFStat"] = "avg"
            active = set_limits(store, limits=mixed)
            self.assertEqual(active["revision"], 1)
            self.assertEqual(submit(store)["revision"], 1)

            def evaluate_current():
                intent = dict(entry="scenarioSelection", revision=store.get()["revision"], ids=[], releases=[])
                material = ai_scope.build_scope(store, intent)["material"]
                return ai_scope.evaluate_scene(material, dict(scenes=["repair"], profile="bulk", g="solo", c=48))["rows"][0]

            self.assertTrue(evaluate_current()["passed"])
            self.assertIn("平均达标，P90 超限", evaluate_current()["reason"])
            with self.assertRaises(WorkspaceConflict):
                store.publish_scene_limits(dict(revision=0, versionId="default", limits=SCENE_DEFAULTS))
            reset = set_limits(store, restoreFrom=0, restoreVersionId="default")
            self.assertEqual(reset["limits"], SCENE_DEFAULTS)
            self.assertFalse(evaluate_current()["passed"])
            again = set_limits(store, restoreFrom=1, restoreVersionId=active["versionId"])
            self.assertEqual(again["limits"], mixed)
            self.assertTrue(evaluate_current()["passed"])
            self.assertEqual(workspace, store.get(admin=True)["workspace"])
            self.assertEqual(validated_scene_limits(dict(SCENE_DEFAULTS, **SCENE_STATS)), SCENE_DEFAULTS)


if __name__ == "__main__":
    unittest.main()
