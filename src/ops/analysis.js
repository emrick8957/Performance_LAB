const analysis={catalog:null,templates:[],executed:null,serial:0,request:null,tab:'trend',page:0,filter:'',period:'both',keys:[],specs:new Map(),initialized:false};
let memberControls=null,memberDownloads=null,memberExportSingle=null,memberTemplateState=null;
const groups=()=>analysis.catalog?.items||[];
const activeGroups=()=>groups().filter(g=>g.source===$('source').value&&g.model===$('model').value);
const distinct=list=>[...new Set(list)];
const metricGroups={load:'业务负载',experience:'推理体验',efficiency:'算力效率',resource:'资源规模'};
const selectedKeys=()=>analysis.keys.slice();
const metricName=s=>[s.name,s.window,s.grain,s.agg,s.unit,s.op].filter(Boolean).join(' · ');
const calendarName=id=>id==='natural'?'自然日':'中国工作日历';
function setOptions(node,values,preferred,label=v=>v){
  node.innerHTML=values.map(v=>opt(v,label(v))).join('');
  if(values.includes(preferred))node.value=preferred;
}
function selectionNotice(message=''){$('selectionNotice').textContent=message;}
function setKeys(keys,{warn=true}={}){
  const wanted=distinct(keys),kept=wanted.filter(key=>analysis.specs.has(key));
  analysis.keys=kept.slice(0,32);
  const missing=wanted.length-kept.length,over=kept.length-analysis.keys.length;
  if(warn)selectionNotice([missing?missing+' 项原选指标在当前模型、来源或授权范围内不可用，已移除。':'',over?'单次最多选择 32 项指标。':''].filter(Boolean).join(' '));
  renderSelection();
}
function renderSelection(){
  const checked=new Set(analysis.keys);
  for(const input of $('metrics').querySelectorAll('input[type=checkbox]'))input.checked=checked.has(input.value);
  $('selectedCount').textContent=String(analysis.keys.length);
  $('metricChips').innerHTML=analysis.keys.map((key,i)=>{
    const s=analysis.specs.get(key);
    const label=s.name+' · '+(s.window||'未标注窗口');
    // Keep the complete configuration visible when names/windows alone collide.
    const duplicate=analysis.keys.some(k=>k!==key&&analysis.specs.get(k)?.name===s.name&&analysis.specs.get(k)?.window===s.window);
    const title=metricName(s)+' · '+s.key;
    return '<button type="button" class="ops-chip" data-remove-metric="'+i+'" title="'+esc(title)+'" aria-label="移除 '+esc(title)+'">'+esc(duplicate?metricName(s)+' · '+s.id:label)+' <span aria-hidden="true">×</span></button>';
  }).join('')||'<span class="muted">尚未选择指标</span>';
  $('execute').disabled=!analysis.catalog?.snapshot||!analysis.keys.length||!$('model').value;
  memberTemplateState?.();
}
function filterMetrics(){
  const q=$('metricSearch').value.trim().toLowerCase(),group=$('metricGroup').value;
  let shown=0;
  for(const row of $('metrics').children){
    const spec=analysis.specs.get(row.querySelector('input').value);
    row.hidden=!!(group&&spec.group!==group)||![spec.id,spec.key,metricName(spec),metricGroups[spec.group]||spec.group].join(' ').toLowerCase().includes(q);
    if(!row.hidden)shown++;
  }
  $('metricEmpty').hidden=shown>0;
}
function renderMetricPicker(){
  const current=$('metricGroup').value;
  const available=distinct([...analysis.specs.values()].map(s=>s.group||'')).filter(Boolean);
  setOptions($('metricGroup'),['',...available],current,v=>v?(metricGroups[v]||v):'全部分类');
  $('metrics').innerHTML=[...analysis.specs.values()].map(s=>'<label title="'+esc(s.key)+'"><input type="checkbox" value="'+esc(s.key)+'"> <span>'+esc(metricName(s))+'</span></label>').join('');
  filterMetrics();
}
function syncQuick(){
  for(const b of document.querySelectorAll('[data-recent]'))b.setAttribute('aria-pressed',String(b.dataset.recent===$('range').value));
}
function presetDates(){
  if($('range').value!=='custom'){
    const end=activeGroups().map(g=>g.to).sort().at(-1),n=+$('range').value;
    $('end').value=end||'';$('start').value=end?addDays(end,1-n):'';
  }
  syncQuick();
}
function setupGroups(changeModel=true,initialize=false){
  const oldModel=$('model').value,oldRaw=$('raw').value,oldKeys=selectedKeys();
  if(changeModel)setOptions($('model'),distinct(groups().filter(g=>g.source===$('source').value).map(g=>g.model)),oldModel);
  const list=activeGroups();
  const ranges=distinct(list.map(g=>g.from+' 至 '+g.to));
  $('sourceDates').textContent=ranges.length?'可查询日期　'+ranges.join('、'):'';
  analysis.specs=new Map(list.flatMap(g=>g.keys).map(s=>[s.key,s]));
  const raw=session.role==='local'?distinct(list.flatMap(g=>g.raw)):[];
  setOptions($('raw'),['',...raw],oldRaw,v=>v||'全部已归一原名');
  $('raw').parentElement.hidden=session.role!=='local';
  renderMetricPicker();
  setKeys(initialize&&oldKeys.length===0?[...analysis.specs.keys()].slice(0,1):oldKeys);
  if(oldRaw&&!raw.includes(oldRaw))selectionNotice([$('selectionNotice').textContent,'原始模型选择已失效，已切换为全部获准原名。'].filter(Boolean).join(' '));
  $('model').title=$('model').value;
  presetDates();
}
function applyDefaultMetrics(){
  const index=analysis.templates.findIndex(t=>t.owner==='preset'&&t.name==='综合运营观察'&&!t.deleted&&t.value.keys.every(k=>analysis.specs.has(k)));
  if(index>=0){$('templates').value=String(index);setKeys(analysis.templates[index].value.keys,{warn:false});}
}
async function refreshTemplates(){
  const selected=analysis.templates[$('templates').value];
  analysis.templates=await api('analysis-templates'+(memberControls?'?includeDeleted=1':''));
  $('templates').innerHTML=opt('','选择模板')+analysis.templates.map((r,i)=>r.deleted?'':opt(i,r.name)).join('');
  if(selected){const i=analysis.templates.findIndex(r=>!r.deleted&&r.name===selected.name&&r.owner===selected.owner);if(i>=0)$('templates').value=String(i);}
  memberTemplateState?.();
}
function applyTemplate(){
  const index=$('templates').value;if(index==='')return;
  const t=analysis.templates[index];if(!t||t.deleted)return;
  setKeys(t.value.keys);
  if(t.value.layout){Object.assign(layout,t.value.layout);syncLayout();renderResults();}
  draftChanged();
}
function formQuery(){return {source:$('source').value,model:$('model').value,raw:$('raw').value,keys:selectedKeys(),start:$('start').value,end:$('end').value,calendar:$('calendar').value,
  customB:$('customB').value==='1',...($('customB').value==='1'?{bStart:$('bStart').value,bEnd:$('bEnd').value}:{})};}
function updateDraftStatus(){
  const e=analysis.executed;
  const dirty=!!e&&(JSON.stringify(formQuery())!==JSON.stringify(e.query));
  const stale=!!e&&(!!e.stale||e.snapshot!==analysis.catalog?.snapshot);
  $('draftStatus').textContent=stale?'已有新版本，当前结果仍使用上次分析的数据。重新分析可查看新版本。':dirty?'条件已修改，以下为上次分析结果。':'';
}
function draftChanged(){updateDraftStatus();if(analysis.request)cancelQuery().catch(error=>notice(error.message));else ++analysis.serial;}
function closePicker(){const n=$('metricPicker');if(n.open)n.open=false;}
function syncB(){
  const custom=$('customB').value==='1';$('bDates').hidden=!custom;
  if(custom&&(!$('bStart').value||!$('bEnd').value)&&$('start').value&&$('end').value){
    const length=Math.round((Date.parse($('end').value)-Date.parse($('start').value))/86400000)+1;
    if(length>0){$('bEnd').value=addDays($('start').value,-1);$('bStart').value=addDays($('start').value,-length);}
  }
}
function resetConditions(){
  closePicker();
  $('source').selectedIndex=0;$('model').replaceChildren();$('raw').value='';
  $('range').value='14';$('calendar').value='cn_workday';$('customB').value='0';
  $('bStart').value='';$('bEnd').value='';$('metricSearch').value='';$('metricGroup').value='';$('templates').value='';
  analysis.keys=[];setupGroups(true,true);applyDefaultMetrics();syncB();draftChanged();memberTemplateState?.();
}
async function cancelQuery(){
  ++analysis.serial;const req=analysis.request;analysis.request=null;$('cancel').disabled=true;$('cancel').hidden=true;
  if(req){req.controller.abort();await api('query',{cancel:req.id});}
}
async function executeQuery(){
  closePicker();
  const query=formQuery(),catalog=analysis.catalog;
  const pending=cancelQuery(),seq=analysis.serial;
  await pending;if(seq!==analysis.serial)return;
  if(!catalog?.snapshot||!query.model||!query.keys.length){notice('请选择可用模型和至少一项指标。');return;}
  if(!query.start||!query.end||query.start>query.end||(query.customB&&(!query.bStart||!query.bEnd||query.bStart>query.bEnd))){notice('请核对 A/B 期起止日期。');return;}
  const bytes=crypto.getRandomValues(new Uint8Array(16)),id=Array.from(bytes,n=>n.toString(16).padStart(2,'0')).join(''),controller=new AbortController();
  analysis.request={id,controller};$('cancel').disabled=false;$('cancel').hidden=false;notice('正在计算…');
  try{
    const r=await api('query',{snapshot:catalog.snapshot,query,requestId:id},controller.signal);if(seq!==analysis.serial)return;
    $('dialog').close();$('detail').replaceChildren();analysis.executed={...r,query};analysis.page=0;
    $('detailMetric').innerHTML=opt('','全部指标')+r.result.map(s=>opt(s.spec.key,metricName(s.spec))).join('');
    const statuses=distinct(r.result.flatMap(s=>[...s.a.points,...s.b.points].map(p=>p.status)));
    setOptions($('detailStatus'),['',...statuses],'',status=>status||'全部状态');
    notice(r.stale?'已发布新版本，可重新分析。':'');renderResults();
  }finally{if(seq===analysis.serial){analysis.request=null;$('cancel').disabled=true;$('cancel').hidden=true;}}
}
function syncLayout(){$('columns').value=layout.cols;$('zoom').value=layout.zoom;$('hide').checked=layout.hideAxisGaps;}
function detailRows(filtered=true){
  const e=analysis.executed;if(!e)return [];
  const sides=filtered&&analysis.period==='both'?['a','b']:[filtered?analysis.period:'a'];
  const key=filtered&&$('detailMetric').value,status=filtered&&$('detailStatus').value,q=filtered&&analysis.filter.trim().toLowerCase();
  const rows=e.result.filter(s=>!key||s.spec.key===key).flatMap(s=>sides.flatMap(side=>s[side].points.map(p=>({
    spec:s.spec,key:s.spec.key,side,name:s.spec.name,window:s.spec.window,date:p.date,status:p.status,value:p.value,unit:s.spec.unit
  }))));
  return rows.filter(r=>(!status||r.status===status)&&(!q||[r.name,r.window,r.date,r.status].join(' ').toLowerCase().includes(q))).sort((a,b)=>a.date.localeCompare(b.date));
}
function periodSpan({points},separator=' 至 '){
  return [points[0]?.date,points.at(-1)?.date].filter(Boolean).join(separator)||'—';
}
function executedPeriods(item){
  return 'A 期 '+periodSpan(item.a)+'　 B 期 '+periodSpan(item.b);
}
function comparisonNote(s){
  return s.comparison.reasons.join('、')||(s.comparison.zeroBase?'B 期为零，变化率不可算':'可比');
}
async function showLineage(key,date,period){
  const e=analysis.executed;if(!e)return;
  const item=e.result.find(s=>s.spec.key===key),point=item?.[period].points.find(p=>p.date===date);
  if(!point)return;
  const same=e.result.filter(s=>s[period].points.some(p=>p.date===date));
  detail(date+' · 来源明细','<label>同日指标 <select id="lineMetric">'+same.map(s=>opt(s.spec.key,metricName(s.spec))).join('')+'</select></label>'+
    '<p>'+esc([sourceNames[e.query.source],e.query.model,period.toUpperCase()+' 期',metricName(item.spec),point.status,metricFmt(point.value)+' '+item.spec.unit].join(' · '))+'</p><p>快照 '+esc(e.snapshot)+'</p><div id="lineEvidence">正在读取来源…</div>');
  $('lineMetric').value=key;on('lineMetric',()=>showLineage($('lineMetric').value,date,period),'change');
  const evidence=$('lineEvidence');
  try{
    const r=await api('lineage',{snapshot:e.snapshot,query:e.query,point:{key,date,period}});
    if(e!==analysis.executed||!evidence.isConnected)return;
    const rows=r.result,headers=distinct(rows.flatMap(v=>Object.keys(v)));
    evidence.innerHTML=rows.length?table(headers,rows.map(v=>headers.map(h=>esc(v[h])))):'<p>无可用来源记录</p>';
  }catch(error){
    evidence.textContent=error.status===403?'当前账号没有来源明细权限。':error.message;
  }
}
function showExecutedConditions(){
  const e=analysis.executed;
  if(!e)return;
  const q=e.query;
  const rows=[
    ['分析来源',sourceNames[q.source]||q.source],['分析模型',q.model],
    ...(q.raw?[['原始模型',q.raw]]:[]),
    ['分析周期',executedPeriods(e.result[0])],
    ['对比方式',q.customB?'自定义 B 期':'上一等长周期'],
    ['统计日历',calendarName(q.calendar)],['分析使用的数据版本',e.snapshot]
  ];
  const metrics=e.result.map(({spec})=>'<li>'+esc(metricName(spec))+'<small>'+esc(spec.key)+'</small></li>').join('');
  detail('本次分析条件','<dl class="ops-executed-facts">'+
    rows.map(([name,value])=>'<dt>'+name+'</dt><dd>'+esc(value)+'</dd>').join('')+
    '<dt>分析指标</dt><dd><ol>'+metrics+'</ol></dd></dl>');
}
function renderResultHeader(e){
  const tab=analysis.tab;
  for(const t of document.querySelectorAll('[data-tab]')){
    t.disabled=!e;
    t.setAttribute('aria-pressed',String(t.dataset.tab===tab));
  }
  $('trendTools').hidden=!e||tab!=='trend';
  $('detailTools').hidden=!e||tab!=='detail';
  $('compareCount').hidden=!e||tab!=='compare';
  $('resultActions').hidden=!e;
  $('emptyHint').hidden=!!e;
  $('results').hidden=!e;
  $('resultPanel').classList.toggle('ops-empty',!e);
  updateDraftStatus();
  if(!e){
    $('executed').textContent='尚未执行分析';
    $('compareCount').textContent='';
    return;
  }
  if($('csv'))$('csv').textContent=tab==='compare'?'对比 CSV':'明细 CSV';
  if(tab==='compare'){
    const count=e.result.filter(s=>Number.isFinite(s.comparison.delta)).length;
    $('compareCount').textContent='可计算差额 '+count+' / '+e.result.length+' 项';
  }
  const totals=e.result.reduce(([used,expected],s)=>[used+s.a.summary.observed,expected+s.a.summary.expected],[0,0]);
  const {a,b}=e.result[0];
  $('executed').innerHTML='<span id="comparisonPeriods"><span><b>A 期</b>'+esc(periodSpan(a,'～'))+'</span>'+
    '<span><b>B 期</b>'+esc(periodSpan(b,'～'))+'</span></span>'+
    '<span>'+esc(calendarName(e.query.calendar))+'</span><span>'+e.result.length+' 项指标</span>'+
    '<span><b>A 期有效点</b> '+totals.join('/')+'</span>';
}
function renderResults(){
  const e=analysis.executed,host=$('results');
  renderResultHeader(e);
  if(!e){host.replaceChildren();return;}
  if(analysis.tab==='trend'){host.innerHTML='<div class="charts" style="--cols:'+layout.cols+'">'+e.result.map((item,i)=>chartCard(item,i)).join('')+'</div>';linkCharts(host,e.result);}
  else if(analysis.tab==='compare'){
    host.innerHTML=
      table(['指标','窗口','单位','A 期','B 期','差值','差值单位','变化率','覆盖 A / B','说明'],e.result.map(s=>[s.spec.name,s.spec.window,s.spec.unit,fmt(s.a.summary.value),fmt(s.b.summary.value),fmt(s.comparison.delta),s.comparison.deltaUnit,s.comparison.rate==null?'—':fmt(s.comparison.rate)+'%',s.a.summary.observed+'/'+s.a.summary.expected+' · '+s.b.summary.observed+'/'+s.b.summary.expected,comparisonNote(s)].map(esc)));
  }
  else {
    const rows=detailRows(),last=Math.max(0,Math.ceil(rows.length/40)-1);analysis.page=Math.min(last,analysis.page);const start=analysis.page*40;
    host.innerHTML=table(['日期','周期','指标','窗口','数值','单位','状态','来源'],rows.slice(start,start+40).map((r,i)=>[r.date,r.side.toUpperCase(),r.name,r.window,fmt(r.value),r.unit,r.status].map(esc).concat('<button data-row="'+i+'">查看</button>')))+'<div class="tools">'+btn('prev','上一页')+'<span>'+String(analysis.page+1)+' / '+(last+1)+'　共 '+rows.length+' 条</span>'+btn('next','下一页')+'</div>';
    $('prev').disabled=!analysis.page;$('next').disabled=analysis.page>=last;on('prev',()=>{analysis.page--;renderResults();});on('next',()=>{analysis.page++;renderResults();});
    for(const b of host.querySelectorAll('[data-row]'))b.onclick=()=>{const r=rows[start+Number(b.dataset.row)];showLineage(r.key,r.date,r.side).catch(error=>notice(error.message));};
  }
}
function filterForm(){
  const field=(label,id,inner,cls='')=>'<label class="'+cls+'">'+label+'<select id="'+id+'">'+inner+'</select></label>';
  const date=(label,id)=>'<input type="date" aria-label="'+label+'" id="'+id+'">';
  const dates=(p)=>'<div class="ops-date-pair">'+date(p+' 期开始',p==='A'?'start':'bStart')+'<span>至</span>'+date(p+' 期结束',p==='A'?'end':'bEnd')+'</div>';
  return `<section class="panel ops-analysis-condition">
    <div class="panelhead">
      <div class="ops-condition-title"><h2>分析条件</h2><small id="sourceDates" class="muted"></small></div>
      <div class="ops-template-row">
        <div class="ops-template-choice">${field('分析模板','templates',opt('','选择模板'))}${btn('applyTemplate','套用模板')}</div>
        <span id="memberTemplate"></span>${btn('resetAnalysis','重置')}
      </div>
    </div>
    <div class="panelbody">
      <div class="ops-analysis-fields">
        ${field('分析来源','source','')}
        ${field('分析模型','model','','ops-model-field')}
        <div class="ops-period-field">
          <div class="ops-period-title">
            <span class="ops-field-label">分析周期 · A 期</span>
            <div class="ops-quick" role="group" aria-label="最近天数">
              <span class="muted">最近</span>
              ${[7,14,30,90].map(n=>'<button type="button" data-recent="'+n+'" aria-pressed="false">'+n+' 天</button>').join('')}
              <select id="range" aria-label="快捷周期" hidden>
                ${[7,14,30,90].map(n=>'<option value="'+n+'" '+(n===14?'selected':'')+'>'+n+'</option>').join('')}
                ${opt('custom','自定义')}
              </select>
            </div>
          </div>
          ${dates('A')}
        </div>
        ${field('统计日历','calendar',opt('cn_workday','中国工作日历')+opt('natural','自然日'),'ops-calendar-field')}
        ${field('对比周期 · B 期','customB',opt('0','上一等长周期')+opt('1','自定义 B 期'),'ops-compare-field')}
        ${field('原始模型','raw','','ops-raw-field')}
        <div id="bDates" hidden><span class="ops-field-label">自定义 B 期</span>${dates('B')}</div>
      </div>`+
    '<div class="ops-metric-row"><b class="ops-field-label">分析指标</b><details id="metricPicker" class="ops-picker"><summary>＋ 选择指标 <b id="selectedCount">0</b></summary>'+
      '<div class="ops-picker-panel"><div class="ops-picker-search">'+
        '<label>搜索指标<input id="metricSearch" type="search" placeholder="名称、窗口、单位"></label>'+field('指标分类','metricGroup',opt('','全部分类'))+'</div>'+
        '<div id="metrics" class="metrics ops-metric-options"></div><p id="metricEmpty" class="muted" hidden>当前筛选无指标</p>'+
        '<div class="row">'+btn('clearMetrics','清空选择')+'<span class="spacer"></span>'+btn('finishMetrics','完成选择',true)+'</div></div></details>'+
      '<div id="metricChips" class="ops-chips"></div><div class="row ops-run-actions">'+btn('cancel','取消计算')+btn('execute','开始分析',true)+'</div></div>'+
      '<p id="selectionNotice" class="ops-analysis-warning" role="status"></p></div></section>';
}
function hideUnverifiedResult(executed,error) {
  if(!executed||analysis.executed!==executed)return;
  analysis.executed=null;
  $('dialog').close();
  $('detail').replaceChildren();
  renderResults();
  notice([401,403].includes(error.status)?'当前账号不再有权查看此结果，已收起。请核对授权范围。':
    '暂时无法核实访问权限，已收起结果。请检查连接后重新分析。');
}
async function loadCatalog(){
  const incoming=await api('catalog'),previous=analysis.catalog,oldSource=$('source').value;
  analysis.catalog=incoming;
  if(previous&&(previous.snapshot!==incoming.snapshot||previous.aclRevision!==incoming.aclRevision)&&analysis.request)await cancelQuery().catch(error=>notice(error.message));
  setOptions($('source'),distinct(groups().map(g=>g.source)),oldSource,v=>sourceNames[v]||v);
  const first=!analysis.initialized;
  setupGroups(true,first);if(analysis.specs.size)analysis.initialized=true;
  if(oldSource&&oldSource!==$('source').value)selectionNotice([$('selectionNotice').textContent,'原数据来源不可用，请核对当前分析条件。'].filter(Boolean).join(' '));
  memberDownloads?.(incoming.canExport);syncB();
  // Re-check a retained result when access changed during the catalog read.
  if(previous&&previous.aclRevision!==incoming.aclRevision&&analysis.executed){
    const e=analysis.executed;
    try{await api('visibility',{snapshot:e.snapshot,query:e.query});}catch(error){hideUnverifiedResult(e,error);}
  }
  await refreshTemplates();if(first)applyDefaultMetrics();
  $('meta').textContent=incoming.snapshot?'当前数据版本 '+incoming.snapshot+' · 更新序号 '+incoming.revision:'当前账号没有可用的已发布数据。';
  // Re-render permissions and per-card download controls after each catalog revision.
  $('dialog').close();$('detail').replaceChildren();renderResults();
}
let polling=false;
async function poll(){
  if(polling||document.hidden)return;polling=true;const e=analysis.executed;
  try{
    if(e){try{const r=await api('visibility',{snapshot:e.snapshot,query:e.query});if(e===analysis.executed&&r.stale){e.stale=true;updateDraftStatus();notice('当前结果仍使用上次分析的数据。重新分析可查看新版本。');}}
      catch(error){hideUnverifiedResult(e,error);}}
    const current=await api('snapshot');if(current.snapshot!==analysis.catalog?.snapshot||current.aclRevision!==analysis.catalog?.aclRevision){await loadCatalog();if(!e||analysis.executed===e)notice('可查询范围已更新，请核对分析条件。');}
  }finally{polling=false;}
}
function analysisNavigation(){
  const navGroups=LAB_NAVIGATION.ordinary.map(([group,items])=>[group,items.filter(([id])=>session.role!=='guest'||id!=='design').map(([id,label,icon])=>[label,labUrl+'?view='+id,icon])]);
  nav([...navGroups,...LAB_NAVIGATION.opsNormal.map(([group,items])=>[group,items.map(([url,label,icon])=>[label,url,icon])])],'指标分析工作台');
}
function resultsPanel(){
  const tabs=[['trend','趋势图'],['compare','周期对比'],['detail','数据明细']];
  return `<section class="panel" id="resultPanel">
    <div class="panelhead">
      <h2>分析结果</h2>
      <div class="tabs seg" role="group" aria-label="分析视图">
        ${tabs.map(([k,n])=>'<button type="button" data-tab="'+k+'" aria-controls="results">'+n+'</button>').join('')}
      </div>
      <div class="tools" id="trendTools" hidden>
        <label class="ops-column-choice">布局 <select id="columns">${opt(2,'双列')}${opt(1,'单列')}</select></label>
        <span class="ops-column-note muted">当前宽度仅支持单列</span>
        <label>视图 <select id="zoom">${opt(0,'完整期间')}${opt(7,'末 7 个横轴位置')}${opt(14,'末 14 个横轴位置')}</select></label>
        <label><input id="hide" type="checkbox">隐藏非统计日和指标缺失日（不改变周期统计）</label>
      </div>
      <span id="compareCount" class="muted" hidden></span>
      <div id="detailTools" class="tools" hidden>
        <label>明细期间<select id="period">${opt('both','A 和 B 期')}${opt('a','A 期')}${opt('b','B 期')}</select></label>
        <label>明细指标<select id="detailMetric"></select></label>
        <label>数据状态<select id="detailStatus"></select></label>
        <input id="filterRows" type="search" placeholder="筛选明细" aria-label="筛选明细">
      </div>
    </div>
    <div class="panelbody">
      <div class="ops-execution">
        <div id="executed" class="muted"></div>
        <span id="emptyHint" class="muted">确认上方条件后，点击「开始分析」查看结果。</span>
        <div class="ops-result-actions" id="resultActions" hidden><span id="memberOutput"></span>${btn('showConditions','查看分析条件 ›')}</div>
      </div>
      <p id="draftStatus" class="ops-analysis-warning" role="status"></p>
      <div id="results"></div>
    </div>
  </section>`;
}
async function startAnalysis(){
  analysisNavigation();
  $('work').innerHTML=filterForm()+resultsPanel();
  on('showConditions',showExecutedConditions);
  $('cancel').disabled=true;$('cancel').hidden=true;$('execute').disabled=true;syncLayout();
  on('source',()=>{setupGroups();draftChanged();},'change');on('model',()=>{setupGroups(false);draftChanged();},'change');
  on('raw',draftChanged,'change');on('calendar',draftChanged,'change');
  on('metricSearch',filterMetrics,'input');on('metricGroup',filterMetrics,'change');
  on('range',()=>{presetDates();draftChanged();},'change');
  for(const b of document.querySelectorAll('[data-recent]'))b.onclick=()=>{$('range').value=b.dataset.recent;presetDates();draftChanged();};
  for(const id of ['start','end'])on(id,()=>{$('range').value='custom';syncQuick();draftChanged();},'change');
  for(const id of ['bStart','bEnd'])on(id,draftChanged,'change');
  on('customB',()=>{syncB();draftChanged();},'change');
  on('metrics',e=>{
    if(!e.target.matches('input[type=checkbox]'))return;
    const key=e.target.value;setKeys(e.target.checked?[...analysis.keys,key]:analysis.keys.filter(k=>k!==key));draftChanged();
  },'change');
  on('metricChips',e=>{const b=e.target.closest('[data-remove-metric]');if(!b)return;setKeys(analysis.keys.filter((k,i)=>i!==Number(b.dataset.removeMetric)));draftChanged();});
  on('clearMetrics',()=>{setKeys([]);draftChanged();});
  on('finishMetrics',()=>{closePicker();$('metricPicker').querySelector('summary').focus();});
  document.addEventListener('click',e=>{if($('metricPicker').open&&!$('metricPicker').contains(e.target))closePicker();});
  document.addEventListener('keydown',e=>{if(e.key==='Escape'&&$('metricPicker').open){e.preventDefault();closePicker();$('metricPicker').querySelector('summary').focus();}});
  on('execute',executeQuery);on('cancel',async()=>{await cancelQuery();notice('已取消计算。');});
  on('templates',()=>memberTemplateState?.(),'change');on('applyTemplate',applyTemplate);on('resetAnalysis',resetConditions);
  for(const n of document.querySelectorAll('[data-tab]'))n.onclick=()=>{analysis.tab=n.dataset.tab;renderResults();};
  for(const id of ['columns','zoom','hide'])on(id,()=>{layout.cols=+$('columns').value;layout.zoom=+$('zoom').value;layout.hideAxisGaps=$('hide').checked;renderResults();},'change');
  on('filterRows',()=>{analysis.filter=$('filterRows').value;analysis.page=0;renderResults();},'input');for(const id of ['period','detailMetric','detailStatus'])on(id,()=>{analysis.period=$('period').value;analysis.page=0;renderResults();},'change');
  memberControls?.();renderResults();await loadCatalog();setInterval(()=>poll().catch(error=>notice(error.message)),10000);
  window.addEventListener('focus',()=>poll().catch(error=>notice(error.message)));
}
