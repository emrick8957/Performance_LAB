"""R3 isolated checks for the V1.0.10 baseline authority."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from copy import deepcopy
from io import BytesIO
from pathlib import Path
import json
import os
import shutil
import sqlite3
import subprocess
import sys
from tempfile import TemporaryDirectory
from threading import Barrier
import unittest
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from baseline_key import KeyErrorDetail, LEGACY_UNREGISTERED, make_key
from shared_store import ForbiddenChange, WorkspaceConflict, WorkspaceStore, empty_workspace
from serve_shared import make_app


def fixture_suite(identity="S1", *, route="MA_SERVICE", mode="fixed", **changes):
    profile = {"mode": mode, "model": "模型甲", "device": "设备甲", "quant": "W8A8", "version": "0.30.0",
               "cards": 16, "pcards": 8, "dcards": 8, "p": 1, "d": 1, "deploy": "PD分离", "context": 1048576,
               "prefixContract": "prefix_ratio_v1", **changes}
    row = {"name": "C03", "case_id": "C03", "phase": "完整PD", "input_len": 16384, "output_len": 1024,
           "prefix_ratio": 0.9, "data_num": 640, "concurrency": 64, "request_rate": 0,
           "ttft": 4, "tpot": 20, "ref_ttft": 4, "ref_tpot": 20}
    return {"id": identity, "name": identity, "version": "1.0", "route": route, "profile": profile, "rows": [row]}


def fixture_run(identity, suite, **changes):
    row = suite["rows"][0]
    return {"id": identity, "suiteId": suite["id"], "name": row["name"], "caseId": row["case_id"],
            "identity": "source-" + identity, "externalRun": "external-" + identity,
            "valid": True, "values": {"qps": 3}, "raw": {}, **changes}


def scan_fixture(identity, level, external=False):
    suite = fixture_suite(identity, mode="slo")
    row = suite["rows"][0]
    row.update(scanAxis="concurrency", scanKind="confirm", searchGroup=identity + "-scan",
               data_num=level * 10, concurrency=level)
    runs = [fixture_run(identity+"-"+str(n), suite, values={
        "actual_input":row["input_len"], "actual_output":row["output_len"], "total_req":row["data_num"],
        "ttft_p90":3000, "tpot_p90":18, "success_rate":1, "joint_slo_rate":.95,
        "request_rate":0, "max_concurrency":level, "qps":level/10, "e2e":100+n,
    }) for n in range(3)]
    if external:
        old = {**row, "externalScanStrategy":{"axis":"concurrency","value":0}}
        runs = [fixture_run(identity+"-external", suite, baselineBinding=old, publicationKind="existing")]
    return suite, runs


EVIDENCE = {**dict.fromkeys(("env","steady","cache","goodput"), True), "note": "实际日志 QA-01，独立复测核对"}


class GovernanceTests(unittest.TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory(prefix="lab-baseline-r3-")
        self.addCleanup(self.temp.cleanup)
        self.store = WorkspaceStore(Path(self.temp.name) / "qa.sqlite")

    def seed(self, suites, runs):
        state = empty_workspace()
        state.update(suites=suites, results=runs)
        self.store.save(0, state, admin=True, seed=True)
        return state

    def preview(self, ids, operation="publish", admin=False, **extra):
        return self.store.baseline({"action":"preview","operation":operation,"runIds":ids,**extra},
                                   admin=admin, publisher=not admin)

    def command(self, preview, ids, picks, operation="publish", **extra):
        return {"action":"commit","operation":operation,"runIds":ids,"choices":picks,
                "revision":preview["revision"],"requestId":uuid4().hex,**extra}

    def select(self, preview, identity, **extra):
        group = next(g for g in preview["groups"] if any(i["runId"] == identity for i in g["candidates"]))
        return {"runId":identity,"expectedReleaseId":(group["current"] or {}).get("releaseId"),**extra}

    def publish(self, identity, operation="publish", admin=False, **extra):
        preview = self.preview([identity], operation, admin, **extra)
        return self.store.baseline(self.command(preview,[identity],[self.select(preview,identity)],
                                   operation,**extra),admin=admin,publisher=not admin)

    def test_fixed_key_fields_optional_and_same_case_ignored(self):
        suite = fixture_suite()
        row, profile = suite["rows"][0], suite["profile"]
        key = make_key(profile,row,suite["route"],.9)
        self.assertEqual(key,make_key({**profile,"cann":"8.5","weights":"new","parallel":"different"},
                                      {**row,"case_id":"C11","ttft":10,"seed":42,"repeat":5,"prefix_num":8},
                                      suite["route"],.9))
        self.assertNotEqual(key,make_key(profile,{**row,"concurrency":128},suite["route"],.9))
        self.assertNotEqual(key,make_key(profile,row,"ASCEND_NATIVE",.9))
        self.assertNotEqual(key,make_key({**profile,"version":"0.32.0.RC1"},row,suite["route"],.9))

    def test_slo_axis_strategy_and_na(self):
        suite,row = fixture_suite(mode="slo"), {"phase":"纯D","input_len":1024,"output_len":1024,"ttft":2,
            "tpot":20,"data_num":1000,"concurrency":64,"request_rate":0,"scanAxis":"concurrency"}
        p = {**suite["profile"],"deploy":"PD混部"}
        k = make_key(p,row,suite["route"],None)
        self.assertEqual(k,make_key({**p,"pcards":2,"p":8},{**row,"concurrency":96,"data_num":500,"ttft":3},suite["route"],.9))
        self.assertNotEqual(k,make_key(p,{**row,"request_rate":2},suite["route"],None))
        self.assertNotEqual(k,make_key(p,{**row,"tpot":50},suite["route"],None))
        unknown = make_key(p,row,suite["route"],0,existing=True)
        self.assertIn(LEGACY_UNREGISTERED,unknown)
        self.assertNotEqual(unknown,k)
        self.assertEqual(k,make_key(p,row,suite["route"],0,existing=True,strategy={"axis":"concurrency","value":0}))
        self.assertNotEqual(unknown,make_key(p,row,suite["route"],None,existing=True,strategy={"nonAxis":"concurrency","value":64}))
        historic = make_key(p,{**row,"phase":"完整PD","ttft":None,"ref_ttft":None},suite["route"],0,existing=True)
        self.assertIn("NO_TARGET",historic)
        with self.assertRaises(KeyErrorDetail):
            make_key(p,{**row,"phase":"完整PD"},suite["route"],None,existing=True)

    def test_js_and_python_vectors(self):
        node = os.getenv("LAB_QA_NODE") or shutil.which("node") or Path(sys.executable).parent/"playwright/driver/node.exe"
        if not Path(node).is_file():
            self.skipTest("Node.js for parity vectors is unavailable")
        vectors = []
        for phase in ("完整PD","纯P","纯D"):
            for mode in ("fixed","slo"):
                for route in ("ASCEND_NATIVE","MA_SERVICE"):
                    for deploy in ("PD分离","PD混部"):
                        s = fixture_suite(mode=mode,route=route,deploy=deploy)
                        c = {**s["rows"][0],"phase":phase,"scanAxis":"request_rate","request_rate":"1.80e0"}
                        for existing, strategy in ((False,{}),(True,{}),(True,{"axis":"request_rate","value":64})):
                            p = None if phase == "纯D" else ".9"
                            args = [s["profile"],c,route,p,existing,strategy]
                            vectors.append((args,make_key(*args[:4],existing=existing,strategy=strategy)))
        javascript = (ROOT/"src/baseline_key.js").read_text(encoding="utf-8")
        child = subprocess.run([str(node)],input=javascript+"\nconst v="+json.dumps(vectors,ensure_ascii=False)+
            ";\nfor(const [a,k] of v){const r=BASELINE_KEY.make(...a);if(r.key!==k)throw Error(JSON.stringify({a,k,r}));}\n",
            text=True,encoding="utf-8",capture_output=True)
        self.assertEqual(child.returncode,0,child.stderr)

    def test_advice_does_not_change_baseline_preview_replacement_or_retry(self):
        a, b = fixture_suite(), fixture_suite("S2")
        for suite in (a, b):
            suite["rows"][0].update(prefix_ratio=0.3, prefix_num=0)
        metrics = dict(max_concurrency=64, total_req=640, output_tps=1000, ttft_p90=1800, tpot_p90=17)
        self.seed([a, b], [fixture_run("RA", a, values=metrics), fixture_run("RB", b, values=metrics)])
        self.publish("RA")
        before = self.store.get(admin=True)
        entry, = before["workspace"]["baselineGovernance"]["active"]
        preview = self.preview(["RB"])
        change = self.command(preview, ["RB"], [self.select(preview, "RB", reason="复测")])
        current = self.store.publish_scene_advice(dict(
            revision=0, versionId="default", limitVersionId="default", workspaceRevision=before["revision"],
            entries=[dict(scene="review", goal="fast", context="none", c=64, g=0, releaseId=entry["releaseId"])]))
        self.assertEqual(self.store.get(admin=True), before)
        self.assertEqual(self.preview(["RB"]), preview)
        receipt = self.store.baseline(change, publisher=True)
        after = self.store.get(admin=True)
        self.assertEqual(after["revision"], before["revision"] + 1)
        active, = after["workspace"]["baselineGovernance"]["active"]
        self.assertEqual(active["runId"], "RB")
        self.assertNotEqual(active["releaseId"], entry["releaseId"])
        self.store.publish_scene_advice(dict(revision=1, versionId=current["versionId"],
            limitVersionId="default", workspaceRevision=after["revision"], restoreFrom=0, restoreVersionId="default"))
        self.assertEqual(self.store.get(admin=True), after)
        self.assertEqual(self.store.baseline(change, publisher=True), receipt)
        self.assertEqual(self.store.get(admin=True), after)

    def test_scene_limits_do_not_invalidate_pending_baseline_or_change_evidence(self):
        a, b = fixture_suite(), fixture_suite("S2")
        self.seed([a, b], [fixture_run("RA", a), fixture_run("RB", b)])
        self.publish("RA")
        before = self.store.get(admin=True)
        preview = self.preview(["RB"])
        replace = self.command(preview, ["RB"], [self.select(preview, "RB", reason="复测代表")])
        published = self.store.publish_scene_limits({"revision": 0, "versionId": "default", "limits":
                                         {"fastF": 10, "fastP": 20, "bulkF": 10, "bulkP": 50}})
        self.assertEqual(self.store.get(admin=True), before)
        self.assertEqual(self.preview(["RB"]), preview)
        receipt = self.store.baseline(replace, publisher=True)
        after = self.store.get(admin=True)
        self.assertEqual(after["revision"], before["revision"] + 1)
        active, = after["workspace"]["baselineGovernance"]["active"]
        self.assertEqual(active["runId"], "RB")
        # The baseline replacement itself adds the normal publication metadata to RB.
        ra, rb = before["workspace"]["results"]
        self.assertEqual(after["workspace"]["results"], [ra, {
            **rb, "published": True, "publishedAt": active["at"], "releaseId": active["releaseId"],
            "publicationKind": active["kind"],
        }])
        self.store.publish_scene_limits({"revision": 1, "versionId": published["versionId"],
                                         "restoreFrom": 0, "restoreVersionId": "default"})
        self.assertEqual(self.store.get(admin=True), after)
        self.assertEqual(self.store.baseline(replace, publisher=True), receipt)

    def test_fixed_duplicates_explicit_replace_replay_and_original_evidence(self):
        a,b = fixture_suite(),fixture_suite("S2",cann="5")
        ra,rb = fixture_run("RA",a),fixture_run("RB",b)
        self.seed([a,b],[ra,rb])
        preview = self.preview(["RA","RB"])
        self.assertEqual(len(preview["groups"]),1)
        with self.assertRaises(ValueError):
            self.store.baseline(self.command(preview,["RA","RB"],[self.select(preview,n) for n in ("RA","RB")]),publisher=True)
        first = self.command(preview,["RA","RB"],[self.select(preview,"RA")])
        published = self.store.baseline(first,publisher=True)
        self.assertEqual(published,self.store.baseline(first,publisher=True))
        self.assertEqual(self.store.get(admin=True)["revision"],published["revision"])
        preview = self.preview(["RB"])
        with self.assertRaises(WorkspaceConflict):
            self.store.baseline(self.command(preview,["RB"],[{"runId":"RB","expectedReleaseId":None,"reason":"QA"}]),publisher=True)
        with self.assertRaises(ValueError):
            self.store.baseline(self.command(preview,["RB"],[self.select(preview,"RB")]),publisher=True)
        self.store.baseline(self.command(preview,["RB"],[self.select(preview,"RB",reason="复测代表")]),publisher=True)
        latest = self.store.get(admin=True)["workspace"]
        self.assertEqual([r["runId"] for r in latest["baselineGovernance"]["active"]],["RB"])
        self.assertEqual(latest["results"][0],published["workspace"]["results"][0])
        self.assertEqual(latest["baselineGovernance"]["events"][-1]["previousRunId"],"RA")
        self.assertEqual(latest["suites"],[a,b])

    def test_concurrent_publish_and_unique_index(self):
        a = fixture_suite()
        self.seed([a],[fixture_run("A",a),fixture_run("B",a)])
        preview = self.preview(["A","B"])
        barrier = Barrier(2)
        def submit(which):
            barrier.wait(timeout=5)
            try:
                self.store.baseline(self.command(preview,["A","B"],[self.select(preview,which)]),publisher=True)
                return "ok"
            except WorkspaceConflict:
                return "conflict"
        with ThreadPoolExecutor(max_workers=2) as pool:
            self.assertEqual(sorted(pool.map(submit,["A","B"])),["conflict","ok"])
        with closing(self.store.connect()) as connection:
            row = connection.execute("SELECT * FROM baseline_active").fetchone()
            with self.assertRaises(sqlite3.IntegrityError):
                connection.execute("INSERT INTO baseline_active VALUES (?, ?, ?, ?)", (row[0],"different",2,row[3]))
        self.assertEqual(len(self.store.get(admin=True)["workspace"]["baselineGovernance"]["events"]),1)

    def test_concurrent_replace_withdraw_and_restore_share_revision(self):
        suite = fixture_suite()
        self.seed([suite],[fixture_run("A",suite),fixture_run("B",suite)])
        self.publish("A")
        backup = self.store.get(admin=True)
        incoming = deepcopy(backup["workspace"])
        incoming["draft"] = {"notes":"QA 恢复内容不同的备份"}
        replacement = self.preview(["B"])
        withdrawal = self.preview(["A"],"withdraw",admin=True)
        first = self.command(replacement,["B"],[self.select(replacement,"B",reason="复测替换")])
        second = self.command(withdrawal,["A"],[self.select(withdrawal,"A",reason="撤销审查")],"withdraw")
        barrier = Barrier(3)

        def submit(action):
            barrier.wait(timeout=5)
            try:
                action()
                return "ok"
            except WorkspaceConflict:
                return "conflict"

        operations = [lambda:self.store.baseline(first,publisher=True), lambda:self.store.baseline(second,admin=True),
                      lambda:self.store.save(backup["revision"],incoming,admin=True,restore=True)]
        with ThreadPoolExecutor(max_workers=3) as pool:
            self.assertEqual(sorted(pool.map(submit,operations)),["conflict","conflict","ok"])
        latest = self.store.get(admin=True)
        self.assertEqual(latest["revision"],backup["revision"]+1)
        self.assertLessEqual(len(latest["workspace"]["baselineGovernance"]["active"]),1)
        self.assertEqual(len(latest["workspace"]["results"]),2)

    def test_other_path_occupies_separate_slot_and_optional_empty(self):
        a,b = fixture_suite(),fixture_suite("S2",route="ASCEND_NATIVE")
        self.seed([a,b],[fixture_run("A",a),fixture_run("B",b)])
        preview=self.preview(["A","B"])
        self.assertEqual(len(preview["groups"]),2)
        state=self.store.baseline(self.command(preview,["A","B"],[self.select(preview,k) for k in ("A","B")]),publisher=True)
        self.assertEqual(len(state["workspace"]["baselineGovernance"]["active"]),2)

    def test_final_cross_group_gate_external_admin_and_certificate_preserved(self):
        a,ra = scan_fixture("A",64)
        b,rb = scan_fixture("B",96)
        c,rc = scan_fixture("C",96,True)
        self.seed([a,b,c],ra+rb+rc)
        self.assertFalse(self.preview([ra[0]["id"]],"final",evidence=EVIDENCE)["groups"])
        first = self.publish(ra[1]["id"],"final",evidence=EVIDENCE)
        prior = first["workspace"]["results"][1]["finalBaseline"]
        other = self.preview([rb[1]["id"]],"final",evidence=EVIDENCE)
        self.assertEqual(other["groups"][0]["current"]["runId"],ra[1]["id"])
        ext = rc[0]["id"]
        preview = self.preview([ext])
        selection = self.select(preview,ext,reason="交接",reviewApproved=True,reviewEvidence="现场记录 QA")
        with self.assertRaises(ForbiddenChange):
            self.store.baseline(self.command(preview,[ext],[selection]),publisher=True)
        preview = self.preview([ext],admin=True)
        with self.assertRaises(ValueError):
            self.store.baseline(self.command(preview,[ext],[{**selection,"reviewEvidence":""}]),admin=True)
        out = self.store.baseline(self.command(preview,[ext],[selection]),admin=True)
        self.assertEqual(out["workspace"]["baselineGovernance"]["active"][0]["kind"],"existing")
        self.assertEqual(out["workspace"]["results"][1]["finalBaseline"],prior)

    def test_dependency_invalidation_archive_restore_without_republication(self):
        s,runs = scan_fixture("A",64)
        self.seed([s],runs)
        self.publish(runs[1]["id"],"final",evidence=EVIDENCE)
        snap=self.store.get(admin=True)
        w=deepcopy(snap["workspace"])
        removed=w["results"].pop(0)
        w["trash"].append({"id":"TR-1","type":"run","payload":{"run":removed}})
        saved=self.store.save(snap["revision"],w,admin=True)
        governance=saved["workspace"]["baselineGovernance"]
        self.assertEqual(governance["active"],[])
        self.assertEqual(governance["events"][-1]["action"],"基线资格失效")
        self.assertEqual(saved["workspace"]["results"][0]["finalBaseline"]["representative_run"],runs[1]["id"])
        w=deepcopy(saved["workspace"])
        w["results"].append(w["trash"][0]["payload"]["run"])
        w["trash"][0]["restoredAt"]="QA"
        result=self.store.save(saved["revision"],w,admin=True)
        self.assertEqual(result["workspace"]["baselineGovernance"]["active"],[])

    def test_withdraw_no_promotion_and_legacy_restore_retains_version(self):
        s=fixture_suite()
        legacy=self.seed([s],[fixture_run("A",s),fixture_run("B",s)])
        first=self.publish("A")
        backup=self.store.get(admin=True)["workspace"]
        legacy["results"][1]["published"]=True
        legacy["results"][1]["publicationKind"]="fixed"
        preview=self.preview(["A"],"withdraw",admin=True)
        picked=self.select(preview,"A",reason="核对后撤销")
        out=self.store.baseline(self.command(preview,["A"],[picked],"withdraw"),admin=True)
        self.assertFalse(out["workspace"]["baselineGovernance"]["active"])
        restored=self.store.save(out["revision"],legacy,admin=True,restore=True)
        gov=restored["workspace"]["baselineGovernance"]
        self.assertFalse(gov["active"])
        self.assertEqual(gov["version"],"baseline_key_v1")
        self.assertEqual(gov["pending"][0]["runId"],"B")
        valid=self.store.save(restored["revision"],backup,admin=True,restore=True)
        self.assertEqual(valid["workspace"]["baselineGovernance"]["active"][0]["runId"],"A")
        self.assertEqual(valid,self.store.save(valid["revision"],backup,admin=True,restore=True))

    def test_migration_waits_for_representative_and_preserves_legacy(self):
        s=fixture_suite()
        legacy_runs=[fixture_run(name,s,published=True,publicationKind="fixed",releaseId="PUB-1") for name in ("A","B")]
        self.seed([s],legacy_runs)
        preview=self.preview(["A"])
        self.assertTrue(preview["requiresMigration"])
        preview=self.preview([],"migrate",admin=True)
        self.assertEqual(len(preview["groups"][0]["candidates"]),2)
        with self.assertRaises(ValueError):
            self.store.baseline(self.command(preview,[],[],"migrate",acknowledgedPending=[]),admin=True)
        out=self.store.baseline(self.command(preview,[],[self.select(preview,"B")],"migrate",acknowledgedPending=[]),admin=True)
        self.assertEqual([entry["runId"] for entry in out["workspace"]["baselineGovernance"]["active"]],["B"])
        self.assertEqual(out["workspace"]["results"],legacy_runs)

    def test_public_guest_and_generic_save_cannot_publish(self):
        s=fixture_suite()
        self.seed([s],[fixture_run("A",s)])
        for role in ({}, {"admin":True}, {"publisher":True}):
            current=self.store.get(**role)
            current["workspace"]["results"][0]["published"]=True
            with self.assertRaises((ForbiddenChange,ValueError)):
                self.store.save(current["revision"],current["workspace"],**role)
        with self.assertRaises(ForbiddenChange):
            self.preview(["A"],"migrate")
        dist=Path(__file__).resolve().parents[1] / "dist"
        for header in ({},{"HTTP_X_PERFORMANCE_LAB_ACCESS":"guest"}):
            statuses=[]
            make_app(self.store,dist)({"REQUEST_METHOD":"POST","PATH_INFO":"/api/baselines",
                "HTTP_HOST":"127.0.0.1","wsgi.input":BytesIO(b"{}"),**header},
                lambda status,_:statuses.append(status))
            self.assertEqual(statuses,["403 Forbidden"])

    def test_stale_transaction_and_rollback_preserve_working_data(self):
        s=fixture_suite()
        self.seed([s],[fixture_run("A",s)])
        preview=self.preview(["A"])
        previous=self.store.get(admin=True)
        from unittest.mock import patch
        with patch.object(self.store,"write",side_effect=sqlite3.OperationalError("QA failure")):
            with self.assertRaises(sqlite3.OperationalError):
                self.store.baseline(self.command(preview,["A"],[self.select(preview,"A")]),publisher=True)
        self.assertEqual(self.store.get(admin=True),previous)

    def test_explicit_report_conflicts_but_average_statistics_do_not_replace_plan(self):
        suite = fixture_suite()
        a = fixture_run("A",suite,values={"qps":.1,"actual_input":8192,"max_concurrency":24,
                                            "ttft_p90":50000,"tpot_p90":88})
        b = fixture_run("B",suite,raw={"planned_concurrency":96})
        self.seed([suite],[a,b])
        preview = self.preview(["A","B"])
        self.assertEqual(preview["groups"][0]["candidates"][0]["runId"],"A")
        self.assertIn("planned_concurrency",preview["blocked"][0]["fields"][0])
        saved = self.publish("A")
        broken = deepcopy(saved["workspace"])
        broken["suites"][0]["rows"][0]["concurrency"] = 32
        with self.assertRaises(ForbiddenChange):
            self.store.save(saved["revision"],broken,admin=True)

    def test_w07_keeps_length_and_probe_eligibility(self):
        a, b = fixture_suite(), fixture_suite("S2")
        for suite, purpose in ((a,"benchmark"),(b,"probe")):
            suite["rows"][0]["maxSequence"] = {"purpose":purpose,"effectiveContext":131072}
        v = {"actual_input":16384,"actual_output":1024,"success_rate":1,"qps":3}
        self.seed([a,b],[fixture_run("valid",a,values=v),fixture_run("truncated",a,values={**v,"actual_output":1000}),
                         fixture_run("probe",b,values=v)])
        plan = self.preview(["valid","truncated","probe"])
        self.assertEqual([candidate["runId"] for group in plan["groups"] for candidate in group["candidates"]],["valid"])
        self.assertEqual({item["runId"] for item in plan["blocked"]},{"truncated","probe"})

if __name__ == "__main__":
    unittest.main()
