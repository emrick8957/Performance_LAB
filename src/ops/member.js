function csvCell(value){let s=String(value??'');if(/^\s*[=+@\-\t\r]/.test(s)&&typeof value!=='number')s="'"+s;return '"'+s.replaceAll('"','""')+'"';}
async function memberExport(kind){
  const e=analysis.executed;if(!e)throw Error('请先执行分析');
  const nodes=[...document.querySelectorAll('#results article svg.chart')];
  const svg=nodes.length?nodes.map(n=>{const copy=n.cloneNode(true);copy.querySelector('.cursor')?.setAttribute('visibility','hidden');return new XMLSerializer().serializeToString(copy);}):e.result.map(chartSvg);
  const rows=detailRows(),side=analysis.period,cols=layout.cols;
  let compared=null;
  if(analysis.tab==='compare')compared=[['指标','窗口','单位','A期','B期','差值','差值单位','变化率（%）','可比性说明','快照'],...e.result.map(s=>[s.spec.name,s.spec.window,s.spec.unit,s.a.summary.value,s.b.summary.value,s.comparison.delta,s.comparison.deltaUnit,s.comparison.rate,s.comparison.reasons.join('、'),e.snapshot])];
  const heads=['期间','来源','模型','日期','指标','窗口','数值','单位','状态','快照'];
  const blob=kind==='csv'?new Blob(['\uFEFF',(compared||[heads,...rows.map(r=>[side.toUpperCase(),sourceNames[e.query.source],e.query.model,r.date,r.name,r.window,r.value,r.unit,r.status,e.snapshot])]).map(r=>r.map(csvCell).join(',')).join('\r\n')],{type:'text/csv;charset=utf-8'}):await imageSheet(svg,cols);
  const right=await api('export',{snapshot:e.snapshot,query:e.query});
  if(analysis.executed!==e||right.queryId!==e.queryId||right.snapshot!==e.snapshot)throw Error('结果已变化，请重试。');
  saveFile('指标分析_'+e.query.start+'_'+e.query.end+'_'+e.snapshot+'.'+kind,blob);
}
memberControls=()=>{
  $('memberTemplate').innerHTML=btn('saveTemplate','保存分析模板')+' '+btn('deleteTemplate','删除我的模板');
  $('memberOutput').innerHTML=btn('csv','明细 CSV')+' '+btn('png','趋势 PNG');
  on('csv',()=>memberExport('csv'));on('png',()=>memberExport('png'));
  on('saveTemplate',async()=>{const name=prompt('分析模板名称')?.trim();if(!name)return;
    const rec=analysis.templates.find(r=>r.name===name&&r.owner==='lab');
    if(rec&&!rec.deleted&&!confirm('覆盖该名称的当前修订？'))return;
    await api('analysis-templates',{name,revision:rec?.revision||0,value:{keys:selectedKeys(),layout:{...layout}}});
    await refreshTemplates();notice('分析模板已保存。');
  });
  on('deleteTemplate',async()=>{const rec=analysis.templates[$('templates').value];if(rec?.owner!=='lab')throw Error('请选择自己的模板');
    if(!confirm('删除所选分析模板？'))return;await api('analysis-templates',{name:rec.name,revision:rec.revision,value:null});await refreshTemplates();notice('模板已删除。');
  });
};
