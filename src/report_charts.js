const chartPngLimits = {side: 16384, pixels: 32000000};
function chartPngScale(width, height) {
  const {side, pixels} = chartPngLimits;
  return Math.min(2, side / height, side / width, Math.sqrt(pixels / (width * height)));
}

// Version and hardware reports use only the existing active baseline projection.
// Each chart owns its display order. Column widths are shared within one report view.
const reportCharts = (() => {
  const columns = [
    ['输入 / 输出', 'Token', '输入与输出长度，1K 等于 1024 Token'],
    ['前缀比例', '', '公共前缀比例（百分比）'],
    ['请求数 / 并发', '', '总请求数 / 最大并发数'],
    ['请求速率', 'req/s', '沿用基线查询的请求速率，保留原始零值'],
    ['P/D 实例数', '', 'P 实例数 / D 实例数']
  ];
  const legacy = [['原场景标签', '输入 / 输出 · TPOT 平均 · 前缀比例', '原标签的 @ 值为 TPOT 平均']];
  const compact = matchMedia('(max-width:950px)');
  const preferences = new Map();
  const charts = new Map();
  const sum = values => values.reduce((a,b) => a+b, 0);
  const length = row => v7short(row.input) + '/' + v7short(row.output);
  const prefix = row => showPrefixRatio(row.prefixRatio, row.phase);
  const pair = (a,b) => compareValue(a) + '/' + compareValue(b);
  let drag = null;

  const dimensionNames = {version:'软件版本', device:'硬件设备'};
  const keys = Object.keys(dimensionNames);
  const combine = (dims,r) => dims.map(k => v7disp(r[k])).join(' · ');

  function palette(all) {
    const colors = ['#3868bd','#008b84','#7453b5','#297d9e','#956391','#617a30','#3462a0'];
    const rank = new Map(keys.map(k => [k, new Map([...new Set(all.map(r => v7disp(r[k])))]
      .sort((a,b) => a.localeCompare(b,'zh-CN',{numeric:true})).map((v,i) => [v,i]))]));
    return (dims,r) => {
      let i = 0;
      for (const k of dims) i = i * rank.get(k).size + rank.get(k).get(v7disp(r[k]));
      return colors[i] || `hsl(${(137*i)%360} 47% 43%)`;
    };
  }

  function legend(points, dims) {
    const counts = new Map();
    for (const p of dims.length ? points : []) {
      const item = counts.get(p.series) || {color:p.color, count:0};
      item.count++;
      counts.set(p.series,item);
    }
    const diff = [];
    if (points.some(p => p.detail.path !== points[0].detail.path)) diff.push('测试路径');
    if (points.some(p => p.cards !== points[0].cards)) diff.push('卡数');
    return {
      heading:dims.map(k => dimensionNames[k]).join(' / '),
      entries:[...counts].sort(([a],[b]) => a.localeCompare(b,'zh-CN',{numeric:true})),
      warning:diff.length ? diff.join('、')+'有差异，不能单独归因于版本或设备' : ''
    };
  }

  function legendHtml({heading, entries, warning}) {
    if (!entries.length && !warning) return '';
    return `<div class="rc-keys">${heading}
      ${entries.map(([text,item]) =>
        `<span><i style="background:${item.color}"></i>${esc(text)} <small>${item.count} 条</small></span>`).join('')}
      ${warning ? `<small>${warning}</small>` : ''}
    </div>`;
  }

  function point(row, key, dims, color) {
    const cells = [length(row), baselineReports.display('prefixRatio',prefix(row)), pair(row.n, row.c),
      baselineLoadDisplay(row.loadEvidence.rate), baselineReports.instances(row),
      v7route(row)+' / '+compareValue(row.cards), ...dims.map(k => v7disp(row[k]))];
    const fields = [
      ...v7chartLoadFields(row),
      ['总卡数', compareValue(row.cards)], ['P / D 实例数', cells[4]], ['P / D 卡数', pair(row.pc,row.dc)],
      ['并行策略', v7disp(row.parallel)], ['部署形态', v7disp(row.deploy)],
      ['量化格式', v7disp(row.quant)], ['用例', v7disp(row.caseid)],
      ['Run ID', row.r.__result || '未提供']
    ];
    if (key!=='ttft') fields.push(['TTFT 平均 (ms)',v7disp(row.ttft)]);
    if (key!=='tpot') fields.push(['TPOT 平均 (ms)',v7disp(row.tpot)]);
    const detail = {
      rowKey:String(row.key), fields, path:v7route(row),
      heading:[row.model, row.device, row.version].map(v7disp).join(' · '),
      scene:[row.scene, row.phase, row.theory ? '理论数据' : ''].filter(Boolean).join(' · ')
    };
    return {label:v7scenario(row), cells, detail, value:v7n(row[key]), color:color(dims,row),
      series:combine(dims,row), cards:row.cards};
  }

  function chart(id, title, metric, rows, groupKey, color) {
    const [key, label, unit, direction] = metric;
    const dims = keys.filter(k => rows.some(r => v7disp(r[k]) !== v7disp(rows[0][k])));
    const constants = keys.filter(k => !dims.includes(k)).map(k =>
      `<span class="rc-constant" title="${dimensionNames[k]}">${k==='version'?'软件版本 ':''}${esc(v7disp(rows[0][k]))}</span>`).join('');
    const valid = rows.filter(r => v7n(r[key]) !== null && v7n(r[key]) >= 0);
    const data = valid.map(r => point(r,key,dims,color));
    const heading = `<div class="rc-group-head"><h3>${esc(title)}</h3>
      <span class="b7mut">${valid.length===rows.length ? data.length+' 条' : data.length+' / '+rows.length+' 条有值'}</span>${constants}</div>`;
    B7.chartDefs[id] = {title,unit,data,orientation:'h',report:true,metricLabel:label};
    if (!data.length) return `<div class="b7chartbox">${heading}<div class="b7empty">${esc(label)} 暂无可用数值，可展开基线记录查看明细。</div></div>`;
    const counts = new Map();
    for (const item of data) counts.set(item.label,(counts.get(item.label)||0)+1);
    const groups = [...counts.values()].filter(n => n>1);
    const fixed = keys.filter(k => !dims.includes(k)).map(k => v7disp(rows[0][k]));
    const subtitle = [rows[0].phase,...fixed,label+' ('+unit+')'].join(' · ');
    const state = {id, title, subtitle, label, unit, data, dims, counts, old:false, duplicates:false, order:direction};
    charts.set(id,state);
    const zoom = B7.zoom[id] || {x:100,y:100};
    const slider = (axis,name,min) => `<label>${name}<input aria-label="${name}缩放" type="range" min="${min}" max="180" step="10" value="${zoom[axis]}" data-b7zoom="${axis}" data-chart="${id}"><span id="z${axis}-${id}">${zoom[axis]}%</span></label>`;
    return `<div class="b7chartbox rc-box" data-report-id="${id}">
      <div class="rc-top">${heading}
        <label><input type="checkbox" data-rc="label">原标签</label>
        ${LAB_SHARED.guest ? '' : v7btn('↓ 导出 PNG','png','data-key="'+id+'"')}
      </div>
      <div data-rc-legend></div><div class="b7chartcontrols">
        ${slider('x','横向',80)}${slider('y','纵向',70)}
        <button class="b7plain" data-rc="reset">↻ 重置缩放</button>
        <label><input type="checkbox" data-rc="duplicates" ${groups.length?'':'disabled'}>仅看原标签重复项 (${groups.length} 组 · ${sum(groups)} 条)</label>
        <span class="rc-status" role="status"></span>
      </div>
      <div class="b7chartviewport rc-frame" id="chart-${id}" data-b7-detail-chart="${id}" data-scroll-key="chart|${esc(groupKey)}" role="region" tabindex="0" aria-label="${esc(title)}"></div>
      <div class="b7mut rc-hint">拖动表头分隔线调整列宽。点击行查看详情。请求数 / 并发为总请求数 / 最大并发数，速率 0 保留原值。</div>
    </div>`;
  }

  function axisMax(max) {
    if (!max) return 1;
    const base = 10 ** Math.floor(Math.log10(max / 5));
    const step = [1,1.2,1.5,1.8,2,2.5,3,3.5,4,4.5,5,6,7,8,9,10].find(n => 5*n*base >= max);
    const end = step * base * 5;
    return Number.isFinite(end) && end > 0 ? end : max;
  }

  function cell(value, i, old) {
    const text = esc(value);
    const warning = i===3 && /证据冲突|值无效/.test(value);
    const parts = value.split('/');
    const split = !old && [0,2,4].includes(i) && parts.length === 2 && parts.every(p => p.length <= 4);
    const body = split ? `<span class="rc-pair"><span>${esc(parts[0])}</span><i>/</i><span>${esc(parts[1])}</span></span>` : `<span>${text}</span>`;
    return `<span title="${text}" class="rc-cell${warning?' rc-warning':''}${i===2?' rc-load':''}${!old && !split && value.length>8?' rc-long':''}">${body}</span>`;
  }

  function draw(state, keepPosition=false) {
    const {frame,data,old,counts,order,label,unit} = state;
    const top = frame.scrollTop, box = frame.closest('.rc-box');
    const visible = data.map((item,index) => index)
      .filter(i => !state.duplicates || counts.get(data[i].label)>1)
      .sort((a,b) => order*(data[b].value-data[a].value));
    const max = axisMax(visible.reduce((n,i) => Math.max(n,data[i].value),0));
    const headers = old ? legacy : [...columns, ['路径 / 卡数','','测试路径和总卡数'],
      ...state.dims.map(k => [dimensionNames[k],'',dimensionNames[k]])];
    const title = label + (unit ? ' ('+unit+')' : '') + (order>0?' ↓':' ↑');
    Object.assign(state,{visible,max,headers,axisTitle:title});
    state.legend = legend(visible.map(i => data[i]), state.dims);
    box.querySelector('[data-rc-legend]').innerHTML = legendHtml(state.legend);
    frame.classList.toggle('rc-old',old);
    box.querySelector('[data-rc="label"]').checked = old;
    const distinct = new Set(visible.map(i => old ? data[i].label : JSON.stringify(data[i].cells)));
    box.querySelector('.rc-status').textContent = `当前 ${visible.length} 条，${old?'原标签':'配置组合'} ${distinct.size} 种`;
    const heads = headers.map(([name,sub,tip],i) => `<span class="rc-cell${i===2?' rc-load':''}" title="${esc(tip)}">
      <span>${esc(name)}</span>${sub?'<small>'+esc(sub)+'</small>':''}
      <span class="rc-grip" role="separator" aria-orientation="vertical" data-column="${i}" title="左右拖动调整列宽"></span></span>`).join('');
    const steps = frame.clientWidth < 975 ? 3 : 5;
    frame.style.setProperty('--rc-step', (100/steps)+'%');
    const ticks = Array.from({length:steps+1},(_,i) =>
      `<span style="left:${100*i/steps}%">${v7chartNumber(max*i/steps)}</span>`).join('');
    const rows = visible.map(i => {
      const p = data[i], cells = old ? [p.label] : p.cells;
      return `<div class="rc-line rc-row" tabindex="0" role="button" data-b7-point="${i}" data-b7-detail-label
          data-b7-point-key="${esc(p.detail.rowKey)}" aria-label="${esc(v7chartDetailText(B7.chartDefs[state.id],p))}">
        <span class="rc-fixed">${cells.map((v,j)=>cell(v,j,old)).join('')}</span>
        <span class="rc-plot"><span class="rc-bar" style="width:${p.value/max*100}%;background:${p.color}"></span>
          <span class="rc-value">${v7chartNumber(p.value)}</span></span>
      </div>`;
    }).join('');
    frame.innerHTML = `<div class="rc-sheet">
      <div class="rc-line rc-header"><div class="rc-fixed">${heads}</div>
        <div class="rc-axis"><button data-rc="sort" title="点击反向排序">${esc(title)}</button>${ticks}</div>
      </div>${rows}</div>`;
    zoomChart(state.id);
    layout(state);
    frame.scrollTop = keepPosition ? top : 0;
    frame.scrollLeft = 0;
  }

  function zoomChart(id) {
    const state = charts.get(id);
    if (!state) return false;
    const {x,y} = B7.zoom[id] || {x:100,y:100};
    const style = state.frame.style;
    style.setProperty('--rc-zoom',Math.max(1,x/100));
    style.setProperty('--rc-gutter',Math.max(0,100-x)+'%');
    style.setProperty('--rc-row',Math.round(32*y/100)+'px');
    return true;
  }

  // Keep the saved widths when a smaller viewport temporarily squeezes the columns.
  function spec(state) {
    const width = state.frame.clientWidth, small = compact.matches;
    const min = state.old ? [212] : [75,52,76,56,57,67,...state.dims.map(k => k==='version'?72:94)];
    const extra = state.dims.map(k => k==='version'?89:112);
    let defaults = state.old ? [246] : width<955
      ? [83,58,86,63,62,73,...extra.map(x => x-12)] : [96,66,100,79,74,88,...extra];
    if (small) {
      const room = Math.max(0,width-8-sum(min));
      const weights = min.map(v => v/sum(min));
      defaults = min.map((n,i) => n+Math.floor(room*weights[i]));
      defaults[0] += room+sum(min)-sum(defaults);
    }
    return {defaults, min, max:state.old ? 760 : 300,
      limit:small ? Infinity : Math.max(sum(defaults),width-260),
      key:`performance-lab:report-widths:2:${state.dims.join('-')}:${small?'compact':'desktop'}:${state.old?'label':'columns'}`};
  }

  function preferred(rule) {
    if (!preferences.has(rule.key)) {
      let values;
      try { values = JSON.parse(localStorage.getItem(rule.key)); } catch {}
      const valid = Array.isArray(values) && values.length === rule.min.length &&
        values.every((n,i) => Number.isInteger(n) && n>=rule.min[i] && n<=rule.max);
      preferences.set(rule.key,valid ? values : null);
    }
    return preferences.get(rule.key) || rule.defaults;
  }

  function layout(state, requested) {
    const {frame} = state;
    if (!frame.clientWidth) return; // Closed device accordions are measured on opening.
    const rule = spec(state);
    const values = requested || preferred(rule);
    const ratio = (rule.limit-sum(rule.min))/Math.max(1,sum(values)-sum(rule.min));
    const widths = sum(values)<=rule.limit ? values :
      values.map((n,i) => rule.min[i]+Math.floor((n-rule.min[i])*ratio));
    state.widths = widths;
    frame.style.setProperty('--rc-left',sum(widths)+'px');
    frame.style.setProperty('--rc-cols',widths.map(n=>n+'px').join(' '));
    frame.classList.toggle('rc-wide',compact.matches && sum(widths)>frame.clientWidth-8);
    frame.querySelectorAll('.rc-grip').forEach((grip,i) => {
      const tight = !state.old && widths[i]<[82,61,92,68,69][i];
      const label = state.headers[i][0];
      grip.parentNode.classList.toggle('rc-tight',tight);
      const name = grip.parentNode.firstElementChild;
      const text = tight ? label.replaceAll(' ','') : label;
      if (name.textContent !== text) name.textContent = text;
      grip.setAttribute('aria-label',label+'列宽 '+widths[i]+' 像素，左右拖动调整');
    });
  }

  const observer = new ResizeObserver(entries => {
    for (const entry of entries) {
      const state = charts.get(entry.target.dataset.b7DetailChart);
      if (state?.frame === entry.target && state !== drag?.state) layout(state);
    }
  });

  function endDrag(commit) {
    if (!drag) return;
    const {state,grip,id,guide,initial,rule} = drag;
    drag = null;
    if (grip.hasPointerCapture(id)) grip.releasePointerCapture(id);
    if (!guide) return;
    guide.remove();
    document.body.classList.remove('rc-dragging');
    grip.classList.remove('rc-active');
    if (commit && state.widths.some((n,i)=>n!==initial[i])) {
      preferences.set(rule.key,state.widths);
      try { localStorage.setItem(rule.key,JSON.stringify(state.widths)); } catch {}
    }
    for (const other of charts.values()) if (other.old===state.old) layout(other);
  }

  document.addEventListener('pointerdown', e => {
    const grip = e.target.closest?.('.rc-grip');
    if (!grip || e.button!==0 || !e.isPrimary || drag) return;
    const state = charts.get(grip.closest('.rc-box').dataset.reportId);
    if (!state?.widths) return;
    e.preventDefault();
    grip.setPointerCapture(e.pointerId);
    drag = {state,grip,id:e.pointerId,index:+grip.dataset.column,start:e.clientX,
      initial:state.widths,rule:spec(state)};
  });
  document.addEventListener('pointermove', e => {
    if (!drag || e.pointerId!==drag.id) return;
    const {state,grip,initial,index,rule} = drag;
    const delta = Math.round(e.clientX-drag.start);
    if (!drag.guide) {
      if (!delta) return;
      drag.guide = document.createElement('div');
      drag.guide.className = 'rc-guide';
      drag.guide.append(document.createElement('span'));
      document.body.append(drag.guide);
      document.body.classList.add('rc-dragging');
      grip.classList.add('rc-active');
    }
    const widths = initial.slice();
    const cap = Math.min(rule.max,rule.limit-sum(initial)+initial[index]);
    widths[index] = Math.max(rule.min[index],Math.min(cap,initial[index]+delta));
    layout(state,widths);
    const bounds = grip.getBoundingClientRect(), guide = drag.guide;
    guide.style.left = (bounds.x+bounds.width/2)+'px';
    guide.style.top = bounds.top+'px';
    guide.style.height = Math.max(0,state.frame.getBoundingClientRect().bottom-bounds.top-1)+'px';
    guide.classList.toggle('rc-low',bounds.top<38);
    guide.firstChild.textContent = widths[index]+' px';
  });
  for (const event of ['pointerup','pointercancel','lostpointercapture']) {
    document.addEventListener(event,e => { if (drag?.id===e.pointerId) endDrag(event==='pointerup'); });
  }
  window.addEventListener('blur',()=>endDrag(false));
  document.addEventListener('keydown',e => { if (drag && e.key==='Escape') endDrag(false); });
  compact.addEventListener('change',()=>{
    endDrag(false);
    for (const state of charts.values()) layout(state);
  });

  document.addEventListener('click', e => {
    const control = e.target.closest?.('[data-rc]');
    if (!control) return;
    const box = control.closest('.rc-box'), state = charts.get(box?.dataset.reportId);
    if (!state) return;
    switch (control.dataset.rc) {
      case 'label':
        state.old = control.checked;
        draw(state,true);
        break;
      case 'duplicates':
        state.duplicates = control.checked;
        draw(state);
        break;
      case 'sort':
        state.order *= -1;
        draw(state);
        state.frame.querySelector('[data-rc="sort"]').focus({preventScroll:true});
        break;
      case 'reset':
        delete B7.zoom[state.id];
        for (const slider of box.querySelectorAll('[data-b7zoom]')) {
          slider.value = 100;
          slider.nextElementSibling.textContent = '100%';
        }
        zoomChart(state.id);
        state.frame.scrollLeft = 0;
    }
  });

  function clear() {
    endDrag(false);
    observer.disconnect();
    // Chart positions can refer to different models after a filter change.
    for (const id of charts.keys()) delete B7.zoom[id];
    charts.clear();
  }

  function mount() {
    for (const state of charts.values()) {
      state.frame = $('chart-'+state.id);
      draw(state);
      observer.observe(state.frame);
    }
  }

  // Lay out the filtered legend before sizing the canvas so wrapped keys never cover the plot.
  function pngLegend(ctx, width, {heading, entries, warning}) {
    const keys = [];
    let x = 20, y = 0;
    ctx.font = '13px "Segoe UI","Microsoft YaHei",sans-serif';
    if (entries.length) x += Math.ceil(ctx.measureText(heading).width) + 20;
    for (const [name,item] of entries) {
      const label = name+' · '+item.count+' 条';
      const size = Math.min(width-60, Math.ceil(ctx.measureText(label).width)+2);
      if (x+18+size > width-20) { x = 20; y += 25; }
      keys.push({x,y,label,size,color:item.color});
      x += 18+size+24;
    }
    const rowsHeight = keys.length ? y+25 : 0;
    return {keys,rowsHeight,height:rowsHeight+(warning ? 26 : 0)};
  }

  // Draw the entire filtered series at the current widths, including off-screen rows.
  function exportPNG(id) {
    const state = charts.get(id);
    if (!state) return false;
    if (LAB_SHARED.guest) return true;
    if (!state.widths) layout(state);
    const {title,axisTitle,old,headers,data,visible,widths,max} = state;
    if (!widths || !visible.length) return true;
    const zoom = B7.zoom[id] || {x:100,y:100};
    const left = 20+sum(widths), rowHeight = Math.max(26,Math.round(32*zoom.y/100));
    const plot = Math.max(300, Math.round(state.frame.querySelector('.rc-plot').getBoundingClientRect().width));
    const width = left+plot+118;
    const canvas = document.createElement('canvas');
    const ctx = canvas.getContext('2d');
    if (!ctx) { toast('图表导出失败'); return true; }
    const keyLayout = pngLegend(ctx,width,state.legend);
    const height = 116+keyLayout.height+visible.length*rowHeight+26;
    const scale = chartPngScale(width, height);
    canvas.width = Math.ceil(width*scale);
    canvas.height = Math.ceil(height*scale);
    ctx.scale(scale,scale);
    ctx.textBaseline = 'middle';
    const rect = (x,y,w,h,color) => { ctx.fillStyle=color; ctx.fillRect(x,y,w,h); };
    const text = (s,x,y,w,size=13,align='left',bold=false,color='#213e5b') => {
      ctx.font = (bold?'600 ':'')+size+'px "Segoe UI","Microsoft YaHei",sans-serif';
      ctx.fillStyle = color;
      ctx.textAlign = align;
      ctx.fillText(s,x,y,w);
    };
    rect(0,0,width,height,'white');
    text(title,20,21,width-40,17,'left',true);
    text(state.subtitle+' · '+visible.length+' 条 · '+(old?'原标签':'配置分列'),20,46,width-40);
    if (keyLayout.keys.length) text(state.legend.heading,20,71,width-40);
    for (const key of keyLayout.keys) {
      rect(key.x,65+key.y,12,12,key.color);
      text(key.label,key.x+18,71+key.y,key.size);
    }
    if (state.legend.warning) text(state.legend.warning,20,71+keyLayout.rowsHeight,width-40,13,'left',true,'#855218');
    ctx.translate(0,keyLayout.height);
    rect(20,62,width-40,54,'#f2f6fa');
    if (!old) rect(20+widths[0]+widths[1],62,widths[2],54+visible.length*rowHeight,'#f0f6fe');
    let x = 20;
    const centers = widths.map((w,i)=>{
      const mid = x+w/2, [name,unit] = headers[i];
      text(name,mid,unit?79:89,w-6,13,'center',true);
      if (unit) text(unit,mid,100,w-6,11,'center');
      x += w;
      return mid;
    });
    text(axisTitle,left+7,78,plot,13,'left',true);
    for (let i=0;i<=5;i++) {
      const pos = left+plot*i/5;
      text(v7chartNumber(max*(i/5)),pos+(i?0:4),102,plot/5-4,11,i?'center':'left');
      rect(pos,116,1,visible.length*rowHeight,'#dde6ee');
    }
    visible.forEach((index,i)=>{
      const p = data[index], mid = 116+(i+.5)*rowHeight, bar = p.value/max*plot;
      (old?[p.label]:p.cells).forEach((s,j)=>text(s,centers[j],mid,widths[j]-7,13,'center',j===2));
      rect(left,mid-rowHeight*.26,bar,rowHeight*.52,p.color);
      text(v7chartNumber(p.value),left+bar+7,mid,100);
      rect(20,mid+rowHeight/2-1,width-40,1,'#e6eef4');
    });
    const filename = fileSafe('图表_'+title)+'.png';
    canvas.toBlob(blob => blob ? download(filename,blob,'image/png') : toast('图表导出失败'),'image/png');
    return true;
  }

  return {chart,palette,clear,mount,zoomChart,exportPNG};
})();
