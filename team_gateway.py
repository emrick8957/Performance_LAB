"""HTTPS entry points for the opt-in personal workspace. No browser-supplied roles."""

import hmac
import json
import os
import secrets
import sqlite3
import threading
import time
from contextlib import closing, contextmanager
from html import escape
from http import HTTPStatus
from http.cookies import CookieError, SimpleCookie
from pathlib import Path
from urllib.parse import urlsplit
from uuid import uuid4

from ai_scope import AIError
from super_admin import (
    CLIENT_HEADER,
    LIFETIME,
    STEP_UP,
    TLS_HEADER,
    https_origin,
    redirect,
    send,
    session_token,
)
from team_state import Problem, TeamState, digest, event

MEMBER_COOKIE = "__Secure-LabMember"
LOGIN = "/member/login"
HOME = "/member/index.html"
IDLE_PATHS = {
    "ai/preferences",
    "ai/poll",
    "ai/usage",
    "ai/history",
    "ai/read",
    "account/check",
    "team/ai/state",
    "team/ai/usage",
    "team/users/list",
}
SHARED_EXPORT = {"/api/work/exports/preview", "/api/work/exports/issue"}
TEMP_OPS = {"scope", "scene-evaluate", "preferences", "preview", "start", "poll", "cancel", "clear"}
CLEANUP_INTERVAL = 3600
CLEANUP_RETRY = 60


def personal_enabled(store):
    if any(
        Path(str(store.path.resolve()) + ext).exists()
        for ext in (".team-private", ".team-watermark.sqlite")
    ):
        return True
    with closing(store.connect()) as db:
        return (
            db.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name IN ('team_events','work_identity')"
            ).fetchone()
            is not None
        )


@contextmanager
def exclusive(store):
    """Release the OS lease on process exit. Never allow two writers on one named database."""
    with open(str(store.path.resolve()) + ".team.lock", "a+b") as lease:
        lease.seek(0)
        if os.name == "nt":
            import msvcrt

            msvcrt.locking(lease.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl

            fcntl.flock(lease, fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield


def _cookie(env):
    c = SimpleCookie()
    try:
        c.load(env.get("HTTP_COOKIE", ""))
    except CookieError:
        return ""
    return c[MEMBER_COOKIE].value if MEMBER_COOKIE in c else ""


def _set_cookie(raw):
    return (
        "Set-Cookie",
        f"{MEMBER_COOKIE}={raw}; Path=/member/; Secure; HttpOnly; SameSite=Strict; Max-Age={LIFETIME if raw else 0}",
    )


def _json(start, status, payload, cookie=None):
    body = json.dumps(
        payload, ensure_ascii=False, allow_nan=False, separators=(",", ":")
    ).encode()
    headers = [] if cookie is None else [_set_cookie(cookie)]
    return send(start, "POST", f"{status} {HTTPStatus(status).phrase}", body, headers)


def problem(start, exc):
    code = getattr(exc, "code", "TEAM_ERROR")
    return _json(
        start,
        exc.status,
        {
            "error": str(exc),
            "code": code,
            "requestId": getattr(exc, "request_id", None) or uuid4().hex,
        },
    )


def _check_post(env, origin, p=None):
    if (
        env["REQUEST_METHOD"] != "POST"
        or env.get("HTTP_ORIGIN") != origin
        or env.get("HTTP_SEC_FETCH_SITE", "same-origin") != "same-origin"
        or (
            p
            and not hmac.compare_digest(
                env.get("HTTP_X_LAB_CSRF", "").encode(), p["csrf"].encode()
            )
        )
    ):
        raise Problem("会话或页面身份已变化，请重新打开工作台。", 403, "STALE_PAGE")


class Gateway:
    def __init__(self, store, auth, origin, *, create=False, transport=None):
        from team_ai import TeamAI
        from team_work import Work

        self.origin = https_origin(origin)
        self.host = urlsplit(self.origin).netloc.lower()
        auth.configured(self.origin)
        with closing(auth.connect()) as db:
            identity = db.execute(
                "SELECT username,salt,enabled FROM account WHERE singleton=1"
            ).fetchone()
            if not identity or not identity["enabled"]:
                raise ValueError("请先在受控 HTTPS 入口启用超级管理员。")
            self.admin_id = "admin:" + digest(
                identity["username"] + identity["salt"].hex()
            )
        self.state = TeamState(store, create=create and not personal_enabled(store))
        self.ai = TeamAI(self.state, **({"transport": transport} if transport else {}))
        self.work = Work(self.state)
        more = self.state.cleanup()
        now = time.monotonic()
        self._cleanup_lock = threading.Lock()
        self._cleanup_due = {
            "state": now + (CLEANUP_RETRY if more else CLEANUP_INTERVAL),
            "ai": now + CLEANUP_INTERVAL,
        }
        self.next_cleanup = min(self._cleanup_due.values())
        self._cleanup_stats = {
            name: dict(ok=0, more=0, deferred=0, failed=0) for name in self._cleanup_due
        }

    def maintenance_stats(self):
        """Fixed counters only. Health probes never wait behind cleanup or the team lock."""
        return {name: counts.copy() for name, counts in self._cleanup_stats.items()}

    def _maintenance(self):
        if time.monotonic() < self.next_cleanup or not self._cleanup_lock.acquire(False):
            return
        try:
            for name, service in (("state", self.state), ("ai", self.ai)):
                # A previous runner may have finished between the fast check and acquire.
                if time.monotonic() < self._cleanup_due[name]:
                    continue
                counts = self._cleanup_stats[name]
                try:
                    result = "more" if service.cleanup(scheduled=True) else "ok"
                except Exception as exc:
                    # Only transient lock contention in scheduled cleanup is deferrable.
                    # Never mask missing storage, integrity or watermark failures.
                    if not isinstance(exc, sqlite3.OperationalError) or (
                        getattr(exc, "sqlite_errorcode", 0) & 0xFF
                    ) not in (sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED):
                        counts["failed"] += 1
                        raise
                    result = "deferred"
                counts[result] += 1
                delay = CLEANUP_INTERVAL if result == "ok" else CLEANUP_RETRY
                self._cleanup_due[name] = time.monotonic() + delay
        finally:
            self.next_cleanup = min(self._cleanup_due.values())
            self._cleanup_lock.release()

    def mount(self, public, read):
        """Member paths are routed by Caddy before Basic auth and never served on HTTP."""

        def app(env, start):
            path = env.get("PATH_INFO", "/")
            if path != "/member" and not path.startswith("/member/"):
                return public(env, start)
            method = env["REQUEST_METHOD"]
            if (
                env.get(TLS_HEADER) != "verified"
                or env.get("HTTP_HOST", "").lower() != self.host
            ):
                return send(start, method, "404 Not Found")
            try:
                self._maintenance()
                raw = _cookie(env)
                if path in (LOGIN, "/member/activate", "/member/recover"):
                    if method in ("GET", "HEAD"):
                        body = Path(__file__).with_name("team_login.html").read_bytes()
                        return send(
                            start,
                            method,
                            "200 OK",
                            body,
                            [
                                (
                                    "Content-Security-Policy",
                                    "default-src 'none'; connect-src 'self'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'",
                                )
                            ],
                            "text/html; charset=utf-8",
                        )
                    _check_post(env, self.origin)
                    if int(env.get("CONTENT_LENGTH") or 0) > 4096:
                        raise Problem("请求过长。")
                    form = read(env)
                    with self.state.lock:
                        token, recovery = self.state.authenticate(
                            path.split("/")[-1], form, env.get(CLIENT_HEADER, "")
                        )
                        previous = self.state.session(raw)
                        if previous:
                            self.state.own(previous, "logout", {})
                    return _json(start, 200, {"recovery": recovery}, token)
                internal = path.removeprefix("/member") or "/"
                passive = (
                    internal.removeprefix("/api/") in IDLE_PATHS
                    or env.get("HTTP_X_LAB_PASSIVE") == "1"
                )
                p = self.state.session(
                    raw,
                    touch=not passive
                    and (method == "POST" or internal in ("/", "/index.html")),
                )
                if not p:
                    if method in ("GET", "HEAD") and internal in ("/", "/index.html"):
                        return redirect(start, method, LOGIN)
                    raise Problem("登录已失效，请重新登录。", 401, "SESSION_REQUIRED")
                if internal in ("/", "/index.html") or internal.startswith("/api/"):
                    if method not in ("GET", "HEAD"):
                        _check_post(env, self.origin, p)
                    return public(
                        {
                            **env,
                            "PATH_INFO": internal,
                            "lab.member": p,
                            "lab.authorized": lambda: bool(self.state.session(raw)),
                        },
                        start,
                    )
                raise Problem("地址不存在。", 404)
            except (Problem, AIError) as exc:
                return problem(start, exc)
            except (
                TypeError,
                ValueError,
                KeyError,
                UnicodeError,
                RecursionError,
                OverflowError,
            ):
                return problem(start, Problem("请核对登录信息。"))
            except (OSError, sqlite3.Error, RuntimeError):
                return problem(start, Problem("身份服务不可用，请稍后重试。", 503))

        return app

    def principal(self, env, grant, control):
        if grant:
            p = {
                "id": self.admin_id,
                "login": grant.actor,
                "name": grant.actor,
                "role": "admin",
                "export": True,
                "ai": True,
                "billing": self.admin_id,
                "epoch": self.state.restore_epoch,
                "request_id": grant.request_id,
                "session": grant.session["digest"].hex(),
                "csrf": grant.csrf,
                "control": control,
                "verified": 0
                <= grant.state.now() - grant.session["verified"]
                < STEP_UP,
            }
            raw = session_token(env)
            return (
                p,
                lambda: (
                    bool(grant.state.session(raw, touch=False))
                    and self.state.restore_epoch == p["epoch"]
                ),
            )
        if "lab.member" in env:
            return env["lab.member"], env["lab.authorized"]
        access = env.get("HTTP_X_PERFORMANCE_LAB_ACCESS")
        if access not in ("lab", "guest"):
            raise Problem("请通过认证入口访问。", 403)
        secure = (
            env.get("HTTP_X_PERFORMANCE_LAB_TEAM_TLS") == "https"
            and env.get("HTTP_HOST", "").lower() == self.host
        )
        enabled, epoch = self.state.shared()
        sid = env.get("HTTP_X_LAB_CSRF", "")
        if env["REQUEST_METHOD"] in ("GET", "HEAD"):
            seed = f"{int(time.time())}.{secrets.token_hex(16)}"
            sid = seed + "." + self.state._fingerprint(f"{access}/{epoch}/{seed}")
        else:
            parts = sid.split(".")
            if (
                len(parts) != 3
                or len(sid) > 150
                or not parts[0].isdigit()
                or not hmac.compare_digest(
                    parts[2].encode(),
                    self.state._fingerprint(
                        f"{access}/{epoch}/{parts[0]}.{parts[1]}"
                    ).encode(),
                )
                or not 0 <= time.time() - int(parts[0]) < 1800
            ):
                raise Problem("共享页面已过期，请刷新。", 403, "STALE_PAGE")
        p = {
            "id": "shared:" + access,
            "name": "共享 " + access,
            "login": access,
            "role": "shared" if access == "lab" else "visitor",
            "export": False,
            "ai": secure and enabled and access == "lab",
            "billing": "shared:lab",
            "epoch": epoch,
            "request_id": uuid4().hex,
            "session": digest(sid),
            "csrf": sid,
            "verified": False,
            "control": False,
        }
        return (
            p,
            lambda: (
                self.state.shared()[1] == epoch
                and time.time() - int(sid.split(".")[0]) < 1800
            ),
        )

    def page(self, p, prefix, shell):
        member = p["id"].startswith("member:")
        admin = p["role"] == "admin"
        api = (
            ("/super-admin/manage" if p["control"] else "/super-admin")
            if admin
            else "/member"
            if member
            else ""
        )
        info = {
            k: p[k] for k in ("id", "name", "login", "role", "ai", "export", "epoch")
        }
        info.update(
            api=api,
            csrf=p["csrf"],
            member=member,
            admin=admin,
            control=p["control"],
            loginUrl=self.origin + LOGIN,
        )
        attrs = ' data-team="' + escape(json.dumps(info, ensure_ascii=False)) + '"'
        if not admin:
            attrs += f' data-lab-api="{api}" data-lab-csrf="{escape(p["csrf"])}"'
            shell = shell.replace("<span>游客 · 只读</span>", "")
        return prefix.replace(b"<body ", ("<body" + attrs + " ").encode(), 1), shell

    def route(self, env, start, p, authorized, read):
        path = env.get("PATH_INFO", "")
        self._maintenance()
        if not path.startswith("/api/"):
            return None
        op = path.removeprefix("/api/")
        if env["REQUEST_METHOD"] in ("GET", "HEAD") and op in (
            "workspace",
            "scene-limits",
            "scene-advice",
        ):
            return None
        shared = p["id"].startswith("shared:")
        if (
            shared
            and path not in SHARED_EXPORT
            and not (p["ai"] and op.startswith("ai/") and op[3:] in TEMP_OPS)
        ):
            raise Problem("共享入口仅供浏览。写入请登录个人账号。", 403)
        if shared and path in SHARED_EXPORT:
            origin = env.get("HTTP_ORIGIN", "")
            if urlsplit(origin).netloc.lower() != env.get("HTTP_HOST", "").lower():
                raise Problem("仅限当前工作台。", 403)
        else:
            origin = self.origin
        # Restore is the only retained PUT. All other changes must use typed commands.
        if op == "workspace" and env["REQUEST_METHOD"] == "PUT" and p["control"]:
            return None
        _check_post(env, origin, p)
        if op.startswith(("ai/", "team/ai/", "team/users/", "account/")):
            if int(env.get("CONTENT_LENGTH") or "0") > 1024 * 1024:
                raise Problem("请求内容过大。", 413)
        elif op not in ("baselines",) and not op.startswith("work/"):
            return None
        if op == "baselines" and p["role"] == "admin":
            return None
        data = read(env)
        if op.startswith(("ai/", "team/ai/")):
            management = op.startswith("team/")
            if management != p["control"] or p["role"] == "visitor":
                raise Problem("当前角色不能访问此入口。", 403)
            action = op.split("ai/", 1)[1]
            if not action or "/" in action:
                raise Problem("无此服务。", 404)
            if management and (
                p["role"] != "admin"
                or (not p["verified"] and action not in ("state", "usage", "quote"))
            ):
                raise Problem("请在管理员入口先完成身份复核。", 403, "STEP_UP_REQUIRED")
            if not authorized():
                raise Problem("会话已变化。", 401)
            result = self.ai.handle(
                p, ("admin/" if management else "") + action, data, authorized
            )
            return _json(start, 200, result)
        with self.state.lock:
            if not authorized():
                raise Problem("登录状态已过期。", 401)
            if op.startswith("team/users/"):
                try:
                    result = self.state.manage(p, op[11:], data)
                except Problem as error:
                    with self.state.transaction() as db:
                        event(
                            db,
                            p,
                            "成员管理",
                            "账号",
                            "拒绝" if error.status == 403 else "失败",
                            module="成员",
                        )
                    raise
            elif op == "account/view" and p["id"].startswith("member:"):
                # The session, origin, CSRF and current permissions were checked above.
                with closing(self.state.store.connect()) as conn:
                    rev = conn.execute("SELECT revision FROM workspace_meta WHERE singleton=1").fetchone()[0]
                result = {
                    "id": p["id"], "role": p["role"], "epoch": p["epoch"],
                    "revision": rev, "restoreEpoch": self.state.restore_epoch,
                }
            elif op == "account/check":
                result = {"ok": True, "epoch": p["epoch"]}
            elif op.startswith("account/") and p["id"].startswith("member:"):
                result = self.state.own(p, op[8:], data)
                if op == "account/logout":
                    return _json(start, 200, result, "")
            elif op == "baselines":
                self.work.govern(p, "baseline", data, lambda: None, verified=False)
                raise Problem("仅管理员可发布。", 403)
            elif op.startswith("work/"):
                result = self.work.handle(p, op[5:], data)
            else:
                raise Problem("无此操作。", 404)
            return _json(start, 200, result)
