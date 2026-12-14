const astate={view:'report',stage:0,tab:0,status:null,active:null,candidate:null,files:{},config:{},templates:[],report:null,pages:[],page:0,dirty:false,reportDirty:false,reportName:'',draft:null,source:'daily'};
const aapi=(route,data)=>api('admin/'+route,data);
const steps=['报告配置','模板与布局','计算与检查','预览与确认','导出与归档'];
const configTabs=['运行数据','MA 配置','手工数据','模型归一','指标完整性'];
const configFields=[['calendar','calendarPolicy'],['maSource','maRows'],['manual'],['aliases'],['reviews']];
const fileLabels={daily:'日报源',master:'Data Master',mapping:'模型映射',dictionary:'指标字典'};
function head(){
  const report=astate.view==='report',title=report?'运营报告工作台':'运营配置管理';
  const labGroups=[...LAB_NAVIGATION.adminBase,...LAB_NAVIGATION.adminManaged].map(([group,items])=>[group,items.map(([key,label,icon])=>[label,'/admin.html?view='+key,icon])]);
  const opsGroups=LAB_NAVIGATION.opsAdmin.map(([group,items])=>[group,items.map(([url,label,icon])=>[label,'?'+url.split('?')[1],icon])]);
  nav([...labGroups,...opsGroups],title,labUrl,true);
  if(!astate.status)return;
  $('meta').textContent=astate.status.snapshot?'当前数据版本 '+astate.status.snapshot+'　更新序号 '+astate.status.revision:'尚未发布运营数据';
  for(const link of document.querySelectorAll('nav a[href^="?view"]'))link.onclick=e=>{e.preventDefault();selectView(new URL(link.href).searchParams.get('view'));};
}
function selectView(view,push=true){
  if(astate.view!==view&&(astate.reportDirty||astate.dirty))notice('有尚未保存的修改；草稿已在当前页保留。');
  astate.view=view==='config'?'config':'report';if(push)history.pushState(null,'','?view='+astate.view);paint();
}
function paint(){head();if(astate.view==='config')configView();else reportView();}
function newConfig(){
  astate.files=structuredClone(astate.active?.inputs.files||{});astate.config=structuredClone(astate.active?.inputs.config||{});
  astate.texts={};astate.basedOn=astate.status.snapshot;astate.candidate=null;astate.dirty=false;astate.base=astate.status.revision;
}
async function readActive(){astate.status=await aapi('status');astate.active=astate.status.snapshot?await aapi('inspect',{id:astate.status.snapshot}):null;}
async function historyList(type){const items=[];let offset=0;do{const r=await aapi('history',{type,offset});items.push(...r.items);offset=r.next;}while(offset!==null);return items;}
async function browseHistory(type){
  const rows=await historyList(type);detail(type==='reports'?'报告归档':'数据版本历史',table(['编号','状态','指纹','操作'],rows.map((r,i)=>[esc(r.id),esc(r.state||(r.confirmed?'已确认':'草稿')),esc(r.fingerprint),'<button data-history="'+i+'">打开</button>'])));
  if(type==='reports'){
    const files=await historyList('archives');
    if(files.length){
      $('detail').insertAdjacentHTML('beforeend','<h3>原工作区归档</h3>'+table(['原文件','SHA-256','操作'],files.map((f,i)=>[esc(f.name),esc(f.hash),'<button data-archive="'+i+'">下载原件</button>'])));
      for(const button of $('detail').querySelectorAll('[data-archive]'))button.onclick=async()=>{
        try{
          const f=files[+button.dataset.archive];
          const response=await fetch('/api/ops/admin/archives/read',{method:'POST',credentials:'same-origin',
            headers:{'Content-Type':'application/json','X-Ops-CSRF':session.csrf},body:JSON.stringify({capture:f.capture,index:f.index})});
          if(!response.ok)throw Error('读取历史原件失败');
          const url=URL.createObjectURL(await response.blob()),link=document.createElement('a');
          link.href=url;link.download=f.name;link.click();setTimeout(()=>URL.revokeObjectURL(url),60000);
        }catch(error){notice(error.message);}
      };
    }
  }
  for(const b of $('detail').querySelectorAll('[data-history]'))b.onclick=async()=>{try{const row=rows[+b.dataset.history];if(type==='reports'){await openReport(row.id);astate.stage=4;selectView('report');}
    else{if(astate.dirty&&!confirm('用选定快照替换当前配置草稿？'))return;const c=await aapi('inspect',{id:row.id});astate.texts={};astate.basedOn=c.id;astate.candidate=c;astate.files=structuredClone(c.inputs.files);astate.config=structuredClone(c.inputs.config);astate.base=c.baseRevision;astate.dirty=false;paint();}$('dialog').close();}catch(e){notice(e.message);}};
}
function accessSummary(preview){
  const roles={local:'本机普通端',lab:'公网 lab',guest:'游客 guest'};
  return Object.entries(roles).map(([role,label])=>{
    const counts=Object.entries(preview.models[role]);
    if(!counts.some(([,n])=>n>0))return label+' 将看不到任何数据';
    return label+' 可查 '+counts.map(([source,n])=>sourceNames[source]+' '+n+' 个模型').join('、');
  }).join('\n');
}
function configView(){
  const tab=astate.tab,c=astate.candidate,source=c||astate.active;
  $('work').innerHTML='<div class="tabs seg">'+configTabs.map((t,i)=>'<button data-config="'+i+'" aria-selected="'+(i===tab)+'">'+t+'</button>').join('')+'</div><section class="panel"><div class="panelhead"><h2>'+configTabs[tab]+'</h2></div><div class="panelbody"><div id="uploads" class="fields"></div><div id="govern"></div></div></section><section class="panel"><div class="panelhead"><h2>候选版本</h2></div><div class="panelbody"><p>'+esc(c?c.id+' · '+({DRAFT:'待校验',VALIDATED:'已校验，待发布',RETIRED:'历史版本',PUBLISHED:'当前使用'}[c.state]||c.state)+(astate.dirty?' · 草稿有未保存修改':''):'尚未保存待发布版本')+'</p><div class="tools">'+btn('make','保存待发布版本',true)+btn('validate','校验并查看差异')+btn('publish','发布已校验版本')+btn('undoVersion','重新启用所选历史版本')+btn('snapshots','数据版本历史')+btn('restartDraft','从最新版本新建')+'</div><div id="diff"></div></div></section>';
  for(const b of document.querySelectorAll('[data-config]'))b.onclick=()=>{astate.tab=+b.dataset.config;configView();};
  const kinds=tab===0?['daily','master']:tab===3?['mapping']:tab===4?['dictionary']:[];
  $('uploads').innerHTML=kinds.map(k=>'<label>'+fileLabels[k]+'<span class="muted">'+esc(astate.files[k]?.name||'尚未导入')+'</span><input type="file" accept=".xlsx" id="file-'+k+'"></label>').join('');
  for(const k of kinds)on('file-'+k,async e=>{const file=e.target.files[0];if(!file)return;const reply=await aapi('upload',file);astate.files[k]={hash:reply.hash,name:file.name};astate.dirty=true;astate.candidate=null;configView();notice('原文件已保存，尚未生效。请保存待发布版本并校验。');},'change');
  const subset=Object.fromEntries(configFields[tab].map(k=>[k,astate.config[k]??(k==='calendarPolicy'?'cn_workday':['aliases','reviews','maSource'].includes(k)?{}:[])]));
  if(!astate.texts)astate.texts={};
  $('govern').innerHTML='<details '+(astate.texts[tab]!==undefined?'open':'')+'><summary>高级编辑（JSON）</summary><label class="block">本页配置 <textarea id="cfg" spellcheck="false"></textarea></label>'+btn('cfgApply','应用到草稿')+'</details>';
  $('cfg').value=astate.texts[tab]??JSON.stringify(subset,null,2);
  $('cfg').oninput=()=>{astate.texts[tab]=$('cfg').value;
    astate.dirty=true;
    for(const id of ['validate','publish','undoVersion','integrityCalendar'])if($(id))$(id).disabled=true;
    notice('请将编辑应用到草稿，重新保存并校验后再发布。');};
  function applyConfig(){const v=JSON.parse($('cfg').value);if(!v||Object.keys(v).some(k=>!configFields[tab].includes(k)))throw Error('当前页签的治理字段无效');Object.assign(astate.config,v);delete astate.texts[tab];astate.dirty=true;astate.candidate=null;}
  on('cfgApply',()=>{applyConfig();configView();notice('已应用到草稿。');});
  if(tab===1||tab===2)configRowsEditor(tab);
  if(tab===0){
    $('govern').insertAdjacentHTML('afterbegin','<label>完整性检查日历 <select id="integrityCalendar">'+
      opt('cn_workday','中国工作日历')+opt('natural','自然日')+'</select></label>');
    $('integrityCalendar').value=subset.calendarPolicy;
    $('integrityCalendar').disabled=astate.texts[tab]!==undefined;
    on('integrityCalendar',e=>{
      astate.config.calendarPolicy=e.target.value;
      astate.candidate=null;
      astate.dirty=true;
      configView();
      notice('完整性检查日历已修改，请保存并重新校验。');
    },'change');
    $('govern').insertAdjacentHTML('beforeend','<div class="tools">'+btn('manageAccess','账号数据授权')+btn('publicTemplates','公共分析模板')+'</div>');on('manageAccess',manageAccess);on('publicTemplates',managePublicTemplates);}
  if(tab===4&&source?.sources&&Object.keys(source.sources).length){$('govern').insertAdjacentHTML('beforeend','<h3>源数据完整性</h3><div class="fields"><label>来源<select id="gapSource">'+Object.keys(source.sources).map(k=>opt(k,sourceNames[k])).join('')+'</select></label><label>开始<input id="gapStart" type="date"></label><label>结束<input id="gapEnd" type="date"></label>'+btn('gapCheck','查看缺口与复核')+'</div>');const setDates=()=>{const end=source.sources[$('gapSource').value].range[1];$('gapEnd').value=end;$('gapStart').value=addDays(end,-6);};setDates();on('gapSource',setDates,'change');on('gapCheck',()=>openGaps(source));}
  if(tab===4&&source?.fields){$('govern').insertAdjacentHTML('beforeend','<h3>暂缓指标（不参与计算）与原始记录</h3>'+table(['源','字段','字典行','状态','证据'],source.deferred.map(r=>[esc(r.type),esc(r.field),esc(r.row),'暂缓','<button data-defer="'+Number(r.row)+'">查看</button>'])));
    for(const b of $('govern').querySelectorAll('[data-defer]'))b.onclick=()=>deferred(source.id,+b.dataset.defer,0).catch(e=>notice(e.message));}
  if(c?.state==='VALIDATED'&&c.baseRevision!==astate.status.revision)notice('此配置基于早期版本，请从最新版本新建并再次校验。');
  $('validate').disabled=!c||c.state!=='DRAFT'||astate.dirty;$('publish').disabled=!c||c.state!=='VALIDATED'||astate.dirty||c.baseRevision!==astate.status.revision;$('undoVersion').disabled=!c||c.state!=='RETIRED'||astate.dirty;
  if(c?.previewReady)$('diff').innerHTML='<p>字段变化 '+c.changes.length+' 项，暂缓 '+c.deferred.length+' 项</p>'+table(['修改前','修改后'],c.changes.map(r=>[esc(r.before?.field),esc(r.after?.field)]))+'<details><summary>核对完整差异</summary>'+jsonView(c.changes)+'</details>';
  on('make',async()=>{if(Object.keys(astate.texts).length)throw Error('请先在修改的页签应用治理配置');const candidate=await aapi('candidates',{files:astate.files,config:astate.config,revision:astate.base,basedOn:astate.basedOn});
    astate.candidate=await aapi('inspect',{id:candidate.id});astate.basedOn=candidate.id;astate.dirty=false;configView();});
  on('validate',async()=>{notice('正在核验原始 Excel 和计算依赖…');const check=await aapi('reconcile',{id:c.id});if(check.retired){astate.candidate=await aapi('inspect',{id:check.id});astate.basedOn=check.id;astate.config=structuredClone(astate.candidate.inputs.config);configView();notice('已有 '+check.retired+' 条缺口修复，已移除相应的旧复核记录。请核对新版本并再次校验。');return;}await aapi('validate',{id:c.id});astate.candidate=await aapi('inspect',{id:c.id});configView();notice('候选校验完成，请核对差异。');});
  async function activate(route){if(astate.dirty||!c||c.state!==(route==='reactivate'?'RETIRED':'VALIDATED'))return;
    if(route==='publish'&&c.baseRevision!==astate.status.revision){notice('当前数据版本已更新，请从最新版本新建并再次校验。');return;}
    const action=route==='reactivate'?'重新启用历史版本':'发布新版本';
    const {accessPreview}=await aapi('inspect',{id:c.id});
    if(astate.dirty||astate.candidate!==c)return;
    if(!confirm(action+' '+c.id+'？\n切换后的可见范围\n'+accessSummary(accessPreview)+'\n已保存的报告仍使用原版本。'))return;
    await aapi(route,{id:c.id,manifest:c.manifest,revision:route==='reactivate'?astate.status.revision:c.baseRevision,
      aclRevision:accessPreview.aclRevision});
    await readActive();newConfig();paint();notice('数据版本已切换。');}
  on('publish',()=>activate('publish'));on('undoVersion',()=>activate('reactivate'));on('snapshots',()=>browseHistory('snapshots'));on('restartDraft',async()=>{if(astate.dirty&&!confirm('放弃配置草稿并载入最新版本？'))return;await readActive();astate.texts={};newConfig();paint();});
}
async function manageAccess(){
  const state=await aapi('access'),sources=astate.active?.sources||{};
  detail('账号数据授权','<label>账号 <select id="grantRole">'+opt('lab')+opt('guest')+opt('local','本机普通端')+'</select></label>'+
    '<p>授权默认绑定指定版本。followActive 为 true 时，当前版本沿用已授权来源、模型和指标。followEnd 为 true 时，截止日随该来源最新日期更新。有效期仍生效。</p>'+
    '<p>本机普通端默认查看当前版本全部模型，显式保存空列表将关闭访问。备份恢复后需重新授权。</p>'+
    '<label>授权记录<textarea id="grantBody" spellcheck="false"></textarea></label><div class="tools">'+btn('grantSave','保存授权修订',true)+'</div><details><summary>当前快照可选来源、模型和指标键</summary>'+jsonView(Object.fromEntries(Object.entries(sources).map(([k,v])=>[k,{models:v.models,period:v.range,keys:v.catalog.map(m=>({name:m.name,key:m.key}))} ])))+'</details>');
  const fill=()=>{$('grantBody').value=JSON.stringify(state.roles[$('grantRole').value]||[],null,2);};fill();on('grantRole',fill,'change');
  on('grantSave',async()=>{const role=$('grantRole').value,grants=JSON.parse($('grantBody').value);
    if(!confirm('确认按客户授权范围更新该账号？'))return;
    await aapi('access',{role,grants,revision:state.revision});$('dialog').close();notice('授权修订已保存。');});
}
async function managePublicTemplates(){
  const records=await aapi('public-templates?includeDeleted=1'),rows=records.filter(r=>r.owner==='public');
  detail('公共分析模板','<select id="publicSelect">'+opt('','新模板')+rows.filter(r=>!r.deleted).map(t=>opt(t.name)).join('')+'</select><label>名称 <input id="publicName"></label><textarea id="publicBody" aria-label="指标键与图表布局"></textarea>'+btn('publicSave','保存修订')+' '+btn('publicDelete','删除所选模板'));
  on('publicSelect',()=>{const t=rows.find(r=>r.name===$('publicSelect').value);$('publicName').value=t?.name||'';$('publicBody').value=JSON.stringify(t?.value||{keys:[]},null,2);},'change');
  async function persist(remove){const name=$('publicName').value.trim(),old=rows.find(r=>r.name===name);
    if(remove&&(!old||!confirm('删除此公共模板？')))return;
    await aapi('public-templates',{name,revision:old?.revision||0,value:remove?null:JSON.parse($('publicBody').value)});$('dialog').close();notice('公共模板已更新。');}
  on('publicSave',()=>persist(false));on('publicDelete',()=>persist(true));
}
async function openGaps(source){
  const query={snapshot:source.id,source:$('gapSource').value,start:$('gapStart').value,end:$('gapEnd').value};notice('正在读取原始工作簿…');
  const info=await aapi('integrity',query);notice('');
  detail('指标完整性', '<label>指标 <select id="gapMetric">'+info.parents.map((p,i)=>opt(i,p.name+' · 已确认 '+p.confirmed+'/'+p.gaps)).join('')+'</select></label><div class="tools"><input id="gapFilter" placeholder="筛选模型"><label><input id="gapPending" type="checkbox">仅待确认</label><input id="gapAuthor" placeholder="确认人"></div><div id="gapGrid"></div><div class="tools">'+btn('gapSelected','确认勾选项')+btn('gapAll','确认全部筛选结果')+btn('gapCsv','导出明细 CSV')+'</div>');
  let offset=0,seq=0;const picked=new Set();
  const current=()=>({...query,metric:+$('gapMetric').value,filter:{model:$('gapFilter').value,pending:$('gapPending').checked}});
  async function list(){const ticket=++seq;const r=await aapi('integrity',{...current(),offset});if(ticket!==seq||!$('gapGrid'))return;
    $('gapGrid').innerHTML=table(['选择','日期','模型','状态','原值','原表位置','确认记录'],r.records.map((v,i)=>[v.reviewKey&&!v.receipt?'<input type="checkbox" data-gapk="'+i+'" '+(picked.has(v.reviewKey)?'checked':'')+'>':'',esc(v.date),esc(v.model),esc(v.status),esc(fmt(v.value)),esc((v.sheet||'')+' '+(v.cell||'')),esc(v.receipt?v.receipt.author+' '+v.receipt.at:'')]))+'<div class="tools">'+btn('gapPage','勾选本页待确认项')+btn('gapPrev','上一页')+' '+(r.total?offset+1:0)+' / '+r.total+' '+btn('gapNext','下一页')+'</div>';
    for(const n of $('gapGrid').querySelectorAll('[data-gapk]'))n.onchange=()=>{const k=r.records[+n.dataset.gapk].reviewKey;if(n.checked)picked.add(k);else picked.delete(k);};
    on('gapPage',()=>{for(const n of $('gapGrid').querySelectorAll('[data-gapk]')){n.checked=true;picked.add(r.records[+n.dataset.gapk].reviewKey);}});
    $('gapPrev').disabled=!offset;$('gapNext').disabled=offset+40>=r.total;on('gapPrev',()=>{offset-=40;return list();});on('gapNext',()=>{offset+=40;return list();});}
  for(const id of ['gapMetric','gapFilter','gapPending'])on(id,()=>{picked.clear();offset=0;return list();},'change');
  async function confirmRows(all){if(!confirm('将复核决定保存到新候选？'))return;
    const r=await aapi('review-gaps',{...current(),author:$('gapAuthor').value,keys:all?'filtered':[...picked],revision:astate.status.revision});
    astate.candidate=await aapi('inspect',{id:r.id});astate.basedOn=r.id;astate.config=structuredClone(astate.candidate.inputs.config);astate.files=structuredClone(astate.candidate.inputs.files);astate.base=r.baseRevision;astate.texts={};astate.dirty=false;$('dialog').close();paint();notice('复核已保存到候选，可继续校验与发布。');}
  on('gapCsv',async()=>{
    const filters=current(),parts=['\uFEFF',['日期','模型','状态','原值','工作表','原表位置','确认人','确认时间'].map(csvCell).join(',')];
    let start=0,total;
    do{
      const page=await aapi('integrity',{...filters,offset:start});
      for(const v of page.records)parts.push('\r\n'+[v.date,v.model,v.status,v.value,v.sheet,v.cell,v.receipt?.author,v.receipt?.at].map(csvCell).join(','));
      start+=page.records.length;total=page.total;
      if(!page.records.length&&start<total)throw Error('明细分页不完整');
    }while(start<total);
    saveFile('指标完整性明细.csv',new Blob(parts,{type:'text/csv;charset=utf-8'}));
  });
  on('gapSelected',()=>confirmRows(false));on('gapAll',()=>confirmRows(true));await list();
}
async function deferred(id,row,offset){
  const res=await aapi('deferred',{id,dictionaryRow:row,offset});detail('字典第 '+row+' 行 · 暂缓记录',table(['源','工作表','坐标','原值'],res.records.map(r=>[r.source,r.sheet,r.coordinate,r.evidence.rawValue].map(esc)))+'<div class="tools">'+btn('older','上一页')+btn('newer','下一页')+'</div>');
  $('older').disabled=!offset;$('newer').disabled=res.next===null;on('older',()=>deferred(id,row,Math.max(0,offset-100)));on('newer',()=>deferred(id,row,res.next));
}
async function openReport(id){
  const r=await aapi('reports/read',{id,view:'display'}),snap=await aapi('inspect',{id:r.snapshot});const pages=window.opsReportPages(r,snap.inputs.files[r.source].hash);
  astate.report=r;astate.reportSourceHash=snap.inputs.files[r.source].hash;astate.pages=pages;astate.page=0;
}
function reportView(){
  const stage=astate.stage,r=astate.report;
  $('work').innerHTML='<div class="design-steps ops-report-steps">'+steps.map((n,i)=>'<button class="design-step '+(i===stage?'current':'')+'" data-stage="'+i+'" aria-selected="'+(i===stage)+'"><b>'+String(i+1).padStart(2,'0')+'</b>'+esc(n)+'</button>').join('')+'</div><section class="panel"><div class="panelhead"><h2>'+esc(steps[stage])+'</h2></div><div id="stage" class="panelbody"></div></section>';
  for(const b of document.querySelectorAll('[data-stage]'))b.onclick=()=>{astate.stage=+b.dataset.stage;reportView();};
  const h=$('stage');
  if(stage===0||stage===1){
    h.innerHTML='<div class="fields"><label>事实源<select id="repSource">'+Object.keys(astate.active?.sources||{}).map(k=>opt(k,sourceNames[k])).join('')+'</select></label><label>已保存模板<select id="chooseTpl">'+opt('','选择模板')+astate.templates.filter(t=>!t.deleted).map(t=>opt(t.name)).join('')+'</select></label><label>模板名称<input id="tplName" maxlength="80"></label><label>导入原报告模板<input id="tplFile" type="file" accept=".json"></label></div><div class="tools">'+btn('preset','载入原版业务模板')+btn('saveTpl','保存模板修订',true)+'</div><label class="block">报告设置、指标与布局<textarea id="tplBody" spellcheck="false"></textarea></label>';
    $('repSource').value=astate.source;$('tplName').value=astate.reportName;$('chooseTpl').value=astate.ref?.name||'';$('tplBody').value=astate.draft||'';
    templateEditor();
    function draftChanged(){astate.reportDirty=true;astate.draft=$('tplBody').value;astate.reportName=$('tplName').value;}
    $('tplBody').oninput=draftChanged;$('tplName').oninput=draftChanged;
    on('repSource',()=>{astate.source=$('repSource').value;reportView();},'change');
    on('chooseTpl',()=>{const t=astate.templates.find(x=>x.name===$('chooseTpl').value);if(!t)return;
      if(astate.reportDirty&&!confirm('放弃本次模板编辑？')){reportView();return;}astate.ref={name:t.name,revision:t.revision};astate.draft=JSON.stringify(t.value,null,2);astate.reportName=t.name;astate.reportDirty=false;reportView();},'change');
    on('tplFile',async e=>{const f=e.target.files[0];if(!f)return;if(f.size>512000)throw Error('模板过大');const t=JSON.parse(await f.text());astate.draft=JSON.stringify(t,null,2);astate.reportDirty=true;astate.reportName=f.name.replace(/\.json$/i,'');reportView();},'change');
    on('preset',async()=>{const p=await aapi('report-preset'),source=astate.active?.sources[astate.source];if(!source)throw Error('需要已发布事实源');const end=source.range[1];astate.draft=JSON.stringify({schema:'OPS_REPORT_TEMPLATE_V1',revision:0,settings:{cycle:'biweekly',start:addDays(end,-13),end,model:'ALL',scope:'当前文件已映射模型范围',...p.settings},items:p.items,blocks:p.blocks,manual:[],configRows:[],projects:[],presentation:{version:1,periods:[],defaultLayout:p.layout}},null,2);astate.reportName=p.name;astate.reportDirty=true;reportView();});
    on('saveTpl',async()=>{const name=$('tplName').value.trim(),value=JSON.parse($('tplBody').value);const t=astate.templates.find(x=>x.name===name);
      const updated=await aapi('report-templates',{name,revision:t?.revision||0,value});astate.ref={name,revision:updated.revision};astate.reportName=name;astate.reportDirty=false;astate.templates=await aapi('report-templates?includeDeleted=1');reportView();notice('模板已保存，修订 '+updated.revision);});
  }else if(stage===2){h.innerHTML='<p>按当前数据版本和已保存的模板版本计算。确认前请核对数据版本。</p>'+btn('calc','计算与检查',true)+(r?jsonView(r.result.audit)+jsonView(r.result.dependencies):'');
    on('calc',async()=>{if(astate.reportDirty||!astate.ref)throw Error('请先保存或选择报告模板修订');notice('正在使用私有原件计算报告…');const calculated=await aapi('reports/calculate',{snapshot:astate.status.snapshot,source:astate.source,templateRef:astate.ref,view:'receipt'});await openReport(calculated.id);paint();notice('报告已计算。');});
  }else{
    h.innerHTML='<div class="tools">'+btn('archives','打开报告归档')+(r?'<select id="reportPage">'+astate.pages.map((p,i)=>opt(i,p.id+' '+p.title)).join('')+'</select>'+(stage===3?btn('confirmRep','确认当前报告',true):btn('htmlRep','HTML')+btn('pngRep','当前页 PNG')+btn('zipRep','逐页 PNG ZIP')+btn('longRep','长图 PNG')+btn('calcRep','计算与检查 JSON')+btn('snapshotRep','报告快照 JSON')):'')+'</div><div id="preview"></div>';on('archives',()=>browseHistory('reports'));
    if(!r){$('preview').textContent='尚未载入报告。';return;}
    $('reportPage').value=astate.page;$('preview').innerHTML='<p>'+esc((r.confirmed?'已确认':'草稿')+' · '+r.snapshot+' · '+r.templateRef.name)+' · '+esc(r.fingerprint.slice(0,16))+'</p><img class="preview" alt="报告当前页">';
    $('preview').querySelector('img').src='data:image/svg+xml;charset=utf-8,'+encodeURIComponent(astate.pages[astate.page].svg);
    on('reportPage',()=>{astate.page=+$('reportPage').value;reportView();},'change');
    if(stage===3){$('confirmRep').disabled=r.confirmed||Number(r.result.audit.blockers)>0;on('confirmRep',async()=>{if(!confirm('确认已核对当前报告及审查结果？'))return;await aapi('reports/confirm',{id:r.id,fingerprint:r.fingerprint,confirmed:true,view:'receipt'});await openReport(r.id);reportView();});}
    else for(const [id,kind] of [['htmlRep','html'],['pngRep','png'],['zipRep','zip'],['longRep','long'],['calcRep','calculation'],['snapshotRep','snapshot']]){$(id).disabled=!r.confirmed;on(id,()=>exportReport(kind));}
  }
}
async function exportReport(kind){
  const {report:r,pages,page,reportSourceHash}=astate;
  const json=kind==='calculation'||kind==='snapshot';
  const fresh=await aapi('reports/read',{id:r.id,view:json?'full':'receipt'});if(!fresh.confirmed||fresh.fingerprint!==r.fingerprint)throw Error('报告尚未确认');
  const name='运营报告_'+r.id+'_',svgs=pages.map(p=>p.svg);
  if(json){
    const data=kind==='snapshot'?window.opsReportSnapshot(fresh,reportSourceHash):{calculation:fresh.result.calculation,audit:fresh.result.audit};
    saveFile(name+(kind==='snapshot'?'内部归档数据快照':'计算与检查')+'.json',new Blob([JSON.stringify(data)],{type:'application/json'}));
  }else if(kind==='html'){const body='<!doctype html><html lang="zh-CN"><meta charset="utf-8"><title>智算算力运营报告</title><style>svg{display:block;max-width:100%;height:auto;margin:12px auto}</style>'+svgs.join('')+'</html>';saveFile(name+'归档.html',new Blob([body],{type:'text/html;charset=utf-8'}));}
  else if(kind==='zip'){const files=[];for(const p of pages)files.push([p.id+'.png',new Uint8Array(await (await imageSheet([p.svg])).arrayBuffer())]);saveFile(name+'逐页.zip',zipStored(files));}
  else saveFile(name+(kind==='long'?'长图':pages[page].id)+'.png',await imageSheet(kind==='long'?svgs:[svgs[page]]));
}
function zipStored(files){
  const parts=[],directory=[];let offset=0,dirSize=0;
  const header=n=>{const a=new Uint8Array(n);return [a,new DataView(a.buffer)];};
  for(const [name,data] of files){const label=new TextEncoder().encode(name);let crc=-1;
    for(const byte of data){crc^=byte;for(let i=0;i<8;i++)crc=(crc>>>1)^((crc&1)?0xedb88320:0);}crc=(~crc)>>>0;
    const [h,v]=header(30),[c,d]=header(46);v.setUint32(0,0x04034b50,true);d.setUint32(0,0x02014b50,true);d.setUint16(4,20,true);
    for(const [entry,base] of [[v,4],[d,6]]){entry.setUint16(base,20,true);entry.setUint32(base+10,crc,true);entry.setUint32(base+14,data.length,true);entry.setUint32(base+18,data.length,true);entry.setUint16(base+22,label.length,true);}
    d.setUint32(42,offset,true);parts.push(h,label,data);directory.push(c,label);offset+=h.length+label.length+data.length;dirSize+=c.length+label.length;
  }
  const [end,e]=header(22);e.setUint32(0,0x06054b50,true);e.setUint16(8,files.length,true);e.setUint16(10,files.length,true);e.setUint32(12,dirSize,true);e.setUint32(16,offset,true);return new Blob([...parts,...directory,end],{type:'application/zip'});
}
astate.view=new URLSearchParams(location.search).get('view')==='config'?'config':'report';
head();
boot(async()=>{
  if(session.role!=='admin')throw Error('需要本机管理员入口');await readActive();newConfig();astate.templates=await aapi('report-templates?includeDeleted=1');
  selectView(new URLSearchParams(location.search).get('view'),false);window.onpopstate=()=>selectView(new URLSearchParams(location.search).get('view'),false);
  window.addEventListener('beforeunload',e=>{if(astate.reportDirty||astate.dirty){e.preventDefault();e.returnValue='';}});
  setInterval(async()=>{try{const v=await aapi('status');if(v.revision!==astate.status.revision){await readActive();head();if($('publish'))$('publish').disabled=true;notice('当前数据版本已更新。请重新核对待发布配置，已生成的报告保留原版本。');}}catch(e){notice(e.message);}},10000);
});
