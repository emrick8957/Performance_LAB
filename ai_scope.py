"""Read-only material for LAB AI. Never trust client metrics or client scope."""

import hashlib
import json
import math
import statistics
from collections import defaultdict
from contextlib import closing

from dual_path_projection import SHORT_LOAD, projection, short_load
from shared_store import config_fingerprint, scene_topology_valid


class AIError(Exception):
    def __init__(self, message, status=400):
        super().__init__(message)
        self.status = status


def require(ok, message="分析参数不完整，请重新选择。", status=400):
    if not ok:
        raise AIError(message, status)


def compact(obj):
    return json.dumps(obj, ensure_ascii=False, separators=(",", ":"), allow_nan=False)


def digest(obj):
    return hashlib.sha256(compact(obj).encode()).hexdigest()


def number(x):
    if isinstance(x, bool) or x is None:
        return None
    try:
        n = float(str(x).strip().replace(",", ""))
        if math.isfinite(n) and n >= 0:
            return int(n) if n.is_integer() else n
    except (ValueError, OverflowError):
        pass
    return None


# Corresponds to METRICS8. Only the explicit field allow-list crosses the provider boundary.
METRICS = {
    "ain": ("actual_input", "平均输入 Token"),
    "aout": ("actual_output", "平均输出 Token"),
    "n": ("total_req", "实际总请求数"),
    "c": ("max_concurrency", "最大并发数"),
    "sysc": ("system_concurrency", "平均系统并发"),
    "rate": ("request_rate", "请求发送速率 req/s，0 保留，区别于成功吞吐"),
    "ttft": ("ttft_avg", "首 Token 平均时延 ms"),
    "ttft90": ("ttft_p90", "请求级首 Token 时延 P90 ms"),
    "tpot": ("tpot_avg", "每输出 Token 平均时延 ms"),
    "tpot90": ("tpot_p90", "每输出 Token 时延 P90 ms"),
    "time": ("e2e", "整批 E2E 时间 s，历史口径待核"),
    "in": ("input_tps", "系统输入吞吐 Token/s"),
    "out": ("output_tps", "系统输出吞吐 Token/s"),
    "total": ("total_tps", "E2E 总吞吐 Token/s，按原值"),
    "qps": ("qps", "成功请求吞吐 req/s"),
    "reqIn": ("input_token_throughput_avg", "单请求平均输入吞吐 Token/s，定义待核"),
    "reqOut": ("output_token_throughput_avg", "单请求平均输出吞吐 Token/s"),
    "prefill": ("prefill_token_throughput", "Prefill 阶段吞吐 Token/s"),
    "perin": ("input_tps_per_card", "单卡输入吞吐 Token/s/card"),
    "perout": ("output_tps_per_card", "单卡输出吞吐 Token/s/card"),
    "pertotal": ("e2e_tps_per_card", "单卡 E2E 吞吐 Token/s/card"),
    "success": ("success_rate", "请求成功率，0~1"),
    "joint": ("joint_slo_rate", "逐请求联合 SLO 达标率，0~1，不能用两个 P90 推断"),
    "actualcache": ("actual_cache_rate", "实测缓存复用率，0~1，区别于公共前缀比例"),
}
COMPARE = "perout out total pertotal ttft ttft90 tpot tpot90 time qps reqIn reqOut prefill perin".split()
HEAT = ("total", "ttft90", "tpot90", "qps", "pertotal", "out", "perout", "ttft", "tpot", "time")
AXES = ("input", "output", "prefix", "cards", "rate", "c")
DIMENSIONS = (
    "model",
    "version",
    "path",
    "device",
    "phase",
    "input",
    "output",
    "prefix",
    "n",
    "c",
    "rate",
    "g",
    "cards",
    "deploy",
    "batch",
)
NUMERIC = set(METRICS) | {"prefix", "input", "output", "g", "cards", "ttftGoal", "tpotGoal"}


def change(a, b):
    return None if a is None or not b else round((a / b - 1) * 100, 8)


def screening(row, ttft, tpot):
    if row.get("loadIssue"):
        return "待核"
    checks = []
    if row["phase"] != "纯D":
        checks.append((row["ttft90"], ttft or (row["ttftGoal"] or 0) * 1000))
    if row["phase"] != "纯P" and row["output"] != 1:
        checks.append((row["tpot90"], tpot or row["tpotGoal"]))
    valid = [value <= goal for value, goal in checks if value is not None and goal]
    if False in valid:
        return "超限"
    return "通过初筛" if valid and len(valid) == len(checks) else "待核"


def batch_labels(imports, runs, refs):
    """Only an import belonging to this suite proves a shared batch, as in scene selection."""
    owners = {b["id"]: b.get("suiteId") for b in imports}
    batches, labels = {}, {}
    for k, ref in refs.items():
        run = runs[k]
        source = run.get("importId")
        if source and run.get("suiteId") and owners.get(source) == run["suiteId"]:
            labels[k] = batches.setdefault(source, f"B{len(batches) + 1}")
        else:
            # Keep unknowns separate even when lab_slice groups by batch.
            labels[k] = "待核-" + ref
    return labels


def make_record(key, item, run, batch):
    require(
        all(issue == SHORT_LOAD for issue in item.get("issues", [])) and "load" in item and run.get("valid"),
        "记录缺少唯一的冻结执行依据，未发送。",
        409,
    )
    env = item["env"]
    load = item["load"]
    observed = run.get("values") or {}
    targets = item["targets"]
    row = dict(
        id=key,
        batch=batch,
        path="MA" if item["path"] == "MA_SERVICE" else "昇腾",
        kind=item["kind"],
        phase=load["phase"]["value"],
    )
    for field in ("model", "version", "device", "quant", "deploy"):
        row[field] = env.get(field)
    for field in ("p", "d", "pcards", "dcards", "context", "cards"):
        row[field] = number(env.get(field))
    if row["deploy"] == "PD混部":
        for field in ("p", "d", "pcards", "dcards"):
            row[field] = None
    row["parallel"] = item["optional"].get("parallel")
    row["product"] = item["optional"].get("product_combination")
    row["ttftGoal"] = number(targets.get("ttft"))
    row["tpotGoal"] = number(targets.get("tpot"))
    for k, (name, _) in METRICS.items():
        row[k] = number(observed.get(name))
    if SHORT_LOAD in item.get("issues", []) or short_load(row["n"], row["c"]):
        # Keep the original metrics available to history and ordinary diagnostics.
        row["loadIssue"] = SHORT_LOAD + "。仅供异常诊断，不得用于配对、容量、拐点或补测建议。"
    unavailable = []
    for field, name in (
        ("input", "input_len"),
        ("output", "output_len"),
        ("prefix", "prefix_ratio"),
        ("g", "prefix_num"),
        ("rate", "request_rate"),
    ):
        value = load[name]
        if value["status"] != "known":
            unavailable.append(field + "=" + value["status"])
        row[field] = number(value["value"]) if value["status"] == "known" else None
    pure_p, pure_d = row["phase"] == "纯P", row["phase"] == "纯D"
    for k in (["ttft", "ttft90"] if pure_d else []) + (
        ["tpot", "tpot90"] if pure_p or row["output"] == 1 else []
    ):
        row[k] = None
        unavailable.append(k + "=不适用")
    calculated = []
    for metric, cards in (
        ("in", "pcards" if pure_p else "cards"),
        ("out", "dcards" if pure_d else "cards"),
        ("total", "cards"),
    ):
        dst = "per" + metric
        if (pure_p and metric != "in") or (pure_d and metric != "out"):
            continue
        if row[dst] is None and row[metric] is not None and row[cards]:
            row[dst] = row[metric] / row[cards]
            calculated.append(dst + "=" + metric + "/" + cards)
    row["screen"] = screening(row, 0, 0)
    if unavailable:
        row["missing"] = unavailable
    if calculated:
        row["CALCULATED"] = calculated
    return row


def heat_view(intent, rows, refs):
    pairs = intent.get("pairs")
    require(isinstance(pairs, list) and pairs, "没有成对的选中记录，请返回普通对比。")
    mode = intent.get("scene")
    require(mode in ("path", "version", "model"))
    index = {r["id"]: r for r in rows}
    cells, used, coords = [], set(), set()
    signatures = set()
    series = set()
    for pair in pairs:
        require(isinstance(pair, list) and len(pair) == 2 and all(k in refs for k in pair))
        a, b = (index[refs[k]] for k in pair)
        require(not (a.get("loadIssue") or b.get("loadIssue")),
                "总请求数小于最大并发数，不能参与热力图配对。", 409)
        coord = (a["input"], a["c"])
        require(
            a != b and not used.intersection((a["id"], b["id"])) and coord not in coords,
            "热力图重复取样，未发送。",
        )
        require(
            a["kind"] == b["kind"] == "fixed"
            and a["input"] in [1024 << i for i in range(8)]
            and all(
                a[k] is not None and a[k] == b[k]
                for k in ("phase", "input", "output", "prefix", "n", "c", "rate", "device")
            )
            and all(a[k] == b[k] for k in ("p", "d"))
            and (not intent.get("sameG") or a["g"] is not None and a["g"] == b["g"]),
            "两侧的负载或设备条件不匹配。",
            409,
        )
        dimension = (
            "model"
            if a["model"] != b["model"] and a["path"] == b["path"]
            else "path"
            if a["model"] == b["model"] and a["path"] != b["path"]
            else "version"
            if a["model"] == b["model"] and a["path"] == b["path"] and a["version"] != b["version"]
            else None
        )
        require(mode == dimension, "配对类型已变化。", 409)
        signatures.add(tuple(r[k] for r in (a, b) for k in ("model", "path", "version", "device", "p", "d")))
        require(len(signatures) == 1, "多个方向或组合不能拼成同一张图。")
        require(a["c"] and a["n"] and a["output"] and 0 <= a["prefix"] <= 1)
        series.add((a["phase"], a["prefix"], a["rate"], a["n"] / a["c"]))
        require(len(series) == 1, "热力图需要同一工况，不能拼接多个系列。")
        coords.add(coord)
        used.update((a["id"], b["id"]))
        improve = {}
        for m in HEAT:
            v = change(a[m], b[m])
            improve[m] = -v if v is not None and m in ("ttft90", "tpot90", "ttft", "tpot", "time") else v
        cells.append(dict(id=f"P{len(cells) + 1:02d}", A=a["id"], B=b["id"], improvementPct=improve))
    tolerance = number(intent.get("tolerance", 1))
    require(tolerance is not None and tolerance <= 100)
    return dict(
        scene=mode,
        sameG=bool(intent.get("sameG")),
        pairs=cells,
        tolerancePct=tolerance,
        unpaired=[r["id"] for r in rows if r["id"] not in used],
        direction="A 相对 B，用 B 作分母。吞吐和 QPS 用变化率，时延取变化率相反数。缺值与零分母不计。",
    )


def adjacent(left, right, axis, index):
    first, second = left["rep"], right["rep"]
    result = dict(start=left["x"], end=right["x"], first=first, second=second)
    if not first or not second:
        return dict(result, status="待选代表，不能计算趋势")
    a, b = index[first], index[second]
    pct = {m: change(b[m], a[m]) for m in ("qps", "ttft90", "tpot90")}
    gain = None
    if axis in ("c", "rate", "cards") and left["x"] > 0 and pct["qps"] is not None:
        gain = pct["qps"] * left["x"] / (right["x"] - left["x"])
    return dict(result, changePct=pct, gainPct=gain, status="按原值试算，指标口径可比性待核")


def analysis_view(intent, rows, refs):
    require(not any(r.get("loadIssue") for r in rows),
            "总请求数小于最大并发数，请在基线查询核对原值。", 409)
    axis, groups = intent.get("axis"), intent.get("groups")
    require(axis in AXES and isinstance(groups, list) and groups)
    index = {r["id"]: r for r in rows}
    out, members = [], []
    for group in groups:
        require(isinstance(group, list) and group)
        levels, previous, base = [], None, None
        for level in group:
            require(isinstance(level, dict) and isinstance(level.get("ids"), list) and level["ids"])
            ids = [refs[k] for k in level["ids"]]
            rep = level.get("rep")
            require((rep in level["ids"] if rep else len(ids) > 1), "档位代表不属于当前工况。")
            x = index[ids[0]][axis]
            require(
                x is not None
                and all(index[k][axis] == x for k in ids)
                and (previous is None or previous < x),
                "工况轴或代表档已变化，请刷新。",
                409,
            )
            for k in ids:
                attrs = tuple(
                    index[k][f]
                    for f in (
                        "model",
                        "path",
                        "phase",
                        "device",
                        "version",
                        "input",
                        "output",
                        "prefix",
                        "quant",
                        "deploy",
                        "parallel",
                        "context",
                        "cards",
                        "c",
                        "rate",
                        "kind",
                    )
                    if f != axis
                )
                if axis == "c":
                    n, c = index[k]["n"], index[k]["c"]
                    attrs += (n / c if n and c else None,)
                if axis != "prefix" and (axis != "c" or intent.get("strict")):
                    attrs += (index[k]["g"],)
                require(base in (None, attrs), "工况之间不能合并档位。")
                base = attrs
            members.extend(ids)
            levels.append(dict(x=x, ids=ids, rep=refs.get(rep)))
            previous = x
        out.append(
            dict(
                id=f"G{len(out) + 1:02d}",
                levels=levels,
                adjacent=[adjacent(a, b, axis, index) for a, b in zip(levels, levels[1:])],
            )
        )
    require(sorted(members) == sorted(index), "分析组成员与选区不一致。", 409)
    rules, slo = intent["rules"], intent["slo"]
    require(
        slo["mode"] in ("custom", "load", "off")
        and all(number(rules[k]) is not None for k in ("gain", "delay"))
    )
    return dict(
        groups=out,
        axis=axis,
        algorithm="PA-ALG-3" if axis == "c" else "PA-ALG-1",
        strict=bool(intent.get("strict")),
        rules={k: number(rules[k]) for k in ("gain", "delay")},
        reference=dict(
            mode=slo["mode"],
            ttftMs=number(slo.get("ttft")) if slo["mode"] == "custom" else None,
            tpotMs=number(slo.get("tpot")) if slo["mode"] == "custom" else None,
        ),
        note="逐组分析。adjacent 是相邻档位原值变化试算。gainPct 为 QPS 变化率除以压力变化率再乘 100。只在代表确定时分析趋势。不同 G、口径缺证或目标不同需说明。原测试目标和当前参考条件独立。",
    )


class ScopeIndex:
    """Server-only publication index, shared by history rows in one read transaction."""

    def __init__(self, store):
        # Governance keys are stripped from the browser projection. Use them only to
        # verify the same active releases and frozen fields visible in the workbench.
        snap = store.get(publisher=True)
        self.revision, self.state = snap["revision"], snap["workspace"]
        records = projection(self.state, config_fingerprint)["records"]
        self.active = {p["runId"]: p for p in records}
        self.runs = {r["id"]: r for r in self.state["results"]}
        require(
            len(self.active) == len(records) and len(self.runs) == len(self.state["results"]),
            "存在身份不唯一的记录。未外发。",
            409,
        )


class _SceneMaterial(dict):
    """Private evaluator inputs never enter JSON, history, tools or the browser."""


def scene_stamp(material):
    if material.get("entry") == "scenarioSelection":
        return material["view"]["publication"]


def check_scene_stamp(connection, stamp):
    # Independent publication streams do not increment workspace_meta.revision.
    if stamp is not None:
        live = connection.execute(
            "SELECT COALESCE((SELECT version_id FROM scene_limit_versions ORDER BY revision DESC LIMIT 1),'default'),"
            "COALESCE((SELECT version_id FROM scene_advice_versions ORDER BY revision DESC LIMIT 1),'default')"
        ).fetchone()
        require(digest(list(live)) == stamp, "选型门限或并发建议已更新，请新建对话重新核对。", 409)


def _eligible(item, run):
    load = item.get("load", {})
    if (item["kind"] != "fixed" or item.get("issues") or not run.get("valid")
            or run.get("prefixConflict") or load.get("phase", {}).get("value") != "完整PD"
            or any(cell["status"] in ("conflict", "invalid") for cell in load.values())):
        return False
    # Raw metrics are optional. A conflicting observation cannot be silently
    # replaced with its planned value, or support a different concurrency.
    values = run.get("values") or {}
    for name, field in (("data_num", "total_req"), ("concurrency", "max_concurrency")):
        observed = values.get(field)
        if observed not in (None, "") and number(observed) != number(load[name]["value"]):
            return False
    return True


def _scene_scope(store, index, summary):
    import scene_eval

    active, runs, rev = index.active, index.runs, index.revision
    ids = sorted(k for k, item in active.items()
                 if k in runs and _eligible(item, runs[k]) and scene_topology_valid(item.get("env", {})))
    refs = {k: f"R{i + 1:02d}" for i, k in enumerate(ids)}
    labels = batch_labels(index.state.get("imports", []), runs, refs)
    rows = [make_record(refs[k], active[k], runs[k], labels[k]) for k in ids]
    links = [
        dict(id=refs[k], run=k, release=active[k]["releaseId"], digest=digest(runs[k])) for k in ids
    ]
    with closing(store.connect()) as conn:
        conn.execute("BEGIN")
        current = conn.execute("SELECT revision FROM workspace_meta WHERE singleton=1").fetchone()[0]
        require(current == rev, "工作区已变化，请刷新后重试。", 409)
        cfg = scene_eval.settings(index.state, store._scene_limits(conn, False),
                                  store._scene_advice(conn, False), refs)
    visible = {k: cfg[k] for k in ("limits", "templates", "limitRevision", "adviceRevision")}
    view = dict(kind="scenarioSelection", summaryOnly=summary, count=len(rows),
                publication=digest([cfg["limitVersionId"], cfg["adviceVersionId"]]),
                excluded=len(active) - len(rows), evidence=digest([links, rows]), protocol=1)
    # The local population is complete even when it exceeds a provider request.
    # scene_coach pages and bounds *external* evidence separately.
    material = _SceneMaterial(
        entry="scenarioSelection", view=view, sceneSettings=visible if summary else cfg,
        fields={} if summary else {k: v[1] for k, v in METRICS.items()},
        records=[] if summary else rows,
        notes="仅当前有效的完整 PD 固定负载原始发布。初筛不代表联合达标、稳定承载或正式验收。",
    )
    if summary:
        material.private = rows, cfg
    return dict(material=material, members=[] if summary else links, revision=rev,
                scopeId=digest(["scene-v1", rev, view, cfg]))


def evaluate_scene(material, state):
    import scene_eval

    if not material["view"].get("summaryOnly"):
        return scene_eval.evaluate(state, material["records"], material["sceneSettings"])
    require(not state.get("config"), "当前身份不支持按实测编号核查。", 403)
    rows, cfg = material.private
    computed = scene_eval.evaluate(state, rows, cfg)
    # Positive allow-list. Never copy record-level explanations, configurations,
    # citations, advice references, measured numbers, or per-run tests.
    public = []
    for item in computed["rows"]:
        passed = item.get("passed")
        verdict = "通过初筛" if passed is True else "未通过初筛" if passed is False else "待核对"
        public.append(dict(scene=item["scene"], name=item["name"], target=item["target"],
                           branch=item.get("branch", ""), verdict=verdict, passed=passed,
                           reason="当前身份仅展示初筛汇总。", config="", refs=[]))
    # The evaluator's summary contains only requested targets, derived counts
    # and verdicts. Rebuild non-evidence caveats from the same user inputs.
    gaps = []
    if not public:
        gaps = computed["gaps"]
    else:
        if state.get("once") and state.get("goal", "unknown") == "unknown":
            gaps.append("只测一次仍需确定要验证目标档，还是与原配置对照。")
        if len(state.get("scenes", [])) > 1 and state.get("mode") != "separate":
            gaps.append("逐项初筛不能证明同时承载。")
        if any(r["passed"] is None for r in public):
            gaps.append("待核对的项目需要补充条件或由有权限的成员核对实测。")
    return dict(summary=computed["summary"], rows=public, plan=[], gaps=gaps,
                assumptions=computed["assumptions"])


def scene_trial(store, data, *, summary=False, scope=None, latest=None):
    from scene_coach import normalize_state

    require(isinstance(data, dict) and set(data) <= {"intent", "scopeId", "state", "session",
                                                     "version", "export", "trial"})
    intent = data["intent"]
    require(isinstance(intent, dict) and intent.get("entry") == "scenarioSelection")
    require(data.get("export") in (None, "plan", "summary"))
    require(type(data.get("trial", False)) is bool)
    require(not summary or data.get("export") != "plan", "当前身份只能导出选型摘要。", 403)
    scope = scope or build_scope(store, intent, summary=summary)
    require(data["scopeId"] == scope["scopeId"], "选型依据已更新，请重新核对。", 409)
    state = normalize_state(data["state"])
    if data.get("export") and not data.get("trial"):
        require(latest is not None and state == latest, "导出条件与最新目标不一致，请重新试算。", 409)
    result = evaluate_scene(scope["material"], state)
    if data.get("export"):
        require(result["rows"] and (data["export"] != "plan" or result["plan"]), "暂无可导出的选型结论。")
    with closing(store.connect()) as conn:
        conn.execute("BEGIN")
        check_scene_stamp(conn, scene_stamp(scope["material"]))
        current = conn.execute("SELECT revision FROM workspace_meta WHERE singleton=1").fetchone()[0]
        require(current == scope["revision"], "实测材料已变化，请重新核对。", 409)
    return dict(scopeId=scope["scopeId"], scene=dict(state=state, result=result, suggestions=[]))


def build_scope(store, intent, *, index=None, summary=False):
    require(isinstance(intent, dict))
    entry = intent.get("entry")
    if entry == "scenarioSelection":
        require(set(intent) == {"entry", "revision", "ids", "releases"}
                and intent["ids"] == [] and intent["releases"] == [],
                "场景材料只允许由工作台按当前权限选取。")
        index = index or ScopeIndex(store)
        require(type(intent["revision"]) is int and intent["revision"] == index.revision,
                "工作区已变化，请刷新页面重新确认。", 409)
        if not hasattr(index, "scene_scopes"):
            index.scene_scopes = {}
        if summary not in index.scene_scopes:
            index.scene_scopes[summary] = _scene_scope(store, index, summary)
        return index.scene_scopes[summary]
    require(entry in ("history", "compare", "heatmap", "performanceAnalysis"))
    ids = intent.get("ids")
    require(
        isinstance(ids, list) and ids and all(isinstance(i, str) for i in ids) and len(ids) == len(set(ids)),
        "请勾选有效且不重复的记录。",
    )
    require(len(ids) <= 500, "一次最多分析 500 条，请缩小范围。")
    index = index or ScopeIndex(store)
    rev, state = index.revision, index.state
    require(intent.get("revision") == rev, "工作区已变化，请刷新页面重新确认。", 409)
    active, runs = index.active, index.runs
    require(
        all(k in active and k in runs for k in ids),
        "存在未发布、已撤回或身份不唯一的记录。未外发。",
        409,
    )
    refs = {k: f"R{i + 1:02d}" for i, k in enumerate(ids)}
    labels = batch_labels(state.get("imports", []), runs, refs)
    rows = [make_record(refs[k], active[k], runs[k], labels[k]) for k in ids]
    links = [
        {"id": refs[k], "run": k, "release": active[k]["releaseId"], "digest": digest(runs[k])} for k in ids
    ]
    require(intent.get("releases") == [v["release"] for v in links], "发布版本不一致。请重新选择。", 409)
    view = {}
    if entry == "compare":
        view = dict(columns=COMPARE, order=list(refs.values()))
        if len(ids) == 2:
            view.update(
                direction="#2 相对 #1 的原始变化率，时延不反号",
                changePct={k: change(rows[1][k], rows[0][k]) for k in COMPARE},
            )
    if entry == "heatmap":
        view = heat_view(intent, rows, refs)
    if entry == "performanceAnalysis":
        view = analysis_view(intent, rows, refs)
    # No free-text configuration, paths, workspace names, Run IDs, or file names in this projection.
    material = dict(
        entry=entry,
        fields={k: v[1] for k, v in METRICS.items()},
        records=rows,
        view=view,
        notes="batch 是本轮匿名导入批次。待核编号仅代表单条记录，不能据此判断同批或异批。RAW 实测，CALCULATED 为明确派生值。input/output 是计划 Token 数，prefix 是公共前缀比例，g 是前缀数。"
        "ttftGoal 单位秒，tpotGoal 单位 ms。screen 为 LAB 依原目标重算的 P90 初筛，非正式验收。null 表示缺证或不适用。单次最高值不代表容量上限。",
    )
    require(len(compact(material).encode()) < 460000, "所选材料过长，请缩小范围。")
    return dict(
        material=material, members=links, revision=rev, scopeId=digest(["ai-v1", rev, links, material])
    )


def tool(name, description, **fields):
    props = {
        k: (
            {"type": "array", "items": {"type": "string"}}
            if v == "array"
            else {"type": "string", "enum": list(v)}
            if isinstance(v, tuple)
            else {"type": v}
        )
        for k, v in fields.items()
    }
    return dict(
        name=name,
        description=description,
        parameters={
            "type": "object",
            "properties": props,
            "additionalProperties": False,
            "required": list(props),
        },
    )


TOOLS = [
    tool(
        "lab_slice",
        "所选记录分组统计及峰值。ids 空为全部，group 为空字符串表示不分组。",
        ids="array",
        metrics="array",
        group=("",) + DIMENSIONS,
    ),
    tool("lab_delta", "两个记录的原值、差值和相对百分比。第二个相对第一个。", ids="array", metrics="array"),
    tool(
        "lab_screen",
        "逐行 P90 试算。目标单位 ms，传 0 沿用原值。",
        ids="array",
        ttftMs="number",
        tpotMs="number",
    ),
    tool(
        "lab_pairs",
        "按所选热力图计算等权均值、中位数及容差分布。exclude 为暂时排除的 P 编号，tolerance 为百分数。",
        exclude="array",
        tolerance="number",
    ),
    tool(
        "lab_heatmap",
        "绘制当前配对的单项改善率热力图，exclude 允许排除本次试算的 P 编号。",
        metric=HEAT,
        exclude="array",
    ),
    tool(
        "lab_chart",
        "向用户绘制可回查的图。按给定 R 编号顺序使用原值，空数组为全部。返回的 [[chart:编号]] 可插入正文。",
        ids="array",
        kind=("line", "bar", "scatter"),
        x=DIMENSIONS,
        y=tuple(sorted(NUMERIC)),
        title="string",
    ),
]


def describe(values):
    present = [(k, n) for k, n in values if n is not None]
    if not present:
        return {"count": 0, "missing": len(values)}
    nums = [n for k, n in present]
    return dict(
        count=len(nums),
        missing=len(values) - len(nums),
        mean=statistics.fmean(nums),
        median=statistics.median(nums),
        min=min(nums),
        max=max(nums),
        peaks=[k for k, n in present if n == max(nums)],
    )


def compute(material, name, args, charts):
    spec = next((t["parameters"]["properties"] for t in TOOLS if t["name"] == name), None)
    require(spec and isinstance(args, dict) and set(spec) == set(args), "工具名或参数无效。")
    for k, rule in spec.items():
        v = args[k]
        if rule["type"] == "array":
            require(isinstance(v, list) and all(isinstance(x, str) for x in v) and len(set(v)) == len(v))
        elif rule["type"] == "number":
            require(type(v) in (int, float) and number(v) is not None and v <= 3600000)
        else:
            require(isinstance(v, str) and len(v) <= 160 and v in rule.get("enum", [v]))
    records = {r["id"]: r for r in material["records"]}
    ids = args.get("ids") or list(records)
    require(set(ids) <= records.keys(), "工具引用超出分析范围。")
    metrics = args.get("metrics", [])
    require(set(metrics) <= NUMERIC)
    rows = [records[k] for k in ids]
    if name == "lab_slice":
        groups = defaultdict(list)
        for row in rows:
            groups[str(row.get(args["group"], "全部"))].append(row)
        return {g: {m: describe([(r["id"], r[m]) for r in rr]) for m in metrics} for g, rr in groups.items()}
    if name == "lab_delta":
        require(len(ids) == 2)
        out = {}
        for m in metrics:
            b, a = [r[m] for r in rows]
            out[m] = dict(B=b, A=a, delta=a - b if None not in (a, b) else None, changePct=change(a, b))
        return out
    if name == "lab_screen":
        return {r["id"]: screening(r, args["ttftMs"], args["tpotMs"]) for r in rows}
    if name == "lab_pairs":
        pairs = material["view"].get("pairs")
        require(pairs and set(args["exclude"]) <= {p["id"] for p in pairs})
        tol = args["tolerance"]
        out = {}
        for m in HEAT:
            vals = [(p["id"], p["improvementPct"][m]) for p in pairs if p["id"] not in args["exclude"]]
            valid = [n for k, n in vals if n is not None]
            out[m] = dict(
                **describe(vals),
                improved=sum(n > tol for n in valid),
                near=sum(abs(n) <= tol for n in valid),
                worse=sum(n < -tol for n in valid),
            )
        return out
    require(len(charts) < 12, "本次图表数量达到上限。")
    if name == "lab_heatmap":
        pairs = material["view"].get("pairs")
        require(pairs and set(args["exclude"]) <= {p["id"] for p in pairs})
        metric = args["metric"]
        cells = [
            dict(
                id=p["id"],
                x=records[p["A"]]["c"],
                y=records[p["A"]]["input"],
                value=p["improvementPct"][metric],
            )
            for p in pairs
            if p["id"] not in args["exclude"]
        ]
        require(cells, "所选记录无配对。")
        charts.append(dict(kind="heatmap", title=METRICS[metric][1], cells=cells, exclude=args["exclude"]))
        return {"reference": f"[[chart:{len(charts)}]]", "pairs": len(cells)}
    x, y = args["x"], args["y"]
    points = [{"id": r["id"], "x": r[x], "y": r[y]} for r in rows]
    require(any(p["x"] is not None and p["y"] is not None for p in points), "图表无有效数据。")
    charts.append(
        dict(title=args["title"], kind=args["kind"], x=x, y=y, points=points, unit=METRICS.get(y, ("", y))[1])
    )
    return {"reference": f"[[chart:{len(charts)}]]", "points": len(points)}
