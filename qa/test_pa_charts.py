"""Isolated performance-analysis regression for chart layout and group identifiers."""
import argparse
from functools import partial
from http.server import ThreadingHTTPServer
import json
import os
from pathlib import Path
from playwright.sync_api import sync_playwright, expect
from test_pa_browser import ROOT, STORAGE, QuietFiles, fixture, running


def check_views(p, screens):
    p.locator('#pa-summary table').wait_for()
    original = p.evaluate('key=>localStorage.getItem(key)', STORAGE)
    assert p.locator('[data-check]:checked').count() == 0
    assert p.is_checked('[data-pa=sync]')
    # Only the in-memory read projection changes. Use the real grouping and analysis functions.
    p.evaluate("""() => {
        const seed=paCache.points[0];
        const rows=[
          [0,4,30,1.502,3.736,17.6,8274.549],[0,4,32,1.63,4.25,17.8,8915.2],
          [0,4,96,4.059,6.163,20.4,22356.4],[0,4,320,5.8262,55.289,28.8,32087.672],
          [0,9,64,3.1,4.8,20.4,17055.2],[0,9,100,4.4431,3.54,21.9,24457.7],
          [0,4,32,.8735,13.151,25.3,1817.031],[1,10,96,.9472,74.37,27.1,3910.214],
          [1,4,32,.6505,25.897,27.3,2686],[0,10,64,2.7119,7.153,19.5,14936]
        ];
        paCache.points=rows.map(([m,nc,c,qps,ttft,tpot90,pertotal],i)=>({...seed,
          model:m?'DeepSeek-V4-Flash':'DeepSeek-V4.1-Flash',version:m?'0.21.0':'0.30.0',
          id:'qa-point-'+i,runId:'qa-run-'+i,c,n:nc*c,qps,ttft90:1000*ttft,tpot90,pertotal,
          input:i===6?65536:131072,output:1024,prefix:.9,g:1,rate:0,prefixTest:true,dataset:'prefix_cache'
        }));
        paRefreshGroups();
    }""")
    assert p.evaluate('paAll.length') == 6
    names = p.locator('td[data-k=model]').all_inner_texts()
    assert set(names) == {'DeepSeek-V4-Flash','DeepSeek-V4.1-Flash'}
    p.locator('[data-pa-column=model]').click()
    assert not p.locator('#pag-lo').count()
    p.uncheck('#pag-checkopts')
    p.check('[data-opt="DeepSeek-V4-Flash"]')
    p.click('#pag-apply')
    assert p.locator('td[data-k=model]').all_inner_texts() == ['DeepSeek-V4-Flash']*2
    p.click('#pag-clear')
    p.click('[data-sort=model]')
    grip = p.locator('[data-size=model]')
    header = p.locator('th[data-k=model]')
    old = header.bounding_box()['width']
    grip.press('ArrowRight')
    assert header.bounding_box()['width'] > old
    p.click('#pag-widths')
    p.click('#pag-order')
    p.locator('#pag-sheet').evaluate('el=>el.scrollLeft=200')
    assert abs(header.bounding_box()['x']-p.locator('#pag-sheet').bounding_box()['x']-55)<2
    p.locator('#pag-sheet').evaluate('el=>el.scrollLeft=0')
    p.click('[data-pa=all]')
    assert p.evaluate('paActive.length') == 6
    assert p.locator('.pa-legend').count() == 1
    assert p.locator('[data-pa-key]').count() == 6
    assert p.locator('.pa-captions').count() == 4
    assert 'DeepSeek' not in ''.join(p.locator('.pa-captions').all_inner_texts())
    assert p.locator('.pa-grid [data-pa-dot]').count() == 40
    assert p.locator('.pa-grid [data-pa-band]').count() >= 2
    assert len(set(p.locator('.pa-keys .pa-symbol').all_text_contents())) == 6
    keys = p.locator('[data-pa-key]')
    keys.first.click()
    p.mouse.move(0,0)
    assert p.locator('.pa-grid [data-pa-series]:not(.pa-muted)').count() == 4
    p.click('[data-pa-unlock]')
    p.click('[data-pa-peaks]')
    assert '5.8262' in p.locator('.pa-legend').inner_text()
    p.click('[data-pa-peaks]')
    print('PASS model column, combined legend, highlight and QPS peak details')

    def snap(name):
        if screens:
            screens.mkdir(parents=True,exist_ok=True)
            p.screenshot(path=screens/(name+'.png'), animations='disabled')

    def align_page():
        p.evaluate("""() => {
          const r=document.querySelector('.pa-rules'), head=document.querySelector('#pa-plots').previousElementSibling;
          window.scrollBy(0,head.getBoundingClientRect().top-r.offsetHeight-document.querySelector('.topbar').offsetHeight-10);
          document.activeElement.blur();
        }""")
        p.mouse.move(0,0)

    def read():
        p.evaluate('()=>new Promise(r=>requestAnimationFrame(()=>requestAnimationFrame(()=>r())))')
        return p.locator('.pa-grid .pa-chart').evaluate_all("""els=>els.map(el=>{
            const pan=el.querySelector('.pa-pan'), b=pan.getBoundingClientRect();
            const ticks=[...el.querySelectorAll('.pa-tick')], rects=ticks.map(t=>t.getBoundingClientRect());
            const zero=el.querySelector('.pa-canvas').getBoundingClientRect().x;
            const coord=r=>Math.round((r.x+r.width/2-zero)*10)/10;
            return {zoom:[...el.querySelectorAll('output')].map(x=>x.textContent),
              ticks:ticks.map(t=>t.textContent),centres:rects.map(coord),
              points:[...el.querySelectorAll('[data-pa-dot]')].map(t=>coord(t.getBoundingClientRect())),
              visible:ticks.filter((_,i)=>rects[i].left>=b.left&&rects[i].right<=b.right).map(t=>t.textContent),
              overlap:rects.some((r,i)=>rects.slice(i+1).some(s=>r.right>s.left&&s.right>r.left&&r.top<s.bottom&&s.top<r.bottom)),
              left:pan.scrollLeft,axis:el.querySelector('.pa-y').textContent};
        })""")

    def aligned(rows):
        assert len(rows)==4
        for row in rows:
            assert row['ticks']==['30','32','64','96','100','320'] and not row['overlap'],row
            assert all(abs(a-b)<1 for a,b in zip(rows[0]['centres'],row['centres'])),rows
            assert all(abs(a-b)<1 for a,b in zip(rows[0]['points'],row['points'])),rows
            assert len(row['points'])==10 and row['zoom']==rows[0]['zoom']
            c=row['centres']
            assert abs((c[4]-c[3])-(c[-1]-c[0])*4/290)<1
        assert len({row['axis'] for row in rows})==4

    def slider(i,axis):
        return p.locator('.pa-grid [data-pa-zoom='+axis+']').nth(i)

    def set_axis(i,axis,value):
        slider(i,axis).evaluate("(el,v)=>{el.value=v;el.dispatchEvent(new Event('input',{bubbles:true}))}",value)

    def drag(loc):
        loc.evaluate("el=>el.scrollIntoView({block:'center'})")
        r=loc.bounding_box()
        p.mouse.move(r['x']+7,r['y']+r['height']/2)
        p.mouse.down()
        p.mouse.move(r['x']+r['width']-2,r['y']+r['height']/2,steps=10)
        p.mouse.up()
        assert abs(loc.bounding_box()['y']-r['y'])<2

    def centre(i):
        p.locator('.pa-grid .pa-pan').nth(i).evaluate("""el=>{
          const [r,s]=[...el.querySelectorAll('.pa-tick')].slice(3,5).map(t=>t.getBoundingClientRect());
          el.scrollLeft+=(r.x+r.right+s.x+s.right)/4-el.getBoundingClientRect().x-el.clientWidth/2;
        }""")

    snap('01-model')
    align_page()
    initial=read()
    aligned(initial)
    snap('02-default')
    drag(slider(1,'x'))
    wide=read()
    aligned(wide)
    assert wide[0]['zoom']==['1600%','100%']
    area=p.locator('.pa-grid .pa-pan').first
    area.evaluate("el=>el.scrollIntoView({block:'center'})")
    rect=area.bounding_box()
    x,y=rect['x']+210,rect['y']+43
    p.mouse.move(x,y)
    p.mouse.down()
    p.mouse.move(x-120,y,steps=7)
    p.mouse.up()
    shifted=read()
    aligned(shifted)
    assert shifted[0]['left']>=115
    track = p.locator('.pa-grid .pa-scroll-track')
    if track.count():
        track.first.click()
        moved = read()
        assert moved[0]['left'] > 1000
        aligned(moved)
    centre(3)
    drag(slider(2,'y'))
    tall=read()
    aligned(tall)
    assert all(r['visible']==['96','100'] and r['zoom']==['1600%','180%'] for r in tall)
    assert [r['axis'] for r in tall]==[r['axis'] for r in initial]
    p.locator('.pa-grid [data-pa-reset]').last.click()
    assert read()==initial
    set_axis(0,'x',16)
    set_axis(2,'y',120)
    align_page()
    snap('03-30-32')
    centre(0)
    shared=read()
    aligned(shared)
    snap('04-96-100')
    p.uncheck('[data-pa=sync]')
    assert read()==shared
    set_axis(0,'x',18)
    set_axis(0,'y',160)
    p.locator('.pa-grid [data-pa-reset]').nth(1).click()
    single=read()
    assert single[2:]==shared[2:] and single[1]==initial[1] and single[0]['zoom']==['1200%','160%']
    snap('05-unlinked')
    area.evaluate("el=>el.scrollLeft=0")
    assert read()[0]['left']==0
    centre(0)
    assert read()[0]['visible']==['96','100']
    p.check('[data-pa=sync]')
    synced=read()
    aligned(synced)
    assert synced[0]['zoom']==['1200%','160%'] and synced[0]['visible']==['96','100'],synced[0]
    p.click('[data-pa=table]')
    p.click('[data-pa=chart]')
    assert read()==synced
    p.locator('[data-pa-open]').last.click()
    p.locator('dialog[open] [data-pa-zoom=y]').press('Home')
    p.locator('dialog[open] [data-pa-dot][data-level="96"]').first.focus()
    assert p.locator('dialog[open] .pa-big-tip').is_visible()
    p.locator('dialog[open] [data-pa-close]').click()
    assert all(row['zoom']==['1200%','70%'] for row in read())
    print('PASS four-panel zoom, pan, reset, retained independent views, re-link and expanded view')
    p.locator('.pa-grid [data-pa-reset]').first.click()
    for w in (390,768,961,1070,1280,1440,1920):
        p.set_viewport_size({'width':w,'height':900})
        for value in (0,2,10,14,16,19):
            set_axis(0,'x',value)
            rows=read()
            aligned(rows)
            assert p.evaluate('document.documentElement.scrollWidth<=innerWidth'),w
        centre(1)
        rows=read()
        aligned(rows)
        assert all(row['visible']==['96','100'] for row in rows),rows
    p.set_viewport_size({'width':1280,'height':1120})
    p.uncheck('[data-pa=sync]')
    p.select_option('[data-pa=metric3]','qps')
    set_axis(3,'x',2)
    assert slider(0,'x').get_attribute('aria-valuetext')=='1600%'
    assert slider(3,'x').get_attribute('aria-valuetext')=='100%'
    p.click('[data-pa=reset]')
    assert p.is_checked('[data-pa=sync]') and not p.locator('.pa-chart').count()
    assert original==p.evaluate('key=>localStorage.getItem(key)', STORAGE)
    print('PASS seven widths, six scale steps, 30/32 and 96/100, no workspace writes')


def check_numbered_curves(page):
    original = page.evaluate('key=>localStorage.getItem(key)', STORAGE)
    page.evaluate("""() => {
        const seed=paCache.points[0];
        paCache.points=Array.from({length:68},(_,i)=>{
            const model='QA-series-'+String(i).padStart(2,'0');
            return (i===67?[64]:[32,64]).map(c=>({
                ...seed, model, id:model+'-'+c, runId:model+'-'+c, c, n:c*4,
                qps:i+1+c/10, ttft90:(i+1)*100+c, tpot90:i+1+c/10, pertotal:(i+1)*c,
            }));
        }).flat();
        paRefreshGroups();
    }""")
    page.locator('#pag-master').check()

    def legend():
        return page.locator('.pa-legend [data-pa-key]').evaluate_all("""entries=>Object.fromEntries(entries.map(entry=>[
            entry.querySelector('strong').textContent, [
                entry.dataset.paNumber, entry.querySelector('.pa-symbol').textContent,
                entry.querySelector('.pa-key-line').style.color, entry.querySelector('.pa-key-line').style.borderTopStyle
            ]
        ]))""")

    original_styles = legend()
    assert len(original_styles) == 68
    assert len({values[0] for values in original_styles.values()}) == 68
    assert len({tuple(values[1:]) for values in original_styles.values()}) == 68
    by_number = {values[0]: values[1:] for values in original_styles.values()}
    assert by_number['#01'][:2] == by_number['#49'][:2]
    assert by_number['#01'][2] == 'solid' and by_number['#49'][2] == 'dashed'
    dashes = page.locator('.pa-grid [data-pa-series][data-pa-number="#49"]')
    assert dashes.count() == 4
    assert dashes.evaluate_all('paths=>paths.every(path=>path.getAttribute("stroke-dasharray")==="8 4")')

    page.click('[data-sort=model]')
    page.click('[data-sort=model]')
    assert legend() == original_styles
    single = 'QA-series-67'
    number = original_styles[single][0]
    row = page.locator('#pa-groups-v2 tbody tr').filter(has_text=single)
    row.locator('[data-check]').uncheck()
    assert single not in legend()
    row.locator('[data-check]').check()
    assert legend() == original_styles

    page.click('[data-pa-column=model]')
    page.uncheck('#pag-checkopts')
    page.check('[data-opt="'+single+'"]')
    page.click('#pag-apply')
    assert legend() == {single: original_styles[single]}
    page.locator('.pa-grid [data-pa-zoom=x]').first.press('End')
    assert page.locator('.pa-grid .pa-value[data-pa-number="'+number+'"]').count() == 4
    page.locator('.pa-grid [data-pa-open]').last.click()
    dialog = page.locator('dialog[open]')
    dot = dialog.locator('[data-pa-dot][data-pa-number="'+number+'"]')
    dot.focus()
    expect(dialog.locator('.pa-big-tip')).to_contain_text('工况 '+number)
    expect(dialog.locator('.pa-value[data-pa-number="'+number+'"]')).to_contain_text(number)
    dialog.locator('[data-pa-close]').click()
    page.click('#pag-clear')
    assert legend() == original_styles
    assert original == page.evaluate('key=>localStorage.getItem(key)', STORAGE)
    print('PASS 68 unique chart styles and numbers, stable sorting, filtering, reselection, zoom and single-point labels')


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--screens', type=Path)
    args=parser.parse_args()
    handler=partial(QuietFiles,directory=str(ROOT/'dist'))
    with running(ThreadingHTTPServer(('127.0.0.1',0),handler)) as base, sync_playwright() as pw:
        browser=pw.chromium.launch(executable_path=os.environ.get('PLAYWRIGHT_CHROMIUM_EXECUTABLE'))
        ctx=browser.new_context(viewport={'width':1280,'height':1120})
        ctx.add_init_script('localStorage.setItem('+json.dumps(STORAGE)+','+json.dumps(json.dumps(fixture()))+');')
        p=ctx.new_page()
        p.set_default_timeout(5500)
        errors=[]
        p.on('pageerror',lambda exc:errors.append(str(exc)))
        p.goto(base+'/index.html?view=performanceAnalysis')
        check_views(p,args.screens)
        check_numbered_curves(p)
        assert not errors,errors
        browser.close()


if __name__=='__main__':
    main()
