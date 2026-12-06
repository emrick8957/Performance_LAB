#!/usr/bin/env python3
"""Regression tests for local launcher. Uses isolated ephemeral ports only.
Windows command-output parsers are tested on all platforms; native process
handover is tested on the OS running this file. No model/API requests.
"""
import argparse
import hashlib
import http.client
import importlib.util
import json
from pathlib import Path
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import start_local as lab

LEGACY = None
# Faithful previous launcher shape. An isolated fixture page is deliberately
# different from the new app so that the tests detect stale bytes.
OLD_LAUNCHER = '''from pathlib import Path
from http.server import ThreadingHTTPServer, SimpleHTTPRequestHandler
from functools import partial
import argparse
p=argparse.ArgumentParser();p.add_argument('--port',type=int,default=8765);p.add_argument('--no-browser',action='store_true');a=p.parse_args()
root=Path(__file__).resolve().parent
s=ThreadingHTTPServer(('127.0.0.1',a.port),partial(SimpleHTTPRequestHandler,directory=str(root/'dist')))
try:s.serve_forever()
finally:s.server_close()
'''


def get(port, path='/', headers=None):
    conn = http.client.HTTPConnection('127.0.0.1', port, timeout=1)
    try:
        conn.request('GET', path, headers=headers or {})
        response = conn.getresponse()
        return response.status, dict(response.getheaders()), response.read()
    finally:
        conn.close()


def await_page(port, proc, path='/', limit=12, expected_pid=None):
    deadline = time.monotonic() + limit
    while time.monotonic() < deadline:
        if proc.poll() is not None:
            raise AssertionError(f'process exited before HTTP readiness: {proc.returncode}')
        try:
            code, _, data = get(port, path)
            if code == 200:
                if expected_pid is not None and json.loads(data).get('pid') != expected_pid:
                    time.sleep(.1);continue
                return data
        except (OSError, http.client.HTTPException):
            pass
        time.sleep(.1)
    raise AssertionError(f'HTTP service not ready on {port}{path}')


class ParserTests(unittest.TestCase):
    def test_windows_netstat_exact_port_and_state(self):
        text = '''
  TCP    127.0.0.1:8765       0.0.0.0:0          LISTENING      1234
  TCP    0.0.0.0:8765         0.0.0.0:0          LISTENING      4321
  TCP    [::]:8765            [::]:0             侦听           2345
  TCP    127.0.0.1:18765      0.0.0.0:0          LISTENING      9999
  TCP    127.0.0.1:8765       127.0.0.1:54321    ESTABLISHED    5555
  TCP    127.0.0.1:8765       127.0.0.1:54322    TIME_WAIT      0
  TCP    127.0.0.1:12345      127.0.0.1:8765     ESTABLISHED    8888
  TCP    192.168.1.10:8765    0.0.0.0:0          LISTENING      6789
  UDP    127.0.0.1:8765       *:*                              7777
'''
        self.assertEqual({x.pid for x in lab.parse_windows_netstat(text, 8765)}, {1234,4321,2345})

    def test_linux_ss_and_macos_lsof(self):
        text = 'LISTEN 0 5 127.0.0.1:8765 0.0.0.0:* users:(("python",pid=1234,fd=4))\nLISTEN 0 5 [::]:8765 [::]:*\n'
        self.assertEqual({x.pid for x in lab.parse_ss(text,8765)},{1234,None})
        self.assertEqual({x.pid for x in lab.parse_lsof('p1234\nn127.0.0.1:8765\np1235\nn*:18765\n',8765)},{1234})


class HandoverTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix='pl-port-test-')
        self.base = Path(self.tmp.name)
        self.processes = []
        self.logs = []
        # Never operate on the user's default port in QA.
        with socket.socket() as s:
            s.bind(('127.0.0.1',0));self.port=s.getsockname()[1]
        self.assertNotEqual(self.port,8765)

    def tearDown(self):
        for p in self.processes:
            if p.poll() is None:
                p.terminate()
                try:p.wait(timeout=3)
                except subprocess.TimeoutExpired:p.kill();p.wait(timeout=3)
        if self._outcome.result is not None and (self._outcome.result.failures or self._outcome.result.errors):
            for name,log in self.logs:
                log.flush();log.seek(0);print('\n---',name,'---\n',log.read(),flush=True)
        for _,log in self.logs:log.close()
        self.tmp.cleanup()

    def spawn(self, name, cwd, *args):
        log=(self.base/(name+'.log')).open('w+',encoding='utf-8')
        self.logs.append((name,log))
        env=dict(os.environ,PYTHONIOENCODING='utf-8',PYTHONUTF8='1')
        p=subprocess.Popen([sys.executable,'-u',*map(str,args)],cwd=cwd,env=env,stdout=log,stderr=subprocess.STDOUT)
        self.processes.append(p);return p

    def new(self, name='new', *extra, root=ROOT):
        return self.spawn(name, root, 'start_local.py','--port',self.port,'--no-browser','--wait-seconds',4,*extra)

    def health(self, proc):
        d=json.loads(await_page(self.port,proc,lab.HEALTH_PATH,expected_pid=proc.pid))
        self.assertEqual(d['pid'],proc.pid)
        self.assertEqual(d['launcher_version'],lab.LAUNCHER_VERSION)
        self.assertEqual(d['index_sha256'],hashlib.sha256((ROOT/'dist/index.html').read_bytes()).hexdigest())
        return d

    def legacy(self):
        old=self.base/'legacy';(old/'dist').mkdir(parents=True)
        if LEGACY:
            shutil.copy2(LEGACY/'start_local.py',old/'start_local.py')
            shutil.copy2(LEGACY/'dist/index.html',old/'dist/index.html')
        else:
            (old/'start_local.py').write_text(OLD_LAUNCHER,encoding='utf-8')
            (old/'dist/index.html').write_text('<title>Performance LAB old fixture</title><div data-view="design">old-only</div>',encoding='utf-8')
        p=self.spawn('legacy',old,'start_local.py','--port',self.port,'--no-browser')
        self.assertEqual(await_page(self.port,p),(old/'dist/index.html').read_bytes())
        return p

    def test_free_port_and_cache_control(self):
        p=self.new();self.health(p)
        code,headers,data=get(self.port,'/?launch=qa',{'If-Modified-Since':'Wed, 31 Dec 2099 23:59:59 GMT','If-None-Match':'"old"'})
        self.assertEqual(code,200);self.assertIn('no-store',headers['Cache-Control'])
        self.assertEqual(data,(ROOT/'dist/index.html').read_bytes())
        code,headers,data=get(self.port,'/admin.html');self.assertEqual(code,200);self.assertEqual(data,(ROOT/'dist/admin.html').read_bytes());self.assertIn(b'data-admin-entry="true"',data)
        print('PASS free port, current SHA, admin entry and no stale 304',flush=True)

    def test_legacy_handover_and_repeat_start(self):
        old=self.legacy();p=self.new()
        self.health(p);old.wait(timeout=6);self.assertIsNotNone(old.poll())
        q=self.new('again');self.health(q);p.wait(timeout=6)
        self.assertEqual(get(self.port)[2],(ROOT/'dist/index.html').read_bytes())
        self.assertEqual({x.pid for x in lab.listeners(self.port)},{q.pid})
        print('PASS old release stopped, same port serves new bytes, repeated launch leaves one listener',flush=True)

    def test_unknown_listener_protected_and_force_opt_in(self):
        other=self.base/'other';other.mkdir();(other/'index.html').write_text('unrelated QA fixture',encoding='utf-8')
        old=self.spawn('other',other,'-m','http.server',self.port,'--bind','127.0.0.1')
        self.assertEqual(await_page(self.port,old),b'unrelated QA fixture')
        p=self.new('protected');self.assertNotEqual(p.wait(timeout=12),0)
        self.assertIsNone(old.poll());self.assertEqual(get(self.port)[2],b'unrelated QA fixture')
        q=self.new('forced','--force-port');self.health(q);old.wait(timeout=6)
        print('PASS unknown service protected by default; explicit force replaces only the QA fixture',flush=True)

    def test_bad_package_does_not_kill_old_service(self):
        old=self.legacy();broken=self.base/'broken';broken.mkdir();shutil.copy2(ROOT/'start_local.py',broken/'start_local.py')
        p=self.new('broken',root=broken);self.assertNotEqual(p.wait(timeout=8),0)
        self.assertIsNone(old.poll());self.assertEqual(get(self.port)[0],200)
        print('PASS missing dist checked before stopping old service',flush=True)


if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('--legacy-dir',type=Path,help='Optional actual older Performance LAB project directory')
    args,unknown=parser.parse_known_args();LEGACY=args.legacy_dir.resolve() if args.legacy_dir else None
    print('Native platform:',sys.platform,'legacy:',LEGACY or 'isolated fixture',flush=True)
    unittest.main(argv=[sys.argv[0],*unknown],verbosity=2)
