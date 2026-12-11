const analysis={catalog:null,templates:[],executed:null,serial:0,request:null,tab:'trend',page:0,filter:'',period:'a'};
let memberControls=null,memberDownloads=null;
const groups=()=>analysis.catalog?.items||[];
const activeGroups=()=>groups().filter(g=>g.source===$('source').value&&g.model===$('model').value);
const distinct=list=>[...new Set(list)];
function selectedKeys(){return [...document.querySelectorAll('#metrics input:checked')].map(n=>n.value);}
function presetDates(){
  if($('range').value==='custom')return;
  const ranges=activeGroups(),end=ranges.map(g=>g.to).sort().at(-1);if(!end)return;
  const n=+$('range').value;$('end').value=end;$('start').value=addDays(end,1-n);
}
function setupGroups(changeModel=true){
  if(changeModel){const models=distinct(groups().filter(g=>g.source===$('source').value).map(g=>g.model));$('model').innerHTML=models.map(m=>opt(m)).join('');}
  const list=activeGroups(),specs=new Map(list.flatMap(g=>g.keys).map(s=>[s.key,s]));
  $('raw').innerHTML=opt('','全部已归一原名')+distinct(list.flatMap(g=>g.raw)).map(m=>opt(m)).join('');
  $('metrics').innerHTML=[...specs.values()].map((s,i)=>'<label><input type="checkbox" value="'+esc(s.key)+'" '+(i===0?'checked':'')+'> '+esc([s.name,s.window,s.unit].filter(Boolean).join(' · '))+'</label>').join('');
  presetDates();filterMetrics();
}
function filterMetrics(){const q=$('metricSearch').value.trim().toLowerCase();for(const l of $('metrics').children)l.hidden=!l.textContent.toLowerCase().includes(q);}
async function refreshTemplates(){
  analysis.templates=await api('analysis-templates'+(memberControls?'?includeDeleted=1':''));
  $('templates').innerHTML=opt('','选择模板')+analysis.templates.map((r,i)=>r.deleted?'':opt(i,r.name)).join('');
}
function applyTemplate(){const index=$('templates').value;if(index==='')return;
  const v=analysis.templates[index].value,available=new Set([...$('metrics').querySelectorAll('input')].map(n=>n.value));
  for(const n of $('metrics').querySelectorAll('input'))n.checked=v.keys.includes(n.value);
  if(v.layout){Object.assign(layout,v.layout);syncLayout();renderResults();}
  if(v.keys.some(k=>!available.has(k)))notice('部分模板指标在当前模型或授权范围内不可用。');
}
function formQuery(){return {source:$('source').value,model:$('model').value,raw:$('raw').value,keys:selectedKeys(),start:$('start').value,end:$('end').value,calendar:$('calendar').value,
  customB:$('customB').checked,...($('customB').checked?{bStart:$('bStart').value,bEnd:$('bEnd').value}:{})};}
async function cancelQuery(){
  ++analysis.serial;const req=analysis.request;analysis.request=null;
  if(req){req.controller.abort();$('cancel').disabled=true;await api('query',{cancel:req.id});}
}
async function executeQuery(){
  await cancelQuery();const seq=++analysis.serial,query=formQuery(),catalog=analysis.catalog;
  if(!catalog.snapshot||!query.keys.length){notice('请选择已授权模型及至少一个指标。');return;}
  const bytes=crypto.getRandomValues(new Uint8Array(16)),id=Array.from(bytes,n=>n.toString(16).padStart(2,'0')).join(''),controller=new AbortController();
  analysis.request={id,controller};$('cancel').disabled=false;notice('正在计算…');
  try{const r=await api('query',{snapshot:catalog.snapshot,query,requestId:id},controller.signal);if(seq!==analysis.serial)return;
    $('dialog').close();$('detail').replaceChildren();analysis.executed={...r,query};analysis.page=0;notice(r.stale?'已发布新版本，可重新分析。':'');renderResults();
  }finally{if(seq===analysis.serial){analysis.request=null;$('cancel').disabled=true;}}
}
function syncLayout(){$('columns').value=layout.cols;$('zoom').value=layout.zoom;$('hide').checked=layout.hideAxisGaps;}
function detailRows(){
  const e=analysis.executed;if(!e)return [];
  const side=analysis.period,rows=e.result.flatMap(s=>s[side].points.map(p=>({key:s.spec.key,name:s.spec.name,window:s.spec.window,date:p.date,status:p.status,value:p.value,unit:s.spec.unit})));
  const q=analysis.filter.trim().toLowerCase();
  return rows.filter(r=>!q||[r.name,r.window,r.date,r.status].join(' ').toLowerCase().includes(q)).sort((a,b)=>a.date.localeCompare(b.date)||a.name.localeCompare(b.name));
}
async function showLineage(key,date,period){
  const e=analysis.executed;if(!e)return;
  const r=await api('lineage',{snapshot:e.snapshot,query:e.query,point:{key,date,period}});
  if(analysis.executed!==e)return;
  const same=e.result.filter(s=>s[period].points.some(p=>p.date===date));
  const rows=r.result,headers=distinct(rows.flatMap(v=>Object.keys(v)));
  detail(date+' · 来源明细','<label>同日指标 <select id="lineMetric">'+same.map(s=>opt(s.spec.key,s.spec.name+' '+(s.spec.window||''))).join('')+'</select></label>'+
    (rows.length?table(headers,rows.map(v=>headers.map(h=>esc(v[h])))):'<p>无可用来源记录</p>'));$('lineMetric').value=key;on('lineMetric',()=>showLineage($('lineMetric').value,date,period),'change');
}
function renderResults(){
  const e=analysis.executed,host=$('results');$('executed').textContent=e?'已执行　'+sourceNames[e.query.source]+' · '+e.query.model+'　'+e.query.start+' 至 '+e.query.end+'　快照 '+e.snapshot:'尚未执行分析';
  for(const t of document.querySelectorAll('[data-tab]'))t.setAttribute('aria-selected',String(t.dataset.tab===analysis.tab));
  if($('csv'))$('csv').textContent=analysis.tab==='compare'?'周期对比 CSV':'明细 CSV';
  if(!e){host.innerHTML='<div class="empty"><h3>尚未执行分析</h3><p>选择模型、指标和期间后开始分析。</p></div>';return;}
  if(analysis.tab==='trend'){host.innerHTML='<div class="charts" style="--cols:'+layout.cols+'">'+e.result.map(chartCard).join('')+'</div>';linkCharts(host,e.result);}
  else if(analysis.tab==='compare'){host.innerHTML=table(['指标','窗口','A 期','B 期','差值','变化率','覆盖 A / B','说明'],e.result.map(s=>[s.spec.name,s.spec.window,fmt(s.a.summary.value),fmt(s.b.summary.value),fmt(s.comparison.delta)+' '+(s.comparison.deltaUnit||''),s.comparison.rate==null?'—':fmt(s.comparison.rate)+'%',s.a.summary.observed+'/'+s.a.summary.expected+' · '+s.b.summary.observed+'/'+s.b.summary.expected,(s.comparison.reasons||[]).join('、')].map(esc)));}
  else {
    const rows=detailRows(),last=Math.max(0,Math.ceil(rows.length/40)-1);analysis.page=Math.min(last,analysis.page);const start=analysis.page*40;
    host.innerHTML=table(['日期','指标','窗口','数值','单位','状态','来源'],rows.slice(start,start+40).map((r,i)=>[r.date,r.name,r.window,fmt(r.value),r.unit,r.status].map(esc).concat('<button data-row="'+i+'">查看</button>')))+'<div class="tools">'+btn('prev','上一页')+'<span>'+String(analysis.page+1)+' / '+(last+1)+'　共 '+rows.length+' 条</span>'+btn('next','下一页')+'</div>';
    $('prev').disabled=!analysis.page;$('next').disabled=analysis.page>=last;on('prev',()=>{analysis.page--;renderResults();});on('next',()=>{analysis.page++;renderResults();});
    for(const b of host.querySelectorAll('[data-row]'))b.onclick=()=>{const r=rows[start+Number(b.dataset.row)];showLineage(r.key,r.date,analysis.period).catch(error=>notice(error.message));};
  }
}
function filterForm(){
  const field=(label,id,inner)=>'<label>'+label+'<select id="'+id+'">'+inner+'</select></label>';
  const date=(label,id)=>'<label>'+label+'<input type="date" id="'+id+'"></label>';
  return '<section class="panel"><div class="panelhead"><h2>分析条件</h2></div><div class="panelbody"><div class="fields">'+field('事实源','source','')+field('登记模型','model','')+field('原始模型','raw','')+field('分析模板','templates','')+'</div><div class="tools"><label>搜索指标 <input id="metricSearch" type="search"></label></div><div class="metrics" id="metrics"></div><div class="fields">'+field('分析期间','range',[7,14,30,90].map(n=>opt(n,'最近 '+n+' 天')).join('')+opt('custom','自定义'))+date('A 期开始','start')+date('A 期结束','end')+field('统计日历','calendar',opt('natural','自然日')+opt('cn_workday','中国工作日'))+'</div><div class="tools"><label><input type="checkbox" id="customB"> 自定义 B 期</label><span id="bDates" hidden>'+date('B 开始','bStart')+date('B 结束','bEnd')+'</span></div><div class="tools">'+btn('execute','开始分析',true)+btn('cancel','取消计算')+'<span id="memberTemplate"></span></div></div></section>';
}
async function loadCatalog(){
  analysis.catalog=await api('catalog');$('source').innerHTML=distinct(groups().map(g=>g.source)).map(k=>opt(k,sourceNames[k])).join('');
  memberDownloads?.(analysis.catalog.canExport);setupGroups();$('raw').parentElement.hidden=session.role!=='local';await refreshTemplates();$('meta').textContent=analysis.catalog.snapshot?'活动快照 '+analysis.catalog.snapshot+' · 修订 '+analysis.catalog.revision:'当前账号没有可用的已发布数据。';
}
let polling=false;
async function poll(){
  if(polling||document.hidden)return;polling=true;const e=analysis.executed;
  try{
    if(e){try{const r=await api('visibility',{snapshot:e.snapshot,query:e.query});if(e===analysis.executed&&r.stale)notice('已有新快照，当前结果仍使用已执行版本。请刷新目录后重新分析。');}
      catch(error){if(e===analysis.executed){analysis.executed=null;$('dialog').close();$('detail').replaceChildren();renderResults();notice('无法确认当前结果的授权，请重新查询。');}}}
    const current=await api('snapshot');if(current.snapshot!==analysis.catalog?.snapshot||current.aclRevision!==analysis.catalog?.aclRevision){await loadCatalog();notice('目录已更新，请核对条件后执行分析。');}
  }finally{polling=false;}
}
function analysisNavigation(){
  const navGroups=LAB_NAVIGATION.ordinary.map(([group,items])=>[group,items.filter(([id])=>session.role!=='guest'||id!=='design').map(([id,label,icon])=>[label,labUrl+'?view='+id,icon])]);
  nav([...navGroups,...LAB_NAVIGATION.opsNormal.map(([group,items])=>[group,items.map(([url,label,icon])=>[label,url,icon])])],'指标分析工作台');
}
async function startAnalysis(){
  analysisNavigation();
  $('work').innerHTML=filterForm()+'<section class="panel"><div class="panelhead"><h2>分析结果</h2></div><div class="panelbody"><div id="executed" class="muted"></div><div class="tabs seg">'+[['trend','趋势图'],['compare','周期对比'],['detail','数据明细']].map(([k,n])=>'<button data-tab="'+k+'">'+n+'</button>').join('')+'</div><div class="tools"><label>布局 <select id="columns">'+opt(2,'双列')+opt(1,'单列')+'</select></label><label>视图 <select id="zoom">'+opt(0,'完整期间')+opt(7,'最近 7 个日期')+opt(14,'最近 14 个日期')+'</select></label><label><input id="hide" type="checkbox">隐藏非统计日及指标缺失</label><span id="memberOutput"></span></div><div id="detailTools" hidden><select aria-label="明细期间" id="period">'+opt('a','A 期')+opt('b','B 期')+'</select> <input id="filterRows" type="search" placeholder="筛选明细" aria-label="筛选明细"></div><div id="results"></div></div></section>';
  $('cancel').disabled=true;syncLayout();
  on('source',()=>setupGroups(),'change');on('model',()=>setupGroups(false),'change');on('metricSearch',filterMetrics,'input');on('range',presetDates,'change');
  for(const id of ['start','end'])on(id,()=>{$('range').value='custom';},'change');
  on('customB',()=>{$('bDates').hidden=!$('customB').checked;},'change');on('execute',executeQuery);on('cancel',async()=>{await cancelQuery();notice('已取消计算。');});on('templates',applyTemplate,'change');
  for(const n of document.querySelectorAll('[data-tab]'))n.onclick=()=>{analysis.tab=n.dataset.tab;$('detailTools').hidden=analysis.tab!=='detail';renderResults();};
  for(const id of ['columns','zoom','hide'])on(id,()=>{layout.cols=+$('columns').value;layout.zoom=+$('zoom').value;layout.hideAxisGaps=$('hide').checked;renderResults();},'change');
  on('filterRows',()=>{analysis.filter=$('filterRows').value;analysis.page=0;renderResults();},'input');on('period',()=>{analysis.period=$('period').value;analysis.page=0;renderResults();},'change');
  memberControls?.();renderResults();await loadCatalog();setInterval(()=>poll().catch(error=>notice(error.message)),10000);
  window.addEventListener('focus',()=>poll().catch(error=>notice(error.message)));
}
