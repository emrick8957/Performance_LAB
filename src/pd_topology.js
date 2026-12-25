// Frozen schema 6 retains only cards, deploy, p, d, pcards, dcards.
// pdMode/pdPerP/pdPerD are UI state for resumable drafts, never configuration facts.
const PdTopology = (() => {
  const roles=['p','d','pcards','dcards'];
  const transient=['pdMode','pdPerP','pdPerD'];
  const positive=x=>Number.isSafeInteger(x)&&x>0;
  const split=x=>x.deploy==='PD分离';
  const mixed=x=>x.deploy==='PD混部';
  const empty={pcards:null,dcards:null};
  const noRoles={p:null,d:null,...empty};
  const roleValue=(profile,key)=>mixed(profile)?null:profile[key];

  function infer(x) {
    if(!split(x))return {};
    if(x.pdMode)return {pdMode:x.pdMode,pdPerP:x.pdPerP,pdPerD:x.pdPerD};
    if(![x.cards,x.p,x.d,x.pcards,x.dcards].every(positive)||
       x.pcards+x.dcards!==x.cards||x.pcards%x.p||x.dcards%x.d)
      return {pdMode:'review'};
    const pdPerP=x.pcards/x.p, pdPerD=x.dcards/x.d;
    return pdPerP===pdPerD?{pdMode:'equal'}:{pdMode:'custom',pdPerP,pdPerD};
  }

  function calculate(x) {
    const fail=error=>({...empty,error});
    if(!positive(x.cards))return fail('请在第 02 步填写正整数总卡数');
    if(mixed(x))return {...noRoles,error:''};
    if(!split(x))return fail('请选择部署形态');
    const {pdMode,pdPerP,pdPerD}=infer(x);
    if(!['equal','custom'].includes(pdMode))return fail('历史配置无法推算每实例卡数，请核实原值并选择分配方式');
    if(!positive(x.p)||!positive(x.d))return fail('P、D 实例数均须为正整数');
    const equal=pdMode==='equal', count=x.p+x.d;
    if(equal&&x.cards%count)return fail(`${x.cards} 张卡无法均分给 ${count} 个实例，请调整实例数或选择不同规格`);
    const perP=equal?x.cards/count:pdPerP, perD=equal?x.cards/count:pdPerD;
    if(!positive(perP)||!positive(perD))return fail('请填写 P、D 每实例卡数，均须为正整数');
    const pcards=perP*x.p, dcards=perD*x.d;
    if(!positive(pcards)||!positive(dcards)||!positive(pcards+dcards))return fail('分配卡数超出有效范围');
    if(pcards+dcards!==x.cards)return fail(`P ${pcards} 张 + D ${dcards} 张 = ${pcards+dcards} 张，与总卡数 ${x.cards} 张不符`);
    return {pcards,dcards,perP,perD,error:''};
  }

  function issue(x) {
    const result=calculate(x);
    if(result.error)return result.error;
    if(split(x)&&(x.pcards!==result.pcards||x.dcards!==result.dcards))
      return '分配结果与配置不一致，请返回第 03 步核对';
    return '';
  }

  // Called only for a new draft or a detached copy. Never patch frozen profiles in place.
  function restore(draft,original) {
    for(const key of [...roles,'cards'])draft[key]=original[key]??null;
    for(const key of transient)delete draft[key];
    if(mixed(draft))Object.assign(draft,noRoles);
    else Object.assign(draft,infer(draft));
    return draft;
  }
  function change(x,key,value) {
    // Recover old drafts before applying the edit, so the first new quota wins.
    if(split(x)&&!x.pdMode)Object.assign(x,infer(x));
    x[key]=value;
    if(key==='deploy'){
      Object.assign(x,noRoles);
      for(const k of transient)delete x[k];
      if(split(x))x.pdMode='equal';
    }
    if(mixed(x)){Object.assign(x,noRoles);return;}
    if(!split(x))return;
    if(key==='pdMode'){
      delete x.pdPerP;delete x.pdPerD;
    }
    if(x.pdMode==='review')return;
    const {pcards,dcards}=calculate(x);
    Object.assign(x,{pcards,dcards});
  }
  function freeze(profile){
    for(const key of transient)delete profile[key];
    if(mixed(profile))Object.assign(profile,noRoles);
    return profile;
  }
  return {calculate,change,freeze,infer,issue,mixed,positive,restore,roleValue,split,
    affects:key=>['deploy','cards','p','d',...transient].includes(key)};
})();

function pdAllocation(draft) {
  const result=PdTopology.calculate(draft);
  if(result.error)return `<span class="pd-issue">${esc(result.error)}</span>`;
  if(PdTopology.mixed(draft))return `PD 混部共用 ${draft.cards} 张卡，P / D 独立资源分配不适用。`;
  return `<b>自动计算</b>　P 卡数 ${draft.p} × ${result.perP} = <strong>${result.pcards}</strong> 张　
    D 卡数 ${draft.d} × ${result.perD} = <strong>${result.dcards}</strong> 张　
    合计 ${draft.cards} 张`;
}
function pdFields(draft) {
  if(!draft.deploy)return '';
  const {pdMode,pdPerP,pdPerD}=PdTopology.infer(draft);
  const review=pdMode==='review';
  const modes=[['equal','每实例等卡'],['custom','P / D 每实例卡数不同']];
  if(review)modes.unshift(['review','请核对历史分配']);
  const output=`<output class="pd-allocation" data-pd-result aria-live="polite">${pdAllocation(draft)}</output>`;
  if(!PdTopology.split(draft))return output;
  return field('P实例数','p','number')+field('D实例数','d','number')+
    field('实例规格','pdMode','text','',modes,pdMode)+
    (pdMode==='custom'?field('P每实例卡数','pdPerP','number','',null,pdPerP)+
      field('D每实例卡数','pdPerD','number','',null,pdPerD):'')+
    (review?`<div class="pd-legacy">原配置为 P ${esc(draft.pcards??'未登记')} 张、D ${esc(draft.dcards??'未登记')} 张。请按实际部署核对。</div>`:'')+output;
}
