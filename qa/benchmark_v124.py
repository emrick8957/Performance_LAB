"""Benchmark actual Work.read + JSON serialization with identical isolated synthetic evidence.
Invoke from repository root with --mode full or light, no production service required."""
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4
import argparse, json, gzip, statistics, time, math
from qa.test_baseline_governance import fixture_suite, fixture_run
from qa.test_team_work import principal
from shared_store import WorkspaceStore, empty_workspace, json_text
from team_state import TeamState
from team_work import Work

def fixture(path):
    store=WorkspaceStore(path)
    state=empty_workspace()
    for i in range(370):
        c=i//2+1
        s=fixture_suite("TS-%06d"%(i+1),route="MA_SERVICE" if i%2 else "ASCEND_NATIVE")
        s["rows"][0].update(concurrency=c,data_num=c*10,prefix_num=1)
        r=fixture_run("RUN-%06d"%(i+1),s,configVersion=s["version"],values={"qps":c/10,"actual_input":16384,"actual_output":1024,"total_req":c*10,"max_concurrency":c,"ttft_p90":3000,"tpot_p90":18})
        state["suites"].append(s);state["results"].append(r)
    store.save(0,state,admin=True,seed=True)
    ids=[r["id"] for r in state["results"]]
    for start in range(0,len(ids),100):
        part=ids[start:start+100]
        preview=store.baseline({"action":"preview","operation":"publish","runIds":part},admin=True)
        if preview["blocked"]: raise RuntimeError(preview["blocked"][:2])
        choices=[{"runId":g["candidates"][0]["runId"],"expectedReleaseId":None} for g in preview["groups"]]
        assert len(choices)==len(part),(len(choices),len(part))
        store.baseline({"action":"commit","operation":"publish","runIds":part,"choices":choices,"revision":preview["revision"],"requestId":uuid4().hex},admin=True)
    return Work(TeamState(store,create=True))

def percentile(samples,p):return sorted(samples)[max(0, math.ceil(len(samples)*p)-1)]

def bench(work,admin,comparison,n=20):
    p=principal("benchmark","admin",control=admin)
    def one():
        t=time.perf_counter()
        obj=work.read(p,admin=admin,publisher=not admin,comparison=comparison)
        raw=json_text(obj).encode("utf8")
        return (time.perf_counter()-t)*1000,raw,obj
    for _ in range(3):one()
    samples=[];raw=None
    for _ in range(n):
        ms,raw,obj=one();samples.append(ms)
    assert len(obj["workspace"]["results"])==370
    assert len(obj["workspace"]["baselineGovernance"]["active"])==370
    return dict(n=n,median_ms=round(statistics.median(samples),2),p95_ms=round(percentile(samples,.95),2),json_bytes=len(raw),gzip_bytes=len(gzip.compress(raw,compresslevel=6,mtime=0)),dual_records=len(obj.get("dualPath",{}).get("records",[])))

def main():
    p=argparse.ArgumentParser();p.add_argument("--mode",choices=("full","light","both"),default="both");a=p.parse_args()
    with TemporaryDirectory() as tmp:
        work=fixture(Path(tmp)/"bench.sqlite")
        result={}
        for admin,label in ((False,"admin_home"),(True,"admin_console")):
            for mode in ("full","light"):
                if a.mode not in (mode,"both"):continue
                result[label+"_"+mode]=bench(work,admin,mode=="full")
        for name in ("index.html","admin.html"):
            raw=(Path("dist")/name).read_bytes()
            result[name]=dict(raw_bytes=len(raw),gzip_bytes=len(gzip.compress(raw,compresslevel=6,mtime=0)))
        print(json.dumps(result,ensure_ascii=False,indent=2))
if __name__=="__main__":main()
