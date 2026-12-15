"""Stable business keys derived from confirmed configuration, never from metrics."""
from decimal import Decimal, InvalidOperation
import json
import re

VERSION = "baseline_key_v1"
NA = "NA"
NO_TARGET = "NO_TARGET"
LEGACY_UNREGISTERED = "LEGACY_UNREGISTERED"
ROUTES = {"ASCEND_NATIVE", "MA_SERVICE"}
PHASES = {"完整PD", "纯P", "纯D"}
AXES = {"concurrency": "request_rate", "request_rate": "concurrency"}
ENVIRONMENT = ("model", "quant", "device", "cards", "version", "deploy",
               "pcards", "dcards", "p", "d", "context")
ABSENT = {"", "未知", "未配置", "待确认", "其他（待确认）", "—", "-"}
NEW_PREFIX = "prefix_ratio_v1"
RULES = {"prefix_ratio_v1", "legacy_target_cache", "decode_isolation"}


class KeyErrorDetail(ValueError):
    def __init__(self, fields):
        self.fields = tuple(dict.fromkeys(fields))
        super().__init__("核心配置缺失或无效：" + "、".join(self.fields))


def decimal_value(value):
    if type(value) not in (int, float, str):
        return None
    text = str(value).strip()
    if len(text) > 96 or not re.fullmatch(r"[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:e[+-]?\d+)?", text, re.I | re.ASCII):
        return None
    try:
        result = Decimal(text)
        if not result.is_finite() or abs(result.adjusted()) > 324:
            return None
        return result
    except InvalidOperation:
        return None


def normalize_number(value, *, integer=False, minimum=0, maximum=None):
    number = decimal_value(value)
    if number is None or number < minimum or (maximum is not None and number > maximum):
        return None
    if integer and (number != number.to_integral_value() or number > 2**53 - 1):
        return None
    if number == 0:
        return "0"
    text = format(number, "f")
    return text.rstrip("0").rstrip(".") if "." in text else text


def stringify(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"), allow_nan=False)


def make_key(profile, row, route, prefix, *, existing=False, strategy=None):
    """Return [version, ordered workload, ordered environment, route]."""
    problems = []

    def required(name, value):
        if value is None:
            problems.append(name)
        return value

    def select(name, value, choices):
        return required(name, value if isinstance(value, str) and value in choices else None)

    def number(name, value, *, integer=False, minimum=0, maximum=None):
        return required(name, normalize_number(value, integer=integer, minimum=minimum, maximum=maximum))

    def word(name):
        value = profile.get(name)
        return required(name, value.strip() if isinstance(value, str) and value.strip() not in ABSENT else None)

    mode = select("mode", profile.get("mode"), {"fixed", "slo"})
    phase = select("phase", row.get("phase"), PHASES)
    workload = [mode, phase,
                number("input_len", row.get("input_len"), integer=True, minimum=1),
                number("output_len", row.get("output_len"), integer=True, minimum=1),
                NA if phase == "纯D" else number("prefix_ratio", prefix, maximum=1)]
    limits = [NA, NA]
    fixed = [NA, NA, NA]
    search = [NA, NA, NA, NA]
    if mode == "fixed":
        fixed = [number("data_num", row.get("data_num"), integer=True, minimum=1),
                 number("concurrency", row.get("concurrency"), integer=True, minimum=1),
                 number("request_rate", row.get("request_rate"))]
        if fixed[0] is not None and fixed[1] is not None and int(fixed[1]) > int(fixed[0]):
            problems.append("concurrency/data_num")
    if mode == "slo":
        for index, (field, excluded) in enumerate((("ttft", "纯D"), ("tpot", "纯P"))):
            if phase == excluded:
                continue
            value = row.get(field)
            ref = "ref_" + field
            if value is None and not row.get('sloSource'):
                value = row.get(ref)
            # An explicit null in a historical single-target binding is different from absent evidence.
            if value is None and existing and field in row and ref in row:
                limits[index] = NO_TARGET
            else:
                limit = number(field, value)
                if limit == "0":
                    problems.append(field)
                limits[index] = limit
        if all(value in {NA, NO_TARGET, None} for value in limits):
            problems.append("SLO目标")
        policy = "decode_isolation" if phase == "纯D" else (
            "prefix_ratio_v1" if profile.get("prefixContract") == NEW_PREFIX else "legacy_target_cache"
        )
        if existing:
            strategy = strategy if isinstance(strategy, dict) else {}
            axis = strategy.get("axis")
            other = AXES.get(axis) if isinstance(axis, str) else None
            declared = strategy.get("nonAxis")
            if isinstance(declared, str) and declared in AXES:
                if other and other != declared:
                    problems.append("nonAxis")
                other = declared
            if axis is not None and not (isinstance(axis, str) and axis in AXES):
                problems.append("scanAxis")
            fixed_value = strategy.get("value")
            if fixed_value is None:
                fixed_value = LEGACY_UNREGISTERED
            elif other:
                fixed_value = number(other, fixed_value, integer=other == "concurrency",
                                     minimum=1 if other == "concurrency" else 0)
            else:
                problems.append("nonAxis")
            search = [axis or LEGACY_UNREGISTERED, other or LEGACY_UNREGISTERED, fixed_value, policy]
        else:
            axis = select("scanAxis", row.get("scanAxis"), AXES)
            if axis:
                other = AXES[axis]
                search = [axis, other, number(other, row.get(other), integer=other == "concurrency",
                                               minimum=1 if other == "concurrency" else 0), policy]

    deployment = select("deploy", profile.get("deploy"), {"PD分离", "PD混部"})
    cards = number("cards", profile.get("cards"), integer=True, minimum=1)
    topology = [NA, NA, NA, NA]
    if deployment == "PD分离":
        topology = [number(field, profile.get(field), integer=True, minimum=0 if i < 2 else 1)
                    for i, field in enumerate(("pcards", "dcards", "p", "d"))]
        if cards is not None and None not in topology[:2] and sum(map(int, topology[:2])) != int(cards):
            problems.append("pcards+dcards/cards")
    environment = [word("model"), word("quant"), word("device"), cards, word("version"), deployment,
                   *topology, number("context", profile.get("context"), integer=True, minimum=1)]
    route = select("route", route, ROUTES)
    if problems:
        raise KeyErrorDetail(problems)
    return stringify([VERSION, workload + fixed + limits + search, environment, route])
