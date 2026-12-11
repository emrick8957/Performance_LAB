"""Read an operator-selected raw model independently of the JS parser. Output is private."""
import argparse
from contextlib import ExitStack
from datetime import date
import hashlib
import json
from pathlib import Path
from openpyxl import load_workbook
from openpyxl.utils import get_column_letter


def read_oracle(inputs, plan):
    raw, dates = plan["raw"], set(plan["dates"])
    files = {}
    for path in inputs.values():
        with path.open("rb") as source:
            files[path.name] = hashlib.file_digest(source, "sha256").hexdigest()
    with ExitStack() as stack:
        def open_book(kind):
            book = load_workbook(inputs[kind], read_only=True, data_only=True, keep_links=False)
            stack.callback(book.close)
            return book
        mapping = iter(open_book("mapping")["03_模型映射"].values)
        header = next(mapping)
        raw_col, standard_col = (header.index(name) for name in ("原始模型名", "标准映射名"))
        identities = {r[standard_col] for r in mapping if r[raw_col] == raw}
        if len(identities) != 1:
            raise ValueError("Sample must have one independently registered identity")
        daily, master = [], []
        workbook = open_book("daily")
        for day in sorted(dates):
            for window, suffix in plan["windows"].items():
                sheet = date.fromisoformat(day).strftime("%m%d") + "_" + suffix
                rows = iter(workbook[sheet].values)
                header = next(rows)
                matches = [(i,r) for i,r in enumerate(rows,2) if r[plan["dailyModelColumn"]] == raw]
                if len(matches) != 1:
                    raise ValueError("Expected one raw-model row per sample sheet")
                i, record = matches[0]
                for metric, field in plan["fields"].items():
                    col = header.index(field)
                    daily.append(dict(id=metric,date=day,window=window,value=record[col],
                                      sheet=sheet,cell=get_column_letter(col+1)+str(i)))
        rows = iter(open_book("master")["20_指标事实"].values)
        head = next(rows)
        index = {field:head.index(field) for field in ("数据来源","统计日期","指标名称","窗口类型",
                                                        "扩展血缘(JSON)","标准模型名","指标值")}
        rule = plan["master"]
        for i,row in enumerate(rows,2):
            day = str(row[index["统计日期"]])[:10]
            window = row[index["窗口类型"]]
            if (day not in dates or row[index["数据来源"]] != "日报源" or
                    row[index["指标名称"]] != rule["field"] or window not in rule["windows"]):
                continue
            lineage = json.loads(row[index["扩展血缘(JSON)"]] or "{}")
            if ((lineage.get("model_raw") or row[index["标准模型名"]]) == raw
                    and rule["family"] in (lineage.get("source_sheet") or "")):
                master.append(dict(date=day,value=row[index["指标值"]],row=i,sheet=lineage.get("source_sheet"),
                                   field=lineage.get("raw_field"),window=window))
        if len(master) != len(dates) or {row["date"] for row in master} != dates:
            raise ValueError("Expected one independently located Master observation per sample date")
    return {"files":files,"standard":identities.pop(),"raw":raw,"daily":daily,"master":master}


if __name__ == "__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    for key in ("daily","master","mapping","dictionary","plan","output"):
        cli.add_argument("--"+key,required=True,type=Path)
    args=cli.parse_args()
    plan=json.loads(args.plan.read_text(encoding="utf8"))
    result=read_oracle({key:getattr(args,key) for key in ("daily","master","mapping","dictionary")},plan)
    with args.output.open("x",encoding="utf8") as output:
        json.dump(result,output,ensure_ascii=False,indent=2)
