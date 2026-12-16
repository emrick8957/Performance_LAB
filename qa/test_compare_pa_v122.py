"""V1.1.22. Synthetic published records only, served on a temporary loopback port."""
import argparse
import csv
import io
import json
import os
import zipfile
from functools import partial
from http.server import ThreadingHTTPServer
from pathlib import Path

from playwright.sync_api import expect, sync_playwright
from test_baseline_query_fields import STORAGE, chart_fields, chart_png, fixture_pair, pick
from test_pa_browser import QuietFiles, ROOT, running
from test_prefix_ratio import download_bytes


def sample(compare, count=4):
    data = dict(version=6, seq=0, suites=[], results=[], imports=[], draft=None, trash=[], audit=[])
    # The two supplied screenshots identify G and N/C but do not show C.
    # Deliberately vary C independently to catch G being used as the axis.
    loads = [(8, 12), (16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (80, 80), (96, 100), (32, 40)]
    if compare:
        loads = [(0, 32)] * count
    for i, (g, c) in enumerate(loads):
        n = 128 if compare else (4 if i == 8 else 10) * c
        suite, run = fixture_pair('QA-' + str(i), g, total=n)
        model = 'DeepSeek-V4.1-Flash'
        if compare and i == 0:
            model = 'DeepSeek-V4-Flash'
        if compare and i == 3:
            model = '多语言模型 <test> ' + 'LongName-' * 12
        suite['profile'].update(model=model, device='Atlas 800I A3', cards=32, pcards=24, dcards=8, p=3, d=1,
                                version='0.21.0' if compare and not i else '0.30.0',
                                weights='qa', parallel='qa', tokenizer='qa')
        suite['rows'][0].update(concurrency=c, prefix_ratio=0 if compare else .3, prefix_test=not compare,
                                dataset_type='normal' if compare else 'prefix_cache', dp=1, enable_think=False,
                                seed=0, repeat=1)
        run['values'].update(max_concurrency=c, qps=1 + i / 10, ttft_avg=[2987.8, 2032.3, None, 2400][i % 4],
                             tpot_avg=25.8 if not i else 16.3, e2e_tps_per_card=38+3*i, ttft_p90=2900+i, tpot_p90=32)
        if compare and count > 4:
            run['values']['ttft_avg'] = 1000 + i
        run.update(published=True, metricProvenance={k: {'type':'原始导入','field':k} for k in run['values']})
        data['suites'].append(suite)
        data['results'].append(run)
    return data


def shot(page, folder, name):
    if folder:
        folder.mkdir(parents=True, exist_ok=True)
        page.screenshot(path=folder/(name+'.png'), animations='disabled')


def analysis(p, screens):
    p.locator('#pa-summary table').wait_for()
    def empty():
        assert p.evaluate('!paActive.length && !paState.chosen.size && !paRows().length && !paPlans.length')
        assert p.locator('#pa-groups-v2 :checked,#pa-plots svg,[data-pa-export]:enabled').count() == 0, p.locator(
            '#pa-groups-v2 :checked,#pa-plots svg,[data-pa-export]:enabled').evaluate_all('els=>els.map(e=>e.outerHTML.slice(0,150))')
    empty()
    assert p.evaluate('paAll.map(g=>[g.points.length,g.buckets.size,g.grade])') == [[8,8,'B'],[1,1,'B']], \
        p.evaluate('paAll.map(g=>[g.issues,g.points.map(p=>p.g)])')
    detail = p.get_by_role('button',name='前缀数量 8 种，查看分组明细')
    shot(p, screens, '01-empty')
    detail.click()
    expect(p.locator('.pa-levels tbody tr')).to_have_count(8)
    assert p.locator('.pa-levels tbody tr').first.locator('td').all_text_contents()[1:5] == ['8','120','12','10']
    shot(p, screens, '02-levels')
    p.keyboard.press('Escape')
    expect(detail).to_be_focused()
    empty()
    p.click('[data-pa=multiOnly]')
    assert p.evaluate('paActive.length===1 && paRows().length===8 && paActive[0].intervals.length===7 && !paPlans.length')
    assert '前缀数量变化' in p.locator('#pa-scope-note').inner_text()
    p.click('[data-pa-column=g]')
    p.uncheck('#pag-checkopts')
    p.check('[data-opt="8"]')
    p.click('#pag-apply')
    assert p.locator('[data-check]').count() == 1 and p.evaluate('paRows().length') == 8
    p.click('#pag-clear')
    p.locator('#pa-plots').scroll_into_view_if_needed()
    shot(p, screens, '03-curve')
    for kind, count in [('summary',1),('raw',8),('intervals',7)]:
        button = p.locator('[data-pa-export='+kind+']')
        content = download_bytes(p, lambda:button.evaluate("b=>b.click()"))
        rows = list(csv.DictReader(io.StringIO(content.decode('utf-8-sig'))))
        assert len(rows) == count and all(r['算法']=='PA-ALG-3' and '趋势' in r['前缀数量分组'] for r in rows)
        if kind=='raw':
            assert sorted(int(r['分析前缀数量']) for r in rows)==[8,16,24,32,48,64,80,96]
        if kind=='intervals':
            assert rows[0]['左前缀数量']=='8' and rows[0]['左档']=='12'
    p.click('[data-pa=all]')
    assert p.evaluate('paRows().length')==9
    p.locator('.pa-advanced > summary').click()
    p.check('[data-pa=strict]')
    empty()
    assert p.evaluate('paAll.length')==9
    p.click('[data-pa=all]')
    p.click('[data-pa=reset]')
    empty()
    p.click('[data-pa=all]')
    p.select_option('[data-pa=axis]','rate')
    empty()
    p.select_option('[data-pa=axis]','c')
    p.click('[data-pa=multiOnly]')
    menu=p.locator('.pa-menu').first
    menu.locator('summary').click()
    menu.locator('input').first.check()
    empty()
    p.keyboard.press('Escape')
    p.click('[data-pa=multiOnly]')
    p.click('[data-view=compare]')
    p.wait_for_url('**view=compare')
    p.go_back()
    p.locator('#pa-summary table').wait_for()
    empty()
    print('PASS 9 records, 2 groups, 8 distinct C, G drill-down and filtering, export, strict mode and empty entry')


def comparison(p, screens):
    pick(p,'QA-0')
    pick(p,'QA-1')
    table=p.locator('[data-compare-metric=ttft]')
    expect(table.locator('tbody tr')).to_have_count(2)
    header=table.locator('[data-b7-heading]').first
    assert header.locator('span').all_text_contents()==[
        '#1 DeepSeek-V4-Flash','Atlas 800I A3 0.21.0 · MA','16K/1K · 0 · 128/32 · 0 · 32 · 3/1']
    assert header.locator('span').first.evaluate('e=>getComputedStyle(e).fontSize')=='12.5px'
    assert '数据性质' not in table.inner_text()
    assert '-32.0%' in table.inner_text()
    svg=p.locator('#chart-cmp-ttft svg')
    for width in (1440,1085,961):
        p.set_viewport_size(dict(width=width,height=900))
        table.evaluate("e=>window.scrollBy(0,e.getBoundingClientRect().top-136)")
        expect(svg).to_be_visible()
        p.wait_for_function("""()=>{const el=document.querySelector('#chart-cmp-ttft');return el.clientWidth===+el.dataset.plotWidth}""")
        assert p.evaluate('document.documentElement.scrollWidth<=innerWidth')
        assert header.evaluate('e=>e.clientHeight>=48 && e.scrollHeight<=e.clientHeight+1')
        shot(p,screens,'04-compare-'+str(width))
    for el in [header,svg.locator('rect[data-b7-point]').first,svg.locator('[data-b7-detail-label]').first]:
        el.click()
        expect(p.locator('#drawerhead h2')).to_have_text('#1 DeepSeek-V4-Flash')
        fields=chart_fields(p)
        assert fields['P / D 实例数']=='3/1' and '数据性质 / 验收' in fields
        shot(p,screens,'05-detail')
        p.keyboard.press('Escape')
    initial_id=table.get_attribute('data-t108-id')
    assert initial_id != p.locator('[data-compare-metric=tpot]').get_attribute('data-t108-id')
    pick(p,'QA-2')
    assert table.get_attribute('data-t108-id') != initial_id
    pick(p,'QA-3')
    # A missing TTFT must not shift the subsequent column's Run link.
    assert svg.locator('[data-b7-detail-label]').count()==3
    table.locator('[data-b7-heading]').nth(2).click()
    expect(p.locator('#drawerhead h2')).to_have_text('#3 DeepSeek-V4.1-Flash')
    assert '#3 DeepSeek-V4.1-Flash' not in p.locator('#drawerbody').inner_text()
    assert 'ms' not in chart_fields(p)['TTFT平均']
    p.keyboard.press('Escape')
    table.locator('[data-b7-heading]').last.press('Enter')
    assert '#4 多语言模型 <test>' in p.locator('#drawerhead').inner_text()
    assert not p.locator('test').count()
    p.keyboard.press('Escape')
    for zoom in (80,100,180):
        p.locator('[data-b7zoom=x][data-chart=cmp-ttft]').evaluate(
            "(e,x)=>{e.value=x;e.dispatchEvent(new Event('input',{bubbles:true}))}",zoom)
        assert svg.evaluate("""s=>Array.from(s.querySelectorAll('[data-b7-detail-label]')).every(g=>{
          const r=g.querySelector('rect').getBBox();
          return !g.textContent.includes('…') && Array.from(g.querySelectorAll('text')).every(t=>{
            const b=t.getBBox();return b.x>=r.x && b.x+b.width<=r.x+r.width && b.y+b.height<=s.viewBox.baseVal.height;
          })
        })""")
        png=chart_png(p,'cmp-ttft')
        assert int.from_bytes(png[16:20],'big')==2*int(svg.get_attribute('width'))
        assert int.from_bytes(png[20:24],'big')==2*int(svg.get_attribute('height'))
    print('PASS model and parameters, linked details, missing values, 3 widths, long names and zoomed PNG')


def wide_comparison(page, screens):
    page.set_default_timeout(25000)
    svg = page.locator('#chart-cmp-ttft svg')
    export = page.locator('[data-b7="png"][data-key="cmp-ttft"]')

    def zoom(axis, value):
        slider = page.locator(f'[data-chart="cmp-ttft"][data-b7zoom="{axis}"]')
        slider.evaluate("(e,v)=>{e.value=v;e.dispatchEvent(new Event('input',{bubbles:true}))}", value)

    def check_png(data):
        assert data.startswith(bytes.fromhex('89504e470d0a1a0a'))
        width, height = (int.from_bytes(data[i:i+4], 'big') for i in (16, 20))
        assert 0 < max(width, height) <= 16384 and 0 < width * height <= 32000000

    for count, percent in [(50, 100), (100, 120), (150, 100)]:
        if count > 50:
            page.click('[data-b7="cmp-next"]')
        page.click('[data-b7="cmp-select-page"]')
        zoom('x', percent)
        keys = svg.locator('rect[data-b7-point]').evaluate_all('bars=>bars.map(b=>b.dataset.b7PointKey)')
        assert len(keys) == count
        check_png(chart_png(page, 'cmp-ttft'))
        assert svg.evaluate("""svg => {
            const [page] = comparePngPages(svg);
            const labels = s => Array.from(s.querySelectorAll('[data-b7-detail-label]'),
                g => [g.dataset.b7PointKey, g.textContent]);
            const axes = s => Array.from(s.querySelectorAll(':scope > text'), t => t.textContent);
            return JSON.stringify(labels(page)) === JSON.stringify(labels(svg))
                && page.children.length > 1
                && Array.from(page.children).every(row=>JSON.stringify(axes(row)) === JSON.stringify(axes(svg)));
        }""")

    zoom('x', 180)
    zoom('y', 180)
    with zipfile.ZipFile(io.BytesIO(chart_png(page, 'cmp-ttft'))) as archive:
        names = archive.namelist()
        assert len(names) > 1 and names == sorted(names)
        for name in names:
            check_png(archive.read(name))
        assert svg.evaluate("""svg=>comparePngPages(svg).flatMap(p=>
            Array.from(p.querySelectorAll('rect[data-b7-point]'), bar=>bar.dataset.b7PointKey))""") == keys

    # A failed last page must not trigger a partial download or a success message.
    downloads = []
    page.on('download', lambda dl: downloads.append(dl))
    page.evaluate("""() => {
        const encode = HTMLCanvasElement.prototype.toBlob;
        let calls = 0;
        HTMLCanvasElement.prototype.toBlob = function(callback, type) {
            if (++calls === 2) return callback(null);
            return encode.call(this, callback, type);
        };
    }""")
    export.click()
    expect(page.locator('#toast.on')).to_contain_text('导出失败', timeout=20000)
    assert not downloads
    print('PASS wide comparison PNG, ordered labels, shared axes, paged ZIP and encoding failure')


def main(screens):
    with running(ThreadingHTTPServer(('127.0.0.1',0),partial(QuietFiles,directory=str(ROOT/'dist')))) as base, sync_playwright() as pw:
        browser=pw.chromium.launch(executable_path=os.environ.get('PLAYWRIGHT_CHROMIUM_EXECUTABLE'))
        for view,verify in [('performanceAnalysis',analysis),('compare',comparison),('compare',wide_comparison)]:
            ctx=browser.new_context(accept_downloads=True,viewport={'width':1440,'height':920})
            data=json.dumps(sample(view=='compare', 150 if verify is wide_comparison else 4),ensure_ascii=False)
            ctx.add_init_script('if(!localStorage.getItem('+json.dumps(STORAGE)+'))localStorage.setItem('+json.dumps(STORAGE)+','+json.dumps(data)+');')
            p=ctx.new_page()
            errors=[]
            p.on('pageerror',lambda exc:errors.append(str(exc)))
            p.set_default_timeout(6500)
            p.goto(base+'/index.html?view='+view)
            before=p.evaluate('localStorage.getItem(STORAGE)')
            verify(p,screens)
            assert p.evaluate('localStorage.getItem(STORAGE)')==before and not errors, errors
            ctx.close()
        browser.close()


if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('--screens',type=Path)
    main(parser.parse_args().screens)
