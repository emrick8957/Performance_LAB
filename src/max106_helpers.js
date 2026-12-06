// W07 functions used by the ordinary and scan flows. No workspace mutation or remote execution.
function isMaxCase106(id){return ['C13','C14','P07','D09','D10'].includes(id);}
function isMaxRow106(c){return !!(c?.maxSequence||isMaxCase106(c?.case_id));}
function maxDefault106(p,k,def){return p[k]===undefined?def:p[k];}
function maxPurpose106(p){return maxDefault106(p,'maxSequencePurpose','max');}
function maxReserve106(p){return maxDefault106(p,'maxSequenceReserve',1024);}
function maxRouteLimit106(p,path){return p[path==='ASCEND_NATIVE'?'maxSequenceNativeContext':'maxSequenceMAContext'];}
function maxPaths106(p){return p.maxSequenceScope==='both'?['ASCEND_NATIVE','MA_SERVICE']:[...new Set(p.paths||[p.route].filter(Boolean))].sort();}
function maxPlan106(p,paths=maxPaths106(p)){
 const positive=n=>Number.isSafeInteger(n)&&n>0;let reserve=maxReserve106(p);
 if(!positive(p.context))throw Error('配置上下文容量须为正整数');
 if(!Number.isSafeInteger(reserve)||reserve<0)throw Error('最长序列模板预留须为非负整数（已计入模板可设0）');
 if(!paths.length||paths.some(x=>!['ASCEND_NATIVE','MA_SERVICE'].includes(x)))throw Error('请选择有效测试路径');
 const routeLimits=Object.fromEntries(paths.map(path=>[path,maxRouteLimit106(p,path)]));
 for(let [path,cap] of Object.entries(routeLimits))if(!positive(cap))throw Error((path==='ASCEND_NATIVE'?'昇腾':'MA')+'有效上下文容量未绑定或非法');
 const effectiveContext=Math.min(p.context,...Object.values(routeLimits)),boundaryInput=effectiveContext-1024-reserve;
 if(!positive(boundaryInput))throw Error('有效容量必须大于输出预算1024＋模板预留');
 return {workloadId:'W07',purpose:maxPurpose106(p),paths:[...paths],routeLimits,configuredContext:p.context,effectiveContext,reserve,outputBudget:1024,boundaryInput};
}
function maxScanDefaults106(axis){return axis==='concurrency'?{min:1,max:8,step:1}:{min:.05,max:.4,step:.05};}
function scanSample106(p,key,level,axis){
 let w=isMaxCase106(key),min=w?maxDefault106(p,'maxSequenceMinN',8):p.scanMinN,factor=w?maxDefault106(p,'maxSequenceFactor',3):p.scanFactor,cap=w?maxDefault106(p,'maxSequenceRateCap',8):p.scanRateCap,seconds=w?maxDefault106(p,'maxSequenceRateSeconds',120):p.scanRateSeconds;
 if(axis==='concurrency')return {c:level,r:0,n:Math.max(min,level*factor)};
 return {c:cap,r:level,n:Math.max(min,cap,Math.ceil(level*seconds))};
}
function maxProbeLevels106(boundary){return [...new Set([131072,262144,524288,boundary].filter(x=>x<=boundary))].sort((a,b)=>a-b);}
// Average equality is a preliminary check; only explicit per-request evidence can qualify scan finalization.
function maxResult106(s,c,r){
 if(!c?.maxSequence)return {publishable:true,verified:false,bad:[],missing:[],status:''};
 let bad=[],missing=[],v=r?.values||{},raw=r?.raw||{},execution=String(raw['序列执行状态']??raw.max_sequence_execution??'未核验').trim(),status=String(raw['逐请求截断核验']??raw.max_sequence_truncation??'未核验').trim(),evidence=String(raw['长度核验证据']??raw.max_sequence_evidence??'').trim();
 for(let [k,label,target] of [['actual_input','实际平均输入',c.input_len],['actual_output','实际平均输出',c.output_len]]){if(!Number.isFinite(v[k]))missing.push(label+'缺失');else if(v[k]!==target)bad.push(label+'与冻结目标不符');}
 if(['拒绝','OOM','超时','失败','rejected','oom','timeout','failed'].includes(execution)||v.success_rate===0)bad.push('序列执行失败或全部请求失败');else if(!['未核验','成功','unknown','success',''].includes(execution))bad.push('执行状态不合法');
 if(status==='有截断'||status==='truncated')bad.push('报告存在截断');
 else if(!['未核验','未截断','verified_no_truncation','unknown',''].includes(status))bad.push('截断状态不合法');
 const verified=!bad.length&&!missing.length&&['未截断','verified_no_truncation'].includes(status)&&!!evidence;
 return {publishable:c.maxSequence.purpose!=='probe'&&!bad.length&&!missing.length,verified,bad,missing,status:bad.length?'长度/截断不符':missing.length?'长度证据缺失':verified?'逐请求长度已声明核验':'平均长度匹配 · 截断未核验',evidence};
}
