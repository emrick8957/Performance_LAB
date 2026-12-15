// Presentation only. Never sort catalogCases(), selectedBase() or frozen rows in place.
const workloadKey = w => w['基础负载ID'];
const workloadTags = id => workloadCatalog().tagsById?.[id] || [];
const wlFold = label => label.normalize('NFKC').toLowerCase();
const wlTagsOf = list => [...new Set(list.flatMap(w=>workloadTags(workloadKey(w))))];
const wlChips = id => workloadTags(id).map(t=>`<span class="wl-chip">${esc(t)}</span>`).join(' ') || '—';

function displayWorkloads(){
  const view=workloadCatalogView();
  const {deletedIds=[],displayOrder=[]}=view.state;
  const deleted=new Set(deletedIds), rank=new Map(displayOrder.map((id,i)=>[id,i]));
  return view.allWorkloads.filter(w=>!deleted.has(workloadKey(w)))
    .sort((a,b)=>(rank.get(workloadKey(a))??Infinity)-(rank.get(workloadKey(b))??Infinity));
}
function displayPoints(rows,key){
  const rank=new Map(displayWorkloads().map((w,i)=>[workloadKey(w),i]));
  return [...rows].sort((a,b)=>(rank.get(key(a))??Infinity)-(rank.get(key(b))??Infinity));
}
function validateWorkloadDisplay(state,known){
  const {deletedIds=[],tagsById={}}=state;
  if(!Array.isArray(deletedIds)||new Set(deletedIds).size!==deletedIds.length||
     deletedIds.some(id=>!known.has(id)||!state.disabled.includes(id)||D.workloads.some(w=>workloadKey(w)===id)))
    throw Error('无效的负载删除记录');
  const remaining=new Set([...known].filter(id=>!deletedIds.includes(id)));
  const {displayOrder=[...remaining]}=state;
  if(!Array.isArray(displayOrder)||displayOrder.length!==remaining.size||
     new Set(displayOrder).size!==remaining.size||displayOrder.some(id=>!remaining.has(id)))
    throw Error('显示顺序须包含全部未删除负载且不得重复');
  if(!tagsById||typeof tagsById!=='object'||Array.isArray(tagsById))throw Error('标签格式无效');
  for(const [id,tags] of Object.entries(tagsById)){
    if(!remaining.has(id)||!Array.isArray(tags)||tags.some(t=>typeof t!=='string'||!t||t.trim()!==t||
       [...t].length>20||/[,，;；、\x00-\x1f]/.test(t))||new Set(tags.map(wlFold)).size!==tags.length)
      throw Error('同一负载标签不可重复，每个标签限 1 至 20 个字符');
  }
}

// Only values in the current editor, never shared with the wizard.
let wlEditing=[];
function workloadTagForm(id,previous){
  wlEditing=[...(previous??workloadTags(id))];
  return `<fieldset class="wl-labels"><legend>场景标签（可选）</legend>
    <div class="row"><div id="wl-chips" class="row">${wlEditingChips()}</div>
    <input id="wl-tag" class="finput" aria-label="场景标签" placeholder="输入后回车，逗号或分号分隔">
    <button type="button" data-tag-add>添加</button></div>
    <div id="wl-suggest" class="row">${wlSuggestions()}</div>
    <div class="hint">每个标签最多 20 个字符。仅调整标签保留原修订和评价点编号。</div></fieldset>`;
}
function wlEditingChips(){
  return wlEditing.map((t,i)=>`<button type="button" class="wl-chip" data-tag-remove="${i}" aria-label="移除 ${esc(t)}">${esc(t)} ×</button>`).join('');
}
function wlSuggestions(){
  return wlTagsOf(displayWorkloads()).filter(t=>!wlEditing.includes(t)).map(t=>
    `<button type="button" data-tag-add="${esc(t)}">+ ${esc(t)}</button>`).join('');
}
function commitTagInput(text=$('wl-tag').value){
  const entered=text.split(/[,，;；、\n]+/).map(t=>t.trim()).filter(Boolean);
  if(entered.some(t=>[...t].length>20||/[\x00-\x1f]/.test(t))){
    $('wl-error').textContent='每个标签限 1 至 20 个字符，请去掉控制字符。';
    $('wl-tag').focus();return false;
  }
  const names=wlTagsOf(displayWorkloads());
  for(const tag of entered)if(!wlEditing.some(t=>wlFold(t)===wlFold(tag)))
    wlEditing.push(names.find(t=>wlFold(t)===wlFold(tag))||tag);
  if(text===$('wl-tag').value)$('wl-tag').value='';
  $('wl-error').textContent='';
  $('wl-chips').innerHTML=wlEditingChips();
  $('wl-suggest').innerHTML=wlSuggestions();
  return true;
}
document.addEventListener('keydown',event=>{
  if(event.target.id==='wl-tag'&&event.key==='Enter'&&!event.isComposing){
    event.preventDefault();commitTagInput();
  }
});
document.addEventListener('click',event=>{
  const b=event.target.closest('[data-tag-add],[data-tag-remove]');
  if(!b||!$('wl-editor'))return;
  if(b.hasAttribute('data-tag-remove'))wlEditing.splice(+b.dataset.tagRemove,1);
  commitTagInput(b.dataset.tagAdd===''?$('wl-tag').value:b.dataset.tagAdd??'');
  $('wl-tag').focus();
});
function saveWorkloadDisplay({definition,id,tags,tagsChanged}){
  const state=workloadCatalog(), next={...state},key=id||definition.id;
  if(!tagsChanged)return;
  const before=workloadTags(key);
  next.tagsById={...state.tagsById};
  if(tags.length)next.tagsById[key]=tags;
  else delete next.tagsById[key];
  lcAudit('修改负载标签',[key],'调整场景分类',{before,after:tags,source_type:'USER_INPUT'});
  validateWorkloadCatalog(next);
  DB.workloadCatalog=next;
}

// The public filter and admin filter are independent and never enter a draft/profile.
const wlFilters={};
function wlFilter(scope){
  return wlFilters[scope]??={tags:[],blank:false,all:false,expanded:false,usage:'',state:'',q:'',phase:'',only:false};
}
function wlTagHit(filter,id){
  const tags=workloadTags(id);
  if(filter.blank)return !tags.length;
  return !filter.tags.length||(filter.all?filter.tags.every(t=>tags.includes(t)):filter.tags.some(t=>tags.includes(t)));
}
function wlFiltersBar(scope,workloads){
  const f=wlFilter(scope),admin=scope==='admin';
  const tags=wlTagsOf(workloads);
  f.tags=f.tags.filter(t=>tags.includes(t));
  const pill=(kind,label,on,value='',count='')=>`<button type="button" class="wl-filter${on?' on':''}" aria-pressed="${on}" data-wl-filter="${kind}" data-value="${esc(value)}">${esc(label)} ${count}</button>`;
  const select=(key,options)=>`<select data-wl-select="${key}" aria-label="${options[0][1]}">${options.map(([v,label])=>`<option value="${v}" ${v===f[key]?'selected':''}>${label}</option>`).join('')}</select>`;
  return `<div class="wl-filters" data-wl-scope="${scope}"><div class="row">
    <input type="search" class="finput" aria-label="搜索编号、名称、标签或 Case ID" value="${esc(f.q)}" data-wl-query placeholder="编号、名称、标签或 Case ID">
    ${admin?select('state',[['','全部状态'],['on','已启用'],['off','已停用']])+select('usage',[['','全部负载'],['free','可删除'],['used','已引用'],['builtin','系统内置'],['custom','自定义']]):
    select('phase',[['','全部测试方式'],...workloadPhases.map(([name])=>[name,name])])+`<label class="inline-check"><input type="checkbox" data-wl-only ${f.only?'checked':''}>仅看已选</label>`}
    <button type="button" data-wl-filter="reset">重置筛选</button></div>
    <div class="row"><b>场景标签</b>${pill('all','全部',!f.blank&&!f.tags.length)}
    ${tags.filter((t,i)=>i<6||f.expanded||f.tags.includes(t)).map(t=>pill('tag',t,f.tags.includes(t),t,workloads.filter(w=>workloadTags(workloadKey(w)).includes(t)).length)).join('')}
    ${pill('blank','未打标签',f.blank)}${tags.length>6?pill('more',f.expanded?'收起标签':'更多标签',f.expanded):''}
    <select data-wl-select="match" aria-label="多标签匹配方式"><option value="any">匹配任一</option><option value="all" ${f.all?'selected':''}>同时满足</option></select>
    </div></div>`;
}
function wlMatches(scope,w,cases,usage){
  const f=wlFilter(scope),id=workloadKey(w),disabled=workloadCatalogView().disabled.has(id);
  const built=D.workloads.some(item=>workloadKey(item)===id);
  const q=f.q.trim().toLowerCase();
  if(scope==='admin'&&(!({'':true,free:!built&&!usage.length,used:!!usage.length,builtin:built,custom:!built})[f.usage]||
     f.state&&disabled!==(f.state==='off')))return false;
  return wlTagHit(f,id)&&(!q||[id,w['名称'],...workloadTags(id),...cases].some(t=>String(t??'').toLowerCase().includes(q)));
}
function wlSourceRow(r){
  if(W.suite!=='Unified')return '';
  const f=wlFilter('design'),w=workloadCatalogView().allWorkloads.find(item=>workloadKey(item)===r.wl)||catalogWorkloadForCase(r.id);
  const hit=w&&!workloadCatalogView().disabled.has(r.wl)&&(!f.phase||f.phase===r.phase)&&(!f.only||W.selected.includes(r.id))&&wlMatches('design',w,[r.id]);
  return `data-wl-hit="${hit?'yes':'no'}" ${hit?'':'hidden'}`;
}
function wlUpdateFilter(el){
  const scope=el.closest('[data-wl-scope]').dataset.wlScope,f=wlFilter(scope),v=el.dataset.value;
  const action=el.dataset.wlFilter;
  if(action==='reset')delete wlFilters[scope];
  if(action==='tag'){
    f.blank=false;f.tags=f.tags.includes(v)?f.tags.filter(t=>t!==v):[...f.tags,v];
  }
  if(action==='blank'){f.tags=[];f.blank=!f.blank;}
  if(action==='all'){f.tags=[];f.blank=false;}
  if(action==='more')f.expanded=!f.expanded;
  if(el.dataset.wlSelect==='match')f.all=el.value==='all';
  else if(el.dataset.wlSelect)f[el.dataset.wlSelect]=el.value;
  if(el.hasAttribute('data-wl-only'))f.only=el.checked;
  if(el.hasAttribute('data-wl-query'))f.q=el.value;
  render();
}
document.addEventListener('click',e=>{
  const b=e.target.closest('[data-wl-filter]');
  if(b)wlUpdateFilter(b);
});
document.addEventListener('change',e=>{
  const el=e.target;
  if(el.matches('[data-wl-select],[data-wl-only]'))wlUpdateFilter(el);
  if(el.matches('[data-load-tag]'))filterLoadDirectory(document.querySelector('[data-load-search]'));
});
function wlSearch(e){
  const el=e.target;
  if(!el.hasAttribute('data-wl-query')||e.isComposing)return;
  const caret=el.selectionStart;
  wlUpdateFilter(el);
  const next=document.querySelector('[data-wl-query]');
  next?.focus({preventScroll:true});next?.setSelectionRange(caret,caret);
}
document.addEventListener('input',wlSearch);
document.addEventListener('compositionend',wlSearch);

function wlSelectVisible(select){
  const inputs=[...document.querySelectorAll('#content [data-v6c="source"]')];
  const hit=new Set(inputs.filter(el=>!el.closest('tr').hidden).map(el=>el.dataset.key));
  const ids=select?[...new Set([...W.selected,...designSourceRows().map(r=>r.id).filter(id=>hit.has(id))])]:
    W.selected.filter(id=>!hit.has(id));
  if(!selectDraftCases(ids))return;
  render();
}

// Resolve every historical definition, including secondary evaluation targets.
function wlReferenceIndex(db=DB){
  const refs=new Map(),caseMap=new Map(D.cases.map(c=>[c['Case ID'],workloadKey(c)]));
  for(const d of db.workloadCatalog?.definitions||[])for(const k of d.caseIds)caseMap.set(k,d.id);
  function add(key,label){
    if(!key)return;
    if(!refs.has(key))refs.set(key,new Set());
    refs.get(key).add(label);
  }
  function visit(obj,label,unified=true){
    if(!obj||typeof obj!=='object')return;
    if(Array.isArray(obj)){for(const item of obj)visit(item,label,unified);return;}
    for(const field of ['standard','suite'])if(typeof obj[field]==='string'&&obj[field])unified=obj[field]==='Unified';
    for(const [key,value] of Object.entries(obj)){
      if(['workloadId','基础负载ID'].includes(key))add(value,label);
      else if(unified&&['case_id','caseId','Case ID','standardCaseId','source_id'].includes(key))add(caseMap.get(value),label);
      else if(unified&&key==='selected'&&Array.isArray(value))for(const k of value)add(caseMap.get(k),label);
      else if(unified&&key==='scanRequirements'&&value)for(const spec of Object.values(value))add(caseMap.get(spec?.id),label);
      else if(value&&typeof value==='object')visit(value,key==='revisions'?label+' · 历史修订':label,unified);
    }
  }
  for(const k of db.workloadUsageHistory||[])add(k,'历史使用记录');
  for(const [key,label] of [['suites','测试套'],['results','Run'],['imports','导入记录'],['baselineReleases','发布记录'],['trash','回收站']]){
    for(const row of db[key]||[])visit(row,label+' '+(row.id||''));
  }
  visit(db.baselineGovernance,'基线治理记录');
  visit(db.configCatalogBindings,'冻结配置');
  visit(db.draft,'当前工作区草稿');
  return refs;
}
function wlValidateRestore(data){
  const removed=new Set(data.workloadCatalog?.deletedIds||[]);
  if((workloadCatalog().deletedIds||[]).some(id=>!removed.has(id)))
    throw Error('该备份缺少已删除负载的保护记录。请在独立空工作区核对旧备份。');
  if(!Array.isArray(data.workloadUsageHistory??[])||data.workloadUsageHistory?.some(k=>typeof k!=='string'))
    throw Error('历史负载使用记录格式无效');
  if(!removed.size)return;
  const index=wlReferenceIndex({...data,draft:null});
  if([...removed].some(id=>index.has(id)))throw Error('备份中已删除的负载仍有业务引用');
}
function wlReferences(index,id){return [...(index.get(id)||[])];}
function wlBuiltIn(id){return D.workloads.some(w=>workloadKey(w)===id);}
function wlReviewDelete(id){
  const w=displayWorkloads().find(w=>workloadKey(w)===id);
  if(!w)return;
  const refs=wlReferences(wlReferenceIndex(),id),built=wlBuiltIn(id),blocked=built||refs.length;
  const all=workloadCatalogView().allCases.filter(c=>workloadKey(c)===id).map(c=>c['Case ID']);
  const reason=built?'内置负载保留原编号，可以停用。':refs.length?'已有业务引用，不能删除。可停用以阻止新选用。':
    '未发现业务引用。删除后不能直接启用，负载和评价点编号不再分配。需要保留以备后用时可选择停用。';
  const enabled=!workloadCatalogView().disabled.has(id);
  const toggle=`<button data-workload="${enabled?'disable':'enable'}" data-key="${id}">${enabled?'停用':'启用'}</button>`;
  openDrawer(blocked?'删除保护 · '+id:'删除 '+id+'？',w['名称']||id,
    note(reason,blocked?'warning':'')+kv([['业务引用',refs.join('、')||'未发现'],['各修订评价点',all.join('、')],
    ['标签',workloadTags(id).join('、')||'—']])+note('自动派生的评价点、标签和默认压力不单独构成业务引用。其他浏览器的本地草稿将在继续编辑时检查。'),
    b6('取消','close6')+toggle+(blocked?'':`<button class="danger" data-workload="delete-confirm" data-key="${id}">确认删除</button>`));
}
function wlDelete(id){
  if(!document.querySelector('#drawerfoot [data-workload="delete-confirm"]'))return;
  lcTransaction(()=>{
    if(wlBuiltIn(id)||!displayWorkloads().some(w=>workloadKey(w)===id)||wlReferenceIndex().has(id))
      throw Error('负载已被引用或不可删除，请重新核对');
    const old=workloadCatalog(),deletedIds=[...(old.deletedIds||[]),id];
    const next={...old,deletedIds,disabled:[...new Set([...old.disabled,id])]};
    if(old.displayOrder)next.displayOrder=old.displayOrder.filter(k=>k!==id);
    if(old.tagsById){next.tagsById={...old.tagsById};delete next.tagsById[id];}
    validateWorkloadCatalog(next);
    DB.workloadCatalog=next;
    lcAudit('删除基础负载',[id],'未发现业务引用，保留原编号与历史定义',{source_type:'USER_INPUT'});
  });
  closeDrawer();render();toast(id+' 已从目录删除，原编号保留');
}

let wlOrder, wlDragging;
function wlOrderPanel(){
  wlOrder={catalog:workloadCatalog(),ids:displayWorkloads().map(workloadKey)};
  openDrawer('调整负载显示顺序','完整目录包含停用项，忽略页面筛选。',
    note('拖动左侧手柄或使用置顶、上下移动。保存后同步标准用例库和新建测试套 Step 01，执行与导出顺序不变。')+'<div id="wl-order"></div>',
    '<button data-wl-move="numeric">按编号排列</button>'+b6('取消','close6')+
    '<button data-workload="order-save">保存顺序</button><button class="primary" data-workload="order-view">保存并查看标准用例库</button>');
  wlDrawOrder();
}
function wlDrawOrder(moved){
  const index=new Map(displayWorkloads().map(w=>[workloadKey(w),w]));
  $('wl-order').innerHTML=wlOrder.ids.map((id,i)=>{
    const button=(cmd,label,off)=>`<button data-wl-move="${cmd}" aria-label="${cmd==='up'?'上移':cmd==='down'?'下移':'置顶'} ${id}" ${off?'disabled':''}>${label}</button>`;
    return `<div data-wl-item="${id}" class="wl-order-row ${id===moved?'wl-moved':''}">
      <span class="wl-handle" title="拖动调整顺序">⠿</span><small>${i+1}</small><b>${id}</b>
      <span class="wl-order-name">${esc(index.get(id)['名称']||'—')}</span>
      ${workloadCatalogView().disabled.has(id)?pill('停用','gray'):''}
      ${button('top','置顶',!i)}${button('up','↑',!i)}${button('down','↓',i===wlOrder.ids.length-1)}</div>`;
  }).join('');
}
function wlMove(id,to,action){
  const ids=wlOrder.ids,i=ids.indexOf(id);
  if(i<0||to<0||to>=ids.length)return;
  ids.splice(i,1);ids.splice(to,0,id);
  wlDrawOrder(id);
  const row=$('wl-order').children[to];
  row.scrollIntoView({block:'nearest'});
  if(action)(row.querySelector(`[data-wl-move="${action}"]:enabled`)||row.querySelector('button:enabled'))?.focus({preventScroll:true});
}
document.addEventListener('click',e=>{
  const b=e.target.closest('[data-wl-move]');
  if(!b||!$('wl-order'))return;
  const action=b.dataset.wlMove;
  if(action==='numeric'){
    wlOrder.ids.sort((a,b)=>numberSuffix(a)-numberSuffix(b));wlDrawOrder();$('drawerbody').scrollTop=0;return;
  }
  const id=b.closest('[data-wl-item]').dataset.wlItem;
  wlMove(id,action==='top'?0:wlOrder.ids.indexOf(id)+(action==='up'?-1:1),action);
});
document.addEventListener('pointerdown',e=>{
  const h=e.target.closest('.wl-handle');
  if(!h||e.button!==0)return;
  e.preventDefault();h.setPointerCapture(e.pointerId);
  wlDragging={id:h.parentElement.dataset.wlItem,pointer:e.pointerId};
});
document.addEventListener('pointermove',e=>{
  if(!wlDragging||wlDragging.pointer!==e.pointerId||!$('wl-order'))return;
  const y=e.clientY,body=$('drawerbody'),box=body.getBoundingClientRect();
  if(y>box.bottom-35)body.scrollTop+=20;
  if(y<box.top+35)body.scrollTop-=20;
  const rows=[...$('wl-order').children];
  let i=rows.findIndex(el=>{const r=el.getBoundingClientRect();return y<r.top+r.height/2;});
  if(i<0)i=rows.length;
  rows.forEach((row,j)=>{row.classList.toggle('wl-before',i===j);row.classList.toggle('wl-after',i===rows.length&&j===i-1);});
  wlDragging.to=i-(i>wlOrder.ids.indexOf(wlDragging.id)?1:0);
});
function wlEndDrag(e){
  if(!wlDragging||wlDragging.pointer!==e.pointerId)return;
  const {id,to}=wlDragging;wlDragging=null;
  if(!$('wl-order'))return;
  if(e.type==='pointerup'&&to!==undefined)wlMove(id,to);else wlDrawOrder();
}
document.addEventListener('pointerup',wlEndDrag);
document.addEventListener('pointercancel',wlEndDrag);
function wlSaveOrder(view){
  if(!$('wl-order'))return;
  lcTransaction(()=>{
    if(workloadCatalog()!==wlOrder.catalog)throw Error('目录已更新，请重新排序');
    const next={...workloadCatalog(),displayOrder:[...wlOrder.ids]};
    validateWorkloadCatalog(next);
    if(JSON.stringify(next.displayOrder)===JSON.stringify(workloadCatalog().displayOrder))return;
    lcAudit('调整负载顺序',next.displayOrder,'更新目录显示顺序',{before:displayWorkloads().map(workloadKey),source_type:'USER_INPUT'});
    DB.workloadCatalog=next;
  });
  closeDrawer();render();toast('顺序已保存，标准用例库与新建测试套将在刷新后同步');
  if(view){
    const target=new URL(normalEntry107(),location.href);
    target.searchParams.set('view','cases');
    window.open(target.href,'_blank','noopener');
  }
}
function wlFrozenSource(row, sources, parent){
  const source=row.pressureSource;
  if(!source||!parent||source.suiteId!==parent.id||source.version!==parent.version)return false;
  const original=sources.get(source.runName);
  if(!original||original.case_id!==row.case_id)return false;
  if(row.inheritGroup){
    return row.inheritGroup===original.searchGroup&&
      (source.kind==='followup'||source.kind==='retest');
  }
  const fields=[...CONF_FIELDS.slice(1).filter(key=>key!=='prefix_ratio'),'source_id','workloadId','workloadRevision',
    'phase','evaluationTargets','ttft','tpot','maxSequence','scanAxis','scanPlan'];
  return source.kind==='copy'&&row.prefix_ratio===frozenPrefixRatio(parent,original)&&
    fields.every(key=>JSON.stringify(canonical105(row[key]??null))===JSON.stringify(canonical105(original[key]??null)));
}

function wlInvalidCases(draft=W, fresh=false){
  if(draft.suite!=='Unified'||draft.generated.length)return [];
  const {state,disabled}=workloadCatalogView();
  const deleted=new Set(state.deletedIds||[]);
  const parent=draft.copyOf&&suiteOf(draft.copyOf);
  const sources=new Map((parent?.standard===draft.suite?parent.rows:[]).map(r=>[r.name,r]));
  return draft.selected.filter(id=>{
    const point=catalogCase(id);
    if(!point)return true;
    const workload=workloadKey(point);
    if(!disabled.has(workload))return false;
    if(fresh||deleted.has(workload))return true;
    const rows=draft.rows.filter(r=>r.case_id===id||r.evaluationTargets?.some(t=>t.case_id===id));
    return !rows.length||rows.some(r=>!wlFrozenSource(r,sources,parent));
  });
}
function wlDraftNotice(){
  const ids=wlInvalidCases();
  return ids.length?note('草稿中有已停用、删除或无法定位的评价点：'+esc(ids.join('、'))+
    '。停用负载仅可按原冻结条件复制或同组续测。请核对后再继续。 '+b6('移除失效项','remove-invalid-loads'),'warning'):'';
}
