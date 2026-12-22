"""Release browser checks for offline baseline governance and heatmaps."""
import json
import os
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread
from pathlib import Path

from playwright.sync_api import sync_playwright

from test_baseline_governance import fixture_run, fixture_suite
from shared_store import empty_workspace


def state():
    a, b, c = fixture_suite(), fixture_suite("S2", cann="8.5"), fixture_suite("S3",route="ASCEND_NATIVE")
    for suite in (a, b, c):
        suite.update(standard="Unified", created="2026-12-08T00:00:00Z")
    workspace = empty_workspace()
    workspace.update(suites=[a,b,c],results=[fixture_run("A",a,file="A.xlsx"),fixture_run("B",b,file="B.xlsx"),
                                           fixture_run("C",c,file="C.xlsx")])
    return workspace


def main():
    dist = Path(__file__).resolve().parents[1] / "dist"
    handler = partial(SimpleHTTPRequestHandler, directory=dist)
    with ThreadingHTTPServer(("127.0.0.1", 0), handler) as server, sync_playwright() as playwright:
        listener = Thread(target=server.serve_forever, daemon=True)
        listener.start()
        try:
            browser = playwright.chromium.launch(executable_path=os.environ.get("PLAYWRIGHT_CHROMIUM_EXECUTABLE"),
                                                 args=["--no-sandbox"])
            origin = f"http://127.0.0.1:{server.server_port}"
            context = browser.new_context()
            fixture = json.dumps(state(), ensure_ascii=False)
            context.add_init_script(f"""if (!localStorage.getItem('performance-lab-v06-20261205'))
                localStorage.setItem('performance-lab-v06-20261205', JSON.stringify({fixture}));""")
            a, b = context.new_page(), context.new_page()
            errors = []
            for page in (a,b):
                page.on("pageerror",lambda exc: errors.append(str(exc)))
                page.goto(origin+"/index.html")
                page.wait_for_function("()=>typeof baselineOfflineCommit==='function'")
            for page in (a,b):
                page.wait_for_function("()=>lcStoredRaw===localStorage.getItem(STORAGE)")
                page.evaluate("()=>baselineOpen({operation:'publish',runIds:['A','B']})")
                assert page.locator('input[name="bg-0"]:checked').count()==0
                assert "CANN：未登记 / 8.5" in page.locator("#drawerbody").inner_text()
            assert a.locator("#bg-confirm").is_disabled()
            assert a.evaluate("async()=>{await baselineConfirm();return !!baselineDialog}")
            assert a.evaluate("()=>!baselineReadOffline()")
            a.locator('input[name="bg-0"][value="A"]').check()
            assert a.locator("#bg-confirm").is_enabled()
            assert "新增 1 条" in a.locator("#bg-status").inner_text()
            for page, identity in ((a,"A"),(b,"B")):
                page.evaluate("""id=>{const {request,preview}=baselineDialog;
                  window.qaSubmit=()=>baselineOfflineCommit({...request,action:'commit',requestId:crypto.randomUUID(),
                    choices:[{runId:id,expectedReleaseId:null}]},preview).then(()=>true,error=>error.message);}""",identity)
            a.evaluate("()=>{window.qaOutcome=setTimeout(async ()=>window.qaResult=await qaSubmit(),0)}")
            b.evaluate("()=>{window.qaOutcome=setTimeout(async ()=>window.qaResult=await qaSubmit(),0)}")
            for page in (a,b):
                page.wait_for_function("()=>window.qaResult!==undefined")
            outcomes = [page.evaluate("()=>window.qaResult") for page in (a,b)]
            assert outcomes.count(True) == outcomes.count('另一窗口已更新，请重新确认') == 1, outcomes
            assert a.evaluate("()=>baselineReadOffline().active.length")==1
            assert a.evaluate("()=>baselineReadOffline().events.length")==1
            loser = "B" if a.evaluate("()=>baselineReadOffline().active[0].runId")=="A" else "A"
            a.evaluate("id=>baselineOpen({operation:'publish',runIds:[id]})",loser)
            assert a.locator('input[name="bg-0"]:checked').input_value()==""
            assert a.locator("#bg-confirm").is_disabled()
            assert a.evaluate("async()=>{await baselineConfirm();return !!baselineDialog}")
            assert a.evaluate("()=>baselineReadOffline().events.length")==1
            a.locator(f'input[name="bg-0"][value="{loser}"]').check()
            assert a.locator("#bg-confirm").is_disabled()
            a.locator("[data-bg-reason]").fill("QA replace")
            assert a.locator("#bg-confirm").is_enabled()
            assert "替换 1 条" in a.locator("#bg-status").inner_text()
            a.locator('input[name="bg-0"][value=""]').check()
            assert a.locator("#bg-confirm").is_disabled()
            assert a.evaluate("""async ()=>{
              const request={operation:'publish',runIds:['C']}, preview=baselineOfflinePlan(request);
              const before=localStorage.getItem(BASELINE_STORAGE), original=Storage.prototype.setItem;
              Storage.prototype.setItem=function(key,value){
                if(key===BASELINE_STORAGE)throw new Error('QA disk write failed');
                return original.call(this,key,value);
              };
              try {await baselineOfflineCommit({...request,requestId:crypto.randomUUID(),
                choices:[{runId:'C',expectedReleaseId:null}]},preview);return false;}
              catch(error){return error.message==='QA disk write failed' && before===localStorage.getItem(BASELINE_STORAGE)
                && DB.baselineGovernance.active.length===1;}
              finally {Storage.prototype.setItem=original;}
            }""")
            # A later lock holder can have an older renderer-local snapshot.
            # Exercise that condition deterministically without changing the live key.
            assert b.evaluate("""async () => {
              const real = Storage.prototype.getItem, initial = real.call(localStorage,BASELINE_STORAGE);
              const previous = DB.baselineGovernance;
              const request = {operation:'publish',runIds:['C']};
              delete DB.baselineGovernance;
              Storage.prototype.getItem = function(k) {return k===BASELINE_STORAGE?null:real.call(this,k)};
              try {
                await baselineOfflineCommit({...request,requestId:crypto.randomUUID(),
                  choices:[{runId:'C',expectedReleaseId:null}]},baselineOfflinePlan(request));
                return false;
              } catch(error) {
                return error.message==='另一窗口已更新，请重新确认' &&
                  real.call(localStorage,BASELINE_STORAGE)===initial;
              } finally {
                Storage.prototype.getItem = real;
                DB.baselineGovernance = previous;
              }
            }""")
            # An aborted revision transaction must not leave a new local baseline behind.
            assert a.evaluate("""async () => {
              const put=IDBObjectStore.prototype.put, before=localStorage.getItem(BASELINE_STORAGE);
              const request={operation:'publish',runIds:['C']}, preview=baselineOfflinePlan(request);
              IDBObjectStore.prototype.put=function(...args){
                const result=put.apply(this,args);
                if(this.name==='guard')this.transaction.abort();
                return result;
              };
              try {
                await baselineOfflineCommit({...request,requestId:crypto.randomUUID(),
                  choices:[{runId:'C',expectedReleaseId:null}]},preview);
                return false;
              } catch(error) {
                return error.message.includes('无法核对基线版本') &&
                  before===localStorage.getItem(BASELINE_STORAGE) && DB.baselineGovernance.active.length===1;
              } finally { IDBObjectStore.prototype.put=put; }
            }""")
            print("PASS offline revision guard rejects stale reads and rolls back aborted writes")
            admin=context.new_page()
            admin.goto(origin+"/admin.html")
            assert admin.evaluate("""async () => {
              const prior=DB.baselineGovernance.active[0];
              const request={operation:'deletepub',runIds:[prior.runId]},preview=baselineOfflinePlan(request);
              await baselineOfflineCommit({...request,requestId:crypto.randomUUID(),
                choices:[{runId:prior.runId,expectedReleaseId:prior.releaseId,reason:'QA 删除发布'}]},preview);
              return DB.baselineGovernance.active.length===0 && DB.baselineGovernance.trash.length===1;
            }""")
            admin.get_by_role("button", name="回收站", exact=True).click()
            admin.get_by_role("button", name="恢复", exact=True).click()
            admin.locator("#lc-reason").fill("QA 恢复历史")
            admin.locator('button[data-lc="confirm-lc"]').click()
            admin.wait_for_function("()=>DB.baselineGovernance.trash[0].restoredAt")
            assert admin.evaluate("""()=>DB.results.some(run=>baselinePublicationState103(run)==='HISTORICAL')
                 && !DB.results.some(run=>baselinePublicationState103(run)==='PUBLISHED')""")
            assert admin.evaluate("""async old=>{
              old.results[1].published=true;
              await baselineRestoreOffline(old);
              return DB.baselineGovernance.version==='baseline_key_v1' && !DB.baselineGovernance.active.length
                && DB.baselineGovernance.pending[0].runId==='B' && DB.results.length===3;
            }""",state())
            assert not errors, errors
            browser.close()
        finally:
            server.shutdown()
            listener.join()
    print("OFFLINE_BASELINE_OK explicit choice, same-origin race, quota failure, restore and no revival")


if __name__ == "__main__":
    from test_baseline_heatmap import run as test_heatmap
    from test_scene_selection import run as test_scenes
    from test_scene_advice import run as test_advice
    from test_publish_comparison import run as test_publish_comparison

    main()
    test_publish_comparison()
    test_heatmap()
    test_scenes()
    test_advice()
