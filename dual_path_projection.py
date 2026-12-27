"""Read-only comparison data derived from the active publication and its evidence."""
import json
import re
from functools import lru_cache

from baseline_governance import evidence_prefix, prefix_pending
from baseline_key import VERSION, normalize_number


LOAD = ("phase", "input_len", "output_len", "prefix_ratio", "data_num", "concurrency",
        "request_rate", "prefix_num")
ENV = ("model", "quant", "device", "cards", "version", "deploy", "pcards", "dcards", "p", "d", "context")
STRATEGY = ("mode", "ttft", "tpot", "axis", "nonAxis", "nonValue", "policy")
OPTIONAL = ("parallel", "product_combination", "cann", "driver", "firmware", "build",
            "weights", "tokenizer", "dMechanism")
OBSERVED = ("actual_input", "actual_output", "total_req", "max_concurrency", "system_concurrency")
REPORT = {
    "phase": ("phase", "测试方式"), "input_len": ("executed_input_len", "本次执行配置输入Token"),
    "output_len": ("executed_output_len", "本次执行配置输出Token"),
    "data_num": ("executed_data_num", "实际配置请求数(个)", "本次执行配置请求数(个)"),
    "concurrency": ("executed_concurrency", "实际配置最大并发数(个)", "本次执行配置最大并发数(个)"),
    "request_rate": ("request_rate", "request-rate", "request_rate(req/s)", "request-rate(req/s)",
                     "请求速率", "请求频率", "请求速率(req/s)", "请求频率(req/s)"),
    "prefix_num": ("prefix_num", "前缀数量", "公共前缀数量", "前缀数量(组)", "公共前缀数量(组)"),
}
PLANNED = {
    "data_num": ("planned_total_req", "计划总请求数(个)"),
    "concurrency": ("planned_concurrency", "计划最大并发数(个)"),
}
OBSERVED_LOAD = {"data_num": "total_req", "concurrency": "max_concurrency"}
SHORT_LOAD = "负载无效：总请求数 N 小于最大并发数 C，仅保留原值"
PRIVATE = re.compile(r"://|(?:bearer\s+|(?:authorization|password|api[_ -]?key|密码|密钥|令牌)\s*[:=])", re.I)


def display_scalar(value):
    if isinstance(value, str):
        return value if value.strip() and len(value) <= 240 and not PRIVATE.search(value) else None
    return value if type(value) in (int, float, bool) else None


def number(value, field):
    if isinstance(value, str) and re.fullmatch(r"\+?\d{1,3}(?:,\d{3})+(?:\.\d+)?(?:e[+-]?\d+)?", value.strip(), re.I):
        value = value.replace(",", "")
    minimum = 1 if field in ("input_len", "output_len", "data_num", "concurrency") else 0
    maximum = 1 if field == "prefix_ratio" else None
    # Already parsed, exactly representable JSON integers need no decimal parsing.
    if type(value) is int and minimum <= value <= 2**53 - 1:
        return str(value) if maximum is None or value <= maximum else None
    return normalize_number(
        value, integer=field in ("input_len", "output_len", "data_num", "concurrency", "prefix_num"),
        minimum=minimum, maximum=maximum)


def cell(value, field, source):
    if value is None:
        return {"value": None, "status": "unknown", "source": source}
    if field == "phase":
        if value in ("完整PD", "纯P", "纯D"):
            return {"value": value, "status": "known", "source": source}
    elif str(value).strip().upper() in ("NA", "N/A", "不适用"):
        return {"value": "NA", "status": "na", "source": source}
    elif (numeric := number(value, field)) is not None:
        return {"value": numeric, "status": "known", "source": source}
    status = "unknown" if str(value).strip() in ("", "—", "-", "未知", "未采集", "待绑定") else "invalid"
    return {"value": None, "status": status, "source": source}


def short_load(n, c):
    """Never combine one observed count with a frozen cap from another source."""
    count, concurrency = number(n, "total_req"), number(c, "concurrency")
    return count is not None and count.isdigit() and concurrency is not None and int(count) < int(concurrency)


def compact(label):
    return "".join(label.lower().split()).replace("（", "(").replace("）", ")")


def _columns(raw, normalize=compact):
    # Keep every candidate, including aliases that compact to the same key.
    columns = {}
    for label, value in raw.items():
        columns.setdefault(normalize(label), []).append(value)
    return columns


def reported(raw, field, headers=REPORT, source="执行报告"):
    return _reported(_columns(raw), field, headers, source)


def _reported(columns, field, headers=REPORT, source="执行报告"):
    first = None
    if columns:
        for label in headers.get(field, ()):
            for value in columns.get(label, ()):
                item = cell(value, field, source)
                if item["status"] == "unknown":
                    continue
                if first is not None and item != first:
                    return conflict(source + "列冲突")
                first = item
    return first or cell(None, field, source)


def conflict(source):
    return {"value": None, "status": "conflict", "source": source}


def resolve_frozen(suite, run, binding, fingerprint, hashes, columns, row_indexes):
    if not suite or not run.get("name"):
        return None, None, None, "缺少原测试套或运行名称"
    def collect(field, labels, transform):
        values = [run.get(field), *(v for label in labels for v in columns.get(label, ()))]
        return {transform(str(v).strip()) for v in values if v is not None and str(v).strip()}
    version = lambda v: re.sub(r"^v", "", str(v), flags=re.I)
    versions = collect("configVersion", ("配置版本", "config_version", "configversion"), version)
    fingerprints = collect("configFingerprint", ("配置指纹", "config_fingerprint", "configfingerprint"), str)
    snapshots = [suite, *(r.get("snapshot") for r in suite.get("revisions", []) if isinstance(r, dict))]
    if len(versions) > 1 or len(fingerprints) > 1:
        return None, None, None, "配置版本或指纹证据冲突"
    if not versions and not fingerprints and len(snapshots) > 1:
        return None, None, None, "缺少可唯一定位的冻结版本或指纹"
    candidates = []
    for snapshot in snapshots:
        if not isinstance(snapshot, dict) or snapshot.get("id") != suite["id"] or snapshot.get("route") != suite["route"]:
            continue
        if not isinstance(snapshot.get("rows"), list) or not isinstance(snapshot.get("profile"), dict):
            continue
        if versions and version(snapshot.get("version")) not in versions:
            continue
        if fingerprints:
            key = id(snapshot)
            if key not in hashes:
                hashes[key] = fingerprint(snapshot)
            if hashes[key] not in fingerprints:
                continue
        candidates.append(snapshot)
    if len(candidates) != 1:
        return None, None, None, "冻结版本或指纹无法唯一匹配"
    frozen = candidates[0]
    # Index each frozen version separately. A duplicate name may still be
    # disambiguated by the case ID, so never collapse to a single row.
    key = id(frozen)
    if key not in row_indexes:
        by_name = {}
        for row in frozen["rows"]:
            if isinstance(row, dict) and isinstance(row.get("name"), str):
                by_name.setdefault(row["name"], []).append(row)
        row_indexes[key] = by_name
    rows = row_indexes[key].get(run["name"], ())
    if run.get("caseId"):
        rows = [r for r in rows if r.get("case_id") == run["caseId"]]
    original = rows[0] if len(rows) == 1 else None
    problem = "原冻结执行行存在多条匹配" if len(rows) > 1 else "原冻结执行行缺失或 Case 不匹配"
    if binding:
        linked = binding.get("linkedExecutionName")
        if ((linked and linked != run["name"]) or (not linked and binding.get("name") != run["name"])
                or (run.get("caseId") and binding.get("case_id") != run["caseId"])):
            return None, None, None, "已有绑定的运行名称或 Case 不匹配"
    return frozen, binding or original, original, None if original else problem


def report_links_to_run(suite, run, columns):
    route = suite["route"]
    identity = (
        (("name", "runtime_name", "运行名称"), (run["name"],)),
        (("case_id", "caseid", "case id"), (run.get("caseId"),)),
        (("suite_id", "test_suite_id", "测试套id"), (suite["id"],)),
        (("route", "profile_route", "测试路径"), (route, {"MA_SERVICE": "MA", "ASCEND_NATIVE": "昇腾"}.get(route))),
    )
    for headers, expected in identity:
        for label in headers:
            for value in columns.get(label, ()):
                if value is not None and str(value).strip() and str(value).strip() not in expected:
                    return False
    return True


def linked_load(field, original, problem, columns, values, report):
    """Numbers copied from report statistics only corroborate the original execution row."""
    if report["status"] not in ("known", "unknown"):
        return report
    if not original:
        return report if report["status"] == "known" else cell(None, field, problem)
    frozen = cell(original.get(field), field, "原冻结执行行")
    if frozen["status"] == "known":
        planned = _reported(columns, field, PLANNED, "回填计划")
        if planned["status"] != "unknown" and planned["value"] != frozen["value"]:
            return conflict("回填计划与原冻结执行行冲突")
        if report["status"] == "known" and report["value"] != frozen["value"]:
            return conflict("执行报告与原冻结执行行冲突")
        measured = cell(values.get(OBSERVED_LOAD[field]), field, "报告统计")
        if measured["status"] == "known" and (planned["status"] == "known" or measured["value"] == frozen["value"]):
            return frozen
    if report["status"] == "known":
        return report
    return cell(None, field, "原冻结执行行缺少有效配置或关联回填证据")


def load_cells(workspace, suite, row, run, binding, published, original, problem, columns):
    phase = row.get("phase")
    prefix = "NA" if phase == "纯D" else evidence_prefix(workspace, suite, row, run)
    fields = {}
    source = "已有基线执行绑定" if binding else "冻结执行配置"
    values = run.get("values") or {}
    statistical = binding and ("不属于计划执行档位" in (row.get("origin") or "") or row.get("linkedExecutionName"))
    linked_report = not statistical or report_links_to_run(suite, run, columns)
    for key in LOAD:
        choice = cell(prefix if key == "prefix_ratio" else row.get(key), key, source)
        report = _reported(columns, key)
        if key == "request_rate" and report["status"] == "unknown":
            report = cell(values.get(key), key, "执行报告")
        if statistical and key in OBSERVED_LOAD:
            choice = (linked_load(key, original, problem, columns, values, report) if linked_report
                      else conflict("执行报告与 Run 或冻结配置关联冲突"))
        if report["status"] in ("conflict", "invalid"):
            choice = conflict("执行报告无效或冲突")
        elif choice["status"] == "known" and report["status"] in ("known", "na") and report["value"] != choice["value"]:
            choice = conflict("冻结配置与执行报告冲突")
        elif binding and key in ("data_num", "concurrency", "request_rate") and choice["status"] == "unknown" and report["status"] == "known":
            choice = report
        elif (binding or run.get("sourceKey")) and key == "prefix_num" and choice["status"] == "unknown" and report["status"] in ("known", "na"):
            choice = report
        if key == "prefix_ratio":
            expected = published[4]
            if run.get("prefixConflict") or prefix_pending(workspace, suite, run) or choice["value"] != expected:
                choice = conflict("公共前缀证据与发布记录不一致")
        if choice["status"] == "na" and not (phase == "纯D" and key in ("prefix_ratio", "prefix_num")):
            choice = conflict("字段适用性待核")
        if key in ("phase", "input_len", "output_len"):
            expected = published[("phase", "input_len", "output_len").index(key) + 1]
            if choice["value"] != expected:
                choice = conflict("负载与发布记录不一致")
        if published[0] == "fixed" and key in ("data_num", "concurrency", "request_rate"):
            if choice["value"] != published[("data_num", "concurrency", "request_rate").index(key) + 5]:
                choice = conflict("负载与发布记录不一致")
        fields[key] = choice
    return fields


def projection(workspace, fingerprint):
    authority = workspace.get("baselineGovernance")
    if not authority or authority.get("version") != VERSION:
        return {"state": "ungoverned", "records": []}
    runs = {item["id"]: item for item in workspace["results"]}
    suites = {item["id"]: item for item in workspace["suites"]}
    records, slots, hashes, row_indexes = [], {}, {}, {}
    normalize = lru_cache(maxsize=256)(compact)
    for entry in authority.get("active", []):
        run = runs.get(entry["runId"], {})
        suite = suites.get(run.get("suiteId"))
        base = {"runId": entry["runId"], "releaseId": entry["releaseId"], "kind": entry["kind"],
                "suiteId": run.get("suiteId"), "caseId": display_scalar(run.get("caseId")),
                "path": suite.get("route") if suite else None}
        try:
            version, work, env, path = json.loads(entry["key"])
            if (version != VERSION or not isinstance(work, list) or len(work) != 14
                    or not isinstance(env, list) or len(env) != len(ENV)
                    or path not in ("MA_SERVICE", "ASCEND_NATIVE") or path != base["path"]):
                raise ValueError("unsupported key")
        except (ValueError, KeyError, TypeError):
            records.append({**base, "issues": ["发布配置键无法识别"]})
            continue
        base.update(path=path, env=dict(zip(ENV, map(display_scalar, env))),
                    strategy=dict(zip(STRATEGY, [display_scalar(work[i]) for i in (0, 8, 9, 10, 11, 12, 13)])))
        slot = json.dumps([work, env], ensure_ascii=False, separators=(",", ":"))
        base["slot"] = slots.setdefault(slot, len(slots))
        run_binding = run.get("baselineBinding")
        saved_binding = (authority.get("bindings", {}).get(base["runId"]) or {}).get("binding") or entry.get("binding")
        if run_binding and saved_binding and run_binding != saved_binding:
            records.append({**base, "issues": ["两份已有执行绑定冲突"]})
            continue
        binding = run_binding or saved_binding
        try:
            columns = _columns(run.get("raw") or {}, normalize)
            frozen, row, original, problem = resolve_frozen(
                suite, run, binding, fingerprint, hashes, columns, row_indexes)
        except (ValueError, TypeError, KeyError):
            frozen, row, original, problem = None, None, None, "冻结配置证据无效"
        if not row:
            records.append({**base, "issues": [problem]})
            continue
        cells = load_cells(workspace, frozen, row, run, binding, work, original, problem, columns)
        observed = {k: display_scalar((run.get("values") or {}).get(k)) for k in OBSERVED}
        invalid = (short_load(observed["total_req"], observed["max_concurrency"])
                   or short_load(cells["data_num"]["value"], cells["concurrency"]["value"]))
        base.update(load=cells, issues=[SHORT_LOAD] if invalid else [],
                    version=display_scalar(frozen.get("version")), observed=observed,
                    optional={k: display_scalar(frozen["profile"].get(k)) for k in OPTIONAL},
                    targets={k: display_scalar(row.get(k) if row.get("sloSource") or row.get(k) is not None else row.get("ref_" + k)) for k in ("ttft", "tpot")})
        records.append(base)
    return {"state": "governed", "records": records}
