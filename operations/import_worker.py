"""Private bounded parser process. The parent supplies verified object paths over stdin."""
import json
import os
from pathlib import Path
import sqlite3
import sys
from tempfile import TemporaryDirectory

sys.path[:] = [str(Path(__file__).resolve().parents[1]), *[p for p in sys.path if Path(p).resolve() != Path(__file__).resolve().parent]]
from operations.runtime import Runtime, encode
from operations.governance import daily_evidence
from playwright.sync_api import sync_playwright

FACTS = "CREATE TABLE facts(kind TEXT,day TEXT,raw TEXT,body TEXT)"
RECORDS = "CREATE TABLE records(kind TEXT,day TEXT,raw TEXT,body TEXT)"


def chunks(page, collection, count):
    for start in range(0, count, 750):
        yield from json.loads(page.evaluate(
            "([k,i])=>JSON.stringify(window.seriesData[k].slice(i,i+750))", [collection, start]))


def record_day(row, year):
    time = row.get("time_key") or ""
    if len(time) >= 10 and time[4:5] == "-":
        return time[:10]
    stem = row.get("source_sheet", "")[:4]
    return year + "-" + stem[:2] + "-" + stem[2:] if stem.isdigit() and len(stem) == 4 else ""


def import_sources(job):
    rt = Runtime(job["package"])
    with TemporaryDirectory(dir=job["temp"]) as scratch, sync_playwright() as pw:
        entry = Path(scratch) / "reader.html"
        entry.write_text("<!doctype html><meta charset=utf-8><body></body>", encoding="utf8")
        browser = pw.chromium.launch(executable_path=job["browser"], chromium_sandbox=True,
                                     args=["--js-flags=--max-old-space-size=1024", "--disable-background-networking"])
        context = browser.new_context(offline=True, service_workers="block", accept_downloads=False)
        context.route("**/*", lambda route: route.continue_() if route.request.url == entry.as_uri() else route.abort())
        page = context.new_page()
        page.goto(entry.as_uri())
        page.evaluate("""config=>{for(const [id,text] of Object.entries(config)){
            const node=document.createElement('script'); node.id=id;node.type='application/json';
            node.textContent=text;document.body.append(node);
        }}""",rt.config)
        page.add_script_tag(content=rt.code)
        for kind, asset in job["files"].items():
            page.evaluate("""k=>{const el=document.createElement('input');el.type='file';
                el.id=k;document.body.append(el)}""",kind)
            page.locator("#"+kind).set_input_files(asset["path"])
        page.evaluate("""names=>{window.book=k=>new File([document.getElementById(k).files[0]],
            names[k],{type:'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'});}""",
            {k:v["name"] for k,v in job["files"].items()})
        meta = page.evaluate("""async()=>{window.dict=await xlsxToInput(book('dictionary'),{metricMapOnly:true});
            const fields=opsDirectory(dict);
            window.mapping=await xlsxToInput(book('mapping'),{mappingOnly:true});
            if(!mapping.rows.length)throw Error('模型映射无有效行');
            const presets=Object.fromEntries(Object.entries(ANALYSIS_PRESETS).map(([name,ids])=>
                [name,ids.map(id=>analysisSpec(id).key)]));
            return {dictionary:dict,fields,mapping,presets,reports:[...metricDirectory.reports]};
        }""")
        meta["mapping"]["decisions"] = job["config"].get("aliases", {})
        page.evaluate("""c=>{
            validateConfigRows(c.maRows||[],c.maSource||{});
            if(!(c.manual||[]).every(validateManualRecord))throw Error('人工记录无效');
        }""", job["config"])
        import openpyxl, platform
        meta["parser"] = {"python":platform.python_version(), "browser":browser.version, "openpyxl":openpyxl.__version__}
        if job.get("report") is not None:
            q = job["report"]
            result = page.evaluate("""async ({q,config})=>{
                const {data}=await opsRead(book(q.kind),q.kind,mapping,config);
                const t=verifyImportedTemplate(q.template);
                t.calendarOverrides=config.calendar || [];t.manual=config.manual || [];
                t.configRows=config.maRows || [];t.configSource=config.maSource || {};
                const calculation=computeAll(data,t);
                return {calculation,audit:auditResult(calculation)};
            }""", {"q":q,"config":job["config"]})
            browser.close()
            return result
        with sqlite3.connect(job["stage"]) as db:
            db.execute(FACTS)
            db.execute(RECORDS)
            db.execute("CREATE TABLE deferred(kind TEXT,dictionary_row INTEGER,sheet TEXT,cell TEXT,body TEXT)")
            meta["sources"] = {}
            for kind in ("daily","master"):
                if kind not in job["files"]:
                    continue
                summary = page.evaluate("""async ({kind,config})=>{
                    globalThis.opsDeferredRows=[];
                    const {data,range,catalog}=await opsRead(book(kind),kind,mapping,config);
                    const records=data.importContext.recordContext || [];
                    window.seriesData={facts:data.facts,records,deferred:globalThis.opsDeferredRows};
                    return {range,catalog,meta:data.meta,days:data.dates,models:[...data.usage.byStandard.keys()],
                        facts:data.facts.length,records:records.length,deferred:globalThis.opsDeferredRows.length};
                }""",{"kind":kind,"config":job["config"]})
                meta["sources"][kind] = summary
                db.executemany("INSERT INTO facts VALUES(?,?,?,?)", (
                    (kind,f["date"],f.get("lineage",{}).get("model_raw") or f["model"],encode(f))
                    for f in chunks(page,"facts",summary["facts"])))
                year=str(summary["meta"].get("versionYear") or summary["range"][1][:4])
                db.executemany("INSERT INTO records VALUES(?,?,?,?)", (
                    (kind,record_day(r,year),r.get("raw_model") or "",encode(r))
                    for r in chunks(page,"records",summary["records"])))
                if kind == "master":
                    db.executemany("INSERT INTO deferred VALUES(?,?,?,?,?)", (
                        (kind,r["dictionaryRow"],"20_指标事实",str(r["row"]),encode(r))
                        for r in chunks(page,"deferred",summary["deferred"])))
                else:
                    db.executemany("INSERT INTO deferred VALUES(?,?,?,?,?)",
                                   daily_evidence(Path(job["files"][kind]["path"]),meta["fields"]))
                page.evaluate("()=>{window.seriesData=null;globalThis.opsDeferredRows=null}")
            db.execute("CREATE TABLE metadata(body TEXT NOT NULL)")
            db.execute("INSERT INTO metadata VALUES(?)",(encode(meta),))
        browser.close()
    return {"engine":rt.identity,"sources":{k:v["facts"] for k,v in meta["sources"].items()}}


if __name__ == "__main__":
    try:
        job=json.load(sys.stdin)
        result=import_sources(job)
        if job.get("report") is None:
            print(encode(result))
        else:
            import gzip
            with gzip.GzipFile(fileobj=sys.stdout.buffer,mode="wb",compresslevel=1,mtime=0) as out:
                out.write(encode(result).encode("utf8"))
    except Exception as exc:
        # Private stderr; HTTP clients receive a separate, short diagnostic.
        print(str(exc),file=sys.stderr)
        sys.exit(1)
