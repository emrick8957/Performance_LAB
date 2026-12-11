"""Verify and import an offline browser capture. All imported records retain their original keys and bytes."""
import argparse
import json
from pathlib import Path
import re
import shutil
from tempfile import TemporaryDirectory

from .backup import file_hash
from .runtime import encode
from .store import Store, require

DDL = (
    "CREATE TABLE IF NOT EXISTS legacy_captures(hash TEXT PRIMARY KEY,manifest TEXT NOT NULL)",
    "CREATE TABLE IF NOT EXISTS legacy_entries(origin TEXT,database_name TEXT,store_name TEXT,key_json TEXT,body TEXT NOT NULL,PRIMARY KEY(origin,database_name,store_name,key_json))",
)
SHA=re.compile(r"[a-f0-9]{64}")


def unpack(graph):
    if not isinstance(graph,dict) or "nodes" not in graph:
        return graph
    nodes=graph["nodes"]
    def read(v,seen):
        if not isinstance(v,dict) or "ref" not in v:return v
        idx=v["ref"]
        require(type(idx) is int and 0<=idx<len(nodes),"历史对象引用无效",422)
        if idx in seen:return {"reference":idx}
        n=nodes[idx];kind=n["type"];seen=seen|{idx}
        if kind=="Object":return {k:read(x,seen) for k,x in n["entries"]}
        if kind=="Array":
            result=[None]*n["length"]
            for k,x in n["entries"]:
                if str(k).isdigit() and int(k)<len(result):result[int(k)]=read(x,seen)
            return result
        return n
    return read(graph["root"],set())


def verify(bundle):
    source=bundle/"manifest.json"
    require(not source.is_symlink() and source.stat().st_size<=300*1024**2,"清单超出预算")
    fingerprint=file_hash(source)
    require(fingerprint==(bundle/"manifest.sha256").read_text(encoding="ascii").strip(),"清单指纹不匹配",422)
    m=json.loads(source.read_bytes())
    require(m["schema"]=="OPS_WORKSPACE_CAPTURE_1" and m["origin"].startswith("file:") and m["rows"],"工作区清单无效",422)
    require(not (bundle/"objects").is_symlink(),"对象目录无效",422)
    for sha,size in m["blobs"].items():
        require(SHA.fullmatch(sha) and type(size) is int and size>=0,"文件清单无效",422)
        path=bundle/"objects"/sha
        require(not path.is_symlink() and path.is_file() and path.stat().st_size==size and file_hash(path)==sha,"文件指纹不符",422)
    require({p.name for p in (bundle/"objects").iterdir()}==set(m["blobs"]),"发现清单外资产",422)
    for archive in m["archives"]:require(archive["hash"] in m["blobs"],"归档对象缺失",422)
    counts={}
    keys=set()
    for row in m["rows"]:
        k=(row["database"],row["store"],encode(row["key"]))
        require(k not in keys,"迁移主键重复",422);keys.add(k)
        if row["database"]=="localStorage":require(isinstance(row["value"],str),"浏览器偏好格式无效",422);continue
        for graph in (row["key"],row["value"]):
            for node in graph["nodes"]:
                if node["type"] in ("Blob","File","ArrayBuffer"):
                    require(m["blobs"].get(node["hash"])==node["size"],"记录包含缺失的文件引用",422)
        pair=k[:2];counts[pair]=counts.get(pair,0)+1
    for db in m["databases"]:
        for s in db["stores"]:require(counts.pop((db["name"],s["name"]),0)==s["count"],"存储计数不符",422)
    require(not counts,"清单外记录",422)
    return fingerprint,m


def import_capture(store,bundle):
    fingerprint,m=verify(bundle)
    require(not bundle.resolve().is_relative_to(store.root),"迁移输入需独立存放")
    with TemporaryDirectory(dir=store.temp) as tmp:
        stage=Path(tmp)
        for sha in m["blobs"]:
            target=stage/sha
            shutil.copyfile(bundle/"objects"/sha,target)
            require(file_hash(target)==sha,"导入过程中文件变化",422)
        with store.transaction(True) as db:
            for statement in DDL:db.execute(statement)
            if db.execute("SELECT 1 FROM legacy_captures WHERE hash=?",(fingerprint,)).fetchone():
                return {"capture":fingerprint,"inserted":0,"alreadyImported":True}
            entries=[]
            for row in m["rows"]:
                key=(m["origin"],row["database"],row["store"],encode(row["key"]))
                body=encode(row["value"])
                prev=db.execute("SELECT body FROM legacy_entries WHERE origin=? AND database_name=? AND store_name=? AND key_json=?",key).fetchone()
                require(not prev or prev[0]==body,"已有同源主键内容不同，需要核对差异",409)
                if not prev:entries.append((*key,body))
            for sha,size in m["blobs"].items():
                target=store.object_path(sha)
                if target.exists():store.verify(sha,size)
                else:(stage/sha).replace(target)
                db.execute("INSERT OR IGNORE INTO objects VALUES(?,?)",(sha,size))
            db.executemany("INSERT INTO legacy_entries VALUES(?,?,?,?,?)",entries)
            db.execute("INSERT INTO legacy_captures VALUES(?,?)",(fingerprint,encode({k:v for k,v in m.items() if k!="rows"})))
            db.execute("INSERT INTO audit(action,subject) VALUES('legacy-import',?)",(fingerprint,))
    return {"capture":fingerprint,"inserted":len(entries),"objects":len(m["blobs"]),"archives":len(m["archives"])}


def plan(bundle,database):
    _,m=verify(bundle)
    require(database.startswith("HCS-OPS:studio:") and any(d["name"]==database for d in m["databases"]),"选择实际工作区命名空间",422)
    prefix="HCS_OPS:"+database.split(":",1)[1]
    files={};config={};templates={"report":{},"lab":{}};unknown=[]
    for row in m["rows"]:
        key=unpack(row["key"])
        if row["database"]==database:
            record=unpack(row["value"])
            if row["store"]=="books" and key in ("daily","master","dictionary","mapping"):
                f=record.get("file") or {};sha=f.get("hash")
                require(sha in m["blobs"] and (not record.get("sha") or sha==record["sha"]),"工作簿对象或原指纹不符",422)
                files[key]={"hash":sha,"name":record.get("name") or f.get("name")}
            elif row["store"]=="templates":
                templates["report"][str(key)]=record
            else:unknown.append([row["store"],key])
        if row["database"]=="localStorage":
            if key==prefix+":analysis-templates/v1":
                templates["lab"].update({n:{"keys":keys} for n,keys in json.loads(row["value"]).items()})
            elif key==prefix:
                t=json.loads(row["value"])
                template=t.get("template",t)
                if template.get("schema")=="OPS_REPORT_TEMPLATE_V1":
                    templates["report"]["迁移的工作区报告配置"]=template
                for src,dst in (("configSource","maSource"),("configRows","maRows"),("manual","manual"),("calendarOverrides","calendar")):
                    if src in template:config[dst]=template[src]
    return {"files":files,"config":config,"templates":templates,"reviewRequired":unknown}


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("bundle",type=Path)
    parser.add_argument("--ops-root",type=Path,help="导入到指定私有运营库，省略时只核验")
    parser.add_argument("--plan-for");parser.add_argument("--plan-out",type=Path)
    a=parser.parse_args()
    if a.plan_for:
        require(a.plan_out and not a.plan_out.exists(),"需要新的私有对账文件")
        with a.plan_out.open("x",encoding="utf8") as f:json.dump(plan(a.bundle,a.plan_for),f,ensure_ascii=False,indent=2)
    elif a.ops_root:print(encode(import_capture(Store(a.ops_root),a.bundle)))
    else:
        fp,manifest=verify(a.bundle)
        print(encode({"capture":fp,"rows":len(manifest["rows"]),"objects":len(manifest["blobs"]),"archives":len(manifest["archives"])}))
