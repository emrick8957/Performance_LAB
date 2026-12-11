"""Run the public workbench and the separate loopback administration entry."""
import argparse
from contextlib import ExitStack, closing
import json
import os
import sys
from pathlib import Path
import sqlite3
from threading import Thread
from urllib.parse import urlsplit

from baseline_governance import BaselineForbidden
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


def make_app(store, dist, admin=False, *, publisher=False, normal_url=None, admin_url=None, ops=None):
    dist = Path(dist)
    mode = "admin" if admin else "local" if publisher else "public"
    marker = f'data-shared-lab="{mode}"'.encode()
    if admin:
        page = (dist / "admin.html").read_bytes().replace(
            b'<body data-admin-entry="true">', b'<body data-admin-entry="true" ' + marker + b'>', 1)
        if normal_url:
            page = page.replace(b'<body ', f'<body data-normal-url="{normal_url}" '.encode(), 1)
        pages = {"/": page, "/admin.html": page}
    else:
        page = (dist / "index.html").read_bytes().replace(b"<body>", b"<body " + marker + b">", 1)
        pages = {"/": page, "/index.html": page}
    if publisher and os.environ.get("LAB_PA_APPROVED_CAPS"):
        # This optional operator-owned file is outside the workspace and only available on loopback.
        with Path(os.environ["LAB_PA_APPROVED_CAPS"]).open(encoding="utf-8-sig") as handle:
            approvals = json.load(handle)
        fields = ("suiteId", "fingerprint", "caseId", "approval", "expires", "max")
        if not isinstance(approvals, list) or any(not isinstance(row, dict) or not all(k in row for k in fields) for row in approvals):
            raise ValueError("Invalid local PA approval list")
        content = json.dumps([{k: row[k] for k in fields} for row in approvals], ensure_ascii=True).replace("<", "\\\\u003c")
        element = b'<script type="application/json" id="pa-approved-caps">' + content.encode() + b'</script>'
        page = page.replace(b"</head>", element + b"</head>", 1)
    guest_page = page.replace(b'<body data-shared-lab="public">', b'<body data-shared-lab="public" data-guest="true">', 1)

    docs = {}
    admin_drawing = None
    if ops is not None:
        pages = {k: v.replace(b'<body ', b'<body data-ops-enabled ', 1) for k, v in pages.items()}
        guest_page = guest_page.replace(b'<body ', b'<body data-ops-enabled ', 1)
        document_roles = {"operations-admin": "admin"} if admin else {
            "analysis": "local" if publisher else "lab", "analysis-guest": "guest"
        }
        for name, role in document_roles.items():
            doc = (dist / (name + '.html')).read_bytes()
            # The HTTP handler selects this document only after resolving the caller's role.
            attrs = f' data-ops-role="{role}"'
            if admin and normal_url:
                from html import escape
                attrs += ' data-normal-url="' + escape(normal_url, quote=True) + '"'
            doc = doc.replace(b'<body>', ('<body' + attrs + '>').encode(), 1)
            if admin:
                from operations.presentation import renderer
                admin_drawing = renderer(ops.engine.rt)
                doc = doc.replace(b'</head>', b'<script src="/ops/report-renderer.js"></script></head>', 1)
            docs[name] = doc

    def redirect(start, target, query):
        suffix = "?" + query if query and all(32 < ord(char) < 127 for char in query) else ""
        start("302 Found", [("Location", target + suffix), ("Cache-Control", "no-store"), ("Content-Length", "0")])
        return []

    def app(env, start):
        method, path = env["REQUEST_METHOD"], env.get("PATH_INFO", "/")
        host = env.get("HTTP_HOST", "")
        if (admin or publisher) and not local_host(host):
            return reply(start, "403 Forbidden", {"error": "管理入口仅限本机"}, method)
        if ops is not None and path.startswith("/api/ops/"):
            from operations.http import dispatch
            return dispatch(ops, mode, env, start, reply)
        if admin_drawing is not None and path == "/ops/report-renderer.js" and method in {"GET", "HEAD"}:
            return reply(start, "200 OK", admin_drawing, method, "text/javascript; charset=utf-8")
        if ops is not None and path in ("/ops/analysis", "/ops/admin"):
            from operations.http import request
            from operations.store import Problem
            if admin != (path == "/ops/admin"):
                return reply(start, "404 Not Found", {"error": "地址不可用"}, method)
            if method not in {"GET", "HEAD"}:
                return reply(start, "405 Method Not Allowed", {"error": "方法无效"}, method)
            try:
                role = request(ops, mode, {**env, "PATH_INFO": "/api/ops/session"})["role"]
            except Problem:
                return reply(start, "403 Forbidden", {"error": "需要网关身份"}, method)
            name = "operations-admin" if admin else "analysis-guest" if role == "guest" else "analysis"
            return reply(start, "200 OK", docs[name], method, "text/html; charset=utf-8")
        guest = mode == "public" and env.get("HTTP_X_PERFORMANCE_LAB_ACCESS") == "guest"
        if guest and (method not in {"GET", "HEAD"} or path not in {"/", "/index.html", "/api/workspace"}):
            return reply(start, "403 Forbidden", {"error": "游客账号仅可浏览"}, method)
        if method in {"GET", "HEAD"} and path in pages:
            return reply(start, "200 OK", guest_page if guest else pages[path], method, "text/html; charset=utf-8")
        if method in {"GET", "HEAD"}:
            if admin and path == "/index.html" and normal_url:
                return redirect(start, normal_url, env.get("QUERY_STRING", ""))
            if publisher and path == "/admin.html" and admin_url:
                return redirect(start, admin_url, env.get("QUERY_STRING", ""))
        if method in {"GET", "HEAD"} and path == "/healthz":
            return reply(start, "200 OK", {"status": "ok", "service": "Performance LAB shared"}, method)
        if path == "/api/config-catalog" and not admin:
            return reply(start, "403 Forbidden", {"error": "配置管理仅限管理员入口"}, method)
        if path == "/api/baselines" and not (admin or publisher):
            return reply(start, "403 Forbidden", {"error": "基线操作仅限本机授权入口"}, method)
        if path not in {"/api/workspace", "/api/config-catalog", "/api/baselines"}:
            return reply(start, "404 Not Found", {"error": "地址不存在"}, method)
        try:
            if path == "/api/workspace" and method in {"GET", "HEAD"}:
                return reply(start, "200 OK", store.get(admin, publisher=publisher, comparison=method == "GET"), method)
            if method != ("PUT" if path == "/api/workspace" else "POST"):
                return reply(start, "405 Method Not Allowed", {"error": "该接口不支持此请求方法"}, method)
            origin = env.get("HTTP_ORIGIN")
            if ((origin and urlsplit(origin).netloc.lower() != host.lower())
                    or env.get("HTTP_SEC_FETCH_SITE") == "cross-site"):
                raise ForbiddenChange("拒绝跨站写入")
            request = body_json(env)
            if path == "/api/config-catalog":
                saved = store.change_catalog(request.get("revision"), request)
            elif path == "/api/baselines":
                saved = store.baseline(request, admin=admin, publisher=publisher)
            else:
                restore = request.get("restore", False)
                if type(restore) is not bool:
                    raise InvalidWorkspace("恢复标志无效")
                saved = store.save(request.get("revision"), request.get("workspace"), admin,
                                   publisher=publisher, restore=restore, bindings=request.get("bindings"))
            return reply(start, "200 OK", saved, method)
        except WorkspaceConflict as error:
            return reply(start, "409 Conflict", {"error": str(error)}, method)
        except (ForbiddenChange, BaselineForbidden) as error:
            return reply(start, "403 Forbidden", {"error": str(error)}, method)
        except (InvalidWorkspace, ValueError, RecursionError) as error:
            return reply(start, "400 Bad Request", {"error": str(error)}, method)
        except sqlite3.OperationalError:
            return reply(start, "503 Service Unavailable", {"error": "共享库繁忙，请稍后重试"}, method)

    return app


def serve(store, dist, editor_port, admin_port, catalog_port, ops=None):
    from waitress import create_server

    normal_url = f"http://127.0.0.1:{admin_port}/index.html"
    admin_url = f"http://127.0.0.1:{catalog_port}/admin.html"
    with ExitStack() as listeners:
        def listener(app, port, threads):
            server = create_server(app, host="127.0.0.1", port=port,
                                   max_request_body_size=64*1024**2 if ops and port==catalog_port else MAX_BODY, threads=threads)
            listeners.callback(server.close)
            return server

        editor = listener(make_app(store, dist, ops=ops), editor_port, 4)
        publisher = listener(make_app(store, dist, publisher=True, admin_url=admin_url, ops=ops), admin_port, 2)
        admin = listener(make_app(store, dist, admin=True, normal_url=normal_url, ops=ops), catalog_port, 2)
        for name, server in (("publisher", publisher), ("admin", admin)):
            Thread(target=server.run, name=f"lab-local-{name}", daemon=True).start()
        print(f"Workbench upstream http://127.0.0.1:{editor_port}/", flush=True)
        print(f"Local workbench {normal_url}", flush=True)
        print(f"Local administration {admin_url}", flush=True)
        editor.run()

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
    run.add_argument("--admin-port", type=int, default=8767, help="Existing local workbench port")
    run.add_argument("--catalog-port", type=int, default=8768, help="Dedicated loopback administration port")
    run.add_argument("--ops-root", type=Path, help="Explicit private OPS data directory")
    run.add_argument("--ops-package", type=Path, help="Verified private v0.7.3 source package")
    run.add_argument("--ops-python", type=Path, default=Path(sys.executable))
    run.add_argument("--ops-node", type=Path)
    run.add_argument("--ops-browser", type=Path)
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
            ports = (args.editor_port, args.admin_port, args.catalog_port)
            if len(set(ports)) != 3 or any(not 1 <= port <= 65535 for port in ports):
                parser.error("The shared editor, local workbench and administrator require separate valid ports.")
            ops = None
            if args.ops_root:
                from operations.engine import Engine
                from operations.service import Service
                from operations.store import Store, Problem
                if not all((args.ops_package,args.ops_node,args.ops_browser)):
                    parser.error("OPS 服务需要显式指定私有引擎、Node 和浏览器")
                if args.ops_root.resolve().is_relative_to(ROOT) or args.ops_root.resolve().is_relative_to(args.dist.resolve()):
                    parser.error("OPS 数据库和对象必须位于工程和站点之外")
                if (args.ops_root/"ops.sqlite").resolve()==args.db.resolve():
                    parser.error("两库必须分离")
                try:
                    archive = Store(args.ops_root)
                    engine = Engine(archive,args.ops_package,args.ops_python,args.ops_node,args.ops_browser)
                    ops = Service(archive,engine,os.environ.get("OPS_GATEWAY_TOKEN",""),os.environ.get("OPS_WRITE_TOKEN",""))
                except Problem as error:
                    parser.error(str(error))
            serve(store, args.dist, *ports, ops=ops)
    except (OSError, ValueError, WorkspaceConflict, sqlite3.Error) as error:
        parser.exit(1, f"{error}\n")


if __name__ == "__main__":
    main()
