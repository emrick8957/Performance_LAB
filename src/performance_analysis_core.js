// The original partition is the authority for environment ambiguity on every axis. All inputs are read-only. X values describe observed levels, not array indices.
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
  const unknown = v => v == null || typeof v==='string' && (!v.trim() || /^(?:未知|待核|未提供|未采集|未指定|未登记|未记录|未核验|未配置|待确认|不详|unknown|undefined|null|n\/a|—)(?:$|[：:])/i.test(v.trim()));
  const compatibleMetric = (a,b,k) => !unknown(a?.scopes?.[k]) && a.scopes[k]===b?.scopes?.[k];
  function interval(left,right,axis,rules) {
    const x=left.x, y=right.x, a=left.rep, b=right.rep;
    const z={x,y,a,b,dx:change(x,y),q:null,overall:null,gain:null,delay:null,tpot:null,slope:null,yieldFlag:false,delayFlag:false,issue:''};
    if (!a || !b) {z.status=z.issue='待核 · 档位待选代表';return z;}
    if (!(y>x)) {z.status=z.issue='非递增档位';return z;}
    const compatible=k=>compatibleMetric(a,b,k);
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
    const applies=(p,k)=>!(k==='ttft90'&&p.phase==='纯D' || k==='tpot90'&&(p.phase==='纯P'||p.output===1));
    const reasons=[];
    for (const [k,label] of [['qps','QPS'],['ttft90','TTFT P90'],['tpot90','TPOT P90']]) {
      if(!applies(a,k)||!applies(b,k))reasons.push(label+' 对此负载不适用');
      else if (!compatible(k)) reasons.push(label+' 统计口径缺证或不同');
      else if (![a[k],b[k]].every(Number.isFinite)) reasons.push(label+' 缺少原值');
      else if (a[k]===0) reasons.push(label+' 起点为零');
    }
    z.issue=reasons.join('；');
    const flags=[z.yieldFlag?'收益递减':'',z.delayFlag?'时延劣化':''].filter(Boolean);
    if(z.gain===null)flags.push('收益待核');
    if(z.delay===null)flags.push(applies(a,'ttft90')&&applies(b,'ttft90')?'时延待核':'时延不适用');
    z.status=pressure.has(axis)?(flags.join(' / ')||'未触发'):'不适用 · 负载敏感性';
    return z;
  }
  function validAxis(p,axis) {
    const x=p[axis];
    if (x===null || !Number.isFinite(x)) return false;
    if (axis==='prefix') return x>=0 && x<=1;
    return x>0 && (axis==='rate' || Number.isSafeInteger(x));
  }
  const coreFields={source:'来源模式',method:'执行方法',phase:'执行阶段',model:'模型',version:'软件版本',device:'设备',path:'路径',deploy:'部署',quant:'量化',parallel:'并行策略',context:'上下文',input:'输入',output:'输出',prefix:'公共前缀比例',c:'并发',rate:'请求速率',cards:'总卡数'};
  const environment=['镜像','Tokenizer','CANN','驱动','固件','产品组合','特性','缓存构造','D 阶段机制'];
  const sampleFields=['采样策略','测试套来源','原始文件','seed','repeat','预热'];
  function sample(p,axis) {
    const strategy=axis==='c' && p.c>0 && p.n>0?p.n/p.c:axis==='rate'?p.durationPolicy:p.n;
    return [strategy,p.suiteId??p.sampleSource??p.file,p.sampleSource??p.file,p.seed,p.repeat,p.warmup];
  }
  function describe(p,axis,strict) {
    const key=[],problems=[...p.issues],notes=[];
    if (shortLoad(p.n,p.c)) problems.push(shortLoadReason);
    function required(label,value) {
      key.push(value??null);
      if(unknown(value))problems.push(value==null||!String(value).trim()?'缺少'+label:label+'未确认');
    }
    for (const [field,label] of Object.entries(coreFields)) if(field!==axis)required(label,p[field]);
    if (p.method!=='fixed') required('测试场景',p.scene);
    if(p.phase==='纯D'){
      const mechanism=p.env?.[8];
      if(!['D-REAL-KV','D-SYN-KV'].includes(mechanism))problems.push('纯D隔离执行机制待核');
    }
    if(p.source==='trajectory')required('扫描组',p.scanGroup);
    // Mixed deployments share cards. Old split-role values left in a profile
    // are not evidence of separate instances. Total cards is the key or X.
    if(p.deploy==='PD混部'){
      if(axis!=='cards' && !unknown(p.cards) && !positive(p.cards))problems.push('总卡数须为正整数');
    }else if(axis==='cards'){
      required('P/D 角色拓扑',p.topology);
    }else{
      for(const [i,label] of [['pi','P 实例数'],['di','D 实例数'],['pc','P 卡数'],['dc','D 卡数']])required(label,p[i]);
    }
    // In a concurrency sweep G can change with the load. Missing evidence must
    // still be isolated, even when G itself is not part of the partition key.
    if(axis==='c' && !strict){
      if(p.phase!=='纯D' && (!Number.isSafeInteger(p.g) || p.g<0 || p.load?.prefixCount?.status==='conflict'))
        problems.push('前缀数量待核');
    }else if(axis!=='prefix')required('前缀数量',p.g);
    if(p.maxBudget!==undefined)required('W07 冻结预算',p.maxBudget);
    if(!validAxis(p,axis))problems.push(axis==='cards'?'总卡数须为正整数':axes[axis]+'无效');
    const zero=axis==='prefix' && p.prefix===0;
    if(p.prefix>0 && p.frozenPrefixConfig && (p.prefixTest===false || p.dataset==='normal'))problems.push('正前缀与冻结数据构造冲突');
    if(axis==='prefix' && (zero?p.g!==0:!(p.g>0)))problems.push('前缀比例与组数不匹配');
    const labels=['权重标识','数据集类型','数据并行','前缀测试设置','思考模式',...environment];
    const optional=[p.weights,p.phase==='纯D'?'不适用':zero?null:p.dataset,p.dp,p.phase==='纯D'?'不适用':zero?null:p.prefixTest,p.think,...environment.map((_,i)=>p.env?.[i])];
    if(axis==='prefix'){labels.push('正前缀组数');optional.push(zero?null:p.g);}
    const sampling=sample(p,axis);
    if(strict)for(let i=0;i<5;i++)required(sampleFields[i],sampling[i]);
    if(strict && !unknown(sampling[5]))key.push(sampling[5]);
    optional.forEach((v,i)=>{if(unknown(v) && !(zero && [1,3,optional.length-1].includes(i)))notes.push(labels[i]+'未登记');});
    if(strict && notes.length)problems.push(...notes);
    return {p,key:JSON.stringify(key),optional:optional.map(v=>unknown(v)?null:v),labels,notes,problems,sampling};
  }
  const algorithm = axis => axis==='c'?'PA-ALG-3':'PA-ALG-1';
  const positive = v => Number.isSafeInteger(v) && v>0;
  // Compare only N and C from the same source. Never substitute a planned cap
  // for reported concurrency, or interpret the request rate as a request count.
  const shortLoad = (n,c) => Number.isSafeInteger(n) && n>=0 && positive(c) && n<c;
  const shortLoadReason = '总请求数 N 小于最大并发数 C，仅保留原值';
  function nc(p) {
    if(p.ncConflict || !positive(p.n) || !positive(p.c) || p.n<p.c)return null;
    const n=BigInt(p.n), c=BigInt(p.c);
    let a=n,b=c;
    while(b)[a,b]=[b,a%b];
    return (n/a)+'/'+(c/a);
  }
  function groups(points,axis,strict=false) {
    const partitions=new Map(), result=[];
    const unique=new Map(points.map(p=>[p.id,p]));
    function emit(rows,identity,blocked=false) {
      // Split only after the original strict keys, mutually exclusive signatures and
      // isolated Runs have been resolved. Recompute notes from each child's own evidence.
      if(axis!=='c'||blocked)return aggregate(rows,identity,blocked);
      const children=new Map(), parent=JSON.stringify(identity);
      for(const r of rows){
        const ratio=nc(r.p);
        if(!ratio){
          r.problems.push(r.p.ncConflict?'实测请求数或并发证据不一致':'实测请求数或并发待核');
          aggregate([r],['unverified',r.p.id],true);
          continue;
        }
        r.sampling[0]=ratio;
        if(!children.has(ratio))children.set(ratio,[]);
        children.get(ratio).push(r);
      }
      for(const [ratio,child] of children)aggregate(child,[algorithm(axis),parent,'nc',ratio],false);
    }
    function aggregate(rows,identity,blocked){
      rows.sort((a,b)=>a.p.id.localeCompare(b.p.id));
      const blockers=blocked?[...new Set(rows.flatMap(r=>r.problems))]:[];
      const notes=new Set([...blockers,...rows.flatMap(r=>r.notes)]);
      for(let i=0;i<sampleFields.length;i++) {
        const values=rows.map(r=>r.sampling[i]);
        if(new Set(values).size>1)notes.add(sampleFields[i]+'不同');
        else if(unknown(values[0]))notes.add(sampleFields[i]+'未登记');
      }
      const variedPrefix=axis==='c' && new Set(rows.map(r=>r.p.g)).size>1;
      if(variedPrefix)notes.add('前缀数量变化，仅供观察趋势');
      if(axis==='prefix' && rows.some(r=>r.p.prefix===0)&&rows.some(r=>r.p.prefix>0))notes.add('零前缀锚点与正前缀组数耦合');
      if(rows.some(r=>['qps','ttft90','tpot90'].some(k=>Number.isFinite(r.p[k])&&unknown(r.p.scopes?.[k]))))notes.add('部分指标统计口径待核');
      for(const k of ['qps','ttft90','tpot90'])if(new Set(rows.map(r=>r.p.scopes?.[k]).filter(v=>!unknown(v))).size>1)notes.add(metrics[k][0]+' 口径不同');
      const g={key:JSON.stringify(identity),variedPrefix,grade:blocked?'C':notes.size?'B':'A',blockers,issues:[...notes],points:rows.map(r=>r.p),buckets:new Map()};
      for(const p of g.points)if(validAxis(p,axis)){if(!g.buckets.has(p[axis]))g.buckets.set(p[axis],[]);g.buckets.get(p[axis]).push(p);}
      result.push(g);
    }
    for(const p of unique.values()){
      const r=describe(p,axis,strict);
      if(r.problems.length){emit([r],['unverified',p.id],true);continue;}
      if(!partitions.has(r.key))partitions.set(r.key,new Map());
      const signatures=partitions.get(r.key),sig=JSON.stringify(r.optional);
      if(!signatures.has(sig))signatures.set(sig,{values:r.optional,rows:[],sig});
      signatures.get(sig).rows.push(r);
    }
    const agrees=(a,b)=>a.every((v,i)=>v===null||b[i]===null||v===b[i]);
    for(const [key,map] of partitions){
      const signatures=[...map.values()].sort((a,b)=>a.sig.localeCompare(b.sig)),usable=[];
      for(const s of signatures){
        const matches=signatures.filter(t=>agrees(s.values,t.values));
        // An incomplete record cannot resolve two mutually exclusive known environments.
        if(s.values.some((v,i)=>v===null && new Set(matches.map(t=>t.values[i]).filter(v=>v!==null)).size>1)){
          for(const r of s.rows){r.problems.push('可匹配多个互斥环境，归属待核');emit([r],['unverified',r.p.id],true);}
        }else usable.push(s);
      }
      const used=new Set();
      for(const s of usable)if(!used.has(s)){
        const cohort=usable.filter(t=>!used.has(t)&&agrees(s.values,t.values));
        cohort.forEach(t=>used.add(t));
        const resolved=s.values.map((_,i)=>cohort.find(t=>t.values[i]!==null)?.values[i]??null);
        emit(cohort.flatMap(t=>t.rows),[key,resolved]);
      }
    }
    return result.sort((a,b)=>b.buckets.size-a.buckets.size||a.key.localeCompare(b.key));
  }
  function target(point,slo) {
    if (slo.mode==='off') return null;
    if (slo.mode==='custom') return slo;
    const selected=(point.targets||[]).filter(t=>!slo.target || t.id===slo.target);
    return selected.length===1?selected[0]:null;
  }
  function reference(point,slo) {
    if (slo.mode==='off') return {state:'关闭'};
    if (shortLoad(point.n,point.c)) return {state:'待核'};
    const t=target(point,slo);
    const pairs=[];
    if (point.phase!=='纯D') pairs.push([point.ttft90,t?.ttft]);
    if (point.phase!=='纯P' && point.output!==1) pairs.push([point.tpot90,t?.tpot]);
    if (pairs.some(([v,limit])=>Number.isFinite(v) && Number.isFinite(limit) && limit>0 && v>limit)) return {state:'超限',t};
    return {state:pairs.length && pairs.every(([v,limit])=>Number.isFinite(v)&&Number.isFinite(limit) && limit>0)?'达标':'待核',t};
  }
  function analyze(group,axis,representatives,rules,slo) {
    // Retain the original group and bucket for drill-down, never a capacity sample.
    const invalidLoad=group.points.some(p=>shortLoad(p.n,p.c));
    const levels=(invalidLoad?[]:[...group.buckets.entries()]).sort(([a],[b])=>a-b).map(([x,points])=>{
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
    const goals=levels.map(l=>l.rep && target(l.rep,slo));
    const shared=goals.length>0 && goals.every(Boolean) && new Set(goals.map(t=>JSON.stringify([t?.id,t?.version,t?.ttft,t?.tpot]))).size===1;
    if (invalidLoad) boundary=shortLoadReason;
    else if (slo.mode==='off') boundary='关闭';
    else if (!pressure.has(axis)) boundary='非容量轴';
    else if (group.variedPrefix) boundary='前缀数量变化，仅观察趋势';
    else if (!shared) boundary='参考目标不同或证据不足';
    else if (lastPass>=0) {
      if (levels.slice(0,lastPass).some(l=>l.state==='超限')) boundary='非单调，需复测';
      else if (levels[lastPass+1]?.state==='超限') boundary=levels[lastPass].x+'～'+levels[lastPass+1].x+'，待复测';
      else if (lastPass===levels.length-1) boundary='上界未测';
      else boundary='更高档证据不足';
    } else if (levels.length && levels.every(l=>l.state==='超限')) boundary='无已测达标档';
    return {group,levels,intervals,peaks,boundary,lastPass:!group.variedPrefix&&shared&&pressure.has(axis)?levels[lastPass]:null,sharedTarget:shared?goals[0]:null,yieldAt:intervals.find(z=>z.yieldFlag),
      delayAt:intervals.find(z=>z.delayFlag),drop:intervals.find(z=>z.q!==null && z.q<0)};
  }
  function approved(p) {
    const a=p.approval;
    return !!(a && a.approval && p.fingerprint && a.fingerprint===p.fingerprint &&
      a.suiteId===p.suiteId && a.caseId===p.caseId && positive(a.max) && Date.parse(a.expires)>Date.now());
  }
  function planIssue(ref,c,sample){
    const ratio=nc(ref);
    if(!ratio)return '实测采样比例待核';
    if(ref.templateIssue)return ref.templateIssue;
    const [a,b]=ratio.split('/').map(BigInt), product=a*BigInt(c);
    if(product%b)return '同一采样比例下请求数不是整数';
    const n=Number(product/b);
    if(!positive(n)||n<c)return '请求数无效或小于并发数';
    if(ref.phase!=='纯D'){
      if(!Number.isSafeInteger(ref.g)||ref.g<0)return '前缀数量待核';
      if(ref.g>n)return '前缀数量超过请求数';
    }
    if(sample(ref,c)!==n)return '与冻结采样策略不符';
    return '';
  }
  function suggestions(result,axis,cap,sample) {
    if (axis!=='c' || result.group.variedPrefix || !result.levels.length || result.levels.some(l=>!l.rep || l.rep.issues.length) || result.group.grade==='C' || result.group.points.some(p=>p.simulation)) return [];
    const levels=result.levels, first=levels[0], last=levels.at(-1);
    const seen=new Set(levels.map(l=>l.x)), plans=[];
    function add(c,why,ref) {
      if (!positive(c)||seen.has(c)||(cap!=null&&(!positive(cap)||c>cap))) return;
      if(ref.approval && c>ref.approval.max)return;
      if(c>last.x && (!levels.every(l=>approved(l.rep)&&c<=l.rep.approval.max)||!positive(cap)))return;
      seen.add(c);
      const issue=ref.approval&&!approved(ref)?'批准信息已过期或与参考配置不符':planIssue(ref,c,sample);
      plans.push({c,why,ref,issue,n:issue?null:sample(ref,c)});
    }
    if (first.state!=='达标' || levels.length===1) for (const c of [1,Math.round(first.x/4),Math.round(first.x/2)]) if(c<first.x) add(c,'补充低档实测',first.rep);
    for (const z of result.intervals) if (z.y-z.x>=8) {
      const mid=(z.x+z.y)/2, aligned=Math.round(mid/8)*8;
      add(aligned>z.x && aligned<z.y?aligned:Math.floor(mid),'缩小未测区间',z.a);
    }
    if (cap && result.sharedTarget && levels.every(l=>l.state==='达标') && first.state==='达标' && !result.yieldAt && !result.delayAt && result.intervals.length && result.intervals.every(z=>z.gain!==null&&z.delay!==null))
      add(Math.ceil(last.x*1.35/16)*16,'上界探索，需独立复测',last.rep);
    return plans;
  }
  return {algorithm,nc,shortLoad,shortLoadReason,approved,planIssue,axes,metrics,pressure,num,unknown,compatibleMetric,interval,groups,analyze,target,reference,suggestions};
})();
if (typeof module!=='undefined' && module.exports) module.exports=PerformanceAnalysis;
