// The comparison reads the published representative and never changes its publication.
const DUAL_LOAD = [
  ['phase','测试方式'], ['input_len','输入 Token','n'], ['output_len','输出 Token','n'],
  ['prefix_ratio',PREFIX_LABEL,'n'], ['data_num','请求数 N','n'], ['concurrency','最大并发 C','n'],
  ['request_rate','请求速率 R (req/s)','n'], ['prefix_num','前缀数量 G','n']
];
const DUAL_ENV = [
  ['model','模型'], ['quant','数据格式'], ['device','设备'], ['cards','总卡数','n'], ['version','引擎版本'],
  ['deploy','部署形态'], ['pcards','P 卡数','n'], ['dcards','D 卡数','n'], ['p','P 实例数','n'],
  ['d','D 实例数','n'], ['context','上下文 (Token)','n']
];
const DUAL_STRATEGY = [
  ['mode','模式 / SLO'], ['ttft','卡 TTFT 目标 (s)','n'], ['tpot','卡 TPOT 目标 (ms)','n'],
  ['axis','寻优变量'], ['nonAxis','非寻优变量'], ['nonValue','非寻优条件','n'], ['policy','评价规则']
];
const DUAL_OPTIONAL = [
  ['parallel','并行策略'], ['product_combination','产品组合'], ['cann','CANN'], ['driver','驱动'],
  ['firmware','固件'], ['build','构建版本'], ['weights','权重版本'], ['tokenizer','Tokenizer'], ['dMechanism','纯 D 执行机制']
];
const DUAL_OBSERVED = [
  ['actual_input','报告平均输入 (Token)'], ['actual_output','报告平均输出 (Token)'],
  ['total_req','报告请求数'], ['max_concurrency','报告最大并发'], ['system_concurrency','系统平均并发']
];
const DUAL_REPORT = {
  phase:['phase','测试方式'], input_len:['executed_input_len','本次执行配置输入token'],
  output_len:['executed_output_len','本次执行配置输出token'],
  data_num:['executed_data_num','实际配置请求数(个)','本次执行配置请求数(个)'],
  concurrency:['executed_concurrency','实际配置最大并发数(个)','本次执行配置最大并发数(个)'],
  request_rate:[...BASELINE_RATE_HEADERS], prefix_num:[...BASELINE_COUNT_HEADERS]
};
const DUAL_PLANNED = {
  data_num:['planned_total_req','计划总请求数(个)'],
  concurrency:['planned_concurrency','计划最大并发数(个)']
};
const DUAL_MEASURED_LOAD = {data_num:'total_req',concurrency:'max_concurrency'};
const DUAL_PATHS = {ma:'MA_SERVICE', native:'ASCEND_NATIVE'};
const DUAL_NAME = {ma:'MA',native:'昇腾'};
const DUAL_KIND = {fixed:'固定负载', existing:'已有摸高', final:'自主摸高最终点'};
const DUAL_STATUS = {unknown:'未知',na:'不适用',invalid:'值无效',conflict:'证据冲突'};
const DUAL_TABLE = {work:'dual-path-work',ma:'dual-path-ma',native:'dual-path-native'};
const DUAL_DEFAULT = ['qps','ttft_avg','tpot_avg','output_tps_per_card'];
const DUAL_DIRECTIONS = {
  qps:1, input_tps:1, output_tps:1, total_tps:1, input_tps_per_card:1, output_tps_per_card:1,
  e2e_tps_per_card:1, input_token_throughput_avg:1, output_token_throughput_avg:1,
  prefill_token_throughput:1, success_rate:1, joint_slo_rate:1, goodput:1,
  ttft_avg:-1, ttft_p90:-1, tpot_avg:-1, tpot_p90:-1, e2e:-1
};
const DUAL_METRICS = [
  ...DUAL_DEFAULT.map(key=>M8[key]),
  ...METRICS8.filter(m=>Object.hasOwn(DUAL_DIRECTIONS,m.key) && !DUAL_DEFAULT.includes(m.key)),
  {key:'goodput',label:'Goodput',unit:'req/s'}
];
const DUAL_WORK_COLUMNS = [['label','工况'], ...DUAL_LOAD, ['ma','MA 结果数','n'], ['native','昇腾结果数','n']];
const DUAL_SIDE_COLUMNS = [
  DUAL_ENV[0], DUAL_ENV[4], DUAL_ENV[2], DUAL_ENV[3], DUAL_STRATEGY[0],
  ['qps','QPS (req/s)','n'], ['ttft_avg','TTFT 平均 (ms)','n'], ['tpot_avg','TPOT 平均 (ms)','n'],
  ['detail','详情'], ...DUAL_STRATEGY.slice(1), ['kind','数据类型'],
  ...DUAL_ENV.filter(([key])=>!['model','version','device','cards'].includes(key)),
  ['goodput','Goodput (req/s)','n'], ['ttft_p90','TTFT P90 (ms)','n'], ['tpot_p90','TPOT P90 (ms)','n'],
  ['input_tps','输入吞吐 (tps)','n'], ['output_tps','输出吞吐 (tps)','n'], ['total_tps','E2E 吞吐 (tps)','n'],
  ['output_tps_per_card','单卡输出 (tps/card)','n'], ...DUAL_OPTIONAL
];
const dual = {work:null, ma:null, native:null, page:1, size:12, sort:{work:null,pair:null},
  quick:{model:'',phase:'',input_len:'',prefix_ratio:'',query:''}, metrics:new Set(DUAL_DEFAULT), legacy:null,
  view:null, error:'', drawer:null};

function dualSafe(value) {
  if (typeof value === 'string') return value.trim() && value.length <= 240 &&
    !/:\/\/|(?:bearer\s+|(?:authorization|password|api[_ -]?key|密码|密钥|令牌)\s*[:=])/i.test(value) ? value : null;
  return typeof value==='boolean' || Number.isFinite(value) ? value : null;
}

function dualCell(value, field, source) {
  const text=String(value??'').trim();
  if (field==='phase') {
    if (['完整PD','纯P','纯D'].includes(value)) return {value,status:'known',source};
  } else if (/^(N\/?A|不适用)$/i.test(text)) {
    return {value:'NA',status:'na',source};
  } else {
    const positive=['input_len','output_len','data_num','concurrency'].includes(field);
    const numeric=/^\+?\d{1,3}(?:,\d{3})+(?:\.\d+)?(?:e[+-]?\d+)?$/i.test(text)?text.replace(/,/g,''):value;
    const known=BASELINE_KEY.decimal(numeric,positive||field==='prefix_num',positive?1:0,field==='prefix_ratio'?1:Infinity);
    if (known!==null && Number.isFinite(Number(known))) return {value:known,status:'known',source};
  }
  return {value:null,status:['','—','-','未知','未采集','待绑定'].includes(text)?'unknown':'invalid',source};
}

function dualConflict(source) {return {value:null,status:'conflict',source};}

function dualReport(raw,field,headers=DUAL_REPORT,source='执行报告') {
  const items=Object.entries(raw).filter(([key])=>headers[field]?.includes(normHeader8(key)))
    .map(([,value])=>dualCell(value,field,source)).filter(item=>item.status!=='unknown');
  const first=items[0]||dualCell(null,field,source);
  return items.some(item=>item.value!==first.value||item.status!==first.status)?
    dualConflict(source+'列冲突'):first;
}

function dualFrozen(suite,run,binding,hashes) {
  if (!suite||!run.name) return {problem:'缺少原测试套或运行名称'};
  const raw=Object.entries(run.raw||{});
  const collect=(saved,labels,format)=>new Set([saved,...raw.filter(([k])=>labels.includes(normHeader8(k))).map(([,v])=>v)]
    .map(v=>String(v??'').trim()).filter(Boolean).map(format));
  const version=v=>String(v).replace(/^v/i,'');
  const versions=collect(run.configVersion,['配置版本','config_version','configversion'],version);
  const fingerprints=collect(run.configFingerprint,['配置指纹','config_fingerprint','configfingerprint'],v=>v);
  const snapshots=[suite,...(suite.revisions||[]).map(r=>r?.snapshot)];
  if (versions.size>1||fingerprints.size>1) return {problem:'配置版本或指纹证据冲突'};
  if (!versions.size&&!fingerprints.size&&snapshots.length>1) return {problem:'缺少可唯一定位的冻结版本或指纹'};
  const matches=snapshots.filter(s=>{
    if (!s||s.id!==suite.id||s.route!==suite.route||!s.profile||!Array.isArray(s.rows)||
        (versions.size&&!versions.has(version(s.version)))) return false;
    if (!fingerprints.size) return true;
    if (!hashes.has(s)) hashes.set(s,configFingerprint105(s));
    return fingerprints.has(hashes.get(s));
  });
  if (matches.length!==1) return {problem:'冻结版本或指纹无法唯一匹配'};
  const frozen=matches[0];
  const rows=frozen.rows.filter(row=>row?.name===run.name&&(!run.caseId||row.case_id===run.caseId));
  const original=rows.length===1?rows[0]:null;
  const problem=rows.length>1?'原冻结执行行存在多条匹配':'原冻结执行行缺失或 Case 不匹配';
  if (binding) {
    const linked=binding.linkedExecutionName;
    if ((linked&&linked!==run.name)||(!linked&&binding.name!==run.name)||(run.caseId&&binding.case_id!==run.caseId)) {
      return {problem:'已有绑定的运行名称或 Case 不匹配'};
    }
  }
  return {frozen,row:binding||original,original,problem:original?null:problem};
}

function dualReportLinks(suite,run) {
  const identity=[
    [['name','runtime_name','运行名称'],[run.name]],
    [['case_id','caseid','case id'],[run.caseId]],
    [['suite_id','test_suite_id','测试套id'],[suite.id]],
    [['route','profile_route','测试路径'],[suite.route,routeText(suite.route)]]
  ];
  return Object.entries(run.raw||{}).every(([key,value])=>{
    const supplied=String(value??'').trim(), label=normHeader8(key);
    return !supplied||identity.every(([headers,expected])=>!headers.includes(label)||expected.includes(supplied));
  });
}

function dualLinkedLoad(key,original,problem,raw,values,report) {
  if (!['known','unknown'].includes(report.status)) return report;
  if (!original) return report.status==='known'?report:dualCell(null,key,problem);
  const frozen=dualCell(original[key],key,'原冻结执行行');
  if (frozen.status==='known') {
    const planned=dualReport(raw,key,DUAL_PLANNED,'回填计划');
    if (planned.status!=='unknown'&&planned.value!==frozen.value) return dualConflict('回填计划与原冻结执行行冲突');
    if (report.status==='known'&&report.value!==frozen.value) return dualConflict('执行报告与原冻结执行行冲突');
    const measured=dualCell(values[DUAL_MEASURED_LOAD[key]],key,'报告统计');
    if (measured.status==='known'&&(planned.status==='known'||measured.value===frozen.value)) return frozen;
  }
  return report.status==='known'?report:dualCell(null,key,'原冻结执行行缺少有效配置或关联回填证据');
}

function dualOfflineLoad(suite,row,run,binding,work,original,problem) {
  const raw=run.raw||{}, values=run.values||{}, phase=row.phase;
  const ratio=phase==='纯D'?'NA':prefixRatio(run.prefix_ratio)??frozenPrefixRatio(suite,row)??explicitHistoricalPrefix(raw);
  const source=binding?'已有基线执行绑定':'冻结执行配置';
  const statistical=binding&&(String(row.origin||'').includes('不属于计划执行档位')||row.linkedExecutionName);
  const linkedReport=!statistical||dualReportLinks(suite,run);
  return Object.fromEntries(DUAL_LOAD.map(([key])=>{
    let choice=dualCell(key==='prefix_ratio'?ratio:row[key],key,source), report=dualReport(raw,key);
    if (key==='request_rate'&&report.status==='unknown') report=dualCell(values[key],key,'执行报告');
    if (statistical&&Object.hasOwn(DUAL_MEASURED_LOAD,key)) {
      choice=linkedReport?dualLinkedLoad(key,original,problem,raw,values,report):dualConflict('执行报告与 Run 或冻结配置关联冲突');
    }
    if (['conflict','invalid'].includes(report.status)) choice=dualConflict('执行报告无效或冲突');
    else if (choice.status==='known'&&['known','na'].includes(report.status)&&report.value!==choice.value) {
      choice=dualConflict('冻结配置与执行报告冲突');
    } else if (binding&&['data_num','concurrency','request_rate'].includes(key)&&choice.status==='unknown'&&report.status==='known') {
      choice=report;
    } else if ((binding||run.sourceKey)&&key==='prefix_num'&&choice.status==='unknown'&&['known','na'].includes(report.status)) {
      choice=report;
    }
    if (key==='prefix_ratio'&&(run.prefixConflict||pendingPrefixConflict(suite,run.identity,suite.version)||choice.value!==work[4])) {
      choice=dualConflict('公共前缀证据与发布记录不一致');
    }
    if (choice.status==='na'&&!(phase==='纯D'&&['prefix_ratio','prefix_num'].includes(key))) {
      choice=dualConflict('字段适用性待核');
    }
    const index=['phase','input_len','output_len'].indexOf(key);
    if (index!==-1&&choice.value!==work[index+1]) choice=dualConflict('负载与发布记录不一致');
    const fixedIndex=['data_num','concurrency','request_rate'].indexOf(key);
    if (work[0]==='fixed'&&fixedIndex!==-1&&choice.value!==work[fixedIndex+5]) choice=dualConflict('负载与发布记录不一致');
    return [key,choice];
  }));
}

function dualShortLoad(load, observed) {
  const count = value => {
    const item=dualCell(value, 'metric', '');
    return item.status==='known'?Number(item.value):null;
  };
  return PerformanceAnalysis.shortLoad(count(observed?.total_req),count(observed?.max_concurrency)) ||
    PerformanceAnalysis.shortLoad(count(load?.data_num?.value),count(load?.concurrency?.value));
}

function dualOfflineProjection() {
  const authority=DB.baselineGovernance;
  if (authority?.version!==BASELINE_KEY.VERSION) return {state:'ungoverned',records:[]};
  const runs=new Map(DB.results.map(r=>[r.id,r])), suites=new Map(DB.suites.map(s=>[s.id,s]));
  const slots=new Map(), hashes=new Map();
  const records=authority.active.map(entry=>{
    const run=runs.get(entry.runId)||{}, suite=suites.get(run.suiteId);
    const record={runId:entry.runId,releaseId:entry.releaseId,kind:entry.kind,
      suiteId:run.suiteId??null,caseId:dualSafe(run.caseId),path:suite?.route??null};
    let version,work,env,path;
    try { [version,work,env,path]=JSON.parse(entry.key); } catch (_) {}
    if (version!==BASELINE_KEY.VERSION||!Array.isArray(work)||work.length!==14||!Array.isArray(env)||
        env.length!==DUAL_ENV.length||!Object.values(DUAL_PATHS).includes(path)||path!==record.path) {
      return {...record,issues:['发布配置键无法识别']};
    }
    const slot=JSON.stringify([work,env]);
    if (!slots.has(slot)) slots.set(slot,slots.size);
    Object.assign(record,{slot:slots.get(slot),env:Object.fromEntries(DUAL_ENV.map(([k],i)=>[k,dualSafe(env[i])])),
      strategy:Object.fromEntries(DUAL_STRATEGY.map(([k],i)=>[k,dualSafe(work[[0,8,9,10,11,12,13][i]])]))});
    const saved=authority.bindings?.[entry.runId]?.binding||entry.binding;
    if (run.baselineBinding&&saved&&JSON.stringify(canonical105(run.baselineBinding))!==JSON.stringify(canonical105(saved))) {
      return {...record,issues:['两份已有执行绑定冲突']};
    }
    const binding=baselineBinding103(run);
    let resolved;
    try {resolved=dualFrozen(suite,run,binding,hashes);}
    catch (_) {resolved={problem:'冻结配置证据无效'};}
    const {frozen,row,original,problem}=resolved;
    if (!row) return {...record,issues:[problem]};
    const load=dualOfflineLoad(frozen,row,run,binding,work,original,problem);
    const observed=Object.fromEntries(DUAL_OBSERVED.map(([k])=>[k,dualSafe(run.values?.[k])]));
    const issues=dualShortLoad(load,observed)?['负载无效：'+PerformanceAnalysis.shortLoadReason]:[];
    return {...record,load,observed,issues,version:dualSafe(frozen.version),
      optional:Object.fromEntries(DUAL_OPTIONAL.map(([k])=>[k,dualSafe(frozen.profile[k])])),
      targets:Object.fromEntries(['ttft','tpot'].map(k=>[k,dualSafe(row[k]??row['ref_'+k])]))};
  });
  return {state:'governed',records};
}

function dualProjection() {
  return LAB_SHARED.mode?(LAB_SHARED.comparison()||{state:'unavailable',records:[]}):dualOfflineProjection();
}

function dualIssueSummary(records) {
  const counts={'配置冲突':0,'无法关联':0,'无效值':0,'缺少信息':0};
  for(const row of records){
    const reasons=[...row.issues,...Object.values(row.load||{}).map(x=>x?.source)].join(' ');
    const type=/冲突|不一致/.test(reasons)?'配置冲突':/关联|唯一|匹配|识别|定位/.test(reasons)?'无法关联':/无效|非法/.test(reasons)?'无效值':'缺少信息';
    counts[type]++;
  }
  return Object.entries(counts).filter(([,n])=>n).map(([k,n])=>k+' '+n+' 条').join(' · ');
}
function dualGroups(projection) {
  const runs=new Map(DB.results.map(r=>[r.id,r])), authority=new Map((DB.baselineGovernance?.active||[]).map(r=>[r.runId,r]));
  const groups=new Map(), pending=[];
  for (const record of projection.records) {
    const run=runs.get(record.runId), active=authority.get(record.runId);
    const side=Object.keys(DUAL_PATHS).find(k=>DUAL_PATHS[k]===record.path);
    const issues=[...(record.issues||[])];
    // Older comparison projections may predate the N/C guard.
    if (!issues.length && dualShortLoad(record.load,record.observed||run?.values))
      issues.push('负载无效：'+PerformanceAnalysis.shortLoadReason);
    if (!record.load&&!issues.length) issues.push('缺少执行配置');
    for (const [k,label] of DUAL_LOAD) {
      const item=record.load?.[k];
      if (item&&!['known','na'].includes(item.status)) issues.push(label+' '+DUAL_STATUS[item.status]);
    }
    if (!side||!run||active?.releaseId!==record.releaseId) issues.push('当前有效发布无法关联');
    if (issues.length) { pending.push({...record,issues}); continue; }
    const parts=DUAL_LOAD.map(([k])=>record.load[k].value), key=JSON.stringify(parts);
    if (!groups.has(key)) groups.set(key,{key,load:record.load,records:[],ma:0,native:0});
    const group=groups.get(key);
    group.records.push({...record,side,run,active,identity:JSON.stringify([record.runId,record.releaseId])});
    group[side]++;
  }
  return {pending,groups:[...groups.values()].map((group,i)=>({...group,label:'工况 '+String(i+1).padStart(3,'0')}))};
}

function dualMetric(record,key) {
  const phase=record.load.phase.value;
  if (!applicable8({phase},key)||(key==='tpot_p90'&&record.load.output_len.value==='1')) return {status:'na'};
  const value=key==='goodput'?(record.kind==='final'?record.active.certificate?.representative_goodput:null):record.run.values?.[key];
  if (value==null||value==='') return {status:'unknown'};
  if (/^(不适用|N\/?A)$/i.test(String(value))) return {status:'na'};
  const parsed=dualCell(value,'metric','');
  if (parsed.status!=='known') return {status:'invalid'};
  const n=Number(parsed.value), meta=record.run.metricProvenance?.[key]||{};
  if (M8[key]?.unit==='%'&&n>1) return {status:'invalid'};
  return {status:'known',value:n,meta};
}

function dualMetricResult(ma,native,metric) {
  const key=metric.key, a=dualMetric(ma,key), b=dualMetric(native,key);
  let reason='';
  if ([a,b].some(item=>item.status!=='known')) reason='指标值缺失、无效或不适用';
  else if (['goodput','joint_slo_rate'].includes(key)) {
    const [m,n]=[ma,native].map(r=>r.strategy);
    const known=['ttft','tpot','policy','axis','nonAxis','nonValue'].every(k=>m[k]===n[k]&&
      m[k]!=null&&m[k]!=='LEGACY_UNREGISTERED');
    if (!known||m.mode!=='slo'||n.mode!=='slo') reason='评价门限、规则或外部策略口径待核';
  }
  if (!reason&&key!=='goodput') {
    const [as,bs]=[baselineMetricScope(ma,key,a),baselineMetricScope(native,key,b)];
    if (as===null||as!==bs) reason='指标统计口径待核';
  }
  const value=!reason&&b.value!==0?100*((a.value-b.value)/b.value):null;
  return {metric,a,b,reason,difference:Number.isFinite(value)?value:null,
    winner:reason||a.value===b.value?null:(a.value-b.value)*DUAL_DIRECTIONS[key]>0?'ma':'native'};
}

function dualLabel(value) {
  const labels={
    NA:'不适用', NO_TARGET:'无目标', LEGACY_UNREGISTERED:'未登记', fixed:'固定负载', slo:'固定 SLO',
    concurrency:'并发', request_rate:'速率', decode_isolation:'纯 D 隔离',
    prefix_ratio_v1:'公共前缀比例', legacy_target_cache:'历史缓存目标'
  };
  return Object.hasOwn(labels,value)?labels[value]:
    value===null||value===undefined||value===''?'未知':String(value);
}

function dualSideValue(record,key) {
  if (!record) return null;
  if (key==='kind') return DUAL_KIND[record.kind]||'未知';
  if (Object.hasOwn(DUAL_DIRECTIONS,key)) {
    const item=dualMetric(record,key);
    return item.status==='known'?item.value:DUAL_STATUS[item.status];
  }
  const value=record.env?.[key]??record.strategy?.[key]??record.optional?.[key];
  if (key==='mode'&&value==='slo') {
    return '固定 SLO · '+[record.strategy.ttft,record.strategy.tpot].map(dualLabel).join(' / ');
  }
  return value==null||value==='NA'||value==='NO_TARGET'||value==='LEGACY_UNREGISTERED'||
    ['mode','axis','nonAxis','policy'].includes(key)?dualLabel(value):value;
}

function dualWorkValue(group,key) {
  const value=group.load[key]?.value??group[key];
  return value==='NA'?'不适用':value;
}

function dualSort(rows,sort,get) {
  if (!sort) return rows;
  const empty=value=>value==null||['未知','不适用','待补','已过滤','未登记','无目标'].includes(value);
  return rows.slice().sort((a,b)=>{
    const x=get(a,sort.key), y=get(b,sort.key);
    if (empty(x)||empty(y)) return Number(empty(x))-Number(empty(y));
    const nx=t108Num(x),ny=t108Num(y);
    return sort.dir*(nx!==null&&ny!==null?nx-ny:String(x).localeCompare(String(y),'zh-CN',{numeric:true}));
  });
}

function dualFiltered(value,rule) {
  if (rule.blank==='na') return value==='不适用';
  if (rule.blank==='empty') return value==null||['未知','值无效','证据冲突'].includes(value);
  if (rule.blank==='nonempty'&&(value==null||['未知','不适用','值无效','证据冲突'].includes(value))) return false;
  if (Array.isArray(rule.values)&&!rule.values.includes(t108Text(value))) return false;
  return t108Matches(value,{...rule,blank:''});
}

function dualMatches(id,get,except) {
  return Object.entries(t108Rules(id)).every(([key,rule])=>key===except||dualFiltered(get(key),rule));
}

function dualWorkMatches(group,except) {
  const get=key=>dualWorkValue(group,key);
  if (!['phase','input_len','prefix_ratio'].every(key=>!dual.quick[key]||String(get(key))===dual.quick[key]))return false;
  const query=dual.quick.query.trim().toLowerCase();
  if (/^(?:\d+(?:\.\d+)?|\.\d+)\s*k$/.test(query)) {
    let length;
    try {length=t108ParseLength(query,'K');} catch {return false;}
    if (!['input_len','output_len'].some(key=>String(get(key))===length))return false;
  } else if (![group.label,...DUAL_LOAD.map(([key])=>get(key))].join(' ').toLowerCase().includes(query))return false;
  return dualMatches(DUAL_TABLE.work,get,except);
}

function dualClearPair() {
  dual.ma=dual.native=null;
  dual.sort.pair=null;
  delete t108Prefs.filters[DUAL_TABLE.ma];
  delete t108Prefs.filters[DUAL_TABLE.native];
  t108Save();
}

function dualPairRows(work) {
  const slots=new Map();
  for (const record of work?.records||[]) {
    if (!slots.has(record.slot)) slots.set(record.slot,{slot:record.slot,ma:[],native:[]});
    slots.get(record.slot)[record.side].push(record);
  }
  const all=[...slots.values()];
  // Apply saved side filters only where the current model has records.
  const filtered={
    ma:work?.ma>0&&t108Active(DUAL_TABLE.ma),
    native:work?.native>0&&t108Active(DUAL_TABLE.native),
  };
  const matches=(list,side)=>list.some(record=>dualMatches(DUAL_TABLE[side],key=>dualSideValue(record,key)));
  const visible=all.filter(row=>{
    row.hit={ma:matches(row.ma,'ma'),native:matches(row.native,'native')};
    if (filtered.ma&&filtered.native) return row.hit.ma||row.hit.native;
    if (filtered.ma) return row.hit.ma;
    if (filtered.native) return row.hit.native;
    return true;
  });
  const rows=dualSort(visible,dual.sort.pair,(row,key)=>{
    const side=dual.sort.pair.side;
    return row.hit[side]&&row[side].length===1?dualSideValue(row[side][0],key):null;
  });
  return {all,rows,choices:Object.fromEntries(Object.keys(DUAL_PATHS).map(side=>[side,
    rows.flatMap(r=>r.hit[side]&&r[side].length===1?r[side]:[])]))};
}

// Keep the original eight-field work key and number. Scope records before
// filtering by result counts, pairing the sides, or resolving a selected Run.
const dualModel = record => String(record.env?.model??'').trim();
function dualModelGroups(groups,model) {
  if (!model) return groups;
  const scoped=[];
  for (const group of groups) {
    const records=group.records.filter(record=>dualModel(record)===model);
    if (!records.length) continue;
    const ma=records.filter(record=>record.side==='ma').length;
    scoped.push({...group,records,ma,native:records.length-ma});
  }
  return scoped;
}

function dualPrepare() {
  const projection=dualProjection(), {groups:catalog,pending:unresolved}=dualGroups(projection);
  const models=[...new Set(catalog.flatMap(g=>g.records.map(dualModel)).filter(Boolean))]
    .sort((a,b)=>a.localeCompare(b,'zh-CN',{numeric:true}));
  const groups=dualModelGroups(catalog,dual.quick.model);
  const pending=dual.quick.model?unresolved.filter(r=>dualModel(r)===dual.quick.model):unresolved;
  if (dual.legacy!==false) {
    if (dual.legacy===null) {
      const params=new URLSearchParams(location.search);
      dual.legacy={model:params.get('model'),caseId:params.get('case')};
    }
    const {model,caseId}=dual.legacy;
    dual.legacy=false;
    if (model&&caseId) {
      const matching=groups.filter(g=>g.records.some(r=>r.env.model===model&&r.caseId===caseId));
      if (matching.length===1) dual.work=matching[0].key;
    }
  }
  const filtered=groups.filter(group=>dualWorkMatches(group));
  const ordered=dualSort(filtered,dual.sort.work,dualWorkValue);
  const work=filtered.find(group=>group.key===dual.work);
  if (!work&&dual.work!==null) {dual.work=null;dualClearPair();}
  const pairs=dualPairRows(work);
  const selected=Object.fromEntries(Object.keys(DUAL_PATHS).map(side=>{
    const run=pairs.choices[side].find(record=>record.identity===dual[side]);
    if (!run) dual[side]=null;
    return [side,run];
  }));
  const applicable=DUAL_METRICS.filter(m=>{
    if (m.key==='goodput') return work?.records.some(record=>dualMetric(record,'goodput').status==='known');
    return !work||(applicable8({phase:work.load.phase.value},m.key)&&!(m.key==='tpot_p90'&&work.load.output_len.value==='1'));
  });
  const metrics=applicable.filter(m=>dual.metrics.has(m.key));
  const outputs=selected.ma&&selected.native?metrics.map(m=>dualMetricResult(selected.ma,selected.native,m)):[];
  const pages=Math.max(1,Math.ceil(ordered.length/dual.size));
  dual.page=Math.min(Math.max(dual.page,1),pages);
  return {projection,catalog,models,groups,pending,ordered,pages,work,...pairs,selected,applicable,metrics,outputs};
}

function dualTableOptions(side,field) {
  const view=dual.view;
  if (!view) return [];
  if (side==='work') return view.groups.map(group=>dualWorkValue(group,field));
  return view.all.flatMap(row=>row[side].map(record=>dualSideValue(record,field)));
}

function dualSetSort(side,key,dir) {
  if (side==='work') {dual.sort.work={key,dir};dual.page=1;}
  else dual.sort.pair={side,key,dir};
  render();
}

function dualTable(side,columns,body,empty) {
  const ordering=side==='work'?dual.sort.work:dual.sort.pair?.side===side?dual.sort.pair:null;
  const headers=columns.map(([key,label,kind])=> {
    const sorted=ordering?.key===key;
    return '<th data-t108-field="'+key+'" data-dual-kind="'+(kind||'multi')+'"'+
      (sorted?' aria-sort="'+(ordering.dir===1?'ascending':'descending')+'"':'')+'>'+esc(label)+'</th>';
  }).join('');
  return '<div class="tablewrap dual-table-wrap" data-scroll-key="'+DUAL_TABLE[side]+'"><table class="dual-table" data-dual-table="'+
    side+'" data-t108-id="'+DUAL_TABLE[side]+'"><thead><tr><th>选</th>'+headers+'</tr></thead><tbody>'+
    (body||'<tr><td colspan="'+(columns.length+1)+'" class="empty">'+esc(empty)+'</td></tr>')+'</tbody></table></div>';
}

function dualTableCell(value,key) {
  const rendered=dualLabel(value);
  const short=key==='input_len'||key==='output_len'?v7short(value):null;
  const title=short&&short!==String(value)?short+' = '+rendered+' Token':rendered;
  return '<td data-t108-value="'+esc(JSON.stringify(value??null))+'" title="'+esc(title)+'">'+esc(rendered)+'</td>';
}

function dualButton(label,action,extra='') {
  return '<button type="button" class="b7plain" data-dual-action="'+action+'" '+extra+'>'+esc(label)+'</button>';
}

function dualQuick(view) {
  const model=dual.quick.model;
  const options=view.models.map(v=>'<option value="'+esc(v)+'"'+(model===v?' selected':'')+'>'+esc(v)+'</option>').join('');
  // A refresh may remove the last matching Run. Never silently broaden to all models.
  const missing=model&&!view.models.includes(model)?'<option selected disabled value="'+esc(model)+'">'+esc(model)+'（暂无记录）</option>':'';
  return '<label>模型 <select data-dual-quick="model" title="'+esc(model||'全部模型')+'"><option value="">全部模型</option>'+
    missing+options+'</select></label>'+['phase','input_len','prefix_ratio'].map(key=>{
    const values=[...new Set(view.catalog.map(group=>String(dualWorkValue(group,key))))].sort((a,b)=>a.localeCompare(b,'zh-CN',{numeric:true}));
    const name=DUAL_LOAD.find(c=>c[0]===key)[1];
    return '<label>'+esc(name)+' <select data-dual-quick="'+key+'"><option value="">全部</option>'+
      values.map(v=>'<option value="'+esc(v)+'"'+(dual.quick[key]===v?' selected':'')+'>'+
        esc(key==='input_len'&&v7short(v)!==v?v+' ('+v7short(v)+')':v)+'</option>').join('')+'</select></label>';
  }).join('')+'<div class="dual-search"><label>工况搜索 <input type="search" data-dual-quick="query" value="'+esc(dual.quick.query)+
    '" placeholder="编号、Token 等" title="工况编号 / Token（支持 128K） / N/C/R/G"></label>'+
    dualButton('搜索','search')+dualButton('重置','reset-work')+'</div>';
}

function dualWorkPanel(view) {
  const body=view.ordered.slice((dual.page-1)*dual.size,dual.page*dual.size).map(group=>
    '<tr class="'+(view.work?.key===group.key?'dual-selected':'')+'"><td><input type="radio" name="dual-work" data-dual-work="'+
    esc(group.key)+'" aria-label="选择'+group.label+'" '+(view.work?.key===group.key?'checked':'')+'></td>'+
    DUAL_WORK_COLUMNS.map(([key])=>dualTableCell(dualWorkValue(group,key),key)).join('')+'</tr>').join('');
  const types={unavailable:'对比数据暂不可用，请刷新。',ungoverned:'基线管理尚未启用，请管理员核对初始化状态。'};
  const empty=types[view.projection.state]||(view.catalog.length?'无匹配工况':'暂无满足同工况对比条件的基线');
  return '<section class="b7card dual-panel dual-work-panel"><h2>工况选择</h2><div class="dual-toolbar dual-filters">'+dualQuick(view)+'</div><p class="dual-summary">共 '+
    view.catalog.length+' 个工况 · 当前 '+view.ordered.length+' 个'+(view.pending.length?' · '+dualButton('负载参数待核 '+view.pending.length+' 条','pending'):'')+'</p>'+
    dualTable('work',DUAL_WORK_COLUMNS,body,empty)+'<div class="dual-toolbar dual-pager"><select data-dual-size aria-label="每页条数">'+
    [6,12,24,50].map(n=>'<option value="'+n+'"'+(n===dual.size?' selected':'')+'>'+n+' 条/页</option>').join('')+'</select><div class="dual-page-nav">'+
    dualButton('上一页','previous',dual.page===1?'disabled':'')+'<span>'+dual.page+' / '+view.pages+'</span>'+
    dualButton('下一页','next',dual.page===view.pages?'disabled':'')+'</div></div></section>';
}

function dualPairPanel(view) {
  const columns=DUAL_SIDE_COLUMNS;
  const panes=Object.keys(DUAL_PATHS).map(side=>{
    const head='<div class="dual-side" data-dual-pane="'+side+'"><h3>'+DUAL_NAME[side]+' <small>'+view.choices[side].length+
      ' / '+(view.work?.[side]??0)+' 条</small></h3>';
    if(dual.quick.model&&view.work?.[side]===0){
      return head+'<p class="dual-summary">该模型在此路径暂无记录</p></div>';
    }
    const body=view.rows.map(row=>{
      const items=row[side], available=row.hit[side]&&items.length===1, record=available?items[0]:null;
      const selected=record&&record.identity===dual[side];
      const reason=items.length>1?'数据异常':items.length?'已过滤':'待补';
      const core=row.ma[0]||row.native[0];
      return '<tr data-dual-row="'+row.slot+'" class="'+(selected?'dual-selected':'')+'"><td>'+
        (available?'<input type="radio" name="dual-'+side+'" data-dual-side="'+side+'" data-dual-run="'+esc(record.identity)+
          '" aria-label="选择 '+DUAL_NAME[side]+' '+esc(record.runId)+'" '+(selected?'checked':'')+'>':'')+'</td>'+
        columns.map(([key])=>{
          if (key==='detail') return '<td>'+(available?dualButton('详情','detail','data-dual-id="'+esc(record.identity)+'"'):
            items.length>1?dualButton('异常','collision','data-dual-slot="'+row.slot+'" data-dual-side="'+side+'"'):'')+'</td>';
          if (!available&&key==='qps') return '<td class="dual-placeholder" title="'+reason+'">'+reason+'</td>';
          return dualTableCell(dualSideValue(available?record:
            Object.hasOwn(core?.env||{},key)||Object.hasOwn(core?.strategy||{},key)?core:null,key));
        }).join('')+'</tr>';
    }).join('');
    const selected=view.selected[side];
    return head+dualTable(side,columns,body,view.work?'无匹配环境及策略':'请先选择工况')+
      '<p class="dual-summary">'+(selected?'已选 '+esc(selected.runId)+' · '+esc(dualSideValue(selected,'model'))+
        (dualHasObservedDifference(selected)?' · 实测数据与测试计划不同':''):'未选记录')+'</p></div>';
  }).join('');
  return '<section class="b7card dual-panel"><h2>双路径数据选择</h2><div class="dual-toolbar"><span>'+
    (view.work?esc(view.work.label+' · '+DUAL_LOAD.map(([key])=>dualLabel(view.work.load[key].value)).join(' / ')):'请选择工况')+
    '</span>'+dualButton('清除选择','clear-pair',view.selected.ma||view.selected.native?'':'disabled')+'</div>'+
    '<div class="dual-panes">'+panes+'</div></section>';
}

const dualMetricText=(item,metric)=>item.status==='known'?fmt(metric.unit==='%'?item.value*100:item.value,6):
  esc(DUAL_STATUS[item.status]||'未知');
const dualDiffText=n=>n===null?'—':(n>0?'+':'')+n.toFixed(2)+'%';

function dualMetricPanel(view) {
  const choices=view.applicable.map(m=>'<label><input type="checkbox" data-dual-metric="'+m.key+'" '+
    (dual.metrics.has(m.key)?'checked':'')+'> '+esc(m.label)+'</label>').join('');
  const selected=view.selected.ma&&view.selected.native;
  const controls='<div class="dual-toolbar">'+dualButton('全选','all-metrics')+dualButton('清空','no-metrics')+
    dualButton('配置差异','differences',selected?'':'disabled')+
    dualButton('导出 CSV','export',selected&&view.outputs.length&&!dual.error?'':'disabled')+'</div>';
  let results='<p class="dual-summary">'+(selected?'请选择至少一个指标。':'请选择 MA 和昇腾各一条有效基线。')+'</p>';
  if (view.outputs.length) {
    const lines=view.outputs.map(({metric,a,b,reason,difference,winner})=>'<tr><th scope="row">'+esc(metric.label)+'</th><td>'+
      esc(metric.unit)+'</td>'+[['ma',a],['native',b]].map(([side,item])=>'<td class="'+(winner===side?'dual-better':'')+
        '" title="'+esc(item.value??DUAL_STATUS[item.status])+'">'+dualMetricText(item,metric)+'</td>').join('')+
      '<td title="'+esc(reason||'MA 相对昇腾')+'">'+dualDiffText(difference)+(reason?'<small> '+esc(reason)+'</small>':'')+'</td></tr>').join('');
    const charts=view.outputs.map(({metric,a,b,winner})=>{
      const max=Math.max(a.value??0,b.value??0)||1;
      return '<div class="dual-chart"><h3>'+esc(metric.label)+' ('+esc(metric.unit)+')</h3>'+
        [['ma',a],['native',b]].map(([side,item])=>'<div class="dual-barline '+side+(winner===side?' dual-better':'')+
          '"><span>'+DUAL_NAME[side]+'</span><div class="dual-track"><div class="dual-bar" style="width:'+
          ((item.value??0)/max*100)+'%"></div></div><span title="'+esc(item.value??'')+'">'+dualMetricText(item,metric)+'</span></div>').join('')+'</div>';
    }).join('');
    const delta=['env','strategy','optional'].some(key=>JSON.stringify(view.selected.ma[key])!==JSON.stringify(view.selected.native[key]));
    const caution=[view.selected.ma,view.selected.native].some(dualHasObservedDifference);
    const notes=[delta?'配置或测试策略存在登记差异，当前结果仅描述数值差异。':'',
      caution?'实测数据与测试计划不同，可在详情核对。':''].filter(Boolean);
    results=(notes.length?'<p class="dual-summary">'+esc(notes.join(' '))+'</p>':'')+
      '<div class="dual-results"><div class="b7scroll"><table class="dual-metric-table" data-t108-static><thead><tr><th>指标</th><th>单位</th><th>MA</th>'+
      '<th>昇腾</th><th>MA 相对昇腾</th></tr></thead><tbody>'+lines+'</tbody></table></div><div class="dual-charts">'+charts+'</div></div>';
  }
  return '<section class="b7card dual-panel"><h2>性能指标对比</h2><div class="dual-choices">'+choices+'</div>'+controls+results+'</section>';
}

function renderDualPath() {
  const view=dual.view=dualPrepare();
  return '<div class="dual-path-scope">'+head('双路径对比','',v7btn('‹ 返回基线对比','goto-compare')+baselineHeatmap.openButton+dualButton('刷新数据','refresh'),'PERFORMANCE LAB')+
    (dual.error?note(esc(dual.error),'warning'):'')+dualWorkPanel(view)+dualPairPanel(view)+dualMetricPanel(view)+'</div>';
}

function dualHasObservedDifference(record) {
  return [['input_len','actual_input'],['output_len','actual_output'],['data_num','total_req'],['concurrency','max_concurrency']]
    .some(([config,report])=>record.observed?.[report]!=null&&record.load[config]?.value!=null&&
      Number(record.observed[report])!==Number(record.load[config].value));
}

function dualDetails(record) {
  const pairFields=[...DUAL_ENV,...DUAL_STRATEGY,...DUAL_OPTIONAL];
  const details=record.load?DUAL_LOAD.map(([key,label])=>{
    const item=record.load[key];
    return [label,dualLabel(item.value===null?DUAL_STATUS[item.status]:item.value)+' · '+item.source];
  }):[];
  return '<p>'+esc([DUAL_KIND[record.kind],record.runId,record.releaseId,record.suiteId,'配置版本 '+dualLabel(record.version)].filter(Boolean).join(' · '))+
    '</p>'+(record.issues?.length?note(esc(record.issues.join('；')),'warning'):'')+
    '<h3>实际执行配置</h3>'+kv(details)+'<h3>报告统计</h3>'+kv(DUAL_OBSERVED.map(([key,label])=>[label,dualLabel(record.observed?.[key])]))+
    '<h3>环境与测试策略</h3>'+kv(pairFields.map(([key,label])=>[label,dualLabel(record.env?.[key]??record.strategy?.[key]??record.optional?.[key])]))+
    (record.strategy?.mode==='fixed'?kv([['参考 TTFT (s)',dualLabel(record.targets?.ttft)],['参考 TPOT (ms)',dualLabel(record.targets?.tpot)]]):'');
}

function dualDiffDetails(ma,native) {
  const fields=[...DUAL_ENV,...DUAL_STRATEGY,...DUAL_OPTIONAL];
  const missing=v=>v==null||v===''||v==='LEGACY_UNREGISTERED';
  return '<p>'+esc(ma.runId+' / '+ma.releaseId+' · '+native.runId+' / '+native.releaseId)+'</p><div class="b7scroll">'+
    '<table class="dual-metric-table" data-t108-static><thead><tr><th>字段</th><th>MA</th><th>昇腾</th><th>说明</th></tr></thead><tbody>'+
    fields.map(([key,label])=>{
      const get=r=>r.env?.[key]??r.strategy?.[key]??r.optional?.[key];
      const [a,b]=[get(ma),get(native)];
      const state=missing(a)&&missing(b)?'双方未登记':missing(a)||missing(b)?'一侧未登记':
        a===b?(a==='NA'?'均不适用':'登记值相同'):'已知差异';
      return '<tr>'+[label,dualLabel(a),dualLabel(b),state].map(dualTableCell).join('')+'</tr>';
    }).join('')+'</tbody></table></div>'+dualDetails(ma)+dualDetails(native);
}

function dualExport(view) {
  if (!view.work||!view.outputs.length||dual.error) return;
  const {ma,native}=view.selected, rows=[
    ['工况',view.work.label],...DUAL_LOAD.map(([key,label])=>[label,view.work.load[key].value==='NA'?'不适用':view.work.load[key].value]),
    [],['字段','MA','昇腾'],['代表 Run',ma.runId,native.runId],['发布 ID',ma.releaseId,native.releaseId],
    ['测试套',ma.suiteId,native.suiteId],['测试配置版本',ma.version,native.version],
    ...[...DUAL_ENV,...DUAL_STRATEGY,...DUAL_OPTIONAL].map(([key,label])=>[label,
      ...[ma,native].map(record=>{const value=dualSideValue(record,key);return value==='未知'?'':value;})]),
    ...DUAL_OBSERVED.map(([key,label])=>[label,ma.observed?.[key],native.observed?.[key]]),
    [],['指标','单位','MA','昇腾','MA 相对昇腾 (%)','优值侧','说明']
  ];
  function metricValue(item,m) {
    return item.status==='known'?(m.unit==='%'?item.value*100:item.value):item.status==='na'?'不适用':'';
  }
  for (const {metric,a,b,difference,winner,reason} of view.outputs) {
    rows.push([metric.label,metric.unit,metricValue(a,metric),metricValue(b,metric),difference??'',
      winner?DUAL_NAME[winner]:'',reason||(difference===null?'分母为 0 或差异值不可表示':'')]);
  }
  const field=value=>{
    let text=String(value??'');
    if (typeof value==='string'&&/^[\s\uFEFF]*[=+@-]/.test(text)) text="'"+text;
    return '"'+text.replace(/"/g,'""')+'"';
  };
  download('双路径对比.csv','\ufeff'+rows.map(row=>row.map(field).join(',')).join('\r\n'),'text/csv;charset=utf-8');
}

function dualRefresh() {
  if (!LAB_SHARED.mode) return false;
  try {
    const prior=LAB_SHARED.comparison(), refreshed=LAB_SHARED.refresh(true), oldError=dual.error;
    dual.error=LAB_SHARED.comparison()?'':'暂时无法读取对比数据，请检查连接后刷新。';
    if (refreshed) {lcSync(JSON.stringify(refreshed));LAB_SHARED.observe(DB);}
    return Boolean(refreshed)||(!prior&&Boolean(LAB_SHARED.comparison()))||oldError!==dual.error;
  } catch (_) {
    dual.error='暂时无法读取最新数据，已暂停导出。请刷新重试。';
    return true;
  }
}

const dualGoBefore=go;
go=function(view) {
  if (!LC_ADMIN&&view==='caseCompare'&&S.view!==view) {
    if(S.view==='compare' && LAB_SHARED.mode && LAB_SHARED.canValidateMemberSnapshot()){
      if(!lcFresh('dual'))return;
      dual.error=LAB_SHARED.comparison()?'':'暂时无法读取对比数据，请检查连接后刷新。';
    }else dualRefresh();
  }
  return dualGoBefore(view);
};

function dualScroll(event) {
  const pane=event.target.closest?.('[data-dual-pane]');
  if (!pane||!event.target.matches('.dual-table-wrap')) return;
  const other=document.querySelector('[data-dual-pane="'+(pane.dataset.dualPane==='ma'?'native':'ma')+'"] .dual-table-wrap');
  if (other&&Math.abs(other.scrollTop-event.target.scrollTop)>0.5) other.scrollTop=event.target.scrollTop;
}
document.addEventListener('scroll',dualScroll,true);
function dualRefreshVisible() {
  if (S.view==='caseCompare'&&!LC_ADMIN&&!document.hidden&&dualRefresh()) render();
}
window.addEventListener('focus',dualRefreshVisible);
document.addEventListener('visibilitychange',dualRefreshVisible);

document.addEventListener('change',event=>{
  const el=event.target;
  if (el.matches('select[data-dual-quick]')) {dual.quick[el.dataset.dualQuick]=el.value.trim();dual.page=1;}
  else if (el.dataset.dualSize!==undefined) {dual.size=Number(el.value);dual.page=1;}
  else if (el.dataset.dualWork!==undefined) {dual.work=el.dataset.dualWork;dualClearPair();}
  else if (el.dataset.dualRun!==undefined) dual[el.dataset.dualSide]=el.dataset.dualRun;
  else if (el.dataset.dualMetric!==undefined) {
    if (el.checked) dual.metrics.add(el.dataset.dualMetric);
    else dual.metrics.delete(el.dataset.dualMetric);
  } else return;
  render();
});
// Tab can leave via either button. Only commit when focus leaves the whole search group.
document.addEventListener('focusout',event=>{
  const group=event.target.closest('.dual-search'), next=event.relatedTarget;
  if (!group||group.contains(next)) return;
  const query=group.querySelector('[data-dual-quick="query"]').value.trim();
  if (query===dual.quick.query) return;
  function commit() {
    dual.quick.query=query;
    dual.page=1;
  }
  // Outside actions (e.g. Next) need the new filter, but must receive their click
  // before render replaces the target. A render may itself blur a removed control.
  if (next) commit();
  function repaint() {
    if (!group.isConnected||S.view!=='caseCompare') return;
    if (next?.matches(':active')) return requestAnimationFrame(repaint);
    if (!next) commit();
    render();
  }
  setTimeout(repaint,0);
});
document.addEventListener('keydown',event=>{
  if (event.key==='Enter'&&!event.isComposing&&event.target.matches('[data-dual-quick="query"]')) {
    event.preventDefault();
    dual.quick.query=event.target.value.trim();dual.page=1;render();
  }
});
document.addEventListener('click',event=>{
  const el=event.target.closest('[data-dual-action]');
  if (!el||el.disabled||S.view!=='caseCompare') return;
  const view=dual.view;
  switch (el.dataset.dualAction) {
    case 'search':dual.quick.query=document.querySelector('[data-dual-quick="query"]').value.trim();dual.page=1;break;
    case 'reset-work':
      for (const key of Object.keys(dual.quick)) dual.quick[key]='';
      dual.sort.work=null;dual.page=1;t108Clear(DUAL_TABLE.work,false);break;
    case 'previous':dual.page--;break;
    case 'next':dual.page++;break;
    case 'clear-pair':dual.ma=dual.native=null;break;
    case 'all-metrics':for (const m of view.applicable) dual.metrics.add(m.key);break;
    case 'no-metrics':for (const m of view.applicable) dual.metrics.delete(m.key);break;
    case 'refresh':dualRefresh();break;
    case 'export':if (dualRefresh()) render();dualExport(dual.view);return;
    case 'pending':
      openDrawer('负载参数待核',dualIssueSummary(view.pending)+'。以下基线暂不参加严格对比，仍可查询。展开查看具体字段和来源。',view.pending.map(r=>
        '<details><summary>'+esc(r.runId+' · '+dualLabel(r.issues.join('；')))+'</summary>'+dualDetails(r)+'</details>').join(''),
      button('关闭','close-drawer'));return;
    case 'detail': {
      const r=view.work.records.find(r=>r.identity===el.dataset.dualId);
      if (r) openDrawer('基线配置及来源','',dualDetails(r),button('关闭','close-drawer'));return;
    }
    case 'differences':
      if (view.selected.ma&&view.selected.native) openDrawer('双路径配置差异','',
        dualDiffDetails(view.selected.ma,view.selected.native),button('关闭','close-drawer'));return;
    case 'collision': {
      const row=view.all.find(r=>String(r.slot)===el.dataset.dualSlot);
      if (row) openDrawer('同一路径存在多条基线','此工况有多条当前基线，请管理员核对',row[el.dataset.dualSide].map(dualDetails).join(''),
        button('关闭','close-drawer'));return;
    }
    default:return;
  }
  render();
});
