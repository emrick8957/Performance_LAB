const maFields={model:'模型',deployment:'部署',date:'快照日期',cards:'登记卡数',replicas:'副本',pd:'PD',pool:'资源池',physicalPool:'物理池',service:'模型服务',application:'应用',status:'状态',nativeId:'原始编号',evidence:'依据'};
const manualFields={metric:'指标',value:'卡数',date:'快照日期',scope:'统计范围',owner:'录入人',basis:'依据'};
function configRowsEditor(tab){
  const isMA=tab===1,key=isMA?'maRows':'manual',fields=isMA?maFields:manualFields;
  const rows=astate.config[key]||[];
  $('govern').insertAdjacentHTML('afterbegin','<div class="tools">'+btn('newRow','新增记录')+(isMA?'<label>导入 MA 配置快照 <input type="file" accept=".json" id="maImport"></label>'+btn('maExport','导出 MA 配置快照'):'')+'</div>'+table([...Object.values(fields),'操作'],rows.map((r,i)=>Object.keys(fields).map(k=>esc(r[k])).concat('<button data-edit-row="'+i+'">编辑</button> <button data-remove-row="'+i+'">移除</button>'))));
  function commitRows(next){astate.config[key]=next;astate.dirty=true;astate.candidate=null;delete astate.texts[tab];configView();}
  function checked(){if(astate.texts[tab]!==undefined)throw Error('请先应用当前治理配置的编辑');}
  function edit(idx){
    checked();const old=rows[idx]||{},inputs=Object.entries(fields).map(([k,n])=>{
      const id='edit-'+k,v=old[k]??'';
      if(k==='metric')return '<label>'+n+'<select id="'+id+'">'+opt('NPU_TOTAL','昇腾总卡数')+opt('NPU_MANAGED','MA 纳管卡数')+'</select></label>';
      const type=k==='date'?'date':['value','cards','replicas'].includes(k)?'number':'text';
      return '<label>'+n+'<input id="'+id+'" type="'+type+'" '+(type==='number'?'min="0" step="1" ':'')+'value="'+esc(v)+'"></label>';
    }).join('');
    detail(idx<0?'新增记录':'编辑记录','<form id="edit-row"><div class="fields">'+inputs+'</div><div class="tools"><button class="primary">保存到草稿</button></div></form>');
    if(!isMA&&old.metric)$('edit-metric').value=old.metric;
    $('edit-row').onsubmit=e=>{e.preventDefault();try{const row={...old};
      for(const k of Object.keys(fields)){const val=$('edit-'+k).value.trim();row[k]=['value','cards','replicas'].includes(k)?(val===''?null:Number(val)):val;}
      const required=isMA?['model','deployment','date','evidence']:['metric','date','scope','owner'];
      if(required.some(k=>!row[k])||(!isMA&&row.value===null))throw Error('请填写记录的日期、归属、数量或依据。');
      if(!isMA)row.recordedAt=new Date().toISOString();
      const same=(r)=>isMA?r.date===row.date&&r.deployment===row.deployment:r.date===row.date&&r.scope===row.scope&&r.metric===row.metric;
      if(rows.some((r,i)=>i!==idx&&same(r)))throw Error('同一业务键已有记录，请编辑原记录。');
      const next=rows.slice();if(idx<0)next.push(row);else next[idx]=row;$('dialog').close();commitRows(next);
    }catch(error){alert(error.message);}};
  }
  on('newRow',()=>edit(-1));
  for(const b of $('govern').querySelectorAll('[data-edit-row]'))b.onclick=()=>{try{edit(+b.dataset.editRow);}catch(e){notice(e.message);}};
  for(const b of $('govern').querySelectorAll('[data-remove-row]'))b.onclick=()=>{try{checked();if(confirm('从当前草稿移除该行？'))commitRows(rows.filter((r,i)=>i!==+b.dataset.removeRow));}catch(e){notice(e.message);}};
  if(isMA){on('maImport',async e=>{checked();const file=e.target.files[0];if(!file)return;if(file.size>1024*1024)throw Error('配置文件过大，请缩小文件后重新导入');const v=JSON.parse(await file.text());
    if(v.schema!=='OPS_MA_CONFIG_SNAPSHOT_V1'||!Array.isArray(v.rows)||!v.meta?.snapshot_date)throw Error('MA 快照格式无效');
    const date=v.meta.snapshot_date;if(!confirm('将导入该日期的 MA 配置到草稿？'))return;astate.config.maSource=v.meta;commitRows([...rows.filter(r=>r.date!==date),...v.rows.map(r=>({...r,date}))]);},'change');
    on('maExport',()=>{const date=astate.config.maSource?.snapshot_date||rows.map(r=>r.date).sort().at(-1);if(!date)throw Error('尚无 MA 配置快照');
      saveFile('MA配置快照_'+date+'.json',new Blob([JSON.stringify({schema:'OPS_MA_CONFIG_SNAPSHOT_V1',meta:{...astate.config.maSource,snapshot_date:date},rows:rows.filter(r=>r.date===date)},null,2)],{type:'application/json'}));});}
}
function templateEditor(){
  if(!astate.draft)return;
  let t;try{t=JSON.parse(astate.draft);}catch{return;}
  if(!t?.settings||!Array.isArray(t.items))return;
  const stage=$('stage'),config=t.settings,sections=[];let parsed=astate.draft;
  function put(){if(astate.draft!==parsed){reportView();notice('已载入最新手动编辑，请重新选择。');return;}astate.draft=parsed=JSON.stringify(t,null,2);astate.reportDirty=true;$('tplBody').value=astate.draft;}
  if(astate.stage===0){
    const sources=astate.active?.sources[astate.source],spec=[['cycle','周期',{custom:'自定义',biweekly:'双周',monthly:'月度'}],['start','开始日期'],['end','结束日期'],['model','模型',Object.fromEntries(['ALL',...(sources?.models||[])].map(m=>[m,m==='ALL'?'全部已映射模型':m]))],['calendarPolicy','日历',{natural:'自然日',cn_workday:'中国工作日'}],['scope','统计范围']];
    for(const [k,label,choices] of spec){const id='tpl-'+k;
      sections.push('<label>'+label+(choices?'<select id="'+id+'">'+Object.entries({...choices,...(!Object.hasOwn(choices,config[k])&&config[k]?{[config[k]]:config[k]}:{})}).map(([v,n])=>opt(v,n)).join('')+'</select>':'<input id="'+id+'" type="'+(['start','end'].includes(k)?'date':'text')+'" value="'+esc(config[k])+'">')+'</label>');}
    stage.insertAdjacentHTML('afterbegin','<div class="fields">'+sections.join('')+'</div>');
    for(const [k] of spec){const n=$('tpl-'+k);if(n.tagName==='SELECT')n.value=config[k]||'';n.onchange=()=>{config[k]=n.value;put();};}
  }else{
    const rows=t.items.map((r,i)=>['<input type="checkbox" aria-label="启用指标" data-include="'+i+'" '+(r.enabled?'checked':'')+'>',esc(r.metric),esc(r.window),esc(r.view),'<select aria-label="报告页" data-report-slot="'+i+'">'+['01','02','03','04'].map(k=>opt(k)).join('')+'</select>']);
    stage.insertAdjacentHTML('afterbegin',table(['启用','指标','窗口','图形','归属页'],rows));
    for(const n of stage.querySelectorAll('[data-include]'))n.onchange=()=>{t.items[+n.dataset.include].enabled=n.checked;put();};
    for(const n of stage.querySelectorAll('[data-report-slot]')){n.value=t.items[+n.dataset.reportSlot].page;n.onchange=()=>{t.items[+n.dataset.reportSlot].page=n.value;put();};}
  }
}
