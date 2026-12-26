"""Scene scope, permissions, receipts and stale-state coverage. No provider network."""
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import threading
import unittest
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "qa")]
from ai_scope import AIError, build_scope, compact, scene_trial
from shared_store import WorkspaceStore, SCENE_DEFAULTS
from test_scene_selection import fixtures
import test_team_ai
from test_team_ai import Wire, LAB
from test_baseline_query_fields import publish

REPO = dict(scenes=["repo"], c=32, model="模型甲", cards=24, f=5, t=20, swap="no")


def intent(store):
    return dict(entry="scenarioSelection", revision=store.get()["revision"], ids=[], releases=[])


def limits(store):
    store.publish_scene_limits(dict(revision=0, versionId="default", limits=dict(SCENE_DEFAULTS, fastF=9.75)))


class SceneWire(Wire):
    """Simulate only the provider boundary. Exercise the real tool, ledger and UI."""
    def __init__(self):
        super().__init__()
        self.answer = "先说说你要处理的一件事。"
        self.state = {}
        self.prompts = []
        self.tool_results = []
        self.counts = []
        self.measurements = []
        self.delay = None
        self.reached = threading.Event()

    def __call__(self, provider, key, path, body=None, progress=None):
        if path == "/v1/responses/input_tokens":
            assert body["text"] == {"format": {"type": "json_object"}}
            assert set(body) <= {"model", "input", "tools", "reasoning", "text"}
            self.counts.append(json.loads(compact(body)))
            return {"input_tokens": self.measurements.pop(0) if self.measurements else 112}, ""
        if body is None or not body.get("text"):
            return super().__call__(provider, key, path, body, progress)
        assert path == "/v1/responses" and body["store"] is False
        assert not any(x in compact(body) for x in ("QA-private", "TS-QA-", "BL-", "synthetic-key-for-test"))
        msg = body["input"][-1]
        if msg.get("role") == "user":
            self.prompts.append(json.loads(compact(body)))
            self.reached.set()
            if self.delay:
                self.delay.wait(12)
        else:
            self.tool_results.append(json.loads(msg["output"]))
        if msg.get("role") == "user" and body.get("tools"):
            item = dict(type="function_call", name="lab_evaluate", call_id=uuid4().hex,
                        arguments=compact({"state": self.state}))
        else:
            text = compact(dict(state=self.state, answer=self.answer, suggestions=["先按假设比较"]))
            if progress:
                progress(text)
            item = dict(type="message", content=[dict(type="output_text", text=text)])
        return dict(status="completed", model=body["model"], output=[item],
                    usage=dict(input_tokens=112, output_tokens=18)), uuid4().hex


class Material(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        path = Path(folder.name)
        fixtures(path)
        self.store = WorkspaceStore(path / "scenes.sqlite")

    def test_server_only_and_trial(self):
        i = intent(self.store)
        before = self.store.get(publisher=True)
        scope = build_scope(self.store, i)
        self.assertEqual(scope["material"]["view"]["count"], 13)
        self.assertTrue(all(r["phase"] == "完整PD" for r in scope["material"]["records"]))
        self.assertFalse(any(k in compact(scope) for k in ("未发布", "纯 P", "QA-private.xlsx")))
        for bad in (dict(i, ids=["PICK"]), dict(i, releases=["x"]), dict(i, records=[]), dict(i, revision=-1),
                    dict(i, entry="history"), dict(i, entry="compare"), dict(i, summaryOnly=False)):
            with self.assertRaises(AIError):
                build_scope(self.store, bad)
        payload = dict(intent=i, scopeId=scope["scopeId"], state=REPO, export="plan", trial=True)
        result = scene_trial(self.store, payload)["scene"]["result"]
        self.assertTrue(result["rows"][0]["passed"])
        self.assertTrue(result["plan"][0]["refs"])
        self.assertFalse(scene_trial(self.store, dict(payload, state=dict(REPO, t=17)))["scene"]["result"]["rows"][0]["passed"])
        self.assertEqual(self.store.get(publisher=True), before)
        with self.assertRaises(AIError):
            scene_trial(self.store, dict(payload, state=dict(REPO, result={})))
        limits(self.store)
        self.assertEqual(i, intent(self.store))
        with self.assertRaises(AIError):
            scene_trial(self.store, payload)

    def test_summary_boundaries_and_revocation(self):
        i = intent(self.store)
        scope = build_scope(self.store, i, summary=True)
        self.assertFalse(scope["members"] or scope["material"]["records"])
        self.assertNotIn("模型甲", compact(scope))
        payload = dict(intent=i, scopeId=scope["scopeId"], state=REPO, export="summary", trial=True)
        result = scene_trial(self.store, payload, summary=True)["scene"]["result"]
        self.assertTrue(result["rows"][0]["passed"])
        self.assertFalse(result["plan"] or result["rows"][0]["refs"])
        self.assertFalse(any(x in compact(result) for x in ("Atlas", "1600", "R04", "模型乙")))
        for attempt in (dict(payload, export="plan"), dict(payload, state=dict(REPO, config="R04"))):
            with self.assertRaises(AIError):
                scene_trial(self.store, attempt, summary=True)
        publish(self.store, "withdraw", ["PICK"])
        with self.assertRaises(AIError):
            scene_trial(self.store, payload, summary=True)

    def test_empty_catalog(self):
        store = WorkspaceStore(self.store.path.parent / "blank.sqlite")
        scope = build_scope(store, intent(store))
        self.assertEqual(len(scope["material"]["sceneSettings"]["templates"]), 13)
        self.assertEqual(scope["material"]["records"], [])
        res = scene_trial(store, dict(intent=intent(store), scopeId=scope["scopeId"], state=REPO))
        self.assertIsNone(res["scene"]["result"]["rows"][0]["passed"])


@unittest.skipUnless(os.name == "nt", "Team history requires Windows DPAPI")
class Conversations(unittest.TestCase):
    def setUp(self):
        self.lab = h = test_team_ai.TeamCases()
        h.setUp()
        self.addCleanup(h.doCleanups)
        self.addCleanup(h.tearDown)
        h.ai.transport = h.wire = SceneWire()
        h.activate(tools=True)
        h.intent = intent(h.store)

    def test_summary_temporary_and_private_history(self):
        h = self.lab
        for actor in (dict(h.a, ai=False), dict(h.a, role="visitor"), h.admin):
            with self.assertRaises(AIError):
                h.op("scope", {"intent": h.intent}, actor)
        first = h.poll(h.start(question="我也不清楚怎么选"))
        self.assertEqual([item["name"] for item in first["tools"]], ["lab_evaluate"])
        self.assertEqual(len(first["receipts"]), 2)
        self.assertEqual(len(h.wire.counts), 2)
        self.assertEqual(h.wire.counts[1]["input"][-1]["type"], "function_call_output")
        self.assertEqual([x["name"] for x in h.wire.prompts[0]["tools"]], ["lab_evaluate"])
        hist = h.op("read", dict(session=first["session"]))
        self.assertEqual(hist["count"], 4)
        self.assertTrue(hist["canContinue"])
        h.wire.state = REPO
        second = h.poll(h.start(h=hist, question="按全仓的负载算"))
        self.assertEqual(second["session"], first["session"])
        self.assertEqual(second["version"], 2)
        self.assertFalse(second["scene"]["result"]["plan"])
        self.assertNotIn("example", compact(h.wire.prompts))
        self.assertIn("我也不清楚怎么选", compact(h.wire.prompts[-1]))
        h.wire.state = dict(REPO, cards=16)
        latest = h.op("read", dict(session=first["session"]))
        third = h.poll(h.start(h=latest, question="卡数改成16"))
        self.assertEqual(json.loads(h.wire.prompts[-1]["input"][1]["content"])["previous"]["cards"], 24)
        trial = dict(session=first["session"], version=3, scopeId=third["scopeId"],
                     intent=h.intent, state=h.wire.state, export="summary")
        count = len(h.wire.prompts)
        h.op("scene-evaluate", trial)
        h.op("scene-evaluate", dict(trial, trial=True, state=REPO))
        for bad in (dict(trial, export="plan"), dict(trial, version=2),
                    dict(trial, state=REPO), dict(trial, session=None, trial=True)):
            with self.assertRaises(AIError):
                h.op("scene-evaluate", bad)
        self.assertEqual(count, len(h.wire.prompts))
        self.assertFalse(h.op("read", dict(session=first["session"]), dict(h.a, role="admin"))["readable"])
        self.assertFalse(h.op("read", dict(session=first["session"]), dict(h.a, ai=False))["readable"])
        shared = h.poll(h.start(LAB), LAB)
        self.assertFalse(shared["scene"]["result"]["plan"])
        with self.assertRaises(AIError):
            h.op("history", {}, LAB)
        h.op("scene-evaluate", dict(trial, session=shared["session"], version=1), LAB)
        with self.assertRaises(AIError):
            h.op("scene-evaluate", dict(trial, session=shared["session"], version=1), dict(LAB, session="new"))
        limits(h.store)
        self.assertFalse(h.op("read", dict(session=first["session"]))["canContinue"])
        with self.assertRaises(AIError):
            h.op("scene-evaluate", trial)

    def test_oversized_request_blocked_before_dispatch_and_on_return(self):
        h = self.lab
        h.wire.measurements = [3000, 512, 3000]
        first = h.poll(h.start(), expected="failed")
        self.assertIn("1000 Token", first["error"])
        self.assertFalse(h.wire.prompts)
        second = h.poll(h.start(), expected="failed")
        self.assertIn("1000 Token", second["error"])
        self.assertEqual(len(h.wire.prompts), 1)
        self.assertFalse(h.wire.tool_results)
        self.assertEqual(h.op("history")["total"], 0)

    def test_late_result_after_limits_change(self):
        h = self.lab
        h.wire.delay = threading.Event()
        try:
            job = h.start()
            self.assertTrue(h.wire.reached.wait(5))
            limits(h.store)
        finally:
            h.wire.delay.set()
        h.wait_idle()
        with self.assertRaises(AIError):
            h.op("poll", dict(job=job))
        self.assertEqual(h.op("history")["total"], 0)
        self.assertEqual(len(h.wire.prompts), 1)


if __name__ == "__main__":
    unittest.main(verbosity=2)
