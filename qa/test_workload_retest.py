"""An existing W07 scan can be confirmed again after disabling its catalog entry."""
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from wsgiref.simple_server import make_server

from playwright.sync_api import sync_playwright

from test_w07_defaults import change, create
from test_workload_catalog import ROOT, QuietWSGI, WorkspaceStore, go, make_app, open_admin, running, wizard


def check(editor, admin, admin_url, store):
    def hit(action, key=None):
        wizard(editor, action, key)

    go(editor, "design")
    hit("new-draft")
    hit("pick-none")
    editor.locator('[data-v6c="source"][data-key="C13"]').check()
    hit("next")
    hit("next")
    change(editor, "#w-maxSequenceNativeContext", 1048576)
    change(editor, "#w-maxSequenceMAContext", 524288)
    hit("next")
    hit("choose-mode", "slo")
    change(editor, '[data-scan-override="C13"][data-part="max"]', 1)
    hit("next")
    assert editor.evaluate('W.step===5 && W.rows.length===1')
    change(editor, '[data-edit="ttft"]', 120)
    sid = create(editor)[0]
    stored = next(s for s in store.get(admin=True)["workspace"]["suites"] if s["id"] == sid)
    row = stored["rows"][0]
    go(editor, "results")
    hit("open-suite", sid)
    report = {
        "runtime_name": row["name"], "case_id": row["case_id"], "suite_id": sid,
        "run_id": "QA-W07-RUN", "actual_input": row["input_len"], "actual_output": row["output_len"],
        "total_req": row["data_num"], "max_concurrency": row["concurrency"],
        "request_rate": row["request_rate"], "ttft_avg_ms": 3500, "ttft_p90_ms": 3900,
        "tpot_avg_ms": 15, "tpot_p90_ms": 18, "qps": 2.2, "output_tps": 2200,
        "success_rate": 1, "joint_slo_rate": 0.95, "actual_cache_rate": 0, "e2e": 8,
        "max_sequence_truncation": "verified_no_truncation", "max_sequence_evidence": "QA_ONLY",
    }
    editor.locator("#result-file").set_input_files(
        {"name": "QA_W07.json", "mimeType": "application/json", "buffer": json.dumps([report]).encode()})
    editor.wait_for_function("importStage!==null")
    assert editor.evaluate("importStage.preview.some(r=>r.valid)")
    hit("commit-import")
    hit("scan-tab", "analysis")
    assert editor.evaluate("scanAnalysis(scanGroupSelected).groups[0].status") == "数值门禁通过"
    hit("scan-retest")
    old_rows = editor.evaluate("W.rows")
    assert old_rows[0]["inheritGroup"] == row["searchGroup"]

    open_admin(admin, admin_url)
    admin.once("dialog", lambda dialog: dialog.accept())
    admin.locator('[data-workload="disable"][data-key="W07"]').click()
    editor.reload()
    assert editor.evaluate("workloadCatalog().disabled.includes('W07')")
    if not editor.locator("#content [data-v6=next]").count():
        go(editor, "design")
    row_keys = ("case_id","inheritGroup","inheritSignature","input_len","output_len","data_num",
                "concurrency","request_rate","ttft","tpot","repeat","scanPlan","maxSequence")
    after = editor.evaluate("W.rows")
    assert len(after)==1, (after,editor.evaluate("W.step"))
    assert all(after[0].get(key)==old_rows[0].get(key) for key in row_keys)
    assert not editor.evaluate("wlInvalidCases()"),editor.evaluate("wlInvalidCases()")

    hit("next")
    hit("next")
    hit("create-suite")
    ids=editor.evaluate("W.generated")
    assert len(ids)==1,editor.locator("#toast").inner_text()
    new_id=ids[0]
    suites = {s["id"]: s for s in store.get(admin=True)["workspace"]["suites"]}
    saved = suites[new_id]
    assert saved["copyOf"] == sid and saved["rows"][0]["searchGroup"] == row["searchGroup"]
    assert saved["rows"][0]["scanKind"] == "confirm"
    assert saved["rows"][0]["input_len"] == row["input_len"]
    assert suites[sid] == stored
    go(editor, "design")
    hit("new-draft")
    assert not editor.locator('[data-v6c=source][data-key=C13]').count()
    print("PASS disabled W07: existing retest preserves the group and frozen conditions; new selection hidden")


if __name__ == "__main__":
    with TemporaryDirectory() as tmp, sync_playwright() as pw:
        store = WorkspaceStore(Path(tmp) / "retest.sqlite")
        def server(admin):
            return make_server("127.0.0.1",0,make_app(store,ROOT/"dist",admin=admin),handler_class=QuietWSGI)
        with running(server(False)) as workbench, running(server(True)) as admin_url:
            browser = pw.chromium.launch(executable_path=os.environ["PLAYWRIGHT_CHROMIUM_EXECUTABLE"])
            editor, admin = browser.new_page(), browser.new_page()
            for page in (editor, admin):
                page.set_default_timeout(12000)
            editor.goto(workbench)
            check(editor, admin, admin_url, store)
            browser.close()

    from team_acceptance import legacy_team_checks
    legacy_team_checks("work")
