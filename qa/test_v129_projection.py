"""Dual-path projection of synthetic publications and their evidence."""
import unittest
from copy import deepcopy
from unittest.mock import patch

import team_work
from qa.test_baseline_governance import fixture_run, fixture_suite
from baseline_governance import candidate, empty
from dual_path_projection import cell, projection
from shared_store import compatible_frozen, config_fingerprint


class ProjectionTests(unittest.TestCase):
    def setUp(self):
        self.suite = fixture_suite()
        self.run = fixture_run("R1", self.suite, configVersion="1.0", sourceKey="row-1",
                               values=dict(total_req=639, max_concurrency=8, request_rate=0))
        self.state = dict(suites=[self.suite], results=[self.run], baselineGovernance=empty())
        self.set_active()

    def set_active(self, action="publish"):
        self.entry = dict(candidate(self.state, self.run, action), releaseId="release-1")
        self.state["baselineGovernance"]["active"] = [self.entry]

    def record(self):
        record, = projection(self.state, config_fingerprint)["records"]
        return record

    def test_report_aliases_preserve_all_values(self):
        raw = self.run["raw"]
        raw.update({"前缀数量（组）": None, " 前缀数量(组) ": "  ", "PREFIX_NUM": "—"})
        self.assertEqual(self.record()["load"]["prefix_num"]["status"], "unknown")
        raw.update({"前缀数量（组）": "0.0", " 前缀数量(组) ": 0})
        self.assertEqual(self.record()["load"]["prefix_num"],
                         dict(status="known", value="0", source="执行报告"))
        # Distinct column names can collapse to one normalized label.
        raw["前缀数量（组）"] = 2
        self.assertEqual(self.record()["load"]["prefix_num"]["status"], "conflict")
        raw.update({"前缀数量（组）": "", "PREFIX_NUM": 3})
        self.assertEqual(self.record()["load"]["prefix_num"]["status"], "conflict")

    def test_same_suite_runs_keep_separate_reports(self):
        rows = self.suite["rows"]
        rows.append(dict(rows[0], name="second", concurrency=32))
        second = fixture_run("R2", self.suite, name="second", sourceKey="row-2")
        self.state["results"].append(second)
        entry = dict(candidate(self.state, second, "publish"), releaseId="release-2")
        self.state["baselineGovernance"]["active"].append(entry)
        self.run["raw"] = {"前缀数量": 0, "executed_concurrency": 64}
        second["raw"] = {"前缀数量": 1, "executed_concurrency": 32}
        results = projection(self.state, config_fingerprint)["records"]
        self.assertEqual([(r["runId"], r["load"]["prefix_num"]["value"],
                           r["load"]["concurrency"]["value"]) for r in results],
                         [("R1", "0", "64"), ("R2", "1", "32")])

    def test_duplicate_names_need_a_unique_case(self):
        rows = self.suite["rows"]
        rows.insert(0, dict(rows[0], case_id="C04", concurrency=8))
        self.assertEqual(self.record()["load"]["concurrency"]["value"], "64")
        self.run.pop("caseId")
        self.assertEqual(self.record()["issues"], ["原冻结执行行存在多条匹配"])
        self.run["caseId"] = "C03"
        rows.append(dict(rows[1]))
        self.assertEqual(self.record()["issues"], ["原冻结执行行存在多条匹配"])

    def test_historical_snapshot_requires_its_original_fingerprint(self):
        frozen = deepcopy(self.suite)
        self.suite.update(version="1.1", revisions=[dict(snapshot=frozen)])
        self.suite["rows"][0]["concurrency"] = 8
        raw = self.run["raw"]
        raw.update({"配置版本": "V1.0", "CONFIG_FINGERPRINT": config_fingerprint(frozen)})
        record = self.record()
        self.assertEqual((record["version"], record["load"]["concurrency"]["value"]), ("1.0", "64"))
        raw["配置指纹"] = config_fingerprint(compatible_frozen(frozen))
        self.assertEqual(self.record()["issues"], ["配置版本或指纹证据冲突"])
        del raw["CONFIG_FINGERPRINT"]
        self.assertEqual(self.record()["issues"], ["冻结版本或指纹无法唯一匹配"])

    def test_comparison_delta_reuses_only_exact_frozen_fingerprints(self):
        def delta(previous):
            return team_work.projection(None, 7, self.state, False, True,
                                        previous=previous, current={}, dual_only=True)

        raw = self.run["raw"]
        # The browser applies compatibility defaults which were not present
        # in the original evidence. They may not authenticate a publication.
        compatible = compatible_frozen(self.suite)
        raw["CONFIG_FINGERPRINT"] = config_fingerprint(compatible)
        self.assertNotEqual(raw["CONFIG_FINGERPRINT"], config_fingerprint(self.suite))
        self.assertEqual(delta({})["dualPath"]["records"], [self.record()])
        self.assertTrue(self.record()["issues"])
        self.state["suites"][0] = compatible
        previous = {}
        team_work.read_fingerprints([compatible], {}, previous)
        expected = {"revision": 7, "dualPath": projection(self.state, config_fingerprint)}
        self.assertFalse(expected["dualPath"]["records"][0]["issues"])
        with patch("shared_store.config_fingerprint", wraps=config_fingerprint) as compute:
            self.assertEqual(delta(previous), expected)
            compute.assert_not_called()
        compatible["rows"][0]["concurrency"] = 16
        self.assertEqual(delta(previous)["dualPath"]["records"], [self.record()])
        self.assertTrue(self.record()["issues"])

    def test_linked_statistics_require_matching_evidence(self):
        self.suite["profile"]["mode"] = "slo"
        self.set_active("classify")
        self.assertEqual(self.record()["load"]["data_num"]["status"], "unknown")
        raw = self.run["raw"]
        raw.update({"计划总请求数（个）": 640, "Case ID": "C03", "测试路径": "MA"})
        linked = self.record()
        self.assertEqual(linked["observed"]["total_req"], 639)
        self.assertEqual(linked["load"]["data_num"],
                         dict(status="known", value="640", source="原冻结执行行"))
        raw["Case ID"] = "C04"
        self.assertEqual(self.record()["load"]["data_num"]["status"], "conflict")
        self.run["baselineBinding"] = dict(self.entry["binding"], data_num=123)
        self.assertEqual(self.record()["issues"], ["两份已有执行绑定冲突"])

    def test_prefix_verification_order_and_version(self):
        issue = dict(identity=self.run["identity"], prefixConflict={"version": "1.0"})
        check = dict(identity=self.run["identity"], version="1.1")
        batches = [dict(suiteId=self.suite["id"], issues=[issue]),
                   dict(suiteId=self.suite["id"], prefixVerifications=[check])]
        self.state["imports"] = batches
        self.assertEqual(self.record()["load"]["prefix_ratio"]["status"], "conflict")
        check["version"] = "1.0"
        batches[1]["issues"] = [issue]
        self.assertEqual(self.record()["load"]["prefix_ratio"]["status"], "known")
        batches.reverse()
        self.assertEqual(self.record()["load"]["prefix_ratio"]["status"], "conflict")

    def test_cell_boundaries(self):
        for key, value, status, expected in (
            ("concurrency", None, "unknown", None), ("concurrency", False, "invalid", None),
            ("concurrency", 0, "invalid", None), ("request_rate", 0, "known", "0"),
            ("request_rate", -1, "invalid", None), ("data_num", 1.5, "invalid", None),
            ("data_num", "1,024", "known", "1024"), ("prefix_num", "N/A", "na", "NA"),
            ("prefix_ratio", 1, "known", "1"), ("prefix_ratio", 2, "invalid", None),
            ("data_num", 2**53 - 1, "known", "9007199254740991"), ("data_num", 2**53, "invalid", None),
        ):
            with self.subTest(key=key, value=value):
                self.assertEqual(cell(value, key, "QA"), dict(status=status, value=expected, source="QA"))


if __name__ == "__main__":
    unittest.main()
