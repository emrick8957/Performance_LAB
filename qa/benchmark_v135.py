"""Offline P0 member workload on an integrity-checked disposable snapshot.

Build both checkouts first. Run this script in a fresh process for each,
alternating checkout order. See docs/系统设计与数据契约.md for comparison rules.
Only the QA gateway's synthetic identities and transport are used.
"""

import argparse
import hashlib
import json
import os
import shutil
import sqlite3
import statistics
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
from threading import Event
from unittest.mock import patch
from urllib.parse import urlsplit


def clock():
    return time.perf_counter_ns() / 1e6


def timing(start):
    return round(clock() - start, 3)


def make_copy(snapshot):
    def populate(folder):
        from shared_store import WorkspaceStore
        dest = Path(folder) / "workspace.sqlite"
        if dest.exists() or not dest.resolve().is_relative_to(Path(os.environ["LAB_QA_SCRATCH"]).resolve()):
            raise ValueError("Expected an empty QA directory")
        shutil.copyfile(snapshot, dest)
        with closing(sqlite3.connect(dest)) as db, db:
            if db.execute("PRAGMA integrity_check").fetchall() != [("ok",)]:
                raise ValueError("Unusable test snapshot")
            # Rebind the test copy to a fresh synthetic team.
            db.execute("DROP TABLE IF EXISTS work_identity")
            db.execute("DROP TABLE IF EXISTS team_events")
        return WorkspaceStore(dest)

    return populate


def resources(session):
    metrics = {m["name"]: m["value"] for m in session.send("Performance.getMetrics")["metrics"]}
    return dict(
        heapBytes=int(metrics["JSHeapUsedSize"]),
        domCounters=session.send("Memory.getDOMCounters"),
        taskMs=round(metrics["TaskDuration"] * 1000, 3),
        processCpuMs=round(time.process_time() * 1000, 3),
    )


def thresholds(page, session, rounds):
    levels = []
    for n in (1, 10, 90):
        if n == 90:
            page.locator("[data-pa=all]").first.click()
        else:
            picks = page.locator("input[data-check]")
            for i in range(n):
                if not picks.nth(i).is_checked():
                    picks.nth(i).check()
        info = page.evaluate("""() => ({
            groups: paActive.length,
            dots: document.querySelectorAll('[data-pa-dot]').length,
            charts: document.querySelectorAll('svg[data-metric]').length
        })""")
        assert info["groups"] == n if n < 90 else info["groups"] >= 90
        assert info["dots"] and info["charts"] == 4, info
        gain = page.locator("[data-pa=gain]").first
        assert gain.is_enabled()
        page.evaluate("""() => {
            window.bench = {added:0};
            bench.observer = new MutationObserver(mutations => {
                for (const item of mutations) for (const node of item.addedNodes)
                    if (node.querySelectorAll) bench.added += 1 + node.querySelectorAll('*').length;
            });
            bench.observer.observe(document.getElementById('content'), {childList:true,subtree:true});
        }""")
        samples = []
        start = resources(session)
        for value in ["48", "50", "55", "60", "65"] * rounds:
            page.evaluate("""() => {
                bench.added = 0;
                addEventListener('input', () => {bench.start = performance.now()}, {once:true,capture:true});
            }""")
            gain.fill(value)
            sample = page.evaluate("""async () => {
                await new Promise(done => requestAnimationFrame(() => requestAnimationFrame(done)));
                return {ms:performance.now()-bench.start, added:bench.added, groups:paActive.length,
                  dots:document.querySelectorAll('[data-pa-dot]').length, gain:paState.rules.gain};
            }""")
            assert sample["gain"] == int(value) and sample["groups"] == info["groups"]
            assert sample["dots"] == info["dots"]
            samples.append(sample)
        page.evaluate("bench.observer.disconnect()")
        levels.append(dict(info=info, samples=samples, start=start, end=resources(session)))
    return levels


def routes(page, session, rounds):
    calls, rows, traffic = [], [], []
    session.on("Network.loadingFinished", lambda event: traffic.append(event["encodedDataLength"]))

    def record(response):
        url = urlsplit(response.url)
        if url.path.startswith("/member/"):
            calls.append([url.path, response.status])

    page.on("response", record)
    page.evaluate("window.scrollTo(0,0)")
    session.send("Network.emulateNetworkConditions", dict(
        offline=False, latency=60, downloadThroughput=312500, uploadThroughput=-1,
    ))
    for _ in range(rounds):
        for view in ("history", "performanceAnalysis", "compare", "performanceAnalysis"):
            calls.clear()
            traffic.clear()
            old_origin = page.evaluate("performance.timeOrigin")
            start = clock()
            page.locator(f"button[data-view={view}]").first.click()
            page.wait_for_function("v=>window.labReady && S.view===v && !labStarting", arg=view)
            result = page.evaluate("""async () => {
                await new Promise(done => requestAnimationFrame(() => requestAnimationFrame(done)));
                return {origin: performance.timeOrigin, runs:DB.results.length};
            }""")
            assert result["runs"] > 0 and all(status < 400 for _, status in calls)
            rows.append(dict(view=view, ms=timing(start), reload=old_origin != result["origin"],
                             calls=list(calls), networkBytes=sum(traffic), document=result, resources=resources(session)))
    page.remove_listener("response", record)
    return rows


def contention(gateway, page, origin, rounds):
    from team_gateway import MEMBER_COOKIE
    sid = next(c["value"] for c in page.context.cookies(origin + "/member/") if c["name"] == MEMBER_COOKIE)
    actor = gateway.state.session(sid)
    assert actor["role"] == "analyst" and gateway.ai.lock is gateway.state.lock
    _, tag = gateway.work.member_light(actor, "")

    def hit():
        start = clock()
        current = gateway.state.session(sid)
        assert current and current["epoch"] == actor["epoch"]
        body, echo = gateway.work.member_light(current, tag)
        assert body is None and echo == tag
        return timing(start)

    def history(signal):
        def authorized():
            current = gateway.state.session(sid)
            valid = current and current["epoch"] == actor["epoch"]
            signal.set()  # Called under the shared lock.
            return valid

        start = clock()
        data = gateway.ai.handle(actor, "history", {}, authorized)
        assert data == {"items": [], "total": 0}
        return timing(start)

    rows = []
    with ThreadPoolExecutor(max_workers=1) as executor:
        for _ in range(rounds):
            signal = Event()
            before = hit()
            job = executor.submit(history, signal)
            if not signal.wait(10):
                job.result()
                raise TimeoutError("No authorization event")
            during = hit()
            rows.append(dict(before=before, during=during, empty=job.result(), after=hit()))
    return rows

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--checkout", type=Path, default=Path(__file__).resolve().parents[1])
    parser.add_argument("--snapshot", type=Path, required=True)
    parser.add_argument("--sha256", required=True)
    parser.add_argument("--rounds", type=int, default=3)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if args.rounds < 1 or args.output.exists():
        parser.error("Use positive rounds and a new output path")
    if not __debug__:
        parser.error("Assertions must be enabled")
    if args.snapshot.name != "workspace-before.sqlite" or hashlib.sha256(args.snapshot.read_bytes()).hexdigest() != args.sha256:
        parser.error("Use a verified pre-release snapshot")
    root = args.checkout.resolve()
    sys.path[:0] = [str(root / "qa"), str(root)]
    import test_team_gateway as qa
    from playwright.sync_api import expect

    errors = []
    expect.set_options(timeout=36000)
    serve = qa.create_server
    report = dict(snapshot=args.sha256, threads=4, rounds=args.rounds,
                  pageHash=hashlib.sha256((root / "dist/index.html").read_bytes()).hexdigest())
    with (
        patch.object(qa, "populate", make_copy(args.snapshot)),
        patch.object(qa, "create_server", lambda app, **kw: serve(app, **(kw | {"threads": 4}))),
        qa.site(qa.Wire()) as (origin, browser, store, gateway, _),
    ):
        admin = qa.control(browser, origin, errors)
        page, _ = qa.member(browser, origin, errors, "benchuser", qa.create(admin, "benchuser", "analyst"))
        admin.close()
        before = store.get(admin=True)
        report["revision"] = before["revision"]
        page.set_default_timeout(60000)
        session = page.context.new_cdp_session(page)
        session.send("Performance.enable")
        session.send("Network.enable")
        session.send("Network.setCacheDisabled", {"cacheDisabled": True})
        browser_session = browser.new_browser_cdp_session()

        def checkpoint():
            session.send("HeapProfiler.collectGarbage")
            processes = browser_session.send("SystemInfo.getProcessInfo")["processInfo"]
            return dict(resources(session), browserCpuMs=round(sum(p["cpuTime"] for p in processes) * 1000, 3))

        report["before"] = checkpoint()
        report["pairs"] = contention(gateway, page, origin, args.rounds * 2)
        print("Empty history and overlapping reads", report["pairs"], flush=True)

        def start():
            page.goto(origin + "/member/index.html?view=performanceAnalysis")
            page.wait_for_function("window.labReady && S.view==='performanceAnalysis' && !!document.querySelector('[data-pa=all]')")

        start()
        report["beforeInputs"] = checkpoint()
        report["levels"] = thresholds(page, session, args.rounds)
        print("Input ms", [statistics.median(s["ms"] for s in level["samples"])
                           for level in report["levels"]], flush=True)
        start()
        report["beforeNavigation"] = checkpoint()
        report["routes"] = routes(page, session, args.rounds)
        report["after"] = checkpoint()
        assert not errors and store.get(admin=True) == before
        assert report["routes"] and all(row["document"]["runs"] == len(before["workspace"]["results"])
                                        for row in report["routes"])
        print("Three hops ms", [round(sum(row["ms"] for row in report["routes"][i:i+3]), 1)
                                 for i in range(0, len(report["routes"]), 4)])
    with args.output.open("x", encoding="utf8") as file:
        json.dump(report, file, indent=2)
    print("PASS unchanged")


if __name__ == "__main__":
    main()
