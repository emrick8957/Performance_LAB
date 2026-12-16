// Length filters keep numeric bounds and option identities in raw Tokens.
// The unit is a presentation preference. Older bounds without a unit are Tokens.
const T108_SEQ_INPUT='sub:part:seq:0', T108_SEQ_OUTPUT='sub:part:seq:1';
function t108LengthField(info,key){
  if(info.controlled==='work')return key==='input_len'||key==='output_len';
  return (info.compact||info.t.classList.contains('b7table'))&&
    ['input','output','context',T108_SEQ_INPUT,T108_SEQ_OUTPUT].includes(key);
}
function t108LengthLabel(value){
  const n=t108Num(value);
  if(n===null)return t108Text(value)||'空白';
  return n>=1024&&n%1024===0?v7short(n):n+' Token';
}
function t108PairLabel(value){
  return value.split(' / ').map(t108LengthLabel).join(' / ');
}
function t108LengthSummary(rule){
  if(rule.blank==='empty')return '空白';
  if(rule.blank==='na')return '不适用';
  const {min,max,values}=rule,parts=[];
  if(values)parts.push(values.map(t108LengthLabel).join('、')||'无选项');
  if(min!=null&&min!==''&&min===max)parts.push(t108LengthLabel(min));
  else if(min||max)parts.push((min?t108LengthLabel(min):'不限')+'～'+(max?t108LengthLabel(max):'不限'));
  return parts.join(' 且 ')||'非空白';
}
function t108ParseLength(input,unit){
  const text=input.normalize('NFKC').replace(/,/g,'').trim();
  if(!text)return '';
  const match=text.match(/^(\d+(?:\.\d+)?|\.\d+)\s*(k|tokens?)?$/i);
  if(!match)throw Error('请输入非负数，可附加 K 或 Token。');
  const factor=(match[2]||unit).toUpperCase()==='K'?1024:1;
  // A binary K has at most ten decimal places for a whole Token.
  const fraction=(match[1].split('.')[1]||'').replace(/0+$/,'');
  if(fraction.length>(factor===1?0:10))throw Error('换算后必须是整数 Token。');
  const value=Number(match[1])*factor;
  if(!Number.isSafeInteger(value))throw Error('换算后必须是有效的整数 Token。');
  return String(value);
}

// Match all other conditions first. A suggested replacement must yield real results.
function t108LengthCandidates(info,key){
  if(info.paged)return info.all.filter(r=>t108BaseMatch(r,info.id,key)).map(r=>t108BaseValue(r,key));
  if(info.controlled==='work')return dual.view.groups.filter(g=>dualWorkMatches(g,key)).map(g=>dualWorkValue(g,key));
  const others=Object.entries(t108Rules(info.id)).filter(([k])=>k!==key);
  return info.rows.filter(row=>row.dataset.wlHit!=='no'&&others.every(([k,f])=>t108Matches(t108Get(info,row,k),f)))
    .map(row=>t108Get(info,row,key));
}
function t108LengthEmpty(info,filters,count){
  info.bar.querySelector('.t108-length-empty')?.remove();
  if(count)return;
  const keys=Object.keys(filters).filter(k=>t108LengthField(info,k));
  if(!keys.length)return;
  const block=document.createElement('div');
  block.className='t108-length-empty';
  block.setAttribute('role','status');
  const title=document.createElement('strong');
  title.textContent=info.controlled?'没有符合条件的工况':info.compact?'没有符合条件的记录':'没有符合条件的基线记录';
  block.append(title);
  for(const key of keys){
    const rule=filters[key],label=info.subs.get(key)?.label||info.fields.find(f=>f.key===key)?.label;
    const row=document.createElement('div');
    row.append(label+'：'+t108LengthSummary(rule));
    const button=(text,next)=>{
      const el=document.createElement('button');
      el.type='button';el.textContent=text;
      el.onclick=()=>t108ApplyRule(info,key,next);
      row.append(el);
    };
    const n=t108Num(rule.min),alt=n*1024;
    if(rule.kind==='number'&&rule.unit!=='K'&&!rule.values&&rule.min===rule.max&&n>0&&Number.isSafeInteger(alt)&&
       !['empty','na'].includes(rule.blank)&&t108LengthCandidates(info,key).some(v=>t108Num(v)===alt)){
      button('改为 '+t108LengthLabel(alt),{...rule,min:String(alt),max:String(alt),unit:'K'});
    }
    button('清除本字段',null);
    block.append(row);
  }
  info.bar.append(block);
}

function t108LengthMenu(info,key,menu,old,blank){
  menu.classList.add('t108-length-pop');
  const values=t108LengthCandidates(info,key).map(t108Text).filter(Boolean);
  const selected=new Set(old.values||[]);
  // An explicit empty checklist used to match nothing. Only a user edit
  // may replace it with the new checklist's unrestricted default.
  let keepEmpty=info.controlled==='work'&&Array.isArray(old.values)&&!selected.size;
  const options=[...new Set([...values,...selected])].sort((a,b)=>Number(a)-Number(b));
  const hasBounds=old.kind==='number'&&(old.min||old.max);
  let mode=hasBounds?'range':'list';
  let unit=old.unit||(hasBounds?'Token':'K');
  const convert=(n,to)=>n==null||n===''?'':String(Number(n)/(to==='K'?1024:1));
  const panel=document.createElement('div');
  panel.className='t108-length';
  panel.innerHTML='<div class="t108-modes" role="group" aria-label="筛选方式">'+
    '<button type="button" data-mode="list">按值选择</button><button type="button" data-mode="range">自定义范围</button></div>'+
    '<div data-list><input type="search" placeholder="搜索长度，如 128K 或 131072" aria-label="搜索筛选值">'+
    '<div class="t108-option-actions"><span aria-live="polite"></span><button type="button" data-all>全选</button><button type="button" data-none>清空</button></div>'+
    '<div class="t108-options"></div></div>'+
    '<div data-range><label class="t108-unit">单位<select aria-label="长度单位"><option>K</option><option>Token</option></select>1K = 1024 Token</label>'+
    '<div class="t108-range"><label>最小值<input type="text" inputmode="decimal" aria-label="下界" placeholder="不限"></label>'+
    '<label>最大值<input type="text" inputmode="decimal" aria-label="上界" placeholder="不限"></label></div>'+
    '<div class="t108-preview" aria-live="polite"></div><div class="t108-legacy"></div></div>'+
    '<div class="t108-error" role="alert"></div>';
  const foot=document.createElement('div');
  foot.className='t108-pop-foot';
  foot.innerHTML='<button type="button">清除本字段</button><button type="button">取消</button><button type="button" class="primary">应用</button>';
  menu.append(panel,foot);
  const find=s=>panel.querySelector(s);
  const [clear,cancel,apply]=foot.children;
  const list=find('[data-list]'),range=find('[data-range]'),search=find('input[type=search]');
  const [lo,hi]=range.querySelectorAll('input'),units=find('select'),error=find('.t108-error');
  const preview=find('.t108-preview'),box=find('.t108-options'),counter=find('.t108-option-actions span');
  const buttons=panel.querySelectorAll('[data-mode]');
  let visible=[];
  function tally(){
    counter.textContent=keepEmpty?'原筛选无选项，清空后不限':selected.size?'已选 '+selected.size+' 项':'未勾选时不限';
  }
  function showOptions(){
    const query=search.value.trim().replace(/[,\s]/g,'').toLowerCase();
    visible=options.filter(v=>[t108LengthLabel(v),v+' Token'].some(
      text=>text.replace(/[,\s]/g,'').toLowerCase().includes(query)));
    box.replaceChildren();
    for(const value of visible){
      const line=document.createElement('label'),check=document.createElement('input'),raw=document.createElement('small');
      const short=t108LengthLabel(value),n=t108Num(value);
      check.type='checkbox';check.checked=selected.has(value);check.value=value;
      check.setAttribute('aria-label',short);
      check.onchange=()=>{keepEmpty=false;if(check.checked)selected.add(value);else selected.delete(value);tally();};
      raw.textContent=n!==null&&short.endsWith('K')?n.toLocaleString('en-US')+' Token':'';
      line.append(check,short,raw);box.append(line);
    }
    if(!visible.length)box.textContent='没有匹配的长度';
    tally();
  }
  search.oninput=showOptions;
  find('[data-all]').onclick=()=>{if(visible.length)keepEmpty=false;visible.forEach(v=>selected.add(v));showOptions();};
  find('[data-none]').onclick=()=>{keepEmpty=false;selected.clear();showOptions();};
  const bounds=()=>[lo,hi].map(box=>t108ParseLength(box.value,unit));
  function previewBounds(){
    preview.textContent='';error.textContent='';
    try{
      const [min,max]=bounds();
      if(min&&max&&Number(min)>Number(max))throw Error('最小值不能大于最大值。');
      const fmt=n=>n?Number(n).toLocaleString('en-US')+' Token':'不限';
      preview.textContent=min===max?(min?'等于 '+fmt(min):'未填写的边界不限'):'实际范围 '+fmt(min)+' ～ '+fmt(max);
      return {min,max};
    }catch(e){error.textContent=e.message;return null;}
  }
  units.value=unit;
  lo.value=convert(old.min,unit);hi.value=convert(old.max,unit);
  lo.oninput=hi.oninput=previewBounds;
  units.onchange=()=>{
    try{
      const [min,max]=bounds();
      unit=units.value;
      lo.value=convert(min,unit);hi.value=convert(max,unit);
      previewBounds();
    }catch(e){units.value=unit;error.textContent=e.message;}
  };
  // The original dual-path control allowed combining a value list and bounds.
  const legacy=hasBounds&&Array.isArray(old.values);
  function switchMode(next){
    mode=next;
    const onlyBlank=['empty','na'].includes(blank.value);
    panel.hidden=onlyBlank;
    list.hidden=mode!=='list';range.hidden=mode!=='range';
    for(const button of buttons)button.setAttribute('aria-pressed',String(button.dataset.mode===mode));
    error.textContent='';
    find('.t108-legacy').textContent=keepEmpty?'原筛选无选项，当前不会匹配工况。请切换到按值选择调整或清空。':
      legacy&&selected.size?'同时按原勾选值筛选。可切换到按值选择调整。':'';
    if(mode==='range')previewBounds();else showOptions();
  }
  buttons.forEach(b=>b.onclick=()=>switchMode(b.dataset.mode));
  blank.onchange=()=>switchMode(mode);
  clear.onclick=()=>t108ApplyRule(info,key,null);
  cancel.onclick=t108CloseMenu;
  apply.onclick=()=>{
    const rule={kind:'number',blank:blank.value};
    if(!panel.hidden&&mode==='range'){
      const parsed=previewBounds();if(!parsed)return;
      Object.assign(rule,parsed,{unit});
      if(keepEmpty||(legacy&&selected.size))rule.values=[...selected];
    }else if(!panel.hidden&&keepEmpty){
      return t108ApplyRule(info,key,{...old,blank:blank.value});
    }else if(!panel.hidden&&selected.size){
      rule.kind='multi';rule.values=options.filter(v=>selected.has(v));
    }
    t108ApplyRule(info,key,rule.blank||rule.min||rule.max||rule.values?rule:null);
  };
  panel.onkeydown=e=>{if(e.key==='Enter'&&!e.isComposing&&e.target.matches('input[type=text]')){e.preventDefault();apply.click();}};
  switchMode(mode);
}
