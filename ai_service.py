"""Single-workspace AI service. No API secrets, prompts, or model output in business storage."""

import ctypes
import json
import os
import re
import secrets
import threading
import time
from contextlib import closing, suppress
from http import HTTPStatus
from http.cookies import SimpleCookie

import ai_provider as api
from ai_scope import AIError, build_scope, check_scene_stamp, compact, digest, require, scene_stamp, scene_trial


# Keep ABI settings local. Another reader can register a different DATA_BLOB
# class on ctypes.windll when accessing a separate credential vault.
_dpapi = ctypes.WinDLL("crypt32") if os.name == "nt" else None


def protect(data, decrypt=False):
    """Windows CurrentUser DPAPI. No plaintext fallback on unsupported systems."""

    class Blob(ctypes.Structure):
        _fields_ = [("size", ctypes.c_ulong), ("data", ctypes.c_void_p)]

    buf = ctypes.create_string_buffer(data)
    src, dst = Blob(len(data), ctypes.addressof(buf)), Blob()
    require(_dpapi is not None, "当前平台不支持 Windows 凭据保护。", 503)
    fn = getattr(_dpapi, "CryptUnprotectData" if decrypt else "CryptProtectData")
    try:
        require(
            fn(ctypes.byref(src), None, None, None, None, 1, ctypes.byref(dst)),
            "Windows 无法解密模型凭据，请核对 LAB 服务账号和用户配置文件。"
            if decrypt else "Windows 无法保护模型凭据，设置未保存。请检查 LAB 服务账号是否已加载用户配置文件。",
            503,
        )
        return ctypes.string_at(dst.data, dst.size)
    finally:
        ctypes.memset(buf, 0, len(data))
        if dst.data:
            ctypes.memset(dst.data, 0, dst.size)
            ctypes.windll.kernel32.LocalFree(ctypes.c_void_p(dst.data))


def token():
    return secrets.token_hex(24)


def clean_error(exc):
    return exc if isinstance(exc, AIError) else AIError("请求无效或模型响应不完整，请重新核对后再试。", 502)


def save_encrypted(target, encrypted):
    """Install one encrypted snapshot. Windows readers can briefly deny replacement."""
    tmp = target.with_name(target.name + "." + token() + ".tmp")
    try:
        tmp.write_bytes(encrypted)
        for delay in (0.02, 0.05, 0.1, 0.2, 0.4, None):
            try:
                os.replace(tmp, target)
                return
            except OSError as exc:
                if delay is None or getattr(exc, "winerror", None) not in (5, 32, 33):
                    raise
                time.sleep(delay)
    except OSError:
        with suppress(OSError):
            tmp.unlink(missing_ok=True)
        raise AIError("模型设置未保存，原配置已保留。请稍后重试，若仍失败请检查存储权限和空间。", 503) from None


class Service:
    def __init__(self, store, transport=api.request):
        self.store, self.transport = store, transport
        self.lock = threading.RLock()
        self.dir = store.path.parent / (store.path.name + ".ai-private")
        self.accounts, self.drafts, self.latest, self.jobs, self.sessions = {}, {}, {}, {}, {}
        self.gate = threading.BoundedSemaphore(4)

    def account(self, actor):
        if actor not in self.accounts:
            path = self.dir / actor
            prefs = {"bindings": {}, "active": "", "version": 0, "generation": 0}
            if os.name == "nt" and path.exists():
                prefs = json.loads(protect(path.read_bytes(), True))
            prefs.setdefault("generation", prefs["version"])
            self.accounts[actor] = prefs
        return self.accounts[actor]

    def commit(self, actor, prefs, bindings, active):
        # Editing the inactive provider must not cancel an in-flight conversation.
        changed = active != prefs["active"] or bindings.get(active) != prefs["bindings"].get(active)
        nxt = dict(
            bindings=bindings,
            active=active,
            version=prefs["version"] + 1,
            generation=prefs["generation"] + int(changed),
        )
        if os.name == "nt":
            self.dir.mkdir(mode=0o700, exist_ok=True)
            save_encrypted(self.dir / actor, protect(compact(nxt).encode()))
        prefs.update(nxt)
        for k in list(self.drafts):
            if self.drafts[k]["actor"] == actor:
                del self.drafts[k]
        if changed:
            for session_id, conversation in list(self.sessions.items()):
                if conversation["actor"] == actor:
                    del self.sessions[session_id]
        for job in self.jobs.values():
            if job["actor"] == actor and job["version"] != prefs["generation"]:
                job["cancel"].set()

    def public(self, prefs):
        return dict(
            revision=self.revision(),
            version=prefs["version"],
            generation=prefs["generation"],
            active=prefs["active"],
            persistent=os.name == "nt",
            bindings={
                p: {k: v for k, v in item.items() if k != "key"} for p, item in prefs["bindings"].items()
            },
        )

    def suspend(self, actor, cfg):
        with self.lock:
            p = self.account(actor)
            if p["bindings"].get(cfg["provider"]) is cfg and not cfg.get("blocked"):
                self.commit(
                    actor, p, {**p["bindings"], cfg["provider"]: dict(cfg, blocked=True)}, p["active"]
                )

    def config(self, actor, op, data, authorized):
        provider = data.get("provider")
        require(provider in api.HOSTS)
        slot = (actor, provider)
        with self.lock:
            p = self.account(actor)
            version = p["version"]
            require(data.get("version") == version, "配置已在其他页面更新，请重开模型设置。", 409)
            saved = p["bindings"].get(provider)
            if op == "delete":
                require(saved and data.get("confirm") is True)
                bindings = {k: v for k, v in p["bindings"].items() if k != provider}
                self.commit(actor, p, bindings, "" if p["active"] == provider else p["active"])
                return self.public(p)
            draft = self.drafts.get(data.get("draft"))
            if data.get("draft") and not draft and not data.get("key"):
                require(False, "该草稿已过期，请重新打开模型设置。", 409)
            if draft:
                require(
                    draft["actor"] == actor and draft["provider"] == provider and draft["version"] == version
                )
            if op == "catalog":
                key = data.get("key") or (draft or saved or {}).get("key")
                require(
                    isinstance(key, str) and re.fullmatch(r"[!-~]{12,512}", key), "请输入有效的 API Key。"
                )
                fresh = not saved or saved["key"] != key
            else:
                require(
                    draft and self.latest.get(slot) == data.get("draft"), "候选已过期，请刷新模型列表。", 409
                )
                key, fresh = draft["key"], draft["fresh"]
                model, effort, tools = data["model"], data["effort"], data["tools"]
                require(
                    model in draft["models"] and effort in api.option(model)["modes"] and type(tools) is bool,
                    "型号或推理档位不可用。",
                )
                require(not tools or model in api.MODES, "新型号请先测试厂商默认的直读能力。")
            seq = token()
            self.latest[slot] = seq
        try:
            if op == "catalog":
                models = api.catalog(provider, key, self.transport)
            else:
                cfg = dict(provider=provider, model=model, effort=effort, key=key, tools=tools)
                evidence = api.run_model(
                    cfg,
                    "",
                    transport=self.transport,
                    check=lambda: require(authorized(), "身份已失效。", 403),
                )
        except Exception as exc:
            with self.lock:
                if self.latest.get(slot) == seq:
                    if draft and op != "catalog":
                        self.latest[slot] = data["draft"]
                    if (
                        saved
                        and not fresh
                        and isinstance(exc, api.Rejected)
                        and (op == "catalog" or all(saved[k] == cfg[k] for k in ("model", "effort", "tools")))
                    ):
                        self.suspend(actor, saved)
            raise
        with self.lock:
            require(
                authorized() and self.latest.get(slot) == seq and p["version"] == version,
                "配置已改变，已忽略旧响应。",
                409,
            )
            if op == "catalog":
                names = [m["id"] for m in models]
                if (
                    saved
                    and not fresh
                    and (
                        saved["model"] not in names
                        or saved["effort"] not in api.option(saved["model"])["modes"]
                    )
                ):
                    self.suspend(actor, saved)
                self.drafts[seq] = dict(
                    actor=actor,
                    provider=provider,
                    key=key,
                    fresh=fresh,
                    version=p["version"],
                    models=names,
                    expires=time.time() + 600,
                )
                return dict(prefs=self.public(p), models=models, draft=seq)
            same = saved and not fresh and all(saved[k] == cfg[k] for k in ("model", "effort", "tools"))
            if op == "test":
                self.latest[slot] = data["draft"]
                return {"ok": True, "receipts": evidence["receipts"]}
            if not (same and not saved.get("blocked") and p["active"] == provider):
                cfg.update(
                    memo={**(saved or {}).get("memo", {}), model: effort},
                    blocked=False,
                    credentialVersion=(saved or {}).get("credentialVersion", 0) + int(fresh),
                    verified=int(time.time()),
                )
                self.commit(actor, p, {**p["bindings"], provider: cfg}, provider)
            return dict(prefs=self.public(p), receipts=evidence["receipts"])

    def revision(self, stamp=None):
        with closing(self.store.connect()) as conn:
            check_scene_stamp(conn, stamp)
            return conn.execute("SELECT revision FROM workspace_meta WHERE singleton=1").fetchone()[0]

    def start(self, actor, data, authorized):
        scope = build_scope(self.store, data["intent"])
        require(scope["scopeId"] == data["scopeId"], "材料已更新，请再次核对。", 409)
        q, target = data.get("question"), data.get("target")
        require(
            isinstance(q, str)
            and 0 < len(q.strip()) <= 8000
            and (target is None or type(target) is int and 0 < target <= 3600000)
        )
        mid = data.get("messageId")
        require(isinstance(mid, str) and re.fullmatch(r"[a-f0-9-]{16,64}", mid))
        once = data.get("once") is True
        with self.lock:
            prefs = self.account(actor)
            cfg = prefs["bindings"].get(prefs["active"])
            require(
                cfg and not cfg.get("blocked") and prefs["generation"] == data["generation"],
                "模型尚未验证或配置已变化，请重新打开设置。",
                409,
            )
            require(cfg["effort"] in api.option(cfg["model"])["modes"], "推理选项已变更，请重新设置。", 409)
            require(authorized(), "登录已失效。", 403)
            require(
                not any(j["actor"] == actor and j["mid"] == mid for j in self.jobs.values()),
                "请勿重复提交同一请求。",
                409,
            )
            session = data.get("session")
            signature = digest([actor, scope["scopeId"], prefs["generation"], target])
            if not session or once:
                session = token()
            else:
                require(
                    self.sessions.get(session, {}).get("signature") == signature,
                    "对话已经过期或条件变化，请新开对话。",
                    409,
                )
            prior = self.sessions.get(session, {"turns": []})["turns"]
            require(len(prior) < 40, "已达到对话轮次上限，请新开对话。")
            require(
                not any(j["session"] == session and j["status"] == "running" for j in self.jobs.values()),
                "已有请求正在处理。",
                409,
            )
            require(self.gate.acquire(False), "分析并发已满，请稍后再试。", 429)
            job_id = token()
            job = dict(
                actor=actor,
                mid=mid,
                session=session,
                version=prefs["generation"],
                rev=scope["revision"],
                sceneStamp=scene_stamp(scope["material"]),
                status="running",
                partial="",
                expires=time.time() + 1800,
                cancel=threading.Event(),
            )
            self.jobs[job_id] = job

        def check():
            require(
                not job["cancel"].is_set()
                and authorized()
                and time.time() < job["expires"]
                and self.account(actor)["generation"] == job["version"]
                and self.revision(job["sceneStamp"]) == job["rev"],
                "请求已停止，或身份、选区、模型已变更。",
                409,
            )

        def update(text):
            if job["cancel"].is_set():
                raise AIError("已停止生成。", 409)
            job["partial"] += text

        def worker():
            receipts = []
            try:
                result = api.run_model(
                    cfg,
                    q,
                    scope["material"],
                    prior,
                    target,
                    transport=self.transport,
                    check=check,
                    emit=update,
                    evidence=receipts,
                )
                with self.lock:
                    check()
                    if not once:
                        turn = dict(question=q, answer=result["answer"])
                        if "scene" in result:
                            turn["scene"] = result["scene"]
                            result["version"] = len(prior) + 1
                        self.sessions[session] = dict(
                            actor=actor,
                            lastJob=job_id,
                            signature=signature,
                            expires=time.time() + 3600,
                            turns=prior + [turn],
                        )
                    job.update(
                        status="done",
                        result=dict(
                            result,
                            session=None if once else session,
                            scopeId=scope["scopeId"],
                            model=cfg["model"],
                            effort=cfg["effort"],
                        ),
                    )
            except Exception as exc:
                with self.lock:
                    if isinstance(exc, api.Rejected):
                        self.suspend(actor, cfg)
                    job.update(status="failed", error=str(clean_error(exc)), partial="")
            finally:
                self.gate.release()
                with self.lock:
                    self.dir.mkdir(mode=0o700, exist_ok=True)
                    event = dict(
                        job=job_id,
                        actor=actor,
                        time=int(time.time()),
                        scopeId=scope["scopeId"],
                        model=cfg["model"],
                        effort=cfg["effort"],
                        config=job["version"],
                        status=job["status"],
                        receipts=receipts,
                        tools=job.get("result", {}).get("tools", []),
                    )
                    with (self.dir / "usage.jsonl").open("a", encoding="utf8") as f:
                        f.write(compact(event) + "\n")

        threading.Thread(target=worker, daemon=True, name="lab-analysis").start()
        return {"job": job_id}

    def handle(self, actor, op, data, authorized=lambda: True):
        with self.lock:
            now = time.time()
            for bucket in (self.sessions, self.drafts, self.jobs):
                for k in list(bucket):
                    if bucket[k]["expires"] < now:
                        del bucket[k]
            if op == "preferences":
                return self.public(self.account(actor))
            if op == "discard":
                d = self.drafts.get(data.get("draft"))
                if d and d["actor"] == actor:
                    self.drafts.pop(data["draft"])
                return {"ok": True}
            if op in ("poll", "cancel"):
                j = self.jobs.get(data.get("job"))
                require(j and j["actor"] == actor, "任务已失效。", 404)
                if op == "cancel":
                    j["cancel"].set()
                    # A reply completed between polls can no longer be shown.
                    # Do not let the next question inherit this unseen turn.
                    previous = self.sessions.get(j["session"])
                    if previous and previous.get("lastJob") == data["job"]:
                        previous["turns"] = previous["turns"][:-1]
                        previous["lastJob"] = None
                    return {"ok": True}
                require(
                    not j["cancel"].is_set()
                    and j["rev"] == self.revision(j.get("sceneStamp"))
                    and j["version"] == self.account(actor)["generation"],
                    "任务已失效，请检查数据及模型配置。",
                    409,
                )
                return {k: j[k] for k in ("status", "partial", "result", "error") if k in j}
        if op in ("catalog", "test", "activate", "delete"):
            return self.config(actor, op, data, authorized)
        if op == "scope":
            return build_scope(self.store, data["intent"])
        if op == "scene-evaluate":
            with self.lock:
                require(authorized(), "登录已失效。", 403)
                latest = None
                if data.get("session"):
                    session = self.sessions.get(data["session"])
                    require(session and session["turns"] and session["actor"] == actor and session["signature"] == digest(
                        [actor, data["scopeId"], self.account(actor)["generation"], None]
                    ) and len(session["turns"]) == data.get("version"), "会话已更新，请核对后重试。", 409)
                    latest = session["turns"][-1]["scene"]["state"]
                require(not data.get("export") or latest is not None, "请在有效选型对话中导出。", 409)
                result = scene_trial(self.store, data, latest=latest)
                if data.get("export"):
                    self.dir.mkdir(mode=0o700, exist_ok=True)
                    with (self.dir / "usage.jsonl").open("a", encoding="utf8") as log:
                        log.write(compact(dict(actor=actor, time=int(time.time()), scopeId=data["scopeId"],
                                               export=data["export"], trial=data.get("trial", False),
                                               condition=digest(result["scene"]["state"]))) + "\n")
                return result
        if op == "start":
            return self.start(actor, data, authorized)
        raise AIError("未知操作。", 404)

    def http(self, env, start, op, read, reply):
        """Only the publisher app mounts this route. Remote grants already passed CSRF."""
        try:
            require(
                env.get("REQUEST_METHOD") == "POST" and env.get("HTTP_X_LAB_AI") == "1",
                "需要同源工作台请求。",
                403,
            )
            grant = env.get("lab.super_admin")
            send = start
            if grant:
                from super_admin import IDLE, LIFETIME

                actor = digest(["account", grant.actor])

                def authorized():
                    t = grant.state.now()
                    with closing(grant.state.connect()) as conn:
                        return (
                            conn.execute(
                                "SELECT 1 FROM sessions CROSS JOIN account WHERE digest=? AND enabled=1 "
                                "AND username=? AND created>? AND seen>?",
                                (grant.session["digest"], grant.actor, t - LIFETIME, t - IDLE),
                            ).fetchone()
                            is not None
                        )
            else:
                host = env.get("HTTP_HOST", "")
                require(
                    env.get("REMOTE_ADDR") in {"::1", "127.0.0.1"}
                    and env.get("HTTP_ORIGIN") == "http://" + host
                    and re.fullmatch(r"(?:localhost|127\.0\.0\.1|\[::1\])(?::\d+)?", host),
                    "请从本机发布工作台发起。",
                    403,
                )
                cookies = SimpleCookie(env.get("HTTP_COOKIE", ""))
                name = "labai_" + digest(str(self.store.path))[:12]
                sid = cookies[name].value if name in cookies else ""
                if not re.fullmatch("[0-9a-f]{48}", sid):
                    require(op == "preferences", "请重新加载个人设置。", 403)
                    sid = token()

                    def send(status, headers):
                        start(
                            status,
                            headers
                            + [
                                (
                                    "Set-Cookie",
                                    f"{name}={sid}; HttpOnly; SameSite=Strict; Path=/api/ai/; Max-Age=31536000",
                                )
                            ],
                        )

                actor = digest(["local", sid])

                def authorized():
                    return True

            require(int(env.get("CONTENT_LENGTH") or 0) <= 524288, "请求过大。")
            payload = self.handle(actor, op, read(env), authorized)
            return reply(send, "200 OK", payload)
        except Exception as exc:
            error = clean_error(exc)
            return reply(start, f"{error.status} {HTTPStatus(error.status).phrase}", {"error": str(error)})
