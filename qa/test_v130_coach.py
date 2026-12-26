"""V1.3.0. Native transport contracts and the eight state regressions, offline.

Synthetic provider replies exercise integration and safeguards, not language quality.
"""

import copy
import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import ai_provider
import ai_scope
from ai_scope import AIError, compact
from scene_coach import SceneTurn, normalize_state
from scene_eval import TEMPLATES
from shared_store import SCENE_DEFAULTS


def observation(index, scene="doc", c=8, ttft=200, cards=32):
    _, i, o, prefix, _ = TEMPLATES[scene]
    return dict(id=f"R{index:02d}", batch="B1", model="SYNTHETIC", device="TEST", version="0",
                path="MA", phase="完整PD", deploy="PD混部", kind="fixed", cards=cards, input=i, output=o,
                g=1, prefix=prefix / 100, rate=0, n=c * 4, c=c, ttft90=ttft, tpot90=16, out=160,
                ttftGoal=5, tpotGoal=20, screen="通过初筛", secret="never-project-this")


def material(rows=None, summary=False):
    if rows is None:
        rows = [observation(1), observation(2, c=32, ttft=300),
                observation(3, "inline", 32), observation(4, "review", 24, 1869.4)]
    settings = dict(templates=TEMPLATES, limits=SCENE_DEFAULTS, limitRevision=0, adviceRevision=0)
    private = dict(settings, advice=[], limitVersionId="internal-only", adviceVersionId="internal-only")
    data = ai_scope._SceneMaterial(
        entry="scenarioSelection", view=dict(kind="scenarioSelection", summaryOnly=summary),
        records=[] if summary else rows, sceneSettings=settings if summary else private,
    )
    if summary:
        data.private = (rows, private)
    return data


def config(provider="gpt", tools=True):
    model, effort = ("gpt-6.2-sol", "xhigh") if provider == "gpt" else ("kimi-k3", "high")
    return dict(provider=provider, model=model, effort=effort, tools=tools, team=True, key="offline")


class Offline:
    """The provider may stream partial text on a tool hop. It must never reach the GUI."""

    def __init__(self, final, calls=()):
        self.final, self.calls, self.bodies = final, calls, []

    def __call__(self, provider, key, path, body, progress):
        self.bodies.append(copy.deepcopy(body))
        first = len(self.bodies) == 1
        calls = self.calls if first else []
        text = "unvalidated-hop" if calls else self.final
        if progress:
            progress(text)
        doc = dict(model=body["model"], usage=dict(input_tokens=10, output_tokens=11))
        if provider == "gpt":
            out = [dict(type="message", role="assistant", content=[dict(type="output_text", text=text)])]
            if calls:
                out.append(dict(type="reasoning", encrypted_content="opaque-reasoning"))
            for n, (name, args) in enumerate(calls):
                out.append(dict(type="function_call", name=name, arguments=compact(args), call_id=f"a{n}"))
            doc.update(status="completed", output=out)
        else:
            msg = dict(role="assistant", content=text, reasoning_content="opaque-reasoning")
            msg["tool_calls"] = [
                dict(id=f"a{n}", type="function", function=dict(name=name, arguments=compact(args)))
                for n, (name, args) in enumerate(calls)
            ]
            doc.update(choices=[dict(message=msg, finish_reason="tool_calls" if calls else "stop")])
        return doc, "offline-req"


def run_turn(question, state, history=(), *, answer="先核对所选工况。", scope=None, calls=(), **extra):
    transport = Offline(compact(dict(answer=answer, state=state, **extra)), calls)
    return ai_provider.run_model(config(), question, material() if scope is None else scope, history,
                                 transport=transport)


class CoachTests(unittest.TestCase):
    def test_native_parallel_tools_receipts_and_stream(self):
        for provider in ("gpt", "kimi"):
            with self.subTest(provider=provider):
                state = dict(scenes=["doc"], c=8)
                calls = [
                    ("lab_evaluate", dict(state=dict(state, c=32))),
                    ("lab_slice", dict(where=dict(c=8), metrics=["ttft90"], group="cards")),
                    ("lab_delta", dict(ids=["R01", "R02"], metrics=["ttft90"])),
                    ("lab_chart", dict(ids=["R01", "R02"], kind="bar", x="c", y="ttft90", title="首字")),
                ]
                answer = "R01 与 R02 工况不同。[[chart:1]]"
                transport = Offline(compact(dict(answer=answer, state=state)), calls)
                progress, receipts = [], []
                result = ai_provider.run_model(config(provider), "找反例。", material(), transport=transport,
                                              emit=progress.append, evidence=receipts)
                self.assertEqual(result["answer"], answer)
                self.assertEqual(result["scene"]["state"]["c"], 8)
                self.assertFalse(any(progress))
                self.assertEqual(len(result["charts"]), 1)
                self.assertEqual(len(result["tools"]), 4)
                self.assertEqual([r["status"] for r in receipts], ["received", "received"])
                self.assertEqual([r["inputTokens"] for r in receipts], [10, 10])
                first, second = transport.bodies
                self.assertNotIn("SYNTHETIC", compact(first))
                self.assertNotIn("never-project-this", compact(second))
                self.assertNotIn("internal-only", compact(second))
                self.assertIn("opaque-reasoning", compact(second))
                self.assertIn("SYNTHETIC", compact(second))
                self.assertTrue(first["stream"])
                if provider == "gpt":
                    self.assertFalse(first["store"])
                    self.assertEqual(first["reasoning"]["effort"], "xhigh")
                    self.assertEqual(first["text"]["format"]["type"], "json_object")
                    self.assertEqual(first["service_tier"], "default")
                    self.assertEqual(second["input"][-1]["type"], "function_call_output")
                else:
                    self.assertEqual(first["reasoning_effort"], "high")
                    self.assertEqual(second["messages"][-1]["role"], "tool")

    def test_free_guidance_and_direct_mode(self):
        question = "一早有人查条款，我也不知道填什么。"
        prompt = "忙时有多少人的问题还没答完？"
        first = run_turn(question, {}, answer=prompt, scope=material([]))
        self.assertEqual(first["answer"], prompt)
        self.assertFalse(first["tools"])
        previous = run_turn("就看长文档。", dict(scenes=["doc"], c=8))
        transport = Offline(compact(dict(answer="请找运维取一条脱敏请求。", state={})))
        result = ai_provider.run_model(config(tools=False), "还是不知道。", material(), [dict(
            previous, question="就看长文档。")], transport=transport)
        self.assertNotIn("tools", transport.bodies[0])
        self.assertIn("previousResult", compact(transport.bodies[0]))
        self.assertEqual(result["scene"]["state"]["scenes"], ["doc"])
        self.assertEqual(result["scene"]["state"]["c"], 8)

    def test_summary_isolation(self):
        state = dict(scenes=["doc"], c=8)
        transport = Offline(compact(dict(answer="已有初筛。", state=state)), [("lab_evaluate", dict(state=state))])
        scope = material(summary=True)
        result = ai_provider.run_model(config(), "看看覆盖。", scope, transport=transport)
        self.assertEqual([t["name"] for t in transport.bodies[0]["tools"]], ["lab_evaluate"])
        for token in ("SYNTHETIC", "R01", "internal-only", "never-project-this"):
            self.assertNotIn(token, compact([result, transport.bodies]))
        for name, args in (("lab_slice", {}), ("lab_chart", {}), ("lab_evaluate", {"state": {"config": "R01"}})):
            bad = Offline("", [(name, args)])
            with self.assertRaises(AIError):
                ai_provider.run_model(config(), "查详情。", scope, transport=bad)
            self.assertEqual(len(bad.bodies), 1)
        with self.assertRaises(AIError):
            run_turn("请给证据。", state, scope=scope, answer="R01 通过。")

    def test_page_empty_delta_and_bounded_evidence(self):
        turn = SceneTurn(material([observation(i, c=i) for i in range(1, 510)]), [])
        empty = turn.invoke("lab_slice", dict(where=dict(c=700), metrics=["ttft90"]), [])
        self.assertEqual((empty["total"], empty["stats"], empty["records"]), (0, {}, []))
        page = turn.invoke("lab_slice", dict(group="cards", offset=12, metrics=["ttft90"]), [])
        self.assertEqual((page["total"], page["records"][0]["id"], page["partial"]), (509, "R13", True))
        self.assertEqual(len(page["records"]), 12)
        delta = turn.invoke("lab_delta", dict(ids=["R01", "R02"], metrics=["c"]), [])
        self.assertEqual(delta["delta"]["c"]["delta"], 1)
        self.assertEqual(delta["differences"]["c"], [1, 2])
        with self.assertRaises(AIError):
            turn.invoke("lab_chart", dict(ids=[], x="c", y="ttft90", kind="bar", title="测试"), [])
        with self.assertRaises(AIError):
            turn.invoke("lab_slice", dict(where=dict(secret="never-project-this")), [])
        with self.assertRaises(AIError):
            turn.invoke("lab_delta", dict(ids=["R01", "R999"], metrics=["c"]), [])

    def test_invalid_payload_and_missing_evidence_fail_closed(self):
        for invalid in ("{", "{}", "[]", compact(dict(answer="失败", state={"c": True})),
                        compact(dict(answer="R02 通过。", state={})),
                        compact(dict(answer="[[chart:1]]", state={})),
                        compact(dict(answer="缺少引用", state={"config": "R987"}))):
            transport = Offline(invalid)
            with self.assertRaises(AIError):
                ai_provider.run_model(config(), "怎么选？", material(), transport=transport)
            self.assertEqual(len(transport.bodies), 1)
        with self.assertRaises(AIError):
            normalize_state({"cards": -1})
        transport = Offline("", [("lab_evaluate", dict(state={}))] * 49)
        with self.assertRaises(AIError):
            ai_provider.run_model(config(), "怎么选？", material(), transport=transport)
        self.assertEqual(len(transport.bodies), 1)

    def test_p01_p02_budget_stop_and_concurrent_shares(self):
        state = dict(scenes=["doc"], goal="select", users=500, people="online", total_s=3, shares=[5, 30])
        q = "500 人在线，整段 3 秒答完。5% 和 30% 都算一下。"
        first = run_turn(q, state)
        rows = first["scene"]["result"]["rows"]
        self.assertEqual(len(rows), 2)
        for c, row in zip((25, 150), rows):
            self.assertIn(f"{c} 并发", row["target"])
            self.assertIn("整段", row["target"])
            self.assertIsNone(row["passed"])
        second = run_turn("别再问了，最多 16 卡。", dict(cards=16, stopped=True),
                          [dict(first, question=q)], suggestions=["再问问"])
        self.assertEqual(second["scene"]["state"], dict(state, cards=16, stopped=True))
        self.assertFalse(second["scene"]["suggestions"])
        self.assertEqual(second["scene"]["changes"][0]["turn"], 2)

    def test_claims_and_qualified_quotes(self):
        state = dict(model="SYNTHETIC", scenes=["doc"], cards=32, c=8, f=2, swap="no")
        calls = [("lab_evaluate", dict(state=state))]
        for claim in ("R01（24 卡）达标。", "**R01** 首字 P90 为 5 秒。", "单项初筛 2/2 通过。"):
            with self.assertRaises(AIError):
                run_turn("给我一句结论。", state, calls=calls, answer=claim)
        first = run_turn("核对一下。", state, calls=calls, answer="R01 首字 P90 为 0.2 秒。")
        history = [dict(first, question="核对一下。")]
        wrong = run_turn("之前提过可以换模型，但昨天否决了。", dict(state, swap="yes", f=5),
                         history, swap_quote="可以换模型")
        self.assertEqual(wrong["scene"]["state"]["swap"], "no")
        self.assertEqual(wrong["scene"]["state"]["f"], 2)
        changed = run_turn("我同意换模型。首字改为 5 秒。", dict(state, swap="yes", f=5),
                           history, swap_quote="我同意换模型", clear_quotes={"f": "首字改为 5 秒"})
        self.assertEqual(changed["scene"]["state"]["swap"], "yes")
        self.assertEqual(changed["scene"]["state"]["f"], 5)
        cleared = run_turn("去掉卡数限制。", {}, history, clear_quotes={"cards": "去掉卡数限制"})
        self.assertNotIn("cards", cleared["scene"]["state"])

    def test_effective_limits_survive_an_unapproved_override(self):
        for summary in (True, False):
            scope = material(summary=summary)
            state = dict(scenes=["review"], c=24, f=1, t=22)
            first = run_turn("首字一秒，逐字22毫秒。", state, scope=scope)
            history = [dict(first, question="首字一秒，逐字22毫秒。")]
            draft = dict(state, per={"review": {"f": 2, "t": 50}})
            follow = run_turn("保持条件不变。", draft, history, scope=scope,
                              clear_quotes={"per.review.f": "保持条件不变"})
            self.assertFalse(follow["scene"]["result"]["rows"][0]["passed"])
            self.assertEqual(follow["scene"]["state"]["f"], 1)
            self.assertNotIn("per", follow["scene"]["state"])
            self.assertIn("沿用原限制", follow["answer"])
            approved = run_turn("评审首字改为2秒。", dict(state, per={"review": {"f": 2}}),
                                history, scope=scope, clear_quotes={"per.review.f": "评审首字改为2秒"})
            self.assertTrue(approved["scene"]["result"]["rows"][0]["passed"])
            self.assertEqual(approved["scene"]["state"]["f"], 1)
            total = dict(state, total_s=3)
            prior = [dict(first, question="整段三秒", scene={"state": total})]
            trial = run_turn("只解释一下。", dict(total, per={"review": {"total_s": 8, "t": 18}}),
                             prior, scope=scope)
            self.assertEqual(trial["scene"]["state"]["per"]["review"], {"t": 18})
            self.assertIn("整段 ≤ 3 s", trial["scene"]["result"]["rows"][0]["target"])

    def test_trial_coverage_is_bound_to_the_correct_target(self):
        state = dict(scenes=["review"], c=24, f=1, t=22)
        calls = [("lab_evaluate", {"state": dict(state, f=2)}), ("lab_evaluate", {"state": state})]
        for summary in (True, False):
            scope = material(summary=summary)
            wrong = run_turn("只比较假设。", state, calls=calls, scope=scope,
                             answer="当前目标单项初筛 1/1 通过。", suggestions=["确认通过"])
            self.assertNotIn("1/1", wrong["answer"])
            self.assertIn(wrong["scene"]["result"]["summary"], wrong["answer"])
            self.assertFalse(wrong["scene"]["suggestions"])
            self.assertFalse(wrong["scene"]["result"]["rows"][0]["passed"])
            for claim in ("试算2：初筛 1/1", "试算1：当前目标 1/1 通过。"):
                with self.assertRaises(AIError):
                    run_turn("只比较假设。", state, calls=calls, scope=scope, answer=claim)
            ok = run_turn("对照原条件。", state, calls=calls, scope=scope,
                          answer="试算1：单项初筛 1/1 通过。\n当前目标初筛 0/1 通过。")
            self.assertFalse(ok["scene"]["result"]["rows"][0]["passed"])

    def test_a_verbatim_refusal_is_never_permission_to_swap(self):
        state = dict(scenes=["review"], model="SYNTHETIC", swap="no")
        first = run_turn("不能换模型。", state)
        history = [dict(first, question="不能换模型。")]
        for text in ("我不同意更换模型。", "同事同意换模型。", "允许换模型吗？", "仅实验允许换模型。",
                     "我同意换模型。仅限实验。", "上周可以换模型，后来否决了。"):
            bad = run_turn(text, dict(state, swap="yes"), history, swap_quote=text.split("。")[0])
            self.assertEqual(bad["scene"]["state"]["swap"], "no", text)
        grant = run_turn("我同意更换模型。", dict(state, swap="yes"), history, swap_quote="我同意更换模型。")
        self.assertEqual(grant["scene"]["state"]["swap"], "yes")
        revoked = run_turn("我不同意更换模型。", {}, [dict(grant, question="我同意更换模型。")])
        self.assertEqual(revoked["scene"]["state"]["swap"], "no")

    def test_switch_entry_and_cancel_before_tool_continuation(self):
        state = dict(scenes=["inline", "review"], cards=24, mode="mixed", t=22, goal="coverage")
        prior = run_turn("看两项覆盖", state)
        fresh = run_turn("先放下研发，看长文档。", dict(scenes=["doc"], goal="select"),
                         [dict(prior, question="看两项覆盖")])
        self.assertEqual(fresh["scene"]["state"], dict(scenes=["doc"], cards=24, goal="select"))
        transport = Offline("", [("lab_evaluate", dict(state=state))])
        checks = []

        def revoked():
            checks.append(1)
            if len(checks) >= 3:
                raise AIError("授权已撤销。", 409)

        receipts = []
        with self.assertRaises(AIError):
            ai_provider.run_model(config(), "查实测", material(), transport=transport,
                                  check=revoked, evidence=receipts)
        self.assertEqual(len(transport.bodies), 1)
        self.assertEqual(receipts[0]["status"], "received")

    def test_p03_p04_p05_selection_timing_and_per_scene_thresholds(self):
        state = dict(scenes=["review", "inline"], goal="coverage", cards=32, t=22,
                     per=dict(inline=dict(f=2), review=dict(f=1)),
                     weights=dict(inline=80, review=20), mode="mixed", rate=10, minutes=15)
        q = "只开补全和评审，前者首字 2 秒，后者 1 秒。逐字都 22 毫秒。混跑 80/20。"
        first = run_turn(q, state)
        rows = {row["scene"]: row for row in first["scene"]["result"]["rows"]}
        self.assertEqual(set(rows), {"inline", "review"})
        self.assertTrue(rows["inline"]["passed"])
        self.assertIs(rows["review"]["passed"], False)
        self.assertIn("869.4", rows["review"]["reason"])
        changed = dict(state, mode="separate", per=dict(inline=dict(window="白天"), review=dict(window="夜里")))
        second = run_turn("不混跑了，白天补全夜里评审。", changed, [dict(first, question=q)])
        current = second["scene"]["state"]
        self.assertFalse({"weights", "rate", "minutes"} & current.keys())
        self.assertEqual(current["per"]["review"], dict(f=1, window="夜里"))
        self.assertEqual(current["per"]["inline"], dict(f=2, window="白天"))

    def test_p06_p07_p08_revision_permission_and_purpose(self):
        original = dict(scenes=["doc"], original_cards=32, model="SYNTHETIC", c=32, n=128)
        first = run_turn("原来 32 卡、32 并发。", original)
        q = "现在 8 并发，不能换模型，只验 24 卡。"
        second = run_turn(q, dict(c=8, cards=24, swap="no", goal="fit"),
                          [dict(first, question="原来 32 卡、32 并发。")], goal_quote="只验 24 卡")
        state = second["scene"]["state"]
        self.assertNotIn("n", state)
        self.assertEqual((state["c"], state["goal"], state["swap"]), (8, "fit", "no"))
        self.assertIsNone(second["scene"]["result"]["rows"][0]["passed"])
        third = run_turn("上周说可以换模型，但昨天否决了。", dict(state, swap="yes"),
                         [dict(second, question=q)], swap_quote="我准许更换")
        self.assertEqual(third["scene"]["state"]["swap"], "no")
        trial = run_turn("仅允许实验。", dict(state, swap="test_only"))
        self.assertEqual(trial["scene"]["state"]["swap"], "test_only")
        final = run_turn("还不确定，最多一轮。", dict(state, goal="compare", once=True),
                         [dict(second, question=q)], answer="你已经确认对照。")
        self.assertEqual(final["scene"]["state"]["goal"], "unknown")
        self.assertTrue(final["scene"]["state"]["once"])
        self.assertNotIn("已经确认", final["answer"])


if __name__ == "__main__":
    unittest.main()
