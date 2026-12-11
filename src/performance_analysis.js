// The page owns its reading controls. Business data and frozen settings are never mutated.
const PA=PerformanceAnalysis;
const paFilters={model:'模型',device:'设备',version:'软件版本',path:'测试路径',deploy:'部署'};
const paCharts=[['qps','in','out','total','pertotal'],['ttft90','ttft'],['tpot90','tpot'],['pertotal','in','out','qps','sysc']];
const paColors=['#007d80','#426aa3','#a45c22','#735793','#4d7946','#9f486c'];
function paInitial() {
  return {source:'baseline',axis:'c',strict:false,multi:false,filters:{},chosen:null,reps:new Map(),checks:new Set(),scope:null,
    rules:{gain:60,delay:50},slo:{mode:'load',ttft:10000,tpot:20,target:''},metrics:paCharts.map(a=>a[0]),
    chart:true,guide:true,labels:true,marks:true,rawPage:0,intervalPage:0};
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
    if (paCache) {paFocus=null;paState.chosen=null;paState.reps.clear();paState.checks.clear();paState.rawPage=paState.intervalPage=0;}
    paCache={token,db:DB,source:paState.source,points,stamp:LAB_SHARED.revision?.()??stableHash(String(token??''))};
  }
  return paCache;
}
function paGroupName(group) {
  const r=group.points[0];
  const detail=group.issues.length?' · '+(r.runId??'')+' · '+group.issues.join('；'):'';
  return `${r.model??'模型待核'} · ${r.version??'—'} · ${r.input??'—'}/${r.output??'—'} · 前缀 ${Number.isFinite(r.prefix)?paFmt(r.prefix*100)+'%':'—'} · ${r.device??'—'} · ${r.path??'—'}${detail}`;
}
function paRegroup(updateGroups=true) {
  if (updateGroups) {
  const filtered=paSnapshot().points.filter(p=>Object.entries(paState.filters).every(([k,set])=>!set.size||set.has(String(p[k]))));
  paAll=PA.groups(filtered,paState.axis,paState.strict).filter(g=>!paState.multi || g.buckets.size>=2);
  if (paState.chosen===null) {
    const multi=paAll.filter(g=>g.buckets.size>=2);
    paState.chosen=new Set((multi.length?multi:paAll.slice(0,1)).map(g=>g.key));
  }
  }
  const chosen=paAll.filter(g=>paState.chosen.has(g.key));
  paActive=chosen.map(g=>PA.analyze(g,paState.axis,paState.reps,paState.rules,paState.slo));
  paPlans=paCapabilities().plans?paActive.flatMap(a=>PA.suggestions(a,paState.axis,a.levels.at(-1)?.rep?.cap,paSample)
    .map(p=>({...p,key:JSON.stringify([a.group.key,p.c]),group:a.group}))):[];
  const keys=new Set(paPlans.map(p=>p.key));paState.checks=new Set([...paState.checks].filter(k=>keys.has(k)));
}
function paFiltersHtml() {
  return Object.entries(paFilters).map(([k,label])=>{
    const values=[...new Set(paCache.points.map(p=>p[k]).filter(v=>v!=null).map(String))].sort();
    const chosen=paState.filters[k]||new Set();
    return `<details class="pa-menu"><summary>${label} · ${chosen.size||'全部'}</summary><div>${values.map((v,i)=>`<label><input ${paRead} type="checkbox" data-pa-filter="${k}" value="${paAttr(v)}"${paOn(chosen.has(v))}> ${esc(v)}</label>`).join('')||'无选项'}</div></details>`;
  }).join('');
}
function paChips() {
  return paAll.map((g,i)=>`<label class="pa-chip"><input ${paRead} type="checkbox" data-pa-group="${i}"${paOn(paState.chosen.has(g.key))}> ${esc(paGroupName(g))}（${g.buckets.size} 档 / ${g.points.length} Run）</label>`).join('')||'没有符合条件的工况';
}
function paTargets() {
  const values=[...new Set(paCache.points.flatMap(p=>p.targets.map(t=>t.id)))].sort();
  return paSelect('target','参考用例',[['','自动唯一匹配'],...values.map(k=>[k,k])],paState.slo.target);
}
function renderPerformanceAnalysis() {
  paRegroup();
  queueMicrotask(()=>{if(S.view==='performanceAnalysis'){document.querySelector('.pa-workbench')?.style.setProperty('--pa-rule-top',document.querySelector('.topbar').getBoundingClientRect().height+'px');paRenderResults();}});
  const s=paState, caps=paCapabilities(), axes=Object.entries(PA.axes);
  return `<div class="pa-workbench"><section class="b7card"><h2>01 分析工况</h2><div class="pa-tools">
    ${paSelect('source','数据来源',caps.trajectory?[['baseline','活动基线'],['trajectory','摸高轨迹']]:[['baseline','活动基线']],s.source)}
    ${paFiltersHtml()}${paSelect('axis','分析维度',axes,s.axis)}${paButton('reset','重置')}</div>
    <details><summary>高级筛选与参考 SLO</summary><div class="pa-tools">${paCheck('strict','严格区分来源和采样',s.strict)}${paCheck('multi','仅多档工况',s.multi)}
    ${paSelect('slo','参考 SLO',[['load','按冻结负载'],['custom','自定义'],['off','关闭']],s.slo.mode)}${paTargets()}
    <label>TTFT (s) <input ${paRead} data-pa="ttarget" type="number" min=".001" step="any" value="${s.slo.ttft===null?'':s.slo.ttft/1000}"></label>
    <label>TPOT (ms) <input ${paRead} data-pa="ptarget" type="number" min=".001" step="any" value="${s.slo.tpot??''}"></label></div></details>
    <div class="pa-tools"><b>分析曲线</b>${paButton('all','全选')}${paButton('multiOnly','仅选多档')}${paButton('none','清空')}</div><div id="pa-groups" class="pa-chips">${paChips()}</div></section>
    <section class="b7card pa-rules"><div class="pa-tools"><strong>拐点候选规则</strong>
    <label>新增<span id="pa-axis-label"></span>吞吐效率低于 (%) <input ${paRead} data-pa="gain" type="number" min="0" max="100" step="any" value="${s.rules.gain}"></label>
    <label>TTFT P90 增幅超过 (%) <input ${paRead} data-pa="delay" type="number" min="0" max="1000" step="any" value="${s.rules.delay}"></label>
    <details><summary>规则说明</summary><div>收益按相邻实测档位的 QPS 增量与起点单位压力吞吐计算。时延按 TTFT P90 相对增幅计算。相等不触发。</div></details></div><small id="pa-rule-summary"></small></section>
    <section class="b7card"><h2>02 性能扩展曲线</h2><div class="pa-tools">${paButton('chart','曲线')}${paButton('table','数据表')}
    ${paCheck('guide','参考线',s.guide)}${paCheck('labels','标注',s.labels)}${paCheck('marks','候选区间',s.marks)}</div><div id="pa-plots"></div></section>
    <section class="b7card"><h2>03 性能分析结论</h2><div id="pa-summary"></div><details><summary>相邻档位详细分析</summary><div id="pa-intervals"></div></details>
    ${caps.export?'<button data-pa-export="summary">导出结论</button> <button data-pa-export="intervals">导出相邻档位</button>':''}</section>
    ${caps.plans?'<section class="b7card"><h2>04 建议补测档位</h2><div id="pa-plans"></div><button data-pa-export="plans">导出选中建议</button></section>':''}
    <section class="b7card"><details><summary id="pa-raw-title">数据点与原始结果追溯</summary><div id="pa-raw"></div>${caps.export?'<button data-pa-export="raw">导出筛选原始值</button>':''}</details></section>
    <div id="pa-tooltip" role="tooltip" hidden></div></div>`;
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
function paRows() {return paActive.flatMap(a=>a.group.points);}
function paPointButton(p) {return `<button class="b7plain" data-pa-point="${paAttr(p.id)}" ${paRead}>${esc(p.runId)}</button>`;}
function paRenderResults() {
  if (!$('pa-summary')) return;
  const axis=paState.axis, pressure=PA.pressure.has(axis), ref=paState.slo.mode!=='off';
  $('pa-axis-label').textContent={c:'并发',rate:'请求速率',cards:'卡数'}[axis]||'压力';
  for (const k of ['gain','delay']) document.querySelector('[data-pa="'+k+'"]').disabled=!pressure;
  $('pa-rule-summary').textContent=pressure?`生效规则 · 收益 < ${paState.rules.gain}% · 时延 > ${paState.rules.delay}%`:'当前维度仅用于负载敏感性观察';
  const headers=['工况','收益递减候选','TTFT 劣化候选','最高已测 QPS / 档位','首次回落'];
  if (ref) headers.push('适用 P90 最高达标档 / 参考边界');
  headers.push('分析限制');
  $('pa-summary').innerHTML=paTable(headers,paActive.map(a=>{
    const valid=a.levels.length>=2, range=z=>pressure && valid?paRange(z):'不适用 / 档位不足';
    const row=[esc(paGroupName(a.group)),range(a.yieldAt),range(a.delayAt),
      a.peaks.length?paFmt(a.peaks[0].rep.qps,4)+' / '+a.peaks.map(p=>p.x).join('、')+(a.peaks.includes(a.levels.at(-1))?' · 上界未测':''):'待核',range(a.drop)];
    if(ref)row.push((a.lastPass?.x??'—')+' / '+a.boundary);
    const points=a.group.points;
    row.push([a.levels.length<3?'实测档位不足':'候选待复测',new Set(points.map(p=>p.file)).size>1?'来源不同':'',
      new Set(points.map(p=>p.c&&p.n/p.c)).size>1?'采样比不同':'',points.some(p=>p.prefix>0)?'缓存实际复用待核':''].filter(Boolean).join('；'));return row;
  }));
  const items=paActive.flatMap(a=>a.intervals.map(z=>({a,z})));
  $('pa-intervals').innerHTML=paPage(items,'intervalPage',['工况','档位 / 左右 Run','压力增幅 %','QPS 增幅 %','整体效率 %','新增效率 %','TTFT P90 增幅 %','TPOT P90 增幅 %','TTFT ms/单位','状态'],({a,z})=>
    [esc(paGroupName(a.group)),paRange(z)+'<br>'+[z.a,z.b].map(p=>p?paPointButton(p):'待选').join(' → '),
      paFmt(z.dx),paFmt(z.q),paFmt(z.overall),paFlag(z.gain,z.yieldFlag),paFlag(z.delay,z.delayFlag),paFmt(z.tpot),paFmt(z.slope),esc(z.issue||'可评价')]);
  const rows=paRows();
  $('pa-raw-title').textContent='数据点与原始结果追溯（'+rows.length+'）';
  $('pa-raw').innerHTML=paPage(rows,'rawPage',['Run','工况','档位','请求数 / 并发','速率 / 前缀数量','配置版本','发布状态','证据'],p=>
    [paPointButton(p),esc(p.model),paFmt(p[axis]),paFmt(p.n)+' / '+paFmt(p.c),paFmt(p.rate)+' / '+esc(p.g??'—'),esc(p.versionId??'待核'),esc(p.status),esc(p.issues.join('；')||'已关联')]);
  const plan=$('pa-plans');
  if(plan)plan.innerHTML=paPlans.length?paTable(['选择','工况','建议 C / N / R / G','来源 Run','目的'],paPlans.map((p,i)=>[
    `<input data-pa-plan="${i}" type="checkbox"${paOn(paState.checks.has(p.key))}>`,esc(paGroupName(p.group)),[p.c,p.n??'待核',p.ref.rate??'待核',p.ref.g??'待核'].map(esc).join(' / '),paPointButton(p.ref),p.why])):(axis==='c'?'当前可比实测档位或冻结证据不足。':'当前维度请手动确定补测档位。');
  paRenderCharts();
}
const paFlag=(v,on)=>on?'<strong class="pa-warning">'+paFmt(v)+'</strong>':paFmt(v);
function paRepresentatives() {
  const rows=[];
  for(const a of paActive) for(const l of a.levels) if(l.points.length>1) rows.push(
    `<label>${esc(paGroupName(a.group))} · ${l.x} <select data-pa-rep="${paAttr(l.key)}" ${paRead}>
    ${paOpt('','选择代表 Run',l.rep?.id||'')}${l.points.map(p=>paOpt(p.id,p.runId,l.rep?.id)).join('')}</select></label>`);
  return rows.length?'<div class="pa-tools">'+rows.join('')+'</div>':'';
}
function paRenderCharts() {
  const area=$('pa-plots');if(!area)return;
  const reps=paRepresentatives(), legend=paActive.map((a,i)=>`<span style="color:${paColor(i)}">● ${esc(paGroupName(a.group))}</span>`).join(' ');
  if(!paActive.length){area.innerHTML='<p>未选择工况或没有可见记录。</p>';return;}
  if(!paState.chart){area.innerHTML=reps+paPage(paRows(),'rawPage',['Run',PA.axes[paState.axis],...paState.metrics.map(k=>PA.metrics[k].join(' / '))],p=>[paPointButton(p),paFmt(p[paState.axis]),...paState.metrics.map(k=>paFmt(p[k]))]);return;}
  area.innerHTML=reps+'<div class="pa-legend">'+legend+'</div><div class="pa-grid">'+paState.metrics.map((key,i)=>
    '<div class="pa-chart">'+paSelect('metric'+i,['吞吐','TTFT','TPOT','资源效率'][i],paCharts[i].map(k=>[k,PA.metrics[k].join(' / ')]),key)+paSvg(key)+'</div>').join('')+'</div>';
}
function paSvg(metric) {
  const axis=paState.axis, levels=paActive.flatMap(a=>a.levels), xs=levels.map(l=>l.x);
  const vals=levels.map(l=>l.rep?.[metric]).filter(Number.isFinite);
  if(!vals.length)return '<p>当前指标无有效代表值</p>';
  const limits=new Set();
  if(paState.guide && paState.slo.mode!=='off' && ['ttft90','tpot90'].includes(metric))
    for(const l of levels) if(l.rep){const v=paRef(l.rep)?.[metric==='ttft90'?'ttft':'tpot'];if(v>0)limits.add(v);}
  const lo=xs.reduce((a,b)=>Math.min(a,b),Infinity), hi=xs.reduce((a,b)=>Math.max(a,b),-Infinity);
  const top=[...vals,...limits].reduce((a,b)=>Math.max(a,b),1)*1.08;
  const X=x=>hi===lo?239:54+370*(x-lo)/(hi-lo), Y=y=>158-137*(y/top);
  let svg=`<svg viewBox="0 0 452 198" aria-label="${PA.metrics[metric][0]}"><title>${PA.metrics[metric].join(' / ')}</title>`;
  for(let i=0;i<=4;i++){
    const v=top*i/4,y=Y(v),x=lo+(hi-lo)*i/4;
    svg+=`<path d="M54 ${y}H424" stroke="#dce4e8"/><text x="50" y="${y+4}" text-anchor="end">${paFmt(v,1)}</text>`;
    if(hi!==lo || i===0)svg+=`<text x="${X(x)}" y="176" text-anchor="middle">${paFmt(x,2)}</text>`;
  }
  svg+=`<text x="239" y="193" text-anchor="middle">${esc(PA.axes[axis])}</text><text x="4" y="12">${esc(PA.metrics[metric][1])}</text>`;
  for(const v of limits)svg+=`<path d="M54 ${Y(v)}H424" stroke="#908358" stroke-dasharray="5 3"><title>参考目标 ${paFmt(v)} ms</title></path>`;
  for(const [i,a] of paActive.entries()){
    const color=paColor(i),flag=metric==='qps'?a.yieldAt:metric==='ttft90'?a.delayAt:null;
    if(paState.marks && flag && paState.labels && i<3)svg+='<text x="'+X((flag.x+flag.y)/2)+'" y="'+(28+i*13)+'" text-anchor="middle">'+(metric==='qps'?'收益':'时延')+'候选 '+paRange(flag)+'</text>';
    if(paState.marks && flag)svg+=`<rect x="${X(flag.x)}" y="20" width="${X(flag.y)-X(flag.x)}" height="138" fill="${color}" opacity=".12"><title>${esc(paGroupName(a.group))} · ${paRange(flag)} · ${esc(flag.a.runId)} → ${esc(flag.b.runId)} · 新增效率 ${paFmt(flag.gain)}% · TTFT 增幅 ${paFmt(flag.delay)}%</title></rect>`;
    let path='',start=true,previous=null;
    for(const l of a.levels){
      const v=l.rep?.[metric];if(!Number.isFinite(v)){start=true;continue;}
      const scope=l.rep.scopes[metric];path+=(start||scope!==previous?'M':'L')+X(l.x)+' '+Y(v)+' ';start=false;previous=scope;
    }
    svg+=`<path d="${path}" fill="none" stroke="${color}" stroke-width="1.8"/>`;
    for(const l of a.levels){const p=l.rep,v=p?.[metric];if(!Number.isFinite(v))continue;
      svg+=`<circle data-pa-dot="${paAttr(p.id)}" data-pa-metric="${metric}" tabindex="0" role="button" aria-label="${paAttr(p.runId+' '+PA.metrics[metric][0]+' '+v)}" cx="${X(l.x)}" cy="${Y(v)}" r="4" fill="${color}"/>`;
      if(paState.labels && a.levels.length<=12 && paActive.length<=3 && (l===a.levels.at(-1) || metric==='qps' && a.peaks.includes(l)))
        svg+=`<text pointer-events="none" x="${X(l.x)-3}" y="${Math.max(16,Y(v)-7-i*9)}" text-anchor="end">${metric==='qps' && a.peaks.includes(l)?'最高 ':''}${paFmt(v,2)}</text>`;
    }
  }
  return svg+'</svg>';
}
