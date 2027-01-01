"""SQLite storage for the single-operator shared Performance LAB workspace."""
from collections import Counter, defaultdict
from contextlib import closing, contextmanager
from contextvars import ContextVar
from copy import deepcopy
from datetime import datetime, timezone
from decimal import Decimal
from fractions import Fraction
from hashlib import sha256
import json
import math
from pathlib import Path
import re
import sqlite3
import unicodedata
from uuid import uuid4

import baseline_governance as governance
from baseline_key import normalize_number
from config_catalog import (edit_catalog, merge_bindings, project_catalog,
                            validate_catalog, validate_saved_bindings)

TABLES = (("suites", "test_suites"), ("results", "runs"), ("imports", "import_batches"))
ROUTES = {"ASCEND_NATIVE", "MA_SERVICE"}
SCENE_DEFAULTS = {"fastF": 5, "fastP": 20, "bulkF": 5, "bulkP": 50}
SCENE_STATS = {key + "Stat": "p90" for key in SCENE_DEFAULTS}


def validated_scene_limits(limits):
    """Four legacy numbers mean P90. Never accept a partial or unknown statistical policy."""
    if (not isinstance(limits, dict) or set(limits) not in (set(SCENE_DEFAULTS), set(SCENE_DEFAULTS) | set(SCENE_STATS))
            or not all(type(limits[k]) in (int, float) and 0 < limits[k] <= 10_000_000 for k in SCENE_DEFAULTS)
            or not all(limits.get(k, "p90") in ("p90", "avg") for k in SCENE_STATS)):
        raise InvalidWorkspace("选型门限数值或统计口径无效")
    if all(limits.get(k, "p90") == "p90" for k in SCENE_STATS):
        return {k: limits[k] for k in SCENE_DEFAULTS}
    return limits


# Only workloads supplied with the application can be resolved by other browsers.
# Values use the canonical fixed-load key representation (input, output, prefix ratio).
SCENE_LOADS = {
    "fn": ("4096", "2048", "0"), "inline": ("2048", "128", "0"),
    "review": ("16384", "1024", "0.3"), "repair": ("65536", "1024", "0.6"),
    "repo": ("131072", "1024", "0.9"), "clarify": ("4096", "1024", "0"),
    "spec": ("32768", "1024", "0"), "cases": ("4096", "2048", "0.3"),
    "logs": ("65536", "1024", "0"), "lookup": ("2048", "512", "0"),
    "chat": ("8192", "1024", "0"), "doc": ("16384", "1024", "0"),
    "cross": ("131072", "1024", "0.9"),
}


class InvalidWorkspace(ValueError):
    """A submitted workspace fails validation."""


class ForbiddenChange(InvalidWorkspace):
    """A mutation is reserved for the local administrator."""


class WorkspaceConflict(RuntimeError):
    """A write used a stale revision."""


def json_text(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"), allow_nan=False)


def empty_workspace():
    return {"version": 6, "seq": 0, "suites": [], "results": [], "imports": [],
            "draft": None, "trash": [], "audit": [], "baselineReleases": []}


def records(workspace, key):
    items = workspace.get(key, [])
    if not isinstance(items, list):
        raise InvalidWorkspace(f"{key} 必须是记录列表")
    indexed = {}
    for item in items:
        record_id = item.get("id") if isinstance(item, dict) else None
        if not isinstance(record_id, str) or not record_id or record_id in indexed:
            raise InvalidWorkspace(f"{key} 含无效或重复 ID")
        indexed[record_id] = item
    return indexed


WORKLOAD_PHASE_CASES = {"完整PD": ("C", "C"), "纯P": ("P",), "纯D": ("D", "D")}
BUILTIN_WORKLOADS = {f"W{n:02d}" for n in range(1, 8)}
BUILTIN_CASE_LIMIT = {"C":14, "P":7, "D":10}
WORKLOAD_CATALOG_READ_ONLY = False


def validate_dynamic_defaults(catalog):
    history = catalog.get("dynamicDefaults", [])
    if not isinstance(history, list):
        raise InvalidWorkspace("动态负载默认值列表无效")
    fields = {"id", "revision", "source_type", "name", "conditions", "ttft"}
    for index, item in enumerate(history, 1):
        if (not isinstance(item, dict) or set(item) != fields or item["id"] != "W07"
                or type(item["revision"]) is not int or item["revision"] != index
                or item["source_type"] != "USER_INPUT"
                or not isinstance(item["name"], str) or not item["name"].strip() or len(item["name"]) > 80
                or not isinstance(item["conditions"], str) or len(item["conditions"]) > 500
                or item["ttft"] is not None and not valid_target(item["ttft"], 1000)):
            raise InvalidWorkspace("W07 默认值或修订无效")


def guard_dynamic_change(previous, submitted, admin):
    old = previous.get("workloadCatalog", {}).get("dynamicDefaults", [])
    catalog = submitted.get("workloadCatalog", {})
    new = catalog.get("dynamicDefaults", [])
    if old == new:
        return
    if not admin:
        raise ForbiddenChange("动态负载默认值仅限管理员维护")
    if len(new) != len(old)+1 or new[:-1] != old or "W07" in catalog.get("disabled", []):
        raise InvalidWorkspace("仅可为已启用的 W07 追加一条默认值修订")
    if old and all(old[-1][k] == new[-1][k] for k in ("name", "conditions", "ttft")):
        raise InvalidWorkspace("动态负载默认值未变更")
    events = [event for event in submitted.get("audit", [])[len(previous.get("audit", [])):]
              if event.get("action") == "修改动态负载默认值" and event.get("ids") == ["W07"]]
    if len(events) != 1:
        raise InvalidWorkspace("W07 变更缺少差异审计")
    events[0].update(actor="本机管理员", at=datetime.now(timezone.utc).isoformat(),
                     before=old[-1] if old else {"id": "W07", "revision": 0, "ttft": None},
                     after=new[-1])


def pressure_initial(key):
    return (8, 1, 0) if key == "W07" else (128, 32, 0)


def valid_target(value, scale=1):
    return type(value) in (float, int) and 0 < value <= 1.7976931348623157e308 / scale


def safe_integer(value, minimum=1):
    return type(value) is int and minimum <= value <= 2**53 - 1


MAX_CASES = {"C13": "完整PD", "C14": "完整PD", "P07": "纯P", "D09": "纯D", "D10": "纯D"}


def check_longest_plan(suite, row):
    p, m = suite["profile"], row.get("maxSequence")
    phase = row.get("phase")
    if (not isinstance(m, dict) or m.get("purpose") != "max" or m.get("workloadId") != "W07"
            or p.get("maxSequencePurpose", "max") != "max" or row.get("workloadId") != "W07"
            or phase != MAX_CASES.get(row.get("case_id")) or phase is None):
        raise InvalidWorkspace("最长序列配置无效，历史探索套只保留原用途")
    paths = m.get("paths")
    if (not isinstance(paths, list) or not paths or any(path not in ROUTES for path in paths)
            or suite["route"] not in paths or len(set(paths)) != len(paths)
            or p.get("maxSequenceScope") == "both" and set(paths) != ROUTES
            or not set(p.get("paths") or [suite["route"]]).issubset(paths)):
        raise InvalidWorkspace("最长序列路径不符合冻结计划")
    limits = {path: p.get("maxSequenceMAContext" if path == "MA_SERVICE" else "maxSequenceNativeContext")
              for path in paths}
    context, reserve = p.get("context"), p.get("maxSequenceReserve", 1024)
    if not all(safe_integer(x) for x in [context, *limits.values()]) or not safe_integer(reserve, 0):
        raise InvalidWorkspace("最长序列缺少有效容量或预留")
    effective = min(context, *limits.values())
    length = effective - 1024 - reserve
    expected = dict(routeLimits=limits, configuredContext=context, effectiveContext=effective,
                    reserve=reserve, outputBudget=1024, boundaryInput=length, targetInput=length)
    if (length <= 0 or any(m.get(k) != v for k, v in expected.items())
            or row.get("input_len") != length or row.get("output_len") != (1 if phase == "纯P" else 1024)):
        raise InvalidWorkspace("最长序列长度与冻结预算不一致")
    if phase == "纯D":
        if (p.get("dMechanism") != "D-REAL-KV" or p.get("maxSequenceKVConfirmed") != "confirmed"
                or row.get("prefix_ratio") is not None):
            raise InvalidWorkspace("最长序列纯 D 需确认真实 KV 隔离")
    elif (row.get("prefix_ratio") != 0 or row.get("prefix_num") != 0
          or row.get("prefix_test") is not False or row.get("dataset_type") != "normal"):
        raise InvalidWorkspace("最长序列 PD / P 必须使用零公共前缀")


def grid_levels(plan, axis):
    values = [plan.get(k) for k in ("min", "max", "step")] if isinstance(plan, dict) else []
    if (len(values) != 3 or axis not in ("concurrency", "request_rate")
            or not all((safe_integer if axis == "concurrency" else valid_target)(x) for x in values)):
        raise InvalidWorkspace("扫描范围或步长无效")
    lo, hi, step = values
    if hi < lo or (hi-lo)/step >= 200:
        raise InvalidWorkspace("每组扫描最多 200 档")
    levels = [round(lo+i*step, 8) for i in range(math.floor((hi-lo)/step+1e-8)+1)]
    if levels[-1] < hi-1e-8:
        levels.append(hi)
    if len(levels) > 200 or len(set(levels)) != len(levels) or levels[0] <= 0:
        raise InvalidWorkspace("扫描档位超限或重复")
    return set(levels)


def check_followup(suite, row, previous, levels):
    source = row.get("pressureSource") or {}
    parent = previous.get(suite.get("copyOf"))
    kind = row.get("scanKind")
    level = row.get(row["scanAxis"])
    if (not parent or not row.get("inheritSignature") or row["inheritGroup"] != row["searchGroup"]
            or kind not in ("confirm", "refine") or level not in levels
            or kind == "confirm" and len(levels) != 1):
        raise InvalidWorkspace("同组补测或复测缺少有效父组及档位")
    if source and (source.get("suiteId") != parent["id"] or source.get("version") != parent["version"]
                   or source.get("kind") != ("retest" if kind == "confirm" else "followup")):
        raise InvalidWorkspace("同组补测或复测与父套版本不符")
    group = governance.scan_group(suite, row)
    if not any(governance.scan_group(parent, c) == group
               and (not source or c["name"] == source.get("runName"))
               and (kind != "confirm" or level == c.get(row["scanAxis"]))
               for c in parent["rows"]):
        raise InvalidWorkspace("不允许改变父组目标或跨组补档")


def check_frozen_design(suite, workspace, previous):
    """Check new Unified configurations only. Never normalize or rewrite old snapshots."""
    p = suite["profile"]
    groups, seen, names = {}, set(), set()
    plans = p.get("scanRequirements") or {}
    if not isinstance(plans, dict) or not suite["rows"] or p.get("mode") not in ("fixed", "slo"):
        raise InvalidWorkspace("冻结测试套缺少执行模式或用例")
    for row in suite["rows"]:
        phase, source = row.get("phase"), row.get("sloSource")
        name = row.get("name")
        if not isinstance(name, str) or not name or name in names:
            raise InvalidWorkspace("执行用例名缺失或重复")
        names.add(name)
        if ("defaultRevision" in row or plans) and not source:
            raise InvalidWorkspace("新设计用例缺少实际目标来源")
        if phase not in ("完整PD", "纯P", "纯D"):
            raise InvalidWorkspace("测试阶段无效")
        for key, excluded in (("ttft", "纯D"), ("tpot", "纯P")):
            val = row.get(key)
            if (phase == excluded and val is not None or
                    phase != excluded and (p["mode"] == "slo" or val is not None or row.get("ref_"+key) is not None)
                    and not valid_target(val, 1000 if key == "ttft" else 1)):
                raise InvalidWorkspace("用例实际 SLO 缺失或不适用于本阶段")
        if (not all(safe_integer(row.get(k)) for k in ("input_len","output_len","data_num","concurrency","dp","repeat"))
                or row["concurrency"] > row["data_num"]
                or not safe_integer(row.get("seed"), 0) or not safe_integer(row.get("prefix_num"), 0)
                or row.get("dataset_type") not in ("normal", "prefix_cache")
                or type(row.get("prefix_test")) is not bool or type(row.get("enable_think")) is not bool
                or type(row.get("request_rate")) not in (int,float) or row["request_rate"] < 0
                or not math.isfinite(row["request_rate"]) or row["prefix_num"] > row["data_num"]):
            raise InvalidWorkspace("正式生成前须补齐合法执行参数")
        if source is not None:
            if (not isinstance(source, dict) or source.get("version") != 1
                    or not isinstance(source.get("initial"), dict) or not isinstance(source.get("manualFields"), list)
                    or any(k not in ("ttft","tpot") for k in source["manualFields"])):
                raise InvalidWorkspace("目标来源无效")
            for k in ("ttft", "tpot"):
                if k not in source["manualFields"] and source["initial"].get(k) != row.get(k):
                    raise InvalidWorkspace("实际目标缺少修改记录")
        if row.get("case_id") in MAX_CASES or row.get("maxSequence") or row.get("workloadId") == "W07":
            check_longest_plan(suite,row)
            catalog = workspace.get("workloadCatalog", {})
            if source is not None:
                rev = row.get("defaultRevision")
                history = catalog.get("dynamicDefaults", [])
                if not safe_integer(rev, 0) or rev > len(history):
                    raise InvalidWorkspace("W07 默认值修订不存在")
                expected = history[rev-1]["ttft"] if rev and phase != "纯D" else None
                if source["initial"].get("ttft") != expected:
                    raise InvalidWorkspace("W07 TTFT 初值与修订不一致")
                if p["mode"] == "fixed" and (row.get("pressureSource") or {}).get("kind") not in ("copy","workloadDefault"):
                    raise InvalidWorkspace("W07 固定压力来源无效")
        if p["mode"] != "slo":
            continue
        axis, key, plan = row.get("scanAxis"), row.get("scanKey"), row.get("scanPlan")
        if not key or axis != p.get("searchAxis") or not row.get("searchGroup"):
            raise InvalidWorkspace("摸高用例缺少组或档位")
        if row.get("inheritGroup"):
            check_followup(suite, row, previous, grid_levels(plan, axis))
            continue
        if plans and plans.get(key) != {"id":row.get("case_id"),"plan":plan}:
            raise InvalidWorkspace("扫描计划不一致")
        seen.add(key)
        sig = json_text([key, governance.scan_group(suite, row)])
        if sig not in groups:
            groups[sig] = (plan, grid_levels(plan,axis), set())
        config, expected, actual = groups[sig]
        level = row.get(axis)
        if (config != plan or level not in expected or level in actual
                or axis == "concurrency" and row["request_rate"] != 0):
            raise InvalidWorkspace("摸高档位越界、重复或混用计划")
        actual.add(level)
    if (plans and set(plans) != seen) or any(expected != actual for _,expected,actual in groups.values()):
        raise InvalidWorkspace("不同目标须分别覆盖完整扫描档位")


def validate_workload_catalog(catalog):
    """Validate the optional schema-6 workload catalog and its stable references."""
    if (not isinstance(catalog, dict) or type(catalog.get("version")) is not int
            or catalog["version"] != 1 or not isinstance(catalog.get("definitions"), list)
            or not isinstance(catalog.get("disabled"), list)):
        raise InvalidWorkspace("基础负载目录格式无效")
    validate_dynamic_defaults(catalog)
    revisions = dict.fromkeys(BUILTIN_WORKLOADS, 1)
    case_ids = {f"{prefix}{n:02d}" for prefix, limit in BUILTIN_CASE_LIMIT.items()
                for n in range(1, limit + 1)}

    def number(value):
        return isinstance(value, (float, int)) and type(value) is not bool and abs(value) <= 2**53 - 1

    for definition in catalog["definitions"]:
        if not isinstance(definition, dict):
            raise InvalidWorkspace("基础负载定义无效")
        key, revision = definition.get("id"), definition.get("revision")
        if (not isinstance(key, str) or not re.fullmatch(r"W(?:0[1-9]|[1-9][0-9]+)", key)
                or key == "W07" or type(revision) is not int or revision != revisions.get(key, 0) + 1):
            raise InvalidWorkspace("基础负载编号或修订号无效")
        for field, limit in (("name", 80), ("conditions", 500)):
            if not isinstance(definition.get(field), str) or len(definition[field]) > limit:
                raise InvalidWorkspace("基础负载名称或适用条件格式无效")
        for field in ("input", "output"):
            if type(definition.get(field)) is not int or not 0 < definition[field] <= 2**53 - 1:
                raise InvalidWorkspace("Token 须为正整数")
        field, upper = ("prefix_ratio", 1) if "prefix_ratio" in definition else ("cache", 100)
        ratio, ttft = definition.get(field), definition.get("ttft")
        if not number(ratio) or not 0 <= ratio <= upper or (ttft is not None and (not number(ttft) or ttft <= 0)):
            raise InvalidWorkspace("公共前缀比例或 TTFT 格式无效")
        phases = definition.get("phases")
        if not isinstance(phases, list) or not phases or phases != [p for p in WORKLOAD_PHASE_CASES if p in phases]:
            raise InvalidWorkspace("派生阶段无效")
        prefixes = [prefix for phase in phases for prefix in WORKLOAD_PHASE_CASES[phase]]
        ids = definition.get("caseIds")
        if not isinstance(ids, list) or len(ids) != len(prefixes) or definition.get("source_type") != "USER_INPUT":
            raise InvalidWorkspace("派生评价点数量或来源无效")
        for case_id, prefix in zip(ids, prefixes):
            if (not isinstance(case_id, str) or not re.fullmatch(prefix + r"(?:0[1-9]|[1-9][0-9]+)", case_id)
                    or case_id in case_ids):
                raise InvalidWorkspace("派生评价点编号无效或重复")
            case_ids.add(case_id)
        revisions[key] = revision
    disabled = catalog["disabled"]
    if (any(not isinstance(key, str) or key not in revisions for key in disabled)
            or len(set(disabled)) != len(disabled)):
        raise InvalidWorkspace("停用基础负载列表无效")
    validate_workload_display(catalog, revisions)


def validate_workload_display(catalog, known):
    deleted = catalog.get("deletedIds", [])
    if (not isinstance(deleted, list) or
            any(not isinstance(k, str) or k in BUILTIN_WORKLOADS or k not in known
                or k not in catalog["disabled"] for k in deleted) or len(set(deleted)) != len(deleted)):
        raise InvalidWorkspace("仅可删除已登记为停用的自定义负载")
    remaining = set(known) - set(deleted)
    order = catalog.get("displayOrder", list(remaining))
    if (not isinstance(order, list) or len(order) != len(remaining)
            or any(not isinstance(k, str) for k in order) or set(order) != remaining):
        raise InvalidWorkspace("显示顺序须完整包含每个未删除的负载，不能重复")
    labels = catalog.get("tagsById", {})
    if not isinstance(labels, dict):
        raise InvalidWorkspace("标签映射无效")
    for key, tags in labels.items():
        if (key not in remaining or not isinstance(tags, list)
                or any(not isinstance(t, str) or not 1 <= len(t) <= 20 or t.strip() != t
                       or re.search(r"[,，;；、\x00-\x1f]", t) for t in tags)
                or len({unicodedata.normalize("NFKC", t).lower() for t in tags}) != len(tags)):
            raise InvalidWorkspace("标签须为 1 至 20 字且同一负载不可重复")


def workload_case_index(catalog):
    # Include superseded IDs. Do not interpret legacy test-suite IDs as Unified Cases.
    index = {case: d["id"] for d in catalog.get("definitions", []) for case in d["caseIds"]}
    for prefix, limit in BUILTIN_CASE_LIMIT.items():
        for number in range(1, limit + 1):
            n = number if prefix == "P" else (number + 1) // 2
            index[f"{prefix}{number:02d}"] = f"W{7 if prefix == 'D' and n == 5 else n:02d}"
    return index


def referenced_workloads(record, index):
    """Resolve typed references in frozen rows, merged targets, scan plans and revision snapshots."""
    found = set()

    def visit(value, unified=True):
        if isinstance(value, list):
            for item in value:
                visit(item, unified)
            return
        if not isinstance(value, dict):
            return
        # Read known scalar fields directly. A run may carry hundreds of other
        # metrics; only nested collections among those can contain references.
        for field in ("standard", "suite"):
            tag = value.get(field)
            if isinstance(tag, str) and tag:
                unified = tag == "Unified"
        for key in ("workloadId", "基础负载ID"):
            item = value.get(key)
            if isinstance(item, str):
                found.add(item)
        if unified:
            for key in ("case_id", "caseId", "Case ID", "standardCaseId", "source_id"):
                item = value.get(key)
                if isinstance(item, str) and item in index:
                    found.add(index[item])
        for key, item in value.items():
            if not isinstance(item, (dict, list)):
                continue
            if unified and key == "selected" and isinstance(item, list):
                found.update(index[k] for k in item if isinstance(k, str) and k in index)
            elif unified and key == "scanRequirements" and isinstance(item, dict):
                for spec in item.values():
                    if isinstance(spec, dict) and isinstance(spec.get("id"), str) and spec["id"] in index:
                        found.add(index[spec["id"]])
            else:
                visit(item, unified)
    visit(record)
    return found


WORKLOAD_SOURCES = ("suites", "results", "imports", "baselineReleases", "trash", governance.FIELD)


def lost_workloads(previous, state, index):
    # An unchanged branch cannot lose any references. Only scan the whole
    # surviving workspace when a changed branch may have lost its last use.
    changed = [key for key in WORKLOAD_SOURCES if previous.get(key) != state.get(key)]
    if not changed:
        return set()
    if previous.get("configCatalogBindings") != state.get("configCatalogBindings"):
        changed.append("configCatalogBindings")
    lost = set()
    for key in changed:
        old, new = previous.get(key), state.get(key)
        if isinstance(old, list) and isinstance(new, list):
            # Compare each old item with its replacement at the same position.
            # A move can only overestimate losses; the final scan resolves it.
            for i, item in enumerate(old):
                other = new[i] if i < len(new) else None
                if item != other:
                    lost.update(referenced_workloads(item, index) - referenced_workloads(other, index))
        else:
            lost.update(referenced_workloads(old, index) - referenced_workloads(new, index))
    lost.difference_update(BUILTIN_WORKLOADS)
    if lost:
        # Submitted history cannot stand in for a surviving business reference.
        lost.difference_update(workspace_workloads({**state, "workloadUsageHistory": []}, index))
    return lost


def workspace_workloads(workspace, index, include_draft=False):
    found = set(workspace.get("workloadUsageHistory", []))
    for key in (*WORKLOAD_SOURCES, "configCatalogBindings"):
        found.update(referenced_workloads(workspace.get(key), index))
    if include_draft:
        found.update(referenced_workloads(workspace.get("draft"), index))
    return found


# The copied row may receive a new execution identifier. The workload, targets
# and executable conditions come from the cited frozen row.
FROZEN_COPY_FIELDS = (
    "case_id", "source_id", "workloadId", "workloadRevision", "phase", "evaluationTargets",
    "input_len", "output_len", "data_num", "concurrency", "request_rate", "prefix_num",
    "dataset_type", "seed", "dp", "repeat", "prefix_test", "enable_think", "ttft", "tpot",
    "maxSequence", "scanAxis", "scanPlan",
)


def check_workload_availability(suite, workspace, prior_workspace, before, index, unavailable):
    if not unavailable:
        return
    standard = suite.get("standard")
    deleted = set(workspace.get("workloadCatalog", {}).get("deletedIds", []))
    parent_id = suite.get("copyOf")
    parent = before.get(parent_id) if isinstance(parent_id, str) else None
    sources = ({c["name"]: c for c in compatible_frozen(parent)["rows"] if isinstance(c.get("name"), str)}
               if parent and parent.get("standard") == standard else {})
    allowed = set()
    copied = set()
    for row in suite["rows"]:
        refs = referenced_workloads({"standard": standard, "row": row}, index) & unavailable
        if not refs:
            continue
        pressure = row.get("pressureSource")
        source = pressure if isinstance(pressure, dict) else {}
        name = source.get("runName")
        original = sources.get(name) if isinstance(name, str) else None
        if (refs & deleted or original is None or source.get("suiteId") != parent["id"]
                or source.get("version") != parent["version"]
                or not refs <= referenced_workloads({"standard": standard, "row": original}, index)):
            raise InvalidWorkspace("负载已停用或删除，须核对原冻结用例")
        if not row.get("inheritGroup"):
            ratio = governance.evidence_prefix(prior_workspace, parent, original, {})
            if (source.get("kind") != "copy" or name in copied
                    or any(row.get(k) != original.get(k) for k in FROZEN_COPY_FIELDS)
                    or row.get("prefix_ratio") != ratio):
                raise InvalidWorkspace("停用负载仅可按原冻结条件复制")
            copied.add(name)
        elif suite["profile"].get("mode") != "slo":
            raise InvalidWorkspace("停用负载仅可按原组开展补测或复测")
        # check_frozen_design subsequently verifies the parent group and levels.
        allowed.update(refs)
    if referenced_workloads({"standard": standard, "profile": suite["profile"]}, index) & (unavailable - allowed):
        raise InvalidWorkspace("负载已停用或删除，请重新核对标准用例")


def guard_workload_directory(previous, submitted, admin, restore=False):
    """Called under BEGIN IMMEDIATE, before any submitted removal can hide evidence."""
    old, new = (s.get("workloadCatalog", {}) for s in (previous, submitted))
    if WORKLOAD_CATALOG_READ_ONLY and (old != new or previous.get(PRESSURE_CATALOG) != submitted.get(PRESSURE_CATALOG)):
        raise ForbiddenChange("兼容回退期间基础负载库和默认压力仅可查看")
    if not admin and old != new:
        raise ForbiddenChange("基础负载库仅可从管理员入口修改")
    before, after = old.get("definitions", []), new.get("definitions", [])
    deleted = set(new.get("deletedIds", []))
    prior_deleted = set(old.get("deletedIds", []))
    if not prior_deleted.issubset(deleted):
        raise InvalidWorkspace("不能覆盖已删除负载记录，请核对备份或刷新页面")
    if not restore and after[:len(before)] != before:
        raise InvalidWorkspace("负载定义和历史评价点只允许追加")
    if any(d["id"] in deleted for d in after[len(before):]):
        raise InvalidWorkspace("不能修订已删除的负载")
    if not restore and any(k in old and k not in new for k in ("tagsById", "displayOrder")):
        raise InvalidWorkspace("目录信息不完整，请刷新管理页面")
    index = workload_case_index(new)
    removed = deleted - prior_deleted
    if removed:
        existing = {d["id"] for d in before}
        if not restore and not removed <= existing:
            raise InvalidWorkspace("负载不存在，无法删除")
        used = workspace_workloads(previous, workload_case_index(old), True) | workspace_workloads(submitted, index, True)
        if removed & used:
            raise InvalidWorkspace("负载已被使用或引用，不能删除：" + "、".join(sorted(removed & used)))
    for key in deleted:
        if [d for d in before if d["id"] == key] != [d for d in after if d["id"] == key] and key in prior_deleted:
            raise InvalidWorkspace("已删除负载的编号与定义须保留")
    if restore:
        return
    # Reject old clients dropping presentation metadata or bypassing the review action.
    events = submitted.get("audit", [])[len(previous.get("audit", [])):]
    for key, action in (("tagsById", "修改负载标签"), ("displayOrder", "调整负载顺序"),
                        ("deletedIds", "删除基础负载")):
        if old.get(key) == new.get(key):
            continue
        if key == "displayOrder":
            original = old.get(key, [])
            appended = [d["id"] for d in after[len(before):] if d["id"] not in original]
            if original and new[key] == [k for k in original if k not in removed] + appended:
                continue
        if key == "tagsById" and removed and new[key] == {k: v for k, v in old.get(key, {}).items() if k not in removed}:
            continue
        if key == "deletedIds":
            changed = removed
        elif key == "tagsById":
            changed = {k for k in set(old.get(key, {})) | set(new[key]) if old.get(key, {}).get(k) != new[key].get(k)}
        else:
            changed = set(new[key])
        event = next((e for e in events if isinstance(e, dict) and e.get("action") == action
                      and isinstance(e.get("ids"), list) and all(isinstance(k, str) for k in e["ids"])
                      and sorted(e["ids"]) == sorted(changed)), None)
        if not event:
            raise InvalidWorkspace(action + "缺少相符的管理员操作记录")
        event.update(actor="本机管理员", at=datetime.now(timezone.utc).isoformat(), source_type="USER_INPUT")


PRESSURE_FIELDS = ("data_num", "concurrency", "request_rate")
PRESSURE_CATALOG = "fixedPressureCatalog"


def pressure_versions(workspace):
    """Append-only per-workload revisions. Absence means built-in revision zero."""
    if PRESSURE_CATALOG not in workspace:
        return {}
    catalog = workspace[PRESSURE_CATALOG]
    if (not isinstance(catalog, dict) or set(catalog) != {"version", "changes"}
            or type(catalog["version"]) is not int or catalog["version"] != 1
            or not isinstance(catalog["changes"], list)):
        raise InvalidWorkspace("默认压力目录格式无效")
    known = BUILTIN_WORKLOADS | {d["id"] for d in workspace.get("workloadCatalog", {}).get("definitions", [])}
    versions = {}
    fields = {"workloadId", "revision", *("default_" + k for k in PRESSURE_FIELDS)}
    for change in catalog["changes"]:
        if not isinstance(change, dict) or set(change) != fields:
            raise InvalidWorkspace("默认压力字段不完整")
        key, revision = change["workloadId"], change["revision"]
        if not isinstance(key, str) or key not in known:
            raise InvalidWorkspace("不支持该负载的普通默认压力")
        history = versions.setdefault(key, [])
        if type(revision) is not int or revision != len(history) + 1:
            raise InvalidWorkspace("默认压力修订号无效")
        n, c, r = (change["default_" + k] for k in PRESSURE_FIELDS)
        if (type(n) is not int or type(c) is not int or not 1 <= c <= n <= 2**53 - 1
                or type(r) not in (float, int) or not 0 <= r <= 1.7976931348623157e308):
            raise InvalidWorkspace("默认请求数和并发须为正整数，并发不能超过请求数，速率须为非负有限数")
        history.append((n, c, r))
    return versions


def validate_pressure_sources(workspace):
    versions = pressure_versions(workspace)
    for suite in workspace["suites"]:
        for row in suite["rows"]:
            if "pressureSource" not in row:
                continue
            source = row["pressureSource"]
            if (not isinstance(source, dict) or source.get("kind") not in
                    ("workloadDefault", "maximum", "standard", "scan", "followup", "retest", "copy", "historical", "legacy")
                    or not isinstance(source.get("initial"), dict) or set(source["initial"]) != set(PRESSURE_FIELDS)
                    or not isinstance(source.get("manualFields"), list)
                    or any(k not in PRESSURE_FIELDS for k in source["manualFields"])):
                raise InvalidWorkspace("压力来源无效")
            if source["kind"] != "workloadDefault":
                continue
            key, rev = source.get("workloadId"), source.get("pressureRevision")
            if (not isinstance(key, str) or key not in BUILTIN_WORKLOADS and key not in versions and not any(d["id"] == key for d in workspace.get("workloadCatalog", {}).get("definitions", []))
                    or key != row.get("workloadId")
                    or type(rev) is not int or not 0 <= rev <= len(versions.get(key, []))):
                raise InvalidWorkspace("负载压力修订不存在")
            expected = versions[key][rev-1] if rev else pressure_initial(key)
            for field, value in zip(PRESSURE_FIELDS, expected):
                initial = source["initial"][field]
                if (type(initial) not in (int, float) or initial != value
                        or field not in source["manualFields"] and row.get(field) != value):
                    raise InvalidWorkspace("压力初值或手工调整记录与修订不符")


def guard_pressure_change(previous, submitted, admin):
    if submitted.get(PRESSURE_CATALOG) == previous.get(PRESSURE_CATALOG):
        return
    if not admin:
        raise ForbiddenChange("默认压力仅可从管理员入口修改")
    old = previous.get(PRESSURE_CATALOG, {}).get("changes", [])
    changes = submitted[PRESSURE_CATALOG]["changes"]
    if len(changes) != len(old) + 1 or changes[:-1] != old:
        raise InvalidWorkspace("压力修订仅允许追加，不能改写历史")
    change = changes[-1]
    key = change["workloadId"]
    if key in submitted.get("workloadCatalog", {}).get("disabled", []):
        raise InvalidWorkspace("停用的负载不可修改默认压力")
    values = {k: change["default_" + k] for k in PRESSURE_FIELDS}
    history = pressure_versions(previous).get(key)
    old_values = dict(zip(PRESSURE_FIELDS, history[-1] if history else pressure_initial(key)))
    if values == old_values:
        raise InvalidWorkspace("默认压力未发生变更")
    events = submitted.get("audit", [])[len(previous.get("audit", [])):]
    if not events or events[-1].get("action") != "修改默认压力" or events[-1].get("ids") != [key]:
        raise InvalidWorkspace("默认压力变更缺少审计")
    events[-1].update(actor="本机管理员", at=datetime.now(timezone.utc).isoformat(),
                      pressureRevision=change["revision"], before=old_values, pressure=values)


def validate_workspace(workspace):
    if not isinstance(workspace, dict) or workspace.get("version") != 6:
        raise InvalidWorkspace("需要 schema 6 工作区")
    seq = workspace.get("seq")
    if type(seq) is not int or not 0 <= seq <= 2**53 - 1:
        raise InvalidWorkspace("工作区序号无效")
    if any(key not in workspace for key in ("suites", "results")):
        raise InvalidWorkspace("备份缺少测试套或结果")
    suites = records(workspace, "suites")
    for suite in suites.values():
        if (suite.get("route") not in ROUTES or not isinstance(suite.get("profile"), dict)
                or not isinstance(suite.get("rows"), list)
                or any(not isinstance(row, dict) for row in suite["rows"])):
            raise InvalidWorkspace(f"测试套 {suite['id']} 的冻结配置无效")
    for run in records(workspace, "results").values():
        if run.get("suiteId") not in suites or not isinstance(run.get("values"), dict):
            raise InvalidWorkspace(f"Run {run['id']} 缺少活动测试套或指标")
    for key in ("imports", "trash", "audit", "baselineReleases"):
        records(workspace, key)
    if "workloadCatalog" in workspace:
        validate_workload_catalog(workspace["workloadCatalog"])
    history = workspace.get("workloadUsageHistory", [])
    if not isinstance(history, list) or any(not isinstance(k, str) for k in history):
        raise InvalidWorkspace("历史负载使用记录无效")
    if workspace.get("workloadCatalog", {}).get("deletedIds"):
        directory = workspace["workloadCatalog"]
        if set(directory["deletedIds"]) & workspace_workloads(workspace, workload_case_index(directory)):
            raise InvalidWorkspace("已删除的负载仍有历史或业务引用")
    validate_pressure_sources(workspace)
    if "configCatalog" in workspace:
        validate_catalog(workspace["configCatalog"])
    if "configCatalogBindings" in workspace:
        validate_saved_bindings(workspace)
    json_text(workspace)


def locked_suite_ids(workspace):
    locked = {run["suiteId"] for run in workspace["results"]}
    for batch in workspace.get("imports", []):
        accepted = batch.get("accepted")
        if isinstance(accepted, (int, float)) and accepted > 0:
            locked.add(batch.get("suiteId"))
    known = list(workspace["suites"])
    for entry in workspace.get("trash", []):
        payload = entry.get("payload", {})
        if entry.get("type") == "suite":
            locked.update(run.get("suiteId") for run in payload.get("runs", []))
            if payload.get("suite"):
                known.append(payload["suite"])
        if entry.get("type") == "run" and payload.get("run"):
            locked.add(payload["run"].get("suiteId"))
    owners = {}
    for suite in known:
        for row in suite["rows"]:
            if row.get("searchGroup"):
                owners.setdefault(row["searchGroup"], set()).add(suite["id"])
    for suite in known:
        for row in suite["rows"]:
            if row.get("inheritGroup"):
                locked.update(owners.get(row["inheritGroup"], set()) - {suite["id"]})
    return sorted(suite["id"] for suite in workspace["suites"]
                  if suite["id"] in locked or suite.get("reconstructed"))


def scene_references(workspace):
    """Keep batch IDs in governance. Advice identifies one activation of one Run."""
    active = [e for e in workspace.get(governance.FIELD, {}).get("active", []) if e["kind"] == "fixed"]
    counts = Counter(e["releaseId"] for e in active)
    refs = {}
    for e in active:
        release = e["releaseId"]
        # Native publications have their own UUID. Legacy batch IDs must NEVER
        # revert to the bare ID, even when withdrawal leaves one member.
        if counts[release] == 1 and re.fullmatch(r"BL-[0-9a-f]{32}", release):
            refs[e["runId"]] = release
        else:
            identity = json_text([release, e["runId"], e["at"], e["key"]])
            refs[e["runId"]] = "AR-" + sha256(identity.encode("utf-8")).hexdigest()
    return refs


def scene_matches(context, c, g):
    return context == "auto" or (g is not None and (
        (context == "none" and g == 0) or (context == "high" and g == 1)
        or (context == "quarter" and g * 4 == c) or (context == "solo" and g == c)))


def scene_topology_valid(profile):
    """Check a frozen deployment for selection only. Never repair or re-key historical evidence."""
    def count(field):
        return int(normalize_number(profile.get(field), integer=True, minimum=1) or 0)

    cards = count("cards")
    if not cards or profile.get("deploy") not in ("PD混部", "PD分离"):
        return False
    if profile["deploy"] == "PD混部":
        return True
    p, d, pc, dc = map(count, ("p", "d", "pcards", "dcards"))
    return (all((p, d, pc, dc)) and pc + dc == cards and pc % p == 0 and dc % d == 0)


def scene_samples(state):
    """Index public default series as in scene_rules.js scope(), before latency gates."""
    from dual_path_projection import number, reported

    refs = scene_references(state)
    runs = {r["id"]: r for r in state["results"]}
    points, groups = {}, defaultdict(lambda: defaultdict(list))
    for entry in state.get(governance.FIELD, {}).get("active", []):
        if entry["kind"] != "fixed":
            continue
        run = runs[entry["runId"]]
        _, work, env, path = json.loads(entry["key"])
        load = tuple(work[2:5])
        if work[1] != "完整PD" or load not in SCENE_LOADS.values():
            continue
        try:
            suite, row = governance.run_config(state, run)
        except governance.KeyErrorDetail:
            continue
        profile = suite["profile"]
        if not scene_topology_valid(profile):
            continue
        resource = (tuple(env), path, str(profile.get("product_combination") or "").strip(),
                    str(profile.get("parallel") or "").strip())
        n, c, rate = int(work[5]), int(work[6]), Decimal(work[7])
        sample = (Fraction(n, c), rate)
        raw_g = number(row.get("prefix_num"), "prefix_num")
        report = reported(run.get("raw") or {}, "prefix_num")
        if report["status"] not in ("unknown", "known") or (
                report["status"] == "known" and report["value"] != raw_g):
            raw_g = None
        g = int(raw_g) if raw_g is not None else None
        ref = refs[entry["runId"]]
        points[ref] = (run, row, load, resource, sample, c, g)
        for context in ("auto", "none", "high", "quarter", "solo"):
            if scene_matches(context, c, g):
                groups[(resource, load, context)][sample].append(c)

    # Most distinct measured levels, then rows, larger N/C, lower request rate.
    def rank(item):
        (ratio, rate), levels = item
        return len(set(levels)), len(levels), ratio, -rate

    return points, {key: max(series.items(), key=rank)[0] for key, series in groups.items()}


def snapshot(revision, workspace, admin, publisher=False):
    if admin:
        return {"revision": revision, "workspace": workspace}
    if publisher:
        state = dict(workspace)
    else:
        state = {key: workspace[key] for key in ("version", "seq", "suites", "results")}
        state.update(imports=workspace.get("imports", []), baselineReleases=workspace.get("baselineReleases", []),
                     draft=None, audit=[], trash=[])
        if "workloadCatalog" in workspace:
            state["workloadCatalog"] = workspace["workloadCatalog"]
        if PRESSURE_CATALOG in workspace:
            state[PRESSURE_CATALOG] = workspace[PRESSURE_CATALOG]
        if "configCatalogBindings" in workspace:
            active = {suite["id"] for suite in state["suites"]}
            state["configCatalogBindings"] = {key: value for key, value in workspace["configCatalogBindings"].items()
                                              if key in active}
    state["configCatalog"] = project_catalog(workspace)
    if governance.FIELD in workspace and not publisher:
        state[governance.FIELD] = governance.public_projection(workspace[governance.FIELD])
    return {"revision": revision, "workspace": state, "lockedSuites": locked_suite_ids(workspace),
            "sceneRefs": scene_references(workspace)}


def changed_fields(old, new):
    return {key for key in old.keys() | new.keys() if old.get(key) != new.get(key)}


def usable_suite_name(suite):
    name = suite.get("name")
    return (isinstance(name, str) and name == name.strip() and 0 < len(name) <= 120
            and not any(ord(char) < 32 or ord(char) == 127 for char in name))


def compatible_frozen(suite):
    """Apply the browser's schema-6 compatibility defaults to a frozen copy."""
    profile, rows = dict(suite["profile"]), [dict(row) for row in suite["rows"]]
    if profile.get("product_combination") is None:
        profile["product_combination"] = ""
    if profile.get("mode") == "fixed":
        for row in rows:
            for metric in ("ttft", "tpot"):
                if row.get("sloSource"):
                    continue
                value = row.get("ref_" + metric)
                if row.get(metric) is None and value not in (None, ""):
                    try:
                        if math.isfinite(float(value)):
                            row[metric] = value
                    except (ValueError, TypeError):
                        pass
    return {**suite, "profile": profile, "rows": rows}


def javascript_json(value):
    """Serialize canonical105 with key metadata scoped to this one call."""
    return _javascript_json(value, {})


def _javascript_json(value, keys):
    # Equivalent to json_text for scalar JSON values, without constructing an
    # encoder per field. Leave all number formatting and validation below.
    if type(value) is str:
        return json.encoder.encode_basestring(value)
    if value is None:
        return "null"
    if type(value) is bool:
        return "true" if value else "false"
    if isinstance(value, dict):
        # Rows in the same suite repeat the same fields. Keep JavaScript's
        # integer-index ordering and UTF-16 ordering for all other keys.
        fields = []
        for key, item in value.items():
            entry = keys.get(key)
            if entry is None:
                if re.fullmatch(r"0|[1-9][0-9]{0,9}", key) and int(key) < 4294967295:
                    order = (0, int(key))
                else:
                    order = (1, key.encode("utf-16-be", "surrogatepass"))
                entry = order, json.encoder.encode_basestring(key) + ":"
                if len(keys) < 256:
                    keys[key] = entry
            fields.append((entry, item))
        fields.sort(key=lambda pair: pair[0][0])
        return "{" + ",".join(entry[1] + _javascript_json(item, keys)
                              for entry, item in fields) + "}"
    if isinstance(value, list):
        return "[" + ",".join(_javascript_json(item, keys) for item in value) + "]"
    if type(value) is int and abs(value) <= 9007199254740991:
        return str(value)
    if type(value) in (int, float):
        number = float(value)
        if not math.isfinite(number):
            raise InvalidWorkspace("冻结配置包含无效数值")
        if number == 0:
            return "0"
        decimal = Decimal(repr(number)).normalize()
        if 1e-6 <= abs(number) < 1e21:
            return format(decimal, "f")
        significand, exponent = format(decimal, "e").split("e")
        return f"{significand}e{int(exponent):+d}"
    return json_text(value)


def config_fingerprint(suite):
    fields = ("id", "version", "route", "standard", "standardVersion", "profile", "rows")
    canonical = javascript_json([suite.get(field) for field in fields])
    hashed = 2166136261
    for code in map(ord, canonical):
        if code >= 0x10000:
            code = 0xD800 + ((code - 0x10000) >> 10)
        hashed = ((hashed ^ code) * 16777619) & 0xFFFFFFFF
    return f"CFG-{hashed:08x}"

def check_editor_suites(before, after):
    old, new = records(before, "suites"), records(after, "suites")
    if old.keys() - new.keys():
        raise ForbiddenChange("删除测试套需要本机管理入口")
    locked = set(locked_suite_ids(before))
    metadata = {"remark", "remarkUpdatedAt", "exported", "exportedAt"}
    configuration = {"name", "version", "profile", "rows", "standard", "standardVersion",
                     "revisions", "validation", "updatedAt"}
    for suite_id, suite in new.items():
        previous = old.get(suite_id)
        if previous == suite:
            continue
        diff = changed_fields(previous, suite) if previous else set(suite)
        if not previous or "name" in diff:
            if not usable_suite_name(suite) or any(
                    peer_id != suite_id and peer.get("name") == suite["name"]
                    for peer_id, peer in new.items()):
                raise InvalidWorkspace("测试套名称无效或重复")
        if "remark" in diff and (not isinstance(suite.get("remark"), str) or len(suite["remark"]) > 500):
            raise InvalidWorkspace("备注须为 500 字以内的文本")
        if previous is None:
            if suite.get("version") != "1.0" or suite.get("reconstructed") or not suite["rows"]:
                raise InvalidWorkspace("新测试套需要初始版本与冻结用例")
            continue
        if diff - (metadata | configuration):
            raise ForbiddenChange("测试套身份和来源不可改写")
        if diff <= metadata:
            continue
        if suite_id in locked:
            raise ForbiddenChange("测试套已锁定，请复制为新套")
        version = re.fullmatch(r"(\d+)\.(\d+)", str(previous.get("version", "1.0")))
        revisions = suite.get("revisions")
        history = previous.get("revisions", [])
        if (not version or suite.get("version") != f"{version[1]}.{int(version[2]) + 1}"
                or not isinstance(revisions, list) or len(revisions) != len(history) + 1
                or revisions[:-1] != history or not isinstance(revisions[-1], dict)
                or revisions[-1].get("fromVersion") != previous.get("version")
                or revisions[-1].get("toVersion") != suite.get("version")
                or not revisions[-1].get("reason") or not suite["rows"]):
            raise InvalidWorkspace("修订需要连续配置版本、修改原因和原始配置快照")
        saved = revisions[-1].get("snapshot")
        keys = ("id", "group", "route", "version", "profile", "rows")
        if not isinstance(saved, dict) or not any(
                all(saved.get(key) == candidate.get(key) for key in keys)
                for candidate in (previous, compatible_frozen(previous))):
            raise InvalidWorkspace("修订快照与上一版本不一致")


# Normalized import headers. Browser parity is checked against METRICS8 and
# the template aliases in qa/test_report_aliases.py. Never scan historical rows
# during startup, restore, note edits or baseline governance.
REPORT_ALIASES = {
    "scene": "场景",
    "product_combination": "产品组合 产品形态",
    "name": "runtime_name case_name 用例名称 测试用例 运行名称",
    "case_id": "caseid case 评价点 标准评价点",
    "run_id": "runid 独立执行id",
    "source_key": "sourcekey 来源键",
    "suite_id": "test_suite_id testsuiteid 测试套id",
    "profile_route": "route 测试路径 path",
    "model": "model_name 模型 模型名称",
    "device": "设备 设备型号",
    "version": "engine_version 引擎版本 版本",
    "quant": "quantization 数据格式 量化",
    "actual_input": "actual_input_avg ais_input_tokens_avg input_len 平均输入 实测平均输入 平均输入(token)",
    "actual_output": "actual_output_avg ais_output_tokens_avg output_len 平均输出 实测平均输出 平均输出(token)",
    "total_req": "ais_total_requests 总请求数 总请求数(个)",
    "max_concurrency": "ais_max_concurrency 最大并发数 最大并发 最大并发数(个)",
    "system_concurrency": "concurrency ais_concurrency 系统并发数 系统并发数(个)",
    "request_rate": "request-rate 请求速率 请求速率(req/s) request_rate(req/s) request-rate(req/s) 请求频率 请求频率(req/s)",
    "ttft_avg": "ttftavg ais_ttft_avg ttft_avg_ms ttft平均(ms) ttft均值(ms) ttft平均",
    "ttft_p90": "ttftp90 ais_ttft_p90 ttft_p90_ms ttftp90(ms)",
    "tpot_avg": "tpotavg ais_tpot_avg tpot_avg_ms tpot平均(ms) tpot均值(ms) tpot平均",
    "tpot_p90": "tpotp90 ais_tpot_p90 tpot_p90_ms tpotp90(ms)",
    "input_tps": "input_token_throughput ais_input_token_throughput 输入吞吐(tps) 输入吞吐",
    "output_tps": "output_token_throughput ais_output_token_throughput 输出吞吐(tps) 输出吞吐",
    "total_tps": "total_token_throughput ais_total_token_throughput e2e吞吐(tps) e2e吞吐",
    "qps": "ais_request_throughput request_throughput qps(req/s)",
    "e2e": "e2e_time benchmark_duration_s e2e时间(s) e2e时间",
    "success_rate": "成功率 请求成功率(%) 请求成功率 成功率(0~1) 请求成功率(0~1)",
    "joint_slo_rate": "联合slo达标率 联合slo达标率(%) 联合slo达标率(0~1)",
    "actual_cache_rate": "实际缓存复用率 实际缓存复用率(%) 实际复用率(0~1) 实际缓存复用率(0~1)",
    "input_token_throughput_avg": "单请求平均输入吞吐(tps) 单请求平均输入吞吐 ais_input_token_throughput_avg",
    "output_token_throughput_avg": "单请求平均输出吞吐(tps) 单请求平均输出吞吐 ais_output_token_throughput_avg outputtokenthroughputavg outputtokenthroughput/average",
    "prefill_token_throughput": "prefill阶段token吞吐率(tps) prefill阶段token吞吐率 ais_prefill_token_throughput prefilltokenthroughput prefilltokenthroughput(tps)",
    "input_tps_per_card": "单卡输入吞吐(tps/card) 单卡输入吞吐 单卡输入吞吐(tps) per_card_input_tps input_token_throughput_per_card",
    "output_tps_per_card": "单卡输出吞吐(tps/card) 单卡输出吞吐 单卡输出吞吐(tps) per_card_output_tps output_token_throughput_per_card",
    "e2e_tps_per_card": "单卡e2e吞吐(tps/card) 单卡e2e吞吐 单卡e2e吞吐(tps) per_card_e2e_tps total_token_throughput_per_card",
    "prefix_num": "前缀数量 公共前缀数量 前缀数量(组) 公共前缀数量(组)",
    "actual_prefix_ratio": "实测公共前缀比例 实测公共前缀比例(0-1)",
}
REPORT_HEADERS = {h: key for key, names in REPORT_ALIASES.items() for h in [key, *names.split()]}
REPORT_IDENTIFIERS = {"name", "case_id", "suite_id", "profile_route", "run_id", "source_key",
                      "model", "device", "version", "quant", "scene", "product_combination"}


def check_report_columns(raw):
    if not isinstance(raw, dict):
        return
    seen = {}
    for header, value in raw.items():
        if value is None or not str(value).strip():
            continue
        name = "".join(header.split()).replace("（", "(").replace("）", ")").lower()
        key = REPORT_HEADERS.get(name)
        if key is None:
            continue
        text = str(value).strip()
        if key in REPORT_IDENTIFIERS:
            normalized = ({"昇腾": "ASCEND_NATIVE", "MA": "MA_SERVICE"}.get(text, text)
                          if key == "profile_route" else text)
        elif text.lower() in {"—", "-", "/", "\\", "null", "nan", "未知", "未采集", "待绑定"}:
            continue
        elif text.lower() in {"不适用", "n/a", "na", "纯p不涉及", "纯d不涉及"}:
            normalized = "不适用"
        else:
            percent = text.endswith("%") or (key in {"success_rate", "joint_slo_rate", "actual_cache_rate"}
                                             and name.endswith("(%)"))
            number = text.removesuffix("%").replace(",", "")
            try:
                normalized = float(number) / (100 if percent else 1)
            except (ValueError, OverflowError):
                normalized = text
        prior, column = seen.setdefault(key, (normalized, header))
        if prior != normalized:
            raise InvalidWorkspace(f"结果报告同义列冲突（{column}、{header}），请核对原报告")


def check_new_reports(previous, submitted):
    existing = records(previous, "results")
    suites = records(submitted, "suites")
    by_name = {}
    # A restored historical run may predate alias validation.
    archived = {}
    for entry in previous.get("trash", []):
        payload = entry.get("payload") or {}
        for run in [payload.get("run"), *(payload.get("runs") or [])]:
            if isinstance(run, dict):
                archived[run.get("id")] = run
    for run in submitted["results"]:
        original = existing.get(run["id"]) or archived.get(run["id"])
        if original is not None and original.get("raw") == run.get("raw"):
            continue
        raw = run.get("raw")
        check_report_columns(raw)
        suite = suites.get(run.get("suiteId"))
        if not suite or not isinstance(raw, dict) or not raw:
            continue
        if suite["id"] not in by_name:
            by_name[suite["id"]] = {r.get("name"): r for r in suite["rows"]}
        row = by_name[suite["id"]].get(run.get("name"), {})
        conflicts = governance.frozen_report_conflicts(
            suite["profile"], row, raw, run.get("publicationKind"))
        if conflicts:
            raise InvalidWorkspace("回填与冻结不符：" + "、".join(conflicts))


def check_editor_imports(before, after):
    suites = records(after, "suites")
    old_suites = records(before, "suites")
    old, new = records(before, "results"), records(after, "results")
    old_batches, batches = records(before, "imports"), records(after, "imports")
    if old.keys() - new.keys() or any(batches.get(key) != value for key, value in old_batches.items()):
        raise ForbiddenChange("已有 Run 和导入批次由本机入口治理")
    additions = {}
    frozen = {}
    known_identities = {run["identity"] for run in old.values() if isinstance(run.get("identity"), str)}
    for run_id, run in new.items():
        previous = old.get(run_id)
        if previous is not None:
            allowed = {"processSavedAt"} if previous.get("publicationKind") == "process" and not previous.get("published") else set()
            if changed_fields(previous, run) - allowed:
                raise ForbiddenChange("公网只可新增结果，发布状态由本机管理员维护")
            continue
        suite = suites[run["suiteId"]]
        prior_suite = old_suites.get(suite["id"])
        if suite["id"] not in frozen:
            frozen[suite["id"]] = (
                {config_fingerprint(suite), config_fingerprint(compatible_frozen(suite))},
                {(row.get("name"), row.get("case_id")) for row in suite["rows"]},
            )
        fingerprints, run_cases = frozen[suite["id"]]
        from baseline_governance import result_download
        if result_download(run.get("raw")):
            raise InvalidWorkspace("结果导出表仅供查阅，请使用现场回填文件")
        identity = run.get("identity")
        kind = run.get("publicationKind")
        allowed_kinds = {"fixed"} if suite["profile"].get("mode") == "fixed" else {"process", "existing"}
        if (run.get("published") is not False or run.get("valid") is not True or kind not in allowed_kinds
                or any(run.get(key) for key in ("publishedAt", "releaseId", "publicationDeleted",
                                                "finalBaseline", "previousPublication", "processPublicationHistory"))):
            raise ForbiddenChange("导入结果不能在公网建立正式发布")
        if (prior_suite is None or prior_suite.get("version") != suite.get("version")
                or run.get("configVersion") != suite.get("version")
                or run.get("configFingerprint") not in fingerprints
                or (run.get("name"), run.get("caseId")) not in run_cases):
            raise InvalidWorkspace("Run 对应的冻结配置版本或运行用例不匹配")
        if not isinstance(identity, str) or not identity or identity in known_identities:
            raise InvalidWorkspace("导入存在重复或无效 Run 标识")
        known_identities.add(identity)
        batch = batches.get(run.get("importId"))
        if not batch or batch["id"] in old_batches or batch.get("suiteId") != suite["id"]:
            raise InvalidWorkspace("新增 Run 需要匹配的导入批次")
        additions.setdefault(batch["id"], []).append(run)
    for key in batches.keys() - old_batches.keys():
        rows = additions.get(key, [])
        batch = batches[key]
        if not rows and batch.get("accepted") == 0 and batch.get("suiteId") in old_suites:
            issues = batch.get("issues")
            checks = batch.get("prefixVerifications")
            if isinstance(checks, list) and checks and all(
                isinstance(check, dict) and isinstance(check.get("raw"), dict)
                and check.get("identity") in known_identities
                and check.get("version") == suites[batch["suiteId"]].get("version")
                for check in checks
            ):
                continue
            if isinstance(issues, list) and any(
                isinstance(issue, dict) and isinstance(issue.get("prefixConflict"), dict)
                and isinstance(issue.get("raw"), dict) and issue.get("valid") is False
                for issue in issues
            ):
                continue
        if (not rows or batch.get("accepted") != len(rows)
                or len({run["configFingerprint"] for run in rows}) != 1):
            raise InvalidWorkspace("导入批次与有效 Run 数量或配置不一致")


class WorkspaceStore:
    def __init__(self, path):
        self.path = Path(path)
        self._command = ContextVar("workspace_command", default=None)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with closing(self.connect()) as connection, connection:
            connection.executescript("""
                CREATE TABLE IF NOT EXISTS workspace_meta (
                    singleton INTEGER PRIMARY KEY CHECK (singleton=1),
                    revision INTEGER NOT NULL,
                    payload TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS test_suites (
                    id TEXT PRIMARY KEY, position INTEGER NOT NULL, payload TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS runs (
                    id TEXT PRIMARY KEY, suite_id TEXT NOT NULL REFERENCES test_suites(id),
                    position INTEGER NOT NULL, payload TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS runs_suite ON runs(suite_id);
                CREATE TABLE IF NOT EXISTS import_batches (
                    id TEXT PRIMARY KEY, position INTEGER NOT NULL, payload TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS baseline_active (
                    business_key TEXT PRIMARY KEY NOT NULL,
                    run_id TEXT NOT NULL UNIQUE,
                    position INTEGER NOT NULL,
                    payload TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS scene_advice_versions (
                    revision INTEGER PRIMARY KEY,
                    version_id TEXT NOT NULL UNIQUE,
                    entries TEXT NOT NULL,
                    published_at TEXT NOT NULL,
                    actor TEXT NOT NULL,
                    restored_from INTEGER
                );
                CREATE TABLE IF NOT EXISTS scene_limit_versions (
                    revision INTEGER PRIMARY KEY,
                    limits TEXT NOT NULL,
                    published_at TEXT NOT NULL,
                    actor TEXT NOT NULL,
                    restored_from INTEGER,
                    version_id TEXT NOT NULL
                );
            """)
            # An older backup may reuse revision numbers. Persist an identity for
            # each publication, including rows from the original five-column table.
            connection.execute("BEGIN IMMEDIATE")
            if "version_id" not in {row[1] for row in connection.execute("PRAGMA table_info(scene_limit_versions)")}:
                connection.execute("ALTER TABLE scene_limit_versions ADD COLUMN version_id TEXT NOT NULL DEFAULT ''")
                existing = connection.execute("SELECT revision FROM scene_limit_versions").fetchall()
                connection.executemany("UPDATE scene_limit_versions SET version_id=? WHERE revision=?",
                                       ((uuid4().hex, rev) for rev, in existing))
            connection.execute("CREATE UNIQUE INDEX IF NOT EXISTS scene_limit_version_id "
                               "ON scene_limit_versions(version_id)")
            meta = {key: value for key, value in empty_workspace().items()
                    if key not in {"suites", "results", "imports"}}
            if not connection.execute("SELECT 1 FROM workspace_meta WHERE singleton=1").fetchone():
                connection.execute("INSERT INTO workspace_meta VALUES (1, 0, ?)", (json_text(meta),))

    @contextmanager
    def named_command(self):
        """Keep the validated command, schema-6 mutation and receipt in one transaction."""
        with closing(self.connect()) as connection, connection:
            connection.execute("BEGIN IMMEDIATE")
            connection.create_function("lab_team_command", 0, lambda: 1)
            token = self._command.set(connection)
            try:
                yield connection
            finally:
                self._command.reset(token)

    @contextmanager
    def _transaction(self, writing=True):
        connection = self._command.get()
        if connection is not None:
            yield connection
            return
        with closing(self.connect()) as connection, connection:
            connection.execute("BEGIN IMMEDIATE" if writing else "BEGIN")
            if writing and connection.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name='work_identity'"
            ).fetchone():
                raise ForbiddenChange("工作区已启用个人账号，原保存入口只读")
            yield connection

    def connect(self):
        connection = sqlite3.connect(self.path, timeout=8)
        connection.execute("PRAGMA foreign_keys=ON")
        return connection

    @staticmethod
    def read(connection, *, suite_digests=None):
        revision, payload = connection.execute(
            "SELECT revision,payload FROM workspace_meta WHERE singleton=1").fetchone()
        state = json.loads(payload)
        for key, table in TABLES:
            rows = connection.execute(f"SELECT payload FROM {table} ORDER BY position")
            if key == "suites" and suite_digests is not None:
                # Bind each digest to its exact request-owned object, not an ID
                # or version which could survive a restore with changed content.
                state[key] = []
                for (payload,) in rows:
                    suite = json.loads(payload)
                    state[key].append(suite)
                    raw = payload.encode("utf8") if isinstance(payload, str) else payload
                    suite_digests[id(suite)] = sha256(raw).digest()
            else:
                state[key] = [json.loads(row[0]) for row in rows]
        if governance.FIELD in state:
            state[governance.FIELD]["active"] = [json.loads(row[0]) for row in connection.execute(
                "SELECT payload FROM baseline_active ORDER BY position")]
        return revision, state

    def get(self, admin=False, *, publisher=False, comparison=False):
        with closing(self.connect()) as connection, connection:
            connection.execute("BEGIN")
            revision, state = self.read(connection)
            result = snapshot(revision, state, admin, publisher)
            if comparison:
                from dual_path_projection import projection
                result["dualPath"] = projection(state, config_fingerprint)
            return result

    @staticmethod
    def write(connection, revision, state, previous):
        # Compare the actual JSON text in SQLite. Python's structural equality
        # conflates true, 1 and 1.0 and ignores member order. Only changed rows
        # reach the INSERT/UPDATE triggers, even on restore and reorder.
        def delta(table, rows, old_rows):
            baseline = table == "baseline_active"
            identity = "key" if baseline else "id"
            pk = "business_key" if baseline else "id"
            relation = {"runs": "suite_id", "baseline_active": "run_id"}.get(table)
            related = "runId" if baseline else "suiteId"
            columns = [pk, "position", "payload"] + ([relation] if relation else [])
            names = ",".join(columns)
            args = ",".join(f"?{i}" for i in range(1, len(columns) + 1))
            updates = ",".join(f"{name}=excluded.{name}" for name in columns[1:])

            def values():
                for pos, row in enumerate(rows):
                    if pos < len(old_rows) and row is old_rows[pos]:
                        continue
                    yield (row[identity], pos, json_text(row), *([row[related]] if relation else []))

            connection.executemany(f"""
                INSERT INTO {table} ({names})
                SELECT {args} WHERE NOT EXISTS (
                    SELECT 1 FROM {table} WHERE ({names})=({args})
                )
                ON CONFLICT({pk}) DO UPDATE SET {updates}
            """, values())

        # Keep parents until any surviving children have been reparented.
        for key, table in TABLES:
            delta(table, state.get(key, []), previous.get(key, []))
        for key, table in (("results", "runs"), ("suites", "test_suites"), ("imports", "import_batches")):
            removed = records(previous, key).keys() - records(state, key).keys()
            connection.executemany(f"DELETE FROM {table} WHERE id=?", ((record_id,) for record_id in removed))
        metadata = {key: value for key, value in state.items() if key not in {"suites", "results", "imports"}}
        if governance.FIELD in state:
            baseline = state[governance.FIELD]
            metadata[governance.FIELD] = {key: value for key, value in baseline.items() if key != "active"}
            entries = baseline["active"]
            owners = {entry["key"]: entry["runId"] for entry in entries}
            if len(owners) != len(entries):
                raise WorkspaceConflict("同一核心配置或 Run 已有活动代表")
            # Release changed keys first so valid run swaps do not transiently
            # collide with the UNIQUE constraint on run_id.
            retired = [(key,) for key, rid in connection.execute("SELECT business_key,run_id FROM baseline_active")
                       if owners.get(key) != rid]
            connection.executemany("DELETE FROM baseline_active WHERE business_key=?", retired)
            try:
                delta("baseline_active", entries, [])
            except sqlite3.IntegrityError as error:
                raise WorkspaceConflict("同一核心配置或 Run 已有活动代表") from error
        connection.execute("UPDATE workspace_meta SET revision=?,payload=? WHERE singleton=1",
                           (revision, json_text(metadata)))

    def save(self, expected, submitted, admin=False, seed=False, *, publisher=False, restore=False,
             bindings=None, actor=None, before_restore=None, _command_snapshot=None):
        if type(expected) is not int or expected < 0:
            raise InvalidWorkspace("工作区修订号无效")
        if restore and not admin:
            raise ForbiddenChange("工作区恢复仅限管理员入口")
        if not isinstance(submitted, dict):
            raise InvalidWorkspace("工作区格式无效")
        proposed = {} if bindings is None else bindings
        with self._transaction() as connection:
            if _command_snapshot is None:
                revision, previous = self.read(connection)
            else:
                # Only the caller that still owns this BEGIN IMMEDIATE may
                # reuse its private pre-mutation read. Never trust a client copy.
                owner, previous = _command_snapshot
                if owner is not connection or owner is not self._command.get() or not owner.in_transaction:
                    raise ForbiddenChange("命令与当前事务不匹配")
                revision, = connection.execute("SELECT revision FROM workspace_meta WHERE singleton=1").fetchone()
                if revision != expected:
                    raise WorkspaceConflict("工作区已更新，请刷新后重试")
            current = snapshot(revision, previous, admin, publisher)["workspace"]
            protected = {"configCatalog", "configCatalogBindings", governance.FIELD}
            if seed or restore:
                identical = submitted == current and not proposed
            else:
                same_payload = all(submitted.get(k) == current.get(k) for k in (submitted.keys() | current.keys()) - protected)
                same_protected = all(k in current and submitted[k] == current[k] for k in protected & submitted.keys())
                versions = {suite["id"]: str(suite.get("version")) for suite in previous["suites"]}
                same_bindings = isinstance(proposed, dict) and all(
                    key in versions and previous.get("configCatalogBindings", {}).get(key, {}).get(versions[key]) == value
                    for key, value in proposed.items())
                identical = same_payload and same_protected and same_bindings
            if identical:
                return snapshot(revision, previous, admin, publisher)
            if expected != revision or (seed and revision != 0):
                raise WorkspaceConflict("工作区已更新，请刷新后重试")
            if not (seed or restore):
                for key in protected:
                    if key in submitted and (key not in current or submitted[key] != current[key]):
                        raise ForbiddenChange("配置目录和历史配置来源仅可通过授权操作更新")
                submitted = {key: value for key, value in submitted.items()
                             if key not in protected}
            # Never erase pressure revisions on saves from older clients.
            if not (seed or restore) and PRESSURE_CATALOG not in submitted and PRESSURE_CATALOG in previous:
                submitted[PRESSURE_CATALOG] = previous[PRESSURE_CATALOG]
            validate_workspace(submitted)
            if not seed:
                guard_workload_directory(previous, submitted, admin, restore)
            if not (seed or restore):
                check_new_reports(previous, submitted)
                guard_dynamic_change(previous, submitted, admin)
                guard_pressure_change(previous, submitted, admin)
                before = records(previous, "suites")
                restored = {e["payload"]["suite"]["id"]: e["payload"]["suite"]
                            for e in previous.get("trash", []) if admin and e.get("type") == "suite"
                            and not e.get("restoredAt") and e.get("payload", {}).get("suite")}
                directory = submitted.get("workloadCatalog", {})
                unavailable = set(directory.get("disabled", []))
                index = workload_case_index(directory)
                for suite in submitted["suites"]:
                    prior = before.get(suite["id"])
                    if (not prior and admin and self._command.get() is not None and suite.get("reconstructed")):
                        # Built only from verified package evidence, with unknown execution controls.
                        continue
                    if not prior and restored.get(suite["id"]) == suite:
                        continue
                    if prior and all(suite.get(k) == prior.get(k) for k in ("profile","rows","route","standard","version")):
                        continue
                    check_workload_availability(suite, submitted, previous, before, index, unavailable)
                    if any(k in (suite.get("profile") or {}) for k in ("pendingPlan", "editedFields")):
                        raise InvalidWorkspace("运行计划尚未确认，请刷新工作台后核对草稿")
                    if (suite.get("standard") == "Unified" or any(r.get("sloSource") or r.get("maxSequence")
                            or r.get("case_id") in MAX_CASES for r in suite["rows"])):
                        check_frozen_design(suite, submitted, before)
            elif not admin and PRESSURE_CATALOG in submitted:
                raise ForbiddenChange("默认压力仅可从管理员入口导入")
            if admin or publisher:
                state = dict(submitted)
            else:
                if submitted.get("prefixConfEvidence") != current.get("prefixConfEvidence"):
                    raise ForbiddenChange("历史 CONF 证据仅可从本机管理入口登记")
                if submitted.get("workloadCatalog") != current.get("workloadCatalog"):
                    raise ForbiddenChange("基础负载库仅可从本机管理入口修改")
                if (submitted["seq"] < previous["seq"]
                        or submitted.get("baselineReleases", []) != current["baselineReleases"]
                        or submitted.get("trash") or submitted.get("audit")):
                    raise ForbiddenChange("治理记录和发布状态仅可从本机管理入口更改")
                check_editor_suites(previous, submitted)
                check_editor_imports(previous, submitted)
                state = {**previous, **{key: submitted[key] for key in ("seq", "suites", "results")},
                         "imports": submitted.get("imports", [])}
                updated = [key for key in ("suites", "results", "imports") if state[key] != previous[key]]
                if updated and self._command.get() is None:
                    event = {"id": f"SHARED-{uuid4().hex}", "at": datetime.now(timezone.utc).isoformat(),
                             "actor": "单人共享入口", "action": "共享工作区保存", "ids": updated, "reason": ""}
                    state["audit"] = [*previous.get("audit", []), event]
            if not (seed or restore):
                bindings = merge_bindings(previous, state, proposed)
                if bindings or "configCatalogBindings" in previous:
                    state["configCatalogBindings"] = bindings
                if "configCatalog" in previous:
                    state["configCatalog"] = previous["configCatalog"]
                if "configCatalogBindings" in state:
                    validate_saved_bindings(state)
            state["imports"] = state.get("imports", [])
            if restore or (seed and governance.FIELD in state):
                governance.prepare_restore(previous, state, actor=actor)
                if restore and state == previous:
                    return snapshot(revision, previous, admin, publisher)
            elif not seed:
                try:
                    governance.guard_save(previous, state, admin=admin)
                except governance.BaselineForbidden as error:
                    raise ForbiddenChange(str(error)) from error
                if governance.FIELD in previous:
                    state[governance.FIELD] = deepcopy(previous[governance.FIELD])
                    governance.reconcile(state)
            # Preserve evidence if an operator removes the last suite or recovery record.
            if not seed:
                history = set(previous.get("workloadUsageHistory", []))
                if restore:
                    history.update(state.get("workloadUsageHistory", []))
                prior_catalog = previous.get("workloadCatalog", {})
                if prior_catalog.get("definitions"):
                    history.update(lost_workloads(previous, state, workload_case_index(prior_catalog)))
                if history:
                    if history.intersection(state.get("workloadCatalog", {}).get("deletedIds", [])):
                        raise InvalidWorkspace("历史负载使用记录与删除状态冲突")
                    state["workloadUsageHistory"] = sorted(history)
                else:
                    state.pop("workloadUsageHistory", None)
            if actor and not restore and state.get("audit") != previous.get("audit"):
                existing = {event["id"]: event for event in previous.get("audit", [])
                            if isinstance(event, dict) and isinstance(event.get("id"), str)}
                for event in state.get("audit", []):
                    if isinstance(event, dict) and isinstance(event.get("id"), str):
                        original = existing.get(event["id"])
                        event["actor"] = original.get("actor", actor) if original else actor
            if restore and before_restore:
                before_restore(revision, previous)
            self.write(connection, revision + 1, state, previous)
            return snapshot(revision + 1, state, admin, publisher)

    def baseline(self, request, *, admin=False, publisher=False, actor=None):
        if not (admin or publisher):
            raise ForbiddenChange("基线操作仅限本机授权入口")
        action = request.get("action")
        if action not in ("preview", "commit"):
            raise InvalidWorkspace("基线操作类型无效")
        actor = actor or ("本机管理员" if admin else "本机发布端")
        try:
            with self._transaction(action == "commit") as connection:
                revision, previous = self.read(connection)
                if action == "preview":
                    return {"revision": revision, **governance.plan(previous, request, admin=admin)}
                receipt = governance.prior_receipt(previous, request, actor)
                if receipt:
                    return {**snapshot(revision, previous, admin, publisher), "receipt": receipt}
                if type(request.get("revision")) is not int or request["revision"] != revision:
                    raise WorkspaceConflict("工作区已更新，请重新预览基线")
                state = deepcopy(previous)
                receipt = governance.execute(state, request, admin=admin, actor=actor)
                self.write(connection, revision + 1, state, previous)
                return {**snapshot(revision + 1, state, admin, publisher), "receipt": receipt}
        except governance.BaselineConflict as error:
            raise WorkspaceConflict(str(error)) from error
        except governance.BaselineForbidden as error:
            raise ForbiddenChange(str(error)) from error

    @staticmethod
    def _scene_limits(connection, history):
        # Revision zero is the original preset. A rollback appends a new revision.
        query = ("SELECT revision, limits, published_at, actor, restored_from, version_id "
                 "FROM scene_limit_versions ORDER BY revision DESC")
        rows = connection.execute(query if history else query + " LIMIT 1")
        versions = [{"revision": rev, "versionId": version_id, "limits": json.loads(limits), "publishedAt": at,
                     "actor": actor, "restoredFrom": source}
                    for rev, limits, at, actor, source, version_id in rows]
        versions.append({"revision": 0, "versionId": "default", "limits": SCENE_DEFAULTS.copy(), "publishedAt": None})
        current = {key: versions[0][key] for key in ("revision", "versionId", "limits", "publishedAt")}
        if history:
            current["history"] = versions
        return current

    def scene_limits(self, *, history=False):
        with closing(self.connect()) as connection:
            return self._scene_limits(connection, history)

    def publish_scene_limits(self, request, *, actor=None):
        expected = request.get("revision")
        if type(expected) is not int or expected < 0:
            raise InvalidWorkspace("选型门限版本无效")
        with self._transaction() as connection:
            current = self._scene_limits(connection, False)
            if expected != current["revision"] or request.get("versionId") != current["versionId"]:
                raise WorkspaceConflict("公网门限已更新")
            source = None
            if "restoreFrom" in request:
                if not request.get("restoreVersionId"):
                    raise WorkspaceConflict("请重新核对门限历史版本")
                if set(request) != {"revision", "versionId", "restoreFrom", "restoreVersionId"}:
                    raise InvalidWorkspace("选型门限请求无效")
                source = request["restoreFrom"]
                if type(source) is not int or not 0 <= source < expected:
                    raise InvalidWorkspace("门限历史版本无效")
                if source == 0:
                    limits, source_id = SCENE_DEFAULTS, "default"
                else:
                    row = connection.execute("SELECT limits, version_id FROM scene_limit_versions WHERE revision=?",
                                             (source,)).fetchone()
                    if not row:
                        raise WorkspaceConflict("门限历史已更新")
                    limits, source_id = json.loads(row[0]), row[1]
                if request["restoreVersionId"] != source_id:
                    raise WorkspaceConflict("门限历史已更新")
            elif set(request) == {"revision", "versionId", "limits"}:
                limits = request["limits"]
            else:
                raise InvalidWorkspace("选型门限请求无效")
            limits = validated_scene_limits(limits)
            if limits != current["limits"]:
                connection.execute("INSERT INTO scene_limit_versions "
                                   "(revision, limits, published_at, actor, restored_from, version_id) "
                                   "VALUES (?, ?, ?, ?, ?, ?)",
                                   (expected + 1, json_text(limits), datetime.now(timezone.utc).isoformat(),
                                    actor or "本机发布端", source, uuid4().hex))
            return self._scene_limits(connection, True)

    @staticmethod
    def _scene_advice(connection, history):
        query = ("SELECT revision, version_id, entries, published_at, actor, restored_from "
                 "FROM scene_advice_versions ORDER BY revision DESC")
        versions = [{"revision": rev, "versionId": uid, "entries": json.loads(entries),
                     "publishedAt": stamp, "actor": actor, "restoredFrom": source}
                    for rev, uid, entries, stamp, actor, source in
                    connection.execute(query if history else query + " LIMIT 1")]
        versions.append({"revision": 0, "versionId": "default", "entries": [], "publishedAt": None})
        result = {k: versions[0][k] for k in ("revision", "versionId", "entries", "publishedAt")}
        if history:
            result["history"] = versions
        return result

    def scene_advice(self, *, history=False):
        with closing(self.connect()) as connection:
            return self._scene_advice(connection, history)

    @staticmethod
    def _check_advice(entries, state, limits, unchanged):
        from dual_path_projection import number

        # Keep a reference to the exact release. Never copy metric values from a client.
        if not isinstance(entries, list) or len(entries) > 5000:
            raise InvalidWorkspace("建议并发列表无效")
        points, defaults = scene_samples(state) if entries else ({}, {})
        seen = set()
        for item in entries:
            if (not isinstance(item, dict) or set(item) != {"scene", "goal", "context", "releaseId", "c", "g"}
                    or not isinstance(item["scene"], str) or item["scene"] not in SCENE_LOADS
                    or item["goal"] not in ("fast", "bulk")
                    or item["context"] not in ("auto", "none", "high", "quarter", "solo")
                    or not isinstance(item["releaseId"], str)
                    or type(item["c"]) is not int or not 0 < item["c"] <= 2**53 - 1
                    or type(item["g"]) is not int or not 0 <= item["g"] <= 2**53 - 1):
                raise InvalidWorkspace("建议并发字段无效")
            point = points.get(item["releaseId"])
            if not point:
                if item in unchanged:
                    continue
                raise WorkspaceConflict("对应基线已失效或部署卡数待核")
            run, row, load, resource, sample, measured_c, measured_g = point
            slot = (item["scene"], item["goal"], item["context"], resource)
            if slot in seen:
                raise InvalidWorkspace("同一场景、目标与配置重复指定")
            seen.add(slot)
            if item in unchanged:
                continue
            c, g, goal = item["c"], item["g"], item["goal"]
            values = run.get("values", {})
            f_key = "ttft_" + limits.get(goal + "FStat", "p90")
            t_key = "tpot_" + limits.get(goal + "PStat", "p90")
            if (row.get("phase") != "完整PD" or not run.get("valid") or run.get("prefixConflict")
                    or load != SCENE_LOADS[item["scene"]] or (c, g) != (measured_c, measured_g)
                    or not scene_matches(item["context"], c, g)
                    or number(row.get("concurrency"), "concurrency") != str(c)
                    or number(values.get("max_concurrency", c), "concurrency") != str(c)
                    or number(values.get("total_req", row.get("data_num")), "data_num") != number(row.get("data_num"), "data_num")
                    or not all(governance.is_number(values.get(k)) and values[k] >= 0
                               for k in (f_key, t_key, "output_tps"))
                    or values[f_key] > limits[goal + "F"] * 1000 + 1e-8
                    or values[t_key] > limits[goal + "P"] + 1e-8):
                raise InvalidWorkspace("该档位与实测条件或公网门限不符")
            if defaults.get((resource, load, item["context"])) != sample:
                raise InvalidWorkspace("建议档位不属于当前默认采样")

    def publish_scene_advice(self, request, *, actor=None):
        base = {"revision", "versionId", "workspaceRevision", "limitVersionId"}
        if (set(request) not in (base | {"entries"}, base | {"restoreFrom", "restoreVersionId"})
                or type(request["revision"]) is not int or type(request["workspaceRevision"]) is not int):
            raise InvalidWorkspace("建议并发请求无效")
        with self._transaction() as connection:
            current = self._scene_advice(connection, False)
            limits = self._scene_limits(connection, False)
            revision, state = self.read(connection)
            if (request["revision"] != current["revision"] or request["versionId"] != current["versionId"]
                    or request["workspaceRevision"] != revision or request["limitVersionId"] != limits["versionId"]):
                raise WorkspaceConflict("建议、门限或基线已更新")
            source = request.get("restoreFrom")
            if "restoreFrom" in request:
                if type(source) is not int or not 0 <= source < current["revision"]:
                    raise InvalidWorkspace("建议并发历史版本无效")
                previous = next((v for v in self._scene_advice(connection, True)["history"]
                                 if v["revision"] == source and v["versionId"] == request["restoreVersionId"]), None)
                if previous is None:
                    raise WorkspaceConflict("请重新核对建议并发历史")
                entries = previous["entries"]
            else:
                entries = request["entries"]
            self._check_advice(entries, state, limits["limits"], current["entries"] if source is None else [])
            if entries != current["entries"]:
                connection.execute("INSERT INTO scene_advice_versions "
                                   "(revision, version_id, entries, published_at, actor, restored_from) "
                                   "VALUES (?, ?, ?, ?, ?, ?)",
                                   (current["revision"] + 1, uuid4().hex, json_text(entries),
                                    datetime.now(timezone.utc).isoformat(), actor or "本机发布端", source))
            return self._scene_advice(connection, True)

    def change_catalog(self, expected, change, *, actor=None):
        if type(expected) is not int or expected < 0:
            raise InvalidWorkspace("工作区修订号无效")
        with self._transaction() as connection:
            revision, previous = self.read(connection)
            if expected != revision:
                raise WorkspaceConflict("工作区已更新，请刷新目录后重试")
            catalog, event = edit_catalog(previous, change)
            if event is None:
                return snapshot(revision, previous, True)
            if actor:
                event["actor"] = actor
            state = {**previous, "configCatalog": catalog, "audit": [*previous.get("audit", []), event]}
            metadata = {key: value for key, value in state.items() if key not in {"suites", "results", "imports"}}
            connection.execute("UPDATE workspace_meta SET revision=?,payload=? WHERE singleton=1",
                               (revision + 1, json_text(metadata)))
            return snapshot(revision + 1, state, True)

    def backup(self, target):
        destination = Path(target)
        destination.parent.mkdir(parents=True, exist_ok=True)
        # Exclusive creation protects previous backup files.
        with destination.open("xb"):
            pass
        try:
            with closing(self.connect()) as source, closing(sqlite3.connect(destination)) as copy:
                source.backup(copy)
                if copy.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
                    raise InvalidWorkspace("SQLite 备份完整性检查失败")
                if copy.execute("PRAGMA foreign_key_check").fetchone() is not None:
                    raise InvalidWorkspace("SQLite 备份引用完整性检查失败")
        except Exception:
            destination.unlink(missing_ok=True)
            raise
