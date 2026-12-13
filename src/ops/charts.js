const layout={cols:2,zoom:0,hideAxisGaps:false};
const periodOperators={SUM:'周期累计',OBS_AVG:'日值平均',MAX:'周期最大值',MIN:'周期最小值',LATEST:'期内最近快照'};
const shortDate=date=>date?date.slice(5):'—';
function metricFmt(value){
  if(!Number.isFinite(value))return '—';
  if(value!==0&&Math.abs(value)<0.00001)return value.toPrecision(5);
  return new Intl.NumberFormat('zh-CN',{maximumFractionDigits:5}).format(value);
}
function chartStats(item){
  const s=item.a.summary,d=item.spec,preferred=s.direction==='低',directional=!!s.direction;
  const extreme=(low,label,tone)=>{
    const dates=(low?s.minDates:s.maxDates)||[];
    return {label,value:low?s.min:s.max,date:shortDate(dates[0])+(dates.length>1?' 等 '+dates.length+' 日':''),tone};
  };
  return [
    {label:'最近有效值',value:s.last?.value,date:shortDate(s.last?.date),tone:''},
    {label:(periodOperators[d.op]||'周期汇总')+(s.partial?'（部分）':''),value:s.value,date:d.unit,tone:''},
    extreme(directional?preferred:false,directional?'周期较优值':'周期最大值',directional?'good':''),
    extreme(directional?!preferred:true,directional?'周期较劣值':'周期最小值',directional?'bad':'')
  ];
}
function plotPoints(item,view=layout){
  const points=view.hideAxisGaps?item.a.points.filter(p=>!['非统计日','指标缺失'].includes(p.status)):item.a.points;
  return view.zoom?points.slice(-view.zoom):points;
}
function chartTheme(){
  const styles=getComputedStyle(document.documentElement),color=(n,f)=>styles.getPropertyValue(n).trim()||f;
  return {ink:color('--ink','#182d3d'),line:color('--line','#dce5eb'),muted:color('--muted','#647989'),
    accent:color('--accent','#087e90'),blue:color('--blue','#246f9d'),green:color('--green','#17754b'),
    danger:'#a3283c',warn:color('--warn','#9a6419'),font:getComputedStyle(document.body).fontFamily};
}
function chartGeometry(item,view=layout,width=610){
  const points=plotPoints(item,view),values=points.map(p=>p.value).filter(Number.isFinite);
  const min=values.length?Math.min(...values):0,max=values.length?Math.max(...values):1;
  const pad=(max-min)*.14||Math.max(1,Math.abs(max)*.1),lo=min>=0?Math.max(0,min-pad):min-pad,hi=max+pad;
  const height=198,left=width<420?52:72,right=width-22,top=25,bottom=152;
  return {points,values,lo,hi,width,height,left,right,top,bottom,
    x:i=>points.length<=1?(left+right)/2:left+i*(right-left)/(points.length-1),
    y:v=>bottom-(bottom-top)*(v-lo)/(hi-lo)};
}
function chartSvg(item,view=layout,embedded=null,plotWidth=610){
  const t=chartTheme(),g=chartGeometry(item,view,plotWidth),{points,values,x,y,left,right,top,bottom,width,height,lo,hi}=g,s=item.a.summary,d=item.spec;
  const tx=(xx,yy,value,anchor='start',color=t.muted,size=10.5,extra='')=>'<text x="'+xx+'" y="'+yy+'" text-anchor="'+anchor+'" font-size="'+size+'" fill="'+color+'" '+extra+'>'+esc(value)+'</text>';
  const name=d.name+' · '+d.window+' 日值趋势',pos=embedded?' x="'+embedded.x+'" y="'+embedded.y+'" width="'+embedded.width+'" height="'+embedded.height+'"':' width="'+width+'" height="'+height+'"';
  let svg='<svg class="chart" tabindex="0" xmlns="http://www.w3.org/2000/svg"'+pos+' viewBox="0 0 '+width+' '+height+'" role="img" font-family="'+esc(t.font)+'" font-size="12" aria-label="'+esc(name)+'"><rect width="'+width+'" height="'+height+'" fill="white"/>';
  for(let i=0;i<5;i++){const v=lo+(hi-lo)*i/4;
    svg+='<line x1="'+left+'" x2="'+right+'" y1="'+y(v)+'" y2="'+y(v)+'" stroke="'+t.line+'" stroke-dasharray="2 3"/>'+tx(left-6,y(v)+3,metricFmt(Number(v.toPrecision(4))),'end');
  }
  if(values.length){
    const avg=values.reduce((a,b)=>a+b,0)/values.length;
    svg+='<line x1="'+left+'" x2="'+right+'" y1="'+y(avg)+'" y2="'+y(avg)+'" stroke="'+t.muted+'" stroke-dasharray="5 4" data-reference="visible-average"/>';
  }
  let path='',move=true,marks='';
  points.forEach((p,i)=>{
    if(Number.isFinite(p.value)){
      const xx=x(i),yy=y(p.value);path+=(move?'M':'L')+xx+' '+yy+' ';move=false;
      const extreme=s.min!==s.max&&(p.date===s.maxDates?.[0]||p.date===s.minDates?.[0]),above=p.value===s.max,best=s.direction==='低'?p.value===s.min:p.value===s.max;
      const color=extreme?(s.direction?(best?t.green:t.danger):t.muted):t.accent;
      marks+='<circle cx="'+xx+'" cy="'+yy+'" r="'+(extreme?4.2:2.5)+'" fill="'+color+'" stroke="white" stroke-width="1" data-value-point="'+esc(p.date)+'"/>';
      if(extreme){const anchor=xx<left+55?'start':xx>right-55?'end':'middle';
        marks+=tx(xx,above?yy-7:yy+13,(s.direction?(best?'较优 ':'较劣 '):(above?'最大 ':'最小 '))+metricFmt(Number(p.value.toPrecision(5))),anchor,color,10.5);}
    }else if(!view.hideAxisGaps)move=true;
  });
  svg+='<path fill="none" stroke="'+t.accent+'" stroke-width="2.2" d="'+path+'" data-series-line="true"/>'+marks;
  const crossYear=points[0]?.date.slice(0,4)!==points.at(-1)?.date.slice(0,4);
  const tickWidth=view.tickWidth||width,labelWidth=crossYear?96:54;
  const slots=Math.max(1,Math.min(6,Math.floor((tickWidth-(tickWidth<420?52:72)-22)/labelWidth)));
  const step=Math.max(1,Math.ceil((points.length-1)/slots));
  points.forEach((p,i)=>{
    if(i===0||i===points.length-1||(i%step===0&&points.length-1-i>=step*.65)){
      const anchor=points.length<=1?'middle':i===0?'start':i===points.length-1?'end':'middle';
      svg+=tx(x(i),185,crossYear?p.date:shortDate(p.date),anchor,t.muted,11,'data-axis-date="'+esc(p.date)+'"');
    }
  });
  if(!values.length)svg+=tx((left+right)/2,95,points.length?'当前区间无有效值':'当前筛选下无可显示日期','middle');
  return svg+'<g class="cursor" visibility="hidden" pointer-events="none"><line y1="'+top+'" y2="'+bottom+'" stroke="'+t.blue+'" stroke-dasharray="3 3"/><text y="15" font-size="11" fill="'+t.ink+'" paint-order="stroke" stroke="white" stroke-width="3"></text></g></svg>';
}
function coverageLabel(summary){
  const fraction=summary.observed+'/'+summary.expected;
  return '周期覆盖 '+fraction+(summary.expected?'（'+metricFmt(100*summary.observed/summary.expected)+'%）':'（无应统计日）');
}
function chartCard(item,i,enlarged=false){
  const d=item.spec,s=item.a.summary,reasons=(s.reasons||[]).join('、')||(s.partial?'部分应统计日无有效值':'');
  const canPNG=!!memberExportSingle&&!!analysis.catalog?.canExport;
  const duplicate=analysis.executed?.result.some(({spec})=>spec.key!==d.key&&spec.name===d.name&&spec.window===d.window);
  const definition=enlarged||duplicate?[d.window,d.grain,d.agg,d.op,duplicate?d.id:'']:[d.window,d.grain];
  return '<article class="panel ops-trend-card" data-chart="'+i+'"><div class="panelhead"><div><h3>'+esc(d.name)+' <small>'+esc(d.unit)+'</small></h3><p class="muted ops-metric-definition" title="'+esc(metricName(d))+'">'+esc(definition.filter(Boolean).join(' · '))+'</p></div><div class="row">'+
    (enlarged?'':'<button type="button" data-expand="'+i+'">放大</button>')+(canPNG?'<button type="button" data-chart-png="'+i+'">PNG</button>':'')+'</div></div>'+
    '<div class="panelbody"><div class="ops-stat-grid">'+chartStats(item).map(k=>'<div class="ops-stat"><span>'+esc(k.label)+'</span><strong class="ops-'+k.tone+'">'+esc(metricFmt(k.value))+'</strong><small>'+esc(k.date)+'</small></div>').join('')+'</div>'+
    chartSvg(item)+'<div class="hover sr" aria-live="polite"></div><div class="ops-chart-foot"><div class="ops-legend"><span class="ops-dot">日值</span><span class="ops-ref">可视日均</span></div><span class="'+(s.partial?'ops-analysis-warning':'muted')+'" title="'+esc(reasons)+'">'+esc(coverageLabel(s))+'</span></div>'+
    (s.partial?'<p class="ops-analysis-warning ops-gap">'+esc(reasons)+'</p>':'')+'</div></article>';
}
const chartWidth=svg=>Math.min(610,Math.max(280,Math.round(svg.clientWidth)));
const chartResize=new ResizeObserver(entries=>{
  for(const {target} of entries){
    if(analysis.executed&&[...target.querySelectorAll('svg.chart')].some(svg=>svg.clientWidth&&svg.viewBox.baseVal.width!==chartWidth(svg)))linkCharts(target,analysis.executed.result);
  }
});
function linkCharts(host,series){
  chartResize.observe(host);
  function track(day){
    for(const node of host.querySelectorAll('[data-chart]')){
      const item=series[+node.dataset.chart],g=chartGeometry(item,layout,node.querySelector('svg').viewBox.baseVal.width),i=g.points.findIndex(p=>p.date===day),p=g.points[i],cursor=node.querySelector('.cursor');
      cursor.setAttribute('visibility',p?'visible':'hidden');
      if(p){
        const xx=g.x(i),line=cursor.querySelector('line'),label=cursor.querySelector('text');
        line.setAttribute('x1',xx);line.setAttribute('x2',xx);
        label.setAttribute('x',xx);label.setAttribute('text-anchor',xx<g.left+120?'start':xx>g.right-120?'end':'middle');
        label.textContent=p.date+' · '+(Number.isFinite(p.value)?metricFmt(p.value)+' '+item.spec.unit:p.status);
      }
      node.querySelector('.hover').textContent=p?p.date+' · '+(Number.isFinite(p.value)?metricFmt(p.value)+' '+item.spec.unit:p.status):'';
    }
  }
  for(const n of host.querySelectorAll('[data-chart]')){
    const item=series[+n.dataset.chart],current=n.querySelector('svg'),width=chartWidth(current);
    if(current.viewBox.baseVal.width!==width)current.outerHTML=chartSvg(item,layout,null,width);
    const svg=n.querySelector('svg'),g=chartGeometry(item,layout,width),pts=g.points;let index=0;
    const choose=i=>{if(!pts.length)return;index=Math.max(0,Math.min(pts.length-1,i));track(pts[index].date);};
    const pointerIndex=e=>{
      const p=svg.createSVGPoint();p.x=e.clientX;p.y=e.clientY;
      const matrix=svg.getScreenCTM();if(!matrix)return index;
      return Math.round((p.matrixTransform(matrix.inverse()).x-g.left)/(g.right-g.left)*(pts.length-1));
    };
    const open=()=>{if(pts[index])showLineage(item.spec.key,pts[index].date,'a').catch(error=>notice(error.message));};
    svg.onpointermove=e=>choose(pointerIndex(e));svg.onpointerleave=()=>track(null);svg.onblur=()=>track(null);svg.onfocus=()=>choose(index);
    svg.onkeydown=e=>{if(['ArrowLeft','ArrowRight','Home','End','Enter',' '].includes(e.key)){e.preventDefault();if(e.key==='Enter'||e.key===' ')open();else choose(e.key==='Home'?0:e.key==='End'?pts.length-1:index+(e.key==='ArrowRight'?1:-1));}};
    svg.onclick=e=>{choose(pointerIndex(e));open();};
    const expand=n.querySelector('[data-expand]');if(expand)expand.onclick=()=>{detail(item.spec.name,chartCard(item,+n.dataset.chart,true));linkCharts($('detail'),series);};
    const png=n.querySelector('[data-chart-png]');if(png)png.onclick=()=>memberExportSingle?.(+n.dataset.chart,width).catch(error=>notice(error.message));
  }
}
function wrapChartText(value,budget=98){
  const lines=[];let line='',width=0;
  for(const char of String(value??'')){const size=char.codePointAt(0)>255?1:.57;if(width+size>budget&&line){lines.push(line);line='';width=0;}line+=char;width+=size;}
  if(line||!lines.length)lines.push(line);return lines;
}
function chartExportSvg(item,executed,view=layout){
  const t=chartTheme(),d=item.spec,s=item.a.summary,q=executed.query,points=plotPoints(item,view),w=900;
  const tx=(x,y,value,size=15,color=t.ink,weight=400)=>'<text x="'+x+'" y="'+y+'" font-size="'+size+'" fill="'+color+'" font-weight="'+weight+'">'+esc(value)+'</text>';
  let body='',y=29;
  const line=(value,size=15,color=t.ink,budget=98,weight=400)=>{for(const v of wrapChartText(value,budget)){body+=tx(20,y,v,size,color,weight);y+=size+5;}};
  line(d.name+' · '+d.unit,22,t.ink,38,650);
  line([d.window,d.grain,d.agg,d.op].filter(Boolean).join(' · '),14,t.muted);
  line(q.model+' · '+sourceNames[q.source]+(q.raw?' · '+q.raw:''),14,t.muted,62);
  line(executedPeriods(item)+' · '+calendarName(q.calendar),13,t.muted,75);
  line('快照 '+executed.snapshot+(executed.stale?' · 已有新版本，本图沿用分析时的数据':''),13,t.muted,75);
  const top=y+8;
  chartStats(item).forEach((k,i)=>{
    const x=20+i*218,tone=k.tone==='good'?t.green:k.tone==='bad'?t.danger:t.ink;
    body+=tx(x,top,k.label,13,t.muted);
    const value=metricFmt(k.value);body+=tx(x,top+29,value,value.length>17?12:value.length>11?16:23,tone,650);
    body+=tx(x,top+48,k.date,13,t.muted);
    if(i)body+='<line x1="'+(x-10)+'" x2="'+(x-10)+'" y1="'+(top-14)+'" y2="'+(top+54)+'" stroke="'+t.line+'"/>';
  });
  const plotY=top+61,plotHeight=279;
  body+=chartSvg(item,view,{x:18,y:plotY,width:864,height:plotHeight});
  y=plotY+plotHeight+12;
  body+='<circle cx="24" cy="'+(y-5)+'" r="4" fill="'+t.accent+'"/>'+tx(34,y,'日值',14,t.muted)+'<line x1="102" x2="129" y1="'+(y-5)+'" y2="'+(y-5)+'" stroke="'+t.muted+'" stroke-dasharray="5 4"/>'+tx(135,y,'可视日均',14,t.muted)+tx(652,y,coverageLabel(s),14,s.partial?t.warn:t.muted);
  y+=22;
  line((points.length?'可视 '+points[0].date+' 至 '+points.at(-1).date:'当前筛选下无可显示日期')+(view.hideAxisGaps?' · 已隐藏非统计日及指标缺失日':''),13,t.muted,66);
  if(s.partial)line((s.reasons||[]).join('、')||'部分应统计日无有效值',13,t.warn,65);
  return '<svg xmlns="http://www.w3.org/2000/svg" width="'+w+'" height="'+(y+8)+'" viewBox="0 0 '+w+' '+(y+8)+'" font-family="'+esc(t.font)+'"><rect width="100%" height="100%" fill="white"/>'+body+'</svg>';
}
