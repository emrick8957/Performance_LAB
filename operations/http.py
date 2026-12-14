import hashlib
from uuid import uuid4
import hmac
import json
import sqlite3
from urllib.parse import parse_qs, urlsplit

from . import access
from .runtime import encode
from .store import Problem, require

READ = {"catalog","snapshot","session","analysis-templates"}
PUBLIC_POST = {"query","lineage","export","visibility","analysis-templates"}
ADMIN = {"reconcile","integrity","review-gaps","report-preset","upload","candidates","validate","inspect","publish","access","report-templates","public-templates",
         "reports/calculate","reports/read","reports/confirm","archives/read","status","deferred","reactivate","history"}
# Accepted envelopes at the API boundary. Member schemas are checked by the domain functions.
ENVELOPES = {
    "analysis-templates":{"name","revision","value"},
    "admin/reconcile":{"id"},
    "admin/integrity":{"snapshot","source","start","end","metric","filter","offset"},
    "admin/review-gaps":{"snapshot","source","start","end","metric","filter","author","keys","revision"},
    "admin/candidates":{"files","config","revision","basedOn"}, "admin/validate":{"id"},
    "admin/inspect":{"id","compareTo"}, "admin/deferred":{"id","dictionaryRow","offset"},
    "admin/publish":{"id","manifest","revision","aclRevision"}, "admin/reactivate":{"id","manifest","revision","aclRevision"},
    "admin/access":{"role","grants","revision"}, "admin/public-templates":{"name","revision","value"},
    "admin/report-templates":{"name","revision","value"}, "admin/history":{"type","offset"},
    "admin/archives/read":{"capture","index"},
    "admin/reports/calculate":{"snapshot","source","templateRef","view"}, "admin/reports/read":{"id","view"},
    "admin/reports/confirm":{"id","fingerprint","confirmed","view"}
}
ADMIN_READ = {"report-preset","status","public-templates","report-templates","access"}


def token(service,role):
    return hmac.new(service.write_token.encode(),role.encode(),hashlib.sha256).hexdigest()


def request(service,mode,env):
    method=env["REQUEST_METHOD"]; path=env["PATH_INFO"].removeprefix("/api/ops/")
    admin=mode=="admin"
    role=mode
    if mode=="public":
        given=env.get("HTTP_X_OPS_UPSTREAM","")
        require(hmac.compare_digest(given.encode(),service.gateway_token.encode()),"需要网关身份",403)
        role=env.get("HTTP_X_OPS_ACCOUNT","")
        require(role in {"lab","guest"},"需要网关身份",403)
    if path.startswith("admin/"):
        require(admin,"地址不可用",404)
        route=path[6:]
        require(route in ADMIN,"地址不可用",404)
        safe=method in ("GET","HEAD") and route in ADMIN_READ
        require(safe or method=="POST" and route!="status","方法无效",405)
    else:
        require(path in READ|PUBLIC_POST,"地址不可用",404)
        safe=method in ("GET","HEAD") and path in READ
        require(safe or method=="POST" and path in PUBLIC_POST,"方法无效",405)
        if admin:
            require(path=="session","请使用管理入口",403)
        if role=="guest":
            require(safe or path in {"query","lineage","visibility"},"游客无权执行该操作",403)
    if method=="POST":
        origin=env.get("HTTP_ORIGIN")
        require((not origin or urlsplit(origin).netloc.lower()==env.get("HTTP_HOST","").lower())
                and env.get("HTTP_SEC_FETCH_SITE")!="cross-site","来源无效",403)
        if path not in ("query","lineage","visibility","export"):
            supplied=env.get("HTTP_X_OPS_CSRF","")
            require(hmac.compare_digest(supplied.encode(),token(service,role).encode()),"写入令牌无效",403)
        length=int(env.get("CONTENT_LENGTH") or "0")
        if path=="admin/upload":
            require(env.get("CONTENT_TYPE","")=="application/octet-stream","需要二进制 XLSX")
            return service.store.ingest(env["wsgi.input"],length)
        require(env.get("CONTENT_TYPE","").split(";")[0]=="application/json","需要 JSON")
        require(0<length<=2*1024**2,"请求超过预算",413)
        body=json.loads(env["wsgi.input"].read(length))
        require(isinstance(body,dict),"请求需要对象")
        require(path not in ENVELOPES or set(body)<=ENVELOPES[path],"请求包含未知字段")
    else:
        body=None
    if path=="session":
        return {"role":role,"csrf":None if role=="guest" else token(service,role)}
    if path in ("catalog","snapshot"):
        result=service.catalog(role)
        if path=="snapshot":
            result.pop("items")
        return result
    if path=="visibility":
        require(set(body)=={"snapshot","query"} and isinstance(body["snapshot"],str),"查询结构无效")
        require(isinstance(body["query"],dict),"查询结构无效")
        with service.store.transaction() as db:
            live,row,grants,meta=service.visible(db,role,body["snapshot"])
            require(row is not None,"对象不可用",403)
            q,lo,hi=service.query_window(body["query"],meta)
            access.permissions(grants,q,lo,hi,"query")
            return {"stale":body["snapshot"]!=live["snapshot"]}
    if path in ("query","lineage","export"):
        return service.calculate(role,body,path)
    include_deleted=parse_qs(env.get("QUERY_STRING","")).get("includeDeleted")==["1"]
    if path=="analysis-templates":
        return service.templates(role,"lab",body,include_deleted)
    if route in ("integrity","review-gaps"):
        return service.presence.run(body,write=route=="review-gaps")
    if route=="report-preset":
        require(safe,"方法无效",405)
        return json.loads(service.engine.rt.config["businessPreset"])
    if route=="status":
        with service.store.transaction() as db:
            return dict(db.execute("SELECT snapshot,revision,acl_rev FROM active").fetchone())
    if route=="candidates":
        return service.store.create(body["files"],body.get("config",{}),body["revision"],service.engine.id,inherit=body.get("basedOn"))
    if route in ("validate","reconcile"):
        row,manifest,retired=service.presence.reconcile(body["id"])
        if route=="reconcile":
            if retired:
                replacement=service.store.create(manifest["files"],manifest["config"],row["base"],service.engine.id,inherit=row["id"])
                return {"id":replacement["id"],"retired":retired}
            return {"id":row["id"],"retired":0}
        require(retired==0,"来源变化，需要先核对已修复的缺口",409)
        return service.engine.validate(body["id"])
    if route=="inspect":
        return service.inspect(body["id"],body.get("compareTo"))
    if route=="archives/read":
        from .migrate_workspace import archives
        require(set(body)=={"capture","index"} and body["capture"] is not None,"归档参数无效")
        return archives(service.store,body["capture"],body["index"])
    if route=="history":
        offset=body.get("offset",0)
        require(type(offset) is int and 0<=offset<=10_000_000,"历史分页无效")
        if body.get("type")=="archives":
            from .migrate_workspace import archives
            return archives(service.store,offset=offset)
        with service.store.transaction() as db:
            if body.get("type")=="snapshots":
                sql="SELECT id,parent,base,state,fingerprint FROM snapshots ORDER BY rowid DESC"
            else:
                require(body.get("type")=="reports","历史类型无效")
                sql="SELECT id,snapshot,fingerprint,confirmed FROM reports ORDER BY rowid DESC"
            rows=db.execute(sql+" LIMIT 101 OFFSET ?",(offset,)).fetchall()
            return {"items":[dict(r) for r in rows[:100]],"next":offset+100 if len(rows)>100 else None}
    if route=="deferred":
        return service.deferred(body)
    if route=="reactivate":
        return service.store.reactivate(body["id"],body["revision"],body["manifest"],service.engine.id,body.get("aclRevision"))
    if route=="publish":
        return service.store.publish(body["id"],body["revision"],body["manifest"],service.engine.id,body.get("aclRevision"))
    if route=="access":
        if safe:
            with service.store.transaction() as db:
                revision=db.execute("SELECT acl_rev FROM active").fetchone()[0]
                return {"revision":revision,"roles":{r[0]:json.loads(r[1]) for r in db.execute("SELECT role,policy FROM grants")}}
        return access.configure(service.store,body)
    if route in ("report-templates","public-templates"):
        return service.templates(role,"report" if route=="report-templates" else "public",body,include_deleted)
    view=body.pop("view","full")
    require(view in ("full","display","receipt"),"报告视图无效")
    result=service.report(body) if route=="reports/calculate" else service.saved_report(body,route=="reports/confirm")
    if view=="receipt":
        return {k:result[k] for k in ("id","snapshot","fingerprint","confirmed") if k in result}
    if view=="display":
        # The original renderer uses usageConflicts from detail. The full immutable result retains every observation.
        calculation=result["result"]["calculation"]
        for group in ("results","blocks"):
            for entry in calculation[group]:
                entry.pop("evidence",None)
                entry.pop("previousDetail",None)
                detail=entry.pop("detail",None)
                if isinstance(detail,dict) and "usageConflicts" in detail:
                    entry["detail"]={"usageConflicts":detail["usageConflicts"]}
    return result


def dispatch(service,mode,env,start,reply):
    try:
        result=request(service,mode,env)
        if mode=="admin" and env["PATH_INFO"]=="/api/ops/admin/archives/read":
            from contextlib import closing
            length=result.stat().st_size
            stream=result.open("rb")
            def chunks():
                with closing(stream):
                    yield from iter(lambda:stream.read(65536),b"")
            start("200 OK",[("Content-Type","application/octet-stream"),("Content-Length",str(length)),
                            ("Content-Disposition","attachment"),("Cache-Control","no-store"),
                            ("Content-Security-Policy","sandbox; default-src 'none'"),("X-Content-Type-Options","nosniff")])
            return chunks()
        code=200
    except Problem as e:
        code=e.status
        result={"error": {
            403: "当前账号无权使用此数据或操作，请核对登录身份。",
            404: "未找到对应版本或记录，请刷新后重新选择。",
            409: "数据或授权已变化，请保留输入，刷新后重新核对。",
            413: "内容过大，请减少一次提交的内容。",
            422: "校验未通过，请检查原文件、配置及计算条件。",
        }.get(code, "请求未完成，请核对操作条件。")}
    except (KeyError,TypeError,ValueError,OverflowError,RecursionError):
        code,result=400,{"error":"请求字段或格式无效"}
    except (OSError,sqlite3.Error):
        code,result=503,{"error":"服务暂不可用"}
    except Exception:
        code,result=500,{"error":"服务异常，请先核对操作结果，避免重复提交。"}
    if code >= 400:
        result.update(requestId=uuid4().hex, category="operations",
                      code={403:"ACCESS_DENIED",409:"REVISION_STALE",413:"FILE_TOO_LARGE",
                            422:"VALIDATION_FAILED"}.get(code, "SERVICE_ERROR" if code>=500 else "INVALID_REQUEST"))
    from http import HTTPStatus
    return reply(start,f"{code} {HTTPStatus(code).phrase}",result,env["REQUEST_METHOD"])
