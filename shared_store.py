"""SQLite storage for the single-operator shared Performance LAB workspace."""
from contextlib import closing
from copy import deepcopy
from datetime import datetime, timezone
from decimal import Decimal
import json
import math
from pathlib import Path
import re
import sqlite3
from uuid import uuid4

import baseline_governance as governance
from config_catalog import (edit_catalog, merge_bindings, project_catalog,
                            validate_catalog, validate_saved_bindings)

TABLES = (("suites", "test_suites"), ("results", "runs"), ("imports", "import_batches"))
ROUTES = {"ASCEND_NATIVE", "MA_SERVICE"}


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


def pressure_initial(key):
    return (8, 1, 0) if key == "W07" else (128, 32, 0)


def valid_target(value, scale=1):
    return type(value) in (float, int) and 0 < value <= 1.7976931348623157e308 / scale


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
    return {"revision": revision, "workspace": state, "lockedSuites": locked_suite_ids(workspace)}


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
    """Serialize the existing canonical105 configuration fingerprint input."""
    if isinstance(value, dict):
        def key_order(key):
            if re.fullmatch(r"0|[1-9][0-9]{0,9}", key) and int(key) < 4294967295:
                return (0, int(key))
            return (1, key.encode("utf-16-be", "surrogatepass"))

        return "{" + ",".join(json_text(key) + ":" + javascript_json(value[key])
                              for key in sorted(value, key=key_order)) + "}"
    if isinstance(value, list):
        return "[" + ",".join(javascript_json(item) for item in value) + "]"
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
    for char in canonical:
        code = ord(char)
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
            """)
            meta = {key: value for key, value in empty_workspace().items()
                    if key not in {"suites", "results", "imports"}}
            connection.execute("INSERT OR IGNORE INTO workspace_meta VALUES (1, 0, ?)", (json_text(meta),))

    def connect(self):
        connection = sqlite3.connect(self.path, timeout=8)
        connection.execute("PRAGMA foreign_keys=ON")
        return connection

    @staticmethod
    def read(connection):
        revision, payload = connection.execute(
            "SELECT revision,payload FROM workspace_meta WHERE singleton=1").fetchone()
        state = json.loads(payload)
        for key, table in TABLES:
            state[key] = [json.loads(row[0]) for row in connection.execute(
                f"SELECT payload FROM {table} ORDER BY position")]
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
        old_runs = records(previous, "results")
        old_suites = records(previous, "suites")
        old_batches = records(previous, "imports")
        for key, table, old in (("results", "runs", old_runs), ("suites", "test_suites", old_suites),
                                ("imports", "import_batches", old_batches)):
            connection.executemany(f"DELETE FROM {table} WHERE id=?",
                                   ((record_id,) for record_id in old.keys() - records(state, key).keys()))
        for key, table in TABLES:
            if key == "results":
                connection.executemany("""
                    INSERT INTO runs (id,suite_id,position,payload) VALUES (?,?,?,?)
                    ON CONFLICT(id) DO UPDATE SET suite_id=excluded.suite_id,
                      position=excluded.position,payload=excluded.payload
                """, ((row["id"], row["suiteId"], pos, json_text(row))
                      for pos, row in enumerate(state.get(key, []))))
            else:
                connection.executemany(f"""
                    INSERT INTO {table} (id,position,payload) VALUES (?,?,?)
                    ON CONFLICT(id) DO UPDATE SET position=excluded.position,payload=excluded.payload
                """, ((row["id"], pos, json_text(row)) for pos, row in enumerate(state.get(key, []))))
        metadata = {key: value for key, value in state.items() if key not in {"suites", "results", "imports"}}
        if governance.FIELD in state:
            baseline = state[governance.FIELD]
            metadata[governance.FIELD] = {key: value for key, value in baseline.items() if key != "active"}
            connection.execute("DELETE FROM baseline_active")
            try:
                connection.executemany("INSERT INTO baseline_active VALUES (?, ?, ?, ?)",
                                       ((entry["key"], entry["runId"], pos, json_text(entry))
                                        for pos, entry in enumerate(baseline["active"])))
            except sqlite3.IntegrityError as error:
                raise WorkspaceConflict("同一核心配置或 Run 已有活动代表") from error
        connection.execute("UPDATE workspace_meta SET revision=?,payload=? WHERE singleton=1",
                           (revision, json_text(metadata)))

    def save(self, expected, submitted, admin=False, seed=False, *, publisher=False, restore=False, bindings=None):
        if type(expected) is not int or expected < 0:
            raise InvalidWorkspace("工作区修订号无效")
        if restore and not admin:
            raise ForbiddenChange("工作区恢复仅限管理员入口")
        if not isinstance(submitted, dict):
            raise InvalidWorkspace("工作区格式无效")
        proposed = {} if bindings is None else bindings
        with closing(self.connect()) as connection, connection:
            connection.execute("BEGIN IMMEDIATE")
            revision, previous = self.read(connection)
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
            if not (seed or restore):
                # A fallback can read the new defaults, but must never revise or discard them.
                def w07_defaults(state):
                    return (state.get("workloadCatalog", {}).get("dynamicDefaults", []),
                            [v for v in state.get(PRESSURE_CATALOG, {}).get("changes", [])
                             if v["workloadId"] == "W07"])

                if w07_defaults(previous) != w07_defaults(submitted):
                    raise InvalidWorkspace("兼容回退期间 W07 默认值只读")
                old_suites = records(previous, "suites")
                for suite in submitted["suites"]:
                    prior = old_suites.get(suite["id"])
                    if (prior and any(row.get("sloSource") for row in prior["rows"])
                            and any(prior.get(k) != suite.get(k) for k in ("profile", "rows", "route", "version"))):
                        raise ForbiddenChange("兼容回退期间新版冻结配置不可修订")
                guard_pressure_change(previous, submitted, admin)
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
                if updated:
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
                governance.prepare_restore(previous, state)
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
            self.write(connection, revision + 1, state, previous)
            return snapshot(revision + 1, state, admin, publisher)

    def baseline(self, request, *, admin=False, publisher=False):
        if not (admin or publisher):
            raise ForbiddenChange("基线操作仅限本机授权入口")
        action = request.get("action")
        if action not in ("preview", "commit"):
            raise InvalidWorkspace("基线操作类型无效")
        actor = "本机管理员" if admin else "本机发布端"
        try:
            with closing(self.connect()) as connection, connection:
                connection.execute("BEGIN IMMEDIATE" if action == "commit" else "BEGIN")
                revision, previous = self.read(connection)
                if action == "preview":
                    return {"revision": revision, **governance.plan(previous, request, admin=admin)}
                receipt = governance.prior_receipt(previous, request, actor)
                if receipt:
                    return {**snapshot(revision, previous, admin, publisher), "receipt": receipt}
                if type(request.get("revision")) is not int or request["revision"] != revision:
                    raise WorkspaceConflict("工作区已更新，请重新预览基线")
                state = deepcopy(previous)
                receipt = governance.execute(state, request, admin=admin)
                self.write(connection, revision + 1, state, previous)
                return {**snapshot(revision + 1, state, admin, publisher), "receipt": receipt}
        except governance.BaselineConflict as error:
            raise WorkspaceConflict(str(error)) from error
        except governance.BaselineForbidden as error:
            raise ForbiddenChange(str(error)) from error

    def change_catalog(self, expected, change):
        if type(expected) is not int or expected < 0:
            raise InvalidWorkspace("工作区修订号无效")
        with closing(self.connect()) as connection, connection:
            connection.execute("BEGIN IMMEDIATE")
            revision, previous = self.read(connection)
            if expected != revision:
                raise WorkspaceConflict("工作区已更新，请刷新目录后重试")
            catalog, event = edit_catalog(previous, change)
            if event is None:
                return snapshot(revision, previous, True)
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
