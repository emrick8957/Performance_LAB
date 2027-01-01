"""Run the catalog compatibility package against the candidate's SQLite contract."""
import argparse
from copy import deepcopy
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]


def rollback_probe(root, db, suite_id):
    sys.path[:0] = [str(root), str(Path(__file__).resolve().parent)]
    import serve_shared
    import shared_store
    from shared_store import ForbiddenChange, InvalidWorkspace, WorkspaceStore, validate_workspace
    from test_workload_catalog import open_admin
    from test_w07_rollback import service, probe

    assert all(Path(module.__file__).resolve().parent == root for module in (shared_store, serve_shared))
    store = WorkspaceStore(db)
    start = store.get(admin=True)
    state = start["workspace"]
    validate_workspace(state)
    directory = state["workloadCatalog"]

    with service(root, store, admin=True) as url, sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path=os.environ["PLAYWRIGHT_CHROMIUM_EXECUTABLE"])
        page = browser.new_page()
        open_admin(page, url)
        legacy = "V1.1.17-compat" in page.title()
        if legacy:
            assert "仅可查看" in page.locator("#content").inner_text()
            assert not page.locator("#content [data-workload]").count()
        else:
            assert "V1.3.8-compat" in page.title()
            assert page.locator('#content [data-workload="edit"][data-key="W08"]').count() == 1
        assert "QA deleted workload" not in page.locator("#content").inner_text()
        assert page.locator("#content tbody tr").first.locator("td").first.inner_text() == "W08"
        browser.close()

    if not legacy:
        # This reader only supports P90. It must omit historical mixed
        # policies without renumbering or rewriting them.
        current = store.scene_limits(history=True)
        assert [v["revision"] for v in current["history"]] == [2, 0]
        assert all(len(v["limits"]) == 4 for v in current["history"])
        assert current["limits"] == shared_store.SCENE_DEFAULTS
        print("PASS P90 rollback skips mixed history without renumbering")

    enabled = deepcopy(state)
    enabled["workloadCatalog"]["disabled"].remove("W09")
    added = deepcopy(state)
    added["workloadCatalog"]["definitions"].append(dict(directory["definitions"][0],
        id="W10", name="QA new workload", caseIds=["C19", "C20"]))
    ordered = deepcopy(added)
    ordered["workloadCatalog"]["displayOrder"].append("W10")
    stale_backup = deepcopy(state)
    for field in ("displayOrder", "tagsById", "deletedIds"):
        del stale_backup["workloadCatalog"][field]
    changed_pressure = deepcopy(state)
    changed_pressure["fixedPressureCatalog"]["changes"].append(
        dict(workloadId="W08", revision=2, default_data_num=128, default_concurrency=16, default_request_rate=1))
    for submitted, restore, errors in (
        (enabled, False, (InvalidWorkspace, ForbiddenChange)),
        (added, False, (InvalidWorkspace, ForbiddenChange)),
        (ordered, False, (ForbiddenChange,)),
        (stale_backup, True, (ForbiddenChange,) if legacy else (InvalidWorkspace,)),
        (changed_pressure, False, (ForbiddenChange,)),
    ):
        try:
            # The historical read-only package blocked even administrators.
            # V1.3.8 supports catalog editing, so verify ordinary writer isolation
            # and the admin guard against restores that would lose tombstones.
            store.save(start["revision"], submitted, admin=legacy or restore, restore=restore)
        except errors:
            assert store.get(admin=True) == start
        else:
            raise AssertionError("rollback must preserve the existing catalog and pressure revisions")

    probe(root, db, suite_id, "rollback")
    after = store.get(admin=True)["workspace"]
    assert after["workloadUsageHistory"] == state["workloadUsageHistory"]
    assert after["workloadCatalog"] == directory
    assert after["fixedPressureCatalog"] == state["fixedPressureCatalog"]
    print("PASS rollback UI and API keep the catalog, delete flags, history, order and pressure; ordinary write saved")


def run(rollback):
    sys.path.insert(0, str(ROOT))
    from shared_store import SCENE_DEFAULTS, SCENE_STATS, WorkspaceStore, empty_workspace, validate_workspace
    from test_shared_store import suite

    with TemporaryDirectory() as tmp:
        db = Path(tmp) / "workload.sqlite"
        store = WorkspaceStore(db)
        state = empty_workspace()
        state["suites"] = [suite()]
        entry = dict(revision=1, input=4096, output=1024, ttft=4, prefix_ratio=0,
                     conditions="", phases=["完整PD"], source_type="USER_INPUT")
        state["workloadCatalog"] = dict(
            version=1, definitions=[
                dict(entry, id="W08", name="QA retained workload", caseIds=["C15","C16"]),
                dict(entry, id="W09", name="QA deleted workload", caseIds=["C17","C18"]),
            ], disabled=["W09"], deletedIds=["W09"],
            displayOrder=["W08", *[f"W{i:02d}" for i in range(1,8)]], tagsById={"W08":["QA workload"]})
        state["workloadUsageHistory"] = ["W08"]
        state["fixedPressureCatalog"] = dict(version=1, changes=[
            dict(workloadId="W08", revision=1, default_data_num=96, default_concurrency=8, default_request_rate=0)])
        initial = store.save(0,state,admin=True,seed=True)
        mixed = dict(SCENE_DEFAULTS, **SCENE_STATS)
        mixed["fastFStat"] = "avg"
        published = store.publish_scene_limits(dict(revision=0, versionId="default", limits=mixed))
        restored = store.publish_scene_limits(dict(revision=1, versionId=published["versionId"],
                                                   restoreFrom=0, restoreVersionId="default"))
        sid = state["suites"][0]["id"]
        subprocess.run([sys.executable, "-B", "-X", "utf8", __file__, str(rollback),
                        "--probe-db", str(db), "--suite", sid], check=True, timeout=90)
        assert store.scene_limits(history=True) == restored
        again_mixed = store.publish_scene_limits(dict(revision=2, versionId=restored["versionId"],
                                                      restoreFrom=1, restoreVersionId=published["versionId"]))
        assert again_mixed["limits"] == mixed
        print("PASS re-upgrade retains mixed history and restores the exact policy")
        candidate = store.get(admin=True)
        assert candidate["revision"]==initial["revision"]+1
        again = candidate["workspace"]
        validate_workspace(again)
        assert again["suites"][0]["remark"] == "rollback"
        again["suites"][0]["remark"] = "upgrade"
        saved = store.save(candidate["revision"],again,admin=True)
        assert saved["workspace"]["suites"][0]["remark"] == "upgrade"
        for key in ("workloadCatalog","workloadUsageHistory","fixedPressureCatalog","results","imports","baselineReleases"):
            assert saved["workspace"][key] == initial["workspace"][key]
        print("PASS newer app reopens the SQLite workspace and accepts a normal save after rollback")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("rollback",type=Path)
    parser.add_argument("--probe-db",type=Path)
    parser.add_argument("--suite")
    args = parser.parse_args()
    if args.probe_db:
        rollback_probe(args.rollback.resolve(),args.probe_db,args.suite)
    else:
        run(args.rollback.resolve())
