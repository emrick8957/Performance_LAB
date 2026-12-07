"""Run the public workbench and the separate loopback administration entry."""
import argparse
from contextlib import closing
import json
from pathlib import Path
import sqlite3
from threading import Thread
from urllib.parse import urlsplit

from shared_store import (ForbiddenChange, InvalidWorkspace, WorkspaceConflict,
                          WorkspaceStore, json_text)

ROOT = Path(__file__).resolve().parent
MAX_BODY = 32 * 1024 * 1024


def reply(start, status, payload, method="GET", content_type="application/json; charset=utf-8"):
    body = payload if isinstance(payload, bytes) else json_text(payload).encode("utf-8")
    start(status, [("Content-Type", content_type), ("Content-Length", str(len(body))),
                   ("Cache-Control", "no-store"), ("X-Content-Type-Options", "nosniff"),
                   ("X-Frame-Options", "DENY"), ("Referrer-Policy", "no-referrer")])
    return [body] if method != "HEAD" else []


def local_host(host):
    return urlsplit("//" + host).hostname in {"127.0.0.1", "localhost", "::1"}


def body_json(env):
    if env.get("CONTENT_TYPE", "").partition(";")[0].strip().lower() != "application/json":
        raise InvalidWorkspace("提交需要 application/json")
    try:
        length = int(env.get("CONTENT_LENGTH", "0"))
    except ValueError as error:
        raise InvalidWorkspace("请求长度无效") from error
    if not 0 < length <= MAX_BODY:
        raise InvalidWorkspace("请求体空白或超过 32 MiB")
    raw = env["wsgi.input"].read(length)
    try:
        value = json.loads(raw)
        if not isinstance(value, dict):
            raise ValueError("Expected a JSON object")
        return value
    except (ValueError, RecursionError) as error:
        raise InvalidWorkspace("请求 JSON 无效") from error


def make_app(store, dist, admin=False):
    dist = Path(dist)
    index = (dist / "index.html").read_bytes()
    marker = b'data-shared-lab="local"' if admin else b'data-shared-lab="public"'
    index = index.replace(b"<body>", b"<body " + marker + b">", 1)
    pages = {"/index.html": index}
    if admin:
        admin_page = (dist / "admin.html").read_bytes()
        admin_page = admin_page.replace(b'<body data-admin-entry="true">',
                                        b'<body data-admin-entry="true" data-shared-lab="local">', 1)
        pages["/"] = pages["/admin.html"] = admin_page
    else:
        pages["/"] = index

    def app(env, start):
        method, path = env["REQUEST_METHOD"], env.get("PATH_INFO", "/")
        host = env.get("HTTP_HOST", "")
        if admin and not local_host(host):
            return reply(start, "403 Forbidden", {"error": "管理入口仅限本机"}, method)
        if method in {"GET", "HEAD"} and path in pages:
            return reply(start, "200 OK", pages[path], method, "text/html; charset=utf-8")
        if method in {"GET", "HEAD"} and path == "/healthz":
            return reply(start, "200 OK", {"status": "ok", "service": "Performance LAB shared"}, method)
        if path != "/api/workspace":
            return reply(start, "404 Not Found", {"error": "地址不存在"}, method)
        try:
            if method in {"GET", "HEAD"}:
                return reply(start, "200 OK", store.get(admin), method)
            if method != "PUT":
                return reply(start, "405 Method Not Allowed", {"error": "仅支持 GET 与 PUT"}, method)
            origin = env.get("HTTP_ORIGIN")
            if ((origin and urlsplit(origin).netloc.lower() != host.lower())
                    or env.get("HTTP_SEC_FETCH_SITE") == "cross-site"):
                raise ForbiddenChange("拒绝跨站写入")
            request = body_json(env)
            saved = store.save(request.get("revision"), request.get("workspace"), admin)
            return reply(start, "200 OK", saved, method)
        except WorkspaceConflict as error:
            return reply(start, "409 Conflict", {"error": str(error)}, method)
        except ForbiddenChange as error:
            return reply(start, "403 Forbidden", {"error": str(error)}, method)
        except (InvalidWorkspace, ValueError, RecursionError) as error:
            return reply(start, "400 Bad Request", {"error": str(error)}, method)
        except sqlite3.OperationalError:
            return reply(start, "503 Service Unavailable", {"error": "共享库繁忙，请稍后重试"}, method)

    return app


def serve(store, dist, editor_port, admin_port):
    from waitress import create_server

    editor = create_server(make_app(store, dist), host="127.0.0.1", port=editor_port,
                           max_request_body_size=MAX_BODY, threads=4)
    try:
        admin = create_server(make_app(store, dist, admin=True), host="127.0.0.1", port=admin_port,
                              max_request_body_size=MAX_BODY, threads=2)
    except BaseException:
        editor.close()
        raise
    background = Thread(target=admin.run, name="lab-local-admin", daemon=True)
    background.start()
    print(f"Workbench upstream http://127.0.0.1:{editor_port}/", flush=True)
    print(f"Local administration http://127.0.0.1:{admin_port}/admin.html", flush=True)
    try:
        editor.run()
    finally:
        editor.close()
        admin.close()


def print_summary(store):
    current = store.get(admin=True)
    state = current["workspace"]
    with closing(store.connect()) as connection:
        integrity = connection.execute("PRAGMA integrity_check").fetchone()[0]
        orphan_count = len(connection.execute("PRAGMA foreign_key_check").fetchall())
    print(json_text({"revision": current["revision"], "integrity": integrity, "orphans": orphan_count,
                     **{key: len(state.get(key, [])) for key in ("suites", "results", "imports", "trash", "audit")},
                     "published": sum(1 for item in state["results"] if item.get("published"))}))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", type=Path, required=True, help="SQLite file outside the site's assets")
    commands = parser.add_subparsers(dest="command", required=True)
    seed = commands.add_parser("seed", help="Import a schema 6 workspace into a new database")
    seed.add_argument("workspace", type=Path)
    backup = commands.add_parser("backup", help="Create and verify a consistent SQLite copy")
    backup.add_argument("destination", type=Path)
    commands.add_parser("status", help="Check database integrity and record counts")
    run = commands.add_parser("serve", help="Start the loopback workbench and admin listeners")
    run.add_argument("--dist", type=Path, default=ROOT / "dist")
    run.add_argument("--editor-port", type=int, default=8766)
    run.add_argument("--admin-port", type=int, default=8767)
    args = parser.parse_args()
    try:
        store = WorkspaceStore(args.db)
        if args.command == "seed":
            data = json.loads(args.workspace.read_text(encoding="utf-8-sig"))
            store.save(0, data, admin=True, seed=True)
            print_summary(store)
        elif args.command == "backup":
            store.backup(args.destination)
            print(args.destination)
        elif args.command == "status":
            print_summary(store)
        else:
            if args.editor_port == args.admin_port:
                parser.error("The workbench and admin require separate ports.")
            serve(store, args.dist, args.editor_port, args.admin_port)
    except (OSError, ValueError, WorkspaceConflict, sqlite3.Error) as error:
        parser.exit(1, f"{error}\n")


if __name__ == "__main__":
    main()