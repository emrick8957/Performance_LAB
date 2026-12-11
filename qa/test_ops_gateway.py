"""Exercise the candidate Caddy policy with disposable accounts and a loopback upstream."""
import argparse
import base64
import json
import os
from pathlib import Path
import secrets
import socket
import ssl
from functools import partial
import subprocess
import sys
from tempfile import TemporaryDirectory
from threading import Thread
import time
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from operations.service import Service
from operations.store import Store
from serve_shared import make_app
from shared_store import WorkspaceStore
from waitress import create_server


def request_check(url, path, status, credentials=None, data=None, extra=None, context=None):
    headers = {"Content-Type":"application/json", **(extra or {})}
    if credentials:
        headers["Authorization"] = "Basic " + base64.b64encode(credentials.encode()).decode()
    req = Request(url + path, data=data, headers=headers)
    try:
        with urlopen(req,timeout=4,context=context) as response:
            assert response.status == status, (path,response.status,status)
            return json.load(response)
    except HTTPError as exc:
        assert exc.code == status, (path,exc.code,status)


def run(caddy,openssl=None):
    with TemporaryDirectory() as work:
        root=Path(work)
        ops=Store(root/"ops")
        gateway_token=secrets.token_urlsafe(36)
        service=Service(ops,None,gateway_token,secrets.token_urlsafe(36))
        app=make_app(WorkspaceStore(root/"lab.sqlite"),ROOT/"dist",ops=service)
        upstream=create_server(app,host="127.0.0.1",port=0)
        thread=Thread(target=upstream.run,daemon=True)
        thread.start()
        passwords={name:secrets.token_urlsafe(24) for name in ("lab","guest")}
        hashes={name:subprocess.check_output([caddy,"hash-password","--plaintext",password],
                                             text=True).strip() for name,password in passwords.items()}
        guest=root/"guest.caddy"
        guest.write_text("guest "+hashes["guest"]+"\n",encoding="utf8")
        with socket.socket() as sock:
            sock.bind(("127.0.0.1",0))
            port=sock.getsockname()[1]
        scheme="https" if openssl else "http"
        url=f"{scheme}://127.0.0.1:{port}"
        config=ROOT/"deploy/Caddyfile"
        tlsenv={}
        context=None
        if openssl:
            cert=root/"localhost.pem";key=root/"localhost.key"
            subprocess.run([openssl,"req","-x509","-newkey","rsa:2048","-nodes","-days","1",
                "-subj","/CN=127.0.0.1","-addext","subjectAltName=IP:127.0.0.1",
                "-keyout",key,"-out",cert],check=True,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
            directive=root/"tls.caddy"
            directive.write_text('tls "'+cert.as_posix()+'" "'+key.as_posix()+'"',encoding="utf8")
            tlsenv={"LAB_TLS_CONFIG_IMPORT":str(directive),"XDG_DATA_HOME":str(root/"tls-data")}
            isolated=root/"Caddyfile"
            isolated.write_text(config.read_text(encoding="utf8").replace("admin off","admin off\n\tauto_https disable_redirects"),encoding="utf8")
            config=isolated
            context=ssl.create_default_context(cafile=str(cert))
        check=partial(request_check,context=context)
        env={**os.environ,**tlsenv,"LAB_SITE":url,"LAB_GATEWAY_HASH":hashes["lab"],"LAB_GUEST_AUTH_IMPORT":str(guest),
             "LAB_EDITOR_PORT":str(upstream.effective_port),"OPS_GATEWAY_TOKEN":gateway_token}
        proc=subprocess.Popen([caddy,"run","--config",str(config),"--adapter","caddyfile"],
                              cwd=work,env=env,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,
                              creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0))
        try:
            for _ in range(70):
                try:
                    check(url,"/api/ops/session",401)
                    break
                except URLError:
                    time.sleep(0.1)
            else:
                raise AssertionError("gateway did not start")
            for name,other in (("lab","guest"),("guest","lab")):
                auth=name+":"+passwords[name]
                headers={"X-Ops-Account":other}
                role=check(url,"/api/ops/session",200,auth,extra=headers)
                assert role["role"] == name
                assert check(url,"/api/ops/catalog",200,auth)["items"]==[]
                check(url,"/api/ops/admin/status",403 if name=="guest" else 404,auth)
                check(url,"/api/ops/analysis-templates",403,auth,data=b"{}")
            check(url,"/api/ops/query",400,"guest:"+passwords["guest"],data=b"{}")
            check(url,"/api/ops/export",403,"guest:"+passwords["guest"],data=b"{}")
            check("http://127.0.0.1:"+str(upstream.effective_port),"/api/ops/session",403,extra={"X-Ops-Account":"lab"})
        finally:
            proc.terminate()
            proc.wait(timeout=10)
            upstream.close()
    print("PASS Caddy + Waitress, two authenticated roles, default deny, role replacement, guest and admin boundaries")


if __name__ == "__main__":
    cli=argparse.ArgumentParser()
    cli.add_argument("--caddy",required=True)
    cli.add_argument("--openssl",help="验证受临时 CA 信任的隔离 HTTPS 网关")
    args=cli.parse_args()
    run(args.caddy,args.openssl)
