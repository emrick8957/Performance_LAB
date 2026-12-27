"""Isolated V1.2.1 tests. Synthetic releases, disposable TeamState and no provider traffic."""

import json
import os
import sqlite3
import subprocess
import sys
import threading
import time
import unittest
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "qa")]
from test_ai_analysis import GPT, SECRET, Protocol, fixture_scope, populate
from test_baseline_query_fields import publish

import ai_provider
import team_ai
from ai_scope import AIError, compact
from team_ai import TeamAI, charge
from shared_store import WorkspaceStore
from team_state import TeamState

ADMIN = {
    "id": "admin:qa",
    "billing": "admin:qa",
    "name": "QA",
    "login": "qa-admin",
    "role": "admin",
    "session": "admin-session",
    "epoch": 1,
    "ai": True,
    "control": True,
    "verified": True,
}
LAB = {
    "id": "shared:lab",
    "billing": "shared:lab",
    "name": "共享",
    "login": "lab",
    "role": "shared",
    "session": "lab-tab-A",
    "epoch": 1,
    "ai": True,
    "control": False,
}
PRICE = {
    "currency": "USD",
    "fx": "1",
    "inputRate": "1",
    "outputRate": "2",
    "inputLimit": 1000,
    "outputLimit": 500,
    "verified": True,
    "source": "Synthetic QA only",
    "validUntil": 4_000_000_000,
}
BOUND, COST = 2000, 148  # 1000+500*2 reserved, 112+18*2 usage


class Wire(Protocol):
    """V1.2.0 GPT/Kimi fixtures, giving each paid request a distinct receipt."""

    def __init__(self):
        super().__init__()
        self.sent = []
        self.entered = threading.Event()
        self.fault = None
        self.extra_tools = 0

    def __call__(self, provider, key, path, body=None, progress=None):
        if body is not None:
            self.sent.append(json.loads(compact(body)))
            self.entered.set()
            if self.fault == "timeout":
                raise AIError("模拟超时", 502)
            if self.fault == "reject":
                raise ai_provider.Rejected("模拟厂商拒绝", 403)
        doc, _ = super().__call__(provider, key, path, body, progress)
        if body is not None:
            if provider == "gpt" and progress and self.extra_tools and doc["output"][0]["type"] == "message":
                self.extra_tools -= 1
                args = {"ids": [], "x": "c", "y": "total", "title": "more", "kind": "line"}
                doc["output"] = [
                    {
                        "type": "function_call",
                        "call_id": uuid4().hex,
                        "name": "lab_chart",
                        "arguments": compact(args),
                    }
                ]
            if self.fault == "missing":
                doc.pop("usage")
            if self.fault == "overshoot":
                doc["usage"]["input_tokens"] = 3000
            if self.fault == "invalid-tool":
                doc["output"][0]["arguments"] = compact(
                    {"ids": ["OUTSIDE"], "x": "c", "y": "total", "title": "invalid", "kind": "line"}
                )
        return doc, "request-" + uuid4().hex


class FeeMath(unittest.TestCase):
    def test_verified_max_and_disjoint_tokens(self):
        p = dict(
            PRICE,
            inputRate="2",
            cachedRate="0.1",
            cacheWriteRate="3",
            outputRate="5",
            reasoningRate="7",
            fixedMicros=1,
            currency="CNY",
            fx="0.125",
        )
        self.assertEqual(charge(p), 814)
        counts = {
            "inputTokens": 100,
            "outputTokens": 40,
            "cachedTokens": 20,
            "reasoningTokens": 10,
            "cacheWriteTokens": 10,
        }
        self.assertEqual(charge(p, counts), 50)  # ceil((140+2+30+150+70)/8)+1
        p["tiers"] = [
            {"through": 100, "inputRate": "1", "outputRate": "1"},
            {"through": 1000, "inputRate": "9", "outputRate": "8"},
        ]
        self.assertEqual(charge(p, counts), 19)
        self.assertEqual(charge(p, dict(counts, inputTokens=101)), 155)
        self.assertEqual(charge(p), 1626)
        for broken in (
            dict(p, tiers=p["tiers"][:1]),
            dict(p, verified=False),
            dict(p, fixedMicros=-1),
            dict(p, inputLimit=None),
            dict(p, outputRate="NaN"),
            dict(p, inputRate="1e10000"),
        ):
            with self.assertRaises(AIError):
                charge(broken)


def check_reopen():
    """Read this test's disposable database in a new interpreter with an empty process cache."""
    args = json.load(sys.stdin)
    team = TeamState(WorkspaceStore(Path(args["path"])))
    ai = TeamAI(team, transport=Wire())
    with closing(team.connect()) as db:
        assert ai._binding(db, "gpt")["key"] == SECRET
    actor = args["actor"]
    assert ai.handle(actor, "usage", {}, lambda: True)["totals"] == args["totals"]
    assert ai.handle(args["peer"], "history", {}, lambda: True)["total"] == 0
    assert ai.handle(actor, "history", {}, lambda: True)["total"] == int(not args["deleted"])
    if not args["deleted"]:
        item = ai.handle(actor, "read", {"session": args["session"]}, lambda: True)
        assert item["turns"][0]["question"] == "QA_PRIVATE_001"


@unittest.skipUnless(os.name == "nt", "Windows DPAPI required for actual team-private persistence")
class TeamCases(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        self.store = populate(tmp.name, concurrencies=(1, 2))
        self.state = TeamState(self.store, create=True)
        self.wire = Wire()
        self.ai = TeamAI(self.state, transport=self.wire)
        self.admin = dict(ADMIN)
        self.a = self.create("qa-alice")
        self.intent = fixture_scope(self.store)
        self.valid = True

    def tearDown(self):
        if self.wire.wait:
            self.wire.wait.set()
        self.wait_idle()

    def create(self, login, replacement=None):
        result = self.state.manage(
            self.admin,
            "replace" if replacement else "create",
            dict(
                login=login,
                name="相同姓名",
                role="analyst",
                ai=True,
                roster=login,
                confirmed=True,
                **(replacement or {}),
            ),
        )
        sid, _ = self.state.authenticate(
            "activate",
            {"login": login, "password": "temporary-qa-only", "ticket": result["ticket"]},
            "fixture",
        )
        return self.state.session(sid)

    def op(self, op, data=None, p=None, authorized=None):
        return self.ai.handle(p or self.a, op, data or {}, authorized or (lambda: self.valid))

    def manage(self, op, **data):
        return self.op("admin/" + op, data, self.admin)

    def limits(self, scope, day, month=None):
        self.manage("limits", scope=scope, dayMicros=day, monthMicros=day if month is None else month)

    def candidate(self, tools=False, provider="gpt", price=PRICE):
        state = self.manage("state")
        item = self.manage("catalog", provider=provider, key=SECRET, version=state["version"])
        return {
            "provider": provider,
            "model": GPT if provider == "gpt" else "kimi-k2.6",
            "effort": "xhigh" if provider == "gpt" else "disabled",
            "tools": tools,
            "draft": item["draft"],
            "version": item["version"],
            "price": price,
        }

    def activate(self, tools=False, provider="gpt", price=PRICE):
        for pool in ("team", "default", "shared", "test"):
            self.limits(pool, 2_000_000)
        candidate = self.candidate(tools, provider, price)
        proof = self.manage("test", **candidate)["proof"]
        result = self.manage("publish", **candidate, proof=proof, confirm=True)
        self.wire.entered.clear()
        return result

    def form(self, p=None, h=None, question="QA_PRIVATE_001", **extra):
        p = p or self.a
        intent = extra.pop("intent", None) or (h["intent"] if h else self.intent)
        scope = h["scope"] if h else self.op("scope", {"intent": intent}, p)
        data = {
            "messageId": uuid4().hex,
            "question": question,
            "once": False,
            "temporary": p["role"] == "shared",
            "target": None,
            "version": h["version"] if h else 0,
            "session": h["session"] if h else None,
            "generation": self.op("preferences", p=p)["generation"],
            "intent": intent,
            "scopeId": scope["scopeId"],
        }
        data.update(extra)
        return data

    def preview(self, data, p=None):
        return dict(data, ticket=self.op("preview", data, p)["ticket"])

    def start(self, p=None, h=None, **extra):
        payload = self.preview(self.form(p, h, **extra), p)
        return self.op("start", payload, p)["job"]

    def poll(self, job, p=None, expected="done"):
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline:
            result = self.op("poll", {"job": job}, p)
            if result["status"] != "running":
                self.assertEqual(result["status"], expected, result)
                return result.get("result", result)
            time.sleep(0.01)
        self.fail("job timeout")

    def wait_idle(self):
        for _ in range(4):
            self.assertTrue(self.ai.gate.acquire(timeout=8))
        for _ in range(4):
            self.ai.gate.release()

    def history(self, subject=None):
        result = self.poll(self.start(subject), subject)
        return self.op("read", {"session": result["session"]}, subject)

    def test_astra_budget_and_counted_continuations(self):
        self.assertIn("尚未发布", self.op("preferences")["unavailable"])
        self.wire.models.append(team_ai.ASTRA)
        self.limits("team", 10_000_000, 50_000_000)
        self.limits("test", 1_000_000)
        self.limits("default", 5_000_000, 10_000_000)
        state = self.manage("state")
        cat = self.manage("catalog", provider="gpt", key=SECRET, version=state["version"])
        price = team_ai.astra_price()
        self.assertFalse(price["verified"])
        if price["validUntil"] > team_ai.now():
            self.assertEqual(cat["recommended"]["price"], price)
        cfg = dict(provider="gpt", draft=cat["draft"], version=cat["version"],
                   model=team_ai.ASTRA, effort="medium", tools=True,
                   price=dict(price, validUntil=PRICE["validUntil"], verified=True))
        self.assertEqual(self.manage("quote", **cfg)["turnMicros"], 895360)
        counts = []

        def dispatch(provider, key, path, body=None, progress=None):
            if path == "/v1/responses/input_tokens":
                self.assertEqual(set(body), {"model", "input", "tools", "reasoning"})
                self.assertEqual(body["reasoning"], {"effort": "medium"})
                return {"input_tokens": counts.pop(0)}, ""
            return self.wire(provider, key, path, body, progress)

        self.ai.transport = dispatch
        for invalid in (None, True, 12001):
            counts.append(invalid)
            with self.assertRaises(AIError):
                self.manage("test", **cfg)
        self.assertEqual(len(self.wire.sent), 0)
        counts.extend([12000, 12001])
        with self.assertRaises(AIError):
            self.manage("test", **cfg)
        self.assertEqual(len(self.wire.sent), 1)
        counts.extend([112, 240])
        proof = self.manage("test", **cfg)["proof"]
        self.manage("publish", **cfg, proof=proof, confirm=True)
        self.assertEqual(self.op("preferences")["nextMicros"], 1607680)
        counts.extend([128000, 128000])
        form = self.form()
        q = self.op("preview", dict(form, autoLimit=True))
        self.assertEqual(q["turnMicros"], 5_000_000)
        self.poll(self.op("start", dict(form, turnMicros=q["turnMicros"], ticket=q["ticket"]))["job"])
        self.assertEqual(counts, [])
        self.assertEqual(len(self.wire.sent), 5)
        print("PASS Astra bounded probes, tool continuations and member analysis")

    def test_publication_and_tool_proofs(self):
        self.assertFalse(self.op("preferences")["canUse"])
        for p in (self.a, LAB, dict(self.admin, control=False)):
            with self.assertRaises(AIError):
                self.op("admin/state", p=p)
        candidate = self.candidate(True)
        with self.assertRaises(AIError):
            self.manage("test", **candidate)  # no initial limits
        self.assertEqual(len(self.wire.sent), 0)
        self.limits("test", BOUND + COST - 1)
        self.limits("team", 1_000_000)
        self.assertEqual(self.manage("quote", **candidate)["turnMicros"], 2 * BOUND)
        with self.assertRaises(AIError):
            self.manage("test", **candidate)
        self.assertEqual(self.manage("usage")["totals"]["countedMicros"], COST)
        self.assertFalse(self.manage("state")["active"])
        self.limits("test", 1_000_000)
        proof = self.manage("test", **candidate)["proof"]
        with self.assertRaises(AIError):
            self.manage("publish", **dict(candidate, effort="high"), proof=proof, confirm=True)
        result = self.activate(True)
        self.assertNotIn(SECRET, compact(result))
        self.assertEqual(self.activate(True)["generation"], result["generation"])
        data = self.preview(self.form())
        self.activate(True, "kimi")
        with self.assertRaises(AIError):
            self.op("start", data)
        h = self.history()
        self.assertEqual((h["provider"], len(h["turns"][0]["receipts"])), ("kimi", 2))
        self.assertNotIn("reasoning_content", compact(h))
        v = self.manage("state")["version"]
        self.assertFalse(self.manage("remove", provider="kimi", version=v, confirm=True)["active"])

    def test_windows_reopen(self):
        self.activate()
        peer = self.create("qa-bob")
        tid = self.history()["session"]
        self.wait_idle()
        totals = self.op("usage")["totals"]
        self.assertEqual(totals["requests"], 1)
        for deleted in (False, True):
            if deleted:
                preview = self.op("delete-preview", {"sessions": [tid]})
                self.assertEqual(self.op("delete-history", {"ticket": preview["ticket"]})["deleted"], 1)
            data = dict(path=str(self.store.path), actor=self.a, peer=peer, session=tid, totals=totals, deleted=deleted)
            subprocess.run(
                [sys.executable, "-B", "-X", "utf8", __file__, "--check-reopen"],
                input=compact(data).encode(), check=True, timeout=30,
            )
        print("PASS team DPAPI fresh process model, history, actor isolation, deletion and usage", flush=True)

    def test_empty_history_skips_projection_but_checks_inputs_and_authorization(self):
        with (
            patch.object(team_ai, "ScopeIndex", wraps=team_ai.ScopeIndex) as index,
            patch.object(self.ai, "_preferences", wraps=self.ai._preferences) as prefs,
        ):
            self.assertEqual(self.op("history"), {"items": [], "total": 0})
            prefs.assert_not_called()
            with self.assertRaises(AIError):
                self.op("history", {"query": "x" * 201})
            with self.assertRaises(AIError):
                self.op("history", authorized=lambda: False)
            index.assert_not_called()

    def test_empty_history_health_check_does_not_block_the_team(self):
        acquired = threading.Event()

        def other_request():
            with self.state.lock:
                acquired.set()

        def probe():
            worker = threading.Thread(target=other_request)
            worker.start()
            self.addCleanup(worker.join, 5)
            self.assertTrue(acquired.wait(3))

        with patch.object(self.ai, "_check_empty_history", side_effect=probe) as check:
            self.assertEqual(self.op("history"), {"items": [], "total": 0})
            check.assert_called_once_with()

    def test_empty_history_still_rejects_corrupt_business_records(self):
        self.assertEqual(self.op("history")["total"], 0)
        with closing(self.store.connect()) as db, db:
            missing = json.loads(db.execute("SELECT payload FROM runs WHERE position=1").fetchone()[0])
            del missing["id"]
            db.execute("UPDATE runs SET payload=? WHERE position=1", (compact(missing),))
        with self.assertRaises(AIError):
            self.op("history")
        with closing(self.store.connect()) as db, db:
            # Distinct SQL keys but a duplicate embedded Run identity.
            db.execute("UPDATE runs SET payload=(SELECT payload FROM runs WHERE position=0) WHERE position=1")
        with self.assertRaises(AIError) as error:
            self.op("history")
        self.assertEqual(error.exception.status, 409)
        with closing(self.store.connect()) as db, db:
            db.execute("UPDATE runs SET payload='{' WHERE position=1")
        with self.assertRaises(AIError):
            self.op("history")
        with closing(self.store.connect()) as db, db:
            db.execute("DELETE FROM workspace_meta")
        with self.assertRaises(AIError):
            self.op("history")

    def test_persistent_history_and_isolation(self):
        self.activate()
        b = self.create("qa-bob")
        h = self.history()
        tid = h["session"]
        self.assertEqual(h["rounds"], 1)
        self.assertTrue(h["canContinue"])
        self.assertEqual(h["expires"] - h["updated"], 90 * 86400)
        self.assertEqual(self.op("history", {"query": "qa_private"})["total"], 1)
        self.assertNotIn("QA_PRIVATE", compact(self.manage("usage")))
        self.assertNotIn("QA_PRIVATE", compact(self.manage("state")))
        self.assertNotIn("QA_PRIVATE", compact(self.op("usage")))
        for p in (b, dict(ADMIN, control=False)):
            with patch.object(team_ai, "ScopeIndex", wraps=team_ai.ScopeIndex) as index:
                self.assertEqual(self.op("history", p=p)["total"], 0)
                index.assert_not_called()
            for op, fields in (
                ("read", {"session": tid}),
                ("delete-preview", {"sessions": [tid]}),
                ("edit", {"session": tid, "title": "X", "version": 1}),
            ):
                with self.assertRaises(AIError):
                    self.op(op, fields, p)
        self.assertNotIn(b"QA_PRIVATE", self.state.path.read_bytes())
        self.assertNotIn(SECRET.encode(), self.state.path.read_bytes())
        backup = self.folder / "business-backup.sqlite"
        self.store.backup(backup)
        self.assertNotIn(b"QA_PRIVATE", backup.read_bytes())
        self.assertNotIn(b"ai_thread", backup.read_bytes())
        self.wait_idle()
        self.ai = TeamAI(TeamState(self.store), transport=self.wire)
        a2 = dict(self.a, session="other-device")
        h = self.op("read", {"session": tid}, a2)
        self.assertEqual(h["turns"][0]["question"], "QA_PRIVATE_001")
        self.assertTrue(self.poll(self.start(a2, h, once=True, question="ONCE_SECRET"), a2)["answer"])
        result = self.poll(self.start(a2, h, question="NEXT_QUESTION"), a2)
        self.assertEqual(result["version"], 2)
        self.assertNotIn("ONCE_SECRET", compact(self.wire.sent[-1]))
        self.assertIn("QA_PRIVATE_001", compact(self.wire.sent[-1]))
        self.assertNotIn(b"ONCE_SECRET", self.state.path.read_bytes())
        self.assertEqual(self.op("read", {"session": tid})["rounds"], 2)
        self.op("edit", {"session": tid, "version": 2, "title": "PRIVATE_TITLE", "pinned": True})
        self.assertEqual(self.op("history", {"query": "private_title"})["total"], 1)
        self.assertNotIn(b"PRIVATE_TITLE", self.state.path.read_bytes())
        self.activate(provider="kimi")
        self.assertFalse(self.op("read", {"session": tid})["canContinue"])
        with self.assertRaises(AIError):
            self.start(h=h)
        self.assertNotIn("QA_PRIVATE", compact(self.wire.sent[-1]))

    def test_shared_and_guests(self):
        self.activate(True)
        for op in ("history", "usage", "read", "delete-preview", "admin/usage"):
            with self.assertRaises(AIError):
                self.op(op, p=LAB)
        with self.assertRaises(AIError):
            self.op("preferences", p=dict(LAB, role="visitor", id="shared:guest"))
        with self.assertRaises(AIError):
            self.start(LAB, temporary=False)
        job = self.start(LAB, question="PRIVATE_LAB_TEMP")
        result = self.poll(job, LAB)
        lab2 = dict(LAB, session="other-tab")
        with self.assertRaises(AIError):
            self.op("poll", {"job": job}, lab2)
        with self.assertRaises(AIError):
            self.start(lab2, session=result["session"], version=1)
        self.poll(self.start(LAB, session=result["session"], version=1), LAB)
        self.assertIn("PRIVATE_LAB_TEMP", compact(self.wire.sent[-1]))
        self.assertNotIn(b"PRIVATE_LAB_TEMP", self.state.path.read_bytes())
        self.op("clear", {"session": result["session"]}, LAB)
        with self.assertRaises(AIError):
            self.start(LAB, session=result["session"], version=2)
        self.assertEqual(self.manage("usage", subject="shared")["totals"]["requests"], 4)
        self.assertEqual(self.op("history")["total"], 0)

    def test_request_identity_and_material_changes(self):
        self.activate()
        first, second = self.history(), self.history()
        with patch.object(team_ai, "ScopeIndex", wraps=team_ai.ScopeIndex) as index:
            self.assertEqual(self.op("history", {"query": "qa_private"})["total"], 2)
            index.assert_called_once_with(self.store)
        prepared = self.preview(self.form(h=first))
        count = len(self.wire.sent)
        for fields in (
            {"session": second["session"]},
            {"once": True},
            {"target": 800},
            {"temporary": True},
            {"question": "different"},
        ):
            trial = self.preview(self.form(h=first))
            with self.assertRaises(AIError):
                self.op("start", dict(trial, **fields))
        with self.assertRaises(AIError):
            self.op("start", prepared, dict(self.a, session="new-device"))
        self.assertEqual(len(self.wire.sent), count)
        late = self.preview(self.form(h=first))
        ids = [self.op("start", prepared)["job"] for _ in range(10)]
        self.assertEqual(len(set(ids)), 1)
        self.poll(ids[0])
        self.assertEqual(len(self.wire.sent), count + 1)
        for wrong in (late, dict(prepared, question="different")):
            with self.assertRaises(AIError):
                self.op("start", wrong)
        self.assertEqual(self.op("read", {"session": first["session"]})["rounds"], 2)
        # Simulate unrelated workspace commits and a publication withdrawal in this disposable fixture.
        with closing(self.store.connect()) as db, db:
            db.execute("UPDATE workspace_meta SET revision=revision+1")
        reopened = self.op("read", {"session": first["session"]})
        self.assertTrue(reopened["canContinue"])
        self.assertNotEqual(reopened["scope"]["scopeId"], first["scope"]["scopeId"])
        self.poll(self.start(h=reopened))
        publish(self.store, "withdraw", [self.intent["ids"][-1]])
        self.assertFalse(self.op("read", {"session": first["session"]})["readable"])
        self.assertEqual(self.op("history", {"query": "QA_PRIVATE"})["total"], 0)
        self.assertNotIn("QA_PRIVATE", compact(self.op("history")))
        with self.assertRaises(AIError):
            self.op("scope", {"intent": dict(self.intent, revision=fixture_scope(self.store)["revision"])})

    def test_independent_map_requires_exact_confirmation(self):
        self.activate()
        ids = self.intent["ids"]
        self.assertEqual(len(ids), 4)
        pairs = [[ids[0], ids[2]], [ids[1], ids[3]]]
        intent = dict(
            self.intent, entry="heatmap", scene="path", selected=False, originalIds=ids[:2], pairs=pairs
        )
        result = self.op("scope", {"intent": intent})
        self.assertEqual(result["change"]["add"], ids[2:])
        form = self.form(intent=intent)
        with self.assertRaises(AIError):
            self.preview(form)
        with self.assertRaises(AIError):
            self.op(
                "scope",
                {
                    "intent": dict(intent, pairs=[p[::-1] for p in pairs]),
                    "rangeTicket": result["rangeTicket"],
                },
            )
        result = self.op("scope", {"intent": intent})
        self.op("scope", {"intent": intent, "rangeTicket": result["rangeTicket"]})
        self.assertEqual(self.op("usage")["totals"]["requests"], 0)
        self.poll(self.op("start", self.preview(form))["job"])
        self.assertEqual(self.wire.requests[-1]["model"], GPT)

    def test_automatic_turn_limit_and_stale_budget(self):
        self.activate(True)
        self.limits("team", 2_000_000, 2_000_000)
        self.limits("default", 9000, 7000)
        self.assertEqual(self.op("preferences")["defaultTurnMicros"], 7000)
        self.limits("team", 2 * COST + 6500, 2_000_000)
        self.assertEqual(self.op("preferences")["defaultTurnMicros"], 6500)
        form = self.form()
        before = len(self.wire.sent)
        quote = self.op("preview", dict(form, autoLimit=True))
        self.assertEqual(quote["turnMicros"], 6500)
        self.assertEqual(len(self.wire.sent), before)
        with self.assertRaises(AIError):
            self.op("start", dict(form, turnMicros=7000, ticket=quote["ticket"]))
        with self.assertRaises(AIError):
            self.op("preview", dict(form, autoLimit=True, turnMicros=7000))
        quote = self.op("preview", dict(form, autoLimit=True))
        prepared = dict(form, turnMicros=quote["turnMicros"], ticket=quote["ticket"])
        self.limits("team", 2 * COST + BOUND - 1, 2_000_000)
        self.assertIn("额度不足", self.poll(self.op("start", prepared)["job"], expected="failed")["error"])
        self.assertEqual(len(self.wire.sent), before)
        with self.assertRaisesRegex(AIError, "额度不足"):
            self.op("preview", dict(self.form(), autoLimit=True))
        self.limits("team", 2 * COST + 6500, 2_000_000)
        form = self.form()
        quote = self.op("preview", dict(form, autoLimit=True))
        self.poll(self.op("start", dict(form, turnMicros=quote["turnMicros"], ticket=quote["ticket"]))["job"])
        self.assertEqual(len(self.wire.sent), before + 2)
        self.assertEqual(self.op("history")["total"], 1)
        self.assertEqual(self.op("preferences")["defaultTurnMicros"], 6500 - 2 * COST)
        print("PASS automatic turn cap, signed quote and budget recheck")

    def test_budget_concurrency_recheck_and_pool_identity(self):
        self.activate(True)
        self.limits(self.a["id"], 5000)
        self.limits("team", 2 * COST + BOUND + COST - 1)
        self.wire.wait = threading.Event()
        first = self.start()
        self.assertTrue(self.wire.entered.wait(5))
        a2 = dict(self.a, session="other")
        second = self.start(a2)
        self.assertIn("额度不足", self.poll(second, a2, expected="failed")["error"])
        self.assertEqual(self.op("usage")["totals"]["reservedMicros"], BOUND)
        self.wire.wait.set()
        self.assertIn("额度不足", self.poll(first, expected="failed")["error"])
        self.assertEqual(self.op("history")["total"], 0)
        summary = self.op("usage")
        self.assertEqual(
            (summary["totals"]["countedMicros"], summary["balance"]["dayMicros"]), (COST, BOUND - 1)
        )
        self.limits("team", 2_000_000)
        self.poll(self.start(turnMicros=BOUND), expected="failed")
        self.assertEqual(self.op("usage")["totals"]["requests"], 2)
        self.limits(self.a["id"], 0)
        self.state.manage(self.admin, "disable", {k: self.a[k] for k in ("id", "epoch")})
        old = self.state.members()[0]
        replacement = self.create("new-alice", {"id": old["id"], "epoch": old["epoch"]})
        self.assertEqual(replacement["billing"], self.a["billing"])
        summary = self.op("usage", p=replacement)
        self.assertEqual(summary["items"], [])
        self.assertEqual(summary["balance"]["dayMicros"], 0)
        self.assertEqual(summary["balance"]["priorMicros"], 2 * COST)
        self.poll(self.start(replacement), replacement, "failed")
        self.limits(replacement["id"], None)
        self.assertEqual(self.op("usage", p=replacement)["balance"]["dayMicros"], 2_000_000 - 4 * COST)
        self.assertEqual(self.op("history", p=replacement)["total"], 0)

    def test_revoke_and_late_cancellation(self):
        self.activate(True)
        self.wire.wait = threading.Event()
        job = self.start()
        self.assertTrue(self.wire.entered.wait(5))
        self.valid = False
        self.wire.wait.set()
        self.wait_idle()
        self.valid = True
        self.assertEqual(self.op("usage")["totals"]["requests"], 1)
        self.assertEqual(self.op("history")["total"], 0)
        self.poll(job, expected="failed")
        self.wire.wait.clear()
        self.wire.entered.clear()
        job = self.start()
        self.assertTrue(self.wire.entered.wait(5))
        self.op("cancel", {"job": job})
        self.wire.wait.set()
        self.wait_idle()
        self.assertEqual(self.op("usage")["totals"]["countedMicros"], 2 * COST)
        self.assertEqual(self.op("history")["total"], 0)
        with self.assertRaises(AIError):
            self.op("poll", {"job": job})
        self.wire.fault = "invalid-tool"
        self.poll(self.start(), expected="failed")
        self.assertEqual(self.op("usage")["totals"]["requests"], 3)

    def test_pending_receipt_cross_window_and_adjustment(self):
        month_end = int(datetime(2030, 1, 31, 15, 59, 59, tzinfo=timezone.utc).timestamp())
        with patch.object(team_ai, "now", return_value=month_end):
            self.activate()
            self.wire.fault = "timeout"
            self.poll(self.start(), expected="failed")
            row = self.op("usage")["items"][0]
            self.assertEqual(row["pendingMicros"], BOUND)
            self.assertEqual(row["day"], "2030-01-31")
        self.wait_idle()
        with patch.object(team_ai, "now", return_value=month_end + 1):
            self.wire.fault = None
            self.ai = TeamAI(TeamState(self.store), transport=self.wire)
            self.limits(self.a["id"], BOUND)
            self.assertEqual(self.op("usage")["balance"]["monthMicros"], 0)
            self.poll(self.start(), expected="failed")
            receipt = {
                "attempt": row["attempt"],
                "requestId": "provider-invoice-001",
                "evidence": "verified-invoice",
                "billedMicros": COST,
            }
            with self.assertRaises(AIError):
                self.manage("reconcile", **dict(receipt, evidence=""))
            self.manage("reconcile", **receipt)
            self.assertTrue(self.manage("reconcile", **receipt)["repeated"])
            with self.assertRaises(AIError):
                self.manage("reconcile", **dict(receipt, billedMicros=0))
            self.assertEqual(self.op("usage")["balance"]["dayMicros"], BOUND)
            self.poll(self.start())
            self.assertEqual(self.op("usage")["items"][0]["day"], "2030-02-01")
            self.assertEqual(self.op("usage")["totals"]["countedMicros"], 2 * COST)
            self.assertEqual(self.op("usage")["balance"]["monthMicros"], BOUND - COST)

    def test_expiration_and_delete_version(self):
        self.activate()
        h = self.history()
        preview = self.op("delete-preview", {"all": True})
        self.poll(self.start(h=h))
        with self.assertRaises(AIError):
            self.op("delete-history", {"ticket": preview["ticket"]})
        h = self.op("read", {"session": h["session"]})
        self.wire.wait = threading.Event()
        self.wire.entered.clear()
        self.start(h=h)
        self.assertTrue(self.wire.entered.wait(5))
        preview = self.op("delete-preview", {"sessions": [h["session"]]})
        self.assertEqual((preview["rounds"], preview["running"]), (2, 1))
        self.assertEqual(self.op("delete-history", {"ticket": preview["ticket"]})["deleted"], 1)
        self.wire.wait.set()
        self.wait_idle()
        self.assertEqual(self.op("history")["total"], 0)
        self.assertEqual(self.op("usage")["totals"]["requests"], 3)
        self.manage("retention", days=30)
        h = self.history()
        self.manage("retention", days=180)
        self.assertEqual(h["expires"] - h["updated"], 30 * 86400)
        self.op("edit", {"session": h["session"], "version": h["version"], "pinned": True})
        with patch.object(team_ai, "now", return_value=h["expires"] - 1):
            self.assertEqual(self.op("history")["total"], 1)
        with patch.object(team_ai, "now", return_value=h["expires"]):
            self.ai.cleanup()
            with patch.object(team_ai, "ScopeIndex", wraps=team_ai.ScopeIndex) as index:
                self.assertEqual(self.op("history")["total"], 0)
                index.assert_not_called()
        self.assertEqual(self.op("history")["total"], 0)
        self.assertEqual(self.op("usage")["totals"]["requests"], 4)

    def test_missing_receipts_and_hard_overrun(self):
        self.activate()
        self.wire.fault = "missing"
        self.poll(self.start(), expected="failed")
        self.assertEqual(self.op("usage")["totals"]["pendingMicros"], BOUND)
        self.wire.fault = "overshoot"
        self.start()
        self.wait_idle()
        self.assertFalse(self.op("preferences")["canUse"])
        self.assertFalse(self.manage("state")["active"])
        self.assertEqual(self.op("usage")["totals"]["countedMicros"], 3036)
        self.assertEqual(self.op("history")["total"], 0)

    def test_multiple_tool_returns_admitted_individually(self):
        # Synthetic operator-entered rates only. This checks the wire payload,
        # microdollar math and admission sequence; no vendor account is used.
        price = dict(
            PRICE,
            inputLimit=400000,
            outputLimit=8192,
            inputRate="0.75",
            cachedRate="0.075",
            outputRate="4.50",
        )
        self.wire.models.append("gpt-5.4-mini")
        for pool in ("team", "test", "default"):
            self.limits(pool, 2_000_000)
        c = dict(self.candidate(True, price=price), model="gpt-5.4-mini", effort="low")
        bound, actual = 336864, 165
        self.assertEqual(self.manage("quote", **c)["nextMicros"], bound)
        proof = self.manage("test", **c)
        self.manage("publish", **c, proof=proof["proof"], confirm=True)
        self.wire.extra_tools = 5
        failed = self.poll(self.start(turnMicros=bound + 2 * actual), expected="failed")
        self.assertIn("额度不足", failed["error"])
        self.assertEqual(self.op("history")["total"], 0)
        ledger = self.op("usage")
        self.assertEqual(ledger["totals"]["requests"], 3)
        self.assertEqual(ledger["totals"]["countedMicros"], 3 * actual)
        self.assertEqual(len(self.wire.sent), 5)
        self.assertTrue(all(row["boundMicros"] == bound for row in ledger["items"]))
        self.assertTrue(
            all(b["service_tier"] == "default" and b["max_output_tokens"] == 8192 for b in self.wire.sent)
        )
        self.assertTrue(
            all(
                len(compact(a)) < len(compact(b))
                for a, b in zip(self.wire.sent[2:-1], self.wire.sent[3:], strict=True)
            )
        )
        self.assertEqual(self.manage("usage")["totals"]["countedMicros"], 5 * actual)
        self.assertEqual(self.manage("usage", subject="test")["totals"]["requests"], 2)

    def test_interrupted_attempts_keep_only_uncertain_holds(self):
        self.activate()
        self.history()
        self.history()
        self.wait_idle()
        sent = len(self.wire.sent)
        with self.state.transaction() as db:
            # Fixture state just before and just after the final send transaction.
            jobs = db.execute("SELECT * FROM ai_attempt WHERE kind='personal'").fetchall()
            for row, status in zip(jobs, ("sending", "reserved"), strict=True):
                db.execute(
                    "UPDATE ai_attempt SET state=?,amount=NULL,usage=NULL,request=NULL WHERE id=?",
                    (status, row["id"]),
                )
        self.ai = TeamAI(TeamState(self.store), transport=self.wire)
        totals = self.op("usage")["totals"]
        self.assertEqual(totals["pendingMicros"], BOUND)
        self.assertEqual(totals["reservedMicros"], 0)
        self.assertEqual(totals["countedMicros"], 0)
        self.assertEqual(totals["requests"], 1)
        self.assertEqual(len(self.wire.sent), sent)
        self.state.advance_restore()
        self.ai = TeamAI(self.state, transport=self.wire)
        self.assertEqual(self.op("usage")["totals"]["pendingMicros"], BOUND)
        self.assertTrue(all(not h["readable"] for h in self.op("history")["items"]))

    def test_authorization_deactivation_and_audit_fail_closed(self):
        self.activate()
        h = self.history()
        off = dict(self.a, ai=False)
        self.assertFalse(self.op("read", {"session": h["session"]}, off)["canContinue"])
        with self.assertRaises(AIError):
            self.start(off)
        with self.assertRaises(AIError):
            self.op("usage", p=dict(off, role="visitor"))
        sent = len(self.wire.sent)
        old_event = team_ai.event

        def audit_failure(conn, p, action, *args, **kwargs):
            if action == "模型请求预占":
                raise sqlite3.OperationalError("synthetic event write failure")
            return old_event(conn, p, action, *args, **kwargs)

        with patch.object(team_ai, "event", audit_failure):
            self.poll(self.start(), expected="failed")
        self.assertEqual(len(self.wire.sent), sent)
        self.assertFalse(self.op("preferences")["canUse"])
        self.assertEqual(self.op("usage")["totals"]["reservedMicros"], 0)
        self.assertEqual(self.op("history")["total"], 1)

    def test_catalog_failures_and_missing_prices(self):
        self.activate()
        candidate = self.candidate()
        count = len(self.wire.sent)
        for price in (
            None,
            {},
            dict(PRICE, inputLimit=0),
            dict(PRICE, validUntil=0),
            dict(PRICE, source=""),
            dict(PRICE, verified=False),
        ):
            with self.assertRaises(AIError):
                self.manage("test", **dict(candidate, price=price))
        self.assertEqual(len(self.wire.sent), count)
        self.wire.offline = True
        with self.assertRaises(AIError):
            self.candidate()
        self.assertTrue(self.op("preferences")["canUse"])
        with self.assertRaises(AIError):
            self.manage("test", **candidate)
        self.wire.offline = False
        self.wire.models.remove(GPT)
        self.candidate()
        self.assertFalse(self.op("preferences")["canUse"])
        self.assertNotIn(SECRET, compact(self.manage("state")))

    def test_once_does_not_end_or_contaminate_temporary_thread(self):
        self.activate()
        first = self.poll(self.start(LAB, question="TEMP_CHAIN"), LAB)
        session = first["session"]
        isolated = self.start(LAB, once=True, question="ONE_SHOT", session=session, version=1)
        self.assertIsNone(self.poll(isolated, LAB)["session"])
        self.assertNotIn("TEMP_CHAIN", compact(self.wire.sent[-1]))
        self.op("clear", {"job": isolated}, LAB)
        self.poll(self.start(LAB, session=session, version=1), LAB)
        self.assertIn("TEMP_CHAIN", compact(self.wire.sent[-1]))
        self.assertNotIn("ONE_SHOT", compact(self.wire.sent[-1]))
        self.assertNotIn(b"ONE_SHOT", self.state.path.read_bytes())
        self.assertNotIn(b"TEMP_CHAIN", self.state.path.read_bytes())

    def test_same_generation_after_retest_and_context_limit(self):
        self.activate()
        current = self.history()
        self.assertEqual(ai_provider.option("gpt-5-mini")["modes"], ("auto",))
        self.assertIn("low", ai_provider.option("gpt-5-mini", team=True)["modes"])
        for i in range(2, 41):
            result = self.poll(self.start(h=current, question=f"round {i}"))
            current["version"] = result["version"]
        h = self.op("read", {"session": current["session"]})
        self.assertEqual(h["rounds"], 40)
        self.assertFalse(h["canContinue"])
        with self.assertRaises(AIError):
            self.start(h=h)
        self.assertEqual(self.op("usage")["totals"]["requests"], 40)

    def test_final_admission_revocation_releases_only_unsent_attempt(self):
        self.activate(True)
        before = len(self.wire.sent)
        request = self.preview(self.form())

        def authorized():
            # Change authorization between reservation and dispatch on the fixture clock.
            with closing(self.state.connect()) as db:
                return not db.execute("SELECT 1 FROM ai_attempt WHERE state='reserved'").fetchone()

        job = self.op("start", request, authorized=authorized)["job"]
        self.poll(job, expected="failed")
        self.assertEqual(len(self.wire.sent), before)
        self.assertEqual(self.op("usage")["items"], [])
        with closing(self.state.connect()) as db:
            self.assertEqual(
                db.execute("SELECT count(*) FROM ai_attempt WHERE state='released'").fetchone()[0], 1
            )
        with self.assertRaises(AIError):
            self.op("scope", {"intent": dict(self.intent, owner="other", metrics=[123])})

    def test_tool_return_crosses_beijing_month_boundary(self):
        month_end = int(datetime(2030, 1, 31, 15, 59, 59, tzinfo=timezone.utc).timestamp())
        with patch.object(team_ai, "now", return_value=month_end) as clock:
            self.activate(True)
            self.limits(self.a["id"], BOUND)
            self.wire.wait = threading.Event()
            first = self.start()
            self.assertTrue(self.wire.entered.wait(5))
            clock.return_value += 1
            self.assertEqual(self.op("usage")["balance"]["monthMicros"], 0)
            self.wire.wait.set()
            self.poll(first)
            data = self.op("usage")
            self.assertEqual([item["day"] for item in data["items"]], ["2030-02-01", "2030-01-31"])
            self.assertEqual(data["balance"]["monthMicros"], BOUND - COST)
            self.assertEqual(data["totals"]["countedMicros"], 2 * COST)


if __name__ == "__main__":
    if sys.argv[1:] == ["--check-reopen"]:
        check_reopen()
    else:
        unittest.main(verbosity=2)
