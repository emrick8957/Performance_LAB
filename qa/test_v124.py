"""Isolated V1.2.4 contracts and synthetic server performance fixture. No production network."""
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4
from hashlib import sha256
import json, unittest
from qa import test_team_work as team_fixture
from team_state import Problem

class V124Tests(unittest.TestCase):
    setUp=team_fixture.TeamWork.setUp
    rev=team_fixture.TeamWork.rev
    post=team_fixture.TeamWork.post
    create=team_fixture.TeamWork.create
    import_data=team_fixture.TeamWork.import_data
    ingest=team_fixture.TeamWork.ingest
    def test_v124_migration(self):
        tmp=TemporaryDirectory();self.addCleanup(tmp.cleanup)
        d=Path(tmp.name);(d/"dist").mkdir();(d/"build-support").mkdir()
        # Synthetic evidence; no use of an installed production package.
        dataset={"facts":[{"Case ID":cid,"Run ID":"QA-"+cid,"源页签":"QA","源行":i+2,
            "A｜模型":"DeepSeek-V4.1-Flash","L｜设备":"Atlas 800I A3","B｜数据格式":"W4A8C16",
            "T｜平均输入":4096,"U｜平均输出":1024,"V｜总请求数":128,"W｜最大并发数":32,"AH｜QPS":1}
          for i,cid in enumerate(("C03","C11"))],
          "cases":[{"Case ID":cid,"基础负载ID":"W02","测试方式":"完整PD","输入Token":4096,
          "实际输出目标":1024,"TTFT上限(s)":5,"TPOT上限(ms)":20,"prefix_ratio":.3} for cid in ("C03","C11")]}
        page=b'<script type="application/json" id="dataset">'+json.dumps(dataset,ensure_ascii=False).encode()+b'</script>'
        (d/"dist/index.html").write_bytes(page)
        (d/"build-support/nav-shell.json").write_text(json.dumps({"pages":{"index.html":sha256(page).hexdigest()}}),"utf8")
        self.work.bind_package(d/"dist")
        for p, op in ((self.a, "suites/reconstruct"), (self.a, "govern/reconstruct-preview"),
                      ({**self.admin,"verified":False}, "govern/reconstruct-preview")):
            with self.assertRaises(Problem) as ctx:
                self.post(p, op)
            self.assertEqual(ctx.exception.status,403)
        preview=self.post(self.admin, "govern/reconstruct-preview")
        self.assertEqual(preview["sourceCount"],2)
        self.assertEqual(preview["cases"],["C03","C11"])
        self.assertEqual(len(self.store.get()["workspace"]["suites"]),0)
        for confirmed,digest in ((False,preview["sourceDigest"]),(True,"invalid")):
            with self.assertRaises(Problem):
                self.post(self.admin,"govern/reconstruct",confirmed=confirmed,sourceDigest=digest)
        result=self.post(self.admin,"govern/reconstruct",confirmed=True,sourceDigest=preview["sourceDigest"])
        ws=self.store.get()["workspace"]
        self.assertEqual(len(ws["suites"]),1)
        self.assertEqual(ws["results"],[])
        self.assertEqual(ws["imports"],[])
        self.assertEqual(self.work.read(self.admin,admin=True)["workActors"][result["suiteIds"][0]]["create"]["login"],"admin")
        with self.assertRaises(Problem):
            self.post(self.admin,"govern/reconstruct",confirmed=True,sourceDigest=preview["sourceDigest"])

    def test_v124_projection_equivalence(self):
        self.ingest(self.create())
        for p,admin,publisher in ((self.a,False,False),(self.admin,True,False),(self.admin,False,True)):
            full=self.work.read(p,admin=admin,publisher=publisher,comparison=True)
            light=self.work.read(p,admin=admin,publisher=publisher,comparison=False)
            self.assertIn("dualPath",full)
            self.assertNotIn("dualPath",light)
            self.assertEqual({k:v for k,v in full.items() if k!="dualPath"},light)

if __name__=="__main__":
    unittest.main(defaultTest=["V124Tests.test_v124_migration","V124Tests.test_v124_projection_equivalence"])
