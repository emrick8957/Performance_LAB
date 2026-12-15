"""A loopback Git and release console for a single Performance LAB installation."""
import argparse
from contextlib import contextmanager
from datetime import datetime
import hmac
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import re
import secrets
import shutil
import subprocess
import sys
from threading import Lock, Thread
import time
from uuid import uuid4

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from release_pipeline import PipelineConfig, PROFILES, ReleaseError, log_line, run_command, run_pipeline, validate_public_url

OPERATIONS = {"fetch": "获取远端", "pull": "快进拉取 main", "stage": "加入暂存",
              "unstage": "移出暂存", "commit": "提交", "push": "推送 origin/main",
              "verify": "本地验收", "deploy": "拉取 main 并发布"}
PRIVATE_DIRS = {"dist", "runtime", "private", "private_workspace", "reference", "baselines"}
PRIVATE_SUFFIXES = {".sqlite", ".sqlite3", ".db", ".bak", ".zip"}
GIT_ENV = {**os.environ, "GIT_TERMINAL_PROMPT": "0", "GCM_INTERACTIVE": "Never"}


def private_file(path):
    location = Path(path)
    return (any(part.lower() in PRIVATE_DIRS for part in location.parts)
            or (location.parts and location.parts[0].lower() == "data" and path.lower() != "data/readme.md")
            or location.suffix.lower() in PRIVATE_SUFFIXES
            or location.name.lower().startswith(".env")
            or "口令" in location.name)


class GitWorkspace:
    def __init__(self, root):
        self.root = root.resolve(strict=True)
        self.command = ["git", "-c", f"safe.directory={self.root.as_posix()}",
                        "-c", "http.sslBackend=openssl", "--literal-pathspecs", "-C", str(self.root)]
        actual = Path(self.read("rev-parse", "--show-toplevel").strip()).resolve()
        if actual != self.root:
            raise ReleaseError("--repo 必须指向 Git 工作区根目录")
        origin = self.read("remote", "get-url", "origin").strip()
        gh = shutil.which("gh")
        if gh and origin.startswith("https://github.com/"):
            present = subprocess.run([gh, "auth", "token", "--hostname", "github.com"],
                                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                     timeout=5, env=GIT_ENV).returncode == 0
            if present:
                self.command[1:1] = ["-c", "credential.helper=",
                                     "-c", "credential.https://github.com.helper=!gh auth git-credential"]

    def read(self, *args, allow_missing=False):
        result = subprocess.run([*self.command, *args], env=GIT_ENV, capture_output=True,
                                timeout=6, text=True, encoding="utf-8", errors="replace")
        if result.returncode:
            if allow_missing:
                return ""
            raise ReleaseError(result.stderr.strip() or "无法读取 Git 状态")
        return result.stdout

    def execute(self, *args, log):
        run_command([*self.command, *args], log, cwd=self.root, env=GIT_ENV, timeout=70)

    def changes(self):
        staged, worktree = [], []
        raw = self.read("status", "--porcelain=v1", "-z", "--no-renames", "--untracked-files=all")
        for line in raw.split("\0"):
            if not line:
                continue
            x, y, name = line[0], line[1], line[3:]
            item = {"path": name, "protected": private_file(name)}
            if x not in (" ", "?"):
                staged.append({**item, "status": x})
            if y != " ":
                worktree.append({**item, "status": y})
        return staged, worktree

    def head(self):
        return self.read("rev-parse", "--verify", "HEAD").strip()

    def branch(self):
        return self.read("branch", "--show-current").strip()

    def remote_main(self):
        return self.read("rev-parse", "--verify", "refs/remotes/origin/main", allow_missing=True).strip()

    def require_main(self):
        if self.branch() != "main":
            raise ReleaseError("请在 main 工作区执行此操作")

    def state(self):
        staged, worktree = self.changes()
        remote = self.remote_main()
        ahead, behind = (map(int, self.read("rev-list", "--left-right", "--count",
                                           "HEAD...refs/remotes/origin/main").split()) if remote else (None, None))
        return {"repo": str(self.root), "branch": self.branch(), "head": self.head(), "remote": remote,
                "ahead": ahead, "behind": behind, "staged": staged, "worktree": worktree}

    def action(self, action, payload, log):
        if action == "fetch":
            self.execute("fetch", "origin", "main", log=log)
        elif action == "pull":
            self.require_main()
            self.execute("pull", "--ff-only", "origin", "main", log=log)
        elif action in ("stage", "unstage"):
            self.stage_files(action, payload.get("paths"), log)
        elif action == "commit":
            self.commit(payload.get("message"), log)
        elif action == "push":
            self.push(payload.get("revision"), log)
        else:
            raise ReleaseError("未知 Git 操作")
        log_line(log, "HEAD " + self.head())

    def stage_files(self, action, paths, log):
        if not isinstance(paths, list) or not paths or len(paths) > 1000 or any(not isinstance(p, str) for p in paths):
            raise ReleaseError("请先勾选文件")
        current = self.changes()[1 if action == "stage" else 0]
        allowed = {item["path"] for item in current if action == "unstage" or not item["protected"]}
        if any(path not in allowed for path in paths):
            raise ReleaseError("文件已变化或属于本机私有输入，请刷新列表")
        verb = ("add", "-A") if action == "stage" else ("restore", "--staged")
        self.execute(*verb, "--", *dict.fromkeys(paths), log=log)

    def commit(self, message, log):
        if not isinstance(message, str) or not message.strip() or len(message) > 200 or "\n" in message or "\r" in message:
            raise ReleaseError("请填写 200 字以内的单行提交说明")
        staged, _ = self.changes()
        if not staged or any(item["protected"] for item in staged):
            raise ReleaseError("需要已暂存且允许提交的文件")
        self.execute("commit", "-m", message.strip(), log=log)

    def push(self, revision, log):
        self.require_main()
        self.execute("fetch", "origin", "main", log=log)
        target = self.head()
        if revision != target:
            raise ReleaseError("HEAD 已变化，请刷新后确认推送")
        paths = self.read("log", "--format=", "--name-only", "--no-renames", "--diff-merges=first-parent", "-z",
                          f"refs/remotes/origin/main..{target}").split("\0")
        if any(private_file(path) for path in paths if path):
            raise ReleaseError("待推送提交含本机私有输入")
        self.execute("push", "--porcelain", "origin", f"{target}:refs/heads/main", log=log)
        remote = self.read("ls-remote", "--exit-code", "--heads", "origin", "refs/heads/main").split()
        log_line(log, "远端 main " + remote[0])
        if remote[0] != target:
            raise ReleaseError("远端 main 在推送后发生了变化")


def now():
    return datetime.now().astimezone().isoformat(timespec="seconds")


def write_json(path, value):
    temp = path.with_suffix(".tmp")
    temp.write_text(json.dumps(value, ensure_ascii=False), encoding="utf-8")
    for attempt in range(20):
        try:
            temp.replace(path)
            return
        except PermissionError:
            if attempt == 19:
                raise
            # Windows readers and endpoint protection can briefly hold the destination.
            time.sleep(0.05)


class ReleaseJobs:
    def __init__(self, git, config):
        self.git, self.config = git, config
        self.directory = config.install / "private" / "release-console"
        self.directory.mkdir(parents=True, exist_ok=True)
        self.lock = Lock()
        self.worker = None
        for entry in self.history():
            if entry["state"] == "running":
                entry.update(state="interrupted", ended=now(), detail="发布台已重新启动")
                write_json(self.directory / (entry["id"] + ".json"), entry)

    def history(self):
        result = []
        for path in sorted(self.directory.glob("*.json"), reverse=True)[:20]:
            try:
                with self.lock:
                    item = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            if isinstance(item, dict) and "id" in item and "state" in item:
                result.append(item)
        return result

    def state(self):
        record_path = self.config.install / "private" / "运行状态.json"
        record = json.loads(record_path.read_text(encoding="utf-8-sig")) if record_path.exists() else {}
        return {"git": self.git.state(), "deployment": {"commit": record.get("Commit"), "at": record.get("DeployedAt")},
                "history": self.history(), "busy": bool(self.worker and self.worker.is_alive())}

    def get(self, jobid):
        if not re.fullmatch(r"[0-9]{20}-[0-9a-f]{10}", jobid):
            raise FileNotFoundError(jobid)
        with self.lock:
            state = json.loads((self.directory / (jobid + ".json")).read_text(encoding="utf-8"))
        path = self.directory / (jobid + ".log")
        with path.open("rb") as log:
            size = path.stat().st_size
            log.seek(max(0, size - 60000))
            state["output"] = log.read().decode("utf-8", errors="replace")
        return state

    def start(self, payload):
        action = payload.get("action")
        if not isinstance(action, str) or action not in OPERATIONS:
            raise ReleaseError("未知操作")
        profile = payload.get("profile", "core") if action in ("verify", "deploy") else None
        if action in ("verify", "deploy") and profile not in PROFILES:
            raise ReleaseError("未知验收范围")
        if action == "deploy":
            profile = "e2e"
        with self.lock:
            if self.worker and self.worker.is_alive():
                raise BlockingIOError("已有操作正在运行")
            jobid = datetime.now().strftime("%Y%m%d%H%M%S%f") + "-" + uuid4().hex[:10]
            job = {"id": jobid, "action": action, "title": OPERATIONS[action], "state": "running",
                   "phase": "准备", "started": now(), "revision": "", "profile": profile}
            (self.directory / (jobid + ".log")).touch()
            write_json(self.directory / (jobid + ".json"), job)
            self.worker = Thread(target=self.run, args=(job, payload), name="lab-release-job")
            self.worker.start()
            return jobid

    def run(self, job, payload):
        jobid = job["id"]
        state = self.directory / (jobid + ".json")
        with (self.directory / (jobid + ".log")).open("ab", buffering=0) as log:
            def stage(phase, revision=""):
                job.update(phase=phase, revision=revision or job["revision"])
                with self.lock:
                    write_json(state, job)
                log_line(log, phase + ("  " + revision if revision else ""))

            action = job["action"]
            try:
                stage(job["title"])
                if action in ("verify", "deploy"):
                    if action == "deploy":
                        stage("同步远端 main")
                        self.git.action("pull", {}, log)
                    revision = self.git.head()
                    if action == "deploy" and revision != self.git.remote_main():
                        raise ReleaseError("发布目标需要与已获取的 origin/main 一致")
                    if action == "verify" and payload.get("revision") != revision:
                        raise ReleaseError("HEAD 已变化，请刷新后重试")
                    run_pipeline(self.config, self.git, revision, job["profile"], action == "deploy", log, stage)
                else:
                    self.git.action(action, payload, log)
                    job["revision"] = self.git.head()
                job.update(state="passed", phase="完成", ended=now(), detail="操作成功")
            except Exception as error:
                job.update(state="failed", ended=now(), detail=str(error))
                log_line(log, "失败 " + str(error))
            with self.lock:
                write_json(state, job)


@contextmanager
def install_lock(directory):
    directory.mkdir(parents=True, exist_ok=True)
    with (directory / "console.lock").open("a+b") as lock:
        lock.seek(0, os.SEEK_END)
        if lock.tell() == 0:
            lock.write(b"\0")
            lock.flush()
        lock.seek(0)
        try:
            if os.name == "nt":
                import msvcrt
                msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(lock.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as error:
            raise ReleaseError("该部署目录已有发布台实例") from error
        yield


class ConsoleServer(ThreadingHTTPServer):
    def __init__(self, port, jobs):
        self.jobs = jobs
        self.token = secrets.token_urlsafe(32)
        self.html = (HERE / "release_console.html").read_text(encoding="utf-8").replace("@@TOKEN@@", self.token)
        super().__init__(("127.0.0.1", port), ConsoleHandler)


class ConsoleHandler(BaseHTTPRequestHandler):
    def log_message(self, *_):
        pass

    def respond(self, status, result):
        body = result.encode("utf-8") if isinstance(result, str) else json.dumps(result, ensure_ascii=False).encode("utf-8")
        mime = "text/html" if isinstance(result, str) else "application/json"
        try:
            self.send_response(status)
            self.send_header("Content-Type", mime + "; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("X-Frame-Options", "DENY")
            self.send_header("Referrer-Policy", "no-referrer")
            self.end_headers()
            self.wfile.write(body)
        except ConnectionError:
            pass

    def local_host(self):
        return self.headers.get("Host", "").lower() in (
            f"127.0.0.1:{self.server.server_port}", f"localhost:{self.server.server_port}")

    def do_GET(self):
        if not self.local_host():
            return self.respond(403, {"error": "发布台仅供本机访问"})
        try:
            if self.path == "/":
                return self.respond(200, self.server.html)
            if self.path == "/api/state":
                return self.respond(200, self.server.jobs.state())
            if self.path.startswith("/api/jobs/"):
                return self.respond(200, self.server.jobs.get(self.path.removeprefix("/api/jobs/")))
            return self.respond(404, {"error": "找不到该地址"})
        except FileNotFoundError:
            return self.respond(404, {"error": "找不到任务"})
        except (ReleaseError, ValueError, OSError, subprocess.TimeoutExpired) as error:
            return self.respond(503, {"error": str(error)})

    def do_POST(self):
        if (not self.local_host() or self.headers.get("Origin", "").lower() != "http://" + self.headers["Host"].lower()
                or not hmac.compare_digest(self.headers.get("X-Release-Token", "").encode("utf-8"),
                                           self.server.token.encode("ascii"))):
            return self.respond(403, {"error": "请从本机发布台发起操作"})
        if self.path != "/api/actions":
            return self.respond(404, {"error": "找不到该地址"})
        try:
            size = int(self.headers.get("Content-Length", "0"))
            if not 1 <= size <= 65536 or self.headers.get_content_type() != "application/json":
                raise ReleaseError("无效请求内容")
            payload = json.loads(self.rfile.read(size))
            if not isinstance(payload, dict):
                raise ReleaseError("请求内容需要 JSON 对象")
            return self.respond(202, {"id": self.server.jobs.start(payload)})
        except BlockingIOError as error:
            return self.respond(409, {"error": str(error)})
        except (ReleaseError, ValueError) as error:
            return self.respond(400, {"error": str(error)})


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", type=Path, default=HERE.parent)
    parser.add_argument("--install-root", type=Path)
    parser.add_argument("--data", type=Path)
    parser.add_argument("--qa-python", type=Path, default=Path(sys.executable))
    parser.add_argument("--node", type=Path)
    parser.add_argument("--browser", type=Path, default=os.getenv("PLAYWRIGHT_CHROMIUM_EXECUTABLE"))
    parser.add_argument("--site", default="http://:8080")
    parser.add_argument("--public-url")
    parser.add_argument("--editor-port", type=int, default=8766)
    parser.add_argument("--admin-port", type=int, default=8767)
    parser.add_argument("--port", type=int, default=8788)
    args = parser.parse_args()
    try:
        validate_public_url(args.public_url)
        if len({args.port, args.editor_port, args.admin_port}) != 3:
            raise ReleaseError("发布台、普通工作台和管理员接口需要独立端口")
        git = GitWorkspace(args.repo)
        install = (args.install_root or git.root.parent).resolve(strict=True)
        python = args.qa_python.resolve()
        binary = shutil.which("node")
        playwright_node = python.parent / "playwright" / "driver" / "node.exe"
        node = args.node or (Path(binary) if binary else playwright_node)
        config = PipelineConfig(install, args.data.resolve() if args.data else None, python, node.resolve(),
                                args.browser.resolve() if args.browser else None, args.public_url,
                                args.site, args.editor_port, args.admin_port)
        with install_lock(install / "private" / "release-console"):
            jobs = ReleaseJobs(git, config)
            with ConsoleServer(args.port, jobs) as server:
                print(f"Performance LAB 本机发布台 http://127.0.0.1:{server.server_port}/", flush=True)
                try:
                    server.serve_forever()
                except KeyboardInterrupt:
                    if jobs.worker:
                        jobs.worker.join()
    except (OSError, ValueError, ReleaseError, subprocess.TimeoutExpired) as error:
        parser.exit(1, f"{error}\n")


if __name__ == "__main__":
    main()
