"""Run the public workbench and the separate loopback administration entry."""
import argparse
from uuid import uuid4
from contextlib import ExitStack, closing
import hashlib
from html import escape
import json
import os
from pathlib import Path
import sqlite3
from threading import Lock, Thread
from time import perf_counter_ns
from bisect import bisect_left
from typing import NamedTuple
from urllib.parse import parse_qs, urlsplit

from baseline_governance import BaselineForbidden
from ai_scope import AIError
from team_state import Problem
from team_gateway import Gateway, exclusive, personal_enabled, problem
from shared_store import (ForbiddenChange, InvalidWorkspace, WorkspaceConflict,
                          WorkspaceStore, json_text)
from super_admin import (AdminState, LOGOUT, MANAGEMENT, PREFIX, SESSION, WORKBENCH, mount)

ROOT = Path(__file__).resolve().parent
MAX_BODY = 32 * 1024 * 1024


def workspace_problem(code, effect, action, field=""):
    return {"error": effect + action, "code": code, "field": field,
            "category": "workspace", "effect": effect, "action": action,
            "requestId": uuid4().hex}


def reply(start, status, payload, method="GET", content_type="application/json; charset=utf-8",
          *, referrer_policy="no-referrer", workspace_tag=None):
    body = payload if isinstance(payload, bytes) else json_text(payload).encode("utf-8")
    return _reply_parts(start, status, (body,), method, content_type, referrer_policy, workspace_tag)


def _reply_parts(start, status, parts, method, content_type, referrer_policy, workspace_tag=None):
    headers = [("Cache-Control", "no-store"), ("X-Content-Type-Options", "nosniff"),
               ("X-Frame-Options", "DENY"), ("Referrer-Policy", referrer_policy)]
    if workspace_tag is not None:
        headers.append(("X-LAB-Workspace-Tag", workspace_tag))
    if status == "204 No Content":
        start(status, headers)
        return []
    start(status, [("Content-Type", content_type), ("Content-Length", str(sum(map(len, parts)))), *headers])
    return list(parts) if method != "HEAD" else []


def local_host(host):
    return urlsplit("//" + host).hostname in {"127.0.0.1", "localhost", "::1"}


def body_json(env):
    if env.get("CONTENT_TYPE", "").partition(";")[0].strip().lower() != "application/json":
        raise InvalidWorkspace("提交需要 application/json")
    try:
        length = int(env.get("CONTENT_LENGTH", "0"))
    except ValueError as error:
        raise InvalidWorkspace("请求长度无效") from error
    if not 0 < length <= MAX_BODY:
        raise InvalidWorkspace("请求体空白或超过 32 MiB")
    raw = env["wsgi.input"].read(length)
    try:
        value = json.loads(raw)
        if not isinstance(value, dict):
            raise ValueError("Expected a JSON object")
        return value
    except (ValueError, RecursionError) as error:
        raise InvalidWorkspace("请求 JSON 无效") from error


class _PageFragments(NamedTuple):
    full: tuple
    inline: tuple
    attrs: bytes
    assets: dict


def _page_fragments(suffix):
    """Split the checked static template once. No principal or live data enters a fragment."""
    if b"<!--lab-part:" not in suffix and b"<!--/lab-part-->" not in suffix:
        return _PageFragments((suffix,), (suffix,), b"", {})
    full, inline = [], []
    groups = {name: [] for name in (b"core", b"scene", b"math")}
    opening, closing = b"<!--lab-part:", b"<!--/lab-part-->"
    pos = 0
    while (i := suffix.find(opening, pos)) >= 0:
        j = suffix.index(b"-->", i)
        name = suffix[i + len(opening):j]
        end = suffix.index(closing, j)
        common, block = suffix[pos:i], suffix[j + 3:end]
        # Only source-controlled script tags and the scene template are eligible.
        # In particular the build's JSON data and any body/shell attributes stay inline.
        if (name not in groups or opening in block or closing in common
                or block.count(b'<script') != block.count(b'<script>') or b'<body' in block
                or not block.startswith((b'<script>', b'<template id="scene-template">'))):
            raise ValueError("Invalid workbench fragment")
        groups[name].append(block)
        full.extend((common, suffix[i:j + 3], block, closing))
        inline.append(common)
        pos = end + len(closing)
    if closing in suffix[pos:] or not all(groups.values()):
        raise ValueError("Incomplete workbench fragments")
    tail = suffix[pos:]
    attrs, assets = [], {}
    for name, parts in groups.items():
        digest = hashlib.sha256()
        for part in parts:
            digest.update(part)
        key = digest.hexdigest()
        attrs.append(f' data-lab-{name.decode()}="{key}"')
        assets[key] = tuple(parts)
    return _PageFragments((*full, tail), (*inline, tail), "".join(attrs).encode(), assets)


def _asset_response(start, parts, method):
    # Same-origin fetch only. Serve markup as inert text; the page verifies its digest.
    start("200 OK", [
        ("Content-Type", "text/plain; charset=utf-8"),
        ("Content-Length", str(sum(map(len, parts)))),
        ("Cache-Control", "private, max-age=31536000, immutable"),
        ("Cross-Origin-Resource-Policy", "same-origin"),
        ("X-Content-Type-Options", "nosniff"),
        ("X-Frame-Options", "DENY"),
        ("Referrer-Policy", "no-referrer"),
    ])
    return list(parts) if method == "GET" else []


def _navigation_template(dist, name):
    """Verify a build before sharing its immutable bytes across role variants."""
    document = (dist / name).read_bytes()
    manifest = json.loads((dist.parent / "build-support/nav-shell.json").read_bytes())
    if manifest["pages"][name] != hashlib.sha256(document).hexdigest():
        raise ValueError("Navigation manifest does not match " + name)
    before, _, remainder = document.partition(b"<!--lab-shell-->")
    _, marker, after = remainder.partition(b"<!--/lab-shell-->")
    if not marker or b"<!--lab-shell-->" in remainder or b"<!--/lab-shell-->" in after:
        raise ValueError("Expected a single navigation shell")
    return before, manifest["shells"], _page_fragments(b"<!--/lab-shell-->" + after)


def navigation_page(dist, mode, normal_url, *, templates=None):
    name = "admin.html" if mode == "admin" else "index.html"
    key = dist, name
    if templates is None:
        templates = {}
    if key not in templates:
        templates[key] = _navigation_template(dist, name)
    before, variants, suffix = templates[key]
    shared = "public" if mode == "guest" else mode
    attrs = ""
    if mode == "admin":
        if normal_url:
            attrs += f' data-normal-url="{escape(normal_url)}"'
        attrs += ' data-admin-entry="true"'
    attrs += f' data-shared-lab="{shared}"'
    if mode == "guest":
        attrs += ' data-guest="true"'
    body = b'<body data-admin-entry="true">' if mode == "admin" else b'<body>'
    before = before.replace(body, f"<body{attrs}>".encode(), 1)
    shells = variants[mode]
    if mode == "admin" and normal_url:
        shells = {key: value.replace('href="index.html"', f'href="{escape(normal_url)}"')
                  for key, value in shells.items()}
    return before + b"<!--lab-shell-->", shells, suffix


def _page_parts(before, shells, suffix):
    # Only the opening body tag and navigation vary by principal and route.
    head, marker, tail = before.partition(b"<body ")
    return (head, marker + tail, shells, suffix) if marker else (b"", before, shells, suffix)


def make_app(store, dist, admin=False, *, publisher=False, normal_url=None, admin_url=None, remote=False,
             gateway=None, templates=None):
    dist = Path(dist)
    mode = "admin" if admin else "local" if publisher else "public"
    if templates is None:
        templates = {}
    before, shells, after = navigation_page(dist, mode, normal_url, templates=templates)
    if mode == "local" and not remote and os.environ.get("LAB_PA_APPROVED_CAPS"):
        # This optional operator-owned file is outside the workspace and only available on loopback.
        with Path(os.environ["LAB_PA_APPROVED_CAPS"]).open(encoding="utf-8-sig") as handle:
            approvals = json.load(handle)
        fields = ("suiteId", "fingerprint", "caseId", "approval", "expires", "max")
        if not isinstance(approvals, list) or any(not isinstance(row, dict) or not all(k in row for k in fields) for row in approvals):
            raise ValueError("Invalid local PA approval list")
        content = json.dumps([{k: row[k] for k in fields} for row in approvals], ensure_ascii=True).replace("<", "\\\\u003c")
        element = b'<script type="application/json" id="pa-approved-caps">' + content.encode() + b'</script>'
        before = before.replace(b"</head>", element + b"</head>", 1)
    pages = {"/", "/admin.html" if admin else "/index.html"}
    main_parts = _page_parts(before, shells, after)
    guest_parts = (_page_parts(*navigation_page(dist, "guest", None, templates=templates))
                   if mode == "public" else None)

    ai = None
    if not gateway and publisher and not admin and isinstance(store, WorkspaceStore):
        from ai_service import Service
        ai = Service(store)

    def is_member(principal):
        return (mode == "public" and principal and principal["id"].startswith("member:")
                and principal["role"] in ("engineer", "analyst"))

    def lab_page(access, query, grant, principal):
        head, prefix, variants, fragments = guest_parts if access == "guest" else main_parts
        suffix = fragments.full
        if fragments.attrs and is_member(principal):
            prefix = prefix.replace(b"<body ", b"<body" + fragments.attrs + b" ", 1)
            suffix = fragments.inline
        if access in {"lab", "guest"}:
            prefix = prefix.replace(b"<body ", b'<body data-scene-summary="true" ', 1)
        default = "published" if admin else "overview"
        view = parse_qs(query, keep_blank_values=True).get("view", [default])[0]
        if not admin and view in {"caseCompare", "heatmap"}:
            view = "compare"
        if not admin and view == "hardware":
            view = "versions"
        shell = variants.get(view, variants[default])
        if grant:
            api = PREFIX + ("/manage" if admin else "")
            attrs = f'<body data-lab-api="{api}" data-lab-csrf="{escape(grant.csrf)}"'
            prefix = prefix.replace(b"<body ", (attrs + " ").encode(), 1)
            controls = (f'<a class="entry107" href="{SESSION}" target="_blank" rel="noopener">身份复核 ↗</a>'
                        f'<form method="post" action="{LOGOUT}">'
                        f'<input type="hidden" name="csrf" value="{escape(grant.csrf)}">'
                        '<button type="submit">退出登录</button></form>')
            shell = (shell.replace("本机管理员控制台", "公网超级管理员控制台")
                     .replace("仅本机回环入口", "公网 HTTPS 管理入口")
                     .replace("本地数据治理", "公网数据治理")
                     .replace('<div class="topright">', '<div class="topright">' + controls, 1))
        if gateway:
            prefix, shell = gateway.page(principal, prefix, shell)
        return head, prefix + shell.encode(), *suffix

    def redirect(start, target, query):
        suffix = "?" + query if query and all(32 < ord(char) < 127 for char in query) else ""
        start("302 Found", [("Location", target + suffix), ("Cache-Control", "no-store"), ("Content-Length", "0")])
        return []

    def dispatch(env, start):
        method, path = env["REQUEST_METHOD"], env.get("PATH_INFO", "/")
        host = env.get("HTTP_HOST", "")
        grant = env.get("lab.super_admin") if remote else None
        if (remote and grant is None) or (not remote and (admin or publisher) and not local_host(host)):
            return reply(start, "403 Forbidden", {"error": "管理入口仅限本机"}, method)
        access = env.get("HTTP_X_PERFORMANCE_LAB_ACCESS") if mode == "public" else None
        p = None
        if gateway and path != "/healthz":
            p, authorized = gateway.principal(env, grant, admin)
            result = gateway.route(env, start, p, authorized, body_json)
            if result is not None:
                return result
            if mode == "public":
                access = "lab" if p["role"] == "engineer" else "guest"
        if gateway and mode == "public" and path == "/admin.html":
            return reply(start, "404 Not Found", {"error": "地址不存在。"}, method)
        if access == "guest" and (method not in {"GET", "HEAD"} or path not in {
                "/", "/index.html", "/api/workspace", "/api/scene-limits", "/api/scene-advice"}):
            return reply(start, "403 Forbidden", {"error": "游客账号仅可浏览"}, method)
        if method in {"GET", "HEAD"} and path in pages:
            query = env.get("QUERY_STRING", "")
            if gateway and path == "/index.html" and "asset" in parse_qs(query, keep_blank_values=True):
                block = after.assets.get(query.removeprefix("asset="))
                if not is_member(p) or not block or not authorized():
                    return reply(start, "404 Not Found", {"error": "地址不存在。"}, method)
                return _asset_response(start, block, method)
            parts = lab_page(access, query, grant, p)
            return _reply_parts(start, "200 OK", parts, method, "text/html; charset=utf-8",
                                "same-origin" if grant else "no-referrer")
        if method in {"GET", "HEAD"}:
            if admin and path == "/index.html" and normal_url:
                return redirect(start, normal_url, env.get("QUERY_STRING", ""))
            if publisher and path == "/admin.html" and admin_url:
                return redirect(start, admin_url, env.get("QUERY_STRING", ""))
        if method in {"GET", "HEAD"} and path == "/healthz":
            return reply(start, "200 OK", {"status": "ok", "service": "Performance LAB shared"}, method)
        if path.startswith("/api/ai/"):
            if ai is None:
                return reply(start, "403 Forbidden", {"error": "当前入口没有个人外发权限。"}, method)
            return ai.http(env, start, path.removeprefix("/api/ai/"), body_json, reply)
        if path == "/api/config-catalog" and not admin:
            return reply(start, "403 Forbidden", {"error": "配置管理仅限管理员入口"}, method)
        if path == "/api/baselines" and not (admin or publisher):
            return reply(start, "403 Forbidden", {"error": "基线操作仅限本机授权入口"}, method)
        if path in {"/api/scene-limits", "/api/scene-advice"} and method not in {"GET", "HEAD"} and not publisher:
            return reply(start, "403 Forbidden", {"error": "仅授权发布工作台可更新场景选型门限"}, method)
        remote_backup = remote and admin and path == "/api/backup"
        if path not in {"/api/workspace", "/api/config-catalog", "/api/baselines", "/api/scene-limits", "/api/scene-advice"} and not remote_backup:
            return reply(start, "404 Not Found", {"error": "地址不存在"}, method)
        try:
            if path == "/api/scene-advice" and method in {"GET", "HEAD"}:
                return reply(start, "200 OK", store.scene_advice(history=publisher), method)
            if path == "/api/scene-limits" and method in {"GET", "HEAD"}:
                return reply(start, "200 OK", store.scene_limits(history=publisher), method)
            if path == "/api/workspace" and method in {"GET", "HEAD"}:
                tag = None
                if gateway:
                    with gateway.state.lock:
                        if not authorized():
                            raise Problem("会话已过期。",401)
                        projection = parse_qs(env.get("QUERY_STRING", "")).get("projection")
                        light = projection == ["light"]
                        member = (method == "GET" and not admin and not publisher
                                  and p["id"].startswith("member:") and p["role"] in ("engineer", "analyst"))
                        known = env.get("HTTP_X_LAB_WORKSPACE_TAG", "")
                        if member and light:
                            state, tag = gateway.work.member_light(p, known)
                        elif member and projection == ["dual"] and known:
                            state, tag = gateway.work.member_dual(p, known)
                        else:
                            state = gateway.work.read(p, admin=admin, publisher=publisher,
                                                      comparison=method == "GET" and not light)
                else:
                    state = store.get(admin, publisher=publisher, comparison=method=="GET")
                if tag is not None and state is None:
                    return reply(start, "204 No Content", b"", method, workspace_tag=tag)
                return reply(start, "200 OK", state, method, workspace_tag=tag)
            if method != ("PUT" if path == "/api/workspace" else "POST"):
                return reply(start, "405 Method Not Allowed", {"error": "该接口不支持此请求方法"}, method)
            origin = env.get("HTTP_ORIGIN")
            if ((origin and urlsplit(origin).netloc.lower() != host.lower())
                    or env.get("HTTP_SEC_FETCH_SITE") == "cross-site"):
                raise ForbiddenChange("拒绝跨站写入")
            request = body_json(env)
            revision = request.get("revision")
            restore = path == "/api/workspace" and request.get("restore", False)
            if type(restore) is not bool:
                raise InvalidWorkspace("恢复标志无效")
            if gateway and (not grant or (path == "/api/workspace" and not (admin and restore))):
                raise Problem("已启用个人账号。请刷新并按操作提交。",403)
            recent = path != "/api/baselines" or request.get("action") != "preview"
            operation = {"/api/config-catalog": "catalog.change", "/api/backup": "workspace.backup",
                         "/api/scene-advice": "advice.rollback" if "restoreFrom" in request else "advice.publish",
                         "/api/scene-limits": "scene.rollback" if "restoreFrom" in request else "scene.publish",
                         "/api/baselines": "baseline.commit" if recent else "baseline.preview"}.get(
                             path, "workspace.restore" if restore else "workspace.save")
            action = "restore" if restore else "baseline" if path=="/api/baselines" else path.removeprefix("/api/")
            if grant and not grant.begin(operation, revision, recent=recent):
                if gateway:
                    gateway.work.govern(p,action,request,lambda:None,verified=False)
                payload = workspace_problem("STEP_UP_REQUIRED", "本次操作需要重新验证身份。", "请打开“身份复核”，完成验证后重试。")
                payload["requestId"] = grant.request_id
                return reply(start, "403 Forbidden", payload, method)
            actor = grant.actor if grant else None

            def before_restore(previous_revision, previous):
                grant.preserve_workspace(previous_revision, previous)
                # Only after authorization, validation and backup. Revoke before committing any new evidence.
                if gateway:
                    gateway.state.advance_restore()

            def perform():
                if remote_backup:
                    return store.get(admin=True)
                if path == "/api/scene-advice":
                    return store.publish_scene_advice(request, actor=actor)
                if path == "/api/scene-limits":
                    return store.publish_scene_limits(request, actor=actor)
                if path == "/api/config-catalog":
                    return store.change_catalog(revision, request, actor=actor)
                if path == "/api/baselines":
                    return store.baseline(request, admin=admin, publisher=publisher, actor=actor)
                return store.save(revision, request.get("workspace"), admin, publisher=publisher,
                                  restore=restore, bindings=request.get("bindings"), actor=actor,
                                  before_restore=before_restore if grant else None)
            if gateway:
                with gateway.state.lock:
                    if not authorized():
                        raise Problem("会话已过期。",401)
                    saved = gateway.work.govern(p,action,request,perform,verified=not recent or p["verified"])
            else:
                saved = perform()
            return reply(start, "200 OK", saved, method)
        except WorkspaceConflict:
            return reply(start, "409 Conflict", workspace_problem(
                "REVISION_STALE", "另一页面已更新，本次未保存。", "请保留输入，刷新后重新确认。"), method)
        except (ForbiddenChange, BaselineForbidden):
            return reply(start, "403 Forbidden", workspace_problem(
                "ACCESS_DENIED", "当前入口不能完成此操作。", "请核对权限，发布与管理操作需要授权入口。"), method)
        except (InvalidWorkspace, ValueError, RecursionError) as error:
            messages = {
                "建议档位不属于当前默认采样": ("ADVICE_SAMPLE_CHANGED", "建议档位不属于当前默认采样，未保存。",
                                           "请刷新场景选型并按当前采样重新选档。"),
                "该档位与实测条件或公网门限不符": ("ADVICE_INELIGIBLE", "建议档位与当前实测或门限不符，未保存。",
                                            "请复核场景、上下文和公网门限后重新选档。"),
                "导入存在重复或无效 Run 标识": ("IMPORT_ID_CONFLICT", "导入编号重复或无效。", "请核对来源和已有记录。"),
                "Run 对应的冻结配置版本或运行用例不匹配": (
                    "CONFIG_VERSION_CONFLICT", "结果与测试配置不匹配。", "请使用当次执行对应的模板。"),
                "新增 Run 需要匹配的导入批次": ("IMPORT_LINK_FAILED", "结果无法关联导入批次。", "请管理员核查导入记录。"),
                "结果导出表仅供查阅，请使用现场回填文件": ("FILE_INVALID", "结果导出表仅供查阅。", "请使用现场回填文件。"),
            }
            default = ("INVALID_INPUT", "未能处理当前内容。", "请核对所选记录和必填项，仍有问题请联系管理员。")
            if str(error).startswith("结果报告同义列冲突"):
                default = ("IMPORT_COLUMN_CONFLICT", "同一字段的多个报告列数值冲突，未保存。",
                           "请刷新工作台并检查导入预览，核对原报告后重试。")
            return reply(start, "400 Bad Request", workspace_problem(*messages.get(str(error), default)), method)
        except (sqlite3.Error, OSError, RuntimeError):
            return reply(start, "503 Service Unavailable", workspace_problem(
                "SERVICE_ERROR", "暂时无法确认操作结果。", "请先核对最新记录，避免重复提交。"), method)

    def app(env,start):
        try:
            return dispatch(env,start)
        except (Problem, AIError) as exc:
            return problem(start,exc)
        except WorkspaceConflict:
            return problem(start,Problem("工作区已更新，请重新核对。",409,"REVISION_STALE"))
        except (ForbiddenChange,BaselineForbidden):
            return problem(start,Problem("当前角色无此权限。",403,"ACCESS_DENIED"))
        except (InvalidWorkspace, TypeError, KeyError, ValueError, OverflowError, RecursionError, IndexError, AttributeError):
            if not gateway:
                raise
            return problem(start,Problem("数据无效，请重新核对。"))
        except (OSError,sqlite3.Error,RuntimeError):
            if not gateway:
                raise
            return problem(start,Problem("服务暂不可用，操作未确认，请核对后再试。",503))
    return app


def _operation(env):
    """Classify by a closed vocabulary. Never retain a path, query, tag or principal."""
    path = env.get("PATH_INFO", "/")
    for prefix in ("/member/", PREFIX + "/manage/", PREFIX + "/"):
        if path.startswith(prefix):
            path = path[len(prefix) - 1:]
            break
    if path == "/api/workspace":
        if env.get("REQUEST_METHOD") not in ("GET", "HEAD"):
            return "workspace.write"
        return {"projection=light": "workspace.light", "projection=dual": "workspace.dual",
                "": "workspace.full"}.get(env.get("QUERY_STRING", ""), "workspace.other")
    if path == "/api/work/imports/preview":
        return "import.preview"
    if path == "/api/work/imports/commit":
        return "import.commit"
    if path.startswith("/api/work/"):
        return "work"
    if path.startswith("/api/ai/"):
        return "ai"
    if path.startswith("/api/account/"):
        return "account"
    if path in ("/", "/index.html", "/admin.html"):
        return "asset" if env.get("QUERY_STRING", "").startswith("asset=") else "page"
    return "other"


class _MeasuredSite:
    """Bounded process totals for the named site's synchronous, buffered WSGI responses."""

    limits_ms = (10, 25, 50, 100, 200, 500, 1000, 2000, 5000)

    def __init__(self, app, team_lock):
        self.app = app
        self.team_lock = team_lock
        self._guard = Lock()
        self._started = perf_counter_ns()
        self._active = self._arrivals = 0
        self._rows = {}

    def __call__(self, env, start):
        if env.get("PATH_INFO") == "/healthz":
            return self.app(env, start)
        key = _operation(env)
        began = perf_counter_ns()
        with self._guard:
            self._arrivals += 1
            self._active += 1
        code = ""
        size = 0

        def capture(status, headers, *args):
            nonlocal code
            code = status[:3]
            return start(status, headers, *args)

        with self.team_lock.measure() as timing:
            outcome = "exception"
            try:
                result = self.app(env, capture)
                # All current responses are lists/tuples. Never consume a future stream.
                if isinstance(result, (list, tuple)):
                    size = sum(map(len, result))
                outcome = code[0] + "xx" if code[:1] in ("2", "3", "4", "5") else "exception"
                return result
            finally:
                elapsed = perf_counter_ns() - began
                with self._guard:
                    self._active -= 1
                    if key not in self._rows:
                        self._rows[key] = dict(completed=0, unchanged=0, bytes=0,
                                               totalUs=0, maxUs=0, waitUs=0, holdUs=0,
                                               bins=[0] * (len(self.limits_ms) + 1))
                    row = self._rows[key]
                    row["completed"] += 1
                    row[outcome] = row.get(outcome, 0) + 1
                    row["unchanged"] += code == "204" and outcome == "2xx"
                    row["bytes"] += size
                    row["totalUs"] += elapsed // 1000
                    row["maxUs"] = max(row["maxUs"], elapsed // 1000)
                    row["waitUs"] += timing.wait // 1000
                    row["holdUs"] += timing.hold // 1000
                    row["bins"][bisect_left(self.limits_ms, elapsed / 1_000_000)] += 1

    def snapshot(self):
        with self._guard:
            return dict(uptimeMs=(perf_counter_ns() - self._started) // 1_000_000,
                        arrivals=self._arrivals, active=self._active, limitsMs=self.limits_ms,
                        operations={k: dict(v, bins=v["bins"].copy()) for k, v in self._rows.items()})


def named_site(store, dist, origin, *, create=False, transport=None):
    auth = AdminState(store.path.parent / "super-admin")
    gateway = Gateway(store,auth,origin,create=create,transport=transport)
    gateway.work.bind_package(dist)
    # Lifetime is one site construction. Do not reuse templates after redeploy.
    options = dict(gateway=gateway, templates={})
    public = gateway.mount(make_app(store, dist, **options), body_json)
    workbench = make_app(store, dist, publisher=True, admin_url=MANAGEMENT, remote=True, **options)
    management = make_app(store, dist, admin=True, normal_url=WORKBENCH, remote=True, **options)
    app = mount(public, workbench, management, auth, origin)
    return _MeasuredSite(app, gateway.state.lock), gateway


def serve(store, dist, editor_port, admin_port, catalog_port, super_admin_origin=None, personal=False):
    from waitress import create_server

    normal_url = f"http://127.0.0.1:{admin_port}/index.html"
    admin_url = f"http://127.0.0.1:{catalog_port}/admin.html"
    with ExitStack() as listeners:
        def listener(app, port, threads):
            server = create_server(app, host="127.0.0.1", port=port,
                                   max_request_body_size=MAX_BODY, threads=threads)
            listeners.callback(server.close)
            return server

        listeners.enter_context(exclusive(store))
        converted = personal_enabled(store)
        named = personal or converted
        if named:
            if not super_admin_origin:
                raise ValueError("已启用个人账号，必须配置 HTTPS 管理入口。")
            if not converted:
                # Verify the rescue identity and package before modifying even the sidecar.
                AdminState(store.path.parent / "super-admin").configured(super_admin_origin)
                for mode in ("public", "guest", "local", "admin"):
                    navigation_page(Path(dist), mode, None)
                archive = store.path.with_name(store.path.name + ".pre-personal-" + uuid4().hex + ".sqlite")
                store.backup(archive)
                print(f"Verified pre-conversion backup {archive}", flush=True)
            public_app, gateway = named_site(store, dist, super_admin_origin, create=personal)
        else:
            public_app = make_app(store, dist)
        if super_admin_origin and not named:
            auth = AdminState(store.path.parent / "super-admin")
            remote_workbench = make_app(store, dist, publisher=True, admin_url=MANAGEMENT, remote=True)
            remote_management = make_app(store, dist, admin=True, normal_url=WORKBENCH, remote=True)
            public_app = mount(public_app, remote_workbench, remote_management, auth, super_admin_origin)
        editor = listener(public_app, editor_port, 4)
        def personal_only(env,start):
            if env.get("PATH_INFO")=="/healthz":
                info = {"status": "ok", "personal": True}
                if (env.get("QUERY_STRING") == "metrics=1" and env.get("REQUEST_METHOD") == "GET"
                        and env.get("REMOTE_ADDR") == "127.0.0.1"
                        and env.get("HTTP_HOST") == f"127.0.0.1:{catalog_port}"
                        and env.get("SERVER_PORT") == str(catalog_port)
                        and env.get("HTTP_X_LAB_METRICS") == "1" and not env.get("HTTP_ORIGIN")):
                    info["requests"] = public_app.snapshot()
                    info["maintenance"] = gateway.maintenance_stats()
                    # A momentary queue depth only. Do not replace the server's dispatcher.
                    queue = getattr(getattr(editor, "task_dispatcher", None), "queue", None)
                    info["queued"] = len(queue) if queue is not None else None
                return reply(start, "200 OK", info)
            if env.get("PATH_INFO","").startswith(("/ops/", "/api/ops/")):
                return reply(start,"404 Not Found",{"error":"地址不存在。"})
            return reply(start,"403 Forbidden",{"error":"当前库已启用个人账号，请使用 HTTPS 管理入口。"})
        publisher = listener(personal_only if named else make_app(store, dist, publisher=True, admin_url=admin_url), admin_port, 2)
        admin = listener(personal_only if named else make_app(store, dist, admin=True, normal_url=normal_url), catalog_port, 2)
        for name, server in (("publisher", publisher), ("admin", admin)):
            Thread(target=server.run, name=f"lab-local-{name}", daemon=True).start()
        print(f"Workbench upstream http://127.0.0.1:{editor_port}/", flush=True)
        if named:
            print(f"Members {super_admin_origin}/member/login", flush=True)
        else:
            print(f"Local workbench {normal_url}", flush=True)
            print(f"Local administration {admin_url}", flush=True)
        editor.run()

def print_summary(store):
    current = store.get(admin=True)
    state = current["workspace"]
    with closing(store.connect()) as connection:
        integrity = connection.execute("PRAGMA integrity_check").fetchone()[0]
        orphan_count = len(connection.execute("PRAGMA foreign_key_check").fetchall())
    print(json_text({"revision": current["revision"], "integrity": integrity, "orphans": orphan_count,
                     **{key: len(state.get(key, [])) for key in ("suites", "results", "imports", "trash", "audit")},
                     "published": sum(1 for item in state["results"] if item.get("published"))}))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", type=Path, required=True, help="SQLite file outside the site's assets")
    commands = parser.add_subparsers(dest="command", required=True)
    seed = commands.add_parser("seed", help="Import a schema 6 workspace into a new database")
    seed.add_argument("workspace", type=Path)
    backup = commands.add_parser("backup", help="Create and verify a consistent SQLite copy")
    backup.add_argument("destination", type=Path)
    commands.add_parser("status", help="Check database integrity and record counts")
    run = commands.add_parser("serve", help="Start the loopback workbench and admin listeners")
    run.add_argument("--dist", type=Path, default=ROOT / "dist")
    run.add_argument("--super-admin-origin", help="Dedicated administrator route on this HTTPS origin")
    run.add_argument("--personal", action="store_true", help="Enable named accounts for this database (sticky, requires HTTPS)")
    run.add_argument("--editor-port", type=int, default=8766)
    run.add_argument("--admin-port", type=int, default=8767, help="Existing local workbench port")
    run.add_argument("--catalog-port", type=int, default=8768, help="Dedicated loopback administration port")
    args = parser.parse_args()
    try:
        store = WorkspaceStore(args.db)
        if args.command == "seed":
            data = json.loads(args.workspace.read_text(encoding="utf-8-sig"))
            store.save(0, data, admin=True, seed=True)
            print_summary(store)
        elif args.command == "backup":
            store.backup(args.destination)
            print(args.destination)
        elif args.command == "status":
            print_summary(store)
        else:
            ports = (args.editor_port, args.admin_port, args.catalog_port)
            if len(set(ports)) != 3 or any(not 1 <= port <= 65535 for port in ports):
                parser.error("The shared editor, local workbench and administrator require separate valid ports.")
            serve(store, args.dist, *ports, super_admin_origin=args.super_admin_origin, personal=args.personal)
    except (OSError, ValueError, RuntimeError, WorkspaceConflict, sqlite3.Error) as error:
        parser.exit(1, f"{error}\n")


if __name__ == "__main__":
    main()
