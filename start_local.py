#!/usr/bin/env python3
"""Restart the localhost-only Performance LAB service without changing its origin.
No external Python dependencies. Never kill an unrelated listener by default.
"""
from __future__ import annotations

import argparse
import hashlib
import http.client
import json
import os
from pathlib import Path
import re
import shutil
import signal
import socket
import subprocess
import sys
import time
import webbrowser
from dataclasses import dataclass
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parent
APP_VERSION = "V1.1.17-compat"
LAUNCHER_VERSION = "V1.0.9"
HOST = "127.0.0.1"
HEALTH_PATH = "/__performance_lab_health"


class StartError(RuntimeError):
    pass


@dataclass(frozen=True)
class Listener:
    endpoint: str
    pid: int | None


def endpoint_port(endpoint: str) -> int | None:
    try:
        return int(endpoint.rsplit(":", 1)[1])
    except (ValueError, IndexError):
        return None


def relevant(endpoint: str, port: int) -> bool:
    # IPv4 loopback, wildcard and potentially overlapping IPv6 listeners.
    addr = endpoint.rsplit(":", 1)[0].strip("[]").split("%", 1)[0].lower()
    return endpoint_port(endpoint) == port and addr in {
        "127.0.0.1", "0.0.0.0", "*", "::", "::1", "::ffff:127.0.0.1", "::ffff:0.0.0.0"
    }


def parse_windows_netstat(text: str, port: int) -> set[Listener]:
    found = set()
    for line in text.splitlines():
        cols = line.split()
        if len(cols) < 5 or cols[0].upper() != "TCP" or not relevant(cols[1], port):
            continue
        # The remote endpoint of a TCP listening socket is unspecified:0.
        # This also handles localized Windows LISTENING state labels.
        remote = cols[2].rsplit(":", 1)
        zero_peer = len(remote) == 2 and remote[0].strip("[]") in {"0.0.0.0", "::", "*"} and remote[1] == "0"
        if cols[-2].upper() != "LISTENING" and not zero_peer:
            continue
        pid = int(cols[-1]) if cols[-1].isdigit() else None
        found.add(Listener(cols[1], pid))
    return found


def parse_ss(text: str, port: int) -> set[Listener]:
    found = set()
    for line in text.splitlines():
        cols = line.split()
        if len(cols) < 5 or cols[0] != "LISTEN" or not relevant(cols[3], port):
            continue
        pids = re.findall(r"\bpid=(\d+)\b", line)
        found.update(Listener(cols[3], int(pid)) for pid in pids)
        if not pids:
            found.add(Listener(cols[3], None))
    return found


def parse_lsof(text: str, port: int) -> set[Listener]:
    found = set()
    pid = None
    for line in text.splitlines():
        if line.startswith("p"):
            pid = int(line[1:]) if line[1:].isdigit() else None
        elif line.startswith("n") and relevant(line[1:], port):
            found.add(Listener(line[1:], pid))
    return found


def command(args: list[str], *, allow_empty=False, timeout=8) -> str:
    try:
        p = subprocess.run(args, capture_output=True, text=True, errors="replace", timeout=timeout)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise StartError(f"无法执行端口/进程检查：{args[0]} ({exc})") from exc
    if p.returncode != 0 and not (allow_empty and p.returncode == 1 and not p.stdout.strip() and not p.stderr.strip()):
        raise StartError(f"{args[0]} 检查失败（exit={p.returncode}）：{p.stderr.strip() or p.stdout.strip()}")
    return p.stdout


def listeners(port: int) -> set[Listener]:
    if os.name == "nt":
        return parse_windows_netstat(command(["netstat", "-ano"]), port)
    if shutil.which("ss"):
        return parse_ss(command(["ss", "-H", "-ltnp", f"sport = :{port}"]), port)
    if shutil.which("lsof"):
        return parse_lsof(command(["lsof", "-nP", "-a", f"-iTCP:{port}", "-sTCP:LISTEN", "-Fpn"], allow_empty=True), port)
    # No lookup tool: a free port can still be bound safely; never guess a PID.
    try:
        with socket.create_connection((HOST, port), timeout=0.5):
            return {Listener(f"{HOST}:{port}", None)}
    except OSError:
        return set()


def process_command(pid: int) -> str:
    try:
        if os.name == "nt":
            ps = shutil.which("powershell.exe") or shutil.which("pwsh")
            if not ps:
                return ""
            return command([ps, "-NoProfile", "-NonInteractive", "-Command", f"(Get-CimInstance Win32_Process -Filter 'ProcessId = {pid}').CommandLine"], timeout=10).strip()
        return command(["ps", "-p", str(pid), "-o", "command="], allow_empty=True).strip()
    except StartError:
        return ""


def page_is_lab(data: bytes) -> bool:
    return bool(re.search(rb"<title>Performance LAB[^<]{0,400}</title>", data, re.I)) and b'data-view="design"' in data


def probe(port: int, path: str, limit: int) -> bytes:
    conn = http.client.HTTPConnection(HOST, port, timeout=1.5)
    try:
        conn.request("GET", path, headers={"Cache-Control": "no-cache", "Connection": "close"})
        response = conn.getresponse()
        return response.read(limit) if response.status == 200 else b""
    except (OSError, http.client.HTTPException):
        return b""
    finally:
        conn.close()


def local_lab_script(pid: int) -> bool:
    """Recognize a legacy launcher even if its HTTP service no longer responds.
    Linux /proc gives exact argv/cwd. On other OSes rely on HTTP + command line.
    """
    if not sys.platform.startswith("linux"):
        return False
    try:
        proc = Path(f"/proc/{pid}")
        argv = [os.fsdecode(x) for x in (proc / "cmdline").read_bytes().split(b"\0") if x]
        cwd = (proc / "cwd").resolve(strict=True)
        for arg in argv[1:]:
            p = Path(arg)
            if p.name == "start_local.py":
                script = (cwd / p).resolve() if not p.is_absolute() else p.resolve()
                with (script.parent / "dist/index.html").open("rb") as f:
                    return script.is_file() and page_is_lab(f.read(131072))
    except (OSError, ValueError):
        pass
    return False


def known_lab_pid(pid: int, port: int, owners: set[Listener], cmd: str) -> bool:
    if local_lab_script(pid):
        return True
    # A loopback response can identify a process only when its PID is unique.
    if {item.pid for item in owners} != {pid}:
        return False
    try:
        health = json.loads(probe(port, HEALTH_PATH, 4096))
        if health.get("app") == "Performance LAB" and health.get("pid") == pid:
            return True
    except (ValueError, AttributeError):
        pass
    # Older releases have no health endpoint, but their actual launch command
    # and the unique app title + design navigation are sufficient evidence.
    return bool(re.search(r'(?:^|[\\/\s\"\'])start_local\.py(?:$|[\s\"\'])', cmd, re.I)) and page_is_lab(probe(port, "/", 131072))


def kill_pid(pid: int, *, force=False) -> None:
    if pid <= 4 or pid == os.getpid():
        raise StartError(f"保护系统/当前进程 PID={pid}，不会停止。")
    try:
        if os.name == "nt":
            # Target the listener only, not a whole process tree.
            command(["taskkill", "/PID", str(pid), "/F"], timeout=10)
        else:
            os.kill(pid, signal.SIGKILL if force else signal.SIGTERM)
    except ProcessLookupError:
        return
    except OSError as exc:
        raise StartError(f"无法停止 PID={pid}：{exc}。请检查权限。") from exc


def release_port(port: int, *, force_port: bool, wait_seconds: float) -> None:
    owners = listeners(port)
    if not owners:
        print(f"端口 {port} 当前无监听进程。", flush=True)
        return
    if any(item.pid is None for item in owners):
        raise StartError(f"端口 {port} 已被占用，但无法取得完整PID。请检查权限并手动停止占用程序；不会猜测或误杀进程。")
    pids = sorted({item.pid for item in owners})
    identities = {pid: process_command(pid) for pid in pids}
    unknown = [pid for pid in pids if not known_lab_pid(pid, port, owners, identities[pid])]
    if unknown and not force_port:
        raise StartError(f"端口 {port} 被非Performance LAB或无法确认身份的进程占用：PID {', '.join(map(str, unknown))}。默认保护其他程序；确认可以停止后运行 start.bat --force-port（或 python start_local.py --force-port）。")
    if any(pid <= 4 or pid == os.getpid() for pid in pids):
        raise StartError("端口涉及受保护进程；不会停止。")
    # Recheck listener ownership before termination to prevent a stale PID
    # snapshot or an intervening service from being stopped accidentally.
    current = listeners(port)
    if current != owners:
        raise StartError("端口监听状态发生变化，请重新启动；未停止任何进程。")
    for pid in pids:
        now = listeners(port)
        if pid not in {item.pid for item in now}:
            continue
        if identities[pid] and process_command(pid) != identities[pid]:
            raise StartError(f"PID={pid} 身份变化，终止交接。")
        print(f"停止端口 {port} 旧进程 PID={pid} ({'显式强制' if pid in unknown else 'Performance LAB'})。", flush=True)
        kill_pid(pid)
    deadline = time.monotonic() + wait_seconds
    escalated = False
    while True:
        current = listeners(port)
        if not current:
            print(f"端口 {port} 已释放。", flush=True)
            return
        if any(item.pid is not None and item.pid not in pids for item in current):
            raise StartError("等待释放期间出现新的端口占用进程，停止交接；请重新启动。")
        # A terminating process can briefly leave a listener with no PID.
        # Wait for disappearance, never kill a PID-less socket.
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise StartError(f"等待 {port} 端口释放超时，未启动浏览器。")
        if os.name != "nt" and not escalated and remaining < wait_seconds / 2:
            for pid in sorted({item.pid for item in current if item.pid is not None}):
                if identities[pid] and process_command(pid) != identities[pid]:
                    raise StartError(f"PID={pid} 身份变化，停止交接。")
                print(f"旧进程未退出，强制停止 PID={pid}。", flush=True)
                kill_pid(pid, force=True)
            escalated = True
        time.sleep(0.2)


class LocalServer(ThreadingHTTPServer):
    # Windows SO_REUSEADDR can allow overlapping listeners. Use exclusive
    # binding there; POSIX reuse only permits rebind after old listener closes.
    allow_reuse_address = os.name != "nt"

    def server_bind(self):
        if os.name == "nt" and hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        super().server_bind()


class LocalHandler(SimpleHTTPRequestHandler):
    def end_headers(self):
        self.send_header("Cache-Control", "no-store, no-cache, must-revalidate, max-age=0")
        self.send_header("Pragma", "no-cache")
        self.send_header("Expires", "0")
        super().end_headers()

    def send_head(self):
        # A previously built directory may still contain retired pages.
        if urlsplit(self.path).path not in ("/", "/index.html", "/admin.html"):
            self.send_error(404)
            return None
        # Always serve current static bytes; don't send a 304 for an old build.
        for header in ("If-Modified-Since", "If-None-Match"):
            if header in self.headers:
                del self.headers[header]
        return super().send_head()

    def do_GET(self):
        if urlsplit(self.path).path != HEALTH_PATH:
            return super().do_GET()
        payload = json.dumps({"app": "Performance LAB", "app_version": APP_VERSION, "launcher_version": LAUNCHER_VERSION, "pid": os.getpid(), "port": self.server.server_port, "index_sha256": self.server.index_sha256}).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)


def bind_server(port: int, wait_seconds: float) -> LocalServer:
    deadline = time.monotonic() + wait_seconds
    while True:
        try:
            return LocalServer((HOST, port), partial(LocalHandler, directory=str(ROOT / "dist")))
        except OSError as exc:
            if listeners(port):
                raise StartError(f"端口 {port} 再次被占用，未启动新服务。请重新运行启动脚本。") from exc
            if time.monotonic() >= deadline:
                raise StartError(f"端口 {port} 无法绑定：{exc}。未启动新服务。") from exc
            time.sleep(0.2)


def main() -> int:
    parser = argparse.ArgumentParser(description="Performance LAB 本地服务：先释放旧服务端口，再启动当前工程。")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--no-browser", action="store_true")
    parser.add_argument("--force-port", action="store_true", help="明确授权停止所选端口的非Performance LAB监听进程；可能影响其他程序。")
    parser.add_argument("--wait-seconds", type=float, default=10, help="旧进程退出及端口绑定等待上限（秒，默认10）")
    args = parser.parse_args()
    if not 1 <= args.port <= 65535 or not 1 <= args.wait_seconds <= 60:
        parser.error("port 必须为1～65535，wait-seconds 必须为1～60")
    try:
        index = ROOT / "dist/index.html"
        if not index.is_file():
            raise StartError("缺少 dist/index.html，请先运行 python build.py；未停止旧服务。")
        index_data = index.read_bytes()
        if not page_is_lab(index_data[:131072]):
            raise StartError("dist/index.html 不是有效的 Performance LAB 页面；未停止旧服务。")
        print(f"Performance LAB {APP_VERSION} / 启动机制 {LAUNCHER_VERSION}", flush=True)
        release_port(args.port, force_port=args.force_port, wait_seconds=args.wait_seconds)
        server = bind_server(args.port, args.wait_seconds)
        server.index_sha256 = hashlib.sha256(index_data).hexdigest()
        url = f"http://{HOST}:{args.port}/"
        # New URL query avoids a cached navigation while keeping origin and
        # localStorage exactly the same as previous releases.
        fresh_url = f"{url}?launch={LAUNCHER_VERSION}-{time.time_ns()}"
        print(f"当前服务已启动：{url}\nPID={os.getpid()} | SHA-256={server.index_sha256}\nCtrl+C 结束服务。", flush=True)
        try:
            if not args.no_browser:
                webbrowser.open(fresh_url, new=2)
            server.serve_forever()
        finally:
            server.server_close()
        return 0
    except KeyboardInterrupt:
        return 0
    except (StartError, OSError) as exc:
        print(f"启动失败：{exc}", file=sys.stderr, flush=True)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
