// Read-only explanations for both strategies. Never calculate a flag from formatted cells.
const paIntervalAxes = {
  c:     {label:'并发', overall:'单位并发吞吐保持率'},
  rate:  {label:'请求速率', overall:'单位请求速率吞吐保持率'},
  cards: {label:'卡数', overall:'单卡吞吐保持率'},
  input: {label:'输入长度'}, output:{label:'输出长度'}, prefix:{label:'公共前缀比例'}
};
function paIntervalNames(axis) {
  const {label,overall}=paIntervalAxes[axis];
  return {dx:label+'增幅',q:'QPS 增幅',gain:label+'增长收益率',overall,delay:'TTFT P90 增幅',tpot:'TPOT P90 增幅'};
}
function paCalcNumber(n) {
  return Number.isFinite(n)?String(Number(n.toPrecision(12))):'—';
}
function paPercent(v,digits=1) {
  if(!Number.isFinite(v))return '—';
  if(v!==0 && Number(v.toFixed(digits))===0)return paCalcNumber(v)+'%';
  return v.toFixed(digits)+'%';
}
function paRenderRules(axis,pressure) {
  const {label}=paIntervalAxes[axis], names=paIntervalNames(axis);
  const {gain}=paState.rules, ranges=paActive.flatMap(a=>a.intervals);
  const tools=$('pa-axis-label').closest('.pa-tools');
  tools.hidden=!pressure;
  $('pa-help').hidden=!pressure;
  $('pa-sensitivity').hidden=pressure;
  $('pa-sensitivity').textContent=pressure?'':label+'仅用于观察负载敏感性，不判断收益递减或时延劣化。';
  for(const input of tools.querySelectorAll('input'))input.disabled=!pressure;
  $('pa-axis-label').textContent=names.gain;
  $('pa-rule-help').textContent=`${names.gain} = QPS 增幅 ÷ ${names.dx} × 100%。100% 表示两者等比例增长。收益率低于阈值或 TTFT P90 增幅高于阈值时，分别标记候选区间。等于阈值不触发。判断使用未舍入的数值。`;
  $('pa-rule-example').textContent=pressure?
    `${label}增加 10% 时，QPS 增幅低于 ${paCalcNumber(gain/10)}% 就标记为收益递减候选。`:
    '';
  $('pa-rule-summary').textContent=pressure?
    `收益递减 ${ranges.filter(z=>z.yieldFlag).length} 个区间 · 时延劣化 ${ranges.filter(z=>z.delayFlag).length} 个区间`:'';
}
function paIntervalRange(z,axis) {
  return [z.x,z.y].map(n=>axis==='prefix'?paCalcNumber(100*n)+'%':String(n)).join(' → ');
}
function paInsight(a,axis) {
  const {label}=paIntervalAxes[axis];
  const first=a.yieldAt, late=a.delayAt;
  if(!first && !late)return '';
  const messages=[];
  for(const z of a.intervals) {
    if(z!==first && z!==late)continue;
    const facts=[];
    if(Number.isFinite(z.q))facts.push('QPS '+(z.q<0?'下降 '+paPercent(-z.q):z.q===0?'不变':'增加 '+paPercent(z.q)));
    if(z===first)facts.push('增长收益率 '+paIntervalPercent(z,'gain'));
    if(z===late)facts.push('TTFT P90 增加 '+paIntervalPercent(z,'delay'));
    const reason=[z===first?'收益递减':'',z===late?'时延劣化':''].filter(Boolean).join('和');
    messages.push(`${label} ${paIntervalRange(z,axis)}，${facts.join('，')}，属于${reason}候选区间。`);
  }
  const simulated=a.group.points.some(p=>p.simulation);
  const earliest=a.intervals.find(z=>z.yieldFlag||z.delayFlag);
  const note=simulated?'模拟数据，仅供演示。':`建议优先复测${label} ${paRange(earliest)} 区间。`;
  return {title:paGroupName(a.group)+' · '+a.group.grade+'级',text:messages.join('')+note};
}
function paRenderInsights(axis,pressure) {
  const root=$('pa-insights'),notes=pressure?paActive.map(a=>paInsight(a,axis)).filter(Boolean):[];
  let list=root.querySelector('details');
  if(notes.length>2){
    if(!list){
      list=document.createElement('details');
      list.append(document.createElement('summary'),...root.children);
      root.append(list);
    }
    list.firstChild.textContent=`查看 ${notes.length} 组候选区间及复测建议`;
  }else{
    if(list)list.replaceWith(...list.querySelectorAll('.pa-insight'));
    list=root;
  }
  const items=list.querySelectorAll('.pa-insight');
  notes.forEach(({title,text},i)=>{
    let item=items[i];
    if(!item){
      item=document.createElement('div');
      item.className='pa-insight';
      item.append(document.createElement('b'),document.createTextNode(''));
      list.append(item);
    }
    if(item.firstChild.textContent!==title)item.firstChild.textContent=title;
    if(item.lastChild.data!==text)item.lastChild.data=text;
  });
  for(let i=notes.length;i<items.length;i++)items[i].remove();
}
function paRenderIntervals() {
  const axis=paState.axis, pressure=PA.pressure.has(axis), names=paIntervalNames(axis);
  paRenderInsights(axis,pressure);
  const any=paActive.some(a=>a.intervals.length);
  $('pa-interval-tools').innerHTML=any?
    `<span>点击数值查看计算过程，点击档位查看两次测试。</span>${pressure?paCheck('showOverall','显示'+names.overall+'（整体效率）',paState.showOverall):''}`:'';
  paRenderIntervalTable();
}
function paIntervalPercent(z,metric,digits=1) {
  const value=z[metric];
  const text=paPercent(value,digits);
  // A one-decimal display must not contradict the exact comparison at the cutoff.
  if(PA.pressure.has(paState.axis) && (metric==='gain'||metric==='delay')){
    const cut=paState.rules[metric], gain=metric==='gain', hit=gain?z.yieldFlag:z.delayFlag;
    const triggers=n=>gain?n<cut:n>cut;
    if(triggers(parseFloat(text))!==hit){
      const precise=paCalcNumber(value);
      if(triggers(Number(precise))===hit)return precise+'%';
      return (hit?(gain?'< ':'> '):'')+cut+'%';
    }
  }
  return text;
}
function paMetricLabel(name,text){return name+' '+text+'，查看计算过程';}
function paMetricButton(z,metric,name,where) {
  if(!Number.isFinite(z[metric]))return '<span class="pa-empty">—</span>';
  const warn=(metric==='gain' && z.yieldFlag)||(metric==='delay' && z.delayFlag);
  const text=paIntervalPercent(z,metric);
  return `<button type="button" class="pa-number${warn?' pa-warning':''}" ${paRead} ${where} data-pa-calc="${metric}" aria-label="${paAttr(paMetricLabel(name,text))}">${esc(text)}</button>`;
}
function paUpdateIntervals(rule) {
  const axis=paState.axis,names=paIntervalNames(axis);
  paRenderInsights(axis,PA.pressure.has(axis));
  // Only displayed, numeric cells have buttons. Use exact flags and the same
  // cutoff-aware text as a fresh render, including changes near a rounding boundary.
  for(const button of $('pa-intervals').querySelectorAll('[data-pa-calc="'+rule+'"]')){
    const {paSeries,paPair}=button.dataset,z=paActive[paSeries].intervals[paPair];
    const text=paIntervalPercent(z,rule);
    button.classList.toggle('pa-warning',rule==='gain'?z.yieldFlag:z.delayFlag);
    if(button.textContent!==text){
      button.textContent=text;
      button.setAttribute('aria-label',paMetricLabel(names[rule],text));
    }
    const status=button.closest('tr').querySelector('[data-pa-status]');
    status.classList.toggle('pa-warning',z.yieldFlag||z.delayFlag);
    if(status.textContent!==z.status)status.textContent=z.status;
  }
}
function paRenderIntervalTable() {
  const axis=paState.axis, pressure=PA.pressure.has(axis), names=paIntervalNames(axis);
  const keys=['dx','q',...(pressure?['gain']:[]),...(pressure && paState.showOverall?['overall']:[]),'delay','tpot'];
  const multiple=paActive.length>1;
  const items=paActive.flatMap((a,group)=>a.intervals.map((z,index)=>({a,z,group,index})));
  const heads=[...(multiple?['工况']:[]),paIntervalAxes[axis].label+'档位',...keys.map(k=>names[k]),'分析结论'];
  $('pa-intervals').innerHTML=items.length?paPage(items,'intervalPage',heads,({a,z,group,index})=>{
    const where=`data-pa-series="${group}" data-pa-pair="${index}"`;
    const range=paIntervalRange(z,axis);
    const status=`<span data-pa-status class="${z.yieldFlag||z.delayFlag?'pa-warning':''}">${esc(z.status)}</span>`;
    return [...(multiple?[`<span class="pa-group-name">${esc(paGroupName(a.group))}</span>`]:[]),
      `<button type="button" class="pa-number" ${paRead} ${where} data-pa-calc="runs" aria-label="${paAttr(range+'，查看档位明细')}">${esc(range)}</button>`,
      ...keys.map(k=>paMetricButton(z,k,names[k],where)),
      status+(z.issue?`<small class="pa-issue">${esc(z.issue)}</small>`:'')];
  }):'<p class="pa-empty">暂无相邻档位，请选择至少有两个档位的工况。</p>';
}

function paMetricExplanation(z,key,axis) {
  const {label}=paIntervalAxes[axis], names=paIntervalNames(axis);
  const {x,y,a,b}=z;
  const num=paCalcNumber;
  const percent=n=>paPercent(n,3);
  if(key==='gain'||key==='overall'){
    const base=a.qps, current=b.qps, expected=base*((y-x)/x);
    const total=key==='overall';
    const formula=total?`(本档 QPS ÷ 本档${label}) ÷ (上一档 QPS ÷ 上一档${label}) × 100%`:
      `QPS 增幅 ÷ ${names.dx} × 100%`;
    const lines=total?[
      `上一档每单位${label}的 QPS = ${base} ÷ ${x} ≈ ${num(base/x)}`,
      `本档每单位${label}的 QPS = ${current} ÷ ${y} ≈ ${num(current/y)}`,
      `(${current} ÷ ${y}) ÷ (${base} ÷ ${x}) × 100% ≈ ${percent(z.overall)}`,
      `按${label}等比例增长，本档 QPS 参考值为 ${num(base+expected)}。本档 QPS 占该参考值的 ${percent(z.overall)}。`
    ]:[
      `${label}从 ${x} 增至 ${y}，增幅 ${percent(z.dx)}。QPS 从 ${base} 变为 ${current}，增幅 ${percent(z.q)}。`,
      `按等比例增长，QPS 参考增量 = ${base} × (${y} − ${x}) ÷ ${x} ≈ ${num(expected)}`,
      `实际 QPS 增量 = ${current} − ${base} = ${num(current-base)}`,
      `实际增量 ÷ 参考增量 = ${num(current-base)} ÷ ${num(expected)} × 100% ≈ ${paIntervalPercent(z,key,3)}`
    ];
    const change=current>base?`QPS 增加 ${num(current-base)}，达到等比例增长时预期增量的 ${paIntervalPercent(z,key,3)}。`:
      current===base?'QPS 没有增加，增长收益率为 0%。':`QPS 反而下降 ${num(base-current)}，因此增长收益率为负。`;
    return {formula,lines,meaning:total?`本档每单位${label}的平均 QPS 为上一档的 ${percent(z.overall)}。该指标不参与拐点判定。`:
      `${label}增加 ${num(y-x)}${axis==='rate'?' req/s':''}，${change}`};
  }
  const field={q:'qps',delay:'ttft90',tpot:'tpot90'}[key];
  const [start,end]=key==='dx'?[x,y]:[a[field],b[field]];
  const subject={dx:label,q:'QPS',delay:'TTFT P90',tpot:'TPOT P90'}[key];
  const lines=[`(${end} − ${start}) ÷ ${start} × 100% ≈ ${paIntervalPercent(z,key,3)}`];
  if(key==='delay' && Number.isFinite(z.slope)){
    lines.push(`每单位${label}的首 Token 时延变化 = (${end} − ${start}) ÷ (${y} − ${x}) ≈ ${num(z.slope)} ms`);
  }
  return {formula:`(本档${subject} − 上一档${subject}) ÷ 上一档${subject} × 100%`,lines,
    meaning:`与上一档相比，${subject}的相对变化。${key==='dx'&&axis==='prefix'?'按原始比例计算，增幅与百分点变化含义不同。':'正数表示增加，负数表示下降。'}`};
}
function paMetricVerdict(z,key,axis) {
  if(!PA.pressure.has(axis) || !['gain','delay'].includes(key))return '';
  const gain=key==='gain', hit=gain?z.yieldFlag:z.delayFlag;
  const rule=gain?'低于':'高于', type=gain?'收益递减':'时延劣化';
  return `<div class="pa-verdict${hit?' pa-triggered':''}">${paIntervalNames(axis)[key]}${hit?'':'未'}${rule} ${paState.rules[key]}%，${hit?'标记为'+type+'候选区间':'未触发'+type+'提示'}。</div>`;
}
function paRunComparison(z,axis) {
  const cell=(p,key)=>Number.isFinite(p?.[key])?String(p[key]):'—';
  const rows=[[PA.axes[axis],String(z.x),String(z.y)],['QPS (req/s)',cell(z.a,'qps'),cell(z.b,'qps')],
    ['TTFT P90 (ms)',cell(z.a,'ttft90'),cell(z.b,'ttft90')],['TPOT P90 (ms)',cell(z.a,'tpot90'),cell(z.b,'tpot90')]];
  const slope=Number.isFinite(z.slope)?`<small>每单位${paIntervalAxes[axis].label}的 TTFT P90 变化为 ${paCalcNumber(z.slope)} ms。${axis==='prefix'?'比例按 0～1 计。':''}</small>`:'';
  const link=p=>p?paPointButton(p):'待选代表';
  return `<h3>相邻档位原值</h3><table class="pa-pair-table" data-t108-static><thead><tr><th scope="col">指标</th><th scope="col">上一档</th><th scope="col">本档</th></tr></thead>
    <tbody><tr><th scope="row">代表 Run</th><td>${link(z.a)}</td><td>${link(z.b)}</td></tr>
    ${rows.map(([name,left,right])=>`<tr><th scope="row">${esc(name)}</th><td>${esc(left)}</td><td>${esc(right)}</td></tr>`).join('')}</tbody></table>${slope}`;
}
function paShowCalculation(el) {
  const a=paActive[Number(el.dataset.paSeries)], z=a?.intervals[Number(el.dataset.paPair)];
  const axis=paState.axis, key=el.dataset.paCalc;
  if(!z || (key!=='runs' && !Number.isFinite(z[key])))return;
  paFocus=el;
  const names=paIntervalNames(axis);
  const title=key==='runs'?'相邻档位明细':names[key]+' · '+paIntervalPercent(z,key,3);
  const sub=`${paGroupName(a.group)} · ${a.group.grade}级 · ${paIntervalAxes[axis].label} ${paIntervalRange(z,axis)}`;
  let body='';
  if(key!=='runs'){
    const {meaning,formula,lines}=paMetricExplanation(z,key,axis);
    body=`<p class="pa-meaning">${esc(meaning)}</p>${paMetricVerdict(z,key,axis)}
      <h3>计算公式</h3><div class="pa-formula">${esc(formula)}</div>
      <h3>代入本次数据</h3><ol>${lines.map(s=>'<li>'+esc(s)+'</li>').join('')}</ol>
      <small>按两档原值计算和判定，展示时才舍入。${['gain','overall'].includes(key)?'等比例增长仅作比较参考。':''}</small>`;
  }
  const extra=z.issue?`<p class="pa-issue">${esc(z.issue)}</p>`:'';
  openDrawer(title,sub,`<div class="pa-read pa-calc">${body}${paRunComparison(z,axis)}${extra}</div>`);
}
