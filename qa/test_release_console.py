"""Isolated Git and HTTP regression tests for the local release console."""
from contextlib import contextmanager
from io import BytesIO
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from threading import Event, Thread
import time
import unittest
from unittest.mock import Mock, patch
from urllib.error import HTTPError
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "deploy"))
from release_console import ConsoleServer, GitWorkspace, PipelineConfig, ReleaseError, ReleaseJobs, install_lock


def git(cwd, *args):
    result = subprocess.run(["git", "-C", str(cwd), *args], capture_output=True,
                            text=True, encoding="utf-8", errors="replace")
    if result.returncode:
        raise RuntimeError(result.stderr)
    return result.stdout.strip()


def init_repo(directory, origin):
    directory.mkdir()
    git(directory, "init", "--initial-branch=main")
    git(directory, "config", "user.name", "QA Release Console")
    git(directory, "config", "user.email", "qa-local@example.invalid")
    (directory / "README.md").write_text("QA-only Git fixture\n", encoding="utf-8")
    git(directory, "add", "README.md")
    git(directory, "commit", "-m", "fixture")
    git(directory, "remote", "add", "origin", str(origin))
    git(directory, "push", "-u", "origin", "main")


@contextmanager
def console(jobs):
    server = ConsoleServer(0, jobs)
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield server, f"http://127.0.0.1:{server.server_port}"
    finally:
        server.shutdown()
        server.server_close()
        thread.join(5)
        if jobs.worker:
            jobs.worker.join(5)


def request(address, path, body=None, headers=None):
    base = {"Content-Type": "application/json", **(headers or {})}
    data = None if body is None else json.dumps(body).encode()
    try:
        with urlopen(Request(address + path, data=data, headers=base), timeout=8) as response:
            return response.status, response.read()
    except HTTPError as error:
        with error:
            return error.code, error.read()


def completed(jobs, jobid):
    for _ in range(240):
        job = jobs.get(jobid)
        if job["state"] != "running":
            if jobs.worker:
                jobs.worker.join(5)
            return job
        time.sleep(0.025)
    raise AssertionError("Operation stayed busy")


class StagingTests(unittest.TestCase):
    def test_only_retry_transient_access_errors(self):
        from release_pipeline import wait_for_staged_files
        path = Mock()
        log = BytesIO()
        path.open.side_effect = [PermissionError(), BytesIO()]
        with patch("release_pipeline.time.sleep") as sleep:
            wait_for_staged_files([path], log)
            sleep.assert_called_once()
        path.open.side_effect = PermissionError()
        with self.assertRaises(PermissionError):
            wait_for_staged_files([path], log, timeout=0)
        path.open.side_effect = FileNotFoundError()
        with self.assertRaises(FileNotFoundError):
            wait_for_staged_files([path], log)


class ConsoleTests(unittest.TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.area = Path(self.temp.name)
        self.origin = self.area / "origin.git"
        self.origin.mkdir()
        git(self.origin, "init", "--bare", "--initial-branch=main")
        self.repo = self.area / "source"
        init_repo(self.repo, self.origin)
        self.workspace = GitWorkspace(self.repo)
        self.before = self.workspace.head()
        config = PipelineConfig(self.area, None, Path(sys.executable), None, None, None,
                                "http://:8080", 8766, 8767)
        self.jobs = ReleaseJobs(self.workspace, config)
        self.addCleanup(self.join_worker)

    def join_worker(self):
        if self.jobs.worker:
            self.jobs.worker.join(10)

    def operate(self, action, expected="passed", **payload):
        job = completed(self.jobs, self.jobs.start({"action": action, **payload}))
        self.assertEqual(job["state"], expected, job["output"])
        return job

    def test_selective_stage_unstage_commit_and_push(self):
        keep = self.repo / "另一份.txt"
        edit = self.repo / "待提交 文件.txt"
        keep.write_text("other work", encoding="utf-8")
        edit.write_text("exact work", encoding="utf-8")
        self.operate("stage", paths=[edit.name])
        self.assertEqual([item["path"] for item in self.workspace.changes()[0]], [edit.name])
        self.operate("unstage", paths=[edit.name])
        self.assertEqual(edit.read_text(encoding="utf-8"), "exact work")
        self.operate("stage", paths=[edit.name])
        self.operate("commit", message="QA 仅提交选中文件")
        target = self.workspace.head()
        pushed = self.operate("push", revision=target)
        self.assertEqual(git(self.origin, "rev-parse", "main"), target)
        self.assertIn(keep.name, [item["path"] for item in self.workspace.changes()[1]])
        self.assertIn("远端 main " + target, pushed["output"])

    def test_unsafe_path_and_private_input_rejected(self):
        (self.repo / "workspace.sqlite").write_bytes(b"QA-only, never staged")
        (self.repo / "normal.txt").write_text("source", encoding="utf-8")
        self.operate("stage", expected="failed", paths=[":(glob)*"])
        self.operate("stage", expected="failed", paths=["workspace.sqlite"])
        self.assertEqual(self.workspace.changes()[0], [])
        self.assertEqual(self.workspace.head(), self.before)

    def test_private_commits_cannot_be_pushed_even_if_later_removed(self):
        asset = self.repo / "test.sqlite"
        asset.write_bytes(b"QA-only")
        git(self.repo, "add", asset.name)
        git(self.repo, "commit", "-m", "temporary private fixture")
        git(self.repo, "rm", asset.name)
        git(self.repo, "commit", "-m", "remove private fixture")
        result = self.operate("push", expected="failed", revision=self.workspace.head())
        self.assertIn("私有", result["detail"])
        self.assertEqual(git(self.origin, "rev-parse", "main"), self.before)

    def test_private_asset_added_in_merge_cannot_be_pushed(self):
        git(self.repo, "switch", "-c", "topic")
        git(self.repo, "commit", "--allow-empty", "-m", "topic change")
        git(self.repo, "switch", "main")
        git(self.repo, "merge", "--no-ff", "--no-commit", "topic")
        asset = self.repo / "test.sqlite"
        asset.write_bytes(b"QA-only")
        git(self.repo, "add", asset.name)
        git(self.repo, "commit", "-m", "merge with an additional private file")
        result = self.operate("push", expected="failed", revision=self.workspace.head())
        self.assertIn("私有", result["detail"])
        self.assertEqual(git(self.origin, "rev-parse", "main"), self.before)

    def test_fast_forward_and_divergence(self):
        second = self.area / "second"
        git(self.area, "clone", str(self.origin), str(second))
        git(second, "config", "user.name", "QA second")
        git(second, "config", "user.email", "qa-second@example.invalid")

        def remote_advance(path):
            (second / path).write_text("remote changes", encoding="utf-8")
            git(second, "add", path)
            git(second, "commit", "-m", path)
            git(second, "push", "origin", "main")
            return git(second, "rev-parse", "HEAD")

        self.assertNotEqual(remote_advance("new.txt"), self.before)
        self.operate("pull")
        self.assertTrue((self.repo / "new.txt").is_file())
        (self.repo / "local.txt").write_text("local changes", encoding="utf-8")
        git(self.repo, "add", "local.txt")
        git(self.repo, "commit", "-m", "local branch")
        local = self.workspace.head()
        remote = remote_advance("unmerged.txt")
        self.operate("pull", expected="failed")
        self.operate("push", expected="failed", revision=local)
        self.assertEqual(self.workspace.head(), local)
        self.assertEqual(git(self.origin, "rev-parse", "main"), remote)
        self.assertEqual((self.repo / "local.txt").read_text(encoding="utf-8"), "local changes")

    def test_http_origin_token_and_job_refresh(self):
        (self.repo / "normal.txt").write_text("QA-only", encoding="utf-8")
        with console(self.jobs) as (server, address):
            path = "/api/actions"
            payload = {"action": "stage", "paths": ["normal.txt"]}
            headers = {"Origin": address, "X-Release-Token": server.token}
            self.assertEqual(request(address, "/")[0], 200)
            self.assertEqual(request(address, "/api/state", headers={"Host": "example.org"})[0], 403)
            self.assertEqual(request(address, path, payload)[0], 403)
            self.assertEqual(request(address, path, payload, {**headers, "Origin": "http://example.org"})[0], 403)
            self.assertEqual(request(address, path, {"action": "arbitrary"}, headers)[0], 400)
            status, raw = request(address, path, payload, headers)
            self.assertEqual(status, 202)
            job = completed(self.jobs, json.loads(raw)["id"])
            state = json.loads(request(address, "/api/state")[1])
            self.assertEqual(state["history"][0]["id"], job["id"])
            self.assertEqual(state["git"]["staged"][0]["path"], "normal.txt")
            self.assertEqual(request(address, "/api/jobs/" + job["id"])[0], 200)

    def test_single_job_and_commit_binding(self):
        hold = Event()
        entered = Event()
        recording = []

        def blocked_pipeline(config, git_workspace, revision, profile, deploy, log, stage):
            recording.append(revision)
            entered.set()
            if not hold.wait(5):
                raise TimeoutError("QA release event")

        with patch("release_console.run_pipeline", side_effect=blocked_pipeline):
            jobid = self.jobs.start({"action": "verify", "revision": self.before})
            try:
                self.assertTrue(entered.wait(4))
                with self.assertRaises(BlockingIOError):
                    self.jobs.start({"action": "fetch"})
            finally:
                hold.set()
            self.assertEqual(completed(self.jobs, jobid)["state"], "passed")
        self.assertEqual(recording, [self.before])
        self.operate("verify", expected="failed", revision="0" * 40)

    def test_single_console_lock(self):
        with install_lock(self.jobs.directory):
            with self.assertRaises(ReleaseError):
                with install_lock(self.jobs.directory):
                    self.fail("Unexpected second lock")
        with install_lock(self.jobs.directory):
            pass


if __name__ == "__main__":
    unittest.main()
