"""V1.0.9.3 acceptance through the browser, isolated Waitress listeners and SQLite."""
import argparse
from contextlib import ExitStack, closing, contextmanager
from copy import deepcopy
import hashlib
from io import BytesIO
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
from tempfile import TemporaryDirectory
from zipfile import ZipFile

from playwright.sync_api import sync_playwright

from test_prefix_ratio import download_bytes, measurement, preview
from test_shared_web import free_ports, ready, stop
from test_workload_catalog import choose_cases
from test_workload_catalog import ROOT, QuietFiles, go, running, wizard
from functools import partial
from http.server import ThreadingHTTPServer

from shared_store import WorkspaceStore

MODEL = "QA 模型 Alpha"
DEVICE = "QA-Device A"
VERSION = "QA.1-RcA"
QUANT = "QA-W8A8"
ENTRY = {
    "model": (MODEL, "QA 模型显示名"),
    "quant": (QUANT, "QA 量化显示名"),
    "device": (DEVICE, "QA 设备显示名"),
    "version": (VERSION, "QA 引擎显示名"),
    "deploy": ("QA 分离拓扑", "QA 双池分离"),
    "product_combination": ("QA 实填产品组合", "QA 产品显示名"),
    "cann": ("QA-CANN-1", "QA CANN 常用版"),
    "driver": ("QA-Driver-1", "QA 驱动常用版"),
    "firmware": ("QA-Firmware-1", "QA 固件常用版"),
}
MANUAL_DRIVER = "QA-Driver-Field"
WORKSPACE = "/api/workspace"
CATALOG = "/api/config-catalog"


def digest(value):
    if not isinstance(value, bytes):
        value = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()
    return hashlib.sha256(value).hexdigest()


def write_json(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


class Evidence:
    def __init__(self, directory, suite):
        self.directory = directory
        self.suite = suite
        self.results = {}
        directory.mkdir(parents=True, exist_ok=True)

    def pass_(self, code, evidence):
        self.results[code] = evidence
        write_json(self.directory / f"{self.suite}_验收收据.json", self.results)
        print("PASS", code, flush=True)

    def image(self, page, name):
        page.screenshot(path=self.directory / name, animations="disabled")


@contextmanager
def actual_service(directory, db, name="service"):
    editor_port, local_port, admin_port, _ = free_ports()
    addresses = tuple(f"http://127.0.0.1:{port}" for port in (editor_port, local_port, admin_port))
    with (directory / f"{name}.log").open("w+b") as log:
        command = [sys.executable, "-B", "-X", "utf8", str(ROOT / "serve_shared.py"),
                   "--db", str(db), "serve", "--editor-port", str(editor_port),
                   "--admin-port", str(local_port), "--catalog-port", str(admin_port)]
        proc = subprocess.Popen(command, cwd=ROOT, stdout=log, stderr=subprocess.STDOUT)
        try:
            for address in addresses:
                ready(address + "/healthz", 200, (proc,))
            yield (*addresses, proc.pid)
        except Exception:
            log.flush()
            log.seek(0)
            print(log.read().decode("utf-8", errors="replace")[-3000:], file=sys.stderr)
            raise
        finally:
            stop(proc)


def new_context(stack, browser, errors):
    context = stack.enter_context(browser.new_context(viewport={"width": 1440, "height": 940},
                                                       accept_downloads=True))
    context.set_default_timeout(9000)

    def track(page):
        page.on("dialog", lambda dialog: dialog.accept())
        page.on("pageerror", lambda error: errors.append(str(error)))

    context.on("page", track)
    return context


def tool(page, action, key=None, scope="#content"):
    control = f'{scope} button[data-config-action="{action}"]'
    if key is not None:
        control += f'[data-key="{key}"]'
    return page.locator(control).first


def add_item(admin, field, value, label=None, *, behavior=None, enabled=True, default=False, action="add", key=None):
    tool(admin, "field", field).click()
    tool(admin, action, key).click()
    admin.locator("#config-value").fill(value)
    admin.locator("#config-label").fill(label or value)
    if behavior:
        admin.locator("#config-behavior").select_option(behavior)
    admin.locator("#config-enabled").set_checked(enabled)
    admin.locator("#config-default").set_checked(default)
    tool(admin, "submit", scope="#drawerfoot").click()
    assert not admin.locator("#config-form-error").is_visible(), admin.locator("#config-form-error").all_inner_texts()
    return admin.locator("#content tr[data-config-id]").filter(has=admin.get_by_text(value, exact=True)).first.get_attribute("data-config-id")


def request_ok(context, base, path=WORKSPACE, *, method="GET", data=None, status=200):
    response = context.request.fetch(base + path, method=method, data=data)
    assert response.status == status, (method, path, response.status, response.text()[:300])
    return response.json()


def wizard_to_object(page, base):
    assert page.goto(base + "/?view=design").ok
    wizard(page, "new-draft")
    choose_cases(page, "C03", "C11")
    wizard(page, "next")
    assert page.evaluate("W.step") == 2


def select_configs(page):
    for field in ("model", "quant", "device"):
        page.locator("#w-" + field).select_option(ENTRY[field][0])
    controls = {}
    for field in ("model", "quant", "device"):
        controls[field] = page.locator("#w-" + field).evaluate("el=>[el.value,el.selectedOptions[0].textContent]")
    wizard(page, "next")
    for field in ("version", "product_combination", "deploy"):
        page.locator("#w-" + field).select_option(ENTRY[field][0])
    for field in ("version", "product_combination", "deploy"):
        controls[field] = page.locator("#w-" + field).evaluate("el=>[el.value,el.selectedOptions[0].textContent]")
    for field in ("cann", "driver", "firmware"):
        raw = MANUAL_DRIVER if field == "driver" else ENTRY[field][0]
        handle = page.locator("#w-" + field)
        handle.fill(raw)
        handle.dispatch_event("change")
        controls[field] = [page.locator("#w-" + field).input_value(),
                           page.locator(f'#config-{field} option').all_inner_texts()]
    return controls


def freeze(page):
    wizard(page, "create-suite")
    assert page.evaluate("W.generated.length > 0"), page.locator("#toast").inner_text()
    return page.evaluate("()=>W.generated.map(suiteOf)")


def open_results(page, suite_id):
    go(page, "results")
    wizard(page, "open-suite", suite_id)


def export_config(page, suite):
    package = download_bytes(page, lambda: wizard(page, "export-package", suite["id"]))
    with ZipFile(BytesIO(package)) as zip:
        conf = zip.read("tests.conf")
        profile = json.loads(zip.read("run_profile.json"))
        manifest = json.loads(zip.read("export_manifest.json"))
    columns = [line.split(",") for line in conf.decode().splitlines()[1:] if line]
    assert len(manifest["conf_fields"]) == 14 and columns and all(len(row) == 14 for row in columns)
    assert profile["config_fingerprint"] == manifest["config_fingerprint"]
    return {"profile":profile,"confRows":len(columns),"confColumns":14,"confSHA256":digest(conf)}


def sql_assets(db):
    with closing(sqlite3.connect(db)) as connection:
        return {name:digest(connection.execute(f"SELECT * FROM {name} ORDER BY position").fetchall())
                for name in ("test_suites", "runs", "import_batches")}


def historic_evidence(old, current):
    evidence = {}
    for key in ("suites","results","imports","trash","audit","baselineReleases"):
        original = old.get(key,[])
        source = {row["id"]:row for row in original}
        after = {row["id"]:row for row in current.get(key,[])}
        retained = {key:after[key] for key in source if key in after}
        assert retained == source, key
        evidence[key] = {"records":len(source),"idSHA256":digest(sorted(source)),
                         "beforeSHA256":digest(source),"afterSHA256":digest(retained)}
    return evidence


def run_config(args, result, browser, stack, errors):
    folder = Path(stack.enter_context(TemporaryDirectory(prefix="perf-lab-v1093-")))
    db = folder / "isolated.sqlite"
    originals = args.workspace.read_bytes()
    original = json.loads(originals.decode("utf-8-sig"))
    store = WorkspaceStore(db)
    seeded = store.save(0,original,admin=True,seed=True)
    assert seeded["workspace"].get("configCatalog") is None
    if not seeded["workspace"].get("baselineGovernance"):
        from uuid import uuid4
        plan = store.baseline({"action":"preview","operation":"migrate"},admin=True)
        store.baseline({"action":"commit","operation":"migrate","revision":plan["revision"],
            "requestId":uuid4().hex,"acknowledgedPending":sorted(item["runId"] for item in plan["blocked"]),
            "choices":[{"runId":group["candidates"][0]["runId"],"expectedReleaseId":None}
                       for group in plan["groups"]]},admin=True)
    first = new_context(stack,browser,errors)
    second = new_context(stack,browser,errors)
    operator, controller, publisher = first.new_page(), second.new_page(), second.new_page()
    public_caller = first
    with actual_service(result.directory,db) as (public,local,admin,process):
        assert controller.goto(local+"/admin.html?view=config").ok
        assert controller.url.startswith(admin) and controller.evaluate("LC_ADMIN && LAB_SHARED.mode==='admin'")
        categories = controller.locator('[data-config-action="field"]').all_inner_texts()
        assert len(categories) == 9
        assert controller.locator('.side [data-key="config"]').count() == 1
        result.pass_("BT01", {"categories":categories,"adminRedirect":controller.url.endswith("?view=config")})
        result.image(controller,"BT01_管理员配置目录.png")

        wizard_to_object(operator,public)
        old_selection = operator.evaluate("({model:W.model,quant:W.quant,device:W.device,version:W.version,deploy:W.deploy})")
        assert list(old_selection.values()) == ["DeepSeek-V4.1-Flash","W4A8C16","Atlas 800I A3","0.32.0.RC1","PD分离"]
        read_only = request_ok(first,public)["workspace"]
        assert sorted(row["value"] for row in read_only["configCatalog"]["items"] if row["field"] == "quant") == sorted(
            ["W4A8C16","W4A8","W4A8C8","W4A4C8","W8A8","W8A8C8"])
        assert not any("note" in row or "source" in row for row in read_only["configCatalog"]["items"])
        assert all(row["field"] not in {"cann","driver","firmware"} for row in read_only["configCatalog"]["items"])
        assert "configCatalog" not in store.get(admin=True)["workspace"]
        result.pass_("BT02", {"defaults":old_selection,"count":len(read_only["configCatalog"]["items"]),
                              "storedBeforeChange":False})

        identifiers = {}
        for field,(value,label) in ENTRY.items():
            identifiers[field] = add_item(controller,field,value,label,behavior="PD分离" if field == "deploy" else None)
        operator.reload()
        received = operator.locator("#w-model option").all_text_contents()
        assert "QA 模型显示名" in received and operator.locator("#w-model").input_value() == old_selection["model"]
        result.pass_("BT03", {"ids":identifiers,"modelOption":received[-1]})

        tool(controller,"field","version").click()
        tool(controller,"add").click()
        controller.locator("#config-value").fill(VERSION)
        tool(controller,"submit",scope="#drawerfoot").click()
        assert "已存在" in controller.locator("#config-form-error").inner_text()
        controller.locator("#config-value").fill("未知")
        tool(controller,"submit",scope="#drawerfoot").click()
        assert "不可填写未知、待定等临时值" in controller.locator("#config-form-error").inner_text()
        tool(controller,"close",scope="#drawerfoot").click()
        copy_id = add_item(controller,"version","QA.1-rca","QA 大小写独立版",action="copy",key=identifiers["version"])
        assert copy_id != identifiers["version"]
        tool(controller,"edit",copy_id).click()
        assert controller.locator("#config-value").is_disabled()
        controller.locator("#config-order").fill("2")
        tool(controller,"submit",scope="#drawerfoot").click()
        assert controller.locator("#content tr[data-config-id]").nth(0).get_attribute("data-config-id") == copy_id
        controller.locator("#config-search").fill("QA 大小写")
        controller.locator('#config-filter button[type="submit"]').click()
        assert controller.locator("#content tr[data-config-id]").count() == 1
        tool(controller,"field","version").click()
        result.pass_("BT04", {"sameValueRejected":True,"placeholderRejected":True,"distinctCaseID":copy_id,"sort":2})

        spare = add_item(controller,"model","QA 删除样例",enabled=False)
        tool(controller,"delete",spare).click()
        assert controller.locator(f'[data-config-id="{spare}"]').count() == 0
        tool(controller,"field","version").click()
        tool(controller,"toggle",copy_id).click()
        assert tool(controller,"delete",copy_id).is_disabled()
        assert not any(row["id"] == copy_id for row in request_ok(first,public)["workspace"]["configCatalog"]["items"])
        result.pass_("BT05", {"deletedNeverOffered":spare,"disabledAndProtected":copy_id})

        tool(controller,"field","model").click()
        tool(controller,"setDefault",identifiers["model"]).click()
        operator.reload()
        assert operator.locator("#w-model").input_value() == old_selection["model"]
        other = new_context(stack,browser,errors).new_page()
        wizard_to_object(other,public)
        assert other.locator("#w-model").input_value() == MODEL
        result.pass_("BT06", {"openDraft":old_selection["model"],"newDraft":MODEL})
        tool(controller,"field","deploy").click()
        tool(controller,"add").click()
        controller.locator("#config-value").fill("QA 无绑定")
        tool(controller,"submit",scope="#drawerfoot").click()
        assert "执行行为" in controller.locator("#config-form-error").inner_text()
        tool(controller,"close",scope="#drawerfoot").click()
        mixed = add_item(controller,"deploy","QA 混部拓扑",behavior="PD混部")

        operator.reload()
        values = select_configs(operator)
        assert values["model"] == list(ENTRY["model"])
        assert values["deploy"][0] == ENTRY["deploy"][0] and "PD分离" in values["deploy"][1]
        operator.locator("#w-deploy").select_option("QA 混部拓扑")
        assert operator.evaluate("W.deploy==='PD混部' && autoName('MA_SERVICE').includes('PDMIX')")
        operator.locator("#w-deploy").select_option(ENTRY["deploy"][0])
        assert operator.evaluate("W.deploy==='PD分离' && autoName('MA_SERVICE').includes('1P1D')")
        invalid = operator.evaluate("""()=>validateRows([{name:'qa'}],{...W,pcards:1,dcards:1}).errors
                                   .some(message=>message.includes('P/D卡数'))""")
        assert invalid
        result.pass_("BT07", {"split":identifiers["deploy"],"mixed":mixed,"unboundRejected":True,"splitCardsChecked":invalid})
        result.image(operator,"BT08_Step03_配置消费.png")

        for _ in range(4):
            wizard(operator,"next")
        assert operator.evaluate("W.step") == 7, operator.locator("#toast").inner_text()
        suites = freeze(operator)
        assert sorted(suite["route"] for suite in suites) == ["ASCEND_NATIVE","MA_SERVICE"]
        assert all(MODEL.replace(" ","") in suite["name"] for suite in suites), [suite["name"] for suite in suites]
        wizard(operator,"next")
        proof = []
        identifiers_by_run = []
        for index,suite in enumerate(suites):
            exported = export_config(operator,suite)
            profile = exported["profile"]
            assert (profile["model_name"],profile["device"],profile["engine_version"],profile["quantization"]) == (MODEL,DEVICE,VERSION,QUANT)
            assert profile["deploy"] == "PD分离" and profile["driver"] == MANUAL_DRIVER
            assert profile["cann"] == ENTRY["cann"][0] and profile["firmware"] == ENTRY["firmware"][0]
            assert profile["product_combination"] == ENTRY["product_combination"][0]
            open_results(operator,suite["id"])
            row = suite["rows"][0]
            assert "新设计候选" in row["origin"]
            reply = dict(measurement(row,"QA_SYNTHETIC_1093_"+str(index)),model=MODEL,device=DEVICE,
                         engine_version=VERSION,quantization=QUANT,product_combination=ENTRY["product_combination"][0],
                         request_rate=row["request_rate"])
            staged = preview(operator,[reply],f"QA_ONLY_V1093_{index}.json")
            assert staged[0]["valid"], staged[0]["errors"]
            wizard(operator,"commit-import")
            saved = operator.evaluate("(id)=>resultsFor(suiteOf(id))[0]",suite["id"])
            assert saved and not saved["published"]
            proof.append({"suite":suite["id"],"route":suite["route"],"version":suite["version"],"run":saved["id"],**exported})
            identifiers_by_run.append(saved["id"])
            go(operator,"design")
        result.pass_("BT08", {"product":ENTRY["product_combination"][0],"selectedVersions":[ENTRY["cann"][0],ENTRY["firmware"][0]],
                              "manualVersion":MANUAL_DRIVER})

        assert publisher.goto(local+"/index.html").ok
        receipts = []
        for item in proof:
            open_results(publisher,item["suite"])
            wizard(publisher,"publish")
            publisher.locator('#drawerfoot button[data-v6="publish-now"]').click()
            assert "基线查询" in publisher.locator("#toast").inner_text()
            run = publisher.evaluate("(id)=>DB.results.find(r=>r.id===id)",item["run"])
            assert run["published"] and run["releaseId"]
            receipts.append({"suite":item["suite"],"run":item["run"],"release":run["releaseId"]})
        viewer = new_context(stack,browser,errors).new_page()
        viewer.goto(public+"/?view=history")
        for item in proof:
            visible = viewer.locator(f'tr[data-t108-row="{item["run"]}"]')
            assert visible.count() == 1 and MODEL in visible.inner_text()
        query_rows = viewer.evaluate("""ids=>Object.fromEntries(v7queryRows().filter(r=>ids.includes(r.key))
         .map(r=>[r.key,{model:r.model,device:r.device,version:r.version,quant:r.quant,product:r.product,deploy:r.deploy}]))""",
         identifiers_by_run)
        assert len(query_rows) == 2 and all(row["device"] == DEVICE for row in query_rows.values())
        view_values = viewer.locator('table[data-t108-id="baseline-query"]').evaluate("""(table,ids)=>{
          const fields=[...table.tHead.rows[0].cells].map(cell=>cell.dataset.t108Field);
          return Object.fromEntries([...table.querySelectorAll('tr[data-t108-row]')]
            .filter(row=>ids.includes(row.dataset.t108Row)).map(row=>[row.dataset.t108Row,Object.fromEntries(
              ['model','device','version','quant','product','deploy'].map(field=>[field,row.cells[fields.indexOf(field)].innerText.trim()]))]));
        }""",identifiers_by_run)
        assert view_values == query_rows, (view_values,query_rows)
        result.image(viewer,"BT09_已发布合成配置_基线查询.png")
        go(viewer,"compare")
        table = viewer.locator('table[data-t108-id="baseline-compare"]')
        for run in identifiers_by_run:
            table.locator(f'input[data-key="{run}"]').check()
        assert viewer.locator(".b7chartviewport svg").count() > 0
        result.image(viewer,"BT09_已发布合成配置_基线对比.png")
        result.pass_("BT09", {"sources":ENTRY,"wizard":values,"publications":receipts,"frozen":proof,
                              "queryRows":query_rows,"queryDisplay":view_values,"evidenceType":"synthetic"})
        write_json(result.directory/"QA_ONLY_导航对账工作区.json",store.get(admin=True)["workspace"])
        go(viewer,"compare")
        viewer.locator('[data-b7="case-compare"]').click()
        assert viewer.locator("#content h1").inner_text()=="双路径对比"
        viewer.goto(public+"/?view=caseCompare&model="+MODEL)
        assert viewer.locator("#content h1").inner_text()=="双路径对比"
        assert viewer.locator("[data-dual-run]:checked").count()==0
        local_draft = publisher.evaluate("()=>{W.notes='QA local draft before matrix';saveDraft();return W.notes}")
        assert local_draft.startswith("QA")
        controller.goto(admin+"/admin.html?view=matrix&case=C03")
        wizard(controller,"matrix-design")
        controller.wait_for_url(local+"/index.html?view=design")
        assert controller.evaluate("W.model===V41 && W.version==='0.32.0.RC1' && W.selected.join()==='C03'")
        assert controller.evaluate("W.notes") != local_draft
        result.pass_("BT10", {"newConfiguration":"新设计候选","matrixHandoff":controller.evaluate(
            "({model:W.model,version:W.version,selected:W.selected})"),"legacyComparisonLink":True})

        controller.goto(admin+"/admin.html?view=config")
        operator.goto(public+"/?view=results")
        wizard(operator,"open-suite",suites[0]["id"])
        operator.locator(f'button[data-rev105="copy"][data-key="{suites[0]["id"]}"]').first.click()
        for _ in range(2):
            wizard(operator,"next")
        third_suite = freeze(operator)[0]
        go(operator,"suites")
        operator.locator(f'button[data-rev105="edit"][data-key="{third_suite["id"]}"]').first.click()
        prior_edit = operator.evaluate("W.model")
        state_before = store.get(admin=True)
        before_tables = sql_assets(db)
        viewer.goto(public+"/?view=design")
        wizard(viewer,"new-draft")
        choose_cases(viewer,"C03","C11")
        wizard(viewer,"next")
        assert viewer.locator("#w-model").input_value() == MODEL
        tool(controller,"field","model").click()
        tool(controller,"edit",identifiers["model"]).click()
        controller.locator("#config-label").fill("QA 修改后标签")
        tool(controller,"submit",scope="#drawerfoot").click()
        assert not controller.locator("#config-form-error").is_visible(), controller.locator("#config-form-error").all_inner_texts()
        tool(controller,"toggle",identifiers["model"]).click()
        viewer.reload()
        assert "QA 模型显示名（原值）" in viewer.locator("#w-model option").all_text_contents()
        assert "重新选择" in viewer.locator("#content").inner_text()
        wizard(viewer,"next")
        assert viewer.evaluate("W.step") == 2
        assert before_tables == sql_assets(db)
        after_catalog = store.get(admin=True)
        same = historic_evidence(state_before["workspace"],after_catalog["workspace"])
        result.pass_("BT11", {"SQL":before_tables,"existing":same,
                              "frozenFingerprints":{row["suite"]:row["profile"]["config_fingerprint"] for row in proof}})
        result.pass_("BT15", {"oldDraftValue":viewer.evaluate("W.model"),
                              "sameIDRemovedFromOptions":identifiers["model"],
                              "publicRevision":request_ok(first,public)["revision"]})

        operator.locator('input[data-edit="seed"]').first.fill("1903")
        operator.locator('input[data-edit="seed"]').first.dispatch_event("change")
        wizard(operator,"next")
        assert operator.evaluate("W.model") == prior_edit
        tool(operator,"keep-history").click()
        for _ in range(2):
            wizard(operator,"next")
        assert operator.evaluate("W.step") == 7
        operator.locator("#edit105-reason").fill("QA revision with retained original model")
        operator.locator('button[data-rev105="save"]').click()
        edited = operator.evaluate("(id)=>suiteOf(id)",third_suite["id"])
        assert edited["version"] == "1.1", operator.locator("#toast").inner_text()
        assert edited["profile"]["model"] == edited["revisions"][0]["snapshot"]["profile"]["model"] == MODEL
        versioned = store.get(admin=True)["workspace"]["configCatalogBindings"][third_suite["id"]]
        assert versioned["1.1"]["fields"]["model"]["kind"] == "history"
        open_results(operator,suites[0]["id"])
        operator.locator(f'button[data-rev105="copy"][data-key="{suites[0]["id"]}"]').first.click()
        assert operator.evaluate("W.model") == MODEL
        wizard(operator,"next")
        assert operator.evaluate("W.step") == 5 and tool(operator,"keep-history").count() == 0
        result.pass_("BT12", {"retainedEdit":prior_edit,"editVersion":edited["version"],"byVersion":versioned,
                              "copyNeedsExplicitReselection":True})
        viewer.goto(public+"/?view=history")
        assert viewer.locator(f'tr[data-t108-row="{identifiers_by_run[0]}"]').count() == 1
        viewer.locator('[data-b7sel="h"][data-k="model"]').select_option(MODEL)
        viewer.locator('[data-b7="query"]').click()
        assert viewer.evaluate("(m)=>v7queryRows().length===2&&v7queryRows().every(r=>r.model===m)",MODEL)
        result.pass_("BT13", {"stillQueryable":identifiers_by_run,"model":MODEL})

        current = request_ok(second,admin)
        control_revision = current["revision"]
        forbidden = []
        for url,label in ((public,"shared"),(local,"local-workbench")):
            request_ok(public_caller,url,CATALOG,method="POST",
                       data={"revision":control_revision,"operation":"setDefault","id":identifiers["version"]},status=403)
            current_projection = request_ok(public_caller,url)
            altered = deepcopy(current_projection)
            altered["workspace"]["configCatalog"]["items"] = []
            request_ok(public_caller,url,method="PUT",data=altered,status=403)
            request_ok(public_caller,url,method="PUT",data={**current_projection,"restore":True},status=403)
            forbidden.append({"role":label,"catalogPOST":403,"workspacePUT":403,"workspaceRestore":403})
        assert first.request.get(public+"/admin.html").status == 404
        assert request_ok(second,admin) == current
        result.pass_("BT16", {"responses":forbidden,"publicAdminPage":404,"equalAfterDenials":True,"revision":control_revision})

        after = request_ok(second,admin,CATALOG,method="POST",data={
            "revision":control_revision,"operation":"setDefault","id":identifiers["version"]})
        assert after["revision"] == control_revision+1
        request_ok(second,admin,CATALOG,method="POST",data={
            "revision":control_revision,"operation":"setDefault","id":identifiers["device"]},status=409)
        current_after=request_ok(second,admin)
        assert {key:current_after[key] for key in ("revision","workspace")} == after
        good = sql_assets(db)
        original_restore = after["workspace"]
        assert historic_evidence(original,original_restore)
        assert digest(args.workspace.read_bytes()) == digest(originals)
        events = [row for row in original_restore["audit"] if row.get("catalogField")]
        assert events and all(row["ids"] and "before" in row and "after" in row for row in events)
        assert [row for row in original_restore["audit"] if row["id"] in {old["id"] for old in original.get("audit",[])}] == original.get("audit",[])
        result.pass_("BT18", {"originalWorkspaceSHA256":digest(originals),"historicalRecords":historic_evidence(original,original_restore),
                              "newConfigAudit":len(events),"auditLast":events[-1]})
        controller.goto(admin+"/admin.html?view=review")
        payload = download_bytes(controller,lambda:wizard(controller,"backup"))
        assert json.loads(payload) == original_restore
        sqlite_copy = folder / "standalone-backup.sqlite"
        store.backup(sqlite_copy)
        assert sql_assets(sqlite_copy) == good and WorkspaceStore(sqlite_copy).get(admin=True) == after
        for name,data in (("invalid",{"version":6,"seq":0,"suites":[],"results":[],"configCatalog":None}),
                          ("old",original),("empty",{**original,"configCatalog":{"version":1,"revision":0,"items":[],"defaults":{}}}),
                          ("new",original_restore),("repeat",original_restore)):
            if not controller.locator("#overlay").evaluate("node=>node.classList.contains('open')"):
                wizard(controller,"restore")
            file={"name":name+".json","mimeType":"application/json","buffer":json.dumps(data,ensure_ascii=False).encode()}
            if name=="invalid":
                controller.locator("#restore-file").set_input_files(file)
                controller.wait_for_function("document.querySelector('#toast').textContent.includes('恢复失败')")
            else:
                with controller.expect_response(lambda response:response.url.endswith(WORKSPACE)
                                                and response.request.method=="PUT") as restored:
                    controller.locator("#restore-file").set_input_files(file)
                assert restored.value.status==200, restored.value.text()
                controller.wait_for_function("!document.querySelector('#overlay').classList.contains('open')")
            receipt = store.get(admin=True)
            if name=="invalid":
                assert receipt == after
            elif name=="old":
                assert "configCatalog" not in receipt["workspace"]
                assert request_ok(first,public)["workspace"]["configCatalog"]["items"]
            elif name=="empty":
                assert not request_ok(first,public)["workspace"]["configCatalog"]["items"]
            else:
                previous_authority = original_restore["baselineGovernance"]
                restored_authority = receipt["workspace"]["baselineGovernance"]
                assert {k:v for k,v in receipt["workspace"].items() if k!="baselineGovernance"} == {
                    k:v for k,v in original_restore.items() if k!="baselineGovernance"}
                assert {k:v for k,v in restored_authority.items() if k!="events"} == {
                    k:v for k,v in previous_authority.items() if k!="events"}
                assert {event["id"] for event in previous_authority["events"]} <= {
                    event["id"] for event in restored_authority["events"]}
                if name=="new":
                    restored_revision = receipt["revision"]
                    restored_workspace = receipt["workspace"]
                else:
                    assert receipt["revision"] == restored_revision
                    assert receipt["workspace"] == restored_workspace
        assert sql_assets(db) == good and args.workspace.read_bytes() == originals
        with closing(sqlite3.connect(sqlite_copy)) as connection:
            integrity = connection.execute("PRAGMA integrity_check").fetchone()[0]
            assert integrity == "ok" and not connection.execute("PRAGMA foreign_key_check").fetchall()
        result.pass_("BT17", {"restoreCases":["invalid","old","empty","new","repeat"],"newBackupSHA256":digest(payload),
                              "sqliteBackupIntegrity":integrity,"idempotentRevision":restored_revision})
    with actual_service(result.directory,db,"restart") as (public,_local,admin,restarted):
        new = new_context(stack,browser,errors)
        assert request_ok(new,admin)["workspace"] == restored_workspace
        fresh = new.new_page()
        fresh.goto(public+"/?view=design")
        choose_cases(fresh,"C03","C11")
        wizard(fresh,"next")
        assert MODEL not in fresh.locator("#w-model option").evaluate_all("options=>options.map(option=>option.value)")
        result.pass_("BT14", {"originalPID":process,"restartedPID":restarted,"staleWriteHTTP":409,
                              "persistedRevision":request_ok(new,admin)["revision"],"reopenedSQLite":True})
    return original_restore


def run_offline(args,result,browser,stack,errors):
    base=stack.enter_context(running(ThreadingHTTPServer(("127.0.0.1",0),partial(QuietFiles,directory=str(ROOT/"dist")))))
    context=new_context(stack,browser,errors)
    editor,operator=context.new_page(),context.new_page()
    original=json.loads(args.workspace.read_text(encoding="utf-8-sig"))
    operator.goto(base)
    operator.evaluate("data=>localStorage.setItem(STORAGE,JSON.stringify(data))",original)
    wizard_to_object(operator,base)
    opened=operator.locator("#w-model").input_value()
    editor.goto(base+"/admin.html?view=config")
    before=editor.evaluate("JSON.parse(localStorage.getItem(STORAGE))")
    identifier=add_item(editor,"model","QA-offline-default",default=True)
    operator.wait_for_function("(id)=>DB.configCatalog?.items.some(item=>item.id===id)",arg=identifier)
    assert operator.locator("#w-model").input_value()==opened
    proof=historic_evidence(before,editor.evaluate("JSON.parse(localStorage.getItem(STORAGE))"))
    operator.reload()
    assert operator.locator("#w-model").input_value()==opened
    wizard_to_object(operator,base)
    assert operator.locator("#w-model").input_value()=="QA-offline-default"
    for item_id in editor.evaluate("configItems('model',true).map(item=>item.id)"):
        tool(editor,"toggle",item_id).click()
    operator.wait_for_function("configItems('model',true).length===0")
    assert "暂无可用选项" in operator.locator("#content").inner_text() or "重新选择" in operator.locator("#content").inner_text()
    wizard_to_object(operator,base)
    wizard(operator,"next")
    assert operator.evaluate("W.step===2&&W.model===''")
    assert "暂无可用选项" in operator.locator("#toast").inner_text()
    write_json(result.directory/"BT14_离线多标签收据.json",{
        "defaultID":identifier,"previousDraft":opened,"newDraft":"QA-offline-default",
        "noEnabledItemBlocked":True,"assets":proof,
    })
    print("PASS offline multi-tab sync, restart/reload, no-enabled-option gate and raw assets",flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workspace",type=Path,required=True)
    parser.add_argument("--output",type=Path,default=ROOT/"qa"/"output"/"v1093")
    parser.add_argument("--offline-only",action="store_true")
    args = parser.parse_args()
    result = Evidence(args.output,"BT")
    with ExitStack() as stack:
        playwright = stack.enter_context(sync_playwright())
        browser = stack.enter_context(playwright.chromium.launch(executable_path=os.environ.get("PLAYWRIGHT_CHROMIUM_EXECUTABLE")))
        errors = []
        if args.offline_only:
            run_offline(args,result,browser,stack,errors)
            assert not errors,errors
            return
        state = run_config(args,result,browser,stack,errors)
        assert not errors,errors
        # Local intermediate for the isolated before/after navigation suite.
        write_json(args.output/"QA_ONLY_导航对账工作区.json",state)
    assert set(result.results) == {f"BT{index:02d}" for index in range(1,19)}
    print("PASS no browser errors; BT01–BT18 verified in the isolated clone",flush=True)


if __name__ == "__main__":
    main()
