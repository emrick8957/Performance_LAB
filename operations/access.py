from datetime import date, datetime, timedelta, timezone
import json

from .runtime import encode
from .store import require

LINEAGE = {"sheet","cell","row","masterRow","raw","rawModel","field","unit","value","window","agg"}
ROLES = {"lab","guest","local"}


def date_value(value):
    require(isinstance(value,str) and len(value)==10,"日期格式无效")
    try:
        result=date.fromisoformat(value)
    except ValueError:
        raise ValueError("日期格式无效") from None
    require(result.isoformat()==value,"日期格式无效")
    return result


def unique_strings(items,limit):
    return (isinstance(items,list) and len(items)<=limit and all(isinstance(x,str) and 0<len(x)<=500 for x in items)
            and len(set(items))==len(items))


def expires(grant):
    value = grant.get("expiresAt")
    if value is None:
        return None
    require(isinstance(value,str) and len(value)<=35,"有效期格式无效")
    instant = datetime.fromisoformat(value)
    require(instant.tzinfo is not None,"有效期需要时区")
    return instant


def check_policy(grants):
    require(isinstance(grants,list) and len(grants)<=256,"授权清单无效")
    for g in grants:
        require(isinstance(g,dict) and set(g)-{"expiresAt","snapshot","followActive","followEnd"}==
                {"source","model","keys","from","to","raw","fields","export"},"授权字段无效")
        require(all(type(g.get(k,False)) is bool for k in ("followActive","followEnd")) and
                (not g.get("followEnd") or g.get("followActive")),"日期跟随需要启用版本跟随")
        expires(g)
        require(g["source"] in ("daily","master") and isinstance(g["model"],str) and 0<len(g["model"])<=256,"授权对象无效")
        require(unique_strings(g["keys"],128) and g["keys"] and unique_strings(g["fields"],len(LINEAGE))
                and set(g["fields"])<=LINEAGE,"授权指标或血缘无效")
        require(type(g["raw"]) is bool and type(g["export"]) is bool and date_value(g["from"])<=date_value(g["to"]),"授权范围无效")


def effective_grants(db, role, sid, meta, current):
    """Resolve one snapshot. Only an active version can use a rolling grant."""
    row=db.execute("SELECT policy FROM grants WHERE role=?",(role,)).fetchone()
    if not row:
        # An explicit empty list revokes local access. Recovery also starts closed.
        if role!="local" or not current or db.execute("SELECT 1 FROM audit WHERE action='restore' LIMIT 1").fetchone():
            return []
        return [{"snapshot":sid,"source":source,"model":model,"from":info["range"][0],"to":info["range"][1],
                 "keys":[spec["key"] for spec in info["catalog"]],"raw":True,"fields":[],"export":False}
                for source,info in meta["sources"].items() if info.get("range") and info.get("catalog")
                for model in info["models"]]
    now = datetime.now(timezone.utc)
    grants=[]
    for grant in json.loads(row[0]):
        expiry=expires(grant)
        if expiry and expiry<=now:
            continue
        if current and grant.get("followActive"):
            src=meta["sources"].get(grant["source"])
            if not src or not src.get("range") or grant["model"] not in src["models"]:
                continue
            allowed={spec["key"] for spec in src["catalog"]}
            keys=[key for key in grant["keys"] if key in allowed]
            start=max(grant["from"],src["range"][0])
            end=src["range"][1] if grant.get("followEnd") else min(grant["to"],src["range"][1])
            if not keys or start>end:
                continue
            grant={**grant,"snapshot":sid,"keys":keys,"from":start,"to":end}
        elif grant.get("snapshot")!=sid:
            continue
        if role in ("lab","guest"):
            grant={**grant,"raw":False,"fields":[f for f in grant["fields"] if f!="rawModel"]}
        grants.append(grant)
    return grants


def policy(db,role,sid=None):
    active=db.execute("SELECT snapshot FROM active").fetchone()[0]
    sid=sid or active
    row=db.execute("SELECT metadata FROM snapshots WHERE id=? AND state IN ('PUBLISHED','RETIRED')",(sid,)).fetchone()
    if not row:
        return []
    return effective_grants(db,role,sid,json.loads(row[0]),sid==active)


def publication_scope(db,sid,meta):
    counts={}
    for role in sorted(ROLES):
        grants=effective_grants(db,role,sid,meta,True)
        groups=catalog(meta,grants)
        counts[role]={source:len({g["model"] for g in groups if g["source"]==source})
                      for source in meta["sources"]}
    return {"aclRevision":db.execute("SELECT acl_rev FROM active").fetchone()[0],"models":counts}


def configure(store,body):
    role=body["role"];require(role in ROLES,"授权主体无效")
    grants=body["grants"];check_policy(grants)
    rev=body["revision"];require(type(rev) is int,"授权修订无效")
    with store.transaction(True) as db:
        cur=db.execute("UPDATE active SET acl_rev=acl_rev+1 WHERE acl_rev=?",(rev,))
        require(cur.rowcount==1,"授权已变化",409)
        active=db.execute("SELECT snapshot FROM active").fetchone()[0]
        pinned=[]
        for grant in grants:
            sid=grant.get("snapshot",active)
            require(isinstance(sid,str) and sid,"授权需要已发布的快照",409)
            require(store.one(db,sid)["state"] in ("PUBLISHED","RETIRED"),"授权需要已发布的快照",409)
            pinned.append({**grant,"snapshot":sid})
        db.execute("INSERT OR REPLACE INTO grants VALUES(?,?)",(role,encode(pinned)))
        db.execute("INSERT INTO audit(action,subject) VALUES('access',?)",(role,))
    return {"revision":rev+1}


def query_scope(body, source_start=None):
    q=dict(body)
    require(set(q)<={"source","model","raw","keys","start","end","bStart","bEnd","customB","calendar"},"分析查询包含未知字段")
    require(q.get("source") in ("daily","master") and isinstance(q.get("model"),str)
            and 0<len(q["model"])<=256 and isinstance(q.get("raw",""),str),"模型或源无效")
    require(q.get("calendar") in ("natural","cn_workday") and unique_strings(q.get("keys"),32) and q["keys"],"指标或日历无效")
    start,end=date_value(q["start"]),date_value(q["end"])
    n=(end-start).days+1
    require(1<=n<=400 and type(q.get("customB",False)) is bool,"期间超出预算",413)
    if q.get("customB"):
        a,b=date_value(q["bStart"]),date_value(q["bEnd"])
    else:
        a,b=start-timedelta(days=n),start-timedelta(days=1)
    require(1<=(b-a).days+1<=400 and (max(end,b)-min(start,a)).days<800,"对比期间超出预算",413)
    read_from=min(start,a).isoformat()
    if source_start and not q.get("customB"):
        # An automatic comparison can precede the first observation. Keep the
        # full display period, while checking A and every existing B date.
        read_from=max(read_from,min(source_start,start.isoformat()))
    q.update(customB=True,bStart=a.isoformat(),bEnd=b.isoformat(),raw=q.get("raw",""))
    return q,read_from,max(end,b).isoformat()


def permissions(grants,q,lo,hi,action):
    rights={}
    for key in q["keys"]:
        valid=[g for g in grants if g["source"]==q["source"] and g["model"]==q["model"] and
               key in g["keys"] and g["from"]<=lo and hi<=g["to"] and (not q["raw"] or g["raw"])
               and (action!="export" or g["export"])]
        require(valid,"对象不可用",403)
        rights[key]=set().union(*(set(g["fields"])-(set() if g["raw"] else {"rawModel"}) for g in valid))
    return rights


def raw_names(mapping,model):
    registered={}
    for raw,standard,scene,*_ in mapping["rows"]:
        if raw:
            registered.setdefault(raw,set()).add((standard,scene))
    return {raw for raw,members in registered.items() if len(members)==1 and next(iter(members))[0]==model}


def catalog(meta,grants):
    visible=[]
    for g in grants:
        src=meta["sources"].get(g["source"])
        if not src or g["model"] not in src["models"]:
            continue
        start=max(src["range"][0],g["from"]); end=min(src["range"][1],g["to"])
        specs=[s for s in src["catalog"] if s["key"] in g["keys"]]
        if start<=end and specs:
            raw=raw_names(meta["mapping"],g["model"]) if g["raw"] else []
            visible.append({"source":g["source"],"model":g["model"],"raw":sorted(set(raw)),
                            "from":start,"to":end,"keys":specs})
    return visible


def project(series,action,rights,target):
    """Allowlisted fields at every level, including nested summary.last and lineage."""
    result=[]
    for item in series:
        key=item["spec"]["key"]
        if action=="lineage":
            if key==target["key"]:
                for pt in item[target["period"]]["points"]:
                    if pt["date"]==target["date"]:
                        allowed=rights[key];require(allowed,"血缘不可用",403)
                        return [{k:v for k,v in ev.items() if k in allowed} for ev in pt["evidence"]]
            continue
        clean={"spec":item["spec"],"comparison":item["comparison"]}
        for side in ("a","b"):
            period=item[side]
            points=[{k:p[k] for k in ("date","eligible","status","value")} for p in period["points"]]
            summary={k:v for k,v in period["summary"].items() if k in
                     ("observed","expected","partial","value","min","max","minDates","maxDates","direction","reasons")}
            last=period["summary"]["last"]
            summary["last"]={k:last[k] for k in ("date","value")} if last else None
            clean[side]={"points":points,"summary":summary}
        result.append(clean)
    require(action!="lineage","血缘不可用",404)
    return result
