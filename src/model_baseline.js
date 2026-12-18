
// V1.0.9: source-guided baseline replica, isolated from established design and release workflows.
const B7={scope:'published',reportScene:'',reportLength:'',reportPrefix:'',h:{model:'',version:'',scene:'',phase:'',device:'',cards:'',path:'',q:''},applied:null,page:1,size:50,sort:'',dir:1,compare:{},picked:new Set(),compareMode:'multi',metrics:['perout','ttft','tpot'],cmpPage:1,version:'0.32.0.RC1',hw:'Atlas 800I A3 Server',reportPath:'',reportModel:'',showTheory:false,reportMetric:'perout',openModels:new Set([V41]),zoom:{},chartDefs:{}};
B7.applied={...B7.h};
const V7BASE=['overview','history','compare','performanceAnalysis','versions','hardware','features','caseCompare','heatmap'];
labels.heatmap=['模型性能基线','基线热力图'];
labels.performanceAnalysis=['模型性能基线','性能分析'];
labels.caseCompare=['模型性能基线','双路径对比'];
const v7btn=(t,a,extra='',red=false)=>`<button class="${red?'b7red':'b7plain'}" data-b7="${a}" ${extra}>${t}</button>`;
const v7key=r=>r.__result||`${r['交付页签']}:${r['交付行号']}`;
let V7_CACHE=null;
const v7rows=()=>{if(!V7_CACHE)V7_CACHE=baselineLoadRows(visibleHistory9().map(v7fact));return V7_CACHE;};
const v7raw=(r)=>{let t=D.raw[r['交付页签']],row=t?.[Number(r['交付行号'])-1];if(!t||!row)return {};return Object.fromEntries(t[0].map((k,i)=>[(k||'未拍摄表头').replace(/^\*/,''),row[i]]))};
const v7val=(raw,...keys)=>{for(let k of keys){let x=raw[k];if(x!==null&&x!==undefined&&x!=='')return x}return null};
const v7n=x=>x!==null&&x!==''&&x!==undefined&&Number.isFinite(Number(x))?Number(x):null;
const v7disp=x=>x===null||x===''||x===undefined?'—':typeof x==='number'?String(x):String(x);
const v7short=x=>{let n=v7n(x);if(n!==null&&n>=1024&&n%1024===0)return `${n/1024}K`;return v7disp(x)};
const v7opts=(rs,k)=>[...new Set(rs.map(r=>r[k]).filter(x=>x!==null&&x!==undefined&&x!==''))].map(String).sort((a,b)=>a.localeCompare(b,'zh-CN',{numeric:true}));
const v7route=r=>r.path==='ASCEND_NATIVE'?'昇腾':r.path==='MA_SERVICE'?'MA':'原测试路径未确认';
const V7ROUTES=[['ASCEND_NATIVE','昇腾（已确认/发布）'],['MA_SERVICE','MA'],['UNKNOWN','原测试路径未确认']];
function v7fact(r){let raw=v7raw(r),f=perfHistory(r),res=r.__result?DB.results.find(x=>x.id===r.__result):null,s=res?suiteOf(res.suiteId):null,c=resultCase102(s,res),v=res?.values||{};return {key:v7key(r),r,raw,model:r['模型原名'],version:r['行级版本'],scene:s?scene9(s.profile,c):r['场景'],phase:r['测试方式'],device:r['设备'],product:s?.profile?.product_combination||v7val(raw,'产品形态','产品组合'),deploy:r['部署形态'],pi:r['P实例'],di:r['D实例'],pc:r['P卡'],dc:r['D卡'],cards:r['卡数'],quant:r['量化格式'],parallel:r['并行策略'],context:r['上下文长度'],input:r['名义输入Token']??v7val(raw,'输入序列','输入长度'),output:r['名义输出Token']??r['匹配输出Token']??v7val(raw,'输出序列','输出长度'),prefixRatio:f.prefix,sourceCache:r['匹配比例%'],cttft:r['卡TTFT(s)'],ctpot:r['卡TPOT(ms)'],ain:r['实测平均输入原值'],aout:r['实测平均输出原值'],configured:v7val(raw,'配置Prefix Cache命中率','设置的Prefix Cache命中率'),n:r['总请求数'],c:r['最大并发'],sysc:v.system_concurrency??v7val(raw,'系统并发数'),rate:r['请求频率'],ttft:r['TTFT均值(ms)'],ttft90:r['TTFT P90(ms)'],tpot:r['TPOT均值(ms)'],tpot90:r['TPOT P90(ms)'],time:v.e2e??v7val(raw,'E2E时间(s)'),in:r['输入吞吐'],perin:v.input_tps_per_card??v7val(raw,'单卡输入吞吐(tps)','单卡输入吞吐'),out:r['输出吞吐'],perout:v.output_tps_per_card??v7val(raw,'单卡输出吞吐(tps)','单卡输出吞吐'),total:r['E2E吞吐'],pertotal:v.e2e_tps_per_card??v7val(raw,'单卡E2E吞吐(tps)','单卡E2E吞吐'),qps:r['QPS'],reqIn:v.input_token_throughput_avg,reqOut:v.output_token_throughput_avg,prefill:v.prefill_token_throughput,metricMeta:res?.metricProvenance||{},strategy:s?(s.profile.mode==='fixed'?'固定负载':'固定SLO'):'原测试策略未确认',path:routeOf(r),config:v7val(raw,'配置参数','参数配置','未拍摄表头'),status:f.status,source:f.source,caseid:f.caseId,dataType:baselineKind10(r),searchGroup:c?groupFor(s,c):null,goodput:goodput10(res),theory:isTheory(r),actualcache:f.cacheActual,success:f.success,joint:f.joint};}
const V7FIELDS=[
  ['model','模型'],['version','软件版本'],['scene','场景'],['phase','测试方式'],['path','测试路径'],
  ['input','输入长度'],['output','输出长度'],['prefixRatio',PREFIX_LABEL],['n',M8.total_req.header],
  ['c',M8.max_concurrency.header],['rate',M8.request_rate.header],['prefixCount','前缀数量'],
  ['product','产品组合'],['device','设备'],['deploy','部署形态'],['pi','P实例数'],['di','D实例数'],
  ['pc','P卡数'],['dc','D卡数'],['cards','卡数'],['quant','数据格式'],['parallel','并行策略'],
  ['context','上下文长度'],['cttft','卡TTFT(s)'],['ctpot','卡TPOT(ms)'],['ain','平均输入(Token)'],
  ['aout','平均输出(Token)'],['configured','原表缓存配置字段'],['sysc','系统并发数(个)'],
  ['ttft','TTFT平均(ms)'],['ttft90','TTFT P90(ms)'],['tpot','TPOT平均(ms)'],['tpot90','TPOT P90(ms)'],
  ['time','E2E时间(s)'],['in','输入吞吐(tps)'],['perin','单卡输入吞吐(tps/card)'],
  ['out','输出吞吐(tps)'],['perout','单卡输出吞吐(tps/card)'],['total','E2E吞吐(tps)'],
  ['pertotal','单卡E2E吞吐(tps/card)'],['qps','QPS(req/s)'],['reqIn',M8.input_token_throughput_avg.header],
  ['reqOut',M8.output_token_throughput_avg.header],['prefill',M8.prefill_token_throughput.header],
  ['success',M8.success_rate.header],['joint',M8.joint_slo_rate.header],['actualcache',M8.actual_cache_rate.header],
  ['config','配置参数'],['features','特性开关'],['caseid','标准Case'],['dataType','数据类型'],
  ['goodput','Goodput(req/s) · 最终确认'],['status','数据性质 / 验收'],['source','原始来源']
];
for(let m of METRICS8){let col=V7FIELDS.find(a=>a[0]===m.baseKey);if(col)col[1]=m.header;}
const V7CMP=[['model','模型'],['version','版本'],['device','硬件'],['cards','卡数'],['scene','场景'],['seq','输入/输出'],['prefixRatio',PREFIX_LABEL],['phase','测试方式'],['path','测试路径'],['quant','数据格式'],['parallel','并行策略'],['config','配置参数'],['perout',M8.output_tps_per_card.header],['tpot','TPOT(ms)'],['ttft','TTFT(ms)']];
const V7_COMPARE_FIELDS = V7CMP.flatMap(column => column[0] === 'prefixRatio' ? [
  column,
  ['requestConcurrency', '请求数 / 并发', '总请求数 / 本次测试结果报告中的最大并发数'],
  ['rate', M8.request_rate.header],
  ['prefixCount', '前缀数量'],
] : [column]);

function compareValue(value) {
  const display = String(value ?? '').trim();
  if (/^(不适用|N\/?A)$/i.test(display)) return '不适用';
  return display && display !== '—' && display !== '-' ? display : '未知';
}

const BASELINE_LOAD_LABELS = {rate: M8.request_rate.header, prefixCount: '前缀数量'};
const BASELINE_RATE_HEADERS = new Set(alias.request_rate.map(normHeader8));
const BASELINE_COUNT_HEADERS = new Set(['prefix_num', ...alias.prefix_num].map(normHeader8));
const baselineLoadText = value => String(value ?? '').trim();

function baselineLoadValue(input, source, detail, integer = false) {
  const text = baselineLoadText(input);
  const item = {value: null, status: 'unknown', source, detail};
  if (/^(不适用|N\/?A)$/i.test(text)) return {...item, status: 'notApplicable'};
  if (!text || ['—', '-', '未知', '未采集', '待绑定'].includes(text)) {
    return {...item, detail: [detail, '未记录字段值'].filter(Boolean).join(' · ')};
  }
  const numeric = /^\+?\d{1,3}(?:,\d{3})+(?:\.\d+)?(?:e[+-]?\d+)?$/i.test(text) ? text.replace(/,/g, '') : text;
  const number = Number(numeric);
  if (!/^\+?(?:\d+(?:\.\d*)?|\.\d+)(?:e[+-]?\d+)?$/i.test(numeric) ||
      !Number.isFinite(number) || (integer && !Number.isSafeInteger(number))) return {...item, status: 'invalid'};
  return {value: number, status: 'known', source, detail};
}

function baselineReportedLoad(raw, headers, source, reference, integer = false) {
  const entries = Object.entries(raw || {}).filter(([key, value]) =>
    headers.has(normHeader8(key)) && baselineLoadText(value));
  if (!entries.length) return baselineLoadValue(null, source, reference, integer);
  const detail = [reference, ...entries.map(([name, value]) => name + ' = ' + value)].filter(Boolean).join(' · ');
  const values = entries.map(([, value]) => baselineLoadValue(value, source, detail, integer));
  const supplied = values.filter(value => value.status !== 'unknown');
  const first = supplied[0] || values[0];
  if (supplied.some(value => value.status !== first.status || value.value !== first.value)) {
    return {...first, status: 'conflict', value: null};
  }
  return first;
}

function baselineReadConfig(suite, run, snapshots, fingerprints) {
  const fields = Object.entries(run.raw || {});
  const collected = (saved, labels, normalize) => new Set(
    [saved, ...fields.filter(([key]) => labels.includes(normHeader8(key))).map(([, value]) => value)]
      .map(baselineLoadText).filter(Boolean).map(normalize)
  );
  const versionId = value => value.replace(/^V/i, '');
  const versions = collected(run.configVersion, ['配置版本', 'config_version', 'configversion'], versionId);
  const hashes = collected(run.configFingerprint, ['配置指纹', 'config_fingerprint', 'configfingerprint'], value => value);
  const unavailable = {detail: '缺少可唯一关联的冻结版本或指纹'};
  if ((!versions.size && !hashes.size) || versions.size > 1 || hashes.size > 1) return unavailable;
  if (hashes.size && typeof configFingerprint105 !== 'function') return unavailable;
  const candidates = snapshots.filter(snapshot => {
    if (!snapshot || !Array.isArray(snapshot.rows) || !snapshot.profile ||
        snapshot.id !== suite.id || snapshot.route !== suite.route ||
        (versions.size && !versions.has(versionId(baselineLoadText(snapshot.version))))) return false;
    if (!hashes.size) return true;
    if (!fingerprints.has(snapshot)) fingerprints.set(snapshot, configFingerprint105(snapshot));
    return hashes.has(fingerprints.get(snapshot));
  });
  if (candidates.length !== 1 || !run.name) return unavailable;
  const binding = baselineBinding103(run);
  const matchesCase = row => !run.caseId || row.case_id === run.caseId;
  const frozenRows = candidates[0].rows.filter(row => row.name === run.name && matchesCase(row));
  let row = frozenRows.length === 1 ? frozenRows[0] : null;
  if (binding) {
    // Reclassification gives the binding a new name and keeps the original execution name separately.
    const linked = row && binding.linkedExecutionName === run.name;
    row = matchesCase(binding) && (binding.name === run.name || linked) ? binding : null;
  }
  if (!row) return {detail: '冻结记录与运行名称或 Case 无法唯一关联'};
  const source = binding ? '已有基线绑定' : '冻结执行配置';
  const bindingSource = run.baselineSource || DB.baselineGovernance?.bindings?.[run.id]?.source ||
    baselineEntry103(run)?.baselineSource;
  const detail = [suite.id, '配置 ' + candidates[0].version, run.name, binding && bindingSource].filter(Boolean).join(' · ');
  return {row, snapshot:candidates[0], source, detail, executedRate: Boolean(binding && baselineLoadText(bindingSource))};
}

function baselineLoadEvidence(fact, run, suite, snapshots, fingerprints, sourceFact) {
  const unavailable = detail => ({value: null, status: 'unknown', source: '', detail});
  const unresolved = detail => ({rate: unavailable(detail), prefixCount: unavailable(detail)});
  if (!run || !suite) return unresolved('缺少唯一关联的活动 Run 或测试套');
  const raw = run.raw || {};
  const groups = reportColumnGroups(raw);
  if (reportIdentityKeys.some(k=>groups.get(k)?.conflict)) return unresolved('报告关联字段冲突');
  const reportedSuite = baselineLoadText(lookup(raw, 'suite_id'));
  const reportedPath = baselineLoadText(lookup(raw, 'profile_route'));
  if ((fact.r.__suite && fact.r.__suite !== suite.id) ||
      (fact.path !== 'UNKNOWN' && fact.path !== suite.route) ||
      (reportedSuite && reportedSuite !== suite.id) ||
      (reportedPath && reportedPath !== suite.route && reportedPath !== routeText(suite.route))) {
    return unresolved('来源记录与测试套或测试路径不一致');
  }

  const config = baselineReadConfig(suite, run, snapshots, fingerprints);
  const reference = [run.file, run.rowIndex && '第 ' + run.rowIndex + ' 行', run.id].filter(Boolean).join(' · ');
  let rate = baselineReportedLoad(raw, BASELINE_RATE_HEADERS, '结果报告', reference);
  if (rate.status === 'unknown') {
    rate = baselineLoadValue(run.values?.request_rate, '结果报告',
      [reference, run.metricProvenance?.request_rate?.field].filter(Boolean).join(' · '));
  }
  if (rate.status === 'unknown' && sourceFact) {
    const key = v7key(sourceFact);
    const historical = baselineReportedLoad(v7raw(sourceFact), BASELINE_RATE_HEADERS, '历史原值', key);
    rate = historical.status === 'unknown' ?
      baselineLoadValue(sourceFact['请求频率'], '历史原值', key + ' · 请求频率') : historical;
  }
  if (config.executedRate) {
    const bound = baselineLoadValue(config.row.request_rate, config.source, config.detail);
    if (rate.status === 'unknown' && ['known', 'notApplicable'].includes(bound.status)) rate = bound;
    else if (['known', 'notApplicable'].includes(rate.status) && ['known', 'notApplicable'].includes(bound.status) &&
        (rate.status !== bound.status || rate.value !== bound.value)) {
      rate = {...rate, status: 'conflict', detail: rate.detail + '；' + bound.detail + ' · ' + (bound.value ?? '不适用')};
    }
  }

  let prefixCount = config.row ?
    baselineLoadValue(config.row.prefix_num, config.source, config.detail, true) : unavailable(config.detail);
  const reportedCount = baselineReportedLoad(raw, BASELINE_COUNT_HEADERS, '结果报告', reference, true);
  if (reportedCount.status === 'conflict' ||
      (['known', 'notApplicable'].includes(prefixCount.status) &&
       ['known', 'notApplicable'].includes(reportedCount.status) &&
       (prefixCount.value !== reportedCount.value || prefixCount.status !== reportedCount.status))) {
    prefixCount = {...prefixCount, value: null, status: 'conflict',
      detail: [prefixCount.detail && prefixCount.detail + ' · ' + baselineLoadDisplay(prefixCount),
        reportedCount.detail].filter(Boolean).join('；')};
  }
  return {rate, prefixCount};
}

function baselineLoadRows(facts) {
  const runs = new Map(), sources = new Map(), snapshots = new Map(), fingerprints = new Map();
  const suites = new Map(DB.suites.map(suite => [suite.id, suite]));
  const historical = new Map(BASE_HISTORY.map(fact => [v7key(fact), fact]));
  for (const run of DB.results) {
    if (!isBaselinePublished103(run)) continue;
    runs.set(run.id, run);
    if (run.sourceKey) sources.set(run.sourceKey, sources.has(run.sourceKey) ? null : run);
  }
  return facts.map(fact => {
    const run = fact.r.__result ? runs.get(fact.r.__result) : sources.get(fact.key);
    const suite = suites.get(run?.suiteId);
    if (suite && !snapshots.has(suite.id)) snapshots.set(suite.id, [suite, ...(suite.revisions || []).map(revision => revision.snapshot)]);
    const sourceFact = run?.sourceKey && sources.get(run.sourceKey) === run ? historical.get(run.sourceKey) : null;
    const loadEvidence = baselineLoadEvidence(fact, run, suite, snapshots.get(suite?.id), fingerprints, sourceFact);
    return {...fact, rate: loadEvidence.rate.value, prefixCount: loadEvidence.prefixCount.value, loadEvidence};
  });
}

function baselineLoadDisplay(item) {
  const value = item.value != null ? String(item.value) : item.status === 'notApplicable' ? '不适用' : '未知';
  if (item.status === 'conflict') return value + ' · 证据冲突';
  if (item.status === 'invalid') return value + ' · 值无效';
  return value;
}

function baselineLoadDescription(item) {
  return [baselineLoadDisplay(item), item.source, item.detail].filter(Boolean).join(' · ');
}

function baselineMetricScope(record,key,item) {
  const raw=record.run.raw||{}, meta=item.meta||{};
  const declared=raw[key+'_definition']??raw[key+'_scope']??null;
  if (typeof declared==='string'&&declared.trim()) return 'declared:'+declared.trim();
  const field=normHeader8(meta.field||'');
  if (key.endsWith('_per_card')) {
    const phase=record.load.phase.value;
    const expected=phase==='纯P'?'P卡':phase==='纯D'?'D卡':'总卡';
    const declaredCards=raw[key+'_denominator_type']??meta.denominatorType;
    if (declaredCards) return ['总卡','P卡','D卡'].includes(declaredCards)?'cards:'+declaredCards:null;
    const dictionary=M8[key];
    if (dictionary&&[dictionary.header,dictionary.label,dictionary.source].some(n=>normHeader8(n)===field)) return 'cards:'+expected;
    return null;
  }
  if (['prefill_token_throughput','input_token_throughput_avg','output_token_throughput_avg','e2e','success_rate','joint_slo_rate'].includes(key)) {
    const dictionary=M8[key];
    if (dictionary&&[dictionary.header,dictionary.label,dictionary.source,key].some(n=>normHeader8(n)===field)) {
      if (record.run.sourceKey&&['prefill_token_throughput','input_token_throughput_avg','e2e'].includes(key)) return null;
      return 'metric:'+key;
    }
    return null;
  }
  return 'metric:'+key;
}

function baselineCsvValue(row, key) {
  if (key === 'path') return v7route(row);
  if (row.loadEvidence?.[key]?.status === 'notApplicable') return '不适用';
  return row[key] ?? '';
}

function compareRequestConcurrency(row) {
  return compareValue(row.n) + ' / ' + compareValue(row.c);
}

function compareRecords(facts) {
  return facts.map(fact => ({...fact, requestConcurrency: compareRequestConcurrency(fact)}));
}

const V7METRICS=[['perout',M8.output_tps_per_card.label,M8.output_tps_per_card.unit,1],['out','输出吞吐','tps',1],['total','E2E吞吐','tps',1],['pertotal',M8.e2e_tps_per_card.label,M8.e2e_tps_per_card.unit,1],['ttft','TTFT平均','ms',-1],['tpot','TPOT平均','ms',-1],['time','E2E时间','s',-1],['qps','QPS','req/s',1],...METRICS8.filter(m=>['input_token_throughput_avg','output_token_throughput_avg','prefill_token_throughput','input_tps_per_card'].includes(m.key)).map(m=>[m.baseKey,m.label,m.unit,1])];
const V7_COMPARE_METRICS = V7METRICS.flatMap(metric => {
  const percentile = {ttft:M8.ttft_p90, tpot:M8.tpot_p90}[metric[0]];
  return percentile ? [metric, [percentile.baseKey, percentile.label, percentile.unit, -1]] : [metric];
});
const V7COLORS=['#4266b1','#c89639','#a63a40','#438d78','#7768aa','#4d93bb','#b1789d','#8094a8'];
let V7_DEVICES=null;function v7color(device){let all=V7_DEVICES||(V7_DEVICES=v7opts(v7rows(),'device'));return V7COLORS[Math.max(0,all.indexOf(String(device)))%V7COLORS.length]}
function v7pathChip(r){return `<span class="b7path ${r.path==='MA_SERVICE'?'ma':r.path==='ASCEND_NATIVE'?'native':''}">${esc(v7route(r))}</span>`}
function v7select(label,key,options,value,scope='h',wide=false){return `<div class="b7field ${wide?'wide':''}"><label>${esc(label)}</label><select data-b7sel="${scope}" data-k="${key}" aria-label="${esc(label)}">${options.map(o=>{let a=Array.isArray(o)?o:[o,o];return `<option value="${esc(a[0])}" ${String(a[0])===String(value??'')?'selected':''}>${esc(a[1])}</option>`}).join('')}</select></div>`}
function v7all(rs,k,label){return [['',label],...v7opts(rs,k)]}
function baselineHeader(){return '<div class="b7back"><div><strong>模型性能基线</strong><span style="margin-left:12px">· Performance LAB</span></div><span>统一基线 · 性能分析与证据追溯</span></div>'}
function v7note(){return `<div class="b7note">统一模型性能基线 · ${v7rows().length} 条。仅包含已发布固定负载、已有摸高基线、确认发布的自主摸高最终基线。摸高过程及未发布结果请在测试结果工作台查看。626条原始历史事实继续保留，不自动入表；发布不等于SLO已验证。</div>`}
function v7jump(key,value,extra={}){Object.keys(B7.h).forEach(k=>B7.h[k]='');Object.assign(B7.h,extra,{[key]:String(value)});B7.applied={...B7.h};B7.page=1;B7.sort='';go('history')}
function v7tag(k,v,extra='',cls=''){return `<button class="b7tag ${cls}" data-b7="jump" data-k="${k}" data-value="${esc(v)}" ${extra}>${esc(v)}</button>`}
// The overview is rendered before lifecycle.js loads on startup. Resolve the
// source Run using the already-initialized unified read gate, not a later helper.
function overviewRun107(h){return h?.__result?DB.results.find(r=>r.id===h.__result&&isBaselinePublished103(r)):DB.results.find(r=>isBaselinePublished103(r)&&r.sourceKey===`${h?.['交付页签']}:${h?.['交付行号']}`);}
function r2Distribution(title,sub,items){let max=Math.max(1,...items.map(x=>x[1]));return `<section class="b7card r2dist"><div class="r2h"><div><h3>${esc(title)}</h3><p>${esc(sub)}</p></div></div><div class="r2bars">${items.map(([label,n,key,value,color])=>`<div class="r2barline"><div class="r2barlabel"><button class="r2plain" data-b7="jump" data-k="${esc(key)}" data-value="${esc(value)}">${esc(label)}</button><b>${n}<small> 条</small></b></div><div class="r2track"><span style="width:${n/max*100}%;background:${color}"></span></div></div>`).join('')||'<div class="b7mut">暂无已发布记录</div>'}</div></section>`;}
function v7overview(){
 const rs=v7rows(),vers=v7opts(rs,'version').sort((a,b)=>b.localeCompare(a,undefined,{numeric:true})),models=v7opts(rs,'model'),devs=v7opts(rs,'device');
 const nativ=rs.filter(r=>r.path==='ASCEND_NATIVE').length,ma=rs.filter(r=>r.path==='MA_SERVICE').length;
 const fixed=rs.filter(r=>baselineType103(overviewRun107(r.r))==='fixed').length,external=rs.filter(r=>baselineType103(overviewRun107(r.r))==='existing').length,final=rs.filter(r=>baselineType103(overviewRun107(r.r))==='final').length;
 const ordered=rs.slice().sort((a,b)=>String(overviewRun107(b.r)?.publishedAt||'').localeCompare(String(overviewRun107(a.r)?.publishedAt||'')));
 const resetLink='<button class="b7plain" data-release-all="true">查看全部基线 ↗</button>';
 return `<div class="r2intro"><div><div class="r2eyebrow">BASELINE INVENTORY / 01</div><h2>性能资产总览</h2><p>统一查看已发布的性能成果，追溯版本、模型和测试路径。</p></div>${resetLink}</div><div class="b7stats">${[['基线数据',rs.length,'▤','已发布结果，不含过程'],['引擎版本',vers.length,'▱','已覆盖的软件版本'],['模型',models.length,'◇','已发布模型数量'],['硬件',devs.length,'▣','已覆盖的设备类型']].map(([n,v,ic,desc])=>`<div class="b7stat"><label>${n}</label><b>${v}</b><i>${ic}</i><div class="r2statdesc">${desc}</div></div>`).join('')}</div>
 ${!rs.length?'<section class="b7card b7empty"><strong>暂无已发布性能数据</strong>请在测试结果工作台导入并发布结果。<br><button data-view="results" class="b7red" style="margin-top:12px">进入测试结果工作台</button></section>':''}
 <div class="r2distgrid">${r2Distribution('版本分布','按已发布基线记录计数',vers.map((v,i)=>[v,rs.filter(r=>String(r.version)===v).length,'version',v,['#167e91','#7694b8','#8399a8'][i%3]]))}${r2Distribution('测试路径覆盖','按已发布结果统计',[['昇腾',nativ,'path','ASCEND_NATIVE','#167e91'],['MA',ma,'path','MA_SERVICE','#7694b8']])}<section class="b7card r2dist"><div class="r2h"><div><h3>基线构成</h3><p>按基线形成方式统计</p></div></div><div class="r2composition"><div class="r2stack">${[[fixed,'#4588a8'],[external,'#159b99'],[final,'#8295b6']].filter(x=>x[0]>0).map(([n,c])=>`<span style="width:${n/Math.max(rs.length,1)*100}%;background:${c}"></span>`).join('')}</div>${[['固定负载结果',fixed,'#4588a8'],['已有摸高基线',external,'#159b99'],['自主摸高最终基线',final,'#8295b6']].map(([n,v,c])=>`<div class="r2legend"><span><i style="background:${c}"></i>${n}</span><b>${v}</b></div>`).join('')}</div></section></div>
 <section class="b7card flush r2recent"><div class="b7tablehead"><div><strong>最近发布记录</strong><div class="b7mut" style="margin-top:4px">选择模型查看已发布的性能基线</div></div>${resetLink}</div><div class="b7scroll"><table class="b7table"><thead><tr>${['模型','软件版本','Case','测试路径','场景','实际并发','TTFT均值(ms)','TPOT均值(ms)','QPS(req/s)','SLO验证状态','操作'].map(x=>`<th>${x}</th>`).join('')}</tr></thead><tbody>${ordered.slice(0,8).map(r=>{let a=overviewRun107(r.r);return `<tr><td class="model">${v7cell(r,'model')}</td><td>${esc(r.version)}</td><td>${esc(r.caseid||'—')}</td><td>${v7pathChip(r)}</td><td>${esc(r.scene)}</td><td class="r2num">${fmt(r.c,0)}</td><td class="r2num">${fmt(r.ttft,2)}</td><td class="r2num">${fmt(r.tpot,2)}</td><td class="r2num">${fmt(r.qps,4)}</td><td><span class="r2reference">${esc(a?.slo||r.status||'待核验')}</span></td><td><button class="b7link" data-b7="detail" data-key="${esc(r.key)}">详情</button></td></tr>`}).join('')||'<tr><td colspan="11" class="b7empty">暂无数据</td></tr>'}</tbody></table></div></section>
 <section class="b7card flush"><div class="b7tablehead"><strong>版本明细</strong><span class="b7mut">点击模型 / 硬件标签进入查询</span></div>${vers.map(ver=>{let a=rs.filter(r=>String(r.version)===ver);return `<div class="b7vers"><strong>${esc(ver)}</strong><span class="b7num">${a.length} 条</span><div>${v7opts(a,'model').map(m=>v7tag('model',m,`data-version="${esc(ver)}"`)).join('')}</div><div>${v7opts(a,'device').map(m=>v7tag('device',m,`data-version="${esc(ver)}"`,'dev')).join('')}</div></div>`}).join('')}</section><div class="b7hw">${devs.map(d=>{let a=rs.filter(r=>r.device===d);return `<section class="b7hwitem" style="border-left-color:${v7color(d)}"><div class="b7title"><strong>${esc(d)}</strong><span class="b7mut">${a.length} 条 / ${v7opts(a,'model').length} 模型</span></div>${v7opts(a,'model').map(m=>v7tag('model',m,`data-device="${esc(d)}"`)).join('')}</section>`}).join('')}</div>${v7note()}`;
}
function v7queryRows(){let a=B7.applied||B7.h;let rs=v7rows().filter(r=>['model','version','scene','phase','device','cards','path'].every(k=>!a[k]||String(r[k])===a[k])&&(!a.q||[r.model,r.version,r.device,r.quant,r.parallel,r.caseid,r.source,r.config,r.r['备注']].join(' ').toLowerCase().includes(a.q.toLowerCase())));if(B7.sort){let k=B7.sort;rs.sort((a,b)=>{let av=a[k],bv=b[k];if(av==null||av==='')return bv==null||bv===''?0:1;if(bv==null||bv==='')return -1;let n=v7n(av),m=v7n(bv);return B7.dir*(n!==null&&m!==null?n-m:String(av).localeCompare(String(bv),'zh-CN',{numeric:true}))})}return rs}
function v7cell(r,k){if(r.loadEvidence?.[k])return esc(baselineLoadDisplay(r.loadEvidence[k]));if(k==='prefixRatio')return showPrefixRatio(r.prefixRatio,r.phase);let mk=METRICS8.find(m=>m.baseKey===k)?.key,meta=r.metricMeta?.[mk];if(meta?.type==='派生计算')return `${esc(v7disp(r[k]))}<span class="b7mut" title="${esc(meta.formula+'；'+meta.note)}"> · 派生/${meta.denominator}${meta.denominatorType}</span>`;if(k==='path')return v7pathChip(r);if(k==='dataType')return esc(r.dataType)+(r.searchGroup&&r.r.__suite?' '+b6('轨迹','scan-open','action',`data-key="${esc(r.r.__suite)}" data-group="${esc(r.searchGroup)}"`):'');if(k==='config')return `<button class="b7link" data-b7="config" data-key="${esc(r.key)}">${r.config?'查看配置':'配置待补'}</button>`;if(k==='features')return `<button class="b7link" data-b7="feature" data-key="${esc(r.key)}" title="查看测试配置与特性开关">查看明细</button>`;if(k==='model')return `<button class="b7link" style="color:#303a46;font-weight:500" data-b7="detail" data-key="${esc(r.key)}">${esc(v7disp(r.model))}</button>`;if(k==='source')return `<button class="b7link" data-b7="detail" data-key="${esc(r.key)}">${esc(v7disp(r.source))}</button>`;if(k==='seq')return esc(v7short(r.input)+'/'+v7short(r.output));if(k==='input'||k==='output'||k==='context')return esc(v7short(r[k]));return esc(v7disp(r[k]))}
function v7table(rs,cols=V7FIELDS,{check=false,sort=false,max='650px',tableId='',scrollKey=''}={}){return `<div class="b7scroll" ${scrollKey?'data-scroll-key="'+esc(scrollKey)+'"':''} style="max-height:${max}"><table class="b7table" ${tableId?'data-t108-id="'+esc(tableId)+'"':sort?'data-t108-id="baseline-query"':check?'data-t108-id="baseline-compare"':''}><thead><tr>${check?'<th>选择</th>':''}${cols.map(([k,n,tip])=>`<th data-t108-field="${esc(k)}"${tip?' title="'+esc(tip)+'"':''}>${sort&&k!=='features'&&k!=='config'?`<button data-b7="sort" data-k="${k}">${esc(n)} ${B7.sort===k?(B7.dir===1?'↑':'↓'):'↕'}</button>`:esc(n)}</th>`).join('')}</tr></thead><tbody>${rs.map(r=>`<tr data-t108-row="${esc(r.key)}" class="${B7.picked.has(r.key)&&check?'b7selected':''}">${check?`<td><input type="checkbox" data-b7check="pick" data-key="${esc(r.key)}" aria-label="选择 ${esc(r.key)}" ${B7.picked.has(r.key)?'checked':''}></td>`:''}${cols.map(([k])=>{
  const item=r.loadEvidence?.[k];
  const title=item?baselineLoadDescription(item):k==='seq'?v7disp(r.input)+'/'+v7disp(r.output):k==='path'?v7route(r):v7disp(r[k]);
  return `<td class="${k==='model'?'model':''}" title="${esc(title)}">${v7cell(r,k)}</td>`;
}).join('')}</tr>`).join('')||`<tr><td colspan="${cols.length+(check?1:0)}" class="b7empty">暂无匹配记录</td></tr>`}</tbody></table></div>`}
function v7history(){
  const rs=v7rows(),f=B7.h,found=v7queryRows(),pages=Math.max(1,Math.ceil(found.length/B7.size));
  B7.page=Math.max(1,Math.min(B7.page,pages));
  const pg=found.slice((B7.page-1)*B7.size,B7.page*B7.size);
  return `<section class="b7card"><div class="b7filter">
    ${v7select('模型','model',v7all(rs,'model','全部模型'),f.model,'h',true)}
    ${v7select('版本','version',v7all(rs,'version','全部版本'),f.version)}
    ${v7select('场景','scene',v7all(rs,'scene','全部场景'),f.scene)}
    ${v7select('测试方式','phase',v7all(rs,'phase','全部测试方式'),f.phase)}
    ${v7select('设备','device',v7all(rs,'device','全部设备'),f.device,'h',true)}
    ${v7select('卡数','cards',v7all(rs,'cards','全部卡数'),f.cards)}
    ${v7select('测试路径','path',[['','全部路径'],...V7ROUTES],f.path)}
    <div class="b7field wide"><label>关键词</label><input type="text" data-b7input="q" value="${esc(f.q)}" placeholder="模型、配置、Case…"></div>
    ${v7btn('⌕ 查询','query','',true)}${v7btn('↻ 重置','reset')}
  </div></section>
  <section class="b7card flush"><div class="b7tablehead">
    <strong>共 ${found.length} 条 <span class="b7mut">/ ${rs.length} 条事实</span></strong>
    <div class="b7query-actions">
      ${v7btn('↓ 导出 CSV','export','title="导出全部筛选结果，按当前排序"')}
      <div class="b7pager">
        ${v7btn('‹','prev',B7.page<=1?'disabled':'')}<span>第 ${B7.page} / ${pages} 页</span>${v7btn('›','next',B7.page>=pages?'disabled':'')}
        <select data-b7sel="pagesize" aria-label="每页条数">${[20,50,100].map(n=>`<option ${n===B7.size?'selected':''} value="${n}">${n} 条/页</option>`).join('')}</select>
      </div>
    </div>
  </div>${v7table(pg,V7FIELDS,{sort:true})}</section>`;
}
function v7multi(label,key,opts){let arr=B7.compare[key]||[];return `<details class="b7multi" data-b7menu="${key}"><summary>${label}${arr.length?` · 已选 ${arr.length} 项`:' · 全部'}</summary><div class="b7drop"><div style="display:flex;justify-content:space-between;padding:3px 2px 6px">${v7btn('全选','multi-all',`data-k="${key}"`)}${v7btn('全部 / 清空','multi-clear',`data-k="${key}"`)}</div>${opts.map(o=>{let a=Array.isArray(o)?o:[o,o];return `<label><input type="checkbox" data-b7check="multi" data-k="${key}" data-value="${esc(a[0])}" ${arr.includes(String(a[0]))?'checked':''}>${esc(a[1])}</label>`}).join('')}</div></details>`}
const V7MULTI=[['模型','model'],['版本','version'],['硬件','device'],['卡数','cards'],['场景','scene'],['输入','input'],['输出','output'],['公共前缀比例','prefixRatio'],['方式','phase'],['测试路径','path']];
function v7cmpOptions(k){
  if(k==='prefixRatio') return [...new Set(v7rows().map(r=>r.prefixRatio).filter(v=>prefixRatio(v)!==null))].sort((a,b)=>a-b).map(v=>[String(v),String(v)]);
  return k==='path'?V7ROUTES:v7opts(v7rows(),k).map(x=>['input','output'].includes(k)?[x,v7short(x)]:[x,x])}
function v7cmpRows(){return compareRecords(v7rows()).filter(r=>V7MULTI.every(([,k])=>!(B7.compare[k]||[]).length||B7.compare[k].includes(String(r[k]))))}
function v7labelRow(r){return `${v7disp(r.device)} ${v7disp(r.version)} ${v7disp(r.scene)} ${v7short(r.input)}/${v7short(r.output)} ${v7disp(r.cards)}卡 前缀 ${showPrefixRatio(r.prefixRatio,r.phase)} · ${v7route(r)}`}
function v7scenario(r){return `${v7short(r.input)}/${v7short(r.output)} @${v7disp(r.tpot)}ms, 前缀 ${showPrefixRatio(r.prefixRatio,r.phase)}`}
function v7chart(id,title,unit,data,orientation='v'){let safeData=data.filter(d=>v7n(d.value)!==null&&Number(d.value)>=0);B7.chartDefs[id]={title,unit,data:safeData,headerPoints:data,orientation};if(!safeData.length)return `<div class="b7chartbox"><h3>${esc(title)}</h3><div class="b7empty">该指标没有可用的原始数值；不补0、不按卡数推算。</div></div>`;let z=B7.zoom[id]||{x:100,y:100};return `<div class="b7chartbox"><h3>${esc(title)}</h3><div class="b7chartcontrols"><span>横向</span><input type="range" min="80" max="180" step="10" value="${z.x}" data-b7zoom="x" data-chart="${esc(id)}"><span id="zx-${id}">${z.x}%</span><span>纵向</span><input type="range" min="70" max="180" step="10" value="${z.y}" data-b7zoom="y" data-chart="${esc(id)}"><span id="zy-${id}">${z.y}%</span>${v7btn('↻ 重置','zoom-reset',`data-key="${id}"`)}<span style="flex:1"></span>${v7btn('↓ 导出 PNG','png',`data-key="${id}"`)}</div><div class="b7chartviewport" id="chart-${id}">${v7svg(id)}</div></div>`}
function v7chartNumber(value) {
  return Number(value).toLocaleString('en-US', {maximumFractionDigits: 2});
}

function v7chartLoadFields(row) {
  return [
    ['输入 / 输出', `${v7short(row.input)} / ${v7short(row.output)}`],
    [PREFIX_LABEL, showPrefixRatio(row.prefixRatio, row.phase)],
    ['请求数 / 最大并发', compareRequestConcurrency(row)],
    [M8.request_rate.header, baselineLoadDisplay(row.loadEvidence.rate)],
    ['前缀数量', baselineLoadDisplay(row.loadEvidence.prefixCount)]
  ];
}

function v7compareChartDetail(row, index) {
  const path = v7route(row);
  const heading = `#${index + 1} ${compareValue(row.model)}${row.theory ? ' · 理论计算' : ''}`;
  const env = `${compareValue(row.device)} ${compareValue(row.version)}`;
  const io = `${v7short(row.input)}/${v7short(row.output)}`;
  const prefix = showPrefixRatio(row.prefixRatio, row.phase);
  const nc = compareValue(row.n) + '/' + compareValue(row.c);
  const rate = baselineLoadDisplay(row.loadEvidence.rate);
  const cards = compareValue(row.cards);
  const pd = compareValue(row.pi) + '/' + compareValue(row.di);
  const scene = v7disp(row.scene);
  const identity = [heading, env + ' · ' + path];
  return {
    rowKey: String(row.key), heading, scene: env, path,
    header: [...identity, [io, prefix, nc, rate, cards, pd].join(' · ')],
    axis: [...identity, `${scene} · ${io} · 前缀 ${prefix} · ${cards} 卡`,
      `请求/并发 ${nc} · ${rate}${Number.isFinite(v7n(rate)) ? ' req/s' : ''} · P/D ${pd}`],
    fields: [...v7chartLoadFields(row), ['场景', scene], ['测试方式', compareValue(row.phase)],
      ['总卡数', cards], ['P / D 实例数', pd], ['数据性质 / 验收', row.theory ? '理论计算' : compareValue(row.status)]]
  };
}

// Use the same inline font metrics for the live SVG and its standalone PNG.
function v7axisRows(points, width) {
  const ctx = document.createElement('canvas').getContext('2d');
  return points.map(point => {
    const rows = [];
    point.detail.axis.forEach((line, i) => {
      ctx.font = (i ? '400' : '700') + ' 12px Arial, "Microsoft YaHei", sans-serif';
      let current = '';
      for (const char of line) {
        if (current && ctx.measureText(current + char).width > width) {
          rows.push({text:current, bold:i===0});
          current = '';
        }
        current += char;
      }
      rows.push({text:current, bold:i===0});
    });
    return rows;
  });
}

function v7chartDetailMetric(chart, point) {
  if(point.value == null && point.display)return [chart.metricLabel || chart.title, point.display];
  return [chart.metricLabel || chart.title, [v7chartNumber(point.value), chart.unit].filter(Boolean).join(' ')];
}

function v7chartDetailText(chart, point) {
  const {heading, scene, path, fields} = point.detail;
  return [heading, scene, '测试路径 ' + path,
    ...[...fields, v7chartDetailMetric(chart, point)].map(([name, value]) => name + ' ' + value)].join('，');
}

// Reflow only ordinary comparisons. A width change must not change the
// underlying point order, and chart zoom still gets a scrollable viewport.
const v7CompareResize = new ResizeObserver(entries => {
  for (const {target} of entries) {
    if (!target.isConnected || !target.clientWidth || target.clientWidth===Number(target.dataset.plotWidth)) continue;
    target.dataset.plotWidth=target.clientWidth;
    const focused = target.querySelector('[data-b7-detail-label]:focus')?.dataset.b7Point;
    target.innerHTML=v7svg(target.id.slice('chart-'.length));
    if (focused!=null) target.querySelector('[data-b7-detail-label][data-b7-point="'+focused+'"]')?.focus({preventScroll:true});
  }
});

const comparePlotMargins = {left: 70, right: 20};
function v7svg(id) {
  const chart = B7.chartDefs[id];
  if (!chart) return '';
  const zoom = B7.zoom[id] || {x: 100, y: 100};
  const points = chart.data;
  const horizontal = chart.orientation === 'h';
  const {left, right} = horizontal ? {left: 215, right: 75} : comparePlotMargins;
  const expanded = !horizontal && points.length && points.every(p => p.detail?.axis);
  const available = ($('chart-'+id)?.clientWidth || 0) - left - right;
  const width = expanded ? Math.ceil(left + right + Math.max(270 * points.length, Math.max(540, available, 289 * points.length) * zoom.x / 100))
    : Math.max(horizontal ? 780 : 640, horizontal ? 780 : points.length * 120) * zoom.x / 100;
  const plotWidth = width - left - right;
  const labels = expanded ? v7axisRows(points, plotWidth / points.length - 22) : null;
  const top = 34, bottom = labels ? 22 + 19 * Math.max(...labels.map(rows=>rows.length)) : horizontal ? 32 : 68;
  const height = labels ? Math.ceil(top + 218 * zoom.y / 100 + bottom)
    : (horizontal ? Math.max(210, 62 + 24 * points.length) : 320) * zoom.y / 100;
  const plotHeight = height - top - bottom;
  const peak = Math.max(1, ...points.map(point => Number(point.value)));
  const max = Math.min(Number.MAX_VALUE, peak * 1.14);
  const interactive = points.some(point => point.detail);
  let svg = `<svg class="b7chart" xmlns="http://www.w3.org/2000/svg" width="${width}" height="${height}" viewBox="0 0 ${width} ${height}" role="${interactive ? 'group' : 'img'}" aria-label="${esc(chart.title)}"${interactive ? ` data-b7-detail-chart="${esc(id)}"` : ''} style="font-family:Arial,'Microsoft YaHei',sans-serif;font-size:11px"><rect width="100%" height="100%" fill="#fff"/><text x="${left}" y="19" fill="#66727f" font-size="12">${esc(chart.unit)}</text>`;
  for (let i = 0; i <= 5; i++) {
    const tick = v7chartNumber(Number.isFinite(max * i) ? max * i / 5 : max * (i / 5));
    if (horizontal) {
      const x = left + plotWidth * i / 5;
      svg += `<line x1="${x}" y1="${top}" x2="${x}" y2="${height - bottom}" stroke="#edf0f3"/><text x="${x}" y="${height - bottom + 18}" text-anchor="middle" fill="#697580">${tick}</text>`;
    } else {
      const y = height - bottom - plotHeight * i / 5;
      svg += `<line x1="${left}" y1="${y}" x2="${width - right}" y2="${y}" stroke="#edf0f3"/><text x="${left - 9}" y="${y + 4}" text-anchor="end" fill="#697580">${tick}</text>`;
    }
  }
  points.forEach((point, index) => {
    const value = Number(point.value);
    const formatted = v7chartNumber(value);
    const label = point.label || '';
    const color = point.color || '#4969ad';
    const pointAttr = point.detail ? ` data-b7-point="${index}" data-b7-point-key="${esc(point.detail.rowKey)}"` : '';
    const bar = geometry => `<rect ${geometry} rx="2" fill="${color}"${pointAttr}${point.detail ? ' aria-hidden="true"/>' :
      `><title>${esc(label)}: ${formatted} ${esc(chart.unit)}</title></rect>`}`;
    const category = (geometry, length, cutoff, hitArea) => {
      const short = esc(label.length > length ? label.slice(0, cutoff) + '…' : label);
      if (!point.detail) return `<text ${geometry}><title>${esc(label)}</title>${short}</text>`;
      return `<g${pointAttr} data-b7-detail-label tabindex="0" role="button" aria-label="${esc(v7chartDetailText(chart, point))}"><rect ${hitArea} fill="transparent"/><text ${geometry} pointer-events="none" aria-hidden="true">${short}</text></g>`;
    };
    if(point.detail)svg+='<g class="b7-point-group">';
    if (horizontal) {
      const step = plotHeight / points.length;
      const rowTop = top + index * step;
      const y = rowTop + step * .15;
      const barHeight = Math.max(5, step * .65);
      const barWidth = Number.isFinite(plotWidth * value) ? plotWidth * value / max : plotWidth * (value / max);
      svg += category(`x="${left - 8}" y="${y + barHeight * .75}" text-anchor="end" fill="#45515d"`,
        33, 31, `x="2" y="${rowTop}" width="${left - 4}" height="${step}"`);
      svg += bar(`x="${left}" y="${y}" width="${Math.max(0, barWidth)}" height="${barHeight}"`);
      svg += `<text x="${left + barWidth + 5}" y="${y + barHeight * .75}" fill="#37414e">${formatted}</text>`;
    } else {
      const step = plotWidth / points.length;
      const barWidth = Math.min(52, step * .44);
      const x = left + index * step + (step - barWidth) / 2;
      const barHeight = Number.isFinite(plotHeight * value) ? plotHeight * value / max : plotHeight * (value / max);
      const y = height - bottom - barHeight;
      const axisY = height - bottom;
      const hitWidth = Math.min(step - 2, 190);
      svg += bar(`x="${x}" y="${y}" width="${barWidth}" height="${Math.max(0, barHeight)}"`);
      svg += `<text x="${x + barWidth / 2}" y="${y - 7}" text-anchor="middle" fill="#37414e">${formatted}</text>`;
      if (labels) {
        const center = x + barWidth / 2;
        svg += `<g${pointAttr} data-b7-detail-label tabindex="0" role="button" aria-label="${esc(v7chartDetailText(chart, point))}">
          <rect x="${center - step / 2 + 2}" y="${axisY + 3}" width="${step - 4}" height="${bottom - 7}" fill="transparent"/>`;
        labels[index].forEach(({text,bold},i) => {
          svg += `<text x="${center}" y="${axisY + 20 + i*19}" text-anchor="middle" pointer-events="none" aria-hidden="true" font-size="12" font-weight="${bold?700:400}" fill="${bold?'#17344b':'#506780'}">${esc(text)}</text>`;
        });
        svg += '</g>';
      } else {
        svg += category(`x="${x + barWidth / 2}" y="${axisY + 18}" text-anchor="middle" fill="#596574" font-size="10"`,
          19, 17, `x="${x + (barWidth - hitWidth) / 2}" y="${axisY + 4}" width="${hitWidth}" height="22"`);
      }
    }
    if(point.detail)svg+='</g>';
  });
  return svg + '</svg>';
}

let chartDrawerFocus=null;

function v7chartPoint(target) {
  const svg = target?.closest('[data-b7-detail-chart]');
  const chart = B7.chartDefs[svg?.dataset.b7DetailChart];
  // Table columns include missing values, whereas plotted points do not.
  const data = target?.hasAttribute('data-b7-heading') ? chart?.headerPoints : chart?.data;
  const point = data?.[target?.dataset.b7Point];
  return target?.isConnected && point?.detail?.rowKey === target.dataset.b7PointKey ? {chart, point} : null;
}

function v7chartDetailContent(chart, point) {
  const {heading, scene, path, fields} = point.detail;
  const metrics = [...fields, v7chartDetailMetric(chart, point)];
  const title = point.detail.header ? '' : `<div class="b7-point-title">${esc(heading)}</div>`;
  return `${title}<div class="b7-point-meta"><span>${esc(scene)}</span><span class="b7-point-path">${esc(path)}</span></div><dl class="b7-point-fields">${metrics.map(([label, value], index) =>
    `<div${index === 2 || index === metrics.length - 1 ? ' class="b7-point-wide"' : ''}><dt>${esc(label)}</dt><dd>${esc(value)}</dd></div>`
  ).join('')}</dl>`;
}

function v7runChartSummary(chart,point){
  const [label,value]=v7chartDetailMetric(chart,point);
  const {heading,scene,path,header}=point.detail;
  return `<section class="run-chart-summary">
    <div><b>${esc(header ? header[1] : heading)}</b><div class="muted">${esc(header ? header[2] : scene+' · '+path)}</div></div>
    <div>${esc(label)}<strong>${esc(value)}</strong></div>
    <details><summary>图表数据</summary><div class="b7-point-details">${v7chartDetailContent(chart,point)}</div></details>
  </section>`;
}

function v7openChartDetail(target){
  const resolved=v7chartPoint(target);
  if(!resolved)return;
  const {chart,point}=resolved;
  const container=target.closest('[data-b7-detail-chart]');
  chartDrawerFocus=target.matches('[data-b7-detail-label],[data-b7-heading]')?target:
    container.querySelector('[data-b7-detail-label][data-b7-point="'+target.dataset.b7Point+'"]');
  const run=uniqueChartRun(point.detail.rowKey);
  if(run&&suiteOf(run.suiteId)){
    showRun(run.id,{chart,point});
  }else{
    // Some historical projections have no unique run. Never guess from a Case ID.
    openDrawer(chart.report?'测试详情':point.detail.heading,'未唯一关联运行记录，仅展示图表数据',
      `<div class="b7-point-details">${v7chartDetailContent(chart,point)}</div>`);
  }
}

function uniqueChartRun(key){
  const direct=DB.results.find(run=>run.id===key&&isBaselinePublished103(run));
  if(direct)return direct;
  const sources=DB.results.filter(run=>run.sourceKey===key&&isBaselinePublished103(run));
  return sources.length===1?sources[0]:null;
}

const v7CloseChartDrawer=closeDrawer;
closeDrawer=function(){
  const target=chartDrawerFocus;
  chartDrawerFocus=null;
  v7CloseChartDrawer();
  if(target?.isConnected)target.focus({preventScroll:true});
};
document.addEventListener('keydown',event=>{
  if((event.key==='Enter'||event.key===' ')&&event.target.matches?.('[data-b7-detail-label]')){
    event.preventDefault();
    if(!event.repeat)v7openChartDetail(event.target);
  }
});
document.addEventListener('click',event=>{
  const target=event.target.closest?.('[data-b7-point]');
  if(target)v7openChartDetail(target);
});

function comparePngPages(svg) {
  const {width, height} = svg.viewBox.baseVal;
  if (chartPngScale(width, height) === 2) return [svg];

  // Reuse the original ticks, heights, labels and record numbers across every row.
  const frame = svg.cloneNode(true);
  const points = Array.from(frame.querySelectorAll('.b7-point-group'));
  if (!points.length) return [svg];
  for (const point of points) point.remove();
  const {left, right} = comparePlotMargins;
  const step = (width - left - right) / points.length;
  const {side, pixels} = chartPngLimits;
  const columns = Math.min(points.length, Math.max(1, Math.floor((side / 4 - left - right) / step)));
  const pageWidth = Math.ceil(left + columns * step + right);
  const rows = Math.ceil(points.length / columns);
  // Split before shrinking labels below their on-screen size.
  const rowsPerPage = Math.max(1, Math.floor(Math.min(side, pixels / pageWidth) / height));
  const pages = [];
  frame.setAttribute('width', pageWidth);
  frame.setAttribute('viewBox', `0 0 ${pageWidth} ${height}`);
  for (let start = 0; start < rows; start += rowsPerPage) {
    const page = frame.cloneNode(false);
    const count = Math.min(rowsPerPage, rows - start);
    page.setAttribute('height', count * height);
    page.setAttribute('viewBox', `0 0 ${pageWidth} ${count * height}`);
    for (let row = 0; row < count; row++) {
      const offset = (start + row) * columns;
      const panel = frame.cloneNode(true);
      panel.setAttribute('y', row * height);
      const group = points.slice(offset, offset + columns);
      for (const line of panel.querySelectorAll('line')) line.setAttribute('x2', left + group.length * step);
      for (const point of group) {
        point.setAttribute('transform', `translate(${-offset * step} 0)`);
        panel.append(point);
      }
      page.append(panel);
    }
    pages.push(page);
  }
  return pages;
}

async function comparePngBlob(svg, scale) {
  const source = new XMLSerializer().serializeToString(svg);
  const url = URL.createObjectURL(new Blob([source], {type:'image/svg+xml;charset=utf-8'}));
  const canvas = document.createElement('canvas');
  try {
    const image = new Image();
    image.src = url;
    await image.decode();
    const {width, height} = svg.viewBox.baseVal;
    canvas.width = Math.floor(width * scale);
    canvas.height = Math.floor(height * scale);
    const ctx = canvas.getContext('2d');
    if (!ctx) throw new Error('无法创建图表画布');
    ctx.fillStyle = 'white';
    ctx.fillRect(0, 0, canvas.width, canvas.height);
    ctx.drawImage(image, 0, 0, canvas.width, canvas.height);
    const blob = await new Promise(resolve => canvas.toBlob(resolve, 'image/png'));
    if (!blob?.size) throw new Error('PNG 编码失败');
    return blob;
  } finally {
    URL.revokeObjectURL(url);
    canvas.width = 0;
  }
}

async function v7exportPNG(id) {
  if (reportCharts.exportPNG(id)) return;
  const svg = $('chart-' + id)?.querySelector('svg');
  if (!svg) return;
  const name = fileSafe('图表_' + B7.chartDefs[id].title);
  try {
    const pages = comparePngPages(svg);
    const {width, height} = pages[0].viewBox.baseVal;
    const scale = chartPngScale(width, height);
    if (pages.length === 1) {
      download(name + '.png', await comparePngBlob(pages[0], scale), 'image/png');
      return;
    }
    const files = {};
    for (const [index, page] of pages.entries()) {
      const blob = await comparePngBlob(page, scale);
      const number = String(index + 1).padStart(3, '0');
      files[`${name}_${number}.png`] = new Uint8Array(await blob.arrayBuffer());
    }
    download(name + '.zip', zipFiles(files), 'application/zip');
  } catch (error) {
    toast('图表导出失败，请调低缩放比例或减少勾选记录后重试');
  }
}
function v7compare(){let rs=v7cmpRows(),chosen=v7rows().filter(r=>B7.picked.has(r.key));let pages=Math.max(1,Math.ceil(rs.length/50));B7.cmpPage=Math.min(Math.max(B7.cmpPage,1),pages);let pg=rs.slice((B7.cmpPage-1)*50,B7.cmpPage*50);return `<section class="b7card"><div class="b7title"><div><strong>基线对比</strong><span class="b7mut" style="margin-left:9px">多维筛选、勾选任意记录、自动生成图表</span></div><div class="row">${v7btn('双路径对比 ›','case-compare')}${baselineHeatmap.openButton}</div></div><div class="b7filter">${V7MULTI.map(([l,k])=>v7multi(l,k,v7cmpOptions(k))).join('')}${v7btn('↻ 一键清空','compare-reset')}</div></section><section class="b7card flush"><div class="b7tablehead"><b>共 ${rs.length} 条 · 已选 ${chosen.length} 条</b><div class="b7pager">${v7btn('‹','cmp-prev',B7.cmpPage===1?'disabled':'')}<span>${B7.cmpPage} / ${pages} 页</span>${v7btn('›','cmp-next',B7.cmpPage===pages?'disabled':'')}${v7btn('选当前页','cmp-select-page')}${v7btn('清除勾选','cmp-clear')}</div></div>${v7table(pg,V7_COMPARE_FIELDS,{check:true,max:'390px'})}</section><section class="b7card"><div class="b7title"><strong>性能图指标（可多选）</strong><span class="b7mut">红色为当前指标较优值；仅描述原始数据差异</span></div><div class="b7filter">${V7_COMPARE_METRICS.map(([k,l,u])=>`<label class="b7checkbox"><input type="checkbox" data-b7check="metric" data-value="${k}" ${B7.metrics.includes(k)?'checked':''}>${esc(l)}</label>`).join('')}</div><div class="b7selectedchips" style="margin-top:12px">${chosen.map((r,i)=>`<button data-b7="unpick" data-key="${esc(r.key)}" title="${esc(v7labelRow(r))}">#${i+1} ${esc(r.model)} ${esc(v7short(r.input))} ${esc(v7route(r))} ×</button>`).join('')}</div>${chosen.length<2?'<div class="b7empty"><strong>请勾选至少两条记录</strong>可跨软件版本、设备及测试路径勾选。未选择MA记录时不生成MA对比值。</div>':v7compareCharts(chosen)}</section><div class="b7note">测试条件不同时，结果仅供参考。按相同执行负载对比请打开双路径对比。</div>`}
function v7compareNotice(chosen, methods) {
  const reasons = [];
  const different = values => new Set(values).size > 1;
  if (methods.size > 1) reasons.push('测试方法不同');
  if (methods.has('history')) reasons.push('历史测试方法待核');
  const slo = chosen.filter(row => compareMethod9(row.r).startsWith('slo'));
  if (different(slo.map(row => row.scene).filter(Boolean))) reasons.push('SLO 场景不同');
  if (chosen.every(row => row.dataType === '已有摸高基线')) reasons.push('已有基线为来源方声明，过程和 SLO 证据可能不完整');

  const linked = chosen.map(row => {
    const run = lcSourceRun(row.r);
    return {run, suite: suiteOf(run?.suiteId)};
  });
  if (linked.some(({run, suite}, i) => suite?.group && linked.slice(i + 1).some(peer =>
    pairMismatch105(suite, peer.suite, run, peer.run)))) reasons.push('同组配对配置存在差异');
  if (chosen.some(row => row.maxSequencePurpose) && different(chosen.map(row =>
    JSON.stringify([row.phase, row.input, row.output, row.maxSequenceReserve, row.ain, row.aout])))) {
    reasons.push('最长序列的长度、阶段或预留存在差异');
  }

  const fields = ['phase','input','output','prefixRatio','n','c','rate','prefixCount','model','device','version','cards','path','quant','deploy'];
  let pending = false;
  const mismatch = fields.some(key => different(chosen.map(row => row[key]).filter(value => value != null && value !== '').map(String)));
  if (mismatch) reasons.push('执行负载或环境存在差异');
  for (const row of chosen) {
    if (fields.some(key => key !== 'rate' && key !== 'prefixCount' && !(key === 'prefixRatio' && row.phase === '纯D') &&
        (row[key] == null || row[key] === '' || row[key] === 'UNKNOWN' || row[key] === '未指定'))) pending = true;
    if (['rate','prefixCount'].some(key => !['known','notApplicable'].includes(row.loadEvidence[key].status))) pending = true;
  }
  for (const metric of METRICS8.filter(item => B7.metrics.includes(item.baseKey))) {
    const scopes = linked.map(({run}) => {
      const raw = run?.raw || {}, meta = run?.metricProvenance?.[metric.key] || {};
      return [raw[metric.key+'_scope'] ?? raw[metric.key+'_definition'], raw[metric.key+'_denominator_type'] ?? meta.denominatorType];
    });
    if ([0,1].some(index => different(scopes.map(scope => scope[index] ?? '')))) {
      reasons.push('所选指标统计口径不同或待核');
      break;
    }
  }
  if (pending) reasons.push('部分测试条件缺失或冲突，请查看配置差异');
  if (!reasons.length) return '';
  return `<div class="b7note" data-compare-notice>${esc(reasons.join('，'))}。以下仅比较原始数值。同一执行负载的比较请使用双路径对比。</div>`;
}

function v7compareMetricValue(row, key) {
  const raw = row[key];
  const text = typeof raw === 'string' ? raw.trim() : '';
  if (/^(不适用|N\/?A)$/i.test(text) ||
      key === 'ttft90' && !applicable8({phase:row.phase}, 'ttft_p90') ||
      key === 'tpot90' && (!applicable8({phase:row.phase}, 'tpot_p90') || (typeof row.output === 'number' ? row.output : numericCompareText(String(row.output ?? '').trim())) === 1)) {
    return {value:null, display:'不适用'};
  }
  if (raw == null || typeof raw === 'string' && (!text || ['—','-','未知','未采集'].includes(text))) {
    return {value:null, display:'—'};
  }
  const numeric = numericCompareText(text);
  const value = typeof raw === 'number' ? raw : numeric;
  return Number.isFinite(value) && value >= 0 ? {value, display:String(raw)} : {value:null, display:'值无效'};
}

function numericCompareText(text) {
  if (!/^[+-]?(?:(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d*)?|\.\d+)(?:e[+-]?\d+)?$/i.test(text)) return null;
  return Number(text.replace(/,/g, ''));
}

function v7compareCharts(chosen) {
  const methods = new Set(chosen.map(row => compareMethod9(row.r)));
  if (methods.has('slo_process')) return '<div class="b7empty">摸高过程仅用于轨迹分析，不进入性能基线排名。请在测试结果工作台查看过程轨迹。</div>';
  const details = chosen.map(v7compareChartDetail);
  // Persist table preferences per metric and ordered set, never by the column index alone.
  const selection = stableHash(JSON.stringify(details.map(d=>d.rowKey)));
  const pair = chosen.length === 2;
  const headers = details.map((detail,i) => `<th data-t108-field="record-${i}">
    <button type="button" data-b7-heading data-b7-point="${i}" data-b7-point-key="${esc(detail.rowKey)}"
      aria-label="${esc(detail.header.join('，'))}，查看详情">${detail.header.map(line => '<span>'+esc(line)+'</span>').join('')}</button>
    </th>`).join('');
  const extra = pair ? '<td>—</td>' : '';
  const charts = [];
  for (const key of B7.metrics) {
    const metric = V7_COMPARE_METRICS.find(item => item[0] === key);
    if (!metric) continue;
    const [,label,unit,direction] = metric;
    const cells = chosen.map(row => v7compareMetricValue(row,key));
    const numbers = cells.map(cell => cell.value).filter(value => value !== null);
    const best = numbers.length < 2 ? null : direction === 1 ? Math.max(...numbers) : Math.min(...numbers);
    const better = cell => best !== null && cell.value === best;
    const points = chosen.map((row,i) => ({
      label:`#${i+1} ${v7labelRow(row)}`, value:cells[i].value, display:cells[i].display, detail:details[i],
      color:better(cells[i]) ? '#a51f30' : '#476bb6'
    }));
    const delta = pair && numbers.length === 2 && numbers[0] !== 0 ? 100 * (numbers[1] / numbers[0] - 1) : null;
    const percent = Number.isFinite(delta) ? delta.toFixed(1) + '%' : '—';
    charts.push(`<div style="margin:18px 0 8px;font-weight:600">${esc(label)}对比 (${esc(unit)})</div>
      <div class="b7scroll"><table class="b7table" data-compare-metric="${key}" data-t108-id="compare|${key}|${selection}" data-b7-detail-chart="cmp-${key}"><thead><tr><th>指标</th>${headers}${pair ? '<th>#2 相对 #1</th>' : ''}</tr></thead>
      <tbody><tr><td>${esc(label)}</td>${cells.map(cell => `<td class="${better(cell) ? 'b7better' : ''}">${esc(cell.display)}</td>`).join('')}${pair ? '<td>'+percent+'</td>' : ''}</tr>
      <tr><td>最大并发</td>${chosen.map(row => '<td>'+esc(v7disp(row.c))+'</td>').join('')}${extra}</tr></tbody></table></div>
      ${v7chart('cmp-'+key,label,unit,points)}`);
  }
  const guide = charts.length ? '<div class="b7-param-guide"><b>表头参数</b> 输入/输出 · 前缀比例 · 请求数/最大并发 · 请求速率 (req/s) · 卡数 · P/D 实例数</div>' : '';
  return v7compareNotice(chosen, methods) + guide + (charts.join('') || '<div class="b7empty">请选择至少一个图表指标</div>');
}
function v7reportRows(type) {
  return v7rows().filter(r => (type==='version' ? String(r.version)===B7.version : r.device===B7.hw) &&
    (!B7.reportPath || r.path===B7.reportPath) && (!B7.reportModel || r.model===B7.reportModel) &&
    (!B7.reportScene || r.scene===B7.reportScene) && (B7.showTheory || !r.theory) && reportCharts.matches(r));
}

function v7chartModels(rows, prefix, scene, key='perout') {
  const metric = V7METRICS.find(m=>m[0]===key) || V7METRICS[0];
  return v7opts(rows,'model').map((model,i) => {
    const series = rows.filter(r=>r.model===model && v7n(r[key])!==null && v7n(r[key])>=0 && (!scene || r.scene===scene));
    if (!series.length) return '';
    series.sort((a,b)=>metric[3]*(v7n(b[key])-v7n(a[key])));
    const title = [model,scene || '全部场景',metric[1]].join(' · ');
    const legend = v7opts(series,'device').map(d=>`<span><i style="background:${v7color(d)}"></i>${esc(d)}</span>`).join('');
    return `<section class="b7card">
      <div class="b7title rc-model-title"><strong>${esc(model)}</strong><span class="b7mut">${series.length} 个 case · ${esc(metric[1])}（${esc(metric[2])}）· 默认由优至劣</span></div>
      <div class="b7legend">${legend}</div>
      ${reportCharts.chart(prefix+'-'+i,title,metric,series)}
    </section>`;
  }).join('');
}

function v7detailGroups(rows,prefix) {
  const metric = V7METRICS.find(m=>m[0]===B7.reportMetric) || V7METRICS[0];
  return v7opts(rows,'model').map((model,i) => {
    const series = rows.filter(r=>r.model===model), devices = v7opts(series,'device');
    const body = devices.map((device,j) => {
      const matches = series.filter(r=>r.device===device);
      return `<div class="b7subhead">${esc(device)} <span class="b7mut">${matches.length} 条</span></div>
        ${reportCharts.chart(`${prefix}-det-${i}-${j}`,device+' · '+metric[1],metric,matches)}
        <div class="b7mut" style="margin:10px 0">详细数据（${matches.length} 条）</div>
        ${v7table(matches,V7CMP.filter(c=>c[0]!=='model'),{max:'250px'})}`;
    }).join('');
    return `<details class="b7accordion" data-b7accordion="${esc(model)}" ${B7.openModels.has(model)?'open':''}>
      <summary><span>${esc(model)} <span class="b7mut">${devices.length} 种设备 · ${series.length} 条记录</span></span>
      <span class="b7mut">${esc(devices.join(' / '))}</span></summary><div>${body}</div></details>`;
  }).join('');
}

function v7reports(type) {
  const all = v7rows(), version = type==='version';
  const opts = v7opts(all,version?'version':'device'), selected = version?'version':'hw';
  if (opts.length && !opts.includes(B7[selected])) B7[selected]=opts[0];
  const rows = v7reportRows(type);
  const selector = version ?
    v7select('软件版本','version',opts.sort((a,b)=>b.localeCompare(a,undefined,{numeric:true})),B7.version,'report',true) :
    v7select('设备','hw',opts,B7.hw,'report',true);
  const groups = new Map();
  for (const row of rows) {
    const method = compareMethod9(row.r), scene = row.scene || '未指定';
    const key = JSON.stringify([method,scene]);
    if (!groups.has(key)) groups.set(key,{method,scene,items:[]});
    groups.get(key).items.push(row);
  }
  const content = [...groups.values()].map(({method,scene,items},i)=>{
    const label = method==='history'?'测试方法未确认 · '+scene : method==='slo_final'?'最终基线 · '+scene :
      method==='slo_external'?'已有基线（外部声明） · '+scene : scene;
    const metric = scene==='低时延（SLO寻优）'?'tpot':scene==='纯P（TTFT寻优）'?'ttft':B7.reportMetric;
    return `<div class="b7sectiontitle">${esc(label)} · ${items.length} 条</div>
      ${v7chartModels(items,'report-'+i,null,metric)||'<section class="b7card b7empty">当前组无可用指标</section>'}
      ${v7detailGroups(items,'report-detail-'+i)}`;
  }).join('');
  return `<section class="b7card"><div class="b7filter">
    ${selector}
    ${v7select('测试路径','reportPath',[['','全部路径'],...V7ROUTES],B7.reportPath,'report')}
    ${v7select('模型','reportModel',v7all(all,'model','全部模型'),B7.reportModel,'report',true)}
    ${v7select('场景','reportScene',v7all(all,'scene','全部场景'),B7.reportScene,'report',true)}
    ${reportCharts.filters(all)}
    ${v7select('明细图指标','reportMetric',V7METRICS.map(([k,l,u])=>[k,l+' ('+u+')']),B7.reportMetric,'report',true)}
    <label class="b7checkbox"><input type="checkbox" data-b7check="theory" ${B7.showTheory?'checked':''}>包含理论数据</label>
    <div class="rc-filter-summary b7mut">
      <span>${rows.length} 条 · 按测试方法与场景分组，跨组不排名，组内指标排序不等于严格归因</span>
      <button type="button" class="b7plain" data-rc-clear>重置筛选</button>
    </div>
  </div></section>${content||'<section class="b7card b7empty"><strong>暂无匹配记录</strong>请调整筛选条件或发布基线结果。</section>'}${v7note()}`;
}
function v7feature(key,configOnly=false){let r=v7rows().find(x=>x.key===key);if(!r)return;let cfg=r.config,link=typeof cfg==='string'&&/^https?:\/\/[^\s]+\.[^\s]+\/[^\s]+$/i.test(cfg)?`<p><a href="${esc(cfg)}" target="_blank" rel="noopener noreferrer">查看原始配置链接 ↗</a></p>`:'';let groups=[['场景与约束',[['场景',r.scene],['测试方案（追溯）',r.strategy],['最大长度 / --max-model-len',r.context],['输入/输出序列',v7short(r.input)+' / '+v7short(r.output)],['卡TTFT(s)',r.cttft],['卡TPOT(ms)',r.ctpot]]],['组网与量化',[['部署形态',r.deploy],['P/D实例数',`${v7disp(r.pi)} / ${v7disp(r.di)}`],['P/D卡数',`${v7disp(r.pc)} / ${v7disp(r.dc)}`],['推荐并行策略（源记录）',r.parallel],['数据格式 / quantization',r.quant]]],['ModelRunner',[['ModelRunner版本',null]]],['并行特性',[['PCP / DCP / DSA-CP',null],['TP / DP / EP / PP 开关',null]]],['调优与缓存特性',[['MTP',null],['KV Cache Offloading',null],['Layerwise Prefill Offload',null],['Sparse Decode Offload',null],['prefix cache（开关）',null],['原表缓存比例字段',r.sourceCache],['原表缓存配置字段',r.configured],['实际复用率',r.actualcache==='—'?null:r.actualcache],['图模式 / FlashComm',null],['Eager / Graph / 编译参数',null]]]];openDrawer(configOnly?'配置参数':'特性开关明细',`${r.model} · ${r.device} · ${r.version}`,`<div class="b7subnote">未记录的开关显示为未采集。</div><div class="b7featuretitle">配置来源</div><div class="b7subnote" style="word-break:break-all">${esc(v7disp(cfg))}</div>${link}${kv([[PREFIX_LABEL,showPrefixRatio(r.prefixRatio,r.phase)],...Object.entries(BASELINE_LOAD_LABELS).map(([key,label])=>[label,baselineLoadDescription(r.loadEvidence[key])])])}${configOnly?'':groups.map(([n,items])=>`<div class="b7featuretitle">${n}</div><table class="b7featuretable"><tbody>${items.map(([k,v])=>`<tr><td>${esc(k)}</td><td class="${v===null||v===undefined||v===''?'unknown':''}">${v===null||v===undefined||v===''?'未采集 / 未验证':esc(v7disp(v))}</td></tr>`).join('')}</tbody></table>`).join('')}`,`<button data-b7="detail" data-key="${esc(key)}">查看原始性能记录</button><button data-action="close-drawer">关闭</button>`)}
function v7features(){let rs=v7rows().filter(r=>r.config||r.parallel);return `<section class="b7card"><div class="b7title"><h2>配置明细</h2><span class="b7mut">查看部署配置、并行策略和特性开关</span></div>${v7table(rs,[['model','模型'],['version','软件版本'],['device','设备'],['path','测试路径'],['parallel','并行策略'],['config','配置参数'],['features','特性开关']],{max:'600px',tableId:'features|配置与特性明细|0',scrollKey:'.b7scroll|配置与特性明细'})}</section>${v7note()}`}
const V7OLD_RENDER=render;
const V7OLD_REVIEW=renderReview6;
renderReview6=function(){return V7OLD_REVIEW().replace('未取得，V0.5查询框架暂保留','已核对原平台参考图片，覆盖5个主体页面及配置浮窗')+`<section class="panel">${titlePanel('V1.0.9 · 界面覆盖与数据边界')}<div class="panelbody"><table><thead><tr><th>功能</th><th>来源图片序号</th><th>本版状态</th></tr></thead><tbody>${[['数据总览','01–02','版本明细、硬件卡片、标签跳转'],['性能数据查询','03–11, 33–37','宽表、查询筛选、排序分页、CSV、配置明细'],['对比工作台','12–24','多选筛选、勾选图表、横纵缩放、PNG导出'],['按版本总结','25–30','按模型/设备展开、性能图表、明细'],['按硬件总结','31–32','按硬件分组、高吞吐和低时延分析'],['数据规模','01、33','原平台1794条总览、LLM 1376条；本地626条源事实，非完整原平台库']].map(row=>'<tr>'+row.map(x=>`<td>${esc(x)}</td>`).join('')+'</tr>').join('')}</tbody></table><p class="desc">特性浮窗复刻已知配置字段与明细交互；各记录具体开关数据未完整提供，显示未采集。其他V0.6工作台保留原实现。无真实AISBench请求或后端数据库。</p></div></section>`};
render=function(){v7CompareResize.disconnect();reportCharts.clear();V7_CACHE=null;V7_DEVICES=null;if(!V7BASE.includes(S.view)){V7OLD_RENDER();return}labSelectNav(['caseCompare','heatmap'].includes(S.view)?'compare':S.view);$('crumb').innerHTML='模型性能基线 <span style="padding:0 7px;color:#a2afbd">/</span> <strong>'+esc(labels[S.view][1])+'</strong>';B7.chartDefs={};let f={overview:v7overview,history:v7history,compare:v7compare,heatmap:()=>baselineHeatmap.frame,performanceAnalysis:renderPerformanceAnalysis,versions:()=>v7reports('version'),hardware:()=>v7reports('hardware'),features:v7features,caseCompare:()=>typeof renderDualPath==='function'?renderDualPath():''};$('content').innerHTML=`<div class="baseline7">${baselineHeader()}${f[S.view]()}</div>`;reportCharts.mount();
  if(S.view==='heatmap')baselineHeatmap.mount();
  if(S.view==='compare')document.querySelectorAll('.b7chartviewport[id^="chart-cmp-"]').forEach(node=>v7CompareResize.observe(node));
};
const V7_MENU_SELECTOR = '#content details.b7multi[data-b7menu]';
window.addEventListener('click', event => {
  if (S.view !== 'compare') return;
  const current = event.target.closest?.(V7_MENU_SELECTOR);
  for (const menu of document.querySelectorAll(V7_MENU_SELECTOR + '[open]')) {
    if (menu !== current) menu.open = false;
  }
}, true);
window.addEventListener('keydown', event => {
  if (S.view !== 'compare' || event.key !== 'Escape' || $('overlay').classList.contains('open') || t108Menu) return;
  const menu = document.querySelector(V7_MENU_SELECTOR + '[open]');
  if (!menu) return;
  const restoreFocus = menu.contains(document.activeElement);
  menu.open = false;
  if (restoreFocus) menu.querySelector('summary').focus({preventScroll:true});
}, true);
function v7refresh(openMenu=null,keepScroll=true){if(typeof ui104Refresh==='function'){ui104Refresh(openMenu,keepScroll);return;}render();if(openMenu){let el=[...document.querySelectorAll('[data-b7menu]')].find(e=>e.dataset.b7menu===openMenu);if(el)el.open=true;}}
document.addEventListener('change',e=>{let el=e.target;if(el.dataset.b7sel){let s=el.dataset.b7sel,k=el.dataset.k;if(s==='h'){B7.h[k]=el.value;return}if(s==='pagesize'){B7.size=+el.value;B7.page=1;v7refresh();return}if(s==='report'){B7[k]=el.value;v7refresh();return}}if(el.dataset.b7check){let s=el.dataset.b7check,k=el.dataset.k,v=el.dataset.value;if(s==='multi'){let a=new Set(B7.compare[k]||[]);el.checked?a.add(v):a.delete(v);B7.compare[k]=[...a];B7.cmpPage=1;v7refresh(k)}else if(s==='pick'){el.checked?B7.picked.add(el.dataset.key):B7.picked.delete(el.dataset.key);v7refresh()}else if(s==='metric'){let a=new Set(B7.metrics);el.checked?a.add(v):a.delete(v);B7.metrics=[...a];v7refresh()}else if(s==='theory'){B7.showTheory=el.checked;v7refresh()}}});
document.addEventListener('input',e=>{let el=e.target;if(el.dataset.b7input==='q')B7.h.q=el.value;if(el.dataset.b7zoom){let id=el.dataset.chart,k=el.dataset.b7zoom;B7.zoom[id]??={x:100,y:100};B7.zoom[id][k]=+el.value;let lab=$('z'+k+'-'+id);if(lab)lab.textContent=el.value+'%';if(reportCharts.zoomChart(id))return;let v=$('chart-'+id);if(v)v.innerHTML=v7svg(id)}});
document.addEventListener('keydown',e=>{if(e.key==='Enter'&&e.target.dataset.b7input==='q'){B7.applied={...B7.h};B7.page=1;v7refresh();e.preventDefault()}});
document.addEventListener('toggle',e=>{let el=e.target;if(el.dataset.b7accordion){el.open?B7.openModels.add(el.dataset.b7accordion):B7.openModels.delete(el.dataset.b7accordion)}},true);
document.addEventListener('click',e=>{let el=e.target.closest('button[data-b7]');if(!el||el.disabled)return;let a=el.dataset.b7,k=el.dataset.k,v=el.dataset.value,id=el.dataset.key;switch(a){case'jump':{let ex={};if(el.dataset.version)ex.version=el.dataset.version;if(el.dataset.device)ex.device=el.dataset.device;v7jump(k,v,ex);break}case'query':B7.applied={...B7.h};B7.page=1;v7refresh();break;case'reset':Object.keys(B7.h).forEach(k=>B7.h[k]='');B7.applied={...B7.h};B7.page=1;B7.sort='';v7refresh();break;case'export':exportRows(v7queryRows().map(r=>Object.fromEntries(V7FIELDS.filter(([k])=>k!=='features').map(([k,l])=>[l,baselineCsvValue(r,k)]))),'模型性能基线_查询结果.csv');break;case'prev':B7.page--;v7refresh();break;case'next':B7.page++;v7refresh();break;case'sort':if(B7.sort===k)B7.dir*=-1;else{B7.sort=k;B7.dir=1}B7.page=1;v7refresh();break;case'detail':showHist6(id);break;case'config':v7feature(id,true);break;case'feature':v7feature(id);break;case'multi-all':B7.compare[k]=v7cmpOptions(k).map(o=>String(Array.isArray(o)?o[0]:o));B7.cmpPage=1;v7refresh(k);break;case'multi-clear':B7.compare[k]=[];B7.cmpPage=1;v7refresh(k);break;case'compare-reset':B7.compare={};B7.picked.clear();B7.cmpPage=1;v7refresh();break;case'cmp-select-page':v7cmpRows().slice((B7.cmpPage-1)*50,B7.cmpPage*50).forEach(r=>B7.picked.add(r.key));v7refresh();break;case'cmp-clear':B7.picked.clear();v7refresh();break;case'cmp-prev':B7.cmpPage--;v7refresh();break;case'cmp-next':B7.cmpPage++;v7refresh();break;case'unpick':B7.picked.delete(id);v7refresh();break;case'png':v7exportPNG(id);break;case'zoom-reset':delete B7.zoom[id];v7refresh();break;case'case-compare':go('caseCompare');break;case'goto-compare':go('compare');break;case'goto-history':go('history');break}});
// Preserve existing case-driven navigation; general compare is the original platform-style page.
document.addEventListener('click',e=>{let el=e.target.closest('button[data-action="compare-row"]');if(!el||el.disabled)return;let [m,id]=String(el.dataset.key).split('|');S.compareModel=m;S.compareCase=id;if(typeof dual!=='undefined')dual.legacy={model:m,caseId:id};closeDrawer();go('caseCompare');e.stopImmediatePropagation()},true);
// V0.6 data and local storage format are intentionally retained to avoid breaking workspaces.
window.PL07={get sourceCount(){return BASE_HISTORY.length},get historyCount(){return D.history.length},get legacyCount(){return LEG.length},get queryCount(){return v7queryRows().length},get visibleCount(){return v7rows().length},get scope(){return B7.scope},get picked(){return [...B7.picked]},get coverage(){return {screens:37,detailPages:5,detailOverlay:1,pendingPages:0,removedPages:2}},v7fact};
S.view='overview';
