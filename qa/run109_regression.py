"""Run the current regression groups and write results under qa/output."""

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import subprocess
import sys

QA_DIR = Path(__file__).resolve().parent
RESULTS = QA_DIR / 'output' / 'v109_regression'
GROUPS = (
    ('table_e2e', 'test108_e2e.py'),
    ('table_scope', 'test108_scope.py'),
    ('table_editor', 'test108_editor.py'),
    ('release', 'test107_release.py'),
    ('fixed', 'test107_fixed.py'),
    ('revision', 'test105_revision.py'),
    ('edges', 'test105_edges.py'),
    ('lifecycle', 'test103_lifecycle.py'),
    ('final_invalidation', 'test103_final_invalidation.py'),
    *(('w07_' + mode, 'test106_max_sequence.py', mode)
      for mode in ('fixed', 'final', 'probe', 'slo', 'rate', 'd', 'edges')),
)


def run(group):
    name, script, *args = group
    with (RESULTS / f'{name}.log').open('wb') as log:
        try:
            result = subprocess.run(
                [sys.executable, '-X', 'utf8', '-u', str(QA_DIR / script), *args],
                cwd=QA_DIR.parent, stdout=log, stderr=subprocess.STDOUT, timeout=150,
            )
            code = result.returncode
        except subprocess.TimeoutExpired:
            log.write(b'\nTimed out after 150 seconds.\n')
            code = 124
    (RESULTS / f'{name}.status').write_text(f'{code}\n', encoding='utf-8')
    print(f'{name}: {code}', flush=True)
    return code


def main():
    required = {group[1] for group in GROUPS} | {'test103_unified_table.py'}
    missing = sorted(name for name in required if not (QA_DIR / name).is_file())
    if missing:
        print('Missing local QA scripts. See README.md: ' + ', '.join(missing), file=sys.stderr)
        return 1

    RESULTS.mkdir(parents=True, exist_ok=True)
    with ThreadPoolExecutor(max_workers=2) as workers:
        results = dict(zip((group[0] for group in GROUPS), workers.map(run, GROUPS)))
    if results['final_invalidation'] == 0:
        results['unified'] = run(('unified', 'test103_unified_table.py'))
        return 1 if any(results.values()) else 0
    (RESULTS / 'unified.log').write_text('Skipped: final_invalidation failed.\n', encoding='utf-8')
    (RESULTS / 'unified.status').write_text('SKIPPED\n', encoding='utf-8')
    print('unified: skipped because final_invalidation failed', flush=True)
    return 1


if __name__ == '__main__':
    raise SystemExit(main())
