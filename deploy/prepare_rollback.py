"""Prepare an upgrade for a running release console predating -RollbackCandidate."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import sys
from tempfile import TemporaryDirectory

from release_console import GitWorkspace
from release_pipeline import (build_rollback, extract_commit, extract_inputs, run_command,
                              test_rollback, test_workload_release, wait_for_staged_files)


FILES = ("serve_shared.py", "shared_store.py", "requirements-shared.txt", "dist/index.html",
         "dist/admin.html", "deploy/start_shared.ps1", "deploy/Caddyfile", "config_catalog.py",
         "src/config_catalog_seed.json", "baseline_governance.py", "baseline_key.py",
         "dual_path_projection.py", "build-support/nav-shell.json")


def hashes(root):
    files = (*FILES, "super_admin.py") if (root / "super_admin.py").is_file() else FILES
    files = (*files, *(n for n in ("ai_scope.py", "scene_coach.py", "scene_eval.py", "ai_provider.py", "ai_service.py", "team_state.py", "team_gateway.py", "team_work.py", "team_ai.py", "team_login.html") if (root / n).is_file()))
    return {name: hashlib.sha256((root / name).read_bytes()).hexdigest() for name in files}


def prepare(repo, install, data, browser, log):
    git = GitWorkspace(repo)
    revision = git.head()
    parent = install / "private/release-console/rollback"
    parent.mkdir(parents=True, exist_ok=True)
    destination = parent / revision
    if destination.exists():
        raise FileExistsError(destination)
    with TemporaryDirectory() as temp:
        work = Path(temp).resolve()
        tree, archive = work / "tree", work / "candidate.zip"
        git.execute("archive", "--format=zip", f"--output={archive}", revision, log=log)
        extract_commit(archive, tree)
        wait_for_staged_files((p for p in tree.rglob("*") if p.is_file()), log, timeout=60)
        pin = json.loads((tree / "deploy/rollback_compat.json").read_text(encoding="utf-8"))
        inputs = work / "inputs"
        extract_inputs(data, inputs)
        for flags in ([], ["--check"]):
            run_command([sys.executable, "-B", "-X", "utf8", tree / "build.py", *flags,
                         "--data-dir", inputs], log, cwd=tree)
            wait_for_staged_files([tree / name for name in FILES], log)
        rollback = build_rollback(git, tree, inputs, log)
        env = {**os.environ, "PLAYWRIGHT_CHROMIUM_EXECUTABLE": str(browser)}
        test_rollback(sys.executable, tree, rollback, env, log)
        test_workload_release(sys.executable, tree, env, log)
        result = dict(target=revision, state="passed", candidate=hashes(tree),
                      files=hashes(rollback), **pin)
        with TemporaryDirectory(dir=parent) as stage:
            ready = Path(stage) / "ready"
            app = ready / "app"
            for name in result["files"]:
                (app / name).parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(rollback / name, app / name)
            wait_for_staged_files([app / name for name in result["files"]], log)
            if hashes(app) != result["files"]:
                raise ValueError("回退包复制校验失败")
            (ready / "receipt.json").write_text(json.dumps(result, indent=2), encoding="utf-8")
            ready.rename(destination)
    return destination


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("repo", "install", "data", "browser"):
        parser.add_argument("--" + name, type=Path, required=True)
    args = parser.parse_args()
    print(prepare(args.repo.resolve(), args.install.resolve(), args.data.resolve(),
                  args.browser.resolve(), sys.stdout.buffer))
