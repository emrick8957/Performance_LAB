"""Offline scenario guardrails, using synthetic observations and an isolated SQLite workspace."""

from copy import deepcopy
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

ROOT = Path(__file__).resolve().parents[1]
NODE = os.environ.get("LAB_QA_NODE") or shutil.which("node")
sys.path[:0] = [str(ROOT), str(ROOT / "qa")]

from scene_eval import TEMPLATES, clean_state, evaluate
from shared_store import SCENE_DEFAULTS, SCENE_LOADS, WorkspaceStore


def record(idx, key, **values):
    _, i, o, prefix, c = TEMPLATES[key]
    c = values.get("c", c)
    row = dict(id=f"R{idx:02d}", kind="fixed", phase="完整PD", path="MA",
               model="模型甲", version="1.0", device="测试设备", deploy="PD混部",
               cards=32, input=i, output=o, prefix=prefix / 100, c=c, n=c * 10, g=c,
               rate=0, ttft90=920, tpot90=17, out=100, ttftGoal=4, tpotGoal=20)
    return {**row, **values}


def trial(records, **state):
    return evaluate(state, records, {"limits": SCENE_DEFAULTS})


class UserFlowTests(unittest.TestCase):
    def test_p0_01_budget_and_stop_in_same_turn(self):
        records = [record(1, "doc", c=100)]
        state = dict(scenes=["doc"], c=100, f=2, t=50)
        self.assertTrue(trial(records, **state)["rows"][0]["passed"])
        result = trial(records, **state, cards=16, stopped=True)
        self.assertIn("最多 16 卡", result["summary"])
        self.assertIsNone(result["rows"][0]["passed"])
        self.assertIn("超上限", result["rows"][0]["reason"])
        self.assertNotIn("32 卡", result["plan"][0]["config"])
        self.assertIn("16 卡", result["plan"][0]["load"])

    def test_p0_02_online_and_total_latency(self):
        rows = [record(1, "doc", c=25), record(2, "doc", c=150)]
        s = dict(scenes=["doc"], users=500, people="online", total_s=3, shares=[5, 30])
        result = trial(rows, **s)
        for branch, target in zip((25, 150), result["rows"], strict=True):
            self.assertIn(f"{branch} 并发", target["branch"])
            self.assertIsNone(target["passed"])
        self.assertTrue(all("整段 ≤ 3 s" in p["load"] for p in result["plan"]))
        self.assertIn("每人", "".join(result["assumptions"]))
        unclassified = trial(rows, **dict(s, scenes=[]))
        self.assertFalse(unclassified["rows"] or unclassified["plan"])
        for token in ("25 并发", "150 并发", "整段 ≤ 3 s", "业务待核"):
            self.assertIn(token, unclassified["summary"])
        self.assertNotIn("25 并发", str(trial(rows, **dict(s, people="accounts"))["rows"]))
        direct = trial(rows, **s, c=27)
        self.assertIn("27 并发", direct["rows"][0]["target"])
        self.assertIsNone(trial(rows, scenes=["doc"], c=25, percentile="P95")["rows"][0]["passed"])
        self.assertIn("26 并发", trial(rows, **dict(s, users=501))["rows"][0]["target"])

    def test_p0_01_superseded_manual_lock_only_as_comparison(self):
        rows = [record(1, "doc", c=100), record(2, "doc", c=100, cards=16),
                record(3, "doc", c=100, cards=8, model="模型乙", out=500)]
        state = dict(scenes=["doc"], c=100, config="R01", swap="no")
        initial = trial(rows, **state)
        self.assertIn("32 卡", initial["rows"][0]["config"])
        result = trial(rows, **state, cards=16, stopped=True)
        self.assertIn("手选配置超限", result["summary"])
        self.assertEqual(result["rows"][0]["refs"], ["R02", "R01"])
        self.assertIn("预算内试算", result["rows"][0]["verdict"])
        self.assertIn("16 卡", result["plan"][0]["config"])
        self.assertNotIn("32 卡", result["plan"][0]["config"])
        self.assertEqual(result["plan"][0]["action"], "先核对预算内配置")
        self.assertIsNone(trial([rows[0], rows[2]], **state, cards=16)["rows"][0]["passed"])
        self.assertEqual(initial, trial(rows, **state))

    def test_p0_03_04_narrow_scope_per_scene_thresholds_and_permutation(self):
        rows = [record(1, "inline", ttft90=910, tpot90=21),
                record(2, "review", ttft90=1869.4, tpot90=19), record(3, "repo")]
        initial = trial(rows, scenes=["inline", "review", "inline"], goal="coverage")
        self.assertIn("1/2", initial["summary"])
        self.assertEqual([False, True], [r["passed"] for r in initial["rows"]])
        for keys in (["inline", "review"], ["review", "inline"]):
            result = trial(rows, scenes=keys, t=22, per={"inline": {"f": 2}, "review": {"f": 1}})
            self.assertIn("1/2", result["summary"])
            by_scene = {r["scene"]: r for r in result["rows"]}
            self.assertEqual(set(by_scene), set(keys))
            self.assertTrue(by_scene["inline"]["passed"])
            self.assertFalse(by_scene["review"]["passed"])
            self.assertIn("首字超 869.4 ms", by_scene["review"]["reason"])
            self.assertNotIn("全仓", str(result["plan"]))

    def test_p0_05_mixed_then_separate(self):
        s = dict(scenes=["inline", "review"], mode="mixed", weights={"inline": 80, "review": 20},
                 rate=10, minutes=15)
        mix = trial([], **s)["plan"][0]
        self.assertEqual(mix["action"], "混合回放")
        for token in ("8 请求/秒", "2 请求/秒", "15 分钟"):
            self.assertIn(token, mix["load"])
        separated = dict(s, mode="separate", per={"inline": {"window": "白天"}, "review": {"window": "夜间"}})
        self.assertFalse({"weights", "rate", "minutes"} & set(clean_state(separated)))
        plans = trial([], **separated)["plan"]
        self.assertEqual(len(plans), 2)
        self.assertIn("白天", plans[0]["load"])
        self.assertIn("夜间", plans[1]["load"])
        self.assertNotIn("请求/秒", str(plans))
        invalid = dict(s, weights={"inline": 50})
        self.assertNotIn("混合回放", str(trial([], **invalid)["plan"]))
        self.assertIn("100%", str(trial([], **invalid)["gaps"]))

    def test_p0_06_current_concurrency_governs_sampling(self):
        rows = [record(1, "repo"), record(2, "repo", c=8), record(3, "repo", c=8, cards=24, model="模型乙")]
        s = dict(scenes=["repo"], cards=24, original_cards=32, model="模型甲", goal="fit",
                 c=8, g="solo", swap="no", r=0)
        result = trial(rows, **s, nc=10)
        self.assertIn("25%", result["summary"])
        item = result["plan"][0]
        for text in ("8 并发", "G=8", "N=80", "N/C=10"):
            self.assertIn(text, item["load"])
        self.assertNotIn("R01", item["refs"])
        self.assertIn("R02", item["refs"])
        self.assertNotIn("模型乙", item["config"])
        self.assertIsNone(result["rows"][0]["passed"])
        self.assertIn("N/C=40", trial(rows, **s, n=320)["plan"][0]["load"])

    def test_p0_07_model_swap_permissions(self):
        rows = [record(1, "repo", cards=24, model="模型乙")]
        s = dict(scenes=["repo"], cards=24, original_cards=32, model="模型甲")
        for swap in ("no", "unknown", "test_only"):
            item = trial(rows, **s, swap=swap)["rows"][0]
            self.assertIsNone(item["passed"])
            self.assertNotIn("模型乙", item["config"])
            if swap == "test_only":
                self.assertIn("仅实验", item["config"])
        self.assertTrue(trial(rows, **s, swap="yes")["rows"][0]["passed"])
        self.assertIsNone(trial(rows, scenes=["repo"], swap="no")["rows"][0]["passed"])

    def test_p0_08_once_does_not_determine_purpose(self):
        s = dict(scenes=["repo"], cards=24, original_cards=32, once=True)
        result = trial([], **s)
        self.assertNotIn("goal", clean_state(s))
        self.assertIn("验证目的待定", result["summary"])
        self.assertIn("仅一轮备选", result["plan"][0]["action"])
        self.assertIn("同条件原配置对照", str(result["gaps"]))


class EvidenceTests(unittest.TestCase):
    def test_catalog_aliases_and_independent_business_identity(self):
        self.assertEqual(set(TEMPLATES), set(SCENE_LOADS))
        aliases = "func inline review fix repo clarify design case log policy follow doc multi".split()
        normalized = clean_state(dict(scenes=aliases, per={"fix": {"g": "solo"}}))
        self.assertEqual(normalized["scenes"], list(SCENE_LOADS))
        self.assertEqual(normalized["per"], {"repair": {"g": "solo"}})
        items = trial([], **normalized)["rows"]
        self.assertEqual(len(items), 13)
        self.assertTrue(all(r["passed"] is None for r in items))
        self.assertEqual(trial([], cards=1)["rows"], [])
        self.assertNotIn("0/0", trial([])["summary"])

    def test_short_model_names_are_resolved_only_when_unambiguous(self):
        first = record(1, "repo", model="DeepSeek-V4.1-Flash")
        other = record(2, "repo", model="DeepSeek-V4.1-Pro")
        s = dict(scenes=["repo"], model="V4.1", swap="no")
        self.assertTrue(trial([first], **s)["rows"][0]["passed"])
        self.assertIsNone(trial([first, other], **s)["rows"][0]["passed"])
        full = dict(s, model=first["model"])
        self.assertEqual(trial([first, other], **full)["rows"][0]["refs"], ["R01"])

    def test_coverage_is_per_configuration_and_denominator_includes_unknowns(self):
        rows = [record(1, "inline"), record(2, "review", version="2.0")]
        result = trial(rows, scenes=["inline", "review", "repo"], config="R02")
        self.assertIn("1/3", result["summary"])
        self.assertEqual([None, True, None], [r["passed"] for r in result["rows"]])
        self.assertEqual(len({r["config"] for r in result["rows"]}), 1)
        self.assertIsNone(trial(rows, scenes=["review"], config="R80")["rows"][0]["passed"])

    def test_missing_target_only_neighbors_and_no_cross_row_slo(self):
        rows = [record(1, "doc", c=48, tpot90=22), record(2, "doc", c=64, ttft90=2200)]
        s = dict(scenes=["doc"], c=50, t=50, f=2)
        item = trial(rows, **s)["rows"][0]
        self.assertIsNone(item["passed"])
        self.assertEqual(item["refs"], ["R01", "R02"])
        self.assertIn("原测试", item["reason"])
        self.assertIn("邻档", item["reason"])
        rows = [record(1, "repo", ttft90=5100, tpot90=19), record(2, "repo", g=1, tpot90=21)]
        item = trial(rows, scenes=["repo"])["rows"][0]
        self.assertFalse(item["passed"])
        self.assertEqual(set(item["refs"]), {"R01", "R02"})
        self.assertTrue(trial(rows, scenes=["repo"], t=22)["rows"][0]["passed"])
        self.assertFalse(trial(rows, scenes=["repo"], g="shared", min_out=150, t=22)["rows"][0]["passed"])

    def test_prefix_variants_are_counterexamples_not_substitutes(self):
        rows = [record(1, "doc", c=96, g=0, ttft90=2700),
                record(2, "doc", c=96, prefix=0.3, ttft90=1800),
                record(3, "doc", c=96, prefix=0.6, n=384)]
        s = dict(scenes=["doc"], c=96, f=2)
        item = trial(rows, **s)["rows"][0]
        self.assertEqual(item["refs"], ["R01", "R02"])
        self.assertFalse(item["passed"])
        self.assertIn("前缀 30%", item["reason"])
        self.assertTrue(trial(rows, **s, prefix=30)["rows"][0]["passed"])
        self.assertEqual(trial(rows, **s, prefix=0)["rows"][0]["refs"], ["R01"])

    def test_five_task_coverage_and_trial_without_changing_template(self):
        scenes = ["fn", "inline", "review", "repair", "repo"]
        rows = [record(i, key, tpot90=21 if key in ("inline", "repo") else 17)
                for i, key in enumerate(scenes, 1)]
        before = trial(rows, scenes=scenes, goal="coverage")
        temporary = trial(rows, scenes=scenes, goal="coverage", t=22)
        self.assertIn("3/5", before["summary"])
        self.assertIn("5/5", temporary["summary"])
        self.assertEqual(before, trial(rows, scenes=scenes, goal="coverage"))

    def test_bad_evidence_and_duplicate_groups_fail_closed(self):
        row = record(1, "fn")
        for override in (dict(g=None), dict(prefix=None), dict(rate=None), dict(n=1), dict(active=False),
                         dict(phase="纯P"), dict(kind="slo"), dict(ttft90=None), dict(out=None), dict(device="未知"),
                         dict(deploy="PD分离", p=1, d=1, pcards=8, dcards=8), dict(configConflict=True)):
            with self.subTest(override=override):
                self.assertIsNone(trial([dict(row, **override)], scenes=["fn"])["rows"][0]["passed"])
        duplicate = dict(row, id="R02", ttft90=7000)
        self.assertIsNone(trial([row, duplicate], scenes=["fn"])["rows"][0]["passed"])
        self.assertIsNone(trial([row, dict(duplicate, out=None)], scenes=["fn"])["rows"][0]["passed"])
        duplicate["approvedRepresentative"] = True
        self.assertFalse(trial([row, duplicate], scenes=["fn"])["rows"][0]["passed"])

    def test_user_constraints_and_hypotheses_remain_separate(self):
        state = dict(scenes=["review", "inline"], shares=[5, 30], users=500, people="online",
                     per={"inline": {"c": 32, "g": "solo", "nc": 10}})
        result = trial([record(1, "inline")], **state)
        self.assertEqual([r["passed"] for r in result["rows"]], [None, True, None, True])
        self.assertTrue(all("32 并发" in r["target"] and "N=320" in r["target"]
                            for r in result["rows"] if r["scene"] == "inline"))
        unknown = trial([record(1, "inline")], scenes=["inline"], unknowns=["质量要求尚待核对"])
        self.assertIn("暂不能", unknown["summary"])
        self.assertEqual(unknown["plan"][0]["action"], "先核查未决条件")
        incomplete = trial([record(1, "doc")], scenes=["doc"], g="solo")
        self.assertIn("G=C", incomplete["rows"][0]["target"])
        self.assertNotIn("模型甲", incomplete["rows"][0]["config"])

    def test_malformed_input_and_immutable_projections(self):
        rows = [record(1, "repair", g=0)]
        for state in (dict(scenes=["invalid"]), dict(c=True), dict(cards=-1), dict(swap="ok"),
                      dict(result={}), dict(metadata=None), dict(scenes=["doc"], per={"doc": {"bogus": []}}),
                      dict(model={}), dict(c=[]), dict(scenes={}),
                      dict(scenes=["repo"], per={"logs": {"t": 2}}), dict(config="RUN-ID"),
                      dict(g=-1), dict(nc=float("nan")), dict(rate=float("inf")), dict(shares=[101])):
            with self.subTest(state=state):
                with self.assertRaises(ValueError):
                    clean_state(state)
                self.assertEqual(trial(rows, **state)["plan"], [])
        state = dict(scenes=["repair"], prefix=60, g="none", r=0, c=16)
        before = deepcopy((rows, state))
        self.assertTrue(trial(rows, **state)["rows"][0]["passed"])
        self.assertEqual(before, (rows, state))

    def test_published_settings_activation_and_private_projection(self):
        import ai_scope
        from test_scene_selection import fixtures, publish

        with TemporaryDirectory() as folder:
            directory = Path(folder)
            fixtures(directory)
            store = WorkspaceStore(directory / "scenes.sqlite")

            def scope(summary=False):
                intent = dict(entry="scenarioSelection", revision=store.get()["revision"], ids=[], releases=[])
                return ai_scope.build_scope(store, intent, summary=summary)["material"]

            release = store.get()["sceneRefs"]["RUN-48"]
            store.publish_scene_advice(dict(
                revision=0, versionId="default", workspaceRevision=store.get()["revision"], limitVersionId="default",
                entries=[dict(scene="repair", goal="bulk", context="solo", c=48, g=48, releaseId=release)]))
            material = scope()
            cfg = material["sceneSettings"]
            self.assertNotIn(release, str(cfg))
            self.assertEqual(cfg["adviceRevision"], 1)
            self.assertEqual(len(cfg["advice"]), 1)
            s = dict(scenes=["repair"], profile="bulk", g="solo")
            self.assertIn("已发布建议", str(ai_scope.evaluate_scene(material, s)))
            self.assertNotIn("已发布建议", str(ai_scope.evaluate_scene(material, dict(s, g="auto"))))
            self.assertNotIn("已发布建议", str(ai_scope.evaluate_scene(scope(True), s)))
            store.publish_scene_limits(dict(revision=0, versionId="default",
                                            limits=dict(SCENE_DEFAULTS, bulkP=10)))
            new = scope()
            self.assertEqual(new["sceneSettings"]["limitRevision"], 1)
            self.assertFalse(ai_scope.evaluate_scene(new, s)["rows"][0]["passed"])
            self.assertIn("按本轮指标超限", str(ai_scope.evaluate_scene(new, s)))
            publish(store, "withdraw", ["RUN-48"])
            self.assertFalse(scope()["sceneSettings"]["advice"])

    @unittest.skipUnless(NODE, "Node.js is required for JS parity checks")
    def test_js_parity_for_exact_demand(self):
        rows = [record(1, "repo", model="甲", g=32), record(2, "repo", model="乙", g=1, out=220),
                record(3, "repo", model="丙", g=8, out=180, ttft90=510),
                record(4, "repo", model="丁", g=0, out=250, rate=5)]
        states = [dict(scenes=["repo"], profile=profile, g=g, min_out=minimum)
                  for profile in ("fast", "bulk") for g in ("auto", "high", "solo", "quarter", "none")
                  for minimum in (0, 200)]
        script = """
const [rows,states]=payload;
const templates={};
for(const [, , , groups] of catalogTree){
    for(const [, , children] of groups){
        for(const [id,name,,i,o,p,c] of children) templates[id]=[name,i,o,p*100,c];
    }
}
const {id,name,i,o,p,c}=initialScenario;
templates[id]=[name,i,o,p*100,c];
const rules=createSceneRules(rows.map((a,i)=>({...a,active:true,runId:a.id,row:i+1,
    dev:a.device,ver:a.version,i:a.input,o:a.output,p:a.prefix,f:a.ttft90,t:a.tpot90})));
const refs=states.map(s=>rules.calculate({...rules.base('ask'),
    i:131072,o:1024,p:.9,c:32,goal:s.profile,contextMode:s.g,min:s.min_out}).pick?.runId||null);
process.stdout.write(JSON.stringify({templates,refs}));
"""
        source = (ROOT / "src/scene_rules.js").read_text(encoding="utf-8")
        selection = (ROOT / "src/scene_selection.js").read_text(encoding="utf-8")
        for start, end in (("const catalogTree =", "const scenes ="),
                           ("const initialScenario =", "const textNorm =")):
            offset = selection.index(start)
            source += "\n" + selection[offset:selection.index(end, offset)]
        program = source + "\nconst payload=" + json.dumps([rows, states]) + ";\n" + script
        result = subprocess.run([NODE, "-"], input=program, encoding="utf-8",
                                capture_output=True, check=True, timeout=20)
        actual = json.loads(result.stdout)
        self.assertEqual(actual["templates"], {k: list(v) for k, v in TEMPLATES.items()})
        for state, ref in zip(states, actual["refs"], strict=True):
            item = trial(rows, **state)["rows"][0]
            self.assertEqual(item["refs"][0] if item["passed"] else None, ref, state)


if __name__ == "__main__":
    unittest.main()
