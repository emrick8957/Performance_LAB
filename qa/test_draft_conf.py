"""Step 05 CONF round trips in isolated browser contexts. Never read a user workspace."""
import io
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import zipfile

from playwright.sync_api import expect, sync_playwright

from test_workload_catalog import ROOT, choose_cases, wizard

HEADER = ("# 格式：name,input_len,output_len,data_num,concurrency,request_rate,dataset_type,"
          "prefix_ratio,prefix_num,seed,dp,repeat,prefix_test,enable_think")
ROW = "PL_C03_001,1024,64,1024,32,0,normal,0,0,1001,4,3,false,false"


def begin(p, cases, mode="fixed", document=ROOT / "dist/index.html"):
    p.goto(document.as_uri() + "?view=design")
    p.wait_for_function("window.labReady === true")
    choose_cases(p, *cases)
    wizard(p, "next")
    wizard(p, "next")
    p.locator("#w-product_combination").select_option("双机灵衢")
    if "C13" in cases:
        for field, value in (("Native", "1048576"), ("MA", "524288")):
            control = p.locator(f"#w-maxSequence{field}Context")
            control.fill(value)
            control.dispatch_event("change")
    wizard(p, "next")
    if mode == "slo":
        wizard(p, "choose-mode", "slo")
    wizard(p, "next")
    assert p.evaluate("W.step") == 5, p.locator("#toast").inner_text()


def download(p, selector):
    with p.expect_download() as event:
        p.locator(selector).first.click()
    return event.value.path().read_bytes()


def export(p, mode="all"):
    p.locator(".conf-files summary").click()
    return download(p, f'[data-v6="draft-conf-export"][data-key="{mode}"]').decode("utf8")


def load(p, text, mode="merge"):
    wizard(p, "draft-conf-import")
    p.locator("#cf-file").set_input_files(dict(name="QA.conf", mimeType="text/plain", buffer=text.encode("utf8")))
    expect(p.locator("#cf-summary")).to_be_visible()
    if mode != "merge":
        p.locator(f'[name="cf-mode"][value="{mode}"]').check()


def close(p, action="close"):
    p.locator(f'#conf-import [data-cf="{action}"]').last.click()
    expect(p.locator("#conf-import")).to_have_count(0)


def shot(p, name):
    if os.getenv("LAB_CONF_SHOTS"):
        folder = Path(os.environ["LAB_CONF_SHOTS"])
        folder.mkdir(exist_ok=True, parents=True)
        p.screenshot(path=folder / (name + ".png"))


def roundtrip(p):
    begin(p, ["C03"])
    shot(p, "01-step05")
    initial = p.evaluate("W.rows[0]")
    original = export(p)
    assert original.splitlines()[0] == HEADER
    template = export(p, "blank")
    assert template.splitlines()[0] == HEADER
    assert all(s.startswith("#") for s in template.splitlines())
    if os.getenv("LAB_CONF_SHOTS"):
        (Path(os.environ["LAB_CONF_SHOTS"])/"template.conf").write_bytes(template.encode("utf8"))
    data = [ROW.replace("_001,", f"_{i:03d},").replace(",32,", f",{i},") for i in range(1,101)]
    text = "\n".join([HEADER, *data, ""])
    before = p.evaluate("JSON.stringify(W)")
    load(p, "\ufeff" + text.replace("\n","\r\n"))
    assert p.evaluate("JSON.stringify(W)") == before
    expect(p.locator("#cf-summary")).to_contain_text("新增 99")
    expect(p.locator("#cf-summary")).to_contain_text("更新 1")
    shot(p, "02-preview")
    p.locator('[data-cf="next"]').click()
    expect(p.locator("#cf-preview")).to_contain_text("PL_C03_021")
    close(p, "commit")
    rows = p.evaluate("W.rows")
    assert len(rows) == len({r["uid"] for r in rows}) == 100
    for row in rows:
        for k in ("case_id","phase","ttft","tpot","evaluationTargets","source_id"):
            assert row[k] == initial[k], k
    assert rows[0]["uid"] == initial["uid"]
    assert "concurrency" in rows[0]["pressureSource"]["manualFields"]
    assert export(p) == text
    shot(p, "03-rows")
    p.locator('input[data-v6c="exec"]').first.check()
    assert export(p, "selected") == HEADER + "\n" + data[0] + "\n"
    state = p.evaluate("JSON.stringify(W)")
    load(p, text)
    expect(p.locator("#cf-summary")).to_contain_text("相同 100")
    close(p, "commit")
    assert p.evaluate("JSON.stringify(W)") == state
    load(p, text, "append")
    expect(p.locator('[data-cf="commit"]')).to_be_disabled()
    close(p)
    load(p, original, "replace")
    expect(p.locator("#cf-summary")).to_contain_text("移除 99")
    p.once("dialog",lambda dialog: dialog.dismiss())
    p.locator('[data-cf="commit"]').click()
    close(p)
    assert p.evaluate("JSON.stringify(W)") == state
    p.reload()
    p.wait_for_function("window.labReady === true")
    assert p.evaluate("W.rows.length === 100")
    wizard(p, "next")
    wizard(p, "next")
    assert p.evaluate("W.confirmed && W.step===7")
    wizard(p, "create-suite")
    ids = p.evaluate("W.generated")
    assert len(ids) == 2, p.locator("#toast").inner_text()
    wizard(p, "next")
    for sid in ids:
        assert download(p,f'[data-v6="export-conf"][data-key="{sid}"]').decode("utf8") == text
        package = download(p,f'[data-v6="export-package"][data-key="{sid}"]')
        with zipfile.ZipFile(io.BytesIO(package)) as z:
            assert z.read("tests.conf").decode("utf8") == text
    print("PASS 100 rows, BOM/CRLF, idempotence, selected, append collisions, cancel replace, reload, both paths and ZIP")


def invalid(p):
    begin(p, ["C03"])
    before = p.evaluate("JSON.stringify([DB,W])")
    bad = "\n".join([HEADER, ROW, ROW, "short,1", ROW.replace("_001","_005").replace(",32,",",2048,"),
                     ROW.replace("_001","_006").replace(",normal,0,",",normal,90,"),
                     ROW.replace("_001","_007").replace("false","maybe"),ROW.replace("PL_C03_001","<img>"),
                     ROW.replace("_001","_009").replace(",32,0,",",32,1e-400,"),
                     ROW.replace("_001","_010").replace(",normal,0,",",normal,1E-400,")])
    load(p, bad)
    shot(p,"04-errors")
    expect(p.locator('[data-cf="commit"]')).to_be_disabled()
    errors = download(p,'[data-cf="errors"]').decode("utf8")
    for token in ["第 3 行","重复","第 4 行","14 列","第 5 行","concurrency=2048","prefix_ratio=90","prefix_test=maybe","第 8 行"]:
        assert token in errors, (token,errors)
    for token in ("request_rate=1e-400", "prefix_ratio=1E-400", "非零数值过小"):
        assert token in errors, (token, errors)
    assert not p.locator("#cf-preview img").count()
    close(p)
    load(p, ROW.replace(",32,0,", ",32,0.0e-400,"))
    expect(p.locator('[data-cf="commit"]')).to_be_enabled()
    close(p)
    load(p, HEADER.replace("seed,dp","dp,seed") + "\n" + ROW)
    expect(p.locator('[data-cf="commit"]')).to_be_disabled()
    close(p)
    load(p, ROW)
    for name, content, message in [("not.conf", b"\xff\xfe", "UTF-8"), ("other.csv", ROW.encode(), ".conf"),
                                   ("blank.conf", HEADER.encode(), "未找到运行用例")]:
        p.locator("#cf-file").set_input_files(dict(name=name, mimeType="text/plain", buffer=content))
        expect(p.locator("#cf-message")).to_contain_text(message)
        expect(p.locator('[data-cf="commit"]')).to_be_disabled()
    close(p)
    assert p.evaluate("JSON.stringify([DB,W])") == before
    load(p, ROW.replace("1001,4,3", "0,,3"))
    expect(p.locator("#cf-summary")).to_contain_text("待补充 1")
    close(p, "commit")
    assert p.evaluate("W.rows[0].seed===0 && W.rows[0].dp===null")
    wizard(p,"next")
    assert p.evaluate("W.step===5")
    assert "0,,3" in export(p)
    load(p, ROW)
    p.evaluate("W.rows[0].name='changed'")
    close(p,"commit")
    assert p.evaluate("W.rows[0].name==='changed'")
    print("PASS invalid rows, error download, header, cancel, pending values and stale preview")


def binding(p):
    begin(p, ["C03","C11"])
    existing = export(p)
    load(p, existing)
    close(p, "commit")
    assert export(p) == existing
    data = ROW.replace("PL_C03_001","my_run")
    load(p, data + "\n" + ROW.replace("C03","C37"), "append")
    expect(p.locator('[data-cf="commit"]')).to_be_disabled()
    p.locator('[data-cf="unresolved"]').click()
    p.locator("#cf-source").select_option(index=1)
    p.locator('[data-cf="bind"]').click()
    expect(p.locator('[data-cf="commit"]')).to_be_enabled()
    shot(p,"05-bind")
    close(p,"commit")
    assert p.evaluate("W.rows.length===4 && W.rows.slice(2).every(r=>r.case_id==='C11' && r.derived)")
    load(p, data, "replace")
    p.once("dialog",lambda dialog: dialog.accept())
    close(p,"commit")
    assert p.evaluate("W.rows.length===1 && W.rows[0].case_id==='C11'")
    assert export(p).splitlines()==[HEADER,data]
    print("PASS manual bulk binding, custom loads, append and explicit full replace")


def scan(p):
    begin(p, ["C03"], "slo")
    original = export(p)
    assert len(original.splitlines()) > 2
    load(p,original)
    expect(p.locator('[data-cf="commit"]')).to_be_enabled()
    close(p,"commit")
    load(p,"\n".join(original.splitlines()[:-1]),"replace")
    expect(p.locator('[data-cf="commit"]')).to_be_disabled()
    close(p)
    assert export(p)==original
    print("PASS fixed SLO round trip and rejection of missing levels")


def phases(p):
    begin(p, ["P01","D01"])
    header, prefill, decode = export(p).splitlines()
    assert decode.split(",")[7] == ""
    invalid = prefill.split(",")
    invalid[2] = "2"
    load(p, ",".join(invalid))
    expect(p.locator('[data-cf="commit"]')).to_be_disabled()
    expect(p.locator("#cf-preview")).to_contain_text("output_len=2")
    close(p)
    fields = decode.split(",")
    fields[6:9] = ["normal", "", "0"]
    fields[12] = "false"
    filled = "\n".join([header, prefill, ",".join(fields), ""])
    load(p, filled)
    expect(p.locator("#cf-summary")).to_contain_text("待补充 0")
    close(p, "commit")
    assert export(p) == filled
    assert p.evaluate("W.rows[0].tpot===null && W.rows[1].ttft===null && W.rows[1].prefix_ratio===null")
    print("PASS pure P output guard, pure D inapplicable prefix, phase targets and empty field positions")


def longest(p):
    begin(p, ["C13","P07"])
    text = export(p)
    load(p, text)
    close(p, "commit")
    header, *rows = text.splitlines()
    values = rows[0].split(",")
    values[1] = str(int(values[1])-1)
    load(p, "\n".join([header, ",".join(values), *rows[1:]]))
    expect(p.locator('[data-cf="commit"]')).to_be_disabled()
    expect(p.locator("#cf-preview")).to_contain_text("W07")
    close(p)
    assert export(p) == text
    print("PASS W07 round trip and rejection of changes to frozen input length")


def example(p):
    """The stock offline catalog stops before C37. Build an isolated example."""
    from build import render
    from test_team_work import write_synthetic_data

    with TemporaryDirectory() as tmp:
        root = Path(tmp)
        write_synthetic_data(root)
        dataset = root / "dataset.json"
        db = json.loads(dataset.read_text("utf8"))
        db["cases"].append({
            **db["cases"][0], "Case ID":"C37", "基础负载ID":"W01", "输入Token":1024,
            "实际输出目标":64, "TTFT上限(s)":0.5, "prefix_ratio":0,
        })
        db["workloads"][0].update({"输入Token":1024,"输出Token":64,"目标复用率(%)":0})
        dataset.write_text(json.dumps(db,ensure_ascii=False),"utf8")
        output, _ = render(root)
        document = root/"index.html"
        document.write_bytes(output["index.html"])
        begin(p, ["C37"],document=document)
        p.locator('input[data-edit="data_num"]').first.fill("1024")
        p.locator('input[data-edit="data_num"]').first.blur()
        shot(p, "06-C37")
        text = "\n".join([HEADER]+[
            ROW.replace("C03_001",f"C37_{index:03d}").replace(",32,",f",{c},")
            for index,c in enumerate([32,64,128,256],1)
        ]) + "\n"
        wizard(p,"draft-conf-import")
        p.locator("#conf-import").evaluate("""(el,text)=>{
            const dataTransfer=new DataTransfer();
            dataTransfer.items.add(new File([text],'C37.conf',{type:'text/plain'}));
            el.dispatchEvent(new DragEvent('drop',{dataTransfer,bubbles:true,cancelable:true}));
        }""",text)
        expect(p.locator("#cf-summary")).to_contain_text("新增 3")
        shot(p, "07-C37-preview")
        close(p,"commit")
        assert p.evaluate("W.rows.every(r=>r.case_id==='C37'&&r.ttft===0.5&&r.tpot===20)")
        assert p.evaluate("W.rows.map(r=>r.concurrency)") == [32,64,128,256]
        shot(p, "08-C37-imported")
        example_conf = export(p)
        assert example_conf == text
        if os.getenv("LAB_CONF_SHOTS"):
            (Path(os.environ["LAB_CONF_SHOTS"])/"C37.conf").write_bytes(example_conf.encode("utf8"))
    print("PASS isolated C37: actual file drag and drop, 32/64/128/256, targets and draft export")


def cleared(p):
    begin(p, ["C03"])
    wizard(p,"row-all")
    wizard(p,"row-delete")
    p.locator('#drawerfoot [data-v6="commit-plan"]').click()
    assert p.evaluate("!W.rows.length")
    load(p,ROW.replace("PL_C03_001","custom"))
    expect(p.locator("#cf-preview")).to_contain_text("唯一来源")
    close(p,"commit")
    assert p.evaluate("W.rows.length===1 && W.rows[0].case_id==='C03' && W.rows[0].name==='custom'")
    before=p.evaluate("JSON.stringify([W,DB])")
    load(p,ROW)
    p.evaluate("() => { Storage.prototype.setItem=()=>{throw Error('test quota')} }")
    p.locator('[data-cf="commit"]').click()
    expect(p.locator("#cf-message")).to_contain_text("草稿保存失败")
    close(p)
    assert p.evaluate("JSON.stringify([W,DB])")==before
    print("PASS cleared table, single source and failed save rollback")


def run():
    with sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path=os.getenv("PLAYWRIGHT_CHROMIUM_EXECUTABLE") or None)
        try:
            for fn in (roundtrip,invalid,binding,scan,phases,longest,example,cleared):
                with browser.new_page(viewport={"width":1440,"height":940}) as page:
                    errors=[]
                    page.on("pageerror",lambda exc: errors.append(str(exc)))
                    page.set_default_timeout(6500)
                    try:
                        fn(page)
                        assert not errors,errors
                    except Exception:
                        print("FAIL",fn.__name__,errors,page.locator("body").inner_text()[-550:])
                        shot(page, "FAIL-"+fn.__name__)
                        raise
        finally:
            browser.close()


if __name__ == "__main__":
    run()
