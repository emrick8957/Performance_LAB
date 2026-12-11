#!/usr/bin/env python3
"""Build both local entry points from source and the supplied data files."""

import argparse
import hashlib
from html import escape
import json
from pathlib import Path
import re

ROOT = Path(__file__).resolve().parent
TEMPLATE = ROOT / 'src/index.template.html'
INCLUDE_PATTERN = rb'@@INCLUDE:([A-Za-z0-9_./-]+)@@'
DATA_FILES = {'data/dataset.json', 'data/legacy_cases.json'}
SOURCE_FILES = {
    'src/performance_analysis.css', 'src/performance_analysis_events.js', 'src/performance_analysis_core.js', 'src/performance_analysis_data.js', 'src/performance_analysis.js',
    'src/baseline_key.js', 'src/baseline_governance.js', 'src/dual_path_compare.js',
    'src/guest.js', 'src/ops_navigation.js', 'src/navigation_catalog.json', 'src/navigation_catalog.js',
    'src/styles.css', 'src/core.js', 'src/workflow.js', 'src/model_baseline.js',
    'src/config_catalog.js', 'src/config_catalog_seed.json', 'src/scan.js', 'src/lifecycle.js', 'src/ui104.js', 'src/revision105.js',
    'src/max106_helpers.js', 'src/max106.js', 'src/release107.js', 'src/table108.js', 'src/shared.js', 'src/workload_catalog.js', 'src/prefix_ratio.js',
}


def normal_navigation(catalog):
    rows = []
    for group, items in catalog["ordinary"]:
        rows.append(f'<div class="navgroup">{escape(group)}</div>')
        for key, label, icon in items:
            rows.append(f'<button class="nav" data-view="{escape(key)}"><span class="navico" aria-hidden="true">{escape(icon)}</span>{escape(label)}</button>')
    return "".join(rows).encode("utf8")


def render(data_dir):
    template = TEMPLATE.read_bytes()
    paths = [path.decode('ascii') for path in re.findall(INCLUDE_PATTERN, template)]
    allowed = SOURCE_FILES | DATA_FILES
    if set(paths) != allowed or len(paths) != len(allowed):
        raise ValueError('Unexpected include paths in src/index.template.html.')

    contents = {}
    for path in paths:
        if path in DATA_FILES:
            data_file = data_dir / Path(path).name
            contents[path] = data_file.read_bytes()
            try:
                json.loads(contents[path].decode('utf-8'))
            except (UnicodeError, ValueError) as error:
                raise ValueError(f'Invalid UTF-8 JSON in {data_file}: {error}') from error
        else:
            contents[path] = (ROOT / path).read_bytes()

    catalog = json.loads(contents['src/navigation_catalog.json'])
    html = re.sub(INCLUDE_PATTERN, lambda match: contents[match[1].decode('ascii')], template)
    html = html.replace(b'@@NORMAL_NAV@@', normal_navigation(catalog))
    admin_html = html.replace(b'<title>Performance LAB', b'<title>Admin | Performance LAB', 1)
    admin_html = admin_html.replace(b'<body>', b'<body data-admin-entry="true">', 1)
    outputs = {'index.html': html, 'admin.html': admin_html}
    folder = ROOT / 'src/ops'
    # LAB owns all visual tokens, shell and generic components. OPS adds only local layout rules.
    shared_style = contents['src/styles.css']
    shell = (folder / 'document.html').read_bytes().replace(b'@@STYLE@@', shared_style + b'\n' + (folder / 'ops.css').read_bytes())
    shell = shell.replace(b'@@COMMON@@', contents['src/navigation_catalog.js'] + b'\n' + (folder / 'common.js').read_bytes())
    for name, title, scripts in (
        ('analysis', '指标分析工作台', ('charts', 'analysis', 'downloads', 'member', 'start_analysis')),
        ('analysis-guest', '指标分析工作台', ('charts', 'analysis', 'start_analysis')),
        ('operations-admin', '运营报告工作台', ('downloads', 'editors', 'admin')),
    ):
        code = b'\n'.join((folder / (script + '.js')).read_bytes() for script in scripts)
        # Do not send OPS administration navigation or scripts to public/guest documents.
        keys = ('adminBase', 'adminManaged', 'opsAdmin') if name == 'operations-admin' else ('ordinary', 'opsNormal')
        navigation = json.dumps({key: catalog[key] for key in keys}, ensure_ascii=False, separators=(',', ':')).encode('utf8')
        outputs[name + '.html'] = shell.replace(b'@@NAVIGATION@@', navigation).replace(b'@@TITLE@@', title.encode()).replace(b'@@APP@@', code)
    return outputs


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--data-dir', type=Path, default=ROOT / 'data',
                        help='Folder containing the two application data files (default: ./data)')
    parser.add_argument('--check', action='store_true',
                        help='Verify both existing HTML files without writing anything')
    args = parser.parse_args()

    missing = sorted(Path(path).name for path in DATA_FILES
                     if not (args.data_dir / Path(path).name).is_file())
    if missing:
        parser.exit(1, f'Missing data files in {args.data_dir}: {", ".join(missing)}. '
                        'Use --data-dir to select the data folder from the original package.\n')

    dist = ROOT / 'dist'
    try:
        outputs = render(args.data_dir)
        if not args.check:
            dist.mkdir(exist_ok=True)
        for name, html in outputs.items():
            path = dist / name
            if args.check:
                if not path.is_file() or path.read_bytes() != html:
                    raise ValueError(f'{path} does not match the build. Run build.py with the same data directory.')
            else:
                path.write_bytes(html)
            action = 'CHECK_OK' if args.check else 'BUILD_OK'
            print(action, path, hashlib.sha256(html).hexdigest(), len(html), 'bytes')
    except (OSError, ValueError) as error:
        parser.exit(1, f'{error}\n')


if __name__ == '__main__':
    main()
