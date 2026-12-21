const publishComparison = (() => {
  // Keep the preview's order and run IDs. Only baselineSelection builds submission choices.
  const metrics = [
    {field:'qps', key:'qps', title:'QPS', unit:'req/s', digits:4, direction:1},
    {field:'ttft_p90', key:'ttft90', title:'TTFT P90', unit:'ms', digits:2, direction:-1},
    {field:'tpot_p90', key:'tpot90', title:'TPOT P90', unit:'ms', digits:2, direction:-1}
  ];
  const formatters = new Map([2,4].map(digits=>[digits, new Intl.NumberFormat('zh-CN',{
    minimumFractionDigits:digits===4 ? 4 : 1, maximumFractionDigits:digits
  })]));

  function magnitude(number, digits) {
    const value = Math.abs(number);
    if (value && value < 0.5 * 10 ** -digits) return value.toExponential(2);
    return formatters.get(digits).format(value);
  }

  function difference(base, value, metric) {
    if (base == null || value == null) return '';
    if (value === base) return '<span class="bg-delta">持平</span>';
    const diff = value - base;
    const good = diff * metric.direction > 0;
    const sign = diff > 0 ? '+' : '−';
    const pct = base ? Math.abs(diff / base * 100) : null;
    const change = Number.isFinite(pct) ?
      `<span class="bg-rate">${sign}${pct < 0.005 ? '&lt;0.01' : pct.toFixed(2)}%</span>` : '';
    const title = (good ? '改善' : '变差') + (base === 0 ? '，当前值为 0，仅显示差值' : '');
    return `<span class="bg-delta ${good?'bg-better':'bg-worse'}" title="${title}">
      ${sign}${magnitude(diff,metric.digits)}${change}</span>`;
  }

  function metricCell(metric, run, prior, work) {
    const read = record => v7compareMetricValue({
      phase:work[1], output:work[3], [metric.key]:record.values?.[metric.field]
    }, metric.key);
    const {value,display} = read(run);
    const change = prior ? difference(read(prior).value,value,metric) : '';
    const label = metric.title+' · '+metric.unit;
    return `<td class="bg-number" data-bg-metric="${metric.field}" data-label="${label}">
      ${value == null ? esc(display) : magnitude(value,metric.digits)}${change}</td>`;
  }

  function conditions(group) {
    const [,work,env,route] = JSON.parse(group.key);
    const fixed = work[0] === 'fixed';
    const prefix = work[1] === '纯D' ? '不适用' :
      Number(work[4]).toLocaleString('zh-CN',{style:'percent',maximumFractionDigits:12});
    const specs = [env[0],env[1],env[2],env[3]+' 卡',env[4],env[5],routeText(route),
      fixed?'固定负载':'固定 SLO', work[1], '输入 '+work[2]+' Token', '输出 '+work[3]+' Token',
      '公共前缀比例 '+prefix, '上下文 '+env[10]+' Token',
      env[5]==='PD分离' ? `P/D 卡数 ${env[6]}/${env[7]} · 实例 ${env[8]}/${env[9]}` : ''];
    if (fixed) return {work,specs,name:'并发 '+work[6],load:'N/C/R '+work.slice(5,8).join('/')};
    const target = (v,unit) => v==='NA'?'不适用':v==='NO_TARGET'?'无目标':v+' '+unit;
    const axis = {concurrency:'并发',request_rate:'请求速率'};
    const constant = axis[work[11]] && work[12]!=='LEGACY_UNREGISTERED' ?
      `固定${axis[work[11]]} ${work[12]}${work[11]==='request_rate'?' req/s':''}` : '固定条件未登记';
    specs.push('寻优变量 '+(axis[work[10]]||'未登记'),constant,
      {decode_isolation:'纯 D 隔离',prefix_ratio_v1:'公共前缀比例口径',legacy_target_cache:'历史缓存目标口径'}[work[13]]);
    return {work,specs,name:'固定 SLO',
      load:`TTFT ${target(work[8],'s')} · TPOT ${target(work[9],'ms')}`};
  }

  function evaluation(item,run) {
    const status = run.slo || '—';
    const result = /超限/.test(status) ? `<span class="bg-warning">${esc(status)}</span>` : esc(status);
    return result + (item.certificate ? `<small>Goodput ${fmt(item.certificate.representative_goodput,4)}</small>` : '');
  }

  // The SLO key describes the search strategy, not the load reached by a Run.
  function observedLoad(run) {
    return ['total_req','max_concurrency','request_rate'].map(field=>{
      const raw = run.values?.[field];
      const n = typeof raw==='string' ? numericCompareText(raw.trim()) : raw;
      return Number.isFinite(n) && n>=0 ? n : null;
    });
  }

  function loadLabel(load) {
    if (!load) return '';
    const [total,concurrency,rate] = load;
    return `<span class="bg-load">请求数 ${total??'未登记'}<br>最大并发 ${concurrency??'未登记'}<br>`+
      `发送速率 ${rate==null?'未登记':rate+' req/s'}</span>`;
  }

  function loadNotice(loads) {
    if (!loads.length) return '';
    const fields = ['请求数','最大并发','发送速率'].filter((_,k)=>
      new Set(loads.map(row=>row[k]).filter(x=>x!=null)).size>1);
    return [fields.length ? '实测负载不同（'+fields.join('、')+'），请结合负载解读变化率' : '',
      loads.some(row=>row.includes(null)) ? '部分实测负载未登记' : ''].filter(Boolean).join(' · ');
  }

  function releaseHistory(runs) {
    const ids = new Map();
    function add(runId,releaseId) {
      if (!runId || !releaseId) return;
      if (!ids.has(runId)) ids.set(runId,new Set());
      ids.get(runId).add(releaseId);
    }
    for (const run of runs.values()) add(run.id,run.releaseId);
    // A Run can have several releases. The original Run alone does not list them all.
    for (const event of DB.baselineGovernance?.events || []) {
      add(event.previousRunId,event.previousReleaseId);
      add(event.runId,event.releaseId);
    }
    return ids;
  }

  function renderGroup(group,index,config,common,runs,history) {
    const current = group.current;
    const prior = current && runs.get(current.runId);
    const entries = current ? [current,...group.candidates] : group.candidates;
    const loads = config.work[0]==='slo' ? entries.map(item=>observedLoad(runs.get(item.runId))) : [];
    const differences = baselineExtraDifferences(group,runs);
    const unique = config.specs.filter((s,k)=>s && !common[k]);
    const differencesNote = differences.length ?
      '配置有差异，请核对'+differences.map(d=>d.label).join('、') : '';
    const notice = [loadNotice(loads),differencesNote].filter(Boolean).join(' · ');
    const subhead = unique.length || notice ? `<tr class="bg-subhead"><td colspan="6">
      ${esc(unique.join(' · '))} <span>${esc(notice)}</span></td></tr>` : '';
    const heading = `<th scope="rowgroup" rowspan="${entries.length}" class="bg-work">
      <strong>${esc(config.name)}</strong><span>${esc(config.load)}</span>
      <button type="button" aria-expanded="false" aria-controls="bg-details-${index}" data-bg-details>来源详情</button></th>`;
    const rows = entries.map((item,i)=>{
      const run = runs.get(item.runId);
      const keep = item===current;
      const checked = keep || (!current && entries.length===1);
      const action = keep?'保留当前':current?'改用候选':'新增基线';
      return `<tr class="bg-option">${i===0?heading:''}
        <td class="bg-choice"><label>
          <input type="radio" name="bg-${index}" value="${keep?'':esc(item.runId)}"${checked?' checked':''}
            aria-label="${esc([config.name,config.load,action,item.runId].join(' '))}" data-kind="${esc(item.kind)}">
          <span>${action}<small>${esc(item.runId)}</small></span>
        </label>${loadLabel(loads[i])}</td>
        ${metrics.map(m=>metricCell(m,run,keep?null:prior,config.work)).join('')}
        <td class="bg-eval">${evaluation(item,run)}</td></tr>`;
    }).join('');
    const details = entries.map((item,i)=>{
      const run = runs.get(item.runId);
      const ids = history.get(item.runId);
      const publication = item===current ? '当前发布编号 '+item.releaseId :
        ids?.size ? '历史发布编号 '+[...ids].join('、') : '';
      const source = [run.baselineSource || run.file,publication].filter(Boolean);
      const extra = differences.map(({label,values})=>label+' '+values[i]);
      return `<dt>${esc(item.runId)}</dt><dd>${esc([...source,...extra].join(' · ')||'—')}</dd>`;
    }).join('');
    const review = baselineReviewFields(group,index);
    const reason = current ? `<tr class="bg-replace" hidden><td colspan="6">
      <label>替换原因 <input class="finput" type="text" maxlength="2000" data-bg-reason="${index}"
        aria-required="true" placeholder="请填写替换原因"></label>
      ${review?`<div class="bg-review" hidden>${review}</div>`:''}</td></tr>` : '';
    return `<tbody>${subhead}${rows}${reason}
      <tr id="bg-details-${index}" class="bg-details" hidden><td colspan="6"><dl>${details}</dl></td></tr>
    </tbody>`;
  }

  function render(groups) {
    const runs = new Map(DB.results.map(run=>[run.id,run]));
    for (const group of groups) {
      if ((group.current && !runs.has(group.current.runId)) || group.candidates.some(c=>!runs.has(c.runId))) {
        throw Error('当前基线或候选记录已变化，请刷新页面后重新预览');
      }
    }
    const configs = groups.map(conditions);
    const history = releaseHistory(runs);
    const common = configs[0].specs.map((value,k)=>configs.every(c=>c.specs[k]===value) ? value : '');
    const header = common.map((value,k)=>value ? (k===0?`<strong>${esc(value)}</strong>`:`<span>${esc(value)}</span>`) : '').join('');
    const titles = metrics.map(m=>`<th scope="col" class="bg-number">${m.title}
      <small>${m.unit} · 越${m.direction>0?'高':'低'}越好</small></th>`).join('');
    return `<div class="bg-compare">
      <div class="bg-specs">${header}</div>
      <div class="bg-legend">候选值下方显示与当前基线的差值和变化率
        <span class="bg-better">改善</span><span class="bg-worse">变差</span><span>持平</span></div>
      <table data-t108-static aria-label="按工况对比并选择发布结果">
        <thead><tr><th scope="col" title="N 请求数，C 最大并发，R 请求速率">工况</th>
          <th scope="col">发布选择<small>每组单选</small></th>${titles}
          <th scope="col" class="bg-eval">原测试评价<small>按各自目标</small></th></tr></thead>
        ${groups.map((g,i)=>renderGroup(g,i,configs[i],common,runs,history)).join('')}
      </table>
    </div>`;
  }

  // Resolve only the submit list, excluding retained representatives and unselected candidates.
  function bindWarnings() {
    // Keep the navigation signature within the launcher's first 128 KiB. Move the style only once.
    const styles = $('bg-style-template').content;
    if (styles.firstChild) document.head.append(styles);
    const button = $('bg-locate');
    const exceeded = new Set(DB.results.filter(run=>/P90\s*超限/i.test(run.slo)).map(run=>run.id));
    const inputs = new Map(Array.from($('drawerbody').querySelectorAll('input[name^="bg-"]'),el=>[el.value,el]));
    let targets = [], next = 0;
    button.addEventListener('click',()=>{
      if (!targets.length) return;
      const target = targets[next];
      next = (next+1)%targets.length;
      target.focus({preventScroll:true});
      (target.closest('.bg-option') || target.closest('label')).scrollIntoView({block:'center'});
    });
    return choices=>{
      const selected = choices.filter(c=>exceeded.has(c.runId)).map(c=>inputs.get(c.runId)).filter(Boolean);
      if (selected.length!==targets.length || selected.some((el,i)=>targets[i]!==el)) next = 0;
      targets = selected;
      button.hidden = !targets.length;
      button.textContent = 'P90 超限 '+targets.length+' 条 · 定位';
    };
  }

  // Drafts live only in this drawer. Never reuse another Run's reason or approval.
  function bind(root) {
    const drafts = new Map();
    function sync(event) {
      const selected = event.target;
      if (!selected.matches('.bg-choice input:checked')) return;
      const row = selected.closest('tbody').querySelector('.bg-replace');
      if (!row) return;
      const reason = row.querySelector('[data-bg-reason]');
      const approval = row.querySelector('[data-bg-approval]');
      const evidence = row.querySelector('[data-bg-evidence]');
      if (row.dataset.run === selected.value) return;
      if (row.dataset.run) drafts.set(row.dataset.run,{
        reason:reason.value, approved:approval?.checked, evidence:evidence?.value
      });
      row.dataset.run = selected.value;
      row.hidden = !selected.value;
      const draft = drafts.get(selected.value);
      reason.value = draft?.reason || '';
      if (approval) {
        row.querySelector('.bg-review').hidden = selected.dataset.kind !== 'existing';
        approval.checked = !!draft?.approved;
        evidence.value = draft?.evidence || '';
      }
    }
    root.addEventListener('input',sync);
    root.addEventListener('change',sync);
    root.addEventListener('click',event=>{
      const button = event.target.closest('[data-bg-details]');
      if (button) {
        const detail = $(button.getAttribute('aria-controls'));
        detail.hidden = !detail.hidden;
        button.setAttribute('aria-expanded',String(!detail.hidden));
        return;
      }
      const row = event.target.closest('.bg-option');
      if (row && !event.target.closest('th,input,label,button') && !window.getSelection().toString()) {
        row.querySelector('.bg-choice input').click();
      }
    });
  }

  return {render,bind,bindWarnings};
})();
