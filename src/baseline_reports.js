// Both legacy URLs open this report. Filters operate on the active projection only.
const baselineReports = (() => {
  const facets = [
    ['version', '软件版本'], ['device', '硬件设备'], ['model', '模型'], ['path', '测试路径'],
    ['cards', '卡数'], ['scene', '场景'], ['seq', '输入 / 输出'], ['prefixRatio', '公共前缀比例']
  ];
  const collator = new Intl.Collator('zh-CN', {numeric:true});
  let menu;

  function value(r, key) {
    if (key === 'seq') return v7short(r.input) + '/' + v7short(r.output);
    if (key === 'prefixRatio') return showPrefixRatio(r.prefixRatio, r.phase);
    if (key === 'path') return v7route(r);
    return v7disp(r[key]);
  }

  function display(key, v) {
    if (key === 'cards' && v7n(v) !== null) return v + ' 卡';
    if (key === 'prefixRatio' && v7n(v) !== null) return Number((v * 100).toPrecision(12)) + '%';
    return v;
  }

  function pool() {
    return v7rows().filter(r => B7.showTheory || !r.theory);
  }

  function rows(ignore = '') {
    const active = Object.entries(B7.reportFilters).filter(([key]) => key !== ignore);
    return pool().filter(r => active.every(([key, selected]) => selected.has(value(r, key))));
  }

  function field([key, name]) {
    const selected = B7.reportFilters[key];
    const labels = selected ? [...selected].map(v => display(key, v)) : [];
    const description = labels.join('、') || '全部';
    const summary = labels.length > 2 || description.length > 22 ? '已选 ' + labels.length + ' 项' : description;
    return `<div class="rc-field"><span>${name}</span>
      <button type="button" data-rc-pick="${key}" class="${selected?'rc-selected':''}" aria-label="${name} · ${esc(description)}"
        aria-expanded="false" aria-haspopup="dialog" title="${esc(description)}"><span>${esc(summary)}</span></button></div>`;
  }

  function close(restore = false) {
    if (!menu) return;
    const {node, button} = menu;
    menu = null;
    node.remove();
    button.setAttribute('aria-expanded', 'false');
    if (restore) button.focus({preventScroll:true});
  }

  function place() {
    if (!menu) return;
    const {node, button} = menu;
    const rect = button.getBoundingClientRect();
    const width = Math.min(Math.max(235, rect.width), document.documentElement.clientWidth - 24);
    node.style.width = width + 'px';
    node.style.left = Math.max(8, Math.min(rect.left, document.documentElement.clientWidth - width - 12)) + 'px';
    const h = node.offsetHeight;
    const above = rect.bottom + h + 12 > innerHeight && rect.top > h + 12;
    node.style.top = Math.max(6, Math.min(innerHeight-h-6, above ? rect.top-h-5 : rect.bottom+5)) + 'px';
  }

  function commit(key, selection) {
    if (selection.size) B7.reportFilters[key] = selection;
    else delete B7.reportFilters[key];
    close();
    v7refresh();
    document.querySelector(`[data-rc-pick="${key}"]`)?.focus({preventScroll:true});
  }

  function open(button) {
    if (menu?.button === button) return close(true);
    close();
    const key = button.dataset.rcPick;
    const name = facets.find(([k]) => k === key)[1];
    const selected = B7.reportFilters[key] || new Set();
    // Include zero-count options to explain incompatible combinations and allow recovery.
    const items = new Map(pool().map(r => [value(r,key), r]));
    const candidates = rows(key);
    const counts = new Map();
    for (const r of candidates) {
      const v = value(r, key);
      counts.set(v, (counts.get(v) || 0) + 1);
    }
    const options = [...new Set([...items.keys(), ...selected])].sort((a,b) => {
      if (key === 'seq' && items.has(a) && items.has(b)) {
        const x = items.get(a), y = items.get(b);
        return x.input-y.input || x.output-y.output || collator.compare(a,b);
      }
      return key === 'version' ? collator.compare(b,a) : collator.compare(a,b);
    });
    const node = document.createElement('div');
    node.className = 'rc-popup';
    node.setAttribute('role', 'dialog');
    node.setAttribute('aria-label', name + '筛选');
    node.innerHTML = `<div class="rc-pop-title"><b>${name}</b><span>可多选</span></div>
      <div class="rc-options"><label><input type="checkbox" data-rc-all>全部<small>${candidates.length}</small></label>
      ${options.map((v,i) => `<label><input type="checkbox" data-rc-option="${i}" ${selected.has(v)?'checked':''}>
        ${esc(display(key,v))}<small>${counts.get(v)||0}</small></label>`).join('')}</div>
      <div class="rc-pop-foot"><span role="status"></span><button data-rc-cancel>取消</button>
      <button class="primary" data-rc-apply>应用</button></div>`;
    button.closest('.rc-report').append(node);
    menu = {button, node};
    const all = node.querySelector('[data-rc-all]');
    function update() {
      const chosen = [...node.querySelectorAll('[data-rc-option]:checked')].map(el => options[el.dataset.rcOption]);
      all.checked = !chosen.length;
      const n = chosen.length ? chosen.reduce((sum,v) => sum + (counts.get(v)||0), 0) : candidates.length;
      node.querySelector('[role=status]').textContent = n + ' 条';
      return new Set(chosen);
    }
    node.onchange = e => {
      if (e.target === all) node.querySelectorAll('[data-rc-option]').forEach(el => el.checked = false);
      update();
    };
    node.querySelector('[data-rc-cancel]').onclick = () => close(true);
    node.querySelector('[data-rc-apply]').onclick = () => commit(key, update());
    node.onkeydown = e => {
      if (e.key === 'Escape') { e.preventDefault(); close(true); }
      if (e.key === 'Enter' && e.target.matches('input')) { e.preventDefault(); commit(key, update()); }
    };
    node.onfocusout = e => {
      if (e.relatedTarget && !node.contains(e.relatedTarget) && !button.contains(e.relatedTarget)) close();
    };
    button.setAttribute('aria-expanded', 'true');
    update();
    place();
    all.focus({preventScroll:true});
  }

  function fixedMetric(r) {
    if (r.scene === '低时延（SLO寻优）') return 'tpot';
    if (r.scene === '纯P（TTFT寻优）') return 'ttft';
    return '';
  }

  function filters(list) {
    const fixed = list.length && fixedMetric(list[0]);
    const locked = fixed && list.every(r => fixedMetric(r) === fixed);
    const metric = locked ? fixed : B7.reportMetric;
    const total = key => v7opts(list,key).length;
    const theory = B7.showTheory || v7rows().some(r => r.theory);
    return `<div class="rc-page-title"><h1>版本与硬件分析</h1>
        <button class="b7plain" data-rc-clear>重置筛选</button>
        ${LAB_SHARED.guest ? '' : `<button class="b7plain" data-rc-export ${list.length?'':'disabled'} title="导出顶部筛选命中的全部基线记录">↓ 导出 CSV</button>`}</div>
      <section class="b7card">
        <div class="rc-filters">${facets.map(field).join('')}
          <label class="rc-field rc-metric"><span>性能指标${locked?' · 当前场景固定':''}</span>
            <select data-b7sel="report" data-k="reportMetric" aria-label="性能指标" ${locked?'disabled':''}>
            ${V7METRICS.map(([key,label,unit]) => `<option value="${key}" ${key===metric?'selected':''}>${esc(label)} (${esc(unit)})</option>`).join('')}
            </select></label>
        </div>
        <div class="rc-filter-summary"><div class="rc-counts" role="status"><span><strong>${list.length}</strong> 条记录</span>
          <span>${total('model')} 个模型</span><span>${total('version')} 个软件版本</span><span>${total('device')} 种设备</span></div>
          ${theory?`<label class="b7checkbox"><input type="checkbox" data-b7check="theory" ${B7.showTheory?'checked':''}>包含理论数据</label>`:''}
          <span class="b7mut">按模型、测试方法和场景分组展示</span></div>
      </section>`;
  }


  function groups(list) {
    const result = new Map();
    for (const r of list) {
      const method = compareMethod9(r.r);
      const key = JSON.stringify([method,r.scene,r.phase,r.model]);
      if (!result.has(key)) result.set(key, {key, method, items:[], combinations:new Set()});
      const group = result.get(key);
      group.items.push(r);
      group.combinations.add(JSON.stringify([r.version,r.device]));
    }
    return [...result.values()].sort((a,b) =>
      Number(b.method === 'fixed') - Number(a.method === 'fixed') ||
      b.combinations.size - a.combinations.size || b.items.length - a.items.length ||
      collator.compare(a.key,b.key));
  }

  function section({key, method, items}, index, colors) {
    const first = items[0];
    const kind = {history:'测试方法未确认', slo_final:'最终基线', slo_external:'已有摸高基线'}[method];
    const title = [first.model || '模型未确认',first.scene || '未指定场景',kind,
      first.phase === '完整PD' ? '' : first.phase].filter(Boolean).join(' · ');
    const metricKey = fixedMetric(first) || B7.reportMetric;
    const metric = V7METRICS.find(([k]) => k === metricKey);
    const columns = [
      ['version','软件版本'],['device','硬件设备'],['path','测试路径'],['cards','卡数'],
      ['seq','输入 / 输出'],['prefixRatio',PREFIX_LABEL],['reportNC','请求数 / 并发'],
      ['rate', M8.request_rate.header],['reportPD','P / D 实例'],
      [metricKey,metric[1]+' ('+metric[2]+')'],['reportDetail','详情'],['config','配置参数']
    ];
    const detailRows = items.map(r => ({...r,reportNC:compareRequestConcurrency(r),reportPD:instances(r)}));
    const tableId = 'baseline-report|' + key + '|' + metricKey;
    return `<section class="b7card rc-group">
      ${reportCharts.chart('report-'+index+'-0', title, metric, items, key, colors)}
      <details class="b7accordion" data-b7accordion="${esc(key)}" ${B7.openReports.has(key)?'open':''}>
        <summary>基线记录 <span class="b7mut">${items.length} 条</span></summary>
        ${v7table(detailRows, columns, {max:'276px',tableId,scrollKey:tableId})}
      </details>
    </section>`;
  }

  function instances(r) {
    return r.deploy === 'PD混部' ? '混部' : compareValue(r.pi) + '/' + compareValue(r.di);
  }

  function render() {
    const list = rows();
    const colors = reportCharts.palette(pool());
    const content = groups(list).map((group,i) => section(group,i,colors)).join('');
    const remove = facets.filter(([k]) => B7.reportFilters[k]).map(([k,label]) =>
      `<button class="b7plain" data-rc-remove="${k}">${label} · ${esc([...B7.reportFilters[k]].map(v => display(k,v)).join('、'))} ×</button>`);
    return `<div class="rc-report">${filters(list)}
      ${content || `<section class="b7card b7empty"><strong>暂无匹配记录</strong>
        ${remove.length ? '点击下方条件即可移除，或重置筛选。' : '请先发布基线结果。'}
        <div>${remove.join(' ')}</div></section>`}${v7note()}</div>`;
  }

  document.addEventListener('click', e => {
    if (menu && !menu.node.contains(e.target) && !menu.button.contains(e.target)) close();
    const button = e.target.closest?.('.rc-report button');
    if (!button || button.disabled || S.view !== 'versions') return;
    const {rcPick,rcRemove,rcClear,rcExport} = button.dataset;
    if (rcPick) open(button);
    if (rcRemove) commit(rcRemove, new Set());
    if (rcClear !== undefined) {
      B7.reportFilters = {};
      B7.showTheory = false;
      v7refresh();
    }
    if (rcExport !== undefined && !LAB_SHARED.guest) {
      const fields = V7FIELDS.filter(([k]) => k !== 'features');
      exportRows(rows().map(r => Object.fromEntries(fields.map(([k,label]) =>
        [label,baselineCsvValue(r,k)]))), '模型性能基线_版本与硬件分析.csv');
    }
  });
  window.addEventListener('resize', place);
  window.addEventListener('scroll', place);
  return {render,rows,close,instances,display};
})();

function v7reportRows() {
  return baselineReports.rows();
}
