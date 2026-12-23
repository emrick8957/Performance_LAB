"""Authentication and operational audit for the HTTPS LAB administrator."""
import argparse
import base64
from contextlib import closing
from dataclasses import dataclass, field
from datetime import datetime, timezone
import hashlib
import hmac
from html import escape
from http.cookies import CookieError, SimpleCookie
import json
import os
from pathlib import Path
import re
import secrets
import sqlite3
import time
from urllib.parse import parse_qs, urlsplit
from uuid import uuid4

PREFIX = "/super-admin"
LOGIN = PREFIX + "/login"
WORKBENCH = PREFIX + "/index.html"
MANAGEMENT = PREFIX + "/admin.html"
SESSION = PREFIX + "/session"
LOGOUT = PREFIX + "/logout"
COOKIE = "__Secure-LabSuperAdmin"
TOKEN = re.compile(r"[A-Za-z0-9_-]{43}")
ACCOUNT = re.compile(r"[a-z][a-z0-9-]{2,31}")
IDLE = 30 * 60
LIFETIME = 12 * 60 * 60
STEP_UP = 10 * 60
WINDOW = 5 * 60
PASSWORD_ROUNDS = 600_000
TLS_HEADER = "HTTP_X_PERFORMANCE_LAB_ADMIN_TLS"
CLIENT_HEADER = "HTTP_X_PERFORMANCE_LAB_ADMIN_CLIENT"
COOKIE_ATTRIBUTES = f"; Path={PREFIX}/; Secure; HttpOnly; SameSite=Strict"


def https_origin(value):
    parsed = urlsplit(value)
    if (parsed.scheme != "https" or not parsed.hostname or parsed.username is not None
            or parsed.password is not None or parsed.path or parsed.query or parsed.fragment):
        raise ValueError("Expected an HTTPS site origin")
    return "https://" + parsed.netloc.lower()


def password_hash(password, salt):
    return hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, PASSWORD_ROUNDS)


def totp(secret, step):
    digest = hmac.digest(secret, step.to_bytes(8, "big"), "sha1")
    offset = digest[-1] & 15
    return f"{(int.from_bytes(digest[offset:offset + 4], 'big') & 0x7fffffff) % 1_000_000:06d}"


def token_digest(token):
    return hashlib.sha256(token.encode("ascii")).digest()


def audit(connection, at, actor, event, outcome, request_id, revision=None):
    connection.execute("INSERT INTO audit VALUES (?, ?, ?, ?, ?, ?)",
                       (at, actor, event, outcome, request_id, revision))


class AdminState:
    def __init__(self, directory, *, clock=time.time):
        self.directory = Path(directory).resolve()
        self.path = self.directory / "access.sqlite"
        self.clock = clock

    def connect(self):
        connection = sqlite3.connect(self.path.as_uri() + "?mode=rw", uri=True, timeout=5)
        connection.row_factory = sqlite3.Row
        return connection

    def now(self):
        return int(self.clock())

    def configured(self, origin):
        with closing(self.connect()) as connection:
            account = connection.execute("SELECT origin FROM account WHERE singleton=1").fetchone()
        if account is None or account["origin"] != https_origin(origin):
            raise ValueError("The super administrator account belongs to a different HTTPS site")

    def provision(self, username, origin, password, secret):
        origin = https_origin(origin)
        if not ACCOUNT.fullmatch(username) or not self.directory.is_dir():
            raise ValueError("Use a named account and an existing private provisioning directory")
        salt = secrets.token_bytes(16)
        digest = password_hash(password, salt)
        self.path.touch(mode=0o600, exist_ok=False)
        try:
            with closing(self.connect()) as connection, connection:
                connection.executescript("""
                    CREATE TABLE account (
                        singleton INTEGER PRIMARY KEY CHECK (singleton=1),
                        username TEXT NOT NULL, origin TEXT NOT NULL, salt BLOB NOT NULL,
                        password BLOB NOT NULL, secret BLOB NOT NULL, enabled INTEGER NOT NULL,
                        last_step INTEGER NOT NULL
                    );
                    CREATE TABLE sessions (
                        digest BLOB PRIMARY KEY, csrf TEXT NOT NULL, created INTEGER NOT NULL,
                        seen INTEGER NOT NULL, verified INTEGER NOT NULL
                    );
                    CREATE TABLE attempts (client TEXT NOT NULL, at INTEGER NOT NULL);
                    CREATE TABLE audit (
                        at INTEGER NOT NULL, actor TEXT, event TEXT NOT NULL,
                        outcome TEXT NOT NULL, request_id TEXT NOT NULL, revision INTEGER
                    );
                """)
                connection.execute("INSERT INTO account VALUES (1, ?, ?, ?, ?, ?, 1, -1)",
                                   (username, origin, salt, digest, secret))
                audit(connection, self.now(), username, "account.provision", "ok", uuid4().hex)
        except (OSError, sqlite3.Error):
            self.path.unlink(missing_ok=True)
            raise

    def control(self, command):
        with closing(self.connect()) as connection, connection:
            connection.execute("BEGIN IMMEDIATE")
            user = connection.execute("SELECT username FROM account WHERE singleton=1").fetchone()
            connection.execute("DELETE FROM sessions")
            if command in {"enable", "disable"}:
                connection.execute("UPDATE account SET enabled=?", (int(command == "enable"),))
            audit(connection, self.now(), user["username"], "account." + command, "ok", uuid4().hex)

    def record(self, actor, event, outcome, request_id, revision=None):
        with closing(self.connect()) as connection, connection:
            audit(connection, self.now(), actor, event, outcome, request_id, revision)

    def permit_attempt(self, client):
        now = self.now()
        with closing(self.connect()) as connection, connection:
            connection.execute("BEGIN IMMEDIATE")
            connection.execute("DELETE FROM attempts WHERE at <= ?", (now - WINDOW,))
            total, local = connection.execute(
                "SELECT COUNT(*), COALESCE(SUM(client=?), 0) FROM attempts", (client,)
            ).fetchone()
            if total >= 60 or local >= 8:
                return False
            connection.execute("INSERT INTO attempts VALUES (?, ?)", (client, now))
            return True

    def session(self, token, *, touch=True):
        if not TOKEN.fullmatch(token):
            return None
        now = self.now()
        with closing(self.connect()) as connection, connection:
            row = connection.execute(
                """SELECT sessions.*, username FROM sessions CROSS JOIN account
                   WHERE digest=? AND enabled=1 AND created>? AND seen>?""",
                (token_digest(token), now - LIFETIME, now - IDLE),
            ).fetchone()
            if touch and row and now - row["seen"] >= 30:
                connection.execute("UPDATE sessions SET seen=? WHERE digest=? AND seen<?",
                                   (now, row["digest"], now))
            return row

    def authenticate(self, form, client, session=None):
        event = "session.verify" if session else "session.login"
        request_id = uuid4().hex
        if not self.permit_attempt(client):
            return "limited", None
        with closing(self.connect()) as connection:
            account = connection.execute("SELECT * FROM account WHERE singleton=1").fetchone()
        password = form.get("password", "")
        matched = session is not None or (
            len(password) <= 256
            and hmac.compare_digest(password_hash(password, account["salt"]), account["password"])
            and form.get("username") == account["username"]
        )
        now = self.now()
        code = form.get("code", "")
        step = None
        if matched and re.fullmatch(r"[0-9]{6}", code):
            step = next((value for value in range(now // 30 - 1, now // 30 + 2)
                         if value >= 0 and hmac.compare_digest(totp(account["secret"], value), code)), None)
        with closing(self.connect()) as connection, connection:
            connection.execute("BEGIN IMMEDIATE")
            current = None
            if session:
                current = connection.execute(
                    "SELECT 1 FROM sessions WHERE digest=? AND created>? AND seen>?",
                    (session["digest"], now - LIFETIME, now - IDLE),
                ).fetchone()
            accepted = step is not None and (not session or current is not None) and connection.execute(
                "UPDATE account SET last_step=? WHERE enabled=1 AND last_step<? AND secret=? AND password=?",
                (step, step, account["secret"], account["password"]),
            ).rowcount == 1
            actor = account["username"] if accepted or session else None
            audit(connection, now, actor, event, "ok" if accepted else "denied", request_id)
            if not accepted:
                return "denied", None
            if session:
                connection.execute("UPDATE sessions SET seen=?, verified=? WHERE digest=?",
                                   (now, now, session["digest"]))
                return "ok", None
            token = secrets.token_urlsafe(32)
            connection.execute("DELETE FROM sessions WHERE created<=? OR seen<=?", (now - LIFETIME, now - IDLE))
            connection.execute("INSERT INTO sessions VALUES (?, ?, ?, ?, ?)",
                               (token_digest(token), secrets.token_urlsafe(32), now, now, now))
            return "ok", token

    def logout(self, session):
        with closing(self.connect()) as connection, connection:
            connection.execute("DELETE FROM sessions WHERE digest=?", (session["digest"],))
            audit(connection, self.now(), session["username"], "session.logout", "ok", uuid4().hex)


@dataclass
class Grant:
    state: AdminState
    session: sqlite3.Row
    request_id: str = field(default_factory=lambda: uuid4().hex)
    operation: str = ""
    revision: int | None = None

    @property
    def actor(self):
        return self.session["username"]

    @property
    def csrf(self):
        return self.session["csrf"]

    def begin(self, operation, revision, *, recent=True):
        self.revision = revision if type(revision) is int and 0 <= revision <= 2**53 - 1 else None
        if recent and not 0 <= self.state.now() - self.session["verified"] < STEP_UP:
            self.state.record(self.actor, operation, "step_up_required", self.request_id, self.revision)
            return False
        self.state.record(self.actor, operation, "started", self.request_id, self.revision)
        self.operation = operation
        return True

    def complete(self, status):
        if self.operation:
            self.state.record(self.actor, self.operation, status, self.request_id, self.revision)

    def preserve_workspace(self, revision, workspace):
        moment = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        backup = self.state.directory / f"workspace-before-restore-{revision}-{moment}-{self.request_id}.json"
        pending = backup.with_suffix(".pending")
        try:
            with pending.open("x", encoding="utf-8") as handle:
                json.dump(workspace, handle, ensure_ascii=False, separators=(",", ":"))
                handle.flush()
                os.fsync(handle.fileno())
            pending.replace(backup)
        finally:
            pending.unlink(missing_ok=True)


def form_data(env):
    if env.get("CONTENT_TYPE", "").partition(";")[0] != "application/x-www-form-urlencoded":
        raise ValueError("Expected a form submission")
    size = int(env.get("CONTENT_LENGTH") or 0)
    if not 0 < size <= 4096:
        raise ValueError("Invalid form size")
    fields = parse_qs(env["wsgi.input"].read(size).decode("ascii"), keep_blank_values=True,
                      max_num_fields=5, errors="strict")
    if any(len(values) != 1 for values in fields.values()):
        raise ValueError("Repeated form field")
    return {key: values[0] for key, values in fields.items()}


def session_token(env):
    cookie = SimpleCookie()
    try:
        cookie.load(env.get("HTTP_COOKIE", ""))
    except CookieError:
        return ""
    return cookie[COOKIE].value if COOKIE in cookie else ""


def matches_csrf(submitted, session):
    return bool(TOKEN.fullmatch(submitted) and hmac.compare_digest(submitted, session["csrf"]))


def send(start, method, status, body=b"", headers=(), content_type="application/json; charset=utf-8"):
    start(status, [("Content-Type", content_type), ("Content-Length", str(len(body))), ("Cache-Control", "no-store"),
                   ("X-Content-Type-Options", "nosniff"), ("X-Frame-Options", "DENY"), ("Referrer-Policy", "same-origin"),
                   *headers])
    return [] if method == "HEAD" else [body]


def redirect(start, method, target, cookie=None):
    headers = [("Location", target)]
    if cookie is not None:
        age = LIFETIME if cookie else 0
        headers.append(("Set-Cookie", f"{COOKIE}={cookie}{COOKIE_ATTRIBUTES}; Max-Age={age}"))
    return send(start, method, "303 See Other", headers=headers)


def problem(start, method, status, message, code):
    body = json.dumps({"error": message, "code": code, "requestId": uuid4().hex}, ensure_ascii=False).encode()
    return send(start, method, status, body)


def access_page(start, method, *, session=None, status="200 OK", message=""):
    verify = session is not None
    title = "身份复核" if verify else "公网超级管理员登录"
    action = SESSION if verify else LOGIN
    fields = (f'<input type="hidden" name="csrf" value="{escape(session["csrf"])}">'
              if verify else '<label>账号<input name="username" autocomplete="username" required maxlength="32"></label>'
              '<label>密码<input type="password" name="password" autocomplete="current-password" required maxlength="256"></label>')
    guidance = ("请输入验证器中的新验证码。复核后可回到原页面重试操作。" if verify else
                "输入账号、密码和验证器中的六位验证码。")
    warning = f'<p class="message" role="alert">{escape(message)}</p>' if message else ""
    links = (f'<nav><a href="{WORKBENCH}">工作台</a> · <a href="{MANAGEMENT}">管理控制台</a></nav>' if verify else "")
    body = f"""<!doctype html><html lang="zh-CN"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>{title} · Performance LAB</title>
<style>
*{{box-sizing:border-box}}body{{margin:0;padding:24px;background:#f1f5f9;color:#18283d;font:16px/1.5 system-ui,sans-serif}}
main{{max-width:440px;margin:8vh auto;padding:28px;border:1px solid #cbd5e1;border-radius:12px;background:white}}
h1{{margin:4px 0;font-size:24px}}p{{margin:8px 0 18px}}label{{display:block;margin:12px 0}}
input,button{{display:block;width:100%;padding:10px;border:1px solid #94a3b8;border-radius:6px;font:inherit}}
button{{margin:18px 0 8px;color:white;background:#174b80;cursor:pointer}}.message{{color:#9f1239}}nav{{margin-top:16px}}
</style><main><strong>Performance LAB</strong><h1>{title}</h1><p>{guidance}</p>{warning}
<form method="post" action="{action}">{fields}
<label>验证码<input name="code" inputmode="numeric" autocomplete="one-time-code" pattern="[0-9]{{6}}" maxlength="6" required></label>
<button type="submit">{"复核身份" if verify else "登录"}</button></form>{links}</main></html>"""
    headers = [("Content-Security-Policy", "default-src 'none'; style-src 'unsafe-inline'; form-action 'self'; frame-ancestors 'none'; base-uri 'none'")]
    if status.startswith("429"):
        headers.append(("Retry-After", str(WINDOW)))
    return send(start, method, status, body.encode(), headers, "text/html; charset=utf-8")


def mount(public, workbench, management, state, origin):
    origin = https_origin(origin)
    host = urlsplit(origin).netloc
    state.configured(origin)

    def protected(env, start, method, path):
        # Background status checks must not extend a browser's idle session.
        background = ((method in ("GET", "HEAD") and path not in (PREFIX, PREFIX + "/", WORKBENCH, MANAGEMENT))
                      or env.get("HTTP_X_LAB_PASSIVE") == "1" or path.endswith((
            "/api/ai/preferences", "/api/ai/poll", "/api/ai/history", "/api/ai/usage",
            "/api/ai/read", "/api/account/check", "/api/team/ai/state", "/api/team/ai/usage", "/api/team/users/list")))
        session = state.session(session_token(env), touch=not background)
        reading = method in {"GET", "HEAD"}
        same_origin = env.get("HTTP_ORIGIN") == origin and env.get("HTTP_SEC_FETCH_SITE") != "cross-site"
        if path in {LOGIN, SESSION, LOGOUT}:
            if reading and path == LOGIN:
                return redirect(start, method, WORKBENCH) if session else access_page(start, method)
            if reading and path == SESSION:
                return access_page(start, method, session=session) if session else redirect(start, method, LOGIN)
            if method != "POST" or not same_origin or (path != LOGIN and not session):
                return problem(start, method, "403 Forbidden", "请求来源或会话无效。", "ACCESS_DENIED")
            try:
                form = form_data(env)
            except (ValueError, UnicodeError):
                return problem(start, method, "400 Bad Request", "表单内容无效。", "INVALID_INPUT")
            if path != LOGIN and not matches_csrf(form.get("csrf", ""), session):
                return problem(start, method, "403 Forbidden", "请求校验失败。", "ACCESS_DENIED")
            if path == LOGOUT:
                state.logout(session)
                return redirect(start, method, LOGIN, cookie="")
            if path == LOGIN and session:
                return redirect(start, method, WORKBENCH)
            verify = session if path == SESSION else None
            result, token = state.authenticate(form, env.get(CLIENT_HEADER, "")[:80], verify)
            if result == "ok":
                if verify:
                    return access_page(start, method, session=verify, message="身份已复核，可以回到原页面继续。")
                return redirect(start, method, WORKBENCH, cookie=token)
            status, message = (("429 Too Many Requests", "尝试次数过多，请稍后重试。") if result == "limited"
                               else ("401 Unauthorized", "校验失败，请检查账号信息并使用新的验证码。"))
            return access_page(start, method, session=verify, status=status, message=message)

        if path in {PREFIX, PREFIX + "/", WORKBENCH, MANAGEMENT} and reading:
            if not session:
                return redirect(start, method, LOGIN)
            if path in {PREFIX, PREFIX + "/"}:
                return redirect(start, method, WORKBENCH)
            target = management if path == MANAGEMENT else workbench
            internal = path.removeprefix(PREFIX)
        elif path.startswith((PREFIX + "/api/", PREFIX + "/manage/api/")):
            if not session:
                return problem(start, method, "401 Unauthorized", "会话已结束，请重新登录超级管理员入口。", "SESSION_REQUIRED")
            if not reading and (not same_origin or not matches_csrf(env.get("HTTP_X_LAB_CSRF", ""), session)):
                return problem(start, method, "403 Forbidden", "请求来源或安全令牌无效。", "ACCESS_DENIED")
            managed = path.startswith(PREFIX + "/manage/")
            target = management if managed else workbench
            internal = path.removeprefix(PREFIX + "/manage" if managed else PREFIX)
        else:
            return problem(start, method, "404 Not Found", "地址不存在。", "NOT_FOUND")

        grant = Grant(state, session)

        def finish(status, headers, exc_info=None):
            grant.complete(status.partition(" ")[0])
            return start(status, headers, exc_info)

        return target({**env, "PATH_INFO": internal, "lab.super_admin": grant}, finish)

    def app(env, start):
        path = env.get("PATH_INFO", "/")
        if path != PREFIX and not path.startswith(PREFIX + "/"):
            return public(env, start)
        method = env["REQUEST_METHOD"]
        if env.get(TLS_HEADER) != "verified" or env.get("HTTP_HOST", "").lower() != host:
            return problem(start, method, "404 Not Found", "地址不存在。", "NOT_FOUND")
        try:
            return protected(env, start, method, path)
        except (sqlite3.Error, OSError):
            return problem(start, method, "503 Service Unavailable", "安全服务暂不可用，请核对操作结果后重试。", "AUTH_UNAVAILABLE")

    return app


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--directory", type=Path, required=True, help="Existing ACL-restricted directory")
    commands = parser.add_subparsers(dest="command", required=True)
    provision = commands.add_parser("provision")
    provision.add_argument("--origin", required=True)
    provision.add_argument("--username", default="lab-super-admin")
    for command in ("revoke", "disable", "enable"):
        commands.add_parser(command)
    args = parser.parse_args()
    state = AdminState(args.directory)
    if args.command != "provision":
        state.control(args.command)
        print(args.command)
        return

    origin = https_origin(args.origin)
    password = secrets.token_urlsafe(32)
    secret = secrets.token_bytes(20)
    password_file = state.directory / "账号与入口.txt"
    factor_file = state.directory / "验证器设置.txt"
    created = []
    try:
        for path, text in (
            (password_file, f"入口  {origin}{PREFIX}/\n账号  {args.username}\n密码  {password}\n"),
            (factor_file, f"验证器名称  Performance LAB ({args.username})\n"
             f"设置密钥  {base64.b32encode(secret).decode()}\n类型  基于时间 (TOTP)\n"
             "位数  6\n周期  30 秒\n算法  SHA-1\n"),
        ):
            with path.open("x", encoding="utf-8-sig") as handle:
                created.append(path)
                handle.write(text)
        state.provision(args.username, origin, password, secret)
    except (OSError, ValueError, sqlite3.Error):
        for path in created:
            path.unlink(missing_ok=True)
        raise
    print("Account provisioned in the private directory.")


if __name__ == "__main__":
    main()
