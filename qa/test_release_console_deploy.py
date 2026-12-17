"""Exercise the browser, CI, cutover, and rollback on an isolated Windows install."""
import argparse
import base64
from contextlib import ExitStack
import json
import os
from pathlib import Path
import shutil
import socket
import subprocess
import sys
from tempfile import TemporaryDirectory

from playwright.sync_api import expect, sync_playwright

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_release_console import ROOT, console, git, request
from release_console import GitWorkspace, PipelineConfig, ReleaseJobs
from release_pipeline import extract_commit, extract_inputs, wait_for_staged_files


APP_FILES = ("serve_shared.py", "shared_store.py", "requirements-shared.txt", "dist/index.html",
             "dist/admin.html", "deploy/start_shared.ps1", "deploy/Caddyfile")


def ports(count=4):
    with ExitStack() as stack:
        probes = [stack.enter_context(socket.socket()) for _ in range(count)]
        for item in probes:
            item.bind(("127.0.0.1", 0))
        return [item.getsockname()[1] for item in probes]


def command(args, log, *, success=True, timeout=70):
    try:
        with log.open("wb") as output:
            result = subprocess.run(list(map(str, args)), stdout=output, stderr=subprocess.STDOUT,
                                    timeout=timeout, creationflags=subprocess.CREATE_NO_WINDOW)
    except subprocess.TimeoutExpired as error:
        raise AssertionError(f"Timed out after {timeout}s\n" + log.read_text(encoding="utf-8",errors="replace")) from error
    detail = log.read_text(encoding="utf-8", errors="replace")
    if success and result.returncode:
        raise AssertionError(detail)
    if not success and not result.returncode:
        raise AssertionError("Expected failure: " + detail)
    return detail


def commit(repo, title):
    git(repo, "add", "-A")
    git(repo, "commit", "-m", title)
    return git(repo, "rev-parse", "HEAD")


def export_revision(source, revision, location, work):
    archive = work / (location.name + ".zip")
    command(["git", "-c", f"safe.directory={source.as_posix()}", "-C", source,
             "archive", "--format=zip", f"--output={archive}", revision], work / "archive.log")
    extract_commit(archive, location)
    with (work / "staging.log").open("ab") as log:
        wait_for_staged_files((p for p in location.rglob("*") if p.is_file()), log, timeout=60)


def init_repo(source, location, work, revision="HEAD"):
    export_revision(source, revision, location, work)
    git(location, "init", "--initial-branch=main")
    git(location, "config", "user.name", "QA Deploy")
    git(location, "config", "user.email", "qa-deploy@example.invalid")
    # The fixture starts with a single synthetic commit. Import the pinned
    # fallback and its parent so the real release pipeline can archive them.
    manifest = location / "deploy/rollback_compat.json"
    if manifest.exists():
        pin = json.loads(manifest.read_text(encoding="utf-8"))
        git(location, "fetch", "--no-tags", "--depth=2", str(source), pin["compatible"])
    base = commit(location, "QA fixture baseline")
    origin = work / "origin.git"
    origin.mkdir()
    git(origin, "init", "--bare", "--initial-branch=main")
    git(location, "remote", "add", "origin", str(origin))
    git(location, "push", "-u", "origin", "main")
    return base


def make_install(install, runtime_source, repo, data, work):
    private = install / "private"
    private.mkdir(parents=True)
    shutil.copytree(runtime_source / "runtime", install / "runtime")
    python = install / "runtime" / "python" / "python.exe"
    caddy = install / "runtime" / "caddy.exe"
    password = "QA-only-local-release"
    digest = subprocess.check_output([caddy, "hash-password", "--plaintext", password],
                                     text=True, encoding="utf-8").strip()
    (private / "caddy-bcrypt.txt").write_text(digest, encoding="utf-8")
    (private / "公网入口口令.txt").write_text("用户名：lab\n口令：" + password, encoding="utf-8")
    gateway_config = (repo / "deploy/Caddyfile").read_text(encoding="utf-8")
    if "LAB_GUEST_AUTH_IMPORT" in gateway_config:
        (private / "guest-account.caddy").write_text(f"guest {digest}\n",encoding="utf-8")
    input_dir = work / "inputs"
    extract_inputs(data, input_dir)
    command([python, "-X", "utf8", repo / "build.py", "--data-dir", input_dir], work / "build-initial.log")
    supplemental = ("build-support/nav-shell.json", "super_admin.py", "config_catalog.py", "src/config_catalog_seed.json", "baseline_governance.py", "baseline_key.py",
                    "dual_path_projection.py", "dist/analysis.html", "dist/analysis-guest.html", "dist/operations-admin.html")
    if (repo / "operations").is_dir():
        shutil.copytree(repo / "operations", install / "app/operations", dirs_exist_ok=True)
    for rel in APP_FILES + tuple(item for item in supplemental if (repo / item).is_file()):
        destination = install / "app" / rel
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(repo / rel, destination)
    initial = {"version": 6, "seq": 1, "imports": [], "results": [],
               "suites": [{"id": "TS-QA", "name": "QA 单独工作区", "route": "ASCEND_NATIVE",
                           "profile": {"mode": "fixed"}, "rows": []}]}
    seed = work / "qa-seed.json"
    seed.write_text(json.dumps(initial), encoding="utf-8")
    command([python, "-X", "utf8", install / "app/serve_shared.py", "--db", private / "workspace.sqlite",
             "seed", seed], work / "seed.log")


def stop_fixture(install, work):
    # Only executables copied into the fresh fixture may be stopped.
    script = work / "stop-fixture.ps1"
    script.write_text(
        "param([string]$Root)\n"
        "$prefix=(Resolve-Path -LiteralPath (Join-Path $Root 'runtime')).Path+[char]92\n"
        "Get-CimInstance Win32_Process | Where-Object {$_.ExecutablePath -and "
        "$_.ExecutablePath.StartsWith($prefix,[StringComparison]::OrdinalIgnoreCase)} | "
        "ForEach-Object {Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue}\n",
        encoding="utf-8")
    command(["pwsh", "-NoProfile", "-File", script, install], work / "stop.log")


def live(install):
    return json.loads((install / "private/运行状态.json").read_text(encoding="utf-8"))


def switch_arguments(install, candidate, revision, gateway, editor, admin, public):
    return ["pwsh", "-NoProfile", "-NonInteractive", "-File", ROOT / "deploy/switch_shared.ps1",
            "-InstallRoot", install, "-Candidate", candidate, "-Commit", revision,
            "-Site", f"http://127.0.0.1:{gateway}", "-PublicUrl", public,
            "-EditorPort", editor, "-AdminPort", admin]


def rest_workspace(admin):
    status, raw = request(f"http://127.0.0.1:{admin}", "/api/workspace")
    assert status == 200
    return json.loads(raw)


def action(page, action_name, *, confirm=False):
    with page.expect_response(lambda response:response.url.endswith("/api/actions")
                              and response.request.method == "POST",timeout=30000) as operation:
        page.locator(f'button[data-action="{action_name}"]').click()
        if confirm:
            page.locator('dialog button[value="confirm"]').click()
    assert operation.value.status == 202, operation.value.text()
    return operation.value.json()["id"]


def expect_action(jobs, page, identity, outcome="passed"):
    for _ in range(80):
        result = jobs.get(identity)
        if result["state"] != "running":
            assert result["state"] == outcome, result["output"]
            return
        page.wait_for_timeout(250)
    raise AssertionError(f"Still running: {jobs.get(identity)}")


def finish_pipeline(page, jobs, identity, state):
    # The LAB browser suites run sequentially and have individual time limits.
    # Join the job before inspecting the page or tearing down its temporary install.
    jobs.worker.join(timeout=30 * 60)
    result = jobs.get(identity)
    assert result["state"] == state, result["output"]
    label = {"passed": "通过", "failed": "失败"}[state]
    expect(page.locator("#logbar b")).to_contain_text(label, timeout=20_000)


def browser_checks(page, install, repo, admin, gateway, baseline, jobs, work, profile):
    expect(page.locator("#connected")).to_have_text("本机已连接")
    expect(page.locator("#production")).to_have_text(baseline[:10])
    problems = []
    page.on("pageerror", lambda problem: problems.append(str(problem)))
    original = rest_workspace(admin)
    guest_file = install / "private/guest-account.caddy"
    guest_original = guest_file.read_bytes() if guest_file.is_file() else None
    assert original["workspace"]["suites"][0]["id"] == "TS-QA"
    (repo / "本机发布台 QA.txt").write_text("QA-only", encoding="utf-8")
    (repo / "旁边的工作.txt").write_text("留在工作树", encoding="utf-8")
    action_path = '#list-worktree input[value="本机发布台 QA.txt"]'
    page.locator("#refresh").click()
    page.locator(action_path).check()
    expect_action(jobs,page,action(page,"stage"))
    expect(page.locator("#count-staged")).to_have_text("1",timeout=20000)
    expect(page.locator("#list-worktree")).to_contain_text("旁边的工作.txt")
    page.locator("#commit-message").fill("QA 选择性提交")
    expect_action(jobs,page,action(page,"commit"))
    expect(page.locator("#count-staged")).to_have_text("0",timeout=20000)
    expect(page.locator("#commit-message")).to_have_value("")
    browser_commit = git(repo, "rev-parse", "HEAD")
    expect_action(jobs,page,action(page,"push",confirm=True))
    expect(page.locator("#remote")).to_have_text(browser_commit[:10],timeout=20000)
    assert git(work / "origin.git", "rev-parse", "main") == browser_commit

    template = repo / "src/index.template.html"
    template.write_text(template.read_text(encoding="utf-8") + "\n<!-- qa-console-new-build -->\n",
                        encoding="utf-8")
    git(repo, "add", "src/index.template.html")
    git(repo, "commit", "-m", "QA new build")
    target = git(repo, "rev-parse", "HEAD")
    git(repo, "push", "origin", "main")
    page.locator("#refresh").click()
    expect(page.locator("#head")).to_have_text(target[:10])
    page.locator('input[name="profile"][value="' + profile + '"]').check()
    verification = action(page, "verify")
    expect(page.locator("#output")).to_contain_text("构建", timeout=10000)
    page.reload()
    finish_pipeline(page, jobs, verification, "passed")
    assert jobs.history()[0]["revision"] == target
    assert jobs.history()[0]["profile"] == profile
    page.locator('input[name="profile"][value="core"]').check()

    deployment = action(page, "deploy", confirm=True)
    finish_pipeline(page, jobs, deployment, "passed")
    expect(page.locator("#production")).to_have_text(target[:10], timeout=20_000)
    current = live(install)
    assert current["Commit"] == target
    assert jobs.history()[0]["profile"] == "e2e"
    actual_page = (install / "app/dist/index.html").read_bytes()
    assert b"qa-console-new-build" in actual_page
    assert rest_workspace(admin) == original
    protected = request(f"http://127.0.0.1:{gateway}", "/api/actions",
                        {"action": "push"}, {"Authorization": "Basic " + base64.b64encode(b"lab:QA-only-local-release").decode()})
    assert protected[0] == 404
    if guest_original is not None:
        assert guest_file.read_bytes() == guest_original
        guest_auth = {"Authorization":"Basic " + base64.b64encode(b"guest:QA-only-local-release").decode()}
        assert_retired(f"http://127.0.0.1:{gateway}")
        assert request(f"http://127.0.0.1:{gateway}","/api/workspace",headers=guest_auth)[0]==200
        assert request(f"http://127.0.0.1:{gateway}","/api/baselines",{"action":"preview"},guest_auth)[0]==403
    print("PASS 浏览器 Git 操作、绑定提交的 CI、刷新日志、真实发布及数据保全", flush=True)

    build = repo / "build.py"
    build.write_text(build.read_text(encoding="utf-8") + "\nraise SystemExit(9)\n", encoding="utf-8")
    git(repo, "add", "build.py")
    git(repo, "commit", "-m", "QA pre-cutover failure")
    git(repo, "push", "origin", "main")
    failure = action(page, "deploy", confirm=True)
    finish_pipeline(page, jobs, failure, "failed")
    assert jobs.history()[0]["phase"] == "构建"
    assert live(install)["ApiPid"] == current["ApiPid"]
    assert (install / "app/dist/index.html").read_bytes() == actual_page
    assert rest_workspace(admin) == original
    assert not problems, problems
    print("PASS 构建失败保留原进程、页面和数据库", flush=True)
    return target, actual_page, original


def check_catalog_upgrade(args):
    gateway, editor, admin, catalog, unused = ports(count=5)
    site = f"http://127.0.0.1:{gateway}"
    with TemporaryDirectory(prefix="lab-console-upgrade-") as directory:
        work = Path(directory).resolve()
        repo, candidate, install = (work / name for name in ("source", "candidate", "install"))
        baseline = init_repo(args.source, repo, work, args.upgrade_from)
        export_revision(args.source, "HEAD", candidate, work)
        revision = command(["git", "-c", f"safe.directory={args.source.as_posix()}",
                            "-C", args.source, "rev-parse", "HEAD"], work / "revision.log").strip()
        make_install(install, args.runtime_source, repo, args.data, work)
        python = install / "runtime/python/python.exe"
        command([python, "-X", "utf8", candidate / "build.py", "--data-dir", work / "inputs"], work / "build-new.log")
        initial = switch_arguments(install, repo, baseline, gateway, editor, admin, site)
        deploy = switch_arguments(install, candidate, revision, gateway, editor, admin, site)
        deploy += ["-CatalogPort", catalog]
        try:
            command(initial, work / "start.log")
            previous = live(install)
            workspace = rest_workspace(admin)
            seed = candidate / "src/config_catalog_seed.json"
            withheld = seed.with_suffix(".qa")
            seed.rename(withheld)
            refused = command(deploy, work / "missing.log", success=False)
            assert "config_catalog_seed.json" in refused
            assert live(install)["ApiPid"] == previous["ApiPid"]
            withheld.rename(seed)

            failed = deploy.copy()
            failed[failed.index("-PublicUrl") + 1] = f"http://127.0.0.1:{unused}"
            rolled_back = command(failed, work / "rollback.log", success=False, timeout=100)
            assert "应用回退成功" in rolled_back, rolled_back
            assert live(install)["Commit"] == baseline
            assert rest_workspace(admin) == workspace
            assert not (install / "app/config_catalog.py").exists()
            assert not (install / "app/src/config_catalog_seed.json").exists()

            command(deploy, work / "deploy.log")
            assert live(install)["Commit"] == revision
            assert live(install)["Administrator"] == f"http://127.0.0.1:{catalog}/admin.html"
            assert rest_workspace(catalog) == workspace
            assert "configCatalog" in rest_workspace(admin)["workspace"]
            assert (install / "app/src/config_catalog_seed.json").read_bytes() == seed.read_bytes()
            command(deploy, work / "redeploy.log")
            assert live(install)["Commit"] == revision
            assert rest_workspace(catalog) == workspace
            print("PASS 旧版升级、缺文件拒绝切换、回退清理和新版重复发布", flush=True)
        finally:
            stop_fixture(install, work)


def assert_retired(site):
    for user in ("lab", "guest"):
        login = base64.b64encode((user + ":QA-only-local-release").encode()).decode()
        auth = {"Authorization": "Basic " + login}
        assert request(site, "/api/workspace", headers=auth)[0] == 200
        for route in ("/ops/analysis", "/ops/admin?view=config", "/ops/admin?view=report",
                      "/ops/report-renderer.js", "/api/ops/session", "/api/ops/admin/status",
                      "/analysis.html", "/analysis-guest.html", "/operations-admin.html"):
            assert request(site, route, headers=auth)[0] in (403, 404), (user, route)
        assert request(site, "/api/ops/query", {}, auth)[0] in (403, 404)


def check_retirement(args):
    """Install a previous five-page snapshot, then exercise both switch outcomes."""
    from test_release_recovery import legacy_fixture
    import release_recovery
    gateway, editor, admin, catalog, unused = ports(count=5)
    site = f"http://127.0.0.1:{gateway}"
    with TemporaryDirectory(prefix="lab-retire-") as directory:
        work = Path(directory).resolve()
        repo, candidate, install = (work / name for name in ("previous", "candidate", "install"))
        export_revision(args.source, args.retire_from, repo, work)
        export_revision(args.source, "HEAD", candidate, work)
        revision = git(args.source, "rev-parse", "HEAD").strip()
        make_install(install, args.runtime_source, repo, args.data, work)
        assert (install / "app/dist/operations-admin.html").is_file()
        private = install / "private"
        legacy = private / "old-data"
        obj = legacy_fixture(legacy)
        profile = private / "ops-runtime.json"
        profile.write_text(json.dumps({"root": str(legacy)}), encoding="utf8")
        original = [release_recovery.file_hash(p) for p in (legacy / "ops.sqlite", obj)]
        python = install / "runtime/python/python.exe"
        command([python, "-X", "utf8", candidate / "build.py", "--data-dir", work / "inputs"], work / "build.log")
        deploy = switch_arguments(install, candidate, revision, gateway, editor, admin, site)
        deploy += ["-CatalogPort", catalog]
        try:
            if args.rollback:
                deploy[deploy.index("-PublicUrl") + 1] = f"http://127.0.0.1:{unused}"
                previous = {"Site": site, "Commit": args.retire_from}
                (private / "运行状态.json").write_text(json.dumps(previous), encoding="utf8")
                log = command(deploy, work / "switch.log", success=False, timeout=100)
                assert "应用回退成功" in log, log
            else:
                command(deploy, work / "switch.log", timeout=100)
            assert live(install)["Commit"] == (args.retire_from if args.rollback else revision)
            assert_retired(site)
            assert rest_workspace(catalog)["workspace"]["suites"][0]["id"] == "TS-QA"
            assert [release_recovery.file_hash(p) for p in (legacy / "ops.sqlite", obj)] == original
            assert {p.name for p in (install / "app/dist").iterdir()} == {"index.html", "admin.html"}
            bundles = list((private / "deployments").glob("*/lab-ops-recovery"))
            assert len(bundles) == 1
            release_recovery.restore(bundles[0], work / "restored")
            profile.rename(private / "retired.json")
            command(switch_arguments(install, candidate, revision, gateway, editor, admin, site)
                    + ["-CatalogPort", catalog], work / "second.log", timeout=100)
            assert len(list((private / "deployments").glob("*/lab-ops-recovery"))) == 1
            assert live(install)["Commit"] == revision
            assert_retired(site)
            assert rest_workspace(catalog)["workspace"]["suites"][0]["id"] == "TS-QA"
            print("PASS legacy retirement, archive, LAB-only second switch; rollback =", args.rollback)
        finally:
            stop_fixture(install, work)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--runtime-source", type=Path, required=True)
    parser.add_argument("--data", type=Path, required=True)
    parser.add_argument("--node", type=Path, required=True)
    parser.add_argument("--browser", type=Path, required=True)
    parser.add_argument("--screenshot", type=Path)
    parser.add_argument("--profile", choices=("core", "e2e"), default="core")
    parser.add_argument("--upgrade-from", metavar="COMMIT", help="Test upgrade and rollback from a legacy commit")
    parser.add_argument("--retire-from", metavar="COMMIT")
    parser.add_argument("--rollback", action="store_true")
    args = parser.parse_args()
    if args.retire_from:
        args.source = args.source.resolve()
        check_retirement(args)
        return
    if args.upgrade_from:
        args.source = args.source.resolve()
        check_catalog_upgrade(args)
        return
    gateway, editor, admin, catalog, unused = ports(count=5)
    site = f"http://127.0.0.1:{gateway}"
    with TemporaryDirectory(prefix="lab-console-qa-") as directory:
        work = Path(directory).resolve()
        repo, install = work / "source", work / "install"
        baseline = init_repo(args.source.resolve(), repo, work)
        make_install(install, args.runtime_source, repo, args.data, work)
        try:
            command(switch_arguments(install, repo, baseline, gateway, editor, admin, site) +
                    ["-CatalogPort", catalog], work / "start.log")
            config = PipelineConfig(install, args.data, Path(sys.executable), args.node, args.browser,
                                    site, site, editor, admin, catalog)
            jobs = ReleaseJobs(GitWorkspace(repo), config)
            with console(jobs) as (_, address), sync_playwright() as pw:
                browser = pw.chromium.launch(executable_path=args.browser, headless=True, args=["--no-sandbox"])
                page = browser.new_page(viewport={"width": 1365, "height": 980})
                page.goto(address)
                checked = browser_checks(page, install, repo, admin, gateway, baseline, jobs, work, args.profile)
                if args.screenshot:
                    page.screenshot(path=args.screenshot, full_page=True)
                browser.close()
            target, html, database = checked
            failed = switch_arguments(install, repo, baseline, gateway, editor, admin, f"http://127.0.0.1:{unused}")
            failed += ["-CatalogPort", catalog]
            output = command(failed, work / "rollback.log", success=False, timeout=100)
            assert "应用回退成功" in output, output
            assert live(install)["Commit"] == target
            assert (install / "app/dist/index.html").read_bytes() == html
            assert rest_workspace(admin) == database
            print("PASS 切换后健康检查失败，上一版应用与原 SQLite 恢复服务", flush=True)
        finally:
            stop_fixture(install, work)


if __name__ == "__main__":
    main()
