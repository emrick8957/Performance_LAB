async function memberExport(kind,index=null,cardWidth=null){
  const e=analysis.executed;if(!e)throw Error('请先执行分析');
  const view={...layout},tab=analysis.tab;
  let blob;
  if(kind==='csv'){
    const q=e.query,meta=s=>[s.spec.key,s.spec.op,s.spec.grain,s.spec.agg,calendarName(q.calendar),executedPeriods(s),
      s.a.summary.observed+'/'+s.a.summary.expected,s.b.summary.observed+'/'+s.b.summary.expected];
    const tail=['配置键','周期算子','粒度','聚合','统计日历','执行周期','A覆盖','B覆盖'];
    let head,rows;
    if(tab==='compare'){
      head=['指标','窗口','单位','A期','B期','差值','差值单位','变化率（%）','可比性说明','快照','模型','来源',...tail];
      rows=e.result.map(s=>[s.spec.name,s.spec.window,s.spec.unit,s.a.summary.value,s.b.summary.value,s.comparison.delta,
        s.comparison.deltaUnit,s.comparison.rate,comparisonNote(s),e.snapshot,q.model,sourceNames[q.source],...meta(s)]);
    }else{
      head=['期间','来源','模型','日期','指标','窗口','数值','单位','状态','快照',...tail,'可比性说明'];
      const series=new Map(e.result.map(s=>[s.spec.key,s]));
      rows=detailRows(tab==='detail').map(r=>[r.side.toUpperCase(),sourceNames[q.source],q.model,r.date,r.name,r.window,
        r.value,r.unit,r.status,e.snapshot,...meta(series.get(r.key)),comparisonNote(series.get(r.key))]);
    }
    blob=new Blob(['\uFEFF',[head,...rows].map(r=>r.map(csvCell).join(',')).join('\r\n')],{type:'text/csv;charset=utf-8'});
  }
  else{
    const series=index===null?e.result:[e.result[index]];
    if(!series.length||series.some(s=>!s))throw Error('图表已不可用，请重新分析');
    const svgs=series.map(s=>{
      const svg=$('results').querySelector('[data-chart="'+e.result.indexOf(s)+'"] svg.chart');
      return chartExportSvg(s,e,{...view,tickWidth:cardWidth||svg?.viewBox.baseVal.width});
    });
    blob=await imageSheet(svgs,index===null?view.cols:1);
  }
  // All downloads, including a single card and the enlarged card, revalidate the exact executed query.
  const right=await api('export',{snapshot:e.snapshot,query:e.query});
  if(analysis.executed!==e||right.queryId!==e.queryId||right.snapshot!==e.snapshot)throw Error('结果已变化，请重试。');
  const suffix=index===null?'':'_'+String(index+1).padStart(2,'0');
  saveFile('指标分析_'+e.query.start+'_'+e.query.end+'_'+e.snapshot+suffix+'.'+kind,blob);
}
memberExportSingle=(index,width)=>memberExport('png',index,width);
memberDownloads=allowed=>{
  const output=$('memberOutput');output.replaceChildren();
  if(!allowed)return;
  output.innerHTML=btn('csv','明细 CSV')+' '+btn('png','趋势 PNG');
  on('csv',()=>memberExport('csv'));on('png',()=>memberExport('png'));
};
memberTemplateState=()=>{
  const rec=analysis.templates[$('templates').value];
  $('deleteTemplate').disabled=!rec||rec.owner!=='lab'||rec.deleted===true;
  $('saveTemplate').disabled=!selectedKeys().length;
};
memberControls=()=>{
  $('memberTemplate').innerHTML=btn('saveTemplate','另存为模板')+' '+btn('deleteTemplate','删除我的模板');
  on('saveTemplate',async()=>{
    if(!selectedKeys().length)throw Error('请选择至少一个指标');
    const name=prompt('分析模板名称')?.trim();if(!name)return;
    const rec=analysis.templates.find(r=>r.name===name&&r.owner==='lab');
    if(rec&&!rec.deleted&&!confirm('覆盖该名称的当前修订？'))return;
    await api('analysis-templates',{name,revision:rec?.revision||0,value:{keys:selectedKeys(),layout:{...layout}}});
    await refreshTemplates();const index=analysis.templates.findIndex(r=>r.name===name&&r.owner==='lab'&&!r.deleted);
    if(index>=0)$('templates').value=String(index);memberTemplateState();notice('分析模板已保存。');
  });
  on('deleteTemplate',async()=>{
    const rec=analysis.templates[$('templates').value];if(rec?.owner!=='lab'||rec.deleted)throw Error('请选择自己的模板');
    if(!confirm('删除所选分析模板？'))return;await api('analysis-templates',{name:rec.name,revision:rec.revision,value:null});await refreshTemplates();notice('模板已删除。');
  });
};
