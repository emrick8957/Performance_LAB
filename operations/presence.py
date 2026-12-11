"""Serve verified source-presence details; human decisions enter a new candidate."""
from collections import OrderedDict
from datetime import datetime,timezone
import json
from pathlib import Path
from threading import Lock
from tempfile import TemporaryDirectory
from .access import date_value
from .process import execute
from .runtime import HERE,encode
from .store import require


class Inspector:
    def __init__(self,service):
        self.service=service
        self.cache=OrderedDict()
        self.cache_bytes=0
        self.lock=Lock()

    def load(self,body):
        scope={k:body[k] for k in ("source","start","end")}
        kind=scope["source"]
        require(kind in {"daily","master"} and 0<=(date_value(scope["end"])-date_value(scope["start"])).days<31,"每次核验一个月内的来源记录")
        svc=self.service
        with svc.store.transaction() as db:
            row=svc.store.one(db,body["snapshot"])
            manifest=json.loads(row["manifest"])
            require(kind in manifest["files"] and manifest["engine"]==svc.engine.id,"候选依赖不可用",409)
            files={k:{**f,"path":str(svc.store.object_path(f["hash"]))} for k,f in manifest["files"].items() if k in {kind,"mapping","dictionary"}}
        config=manifest["config"]
        key=(manifest["engine"],kind,scope["start"],scope["end"],
             tuple(sorted((k,f["hash"],f["name"]) for k,f in files.items())),
             config.get("calendarPolicy","cn_workday"),encode(config.get("calendar",[])),encode(config.get("aliases",{})))
        with self.lock:
            cached=self.cache.get(key)
            if cached is not None:
                self.cache.move_to_end(key)
                return cached[0],manifest
        for f in files.values():
            path=Path(f["path"]);svc.store.verify(f["hash"],path.stat().st_size)
        with TemporaryDirectory(dir=svc.store.temp) as scratch:
            job={"scope":scope,"files":files,"package":str(svc.engine.rt.package),"browser":str(svc.engine.browser),
                 "scratch":scratch,"calendar":manifest["config"].get("calendar",[]),
                 "calendarPolicy":manifest["config"].get("calendarPolicy","cn_workday"),"aliases":manifest["config"].get("aliases",{})}
            found,_=execute([svc.engine.python,"-B","-X","utf8",HERE/"presence_worker.py"],job,scratch,240)
        size=len(encode(found).encode())
        limit=24*1024**2
        if size<=limit:
            with self.lock:
                if key not in self.cache:
                    self.cache[key]=(found,size)
                    self.cache_bytes+=size
                while self.cache_bytes>limit or len(self.cache)>3:
                    _,(_,removed)=self.cache.popitem(last=False)
                    self.cache_bytes-=removed
        return found,manifest

    def reconcile(self,sid):
        """Retain old receipts outside inspected dates; retire fixed observations before validation."""
        from collections import defaultdict
        with self.service.store.transaction() as db:
            row=self.service.store.one(db,sid)
            require(row["state"]=="DRAFT","需未验证候选",409)
            manifest=json.loads(row["manifest"])
            prior=json.loads(self.service.store.one(db,row["parent"])["manifest"]) if row["parent"] else None
        retired=0
        for kind,ledger in manifest["config"].get("reviews",{}).items():
            if not ledger:continue
            if prior and all(manifest["files"].get(k)==prior["files"].get(k) for k in (kind,"dictionary","mapping")):
                defaults={"aliases":{},"calendar":[],"calendarPolicy":"cn_workday"}
                if all(prior["config"].get(k,v)==manifest["config"].get(k,v) for k,v in defaults.items()):
                    continue
            groups=defaultdict(list)
            for key in ledger:
                identity=json.loads(key)
                if len(identity)==4:identity=json.loads(identity[0])
                day=identity[3];date_value(day)
                groups[day[:7]].append((key,identity))
            for entries in groups.values():
                days=sorted(item[1][3] for item in entries)
                data,_=self.load({"source":kind,"snapshot":sid,"start":days[0],"end":days[-1]})
                source_days=set(data["days"])
                parents={(p["id"] or p["fields"][0],p["family"]):p for p in data["parents"]}
                for key,identity in entries:
                    parent=parents.get((identity[1],identity[2]))
                    if parent and identity[3] in source_days and any(r["date"]==identity[3] for r in parent["records"]):
                        if not any(r.get("reviewKey")==key for r in parent["records"]):
                            del ledger[key];retired+=1
        return row,manifest,retired

    def run(self,body,write=False):
        data,manifest=self.load(body)
        source=body["source"]
        ledger=manifest["config"].get("reviews",{}).get(source,{})
        parents=data["parents"]
        select=body.get("metric")
        if select is None:
            require(not write,"请选择需要复核的指标")
            return {"parents":[{**{k:v for k,v in p.items() if k!="records"},
                "gaps":sum(bool(r.get("reviewKey")) for r in p["records"]),
                "confirmed":sum(r.get("reviewKey") in ledger for r in p["records"])} for p in parents]}
        require(type(select) is int and 0<=select<len(parents),"指标不存在")
        rows=parents[select]["records"]
        filters=body.get("filter",{})
        require(isinstance(filters,dict) and set(filters)<={"model","status","pending"},"筛选无效")
        matches=[r for r in rows if str(filters.get("model","")).casefold() in r["model"].casefold()
                 and (not filters.get("status") or r["status"]==filters["status"])
                 and (not filters.get("pending") or r.get("reviewKey") and r["reviewKey"] not in ledger)]
        if not write:
            offset=body.get("offset",0)
            require(type(offset) is int and 0<=offset<=10000000,"分页无效")
            return {"total":len(matches),"records":[{**r,"receipt":ledger.get(r.get("reviewKey"))} for r in matches[offset:offset+40]]}
        who=body["author"]
        require(isinstance(who,str) and 0<len(who.strip())<=100,"请填写确认人")
        allowed={r["reviewKey"] for r in matches if r.get("reviewKey")}
        keys=body.get("keys")
        require(keys=="filtered" or isinstance(keys,list) and len(keys)<=5000 and all(isinstance(k,str) and k in allowed for k in keys),"待确认项已变化",409)
        selected=allowed if keys=="filtered" else set(keys)
        require(selected-ledger.keys(),"没有待确认项",409)
        # The manifest is decoded anew; the source snapshot is immutable.
        updated=manifest["config"].setdefault("reviews",{}).setdefault(source,{})
        when=datetime.now(timezone.utc).isoformat()
        for k in selected:updated.setdefault(k,{"author":who.strip(),"at":when,"sourceSha":manifest["files"][source]["hash"]})
        with self.service.store.transaction() as db:
            live=db.execute("SELECT snapshot,revision FROM active").fetchone()
            row=self.service.store.one(db,body["snapshot"])
            require(body["revision"]==live["revision"] and (row["id"]==live["snapshot"] or
                    row["state"] in ("DRAFT","VALIDATED") and row["base"]==live["revision"]),"活动版本已变化",409)
        return self.service.store.create(manifest["files"],manifest["config"],body["revision"],self.service.engine.id,inherit=body["snapshot"])
