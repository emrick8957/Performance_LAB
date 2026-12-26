"""Compare two trusted checkouts against one disposable member workspace.

Run from the new checkout with python -B qa/benchmark_v128.py ../Performance_LAB_V1.2.7
For V1.2.8 or later use --tagged-reference. Add --wide for 48 synthetic
report columns or --pages to serve both versions from this checkout's build.
No live database, HTTP listener or real account is used.
"""
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter
from uuid import uuid4
import argparse
import json
import math
import secrets
import statistics
import subprocess
import sys
import tracemalloc

ROOT = Path(__file__).resolve().parents[1]
ORIGIN = "https://localhost"
SAMPLES = 8


def prepare(root, wide=False):
    sys.path.insert(0, str(ROOT))
    from qa.test_baseline_governance import fixture_suite, fixture_run
    from qa.test_team_work import principal
    from qa.test_v128_workspace import make_test_shell
    from shared_store import WorkspaceStore, empty_workspace
    from serve_shared import named_site
    from super_admin import AdminState

    store = WorkspaceStore(root / "bench.sqlite")
    state, ids = empty_workspace(), []
    for i in range(35):
        suite = fixture_suite(f"TS-{i+1:06}", route="MA_SERVICE" if i < 29 else "ASCEND_NATIVE",
                              model="M" + str(i % 3), version="v" + str(i % 5))
        row = suite["rows"].pop()
        for _ in range(13 + (i < 3)):
            c = len(state["results"]) + 1
            name = f"C03_{c:04}"
            suite["rows"].append(dict(row, name=name, concurrency=c, data_num=c * 10, prefix_num=1))
            run = fixture_run(f"RUN-{c:06}", suite, name=name, configVersion=suite["version"],
                              values=dict(qps=c / 10, actual_input=16384, actual_output=1024,
                                          total_req=c * 10, max_concurrency=c, ttft_p90=3000, tpot_p90=18))
            if wide:
                run["raw"] = {f"synthetic_{k}": k for k in range(48)}
            state["results"].append(run)
            if c <= 312 or 380 < c <= 438:
                ids.append(run["id"])
        state["suites"].append(suite)
    store.save(0, state, admin=True, seed=True)
    for start in range(0, len(ids), 100):
        req = dict(operation="publish", runIds=ids[start:start+100])
        preview = store.baseline(dict(req, action="preview"), admin=True)
        assert not preview["blocked"]
        choices = [dict(runId=g["candidates"][0]["runId"], expectedReleaseId=None)
                   for g in preview["groups"]]
        store.baseline(dict(req, action="commit", choices=choices, revision=preview["revision"],
                            requestId=uuid4().hex), admin=True)
    (root / "super-admin").mkdir()
    AdminState(root / "super-admin").provision("qa-admin", ORIGIN, secrets.token_hex(20), secrets.token_bytes(20))
    _, gateway = named_site(store, make_test_shell(root), ORIGIN, create=True)
    user = dict(login="test-lab1", name="Tester", role="engineer", ai=False, roster="test-lab1", confirmed=True)
    ticket = gateway.state.manage(principal("dummy", "admin", control=True), "create", user)["ticket"]
    sid, _ = gateway.state.authenticate("activate", dict(login=user["login"], password=secrets.token_hex(18),
                                                        ticket=ticket), "fixture")
    return sid


def worker(root, sid, tagged, pages):
    # Each worker imports the actual product from the requested checkout.
    sys.path.insert(0, str(Path.cwd()))
    from serve_shared import named_site
    from shared_store import WorkspaceStore
    from team_gateway import MEMBER_COOKIE, TLS_HEADER

    dist = (ROOT if pages else root) / "dist"
    app, gateway = named_site(WorkspaceStore(root / "bench.sqlite"), dist, ORIGIN)
    base = dict(PATH_INFO="/member/api/workspace", REQUEST_METHOD="GET", HTTP_HOST="localhost",
                HTTP_COOKIE=MEMBER_COOKIE + "=" + sid, QUERY_STRING="projection=light")
    base[TLS_HEADER] = "verified"

    def one(mode):
        env = dict(base)
        if mode == "page":
            env.update(PATH_INFO="/member/index.html", QUERY_STRING="view=history")
        if mode in ("cold", "full_cold"):
            getattr(gateway.work, "_fingerprints", {}).clear()
        if mode in ("full", "full_cold"):
            env["QUERY_STRING"] = ""
        reuse = tagged and mode == "refresh"
        if reuse:
            env["HTTP_X_LAB_WORKSPACE_TAG"] = tag
        response = []
        started = perf_counter()
        parts = list(app(env, lambda status, headers, *args: response.append((status, dict(headers)))))
        elapsed = (perf_counter() - started) * 1000
        # Waitress accepts WSGI chunks. Verify bytes outside the timer without
        # copying a multi-megabyte page into another contiguous allocation.
        if mode == "page":
            digest = sha256()
            for chunk in parts:
                digest.update(chunk)
            assert sum(map(len, parts)) == int(response[0][1]["Content-Length"])
            body = digest.digest()
        else:
            body = b"".join(parts)
        status, headers = response[0]
        assert status.startswith("204" if reuse else "200"), status
        assert headers["Cache-Control"] == "no-store"
        received = headers.get("X-LAB-Workspace-Tag")
        if reuse:
            assert not body and received == tag
        return round(elapsed, 4), body, received

    _, light, tag = one("light")
    _, full, _ = one("full")
    data = json.loads(light)["workspace"]
    assert (len(data["suites"]), len(data["results"]), len(data["baselineGovernance"]["active"])) == (35, 458, 370)
    assert bool(tag) == tagged
    result = {"body": {name: [len(body), sha256(body).hexdigest()]
                       for name, body in (("light", light), ("full", full))}}

    expected = dict(cold=light, light=light, refresh=b"" if tagged else light, full=full, full_cold=full)
    if pages:
        expected["page"] = one("page")[1]
        result["body"]["page_sha256"] = expected["page"].hex()

    def check(mode):
        ms, body, _ = one(mode)
        assert body == expected[mode]
        return ms

    for mode in expected:
        check(mode)
        result[mode] = [check(mode) for _ in range(SAMPLES)]
    with ThreadPoolExecutor(max_workers=4) as pool:
        for mode in ("light", "refresh", "full"):
            list(pool.map(check, [mode] * 4))
            start = perf_counter()
            result[mode + "_4"] = list(pool.map(check, [mode] * (SAMPLES * 2)))
            result[mode + "_seconds"] = perf_counter() - start
    for mode in expected:
        tracemalloc.start()
        check(mode)
        result[mode + "_peak"] = tracemalloc.get_traced_memory()[1]
        tracemalloc.stop()
    return result


def summarize(batches):
    out = {}
    for name in (key for key, value in batches[0].items() if isinstance(value, list)):
        values = sorted(t for b in batches for t in b[name])
        out[name] = dict(n=len(values), median=round(statistics.median(values), 3),
                         p95=values[math.ceil(.95 * len(values)) - 1])
        if name.endswith("_4"):
            out[name]["rps"] = round(len(values) / sum(b[name[:-2] + "_seconds"] for b in batches), 2)
        else:
            out[name]["peak_bytes"] = statistics.median(b[name + "_peak"] for b in batches)
    return out


def main(reference, tagged_reference=False, wide=False, pages=False):
    versions = {"old": reference, "new": ROOT}
    batches = {k: [] for k in versions}
    with TemporaryDirectory(prefix="lab-read-") as tmp:
        sid = prepare(Path(tmp), wide)
        for i in range(4):
            for name in (("new", "old") if i % 2 else ("old", "new")):
                response = subprocess.check_output(
                    [sys.executable, "-B", "-X", "utf8", str(Path(__file__).resolve()), "--worker"],
                    input=json.dumps([tmp, sid, tagged_reference or name == "new", pages]).encode(), cwd=versions[name])
                batches[name].append(json.loads(response))
    bodies = batches["old"][0]["body"]
    assert all(batch["body"] == bodies for runs in batches.values() for batch in runs)
    summary = {k: summarize(v) for k, v in batches.items()}
    print(json.dumps(dict(synthetic=True, wide=wide, pages=pages, unit="ms", python=sys.version, summary=summary, batches=batches)))


if __name__ == "__main__":
    if sys.argv[1:] == ["--worker"]:
        directory, token, tagged, pages = json.load(sys.stdin)
        print(json.dumps(worker(Path(directory), token, tagged, pages)))
    else:
        parser = argparse.ArgumentParser(description=__doc__)
        parser.add_argument("reference", type=Path)
        parser.add_argument("--tagged-reference", action="store_true")
        parser.add_argument("--wide", action="store_true")
        parser.add_argument("--pages", action="store_true")
        args = parser.parse_args()
        main(args.reference.resolve(strict=True), args.tagged_reference, args.wide, args.pages)
