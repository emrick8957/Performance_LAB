
// V1.0.9 — offline suite workflow. Original evidence remains immutable.
const LEG=JSON.parse($('legacy-data').textContent);
const LEG_SRC='既有用例库的执行配置';
const BASE_HISTORY=D.history.slice(),BASE_FACTS=D.facts.slice();
const BASE_HISTORY_KEYS=new Set(BASE_HISTORY.map(r=>`${r['交付页签']}:${r['交付行号']}`));
const CONF_FIELDS=['name','input_len','output_len','data_num','concurrency','request_rate','dataset_type','prefix_ratio','prefix_num','seed','dp','repeat','prefix_test','enable_think'];
const SUITES=[['Unified','统一性能基准',D.cases.length,'跨版本 / 跨型号 / 双路径；完整PD、纯P、纯D'],['Core','Core',60,'基础场景对照'],['Extended','Extended',140,'客户历史扩展负载；6类执行字段待绑定'],['Ratio','Ratio',41,'公共前缀比例专项'],['Historical','Historical',5,'固定速率及历史配置复现'],['Prefix','Prefix',137,'公共前缀综合性能']];
const routeText=r=>r==='ASCEND_NATIVE'?'昇腾':r==='MA_SERVICE'?'MA':'历史入口待核';
const STORAGE='performance-lab-v06-20261205';
let storeWarning='';
function readStore(){if(LAB_SHARED.mode)return labInitialWorkspace;try{let x=JSON.parse(localStorage.getItem(STORAGE)||'null');if(x&&x.version===6&&Array.isArray(x.suites)&&Array.isArray(x.results))return x}catch(e){storeWarning='本地存储不可用；请使用备份导出。'}return {version:6,seq:0,suites:[],results:[],imports:[],draft:null}}
let DB=readStore();
function persist(){try{localStorage.setItem(STORAGE,JSON.stringify(DB));return true}catch(e){storeWarning='本地存储失败；请导出备份后保留本次设计。';return false}}
const clone=x=>JSON.parse(JSON.stringify(x));
const nval=x=>x===null||x===undefined||x===''?null:Number(x);

const finite=x=>typeof x==='number'&&Number.isFinite(x);
const uniqueId=p=>p+'-'+String(++DB.seq).padStart(6,'0');
const isoNow=()=>new Date().toISOString();
const validPath=p=>p==='ASCEND_NATIVE'||p==='MA_SERVICE';
// V1.0.9: independent execution mode and performance goal; historical facts never infer a search method.
function scene9(p,c){if(p?.mode==='fixed')return '固定负载';if(p?.mode==='slo'){if(c?.phase==='纯P')return '纯P（TTFT寻优）';let t=c&&executionTarget(c,'tpot');if(t===20)return '低时延（SLO寻优）';if(t===50)return '高吞吐（SLO寻优）';return '自定义SLO寻优'}return '未指定'}
function actualScene9(s,c,r){if(r?.sourceKey){let h=BASE_HISTORY.find(x=>`${x['交付页签']}:${x['交付行号']}`===r.sourceKey);return h?.['场景']||'历史场景未指定'}return scene9(s?.profile,c)}
function actualProduct9(s,r){if(r?.sourceKey){let h=BASE_HISTORY.find(x=>`${x['交付页签']}:${x['交付行号']}`===r.sourceKey),t=h&&D.raw[h['交付页签']],row=t?.[Number(h?.['交付行号'])-1],i=t?.[0]?.findIndex(k=>['产品组合','产品形态'].includes(k));return row&&i>=0?row[i]:null}return s?.profile?.product_combination||null}
const bjFormatter9=new Intl.DateTimeFormat('sv-SE',{timeZone:'Asia/Shanghai',year:'numeric',month:'2-digit',day:'2-digit',hour:'2-digit',minute:'2-digit',second:'2-digit',hourCycle:'h23'});
function createdTime9(x){let t=x?new Date(x):null;return t&&Number.isFinite(+t)?bjFormatter9.format(t):'未记录'}
// V1.0.9: the baseline table is a projection of only active, explicitly published baseline records.
// Ephemeral indexes for one synchronous projection. Never keep them across a write.
// An ambiguous source may be displayed by first match, but cannot supply load evidence.
function baselineReadIndex103() {
  const entries = new Map(), suites = new Map(), runs = new Map();
  const firstSource = new Map(), sources = new Map();
  for (const entry of DB.baselineGovernance?.active || []) {
    if (!entries.has(entry.runId)) entries.set(entry.runId, entry);
  }
  const index = {entries, suites, runs, sources, firstSource};
  // A legacy offline file can have conflicting IDs. Match the original first
  // lookup for display and last lookup for load evidence, only then allocating a second map.
  function addFirst(map, key, value, evidence) {
    if (map.has(key)) index[evidence] ??= new Map(map);
    else map.set(key, value);
    index[evidence]?.set(key, value);
  }
  for (const suite of DB.suites) addFirst(suites, suite.id, suite, 'evidenceSuites');
  for (const run of DB.results) {
    if (!isBaselinePublished103(run, DB, index)) continue;
    addFirst(runs, run.id, run, 'evidenceRuns');
    if (!run.sourceKey) continue;
    if (!firstSource.has(run.sourceKey)) firstSource.set(run.sourceKey, run);
    sources.set(run.sourceKey, sources.has(run.sourceKey) ? null : run);
  }
  return index;
}

function baselineSourceRun103(h, index) {
  if (h?.__result) return index?.runs ? index.runs.get(h.__result)
    : DB.results.find(r => r.id === h.__result && isBaselinePublished103(r));
  const key = `${h?.['交付页签']}:${h?.['交付行号']}`;
  return index?.firstSource ? index.firstSource.get(key)
    : DB.results.find(r => r.sourceKey === key && isBaselinePublished103(r));
}

function baselineEntry103(r, db=DB, index) {
  return r && (index ? index.entries.get(r.id) : db.baselineGovernance?.active.find(entry => entry.runId === r.id));
}
function baselineBinding103(r, db=DB, index) {
  return r && (r.baselineBinding || db.baselineGovernance?.bindings?.[r.id]?.binding || baselineEntry103(r, db, index)?.binding);
}
function baselineType103(r,db=DB,index){if(!r)return null;const active=baselineEntry103(r,db,index);if(active)return active.kind;let s=index?index.suites.get(r.suiteId):db.suites.find(s=>s.id===r.suiteId);if(!s)return null;let c=resultCase102(s,r);if(c?.maxSequence?.purpose==='probe'||c?.maxSequence&&!maxResult106(s,c,r).publishable)return null;if(s.profile.mode==='fixed')return 'fixed';if(s.profile.mode!=='slo')return null;if(r.finalBaseline?.active)return 'final';if(baselineBinding103(r,db)||r.publicationKind==='existing')return 'existing';return null;}
function isBaselinePublished103(r, db=DB, index) {
  if (db.baselineGovernance) return !!baselineEntry103(r, db, index);
  return !!(r?.valid && r.published && !r.publicationDeleted && baselineType103(r, db, index));
}
function baselinePublicationState103(r){if(isBaselinePublished103(r))return 'PUBLISHED';if(DB.baselineGovernance&&(r.published||DB.baselineGovernance.events?.some(event=>event.runId===r.id)))return 'HISTORICAL';return 'DRAFT';}
function canPublishRun103(r,db=DB){let k=baselineType103(r,db);return !!(r?.valid&&!(db.baselineGovernance?baselineEntry103(r,db):r.published)&&!r.publicationDeleted&&(k==='fixed'||k==='existing')&&!pendingPrefixConflict(db.suites.find(s=>s.id===r.suiteId),r.identity,r.configVersion,db));}
function publishedSourceKeys9(){return new Set(DB.results.filter(r=>isBaselinePublished103(r)&&r.sourceKey).map(r=>r.sourceKey))}
// The sole active baseline-table projection. Archive and process Runs never become rows via a view switch.
function baselineTable103(index = baselineReadIndex103()) {
  return D.history.filter(h => h.__result ? index.runs.has(h.__result)
    : !DB.baselineGovernance && index.sources.has(`${h['交付页签']}:${h['交付行号']}`));
}
function visibleHistory9(_legacyScope='published',options){return baselineTable103(options?.index);}
function compareMethod9(r){if(!r.__result)return 'history';return suiteOf(r.__suite)?.profile?.mode||'unknown'}

function legacyDraftTemplate(){return {step:1,maxStep:1,suite:'Unified',selected:[],model:V41,quant:'W4A8C16',weights:'',tokenizer:'',device:'Atlas 800I A3',cards:16,pcards:8,dcards:8,version:'0.32.0.RC1',build:'',cann:'',driver:'',firmware:'',product_combination:'',deploy:'PD分离',p:1,d:1,parallel:'P:DP4 PCP4 D:DP16',context:1048576,features:'',mode:'fixed',level:'low',paths:['ASCEND_NATIVE','MA_SERVICE'],nativeUrl:'',maUrl:'',nativeCredential:'',maCredential:'',cacheMethod:'待核：数据集共享前缀与实际复用率独立验证',dMechanism:'',legacyTTFT:null,searchMin:16,searchMax:128,searchStep:16,searchRateMin:0.5,searchRateMax:5,searchRateStep:0.5,scanMinN:500,scanFactor:10,scanRepeat:1,scanConfirmRepeat:3,scanRateCap:128,scanRateSeconds:120,scanOverrides:{},searchAxis:'concurrency',rows:[],sel:[],confirmed:false,generated:[],counter:0,copyOf:null,notes:''}}
function defaultDraft(){return applyConfigDefaults(legacyDraftTemplate())}
function historicalDesignDraft(model, selected){
  const draft=legacyDraftTemplate();
  return {...draft,model,quant:model===V41?draft.quant:'',selected};
}
function historicalReplayProfile(profile){
  return profile.model===V41 && profile.device==='Atlas 800I A3' && profile.version==='0.32.0.RC1'
    && profile.quant==='W4A8C16' && profile.deploy==='PD分离';
}
let W=DB.draft&&DB.draft.suite?DB.draft:defaultDraft();let selectedSuite='',resultSelected=new Set(),importStage=null;
S.history.route='';S.summaryRoute='';S.featureRoute='';
labels.design=['测试设计工作台','新建测试套'];labels.suites=['测试设计工作台','历史测试套'];labels.results=['测试结果工作台','测试套列表'];labels.resultDetail=['测试结果工作台','测试套详情'];
const routeOpts=[['','全部路径'],['ASCEND_NATIVE','昇腾 · 已确认 / 已发布'],['MA_SERVICE','MA'],['UNKNOWN','历史入口待核 / 昇腾候选']];
function routeOf(r){if(r.__route)return r.__route;let f=histFact(r);return f&&f['Run ID']?'ASCEND_NATIVE':'UNKNOWN'}
function routeLabel(r){if(r.__route)return routeText(r.__route)+' · 已发布';return pathLabel(r)}
function suiteOf(id){return DB.suites.find(s=>s.id===id)}
function updateHistory(){
  const index = baselineReadIndex103();
  let added=DB.results.filter(r=>isBaselinePublished103(r,DB,index)&&(!r.sourceKey||DB.baselineGovernance)).map(r=>{let s=baselineFrozenSuite103(index.suites.get(r.suiteId),r),c=resultCase102(s,r,index);if(!s||!c)return null;let v=r.values;return {'表格ID':'LOCAL','交付页签':'发布测试结果','交付行号':r.id,'原始行号':r.rowIndex,'来源图片':null,'行级版本':s.profile.version,'设备':s.profile.device,'模型原名':s.profile.model,'量化格式':s.profile.quant,'测试方式':c.phase,'部署形态':s.profile.deploy,'卡数':s.profile.cards,'P卡':PdTopology.roleValue(s.profile,'pcards'),'D卡':PdTopology.roleValue(s.profile,'dcards'),'P实例':PdTopology.roleValue(s.profile,'p'),'D实例':PdTopology.roleValue(s.profile,'d'),'并行策略':s.profile.parallel,'上下文长度':s.profile.context,'名义输入Token':c.input_len,'名义输出Token':c.output_len,'匹配输出Token':c.output_len,'实测平均输入原值':v.actual_input,'实测平均输出原值':v.actual_output,'匹配比例%':c.target_cache,[PREFIX_LABEL]:resultPrefixRatio(s,r,index),'卡TTFT(s)':executionTarget(c,'ttft'),'卡TPOT(ms)':executionTarget(c,'tpot'),'场景':scene9(s.profile,c),'产品组合':s.profile.product_combination||null,'总请求数':v.total_req,'最大并发':v.max_concurrency,'请求频率':v.request_rate,'TTFT均值(ms)':v.ttft_avg,'TPOT均值(ms)':v.tpot_avg,'TTFT P90(ms)':v.ttft_p90,'TPOT P90(ms)':v.tpot_p90,'输入吞吐':v.input_tps,'输出吞吐':v.output_tps,'E2E吞吐':v.total_tps,'QPS':v.qps,'记录性质':'导入实测（用户提供）','同显式SLO Case(排理论)':null,'负载映射Case':c.case_id,'备注':r.note,'__route':s.route,'__result':r.id,'__suite':s.id};}).filter(Boolean);D.history=[...BASE_HISTORY,...added]}
// Build derived history once in lifecycle.js, after both migrations.
function saveDraft(){DB.draft=clone(W);if(PdTopology.mixed(DB.draft))PdTopology.freeze(DB.draft);return LAB_SHARED.mode?LAB_SHARED.saveDraft(DB.draft):persist()}
function field(label,key,type='text',hint='',opts=null,value=W[key]){let v=value??'';return `<div class="field"><label for="w-${key}">${esc(label)}</label>${opts?`<select id="w-${key}" data-w="${key}">${opts.map(o=>{let a=Array.isArray(o)?o:[o,o];return `<option value="${esc(a[0])}" ${String(a[0])===String(v)?'selected':''}>${esc(a[1])}</option>`}).join('')}</select>`:`<input id="w-${key}" class="finput" data-w="${key}" type="${type}" ${type==='number'?'step="any"':''} value="${esc(v)}" placeholder="${type==='number'?'待绑定':'可留空待绑定'}">`}${hint?`<small>${esc(hint)}</small>`:''}</div>`}
function section(t,body,sub=''){return `<div class="sectiontitle"><div><h3>${t}</h3>${sub?`<div class="desc">${sub}</div>`:''}</div></div>${body}`}
const b6=(t,a,cls='',extra='')=>`<button class="${cls}" data-v6="${a}" ${extra}>${t}</button>`;
function checkBox(t,a,key,on){return `<label class="inline-check"><input type="checkbox" data-v6c="${a}" data-key="${esc(key)}" ${on?'checked':''}>${esc(t)}</label>`}
function designSourceRows(){
 const active=catalogCases();
 const activeIds=new Set(active.map(c=>c['Case ID']));
 const pinned=W.suite==='Unified'&&W.rows.length?W.selected.filter(id=>!activeIds.has(id)).map(catalogCase).filter(Boolean):[];
 return W.suite==='Unified'?[...active,...pinned].sort(compareCatalogCases).map(c=>({id:c['Case ID'],phase:c['测试方式'],il:c['输入Token'],ol:c['实际输出目标'],ttft:c['TTFT上限(s)'],tpot:c['TPOT上限(ms)'],priority:c['首批优先级'],wl:c['基础负载ID'],prefix_ratio:c.prefix_ratio,workloadRevision:c.workloadRevision,retired:!activeIds.has(c['Case ID'])})):LEG.filter(c=>c.suite===W.suite).map(c=>({id:c.case_id,src:c.source_id,phase:'完整PD',il:c.input_len,ol:c.output_len,prefix_ratio:prefixRatio(c.prefix_ratio),c:c.concurrency,n:c.data_num,r:c.request_rate,ready:c.dataset_type!==null}));}
function selectedBase(){return designSourceRows().filter(c=>W.selected.includes(c.id))}
function fixedBases104(rows){let groups=new Map();for(let c of rows){let key=JSON.stringify([c.phase,c.wl,c.il,c.ol,c.prefix_ratio]);if(!groups.has(key))groups.set(key,[]);groups.get(key).push(c);}return [...groups.values()].map(a=>({...a[0],evaluationTargets:a.map(c=>({case_id:c.id,ttft:c.ttft??null,tpot:c.tpot??null}))}));}
function expandedUnified(){let selRows=selectedBase();if(W.suite!=='Unified')return selRows;if(W.mode==='fixed')return fixedBases104(selRows);let fam=new Set(selRows.map(x=>x.phase+'|'+x.wl));return designSourceRows().filter(c=>fam.has(c.phase+'|'+c.wl)&&(c.phase==='纯P'||W.level==='both'||c.tpot===(W.level==='high'?50:20)))}
function mkrow(c){
  const id=++W.counter, d=c.phase==='纯D', ratio=c.prefix_ratio;
  return {
    uid:id,case_id:c.id,source_id:c.id,workloadId:c.wl,
    ...(c.workloadRevision?{workloadRevision:c.workloadRevision}:{}),
    phase:c.phase,name:`PL_${c.id}_${String(id).padStart(3,'0')}`,
    input_len:c.il,output_len:c.ol,data_num:null,concurrency:null,request_rate:null,
    dataset_type:d?null:ratio>0?'prefix_cache':'normal',prefix_ratio:ratio,prefix_num:d?null:ratio>0?1:0,
    seed:1000+id,dp:4,repeat:3,prefix_test:d?null:ratio>0,enable_think:false,
    ref_ttft:finite(c.ttft)?c.ttft:null,ref_tpot:finite(c.tpot)?c.tpot:null,
    ttft:finite(c.ttft)?c.ttft:null,tpot:finite(c.tpot)?c.tpot:null,
    origin:'新设计候选，需确认负载与数据构造',derived:false
  };
}

function unifiedDesignRows(base) {
  const fixed = W.mode === 'fixed';
  const defaults = fixed ? pressureIndex(DB) : null;
  return base.map(c => {
    const row = mkrow(c);
    row.sloSource = {version:1,initial:{ttft:row.ttft,tpot:row.tpot},manualFields:[]};
    if (!fixed) return row; // scan.js assigns the actual sample after expansion.
    row.evaluationTargets = clone(c.evaluationTargets || []);
    Object.assign(row,pressureDefaults(c.wl, defaults));
    return pressureStamp(row,'workloadDefault',{
      workloadId:c.wl, pressureRevision:defaults.get(c.wl)?.revision || 0
    });
  });
}
function makeRows(){W.counter=0;let base=expandedUnified();if(W.suite==='Unified')W.rows=unifiedDesignRows(base);else{W.rows=[];for(let a of selectedBase()){let r=LEG.find(c=>c.case_id===a.id);for(let level of W.mode==='slo'&&W.level==='both'?['low','high']:[W.level]){let u=++W.counter;W.rows.push(pressureStamp({...clone(r),uid:u,phase:'完整PD',name:r.name+(W.mode==='slo'?'_'+level.toUpperCase():''),ref_ttft:null,ref_tpot:null,ttft:W.mode==='slo'?nval(W.legacyTTFT):null,tpot:W.mode==='slo'?(level==='high'?50:20):null,origin:'V1.6.1 原始配置；公共前缀比例',derived:false},'standard'))}}}W.sel=[];invalidateDraftConfirmation();}
function confLabel(key) {
  const labels={data_num:'请求数',concurrency:'最大并发数',request_rate:'请求速率',input_len:'输入长度',
    output_len:'输出长度',prefix_ratio:'公共前缀比例',prefix_num:'前缀数量',repeat:'重复次数',dp:'数据并行度',
    dataset_type:'数据集类型',seed:'随机种子',enable_think:'思考模式',prefix_test:'前缀测试'};
  return labels[key]?labels[key]+'（'+key+'）':key;
}
function executionTarget(row,key){
  return row.sloSource ? row[key]??null : row[key]??row['ref_'+key]??null;
}

function targetApplicable(row,key){
  return key==='ttft' ? row.phase!=='纯D' : row.phase!=='纯P';
}

function noteTargetChanges(row,changes){
  const fields=['ttft','tpot'].filter(k=>Object.hasOwn(changes,k)&&changes[k]!==row[k]);
  if(!fields.length)return;
  row.derived=true;
  if(row.sloSource)row.sloSource={...row.sloSource,manualFields:[...new Set([...row.sloSource.manualFields,...fields])]};
}

function checkExecutionTargets(rows,profile,errors){
  for(const r of rows){
    if(r.ttft!=null&&!Number.isFinite(r.ttft*1000))errors.push(r.name+'：TTFT 超出有效范围');
    if(profile.mode!=='slo'||(!r.sloSource && !profile.requireTargets))continue;
    for(const key of ['ttft','tpot']){
      if(targetApplicable(r,key)&&r[key]==null)
        errors.push(r.name+'：请填写本次 '+key.toUpperCase()+' 目标');
    }
  }
}

function formalValidation(rows,profile){
  const v=validateRows(rows,profile);
  if(profile.pendingPlan)v.errors.unshift('运行计划尚未确认，请先处理草稿中的调整');
  if(rows.some(c=>c.maxSequence?.purpose==='probe')||profile.maxSequencePurpose==='probe')
    v.errors.unshift('历史探索套仅供追溯，不能生成或改写为正式测试套');
  if(profile.suite==='Unified'||rows.some(c=>c.sloSource)){
    if(profile.mode==='slo' && profile.suite==='Unified'){
      const legacy=rows.filter(r=>!r.sloSource);
      checkExecutionTargets(legacy,{...profile,requireTargets:true},v.errors);
      if(legacy.length===rows.length&&!profile.scanRequirements)v.errors.push(...scanCoverageErrors(rows,profile));
    }
    if(v.pending.length)v.errors.push('正式生成前请补齐执行参数。'+v.pending[0]);
  }
  return v;
}

function validateRows(rows,profile=W){let errors=[],pending=[],warnings=[];const push=(a,r,t)=>a.push(`${r.case_id} / ${r.name}: ${t}`);const names=new Set();for(let r of rows){if(!r.name||!(/^[A-Za-z0-9_.-]+$/).test(r.name))push(errors,r,'运行名称仅支持字母、数字、下划线、点、短横线');else if(names.has(r.name))push(errors,r,'运行名称重复');names.add(r.name);for(let k of CONF_FIELDS.slice(1)){if(k==='prefix_ratio'&&r.phase==='纯D')continue;if(r[k]===null||r[k]===undefined||r[k]==='')push(pending,r,`请填写${confLabel(k)}`)}for(let k of ['input_len','output_len','data_num','concurrency','repeat','dp'])if(r[k]!==null&&r[k]!==undefined&&(!Number.isInteger(r[k])||r[k]<1))push(errors,r,`${k} 应为正整数`);for(let k of ['seed','prefix_num'])if(r[k]!==null&&r[k]!==undefined&&(!Number.isInteger(r[k])||r[k]<0))push(errors,r,`${k} 应为非负整数`);if(r.request_rate!==null&&(!finite(r.request_rate)||r.request_rate<0))push(errors,r,'request_rate 应为非负数');if(r.prefix_ratio!=null&&prefixRatio(r.prefix_ratio)===null)push(errors,r,'prefix_ratio 范围0~1');if(r.dataset_type!==null&&!['normal','prefix_cache'].includes(r.dataset_type))push(errors,r,'未支持的数据集类型');for(let k of ['prefix_test','enable_think'])if(r[k]!==null&&typeof r[k]!=='boolean')push(errors,r,`${k} 应为布尔值`);if(finite(r.data_num)&&finite(r.concurrency)&&r.concurrency>r.data_num)push(errors,r,'并发大于请求数');if(finite(r.prefix_num)&&finite(r.data_num)&&r.prefix_num>r.data_num)push(errors,r,'前缀组数大于请求数');if(r.prefix_ratio>0&&r.prefix_num===0)push(errors,r,'公共前缀比例大于 0 时，前缀数量至少为 1');if(r.prefix_ratio>0&&r.dataset_type==='normal')push(errors,r,'使用公共前缀时，请选择 prefix_cache 数据集');if(finite(profile.context)&&r.input_len+r.output_len>profile.context)push(errors,r,'输入+输出超过配置上下文上限');if(r.phase==='纯P'&&r.output_len!==1)push(errors,r,'纯P目标输出须为1');if(r.phase==='纯D'&&!profile.dMechanism)push(warnings,r,'请在 Step 03 选择纯 D 执行机制并核对隔离条件');if(r.phase==='纯P')push(warnings,r,'需确认独立P入口和执行路径');if(r.ttft!==null&&(!finite(r.ttft)||r.ttft<=0))push(errors,r,'卡TTFT须为正值或空');if(r.tpot!==null&&(!finite(r.tpot)||r.tpot<=0))push(errors,r,'卡TPOT须为正值或空');if(r.phase==='纯P'&&r.tpot!==null)push(errors,r,'纯P不适用TPOT');if(r.phase==='纯D'&&r.ttft!==null)push(errors,r,'纯D不适用TTFT');if(profile.mode==='fixed'&&((finite(r.ref_ttft)&&r.ttft==null)||(finite(r.ref_tpot)&&r.tpot==null)))push(errors,r,'固定负载保留已定义的SLO目标，不可清空');if(!profile.product_combination)push(warnings,r,'产品组合未配置，现场执行前需绑定；不根据卡数推断');if(!r.sloSource&&profile.mode==='slo'&&r.ttft===null&&r.tpot===null)push(errors,r,'固定SLO至少设置一项适用约束');if(!r.sloSource&&profile.mode==='slo'&&r.workloadRevision&&r.phase==='完整PD'&&r.ttft==null)push(errors,r,'该负载的TTFT待标定，固定SLO运行用例须填写TTFT');if(r.derived)push(warnings,r,'已修改标准负载字段；仅保留来源关联，不自动认定标准Case相同');}
 if(!rows.length)errors.push('至少保留1条运行用例');if(!profile.paths?.length&&!profile.route)errors.push('至少选择一条路径');if(!profile.model||!profile.device||!profile.version)errors.push('模型、设备、引擎版本必须绑定');if(profile===W||Object.hasOwn(profile,'step')){
   const issue=PdTopology.issue(profile);
   if(issue)errors.push('第 03 步 · '+issue);
 }else{
   // Old frozen exports retain their original validation contract.
   if(!Number.isInteger(profile.cards)||profile.cards<1)errors.push('卡数必须为正整数');
   if(profile.deploy==='PD分离'&&(profile.pcards+profile.dcards!==profile.cards||!Number.isInteger(profile.p)||profile.p<1||!Number.isInteger(profile.d)||profile.d<1))errors.push('PD分离：P/D卡数之和应等于总卡数，实例数为正整数');
 }
 if(profile.mode==='slo'&&rows.some(r=>!isMaxRow106(r))){if(profile.searchAxis==='concurrency'&&(!Number.isInteger(profile.searchMin)||!Number.isInteger(profile.searchMax)||profile.searchMin<1||profile.searchMax<profile.searchMin))errors.push('并发寻优上下界无效');if(profile.searchAxis==='request_rate'&&(!finite(profile.searchRateMin)||!finite(profile.searchRateMax)||profile.searchRateMin<=0||profile.searchRateMax<profile.searchRateMin))errors.push('请求速率寻优上下界无效')}
 checkExecutionTargets(rows,profile,errors);
 return {errors,pending,warnings};}
function vstatus(v){return v.errors.length?pill('存在参数错误','red'):v.pending.length?pill('可保存设计，导出 CONF 前请补充参数','amber'):pill('执行参数已填写，请核对现场条件','green')}
function issueList(v){return `<div class="state-row">${vstatus(v)} <span class="muted">错误 ${v.errors.length} · 待补充 ${v.pending.length} · 执行提醒 ${v.warnings.length}</span></div>${[ ['必须修正',v.errors],['待补充的执行参数',v.pending],['执行提醒',v.warnings]].filter(x=>x[1].length).map(([t,a])=>`<details ${t==='必须修正'?'open':''} style="margin:8px 0"><summary>${t}（${a.length}）</summary><div class="info ${t==='执行提醒'?'':'warning'}" style="margin-top:8px;max-height:160px;overflow:auto">${a.map(esc).join('<br>')}</div></details>`).join('')}`}
function profileFromDraft(){let p=PdTopology.freeze(clone(W));p.product_combination??='';for(let k of ['rows','sel','selected','step','maxStep','confirmed','generated','counter','suiteNames109','catalogSelection','catalogAncestor','catalogKeepHistory','catalogEditing','caseListState','copiedStandardVersion','pendingPlan','editedFields'])delete p[k];return p}
const steps6=['标准测试套','被测对象','环境信息','测试策略','生成与编辑用例','确认配置','生成测试套','导出CONF'];
function renderDesign(){let i=W.step;let body='';if(i===1)body=step1();if(i===2)body=step2();if(i===3)body=step3();if(i===4)body=step4();if(i===5)body=step5();if(i===6)body=step6();if(i===7)body=step7();if(i===8)body=step8();let lock=W.generated.length>0;return head('测试设计工作台','选择标准用例，配置测试策略并生成执行文件。',b6('新建测试套','new-draft')+`<button data-view="suites">历史测试套</button>`)+`<div class="design-steps">${steps6.map((s,j)=>b6(`<b>${String(j+1).padStart(2,'0')}</b>${s}`,'jump',`design-step ${i===j+1?'current':j+1<i?'done':''}`,`data-key="${j+1}" ${j+1>W.maxStep||lock&&j+1<7?'disabled':''}`)).join('')}</div>${storeWarning?note(esc(storeWarning),'warning'):''}<section class="panel">${titlePanel(`Step ${String(i).padStart(2,'0')} · ${steps6[i-1]}`,i===7?'测试套作为后续结果归集的唯一任务入口':'配置本次测试',pill(W.mode==='fixed'?'模式A · 固定负载':'模式B · 固定SLO','blue'))}<div class="wizardbody">${configDraftNotice()}${wlDraftNotice()}<div data-staged-notice>${stagedNotice()}</div>${body}</div><div class="wizardfoot"><div class="row">${b6('上一步','back','',i===1||lock&&i===7?'disabled':'')}${b6('保存草稿','save-draft')}</div><div class="row"><span class="muted">${i} / 8</span>${i===1&&W.suite==='Unified'?`<span id="source-required" class="muted" ${selectedBase().length?'hidden':''}>请选择至少一个用例</span>`:''}${i<7?b6(i===6?'确认配置并进入生成':'下一步','next','primary',i===1&&W.suite==='Unified'&&!selectedBase().length?'disabled':''):i===7?lock?b6('进入导出','next','primary'):b6('生成测试套','create-suite','primary'):b6('进入测试结果工作台','goto-results','primary')}</div></div></section>`}
function step1(){
 const unified=W.suite==='Unified',source=designSourceRows();
 const rows=unified?displayPoints(source,r=>r.wl):source;
 const chosen=new Set(W.selected);
 const cards=SUITES.map(([id,name,count,description])=>b6(
   `<b>${esc(name)} <em>${id==='Unified'?catalogCases().length:count}</em></b><small>${esc(description)}</small>`,
   'pick-suite','suitepick '+(W.suite===id?'on':''),`data-key="${id}"`
 )).join('');
 const current=rows.filter(row=>chosen.has(row.id)).length;
 const selection=`<span class="muted" id="source-count104" role="status">已选 ${current} / ${rows.length}</span>`;
 const toolbar=unified?t108Toolbar('选择用例',
   `<label class="inline-check"><input type="checkbox" data-wl-only ${wlOnlySelected?'checked':''}>仅看已选</label>`+
   b6('全选筛选结果','pick-all')+b6('取消选中','pick-none','','title="仅取消当前筛选结果中的勾选"'),selection):
   `<div class="row source-legacy-actions"><b id="source-count104">选择用例（${current}/${rows.length}）</b>
     <span class="spacer"></span>${b6('全选','pick-all')}${b6('清空','pick-none')}</div>`;
 const methods=unified?'<th data-t108-field="phase">测试方式</th><th data-t108-field="workloadId">基础负载</th><th data-t108-field="workloadTags">场景标签</th>':th('方式 / 基础负载');
 const lengths=unified?'<th data-t108-field="seq">输入 / 输出<small>Token</small></th>':th('输入 / 输出','Token');
 return `<div class="suitecards">${cards}</div>${unified?'':note('来源：'+LEG_SRC+'。来源配置 '+LEG.length+' 条。')}
   ${toolbar}<div class="tablewrap short" data-scroll-key="standard-source">
     <table ${unified?'data-t108-compact class="case-pick-table"':''} aria-label="选择用例"><thead><tr>
       ${th('选择')}${th('标准用例')}${methods}${lengths}
       ${th(PREFIX_LABEL).replace('<th ','<th data-t108-field="designPrefix" ')}
       ${unified?'<th data-t108-field="ttft">TTFT(s)</th><th data-t108-field="tpot">TPOT(ms)</th>':th('N / C / R')}
     </tr></thead><tbody>${rows.map(row=>sourceCaseRow(row,chosen.has(row.id),unified)).join('')}</tbody></table>
   </div>`;
}
function sourceCaseRow(row,checked,unified){
 const {id,src,phase,wl,retired,il,ol,ttft,tpot,n,c,r}=row;
 const load=unified?catalogWorkloadForCase(id):null;
 const method=unified?`<td>${esc(phase)}</td><td ${t108CellValue(wl)}>
   <b>${esc(wl)}</b>${retired?' · 历史':''}${load?.['名称']?`<div class="muted wl-name" title="${esc(load['名称'])}">${esc(load['名称'])}</div>`:''}
   </td><td class="wl-tag-cell" ${t108CellValue(workloadTags(wl))}>${wlChips(wl)}</td>`:`<td>${esc(phase)}</td>`;
 let targetCells, legacyFilterValue='';
 if(unified){
   const missingTtft=wl==='W07'&&phase!=='纯D'?'待标定':'—';
   const ttftText=ttft??missingTtft;
   const tpotText=tpot??'—';
   targetCells=`<td ${t108CellValue(ttft??null)}>${esc(ttftText)}</td><td ${t108CellValue(tpot??null)}>${esc(tpotText)}</td>`;
   if(Object.hasOwn(t108Rules(T108_UNIFIED_SOURCE_ID),T108_SOURCE_TARGET_PAIR)){
     // Saved combination filters use the old column's rounded labels.
     const pairedTtft=ttft==null?missingTtft:fmt(ttft);
     const pair={[T108_SOURCE_TARGET_PAIR]:pairedTtft+' / '+fmt(tpot)};
     legacyFilterValue=` data-t108-record="${esc(JSON.stringify(pair))}"`;
   }
 }else{
   targetCells=`<td>${fmt(n)} / ${fmt(c)} / ${fmt(r)}</td>`;
 }
 return `<tr ${unified?wlSourceRow(row):''}${legacyFilterValue}><td><label class="inline-check">
     <input type="checkbox" data-v6c="source" data-key="${esc(id)}" aria-label="选择 ${esc(id)}" ${checked?'checked':''}></label></td>
   <td><b>${esc(id)}</b>${src?`<span class="muted">${esc(src)}</span>`:''}</td>${method}
   <td class="source-length">${wl==='W07'?'动态最长':fmt(il,0)} / ${fmt(ol,0)}</td>
   <td>${showPrefixRatio(row.prefix_ratio,phase)}</td>${targetCells}</tr>`;
}
function step2(){return section('模型信息',`<div class="formgrid">${configDraftField('model')}${configDraftField('quant','请选择数据格式')}${field('模型权重 / revision','weights','text','权重版本或哈希（选填）')}${field('Tokenizer / revision','tokenizer','text','用于输入长度、模板一致性验证')}</div>`)+section('设备与资源',`<div class="formgrid">${configDraftField('device')}${field('总卡数','cards','number')}</div>`)+note('请核对所选模型、设备和量化是否符合本次实际环境。','warning')}
function step3(){
 return `<div class="formgrid">${configDraftField('version')}${configDraftField('product_combination','按实际物理组合填写')}${configDraftField('deploy')}
  ${pdFields(W)}
  ${field('并行策略','parallel','text',PdTopology.mixed(W)&&W.parallel?'请核对沿用的并行策略是否适用于混部':'按实际部署填写并行策略')}${field('最大上下文Token','context','number')}
  ${field('镜像 / build标识','build')}${configDraftField('cann')}${configDraftField('driver')}${configDraftField('firmware')}
  ${field('特性开关 / 调度配置','features','text','填写实际启用的特性和参数')}${field('配置备注','notes')}</div>
  ${note('可先保存设计，执行前请核对实际环境。')}`;
}
function step4(){return `<div class="choicegrid">${b6('<b>模式A · 固定负载</b><strong class="mode-question9">相同业务压力下，谁的表现更好？</strong><small>按指定请求数、并发数、请求速率直接测试，不自动调整负载。保留适用的时延目标，测试后评价是否达标。</small>','choose-mode','choice '+(W.mode==='fixed'?'on':''),'data-key="fixed"')}${b6('<b>模式B · 固定SLO</b><strong class="mode-question9">相同体验要求下，谁的容量更大？</strong><small>按适用TTFT/TPOT约束寻优；纯P仅TTFT，纯D仅TPOT，完整PD默认双SLO。</small>','choose-mode','choice '+(W.mode==='slo'?'on':''),'data-key="slo"')}</div>${W.mode==='slo'?section('性能策略',`<div class="row" style="margin-bottom:15px">${[['low','低时延 · 20ms'],['high','高吞吐 · 50ms'],['both','两种策略']].map(([k,t])=>b6(t,'choose-level',W.level===k?'primary':'',`data-key="${k}"`)).join('')}</div><div class="formgrid">${field('寻优变量','searchAxis','text','每次只改变一种负载变量',[['concurrency','最大并发C'],['request_rate','请求速率R']])}${W.suite!=='Unified'?field('卡TTFT(s) · 扩展套可选','legacyTTFT','number','留空为历史单TPOT寻优'):''}</div>${typeof scanDesignPanel==='function'?scanDesignPanel():''}`):note('固定负载场景统一显示为“固定负载”。按指定 N/C/R 测试，不自动调整；标准TTFT、TPOT目标继续用于结果评价。原套未定义目标则保持空值。统一基准中，同一负载和阶段可用一次测试评价多个适用目标；不同N/C/R可复制后独立配置。')} ${section('测试路径',`<div class="choicegrid"><div class="checkline">${checkBox('昇腾原生 vLLM-Ascend','path','ASCEND_NATIVE',W.paths.includes('ASCEND_NATIVE'))}</div><div class="checkline">${checkBox('HCS ModelArts（MA）','path','MA_SERVICE',W.paths.includes('MA_SERVICE'))}</div></div>`)}${draftCaseSummary()} `}
function cellInput(r,k,type='number',wide=false){
  const target=['ttft','tpot'].includes(k);
  const attrs=target && r[k]==null ? (W.mode==='slo'?' placeholder="待填写"':' placeholder="未标定"') : '';
  const lock=r.maxSequence&&['input_len','output_len'].includes(k)?' readonly title="由环境容量和阶段计算，请在 Step 03 调整容量并重新生成"':'';
  let v=r[k]??'';let cls=(wide?'wide ':'')+(v===''&&!(['ttft','tpot'].includes(k)&&W.mode==='fixed')?'missing':'');if(k==='dataset_type'||k==='prefix_test'||k==='enable_think'){let opts=k==='dataset_type'?['','normal','prefix_cache']:['','true','false'];return `<select class="${cls}" data-edit="${k}" data-id="${r.uid}" aria-label="${esc(r.case_id+' '+k)}">${opts.map(x=>`<option value="${x}" ${String(v)===x?'selected':''}>${x||'待绑定'}</option>`).join('')}</select>`}return `<input type="${type}"${attrs}${lock} ${type==='number'?'step="any"':''} class="${cls}" data-edit="${k}" data-id="${r.uid}" value="${esc(v)}" aria-label="${esc(r.case_id+' '+k)}">`}
function targetCell(r,key){
  if(!targetApplicable(r,key))return '<td>不适用</td>';
  const ref=r['ref_'+key],unit=key==='ttft'?' s':' ms';
  const label=finite(ref)?'参考 '+ref+unit:'参考未标定';
  return `<td>${cellInput(r,key)}<div class="muted" title="${esc(targetSourceText(r))}">${esc(label)}</div></td>`;
}
function designStatus(v){
  const first=v.errors[0];
  const issues=first?.includes('覆盖 ')?v.errors.filter(e=>e.includes('覆盖 ')).slice(0,2):v.errors.slice(0,1);
  return vstatus(v)+(issues.length?note(issues.map(esc).join('<br>'),'warning'):'');
}
function step5(){const v=validateRows(W.rows);return `<div class="row" style="margin-bottom:12px"><b>${W.rows.length} 条运行用例</b>${pill('已选 '+W.sel.length)}<span class="spacer"></span>${b6('全选','row-all')}${b6('清空选择','row-none')}${b6('复制选中','row-copy','',W.sel.length?'':'disabled')}${b6('删除选中','row-delete','',W.sel.length?'':'disabled')}${b6('重新生成','regen')}${draftConf.controls()}${b6('批量设置参数','bulk','',W.sel.length?'':'disabled')}${b6('CONF 执行参数（6项）','conf109','primary',W.sel.length?'':'disabled')}</div><div class="conf109-hint"><b>执行参数：</b>dataset_type / seed / dp / repeat / prefix_test / enable_think。选中单条或多条后集中编辑；未勾选的字段保持原值。<span>逐行也可在下方表格直接修改。</span></div>${note('编辑的是运行用例；复制生成独立运行名称。修改输入、输出、缓存构造或SLO时生成自定义用例，保留与标准用例的关联。黄色字段待补充。')}<div data-live-validation>${designStatus(v)}</div><div class="editwrap"  data-scroll-key="run-editor" style="margin-top:10px"><table><thead><tr>${th('选')}${th('来源Case')}${th('运行名称')}${th('方式')}${th('场景')}${th('输入')}${th('输出')}${th('实际 TTFT (s)')}${th('实际 TPOT (ms)')}${th('请求数 N')}${th('并发 C')}${th('速率 R')}${th(PREFIX_LABEL)}${th('前缀数 G')}${th('数据集')}${th('Seed')}${th('预热倍数 dp')}${th('重复次数')}${th('prefix_test')}${th('enable_think')}${th('参数来源')}</tr></thead><tbody>${W.rows.map(r=>`<tr><td>${checkBox('','exec',String(r.uid),W.sel.includes(r.uid))}</td><td><b>${esc(r.case_id)}</b>${r.evaluationTargets?.length>1?`<span class="muted" title="同一固定负载关联多个参考评价目标">${esc(r.evaluationTargets.map(x=>x.case_id).join(' / '))}</span>`:''}${r.derived?'<span class="muted">派生</span>':''}</td><td>${cellInput(r,'name','text',true)}</td><td>${esc(r.phase)}</td><td data-scenario>${esc(scene9(W,r))}</td><td>${cellInput(r,'input_len')}</td><td>${cellInput(r,'output_len')}</td>${targetCell(r,'ttft')}${targetCell(r,'tpot')}${['data_num','concurrency','request_rate'].map(k=>`<td>${cellInput(r,k)}${k==='request_rate'?`<div data-pressure-label>${pressureLabel(r)}</div>`:''}</td>`).join('')}${['prefix_ratio','prefix_num','dataset_type','seed','dp','repeat','prefix_test','enable_think'].map(k=>`<td>${k==='prefix_ratio'&&r.phase==='纯D'?'不适用':cellInput(r,k)}</td>`).join('')}<td class="wrap" data-row-origin>${esc(r.origin)}</td></tr>`).join('')||'<tr><td colspan="21" class="empty">暂无用例，请重新生成</td></tr>'}</tbody></table></div><div class="footerrow">水平滚动查看14列执行字段及适用SLO目标。dp 为既有脚本的前缀预热倍数，不等同于引擎DP；repeat 为实际导出行的重复次数（摸高初始值来自探索次数）。</div><div data-edit-issues>${issueList(v)}</div>`}
function targetSourceText(r){
  if(!r.sloSource)return '原配置';
  const manual=r.sloSource.manualFields.map(k=>k.toUpperCase()).join(' / ');
  const base=r.defaultRevision!=null?'默认值修订 '+r.defaultRevision:'标准评价点';
  return manual?base+' · 手调 '+manual:base;
}
function step6(){let v=validateRows(W.rows);return `<div class="cards">${metric('运行用例',W.rows.length,'标准关联保留')}${metric('测试路径',W.paths.length,'分别生成实际测试套')}${metric('参数错误',v.errors.length,'请修正后再生成')}${metric('待补充参数',v.pending.length,'待补充时仅保存设计')}</div>${kv([['标准测试套',W.suite],['模型 / 量化',W.model+' / '+W.quant],['设备 / 卡数',W.device+' / '+W.cards],['引擎版本',W.version],['产品组合',W.product_combination||'未配置'],['部署形态',configDeploySummary()],['CANN版本',W.cann],['驱动版本',W.driver],['固件版本',W.firmware],['测试方案',W.mode==='fixed'?'固定负载':'固定SLO · '+W.level],['测试路径',W.paths.map(routeText).join(' / ')],['重复次数', '每用例按实际repeat字段']])}${section('本次执行配置',`<div class="tablewrap short"><table><thead><tr>${th('来源 Case')}${th('运行名称')}${th('输入 / 输出 (Token)')}${th('N / C / R')}${th('压力来源')}${th('实际 TTFT (s) / TPOT (ms)')}${th('目标来源')}${th(PREFIX_LABEL)}</tr></thead><tbody>${W.rows.map(r=>`<tr><td>${esc(r.case_id)}</td><td>${esc(r.name)}</td><td>${fmt(r.input_len,0)} / ${fmt(r.output_len,0)}</td><td>${esc(pressureText(r))}</td><td>${pressureLabel(r)}</td><td>${esc(sloPair8(r))}</td><td>${esc(targetSourceText(r))}</td><td>${showPrefixRatio(prefixRatio(r.prefix_ratio),r.phase)}</td></tr>`).join('')}</tbody></table></div>`)}${issueList(v)}${note('确认仅冻结设计参数；服务入口、真实引擎build、缓存、上下文开销及执行授权仍需现场校验。','warning')}`}
function autoName(route){
  const component = (value,fallback) => Array.from(String(value ?? '').replace(/[^\p{L}\p{N}_.-]/gu,'')).slice(0,24).join('') || fallback;
  const model = W.model===V41 ? 'DSV4.1F' : W.model===V4 ? 'DSV4F' : component(W.model,'MODEL');
  const device = component(String(W.device ?? '').replace('Atlas ','').replace('800I ',''),'DEVICE');
  const version = ({'0.32.0.RC1':'032RC1','0.30.0rc1':'030RC1','0.30.0':'030','0.23.0':'023'})[W.version]
    || component(W.version,'VERSION');
  const mode = W.mode==='fixed' ? '固定负载' : W.level==='low' ? '低时延' : W.level==='high' ? '高吞吐' : '双SLO档';
  const deploy = PdTopology.split(W)&&PdTopology.positive(W.p)&&PdTopology.positive(W.d)
    ? W.p+'P'+W.d+'D' : PdTopology.mixed(W) ? 'PDMIX' : '待绑定部署';
  const base = [model,device,version,deploy,mode,routeText(route)].join('_');
  let k=1;
  while(DB.suites.some(s=>s.name===base+'_'+String(k).padStart(3,'0'))) k++;
  return base+'_'+String(k).padStart(3,'0');
}
function suiteName109(route){return W.suiteNames109&&Object.prototype.hasOwnProperty.call(W.suiteNames109,route)?W.suiteNames109[route]:autoName(route)}
function suiteNameErrors109(){let names=W.paths.map(p=>String(suiteName109(p)??'').trim()),errors=[];if(!names.length)errors.push('至少选择一条路径');for(let i=0;i<names.length;i++){let n=names[i],p=routeText(W.paths[i]);if(!n||n.length>120||/[\x00-\x1f\x7f]/.test(n))errors.push(p+'：测试套名称必填，最多120字符，不允许控制字符');else if(DB.suites.some(s=>s.name===n))errors.push(p+'：测试套名称已存在');}if(new Set(names).size!==names.length)errors.push('双路径测试套名称不得相同');return errors}
function step7(){let v=validateRows(W.rows);return `${note('确认后按路径分别生成测试套，双路径自动配对。生成后可追加结果，有导入历史的测试套需复制后修改配置。')}${vstatus(v)}<div class="split" style="margin-top:12px">${W.paths.map(p=>{let s=DB.suites.find(x=>W.generated.includes(x.id)&&x.route===p);return `<section class="panel"><div class="panelbody"><div class="row"><b>${routeText(p)}测试套</b>${s?pill('已生成','green'):pill('待生成')}</div><div style="font-size:15px;font-weight:650;margin:12px 0;overflow-wrap:anywhere">${s?esc(s.name):`<div class="field"><label for="suite109-${p}">测试套名称</label><div class="row"><input class="finput suite109-name" id="suite109-${p}" data-suite109-name="${p}" maxlength="120" value="${esc(suiteName109(p))}" placeholder="请输入名称">${b6('恢复自动命名','suite109-auto','',`data-key="${p}"`)}</div></div>`}</div>${kv([['测试套ID',s?.id??'生成时分配'],['配置版本',s?'V'+s.version:'V1.0'],['运行用例数',s?s.rows.length:W.rows.length],['对比组',s?.group??'生成时分配'],['来源标准测试套',W.suite],['产品组合',W.product_combination||'未配置']])}</div></section>`}).join('')}</div>`}
function suiteProfile(s){return {...s.profile,route:s.route,paths:[s.route]}}
function confFor(s){return '# 格式：'+CONF_FIELDS.join(',')+'\n'+s.rows.map(r=>CONF_FIELDS.map(k=>r[k]===null||r[k]===undefined?'':typeof r[k]==='boolean'?String(r[k]):String(r[k])).join(',')).join('\n')+'\n'}
function policyFor(s) {
  const enabled = s.profile.mode === 'slo';
  const legacy = s.profile.prefixContract !== PREFIX_CONTRACT;
  return {
    suite_id:s.id, config_version:s.version, mode:s.profile.mode,
    search:{enabled,axis:enabled?s.profile.searchAxis:null,min:enabled?(s.profile.searchAxis==='concurrency'?s.profile.searchMin:s.profile.searchRateMin):null,max:enabled?(s.profile.searchAxis==='concurrency'?s.profile.searchMax:s.profile.searchRateMax):null},
    formal_policy:{
      statistic:'request_p90',success_rate_min:0.99,joint_slo_rate_min:0.90,
      ...(legacy ? {cache_tolerance:{zero_max:0.01,hit90:[0.88,0.92]}} : {}),
      baseline_gate:legacy?'需校验实际缓存、阶段隔离、重复测试、稳态及环境证据':'需校验冻结负载、阶段隔离、重复测试、稳态及环境证据',
    },
    cases:s.rows.map(r => {
      const tt=executionTarget(r,'ttft')??null,tp=executionTarget(r,'tpot')??null;
      return {
        name:r.name,source_case_id:r.case_id,phase:r.phase,scene:scene9(s.profile,r),
        ttft_limit_ms:enabled&&finite(tt)?tt*1000:null,tpot_limit_ms:enabled?tp:null,
        evaluation_ttft_ms:finite(tt)?tt*1000:null,evaluation_tpot_ms:tp,
        ...(r.sloSource?{target_source:r.sloSource,default_revision:r.defaultRevision??null}:{}),
        reference_ttft_s:r.ref_ttft,reference_tpot_ms:r.ref_tpot,
        ...(r.evaluationTargets?{reference_evaluation_targets:r.evaluationTargets}:{}),
        prefix_ratio:frozenPrefixRatio(s,r),
        ...(legacy ? {target_cache_pct:r.target_cache,target_definition:r.phase==='纯D'?'KV就绪目标':'目标跨请求复用率'} : {}),
        derived:r.derived,
      };
    }),
    status:'DESIGN_ONLY_NOT_EXECUTED',
  };
}
function profileExport(s){let p=PdTopology.freeze({...s.profile});return {suite_id:s.id,config_version:s.version,config_fingerprint:configFingerprint105(s),route:s.route,compare_group_id:s.group,engine_version:p.version,model_name:p.model,quantization:p.quant,device:p.device,product_combination:p.product_combination||null,card_count:p.cards,p_cards:p.pcards,d_cards:p.dcards,p_instances:p.p,d_instances:p.d,deploy:p.deploy,parallel:p.parallel,max_context_tokens:p.context,model_weights:p.weights,tokenizer:p.tokenizer,engine_build:p.build,cann:p.cann,driver:p.driver,firmware:p.firmware,features:p.features,infer_url:s.route==='ASCEND_NATIVE'?p.nativeUrl:p.maUrl,credential_env_ref:s.route==='ASCEND_NATIVE'?p.nativeCredential:p.maCredential,cache_method:p.cacheMethod,decode_mechanism:p.dMechanism,notes:p.notes,status:'NOT_VERIFIED'}}
function mappingFor(s){const fp=configFingerprint105(s);return s.rows.map(r=>({test_suite_id:s.id,config_version:s.version,...(r.sloSource?{config_fingerprint:fp,ttft_s:r.ttft,tpot_ms:r.tpot}:{}),compare_group_id:s.group,execution_case_id:r.ecid,runtime_name:r.name,case_id:r.case_id,source_id:r.source_id,scene:scene9(s.profile,r),prefix_ratio:frozenPrefixRatio(s,r),derived:r.derived,...(r.evaluationTargets?{evaluation_case_ids:r.evaluationTargets.map(x=>x.case_id).join('|')}: {})}))}
function fileSafe(s){return s.replace(/[^A-Za-z0-9_\-.\u4e00-\u9fa5]/g,'_')}
function exportButtons(s){let v=validateRows(s.rows,suiteProfile(s));let ok=!v.errors.length&&!v.pending.length;return `<div class="row">${b6('导出 CONF','export-conf','primary',`data-key="${s.id}" ${ok?'':'disabled'}`)}${b6('完整配置包 ZIP','export-package','',`data-key="${s.id}" ${ok?'':'disabled'}`)}${b6('导出测试配置（JSON）','export-suite','',`data-key="${s.id}"`)}</div>${!ok?'<div class="helper">部分执行参数未填写或有误，仅可导出测试配置导出。</div>':''}`}
function step8(){let ss=W.generated.map(suiteOf).filter(Boolean);return note('<b>导出范围：</b>14列CONF按已核对字段顺序生成；配套Profile、SLO策略及Case映射单独导出。请在实际测试环境执行，完成后回填结果。','warning')+ss.map(s=>`<section class="panel">${titlePanel(esc(s.name),s.id+' · '+routeText(s.route)+' · '+s.rows.length+'条用例',pill(s.exported?'已导出':'已生成','blue'))}<div class="panelbody">${exportButtons(s)}<details style="margin-top:10px"><summary>查看CONF预览</summary><pre class="codepreview">${esc(confFor(s).split('\n').slice(0,8).join('\n'))}</pre></details></div></section>`).join('')}
// Deterministic ZIP (stored entries) for offline export, no network dependencies.
const utf8=new TextEncoder();const crcTable=Array.from({length:256},(_,n)=>{for(let k=0;k<8;k++)n=n&1?0xedb88320^(n>>>1):n>>>1;return n>>>0});
function crc32(b){let c=0xffffffff;for(let x of b)c=crcTable[(c^x)&255]^(c>>>8);return (c^0xffffffff)>>>0}
function joinBytes(a){let out=new Uint8Array(a.reduce((n,x)=>n+x.length,0)),p=0;for(let x of a){out.set(x,p);p+=x.length}return out}
function zipFiles(entries){let chunks=[],central=[],offset=0;for(let [name,content] of Object.entries(entries)){let nm=utf8.encode(name),data=typeof content==='string'?utf8.encode(content):content,crc=crc32(data),a=new Uint8Array(30),v=new DataView(a.buffer);v.setUint32(0,0x04034b50,true);v.setUint16(4,20,true);v.setUint16(6,0x800,true);v.setUint32(14,crc,true);v.setUint32(18,data.length,true);v.setUint32(22,data.length,true);v.setUint16(26,nm.length,true);let c=new Uint8Array(46),w=new DataView(c.buffer);w.setUint32(0,0x02014b50,true);w.setUint16(4,20,true);w.setUint16(6,20,true);w.setUint16(8,0x800,true);w.setUint32(16,crc,true);w.setUint32(20,data.length,true);w.setUint32(24,data.length,true);w.setUint16(28,nm.length,true);w.setUint32(42,offset,true);chunks.push(a,nm,data);central.push(c,nm);offset+=a.length+nm.length+data.length}let cd=joinBytes(central),end=new Uint8Array(22),e=new DataView(end.buffer),n=Object.keys(entries).length;e.setUint32(0,0x06054b50,true);e.setUint16(8,n,true);e.setUint16(10,n,true);e.setUint32(12,cd.length,true);e.setUint32(16,offset,true);return joinBytes([...chunks,cd,end])}
function exportSuite(s,type){if(!s)return;let v=validateRows(s.rows,suiteProfile(s));if(type!=='snapshot'&&(v.errors.length||v.pending.length)){toast('CONF字段不完整，不能导出');return}let base=fileSafe(s.name)+'_'+s.id+revisionSuffix105(s);if(type==='snapshot'){download(base+'.json',JSON.stringify(s,null,2),'application/json');return}if(type==='conf')download(base+'.conf',confFor(s),'text/plain;charset=utf-8');else{let manifest={suite_id:s.id,version:s.version,config_fingerprint:configFingerprint105(s),config_status:'DESIGN_ONLY_NOT_EXECUTED',conf_fields:CONF_FIELDS,case_count:s.rows.length,files:['tests.conf','run_profile.json','slo_policy.json','case_mapping.csv','suite_snapshot.json','README.txt']};let pkg={'tests.conf':confFor(s),'run_profile.json':JSON.stringify(profileExport(s),null,2),'slo_policy.json':JSON.stringify(policyFor(s),null,2),'case_mapping.csv':csv(mappingFor(s)),'suite_snapshot.json':JSON.stringify(s,null,2),'export_manifest.json':JSON.stringify(manifest,null,2),'README.txt':'Performance LAB 测试配置包。保持既有14列CONF格式；环境与SLO使用独立文件。CONF生成不代表现场可执行。固定SLO预生成档位，使用现网工具逐档执行；本平台不自动调用。纯P/纯D机制、URL、鉴权、上下文、缓存及执行授权必须现场确认。\n'};download(base+'.zip',zipFiles(pkg),'application/zip')}if(!LAB_SHARED.named){s.exported=true;s.exportedAt=isoNow();persist()}render()}
function newDraft(){replaceDraft(defaultDraft(),'新建测试套')}
function invalidateDraftConfirmation(lastStep=6){
  W.confirmed=false;
  W.generated=[];
  W.maxStep=Math.min(W.maxStep,lastStep);
}

function draftListState(){
  if(W.rows.length){
    const legacyCopy=!W.caseListState&&W.copyOf&&!W.rows.some(row=>row.inheritGroup);
    return W.caseListState==='inherited'||legacyCopy?'inherited':'ready';
  }
  return W.caseListState==='cleared'||(!W.caseListState&&W.copyOf)?'cleared':'pending';
}

function draftCaseSummary(){
  const state=draftListState();
  let count=W.rows.length;
  if(state==='pending'||W.pendingPlan)count=W.mode==='slo'?scanCount():W.suite==='Unified'?plannedCount106():W.selected.length;
  const paths=W.paths.length;
  const status={inherited:'已继承用例',ready:'已有运行用例',cleared:'当前用例已清空',pending:'待生成用例'}[state];
  const total=typeof count==='number'?count*paths:'待校验';
  const chosen=W.rows.length&&!W.pendingPlan?W.rows:expandedUnified();
  const phases=[...new Set(chosen.map(r=>r.phase))].filter(Boolean);
  const inputs=[...new Set(chosen.map(r=>r.input_len ?? (r.wl==='W07' && typeof previewMaximum==='function' ? previewMaximum() : r.il)).filter(x=>x!=null))];
  const lengths=inputs.map(v=>finite(v)?fmt(v,0)+' Token':v);
  const preview=section('生成预览',kv([['测试阶段 · Step 01',phases.join('、')||'请先选择标准用例'],
    ['输入长度',lengths.slice(0,4).join('、')+(lengths.length>4?' 等':'')||'待核对'],
    ['测试路径',W.paths.map(routeText).join(' / ')||'请选择路径']]));
  return preview+note('<b>'+(W.pendingPlan?'新计划预估':status)+'</b> · 每路径 <b>'+count+'</b> 条 · 已选 <b>'+paths+'</b> 条路径 · 预计共 <b>'+total+'</b> 条'
    +(state==='cleared'?'。如需重建，选择「重新生成」。':'。'))
    +(state!=='pending'?'<div class="row">'+b6(W.pendingPlan||firstDraftMaxPlanIssue106()?'预览更新':'重新生成','regen')+'</div>':'');
}

function selectDraftCases(ids){
  if(ids.length===W.selected.length&&ids.every(id=>W.selected.includes(id)))return true;
  const changes={selected:ids};
  if(W.maxSequenceKVConfirmed && !ids.some(id=>['D09','D10'].includes(id)))changes.maxSequenceKVConfirmed='';
  if(!stagePlan(changes))return false;
  saveDraft();
  const status=document.querySelector('[data-staged-notice]');
  if(status)status.innerHTML=stagedNotice();
  return true;
}

function setDraftRows(rows){
  W.rows=rows;
  W.caseListState=rows.length?(W.caseListState==='inherited'?'inherited':'ready'):'cleared';
  invalidateDraftConfirmation();
  return saveDraft();
}

function generateDraftRows(){
  if(wlInvalidCases(W,true).length){toast('请先移除停用或失效的评价点再生成');return false;}
  if(maxPurpose106(W)==='probe'){toast('历史探索套仅供追溯，请另建测试套');return false;}
  if(!W.paths.length){toast('至少选择一条测试路径');return false;}
  if(!selectedBase().length){toast('请先选定标准用例');return false;}
  const previous=clone(W);
  try { makeRows(); }
  catch(error) { W=previous; toast(error.message); return false; }
  if(!W.rows.length){
    W=previous;
    return false;
  }
  W.caseListState='ready';
  delete W.editedFields;
  delete W.copiedStandardVersion;
  saveDraft();
  return true;
}

function stepMove(n){
  if(n>1&&wlInvalidCases().length){toast('请先核对失效的负载');return;}
  if(n>3&&n>W.step&&!W.generated.length){
    const issue=PdTopology.issue(W);
    if(issue){toast(issue);return;}
  }
  if(n>4&&W.pendingPlan){toast('请在 Step 04 预览更新或撤销本次调整');return;}
  if(W.generated.length&&n<7)return;
  W.step=n;
  W.maxStep=Math.max(W.maxStep,n);
  saveDraft();
  render();
  window.scrollTo(0,0);
}

function nextStep(){
  if(wlInvalidCases().length){toast('请先核对失效的负载');return;}
  const step=W.step;
  if((step===2||step===3)&&!configReady(step)||[5,6].includes(step)&&!configReady())return;
  if(step===1&&!selectedBase().length){toast('请从当前标准用例库选择至少一个用例');return;}
  if(step===2&&(!W.model||!W.device||!W.quant||!PdTopology.positive(W.cards))){
    toast('请检查模型、量化和卡数');return;
  }
  if(step===3&&(!W.version||!W.context||W.context<=0)){toast('请绑定版本和正数上下文容量');return;}
  if(step===4){
    if(maxPurpose106(W)==='probe'){toast('历史探索配置仅供追溯，请另建测试套');return;}
    if(!W.paths.length){toast('至少选择一条测试路径');return;}
    if(W.pendingPlan){previewDraftUpdate(true);return;}
    if(W.rows.length){
      const issue=firstDraftMaxPlanIssue106() || (longestDecodeSelected() && (W.dMechanism!=='D-REAL-KV'||W.maxSequenceKVConfirmed!=='confirmed') ? '请在 Step 03 重新确认真实 KV 已就绪及隔离' : '');
      if(issue){toast(issue);return;}
    }else{
      if(draftListState()==='cleared'){toast('当前用例已清空，请确认重新生成或从原测试套重新复制');return;}
      if(!generateDraftRows())return;
    }
  }
  if(step===5||step===6){
    if(!W.paths.length){toast('至少选择一条测试路径');return;}
    if(!W.rows.length){toast('至少保留一条运行用例，或确认重新生成');return;}
    const validation=formalValidation(W.rows,W);
    if(validation.errors.length){toast(validation.errors[0]);render();return;}
    if(step===6)W.confirmed=true;
  }
  if(step===7&&!W.generated.length){toast('请先生成测试套');return;}
  stepMove(Math.min(8,step+1));
}
function createSuites(){if(wlInvalidCases().length){toast('请先核对失效的负载');return;}if(!configReady())return;let v=formalValidation(W.rows,W);if(v.errors.length){toast(v.errors[0]);return;}if(v.errors.length||!W.rows.length||!W.paths.length||!W.confirmed||W.generated.length){toast('配置未确认、无可用用例或路径、存在错误或已生成');return}let errors=suiteNameErrors109();if(errors.length){toast(errors.join('；'));return}let made=[];try{lcTransaction(()=>{let group=uniqueId('CG'),p=profileFromDraft();if(!W.rows.some(r=>r.inheritGroup))p.prefixContract=PREFIX_CONTRACT;for(let path of W.paths){let id=uniqueId('TS'),name=String(suiteName109(path)).trim(),s={id,name,version:'1.0',group,route:path,standard:W.suite,standardVersion:(W.caseListState==='inherited'&&W.copiedStandardVersion)||(W.suite==='Unified'?(W.rows.some(isMaxRow106)?'V0.5':'V0.4'):'V1.6.1'),profile:clone(p),created:isoNow(),exported:false,copyOf:W.copyOf,rows:W.rows.map((r,i)=>({...preparePrefixRun(r,p),scene:scene9(p,r),ecid:id+'-EC-'+String(i+1).padStart(3,'0'),searchGroup:r.scanKey?(r.inheritGroup||id+'-SG-'+r.scanKey):undefined})),validation:clone(v)};freezeConfigBinding(s);DB.suites.push(s);made.push(id)}W.generated=made;DB.draft=clone(W);});toast('已生成 '+made.length+' 个实际测试套');render()}catch(e){toast('生成失败：'+e.message);render()}}
function detachDraftRun(row,uid){
  const copy=clone(row);
  for(const key of ['ecid','inheritGroup','inheritSignature','searchGroup'])delete copy[key];
  if(copy.scanKey||copy.scanAxis||copy.scanKind||copy.scanRound){
    copy.scanRound=1;
    copy.scanKind='explore';
  }
  copy.uid=uid;
  return copy;
}

function duplicateSuite(s){
  if(s.rows.some(r=>r.maxSequence?.purpose==='probe')){
    toast('历史探索套仅供追溯，请新建最长序列性能测试');return;
  }
  const draft=draftFromFrozen(s);
  const rows=s.rows.map((row,i)=>{
    const copy=detachDraftRun(preparePrefixRun(row,{prefixContract:PREFIX_CONTRACT}),i+1);
    copy.prefix_ratio=row.phase==='纯D'?(row.prefix_ratio??null):frozenPrefixRatio(s,row);
    const prior = row.pressureSource;
    const basis = prior?.kind === 'copy' ? prior.basis : prior;
    return pressureStamp(copy,'copy',{suiteId:s.id,version:s.version,runName:row.name,
      ...(basis ? {basis:clone(basis)} : {})});
  });
  Object.assign(draft,{
    step:5,maxStep:5,suite:s.standard,selected:editSourceIds105(s),rows,counter:rows.length,
    paths:[s.route],sel:[],generated:[],confirmed:false,copyOf:s.id,
    caseListState:rows.length?'inherited':'cleared',copiedStandardVersion:s.standardVersion,
  });
  if(rows.some(r=>r.maxSequence?.paths?.length===2))draft.maxSequenceScope='both';
  replaceDraft(draft,'复制为新套');
}
const CONF109_FIELDS=[['dataset_type','数据集类型','normal / prefix_cache；历史缺失不猜测'],['seed','随机种子','非负整数；同组默认共享种子'],['dp','前缀预热倍数','正整数；不是引擎数据并行DP'],['repeat','重复次数','正整数；逐行CONF值为准'],['prefix_test','前缀测试开关','true / false；不等于实际命中率'],['enable_think','思考模式开关','true / false；现场兼容性待核']];
function openConf109(){let rows=W.rows.filter(r=>W.sel.includes(r.uid));if(!rows.length){toast('请先选择运行用例');return}let common=k=>rows.every(r=>r[k]===rows[0][k])?rows[0][k]??'':'';openDrawer('CONF 执行参数 · 集中编辑',`已选择 ${rows.length} 条运行用例；勾选需要修改的字段，其他保持原值。`,note('单条或批量编辑均直接写入当前草稿运行行。混合值显示空白；不会自动联动其他参数。纯D缺失和现场能力须显式确认。')+`<div class="formgrid two conf109-fields">${CONF109_FIELDS.map(([k,label,help])=>{let v=common(k);return `<div class="field"><label><input type="checkbox" id="conf109-on-${k}"> ${k} · ${label}</label>${['dataset_type','prefix_test','enable_think'].includes(k)?`<select id="conf109-${k}" aria-label="${k}">${(k==='dataset_type'?['','normal','prefix_cache']:['','true','false']).map(x=>`<option value="${x}" ${String(v)===x?'selected':''}>${x||'待绑定 / 混合'}</option>`).join('')}</select>`:`<input id="conf109-${k}" aria-label="${k}" type="number" step="1" min="${k==='seed'?0:1}" value="${esc(v)}" placeholder="待绑定 / 混合">`}<small>${help}</small></div>`}).join('')}</div>`,b6('取消','close6')+b6('应用到选中行','conf109-apply','primary'))}
function applyConf109(){let edits={};for(let [k] of CONF109_FIELDS){if(!$('conf109-on-'+k).checked)continue;let raw=$('conf109-'+k).value;if(raw===''){toast(k+'：请绑定明确值');return}let v=k==='dataset_type'?raw:['prefix_test','enable_think'].includes(k)?raw==='true':Number(raw);if(['seed','dp','repeat'].includes(k)&&(!Number.isSafeInteger(v)||v<(k==='seed'?0:1))){toast(k+'：整数范围不合法');return}edits[k]=v}if(!Object.keys(edits).length){toast('请选择要修改的参数');return}let selected=new Set(W.sel);if(!W.rows.some(r=>selected.has(r.uid))){toast('未选择有效用例');return}for(const r of W.rows)if(selected.has(r.uid))noteDraftEdits(r,edits);W.rows=W.rows.map(r=>selected.has(r.uid)?{...r,...edits,derived:r.derived||['dataset_type','prefix_test'].some(k=>k in edits&&r[k]!==edits[k])}:r);W.confirmed=false;W.generated=[];saveDraft();closeDrawer();render();toast('执行参数已应用；请检查参数校验结果')}
function openBulk(){
  const selection=W.rows.filter(r=>W.sel.includes(r.uid));
  const scans=selection.filter(r=>r.scanKey);
  const impact=scans.length?note('本次涉及 '+new Set(scans.map(r=>r.scanKey)).size+' 个扫描组、'+scans.length+' 个档位。若只修改部分档位的目标，拆分后的各组均须覆盖完整计划。','warning'):'';
  const targets=['ttft','tpot'].map(key=>{
    const count=selection.filter(r=>targetApplicable(r,key)).length;
    return [key,(key==='ttft'?'卡 TTFT (s)':'卡 TPOT (ms)')+' · 适用 '+count+' / 跳过 '+(selection.length-count),!count];
  });
  let fields=[...targets,['data_num','总请求数'],['concurrency','最大并发'],['request_rate','请求速率'],['dataset_type','dataset_type'],['prefix_ratio',PREFIX_LABEL],['prefix_num','prefix_num'],['seed','seed'],['dp','dp 预热倍数'],['repeat','repeat'],['prefix_test','prefix_test'],['enable_think','enable_think']];openDrawer('批量设置参数',`选中 ${W.sel.length} 条运行用例；未勾选的参数保持原值。`,impact+note('只修改已勾选且适用的字段。留空保持原值。')+`<div class="formgrid two">${fields.map(([k,t,skip])=>`<div class="field"><label><input type="checkbox" id="bulk-on-${k}" ${skip?'disabled':''}> ${t}</label>${['dataset_type','prefix_test','enable_think'].includes(k)?`<select id="bulk-${k}">${(k==='dataset_type'?['normal','prefix_cache']:['true','false']).map(v=>`<option>${v}</option>`).join('')}</select>`:`<input type="number" step="any" id="bulk-${k}" ${skip?'disabled':''} placeholder="请输入数值">`}</div>`).join('')}</div>`,b6('取消','close6')+b6('应用到选中行','apply-bulk','primary'))}
function applyBulk(){
  const edits={};
  for(const key of ['ttft','tpot']){
    const input=$('bulk-'+key);
    if(input.disabled||!$('bulk-on-'+key).checked) continue;
    if(input.validity.badInput){toast('请填写有效的目标数值');return;}
    if(input.value==='')continue;
    const value=Number(input.value);
    if(value<=0||!Number.isFinite(value*(key==='ttft'?1000:1))){toast('目标须为有限正数');return;}
    edits[key]=value;
  }
  for(const key of ['data_num','concurrency','request_rate','dataset_type','prefix_ratio','prefix_num','seed','dp','repeat','prefix_test','enable_think']){
    if(!$('bulk-on-'+key).checked) continue;
    const input=$('bulk-'+key),raw=input.value;
    if(input.validity.badInput){toast('请填写有效数值');return;}
    if(raw==='')continue;
    edits[key]=key==='dataset_type'?raw:key==='prefix_test'||key==='enable_think'?raw==='true':Number(raw);
  }
  if(!Object.keys(edits).length){toast('请至少填写一个适用字段');return;}
  W.rows=W.rows.map(row=>{
    if(!W.sel.includes(row.uid)) return row;
    const changes={...edits};
    if(row.phase==='纯D') delete changes.prefix_ratio;
    for(const k of ['ttft','tpot'])if(!targetApplicable(row,k))delete changes[k];
    const prefixChanged=['prefix_ratio','prefix_num','dataset_type','prefix_test'].some(
      key=>Object.hasOwn(changes,key)&&row[key]!==changes[key]);
    const updated={...row};
    noteDraftEdits(row, changes);
    notePressureEdit(updated, changes);
    noteTargetChanges(updated, changes);
    return {...updated,...changes,derived:updated.derived||prefixChanged};
  });
  W.confirmed=false;
  saveDraft();closeDrawer();render();
}
function baselineFrozenSuite103(s,r){return s&&r?.configVersion!=null&&String(r.configVersion)!==String(s.version)?s.revisions?.find(x=>String(x.snapshot?.version)===String(r.configVersion))?.snapshot:s;}
function resultCase102(s,r,index){return baselineBinding103(r,DB,index)||s?.rows.find(c=>c.name===r?.name)}
function resultsFor(s){return DB.results.filter(r=>r.suiteId===s.id)}
// Status is derived, not persisted: a publication target is a governed key, not a design-row count.
function suiteStatus124({runs,published,pending,process,rejected,exported}){
 if(published)return pending?'部分发布':'已有发布结果';
 if(pending)return '待发布';
 if(process)return '摸高过程已保存';
 if(runs||rejected)return '结果待处理';
 return exported?'已导出 · 待导入':'待导入';
}
function suiteState(s){
 const rs=resultsFor(s), published=rs.filter(r=>isBaselinePublished103(r));
 const key=r=>{try{return baselineEntry103(r)?.key||baselineOfflineCandidate(r,'publish',{}).key;}catch{return null;}};
 const active=new Set(published.map(key).filter(Boolean)),pending=new Set();
 for(const r of rs){
   if(!canPublishRun103(r))continue;
   const target=key(r);
   if(target&&!active.has(target))pending.add(target);
 }
 const covered=new Set(rs.filter(r=>r.valid&&!baselineBinding103(r)&&s.rows.some(c=>c.name===r.name)).map(r=>r.name)).size;
 const process=rs.filter(r=>r.valid&&!r.publicationDeleted&&s.profile.mode==='slo'&&!baselineType103(r)&&r.processSavedAt).length;
 const rejected=DB.imports.filter(i=>i.suiteId===s.id).reduce((n,i)=>n+(Number(i.rejected)||0),0);
 return {runs:rs.length,pub:published.length,covered,pending:pending.size,process,rejected,
  status:suiteStatus124({runs:rs.length,published:published.length,pending:pending.size,process,rejected,exported:s.exported})};
}
function renderSuiteList(kind){
 const list=DB.suites.slice().sort((a,b)=>(Date.parse(b.created)||0)-(Date.parse(a.created)||0)||String(b.id).localeCompare(String(a.id)));
 const published=DB.results.filter(r=>isBaselinePublished103(r));
 const results=kind==='results';
 const actions=results?'':
   '<button data-view="design">继续当前草稿</button>'+b6('新建测试套','new-draft','primary');
 const count=LAB_SHARED.guest?'':'<span class="muted" data-suite-selected role="status">已选 0</span>';
 return head(results?'测试结果工作台':'历史测试套','按实际测试套管理结果、配置及来源。测试套名称可读，ID用于关联；测试结果发布不等于正式SLO基线认定。',actions)+
   `<div class="cards suite-metrics">
     ${metric('实际测试套',DB.suites.length,'每个测试套对应单一环境及路径')}
     ${metric('已导入Run',DB.results.length,'独立执行记录')}
     ${metric('已发布Run',published.length,'历史来源链接不重复入库')}
     ${metric('已确认自主摸高基线',published.filter(r=>baselineType103(r)==='final').length,'不含仅参考已有基线')}
   </div>
   <section class="panel">
     ${t108Toolbar('测试套列表','',count)}
     <div class="tablewrap suite-list-wrap"><table data-t108-compact data-suite-list aria-label="测试套列表"><thead><tr>
       <th data-t108-field="suite_name">测试套名称</th><th data-t108-field="suite_id">测试套 ID</th><th data-t108-field="creator">创建人</th>${th('测试路径')}${th('模型 / 设备')}${th('软件版本')}
       <th data-t108-field="created">创建时间 ↓<small>北京时间</small></th>${th('策略')}
       ${th('设计用例')}${th('覆盖 / Run / 已发布')}${th('状态')}${th('操作')}
     </tr></thead><tbody>${list.map(s=>suiteListRow(s,results)).join('')||'<tr><td colspan="12" class="empty">暂无测试套</td></tr>'}</tbody>
     </table></div>
   </section>`+(list.some(s=>s.reconstructed)?note('标记为历史重建的测试套仅依据已核验证据，原名称和完整执行配置未确认。'):'');
}
function suiteListRow(s,results){
 const status=suiteState(s),key=`data-key="${esc(s.id)}"`;
 return `<tr data-suite-covered="${status.covered}" data-suite-runs="${status.runs}" data-suite-pub="${status.pub}"><td class="wrap"><button class="action suite-title" data-v6="open-suite" ${key}>${esc(s.name)}</button></td>
    <td>${esc(s.id)}</td><td>${esc(LAB_SHARED.named&&window.labTeamWork?window.labTeamWork.actor(s.id,'create'):'历史共享 / 未知')}</td>
   <td>${pill(routeText(s.route),'blue')}</td>
   <td>${esc(s.profile.model)}<span class="muted">${esc(s.profile.device)} · ${fmt(s.profile.cards,0)}卡</span></td>
   <td>${esc(s.profile.version)}</td><td class="suite-created">${esc(createdTime9(s.created))}</td>
   <td>${s.profile.mode==='fixed'?'固定负载':'固定SLO'}</td><td>${s.rows.length}</td>
   <td>${status.covered}/${status.runs}/${status.pub}</td>
   <td title="有效发布 ${status.pub} 个 Run；另有待发布 ${status.pending} 个基线目标；已保存过程 ${status.process} 个 Run；拒绝导入 ${status.rejected} 条">${pill(status.status,status.status==='部分发布'?'amber':status.pub?'green':status.status==='结果待处理'?'amber':status.runs?'blue':'gray')}</td>
   <td>${b6(results?'进入':'查看','open-suite','',key)} ${results?'':b6('复制为新套','clone-suite','',key)}</td></tr>`;
}
const alias={scene:['scene','场景'],product_combination:['product_combination','产品组合','产品形态'],name:['runtime_name','name','case_name','用例名称','测试用例','运行名称'],case_id:['case_id','Case ID','Case','评价点','标准评价点'],run_id:['run_id','Run ID','RunID','独立执行ID'],source_key:['source_key','Source Key','来源键'],suite_id:['test_suite_id','suite_id','TestSuite ID','测试套ID'],profile_route:['route','测试路径','path'],model:['model','model_name','模型','模型名称'],device:['device','设备','设备型号'],version:['engine_version','引擎版本','版本'],quant:['quantization','数据格式','量化'],actual_input:['actual_input_avg','actual_input','ais_input_tokens_avg','input_len','平均输入','实测平均输入'],actual_output:['actual_output_avg','actual_output','ais_output_tokens_avg','output_len','平均输出','实测平均输出'],total_req:['total_req','ais_total_requests','总请求数'],max_concurrency:['max_concurrency','ais_max_concurrency','最大并发数','最大并发'],system_concurrency:['concurrency','ais_concurrency','系统并发数'],request_rate:['Request-rate','request_rate','请求速率'],ttft_avg:['TTFT avg','ais_ttft_avg','ttft_avg_ms','TTFT平均(ms)','TTFT均值(ms)'],ttft_p90:['TTFT P90','ais_ttft_p90','ttft_p90_ms','TTFT P90(ms)'],tpot_avg:['TPOT avg','ais_tpot_avg','tpot_avg_ms','TPOT平均(ms)','TPOT均值(ms)'],tpot_p90:['TPOT P90','ais_tpot_p90','tpot_p90_ms','TPOT P90(ms)'],input_tps:['input_token_throughput','ais_input_token_throughput','输入吞吐(tps)','输入吞吐'],output_tps:['output_token_throughput','ais_output_token_throughput','输出吞吐(tps)','输出吞吐'],total_tps:['total_token_throughput','ais_total_token_throughput','E2E吞吐(tps)','E2E吞吐'],qps:['qps','QPS','ais_request_throughput','request_throughput'],e2e:['E2E_time','benchmark_duration_s','E2E时间(s)'],success_rate:['success_rate','成功率'],joint_slo_rate:['joint_slo_rate','联合SLO达标率'],actual_cache_rate:['actual_cache_rate','实际缓存复用率']};
// V1.0.9 single metric dictionary. Internal rates are fractions; display/export percentage headers use percent points.
const METRICS8=[
['actual_input','平均输入','Token','actualIn','ain','实际成功请求平均输入Token；不使用计划长度代填','ais_input_tokens_avg'],
['actual_output','平均输出','Token','actualOut','aout','实际成功请求平均输出Token；不使用计划长度代填','ais_output_tokens_avg'],
['total_req','总请求数','个','req','n','实测请求总数','ais_total_requests'],
['max_concurrency','最大并发数','个','maxc','c','实测最大并发；不等同计划并发','ais_max_concurrency'],
['system_concurrency','系统并发数','个','sysc','sysc','实测系统平均并发','ais_concurrency'],
['request_rate','请求速率','req/s','rate','rate','本轮实际使用的请求发送速率配置；不是QPS','request_rate'],
['ttft_avg','TTFT平均','ms','ttft','ttft','请求级首Token时延均值','ais_ttft_avg'],
['ttft_p90','TTFT P90','ms','ttftp90','ttft90','请求级首Token时延P90','ais_ttft_p90'],
['tpot_avg','TPOT平均','ms','tpot','tpot','请求级每输出Token平均时延的均值','ais_tpot_avg'],
['tpot_p90','TPOT P90','ms','tpotp90','tpot90','请求级每输出Token时延P90；单Token输出不适用','ais_tpot_p90'],
['e2e','E2E时间','s','duration','time','整批压测耗时；原始历史E2E口径仍待核实','E2E_time'],
['input_tps','输入吞吐','tps','in','in','正式测试窗口系统逻辑输入Token吞吐','ais_input_token_throughput'],
['output_tps','输出吞吐','tps','out','out','正式测试窗口系统输出Token吞吐','ais_output_token_throughput'],
['total_tps','E2E吞吐','tps','total','total','正式测试窗口系统总Token吞吐；保留原始值','ais_total_token_throughput'],
['qps','QPS','req/s','qps','qps','成功请求吞吐','ais_request_throughput'],
['input_token_throughput_avg','单请求平均输入吞吐','tps','reqIn','reqIn','请求级输入吞吐取均值；候选口径：每请求输入Token/E2EL，再平均。现场定义未确认，仅导入明确同口径原值，不自动计算。','input_token_throughput_avg'],
['output_token_throughput_avg','单请求平均输出吞吐','tps','reqOut','reqOut','单请求输出吞吐均值，区别于系统输出吞吐','ais_output_token_throughput_avg'],
['prefill_token_throughput','Prefill 阶段 Token 吞吐率','tps','prefill','prefill','保留原版本的Prefill吞吐值；历史Common Metric与新版请求级均值不能未经核实合并','ais_prefill_token_throughput'],
['input_tps_per_card','单卡输入吞吐','tps/card','perin','perin','原值优先；纯P除实际P卡，完整PD/混部除总卡，纯D不适用','单卡输入吞吐(tps)'],
['output_tps_per_card','单卡输出吞吐','tps/card','perout','perout','原值优先；纯D除实际D卡，完整PD/混部除总卡，纯P不适用','单卡输出吞吐(tps)'],
['e2e_tps_per_card','单卡E2E吞吐','tps/card','pertotal','pertotal','原值优先；完整PD/混部除总卡，纯P/纯D不适用','单卡E2E吞吐(tps)'],
['success_rate','请求成功率','%','success','success','成功请求占比；内部0~1，模板百分数0~100','success_rate'],
['joint_slo_rate','联合SLO达标率','%','joint','joint','同一请求同时满足适用时延目标的比例；内部0~1','joint_slo_rate'],
['actual_cache_rate','实际缓存复用率','%','cacheActual','actualcache','正式测试跨请求缓存复用比例；不等同公共前缀比例或同请求P→D传输','actual_cache_rate']
].map(([key,label,unit,runKey,baseKey,definition,source])=>({key,label,unit,runKey,baseKey,definition,source,header:`${label}(${unit})`}));
const metricKeys=METRICS8.map(m=>m.key), importedMetricLabels=Object.fromEntries(METRICS8.map(m=>[m.key,m.header]));
const M8=Object.fromEntries(METRICS8.map(m=>[m.key,m]));
for(let m of METRICS8)alias[m.key]=[...new Set([...(alias[m.key]||[]),m.header,m.label,m.source])];
Object.assign(alias,{
 input_token_throughput_avg:[...alias.input_token_throughput_avg,'ais_input_token_throughput_avg','单请求平均输入吞吐（tps）'],
 output_token_throughput_avg:[...alias.output_token_throughput_avg,'OutputTokenThroughput avg','OutputTokenThroughput / Average','单请求平均输出吞吐（tps）'],
 prefill_token_throughput:[...alias.prefill_token_throughput,'Prefill Token Throughput','Prefill 阶段 Token 吞吐率（tps）','prefill token throughput(tps)'],
 input_tps_per_card:[...alias.input_tps_per_card,'单卡输入吞吐','per_card_input_tps','input_token_throughput_per_card'],
 output_tps_per_card:[...alias.output_tps_per_card,'单卡输出吞吐','per_card_output_tps','output_token_throughput_per_card'],
 e2e_tps_per_card:[...alias.e2e_tps_per_card,'单卡E2E吞吐','per_card_e2e_tps','total_token_throughput_per_card']
});
// Historic v0.7 English aliases remain; planned values have distinct headers in the new template.
alias.success_rate.push('成功率(0~1)','请求成功率(0~1)');alias.joint_slo_rate.push('联合SLO达标率(0~1)');alias.actual_cache_rate.push('实际复用率(0~1)','实际缓存复用率(0~1)');
// Resolve report columns independently of their order. Planned columns, cache
// hits, system concurrency and QPS must not become aliases of measured loads.
alias.request_rate.push('request_rate(req/s)','request-rate(req/s)','请求频率','请求频率(req/s)');
alias.prefix_num=['前缀数量','公共前缀数量','前缀数量(组)','公共前缀数量(组)'];
alias.actual_prefix_ratio=['实测公共前缀比例','实测公共前缀比例(0-1)'];
const reportHeaders=new Map();
const reportIdentityKeys=['suite_id','profile_route','name','case_id','run_id','source_key'];
function reportColumnGroups(raw){
  const groups=new Map();
  for(const [header,value] of Object.entries(raw||{})){
    const normalized=normHeader8(header),key=reportHeaders.get(normalized);
    if(!key||value==null||String(value).trim()==='')continue;
    const text=String(value).trim();
    let parsed=text;
    if(M8[key]||key==='prefix_num'||key==='actual_prefix_ratio'){
      if(/^(未知|未采集|待绑定)$/.test(text))continue;
      parsed=/^(不适用|N\/?A|纯[PD]不涉及)$/i.test(text)?'不适用':parseMetric(value);
      if(parsed===null)continue;
      if(finite(parsed)&&M8[key]?.unit==='%'&&normalized.endsWith('(%)')&&!text.endsWith('%'))parsed/=100;
    }else if(key==='profile_route'){
      if(text===routeText('ASCEND_NATIVE'))parsed='ASCEND_NATIVE';
      if(text===routeText('MA_SERVICE'))parsed='MA_SERVICE';
    }
    if(!groups.has(key))groups.set(key,{header,value:parsed,entries:[],conflict:false});
    const group=groups.get(key);
    group.entries.push([header,text]);
    if(group.value!==parsed)group.conflict=true;
  }
  return groups;
}

function reportColumnErrors(raw){
  const errors=[];
  for(const [key,g] of reportColumnGroups(raw)){
    const label=M8[key]?.label||({prefix_num:'前缀数量',actual_prefix_ratio:'实测公共前缀比例',
      suite_id:'测试套',profile_route:'测试路径',name:'运行名称',case_id:'用例编号',run_id:'Run ID'})[key]||key;
    if(g.conflict){
      errors.push(label+'同义列冲突（'+g.entries.map(([k,v])=>k+' = '+v).join('，')+'），请核对原报告');
    }else if(g.value!=='不适用'&&(
      (key==='prefix_num'&&(!Number.isSafeInteger(g.value)||g.value<0))||
      (key==='actual_prefix_ratio'&&(!finite(g.value)||g.value<0||g.value>1)))){
      errors.push(label+'格式或范围无效');
    }
  }
  return errors;
}
function metricHeader8(raw,key){
  const names=Object.keys(raw).filter(h=>reportHeaders.get(normHeader8(h))===key);
  if(names.length<2)return names[0];
  return reportColumnGroups(raw).get(key)?.header??names[0];
}
function metricValues(raw){
  const groups=reportColumnGroups(raw);
  return Object.fromEntries(metricKeys.map(key=>{
    const g=groups.get(key);
    return [key,!g||g.conflict||g.value==='不适用'?null:g.value];
  }));
}
function sloAssessment(c,v){let applicable=[['TTFT',executionTarget(c,'ttft'),v.ttft_p90,v.ttft_avg,1000],['TPOT',executionTarget(c,'tpot'),v.tpot_p90,v.tpot_avg,1]].filter(x=>finite(x[1])&&x[1]>0&&(c.phase!=='纯D'||x[0]!=='TTFT')&&(c.phase!=='纯P'||x[0]!=='TPOT'));if(!applicable.length)return '未定义SLO · 仅记录性能';if(applicable.some(x=>finite(x[2])&&x[2]>x[1]*x[4]))return 'P90超限';if(finite(v.success_rate)&&v.success_rate<.99||finite(v.joint_slo_rate)&&v.joint_slo_rate<.90)return '成功率或联合SLO超限';if(applicable.some(x=>!finite(x[2]))){if(applicable.some(x=>finite(x[3])&&x[3]>x[1]*x[4]))return '平均时延超限 · P90待核';return 'P90缺失 · 仅参考'}if(c.sloSource&&c.phase==='完整PD'&&applicable.length<2)return '仅已定义目标通过初筛 · 目标未齐';return 'P90初筛达标 · 其他门禁待核'}
const CARD8=[['input_tps_per_card','input_tps','P'],['output_tps_per_card','output_tps','D'],['e2e_tps_per_card','total_tps','TOTAL']];
function applicable8(c,k){return !(c.phase==='纯P'&&['output_tps_per_card','e2e_tps_per_card','tpot_avg','tpot_p90','output_token_throughput_avg'].includes(k)||c.phase==='纯D'&&['input_tps_per_card','e2e_tps_per_card','ttft_avg','ttft_p90','prefill_token_throughput'].includes(k))}
function enrich8(s,c,v,raw,sourceKey=null){let meta={};for(let m of METRICS8){let h=metricHeader8(raw,m.key);if(v[m.key]!==null&&v[m.key]!==undefined)meta[m.key]={type:'原始导入',field:h||m.key};else if(!applicable8(c,m.key))meta[m.key]={type:'不适用'};}
 if(sourceKey){let orig=sampleHistoryRows().find(x=>x.source_key===sourceKey);if(orig){let ov=metricValues(orig);for(let [k] of CARD8)if(v[k]==null&&finite(ov[k])){v[k]=ov[k];meta[k]={type:'历史原值',field:M8[k].source,source:sourceKey}}}return meta;}
 for(let [k,src,role] of CARD8){if(v[k]!=null||!applicable8(c,k)||!finite(v[src]))continue;let h=metricHeader8(raw,k);if(h!==undefined&&raw[h]!==null&&raw[h]!==undefined&&String(raw[h]).trim()!=='')continue;let p=s.profile,n=c.phase==='纯P'?PdTopology.roleValue(p,'pcards'):c.phase==='纯D'?PdTopology.roleValue(p,'dcards'):p.cards;if(!Number.isInteger(n)||n<=0||n>p.cards||!Number.isInteger(p.cards)||p.cards<=0)continue;v[k]=v[src]/n;meta[k]={type:'派生计算',source:src,formula:`${M8[src].header} / ${n}`,denominator:n,denominatorType:c.phase==='纯P'?'P卡':c.phase==='纯D'?'D卡':'总卡',note:'按测试套配置卡数计算，实际参与卡数待核'};}
 return meta;}
function rawMetrics8(r){let t=D.raw[r['交付页签']],row=t?.[Number(r['交付行号'])-1];if(!t||!row)return {};let raw=Object.fromEntries(t[0].map((k,i)=>[String(k??'').replace(/^\*/,''),row[i]]));let out={};for(let [k] of CARD8){let h=metricHeader8(raw,k);out[k]=h===undefined?null:raw[h]}return out}
function migrate8(db){for(let s of db.suites||[]){s.profile.product_combination??='';}if(db.draft)db.draft.product_combination??='';let upgradeRow=(r,p)=>{if(!r.sloSource&&p?.mode==='fixed'){if(r.ttft==null&&finite(r.ref_ttft))r.ttft=r.ref_ttft;if(r.tpot==null&&finite(r.ref_tpot))r.tpot=r.ref_tpot}};for(let s of db.suites||[])for(let r of s.rows||[])upgradeRow(r,s.profile);for(let r of db.draft?.rows||[])upgradeRow(r,db.draft);for(let r of db.results||[]){let s=db.suites.find(x=>x.id===r.suiteId),c=resultCase102(s,r);if(!s||!c)continue;let old=r.values||{};r.values=Object.fromEntries(metricKeys.map(k=>[k,old[k]??null]));if(!r.metricProvenance){let imported=metricValues(r.raw||{});for(let k of metricKeys)if(r.values[k]==null&&finite(imported[k]))r.values[k]=imported[k];r.metricProvenance=enrich8(s,c,r.values,r.raw||{},r.sourceKey);} let next=sloAssessment(c,r.values);if(r.slo!==next&&r.legacySlo===undefined){r.legacySlo=r.slo;r.sloReevaluatedBy='V0.8';}r.slo=next;}return db}

const lookup=(r,k)=>{
  const key=Object.keys(r).find(x=>(reportHeaders.get(normHeader8(x))===k||normHeader8(x)===normHeader8(k))
    &&r[x]!=null&&String(r[x]).trim()!=='');
  return key===undefined?null:r[key];
};
function parseMetric(x){if(x===null||x===undefined||x==='')return null;if(typeof x==='number')return Number.isFinite(x)?x:null;let v=String(x).trim();if(!v||['—','-','/','\\','NA','N/A','纯P不涉及','纯D不涉及','null','nan'].includes(v))return null;if(/^\d+(?:\.\d+)?%$/.test(v))return Number(v.slice(0,-1))/100;let n=Number(v.replace(/,/g,''));return Number.isFinite(n)?n:NaN}
function parseCSV(t){t=t.replace(/^\ufeff/,'');let a=[],r=[],v='',quote=false;for(let i=0;i<t.length;i++){let c=t[i];if(c==='"'){if(quote&&t[i+1]==='"'){v+='"';i++}else quote=!quote}else if(!quote&&(c===','||c==='\n'||c==='\r')){r.push(v);v='';if(c!==','){if(c==='\r'&&t[i+1]==='\n')i++;if(r.some(x=>x.trim()!==''))a.push(r);r=[]}}else v+=c}if(quote)throw Error('CSV引号未闭合');if(v||r.length){r.push(v);if(r.some(x=>x.trim()!==''))a.push(r)}return objectsFromMatrix(a)}
function objectsFromMatrix(a){if(a.length<2)throw Error('未找到表头及数据行');let key=Array.from(a[0],s=>String(s??'').trim());if(new Set(key.filter(Boolean)).size!==key.filter(Boolean).length)throw Error('重复列名，请整理表头');if(!key.some(k=>alias.name.concat(alias.case_id,alias.source_key).map(x=>x.toLowerCase()).includes(k.toLowerCase())))throw Error('未找到 name/runtime_name/Case ID 等关联字段');return a.slice(1).filter(r=>!String(r[0]??'').startsWith('【字段说明】')&&r.some(x=>x!==null&&x!==undefined&&x!=='')).map(r=>Object.fromEntries(key.map((k,i)=>[k,r[i]??null]).filter(x=>x[0])))}
function parseJSONResults(t){let a=JSON.parse(t);if(!Array.isArray(a))a=a.results;if(!Array.isArray(a)||!a.length||!a.every(r=>r&&typeof r==='object'&&!Array.isArray(r)))throw Error('JSON需为结果对象数组，或 {results:[...]}');return a}
async function unzipEntries(bytes,include=name=>name.startsWith('xl/')||name.startsWith('_rels/')){let b=new Uint8Array(bytes),v=new DataView(b.buffer,b.byteOffset,b.byteLength),e=-1;for(let i=b.length-22;i>=Math.max(0,b.length-65557);i--)if(v.getUint32(i,true)===0x06054b50){e=i;break}if(e<0)throw Error('XLSX ZIP目录损坏');let n=v.getUint16(e+10,true),p=v.getUint32(e+16,true),out={};if(n>1000)throw Error('工作簿文件过多');let total=0;for(let i=0;i<n;i++){if(v.getUint32(p,true)!==0x02014b50)throw Error('XLSX目录异常');let method=v.getUint16(p+10,true),size=v.getUint32(p+20,true),rawSize=v.getUint32(p+24,true),nl=v.getUint16(p+28,true),el=v.getUint16(p+30,true),cl=v.getUint16(p+32,true),off=v.getUint32(p+42,true),name=new TextDecoder().decode(b.slice(p+46,p+46+nl));p+=46+nl+el+cl;if(!include(name))continue;if(rawSize>25e6||(total+=rawSize)>75e6)throw Error('XLSX解压规模超出离线原型限制');let local=off+30+v.getUint16(off+26,true)+v.getUint16(off+28,true);let data=b.slice(local,local+size);if(method===8){if(typeof DecompressionStream==='undefined')throw Error('浏览器不支持XLSX解压，请转换CSV');data=new Uint8Array(await new Response(new Blob([data]).stream().pipeThrough(new DecompressionStream('deflate-raw'))).arrayBuffer())}else if(method!==0)throw Error('不支持的ZIP压缩类型');if(data.length!==rawSize)throw Error('XLSX解压长度不符');out[name]=new TextDecoder().decode(data)}return out}
function xml(t){let x=new DOMParser().parseFromString(t||'','application/xml');if(x.getElementsByTagName('parsererror').length)throw Error('XML无法解析');return x}
const xtags=(x,k)=>Array.from(x.getElementsByTagNameNS('*',k));
// Excel stores a percentage as a fraction. Only scale cells whose *column*
// expects percentage points. A 0.5 in an unformatted (%) column means 0.5%.
function xlsxPercentageStyles(styles) {
  if (!styles) return new Set();
  const doc=xml(styles);
  const codes=new Map(xtags(doc,'numFmt').map(f=>[f.getAttribute('numFmtId'),f.getAttribute('formatCode')||'']));
  const formats=xtags(doc,'cellXfs')[0];
  const result=new Set();
  if (formats) xtags(formats,'xf').forEach((xf,i)=>{
    const id=xf.getAttribute('numFmtId');
    // A quoted or escaped % is a literal. Valid rates are non-negative,
    // so use the positive section. Zero is unchanged under either scale.
    const code=(codes.get(id)||'').replace(/"[^"]*"|\\.|[_*].|\[[^\]]*\]/g,'').split(';')[0];
    if (id==='9'||id==='10'||code.includes('%')) result.add(i);
  });
  return result;
}
function xlsxPercentColumn(header) {
  const name=normHeader8(header);
  return (name.endsWith('(%)') && M8[reportHeaders.get(name)]?.unit==='%') ||
    prefixPercentHeaders.some(k=>normHeader8(k)===name);
}
function xlsxColumnNumber(letters) {
  let index=0;
  for (const letter of letters) index=index*26+letter.charCodeAt(0)-64;
  return index-1;
}
function matrixXlsx(files,path,ss,percentStyles=new Set()) {
  const doc=xml(files[path]), matrix=[], columnStyles=new Map();
  if (percentStyles.size) {
    for (const col of xtags(doc,'col')) {
      if (!col.hasAttribute('style')) continue;
      const last=Math.min(+col.getAttribute('max'),16384);
      for (let j=Math.max(1,+col.getAttribute('min'));j<=last;j++)
        columnStyles.set(j-1,+col.getAttribute('style'));
    }
  }
  let percentCols;
  for (const r of xtags(doc,'row')) {
    const row=[];
    const rowStyle=r.getAttribute('s');
    for (const c of xtags(r,'c')) {
      const j=xlsxColumnNumber((c.getAttribute('r')||'A').replace(/\d/g,''));
      const type=c.getAttribute('t'), vv=xtags(c,'v')[0]?.textContent??'';
      let value=type==='s'?ss[Number(vv)]??'':type==='inlineStr'?xtags(c,'t').map(t=>t.textContent).join(''):
        type==='b'?vv==='1':type==='str'||type==='e'?vv:vv===''?null:finite(Number(vv))?Number(vv):vv;
      if (percentCols?.[j] && finite(value) &&
          percentStyles.has(Number(c.getAttribute('s')??rowStyle??columnStyles.get(j)??0))) {
        // Decimal shift keeps 0.29 equal to the CSV cell 29, without using
        // Excel's rounded display value. Preserve the unit in the raw row.
        const [digits,power=0]=String(value).split('e');
        const points=Number(digits+'e'+(Number(power)+2));
        value=String(points).includes('e') ? points : String(points)+'%';
      }
      row[j]=value;
    }
    if (row.some(v=>v!==null&&v!==undefined&&v!=='')) {
      if (!percentCols) percentCols=row.map(xlsxPercentColumn);
      matrix.push(row);
    }
  }
  return matrix;
}
async function parseXLSX(buf){let files=await unzipEntries(buf);let wb=xml(files['xl/workbook.xml']),rels=xml(files['xl/_rels/workbook.xml.rels']),rm=new Map(xtags(rels,'Relationship').map(x=>[x.getAttribute('Id'),x.getAttribute('Target')]));let ss=files['xl/sharedStrings.xml']?xtags(xml(files['xl/sharedStrings.xml']),'si').map(x=>xtags(x,'t').map(t=>t.textContent).join('')):[];const percentStyles=xlsxPercentageStyles(files['xl/styles.xml']);let result=[];for(let s of xtags(wb,'sheet')){let id=s.getAttribute('r:id')||s.getAttributeNS('http://schemas.openxmlformats.org/officeDocument/2006/relationships','id'),t=rm.get(id);if(!t)continue;let p=t.startsWith('/')?t.slice(1):'xl/'+t;let a=matrixXlsx(files,p,ss,percentStyles);if(a.length)result.push({name:s.getAttribute('name'),matrix:a})}if(!result.length)throw Error('XLSX无可读取的数据页签');return result}
const stableHash=t=>{let h=2166136261;for(let c of t)h=Math.imul(h^c.charCodeAt(0),16777619)>>>0;return h.toString(16).padStart(8,'0')};
function sampleHistoryRows(){return BASE_FACTS.filter(f=>f['Run ID']).map(f=>({case_id:f['Case ID'],run_id:f['Run ID'],source_key:f['源页签']+':'+f['源行'],model:f['A｜模型'],device:f['L｜设备'],engine_version:'0.32.0.RC1',route:'ASCEND_NATIVE',quantization:f['B｜数据格式'],actual_input:f['T｜平均输入'],actual_output:f['U｜平均输出'],total_req:f['V｜总请求数'],max_concurrency:f['W｜最大并发数'],concurrency:f['X｜系统并发数'],'TTFT avg':f['Y｜TTFT平均(ms)'],'TPOT avg':f['Z｜TPOT平均(ms)'],input_token_throughput:f['AB｜输入吞吐(tps)'],output_token_throughput:f['AD｜输出吞吐(tps)'],total_token_throughput:f['AF｜E2E吞吐(tps)'],qps:f['AH｜QPS'],'E2E_time':f['AA｜E2E时间(s)'],input_tps_per_card:f['AC｜单卡输入吞吐(tps)'],output_tps_per_card:f['AE｜单卡输出吞吐(tps)'],e2e_tps_per_card:f['AG｜单卡E2E吞吐(tps)']}))}


// A result download is for inspection. A site may independently use RUN-… as an ID.
function resultDownload(raw) {
  return !!raw && (raw['导出类型']==='LAB完整测试结果' || raw['导出类型']==='LAB摸高轨迹' ||
    ['原始文件','指标来源','发布状态','SLO状态'].every(key=>Object.hasOwn(raw,key)));
}
function reviewImportIdentities(rows,suite) {
  const conflicts=new Set(), first=new Map();
  for(const row of rows){
    const signature=JSON.stringify([row.name,row.caseId,row.values]);
    if(first.has(row.identity)&&first.get(row.identity)!==signature) conflicts.add(row.identity);
    first.set(row.identity,signature);
  }
  for(const row of rows){
    if(conflicts.has(row.identity)){
      row.errors.push('同一编号对应不同用例或结果。该编号的所有行均暂停导入，请核对原文件。');
      row.prefixVerified=false;
    }
    if(resultDownload(row.raw)){
      const id=row.raw['系统测试记录编号'] || row.run;
      const linked=DB.results.find(r=>r.suiteId===suite.id && (r.id===id || r.externalRun===id&&id) &&
        r.name===row.name && r.caseId===row.caseId && r.file===row.raw['原始文件'] &&
        metricKeys.every(k=>(r.values[k]??null)===(row.values[k]??null)));
      row.errors.push(linked?'已找到原记录 '+linked.id+'。结果导出表仅供查阅，不重复导入。':
        '疑似结果导出表，无法验证原始编号和来源。请核对原记录，导入现场回填文件。');
      row.prefixVerified=false;
      row.prefixConflict=false;
    }
    if(row.errors.length){row.duplicate=false;row.valid=false;}
  }
  return rows;
}
function importActions(rows) {
  const n=rows.filter(x=>x.valid).length, errors=rows.filter(x=>x.errors.length).length;
  const conflicts=rows.filter(x=>x.prefixConflict&&!x.valid).length;
  const verified=rows.filter(x=>x.prefixVerified&&!x.errors.length).length;
  const effects=[n&&('新增 '+n+' 条结果'),conflicts&&('保存配置异常 '+conflicts+' 条'),verified&&('保存配置核实 '+verified+' 条')].filter(Boolean);
  return {n,errors,duplicates:rows.length-n-errors,detail:effects.join('，')||'没有可保存的内容',
    label:n?'确认导入有效记录':verified?'保存配置核实':conflicts?'保存配置异常':'无可导入记录'};
}
// Keep the aliases in sync with baseline_governance.frozen_report_conflicts.
// Every supplied alias must agree. Measured fields remain separate from targets.
const frozenReportFields = new Map(Object.entries({
  cards:['总卡数(张)','总卡数','卡数(张)','卡数','cards','card_count','total_cards'],
  pcards:['P卡数(张)','P卡数','P卡','pcards','p_cards'],
  dcards:['D卡数(张)','D卡数','D卡','dcards','d_cards'],
  input_len:['目标输入(Token)','planned_input'],
  output_len:['目标输出(Token)','planned_output'],
  data_num:['计划总请求数(个)','planned_total_req','planned_requests'],
  concurrency:['计划最大并发数(个)','planned_concurrency'],
  request_rate:['计划请求速率(req/s)','planned_request_rate','planned_rate'],
  deploy:['部署形态','deploy'], phase:['测试方式','phase'],
  model:['模型'], quant:['数据格式'], device:['设备'], version:['引擎版本'],
}).flatMap(([key,names])=>names.map(name=>[normHeader8(name),key])));

function frozenReportErrors(profile,row,raw,external=false){
  const conflicts=[];
  for(const [label,actual] of Object.entries(raw||{})){
    const field=frozenReportFields.get(normHeader8(label));
    if(!field||actual==null||String(actual).trim()==='')continue;
    if((field==='pcards'||field==='dcards')&&!PdTopology.split(profile))continue;
    if(external&&['data_num','concurrency','request_rate'].includes(field))continue;
    const source=['input_len','output_len','data_num','concurrency','request_rate','phase'].includes(field)?row:profile;
    const expected=source[field];
    if(expected==null)continue;
    if(['model','quant','device','version','deploy','phase'].includes(field)){
      if(String(actual).trim()!==String(expected).trim())conflicts.push(label);
    }else{
      const value=BASELINE_KEY.decimal(actual,field!=='request_rate');
      if(value===null||value!==BASELINE_KEY.decimal(expected)){
        const cards=['cards','pcards','dcards'].includes(field);
        conflicts.push(cards ? label+'（文件 '+(value??'格式无效')+'，测试套 '+expected+'）' : label);
      }
    }
  }
  return conflicts.length?['回填与冻结不符：'+conflicts.join('、')]:[];
}
function validateImport(s,rows,file,hash,deferPrefix=false){let accepted=[],seen=new Map();for(let i=0;i<rows.length;i++){let raw=rows[i],errors=[],warnings=[];let nm=lookup(raw,'name'),cid=lookup(raw,'case_id'),run=String(lookup(raw,'run_id')??'').trim(),sourceKey=lookup(raw,'source_key'),v=metricValues(raw),match=nm?s.rows.filter(x=>x.name===String(nm)):cid?s.rows.filter(x=>x.case_id===String(cid)):[];let c=match.length===1?match[0]:null;if(!c)errors.push(match.length>1?'此用例有多个执行配置，请填写模板中的运行名称（name）':'当前测试套中找不到对应执行用例，请核对运行名称和用例编号');
 if(c)errors.push(...frozenReportErrors(s.profile,c,raw,deferPrefix));
 let metricProvenance=c&&!errors.length?enrich8(s,c,v,raw,sourceKey):{};for(let [key,meta] of Object.entries(metricProvenance)){if(meta.type==='派生计算')warnings.push(M8[key].label+'按配置'+meta.denominatorType+meta.denominator+'计算，实际参与卡数待核');if(['input_token_throughput_avg','prefill_token_throughput'].includes(key)&&meta.type==='原始导入')warnings.push(M8[key].label+'沿用文件原值，比较前请核对统计口径');if(c&&!applicable8(c,key)&&v[key]!=null)warnings.push(M8[key].label+'不适用于本阶段，仅保留原值');}if(c&&cid&&String(cid)!==c.case_id)errors.push('运行名称与用例编号指向不同用例，请核对模板');let expected={suite_id:s.id,profile_route:s.route,model:s.profile.model,device:s.profile.device,version:s.profile.version,quant:s.profile.quant,product_combination:sourceKey?actualProduct9(s,{sourceKey}):s.profile.product_combination||null};for(let [k,val] of Object.entries(expected)){let actual=lookup(raw,k);if(actual!==null&&actual!==''&&String(actual)!==String(val)&&!(k==='profile_route'&&routeText(s.route)===String(actual)))errors.push('来源字段 '+k+' 与测试套不一致')}for(let [k,x] of Object.entries(v)){if(Number.isNaN(x)||finite(x)&&x<0)errors.push(importedMetricLabels[k]+' 非法数值');if(['success_rate','joint_slo_rate','actual_cache_rate'].includes(k)&&finite(x)&&x>1)errors.push(importedMetricLabels[k]+' 应为0~1或百分数字符串')}if(!METRICS8.slice(6,21).some(m=>finite(v[m.key])))errors.push('没有可识别的性能指标');if(finite(v.actual_input)&&c&&v.actual_input!==c.input_len)warnings.push('实测平均输入与目标不同');if(finite(v.actual_output)&&c&&v.actual_output!==c.output_len)warnings.push('实测平均输出与目标不同');if(c&&s.profile.mode==='fixed'&&finite(v.total_req)&&v.total_req!==c.data_num)warnings.push('实际总请求数与设计不同，不能严格回放');if(c&&s.profile.mode==='fixed'&&finite(v.max_concurrency)&&v.max_concurrency!==c.concurrency)warnings.push('实际最大并发与设计不同');if(c&&!sourceKey&&lookup(raw,'scene')&&String(lookup(raw,'scene'))!==scene9(s.profile,c))errors.push('场景与冻结测试套不一致');if(c&&sourceKey&&s.profile.product_combination&&actualProduct9(s,{sourceKey})!==s.profile.product_combination)errors.push('历史产品组合与测试套不一致');if(!lookup(raw,'profile_route'))warnings.push('沿用测试套路径，文件未提供路径');let ref=null;
 if(sourceKey){ref=BASE_FACTS.find(f=>f['Run ID']&&`${f['源页签']}:${f['源行']}`===sourceKey);let orig=sampleHistoryRows().find(r=>r.source_key===sourceKey);if(!ref||!orig)errors.push('找不到对应历史记录，请核对来源页和行号');else{if(s.route!=='ASCEND_NATIVE'||s.profile.model!==V41||s.profile.device!=='Atlas 800I A3'||s.profile.version!=='0.32.0.RC1'||s.profile.quant!=='W4A8C16'||c?.case_id!==ref['Case ID']||c?.input_len!==ref['T｜平均输入']||c?.output_len!==ref['U｜平均输出']||c?.data_num!==ref['V｜总请求数']||c?.concurrency!==ref['W｜最大并发数'])errors.push('历史证据与目标测试套配置不匹配');let ov=metricValues(orig);for(let k of metricKeys)if(finite(ov[k])?v[k]!==ov[k]:v[k]!==null)errors.push('历史证据原值不一致：'+k);if(run&&run!==ref['Run ID'])errors.push('历史Run ID不一致');run=ref['Run ID'];warnings.push('历史结果仅链接既有事实，不新增源表记录；原测试套全配置未取得')}}
 let identity=sourceKey?'SRC:'+sourceKey:run?'RUN:'+String(run):'FILE:'+hash+':'+(i+1);let existing=DB.results.find(x=>x.identity===identity);let duplicate=false;let canonical=JSON.stringify([s.id,c?.name,v]);if(existing){if(existing.suiteId===s.id&&existing.name===c?.name&&metricKeys.every(k=>(existing.values[k]??null)===(v[k]??null)))duplicate=true;else if(sourceKey)errors.push('历史来源已关联其他测试套，请查看原关联');else errors.push('编号或文件行与已有记录冲突，请核对原记录和所属测试套')}if(seen.get(identity)===canonical)duplicate=true;seen.set(identity,canonical);if(!String(run??'').trim())warnings.push('未提供现场运行编号，可导入普通结果。跨文件可能重复，不能作为独立复测。');accepted.push({raw,values:v,metricProvenance,caseId:c?.case_id??String(cid??''),name:c?.name??String(nm??''),run:run?String(run):null,sourceKey:sourceKey?String(sourceKey):null,identity,file,hash,rowIndex:i+1,errors,warnings,duplicate,valid:errors.length===0&&!duplicate,slo:c?sloAssessment(c,v):'未匹配'});if(!deferPrefix)checkResultPrefix(accepted.at(-1),s,c);}return reviewImportIdentities(quarantineConflictingPrefixes(accepted),s)}
function previewPercent(value) {
  if (!finite(value)) return '—';
  return Number((value*100).toPrecision(14))+'%';
}
function importPreview(s,stage){let a=stage.preview||[],summary=importActions(a);return `<section class="panel">${titlePanel('导入预览',`${esc(stage.file)} · ${a.length}行`)}<div class="panelbody">${stage.sheets?`<div class="field" style="max-width:350px"><label>选择XLSX结果页签</label><select data-sheet-select>${stage.sheets.map((z,i)=>`<option value="${i}" ${i===stage.sheetIndex?'selected':''}>${esc(z.name)}</option>`).join('')}</select></div>`:''}<div class="row" style="margin:12px 0">${pill('可导入 '+summary.n,'green')}${pill('重复 '+summary.duplicates)}${pill('异常 '+summary.errors,'amber')}<span>${summary.detail}${!summary.n?'，不新增结果':''}</span><span class="spacer"></span>${b6('取消导入','cancel-import')}${b6(summary.label,'commit-import','primary',a.some(x=>x.valid||x.prefixConflict||x.prefixVerified&&!x.errors.length)?'':'disabled')}</div><div class="tablewrap short"><table><thead><tr>${th('行号')}${th('Case / 运行名称')}${th('TTFT avg')}${th('TPOT avg')}${th('QPS')}${th('请求成功率')}${th('联合SLO达标率')}${th('实际缓存复用率')}${th('SLO初筛')}${th('检查状态')}${th('问题 / 提醒')}</tr></thead><tbody>${a.map(x=>`<tr><td>${x.rowIndex}</td><td>${esc(x.caseId)}<span class="muted">${esc(x.name)}</span></td><td>${fmt(x.values.ttft_avg,4)}</td><td>${fmt(x.values.tpot_avg,4)}</td><td>${fmt(x.values.qps,5)}</td><td>${previewPercent(x.values.success_rate)}</td><td>${previewPercent(x.values.joint_slo_rate)}</td><td>${previewPercent(x.values.actual_cache_rate)}</td><td>${esc(x.errors.length?'请先修正':x.slo||'—')}</td><td>${pill(x.errors.length?'异常':x.duplicate?'重复':'可导入',x.errors.length?'red':x.duplicate?'gray':'green')}</td><td class="wrap">${esc([...x.errors,...x.warnings].join('；')||'—')}</td></tr>`).join('')}</tbody></table></div></div></section>`}
function prepImport(s,file,rows,sheets=null,sheetIndex=0){let hash=stableHash(JSON.stringify(rows));importStage={suiteId:s.id,file,rows,sheets,sheetIndex,hash,preview:validateImport(s,rows,file,hash)};render()}
async function onResultFile(file){let s=suiteOf(selectedSuite);if(!file||!s)return;if(file.size>20e6){if(LAB_SHARED.named)window.labTeamWork.recordFailure(s,'size');toast('文件超过20MB，请拆分导入');return}try{let name=file.name,ext=name.split('.').pop().toLowerCase();if(ext==='xlsx'){let sheets=await parseXLSX(await file.arrayBuffer());let idx=sheets.findIndex(x=>{try{objectsFromMatrix(x.matrix);return true}catch(e){return false}});if(idx<0)throw Error('未找到包含关联字段的结果页签');prepImport(s,name,objectsFromMatrix(sheets[idx].matrix),sheets,idx)}else{let t=await file.text();prepImport(s,name,ext==='json'?parseJSONResults(t):parseCSV(t))}}catch(e){importStage=null;if(LAB_SHARED.named)window.labTeamWork.recordFailure(s,'format');toast('未导入。请检查文件是否可打开，使用含运行名称或用例编号的 XLSX、CSV 或 JSON 文件。');render()}}
function commitImport() {
  const s=suiteOf(selectedSuite), stage=importStage;
  if (!s || !stage || stage.suiteId !== s.id) return;
  const existing=stage.kind === 'existing';
  const preview=(existing ? lcExistingValidate : validateImport)(s,stage.rows,stage.file,stage.hash);
  const valid=preview.filter(row => row.valid);
  const issues=preview.filter(row => !row.valid);
  const verified=preview.filter(row => row.prefixVerified && !row.errors.length);
  if (!valid.length && !issues.some(row => row.prefixConflict) && !verified.length) {
    toast('没有有效结果可导入');
    return;
  }
  try {
    lcTransaction(() => {
      const id=uniqueId('IMP');
      for (const row of valid) {
        const record={
          id:uniqueId('RUN'),suiteId:s.id,name:row.name,caseId:row.caseId,externalRun:row.run,
          sourceKey:row.sourceKey,identity:row.identity,values:row.values,metricProvenance:row.metricProvenance,
          raw:row.raw,file:row.file,hash:row.hash,rowIndex:row.rowIndex,valid:true,slo:row.slo,
          note:'',validationWarnings:row.warnings.map(message=>({source:'import',severity:'warning',message})),importId:id,importedAt:isoNow(),published:false,
          ...resultRevisionFields105(s),prefix_ratio:row.prefix_ratio ?? null,
        };
        if (existing) {
          Object.assign(record,{publicationKind:'existing',baselineBinding:row.baselineBinding,
            baselineSource:row.baselineSource,baselineProcessAvailable:false});
        } else if (s.profile.mode === 'slo') {
          Object.assign(record,{publicationKind:'process',processSavedAt:isoNow()});
        } else {
          record.publicationKind='fixed';
        }
        DB.results.push(record);
      }
      DB.imports.push({
        id,suiteId:s.id,file:stage.file,hash:stage.hash,count:stage.rows.length,
        accepted:valid.length,rejected:preview.filter(row => row.errors.length).length,
        duplicates:preview.filter(row => row.duplicate && !row.errors.length).length,issues,at:isoNow(),
        ...(verified.length?{prefixVerifications:verified.map(row=>({identity:row.identity,version:s.version,prefix_ratio:row.prefix_ratio,raw:row.raw}))}:{}),
        ...(existing?{kind:'existing'}:{}),
      });
      if (existing && !LAB_SHARED.publicEntry) lcAudit('导入已有基线',[id],stage.file);
    });
    importStage=null;
    const conflicts=issues.filter(row => row.prefixConflict).length;
    toast('已新增 '+valid.length+' 条测试结果'+(conflicts?'，已保留 '+conflicts+' 条配置异常':'')+(verified.length?'，已保存 '+verified.length+' 条配置核实':''));
    render();
  } catch (error) {
    toast(error.message);
  }
}
function publishSelected(){let s=suiteOf(selectedSuite);if(!s)return;let a=resultsFor(s).filter(r=>r.valid&&!r.published&&!r.publicationDeleted&&(resultSelected.size===0||resultSelected.has(r.id)));if(!a.length){toast('没有可发布的结果');return}let source=a.filter(r=>r.sourceKey).length;openDrawer('确认发布测试结果',`${s.name} · ${a.length} 条有效Run`,note(`发布后模型性能基线可查询；其中 ${source} 条为已存在历史事实的关联，${a.length-source} 条为新事实。保留SLO未达标、缺证据等状态，不自动认定正式基线。`)+kv([['测试路径',routeText(s.route)],['测试套ID',s.id],['新增事实',a.length-source],['关联既有事实',source],['正式基线','不自动授予']]),b6('取消','close6')+b6('确认发布','publish-now','primary',`data-key="${esc(a.map(r=>r.id).join(','))}"`))}
function doPublish(ids){let s=suiteOf(selectedSuite);let a=DB.results.filter(r=>r.suiteId===s?.id&&r.valid&&!r.published&&!r.publicationDeleted&&ids.includes(r.id));if(!a.length)return;let rel=uniqueId('PUB');for(let r of a){r.published=true;r.publishedAt=isoNow();r.releaseId=rel}persist();updateHistory();resultSelected.clear();closeDrawer();toast(`发布${a.length}条Run；正式基线资格仍待验收`);render()}
// Shared performance table used by result workbench and model baseline.
const compactCols=[['path','测试路径'],['model','模型 / 量化'],['device','设备 / 卡数'],['version','引擎版本'],['scene','场景'],['product','产品组合'],['phase','测试方式'],['caseId','标准Case'],['seq','输入 / 输出','目标Token'],['prefix',PREFIX_LABEL],['execSlo','卡TTFT / 卡TPOT','s / ms'],['nc','请求数 / 并发','有结果时实测，否则待测'],['ttft','TTFT平均','ms'],['tpot','TPOT平均','ms'],['ttftp90','TTFT P90','ms'],['tpotp90','TPOT P90','ms'],['out','输出吞吐','Token/s'],['qps','QPS','req/s'],['status','数据状态']];
const fullCols=[['path','测试路径'],['model','模型 / 量化'],['device','设备 / 卡数'],['version','引擎版本'],['scene','场景'],['product','产品组合'],['phase','测试方式'],['caseId','标准Case'],['deploy','部署形态'],['instances','P / D实例'],['pcdc','P / D卡数'],['parallel','并行策略'],['context','上下文','Token'],['seq','输入 / 输出','目标Token'],['prefix',PREFIX_LABEL],['g','前缀数量'],['refSlo','标准SLO','TTFT(s) / TPOT(ms)'],['execSlo','本次评价目标','TTFT(s) / TPOT(ms)'],['strategy','测试方案'],['plannedNC','计划请求数 / 并发'],...METRICS8.map(m=>[m.runKey,m.label,m.unit]),['status','数据状态']];
let detailCols='compact',baselineCols='compact';
const pair=(x,y,d=4)=>`${fmt(x,d)} / ${fmt(y,d)}`;const ratePct=x=>finite(x)?(x*100).toFixed(2)+'%':'—';
// The table needs only these fields. Keep the expensive per-metric display
// formatting and link list in perfHistory for consumers of the full detail.
function historySummary8(r, run, row, prefixRun, prefixSuite, index) {
  const values = run?.values || {};
  return {
    caseId: r.__result ? (row?.case_id || r['负载映射Case']) + (row?.derived ? '（派生）' : '')
      : r['同显式SLO Case(排理论)'] || r['负载映射Case'],
    prefix: r['测试方式'] === '纯D' ? null : prefixRun
      ? resultPrefixRatio(prefixSuite, prefixRun, index) : explicitHistoricalPrefix(r),
    success: ratePct(values.success_rate), joint: ratePct(values.joint_slo_rate),
    cacheActual: ratePct(values.actual_cache_rate),
    status: run ? run.slo : historicalStatus8(r),
    source: run ? run.file : `${r['交付页签']} · ${r['交付行号']}`
  };
}
function historicalStatus8(r) {
  const fact = histFact(r);
  return isTheory(r) ? '理论计算' : fact?.['Run ID'] ? '人工确认实测 · 待正式验收' : fact ? '候选证据' : '历史参考';
}
function perfHistory(r){let f=histFact(r),p=r.__result?DB.results.find(x=>x.id===r.__result):null,s=p?suiteOf(p.suiteId):null,c=p?resultCase102(s,p):null,v=p?.values||{};let oldKey=`${r['交付页签']}:${r['交付行号']}`;let rm=rawMetrics8(r),extra8=Object.fromEntries(METRICS8.map(m=>[m.runKey,v[m.key]??rm[m.key]??null]));let links=DB.results.filter(x=>isBaselinePublished103(x)&&x.sourceKey===oldKey);
 const prefixRun=p||(links.length===1?links[0]:null), prefixSuite=prefixRun?suiteOf(prefixRun.suiteId):null;
 const summary = historySummary8(r, p, c, prefixRun, prefixSuite);
 return {key:r.__result||oldKey,...extra8,scene:r['场景'],product:s?.profile?.product_combination||actualProduct9(null,{sourceKey:oldKey}),strategy:s?s.profile.mode==='fixed'?'固定负载':'固定SLO':'历史策略待核',plannedNC:c?pair(c.data_num,c.concurrency,0):'—',actualIn:r['实测平均输入原值'],actualOut:r['实测平均输出原值'],req:r['总请求数'],maxc:r['最大并发'],history:r,kind:r.__result?'published':'history',path:routeLabel(r),model:r['模型原名'],quant:r['量化格式'],device:r['设备'],cards:r['卡数'],version:r['行级版本'],phase:r['测试方式'],caseId:summary.caseId,deploy:r['部署形态'],instances:r['部署形态']==='PD混部'?'不适用':pair(r['P实例'],r['D实例']),pcdc:r['部署形态']==='PD混部'?'不适用':pair(r['P卡'],r['D卡']),parallel:r['并行策略'],context:r['上下文长度'],seq:pair(r['名义输入Token'],r['匹配输出Token'],0),actual:pair(r['实测平均输入原值'],r['实测平均输出原值'],4),prefix:summary.prefix,g:c?.prefix_num,refSlo:c?pair(c.ref_ttft,c.ref_tpot):'—',execSlo:pair(r['卡TTFT(s)'],r['卡TPOT(ms)']),nc:pair(r['总请求数'],r['最大并发'],0),sysc:p?v.system_concurrency:f?.['X｜系统并发数'],rate:r['请求频率'],ttft:r['TTFT均值(ms)'],tpot:r['TPOT均值(ms)'],ttftp90:r['TTFT P90(ms)'],tpotp90:r['TPOT P90(ms)'],duration:p?v.e2e:f?.['AA｜E2E时间(s)'],in:r['输入吞吐'],out:r['输出吞吐'],total:r['E2E吞吐'],qps:r['QPS'],success:summary.success,joint:summary.joint,cacheActual:summary.cacheActual,status:summary.status,published:!!p||links.length>0,links:links.map(x=>x.suiteId),source:summary.source}}
function perfRun(s,c,r){let v=r?.values||{},display8=Object.fromEntries(METRICS8.map(m=>[m.runKey,v[m.key]==null?(!applicable8(c,m.key)?'不适用':null):m.unit==='%'?v[m.key]*100:v[m.key]])),ref=c.ref_ttft===null&&c.ref_tpot===null?'—':pair(c.ref_ttft,c.ref_tpot);return {key:r?.id||c.ecid,kind:'run',...display8,metricMeta:r?.metricProvenance||{},scene:actualScene9(s,c,r),product:actualProduct9(s,r),strategy:s.profile.mode==='fixed'?'固定负载':'固定SLO',plannedNC:pair(c.data_num,c.concurrency,0),run:r,caseId:c.case_id+(c.derived?'（派生）':''),name:c.name,phase:c.phase,path:routeText(s.route),model:s.profile.model,quant:s.profile.quant,device:s.profile.device,cards:s.profile.cards,version:s.profile.version,deploy:s.profile.deploy,instances:PdTopology.mixed(s.profile)?'不适用':pair(s.profile.p,s.profile.d),pcdc:PdTopology.mixed(s.profile)?'不适用':pair(s.profile.pcards,s.profile.dcards),parallel:s.profile.parallel,context:s.profile.context,seq:pair(c.input_len,c.output_len,0),actual:pair(v.actual_input,v.actual_output,4),prefix:r?resultPrefixRatio(s,r):frozenPrefixRatio(s,c),g:c.prefix_num,refSlo:ref,execSlo:sloPair8(c),nc:pair(v.total_req,v.max_concurrency,0),sysc:v.system_concurrency,rate:v.request_rate,ttft:v.ttft_avg,tpot:v.tpot_avg,ttftp90:v.ttft_p90,tpotp90:v.tpot_p90,duration:v.e2e,in:v.input_tps,out:v.output_tps,total:v.total_tps,qps:v.qps,...display8,status:r?r.slo:'待导入',published:r?.published,source:r?(LAB_SHARED.named?window.labTeamWork.actor(r.id,'import'):r.file):'设计参数',externalRun:r?.externalRun}}
function sloPair8(c){return (c.phase==='纯D'?'不适用':fmt(executionTarget(c,'ttft')))+' / '+(c.phase==='纯P'?'不适用':fmt(executionTarget(c,'tpot')))}
function perfCell(r,k){if(k==='prefix')return showPrefixRatio(r.prefix,r.phase);let mk=METRICS8.find(m=>m.runKey===k)?.key,meta=r.metricMeta?.[mk];if(meta?.type==='派生计算')return fmt(r[k],6)+`<span class="muted" title="${esc(meta.formula+'；'+meta.note)}">派生 / ${meta.denominator}${meta.denominatorType}</span>`;if(k==='model')return `<strong>${fmt(r.model)}</strong><span class="muted">${fmt(r.quant)}</span>`;if(k==='device')return `${fmt(r.device)}<span class="muted">${fmt(r.cards)} 卡</span>`;if(k==='caseId')return `${fmt(r.caseId)}${r.name?`<span class="muted">${esc(r.name)}</span>`:''}`;if(k==='path')return pill(r.path,r.path.startsWith('MA')?'blue':r.path.startsWith('昇腾')?'gray':'gray');if(k==='status')return `${pill(r.status,/超限|缺失|候选|待导入/.test(r.status)?'amber':'gray')}${r.published?'<span class="muted">已发布 / 关联</span>':''}`;return fmt(r[k],6)}
function perfTable(rows,{result=false,full=false,max='570px',empty='当前没有匹配记录'}={}){let cols=full?fullCols:compactCols;return `<div class="tablewrap" style="max-height:${max}"><table class="resulttable" style="min-width:${full?'4300px':'1950px'}"><thead><tr>${result?th(`<input type="checkbox" data-v6c="result-all" ${rows.filter(r=>canPublishRun103(r.run)).length&&rows.filter(r=>canPublishRun103(r.run)).every(r=>resultSelected.has(r.key))?'checked':''} aria-label="选中可发布结果">`):''}${cols.map(c=>th(c[1],c[2]||'').replace('<th ','<th data-t108-field="'+esc(c[0])+'" ')).join('')}${th('Run / 来源')}${th('操作')}</tr></thead><tbody>${rows.map(r=>`<tr data-t108-record="${esc(JSON.stringify(Object.fromEntries([...compactCols,...fullCols].map(([k])=>[k,r[k]??null]))))}">${result?`<td>${canPublishRun103(r.run)?checkBox('','result',r.key,resultSelected.has(r.key)):'—'}</td>`:''}${cols.map(([k])=>`<td data-t108-value="${esc(JSON.stringify(r[k]??null))}" ${k==='parallel'?'class="wrap"':''}>${perfCell(r,k)}</td>`).join('')}<td class="wrap">${r.externalRun?`<span class="mono-id">${esc(r.externalRun)}</span><br>`:''}${esc(r.source??'—')}${r.links?.length?`<span class="muted">关联 ${esc(r.links.join(', '))}</span>`:''}</td><td>${r.kind==='run'&&!r.run?'—':b6('详情 ›',r.kind==='history'?'hist6':'run6','action',`data-key="${esc(r.key)}"`)}</td></tr>`).join('')||`<tr><td colspan="${cols.length+2+(result?1:0)}" class="empty">${esc(empty)}</td></tr>`}</tbody></table></div>`}
function toggleColumns(which){let cur=which==='detail'?detailCols:baselineCols;return b6(cur==='compact'?'完整字段 ›':'核心指标','toggle-cols','',`data-key="${which}"`)}
function suiteDetailExports104(s){let v=validateRows(s.rows,suiteProfile(s)),ok=!v.errors.length&&!v.pending.length&&!s.reconstructed;let why=ok?'从冻结测试套导出，非当前草稿':'原始CONF未取得或执行字段未绑定/有误';return b6('导出 CONF','export-conf','',`data-key="${esc(s.id)}" title="${esc(why)}" ${ok?'':'disabled'}`)+b6('完整配置包 ZIP','export-package','',`data-key="${esc(s.id)}" title="${esc(why)}" ${ok?'':'disabled'}`);}
function renderResultDetail(){let s=suiteOf(selectedSuite);if(!s)return renderSuiteList('results');let rs=resultsFor(s),x=suiteState(s),list=[...s.rows.flatMap(c=>{let a=rs.filter(r=>!r.baselineBinding&&r.name===c.name);return a.length?a.map(r=>perfRun(s,c,r)):[perfRun(s,c,null)]}),...rs.filter(r=>r.baselineBinding).map(r=>perfRun(s,r.baselineBinding,r))];return head('测试套详情',esc(s.name),b6('返回测试套列表','back-results')+suiteDetailExports104(s)+b6('发布测试结果','publish','primary',rs.some(r=>canPublishRun103(r))?'':'disabled'),'TEST RESULTS / V1.0.9')+`<div class="scope"><span class="tag"><b>测试套</b>${s.id} · V${s.version}</span><span class="tag"><b>对比组</b>${esc(s.group)}</span><span class="tag"><b>路径</b>${routeText(s.route)}</span><span class="tag"><b>策略</b>${s.profile.mode==='fixed'?'固定负载':'固定SLO'}</span></div><div class="cards">${metric('设计用例',s.rows.length,'标准关联保留')}${metric('已覆盖用例',x.covered,'按有结果的运行用例统计',s.rows.length)}${metric('独立Run',x.runs,'重复测试逐次保留')}${metric('已发布Run',x.pub,'不自动授予正式基线')}</div><section class="panel">${titlePanel('测试结果导入',s.reconstructed?'历史重建测试套（原始CONF未取得）':'请选择属于此测试套的结果文件。') }<div class="panelbody"><div class="row" style="align-items:flex-start"><div class="filebox" style="flex:1;min-width:250px"><strong>选择导入测试结果</strong><div><input id="result-file" type="file" accept=".csv,.json,.xlsx,text/csv,application/json,application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"></div><small class="muted">CSV / JSON / XLSX（支持两行表头）· 最大20MB</small></div><div style="flex:1;min-width:230px"><div class="row">${b6('完整回填模板 XLSX','result-template-xlsx','primary')}${b6('完整回填模板 CSV','result-template')}${b6('下载C03/C11历史样例','sample-download')}</div><div class="helper">回填模板包含完整24项性能指标及单位，实测留空。优先使用唯一运行名称（name/runtime_name）；Case ID唯一时也可匹配。Run ID用于独立执行识别与去重。历史样例是已确认的真实3条数据，只允许昇腾对应配置。</div>${s.route==='ASCEND_NATIVE'?`<div class="row" style="margin-top:10px">${b6('预览导入3条历史实测','sample-import')}</div>`:''}</div></div></div></section>${importStage?.suiteId===s.id?importPreview(s,importStage):''}<section class="panel">${titlePanel('测试结果明细','与模型性能基线共用表头；空值表示待测/缺证据，不以0补齐。',`<div class="row">${toggleColumns('detail')}${b6('导出当前结果CSV','export-suite-results')}${b6('配置快照','suite-snapshot','',`data-key="${s.id}"`)}</div>`)}${perfTable(list,{result:true,full:detailCols==='full',empty:'当前测试套没有运行用例'})}<div class="footerrow"><span>选择 ${resultSelected.size} 条待发布Run；未选择时发布本套全部可发布Run。</span>${b6('发布选中 / 全部有效结果','publish','primary',rs.some(r=>canPublishRun103(r))?'':'disabled')}</div></section><section class="panel">${titlePanel('导入批次与发布记录','保留异常行及重复检测记录。')}<div class="tablewrap short"><table><thead><tr>${th('导入批次')}${th(LAB_SHARED.named?'导入人':'文件')}${th('总行数')}${th('有效 / 异常 / 重复')}${th('时间')}${th('操作')}</tr></thead><tbody>${DB.imports.filter(i=>i.suiteId===s.id).map(i=>`<tr><td>${i.id}</td><td>${esc(LAB_SHARED.named?window.labTeamWork.actor(i.id,'import'):i.file)}</td><td>${i.count}</td><td>${i.accepted} / ${i.rejected} / ${i.duplicates}</td><td>${esc(i.at)}</td><td>${b6('查看批次','import-log','action',`data-key="${i.id}"`)}</td></tr>`).join('')||'<tr><td colspan="6" class="empty">暂无导入批次</td></tr>'}</tbody></table></div></section>${note('发布仅表示有效事实可查询。是否满足正式SLO仍需请求级P90、实际缓存、联合达标率、成功率、重复与稳态等证据。模型性能基线不把理论值或待补项作为实测。')}`}
function runWarnings(run) {
  const items=Array.isArray(run.validationWarnings)?run.validationWarnings:[];
  if(!items.length)return '';
  return '<details><summary>导入校验提醒（'+items.length+'）</summary><ul>'+
    items.map(item=>'<li>'+esc(item?.message)+'</li>').join('')+'</ul></details>';
}
// Resolve the plan from the execution snapshot, never from today's catalog or measured values.
function runPlan(suite,run){
  const unknown=detail=>({detail});
  if(!suite||run.suiteId!==suite.id)return unknown('测试套关联待核');
  const groups=reportColumnGroups(run.raw);
  if(reportIdentityKeys.some(k=>groups.get(k)?.conflict))return unknown('结果报告中的关联字段冲突');
  const raw=run.raw||{},reported=baselineLoadText(lookup(raw,'suite_id')),path=baselineLoadText(lookup(raw,'profile_route'));
  if((reported&&reported!==suite.id)||(path&&path!==suite.route&&path!==routeText(suite.route)))
    return unknown('结果报告与测试套或路径冲突');
  const snapshots=[suite,...(suite.revisions||[]).map(rev=>rev.snapshot)];
  const config=baselineReadConfig(suite,run,snapshots,new Map());
  if(!config.snapshot)return config;
  // A separately reported baseline can carry measured N/C copied into its binding.
  // Only an original execution with its own unique name identifies planned N/C.
  if(baselineBinding103(run)){
    const linked=config.row.linkedExecutionName;
    const matches=config.snapshot.rows.filter(row=>linked===run.name&&row.name===linked&&row.case_id===run.caseId);
    if(matches.length!==1)return unknown('已有基线未关联唯一执行计划');
    return {...config,row:matches[0]};
  }
  return config;
}

function runComparison(config,run,phase){
  const row=config.row, raw=run.raw||{}, v=run.values||{};
  const groups=reportColumnGroups(raw);
  function reported(key){
    const g=groups.get(key),saved=v[key],value=g?.value;
    const na=value==='不适用';
    const issue=g?.conflict||(!na&&g&&(!finite(value)||value<0||
      (key==='prefix_num'&&!Number.isSafeInteger(value))||(key==='actual_prefix_ratio'&&value>1)))||
      (g&&finite(saved)&&saved!==value);
    return [saved??value,issue,na&&!issue];
  }
  const fields=[
    ['输入长度 (Token)',row?.input_len,...reported('actual_input')],
    ['输出长度 (Token)',row?.output_len,...reported('actual_output')],
    ['公共前缀比例 (0–1)',row?frozenPrefixRatio(config.snapshot,row):null,...reported('actual_prefix_ratio'),phase==='纯D'],
    ['前缀数量 (组)',row?.prefix_num,...reported('prefix_num')],
    ['请求速率 (req/s)',row?.request_rate,...reported('request_rate')],
    ['请求数',row?.data_num,...reported('total_req')],
    ['最大并发',row?.concurrency,...reported('max_concurrency')]
  ];
  const number=n=>n.toLocaleString('en-US',{maximumSignificantDigits:15});
  const rows=fields.map(([label,plan,actual,issue,noResult,na])=>{
    const known=finite(plan)&&plan>=0, measured=finite(actual)&&actual>=0;
    const planText=na?'不适用':known?number(plan):'待核';
    const resultText=na||noResult?'不适用':issue?'待核':measured?number(actual):'—';
    let diff='—',style='';
    if(!na&&!noResult&&!issue&&known&&measured){
      const delta=actual-plan;
      style=delta===0?'same':'changed';
      const pct=delta/plan*100;
      if(delta===0)diff='一致';
      else if(plan===0||!finite(pct))diff=(delta>0?'+':'')+number(delta);
      else if(Math.abs(pct)<.01)diff=(delta>0?'增加':'减少')+'不足 0.01%';
      else diff=(delta>0?'+':'−')+Math.abs(pct).toFixed(2)+'%';
    }
    return `<tr><th scope="row">${label}</th><td>${planText}</td><td>${resultText}</td><td class="${style}">${esc(diff)}</td></tr>`;
  }).join('');
  const version=row?'冻结配置 V'+config.snapshot.version:'计划待核 · '+config.detail;
  return `<section class="run-comparison"><div class="sectiontitle"><h3>计划与实测对照</h3><span>${esc(version)}</span></div>
    <div class="run-table-scroll"><table data-t108-static aria-label="计划与实测对照">
    <thead><tr><th>配置项</th><th>计划值</th><th>报告值</th><th>偏差</th></tr></thead><tbody>${rows}</tbody></table></div>
    <p class="muted">输入、输出按实测平均值对照。偏差 =（报告值 − 计划值）÷ 计划值，计划为 0 时显示差值。缺失显示 —，数据冲突标为待核。请求速率与 QPS 分开记录。</p></section>`;
}

function showRun(id,context){
  const r=DB.results.find(x=>x.id===id);
  if(!r)return;
  const s=suiteOf(r.suiteId);
  if(!s)return;
  const plan=runPlan(s,r), frozen=plan.snapshot;
  const columns=reportColumnGroups(r.raw);
  const c=baselineBinding103(r)||plan.row;
  const p=frozen?.profile||{},phase=c?.phase||r.raw?.phase||r.raw?.['测试方式'];
  const summary=context?v7runChartSummary(context.chart,context.point):'';
  const deployment=[['模型 / 软件版本',[p.model,p.version].filter(Boolean).join(' · ')],['硬件 / 部署形态',[p.device,p.deploy].filter(Boolean).join(' · ')],
    ['总卡数',p.cards],['P / D 实例数',PdTopology.mixed(p)?'不适用':(p.p??'—')+' / '+(p.d??'—')],['P / D 卡数',PdTopology.mixed(p)?'不适用':(p.pcards??'—')+' / '+(p.dcards??'—')],
    ['并行策略',p.parallel],['量化格式',p.quant]];
  const source=[['测试套编号',s.id],['执行用例编号',c?.ecid],['系统测试记录编号',r.id],['现场运行编号（Run ID）',r.externalRun||'未提供'],
    ['标准用例编号',r.caseId],['场景',actualScene9(frozen||s,c,r)],['产品组合',actualProduct9(frozen||s,r)||'未配置'],['测试阶段',phase]];
  const evidence=[...(LAB_SHARED.named?[['导入人',window.labTeamWork.actor(r.id,'import')]]:[]),['原始文件',r.file],['数据行序号',r.rowIndex],['历史来源键',r.sourceKey],['导入批次',r.importId],['发布批次',r.releaseId],
    ['配置版本',r.configVersion],['配置指纹',r.configFingerprint],[Array.isArray(r.validationWarnings)?'备注':'历史原文（可能包含校验提醒）',r.note],
    ['升级前SLO状态',r.legacySlo],['SLO重评版本',r.sloReevaluatedBy]];
  const identity=`${r.caseId} · ${r.externalRun||r.id}`;
  const compareTitle=context?.point.detail.header && context.point.detail.heading;
  openDrawer(compareTitle||identity,`${compareTitle?identity+' · ':''}${s.name||''} / ${r.file||''}`,
    `${summary}<div class="row">${pill(routeText(s.route),'blue')}${pill(lcPubLabel(r),r.published?'green':'gray')}${pill(r.slo,'amber')}</div>
    <div class="sectiontitle"><h3>记录来源</h3></div>${kv(source)}
    ${runComparison(plan,r,phase)}${runBindingNotice(r)}${runWarnings(r)}
    ${maxRunVerification(frozen,c,r)}
    <details class="run-deployment"><summary>部署配置</summary>${kv(deployment)}</details>
    <div class="sectiontitle"><h3>结果指标（原单位保留）</h3></div>${kv(METRICS8.map(m=>[m.header,columns.get(m.key)?.conflict?'待核':metricDisplay8(r,m,c)]))}
    ${c&&typeof fixedEvaluationView104==='function'?fixedEvaluationView104(frozen||s,c,r):''}
    <details><summary>技术详情与原始记录</summary>${kv(evidence)}
      <div class="sectiontitle"><h3>指标来源与计算依据</h3></div>
      ${kv(Object.entries(r.metricProvenance||{}).map(([k,x])=>[M8[k]?.header||k,[x.type,x.field,x.formula,x.note].filter(Boolean).join(' · ')]))}
      <div class="sectiontitle"><h3>原始导入字段</h3></div>${kv(Object.entries(r.raw||{}))}
    </details>`,b6('关闭','close6'));
  $('drawerbody').scrollTop=0;
}

function showHist6(k){if(!BASE_HISTORY_KEYS.has(k)){showRun(k);return}const run=uniqueChartRun(k);if(run){showRun(run.id);return}showHistory(k);let links=DB.results.filter(r=>isBaselinePublished103(r)&&r.sourceKey===k);if(links.length)$('drawerbody').insertAdjacentHTML('afterbegin',note('已关联发布测试套：'+links.map(r=>esc(r.suiteId)+' / '+esc(r.externalRun)).join('；')+'。原始历史事实未复制。'))}
function drawSuite(s){openDrawer(s.name,s.id+' / '+s.group,`${kv([['标准测试套',s.standard],['标准版本',s.standardVersion],['来源测试套',s.copyOf],['路径',routeText(s.route)],['配置版本',s.version],['创建时间（北京时间）',createdTime9(s.created)],['原始创建时间（UTC）',s.created],['时间口径',s.reconstructed?'记录导入时间，原测试时间未知':'实际测试套生成时间'],['配置状态',s.reconstructed?'历史重建；原始配置与测试方法未完全确认':'测试套生成时的配置'],['模式',s.reconstructed?'原始测试方法未确认':s.profile.mode==='fixed'?'固定负载':'固定SLO'],['模型',s.profile.model],['量化',s.profile.quant],['设备',s.profile.device],['产品组合',s.profile.product_combination||'未配置'],['引擎版本',s.profile.version]])}${frozenConfigSummary(s)}<div class="sectiontitle"><h3>运行用例</h3></div><div class="tablewrap"><table><thead><tr><th>Case</th><th>name</th><th>场景</th><th>N / C / R</th><th>压力来源</th><th>卡TTFT(s)</th><th>卡TPOT(ms)</th><th>${PREFIX_LABEL}</th><th>测试方案</th></tr></thead><tbody>${s.rows.map(r=>`<tr><td>${esc(r.case_id)}</td><td>${esc(r.name)}</td><td>${esc(scene9(s.profile,r))}</td><td>${esc(pressureText(r))}</td><td>${pressureLabel(r)}</td><td>${r.phase==='纯D'?'不适用':fmt(executionTarget(r,'ttft'))}</td><td>${r.phase==='纯P'?'不适用':fmt(executionTarget(r,'tpot'))}</td><td>${showPrefixRatio(frozenPrefixRatio(s,r),r.phase)}</td><td>${s.profile.mode==='fixed'?'固定负载':'固定SLO'}</td></tr>`).join('')}</tbody></table></div>${issueList(validateRows(s.rows,suiteProfile(s)))}`,b6('关闭','close6')+b6('复制为新测试套','clone-suite','',`data-key="${s.id}"`)+b6('进入结果工作台','goto-suite','primary',`data-key="${s.id}"`))}
function reconstructHistorical(){if(!LC_ADMIN||lcAdminTab!=='review'){toast('历史迁移仅在管理员控制台的数据管理入口操作');return}let existing=DB.suites.find(s=>s.reconstructed);if(existing){toast('历史重建套已存在：'+existing.id+'；请在测试套与结果中查看。');return}let evidence=sampleHistoryRows().filter(r=>['C03','C11'].includes(r.case_id));if(!evidence.length){toast('当前安装包没有可核验历史证据');return}if(!confirm('已核验 C03/C11 历史来源 '+evidence.length+' 条。确认重建 1 个测试套？本次不会导入 Run 或发布基线。'))return;let created;try{lcTransaction(()=>{let current=W;W=historicalDesignDraft(V41,['C03','C11']);W.mode='fixed';W.product_combination='双机灵衢';W.paths=['ASCEND_NATIVE'];W.rows=expandedUnified().map(c=>pressureStamp(mkrow(c),'historical'));let id=uniqueId('TS'),group=uniqueId('CG'),p=profileFromDraft();let rows=W.rows.map((r,i)=>({...r,seed:null,dp:null,repeat:null,prefix_test:null,enable_think:null,dataset_type:null,prefix_ratio:null,prefix_num:null,request_rate:null,origin:'仅根据已确认历史记录重建；原始执行控制未知',ecid:id+'-EC-'+String(i+1).padStart(3,'0'),searchGroup:r.scanKey?(r.inheritGroup||id+'-SG-'+r.scanKey):undefined}));let s={id,name:'历史归集_DSV4.1F_A3_032RC1_C03-C11_昇腾',version:'1.0',group,route:'ASCEND_NATIVE',standard:'Unified',standardVersion:'V0.4',profile:p,created:isoNow(),exported:false,copyOf:null,rows,reconstructed:true};DB.suites.push(s);created=id;W=current;});render();toast('已重建 '+created+'；请在正常工作台的测试套与结果中核对并导入历史证据。')}catch(e){toast(e.message);}}
function matrixRuns(r,path){return DB.results.filter(x=>{let s=suiteOf(x.suiteId),c=resultCase102(s,x);return x.published&&s?.route===path&&s.profile.model===r['模型']&&s.profile.device==='Atlas 800I A3'&&s.profile.version==='0.32.0.RC1'&&x.caseId===r['Case ID']&&!c?.derived})}
function renderMatrix6(){let rows=matrixRows(),scope=catalogMatrix().filter(r=>!S.model||r['模型']===S.model),c=counts(scope),m=scope.filter(r=>matrixRuns(r,'MA_SERVICE').length>0).length,n=scope.filter(r=>matrixRuns(r,'ASCEND_NATIVE').some(x=>!x.sourceKey)).length;return head('双路径补测工作台','标准Case为稳定入口：选择待补项，直接进入测试设计。历史映射和新发布结果分别展示。',button('导出当前矩阵','export-matrix')+b6('进入测试设计','matrix-design','primary'),'CASE BASELINE / V1.0.9')+`<div class="cards">${metric('昇腾已确认',c.confirmed,`${c.runs}条人工确认历史实测`,scope.length)}${metric('昇腾历史候选',c.candidate,'待核实际机制',scope.length)}${metric('昇腾缺同SLO',c.missing,'新发布结果另行登记；不自动补齐同SLO',scope.length)}${metric('MA有发布结果',m,`其余 ${scope.length-m} 个位置待补或未发布`,scope.length)}</div>${note('当前首批范围：A3 / 0.32.0.RC1 / V4与V4.1。新发布结果只表示有数据，不替代同SLO或正式基线验收。')}<section class="panel">${titlePanel('双路径覆盖矩阵',`当前 ${rows.length} 个模型×评价点；已选 ${S.selected.size} 项`)}<div class="toolbar">${sel('模型','model',modelOpts,S.model)}${sel('测试方式','mode',modeOpts,S.mode)}${sel('优先级','priority',priorityOpts,S.priority)}${sel('昇腾历史状态','status',statusOpts,S.status)}${search('Case / Token','q',S.q)}${button('重置','reset-matrix')}${button('清空选择','clear-selected')}</div><div class="tablewrap"><table style="min-width:1100px"><thead><tr>${th('<input type="checkbox" data-action="select-all" '+(rows.length&&rows.every(r=>S.selected.has(rowKey(r)))?'checked':'')+' aria-label="选择当前矩阵">')}${th('评价点')}${th('模型')}${th('测试方式')}${th('输入 / 输出')}${th(PREFIX_LABEL)}${th('参考SLO TTFT(s)/TPOT(ms)')}${th('昇腾历史')}${th('昇腾新发布')}${th('MA发布结果')}${th('对比')}</tr></thead><tbody>${rows.map(r=>{let k=rowKey(r),ar=matrixRuns(r,'ASCEND_NATIVE').filter(x=>!x.sourceKey).length,mr=matrixRuns(r,'MA_SERVICE').length;return `<tr><td><input type="checkbox" data-key="${esc(k)}" ${S.selected.has(k)?'checked':''}></td><td><button class="action" data-action="matrix-detail" data-key="${esc(k)}">${r['Case ID']}</button><span class="muted">${r['优先级']}</span></td><td>${esc(r['模型'])}</td><td>${r['测试方式']}</td><td>${pair(r['输入Token'],r['输出Token'],0)}</td><td>${showPrefixRatio(r[PREFIX_LABEL],r['测试方式'])}</td><td>${pair(r['TTFT(s)'],r['TPOT(ms)'])}</td><td>${badgeStatus(r)}<span class="muted">${r['人工确认测试数']} 确认 / ${r['同SLO候选记录数']} 同SLO</span></td><td>${ar?pill(ar+'条 · 待验收','blue'):'—'}</td><td>${mr?pill(mr+'条 · 待验收','blue'):pill('待补','amber')}</td><td><button class="action" data-action="compare-row" data-key="${esc(k)}">对照 ›</button></td></tr>`}).join('')||'<tr><td colspan="11" class="empty">无匹配记录</td></tr>'}</tbody></table></div><div class="footerrow">${n}个评价位置有新增昇腾发布结果。双路径选择可进入测试设计工作台。<div class="row">${b6('进入测试设计','matrix-design','primary')}${button('导出任务草案','plan')}</div></div></section>`}
function designFromMatrix(rows){if(!rows.length){toast('请选择评价点');return}let models=[...new Set(rows.map(r=>r['模型']))];if(models.length>1){toast('一个测试套绑定一个模型，请先按模型筛选后再选择');return}W=historicalDesignDraft(models[0],[...new Set(rows.map(r=>r['Case ID']))]);saveDraft();closeDrawer();go('design')}
function renderCases6(){let original=renderCases();return original+`<section class="panel">${titlePanel('既有标准测试套','来源配置 '+LEG.length+' 条，保留原始参数。')}<div class="panelbody suitecards">${SUITES.slice(1).map(([id,n,c,d])=>b6(`<b>${n} <em>${c}</em></b><small>${d}</small><span class="muted">进入测试设计 ›</span>`,'start-standard','suitepick',`data-key="${id}"`)).join('')}</div></section>`}
function filteredHistory6(){let h=S.history;return D.history.filter(r=>(!h.route||routeOf(r)===h.route)&&(!h.version||String(r['行级版本'])===h.version)&&(!h.device||r['设备']===h.device)&&(!h.model||r['模型原名']===h.model)&&(!h.mode||r['测试方式']===h.mode)&&(!h.nature||(h.nature==='theory'?isTheory(r):h.nature==='confirmed'?histFact(r)?.['Run ID']:h.nature==='published'?!!r.__result||DB.results.some(x=>x.published&&x.sourceKey===`${r['交付页签']}:${r['交付行号']}`):h.nature==='candidate'?histFact(r)&&!histFact(r)['Run ID']:!isTheory(r)))&&(!h.case||String(r['同显式SLO Case(排理论)']||r['负载映射Case']||'').split(/[,，;；\s]+/).includes(h.case))&&(!h.q||[r['模型原名'],r['交付页签'],r['交付行号'],r['负载映射Case'],r['量化格式'],r.__suite].join(' ').toLowerCase().includes(h.q.toLowerCase())))}
function renderHistory6(){let h=S.history,rs=filteredHistory6(),pages=Math.max(1,Math.ceil(rs.length/20));h.page=Math.max(1,Math.min(h.page,pages));let page=rs.slice((h.page-1)*20,h.page*20);let opts=k=>[['','全部'],...uniq(D.history,k).map(String)];return head('基线查询','性能基线查询与测试结果工作台共享字段；保留原始数据、候选证据与已发布结果。',b6('导出筛选结果','history-export'),'MODEL PERFORMANCE / V1.0.9')+`<section class="panel">${titlePanel('模型性能基线数据',`命中 ${rs.length} / ${D.history.length} 条 · ${BASE_HISTORY.length}条原始历史 + ${D.history.length-BASE_HISTORY.length}条新发布事实`,toggleColumns('baseline'))}<div class="toolbar">${sel('测试路径','h.route',routeOpts,h.route)}${sel('引擎版本','h.version',opts('行级版本'),h.version)}${sel('设备','h.device',opts('设备'),h.device)}${sel('模型','h.model',opts('模型原名'),h.model)}${sel('测试方式','h.mode',modeOpts,h.mode)}${sel('数据性质','h.nature',[['','全部'],['confirmed','人工确认历史实测'],['published','工作台已发布'],['candidate','R3B候选'],['theory','理论数据'],['non','非显式理论']],h.nature)}${sel('Case','h.case',[['','全部'],...catalogCases(true).map(c=>c['Case ID'])],h.case)}${search('模型 / 页签 / 行号 / 测试套','h.q',h.q)}${b6('重置','history-reset')}</div>${perfTable(page.map(perfHistory),{full:baselineCols==='full'})}<div class="footerrow"><span>第 ${h.page} / ${pages} 页 · ${rs.length}条</span><div class="row">${b6('上一页','h-prev','',h.page===1?'disabled':'')}${b6('下一页','h-next','',h.page===pages?'disabled':'')}</div></div></section>`+note('路径过滤按已确认入口及用户选择测试套的发布记录；未核实入口的历史数据保留“历史入口待核”分类。未取得原平台参考图片，本页暂沿用V0.5查询框架，不宣称页面级复刻。')}
function renderCompare6(){let model=S.compareModel,id=S.compareCase,c=catalogCase(id);if(!HISTORICAL_MODELS.includes(model))return head('同 Case 双路径对比','当前模型超出此专项范围。请返回基线对比。');let all=visibleHistory9(typeof B7==='undefined'?'published':B7.scope).filter(r=>r['模型原名']===model&&r['设备']==='Atlas 800I A3'&&r['行级版本']==='0.32.0.RC1'&&(r.__result?r['负载映射Case']===id:BASE_FACTS.some(f=>f['Case ID']===id&&f['源页签']===r['交付页签']&&f['源行']===r['交付行号']))&&compareMethod9(r)===S.strategy);let na=all.filter(r=>routeOf(r)==='ASCEND_NATIVE'),ma=all.filter(r=>routeOf(r)==='MA_SERVICE');return head('同 Case 双路径对比','适用于原双模型、A3 和 0.32.0.RC1。跨模型、设备及版本的记录可在基线对比中查看。',b6('以当前Case进入测试设计','compare-design','primary'),'MODEL PERFORMANCE / V1.0.9')+`<section class="panel"><div class="toolbar">${sel('模型','compareModel',HISTORICAL_MODELS,model)}${sel('标准评价点','compareCase',catalogCases(true).map(c=>[c['Case ID'],`${c['Case ID']} · ${c['测试方式']} · ${c['基础负载ID']}`]),id)}<div class="field"><label>对比策略</label><div class="seg"><button class="${S.strategy==='fixed'?'on':''}" data-action="strategy" data-key="fixed">固定负载</button><button class="${S.strategy==='slo_final'?'on':''}" data-action="strategy" data-key="slo_final">自主摸高最终基线</button><button data-action="strategy" data-key="slo_external">已有摸高基线</button></div></div></div><div class="panelbody">${kv([['标准Case',id+' / '+c['测试方式']],['输入 / 输出',pair(c['输入Token'],c['实际输出目标'],0)],['参考TTFT(s) / TPOT(ms)',pair(c['TTFT上限(s)'],c['TPOT上限(ms)'])],[PREFIX_LABEL,showPrefixRatio(c.prefix_ratio,c['测试方式'])]])}</div></section><div class="split"><section class="panel">${titlePanel('路径 A · 昇腾', 'A3 / 0.32.0.RC1',pill(na.length+'条记录','blue'))}<div class="panelbody">${na.length?kv([['已确认 / 发布记录',na.length],['QPS原值',na.map(r=>fmt(r['QPS'],5)).join('；')],['TTFT平均(ms)',na.map(r=>fmt(r['TTFT均值(ms)'],4)).join('；')],['TPOT平均(ms)',na.map(r=>fmt(r['TPOT均值(ms)'],4)).join('；')]]):'<div class="empty">暂无已确认昇腾结果</div>'}</div></section><section class="panel">${titlePanel('路径 B · MA','A3 / 0.32.0.RC1',pill(ma.length?'已发布结果':'待补',ma.length?'blue':'amber'))}<div class="panelbody">${ma.length?kv([['已发布结果',ma.length],['QPS原值',ma.map(r=>fmt(r['QPS'],5)).join('；')],['TTFT平均(ms)',ma.map(r=>fmt(r['TTFT均值(ms)'],4)).join('；')],['TPOT平均(ms)',ma.map(r=>fmt(r['TPOT均值(ms)'],4)).join('；')]]):'<div class="empty"><h3>等待 MA 实测结果</h3>未取得数据，不填0、不计算差值。</div>'}</div></section></div><section class="panel">${titlePanel('独立测试结果对照','仅统一基线表及所选测试方法',toggleColumns('baseline'))}${perfTable(all.map(perfHistory),{full:baselineCols==='full',empty:'暂无同一Case的数据'})}</section>${note('<b>比较资格：</b>即使两条路径均有记录，本版也不自动计算严格性能提升率；需确认固定负载/固定SLO执行策略、量化、环境、数据构造、P90、门禁及可比性。派生用例仅作来源关联。','warning')}`}
function renderOverview6(){let gs=groups(D.history,'行级版本'),hw=groups(D.history,'设备'),rts=[['昇腾已确认 / 发布',D.history.filter(r=>routeOf(r)==='ASCEND_NATIVE').length],['MA已发布',D.history.filter(r=>routeOf(r)==='MA_SERVICE').length],['历史入口待核',D.history.filter(r=>routeOf(r)==='UNKNOWN').length]];return head('模型性能数据总览','统一事实库：原始历史记录与工作台发布结果共享查询；路径状态独立。',b6('查询全部记录','all-perf','primary'),'MODEL PERFORMANCE / V1.0.9')+`<div class="cards">${metric('原始历史事实',BASE_HISTORY.length,'V1.2 · 9个业务页签')}${metric('新增发布事实',D.history.length-BASE_HISTORY.length,'排除既有历史事实的重复链接')}${metric('实际测试套',DB.suites.length,'本地配置快照')}${metric('正式基线',0,'需R2完整验收')}</div><div class="split"><section class="panel">${titlePanel('按版本统计')}<div class="panelbody">${gs.map(([k,v])=>chart(k,v.length,D.history.length)).join('')}</div></section><section class="panel">${titlePanel('按测试路径统计')}<div class="panelbody">${rts.map(([k,n])=>chart(k,n,D.history.length)).join('')}</div></section></div><section class="panel">${titlePanel('按设备统计')}<div class="panelbody">${hw.map(([k,v])=>chart(k,v.length,D.history.length)).join('')}</div></section>`+note('路径未确认的历史记录没有被自动标注为昇腾原生已确认。正式原平台复刻待原始截图。')}
function renderSummary6(key){let rows=D.history.filter(r=>(!S.summaryModel||r['模型原名']===S.summaryModel)&&(!S.summaryRoute||routeOf(r)===S.summaryRoute)),gs=groups(rows,key);return head(key==='设备'?'硬件分析':'版本分析','展示覆盖分布、原始事实与已发布记录；不将未经配对的结果作为性能收益排名。','', 'MODEL PERFORMANCE / V1.0.9')+`<section class="panel">${titlePanel('记录覆盖概览',`${rows.length}条记录`)}<div class="toolbar">${sel('模型','summaryModel',[['','全部模型'],...uniq(D.history,'模型原名')],S.summaryModel)}${sel('测试路径','summaryRoute',routeOpts,S.summaryRoute)}</div><div class="panelbody">${gs.map(([k,v])=>chart(k,v.length,rows.length)).join('')}</div></section><section class="panel">${titlePanel('分组明细')}<div class="tablewrap"><table><thead><tr><th>${key}</th><th>记录数</th><th>模型数</th><th>昇腾已确认/发布</th><th>MA已发布</th><th>入口待核</th><th>操作</th></tr></thead><tbody>${gs.map(([k,v])=>`<tr><td><b>${esc(k)}</b></td><td>${v.length}</td><td>${uniq(v,'模型原名').length}</td><td>${v.filter(r=>routeOf(r)==='ASCEND_NATIVE').length}</td><td>${v.filter(r=>routeOf(r)==='MA_SERVICE').length}</td><td>${v.filter(r=>routeOf(r)==='UNKNOWN').length}</td><td>${b6('查询 ›','summary6','action',`data-key="${esc(k)}" data-dimension="${key==='设备'?'device':'version'}"`)}</td></tr>`).join('')}</tbody></table></div></section>`}
function renderFeatures6(){let fs=D.history.filter(r=>(!S.featureRoute||routeOf(r)===S.featureRoute)&&(!S.featureQ||[r['模型原名'],r['并行策略'],r['交付页签'],r['交付行号']].join(' ').toLowerCase().includes(S.featureQ.toLowerCase()))&&(histFact(r)||r.__result));return head('配置明细','已有A3证据和发布结果的已知配置快照；未取得的引擎参数和特性开关不猜测。','', 'MODEL PERFORMANCE / V1.0.9')+`<section class="panel">${titlePanel('配置明细')}<div class="toolbar">${sel('测试路径','featureRoute',routeOpts,S.featureRoute)}${search('模型 / 并行策略 / 源行','featureQ',S.featureQ)}</div>${perfTable(fs.map(perfHistory),{full:true})}</section>`}
function renderReview6(){return head('系统说明与数据管理','查看数据来源、指标定义和工作区备份。',b6('备份工作区','backup')+b6('恢复备份','restore'),'SYSTEM')+`<div class="reviewgrid">${[['标准用例','可从标准负载设计测试。原有来源配置 '+LEG.length+' 条。'],
['测试设计','先保存配置，再按测试路径导出 14 列 CONF 和配套文件。请在实际环境执行。'],
['测试结果','可导入 CSV、JSON 和 XLSX。发布后，同一工况仅保留一条当前基线。'],
['性能分析','选择用于分析的结果不会改变基线。摸高过程记录不自动成为最终基线。']]
.map(([t,d])=>`<div class="reviewcard"><h3>${t}</h3><p>${d}</p></div>`).join('')}</div>
<section class="panel"><div class="panelbody">${kv([['数据保存',LAB_SHARED.mode?'当前共享工作区':'当前浏览器工作区'],['来源配置',LEG_SRC],['历史性能记录',D.history.length+' 条，须核对并发布后才进入基线'],['配置来源',D.sources.design],['结果来源',D.sources.source]])}
<p>恢复工作区会影响现有记录。请先备份当前工作区，确认备份来源和时间后操作。运营数据需单独备份。</p></div></section><section class="panel">${titlePanel('统一指标字典 · 24项','结果回填、导入、显示及发布共用')}<div class="tablewrap"><table><thead><tr><th>字段ID</th><th>指标及单位</th><th>定义</th><th>来源</th></tr></thead><tbody>${METRICS8.map(m=>`<tr><td>${esc(m.key)}</td><td>${esc(m.header)}</td><td class="wrap">${esc(m.definition)}</td><td>${esc(m.source)}</td></tr>`).join('')}</tbody></table></div></section>`}
function render6(){labSelectNav(S.view==='resultDetail'?'results':S.view);let l=labels[S.view]||labels.design;$('crumb').innerHTML=`${l[0]} <span style="padding:0 7px;color:#a2afbd">/</span> <strong>${l[1]}</strong>`;let f={matrix:renderMatrix6,cases:renderCases6,rules:renderRules,design:renderDesign,suites:()=>renderSuiteList('suites'),results:()=>renderSuiteList('results'),resultDetail:renderResultDetail,overview:renderOverview6,history:renderHistory6,compare:renderCompare6,versions:()=>renderSummary6('行级版本'),hardware:()=>renderSummary6('设备'),features:renderFeatures6,review:renderReview6};$('content').innerHTML=(f[S.view]||f.design)()}
render=render6;
function resetHistory(){Object.assign(S.history,{route:'',version:'',device:'',model:'',mode:'',nature:'',case:'',q:'',page:1})}
function editValue(el){let r=W.rows.find(x=>x.uid===Number(el.dataset.id)),k=el.dataset.edit;if(!r)return;let v=el.value===''?null:el.type==='number'?Number(el.value):['prefix_test','enable_think'].includes(k)?el.value==='true':el.value;if(['input_len','output_len','prefix_ratio','prefix_num','dataset_type','prefix_test','ttft','tpot'].includes(k)&&r[k]!==v)r.derived=true;
  noteDraftEdits(r,{[k]:v});
  notePressureEdit(r,{[k]:v});
  noteTargetChanges(r,{[k]:v});
  r[k]=v;W.confirmed=false;W.generated=[];
  if(k==='ttft'||k==='tpot'){
    el.classList.toggle('missing',v==null&&W.mode==='slo');
    el.placeholder=W.mode==='slo'?'待填写':'未标定';
    const scene=el.closest('tr')?.querySelector('[data-scenario]');
    if(scene)scene.textContent=scene9(W,r);
  }
  if(pressureKeys.includes(k)){
    const tr=el.closest('tr');
    if(tr){
      tr.querySelector('[data-pressure-label]').innerHTML=pressureLabel(r);
      tr.querySelector('[data-row-origin]').textContent=r.origin || '';
    }
  }
}
function structuralDraftField(key){
  return (/^(search|scan)/.test(key)&&key!=='scanConfirmRepeat')||key==='legacyTTFT'||
    ['maxSequenceMinN','maxSequenceFactor','maxSequenceRateCap','maxSequenceRateSeconds'].includes(key);
}

function updateField(el){
  const key=el.dataset.w;
  if(!key||W.generated.length)return;
  const value=el.type==='number'?nval(el.value):el.value;
  if(W[key]===value)return;
  const capacityField=['context','maxSequenceNativeContext','maxSequenceMAContext','maxSequenceScope','maxSequenceReserve','dMechanism'].includes(key);
  const changes={[key]:value};
  if(W.maxSequenceKVConfirmed&&capacityField)changes.maxSequenceKVConfirmed='';
  const affectsLength=capacityField&&key!=='dMechanism'&&W.rows.some(isMaxRow106);
  if(structuralDraftField(key)||affectsLength){
    if(!stagePlan(changes)){el.value=W[key]??el.defaultValue??'';return;}
  }else if(PdTopology.affects(key)){
    if(key==='deploy'&&value!=='PD分离'&&!W.catalogAncestor&&W.parallel===legacyDraftTemplate().parallel)
      W.parallel='';
    PdTopology.change(W,key,value);
    invalidateDraftConfirmation();
    if(W.maxSequenceKVConfirmed){
      W.maxSequenceKVConfirmed='';
      if($('w-maxSequenceKVConfirmed'))$('w-maxSequenceKVConfirmed').value='';
    }
    const output=document.querySelector('[data-pd-result]');
    if(output)output.innerHTML=pdAllocation(W);
  }else{
    Object.assign(W,changes);
    invalidateDraftConfirmation();
  }
  if(capacityField){
    if($('w-maxSequenceKVConfirmed'))$('w-maxSequenceKVConfirmed').value=W.maxSequenceKVConfirmed||'';
    const preview=document.querySelector('[data-max-capacity]');
    if(preview)preview.innerHTML=maxCapacityNote106();
  }
}

// Offline XLSX export. No external JS library or network dependency.
const templateInfo8=[['runtime_name','运行名称','唯一运行名称，关联执行用例'],['case_id','Case ID','标准评价点/来源用例编号'],['run_id','Run ID','每次独立运行的唯一标识；重复测试请复制一行并填写不同ID'],['test_suite_id','测试套ID','关联生成时冻结的测试套'],['route','测试路径','ASCEND_NATIVE 或 MA_SERVICE'],['model','模型','测试套模型'],['device','设备','测试套设备'],['engine_version','引擎版本','测试套引擎版本'],['quantization','数据格式','测试套量化配置'],['phase','测试方式','纯P/纯D/完整PD'],['scene','场景','由冻结执行方案与SLO确定；历史原始场景另行保留'],['product_combination','产品组合','冻结物理组网配置；未配置留空'],['mode','测试方案','固定负载或固定SLO'],['planned_input','目标输入(Token)','设计配置，不是实测'],['planned_output','目标输出(Token)','设计配置，不是实测'],['ttft_limit','卡TTFT(s)','目标时延；空表示未定义/不适用，详见测试方式'],['tpot_limit','卡TPOT(ms)','目标时延；空表示未定义/不适用，详见测试方式'],['planned_requests','计划总请求数(个)','设计配置，不是实测'],['planned_concurrency','计划最大并发数(个)','设计配置，不是实测'],['planned_rate','计划请求速率(req/s)','设计配置，不是实测'],['prefix_ratio',PREFIX_LABEL,'冻结的数据集输入构造参数，空值继承冻结配置；纯D不适用'],['cards','总卡数(张)','配置值'],['pcards','P卡数(张)','配置值'],['dcards','D卡数(张)','配置值']];
for(let [k,h] of templateInfo8){if(alias[k])alias[k]=[...new Set([...alias[k],h])];}alias.name.push('运行名称');alias.suite_id.push('测试套ID');alias.profile_route.push('测试路径');alias.version.push('引擎版本');alias.quant.push('数据格式');
for(const [key,names] of Object.entries(alias)){
  for(const name of [key,...names])reportHeaders.set(normHeader8(name),key);
}
function templateMatrix8(s){let headers=[...templateInfo8.map(a=>a[1]),...METRICS8.map(m=>m.header)],notes=[...templateInfo8.map((a,i)=>i===0?'【字段说明】'+a[2]:a[2]),...METRICS8.map(m=>m.definition)];let rows=s.rows.map(c=>[c.name,c.case_id,'',s.id,s.route,s.profile.model,s.profile.device,s.profile.version,s.profile.quant,c.phase,scene9(s.profile,c),s.profile.product_combination||'',s.profile.mode==='fixed'?'固定负载':'固定SLO',c.input_len,c.output_len,executionTarget(c,'ttft'),executionTarget(c,'tpot'),c.data_num,c.concurrency,c.request_rate,frozenPrefixRatio(s,c),s.profile.cards,PdTopology.roleValue(s.profile,'pcards'),PdTopology.roleValue(s.profile,'dcards'),...metricKeys.map(()=>null)]);return addMaxColumns106(s,{headers,notes,rows})}
function templateFor(s,type='csv'){if(!s)return;let {headers,notes,rows}=templateMatrix8(s);if(type==='csv'){download(fileSafe(s.id)+revisionSuffix105(s)+'_完整结果回填模板.csv',csv(rows.map(r=>Object.fromEntries(headers.map((h,i)=>[h,r[i]??''])))),'text/csv;charset=utf-8');return}let sheet2=[['字段ID','字段名称及单位','单位','统计口径','来源/映射'],['【字段说明】稳定机器标识','结果回填对应列名','显示单位','定义与适用性','原始指标或计算依据'],...METRICS8.map(m=>[m.key,m.header,m.unit,m.definition,m.source])];let p=profileExport(s),sheet3=[['项目','值'],['【字段说明】配置快照字段','冻结配置，现场仍需核验'],...Object.entries(p).map(([k,v])=>[k,typeof v==='object'?JSON.stringify(v):v]),['测试套名称',s.name],['测试方案',s.profile.mode],['配置版本',s.version]];download(fileSafe(s.id)+revisionSuffix105(s)+'_完整结果回填模板.xlsx',xlsx8([['01_结果回填',[headers,notes,...rows]],[ '02_指标说明',sheet2],['03_测试配置',sheet3]]),'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')}
const xmlEsc8=x=>String(x??'').replace(/[\x00-\x08\x0B\x0C\x0E-\x1F]/g,'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&apos;'}[c]));
const col8=i=>{let s='';for(i++;i>0;i=Math.floor((i-1)/26))s=String.fromCharCode(65+(i-1)%26)+s;return s};
function xlsx8(sheets){const ns='http://schemas.openxmlformats.org/spreadsheetml/2006/main',rs='http://schemas.openxmlformats.org/officeDocument/2006/relationships',pr='http://schemas.openxmlformats.org/package/2006/relationships',decl='<?xml version="1.0" encoding="UTF-8" standalone="yes"?>';let files={};files['[Content_Types].xml']=decl+`<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="xml" ContentType="application/xml"/><Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/><Override PartName="/xl/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.styles+xml"/>${sheets.map((_,i)=>`<Override PartName="/xl/worksheets/sheet${i+1}.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>`).join('')}</Types>`;files['_rels/.rels']=decl+`<Relationships xmlns="${pr}"><Relationship Id="rId1" Type="${rs}/officeDocument" Target="xl/workbook.xml"/></Relationships>`;files['xl/workbook.xml']=decl+`<workbook xmlns="${ns}" xmlns:r="${rs}"><sheets>${sheets.map(([name],i)=>`<sheet name="${xmlEsc8(name)}" sheetId="${i+1}" r:id="rId${i+1}"/>`).join('')}</sheets></workbook>`;files['xl/_rels/workbook.xml.rels']=decl+`<Relationships xmlns="${pr}">${sheets.map((_,i)=>`<Relationship Id="rId${i+1}" Type="${rs}/worksheet" Target="worksheets/sheet${i+1}.xml"/>`).join('')}<Relationship Id="rIdStyles" Type="${rs}/styles" Target="styles.xml"/></Relationships>`;
files['xl/styles.xml']=decl+`<styleSheet xmlns="${ns}"><fonts count="2"><font><sz val="11"/><name val="Microsoft YaHei"/></font><font><b/><color rgb="FFFFFFFF"/><sz val="11"/><name val="Microsoft YaHei"/></font></fonts><fills count="4"><fill><patternFill patternType="none"/></fill><fill><patternFill patternType="gray125"/></fill><fill><patternFill patternType="solid"><fgColor rgb="FF17364D"/><bgColor indexed="64"/></patternFill></fill><fill><patternFill patternType="solid"><fgColor rgb="FFE7EFF6"/><bgColor indexed="64"/></patternFill></fill></fills><borders count="1"><border><left/><right/><top/><bottom/><diagonal/></border></borders><cellStyleXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0"/></cellStyleXfs><cellXfs count="3"><xf numFmtId="0" fontId="0" fillId="0" borderId="0" xfId="0"/><xf numFmtId="0" fontId="1" fillId="2" borderId="0" xfId="0" applyFont="1" applyFill="1" applyAlignment="1"><alignment wrapText="1" vertical="center"/></xf><xf numFmtId="0" fontId="0" fillId="3" borderId="0" xfId="0" applyFill="1" applyAlignment="1"><alignment wrapText="1" vertical="top"/></xf></cellXfs><cellStyles count="1"><cellStyle name="Normal" xfId="0" builtinId="0"/></cellStyles></styleSheet>`;
sheets.forEach(([name,rows],i)=>{let max=Math.max(...rows.map(r=>r.length)),cols=Array.from({length:max},(_,j)=>`<col min="${j+1}" max="${j+1}" width="${i===0?(j===0?28:j===5?27:j>=templateInfo8.length?23:18):i===1?(j===3?65:28):j===0?32:65}" customWidth="1"/>`).join(''),data=rows.map((r,j)=>`<row r="${j+1}" ${j===0?'ht="32" customHeight="1"':j===1?'ht="90" customHeight="1"':''}>${r.map((v,k)=>{let a=`r="${col8(k)}${j+1}" s="${j<2?j+1:0}"`;if(v===null||v===undefined||v==='')return `<c ${a}/>`;if(typeof v==='number'&&Number.isFinite(v))return `<c ${a}><v>${v}</v></c>`;return `<c ${a} t="inlineStr"><is><t xml:space="preserve">${xmlEsc8(v)}</t></is></c>`}).join('')}</row>`).join('');files[`xl/worksheets/sheet${i+1}.xml`]=decl+`<worksheet xmlns="${ns}"><dimension ref="A1:${col8(max-1)}${rows.length}"/><sheetViews><sheetView workbookViewId="0"><pane ySplit="2" topLeftCell="A3" activePane="bottomLeft" state="frozen"/></sheetView></sheetViews><sheetFormatPr defaultRowHeight="18"/><cols>${cols}</cols><sheetData>${data}</sheetData></worksheet>`});return zipFiles(files)}

function metricDisplay8(r,m,c){let v=r.values[m.key];return v==null?(c&&!applicable8(c,m.key)?'不适用':null):m.unit==='%'&&finite(v)?v*100:v}
function suiteResultExport(s,verifiedRows){let rows=(verifiedRows||(typeof t108FilteredResultRows==='function'?t108FilteredResultRows(s):resultsFor(s))).map(r=>({测试套ID:s.id,配置版本:r.configVersion||s.version,配置指纹:r.configFingerprint||configFingerprint105(s),'Run ID':r.externalRun||'',运行名称:r.name,'Case ID':r.caseId,测试路径:s.route,模型:s.profile.model,设备:s.profile.device,引擎版本:s.profile.version,数据格式:s.profile.quant,场景:actualScene9(s,resultCase102(s,r),r),产品组合:actualProduct9(s,r),[PREFIX_LABEL]:resultPrefixRatio(s,r),...Object.fromEntries(METRICS8.map(m=>[m.header,metricDisplay8(r,m,resultCase102(s,r))])),发布状态:baselinePublicationState103(r),SLO状态:r.slo,来源键:r.sourceKey,原始文件:r.file,指标来源:JSON.stringify(r.metricProvenance||{}),系统测试记录编号:r.id,导出类型:'LAB完整测试结果'}));exportRows(rows,s.id+'_完整测试结果.csv')}
function restoreWorkspace(file){if(!file)return;file.text().then(t=>{let data=JSON.parse(t);if(!data||data.version!==6||!Array.isArray(data.suites)||!Array.isArray(data.results)||!Number.isInteger(data.seq)||!data.suites.every(s=>s&&s.id&&validPath(s.route)&&s.profile&&Array.isArray(s.rows))||!data.results.every(r=>r&&r.id&&data.suites.some(s=>s.id===r.suiteId)&&r.values))throw Error('备份结构无效');DB=migrate8(data);DB.imports??=[];W=DB.draft||defaultDraft();selectedSuite='';resultSelected.clear();importStage=null;persist();updateHistory();closeDrawer();toast('已恢复本地工作区');go('suites')}).catch(e=>toast('恢复失败：'+e.message))}
document.addEventListener('input',e=>{let el=e.target;if(el.dataset.w&&el.tagName==='INPUT'&&!structuralDraftField(el.dataset.w)){updateField(el)}if(el.dataset.edit&&el.tagName==='INPUT')editValue(el)});
document.addEventListener('input',e=>{let el=e.target;if(el.dataset.suite109Name&&W.step===7&&!W.generated.length&&W.paths.includes(el.dataset.suite109Name)){W.suiteNames109??={};W.suiteNames109[el.dataset.suite109Name]=el.value;saveDraft();}});
document.addEventListener('change',e=>{let el=e.target;if(el.dataset.configField){captureConfigField(el);saveDraft();render();return}if(el.dataset.w){
  updateField(el);saveDraft();
  if(el.tagName==='SELECT')render();
  else{
    const status=document.querySelector('[data-staged-notice]');
    if(status)status.innerHTML=stagedNotice();
    syncDraftSteps();
  }
  return;
}if(el.dataset.edit){
  editValue(el);saveDraft();
  if(el.tagName==='SELECT')render();
  else {
    const live=document.querySelector('[data-live-validation]');
    if(live){
      const v=validateRows(W.rows);
      live.innerHTML=designStatus(v);
      const issues=document.querySelector('[data-edit-issues]');
      if(issues)issues.innerHTML=issueList(v);
    }
    el.classList.toggle('missing',el.value===''&&W.mode==='slo');
  }
  return;
}if(el.id==='result-file'){onResultFile(el.files[0]);return}if(el.hasAttribute('data-sheet-select')&&importStage){let s=suiteOf(selectedSuite),i=Number(el.value);try{prepImport(s,importStage.file,objectsFromMatrix(importStage.sheets[i].matrix),importStage.sheets,i)}catch(err){toast(err.message)}return}if(el.id==='restore-file'){restoreWorkspace(el.files[0]);return}let act=el.dataset.v6c,k=el.dataset.key;if(!act)return;switch(act){
 case 'source': {
  const selected=el.checked?[...new Set([...W.selected,k])]:W.selected.filter(id=>id!==k);
  if(!selectDraftCases(selected)){el.checked=W.selected.includes(k);return;}
  if(W.suite==='Unified'&&wlOnlySelected){render();return;}
  if(typeof syncSourceSelection104==='function')syncSourceSelection104();else render();
  return;
 }
 case 'path':
  if(W.generated.length||W.rows.some(row=>row.inheritGroup)){
   el.checked=W.paths.includes(k);
   toast('同组补测或复测请沿用原测试路径。跨路径使用复制为新套。');
   return;
  }
  {
    const paths=el.checked?[...new Set([...W.paths,k])]:W.paths.filter(path=>path!==k);
    const changes={paths};
    if(W.maxSequenceKVConfirmed)changes.maxSequenceKVConfirmed='';
    if(W.rows.some(isMaxRow106)){
      if(!stagePlan(changes)){el.checked=W.paths.includes(k);return;}
    }else{
      Object.assign(W,changes);
      invalidateDraftConfirmation();
    }
  }
  break;
 case 'exec': {
  const uid=Number(k);
  W.sel=el.checked?[...new Set([...W.sel,uid])]:W.sel.filter(id=>id!==uid);
  break;
 }
 case'result':el.checked?resultSelected.add(k):resultSelected.delete(k);break;case'result-all':{let s=suiteOf(selectedSuite);resultSelected=new Set(el.checked?resultsFor(s).filter(r=>canPublishRun103(r)).map(r=>r.id):[]);break}}saveDraft();render()});
document.addEventListener('click',e=>{let el=e.target.closest('button[data-v6]');if(!el||el.disabled)return;let a=el.dataset.v6,k=el.dataset.key,s=k?suiteOf(k):null;switch(a){case'new-draft':newDraft();break;case'save-draft':saveDraft();toast(storeWarning||'草稿已保存到本地');break;case'jump':stepMove(Number(k));break;case'back':stepMove(Math.max(1,W.step-1));break;case'next':nextStep();break;
 case 'pick-suite': {
  if(W.suite===k)break;
  const selected=k==='Unified'?[]:LEG.filter(row=>row.suite===k).map(row=>row.case_id);
  if(!stagePlan({suite:k,selected,maxSequenceKVConfirmed:''}))break;
  wlOnlySelected=false;
  W.maxStep=1;
  saveDraft();render();break;
 }
 case 'start-standard': {
  const draft=defaultDraft();
  draft.suite=k;
  draft.selected=k==='Unified'?catalogCases().map(c=>c['Case ID']):LEG.filter(row=>row.suite===k).map(row=>row.case_id);
  replaceDraft(draft,'从标准套新建');
  break;
 }
 case 'remove-invalid-loads': {
  const bad=new Set(wlInvalidCases());
  if(bad.size&&selectDraftCases(W.selected.filter(id=>!bad.has(id)))){W.step=1;saveDraft();render();}
  break;
 }
 case 'pick-all':
 case 'pick-none': {
  if(W.suite==='Unified'){wlSelectVisible(a==='pick-all');break;}
  const ids=a==='pick-all'?designSourceRows().map(row=>row.id):[];
  if(!selectDraftCases(ids))break;
  if(typeof syncSourceSelection104==='function')syncSourceSelection104();else render();
  break;
 }
 case 'choose-mode':
 case 'choose-level': {
  const field=a==='choose-mode'?'mode':'level';
  if(W[field]===k||!stagePlan({[field]:k}))break;
  saveDraft();
  render();
  break;
 }
 case'row-all':W.sel=W.rows.map(r=>r.uid);saveDraft();render();break;case'row-none':W.sel=[];saveDraft();render();break;case'row-copy':{let copies=W.rows.filter(r=>W.sel.includes(r.uid)).map(r=>{let uid=++W.counter;return {...clone(r),uid,name:r.name+'_COPY_'+String(uid).padStart(3,'0')}});W.rows.push(...copies);W.sel=[];invalidateDraftConfirmation();saveDraft();render();break}case'row-delete':deleteSelectedDraftRows();break;
 case'undo-plan':cancelPlan();break;
 case'draft-conf-export':draftConf.exportFile(k);break;
 case'draft-conf-import':draftConf.open();break;
 case'regen':previewDraftUpdate();break;
 case'regen-now':case'commit-plan':acceptDraftDecision();break;
 case'bulk':openBulk();break;case'conf109':openConf109();break;case'conf109-apply':applyConf109();break;case'suite109-auto':if(W.suiteNames109)delete W.suiteNames109[k];saveDraft();render();break;case'apply-bulk':applyBulk();break;case'create-suite':createSuites();break;case'export-conf':exportSuite(s,'conf');break;case'export-package':exportSuite(s,'zip');break;case'export-suite':exportSuite(s,'snapshot');break;case'goto-results':go('results');break;case'open-suite':if(S.view==='suites')drawSuite(s);else{selectedSuite=k;resultSelected.clear();importStage=null;go('resultDetail')}break;case'goto-suite':selectedSuite=k;resultSelected.clear();importStage=null;closeDrawer();go('resultDetail');break;case'clone-suite':closeDrawer();duplicateSuite(s);break;case'back-results':importStage=null;resultSelected.clear();go('results');break;case'result-template':templateFor(suiteOf(selectedSuite),'csv');break;case'result-template-xlsx':templateFor(suiteOf(selectedSuite),'xlsx');break;case'sample-download':download('V1.2_C03-C11_三条已确认昇腾历史实测.csv',csv(sampleHistoryRows()),'text/csv;charset=utf-8');break;case'sample-import':prepImport(suiteOf(selectedSuite),'V1.2_C03-C11_三条已确认昇腾历史实测.csv',sampleHistoryRows());break;case'commit-import':commitImport();break;case'cancel-import':importStage=null;render();break;case'publish':publishSelected();break;case'publish-now':doPublish(k.split(','));break;case'suite-snapshot':drawSuite(s);break;case'export-suite-results':suiteResultExport(suiteOf(selectedSuite));break;case'run6':showRun(k);break;case'hist6':showHist6(k);break;case'close6':closeDrawer();break;case'toggle-cols':if(k==='detail')detailCols=detailCols==='compact'?'full':'compact';else baselineCols=baselineCols==='compact'?'full':'compact';render();break;case'import-log':{let i=DB.imports.find(x=>x.id===k);if(!i)return;openDrawer('导入批次 '+i.id,i.file,kv([...(LAB_SHARED.named?[['导入人',window.labTeamWork.actor(i.id,'import')]]:[]),['总行数',i.count],['有效',i.accepted],['异常',i.rejected],['重复',i.duplicates]])+`<div class="tablewrap"><table><thead><tr><th>行</th><th>Case</th><th>原因</th></tr></thead><tbody>${(i.issues||[]).map(x=>`<tr><td>${x.rowIndex}</td><td>${esc(x.caseId)}</td><td class="wrap">${esc(x.errors.join('；')||(x.prefixVerified?'配置已核实':'重复'))}${x.prefixConflict?`<div class="muted">${esc(JSON.stringify(x.prefixConflict.reported.map(({column,value})=>[column,value])))}</div>`:''}</td></tr>`).join('')}</tbody></table></div>`,b6('关闭','close6'));break}case'matrix-design':designFromMatrix(S.selected.size?catalogMatrix().filter(r=>S.selected.has(rowKey(r))):matrixRows());break;case'compare-design':designFromMatrix([selectedMatrix()]);break;case'history-export':exportRows(filteredHistory6().map(r=>({...r,'测试路径':routeLabel(r)})),'模型性能基线_当前筛选.csv');break;case'history-reset':resetHistory();render();break;case'h-prev':S.history.page=Math.max(1,S.history.page-1);render();break;case'h-next':S.history.page++;render();break;case'all-perf':resetHistory();go('history');break;case'summary6':resetHistory();S.history[el.dataset.dimension]=k;S.history.route=S.summaryRoute;S.history.model=S.summaryModel;go('history');break;case'backup':saveDraft();download('Performance_LAB_V1.0.9_工作区备份.json',JSON.stringify(DB,null,2),'application/json');break;case'restore':openDrawer('恢复本地工作区','将替换当前浏览器的本地测试套及结果。',note('请先导出当前工作区备份。支持V0.6～V1.0.9工作区备份；恢复时迁移固定负载SLO与新增指标字段。','warning')+'<input id="restore-file" type="file" accept=".json">',b6('取消','close6'));break}});
// Expose read-only diagnostic access through JS evaluation for offline acceptance; no hidden test data.
window.PL06={get suites(){return clone(DB.suites)},get results(){return clone(DB.results)},get legacyCount(){return LEG.length},get historyCount(){return D.history.length},get draft(){return clone(W)},get sourceCount(){return BASE_HISTORY.length},confFields:CONF_FIELDS.slice()};
DB=migrate8(DB);W=DB.draft&&DB.draft.suite?DB.draft:W;
S.view='design';
