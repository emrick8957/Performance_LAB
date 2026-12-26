// V1.0.9 — preset load sweeps, imported observations and explicit final-point release.
// No service calls; DEC-P39 remains deferred. Original V0.9 records and the 14-column CONF contract are unchanged.
const SCAN_MAX_LEVELS=200, SCAN_MAX_ROWS=2000;
const SCAN_DEFAULT={searchMin:16,searchMax:128,searchStep:16,searchRateMin:.5,searchRateMax:5,searchRateStep:.5,scanMinN:500,scanFactor:10,scanRepeat:1,scanConfirmRepeat:3,scanRateCap:128,scanRateSeconds:120,scanOverrides:{}};
function scanInit(w){if(!w)return;for(let [k,v] of Object.entries(SCAN_DEFAULT))if(w[k]===undefined)w[k]=clone(v);}
scanInit(W);
function scanBases(){if(W.suite==='Unified')return expandedUnified().map(c=>({...c,key:c.id}));return selectedBase().flatMap(c=>(W.level==='both'?['low','high']:[W.level]).map(level=>({...c,key:c.id+'_'+level,tpot:level==='high'?50:20})));}
function scanGlobal(){scanInit(W);return W.searchAxis==='request_rate'?{min:W.searchRateMin,max:W.searchRateMax,step:W.searchRateStep}:{min:W.searchMin,max:W.searchMax,step:W.searchStep};}
function longestScanRange(p){
  const con=p.searchAxis==='concurrency';
  const defaults=maxScanDefaults106(p.searchAxis);
  const keys=con?['scanLongMin','scanLongMax','scanLongStep']:['scanLongRateMin','scanLongRateMax','scanLongRateStep'];
  return Object.fromEntries(['min','max','step'].map((part,i)=>[part,maxDefault106(p,keys[i],defaults[part])]));
}
function scanCfg(key){
  return {...(isMaxCase106(key)?longestScanRange(W):scanGlobal()),...(W.scanOverrides?.[W.searchAxis]?.[key]||{})};
}
function scanRangeFields(con,maximum){
  const min=con?'并发下界':'速率下界(req/s)',max=con?'并发上界':'速率上界(req/s)',step=con?'并发步长':'速率步长(req/s)';
  if(maximum){
    const d=maxScanDefaults106(W.searchAxis),prefix=con?'scanLong':'scanLongRate';
    return maxField106(min,prefix+'Min',d.min)+maxField106(max,prefix+'Max',d.max)+maxField106(step,prefix+'Step',d.step);
  }
  return field(min,con?'searchMin':'searchRateMin','number')+field(max,con?'searchMax':'searchRateMax','number')+field(step,con?'searchStep':'searchRateStep','number');
}
function samplingFields(con,maximum){
  let html=maximum ? maxField106('最低正式请求数','maxSequenceMinN',8)+(con?
    maxField106('请求数/并发倍数','maxSequenceFactor',3):
    maxField106('固定并发保护上限','maxSequenceRateCap',8)+maxField106('目标采样时长(s)','maxSequenceRateSeconds',120))
    : field('最低正式请求数','scanMinN','number')+(con?
      field('请求数/并发倍数','scanFactor','number'):
      field('固定并发保护上限','scanRateCap','number')+field('目标采样时长(s)','scanRateSeconds','number'));
  return html;
}
function scanControls(bases,con){
  const types=[...new Set(bases.map(c=>isMaxCase106(c.key)))];
  const fields=fn=>types.map(t=>(types.length>1?'<h4>'+(t?'动态长度':'固定长度')+'</h4>':'')+
    '<div class="formgrid">'+fn(con,t)+'</div>').join('');
  return fields(scanRangeFields)+'<details data-sampling><summary>采样规则</summary>'+fields(samplingFields)+
    '<div class="formgrid">'+field('每档扫描次数','scanRepeat','number')+
    field('最终确认复测次数','scanConfirmRepeat','number','至少 3 次独立 Run')+'</div></details>';
}
function scanLevels(cfg,axis){let {min,max,step}=cfg||{};if(![min,max,step].every(x=>finite(x)&&x>0)||max<min||(axis==='concurrency'&&![min,max,step].every(Number.isSafeInteger)))throw Error('下界、上界和步长必须为正数，上界≥下界；并发必须为整数');let n=Math.floor((max-min)/step+1e-8)+1;if(n>SCAN_MAX_LEVELS)throw Error('单组最多200个档位，请增大步长或缩小范围');let a=Array.from({length:n},(_,i)=>Number((min+i*step).toFixed(8)));if(a.at(-1)<max-1e-8)a.push(max);if(a.length>SCAN_MAX_LEVELS||new Set(a).size!==a.length||a.some(x=>!finite(x)||x<=0||x>max+1e-8))throw Error('档位数量或数值精度不合法');return a;}
function scanParamsValid(){scanInit(W);let nums=['scanRepeat','scanConfirmRepeat'];
  if(scanBases().some(c=>!isMaxCase106(c.key)))nums.push('scanMinN',...(W.searchAxis==='concurrency'?['scanFactor']:['scanRateCap','scanRateSeconds']));
  return nums.every(k=>Number.isSafeInteger(W[k])&&W[k]>0)&&W.scanRepeat<=20&&W.scanConfirmRepeat>=3&&W.scanConfirmRepeat<=20;}
function scanCount(){try{return scanBases().reduce((n,c)=>n+scanLevels(scanCfg(c.key),W.searchAxis).length,0)}catch(e){return '待校验'}}
function checkScanDesign(msg=false){try{if(!scanParamsValid())throw Error('采样、并发保护及复测参数必须为正整数；探索次数≤20，确认次数3～20');let bases=scanBases(),n=scanCount();if(bases.some(c=>!isMaxCase106(c.key)))scanLevels(scanGlobal(),W.searchAxis);if(!bases.length||!finite(n)||n>SCAN_MAX_ROWS)throw Error('无有效评价点或单路径超过2000条，请分批生成');for(let c of bases)for(let v of scanLevels(scanCfg(c.key),W.searchAxis)){let n=scanSample106(W,c.key,v,W.searchAxis).n;if(!Number.isSafeInteger(n))throw Error('请求数超过安全整数范围')}return true}catch(e){if(msg)toast(e.message);return false}}
function scanSuggestion(c){if(W.searchAxis==='concurrency'&&historicalReplayProfile(W)){if(c.id==='C03')return {min:32,max:128,step:8};if(c.id==='C11')return {min:48,max:160,step:16};}return null;}
function stageScanRange(axis,key,value){
 const overrides=clone(W.scanOverrides||{});
 overrides[axis]??={};
 if(value)overrides[axis][key]=value;
 else delete overrides[axis][key];
 if(!stagePlan({scanOverrides:overrides}))return false;
 saveDraft();
 render();
 return true;
}
function scanDesignPanel(){scanInit(W);let axis=W.searchAxis,con=axis==='concurrency',bases=scanBases(),count=scanCount(),valid=checkScanDesign(),suffix=con?'(个)':'(req/s)';let rows=bases.map(c=>{let cfg=scanCfg(c.key),over=W.scanOverrides?.[axis]?.[c.key],sg=scanSuggestion(c);let num=0;try{num=scanLevels(cfg,axis).length}catch(e){}return `<tr><td><b>${esc(c.key)}</b><div class="muted">${esc(c.phase)} · ${c.wl==='W07'?'动态最长':fmt(c.il)}/${fmt(c.ol)}</div></td>${['min','max','step'].map(k=>`<td><input class="finput scan-num" aria-label="${esc(c.key+' '+k)}" data-scan-override="${esc(c.key)}" data-part="${k}" type="number" step="any" value="${esc(cfg[k]??'')}"></td>`).join('')}<td>${num||'待校验'}</td><td>${over?'独立配置':isMaxCase106(c.key)?'最长序列独立默认':'继承全局'} ${sg?b6('应用历史建议','scan-recommend','action',`data-key="${esc(c.key)}" title="参考锚点，不是现场授权上限"`):''} ${over?b6('恢复默认','scan-reset','action',`data-key="${esc(c.key)}"`):''}</td></tr>`}).join('');return `<section class="scan-config"><div class="sectiontitle"><div><h3>预设档位摸高</h3><div class="desc">等步长扫描，先生成全部运行用例，再使用既有 AISBench 脚本执行。不会自动发起请求。</div></div>${pill(valid?'参数可生成':'参数待修正',valid?'green':'amber')}</div>${scanControls(bases,con)}${note('上界即使不整除步长也会作为最后一档。每组最多200档、每条路径最多2000条。并发扫描固定R=0，现场须确认不限速语义；速率扫描固定C。保留数据集、公共前缀组数及同组seed，不按C隐式改变G。推荐值不是容量承诺或现场压测授权。','warning')}<div class="sectiontitle"><h3>逐评价点配置（可覆盖全局）</h3><span class="muted">${bases.length} 组 · ${esc(count)} 条/路径 · ${finite(count)&&valid?count*W.paths.length*W.scanRepeat:'—'} 次预计探索</span></div><div class="tablewrap" style="max-height:300px"><table><thead><tr><th>评价点</th><th>下界${suffix}</th><th>上界${suffix}</th><th>步长${suffix}</th><th>档位数</th><th>来源 / 操作</th></tr></thead><tbody>${rows||'<tr><td colspan="6">请先选择标准评价点</td></tr>'}</tbody></table></div>${note('同模型/设备/版本的历史建议：C03参考并发70，C11参考并发96。点击应用建议后生成独立范围；未选择时继承通用默认值。')}</section>`;}
// Extend the existing generation and validation, rather than creating another test-suite system.
const originalMakeRows10=makeRows;
makeRows=function(){if(W.mode==='slo'&&!checkScanDesign(true)){W.rows=[];return;}originalMakeRows10();delete W.scanRequirements;if(W.mode!=='slo')return;let bases=W.rows.slice(),rows=[];W.counter=0;for(let i=0;i<bases.length;i++){let b=bases[i],key=W.suite==='Unified'?b.case_id:b.case_id+'_'+(b.tpot===50?'high':'low'),axis=W.searchAxis,cfg=scanCfg(key),seed=b.seed;for(let level of scanLevels(cfg,axis)){let uid=++W.counter,r={...clone(b),uid,name:`PL_${b.case_id}_${b.phase==='纯P'?'P':b.tpot===50?'H':'L'}_${axis==='concurrency'?'C':'R'}${String(level).replace('.','p')}_${String(uid).padStart(4,'0')}`,scanKey:String(i+1).padStart(3,'0'),scanAxis:axis,scanRound:1,scanKind:'explore',scanPlan:clone(cfg),seed,repeat:W.scanRepeat,origin:b.origin+'；预设档位扫描'};{let sample=scanSample106(W,key,level,axis);r.concurrency=sample.c;r.request_rate=sample.r;r.data_num=sample.n;}if(Number.isInteger(r.prefix_num))r.data_num=Math.max(r.data_num,r.prefix_num);rows.push(pressureStamp(r,'scan',{axis,level}))}}W.rows=rows;
  if(W.suite==='Unified') W.scanRequirements=Object.fromEntries(rows.map(r=>[r.scanKey,{id:r.case_id,plan:clone(r.scanPlan)}]));
  W.sel=[];invalidateDraftConfirmation();};
// Validate each initial cohort against its frozen grid, not just the levels still present.
function scanCoverageErrors(rows,profile){
  const errors=[],groups=new Map(),seen=new Set();
  // A draft saved by an older build can already have a truncated requirements
  // map. Never re-expand historical snapshots, unchanged copies or follow-ups.
  if(profile===W&&profile.suite==='Unified'&&!profile.pendingPlan&&!profile.catalogEditing&&
     !profile.generated.length&&draftListState()!=='inherited'&&!rows.some(r=>r.inheritGroup)){
    const covered=new Set(rows.map(r=>r.case_id));
    for(const point of expandedUnified()){
      if(!covered.has(point.id))errors.push(point.id+'：扫描组已删除，请重新生成或调整所选用例');
    }
  }
  for(const row of rows){
    if(row.inheritGroup || (!row.sloSource&&profile.suite!=='Unified'))continue;
    if(!row.scanKey||!row.scanPlan||row.scanAxis!==profile.searchAxis){
      errors.push(row.name+'：缺少有效扫描计划');continue;
    }
    const entry=profile.scanRequirements?.[row.scanKey];
    if(entry&&(entry.id!==row.case_id||JSON.stringify(entry.plan)!==JSON.stringify(row.scanPlan)))
      errors.push(row.name+'：扫描计划已变更，请重新生成');
    seen.add(row.scanKey);
    const key=row.scanKey+'|'+scanSignature({profile,route:profile.route||profile.paths?.[0]},row);
    if(!groups.has(key))groups.set(key,{row,levels:[]});
    groups.get(key).levels.push(row[row.scanAxis]);
  }
  if(!rows.some(r=>r.inheritGroup))for(const [key,entry] of Object.entries(profile.scanRequirements||{})){
    if(!seen.has(key)){
      const message=entry.id+'：扫描组已删除，请重新生成或调整所选用例';
      if(!errors.includes(message))errors.push(message);
    }
  }
  for(const {row:r,levels} of groups.values()){
    let expected;
    try{expected=scanLevels(r.scanPlan,r.scanAxis);}catch(e){errors.push(e.message);continue;}
    const actual=new Set(levels),missing=expected.filter(x=>!actual.has(x));
    if(missing.length||levels.length!==expected.length){
      const target=[r.ttft!=null?r.ttft+' s':'',r.tpot!=null?r.tpot+' ms':''].filter(Boolean).join(' / ');
      errors.push(r.case_id+' · '+target+' 覆盖 '+(expected.length-missing.length)+'/'+expected.length+
        ' 档。'+(missing.length?'缺少 '+missing.slice(0,8).join('、')+'。':'存在重复或越界档位。')+'请统一同组目标或另建完整计划');
    }
  }
  return errors;
}
const originalValidate10=validateRows;
validateRows=function(rows,profile=W){let x=originalValidate10(rows,profile);if(profile.mode==='slo'&&(profile.scanRequirements||rows.some(r=>r.scanKey))){if(profile===W&&(!Number.isSafeInteger(profile.scanConfirmRepeat)||profile.scanConfirmRepeat<3||profile.scanConfirmRepeat>20))x.errors.push('最终确认复测次数应为 3 到 20 的整数');if(profile.scanRequirements||rows.some(r=>r.sloSource))x.errors.push(...scanCoverageErrors(rows,profile));if(rows.length>SCAN_MAX_ROWS)x.errors.push('单路径最多2000条');for(let r of rows.filter(r=>r.scanKey)){if(r.scanAxis==='concurrency'&&r.request_rate!==0)x.errors.push(r.name+'：并发摸高必须保持R=0');if(r.scanAxis==='request_rate'&&(!finite(r.request_rate)||r.request_rate<=0))x.errors.push(r.name+'：速率摸高R必须为正数');if(r.inheritGroup&&r.inheritSignature!==scanSignature({profile,route:profile.route||profile.paths?.[0]},r))x.errors.push(r.name+'：二次摸高/复测的冻结条件已改变，请恢复原条件或新建独立测试套');}}return x;};
const originalStep5_10=step5;
step5=function(){let h=originalStep5_10();if(W.mode==='slo'&&W.rows.some(r=>r.scanKey)){h=note(`预设摸高：${new Set(W.rows.map(r=>r.scanKey)).size} 个来源组 / ${W.rows.length} 条运行用例。可编辑、复制或删除档位；组内修改非寻优变量将自动分为独立轨迹。`)+h;h=h.replace(th('方式'),th('摸高组')+th('方式'));/* insert cells in rendered HTML via exact phase cell matching */h=h.replace(/<td>(完整PD|纯P|纯D)<\/td>/g,(m,phase,off)=>{let idx=(h.slice(0,off).match(/<tr>/g)||[]).length-2;return `<td>${esc(W.rows[idx]?.scanKey||'—')}</td>${m}`})}return h;};
// Preserve input values while editing; re-render totals on committed change.
document.addEventListener('change',e=>{let el=e.target;if(el.dataset.scanOverride){let key=el.dataset.scanOverride,axis=W.searchAxis,cfg=scanCfg(key),part=el.dataset.part,value=nval(el.value);
 if(cfg[part]===value)return;
 if(!stageScanRange(axis,key,{...(W.scanOverrides?.[axis]?.[key]||{}),[part]:value})){
   el.value=cfg[part]??'';
 }
 return;
}if(W.step===4&&el.dataset.w&&structuralDraftField(el.dataset.w)&&el.tagName==='INPUT'){
   const expanded=document.querySelector('[data-sampling]')?.open;
   render();
   const panel=document.querySelector('[data-sampling]');
   if(panel&&expanded)panel.open=true;
 }if(el.id==='scan-group'){scanGroupSelected=el.value;render()}if(el.id==='scan-metric'){scanMetric=el.value;render()}});
// Grouping: per generated suite/path, per source evaluation point; split edits by immutable comparison signature.
function scanSignature(s,c) {
  const p=s.profile||{},axis=c.scanAxis;
  const env=['model','quant','weights','tokenizer','device','cards','pcards','dcards','version','build','cann','driver','firmware','product_combination','deploy','p','d','parallel','context','features','cacheMethod','dMechanism'];
  const vals=env.map(k=>p[k]??null);
  const fields=['case_id','phase','input_len','output_len','dataset_type','prefix_ratio','prefix_num','seed','dp','prefix_test','enable_think','target_cache','ttft','tpot'];
  const load=fields.map(k => {
    if (p.prefixContract === PREFIX_CONTRACT) {
      if (k === 'target_cache') return PREFIX_CONTRACT;
      if (k === 'prefix_ratio') return c.phase === '纯D' ? null : prefixRatio(c.prefix_ratio);
    }
    return c[k]??null;
  });
  return JSON.stringify([s.route||p.route||null,...vals,axis,...load,axis==='concurrency'?c.request_rate:c.concurrency,...(c.maxSequence?[c.maxSequence]:[])]);
}

function trajectoryRunMatches(entry, run) {
  if (run.prefixConflict || pendingPrefixConflict(entry.s,run.identity,run.configVersion)) return false;
  if (entry.c.phase === '纯D') return true;
  const planned = prefixRatio(entry.c.prefix_ratio);
  return planned !== null && resultPrefixRatio(entry.s,run) === planned;
}

function groupFor(s,c){if(!c?.searchGroup||!c.scanAxis)return null;let sig=scanSignature(s,c);return c.searchGroup+'~'+stableHash(sig);}
function scanEntries(){return DB.suites.filter(s=>s.profile.mode==='slo').flatMap(s=>s.rows.filter(c=>groupFor(s,c)).map(c=>({s,c,key:groupFor(s,c),level:c.scanAxis==='concurrency'?c.concurrency:c.request_rate})));}
function groupEntries(key){return scanEntries().filter(x=>x.key===key);}
function scanRunEntry(r){let s=suiteOf(r.suiteId),c=s?.rows.find(c=>c.name===r.name);return s&&c?{s,c,key:groupFor(s,c),level:c.scanAxis==='concurrency'?c.concurrency:c.request_rate}:null;}
function scanLabel(e){return `${e.c.case_id} · ${e.c.phase} · 前缀 ${showPrefixRatio(frozenPrefixRatio(e.s,e.c),e.c.phase)} · ${scene9(e.s.profile,e.c)} · ${e.c.scanAxis==='concurrency'?'并发':'速率'} · ${e.key}`}
function scanCheck(e,r){let v=r.values,c=e.c,s=e.s,bad=[],missing=[];let chk=(val,pred,txt)=>{if(!finite(val))missing.push(txt+'缺失');else if(!pred(val))bad.push(txt+'不符')};let checkTarget=(name,limit,actual,mul)=>{if(!finite(limit)||limit<=0)missing.push(name+'目标未定义');else chk(actual,x=>x<=limit*mul,name+' P90')};if(c.phase!=='纯D')checkTarget('TTFT',executionTarget(c,'ttft'),v.ttft_p90,1000);if(c.phase!=='纯P')checkTarget('TPOT',executionTarget(c,'tpot'),v.tpot_p90,1);chk(v.success_rate,x=>x>=.99,'成功率≥99%');chk(v.joint_slo_rate,x=>x>=.90,'联合SLO≥90%');if(c.phase==='纯D'){
    if(!s.profile.dMechanism)missing.push('纯D执行机制未绑定');
    else if(s.profile.dMechanism==='D-PD-OBS')bad.push('完整PD观测不能认定纯D隔离');
  }else if(s.profile.prefixContract!==PREFIX_CONTRACT){
    const target=legacyPrefixPercent(c.target_cache);
    if(target===null)missing.push('缓存目标未定义');
    else chk(v.actual_cache_rate,x=>target===0?x<=.01:target===.9?x>=.88&&x<=.92:Math.abs(x-target)<=.02,'实际缓存复用率');
  }
  if(!trajectoryRunMatches(e,r))missing.push('公共前缀配置未核对');chk(v.actual_input,x=>x===c.input_len,'实际输入');chk(v.actual_output,x=>x===c.output_len,'实际输出');chk(v.total_req,x=>Number.isInteger(x)&&x===c.data_num,'实际请求数');chk(v.max_concurrency,x=>Number.isInteger(x)&&x>0&&x<=c.concurrency&&(c.scanAxis!=='concurrency'||x===c.concurrency),'实测并发');chk(v.request_rate,x=>Math.abs(x-c.request_rate)<1e-8,'请求速率配置');chk(v.e2e,x=>x>0,'测试窗口');chk(v.qps,x=>x>0,'QPS');if(!String(r.externalRun??'').trim()||resultDownload(r.raw))missing.push('缺少可用于独立复测的现场运行编号');if(r.sourceKey)missing.push('历史执行配置未完整验证');if(c.maxSequence){let a=maxResult106(s,c,r);if(a.bad.length)bad.push(...a.bad);if(!a.verified)missing.push('逐请求长度及截断证据未核验');}let good=finite(v.total_req)&&finite(v.joint_slo_rate)&&finite(v.e2e)&&v.e2e>0?v.total_req*v.joint_slo_rate/v.e2e:null;if(!finite(good)||good<=0)missing.push('无法计算 Goodput，请核对总请求数、联合达标率与测试时长');return {state:bad.length?'FAIL':missing.length?'UNKNOWN':'PASS',bad,missing,good};}
function median10(a){let x=a.slice().sort((a,b)=>a-b),n=x.length;return n? (x[Math.floor((n-1)/2)]+x[Math.floor(n/2)])/2:null}
function scanAnalysis(key,dependencyIds){let entries=groupEntries(key),by=new Map();for(let e of entries){if(!by.has(e.level))by.set(e.level,{level:e.level,entries:[],runs:[]});let a=by.get(e.level);a.entries.push(e);for(let r of resultsFor(e.s).filter(r=>r.name===e.c.name&&r.valid&&(!dependencyIds||dependencyIds.has(r.id))&&!baselineBinding103(r)&&!r.publicationDeleted&&trajectoryRunMatches(e,r)))a.runs.push({r,e,...scanCheck(e,r)})}let groups=[...by.values()].sort((a,b)=>a.level-b.level);for(let g of groups){let a=g.runs,confirm=a.filter(x=>x.e.c.scanKind==='confirm'),used=confirm.length?confirm:a,needed=Math.max(3,...g.entries.map(e=>Number(e.s.profile.scanConfirmRepeat)||3));let p90=a.filter(x=>x.state==='PASS');g.objective=used.length&&used.every(x=>finite(x.good))?median10(used.map(x=>x.good)):null;g.qps=median10(a.map(x=>x.r.values.qps).filter(finite));g.status=!a.length?'待测试':a.some(x=>x.state==='FAIL')?'超限/条件不符':a.some(x=>x.state==='UNKNOWN')?'证据不足':a.every(x=>x.state==='PASS')?'数值门禁通过':'待核';g.needed=needed;g.confirmRuns=confirm;let independence=new Set(used.map(x=>String(x.r.externalRun??'').trim()).filter(Boolean));g.independent=independence.size;g.ready=used.length>=needed&&independence.size>=needed&&used.every(x=>x.state==='PASS')&&finite(g.objective)&&g.objective>0&&a.every(x=>x.state==='PASS');if(g.ready){g.representative=used.slice().sort((a,b)=>Math.abs(a.good-g.objective)-Math.abs(b.good-g.objective)||a.r.id.localeCompare(b.r.id))[0]}}let candidates=groups.filter(g=>g.status==='数值门禁通过'&&finite(g.objective)).sort((a,b)=>b.objective-a.objective||a.level-b.level);let provisional=groups.filter(g=>g.runs.length&&g.runs.every(x=>!x.bad.length)&&g.runs.every(x=>{let v=x.r.values,c=x.e.c;return (c.phase==='纯D'||finite(v.ttft_p90)&&finite(c.ttft)&&v.ttft_p90<=1000*c.ttft)&&(c.phase==='纯P'||finite(v.tpot_p90)&&finite(c.tpot)&&v.tpot_p90<=c.tpot)})&&finite(g.qps)).sort((a,b)=>b.qps-a.qps||a.level-b.level);let best=candidates[0]||null,ready=groups.filter(g=>g.ready).sort((a,b)=>b.objective-a.objective||a.level-b.level)[0]||null;return {entries,groups,best,provisional:provisional[0]||null,ready,allCovered:groups.length>0&&groups.every(g=>g.runs.length)};}
let scanTab='detail',scanGroupSelected='',scanMetric='output_tps';
function scanChart10(a,metricKey){let m=M8[metricKey];if(!m)return '';let rows=a.groups.map(g=>({level:g.level,points:g.runs.filter(x=>finite(x.r.values[metricKey])).map(x=>({v:m.unit==='%'?x.r.values[metricKey]*100:x.r.values[metricKey],state:x.state,id:x.r.id}))}));let pts=rows.flatMap(g=>g.points.map(x=>({...x,level:g.level})));if(!pts.length)return '<div class="empty" style="padding:40px">当前指标没有已导入数值，空白不补0。</div>';let w=1000,h=300,L=78,R=26,T=32,B=48,xmin=Math.min(...rows.map(g=>g.level)),xmax=Math.max(...rows.map(g=>g.level)),limit=null,c=a.entries[0]?.c;if(metricKey==='ttft_p90'&&c?.phase!=='纯D'&&finite(c?.ttft))limit=c.ttft*1000;if(metricKey==='tpot_p90'&&c?.phase!=='纯P'&&finite(c?.tpot))limit=c.tpot;let ymax=Math.max(1,limit||0,...pts.map(p=>p.v))*1.12,x=v=>L+(xmax===xmin?.5:(v-xmin)/(xmax-xmin))*(w-L-R),y=v=>h-B-v/ymax*(h-T-B);let grid=Array.from({length:5},(_,i)=>{let v=ymax*i/4;return `<line x1="${L}" y1="${y(v)}" x2="${w-R}" y2="${y(v)}" stroke="#e0e6ee"/><text x="${L-8}" y="${y(v)+4}" text-anchor="end">${esc(fmt(v,2))}</text>`}).join('');let med=rows.map(g=>g.points.length?{level:g.level,v:median10(g.points.map(p=>p.v))}:null),segments=[],seg=[];for(let m of med){if(m)seg.push(m);else if(seg.length){segments.push(seg);seg=[]}}if(seg.length)segments.push(seg);let ticks=rows.filter((r,i)=>i===rows.length-1||i%Math.max(1,Math.ceil(rows.length/12))===0);return `<svg class="scan-chart" viewBox="0 0 ${w} ${h}" role="img" aria-label="${esc(m.header)}摸高轨迹"><g font-size="12" fill="#526174">${grid}<text x="${L}" y="18">${esc(m.header)}</text><path d="M${L} ${T}V${h-B}H${w-R}" fill="none" stroke="#64748b"/>${ticks.map(g=>`<text x="${x(g.level)}" y="${h-B+18}" text-anchor="middle">${esc(g.level)}</text>`).join('')}<text x="${w/2}" y="${h-8}" text-anchor="middle">${c.scanAxis==='concurrency'?'计划最大并发数 C':'计划请求速率 R (req/s)'}</text>${limit!==null?`<line x1="${L}" y1="${y(limit)}" x2="${w-R}" y2="${y(limit)}" stroke="#b45309" stroke-dasharray="6 4"/><text x="${w-R-5}" y="${y(limit)-6}" text-anchor="end" fill="#b45309">目标 ${esc(limit)} ms</text>`:''}${segments.map(seg=>`<polyline points="${seg.map(m=>`${x(m.level)},${y(m.v)}`).join(' ')}" fill="none" stroke="#527da5" stroke-width="2"/>`).join('')}${pts.map(p=>`<circle cx="${x(p.level)}" cy="${y(p.v)}" r="4.5" fill="${p.state==='PASS'?'#15803d':p.state==='FAIL'?'#b45309':'#8592a1'}" stroke="white"><title>${esc(p.id+' · '+fmt(p.v,5)+' · '+p.state)}</title></circle>`).join('')}</g></svg><div class="muted">蓝线：每档中位数（缺档断线）；绿点：数值门禁通过；橙点：超限/条件不符；灰点：证据不足。每次Run均独立显示。</div>`;}
function scanGroupList(s){let ids=new Set(s.rows.map(c=>groupFor(s,c)).filter(Boolean));return [...ids].map(key=>({key,label:scanLabel(groupEntries(key)[0])}));}
function scanFinalRecords(key){return DB.results.filter(r=>isBaselinePublished103(r)&&(DB.baselineGovernance?baselineEntry103(r)?.kind==='final'&&scanRunEntry(r)?.key===key:r.finalBaseline?.active&&r.finalBaseline.group===key));}
function scanPanel10(s){let list=scanGroupList(s);if(!list.length)return note('本测试套没有可识别的摸高组。历史固定SLO记录保留为过程参考，不能追认为最终基线。','warning');if(!list.some(g=>g.key===scanGroupSelected))scanGroupSelected=list[0].key;let key=scanGroupSelected,a=scanAnalysis(key),e=a.entries[0],best=a.best||a.provisional,provisional=!a.best&&!!a.provisional,finals=scanFinalRecords(key),canConfirm=a.allCovered&&a.best?.ready;let tested=a.groups.filter(x=>x.runs.length).length,met=a.groups.filter(x=>x.status==='数值门禁通过').length,confirmN=a.best?.needed||3;return `<section class="panel"><div class="panelbody"><div class="row"><div class="field" style="min-width:380px;flex:1"><label>摸高组（同一条件、同一路径）</label><select id="scan-group">${list.map(g=>`<option value="${esc(g.key)}" ${g.key===key?'selected':''}>${esc(g.label)}</option>`).join('')}</select></div><div class="field" style="min-width:220px"><label>分析指标</label><select id="scan-metric">${METRICS8.map(m=>`<option value="${m.key}" ${m.key===scanMetric?'selected':''}>${esc(m.header)}</option>`).join('')}</select></div></div><div class="scope"><span class="tag"><b>路径</b>${routeText(e.s.route)}</span><span class="tag"><b>场景</b>${esc(scene9(e.s.profile,e.c))}</span><span class="tag"><b>负载</b>${fmt(e.c.input_len)}/${fmt(e.c.output_len)}</span><span class="tag"><b>SLO</b>${sloPair8(e.c)} (s/ms)</span></div><div class="cards">${metric('已测档位',`${tested}/${a.groups.length}`,'跨补测套合并同组')}${metric('数值门禁通过',met,'需补环境与稳态证据')}${metric(provisional?'时延候选档位':'候选最优档位',best?.level??'—',provisional?'按QPS，仅参考':'按估算Goodput中位数')}${metric('最终基线',finals.length?scanRunEntry(finals[0])?.level:'未确认',finals.length?'已发布代表Run':'需核对独立复测与现场证据')}</div>${note('候选排名：指标符合要求的档位按达标请求吞吐估算值中位数排序；仅P90达标但缺完整证据时按QPS给出参考候选，不得确认最终基线。Goodput=正式请求总数×联合SLO达标率÷正式测量窗口，需在确认时核实分母与窗口。','warning')}<div class="row">${b6('生成二次摸高用例','scan-refine','',best&&a.groups.some(g=>g.level>best.level&&g.status==='超限/条件不符')?'':'disabled')}${b6('生成候选复测用例','scan-retest','',a.best?'':'disabled')}${b6('导出完整轨迹CSV','scan-export')}${b6('确认并发布最终基线','scan-confirm','primary',canConfirm?'':'disabled')}</div><p class="muted">最终确认条件：计划档位均有结果、最优候选数值门禁通过、至少${confirmN}个独立Run且无已测冲突，并人工确认环境、稳态、缓存/阶段隔离及Goodput口径。若出现新证据，应重新确认。</p>${scanChart10(a,scanMetric)}</div></section><section class="panel">${titlePanel('档位与候选判定','按冻结计划负载分组；实际并发、QPS及原始证据独立查看。')}<div class="tablewrap" style="max-height:520px"><table><thead><tr>${['计划档位','轮次','计划/已测Run','TTFT P90中位数(ms)','TPOT P90中位数(ms)','输出吞吐中位数(tps)','QPS中位数(req/s)','Goodput估算中位数(req/s)','判定','复测资格'].map(k=>th(k)).join('')}</tr></thead><tbody>${a.groups.map(g=>`<tr><td><b>${esc(g.level)}</b></td><td>${esc([...new Set(g.entries.map(x=>x.c.scanRound||1))].join('/'))}</td><td>${g.entries.reduce((n,x)=>n+(x.c.repeat||1),0)} / ${g.runs.length}</td><td>${fmt(median10(g.runs.map(x=>x.r.values.ttft_p90).filter(finite)),3)}</td><td>${fmt(median10(g.runs.map(x=>x.r.values.tpot_p90).filter(finite)),3)}</td><td>${fmt(median10(g.runs.map(x=>x.r.values.output_tps).filter(finite)),3)}</td><td>${fmt(g.qps,5)}</td><td>${fmt(g.objective,5)}</td><td>${pill(g===a.best?'候选最优':g===a.provisional&&!a.best?'参考候选':({'数值门禁通过':'指标符合要求','证据不足':'缺少必要数据','超限/条件不符':'指标超限或条件不符'}[g.status]||g.status),g.status==='数值门禁通过'?'green':g.status==='超限/条件不符'?'red':'gray')}</td><td>${g.ready?'可确认现场证据':'独立编号 '+g.independent+' / '+g.needed+' · '+(g.independent<g.needed?'需独立复测':'请核对条件和指标')}</td></tr>`).join('')}</tbody></table></div></section><section class="panel">${titlePanel('全部过程Run','每个导入结果及其门禁原因保留，不以Case ID去重。')}<div class="tablewrap" style="max-height:430px"><table><thead><tr>${['计划档位','测试套','运行名称','Run ID','结果判定','待核/异常原因','结果类型'].map(k=>th(k)).join('')}</tr></thead><tbody>${a.groups.flatMap(g=>g.runs.map(x=>`<tr><td>${g.level}</td><td>${esc(x.e.s.id)}</td><td>${esc(x.e.c.name)}</td><td>${b6(esc(x.r.externalRun||x.r.id),'run6','action',`data-key="${x.r.id}"`)}</td><td>${esc(x.state==='PASS'?'数值门禁通过':x.state==='FAIL'?'超限/不符':'证据不足')}</td><td class="wrap">${esc([...x.bad,...x.missing].join('；')||'仍需确认现场证据')}</td><td>${esc(isBaselinePublished103(x.r)&&baselineType103(x.r)==='final'?'最终基线':'已保存过程')}</td></tr>`)).join('')||'<tr><td colspan="7" class="empty">暂无实测。请先导出配置，在现场执行后导入结果。</td></tr>'}</tbody></table></div></section>`;}
const originalDetail10=renderResultDetail;
renderResultDetail=function(){let s=suiteOf(selectedSuite);if(!s)return originalDetail10();let has=s.profile.mode==='slo',tabs=has?`<div class="row scan-tabs">${b6('测试结果明细','scan-tab',scanTab==='detail'?'primary':'','data-key="detail"')}${b6('摸高分析','scan-tab',scanTab==='analysis'?'primary':'','data-key="analysis"')}</div>`:'';if(has&&scanTab==='analysis')return head('测试套详情',esc(s.name),b6('返回测试套列表','back-results')+suiteDetailExports104(s),'TEST RESULTS / V1.0.9')+tabs+scanPanel10(s);let h=originalDetail10();if(!has)return h;h=h.replace('<div class="scope">',tabs+'<div class="scope">').replaceAll('发布测试结果','发布过程数据').replaceAll('发布选中 / 全部有效结果','发布选中 / 全部有效过程数据').replace('未选择时发布本套全部可发布Run。','未选择时发布本套全部可发布Run为过程数据；最终基线请在摸高分析中确认。');return h};
const origPolicy10=policyFor;policyFor=function(s){let p=origPolicy10(s);if(s.profile.mode==='slo'){p.search.method='preset_grid';p.search.dynamic_executor=false;p.search.sampling={min_requests:s.profile.scanMinN,requests_per_concurrency:s.profile.scanFactor,rate_window_target_seconds:s.profile.scanRateSeconds,rate_concurrency_cap:s.profile.scanRateCap,explore_repeats:s.profile.scanRepeat,confirm_repeats:s.profile.scanConfirmRepeat};p.search.step=s.profile.searchAxis==='concurrency'?s.profile.searchStep:s.profile.searchRateStep;
  if(s.rows.some(r=>r.sloSource)){
    const first=s.rows[0].scanPlan;
    const same=first && s.rows.every(r=>JSON.stringify(r.scanPlan)===JSON.stringify(first));
    Object.assign(p.search,same?first:{min:null,max:null,step:null},{plan_source:'cases[].scan_plan'});
    if(s.rows.every(isMaxRow106)){
      Object.assign(p.search.sampling,{min_requests:s.profile.maxSequenceMinN??8,requests_per_concurrency:s.profile.maxSequenceFactor??3,
        rate_window_target_seconds:s.profile.maxSequenceRateSeconds??120,rate_concurrency_cap:s.profile.maxSequenceRateCap??8});
    }else if(s.rows.some(isMaxRow106)){
      for(let i=0;i<s.rows.length;i++)if(!isMaxRow106(s.rows[i]))p.cases[i].sampling={...p.search.sampling};
      p.search.sampling={source:'cases[].sampling'};
    }
  }
p.cases=p.cases.map((c,i)=>({...c,search_group_id:groupFor(s,s.rows[i]),scan_axis:s.rows[i].scanAxis,scan_level:s.rows[i].scanAxis==='concurrency'?s.rows[i].concurrency:s.rows[i].request_rate,scan_round:s.rows[i].scanRound,scan_kind:s.rows[i].scanKind,scan_plan:s.rows[i].scanPlan}));}return p;};
const origMapping10=mappingFor;mappingFor=function(s){return origMapping10(s).map((m,i)=>{let c=s.rows[i];return c.scanKey?{...m,search_group_id:groupFor(s,c),scan_axis:c.scanAxis,scan_level:c.scanAxis==='concurrency'?c.concurrency:c.request_rate,scan_round:c.scanRound||1,scan_kind:c.scanKind}:m})};
const origTemplate10=templateMatrix8;templateMatrix8=function(s){let m=origTemplate10(s);if(!s.rows.some(c=>c.scanKey))return m;let n=templateInfo8.length;m.headers.splice(n,0,'摸高组ID','摸高变量','计划摸高档位(C或req/s)','摸高轮次','运行阶段');m.notes.splice(n,0,'配置冻结的组标识','concurrency或request_rate','按摸高变量解释；不是实测','同组补测轮次','explore/refine/confirm');m.rows.forEach((r,i)=>{let c=s.rows[i];r.splice(n,0,groupFor(s,c),c.scanAxis,c.scanAxis==='concurrency'?c.concurrency:c.request_rate,c.scanRound,c.scanKind)});return m};
// Do not claim a scan result matched its planned load just because the Case ID matched.
const origValidateImport10=validateImport;
validateImport=function(s,rows,file,hash){
  const accepted=origValidateImport10(s,rows,file,hash);
  for(const r of accepted){
    const c=s.rows.find(x=>x.name===r.name);
    if(!c)continue;
    for(const [key,cell] of Object.entries(r.raw)){
      const value=String(cell??'').trim();
      if(!value)continue;
      const header=normHeader8(key);
      if(header==='摸高组id'||header==='search_group_id'){
        // Bare IDs occur in legacy templates. Never truncate a supplied signature.
        if(value!==c.searchGroup&&value!==groupFor(s,c))r.errors.push('摸高组ID与冻结配置不一致');
      }else if(header==='计划摸高档位(c或req/s)'||header==='scan_level'){
        const expected=c[c.scanAxis];
        if(!c.scanAxis||BASELINE_KEY.decimal(cell)===null||
           BASELINE_KEY.decimal(cell)!==BASELINE_KEY.decimal(expected))r.errors.push('计划摸高档位与冻结配置不一致');
      }else if((header==='摸高变量'||header==='scan_axis')&&value!==c.scanAxis){
        r.errors.push('摸高变量与冻结配置不一致');
      }
    }
    r.valid=r.errors.length===0&&!r.duplicate;
  }
  return accepted;
};
// Publication is handled by lifecycle.js; process Runs are saved on import, never published.
function baselineKind10(h){let r=h?.__result?DB.results.find(r=>r.id===h.__result):DB.results.find(r=>r.published&&r.sourceKey===`${h?.['交付页签']}:${h?.['交付行号']}`);if(!r)return '历史参考';if(r.finalBaseline?.active)return '最终基线';return suiteOf(r.suiteId)?.profile.mode==='slo'?'摸高过程':r.sourceKey?'历史已关联':'固定负载结果';}
compareMethod9=function(h){let k=baselineKind10(h);if(k==='摸高过程')return 'slo_process';if(k==='最终基线')return 'slo_final';if(!h.__result)return 'history';return suiteOf(h.__suite)?.profile?.mode||'unknown'};
function goodput10(r,options){return DB.baselineGovernance?(baselineEntry103(r,DB,options?.index)?.certificate?.representative_goodput??null):r?.finalBaseline?.active?r.finalBaseline.representative_goodput:null;}
function scanFollowup(kind){let a=scanAnalysis(scanGroupSelected),b=kind==='confirm'?a.best:a.best||a.provisional;if(!b){toast('暂无候选档位');return}let e=b.entries[0],src=e.s,c=e.c,axis=c.scanAxis,levels,plan,round=1+Math.max(...a.entries.map(x=>x.c.scanRound||1));if(kind==='confirm'){levels=[b.level];plan={min:b.level,max:b.level,step:axis==='concurrency'?1:0.1}}else{let next=a.groups.find(x=>x.level>b.level&&x.status==='超限/条件不符');if(!next){toast('没有更高的已测超限档位；可返回设计手动扩大范围');return}let step=axis==='concurrency'?Math.max(1,Math.floor((next.level-b.level)/4)):Math.max(.000001,Number(((next.level-b.level)/4).toFixed(6)));plan={min:b.level,max:next.level,step};levels=scanLevels(plan,axis).filter(x=>!a.groups.some(g=>g.level===x&&g.runs.length));if(!levels.length){toast('临界区间已无未测档位');return}}let d=draftFromFrozen(src);Object.assign(d,{step:5,maxStep:5,paths:[src.route],suite:src.standard,selected:[c.case_id],copyOf:src.id,rows:[],sel:[],counter:0,generated:[],confirmed:false});scanInit(d);if(c.maxSequence?.paths?.length===2)d.maxSequenceScope='both';for(let level of levels){let u=++d.counter,r={...clone(c),uid:u,ecid:undefined,searchGroup:undefined,inheritGroup:c.searchGroup,inheritSignature:scanSignature(src,c),scanRound:round,scanKind:kind,scanPlan:plan,name:`PL_${c.case_id}_${kind==='confirm'?'CONF':'REF'}${round}_${axis==='concurrency'?'C':'R'}${String(level).replace('.','p')}_${u}`,repeat:kind==='confirm'?d.scanConfirmRepeat:d.scanRepeat,origin:`同组 ${kind==='confirm'?'复测':'细粒度补测'}；来源 ${src.id}`};if(kind!=='confirm'){let sample=scanSample106(d,c.case_id,level,axis);r.concurrency=sample.c;r.request_rate=sample.r;r.data_num=Math.max(sample.n,c.prefix_num||0)}d.rows.push(pressureStamp(r,kind==='confirm'?'retest':'followup',{suiteId:src.id,version:src.version,runName:c.name,axis,level}))}delete d.scanRequirements;d.caseListState='ready';replaceDraft(d,'创建同组补测或复测');}
function scanConfirmDrawer(){if(LAB_SHARED.publicEntry){toast('最终基线请在本机工作台确认');return;}let a=scanAnalysis(scanGroupSelected),b=a.best;if(!a.allCovered||!b?.ready){toast('请先核对各档指标并完成独立复测');return;}openDrawer('确认并发布最终基线',scanLabel(b.entries[0]),`${kv([['候选档位',b.level],['独立复测要求',b.needed],['中位数Goodput估算(req/s)',fmt(b.objective,6)],['代表Run',b.representative.r.externalRun||b.representative.r.id],['代表Run实测Goodput估算(req/s)',fmt(b.representative.good,6)]])}${note('确认发布仅代表已测范围内的最优达标点，不代表全局最大性能。请核验现场证据，平台不能自动验证执行环境。','warning')}<div class="scan-evidence">${[['env','模型、量化、软硬件、路径及实际负载与冻结配置一致'],['steady','样本量、预热及正式窗口符合要求，复测相互独立'],['cache',b.entries[0].s.profile.prefixContract===PREFIX_CONTRACT?'公共前缀构造、P/D隔离及请求长度已核对':'实际缓存口径、P/D隔离及请求长度符合标准'],['goodput','联合SLO分母为全部正式请求，窗口为同一正式测量窗口；速率扫描未被客户端截流']].map(([k,t])=>`<label class="inline-check"><input type="checkbox" id="scan-ev-${k}"> ${esc(t)}</label>`).join('')}</div><div class="field"><label>现场证据编号 / 文件路径及审核说明（必填）</label><textarea id="scan-evidence-note" rows="3" class="finput" placeholder="例：运行日志、请求级明细、配置包及复测记录位置"></textarea></div>`,b6('取消','close6')+b6('确认发布最终基线','scan-confirm-now','primary',`data-key="${esc(scanGroupSelected)}"`));}
function scanConfirmNow(key){if(LAB_SHARED.publicEntry){toast('最终基线请在本机工作台确认');return;}if(!['env','steady','cache','goodput'].every(k=>$('scan-ev-'+k)?.checked)||!$('scan-evidence-note')?.value.trim()){toast('必须逐项确认现场证据并填写说明');return}let a=scanAnalysis(key),b=a.best;if(!a.allCovered||!b?.ready){toast('数据变化，候选不再具备确认资格');closeDrawer();render();return}let release;const apply=()=>{let rep=b.representative.r,at=isoNow();release=uniqueId('BL');let evidence=$('scan-evidence-note').value.trim();DB.baselineReleases??=[];let previous=scanFinalRecords(key);for(let r of previous)if(r.finalBaseline){r.finalBaseline.active=false;r.finalBaseline.supersededBy=release;for(let z of DB.baselineReleases)if(z.id===r.finalBaseline.id){z.active=false;z.supersededBy=release;}lcSaveProcess103(r,'被新的最终基线替代');}let info={id:release,group:key,active:true,level:b.level,objective:'goodput_req_per_s',median_goodput:b.objective,representative_goodput:b.representative.good,representative_run:rep.id,confirm_run_ids:b.runs.map(x=>x.r.id),covered_levels:a.groups.map(g=>g.level),confirmedAt:at,evidence,scope:'maximum_observed_eligible'};rep.finalBaseline=info;rep.published=true;rep.publicationKind='final';rep.publishedAt=at;rep.releaseId=release;DB.baselineReleases.push(clone(info));};if(LAB_SHARED.mode){try{lcTransaction(apply);}catch(e){toast(e.message);return;}}else{apply();persist();}updateHistory();closeDrawer();toast('已确认最终基线 '+release+'；过程Run继续保留');render();}
function scanExport(){let a=scanAnalysis(scanGroupSelected);let rows=a.groups.flatMap(g=>g.runs.map(x=>({摸高组ID:scanGroupSelected,测试套ID:x.e.s.id,运行名称:x.e.c.name,RunID:x.r.externalRun||'',系统测试记录编号:x.r.id,导出类型:'LAB摸高轨迹',计划档位:g.level,摸高变量:x.e.c.scanAxis,轮次:x.e.c.scanRound,阶段:x.e.c.scanKind,[PREFIX_LABEL]:resultPrefixRatio(x.e.s,x.r),数值门禁:x.state,原因:[...x.bad,...x.missing].join('；'),Goodput估算_req_s:x.good,...Object.fromEntries(METRICS8.map(m=>[m.header,metricDisplay8(x.r,m,x.e.c)])),发布类型:isBaselinePublished103(x.r)&&baselineType103(x.r)==='final'?'最终基线':'已保存过程'})));if(!rows.length){toast('暂无结果可导出');return}download(fileSafe(scanGroupSelected)+'_摸高轨迹.csv',csv(rows),'text/csv;charset=utf-8')}
document.addEventListener('click',e=>{let el=e.target.closest('button[data-v6]');if(!el||el.disabled)return;let k=el.dataset.key,a=el.dataset.v6;if(a==='scan-recommend'||a==='scan-reset'){const c=scanBases().find(c=>c.key===k);
 if(c)stageScanRange(W.searchAxis,k,a==='scan-reset'?null:scanSuggestion(c));
}else if(a==='scan-tab'){scanTab=k;render()}else if(a==='scan-open'){selectedSuite=k;scanGroupSelected=el.dataset.group||'';scanTab='analysis';resultSelected.clear();importStage=null;closeDrawer();go('resultDetail')}else if(a==='scan-refine')scanFollowup('refine');else if(a==='scan-retest')scanFollowup('confirm');else if(a==='scan-confirm')scanConfirmDrawer();else if(a==='scan-confirm-now')scanConfirmNow(k);else if(a==='scan-export')scanExport()});
// Reset tab before the original suite navigation handler runs.
document.addEventListener('click',e=>{let a=e.target.closest('button[data-v6]')?.dataset.v6;if(['open-suite','goto-suite','back-results','legacy-suite'].includes(a)){scanTab='detail';scanGroupSelected=''}},true);
// Existing backups remain valid; V1.0.9 fields are optional additions.
const oldMigrate10=migrate8;migrate8=function(db){let v=oldMigrate10(db);scanInit(v.draft);for(let s of v.suites){if(s.rows.some(c=>c.scanKey))scanInit(s.profile);}return v;};
window.PL10={levels:scanLevels,analysis:scanAnalysis,groupFor,check:scanCheck,get groups(){return [...new Set(scanEntries().map(x=>x.key))]},get baselineReleases(){return clone(DB.baselineReleases||[])}};
