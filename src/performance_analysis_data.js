// Build one role-scoped in-memory projection. Never send the profile or original import to the UI.
function paCapabilities() {
  const trusted=!LC_ADMIN && !LAB_SHARED.publicEntry && !LAB_SHARED.guest;
  return {trajectory:trusted, export:trusted||(!LC_ADMIN&&globalThis.LAB_TEAM?.role==='engineer'), plans:trusted};
}
function paFrozenTargets(snapshot,row) {
  if (PerformanceAnalysis.unknown(snapshot?.standardVersion) || !row) return [];
  const version=snapshot.standardVersion, max=row.maxSequence;
  const raw=row.evaluationTargets?.length?row.evaluationTargets:[{case_id:row.case_id,ttft:row.ref_ttft,tpot:row.ref_tpot}];
  const scene=row.scene??(snapshot.profile?scene9(snapshot.profile,row):null);
  function matches(load,template=false) {
    if(!load || load.phase!==row.phase || load.output!==row.output_len || (row.phase!=='纯D' && load.prefix!==row.prefix_ratio))return false;
    return (template || load.input===row.input_len) && (load.workloadId==null || load.workloadId===row.workloadId) &&
      (load.scene==null || load.scene===scene) && (load.workloadRevision==null || load.workloadRevision===row.workloadRevision);
  }
  const choices=[];
  for(const t of raw) {
    if(PerformanceAnalysis.unknown(t?.case_id) || (t.version!=null && t.version!==version) ||
       (t.scene!=null && t.scene!==scene) || (t.workloadId!=null && t.workloadId!==row.workloadId))continue;
    const catalog=snapshot.referenceCatalog;
    const archived=catalog?.version===version && Array.isArray(catalog.targets)?catalog.targets.filter(c=>c.id===t.case_id):[];
    if(archived.length>1 || (t.load && (t.version!==version || !matches(t.load))))continue;
    if(archived.length && !matches(archived[0].load,!!max))continue;
    if(max){
      if(!(row.workloadId==='W07' || isMaxCase106(row.case_id)) ||
         (row.workloadId!=null && row.workloadId!=='W07') || (max.workloadId!=null && max.workloadId!=='W07') ||
         t.case_id!==row.case_id || row.source_id!==row.case_id || row.derived || max.purpose!=='max' ||
         ![max.effectiveContext,max.outputBudget,max.reserve,max.targetInput].every(Number.isSafeInteger) ||
         max.reserve<0 || max.outputBudget<=0 || max.targetInput<=0 || max.outputBudget!==row.output_len ||
         max.targetInput!==row.input_len || max.targetInput!==max.effectiveContext-max.outputBudget-max.reserve)continue;
    }else if(!t.load && !archived.length)continue;
    const ttft=PerformanceAnalysis.num(t.ttft),tpot=PerformanceAnalysis.num(t.tpot);
    if(ttft>0 || tpot>0)choices.push({id:t.case_id,version,ttft:ttft>0?ttft*1000:null,
      tpot:tpot>0?tpot:null,source:max?'冻结 W07 容量及预留':'冻结目标及负载'});
  }
  return choices;
}
function paScope(run,metric,phase) {
  if(!run || !metric || PerformanceAnalysis.num(run.values?.[metric.key])===null)return null;
  const key=metric.key,raw=run.raw||{},meta=run.metricProvenance?.[key]||{};
  const declared=[raw[key+'_scope'],raw[key+'_definition'],meta.scope,meta.definition].filter(v=>v!=null && v!=='');
  const denoms=[raw[key+'_denominator_type'],meta.denominatorType].filter(v=>v!=null && v!=='');
  if([...declared,...denoms].some(v=>typeof v!=='string'||PerformanceAnalysis.unknown(v)||v.trim()==='不适用'))return null;
  const definitions=[...new Set(declared.map(v=>v.trim()))], denominators=[...new Set(denoms.map(v=>v.trim()))];
  const perCard=key.endsWith('_per_card');
  if(definitions.length>1 || denominators.length>1 || (perCard && denominators.length && !['总卡','P卡','D卡'].includes(denominators[0])))return null;
  const imported=meta.field||[metric.header,metric.label,metric.source,key].find(name=>name && Object.hasOwn(raw,name));
  const dictionary=[metric.header,metric.label,metric.source,key,...(alias[key]||[])].filter(Boolean).map(normHeader8);
  if(imported && !dictionary.includes(normHeader8(imported)))return null;
  const derived=meta.type==='派生计算' && meta.source && denominators.length;
  if(!definitions.length && !imported && !derived)return null;
  const expected={'纯P':'P卡','纯D':'D卡','完整PD':'总卡'}[phase];
  const denominator=denominators[0]??(perCard && imported?expected:null);
  if(perCard && !denominator)return null;
  const normalized=baselineMetricScope({run,load:{phase:{value:phase}}},key,{meta:{...meta,field:imported?metric.header:null}});
  const scope=definitions[0]??(perCard?'cards:'+denominator:normalized);
  return scope?JSON.stringify([key,scope,denominator]):null;
}
function paApprovedCap(point) {
  if(!paCapabilities().plans || !point.fingerprint)return null;
  const records=JSON.parse(document.getElementById('pa-approved-caps')?.textContent||'[]');
  const matches=records.filter(a=>a.suiteId===point.suiteId && a.fingerprint===point.fingerprint && a.caseId===point.caseId &&
    a.approval && Date.parse(a.expires)>Date.now() && Number.isSafeInteger(a.max) && a.max>0);
  return matches.length===1?matches[0]:null;
}
function paTopology(p) {
  if(p.deploy==='PD混部')return null;
  if(![p.pc,p.dc,p.pi,p.di].every(v=>Number.isSafeInteger(v)&&v>=0) || p.pc+p.dc===0 ||
      (p.pc>0)!==(p.pi>0) || (p.dc>0)!==(p.di>0))return null;
  return JSON.stringify([p.pc?p.pc/p.pi:0,p.dc?p.dc/p.di:0,p.pc/(p.pc+p.dc),p.parallel]);
}
// Compare actual sources only. A frozen design can disqualify a replay, never supply N or C.
function paActualConflict(run,key,factValue) {
  const v=PerformanceAnalysis.num(run?.values?.[key]), raw=run?.raw||{};
  if(!Number.isSafeInteger(v)||v<=0||factValue!==undefined&&PerformanceAnalysis.num(factValue)!==v)return true;
  const meta=run.metricProvenance?.[key];
  if(meta?.type && meta.type!=='原始导入')return true;
  const names=[M8[key]?.header,M8[key]?.label,M8[key]?.source,key,...(alias[key]||[])].filter(Boolean).map(normHeader8);
  if(meta?.field && !names.includes(normHeader8(meta.field)))return true;
  const cells=Object.keys(raw).filter(k=>names.includes(normHeader8(k))&&raw[k]!=null&&String(raw[k]).trim()!=='');
  return cells.some(k=>PerformanceAnalysis.num(raw[k])!==v) || (!cells.length && meta?.type!=='原始导入');
}
function paCollect(source) {
  if (LC_ADMIN || (source==='trajectory' && !paCapabilities().trajectory)) return [];
  const pa=PerformanceAnalysis, num=pa.num, out=[];
  const suites=new Map(DB.suites.map(s=>[s.id,s])), runs=new Map(DB.results.map(r=>[r.id,r]));
  const sourceRuns=new Map(), fingerprints=new Map();
  for (const run of DB.results) if (run.sourceKey && isBaselinePublished103(run))
    sourceRuns.set(run.sourceKey,sourceRuns.has(run.sourceKey)?null:run);
  function adapt(run,fact,entry,scanStatus) {
    const suite=suites.get(run?.suiteId), snapshots=suite?[suite,...(suite.revisions||[]).map(v=>v.snapshot)]:[];
    const cfg=suite && run?baselineReadConfig(suite,run,snapshots,fingerprints):{};
    const snapshot=cfg.snapshot, p=snapshot?.profile||{}, row=cfg.row||{}, v=run?.values||{};
    const issues=[];
    if (!snapshot) issues.push('冻结配置待核');
    const load=fact?.loadEvidence || baselineLoadEvidence({r:{},path:suite?.route},run,suite,snapshots,fingerprints,null);
    const phase=row.phase??fact?.phase, pureD=phase==='纯D';
    const status=run?baselinePublicationState103(run):'HISTORICAL';
    const release=run && baselineEntry103(run);
    const targets=paFrozenTargets(snapshot,row);
    const role=value=>(p.deploy??fact?.deploy)==='PD混部'?null:num(value);
    const point={source,id:JSON.stringify([source,run?.id??fact?.key,snapshot?.version??null,release?.releaseId??null]),
      runId:run?.id??fact?.key, suiteId:suite?.id, caseId:row.case_id??fact?.caseid, executionId:row.ecid,
      versionId:snapshot?.version, fingerprint:run?.configFingerprint, releaseId:release?.releaseId, status,
      certificate:release?.kind==='final', scanGroup:entry?.key??null,scanStatus,issues,
      method:p.mode, phase, scene:snapshot?scene9(p,row):fact?.scene,
      model:p.model??fact?.model, weights:p.weights, quant:p.quant??fact?.quant, path:snapshot?.route??fact?.path,
      version:p.version??fact?.version, device:p.device??fact?.device, deploy:p.deploy??fact?.deploy,
      parallel:p.parallel??fact?.parallel,context:num(p.context??fact?.context),
      cards:num(p.cards??fact?.cards),pi:role(p.p??fact?.pi),di:role(p.d??fact?.di),pc:role(p.pcards??fact?.pc),dc:role(p.dcards??fact?.dc),
      env:[p.build,p.tokenizer,p.cann,p.driver,p.firmware,p.product_combination,p.features,p.cacheMethod,p.dMechanism],
      n:num(fact?.n??v.total_req),c:num(fact?.c??v.max_concurrency),
      rate:load.rate.status==='known'?num(load.rate.value):null,g:pureD?'不适用':load.prefixCount.status==='known'?num(load.prefixCount.value):null,
      prefix:pureD?'不适用':num(fact?.prefixRatio??(run && resultPrefixRatio(snapshot||suite,run))),
      input:num(row.input_len??fact?.input),output:num(row.output_len??fact?.output),
      frozenPrefixConfig:!!cfg.row, dataset:row.dataset_type, dp:row.dp,seed:row.seed,repeat:row.repeat,prefixTest:row.prefix_test,think:row.enable_think,
      ain:num(v.actual_input??fact?.ain),aout:num(v.actual_output??fact?.aout),
      file:run?.file??fact?.source,external:run?.externalRun, load,targets,
      executed:{ttft:num(row.sloSource?row.ttft:row.ttft??row.ref_ttft),tpot:num(row.sloSource?row.tpot:row.tpot??row.ref_tpot)},
      sampleProfile:{scanMinN:p.scanMinN,scanFactor:p.scanFactor,maxSequenceMinN:p.maxSequenceMinN,maxSequenceFactor:p.maxSequenceFactor},
      durationPolicy:isMaxCase106(row.case_id)?p.maxSequenceRateSeconds:p.scanRateSeconds,warmup:row.warmup??p.warmup,
      maxBudget:isMaxRow106(row)?(row.maxSequence?.effectiveContext>0 && row.maxSequence.outputBudget>0 && row.maxSequence.reserve>=0 && row.maxSequence.purpose?
        JSON.stringify([row.maxSequence.effectiveContext,row.maxSequence.outputBudget,row.maxSequence.reserve,row.maxSequence.purpose]):null):undefined,
      scopes:{},raw:{}};
    point.ncConflict=paActualConflict(run,'total_req',fact?.n)||paActualConflict(run,'max_concurrency',fact?.c);
    if(pa.shortLoad(point.n,point.c)) issues.push(pa.shortLoadReason);
    const frozen=[num(row.data_num),num(row.concurrency)];
    if(paCapabilities().export)point.frozenLoad=frozen;
    point.templateIssue=!cfg.row||!frozen.every(v=>Number.isSafeInteger(v)&&v>0)?'冻结请求数或并发待核':
      frozen[0]!==point.n||frozen[1]!==point.c?'实测负载与冻结设计不同，不可直接严格回放':'';
    point.approval=paApprovedCap(point);
    point.cap=point.approval?.max??null;
    if(pureD && point.pc===null)point.pc=0;
    if(pureD && point.pc===0 && point.pi===null)point.pi=0;
    if(phase==='纯P' && point.dc===null)point.dc=0;
    if(phase==='纯P' && point.dc===0 && point.di===null)point.di=0;
    point.topology=paTopology(point);
    point.sampleSource=point.file?stableHash(point.file):null;
    if (point.prefix!=='不适用' && !(point.prefix!==null && point.prefix<=1)) point.prefix=null;
    for (const item of [load.rate,load.prefixCount]) if (item.status==='conflict') issues.push(paCapabilities().export?item.detail:'负载证据冲突');
    if (entry && (entry.c.scanAxis==='concurrency'?point.c!==entry.level:point.rate!==entry.level)) issues.push('计划与执行档位不符');
    if (!['纯P','纯D','完整PD'].includes(phase)) issues.push('执行阶段待核');
    if (run?.prefixConflict) issues.push('公共前缀证据冲突');
    for (const key of Object.keys(pa.metrics)) {
      const m=METRICS8.find(metric=>metric.baseKey===key);
      point[key]=num(fact?.[key]??v[m?.key]);
      if (m && (!applicable8({phase},m.key) || (point.output===1 && ['tpot','tpot90'].includes(key)))) point[key]=null;
      point.scopes[key]=paScope(run,m,phase);
    }
    const privateColumns=new Set(['config','features','source','baselineSource','baselineEvidence']);
    const allowRaw=paCapabilities().export;
    if (!allowRaw) {
      point.fingerprint=null;
      point.file=null;point.approval=null;point.cap=null;
      point.load={rate:{status:load.rate.status,detail:load.rate.status},prefixCount:{status:load.prefixCount.status,detail:load.prefixCount.status}};
    }
    if (fact) point.raw=Object.fromEntries(V7FIELDS.filter(([k])=>k!=='features' && (allowRaw || !privateColumns.has(k))).map(([k,label])=>[label,baselineCsvValue(fact,k)]));
    else point.raw=Object.fromEntries(METRICS8.map(m=>[m.header,v[m.key]??'']));
    return point;
  }
  if (source==='baseline') {
    for (const f of v7rows()) if (!f.theory) out.push(adapt(runs.get(f.r.__result)||sourceRuns.get(f.key),f,null,null));
  } else if (source==='trajectory') {
    for (const key of new Set(scanEntries().map(e=>e.key))) for (const level of scanAnalysis(key).groups)
      for (const x of level.runs) if (baselinePublicationState103(x.r)!=='HISTORICAL' && !x.r.publicationDeleted &&
          (isBaselinePublished103(x.r) || !(x.r.historicalPublication || x.r.releaseId ||
            DB.baselineGovernance?.events?.some(event=>event.previousRunId===x.r.id))))
        out.push(adapt(x.r,null,x.e,x.state));
  }
  return out;
}
function paSample(point,c) {
  let n=null;
  if (point.method==='fixed') n=Math.max(128,10*c);
  if (point.method==='slo' && point.versionId && point.sampleProfile) {
    const profile=point.sampleProfile, keys=isMaxCase106(point.caseId)?['maxSequenceMinN','maxSequenceFactor']:['scanMinN','scanFactor'];
    if(keys.every(key=>Number.isSafeInteger(profile[key]) && profile[key]>0))n=scanSample106(profile,point.caseId,c,'concurrency').n;
  }
  return Number.isSafeInteger(n) && n>=c && !(Number.isFinite(point.g) && point.g>n)?n:null;
}
