// V1.0.9: semantic scroll preservation and shared table interaction layout.
// UI-only state; no persisted data is migrated by this layer.
function syncSourceSelection104(){
 const count=$('source-count104');
 if(!count)return;
 const selected=new Set(W.selected);
 const inputs=[...document.querySelectorAll('#content input[data-v6c="source"]')];
 for(const input of inputs)input.checked=selected.has(input.dataset.key);
 const chosen=inputs.filter(input=>input.checked);
 count.textContent=`选择用例（${chosen.length}/${inputs.length}）`;
 if(W.suite==='Unified'){
   const visible=inputs.filter(input=>!input.closest('tr').hidden);
   const picked=visible.filter(input=>input.checked).length,hidden=chosen.length-picked;
   count.textContent=`已选 ${chosen.length} / ${inputs.length}${hidden?' · 隐藏已选 '+hidden:''}`;
   const content=$('content');
   content.querySelector('[data-v6="pick-all"]').disabled=picked===visible.length;
   content.querySelector('[data-v6="pick-none"]').disabled=picked===0;
   content.querySelector('[data-v6="next"]').disabled=chosen.length===0;
   $('source-required').hidden=chosen.length!==0;
 }
 document.querySelectorAll('#content button[data-v6="jump"]').forEach(el=>{const step=+el.dataset.key;el.disabled=step>W.maxStep||(W.generated.length>0&&step<7);});
}
// Existing suite list and result detail use different publication/deletion selection sets.
// Keep each set independent, move governance selection to the leading column.
function normalizeSelection104(root){
 for(const t of root.querySelectorAll('table')){
  const rows=[...t.querySelectorAll('tbody tr')], targets=rows.map(tr=>[tr,tr.querySelector('td:last-child input[data-lc-select]')]).filter(([,el])=>el);
  if(!targets.length||t.dataset.selection104)continue;
  const header=t.tHead?.rows?.[0];if(!header)continue;
  const isResult=t.classList.contains('resulttable');
  const th=document.createElement('th');th.className='select-col104';th.textContent=isResult?'治理选择':'选择';header.prepend(th);
  if(isResult){const prev=header.cells[1];if(prev?.querySelector('input[data-v6c="result-all"]')){prev.classList.add('select-col104');const label=document.createElement('span');label.className='select-caption104';label.textContent='发布选择';prev.append(label);}}
  for(const tr of rows){
   if(tr.cells.length===1&&tr.cells[0].colSpan>1){tr.cells[0].colSpan+=1;continue;}
   const input=tr.querySelector('td:last-child input[data-lc-select]'),cell=document.createElement('td');cell.className='select-col104';
   if(input){const lab=input.closest('label');input.setAttribute('aria-label',`${isResult?'治理选择':'选择测试套'} ${input.dataset.lcSelect}`);cell.append(input);if(lab)lab.remove();}else cell.textContent='—';
   tr.prepend(cell);
  }
  t.dataset.selection104='1';
 }
}
// For all tables (including drawers), keep row actions in an inline group. Status text remains separate.
function normalizeActions104(root){
 normalizeSelection104(root);
 for(const t of root.querySelectorAll('table')){
  const heads=[...(t.tHead?.rows?.[0]?.cells||[])];
  const indices=heads.map((th,i)=>/操作/.test(th.textContent)?i:-1).filter(i=>i>=0);
  for(const tr of t.querySelectorAll('tbody tr'))for(const i of indices){
   const td=tr.cells[i];if(!td||td.colSpan>1||td.querySelector('.actions104'))continue;
   const controls=[...td.children].filter(el=>el.matches('button,a,label.inline-check'));
   if(!controls.length)continue;
   const bar=document.createElement('div');bar.className='actions104';
   // Preserve exact behavior and accessible text of protection. Compact label only.
   for(const el of controls){if(el.matches('button[data-lc]')&&el.textContent.includes('发布保护')){el.title='包含已发布结果，需由管理员先解除发布依赖';el.textContent='删除';el.classList.add('protected104');el.setAttribute('aria-label','删除（发布保护）');}bar.append(el);}
   td.classList.add('action-cell104');td.append(bar);
  }
 }
}
const UI104_SCROLL='#pick-sheet,.hm-scroll,.tablewrap,.editwrap,.scroll-x,.codepreview,.b7scroll,.b7drop,.b7chartviewport,.side,#drawerbody';
function ui104Context(){return LC_ADMIN?'admin|'+lcAdminTab:[S.view,S.view==='design'?W.step+'|'+W.suite:S.view==='resultDetail'?selectedSuite+'|'+scanTab:''].join('|');}
function ui104ScrollMap(root=document){
 const counts=new Map(),out=new Map();
 for(const el of root.querySelectorAll(UI104_SCROLL)){
  const cls=UI104_SCROLL.split(',').find(s=>el.matches(s))||el.className;
  const pane=el.closest('[data-b7menu],[data-b7accordion],section');
  let owner=pane?.dataset.b7menu?'menu:'+pane.dataset.b7menu:pane?.dataset.b7accordion?'accordion:'+pane.dataset.b7accordion:pane?.querySelector('h2,h3')?.textContent?.trim()||'';
  if(el.classList.contains('b7chartviewport'))owner=el.querySelector('[id^="chart-"]')?.id||owner;
  let base=el.dataset.scrollKey||el.id||`${cls}|${owner}`;
  const n=counts.get(base)||0;counts.set(base,n+1);out.set(`${base}|${n}`,el);
 }return out;
}
function ui104Capture(){
 const scrolls=new Map();for(const [k,el] of ui104ScrollMap())scrolls.set(k,[el.scrollTop,el.scrollLeft]);
 const menus=[...document.querySelectorAll('details[data-b7menu][open]')].map(el=>el.dataset.b7menu);
 const active=document.activeElement;let focus=null;
 if(active&&active!==document.body&&active.matches('input,select,button,textarea,summary')){
  const attrs=[...active.attributes].filter(a=>a.name==='id'||a.name.startsWith('data-')).map(a=>[a.name,a.value]);
  if(attrs.length)focus={tag:active.tagName,attrs,inside:active.closest('#content')?'content':active.closest('#overlay')?'overlay':active.closest('.side')?'side':null};
 }
 return {scrolls,menus,focus,x:window.scrollX,y:window.scrollY,drawer:$('overlay').classList.contains('open')};
}
function ui104Restore(same,snap){
 if(same){for(const el of document.querySelectorAll('details[data-b7menu]'))if(snap.menus.includes(el.dataset.b7menu))el.open=true;}
 for(const [k,el] of ui104ScrollMap()){
  const pos=snap.scrolls.get(k);if(!pos)continue;
  if(same||el.matches('.side')){
   if(el.id==='drawerbody'&&!(snap.drawer&&$('overlay').classList.contains('open')))continue;
   el.scrollTop=pos[0];el.scrollLeft=pos[1];
  }
 }
 if(same){
  if(snap.focus&&snap.focus.inside==='content'&&!$('overlay').classList.contains('open')){
   const matches=[...$('content').querySelectorAll(snap.focus.tag)].filter(el=>snap.focus.attrs.every(([a,v])=>el.getAttribute(a)===v));
   if(matches.length===1&&!matches[0].disabled)matches[0].focus({preventScroll:true});
  }
  window.scrollTo(snap.x,snap.y);
 }
}
let ui104Last=ui104Context(),ui104Reset=false;
const ui104RenderBefore=render;
render=function(){
 // The outer table renderer already preserves scroll and focus after enhancing these views.
 const defer = t108Rendering && !LC_ADMIN && (S.view === 'history' || S.view === 'compare');
 const snap = defer ? null : ui104Capture();
 const same = ui104Last === ui104Context() && !ui104Reset;
 ui104Reset = false;
 ui104RenderBefore();normalizeActions104($('content'));normalizeActions104($('drawerbody'));
 ui104Last = ui104Context();
 if (!defer) ui104Restore(same,snap);
};
function ui104Refresh(openMenu=null,keepScroll=true){if(!keepScroll)ui104Reset=true;render();if(openMenu){const e=[...document.querySelectorAll('[data-b7menu]')].find(el=>el.dataset.b7menu===openMenu);if(e)e.open=true;}}
const ui104OpenDrawerBefore=openDrawer;
openDrawer=function(...args){ui104OpenDrawerBefore(...args);normalizeActions104($('drawerbody'));};
// Explicit navigation / new tasks start at top. In-place change preserves both axes.
document.addEventListener('click',e=>{const b=e.target.closest('button');if(!b)return;if(b.matches('[data-view],[data-v6="new-draft"],[data-v6="pick-suite"],[data-v6="start-standard"],[data-v6="clone-suite"]'))ui104Reset=true;},true);
// Capture the original reference target assessments without upgrading historic results.
function fixedEvaluationView104(s,c,r){
 if(s?.profile.mode!=='fixed'||!c?.evaluationTargets?.length)return '';
 const v=r.values||{},mismatch=c.derived||[['input_len','actual_input'],['output_len','actual_output'],['data_num','total_req'],['concurrency','max_concurrency'],['request_rate','request_rate']].some(([a,b])=>finite(v[b])&&finite(c[a])&&v[b]!==c[a]);
 return `<div class="sectiontitle"><h3>关联标准SLO目标（同一Run，不重复入库）</h3></div>${note(mismatch?'实际负载或派生配置与标准/计划不同；下列仅参考时延初筛，不认定为标准负载达标。':'以下是原始参考门限的独立时延初筛；仍需适用的质量及稳态证据，不代表正式达标。')}<div class="tablewrap"><table><thead><tr><th>Case ID</th><th>TTFT(s)</th><th>TPOT(ms)</th><th>评价</th></tr></thead><tbody>${c.evaluationTargets.map(t=>`<tr><td>${esc(t.case_id)}</td><td>${fmt(t.ttft)}</td><td>${fmt(t.tpot)}</td><td>${esc(sloAssessment({phase:c.phase,ttft:t.ttft,tpot:t.tpot},v))}</td></tr>`).join('')}</tbody></table></div>`;
}
