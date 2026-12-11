// PA-ALG-1. All inputs are read-only. X values describe observed levels, not array indices.
const PerformanceAnalysis = (() => {
  const axes = {c:'最大并发数', rate:'请求速率 (req/s)', input:'输入长度 (Token)', output:'输出长度 (Token)', prefix:'公共前缀比例', cards:'NPU 卡数'};
  const pressure = new Set(['c','rate','cards']);
  const metrics = {
    qps:['QPS','req/s'], in:['输入吞吐','Token/s'], out:['输出吞吐','Token/s'], total:['E2E 吞吐','Token/s'],
    pertotal:['单卡 E2E 吞吐','Token/s/card'], ttft90:['TTFT P90','ms'], ttft:['TTFT AVG','ms'],
    tpot90:['TPOT P90','ms'], tpot:['TPOT AVG','ms'], sysc:['系统并发','个']
  };
  function num(value) {
    if (typeof value !== 'number' && (typeof value !== 'string' || !/^[+]?(?:\d+(?:\.\d*)?|\.\d+)(?:e[+-]?\d+)?$/i.test(value.trim()))) return null;
    const n = Number(value);
    return Number.isFinite(n) && n >= 0 ? n : null;
  }
  const finite = v => Number.isFinite(v) ? v : null;
  const change = (a,b) => a > 0 && b !== null ? finite(100*((b-a)/a)) : null;
  // Signed decimal coefficients avoid a false flag exactly at a user-entered threshold.
  function scaled(values) {
    const pairs = values.map(value => {
      const [mantissa,exponent='0'] = String(value).toLowerCase().split('e');
      const [whole,fraction=''] = mantissa.split('.');
      return [BigInt(whole+fraction),Number(exponent)-fraction.length];
    });
    const min = Math.min(...pairs.map(pair=>pair[1]));
    return pairs.map(([n,e])=>n*10n**BigInt(e-min));
  }
  function interval(left,right,axis,rules) {
    const x=left.x, y=right.x, a=left.rep, b=right.rep;
    const z={x,y,a,b,dx:change(x,y),q:null,overall:null,gain:null,delay:null,tpot:null,slope:null,yieldFlag:false,delayFlag:false,issue:''};
    if (!a || !b) {z.issue='档位待选代表或证据不足';return z;}
    if (!(y>x)) {z.issue='非递增档位';return z;}
    const compatible=k=>(a.scopes?.[k]??'')===(b.scopes?.[k]??'');
    if (compatible('qps')) z.q=change(a.qps,b.qps);
    if (compatible('ttft90')) {
      z.delay=change(a.ttft90,b.ttft90);
      if (a.ttft90!==null && b.ttft90!==null) z.slope=finite((b.ttft90-a.ttft90)/(y-x));
    }
    if (compatible('tpot90')) z.tpot=change(a.tpot90,b.tpot90);
    if (pressure.has(axis)) {
      if (z.q!==null && x>0) {
        z.overall=finite(100*(b.qps/a.qps)*(x/y));z.gain=finite(z.q*x/(y-x));
        const [u,v]=scaled([a.qps,b.qps]), [i,j]=scaled([x,y]), [hundred,cut]=scaled([100,rules.gain]);
        z.yieldFlag=z.gain!==null && hundred*(v-u)*i < cut*(j-i)*u;
      }
      if (z.delay!==null) {
        const [u,v]=scaled([a.ttft90,b.ttft90]), [hundred,cut]=scaled([100,rules.delay]);
        z.delayFlag=hundred*(v-u)>cut*u;
      }
    }
    if ([z.q,z.delay,z.tpot].some(v=>v===null)) z.issue='部分指标缺失、不适用、分母为零或统计口径不一致';
    return z;
  }
  function validAxis(p,axis) {
    const x=p[axis];
    if (x===null || !Number.isFinite(x)) return false;
    if (axis==='prefix') return x>=0 && x<=1;
    return x>0 && (axis==='rate' || Number.isSafeInteger(x));
  }
  function groupKey(p,axis,strict,issues) {
    const fields=['source','method','phase','scene','model','weights','version','device','path','deploy','quant','parallel','context',
      'input','output','prefix','c','rate','cards','dataset','dp','prefixTest','think'];
    const values=fields.filter(k=>k!==axis).map(k=>[k,p[k]]);
    if (axis!=='cards') values.push(['roles',[p.pi,p.di,p.pc,p.dc]]);
    else values.push(['topology',p.topology]);
    if (axis!=='prefix') values.push(['G',p.g]);
    else if (p.prefix>0 && p.g!==1) values.push(['positiveG',p.g]);
    values.push(['scan',p.scanGroup],['env',p.env]);
    if (strict) values.push(['sampling',[p.file,p.n,p.repeat,p.seed,p.n && p.c?p.n/p.c:null,p.ain,p.aout]]);
    const unknown=v=>v===null || v===undefined || v==='' || (typeof v==='string' && /^(未知|待核|未提供|未采集|unknown|—)$/i.test(v));
    const missing=values.filter(([k,v])=>k!=='scan' && k!=='env' && (Array.isArray(v)?v.some(unknown):unknown(v))).map(([k])=>k);
    const names={weights:'权重标识',model:'模型',scene:'场景',version:'版本',device:'设备',path:'路径',deploy:'部署',quant:'量化',parallel:'并行策略',
      context:'上下文',roles:'P/D 拓扑',topology:'角色拓扑',dataset:'数据集类型',dp:'数据并行',prefixTest:'前缀测试设置',think:'思考模式',G:'前缀数量',sampling:'采样策略'};
    if (missing.length) issues.push('缺少 '+missing.map(k=>names[k]||axes[k]||k).join('、'));
    if (!validAxis(p,axis)) issues.push('轴值不可比较');
    if (strict && p.env.some(unknown)) issues.push('严格模式环境证据不足');
    if (p.issues.length || missing.length || !validAxis(p,axis) || (strict && p.env.some(unknown))) values.push(['unverified',p.id]);
    return JSON.stringify(values);
  }
  function groups(points,axis,strict=false) {
    const unique=new Set(), byKey=new Map();
    for (const point of points) {
      if (unique.has(point.id)) continue;
      unique.add(point.id);
      const issues=[...point.issues];
      const key=groupKey(point,axis,strict,issues);
      if (!byKey.has(key)) byKey.set(key,{key,issues,points:[],buckets:new Map()});
      const group=byKey.get(key);group.points.push(point);
      if (!validAxis(point,axis)) continue;
      const x=point[axis];
      if (!group.buckets.has(x)) group.buckets.set(x,[]);
      group.buckets.get(x).push(point);
    }
    return [...byKey.values()].sort((a,b)=>b.buckets.size-a.buckets.size);
  }
  function target(point,slo) {
    if (slo.mode==='off') return null;
    if (slo.mode==='custom') return slo;
    const selected=(point.targets||[]).filter(t=>!slo.target || t.id===slo.target);
    return selected.length===1?selected[0]:null;
  }
  function reference(point,slo) {
    if (slo.mode==='off') return {state:'关闭'};
    const t=target(point,slo);
    const pairs=[];
    if (point.phase!=='纯D') pairs.push([point.ttft90,t?.ttft]);
    if (point.phase!=='纯P' && point.output!==1) pairs.push([point.tpot90,t?.tpot]);
    if (pairs.some(([v,limit])=>Number.isFinite(v) && Number.isFinite(limit) && limit>0 && v>limit)) return {state:'超限',t};
    return {state:pairs.length && pairs.every(([v,limit])=>Number.isFinite(v)&&Number.isFinite(limit) && limit>0)?'达标':'待核',t};
  }
  function analyze(group,axis,representatives,rules,slo) {
    const levels=[...group.buckets.entries()].sort(([a],[b])=>a-b).map(([x,points])=>{
      const key=JSON.stringify([group.key,x]), chosen=representatives.get(key);
      const rep=points.length===1?points[0]:points.find(p=>p.id===chosen);
      return {key,x,points,rep,state:rep?reference(rep,slo).state:'待核'};
    });
    const intervals=levels.slice(1).map((r,i)=>interval(levels[i],r,axis,rules));
    const observed=levels.filter(l=>Number.isFinite(l.rep?.qps));
    const peak=observed.reduce((n,l)=>Math.max(n,l.rep.qps),-Infinity);
    const peaks=observed.filter(l=>l.rep.qps===peak);
    const lastPass=levels.findLastIndex(l=>l.state==='达标');
    let boundary='证据不足';
    if (slo.mode==='off') boundary='关闭';
    else if (!pressure.has(axis)) boundary='非容量轴';
    else if (lastPass>=0) {
      if (levels.slice(0,lastPass).some(l=>l.state==='超限')) boundary='非单调，需复测';
      else if (levels[lastPass+1]?.state==='超限') boundary=levels[lastPass].x+'～'+levels[lastPass+1].x+'，待复测';
      else if (lastPass===levels.length-1) boundary='上界未测';
      else boundary='更高档证据不足';
    } else if (levels.length && levels.every(l=>l.state==='超限')) boundary='无已测达标档';
    return {group,levels,intervals,peaks,boundary,lastPass:levels[lastPass],yieldAt:intervals.find(z=>z.yieldFlag),
      delayAt:intervals.find(z=>z.delayFlag),drop:intervals.find(z=>z.q!==null && z.q<0)};
  }
  function suggestions(result,axis,cap,sample) {
    if (axis!=='c' || !result.levels.length || result.levels.some(l=>!l.rep || l.rep.issues.length) || result.group.key.includes('"unverified"')) return [];
    const levels=result.levels, first=levels[0], last=levels.at(-1);
    const seen=new Set(levels.map(l=>l.x)), plans=[];
    function add(c,why,ref) {
      if (!Number.isSafeInteger(c)||c<1||seen.has(c)||(cap && c>cap)) return;
      seen.add(c);plans.push({c,why,ref,n:sample(ref,c)});
    }
    if (first.state!=='达标' || levels.length===1) for (const c of [1,Math.round(first.x/4),Math.round(first.x/2)]) if(c<first.x) add(c,'补充低档实测',first.rep);
    for (const z of result.intervals) if (z.y-z.x>=8) {
      const mid=(z.x+z.y)/2, aligned=Math.round(mid/8)*8;
      add(aligned>z.x && aligned<z.y?aligned:Math.floor(mid),'缩小未测区间',z.a);
    }
    if (cap && first.state==='达标' && !result.yieldAt && !result.delayAt && result.intervals.length && result.intervals.every(z=>z.gain!==null&&z.delay!==null))
      add(Math.ceil(last.x*1.35/16)*16,'上界探索，需独立复测',last.rep);
    return plans;
  }
  return {axes,metrics,pressure,num,interval,groups,analyze,target,reference,suggestions};
})();
if (typeof module!=='undefined' && module.exports) module.exports=PerformanceAnalysis;
