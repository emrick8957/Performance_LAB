"""V1.0.14 ordinary comparison, browser gestures and metric contracts."""
import json
import os
from contextlib import ExitStack
from functools import partial
from http.server import ThreadingHTTPServer

from playwright.sync_api import expect, sync_playwright

from test_baseline_query_fields import (
    COMPARE, ROOT, STORAGE, chart_label, chart_png, fixture_pair, old_fixture,
    pick, select_metric, chart_fields,
)
from test_workload_catalog import QuietFiles, running


def fixture():
    state = old_fixture()
    for index, (group, ratio, length, target) in enumerate([
        ("pair", .15, 8192, 20), ("pair", .9, 8192, 20),
        ("long", .15, 8192, 20), ("long", .15, 16384, 20),
        ("scene", .9, 8192, 20), ("scene", .9, 8192, 50),
        ("unknown", None, 8192, 20),
    ]):
        suite, run = fixture_pair("CT-" + str(index), 1, binding={"tpot": target} if group=="scene" else None,
                                  route="ASCEND_NATIVE" if index==1 else "MA_SERVICE")
        suite["group"] = group
        row = suite["rows"][0]
        row.update(prefix_ratio=ratio, input_len=length)
        if group=="long":
            row.update(case_id="C13", maxSequence={"purpose":"max","effectiveContext":length+1200,"reserve":176})
            run["caseId"]="C13"
        run["values"].update(actual_input=length, actual_output=row["output_len"], ttft_avg=50,
                             ttft_p90=4800 if index%2==0 else 3600, tpot_p90=32 if index%2==0 else 28)
        run["published"]=True
        state["suites"].append(suite)
        state["results"].append(run)
    return state


def checked_rows(page, *keys):
    page.locator('[data-b7="cmp-clear"]').click()
    for key in keys:
        target=page.locator(f'{COMPARE} input[data-key="{key}"]')
        if not target.count():
            for direction in ("cmp-next","cmp-prev"):
                button=page.locator(f'[data-b7="{direction}"]')
                while not target.count() and button.is_enabled():
                    button.click()
                if target.count():
                    break
        pick(page,key)


def metric_table(page,key):
    return page.locator(f'[data-compare-metric="{key}"]')


def values(page,key):
    return metric_table(page,key).locator('tbody tr').first.locator('td').all_text_contents()[1:]


def verify_charts(page):
    for key in ('ttft90','tpot90'):
        select_metric(page,key)
    for keys, message in [(('CT-0','CT-1'),'同组配对配置'),(('CT-2','CT-3'),'最长序列'),
                          (('CT-4','CT-5'),'SLO 场景不同'),(('CT-0','CT-5'),'测试方法不同')]:
        checked_rows(page,*reversed(keys))
        expect(page.locator('[data-compare-notice]')).to_contain_text(message)
        for key, name, a, b, delta in [('ttft90','TTFT P90',4800,3600,'-25.0%'),('tpot90','TPOT P90',32,28,'-12.5%')]:
            assert values(page,key)==[str(a),str(b),delta]
            expect(metric_table(page,key).locator('.b7better')).to_have_text(str(b))
            label=chart_label(page,key,keys[1])
            label.hover()
            expect(page.locator('.b7-point-tooltip')).to_have_count(0)
            label.focus()
            label.press("Enter")
            assert chart_fields(page)[name]==f'{b:,} ms'
            expect(page.locator("#drawerbody")).to_contain_text(f'{b:,} ms')
            page.keyboard.press("Escape")
            label.click()
            expect(page.locator("#drawerbody")).to_contain_text(name)
            page.keyboard.press("Escape")
            for axis in ("x","y"):
                page.locator(f'[data-chart="cmp-{key}"][data-b7zoom="{axis}"]').press("ArrowRight")
            png=chart_png(page,"cmp-"+key)
            assert png[:8]==bytes.fromhex('89504e470d0a1a0a') and int.from_bytes(png[16:20],'big')>640
    checked_rows(page, 'CT-0','BASE-01','CT-1')
    assert len(values(page,'ttft90'))==3
    assert page.locator('#chart-cmp-ttft90 [data-b7-detail-label]').count()==2
    assert [el.get_attribute("data-b7-point-key") for el in page.locator('#chart-cmp-ttft90 [data-b7-detail-label]').all()]==['CT-0','CT-1']
    checked_rows(page, 'BASE-00','BASE-02')
    expect(page.get_by_text('测试方法不同',exact=False)).to_have_count(0)
    for key in page.evaluate("B7.metrics.slice()"):
        page.locator(f'[data-b7check=metric][data-value="{key}"]').uncheck()
    expect(page.get_by_text('请选择至少一个图表指标')).to_be_visible()
    assert not page.locator('[data-compare-metric]').count()
    print("PASS CT-01/03/04/05/06/08/11/13/14/21/22/24 mixed, paired, W07 and P90",flush=True)


def verify_invalid(page):
    outcomes=page.evaluate("""()=>{
      const rows=v7rows().slice(0,2);
      const saved=B7.metrics;
      B7.metrics=['ttft90'];
      function compare(a,b,phase,output) {
        const chosen=rows.map((r,i)=>({...r,phase:i?'完整PD':phase||'完整PD',output:output??100,ttft90:i?b:a}));
        const node=document.createElement('div'); node.innerHTML=v7compareCharts(chosen);
        return [Array.from(node.querySelector('tbody tr').cells).slice(1).map(x=>x.textContent),
                node.querySelectorAll('.b7better').length,node.querySelectorAll('[data-b7-detail-label]').length];
      }
      try {
        const invalid=[null,' ',false,-1,'oops',Infinity,NaN,'N/A'].map(v=>compare(v,7));
        const scopes=[['纯D',10,'ttft90'],['纯P',10,'tpot90'],['完整PD',1,'tpot90'],['完整PD','1','tpot90']];
        return {invalid,na:scopes.map(([phase,output,key])=>v7compareMetricValue({phase,output,[key]:45},key)),
          missingLength:v7compareMetricValue({phase:'完整PD',output:null,tpot90:8},'tpot90'),
          zero:compare(0,7),endZero:compare(7,0),bothZero:compare(0,0),tie:compare(7,7),overflow:compare(1e-250,1e300),
          empty:compare(null,null),single:compare('0.00',null),
          history:v7compareCharts(rows.map(r=>({...r,r:{}}))).includes('历史测试方法待核')};
      } finally {B7.metrics=saved;}
    }""")
    for table,red,points in outcomes['invalid']:
        assert table[-1]=='—' and red==0 and points==1,(table,red,points)
    assert outcomes['invalid'][-1][0][0]=='不适用'
    assert all(x=={'display':'不适用','value':None} for x in outcomes['na'])
    assert outcomes['missingLength']['value']==8 and outcomes['history']
    for key,expected in {'zero':('—',1,2),'endZero':('-100.0%',1,2),'tie':('0.0%',2,2),
                         'bothZero':('—',2,2),'overflow':('—',1,2),'empty':('—',0,0),'single':('—',0,1)}.items():
        raw,red,points=outcomes[key]
        assert (raw[-1],red,points)==expected,(key,outcomes[key])
    print("PASS CT-09/10/23 isolated invalids, zero, ties, overflow, empty, percentile applicability",flush=True)


def verify_menus(page):
    page.goto(page.url)
    metrics=page.locator('[data-b7check=metric]')
    assert metrics.count()==14
    assert page.evaluate("B7.metrics")==['perout','ttft','tpot']
    menu=lambda key:page.locator(f'details[data-b7menu="{key}"]')
    summary=lambda key:menu(key).locator('summary')
    opened=lambda:page.locator('details.b7multi[open]').evaluate_all("els=>els.map(e=>e.dataset.b7menu)")
    blank=page.locator('#content .lab-page-head h1:text-is("基线对比")')
    names=page.locator('details.b7multi').evaluate_all("els=>els.map(e=>e.dataset.b7menu)")
    assert len(names)==10 and 'prefixRatio' in names and 'prefix' not in names
    for key in names:
        summary(key).click()
        blank.click()
        assert opened()==[]
        summary(key).click()
        point=page.locator(COMPARE).evaluate("""table=>{
          for (const cell of table.querySelectorAll('tbody td')) {
            const r=cell.getBoundingClientRect(), x=r.x+r.width/2, y=r.y+r.height/2;
            if (x>0 && y>0 && x<innerWidth && y<innerHeight && document.elementFromPoint(x,y)===cell) return [x,y];
          }
        }""")
        assert point, key
        page.mouse.click(*point)
        assert opened()==[]
    summary('model').click()
    summary('version').click()
    assert opened()==['version']
    summary('device').press('Enter')
    assert opened()==['device']
    summary('device').press('Space')
    assert not opened()
    summary('prefixRatio').click()
    expect(summary('prefixRatio')).to_contain_text("公共前缀比例")
    options=menu('prefixRatio').locator('input')
    expected=page.evaluate("()=>[...new Set(v7rows().map(r=>r.prefixRatio).filter(Number.isFinite))].sort((a,b)=>a-b).map(String)")
    assert options.evaluate_all("els=>els.map(e=>e.dataset.value)")==expected
    assert '0' in expected and '0.15' in expected and '0.9' in expected
    def option(value):return menu('prefixRatio').locator(f'input[data-value="{value}"]')
    for v in ('0','0.15'):
        option(v).check()
        expect(option(v)).to_be_focused()
        assert opened()==['prefixRatio']
    def validate(values):
        assert page.evaluate("""args=>{
          const shown=v7cmpRows().map(r=>r.key);
          const declared=v7rows().filter(r=>(!args.length||args.includes(String(r.prefixRatio)))&&
            (!B7.compare.model?.length||B7.compare.model.includes(String(r.model)))).map(r=>r.key);
          return JSON.stringify(shown)===JSON.stringify(declared);
        }""",values)
    validate(['0','0.15'])
    assert not page.evaluate("v7cmpRows().some(r=>r.key==='CT-6')")
    option('0.15').uncheck()
    validate(['0'])
    page.keyboard.press('Escape')
    expect(summary('prefixRatio')).to_be_focused()
    assert not opened() and page.evaluate('B7.compare.prefixRatio')==['0']
    summary('model').click()
    menu('model').locator('input').first.check()
    validate(['0'])
    summary('prefixRatio').click()
    menu('prefixRatio').locator('[data-b7=multi-all]').click()
    assert opened()==['prefixRatio'] and page.evaluate('B7.compare.prefixRatio')==expected
    menu('prefixRatio').locator('[data-b7=multi-clear]').click()
    validate([])
    page.locator('[data-b7=compare-reset]').click()
    assert not opened() and page.evaluate('B7.cmpPage')==1
    summary('model').click()
    page.locator('[data-b7=cmp-next]').click()
    assert not opened() and page.evaluate('B7.cmpPage')==2
    summary('model').click()
    page.locator(f'{COMPARE} input[data-b7check=pick]').last.click()
    assert not opened() and page.evaluate('B7.picked.size')==1
    summary('model').click()
    metrics.nth(1).click()
    assert not opened() and page.evaluate('B7.metrics.includes("out")')
    summary('model').click()
    page.locator(f'{COMPARE} button[data-t108-filter="model"]').click()
    assert not opened()
    expect(page.locator('.t108-pop')).to_be_visible()
    page.keyboard.press('Escape')
    expect(page.locator('.t108-pop')).to_have_count(0)
    checked_rows(page,'CT-0','CT-1')
    summary('model').click()
    label=chart_label(page,'ttft','CT-1')
    label.focus()
    label.press('Enter')
    expect(page.locator('#overlay')).to_be_visible()
    assert opened()==['model']
    page.keyboard.press('Escape')
    expect(page.locator('#overlay')).to_be_hidden()
    assert opened()==['model']
    page.keyboard.press('Escape')
    assert not opened()
    summary('model').click()
    label.click()
    assert not opened()
    expect(page.locator('#overlay')).to_be_visible()
    page.keyboard.press('Escape')
    page.evaluate('render()')
    assert not opened() and page.evaluate('B7.picked.size')==2
    summary('model').click()
    page.locator('[data-b7="case-compare"]').click()
    page.locator('[data-b7="goto-compare"]').click()
    assert not opened() and page.evaluate('B7.picked.size')==2
    print("PASS CT-12/27/28/29/30/31/33/34 ten menus, keyboard, outside targets, ratio values and legacy blanks",flush=True)


def main():
    with ExitStack() as stack:
        base=stack.enter_context(running(ThreadingHTTPServer(('127.0.0.1',0),partial(QuietFiles,directory=str(ROOT/'dist')))))
        pw=stack.enter_context(sync_playwright())
        browser=stack.enter_context(pw.chromium.launch(executable_path=os.environ.get('PLAYWRIGHT_CHROMIUM_EXECUTABLE')))
        context=stack.enter_context(browser.new_context(viewport={'width':1580,'height':980},accept_downloads=True))
        context.add_init_script("if(!localStorage.getItem("+json.dumps(STORAGE)+"))localStorage.setItem("+json.dumps(STORAGE)+","+json.dumps(json.dumps(fixture()))+");")
        page=context.new_page()
        page.set_default_timeout(8000)
        errors=[]
        page.on("pageerror",lambda exc:errors.append(str(exc)))
        page.goto(base+'/?view=compare')
        before=page.evaluate('localStorage.getItem(STORAGE)')
        verify_charts(page)
        verify_invalid(page)
        verify_menus(page)
        assert page.evaluate('localStorage.getItem(STORAGE)')==before and not errors,errors


if __name__=='__main__':
    main()
