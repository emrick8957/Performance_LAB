"""Isolated acceptance for copying frozen execution rows and changing test paths."""
import argparse
from contextlib import ExitStack
from functools import partial
from http.server import ThreadingHTTPServer
from io import BytesIO
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile

from playwright.sync_api import sync_playwright

from test_prefix_ratio import download_bytes, measurement, preview
from test_v1093_config import Evidence, WorkspaceStore, actual_service, digest, historic_evidence, request_ok, write_json
from test_workload_catalog import ROOT, QuietFiles, go, running, wizard

SOURCE = "QA-1094-SOURCE"
NATIVE = "ASCEND_NATIVE"
MA = "MA_SERVICE"
MANAGED = ("input_len", "output_len", "data_num", "concurrency", "request_rate")
SNAPSHOT = """({fields:[...CONF_FIELDS,'case_id','source_id','phase','ttft','tpot','ref_ttft','ref_tpot',
             'workloadId','workloadRevision','evaluationTargets','derived','origin','scanAxis',
             'scanKey','scanPlan','maxSequence'], rows:W.rows, paths:W.paths, step:W.step, confirmed:W.confirmed})"""

CREATE_FIXTURE = """([kind,id,n])=>{
  const saved=W;
  W=defaultDraft();
  W.paths=['ASCEND_NATIVE'];
  if(kind==='fixed'){
    W.nativeUrl='https://native.invalid/infer';
    W.maCredential='QA_MA_CREDENTIAL_REF';
  }
  W.mode=kind==='slo'?'slo':'fixed';
  W.selected=kind==='max'?['C13']:['C03','C04','C11','C12'];
  W.maxSequenceNativeContext=524288;
  const version=kind==='max'?'V0.5':'V0.4';
  const base=selectedBase();
  const rows=Array.from({length:n},(_,i)=>{
    const row=mkrow(base[i%base.length]);
    row.ecid=id+'-EC-'+(i+1);
    if(kind==='max')return row;
    row.name='QA_1094_'+(i+1);
    row.data_num=512+i;
    row.concurrency=kind==='slo'?16+4*Math.floor(i/base.length):16+i;
    row.request_rate=kind==='slo'?0:i/10;
    row.seed=700+(kind==='slo'?i%base.length:i);
    row.repeat=2+i%3;
    row.derived=i%2===0;
    row.workloadRevision=i%2+1;
    row.evaluationTargets=[{case_id:row.case_id,ttft:row.ttft,tpot:row.tpot}];
    if(kind==='slo')Object.assign(row,{scanKey:row.case_id,scanAxis:'concurrency',
      scanRound:3,scanKind:'confirm',scanPlan:{min:16,max:32,step:4},
      searchGroup:'QA-ORIGINAL-GROUP-'+row.case_id,inheritGroup:'QA-PRIOR-GROUP',inheritSignature:'QA-OLD-SIGNATURE'});
    if(kind==='pending')delete row.seed;
    return row;
  });
  const suite={id,name:id,version:'1.0',group:id+'-SG',route:'ASCEND_NATIVE',standard:'Unified',
    standardVersion:version,profile:{...profileFromDraft(),prefixContract:PREFIX_CONTRACT},created:'2026-12-08T00:00:00Z',
    exported:false,copyOf:null,rows};
  W=saved;
  return suite;
}"""


def new_page(stack, browser, errors, dialogs):
    context = stack.enter_context(browser.new_context(viewport={"width": 1440, "height": 960}, accept_downloads=True))
    context.set_default_timeout(9000)
    page = context.new_page()
    page.on("pageerror", lambda error: errors.append(str(error)))
    page.on("dialog", lambda dialog: dialog.accept() if not dialogs or dialogs.pop(0) else dialog.dismiss())
    return page


def install(page, base, history, kind="fixed", count=26):
    page.goto(base)
    page.evaluate("state=>localStorage.setItem(STORAGE,JSON.stringify(state))", history)
    page.goto(base+"/index.html?view=suites")
    suite = page.evaluate(CREATE_FIXTURE, [kind, SOURCE, count])
    page.evaluate("""suite=>{DB.suites.push(suite);saveDraft();render();}""", suite)
    return suite


def snapshot(page):
    return page.evaluate(SNAPSHOT)


def projection(rows, fields):
    return [{field: row.get(field) for field in fields} for row in rows]


def select_path(page, path, selected):
    page.locator('[data-v6c="path"][data-key="'+path+'"]').set_checked(selected)


def fill(page, field, value):
    node = page.locator("#w-"+field)
    node.fill(str(value))
    node.dispatch_event("change")


def jump(page, step):
    page.locator('#content .design-steps button[data-key="'+str(step)+'"]').click()


def confirm_suite(page):
    assert page.evaluate("W.step") == 5
    wizard(page,"next")
    wizard(page,"next")
    assert page.evaluate("W.step===7&&W.confirmed"), page.locator("#toast").inner_text()
    wizard(page,"create-suite")
    assert page.evaluate("W.generated.length"), page.locator("#toast").inner_text()
    return page.evaluate("W.generated.map(suiteOf)")


def download_conf(page, suite, out):
    assert page.evaluate("W.step") == 8
    payload = download_bytes(page,lambda:wizard(page,"export-package",suite["id"]))
    with ZipFile(BytesIO(payload)) as package:
        conf = package.read("tests.conf")
        profile = json.loads(package.read("run_profile.json"))
        fields = json.loads(package.read("export_manifest.json"))["conf_fields"]
    assert len(fields)==14
    lines = conf.decode().splitlines()
    assert len(lines)==len(suite["rows"])+1
    expected = [
        ",".join("" if row.get(key) is None else json.dumps(row[key]) if isinstance(row[key],bool) else str(row[key])
                 for key in fields) for row in suite["rows"]
    ]
    assert lines[1:]==expected
    assert all(len(line.split(","))==14 for line in lines[1:])
    path = out/(suite["route"]+"_tests.conf")
    path.write_bytes(conf)
    archive = out/(suite["route"]+"_配置包.zip")
    archive.write_bytes(payload)
    assert profile["suite_id"]==suite["id"] and profile["route"]==suite["route"]
    return {"archive":archive.name,"archiveSHA256":digest(payload),"suite":suite["id"],"path":suite["route"],"rows":len(lines)-1,"columns":len(fields),"sha256":digest(conf),
            "fingerprint":profile["config_fingerprint"]}


def run_fixed(page, base, history, receipt):
    # Copying must work with all original assets in an already governed offline workspace.
    original=install(page,base,{**history,"baselineGovernance":None})
    page.evaluate("""()=>{
      const state=baselineEmpty();
      state.pending=DB.results.filter(run=>run.published).map(run=>({runId:run.id,fields:['QA fixture legacy run']}));
      localStorage.setItem(BASELINE_STORAGE,JSON.stringify(state));
      baselineUseOfflineStore();
    }""")
    go(page,"results")
    wizard(page,"open-suite",SOURCE)
    report = measurement(original["rows"][0],"QA_SYNTHETIC_1094_ORIGINAL_RUN")
    staged = preview(page,[report],"QA_ONLY_original_1094.json")
    assert staged[0]["valid"], staged[0]["errors"]
    wizard(page,"commit-import")
    wizard(page,"publish")
    page.locator('#drawerfoot [data-v6="publish-now"]').click()
    page.wait_for_function("id=>isBaselinePublished103(resultsFor(suiteOf(id))[0])",arg=SOURCE)
    source_run = page.evaluate("(id)=>resultsFor(suiteOf(id))[0]",SOURCE)
    source_release = page.evaluate("id=>baselineEntry103(DB.results.find(run=>run.id===id))?.releaseId",source_run["id"])
    assert source_release
    go(page,"suites")
    before=page.evaluate("JSON.parse(JSON.stringify(DB))")
    fingerprints=page.evaluate("Object.fromEntries(DB.suites.map(s=>[s.id,configFingerprint105(s)]))")
    wizard(page,"clone-suite",SOURCE)
    copied=snapshot(page)
    expected=projection(original["rows"],copied["fields"])
    assert copied["step"]==5 and projection(copied["rows"],copied["fields"])==expected
    receipt.pass_("AT01",{"count":len(copied["rows"]),"source":SOURCE,"fields":copied["fields"]})
    assert len({row["case_id"] for row in copied["rows"]})<26
    assert [row["name"] for row in copied["rows"]]==[row["name"] for row in original["rows"]]
    receipt.pass_("AT04",{"runs":len(copied["rows"]),"distinctCases":len({row["case_id"] for row in copied["rows"]})})
    jump(page,4)
    select_path(page,MA,True)
    assert snapshot(page)["rows"]==copied["rows"]
    receipt.pass_("AT02",{"paths":snapshot(page)["paths"],"rowsSHA256":digest(copied["rows"])})
    assert "已继承用例 · 每路径 26 条 · 已选 2 条路径 · 预计共 52 条" in page.locator(".wizardbody").inner_text()
    receipt.pass_("AT07",{"perPath":26,"paths":2,"total":52})
    receipt.image(page,"AT07_双路径数量.png")
    select_path(page,MA,False)
    assert snapshot(page)["rows"]==copied["rows"]
    select_path(page,MA,True)
    select_path(page,NATIVE,False)
    assert snapshot(page)["rows"]==copied["rows"] and snapshot(page)["paths"]==[MA]
    select_path(page,NATIVE,True)
    receipt.pass_("AT03",{"cancelAndSwitchKeepRows":True})
    wizard(page,"next")
    edit=page.locator('input[data-edit="data_num"]').first
    edit.fill("903")
    edit.dispatch_event("change")
    edited=snapshot(page)
    assert edited["rows"][0]["data_num"]==903
    jump(page,4)
    select_path(page,MA,False)
    select_path(page,MA,True)
    wizard(page,"next")
    assert snapshot(page)["rows"]==edited["rows"]
    receipt.pass_("AT05",{"firstN":903,"paths":snapshot(page)["paths"]})
    jump(page,4)
    assert not page.locator('#w-nativeUrl,#w-maUrl,#w-maCredential,#w-nativeCredential,#w-cacheMethod').count()
    jump(page,2)
    page.locator("#w-model").select_option("DeepSeek-V4-Flash")
    page.locator("#w-quant").select_option("W8A8")
    page.locator("#w-device").select_option("Atlas 650")
    fill(page,"cards",18)
    fill(page,"pcards",10)
    jump(page,3)
    page.locator("#w-version").select_option("0.30.0")
    jump(page,4)
    assert snapshot(page)["rows"]==edited["rows"]
    assert page.evaluate("W.model===V4&&W.quant==='W8A8'&&W.device==='Atlas 650'&&W.version==='0.30.0'&&W.cards===18&&W.nativeUrl==='https://native.invalid/infer'&&W.maCredential==='QA_MA_CREDENTIAL_REF'")
    receipt.pass_("AT06",{"rowsSHA256":digest(edited["rows"]),"fields":["URL","credential reference","model","quant","device","engine","cards"]})
    page.goto(base+"/index.html?view=design")
    assert snapshot(page)["step"]==4 and snapshot(page)["rows"]==edited["rows"]
    go(page,"suites")
    go(page,"design")
    assert snapshot(page)["rows"]==edited["rows"]
    receipt.pass_("AT14",{"refresh":True,"navigation":True,"count":26})
    wizard(page,"next")
    wizard(page,"next")
    wizard(page,"next")
    assert snapshot(page)["confirmed"]
    jump(page,4)
    select_path(page,MA,False)
    select_path(page,MA,True)
    assert not snapshot(page)["confirmed"] and snapshot(page)["rows"]==edited["rows"]
    wizard(page,"next")
    pair=confirm_suite(page)
    assert len(pair)==2 and len({s["group"] for s in pair})==1 and pair[0]["group"]!=original["group"]
    assert {s["route"] for s in pair}=={NATIVE,MA}
    assert all(s["copyOf"]==SOURCE and s["standardVersion"]==original["standardVersion"] and len(s["rows"])==26 for s in pair)
    assert len({row["ecid"] for s in pair for row in s["rows"]})==52
    expected_final=projection(edited["rows"],copied["fields"])
    for s in pair:
        assert projection(s["rows"],copied["fields"])==expected_final
        assert "caseListState" not in s["profile"] and "copiedStandardVersion" not in s["profile"]
    assert page.evaluate("W.generated.every(id=>DB.configCatalogBindings[id]['1.0'].fields.model.value===V4)")
    receipt.pass_("AT09",{"paths":{s["route"]:s["id"] for s in pair},"group":pair[0]["group"],"rowIdentityCount":52})
    wizard(page,"next")
    exports = [download_conf(page,s,receipt.directory) for s in pair]
    assert exports[0]["sha256"]==exports[1]["sha256"]
    write_json(receipt.directory/"逐行配置对账.json",{
      "fields":copied["fields"],"original":expected,"confirmed":expected_final,
      "frozen":{s["route"]:projection(s["rows"],copied["fields"]) for s in pair},"exports":exports})
    receipt.pass_("AT10",exports)
    after=page.evaluate("JSON.parse(JSON.stringify(DB))")
    old=historic_evidence(before,after)
    assert page.evaluate("expected=>Object.entries(expected).every(([id,fp])=>configFingerprint105(suiteOf(id))===fp)",fingerprints)
    assert len(after["results"])==len(before["results"])
    assert len(after["imports"])==len(before["imports"])
    receipt.pass_("AT15",{"assets":old,"sameConfigurationFingerprints":len(fingerprints),
                          "sourceRun":source_run["id"],"sourceRelease":source_release,"newHistoricalRuns":0})
    return expected


def run_regeneration(page,base,history,receipt,dialogs):
    install(page,base,history)
    wizard(page,"clone-suite",SOURCE)
    initial=snapshot(page)
    jump(page,1)
    source = page.locator('input[data-v6c="source"][data-key="C03"]')
    assert source.is_checked()
    source.click()
    assert not source.is_checked() and snapshot(page)["rows"]==initial["rows"]
    wizard(page,"undo-plan")
    assert source.is_checked() and snapshot(page)["rows"]==initial["rows"]
    jump(page,4)
    wizard(page,"choose-mode","slo")
    wizard(page,"next")
    page.locator('#drawerfoot [data-v6=close6]').click()
    assert page.evaluate("W.mode")== "fixed" and snapshot(page)["rows"]==initial["rows"]
    wizard(page,"choose-mode","slo")
    assert page.evaluate("W.mode==='slo' && W.pendingPlan!=null") and snapshot(page)["rows"]==initial["rows"]
    wizard(page,"next")
    page.locator('#drawerfoot [data-v6=regen-now]').click()
    with_scan=snapshot(page)
    assert with_scan["step"]==5 and with_scan["rows"] and all(row["scanAxis"]=="concurrency" for row in with_scan["rows"])
    jump(page,4)
    page.locator("#w-searchAxis").select_option("request_rate")
    wizard(page,"next")
    page.keyboard.press('Escape')
    assert page.evaluate("W.searchAxis")== "concurrency" and snapshot(page)["rows"]==with_scan["rows"]
    jump(page,5)
    wizard(page,"row-all")
    wizard(page,"row-delete")
    page.locator('#drawerfoot [data-v6=commit-plan]').click()
    wizard(page,"next")
    assert snapshot(page)["step"]==5 and not snapshot(page)["rows"]
    page.goto(base+"/index.html?view=design")
    jump(page,4)
    assert "当前用例已清空" in page.locator(".wizardbody").inner_text()
    wizard(page,"next")
    assert snapshot(page)["step"]==4 and not snapshot(page)["rows"]
    wizard(page,"regen")
    page.locator('#drawerfoot button[data-v6="close6"]').click()
    assert not snapshot(page)["rows"]
    wizard(page,"regen")
    page.locator('#drawerfoot button[data-v6="regen-now"]').click()
    assert snapshot(page)["rows"]
    receipt.pass_("AT08",{"caseRangeCancel":True,"modeCancel":True,"axisCancel":True,"intentionalClearKept":True,"confirmedGenerated":len(snapshot(page)["rows"])})


def run_slo_and_max(stack,browser,errors,base,history,receipt):
    page=new_page(stack,browser,errors,[])
    install(page,base,history,"slo",4)
    wizard(page,"clone-suite",SOURCE)
    wizard(page,"next")
    assert snapshot(page)["step"]==5 and "覆盖 1/5" in page.locator("#toast").inner_text()
    page=new_page(stack,browser,errors,[])
    first=install(page,base,history,"slo",20)
    wizard(page,"clone-suite",SOURCE)
    inherited=snapshot(page)
    assert all(r["scanKind"]=="explore" and r["scanRound"]==1 and not r.get("inheritGroup")
               and not r.get("inheritSignature") and not r.get("searchGroup") for r in inherited["rows"])
    compare_fields=["scanPlan","scanAxis","scanKey",*MANAGED,"repeat","seed"]
    assert projection(first["rows"],compare_fields)==projection(inherited["rows"],compare_fields)
    jump(page,4)
    select_path(page,MA,True)
    wizard(page,"next")
    pairs=confirm_suite(page)
    groups=[{row["searchGroup"] for row in suite["rows"]} for suite in pairs]
    assert not groups[0]&groups[1] and all(group.startswith(suite["id"]+"-SG-")
      for suite, entries in zip(pairs,groups) for group in entries)
    assert all(not r.get("inheritGroup") and r["scanKind"]=="explore" for suite in pairs for r in suite["rows"])
    receipt.pass_("AT11",{"groups":[sorted(group) for group in groups],"preservedLevels":projection(first["rows"],compare_fields)})

    page=new_page(stack,browser,errors,[])
    maxsuite=install(page,base,history,"max",1)
    wizard(page,"clone-suite",SOURCE)
    original=snapshot(page)["rows"]
    jump(page,4)
    select_path(page,MA,True)
    wizard(page,"next")
    assert snapshot(page)["step"]==4 and snapshot(page)["rows"]==original and "MA有效上下文" in page.locator("#toast").inner_text()
    jump(page,3)
    fill(page,"maxSequenceMAContext",262144)
    jump(page,4)
    wizard(page,"next")
    assert snapshot(page)["step"]==4 and snapshot(page)["rows"]==original
    assert "局部更新" in page.locator("#drawerbody").inner_text()
    page.locator('#drawerfoot button[data-v6="close6"]').click()
    assert snapshot(page)["rows"]==original and snapshot(page)["paths"]==[NATIVE]
    jump(page,3)
    fill(page,"maxSequenceMAContext",262144)
    jump(page,4)
    select_path(page,MA,True)
    wizard(page,"regen")
    page.locator('#drawerfoot button[data-v6="regen-now"]').click()
    wizard(page,"next")
    after=snapshot(page)
    assert after["step"]==5 and after["rows"][0]["input_len"]==260096
    assert after["rows"][0]["maxSequence"]["effectiveContext"]==262144
    assert page.evaluate("(id)=>suiteOf(id).rows[0].input_len",SOURCE)==maxsuite["rows"][0]["input_len"]
    receipt.pass_("AT12",{"originalLength":original[0]["input_len"],"newConfirmedLength":260096,"missingCapacityBlocked":True,"conflictBlocked":True})

    missing=new_page(stack,browser,errors,[])
    install(missing,base,history,"pending",1)
    wizard(missing,"clone-suite",SOURCE)
    assert missing.locator('input[data-edit="seed"]').first.input_value() == ""
    missing.get_by_text("待补充的执行参数",exact=False).click()
    assert "请填写随机种子（seed）" in missing.locator(".wizardbody").inner_text()
    write_json(receipt.directory/"缺失执行参数验证.json",{"seedNullOrMissing":True})


def run_shared(stack,browser,errors,fixture,history,out):
    tmp=Path(stack.enter_context(TemporaryDirectory(prefix="perf-lab-v1094-")))
    db=tmp/"test.sqlite"
    store=WorkspaceStore(db)
    state={**history,"suites":[*history["suites"],fixture],"draft":None}
    store.save(0,state,admin=True,seed=True)
    with actual_service(out.directory,db,"AT13-shared-copy") as (public,local,admin,_pid):
        page=new_page(stack,browser,errors,[])
        page.goto(public+"/?view=suites")
        wizard(page,"clone-suite",SOURCE)
        jump(page,4)
        select_path(page,MA,True)
        page.goto(public+"/?view=design")
        assert snapshot(page)["paths"]==[NATIVE,MA] and len(snapshot(page)["rows"])==26
        current=request_ok(page.context,admin)
        request_ok(page.context,public,"/api/config-catalog",method="POST",data={"revision":current["revision"]},status=403)
        disabled=request_ok(page.context,admin,"/api/config-catalog",method="POST",data={
            "revision":current["revision"],"operation":"toggle","id":"seed-model-1"})
        page.goto(public+"/?view=design")
        wizard(page,"next")
        wizard(page,"next")
        assert page.evaluate("W.step") == 5 and len(snapshot(page)["rows"])==26
        assert "模型名称" in page.locator(".wizardbody").inner_text()
        jump(page,2)
        page.locator("#w-model").select_option("DeepSeek-V4-Flash")
        jump(page,4)
        wizard(page,"next")
        pair=confirm_suite(page)
        actual=store.get(admin=True)["workspace"]
        assert all(len(s["rows"])==26 and s["id"] in actual["configCatalogBindings"] for s in pair)
        assert actual["configCatalog"]==disabled["workspace"]["configCatalog"]
        out.pass_("AT13",{"ordinaryCatalogWrite":403,"inactiveChoiceBlocked":True,
                          "independentPersistentSuites":[s["id"] for s in pair],"oldAssets":historic_evidence(state,actual)})


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workspace",type=Path,required=True)
    parser.add_argument("--output",type=Path,default=ROOT/"qa"/"output"/"v1094")
    args=parser.parse_args()
    raw=args.workspace.read_bytes()
    history=json.loads(raw.decode("utf-8-sig"))
    receipt=Evidence(args.output,"V1094")
    errors=[]
    with ExitStack() as stack:
        service=ThreadingHTTPServer(("127.0.0.1",0),partial(QuietFiles,directory=str(ROOT/"dist")))
        browser=stack.enter_context(stack.enter_context(sync_playwright()).chromium.launch(
            executable_path=os.environ.get("PLAYWRIGHT_CHROMIUM_EXECUTABLE")))
        origin=stack.enter_context(running(service))
        main_page=new_page(stack,browser,errors,[])
        run_fixed(main_page,origin,history,receipt)
        fixture=main_page.evaluate("(id)=>suiteOf(id)",SOURCE)
        dialogs=[]
        run_regeneration(new_page(stack,browser,errors,dialogs),origin,history,receipt,dialogs)
        run_slo_and_max(stack,browser,errors,origin,history,receipt)
        run_shared(stack,browser,errors,fixture,history,receipt)
        assert not errors,errors
    assert args.workspace.read_bytes()==raw
    write_json(args.output/"备份原件收据.json",{"beforeSHA256":digest(raw),"afterSHA256":digest(args.workspace.read_bytes())})
    assert set(receipt.results)=={f"AT{i:02d}" for i in range(1,16)}


if __name__=="__main__":
    main()
