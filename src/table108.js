// V1.0.8 — shared table UI, stable field identifiers and independent view preferences.
// Core invariants: never mutate a performance fact or config to filter/resize; never
// include an invisible row in a bulk mutation; raw metrics before pagination/export.
const T108_LEGACY_KEY=STORAGE+'-table-preferences-v1';
const T108_PREVIOUS_KEY=STORAGE+'-table-preferences-v2';
const T108_KEY=STORAGE+'-table-preferences-v3';
const T108_UNIFIED_SOURCE_ID='design|1|Unified|standard-source';
const T108_SOURCE_TARGET_PAIR='TTFT(s) / TPOT(ms)';
const T108_POINTS_ID='cases|standard-points';
const T108_LOADS_ID='cases|load-directory';
const T108_OLD_POINTS=/^cases\|标准评价点 · (\d+) \/ (\d+)\|0$/;
const T108_POINT_ALIASES={
 'Case ID':'caseId','基础负载':'workloadId','测试方式':'phase','优先级':'priority',
 '输入Token':'input','输出目标':'output','TTFT(s)':'ttft','TPOT(ms)':'tpot',
 'designPrefix':'designPrefix','执行机制':'执行机制','详情':'详情'
};

function t108CellValue(value){return `data-t108-value="${esc(JSON.stringify(value))}"`;}
function t108Toolbar(title,actions='',selection=''){
 return `<div class="t108-bar t108-compact" data-t108-toolbar>
   <div class="t108-list-summary"><h3>${title}</h3>${selection}<span class="t108-count" role="status"></span><span class="t108-chips"></span></div>
   <div class="t108-list-actions"><button type="button" data-t108-widthreset hidden>恢复列宽</button>
     <button type="button" data-t108-clear hidden>清除筛选</button>${actions}</div>
 </div>`;
}
function t108Object(value){return value&&typeof value==='object'&&!Array.isArray(value)?value:{};}
function t108ReadJson(raw){
 try{return t108Object(JSON.parse(raw));}catch(_){return {};}
}
function t108PrefShape(value={}){
 return {filters:t108Object(value.filters),widths:t108Object(value.widths),
   pointPresets:Array.isArray(value.pointPresets)?value.pointPresets:[]};
}

function t108MapPointFields(fields){
 return Object.fromEntries(Object.entries(t108Object(fields))
   .filter(([key])=>Object.hasOwn(T108_POINT_ALIASES,key))
   .map(([key,value])=>[T108_POINT_ALIASES[key],value]));
}

function t108MigratePointPrefs(prefs){
 const {filters,widths,pointPresets}=prefs;
 const fullRules={},fullWidths={},scopedWidths={};
 for(const [key,rules] of Object.entries(filters)){
   const match=T108_OLD_POINTS.exec(key);
   if(!match)continue;
   const [,shown,total]=match,mapped=t108MapPointFields(rules);
   if(shown===total)Object.assign(fullRules,mapped);
   else if(Object.keys(mapped).length)pointPresets.push({shown:Number(shown),total:Number(total),rules:mapped});
   delete filters[key];
 }
 for(const [key,columns] of Object.entries(widths)){
   const match=T108_OLD_POINTS.exec(key);
   if(!match)continue;
   const [,shown,total]=match;
   Object.assign(shown===total?fullWidths:scopedWidths,t108MapPointFields(columns));
   delete widths[key];
 }
 const rules={...fullRules,...filters[T108_POINTS_ID]};
 const columns={...scopedWidths,...fullWidths,...widths[T108_POINTS_ID]};
 if(Object.keys(rules).length)filters[T108_POINTS_ID]=rules;
 if(Object.keys(columns).length)widths[T108_POINTS_ID]=columns;
}

function t108MigrateLegacyPrefs(migrated){
  const {filters,widths}=migrated;
  for(const prefs of [filters,widths]){
    const design=prefs[T108_UNIFIED_SOURCE_ID];
    if(!design)continue;
    delete design['方式 / 基础负载'];
    for(const [old,next] of [
      ['输入 / 输出Token','seq'],
      ['sub:part:输入 / 输出Token:0',T108_SEQ_INPUT],
      ['sub:part:输入 / 输出Token:1',T108_SEQ_OUTPUT]
    ]){
      if(Object.hasOwn(design,old)){design[next]??=design[old];delete design[old];}
    }
  }
  for(const [id,rules] of Object.entries(filters)){
    if(!rules||typeof rules!=='object')continue;
    if(id==='baseline-query'||id==='baseline-compare')delete rules.prefix;
    if(id.endsWith('|run-table'))delete rules.cache;
    if(id.startsWith('cases|'))delete rules['缓存目标'];
    if(id.endsWith('|standard-source')){
      delete rules['缓存目标(%)'];
      delete rules['公共前缀比例(%)'];
    }
  }
  t108MigratePointPrefs(migrated);
}

function t108Read(){
 try{
    const current=localStorage.getItem(T108_KEY);
    if(current!==null)return t108PrefShape(t108ReadJson(current));
    const previous=localStorage.getItem(T108_PREVIOUS_KEY);
    const migrated=t108PrefShape(t108ReadJson(previous??localStorage.getItem(T108_LEGACY_KEY)));
    if(previous===null)t108MigrateLegacyPrefs(migrated);
    // Keep legacy paired filters intact. The old combined width has no matching column.
    const widths=t108Object(migrated.widths[T108_UNIFIED_SOURCE_ID]);
    delete widths[T108_SOURCE_TARGET_PAIR];
    if(!Object.keys(widths).length)delete migrated.widths[T108_UNIFIED_SOURCE_ID];
    // Store even an empty migration. Subsequent writes by an older page stay in its key.
    try{localStorage.setItem(T108_KEY,JSON.stringify(migrated));}catch(_){}
    return migrated;
 }catch(_){return t108PrefShape();}
}
let t108Prefs=t108Read();
function t108Save(){try{localStorage.setItem(T108_KEY,JSON.stringify(t108Prefs));return true;}catch(_){return false;}}
const t108Missing=v=>v==null||['','—','-','不适用','待绑定','未采集','N/A','NA'].includes(String(v).trim());
function t108Num(v){if(t108Missing(v))return null;const x=String(v).trim().replace(/,/g,'').replace(/%$/,'').replace(/\s*卡$/,'');return /^[-+]?\d+(?:\.\d+)?(?:e[-+]?\d+)?$/i.test(x)&&Number.isFinite(Number(x))?Number(x):null;}
function t108Date(v){if(t108Missing(v))return null;const m=String(v).match(/^\d{4}-\d{2}-\d{2}/);return m?m[0]:null;}
function t108Text(v){return t108Missing(v)?'':String(v).trim();}
function t108Matches(v,f){if(!f)return true;
 if(f.kind==='tags'){
   const tags=Array.isArray(v)?v:[];
   if(f.blank==='empty')return tags.length===0;
   return f.match==='all'?f.values.every(tag=>tags.includes(tag)):f.values.some(tag=>tags.includes(tag));
 }
 const missing=t108Missing(v);if(f.blank==='empty')return missing;if(f.blank==='nonempty'&&missing)return false;
 if(f.kind==='multi')return !Array.isArray(f.values)||f.values.includes(t108Text(v));
 if(f.kind==='text')return !f.q||t108Text(v).toLocaleLowerCase().includes(String(f.q).toLocaleLowerCase());
 if(f.kind==='number'||f.kind==='date'){if(!f.min&&!f.max)return true;if(missing)return false;let n=f.kind==='number'?t108Num(v):t108Date(v);if(n===null)return false;let conv=f.kind==='number'?Number:String;return (!f.min||n>=conv(f.min))&&(!f.max||n<=conv(f.max));}return true;}
function t108Rules(id){return t108Prefs.filters[id]||{};}
function t108Active(id){return Object.keys(t108Rules(id)).length>0;}
const T108_NUM=new Set(['pi','di','pc','dc','cards','context','input','output','prefix','designPrefix','prefixRatio','cttft','ctpot','ain','aout','n','c','sysc','rate','prefixCount','ttft','ttft90','tpot','tpot90','time','in','perin','out','perout','total','pertotal','qps','reqIn','reqOut','prefill','success','joint','actualcache','goodput']);
const t108BaseValue=(r,k)=>k===T108_SEQ_INPUT?r.input:k===T108_SEQ_OUTPUT?r.output:k==='path'?v7route(r):k==='seq'?`${v7disp(r.input)} / ${v7disp(r.output)}`:k==='features'?(r.features||'查看明细'):k==='config'?(r.config||null):r[k];
const t108Q0=v7queryRows,t108C0=v7cmpRows;
function t108BaseMatch(r,id,except){
  return Object.entries(t108Rules(id)).every(([k,f])=>{
    if(k===except)return true;
    const item=r.loadEvidence?.[k];
    if (item && f.blank==='na') return item.status==='notApplicable';
    if (item && f.blank==='empty') return item.value===null && item.status!=='notApplicable';
    return t108Matches(t108BaseValue(r,k),f);
  });
}
v7queryRows=function(){return t108Q0().filter(r=>t108BaseMatch(r,'baseline-query'));};
v7cmpRows=function(){return t108C0().filter(r=>t108BaseMatch(r,'baseline-compare'));};
// Baseline features is not paginated; display all matching rows instead of truncating at 100.
const t108Contexts=new WeakMap();
let t108Menu=null,t108TableSet=new Map(),t108DrawerSet=new Map(),t108Rendering=false;
function t108Context(root){return root.id==='drawerbody'?'drawer|'+(LC_ADMIN?'admin|'+lcAdminTab:S.view)+'|'+($('drawerhead')?.querySelector('h2,h3')?.textContent||'详情'):(LC_ADMIN?'admin|'+lcAdminTab:S.view==='design'?'design|'+W.step+(W.step===1?'|'+W.suite:''):S.view==='resultDetail'?'resultDetail|'+scanTab:S.view);}
function t108Clean(s){return String(s||'').trim().replace(/\s+/g,' ').replace(/[↓↑↕]$/,'').trim();}
function t108Title(th){const c=th.cloneNode(true);c.querySelectorAll('.t108-filter,.t108-resize').forEach(x=>x.remove());return t108Clean(c.textContent)||((th.querySelector('input[type=checkbox]'))?'选择':'字段');}
function t108Raw(cell){if(!cell)return '';if(cell.hasAttribute('data-t108-value')){try{return JSON.parse(cell.dataset.t108Value);}catch(_){}}
 const editor=cell.querySelector('input:not([type=checkbox]),select,textarea');if(editor)return editor.value;
 const c=cell.cloneNode(true);c.querySelectorAll('.t108-note-edit,.t108-resize,.t108-filter').forEach(x=>x.remove());return t108Clean(c.innerText||c.textContent);}
function t108Rows(t){return [...(t.tBodies[0]?.rows||[])].filter(r=>!r.classList.contains('t108-empty')&&r.cells.length===t.tHead.rows[0].cells.length&&r.cells.length>1&&[...r.cells].every(c=>c.colSpan===1));}
function t108Visible(t){return t108Rows(t).filter(r=>!r.hidden);}
function t108Suite(row){const b=row.querySelector('button[data-v6="open-suite"],button[data-lc="admin-runs"]');return b?suiteOf(b.dataset.key):null;}
function t108NoteCell(s){const td=document.createElement('td');td.className='t108-remark';td.dataset.t108Value=JSON.stringify(s.remark??'');const b=document.createElement('button');b.type='button';b.className='t108-note-edit';b.dataset.t108Remark=s.id;b.textContent=s.remark||'添加备注';b.title=s.remark||'编辑业务备注（不修改冻结配置）';b.setAttribute('aria-label','编辑备注 '+s.id);td.append(b);return td;}
function t108AddRemarks(t){const h=t.tHead?.rows[0];if(!h||t.dataset.t108RemarkAdded)return;const arr=[...h.cells];let i=arr.findIndex(th=>t108Title(th)==='操作');if(i<0)return;
 const rows=t108Rows(t);if(!rows.some(r=>t108Suite(r))&&!((t.hasAttribute('data-suite-list')||arr.some(th=>t108Title(th)==='测试套名称 / ID'))||(LC_ADMIN&&lcAdminTab==='suites'&&arr.some(th=>t108Title(th)==='测试套'))))return;
 const th=document.createElement('th');th.textContent='备注';th.dataset.t108Field='remark';h.insertBefore(th,h.cells[i]);for(const r of t.tBodies[0].rows){if(r.cells.length===arr.length){const s=t108Suite(r);r.insertBefore(s?t108NoteCell(s):document.createElement('td'),r.cells[i]);}else if(r.cells.length===1&&r.cells[0].colSpan>1)r.cells[0].colSpan++;}t.dataset.t108RemarkAdded='1';}
function t108BusinessTable(t,root){const h=t.tHead?.rows[0];if(!h||h.cells.length<2||t.tHead.rows.length!==1||[...h.cells].some(c=>c.colSpan>1||c.rowSpan>1))return false;
 // Simple configuration/field-explanation tables are deliberately not filterable.
 if(root.id==='content'&&LC_ADMIN&&['rules','review'].includes(lcAdminTab))return false;
 if(t.classList.contains('b7featuretable'))return false;
 return !!t.closest('.tablewrap,.editwrap,.b7scroll,.scroll-x')||!!t.querySelector('tbody input,tbody button')||root.id==='drawerbody';}
function t108Ident(t,root,ordinal){if(t.dataset.t108Id)return t.dataset.t108Id;let ctx=t108Context(root),wrap=t.parentElement;let owner=wrap?.dataset.scrollKey||t.closest('section')?.querySelector('h2,h3,strong')?.textContent||'';
 const heads=[...t.tHead.rows[0].cells].map(t108Title);if(t.hasAttribute('data-suite-list')||heads.includes('测试套名称 / ID'))return ctx+'|suite-list';if(LC_ADMIN&&ctx==='admin|suites'&&heads.includes('测试套'))return 'admin|suite-list';if(t.classList.contains('resulttable'))return ctx+'|run-table';if(wrap?.dataset.scrollKey==='standard-source')return ctx+'|standard-source';if(wrap?.dataset.scrollKey==='run-editor')return ctx+'|run-editor';
 // Repeated report tables: include group, model and preceding device heading instead of row position where possible.
 const accordion=t.closest('[data-b7accordion]');if(accordion){const prev=[...accordion.querySelectorAll('.b7subhead')].filter(e=>e.compareDocumentPosition(t)&Node.DOCUMENT_POSITION_FOLLOWING).at(-1);owner+=(accordion.dataset.b7accordion||'')+'|'+(prev?.firstChild?.textContent?.trim()||'');}
 if(ctx==='admin|rules')return ctx+'|'+S.rule+'|'+ordinal;return ctx+'|'+t108Clean(owner)+'|'+ordinal;}
function t108ColumnKind(field,label,values){if(field==='workloadTags')return 'tags';if(['remark','suite_name','suite_id','creator'].includes(field))return 'text';if(/时间|日期/.test(label)&&!/(TTFT|TPOT|E2E|时延|耗时)/i.test(label))return 'date';if(T108_NUM.has(field))return 'number';if(/版本|Case|ID|名称|方式|模式|策略|路径|状态|类型|模型|设备|硬件|场景|数据集|优先级|来源|机制|发布批次/.test(label))return /名称|来源|说明|原因|文件|备注|参数|并行策略/.test(label)?'text':'multi';
 const a=values.filter(v=>!t108Missing(v));if(a.length&&a.every(v=>t108Num(v)!==null))return 'number';if(/吞吐|并发|请求数|Token|卡数|次数|步长|SLO率|成功率|QPS|TTFT|TPOT|Prefix|复用率|缓存率|Seed|速率/i.test(label)&&!/[\/]/.test(label)&&a.every(v=>t108Num(v)!==null))return 'number';return /备注|说明|原因|参数|文件/.test(label)?'text':'multi';}
function t108ExtraFields(row,col){const s=t108Suite(row);if(s){let a=row.hasAttribute('data-suite-covered')?{covered:Number(row.dataset.suiteCovered),runs:Number(row.dataset.suiteRuns),pub:Number(row.dataset.suitePub)}:['covered','runs','pub'].includes(col)?suiteState(s):{};const map={model:s.profile.model,device:s.profile.device,cards:s.profile.cards,covered:a.covered,runs:a.runs,pub:a.pub,name:s.name,id:s.id,version:s.profile.version,created:createdTime9(s.created),mode:s.profile.mode==='fixed'?'固定负载':'固定SLO',remark:s.remark??'',suiteSearch:[s.name,s.id,s.profile.model,s.profile.device,s.profile.version,s.remark].join(' ')};return map[col];}return undefined;}
function t108Record(row){try{return JSON.parse(row.dataset.t108Record||'{}');}catch(_){return {};}}
function t108Get(info,row,key){if(info.paged||([T108_SEQ_INPUT,T108_SEQ_OUTPUT].includes(key)&&info.t.classList.contains('b7table'))){const r=info.byKey.get(row.dataset.t108Row);if(r)return t108BaseValue(r,key);}if(key.startsWith('sub:')){const k=key.slice(4),s=t108ExtraFields(row,k);if(s!==undefined)return s;const p=info.subs.get(key);if(p){const cell=row.cells[p.index],v=t108Raw(cell);if(p.part!=null)return String(v??'').split(/\s*\/\s*/)[p.part]??null;}const m=k.match(/^part:(.+):(\d+)$/),raw=t108Record(row);if(m&&Object.hasOwn(raw,m[1]))return String(raw[m[1]]??'').split(/\s*\/\s*/)[Number(m[2])]??null;return null;}
 const i=info.fields.findIndex(c=>c.key===key);if(i<0)return t108Record(row)[key];const f=info.fields[i];if(f.key==='remark'){const s=t108Suite(row);return s?.remark??'';}if(row.dataset.t108Row){const r=info.byKey.get(row.dataset.t108Row);if(r&&row.cells[i]?.closest('.b7table'))return t108BaseValue(r,key);}return t108Raw(row.cells[i]);}
function t108Options(info,key){if(info.controlled)return dualTableOptions(info.controlled,key);if(info.paged)return info.all.map(r=>t108BaseValue(r,key));return info.rows.map(r=>t108Get(info,r,key));}
function t108Subfields(info){
 const hasSuite = info.id.includes('|suite-list') || info.rows.some(r=>t108Suite(r));
 for(const f of info.fields){let arr=[];
 if(hasSuite){if(f.label==='模型 / 设备')arr=[['model','模型','multi'],['device','设备','multi'],['cards','卡数','number']];if(f.label==='覆盖 / Run / 已发布')arr=[['covered','覆盖','number'],['runs','Run','number'],['pub','已发布','number']];if(f.key==='suite_name'&&!LC_ADMIN)arr=[['name','测试套名称','text'],['id','测试套ID','text'],['suiteSearch','跨字段（含备注）','text']];}
 if(f.key==='defaultNCR')arr=[['part:defaultNCR:0','请求数 N','number',0],['part:defaultNCR:1','最大并发 C','number',1],['part:defaultNCR:2','请求速率 R','number',2]];
 if(f.key==='seq'&&(info.compact||info.t.classList.contains('b7table')))arr=[['part:seq:0','输入长度','number',0],['part:seq:1','输出长度','number',1]];
 if(!arr.length&&!info.paged&&/^(输入\s*\/\s*输出|请求数\s*\/\s*并发|计划请求数\s*\/\s*并发|P\s*\/\s*D卡数|P\s*\/\s*D实例|有效\s*\/\s*异常\s*\/\s*重复|卡TTFT\s*\/\s*卡TPOT)/.test(f.label)){let parts=f.label.split('/');arr=parts.map((s,i)=>['part:'+f.key+':'+i,t108Clean(s),'number',i]);}
 for(const [k,label,kind,part] of arr){let key='sub:'+k;info.subs.set(key,{key,label,kind,index:f.index,part});f.subs.push(key);}
 }}
function t108Header(th,f,info){if(!info.filterable||f.action||f.select)return;
 const b=document.createElement('button');b.type='button';b.className='t108-filter';b.dataset.t108Filter=f.key;b.title='筛选 '+f.label;b.setAttribute('aria-label','筛选 '+f.label);b.setAttribute('aria-haspopup','dialog');b.setAttribute('aria-expanded','false');b.innerHTML='<svg aria-hidden="true" viewBox="0 0 16 16" width="12" height="12"><path d="M2 3h12L9.5 8v4l-3 1V8z" fill="none" stroke="currentColor" stroke-width="1.4" stroke-linejoin="round"/></svg>';th.append(b);}
function t108CellTitles(info) {
 const {rows, fields} = info;
 for(const row of rows)for(const f of fields){const td=row.cells[f.index];if(!f.select&&!f.action&&td&&!td.title&&!td.querySelector('input,select,textarea'))td.title=String(t108Get(info,row,f.key)??'');}
}

// Only replace cells whose rendered value or controls differ. This keeps identical
// columns, the scroll container and the enhanced header in the live document.
function t108PageBody(body, html) {
 const next = document.createElement('tbody');
 next.innerHTML = html;
 if (body.rows.length !== next.rows.length) {
   body.replaceChildren(...next.rows);
   return;
 }
 const rows = Array.from(next.rows);
 for (let i = 0; i < rows.length; i++) {
   const old = body.rows[i], row = rows[i];
   if (old.cells.length !== row.cells.length || !old.hasAttribute('data-t108-row')) {
     old.replaceWith(row);
     continue;
   }
   const incoming = Array.from(row.cells);
   for (let j = 0; j < incoming.length; j++) {
     const cell = old.cells[j];
     if (!cell.isEqualNode(incoming[j])) cell.replaceWith(incoming[j]);
   }
   old.dataset.t108Row = row.dataset.t108Row;
   if (old.className !== row.className) old.className = row.className;
 }
}

function t108TurnPage(button, compare) {
 const id = compare ? 'baseline-compare' : 'baseline-query';
 const info = t108TableSet.get(id);
 const pager = button.closest('.b7pager');
 const prefix = compare ? 'cmp-' : '';
 const prev = pager?.querySelector('[data-b7="' + prefix + 'prev"]');
 const next = pager?.querySelector('[data-b7="' + prefix + 'next"]');
 const label = pager?.querySelector('span');
 // Never skip the ordinary click-time freshness check. Changes of scope, drawer,
 // column sizing or view need the normal rebuild and natural width measurement.
 if (!info?.pageScope || !info.t.isConnected || !info.root.contains(button) ||
     !prev || !next || !label || !info.t.tBodies[0] || !V7_CACHE ||
     S.view !== (compare ? 'compare' : 'history') || LC_ADMIN ||
     (LAB_SHARED.guest && !LAB_SHARED.canValidateMemberSnapshot()) ||
     ui104Reset || ui104Last !== ui104Context() || t108Drag || t108Rendering ||
     $('overlay').classList.contains('open') || Object.keys(t108Widths(info)).length) return false;

 // The query revalidates v7Scope. A replaced snapshot (even with equal row
 // counts) needs fresh table options, references, counts and charts as well.
 const filtered = compare ? v7cmpRows() : v7queryRows();
 if (V7_SCOPE !== info.pageScope) return false;
 const {page, pages, rows} = v7Page(filtered, compare);
 const columns = compare ? V7_COMPARE_FIELDS : V7FIELDS;
 const html = v7tableBody(rows, columns, compare, !compare);
 t108CloseMenu();
 t108PageBody(info.t.tBodies[0], html);
 info.rows = t108Rows(info.t);
 t108CellTitles(info);
 label.textContent = (compare ? '' : '第 ') + page + ' / ' + pages + ' 页';
 prev.disabled = page <= 1;
 next.disabled = page >= pages;
 // The full-render observer watches #content, not individual rows.
 window.labAI?.syncPage?.();
 return true;
}

function t108Attach(t,root,ordinal){t108AddRemarks(t);const h=t.tHead.rows[0];let id=t108Ident(t,root,ordinal);const scopeMap=root.id==='drawerbody'?t108DrawerSet:t108TableSet;if(scopeMap.has(id))id+='|'+[...h.cells].map(t108Title).sort().join('|');t.dataset.t108Id=id;let rows=t108Rows(t),paged=id==='baseline-query'||id==='baseline-compare',all=paged?(id==='baseline-query'?t108Q0():t108C0()):[],byKey=new Map((paged?all:t.classList.contains('b7table')?v7rows():[]).map(r=>[r.key,r]));
 const seen=new Map(),fields=[...h.cells].map((th,index)=>{const label=t108Title(th),suiteKeys={'测试套名称 / ID':'suite_name','测试套':'suite_name','测试路径':'route','路径':'route','模型 / 设备':'model_device','软件版本':'engine_version','创建时间 ↓北京时间':'created','创建时间':'created','策略':'strategy','设计用例':'design_count','覆盖 / Run / 已发布':'coverage_counts','状态':'state','备注':'remark','用例':'design_count','Run':'run_count','已发布':'published_count'},base=th.dataset.t108Field||(id.includes('suite-list')?suiteKeys[label]:null)||label,occ=seen.get(base)||0;seen.set(base,occ+1);const key=base+(occ?'#'+occ:''),select=/^(选择|选|治理选择|发布选择)$/.test(label)||!!th.querySelector('input[type=checkbox]'),action=th.hasAttribute('data-t108-action')||/^(操作|详情|对比|特性开关)$/.test(label)||base==='features';th.dataset.t108Field=key;return {key,label,index,select,action,subs:[],kind:'multi'};});
 const info={t,h,id,fields,rows,paged,all,byKey,subs:new Map(),root,controlled:t.dataset.dualTable,compact:t.hasAttribute('data-t108-compact'),filterable:t108BusinessTable(t,root)};t108Contexts.set(t,info);(root.id==='drawerbody'?t108DrawerSet:t108TableSet).set(id,info);t108Subfields(info);
 for(const f of fields){f.kind=info.controlled?(h.cells[f.index].dataset.dualKind==='n'?'number':'multi'):t108ColumnKind(f.key,f.label,t108Options(info,f.key));if(!t.dataset.t108Enhanced){let th=h.cells[f.index];t108Header(th,f,info);if(!f.select){const grip=document.createElement('span');grip.className='t108-resize';grip.dataset.t108Resize=f.key;grip.tabIndex=0;grip.setAttribute('role','separator');grip.setAttribute('aria-orientation','vertical');grip.setAttribute('aria-label','调整 '+f.label+' 列宽');grip.title='拖动调整列宽；双击自动适配；方向键微调';th.append(grip);}}}
 t108CellTitles(info);
 t.classList.add('t108-table');t.dataset.t108Enhanced='1';const wrap=t.closest('.tablewrap,.editwrap,.b7scroll,.scroll-x')||t.parentElement;info.wrap=wrap;wrap.classList.add('t108-wrap');
 const toolbar=wrap.previousElementSibling;
 if(toolbar?.hasAttribute('data-t108-toolbar')){
   toolbar.dataset.t108Bar=id;
   info.bar=toolbar;
 }else if(!toolbar?.classList.contains('t108-bar')||toolbar?.dataset.t108Bar!==id){let bar=document.createElement('div');bar.className='t108-bar';bar.dataset.t108Bar=id;bar.innerHTML='<span class="t108-count"></span><span class="t108-chips"></span><button type="button" data-t108-clear>清除列筛选</button><button type="button" data-t108-widthreset>恢复列宽</button>';if(!info.filterable)bar.querySelector('[data-t108-clear]').hidden=true;wrap.before(bar);info.bar=bar;}else info.bar=wrap.previousElementSibling;
 // Widths must survive changes in visible fields; measure original natural layout before applying colgroup.
 if (Object.keys(t108Widths(info)).length && t.getBoundingClientRect().width > 0) t108ApplyWidths(info);
 if (paged) info.pageScope = V7_SCOPE;
 t108FilterRows(info);
}
function t108SetPointRules(rules){
 t108Prefs.filters[T108_POINTS_ID]=rules;
 t108Save();
 render();
 const wrap=$('case-points')?.querySelector('.tablewrap');
 if(wrap){wrap.scrollTop=0;wrap.scrollLeft=0;}
 $('case-points')?.scrollIntoView({block:'nearest'});
}
function t108FilterRelatedCases(id){
 t108SetPointRules({workloadId:{kind:'multi',values:[id]}});
}
function t108PointRecoveryButton(){
 return t108Prefs.pointPresets.length?'<button type="button" data-t108-point-recovery>恢复旧筛选</button>':'';
}
function t108PointRecovery(){
 const table=t108TableSet.get(T108_POINTS_ID);
 const preferred=t108Rules(T108_POINTS_ID).workloadId?.values;
 const loads=displayWorkloads().filter(w=>!workloadCatalogView().disabled.has(workloadKey(w)));
 const options=loads.map(w=>{
   const key=workloadKey(w),selected=preferred?.length===1&&preferred[0]===key;
   return `<option value="${esc(key)}" ${selected?'selected':''}>${esc(key+' · '+w['名称'])}</option>`;
 });
 const presets=t108Prefs.pointPresets.map((preset,index)=>{
   const label=Object.entries(preset.rules).map(([key,rule])=>{
     const field=table?.fields.find(f=>f.key===key);
     return (field?.label||key)+' '+t108RuleSummary(table,key,rule);
   }).join('，');
   return `<option value="${index}">${esc(label+'（旧列表 '+preset.shown+' / '+preset.total+'）')}</option>`;
 });
 openDrawer('恢复旧筛选','选择本次要应用条件的基础负载。',`
   <div class="field"><label for="t108-recover-load">基础负载</label>
     <select id="t108-recover-load"><option value="">请选择</option>${options.join('')}</select></div>
   <div class="field"><label for="t108-recover-rules">旧版列条件</label>
     <select id="t108-recover-rules">${presets.join('')}</select></div>`,
   '<button data-action="close-drawer">取消</button><button class="primary" data-t108-point-apply>应用旧筛选</button>');
}
function t108ApplyPointRecovery(){
 const id=$('t108-recover-load')?.value;
 const preset=t108Prefs.pointPresets[Number($('t108-recover-rules')?.value)];
 if(!id||!preset||!catalogCases().some(c=>workloadKey(c)===id)){
   toast('请选择可用的基础负载与旧版列条件');return;
 }
 if(!t108Matches(id,preset.rules.workloadId)){toast('该筛选设有其他负载条件，请核对');return;}
 closeDrawer();
 t108SetPointRules({...preset.rules,workloadId:{kind:'multi',values:[id]}});
}
function t108RuleSummary(info,key,f){
  if(t108LengthField(info,key))return t108LengthSummary(f);
  if(f.blank==='na')return '不适用';
  if(f.kind==='tags')return f.blank==='empty'?'未打标签':f.values.join(f.match==='all'?' + ':'、');
  if(f.blank==='empty')return '空白';
  if(f.blank==='nonempty')return '非空白';
  if(f.kind==='multi'){
    const label=key==='seq'&&info.t.classList.contains('b7table')?t108PairLabel:v=>v||'空白';
    return f.values.length?f.values.map(label).join('、'):'无选项';
  }
  if(f.kind==='text')return f.q||'非空白';
  return [f.min||'不限',f.max||'不限'].join('～');
}
function t108DataRows(info){return info.paged?(info.id==='baseline-query'?v7queryRows():v7cmpRows()):t108Visible(info.t);}
function t108FilterRows(info){const filters=info.filterable?t108Rules(info.id):{};if(!info.paged&&!info.controlled){for(const r of info.rows)r.hidden=r.dataset.wlHit==='no'||!Object.entries(filters).every(([k,f])=>{const v=t108Get(info,r,k);if(!info.fields.some(x=>x.key===k)&&!info.subs.has(k)&&!Object.hasOwn(t108Record(r),k)&&!k.startsWith('sub:part:'))return false;return t108Matches(v,f);});let empty=info.t.querySelector('tr.t108-empty');if(info.rows.length&&!t108Visible(info.t).length){if(!empty){empty=document.createElement('tr');empty.className='t108-empty';let td=document.createElement('td');td.colSpan=info.fields.length;td.textContent=info.id.endsWith('|standard-source')&&wlOnlySelected&&!W.selected.length?'当前没有已选用例，可取消「仅看已选」后继续选择。':'列筛选无匹配记录';empty.append(td);info.t.tBodies[0].append(empty);}}else empty?.remove();}
 const active=Object.keys(filters);for(const f of info.fields){const b=info.h.cells[f.index].querySelector('.t108-filter');if(b){const on=active.includes(f.key)||f.subs.some(k=>active.includes(k));b.classList.toggle('on',on);b.setAttribute('aria-pressed',String(on));}}
 const bar=info.bar;if(bar){const total=info.paged?info.all.length:info.rows.length,n=info.paged?t108DataRows(info).length:t108Visible(info.t).length;
  const report=info.id.startsWith('baseline-report|')||info.id.startsWith('versions|')||info.id.startsWith('hardware|');
  const scope=report?' · 明细筛选只影响本表，上方图表'+(LAB_SHARED.guest?'不变':'和顶部 CSV 不变'):'';
  bar.querySelector('.t108-count').textContent=`显示 ${n} / ${total} 条${info.paged?'（全量）':scope}`;
  bar.querySelector('.t108-chips').replaceChildren(...active.map(k=>{
    const label=info.fields.find(x=>x.key===k)?.label||info.subs.get(k)?.label||
      (info.id===T108_UNIFIED_SOURCE_ID&&k===T108_SOURCE_TARGET_PAIR?'旧版时延组合':
        '隐藏列 '+([...compactCols,...fullCols].find(c=>c[0]===k)?.[1]||k));
    const b=document.createElement('button');
    b.type='button';b.className='t108-chip';b.dataset.t108Remove=k;
    b.title=b.textContent=label+'：'+t108RuleSummary(info,k,filters[k])+' ×';
    return b;
  }));
  const clear=bar.querySelector('[data-t108-clear]'),width=bar.querySelector('[data-t108-widthreset]');
  clear.disabled=!active.length;
  width.disabled=!Object.keys(t108Prefs.widths[info.id]||{}).length;
  if(info.compact){clear.hidden=clear.disabled;width.hidden=width.disabled;}
  t108LengthEmpty(info,filters,n);
 }
 // Change actual bulk selection targets, not merely the visual rows. Explicit scope is the current visible filtered rows.
 if(info.root.id==='content'&&!info.controlled)t108UpdateSelections(info);
}
function t108UpdateSelections(info){const vis=t108Visible(info.t),inputs=(s)=>vis.flatMap(r=>[...r.querySelectorAll(s)]),all=(s)=>info.rows.flatMap(r=>[...r.querySelectorAll(s)]);
 const visLC=new Set(inputs('input[data-lc-select]').map(e=>e.dataset.lcSelect));if(all('input[data-lc-select]').length||info.id.includes('suite-list')){
  const before=lcSelected.size;
  for(const k of [...lcSelected])if(!visLC.has(k))lcSelected.delete(k);
  if(info.compact&&info.id.endsWith('|suite-list')){
    const bar=info.bar,selected=bar.querySelector('[data-suite-selected]'),clear=bar.querySelector('[data-lc="clear-selection"]');
    if(selected)selected.textContent=`已选 ${lcSelected.size}`;
    if(clear)clear.disabled=!lcSelected.size;
    if(before>lcSelected.size)toast(`已取消 ${before-lcSelected.size} 个被筛选隐藏的测试套勾选`);
  }
  const sec=info.t.closest('section');if(sec){for(const b of sec.querySelectorAll('button[data-lc="select-all"]')){b.dataset.key=[...visLC].join(',');b.disabled=!visLC.size;}for(const b of sec.querySelectorAll('button[data-lc="delete-selected-suite"],button[data-lc="delete-selected-run"],button[data-lc="withdraw-selected"],button[data-lc="deletepub-selected"],button[data-lc="classify-selected"]')){b.textContent=({'delete-selected-suite':'批量删除测试套','delete-selected-run':'批量删除结果','withdraw-selected':'批量撤销发布','deletepub-selected':'批量删除发布','classify-selected':'批量确认为已有基线'})[b.dataset.lc]+`（${lcSelected.size}）`;b.disabled=!lcSelected.size;}for(const s of sec.querySelectorAll('.lc-actions span.muted'))if(s.textContent.startsWith('已选'))s.textContent=`已选 ${lcSelected.size} 条`;}
  all('input[data-lc-select]').forEach(e=>e.checked=lcSelected.has(e.dataset.lcSelect));}
 if(info.t.classList.contains('resulttable')&&S.view==='resultDetail'){const ids=new Set(inputs('input[data-v6c="result"]').map(e=>e.dataset.key));for(const k of [...resultSelected])if(!ids.has(k))resultSelected.delete(k);all('input[data-v6c="result"]').forEach(e=>e.checked=resultSelected.has(e.dataset.key));const master=info.h.querySelector('[data-v6c="result-all"]');if(master){master.checked=ids.size>0&&[...ids].every(k=>resultSelected.has(k));master.disabled=!ids.size;}const footer=info.t.closest('section')?.querySelector('.footerrow span');if(footer&&t108Active(info.id))footer.textContent=`已选 ${resultSelected.size} 条；未选时仅发布当前筛选中可发布的基线。`;if(t108Active(info.id)){for(const b of document.querySelectorAll('#content button[data-v6=publish]'))b.disabled=!ids.size;}}
 if(info.id.includes('|run-editor')){const set=new Set(inputs('input[data-v6c="exec"]').map(e=>Number(e.dataset.key)));if(t108Active(info.id))W.sel=W.sel.filter(k=>set.has(k));all('input[data-v6c="exec"]').forEach(e=>e.checked=W.sel.includes(Number(e.dataset.key)));const bar=info.wrap.previousElementSibling;const count=document.querySelector('#content .wizardbody .row .pill');if(count&&/^已选/.test(count.textContent))count.textContent='已选 '+W.sel.length;for(const b of document.querySelectorAll('#content [data-v6="row-copy"],#content [data-v6="row-delete"],#content [data-v6="bulk"],#content [data-v6="conf109"]'))b.disabled=!W.sel.length;}
 if(info.id.endsWith('|standard-source'))syncSourceSelection104();
 if(LC_ADMIN&&lcAdminTab==='matrix'&&info.h.querySelector('[data-action="select-all"]')&&t108Active(info.id)){const ids=new Set(inputs('input[type=checkbox][data-key]').map(e=>e.dataset.key));for(const k of [...S.selected])if(!ids.has(k))S.selected.delete(k);all('input[type=checkbox][data-key]').forEach(e=>e.checked=S.selected.has(e.dataset.key));const master=info.h.querySelector('[data-action="select-all"]');master.checked=ids.size>0&&[...ids].every(k=>S.selected.has(k));master.disabled=!ids.size;}
}
function t108FindMain(test){return [...t108TableSet.values()].find(test);}
// Prevent publish-all from bypassing the visible result scope; preserve original eligibility checks.
const t108Eligible0=lcPublishedEligible;lcPublishedEligible=function(s){const a=t108Eligible0(s),i=t108FindMain(x=>x.t.classList.contains('resulttable'));if(t108Rendering||!i||!t108Active(i.id)||S.view!=='resultDetail'||s.id!==selectedSuite)return a;const ids=new Set(t108Visible(i.t).flatMap(r=>[...r.querySelectorAll('input[data-v6c="result"]')].map(e=>e.dataset.key)));return a.filter(r=>ids.has(r.id));};
function t108FilteredResultRows(s){let rows=resultsFor(s);const info=t108FindMain(x=>x.t.classList.contains('resulttable'));if(S.view!=='resultDetail'||!info||!t108Active(info.id)||s.id!==selectedSuite)return rows;const ids=new Set(t108Visible(info.t).map(r=>r.querySelector('button[data-v6="run6"]')?.dataset.key).filter(Boolean));return rows.filter(r=>ids.has(r.id));}
// Matrix export and default plan use the same filtered rows as the table. Standard export is explicitly full library.
const t108Matrix0=matrixRows;matrixRows=function(){let rs=t108Matrix0(),i=t108FindMain(x=>x.h.querySelector('[data-action="select-all"]'));if(t108Rendering||!i||!t108Active(i.id)||lcAdminTab!=='matrix')return rs;let ids=new Set(t108Visible(i.t).map(r=>r.querySelector('button[data-action="matrix-detail"]')?.dataset.key));return rs.filter(r=>ids.has(rowKey(r)));};
function t108CloseMenu(restoreFocus=false){
 const current=t108Menu;
 current?.resize?.disconnect();
 current?.node.remove();
 current?.button.setAttribute('aria-expanded','false');
 t108Menu=null;
 if(restoreFocus===true)current?.button.focus({preventScroll:true});
}
function t108Clear(id,renderNow=true){delete t108Prefs.filters[id];t108Save();if(renderNow)render();}
function t108ApplyRule(info,key,rule){const focus=info.compact?t108Menu?.button?.dataset.t108Filter:null;let map=t108Prefs.filters[info.id]||{};if(rule)map[key]=rule;else delete map[key];if(Object.keys(map).length)t108Prefs.filters[info.id]=map;else delete t108Prefs.filters[info.id];if(info.controlled==='work')dual.page=1;if(info.paged){if(info.id==='baseline-query')B7.page=1;else{B7.cmpPage=1;const eligible=new Set(v7cmpRows().map(r=>r.key));for(const k of [...B7.picked])if(!eligible.has(k))B7.picked.delete(k);}}t108Save();t108CloseMenu();if(info.root.id==='drawerbody'){t108FilterRows(info);}else if(info.paged)v7refresh();else render();
 if(focus)t108TableSet.get(info.id)?.h.querySelector(`[data-t108-filter="${CSS.escape(focus)}"]`)?.focus({preventScroll:true});
}
function t108TagsMenu(info,key,menu,old){
 const candidates=info.rows.filter(row=>row.dataset.wlHit!=='no'&&Object.entries(t108Rules(info.id)).every(([field,rule])=>
   field===key||t108Matches(t108Get(info,row,field),rule)));
 const counts=new Map();
 let untagged=0;
 for(const row of candidates){
   const tags=t108Get(info,row,key)||[];
   if(!tags.length)untagged++;
   for(const tag of tags)counts.set(tag,(counts.get(tag)||0)+1);
 }
 const options=[...new Set([...t108Options(info,key).flat(),...(old.values||[])])];
 const selected=new Set(old.values||[]);
 let blank=old.blank==='empty';
 const panel=document.createElement('div');
 panel.className='t108-tag-menu';
 panel.innerHTML=`<input type="search" aria-label="搜索场景标签" placeholder="搜索场景标签">
   <label class="t108-tag-mode">多标签匹配
     <select aria-label="多标签匹配方式"><option value="any">匹配任一</option><option value="all">同时满足</option></select>
   </label><div class="t108-options"></div>
   <div class="t108-pop-foot"><button type="button">清除本字段</button><button type="button">取消</button><button type="button" class="primary">应用</button></div>`;
 const search=panel.querySelector('input'),mode=panel.querySelector('select'),box=panel.querySelector('.t108-options');
 const [clear,cancel,apply]=panel.querySelectorAll('button');
 mode.value=old.match==='all'?'all':'any';
 function paint(){
   const query=wlFold(search.value.trim());
   const labels=[null,...options].filter(tag=>wlFold(tag??'未打标签').includes(query));
   box.replaceChildren(...labels.map((tag,index)=>{
     const line=document.createElement('label'),check=document.createElement('input'),count=document.createElement('small');
     check.type='checkbox';check.checked=tag===null?blank:selected.has(tag);
     check.setAttribute('aria-label',tag??'未打标签');
     check.onchange=()=>{
       if(tag===null){blank=check.checked;if(blank)selected.clear();}
       else if(check.checked){blank=false;selected.add(tag);}
       else selected.delete(tag);
       paint();
       box.querySelectorAll('input')[index]?.focus({preventScroll:true});
     };
     count.textContent=tag===null?untagged:(counts.get(tag)||0);
     count.title='匹配行数';count.className='t108-option-count';
     line.append(check,tag??'未打标签',count);
     return line;
   }));
   if(!labels.length)box.textContent='没有匹配的标签';
 }
 search.oninput=paint;
 clear.onclick=()=>t108ApplyRule(info,key,null);
 cancel.onclick=()=>t108CloseMenu(true);
 apply.onclick=()=>t108ApplyRule(info,key,blank||selected.size?{kind:'tags',blank:blank?'empty':'',match:mode.value,values:[...selected]}:null);
 menu.append(panel);paint();
}
function t108MenuOpen(info,f,button){
 if(t108Menu?.button===button){t108CloseMenu(true);return;}
 t108CloseMenu();const menu=document.createElement('div');menu.className='t108-pop';menu.setAttribute('role','dialog');menu.setAttribute('aria-label','列筛选 '+f.label);document.body.append(menu);let key=f.key;
 const sub=f.subs.map(k=>info.subs.get(k)),choices=[{key:f.key,label:f.label,kind:f.kind},...sub];const existing=choices.find(c=>t108Rules(info.id)[c.key]);if(existing)key=existing.key;
 const rect=button.getBoundingClientRect();
 menu.style.left=Math.max(8,Math.min(rect.left,innerWidth-326))+'px';
 menu.style.top=Math.max(8,Math.min(rect.bottom+4,innerHeight-365))+'px';
 t108Menu={node:menu,button,info};
 button.setAttribute('aria-expanded','true');
 if(info.compact||t108LengthField(info,key)||(f.key==='seq'&&info.t.classList.contains('b7table'))){
   // A longer value list can replace a short range panel while the menu is open.
   const resize=new ResizeObserver(()=>{
     const anchored=button.getBoundingClientRect().bottom+4;
      menu.style.top=Math.max(8,Math.min(info.compact?anchored:parseFloat(menu.style.top),innerHeight-menu.offsetHeight-8))+'px';
   });
   resize.observe(menu);
   t108Menu.resize=resize;
 }
 function body(){
   const item=choices.find(x=>x.key===key),old=t108Rules(info.id)[key]||{};
   const opts=[...new Set(t108Options(info,key).map(t108Text))];
   if(key!=='workloadId')opts.sort((a,b)=>a.localeCompare(b,'zh-CN',{numeric:true}));
   const kind=item.kind==='multi'&&opts.length>500&&key!=='workloadId'?'text':item.kind;
   const selected=new Set((info.controlled||old.kind==='multi')&&Array.isArray(old.values)?old.values:info.compact?[]:opts);
   let search='';
 menu.classList.remove('t108-length-pop');menu.replaceChildren();const title=document.createElement('div');title.className='t108-pop-head';title.textContent='筛选 · '+f.label;menu.append(title);
 if(info.controlled){const group=document.createElement('div');group.className='t108-option-actions';for(const [dir,label] of [[1,'升序'],[-1,'降序']]){const b=document.createElement('button');b.type='button';b.textContent=label;b.onclick=()=>dualSetSort(info.controlled,key,dir);group.append(b);}menu.append(group);}
 if(sub.length){const sel=document.createElement('select');sel.setAttribute('aria-label','筛选子字段');for(const c of choices){const o=document.createElement('option');o.value=c.key;o.textContent=c.label;sel.append(o);}sel.value=key;sel.onchange=()=>{key=sel.value;body();};menu.append(sel);}
  if(kind==='tags'){t108TagsMenu(info,key,menu,old);return;}
   const blankSel=document.createElement('select');blankSel.setAttribute('aria-label','空值条件');
  const loadField=info.controlled || (info.paged && Object.hasOwn(BASELINE_LOAD_LABELS,key));
  const blankOptions=loadField?[['','全部'],['empty','仅未知'],['nonempty','仅有数值'],['na','仅不适用']]:
    [['','全部（含空值）'],['empty','仅空白'],['nonempty','仅非空白']];
  for(const [v,l] of blankOptions){const o=document.createElement('option');o.value=v;o.textContent=l;blankSel.append(o);}blankSel.value=old.blank||'';menu.append(blankSel);
 if(t108LengthField(info,key))return t108LengthMenu(info,key,menu,old,blankSel);
 const workloadNames=key==='workloadId'?new Map(workloadCatalogView().allWorkloads.map(w=>[workloadKey(w),w['名称']])):null;
  const optionLabel=v=>key==='seq'&&(info.compact||info.t.classList.contains('b7table'))?t108PairLabel(v):
    workloadNames?.get(v)?v+' · '+workloadNames.get(v):v;
 let q,lo,hi,renderOpts;
 if(kind==='multi'||(info.controlled&&kind==='number')){
  q=document.createElement('input');q.type='search';q.placeholder='搜索筛选值';q.setAttribute('aria-label','搜索筛选值');menu.append(q);
  const group=document.createElement('div');group.className='t108-option-actions';
  const all=document.createElement('button'),none=document.createElement('button');
  all.textContent='全选';none.textContent='清空';all.type=none.type='button';group.append(all,none);menu.append(group);
  const box=document.createElement('div');box.className='t108-options';menu.append(box);
  const searchable=v=>wlFold(key==='seq'?v.replace(/[\s,，]/g,''):v);
   const visibleOptions=()=>opts.filter(v=>searchable(optionLabel(v)||'空白').includes(search)||searchable(v).includes(search));
  renderOpts=()=>{
    box.replaceChildren();
    for(const v of visibleOptions()){
      const l=document.createElement('label'),c=document.createElement('input');
      c.type='checkbox';c.checked=selected.has(v);c.value=v;c.setAttribute('aria-label',optionLabel(v)||'空白');
      c.onchange=()=>{if(c.checked)selected.add(v);else selected.delete(v);};
      const sp=document.createElement('span');sp.textContent=optionLabel(v)||'（空白）';sp.title=v;l.append(c,sp);box.append(l);
    }
  };
  q.oninput=()=>{search=searchable(q.value.trim());renderOpts();};
  all.onclick=()=>{for(const v of visibleOptions())selected.add(v);renderOpts();};
  none.onclick=()=>{selected.clear();renderOpts();};
  renderOpts();
 }else if(kind==='text'){q=document.createElement('input');q.type='search';q.placeholder='包含关键词';q.setAttribute('aria-label','包含关键词');
   if(key==='sub:suiteSearch')q.placeholder='名称、ID、模型、设备、版本、备注';
   q.value=old.q||'';menu.append(q);}
 if(kind==='number'||kind==='date'){let group=document.createElement('div');group.className='t108-range';lo=document.createElement('input');hi=document.createElement('input');lo.type=hi.type=kind==='date'?'date':'number';if(kind==='number')lo.step=hi.step='any';lo.placeholder='最小值';hi.placeholder='最大值';lo.setAttribute('aria-label','下界');hi.setAttribute('aria-label','上界');lo.value=old.min??'';hi.value=old.max??'';group.append(lo,hi);menu.append(group);
   if(kind==='date'&&info.compact){const hint=document.createElement('small');hint.textContent='按北京时间，包含起止日期';menu.append(hint);}
  }
 const err=document.createElement('div');err.className='t108-error';menu.append(err);const foot=document.createElement('div');foot.className='t108-pop-foot';const clear=document.createElement('button'),cancel=document.createElement('button'),apply=document.createElement('button');clear.type=cancel.type=apply.type='button';clear.textContent='清除本字段';cancel.textContent='取消';apply.textContent='应用';apply.className='primary';foot.append(clear,cancel,apply);menu.append(foot);clear.onclick=()=>t108ApplyRule(info,key,null);cancel.onclick=t108CloseMenu;apply.onclick=()=>{let f={kind,blank:blankSel.value};if(kind==='multi'){f.values=[...selected];if((info.compact&&!selected.size||opts.every(v=>selected.has(v))&&selected.size===opts.length)&&!f.blank)f=null;}else if(kind==='text'){f.q=q.value.trim();if(!f.q&&!f.blank)f=null;}else{f.min=lo.value;f.max=hi.value;if(!lo.validity.valid||!hi.validity.valid){err.textContent='请输入有效的范围';return;}if((lo.value&&hi.value)&&(kind==='number'?Number(lo.value)>Number(hi.value):lo.value>hi.value)){err.textContent='下界不能大于上界';return;}if(info.controlled&&kind==='number'&&!(opts.every(v=>selected.has(v))&&selected.size===opts.length))f.values=[...selected];if(!lo.value&&!hi.value&&!f.blank&&!f.values)f=null;}t108ApplyRule(info,key,f);};
  if(kind==='text')q.onkeydown=e=>{if(e.key==='Enter'&&!e.isComposing){e.preventDefault();apply.click();}};
 }
 body();
 if(info.compact)menu.querySelector('input:not([type=checkbox]),select')?.focus({preventScroll:true});
}
function t108Widths(info){return t108Prefs.widths[info.id]||{};}
function t108Min(info,f){let th=info.h.cells[f.index];if(f.select)return Math.max(38,Math.ceil(th.scrollWidth));if(f.action){let w=Math.max(90,...info.rows.map(r=>{let b=r.cells[f.index]?.querySelector('.actions104');return b?b.scrollWidth+18:80;}));return Math.min(700,w);}if(info.t.closest('.editwrap'))return 84;return f.key==='remark'?120:70;}
function t108Measure(info){return info.fields.map(f=>Math.ceil(info.h.cells[f.index].getBoundingClientRect().width)||120);}
function t108ApplyWidths(info,forced=false){let pref=t108Widths(info);if(!Object.keys(pref).length&&!forced){return;}if(!info.originalWidths)info.originalWidths=t108Measure(info);let cols=info.fields.map((f,i)=>{const min=t108Min(info,f),requested=Number(pref[f.key]);return Number.isFinite(requested)&&requested>0?Math.max(min,Math.min(1200,requested)):Math.max(min,info.originalWidths[i]||120);});let cg=info.t.querySelector(':scope>colgroup.t108-cols');if(!cg){cg=document.createElement('colgroup');cg.className='t108-cols';info.t.insertBefore(cg,info.t.firstChild);}cg.replaceChildren(...cols.map(w=>{const c=document.createElement('col');c.style.width=w+'px';return c;}));info.t.classList.add('t108-sized');info.t.style.setProperty('width',cols.reduce((a,b)=>a+b,0)+'px','important');info.t.style.setProperty('min-width','0','important');info.t.style.setProperty('table-layout','fixed','important');info.fields.forEach((f,i)=>{let th=info.h.cells[i];th.style.setProperty('width',cols[i]+'px','important');th.style.setProperty('min-width','0','important');th.style.setProperty('max-width','none','important');});}
function t108SetWidth(info,key,w,save=true){const f=info.fields.find(x=>x.key===key);if(!f)return;if(!info.originalWidths)info.originalWidths=t108Measure(info);const val=Math.round(Math.max(t108Min(info,f),Math.min(1200,w)));(t108Prefs.widths[info.id]??={})[key]=val;t108ApplyWidths(info,true);if(save){t108Save();const reset=info.bar.querySelector('[data-t108-widthreset]');reset.disabled=false;reset.hidden=false;}}
function t108AutoWidth(info,key){const f=info.fields.find(x=>x.key===key);if(!f)return;const canvas=document.createElement('canvas'),ctx=canvas.getContext('2d');ctx.font=getComputedStyle(info.h.cells[f.index]).font||'12px sans-serif';let w=Math.max(ctx.measureText(f.label).width+45,...info.rows.map(r=>{const cell=r.cells[f.index],t=cell.querySelector('.t108-note-edit')?.textContent||t108Raw(cell);return Math.max(...String(t??'').split('\n').map(v=>ctx.measureText(v).width))+26;}));t108SetWidth(info,key,Math.min(680,w));}
function t108RestoreWidth(info){delete t108Prefs.widths[info.id];t108Save();if(info.root.id==='drawerbody'){// reset current DOM without replacing the active drawer
 info.t.querySelector(':scope>colgroup.t108-cols')?.remove();info.t.classList.remove('t108-sized');info.t.style.removeProperty('width');info.t.style.removeProperty('min-width');info.t.style.removeProperty('table-layout');for(const th of info.h.cells)for(const k of ['width','min-width','max-width'])th.style.removeProperty(k);info.originalWidths=null;info.bar.querySelector('[data-t108-widthreset]').disabled=true;
 }else render();}
function t108RenderRoot(root){if(!root)return;const map=root.id==='drawerbody'?t108DrawerSet:t108TableSet;map.clear();const groups=new Map();for(const t of root.querySelectorAll('table:not([data-t108-static])')){const head=t.tHead?.rows[0];if(!head||head.cells.length<2||t.tHead.rows.length!==1||[...head.cells].some(c=>c.colSpan>1||c.rowSpan>1))continue;let k=[...t.tHead.rows[0].cells].map(t108Title).join('|'),i=groups.get(k)||0;groups.set(k,i+1);t108Attach(t,root,i);}}
function t108LookupBar(el){const id=el.closest('.t108-bar')?.dataset.t108Bar;return t108DrawerSet.get(id)||t108TableSet.get(id);}
const t108Render0=render;render=function(){t108CloseMenu();const snap=ui104Capture(),same=ui104Last===ui104Context()&&!ui104Reset;t108Rendering=true;try{t108Render0();t108RenderRoot($('content'));ui104Restore(same,snap);}finally{t108Rendering=false;}};
const t108Drawer0=openDrawer;openDrawer=function(...args){t108CloseMenu();t108Drawer0(...args);t108RenderRoot($('drawerbody'));};
const t108Close0=closeDrawer;closeDrawer=function(...args){t108CloseMenu();t108DrawerSet.clear();return t108Close0(...args);};
// Independent management metadata. Do not touch config profile, rows, version, snapshots or metrics.
function t108EditRemark(id){const s=suiteOf(id);if(!s)return;const old=s.remark??'';openDrawer('编辑测试套备注',s.id+' · '+s.name,note('修改测试套备注不会影响测试配置及结果。')+`<div class="field"><label for="t108-remark-value">备注（最多500字）</label><textarea id="t108-remark-value" rows="4" maxlength="500" class="finput">${esc(old)}</textarea><span id="t108-remark-count" class="muted">${old.length}/500</span></div>`,`<button data-action="close-drawer">取消</button><button class="primary" data-t108-save-remark="${esc(id)}">保存备注</button>`);}
function t108SaveRemark(id){const s=suiteOf(id),e=$('t108-remark-value');if(!s||!e)return;let text=e.value.trim();if(text.length>500){toast('备注最多500字');return;}try{if(!lcStorageOK)throw Error('备注未保存。请保留输入并检查工作区连接。');if((s.remark??'')===text){closeDrawer();return;}const fp=configFingerprint105(s),before=s.remark??'';lcTransaction(()=>{const cur=suiteOf(id);if(!cur)throw Error('测试套不存在');cur.remark=text;cur.remarkUpdatedAt=isoNow();if(configFingerprint105(cur)!==fp)throw Error('检测到测试配置变化，请核对当前版本后再保存');lcAudit('修改测试套备注',[id],'业务备注更新',{before,after:text});});closeDrawer();render();toast('备注已保存，测试配置未改变');}catch(e){toast(e.code==='SAVE_UNKNOWN'||e instanceof DOMException?'保存状态待确认，请保留输入并核对最新备注。'+(e.requestId||''):e.message);}}
// Capture before ordinary event handlers so filter / resizing controls never sort or mutate data accidentally.
document.addEventListener('click',e=>{
 const b=e.target.closest('button');if(!b){if(t108Menu&&!t108Menu.node.contains(e.target)&&!e.target.closest('.t108-resize'))t108CloseMenu();return;}
 const stop=()=>{e.preventDefault();e.stopImmediatePropagation();};
 if(b.hasAttribute('data-t108-point-recovery')){stop();t108PointRecovery();return;}
 if(b.hasAttribute('data-t108-point-apply')){stop();t108ApplyPointRecovery();return;}
 if(b.dataset.t108Filter!==undefined){stop();const i=t108Contexts.get(b.closest('table')),f=i?.fields.find(x=>x.key===b.dataset.t108Filter);if(i&&f)t108MenuOpen(i,f,b);return;}
 if(b.hasAttribute('data-t108-clear')||b.hasAttribute('data-t108-widthreset')||b.hasAttribute('data-t108-remove')){stop();const i=t108LookupBar(b);if(!i)return;if(b.hasAttribute('data-t108-widthreset'))t108RestoreWidth(i);else if(b.hasAttribute('data-t108-remove'))t108ApplyRule(i,b.dataset.t108Remove,null);else{delete t108Prefs.filters[i.id];t108Save();t108CloseMenu();if(i.root.id==='drawerbody')t108FilterRows(i);else{if(i.controlled==='work')dual.page=1;if(i.id==='baseline-query')B7.page=1;if(i.id==='baseline-compare')B7.cmpPage=1;if(i.paged)v7refresh();else render();}}return;}
 if(b.dataset.t108Remark){stop();t108EditRemark(b.dataset.t108Remark);return;}
 if(b.dataset.t108SaveRemark){stop();t108SaveRemark(b.dataset.t108SaveRemark);return;}
 if(t108Menu&&!t108Menu.node.contains(b))t108CloseMenu();
 // Reset/jump actions clear column filters so a link or visible top-level reset cannot be silently masked by stale preferences.
 if(b.matches('[data-b7="reset"],[data-b7="jump"],[data-release-all]')){delete t108Prefs.filters['baseline-query'];t108Save();}
 if(b.matches('[data-b7="compare-reset"]')){delete t108Prefs.filters['baseline-compare'];t108Save();}
 if(b.matches('[data-action="reset-matrix"],[data-lc="admin-reset"]')){for(const i of t108TableSet.values())delete t108Prefs.filters[i.id];t108Save();}
 if(b.matches('[data-v6="pick-all"],[data-v6="row-all"]')){const source=b.dataset.v6==='pick-all',i=t108FindMain(x=>x.id.includes(source?'|standard-source':'|run-editor'));if(source&&W.suite==='Unified')return;if(i&&t108Active(i.id)){stop();const keys=t108Visible(i.t).map(r=>r.querySelector(source?'input[data-v6c="source"]':'input[data-v6c="exec"]')?.dataset.key).filter(Boolean);if(source){if(!selectDraftCases(keys))return;}else{W.sel=keys.map(Number);saveDraft();}render();return;}}
},true);
document.addEventListener('input',e=>{if(e.target.id==='t108-remark-value'&&$('t108-remark-count'))$('t108-remark-count').textContent=e.target.value.length+'/500';});
document.addEventListener('change',e=>{let el=e.target;if(el.matches('input[data-v6c="result-all"],input[data-action="select-all"]')){let i=t108Contexts.get(el.closest('table'));if(i&&t108Active(i.id)){e.stopImmediatePropagation();if(el.dataset.v6c){resultSelected=new Set(el.checked?t108Visible(i.t).map(r=>r.querySelector('input[data-v6c="result"]')?.dataset.key).filter(Boolean):[]);}else S.selected=new Set(el.checked?t108Visible(i.t).map(r=>r.querySelector('input[data-key]')?.dataset.key).filter(Boolean):[]);saveDraft();render();}}},true);
document.addEventListener('change',e=>{if(e.target.matches('input[data-edit],select[data-edit]')){const i=t108Contexts.get(e.target.closest('table'));if(i&&t108Active(i.id))t108FilterRows(i);}if(e.target.matches('input[data-v6c="source"]')){const i=t108Contexts.get(e.target.closest('table'));if(i&&t108Active(i.id))t108UpdateSelections(i);}});
let t108Drag=null;document.addEventListener('pointerdown',e=>{const grip=e.target.closest('.t108-resize');if(!grip||e.button!==0)return;const info=t108Contexts.get(grip.closest('table'));if(!info)return;e.preventDefault();e.stopPropagation();t108CloseMenu();if(!info.originalWidths)info.originalWidths=t108Measure(info);t108Drag={info,key:grip.dataset.t108Resize,x:e.clientX,w:grip.parentElement.getBoundingClientRect().width,moved:false};document.body.classList.add('t108-dragging');grip.setPointerCapture?.(e.pointerId);});
document.addEventListener('pointermove',e=>{if(!t108Drag)return;const d=t108Drag;if(Math.abs(e.clientX-d.x)>1){d.moved=true;t108SetWidth(d.info,d.key,d.w+e.clientX-d.x,false);}});
function t108DragEnd(){if(!t108Drag)return;if(t108Drag.moved){t108Save();const reset=t108Drag.info.bar.querySelector('[data-t108-widthreset]');reset.disabled=false;reset.hidden=false;}t108Drag=null;document.body.classList.remove('t108-dragging');}
document.addEventListener('pointerup',t108DragEnd);document.addEventListener('pointercancel',t108DragEnd);
document.addEventListener('dblclick',e=>{const g=e.target.closest('.t108-resize');if(g){e.preventDefault();e.stopPropagation();const i=t108Contexts.get(g.closest('table'));if(i)t108AutoWidth(i,g.dataset.t108Resize);}});
document.addEventListener('keydown',e=>{if(e.key==='Escape'&&t108Menu){e.stopPropagation();t108CloseMenu(true);}const g=e.target.closest?.('.t108-resize');if(g&&['ArrowLeft','ArrowRight','Enter'].includes(e.key)){e.preventDefault();const i=t108Contexts.get(g.closest('table'));if(i){if(e.key==='Enter')t108AutoWidth(i,g.dataset.t108Resize);else t108SetWidth(i,g.dataset.t108Resize,g.parentElement.getBoundingClientRect().width+(e.key==='ArrowLeft'?-10:10));}}});
document.addEventListener('toggle',e=>{if(e.target.tagName==='DETAILS'&&e.target.open)for(const t of e.target.querySelectorAll('.t108-table')){const i=t108Contexts.get(t);if(i&&t.getBoundingClientRect().width>0)t108ApplyWidths(i);}},true);
window.addEventListener('resize',t108CloseMenu); // Keep popover open during asynchronous horizontal scroll and option-list scroll.
window.addEventListener('storage',e=>{if(e.key===T108_KEY){t108Prefs=t108Read();render();}});
window.PL108={get tables(){return [...t108TableSet.values()].map(i=>({id:i.id,columns:i.fields.map(f=>({key:f.key,label:f.label,kind:f.kind,filter:i.filterable&&!f.select&&!f.action})),rows:i.rows.length,visible:t108Visible(i.t).length,paged:i.paged}));},get preferences(){return clone(t108Prefs)},key:T108_KEY};
