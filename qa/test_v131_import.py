"""Synthetic I02/I03 regression, plus optional JS-exported round trips.

Set LAB_TEST_VECTORS to the same scratch JSON path before running
node qa/test_v131_import.js and python -m unittest qa.test_v131_import.
"""
import json
import os
import sys
import unittest
from copy import deepcopy
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import baseline_governance as governance
import shared_store as store
import team_work
from qa import test_team_work as team
from team_state import Problem


class ImportContract(unittest.TestCase):
    def setUp(self):
        self.lab = team.TeamWork()
        self.lab.setUp()
        self.addCleanup(self.lab.doCleanups)

    def design(self, scan=False):
        spec = team.design()
        spec["profile"].update(cards=32, p=3, pcards=24)
        if scan:
            spec["profile"].update(mode="slo", searchAxis="concurrency")
            spec["rows"][0].update(scanAxis="concurrency", scanKey="001",
                                  scanPlan={"min": 32, "max": 32, "step": 1})
        sid = self.lab.post(self.lab.a, "suites/create", suites=[spec])["suiteIds"][0]
        data = self.lab.import_data(sid)
        if scan:
            data["kind"] = "process"
        data["rows"][0].update({"总卡数(张)": 32, "P卡数(张)": 24, "D卡数(张)": 8, "输入吞吐(tps)": 3200})
        return data, self.lab.store.get()["workspace"]["suites"][0]

    def preview(self, data):
        return self.lab.post(self.lab.a, "imports/preview", **data)

    def commit(self, data):
        ticket = self.preview(data)["ticket"]
        return self.lab.post(self.lab.a, "imports/commit", ticket=ticket, **data)

    def test_scan_full_legacy_missing_and_wrong_ids(self):
        data, suite = self.design(scan=True)
        row, raw = suite["rows"][0], data["rows"][0]
        full = team_work.scan_export_id(suite, row)
        self.assertTrue(full.startswith(row["searchGroup"]+"~"))
        self.preview(data)  # no optional group column
        raw["摸高组ID"] = row["searchGroup"]
        self.preview(data)
        for wrong in (full+"0", "other", row["searchGroup"]+"~invalid"):
            with self.subTest(wrong=wrong), self.assertRaisesRegex(Problem, "摸高组ID"):
                self.preview({**data, "rows": [{**raw, "search_group_id": wrong}]})
        for key, value in (("scan_axis", "request_rate"), ("scan_level", 64), ("phase", "纯D")):
            with self.subTest(key=key), self.assertRaises(Problem):
                self.preview({**data, "rows": [{**raw, key: value}]})
        raw["摸高组ID"] = full
        self.assertEqual(1, len(self.commit(data)["runIds"]))
        saved = self.lab.store.get()["workspace"]
        self.assertEqual(saved["results"][0]["raw"]["摸高组ID"], full)
        self.assertEqual(saved["suites"][0]["rows"][0], row)

    def test_conflict_is_atomic_and_consistent_aliases_work(self):
        data, _ = self.design()
        raw = data["rows"][0]
        rev = self.lab.rev
        for key in ("总卡数(张)", "总卡数（张）", "卡数", "cards", "card_count", "total_cards",
                    "P卡数(张)", "P 卡数（张）", "pcards", "p_cards", "D卡", "dcards", "d_cards",
                    "目标输入（Token）", "计划最大并发数（个）", "planned_requests"):
            second = {k: v for k, v in raw.items() if team_work.raw_key(k) != team_work.raw_key(key)}
            with self.subTest(key=key), self.assertRaisesRegex(Problem, "第 2 行.*冻结"):
                self.preview({**data, "rows": [raw, {**second, "Run ID": "second", key: 16}]})
        with self.assertRaisesRegex(Problem, "同名列不一致"):
            self.preview({**data, "rows": [{**raw, "总卡数（张）": 16}]})
        self.assertEqual(rev, self.lab.rev)
        self.assertEqual([], self.lab.store.get()["workspace"]["results"])
        with self.assertRaisesRegex(Problem, "文件 16，测试套 32"):
            self.preview({**data, "rows": [{**raw, "总卡数(张)": 16}]})
        raw.update({"卡数": "32.0", "p_cards": 24, "d_cards": 8, "total_cards": "", "平均输入(Token)": 1234})
        self.commit(data)
        saved = self.lab.store.get()["workspace"]["results"][0]
        self.assertEqual(saved["values"]["input_tps_per_card"], 100)
        self.assertEqual(saved["values"]["actual_input"], 1234)

    def test_shared_new_only_and_publication_recheck(self):
        data, suite = self.design()
        self.commit(data)
        state = self.lab.store.get()["workspace"]
        run = state["results"][0]
        governance.candidate(state, run, "publish")
        run["raw"]["总卡数（张）"] = 16
        before = deepcopy(state)
        store.check_new_reports(before, state)
        self.assertEqual(state, before)
        with self.assertRaisesRegex(store.InvalidWorkspace, "回填与冻结不符"):
            store.check_new_reports({**before, "results": []}, state)
        with self.assertRaisesRegex(governance.KeyErrorDetail, "回填与冻结不符"):
            governance.candidate(state, run, "publish")
        restored = {**before, "results": [], "trash": [{"payload": {"run": run}}]}
        store.check_new_reports(restored, state)
        self.assertEqual(state["suites"][0]["profile"], suite["profile"])

    def test_mixed_roles_are_not_independent_denominators(self):
        _, suite = self.design()
        profile = {**suite["profile"], "deploy": "PD混部"}
        original = deepcopy(profile)
        raw = {"卡数": 32, "P卡数(张)": 8, "D卡数(张)": 8}
        self.assertFalse(governance.frozen_report_conflicts(profile, {}, raw, "fixed"))
        self.assertEqual(["卡数（文件 16，测试套 32）"],
                         governance.frozen_report_conflicts(profile, {}, {**raw, "卡数": 16}, "fixed"))
        self.assertEqual(profile, original)


@unittest.skipUnless(os.environ.get("LAB_TEST_VECTORS"), "Use the paired JS template export")
class BrowserExports(unittest.TestCase):
    def test_original_templates(self):
        vectors = json.loads(Path(os.environ["LAB_TEST_VECTORS"]).read_text(encoding="utf-8"))
        self.assertEqual(len(vectors), 12)
        self.assertEqual(sum(len(v["rows"]) for v in vectors), 76)
        for vector in vectors:
            suite = vector["suite"]
            data = {k: vector[k] for k in ("rows", "kind", "file")}
            data.update(suiteId=suite["id"], version=suite["version"],
                        fingerprint=store.config_fingerprint(store.compatible_frozen(suite)))
            state = {**store.empty_workspace(), "suites": [suite], "seq": 100}
            with self.subTest(suite=suite["name"], file=vector["file"]):
                batch, runs = team_work.parse_import(state, deepcopy(state), data, None)
                self.assertEqual(len(suite["rows"]), batch["accepted"])
                self.assertTrue(all(r["valid"] and r["values"]["input_tps_per_card"] == 100 for r in runs))


if __name__ == "__main__":
    unittest.main()
