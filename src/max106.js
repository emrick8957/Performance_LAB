// W07 UI and validation. Existing frozen suites and workspace schema remain unchanged.
function hasMaxSelection106(){return W.suite==='Unified'&&W.selected.some(isMaxCase106);}
function maxField106(label,key,def,type='number',hint=''){
 let value=maxDefault106(W,key,def);return `<div class="field"><label for="w-${key}">${esc(label)}</label><input id="w-${key}" class="finput" data-w="${key}" type="${type}" ${type==='number'?'step="any"':''} value="${esc(value??'')}" placeholder="待绑定">${hint?`<small>${esc(hint)}</small>`:''}</div>`;
}
function maxCapacityNote106(){
  try{
    const plan=maxPlan106(W);
    return note(`最长输入 = ${fmt(plan.effectiveContext,0)} − 1024 − ${fmt(plan.reserve,0)} = <b>${fmt(plan.boundaryInput,0)}</b> Token。纯 P 使用相同输入，实际输出 1 Token。`,'warning');
  }catch(e){return note(esc(e.message),'warning');}
}
function maxEnvironment106(){
 return section('W07 · 最长序列有效容量',`<div class="formgrid">${maxField106('昇腾有效上下文容量(Token)','maxSequenceNativeContext',null,'number','按模型、引擎及实际服务限制核定；不是默认1M')}${maxField106('MA有效上下文容量(Token)','maxSequenceMAContext',null,'number','双路径都选时两项必填；仅单路径时仅绑定适用路径')}${maxField106('模板/特殊Token预留','maxSequenceReserve',1024,'number','若输入已包含全部模板开销可设0')}${field('最长序列比较口径','maxSequenceScope','text','单路径独立容量请分别创建；同序列比较可指定双路径共同长度',[['selected','所选路径共同上限'],['both','双路径共同上限（含单路径测试）']])}${maxField106('容量核验说明','maxSequenceCapacityEvidence','','text','可填写实际配置来源/测试报告，不自动证明容量')}</div><div data-max-capacity>${maxCapacityNote106()}</div>`);
}
const maxStep3Before106=step3;step3=function(){return maxStep3Before106()+(hasMaxSelection106()?maxEnvironment106():'')+decodeEnvironmentFields();};
function plannedCount106(){return expandedUnified().length;}

function longestDecodeSelected(){
  return hasMaxSelection106() && expandedUnified().some(c=>c.wl==='W07' && c.phase==='纯D');
}
function decodeEnvironmentFields(){
  if(W.suite!=='Unified'||!expandedUnified().some(c=>c.phase==='纯D'))return '';
  if(!longestDecodeSelected()){
    return section('纯 D · 执行条件',field('纯 D 执行机制','dMechanism','text',
      '摸高评价需确认隔离方式。完整 PD 中的观测不能用于纯 D 隔离评价。',[
        ['','请选择测试方式'],['D-REAL-KV','真实 KV 预热复用'],['D-SYN-KV','模拟 KV 隔离'],
        ['D-PD-OBS','完整 PD 中的 D 侧观测']
      ]));
  }
  return section('纯 D · 执行条件','<div class="formgrid two">'+
    field('纯D执行机制','dMechanism','text','最长序列需要真实 KV 预热复用',[['','请选择测试方式'],['D-REAL-KV','真实KV预热复用']])+
    field('最长序列真实KV已就绪','maxSequenceKVConfirmed','text','更改路径或容量后须重新核对',[['','未确认'],['confirmed','已确认真实KV及D侧隔离']])+'</div>');
}
function previewMaximum(){
  try {return fmt(maxPlan106(W).boundaryInput,0)+' Token';}
  catch(e){return e.message;}
}
function maxConfigErrors106(p,cases){let err=[];if(!cases.length)return err;try{maxPlan106(p);}catch(e){err.push(e.message);}
 if(maxPurpose106(p)!=='max')err.push('历史探索配置仅供追溯，请新建最长序列性能测试');
 if(cases.some(c=>c.phase==='纯D')&&(p.dMechanism!=='D-REAL-KV'||p.maxSequenceKVConfirmed!=='confirmed'))err.push('W07纯D须选择真实KV预热复用并确认最长序列KV就绪及D隔离');
 if(p.mode==='slo')for(let [k,v] of [['最低请求数',maxDefault106(p,'maxSequenceMinN',8)],
   ...(p.searchAxis==='concurrency' ? [['并发倍数',maxDefault106(p,'maxSequenceFactor',3)]] :
     [['速率保护并发',maxDefault106(p,'maxSequenceRateCap',8)],['速率采样时长',maxDefault106(p,'maxSequenceRateSeconds',120)]])])if(!Number.isSafeInteger(v)||v<=0)err.push('W07 '+k+'须为正整数');
 return err;
}
// Add values only to W07 rows. Normal W01–W06 rows and old frozen snapshots unchanged.
const mkrowBefore106=mkrow;
mkrow=function(c){
  const row=mkrowBefore106(c);
  if(c.wl!=='W07')return row;
  const plan=maxPlan106(W), defaults=longestDefaults();
  return {...row,input_len:plan.boundaryInput,repeat:3,ttft:c.phase==='纯D'?null:defaults.ttft,
    defaultRevision:defaults.revision,maxSequence:{...plan,targetInput:plan.boundaryInput},
    origin:'动态最长序列 · 默认值修订 '+defaults.revision+' · 输入长度按环境容量计算'};
};
const makeBefore106=makeRows;
makeRows=function(){
  if(maxPurpose106(W)==='probe'){
    toast('旧探索套仅供历史追溯，请另建测试套');return;
  }
  const base=expandedUnified().filter(c=>c.wl==='W07');
  const errors=maxConfigErrors106(W,base);
  if(errors.length){W.rows=[];toast(errors[0]);return;}
  delete W.maxSequenceTTFT;
  makeBefore106();
};
const checkBefore106=checkScanDesign;checkScanDesign=function(msg=false){let err=hasMaxSelection106()?maxConfigErrors106(W,expandedUnified().filter(c=>c.wl==='W07')):[];if(err.length){if(msg)toast(err[0]);return false;}return checkBefore106(msg);};
function frozenMaxPlanIssue106(profile,plan){
 if(!plan)return 'W07动态容量未解析，请确认后重新生成';
 let current;
 try{
  maxPlan106(profile);
  current=maxPlan106(profile,plan.paths);
 }catch(error){return error.message;}
 const selected=profile.paths||[profile.route];
 if(selected.some(path=>!plan.paths.includes(path))||(profile.route&&!plan.paths.includes(profile.route))){
  return '新增路径不属于冻结最长序列计划，请绑定容量并确认重新生成共同长度';
 }
 if(profile===W&&profile.maxSequenceScope!=='both'&&plan.paths.length!==selected.length)return '所选路径与冻结最长序列计划不同，请确认重新生成';
 if(profile.maxSequenceScope==='both'&&plan.paths.length!==2)return '双路径共同口径已改变，请确认重新生成';
 const frozen=Object.fromEntries(Object.keys(current).map(key=>[key,plan[key]]));
 if(JSON.stringify(canonical105(current))!==JSON.stringify(canonical105(frozen))){
  return '有效上下文、预留或用途已变，请确认重新生成 W07';
 }
 return '';
}

function firstDraftMaxPlanIssue106(){
 for(const row of W.rows.filter(isMaxRow106)){
  const issue=frozenMaxPlanIssue106(W,row.maxSequence);
  if(issue)return issue;
 }
 return '';
}

const validateBefore106=validateRows;
validateRows=function(rows,profile=W){
 let v=validateBefore106(rows,profile);
 for(let r of rows.filter(isMaxRow106)){
 const push=(a,t)=>a.push(r.name+'：'+t),m=r.maxSequence;
 const issue=frozenMaxPlanIssue106(profile,m);
 if(issue){push(v.errors,issue);continue;}
 if(!Number.isSafeInteger(m.targetInput)||m.targetInput<=0||m.targetInput>m.boundaryInput||r.input_len!==m.targetInput||m.purpose==='max'&&m.targetInput!==m.boundaryInput)push(v.errors,'W07输入必须匹配冻结长度；变更容量后重新生成');
 let out=r.phase==='纯P'?1:1024;if(r.output_len!==out||r.input_len+1024+m.reserve>m.effectiveContext)push(v.errors,'输出目标或模板预留超出最长序列预算');
 if(r.phase!=='纯D'&&(r.dataset_type!=='normal'||r.prefix_ratio!==0||r.prefix_num!==0||r.prefix_test!==false))push(v.errors,'W07 完整 PD / 纯 P 须使用公共前缀比例 0');
 if(r.phase==='纯D'&&(profile.dMechanism!=='D-REAL-KV'||profile.maxSequenceKVConfirmed!=='confirmed'))push(v.pending,'最长序列真实KV就绪/隔离机制未确认');
 if(!r.sloSource&&profile.mode==='slo'&&r.phase!=='纯D'&&(!finite(r.ttft)||r.ttft<=0))push(v.errors,'W07固定SLO须填写已标定TTFT');
 if(m.purpose==='probe'&&(profile.mode!=='fixed'||r.phase==='纯D'||r.concurrency!==1||r.request_rate!==0||r.data_num!==8||r.repeat!==1||!maxProbeLevels106(m.boundaryInput).includes(r.input_len)))push(v.errors,'边界探索仅固定负载、C=1、N=8、R=0、repeat=1及计划长度档位');
 if(!['max','probe'].includes(m.purpose))push(v.errors,'未知最长序列用途');
 if(r.phase!=='纯D'&&!finite(r.ttft))push(v.warnings,'TTFT待标定，不授予完整SLO资格');
 push(v.warnings,'最长序列为设计计算值；需实际长度、截断、稳态、显存及执行授权证据；样本量低时仅供探索，正式评价需补充样本');
 }return v;};
// Configuration metadata is exported as companion files; 14-column CONF remains untouched.
function projectedTTFT(s) {
  const rows=s.rows.filter(r=>r.maxSequence && r.phase!=='纯D');
  if(!s.rows.some(r=>r.sloSource))return s.profile.maxSequenceTTFT??null;
  const value=rows[0]?.ttft;
  return finite(value)&&value>0&&rows.every(r=>r.ttft===value)?value:null;
}
const maxProfileBefore106=profileExport;profileExport=function(s){let p=maxProfileBefore106(s),m=s.rows.filter(isMaxRow106).map(c=>c.maxSequence).filter(Boolean);if(m.length)p.max_sequence={plans:[...new Map(m.map(x=>[JSON.stringify(x),x])).values()],capacity_evidence:s.profile.maxSequenceCapacityEvidence||null,ttft_design_s:projectedTTFT(s),kv_confirmed:s.profile.maxSequenceKVConfirmed==='confirmed',scope:s.profile.maxSequenceScope||'selected',status:'DESIGN_ONLY_NOT_EXECUTED'};return p;};
const maxPolicyBefore106=policyFor;policyFor=function(s){let p=maxPolicyBefore106(s);if(s.rows.some(isMaxRow106))p.cases=p.cases.map((x,i)=>{let c=s.rows[i];return c.maxSequence?{...x,max_sequence:c.maxSequence,sampling:{data_num:c.data_num,concurrency:c.concurrency,request_rate:c.request_rate,repeat:c.repeat},length_evidence_required_for_final:true}:x;});return p;};
const maxMappingBefore106=mappingFor;mappingFor=function(s){let any=s.rows.some(isMaxRow106);return maxMappingBefore106(s).map((x,i)=>{let m=s.rows[i].maxSequence;return any?{...x,workload_id:m?'W07':s.rows[i].workloadId||'',max_sequence_purpose:m?.purpose??'',...(s.rows[i].sloSource?{default_revision:s.rows[i].defaultRevision??''}:{}),effective_context:m?.effectiveContext??'',template_reserve:m?.reserve??'',resolved_input:m?.targetInput??''}:x;});};
function addMaxColumns106(s,m){if(!s.rows.some(isMaxRow106))return m;let h=['最长序列用途','有效上下文容量(Token)','模板预留(Token)','逐请求截断核验','长度核验证据','序列执行状态'];m.headers.push(...h);m.notes.push('W07 max=性能测试；probe=长度探索','冻结的共同有效容量，非实测能力证明','冻结模板预留；不重复计算已包含的开销','未核验/未截断/有截断；均值一致不证明每请求未截断','填写逐请求Token统计、截断/拒绝日志或报告来源；正式自主摸高须核验','未核验/成功/拒绝/OOM/超时/失败；失败需提供证据且仅保存过程');m.rows.forEach((r,i)=>{let c=s.rows[i].maxSequence;r.push(...(c?[c.purpose,c.effectiveContext,c.reserve,'未核验','','未核验']:[null,null,null,null,null,null]));});return m;}
function maxImportCheck106(s,a,raws){for(let [i,r] of a.entries()){let c=r.baselineBinding||s.rows.find(x=>x.name===r.name);if(!c?.maxSequence)continue;let raw=raws[i]||r.raw||{},m=c.maxSequence;for(let [fields,target] of [[['最长序列用途','max_sequence_purpose'],m.purpose],[['有效上下文容量(Token)','effective_context'],m.effectiveContext],[['模板预留(Token)','template_reserve'],m.reserve]]){let val=lcField(raw,fields);if(val!=null&&val!==''&&String(val)!==String(target))r.errors.push(fields[0]+'与冻结W07配置不一致');}
 let failure=String(lcField(raw,['序列执行状态','max_sequence_execution'])||'').trim(),proof=String(lcField(raw,['长度核验证据','max_sequence_evidence'])||'').trim();if(!r.baselineBinding&&['拒绝','OOM','超时','失败','rejected','oom','timeout','failed'].includes(failure)&&proof){r.errors=r.errors.filter(e=>e!=='没有可识别的性能指标');r.warnings.push('明确失败状态及证据：仅登记失败观察，不填造性能值');}
 let a=maxResult106(s,c,r);r.warnings.push('W07 '+a.status,...a.bad,...a.missing);if(!a.verified)r.warnings.push('仅平均长度核对，逐请求截断状态不能自动推断');if(!a.publishable)r.warnings.push('W07仅保存测试结果，不具备基线发布资格');r.slo+=' · '+a.status+(c.phase!=='纯D'&&!finite(executionTarget(c,'ttft'))?' · TTFT待标定':'');r.valid=r.errors.length===0&&!r.duplicate;
 }return a;}
const maxValidateImportBefore106=validateImport;validateImport=function(s,rows,file,hash){return maxImportCheck106(s,maxValidateImportBefore106(s,rows,file,hash),rows);};
const maxExistingBefore106=lcExistingValidate;lcExistingValidate=function(s,rows,file,hash){return maxImportCheck106(s,maxExistingBefore106(s,rows,file,hash),rows);};
const maxKindBefore106=lcKind;
lcKind=function(r, options) {
  const index = options?.index;
  const s = index ? index.suites.get(r?.suiteId) : suiteOf(r?.suiteId);
  const c = s && resultCase102(s, r, index);
  if (c?.maxSequence?.purpose === 'probe') return '序列边界探索';
  return maxKindBefore106(r, options);
};
const maxPubLabelBefore106=lcPubLabel;lcPubLabel=function(r){let s=suiteOf(r?.suiteId),c=s&&resultCase102(s,r);if(c?.maxSequence){let a=maxResult106(s,c,r);if(c.maxSequence.purpose==='probe')return '已保存 · 序列边界探索（不入基线）';if(!a.publishable)return '已保存 · 长度条件待核（不入基线）';}return maxPubLabelBefore106(r);};
const maxDetailBefore106=renderResultDetail;renderResultDetail=function(){let h=maxDetailBefore106(),s=suiteOf(selectedSuite);if(!s?.rows.some(isMaxRow106))return h;let probe=s.rows.every(c=>c.maxSequence?.purpose==='probe'),msg=note(probe?'W07序列边界探索：结果仅保存。各档长度可查询、导出；不认定最大支持能力或发布基线。':'W07最长序列：实际平均输入/输出须符合冻结目标且无已报告截断，方可发布已有/固定负载基线。均值一致仅初筛；自主摸高最终点还需要逐请求截断证据。','warning');if(probe)h=h.replaceAll('发布测试结果','保存探索结果').replaceAll('发布选中 / 全部有效结果','探索结果仅保存').replace('未选择时发布本套全部可发布Run。','探索过程不发布。');return h.replace('<div class="scope">',msg+'<div class="scope">');};
function maxRunVerification(s,c,r){
  const m=c?.maxSequence;
  if(!s||!m)return '';
  const a=maxResult106(s,c,r);
  return `<details class="run-deployment"><summary>W07 · 长度核验 · ${esc(a.status)}</summary>${kv([
    ['测试目的',m.purpose],['有效上下文容量',m.effectiveContext],['模板预留',m.reserve],
    ['计划输入',m.targetInput],['实际输入',r.values.actual_input],['长度核验',a.status],
    ['逐请求核验证据',a.evidence||'未提供'],['基线资格',a.publishable?'可归集，仍需SLO及现场证据':'仅保存过程或待核']
  ])}</details>`;
}
// Use frozen length and token-accounting basis in compare; prevent cross-group mismatched-length rankings too.
const maxFactBefore106=v7fact;
v7fact=function(h, options){
  const index = options?.index;
  const f=maxFactBefore106(h, options), r=lcSourceRun(h, index);
  const s=index ? index.suites.get(r?.suiteId) : suiteOf(r?.suiteId);
  const c=s && resultCase102(s, r, index);
  if(c?.maxSequence){f.maxSequencePurpose=c.maxSequence.purpose;f.maxSequenceContext=c.maxSequence.effectiveContext;f.maxSequenceReserve=c.maxSequence.reserve;f.maxSequenceLengthStatus=maxResult106(s,c,r).status;f.baselineEvidence=(f.baselineEvidence||'')+' / '+f.maxSequenceLengthStatus;}return f;};
V7FIELDS.push(['maxSequenceContext','W07有效上下文(Token)'],['maxSequenceReserve','W07模板预留(Token)'],['maxSequenceLengthStatus','W07长度核验']);
// Render after committed W07 configuration edits so live previews stay consistent, without altering drafts when not selected.
document.addEventListener('change',e=>{if(e.target.dataset.w?.startsWith('maxSequence')&&e.target.tagName==='INPUT'&&[3,4].includes(W.step))render();});
window.PL106={plan:p=>maxPlan106(p),sample:scanSample106,probeLevels:maxProbeLevels106,result:(s,c,r)=>maxResult106(s,c,r),cases:()=>D.cases.filter(c=>c['基础负载ID']==='W07').map(c=>c['Case ID'])};
