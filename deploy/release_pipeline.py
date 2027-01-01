"""Build and test an exact Git revision, then call the Windows release switch."""
from contextlib import contextmanager
from dataclasses import dataclass
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import time
from tempfile import TemporaryDirectory
from urllib.parse import urlsplit
from zipfile import ZipFile


TOOLS = Path(__file__).resolve().parent
DATA_FILES = ("dataset.json", "legacy_cases.json")
PROFILES = ("core", "e2e")
BOOTSTRAP = (
    "import runpy,sys; from pathlib import Path; root,script=sys.argv[1:3]; "
    "sys.path[:0]=[root,str(Path(script).parent)]; sys.argv=sys.argv[2:]; "
    "runpy.run_path(script,run_name='__main__')"
)


class ReleaseError(RuntimeError):
    """A release operation has been refused or failed."""


def log_line(log, text):
    log.write((str(text) + "\n").encode("utf-8", errors="replace"))


def wait_for_staged_files(paths, log, timeout=20):
    """Bound the wait for Windows scanners that briefly lock new build files."""
    deadline = time.monotonic() + timeout
    for path in paths:
        logged = False
        while True:
            try:
                with path.open("rb"):
                    break
            except PermissionError:
                if time.monotonic() >= deadline:
                    raise
                if not logged:
                    log_line(log, f"等待新生成文件可读 {path.name}")
                    logged = True
                time.sleep(0.2)


def run_command(args, log, *, cwd, env=None, timeout=90):
    command = [str(arg) for arg in args]
    log_line(log, "> " + subprocess.list2cmdline(command))
    try:
        result = subprocess.run(command, cwd=cwd, env=env, stdin=subprocess.DEVNULL,
                                stdout=log, stderr=subprocess.STDOUT, timeout=timeout,
                                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except subprocess.TimeoutExpired as error:
        raise ReleaseError(f"命令超过 {timeout} 秒") from error
    if result.returncode:
        raise ReleaseError(f"{Path(command[0]).name} 执行失败（退出码 {result.returncode}）")


@dataclass(frozen=True)
class PipelineConfig:
    install: Path
    data: Path | None
    qa_python: Path
    node: Path | None
    browser: Path | None
    public_url: str | None
    site: str
    editor_port: int
    admin_port: int
    catalog_port: int | None = None


def extract_inputs(source, target):
    target.mkdir()
    if source is None:
        raise ReleaseError("启动发布台时需指定 --data，指向构建数据目录或原交付 ZIP")
    if source.is_dir():
        for filename in DATA_FILES:
            shutil.copyfile(source / filename, target / filename)
        return
    with ZipFile(source) as archive:
        for filename in DATA_FILES:
            expected = "data/" + filename
            matches = [entry for entry in archive.infolist()
                       if entry.filename == expected or entry.filename.endswith("/" + expected)]
            if len(matches) != 1:
                raise ReleaseError(f"交付 ZIP 必须含有唯一的 {expected}")
            with archive.open(matches[0]) as incoming, (target / filename).open("wb") as outgoing:
                shutil.copyfileobj(incoming, outgoing)


def extract_commit(archive_path, tree):
    tree.mkdir()
    tree = tree.resolve()
    with ZipFile(archive_path) as archive:
        for entry in archive.infolist():
            if not (tree / entry.filename).resolve().is_relative_to(tree):
                raise ReleaseError("提交快照包含无效路径")
        archive.extractall(tree)


def browser_python(executable, tree, work):
    # An embeddable Windows interpreter ignores PYTHONPATH. Use a private copy
    # so child runners also import the exact staged source.
    pth = next(executable.parent.glob("python*._pth"), None)
    if pth is None:
        return executable
    runtime = work / "qa-runtime"
    shutil.copytree(executable.parent, runtime)
    (runtime / pth.name).write_text(str(tree) + "\n" + pth.read_text(encoding="utf-8"),
                                    encoding="utf-8")
    return runtime / executable.name


def validate_public_url(value):
    if value is None:
        return
    parsed = urlsplit(value)
    if (parsed.scheme not in {"http", "https"} or not parsed.hostname or parsed.username
            or parsed.password or parsed.path not in {"", "/"} or parsed.query or parsed.fragment):
        raise ValueError("--public-url 需要一个不含凭据的站点地址")


def build_rollback(git, tree, data, log):
    """Use the pinned old UI with a reader for the new workspace contract."""
    manifest = tree / "deploy/rollback_compat.json"
    if not manifest.is_file():
        return None
    pin = json.loads(manifest.read_text(encoding="utf-8"))
    previous, commit = pin["previous"], pin["compatible"]
    if not all(re.fullmatch("[0-9a-f]{40}", value) for value in (previous, commit)):
        raise ReleaseError("回退版本提交号无效")
    if git.read("rev-parse", commit + "^").strip() != previous:
        raise ReleaseError("兼容版必须直接基于指定的上一版，请核对 Git 历史")
    archive = tree.parent / "rollback.zip"
    target = tree.parent / "rollback"
    git.execute("archive", "--format=zip", f"--output={archive}", commit, log=log)
    extract_commit(archive, target)
    if os.name == "nt":
        wait_for_staged_files((p for p in target.rglob("*") if p.is_file()), log, timeout=60)
    for flags in ([], ["--check"]):
        run_command([sys.executable, "-X", "utf8", target / "build.py", *flags,
                     "--data-dir", data], log, cwd=target)
        if os.name == "nt":
            wait_for_staged_files([*target.glob("dist/*.html"), target / "build-support/nav-shell.json"], log)
    return target


def test_rollback(interpreter, tree, rollback, env, log):
    for script, args in (("test_w07_defaults.py", []), ("test_w07_rollback.py", [rollback]),
                         ("test_draft_updates.py", []), ("test_draft_updates.py", ["--shared"]),
                         ("test_scan_guard.py", [rollback]), ("test_workload_rollback.py", [rollback])):
        run_command([interpreter, "-B", "-X", "utf8", "-u", "-c", BOOTSTRAP, tree,
                     tree / "qa" / script, *args], log, cwd=tree, env=env, timeout=300)


TEAM_TESTS = {
    "gateway": (("test_team_startup.py", ()), ("test_team_gateway.py", ())),
    "work": (("test_team_ai.py", ()), ("test_team_ai_ui.py", ("--bundle",)),
             ("test_team_work.py", ()), ("test_v124.py", ()), ("test_team_work.py", ("--browser",))),
}

VERSION_JS = ("test_v125_pd.js", "test_v126_projection.js", "test_v128_refresh.js", "test_v129_boot.js")
VERSION_UNIT = ("test_v128_workspace.py", "test_v129_projection.py", "test_v129_pages.py", "test_v130_coach.py",
                "test_v139_scene.py")
SCENE_TESTS = ("test_v130_eval.py", "test_v130_service.py", "test_v130_ui.py")


def run_version_checks(interpreter, tree, env, log, *, browser=False):
    """The former console runs the same checks through its staged navigation entry."""
    for script in VERSION_JS:
        test = tree / "qa" / script
        if test.is_file() or (script == "test_v125_pd.js" and (tree / "src/pd_topology.js").is_file()):
            run_command([env["LAB_QA_NODE"], test], log, cwd=tree, env=env)
    scene_rules = tree / "qa" / "test_v139_scene.js"
    if scene_rules.is_file():
        run_command([env["LAB_QA_NODE"], scene_rules, "--rules-only"], log, cwd=tree, env=env)
    for script in VERSION_UNIT + (SCENE_TESTS if browser else ()):
        test = tree / "qa" / script
        if test.is_file():
            run_command([interpreter, "-B", "-X", "utf8", "-u", "-c", BOOTSTRAP, tree, test],
                        log, cwd=tree, env=env, timeout=160)


def run_team_tests(interpreter, tree, env, log, *, group=None):
    """Use the same test commands and failure handling in current and legacy consoles."""
    for batch in (TEAM_TESTS if group is None else (group,)):
        for script, flags in TEAM_TESTS[batch]:
            if script=="test_v124.py" and not (tree / "qa" / script).is_file():
                continue # earlier release archives do not contain the V1.2.4 suite
            run_command([interpreter, "-B", "-X", "utf8", "-u", "-c", BOOTSTRAP, tree,
                         tree / "qa" / script, *flags], log, cwd=tree, env=env, timeout=300)
            log_line(log, f"TEAM_CHECK_OK {script}" + (" " + " ".join(flags) if flags else ""))


def test_workload_release(interpreter, tree, env, log):
    for script, args in (("test_workload_management.py", ["--mode", "shared"]),
                         ("test_workload_management.py", ["--mode", "offline"]),
                         ("test_workload_retest.py", [])):
        run_command([interpreter, "-B", "-X", "utf8", "-u", "-c", BOOTSTRAP, tree,
                     tree / "qa" / script, *args], log, cwd=tree, env=env, timeout=240)


@contextmanager
def pipeline_directory(log):
    """Allow the Windows browser driver to release its handle without masking a test failure."""
    temp = TemporaryDirectory(prefix="performance-lab-ci-")
    try:
        yield temp.name
    finally:
        original = sys.exc_info()[1]
        for attempt in range(8):
            try:
                temp.cleanup()
                break
            except OSError as exc:
                if os.name == "nt" and isinstance(exc, PermissionError) and attempt < 7:
                    time.sleep(0.5)
                    continue
                if original is None:
                    raise
                log_line(log, f"临时目录清理失败，保留原始测试错误：{exc}")
            break


def run_pipeline(config, git, revision, profile, deploy, log, stage):
    if profile not in PROFILES:
        raise ReleaseError("未知验收范围")
    if not config.node or not config.node.is_file():
        raise ReleaseError("找不到 Node.js，JS 语法检查需要 --node")
    if not config.qa_python.is_file():
        raise ReleaseError("找不到 QA Python，请检查 --qa-python")
    with pipeline_directory(log) as directory:
        work = Path(directory).resolve()
        tree = work / "tree"
        archive = work / "commit.zip"
        data = work / "inputs"
        stage("构建", revision)
        git.execute("archive", "--format=zip", f"--output={archive}", revision, log=log)
        extract_commit(archive, tree)
        # Prepare the isolated Windows runtime before building. Launching the
        # Playwright driver immediately after copytree can hit sharing violations
        # while the freshly created JS files are still being scanned.
        browser_tests = profile == "e2e" or deploy
        if browser_tests:
            if not config.browser or not config.browser.is_file():
                raise ReleaseError("端到端测试需要可用的 Edge 或 Chromium 路径")
            interpreter = browser_python(config.qa_python, tree, work)
        extract_inputs(config.data, data)
        build = tree / "build.py"
        if os.name == "nt":
            paths = [build, *data.iterdir(), *(tree / "src").rglob("*")]
            wait_for_staged_files((p for p in paths if p.is_file()), log)
        run_command([sys.executable, "-X", "utf8", build, "--data-dir", data], log, cwd=tree)
        if os.name == "nt":
            wait_for_staged_files([*(tree / "dist").glob("*.html"),
                                   *(tree / "build-support").glob("*.json")], log)
        run_command([sys.executable, "-X", "utf8", build, "--check", "--data-dir", data], log, cwd=tree)
        for source in sorted((tree / "src").rglob("*.js")):
            run_command([config.node, "--check", source], log, cwd=tree, timeout=25)

        stage("测试", revision)
        env = {**os.environ, "LAB_QA_NODE": str(config.node), "LAB_QA_VERSION_SEPARATE": "1"}
        catalog = tree / "src/navigation_catalog.json"
        has_pa = (tree / "src/performance_analysis_core.js").is_file() or (
            catalog.is_file() and "performanceAnalysis" in catalog.read_text(encoding="utf-8")
        )
        run_version_checks(config.qa_python, tree, env, log)
        if has_pa:
            for script in ("test_pa_algorithm.js", "test_pa_contracts.js"):
                run_command([config.node, tree / "qa" / script], log, cwd=tree)
        for script in ("test_shared_store.py", "test_baseline_governance.py", "test_release_recovery.py"):
            unit = tree / "qa" / script
            if unit.is_file() or script == "test_shared_store.py":
                run_command([config.qa_python, "-X", "utf8", "-u", "-c", BOOTSTRAP, tree, unit],
                            log, cwd=tree, env=env)
        if browser_tests:
            rollback = build_rollback(git, tree, data, log)
            # The embedded interpreter also needs the copied stdlib zip and
            # extension modules before it can even start the Playwright driver.
            # Wait only for file access, never retry a failed test.
            if os.name == "nt" and interpreter != config.qa_python:
                runtime = interpreter.parent
                wait_for_staged_files((p for p in runtime.rglob("*") if p.is_file()), log, timeout=60)
            env = {**env, "PLAYWRIGHT_CHROMIUM_EXECUTABLE": str(config.browser),
                   "LAB_QA_CADDY": str(config.install / "runtime" / "caddy.exe"),
                   "PYTHONPATH": str(tree)}
            team = (tree / "team_gateway.py").is_file()
            if team:
                env["LAB_QA_TEAM_SEPARATE"] = "1"
            if rollback is not None:
                test_rollback(interpreter, tree, rollback, env, log)
            for script in ("test_shared_web.py", "test_nav_first_render.py", "test_workload_catalog.py", "test_prefix_ratio.py",
                           "test_draft_conf.py",
                           "test_report_aliases.py", "test_list_filters.py",
                           "test_baseline_query_fields.py", "test_report_charts.py", "test_token_filters.py",
                           "test_ordinary_compare.py", "test_compare_pa_v122.py",
                           "test_dual_path_compare.py", "test_ai_analysis.py", *SCENE_TESTS, "test_baseline_browser.py"):
                path = tree / "qa" / script
                if path.is_file() or script in ("test_shared_web.py", "test_nav_first_render.py"):
                    # Older consoles run AI as part of query acceptance. This runner gives it a separate timeout.
                    test_env = env
                    if script == "test_baseline_query_fields.py" and (tree / "qa/test_ai_analysis.py").is_file():
                        test_env = {**env, "LAB_QA_AI_SEPARATE": "1"}
                    limit = 300 if script == "test_baseline_browser.py" else 160
                    run_command([interpreter, "-X", "utf8", "-u", "-c", BOOTSTRAP, tree, path],
                                log, cwd=tree, env=test_env, timeout=limit)
            if team:
                run_team_tests(interpreter, tree, env, log)
            test_workload_release(interpreter, tree, env, log)
            if has_pa:
                for script in ("test_pa_projection.py", "test_pa_browser.py"):
                    run_command([interpreter, "-B", "-X", "utf8", "-u", "-c", BOOTSTRAP, tree, tree / "qa" / script],
                                log, cwd=tree, env=env, timeout=180)
        if deploy:
            shell = shutil.which("pwsh")
            if not shell:
                raise ReleaseError("部署需要 PowerShell 7（pwsh）")
            stage("部署与验收", revision)
            command = [shell, "-NoProfile", "-NonInteractive", "-File", TOOLS / "switch_shared.ps1",
                       "-InstallRoot", config.install, "-Candidate", tree, "-Commit", revision,
                       "-Site", config.site, "-EditorPort", config.editor_port, "-AdminPort", config.admin_port]
            if config.public_url:
                command += ["-PublicUrl", config.public_url]
            if config.catalog_port is not None:
                command += ["-CatalogPort", config.catalog_port]
            if rollback is not None:
                command += ["-RollbackCandidate", rollback]
            run_command(command, log, cwd=tree, timeout=None)
