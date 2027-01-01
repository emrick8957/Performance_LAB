#!/usr/bin/env python3
"""Build the two LAB documents and the private role-specific LAB navigation shells."""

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
    'src/scene_selection.html', 'src/scene_selection.css', 'src/scene_rules.js', 'src/scene_selection.js',
    'src/baseline_heatmap.css', 'src/baseline_heatmap.js',
    'src/publish_comparison.css', 'src/publish_comparison.js',
    'src/report_charts.css', 'src/report_charts.js', 'src/baseline_reports.js',
    'src/performance_analysis_table.js', 'src/performance_analysis_charts.js', 'src/performance_analysis_intervals.js',
    'src/performance_analysis.css', 'src/performance_analysis_events.js', 'src/performance_analysis_core.js', 'src/performance_analysis_data.js', 'src/performance_analysis.js',
    'src/baseline_key.js', 'src/baseline_governance.js', 'src/dual_path_compare.js',
    'src/team_ui.js', 'src/team_ui.css', 'src/team_ai.js', 'src/team_ai.css', 'src/team_work.js', 'src/team_work.css',
    'src/vendor/katex.min.js', 'src/vendor/katex.LICENSE', 'src/ai_markup.js',
    'src/guest.js', 'src/bootstrap.js', 'src/scene_ai.js', 'src/ai_analysis.js', 'src/ai_analysis.css', 'src/scene_ai.css',
    'src/styles.css', 'src/module_header.css', 'src/core.js', 'src/pd_topology.js', 'src/workflow.js', 'src/draft_updates.js', 'src/draft_conf.js', 'src/draft_conf.css', 'src/model_baseline.js',
    'src/config_catalog.js', 'src/config_catalog_seed.json', 'src/scan.js', 'src/lifecycle.js', 'src/ui104.js', 'src/revision105.js',
    'src/max106_helpers.js', 'src/max106.js', 'src/release107.js', 'src/token_filters.js', 'src/table108.js', 'src/shared.js', 'src/workload_catalog.js', 'src/workload_management.js', 'src/fixed_pressure.js', 'src/prefix_ratio.js',
}


def navigation(catalog, role, view=None, normal_url="index.html"):
    admin = role in ("admin", "offline-admin")
    sections = ["adminBase", "adminManaged"] if admin else ["ordinary"]
    view = view or ("published" if admin else "overview")
    rows = []
    keys = set()
    crumb = None
    for section in sections:
        for group, items in catalog[section]:
            visible = [item for item in items if role != "guest" or item[0] != "design"]
            if not visible:
                continue
            rows.append(f'<div class="navgroup">{escape(group)}</div>')
            for key, label, icon in visible:
                if key in keys:
                    raise ValueError(f"Duplicate navigation target: {key}")
                keys.add(key)
                content = escape(label)
                if icon:
                    content = f'<span class="navico" aria-hidden="true">{escape(icon)}</span>' + content
                if not re.fullmatch("[a-zA-Z0-9]+", key):
                    raise ValueError(f"Invalid navigation key: {key}")
                attr = f'data-lc="admin-tab" data-key="{key}"' if admin else f'data-view="{key}"'
                state = 'class="nav"'
                if key == view:
                    state = 'class="nav active" aria-current="page"'
                    crumb = f'{escape(group)} / <strong>{escape(label)}</strong>'
                rows.append(f'<button {state} {attr}>{content}</button>')
    if not crumb:
        raise ValueError(f"Unknown initial view: {view}")
    brand, actions = (ROOT / "src/navigation_shell.html").read_text(encoding="utf8").splitlines()
    footer = '<strong>V1.3.8-compat</strong>'
    if admin:
        brand = '<div class="brand"><div class="mark">A</div><div><b>Performance LAB Admin</b><small>本地数据治理</small></div></div>'
        shared = role == "admin"
        hint = "仅本机回环入口" if shared else "仅本地前端隔离，未实现身份认证"
        title = "本机管理员控制台" if shared else "本地管理员入口（未鉴权）"
        link = f'<a class="entry107" href="{escape(normal_url)}">'
        footer = f'V1.3.8-compat · 管理员控制台<br>{hint}<br>{link}返回正常工作台 ↗</a>'
        actions = f'<span>{title}</span>{link}正常工作台 ↗</a>'
    elif role == "public":
        actions = ""
    elif role == "guest":
        actions = "<span>游客 · 只读</span>"
    return (f'<aside class="side">{brand}{"".join(rows)}<div class="sidefoot">{footer}</div></aside>'
            f'<main class="main"><header class="topbar"><div class="crumb" id="crumb">{crumb}</div>'
            f'<div class="topright">{actions}</div></header>')


def shared_shells(catalog, template, outputs):
    manifest = {"pages": {}, "shells": {}, "public": {}}
    for name in ("index.html", "admin.html"):
        manifest["pages"][name] = hashlib.sha256(outputs[name]).hexdigest()
    for role in ("public", "guest", "local", "admin"):
        sections = ("adminBase", "adminManaged") if role == "admin" else ("ordinary",)
        views = [key for section in sections for _, items in catalog[section] for key, *_ in items
                 if role != "guest" or key != "design"]
        shells = {key: navigation(catalog, role, key) for key in views}
        manifest["shells"][role] = shells
        if role == "guest":
            # Dynamic team identity/CSRF attributes are removed by the release verifier.
            shell = shells["overview"].replace("<span>游客 · 只读</span>", "")
            page = template.replace(b"@@SHELL@@", shell.encode(), 1)
            body = b'<body data-scene-summary="true" data-shared-lab="public" data-guest="true">'
            manifest["public"]["personal"] = hashlib.sha256(page.replace(b"<body>", body, 1)).hexdigest()
        if role == "public":
            page = template.replace(b"@@SHELL@@", shells["overview"].encode(), 1)
            # Both accounts use the same navigation, but serve_shared marks the lab body.
            for account, body in (
                ("public", b'<body data-shared-lab="public">'),
                ("lab", b'<body data-scene-summary="true" data-shared-lab="public">'),
            ):
                manifest["public"][account] = hashlib.sha256(page.replace(b"<body>", body, 1)).hexdigest()
    return json.dumps(manifest, ensure_ascii=False, separators=(",", ":")).encode("utf8")


def render(data_dir):
    # Match the repository's LF policy even when Windows editors wrote CRLF.
    # Keep external source data byte-for-byte intact.
    template = TEMPLATE.read_bytes().replace(b'\r\n', b'\n')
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
            contents[path] = (ROOT / path).read_bytes().replace(b'\r\n', b'\n')

    catalog = json.loads((ROOT / 'src/navigation_catalog.json').read_text(encoding='utf8'))
    html = re.sub(INCLUDE_PATTERN, lambda match: contents[match[1].decode('ascii')], template)
    if html.count(b'@@SHELL@@') != 1:
        raise ValueError('Expected one navigation shell')
    admin_html = html.replace(b'<title>Performance LAB', b'<title>Admin | Performance LAB', 1)
    admin_html = admin_html.replace(b'<body>', b'<body data-admin-entry="true">', 1)
    outputs = {
        'index.html': html.replace(b'@@SHELL@@', navigation(catalog, 'offline').encode()),
        'admin.html': admin_html.replace(b'@@SHELL@@', navigation(catalog, 'offline-admin').encode()),
    }
    return outputs, shared_shells(catalog, html, outputs)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--data-dir', type=Path, default=ROOT / 'data',
                        help='Folder containing the two application data files (default: ./data)')
    parser.add_argument('--check', action='store_true',
                        help='Verify all HTML and navigation artifacts without writing anything')
    args = parser.parse_args()

    missing = sorted(Path(path).name for path in DATA_FILES
                     if not (args.data_dir / Path(path).name).is_file())
    if missing:
        parser.exit(1, f'Missing data files in {args.data_dir}: {", ".join(missing)}. '
                        'Use --data-dir to select the data folder from the original package.\n')

    dist = ROOT / 'dist'
    try:
        outputs, shells = render(args.data_dir)
        # The offline launcher serves dist directly. Never publish stale pages.
        if dist.exists():
            extra = [p.name for p in dist.iterdir() if p.name not in outputs]
            if extra:
                raise ValueError(f'Unexpected files in dist: {sorted(extra)}. Build into a clean directory.')
        support = ROOT / 'build-support' / 'nav-shell.json'
        if args.check:
            if support.read_bytes() != shells:
                raise ValueError('Navigation shell manifest does not match build')
        else:
            support.parent.mkdir(exist_ok=True)
            support.write_bytes(shells)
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
