"""Exercise writes across a W07 upgrade, application rollback and re-upgrade.

The parent creates synthetic SQLite copies with the candidate UI. Each child
imports just one server tree so the module cache cannot disguise a stale reader.
"""
from contextlib import contextmanager
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from threading import Thread
from urllib.request import build_opener, ProxyHandler, Request
from wsgiref.simple_server import make_server, WSGIRequestHandler

from playwright.sync_api import sync_playwright


ROOT = Path(__file__).resolve().parents[1]


class Quiet(WSGIRequestHandler):
    def log_message(self, *args):
        pass


@contextmanager
def service(root, store, admin=False):
    from serve_shared import make_app
    with make_server("127.0.0.1", 0, make_app(store, root / "dist", admin=admin),
                     handler_class=Quiet) as server:
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            yield f"http://127.0.0.1:{server.server_port}"
        finally:
            server.shutdown()
            thread.join()


def probe(root, db, suite_id, note):
    sys.path.insert(0, str(root))
    import shared_store
    import serve_shared
    for module in (shared_store, serve_shared):
        assert Path(module.__file__).resolve().parent == root
    store = shared_store.WorkspaceStore(db)
    before = store.get(admin=True)["workspace"]
    shared_store.validate_workspace(before)
    with service(root, store) as base:
        url = base + "/api/workspace"
        client = build_opener(ProxyHandler({}))
        with client.open(url, timeout=10) as response:
            data = json.load(response)
        state = data["workspace"]
        target = next(s for s in state["suites"] if s["id"] == suite_id)
        target["remark"] = note
        payload = dict(revision=data["revision"], workspace=state)
        request = Request(url, data=json.dumps(payload).encode(), method="PUT",
                          headers={"Content-Type": "application/json"})
        with client.open(request, timeout=10) as response:
            assert response.status == 200
            assert json.load(response)["revision"] == data["revision"] + 1
        if note == "rollback":
            with sync_playwright() as pw, pw.chromium.launch(
                    executable_path=os.environ["PLAYWRIGHT_CHROMIUM_EXECUTABLE"]) as browser:
                page = browser.new_page()
                errors = []
                page.on("pageerror", lambda e: errors.append(str(e)))
                page.goto(base)
                assert page.evaluate("id => suiteOf(id).remark", suite_id) == note
                assert page.evaluate("""() => {
                    pressureIndex(DB);
                    const r = {ttft:null,ref_ttft:7,sloSource:{version:1}};
                    return executionTarget(r,'ttft') === null &&
                        executionTarget({ttft:null,ref_ttft:7},'ttft') === 7;
                }""")
                assert not errors, errors
    after = shared_store.WorkspaceStore(db).get(admin=True)["workspace"]
    next(s for s in before["suites"] if s["id"] == suite_id)["remark"] = note
    for key in ("suites", "fixedPressureCatalog", "workloadCatalog", "results", "imports",
                "configCatalogBindings", "baselineGovernance", "baselineReleases", "trash"):
        assert before.get(key) == after.get(key), key


def run(rollback):
    sys.path[:0] = [str(ROOT), str(ROOT / "qa")]
    from test_w07_defaults import (WorkspaceStore, defaults, design, create, open_admin,
                                   go, hit)
    with TemporaryDirectory() as directory, sync_playwright() as pw, pw.chromium.launch(
            executable_path=os.environ["PLAYWRIGHT_CHROMIUM_EXECUTABLE"]) as browser:
        folder = Path(directory)
        seed = WorkspaceStore(folder / "seed.sqlite")

        def ordinary(store, keys):
            with service(ROOT, store) as base, browser.new_context() as context:
                page = context.new_page()
                page.on("dialog", lambda d: d.accept())
                page.goto(base)
                go(page, "design")
                hit(page, "new-draft")
                assert not page.evaluate("W.selected")
                for key in keys:
                    page.locator(f'input[data-v6c="source"][data-key="{key}"]').check()
                for _ in range(3):
                    hit(page, "next")
                hit(page, "choose-mode", "fixed")
                hit(page, "next")
                assert page.evaluate("W.rows.map(r=>r.source_id)") == keys
                return create(page)[0]

        suite_id = ordinary(seed, ["C01"])
        for case in ("unchanged", "ordinary", "C13", "defaults"):
            db = folder / (case + ".sqlite")
            seed.backup(db)
            store = WorkspaceStore(db)
            if case == "ordinary":
                ordinary(store, ["C03", "C11"])
            elif case == "C13":
                with service(ROOT, store) as base, browser.new_context() as context:
                    page = context.new_page()
                    page.on("dialog", lambda d: d.accept())
                    page.goto(base)
                    rows = design(page, ["C13"], "fixed")
                    assert rows[0]["pressureSource"]["kind"] == "workloadDefault"
                    assert rows[0]["data_num"] == 8
                    create(page)
            elif case == "defaults":
                with service(ROOT, store, True) as base, browser.new_context() as context:
                    page = context.new_page()
                    page.on("dialog", lambda d: d.accept())
                    open_admin(page, base)
                    defaults(page, 120, 24)
                state = store.get(admin=True)["workspace"]
                assert state["fixedPressureCatalog"]["changes"][-1]["workloadId"] == "W07"
                assert state["workloadCatalog"]["dynamicDefaults"][-1]["ttft"] == 120
            for root, note in ((rollback, "rollback"), (ROOT, "upgrade")):
                subprocess.run([sys.executable, "-B", "-X", "utf8", __file__, "--probe",
                                root, db, suite_id, note], check=True, timeout=45)
            print("PASS W07 rollback", case, "GET, PUT, reopen, frozen data and re-upgrade")


if __name__ == "__main__":
    if sys.argv[1] == "--probe":
        probe(Path(sys.argv[2]).resolve(), Path(sys.argv[3]), sys.argv[4], sys.argv[5])
    else:
        run(Path(sys.argv[1]).resolve())
