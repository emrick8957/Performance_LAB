from collections import OrderedDict
import json
from threading import BoundedSemaphore, Event, Lock
import re
from .process import cancellation

from . import access
from .runtime import digest, encode
from .store import identity, require


class Service:
    def __init__(self,store,engine,gateway_token,write_token):
        self.store=store
        self.engine=engine
        require(len(gateway_token)>=32 and len(write_token)>=32 and gateway_token!=write_token,
                "运营入口需要两项独立配置的凭据")
        self.gateway_token=gateway_token
        self.write_token=write_token
        self.cache=OrderedDict()
        self.cache_lock=Lock()
        self.query_slots=BoundedSemaphore(2)
        self.requests={}
        from .presence import Inspector
        self.presence=Inspector(self)

    def visible(self,db,role,sid=None):
        live=db.execute("SELECT * FROM active").fetchone()
        sid=sid or live["snapshot"]
        if not sid:
            return live,None,[],None
        grants=access.policy(db,role,sid)
        if role != "admin" and not grants:
            return live,None,[],None
        row=self.store.one(db,sid)
        require(row["state"] in ("PUBLISHED","RETIRED"),"快照不可用",404)
        meta=json.loads(row["metadata"])
        return live,row,grants,meta

    def catalog(self,role):
        with self.store.transaction() as db:
            live,row,grants,meta=self.visible(db,role)
            items=access.catalog(meta,grants) if meta else []
            return {"snapshot":row["id"] if items else None,"revision":live["revision"] if items else None,
                    "aclRevision":live["acl_rev"],"canExport":role!="guest" and any(g["export"] for g in grants),
                    "items":items}

    def calculate(self, role, body, action):
        if action == "query" and set(body) == {"cancel"}:
            request_id = body["cancel"]
            require(isinstance(request_id,str), "查询编号无效")
            with self.cache_lock:
                running = self.requests.get((role,request_id))
                if running:
                    running.set()
            return {"cancelled": bool(running)}
        request_id = body.get("requestId")
        require(request_id is None or isinstance(request_id,str) and re.fullmatch("[a-f0-9]{32}",request_id),
                "查询编号无效")
        marker = (role, request_id)
        stop = Event()
        require(self.query_slots.acquire(blocking=False), "查询繁忙", 503)
        try:
            with self.cache_lock:
                require(not request_id or marker not in self.requests, "查询编号已使用", 409)
                if request_id:
                    self.requests[marker] = stop
            token = cancellation.set(stop)
            try:
                params = {k:v for k,v in body.items() if k != "requestId"}
                return self._calculate(role, params, action)
            finally:
                cancellation.reset(token)
        finally:
            with self.cache_lock:
                if self.requests.get(marker) is stop:
                    self.requests.pop(marker)
            self.query_slots.release()

    def _calculate(self,role,body,action):
        require(set(body)<={"snapshot","query","point"} and isinstance(body["query"],dict),"查询结构无效")
        require(action!="export" or role!="guest","游客无导出权限",403)
        target=body.get("point")
        with self.store.transaction() as db:
            live,row,grants,meta=self.visible(db,role,body.get("snapshot"))
            require(row is not None,"对象不可用",403)
            q,lo,hi=self.query_window(body["query"],meta)
            if action=="lineage":
                require(isinstance(target,dict) and set(target)=={"key","date","period"} and
                        target["key"] in q["keys"] and target["period"] in ("a","b"),"血缘引用无效")
                access.date_value(target["date"])
            rights=access.permissions(grants,q,lo,hi,action)
            sid=row["id"];epoch=live["acl_rev"];source=q["source"]
            manifest=json.loads(row["manifest"])
            require(manifest["engine"]==self.engine.id,"快照所需引擎不可用",409)
            info=meta["sources"].get(source)
            require(info and q["model"] in info["models"] and
                    set(q["keys"])<={s["key"] for s in info["catalog"]},"对象不可用",403)
            raw_names=access.raw_names(meta["mapping"],q["model"])
            if q["raw"]:
                require(q["raw"] in raw_names,"对象不可用",403)
                raw_names={q["raw"]}
            cache_key=(role,epoch,sid,digest(encode(q).encode()))
            with self.cache_lock:
                cached=self.cache.get(cache_key)
            if cached is None:
                args=(sid,source,lo,hi,*sorted(raw_names))
                where="snapshot=? AND kind=? AND day BETWEEN ? AND ? AND raw IN ("+",".join("?" for _ in raw_names)+")"
                byte_total=0
                def gather(table):
                    nonlocal byte_total
                    rows=[]
                    for r in db.execute(f"SELECT body FROM {table} WHERE {where} ORDER BY rowid",args):
                        byte_total+=len(r[0].encode())
                        require(byte_total<=64*1024**2,"模型及期间超过读取预算",413)
                        rows.append(json.loads(r[0]))
                    return rows
                q2={**q,"overrides":manifest["config"].get("calendar",[])}
                payload={"query":q2,"dictionary":meta["dictionary"],"mapping":meta["mapping"],
                         "kind":source,"meta":info["meta"],"range":info["range"],"days":info["days"],
                         "facts":gather("facts"),"records":gather("records"),
                         "reviews":manifest["config"].get("reviews",{}).get(source,{})}
        if cached is None:
            value,budget=self.engine.analysis(payload)
            series=value["series"]
        else:
            series=cached
        with self.store.transaction() as db:
            current=db.execute("SELECT acl_rev,snapshot FROM active").fetchone()
            require(current["acl_rev"]==epoch,"授权已更新，请重新查询",409)
            require(not cancellation.get().is_set(),"查询已取消",409)
            rights=access.permissions(access.policy(db,role,sid),q,lo,hi,action)
            if cached is None:
                # Avoid retaining unbounded per-point evidence in the service.
                if len(encode(series).encode())<1024**2:
                    with self.cache_lock:
                        self.cache[cache_key]=series
                        while len(self.cache)>8:
                            self.cache.popitem(last=False)
            return {"snapshot":sid,"queryId":cache_key[-1],"stale":current["snapshot"]!=sid,
                    "calculationPolicy":"仅计算当前快照的合格 S 事实。暂缓记录保留原始血缘，缺口保持为空。",
                    "result":access.project(series,action,rights,target)}

    @staticmethod
    def query_window(query,meta):
        source=query.get("source")
        info=meta["sources"].get(source) if isinstance(source,str) else None
        return access.query_scope(query,info["range"][0] if info and info.get("range") else None)

    def inspect(self,sid,compare_to=None):
        with self.store.transaction() as db:
            row=self.store.one(db,sid)
            metadata=json.loads(row["metadata"]) if row["metadata"] else None
            fields=metadata["fields"] if metadata else []
            before=[]
            base=compare_to or row["parent"]
            if base:
                baseline=self.store.one(db,base)
                require(baseline["metadata"],"对照候选尚未验证",409)
                before=json.loads(baseline["metadata"])["fields"]
            def keyed(fields):
                return {(r["type"],r["family"],r["field"]):r for r in fields}
            old,new=keyed(before),keyed(fields)
            def meaning(r):
                return tuple(r.get(k) for k in ("name","id","q","status")) if r else None
            changes=[{"before":old.get(k),"after":new.get(k)} for k in sorted(old.keys()|new.keys())
                     if row["metadata"] and meaning(old.get(k))!=meaning(new.get(k))]
            return {"id":sid,"state":row["state"],"manifest":row["fingerprint"],"baseRevision":row["base"],
                    "inputs":json.loads(row["manifest"]),"previewReady":bool(row["metadata"]),
                    "accessPreview":access.publication_scope(db,sid,metadata) if metadata else None,
                    "comparedTo":base,"fields":fields,"deferred":[r for r in fields if r["status"]=="暂缓"],"changes":changes,
                    "sources":{k:{"range":v["range"],"catalog":v["catalog"],"models":v["models"]}
                               for k,v in (metadata["sources"] if metadata else {}).items()}}

    def deferred(self,body):
        offset=body.get("offset",0)
        require(type(offset) is int and 0<=offset<=10_000_000 and type(body["dictionaryRow"]) is int,"治理分页无效")
        with self.store.transaction() as db:
            row=self.store.one(db,body["id"])
            args=(row["id"],body["dictionaryRow"])
            rows=db.execute("SELECT kind,sheet,cell,body FROM deferred WHERE snapshot=? AND dictionary_row=? "
                            "ORDER BY kind,sheet,cell LIMIT 101 OFFSET ?",(*args,offset)).fetchall()
            return {"records":[{"source":r[0],"sheet":r[1],"coordinate":r[2],"evidence":json.loads(r[3])}
                               for r in rows[:100]],"next":offset+100 if len(rows)>100 else None}

    def templates(self,role,owner,body=None,include_deleted=False):
        allowed=None
        if role!="admin":
            require(owner!="report","报告模板仅管理员可用",403)
        with self.store.transaction(body is not None) as db:
            _, _, grants, meta = self.visible(db, role)
            presets = (meta or {}).get("presets", {}) if owner != "report" else {}
            if role != "admin":
                allowed = {m["key"] for group in access.catalog(meta,grants) for m in group["keys"]} if meta else set()
            if body is None:
                owners=(owner,) if role=="admin" else (("public",) if role=="guest" else ("public","lab"))
                rows=db.execute("SELECT * FROM templates WHERE owner IN ("+",".join("?" for _ in owners)+")",owners)
                result = [{"owner":"preset","name":name,"revision":0,"value":{"keys":keys}}
                          for name, keys in presets.items() if allowed is None or set(keys) <= allowed]
                for r in rows:
                    value=json.loads(r["body"])
                    if value is None and include_deleted and (role=="admin" or role in ("lab","local") and r["owner"]=="lab"):
                        result.append({"owner":r["owner"],"name":r["name"],"revision":r["revision"],"deleted":True})
                    if value is not None and (allowed is None or set(value["keys"])<=allowed):
                        result.append({"owner":r["owner"],"name":r["name"],"revision":r["revision"],"value":value})
                return result
            require(role=="admin" or (role in ("local","lab") and owner=="lab"),"无模板写权限",403)
            name=body["name"];rev=body["revision"];value=body["value"]
            require(isinstance(name,str) and 0<len(name.strip())<=80 and type(rev) is int,"模板名称或修订无效")
            require(name not in presets,"内置模板名称受保护",409)
            if value is not None and owner!="report":
                require(isinstance(value,dict) and set(value)<={"keys","layout"} and access.unique_strings(value.get("keys"),32)
                        and value["keys"],"模板配置无效")
                if "layout" in value:
                    layout=value["layout"]
                    require(isinstance(layout,dict) and set(layout)=={"cols","zoom","hideAxisGaps"}
                            and type(layout["cols"]) is int and layout["cols"] in (1,2)
                            and type(layout["zoom"]) is int and layout["zoom"] in (0,7,14)
                            and type(layout["hideAxisGaps"]) is bool,"图表布局设置无效")
                if allowed is not None:
                    require(set(value["keys"])<=allowed,"未授权指标",403)
            require(value is None or isinstance(value,dict) and len(encode(value))<=512000,"模板无效")
            existing=db.execute("SELECT revision,body FROM templates WHERE owner=? AND name=?",(owner,name)).fetchone()
            expected=existing["revision"] if existing else 0
            require(rev==expected,
                    "模板修订冲突",409)
            db.execute("INSERT OR REPLACE INTO templates VALUES(?,?,?,?)",(owner,name,expected+1,encode(value)))
            db.execute("INSERT INTO audit(action,subject) VALUES('template',?)",(owner,))
            return {"revision":expected+1}

    def report(self,body):
        sid=body["snapshot"]
        require(set(body)=={"snapshot","source","templateRef"},"报告需要已保存的模板修订")
        ref=body["templateRef"]
        require(isinstance(ref,dict) and set(ref)=={"name","revision"} and type(ref["revision"]) is int,
                "报告模板引用无效")
        with self.store.transaction() as db:
            row=db.execute("SELECT body,revision FROM templates WHERE owner='report' AND name=?",(ref["name"],)).fetchone()
            require(row and row["revision"]==ref["revision"] and row["body"]!="null","报告模板修订已变化",409)
            template=json.loads(row["body"])
        result,budget=self.engine.report(sid,body["source"],template)
        with self.store.transaction() as db:
            excluded=[{"dictionaryRow":r[0],"observations":r[1]} for r in db.execute(
                "SELECT dictionary_row,count(*) FROM deferred WHERE snapshot=? AND kind=? GROUP BY dictionary_row",
                (sid,body["source"]))]
        result["dependencies"]={"source":body["source"],"excludedDeferred":excluded}
        rid=identity();packet=encode(result);sha=digest(packet.encode())
        with self.store.transaction(True) as db:
            db.execute("INSERT INTO reports VALUES(?,?,?,?,?,0)",(rid,sid,encode({**body,"template":template}),packet,sha))
            db.execute("INSERT INTO audit(action,subject) VALUES('report',?)",(rid,))
        return {"id":rid,"snapshot":sid,"fingerprint":sha,"result":result,"budget":budget}

    def saved_report(self,body,confirm):
        with self.store.transaction(confirm) as db:
            row=db.execute("SELECT * FROM reports WHERE id=?",(body["id"],)).fetchone()
            require(row is not None,"报告不存在",404)
            result=json.loads(row["result"])
            if confirm:
                require(row["fingerprint"]==body["fingerprint"] and body.get("confirmed") is True,"需确认已核算版本",409)
                require(not result["audit"]["blockers"],"报告仍有阻断项",422)
                if not row["confirmed"]:
                    inputs=json.loads(row["template"])
                    ref=inputs["templateRef"]
                    latest=db.execute("SELECT revision FROM templates WHERE owner='report' AND name=?",(ref["name"],)).fetchone()
                    active=db.execute("SELECT snapshot FROM active").fetchone()[0]
                    require(active==row["snapshot"] and latest and latest[0]==ref["revision"],"快照或模板已变化，需重算",409)
                    db.execute("UPDATE reports SET confirmed=1 WHERE id=?",(row["id"],))
                    db.execute("INSERT INTO audit(action,subject) VALUES('confirm',?)",(row["id"],))
            generated=db.execute("SELECT strftime('%Y-%m-%dT%H:%M:%SZ',at) FROM audit WHERE action='report' AND subject=? ORDER BY seq LIMIT 1",(row["id"],)).fetchone()
            return {"id":row["id"],"snapshot":row["snapshot"],"templateRef":json.loads(row["template"])["templateRef"],
                    "generatedAt":generated[0] if generated else result["calculation"].get("computedAt"),
                    "source":json.loads(row["template"])["source"],"confirmed":bool(row["confirmed"] or confirm),
                    "fingerprint":row["fingerprint"],"presentation":json.loads(row["template"])["template"].get("presentation"),
                    "result":result}
