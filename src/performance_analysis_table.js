// One in-memory controller. Group keys never become table attributes or preferences.
const paGrid=(()=>{
  const $=id=>document.getElementById(id==='grid'?'pa-groups-v2':'pag-'+id);
function gradeTip(g){
  if(g.grade==='A')return 'A级 · 严格可比。当前工况满足严格可比条件。';
  const blocked=g.grade==='C', reasons=blocked?g.blockers:g.issues;
  const summary=reasons.slice(0,3).join('；')+(reasons.length>3?'等 '+reasons.length+' 项，详见 Run 明细。':'。');
  return blocked?'C级 · '+summary+'该条记录已单独列出，暂不跨档位比较。':'B级 · 可观察趋势。'+summary;
}
const columns=[['check','选择',54],['model','模型',182],['input','输入长度',108],['output','输出长度',104],['prefix','公共前缀比例',134],['rate','请求速率',104],['version','软件版本',126],['g','前缀数量',102],['nc','N/C',94],['grade','可比性',126],['lv','档位数',92],['count','数据点数',104]];

const widths={},colFilters=new Map(),bindings=new Map();
let rows=[],vis=[],sortKey='',sortDir=1,opener=null,drag=null,seq=0;
const missing=x=>x==null||['待核','冲突','不适用'].includes(x);
function frac(value){
  const v=String(value).trim();
  if(/^\d+\/\d+$/.test(v)){
    const pair=v.split('/').map(BigInt);
    if(pair[1])return pair;
  }
  if(!/^(?:\d+(?:\.\d*)?|\.\d+)$/.test(v))throw Error('请输入非负整数、小数或分母大于零的分数');
  const [whole,part='']=v.split('.');
  return [BigInt(whole+part),10n**BigInt(part.length)];
}
function normalize(v){
  const [x,y]=frac(v);
  let a=x,b=y;
  while(b)[a,b]=[b,a%b];
  return (x/a)+'/'+(y/a);
}
function cmp(k,a,b){
  if(missing(a)||missing(b))return Number(missing(a))-Number(missing(b))||String(a).localeCompare(String(b));
  if(k==='nc'){
    const [w,x]=frac(a),[y,z]=frac(b);
    return w*z<y*x?-1:w*z>y*x?1:0;
  }
  return ['model','version','grade'].includes(k)?String(a).localeCompare(String(b),'zh-CN',{numeric:true}):Number(a)-Number(b);
}
function compare(k,a,b){
  const absent=Number(a.some(missing))-Number(b.some(missing));
  if(absent)return absent;
  for(let i=0;i<Math.min(a.length,b.length);i++){
    const n=cmp(k,a[i],b[i]);
    if(n)return sortDir*n;
  }
  return sortDir*(a.length-b.length);
}
function display(k,x){
  if(missing(x))return x;
  if(k==='nc')return String(x).replace(/\/1$/,'');
  if(['input','output'].includes(k)&&x>=1024)return (+x/1024)+'K';
  return k==='prefix'?paFmt(100*x,8)+'%':String(x);
}
function value(p,k){
  if(k==='nc')return PA.nc(p)??'待核';
  if((k==='g' || k==='prefix') && p.phase==='纯D')return '不适用';
  const evidence=p.load?.[k==='g'?'prefixCount':k];
  if(evidence?.status==='conflict')return '冲突';
  return PA.unknown(p[k])?'待核':p[k];
}
const series=(g,k)=>[...new Set(g.points.map(p=>value(p,k)))].sort((a,b)=>cmp(k,a,b));
function describe(g){
  const values={grade:[g.grade],count:[g.points.length],lv:[g.buckets.size]};
  for(const k of ['model','input','output','prefix','rate','version','g','nc'])values[k]=series(g,k);
  const anchor=values.g.length===2 && g.points.every(p=>Number.isFinite(p.prefix)&&p.g===(p.prefix>0?1:0));
  const text=k=>values[k].map(v=>display(k,v)).join('、');
  const qty=g.variedPrefix?values.g.length+' 种':anchor?'0% 时为 0，正比例时为 1':text('g').replace('冲突','待核（冲突）');
  g.label+=' · 前缀数量 '+qty+' · N/C '+(values.nc.length>1?'变化（'+text('nc')+'）':text('nc'));
  g.row={values,anchor,tag:''};
}
function bins(list,read){
  const map=new Map();
  for(const g of list){const k=read(g);if(!map.has(k))map.set(k,[]);map.get(k).push(g);}
  return [...map.values()].filter(group=>group.length>1);
}
function differences(list,axis){
  const options=[];
  if(!['c','rate'].includes(axis))options.push(g=>'并发 '+series(g,'c').join('、'));
  if(list.every(g=>g.points.length===1))options.push(g=>'本次请求数 '+(g.points[0].n??'待核'));
  options.push(g=>'实测'+paIntervalAxes[axis].label+'档 '+series(g,axis).map(x=>display(axis,x)).join('、'));
  for(const [k,title] of Object.entries({model:'模型',device:'设备',path:'路径',parallel:'并行',phase:'阶段',method:'方法'})){
    if(new Set(list.map(g=>g.points[0][k])).size>1)options.push(g=>title+' '+(k==='path'?paPathLabel(g.points[0][k]):String(g.points[0][k]??'待核')));
  }
  // Try single authorized differences first, then require the fewest combined fields.
  for(let size=1;size<=options.length;size++){
    function pick(start,chosen){
      if(chosen.length===size){
        const describe=g=>chosen.map(fn=>fn(g)).join(' · ');
        return new Set(list.map(describe)).size===list.length?describe:null;
      }
      for(let i=start;i<options.length;i++){
        const fn=pick(i+1,[...chosen,options[i]]);
        if(fn)return fn;
      }
    }
    const choice=pick(0,[]);
    if(choice)return choice;
  }
  const ordered=[...list].sort((a,b)=>a.key.localeCompare(b.key));
  return g=>'工况 '+(ordered.indexOf(g)+1);
}
function name(groups,axis){
  groups.forEach(describe);
  for(const list of bins(groups,g=>g.label)){
    const extra=differences(list,axis);
    for(const g of list){g.row.tag=extra(g);g.label+=' · '+g.row.tag;}
  }
  for(const list of bins(groups,g=>JSON.stringify(g.row.values))){
    const extra=differences(list,axis);
    for(const g of list)if(!g.row.tag)g.row.tag=extra(g);
  }
}
function cell(k,r){
 const vs=r.values[k],lead={input:'变输入',output:'变输出',prefix:'变前缀',rate:'变速率'}[k];
 let txt=vs.map(x=>display(k,x)).join('、');
 if(k===paState.axis&&lead)txt=lead+' · '+txt;
 if(k==='nc'&&vs.length>1)txt='变化 · '+txt;
 if(k==='g'&&r.anchor)txt='0% 为 0，正比例为 1';
 if(k==='lv'||(k==='g'&&r.g.variedPrefix)){
   const label=k==='g'?vs.length+' 种':txt;
   return '<button type="button" class="pa-level-link" data-pa-levels="'+r.i+'" aria-label="'+
     paAttr((k==='g'?'前缀数量 ':'档位数 ')+label+'，查看分组明细')+'">'+esc(label)+' ›</button>';
 }
 if(k==='grade'){
   const tip=paAttr(gradeTip(r.g));
   return '<span tabindex="0" role="img" class="grade '+txt+'" aria-label="'+tip+'" data-tip="'+tip+'">'+txt+'</span>'+
     (r.g.variedPrefix?' <span class="hint">仅看趋势</span>':'')+(r.tag?' <span class="hint">'+esc(r.tag)+'</span>':'');
 }
 return '<span title="'+paAttr(txt)+'" class="'+(k==='nc'?'gnum':'')+'">'+esc(txt)+'</span>';
}
function reset(){
  closePop();drag=null;bindings.clear();rows=[];vis=[];colFilters.clear();sortKey='';
}
function active(){
  rows=paAll.map((g,i)=>({...g.row,g,i}));
  vis=rows.filter(r=>matches(r));
  return vis.filter(r=>paState.chosen.has(r.g.key)).map(r=>r.g);
}
function criteria(){
  return [...colFilters].sort(([a],[b])=>a.localeCompare(b)).map(([k,v])=>[k,v.lo,v.hi,[...v.v].sort()]);
}
function batch(kind){
  if(!paCurrentView())return;
  const choices=paState.chosen;
  if(kind==='none')choices.clear();
  else for(const {g} of vis){
    if(kind==='all'||kind==='multiOnly'&&g.buckets.size>=2)choices.add(g.key);
    else choices.delete(g.key);
  }
  update();
}
function update(){
 if(!paCurrentView())return;
  paState.rawPage=paState.intervalPage=paState.curvePage=0;
  paRegroup(false);draw();paRenderResults();
}
function resize(k,v){widths[k]=Math.min(580,Math.max(77,v));applyWidths()}
function applyWidths(){
 let total=0;const cols=$('grid').querySelectorAll('col');columns.forEach(([k,,w],i)=>{let x=widths[k]||w;total+=x;cols[i].style.width=x+'px'});
 $('grid').style.width='max(100%,'+total+'px)'
}
function header(){
 $('grid').querySelector('colgroup').innerHTML=columns.map(()=>'<col>').join('');
 $('grid').tHead.innerHTML='<tr>'+columns.map(([k,v])=>k==='check'?'<th data-k="check"><input aria-label="全选可见工况" id="pag-master" type="checkbox" autocomplete="off"></th>':'<th data-k="'+k+'" aria-sort="'+(sortKey===k?(sortDir===1?'ascending':'descending'):'none')+'"><div class="headcell"><button data-sort="'+k+'" class="sort '+(sortKey===k?'on':'')+'" title="按'+v+'排序">'+v+(sortKey===k?sortDir===1?' ↑':' ↓':'')+'</button></div><span data-size="'+k+'" class="pag-resize" tabindex="0" role="separator" aria-label="调整'+v+'列宽"></span></th>').join('')+'</tr>';
 columns.slice(1).forEach(([key,label],i)=>{
  const h=$('grid').tHead.rows[0].cells[i+1],area=h.firstChild;
  t108Header(area,{key,label},{filterable:true});
  const btn=area.lastChild;btn.dataset.paColumn=key;delete btn.dataset.t108Filter;btn.classList.toggle('on',colFilters.has(key));btn.setAttribute('aria-expanded','false');
  btn.onclick=()=>openPop(key,label,btn);
  area.firstChild.onclick=()=>{if(sortKey===key&&sortDir===-1)sortKey='';else{sortDir=sortKey===key?-1:1;sortKey=key}draw();$('grid').querySelector('[data-sort="'+key+'"]').focus({preventScroll:true})};
  const grip=h.lastChild;
  grip.onpointerdown=e=>{if(e.button!==0)return;e.preventDefault();drag={key,x:e.clientX,w:h.offsetWidth};grip.setPointerCapture(e.pointerId)};
  grip.onpointermove=e=>{if(drag&&drag.key===key)resize(key,drag.w+e.clientX-drag.x)};
  grip.onpointerup=grip.onlostpointercapture=()=>drag=null;
  grip.onkeydown=e=>{if(['ArrowRight','ArrowLeft'].includes(e.key)){e.preventDefault();resize(key,h.offsetWidth+(e.key==='ArrowRight'?10:-10))}};
  grip.ondblclick=()=>{delete widths[key];applyWidths()}
 });applyWidths();
 $('master').onchange=e=>{batch(e.target.checked?'all':'remove');$('master')?.focus({preventScroll:true});};
}

function matches(r,except){
 return [...colFilters].every(([k,s])=>k===except||r.values[k].some(x=>
   (missing(x)?s.v.includes(x):t108Matches(x,{kind:'multi',values:s.v}))&&(!(s.lo||s.hi)||!missing(x))&&
   (!s.lo||cmp(k,x,s.lo)>=0)&&(!s.hi||cmp(k,x,s.hi)<=0)));
}
function draw(){
 if(!paCurrentView())return;
 if(!$('grid'))return;
 $('bubble').hidden=true;
 const y=$('sheet').scrollTop,x=$('sheet').scrollLeft;
 const sorted=sortKey?[...vis].sort((a,b)=>compare(sortKey,a.values[sortKey],b.values[sortKey])||a.i-b.i):vis;
 header();bindings.clear();
 $('grid').tBodies[0].innerHTML=sorted.map(r=>{
   const id='p'+(++seq);bindings.set(id,r.g.key);
   const on=paState.chosen.has(r.g.key);
   return '<tr class="'+(on?'pick':'')+'"><td><input aria-label="选择 '+paAttr(r.g.label)+'" type="checkbox" autocomplete="off" data-check="'+id+'"'+paOn(on)+'></td>'+columns.slice(1).map(([k])=>'<td data-k="'+k+'">'+cell(k,r)+'</td>').join('')+'</tr>';
 }).join('')||'<tr><td colspan="'+columns.length+'">没有匹配的工况，请调整筛选条件。</td></tr>';
 $('chips').innerHTML=[...colFilters].map(([k,s])=>'<button class="b7plain" data-remove="'+k+'">'+columns.find(c=>c[0]===k)[1]+' · '+esc((s.v.length<4?s.v.map(x=>display(k,x)).join('、')||'未选择':s.v.length+' 项')+(s.lo||s.hi?' ['+(s.lot||'不限')+'～'+(s.hit||'不限')+']':''))+' ×</button>').join('');
 const m=$('master'),n=paActive.length;
 m.checked=!!vis.length&&vis.length===n;m.indeterminate=n>0&&n<vis.length;m.disabled=!vis.length;
 $('wrap').querySelector('[data-pa=multiOnly]').disabled=!vis.some(r=>r.g.buckets.size>=2);
 $('clear').disabled=!colFilters.size;$('order').disabled=!sortKey;
 $('grid').onchange=e=>{
   if(!paCurrentView())return;
   const key=bindings.get(e.target.dataset.check);
   if(!key)return;
   const i=sorted.findIndex(r=>r.g.key===key);
   e.target.checked?paState.chosen.add(key):paState.chosen.delete(key);
   update();$('grid').querySelectorAll('[data-check]')[i]?.focus({preventScroll:true});
 };
 $('chips').onclick=e=>{if(colFilters.delete(e.target.dataset.remove))update();};
 $('clear').onclick=()=>{colFilters.clear();update();};
 $('order').onclick=()=>{sortKey='';draw();};
 $('widths').onclick=()=>{for(const k of Object.keys(widths))delete widths[k];applyWidths();};
 for(const el of $('wrap').querySelectorAll('button,input'))el.setAttribute(paRead,'');
 $('sheet').scrollTop=y;$('sheet').scrollLeft=x;
}
function stats(){
 const n=paActive.length,h=paState.chosen.size-n;
 return rows.length+' 组 · '+(h||colFilters.size?'可见 '+vis.length+' 组 · 参与 '+n+' 组 · 隐藏已选 '+h+' 组':'已选 '+n+' 组');
}
function markup(){
 return `<div id="pag-wrap">
   <div class="pa-tools"><b>分析曲线</b><span class="spacer"></span>
   <button class="b7plain" data-pa-read id="pag-clear">清除列筛选</button>
   ${paButton('multiOnly','选择多档位')+paButton('all','全选')+paButton('none','清空')}</div>
   <div id="pag-chips"></div>
   <div class="sheet" id="pag-sheet" tabindex="0" aria-label="工况表，窄屏可左右滚动">
    <table id="pa-groups-v2" data-t108-static aria-label="分析工况"><colgroup></colgroup><thead></thead><tbody></tbody></table>
   </div>
   <div class="pa-tools pag-resets"><button class="b7plain" data-pa-read id="pag-order">默认排序</button><button class="b7plain" data-pa-read id="pag-widths">恢复列宽</button></div>
   <div hidden id="pag-pop" role="dialog" aria-label="列筛选"></div><div hidden id="pag-bubble" role="tooltip"></div></div>`;
}


function closePop(focus=false){
  if($('pop')){$('pop').hidden=true;$('pop').replaceChildren();}
  opener?.setAttribute('aria-expanded','false');
  if(focus)opener?.focus({preventScroll:true});
  opener=null;
}
function openPop(k,name,button){
 if(!paCurrentView())return;
 const pop=$('pop');
 if(opener===button){closePop(true);return}closePop();opener=button;button.setAttribute('aria-expanded','true');
 const numerical=!['model','grade','version'].includes(k),all=[...new Set(rows.flatMap(r=>r.values[k].map(String)))].sort((a,b)=>cmp(k,a,b)),old=colFilters.get(k),selected=new Set(old?old.v:all);
 const counts=new Map();
 for(const r of rows)if(matches(r,k))for(const x of r.values[k])counts.set(String(x),(counts.get(String(x))||0)+1);
 pop.innerHTML='<div class="pag-bar"><h2>筛选 · '+name+'</h2><button class="pag-close" id="pag-cancel" aria-label="关闭">×</button></div><div class="pag-flex"><button id="pag-asc">↑ 升序</button><button id="pag-desc">↓ 降序</button></div>'+(numerical?'<div class="pag-range"><input aria-label="下限" id="pag-lo" placeholder="下限'+(k==='prefix'?' %':'')+'"><span>至</span><input aria-label="上限" id="pag-hi" placeholder="上限'+(k==='prefix'?' %':'')+'"></div>':'')+(['input','output'].includes(k)?'<small>范围按 Token 数填写</small>':k==='nc'?'<small>支持整数、小数或分数</small>':'')+'<input type="search" id="pag-search" placeholder="查找选项" aria-label="查找选项"><label class="pag-option"><input id="pag-checkopts" type="checkbox">全选当前选项</label><div id="pag-options" class="pag-menuitems"></div><div class="pag-error" role="status" id="pag-msg"></div><div class="pag-bar pag-foot"><button id="pag-clearcol">清除此列</button><button class="pag-primary" id="pag-apply">应用筛选</button></div>';
 if(numerical&&old){$('lo').value=old.lot;$('hi').value=old.hit}
 function values(){return all.filter(x=>display(k,x).toLowerCase().includes($('search').value.trim().toLowerCase()))}
 function summary(){let vs=values(),n=vs.filter(x=>selected.has(x)).length;$('checkopts').checked=n>0&&n===vs.length;$('checkopts').indeterminate=n>0&&n<vs.length}
 function options(){
  $('options').innerHTML=values().map(x=>'<label class="pag-option"><input type="checkbox" data-opt="'+paAttr(x)+'" '+(selected.has(x)?'checked':'')+'>'+esc(display(k,x))+'<small>'+(counts.get(x)||0)+' 组</small></label>').join('')||'<small>无匹配选项</small>';summary();
  for(const el of pop.querySelectorAll('button,input'))el.setAttribute(paRead,'');
 }
 $('search').oninput=options;
 $('options').onchange=e=>{let v=e.target.dataset.opt;e.target.checked?selected.add(v):selected.delete(v);summary()};
 $('checkopts').onchange=e=>{for(let v of values())e.target.checked?selected.add(v):selected.delete(v);options()};
 function done(sort=false){closePop();if(sort)draw();else update();$('grid').querySelector('[data-pa-column="'+k+'"]').focus({preventScroll:true})}
 $('clearcol').onclick=()=>{colFilters.delete(k);done()};$('cancel').onclick=()=>closePop(true);
 for(let key of ['asc','desc'])$(key).onclick=()=>{sortKey=k;sortDir=key==='asc'?1:-1;done(true)};
 $('apply').onclick=()=>{
  try{
   const lot=numerical?$('lo').value.trim():'',hit=numerical?$('hi').value.trim():'';
   function parse(v){if(!v)return '';if(k==='nc')return normalize(v);if(!/^\d+(\.\d+)?$/.test(v)||!Number.isFinite(+v))throw Error('请填写非负的有效数字');if(k==='prefix'&&+v>100)throw Error('比例范围为 0～100%');return String(k==='prefix'?Number(v)/100:+v)}
   const lo=parse(lot),hi=parse(hit);if(lo&&hi&&cmp(k,lo,hi)>0)throw Error('下限不能大于上限');
   if(!lo&&!hi&&selected.size===all.length)colFilters.delete(k);else colFilters.set(k,{lo,hi,lot,hit,v:[...selected]});done()
  }catch(e){$('msg').textContent=e.message}
 };
 options();pop.hidden=false;pop.scrollTop=0;
 const b=button.getBoundingClientRect(),h=pop.offsetHeight;pop.style.left=Math.max(8,Math.min(b.right-218,innerWidth-pop.offsetWidth-9))+'px';
 pop.style.top=Math.max(8,Math.min(innerHeight-h-8,b.bottom+6))+'px';$('search').focus({preventScroll:true})
}
document.addEventListener('pointerdown',e=>{if(opener&&!$('pop')?.contains(e.target)&&!opener?.contains(e.target))closePop()},true);
document.addEventListener('keydown',e=>{if(e.key==='Escape'&&$('bubble')){closePop(true);$('bubble').hidden=true}if(e.key==='Enter'&&$('pop')?.contains(e.target)&&e.target.tagName==='INPUT'&&e.target.type!=='checkbox')$('apply').click()});
document.addEventListener('focusin',e=>{if(opener&&e.target!==opener&&!$('pop')?.contains(e.target))closePop()});
window.addEventListener('resize',()=>closePop());
function showTip(target){const tip=$('bubble'),b=target.getBoundingClientRect();tip.textContent=target.dataset.tip;tip.hidden=false;tip.style.left=Math.max(8,Math.min(innerWidth-tip.offsetWidth-8,b.left))+'px';tip.style.top=Math.max(5,b.top>tip.offsetHeight+12?b.top-tip.offsetHeight-7:b.bottom+5)+'px'}
for(const name of ['mouseover','focusin'])document.addEventListener(name,e=>{const x=e.target.closest('#pag-wrap [data-tip]');if(x)showTip(x)});
for(const name of ['mouseout','focusout'])document.addEventListener(name,e=>{if(e.target.closest('#pag-wrap [data-tip]'))$('bubble').hidden=true});

return {markup,name,reset,active,criteria,draw,stats,batch,closePop};
})();
