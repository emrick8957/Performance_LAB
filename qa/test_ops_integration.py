"""Browser integration against an explicitly supplied private fixture copied into a fresh temporary root."""
import argparse
from contextlib import ExitStack
import hashlib
import json
from pathlib import Path
import secrets
import shutil
import sys
from tempfile import TemporaryDirectory
from threading import Thread
from wsgiref.simple_server import make_server, WSGIRequestHandler

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from operations import access
from operations.engine import Engine
from operations.service import Service
from operations.store import Store
from serve_shared import make_app
from shared_store import WorkspaceStore
from playwright.sync_api import sync_playwright


class Quiet(WSGIRequestHandler):
    def log_message(self, *_):
        pass


def shell_signature(page):
    """Compare the actual LAB page with the OPS page, not a separately drawn mockup."""
    return page.evaluate("""() => {
        const css=(sel,fields)=>{const c=getComputedStyle(document.querySelector(sel));return fields.map(f=>c[f]);};
        const menu=[...document.querySelectorAll('.side .navgroup,.side .nav')].map(n=>{
            const icon=n.querySelector('.navico')?.textContent||'';
            const copy=n.cloneNode(true);copy.querySelector('.navico')?.remove();
            return [n.classList.contains('navgroup')?'group':'item',copy.textContent.trim(),icon];
        });
        return {menu, brand:document.querySelector('.brand').textContent.trim(),
            body:css('body',['fontFamily','fontSize','backgroundColor','color']),
            layout:css('.layout',['gridTemplateColumns']),
            side:css('.side',['backgroundImage','padding']),
            header:css('.topbar',['height','padding']),
            content:css('.content',['padding']),
            nav:css('.side .nav',['fontSize','lineHeight','padding','borderRadius']),
            accent:getComputedStyle(document.documentElement).getPropertyValue('--accent').trim()};
    }""")


def check(args):
    evidence = []
    with TemporaryDirectory(dir=args.temp) as temp, ExitStack() as stack:
        staging = Path(temp)
        shutil.copytree(args.fixture / "ops", staging / "ops")
        shutil.copyfile(args.fixture / "lab.sqlite", staging / "lab.sqlite")
        store = Store(staging / "ops")
        lab = WorkspaceStore(staging / "lab.sqlite")
        service = Service(store, Engine(store,args.package,sys.executable,args.node,args.browser),
                          secrets.token_hex(32), secrets.token_hex(32))
        with store.transaction() as db:
            active = db.execute("SELECT * FROM active").fetchone()
            meta = json.loads(store.one(db,active["snapshot"])["metadata"])
            reports = db.execute("SELECT id FROM reports WHERE confirmed=1 ORDER BY rowid DESC").fetchall()
        assert reports, "fixture requires a confirmed original-engine report"
        source = meta["sources"]["daily"]
        model = next(v for v in source["models"] if access.raw_names(meta["mapping"],v))
        key = next(v["key"] for v in source["catalog"] if v["id"]=="REQUESTS")
        grant = {"source":"daily","model":model,"keys":[key],"from":"2000-01-01","to":"2099-12-31",
                 "raw":True,"fields":["sheet","cell","rawModel"],"export":True}
        revision = active["acl_rev"]
        for role in ("lab","guest","local"):
            revision=access.configure(store,{"role":role,"revision":revision,"grants":[grant]})["revision"]
        urls={}
        for role in ("public","local","admin"):
            app=make_app(lab,ROOT/"dist",admin=role=="admin",publisher=role=="local",ops=service)
            server=make_server("127.0.0.1",0,app,handler_class=Quiet)
            Thread(target=server.serve_forever,daemon=True).start()
            stack.callback(server.server_close)
            stack.callback(server.shutdown)
            urls[role]="http://127.0.0.1:"+str(server.server_port)
        with sync_playwright() as pw:
            browser=pw.chromium.launch(executable_path=str(args.browser),headless=True)
            errors=[]
            for role in ("guest","lab","local","admin"):
                endpoint=urls.get(role,urls["public"])
                headers={"X-Ops-Upstream":service.gateway_token,"X-Ops-Account":role,
                         "X-Performance-LAB-Access":"guest" if role=="guest" else ""}
                ctx=browser.new_context(extra_http_headers=headers if role in ("guest","lab") else {})
                page=ctx.new_page()
                page.on("pageerror",lambda e: errors.append(str(e)))
                page.goto(endpoint+("/admin.html" if role=="admin" else "/index.html"))
                page.locator("[data-ops-link]").first.wait_for()
                lab_shell=shell_signature(page)
                page.locator("[data-ops-link]").first.click()
                page.wait_for_selector("#work .panel")
                assert shell_signature(page)==lab_shell, (role,lab_shell,shell_signature(page))
                assert page.locator(".side .nav.active").count()==1
                assert page.locator(".side .nav.active").get_attribute("aria-current")=="page"
                evidence.append(role+" LAB/OPS 同菜单、品牌、字体、侧栏、页头和密度")
                if role=="admin":
                    page.locator('[data-stage="4"]').click()
                    page.locator("#archives").click()
                    page.locator("[data-history]").first.click()
                    page.locator(".preview").wait_for()
                    page.wait_for_function("document.querySelector('.preview')?.naturalWidth > 0")
                    for selector in ("#htmlRep","#pngRep","#zipRep","#longRep"):
                        with page.expect_download(timeout=45000) as dl: page.locator(selector).click()
                        assert Path(dl.value.path()).stat().st_size > 500
                        if selector=="#zipRep":
                            import zipfile
                            with zipfile.ZipFile(dl.value.path()) as z:
                                assert len(z.infolist()) in (3,4) and z.testzip() is None
                    for selector in ("#calcRep","#snapshotRep"):
                        with page.expect_download(timeout=90000) as dl: page.locator(selector).click()
                        with Path(dl.value.path()).open(encoding="utf8") as f: saved=json.load(f)
                        if selector=="#calcRep":
                            assert set(saved)=={"calculation","audit"} and saved["audit"]["blockers"]==0
                            signature=saved["calculation"]["resultSignature"]
                            results=saved["calculation"]["results"]
                        else:
                            assert saved["draft"] is False and saved["generatedAt"] and saved["audit"]["blockers"]==0
                            assert saved["resultSignature"]==signature and "layout" in saved
                            results=saved["results"]
                        checksum=hashlib.sha256(json.dumps(results,sort_keys=True,separators=(",",":")).encode()).digest()
                        if selector=="#calcRep": expected=checksum
                        else: assert checksum==expected
                        del results,saved
                    page.locator('a[href="?view=config"]').click()
                    for n in range(5):page.locator('[data-config="'+str(n)+'"]').click()
                    page.locator('a[href="?view=report"]').click()
                    assert page.locator(".preview").is_visible()
                    evidence.append("管理员原版报告分屏显示、四种导出、五个配置页签和返回归档")
                else:
                    page.wait_for_function("document.querySelector('#metrics input') !== null")
                    assert page.locator("#raw").is_visible()==(role=="local")
                    if role in ("guest","lab"):
                        assert not any(i["raw"] for i in ctx.request.get(endpoint+"/api/ops/catalog").json()["items"])
                    if role in ("lab","guest"):
                        raw=next(iter(access.raw_names(meta["mapping"],model)))
                        denied=ctx.request.post(endpoint+"/api/ops/query",data={"query":{
                            "source":"daily","model":model,"keys":[key],"raw":raw,"start":source["range"][1],
                            "end":source["range"][1],"calendar":"natural"}})
                        assert denied.status==403
                    page.locator("#execute").click()
                    page.wait_for_selector("svg.chart",timeout=60000)
                    assert page.locator("svg.chart").count()
                    page.locator("svg.chart").first.focus()
                    page.keyboard.press("ArrowRight")
                    assert page.locator(".hover").first.inner_text()
                    page.keyboard.press("Enter")
                    page.locator("#dialog[open]").wait_for()
                    assert page.locator("#dialog").evaluate("(d)=>Math.abs(d.getBoundingClientRect().right-innerWidth)<2")
                    page.keyboard.press("Escape")
                    assert not page.locator("#dialog[open]").count()
                    page.locator("#columns").select_option("1")
                    page.locator("#zoom").select_option("7")
                    page.locator("#hide").check()
                    page.locator("[data-tab=compare]").click()
                    assert page.locator("#results tbody tr").count()
                    page.locator("[data-tab=detail]").click()
                    assert page.locator("#results tbody tr").count()
                    if role=="guest":
                        assert not page.locator("#csv,#png,#saveTemplate").count()
                        assert ctx.request.post(endpoint+"/api/ops/export",data={}).status==403
                    else:
                        for selector in ("#csv","#png"):
                            with page.expect_download(timeout=30000) as dl: page.locator(selector).click()
                            assert Path(dl.value.path()).stat().st_size>20
                    if role=="lab":
                        query=page.evaluate("()=>({snapshot:analysis.executed.snapshot,query:analysis.executed.query})")
                        revision=access.configure(store,{"role":role,"revision":revision,
                            "grants":[{**grant,"export":False}]})["revision"]
                        page.evaluate("poll()")
                        assert not page.locator("#csv,#png").count()
                        assert ctx.request.post(endpoint+"/api/ops/export",data=query).status==403
                        assert ctx.request.post(endpoint+"/api/ops/query",data=query).status==200
                    assert ctx.request.get(endpoint+"/ops/admin").status==404
                    assert ctx.request.get(endpoint+"/ops/report-renderer.js").status in (403,404)
                    if role=="guest":
                        revision=access.configure(store,{"role":role,"revision":revision,"grants":[]})["revision"]
                        page.evaluate("poll()");assert "尚未执行" in page.locator("#executed").inner_text()
                    evidence.append(role+" 实际浏览器导航、真实查询、日期轴、A/B、明细与权限")
                ctx.close()
            browser.close()
            assert not errors, errors
    return evidence


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    for name in ("fixture","package","browser","node","temp"):p.add_argument("--"+name,type=Path,required=True)
    p.add_argument("--receipt",type=Path)
    args=p.parse_args()
    done=check(args)
    if args.receipt:args.receipt.write_text(json.dumps(done,ensure_ascii=False,indent=2),encoding="utf8")
    print("OPS_BROWSER_OK",len(done))
