"""Exercise the Chromium storage/export/import path with an isolated artificial profile."""
from pathlib import Path
import argparse
import hashlib
import json
import sys
from tempfile import TemporaryDirectory
from playwright.sync_api import sync_playwright
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from operations.capture_workspace import capture
from operations.migrate_workspace import verify,import_capture,unpack,archives,plan
from operations.backup import backup,restore
from operations.store import Store,Problem
from shared_store import WorkspaceStore


def run(browser):
    with TemporaryDirectory() as tmp:
        root=Path(tmp)
        folder=root/"安装";folder.mkdir();entry=folder/"旧版.html";entry.write_text("<title>fixture</title>",encoding="utf8")
        with sync_playwright() as p:
            ctx=p.chromium.launch_persistent_context(root/"profile",executable_path=str(browser))
            tab=ctx.new_page();tab.goto(entry.as_uri());tab.evaluate("""async()=>{
              localStorage.setItem('not-ops','do-not-export');
              const ns='studio:'+new URL('.',location.href).pathname;
              localStorage.setItem('HCS_OPS:'+ns+':analysis-templates/v1','{}');
              await new Promise((resolve,reject)=>{const r=indexedDB.open('HCS-OPS:'+ns,1);
                r.onupgradeneeded=()=>r.result.createObjectStore('migration');
                r.onsuccess=()=>{const db=r.result,tx=db.transaction('migration','readwrite');
                const rec={f:new File(['historical bytes'],'test.bin',{lastModified:100,type:'application/octet-stream'}),date:new Date(10000),s:new Set([2,3])};
                rec.again=rec.f;tx.objectStore('migration').put(rec,'original');tx.oncomplete=()=>{db.close();resolve()};tx.onerror=()=>reject(tx.error);};});}""")
            ctx.close()
        archive=root/"example.html";archive.write_text("<title>historical</title>",encoding="utf8")
        bundle=root/"bundle"
        summary=capture(entry,root/"profile/Default",browser,bundle,[archive])
        fp,m=verify(bundle)
        assert summary=={"rows":2,"objects":2,"archives":1}
        assert "do-not-export" not in (bundle/"manifest.json").read_text(encoding="utf8")
        # v0.7.3 persists dictionaries as parsed sheets, and its current report schema is V2.
        namespace=m["databases"][0]["name"]
        prefix="HCS_OPS:"+namespace.split(":",1)[1]
        from copy import deepcopy
        manifest=deepcopy(m)
        sha=hashlib.sha256(b"historical spreadsheet").hexdigest()
        base={"schema":"OPS_REPORT_TEMPLATE_V2","settings":{"calendarPolicy":"natural"},"items":[],"manual":[]}
        manifest["rows"].extend([
            {"database":"localStorage","store":"","key":prefix,"value":json.dumps(base)},
            {"database":"localStorage","store":"","key":prefix+":resource","value":json.dumps({"manual":[{"id":"saved"}]})},
            {"database":namespace,"store":"books","key":{"root":"dictionary","nodes":[]},
             "value":{"root":{"ref":0},"nodes":[{"type":"Object","entries":[["name","dictionary.xlsx"],["sha",sha],["raw",{"ref":1}]]},
                                                {"type":"Object","entries":[["sha",sha],["sheets",{"ref":2}]]},
                                                {"type":"Array","length":1,"entries":[["0","sheet"]]}]}}])
        manifest["databases"][0]["stores"].append({"name":"books","count":1})
        variant=root/"v2-capture"
        import shutil
        shutil.copytree(bundle,variant)
        encoded=json.dumps(manifest).encode()
        (variant/"manifest.json").write_bytes(encoded)
        (variant/"manifest.sha256").write_text(hashlib.sha256(encoded).hexdigest(),encoding="ascii")
        projection=plan(variant,namespace)
        assert projection["originalsNeeded"]=={"dictionary":sha} and projection["files"]["dictionary"]["hash"]==sha
        assert list(projection["templates"]["report"].values())==[{**base,"manual":[{"id":"saved"}]}]
        assert projection["config"]["manual"]==[{"id":"saved"}] and projection["config"]["calendarPolicy"]=="natural"
        legacy=next(unpack(r["value"]) for r in m["rows"] if r["store"]=="migration")
        assert legacy["f"]["modified"]==100
        second=root/"repeat";capture(entry,root/"profile/Default",browser,second,[archive]);assert verify(second)[0]==fp
        store=Store(root/"ops")
        assert import_capture(store,bundle)["inserted"]==2 and import_capture(store,second)["alreadyImported"]
        WorkspaceStore(root/"lab.sqlite")
        backup(root/"lab.sqlite",store.root,root/"backup")
        restore(root/"backup",root/"restore")
        reopened=Store(root/"restore/ops")
        assert import_capture(reopened,bundle)["alreadyImported"]
        listed=archives(reopened)["items"]
        assert len(listed)==1 and listed[0]["name"]==archive.name
        assert archives(reopened,listed[0]["capture"],listed[0]["index"]).read_bytes()==archive.read_bytes()
        with reopened.transaction() as db:
            assert db.execute("select count(*) from legacy_entries").fetchone()[0]==2
            assert not db.execute("select snapshot from active").fetchone()[0]
        conflict=root/"conflict"
        shutil.copytree(bundle,conflict)
        changed=json.loads((conflict/"manifest.json").read_bytes())
        local=next(r for r in changed["rows"] if r["database"]=="localStorage")
        local["value"]="changed"
        changed["rows"].insert(0,{**local,"key":local["key"]+":unrelated"})
        data=json.dumps(changed,ensure_ascii=False).encode()
        (conflict/"manifest.json").write_bytes(data)
        (conflict/"manifest.sha256").write_text(hashlib.sha256(data).hexdigest())
        try:import_capture(store,conflict)
        except Problem as e:assert e.status==409
        else:raise AssertionError("conflicting historical key accepted")
        with store.transaction() as db:assert db.execute("select count(*) from legacy_entries").fetchone()[0]==2
        sha=next(iter(m["blobs"])); (second/"objects"/sha).write_bytes(b"changed")
        try:import_capture(store,second)
        except Problem:pass
        else:raise AssertionError("tampered asset accepted")
        print("OPS_MIGRATION_OK copied Chromium profile, 2 records, repeated digest, idempotence, archive, restore, integrity")
if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("--browser",type=Path,required=True)
    run(p.parse_args().browser)
