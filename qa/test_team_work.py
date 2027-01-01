"""V1.2.1. Temporary, synthetic local workspaces only. No provider and no live service."""

import json
import sqlite3
import sys
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from config_catalog import SEED, item_index
from shared_store import (
    ForbiddenChange,
    InvalidWorkspace,
    WorkspaceStore,
    compatible_frozen,
    config_fingerprint,
    empty_workspace,
)
from team_state import Problem, TeamState, event
from team_work import Work, parse_import


def principal(login, role="engineer", **settings):
    prefix = "admin:" if role == "admin" else "member:"
    return {
        "id": prefix + login,
        "name": "同名测试",
        "login": login,
        "role": role,
        "ai": False,
        "export": False,
        "epoch": 1,
        "session": uuid4().hex,
        "control": False,
        "verified": True,
        "request_id": uuid4().hex,
        **settings,
    }


def design(name="合成用例", route="MA_SERVICE", concurrency=32):
    catalog = item_index(SEED)
    profile = {
        "mode": "fixed",
        "cards": 16,
        "pcards": 8,
        "dcards": 8,
        "p": 1,
        "d": 1,
        "context": 1048576,
        "prefixContract": "prefix_ratio_v1",
    }
    columns = {}
    for key, value in SEED["defaults"].items():
        row = catalog[value]
        columns[key] = {
            k: row[k] for k in ("id", "value", "label", "behavior") if k in row
        }
        columns[key]["kind"] = "catalog"
        profile[key] = row.get("behavior", row["value"])
    case = {
        "name": "PL_C03_001",
        "case_id": "C03",
        "phase": "完整PD",
        "input_len": 16384,
        "output_len": 1024,
        "prefix_ratio": 0.3,
        "prefix_num": 1,
        "prefix_test": True,
        "enable_think": False,
        "dataset_type": "prefix_cache",
        "data_num": 128,
        "concurrency": concurrency,
        "request_rate": 0,
        "dp": 1,
        "repeat": 2,
        "seed": 0,
        "ttft": 5,
        "tpot": 20,
        "ref_ttft": 5,
        "ref_tpot": 20,
    }
    return {
        "name": name,
        "route": route,
        "profile": profile,
        "rows": [case],
        "standard": "Unified",
        "standardVersion": "V0.4",
        "binding": {"catalogRevision": 0, "fields": columns},
    }


class TeamWork(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.store = WorkspaceStore(Path(tmp.name) / "work.sqlite")
        self.team = TeamState(self.store, create=True)
        self.work = Work(self.team)
        self.a, self.b = principal("a"), principal("b")
        self.viewer = principal("v", "analyst")
        self.admin = principal("admin", "admin", control=True)

    @property
    def rev(self):
        return self.store.get()["revision"]

    def post(self, p, op, **data):
        return self.work.handle(
            p, op, {"revision": self.rev, "requestId": uuid4().hex, **data}
        )

    def create(self):
        return self.post(self.a, "suites/create", suites=[design()])["suiteIds"][0]

    def import_data(self, sid, execution="trial-1"):
        view = self.work.read(self.a)
        suite = next(s for s in view["workspace"]["suites"] if s["id"] == sid)
        fp = view["workFingerprints"][sid]
        raw = {
            "Case ID": "C03",
            "测试套ID": sid,
            "运行名称": "PL_C03_001",
            "Run ID": execution,
            "配置版本": suite["version"],
            "配置指纹": fp,
            "TTFT P90(ms)": 4500,
            "TPOT P90(ms)": 18,
            "输入吞吐(tps)": 512,
            "QPS(req/s)": 3,
        }
        return {
            "suiteId": sid,
            "version": suite["version"],
            "fingerprint": fp,
            "kind": "fixed",
            "file": "藏在原文件里的哨兵.csv",
            "rows": [raw],
        }

    def ingest(self, sid, execution="trial-1"):
        data = self.import_data(sid, execution)
        preview = self.post(self.a, "imports/preview", **data)
        return self.post(self.a, "imports/commit", ticket=preview["ticket"], **data)

    def audit(self, p=None, **filters):
        return self.work.handle(
            p or self.admin, "audit/mine" if p else "audit/list", filters
        )["rows"]

    def test_named_old_store_and_stale_write_protection(self):
        other = WorkspaceStore(self.store.path)
        for args in (
            {"admin": True},
            {"admin": True, "seed": True},
            {"admin": True, "restore": True},
            {"publisher": True},
            {},
        ):
            with self.assertRaises(ForbiddenChange):
                other.save(0, empty_workspace(), **args)
        with (
            closing(sqlite3.connect(other.path)) as stale,
            self.assertRaises(sqlite3.Error),
        ):
            stale.execute("UPDATE workspace_meta SET revision=4")
        self.assertEqual(self.rev, 0)
        self.assertEqual(Work(self.team).read(self.a)["revision"], 0)

    def test_pd_revise_copy_and_import(self):
        def sample(name, mixed=False):
            data = design(name)
            data["profile"].update(cards=32, p=3, d=1, pcards=24, dcards=8)
            if mixed:
                row = next(r for r in SEED["items"] if r.get("behavior") == "PD混部")
                data["binding"]["fields"]["deploy"] = {
                    **{k: row[k] for k in ("id", "value", "label", "behavior")},
                    "kind": "catalog",
                }
                data["profile"].update(deploy="PD混部", p=None, d=None, pcards=None, dcards=None)
            return data

        sid = self.post(self.a, "suites/create", suites=[sample("分离")])["suiteIds"][0]
        prior = self.work.read(self.a)
        frozen = deepcopy(prior["workspace"]["suites"][0]["profile"])
        old_fp = prior["workFingerprints"][sid]
        data = sample("混部", True)
        self.post(self.a, "suites/revise", suites=[dict(data, suiteId=sid, version="1.0")], reason="混部")
        updated = self.work.read(self.a)
        suite = updated["workspace"]["suites"][0]
        self.assertNotEqual(updated["workFingerprints"][sid], old_fp)
        self.assertEqual(suite["revisions"][0]["snapshot"]["profile"], frozen)
        self.assertEqual(suite["version"], "1.1")
        self.assertTrue(all(suite["profile"][key] is None for key in ("pcards", "dcards", "p", "d")))
        self.ingest(sid)
        result = self.store.get()["workspace"]["results"][0]
        self.assertEqual(result["values"]["input_tps_per_card"], 16)
        copy = sample("异卡副本")
        copy["profile"].update(p=2, d=1, pcards=16, dcards=16)
        self.post(self.a, "suites/copy", sourceId=sid, sourceVersion="1.1", suites=[copy])
        state = self.store.get()["workspace"]
        self.assertEqual(state["suites"][1]["profile"]["pcards"], 16)
        self.assertEqual(state["suites"][0]["revisions"][0]["snapshot"]["profile"], frozen)

    def test_pd_invalid_submissions_are_atomic(self):
        for changes in ({"p": 0}, {"d": 1.5}, {"p": True}, {"p": 3}, {"d": 3},
                        {"cards": 17}, {"pcards": -1, "dcards": 17},
                        {"deploy": "PD混部"}, {"pdMode": "equal"}):
            item = design()
            item["profile"].update(changes)
            with self.subTest(changes=changes), self.assertRaises((Problem, InvalidWorkspace)):
                self.post(self.a, "suites/create", suites=[item])
            self.assertEqual(self.rev, 0)

    def test_create_copy_and_replay(self):
        data = {"suites": [design()], "revision": 0, "requestId": uuid4().hex}
        first = self.post(self.a, "suites/create", **data)
        sid = first["suiteIds"][0]
        self.assertEqual(first, self.post(self.a, "suites/create", **data))
        with self.assertRaises(Problem):
            self.post(self.a, "suites/create", **{**data, "suites": [design("异载荷")]})
        with self.assertRaises((Problem, InvalidWorkspace)):
            self.post(self.a, "suites/create", suites=[design()])
        self.ingest(sid)
        new = self.post(
            self.b,
            "suites/copy",
            sourceId=sid,
            sourceVersion="1.0",
            suites=[design("副本")],
        )["suiteIds"][0]
        self.assertFalse(
            any(r["suiteId"] == new for r in self.store.get()["workspace"]["results"])
        )
        # R2 3-P1-2. Both lookups resolve the same copy event without widening the actor scope.
        by_source = self.audit(self.b, object=sid)
        by_new = self.audit(self.b, object=new)
        self.assertEqual(by_source, by_new)
        self.assertEqual(by_source[0]["detail"], "复制方向 · " + sid + " → " + new)
        self.assertFalse(self.audit(self.a, object=new))

    def test_revise_and_linked_guard(self):
        sid = self.create()
        new = dict(**design(concurrency=64), suiteId=sid, version="1.0")
        for changes in (
            {"route": "ASCEND_NATIVE"},
            {"version": "1.1"},
            {"published": True},
            {"revisions": []},
        ):
            with self.assertRaises(Problem):
                self.post(
                    self.b, "suites/revise", suites=[{**new, **changes}], reason="变更"
                )
        self.post(self.b, "suites/revise", suites=[new], reason="改并发")
        view = self.work.read(self.a)
        suite = view["workspace"]["suites"][0]
        self.assertEqual(suite["version"], "1.1")
        self.assertEqual(
            suite["revisions"][0]["snapshot"]["rows"][0]["concurrency"], 32
        )
        self.assertEqual(suite["rows"][0]["concurrency"], 64)
        self.assertEqual(view["workActors"][sid]["create"]["login"], "a")
        self.assertEqual(view["workActors"][sid]["revise1.1"]["login"], "b")
        snapshot = self._export(
            self.a, kind="suite.revision", suiteId=sid, version="1.1", fromVersion="1.0"
        )
        self.assertEqual(snapshot["suite"]["rows"][0]["concurrency"], 32)
        self.assertIn("32 → 64", self.audit(self.b, object=sid)[0]["detail"])
        self.ingest(sid)
        with self.assertRaises(Problem):
            self.post(
                self.a,
                "suites/revise",
                suites=[dict(**design(), suiteId=sid, version="1.1")],
                reason="已锁",
            )
        self.post(self.b, "suites/note", suiteId=sid, version="1.1", remark="备注哨兵")
        self.assertNotIn("备注哨兵", json.dumps(self.audit(), ensure_ascii=False))
        self.assertEqual(
            view["workFingerprints"], self.work.read(self.a)["workFingerprints"]
        )

    def test_note_delta_receipt_and_private_validator(self):
        sid = self.create()
        self.ingest(sid)
        view, old_tag = self.work.member_light(self.a, "")
        initial = view["workspace"]["suites"][0]
        data = dict(suiteId=sid, version=initial["version"], revision=view["revision"],
                    requestId=uuid4().hex, remark="限定字段", syncNote=True)
        writes = []
        write = self.store.write

        def counted(c, *args):
            count = c.total_changes
            write(c, *args)
            writes.append(c.total_changes - count)

        with patch.object(self.store, "write", counted), patch.object(
                self.store, "read", wraps=self.store.read) as read:
            result = self.work.handle(self.a, "suites/note", data)
            self.assertEqual(read.call_count, 1)
            self.assertEqual(writes, [2])
        updated, new_tag = self.work.member_light(self.a, old_tag)
        self.assertEqual(updated["revision"], view["revision"] + 1)
        self.assertNotEqual(old_tag, new_tag)
        stamp = updated["workspace"]["suites"][0]["remarkUpdatedAt"]
        self.assertEqual(result["noteSync"], {
            "before": old_tag, "after": new_tag, "id": sid,
            "version": initial["version"], "remarkUpdatedAt": stamp})
        self.assertEqual(updated["workspace"]["suites"][0],
                         dict(initial, remark=data["remark"], remarkUpdatedAt=stamp))
        self.assertEqual(self.work.member_light(self.a, new_tag), (None, new_tag))
        replay = self.work.handle(self.a, "suites/note", data)
        self.assertEqual(replay, {"revision": updated["revision"]})
        with closing(self.store.connect()) as c:
            row = c.execute("SELECT result FROM work_receipts WHERE request=?",
                            (data["requestId"],)).fetchone()
            self.assertEqual(json.loads(row[0]), replay)
        with self.assertRaises(Problem):
            self.work.handle(self.a, "suites/note", {k: v for k, v in data.items() if k != "syncNote"})
        for invalid in (False, 1, None, "true"):
            with self.assertRaises(Problem):
                self.post(self.a, "suites/note", suiteId=sid, version=initial["version"],
                          remark="bad", syncNote=invalid)
        self.assertEqual(self.rev, updated["revision"])

    def test_note_sync_falls_back_on_other_changes_and_legacy_client(self):
        sid = self.create()
        data = dict(suiteId=sid, version="1.0")
        with patch.object(self.work, "_member_tag", side_effect=AssertionError):
            result = self.post(self.a, "suites/note", **data, remark="旧版")
            self.assertNotIn("noteSync", result)
        write = self.store.write

        def metadata_change(c, revision, state, previous):
            state["seq"] += 1
            write(c, revision, state, previous)

        with patch.object(self.store, "write", metadata_change):
            result = self.post(self.a, "suites/note", **data, remark="另有变更", syncNote=True)
            self.assertNotIn("noteSync", result)

    def test_import_fingerprint_is_server_derived_and_scoped_to_one_pass(self):
        sid = self.create()
        revised = dict(design(concurrency=64), suiteId=sid, version="1.0")
        self.post(self.a, "suites/revise", suites=[revised], reason="改并发")
        data = self.import_data(sid)
        raw = data["rows"][0]
        data["rows"] = [{**raw, "Run ID": f"batch-{i}"} for i in range(60)]
        before = self.store.get()
        forged = {**data, "fingerprint": "fake", "rows": [{**raw, "配置指纹": "fake"}]}
        with self.assertRaises(Problem) as rejected:
            self.post(self.a, "imports/preview", **forged)
        self.assertEqual(rejected.exception.status, 409)
        for change in ({"配置版本": "1.0"}, {"配置指纹": ""}, {"config_fingerprint": "wrong"}):
            bad = deepcopy(data)
            bad["rows"][-1].update(change)
            with self.subTest(change=change), self.assertRaisesRegex(Problem, "第 60 行.*指纹"):
                self.post(self.a, "imports/preview", **bad)
        self.assertEqual(before, self.store.get())

        # One compatible fingerprint per pass, plus two independent checks
        # in check_editor_imports. Commit checks again before persistence.
        with patch("shared_store.config_fingerprint", wraps=config_fingerprint) as fp:
            ticket = self.post(self.a, "imports/preview", **data)["ticket"]
            self.assertEqual(fp.call_count, 3)
            fp.reset_mock()
            receipt = self.post(self.a, "imports/commit", **data, ticket=ticket)
            self.assertEqual(fp.call_count, 5)
        self.assertEqual(receipt["count"], 60)
        runs = self.store.get()["workspace"]["results"]
        self.assertEqual([r["raw"] for r in runs], data["rows"])
        self.assertEqual({r["configFingerprint"] for r in runs}, {data["fingerprint"]})

    def test_import_match_preserves_ambiguity_and_existing_order(self):
        data = self.import_data(self.create())
        before = self.store.get()["workspace"]
        suite = before["suites"][0]
        row = suite["rows"][0]
        # Historical suites may repeat either identifier. Keep every match.
        suite["rows"].extend([dict(row, name="second"), dict(row, case_id="C11")])

        def parse(*pairs):
            fp = config_fingerprint(compatible_frozen(suite))
            rows = [
                {**data["rows"][0], "运行名称": name, "Case ID": case, "Run ID": f"r{i}",
                 "配置指纹": fp, "基线来源说明": "测试来源"}
                for i, (name, case) in enumerate(pairs)
            ]
            request = dict(data, rows=rows, fingerprint=fp)
            return parse_import(before, deepcopy(before), request, None)[1]

        first = row["name"]
        pairs = [(first, "C03"), (first, "C11"), ("second", ""), ("", "C11")]
        runs = parse(*pairs)
        self.assertEqual([(r["name"], r["caseId"]) for r in runs],
                         [*pairs[:2], ("second", "C03"), (first, "C11")])
        for pair in [(first, ""), ("", "C03"), ("second", "C11"), ("", "")]:
            with self.subTest(pair=pair), self.assertRaisesRegex(Problem, "第 2 行.*准确编号"):
                parse(pairs[0], pair)

        # Only existing baselines without a name may collapse equivalent levels.
        suite["profile"]["mode"] = "slo"
        data["kind"] = "existing"
        self.assertEqual(parse(("", "C03"))[0]["baselineBinding"]["linkedExecutionName"], "second")
        suite["rows"][1]["input_len"] += 1
        with self.assertRaisesRegex(Problem, "准确编号"):
            parse(("", "C03"))

    def test_import_guard_and_ticket(self):
        sid = self.create()
        data = self.import_data(sid)
        for change in (
            {"Case ID": "bad"},
            {"配置指纹": "fake"},
            {"配置版本": "0.8"},
            {"qps": -1},
            {"发布状态": "已发布", "导出类型": "LAB完整测试结果"},
            {"published": True},
        ):
            bad = deepcopy(data)
            bad["rows"][0].update(change)
            with self.assertRaises((Problem, InvalidWorkspace)):
                self.post(self.a, "imports/preview", **bad)
        with self.assertRaises(Problem):
            self.post(self.a, "imports/preview", **{**data, "rows": data["rows"] * 2})
        ticket = self.post(self.a, "imports/preview", **data)["ticket"]
        for who, change in (
            (self.b, {}),
            (self.a, {"rows": [{**data["rows"][0], "Run ID": "other"}]}),
            (self.a, {"published": True}),
            ({**self.a, "session": "other"}, {}),
        ):
            with self.assertRaises(Problem):
                self.post(who, "imports/commit", **{**data, **change}, ticket=ticket)
        with (
            patch("team_work.time.time", return_value=time.time() + 605),
            self.assertRaises(Problem),
        ):
            self.post(self.a, "imports/commit", **data, ticket=ticket)
        self.assertEqual(self.rev, 1)
        args = dict(**data, ticket=ticket, requestId=uuid4().hex, revision=1)
        first = self.post(self.a, "imports/commit", **args)
        self.assertEqual(first, self.post(self.a, "imports/commit", **args))
        with self.assertRaises(Problem):
            self.post(self.a, "imports/preview", **data)
        self.ingest(sid, "trial-2")
        result = self.work.read(self.viewer)["workspace"]
        self.assertEqual(len(result["results"]), 2)
        self.assertNotIn("藏在原文件", json.dumps(result, ensure_ascii=False))
        self.assertEqual(result["results"][0]["values"]["input_tps_per_card"], 32)

    def test_review_issue_1_and_publication(self):
        sid = self.create()
        receipt = self.ingest(sid)
        rid, batch = receipt["runIds"][0], receipt["batchId"]
        command = {
            "action": "commit",
            "operation": "publish",
            "revision": self.rev,
            "requestId": uuid4().hex,
            "runIds": [rid],
            "choices": [{"runId": rid, "expectedReleaseId": None}],
        }
        # R2 3-P1-1. A readable object is linked even if the caller cannot govern it.
        with self.assertRaises(Problem):
            self.work.govern(self.a, "baseline", command, lambda: None, verified=False)
        denied = [
            self.audit(self.a, object=x, outcome="拒绝") for x in (sid, rid, batch)
        ]
        self.assertEqual(denied[0], denied[1])
        self.assertEqual(denied[1], denied[2])
        self.assertEqual(len(denied[0]), 1)
        with self.assertRaises(Problem):
            self.work.govern(
                self.admin, "baseline", command, lambda: None, verified=False
            )
        with self.assertRaises(Problem):
            self.work.govern(
                self.b,
                "baseline",
                {"runIds": ["UNKNOWN-ID"]},
                lambda: None,
                verified=False,
            )
        self.assertNotIn("UNKNOWN-ID", json.dumps(self.audit()))
        self.work.govern(
            self.admin,
            "baseline",
            command,
            lambda: self.store.baseline(command, admin=True),
        )
        self.assertIn(
            "发布基线", [r["action"] for r in self.audit(object=batch, outcome="成功")]
        )
        self.assertEqual(len(self.audit(object=batch, outcome="拒绝")), 2)
        with self.assertRaises(Problem):
            self.post(self.admin, "govern/delete-run", ids=[rid], reason="撤销前拒绝")
        self._export(
            {**self.viewer, "export": True}, kind="baseline.selection", ids=[rid]
        )

    def _export(self, who, **scope):
        ticket = self.post(who, "exports/preview", **scope)["ticket"]
        result = self.post(who, "exports/issue", ticket=ticket, **scope)
        with self.assertRaises(Problem):
            self.post(who, "exports/issue", ticket=ticket, **scope)
        return result

    def test_roles_and_summary(self):
        sid = self.create()
        rid = self.ingest(sid)["runIds"][0]
        scoped = {"suiteId": sid, "version": "1.0"}
        for kind in ("draft.conf", "draft.conf.errors"):
            revision = self.rev
            self.assertEqual(self._export(self.a, kind=kind)["count"], 0)
            self.assertEqual(self.rev, revision)
            with self.assertRaises(Problem):
                self.post(self.a, "exports/preview", kind=kind, **scoped)
            with self.assertRaises(Problem):
                self.post({**self.viewer, "export": True}, "exports/preview", kind=kind)
        for who in (
            self.viewer,
            {**self.viewer, "ai": True},
            principal("guest", "visitor"),
            principal("lab", "shared", id="shared:lab"),
            principal("guest", "visitor", id="shared:guest"),
        ):
            self._export(who, kind="scene.summary")
            for op, args in [
                ("exports/preview", dict(kind="draft.conf")),
                ("exports/preview", dict(kind="draft.conf.errors")),
                ("exports/preview", dict(kind="result.summary", ids=[rid], **scoped)),
                ("suites/note", dict(remark="无权", **scoped)),
                ("suites/create", {"suites": [design("无权")]}),
            ]:
                with self.assertRaises(Problem):
                    self.post(who, op, **args)
        analyst = {**self.viewer, "export": True}
        exported = self._export(analyst, kind="result.summary", ids=[rid], **scoped)
        self.assertIn(rid, exported["csv"])
        self.assertNotIn("哨兵", exported["csv"])
        self.assertNotIn("同名测试", exported["csv"])
        self.assertNotIn("试验记录", exported["csv"])
        for kind in (
            "baseline.selection",
            "result.full",
            "suite.conf",
            "result.template",
            "unknown",
        ):
            with self.assertRaises(Problem):
                self.post(analyst, "exports/preview", kind=kind, ids=[rid], **scoped)
        self.assertIn("suite", self._export(self.a, kind="result.template", **scoped))

    def test_visitor_projection_and_access(self):
        with self.team.transaction() as c:
            uid = event(
                c,
                self.a,
                "请求已计费",
                "REQ-SECRET",
                module="AI",
                detail="GPT $42 支付人",
                links=["AI-ID"],
            )
        guest = {**self.a, "role": "visitor"}
        for term in ["GPT", "REQ-SECRET", "42", "AI-ID", "支付人"]:
            self.assertEqual([], self.audit(guest, q=term))
        detail = self.work.handle(guest, "audit/detail", {"id": uid})["event"]
        self.assertNotIn("detail", detail)
        with self.assertRaises(Problem):
            self.work.handle(self.b, "audit/detail", {"id": uid})
        with self.assertRaises(Problem):
            self.work.handle(self.b, "audit/list", {})
        self.assertTrue(self.audit(q="GPT"))

    def test_lifecycle_and_restore(self):
        sid = self.create()
        earlier = self.store.get(admin=True)["workspace"]
        result = self.ingest(sid)
        rid = result["runIds"][0]
        args = {"ids": [rid], "reason": "旧记录回收"}
        for who in (
            self.b,
            {**self.admin, "verified": False},
            {**self.admin, "control": False},
        ):
            with self.assertRaises(Problem):
                self.post(who, "govern/delete-run", **args)
        self.post(self.admin, "govern/delete-run", **args)
        self.assertEqual(self.store.get()["workspace"]["results"], [])
        recycle = self.store.get(admin=True)["workspace"]["trash"][0]
        self.assertIn(sid, self.work.read(self.a)["lockedSuites"])
        self.post(self.admin, "govern/restore", ids=[recycle["id"]], reason="核对记录")
        self.assertEqual(self.store.get()["workspace"]["results"][0]["id"], rid)

        def restore(ws):
            revision = self.rev
            return self.work.govern(
                self.admin,
                "restore",
                {"workspace": ws, "revision": revision},
                lambda: self.store.save(revision, ws, admin=True, restore=True),
            )

        altered = deepcopy(earlier)
        altered["suites"][0]["rows"][0]["concurrency"] = 8
        with self.assertRaises(Problem):
            restore(altered)
        altered = self.store.get(admin=True)["workspace"]
        altered["results"][0].update(published=True, releaseId="ghost")
        with self.assertRaises(Problem):
            restore(altered)
        restore(earlier)
        self.assertIn(sid, self.work.read(self.a)["lockedSuites"])
        with self.assertRaises(Problem):
            self.post(
                self.a,
                "suites/revise",
                suites=[dict(**design(concurrency=16), suiteId=sid, version="1.0")],
                reason="恢复后再试",
            )
        with self.assertRaises(Problem):
            self.ingest(sid)
        self.assertTrue(self.audit(object=rid))

    def test_linked_revision_and_catalog(self):
        a, b = [design("A"), design("B", "ASCEND_NATIVE")]
        ids = self.post(self.a, "suites/create", suites=[a, b])["suiteIds"]
        self.ingest(ids[1])
        items = [
            dict(**item, suiteId=sid, version="1.0") for sid, item in zip(ids, (a, b))
        ]
        for item in items:
            item["rows"][0]["concurrency"] = 64
        with self.assertRaises(Problem):
            self.post(self.a, "suites/revise", suites=items, reason="双路径并发修改")
        self.assertEqual(
            [s["version"] for s in self.store.get()["workspace"]["suites"]],
            ["1.0", "1.0"],
        )
        catalog = {
            "version": 1,
            "definitions": [],
            "disabled": [],
            "tagsById": {"W01": ["合成标签"]},
        }
        pressure = {
            "version": 1,
            "changes": [
                {
                    "workloadId": "W01",
                    "revision": 1,
                    "default_data_num": 128,
                    "default_concurrency": 16,
                    "default_request_rate": 0,
                }
            ],
        }
        self.post(
            self.admin,
            "govern/workloads",
            workloadCatalog=catalog,
            fixedPressureCatalog=pressure,
        )
        self.assertEqual(
            self.store.get()["workspace"]["fixedPressureCatalog"], pressure
        )
        events = self.audit(object="W01")[0]
        self.assertIn("修改默认压力", events["detail"])
        self.assertIn("修改负载标签", events["detail"])

    def test_process_and_scoped_file_issuance(self):
        config = design()
        config["profile"].update(mode="slo", searchAxis="concurrency")
        row = config["rows"][0]
        row.update(
            scanAxis="concurrency",
            scanKey="g01",
            scanPlan={"min": 32, "max": 32, "step": 1},
        )
        sid = self.post(self.a, "suites/create", suites=[config])["suiteIds"][0]
        scope = {"suiteId": sid, "version": "1.0"}
        self._export(self.a, kind="suite.package", **scope)
        view = self.work.read(self.a)
        self.assertTrue(view["workspace"]["suites"][0]["exported"])
        for kind in ("process", "existing"):
            data = self.import_data(sid, "trial-" + kind)
            data["kind"] = kind
            if kind == "existing":
                data["rows"][0].update(
                    baseline_source="合成基线", total_req=512, max_concurrency=71
                )
            ticket = self.post(self.a, "imports/preview", **data)["ticket"]
            receipt = self.post(self.a, "imports/commit", ticket=ticket, **data)
            rid = receipt["runIds"][0]
            saved = self.store.get()["workspace"]["results"][-1]
            self.assertFalse(saved["published"])
            if kind == "existing":
                self.assertEqual(saved["baselineBinding"]["concurrency"], 71)
                with self.assertRaises(Problem):
                    self.post(self.b, "process/save", runIds=[rid])
            else:
                self.post(self.b, "process/save", runIds=[rid])
                updated = self.store.get()["workspace"]["results"][-1]
                self.assertEqual(
                    [k for k in updated if updated[k] != saved[k]], ["processSavedAt"]
                )
                with self.assertRaises(Problem):
                    self.post(self.b, "process/save", runIds=[rid], published=True)

    def test_cursor_retention_and_historical_projection(self):
        with self.team.transaction() as db:
            first = [event(db, self.a, "改密", module="安全") for _ in range(31)]
            event(db, self.b, "改密", module="安全")
            old = event(db, self.a, "过期", module="安全")
            db.execute(
                "UPDATE team_events SET at=? WHERE id=?",
                (int(time.time()) - 180 * 86400, old),
            )
        page = self.work.handle(self.a, "audit/mine", {})
        self.assertEqual(page["total"], 31)
        self.assertEqual(len(page["rows"]), 30)
        self.assertTrue(page["cursor"])
        self.assertNotIn("seq", page["rows"][0])
        cursor = {"cursor": page["cursor"]}
        for who in (self.b, {**self.a, "session": "new"}, {**self.a, "epoch": 3}):
            with self.assertRaises(Problem):
                self.work.handle(who, "audit/mine", cursor)
        remaining = self.work.handle(self.a, "audit/mine", cursor)["rows"]
        self.assertCountEqual(first, [v["id"] for v in page["rows"] + remaining])
        with self.assertRaises(Problem):
            self.work.handle(self.a, "audit/detail", {"id": old})
        sid = self.create()
        batch = self.ingest(sid)["batchId"]
        uid = self.audit(self.a, object=batch)[0]["id"]
        detail = self.work.handle(self.a, "audit/detail", {"id": uid})["event"]
        parent = self.work.handle(self.a, "audit/detail", {"id": detail["parent"]})[
            "event"
        ]
        self.assertEqual(parent["action"], "导入预检")
        self.assertEqual(parent["restore_epoch"], self.team.restore_epoch)
        self.assertNotIn(
            "team_events", json.dumps(self.store.get(admin=True)["workspace"])
        )

    def test_race_and_rollback(self):
        sid = self.create()
        data = self.import_data(sid)
        ticket = self.post(self.a, "imports/preview", **data)["ticket"]
        requests = [
            ("imports/commit", {**data, "ticket": ticket}),
            (
                "suites/revise",
                {
                    "suites": [
                        dict(**design(concurrency=48), suiteId=sid, version="1.0")
                    ],
                    "reason": "竞态",
                },
            ),
        ]

        def run(pair):
            try:
                self.post(self.a, pair[0], revision=1, **pair[1])
                return "ok"
            except Problem as error:
                return error.status

        with ThreadPoolExecutor(max_workers=2) as pool:
            self.assertCountEqual(["ok", 409], list(pool.map(run, requests)))
        with (
            patch("team_work.event", side_effect=sqlite3.OperationalError),
            self.assertRaises(Problem),
        ):
            self.post(self.a, "suites/create", suites=[design("写日志失败")])
        self.assertEqual(self.rev, 2)
        self.assertEqual(len(self.store.get()["workspace"]["suites"]), 1)


def write_synthetic_data(d):
    """A standalone build fixture shared by UI tests. Never write to data/."""
    (d / "legacy_cases.json").write_text("[]", encoding="utf8")
    dataset = {
        "rules": {},
        "raw": {},
        "sources": [],
        "target": {},
        "matrix": [],
        "history": [],
        "facts": [],
        "workloads": [
            {
                "基础负载ID": f"W{num:02d}",
                "名称": "QA",
                "输入Token": 4096,
                "输出Token": 1024,
                "目标复用率(%)": 30,
            }
            for num in range(1, 8)
        ],
        "cases": [
            {
                "Case ID": "C03",
                "基础负载ID": "W02",
                "测试方式": "完整PD",
                "输入Token": 4096,
                "实际输出目标": 1024,
                "TTFT上限(s)": 5,
                "TPOT上限(ms)": 20,
                "prefix_ratio": 0.3,
            }
        ],
    }
    dataset["cases"].append(
        {**dataset["cases"][0], "Case ID": "C11", "基础负载ID": "W04"}
    )
    dataset["facts"] = [
        {
            "Case ID": cid,
            "Run ID": "SYNTH-" + cid,
            "源页签": "QA",
            "源行": i + 2,
            "A｜模型": "DeepSeek-V4.1-Flash",
            "L｜设备": "Atlas 800I A3",
            "B｜数据格式": "W4A8C16",
            "T｜平均输入": 4096,
            "U｜平均输出": 1024,
            "V｜总请求数": 128,
            "W｜最大并发数": 32,
            "AH｜QPS": 1,
        }
        for i, cid in enumerate(("C03", "C11"))
    ]
    dataset["history"] = [{"交付页签": "QA", "交付行号": i} for i in (2, 3)]
    dataset["raw"] = {"QA": [["产品组合"], ["双机灵衢"], ["双机灵衢"]]}
    (d / "dataset.json").write_text(
        json.dumps(dataset, ensure_ascii=False), encoding="utf8"
    )


def browser_check():
    """Drive the actual built application over an in-process WSGI route. No external network."""
    import csv
    import io
    import os
    from urllib.parse import urlsplit

    from playwright.sync_api import sync_playwright

    from build import render
    from serve_shared import named_site
    from super_admin import COOKIE, TLS_HEADER, AdminState, totp
    from team_gateway import MEMBER_COOKIE
    from test_scene_selection import verify_scene_scroll, wait_scene_table

    origin = "https://workbench.invalid"
    with TemporaryDirectory() as temp, sync_playwright() as pw:
        d = Path(temp)
        for folder in ("dist", "super-admin", "build-support"):
            (d / folder).mkdir()
        write_synthetic_data(d)
        outputs, shells = render(d)
        (d / "build-support/nav-shell.json").write_bytes(shells)
        for name, html in outputs.items():
            (d / "dist" / name).write_bytes(html)
        auth = AdminState(d / "super-admin")
        factor, pwd = b"12345678901234567890", "test-only-password"
        auth.provision("qa-super", origin, pwd, factor)
        admin_status, admin_cookie = auth.authenticate(
            {
                "username": "qa-super",
                "password": pwd,
                "code": totp(factor, int(time.time()) // 30),
            },
            "qa",
        )
        assert admin_status == "ok"
        store = WorkspaceStore(d / "workspace.sqlite")
        app, gateway = named_site(store, d / "dist", origin, create=True)
        browser = pw.chromium.launch(
            headless=True, executable_path=os.getenv("PLAYWRIGHT_CHROMIUM_EXECUTABLE")
        )
        errors, failures = [], []

        def open_page(role, view):
            page = browser.new_page(viewport={"width": 1460, "height": 960})
            page.set_default_timeout(4500)
            page.on("pageerror", lambda exc: errors.append(str(exc)))
            page.on("dialog", lambda dialog: dialog.accept())
            login = "qa-" + role
            if role == "admin":
                cookie = COOKIE + "=" + admin_cookie
            else:
                data = {
                    "login": login,
                    "roster": login,
                    "name": "QA 测试",
                    "role": role,
                    "confirmed": True,
                    "ai": False,
                    "export": role == "analyst",
                }
                invite = gateway.state.manage(
                    principal("qa-super", "admin", control=True), "create", data
                )
                token, _ = gateway.state.authenticate(
                    "activate",
                    {"login": login, "password": pwd, "ticket": invite["ticket"]},
                    "qa",
                )
                cookie = MEMBER_COOKIE + "=" + token

            def dispatch(route):
                req = route.request
                url = urlsplit(req.url)
                if url.netloc != "workbench.invalid":
                    return route.abort()
                body = req.post_data_buffer or b""
                env = {
                    "REQUEST_METHOD": req.method,
                    "PATH_INFO": url.path,
                    "QUERY_STRING": url.query,
                    "HTTP_HOST": url.netloc,
                    "HTTP_COOKIE": cookie,
                    "HTTP_ORIGIN": origin,
                    "HTTP_SEC_FETCH_SITE": "same-origin",
                    TLS_HEADER: "verified",
                    "HTTP_X_LAB_CSRF": req.headers.get("x-lab-csrf", ""),
                    "CONTENT_TYPE": "application/json",
                    "CONTENT_LENGTH": str(len(body)),
                    "wsgi.input": io.BytesIO(body),
                }
                info = {}

                def start(status, headers, *_):
                    info.update(status=int(status.split()[0]), headers=dict(headers))

                payload = b"".join(app(env, start))
                if info["status"] >= 400:
                    failures.append(
                        (
                            url.path,
                            info["status"],
                            payload[:300].decode(errors="ignore"),
                        )
                    )
                route.fulfill(body=payload, **info)

            page.route("**/*", dispatch)
            page.goto(
                origin
                + (
                    "/super-admin/admin.html"
                    if role == "admin"
                    else "/member/index.html"
                )
                + "?view="
                + view
            )
            page.wait_for_function("window.labReady === true")
            assert not errors and not failures, (errors, failures)
            return page

        engineer = open_page("engineer", "design")
        engineer.evaluate("W.selected=['C03'];stepMove(2)")
        assert not engineer.locator("#w-pcards,#w-dcards").count()
        engineer.locator("#w-cards").fill("32")
        engineer.locator('[data-v6="next"]').click()
        engineer.locator("#w-p").fill("3")
        assert engineer.evaluate("W.pcards===24 && W.dcards===8")
        engineer.locator("#w-p").fill("2")
        engineer.locator('[data-v6="next"]').click()
        assert engineer.evaluate("W.step===3 && W.pcards===null && W.dcards===null")
        engineer.locator("#w-pdMode").select_option("custom")
        engineer.locator("#w-pdPerP").fill("8")
        engineer.locator("#w-pdPerD").fill("16")
        assert engineer.evaluate("W.pcards===16 && W.dcards===16")
        engineer.locator("#w-deploy").select_option("PD混部")
        assert not engineer.locator("#w-p,#w-d,#w-pdMode,#w-pdPerP,#w-pdPerD").count()
        assert engineer.evaluate("[W.p,W.d,W.pcards,W.dcards].every(v=>v===null)")
        engineer.locator("#w-deploy").select_option("PD分离")
        assert engineer.evaluate("W.p===null && W.d===null")
        engineer.evaluate("W=defaultDraft()")
        engineer.evaluate("""() => {
            W.selected=['C03'];W.paths=['MA_SERVICE'];makeRows();
            W.step=W.maxStep=5;saveDraft();render();
        }""")
        # A draft download is authorized independently of frozen-suite exports.
        before_draft = store.get()
        engineer.locator(".conf-files summary").click()
        with engineer.expect_download() as exported:
            engineer.locator('[data-v6="draft-conf-export"][data-key="all"]').click()
        conf = exported.value.path().read_bytes()
        assert conf.startswith(b"# ") and len(conf.splitlines()[1].split(b",")) == 14
        engineer.locator('[data-v6="draft-conf-import"]').click()
        engineer.locator("#cf-file").set_input_files(
            {"name":"invalid.conf", "mimeType":"text/plain", "buffer":b"bad,1"}
        )
        with engineer.expect_download() as report:
            engineer.locator('[data-cf="errors"]').click()
        assert "第 1 行" in report.value.path().read_text("utf8")
        assert engineer.locator('[data-cf="commit"]').is_disabled()
        engineer.locator("#cf-file").set_input_files(
            {"name":"draft.conf", "mimeType":"text/plain", "buffer":conf.replace(b",1001,", b",1234,")}
        )
        engineer.locator('[data-cf="commit"]').click()
        assert engineer.evaluate("W.rows[0].seed===1234 && !W.confirmed")
        assert store.get() == before_draft
        engineer.evaluate("W.step=W.maxStep=7; W.confirmed=true;saveDraft();render();")
        name = engineer.locator("[data-suite109-name]").first
        name.fill("团队合成测试")
        engineer.locator('.side [data-team-action="log"]').click()
        engineer.locator(".tw-dialog .tw-heading button").click()
        assert name.input_value() == "团队合成测试"
        engineer.locator('[data-v6="create-suite"]').click()
        assert len(store.get()["workspace"]["suites"]) == 1, (
            errors,
            failures,
            engineer.locator("#toast").inner_text(),
        )
        engineer.locator('.side [data-view="suites"]').click()
        assert "V1.0" not in engineer.locator("td:has(.suite-title)").first.inner_text()
        engineer.locator('[data-rev105="edit"]').first.click()
        engineer.evaluate("""() => {
            const row=W.rows[0]; notePressureEdit(row,{concurrency:64});
            row.concurrency=64; W.step=W.maxStep=7; W.confirmed=true; render();
        }""")
        engineer.locator("#edit105-reason").fill("核对并发")
        engineer.locator('.side [data-team-action="log"]').click()
        engineer.locator(".tw-dialog .tw-heading button").click()
        assert engineer.locator("#edit105-reason").input_value() == "核对并发"
        engineer.locator('[data-rev105="save"]').click()
        assert store.get()["workspace"]["suites"][0]["version"] == "1.1", (
            errors,
            failures,
            engineer.locator("#toast").inner_text(),
        )
        engineer.locator('.side [data-view="results"]').click()
        engineer.locator('[data-v6="open-suite"]').first.click()
        assert not engineer.locator('[data-v6="publish"]').count()
        assert not engineer.locator('[data-lc="delete-suite"]').count()
        with engineer.expect_download() as downloaded:
            engineer.locator('[data-v6="result-template"]').click()
        text = downloaded.value.path().read_text("utf-8-sig")
        rows = list(csv.DictReader(io.StringIO(text)))
        rows[0].update(
            {"Run ID": "QA-TEST-RUN", "QPS(req/s)": "2", "TTFT P90(ms)": "2000"}
        )
        engine_file = {
            "name": "qa.json",
            "mimeType": "application/json",
            "buffer": json.dumps(rows).encode(),
        }
        prior = store.get()["revision"]
        with engineer.expect_response("**/api/work/imports/decode-failure") as failed:
            engineer.locator("#result-file").set_input_files(
                {**engine_file, "name": "FILE-SENTINEL.json", "buffer": b"{"}
            )
        assert failed.value.ok and store.get()["revision"] == prior
        with closing(store.connect()) as c:
            failed_event = c.execute(
                "SELECT * FROM team_events WHERE action='文件读取失败' AND outcome='失败'"
            ).fetchone()
            assert failed_event and "FILE-SENTINEL" not in str(failed_event)
        engineer.locator("#result-file").set_input_files(engine_file)
        engineer.locator('[data-v6="commit-import"]').wait_for()
        assert engineer.locator('[data-v6="commit-import"]').is_enabled(), (
            errors,
            failures,
            engineer.locator("#content").inner_text()[-1300:],
        )
        engineer.locator('[data-v6="commit-import"]').click()
        assert len(store.get()["workspace"]["results"]) == 1, (errors, failures)
        with engineer.expect_download() as complete:
            engineer.locator('[data-v6="export-suite-results"]').click()
        report = complete.value.path().read_text("utf-8-sig")
        assert "LAB完整测试结果" in report and "qa.json" not in report, (
            errors,
            failures,
        )
        rid = store.get()["workspace"]["results"][0]["id"]
        engineer.evaluate("doPublish(DB.results.map(run=>run.id))")
        assert len(failures) == 1 and failures.pop()[1] == 403
        denial = gateway.work.handle(
            principal("qa-super", "admin", control=True),
            "audit/list",
            {"object": rid, "outcome": "拒绝"},
        )
        assert len(denial["rows"]) == 1 and denial["rows"][0]["action"] == "发布基线"
        analyst = open_page("analyst", "results")
        assert analyst.locator('.side [data-view="design"]').is_disabled()
        analyst.locator('[data-v6="open-suite"]').first.click()
        assert not analyst.locator("#result-file").count()
        assert not analyst.locator('[data-v6="result-template"]').count()
        with analyst.expect_download() as exported:
            analyst.locator("[data-tw-summary]").click()
        assert "qa.json" not in exported.value.path().read_text("utf-8-sig")
        engineer.locator('.side [data-view="results"]').click()
        engineer.locator('[data-v6="clone-suite"],[data-rev105="copy"]').first.click()
        engineer.evaluate("W.step=W.maxStep=7;W.confirmed=true;render()")
        engineer.locator("[data-suite109-name]").first.fill("团队合成副本")
        engineer.locator('[data-v6="create-suite"]').click()
        suites = store.get()["workspace"]["suites"]
        assert len(suites) == 2 and suites[1]["copyOf"] == suites[0]["id"], (
            errors,
            failures,
            engineer.locator("#toast").inner_text(),
        )
        assert engineer.locator('.topright [data-team-action="history"]').count() == 0
        assert engineer.locator('.side [data-team-action="history"]').count() == 1
        assert engineer.locator('[data-v6="legacy-suite"]').count() == 0
        review = open_page("admin", "review")
        review.locator('[data-lc="legacy-reconstruct-preview"]').click()
        rebuilt = next(s for s in store.get()["workspace"]["suites"] if s.get("reconstructed"))
        assert len(store.get()["workspace"]["results"]) == 1
        review.close()
        engineer.goto(origin + "/member/index.html?view=results")
        engineer.wait_for_function("window.labReady === true")
        assert engineer.locator('[data-v6="legacy-suite"]').count() == 0
        assert engineer.locator('[data-t108-field="suite_id"]').count() == 1
        assert engineer.locator('[data-t108-field="creator"]').count() == 1
        engineer.locator(f'button.suite-title[data-key="{rebuilt["id"]}"]').click()
        engineer.locator('[data-v6="sample-import"]').click()
        assert not errors and not failures, (errors, failures)
        assert engineer.locator('[data-v6="commit-import"]').is_enabled(), (
            errors,
            failures,
            engineer.locator("#content").inner_text()[-1400:],
        )
        engineer.locator('[data-v6="commit-import"]').click()
        assert len(store.get()["workspace"]["results"]) == 3, (errors, failures)
        publish = {
            "action": "commit",
            "operation": "publish",
            "requestId": uuid4().hex,
            "revision": store.get()["revision"],
            "runIds": [rid],
            "choices": [{"runId": rid, "expectedReleaseId": None}],
        }
        gateway.work.govern(
            principal("qa-super", "admin", control=True),
            "baseline",
            publish,
            lambda: store.baseline(publish, admin=True),
        )
        # The member summary has no edit button to fall back on if the note column disappears.
        engineer.goto(origin + "/member/index.html?view=scenarioSelection")
        wait_scene_table(engineer, 26)
        verify_scene_scroll(engineer, 1180, summary=True)
        engineer.locator('#bControls [data-id="supply"]').click()
        verify_scene_scroll(engineer, 1180, summary=True)
        authority = store.scene_limits(), store.scene_advice(), store.get(admin=True)
        analyst.goto(origin + "/member/index.html?view=scenarioSelection")
        wait_scene_table(analyst, 26)
        for page in (engineer, analyst):
            loc = page.locator
            assert not loc('#work, #modal, [data-quick="publish"]').count()
            loc('#bFilter [data-act="settings"]').click()
            assert loc("#drawerfoot button").all_inner_texts() == ["恢复默认", "取消", "应用到全表"]
            assert not loc('#drawer [data-act="reviewLimits"], #drawer [data-act="reviewRollback"]').count()
            loc('#drawer [data-act="allStats"][data-id="avg"]').click()
            loc('#drawerfoot [data-act="applySettings"]').click()
            assert "个人试算" in loc("#limitStamp").inner_text()
            assert "平均" in loc('#matrix th[data-col="f"]').text_content()
            loc('#bFilter [data-act="settings"]').click()
            loc('#drawerfoot [data-act="trialReset"]').click()
            page.keyboard.press("Escape")
            assert "个人试算" in loc("#limitStamp").inner_text()
            loc('#bFilter [data-act="settings"]').click()
            loc('#drawerfoot [data-act="trialReset"]').click()
            loc('#drawerfoot [data-act="applySettings"]').click()
            assert "公网默认" in loc("#limitStamp").inner_text()
            assert not loc("#modal, #work").count()
            assert (store.scene_limits(), store.scene_advice(), store.get(admin=True)) == authority
        analyst.goto(origin + "/member/index.html?view=history")
        assert not errors and not failures, (errors, failures)
        analyst.locator('[data-ai-id="' + rid + '"]').check()
        with analyst.expect_download() as selected:
            analyst.locator("[data-tw-summary]").click()
        assert rid in selected.value.path().read_text("utf-8-sig")
        admin = open_page("admin", "audit")
        admin.locator(".tw-audit table tr").first.wait_for()

        def count():
            with closing(store.connect()) as c:
                return c.execute(
                    "SELECT COUNT(*) FROM team_events WHERE action='查询全员日志'"
                ).fetchone()[0]

        assert count() == 2
        admin.locator('.tw-audit [name="actor"]').fill("qa-engineer")
        admin.locator('.tw-audit [name="module"]').select_option("业务")
        admin.locator('.tw-audit [name="outcome"]').select_option("成功")
        admin.wait_for_timeout(550)
        assert count() == 3, (count(), errors, failures)
        admin.evaluate("render();render()")
        admin.wait_for_timeout(420)
        assert count() == 3
        admin.locator(".tw-audit [type=submit]").click()
        admin.wait_for_timeout(200)
        assert count() == 4
        admin.locator(".tw-audit table button").first.click()
        admin.locator(".tw-dialog dl").wait_for()
        assert not errors and not failures, (errors, failures)
        browser.close()
    print(
        "PASS named workbench create, revise, copy, draft, template, import, sample, analyst summary, audit filters and redraw"
    )


if __name__ == "__main__":
    if "--browser" in sys.argv:
        browser_check()
    else:
        unittest.main()
