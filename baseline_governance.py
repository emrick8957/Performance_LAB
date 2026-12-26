"""Shared publication authority. All writes run inside WorkspaceStore's transaction."""
from collections import defaultdict
from copy import deepcopy
from datetime import datetime, timezone
from hashlib import sha256
import json
import math
from statistics import median
from uuid import uuid4

from baseline_key import AXES, NEW_PREFIX, VERSION, KeyErrorDetail, make_key, normalize_number, stringify

FIELD = "baselineGovernance"
PUBLICATION_FIELDS = {"published", "publishedAt", "releaseId", "publicationKind", "publicationDeleted",
                      "publicationRemovedAt", "publicationRemovalReason", "publicationHistory",
                      "finalBaseline", "baselineBinding", "baselineSource", "previousPublication"}
RUN_EVIDENCE = ("id", "suiteId", "name", "identity", "externalRun", "configVersion",
                "configFingerprint", "values", "raw", "valid", "sourceKey", "baselineBinding")
SCAN_ENV = ("model", "quant", "weights", "tokenizer", "device", "cards", "pcards", "dcards", "version",
            "build", "cann", "driver", "firmware", "product_combination", "deploy", "p", "d", "parallel",
            "context", "features", "cacheMethod", "dMechanism")
SCAN_ROW = ("case_id", "phase", "input_len", "output_len", "dataset_type", "prefix_ratio", "prefix_num",
            "seed", "dp", "prefix_test", "enable_think", "target_cache", "ttft", "tpot")
ATTENTION = {"RUN-000043", "RUN-000044"}


class BaselineConflict(ValueError):
    pass


class BaselineForbidden(ValueError):
    pass


def now():
    return datetime.now(timezone.utc).isoformat()


def empty():
    return {"version": VERSION, "active": [], "events": [], "pending": [], "receipts": {}}


def public_projection(governance):
    return {"version": VERSION, "active": [
        {**{key: entry[key] for key in ("runId", "releaseId", "kind", "at")},
         **({"certificate": {key: entry["certificate"][key] for key in
             ("level", "representative_goodput", "median_goodput") if key in entry["certificate"]}}
            if entry.get("certificate") else {})}
        for entry in governance["active"]
    ]}


def find(state, field, identity):
    return next((item for item in state.get(field, []) if item.get("id") == identity), None)


def run_config(state, run):
    suite = find(state, "suites", run.get("suiteId"))
    if not suite:
        raise KeyErrorDetail(["测试套"])
    version = run.get("configVersion")
    if version is None and suite.get("revisions"):
        raise KeyErrorDetail(["Run 所用的冻结配置版本"])
    if version is not None and str(suite.get("version")) != str(version):
        suite = next((item["snapshot"] for item in suite.get("revisions", [])
                      if isinstance(item.get("snapshot"), dict) and
                      str(item["snapshot"].get("version")) == str(version)), None)
    if not suite:
        raise KeyErrorDetail(["冻结配置版本"])
    row = run.get("baselineBinding")
    if not isinstance(row, dict):
        rows = [item for item in suite["rows"] if run.get("name") and item.get("name") == run["name"]]
        if len(rows) != 1:
            raise KeyErrorDetail(["冻结运行用例"])
        row = rows[0]
    if run.get("caseId") and row.get("case_id") and run["caseId"] != row["case_id"]:
        raise KeyErrorDetail(["Run 与冻结 Case 关联"])
    return suite, row


def is_number(value):
    return type(value) in (int, float) and math.isfinite(value)


def evidence_prefix(state, suite, row, run):
    if row.get("phase") == "纯D":
        return None
    for value in (run.get("prefix_ratio"), row.get("prefix_ratio")):
        if is_number(value) and 0 <= value <= 1:
            return value
    for file in state.get("prefixConfEvidence", []):
        if file.get("suiteId") == suite["id"] and str(file.get("version")) == str(suite["version"]):
            match = next((item for item in file["rows"] if item.get("name") == row.get("name")), {})
            value = match.get("prefix_ratio")
            if is_number(value) and 0 <= value <= 1:
                return value
            break
    explicit = []
    for label, value in run.get("raw", {}).items():
        label = "".join(label.lower().split()).replace("（", "(").replace("）", ")")
        if label in {"prefix_ratio_pct", "公共前缀比例(%)", "前缀比例(%)"} and value is not None and str(value).strip():
            try:
                fraction = float(str(value).strip().removesuffix("%")) / 100
                explicit.append(fraction if 0 <= fraction <= 1 else None)
            except ValueError:
                explicit.append(None)
    return explicit[0] if explicit and all(value == explicit[0] for value in explicit) else None


def prefix_pending(state, suite, run):
    identity = run.get("identity")
    if not identity:
        return False
    version = run.get("configVersion") or suite.get("version")
    for batch in reversed(state.get("imports", [])):
        if batch.get("suiteId") != suite["id"]:
            continue
        if any(row.get("identity") == identity and row.get("version") == version
               for row in batch.get("prefixVerifications", [])):
            return False
        if any(row.get("identity") == identity and (row.get("prefixConflict") or {}).get("version") == version
               for row in batch.get("issues", [])):
            return True
    return False


def external_strategy(row, run):
    """Only external strategy fields with explicit provenance are read."""
    stored = row.get("externalScanStrategy")
    if isinstance(stored, dict):
        return stored
    raw = run.get("raw", {})
    axis = raw.get("external_scan_axis", raw.get("外部寻优变量"))
    conditions = [(field, raw.get(name, raw.get(label))) for field, name, label in (
        ("concurrency", "fixed_non_scan_concurrency", "非寻优固定并发"),
        ("request_rate", "fixed_non_scan_request_rate", "非寻优固定请求速率(req/s)"))]
    conditions = [(field, value) for field, value in conditions if value is not None and value != ""]
    if len(conditions) > 1:
        raise KeyErrorDetail(["外部非寻优固定条件冲突"])
    field, value = conditions[0] if conditions else (None, None)
    return {"axis": axis if axis != "" else None, "nonAxis": field, "value": value}


# Normalize header spelling only. Measured loads never replace planned values.
# Check each occurrence so a second, contradictory alias cannot be ignored.
FROZEN_REPORT_FIELDS = {
    alias: field
    for field, aliases in {
        "cards": ("总卡数(张)", "总卡数", "卡数(张)", "卡数", "cards", "card_count", "total_cards"),
        "pcards": ("p卡数(张)", "p卡数", "p卡", "pcards", "p_cards"),
        "dcards": ("d卡数(张)", "d卡数", "d卡", "dcards", "d_cards"),
        "input_len": ("目标输入(token)", "planned_input"),
        "output_len": ("目标输出(token)", "planned_output"),
        "data_num": ("计划总请求数(个)", "planned_total_req", "planned_requests"),
        "concurrency": ("计划最大并发数(个)", "planned_concurrency"),
        "request_rate": ("计划请求速率(req/s)", "planned_request_rate", "planned_rate"),
        "deploy": ("部署形态", "deploy"),
        "phase": ("测试方式", "phase"),
        "model": ("模型",), "quant": ("数据格式",), "device": ("设备",), "version": ("引擎版本",),
    }.items()
    for alias in aliases
}


def frozen_report_conflicts(profile, row, raw, kind):
    conflicts = []
    for label, actual in raw.items():
        field = FROZEN_REPORT_FIELDS.get("".join(label.split()).replace("（", "(").replace("）", ")").lower())
        if not field or actual is None or not str(actual).strip():
            continue
        if field in {"pcards", "dcards"} and profile.get("deploy") != "PD分离":
            continue  # Mixed deployments have no independent role denominators.
        if field in {"data_num", "concurrency", "request_rate"} and kind == "existing":
            continue  # External baselines are not frozen scan levels.
        source = row if field in {"input_len", "output_len", "data_num", "concurrency",
                                  "request_rate", "phase"} else profile
        expected = source.get(field)
        if expected is None:
            continue
        if field in {"model", "quant", "device", "version", "deploy", "phase"}:
            equal = str(actual).strip() == str(expected).strip()
        else:
            value = normalize_number(actual, integer=field != "request_rate")
            equal = value is not None and value == normalize_number(expected)
        if not equal:
            if field in {"cards", "pcards", "dcards"}:
                shown = value if value is not None else "格式无效"
                label = f"{label}（文件 {shown}，测试套 {expected}）"
            conflicts.append(label)
    return conflicts


def check_report(suite, row, run, prefix, kind):
    conflicts = frozen_report_conflicts(suite["profile"], row, run.get("raw", {}), kind)
    if row.get("phase") != "纯D" and is_number(row.get("prefix_ratio")) and prefix != row["prefix_ratio"]:
        conflicts.append("公共前缀比例")
    if conflicts:
        raise KeyErrorDetail(["回填与冻结不符：" + "、".join(conflicts)])


def longest_eligible(row, run, require_verified=False):
    config = row.get("maxSequence")
    if not config:
        return True
    values, raw = run.get("values", {}), run.get("raw", {})
    execution = str(raw.get("序列执行状态") or raw.get("max_sequence_execution") or "未核验").strip()
    check = str(raw.get("逐请求截断核验") or raw.get("max_sequence_truncation") or "未核验").strip()
    evidence = str(raw.get("长度核验证据") or raw.get("max_sequence_evidence") or "").strip()
    return (config.get("purpose") != "probe" and execution in {"未核验", "成功", "unknown", "success", ""}
            and values.get("success_rate") != 0
            and check in {"未核验", "未截断", "verified_no_truncation", "unknown", ""}
            and all(is_number(values.get(key)) and values[key] == row.get(field) for key, field in (
                ("actual_input", "input_len"), ("actual_output", "output_len")))
            and (not require_verified or (check in {"未截断", "verified_no_truncation"} and bool(evidence))))


def final_checks(suite, row, values):
    phase, profile = row.get("phase"), suite["profile"]
    for target, actual, excluded, scale in (("ttft", "ttft_p90", "纯D", 1000), ("tpot", "tpot_p90", "纯P", 1)):
        bound = row.get(target)
        if bound is None and not row.get('sloSource'):
            bound = row.get("ref_" + target)
        if phase != excluded and (not is_number(bound) or bound <= 0 or values[actual] > bound * scale):
            return False
    if phase == "纯D":
        if profile.get("dMechanism") in {None, "", "D-PD-OBS"}:
            return False
    elif profile.get("prefixContract") != NEW_PREFIX:
        target, result = row.get("target_cache"), values.get("actual_cache_rate")
        if not (is_number(target) and 0 <= target <= 100 and is_number(result)):
            return False
        ratio = target / 100
        if not (result <= .01 if ratio == 0 else .88 <= result <= .92 if ratio == .9 else abs(result-ratio) <= .02):
            return False
    return (values["success_rate"] >= .99 and values["joint_slo_rate"] >= .90
            and values["actual_input"] == row.get("input_len") and values["actual_output"] == row.get("output_len")
            and values["total_req"].is_integer() and values["total_req"] == row.get("data_num")
            and values["max_concurrency"].is_integer() and 0 < values["max_concurrency"] <= row["concurrency"]
            and (row["scanAxis"] != "concurrency" or values["max_concurrency"] == row["concurrency"])
            and abs(values["request_rate"] - row["request_rate"]) < 1e-8 and values["e2e"] > 0 and values["qps"] > 0)


def trajectory_matches(state, suite, row, run):
    if run.get("prefixConflict") or prefix_pending(state, suite, run):
        return False
    if row.get("phase") == "纯D":
        return True
    ratio = row.get("prefix_ratio")
    return is_number(ratio) and 0 <= ratio <= 1 and evidence_prefix(state, suite, row, run) == ratio


def result_download(raw):
    return isinstance(raw, dict) and (
        raw.get("导出类型") in ("LAB完整测试结果", "LAB摸高轨迹")
        or all(key in raw for key in ("原始文件", "指标来源", "发布状态", "SLO状态"))
    )


def scan_goodput(state, suite, row, run):
    values = run.get("values", {})
    needed = ("actual_input", "actual_output", "total_req", "max_concurrency", "request_rate",
              "e2e", "qps", "success_rate", "joint_slo_rate") + tuple(
        key for key, excluded in (("ttft_p90", "纯D"), ("tpot_p90", "纯P")) if row.get("phase") != excluded)
    if (not all(is_number(values.get(key)) for key in needed) or not longest_eligible(row, run, True)
            or not str(run.get("externalRun") or "").strip() or result_download(run.get("raw"))
            or run.get("sourceKey") or not trajectory_matches(state, suite, row, run)):
        return None
    metrics = {key: float(values[key]) for key in needed}
    if is_number(values.get("actual_cache_rate")):
        metrics["actual_cache_rate"] = values["actual_cache_rate"]
    if not final_checks(suite, row, metrics):
        return None
    return metrics["total_req"] * metrics["joint_slo_rate"] / metrics["e2e"]


def scan_group(suite, row):
    profile, axis = suite["profile"], row.get("scanAxis")
    if axis not in AXES or not row.get("searchGroup"):
        return None
    fields = [row.get(key) for key in SCAN_ROW]
    if profile.get("prefixContract") == NEW_PREFIX:
        fields[SCAN_ROW.index("target_cache")] = NEW_PREFIX
        if row.get("phase") == "纯D":
            fields[SCAN_ROW.index("prefix_ratio")] = None
    return [row["searchGroup"], suite["route"], [profile.get(key) for key in SCAN_ENV],
            axis, fields, row.get(AXES[axis]), row.get("maxSequence")]


def fingerprint(run):
    encoded = json.dumps([run.get(key) for key in RUN_EVIDENCE], ensure_ascii=False, sort_keys=True,
                         separators=(",", ":"), allow_nan=False)
    return sha256(encoded.encode("utf-8")).hexdigest()


def final_certificate(state, suite, row, selected, evidence, dependency_ids=None):
    if not isinstance(evidence, dict) or not all(evidence.get(flag) is True for flag in ("env", "steady", "cache", "goodput")):
        raise ValueError("须确认原有四项现场证据")
    note = reason(evidence.get("note"))
    group = scan_group(suite, row)
    if group is None:
        raise ValueError("Run 缺少冻结摸高组")
    axis, by_level, indexed, dependency = row["scanAxis"], defaultdict(list), defaultdict(list), {}
    for run in state["results"]:
        if dependency_ids is not None and run["id"] not in dependency_ids:
            continue
        if run.get("valid") and not run.get("baselineBinding") and not run.get("publicationDeleted"):
            indexed[run["suiteId"], run.get("name")].append(run)
    for test in state["suites"]:
        if test["profile"].get("mode") != "slo":
            continue
        for case in test["rows"]:
            if scan_group(test, case) != group:
                continue
            level = case.get(axis)
            if not is_number(level):
                raise ValueError("摸高档位无效")
            portion = by_level[level]
            portion.append((test, case, None, None))
            for run in indexed[test["id"], case.get("name")]:
                if trajectory_matches(state, test, case, run):
                    portion.append((test, case, run, scan_goodput(state, test, case, run)))
                    dependency[run["id"]] = fingerprint(run)
    if dependency_ids is not None and dependency.keys() != dependency_ids:
        raise ValueError("备份中已有的摸高依赖无法完整核对")
    eligible = []
    for level, entries in by_level.items():
        observed = [item for item in entries if item[2] is not None]
        if not observed:
            raise ValueError("摸高尚有未实测的档位")
        if any(item[3] is None or item[3] <= 0 for item in observed):
            continue
        confirmation = [item for item in observed if item[1].get("scanKind") == "confirm"]
        used = confirmation or observed
        needed = max([3, *(int(test["profile"].get("scanConfirmRepeat") or 3) for test, *_ in entries)])
        objective = median(item[3] for item in used)
        independent = len({str(item[2]["externalRun"]).strip() for item in used})
        representative = min(used, key=lambda item: (abs(item[3] - objective), item[2]["id"]))
        eligible.append((objective, level, representative, used, independent >= needed and len(used) >= needed))
    if not eligible:
        raise ValueError("摸高尚无达标档位")
    objective, level, representative, used, ready = min(eligible, key=lambda item: (-item[0], item[1]))
    if not ready or representative[2]["id"] != selected["id"]:
        raise ValueError("当前 Run 不是完成独立复测的 Goodput 代表")
    return {"level": level, "objective": "goodput_req_per_s", "median_goodput": objective,
            "representative_goodput": representative[3], "representative_run": selected["id"],
            "confirm_run_ids": [item[2]["id"] for item in used], "covered_levels": sorted(by_level),
            "groupSignature": group, "dependency": dependency, "evidence": note,
            "scope": "maximum_observed_eligible"}


def classification_binding(suite, row, run, prefix):
    binding = deepcopy(row)
    for field in ("scanKey", "scanAxis", "scanKind", "scanRound", "scanPlan", "searchGroup", "inheritGroup", "inheritSignature"):
        binding.pop(field, None)
    binding.update(name="BL_" + str(row.get("case_id") or "") + "_" + run["id"],
                   ecid=None, data_num=run["values"].get("total_req"),
                   concurrency=run["values"].get("max_concurrency"),
                   request_rate=run["values"].get("request_rate"), prefix_ratio=prefix, prefix_num=None,
                   seed=None, repeat=None, dp=None, dataset_type=None, prefix_test=None, enable_think=None,
                   origin="已有基线归集；不属于计划执行档位", linkedExecutionName=row.get("name"),
                   linkedSearchGroup=row.get("searchGroup"))
    return binding


def candidate(state, run, action, *, final_evidence=None, legacy=False, dependency_ids=None):
    if not run or run.get("valid") is not True or (run.get("publicationDeleted") and legacy):
        raise KeyErrorDetail(["Run 无发布资格"])
    suite, row = run_config(state, run)
    if run.get("id") in ATTENTION and suite.get("id") == "TS-000040":
        raise KeyErrorDetail(["历史关联待核"])
    if prefix_pending(state, suite, run) or run.get("prefixConflict"):
        raise KeyErrorDetail(["公共前缀配置冲突"])
    if not longest_eligible(row, run):
        raise KeyErrorDetail(["W07 既有发布资格"])
    mode = suite["profile"].get("mode")
    prefix = evidence_prefix(state, suite, row, run)
    certificate = None
    binding = None
    if mode == "fixed" and action == "publish":
        kind = "fixed"
    elif mode == "slo" and action == "classify":
        if run.get("baselineBinding") or (run.get("finalBaseline") or {}).get("active"):
            raise KeyErrorDetail(["只能重新分类普通摸高过程"])
        binding = classification_binding(suite, row, run, prefix)
        kind = "existing"
    elif mode == "slo" and isinstance(run.get("baselineBinding"), dict):
        if action != "publish":
            raise KeyErrorDetail(["已有摸高不是自主最终 Run"])
        kind = "existing"
    elif mode == "slo" and action == "publish" and run.get("publicationKind") == "existing" and not final_evidence:
        kind = "existing"
    elif mode == "slo" and (action == "final" or (legacy and (run.get("finalBaseline") or {}).get("active"))):
        if legacy:
            old = run["finalBaseline"]
            final_evidence = {**dict.fromkeys(("env", "steady", "cache", "goodput"), True), "note": old.get("evidence")}
        certificate = final_certificate(state, suite, row, run, final_evidence, dependency_ids)
        kind = "final"
    else:
        raise KeyErrorDetail(["普通摸高过程不可发布"])
    check_report(suite, row, run, prefix, kind)
    key = make_key(suite["profile"], row, suite["route"], prefix, existing=kind == "existing",
                   strategy=external_strategy(row, run) if kind == "existing" else None)
    return {"runId": run["id"], "key": key, "kind": kind, "certificate": certificate, "binding": binding,
            "suiteId": suite["id"], "associatedVersion": suite.get("version")}


def reason(value):
    if not isinstance(value, str) or not value.strip() or len(value) > 2000:
        raise ValueError("请填写有效的原因或证据引用")
    return value.strip()


def string_ids(values):
    if (not isinstance(values, list) or not values or len(values) > 3000 or
            any(not isinstance(value, str) or not value for value in values) or len(set(values)) != len(values)):
        raise ValueError("Run 列表无效")
    return values


def legacy_ids(state):
    return [run["id"] for run in state["results"] if run.get("published") and run.get("valid")
            and not run.get("publicationDeleted")]


def plan(state, request, *, admin=False):
    operation = request.get("operation")
    if not isinstance(operation, str) or operation not in {"publish", "final", "classify", "migrate", "withdraw", "deletepub"}:
        raise ValueError("未知的基线操作")
    if operation in {"migrate", "withdraw", "deletepub"} and not admin:
        raise BaselineForbidden("仅管理员可执行该基线操作")
    current = state.get(FIELD)
    if operation == "migrate":
        if current is not None:
            raise BaselineConflict("工作区已经启用基线治理")
        ids = legacy_ids(state)
    else:
        ids = string_ids(request.get("runIds"))
    groups, blocked = {}, []
    by_run = {entry["runId"]: entry for entry in (current or empty())["active"]}
    by_key = {entry["key"]: entry for entry in by_run.values()}
    for identity in ids:
        run = find(state, "results", identity)
        try:
            if operation in {"withdraw", "deletepub"}:
                item = by_run.get(identity)
                if not item:
                    raise KeyErrorDetail(["Run 当前不占位"])
            else:
                if identity in by_run:
                    raise KeyErrorDetail(["Run 已是当前代表"])
                action = "publish" if operation == "migrate" else operation
                item = candidate(state, run, action, final_evidence=request.get("evidence"), legacy=operation == "migrate")
            group = groups.setdefault(item["key"], {"key": item["key"], "current": by_key.get(item["key"]), "candidates": []})
            group["candidates"].append(item)
        except (KeyErrorDetail, ValueError) as error:
            blocked.append({"runId": identity, "fields": list(getattr(error, "fields", (str(error),)))})
    return {"groups": list(groups.values()), "blocked": blocked,
            "requiresMigration": current is None and operation != "migrate" and bool(legacy_ids(state))}

def add_event(state, governance, action, actor, why, *, entry=None, previous=None):
    event = {"id": "BGE-" + uuid4().hex, "action": action, "at": now(), "actor": actor, "reason": why,
             "runId": (entry or previous or {}).get("runId"), "releaseId": (entry or {}).get("releaseId"),
             "previousRunId": (previous or {}).get("runId"), "previousReleaseId": (previous or {}).get("releaseId"),
             "key": (entry or previous or {}).get("key")}
    if entry and entry.get("certificate"):
        event["certificate"] = deepcopy(entry["certificate"])
    if previous and previous.get("certificate"):
        event["previousCertificate"] = deepcopy(previous["certificate"])
    if entry and entry.get("reviewEvidence"):
        event["reviewEvidence"] = entry["reviewEvidence"]
    governance["events"].append(event)
    state.setdefault("audit", []).append({
        "id": event["id"], "at": event["at"], "actor": actor, "action": action,
        "ids": [identity for identity in (event["previousRunId"], event["runId"]) if identity],
        "reason": why, "baselineRelease": event["releaseId"], "previousBaselineRelease": event["previousReleaseId"],
    })
    return event


def active_entry(item, *, legacy=None, review=None):
    return {"key": item["key"], "runId": item["runId"], "kind": item["kind"],
            "releaseId": (legacy or {}).get("releaseId") or "BL-" + uuid4().hex,
            "at": (legacy or {}).get("publishedAt") or now(),
            "certificate": deepcopy(item.get("certificate")), "reviewEvidence": review}


def command_signature(request):
    request_id = request.get("requestId")
    if not isinstance(request_id, str) or not 16 <= len(request_id) <= 128:
        raise ValueError("操作编号无效")
    semantic = json.dumps(request, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)
    return request_id, sha256(semantic.encode("utf-8")).hexdigest()


def prior_receipt(state, request, actor):
    request_id, signature = command_signature(request)
    receipt = ((state.get(FIELD) or {}).get("receipts") or {}).get(request_id)
    if receipt and (receipt["signature"] != signature or receipt.get("actor") != actor):
        raise BaselineConflict("操作编号已经用于另一项提交")
    return receipt


def execute(state, request, *, admin=False, actor=None):
    operation = request["operation"]
    actor = actor or ("本机管理员" if admin else "本机发布端")
    checked = plan(state, request, admin=admin)
    if checked["requiresMigration"]:
        raise BaselineConflict("先由管理员确认存量代表，再开启发布")
    governance = deepcopy(state.get(FIELD) or empty())
    choices = request.get("choices")
    if not isinstance(choices, list) or any(not isinstance(choice, dict) for choice in choices):
        raise ValueError("代表选择无效")
    by_id = {item["runId"]: (item, group) for group in checked["groups"] for item in group["candidates"]}
    picked, publications, selected = set(), [], []
    if not choices and operation != "migrate":
        raise ValueError("请选择要提交的有效 Run")
    for choice in choices:
        identity = choice.get("runId")
        if not isinstance(identity, str) or identity not in by_id:
            raise BaselineConflict("候选已不可用，请重新预览")
        item, group = by_id[identity]
        if item["key"] in picked:
            raise ValueError("同一核心配置只能选择一个代表")
        picked.add(item["key"])
        occupied = group["current"]
        if "expectedReleaseId" not in choice or choice["expectedReleaseId"] != (occupied or {}).get("releaseId"):
            raise BaselineConflict("现有代表已变化，请重新确认")
        why = None
        if operation in {"classify", "withdraw", "deletepub"} or occupied:
            why = reason(choice.get("reason") or (request.get("source") if operation == "classify" and not occupied else None))
        review = None
        if occupied and operation not in {"withdraw", "deletepub"} and occupied["kind"] == "final" and item["kind"] == "existing":
            if not admin or choice.get("reviewApproved") is not True:
                raise BaselineForbidden("已有摸高替换自主验证基线须由管理员专项确认")
            review = reason(choice.get("reviewEvidence"))
        selected.append((item, occupied, why, review))

    if operation == "migrate":
        if picked != {group["key"] for group in checked["groups"]}:
            raise ValueError("存量治理需要逐组确认一个代表")
        if request.get("acknowledgedPending") != sorted(item["runId"] for item in checked["blocked"]):
            raise BaselineConflict("请确认所有待核旧发布")
        governance["pending"] = checked["blocked"]
        for group in checked["groups"]:
            chosen = next(item for item, *_ in selected if item["key"] == group["key"])
            for candidate_item in group["candidates"]:
                if candidate_item["runId"] != chosen["runId"]:
                    archived = active_entry(candidate_item, legacy=find(state, "results", candidate_item["runId"]))
                    add_event(state, governance, "保留旧发布历史", actor, "迁移裁决保留另一代表", previous=archived)

    for item, occupied, why, review in selected:
        if occupied:
            governance["active"] = [entry for entry in governance["active"] if entry["key"] != occupied["key"]]
        if operation in {"withdraw", "deletepub"}:
            title = "撤销发布" if operation == "withdraw" else "删除发布"
            event = add_event(state, governance, title, actor, why, previous=occupied)
            if operation == "deletepub":
                state.setdefault("trash", []).append({"id": "TR-" + uuid4().hex, "type": "publication",
                    "payload": {"runId": occupied["runId"], "publication": deepcopy(occupied),
                                "wasFinal": occupied["kind"] == "final"},
                    "at": event["at"], "reason": why})
            continue
        run = find(state, "results", item["runId"])
        if operation == "classify":
            run["baselineBinding"] = item["binding"]
            run["baselineSource"] = reason(request.get("source") or why)
            run["baselineProcessAvailable"] = False
        entry = active_entry(item, legacy=run if operation == "migrate" else None, review=review)
        if operation != "migrate" and not run.get("releaseId"):
            run.update(published=True, publishedAt=entry["at"], releaseId=entry["releaseId"], publicationKind=entry["kind"])
        if operation != "migrate" and entry["certificate"] and not run.get("finalBaseline"):
            run["finalBaseline"] = {**deepcopy(entry["certificate"]), "id": entry["releaseId"], "active": True,
                                    "group": request.get("displayGroup"), "confirmedAt": entry["at"]}
        governance["active"].append(entry)
        if operation != "migrate":
            governance["pending"] = [pending for pending in governance["pending"] if pending["runId"] != item["runId"]]
        publications.append(entry["releaseId"])
        action_label = "迁移纳入" if operation == "migrate" else "替换基线" if occupied else "发布基线"
        add_event(state, governance, action_label, actor, why or "确认代表 Run", entry=entry, previous=occupied)

    state[FIELD] = governance
    reconcile(state)
    request_id, signature = command_signature(request)
    receipt = {"id": request_id, "signature": signature, "actor": actor, "publications": publications}
    governance["receipts"][request_id] = receipt
    return receipt


def archived_runs(state):
    records = {}
    for entry in state.get("trash", []):
        payload = entry.get("payload", {})
        for item in payload.get("runs", []) + ([payload["run"]] if payload.get("run") else []):
            records[entry["id"], item["id"]] = item
    return records


def frozen_profile(state, run):
    try:
        suite, row = run_config(state, run)
        return suite.get("route"), suite.get("version"), suite["profile"], row
    except KeyErrorDetail:
        return None


def guard_save(previous, proposed, *, admin=False):
    """Ordinary saves can archive data, but cannot perform a publication transition."""
    former = {item["id"]: item for item in previous["results"]}
    archive = archived_runs(previous)
    archived = {item["id"]: item for item in archive.values()}
    current = (previous.get(FIELD) or empty())["active"]
    occupied = {item["runId"] for item in current}
    live_ids = {item["id"] for item in proposed["results"]}
    if occupied - live_ids:
        raise BaselineForbidden("活动基线须先由管理员撤销")
    if previous.get(FIELD):
        proposed_archive = archived_runs(proposed)
        current_archive = {item["id"]: item for item in proposed_archive.values()}
        if any(proposed_archive.get(identity) != item for identity, item in archive.items()):
            raise BaselineForbidden("历史回收记录须保留原始 Run 和发布资格")
        for identity in former.keys() - live_ids:
            if current_archive.get(identity) != former[identity]:
                raise BaselineForbidden("归档须完整保留原始 Run 和发布资格")
    for run in proposed["results"]:
        original = former.get(run["id"])
        if original is None and admin and run["id"] in archived:
            original = archived[run["id"]]
        if original:
            for field in PUBLICATION_FIELDS:
                if run.get(field) == original.get(field):
                    continue
                if (field == "publicationKind" and not previous.get(FIELD) and not original.get("published")
                        and not run.get("published") and {run.get(field), original.get(field)} <= {None, "process"}):
                    continue
                raise BaselineForbidden("发布状态只能通过基线操作更改")
            if previous.get(FIELD) and any(run.get(field) != original.get(field) for field in RUN_EVIDENCE):
                raise BaselineForbidden("已登记 Run 的原始配置与指标须保留")
            if previous.get(FIELD) and run["id"] in former:
                frozen = frozen_profile(previous, original)
                if frozen is not None and frozen != frozen_profile(proposed, run):
                    raise BaselineForbidden("须保留历史 Run 所用的冻结 Profile 和执行配置")
        elif (run.get("published") or run.get("finalBaseline") or run.get("releaseId") or run.get("publishedAt")
              or run.get("publicationDeleted") or run.get("publicationKind") not in (None, "fixed", "process", "existing")):
            raise BaselineForbidden("新 Run 的发布状态只能通过基线操作生成")
    if proposed.get("baselineReleases", []) != previous.get("baselineReleases", []):
        raise BaselineForbidden("历史发布记录只能通过受控操作更改")


def reconcile(state):
    governance = state.get(FIELD)
    if not governance:
        return
    runs = {run["id"]: run for run in state["results"]}
    retained = []
    for entry in governance["active"]:
        run = runs.get(entry["runId"])
        certificate = entry.get("certificate")
        try:
            if run is None or not run.get("valid"):
                raise ValueError("代表 Run 已失效")
            suite, row = run_config(state, run)
            if prefix_pending(state, suite, run) or run.get("prefixConflict"):
                raise ValueError("前缀配置证据失效")
            if certificate:
                dependency = certificate.get("dependency", {})
                if not dependency or any(identity not in runs or fingerprint(runs[identity]) != value
                                         for identity, value in dependency.items()):
                    raise ValueError("独立复测或摸高依赖记录失效")
                if scan_group(suite, row) != certificate.get("groupSignature") or any(
                        not trajectory_matches(state, *run_config(state, runs[identity]), runs[identity])
                        for identity in dependency):
                    raise ValueError("冻结摸高组或前缀证据失效")
            existing = entry["kind"] == "existing"
            key = make_key(suite["profile"], row, suite["route"], evidence_prefix(state, suite, row, run),
                           existing=existing, strategy=external_strategy(row, run) if existing else None)
            if key != entry["key"]:
                raise ValueError("冻结核心配置已变化")
            retained.append(entry)
        except ValueError as error:
            add_event(state, governance, "基线资格失效", "系统", str(error), previous=entry)
    governance["active"] = retained


def prepare_restore(previous, restored, *, actor=None):
    """Rebuild slots after a restore; old data is kept as pending history."""
    incoming = restored.pop(FIELD, None)
    original = previous.get(FIELD)
    if incoming is None and original is None:
        return
    governance = empty()
    if incoming is not None:
        if (not isinstance(incoming, dict) or incoming.get("version") != VERSION
                or not all(isinstance(incoming.get(key), list) for key in ("active", "events", "pending"))
                or not isinstance(incoming.get("receipts"), dict)):
            raise ValueError("备份的基线治理版本或结构无效")
        for entry in incoming["active"]:
            if (not isinstance(entry, dict) or not all(isinstance(entry.get(key), str) and entry[key]
                    for key in ("key", "runId", "releaseId", "kind", "at"))
                    or entry["kind"] not in {"fixed", "existing", "final"}):
                raise ValueError("备份的活动基线记录无效")
            run = find(restored, "results", entry["runId"])
            if run is None:
                raise ValueError("备份中的活动代表没有对应的原始 Run")
            cert = entry.get("certificate")
            evidence = {**dict.fromkeys(("env", "steady", "cache", "goodput"), True),
                        "note": cert.get("evidence")} if isinstance(cert, dict) else None
            operation = "final" if entry["kind"] == "final" else (
                "classify" if entry["kind"] == "existing" and entry.get("binding") and not run.get("baselineBinding") else "publish")
            dependencies = set(cert.get("dependency", {})) if isinstance(cert, dict) else None
            if operation == "final" and not dependencies:
                raise ValueError("备份中的最终基线缺少独立复测依赖")
            item = candidate(restored, run, operation, final_evidence=evidence, dependency_ids=dependencies)
            if item["kind"] != entry["kind"] or item["key"] != entry["key"]:
                raise ValueError("备份活动基线与冻结核心配置不符")
            licensed = deepcopy(entry)
            licensed["certificate"] = item["certificate"]
            if operation == "classify":
                run["baselineBinding"] = item["binding"]
                run["baselineSource"] = reason(entry.get("baselineSource"))
            governance["active"].append(licensed)
        governance["pending"] = deepcopy(incoming["pending"])
        governance["receipts"] = deepcopy(incoming["receipts"])
    else:
        governance["pending"] = [{"runId": identity, "fields": ["旧备份发布待核"]} for identity in legacy_ids(restored)]
    if original:
        governance["receipts"].update(deepcopy(original["receipts"]))
    events = {}
    for source in (original or empty(), incoming or empty()):
        for event in source["events"]:
            if not isinstance(event, dict) or not isinstance(event.get("id"), str):
                raise ValueError("备份基线历史事件无效")
            events.setdefault(event["id"], deepcopy(event))
    governance["events"] = list(events.values())
    active = {(entry["releaseId"], entry["runId"]) for entry in governance["active"]}
    for entry in (original or empty())["active"]:
        if (entry["releaseId"], entry["runId"]) not in active:
            add_event(restored, governance, "恢复备份时退出占位", actor or "本机管理员", "恢复工作区副本", previous=entry)
    restored[FIELD] = governance
    reconcile(restored)
