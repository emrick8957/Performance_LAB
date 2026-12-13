// The page owns its reading controls. Business data and frozen settings are never mutated.
const PA=PerformanceAnalysis;
const paFilters={model:'模型',device:'设备',version:'软件版本',path:'测试路径',deployment:'部署配置',suite:'测试套来源'};
const paCharts=[['qps','in','out','total','pertotal'],['ttft90','ttft'],['tpot90','tpot'],['pertotal','in','out','qps','sysc']];
const paColors=['#007d80','#426aa3','#a45c22','#735793','#4d7946','#9f486c'];
function paInitial() {
  return {source:'baseline',axis:'c',strict:false,multi:false,filters:{},chosen:null,reps:new Map(),checks:new Set(),scope:null,
    rules:{gain:60,delay:50},slo:{mode:'load',ttft:10000,tpot:20,target:''},metrics:paCharts.map(a=>a[0]),
    chart:true,guide:true,labels:true,marks:true,rawPage:0,intervalPage:0,curvePage:0,allRuns:false};
}
let paState=paInitial(), paCache=null, paAll=[], paActive=[], paPlans=[], paFocus=null;
const paColor=i=>paColors[i%paColors.length];
const paFmt=(x,d=3)=>Number.isFinite(x)?String(+x.toFixed(d)):'—';
const paRange=z=>z?z.x+'～'+z.y:'未触发';
const paAttr=x=>esc(String(x??''));
const paOn=b=>b?' checked':'';
const paOpt=(key,label,v)=>`<option value="${paAttr(key)}"${String(key)===String(v)?' selected':''}>${esc(label)}</option>`;
const paRead='data-pa-read';
function paSelect(id,label,options,value) {
  return `<label>${esc(label)} <select data-pa="${id}" ${paRead}>${options.map(([k,l])=>paOpt(k,l,value)).join('')}</select></label>`;
}
function paButton(id,label) {return `<button type="button" class="b7plain" data-pa="${id}" ${paRead}>${esc(label)}</button>`;}
function paCheck(id,label,on) {return `<label><input type="checkbox" data-pa="${id}" ${paRead}${paOn(on)}> ${esc(label)}</label>`;}
function paSnapshot() {
  const token=LAB_SHARED.revision?.()??lcStoredRaw;
  if (!paCache || paCache.token!==token || paCache.source!==paState.source || paCache.db!==DB) {
    const points=paCollect(paState.source);
    if (paCache) {if(document.querySelector('#drawerbody .pa-read'))closeDrawer();paHideTip();paFocus=null;paState.chosen=null;paState.reps.clear();paState.checks.clear();paState.rawPage=paState.intervalPage=0;}
    paCache={token,db:DB,source:paState.source,points,stamp:LAB_SHARED.revision?.()??stableHash(String(token??''))};
  }
  return paCache;
}
function paAxisValue(x,axis=paState.axis) {
  if(!Number.isFinite(x))return '—';
  if(axis==='prefix')return paFmt(100*x)+'%';
  if(['input','output'].includes(axis) && x>=1024)return paFmt(x/1024,2)+'K';
  return paFmt(x,4);
}
function paFilterValue(p,k){
  if(k==='deployment')return (p.deploy??'待核')+' · '+(p.cards??'—')+'卡 · '+(p.pi??'—')+'P'+(p.di??'—')+'D · '+(p.pc??'—')+'P/'+(p.dc??'—')+'D';
  if(k==='suite')return p.suiteId||p.file||null;
  return p[k];
}
function paGroupName(g){return g.label;}
function paNameGroups(groups) {
  const bins=new Map(),axis=paState.axis;
  for(const g of groups){
    const p=g.points[0],prefix=Number.isFinite(p.prefix)?paAxisValue(p.prefix,'prefix'):p.phase==='纯D'?'不适用':'待核';
    const parts=[axis==='input'?'变输入':paAxisValue(p.input,'input'),axis==='output'?'变输出':paAxisValue(p.output,'output')];
    g.label=parts.join('/')+' · '+(axis==='prefix'?'变前缀':prefix)+' · '+(axis==='rate'?'C'+p.c:'R'+(p.rate??'—'));
    if(!bins.has(g.label))bins.set(g.label,[]);bins.get(g.label).push(g);
  }
  function distinguish(cohort,fields){
    if(cohort.length<2)return;
    const options=fields.map(k=>({k,count:new Set(cohort.map(g=>paFilterValue(g.points[0],k))).size}));
    const best=options.sort((a,b)=>b.count-a.count)[0];
    if(!best || best.count===1){cohort.forEach((g,i)=>g.label+=' · 工况 '+(i+1));return;}
    const sub=new Map();
    for(const g of cohort){
      const v=paFilterValue(g.points[0],best.k)??'待核';g.label+=' · '+v;
      if(!sub.has(v))sub.set(v,[]);sub.get(v).push(g);
    }
    for(const children of sub.values())distinguish(children,fields.filter(k=>k!==best.k));
  }
  for(const cohort of bins.values())distinguish(cohort,['model','version','device','path','deployment','parallel',...(paCapabilities().export?['weights','suite']:[])].filter(k=>axis!=='cards'||k!=='deployment'));
}
function paUnit(k){return ['ttft','ttft90'].includes(k)?'s':PA.metrics[k][1];}
function paDisplay(k,v){return Number.isFinite(v)?(['ttft','ttft90'].includes(k)?v/1000:v):null;}
function paRefLabel(t){
  if(!t)return '目标待核';
  const source=t.mode==='custom'?'自定义':[t.id,t.version,t.source||'冻结目标'].filter(Boolean).join(' · ');
  return source+' · TTFT '+paFmt(t.ttft>0?t.ttft/1000:null)+' s / TPOT '+paFmt(t.tpot)+' ms';
}
function paRegroup(updateGroups=true) {
  if (updateGroups) {
  const filtered=paSnapshot().points.filter(p=>Object.entries(paState.filters).every(([k,set])=>!set.size||set.has(String(paFilterValue(p,k)))));
  paAll=PA.groups(filtered,paState.axis,paState.strict).filter(g=>!paState.multi || g.buckets.size>=2);
  paAll.sort((a,b)=>b.buckets.size-a.buckets.size||(a.points[0].input-b.points[0].input)||a.key.localeCompare(b.key));
  paNameGroups(paAll);
  if (paState.chosen===null) {
    const multi=paAll.filter(g=>g.buckets.size>=2);
    paState.chosen=new Set((multi.length?multi:paAll.slice(0,1)).map(g=>g.key));
  }
  }
  const chosen=paAll.filter(g=>paState.chosen.has(g.key));
  paActive=chosen.map(g=>PA.analyze(g,paState.axis,paState.reps,paState.rules,paState.slo));
  paPlans=paCapabilities().plans?paActive.flatMap(a=>PA.suggestions(a,paState.axis,paLimit(a),paSample)
    .map(p=>({...p,key:JSON.stringify([a.group.key,p.c]),group:a.group}))):[];
  const keys=new Set(paPlans.map(p=>p.key));paState.checks=new Set([...paState.checks].filter(k=>keys.has(k)));
}
function paLimit(a){
  const grants=a.levels.map(l=>l.rep?.approval);
  return grants.length && grants.every(g=>g && Date.parse(g.expires)>Date.now())?Math.min(...grants.map(g=>g.max)):null;
}
function paFiltersHtml(advanced=false) {
  return Object.entries(paFilters).filter(([k])=>(k==='suite')===advanced && (k!=='suite'||paCapabilities().export)).map(([k,label])=>{
    const values=[...new Set(paCache.points.map(p=>paFilterValue(p,k)).filter(v=>v!=null).map(String))].sort();
    const chosen=paState.filters[k]||new Set();
    return `<details class="pa-menu" data-field="${k}"><summary><small>${label}</small><span>${esc([...chosen].join('、')||'全部')}</span></summary><div>${values.map((v,i)=>`<label><input ${paRead} type="checkbox" data-pa-filter="${k}" value="${paAttr(v)}"${paOn(chosen.has(v))}> ${esc(v)}</label>`).join('')||'无选项'}</div></details>`;
  }).join('');
}
function paChips() {
  return paAll.map((g,i)=>`<label class="pa-chip" title="${paAttr(g.grade+'级 · '+g.issues.join('；'))}"><input ${paRead} type="checkbox" data-pa-group="${i}"${paOn(paState.chosen.has(g.key))}> ${esc(paGroupName(g))} <small>${g.grade} · ${g.buckets.size}档/${g.points.length}点</small></label>`).join('')||'没有符合条件的工况';
}
function paTargets() {
  const values=[...new Set(paCache.points.flatMap(p=>p.targets.map(t=>t.id)))].sort();
  return paSelect('target','参考用例',[['','自动唯一匹配'],...values.map(k=>[k,k])],paState.slo.target);
}
function renderPerformanceAnalysis() {
  paRegroup();
  queueMicrotask(()=>{if(S.view==='performanceAnalysis'){document.querySelector('.pa-workbench')?.style.setProperty('--pa-rule-top',document.querySelector('.topbar').getBoundingClientRect().height+'px');paRenderResults();}});
  const s=paState, caps=paCapabilities(), axes=Object.entries(PA.axes);
  return `<div class="pa-workbench"><header class="pa-head"><div><h2>性能分析</h2><p>按可比工况观察吞吐扩展、时延劣化与 SLO 参考边界。</p></div><div>${paButton('reset','重置')} ${caps.export?paButton('downloadSummary','导出分析 CSV'):''} ${caps.plans?paButton('goPlans','查看补测建议 ↓'):''}</div></header>
    <section class="b7card"><div class="pa-head"><h2>01　分析工况</h2><small id="pa-count"></small></div><div class="pa-source">
    ${paSelect('source','数据来源',caps.trajectory?[['baseline','活动基线'],['trajectory','摸高轨迹']]:[['baseline','活动基线']],s.source)}
    </div><div class="pa-filter-grid">${paFiltersHtml()}${paSelect('axis','分析维度（X 轴）',axes,s.axis)}</div>
    <div class="pa-tools"><b>分析曲线</b><span class="spacer"></span>${paButton('multiOnly','选择多档位')}${paButton('all','全选')}${paButton('none','清空')}</div><div id="pa-groups" class="pa-chips">${paChips()}</div>
    <details class="pa-advanced"><summary>高级筛选与参考 SLO</summary><div class="pa-tools">${paFiltersHtml(true)}${paCheck('strict','严格区分来源和采样',s.strict)}${paCheck('multi','仅多档工况',s.multi)}
    ${paSelect('slo','参考 SLO',[['load','使用原测试配置的目标'],['custom','自定义'],['off','关闭']],s.slo.mode)}${paTargets()}
    <label>TTFT (s) <input ${paRead} data-pa="ttarget" type="number" min=".001" step="any" value="${s.slo.ttft===null?'':s.slo.ttft/1000}"></label>
    <label>TPOT (ms) <input ${paRead} data-pa="ptarget" type="number" min=".001" step="any" value="${s.slo.tpot??''}"></label></div></details>
    <div class="pa-notice" id="pa-scope-note"></div></section>
    <section class="b7card pa-rules"><div class="pa-tools"><strong>拐点候选规则</strong>
    <label>新增<span id="pa-axis-label"></span>吞吐效率低于 (%) <input ${paRead} data-pa="gain" type="number" min="0" max="100" step="any" value="${s.rules.gain}"></label>
    <label>TTFT P90 增幅超过 (%) <input ${paRead} data-pa="delay" type="number" min="0" max="1000" step="any" value="${s.rules.delay}"></label>
    <details><summary>规则说明</summary><div>例如并发增加一倍，吞吐只增加一半，收益为 50%。收益越低，增加压力带来的改善越小。单位压力的 TTFT 增量见区间明细。时延按 TTFT P90 相对增幅计算。相等不触发。</div></details></div><small id="pa-rule-summary"></small></section>
    <section class="b7card"><div class="pa-head"><h2>02　性能扩展曲线</h2><div class="pa-tools"><small id="pa-plot-count"></small>${paButton('chart','曲线')}${paButton('table','数据表')}
    ${paCheck('guide','参考线',s.guide)}${paCheck('labels','标注',s.labels)}${paCheck('marks','候选区间',s.marks)}</div></div><div id="pa-plots"></div></section>
    <section class="b7card"><h2>03 性能分析结论</h2><div id="pa-summary"></div><div class="pa-notice" id="pa-limits"></div><details><summary>相邻档位详细分析</summary><div id="pa-intervals"></div></details>
    ${caps.export?'<button data-pa-export="summary">导出结论</button> <button data-pa-export="intervals">导出相邻档位</button>':''}</section>
    ${caps.plans?'<section class="b7card"><h2>04 建议补测档位</h2><p>选择待复测档位可导出建议。执行前请确认采样、资源上限和缓存条件。</p><div id="pa-plans"></div><button data-pa-export="plans">导出选中建议</button></section>':''}
    <section class="b7card"><details><summary id="pa-raw-title">原始测试结果</summary><div id="pa-raw"></div>${caps.export?'<button data-pa-export="raw">导出筛选原始值</button>':''}</details></section>
    <details class="b7card"><summary>指标口径与分析边界</summary><p>数据点保留原始数值。图中 TTFT 换算为秒；候选区间与参考 P90 用于确定复测范围，正式基线资格由原发布流程管理。</p></details><div id="pa-tooltip" role="tooltip" hidden></div></div>`;
}
function paTable(headers,rows) {
  return `<div class="b7scroll"><table class="b7table"><thead><tr>${headers.map(x=>'<th>'+esc(x)+'</th>').join('')}</tr></thead><tbody>${rows.map(cells=>'<tr>'+cells.map(v=>'<td>'+v+'</td>').join('')+'</tr>').join('')}</tbody></table></div>`;
}
const paPageSize=60;
function paPage(items,field,headers,row) {
  const count=Math.max(1,Math.ceil(items.length/paPageSize)),page=Math.min(paState[field],count-1);
  paState[field]=page;
  return paTable(headers,items.slice(page*paPageSize,(page+1)*paPageSize).map(row))+(count>1?`<div class="pa-tools">${paButton(field+'Prev','上一页')} ${page+1}/${count} ${paButton(field+'Next','下一页')}</div>`:'');
}
function paRef(p) {
  return PA.target(p,paState.slo);
}
function paRows() {return [...new Map(paActive.flatMap(a=>a.group.points).map(p=>[p.id,p])).values()];}
function paIdentities(){
  const ids=new Map();for(const a of paActive)for(const l of a.levels)for(const p of l.points)ids.set(p.id,l.rep?(p.id===l.rep.id?'代表':'非代表'):'待选');
  return ids;
}
function paPointButton(p) {return `<button class="b7plain" data-pa-point="${paAttr(p.id)}" ${paRead}>${esc(p.runId)}</button>`;}
function paOutcome(a,kind) {
  if(!PA.pressure.has(paState.axis))return '不适用 · 负载敏感性';
  if(a.levels.length<2)return '不适用 / 档位不足';
  if(a[kind])return paRange(a[kind]);
  const field={yieldAt:'gain',delayAt:'delay',drop:'q'}[kind];
  return a.intervals.every(z=>Number.isFinite(z[field]))?'未触发':'区间数据不足，无法判断';
}
function paRenderResults(rulesOnly=false) {
  if (!$('pa-summary')) return;
  const axis=paState.axis, pressure=PA.pressure.has(axis), ref=paState.slo.mode!=='off';
  $('pa-axis-label').textContent={c:'并发',rate:'请求速率',cards:'卡数'}[axis]||'压力';
  for (const k of ['gain','delay']) document.querySelector('[data-pa="'+k+'"]').disabled=!pressure;
  const ranges=paActive.flatMap(a=>a.intervals);
  $('pa-rule-summary').textContent=pressure?`生效规则 · 收益 < ${paState.rules.gain}% · 时延 > ${paState.rules.delay}% · 收益递减 ${ranges.filter(z=>z.yieldFlag).length} 个区间，时延劣化 ${ranges.filter(z=>z.delayFlag).length} 个区间`:'当前维度仅用于负载敏感性观察';
  const selectedRows=paRows(), levels=paActive.flatMap(a=>a.levels);
  $('pa-count').textContent=paAll.length+' 组 · 已选 '+paActive.length+' 组';
  const demo=selectedRows.filter(p=>p.simulation).length, reps=levels.filter(l=>l.rep).length;
  $('pa-plot-count').textContent=paActive.length+' 组 · '+reps+' 个档位已选分析记录 / '+(levels.length-reps)+' 待选 · '+
    (selectedRows.length-demo)+' 实测'+(demo?' / '+demo+' 模拟':'');
  $('pa-scope-note').textContent=axis==='cards'&&paState.filters.deployment?.size?'固定部署配置会限制卡数档位，可清除部署筛选。':'按实际负载归组。A 严格可比，B 探索性可比，C 工况待核。';
  if(demo)$('pa-scope-note').textContent='空心点为隔离模拟数据，含模拟的曲线仅用于演示。';
  if(axis==='cards'&&paState.filters.deployment?.size)$('pa-scope-note').insertAdjacentHTML('beforeend',paButton('clearDeploy','清除部署筛选'));
  const headers=['工况','数据性质 / 可比性','收益递减候选','TTFT 劣化候选','最高已测 QPS / 档位','首次回落'];
  if (ref) headers.push('参考目标及出处','适用 P90 最高达标档 / 参考边界');
  headers.push('分析限制');
  $('pa-summary').innerHTML=paTable(headers,paActive.map(a=>{
    const row=[esc(paGroupName(a.group)),esc((a.group.points.some(p=>p.simulation)?'含隔离模拟':paState.source==='baseline'?'活动实测':'摸高轨迹')+' · '+a.group.grade+'级'),paOutcome(a,'yieldAt'),paOutcome(a,'delayAt'),
      a.peaks.length?paFmt(a.peaks[0].rep.qps,4)+' / '+a.peaks.map(p=>p.x).join('、')+(a.peaks.includes(a.levels.at(-1))?' · 上界未测':''):'待核',paOutcome(a,'drop')];
    if(ref)row.push(esc(paRefLabel(a.sharedTarget)),(a.lastPass?.x??'—')+' / '+a.boundary);
    const points=a.group.points;
    row.push([a.group.grade+'级',a.levels.length<3?'实测档位不足':'候选待复测',new Set(points.map(p=>p.file)).size>1?'来源不同':'',
      new Set(points.map(p=>p.c&&p.n/p.c)).size>1?'采样比不同':'',points.some(p=>p.prefix>0)?'缓存实际复用待核':''].filter(Boolean).join('；'));return row;
  }));
  $('pa-limits').textContent='分析限制 · '+([...new Set(paActive.flatMap(a=>a.group.issues))].join('、')||'仅代表已测范围，候选区间须复测。');
  const items=paActive.flatMap(a=>a.intervals.map(z=>({a,z})));
  $('pa-intervals').innerHTML=paPage(items,'intervalPage',['工况','档位 / 左右 Run','压力增幅 %','QPS 增幅 %','整体效率 %','新增效率 %','TTFT P90 增幅 %','TPOT P90 增幅 %','TTFT ms/单位','状态'],({a,z})=>
    [esc(paGroupName(a.group)),paRange(z)+'<br>'+[z.a,z.b].map(p=>p?paPointButton(p):'待选').join(' → '),
      paFmt(z.dx),paFmt(z.q),paFmt(z.overall),paFlag(z.gain,z.yieldFlag),paFlag(z.delay,z.delayFlag),paFmt(z.tpot),paFmt(z.slope),`<span class="${z.yieldFlag||z.delayFlag?'pa-warning':''}">${esc(z.status)}</span>${z.issue?'<br>'+esc(z.issue):''}`]);
  const rows=paRows(),roles=paIdentities();
  if(!rulesOnly){
    $('pa-raw-title').textContent='05　原始测试结果（'+rows.length+'）';
    const local=paCapabilities().export;
    $('pa-raw').innerHTML=paPage(rows,'rawPage',['记录 / Run','分析选择','数据性质 / 发布','标准 Case','输入 / 输出 / 前缀','请求数 / 并发','速率 / 前缀数量','QPS','TTFT P90 (s)','TPOT P90 (ms)','原始验收',...(local?['来源']:[]),'冻结版本','证据'],p=>
      [paPointButton(p),esc((roles.get(p.id)||'待核')+(p.certificate?' · 已确认最终基线':'')),esc(p.sourceKind||p.status),esc(p.caseId??'—'),
      esc([p.input,p.output,showPrefixRatio(p.prefix,p.phase)].join(' / ')),paFmt(p.n)+' / '+paFmt(p.c),paFmt(p.rate)+' / '+esc(p.g??'—'),
      paFmt(p.qps,4),paFmt(paDisplay('ttft90',p.ttft90),4),paFmt(p.tpot90),esc(p.raw['数据性质 / 验收']??'—'),...(local?[esc(p.file??'—')]:[]),esc(p.versionId??'待核'),esc(p.issues.join('；')||'已关联')]);
  }
  const plan=$('pa-plans');
  if(plan){const btn=plan.parentElement.querySelector('[data-pa-export=plans]');if(btn)btn.disabled=!paState.checks.size;}
  if(plan)plan.innerHTML=paPlans.length?paTable(['选择','工况','建议最大并发 / 请求数 / 请求速率 / 前缀数量','来源 Run','目的'],paPlans.map((p,i)=>[
    `<input data-pa-plan="${i}" type="checkbox"${paOn(paState.checks.has(p.key))}>`,esc(paGroupName(p.group)),[p.c,p.n??'待核',p.ref.rate??'待核',p.ref.g??'待核'].map(esc).join(' / '),paPointButton(p.ref),p.why])):(axis==='c'?'缺少可比档位或原始配置，暂不能定位拐点。':'当前维度请手动确定补测档位。');
  if(rulesOnly)paUpdateBands();else paRenderCharts();
}
const paFlag=(v,on)=>on?'<strong class="pa-warning">'+paFmt(v)+'</strong>':paFmt(v);
function paRepresentatives() {
  const rows=[];
  for(const a of paActive) for(const l of a.levels) if(l.points.length>1) rows.push(
    `<label>${esc(paGroupName(a.group))} · ${l.x} <select data-pa-rep="${paAttr(l.key)}" ${paRead}>
    ${paOpt('','选择用于分析的测试结果',l.rep?.id||'')}${l.points.map(p=>paOpt(p.id,p.runId,l.rep?.id)).join('')}</select></label>`);
  return rows.length?'<div class="pa-tools">'+rows.join('')+'</div>':'';
}
function paRenderCharts() {
  const area=$('pa-plots');if(!area)return;
  const reps=paRepresentatives(), legend=paActive.map((a,i)=>`<span style="color:${paColor(i)}">● ${esc(paGroupName(a.group))}</span>`).join(' ');
  if(!paActive.length){area.innerHTML='<p>未选择工况或没有可见记录。</p>';return;}
  if(!paState.chart){
    const presented=paActive.flatMap(a=>paState.allRuns?
      a.group.points.map(p=>({group:a.group,x:p[paState.axis],p})):
      a.levels.map(l=>({group:a.group,x:l.x,p:l.rep})));
    const roles=paIdentities();
    const headers=['工况','Run','分析选择',PA.axes[paState.axis],...paState.metrics.map(k=>PA.metrics[k][0]+' / '+paUnit(k))];
    area.innerHTML=reps+paCheck('allRuns','查看全部 Run',paState.allRuns)+paPage(presented,'curvePage',headers,({group,x,p})=>[
      esc(paGroupName(group)),p?paPointButton(p):'待选代表',p?esc(roles.get(p.id)||'待核'):'待选',paAxisValue(x),
      ...paState.metrics.map(k=>paFmt(paDisplay(k,p?.[k])))
    ]);
    return;
  }
  area.innerHTML=reps+'<div class="pa-legend">'+legend+'</div><div class="pa-grid">'+paState.metrics.map((key,i)=>
    '<div class="pa-chart">'+paSelect('metric'+i,['吞吐表现','首 Token 时延','后续 Token 时延','吞吐 / 资源效率'][i],paCharts[i].map(k=>[k,PA.metrics[k][0]+' ('+paUnit(k)+')']),key)+paSvg(key)+'</div>').join('')+'</div>';
}
function paBands(metric,lo,hi) {
  const bands=[],labels=[],X=x=>hi===lo?238:54+370*(x-lo)/(hi-lo);
  if(paState.marks)for(const [i,a] of paActive.entries()){
    const flag=metric==='qps'?a.yieldAt:metric==='ttft90'?a.delayAt:null;
    if(!flag)continue;
    const color=paColor(i),text=paGroupName(a.group)+' · '+(metric==='qps'?'收益递减':'时延劣化')+'候选 '+paRange(flag);
    bands.push(`<rect data-pa-band="${metric}" x="${X(flag.x)}" y="23" width="${X(flag.y)-X(flag.x)}" height="136" fill="${color}" opacity=".12"><title>${esc(text)}</title></rect>`);
    if(paState.labels)labels.push(`<span style="color:${color}">▧ ${esc(text)}</span>`);
  }
  return {bands:bands.join(''),labels:labels.join(' ')};
}
function paUpdateBands(){
  for(const svg of document.querySelectorAll('#pa-plots svg[data-metric]')){
    const current=paBands(svg.dataset.metric,Number(svg.dataset.lo),Number(svg.dataset.hi));
    svg.querySelector('[data-bands]').innerHTML=current.bands;
    svg.closest('.pa-chart').querySelector('[data-band-labels]').innerHTML=current.labels;
  }
}
function paSvg(metric) {
  const axis=paState.axis, levels=paActive.flatMap(a=>a.levels), xs=levels.map(l=>l.x);
  const vals=levels.map(l=>l.rep?.[metric]).filter(Number.isFinite);
  if(!vals.length)return '<p>所选分析记录没有可用的指标值</p>';
  const reference=paState.guide && paState.slo.mode!=='off' && ['ttft90','tpot90'].includes(metric);
  const refs=reference?paActive.flatMap((a,i)=>{
    const v=a.sharedTarget?.[metric==='ttft90'?'ttft':'tpot'];
    return v>0?[{v,color:paColor(i),name:paGroupName(a.group)}]:[];
  }):[];
  const lo=xs.reduce((n,x)=>Math.min(n,x),Infinity),hi=xs.reduce((n,x)=>Math.max(n,x),-Infinity);
  const top=vals.concat(refs.map(r=>r.v)).reduce((n,v)=>Math.max(n,v),0)*1.1||1;
  const X=x=>hi===lo?238:54+370*(x-lo)/(hi-lo),Y=y=>159-133*y/top;
  const ticks=[...new Set(xs)].sort((a,b)=>a-b);
  const shown=ticks.length<=6?ticks:[...new Set(Array.from({length:6},(_,i)=>ticks[Math.round((ticks.length-1)*i/5)]))];
  let svg=`<svg data-metric="${metric}" data-lo="${lo}" data-hi="${hi}" viewBox="0 0 452 198" aria-label="${PA.metrics[metric][0]}"><title>${PA.metrics[metric][0]} (${paUnit(metric)})</title>`;
  for(let i=0;i<=4;i++){
    const v=top*i/4,y=Y(v);
    svg+=`<path d="M54 ${y}H424" stroke="#dce4e8"/><text x="50" y="${y+4}" text-anchor="end">${paFmt(paDisplay(metric,v),2)}</text>`;
  }
  for(const x of shown)svg+=`<text x="${X(x)}" y="177" text-anchor="middle">${paAxisValue(x,axis)}</text>`;
  svg+=`<text x="239" y="193" text-anchor="middle">${esc(PA.axes[axis])}</text><text x="10" y="14">${esc(paUnit(metric))}</text>`;
  const captions=[];
  for(const r of refs){
    const label=r.name+' · '+paFmt(paDisplay(metric,r.v))+' '+paUnit(metric)+' 参考';
    svg+=`<path d="M54 ${Y(r.v)}H424" stroke="${r.color}" opacity=".65" stroke-dasharray="5 3"><title>${esc(label)}</title></path>`;
    captions.push(`<span style="color:${r.color}">┄ ${esc(label)}</span>`);
  }
  const flags=paBands(metric,lo,hi);
  svg+='<g data-bands>'+flags.bands+'</g>';
  const occupied=[];
  for(const [i,a] of paActive.entries()){
    const color=paColor(i),name=paGroupName(a.group);
    if(paState.labels && metric==='qps' && a.peaks.length)captions.push(`<span style="color:${color}">${esc(name)} · 最高 ${paFmt(a.peaks[0].rep.qps,4)} @ ${a.peaks.map(l=>paAxisValue(l.x)).join('、')}${a.drop?' · 首次回落 '+paRange(a.drop):''}</span>`);
    let path='',previous=null;
    for(const l of a.levels){
      const p=l.rep,v=p?.[metric];if(!Number.isFinite(v)){previous=null;continue;}
      path+=(previous && PA.compatibleMetric(previous,p,metric)?'L':'M')+X(l.x)+' '+Y(v)+' ';previous=p;
    }
    svg+=`<path data-pa-series="${metric}" d="${path}" fill="none" stroke="${color}" stroke-width="1.8"/>`;
    for(const l of a.levels){
      const p=l.rep,v=p?.[metric];if(!Number.isFinite(v))continue;
      const x=X(l.x),y=Y(v),peak=metric==='qps'&&a.peaks.includes(l);
      if(peak&&paState.labels)svg+=`<circle cx="${x}" cy="${y}" r="6" fill="none" stroke="${color}"/>`;
      svg+=`<circle data-pa-dot="${paAttr(p.id)}" data-pa-metric="${metric}" tabindex="0" role="button" aria-label="${paAttr(p.runId+' '+PA.metrics[metric][0]+' '+paFmt(paDisplay(metric,v))+' '+paUnit(metric))}" cx="${x}" cy="${y}" r="3.6" fill="${p.simulation?'white':color}" stroke="${color}"/>`;
      if(paState.labels && (peak || l===a.levels.at(-1) || (a.levels.length<=16 && !p.simulation))){
        const tx=Math.min(401,Math.max(70,x)),ty=Math.max(16,y-8);
        if(!occupied.some(o=>Math.abs(o[0]-tx)<37&&Math.abs(o[1]-ty)<13)){
          occupied.push([tx,ty]);svg+=`<text pointer-events="none" x="${tx}" y="${ty}" text-anchor="middle">${paFmt(paDisplay(metric,v),3)}</text>`;
        }
      }
    }
  }
  return '<div class="pa-captions"><span data-band-labels>'+flags.labels+'</span>'+captions.join(' ')+'</div>'+svg+'</svg>';
}
