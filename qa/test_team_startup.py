"""Conversion and restart of a disposable, originally non-personal database."""

import json
import os
import sqlite3
import subprocess
import sys
from contextlib import ExitStack, closing
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.error import HTTPError
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from test_ai_analysis import populate
from test_shared_web import free_ports, ready
from test_super_admin import FACTOR, PASSWORD, USER, launch

from super_admin import AdminState
from team_gateway import exclusive, personal_enabled

BOOTSTRAP = (
    "import runpy,sys;sys.path.insert(0,sys.argv.pop(1));"
    "sys.argv[0]=sys.argv.pop(1);runpy.run_path(sys.argv[0],run_name='__main__')"
)


def run():
    with TemporaryDirectory(
        prefix="lab-convert-", dir=os.environ.get("LAB_QA_SCRATCH")
    ) as d:
        folder = Path(d)
        store = populate(d)
        baseline = store.get(admin=True)
        (folder / "super-admin").mkdir()
        origin = "https://localhost"
        auth = AdminState(folder / "super-admin")
        auth.provision(USER, origin, PASSWORD, FACTOR)

        def command(*flags):
            ports = free_ports(3)
            options = [
                sys.executable,
                "-B",
                "-X",
                "utf8",
                "-c",
                BOOTSTRAP,
                str(ROOT),
                str(ROOT / "serve_shared.py"),
                "--db",
                str(store.path),
                "serve",
                "--editor-port",
                str(ports[0]),
                "--admin-port",
                str(ports[1]),
                "--catalog-port",
                str(ports[2]),
                *flags,
            ]
            return options, ["http://127.0.0.1:" + str(p) for p in ports]

        def blocked(*extra):
            cmd, _ = command(*extra)
            p = subprocess.run(cmd, capture_output=True, timeout=18, check=False)
            assert p.returncode and b"Traceback" not in p.stderr, (
                p.returncode,
                p.stderr[-200:],
            )

        opts = ["--super-admin-origin", origin]
        with exclusive(store):
            blocked("--personal", *opts)
        blocked("--personal")
        assert not personal_enabled(store)
        for i, flags in enumerate((["--personal", *opts], opts)):
            with ExitStack() as stack:
                cmd, sites = command(*flags)
                api = launch(stack, cmd, folder / f"server{i}.log")
                ready(sites[0] + "/healthz", 200, (api,))
                for base in sites[1:]:
                    ready(base + "/healthz", 200, (api,))
                    for op in (
                        "/index.html",
                        "/admin.html",
                        "/api/workspace",
                        "/api/ai/preferences",
                    ):
                        ready(base + op, 403, (api,))
                ready(sites[0] + "/member/login", 404, (api,))

                def denial(path, method, site=sites[0]):
                    try:
                        with urlopen(
                            Request(
                                site + path,
                                method=method,
                                headers={"X-Performance-LAB-Access": "lab"},
                            ),
                            timeout=6,
                        ):
                            raise AssertionError(f"unexpected success {path}")
                    except HTTPError as e:
                        assert e.code == 403, (path, e.code)

                denial("/api/workspace", "PUT")
                denial("/api/ai/preferences", "POST")
                denial("/api/work/suites/create", "POST")
                with urlopen(
                    Request(
                        sites[0] + "/api/workspace",
                        headers={"X-Performance-LAB-Access": "lab"},
                    ),
                    timeout=6,
                ) as r:
                    assert json.load(r)["revision"] == baseline["revision"]
                metrics = "/healthz?metrics=1"
                flag = {"X-LAB-Metrics": "1"}
                for endpoint, headers in (
                    (sites[0], flag), (sites[1], flag), (sites[2], {}),
                    (sites[2], dict(flag, Origin="https://localhost")),
                    (sites[2], dict(flag, Host="localhost")),
                ):
                    with urlopen(Request(endpoint + metrics, headers=headers), timeout=6) as res:
                        assert "requests" not in json.load(res)
                with urlopen(Request(sites[2] + metrics, headers=flag), timeout=6) as res:
                    stats = json.load(res)
                    assert stats["personal"] and "no-store" in res.headers["Cache-Control"]
                    assert stats["requests"]["arrivals"] >= 5
                    assert stats["requests"]["operations"]["workspace.full"]["2xx"] == 1
                    assert set(stats["maintenance"]) == {"state", "ai"}
                    assert stats["queued"] == 0
                print("PASS private aggregate metrics and unchanged health endpoints")
                assert personal_enabled(store) and store.get(admin=True) == baseline
                blocked("--personal", *opts)
                print(
                    "PASS",
                    ("conversion", "sticky restart")[i],
                    "single writer, no loopback bypass or shared writes",
                )
        archives = list(folder.glob("workspace.sqlite.pre-personal-*.sqlite"))
        assert len(archives) == 1
        with closing(sqlite3.connect(archives[0])) as db:
            assert not db.execute(
                "SELECT 1 FROM sqlite_master WHERE name='work_identity'"
            ).fetchone()
            assert store.read(db)[0] == baseline["revision"]
        blocked()
        from team_state import TeamState

        team = TeamState(store)
        snapshot = folder / "stale-private.sqlite"
        with (
            closing(team.connect()) as live,
            closing(sqlite3.connect(snapshot)) as previous,
        ):
            live.backup(previous)
        team.advance_restore()
        latest = folder / "current-private.sqlite"
        team.path.rename(latest)
        snapshot.rename(team.path)
        blocked(*opts)
        team.path.rename(snapshot)
        latest.rename(team.path)
        assert TeamState(store).restore_epoch == team.restore_epoch
        print("PASS stale private snapshot denied by independent high-water mark")
        sidecar = Path(str(store.path) + ".team-private")
        sidecar.rename(folder / "withheld-for-recovery-test")
        assert personal_enabled(store)
        blocked("--personal", *opts)
        assert not sidecar.exists()
        print(
            "PASS original backup retained; missing private DB or TLS never falls back to legacy"
        )


if __name__ == "__main__":
    run()
