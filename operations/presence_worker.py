"""Offline v0.7.3 source-presence inspection for one bounded period."""
from pathlib import Path
import json
import sys
from tempfile import TemporaryDirectory
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from operations.runtime import Runtime,encode
from playwright.sync_api import sync_playwright


def inspect(job):
    rt=Runtime(job["package"])
    mapped=rt.asset("src/mapped_presence.js").split("\ninspectSourcePresence=mappedInspection;")[0]
    ui=rt.asset("src/app_v066.js")
    reviews=rt.asset("src/presence_reviews.js")
    flatten=ui[ui.index("function flattenPresenceDays("):ui.index("// Detail filters")]
    identify=reviews[reviews.index("const reviewKind="):reviews.index("function reviewSummary(")]
    with TemporaryDirectory(dir=job["scratch"]) as tmp,sync_playwright() as pw:
        entry=Path(tmp)/"inspect.html"
        entry.write_text("<!doctype html><meta charset=utf-8><body></body>",encoding="utf8")
        b=pw.chromium.launch(executable_path=job["browser"],chromium_sandbox=True,
            args=["--js-flags=--max-old-space-size=1024","--disable-background-networking"])
        ctx=b.new_context(offline=True,service_workers="block",accept_downloads=False)
        ctx.route("**/*",lambda r:r.continue_() if r.request.url==entry.as_uri() else r.abort())
        page=ctx.new_page();page.goto(entry.as_uri())
        page.evaluate("""cfg=>{for(const [id,text] of Object.entries(cfg)){const n=document.createElement('script');
          n.id=id;n.type='application/json';n.textContent=text;document.body.append(n);}}""",rt.config)
        page.add_script_tag(content=rt.code+"\n"+mapped+"\n"+flatten+"\nconst reviewIndexes=new WeakMap();\n"+identify)
        for kind,f in job["files"].items():
            page.evaluate("""k=>{const n=document.createElement('input');n.type='file';n.id=k;document.body.append(n);}""",kind)
            page.locator("#"+kind).set_input_files(f["path"])
        return page.evaluate("""async ({names,scope,calendar,calendarPolicy,aliases})=>{
          const book=k=>new File([document.getElementById(k).files[0]],names[k]);
          opsDirectory(await xlsxToInput(book('dictionary'),{metricMapOnly:true}));
          const map=await xlsxToInput(book('mapping'),{mappingOnly:true});map.decisions=aliases;
          const raw=await xlsxToInput(book(scope.source),{period:{prevStart:scope.start,end:scope.end},readMode:'period',analysis:true});
          const data=normalizeInput(raw);bindMapping(data,map);
          const settings={cycle:'custom',start:scope.start,end:scope.end,model:'ALL',calendarPolicy};
          const inspection=mappedInspection(data,{settings,calendarOverrides:calendar});
          const parents=inspection.rows.map(p=>({id:p.id,name:p.metric,family:p.family,fields:p.fields,
             missing:p.missingDates.length,partial:p.partialDates.length,
             records:parentReviewIndex(p,data).rows}));
          return {parents,days:data.dates};
        }""",{"names":{k:f["name"] for k,f in job["files"].items()},"scope":job["scope"],
              "calendar":job["calendar"],"calendarPolicy":job["calendarPolicy"],"aliases":job["aliases"]})


if __name__=="__main__":
    try:print(encode(inspect(json.load(sys.stdin))))
    except Exception as exc:
        print(str(exc),file=sys.stderr);sys.exit(1)
