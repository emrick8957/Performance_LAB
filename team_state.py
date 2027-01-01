"""Private identities, page sessions and append-only audit events for one named workspace."""

import hashlib
import hmac
import json
import os
import re
import secrets
import sqlite3
import threading
import time
import unicodedata
from contextlib import closing, contextmanager
from pathlib import Path
from uuid import uuid4

from super_admin import IDLE, LIFETIME, password_hash

ROLES = {"engineer", "analyst", "visitor"}
RESERVED = {
    "lab",
    "guest",
    "admin",
    "super-admin",
    "super_admin",
    "superadmin",
    "administrator",
    "publisher",
    "system",
    "root",
    "test",
    "shared",
    "member",
    "default",
    "team",
}
STALE = "账号已变化，请刷新列表后重新确认。"
TICKET = 24 * 3600
RETENTION = 180 * 86400
CLEANUP_BATCH = 128


class Problem(Exception):
    def __init__(self, message, status=400, code="INVALID_INPUT"):
        super().__init__(message)
        self.status = status
        self.code = code


def ensure_events(conn):
    conn.execute("""CREATE TABLE IF NOT EXISTS team_events(
        id TEXT PRIMARY KEY, at INTEGER NOT NULL, actor TEXT NOT NULL, name TEXT NOT NULL,
        login TEXT NOT NULL, role TEXT NOT NULL, action TEXT NOT NULL, obj TEXT NOT NULL,
        outcome TEXT NOT NULL, module TEXT NOT NULL, before_value TEXT NOT NULL, after_value TEXT NOT NULL,
        detail TEXT NOT NULL, links TEXT NOT NULL, request_id TEXT NOT NULL)""")
    conn.execute("CREATE INDEX IF NOT EXISTS te_actor ON team_events(actor,at DESC)")
    conn.execute("CREATE INDEX IF NOT EXISTS te_at ON team_events(at DESC)")
    conn.execute("CREATE INDEX IF NOT EXISTS te_request ON team_events(request_id)")


def event(
    conn,
    p,
    action,
    obj="",
    outcome="成功",
    *,
    module="业务",
    before="",
    after="",
    detail="",
    links=(),
):
    """Only pass controlled metadata. Never serialize request bodies, free text, or secrets."""
    eid = uuid4().hex

    def label(value):
        if isinstance(value, (dict, list, tuple)):
            value = json.dumps(value, ensure_ascii=False, separators=(",", ":"))
        return str(value)[:1024]

    conn.execute(
        "INSERT INTO team_events VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (
            eid,
            int(time.time()),
            p["id"],
            p["name"],
            p["login"],
            p["role"],
            action,
            label(obj),
            outcome,
            module,
            label(before),
            label(after),
            label(detail),
            json.dumps(list(links), ensure_ascii=False),
            p.get("request_id") or uuid4().hex,
        ),
    )
    return eid


def digest(s):
    return hashlib.sha256(s.encode("utf8")).hexdigest()


def text_field(data, key, limit=100):
    value = data.get(key)
    if (
        not isinstance(value, str)
        or not value.strip()
        or len(value) > limit
        or not value.isprintable()
    ):
        raise Problem("请核对填写内容。")
    return value.strip()


def canonical(s):
    return unicodedata.normalize("NFKC", s).strip().lower()


def strong(password):
    if (
        not isinstance(password, str)
        or not 12 <= len(password) <= 192
        or not password.strip()
    ):
        raise Problem("请设置 12 至 192 位新密码。")
    salt = secrets.token_bytes(24)
    return salt, password_hash(password, salt)


def public_user(row):
    return {
        k: row[k] for k in ("id", "login", "name", "role", "status", "billing", "epoch")
    } | {
        "ai": bool(row["ai"]),
        "export": bool(row["export_ok"]),
        "needTicket": row["status"] in ("pending", "reset")
        and (not row["ticket"] or row["until"] <= time.time()),
        "last": row["last_login"],
    }


def flags(r):
    return f"{r['role']} · AI {'开' if r['ai'] else '关'} · 摘要 {'开' if r['export'] else '关'} · {r['status']}"


def anonymous():
    return {
        "id": "anonymous",
        "name": "未认证",
        "login": "—",
        "role": "anonymous",
        "request_id": uuid4().hex,
    }


class TeamLock:
    """One reentrant lock. Only the outer acquisitions on a measured thread contribute."""

    def __init__(self):
        self._lock = threading.RLock()
        self._local = threading.local()

    @contextmanager
    def measure(self):
        previous = getattr(self._local, "current", None)
        sample = self._local.current = _LockTimes()
        try:
            yield sample
        finally:
            self._local.current = previous

    def __enter__(self):
        sample = getattr(self._local, "current", None)
        if sample is None:
            return self._lock.__enter__()
        if not sample.depth:
            # Use the same high-resolution clock as request totals, also on Windows Python 3.11.
            start = time.perf_counter_ns()
        acquired = self._lock.__enter__()
        if not sample.depth:
            sample.entered = time.perf_counter_ns()
            sample.wait += sample.entered - start
        sample.depth += 1
        return acquired

    def __exit__(self, *args):
        try:
            sample = getattr(self._local, "current", None)
            if sample is not None:
                sample.depth -= 1
                if not sample.depth:
                    sample.hold += time.perf_counter_ns() - sample.entered
        finally:
            self._lock.__exit__(*args)


class _LockTimes:
    __slots__ = ("depth", "entered", "wait", "hold")

    def __init__(self):
        self.depth = self.entered = self.wait = self.hold = 0


class TeamState:
    """One writer process. This lock also serializes last-mile work and assistant authorization."""

    def __init__(self, store, *, create=False):
        self.store = store
        self.lock = TeamLock()
        self.root = Path(str(store.path.resolve()) + ".team-private")
        self.path = self.root / "assistant.sqlite"
        self.watermark = Path(str(store.path.resolve()) + ".team-watermark.sqlite")
        initial = create and not self.path.exists() and not self.watermark.exists()
        if initial:
            self.root.mkdir(mode=0o700, exist_ok=True)
            self.path.touch(mode=0o600, exist_ok=False)
            self.watermark.touch(mode=0o600, exist_ok=False)
        if not self.path.is_file() or not self.watermark.is_file():
            raise RuntimeError("个人账号库不可用，禁止回落到共享写入。")
        with closing(self.connect()) as db:
            if initial:
                db.executescript("""
                CREATE TABLE IF NOT EXISTS team_meta(
                    singleton INTEGER PRIMARY KEY CHECK(singleton=1), wid TEXT NOT NULL, restore_epoch INTEGER NOT NULL,
                    shared INTEGER NOT NULL DEFAULT 0, share_epoch INTEGER NOT NULL DEFAULT 0,
                    pepper BLOB NOT NULL, cleanup INTEGER NOT NULL DEFAULT 0,
                    watermark INTEGER NOT NULL DEFAULT 0);
                CREATE TABLE IF NOT EXISTS members(
                    id TEXT PRIMARY KEY, login TEXT UNIQUE NOT NULL, name TEXT NOT NULL, roster TEXT NOT NULL,
                    billing TEXT NOT NULL, role TEXT NOT NULL CHECK(role IN ('engineer','analyst','visitor')),
                    ai INTEGER NOT NULL, export_ok INTEGER NOT NULL, epoch INTEGER NOT NULL DEFAULT 1,
                    status TEXT NOT NULL, resume TEXT, salt BLOB, password BLOB, recovery TEXT,
                    ticket TEXT UNIQUE, until INTEGER, last_login INTEGER);
                CREATE UNIQUE INDEX IF NOT EXISTS active_roster ON members(roster) WHERE status!='retired';
                CREATE TABLE IF NOT EXISTS member_sessions(
                    sid TEXT PRIMARY KEY, uid TEXT NOT NULL REFERENCES members(id), epoch INTEGER NOT NULL,
                    created INTEGER NOT NULL, seen INTEGER NOT NULL, csrf TEXT NOT NULL);
                CREATE INDEX IF NOT EXISTS session_uid ON member_sessions(uid);
                CREATE TABLE IF NOT EXISTS member_attempts(
                    client TEXT NOT NULL, at INTEGER NOT NULL);
                CREATE INDEX IF NOT EXISTS failed_client ON member_attempts(client,at);
                """)
                self._attach(db)
                db.execute("BEGIN IMMEDIATE")
                ensure_events(db)
                db.execute(
                    "INSERT OR IGNORE INTO team_meta(singleton,wid,restore_epoch,pepper) VALUES(1,?,1,?)",
                    (uuid4().hex, secrets.token_bytes(32)),
                )
                db.execute(
                    "CREATE TABLE fence.high_water(wid TEXT PRIMARY KEY, position INTEGER NOT NULL)"
                )
                db.execute(
                    "INSERT INTO fence.high_water SELECT wid,watermark FROM team_meta"
                )
                db.commit()
            else:
                self._attach(db)
            self._verify(db)
            meta = db.execute("SELECT * FROM team_meta").fetchone()
            if not meta:
                raise RuntimeError("个人账号库不完整。")
            self.wid = meta["wid"]
            self._pepper = meta["pepper"]
            self._restore = meta["restore_epoch"]
        self._prefix = ("LAB:" + self.wid + ":").encode()

    def connect(self, *, scheduled=False):
        db = sqlite3.connect(self.path.as_uri() + "?mode=rw", uri=True, timeout=0 if scheduled else 8)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys=ON")
        db.execute("PRAGMA secure_delete=ON")
        return db

    def _attach(self, db):
        # Separate from private snapshots. Atomic commit uses SQLite rollback journals.
        db.execute(
            "ATTACH DATABASE ? AS fence", (self.watermark.as_uri() + "?mode=rw",)
        )
        for schema in ("main", "fence"):
            if db.execute(f"PRAGMA {schema}.journal_mode").fetchone()[0] != "delete":
                raise RuntimeError("请在隔离副本中核验私有库日志模式。")

    @staticmethod
    def _verify(db):
        if not db.execute("""SELECT 1 FROM team_meta m JOIN fence.high_water f ON
                     m.wid=f.wid AND m.watermark=f.position WHERE m.singleton=1""").fetchone():
            raise RuntimeError(
                "私有库与撤销、删除及计费水位不一致。请先恢复到最新状态。"
            )

    @contextmanager
    def transaction(self, *, scheduled=False):
        # Connection-wide timeout also covers the attached watermark. The same
        # immediate transaction, verification and atomic commit apply in both modes.
        with self.lock, closing(self.connect(scheduled=scheduled)) as db, db:
            self._attach(db)
            db.execute("BEGIN IMMEDIATE")
            self._verify(db)
            yield db
            if db.total_changes:
                db.execute("UPDATE team_meta SET watermark=watermark+1")
                db.execute(
                    "UPDATE fence.high_water SET position=position+1 WHERE wid=?",
                    (self.wid,),
                )

    def seal(self, data):
        from ai_service import protect

        if os.name != "nt":
            raise Problem("团队私有存储需要 Windows 服务用户的 DPAPI。", 503)
        return protect(self._prefix + data)

    def unseal(self, data):
        from ai_service import protect

        if os.name != "nt":
            raise Problem("团队私有存储不可用。", 503)
        plain = protect(data, decrypt=True)
        if not plain.startswith(self._prefix):
            raise Problem("私有数据与工作区不匹配。", 503)
        return plain[len(self._prefix) :]

    @property
    def restore_epoch(self):
        return self._restore

    def advance_restore(self):
        with self.transaction() as db:
            db.execute(
                "UPDATE team_meta SET restore_epoch=restore_epoch+1,share_epoch=share_epoch+1"
            )
            db.execute("DELETE FROM member_sessions")
        self._restore += 1

    def cleanup(self, *, scheduled=False):
        """Bound each table's writes. Authorization and expiry are enforced at point of use."""
        now = int(time.time())
        with self.lock, closing(self.connect(scheduled=scheduled)) as db:
            if db.execute("SELECT cleanup FROM team_meta").fetchone()[0] > now - 3600:
                return False

            def prune_events(conn):
                return conn.execute(
                    "DELETE FROM team_events WHERE rowid IN "
                    "(SELECT rowid FROM team_events WHERE at<=? ORDER BY at LIMIT ?)",
                    (now - RETENTION, CLEANUP_BATCH),
                ).rowcount

            with closing(self.store.connect()) as business, business:
                if scheduled:
                    business.execute("PRAGMA busy_timeout=0")
                events = prune_events(business)
            with db:
                private_events = prune_events(db)
                sessions = db.execute(
                    "DELETE FROM member_sessions WHERE rowid IN "
                    "(SELECT rowid FROM member_sessions WHERE seen<=? OR created<=? LIMIT ?)",
                    (now - IDLE, now - LIFETIME, CLEANUP_BATCH),
                ).rowcount
                attempts = db.execute(
                    "DELETE FROM member_attempts WHERE rowid IN "
                    "(SELECT rowid FROM member_attempts WHERE at<=? LIMIT ?)",
                    (now - 300, CLEANUP_BATCH),
                ).rowcount
                tickets = db.execute(
                    "UPDATE members SET ticket=NULL,until=NULL WHERE rowid IN "
                    "(SELECT rowid FROM members WHERE until<=? LIMIT ?)", (now, CLEANUP_BATCH)
                ).rowcount
                # Leave the persisted hourly deadline due until the last partial batch.
                if max(events, private_events, sessions, attempts, tickets) == CLEANUP_BATCH:
                    return True
                db.execute("UPDATE team_meta SET cleanup=?", (now,))
                return False

    def shared(self):
        with closing(self.connect()) as db:
            row = db.execute("SELECT shared,share_epoch FROM team_meta").fetchone()
            return bool(row[0]), row[1]

    def members(self):
        with closing(self.connect()) as db:
            return [
                public_user(r)
                for r in db.execute("SELECT * FROM members ORDER BY rowid DESC")
            ]

    def _fingerprint(self, text):
        return hmac.digest(self._pepper, text.encode(), "sha256").hex()

    def _invalidate(self, db, uid):
        db.execute("DELETE FROM member_sessions WHERE uid=?", (uid,))
        db.execute(
            "UPDATE members SET epoch=epoch+1,ticket=NULL,until=NULL WHERE id=?", (uid,)
        )

    def _issue(self, db, p, uid, status):
        raw = secrets.token_urlsafe(32)
        now = int(time.time())
        db.execute(
            "UPDATE members SET status=?, ticket=?, until=? WHERE id=?",
            (status, digest(raw), now + TICKET, uid),
        )
        event(
            db,
            p,
            "签发激活凭证" if status == "pending" else "签发重置凭证",
            uid,
            module="成员",
        )
        return {"ticket": raw, "expires": now + TICKET}

    def _new(self, db, p, data, prior, reserved):
        name = text_field(data, "name", 40)
        login = canonical(text_field(data, "login", 32))
        if (
            not re.fullmatch(r"[a-z][a-z0-9_-]{2,31}", login)
            or login in RESERVED
            or login == reserved
            or db.execute("SELECT 1 FROM members WHERE login=?", (login,)).fetchone()
        ):
            raise Problem("登录名需以字母开头，3 至 32 位，不能重复或使用系统名。")
        uid = "member:" + uuid4().hex
        if prior:
            if prior["status"] != "disabled" or data.get("confirmed") is not True:
                raise Problem("补开前请先停用原账号，并独立核验本人。")
            roster, billing = prior["roster"], prior["billing"]
            role, ai, export = prior["role"], prior["ai"], prior["export_ok"]
            self._invalidate(db, prior["id"])
            db.execute(
                "UPDATE members SET status='retired',salt=NULL,password=NULL,recovery=NULL WHERE id=?",
                (prior["id"],),
            )
        else:
            ref = canonical(text_field(data, "roster", 64))
            if data.get("confirmed") is not True or not re.fullmatch(
                r"[\w.-]{2,64}", ref
            ):
                raise Problem("请核对稳定人员编号与开通身份。")
            roster = self._fingerprint("roster:" + ref)
            if db.execute("SELECT 1 FROM members WHERE roster=?", (roster,)).fetchone():
                raise Problem("人员编号已占用。请核对原账号，必要时使用补开功能。", 409)
            billing = "person:" + uuid4().hex
            role, ai, export = self._assignment(data)
        db.execute(
            """INSERT INTO members(id,login,name,roster,billing,role,ai,export_ok,status)
                      VALUES(?,?,?,?,?,?,?,?,'pending')""",
            (uid, login, name, roster, billing, role, ai, export),
        )
        event(
            db,
            p,
            "补开账号" if prior else "开通账号",
            uid,
            module="成员",
            before=prior["id"] if prior else "",
            after=flags(self._user(db, uid)),
        )
        return self._issue(db, p, uid, "pending") | {"id": uid, "login": login}

    @staticmethod
    def _assignment(data):
        role = data.get("role")
        if role not in ROLES or not all(
            isinstance(data.get(k, False), bool) for k in ("ai", "export")
        ):
            raise Problem("请选择有效的业务角色与权限。")
        return (
            role,
            role != "visitor" and data.get("ai", False),
            role == "analyst" and data.get("export", False),
        )

    @staticmethod
    def _user(db, uid):
        return public_user(
            db.execute("SELECT * FROM members WHERE id=?", (uid,)).fetchone()
        )

    def manage(self, p, op, data):
        if p["role"] != "admin" or not p["control"]:
            raise Problem("需要管理员身份。", 403)
        if op == "list":
            return {
                "users": self.members(),
                "shared": self.shared()[0],
                "version": self.shared()[1],
            }
        if not p["verified"]:
            raise Problem("请先完成管理员身份复核。", 403, "STEP_UP_REQUIRED")
        with self.transaction() as db:
            if op == "create":
                return self._new(db, p, data, None, p["login"])
            if op == "shared":
                enabled = data.get("enabled")
                if (
                    not isinstance(enabled, bool)
                    or type(data.get("version")) is not int
                ):
                    raise Problem("共享策略无效。")
                if not db.execute(
                    "UPDATE team_meta SET shared=?, share_epoch=share_epoch+1 WHERE share_epoch=?",
                    (enabled, data["version"]),
                ).rowcount:
                    raise Problem(STALE, 409)
                event(
                    db,
                    p,
                    "调整共享临时 AI",
                    "lab",
                    module="成员",
                    after="开启" if enabled else "关闭",
                )
                return {"ok": True}
            uid = text_field(data, "id")
            row = db.execute("SELECT * FROM members WHERE id=?", (uid,)).fetchone()
            if (
                not row
                or row["status"] == "retired"
                or type(data.get("epoch")) is not int
                or row["epoch"] != data["epoch"]
            ):
                raise Problem(STALE, 409)
            if op == "replace":
                return self._new(db, p, data, row, p["login"])
            self._invalidate(db, uid)
            before = public_user(row)
            if op == "edit":
                role, ai, export = self._assignment(data)
                name = text_field(data, "name", 40)
                db.execute(
                    "UPDATE members SET name=?,role=?,ai=?,export_ok=? WHERE id=?",
                    (name, role, ai, export, uid),
                )
                action = (
                    "调整角色与授权" if row["role"] != role else "调整成员信息与授权"
                )
            elif op == "disable" and row["status"] != "disabled":
                action = "停用账号"
                db.execute(
                    "UPDATE members SET resume=status,status='disabled' WHERE id=?",
                    (uid,),
                )
            elif op == "enable" and row["status"] == "disabled":
                action = "恢复账号"
                db.execute(
                    "UPDATE members SET status=resume,resume=NULL WHERE id=?", (uid,)
                )
            elif op in ("reissue", "reset") and row["status"] != "disabled":
                if data.get("confirmed") is not True or (
                    row["status"] == "pending"
                ) != (op == "reissue"):
                    raise Problem("请核验身份和凭证用途。")
                return self._issue(
                    db, p, uid, "pending" if op == "reissue" else "reset"
                )
            else:
                raise Problem("账号状态不允许此操作。", 409)
            event(
                db,
                p,
                action,
                uid,
                module="成员",
                before=flags(before),
                after=flags(self._user(db, uid)),
            )
            return {"ok": True}

    def authenticate(self, op, data, client):
        """Serialize single-use ticket verification, rotation and revocation."""
        now = int(time.time())
        ip = self._fingerprint("address:" + client[:128])
        login = canonical(text_field(data, "login", 32))
        blocked = Problem(
            "无法完成登录，请核对账号和凭证，或联系管理员。", 401, "AUTH_FAILED"
        )
        with self.transaction() as db:
            db.execute("DELETE FROM member_attempts WHERE at<=?", (now - 300,))
            if (
                db.execute(
                    "SELECT count(*) FROM member_attempts WHERE client=?", (ip,)
                ).fetchone()[0]
                >= 10
            ):
                raise Problem("尝试次数较多，请稍后重试。", 429, "RATE_LIMITED")
            r = db.execute("SELECT * FROM members WHERE login=?", (login,)).fetchone()
            password = data.get("password")
            if not isinstance(password, str) or len(password) > 192:
                raise blocked
            ok = False
            grant = None
            if op == "login":
                salt = r["salt"] if r and r["salt"] else self._pepper
                supplied = password_hash(password, salt)
                ok = (
                    r
                    and r["status"] == "active"
                    and hmac.compare_digest(r["password"], supplied)
                )
            elif op in ("activate", "recover"):
                ticket = digest(text_field(data, "ticket", 128))
                reset = op == "recover"
                ok = (
                    r
                    and r["status"] == ("reset" if reset else "pending")
                    and r["ticket"]
                    and r["until"] > now
                    and hmac.compare_digest(r["ticket"], ticket)
                )
                if reset:
                    recovery = self._fingerprint(text_field(data, "recovery", 128))
                    ok = (
                        ok
                        and r["recovery"]
                        and hmac.compare_digest(recovery, r["recovery"])
                    )
                if ok:
                    salt, h = strong(password)
                    self._invalidate(db, r["id"])
                    grant = secrets.token_urlsafe(24)
                    db.execute(
                        "UPDATE members SET status='active',salt=?,password=?,recovery=? WHERE id=?",
                        (salt, h, self._fingerprint(grant), r["id"]),
                    )
                    event(
                        db,
                        public_user(r),
                        "重置密码" if reset else "激活账号",
                        r["id"],
                        module="成员",
                    )
            if ok:
                raw = secrets.token_urlsafe(32)
                db.execute("UPDATE members SET last_login=? WHERE id=?", (now, r["id"]))
                p = self._user(db, r["id"])
                db.execute(
                    "INSERT INTO member_sessions VALUES(?,?,?,?,?,?)",
                    (
                        digest(raw),
                        p["id"],
                        p["epoch"],
                        now,
                        now,
                        secrets.token_urlsafe(32),
                    ),
                )
                event(db, p, "登录工作台", p["id"], module="安全")
                return raw, grant
            db.execute("INSERT INTO member_attempts VALUES(?,?)", (ip, now))
            event(
                db,
                anonymous(),
                "登录校验",
                r["id"] if r else "未知账号",
                "拒绝",
                module="安全",
                detail="账号、状态或凭证无效",
            )
        raise blocked

    def session(self, raw, touch=False):
        if not raw or not re.fullmatch("[a-zA-Z0-9_-]{43}", raw):
            return None
        now = int(time.time())
        with closing(self.connect()) as db, db:
            r = db.execute(
                """SELECT m.*,s.sid,s.csrf,s.seen FROM members m JOIN member_sessions s
                    ON s.uid=m.id AND s.epoch=m.epoch WHERE m.status='active' AND s.sid=?
                    AND s.seen>? AND s.created>?""",
                (digest(raw), now - IDLE, now - LIFETIME),
            ).fetchone()
            if not r:
                return None
            if touch and r["seen"] <= now - 30:
                db.execute(
                    "UPDATE member_sessions SET seen=? WHERE sid=?", (now, r["sid"])
                )
            return public_user(r) | {
                "session": r["sid"],
                "csrf": r["csrf"],
                "request_id": uuid4().hex,
                "verified": False,
                "control": False,
            }

    def own(self, p, op, data):
        if op == "check":
            return {"ok": True, "epoch": p["epoch"]}
        with self.transaction() as db:
            if op == "logout":
                db.execute("DELETE FROM member_sessions WHERE sid=?", (p["session"],))
                event(db, p, "退出登录", p["id"], module="安全")
                return {"ok": True}
            if op not in ("password", "recovery"):
                raise Problem("无此操作", 404)
            row = db.execute(
                "SELECT * FROM members WHERE id=? AND epoch=?", (p["id"], p["epoch"])
            ).fetchone()
            old = data.get("old")
            if not isinstance(old, str) or len(old) > 192:
                raise Problem("请核对当前密码。")
            now = int(time.time())
            attempts = self._fingerprint("own:" + p["id"])
            db.execute("DELETE FROM member_attempts WHERE at<=?", (now - 300,))
            if (
                db.execute(
                    "SELECT count(*) FROM member_attempts WHERE client=?", (attempts,)
                ).fetchone()[0]
                >= 5
            ):
                raise Problem("验证次数较多，请稍后重试。", 429, "RATE_LIMITED")
            if not row or not hmac.compare_digest(
                password_hash(old, row["salt"]), row["password"]
            ):
                db.execute("INSERT INTO member_attempts VALUES(?,?)", (attempts, now))
                event(db, p, "本人验证", p["id"], "拒绝", module="安全")
            else:
                if op == "password":
                    salt, h = strong(data.get("password"))
                    db.execute(
                        "UPDATE members SET password=?,salt=? WHERE id=?",
                        (h, salt, p["id"]),
                    )
                    self._invalidate(db, p["id"])
                    event(db, p, "修改密码", p["id"], module="成员")
                    return {"ok": True}
                grant = secrets.token_urlsafe(24)
                db.execute(
                    "UPDATE members SET recovery=? WHERE id=?",
                    (self._fingerprint(grant), p["id"]),
                )
                event(db, p, "更换恢复码", p["id"], module="成员")
                return {"recovery": grant}
        raise Problem("本人验证失败。", 403)
