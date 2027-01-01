"""Read-only AI scenario trials on the caller's current authorized make_record rows.

The browser and model supply conditions, never evidence. Workload identity and
threshold tests mirror src/scene_rules.js. A branch uses exactly one deployment.
No database access, side effects, conversation parsing or inferred consent here.
"""

from collections import defaultdict
from decimal import Decimal, ROUND_CEILING
import json
import math
import re

from shared_store import SCENE_DEFAULTS, SCENE_LOADS, scene_references, scene_topology_valid


# Names and trial concurrency match src/scene_selection.js catalogTree + initialScenario.
_CATALOG = {
    "fn": ("函数生成", 32), "inline": ("行内补全", 32), "review": ("变更评审", 24),
    "repair": ("跨文件修复", 16), "repo": ("全仓代码分析", 32), "clarify": ("需求澄清", 2),
    "spec": ("方案评审", 2), "cases": ("用例生成", 32), "logs": ("日志诊断", 16),
    "lookup": ("制度速查", 32), "chat": ("多轮追问", 4), "doc": ("长文档问答", 32),
    "cross": ("跨文档问答", 16),
}
TEMPLATES = {
    key: (_CATALOG[key][0], int(i), int(o), int(Decimal(p) * 100), _CATALOG[key][1])
    for key, (i, o, p) in SCENE_LOADS.items()
}
_ALIASES = {"func": "fn", "fix": "repair", "design": "spec", "case": "cases",
            "log": "logs", "policy": "lookup", "follow": "chat", "multi": "cross"}
_ENUMS = {
    "swap": ("yes", "no", "unknown", "test_only"),
    "people": ("online", "accounts", "unknown"),
    "goal": ("select", "coverage", "fit", "compare", "unknown"),
    "mode": ("mixed", "separate", "unknown"),
    "profile": ("fast", "bulk"),
}
_MAXIMUM = {
    "c": 10**7, "users": 10**8, "cards": 10**5, "original_cards": 10**5,
    "i": 10**8, "o": 10**8, "prefix": 100, "n": 10**9, "nc": 10**7,
    "r": 10**7, "min_out": 10**12, "g": 10**8, "f": 10**7, "t": 10**7,
    "total_s": 10**7, "rate": 10**7, "minutes": 10**6,
}
_PER = {"c", "i", "o", "prefix", "n", "nc", "g", "r", "min_out", "f", "t",
        "total_s", "window", "percentile", "ttft_stat", "tpot_stat", "profile"}
_FIELDS = set(_MAXIMUM) | set(_ENUMS) | _PER | {
    "once", "stopped", "unknowns", "assumptions", "model", "config", "scenes", "shares", "weights", "per"
}
_SETUP = "model version path device product cards deploy p d pcards dcards context quant parallel".split()
_REF = re.compile(r"R[0-9]{1,10}")
_EPS = 1e-8


def settings(state, limits, advice, refs):
    """Project the separately versioned publications. Never expose run or activation IDs."""
    active = {release: refs[run] for run, release in scene_references(state).items()
              if run in refs and _REF.fullmatch(refs[run])}
    entries = [
        dict(scene=e["scene"], goal=e["goal"], context=e["context"], c=e["c"], g=e["g"],
             ref=active[e["releaseId"]])
        for e in advice["entries"] if e["releaseId"] in active
    ]
    return dict(templates={k: list(v) for k, v in TEMPLATES.items()},
                limits={k: limits["limits"][k] for name in SCENE_DEFAULTS
                        for k in (name, name + "Stat") if k in limits["limits"]},
                limitRevision=limits["revision"], limitVersionId=limits["versionId"],
                adviceRevision=advice["revision"], adviceVersionId=advice["versionId"], advice=entries)


def _require(ok, msg):
    if not ok:
        raise ValueError(msg)


def _scene(key):
    _require(isinstance(key, str), "请使用已登记的业务名称。")
    key = _ALIASES.get(key, key)
    _require(key in TEMPLATES, "业务尚未登记，先核对实际操作与负载。")
    return key


def _number(key, v):
    _require(type(v) in (int, float) and 0 <= v <= _MAXIMUM[key] and
             (v > 0 or key in ("prefix", "g", "r", "min_out")), f"{key} 数值或单位待核。")
    if key in ("i", "o", "n", "c", "users", "cards", "original_cards", "g"):
        _require(v == int(v), f"{key} 需要整数。")
        return int(v)
    return v


def _conditions(raw, local=False):
    _require(isinstance(raw, dict), "请逐项提供条件。")
    result = {}
    for k, v in raw.items():
        _require(k in _FIELDS, "尚不能核对条件 " + str(k)[:40] + "，请保留在待核项中。")
        _require(not local or k in _PER, "单项条件含无法核对的字段。")
        if v is None or v == "" or (k in ("scenes", "shares", "assumptions", "unknowns") and v == []) or (
                k in ("per", "weights") and v == {}):
            continue
        if k == "g" and isinstance(v, str):
            _require(v in ("auto", "none", "solo", "shared", "high", "quarter"), "共享方式待核。")
        elif k in _MAXIMUM:
            v = _number(k, v)
        elif k in _ENUMS:
            _require(v in _ENUMS[k], f"{k} 条件待核。")
        elif k in ("once", "stopped"):
            _require(type(v) is bool, "次数或停问条件待核。")
        elif k in ("unknowns", "assumptions"):
            _require(isinstance(v, list) and len(v) <= 32 and
                     all(isinstance(x, str) and 0 < len(x.strip()) <= 320 for x in v), "请核对假设与待核项。")
            v = list(dict.fromkeys(v))
        elif k in ("model", "window", "percentile", "ttft_stat", "tpot_stat", "config"):
            _require(isinstance(v, str) and 0 < len(v.strip()) <= 150, "条件文本待核。")
            v = v.strip()
            if k == "config":
                _require(_REF.fullmatch(v), "指定配置需要当前记录引用。")
            if k in ("percentile", "ttft_stat", "tpot_stat"):
                v = v.upper()
                if v in ("平均", "平均值", "均值", "MEAN", "AVERAGE"):
                    v = "AVG"
                if k != "percentile":
                    _require(v in ("AVG", "P90"), "请选择 AVG 或 P90。")
        elif k == "scenes":
            _require(isinstance(v, list), "业务范围待核。")
            v = list(dict.fromkeys(_scene(x) for x in v))
        elif k == "shares":
            _require(isinstance(v, list) and len(v) <= 6 and
                     all(type(x) in (float, int) and 0 <= x <= 100 for x in v),
                     "同时请求占比请给出至多六种 0～100% 的假设。")
            v = list(dict.fromkeys(v))
        elif k in ("weights", "per"):
            _require(isinstance(v, dict), "请按业务提供条件和占比。")
            mapped = {}
            for key, value in v.items():
                key = _scene(key)
                _require(key not in mapped, "同一业务有多组条件，需先核对。")
                mapped[key] = _conditions(value, True) if k == "per" else _number("prefix", value)
            v = mapped
        else:
            raise ValueError("尚不能核对条件 " + str(k)[:40] + "，请保留在待核项中。")
        result[k] = v
    return result


def clean_state(state):
    """Validate a complete turn without adding defaults or inferring user decisions."""
    _require(isinstance(state, dict), "请提供完整条件。")
    try:
        size = len(json.dumps(state, ensure_ascii=False, allow_nan=False).encode("utf-8"))
    except (TypeError, ValueError, RecursionError):
        raise ValueError("条件格式或数值异常。") from None
    _require(size <= 16000, "条件过长，请分开核对。")
    result = _conditions(state)
    if result.get("mode") != "mixed":
        result.pop("weights", None)
        result.pop("rate", None)
        result.pop("minutes", None)
    for field in ("weights", "per"):
        _require(set(result.get(field, {})) <= set(result.get("scenes", [])), "单项条件超出当前业务范围。")
    return result


def _n(x):
    return format(x, ".12g")


def _tokens(v):
    return f"{v // 1024}K" if v % 1024 == 0 else str(v)


def _group(g, c):
    return {"auto": None, "none": 0, "shared": 1, "high": 1, "quarter": c / 4, "solo": c}.get(g, g)


def _branches(s, assumptions, gaps):
    values = s.get("shares", [])
    if not values:
        return [("", None)]
    users = s.get("users")
    if not users or s.get("people") != "online":
        gaps.append("先核对高峰同时在线人数，账号数不能换算成并发。保留同时请求占比 " +
                    "、".join(_n(v) + "%" for v in values) + "。")
        return [("", None)]
    assumptions.append("假设每人同时最多一条在途请求。高峰在线人数乘同时请求占比后向上取整，各占比分开试算。")
    branches = [("", None)] if s.get("c") else []
    for value in values:
        c = int((Decimal(str(value)) * users / 100).to_integral_value(rounding=ROUND_CEILING))
        branches.append((f"假设 {users} 人 × {_n(value)}% → {c} 并发", c))
    return branches


def _target(s, key, branch, estimate, limits, assumptions, gaps):
    name, i, o, p, c = TEMPLATES[key]
    local = s.get("per", {}).get(key, {})
    a = {**s, **local}
    # Explicit scene loads stay fixed across alternative aggregate-traffic hypotheses.
    if estimate is not None and "c" not in local:
        c = estimate
    elif "c" in a or "users" in a or "shares" in a or key == "doc":
        c = a.get("c")
    else:
        assumptions.append(f"{name}按模板 {c} 并发试算。")
    if c is None:
        gaps.append(f"{name}需核对高峰时未完成的请求数，区分排队与处理中。")
    defaults = []
    for field, label in (("i", "输入"), ("o", "输出"), ("prefix", "前缀")):
        if field not in a:
            defaults.append(label)
    if defaults:
        assumptions.append(name + "按模板试算" + "、".join(defaults) + "。")
    i, o, p = a.get("i", i), a.get("o", o), a.get("prefix", p)
    bulk = key == "doc" or key == "repo" and (s.get("original_cards") or s.get("goal") in ("fit", "compare"))
    profile = a.get("profile", "bulk" if bulk else "fast")
    f, t = a.get("f", limits[profile + "F"]), a.get("t", limits[profile + "P"])
    total, pct = a.get("total_s"), a.get("percentile")

    def statistic(name, key):
        # An explicit per-scene policy wins over a shared trial policy.
        value = (local.get(name) or local.get("percentile") or s.get(name) or pct
                 or limits.get(profile + key + "Stat", "p90")).upper()
        return "avg" if value == "AVG" else "p90"

    fs, ts = statistic("ttft_stat", "F"), statistic("tpot_stat", "P")
    fl, tl = ("平均" if fs == "avg" else "P90"), ("平均" if ts == "avg" else "P90")
    g, r, n, nc = a.get("g", "auto"), a.get("r"), a.get("n"), a.get("nc")
    explicit = [("f", "首字"), ("t", "逐 Token")]
    missing = [label for field, label in explicit if field not in a]
    if not total and missing:
        preset = "低时延" if profile == "fast" else "高吞吐"
        assumptions.append(name + " · " + "、".join(missing) + "时延采用当前" + preset + "门限试算。")
    issues = []
    if c and c > _MAXIMUM["c"]:
        issues.append("试算并发超过 LAB 的核算范围。")
    if total:
        issues.append(f"整段 ≤ {_n(total)} s 待实测，不能用首字与逐 Token 的汇总值推算。")
    if pct and pct not in ("AVG", "P90"):
        issues.append(f"要求 {pct}，不能用 P90 代替。")
    if o == 1:
        issues.append("输出一个 Token 时逐 Token 时延不适用。")
    label = branch.split(" → ")[0] if "c" in local else branch
    parts = [a.get("window"), label, f"{_tokens(i)}/{_tokens(o)} Token", f"前缀 {_n(p)}%"]
    if not branch or "c" in local:
        parts.append(("本项固定 " if branch else "") + (f"{c} 并发" if c else "并发待核"))
    if c and g != "auto":
        actual_g = _group(g, c)
        parts.append("G=" + _n(actual_g))
        if int(actual_g) != actual_g:
            issues.append("独立组数需为整数，不能将 C/4 直接取整。")
    elif g != "auto":
        parts.append({"solo": "G=C", "quarter": "G=C/4", "shared": "G=1", "high": "G=1",
                      "none": "G=0"}.get(g, f"G={g}"))
    if c and nc:
        derived = Decimal(str(nc)) * c
        if derived != int(derived) or n is not None and n != derived:
            issues.append("N、C 与 N/C 不一致，需核对采样量。")
        elif n is None:
            n = int(derived)
    if c and n:
        if n < c:
            issues.append("请求数 N 不能小于并发 C。")
        if nc is None:
            nc = n / c
    if n:
        parts.append(f"N={n}")
    if nc:
        parts.append("N/C=" + _n(nc))
    if r is not None:
        parts.append("R=" + _n(r) + " 请求/秒")
    criteria = []
    if not total or "f" in a:
        criteria.append(f"首字{' ' + fl if fs != ts else ''} ≤ {_n(f)} s")
    if not total or "t" in a:
        criteria.append(f"逐 Token{' ' + tl if fs != ts else ''} ≤ {_n(t)} ms")
    if criteria:
        parts.append(((pct if pct and pct not in ("AVG", "P90") else fl) + " " if fs == ts else "") + "，".join(criteria))
    if total:
        parts.append(f"整段 ≤ {_n(total)} s 待核")
    if a.get("min_out"):
        parts.append("输出 ≥ " + _n(a["min_out"]) + " Token/s")
    for issue in issues:
        gaps.append(name + " · " + issue)
    return dict(scene=key, name=name, branch=branch, i=i, o=o, p=p / 100, c=c, g=g, r=r,
                compare_prefix=key == "doc" and "prefix" not in a,
                n=a.get("n"), nc=a.get("nc"), f=f, t=t, fkey="ttft" if fs == "avg" else "ttft90",
                tkey="tpot" if ts == "avg" else "tpot90", profile=profile, min_out=a.get("min_out", 0),
                issues=issues, target=" · ".join(filter(None, parts)))


def _setup(row):
    return tuple(row.get(k) for k in _SETUP)


def _eligible(row):
    def nonnegative(key):
        v = row.get(key)
        return type(v) in (int, float) and math.isfinite(v) and v >= 0

    def positive(key):
        return nonnegative(key) and 0 < row[key] < 2**53 and int(row[key]) == row[key]

    if any(row.get(k) for k in ("configConflict", "prefixConflict", "ncConflict", "issues")):
        return False
    if not all(positive(k) for k in ("input", "output", "n", "c", "cards")):
        return False
    if not all(nonnegative(k) for k in ("prefix", "g", "rate", "out")):
        return False
    if (row["n"] < row["c"] or row["output"] == 1 or row["prefix"] > 1 or
            int(row["g"]) != row["g"] or row["g"] >= 2**53):
        return False
    for k in ("model", "device", "version"):
        if not isinstance(row.get(k), str) or row[k].strip().lower() in ("", "unknown", "未知", "待核", "—", "缺失", "未填写"):
            return False
    if row.get("path") not in ("MA", "昇腾", "MA_SERVICE", "ASCEND_NATIVE"):
        return False
    if row.get("deploy") == "PD分离" and not all(positive(k) for k in ("p", "d", "pcards", "dcards")):
        return False
    return scene_topology_valid(row)


def _evidence_index(records, gaps):
    seen, duplicates = set(), defaultdict(list)
    for row in records:
        ref = row.get("id")
        _require(isinstance(ref, str) and _REF.fullmatch(ref) and ref not in seen, "记录引用失效或重复。")
        seen.add(ref)
        if row.get("active") is False or row.get("phase") != "完整PD" or row.get("kind") != "fixed":
            continue
        key = (_setup(row), *(row.get(k) for k in ("input", "output", "prefix", "n", "c", "g", "rate")))
        duplicates[key].append(row)
    accepted = []
    for group in duplicates.values():
        valid = [row for row in group if _eligible(row)]
        if len(group) == 1 or not valid:
            accepted.extend(valid)
            continue
        chosen = [row for row in valid if row.get("approvedRepresentative") is True]
        if len(chosen) == 1:
            accepted.extend(chosen)
        else:
            gaps.append("同配置同档有多条记录且无唯一治理代表，待核后再判定。")
    return accepted


def _resolve_model(name, records):
    """Only expand a shorthand when it identifies a single visible model."""
    if not name:
        return None
    names = list(dict.fromkeys(r["model"] for r in records))
    exact = [m for m in names if name.casefold() == m.casefold()]
    if exact:
        return exact[0]
    shorthand = name.casefold().removeprefix("deepseek-")
    matches = [m for m in names if m.casefold().removeprefix("deepseek-") == shorthand
               or m.casefold().removeprefix("deepseek-").startswith(shorthand + "-")]
    if len(matches) == 1:
        full = matches[0].casefold().removeprefix("deepseek-")
        if shorthand in (full, full.removesuffix("-flash")):
            return matches[0]
    return name


def _label(row):
    pd = f'{row["p"]}P{row["d"]}D' if row["deploy"] == "PD分离" else "PD 混部"
    attrs = [str(row[k]) for k in ("product", "quant", "parallel") if row.get(k)]
    if row.get("context"):
        attrs.append("上下文 " + _tokens(row["context"]))
    return (f'{row["model"]} · {row["path"]} {row["version"]} · '
            f'{row["device"]} {row["cards"]} 卡 {pd}' + "".join(" · " + a for a in attrs))


def _shape(t, row):
    return row["input"] == t["i"] and row["output"] == t["o"] and row["prefix"] == t["p"]


def _sample(t, row):
    g = _group(t["g"], row["c"])
    return ((g is None or g == row["g"]) and (t["r"] is None or t["r"] == row["rate"])
            and (t["n"] is None or row["n"] == t["n"])
            and (t["nc"] is None or row["n"] == Decimal(str(t["nc"])) * row["c"]))


def _latencies(t, row):
    return row.get(t["fkey"]), row.get(t["tkey"])


def _valid_latency(value):
    return type(value) in (int, float) and 0 <= value < float("inf")


def _missing(t, row):
    return "、".join("缺少有效的 " + key[:4].upper() + (" P90" if key.endswith("90") else " 平均值")
                    for key, value in zip((t["fkey"], t["tkey"]), _latencies(t, row))
                    if not _valid_latency(value))


def _deficit(t, row):
    """None for incomplete evidence, an empty string for a pass, otherwise the measured shortfall."""
    if _missing(t, row):
        return None
    f = row[t["fkey"]] - t["f"] * 1000
    p = row[t["tkey"]] - t["t"]
    throughput = t["min_out"] - row["out"]
    failed = []
    if f > _EPS:
        failed.append("首字超 " + _n(f) + " ms")
    if p > _EPS:
        failed.append("逐 Token 超 " + _n(p) + " ms")
    if throughput > _EPS:
        failed.append("输出吞吐不足 " + _n(throughput) + " Token/s")
    return "、".join(failed)


def _rank(t, row):
    # src/scene_rules.js sortAsk, balanced. The final stable tie-break is record order.
    if _missing(t, row):
        return (False, float("-inf"), -row["cards"], row["out"])
    f, p = _latencies(t, row)
    margin = 1 - max(f / (1000 * t["f"]), p / t["t"])
    return (_deficit(t, row) == "", margin if t["profile"] == "fast" else row["out"],
            -row["cards"], row["out"])


def _choose(targets, groups):
    """Maximize coverage within one configuration, never across multiple deployments."""
    if not any(t["c"] for t in targets):
        return [], False

    def score(group):
        hits = passed = comparable = 0
        priorities = []
        for t in targets:
            samples = [r for r in group if _shape(t, r) and _sample(t, r) and not _missing(t, r)]
            exact = [r for r in samples if r["c"] == t["c"]]
            comparable += bool(samples)
            if exact:
                hits += 1
                best = max(_rank(t, r) for r in exact)
                if not t["issues"] and best[0]:
                    passed += 1
                    priorities.append(best[1:])
        # Sort by scene-independent scores so reordering goals cannot change the result.
        return passed, hits, comparable, sorted(priorities), -group[0]["cards"]

    candidates = [(score(g), g) for g in groups]
    candidates = [(score, group) for score, group in candidates if score[2]]
    if not candidates:
        return [], False
    best, chosen = max(candidates, key=lambda item: item[0])
    return chosen, sum(score == best for score, _ in candidates) > 1


def _nearest(samples, c):
    below = max((r["c"] for r in samples if r["c"] < c), default=None)
    above = min((r["c"] for r in samples if r["c"] > c), default=None)
    return [r for r in samples if r["c"] in (below, above)]


def _observation(t, row):
    if missing := _missing(t, row):
        return f'{row["id"]} · {row["c"]} 并发，{missing}。'
    f, p = _latencies(t, row)
    status = _deficit(t, row) or "满足本次初筛指标"
    if t["issues"]:
        status = "仅作实测参照"
    reason = (f'{row["id"]} · {row["c"]} 并发，G={row["g"]}，N={row["n"]}，R={_n(row["rate"])} 请求/秒，'
              f'首字 {_n(f)} ms、逐 Token {_n(p)} ms，{status}。')
    if t["min_out"]:
        reason += f'输出 {_n(row["out"])} Token/s。'
    if not status.startswith("仅作"):
        for key, value, limit in ((t["fkey"], f, t["f"] * 1000), (t["tkey"], p, t["t"])):
            tail = row.get(key + "90")
            if (key in ("ttft", "tpot") and value <= limit + _EPS
                    and _valid_latency(tail) and tail > limit + _EPS):
                reason += key.upper() + " 平均达标，P90 超限。"
    if (row.get("ttftGoal") and row.get("tpotGoal")
            and _valid_latency(row.get("ttft90")) and _valid_latency(row.get("tpot90"))):
        old = row["ttft90"] > row["ttftGoal"] * 1000 + _EPS or row["tpot90"] > row["tpotGoal"] + _EPS
        if not t["issues"] and old != bool(_deficit(t, row)):
            reason += (f'原测试按 {_n(row["ttftGoal"])} s / {_n(row["tpotGoal"])} ms '
                       + ("超限。" if old else "满足时延指标。"))
    return reason


def _measure(t, chosen, records, s, model, publication):
    if not t["c"]:
        if t["c"] is None:
            return None, "待核", "当前并发未定。", []
        return None, "无流量", "此占比下没有请求，不能作为通过依据。", []
    refs, reason = [], list(t["issues"])
    samples = [r for r in chosen if _shape(t, r) and _sample(t, r)]
    exact = sorted((r for r in samples if r["c"] == t["c"]), key=lambda r: _rank(t, r), reverse=True)
    passed = None
    if t["issues"]:
        verdict = "口径待核"
    elif not exact:
        verdict = "缺同档"
    elif (deficit := _deficit(t, exact[0])) is None:
        verdict = "指标待核"
    else:
        passed = deficit == ""
        verdict = "单项初筛通过" if passed else "指标超限"
    if exact:
        shown = exact[:3]
        failing = next((r for r in exact if _deficit(t, r)), None)
        if passed and failing:
            if failing not in shown:
                shown[-1] = failing
            reason.append("不同共享或采样条件下结果有分歧，不能推广至其他条件。")
        if len(exact) > len(shown):
            reason.append(f"共 {len(exact)} 条同档记录，展开 {len(shown)} 条。")
        for row in shown:
            refs.append(row["id"])
            reason.append(_observation(t, row))
    else:
        reason.append("所选条件没有同档可用记录。")
        near = _nearest(samples, t["c"])
        if near:
            reason.append("邻档仅作参照，不能插值代替目标。")
            for level in sorted({r["c"] for r in near}):
                at = [r for r in near if r["c"] == level]
                for row in at[:2]:
                    refs.append(row["id"])
                    reason.append(_observation(t, row))
                if len(at) > 2:
                    reason.append(f"该档还有 {len(at) - 2} 条未展开。")
    # The document template's zero prefix is a trial, never evidence of actual reuse.
    # Surface contrasting prefixes separately without letting them decide the verdict.
    if t["compare_prefix"] and refs:
        points = {(r["c"], r["n"], r["rate"]) for r in samples if r["id"] in refs}
        variants = [r for r in chosen if r["input"] == t["i"] and r["output"] == t["o"]
                    and r["prefix"] != t["p"] and (r["c"], r["n"], r["rate"]) in points
                    and _sample(t, r)]
        if variants:
            reason.append("以下公共前缀不同，仅作对照。")
            for r in sorted(variants, key=lambda a: a["prefix"])[:3]:
                refs.append(r["id"])
                reason.append(f'前缀 {_n(r["prefix"] * 100)}% · ' + _observation(t, r))
            if len(variants) > 3:
                reason.append(f"另有 {len(variants) - 3} 条未展开。")
    # Recommendations belong to a separate publication. They cannot substitute for a target C.
    context = "high" if t["g"] == "shared" else t["g"]
    for r in samples:
        if (t["scene"], t["profile"], context, r["id"], r["c"], r["g"]) in publication:
            refs.append(r["id"])
            deficit = _deficit(t, r)
            if deficit is None:
                status = "指标待核"
            elif deficit and not t["issues"]:
                status = "按本轮指标超限"
            else:
                status = "仅作参照"
            reason.append(f'已发布建议为 {r["c"]} 并发（{r["id"]}），{status}，不替代本次要求。')
            break
    if not exact or s.get("original_cards") or s.get("goal") == "compare":
        exact_ids = {r["id"] for r in exact}
        alternatives = [r for r in records if r["c"] == t["c"] and _shape(t, r) and r["id"] not in exact_ids]
        alternatives.sort(key=lambda r: (r["model"] != model, r["cards"] != s.get("original_cards"),
                                         not _sample(t, r)))
        for r in alternatives[:3]:
            why = []
            if s.get("cards") and r["cards"] > s["cards"]:
                why.append("超上限")
            if model and r["model"] != model:
                why.append({"test_only": "仅实验可换", "yes": "异型号须核质量"}.get(s.get("swap"), "无换模许可"))
            if not _sample(t, r):
                why.append("共享或采样条件不同")
            refs.append(r["id"])
            reason.append(f'{r["id"]} {r["model"]} {r["cards"]} 卡仅作参照（{"、".join(why) or "其他配置"}）。')
    return passed, verdict, "".join(reason), list(dict.fromkeys(refs))


def _mixture(s, plan, gaps):
    if s.get("mode") != "mixed":
        return
    scenes = s["scenes"]
    weights, rate, minutes = s.get("weights", {}), s.get("rate"), s.get("minutes")
    windows = {s.get("per", {}).get(k, {}).get("window", s.get("window")) for k in scenes}
    if len(windows) > 1:
        gaps.append("各业务时段不一致，核对同一窗口的流量后再安排混合回放。")
        return
    if set(weights) != set(scenes) or abs(sum(weights.values()) - 100) > 1e-6:
        gaps.append("同一时段各业务请求占比合计应为 100%，缺失项不自动均分。")
        return
    active = [k for k in scenes if weights[k] > 0]
    parts = []
    for key in active:
        text = TEMPLATES[key][0] + " " + _n(weights[key]) + "%"
        if rate:
            text += f"（{_n(rate * weights[key] / 100)} 请求/秒）"
        parts.append(text)
    if minutes:
        parts.append(_n(minutes) + " 分钟")
    if not rate or not minutes:
        gaps.append("回放前核对同一窗口的总请求率和持续时间。")
    configs = {p["config"] for p in plan}
    action = "混合回放" if len(active) > 1 else "单项回放"
    plan.insert(0, dict(scene="、".join(TEMPLATES[k][0] for k in active),
                        action=("仅一轮备选 · " if s.get("once") else "") + action,
                        config=next(iter(configs)) if len(configs) == 1 else "资源待核",
                        load=" · ".join(parts), refs=[],
                        reason="仅按流量占比试算，零流量不移除业务。逐项达标不能证明同时承载。"))


def _actions(t, chosen, passed):
    if t["c"] is None:
        return "核对峰时请求数"
    if t["issues"]:
        return "核验口径与采样条件"
    if not chosen:
        return "先核对部署，再补目标档"
    if passed is None:
        return "补测目标档"
    return "复核稳定性" if passed else "核对超限后复测"


def _evaluate(s, records, cfg):
    rows, plan = [], []
    gaps, assumptions = list(s.get("unknowns", [])), list(s.get("assumptions", []))
    budget, original = s.get("cards"), s.get("original_cards")
    resource = f"最多 {budget} 卡" if budget else "卡数待核"
    scenes = s.get("scenes", [])
    branches = _branches(s, assumptions, gaps)
    if not scenes:
        gaps.append("缺少具体业务操作，无法匹配负载。" if s.get("stopped") else "先描述一次实际业务操作，再匹配负载。")
        # Even before the user can name a workload, answer the parts that need
        # no benchmark. Never fabricate an initial business or coverage fraction.
        facts = [f'当前 {s["c"]} 并发'] if s.get("c") else []
        facts.extend(label for label, _ in branches if label)
        if budget:
            facts.append(resource)
        if s.get("total_s"):
            facts.append(f'整段 ≤ {_n(s["total_s"])} s 待实测')
        facts.append("业务待核，暂不代选场景")
        return dict(summary="。".join(facts) + "。", rows=[], plan=[], gaps=gaps, assumptions=assumptions)

    records = _evidence_index(records, gaps)
    limits = {k: _number("f" if k.endswith("F") else "t", cfg["limits"][k]) for k in SCENE_DEFAULTS}
    limits.update({k + "Stat": cfg["limits"].get(k + "Stat", "p90") for k in SCENE_DEFAULTS})
    _require(all(limits[k + "Stat"] in ("avg", "p90") for k in SCENE_DEFAULTS), "门限口径待核。")
    publication = {(e["scene"], e["goal"], e["context"], e["ref"], e["c"], e["g"])
                   for e in cfg.get("advice", [])}
    goal, swap = s.get("goal", "unknown"), s.get("swap", "unknown")
    reduce = original and budget and original > budget
    once = s.get("once")
    undecided = goal == "unknown" and (once or reduce)
    fixed = budget and (reduce or goal in ("fit", "compare"))
    selected = next((r for r in records if r["id"] == s.get("config")), None)
    model = _resolve_model(s.get("model"), records)
    if selected and not model:
        model = selected["model"]
    # A reference from an earlier turn must never defeat a new card ceiling.
    # Preserve the original identity for comparison. Trials need an explicit new
    # choice before they can replace a manually locked deployment.
    over_budget = bool(selected and budget and selected["cards"] > budget)
    if over_budget:
        gaps.append(f'手选配置为 {selected["cards"]} 卡，超出 {budget} 卡上限，仅保留对照。'
                    "预算内同型号配置仅供试算，尚未替换手选配置。")
    missing_model = not model and (original or swap in ("no", "test_only") or goal in ("fit", "compare"))
    if missing_model:
        gaps.append("原型号待核，不能把其他模型当成原配置。")
    elif not model:
        assumptions.append("未指定型号，按可见配置试算，选中示例不等于准许换模。")
    if s.get("config") and not selected:
        gaps.append("所选配置已失效或证据待核，不能自动替换。")
    if undecided:
        gaps.append("验证目的待定。只验目标是否可用，需测目标档。要证明性能不退，还需同条件原配置对照和允许退化幅度。")
    if once:
        gaps.append("仅一轮。先核对可复用的对照与可部署规格，清单各项为备选。")
    if swap == "test_only":
        gaps.append("仅实验允许换模型，上线保持原模型，异型号不列作上线候选。")
    if reduce and swap == "unknown":
        gaps.append("换模许可待核，未确认前保留原模型。")
    if goal == "compare":
        gaps.append("核对同型号、版本、设备、部署与采样，约定允许退化幅度。复合变更不能单独归因于卡数。")
    if len(scenes) > 1 and s.get("mode") != "separate":
        gaps.append("单项覆盖不能保证同时承载。" if s.get("mode") == "mixed"
                    else "多项是否同时使用资源待核，当前仅逐项评估。")
    if s.get("mode") == "separate":
        gaps.append("各时段分开评估，流量和持续时间分别核对。")
    candidates = defaultdict(list)
    for row in records:
        if missing_model:
            break
        if over_budget:
            if row["model"] != selected["model"]:
                continue
        elif s.get("config") and (not selected or _setup(row) != _setup(selected)):
            continue
        if model and row["model"] != model and swap != "yes":
            continue
        if budget and (row["cards"] > budget or (fixed and row["cards"] != budget)):
            continue
        candidates[_setup(row)].append(row)
    policy = {"yes": "允许换模，另验质量", "no": "保留原模型",
              "test_only": "仅实验可换，上线禁换", "unknown": "未获换模许可"}[swap]
    chunks = []
    for branch, estimate in branches:
        targets = [_target(s, key, branch, estimate, limits, assumptions, gaps) for key in scenes]
        chosen, tie = _choose(targets, candidates.values())
        if tie:
            gaps.append("有多个配置并列，当前仅展示其中一项，需核对共享方式与采样差异。")
        if chosen:
            config = _label(chosen[0])
            if over_budget:
                config += " · 预算内试算，待选择"
            if model and chosen[0]["model"] != model:
                gaps.append("不同模型仅作候选，需用同一批业务任务和判分标准另验质量。")
        else:
            config = (model or "型号待核") + " · " + (f"目标 {budget} 卡" if fixed else resource) + " · 规格待核"
            if any(t["c"] for t in targets):
                gaps.append(resource + " · 未找到满足配置和负载条件的实测，先核对部署可行性。")
        config += " · " + policy
        outcomes = []
        for t in targets:
            passed, verdict, reason, refs = _measure(t, chosen, records, s, model, publication)
            if not chosen:
                missing = sorted({_missing(t, r) for group in candidates.values() for r in group
                                  if _shape(t, r) and _sample(t, r) and r["c"] == t["c"] and _missing(t, r)})
                if missing:
                    if not t["issues"]:
                        verdict = "指标待核"
                    reason += "、".join(missing) + "。"
            if over_budget:
                if selected["id"] not in refs:
                    refs.append(selected["id"])
                reason = f'手选配置 {selected["id"]} 超出预算，仅作对照。' + reason
                if chosen:
                    verdict = "预算内试算 · " + verdict
            outcomes.append(passed)
            target = t["target"] + (" · " + resource if budget else "")
            rows.append(dict(scene=t["scene"], name=t["name"], target=target, verdict=verdict,
                             passed=passed, reason=reason, refs=refs, config=config, branch=branch))
            if t["c"] == 0:
                continue
            action = _actions(t, chosen, passed)
            if undecided:
                action = "验证目的待定 · " + action
            if once:
                action = "仅一轮备选 · " + action
            if goal == "compare":
                reason += "先核对可复用的原配置对照，未配对前不能证明性能不退。"
            plan.append(dict(scene=t["name"], action=action, config=config, load=target,
                             reason=reason, refs=list(refs)))
        if len(scenes) == 1:
            text = rows[-1]["name"] + " · " + rows[-1]["verdict"]
        else:
            text = f"单项初筛 {outcomes.count(True)}/{len(scenes)} 通过"
            if None in outcomes:
                text += f"，其中 {outcomes.count(None)} 项证据不足"
        chunks.append((branch + "，" if branch else "") + text)
    _mixture(s, plan, gaps)
    if over_budget:
        for item in plan:
            item["action"] = "先核对预算内配置"
    if s.get("unknowns"):
        for item in plan:
            item["action"] = "先核查未决条件"
            item["reason"] = "仅供核查，暂不安排执行。" + item["reason"]
    summary = "。".join(chunks) + "。"
    if budget:
        summary += resource + "。"
    if over_budget:
        summary += "手选配置超限，预算内试算待确认。"
    if reduce:
        summary += f"上限比原 {original} 卡少 {_n((original - budget) / original * 100)}%，不能推断性能或费用变化。"
    if once:
        summary += "仅一轮。"
    if undecided:
        summary += "验证目的待定。"
    if len(scenes) > 1 and s.get("mode") == "mixed":
        summary += "同时承载待验证。"
    if s.get("unknowns"):
        summary += "另有未核要求，暂不能作为验收结论。"
    return dict(summary=summary, rows=rows, plan=plan, gaps=list(dict.fromkeys(gaps)),
                assumptions=list(dict.fromkeys(assumptions)))


def evaluate(state, records, settings):
    """Rebuild every branch. A malformed condition cannot leave a stale plan active."""
    try:
        return _evaluate(clean_state(state), records, settings)
    except ValueError as exc:
        return dict(summary="条件待核，暂不判定达标。", rows=[], plan=[], gaps=[str(exc)], assumptions=[])
