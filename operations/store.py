"""Private immutable sources, immutable snapshot contents and versioned governance."""
import hashlib
import json
import os
import re
import sqlite3
import uuid
import zipfile
from contextlib import closing, contextmanager
from pathlib import Path
from tempfile import NamedTemporaryFile

from .runtime import digest, encode

KINDS = {"daily", "master", "mapping", "dictionary"}
LIMIT = 64 * 1024**2
SCHEMA = """
CREATE TABLE IF NOT EXISTS objects(hash TEXT PRIMARY KEY, size INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS snapshots(
 id TEXT PRIMARY KEY, parent TEXT REFERENCES snapshots, base INTEGER NOT NULL,
 state TEXT NOT NULL CHECK(state IN ('DRAFT','VALIDATED','PUBLISHED','RETIRED')),
 manifest TEXT NOT NULL, fingerprint TEXT NOT NULL, metadata TEXT);
CREATE TABLE IF NOT EXISTS inputs(snapshot TEXT REFERENCES snapshots, kind TEXT,
 hash TEXT NOT NULL REFERENCES objects, name TEXT NOT NULL, PRIMARY KEY(snapshot,kind));
CREATE TABLE IF NOT EXISTS active(id INTEGER PRIMARY KEY CHECK(id=1), snapshot TEXT REFERENCES snapshots,
 revision INTEGER NOT NULL, acl_rev INTEGER NOT NULL);
INSERT OR IGNORE INTO active VALUES(1,NULL,0,0);
CREATE TABLE IF NOT EXISTS facts(snapshot TEXT NOT NULL REFERENCES snapshots,kind TEXT,day TEXT,raw TEXT,body TEXT,
 ordinal INTEGER NOT NULL, UNIQUE(snapshot,kind,ordinal));
CREATE INDEX IF NOT EXISTS fact_range ON facts(snapshot,kind,raw,day);
CREATE TABLE IF NOT EXISTS records(snapshot TEXT NOT NULL REFERENCES snapshots,kind TEXT,day TEXT,raw TEXT,body TEXT,
 ordinal INTEGER NOT NULL, UNIQUE(snapshot,kind,ordinal));
CREATE INDEX IF NOT EXISTS record_range ON records(snapshot,kind,raw,day);
CREATE TABLE IF NOT EXISTS deferred(snapshot TEXT NOT NULL REFERENCES snapshots,kind TEXT,dictionary_row INTEGER,
 sheet TEXT,cell TEXT,body TEXT,PRIMARY KEY(snapshot,kind,dictionary_row,sheet,cell));
CREATE TABLE IF NOT EXISTS grants(role TEXT PRIMARY KEY, policy TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS templates(owner TEXT, name TEXT, revision INTEGER NOT NULL, body TEXT NOT NULL,
 PRIMARY KEY(owner,name));
CREATE TABLE IF NOT EXISTS reports(id TEXT PRIMARY KEY, snapshot TEXT NOT NULL REFERENCES snapshots,
 template TEXT NOT NULL,result TEXT NOT NULL,fingerprint TEXT NOT NULL,confirmed INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS audit(seq INTEGER PRIMARY KEY, at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
 action TEXT NOT NULL, subject TEXT NOT NULL);
PRAGMA user_version=2;
"""


class Problem(Exception):
    def __init__(self,status,message):
        super().__init__(message)
        self.status=status


def require(condition, message, status=400):
    if not condition:
        raise Problem(status,message)


def identity():
    return uuid.uuid4().hex


class Store:
    def __init__(self, root):
        self.root=Path(root).resolve()
        self.objects=self.root/"objects"
        self.temp=self.root/"work"
        for folder in (self.objects,self.temp):
            folder.mkdir(parents=True,exist_ok=True)
        self.db=self.root/"ops.sqlite"
        with closing(self.connect()) as db:
            require(db.execute("PRAGMA user_version").fetchone()[0] in (0,2),"未知运营库版本",503)
            if db.execute("PRAGMA user_version").fetchone()[0] == 0:
                require(not db.execute("SELECT 1 FROM sqlite_master WHERE type='table'").fetchone(),
                        "需要空白运营数据库",503)
            db.executescript(SCHEMA)
        self.reconcile_objects()

    def connect(self):
        db=sqlite3.connect(self.db,timeout=8)
        db.row_factory=sqlite3.Row
        db.execute("PRAGMA foreign_keys=ON")
        return db

    @contextmanager
    def transaction(self,write=False):
        with closing(self.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE" if write else "BEGIN")
            yield db

    def object_path(self,sha):
        require(isinstance(sha,str) and re.fullmatch("[0-9a-f]{64}",sha),"文件标识无效")
        return self.objects/sha

    def ingest(self,stream,length):
        require(type(length) is int and 0<length<=LIMIT,"运营文件超出预算",413)
        h=hashlib.sha256()
        with NamedTemporaryFile(dir=self.temp,delete=False) as tmp:
            path=Path(tmp.name)
        try:
            remaining=length
            with path.open("wb") as out:
                while remaining:
                    part=stream.read(min(1024**2,remaining))
                    require(part,"文件未传输完整")
                    remaining-=len(part)
                    out.write(part); h.update(part)
                out.flush(); os.fsync(out.fileno())
            try:
                with zipfile.ZipFile(path) as z:
                    entries=z.infolist()
                    require(0<len(entries)<=5000,"工作簿条目超出预算",413)
                    require("xl/workbook.xml" in z.namelist(),"需要 XLSX 工作簿",422)
                    require(len(set(z.namelist()))==len(entries),"工作簿条目重名",422)
                    for item in entries:
                        require(not item.flag_bits & 1 and not item.filename.startswith(("/","\\")) and
                                "\\" not in item.filename and ":" not in item.filename and
                                ".." not in item.filename.split("/"),"工作簿路径或加密方式不支持",422)
                        require(item.file_size<=360*1024**2 and item.file_size<=1000*max(1,item.compress_size),
                                "工作簿解压预算超限",413)
                    require(sum(i.file_size for i in entries)<=640*1024**2,"工作簿总预算超限",413)
            except zipfile.BadZipFile:
                raise Problem(422,"无效的 XLSX 文件")
            sha=h.hexdigest()
            with self.transaction(True) as db:
                target=self.object_path(sha)
                db.execute("INSERT OR IGNORE INTO objects VALUES(?,?)",(sha,length))
                if target.exists():
                    self.verify(sha,length)
                else:
                    os.replace(path,target)
            return {"hash":sha,"bytes":length}
        finally:
            path.unlink(missing_ok=True)

    def reconcile_objects(self):
        """Remove only unregistered digest files left between rename and database commit."""
        removed=0
        with self.transaction(True) as db:
            for path in self.objects.iterdir():
                if (path.is_file() and not path.is_symlink() and re.fullmatch("[0-9a-f]{64}",path.name)
                    and not db.execute("SELECT 1 FROM objects WHERE hash=?",(path.name,)).fetchone()):
                    path.unlink()
                    removed+=1
        return removed

    def verify(self,sha,size):
        p=self.object_path(sha)
        require(p.is_file() and not p.is_symlink() and p.stat().st_size==size,"原件缺失或大小不符",422)
        with p.open("rb") as f:
            require(hashlib.file_digest(f,"sha256").hexdigest()==sha,"原件指纹不符",422)

    def create(self, files, config, revision, engine, *, migration=None, inherit=None):
        require(isinstance(files,dict) and set(files)<=KINDS and {"mapping","dictionary"}<=set(files)
                and bool({"daily","master"}&set(files)),"需指定字典、模型映射和事实源")
        require(isinstance(config,dict) and set(config)<={"aliases","reviews","calendar","calendarPolicy","maRows","manual","maSource"},
                "快照治理字段无效")
        for k in ("aliases","reviews","maSource"):
            require(isinstance(config.get(k,{}),dict),"治理配置需要对象")
        for k in ("calendar","maRows","manual"):
            require(isinstance(config.get(k,[]),list),"治理配置需要数组")
        for decision in config.get("aliases",{}).values():
            require(isinstance(decision,dict) and decision.get("mode") in ("sum","split","prefer")
                    and isinstance(decision.get("owner"),str) and decision["owner"].strip()
                    and (decision["mode"]!="prefer" or decision.get("raw")),"别名决定缺少依据")
        require(config.get("calendarPolicy","cn_workday") in ("cn_workday","natural"),"完整性日历口径无效")
        calendar=set()
        from .access import date_value
        for override in config.get("calendar",[]):
            require(isinstance(override,dict) and override.get("domain") in ("resource","business")
                    and override.get("action") in ("exclude","missing","pending"),"日历决定无效")
            pair=(date_value(override.get("date")),override["domain"])
            require(pair not in calendar,"日历键重复")
            calendar.add(pair)
        for kind,reviews in config.get("reviews",{}).items():
            require(kind in ("daily","master") and isinstance(reviews,dict),"缺口台账类型无效")
            for key,receipt in reviews.items():
                shape=json.loads(key)
                require(isinstance(shape,list) and isinstance(receipt,dict),"缺口复核键无效")
                if len(shape)==4:
                    shape=json.loads(shape[0])
                require(isinstance(shape,list) and len(shape)>=11 and shape[0]==kind,"缺口复核来源无效")
        require(len(encode(config).encode())<=1024**2,"治理配置超出预算",413)
        with self.transaction(True) as db:
            live=db.execute("SELECT * FROM active").fetchone()
            require(type(revision) is int and revision==live["revision"],"活动修订已变化",409)
            for item in files.values():
                require(isinstance(item,dict) and set(item)=={"hash","name"},"原件描述无效")
                name=item["name"]
                require(isinstance(name,str) and 0<len(name)<=160 and name.lower().endswith(".xlsx") and
                        not re.search(r'[\\/:\x00-\x1f]', name),"文件显示名无效")
                self.object_path(item["hash"])
                require(db.execute("SELECT 1 FROM objects WHERE hash=?",(item["hash"],)).fetchone(),"原件不存在",422)
            if inherit:
                source=self.one(db,inherit)
                inherited=json.loads(source["manifest"]).get("legacyCapture")
                if inherited and source["state"] in ("DRAFT","VALIDATED"):
                    require(source["base"]==revision,"迁移基准已变化",409)
                    saved=db.execute("SELECT templates FROM legacy_staging WHERE snapshot=?",(inherit,)).fetchone()
                    require(saved and digest(saved[0].encode())==inherited["templatesHash"],"迁移索引不完整",422)
                    migration={"capture":inherited["hash"],"namespace":inherited["namespace"],"templates":json.loads(saved[0])}
            if migration:
                payload_hash=digest(encode([files,config,engine,migration["templates"]]).encode())
                db.execute("CREATE TABLE IF NOT EXISTS legacy_staging(capture TEXT,namespace TEXT,base INTEGER,payload_hash TEXT,snapshot TEXT REFERENCES snapshots,templates TEXT NOT NULL,PRIMARY KEY(capture,namespace,base,payload_hash))")
                previous=db.execute("SELECT snapshot FROM legacy_staging WHERE capture=? AND namespace=? AND base=? AND payload_hash=?",
                                    (migration["capture"],migration["namespace"],revision,payload_hash)).fetchone()
                if previous:
                    row=self.one(db,previous[0])
                    return {"id":row["id"],"baseRevision":revision,"manifest":row["fingerprint"]}
            sid=identity()
            manifest={"schema":1,"engine":engine,"files":files,"config":config}
            if migration:
                manifest["legacyCapture"]={"hash":migration["capture"],"namespace":migration["namespace"],
                    "templatesHash":digest(encode(migration["templates"]).encode())}
            body=encode(manifest); sha=digest(body.encode())
            db.execute("INSERT INTO snapshots VALUES(?,?,?,'DRAFT',?,?,NULL)",(sid,live["snapshot"],revision,body,sha))
            db.executemany("INSERT INTO inputs VALUES(?,?,?,?)",((sid,k,v["hash"],v["name"]) for k,v in files.items()))
            if migration:
                db.execute("INSERT INTO legacy_staging VALUES(?,?,?,?,?,?)",(migration["capture"],migration["namespace"],revision,payload_hash,sid,encode(migration["templates"])))
            db.execute("INSERT INTO audit(action,subject) VALUES('candidate',?)",(sid,))
        return {"id":sid,"baseRevision":revision,"manifest":sha}

    def one(self,db,sid):
        row=db.execute("SELECT * FROM snapshots WHERE id=?",(sid,)).fetchone()
        require(row is not None,"快照不可用",404)
        return row

    def ensure_objects(self,db,sid):
        for row in db.execute("SELECT o.hash,o.size FROM inputs i JOIN objects o ON i.hash=o.hash WHERE snapshot=?",(sid,)):
            self.verify(row["hash"],row["size"])

    def accept(self,sid,stage,engine):
        with closing(self.connect()) as db, db:
            db.execute("ATTACH DATABASE ? AS stage",(str(stage),))
            db.execute("BEGIN IMMEDIATE")
            row=self.one(db,sid)
            require(row["state"]=="DRAFT","候选状态已变化",409)
            require(json.loads(row["manifest"])["engine"]==engine,"引擎版本已变化",409)
            meta=db.execute("SELECT body FROM stage.metadata").fetchone()[0]
            for table in ("facts","records"):
                db.execute(f"INSERT INTO main.{table} SELECT ?,kind,day,raw,body,ROW_NUMBER() OVER (PARTITION BY kind ORDER BY rowid) FROM stage.{table}",(sid,))
            db.execute("INSERT INTO main.deferred SELECT ?,kind,dictionary_row,sheet,cell,body FROM stage.deferred",(sid,))
            db.execute("UPDATE snapshots SET metadata=?,state='VALIDATED' WHERE id=?",(meta,sid))
            db.execute("INSERT INTO audit(action,subject) VALUES('validate',?)",(sid,))

    def switch_active(self,db,sid,revision,acl_revision):
        if acl_revision is not None:
            require(type(acl_revision) is int and db.execute("SELECT acl_rev FROM active").fetchone()[0]==acl_revision,
                    "账号授权已变化，请重新核对发布后的可见范围",409)
        cur=db.execute("UPDATE active SET snapshot=?,revision=revision+1 WHERE id=1 AND revision=?",(sid,revision))
        require(cur.rowcount==1,"活动修订已变化",409)
        db.execute("UPDATE snapshots SET state='RETIRED' WHERE state='PUBLISHED'")
        db.execute("UPDATE snapshots SET state='PUBLISHED' WHERE id=?",(sid,))

    def reactivate(self,sid,revision,sha,engine,acl_revision=None):
        with self.transaction(True) as db:
            row=self.one(db,sid)
            require(type(revision) is int and row["state"]=="RETIRED" and row["fingerprint"]==sha and
                    json.loads(row["manifest"])["engine"]==engine,"回切输入或引擎不匹配",409)
            self.ensure_objects(db,sid)
            self.switch_active(db,sid,revision,acl_revision)
            db.execute("INSERT INTO audit(action,subject) VALUES('reactivate',?)",(sid,))
        return {"id":sid,"revision":revision+1,"manifest":sha}

    def publish(self,sid,revision,sha,engine,acl_revision=None):
        with self.transaction(True) as db:
            row=self.one(db,sid)
            require(row["state"]=="VALIDATED" and row["base"]==revision and type(revision) is int and
                    row["fingerprint"]==sha and json.loads(row["manifest"])["engine"]==engine,"候选或基准已变化",409)
            self.ensure_objects(db,sid)
            self.switch_active(db,sid,revision,acl_revision)
            legacy=json.loads(row["manifest"]).get("legacyCapture")
            if legacy:
                ledger=db.execute("SELECT templates FROM legacy_staging WHERE snapshot=?",(sid,)).fetchone()
                require(ledger and digest(ledger[0].encode())==legacy["templatesHash"],"迁移模板索引损坏",422)
                for owner,records in json.loads(ledger[0]).items():
                    for name,value in records.items():
                        data=encode(value)
                        existing=db.execute("SELECT body FROM templates WHERE owner=? AND name=?",(owner,name)).fetchone()
                        require(not existing or existing[0]==data,"同名历史模板内容冲突，请对账",409)
                        db.execute("INSERT OR IGNORE INTO templates VALUES(?,?,1,?)",(owner,name,data))
            db.execute("INSERT INTO audit(action,subject) VALUES('publish',?)",(sid,))
        return {"id":sid,"revision":revision+1,"manifest":sha}
