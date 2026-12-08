"""Rehearse V1.0.10 migration in two temporary copies of a SQLite backup."""
import argparse
from contextlib import closing
import csv
from hashlib import sha256
import json
import sqlite3
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from uuid import uuid4

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from baseline_governance import run_config
from shared_store import WorkspaceStore

OPTIONAL_LABELS = {
    "weights":"权重版本", "tokenizer":"Tokenizer", "build":"镜像", "cann":"CANN", "driver":"驱动",
    "firmware":"固件", "product_combination":"产品组合", "parallel":"并行策略", "features":"特性与调度",
    "dataset_type":"数据集", "prefix_num":"前缀数量", "prefix_test":"前缀测试", "dp":"前缀预热倍数",
    "enable_think":"思考开关", "cacheMethod":"缓存构造", "dMechanism":"纯D机制",
}


def candidate_columns(state, candidate):
    run = next(r for r in state["results"] if r["id"] == candidate["runId"])
    suite, row = run_config(state, run)
    values = run.get("values", {})
    additional = {label: source for key, label in OPTIONAL_LABELS.items()
                  if (source := row.get(key, suite["profile"].get(key))) not in (None, "")}
    certificate = candidate.get("certificate") or {}
    origin = {"测试套":suite["id"], "用例":row.get("case_id"), "原发布ID":run.get("releaseId"),
              "来源":run.get("baselineSource") or run.get("file"), "原始记录":run.get("sourceKey"),
              "冻结版本":suite["version"], "独立Run":run.get("externalRun"),
              "复测依赖":certificate.get("confirm_run_ids"), "核验证据":certificate.get("evidence")}
    return (run["id"], values.get("qps"), values.get("ttft_p90"), values.get("tpot_p90"),
            row.get("ref_ttft"), row.get("ref_tpot"), run.get("slo"), candidate["kind"],
            json.dumps(additional, ensure_ascii=False), json.dumps(origin, ensure_ascii=False))


def rehearsal(source, copy_path, choice_index):
    with closing(sqlite3.connect(source.as_uri()+"?mode=ro", uri=True)) as original, \
         closing(sqlite3.connect(copy_path)) as destination:
        original.backup(destination)
    store = WorkspaceStore(copy_path)
    prior = store.get(admin=True)
    preview = store.baseline({"action":"preview", "operation":"migrate"}, admin=True)
    choices = [{"runId": group["candidates"][min(choice_index, len(group["candidates"])-1)]["runId"],
                "expectedReleaseId":None} for group in preview["groups"]]
    result = store.baseline({"action":"commit","operation":"migrate","choices":choices,
        "acknowledgedPending":sorted(item["runId"] for item in preview["blocked"]),
        "requestId":uuid4().hex,"revision":prior["revision"]}, admin=True)
    old, new = prior["workspace"],result["workspace"]
    for field in ("suites","results","imports","trash","configCatalog","configCatalogBindings","baselineReleases"):
        assert old.get(field) == new.get(field), field + " changed during the rehearsal"
    assert new["audit"][:len(old["audit"])] == old["audit"]
    with closing(store.connect()) as conn:
        assert conn.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        count = conn.execute("SELECT count(*) FROM baseline_active").fetchone()[0]
        assert count == len({entry["key"] for entry in new["baselineGovernance"]["active"]})
    return prior,preview,count


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--backup", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args=parser.parse_args()
    source=args.backup.resolve(strict=True)
    original=sha256(source.read_bytes()).hexdigest()
    args.output.mkdir(parents=True,exist_ok=True)
    with TemporaryDirectory(prefix="lab-v1010-migration-") as tmp:
        root=Path(tmp)
        prior,preview,first=rehearsal(source,root/"first.sqlite",0)
        _,_,second=rehearsal(source,root/"second.sqlite",1)
    assert first == second
    assert original == sha256(source.read_bytes()).hexdigest()
    state = prior["workspace"]
    summary={"snapshotRevision":prior["revision"],"sourceSha256":original,"runs":len(state["results"]),
             "previouslyPublished":sum(bool(run.get("published")) for run in state["results"]),
             "distinctKeys":first,"multipleCandidateGroups":sum(len(g["candidates"])>1 for g in preview["groups"]),
             "pending":preview["blocked"],"historyPreserved":True,"sourceUnchanged":True}
    (args.output/"迁移演练摘要.json").write_text(json.dumps(summary,ensure_ascii=False,indent=2),encoding="utf-8")
    with (args.output/"代表Run裁决清单.csv").open("w",encoding="utf-8-sig",newline="") as target:
        labels = ("Run","QPS","TTFT P90(ms)","TPOT P90(ms)","参考TTFT(s)","参考TPOT(ms)","SLO",
                  "发布类型","补充配置","数据来源与冻结依据")
        count = max((len(g["candidates"]) for g in preview["groups"]), default=0)
        columns = ("核心配置键", "待批准代表Run", *(f"候选{side} {label}" for side in range(1, count+1) for label in labels))
        writer=csv.writer(target)
        writer.writerow(columns)
        for g in preview["groups"]:
            if len(g["candidates"])>1:
                writer.writerow((g["key"], "", *(value for candidate in g["candidates"]
                                                 for value in candidate_columns(state, candidate))))
    print(json.dumps(summary,ensure_ascii=False))


if __name__ == "__main__":
    main()
