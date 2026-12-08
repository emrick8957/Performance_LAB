"""Configuration directory and frozen-source validation for schema 6 workspaces."""
from copy import deepcopy
from datetime import datetime, timezone
import json
from pathlib import Path
import re
from uuid import uuid4

FIELDS = ("model", "quant", "device", "version", "deploy", "product_combination", "cann", "driver", "firmware")
REQUIRED = frozenset(FIELDS[:5])
MANUAL = frozenset(FIELDS[-3:])
BEHAVIORS = ("PD分离", "PD混部")
PLACEHOLDERS = {"其他（待确认）", "未知", "未配置", "待确认", "—", "-"}
MAX_INT = 2**53 - 1
SEED = json.loads((Path(__file__).parent / "src/config_catalog_seed.json").read_text(encoding="utf-8"))
ITEM_FIELDS = {"id", "field", "value", "label", "enabled", "offered", "order", "note", "source_type", "source"}


def integer(value):
    return type(value) is int and 0 <= value <= MAX_INT


def clean(value, limit, *, blank=False):
    if (not isinstance(value, str) or len(value) > limit or value != value.strip()
            or (not blank and not value) or any(ord(char) < 32 or 127 <= ord(char) <= 159 for char in value)):
        raise ValueError("配置文本为空、过长或包含无效字符")
    return value


def actual_value(value):
    if clean(value, 160) in PLACEHOLDERS:
        raise ValueError("占位文字不能作为配置值")
    return value


def item_index(catalog):
    return {item["id"]: item for item in catalog["items"]}


def workspace_catalog(workspace):
    return workspace.get("configCatalog", SEED)


def validate_catalog(catalog):
    if (not isinstance(catalog, dict) or set(catalog) != {"version", "revision", "items", "defaults"}
            or type(catalog["version"]) is not int or catalog["version"] != 1 or not integer(catalog["revision"])
            or not isinstance(catalog["items"], list) or not isinstance(catalog["defaults"], dict)):
        raise ValueError("配置目录格式无效")
    indexed, values = {}, set()
    for item in catalog["items"]:
        if not isinstance(item, dict) or item.get("field") not in FIELDS:
            raise ValueError("配置类别无效")
        field = item["field"]
        if set(item) != (ITEM_FIELDS | ({"behavior"} if field == "deploy" else set())):
            raise ValueError("配置项目字段不完整")
        if not re.fullmatch(r"[A-Za-z0-9_-]{1,96}", clean(item["id"], 96)):
            raise ValueError("配置 ID 无效")
        value = actual_value(item["value"])
        clean(item["label"], 160)
        clean(item["note"], 300, blank=True)
        clean(item["source"], 200, blank=True)
        if (not integer(item["order"]) or type(item["enabled"]) is not bool or type(item["offered"]) is not bool
                or item["enabled"] and not item["offered"]
                or item["source_type"] not in ("USER_INPUT", "RECOMMENDED", "NORMALIZED")):
            raise ValueError("配置状态、显示顺序或来源无效")
        if field == "deploy" and (item["behavior"] not in BEHAVIORS or value in BEHAVIORS and item["behavior"] != value):
            raise ValueError("部署形态须绑定对应的既有执行行为")
        if item["id"] in indexed or (field, value) in values:
            raise ValueError("配置 ID 或同类别的配置值已存在")
        indexed[item["id"]] = item
        values.add((field, value))
    for field, key in catalog["defaults"].items():
        item = indexed.get(key) if isinstance(key, str) else None
        if not item or item["field"] != field or not item["enabled"]:
            raise ValueError("默认值须引用同类别的启用项")


def project_catalog(workspace):
    catalog = workspace_catalog(workspace)
    visible_fields = {"id", "field", "value", "label", "enabled", "order", "behavior"}
    return {**catalog, "items": [{k: v for k, v in item.items() if k in visible_fields}
                                 for item in catalog["items"] if item["enabled"]]}


def suite_versions(workspace):
    suites = [*workspace["suites"], *(entry["payload"]["suite"] for entry in workspace.get("trash", [])
              if entry.get("type") == "suite" and isinstance(entry.get("payload"), dict)
              and isinstance(entry["payload"].get("suite"), dict))]
    versions = {}
    for suite in suites:
        saved = {str(entry["snapshot"]["version"]): entry["snapshot"] for entry in (suite.get("revisions") or [])
                 if isinstance(entry, dict) and isinstance(entry.get("snapshot"), dict)
                 and "version" in entry["snapshot"] and isinstance(entry["snapshot"].get("profile"), dict)}
        versions.setdefault(suite["id"], {}).update({**saved, str(suite.get("version", "1.0")): suite})
    return versions


def referenced(workspace, item):
    if item["offered"]:
        return True
    profiles = [suite["profile"] for versions in suite_versions(workspace).values()
                for suite in versions.values() if isinstance(suite.get("profile"), dict)]
    if isinstance(workspace.get("draft"), dict):
        profiles.append(workspace["draft"])
    field = item["field"]
    if any(profile.get(field) == item["value"] for profile in profiles):
        return True
    return any(row.get("id") == item["id"] for versions in workspace.get("configCatalogBindings", {}).values()
               for binding in versions.values() for row in binding["fields"].values())


def edit_catalog(workspace, change):
    """Apply a validated operation and return the new metadata and audit event."""
    before = workspace_catalog(workspace)
    catalog = deepcopy(before)
    items, defaults = catalog["items"], catalog["defaults"]
    indexed = item_index(catalog)
    action = change.get("operation")
    key = change.get("id")
    if key is not None and not isinstance(key, str):
        raise ValueError("配置 ID 无效")
    original = indexed.get(key)
    prior = deepcopy(original)
    if key is not None and original is None:
        raise ValueError("配置已不存在，请刷新列表")
    if action == "save":
        submitted = change.get("item")
        if not isinstance(submitted, dict) or type(change.get("makeDefault")) is not bool:
            raise ValueError("配置表单无效")
        item = {k: submitted.get(k) for k in ("field", "value", "label", "enabled", "order", "note")}
        item.update(id=key or "cfg-" + uuid4().hex, offered=item["enabled"] is True or bool(prior and prior["offered"]),
                    source_type="USER_INPUT", source="管理员配置管理")
        if item["field"] == "deploy":
            item["behavior"] = submitted.get("behavior")
        if prior:
            if (prior["field"] != item["field"] or referenced(workspace, prior)
                    and (prior["value"] != item["value"] or prior.get("behavior") != item.get("behavior"))):
                raise ValueError("此配置的实际值或执行行为已受保护，请新增后停用旧项")
            if (prior["value"], prior.get("behavior")) == (item["value"], item.get("behavior")):
                item.update(source_type=prior["source_type"], source=prior["source"])
            items[items.index(original)] = item
        else:
            items.append(item)
        if not isinstance(item["field"], str) or item["field"] not in FIELDS:
            raise ValueError("配置类别无效")
        field, key = item["field"], item["id"]
        if change["makeDefault"]:
            defaults[field] = key
        elif defaults.get(field) == key:
            defaults.pop(field)
        title = ("编辑配置" if prior else "复制配置" if change.get("copiedFrom") else "新增配置")
        if change.get("copiedFrom"):
            copied = change["copiedFrom"]
            if prior or not isinstance(copied, str) or copied not in indexed or indexed[copied]["field"] != field:
                raise ValueError("复制来源不存在或类别不匹配")
    elif original:
        field = original["field"]
        item = original
        if action == "toggle":
            item["enabled"] = not item["enabled"]
            item["offered"] = item["offered"] or item["enabled"]
            if not item["enabled"] and defaults.get(field) == key:
                defaults.pop(field)
            title = "启用配置" if item["enabled"] else "停用配置"
        elif action == "setDefault":
            defaults[field] = key
            title = "设为默认配置"
        elif action == "clearDefault" and defaults.get(field) == key:
            defaults.pop(field)
            title = "取消默认配置"
        elif action == "delete":
            if referenced(workspace, item):
                raise ValueError("此配置已供选用或有业务引用，只能停用")
            items.remove(item)
            item = None
            title = "删除未引用配置"
        else:
            raise ValueError("配置操作无效")
    else:
        raise ValueError("配置操作无效")
    if before == catalog:
        return before, None
    catalog["revision"] += 1
    validate_catalog(catalog)
    audit = {"id": "AUD-CFG-" + uuid4().hex, "at": datetime.now(timezone.utc).isoformat(),
             "actor": "共享管理员入口", "action": title, "ids": [key], "reason": "", "catalogField": field,
             "catalogRevision": catalog["revision"], "before": prior, "after": item,
             "beforeDefault": before["defaults"].get(field), "afterDefault": defaults.get(field)}
    return catalog, audit


def validate_binding(binding, suite):
    if (not isinstance(binding, dict) or set(binding) != {"catalogRevision", "fields"}
            or not integer(binding["catalogRevision"]) or not isinstance(binding["fields"], dict)):
        raise ValueError("冻结配置来源格式无效")
    profile = suite["profile"]
    for field, row in binding["fields"].items():
        if field not in FIELDS or not isinstance(row, dict) or row.get("kind") not in ("catalog", "manual", "history"):
            raise ValueError("冻结配置来源字段无效")
        kind = row["kind"]
        keys = {"kind", "value", "label"}
        keys |= {"id"} if kind == "catalog" else {"sourceVersion"} if kind == "history" else set()
        keys |= {"behavior"} if field == "deploy" else set()
        if set(row) != keys:
            raise ValueError("冻结配置来源字段不完整")
        if kind == "catalog":
            clean(row["id"], 96)
        if kind == "history":
            clean(row["sourceVersion"], 96)
        if kind != "history":
            actual_value(row["value"])
        else:
            clean(row["value"], 160, blank=True)
        clean(row["label"], 160)
        if field == "deploy" and row["behavior"] not in BEHAVIORS:
            raise ValueError("冻结部署行为无效")
        if profile.get(field) != row.get("behavior", row["value"]):
            raise ValueError("配置来源与冻结执行值不一致")
    if REQUIRED - binding["fields"].keys() or any(
            profile.get(field) not in (None, "") and field not in binding["fields"] for field in FIELDS):
        raise ValueError("缺少冻结配置来源")


def validate_saved_bindings(workspace):
    versions = suite_versions(workspace)
    bindings = workspace.get("configCatalogBindings", {})
    if not isinstance(bindings, dict):
        raise ValueError("冻结配置索引无效")
    for suite_id, saved in bindings.items():
        if not isinstance(saved, dict) or not saved or suite_id not in versions:
            raise ValueError("冻结配置来源缺少对应测试套")
        for version, binding in saved.items():
            if version not in versions[suite_id]:
                raise ValueError("冻结配置来源缺少对应配置版本")
            validate_binding(binding, versions[suite_id][version])


def merge_bindings(previous, state, proposed):
    if not isinstance(proposed, dict):
        raise ValueError("冻结配置来源无效")
    catalog = workspace_catalog(previous)
    indexed = item_index(catalog)
    old = {suite["id"]: suite for suite in previous["suites"]}
    versions = suite_versions(previous)
    changed = {suite["id"]: suite for suite in state["suites"] if str(suite.get("version"))
               not in versions.get(suite["id"], {}) and not suite.get("reconstructed")}
    if (set(proposed) - changed.keys() or "configCatalog" in previous and changed.keys() - proposed.keys()):
        raise ValueError("本次冻结配置来源缺失或尝试修改历史来源")
    combined = deepcopy(previous.get("configCatalogBindings", {}))
    for suite_id, candidate in proposed.items():
        suite = changed[suite_id]
        validate_binding(candidate, suite)
        if candidate["catalogRevision"] != catalog["revision"]:
            raise ValueError("配置目录已更新，请刷新后确认")
        for field, row in candidate["fields"].items():
            kind = row["kind"]
            if kind == "catalog":
                item = indexed.get(row["id"])
                if (not item or not item["enabled"] or item["field"] != field
                        or any(item.get(k) != row.get(k) for k in ("value", "label", "behavior"))):
                    raise ValueError("所选配置已变化，请重新选择")
            elif kind == "manual" and field not in MANUAL:
                raise ValueError("此配置项须从目录选择")
            elif kind == "history":
                ancestor = versions.get(suite_id, {}).get(row["sourceVersion"]) if suite_id in old else None
                if ancestor is None and any(item.get("inheritGroup") for item in suite["rows"]):
                    ancestor = versions.get(suite.get("copyOf"), {}).get(row["sourceVersion"])
                if not ancestor or ancestor["profile"].get(field) != suite["profile"].get(field):
                    raise ValueError("历史配置只能沿用有对应冻结证据的原值")
        combined.setdefault(suite_id, {})[str(suite["version"])] = candidate
    return combined
