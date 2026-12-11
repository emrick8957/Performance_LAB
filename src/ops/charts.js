const layout={cols:2,zoom:0,hideAxisGaps:false};
function plotPoints(item){
  const all=item.a.points.filter(p=>!layout.hideAxisGaps||!['非统计日','指标缺失'].includes(p.status));
  return layout.zoom?all.slice(-layout.zoom):all;
}
function chartSvg(item) {
  const styles=getComputedStyle(document.documentElement),color=name=>styles.getPropertyValue(name).trim();
  const theme={ink:color('--ink'),line:color('--line'),muted:color('--muted'),accent:color('--accent'),blue:color('--blue'),green:color('--green'),danger:'#a3283c'};
  const pts=plotPoints(item),values=pts.map(p=>p.value).filter(Number.isFinite),min=Math.min(...values),max=Math.max(...values);
  const low=values.length?min:0,high=values.length?max:1,pad=high===low?Math.max(1,Math.abs(high)*.05):(high-low)*.08;
  const x=i=>58+(pts.length<2?.5:i/(pts.length-1))*530;
  const y=v=>152-(v-low+pad)/(high-low+2*pad)*108;
  const name=item.spec.name+(item.spec.window?' · '+item.spec.window:'');
  let svg='<svg class="chart" tabindex="0" xmlns="http://www.w3.org/2000/svg" width="610" height="198" viewBox="0 0 610 198" role="img" font-family="'+esc(getComputedStyle(document.body).fontFamily)+'" font-size="12" aria-label="'+esc(name)+'"><rect width="610" height="198" fill="white"/><text x="14" y="22" fill="' + theme.ink + '">'+esc(name)+'　'+esc(item.spec.unit)+'</text>';
  for(let j=0;j<3;j++){const v=low+(high-low)*j/2;if(high===low&&j)continue;svg+='<path d="M58 '+y(v)+' H588" stroke="' + theme.line + '"/><text x="55" y="'+(y(v)+4)+'" text-anchor="end" font-size="10">'+esc(fmt(v))+'</text>';}
  if(values.length){const avg=values.reduce((a,b)=>a+b,0)/values.length;svg+='<path d="M58 '+y(avg)+' H588" stroke="' + theme.muted + '" stroke-dasharray="5 4"/><text x="584" y="36" text-anchor="end" font-size="10" fill="' + theme.muted + '">虚线 · 可视日均 '+esc(fmt(avg))+'</text>';}
  let previous=false,d='';
  pts.forEach((p,i)=>{if(Number.isFinite(p.value)){d+=(previous?'L':'M')+x(i)+' '+y(p.value)+' ';previous=true;}else if(!layout.hideAxisGaps){previous=false;}});
  svg+='<path fill="none" stroke="' + theme.accent + '" stroke-width="2" d="'+d+'"/>';
  pts.forEach((p,i)=>{if(Number.isFinite(p.value))svg+='<circle cx="'+x(i)+'" cy="'+y(p.value)+'" r="2.6" fill="' + theme.accent + '"/>';});
  const summary=item.a.summary;
  if(summary.min!==summary.max){
    for(const [val,day,extreme] of [[summary.min,summary.minDates?.[0],'最小'],[summary.max,summary.maxDates?.[0],'最大']]){
      const i=pts.findIndex(p=>p.date===day);if(i<0)continue;
      const best=summary.direction==='低'?extreme==='最小':extreme==='最大',color=summary.direction?(best?theme.green:theme.danger):theme.muted;
      svg+='<circle cx="'+x(i)+'" cy="'+y(val)+'" r="4" fill="'+color+'"/><text x="'+x(i)+'" y="'+(y(val)+(extreme==='最大'?-8:13))+'" text-anchor="'+(i===0?'start':i===pts.length-1?'end':'middle')+'" font-size="11" fill="'+color+'">'+(summary.direction?(best?'较优':'较劣'):extreme)+' '+esc(fmt(val))+'</text>';
    }
  }
  const ticks=new Set([0,Math.floor((pts.length-1)/2),pts.length-1]);
  for(const i of ticks)if(pts[i])svg+='<text x="'+x(i)+'" y="176" text-anchor="'+(pts.length>1&&i===pts.length-1?'end':'middle')+'" font-size="12">'+esc(pts[i].date)+'</text>';
  if(!values.length)svg+='<text x="300" y="93" text-anchor="middle">当前视图无有效数值</text>';
  return svg+'<line class="cursor" visibility="hidden" stroke="#8696ab" stroke-dasharray="3 3" y1="40" y2="154"/></svg>';
}
function statText(item){
  const s=item.a.summary;
  return '最新 '+fmt(s.last?.value)+'　最低 '+fmt(s.min)+' '+(s.minDates||[]).join('、')+'　最高 '+fmt(s.max)+' '+(s.maxDates||[]).join('、')+'　覆盖 '+fmt(s.observed)+' / '+fmt(s.expected);
}
function chartCard(item,i){
  return '<article class="panel" data-chart="'+i+'"><div class="panelhead"><h3>'+esc(item.spec.name)+' <small>'+esc(item.spec.window)+'</small></h3><button type="button" data-expand="'+i+'">放大</button></div><div class="panelbody"><div class="stats">'+esc(statText(item))+'</div>'+chartSvg(item)+'<div class="hover" aria-live="polite"></div></div></article>';
}
function linkCharts(host,series){
  function track(day){for(const node of host.querySelectorAll('[data-chart]')){
    const pts=plotPoints(series[+node.dataset.chart]),index=pts.findIndex(p=>p.date===day),pt=pts[index],line=node.querySelector('.cursor');
    line.setAttribute('visibility',pt?'visible':'hidden');
    if(pt){const x=58+(pts.length<2?.5:index/(pts.length-1))*530;line.setAttribute('x1',x);line.setAttribute('x2',x);}
    node.querySelector('.hover').textContent=pt?pt.date+'　'+fmt(pt.value)+'　'+pt.status:'';
  }}
  for(const n of host.querySelectorAll('[data-chart]')){
    const svg=n.querySelector('svg'),item=series[+n.dataset.chart],pts=plotPoints(item);let index=0;
    const choose=i=>{index=Math.max(0,Math.min(pts.length-1,i));if(pts[index])track(pts[index].date);};
    svg.onpointermove=e=>{const r=svg.getBoundingClientRect();choose(Math.round((((e.clientX-r.left)*610/r.width)-58)/530*(pts.length-1)));};
    svg.onpointerleave=()=>track(null);svg.onblur=()=>track(null);svg.onfocus=()=>choose(index);
    svg.onkeydown=e=>{if(['ArrowLeft','ArrowRight','Home','End','Enter'].includes(e.key)){e.preventDefault();if(e.key==='Enter'&&pts[index])showLineage(item.spec.key,pts[index].date,'a').catch(error=>notice(error.message));else choose(e.key==='Home'?0:e.key==='End'?pts.length-1:index+(e.key==='ArrowRight'?1:-1));}};
    svg.onclick=()=>{if(pts[index])showLineage(item.spec.key,pts[index].date,'a').catch(error=>notice(error.message));};
    n.querySelector('[data-expand]').onclick=()=>{detail(item.spec.name,chartCard(item,+n.dataset.chart));$('detail').querySelector('[data-expand]').hidden=true;linkCharts($('detail'),series);};
  }
}
