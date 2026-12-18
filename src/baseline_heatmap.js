// Baseline heatmaps use the same active projection and permissions as baseline comparison.
// Selection, output overrides and display preferences are view-local, never workspace data.
const baselineHeatmap = (() => {
  'use strict';
  let origin = 'compare',
    fixed = [],
    editing = null,
    returnPosition;
  const canExport = () => !LAB_SHARED.guest;
  const openButton = '<button class="b7plain" data-heat-open>热力图 ›</button>';
  const frame =
    '<div class="lab-heatmap" id="bh-root"><div id="bh-body"></div><div id="bh-tip" role="tooltip" hidden></div><dialog id="bh-drawer" aria-labelledby="bh-dtitle"><div class="drawerTitle"><h2 id="bh-dtitle"></h2><button class="closeBtn" data-hm="close" aria-label="关闭">关闭 ×</button></div><div id="bh-detail" class="drawerBody"></div></dialog></div>';
  const numeric = (x) =>
    typeof x === 'number' && Number.isFinite(x) ? x : numericCompareText(String(x ?? '').trim());
  const numericKey = (x) => {
    const n = numeric(x);
    return n === null ? '' : String(n);
  };
  const textKey = (x) => String(x ?? '').trim();

  // A projected fact may have an unknown path, unresolved evidence or a historical
  // identity. Never infer a missing pressure value or append a scan/legacy point.
  function fixedRecord(r) {
    return (
      r.scene === '固定负载' &&
      r.dataType === '固定负载结果' &&
      r.baselineEvidence === '原始结果' &&
      !r.theory
    );
  }
  function project(r) {
    const item = {
      model: textKey(r.model),
      version: textKey(r.version),
      phase: textKey(r.phase),
      path: ['MA_SERVICE', 'ASCEND_NATIVE'].includes(r.path) ? v7route(r) : '',
      device: textKey(r.device),
      deploy: textKey(r.deploy),
      pi: textKey(r.pi),
      di: textKey(r.di),
      input: numericKey(r.input),
      output: numericKey(r.output),
      prefixRatio: numericKey(r.prefixRatio),
      n: numericKey(r.n),
      c: numericKey(r.c),
      rate: r.loadEvidence?.rate?.status === 'conflict' ? '' : numericKey(r.rate),
      prefixCount: r.loadEvidence?.prefixCount?.status === 'conflict' ? '' : numericKey(r.prefixCount),
      cards: r.cards,
      quant: r.quant,
      parallel: r.parallel,
      context: r.context,
      cttft: r.cttft,
      ctpot: r.ctpot,
      caseid: r.caseid,
      status: r.status,
      source: paCapabilities().export ? r.source : '',
      runId: r.r?.__result || r.key,
    };
    for (const metric of measures) {
      const applicable = !(
        (r.phase === '纯D' && metric.startsWith('ttft')) ||
        ((r.phase === '纯P' || +item.output === 1) && metric.startsWith('tpot'))
      );
      item[metric] = applicable ? v7compareMetricValue(r, metric).value : null;
    }
    return item;
  }
  function eligible(r) {
    return (
      ['model', 'version', 'phase', 'path', 'device', ...workKeys].every((k) => nonempty(r[k])) &&
      ['input', 'output', 'n', 'c'].every((k) => Number.isSafeInteger(+r[k]) && +r[k] > 0) &&
      +r.rate >= 0 &&
      +r.prefixRatio >= 0 &&
      +r.prefixRatio <= 1
    );
  }
  function mount() {
    const dialog = $('bh-drawer');
    dialog.addEventListener('close', clearHover);
    dialog.addEventListener('click', (e) => {
      if (e.target === dialog && e.clientX < dialog.getBoundingClientRect().left) dialog.close();
    });
    editing = null;
    const all = v7rows();
    const rows =
      origin === 'caseCompare'
        ? all.filter((r) => !dual.quick.model || textKey(r.model) === dual.quick.model)
        : v7cmpRows();
    fixed = all.filter(fixedRecord).map(project);
    fromFilter = rows.length !== all.length;
    pool = fromFilter ? rows.filter(fixedRecord).map(project) : fixed;
    labelScope = fromFilter ? (origin === 'caseCompare' ? '双路径模型筛选' : '基线筛选') : '全部基线';
    resetAB('path');
  }
  function back() {
    const pos = returnPosition;
    go(origin);
    const table = document.querySelector('.b7scroll');
    if (table && pos) table.scrollTo(pos.left, pos.top);
    if (pos) window.scrollTo(0, pos.y);
  }
  document.addEventListener('click', (event) => {
    if (!event.target.closest('[data-heat-open]') || LC_ADMIN || !['compare', 'caseCompare'].includes(S.view))
      return;
    origin = S.view;
    const t = document.querySelector('.b7scroll');
    returnPosition = { y: window.scrollY, left: t?.scrollLeft || 0, top: t?.scrollTop || 0 };
    go('heatmap');
  });

  const icons = {
    info: '<circle cx="12" cy="12" r="9"/><path d="M12 11v6M12 7v.5"/>',
    search: '<circle cx="10" cy="10" r="7"/><path d="M15 15l6 6"/>',
    pair: '<path d="M3 7h17l-4-4M21 17H4l4 4"/>',
    compare:
      '<rect x="3" y="4" width="7" height="16" rx="1"/><rect x="14" y="4" width="7" height="16" rx="1"/>',
    version: '<path d="M3 9q4-6 9 0t9 0M3 15q4-6 9 0t9 0"/>',
    warn: '<path d="M11 4q1-2 2 0l9 15q1 2-2 2H4q-3 0-2-2zM12 9v5M12 17v.5"/>',
  };
  const icon = (k) => `<svg viewBox="0 0 24 24" aria-hidden="true">${icons[k]}</svg>`;
  const M = {
    total: ['E2E 吞吐', 'tps'],
    pertotal: ['单卡 E2E 吞吐', 'tps/card'],
    out: ['输出吞吐', 'tps'],
    perout: ['单卡输出吞吐', 'tps/card'],
    qps: ['QPS', 'req/s'],
    ttft: ['TTFT 平均', 'ms'],
    ttft90: ['TTFT P90', 'ms'],
    tpot: ['TPOT 平均', 'ms'],
    tpot90: ['TPOT P90', 'ms'],
    time: ['E2E 时间', 's'],
  };
  const measures = Object.keys(M),
    low = (i) => ['ttft', 'ttft90', 'tpot', 'tpot90', 'time'].includes(i);
  const valid = (x) => x !== null && x !== undefined && x !== '' && Number.isFinite(+x);
  const num = (x, n = 4) => (valid(x) ? (+x).toLocaleString('en-US', { maximumFractionDigits: n }) : '—');
  const token = (x) => v7short(+x),
    pct = (n) => num(+n * 100, 2) + '%';
  const dir = (a, b, i) =>
    valid(a?.[i]) && valid(b?.[i]) && +b[i] > 0 ? ((+a[i] - +b[i]) / +b[i]) * (low(i) ? -100 : 100) : null;
  const signed = (x, n = 1) => (x == null ? '—' : (x > 0 ? '+' : x < 0 ? '−' : '') + Math.abs(x).toFixed(n));
  const median = (a) => {
    const x = [...a].sort((x, y) => x - y);
    return (x[Math.floor(x.length / 2)] + x[Math.floor((x.length - 1) / 2)]) / 2;
  };
  const unique = (ls) => [...new Set(ls.map(Number))].sort((a, b) => a - b);
  const foldText = (x) => x.normalize('NFKC').toLowerCase();
  const distinct = (arr) =>
    Array.from(new Set(arr)).sort((a, b) => String(a).localeCompare(String(b), 'zh-CN', { numeric: true }));
  function indexBy(rs, fn) {
    const gs = new Map();
    for (const r of rs) {
      const k = fn(r);
      if (!gs.has(k)) gs.set(k, []);
      gs.get(k).push(r);
    }
    return gs;
  }
  const groupBy = (rs, fn) => Array.from(indexBy(rs, fn).values());
  const action = (a, t, extra = '') => `<button class="b7plain" data-hm="${a}" ${extra}>${t}</button>`;
  const option = (v, l, selected) =>
    `<option value="${esc(v)}" ${v === selected ? 'selected' : ''}>${esc(l)}</option>`;
  let pool = [],
    s = null,
    view = null,
    zoom = -1,
    fromFilter = false,
    labelScope = '',
    profiles = [],
    picks = [],
    inAxis = [],
    usable = [];
  const AXIS = Object.freeze([1024, 2048, 4096, 8192, 16384, 32768, 65536, 131072]);
  const vals = (rs, k) => distinct(rs.map((r) => r[k]));
  const sortNums = (arr) => [...arr].sort((a, b) => Number(a) - Number(b));
  const ratio = (r) => String(+r.n / +r.c);
  const cName = (r) => r.model + ' · ' + r.path + ' ' + r.version;
  const comboTitle = () => 'A ' + cName(s.a.r) + '　相对　B ' + cName(s.b.r);

  const SCENES = {
    path: {
      name: '路径对比',
      ico: 'pair',
      rule: '同模型，不同路径，软件版本可不同',
      goal: 'MA 与昇腾原生在哪些输入长度和并发档位上差距最大？',
    },
    version: {
      name: '版本对比',
      ico: 'version',
      rule: '同模型、同路径，软件版本不同',
      goal: '引擎升级后，哪些工况出现性能回退？',
    },
    model: {
      name: '模型对比',
      ico: 'compare',
      rule: '同路径，不同模型，软件版本可不同',
      goal: '更换模型后，哪些工况出现性能回退？',
    },
  };
  let scene = 'path',
    catalog = {},
    memo = {},
    rotate = false;
  const sceneName = () => SCENES[scene].name;
  const isPath = () => scene === 'path';
  const labels = () => (isPath() ? [s.a.r.path, s.b.r.path] : ['A', 'B']);
  const ncLabel = (x) => num(x, 5);
  const series = (r) => JSON.stringify([r.phase, r.prefixRatio, r.rate, ratio(r)]);
  const nonempty = (x) =>
    x != null && String(x).trim() !== '' && !['未知', '待核', '—', '-'].includes(String(x).trim());
  function pd(r) {
    if (['pi', 'di'].every((k) => valid(r[k]) && Number.isInteger(+r[k]) && +r[k] >= 0))
      return +r.pi + 'P' + +r.di + 'D';
    if (r.deploy === 'PD混部' && ['pi', 'di'].every((k) => !nonempty(r[k]))) return '不适用';
    return '待核';
  }
  const setup = (p) => p.r.device + ' · ' + (pd(p.r) === '不适用' ? 'P/D 不适用' : pd(p.r));
  const pKey = (r) => JSON.stringify([r.model, r.path, r.version, r.device, pd(r)]);
  const role = (a, b) =>
    a.r.model === b.r.model
      ? a.r.path !== b.r.path
        ? 'path'
        : a.r.version !== b.r.version
          ? 'version'
          : null
      : a.r.path === b.r.path
        ? 'model'
        : null;
  const blocked = (a, b) => {
    const x = a.r,
      y = b.r;
    if (!nonempty(x.device) || !nonempty(y.device)) return '设备待核';
    if (x.device !== y.device) return '设备不同';
    if (pd(x) === '待核' || pd(y) === '待核') return 'P/D 实例数待核';
    if (pd(x) !== pd(y)) return 'P/D 实例数不同';
    return '';
  };
  const possible = (a, b) => role(a, b) === scene && !blocked(a, b);
  const workKeys = ['phase', 'input', 'output', 'prefixRatio', 'n', 'c', 'rate'];
  const loadKey = (r) => JSON.stringify(workKeys.map((k) => r[k]));
  function prepare() {
    inAxis = pool.filter((r) => AXIS.includes(+r.input));
    usable = inAxis.filter(eligible);
    profiles = groupBy(usable, pKey).map((rs) => ({
      r: rs[0],
      rs,
      id: pKey(rs[0]),
      loads: indexBy(rs, loadKey),
    }));
    memo = {};
    catalog = Object.fromEntries(Object.keys(SCENES).map((k) => [k, { ok: [], no: [] }]));
    for (let i = 0; i < profiles.length; i++)
      for (let j = i + 1; j < profiles.length; j++) {
        let a = profiles[i],
          b = profiles[j];
        const kind = role(a, b);
        if (!kind) continue;
        const cmp = (x, y) => String(x).localeCompare(String(y), 'en', { numeric: true });
        if (
          kind === 'path'
            ? b.r.path === 'MA'
            : kind === 'version'
              ? cmp(b.r.version, a.r.version) > 0
              : (cmp(b.r.version, a.r.version) || cmp(b.r.model, a.r.model)) > 0
        )
          [a, b] = [b, a];
        const no = blocked(a, b);
        // Skip matrix construction for profiles without a single unique common load.
        const common = a.rs.some(
          (r) => a.loads.get(loadKey(r)).length === 1 && b.loads.get(loadKey(r))?.length === 1,
        );
        const hits = common
          ? makeRows(a.rs.concat(b.rs), a, b, null, '*').flatMap((row) =>
              row.m.cells.filter((c) => !c.reason),
            )
          : [];
        const n = hits.length,
          g = hits.filter((c) => c.a.prefixCount !== c.b.prefixCount).length;
        const p = { a, b, n, g, hits: no ? hits : [], why: no || (!n ? '无唯一匹配的负载' : '') };
        catalog[kind][p.why ? 'no' : 'ok'].push(p);
      }
    for (const cat of Object.values(catalog))
      for (const list of [cat.ok, cat.no])
        list.sort((a, b) => b.n - a.n || a.g - b.g || cName(a.a.r).localeCompare(cName(b.a.r)));
  }
  function useScene(k, remember = true) {
    if (remember && s) memo[scene] = s;
    scene = k;
    picks = catalog[k].ok;
    const seed = picks[0] || catalog[k].no[0];
    s = memo[k] || {
      a: seed?.a,
      b: seed?.b,
      edits: {},
      metrics: ['total', 'ttft90', 'tpot90', 'qps'],
      near: '1',
      mode: 'diff',
      g: '*',
      output: '*',
      filters: {},
      sel: null,
      sort: '',
      asc: true,
      widths: {},
      offset: [0, 0],
      status: '*',
      folded: false,
    };
    s.folded = false;
    zoom = -1;
    draw();
  }
  function resetAB(k = scene) {
    prepare();
    rotate = false;
    useScene(k, false);
  }
  function sceneBar() {
    return `<div class="scene-tabs" aria-label="选择对比场景">${Object.entries(SCENES)
      .map(
        ([k, v]) =>
          `<button data-scene="${k}" aria-pressed="${k === scene}" title="${v.goal}">${icon(v.ico)}${v.name}<small>${catalog[k].ok.length} 组</small></button>`,
      )
      .join('')}<button class="hm-link" data-hm="rules">配对规则 ${icon('info')}</button></div>`;
  }
  function whyRows(entries) {
    return `<div class="reasons">${entries.map((p) => `<section><b>${esc(p.why)}</b>${p.n ? ' · ' + p.n + ' 个负载点重合' : ''}<div>A　${esc(cName(p.a.r))}　${esc(setup(p.a))}</div><div>B　${esc(cName(p.b.r))}　${esc(setup(p.b))}</div></section>`).join('')}</div>`;
  }
  function rules() {
    const excluded = catalog[scene].no;
    openDrawer(
      sceneName() + ' · 配对规则',
      `<h3>${SCENES[scene].rule}</h3>
 <p>工况须为同一测试方式、同设备、同 P 实例数、同 D 实例数。公共前缀比例、请求速率和 N/C 相同的工况合成一行。每档输入独立选一个输出，A、B 两侧同步切换。输入、输出和并发均相同且双方各有唯一记录才算一对。</p>
 <p>数据格式、并行策略、部署形态不参与配对。仅当 P/D 均留空且记录明确为混部时，按「不适用」处理。其他缺失标为待核。卡数、前缀数量 G 及目标不锁定，差异可在明细中核对。</p>
 <p>每档输入默认选配对最多的输出。不同输入的输出长度也不同时，差距可能同时受输入和输出长度影响。同档并列时优先该行整体配对更多的输出。按默认可配对总数推荐，备选输出不重复计数。A 为对比侧，B 为基准侧，路径默认 MA 相对昇腾，版本默认较高版本相对较低版本。模型对比默认将软件版本较高的一侧放在 A，请按升级方向核对或交换。</p>
 <h3>未推荐组合 · ${excluded.length} 组</h3>${excluded.length ? whyRows(excluded) : '<p>当前没有被排除的组合。</p>'}`,
    );
  }
  function noCandidate() {
    const p = catalog[scene].no[0];
    if (!p)
      return empty(
        '当前范围内没有' + sceneName() + '候选',
        SCENES[scene].rule + '。请放宽基线筛选或补充对应实测。',
      );
    const x = p.a.r,
      y = p.b.r;
    const fix =
      p.why === 'P/D 实例数不同'
        ? '可在 ' +
          esc(pd(y)) +
          ' 配置上补测 ' +
          esc(cName(x)) +
          '，或在 ' +
          esc(pd(x)) +
          ' 配置上补测 ' +
          esc(cName(y)) +
          '。'
        : '请保持设备、P/D 实例数与负载一致后补测。';
    return `<section class="no-candidate"><h3>暂无可配对的${sceneName()}组合</h3><p>${SCENES[scene].rule}。${p.n ? '以下两条基线有 ' + p.n + ' 个负载点重合，但' + esc(p.why) + '，不计算改善率。' : esc(p.why) + '，不生成热力图。'}</p>
 <div class="diagnose">${[p.a, p.b].map((item, j) => `<div><b>${j ? 'B 基准侧' : 'A 对比侧'}　${esc(item.r.version)}</b><span>${esc(item.r.model)} · ${esc(item.r.path)}</span><span>${esc(item.r.device)} · <strong>${esc(pd(item.r))}</strong></span></div>`).join('')}</div>
 ${!p.n ? '' : `<h4>负载一致的档位</h4><div class="overlap"><table><thead><tr><th>输入 / 输出</th><th>并发</th><th>前缀比例</th><th>速率 (req/s)</th><th>N/C</th><th>G（A / B）</th><th>Run 编号（A / B）</th></tr></thead><tbody>${p.hits.map((c) => `<tr><td>${c.row} / ${token(c.a.output)}</td><td>${c.x}</td><td>${pct(c.a.prefixRatio)}</td><td>${num(c.a.rate)}</td><td>${ncLabel(ratio(c.a))}</td><td>${num(c.a.prefixCount)} / ${num(c.b.prefixCount)}</td><td>${esc(c.a.runId)} / ${esc(c.b.runId)}</td></tr>`).join('')}</tbody></table></div>`}
 ${note('<b>补测建议</b>　' + fix)}${catalog[scene].no.length > 1 ? '<button class="hm-link" data-hm="rules">查看所有未推荐组合 ›</button>' : ''}</section>`;
  }
  function pickCombo(j) {
    const p = picks[j];
    if (!p) return;
    Object.assign(s, { a: p.a, b: p.b, folded: false, g: '*', output: '*', status: '*', sort: '' });
    if ($('bh-drawer').open) $('bh-drawer').close();
    resetGrid();
    draw();
  }
  function pickButton(p, j, long = false) {
    const { a, b, n, g } = p,
      ar = a.r,
      br = b.r,
      same = ar.model === br.model,
      current = (a === s.a && b === s.b) || (b === s.a && a === s.b);
    const text = same
      ? ar.model + ' · ' + (ar.version === br.version ? ar.version : ar.version + ' / ' + br.version)
      : ar.model + ' ' + ar.version + ' / ' + br.model + ' ' + br.version;
    const full = 'A ' + cName(ar) + ' · ' + setup(a) + '\nB ' + cName(br) + ' · ' + setup(b);
    return `<button class="quickpick" data-quick="${j}" aria-pressed="${current}" title="${esc(full)}">${long ? '<span>' + esc(full).replace('\n', '<br>') + '</span>' : '<span>' + esc(text) + '</span>'}<b>默认 ${n} 对${g ? ' · ' + (g === n ? '' : g + ' 对 ') + 'G 不同' : ''}</b></button>`;
  }
  function allMatches() {
    openDrawer(
      '快速配对 · ' + picks.length + ' 个组合',
      `<p>按配对数量从多到少排列。选择组合后自动定位可配对数最多的一行。</p><input id="matchSearch" type="search" aria-label="搜索基线" placeholder="搜索模型、版本、路径或 P/D 实例数"><div class="matchList">${picks.map((p, j) => pickButton(p, j, true)).join('')}</div><p id="noMatch" hidden>没有匹配的组合。</p>`,
    );
    $('matchSearch').oninput = (e) => {
      const words = foldText(e.target.value.trim()).split(/\s+/);
      let cnt = 0;
      for (const el of document.querySelectorAll('.matchList button')) {
        el.hidden = !words.every((w) => foldText(el.textContent).includes(w));
        if (!el.hidden) cnt++;
      }
      $('noMatch').hidden = !!cnt;
    };
    $('matchSearch').focus();
  }
  function field(k, title, arr, c = '', disabled = false) {
    const options = arr.map((x) => (Array.isArray(x) ? x : [x, x]));
    if (!options.some(([v]) => v === s[k])) s[k] = options[0]?.[0] ?? '';
    const caption = options.find(([v]) => v === s[k])?.[1] || '无匹配项';
    return `<label class="hf ${c}"><span>${title}</span><select data-hm-field="${k}" title="${esc(caption)}" ${disabled || !options.length ? 'disabled' : ''}>${options.map(([v, t]) => option(v, t, s[k])).join('') || '<option>无匹配项</option>'}</select></label>`;
  }
  const note = (msg, warn = false) =>
    `<div class="hm-note ${warn ? 'warning' : ''}">${icon(warn ? 'warn' : 'info')}<div>${msg}</div></div>`;
  const empty = (title, why) => `<div class="b7empty"><strong>${title}</strong>${why}</div>`;

  // Build the full axes from available runs, but never backfill the selected output with another length.
  function matrix(rs, pa, pb, filtered, g, axisRows = rs) {
    const selectedA = rs.filter((r) => pKey(r) === pa.id),
      selectedB = rs.filter((r) => pKey(r) === pb.id);
    const xs = unique(axisRows.map((r) => r.c)),
      ys = AXIS;
    const cells = [];
    const coord = (r) => r.input + '/' + r.c;
    const sideA = indexBy(selectedA, coord),
      sideB = indexBy(selectedB, coord);
    for (const y of ys)
      for (const x of xs) {
        const key = y + '/' + x;
        const la = sideA.get(key) || [],
          lb = sideB.get(key) || [],
          a = la[0],
          b = lb[0],
          many = la.length > 1 || lb.length > 1;
        let why =
          filtered && !filtered.includes(String(y))
            ? '已筛除'
            : many
              ? '多条候选'
              : !a && !b
                ? '无记录'
                : !a
                  ? '缺少 A'
                  : !b
                    ? '缺少 B'
                    : '';
        if (
          !why &&
          g === 'same' &&
          (!nonempty(a.prefixCount) || !nonempty(b.prefixCount) || a.prefixCount !== b.prefixCount)
        )
          why = '前缀数量不同或缺失';
        if (!why && loadKey(a) !== loadKey(b)) {
          const labels = { phase: '测试方式', n: '请求数', prefixCount: '前缀数量' };
          why =
            workKeys
              .filter((k) => a[k] !== b[k])
              .map((k) => labels[k] || '负载')
              .join('、') + '不同';
        }
        cells.push({
          x,
          y,
          row: token(y),
          a: many ? null : a,
          b: many ? null : b,
          la,
          lb,
          reason: why,
          id: cells.length,
        });
      }
    const pairs = cells.filter((c) => !c.reason),
      count = pairs.length;
    const across = pa.r.version !== pb.r.version,
      targets = pairs.some((c) => c.a.cttft !== c.b.cttft || c.a.ctpot !== c.b.ctpot);

    const deltaG = pairs.filter((c) => c.a.prefixCount !== c.b.prefixCount).length;
    const cards = pairs.some((c) => c.a.cards !== c.b.cards);
    const reasons = [
      across && role(pa, pb) !== 'version' ? '软件版本不同' : '',
      deltaG ? deltaG + ' 对前缀数量 G 不同' : '',
      cards ? '总卡数不同' : '',
      targets ? '时延目标不同' : '',
    ].filter(Boolean);
    const grade =
      (across ? '跨版本' : '同版本') +
      ' · ' +
      setup(pa) +
      (deltaG ? ' · ' + deltaG + ' 对 G 不同' : '') +
      (cards ? ' · 卡数不同' : '') +
      (targets ? ' · 时延目标不同' : '');
    const warning = reasons.length
      ? note(
          reasons.join('、') +
            '。结果只反映组合差异，不能单独归因于' +
            { path: '路径', model: '模型', version: '版本' }[role(pa, pb)] +
            '。',
          true,
        )
      : '';
    return {
      A: cName(pa.r),
      B: cName(pb.r),
      deltaG,
      grade,
      warning,
      xs,
      ys,
      cells,
      count,
      rs,
      selectedA,
      selectedB,
    };
  }

  const ioKey = (a, b, id, g) => JSON.stringify([[a.id, b.id].sort(), id, g]);
  const ioLabel = (y, out) => token(y) + ' / ' + token(out);
  const outLabel = (r) => (r.out === 'mix' ? '按输入分别设置' : token(r.out));
  const outAt = (c) => (c.out ? token(c.out) : '—');
  const mixed = () => s.out === 'mix';
  const axisLabel = (y) => (mixed() && view.outputs[y] ? token(y) + '/' + token(view.outputs[y]) : token(y));
  const editorAllowed = (part) => part.choices.length > 1;
  // A row fixes phase, prefix, rate and N/C. Each input independently selects a single output on both sides.
  function makeRows(records, pa = s.a, pb = s.b, filtered = null, g = s.g, edits = {}) {
    return groupBy(records, series)
      .map((source) => {
        const r = source[0],
          id = series(r),
          hash = ioKey(pa, pb, id, g);
        const groups = groupBy(source, (t) => t.output).map((rows) => {
          const m = matrix(rows, pa, pb, filtered, g);
          return { m, out: rows[0].output, n: m.count };
        });
        const outputs = {},
          parts = [],
          rs = [];
        for (const y of AXIS) {
          const choices = groups
            .map(({ m, out, n }) => {
              const rows = m.rs.filter((t) => +t.input === y);
              if (!rows.length) return null;
              const cells = m.cells.filter((c) => c.y === y && (c.la.length || c.lb.length));
              const ok = cells.filter((c) => !c.reason).map((c) => c.x);
              const reason = ok.length
                ? ''
                : cells.find((c) => c.la.length && c.lb.length)?.reason ||
                  (cells.every((c) => !c.la.length)
                    ? '仅 B 侧'
                    : cells.every((c) => !c.lb.length)
                      ? '仅 A 侧'
                      : '无共同并发');
              return { rows, out, n, ok, reason };
            })
            .filter(Boolean)
            .sort(
              (a, b) =>
                b.ok.length - a.ok.length || b.n - a.n || b.rows.length - a.rows.length || +a.out - +b.out,
            );
          if (!choices.length) continue;
          const def = choices[0],
            pick = choices.find((o) => o.out === edits[hash]?.[y] && o.ok.length) || def;
          outputs[y] = pick.out;
          rs.push(...pick.rows);
          parts.push({ y, choices, def, pick, changed: pick !== def });
        }
        const kinds = distinct(Object.values(outputs)),
          out = kinds.length === 1 ? kinds[0] : 'mix';
        const m = matrix(rs, pa, pb, filtered, g, source),
          { selectedA: aa, selectedB: bb } = m;
        m.outputs = outputs;
        for (const c of m.cells) c.out = outputs[c.y] || (out === 'mix' ? null : out);
        const u = (ls) => new Set(ls.map((t) => loadKey(t))).size;
        for (const part of parts) {
          const y = part.y,
            cells = m.cells.filter((c) => c.y === y && (c.la.length || c.lb.length));
          Object.assign(part, {
            cells,
            a: u(aa.filter((v) => +v.input === y)),
            b: u(bb.filter((v) => +v.input === y)),
            pairs: cells.filter((c) => !c.reason).length,
          });
        }
        return {
          r,
          rs,
          id,
          hash,
          parts,
          m,
          source,
          model: r.model,
          version: r.version,
          inp: parts.map((p) => String(p.y)),
          out,
          prefix: r.prefixRatio,
          rate: r.rate,
          nc: ratio(r),
          en: setup(pa),
          a: parts.filter((p) => p.a > 0).length,
          b: parts.filter((p) => p.b > 0).length,
          na: u(aa),
          nb: u(bb),
          pairs: m.count,
          status: m.count ? 'pair' : !aa.length ? 'b' : !bb.length ? 'a' : 'none',
        };
      })
      .sort(
        (a, b) =>
          b.pairs - a.pairs ||
          b.na + b.nb - (a.na + a.nb) ||
          a.id.localeCompare(b.id, 'zh-CN', { numeric: true }),
      );
  }
  function cols() {
    const compact = { pick: 41, inp: 211, prefix: 83, rate: 76, nc: 61, a: 73, b: 73, pairs: 72 };
    return [
      ['pick', '选择', 48],
      ['inp', '输入 / 输出', 296],
      ['prefix', '公共前缀比例', 99],
      ['rate', '请求速率', 96],
      ['nc', 'N/C', 75],
      ['a', labels()[0] + ' 工况组', 96],
      ['b', labels()[1] + ' 工况组', 96],
      ['pairs', '可配对', 91],
    ].map(([k, l, w]) => ({ k, l, w: innerWidth < 1230 ? compact[k] : w }));
  }
  function cellValue(k, v) {
    if (k === 'inp' && Array.isArray(v)) return v.map(token).join('、');
    return k === 'inp' || k === 'out'
      ? token(v)
      : k === 'prefix'
        ? pct(v)
        : k === 'nc'
          ? ncLabel(v)
          : k === 'a' || k === 'b'
            ? v + ' 组'
            : k === 'pairs'
              ? v + ' 对'
              : String(v);
  }
  const match = (r, ignore) =>
    Object.entries(s.filters).every(
      ([k, items]) => k === ignore || k === 'inp' || items.includes(String(r[k])),
    );
  function compareVal(a, b) {
    if (Array.isArray(a) && Array.isArray(b)) {
      for (let j = 0; j < Math.min(a.length, b.length); j++) if (+a[j] !== +b[j]) return +a[j] - +b[j];
      return a.length - b.length;
    }
    return valid(a) && valid(b) ? +a - +b : String(a).localeCompare(String(b), 'zh-CN', { numeric: true });
  }

  function sidePanel(k) {
    const p = s[k],
      r = p.r,
      models = profiles.filter((t) => t.r.model === r.model),
      routes = models.filter((t) => t.r.path === r.path),
      versions = routes.filter((t) => t.r.version === r.version);
    const label = k === 'a' ? 'A 对比侧' : 'B 基准侧';
    s['m' + k] = r.model;
    s['p' + k] = r.path;
    s['v' + k] = r.version;
    s['e' + k] = p.id;
    return `<div class="side-row"><b class="side-name ${k}">${label}</b>
 ${field('m' + k, label + '模型', vals(usable, 'model'), '', k === 'b' && scene !== 'model')}
 ${field('p' + k, label + '测试路径', distinct(models.map((t) => t.r.path)), '', k === 'b')}
 ${field('v' + k, label + '软件版本', distinct(routes.map((t) => t.r.version)).reverse())}
 ${
   versions.length > 1
     ? field(
         'e' + k,
         label + '设备和 P/D 实例数',
         versions.map((t) => [t.id, setup(t)]),
       )
     : '<div class="env-label" title="' + esc(setup(p)) + '">' + esc(setup(p)) + '</div>'
 }</div>`;
  }
  function baselinePanel() {
    const candidates = picks
      .slice(0, 3)
      .map((p, j) => pickButton(p, j))
      .join('');
    return `<div class="ab-quick"><strong>推荐组合</strong>${candidates || '<span>当前范围没有相同负载的组合</span>'}
 </div>
 <div class="ab-sides"><div class="ab-grid"><div class="side-row titles"><span></span><span>模型</span><span>测试路径</span><span>软件版本</span><span>设备 / P、D 实例数</span></div>
 ${sidePanel('a')}${sidePanel('b')}</div>${action('swap', icon('pair') + ' 交换', 'title="交换 A 和 B，按新的基准重新计算"')}</div>`;
  }
  function controls() {
    if (!usable.length)
      return { html: empty('暂无可用的固定负载记录', '请检查输入档位、模型、路径和负载参数，或调整筛选。') };

    if (!picks.length) return { html: noCandidate() };
    const base = baselinePanel();
    if (!possible(s.a, s.b)) {
      const why =
        role(s.a, s.b) !== scene
          ? SCENES[scene].rule
          : blocked(s.a, s.b) + '。A 为 ' + esc(setup(s.a)) + '，B 为 ' + esc(setup(s.b));
      return { html: base + note('当前选择不能配对。' + why + '。请选择上方推荐组合。', true) };
    }
    const allRS = s.a.rs.concat(s.b.rs),
      raw = makeRows(allRS, s.a, s.b, null, '*');
    const options = sortNums(vals(allRS, 'output')).map((v) => {
      const n = raw
        .flatMap((r) => r.parts)
        .reduce((n, p) => n + (p.choices.find((o) => o.out === v)?.ok.length || 0), 0);
      return [v, token(v) + ' · ' + n + ' 对'];
    });
    const outSelect = field('output', '输出范围', [['*', '全部输出'], ...options]);
    let rs = s.output === '*' ? allRS : allRS.filter((r) => r.output === s.output);
    const selectG = field('g', '前缀数量 G', [
      ['*', '不限'],
      ['same', '仅同 G'],
      ...sortNums(vals(rs, 'prefixCount').filter(nonempty)),
    ]);
    if (!['*', 'same'].includes(s.g)) rs = rs.filter((r) => r.prefixCount === s.g);
    const selectStatus = field('status', '配对情况', [
      ['*', '全部'],
      ['pair', '有配对'],
      ['a', '仅 A'],
      ['b', '仅 B'],
      ['none', '两侧未配对'],
    ]);
    const bar =
      base + `<div class="ab-filter"><strong>工况选择</strong>${outSelect}${selectG}${selectStatus}</div>`;
    const all = makeRows(rs, s.a, s.b, null, s.g, s.edits);
    const subset = s.filters.inp
      ? all
          .map((r) => {
            const parts = r.parts.filter((p) => s.filters.inp.includes(String(p.y)));
            if (!parts.length) return null;
            const selected = parts.flatMap((p) => p.choices.flatMap((o) => o.rows)),
              sub = makeRows(selected, s.a, s.b, s.filters.inp, s.g, {
                [r.hash]: Object.fromEntries(parts.map((p) => [p.y, p.pick.out])),
              })[0];
            sub.parts = parts;
            return sub;
          })
          .filter(Boolean)
      : all;
    const list = subset.filter((r) => s.status === '*' || r.status === s.status),
      vis = list.filter((r) => match(r));
    const selected = vis.find((r) => s.sel?.includes(r.id)) || (s.sel?.length === 0 ? null : vis[0]);
    const chosen = selected ? [selected] : [];
    s.sel = chosen.map((r) => r.id);
    if (s.sort) vis.sort((x, y) => compareVal(x[s.sort], y[s.sort]) * (s.asc ? 1 : -1));
    const html = bar + tablePanel(all, list, vis, chosen);
    const common = { html, all, list, vis, chosen };
    if (!selected) return common;
    Object.assign(s, { out: selected.out, prefix: selected.prefix, rate: selected.rate, nc: selected.nc });
    const m = selected.m;
    let warning = m.warning;
    if (!m.count) {
      const both = m.cells.find((c) => c.la.length && c.lb.length);
      const message = both
        ? both.reason
        : !m.selectedA.length || !m.selectedB.length
          ? '仅有 ' + (m.selectedA.length ? 'A' : 'B') + ' 侧实测'
          : '两侧输入长度或并发档位没有交集';
      const hasPairs = raw.some((r) => r.pairs);
      const more = hasPairs
        ? ' <button class="hm-link" data-hm="first">定位可配对工况 ›</button>'
        : ' 请切换上方组合。';
      warning = note(
        (hasPairs ? '' : '<b>当前组合 0 对。</b>') + '本行' + esc(message) + '，不计算改善率。' + more,
        true,
      );
    }
    return { ...common, ...m, warning };
  }
  function resetGrid() {
    s.filters = {};
    s.sel = null;
    s.offset = [0, 0];
    s.mode = 'diff';
    zoom = -1;
  }
  function changeField(k, value) {
    if (k === 'near') {
      s.near = value;
      draw();
      return;
    }
    if (/^[mpve][ab]$/.test(k)) {
      const side = k[1],
        r = s[side].r,
        other = s[side === 'a' ? 'b' : 'a'],
        kind = k[0];
      const ok = (t) =>
        kind === 'e'
          ? t.id === value
          : kind === 'm'
            ? t.r.model === value
            : kind === 'p'
              ? t.r.model === r.model && t.r.path === value
              : t.r.model === r.model && t.r.path === r.path && t.r.version === value;
      const choices = profiles.filter(ok);

      const next = [];
      for (const item of choices) {
        const lockedSide = side === 'a' && ((kind === 'm' && scene !== 'model') || kind === 'p');
        const others = lockedSide ? profiles.filter((p) => role(item, p) === scene) : [other];
        for (const t of others.length ? others : [other]) {
          const pair = picks.find((p) => (p.a === item && p.b === t) || (p.b === item && p.a === t));
          const score =
            (pair ? 600 : possible(item, t) ? 300 : role(item, t) === scene ? 150 : 0) +
            (item.r.path === r.path ? 50 : 0) +
            (t === other ? 30 : 0) +
            (item.r.version === r.version ? 20 : 0) +
            (t.r.version === other.r.version ? 10 : 0) +
            Math.min(9, pair?.n || 0);
          next.push({ item, t, score });
        }
      }
      const best = next.sort((x, y) => y.score - x.score)[0];
      if (!best) return;
      s[side] = best.item;
      s[side === 'a' ? 'b' : 'a'] = best.t;
      s.output = s.g = s.status = '*';
    } else {
      s[k] = value;
      if (k === 'output') {
        s.g = '*';
        s.status = '*';
      }
    }
    resetGrid();
    draw();
    document.querySelector('[data-hm-field="' + k + '"]')?.focus({ preventScroll: true });
  }

  const funnel = `<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M3 5h18l-7.1 8v6.5l-3.8-1.6V13Z"/></svg>`;
  function tablePanel(all, list, vis, chosen) {
    const fields = cols();
    const count = chosen.reduce((x, r) => x + r.pairs, 0),
      wc = fields.reduce((t, c) => t + (s.widths[c.k] || c.w), 0);
    const chips = Object.entries(s.filters)
      .map(([k, vs]) => {
        const f = fields.find((c) => c.k === k);
        const values = vs.map((v) => cellValue(k, v)).join('、');
        return `<button class="pick-tag" data-hm-drop="${k}" title="${esc(values)}">${f.l} · ${vs.length > 2 ? vs.length + ' 项' : esc(values)} ×</button>`;
      })
      .join('');
    const details = chosen[0]
      ? `<span class="pool-key">输出 ${outLabel(chosen[0])}　·　N/C = ${num(chosen[0].nc, 5)}　·　${chosen[0].parts.length} 档输入　·　${count} 对工况</span>`
      : '';
    const head = (f) => {
      const { k, l } = f,
        hit = !!s.filters[k],
        dir = s.sort === k ? (s.asc ? '↑' : '↓') : '';
      const title = {
        nc: 'N/C = 总请求数 ÷ 最大并发数',
        rate: '请求速率 (req/s)',
        inp: '按输入长度筛选，点击有下拉箭头的档位调整输出',
        out: '输出长度 (Token)',
        a: '按输入长度分组，点击查看各组工况与并发档位',
        b: '按输入长度分组，点击查看各组工况与并发档位',
        pairs: '能唯一对应的并发档位数',
        prefix: '公共前缀比例 (0–1)',
      };
      const pretty = {
        version: '软件<br>版本',
        prefix: '公共前缀<br>比例',
        rate: '请求速率<br><small>req/s</small>',
        inp: '输入 / 输出 <small>Token</small>',
        out: '输出<br>长度',
        a: labels()[0] + '<br>工况组',
        b: labels()[1] + '<br>工况组',
      };
      return k === 'pick'
        ? '<th class="pin0" scope="col">选择</th>'
        : `<th scope="col" data-key="${k}" class="${k === 'inp' ? 'pin1' : ''}" aria-sort="${!dir ? 'none' : s.asc ? 'ascending' : 'descending'}"><div class="pick-head"><button class="ord" data-hm-sort="${k}" aria-label="${l}排序" title="${title[k] || l}">${pretty[k] || l}</button>${k === 'out' ? '' : `<button class="filterIcon ${hit ? 'on' : ''}" data-fil="${k}" aria-label="筛选${l}" aria-expanded="false" title="筛选${l}">${funnel}</button>`}${dir ? '<span class="sort-mark">' + dir + '</span>' : ''}<span data-hm-grab="${k}" role="separator" tabindex="0" aria-label="调整${l}列宽" title="拖动调整列宽，双击恢复"></span></div></th>`;
    };

    const row = (r, j) => {
      const picked = s.sel.includes(r.id);
      const choose = `<input type="radio" name="heatGroup" data-choose="${j}" aria-label="选择 ${esc(isPath() ? r.model : s.ma + ' 与 ' + s.mb)} 输入 ${cellValue('inp', r.inp)} 输出 ${outLabel(r)} N/C ${esc(r.nc)}" ${picked ? 'checked' : ''}>`;
      const content = (k, index) => {
        if (k === 'inp')
          return `<div class="lengths io-list">${r.parts
            .map((p) => {
              const tag = token(p.y) + '/' + token(p.pick.out);
              return editorAllowed(p)
                ? `<button type="button" data-editrow="${j}" data-input="${p.y}" aria-haspopup="dialog" aria-label="更换 ${token(p.y)} 的输出，当前 ${token(p.pick.out)}" class="io-choose ${p.changed ? 'replaced' : ''}" title="点击更换 ${token(p.y)} 输入对应的输出">${tag} <i></i></button>`
                : '<span>' + tag + '</span>';
            })
            .join('')}</div>`;
        if (['pairs', 'a', 'b'].includes(k)) {
          const v = cellValue(k, r[k]),
            units = k === 'pairs' ? '' : num(r['n' + k]) + ' 个工况';
          return `<button class="amount ${r[k] ? '' : 'nil'}" data-level="${j}" data-part="${k}" title="查看各输入长度和并发档位" aria-label="查看${fields[index + 1].l}，${v} ${units}"><b>${v}${k === 'pairs' ? ' ›' : ''}</b>${units ? '<small>' + units + '</small>' : ''}</button>`;
        }

        return esc(cellValue(k, r[k]));
      };
      return `<tr class="${picked ? 'picked' : ''}" data-hm-row="${j}"><td class="pin0">${choose}</td>${fields
        .slice(1)
        .map(({ k }, index) => {
          const title = cellValue(k, r[k]);
          return `<td class="${index === 0 ? 'pin1 ' : ''}col-${k}" title="${esc(title)}">${content(k, index)}</td>`;
        })
        .join('')}</tr>`;
    };
    const mark = (v) => (v ? '' : 'disabled');
    return `<div class="pick-tools"><div class="pick-left"><span>显示 ${vis.length} / ${all.length} 行　已选 <b>${chosen.length}</b> 行</span></div><div class="pick-actions">
 ${action('clearCols', '清除列筛选', mark(chips))}${action('order', '默认排序', mark(s.sort))}${action('widths', '恢复列宽', mark(Object.keys(s.widths).length))}${action('none', '清空选择', mark(chosen.length))}</div></div>
 ${chips ? '<div class="pick-chips">' + chips + '</div>' : ''}
 <div id="pick-sheet" data-scroll-key="heatmap-grid" tabindex="0" aria-label="热力图工况表"><table id="pick-grid" data-t108-static style="width:${wc}px"><colgroup>${fields.map((f) => `<col data-col="${f.k}" style="width:${s.widths[f.k] || f.w}px">`).join('')}</colgroup><thead><tr>${fields.map(head).join('')}</tr></thead><tbody>${vis.map(row).join('') || `<tr><td class="no-match" colspan="${fields.length}">没有匹配的工况，请调整筛选。<button class="hm-link" data-hm="first">清除工况筛选</button></td></tr>`}</tbody></table></div>
 <div class="pick-summary">${details || '<span>选择一行查看热力图。</span>'}<span>${chosen[0]?.parts.some((p) => p.changed) ? '<button data-hm="undoOutput" class="hm-link">恢复默认输出</button>' : chosen[0]?.parts.some(editorAllowed) ? '点击带箭头的输入 / 输出可更换该档输出。' : '每档输入为一组，点组数查看并发明细。'}</span></div>`;
  }

  function chooseRow(j) {
    const r = view.vis[j];
    if (!r || s.sel.includes(r.id)) return;
    s.sel = [r.id];
    s.mode = 'diff';
    zoom = -1;
    draw();
  }
  function levels(j, col) {
    const r = view.vis[j],
      [nameA, nameB] = labels();
    const title = esc(comboTitle());
    const bySide = (rs) =>
      rs.length
        ? rs
            .map(
              (t) =>
                'N ' + num(t.n) + ' · G ' + esc(t.prefixCount) + ' <small>（' + esc(t.runId) + '）</small>',
            )
            .join('<br>')
        : '—';
    const summary = r.parts
      .map(
        (p, n) =>
          `<tr data-partrow="${n}"><td><button type="button" data-openpart="${n}">${ioLabel(p.y, p.pick.out)}</button></td><td>${p.a}</td><td>${p.b}</td><td>${p.pairs} 对</td></tr>`,
      )
      .join('');
    const table = `<table class="group-table"><thead><tr><th>输入 / 输出</th><th>${nameA} 工况</th><th>${nameB} 工况</th><th>可配对</th></tr></thead><tbody>${summary}</tbody><tfoot><tr><td>合计</td><td>${r.na}</td><td>${r.nb}</td><td>${r.pairs} 对</td></tr></tfoot></table>`;
    openDrawer(
      '工况组明细 · 输出 ' + outLabel(r) + ' · N/C = ' + ncLabel(r.nc),
      `<h3>${title}</h3><p>${esc(r.en)} · 公共前缀 ${pct(r.prefix)} · 速率 ${esc(r.rate)} req/s</p><h3>${nameA} ${r.a} 组　${nameB} ${r.b} 组　可配对 ${r.pairs} 对</h3>${table}<div id="group-focus"></div><p>N 为总请求数，G 为前缀数量。编号对应活动基线的 Run。每侧按执行参数去重，只有唯一匹配的档位参与改善率计算。</p>`,
    );
    function show(n) {
      const p = r.parts[n];
      $('bh-detail')
        .querySelectorAll('[data-partrow]')
        .forEach((tr, index) => {
          tr.classList.toggle('activePart', index === n);
          tr.querySelector('button').setAttribute('aria-pressed', index === n);
        });
      const rows = p.cells
        .map((c) => {
          const [ls, rs] = [c.la, c.lb];
          return `<tr><td>${c.x}</td><td>${bySide(ls)}</td><td>${bySide(rs)}</td><td>${!ls.length ? '<span class="miss-one">仅 ' + nameB + '</span>' : !rs.length ? '<span class="miss-one">仅 ' + nameA + '</span>' : c.reason ? esc(c.reason) : '<b style="color:#007d87">可配对</b>'}</td></tr>`;
        })
        .join('');
      $('group-focus').innerHTML =
        `<h3>${ioLabel(p.y, p.pick.out)} · 并发档位</h3><table><thead><tr><th>并发</th><th>${nameA}</th><th>${nameB}</th><th>配对结果</th></tr></thead><tbody>${rows}</tbody></table>`;
    }
    $('bh-detail').querySelector('.group-table').onclick = (e) => {
      const tr = e.target.closest('[data-partrow]');
      if (tr) show(+tr.dataset.partrow);
    };
    show(
      Math.max(
        0,
        r.parts.findIndex((p) => !!p[col]),
      ),
    );
  }
  let floating = null,
    dragColumn = null;
  function endPopup() {
    if (floating) {
      floating.opener.setAttribute('aria-expanded', 'false');
      floating.el.remove();
      floating = null;
    }
  }
  function filterPopup(btn) {
    const k = btn.dataset.fil;
    if (floating?.opener === btn) {
      endPopup();
      return;
    }
    endPopup();
    const name = cols().find((f) => f.k === k).l,
      source = k === 'inp' ? view.all : view.list,
      values = distinct(k === 'inp' ? source.flatMap((r) => r.inp) : source.map((r) => String(r[k]))).sort(
        compareVal,
      );
    const chosen = new Set(s.filters[k] || values),
      el = document.createElement('div');
    el.className = 'pick-pop';
    el.role = 'dialog';
    el.setAttribute('aria-label', '筛选' + name);
    el.innerHTML = `<b>筛选 · ${name}</b><input type="search" aria-label="搜索筛选值" placeholder="搜索筛选值"><div class="mini-actions"><button data-mini="all">全选</button><button data-mini="none">清空</button></div><div class="mini-list"></div><div class="mini-foot"><button data-mini="reset">清除此列</button><button data-mini="cancel">取消</button><button class="primary" data-mini="apply">应用</button></div>`;
    $('bh-root').append(el);
    floating = { el, opener: btn };
    btn.setAttribute('aria-expanded', 'true');
    const search = el.querySelector('input'),
      panel = el.querySelector('.mini-list');
    const options = () =>
      values.filter((v) => foldText(cellValue(k, v) + ' ' + v).includes(foldText(search.value.trim())));
    const refresh = () => {
      panel.innerHTML =
        options()
          .map(
            (v) =>
              `<label><input type="checkbox" value="${esc(v)}" ${chosen.has(v) ? 'checked' : ''}><span>${esc(cellValue(k, v))}</span><small>${source.filter((r) => match(r, k) && (k === 'inp' ? r.inp.includes(v) : String(r[k]) === v)).length}</small></label>`,
          )
          .join('') || '<p>没有符合的值</p>';
      el.querySelector('[data-mini=apply]').disabled = !chosen.size;
    };
    refresh();
    search.oninput = refresh;
    panel.onchange = (e) => {
      const item = e.target;
      item.checked ? chosen.add(item.value) : chosen.delete(item.value);
      el.querySelector('[data-mini=apply]').disabled = !chosen.size;
    };
    const box = btn.getBoundingClientRect();
    floating.anchor = box;
    el.style.left = Math.max(6, Math.min(window.innerWidth - el.offsetWidth - 8, box.left - 66)) + 'px';
    el.style.top = Math.max(6, Math.min(window.innerHeight - el.offsetHeight - 8, box.bottom + 4)) + 'px';
    search.focus({ preventScroll: true });
    el.onclick = (e) => {
      const x = e.target.dataset.mini;
      if (!x) return;
      if (x === 'cancel') {
        endPopup();
        btn.focus({ preventScroll: true });
        return;
      }
      if (['none', 'all'].includes(x)) {
        options().forEach((v) => (x === 'all' ? chosen.add(v) : chosen.delete(v)));
        refresh();
        return;
      }
      if (x === 'reset' || chosen.size === values.length) delete s.filters[k];
      else s.filters[k] = [...chosen];
      endPopup();
      applyFilters();
    };
  }
  function applyFilters() {
    if (!s.sel?.length) s.sel = null;
    s.offset[0] = 0;
    s.mode = 'diff';
    zoom = -1;
    draw();
  }
  function frozenOffset() {
    const table = $('pick-grid');
    if (table)
      table.style.setProperty('--checkWidth', table.querySelector('th').getBoundingClientRect().width + 'px');
  }
  window.addEventListener('resize', frozenOffset);
  function columnWidth(el, w) {
    const k = el.dataset.hmGrab,
      colsEl = [...document.querySelectorAll('#pick-grid col')],
      one = document.querySelector('#pick-grid [data-col="' + k + '"]');
    if (!one) return;
    if (!dragColumn?.started && dragColumn) {
      dragColumn.started = true;
      for (const col of colsEl) {
        s.widths[col.dataset.col] = Math.round(col.getBoundingClientRect().width);
      }
      for (const c of colsEl) c.style.width = s.widths[c.dataset.col] + 'px';
    }
    s.widths[k] = Math.min(500, Math.max(55, Math.round(w)));
    one.style.width = s.widths[k] + 'px';
    $('pick-grid').style.width = colsEl.reduce((total, col) => total + parseInt(col.style.width), 0) + 'px';
    frozenOffset();
    document.querySelector('[data-hm=widths]').disabled = false;
  }
  document.addEventListener('pointerdown', (e) => {
    if (floating && !floating.el.contains(e.target) && !floating.opener.contains(e.target)) endPopup();
    const el = e.target.closest('[data-hm-grab]');
    if (!el || e.button !== 0) return;
    e.preventDefault();
    el.setPointerCapture(e.pointerId);
    dragColumn = { el, x: e.clientX, w: el.closest('th').getBoundingClientRect().width };
  });
  document.addEventListener('pointermove', (e) => {
    const d = dragColumn;
    if (d && Math.abs(e.clientX - d.x) > 1) columnWidth(d.el, d.w + e.clientX - d.x);
  });
  for (const type of ['pointerup', 'pointercancel'])
    document.addEventListener(type, () => (dragColumn = null));
  document.addEventListener('dblclick', (e) => {
    const k = e.target.dataset.hmGrab;
    if (k) {
      delete s.widths[k];
      draw();
    }
  });
  document.addEventListener('keydown', (e) => {
    if (floating && e.key === 'Escape') {
      e.stopImmediatePropagation();
      const b = floating.opener;
      endPopup();
      b.focus({ preventScroll: true });
    }
    if (e.target.dataset.hmGrab && ['ArrowRight', 'ArrowLeft'].includes(e.key)) {
      e.preventDefault();
      columnWidth(e.target, e.target.closest('th').offsetWidth + (e.key === 'ArrowRight' ? 10 : -10));
    }
  });
  window.addEventListener('resize', endPopup);
  window.addEventListener(
    'scroll',
    (e) => {
      if (!floating || floating.el.contains(e.target)) return;
      const now = floating.opener.getBoundingClientRect(),
        p = floating.anchor;
      if (!p || Math.abs(now.x - p.x) > 1 || Math.abs(now.y - p.y) > 1) endPopup();
    },
    true,
  );

  const cap = (i) => M[i][0] + ' (' + M[i][1] + ')';
  const diff = (c, i) => (c.reason ? null : dir(c.a, c.b, i));
  const sample = (c, i, mode = s.mode) =>
    mode === 'diff' ? diff(c, i) : valid(c[mode]?.[i]) ? +c[mode][i] : null;
  function statusOf(c, i) {
    if (c.reason) return c.reason;
    if (!valid(c.a[i]) || !valid(c.b[i])) return '指标缺失';
    if (+c.b[i] === 0) return '基准为零';
    return +c.b[i] < 0 ? '基准无效' : '';
  }
  const scale = (i) => {
    const nums = view.cells.map((c) => sample(c, i)).filter(valid);
    return { nums, lo: Math.min(...nums), hi: Math.max(...nums), mid: nums.length ? median(nums) : null };
  };
  const compact = (x) =>
    Math.abs(x) >= 1e6
      ? num(x / 1e6, 1) + 'M'
      : Math.abs(x) >= 1e4
        ? num(x / 1000, 1) + 'K'
        : Math.abs(x) >= 1000
          ? String(Math.round(x))
          : num(x, Math.abs(x) >= 100 ? 1 : Math.abs(x) >= 1 ? 2 : 3);
  const showDiff = (v, n = 1) =>
    Math.abs(v) > 0 && Math.abs(v) < 0.5 * 10 ** -n
      ? Math.abs(v) < 0.005
        ? '≈0'
        : signed(v, 2)
      : signed(v, n);
  function paint(c, i, range) {
    const v = sample(c, i);
    if (v === null) {
      const why = statusOf(c, i);
      if (why === '已筛除') return ['×', '#f2f3f4', '#8596a4'];
      if (why === '无记录') return ['—', '', '#8596a4'];
      return [
        why.startsWith('缺少')
          ? '单侧'
          : why === '多条候选'
            ? '多条'
            : why === '基准为零'
              ? '基准0'
              : why === '指标缺失'
                ? '缺值'
                : '待核',
        '#fff1d9',
        '#92510a',
      ];
    }
    if (s.mode !== 'diff') {
      const f = range.hi > range.lo ? (v - range.lo) / (range.hi - range.lo) : 0.45;
      return [
        compact(v),
        ['#edf6fc', '#cfe7f9', '#a2d4f1', '#68b4d6', '#207fa9', '#115581'][Math.round(f * 5)],
        f >= 0.7 ? '#fff' : '#102f45',
      ];
    }
    const mag = Math.abs(v),
      sign = v > 0;
    if (mag <= +s.near) return [showDiff(v), '#ebf1f5', '#374f64'];
    const index = mag < 3 ? 0 : mag < 5 ? 1 : mag < 10 ? 2 : mag < 20 ? 3 : mag < 40 ? 4 : 5;
    const col = (
      sign
        ? ['#cff1df', '#a8e4c7', '#74cca6', '#3a9c77', '#178157', '#0a6347']
        : ['#fce0df', '#fac7c7', '#f4a4a9', '#e06c77', '#bc4053', '#96263e']
    )[index];
    return [showDiff(v), col, index >= 4 ? '#fff' : sign ? '#092d21' : '#491720'];
  }
  function displayMatrix() {
    const columns = !rotate ? view.xs.map(String) : view.ys.map(axisLabel),
      rows = !rotate ? view.ys.map(axisLabel) : view.xs.map(String);
    const cells = !rotate ? view.cells : view.xs.flatMap((x) => view.cells.filter((c) => c.x === x));
    return {
      columns,
      rows,
      cells,
      axis: !rotate ? '最大并发数 →　输入长度 ↓' : '输入长度 →　最大并发数 ↓',
      corner: !rotate ? (mixed() ? '输入/输出' : '输入') : '并发',
    };
  }
  function metricPanel(i, p) {
    const mat = displayMatrix(),
      range = scale(i),
      mx = mat.columns.length,
      has = range.nums.length,
      mode = s.mode === 'diff',
      titles = {
        total: '吞吐表现',
        pertotal: '资源效率',
        out: '吞吐表现',
        perout: '资源效率',
        qps: '请求吞吐',
        ttft: '首 Token 时延',
        ttft90: '首 Token 时延',
        tpot: '后续 Token 时延',
        tpot90: '后续 Token 时延',
        time: '端到端时延',
      };
    const gap = mx > 8,
      sz = zoom !== -1 ? 74 : rotate && mixed() ? 65 : gap ? 37 : 39;
    const hh = `<div class="hm-title"><b>${titles[i]}</b><select aria-label="图 ${p + 1} 的性能指标" data-hm-slot="${p}">${measures.map((m) => option(String(m), cap(m), i)).join('')}</select><button type="button" class="enlarge" data-zoom="${p}" aria-label="${zoom === p ? '恢复四图' : '放大此图'}" title="${zoom === p ? '恢复四图' : '放大此图'}"><svg viewBox="0 0 24 24"><path d="${zoom === p ? 'M9 3v6H3m12-6v6h6M3 15h6v6m6 0v-6h6' : 'M3 9V3h6M15 3h6v6M3 15v6h6m6 0h6v-6'}"/></svg></button></div>`;

    const axes = `<span class="mx my">${mat.corner}</span>${mat.columns.map((x, index) => '<span class="mx" ' + (!rotate ? 'data-x="' + view.xs[index] : 'data-y="' + view.ys[index]) + '">' + x + '</span>').join('')}`;
    const cells = mat.cells
      .map((c, j) => {
        const [t, bg, fg] = paint(c, i, range);
        return (
          (j % mx === 0
            ? `<span class="mx my" ${!rotate ? 'data-y="' + c.y + '"' : 'data-x="' + c.x + '"'}>${!rotate ? axisLabel(c.y) : c.x}</span>`
            : '') +
          `<button class="hc ${String(t).length > 5 ? 'long-value' : ''}" data-hm-cell="${c.id}" data-i="${i}" aria-label="${c.row}，输出 ${outAt(c)}，并发 ${c.x}，${M[i][0]} ${sample(c, i) == null ? esc(statusOf(c, i)) : mode ? t + '%' : num(sample(c, i)) + ' ' + M[i][1]}，查看工况" style="${bg ? 'background:' + bg + ';' : ''}color:${fg}">${t}</button>`
        );
      })
      .join('');

    const worst = mode
      ? view.cells
          .filter((c) => valid(diff(c, i)) && diff(c, i) < -Number(s.near))
          .sort((a, b) => diff(a, i) - diff(b, i))[0]
      : null;
    const focus = worst
      ? `<button class="retreat" data-worst="${worst.id}" title="查看相对下降最多的工况">${isPath() ? 'A 最大落后' : '最大回退'} ${showDiff(diff(worst, i), 2)}% · ${axisLabel(worst.y)} / 并发 ${worst.x} ›</button>`
      : '';
    const stats = has
      ? mode
        ? `<span>改善率中位数 <b>${showDiff(range.mid, 2)}%</b></span><span>A 较优 ${range.nums.filter((v) => v > +s.near).length} · 接近 ${range.nums.filter((v) => Math.abs(v) <= +s.near).length} · B 较优 ${range.nums.filter((v) => v < -s.near).length}</span>`
        : `<span>实测 ${has} 项</span><span>${num(range.lo)} – ${num(range.hi)} ${M[i][1]}</span>`
      : '<span>当前没有可计算的' + (mode ? '改善率' : '实测值') + '</span>';
    return `<section class="hm-card" aria-label="${cap(i)}">${hh}<div class="hm-scroll" data-scroll-key="heatmap-chart-${p}"><div class="hm-matrix ${mixed() ? 'io-mixed' : ''} ${gap ? 'manycols' : ''}" style="grid-template-columns:${!rotate && mixed() ? 76 : zoom === -1 ? 37 : 55}px repeat(${mx},minmax(${sz}px,1fr))">${axes}${cells}</div></div><div class="hm-stats">${stats}</div>${focus}</section>`;
  }
  function mapContent() {
    const d = s.mode === 'diff',
      A = 'A',
      B = 'B';
    const tools = `<div class="hm-tools"><div class="hm-mode">${[
      ['diff', '相对改善 (%)'],
      ['a', A + ' 实测'],
      ['b', B + ' 实测'],
    ]
      .map(([v, t]) => `<button data-hm-mode="${v}" aria-pressed="${s.mode === v}">${t}</button>`)
      .join(
        '',
      )}</div><div class="hm-ops">${action('rotate', icon('pair') + ' 交换坐标轴')}${d ? `<label>接近范围 <select data-hm-field="near">${['0', '0.5', '1', '3', '5'].map((t) => option(t, '±' + t + '%', s.near)).join('')}</select></label>` : ''}</div></div>`;
    const keys = d
      ? `<span><i style="background:linear-gradient(to right,#cff1df,#0a6347)"></i>${A} 较优</span><span><i style="background:#ebf1f5"></i>接近</span><span><i style="background:linear-gradient(to right,#fce0df,#96263e)"></i>${B} 较优</span>`
      : '<span><i style="background:linear-gradient(to right,#edf6fc,#115581)"></i>各图由浅到深表示实测值从低到高</span>';
    return `<section class="b7card">${tools}<div class="ab-caption"><strong>${sceneName()}</strong><span><b>A</b> ${esc(view.A)}</span><span><b>B</b> ${esc(view.B)}</span><span>${esc(view.chosen[0].r.phase)} · ${view.count} 对 · 输出 ${outLabel(s)} · N/C ${num(s.nc)} · 前缀 ${pct(s.prefix)} · 速率 ${num(s.rate)} req/s</span></div><div class="hm-key">${keys}${view.cells.some((c) => s.metrics.some((i) => sample(c, i) == null && !['无记录', '已筛除'].includes(c.reason))) ? '<span><i style="background:#fff1d9"></i>单侧或待核</span>' : ''}<span><i class="hatch"></i>无记录</span>${s.filters.inp ? '<span>× 已筛除</span>' : ''}<span class="keyRight">${displayMatrix().axis} ${d ? ' · 吞吐升高、时延降低为正' : ''}</span></div><div class="hm-panels ${zoom !== -1 ? 'single' : ''}">${s.metrics.map((i, p) => (zoom === -1 || zoom === p ? metricPanel(i, p) : '')).join('')}</div></section>`;
  }
  function draw() {
    endPopup();
    clearHover();
    view = controls();
    const short = view.cells && s.folded;
    const home = origin === 'caseCompare' ? '双路径对比' : '基线对比';
    const title = `<div class="hm-head"><h1>基线热力图</h1><div class="hm-ops">${short ? action('fold', '展开筛选 ﹀') : ''}${action('backHome', '‹ 返回' + home)}${action('reset', '重置')}${canExport() ? action('png', '导出 PNG', view.cells ? '' : 'disabled') + action('export', '导出矩阵 CSV', view.cells ? '' : 'disabled') : ''}</div></div>`;
    const tabs = `<div class="hm-top"><div class="hm-scope"><strong>${short ? sceneName() : '基线选择'}</strong> ${picks.length && !short ? action('find', icon('search') + ' 查找组合 (' + picks.length + ')') : ''}</div><div class="hm-scope">${labelScope + ' · 固定负载 ' + pool.length + ' 条 · 轴内 ' + inAxis.length + ' 条' + (inAxis.length > usable.length ? ' · 关键字段不全或无效 ' + (inAxis.length - usable.length) + ' 条' : '')} ${pool.length > inAxis.length ? '<button class="hm-link" data-hm="outside">轴外 ' + (pool.length - inAxis.length) + ' 条</button>' : ''} ${fromFilter ? '<button class="hm-link" data-hm="all">使用全部基线</button>' : ''} ${view.cells ? '<button class="hm-link" data-hm="fold" aria-expanded="' + !short + '">' + (short ? '展开筛选 ﹀' : '收起筛选 ︿') + '</button>' : ''}</div></div>`;
    $('crumb').innerHTML = '模型性能基线　/　' + home + '　/　<strong>热力图</strong>';
    $('bh-body').innerHTML =
      `<div class="heatwork ${short ? 'collapsed' : ''}" id="bh-view">${title}${short ? view.warning || '' : `<section class="b7card">${sceneBar()}${tabs}${view.html}${view.warning || ''}</section>`}${view.cells ? mapContent() : ''}</div>`;
    const sh = $('pick-sheet');
    if (sh) {
      frozenOffset();
      sh.scrollTop = s.offset[0];
      sh.scrollLeft = s.offset[1];
      sh.onscroll = () => {
        if (sh.isConnected) s.offset = [sh.scrollTop, sh.scrollLeft];
      };
    }
    const all = [...document.querySelectorAll('.hm-scroll')];
    for (const el of all)
      el.onscroll = () => {
        for (const other of all) if (other.scrollLeft !== el.scrollLeft) other.scrollLeft = el.scrollLeft;
      };
  }

  function metricTable(c, mini = false) {
    return `<table><thead><tr><th>指标</th><th>A</th><th>B</th><th>改善率</th></tr></thead><tbody>${s.metrics.map((i) => `<tr><td>${cap(i)}</td><td>${num(c.a?.[i])}</td><td>${num(c.b?.[i])}</td><td>${diff(c, i) === null ? (mini ? '—' : esc(statusOf(c, i))) : showDiff(diff(c, i), 2) + '%'}</td></tr>`).join('')}</tbody></table>`;
  }
  function clearHover() {
    if (!$('bh-tip')) return;
    document.querySelectorAll('#bh-root .hm-matrix .lit').forEach((e) => e.classList.remove('lit'));
    $('bh-tip').hidden = true;
  }
  function hover(el) {
    const c = view.cells[+el.dataset.hmCell],
      t = $('bh-tip');
    if (!c) return;
    clearHover();
    $('bh-root')
      .querySelectorAll('[data-hm-cell="' + c.id + '"],[data-x="' + c.x + '"],[data-y="' + c.y + '"]')
      .forEach((e) => e.classList.add('lit'));
    t.innerHTML = `<b>${c.row} / ${outAt(c)} · 并发 ${c.x} · N/C ${num(s.nc)}</b><p>${c.reason ? esc(c.reason) : esc(comboTitle()) + (c.a?.prefixCount !== c.b?.prefixCount ? ' · G 不同' : '')}</p>${metricTable(c, true)}<p>点击格子查看工况和Run 编号</p>`;
    t.hidden = false;
    const box = el.getBoundingClientRect(),
      h = t.offsetHeight,
      w = t.offsetWidth;
    t.style.left = Math.max(6, Math.min(innerWidth - w - 8, box.left + box.width / 2 - w / 2)) + 'px';
    t.style.top =
      Math.max(6, box.top - h - 8 > 0 ? box.top - h - 8 : Math.min(innerHeight - h - 6, box.bottom + 8)) +
      'px';
  }
  function openDrawer(title, body) {
    clearHover();
    $('bh-dtitle').textContent = title;
    $('bh-detail').innerHTML = body;
    $('bh-drawer').showModal();
    $('bh-drawer').scrollTop = 0;
  }
  function showCell(id) {
    const c = view.cells[id],
      a = c.a,
      b = c.b;
    const pairs = [
      ['模型', 'model'],
      ['软件版本', 'version'],
      ['测试路径', 'path'],
      ['测试方式', 'phase'],
      ['设备', 'device'],
      ['部署形态', 'deploy'],
      ['P 实例', 'pi'],
      ['D 实例', 'di'],
      ['总卡数', 'cards'],
      ['数据格式', 'quant'],
      ['并行策略', 'parallel'],
      ['上下文长度', 'context'],
      ['输入 Token', 'input'],
      ['输出 Token', 'output'],
      ['公共前缀比例', 'prefixRatio'],
      ['总请求数 N', 'n'],
      ['最大并发数 C', 'c'],
      ['请求速率 R', 'rate'],
      ['前缀数量 G', 'prefixCount'],
      ['TTFT 目标 (s)', 'cttft'],
      ['TPOT 目标 (ms)', 'ctpot'],
      ['标准用例', 'caseid'],
      ['验收信息', 'status'],
      ['Run 编号', 'runId'],
      ...(paCapabilities().export ? [['原始来源', 'source']] : []),
    ];
    const val = (r, k) =>
      r && ['pi', 'di'].includes(k) && pd(r) === '不适用' ? '不适用' : esc(r?.[k] ?? '—');
    const tab = `<table class="hm-raw"><thead><tr><th>字段</th><th>A · 对比侧</th><th>B · 基准侧</th></tr></thead><tbody>${pairs.map(([t, k]) => `<tr><td>${t}</td><td>${val(a, k)}</td><td>${val(b, k)}</td></tr>`).join('')}</tbody></table>`;
    const more =
      c.reason === '多条候选'
        ? '<p>请进一步限定前缀数量等条件。候选 Run 编号为 ' +
          [...c.la, ...c.lb].map((r) => esc(r.runId)).join('、') +
          '。</p>'
        : '';
    openDrawer(
      c.row + ' / ' + outAt(c) + ' · 最大并发 ' + c.x + ' · N/C = ' + num(s.nc),
      `<h3>${sceneName()} · ${esc(view.A)} 相对 ${esc(view.B)}</h3><p>${esc(view.grade)} · 固定负载</p>
 ${c.reason ? note(esc(c.reason) + '，不计算改善率。', true) + more : view.warning || ''}
 ${a || b ? '<h3>四项指标实测</h3>' + metricTable(c) + '<p>正值表示 A 表现更好。改善率以 B 为分母，时延按降幅计算。</p><h3>工况与数据来源</h3>' + tab : '<p>查看其他并发档位，或调整当前筛选。</p>'}<p>来源为当前活动基线，结果仅描述本次实测。</p>`,
    );
  }

  function outside() {
    const rs = pool.filter((r) => !AXIS.includes(+r.input));
    openDrawer(
      '轴外输入 · ' + rs.length + ' 条',
      `<p>输入长度固定为 ${AXIS.map(token).join('、')}。以下实测保留在活动基线中，不参与组合推荐和热力图计算。</p><table><thead><tr><th>Run 编号</th><th>模型 / 路径 / 版本</th><th>输入 Token</th></tr></thead><tbody>${rs.map((r) => '<tr><td>' + esc(r.runId) + '</td><td>' + esc(cName(r)) + '</td><td>' + num(r.input) + '</td></tr>').join('')}</tbody></table>`,
    );
  }
  function saveBlob(blob, type) {
    if (!canExport()) return;
    if (!blob) {
      toast('导出失败');
      return;
    }
    const link = document.createElement('a');
    link.href = URL.createObjectURL(blob);
    link.download =
      sceneName() + '_热力图_输出' + (mixed() ? '按输入设置' : token(s.out)) + '_NC' + s.nc + '.' + type;
    link.click();
    setTimeout(() => URL.revokeObjectURL(link.href), 2000);
  }
  function exportCsv() {
    const cols = [
      '场景',
      '测试方式',
      '对比侧',
      '基准侧',
      '模型A',
      '软件版本A',
      '模型B',
      '软件版本B',
      '输入Token',
      '输出Token',
      '最大并发',
      'N/C',
      '前缀比例',
      '速率req/s',
      '指标',
      '单位',
      '对比结果',
      'A实测',
      'B实测',
      '改善率(%)',
      '接近范围(±%)',
      '比较口径',
      '对比侧部署',
      '基准侧部署',
      '筛选前缀数量',
      '筛选输入Token',
    ];
    const fields = [
      'path',
      'n',
      'c',
      'prefixCount',
      'device',
      'deploy',
      'pi',
      'di',
      'cards',
      'quant',
      'parallel',
      'cttft',
      'ctpot',
      'status',
      'runId',
    ];
    const labels = [
      '路径',
      '请求数',
      '并发数',
      '前缀数量',
      '设备',
      '部署',
      'P实例',
      'D实例',
      '卡数',
      '格式',
      '并行策略',
      'TTFT目标(s)',
      'TPOT目标(ms)',
      '验收',
      'Run 编号',
    ];
    const lines = [[...cols, ...['A', 'B'].flatMap((side) => labels.map((l) => side + l))]];
    for (const c of view.cells)
      for (const i of s.metrics) {
        const v = diff(c, i);
        lines.push([
          sceneName(),
          view.chosen[0].r.phase,
          view.A,
          view.B,
          s.ma,
          s.va,
          s.mb,
          s.vb,
          c.y,
          c.out,
          c.x,
          s.nc,
          s.prefix,
          s.rate,
          ...M[i],
          statusOf(c, i) || (Math.abs(v) <= +s.near ? '接近' : v > 0 ? 'A较优' : 'B较优'),
          c.a?.[i],
          c.b?.[i],
          v,
          s.near,
          view.grade,
          setup(s.a),
          setup(s.b),
          s.g === '*' ? '不限' : s.g === 'same' ? '仅同 G' : s.g,
          s.filters.inp?.join('|') || '全部',
          ...[c.a, c.b].flatMap((r) => fields.map((k) => r?.[k])),
        ]);
      }

    const quote = (v) => {
      const str = String(v ?? '');
      return '"' + (/^\s*[=+@-]/.test(str) && !valid(v) ? "'" : '') + str.replaceAll('"', '""') + '"';
    };
    saveBlob(
      new Blob(['\ufeff' + lines.map((r) => r.map(quote).join(',')).join('\r\n')], {
        type: 'text/csv;charset=utf-8',
      }),
      'csv',
    );
  }
  function exportPng() {
    const mat = displayMatrix(),
      ds = s.mode === 'diff',
      cw = 92,
      rh = 49,
      w = Math.max(855, mat.columns.length * (mixed() && rotate ? 116 : cw) + 165),
      h = mat.rows.length * rh + 119,
      W = w * 2 + 72,
      H = h * 2 + 274;
    const cv = document.createElement('canvas');
    cv.width = W * 1.5;
    cv.height = H * 1.5;
    const ctx = cv.getContext('2d');
    ctx.scale(1.5, 1.5);
    function box(x, y, w, h, bg, rad = 0) {
      ctx.fillStyle = bg;
      ctx.beginPath();
      ctx.roundRect(x, y, w, h, rad);
      ctx.fill();
    }
    function label(t, x, y, n = 18, color = '#153347', center = false, bold = false) {
      ctx.font = (bold ? '600 ' : '') + n + 'px "Microsoft YaHei",sans-serif';
      ctx.textAlign = center ? 'center' : 'left';
      ctx.fillStyle = color;
      ctx.fillText(t, x, y);
    }
    box(0, 0, W, H, '#eff4f7');
    label(
      'Performance LAB   /   ' +
        sceneName() +
        '   /   ' +
        (ds ? '相对改善率 (%)' : s.mode.toUpperCase() + ' 实测'),
      26,
      41,
      26,
      '#0a5566',
      false,
      true,
    );

    label(comboTitle() + '     ·     ' + view.grade, 26, 77, 21);
    label(
      'A  ' +
        setup(s.a) +
        '     /     B  ' +
        setup(s.b) +
        (s.filters.inp ? '     ·     已选输入 ' + s.filters.inp.map(token).join('、') : ''),
      26,
      110,
      18,
      '#496679',
    );
    label(
      '固定负载  ·  ' +
        view.chosen[0].r.phase +
        '  ·  输出 ' +
        outLabel(s) +
        '  ·  公共前缀 ' +
        pct(s.prefix) +
        '  ·  N/C ' +
        num(s.nc) +
        '  ·  速率 ' +
        s.rate +
        ' req/s  ·  前缀数量 ' +
        (s.g === '*' ? '不限' : s.g === 'same' ? '仅同 G' : s.g) +
        '  ·  工况 ' +
        view.count +
        ' 对  ·  ' +
        mat.axis,
      26,
      145,
    );
    label(
      ds
        ? '绿色 A 较优     红色 B 较优     灰色 接近 ±' + s.near + '%     吞吐升高、时延降低为正    — 无记录'
        : '每张图独立着色，颜色越深实测值越高。— 无记录',
      26,
      179,
      18,
      '#496679',
    );
    s.metrics.forEach((i, p) => {
      const left = mixed() && !rotate ? 137 : 83,
        ox = 24 + (p % 2) * (w + 24),
        oy = 203 + Math.floor(p / 2) * (h + 20),
        step = (w - left - 19) / mat.columns.length,
        range = scale(i);
      box(ox, oy, w, h, 'white', 10);
      label(cap(i), ox + 20, oy + 37, 22, '#153347', false, true);
      label(mat.corner, ox + 20, oy + 75);
      mat.columns.forEach((x, j) => label(x, ox + left + step * (j + 0.5), oy + 75, 18, '#48647d', true));
      mat.rows.forEach((y, j) => label(y, ox + 20, oy + 116 + j * rh));
      mat.cells.forEach((c, k) => {
        const [t, bg, fg] = paint(c, i, range),
          x = ox + left + step * (k % mat.columns.length),
          y = oy + 87 + Math.floor(k / mat.columns.length) * rh;
        box(x, y, step - 6, rh - 6, bg || '#f4f7fa', 6);
        label(t, x + step / 2 - 3, y + 29, 19, fg, true, true);
      });
    });
    label('来源  Performance LAB 活动基线   ·   仅反映配对实测差异', 25, H - 15, 16, '#547083');
    cv.toBlob((blob) => saveBlob(blob, 'png'));
  }
  function openOutput(j, y) {
    const row = view.vis[j],
      part = row?.parts.find((p) => p.y === y);
    if (!part || !editorAllowed(part)) return;
    editing = { row, part, next: part.pick.out };
    const title = '更换 ' + token(y) + ' 输入的输出长度';
    const list = part.choices
      .map((o) => {
        const selected = o.out === editing.next,
          live = o === part.pick,
          def = o === part.def,
          off = !o.ok.length && !live;
        return `<label class="io-option ${off ? 'off' : ''}"><input type="radio" name="new-output" value="${o.out}" ${off ? 'disabled' : ''} ${selected ? 'checked' : ''}><span class="io-option-title"><b>${ioLabel(y, o.out)}</b> ${live ? '<small>当前</small>' : def ? '<small>默认</small>' : ''}</span>
   <strong>${o.ok.length} 对</strong><span class="io-slots">${o.ok.length ? '可配对并发　' + o.ok.join('、') : esc(o.reason) + '，暂不可替换'}</span></label>`;
      })
      .join('');
    openDrawer(
      title,
      `<section class="io-editor">
 <div class="io-context"><strong>${esc(row.model)}${scene === 'model' ? ' / ' + esc(s.mb) : ''}</strong>　${sceneName()} · 前缀 ${pct(row.prefix)} · R ${num(row.rate)} · N/C ${num(row.nc)}</div>
 <p>同步切换 A、B 两侧的全部并发档位。其余输入保持不变。</p>
 <div class="io-options" role="radiogroup" aria-label="选择输出长度">${list}</div>
 <div id="io-preview" aria-live="polite"></div>
 <div class="io-footer"><button data-hm="close">取消</button><button class="io-apply" data-hm="applyOutput">应用替换</button></div></section>`,
    );
    updatePreview();
  }
  function updatePreview() {
    const { row, part, next } = editing,
      now = part.pick,
      target = part.choices.find((o) => o.out === next);
    const cnt = row.pairs - now.ok.length + target.ok.length,
      changed = now !== target;
    const removed = now.ok.filter((x) => !target.ok.includes(x)),
      added = target.ok.filter((x) => !now.ok.includes(x));
    const delta = changed ? '<span> → </span><b>' + cnt + ' 对</b>' : '';
    const missing = removed.filter((x) => !target.rows.some((r) => +r.c === x)),
      partial = removed.filter((x) => !missing.includes(x));
    const notes = [
      missing.length ? '并发 ' + missing.join('、') + ' 无记录，将留空。' : '',
      partial.length ? '并发 ' + partial.join('、') + ' 未能配对。' : '',
      added.length ? '新增可配对并发 ' + added.join('、') + '。' : '',
    ].filter(Boolean);
    $('io-preview').innerHTML = `<div>本行可配对工况　<strong>${row.pairs} 对</strong>${delta}</div>
 <p>${changed ? (notes.join('') || '可配对的并发档位不变。') + (removed.length ? '不沿用原输出的结果。' : '') : '选择另一种输出后，可预览配对变化。'}</p>`;
    $('bh-detail').querySelector('.io-apply').disabled = !changed || !target.ok.length;
  }
  function applyOutput() {
    const { row, part, next } = editing;
    if (!part.choices.some((o) => o.out === next && o.ok.length)) return;
    const choices = (s.edits[row.hash] ??= {});
    if (next === part.def.out) delete choices[part.y];
    else choices[part.y] = next;
    s.sel = [row.id];
    $('bh-drawer').close();
    refreshOutputs(row.id);
  }
  function refreshOutputs(id) {
    draw();
    if (!view.chosen.some((r) => r.id === id)) toast('工况已更新，当前筛选条件隐藏了这一行。');
  }

  document.addEventListener('click', (e) => {
    if (!e.target.closest('#bh-root')) return;
    const row = e.target.closest('tr[data-hm-row]');
    if (row && !e.target.closest('button,input')) {
      chooseRow(+row.dataset.hmRow);
      return;
    }
    const el = e.target.closest('button');

    if (!el || el.disabled) return;
    const d = el.dataset;

    if (d.level != null) {
      levels(+d.level, d.part);
      return;
    }
    if (d.hmSort) {
      s.asc = s.sort !== d.hmSort || !s.asc;
      s.sort = d.hmSort;
      s.offset[0] = 0;
      draw();
      return;
    }
    if (d.fil) {
      filterPopup(el);
      return;
    }
    if (d.hmDrop) {
      delete s.filters[d.hmDrop];
      applyFilters();
      return;
    }
    if (d.scene) {
      useScene(d.scene);
      return;
    }
    if (d.editrow != null) {
      openOutput(+d.editrow, +d.input);
      return;
    }
    if (d.quick != null) {
      pickCombo(+d.quick);
      return;
    }
    if (d.hmMode) {
      s.mode = d.hmMode;
      draw();
      return;
    }
    if (d.zoom != null) {
      zoom = zoom === +d.zoom ? -1 : +d.zoom;
      draw();
      return;
    }
    if (d.worst != null) {
      showCell(+d.worst);
      return;
    }
    if (d.hmCell != null) {
      showCell(+d.hmCell);
      return;
    }
    switch (d.hm) {
      case 'applyOutput':
        applyOutput();
        break;
      case 'undoOutput': {
        const r = view.chosen[0];
        if (r) {
          delete s.edits[r.hash];
          refreshOutputs(r.id);
        }
        break;
      }

      case 'rules':
        rules();
        break;
      case 'rotate':
        rotate = !rotate;
        draw();
        break;
      case 'close':
        $('bh-drawer').close();
        break;

      case 'backHome':
        back();
        break;

      case 'reset':
        delete memo[scene];
        rotate = false;
        useScene(scene, false);
        break;
      case 'first':
        s.g = s.output = s.status = '*';
        s.folded = false;
        resetGrid();
        draw();
        break;
      case 'find':
        allMatches();
        break;
      case 'outside':
        outside();
        break;
      case 'order':
        s.sort = '';
        s.offset[0] = 0;
        draw();
        break;
      case 'widths':
        s.widths = {};
        s.offset[1] = 0;
        draw();
        break;
      case 'clearCols':
        s.filters = {};
        applyFilters();
        break;
      case 'none':
        s.sel = [];
        zoom = -1;
        draw();
        break;

      case 'fold':
        s.folded = !s.folded;
        draw();
        if (innerWidth > 940)
          window.scrollTo(0, Math.max(0, window.scrollY + $('bh-view').getBoundingClientRect().top - 55));
        break;
      case 'all':
        pool = fixed;
        fromFilter = false;
        labelScope = '全部基线';
        resetAB();
        break;
      case 'swap':
        {
          [s.a, s.b] = [s.b, s.a];
          if (s.status === 'a' || s.status === 'b') s.status = s.status === 'a' ? 'b' : 'a';
          const a = s.filters.a,
            b = s.filters.b;
          delete s.filters.a;
          delete s.filters.b;
          if (a) s.filters.b = a;
          if (b) s.filters.a = b;
        }
        s.mode = 'diff';
        draw();
        break;
      case 'export':
        if (canExport()) exportCsv();
        break;
      case 'png':
        if (canExport()) exportPng();
        break;
    }
  });
  document.addEventListener('change', (e) => {
    if (!e.target.closest('#bh-root')) return;
    const el = e.target,
      d = el.dataset;
    if (el.name === 'new-output') {
      editing.next = el.value;
      updatePreview();
      return;
    }

    if (d.choose != null) {
      chooseRow(+d.choose);
      return;
    }

    if (d.hmField) return changeField(d.hmField, el.value);
    if (d.hmSlot != null) {
      const j = +d.hmSlot,
        k = s.metrics.indexOf(el.value);
      if (k !== -1) s.metrics[k] = s.metrics[j];
      s.metrics[j] = el.value;
      draw();
      document.querySelector('[data-hm-slot="' + j + '"]')?.focus({ preventScroll: true });
    }
  });
  for (const type of ['pointerover', 'focusin'])
    document.addEventListener(type, (e) => {
      const el = e.target.closest?.('[data-hm-cell]');
      if (el && $('bh-drawer') && !$('bh-drawer').open) hover(el);
    });
  for (const type of ['pointerout', 'focusout'])
    document.addEventListener(type, (e) => {
      if (e.target.closest?.('[data-hm-cell]')) clearHover();
    });
  window.addEventListener('scroll', clearHover, true);
  window.addEventListener('resize', clearHover);
  window.addEventListener('keydown', (e) => {
    if (e.key === 'Escape' && $('bh-drawer') && !$('bh-drawer').open) {
      clearHover();
      if (S.view === 'heatmap' && zoom !== -1) {
        zoom = -1;
        draw();
      }
    }
  });

  return { mount, openButton, frame };
})();
