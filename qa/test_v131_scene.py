"""Offline I06 checks over synthetic active publications, historical snapshots and AI material."""
from copy import deepcopy
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "qa")]

import ai_scope
from scene_eval import evaluate
from shared_store import (SCENE_DEFAULTS, WorkspaceConflict, WorkspaceStore, empty_workspace,
                          scene_references, scene_samples, scene_topology_valid)
from test_baseline_query_fields import fixture_pair, publish
from test_v130_eval import record


SPLIT = dict(deploy="PD分离", cards=32, p=2, d=2, pcards=16, dcards=16)
INVALID = dict(SPLIT, pcards=17, dcards=15)


class SceneTopologyTests(unittest.TestCase):
    def test_ai_trial_requires_whole_cards_per_role(self):
        for changes, valid in (
            ({}, True), (dict(pcards=24, dcards=8), True), (dict(pcards=17, dcards=15), False),
            (dict(p=3), False), (dict(d=3), False), (dict(p=0), False), (dict(d=1.5), False),
            (dict(pcards=0, dcards=32), False), (dict(pcards=12), False), (dict(dcards=None), False),
            (dict(deploy="PD混部", pcards=17, dcards=15), True), (dict(cards=2**53), False),
        ):
            profile = {**SPLIT, **changes}
            with self.subTest(profile=profile):
                self.assertEqual(scene_topology_valid(profile), valid)
                row = record(1, "repo", **profile)
                result = evaluate({"scenes": ["repo"]}, [row], {"limits": SCENE_DEFAULTS})
                self.assertIs(result["rows"][0]["passed"], True if valid else None)
                self.assertEqual(result["rows"][0]["refs"], ["R01"] if valid else [])

    def test_legacy_bad_split_preserved_but_not_recommended_or_sent_to_ai(self):
        state = empty_workspace()
        for name, profile in (("QA-bad", INVALID), ("QA-good", SPLIT)):
            suite, run = fixture_pair(name, 1, total=320)
            suite["profile"].update(profile)
            suite["rows"][0].update(input_len=131072, output_len=1024, prefix_ratio=.9, concurrency=32)
            run["values"].update(max_concurrency=32, ttft_p90=1000, tpot_p90=17, output_tps=3200)
            run["raw"].update(run["values"])
            state["suites"].append(suite)
            state["results"].append(run)
        with TemporaryDirectory() as folder:
            store = WorkspaceStore(Path(folder) / "qa.sqlite")
            store.save(0, state, admin=True, seed=True)
            publish(store, "publish", ["QA-bad", "QA-good"])
            saved = store.get(admin=True)
            evidence = saved["workspace"]
            refs = scene_references(evidence)
            self.assertEqual(set(refs), {"QA-bad", "QA-good"})
            self.assertEqual(set(scene_samples(evidence)[0]), {refs["QA-good"]})
            request = dict(revision=0, versionId="default", workspaceRevision=saved["revision"],
                           limitVersionId="default")
            entry = dict(scene="repo", goal="fast", context="auto", c=32, g=1)
            with self.assertRaisesRegex(WorkspaceConflict, "卡数待核"):
                store.publish_scene_advice(dict(request, entries=[dict(entry, releaseId=refs["QA-bad"])]))
            self.assertEqual(store.scene_advice()["revision"], 0)
            valid_entry = dict(entry, releaseId=refs["QA-good"])
            self.assertEqual(store.publish_scene_advice(dict(request, entries=[valid_entry]))["entries"],
                             [valid_entry])
            intent = dict(entry="scenarioSelection", revision=saved["revision"], ids=[], releases=[])
            for summary in (False, True):
                scope = ai_scope.build_scope(store, intent, summary=summary)
                material = scope["material"]
                self.assertEqual(material["view"]["count"], 1)
                self.assertEqual(material["view"]["excluded"], 1)
                self.assertEqual([item["run"] for item in scope["members"]], [] if summary else ["QA-good"])
                trial = ai_scope.evaluate_scene(material, {"scenes": ["repo"]})
                self.assertIs(trial["rows"][0]["passed"], True)
            self.assertEqual(store.get(admin=True), saved)
            # A later draft correction must not rehabilitate an old Run's invalid frozen topology.
            revised = deepcopy(evidence)
            old = next(s for s in revised["suites"] if s["profile"]["pcards"] == 17)
            old["revisions"] = [{"snapshot": deepcopy(old)}]
            old["version"] = "1.1"
            old["profile"].update(SPLIT)
            self.assertNotIn(refs["QA-bad"], scene_samples(revised)[0])


if __name__ == "__main__":
    unittest.main()
