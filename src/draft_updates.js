// Only the draft carries pending settings and edit hints. Execution rows stay intact
// until the preview is accepted. Do not put either field into a frozen profile.
function mayUpdateRows(){
  if(W.generated.length)return false;
  if(maxPurpose106(W)==='probe'){toast('历史探索套仅供追溯，请另建测试套');return false;}
  if(edit105?.followup||W.rows.some(r=>r.inheritGroup)){
    toast('同组补测或复测保留原测试策略。请复制为独立测试套后再修改。');
    return false;
  }
  return true;
}

function stagePlan(changes){
  if(!mayUpdateRows())return false;
  if(W.rows.length){
    const pending=W.pendingPlan??={before:{},maxStep:W.maxStep};
    for(const [key,value] of Object.entries(changes)){
      // An empty wrapper records a previously absent, implicit default across JSON reloads.
      if(!Object.hasOwn(pending.before,key))pending.before[key]=W[key]===undefined?{}:{value:clone(W[key])};
      if(JSON.stringify(value)===JSON.stringify(pending.before[key].value))delete pending.before[key];
    }
    if(!Object.keys(pending.before).length){
      W.maxStep=Math.min(6,Math.max(W.maxStep,pending.maxStep));
      delete W.pendingPlan;
    }
  }else W.caseListState='pending';
  Object.assign(W,changes);
  invalidateDraftConfirmation(W.pendingPlan||!W.rows.length?4:6);
  return true;
}

function revertPlan(draft){
  const pending=draft.pendingPlan;
  for(const [key,old] of Object.entries(pending.before)){
    if(Object.hasOwn(old,'value'))draft[key]=old.value;
    else delete draft[key];
  }
  draft.maxStep=Math.min(6,Math.max(draft.maxStep,pending.maxStep));
  delete draft.pendingPlan;
}

function cancelPlan(){
  if(!W.pendingPlan)return;
  revertPlan(W);
  saveDraft();
  render();
}

function syncDraftSteps(){
  document.querySelectorAll('#content button[data-v6="jump"]').forEach(el=>{
    const step=Number(el.dataset.key);
    el.disabled=step>W.maxStep||(W.generated.length>0&&step<7);
  });
}

function stagedNotice(){
  if(!W.pendingPlan)return '';
  return `<div class="plan-note" role="status"><span>原有 ${W.rows.length} 行已保留。进入 Step 05 前将预览并确认更新。</span>
    ${b6('撤销本次调整','undo-plan')}</div>`;
}

function noteDraftEdits(row,values){
  const keys=Object.keys(values).filter(k=>row[k]!==values[k]);
  if(!keys.length)return;
  const byRow=W.editedFields??={};
  byRow[row.uid]=[...new Set([...(byRow[row.uid]||[]),...keys])];
}

const editLabels={
  name:'运行名称',input_len:'输入长度',output_len:'输出长度',data_num:'请求数',concurrency:'并发',
  request_rate:'请求速率',prefix_ratio:'前缀比例',prefix_num:'前缀数量',dataset_type:'数据集类型',
  seed:'seed',dp:'dp',repeat:'重复次数',prefix_test:'前缀测试',enable_think:'思考开关',ttft:'TTFT',tpot:'TPOT'
};

function rowEdits(row){
  const edits=[...new Set([...(W.editedFields?.[row.uid]||[]),...(row.pressureSource?.manualFields||[]),
    ...(row.sloSource?.manualFields||[])])].map(k=>editLabels[k]||k);
  if(row.derived&&!edits.length)edits.push('已修改');
  if(row.pressureSource?.kind==='copy'||W.caseListState==='inherited')edits.push('继承');
  return edits;
}

function updateGroup(row,plan){
  if(plan.suite!=='Unified')return JSON.stringify([row.case_id,plan.mode==='slo'?row.tpot:null]);
  if(plan.mode==='slo')return row.case_id;
  // A fixed run may cover two evaluation points of the same workload and phase.
  const source=catalogCase(row.case_id);
  return JSON.stringify([row.workloadId||source?.['基础负载ID']||row.case_id,row.phase,
    row.workloadRevision??source?.workloadRevision??0]);
}

function updateGroups(rows,plan){
  const groups=new Map();
  for(const row of rows){
    const key=updateGroup(row,plan);
    if(!groups.has(key))groups.set(key,[]);
    groups.get(key).push(row);
  }
  return groups;
}

function mustResample(oldRows,base,next,sample){
  if(next.mode!=='slo')return false;
  const rate=next.searchAxis==='request_rate', max=isMaxRow106(sample);
  const keys=['scanRepeat',...(max?
    ['maxSequenceMinN',...(rate?['maxSequenceRateCap','maxSequenceRateSeconds']:['maxSequenceFactor'])]:
    ['scanMinN',...(rate?['scanRateCap','scanRateSeconds']:['scanFactor'])])];
  if(next.suite!=='Unified')keys.push('legacyTTFT');
  return keys.some(k=>base[k]!==next[k])||oldRows.some(row=>row.scanAxis!==sample.scanAxis||
    ['min','max','step'].some(k=>row.scanPlan?.[k]!==sample.scanPlan[k]));
}

function retainDraftRow(old,sample,next){
  const row=clone(old),changes=[];
  if(sample.maxSequence && JSON.stringify(row.maxSequence)!==JSON.stringify(sample.maxSequence)){
    row.input_len=sample.input_len;
    row.maxSequence=clone(sample.maxSequence);
    changes.push('最长输入 '+old.input_len+' → '+row.input_len);
  }
  if(next.suite==='Unified'&&next.mode==='fixed'){
    const ids=targets=>targets?.map(t=>t.case_id).sort().join('|');
    if(ids(row.evaluationTargets)!==ids(sample.evaluationTargets)){
      const previous=new Map((row.evaluationTargets||[]).map(t=>[t.case_id,t]));
      row.evaluationTargets=sample.evaluationTargets.map(t=>previous.get(t.case_id)||{
        ...t,ttft:sample.workloadId==='W07'&&row.sloSource?row.sloSource.initial.ttft:t.ttft});
      changes.push('关联评价点 '+ids(row.evaluationTargets));
    }
    if(!sample.evaluationTargets.some(t=>t.case_id===row.case_id)){
      row.case_id=sample.case_id;
      row.source_id=sample.source_id;
      // Change the reference for a replaced primary Case, preserving explicit overrides.
      for(const key of ['ttft','tpot']){
        if(key==='ttft'&&row.workloadId==='W07')continue;
        const prior=row.sloSource?.initial?.[key]??row['ref_'+key];
        const edited=row.sloSource?.manualFields?.includes(key)||row[key]!==prior;
        row['ref_'+key]=sample['ref_'+key];
        if(row.sloSource)row.sloSource.initial[key]=sample[key];
        if(!edited)row[key]=sample[key];
      }
    }
  }
  return {row,changes};
}

// Run the same generators as first creation in a private candidate, synchronously.
// A failed capacity, sampling or size check must leave both W and DB.draft untouched.
function planPreview(force){
  const current=W;
  const base=clone(W);
  if(base.pendingPlan)revertPlan(base);
  const next=clone(W);
  delete next.pendingPlan;
  const full=force||base.suite!==next.suite||base.mode!==next.mode||
    (next.mode==='slo'&&base.searchAxis!==next.searchAxis);
  const unifiedScan=next.suite==='Unified'&&next.mode==='slo';
  const pathOnly=!full&&base.caseListState==='inherited'&&
    Object.keys(current.pendingPlan?.before||{}).join('|')==='paths';
  if(pathOnly&&wlInvalidCases(next,true).length&&!wlInvalidCases(next).length){
    if(!next.paths.length)throw Error('至少选择一条测试路径');
    try{
      W=next;
      const issue=firstDraftMaxPlanIssue106();
      if(issue)throw Error(issue);
    }finally{W=current;}
    return {next,impact:{kept:next.rows.length,updated:0,removed:0,added:0,lines:[]},missing:[]};
  }
  let previousScope;
  try{
    if(unifiedScan&&!full){
      W=base;
      previousScope=new Set(expandedUnified().map(point=>point.id));
    }
    W=next;
    if(!W.paths.length)throw Error('至少选择一条测试路径');
    if(!selectedBase().length)throw Error('请先选定标准用例');
    if(W.suite==='Unified'&&W.selected.some(id=>!catalogCases().some(c=>c['Case ID']===id)))
      throw Error('所选评价点已停用或修订，请先重新选择有效评价点');
    makeRows();
    if(!W.rows.length)return null;
  }finally{W=current;}
  const impact={kept:0,updated:0,removed:0,added:0,lines:[]};
  const prior=updateGroups(base.rows,base),fresh=updateGroups(next.rows,next);
  // Keep the generator's complete scope, including groups missing from the editor.
  // Dropping the last row of a scan group is not a change of selection.
  const missing=previousScope?[...fresh.keys()].filter(id=>previousScope.has(id)&&!prior.has(id)):[];
  const wasSelected=new Set(base.selected);
  if(!full&&!unifiedScan){
    for(const [key,batch] of fresh){
      if(prior.has(key))continue;
      const first=batch[0];
      const selected=wasSelected.has(first.case_id);
      if(selected && (base.mode==='fixed'||base.level===next.level) &&
        !mustResample(batch,base,next,first) &&
        !Object.keys(current.pendingPlan?.before||{}).some(k=>/^(search|scan)/.test(k)))fresh.delete(key);
    }
  }
  const rows=[],added=[];
  for(const [key,oldRows] of prior){
    const sample=fresh.get(key)?.[0];
    if(full||!sample||mustResample(oldRows,base,next,sample)){
      for(const row of oldRows)impact.lines.push({row,action:sample?'替换':'移除'});
      impact.removed+=oldRows.length;
      continue;
    }
    fresh.delete(key);
    for(const old of oldRows){
      const {row,changes}=retainDraftRow(old,sample,next);
      if(changes.length){
        impact.updated++;
        impact.lines.push({row:old,action:changes.join('、')});
      }else impact.kept++;
      rows.push(row);
    }
  }
  // Never let a new group reuse an existing row ID, name or scan key.
  let counter=rows.reduce((max,r)=>Math.max(max,Number(r.uid)||0),full?0:base.counter||0);
  let group=rows.reduce((max,r)=>Math.max(max,Number(r.scanKey)||0),0);
  const names=new Set(rows.map(r=>r.name));
  const scanKeys=new Set(rows.map(r=>r.scanKey));
  for(const batch of fresh.values()){
    let scanKey;
    if(next.mode==='slo'){
      do{scanKey=String(++group).padStart(3,'0');}while(scanKeys.has(scanKey));
      scanKeys.add(scanKey);
    }
    for(const row of batch){
      row.uid=++counter;
      if(scanKey)row.scanKey=scanKey;
      const name=row.name;
      for(let n=1;names.has(row.name);n++)row.name=name+'_'+n;
      names.add(row.name);
      impact.lines.push({row,action:'新增',added:true});
      added.push(row);
    }
  }
  impact.added=added.length;
  next.rows=rows.concat(added);
  if(!next.rows.length)throw Error('更新后没有运行用例。请调整所选用例，或撤销后重新生成。');
  next.counter=counter;
  next.sel=[];
  next.editedFields=Object.fromEntries(rows.filter(r=>base.editedFields?.[r.uid]).map(r=>[r.uid,base.editedFields[r.uid]]));
  if(unifiedScan){
    if(next.rows.length>SCAN_MAX_ROWS)throw Error('单路径最多 2000 条，请缩小摸高范围');
    // Keep existing group keys. Rebind the independently generated plan rather
    // than inferring required points from whichever execution rows survived.
    const required=new Map(Object.values(next.scanRequirements).map(entry=>[entry.id,entry]));
    const present=new Set(next.rows.map(row=>row.case_id));
    if([...required.keys()].some(id=>!present.has(id))||next.rows.some(row=>!required.has(row.case_id)))
      throw Error('扫描组与选定范围不一致，请核对所选用例');
    if(next.rows.every(r=>r.sloSource)){
      next.scanRequirements=Object.fromEntries(next.rows.map(r=>[r.scanKey,required.get(r.case_id)]));
    }else delete next.scanRequirements;
  }else delete next.scanRequirements;
  next.caseListState='ready';
  if(full||impact.added)delete next.copiedStandardVersion;
  return {next,impact,missing};
}

let draftDecision=null;
function reviewDraftAction(title,reason,impact,nextCount,buttonText,apply,cancel,action='commit-plan'){
  const fields=new Set();
  let manual=0;
  const lines=impact.lines.map(({row,action,added})=>{
    const edits=added?[]:rowEdits(row);
    if(edits.length)manual++;
    edits.forEach(k=>fields.add(k));
    return `<tr><td>${esc(row.case_id)}</td><td>${esc(row.name)}</td><td>${esc(action)}</td>
      <td>${esc(edits.join('、')||'—')}</td></tr>`;
  }).join('');
  const counts=[['原有',W.rows.length],['保留',impact.kept],['局部更新',impact.updated],['移除或替换',impact.removed],
    ['新生成',impact.added],['更新后',nextCount]];
  const summary=`<div class="plan-counts">${counts.map(([text,count])=>`<span>${text}<b>${count}</b></span>`).join('')}</div>`;
  const warning=impact.removed?'移除或替换的行不会沿用原编辑值。':'局部更新会保留仍适用的手工参数。';
  const message=manual?note(manual+' 行包含手调或继承配置（'+esc([...fields].join('、'))+'）。'+warning,'warning'):'';
  const detail=lines?`<details class="plan-details"><summary>查看受影响用例（${impact.lines.length}）</summary>
    <div class="tablewrap"><table data-t108-static><thead><tr><th>评价点</th><th>运行名称</th><th>处理方式</th><th>手调或继承</th></tr></thead>
    <tbody>${lines}</tbody></table></div></details>`:'';
  openDrawer(title,'仅更新当前草稿。行数按每条测试路径统计，已生成的测试套与历史结果保持不变。',
    note(esc(reason))+summary+message+detail,
    b6('取消','close6')+b6(buttonText,action,'primary'));
  draftDecision={draft:W,apply,cancel};
}

const closeBeforeDraftDecision=closeDrawer;
closeDrawer=function(...args){
  const decision=draftDecision;
  draftDecision=null;
  closeBeforeDraftDecision(...args);
  if(decision?.draft===W)decision.cancel?.();
};

function acceptDraftDecision(){
  const decision=draftDecision;
  draftDecision=null;
  closeDrawer();
  if(!decision||decision.draft!==W){toast('草稿已变化，请重新核对');return;}
  decision.apply();
}

function replacementImpact(rows){
  return {kept:W.rows.length-rows.length,updated:0,removed:rows.length,added:0,
    lines:rows.map(row=>({row,action:'移除'}))};
}

function replaceDraft(draft,action){
  const apply=()=>{W=draft;wlOnlySelected=false;saveDraft();closeDrawer();go('design');};
  const hasDraft=!W.generated.length&&(W.rows.length||W.step>1||W.pendingPlan||
    (DB.draft && JSON.stringify(profileFromDraft())!==JSON.stringify(draftProfileDefaults()))||
    W.selected.join('|')!==defaultDraft().selected.join('|'));
  if(!hasDraft){apply();return;}
  const impact=replacementImpact(W.rows);
  impact.added=draft.rows.length;
  reviewDraftAction(action+'并替换当前草稿？','当前草稿将被覆盖。取消可保留原有用例和配置。',
    impact,draft.rows.length,'确认替换',apply);
}

function draftProfileDefaults(){
  const draft=W;
  try{W=defaultDraft();return profileFromDraft();}finally{W=draft;}
}

function deleteSelectedDraftRows(){
  const selected=new Set(W.sel),remove=W.rows.filter(r=>selected.has(r.uid));
  if(!remove.length)return;
  reviewDraftAction('确认删除选中用例？',remove.length===W.rows.length?
    '将清空所有运行用例。清空后需要手动重新生成。':'仅删除选中行。固定 SLO 的扫描组仍需覆盖完整档位。',
    replacementImpact(remove),W.rows.length-remove.length,'确认删除',()=>{
      W.sel=[];
      for(const r of remove)if(W.editedFields)delete W.editedFields[r.uid];
      setDraftRows(W.rows.filter(r=>!selected.has(r.uid)));
      render();
    });
}

function updateReason(){
  const before=W.pendingPlan?.before||{};
  const labels={suite:'标准测试套',mode:'测试模式',level:'性能策略',selected:'标准用例',paths:'测试路径',
    searchAxis:'寻优变量',scanRepeat:'每档扫描次数',legacyTTFT:'扩展套 TTFT',scanOverrides:'逐评价点扫描范围',
    context:'最大上下文',maxSequenceScope:'最长序列比较口径',maxSequenceReserve:'模板预留',
    maxSequenceNativeContext:'昇腾有效容量',maxSequenceMAContext:'MA 有效容量',maxSequenceKVConfirmed:'KV 就绪状态'};
  const values={low:'低时延',high:'高吞吐',both:'两种策略',fixed:'固定负载',slo:'固定 SLO',
    concurrency:'最大并发',request_rate:'请求速率',Unified:'统一性能基准'};
  const show=(k,v)=>Array.isArray(v)?v.length+' 项':k==='maxSequenceScope'?
    (v==='both'?'双路径共同上限':'所选路径共同上限'):(Object.hasOwn(values,v)?values[v]:v??'默认');
  const names=Object.keys(before).map(k=>{
    if(k==='scanOverrides')return labels[k];
    const label=labels[k]||$('w-'+k)?.closest('.field')?.querySelector('label')?.textContent||'采样参数';
    return label+'（'+show(k,before[k].value)+' → '+show(k,W[k])+'）';
  });
  return (names.length?'本次调整了'+names.join('、')+'。':'')+'保留未受影响的用例。';
}

function previewDraftUpdate(advance=false){
  if(!mayUpdateRows())return;
  const explicit=!W.pendingPlan&&!firstDraftMaxPlanIssue106();
  let preview;
  try{preview=planPreview(explicit);}catch(error){toast(error.message);return;}
  if(!preview)return;
  const {next,impact,missing}=preview;
  if(missing.length){
    const ids=missing.join('、');
    openDrawer('仍有选中的扫描组缺少全部档位','尚未修改原用例',
      note(esc(ids)+' 已删除全部运行行，但仍在本次摸高范围内。可预览恢复这些组，或取消调整后在 Step 01 移除对应负载。','warning'),
      b6('取消调整','close6')+b6('预览恢复缺失组','commit-plan','primary'));
    draftDecision={draft:W,apply:()=>reviewUpdate(),cancel:cancelPlan};
    return;
  }
  reviewUpdate();
  function reviewUpdate(){
    const reason=explicit?'按当前负载默认值和测试策略重新生成，覆盖原有运行用例及手工编辑。':
      updateReason()+(missing.length?' 将恢复 '+missing.join('、')+' 的全部档位。':'');
    reviewDraftAction(explicit?'确认重新生成用例？':'确认更新运行用例',reason,impact,next.rows.length,
      explicit?'确认重新生成':missing.length?'确认恢复并更新':'确认更新',()=>{
        W=next;
        invalidateDraftConfirmation();
        stepMove(advance?5:W.step);
      },cancelPlan,'regen-now');
  }
}
