"""WSGI page delivery with disposable, role-specific HTML and synthetic principals."""
import json
import os
import unittest
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch

from qa.test_team_work import principal
from serve_shared import make_app
from team_gateway import Gateway


HEAD = "<!doctype html><head><title>合成测试</title></head>".encode()
OPEN = b"<!--lab-shell-->"
TAIL = b"<!--/lab-shell--><main>static</main></body>"


class MemberGateway(Gateway):
    def __init__(self):
        # Start at make_app's post-authentication boundary, without any database.
        self.origin = "https://localhost"
        self.next_cleanup = float("inf")


class PageDelivery(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.dist = Path(temp.name) / "dist"
        self.dist.mkdir()
        self.manifest = self.dist.parent / "build-support/nav-shell.json"
        self.manifest.parent.mkdir()
        (self.dist / "index.html").write_bytes(HEAD + b"<body>" + OPEN + b"unused" + TAIL)
        admin = HEAD + b'<body data-admin-entry="true">' + OPEN + TAIL.replace(b"static", b"admin-only")
        (self.dist / "admin.html").write_bytes(admin)
        self.write_manifest()

    def write_manifest(self):
        pages = {p.name: sha256(p.read_bytes()).hexdigest() for p in self.dist.glob("*.html")}
        shells = {"public": {"overview": "总览", "compare": "对比"}, "guest": {"overview": "访客"},
                  "local": {"overview": "本机"}, "admin": {"published": '<a href="index.html">首页</a>'}}
        self.manifest.write_text(json.dumps(dict(pages=pages, shells=shells)), "utf8")

    def page(self, app, **env):
        replies = []

        def call(method):
            request = dict(PATH_INFO="/", HTTP_HOST="localhost", REQUEST_METHOD=method, **env)
            return app(request, lambda status, headers: replies.append((status, dict(headers))))

        chunks = call("GET")
        self.assertEqual(len(chunks), 3)
        self.assertEqual(call("HEAD"), [])
        self.assertEqual(replies[0], replies[1])
        status, headers = replies[0]
        self.assertEqual(status, "200 OK")
        self.assertEqual(headers["Content-Type"], "text/html; charset=utf-8")
        self.assertEqual(int(headers["Content-Length"]), len(b"".join(chunks)))
        self.assertEqual(headers["Cache-Control"], "no-store")
        self.assertEqual(headers["X-Frame-Options"], "DENY")
        self.assertEqual(headers["X-Content-Type-Options"], "nosniff")
        self.assertEqual(headers["Referrer-Policy"], "same-origin" if "lab.super_admin" in env else "no-referrer")
        return chunks

    def test_members_share_static_bytes_only(self):
        gateway = MemberGateway()
        app = make_app(None, self.dist, gateway=gateway)
        first = None
        for login, other in (("reader-a", "reader-b"), ("reader-b", "reader-a"), ("reader-a", "reader-b")):
            user = principal(login, name=f"<{login}>", csrf="csrf-" + login)
            chunks = self.page(app, QUERY_STRING="view=heatmap",
                               **{"lab.member": user, "lab.authorized": lambda: True})
            prefix = HEAD + b'<body data-scene-summary="true" data-shared-lab="public">' + OPEN
            prefix, shell = gateway.page(user, prefix, "对比")
            body = b"".join(chunks)
            self.assertEqual(body, prefix + shell.encode() + TAIL)
            self.assertIn(f"&lt;{login}&gt;".encode(), body)
            self.assertIn(user["csrf"].encode(), body)
            self.assertNotIn(other.encode(), body)
            if first is None:
                first = chunks
            self.assertIs(chunks[0], first[0])
            self.assertIs(chunks[-1], first[-1])

    def test_member_fragments_keep_identity_and_data_inline(self):
        path = self.dist / "index.html"
        data = b'<script type="application/json" id="dataset">{"private":1}</script>'
        core = b"<script>workbench()</script>"
        scene = b'<template id="scene-template">scenario</template>'
        scene_js = b'<script>scene()</script>'
        math = b'<script>math()</script>'
        parts = dict(core=core, scene=scene + scene_js, math=math)
        keys = {k: sha256(v).hexdigest() for k, v in parts.items()}

        def marked(name, block):
            return b"<!--lab-part:" + name + b"-->" + block + b"<!--/lab-part-->"

        raw = (marked(b"scene", scene) + data + marked(b"core", core)
               + marked(b"scene", scene_js) + marked(b"math", math))
        path.write_bytes(path.read_bytes().replace(b"static", raw))
        self.write_manifest()
        app = make_app(None, self.dist, gateway=MemberGateway())
        user = principal("only-here", csrf="private-token")

        def request(query="", actor=user, valid=True, method="GET"):
            env = {"PATH_INFO": "/index.html", "HTTP_HOST": "localhost", "REQUEST_METHOD": method,
                   "QUERY_STRING": query, "lab.member": actor, "lab.authorized": lambda: valid}
            replies = []
            body = b"".join(app(env, lambda status, headers: replies.append((status, dict(headers)))))
            return *replies[0], body

        for role in ("engineer", "analyst"):
            actor = dict(user, role=role)
            status, headers, body = request("view=scenarioSelection", actor)
            self.assertEqual(status, "200 OK")
            self.assertEqual(headers["Cache-Control"], "no-store")
            self.assertIn(data, body)
            self.assertIn(b"private-token", body)
            for name, value in parts.items():
                self.assertNotIn(value, body)
                self.assertIn(f'data-lab-{name}="{keys[name]}"'.encode(), body)
                query = "asset=" + keys[name]
                status, headers, part = request(query, actor)
                self.assertEqual((status, part), ("200 OK", value))
                self.assertEqual(int(headers["Content-Length"]), len(part))
                self.assertEqual(headers["Content-Type"], "text/plain; charset=utf-8")
                self.assertIn("private", headers["Cache-Control"])
                self.assertIn("immutable", headers["Cache-Control"])
                self.assertEqual(headers["Cross-Origin-Resource-Policy"], "same-origin")
                self.assertEqual(headers["X-Content-Type-Options"], "nosniff")
                self.assertEqual(request(query, actor, method="HEAD"), (status, headers, b""))
        shared = dict(user, id="shared:lab")
        self.assertIn(raw, request(actor=shared)[2])
        query = "asset=" + keys["core"]
        for response in (request(query, shared), request(query, valid=False), request("asset=unknown"),
                         request(query + "&view=overview"), request(query + "&" + query)):
            self.assertEqual(response[0], "404 Not Found")
            self.assertEqual(response[1]["Cache-Control"], "no-store")
        path.write_bytes(path.read_bytes().replace(core, b'<script>changed()</script>'))
        self.write_manifest()
        app = make_app(None, self.dist, gateway=MemberGateway())
        self.assertEqual(request(query)[0], "404 Not Found")
        for invalid in (marked(b"core", data), marked(b"scene", marked(b"core", core)), b""):
            path.write_bytes(HEAD + b"<body>" + OPEN + TAIL + raw.replace(marked(b"core", core), invalid))
            self.write_manifest()
            with self.assertRaises(ValueError):
                make_app(None, self.dist)

    def test_role_specific_pages(self):
        templates = {}
        public = make_app(None, self.dist, templates=templates)
        regular = self.page(public, HTTP_X_PERFORMANCE_LAB_ACCESS="lab")
        guest = self.page(public, HTTP_X_PERFORMANCE_LAB_ACCESS="guest")
        self.assertIs(regular[-1], guest[-1])
        attrs = b'<body data-scene-summary="true" data-shared-lab="public"'
        self.assertEqual(b"".join(regular), HEAD + attrs + b'>' + OPEN + "总览".encode() + TAIL)
        self.assertEqual(b"".join(guest), HEAD + attrs + b' data-guest="true">' + OPEN + "访客".encode() + TAIL)
        with patch.dict(os.environ, LAB_PA_APPROVED_CAPS=""):
            local = make_app(None, self.dist, publisher=True, templates=templates)
        local_page = self.page(local)
        self.assertIs(local_page[-1], regular[-1])
        expected = HEAD + b'<body data-shared-lab="local">' + OPEN + "本机".encode() + TAIL
        self.assertEqual(b"".join(local_page), expected)
        admin = make_app(None, self.dist, admin=True, remote=True, normal_url="/home?a&b", templates=templates)
        body = b"".join(self.page(admin, **{"lab.super_admin": SimpleNamespace(csrf="admin-token")}))
        attrs = (b'<body data-lab-api="/super-admin/manage" data-lab-csrf="admin-token" '
                 b'data-normal-url="/home?a&amp;b" data-admin-entry="true" data-shared-lab="admin">')
        link = '<a href="/home?a&amp;b">首页</a>'.encode()
        self.assertEqual(body, HEAD + attrs + OPEN + link + TAIL.replace(b"static", b"admin-only"))

    def test_local_approval_does_not_enter_shared_template(self):
        caps = self.dist.parent / "approvals.json"
        caps.write_text(json.dumps([dict(suiteId="S", fingerprint="F", caseId="C",
                                         approval="private-approval", expires="2030", max=1)]), "utf8")
        templates = {}
        with patch.dict(os.environ, LAB_PA_APPROVED_CAPS=str(caps)):
            local = make_app(None, self.dist, publisher=True, templates=templates)
            public = make_app(None, self.dist, templates=templates)
        self.assertIn(b"private-approval", b"".join(self.page(local)))
        self.assertNotIn(b"private-approval", b"".join(self.page(public)))

    def test_new_app_rechecks_digest_and_unique_shell(self):
        make_app(None, self.dist)
        path = self.dist / "index.html"
        path.write_bytes(path.read_bytes() + b"changed")
        with self.assertRaises(ValueError):
            make_app(None, self.dist)
        path.write_bytes(path.read_bytes() + OPEN)
        self.write_manifest()
        with self.assertRaises(ValueError):
            make_app(None, self.dist)


if __name__ == "__main__":
    unittest.main()
