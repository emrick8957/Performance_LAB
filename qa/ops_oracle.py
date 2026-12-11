"""Compare authorized HTTP results with an independently read workbook oracle."""
import math


def compare_source(call, snapshot, query, oracle):
    def close(left, right):
        if left is None or right is None:
            return left is right
        return math.isclose(left, right, rel_tol=1e-12, abs_tol=1e-9)

    body = {"snapshot": snapshot, "query": query}
    series = call("query", body)["result"]
    count = {"points": 0, "lineage": 0, "periods": 0, "comparisons": 0}
    for item in series:
        spec = item["spec"]
        period_values = []
        for side in ("a", "b"):
            values = []
            for point in item[side]["points"]:
                date = point["date"]
                source = query["source"]
                row = next(r for r in oracle[source] if r["date"] == date and
                           (source == "master" or (r["id"], r["window"]) == (spec["id"], spec["window"])))
                assert close(point["value"], row["value"]), (source, spec["id"], date)
                evidence = call("lineage", {**body, "point": {"key": spec["key"], "date": date, "period": side}})["result"]
                if source == "daily":
                    assert any((e.get("sheet"), e.get("cell")) == (row["sheet"], row["cell"]) for e in evidence)
                else:
                    assert any(e.get("masterRow") == row["row"] for e in evidence)
                values.append(row["value"])
                count["points"] += 1
                count["lineage"] += 1
            expected = {"SUM": sum(values), "OBS_AVG": sum(values)/len(values),
                        "MAX": max(values), "LATEST": values[-1]}[spec["op"]]
            summary = item[side]["summary"]
            assert close(summary["value"], expected)
            assert len(values) == summary["observed"] == summary["expected"]
            period_values.append(expected)
            count["periods"] += 1
        a, b = period_values
        comp = item["comparison"]
        assert not comp["reasons"] and close(comp["delta"], a-b)
        assert close(comp["rate"], 100*(a-b)/abs(b) if b else None)
        count["comparisons"] += 1
    assert len(series) == len(query["keys"])
    return count
