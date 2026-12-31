"""Named-workspace commands. The client never submits a replacement workspace."""

import csv
import io
import json
import math
import re
import secrets
import sqlite3
import time
from contextlib import closing
from copy import deepcopy
from datetime import datetime, timezone
from functools import lru_cache
from hashlib import sha256
from pathlib import Path
from uuid import uuid4

import baseline_governance as governance
import shared_store as store
from team_state import Problem, ensure_events, event


def now():
    return datetime.now(timezone.utc).isoformat()


def digest(value):
    return sha256(store.javascript_json(value).encode()).hexdigest()


def require(ok, message="请求字段无效", status=422):
    if not ok:
        code = {403: "FORBIDDEN", 409: "CONFLICT", 404: "UNAVAILABLE"}.get(
            status, "INVALID_INPUT"
        )
        raise Problem(message, status, code)


def permit(ok):
    require(ok, "当前账号无权执行此操作", 403)


def fields(value, required, optional=""):
    must, allowed = set(required.split()), set(optional.split())
    require(
        isinstance(value, dict) and must <= value.keys() <= must | allowed,
        "请检查命令字段或刷新工作台",
    )


def strings(items):
    require(
        isinstance(items, list)
        and 0 < len(items) <= 10000
        and all(isinstance(x, str) and x for x in items)
        and len(set(items)) == len(items),
        "请选择有效且不重复的记录",
    )
    return items


def find(state, key, value):
    item = governance.find(state, key, value)
    require(item is not None, "记录不可用，请刷新", 404)
    return item


def versioned(state, data):
    suite = find(state, "suites", data.get("suiteId"))
    require(
        data.get("version") == suite["version"], "测试套版本已更新，请重新核对", 409
    )
    return suite


def new_id(state, prefix):
    state["seq"] += 1
    return f"{prefix}-{state['seq']:06d}"


def is_person(p):
    return (p["role"] == "admin" and p["id"].startswith("admin:")) or (
        p["role"] in ("engineer", "analyst", "visitor")
        and p["id"].startswith("member:")
    )


def can_read(p):
    return is_person(p) or (p["id"], p["role"]) in {
        ("shared:guest", "visitor"),
        ("shared:lab", "shared"),
    }


def active(state):
    if governance.FIELD in state:
        return {row["runId"] for row in state[governance.FIELD]["active"]}
    ids = set(governance.legacy_ids(state))
    suites = store.records(state, "suites")
    visible = set()
    for run in state["results"]:
        if run["id"] not in ids:
            continue
        suite = suites.get(run["suiteId"])
        if not suite:
            continue
        row = run.get("baselineBinding") or next(
            (r for r in suite["rows"] if r.get("name") == run.get("name")), {}
        )
        if governance.longest_eligible(row, run) and (
            suite["profile"].get("mode") == "fixed"
            or (run.get("finalBaseline") or {}).get("active")
            or run.get("baselineBinding")
            or run.get("publicationKind") == "existing"
        ):
            visible.add(run["id"])
    return visible


def related(state, p, data):
    """Only derive links from readable stored objects, never echo a rejected ID."""
    if not can_read(p) or not isinstance(data, dict):
        return []
    wanted = {
        data.get(k)
        for k in ("suiteId", "runId", "importId", "sourceId")
        if isinstance(data.get(k), str)
    }
    for key in ("runIds", "ids", "choices", "suites"):
        values = data.get(key)
        if isinstance(values, list):
            for value in values:
                if isinstance(value, dict):
                    value = value.get("runId", value.get("suiteId"))
                if isinstance(value, str):
                    wanted.add(value)
    links = [s["id"] for s in state["suites"] if s["id"] in wanted]
    for row in state["results"]:
        if row["id"] in wanted or row.get("importId") in wanted:
            links.extend([row["suiteId"], row["id"], row.get("importId")])
    return list(dict.fromkeys(x for x in links if x))


# Existing browser profiles use these options. No client-supplied publication, identity or history fields.
PROFILE = {
    "suite",
    "model",
    "quant",
    "weights",
    "tokenizer",
    "device",
    "cards",
    "pcards",
    "dcards",
    "version",
    "build",
    "cann",
    "driver",
    "firmware",
    "product_combination",
    "deploy",
    "p",
    "d",
    "parallel",
    "context",
    "features",
    "mode",
    "level",
    "paths",
    "nativeUrl",
    "maUrl",
    "nativeCredential",
    "maCredential",
    "cacheMethod",
    "dMechanism",
    "legacyTTFT",
    "searchMin",
    "searchMax",
    "searchStep",
    "searchRateMin",
    "searchRateMax",
    "searchRateStep",
    "scanMinN",
    "scanFactor",
    "scanRepeat",
    "scanConfirmRepeat",
    "scanRateCap",
    "scanRateSeconds",
    "scanOverrides",
    "searchAxis",
    "copyOf",
    "notes",
    "scanRequirements",
    "prefixContract",
    "maxSequenceNativeContext",
    "maxSequenceMAContext",
    "maxSequenceMinN",
    "maxSequenceRateSeconds",
    "maxSequenceRateCap",
    "maxSequenceKVConfirmed",
    "maxSequenceCapacityEvidence",
    "maxSequenceFactor",
    "maxSequenceScope",
    "maxSequenceTTFT",
    "maxSequencePurpose",
    "maxSequenceOutputs",
    "maxSequenceReserve",
    "maxSequenceContext",
    "maxSequenceOutput",
    "maxSequence",
    "maxContext",
    "maxOutput",
    "maxReserve",
    "maxPurpose",
    "maxSequenceConfirm",
    "maxSequencePlans",
    "maxSequenceContexts",
    "maxSequenceBudgets",
    "maxSequenceMode",
    "maxSequenceKV",
    "maxSequenceReady",
    "maxSequenceCache",
    "maxSequenceEvidence",
    "maxSequenceSettings",
    "maxSequenceInputs",
}
PRIVATE_PROFILE = {"nativeCredential", "maCredential", "nativeUrl", "maUrl"}
SENSITIVE = {
    "password",
    "key",
    "token",
    "secret",
    "prompt",
    "answer",
    "attachment",
    "authorization",
    "apikey",
    "credential",
    "session",
    "owner",
    "actor",
    "actorid",
    "memberid",
    "userid",
    "history",
    "chat",
    "published",
    "publishedat",
    "publishedby",
    "releaseid",
    "valid",
    "identity",
    "importid",
    "results",
    "governance",
    "finalbaseline",
    "publicationkind",
    "baselinebinding",
    "baselinegovernance",
    "imports",
    "conversation",
    "draft",
    "revisions",
    "__proto__",
    "prototype",
    "constructor",
    "audit",
    "trash",
    "workactors",
    "externalsource",
    "workfrozen",
    "attachmentid",
    "workowners",
    "raw",
    "workevents",
}


def clean_design(value, depth=0):
    require(depth <= 12)
    if isinstance(value, list):
        for child in value:
            clean_design(child, depth + 1)
    elif isinstance(value, dict):
        for key, child in value.items():
            require(
                key.lower().replace("_", "") not in SENSITIVE | {"runid", "sourcekey"}
                and key != "__proto__",
                "配置包含受保护字段",
            )
            clean_design(child, depth + 1)
    elif isinstance(value, str):
        require(len(value) <= 4000)


PUBLIC_PROFILE = PROFILE - PRIVATE_PROFILE


def suite_view(suite, *, detached=False):
    # Only a freshly decoded, request-owned workspace can transfer nested rows.
    out = {
        k: v if detached else deepcopy(v)
        for k, v in suite.items()
        if k
        in {
            "id",
            "name",
            "version",
            "group",
            "route",
            "standard",
            "standardVersion",
            "created",
            "copyOf",
            "rows",
            "validation",
            "exported",
            "exportedAt",
            "reconstructed",
            "updatedAt",
            "remark",
            "remarkUpdatedAt",
        }
    }
    out["profile"] = {
        k: v for k, v in suite["profile"].items() if k in PUBLIC_PROFILE
    }
    if "revisions" in suite:
        out["revisions"] = [
            {
                **{
                    k: r.get(k)
                    for k in (
                        "fromVersion",
                        "toVersion",
                        "at",
                        "reason",
                        "restoredFrom",
                    )
                },
                "snapshot": suite_view(r["snapshot"], detached=detached),
            }
            for r in suite["revisions"]
        ]
    return out


def raw_key(key):
    return "".join(key.split()).replace("（", "(").replace("）", ")").lower()


EXTRA_RAW = {
    "phase",
    "测试方式",
    "mode",
    "测试方案",
    "目标输入(token)",
    "目标输出(token)",
    "planned_input",
    "planned_output",
    "计划总请求数(个)",
    "planned_total_req",
    "计划最大并发数(个)",
    "planned_concurrency",
    "计划请求速率(req/s)",
    "planned_request_rate",
    "卡ttft(s)",
    "卡tpot(ms)",
    "ttft_limit",
    "tpot_limit",
    "prefix_ratio",
    "公共前缀比例(0-1)",
    "公共前缀比例(0~1)",
    "公共前缀比例",
    "前缀比例",
    "prefix_ratio_pct",
    "公共前缀比例(%)",
    "前缀比例(%)",
    "配置版本",
    "配置指纹",
    "摸高组id",
    "摸高变量",
    "config_version",
    "config_fingerprint",
    "search_group_id",
    "scan_axis",
    "scan_level",
    "计划摸高档位(c或req/s)",
    "外部寻优变量",
    "非寻优固定并发",
    "非寻优固定请求速率(req/s)",
}


PUBLIC_REPORT_HEADERS = store.REPORT_HEADERS.keys() | EXTRA_RAW


def public_run(run, normalize=raw_key):
    item = {
        k: v
        for k, v in run.items()
        if k
        in {
            "id",
            "suiteId",
            "caseId",
            "name",
            "configVersion",
            "configFingerprint",
            "importId",
            "importedAt",
            "externalRun",
            "sourceKey",
            "identity",
            "values",
            "metricProvenance",
            "prefix_ratio",
            "valid",
            "slo",
            "published",
            "publishedAt",
            "releaseId",
            "publicationKind",
            "publicationDeleted",
            "processSavedAt",
            "baselineBinding",
            "baselineProcessAvailable",
            "prefixConflict",
            "rowIndex",
        }
    }
    if run.get("finalBaseline"):
        item["finalBaseline"] = {
            k: run["finalBaseline"][k]
            for k in ("active", "group", "level", "id", "confirmedAt")
            if k in run["finalBaseline"]
        }
    item["raw"] = {
        k: v
        for k, v in (run.get("raw") or {}).items()
        if normalize(k) in PUBLIC_REPORT_HEADERS
    }
    return item


# At most one small, bounded generation of derived configuration IDs per Work.
# Keep only a content digest and the resulting string, never the private suite or
# any response. The caller holds the team lock throughout the read.
FINGERPRINT_LIMIT = 256


def read_fingerprints(suites, previous, current, *, digests=None, exact=None):
    result = {}
    for suite in suites:
        key = None
        if current is not None and len(current) < FINGERPRINT_LIMIT:
            key = digests[id(suite)] if digests is not None else sha256(store.json_text(suite).encode("utf8")).digest()
        value = previous.get(key) if key is not None else None
        if value is None or exact is not None:
            compatible = store.compatible_frozen(suite)
            if value is None:
                value = store.config_fingerprint(compatible)
            # Only unchanged snapshots can reuse a browser fingerprint as
            # original evidence. Historical versions are distinct objects.
            if exact is not None and compatible == suite:
                exact[id(suite)] = value
        if key is not None:
            current[key] = value
        result[suite["id"]] = value
    return result


def projection(connection, revision, state, admin, comparison, *,
               previous=None, current=None, digests=None, dual_only=False):
    result = {"revision": revision} if dual_only else store.snapshot(revision, state, admin)
    exact = {} if comparison else None
    fingerprints = read_fingerprints(state["suites"], previous, current, digests=digests, exact=exact)
    if comparison:
        from dual_path_projection import projection as dual_path

        def original_fingerprint(suite):
            return exact.get(id(suite)) or store.config_fingerprint(suite)

        result["dualPath"] = dual_path(state, original_fingerprint)
        if dual_only:
            return result
    ws = result["workspace"]
    result["workActors"] = {}
    if "sceneRefs" not in result:
        result["sceneRefs"] = store.scene_references(state)
    visible = {
        r["id"] for k in ("suites", "results", "imports") for r in state.get(k, [])
    }
    for oid, kind, version, name, login in connection.execute(
        "SELECT obj,kind,version,name,login FROM work_owners ORDER BY rowid"
    ):
        if oid not in visible:
            continue
        result["workActors"].setdefault(oid, {})[kind + version] = {
            "name": name,
            "login": login,
        }
    result["workFingerprints"] = fingerprints
    locks = {
        row[0]
        for row in connection.execute("SELECT obj FROM work_frozen WHERE kind='lock'")
    }
    locked = result["lockedSuites"] if "lockedSuites" in result else store.locked_suite_ids(state)
    result["lockedSuites"] = sorted(set(locked) | (locks & visible))
    if not admin:
        ws["suites"] = [suite_view(s, detached=True) for s in state["suites"]]
        ws["imports"] = [
            {
                k: v
                for k, v in batch.items()
                if k
                in (
                    "id",
                    "suiteId",
                    "accepted",
                    "rejected",
                    "duplicates",
                    "count",
                    "kind",
                    "at",
                )
            }
            for batch in state.get("imports", [])
        ]
        # Column names recur across runs. Never cache the values or share the
        # normalizer beyond this projection.
        normalize = lru_cache(maxsize=256)(raw_key)
        ws["results"] = [public_run(r, normalize) for r in state["results"]]
        ws["baselineReleases"] = []
        ws.pop("configCatalogBindings", None)
    return result


def frozen_rows(item, suite_id, version):
    profile, rows = item["profile"], item["rows"]
    require(
        isinstance(profile, dict) and not (profile.keys() - PROFILE),
        "设计参数无效，请刷新后再试",
    )
    require(
        profile.get("mode") in ("fixed", "slo")
        and item["route"] in store.ROUTES
        and all(
            isinstance(profile.get(k), str) and profile[k].strip()
            for k in ("model", "device", "version", "quant")
        )
        and store.safe_integer(profile.get("cards"))
        and store.safe_integer(profile.get("context")),
        "模型、设备、量化、版本或容量不完整",
    )
    require(
        item["standard"]
        in ("Unified", "Core", "Extended", "Ratio", "Historical", "Prefix"),
        "未知的标准测试套",
    )
    require(
        item.get("binding")
        and item["standardVersion"]
        in (("V0.4", "V0.5") if item["standard"] == "Unified" else ("V1.6.1",)),
        "配置目录来源或标准版本无效",
    )
    # Only validate submissions here. Restored snapshots retain their original shape.
    roles = ("pcards", "dcards", "p", "d")
    require(profile.get("deploy") in ("PD分离", "PD混部"), "请选择部署形态")
    if profile["deploy"] == "PD分离":
        require(
            all(store.safe_integer(profile.get(k)) for k in roles)
            and profile["pcards"] + profile["dcards"] == profile["cards"]
            and profile["pcards"] % profile["p"] == 0
            and profile["dcards"] % profile["d"] == 0,
            "请核对 P / D 卡数、每实例规格与总卡数",
        )
    else:
        require(all(profile.get(k) is None for k in roles), "PD混部请清除独立 P / D 资源后保存")
    require(
        isinstance(rows, list) and 0 < len(rows) <= 10000,
        "测试套至少需要一个有效运行用例",
    )
    require(
        all(not profile.get(k) for k in PRIVATE_PROFILE), "请勿上传访问地址或鉴权信息"
    )
    clean_design(profile)
    clean_design(rows)
    for i, row in enumerate(rows, 1):
        require(
            isinstance(row, dict)
            and isinstance(row.get("case_id"), str)
            and row["case_id"]
            and re.fullmatch(r"[A-Za-z0-9_.-]{1,200}", str(row.get("name") or "")),
            "用例或运行名称无效",
        )
        require(
            row.get("phase") in ("完整PD", "纯P", "纯D")
            and isinstance(row.get("name"), str),
            "用例阶段或名称无效",
        )
        require(
            all(store.safe_integer(row.get(k)) for k in ("input_len", "output_len"))
            and 0 < row["input_len"] + row["output_len"] <= profile["context"],
            "请核对输入、输出及上下文长度",
        )
        require(row["phase"] != "纯P" or row["output_len"] == 1, "纯 P 目标输出须为 1")
        for key in ("data_num", "concurrency", "repeat", "dp", "seed", "prefix_num"):
            if row.get(key) is not None:
                require(
                    store.safe_integer(
                        row[key], 0 if key in ("seed", "prefix_num") else 1
                    ),
                    "执行控制参数无效",
                )
        require(
            all(
                row.get(k) is None or type(row[k]) is bool
                for k in ("prefix_test", "enable_think")
            )
            and row.get("dataset_type") in (None, "normal", "prefix_cache")
            and (
                not row.get("data_num")
                or (row.get("prefix_num") or 0) <= row["data_num"]
            ),
            "执行参数或前缀数量无效",
        )
        require(
            (row.get("maxSequence") or {}).get("purpose") != "probe", "历史探索套只读"
        )
        prefix = suite_id if version == "1.0" else f"{suite_id}-R{version}"
        row["ecid"] = f"{prefix}-EC-{i:03d}"
        if row.get("scanKey"):
            row["searchGroup"] = (
                row.get("inheritGroup") or prefix + "-SG-" + row["scanKey"]
            )
        else:
            row.pop("searchGroup", None)
        if row.get("phase") != "纯D":
            ratio = row.get("prefix_ratio")
            require(
                governance.is_number(ratio) and 0 <= ratio <= 1, "请核对公共前缀比例"
            )
            if ratio > 0:
                require(
                    store.safe_integer(row.get("prefix_num"))
                    and row.get("dataset_type") == "prefix_cache",
                    "前缀缓存构造方式无效",
                )
    return rows


def revision_changes(old, new):
    changes = []

    def compare(a, b, prefix=""):
        for key in sorted(a.keys() | b.keys()):
            if a.get(key) != b.get(key) and key not in {
                "ecid",
                "searchGroup",
                "uid",
                "paths",
            }:
                changes.append(
                    {"field": prefix + key, "before": a.get(key), "after": b.get(key)}
                )

    compare(
        {k: old[k] for k in ("name", "standard")},
        {k: new[k] for k in ("name", "standard")},
    )
    compare(old["profile"], new["profile"])
    a, b = [{r["name"]: r for r in s["rows"]} for s in (old, new)]
    for key in sorted(a.keys() | b.keys()):
        compare(a.get(key, {}), b.get(key, {}), key + " / ")
    return changes


def revise(before, item, reason):
    fields(
        item,
        "suiteId version name route profile rows standard standardVersion",
        "binding restoredFrom",
    )
    suite = versioned(before, item)
    require(suite["route"] == item["route"], "不得修改原测试路径")
    require(
        suite["id"] not in store.locked_suite_ids(before)
        and not any(
            (r.get("maxSequence") or {}).get("purpose") == "probe"
            for r in suite["rows"]
        ),
        "原测试套已锁定，请复制",
        409,
    )
    old = suite["version"]
    require(re.fullmatch(r"\d+\.\d+", old), "版本无效")
    major, minor = old.split(".")
    version = f"{major}.{int(minor) + 1}"
    rows = frozen_rows(item, suite["id"], version)
    profile = item["profile"]
    for k in PRIVATE_PROFILE:
        if k in suite["profile"]:
            profile[k] = suite["profile"][k]
    profile.update(paths=[suite["route"]], copyOf=suite.get("copyOf"))
    updated = {
        **suite,
        "version": version,
        "name": item["name"],
        "standard": item["standard"],
        "standardVersion": item["standardVersion"],
        "profile": profile,
        "rows": rows,
        "updatedAt": now(),
        "exported": False,
        "exportedAt": None,
        "validation": {"errors": [], "warnings": [], "pending": []},
    }
    changes = revision_changes(suite, updated)
    require(changes, "配置无实质变更")
    snapshot = {
        k: v
        for k, v in suite.items()
        if k not in {"revisions", "remark", "remarkUpdatedAt"}
    }
    restored = item.get("restoredFrom")
    require(
        not restored
        or any(r["fromVersion"] == restored for r in suite.get("revisions", [])),
        "历史版本不存在",
    )
    updated["revisions"] = [
        *suite.get("revisions", []),
        {
            "fromVersion": old,
            "toVersion": version,
            "at": updated["updatedAt"],
            "reason": reason,
            "snapshot": snapshot,
            "changes": changes,
            "restoredFrom": restored,
        },
    ]
    return updated


METRICS = (
    set(store.REPORT_ALIASES)
    - store.REPORT_IDENTIFIERS
    - {"actual_prefix_ratio", "prefix_num"}
)
RATES = {"success_rate", "joint_slo_rate", "actual_cache_rate"}
UNAVAILABLE = {
    "—",
    "-",
    "/",
    "\\",
    "null",
    "nan",
    "未知",
    "未采集",
    "待绑定",
    "不适用",
    "n/a",
    "na",
    "纯p不涉及",
    "纯d不涉及",
}


def parse_report(raw):
    require(
        isinstance(raw, dict)
        and len(raw) <= 300
        and all(
            len(k) <= 256
            and (v is None or type(v) in (int, float, str) and len(str(v)) <= 4000)
            for k, v in raw.items()
        ),
        "回填行只接受真实列名和单元格",
    )
    require(
        not governance.result_download(raw) and not raw.get("导出类型"),
        "下载结果仅供查阅，请使用现场回填文件",
    )
    store.check_report_columns(raw)
    ids, meta, values, cells = {}, {}, dict.fromkeys(METRICS), {}
    for key, value in raw.items():
        label = raw_key(key)
        require(label.replace("_", "") not in SENSITIVE, "回填文件包含受保护字段")
        if value is None or not str(value).strip():
            continue
        text = str(value).strip()
        require(label not in cells or cells[label] == text, "回填同名列不一致")
        cells[label] = text
        field = store.REPORT_HEADERS.get(label)
        if field in store.REPORT_IDENTIFIERS:
            ids[field] = text
        elif (
            field in METRICS | {"prefix_num", "actual_prefix_ratio"}
            and text.lower() not in UNAVAILABLE
        ):
            percent = text.endswith("%") or field in RATES and label.endswith("(%)")
            n = float(text.removesuffix("%").replace(",", "")) / (100 if percent else 1)
            require(
                math.isfinite(n)
                and n >= 0
                and (field not in RATES | {"actual_prefix_ratio"} or n <= 1)
                and (field != "prefix_num" or n.is_integer()),
                "指标数值或单位不符合要求",
            )
            if field in METRICS:
                values[field] = n
                meta[field] = {"field": key, "type": "原始导入"}
    require(
        any(
            values[k] is not None
            for k in METRICS
            - RATES
            - {
                "actual_input",
                "actual_output",
                "total_req",
                "max_concurrency",
                "system_concurrency",
                "request_rate",
            }
        ),
        "没有可识别的性能指标",
    )
    return ids, values, cells, meta


def evaluate(row, values):
    checks = [
        (key, target * scale)
        for key, exclude, scale in (("ttft", "纯D", 1000), ("tpot", "纯P", 1))
        if row["phase"] != exclude and (target := row.get(key) or row.get("ref_" + key))
    ]
    if not checks:
        return "未定义SLO · 仅记录性能"
    if any((values[k + "_p90"] or 0) > limit for k, limit in checks):
        return "P90超限"
    if any(
        values[k] is not None and values[k] < floor
        for k, floor in (("success_rate", 0.99), ("joint_slo_rate", 0.9))
    ):
        return "成功率或联合SLO超限"
    if any(values[k + "_p90"] is None for k, _ in checks):
        if any((values[k + "_avg"] or 0) > limit for k, limit in checks):
            return "平均时延超限 · P90待核"
        return "P90缺失 · 仅参考"
    if row.get("sloSource") and row["phase"] == "完整PD" and len(checks) < 2:
        return "仅已定义目标通过初筛 · 目标未齐"
    return "P90初筛达标 · 其他门禁待核"


HISTORY_PROFILE = {
    "model": "DeepSeek-V4.1-Flash",
    "device": "Atlas 800I A3",
    "version": "0.32.0.RC1",
    "quant": "W4A8C16",
    "deploy": "PD分离",
}
HISTORY_COLUMNS = {
    "case_id": "Case ID",
    "run_id": "Run ID",
    "model": "A｜模型",
    "device": "L｜设备",
    "quant": "B｜数据格式",
    "actual_input": "T｜平均输入",
    "actual_output": "U｜平均输出",
    "total_req": "V｜总请求数",
    "max_concurrency": "W｜最大并发数",
    "system_concurrency": "X｜系统并发数",
    "ttft_avg": "Y｜TTFT平均(ms)",
    "tpot_avg": "Z｜TPOT平均(ms)",
    "input_tps": "AB｜输入吞吐(tps)",
    "output_tps": "AD｜输出吞吐(tps)",
    "total_tps": "AF｜E2E吞吐(tps)",
    "qps": "AH｜QPS",
    "e2e": "AA｜E2E时间(s)",
    "input_tps_per_card": "AC｜单卡输入吞吐(tps)",
    "output_tps_per_card": "AE｜单卡输出吞吐(tps)",
    "e2e_tps_per_card": "AG｜单卡E2E吞吐(tps)",
}


def package_samples(package):
    """Read the validated application bundle on an explicit historical operation only."""
    require(package, "当前安装包未提供已核验的历史样例")
    manifest = json.loads(
        (package.parent / "build-support/nav-shell.json").read_bytes()
    )
    html = (package / "index.html").read_bytes()
    require(
        sha256(html).hexdigest() == manifest["pages"]["index.html"],
        "安装包已变化，请重新核对",
    )
    payload = html.split(b'<script type="application/json" id="dataset">', 1)[1].split(
        b"</script>", 1
    )[0]
    dataset = json.loads(payload)
    samples = {}
    for fact in dataset["facts"]:
        if not fact.get("Run ID") or fact.get("Case ID") not in ("C03", "C11"):
            continue
        source = str(fact["源页签"]) + ":" + str(fact["源行"])
        raw = {col: fact.get(field) for col, field in HISTORY_COLUMNS.items()}
        raw.update(
            source_key=source,
            version=HISTORY_PROFILE["version"],
            profile_route="ASCEND_NATIVE",
        )
        require(source not in samples, "安装包内的历史来源重复")
        samples[source] = parse_report(raw)[:2]
    return samples, {case["Case ID"]: case for case in dataset["cases"]}


def historical_suite(state, package, *, validated=None):
    samples, cases = validated if validated is not None else package_samples(package)
    profile = dict(
        **HISTORY_PROFILE,
        suite="Unified",
        cards=16,
        pcards=8,
        dcards=8,
        product_combination="双机灵衢",
        p=1,
        d=1,
        parallel="P:DP4 PCP4 D:DP16",
        context=1048576,
        mode="fixed",
        paths=["ASCEND_NATIVE"],
    )
    sid = new_id(state, "TS")
    rows = []
    for i, cid in enumerate(("C03", "C11"), 1):
        case = cases.get(cid)
        metrics = [v for ids, v in samples.values() if ids["case_id"] == cid]
        require(case and metrics, "未找到完整的历史样例")
        measurement = metrics[0]
        require(
            all(
                all(
                    v[k] == measurement[k] and store.safe_integer(int(v[k]))
                    for k in (
                        "actual_input",
                        "actual_output",
                        "total_req",
                        "max_concurrency",
                    )
                )
                for v in metrics
            ),
            "样例负载不一致，不能重建",
        )
        pressure = {
            "data_num": int(measurement["total_req"]),
            "concurrency": int(measurement["max_concurrency"]),
            "request_rate": None,
        }
        rows.append(
            dict(
                uid=i,
                case_id=cid,
                source_id=cid,
                workloadId=case["基础负载ID"],
                phase=case["测试方式"],
                ecid=f"{sid}-EC-{i:03d}",
                name=f"PL_{cid}_{i:03d}",
                input_len=int(measurement["actual_input"]),
                output_len=int(measurement["actual_output"]),
                **pressure,
                pressureSource={
                    "kind": "historical",
                    "initial": pressure,
                    "manualFields": [],
                },
                ttft=case.get("TTFT上限(s)"),
                tpot=case.get("TPOT上限(ms)"),
                ref_ttft=case.get("TTFT上限(s)"),
                ref_tpot=case.get("TPOT上限(ms)"),
                dataset_type=None,
                prefix_ratio=None,
                prefix_num=None,
                seed=None,
                dp=None,
                repeat=None,
                prefix_test=None,
                enable_think=None,
                derived=False,
                origin="按已确认历史实测重建，原始执行控制未知",
            )
        )
    return {
        "id": sid,
        "name": "历史归集_DSV4.1F_A3_032RC1_C03-C11_昇腾",
        "version": "1.0",
        "group": new_id(state, "CG"),
        "route": "ASCEND_NATIVE",
        "standard": "Unified",
        "standardVersion": "V0.4",
        "profile": profile,
        "created": now(),
        "exported": False,
        "copyOf": None,
        "rows": rows,
        "reconstructed": True,
    }


def scan_export_id(suite, row):
    """Rebuild src/scan.js groupFor from the matched frozen case, never from report cells."""
    group = governance.scan_group(suite, row)
    if group is None:
        return None
    base, route, environment, axis, workload, fixed, maximum = group
    signature = store.javascript_json([route, *environment, axis, *workload, fixed])
    if maximum is not None:
        # W07's JSON.stringify preserves the frozen plan's field order. Its
        # lengths and limits are integers. Sorting these keys changes old IDs.
        signature = signature[:-1] + "," + store.json_text(maximum) + "]"
    return base + "~" + browser_hash(signature)


class _ImportSuite:
    """Derived only from the server's frozen suite, for one preview or commit."""

    def __init__(self, suite):
        self.suite = suite
        self.fingerprint = store.config_fingerprint(store.compatible_frozen(suite))
        self._indexes = {}

    def candidates(self, ids):
        # Preserve multiplicity and suite order, including repeated scan levels.
        name, case = ids.get("name"), ids.get("case_id")
        if not name and not case:
            return []
        key = "name" if name else "case_id"
        if key not in self._indexes:
            groups = {}
            for row in self.suite["rows"]:
                value = row[key]
                if isinstance(value, str):  # parse_report returns text identifiers
                    groups.setdefault(value, []).append(row)
            self._indexes[key] = groups
        rows = self._indexes[key].get(name or case, [])
        if name and case:
            return [row for row in rows if row["case_id"] == case]
        return rows


def make_run(state, frozen, raw, kind, index, seen, batch, samples):
    suite = frozen.suite
    ids, values, cells, meta = parse_report(raw)
    source_key = ids.get("source_key")
    profile = suite["profile"]
    if source_key:
        require(
            source_key in samples
            and kind == "fixed"
            and suite["route"] == "ASCEND_NATIVE"
            and all(profile.get(k) == v for k, v in HISTORY_PROFILE.items())
            and profile.get("product_combination") in (None, "", "双机灵衢"),
            "请核对已确认的历史来源和环境",
        )
        expected_ids, measured = samples[source_key]
        require(
            all(ids.get(k) == v for k, v in expected_ids.items())
            and values == measured,
            "历史样例与安装包证据不符",
        )
    else:
        require(not suite.get("reconstructed"), "历史重建套只接受已核验的来源")

    fp = frozen.fingerprint
    for keys, expected in [
        (("配置版本", "config_version", "configversion"), suite["version"]),
        (("配置指纹", "config_fingerprint", "configfingerprint"), fp),
    ]:
        actual = [cells[k] for k in keys if k in cells]
        require(
            (actual or not suite.get("revisions"))
            and all(re.sub("^[Vv]", "", x) == expected for x in actual),
            "回填版本或配置指纹与当前冻结配置不一致",
        )
    expected = {
        k: profile.get(k)
        for k in ("model", "device", "version", "quant", "product_combination")
    }
    expected.update(suite_id=suite["id"], profile_route=suite["route"])
    for k, v in expected.items():
        actual = ids.get(k)
        if k == "profile_route":
            actual = {"昇腾": "ASCEND_NATIVE", "MA": "MA_SERVICE"}.get(actual, actual)
        require(
            actual is None or v == actual, "文件中的路径、环境或套编号与冻结配置不符"
        )
    candidates = frozen.candidates(ids)
    if kind == "existing" and not ids.get("name"):
        candidates = list(
            {
                tuple(
                    r.get(k)
                    for k in (
                        "case_id",
                        "phase",
                        "input_len",
                        "output_len",
                        "prefix_ratio",
                        "ttft",
                        "tpot",
                        "derived",
                    )
                ): r
                for r in candidates
            }.values()
        )
    require(
        (ids.get("case_id") or ids.get("name")) and len(candidates) == 1,
        "请使用冻结用例的准确编号和运行名称",
    )
    row = candidates[0]
    if source_key:
        require(
            all(
                row.get(k) == values[v]
                for k, v in (
                    ("input_len", "actual_input"),
                    ("output_len", "actual_output"),
                    ("concurrency", "max_concurrency"),
                    ("data_num", "total_req"),
                )
            ),
            "历史负载与冻结配置不符",
        )
    prefix = governance.evidence_prefix(state, suite, row, {})
    try:
        governance.check_report(suite, row, {"raw": raw}, prefix, kind)
    except governance.KeyErrorDetail as exc:
        raise Problem("、".join(exc.fields), 422) from exc
    for aliases, target in [
        (("卡ttft(s)", "ttft_limit"), row.get("ttft")),
        (("卡tpot(ms)", "tpot_limit"), row.get("tpot")),
        (("目标输入(token)", "planned_input"), row.get("input_len")),
        (("目标输出(token)", "planned_output"), row.get("output_len")),
        (
            ("计划总请求数(个)", "planned_total_req", "planned_requests"),
            row.get("data_num"),
        ),
        (("计划最大并发数(个)", "planned_concurrency"), row.get("concurrency")),
        (
            ("计划请求速率(req/s)", "planned_rate", "planned_request_rate"),
            row.get("request_rate"),
        ),
        (("计划摸高档位(c或req/s)", "scan_level"), row.get(row.get("scanAxis"))),
    ]:
        require(
            all(
                target is not None and float(cells[k]) == target
                for k in aliases
                if k in cells
            ),
            "回填的计划、门限或档位与冻结用例不符",
        )
    for key in ("phase", "测试方式", "scan_axis", "摸高变量"):
        target = "phase" if key in ("phase", "测试方式") else "scanAxis"
        if key in cells:
            require(cells[key] == row.get(target), "阶段或摸高变量与冻结用例不符")
    reported_groups = [cells[k] for k in ("search_group_id", "摸高组id") if k in cells]
    if reported_groups:
        # Older clients used the bare searchGroup. A supplied suffix is
        # evidence of the full configuration and must match exactly.
        allowed = {row.get("searchGroup"), scan_export_id(suite, row)}
        require(all(g in allowed for g in reported_groups), "摸高组ID与冻结用例不符")
    if row.get("scene"):
        require(
            not ids.get("scene") or ids["scene"] == row["scene"], "场景与冻结配置不符"
        )
    for key in (
        "prefix_ratio",
        "公共前缀比例(0-1)",
        "公共前缀比例(0~1)",
        "公共前缀比例",
        "前缀比例",
        "prefix_ratio_pct",
        "公共前缀比例(%)",
        "前缀比例(%)",
    ):
        if key in cells:
            if row["phase"] == "纯D" and cells[key].lower() in ("不适用", "n/a"):
                continue
            expected = prefix if row["phase"] != "纯D" else row.get("prefix_ratio")
            pct = key.endswith(("pct", "(%)"))
            value = (
                float(cells[key].removesuffix("%")) / 100 if pct else float(cells[key])
            )
            require(expected == value, "公共前缀比例与冻结值不符")
    n, label = {
        "纯P": (profile.get("pcards"), "P卡"),
        "纯D": (profile.get("dcards"), "D卡"),
    }.get(row["phase"], (profile.get("cards"), "总卡"))
    if profile.get("deploy") == "PD混部" and row["phase"] in ("纯P", "纯D"):
        n = None
    present = {store.REPORT_HEADERS.get(k) for k in cells}
    for key, source, excluded in [
        ("input_tps_per_card", "input_tps", ("纯D",)),
        ("output_tps_per_card", "output_tps", ("纯P",)),
        ("e2e_tps_per_card", "total_tps", ("纯P", "纯D")),
    ]:
        if (
            not source_key
            and key not in present
            and row["phase"] not in excluded
            and values[source] is not None
            and (store.safe_integer(n) and n <= profile["cards"])
        ):
            values[key] = values[source] / n
            meta[key] = {
                "type": "派生计算",
                "source": source,
                "denominator": n,
                "denominatorType": label,
                "formula": f"{source} / {n}",
                "note": "按测试套配置卡数计算，实际参与卡数待核",
            }
    external = ids.get("run_id")
    identity = (
        "SRC:" + source_key
        if source_key
        else "RUN:" + external
        if external
        else f"FILE:{batch['hash']}:{index}"
    )
    require(
        identity not in seen and (not external or len(external) <= 256),
        "Run 已导入、已回收或本批重复",
        409,
    )
    if external:
        require("RUN:" + external not in seen, "Run 已导入或本批重复", 409)
        seen.add("RUN:" + external)
    seen.add(identity)
    run = {
        "id": new_id(state, "RUN"),
        "suiteId": suite["id"],
        "name": row["name"],
        "caseId": row["case_id"],
        "externalRun": external,
        "sourceKey": source_key,
        "identity": identity,
        "raw": raw,
        "values": values,
        "metricProvenance": meta,
        "file": batch["file"],
        "hash": batch["hash"],
        "rowIndex": index,
        "valid": True,
        "slo": evaluate(row, values),
        "note": "",
        "validationWarnings": [],
        "importId": batch["id"],
        "importedAt": batch["at"],
        "published": False,
        "configVersion": suite["version"],
        "configFingerprint": fp,
        "prefix_ratio": prefix,
        "publicationKind": kind,
    }
    if kind == "process":
        run["processSavedAt"] = batch["at"]
    if kind == "existing":
        source = next(
            (
                cells[k]
                for k in ("基线来源说明", "baseline_source", "source_note")
                if k in cells
            ),
            "",
        )
        require(source, "请填写已有基线来源说明")
        run.update(
            baselineSource=source,
            baselineProcessAvailable=False,
            baselineBinding=governance.classification_binding(suite, row, run, prefix),
        )
    return run


def old_file_hash(rows):
    # Previous offline imports indexed anonymous runs by the browser's original column order.
    raw = (
        "["
        + ",".join(
            "{"
            + ",".join(
                store.json_text(k) + ":" + store.javascript_json(v)
                for k, v in row.items()
            )
            + "}"
            for row in rows
        )
        + "]"
    )
    return browser_hash(raw)


def browser_hash(raw):
    """Equivalent to stableHash in workflow.js, including non-BMP text."""
    number = 2166136261
    for character in raw:
        unit = ord(character)
        if unit > 0xFFFF:
            unit = 0xD800 + ((unit - 0x10000) >> 10)
        number = ((number ^ unit) * 16777619) & 0xFFFFFFFF
    return f"{number:08x}"


def parse_import(before, state, data, package):
    fields(data, "suiteId version fingerprint kind rows file")
    suite = versioned(state, data)
    frozen = _ImportSuite(suite)
    require(
        data["fingerprint"] == frozen.fingerprint,
        "配置指纹不匹配，请刷新后重新预检",
        409,
    )
    require(
        data["kind"]
        in (
            ("fixed",)
            if suite["profile"]["mode"] == "fixed"
            else ("process", "existing")
        ),
        "结果类型无效",
    )
    require(isinstance(data["file"], str) and 0 < len(data["file"]) <= 255)
    rows = data["rows"]
    require(
        isinstance(rows, list)
        and 0 < len(rows) <= 10000
        and len(store.json_text(rows).encode()) <= 20000000,
        "请选择有效的回填文件，单次不超过一万行、20 MB",
    )
    batch = {
        "id": new_id(state, "IMP"),
        "suiteId": suite["id"],
        "file": data["file"],
        "hash": digest(rows),
        "count": len(rows),
        "accepted": len(rows),
        "rejected": 0,
        "duplicates": 0,
        "issues": [],
        "at": now(),
    }
    if data["kind"] == "existing":
        batch["kind"] = "existing"
    existing = list(before["results"])
    for entry in before.get("trash", []):
        payload = entry.get("payload") or {}
        existing.extend(r for r in [payload.get("run"), *payload.get("runs", [])] if r)
    seen = {r.get("identity") for r in existing}
    seen.update(
        "RUN:" + str(r["externalRun"]) for r in existing if r.get("externalRun")
    )
    if any(re.fullmatch("FILE:[0-9a-f]{8}:[0-9]+", x or "") for x in seen):
        require(all(isinstance(row, dict) for row in rows), "请核对文件列")
        legacy = old_file_hash(rows)
        require(
            not any(f"FILE:{legacy}:{idx}" in seen for idx in range(1, len(rows) + 1)),
            "该文件已在旧工作区导入",
            409,
        )
    samples = {}
    if any(
        store.REPORT_HEADERS.get(raw_key(key)) == "source_key" and value
        for row in rows
        if isinstance(row, dict)
        for key, value in row.items()
    ):
        samples, _ = package_samples(package)
    result = []
    for i, raw in enumerate(rows, 1):
        try:
            result.append(
                make_run(state, frozen, raw, data["kind"], i, seen, batch, samples)
            )
        except Problem as exc:
            raise Problem(f"第 {i} 行 · {exc}", exc.status, exc.code) from exc
        except (TypeError, ValueError, OverflowError, KeyError) as exc:
            raise Problem(f"第 {i} 行 · 请核对同义列、指标及冻结配置", 422) from exc
    del frozen  # Release batch indexes before the independent suite checks below.
    state["results"].extend(result)
    state["imports"].append(batch)
    store.check_editor_imports(before, state)
    return batch, result


EXPORTS = {
    "result.summary",
    "baseline.selection",
    "draft.conf",
    "draft.conf.errors",
    "suite.conf",
    "suite.package",
    "suite.snapshot",
    "suite.revision",
    "result.sample",
    "result.template",
    "result.full",
    "result.scan",
    "cases.csv",
    "baseline.csv",
    "baseline.chart",
    "compare.csv",
    "heatmap.csv",
    "heatmap.png",
    "analysis.csv",
    "reports.csv",
    "reports.png",
    "scene.summary",
    "scene.detail",
}


def authorize_export(p, kind):
    permit(isinstance(kind, str) and kind in EXPORTS)
    if kind == "scene.summary":
        return
    if kind == "scene.detail":
        permit(p["role"] == "admin")
    permit(
        is_person(p)
        and (
            p["role"] in ("admin", "engineer")
            or (
                p["role"] == "analyst"
                and p.get("export")
                and kind in ("result.summary", "baseline.selection")
            )
        )
    )


def summary_csv(state, ids):
    runs, suites = store.records(state, "results"), store.records(state, "suites")
    labels = {
        "ttft_avg": "TTFT平均(ms)",
        "ttft_p90": "TTFT P90(ms)",
        "tpot_avg": "TPOT平均(ms)",
        "tpot_p90": "TPOT P90(ms)",
        "output_tps": "输出吞吐(Token/s)",
        "qps": "QPS(req/s)",
    }
    text = io.StringIO()
    writer = csv.writer(text)
    writer.writerow(
        [
            "导出类型",
            "测试套ID",
            "配置版本",
            "路径",
            "系统测试记录编号",
            "标准Case",
            "目标输入(Token)",
            "目标输出(Token)",
            "计划并发",
            "卡TTFT(s)",
            "卡TPOT(ms)",
            *labels.values(),
            "发布状态",
        ]
    )
    published = active(state)
    for run_id in ids:
        run = runs[run_id]
        suite = suites[run["suiteId"]]
        row = run.get("baselineBinding") or next(
            (x for x in suite["rows"] if x["name"] == run["name"]), {}
        )
        values = [
            "LAB摘要",
            suite["id"],
            run.get("configVersion", suite.get("version")),
            suite["route"],
            run_id,
            run.get("caseId"),
            *(
                row.get(k)
                for k in ("input_len", "output_len", "concurrency", "ttft", "tpot")
            ),
            *(run["values"].get(k) for k in labels),
            "已发布" if run_id in published else "待发布",
        ]
        writer.writerow(
            [
                "'" + x
                if isinstance(x, str) and x.lstrip().startswith(("=", "+", "-", "@"))
                else x
                for x in values
            ]
        )
    return "\ufeff" + text.getvalue()


def export_scope(state, p, data):
    fields(data, "kind", "ids suiteId version selection fromVersion")
    kind = data["kind"]
    authorize_export(p, kind)
    if kind in ("draft.conf", "draft.conf.errors"):
        # Only record the download. Unfrozen rows stay in the engineer's browser.
        fields(data, "kind")
        return []
    if kind.startswith(("result.", "suite.")):
        suite = versioned(state, data)
        if kind in ("suite.conf", "suite.package"):
            require(
                not suite.get("reconstructed")
                and all(
                    row.get(k) is not None
                    for row in suite["rows"]
                    for k in (
                        "name",
                        "input_len",
                        "output_len",
                        "data_num",
                        "concurrency",
                        "request_rate",
                        "dataset_type",
                        "prefix_num",
                        "seed",
                        "dp",
                        "repeat",
                        "prefix_test",
                        "enable_think",
                    )
                ),
                "执行配置未补齐，请核对设计",
            )
        if kind.startswith("suite.") or kind in ("result.sample", "result.template"):
            if kind == "suite.revision":
                fields(data, "kind suiteId version fromVersion")
                require(
                    any(
                        record["fromVersion"] == data["fromVersion"]
                        for record in suite.get("revisions", [])
                    ),
                    "历史版本不存在",
                    404,
                )
            else:
                fields(data, "kind suiteId version")
            return [suite["id"]]
        fields(data, "kind suiteId version ids", "selection")
        allowed = {r["id"] for r in state["results"] if r["suiteId"] == suite["id"]}
        ids = strings(data.get("ids"))
        require(set(ids) <= allowed, "请重新选择当前套的记录", 409)
        return ids
    if kind == "cases.csv" or kind.startswith("scene."):
        fields(data, "kind", "selection")
        return []
    fields(data, "kind ids", "selection")
    ids = strings(data.get("ids"))
    require(set(ids) <= active(state), "已选基线发生变化，请重新核对", 409)
    return ids


ACTIONS = {
    "govern/reconstruct-preview": "核查历史归集证据",
    "govern/reconstruct": "重建历史归集套",
    "suites/create": "新建测试套",
    "suites/copy": "复制测试套",
    "suites/revise": "修订测试套",
    "suites/note": "修改备注",
    "process/save": "保存过程",
    "imports/preview": "导入预检",
    "imports/decode-failure": "文件读取失败",
    "imports/commit": "导入结果",
    "exports/preview": "导出预检",
    "exports/issue": "发放导出",
    "govern/delete-suite": "删除测试套",
    "govern/delete-run": "删除结果",
    "govern/restore": "恢复回收记录",
    "govern/workloads": "管理负载",
    "govern/prefix": "补充前缀证据",
    "baseline": "基线治理",
    "config-catalog": "更新配置目录",
    "backup": "工作区备份",
    "restore": "恢复工作区",
    "scene-limits": "更新门限",
    "scene-advice": "更新建议",
    "audit/list": "访问全员日志",
    "audit/detail": "查阅操作详情",
    "audit/mine": "我的操作",
}
BASE_ACTIONS = {
    "publish": "发布基线",
    "withdraw": "撤销发布",
    "deletepub": "删除发布",
    "migrate": "迁移发布",
    "classify": "已有基线归集",
    "final": "确认最终基线",
}


def action_name(op, data):
    if op == "baseline" and isinstance(data, dict):
        return ("预览" if data.get("action") == "preview" else "") + BASE_ACTIONS.get(
            str(data.get("operation")), "发布基线"
        )
    return ACTIONS.get(op, "不支持的工作台操作")


def owner(c, p, oid, kind, version=""):
    c.execute(
        "INSERT INTO work_owners VALUES(?,?,?,?,?,?)",
        (oid, kind, version, p["id"], p["name"], p["login"]),
    )


def audit_event(c, p, action, links, outcome="成功", *, parent_id="", **kwargs):
    uid = event(c, p, action, links[0] if links else "", outcome, links=links, **kwargs)
    c.execute(
        """INSERT INTO work_event_info(event,epoch,restore_epoch,parent)
                 VALUES(?,?,?,?)""",
        (uid, p.get("epoch"), p.get("restore_epoch"), parent_id),
    )
    c.executemany(
        "INSERT OR IGNORE INTO work_objects VALUES(?,?)", ((uid, oid) for oid in links)
    )
    return uid


def archive_objects(c, state):
    """Remember only hashes and IDs, outside backup JSON. Restores cannot clear these locks."""
    suites = store.records(state, "suites").copy()
    runs = store.records(state, "results").copy()
    for entry in state.get("trash", []):
        payload = entry.get("payload") or {}
        if payload.get("suite"):
            suites.setdefault(payload["suite"]["id"], payload["suite"])
        for run in [*payload.get("runs", []), payload.get("run")]:
            if run:
                runs.setdefault(run["id"], run)

    def reserve(kind, oid, signature):
        prior = c.execute(
            "SELECT signature FROM work_frozen WHERE kind=? AND obj=?", (kind, oid)
        ).fetchone()
        if prior:
            require(prior[0] == signature, "恢复不能覆盖已有对象或已锁定的配置", 409)
        else:
            c.execute("INSERT INTO work_frozen VALUES(?,?,?)", (kind, oid, signature))

    locked = {r["suiteId"] for r in runs.values()} | {
        b["suiteId"] for b in state.get("imports", []) if (b.get("accepted") or 0) > 0
    }
    for sid, suite in suites.items():
        reserve(
            "suite",
            sid,
            digest([suite.get(k) for k in ("created", "group", "route", "copyOf")]),
        )
        fingerprint = digest(
            [
                suite.get(k)
                for k in (
                    "version",
                    "name",
                    "standard",
                    "standardVersion",
                    "profile",
                    "rows",
                )
            ]
        )
        reserve("version:" + str(suite.get("version")), sid, fingerprint)
        if (
            sid in locked
            or c.execute(
                "SELECT 1 FROM work_frozen WHERE kind='lock' AND obj=?", (sid,)
            ).fetchone()
        ):
            reserve("lock", sid, fingerprint)
    for rid, run in runs.items():
        reserve(
            "run",
            rid,
            digest(
                [
                    run.get(k)
                    for k in (
                        "suiteId",
                        "identity",
                        "importId",
                        "importedAt",
                        "values",
                        "raw",
                        "name",
                        "caseId",
                        "metricProvenance",
                    )
                ]
            ),
        )
        if run.get("identity"):
            # May include a user-supplied external ID. Never store it in an audit record.
            reserve("run-key", digest(run["identity"]), rid)
    for batch in state.get("imports", []):
        reserve("batch", batch["id"], digest(batch))


def ensure_business(c, wid):
    c.execute(
        "CREATE TABLE IF NOT EXISTS work_identity(singleton INTEGER PRIMARY KEY CHECK(singleton=1),wid TEXT NOT NULL)"
    )
    c.execute("INSERT OR IGNORE INTO work_identity VALUES(1,?)", (wid,))
    if c.execute("SELECT wid FROM work_identity").fetchone()[0] != wid:
        raise RuntimeError("团队身份与业务库不匹配")
    c.execute("""CREATE TABLE IF NOT EXISTS work_owners(obj TEXT,kind TEXT,version TEXT,actor TEXT,name TEXT,login TEXT,
                 PRIMARY KEY(obj,kind,version))""")
    c.execute(
        """CREATE TABLE IF NOT EXISTS work_frozen(kind TEXT,obj TEXT,signature TEXT,PRIMARY KEY(kind,obj))"""
    )
    c.execute("""CREATE TABLE IF NOT EXISTS work_receipts(epoch INTEGER,actor TEXT,op TEXT,request TEXT,signature TEXT,
                 result TEXT,at REAL,PRIMARY KEY(epoch,actor,op,request))""")
    c.execute(
        """CREATE TABLE IF NOT EXISTS work_tickets(token TEXT PRIMARY KEY,signature TEXT,expires REAL,parent TEXT)"""
    )
    c.execute("""CREATE TABLE IF NOT EXISTS work_event_info(seq INTEGER PRIMARY KEY AUTOINCREMENT,event TEXT UNIQUE,
                 epoch INTEGER,restore_epoch INTEGER,parent TEXT)""")
    c.execute("""CREATE TRIGGER IF NOT EXISTS work_expiry AFTER DELETE ON team_events
              BEGIN DELETE FROM work_event_info WHERE event=OLD.id; END""")
    c.execute(
        """CREATE TABLE IF NOT EXISTS work_objects(event TEXT,obj TEXT,PRIMARY KEY(event,obj))"""
    )
    c.execute(
        "CREATE INDEX IF NOT EXISTS work_objects_lookup ON work_objects(obj COLLATE NOCASE,event)"
    )
    c.execute("""CREATE TRIGGER IF NOT EXISTS team_object_expiry AFTER DELETE ON team_events
              BEGIN DELETE FROM work_objects WHERE event=OLD.id; END""")
    # The function is installed only on a validated named command connection. A stale binary
    # or another store sharing this DB has no such function, and therefore cannot write.
    for table in (
        "workspace_meta",
        "test_suites",
        "runs",
        "import_batches",
        "baseline_active",
        "scene_advice_versions",
        "scene_limit_versions",
    ):
        for verb in ("INSERT", "UPDATE", "DELETE"):
            c.execute(f"""CREATE TRIGGER IF NOT EXISTS team_{table}_{verb} BEFORE {verb} ON {table}
                          WHEN lab_team_command()<>1 BEGIN SELECT RAISE(ABORT,'named workspace'); END""")


def update_workloads(before, state, data):
    """Rebuild legacy directory audit from validated diffs. No client audit is accepted."""
    fields(data, "workloadCatalog", "fixedPressureCatalog")
    old, new = before.get("workloadCatalog", {}), data["workloadCatalog"]
    state.update(data)
    events = []

    def add(action, ids):
        events.append(
            {
                "id": "CAT-" + uuid4().hex,
                "actor": "管理员",
                "action": action,
                "ids": sorted(ids),
                "at": now(),
                "source_type": "USER_INPUT",
                "reason": "",
            }
        )

    if old.get("dynamicDefaults", []) != new.get("dynamicDefaults", []):
        add("修改动态负载默认值", ["W07"])
    if old.get("tagsById") != new.get("tagsById"):
        a, b = old.get("tagsById", {}), new.get("tagsById", {})
        add(
            "修改负载标签",
            [key for key in a.keys() | b.keys() if a.get(key) != b.get(key)],
        )
    if old.get("deletedIds") != new.get("deletedIds"):
        add(
            "删除基础负载",
            set(new.get("deletedIds", [])) - set(old.get("deletedIds", [])),
        )
    if old.get("displayOrder") != new.get("displayOrder"):
        add("调整负载顺序", new.get("displayOrder", []))
    if old.get("disabled", []) != new.get("disabled", []):
        add("调整负载启停", set(old.get("disabled", [])) ^ set(new.get("disabled", [])))
    if old.get("definitions", []) != new.get("definitions", []):
        add(
            "更新负载定义",
            {d["id"] for d in new["definitions"][len(old.get("definitions", [])) :]},
        )
    if before.get(store.PRESSURE_CATALOG) != state.get(store.PRESSURE_CATALOG):
        add(
            "修改默认压力", [state[store.PRESSURE_CATALOG]["changes"][-1]["workloadId"]]
        )
    require(events, "没有负载变更")
    state.setdefault("audit", []).extend(events)
    return events


def append_prefix(state, evidence):
    fields(evidence, "suiteId version file rows")
    suite = versioned(state, evidence)
    rows = evidence["rows"]
    require(isinstance(rows, list) and 0 < len(rows) <= len(suite["rows"]))
    by_name = {r["name"]: r for r in suite["rows"]}
    require(len({row["name"] for row in rows}) == len(rows), "请勿重复登记前缀证据")
    for row in rows:
        fields(row, "name prefix_ratio", "source")
        frozen = by_name.get(row["name"])
        require(
            frozen
            and frozen["phase"] != "纯D"
            and frozen.get("prefix_ratio") is None
            and governance.is_number(row["prefix_ratio"])
            and 0 <= row["prefix_ratio"] <= 1,
            "请核对历史前缀证据",
        )
    known = state.setdefault("prefixConfEvidence", [])
    old = next(
        (
            v
            for v in known
            if v["suiteId"] == suite["id"] and v["version"] == suite["version"]
        ),
        None,
    )
    if old:
        n = len(old["rows"])
        require(rows[:n] == old["rows"] and len(rows) > n, "原前缀证据不可覆盖", 409)
        known.remove(old)
    known.append(evidence)
    return suite["id"]


def lifecycle(state, op, data):
    fields(data, "ids reason")
    ids, reason = strings(data["ids"]), governance.reason(data["reason"])
    if op == "govern/restore":
        require(len(ids) == 1)
        entry = find(state, "trash", ids[0])
        require(not entry.get("restoredAt"), "回收记录已恢复", 409)
        payload = entry["payload"]
        if entry["type"] == "suite":
            suite = payload["suite"]
            require(
                not any(
                    s["id"] == suite["id"] or s.get("name") == suite.get("name")
                    for s in state["suites"]
                ),
                "存在同名或同号的测试套",
                409,
            )
            state["suites"].append(deepcopy(suite))
        if entry["type"] == "publication":
            find(state, "results", payload["runId"])
        used = {r["id"] for r in state["results"]} | {
            r.get("identity") for r in state["results"] if r.get("identity")
        }
        for run in payload.get(
            "runs", [payload.get("run")] if payload.get("run") else []
        ):
            find(state, "suites", run["suiteId"])
            require(
                run["id"] not in used and run.get("identity") not in used,
                "结果已在当前工作区",
                409,
            )
            require(
                governance.FIELD in state or not run.get("published"),
                "旧版发布记录须先完成基线迁移",
            )
            state["results"].append(deepcopy(run))
        entry.update(restoredAt=now(), restoreReason=reason)
        return
    suite_mode = op == "govern/delete-suite"
    picked = [find(state, "suites" if suite_mode else "results", i) for i in ids]
    runs = (
        [r for r in state["results"] if r["suiteId"] in ids] if suite_mode else picked
    )
    affected = {r["id"] for r in runs}
    protected = active(state)
    for baseline in state.get(governance.FIELD, {}).get("active", []):
        protected.update((baseline.get("certificate") or {}).get("dependency", {}))
    require(not affected & protected, "请先处理活动基线和依赖", 409)
    if suite_mode:
        groups = {
            r.get("searchGroup")
            for s in picked
            for r in s["rows"]
            if r.get("searchGroup")
        }
        require(
            not any(
                r.get("inheritGroup") in groups
                for s in state["suites"]
                if s["id"] not in ids
                for r in s["rows"]
            ),
            "其他套仍在使用该摸高组",
            409,
        )
    for item in picked:
        payload = (
            {"suite": item, "runs": [r for r in runs if r["suiteId"] == item["id"]]}
            if suite_mode
            else {"run": item}
        )
        state.setdefault("trash", []).append(
            {
                "id": new_id(state, "DEL"),
                "type": "suite" if suite_mode else "run",
                "at": now(),
                "reason": reason,
                "restoredAt": None,
                "payload": payload,
            }
        )
    state["results"] = [r for r in state["results"] if r["id"] not in affected]
    if suite_mode:
        state["suites"] = [s for s in state["suites"] if s["id"] not in ids]


class Work:
    """One immutable team identity per SQLite workspace. Public workspaces never construct this class."""

    def __init__(self, team):
        self.package = None
        self._fingerprints = {}
        self._tag_namespace = uuid4().bytes
        self.team = team
        self.store = team.store
        with team.lock, closing(self.store.connect()) as c, c:
            ensure_events(c)
            c.execute("BEGIN IMMEDIATE")
            ensure_business(c, team.wid)

    def bind_package(self, dist):
        self.package = Path(dist)

    def _capabilities(self, p, admin):
        editor = (
            is_person(p)
            and p["role"] in ("engineer", "admin")
            and not p.get("control")
        )
        return {
            "role": p["role"],
            "epoch": p.get("epoch"),
            "restoreEpoch": self.team.restore_epoch,
            "edit": bool(editor),
            "read": True,
            "mine": is_person(p),
            "control": bool(p.get("control") and admin),
            "summary": bool(editor or p["role"] == "analyst" and p.get("export")),
            "sceneSummary": True,
        }

    def _member_tag(self, c, p, capabilities):
        # Check the exact persisted inputs in this read transaction. This includes
        # owner and lock changes even if the workspace revision has not advanced.
        # The opaque tag is only a validator, never a credential or a stored body.
        wid, revision, meta = c.execute(
            "SELECT i.wid,m.revision,CAST(m.payload AS BLOB) FROM work_identity i "
            "JOIN workspace_meta m ON i.singleton=m.singleton WHERE m.singleton=1"
        ).fetchone()
        if wid != self.team.wid:
            raise RuntimeError("团队身份与业务库不匹配")
        tag = sha256(self._tag_namespace)

        def add(raw):
            tag.update(len(raw).to_bytes(8, "big"))
            tag.update(raw)

        add(store.json_text([wid, revision, p["id"], capabilities]).encode())
        add(meta)
        for table in [name for _, name in store.TABLES] + ["baseline_active"]:
            add(table.encode())
            for (payload,) in c.execute(f"SELECT CAST(payload AS BLOB) FROM {table} ORDER BY position"):
                add(payload)
        for sql in ("SELECT obj,kind,version,name,login FROM work_owners ORDER BY rowid",
                    "SELECT obj FROM work_frozen WHERE kind='lock' ORDER BY obj"):
            add(sql.encode())
            for row in c.execute(sql):
                add(store.json_text(row).encode())
        return tag.hexdigest()

    def read(self, p, admin=False, publisher=False, comparison=True):
        result, _ = self._read(p, admin, publisher, comparison)
        return result

    def member_light(self, p, known_tag):
        permit(p["id"].startswith("member:") and p["role"] in ("engineer", "analyst"))
        return self._read(p, False, False, False, known_tag=known_tag)

    def member_dual(self, p, known_tag):
        """Send only the comparison when this member's exact light view is current."""
        permit(p["id"].startswith("member:") and p["role"] in ("engineer", "analyst"))
        return self._read(p, False, False, True, known_tag=known_tag)

    def _read(self, p, admin, publisher, comparison, *, known_tag=None):
        permit(can_read(p))
        if admin or publisher:
            permit(p["role"] == "admin")
        with self.team.lock, closing(self.store.connect()) as c, c:
            c.execute("BEGIN")
            capabilities = self._capabilities(p, admin)
            tag = None
            if known_tag is not None:
                tag = self._member_tag(c, p, capabilities)
                if not comparison and known_tag == tag:
                    return None, tag
            dual_only = comparison and tag is not None and known_tag == tag
            digests = {}
            rev, state = self.store.read(c, suite_digests=digests)
            current = {}
            result = projection(c, rev, state, admin or publisher, comparison,
                                previous=self._fingerprints, current=current, digests=digests,
                                dual_only=dual_only)
            self._fingerprints = current
            if dual_only:
                return result, tag
            result["workCapabilities"] = capabilities
            return result, None if comparison else tag

    def _failure(self, p, op, data, exc):
        exc.request_id = p.get("request_id")
        status = getattr(exc, "status", None)
        if status in (401, 403, 404) or isinstance(exc, store.ForbiddenChange):
            outcome = "拒绝"
        elif status == 409 or isinstance(exc, store.WorkspaceConflict):
            outcome = "冲突"
        else:
            outcome = "失败"
        try:
            with self.store.named_command() as c:
                _, state = self.store.read(c)
                links = related(state, p, data) if not op.startswith("audit/") else []
                audit_event(
                    c,
                    p,
                    action_name(op, data),
                    links,
                    outcome,
                    detail="访问受限" if outcome == "拒绝" else "操作未提交",
                )
        except Exception as error:
            raise Problem(
                "操作记录暂不可用，本次未提交", 503, "AUDIT_UNAVAILABLE"
            ) from error

    def govern(self, p, op, data, callback, *, verified=True):
        with self.team.lock:
            p = {**p, "restore_epoch": self.team.restore_epoch}
            try:
                permit(
                    is_person(p)
                    and p["role"] == "admin"
                    and op
                    in {
                        "baseline",
                        "scene-limits",
                        "scene-advice",
                        "config-catalog",
                        "backup",
                        "restore",
                    }
                )
                if op in ("restore", "backup", "config-catalog"):
                    permit(p.get("control"))
                preview = op == "baseline" and data.get("action") == "preview"
                if not verified or (not preview and not p.get("verified")):
                    raise Problem("请完成管理员身份复核", 403, "STEP_UP_REQUIRED")
                with self.store.named_command() as c:
                    revision, before = self.store.read(c)
                    links = related(before, p, data)
                    if op == "restore":
                        self._restore_guard(c, before, data.get("workspace"))
                    result = callback()
                    if preview:
                        audit_event(
                            c,
                            p,
                            action_name(op, data),
                            links,
                            module="治理",
                            before=f"工作区 {revision}",
                        )
                        return result
                    after_revision, _after = self.store.read(c)
                    if op == "baseline" and after_revision == revision:
                        return result
                    if op == "restore":
                        c.execute("DELETE FROM work_tickets")
                    audit_event(
                        c,
                        p,
                        action_name(op, data),
                        links,
                        module="治理",
                        before=f"工作区 {revision}",
                        after=f"工作区 {after_revision}",
                    )
                    return result
            except Exception as exc:
                self._failure(p, op, data, exc)
                raise

    @staticmethod
    def _restore_guard(c, before, incoming):
        require(isinstance(incoming, dict), "工作区备份无效")
        archive_objects(c, before)
        archive_objects(c, incoming)
        require(
            active(incoming) <= active(before),
            "恢复不能直接重新发布基线，请先移除过期发布状态",
            409,
        )
        approved = {
            r["runId"]: r for r in before.get(governance.FIELD, {}).get("active", [])
        }
        for entry in incoming.get(governance.FIELD, {}).get("active", []):
            require(
                approved.get(entry["runId"]) == entry,
                "恢复不能覆盖活动基线或其证据",
                409,
            )
        # A workspace restore may not re-attribute an existing ID, unlock a suite
        # that accepted results, or overwrite an immutable imported measurement.
        prior_runs = store.records(before, "results")
        prior_suites = store.records(before, "suites")
        for entry in before.get("trash", []):
            payload = entry.get("payload", {})
            if payload.get("suite"):
                prior_suites.setdefault(payload["suite"]["id"], payload["suite"])
            for run in [*payload.get("runs", []), payload.get("run")]:
                if run:
                    prior_runs.setdefault(run["id"], run)
        for suite in incoming.get("suites", []):
            previous = prior_suites.get(suite["id"])
            if previous:
                require(
                    all(
                        suite.get(k) == previous.get(k)
                        for k in ("created", "group", "route")
                    )
                    and (
                        suite["id"] not in store.locked_suite_ids(before)
                        or store.config_fingerprint(previous)
                        == store.config_fingerprint(suite)
                    ),
                    "恢复会覆盖原有身份或已锁定的配置",
                    409,
                )
        for run in incoming.get("results", []):
            previous = prior_runs.get(run["id"])
            require(
                not previous
                or all(
                    previous.get(k) == run.get(k)
                    for k in (
                        "suiteId",
                        "identity",
                        "importId",
                        "importedAt",
                        "values",
                        "raw",
                        "name",
                        "caseId",
                    )
                ),
                "恢复不能覆盖已有结果",
                409,
            )
        incoming["seq"] = max(incoming.get("seq", 0), before["seq"])

    def handle(self, p, op, data):
        with self.team.lock:
            p = {**p, "restore_epoch": self.team.restore_epoch}
            try:
                require(isinstance(data, dict))
                permit(can_read(p))
                if op in ("state", "capabilities"):
                    return self.read(p)
                if op.startswith("audit/"):
                    return self._audit(p, op, data)
                if op.startswith("exports/"):
                    authorize_export(p, data.get("kind"))
                elif op.startswith("govern/"):
                    permit(is_person(p) and p["role"] == "admin" and p.get("control"))
                    if not p.get("verified"):
                        raise Problem("请完成管理员身份复核", 403, "STEP_UP_REQUIRED")
                else:
                    permit(
                        is_person(p)
                        and p["role"] in ("engineer", "admin")
                        and not p.get("control")
                        and op.startswith(("suites/", "imports/", "process/"))
                    )
                permit(op in ACTIONS)
                with self.store.named_command() as c:
                    return self._command(c, p, op, deepcopy(data))
            except Exception as exc:
                self._failure(p, op, data, exc)
                if isinstance(
                    exc, (Problem, store.InvalidWorkspace, store.WorkspaceConflict)
                ):
                    raise
                if isinstance(
                    exc,
                    (
                        TypeError,
                        ValueError,
                        KeyError,
                        OverflowError,
                        AttributeError,
                        IndexError,
                    ),
                ):
                    error = Problem("请核对业务参数、配置目录或冻结版本", 422)
                else:
                    error = Problem(
                        "工作台暂不可用，本次未提交", 503, "WORK_UNAVAILABLE"
                    )
                error.request_id = p.get("request_id")
                raise error from exc

    def _command(self, c, p, op, data):
        expected = data.pop("revision", None)
        key = data.pop("requestId", None)
        require(
            type(expected) is int
            and isinstance(key, str)
            and re.fullmatch("[a-zA-Z0-9_-]{8,100}", key),
            "缺少工作区修订号或请求编号",
        )
        epoch = self.team.restore_epoch
        signature = digest([expected, data])
        receipt = (epoch, p["id"], op, key)
        old = c.execute(
            "SELECT signature,result FROM work_receipts WHERE epoch=? AND actor=? AND op=? AND request=?",
            receipt,
        ).fetchone()
        if old:
            require(old[0] == signature, "请求编号已用于不同内容", 409)
            reply = json.loads(old[1])
            if reply.get("suiteIds") or reply.get("runIds"):
                _, latest = self.store.read(c)
                require(
                    set(reply.get("suiteIds", []))
                    <= store.records(latest, "suites").keys()
                    and set(reply.get("runIds", []))
                    <= store.records(latest, "results").keys(),
                    "之前的操作已完成，相关对象不再可用",
                    409,
                )
            return reply
        rev, before = self.store.read(c)
        require(rev == expected, "工作区已经更新，请刷新后重新核对", 409)
        # A note changes only two top-level fields in a single suite. Share
        # immutable rows with the transaction snapshot until it closes.
        if op == "suites/note":
            state = {**before, "suites": list(before["suites"])}
        else:
            state = deepcopy(before)
        c.execute("DELETE FROM work_tickets WHERE expires<=?", (time.time(),))
        c.execute("DELETE FROM work_receipts WHERE at<=?", (time.time() - 180 * 86400,))
        action = ACTIONS[op]
        links = related(before, p, data)
        details = {"before": f"工作区 {rev}"}
        result, bindings = {}, {}
        pre_tag = None
        changed = True
        admin = op.startswith("govern/")
        if op == "imports/decode-failure":
            fields(data, "suiteId version code")
            versioned(before, data)
            require(data["code"] in ("format", "size"))
            details.update(
                outcome="失败",
                detail="客户端文件格式校验失败"
                if data["code"] == "format"
                else "客户端文件超过大小限制",
            )
            changed = False
        elif op.startswith(("exports/", "imports/")):
            issuing = op in ("exports/issue", "imports/commit")
            ticket = data.pop("ticket", None)
            scope = digest(
                [
                    self.team.wid,
                    epoch,
                    p["id"],
                    p.get("session"),
                    p.get("epoch"),
                    p["role"],
                    rev,
                    op.split("/")[0],
                    data,
                ]
            )
            if issuing:
                require(isinstance(ticket, str), "请先完成预检")
                saved = c.execute(
                    "SELECT parent FROM work_tickets WHERE token=? AND signature=? AND expires>?",
                    (ticket, scope, time.time()),
                ).fetchone()
                require(
                    saved is not None,
                    "预检已失效，或选区、文件、身份发生变化，请重新预检",
                    409,
                )
                c.execute("DELETE FROM work_tickets WHERE token=?", (ticket,))
                details["detail"] = "预检 " + saved[0]
                details["parent_id"] = saved[0]
            if op.startswith("imports/"):
                batch, runs = parse_import(before, state, data, self.package)
                require(
                    not any(
                        c.execute(
                            "SELECT 1 FROM work_frozen WHERE kind='run-key' AND obj=?",
                            (digest(run["identity"]),),
                        ).fetchone()
                        for run in runs
                    ),
                    "该执行编号已有保留记录",
                    409,
                )
                result["count"] = len(runs)
                if not issuing:
                    result["rows"] = [
                        {
                            "index": r["rowIndex"],
                            "caseId": r["caseId"],
                            "accepted": True,
                            "slo": r["slo"],
                        }
                        for r in runs
                    ]
                changed = issuing
                if issuing:
                    links = [batch["suiteId"], batch["id"], *(r["id"] for r in runs)]
                    for oid in links[1:]:
                        owner(c, p, oid, "import")
                    result.update(batchId=batch["id"], runIds=links[2:])
            else:
                ids = export_scope(before, p, data)
                kind = data["kind"]
                details["detail"] = (kind + " · " + details.get("detail", "")).strip()
                result["count"] = len(ids)
                changed = issuing and kind in ("suite.conf", "suite.package")
                if issuing and kind in ("result.summary", "baseline.selection"):
                    result["csv"] = summary_csv(before, ids)
                if issuing and kind.startswith(("suite.", "result.")):
                    suite = versioned(state, data)
                    if changed:
                        suite.update(exported=True, exportedAt=now())
                    if kind == "suite.revision":
                        old = next(
                            r
                            for r in suite["revisions"]
                            if r["fromVersion"] == data["fromVersion"]
                        )
                        result["suite"] = suite_view(old["snapshot"])
                    elif kind == "result.full":
                        runs = store.records(state, "results")
                        result.update(
                            suite=suite_view(suite),
                            runs=[public_run(runs[rid]) for rid in ids],
                        )
                    elif kind.startswith("suite.") or kind in (
                        "result.sample",
                        "result.template",
                    ):
                        result["suite"] = suite_view(suite)
        elif op in ("govern/reconstruct-preview", "govern/reconstruct"):
            existing = next((s for s in before["suites"] if s.get("reconstructed")), None)
            samples, cases = package_samples(self.package)
            source_digest = digest([samples, {k: cases[k] for k in ("C03", "C11") if k in cases}])
            if op == "govern/reconstruct-preview":
                fields(data, "")
                require(bool(samples) or existing, "当前安装包未提供可归集的历史来源")
                audit_event(c, p, action, [], before=f"工作区 {rev}", after=f"工作区 {rev}")
                return {"revision": rev, "existing": existing["id"] if existing else None,
                        "sourceCount": len(samples), "cases": sorted({v[0]["case_id"] for v in samples.values()}),
                        "sourceDigest": source_digest}
            fields(data, "confirmed sourceDigest")
            require(data["confirmed"] is True and data["sourceDigest"] == source_digest,
                    "请先核对当前历史来源并确认重建", 409)
            require(not existing, "历史测试套已经存在", 409)
            require(bool(samples), "当前安装包未提供可归集的历史来源")
            suite = historical_suite(state, self.package, validated=(samples,cases))
            require(
                all(other["name"] != suite["name"] for other in before["suites"]),
                "重建套名称已使用",
                409,
            )
            state["suites"].append(suite)
            links = result["suiteIds"] = [suite["id"]]
            owner(c, p, suite["id"], "create")
        elif op in ("suites/create", "suites/copy", "suites/revise"):
            fields(
                data,
                {
                    "suites/create": "suites",
                    "suites/copy": "suites sourceId sourceVersion",
                    "suites/revise": "suites reason",
                }[op],
            )
            items = data["suites"]
            require(
                isinstance(items, list)
                and 1 <= len(items) <= 2
                and len({x["route"] for x in items}) == len(items),
                "请选择一个或两个独立路径",
            )
            creating = op != "suites/revise"
            source = None
            if op == "suites/copy":
                source = find(before, "suites", data["sourceId"])
                require(
                    source["version"] == data["sourceVersion"],
                    "源套已更新，请重新复制",
                    409,
                )
            group = new_id(state, "CG") if creating else None
            ids, versions = [], []
            for item in items:
                if creating:
                    fields(
                        item,
                        "name route profile rows standard standardVersion",
                        "binding",
                    )
                    oid = new_id(state, "TS")
                    rows = frozen_rows(item, oid, "1.0")
                    profile = item["profile"]
                    require(
                        not profile.get("copyOf")
                        or profile["copyOf"] == data.get("sourceId"),
                        "复制来源不符",
                    )
                    profile.update(
                        copyOf=data.get("sourceId"), paths=[i["route"] for i in items]
                    )
                    suite = {
                        "id": oid,
                        "created": now(),
                        "group": group,
                        "version": "1.0",
                        "name": item["name"],
                        "route": item["route"],
                        "standard": item["standard"],
                        "standardVersion": item["standardVersion"],
                        "exported": False,
                        "copyOf": data.get("sourceId"),
                        "rows": rows,
                        "profile": profile,
                        "validation": {"errors": [], "warnings": [], "pending": []},
                    }
                    state["suites"].append(suite)
                    owner(c, p, oid, "create")
                else:
                    require(
                        not c.execute(
                            "SELECT 1 FROM work_frozen WHERE kind='lock' AND obj=?",
                            (item.get("suiteId"),),
                        ).fetchone(),
                        "原测试套已永久锁定，请复制",
                        409,
                    )
                    suite = revise(before, item, governance.reason(data["reason"]))
                    oid = suite["id"]
                    if ids:
                        require(
                            group
                            and suite["group"] == group
                            and not any(
                                r.get("inheritGroup") for s in items for r in s["rows"]
                            ),
                            "联动测试套关系已变化",
                            409,
                        )
                    group = suite.get("group")
                    state["suites"][
                        before["suites"].index(find(before, "suites", oid))
                    ] = suite
                    owner(c, p, oid, "revise", suite["version"])
                    versions.append(item["version"])
                    changes = suite["revisions"][-1]["changes"]
                    values = [
                        f"{v['field'].split(' / ')[-1]} {v.get('before')} → {v.get('after')}"
                        for v in changes
                        if v["field"].split(" / ")[-1]
                        in (
                            "input_len",
                            "output_len",
                            "ttft",
                            "tpot",
                            "data_num",
                            "concurrency",
                            "request_rate",
                        )
                        and all(
                            type(v.get(k)) in (float, int, type(None))
                            for k in ("before", "after")
                        )
                    ]
                    details["detail"] = (
                        details.get("detail", "")
                        + f"{oid} 变更 {len(changes)} 项 "
                        + "，".join(values[:5])
                    )
                if suite["standard"] == "Unified":
                    case_index = store.workload_case_index(
                        before.get("workloadCatalog", {})
                    )
                    require(
                        all(
                            row["case_id"] in case_index
                            and row.get("workloadId", case_index[row["case_id"]])
                            == case_index[row["case_id"]]
                            for row in suite["rows"]
                        ),
                        "标准评价点或基础负载无效",
                    )
                if item.get("binding"):
                    bindings[oid] = item["binding"]
                ids.append(oid)
            links = list(dict.fromkeys([*ids, *links]))
            result["suiteIds"] = ids
            if source:
                details.update(
                    before="源套 " + source["id"],
                    after="新套 " + "、".join(ids),
                    detail="复制方向 · " + source["id"] + " → " + "、".join(ids),
                )
            elif not creating:
                details.update(
                    before="、".join(versions),
                    after="、".join(
                        find(state, "suites", oid)["version"] for oid in ids
                    ),
                )
        elif op == "suites/note":
            # The optional flag is part of the replay signature above.
            sync = "syncNote" in data
            if sync:
                require(data.pop("syncNote") is True)
            fields(data, "suiteId version remark")
            original = versioned(before, data)
            require(
                isinstance(data["remark"], str) and len(data["remark"]) <= 500,
                "备注最多 500 字",
            )
            suite = dict(original, remark=data["remark"], remarkUpdatedAt=now())
            state["suites"][before["suites"].index(original)] = suite
            if sync and p["role"] == "engineer" and p["id"].startswith("member:"):
                pre_tag = self._member_tag(c, p, self._capabilities(p, False))
                meta_sql = "SELECT CAST(payload AS BLOB) FROM workspace_meta WHERE singleton=1"
                prior_meta = c.execute(meta_sql).fetchone()
                prior_changes = c.total_changes
                expected_suite = store.json_text(suite)
        elif op == "process/save":
            fields(data, "runIds")
            for rid in strings(data["runIds"]):
                run = find(state, "results", rid)
                require(
                    run.get("publicationKind") == "process"
                    and not run.get("published")
                    and rid not in active(state),
                    "只能保存未发布的摸高过程",
                )
                run["processSavedAt"] = now()
        elif op == "govern/workloads":
            changes = update_workloads(before, state, data)
            links = sorted({key for change in changes for key in change["ids"]})
            details["detail"] = "、".join(change["action"] for change in changes)
        elif op == "govern/prefix":
            fields(data, "evidence")
            links = [append_prefix(state, data["evidence"])]
        elif admin:
            lifecycle(state, op, data)
            if op == "govern/restore":
                entry = find(state, "trash", data["ids"][0])
                payload = entry["payload"]
                links = [
                    entry["id"],
                    *related(
                        state,
                        p,
                        {
                            "suiteId": (payload.get("suite") or {}).get("id"),
                            "runId": (payload.get("run") or {}).get("id")
                            or payload.get("runId"),
                        },
                    ),
                ]
        else:
            permit(False)

        if changed:
            # Only the server-built historical design can preserve unknown controls.
            full = admin
            submitted = store.snapshot(rev, state, full)["workspace"]
            for field in ("configCatalog", "configCatalogBindings", governance.FIELD):
                submitted.pop(field, None)
            response = self.store.save(
                rev,
                submitted,
                admin=full,
                bindings=bindings,
                actor="管理员" if admin else None,
                _command_snapshot=(c, before),
            )
            rev = response["revision"]
            if pre_tag is not None:
                # Send a two-field delta only when the sole writes were the
                # exact requested suite and the revision. Otherwise reread.
                if not (
                    rev == expected + 1
                    and c.total_changes == prior_changes + 2
                    and c.execute(meta_sql).fetchone() == prior_meta
                    and c.execute("SELECT payload FROM test_suites WHERE id=?", (suite["id"],)).fetchone()
                    == (expected_suite,)
                ):
                    pre_tag = None
        result["revision"] = rev
        details.setdefault("after", f"工作区 {rev}")
        if admin:
            details["module"] = "治理"
        parent = audit_event(c, p, action, links, **details)
        if op in ("exports/preview", "imports/preview"):
            result["ticket"] = secrets.token_urlsafe(32)
            c.execute(
                "INSERT INTO work_tickets VALUES(?,?,?,?)",
                (result["ticket"], scope, time.time() + 600, parent),
            )
        # Never store a downloaded document, measurement rows or an export capability in a receipt.
        if changed and op != "exports/issue":
            c.execute(
                "INSERT INTO work_receipts VALUES(?,?,?,?,?,?,?)",
                (*receipt, signature, store.json_text(result), time.time()),
            )
        # Validators are process-local; never persist them in the receipt.
        if pre_tag is not None:
            result["noteSync"] = {
                "before": pre_tag,
                "after": self._member_tag(c, p, self._capabilities(p, False)),
                "id": suite["id"],
                "version": suite["version"],
                "remarkUpdatedAt": suite["remarkUpdatedAt"],
            }
        return result

    def _audit(self, p, op, data):
        permit(is_person(p))
        all_users = p["role"] == "admin" and p.get("control") and op != "audit/mine"
        permit(
            op in ("audit/mine", "audit/detail") or (op == "audit/list" and all_users)
        )
        detail = op == "audit/detail"
        if detail:
            fields(data, "id")
        else:
            fields(data, "", "q module outcome actor object request cursor")
        require(
            all(isinstance(v, str) and len(v) <= 180 for v in data.values()),
            "检索条件无效",
        )
        filters = {
            k: v.strip().casefold()
            for k, v in data.items()
            if k != "cursor" and v.strip()
        }
        cursor = data.get("cursor")
        signature = digest(
            [
                p["id"],
                p.get("session"),
                p.get("epoch"),
                self.team.restore_epoch,
                op,
                filters,
            ]
        )
        with self.store.named_command() as c, closing(self.team.connect()) as private:
            c.row_factory = sqlite3.Row
            cutoff = int(time.time()) - 180 * 86400
            c.execute("DELETE FROM work_tickets WHERE expires<=?", (time.time(),))
            pagination = None
            if cursor:
                token = c.execute(
                    "SELECT parent FROM work_tickets WHERE token=? AND signature=?",
                    (cursor, signature),
                ).fetchone()
                require(token, "列表已更新，请重新检索", 409)
                last, watermarks = json.loads(token[0])
                pagination = tuple(last)
            if all_users and not cursor:
                audit_event(
                    c,
                    p,
                    "查阅全员日志详情" if detail else "查询全员日志",
                    [],
                    module="安全",
                )
            if not cursor:
                watermarks = [
                    db.execute(
                        "SELECT COALESCE(MAX(rowid),0) FROM team_events"
                    ).fetchone()[0]
                    for db in (c, private)
                ]
            query, args = "SELECT *,rowid AS seq FROM team_events WHERE at>?", [cutoff]
            if not all_users:
                query += " AND actor=?"
                args.append(p["id"])
            if detail:
                query += " AND id=?"
                args.append(data["id"])
            events = {}
            for source, high in zip((c, private), watermarks):
                sql, params = query + " AND rowid<=?", [*args, high]
                if source is c and filters.get("object"):
                    sql += " AND id IN (SELECT event FROM work_objects WHERE obj=? COLLATE NOCASE)"
                    params.append(filters["object"])
                for row in source.execute(sql, params):
                    record = dict(row)
                    record["links"] = json.loads(record["links"])
                    # Redact *before* filtering, counting, cursors and direct detail lookup.
                    if p["role"] == "visitor" and record["module"] in (
                        "AI",
                        "模型",
                        "费用",
                        "用量",
                    ):
                        record = {
                            k: record[k] for k in ("id", "at", "module", "outcome")
                        }
                        record.update(action="AI 操作", links=[])
                    if not detail and not matches(record, filters):
                        continue
                    events[record["id"]] = record
            if detail:
                require(events, "操作记录不可用", 404)
                record = next(iter(events.values()))
                if "actor" in record:
                    info = c.execute(
                        """SELECT epoch,restore_epoch,parent FROM work_event_info WHERE event=?""",
                        (record["id"],),
                    ).fetchone()
                    if info:
                        record.update(dict(info))
                record.pop("seq", None)
                return {"event": record}
            ordered = sorted(
                events.values(),
                key=lambda x: (x["at"], x.get("seq", 0), x["id"]),
                reverse=True,
            )
            remaining = [
                r
                for r in ordered
                if pagination is None
                or (r["at"], r.get("seq", 0), r["id"]) < pagination
            ]
            rows, more = remaining[:30], ""
            if len(remaining) > len(rows):
                more = secrets.token_urlsafe(24)
                c.execute(
                    "INSERT INTO work_tickets VALUES(?,?,?,?)",
                    (
                        more,
                        signature,
                        time.time() + 600,
                        store.json_text(
                            [
                                [
                                    rows[-1]["at"],
                                    rows[-1].get("seq", 0),
                                    rows[-1]["id"],
                                ],
                                watermarks,
                            ]
                        ),
                    ),
                )
            for row in rows:
                row.pop("seq", None)
            return {"rows": rows, "total": len(ordered), "cursor": more}


def matches(row, filters):
    def includes(keys, text):
        return any(text in str(row.get(k, "")).casefold() for k in keys)

    if any(
        v and v != row.get(k, "").casefold()
        for k, v in filters.items()
        if k in ("module", "outcome")
    ):
        return False
    if filters.get("actor") and not includes(
        ("actor", "name", "login"), filters["actor"]
    ):
        return False
    if filters.get("request") and not includes(("request_id",), filters["request"]):
        return False
    if filters.get("object") and filters["object"] not in {
        str(x).casefold() for x in [row.get("obj"), *row.get("links", [])] if x
    }:
        return False
    return not filters.get("q") or includes(
        (
            "action",
            "obj",
            "links",
            "actor",
            "name",
            "login",
            "request_id",
            "before_value",
            "after_value",
            "detail",
        ),
        filters["q"],
    )
