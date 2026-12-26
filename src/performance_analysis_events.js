function paDetails(p,near=[]) {
  if (!document.activeElement?.closest('#overlay')) paFocus=document.activeElement;
  // Level details can be opened before any curve has been checked.
  const group=paAll.find(g=>g.points.includes(p));
  const blockers=group?.blockers||[];
  const notes=group?.issues.filter(issue=>!blockers.includes(issue))||[];
  const rows=[['Run',p.runId],['来源 / 发布',p.source+' / '+p.status],['测试套 / 执行用例',[p.suiteId,p.executionId].filter(Boolean).join(' / ')],
    ['冻结版本 / 指纹',[p.versionId,p.fingerprint].filter(Boolean).join(' / ')],['发布身份',p.releaseId],['扫描判定',p.method==='fixed'?'不适用（固定负载）':p.scanStatus],
    ['测试方法 / 场景',[p.method,p.scene].join(' / ')],['模型 / 设备 / 版本',[p.model,p.device,p.version].join(' / ')],
    ['测试路径 / 部署',[paPathLabel(p.path),p.deploy].join(' / ')],['输入 / 输出',[p.input,p.output].join(' / ')],
    ['公共前缀比例',showPrefixRatio(p.prefix,p.phase)],['请求数 / 最大并发',paFmt(p.n)+' / '+paFmt(p.c)],
    ...(p.templateIssue?[['复测依据',p.templateIssue+(p.frozenLoad?' · 冻结请求数 / 最大并发 '+p.frozenLoad.map(v=>v??'待核').join(' / '):'')]]:[]),
    ['请求速率 / 前缀数量',paFmt(p.rate)+' / '+(p.g??'—')],['负载依据',[p.load.rate.detail,p.load.prefixCount.detail].join('；')],
    ['原执行目标 TTFT(s) / TPOT(ms)',paFmt(p.executed.ttft)+' / '+paFmt(p.executed.tpot)],
    ['参考目标 TTFT(ms) / TPOT(ms)',paState.slo.mode==='off'?'关闭':paFmt(paRef(p)?.ttft)+' / '+paFmt(paRef(p)?.tpot)],
    ['参考出处',paRefLabel(paRef(p))],['代表身份',paIdentities().get(p.id)??'未参与分析'],['参考 P90',PA.reference(p,paState.slo).state],['采样 / 来源',[p.n,p.repeat,p.file].filter(v=>v!=null).join(' / ')],['证据限制',blockers.length?'C级 · 暂不跨档位比较。'+blockers.join('；'):notes.join('；')||'仅代表该次实测'],
    ...(blockers.length&&notes.length?[['其他提示',notes.join('；')]]:[])];
  const compare=near.length>1?'<p>邻近数据点</p>'+near.map(paPointButton).join(' '):'';
  const raw=Object.entries(p.raw).map(([k,v])=>[esc(k),esc(v??'')]);
  openDrawer('性能分析 · Run 明细',p.runId,'<div class="pa-read">'+compare+paTable(['字段','值'],rows.map(([k,v])=>[esc(k),esc(v??'待核')]))+'<details><summary>可见原始字段（'+raw.length+'）</summary>'+paTable(['字段','值'],raw)+'</details></div>');
}
function paLevelDetails(button){
  const group=paAll[Number(button.dataset.paLevels)];
  if(!group || !button.isConnected)return;
  paFocus=button;
  const axis=paState.axis, first=group.points[0];
  const title=[first.model,first.version,paPathLabel(first.path)].filter(Boolean).join(' · ');
  const rows=[...group.points].sort((a,b)=>a[axis]-b[axis]||a.id.localeCompare(b.id)).map(p=>{
    const bucket=group.buckets.get(p[axis]);
    const rep=paState.reps.get(JSON.stringify([group.key,p[axis]]));
    const state=PA.shortLoad(p.n,p.c)?PA.shortLoadReason:!bucket?'档位待核':bucket.length===1?'单条':!rep?'待选代表':p.id===rep?'代表':'同档记录';
    const g=p.load?.prefixCount?.status==='conflict'?'冲突':p.g??'待核';
    return [paPointButton(p),...(axis==='c'?[]:[paAxisValue(p[axis])]),esc(g),paFmt(p.n),paFmt(p.c),
      (PA.nc(p)||'待核').replace(/\/1$/,''),state];
  });
  const note=group.variedPrefix?'前缀数量变化，仅供观察趋势。各档保留实测记录，重复档位需手动选择代表。':'';
  openDrawer('分组明细',title,`<div class="pa-read pa-levels">
    <b>${esc(paGroupName(group))}</b>
    <p>${group.buckets.size} 个档位 · ${rows.length} 个数据点 · 按${esc(PA.axes[axis])}去重</p>
    ${note?'<p>'+note+'</p>':''}
    ${paTable(['Run',...(axis==='c'?[]:[PA.axes[axis]]),'前缀数量 G','请求数 N','最大并发 C','N/C','档内状态'],rows,true)}
  </div>`);
}
function paNearby(dot) {
  const rect=dot.getBoundingClientRect(), svg=dot.closest('svg');
  const ids=new Set([...svg.querySelectorAll('[data-pa-dot]')].filter(el=>{
    const r=el.getBoundingClientRect(); return Math.hypot(r.x-rect.x,r.y-rect.y)<=10;
  }).map(el=>el.dataset.paDot));return paRows().filter(p=>ids.has(p.id));
}
function paTooltip(dot,event) {
  if(!paCurrentView())return;
  const p=paCache?.points.find(p=>p.id===dot.dataset.paDot), tip=dot.closest('dialog')?.querySelector('.pa-big-tip')||$('pa-tooltip');
  if(!p||!tip)return;
  const m=dot.dataset.paMetric,r=dot.getBoundingClientRect(),near=paNearby(dot);
  tip.textContent=['工况 '+dot.dataset.paNumber+' · '+p.model+' · '+p.device+' · '+p.version, paPathLabel(p.path)+' · '+p.runId+' · '+p.source,
    '输入 / 输出 '+p.input+' / '+p.output+' · 前缀 '+showPrefixRatio(p.prefix,p.phase),
    '请求数 / 最大并发 '+paFmt(p.n)+' / '+paFmt(p.c)+' · 请求速率 / 前缀数量 '+paFmt(p.rate)+' / '+(p.g??'—'),
    PA.metrics[m][0]+' '+paFmt(paDisplay(m,p[m]),4)+' '+paUnit(m),near.length>1?'邻近 '+near.length+' 点，点击选择 Run':''].filter(Boolean).join('\n');
  tip.hidden=false;tip.style.left=Math.max(4,Math.min((event.clientX||r.x)+12,innerWidth-tip.offsetWidth-6))+'px';
  tip.style.top=Math.max(4,Math.min((event.clientY||r.y)+12,innerHeight-tip.offsetHeight-6))+'px';
  for(const el of document.querySelectorAll('[data-pa-dot]'))el.classList.toggle('pa-highlight',el.dataset.paDot===p.id);
}
function paHideTip() {
  for(const tip of document.querySelectorAll('#pa-tooltip,.pa-big-tip'))tip.hidden=true;
  for(const el of document.querySelectorAll('.pa-highlight'))el.classList.remove('pa-highlight');
}
function paRefreshGroups() {
  paRegroup();paGrid.draw();paRenderResults();
}
function paExport(kind) {
  if(!paCurrentView()||!paCapabilities().export||!lcFresh()||!paCurrentView())return;
  paRegroup(false);
  const roles=paIdentities(),rows=paRows(), axis=paState.axis, meta={算法:PA.algorithm(axis),快照:paCache.stamp,来源:paState.source,分析轴:PA.axes[axis],
    收益阈值:paState.rules.gain,时延阈值:paState.rules.delay,参考模式:paState.slo.mode,参考用例:paState.slo.target,
    自定义TTFT毫秒:paState.slo.mode==='custom'?paState.slo.ttft:'',自定义TPOT毫秒:paState.slo.mode==='custom'?paState.slo.tpot:'',
    筛选:JSON.stringify({top:Object.fromEntries(Object.keys(paFilters).filter(k=>paState.filters[k]?.size).map(k=>[k,[...paState.filters[k]].sort()])),columns:paGrid.criteria()})};
  if(axis==='c')meta.前缀数量分组=paState.strict?'严格模式，按前缀数量分组':'按实测 N/C 分组，前缀数量变化时仅观察趋势';
  meta.resultId=stableHash(JSON.stringify([meta,paCache.scope,paState.strict,paState.multi,paActive.map(a=>[a.group.key,a.levels.map(l=>l.rep?.id??null)])]));
  meta.指标单位='QPS req/s；TTFT、TPOT 原始 ms；压力增幅、效率、时延增幅 %';
  const labels={summary:'结论',intervals:'相邻档位',plans:'补测建议',raw:'原始结果'};
  let data;
  if(kind==='raw') data=rows.map(p=>({...p.raw,分析前缀数量:p.g??'待核',分析来源:p.source,Run:p.runId,发布身份:p.releaseId,冻结配置版本:p.versionId,代表身份:roles.get(p.id)}));
  if(kind==='summary')data=paActive.map(a=>({工况:paGroupName(a.group),组键:a.group.key,代表Run:a.levels.map(l=>l.rep?.runId??'待选').join('|'),
    档数:a.levels.length,收益递减:paOutcome(a,'yieldAt'),时延劣化:paOutcome(a,'delayAt'),最高QPS:a.peaks[0]?.rep.qps,峰值档位:a.peaks.map(l=>l.x).join('|'),
    首次回落:paOutcome(a,'drop'),参考目标:paRefLabel(a.sharedTarget),可比性:a.group.grade,参考边界:a.boundary,最高达标档:a.lastPass?.x,限制:a.group.blockers.includes(PA.shortLoadReason)?PA.shortLoadReason:a.group.variedPrefix?'前缀数量变化，仅供观察趋势':'已测范围内的候选，须复测'}));
  if(kind==='intervals')data=paActive.flatMap(a=>a.intervals.map(z=>({工况:paGroupName(a.group),左档:z.x,右档:z.y,左Run:z.a?.runId,右Run:z.b?.runId,左前缀数量:z.a?.g,右前缀数量:z.b?.g,
    状态:z.status,左TTFT毫秒:z.a?.ttft90,右TTFT毫秒:z.b?.ttft90,左TPOT毫秒:z.a?.tpot90,右TPOT毫秒:z.b?.tpot90,左发布:z.a?.releaseId,右发布:z.b?.releaseId,左QPS:z.a?.qps,右QPS:z.b?.qps,压力增幅百分比:z.dx,QPS增幅百分比:z.q,整体效率百分比:z.overall,
    新增效率百分比:z.gain,TTFT增幅百分比:z.delay,TPOT增幅百分比:z.tpot,TTFT毫秒每单位:z.slope,收益候选:z.yieldFlag,时延候选:z.delayFlag,说明:z.issue})));
  if(kind==='plans')data=paPlans.filter(p=>!p.issue&&paState.checks.has(p.key)).map(p=>({工况:paGroupName(p.group),参考Run:p.ref.runId,配置:p.ref.versionId,
    C:p.c,N:p.n,R:p.ref.rate,G:p.ref.g,输入:p.ref.input,输出:p.ref.output,前缀:p.ref.prefix,目的:p.why,上限批准:p.ref.approval?.approval||'',采样:p.ref.method,执行前提:'候选未冻结，需核对上限、缓存、预热并独立复测'}));
  if(!data?.length){toast('当前没有可导出的已选记录');return;}
  const safe=v=>typeof v==='string' && /^\s*[=+@-]/.test(v) && !/^[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:e[+-]?\d+)?$/i.test(v)?"'"+v:v;
  const columns=[...new Set(data.flatMap(r=>Object.keys(r)).concat(Object.keys(meta)))];
  const records=data.map(r=>{const values={...r,...meta};return Object.fromEntries(columns.map(k=>[k,safe(values[k])]));});
  exportRows(records,'性能分析_'+labels[kind]+'.csv');
}
function paRule(el,normalize) {
  if(!paCurrentView())return;
  const k=el.dataset.pa, fallback=k==='gain'?60:50,cap=k==='gain'?100:1000,raw=el.value;
  const n=raw.trim()!==''&&Number.isFinite(Number(raw))?Number(raw):fallback;
  const next=Math.min(cap,Math.max(0,n));
  if(normalize)el.value=String(next);
  // On blur the input event already updated the page. Replacing a pressed button here loses its click.
  if(next===paState.rules[k])return;
  paState.rules[k]=next;
  paRegroup(false);paRenderResults(true);
}
document.addEventListener('input',event=>{
  if(S.view==='performanceAnalysis' && ['gain','delay'].includes(event.target.dataset.pa))paRule(event.target,false);
});
document.addEventListener('change',event=>{
  const el=event.target;if(!el.closest('.pa-workbench')||!paCurrentView())return;
  const k=el.dataset.pa;
  if(k==='gain'||k==='delay'){paRule(el,true);return;}
  if(k==='sync'){paPlots.sync(el.checked);return;}
  if(k==='showOverall'){paState.showOverall=el.checked;paRenderIntervalTable();return;}
  if(el.hasAttribute('data-pa-filter')){
    const field=el.dataset.paFilter,set=paState.filters[field]??=new Set();
    if(el.checked)set.add(el.value);else set.delete(el.value);
    el.closest('details').querySelector('summary span').textContent=paFilterSummary(field,set);
    paState.chosen.clear();paState.reps.clear();paState.checks.clear();paGrid.reset();
  } else if(el.hasAttribute('data-pa-rep')){
    const [i,j]=el.dataset.paRep.split(':').map(Number),l=paActive[i]?.levels[j];
    if(!l)return;
    if(l.points.some(p=>p.id===el.value))paState.reps.set(l.key,el.value);else paState.reps.delete(l.key);
    paState.checks.clear();
  } else if(el.hasAttribute('data-pa-plan')){
    const p=paPlans[+el.dataset.paPlan];if(!p||p.issue)return;if(el.checked)paState.checks.add(p.key);else paState.checks.delete(p.key);document.querySelector('[data-pa-export=plans]').disabled=!paState.checks.size;return;
  } else if(k==='allRuns'){paState.allRuns=el.checked;paState.curvePage=0;paRenderCharts();return;
  } else if(k==='source'){paState=Object.assign(paInitial(),{source:el.value});paCache=null;render();return;
  } else if(k==='axis'||k==='strict'||k==='multi'){
    if(k==='axis'){
      paState.showOverall=false;
      paState.plots=paPlotState(paState.plots.sync);
    }
    paState[k]=k==='axis'?el.value:el.checked;
    paState.chosen.clear();paState.reps.clear();paState.checks.clear();
  } else if(k==='target')paState.slo.target=el.value;
  else if(k==='slo')paState.slo.mode=el.value;
  else if(k==='ttarget'||k==='ptarget'){const n=PA.num(el.value);paState.slo[k==='ttarget'?'ttft':'tpot']=n>0?n*(k==='ttarget'?1000:1):null;}
  else if(['labels','guide','marks'].includes(k)){paState[k]=el.checked;paRenderCharts();return;}
  else if(k?.startsWith('metric')){paState.metrics[+k.slice(6)]=el.value;paRenderCharts();return;}
  else return;
  paState.rawPage=paState.intervalPage=0;paRefreshGroups();
});
document.addEventListener('click',event=>{
  const el=event.target.closest('button,[data-pa-dot]'),ws=event.target.closest('.pa-workbench');
  for(const menu of document.querySelectorAll('.pa-menu[open]'))if(!menu.contains(event.target))menu.open=false;
  if(paFocus && el?.dataset.action==='close-drawer') {const old=paFocus;paFocus=null;queueMicrotask(()=>old.isConnected&&old.focus());}
  if(!el || (!ws && !el.closest('#drawerbody .pa-read')))return;
  if(!paCurrentView())return;
  if(el.dataset.paExport){paExport(el.dataset.paExport);return;}
  if(el.hasAttribute('data-pa-levels')){paLevelDetails(el);return;}
  if(el.dataset.paCalc){paShowCalculation(el);return;}
  const id=el.dataset.paPoint??el.dataset.paDot;
  if(id){
    const p=paCache.points.find(r=>r.id===id);
    if(p){
      const near=el.dataset.paDot?paNearby(el):[];
      paHideTip();el.closest('dialog')?.close();paDetails(p,near);
    }
    return;
  }
  const k=el.dataset.pa;if(!k)return;
  if(k==='downloadSummary'){paExport('summary');return;}
  if(k==='goPlans'){$('pa-plans')?.scrollIntoView({block:'center'});return;}
  if(k==='clearDeploy'){delete paState.filters.deployment;paState.chosen.clear();paState.reps.clear();paState.checks.clear();paGrid.reset();render();return;}
  if(k==='reset'){paState=paInitial();paCache=null;render();return;}
  if(k==='none'||k==='all'||k==='multiOnly'){paGrid.batch(k);return;}
  else if(k==='chart'||k==='table')paState.chart=k==='chart';
  else if(/^(rawPage|intervalPage|curvePage)(Prev|Next)$/.test(k)){const f=k.startsWith('raw')?'rawPage':k.startsWith('curve')?'curvePage':'intervalPage';paState[f]=Math.max(0,paState[f]+(k.endsWith('Next')?1:-1));}
  else return;
  paRefreshGroups();
});
document.addEventListener('keydown',e=>{
  if(S.view!=='performanceAnalysis')return;
  if(e.key==='Escape'){
    for(const menu of document.querySelectorAll('.pa-menu[open]')){menu.open=false;menu.querySelector('summary').focus();}
    paHideTip();if(paFocus){closeDrawer();if(paFocus.isConnected)paFocus.focus();paFocus=null;}
  }
  if(['Enter',' '].includes(e.key)&&e.target.dataset.paDot){e.preventDefault();e.target.dispatchEvent(new MouseEvent('click',{bubbles:true}));}
});
for(const [type,handler] of [['pointerover',paTooltip],['focusin',paTooltip],['pointerout',paHideTip],['focusout',paHideTip]])
  document.addEventListener(type,e=>{if(e.target?.dataset?.paDot)handler(e.target,e);});
window.addEventListener('pageshow',e=>{if(e.persisted && S.view==='performanceAnalysis'){
  lcFresh();
  if(paCurrentView()){
    paState.reps.clear();paState.checks.clear();
    if(paFocus){paFocus=null;closeDrawer();}
    paGrid.batch('none');
  }
}});
window.addEventListener('focus',()=>{if(S.view==='performanceAnalysis' && !LC_ADMIN){lcFresh();paCurrentView();}});
