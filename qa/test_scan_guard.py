"""Check complete scan selection and local drafts across a same-origin rollback."""
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from wsgiref.simple_server import make_server

from playwright.sync_api import sync_playwright
from test_workload_catalog import choose_cases

from test_w07_defaults import change
from test_workload_catalog import ROOT, QuietWSGI, WorkspaceStore, make_app, running, wizard


def verify(browser, rollback, store):
    apps = [make_app(store, tree / 'dist') for tree in (ROOT, rollback)]
    active = 0

    def dispatch(env, start):
        return apps[active](env, start)

    with running(make_server('127.0.0.1', 0, dispatch, handler_class=QuietWSGI)) as url:
        page = browser.new_page()
        page.set_default_timeout(15000)
        errors = []
        page.on('pageerror', lambda error: errors.append(str(error)))
        get, loc = page.evaluate, page.locator

        def hit(action, key=None):
            wizard(page, action, key)

        def button(action):
            return loc(f'#drawerfoot [data-v6="{action}"]')

        def add_c05():
            hit('jump', 1)
            loc('[data-v6c=source][data-key=C05]').check()
            hit('jump', 4)
            hit('next')

        page.goto(url + '/?view=design')
        choose_cases(page,'C03','C11')
        for _ in range(3):
            hit('next')
        hit('choose-mode', 'slo')
        hit('next')
        original = get('W')
        assert len(original['rows']) == 16
        for removed, deselect in [(1, False), (8, True), (8, False)]:
            get('d=>{W=clone(d);saveDraft();render()}', original)
            for uid in get("W.rows.filter(r=>r.case_id==='C11').map(r=>r.uid)")[:removed]:
                loc(f'[data-v6c=exec][data-key="{uid}"]').first.check()
            hit('row-delete')
            button('commit-plan').click()
            if deselect:
                hit('jump', 1)
                loc('[data-v6c=source][data-key=C11]').uncheck()
                loc('[data-v6c=source][data-key=C05]').check()
                hit('jump', 4)
                hit('next')
            else:
                if removed == 8:
                    # Simulate an old draft that lost both the group and its requirement.
                    get("()=>{for(const [k,e] of Object.entries(W.scanRequirements))"
                        "if(e.id==='C11')delete W.scanRequirements[k];saveDraft()}")
                    page.reload()
                    assert get("formalValidation(W.rows,W).errors.some(s=>s.includes('C11'))")
                    add_c05()
                    assert not button('regen-now').count()
                    button('close6').click()
                    assert get('!W.pendingPlan && W.rows.length===8')
                add_c05()
                if removed == 8:
                    button('commit-plan').click()
                    assert get('W.rows.length===8')
            button('regen-now').click()
            hit('next')
            if removed == 1:
                assert get("W.step===5&&formalValidation(W.rows,W).errors.some(s=>s.includes('7/8'))")
            elif deselect:
                assert get("W.step===6&&W.rows.length===16&&!W.rows.some(r=>r.case_id==='C11')")
            else:
                assert get('W.step===6&&W.rows.length===24')
        hit('next')
        hit('create-suite')
        assert get('W.generated.length===2')
        saved = store.get(admin=True)['workspace']['suites']
        assert len(saved) == 2
        for s in saved:
            ids = sorted(e['id'] for e in s['profile']['scanRequirements'].values())
            assert ids == ['C03', 'C05', 'C11']
            assert all(sum(r['case_id'] == key for r in s['rows']) == 8 for key in ids)
        page.close()
        print('PASS partial, explicitly removed and missing groups, old drafts and dual-path freeze')

        page = browser.new_page()
        page.set_default_timeout(15000)
        page.on('pageerror', lambda error: errors.append(str(error)))
        get, loc = page.evaluate, page.locator
        page.goto(url + '/?view=design')
        choose_cases(page,'C03','C11')
        for _ in range(4):
            hit('next')
        change(page, '[data-edit=data_num][data-id="1"]', 197)
        add_c05()
        button('regen-now').click()
        hit('jump', 1)
        loc('[data-v6c=source][data-key=C11]').uncheck()
        hit('jump', 4)
        pending = get('W.pendingPlan')
        assert pending and get('W.rows.length===3')
        active = 1
        page.reload()
        assert get('W.pendingPlan') == pending
        get('stepMove(5)')
        if loc('#content [data-v6=next]').count():
            # A rollback with the draft preview can still read and preview the plan.
            hit('next')
            assert button('regen-now').is_visible()
        else:
            assert '新版' in loc('#content').inner_text()
        assert get('W.step===4&&!profileFromDraft().pendingPlan&&!profileFromDraft().editedFields')
        assert get('formalValidation(W.rows,W).errors.length>0')
        active = 0
        page.reload()
        assert get('W.pendingPlan') == pending
        hit('next')
        button('regen-now').click()
        assert get("W.rows.length===2&&W.rows[0].data_num==197&&!W.rows.some(r=>r.case_id==='C11')")
        hit('next')
        hit('next')
        hit('create-suite')
        assert get('W.generated.length===2')
        saved = store.get(admin=True)['workspace']['suites']
        assert len(saved) == 4 and not errors, errors
        assert all(not {'pendingPlan', 'editedFields'}.intersection(s['profile']) for s in saved)
        page.close()
        print('PASS compatible rollback, pending draft, manual N, re-upgrade and clean profiles')


if __name__ == '__main__':
    with TemporaryDirectory() as tmp, sync_playwright() as pw, pw.chromium.launch(
            executable_path=os.environ.get('PLAYWRIGHT_CHROMIUM_EXECUTABLE')) as browser:
        verify(browser, Path(sys.argv[1]), WorkspaceStore(Path(tmp) / 'scan.sqlite'))
