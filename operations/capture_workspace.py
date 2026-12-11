"""Capture OPS-only IndexedDB/localStorage from a temporary copy of a closed Chromium profile."""
import argparse
import base64
import hashlib
import json
from pathlib import Path
import re
import shutil
from tempfile import TemporaryDirectory
from playwright.sync_api import sync_playwright


def hash_file(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def inventory(root):
    return {p.relative_to(root).as_posix():hash_file(p) for p in root.rglob("*")
            if p.is_file() and p.name not in {"LOCK","LOG","LOG.old"}}


def relevant(key,entry):
    from urllib.request import url2pathname
    if re.fullmatch(r"HCS_OPS_V\d+_TEMPLATE",key):
        return True
    match=re.fullmatch(r"HCS[-_]OPS:(studio|archive):(/[A-Za-z]:[^:]*)(?::.*)?",key)
    old=re.fullmatch(r"HCS[-_]OPS[-_]\d+:(/[A-Za-z]:[^:]*)(?::.*)?",key)
    folder=entry.parent
    base=folder.parent if re.fullmatch(r"HCS_ModelArts_智算算力运营报告_v[\d.]+_发布包",folder.name) else folder
    if match:
        path=Path(url2pathname(match[2])).resolve()
        return path==(base if match[1]=="studio" else entry)
    if old:
        path=Path(url2pathname(old[1])).resolve()
        return path.is_relative_to(base) and path.name.startswith("HCS_ModelArts_")
    return False


def capture(entry,profile,browser,out,archives=()):
    entry=entry.resolve(strict=True)
    profile=profile.resolve(strict=True)
    out=out.resolve()
    if not profile.is_dir() or not entry.is_file() or out.exists() or out.is_relative_to(profile):
        raise ValueError("请选择已使用的入口、已关闭的浏览器用户目录和全新的私有输出目录")
    with TemporaryDirectory(dir=out.parent) as folder:
        work=Path(folder)
        export=work/"export"
        objects=export/"objects"
        objects.mkdir(parents=True)
        user=work/"browser"/"Default"
        user.mkdir(parents=True)
        stores=[p for p in (profile/"Local Storage",*(profile/"IndexedDB").glob("file__*.indexeddb.*")) if p.is_dir()]
        if not stores:raise ValueError("未找到此用户目录下的浏览器存储")
        for original in stores:
            target=user/original.relative_to(profile)
            before=inventory(original)
            shutil.copytree(original,target,ignore=shutil.ignore_patterns("LOCK","LOG","LOG.old"))
            if inventory(target)!=before or inventory(original)!=before:raise ValueError("浏览器存储已变化，请关闭浏览器后重试")
        def chunk(name,data):
            if not re.fullmatch("[a-f0-9]{64}",name) or len(data)>65536:raise ValueError("二进制分块无效")
            with (objects/name).open("ab") as f:f.write(base64.b64decode(data,validate=True))
        with sync_playwright() as pw:
            ctx=pw.chromium.launch_persistent_context(str(user.parent),executable_path=str(browser),headless=True,
                service_workers="block",args=["--disable-background-networking","--disable-sync"])
            try:
                address=entry.as_uri()
                def route(r):
                    if r.request.is_navigation_request() and r.request.url==address:
                        r.fulfill(status=200,content_type="text/html; charset=utf-8",body="<title>OPS offline capture</title>")
                    else:r.abort()
                ctx.route("**/*",route)
                page=ctx.new_page()
                page.goto(address)
                if page.title()!="OPS offline capture":raise ValueError("无法隔离原入口，已停止读取")
                page.expose_function("captureChunk",chunk)
                keys=page.evaluate("async()=>[...Object.keys(localStorage),...(await indexedDB.databases()).map(x=>x.name)].filter(k=>/^HCS[-_]OPS/.test(k))")
                manifest=page.evaluate(Path(__file__).with_suffix(".js").read_text(encoding="utf8"),
                                       [k for k in keys if relevant(k,entry)])
            finally:ctx.close()
        manifest.update(schema="OPS_WORKSPACE_CAPTURE_1",entryHash=hash_file(entry),archives=[])
        for p in archives:
            sha=hash_file(p);target=objects/sha
            if not target.exists():shutil.copyfile(p,target)
            manifest["blobs"][sha]=p.stat().st_size
            manifest["archives"].append({"name":p.name,"hash":sha})
        for sha,size in manifest["blobs"].items():
            p=objects/sha
            if p.stat().st_size!=size or hash_file(p)!=sha:raise ValueError("私有资产指纹不一致")
        if not manifest["rows"]:raise ValueError("本次没有找到运营工作区记录，请核对原入口和浏览器用户")
        body=json.dumps(manifest,ensure_ascii=False,sort_keys=True,separators=(",",":"),allow_nan=False).encode()
        (export/"manifest.json").write_bytes(body)
        (export/"manifest.sha256").write_text(hashlib.sha256(body).hexdigest(),encoding="ascii")
        export.rename(out)
        return {"rows":len(manifest["rows"]),"objects":len(manifest["blobs"]),"archives":len(archives)}


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    for name in ("entry","profile","browser","out"):parser.add_argument("--"+name,type=Path,required=True)
    parser.add_argument("--archive",type=Path,action="append",default=[])
    a=parser.parse_args()
    print(capture(a.entry,a.profile,a.browser,a.out,a.archive))
