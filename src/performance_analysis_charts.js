// Ephemeral chart views. Key by panel, since two panels can display the same metric.
function paPlotState(sync=true) {
  return {sync,last:0,views:paCharts.map(()=>({x:100,y:100,offset:0})),highlight:null,expanded:false,styles:new Map()};
}

const paPlots=(()=>{
  const titles=['吞吐表现','首 Token 时延','后续 Token 时延','吞吐 / 资源效率'];
  const scales=[80,90,100,110,120,130,140,150,160,170,180,200,250,300,400,600,800,1000,1200,1600];
  const palette=['#7050bd','#08845b','#c46208','#2762c8','#b8366d','#008599','#865628','#524ea6'];
  const symbols=['●','◆','▲','■','▼','✚'];
  const shapes=['M0 -4.5A4.5 4.5 0 1 0 0 4.5A4.5 4.5 0 1 0 0 -4.5',
    'M0 -5L5 0L0 5L-5 0Z','M0 -5L5 4H-5Z','M-4 -4H4V4H-4Z',
    'M-5 -4H5L0 5Z','M-2 -5H2V-2H5V2H2V5H-2V2H-5V-2H-2Z'];
  const lineStyles=[
    {border:'solid',dash:''}, {border:'dashed',dash:'8 4'}, {border:'dotted',dash:'2 4'},
  ];
  // Keep the assignment for the current analysis even when a group is hidden or unchecked.
  function assignStyles(){
    const styles=state().styles;
    for(const {group} of paActive){
      if(!styles.has(group.key))styles.set(group.key,styles.size);
    }
  }
  const slot=i=>state().styles.get(paActive[i].group.key);
  const number=i=>'#'+String(slot(i)+1).padStart(2,'0');
  const color=i=>palette[slot(i)%palette.length];
  const shape=i=>(slot(i)%palette.length+Math.floor(slot(i)/palette.length))%shapes.length;
  const lineStyle=i=>lineStyles[Math.floor(slot(i)/(palette.length*shapes.length))%lineStyles.length];
  const key=i=>'<span class="pa-symbol" aria-hidden="true" style="color:'+color(i)+'">'+symbols[shape(i)]+'</span>';
  const state=()=>paState.plots;
  const selected=()=>paActive.findIndex(a=>a.group.key===state().highlight);
  const panels=()=>document.querySelectorAll('#pa-plots [data-pa-panel]');
  const written=new WeakMap();
  let observer,measureContext;
  function measure(text){
    if(!measureContext){
      measureContext=document.createElement('canvas').getContext('2d');
      measureContext.font='12px "Segoe UI","Microsoft YaHei UI",sans-serif';
    }
    return Math.ceil(measureContext.measureText(text).width)+2;
  }

  // Use projected group values, including variable axes and mixed prefix counts.
  function describe(a) {
    const {values:v,tag,anchor}=a.group.row, axis=paState.axis;
    const fixed=(k,label)=>axis===k?'变'+label:typeof v[k][0]==='number'?paAxisValue(v[k][0],k):v[k][0];
    const io=fixed('input','输入')+'/'+fixed('output','输出');
    const prefix=axis==='prefix'?'变前缀':'前缀 '+(typeof v.prefix[0]==='number'?paAxisValue(v.prefix[0],'prefix'):v.prefix[0]);
    const rate=axis==='rate'?'并发 '+(a.group.points[0].c??'待核'):'请求速率 '+v.rate.join('、')+' req/s';
    const g='前缀数量 '+(anchor?'随比例变化':v.g.length>1?v.g.length+' 种':v.g[0]);
    const nc=v.nc.length>1?'变化':String(v.nc[0]).replace(/\/1$/,'');
    return {model:v.model.join('、'),version:v.version.join('、'),io,prefix,rate,g,nc,tag};
  }
  function legend(){
    const entries=paActive.map(describe);
    const common=['rate','g'].filter(k=>entries.every(e=>e[k]===entries[0][k]));
    const info=entries.map(e=>[e.io,e.prefix,'N/C '+e.nc,
      ...['rate','g'].filter(k=>!common.includes(k)).map(k=>e[k]),e.tag].filter(Boolean).join(' · '));
    const identities=entries.map((e,i)=>JSON.stringify([e.model,e.version,info[i]]));
    const counts=new Map();
    for(const id of identities)counts.set(id,(counts.get(id)||0)+1);
    const details=state().expanded,locked=selected();
    const rows=entries.map((e,i)=>{
      const a=paActive[i],label=paGroupName(a.group);
      // Fall back to the existing permission-aware disambiguation for similar loads.
      const description=counts.get(identities[i])>1?label:info[i];
      const code=number(i);
      const button='<button type="button" data-pa-key="'+i+'" data-curve="'+i+'" data-pa-number="'+code+'" '+paRead+
        ' aria-pressed="'+(i===locked)+'" title="'+paAttr('工况 '+code+' · '+e.model+' · '+label)+'">'+
        '<span class="pa-key-sample"><b class="pa-key-number">'+code+'</b>'+
        '<span class="pa-key-line" aria-hidden="true" style="color:'+color(i)+';border-top-style:'+lineStyle(i).border+'"></span>'+key(i)+'</span>'+
        '<span class="pa-name"><strong>'+esc(e.model)+'</strong><span>'+esc(e.version)+'</span><small>'+esc(description)+'</small></span></button>';
      if(!details)return button;
      return [button,paFmt(a.peaks[0]?.rep.qps,4),a.peaks.map(l=>paAxisValue(l.x)).join('、')||'—',
        a.levels.length===1?'单档':esc(paRange(a.drop))];
    });
    return '<div class="pa-key-head"><b>工况图例</b><small>编号对应四张图</small><small>'+
      esc(common.map(k=>entries[0][k]).join(' · '))+'</small><span class="spacer"></span>'+
      '<small data-pa-hint>点击图例突出对应工况</small><button data-pa-unlock '+paRead+'>取消突出</button>'+
      '<button data-pa-peaks '+paRead+' aria-expanded="'+details+'">'+(details?'精简图例 ▴':'峰值明细 ▾')+'</button></div>'+
      (details?paTable(['工况','最高 QPS','峰值档位（'+PA.axes[paState.axis]+'）','首次回落'],rows,true):
        '<div class="pa-keys">'+rows.join('')+'</div>');
  }
  function emphasize(i=selected()){
    const area=$('pa-plots');
    if(!area)return;
    const locked=selected();
    for(const item of area.querySelectorAll('[data-curve]')){
      const n=+item.dataset.curve;
      item.classList.toggle('pa-muted',i>=0&&i!==n);
      if(item.hasAttribute('data-pa-key'))item.setAttribute('aria-pressed',String(n===locked));
    }
    const reset=area.querySelector('[data-pa-unlock]');
    if(reset){
      reset.hidden=locked<0;
      area.querySelector('[data-pa-hint]').hidden=locked>=0;
    }
  }
  function slider(i,axis){
    const v=state().views[i][axis],x=axis==='x',label=x?'横向':'纵向';
    return '<label>'+label+'<input type="range" '+paRead+' data-pa-zoom="'+axis+'" aria-label="'+titles[i]+label+'缩放" '+
      (x?'min="0" max="'+(scales.length-1)+'" step="1"':'min="70" max="180" step="10"')+
      ' value="'+(x?scales.indexOf(v):v)+'" aria-valuetext="'+v+'%"><output>'+v+'%</output></label>';
  }
  function panel(i,large=false){
    const metric=paState.metrics[i],caption=k=>PA.metrics[k][0]+' ('+paUnit(k)+')';
    const heading=large?'<b>'+titles[i]+' · '+esc(caption(metric))+'</b><button class="b7plain" data-pa-close '+paRead+'>关闭 ×</button>':
      paSelect('metric'+i,titles[i],paCharts[i].map(k=>[k,caption(k)]),metric)+
      '<button class="pa-enlarge" data-pa-open '+paRead+' aria-label="放大'+titles[i]+'" title="放大">⛶</button>';
    return '<div class="pa-chart" data-pa-panel="'+i+'"><div class="pa-chart-head">'+heading+'</div>'+
      '<div class="pa-zoom">'+slider(i,'x')+slider(i,'y')+'<button class="b7plain" '+paRead+' data-pa-reset>↻ 重置</button></div>'+
      '<div class="pa-captions"></div><div class="pa-canvas"></div></div>';
  }

  function mirror(i){
    const config=state();
    if(config.sync)for(const v of config.views)Object.assign(v,config.views[i]);
  }
  function sync(on){
    state().sync=on;
    if(on){mirror(state().last);redraw();}
  }
  function zoom(el,axis,value){
    const i=+el.dataset.paPanel,v=state().views[i],old=v.x;
    state().last=i;
    if(!axis)Object.assign(v,{x:100,y:100,offset:0});
    else if(axis==='y')v.y=value;
    else{
      v.x=scales[value];
      if(v.x<=100)v.offset=0;
      else if(v.offset>0&&v.offset<1){
        const centre=(v.offset*(old-100)+50)/old;
        v.offset=Math.max(0,Math.min(1,(centre*v.x-50)/(v.x-100)));
      }
    }
    mirror(i);
    // Keep the slider under the pointer when the row above it changes height.
    const bar=el.querySelector('.pa-zoom'),top=bar.getBoundingClientRect().top;
    redraw(state().sync?null:i);
    if(top>=0&&top<innerHeight&&!el.closest('dialog')){
      const dy=bar.getBoundingClientRect().top-top;
      if(Math.abs(dy)>=1)window.scrollBy(0,dy);
    }
  }
  function position(box,offset){
    box.scrollLeft=Math.round(offset*(box.scrollWidth-box.clientWidth));
    written.set(box,box.scrollLeft);
  }
  // Overlay scrollbars may be invisible even when more data is available.
  function addTrack(box){
    const track=document.createElement('div'),thumb=document.createElement('i');
    track.className='pa-scroll-track';
    track.setAttribute('aria-hidden','true');
    track.style.marginLeft=box.style.marginLeft;
    track.append(thumb);box.after(track);
    const span=box.scrollWidth-box.clientWidth;
    const width=Math.max(24,track.clientWidth*box.clientWidth/box.scrollWidth);
    const travel=track.clientWidth-width;
    thumb.style.width=width+'px';
    const follow=()=>{thumb.style.left=travel*box.scrollLeft/span+'px';};
    box.addEventListener('scroll',follow);
    follow();
    let grab=0;
    function move(e){
      box.scrollLeft=(e.clientX-track.getBoundingClientRect().left-grab)*span/travel;
      follow();
    }
    track.onpointerdown=e=>{
      if(e.button||!e.isPrimary)return;
      track.setPointerCapture(e.pointerId);
      grab=e.target===thumb?e.clientX-thumb.getBoundingClientRect().left:width/2;
      move(e);
    };
    track.onpointermove=e=>{if(track.hasPointerCapture(e.pointerId))move(e);};
  }
  function bindPan(box,i){
    const view=state().views[i];
    if(box.scrollWidth<=box.clientWidth)return;
    position(box,view.offset);
    if(box.clientHeight===box.offsetHeight)addTrack(box);
    box.onscroll=()=>{
      const limit=box.scrollWidth-box.clientWidth;
      if(!box.isConnected||limit<=0||written.get(box)===box.scrollLeft)return;
      written.delete(box);
      paHideTip();
      view.offset=Math.min(1,Math.max(0,box.scrollLeft/limit));
      state().last=i;
      mirror(i);
      for(const other of panels()){
        if(!state().sync&&+other.dataset.paPanel!==i)continue;
        const peer=other.querySelector('.pa-pan');
        if(peer&&peer!==box)position(peer,view.offset);
      }
    };
    let drag;
    box.onpointerdown=e=>{
      if(e.button||!e.isPrimary||e.pointerType==='touch'||box.scrollWidth<=box.clientWidth||
         e.clientY-box.getBoundingClientRect().top>=box.clientHeight)return;
      drag={id:e.pointerId,x:e.clientX,left:box.scrollLeft};
    };
    box.onpointermove=e=>{
      if(drag?.id!==e.pointerId||!e.buttons)return;
      if(!box.hasPointerCapture(e.pointerId)){
        if(Math.abs(drag.x-e.clientX)<4)return;
        box.setPointerCapture(e.pointerId);
      }
      box.scrollLeft=drag.left+drag.x-e.clientX;
    };
    box.onpointerup=box.onpointercancel=box.onlostpointercapture=()=>{drag=null;};
  }

  // Position ticks on the measured numeric domain. A second lane keeps close
  // pairs readable. In crowded runs reserve space for the final tick.
  function placeTicks(xs,X){
    const ticks=xs.map(x=>{const text=paAxisValue(x);return {x:X(x),text,half:measure(text)/2};});
    const last=ticks.at(-1),ends=[-Infinity,-Infinity],out=[];
    for(const t of ticks){
      const lane=ends.findIndex((end,i)=>t.x-t.half>=end+5&&
        (i===1||t===last||t.x+t.half+5<=last.x-last.half||t===ticks[0]));
      if(lane<0)continue;
      ends[lane]=t.x+t.half;
      out.push('<text class="pa-tick" x="'+t.x+'" y="'+(lane*16+17)+'" text-anchor="middle">'+esc(t.text)+'</text>');
    }
    return {html:out.join(''),height:Number.isFinite(ends[1])?40:25};
  }
  function vertical(metric){
    const target=metric==='ttft90'?'ttft':metric==='tpot90'?'tpot':null;
    const refs=new Map();
    let max=null;
    for(const [i,a] of paActive.entries()){
      for(const l of a.levels){
        const v=l.rep?.[metric];
        if(Number.isFinite(v))max=Math.max(max??0,v);
      }
      const v=target&&a.sharedTarget?.[target];
      if(paState.guide&&paState.slo.mode!=='off'&&v>0){
        if(!refs.has(v))refs.set(v,[]);
        refs.get(v).push(i);
      }
    }
    let high=max??0;
    for(const v of refs.keys())high=Math.max(high,v);
    const top=high*1.1||1;
    const labels=Array.from({length:5},(_,i)=>paFmt(paDisplay(metric,top*i/4),2));
    return {metric,refs,top,labels,empty:max===null};
  }
  function annotations(scale,Y,width){
    const {metric,refs}=scale,labels=[],guides=[];
    for(const [v,groups] of refs){
      const common=groups.length===paActive.length;
      const stroke=common?'#577890':color(groups[0]);
      const title=groups.map(i=>paGroupName(paActive[i].group)).join('、');
      const label='参考 '+paFmt(paDisplay(metric,v))+' '+paUnit(metric);
      guides.push('<path d="M0 '+Y(v)+'H'+width+'" stroke="'+stroke+'" stroke-dasharray="5 3"><title>'+esc(title+' · '+label)+'</title></path>');
      labels.push('<span title="'+paAttr(title)+'" style="color:'+stroke+'">┄ '+esc(label)+'</span>');
    }
    if(paState.labels&&metric==='qps'&&paActive.some(a=>a.peaks.length))labels.push('<span data-pa-peak>◎ 组内峰值</span>');
    return {guides:guides.join(''),labels:labels.join('')};
  }
  // Only the first candidate per group depends on the two thresholds.
  // Match by curve so a new band does not disturb its neighbours or the series.
  function updateBands(panel,metric,X,height){
    if(!paState.marks||!['qps','ttft90'].includes(metric))return;
    const layer=panel.querySelector('[data-bands]'),caps=panel.querySelector('.pa-captions');
    const indexed=root=>new Map([...root.querySelectorAll('[data-curve]')].map(el=>[+el.dataset.curve,el]));
    const bands=indexed(layer),labels=indexed(caps),locked=selected();
    let nextBand=null,nextLabel=caps.querySelector('[data-pa-peak]');
    for(let i=paActive.length-1;i>=0;i--){
      const a=paActive[i],z=metric==='qps'?a.yieldAt:a.delayAt;
      let rect=bands.get(i),label=labels.get(i);
      if(!z){rect?.remove();label?.remove();continue;}
      const text=(metric==='qps'?'收益递减':'时延劣化')+'候选 '+paRange(z);
      const title=number(i)+' · '+paGroupName(a.group)+' · '+text;
      if(!rect){
        rect=document.createElementNS(layer.namespaceURI,'rect');
        rect.dataset.curve=i;
        rect.dataset.paBand=metric;
        rect.setAttribute('y','14');
        rect.setAttribute('height',height);
        rect.setAttribute('fill',color(i));
        rect.setAttribute('opacity','.1');
        rect.classList.toggle('pa-muted',locked>=0&&locked!==i);
        rect.append(document.createElementNS(layer.namespaceURI,'title'));
        layer.insertBefore(rect,nextBand);
      }
      const left=X(z.x),width=X(z.y)-left;
      if(rect.getAttribute('x')!==String(left))rect.setAttribute('x',left);
      if(rect.getAttribute('width')!==String(width))rect.setAttribute('width',width);
      if(rect.firstChild.textContent!==title)rect.firstChild.textContent=title;
      nextBand=rect;
      if(!paState.labels)continue;
      if(!label){
        label=document.createElement('span');
        label.dataset.curve=i;
        label.style.color=color(i);
        label.classList.toggle('pa-muted',locked>=0&&locked!==i);
        label.innerHTML=key(i);
        label.append(document.createTextNode(''));
        caps.insertBefore(label,nextLabel);
      }
      if(label.title!==title){
        label.title=title;
        label.lastChild.data=number(i)+' · '+text;
      }
      nextLabel=label;
    }
  }
  function pointLabels(points,width,bottom){
    const used=[],texts=[],locked=selected(),values=paState.labels;
    const priority=p=>(p.i===locked?16:0)+(p.end?8:0)+(p.peak?4:0);
    const candidates=points.filter(p=>p.end||(values&&p.show)).sort((a,b)=>priority(b)-priority(a));
    // Reserve room for curve identifiers before optional numeric annotations.
    for(const p of candidates){
      if(used.length>=Math.ceil(width/30)*5)break;
      const numbered=p.end||p.i===locked;
      const labels=numbered?(values?[p.number+' · '+p.text,p.number]:[p.number]):[p.text];
      for(const text of labels){
        const half=measure(text)/2;
        if(2*half>=width)continue;
        const offsets=[[0,-15],[0,15],[half+10,0],[-half-10,0],[half+7,-14],[-half-7,-14]];
        let position;
        for(const [dx,dy] of offsets){
          const x=Math.max(half,Math.min(width-half,p.x+dx)),y=p.y+dy;
          if(y<7||y>bottom-6||used.some(t=>Math.abs(x-t.x)<half+t.half+4&&Math.abs(y-t.y)<14)||
             points.some(t=>Math.abs(x-t.x)<half+8&&Math.abs(y-t.y)<13))continue;
          position={x,y,half};
          break;
        }
        if(!position&&p.end&&p.i===locked&&text===p.number){
          position={x:Math.max(half,Math.min(width-half,p.x)),y:Math.max(7,p.y-15),half};
        }
        if(!position)continue;
        const id=numbered?' data-pa-number="'+p.number+'"':'';
        texts.push('<text class="pa-value" data-curve="'+p.i+'"'+id+' x="'+position.x+'" y="'+(position.y+4)+
          '" text-anchor="middle" fill="'+color(p.i)+'">'+esc(text)+'</text>');
        used.push(position);
        break;
      }
    }
    return texts.join('');
  }
  function series(metric,X,Y,width,bottom){
    const lines=[],dots=[],points=[];
    for(const [i,a] of paActive.entries()){
      const code=number(i),stroke=color(i),{dash}=lineStyle(i),paths=[],marks=[];
      let previous=null,last=null;
      for(const l of a.levels){
        const p=l.rep,v=p?.[metric];
        if(!Number.isFinite(v)){previous=null;continue;}
        const x=X(l.x),y=Y(v),peak=metric==='qps'&&a.peaks.includes(l);
        const text=paFmt(paDisplay(metric,v));
        paths.push((previous&&PA.compatibleMetric(previous,p,metric)?'L':'M')+x+' '+y);
        previous=p;
        last={i,x,y,text,peak,number:code,show:peak||(a.levels.length<=16&&!p.simulation)};
        points.push(last);
        const hint=['工况',code,p.model,p.runId,PA.axes[paState.axis],paAxisValue(l.x),PA.metrics[metric][0],text,paUnit(metric)].join(' ');
        marks.push('<g transform="translate('+x+' '+y+')">'+
          (peak&&paState.labels?'<circle r="7" stroke="'+stroke+'" stroke-width="1.5" fill="none"/>':'')+
          '<path d="'+shapes[shape(i)]+'" stroke="'+(p.simulation?stroke:'white')+'" stroke-width="1.3" fill="'+(p.simulation?'white':stroke)+'"/>'+
          '<circle data-pa-dot="'+paAttr(p.id)+'" data-pa-metric="'+metric+'" data-pa-number="'+code+'" data-level="'+l.x+
          '" tabindex="0" role="button" aria-label="'+paAttr(hint)+'" r="7" fill="transparent"/></g>');
      }
      if(last)last.end=true;
      const dashAttr=dash?' stroke-dasharray="'+dash+'"':'';
      lines.push('<path data-curve="'+i+'" data-pa-series="'+metric+'" data-pa-number="'+code+'" d="'+paths.join(' ')+
        '" fill="none" stroke="'+stroke+'" stroke-width="2"'+dashAttr+'/>');
      dots.push('<g data-curve="'+i+'">'+marks.join('')+'</g>');
    }
    return lines.join('')+dots.join('')+pointLabels(points,width,bottom);
  }
  function paint(panel,xs,scale,gutter,margin,rule){
    const i=+panel.dataset.paPanel,view=state().views[i],box=panel.querySelector('.pa-canvas');
    const available=box.clientWidth;
    if(available<100)return;
    const {metric,labels,top}=scale;
    if(scale.empty){if(rule)return;box.innerHTML='<p>所选分析记录没有可用的指标值</p>';return;}
    const large=!!panel.closest('dialog');
    const base=large?Math.min(320,Math.max(165,(innerHeight*.92-260)/1.8)):Math.min(235,Math.max(146,available*.34));
    const height=Math.round(base*view.y/100),bottom=14+height;
    const span=Math.max(1,Math.round((available-gutter-2*margin)*view.x/100)),width=span+2*margin;
    const lo=xs[0],hi=xs.at(-1),X=x=>margin+(lo===hi?span/2:span*(x-lo)/(hi-lo)),Y=v=>bottom-height*v/top;
    if(rule&&box.querySelector('[data-bands]')){
      updateBands(panel,metric,X,height);
      return;
    }
    const ticks=placeTicks(xs,X),size=bottom+ticks.height;
    const marks=annotations(scale,Y,width);
    panel.querySelector('.pa-captions').innerHTML=marks.labels;
    let fixed='',grid='';
    labels.forEach((text,n)=>{
      const y=Y(top*n/4);
      fixed+='<text x="'+(gutter-1)+'" y="'+(y+4)+'" text-anchor="end">'+esc(text)+'</text>';
      grid+='<path d="M0 '+y+'H'+width+'" stroke="#dce4e8"/>';
    });
    const name=PA.metrics[metric][0]+' ('+paUnit(metric)+')',axis=PA.axes[paState.axis];
    box.innerHTML='<svg class="pa-y" width="'+gutter+'" height="'+size+'" aria-hidden="true">'+fixed+'</svg>'+
      '<div class="pa-pan" style="margin-left:'+gutter+'px" '+(view.x>100?'tabindex="0" role="region" aria-label="'+paAttr(name+'，横向滚动查看档位')+'"':'')+'>'+
      '<svg width="'+width+'" height="'+size+'" data-metric="'+metric+'" role="group" aria-label="'+paAttr(name+' · '+axis)+'">'+
      grid+'<g data-bands></g>'+marks.guides+'<g transform="translate(0 '+bottom+')">'+ticks.html+'</g>'+
      series(metric,X,Y,width,bottom)+'</svg></div><div class="pa-x">'+esc(axis)+'</div>';
    updateBands(panel,metric,X,height);
    bindPan(box.querySelector('.pa-pan'),i);
  }
  function redraw(only=null,rule=null){
    const charts=panels();
    if(!charts.length||!paActive.length)return;
    paHideTip();
    const xs=[...new Set(paActive.flatMap(a=>a.levels.map(l=>l.x)))].sort((a,b)=>a-b);
    const scalesY=paState.metrics.map(vertical);
    // Same gutter when unlinking: the view must not jump by a label width.
    const gutter=Math.max(32,...scalesY.flatMap(s=>s.labels.map(t=>measure(t)+4)));
    const margin=xs.reduce((w,x)=>Math.max(w,Math.ceil(measure(paAxisValue(x))/2)+2),13);
    for(const panel of charts){
      const i=+panel.dataset.paPanel;
      if(only!==null&&only!==i)continue;
      if(rule&&paState.metrics[i]!== (rule==='gain'?'qps':'ttft90'))continue;
      if(!rule)for(const slider of panel.querySelectorAll('[data-pa-zoom]')){
        const axis=slider.dataset.paZoom,value=state().views[i][axis];
        slider.value=axis==='x'?scales.indexOf(value):value;
        slider.setAttribute('aria-valuetext',value+'%');
        slider.nextElementSibling.textContent=value+'%';
      }
      paint(panel,xs,scalesY[i],gutter,margin,rule);
    }
    if(!rule)emphasize();
  }

  function clear(){
    observer?.disconnect();
    observer=null;
    paHideTip();
  }
  function show(area,reps){
    assignStyles();
    if(selected()<0)state().highlight=null;
    area.innerHTML=reps+'<div class="pa-views"><div class="pa-legend">'+legend()+'</div>'+
      '<div class="pa-grid">'+paCharts.map((_,i)=>panel(i)).join('')+'</div>'+
      '<dialog class="pa-large" aria-label="放大曲线"></dialog></div>';
    const container=area.querySelector('.pa-views'),keys=container.querySelector('.pa-legend');
    const dialog=container.querySelector('dialog');
    container.oninput=e=>{
      const axis=e.target.dataset.paZoom;
      if(axis&&paCurrentView())zoom(e.target.closest('.pa-chart'),axis,+e.target.value);
    };
    container.onclick=e=>{
      const button=e.target.closest('button');
      if(!button||!paCurrentView())return;
      const d=button.dataset,chart=button.closest('.pa-chart');
      if('paReset' in d)zoom(chart);
      if('paKey' in d||'paUnlock' in d){
        const a=paActive[+d.paKey];
        state().highlight=a&&state().highlight!==a.group.key?a.group.key:null;
        redraw();
      }
      if('paPeaks' in d){
        state().expanded=!state().expanded;
        keys.innerHTML=legend();emphasize();
        keys.querySelector('[data-pa-peaks]').focus({preventScroll:true});
      }
      if('paOpen' in d){
        dialog.innerHTML=panel(+chart.dataset.paPanel,true)+'<div class="pa-big-tip" role="tooltip" hidden></div>';
        dialog.showModal();
        redraw(+chart.dataset.paPanel);
      }
      if('paClose' in d)dialog.close();
    };
    dialog.onclose=()=>{dialog.replaceChildren();paHideTip();};
    keys.onpointerover=e=>{
      const hit=e.target.closest('[data-pa-key]');
      if(hit&&!hit.contains(e.relatedTarget))emphasize(+hit.dataset.paKey);
    };
    keys.onpointerout=e=>{
      const hit=e.target.closest('[data-pa-key]');
      if(hit&&!hit.contains(e.relatedTarget))emphasize();
    };
    let width=container.clientWidth,columns=getComputedStyle(container.querySelector('.pa-grid')).gridTemplateColumns;
    observer=new ResizeObserver(([entry])=>{
      if(!entry.target.isConnected||entry.target!==container)return;
      const grid=entry.target.querySelector('.pa-grid');
      if(!grid)return;
      const layout=getComputedStyle(grid).gridTemplateColumns;
      if(width!==entry.target.clientWidth||columns!==layout){
        width=entry.target.clientWidth;columns=layout;redraw();
      }
    });
    observer.observe(container);
    redraw();
  }
  return {show,clear,sync,redraw};
})();
