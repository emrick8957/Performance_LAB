"""Named-mode team AI. Only public, active releases reach the read-only provider.

The sole command service serializes authorization, submission, revocation and
settlement with team.lock. Connections and the lock never span a network wait.
Amounts are integer micro-USD. The per-attempt ledger is also the source of
budget occupancy: each row contributes once to team and once to its own pool.
"""

import json
import math
import re
import sqlite3
import threading
import time
from contextlib import closing
from datetime import datetime, timedelta, timezone
from fractions import Fraction
from itertools import islice

import ai_provider as api
from ai_scope import (AIError, ScopeIndex, build_scope, check_scene_stamp, compact,
                      digest, require, scene_stamp, scene_trial)
from ai_service import clean_error, token
from team_state import CLEANUP_BATCH, Problem, event

SCHEMA = """
CREATE TABLE IF NOT EXISTS ai_policy (
    wid TEXT PRIMARY KEY, active TEXT NOT NULL DEFAULT '', generation INTEGER NOT NULL DEFAULT 0,
    version INTEGER NOT NULL DEFAULT 0, days INTEGER NOT NULL DEFAULT 90
);
CREATE TABLE IF NOT EXISTS ai_model (
    wid TEXT, provider TEXT, sealed BLOB NOT NULL, PRIMARY KEY(wid, provider)
);
CREATE TABLE IF NOT EXISTS ai_limit (
    wid TEXT, pool TEXT, daily INTEGER, monthly INTEGER, PRIMARY KEY(wid, pool)
);
CREATE TABLE IF NOT EXISTS ai_thread (
    wid TEXT, owner TEXT, tid TEXT, version INTEGER, updated INTEGER, expires INTEGER, days INTEGER,
    pinned INTEGER, restore INTEGER, sealed BLOB, PRIMARY KEY(wid,owner,tid)
);
CREATE INDEX IF NOT EXISTS ai_history_order ON ai_thread(wid, owner, pinned, updated);
CREATE TABLE IF NOT EXISTS ai_deleted (
    wid TEXT, owner TEXT, tid TEXT, stamp INTEGER, PRIMARY KEY(wid,owner,tid)
);
CREATE TABLE IF NOT EXISTS ai_job (
    wid TEXT, owner TEXT, id TEXT, mid TEXT, tid TEXT, principal TEXT, fingerprint TEXT, state TEXT,
    created INTEGER, PRIMARY KEY(wid,id), UNIQUE(wid,owner,mid)
);
CREATE UNIQUE INDEX IF NOT EXISTS ai_active_turn ON ai_job(wid,owner,tid)
    WHERE state='running' AND tid IS NOT NULL;
CREATE TABLE IF NOT EXISTS ai_attempt (
    wid TEXT, id TEXT, owner TEXT, login TEXT, pool TEXT, kind TEXT, job TEXT, step INTEGER,
    provider TEXT, model TEXT, account TEXT, price TEXT, created INTEGER, day TEXT,
    bound INTEGER NOT NULL, state TEXT NOT NULL, amount INTEGER, bill INTEGER,
    request TEXT, usage TEXT, evidence TEXT,
    PRIMARY KEY(wid,id), UNIQUE(wid,job,step)
);
CREATE INDEX IF NOT EXISTS ai_budget ON ai_attempt(wid,pool,day,state);
CREATE INDEX IF NOT EXISTS ai_usage ON ai_attempt(wid,owner,day);
CREATE UNIQUE INDEX IF NOT EXISTS ai_receipt ON ai_attempt(wid,provider,account,request)
    WHERE request IS NOT NULL AND request!='';
"""
BEIJING = timezone(timedelta(hours=8))
MONEY_MAX = 10**14
NOT_FOUND = "对象不存在或已失效。"
STALE = "确认已失效，请重新核对。"
PRICE_ERROR = "请核实完整费率、汇率、有效期和整窗计费上界后再试。"
UNAVAILABLE = "团队模型尚未启用、已暂停或报价已过期。"
OPS = {
    "preferences",
    "scope",
    "scene-evaluate",
    "preview",
    "start",
    "poll",
    "cancel",
    "clear",
    "usage",
    "history",
    "read",
    "edit",
    "delete-preview",
    "delete-history",
    "admin/state",
    "admin/catalog",
    "admin/test",
    "admin/quote",
    "admin/publish",
    "admin/pause",
    "admin/remove",
    "admin/usage",
    "admin/limits",
    "admin/retention",
    "admin/reconcile",
}
SHARED_OPS = {"preferences", "scope", "scene-evaluate", "preview", "start", "poll", "cancel", "clear"}


def now():
    return int(time.time())


def billing_day(stamp):
    return datetime.fromtimestamp(stamp, BEIJING).date().isoformat()


def fingerprint(value):
    return digest(
        json.dumps(value, sort_keys=True, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
    )


def only(data, fields):
    require(isinstance(data, dict) and set(data) <= set(fields.split()), "请求包含不支持的字段。")


def selection(data):
    """Accept view controls only. Neither a record body nor an owner is a client input."""
    intent = data["intent"]
    require(isinstance(intent, dict))
    fields = {
        "scenarioSelection": "",
        "history": "",
        "compare": "",
        "heatmap": "pairs scene sameG selected tolerance settings originalIds",
        "performanceAnalysis": "groups axis slo rules strict",
    }
    require(intent.get("entry") in fields)
    only(intent, "entry revision ids releases " + fields[intent["entry"]])
    if intent["entry"] == "heatmap":
        require(type(intent.get("selected")) is bool)
    return intent


def integer(value, low=0, high=MONEY_MAX):
    return type(value) is int and low <= value <= high


def rate(value):
    # Decimal input is parsed exactly, never rounded to binary floating point.
    require(re.fullmatch(r"(?:0|[1-9]\d{0,8})(?:\.\d{1,12})?", str(value)), PRICE_ERROR)
    return Fraction(str(value))


def rates(price):
    base_in, base_out = rate(price["inputRate"]), rate(price["outputRate"])
    return (
        base_in,
        base_out,
        rate(price.get("cachedRate", price["inputRate"])),
        rate(price.get("reasoningRate", price["outputRate"])),
        rate(price.get("cacheWriteRate", price["inputRate"])),
    )


def charge(price, counts=None):
    """Per-million native currency * tokens == micro native currency, then convert once.

    verified identifies an operator-confirmed hard whole-window ceiling, including
    billed metadata and reasoning. Missing ceilings or unpriced extras fail closed.
    Tier thresholds use the total billed input, including cache hits.
    """
    require(isinstance(price, dict), PRICE_ERROR)
    only(
        price,
        "source validUntil inputLimit outputLimit inputRate outputRate cachedRate reasoningRate "
        "fixedMicros currency fx verified tiers cacheWriteRate",
    )
    require(
        price.get("verified") is True
        and price.get("currency") in ("USD", "CNY")
        and isinstance(price.get("source"), str)
        and 3 <= len(price["source"].strip()) <= 300
        and integer(price.get("inputLimit"), 1, 10**9)
        and integer(price.get("outputLimit"), 1, 10**8)
        and integer(price.get("validUntil"), 1)
        and integer(price.get("fixedMicros", 0))
        and all(k in price for k in ("fx", "inputRate", "outputRate")),
        PRICE_ERROR,
    )
    fx = rate(price["fx"])
    require(fx > 0 and (price["currency"] != "USD" or fx == 1), PRICE_ERROR)
    tiers = price.get("tiers", [])
    require(isinstance(tiers, list) and len(tiers) <= 64, PRICE_ERROR)
    table = []
    for tier in tiers:
        only(tier, "through inputRate outputRate cachedRate reasoningRate cacheWriteRate")
        require(
            integer(tier.get("through"), 1, 10**9)
            and (not table or table[-1][0] < tier["through"])
            and "inputRate" in tier
            and "outputRate" in tier,
            PRICE_ERROR,
        )
        table.append((tier["through"], rates(tier)))
    if table:
        require(table[-1][0] >= price["inputLimit"], PRICE_ERROR)
    all_rates = [rates(price)] + [r for _, r in table]
    if counts is None:
        # Reserve whole input and maximum charged output at the highest applicable rates.
        amount = price["inputLimit"] * max(max(r[0], r[2], r[4]) for r in all_rates) + price[
            "outputLimit"
        ] * max(max(r[1], r[3]) for r in all_rates)
    else:
        inp, out, cached, reasoning = (
            counts[k] for k in ("inputTokens", "outputTokens", "cachedTokens", "reasoningTokens")
        )
        r = next((r for through, r in table if inp <= through), all_rates[-1])
        writes = counts.get("cacheWriteTokens")
        unclassified = max(r[0], r[4]) if writes is None else r[0]
        if not counts.get("cacheReported", True):
            unclassified = max(unclassified, r[2])
        output_rate = r[1] if counts.get("reasoningReported", True) else max(r[1], r[3])
        amount = (
            (inp - cached - (writes or 0)) * unclassified
            + (out - reasoning) * output_rate
            + cached * r[2]
            + reasoning * r[3]
            + (writes or 0) * r[4]
        )
    amount = math.ceil(amount * fx) + price.get("fixedMicros", 0)
    require(
        integer(amount, int(counts is None), MONEY_MAX if counts is not None else MONEY_MAX // 10),
        PRICE_ERROR,
    )
    return amount


ASTRA = "gpt-6.3-astra"
ASTRA_PROBE_INPUT = 12000


def astra_price():
    # Reviewed Standard rates with default 30-minute writes. No renewal on reload.
    return dict(
        source="OpenAI Standard · gpt-6.3-astra · 2026-12-23",
        validUntil=int(datetime(2027, 1, 22, 15, 59, tzinfo=timezone.utc).timestamp()),
        currency="USD", fx="1", inputLimit=128000, outputLimit=8192,
        inputRate="8", outputRate="40", cachedRate="0.4", cacheWriteRate="10",
        fixedMicros=0, verified=False,
    )


def bounded_astra(config):
    return config.get("provider") == "gpt" and config.get("model") == ASTRA


def request_price(config, probe):
    price = config["price"]
    if probe and bounded_astra(config):
        return dict(price, inputLimit=min(price["inputLimit"], ASTRA_PROBE_INPUT))
    return price


def quote(config, *, probe=False):
    price = request_price(config, probe)
    bound = charge(price)
    require(price["validUntil"] > now(), PRICE_ERROR, 409)
    steps = (2 if probe else 10) if config["tools"] else 1
    return {"nextMicros": bound, "maxRequests": steps, "turnMicros": bound * steps}


def usage_tokens(doc):
    u = doc.get("usage")
    if not isinstance(u, dict):
        return None
    inp, out = (
        u.get("input_tokens", u.get("prompt_tokens")),
        u.get("output_tokens", u.get("completion_tokens")),
    )
    i = u.get("input_tokens_details", u.get("prompt_tokens_details")) or {}
    o = u.get("output_tokens_details", u.get("completion_tokens_details")) or {}
    if not isinstance(i, dict) or not isinstance(o, dict):
        return None
    cached, reasoning = i.get("cached_tokens", u.get("cached_tokens", 0)), o.get("reasoning_tokens", 0)
    if not (integer(inp) and integer(out) and integer(cached, 0, inp) and integer(reasoning, 0, out)):
        return None
    if "total_tokens" in u and u["total_tokens"] != inp + out:
        return None
    writes = i.get("cache_write_tokens", i.get("cache_creation_tokens", u.get("cache_write_tokens")))
    if writes is not None and not integer(writes, 0, inp - cached):
        return None
    return {
        "inputTokens": inp,
        "outputTokens": out,
        "cachedTokens": cached,
        "reasoningTokens": reasoning,
        "cacheWriteTokens": writes,
        "cacheReported": "cached_tokens" in i or "cached_tokens" in u,
        "reasoningReported": "reasoning_tokens" in o,
    }


def audit(conn, p, action, obj="", outcome="成功", **kwargs):
    event(conn, p, action, obj, outcome, module="AI", **kwargs)


def personal_pool(p):
    return "shared" if p["role"] == "shared" else "person:" + p["billing"]


def person(p):
    return {k: p[k] for k in ("id", "login", "name", "status") if k in p}


class TeamAI:
    def __init__(self, team, transport=api.request):
        self.team, self.wid, self.lock, self.transport = team, team.wid, team.lock, transport
        self.healthy = True
        self.gate = threading.BoundedSemaphore(4)
        self.tickets, self.drafts, self.latest, self.jobs, self.temporary, self.ranges = (
            {},
            {},
            {},
            {},
            {},
            {},
        )
        with self.lock, self.team.transaction() as db:
            for statement in SCHEMA.split(";"):
                if statement.strip():
                    db.execute(statement)
            db.execute("INSERT OR IGNORE INTO ai_policy(wid) VALUES (?)", (self.wid,))
            # Only the unique owner initializes this service. Never replay paid requests.
            db.execute("UPDATE ai_attempt SET state='pending' WHERE wid=? AND state='sending'", (self.wid,))
            db.execute("UPDATE ai_attempt SET state='released' WHERE wid=? AND state='reserved'", (self.wid,))
            db.execute("UPDATE ai_job SET state='interrupted' WHERE wid=? AND state='running'", (self.wid,))
            self._purge(db)

    def _seal(self, domain, obj):
        return self.team.seal(compact([self.wid, domain, obj]).encode())

    def _open(self, domain, blob):
        wid, stored, obj = json.loads(self.team.unseal(blob))
        require(wid == self.wid and domain == stored, "私有数据校验失败。", 503)
        return obj

    def _principal(self, p):
        return digest([self.wid, self.team.restore_epoch, p["id"], p["session"], p["epoch"], p["role"]])

    def cleanup(self, *, scheduled=False):
        with self.team.transaction(scheduled=scheduled) as db:
            return self._purge(db, limit=CLEANUP_BATCH if scheduled else None)

    def _purge(self, db, *, limit=None):
        stamp = now()
        # Only the scheduled pass is bounded. Startup and command transactions
        # retain their full purge, including the mandatory deletion evidence.
        where = "wid=? AND expires<=?"
        params = (self.wid, stamp)
        if limit is not None:
            # Same ordered rowids for tombstones and deletes in this write transaction.
            where = f"rowid IN (SELECT rowid FROM ai_thread WHERE {where} ORDER BY rowid LIMIT ?)"
            params += (limit,)
        db.execute(
            "INSERT OR IGNORE INTO ai_deleted SELECT wid,owner,tid,? FROM ai_thread "
            f"WHERE {where}",
            (stamp, *params),
        )
        more = db.execute(f"DELETE FROM ai_thread WHERE {where}", params).rowcount == limit
        for bucket in (self.tickets, self.drafts, self.temporary, self.jobs, self.ranges):
            expired = list(islice((k for k, item in bucket.items() if item["expires"] <= stamp), limit))
            for key in expired:
                bucket.pop(key)
            more |= len(expired) == limit
        return more

    def _ticket(self, p, purpose, **payload):
        ticket = token()
        self.tickets[ticket] = dict(
            principal=self._principal(p), purpose=purpose, expires=now() + 600, **payload
        )
        return ticket

    def _consume(self, p, purpose, ticket):
        item = self.tickets.get(ticket)
        require(
            item
            and item["principal"] == self._principal(p)
            and item["purpose"] == purpose
            and item["expires"] > now(),
            STALE,
            409,
        )
        return self.tickets.pop(ticket)

    def _policy(self, db):
        return db.execute("SELECT * FROM ai_policy WHERE wid=?", (self.wid,)).fetchone()

    def _binding(self, db, provider):
        row = db.execute(
            "SELECT sealed FROM ai_model WHERE wid=? AND provider=?", (self.wid, provider)
        ).fetchone()
        return self._open(provider, row[0]) if row else None

    @staticmethod
    def _public(cfg, admin=False):
        fields = ["provider", "model", "effort", "tools", "blocked"]
        if admin:
            fields += ["verified", "price", "memo", "reason"]
        return {k: cfg[k] for k in fields if k in cfg}

    def _active(self, db):
        require(self.healthy, "团队账本或审计异常，请管理员核验后重新启动。", 503)
        policy = self._policy(db)
        cfg = self._binding(db, policy["active"])
        require(
            cfg
            and not cfg.get("blocked")
            and cfg["effort"] in api.option(cfg["model"], team=True)["modes"]
            and (not cfg["tools"] or cfg["model"] in api.TEAM_MODES),
            UNAVAILABLE,
            409,
        )
        return policy, cfg, quote(cfg)

    def _preferences(self, db, p):
        policy = self._policy(db)
        info = {
            "team": True,
            "shared": p["role"] == "shared",
            "persistent": p["role"] != "shared",
            "generation": policy["generation"],
            "version": policy["version"],
            "active": "",
            "bindings": {},
            "retentionDays": policy["days"],
            "canUse": False,
            "nextMicros": 0,
            "maxRequests": 0,
            "maxTurnMicros": 0,
            "defaultTurnMicros": 0,
        }
        with closing(self.team.store.connect()) as c:
            info["revision"] = c.execute("SELECT revision FROM workspace_meta WHERE singleton=1").fetchone()[
                0
            ]
        try:
            _, cfg, q = self._active(db)
        except AIError as exc:
            if not p["ai"]:
                info["unavailable"] = "当前账号未开通 AI，请联系管理员。"
            elif not self.healthy:
                info["unavailable"] = "团队 AI 账本异常，请联系管理员核查。"
            elif not policy["active"]:
                saved = db.execute("SELECT 1 FROM ai_model WHERE wid=?", (self.wid,)).fetchone()
                info["unavailable"] = (
                    "团队 AI 已暂停，请管理员检查统一模型。" if saved
                    else "团队尚未发布模型，请管理员在「统一模型」中测试并发布。"
                )
            elif str(exc) == PRICE_ERROR:
                info["unavailable"] = "模型报价已过期或无效，请管理员复核价格。"
            else:
                info["unavailable"] = "团队模型暂不可用，请管理员检查配置。"
            return info
        if not p["ai"]:
            info["unavailable"] = "当前账号未开通 AI，请联系管理员。"
        info.update(
            active=cfg["provider"],
            bindings={cfg["provider"]: self._public(cfg)},
            canUse=bool(p["ai"]),
            nextMicros=q["nextMicros"],
            maxRequests=q["maxRequests"],
            maxTurnMicros=q["turnMicros"],
            defaultTurnMicros=self._default_turn_limit(db, p, q) if p["ai"] else 0,
        )
        return info

    def _users(self, p):
        return [p] + self.team.members()

    def _pools(self, p):
        pools = {s: s for s in ("team", "default", "test", "shared")}
        pools.update({u["id"]: personal_pool(u) for u in self._users(p)})
        return pools

    def _state(self, db, p):
        policy = self._policy(db)
        bindings = {}
        for provider in api.HOSTS:
            cfg = self._binding(db, provider)
            if cfg:
                bindings[provider] = self._public(cfg, True)
        users = self._users(p)
        pools = self._pools(p)
        limits = self._limits(db)
        return {
            "active": policy["active"],
            "generation": policy["generation"],
            "version": policy["version"],
            "retentionDays": policy["days"],
            "bindings": bindings,
            "users": [person(u) for u in users],
            "limits": [
                {
                    "scope": k,
                    "dayMicros": limits.get(pool, (None, None))[0],
                    "monthMicros": limits.get(pool, (None, None))[1],
                }
                for k, pool in pools.items()
            ],
        }

    def _limits(self, db):
        result = {s: (0, 0) for s in ("team", "test", "shared", "default")}
        for row in db.execute("SELECT * FROM ai_limit WHERE wid=?", (self.wid,)):
            result[row["pool"]] = (row["daily"], row["monthly"])
        return result

    def _set_limits(self, db, p, data):
        only(data, "scope dayMicros monthMicros")
        scope = data["scope"]
        pool = self._pools(p).get(scope)
        require(pool, NOT_FOUND, 404)
        amounts = (data["dayMicros"], data["monthMicros"])
        require(all(integer(v) or v is None and pool.startswith("person:") for v in amounts))
        prior = self._limits(db)
        old = prior.get(pool, (None, None))
        db.execute("INSERT OR REPLACE INTO ai_limit VALUES(?,?,?,?)", (self.wid, pool, *amounts))

        def show(limits):
            return "、".join(
                label
                + ("继承默认 " + str(prior["default"][i]) if v is None else "指定 " + str(v))
                + " 微美元"
                for i, (label, v) in enumerate(zip(("日", "月"), limits, strict=True))
            )

        audit(db, p, "调整额度", scope, before=show(old), after=show(amounts))

    def _balance(self, db, pool, owner="", *, day=None):
        day = day or billing_day(now())
        month = day[:7]
        limits = self._limits(db)
        local = limits.get(pool, (None, None))
        effective = tuple(limits["default"][i] if v is None else v for i, v in enumerate(local))
        used = [0, 0]
        team = [0, 0]
        prior = 0
        # All unresolved rows also protect the new period. A late receipt settles
        # only in its admission period, without duplicating the hold.
        for row in db.execute(
            "SELECT pool,owner,day,state,bound,amount FROM ai_attempt WHERE wid=? "
            "AND (day>=? OR state IN ('pending','reserved','sending'))",
            (self.wid, month + "-01"),
        ):
            if row["state"] == "released":
                continue
            held = row["state"] != "counted"
            amount = row["bound"] if held else row["amount"]
            personal = row["pool"] == pool
            if personal and owner and row["owner"] != owner and pool.startswith("person:"):
                prior += amount
            for i, period in enumerate((day, month)):
                if held or row["day"].startswith(period):
                    team[i] += amount
                    if personal:
                        used[i] += amount
        available = [max(0, min(limits["team"][i] - team[i], effective[i] - used[i])) for i in range(2)]
        return {
            "dayLimitMicros": effective[0],
            "monthLimitMicros": effective[1],
            "dayMicros": available[0],
            "monthMicros": available[1],
            "priorMicros": prior,
        }

    def _default_turn_limit(self, db, p, cost):
        balance = self._balance(db, personal_pool(p))
        return min(cost["turnMicros"], balance["dayMicros"], balance["monthMicros"])

    def _usage(self, db, p, data, admin):
        only(data, "from to model subject" if admin else "from to model")
        start, end = data.get("from") or "0001-01-01", data.get("to") or "9999-12-31"
        require(all(re.fullmatch(r"\d{4}-\d\d-\d\d", date) for date in (start, end)) and start <= end)
        subject = data.get("subject") if admin else p["id"]
        pool = self._pools(p).get(subject or "team") if admin else personal_pool(p)
        require(pool and pool != "default", NOT_FOUND, 404)
        balance = self._balance(db, pool, subject)
        sql = "SELECT * FROM ai_attempt WHERE wid=? AND day BETWEEN ? AND ? AND state!='released'"
        params = [self.wid, start, end]
        if data.get("model"):
            sql += " AND model=?"
            params.append(data["model"])
        if pool in ("test", "shared"):
            sql += " AND pool=?"
            params.append(pool)
        elif pool != "team":
            sql += " AND owner=? AND kind='personal'"
            params.append(subject)
        items, jobs = [], set()
        fields = (
            "inputTokens",
            "outputTokens",
            "cachedTokens",
            "reasoningTokens",
            "countedMicros",
            "reservedMicros",
            "pendingMicros",
            "estimatedMicros",
            "billedMicros",
        )
        totals = dict.fromkeys(fields, 0)
        for row in db.execute(sql + " ORDER BY created DESC, rowid DESC", params):
            state = "reserved" if row["state"] == "sending" else row["state"]
            details = json.loads(row["usage"] or "{}")
            item = dict(
                attempt=row["id"],
                subject=row["owner"],
                login=row["login"],
                kind=row["kind"],
                model=row["model"],
                provider=row["provider"],
                day=row["day"],
                created=row["created"],
                state=state,
                requestId=row["request"] or "",
                estimatedMicros=details.pop("estimatedMicros", None),
                billedMicros=row["bill"],
                countedMicros=row["amount"] or 0,
                reservedMicros=row["bound"] if state == "reserved" else 0,
                pendingMicros=row["bound"] if state == "pending" else 0,
                boundMicros=row["bound"],
                **details,
            )
            if admin:
                item["price"] = json.loads(row["price"])
                item["overrunMicros"] = max(0, item["countedMicros"] - row["bound"])
            if row["kind"] != "test":
                jobs.add(row["job"])
            for k in fields:
                totals[k] += item.get(k) or 0
            items.append(item)
        totals.update(questions=len(jobs), requests=len(items))
        return {"items": items, "totals": totals, "balance": balance}

    def _suspend(self, db, provider, reason, *, cfg=None):
        current = self._binding(db, provider)
        if not current or (cfg and any(current[k] != cfg[k] for k in ("key", "model", "effort", "tools"))):
            return
        if self._policy(db)["active"] == provider:
            current.update(blocked=True, reason=reason)
            db.execute(
                "UPDATE ai_model SET sealed=? WHERE wid=? AND provider=?",
                (self._seal(provider, current), self.wid, provider),
            )
            db.execute(
                "UPDATE ai_policy SET active='',version=version+1,generation=generation+1 WHERE wid=?",
                (self.wid,),
            )

    def _reconcile(self, db, p, data):
        only(data, "attempt billedMicros requestId evidence")
        aid, bill, rid, evidence = (data[k] for k in ("attempt", "billedMicros", "requestId", "evidence"))
        require(
            integer(bill)
            and api.MODEL.fullmatch(rid)
            and isinstance(evidence, str)
            and 8 <= len(evidence.strip()) <= 512,
            "需要可核实的厂商请求号和账单凭证摘要。",
        )
        row = db.execute("SELECT * FROM ai_attempt WHERE wid=? AND id=?", (self.wid, aid)).fetchone()
        require(row and row["state"] in ("pending", "counted"), NOT_FOUND, 404)
        require(not row["request"] or row["request"] == rid, "请求编号与原回执不符。", 409)
        if row["bill"] is not None:
            require(row["bill"] == bill and row["evidence"] == digest(evidence), "此请求已核销。", 409)
            return {"ok": True, "repeated": True}
        try:
            db.execute(
                "UPDATE ai_attempt SET state='counted',bill=?,amount=?,request=?,evidence=? "
                "WHERE wid=? AND id=?",
                (bill, bill, rid, digest(evidence), self.wid, aid),
            )
        except sqlite3.IntegrityError:
            raise AIError("该厂商凭证已核销。", 409) from None
        if bill > row["bound"]:
            current = self._binding(db, row["provider"])
            if (
                current
                and current["model"] == row["model"]
                and row["account"] == digest([self.wid, row["provider"], current["key"]])
            ):
                self._suspend(db, row["provider"], "厂商账单超出已核上界")
        audit(
            db,
            p,
            "核销厂商账单",
            aid,
            before=f"{row['state']} {row['amount'] if row['amount'] is not None else row['bound']} 微美元",
            after=f"已计 {bill} 微美元",
            detail=f"{row['owner']} / {row['kind']} / {row['day']}",
        )
        return {"ok": True, "overrun": bill > row["bound"]}

    def _reserve(self, db, p, cfg, job, step, limit, probe, body, *, preview=False):
        q = quote(cfg, probe=probe)
        bound, price = q["nextMicros"], request_price(cfg, probe)
        require(
            step <= q["maxRequests"]
            and body["model"] == cfg["model"]
            and body.get("max_output_tokens", body.get("max_tokens")) == price["outputLimit"],
            PRICE_ERROR,
        )
        require(len(compact(body).encode()) <= 650000, "当前对话已过长，请新开对话或缩小范围。")
        spent = db.execute(
            "SELECT COALESCE(SUM(COALESCE(amount,bound)),0) FROM ai_attempt "
            "WHERE wid=? AND job=? AND state!='released'",
            (self.wid, job),
        ).fetchone()[0]
        pool = "test" if probe else personal_pool(p)
        kind = "test" if probe else ("shared" if p["role"] == "shared" else "personal")
        stamp, aid = now(), token()
        day = billing_day(stamp)
        balance = self._balance(db, pool, day=day)
        available = min(balance["dayMicros"], balance["monthMicros"], limit - spent)
        require(
            available >= bound,
            f"额度不足，本次需 {bound} 微美元，可用 {max(0, available)} 微美元。请核对单轮限额或等待额度恢复。",
            429,
        )
        if preview:
            return
        db.execute(
            """INSERT INTO ai_attempt
                   (wid,id,owner,login,pool,kind,job,step,provider,model,account,price,created,day,bound,state)
                   VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,'reserved')""",
            (
                self.wid,
                aid,
                p["id"],
                p["login"],
                pool,
                kind,
                job,
                step,
                cfg["provider"],
                cfg["model"],
                digest([self.wid, cfg["provider"], cfg["key"]]),
                compact(price),
                stamp,
                day,
                bound,
            ),
        )
        audit(
            db,
            p,
            "模型请求预占",
            aid,
            before="0 微美元",
            after=f"{bound} 微美元",
            detail=f"{kind} / {cfg['model']} / {day}",
        )
        return aid

    def _settle(self, p, cfg, aid, doc, rid, rejected):
        """Usage survives cancellation, logout, deletion, model switch and provider protocol failure."""
        with self.lock, self.team.transaction() as db:
            row = db.execute("SELECT * FROM ai_attempt WHERE wid=? AND id=?", (self.wid, aid)).fetchone()
            if row["state"] != "sending":
                return False
            price = json.loads(row["price"])
            rid = rid or doc.get("id")
            rid = rid if isinstance(rid, str) and api.MODEL.fullmatch(rid) else ""
            tokens = usage_tokens(doc)
            model = doc.get("model")
            match_model = isinstance(model, str) and re.fullmatch(
                re.escape(cfg["model"]) + r"(?:-\d{4}-\d\d-\d\d)?", model
            )
            amount, overflow = None, False
            if tokens and match_model:
                try:
                    amount = charge(price, tokens)
                except AIError:
                    overflow = True
                overflow = (
                    overflow
                    or tokens["inputTokens"] > price["inputLimit"]
                    or tokens["outputTokens"] > price["outputLimit"]
                    or amount > row["bound"]
                )
            usage = dict(tokens or {}, estimatedMicros=amount)
            if (
                rid
                and db.execute(
                    "SELECT 1 FROM ai_attempt WHERE wid=? AND provider=? AND account=? AND request=?",
                    (self.wid, cfg["provider"], row["account"], rid),
                ).fetchone()
            ):
                # Ambiguous duplicate: never double-count or release it without reconciliation.
                amount, rid, usage = None, "", {}
            state = "counted" if amount is not None else "pending"
            db.execute(
                "UPDATE ai_attempt SET state=?,amount=?,request=?,usage=? WHERE wid=? AND id=?",
                (state, amount, rid, compact(usage), self.wid, aid),
            )
            if overflow or rejected or doc and not match_model:
                self._suspend(db, cfg["provider"], "计费上界异常或模型资格失效", cfg=cfg)
            audit(
                db,
                p,
                "模型请求结算" if amount is not None else "模型费用待核",
                aid,
                "异常" if overflow else ("成功" if amount is not None else "待核"),
                before=f"预占 {row['bound']} 微美元",
                after=f"已计 {amount} 微美元" if amount is not None else f"待核 {row['bound']} 微美元",
            )
            return amount is not None and not overflow

    def _transport(self, p, cfg, job, check, limit, *, probe=False, scene=False):
        step = 0

        def send(provider, key, path, body, progress):
            nonlocal step
            step += 1
            if bounded_astra(cfg) or (scene and provider == "gpt"):
                # Validate before disclosing input, and again before paid dispatch.
                # Count every tool continuation with the same reasoning and tools.
                with self.lock, closing(self.team.connect()) as db:
                    require(self.healthy, "团队账本或审计异常，已停止发送。", 503)
                    check()
                    self._reserve(db, p, cfg, job, step, limit, probe, body, preview=True)
                fields = {k: body[k] for k in ("model", "input", "tools", "reasoning", "text") if k in body}
                counts, _ = self.transport(provider, key, "/v1/responses/input_tokens", fields, None)
                size = counts.get("input_tokens") if isinstance(counts, dict) else None
                require(integer(size, 1), "无法核实输入长度，已停止推理。", 502)
                cap = request_price(cfg, probe)["inputLimit"]
                require(size <= cap, f"输入超过 {cap} Token，请缩小选区或新开对话。", 413)
            with self.lock:
                require(self.healthy, "团队账本或审计异常，已停止发送。", 503)
                check()
                with self.team.transaction() as db:
                    aid = self._reserve(db, p, cfg, job, step, limit, probe, body)
                try:
                    check()
                    with self.team.transaction() as db:
                        db.execute(
                            "UPDATE ai_attempt SET state='sending' WHERE wid=? AND id=?", (self.wid, aid)
                        )
                        audit(db, p, "模型请求提交", aid)
                except Exception:
                    with self.team.transaction() as db:
                        db.execute(
                            "UPDATE ai_attempt SET state='released' WHERE wid=? AND id=? AND state='reserved'",
                            (self.wid, aid),
                        )
                        audit(db, p, "发前撤销", aid, "取消")
                    raise
            try:
                doc, rid = self.transport(provider, key, path, body, progress)
            except Exception as exc:
                self._settle(p, cfg, aid, {}, "", isinstance(exc, api.Rejected))
                raise
            valid = self._settle(p, cfg, aid, doc if isinstance(doc, dict) else {}, rid, False)
            require(valid, "计费回执不完整或超出报价，已停止后续调用，请联系管理员核对。", 502)
            return doc, rid

        return send

    def _catalog(self, p, data, authorized):
        only(data, "provider key draft version")
        provider = data["provider"]
        require(provider in api.HOSTS)
        slot, draft_id = (p["id"], provider), token()
        principal = self._principal(p)
        with self.lock, closing(self.team.connect()) as db:
            require(authorized(), "登录已失效。", 403)
            version = self._policy(db)["version"]
            require(data["version"] == version, STALE, 409)
            saved = self._binding(db, provider)
            prior = self.drafts.get(data.get("draft"))
            if prior and not data.get("key"):
                require(
                    prior["principal"] == principal
                    and prior["provider"] == provider
                    and prior["version"] == version
                    and prior["expires"] > now(),
                    STALE,
                    409,
                )
            elif data.get("draft") and not data.get("key"):
                raise AIError(STALE, 409)
            key = data.get("key") or (prior or saved or {}).get("key")
            require(
                isinstance(key, str) and re.fullmatch(r"[!-~]{12,512}", key), "请输入有效的团队 API Key。"
            )
            self.latest[slot] = draft_id

        def fetch(*args):
            with self.lock:
                require(
                    authorized() and self.latest.get(slot) == draft_id and principal == self._principal(p),
                    STALE,
                    409,
                )
            return self.transport(*args)

        try:
            models = api.catalog(provider, key, fetch, team=True)
        except api.Rejected:
            with self.lock, self.team.transaction() as db:
                if saved and saved["key"] == key and self.latest.get(slot) == draft_id:
                    self._suspend(db, provider, "团队凭据或目录被拒绝", cfg=saved)
            raise
        with self.lock:
            require(
                authorized() and self.latest.get(slot) == draft_id and principal == self._principal(p),
                STALE,
                409,
            )
            with self.team.transaction() as db:
                require(self._policy(db)["version"] == version, STALE, 409)
                names = [m["id"] for m in models]
                if saved and saved["key"] == key and saved["model"] not in names:
                    self._suspend(db, provider, "现用型号已不在目录中", cfg=saved)
                version = self._policy(db)["version"]
                audit(db, p, "刷新团队模型目录", provider)
            self.drafts[draft_id] = {
                "key": key,
                "provider": provider,
                "models": names,
                "version": version,
                "principal": principal,
                "expires": now() + 600,
            }
            result = {"models": models, "draft": draft_id, "version": version}
            if provider == "gpt" and ASTRA in names and astra_price()["validUntil"] > now():
                result["recommended"] = {"model": ASTRA, "effort": "medium", "price": astra_price()}
            return result

    def _candidate(self, db, p, data):
        provider, model, effort, tools = (data[k] for k in ("provider", "model", "effort", "tools"))
        draft = self.drafts.get(data["draft"])
        require(
            provider in api.HOSTS
            and draft
            and draft["principal"] == self._principal(p)
            and draft["provider"] == provider
            and draft["version"] == data["version"] == self._policy(db)["version"]
            and draft["expires"] > now()
            and self.latest.get((p["id"], provider)) == data["draft"],
            STALE,
            409,
        )
        require(
            model in draft["models"]
            and effort in api.option(model, team=True)["modes"]
            and type(tools) is bool
            and (not tools or model in api.TEAM_MODES),
            "型号、推理档位或工具能力不可用。",
        )
        price = data.get("price")
        charge(price)
        if provider == "gpt" and model == ASTRA:
            require(price["inputLimit"] <= 922000 and price["outputLimit"] <= 128000, PRICE_ERROR)
            if price["source"] == astra_price()["source"]:
                require(price["inputLimit"] <= 272000, "标准短上下文价格最多覆盖 272000 个输入 Token。")
        return {
            "provider": provider,
            "model": model,
            "key": draft["key"],
            "effort": effort,
            "tools": tools,
            "price": price,
            "max_output": price["outputLimit"],
            "team": True,
            "blocked": False,
        }

    def _test(self, p, data, authorized):
        only(data, "provider model effort tools draft version price")
        with self.lock, closing(self.team.connect()) as db:
            require(authorized(), "登录已失效。", 403)
            cfg = self._candidate(db, p, data)
            q = quote(cfg, probe=True)
            job = token()
            draft = self.drafts[data["draft"]]
            draft["test"] = job

        def check():
            with self.lock, closing(self.team.connect()) as db:
                require(
                    authorized() and draft.get("test") == job and self._candidate(db, p, data) == cfg,
                    STALE,
                    409,
                )
                quote(cfg, probe=True)

        require(self.gate.acquire(False), "分析并发已满，请稍后再试。", 429)
        try:
            result = api.run_model(
                cfg,
                "",
                check=check,
                transport=self._transport(p, cfg, job, check, q["turnMicros"], probe=True),
            )
            with self.lock:
                check()
                with self.team.transaction() as db:
                    audit(db, p, "团队模型测试", cfg["model"])
                proof = self._ticket(p, "publish", fingerprint=fingerprint(data), job=job)
                return dict(
                    q,
                    proof=proof,
                    receipts=result["receipts"],
                    expires=min(draft["expires"], self.tickets[proof]["expires"], cfg["price"]["validUntil"]),
                )
        finally:
            self.gate.release()

    def _admin(self, db, p, op, data):
        if op == "usage":
            return self._usage(db, p, data, True)
        if op == "quote":
            only(data, "provider model effort tools draft version price")
            return quote(self._candidate(db, p, data), probe=True)
        if op == "reconcile":
            return self._reconcile(db, p, data)
        if op == "state":
            only(data, "")
        elif op == "limits":
            self._set_limits(db, p, data)
        elif op == "retention":
            only(data, "days")
            require(data["days"] in (30, 90, 180))
            old = self._policy(db)["days"]
            db.execute("UPDATE ai_policy SET days=? WHERE wid=?", (data["days"], self.wid))
            audit(db, p, "历史保留策略", before=f"{old} 天", after=f"{data['days']} 天")
        elif op == "publish":
            only(data, "provider model effort tools draft version price proof confirm")
            require(data["confirm"] is True)
            cfg = self._candidate(db, p, data)
            quote(cfg)
            receipt = self._consume(p, "publish", data["proof"])
            payload = {k: v for k, v in data.items() if k not in ("confirm", "proof")}
            require(
                receipt["fingerprint"] == fingerprint(payload)
                and self.drafts[data["draft"]].get("test") == receipt["job"],
                STALE,
                409,
            )
            provider = cfg["provider"]
            prev = self._binding(db, provider) or {}
            changed = self._policy(db)["active"] != provider or any(prev.get(k) != v for k, v in cfg.items())
            cfg.update(verified=now(), memo={**prev.get("memo", {}), cfg["model"]: cfg["effort"]})
            db.execute(
                "INSERT OR REPLACE INTO ai_model VALUES (?,?,?)",
                (self.wid, provider, self._seal(provider, cfg)),
            )
            db.execute(
                "UPDATE ai_policy SET version=version+1,generation=generation+?,active=? WHERE wid=?",
                (int(changed), provider, self.wid),
            )
            audit(db, p, "发布团队模型", cfg["model"], after=f"第 {self._policy(db)['generation']} 代")
        elif op in ("pause", "remove"):
            only(data, "version" if op == "pause" else "version provider confirm")
            policy = self._policy(db)
            require(data["version"] == policy["version"], STALE, 409)
            if op == "pause":
                require(policy["active"], UNAVAILABLE, 409)
                self._suspend(db, policy["active"], "管理员暂停")
                audit(db, p, "暂停团队分析", policy["active"])
            else:
                provider = data["provider"]
                require(data["confirm"] is True and provider in api.HOSTS and self._binding(db, provider))
                self._suspend(db, provider, "管理员移除")
                if policy["active"] != provider:
                    db.execute("UPDATE ai_policy SET version=version+1 WHERE wid=?", (self.wid,))
                db.execute("DELETE FROM ai_model WHERE wid=? AND provider=?", (self.wid, provider))
                for key, draft in list(self.drafts.items()):
                    if draft["provider"] == provider:
                        self.drafts.pop(key)
                audit(db, p, "删除团队凭据", provider)
        else:
            raise AIError(NOT_FOUND, 404)
        return self._state(db, p)

    def _scope(self, db, p, data):
        only(data, "intent rangeTicket")
        policy, _, _ = self._active(db)
        intent = selection(data)
        index = ScopeIndex(self.team.store)
        scope = build_scope(self.team.store, intent, index=index, summary=p["role"] != "admin")
        if intent["entry"] == "heatmap" and not intent.get("selected"):
            # An independent map includes all and only the actual paired members.
            before, after = intent.get("originalIds"), intent["ids"]
            require(
                isinstance(before, list)
                and len(before) == len(set(before))
                and all(k in index.active for k in before)
                and not scope["material"]["view"]["unpaired"],
                "请重新核对原勾选和独立图的有效配对。",
                409,
            )
            change = {
                "add": [k for k in after if k not in before],
                "drop": [k for k in before if k not in after],
                "keep": [k for k in after if k in before],
            }
            scope["change"] = change
            key = self._range_key(p, policy, intent, scope)
            if data.get("rangeTicket"):
                claim = self._consume(p, "range", data["rangeTicket"])
                require(claim["key"] == key, STALE, 409)
                self.ranges[key] = {"expires": now() + 600}
            elif change["add"] or change["drop"]:
                scope["rangeTicket"] = self._ticket(p, "range", key=key)
            else:
                self.ranges[key] = {"expires": now() + 600}
        else:
            require(not data.get("rangeTicket"), STALE, 409)
        return scope

    def _trial(self, db, p, data):
        tid = data.get("session")
        current = latest = None
        if tid:
            require(isinstance(tid, str))
            cached = self.temporary.get(tid)
            if cached:
                require(cached["principal"] == self._principal(p) and cached["expires"] > now(),
                        NOT_FOUND, 404)
                body, version = cached["body"], cached["version"]
            else:
                require(p["role"] != "shared", NOT_FOUND, 404)
                row = self._thread(db, p, tid)
                require(row["restore"] == self.team.restore_epoch, NOT_FOUND, 404)
                body, version = self._open([p["id"], tid], row["sealed"]), row["version"]
            require(data.get("version") == version and body["intent"]["entry"] == "scenarioSelection",
                    "会话已更新，请重新核对。", 409)
            # The workspace may have advanced since a history item was saved.
            # Require identical evidence. A trial is not a new model call.
            current = build_scope(self.team.store, data["intent"], summary=p["role"] != "admin")
            require(self._content_id(current) == body["content"]
                    and current["scopeId"] == data["scopeId"], STALE, 409)
            latest = body["turns"][-1]["scene"]["state"]
        require(not data.get("export") or latest is not None, "请在有效选型对话中导出。", 409)
        result = scene_trial(self.team.store, data, summary=p["role"] != "admin",
                             scope=current, latest=latest)
        if data.get("export"):
            audit(db, p, "选型摘要导出" if data["export"] == "summary" else "选型清单导出",
                  data["scopeId"], after=digest(result["scene"]["state"]),
                  detail="独立试算" if data.get("trial") else "当前目标")
        return result

    def _range_key(self, p, policy, intent, scope):
        return fingerprint([self._principal(p), policy["generation"], intent, scope["scopeId"]])

    def _content_id(self, scope):
        return fingerprint(
            ["LAB-team-v1", self.wid, self.team.restore_epoch, scope["members"], scope["material"]]
        )

    def _thread(self, db, p, tid):
        row = db.execute(
            "SELECT * FROM ai_thread WHERE wid=? AND owner=? AND tid=? AND expires>?",
            (self.wid, p["id"], tid, now()),
        ).fetchone()
        require(row, NOT_FOUND, 404)
        return row

    def _running(self, db, owner, tid):
        row = db.execute(
            "SELECT id FROM ai_job WHERE wid=? AND owner=? AND tid=? AND state='running'",
            (self.wid, owner, tid),
        ).fetchone()
        return row[0] if row else None

    def _history_item(self, db, p, row, index, prefs, detail):
        tid = row["tid"]
        item = {
            "session": tid,
            "readable": False,
            "title": "内容已不可用",
            "canContinue": False,
            "reason": "原证据已撤回或无法核验。",
        }
        if row["restore"] != self.team.restore_epoch:
            return item
        body = self._open([p["id"], tid], row["sealed"])
        intent = dict(body["intent"], revision=index.revision)
        try:
            current = build_scope(self.team.store, intent, index=index, summary=p["role"] != "admin")
        except (AIError, KeyError, ValueError, TypeError):
            return item
        if intent["entry"] == "scenarioSelection":
            before = body["scope"]["material"]["view"]
            after = current["material"]["view"]
            if (not p["ai"] or before["summaryOnly"] != after["summaryOnly"]
                    or before["evidence"] != after["evidence"]):
                return item
        if current["members"] != body["scope"]["members"]:
            return item
        turns = body["turns"]
        reason = ""
        if body["content"] != self._content_id(current):
            reason = "分析口径已变化，请核对后新开对话。"
        elif prefs["generation"] != body["generation"]:
            reason = "团队模型已变化，请核对后新开对话。"
        elif not prefs["canUse"]:
            reason = "当前仅可回看历史。"
        elif len(turns) >= 40:
            reason = "已达 40 轮，请新开对话。"
        item.update(
            readable=True,
            version=row["version"],
            pinned=bool(row["pinned"]),
            updated=row["updated"],
            expires=row["expires"],
            running=int(bool(self._running(db, p["id"], tid))),
            canContinue=not reason,
            reason=reason,
            entry=intent["entry"],
            title=body["title"],
            count=current["material"]["view"].get("count", len(intent["ids"])),
            rounds=len(turns),
            target=body["target"],
            generation=body["generation"],
            **body["model"],
        )
        if detail:
            frozen = dict(body["scope"], scopeId=current["scopeId"], revision=index.revision)
            item.update(intent=intent, scope=frozen, turns=turns)
        return item

    def _check_empty_history(self):
        # No evidence to project. Check JSON and the unique storage keys in one
        # snapshot. Defer suspect or legacy inputs to the original ScopeIndex.
        with closing(self.team.store.connect()) as c:
            try:
                suspect = c.execute("""
                    SELECT 1 WHERE NOT EXISTS (SELECT 1 FROM workspace_meta WHERE singleton=1)
                    UNION ALL SELECT 1 FROM workspace_meta WHERE NOT json_valid(payload)
                        OR json_type(payload,'$.baselineGovernance') IS NOT 'object'
                    UNION ALL SELECT 1 FROM test_suites WHERE id IS NULL OR NOT json_valid(payload)
                        OR json_extract(payload,'$.id') IS NOT id OR json_type(payload,'$.rows') IS NOT 'array'
                    UNION ALL SELECT 1 FROM runs WHERE id IS NULL OR NOT json_valid(payload)
                        OR json_extract(payload,'$.id','$.suiteId') <> json_array(id,suite_id)
                    UNION ALL SELECT 1 FROM import_batches WHERE id IS NULL OR NOT json_valid(payload)
                        OR json_extract(payload,'$.id') IS NOT id
                    UNION ALL SELECT 1 FROM baseline_active WHERE NOT json_valid(payload)
                        OR json_extract(payload,'$.runId') IS NOT run_id
                        OR NOT EXISTS (SELECT 1 FROM runs WHERE id=run_id)
                        OR json_type(payload,'$.kind') IS NOT 'text' OR json_type(payload,'$.releaseId') IS NOT 'text'
                    LIMIT 1
                """).fetchone()
            except sqlite3.OperationalError as exc:
                if not str(exc).startswith("no such function: json_"):
                    raise
                suspect = True
        if suspect:
            with self.lock:
                ScopeIndex(self.team.store)

    def _history(self, db, p, op, data):
        if op == "read":
            prefs = self._preferences(db, p)
            index = ScopeIndex(self.team.store)
            only(data, "session")
            row = self._thread(db, p, data["session"])
            return self._history_item(db, p, row, index, prefs, True)
        only(data, "query entry")
        query, entry = (data.get("query") or "").strip().casefold(), data.get("entry")
        require(len(query) <= 200)
        items = []
        index = None
        for row in db.execute(
            "SELECT * FROM ai_thread WHERE wid=? AND owner=? AND expires>? "
            "ORDER BY pinned DESC, updated DESC, rowid DESC",
            (self.wid, p["id"], now()),
        ):
            if index is None:
                prefs = self._preferences(db, p)
                index = ScopeIndex(self.team.store)
            item = self._history_item(db, p, row, index, prefs, bool(query))
            if entry and item.get("entry") != entry:
                continue
            if query:
                if not item["readable"]:
                    continue
                turns = item.pop("turns")
                item.pop("scope")
                item.pop("intent")
                fields = [item["title"], item["model"], item["provider"]] + [
                    turn["question"] for turn in turns
                ]
                if not any(query in v.casefold() for v in fields):
                    continue
            items.append(item)
        if index is None:
            return None  # No visible thread. Only a business-store health check remains.
        return {"items": items, "total": len(items)}

    def _edit(self, db, p, data):
        only(data, "session version title pinned")
        require(p["ai"], "当前仅可回看和删除历史。", 403)
        tid = data["session"]
        row = self._thread(db, p, tid)
        require(row["version"] == data["version"] and not self._running(db, p["id"], tid), STALE, 409)
        require(self._history(db, p, "read", {"session": tid})["readable"], NOT_FOUND, 404)
        body = self._open([p["id"], tid], row["sealed"])
        require("title" in data or "pinned" in data)
        if "title" in data:
            title = data["title"].strip()
            require(0 < len(title) <= 100 and title.isprintable(), "请填写 1 到 100 字的标题。")
            body["title"] = title
        pinned = data.get("pinned", bool(row["pinned"]))
        require(type(pinned) is bool)
        db.execute(
            "UPDATE ai_thread SET pinned=?,version=version+1,sealed=? WHERE wid=? AND owner=? AND tid=?",
            (int(pinned), self._seal([p["id"], tid], body), self.wid, p["id"], tid),
        )
        audit(db, p, "调整本人会话", after=f"版本 {row['version'] + 1}")
        return {"ok": True, "version": row["version"] + 1}

    def _delete_set(self, db, p, selection):
        result = {}
        owner = p["id"]
        for row in db.execute(
            "SELECT * FROM ai_thread WHERE wid=? AND owner=? AND expires>?", (self.wid, owner, now())
        ):
            tid = row["tid"]
            if selection is None or tid in selection:
                body = self._open([owner, tid], row["sealed"])
                result[tid] = {
                    "version": row["version"],
                    "rounds": len(body["turns"]),
                    "pinned": row["pinned"],
                    "job": None,
                }
        for row in db.execute(
            "SELECT id,tid FROM ai_job WHERE wid=? AND owner=? AND state='running' AND tid IS NOT NULL",
            (self.wid, owner),
        ):
            if selection is None or row["tid"] in selection:
                result.setdefault(row["tid"], {"version": 0, "rounds": 0, "pinned": 0})["job"] = row["id"]
        return result

    def _delete(self, db, p, op, data):
        if op == "delete-preview":
            only(data, "sessions all")
            selection = data.get("sessions")
            if data.get("all") is True:
                require(not selection)
                selection = None
            else:
                require(isinstance(selection, list) and selection and len(set(selection)) == len(selection))
            current = self._delete_set(db, p, selection)
            require(current and (selection is None or len(selection) == len(current)), NOT_FOUND, 404)
            ticket = self._ticket(p, "delete", selection=selection, current=current)
            return {
                "ticket": ticket,
                "count": len(current),
                "pinned": sum(x["pinned"] for x in current.values()),
                "rounds": sum(x["rounds"] for x in current.values()),
                "running": sum(bool(x["job"]) for x in current.values()),
            }
        only(data, "ticket")
        proof = self._consume(p, "delete", data["ticket"])
        current = self._delete_set(db, p, proof["selection"])
        require(current == proof["current"], "会话、轮次或在途任务有变化，请重新确认删除范围。", 409)
        for tid in current:
            args = (self.wid, p["id"], tid)
            db.execute("INSERT OR IGNORE INTO ai_deleted VALUES (?,?,?,?)", (*args, now()))
            db.execute("DELETE FROM ai_thread WHERE wid=? AND owner=? AND tid=?", args)
            db.execute("UPDATE ai_job SET state='deleted' WHERE wid=? AND owner=? AND tid=?", args)
        audit(db, p, "删除本人历史", after=f"{len(current)} 条")
        for job_id, job in list(self.jobs.items()):
            if job["owner"] == p["id"] and job["tid"] in current and not job["temporary"]:
                self.jobs.pop(job_id)
        return {"deleted": len(current)}

    def _context(self, db, p, data):
        only(
            data,
            "messageId question target once session generation intent scopeId temporary version turnMicros",
        )
        question, mid, target = data["question"], data["messageId"], data.get("target")
        require(
            isinstance(question, str)
            and 0 < len(question.strip()) <= 8000
            and isinstance(mid, str)
            and re.fullmatch(r"[A-Za-z0-9_-]{16,80}", mid)
            and (target is None or integer(target, 1, 3600000))
        )
        temporary, once = data.get("temporary", False), data.get("once", False)
        require(
            type(temporary) is bool and type(once) is bool and (temporary or p["role"] != "shared"),
            "共享身份只允许临时对话。",
            403,
        )
        policy, cfg, cost = self._active(db)
        require(policy["generation"] == data["generation"], STALE, 409)
        version, tid = data["version"], data.get("session")
        require(integer(version) and (tid is None or isinstance(tid, str)))
        intent = selection(data)
        scope = build_scope(self.team.store, intent, summary=p["role"] != "admin")
        require(data["scopeId"] == scope["scopeId"], "材料已变化，请重新核对。", 409)
        if intent["entry"] == "heatmap" and not intent.get("selected"):
            require(not scope["material"]["view"]["unpaired"], STALE, 409)
            if not tid:
                key = self._range_key(p, policy, intent, scope)
                require(self.ranges.get(key, {}).get("expires", 0) > now(), "请重新确认独立图的范围。", 409)
        content = self._content_id(scope)
        if tid:
            if temporary:
                cache = self.temporary.get(tid)
                require(
                    cache and cache["principal"] == self._principal(p) and cache["expires"] > now(),
                    NOT_FOUND,
                    404,
                )
                body, actual = cache["body"], cache["version"]
                days = 0
            else:
                row = self._thread(db, p, tid)
                require(row["restore"] == self.team.restore_epoch, NOT_FOUND, 404)
                body, actual, days = self._open([p["id"], tid], row["sealed"]), row["version"], row["days"]
            require(
                actual == version
                and body["content"] == content
                and body["generation"] == data["generation"]
                and (once or body["target"] == target),
                "历史、条件或选区已变化，请重新核对。",
                409,
            )
            require(not self._running(db, p["id"], tid), "当前对话正在生成，请稍后再试。", 409)
        else:
            require(version == 0, STALE, 409)
            days = policy["days"]
            body = {
                "scope": scope,
                "intent": intent,
                "content": content,
                "generation": data["generation"],
                "target": target,
                "model": self._public(cfg),
                "turns": [],
                "title": " ".join(question.split())[:48],
            }
        prior = [] if once else body["turns"]
        require(len(prior) < 40, "已达到对话轮次上限，请新开对话。", 409)
        limit = data.get("turnMicros", cost["turnMicros"])
        require(
            integer(limit, cost["nextMicros"], cost["turnMicros"]),
            "单轮限额不能低于单次请求上界或高于整轮上界。",
        )
        cost["turnMicros"] = limit
        signature = fingerprint([data, self._principal(p), content, cfg["price"], cost, prior, days])
        return {
            "prior": prior,
            "scope": scope,
            "body": body,
            "cfg": cfg,
            "days": days,
            "cost": cost,
            "signature": signature,
            "once": once,
            "temporary": temporary,
        }

    def _preview(self, db, p, data):
        if "autoLimit" in data:
            require(data["autoLimit"] is True and "turnMicros" not in data)
            _, _, cost = self._active(db)
            limit = self._default_turn_limit(db, p, cost)
            require(
                limit >= cost["nextMicros"],
                f"额度不足，单次请求需预占 ${cost['nextMicros'] / 1000000:.6f}，"
                f"当前可用 ${limit / 1000000:.6f}。请核对用量或等待额度恢复。",
                429,
            )
            # The ticket signs the exact cap returned to the caller. Existing
            # explicit-cap previews continue to use the same API contract.
            data = {k: v for k, v in data.items() if k != "autoLimit"}
            data["turnMicros"] = limit
        ctx = self._context(db, p, data)
        ticket = self._ticket(p, "send", signature=ctx["signature"])
        expires = min(self.tickets[ticket]["expires"], ctx["cfg"]["price"]["validUntil"])
        return dict(ctx["cost"], ticket=ticket, expires=expires, **self._public(ctx["cfg"]))

    def _check_job(self, db, p, job, *, running=True):
        require(job and job["principal"] == self._principal(p) and job["expires"] > now(), NOT_FOUND, 404)
        row = db.execute(
            "SELECT state FROM ai_job WHERE wid=? AND owner=? AND id=?", (self.wid, p["id"], job["id"])
        ).fetchone()
        require(
            row and row["state"] in (("running",) if running else ("running", "done", "failed")),
            NOT_FOUND,
            404,
        )
        with closing(self.team.store.connect()) as business:
            check_scene_stamp(business, job.get("sceneStamp"))
            revision = business.execute("SELECT revision FROM workspace_meta WHERE singleton=1").fetchone()[0]
        require(
            job["generation"] == self._policy(db)["generation"]
            and job["revision"] == revision
            and job["validUntil"] > now(),
            "数据、报价或模型已变化，请重新核对。",
            409,
        )
        if job["source"] and not job["temporary"]:
            row = self._thread(db, p, job["source"])
            if running:
                require(row["version"] == job["version"], STALE, 409)
        elif job["source"]:
            cache = self.temporary.get(job["source"])
            require(
                cache and cache["expires"] > now() and cache["principal"] == job["principal"], NOT_FOUND, 404
            )
        if not job["temporary"] and not job["once"] and not running and job["status"] == "done":
            self._thread(db, p, job["tid"])

    def _start(self, p, data, authorized):
        mid = digest(data["messageId"])
        payload = {k: v for k, v in data.items() if k != "ticket"}
        principal, fp = self._principal(p), fingerprint(payload)
        with self.lock:
            require(authorized(), "登录已失效。", 403)
            with self.team.transaction() as db:
                prior = db.execute(
                    "SELECT * FROM ai_job WHERE wid=? AND owner=? AND mid=?", (self.wid, p["id"], mid)
                ).fetchone()
                if prior:
                    require(prior["principal"] == principal and prior["state"] != "deleted", NOT_FOUND, 404)
                    require(prior["fingerprint"] == fp, "同一请求编号的内容不同。", 409)
                    if prior["id"] in self.jobs:
                        self._check_job(db, p, self.jobs[prior["id"]], running=False)
                    return {"job": prior["id"], "status": prior["state"], "repeated": True}
                ctx = self._context(db, p, payload)
                ticket = self._consume(p, "send", data.get("ticket"))
                require(ticket["signature"] == ctx["signature"], STALE, 409)
                transient = ctx["once"] or ctx["temporary"]
                tid = payload.get("session") or token()
                if ctx["temporary"] and not ctx["once"]:
                    require(
                        not any(j["status"] == "running" and j["tid"] == tid for j in self.jobs.values()),
                        "当前临时对话正在生成。",
                        409,
                    )
                job_id = token()
                job = {
                    "id": job_id,
                    "owner": p["id"],
                    "tid": tid,
                    "principal": principal,
                    "status": "running",
                    "partial": "",
                    "generation": payload["generation"],
                    "revision": ctx["scope"]["revision"],
                    "sceneStamp": scene_stamp(ctx["scope"]["material"]),
                    "expires": now() + 1800,
                    "validUntil": ctx["cfg"]["price"]["validUntil"],
                    "source": payload.get("session"),
                    "once": ctx["once"],
                    "temporary": ctx["temporary"],
                    "version": payload["version"],
                }
                db.execute(
                    "INSERT INTO ai_job VALUES(?,?,?,?,?,?,?,'running',?)",
                    (self.wid, p["id"], job_id, mid, None if transient else tid, principal, fp, now()),
                )
                audit(db, p, "受理分析任务")
            self.jobs[job_id] = job
            try:
                require(self.gate.acquire(False), "分析并发已满，请稍后再试。", 429)
                try:
                    threading.Thread(
                        target=self._worker,
                        args=(p, payload, ctx, job, authorized),
                        daemon=True,
                        name="lab-team-analysis",
                    ).start()
                except Exception:
                    self.gate.release()
                    raise
            except Exception as exc:
                self._failure(p, job, exc)
                raise
            return {"job": job_id}

    def _failure(self, p, job, exc):
        with self.lock:
            if isinstance(exc, sqlite3.Error):
                self.healthy = False
            if job["status"] != "running":
                return
            job.update(status="failed", partial="", error=str(clean_error(exc)))
            with self.team.transaction() as db:
                changed = db.execute(
                    "UPDATE ai_job SET state='failed' WHERE wid=? AND id=? AND state='running'",
                    (self.wid, job["id"]),
                ).rowcount
                if changed:
                    audit(db, p, "分析任务结束", outcome="失败", detail="请求未完成，已受理的费用独立核对")

    def _worker(self, p, payload, ctx, job, authorized):
        cfg = ctx["cfg"]

        def check():
            with self.lock, closing(self.team.connect()) as db:
                require(authorized(), "登录或授权已失效。", 403)
                self._check_job(db, p, job)

        def progress(text):
            # Never deliver a stream chunk without the poll-time authorization check.
            # Continue receiving the original receipt even after cancellation.
            with self.lock:
                if job["status"] == "running" and self.jobs.get(job["id"]) is job:
                    job["partial"] += text

        try:
            result = api.run_model(
                cfg,
                payload["question"],
                ctx["scope"]["material"],
                ctx["prior"],
                payload.get("target"),
                check=check,
                emit=progress,
                transport=self._transport(p, cfg, job["id"], check, ctx["cost"]["turnMicros"],
                                          scene=job["sceneStamp"] is not None),
            )
            with self.lock:
                check()
                stamp, tid = now(), job["tid"]
                version = job["version"] + int(not job["once"])
                result.update(
                    model=cfg["model"],
                    effort=cfg["effort"],
                    version=version,
                    session=None if job["once"] else tid,
                    scopeId=ctx["scope"]["scopeId"],
                )
                with self.team.transaction() as db:
                    self._check_job(db, p, job)
                    if not job["once"]:
                        turn = dict(
                            result, question=payload["question"], target=payload.get("target"), created=stamp
                        )
                        body = dict(ctx["body"], turns=ctx["prior"] + [turn])
                        if not job["temporary"]:
                            require(
                                not db.execute(
                                    "SELECT 1 FROM ai_deleted WHERE wid=? AND owner=? AND tid=?",
                                    (self.wid, p["id"], tid),
                                ).fetchone(),
                                NOT_FOUND,
                                404,
                            )
                            db.execute(
                                """INSERT INTO ai_thread VALUES(?,?,?,?,?,?,?,0,?,?)
                                       ON CONFLICT(wid,owner,tid) DO UPDATE SET version=excluded.version,
                                       updated=excluded.updated,expires=excluded.expires,sealed=excluded.sealed""",
                                (
                                    self.wid,
                                    p["id"],
                                    tid,
                                    version,
                                    stamp,
                                    stamp + 86400 * ctx["days"],
                                    ctx["days"],
                                    self.team.restore_epoch,
                                    self._seal([p["id"], tid], body),
                                ),
                            )
                    db.execute("UPDATE ai_job SET state='done' WHERE wid=? AND id=?", (self.wid, job["id"]))
                    audit(
                        db, p, "分析任务结束", after="临时" if job["once"] or job["temporary"] else "已保存"
                    )
                if job["temporary"] and not job["once"]:
                    self.temporary[tid] = {
                        "body": body,
                        "version": version,
                        "principal": job["principal"],
                        "expires": stamp + 3600,
                    }
                job.update(status="done", partial="", result=result)
        except Exception as exc:  # noqa: BLE001 - terminate the background task without exposing a provider traceback
            try:
                self._failure(p, job, exc)
            except sqlite3.Error:
                self.healthy = False
        finally:
            self.gate.release()

    def _jobs(self, db, p, op, data):
        only(data, "job session" if op == "clear" else "job")
        principal = self._principal(p)
        job_id, tid = data.get("job"), data.get("session")
        if op == "clear":
            if tid:
                cache = self.temporary.get(tid)
                if cache and cache["principal"] == principal:
                    self.temporary.pop(tid)
            for key, job in list(self.jobs.items()):
                if (
                    job["principal"] == principal
                    and (job["temporary"] or job["once"])
                    and (key == job_id or job["tid"] == tid or not tid and not job_id and job["once"])
                ):
                    self._cancel(db, p, job)
                    if job["temporary"] and not job["once"]:
                        self.temporary.pop(job["tid"], None)
                    self.jobs.pop(key)
            return {"ok": True}
        job = self.jobs.get(job_id)
        require(job and job["principal"] == principal, NOT_FOUND, 404)
        if op == "cancel":
            self._cancel(db, p, job)
            return {"ok": True}
        self._check_job(db, p, job, running=False)
        return {k: job[k] for k in ("status", "partial", "result", "error") if k in job}

    def _cancel(self, db, p, job):
        changed = db.execute(
            "UPDATE ai_job SET state='cancelled' WHERE wid=? AND owner=? AND id=? AND state='running'",
            (self.wid, p["id"], job["id"]),
        ).rowcount
        if changed:
            audit(db, p, "停止生成", outcome="取消")
            job.update(status="cancelled", partial="")

    def _handle(self, p, op, data, authorized):
        with self.lock:
            require(authorized(), "登录已失效。", 403)
            require(isinstance(data, dict) and op in OPS, NOT_FOUND, 404)
            if op.startswith("admin/"):
                require(p["role"] == "admin" and p.get("control", False), "需要管理员控制台身份。", 403)
                if op not in ("admin/state", "admin/usage", "admin/quote"):
                    require(p.get("verified", False), "请先完成管理员身份复核。", 403)
            else:
                require(
                    not p.get("control")
                    and (
                        p["role"] in ("admin", "engineer", "analyst")
                        or p["role"] == "shared"
                        and p["id"] == "shared:lab"
                        and op in SHARED_OPS
                    ),
                    "当前身份不可用。",
                    403,
                )
                if op in ("scope", "scene-evaluate", "preview", "start", "poll") or p["role"] == "shared":
                    require(p["ai"], "当前身份未开通 AI。", 403)
            # Never open a network connection while holding the command lock.
            with self.team.transaction() as db:
                self._purge(db)
                if op in ("admin/catalog", "admin/test", "start"):
                    pass
                elif op.startswith("admin/"):
                    return self._admin(db, p, op[6:], data)
                elif op == "preferences":
                    only(data, "")
                    return self._preferences(db, p)
                elif op == "usage":
                    return self._usage(db, p, data, False)
                elif op == "scope":
                    return self._scope(db, p, data)
                elif op == "scene-evaluate":
                    return self._trial(db, p, data)
                elif op == "preview":
                    return self._preview(db, p, data)
                elif op in ("poll", "cancel", "clear"):
                    return self._jobs(db, p, op, data)
                elif op in ("history", "read"):
                    result = self._history(db, p, op, data)
                    if result is not None:
                        return result
                elif op == "edit":
                    return self._edit(db, p, data)
                elif op in ("delete-preview", "delete-history"):
                    return self._delete(db, p, op, data)
        if op == "history":
            # Authorization, expiry and the empty result were decided atomically.
            # This independent read exposes no workspace data and takes no team lock.
            self._check_empty_history()
            return {"items": [], "total": 0}
        if op == "admin/catalog":
            return self._catalog(p, data, authorized)
        if op == "admin/test":
            return self._test(p, data, authorized)
        return self._start(p, data, authorized)

    def handle(self, p, op, data, authorized):
        try:
            return self._handle(p, op, data, authorized)
        except Exception as exc:
            if isinstance(exc, sqlite3.Error):
                self.healthy = False
            if op not in ("preferences", "poll", "history", "read", "usage", "admin/state", "admin/usage"):
                with self.team.transaction() as db:
                    status = getattr(exc, "status", 500)
                    outcome = "冲突" if status == 409 else ("拒绝" if status < 500 else "失败")
                    audit(db, p, op if op in OPS else "未知操作", outcome=outcome, detail="请求未完成")
            if isinstance(exc, (KeyError, ValueError, AttributeError, TypeError, IndexError)):
                raise AIError("参数或响应不完整，请重新核对。") from None
            if isinstance(exc, (AIError, Problem)):
                raise
            raise AIError("团队分析暂不可用，请核对计费和审计状态。", 503) from None
