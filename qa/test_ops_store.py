"""Isolated transaction and recovery regression. Only generated, non-customer fixtures."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from io import BytesIO
import json
from pathlib import Path
import sqlite3
import sys
from tempfile import TemporaryDirectory
import unittest
from zipfile import ZipFile

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from operations import access, backup
from operations.store import Problem, Store


class StoreTest(unittest.TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.store = Store(self.root / "ops")
        workbook = BytesIO()
        with ZipFile(workbook, "w") as archive:
            archive.writestr("xl/workbook.xml", "<workbook/>")
        self.bytes = workbook.getvalue()
        self.sha = self.store.ingest(BytesIO(self.bytes), len(self.bytes))["hash"]
        self.files = {key: {"name":key+".xlsx", "hash":self.sha} for key in ("mapping","dictionary","daily")}
        self.stage = self.root / "stage.sqlite"
        with closing(sqlite3.connect(self.stage)) as db, db:
            db.execute("CREATE TABLE metadata(body TEXT)")
            db.execute("INSERT INTO metadata VALUES(?)", ('{"fields":[],"sources":{}}',))
            for table in ("facts","records"):
                db.execute(f"CREATE TABLE {table}(kind,day,raw,body)")
                db.execute(f"INSERT INTO {table} VALUES('daily','2001-01-01','sample','{{}}')")
            db.execute("CREATE TABLE deferred(kind,dictionary_row,sheet,cell,body)")

    def candidate(self, rev=0):
        c = self.store.create(self.files, {}, rev, "engine")
        self.store.accept(c["id"], self.stage, "engine")
        return c

    def publish(self, candidate):
        return self.store.publish(candidate["id"],candidate["baseRevision"],candidate["manifest"],"engine")

    def active(self):
        with self.store.transaction() as db:
            return tuple(db.execute("SELECT snapshot,revision FROM active").fetchone())

    def test_automatic_reference_before_source_start(self):
        query={"source":"daily","model":"Sample","keys":["k"],"calendar":"natural",
               "start":"2026-09-07","end":"2026-09-07"}
        parsed,lo,hi=access.query_scope(query,"2026-09-07")
        self.assertEqual((parsed["bStart"],lo,hi),("2026-09-06","2026-09-07","2026-09-07"))
        grant={"source":"daily","model":"Sample","keys":["k"],"from":lo,"to":hi,"fields":[],"raw":False}
        self.assertEqual(access.permissions([grant],parsed,lo,hi,"query"),{"k":set()})
        for explicit in ({**query,"customB":True,"bStart":"2026-09-06","bEnd":"2026-09-06"},
                         {**query,"start":"2026-09-06"}):
            with self.assertRaises(Problem):
                access.permissions([grant],*access.query_scope(explicit,"2026-09-07"),"query")
        # A narrower policy must cover all existing observations in the reference period.
        with self.assertRaises(Problem):
            access.permissions([grant],*access.query_scope(query,"2026-09-01"),"query")

    def test_parallel_publish_and_pointer_reactivation(self):
        candidates = [self.candidate(), self.candidate()]
        def compete(c):
            try:
                self.publish(c)
                return 200
            except Problem as exc:
                return exc.status
        with ThreadPoolExecutor(2) as pool:
            self.assertEqual(sorted(pool.map(compete,candidates)),[200,409])
        first,rev = self.active()
        second = self.candidate(rev)
        self.publish(second)
        original = next(c for c in candidates if c["id"]==first)
        self.store.reactivate(first,2,original["manifest"],"engine")
        self.assertEqual(self.active(),(first,3))
        with self.assertRaises(Problem):
            self.store.reactivate(second["id"],2,second["manifest"],"engine")

    def test_migrated_templates_share_publication_transaction(self):
        assets={"capture":"archived","namespace":"studio","templates":{"lab":{"saved":{"keys":["one"]}},"report":{}}}
        c=self.store.create(self.files,{},0,"engine",migration=assets)
        self.assertEqual(c,self.store.create(self.files,{},0,"engine",migration=assets))
        replacement=self.store.create(self.files,{"manual":[]},0,"engine",inherit=c["id"])
        with self.store.transaction(True) as db:
            self.assertFalse(db.execute("SELECT * FROM templates").fetchone())
            db.execute("INSERT INTO templates VALUES('lab','saved',1,'null')")
        self.store.accept(replacement["id"],self.stage,"engine")
        with self.assertRaises(Problem):self.store.publish(replacement["id"],0,replacement["manifest"],"engine")
        self.assertEqual(self.active(),(None,0))
        with self.store.transaction(True) as db:db.execute("DELETE FROM templates WHERE owner='lab' AND name='saved'")
        self.store.publish(replacement["id"],0,replacement["manifest"],"engine")
        with self.store.transaction() as db:
            self.assertEqual(db.execute("SELECT name FROM templates WHERE owner='lab'").fetchone()[0],"saved")

    def test_rollback_after_pointer_write_and_retry(self):
        candidate = self.candidate()
        with self.store.transaction(True) as db:
            db.execute("CREATE TRIGGER reject BEFORE INSERT ON audit WHEN NEW.action='publish' "
                       "BEGIN SELECT RAISE(ABORT,'test'); END")
        with self.assertRaises(sqlite3.IntegrityError):
            self.publish(candidate)
        self.assertEqual(self.active(),(None,0))
        with self.store.transaction(True) as db:
            self.assertEqual(self.store.one(db,candidate["id"])["state"],"VALIDATED")
            db.execute("DROP TRIGGER reject")
        self.publish(candidate)
        self.assertEqual(self.active(),(candidate["id"],1))

    def test_bad_stage_and_corrupt_object_preserve_active(self):
        first=self.candidate()
        self.publish(first)
        other=self.store.create(self.files,{},1,"engine")
        with closing(sqlite3.connect(self.stage)) as db,db:
            db.execute("ALTER TABLE deferred RENAME TO broken")
        with self.assertRaises(sqlite3.Error):
            self.store.accept(other["id"],self.stage,"engine")
        with self.store.transaction() as db:
            self.assertEqual(self.store.one(db,other["id"])["state"],"DRAFT")
            self.assertEqual(db.execute("SELECT COUNT(*) FROM facts WHERE snapshot=?",(other["id"],)).fetchone()[0],0)
        with closing(sqlite3.connect(self.stage)) as db,db:
            db.execute("ALTER TABLE broken RENAME TO deferred")
        self.store.accept(other["id"],self.stage,"engine")
        self.store.object_path(self.sha).write_bytes(b"X"*len(self.bytes))
        with self.assertRaises(Problem):
            self.publish(other)
        self.assertEqual(self.active(),(first["id"],1))

    def test_reopen_recovers_unregistered_object_after_interruption(self):
        import hashlib
        payload=b"fixture for interrupted rename"
        path=self.store.object_path(hashlib.sha256(payload).hexdigest())
        path.write_bytes(payload)
        reopened=Store(self.store.root)
        self.assertFalse(path.exists())
        self.assertEqual(reopened.object_path(self.sha).read_bytes(),self.bytes)

    def test_grants_are_pinned_and_revocation_applies_to_retired_versions(self):
        first=self.candidate()
        self.publish(first)
        scope={"model":"sample","from":"2001-01-01","to":"2001-01-03","source":"daily","keys":["key"],
               "raw":False,"export":False,"fields":["rawModel","cell"]}
        access.configure(self.store,{"role":"lab","revision":0,"grants":[scope]})
        second=self.candidate(1)
        self.publish(second)
        with self.store.transaction() as db:
            self.assertEqual(access.policy(db,"lab"),[])
            policy=access.policy(db,"lab",first["id"])
            rights=access.permissions(policy,{"source":"daily","model":"sample","keys":["key"],"raw":""},
                                      "2001-01-01","2001-01-03","lineage")
            self.assertEqual(rights["key"],{"cell"})
        access.configure(self.store,{"role":"lab","revision":1,"grants":[]})
        with self.store.transaction() as db:
            self.assertEqual(access.policy(db,"lab",first["id"]),[])
        with self.assertRaises(Problem):
            access.configure(self.store,{"role":"lab","revision":1,"grants":[scope]})
        draft=self.store.create(self.files,{},2,"engine")
        with self.assertRaises(Problem):
            access.configure(self.store,{"role":"lab","revision":2,"grants":[{**scope,"snapshot":draft["id"]}]})
        with self.store.transaction() as db:
            self.assertEqual(db.execute("SELECT acl_rev FROM active").fetchone()[0],2)

    def test_rolling_access_preview_publish_and_restore(self):
        def make(revision, end, models):
            info={"range":["2001-01-01",end],"models":models,"catalog":[{"key":"a"},{"key":"b"}]}
            meta={"fields":[],"sources":{"daily":info},"mapping":{"rows":[["original","Sample","S"]]}}
            with closing(sqlite3.connect(self.stage)) as stage,stage:
                stage.execute("UPDATE metadata SET body=?",(json.dumps(meta),))
            return self.candidate(revision)

        first=make(0,"2001-01-03",["Sample"])
        self.publish(first)
        scope={"model":"Sample","from":"2001-01-02","to":"2001-01-03","source":"daily","keys":["a"],
               "raw":True,"export":False,"fields":["rawModel"],"followActive":True}
        access.configure(self.store,{"role":"lab","revision":0,"grants":[{**scope,"followEnd":True}]})
        second=make(1,"2001-01-08",["Sample","New"])
        with self.store.transaction() as db:
            meta=json.loads(self.store.one(db,second["id"])["metadata"])
            preview=access.publication_scope(db,second["id"],meta)
            self.assertEqual(preview["models"],{"lab":{"daily":1},"guest":{"daily":0},"local":{"daily":2}})
            self.assertEqual(access.policy(db,"lab",second["id"]),[])
        access.configure(self.store,{"role":"guest","revision":1,"grants":[scope]})
        with self.assertRaises(Problem):
            self.store.publish(second["id"],1,second["manifest"],"engine",preview["aclRevision"])
        self.assertEqual(self.active(),(first["id"],1))
        self.store.publish(second["id"],1,second["manifest"],"engine",2)
        with self.store.transaction() as db:
            lab=access.policy(db,"lab")
            self.assertEqual(len(lab),1)
            self.assertEqual((lab[0]["from"],lab[0]["to"]),("2001-01-02","2001-01-08"))
            self.assertEqual((lab[0]["raw"],lab[0]["fields"],lab[0]["keys"]),(False,[],["a"]))
            self.assertEqual(access.policy(db,"guest")[0]["to"],"2001-01-03")
            self.assertEqual(access.policy(db,"lab",first["id"])[0]["to"],"2001-01-03")
            self.assertEqual(len(access.policy(db,"local")),2)
            self.assertEqual(access.policy(db,"local",first["id"]),[])
            q={"source":"daily","model":"Sample","keys":["a"],"raw":""}
            for edit in ({"model":"New"},{"source":"master"},{"keys":["b"]},{"raw":"original"}):
                with self.assertRaises(Problem):
                    access.permissions(lab,{**q,**edit},"2001-01-02","2001-01-08","query")
        self.store.reactivate(first["id"],2,first["manifest"],"engine",2)
        with self.store.transaction() as db:
            self.assertEqual(access.policy(db,"lab")[0]["to"],"2001-01-03")
            self.assertEqual(access.policy(db,"lab",second["id"]),[])
        access.configure(self.store,{"role":"local","revision":2,"grants":[]})
        expired={**scope,"expiresAt":"2001-01-01T00:00:00Z","followEnd":True}
        access.configure(self.store,{"role":"lab","revision":3,"grants":[expired]})
        with self.store.transaction() as db:
            self.assertEqual(access.policy(db,"lab"),[])
            self.assertEqual(access.policy(db,"local"),[])
        for edit in ({"followActive":"true"},{"followActive":False,"followEnd":True}):
            with self.assertRaises(Problem):
                access.check_policy([{**scope,**edit}])

    def test_backup_recovery_denies_historical_grants(self):
        first=self.candidate()
        self.publish(first)
        lab=self.root/"lab.sqlite"
        with closing(sqlite3.connect(lab)) as db,db:
            db.execute("CREATE TABLE marker(value)")
            db.execute("INSERT INTO marker VALUES(42)")
        access.configure(self.store,{"role":"lab","revision":0,"grants":[{
            "model":"sample","from":"2001-01-01","to":"2001-01-03","source":"daily","keys":["key"],
            "raw":False,"export":False,"fields":[]}]})
        bundle=self.root/"bundle"
        backup.backup(lab,self.store.root,bundle)
        restored=self.root/"restored"
        backup.restore(bundle,restored)
        with closing(sqlite3.connect(restored/"lab.sqlite")) as db:
            self.assertEqual(db.execute("SELECT value FROM marker").fetchone()[0],42)
        with Store(restored/"ops").transaction() as db:
            self.assertEqual(db.execute("SELECT snapshot FROM active").fetchone()[0],first["id"])
            self.assertEqual(access.policy(db,"lab"),[])
            self.assertEqual(access.policy(db,"local"),[])
            self.assertEqual(db.execute("SELECT COUNT(*) FROM facts").fetchone()[0],1)
        with self.assertRaises(Problem):
            backup.restore(bundle,restored)
        (bundle/"objects"/self.sha).write_bytes(b"damaged")
        with self.assertRaises(Problem):
            backup.restore(bundle,self.root/"corrupt")
        self.assertFalse((self.root/"corrupt").exists())


if __name__=="__main__":
    unittest.main(verbosity=2)
