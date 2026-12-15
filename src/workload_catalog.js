// Standard workload revisions. The bundled evidence and Case definitions remain read-only.
const workloadPhases = [
  ['完整PD', 'C', [20, 50], 'PD-E2E'],
  ['纯P', 'P', [null], 'P-ISO'],
  ['纯D', 'D', [20, 50], 'D-REAL-KV'],
];
const emptyWorkloadCatalog = {version:1, definitions:[], disabled:[]};
let workloadViewCache;

function workloadCatalog() {
  return DB.workloadCatalog || emptyWorkloadCatalog;
}

// Runtime defaults are versioned separately, without replacing standard Cases.
function longestDefaults(catalog = workloadCatalog()) {
  const w = D.workloads.find(x => x['基础负载ID'] === 'W07');
  return catalog.dynamicDefaults?.at(-1) || {
    revision:0, name:w['名称'], conditions:w['适用条件'] || '', ttft:null
  };
}

function checkLongestDefault(item, revision) {
  if (!item || item.id !== 'W07' || item.revision !== revision || item.source_type !== 'USER_INPUT' ||
      Object.keys(item).sort().join(',') !== 'conditions,id,name,revision,source_type,ttft' ||
      typeof item.name !== 'string' || !item.name.trim() || item.name.length > 80 ||
      typeof item.conditions !== 'string' || item.conditions.length > 500)
    throw Error('动态负载名称、适用条件或修订无效');
  if (item.ttft !== null && (!Number.isFinite(item.ttft) || item.ttft <= 0 || !Number.isFinite(item.ttft * 1000)))
    throw Error('默认 TTFT 须为正数或留空');
}

function numberSuffix(id) {
  return Number(id.slice(1));
}

function compareCatalogCases(a, b) {
  const phaseIndex = c => workloadPhases.findIndex(([phase]) => phase === c['测试方式']);
  return phaseIndex(a) - phaseIndex(b) || numberSuffix(a['Case ID']) - numberSuffix(b['Case ID']);
}

function workloadSlots(phases) {
  return workloadPhases.filter(([phase]) => phases.includes(phase)).flatMap(
    ([phase, prefix, targets, mechanism]) => targets.map(tpot => ({phase, prefix, tpot, mechanism})));
}

function catalogDefinitionPrefix(definition) {
  return Object.hasOwn(definition,'prefix_ratio')
    ? prefixRatio(definition.prefix_ratio) : legacyPrefixPercent(definition.cache);
}

function catalogCaseDefinition(definition, slot, id) {
  const pureP = slot.prefix === 'P';
  const pureD = slot.prefix === 'D';
  const original = D.cases.find(c => c['基础负载ID'] === definition.id
    && c['测试方式'] === slot.phase && c['TPOT上限(ms)'] === slot.tpot);
  return {
    'Case ID':id,
    '基础负载ID':definition.id,
    '测试方式':slot.phase,
    '输入Token':definition.input,
    '实际输出目标':pureP ? 1 : definition.output,
    prefix_ratio:pureD ? null : catalogDefinitionPrefix(definition),
    'TTFT上限(s)':pureD ? null : definition.ttft,
    'TPOT上限(ms)':slot.tpot,
    '主执行机制':slot.mechanism,
    '正式统计口径':'P90（请求级）',
    '寻优目标':pureP ? '输入有效吞吐' : '输出有效吞吐',
    '首批优先级':original?.['首批优先级'] || 'P1',
    '路径适用':'两路径均需能力核验',
    '设计状态':'用户配置，待测试',
    workloadRevision:definition.revision,
    source_type:'DERIVED',
  };
}

function catalogWorkload(definition) {
  return {
    '基础负载ID':definition.id,
    '名称':definition.name,
    '输入Token':definition.input,
    '输出Token':definition.output,
    prefix_ratio:catalogDefinitionPrefix(definition),
    'TTFT上限(s)':definition.ttft,
    '缓存构造原则':'按公共前缀比例构造输入',
    '适用条件':definition.conditions,
    '依据及边界':'管理员录入，待测试',
    workloadRevision:definition.revision,
    source_type:'USER_INPUT',
  };
}

// Presentation defaults only. Neither source records nor administrator revisions are rewritten.
const builtInWorkloadNames = {
  W01:'短输入长生成', W02:'中等上下文交互', W03:'长上下文分析',
  W04:'超长上下文分析', W05:'长上下文复用', W06:'超长上下文复用',
};

function workloadCatalogView() {
  const state = workloadCatalog();
  if (workloadViewCache?.state === state) return workloadViewCache;
  const originalWorkloads = new Map(D.workloads.map(({['目标复用率(%)']:percent, ...workload}) => [
    workload['基础负载ID'], {...workload, '名称':workload['名称'] || builtInWorkloadNames[workload['基础负载ID']], prefix_ratio:legacyPrefixPercent(percent)},
  ]));
  const byWorkload = new Map(originalWorkloads);
  const defaults = longestDefaults(state);
  byWorkload.set('W07', {...originalWorkloads.get('W07'), '名称':defaults.name,
    '适用条件':defaults.conditions, 'TTFT上限(s)':defaults.ttft});
  const latest = new Map(state.definitions.map(definition => [definition.id, definition]));
  for (const definition of latest.values()) {
    const workload = catalogWorkload(definition);
    workload['名称'] ||= builtInWorkloadNames[definition.id] || '';
    byWorkload.set(definition.id, workload);
  }
  const cases = new Map(D.cases.map(({['目标缓存条件(%)']:unused, ...c}) => [
    c['Case ID'], {...c,
      ...(c['基础负载ID']==='W07' ? {'TTFT上限(s)':c['测试方式']==='纯D' ? null : defaults.ttft} : {}),
      prefix_ratio:c['测试方式'] === '纯D' ? null : originalWorkloads.get(c['基础负载ID'])?.prefix_ratio ?? null},
  ]));
  const workloadByCase = new Map(D.cases.map(c => [c['Case ID'], c['基础负载ID']==='W07' ? byWorkload.get('W07') : originalWorkloads.get(c['基础负载ID'])]));
  for (const definition of state.definitions) {
    const workload = catalogWorkload(definition);
    workloadSlots(definition.phases).forEach((slot, index) => {
      const id = definition.caseIds[index];
      cases.set(id, catalogCaseDefinition(definition, slot, id));
      workloadByCase.set(id, workload);
    });
  }
  const disabled = new Set(state.disabled);
  const allCases = [...cases.values()].sort(compareCatalogCases);
  const activeCases = allCases.filter(c => {
    const id = c['基础负载ID'];
    const revision = latest.get(id);
    return !disabled.has(id) && (revision ? c.workloadRevision === revision.revision : !c.workloadRevision);
  });
  workloadViewCache = {state, latest, disabled, cases, workloadByCase, activeCases, allCases, allWorkloads:[...byWorkload.values()]};
  return workloadViewCache;
}

function catalogCases(all = false) {
  const view = workloadCatalogView();
  return all ? view.allCases : view.activeCases;
}

function catalogCase(id) {
  return workloadCatalogView().cases.get(id);
}

function catalogWorkloadForCase(id) {
  return workloadCatalogView().workloadByCase.get(id);
}

function catalogDefaultSelection(ids) {
  const active = catalogCases();
  return ids.map(id => {
    if (active.some(c => c['Case ID'] === id)) return id;
    const previous = catalogCase(id);
    return active.find(c => c['基础负载ID'] === previous?.['基础负载ID']
      && c['测试方式'] === previous['测试方式']
      && c['TPOT上限(ms)'] === previous['TPOT上限(ms)'])?.['Case ID'];
  }).filter(Boolean);
}

function catalogMatrix(all = false) {
  const cases = catalogCases(all);
  const byId = new Map(cases.map(c => [c['Case ID'],c]));
  const rows = D.matrix.filter(row => byId.has(row['Case ID'])).map(({['缓存目标(%)']:unused,...row}) => ({
    ...row,[PREFIX_LABEL]:byId.get(row['Case ID']).prefix_ratio,
    ...(byId.get(row['Case ID'])['基础负载ID']==='W07'?{'TTFT(s)':byId.get(row['Case ID'])['TTFT上限(s)']}:{}),
  }));
  const models = [...new Set(D.matrix.map(row => row['模型']))];
  for (const c of cases.filter(c => c.workloadRevision)) {
    for (const model of models) rows.push({
      '模型':model,
      'Case ID':c['Case ID'],
      '测试方式':c['测试方式'],
      '输入Token':c['输入Token'],
      '输出Token':c['实际输出目标'],
      [PREFIX_LABEL]:c.prefix_ratio,
      'TTFT(s)':c['TTFT上限(s)'],
      'TPOT(ms)':c['TPOT上限(ms)'],
      '同SLO候选记录数':0,
      '人工确认测试数':0,
      '昇腾结果状态':'缺相同 SLO 的测试结果｜待补',
      '来源记录':null,
      'MA结果状态':'待补',
      '正式基线':'未授予',
      '下一步动作':'能力确认后补齐同SLO数据',
      '优先级':c['首批优先级'],
    });
  }
  return rows;
}

function catalogEditableValues(id) {
  const view = workloadCatalogView();
  if (view.latest.has(id)) {
    const definition = view.latest.get(id);
    return {...definition, name:definition.name || builtInWorkloadNames[id] || '', prefix_ratio:catalogDefinitionPrefix(definition)};
  }
  const w = view.allWorkloads.find(w => w['基础负载ID'] === id);
  if (!w) return {name:'', input:null, output:1024, prefix_ratio:0, ttft:null, phases:['完整PD'], conditions:''};
  return {
    name:w['名称'] || '', input:w['输入Token'], output:w['输出Token'], prefix_ratio:w.prefix_ratio,
    ttft:w['TTFT上限(s)'], phases:workloadPhases.map(([phase]) => phase).filter(
      phase => D.cases.some(c => c['基础负载ID'] === id && c['测试方式'] === phase)),
    conditions:w['适用条件'] || '',
  };
}

function nextCatalogId(prefix, ids) {
  const next = Math.max(0, ...ids.filter(id => id[0] === prefix).map(numberSuffix)) + 1;
  return prefix + String(next).padStart(2, '0');
}

function validateCatalogValues(values) {
  const {name,input,output,ttft,phases,conditions} = values;
  if (typeof name !== 'string' || name.length > 80 || typeof conditions !== 'string' || conditions.length > 500)
    throw Error('名称最多80字，适用条件最多500字');
  if (![input,output].every(n => Number.isSafeInteger(n) && n > 0)) throw Error('输入和输出 Token 须为正整数');
  if (catalogDefinitionPrefix(values) === null) throw Error('公共前缀比例须在 0 到 1 之间');
  if (ttft !== null && (!Number.isFinite(ttft) || ttft <= 0 || ttft > Number.MAX_SAFE_INTEGER)) throw Error('TTFT 须为正数，也可留空待标定');
  const phaseNames = workloadPhases.map(([phase]) => phase);
  if (!Array.isArray(phases) || !phases.length || phases.join() !== phaseNames.filter(phase => phases.includes(phase)).join())
    throw Error('请至少选择一种派生方式');
}

function validateWorkloadCatalog(state) {
  if (state === undefined) return;
  if (state?.version !== 1 || !Array.isArray(state.definitions) || !Array.isArray(state.disabled))
    throw Error('基础负载目录格式无效');
  if (state.dynamicDefaults !== undefined) {
    if (!Array.isArray(state.dynamicDefaults)) throw Error('动态负载修订列表无效');
    state.dynamicDefaults.forEach((item,i) => checkLongestDefault(item,i+1));
  }
  const workloads = new Set(D.workloads.map(w => w['基础负载ID']));
  const caseIds = new Set(Object.keys(caseBy));
  const revisions = new Map();
  for (const definition of state.definitions) {
    validateCatalogValues(definition);
    const {id, revision, caseIds:ids} = definition;
    if (!/^W(?:0[1-9]|[1-9]\d+)$/.test(id) || id === 'W07'
      || revision !== (revisions.get(id) || (workloads.has(id) ? 1 : 0)) + 1)
      throw Error('基础负载编号或修订号无效');
    const slots = workloadSlots(definition.phases);
    if (!Array.isArray(ids) || ids.length !== slots.length) throw Error('派生评价点数量无效');
    ids.forEach((caseId,index) => {
      if (!new RegExp('^'+slots[index].prefix+'(?:0[1-9]|[1-9]\\d+)$').test(caseId) || caseIds.has(caseId))
        throw Error('派生评价点编号无效或重复');
      caseIds.add(caseId);
    });
    workloads.add(id);
    revisions.set(id, revision);
  }
  if (new Set(state.disabled).size !== state.disabled.length || state.disabled.some(id => !workloads.has(id)))
    throw Error('停用基础负载列表无效');
  validateWorkloadDisplay(state,workloads);
}

function proposeWorkload(id, values) {
  validateCatalogValues(values);
  const {latest, allWorkloads, allCases} = workloadCatalogView();
  if (id === 'W07') throw Error('W07 使用独立的动态最长序列配置');
  if (id && !allWorkloads.some(w => w['基础负载ID'] === id)) throw Error('基础负载不存在');
  if (id && Object.entries(values).every(([key,value]) => JSON.stringify(value) === JSON.stringify(catalogEditableValues(id)[key])))
    throw Error('没有需要保存的变更');
  const used = allCases.map(c => c['Case ID']);
  const caseIds = workloadSlots(values.phases).map(({prefix}) => {
    const assigned = nextCatalogId(prefix, used);
    used.push(assigned);
    return assigned;
  });
  return {
    ...values,
    id:id || nextCatalogId('W', allWorkloads.map(w => w['基础负载ID'])),
    revision:id ? (latest.get(id)?.revision || 1)+1 : 1,
    caseIds,
    source_type:'USER_INPUT',
  };
}

function renderWorkloadAdmin() {
  const {disabled, activeCases} = workloadCatalogView();
  const allWorkloads=displayWorkloads(), references=wlReferenceIndex();
  const rows=allWorkloads.filter(w=>{
    const id=workloadKey(w);
    return wlMatches('admin',w,activeCases.filter(c=>workloadKey(c)===id).map(c=>c['Case ID']),wlReferences(references,id));
  });
  const pressures = pressureIndex(DB);
  const controls = !lcStorageOK ? note('当前工作区不可写，请使用本地 HTTP 管理入口。','warning') : '';
  return head('基础负载库','维护负载参数、场景标签和派生评价点。','<button data-workload="order">调整顺序</button> <button class="primary" data-workload="new">新增基础负载</button>')
    + controls + section('基础负载', wlFiltersBar('admin',allWorkloads)+'<div class="tablewrap"><table class="wl-admin"><thead><tr>'
    + ['编号','名称','场景标签','输入 / 输出 (Token)',PREFIX_LABEL,'TTFT (s)','默认 N / C / R','现行修订','派生评价点','操作'].map(label => th(label)).join('')
    + '</tr></thead><tbody>' + rows.map(w => {
      const id = w['基础负载ID'];
      const stopped = disabled.has(id);
      const ids = activeCases.filter(c => c['基础负载ID'] === id).map(c => c['Case ID']).join('、');
      const edit = id === 'W07' && stopped ? '' : '<button data-workload="edit" data-key="'+id+'">编辑</button>';
      const locked=wlBuiltIn(id)||references.has(id);
      const deletion=`<button data-workload="${locked?'protection':'delete'}" data-key="${id}" class="${locked?'':'wl-remove'}" title="${locked?'查看删除保护原因':'删除未使用的负载'}">${locked?'保护':'删除'}</button>`;
      return '<tr data-wl-id="'+id+'"><td>'+id+'</td><td>'+esc(w['名称'] || '—')+'</td><td class="wl-tag-cell">'+wlChips(id)+'</td><td>'
        +(w['动态负载'] ? '动态最长' : fmt(w['输入Token'],0))+' / '+fmt(w['输出Token'],0)+'</td>'
        +'<td>'+showPrefixRatio(w.prefix_ratio)+'</td><td>'+(w['TTFT上限(s)'] == null ? '待标定' : fmt(w['TTFT上限(s)']))+'</td>'
        +'<td>'+pressureText(pressureDefaults(id,pressures))+'</td>'
        +'<td>'+(id === 'W07' ? '默认值 '+longestDefaults().revision+' / 压力 '+(pressures.get(id)?.revision || 0) : String(w.workloadRevision || 1))+'</td><td>'+(stopped ? '已停用' : esc(ids))+'</td>'
        +'<td><div class="row">'+edit+'<button data-workload="copy" data-key="'+id+'">'+(id === 'W07' ? '复制为固定负载' : '复制')+'</button>'
        +'<button data-workload="'+(stopped ? 'enable' : 'disable')+'" data-key="'+id+'">'+(stopped ? '启用' : '停用')+'</button>'+deletion+'</div></td></tr>';
    }).join('')+'</tbody></table></div>'+(rows.length?'':'<p class="empty">没有匹配的负载</p>'));
}

function workloadInput(name, label, value, type, options = '') {
  return '<div class="field"><label for="wl-'+name+'">'+label+'</label><input id="wl-'+name+'" name="'+name+'" type="'+type
    +'" value="'+esc(value ?? '')+'" '+options+'></div>';
}

function openWorkloadEditor(id, copyFrom, previous = null, pressure = null, previousTags = null) {
  if(workloadCatalog().deletedIds?.includes(id||copyFrom))throw Error('该负载已删除');
  const tags=workloadTagForm(id||copyFrom,previousTags);
  const values = previous || catalogEditableValues(id || copyFrom);
  const name = !previous && copyFrom && values.name ? (values.name.slice(0,77)+' 副本') : values.name;
  const input = !previous && copyFrom === 'W07' ? null : values.input;
  if (id === 'W07') {
    if (workloadCatalogView().disabled.has(id)) throw Error('请先启用负载');
    openDrawer('编辑 W07 · 动态最长','默认值只影响新建或确认重新生成的用例',
      '<form id="wl-editor" data-key="W07">'+
      note('输入长度在 Step 03 按容量计算。完整 PD 和纯 D 输出 1024 Token，纯 P 输出 1 Token。公共前缀为 0，纯 D 不适用。')+
      '<div class="formgrid two">'+workloadInput('name','名称',values.name,'text','maxlength="80"')+
      workloadInput('ttft','默认 TTFT (s) · 纯 D 不适用',values.ttft,'number','step="any" placeholder="待标定"')+
      '</div><div class="field"><label for="wl-conditions">适用条件说明</label>'+
      '<textarea id="wl-conditions" name="conditions" maxlength="500">'+esc(values.conditions)+'</textarea></div>'+
      tags+pressureForm(id,pressure)+note('TPOT 沿用评价点 20 / 50 ms。模板预留初值 1024 Token，固定负载重复次数初值 3。摸高按策略独立采样。')+
      '<div id="wl-error" role="alert"></div></form>',
      b6('取消','close6')+'<button class="primary" data-workload="preview">预览变更</button>');
    return;
  }
  const title = id ? '编辑 '+id : copyFrom === 'W07' ? '复制为固定负载 · 请填写固定输入长度' : '新增基础负载';
  openDrawer(title,'设置基础负载并预览生成的标准用例',
    '<form id="wl-editor" data-key="'+(id || '')+'"><div class="formgrid">'
      +workloadInput('name','名称',name,'text','maxlength="80"')
      +workloadInput('input','输入 Token',input,'number','min="1" step="1"')
      +workloadInput('output','输出 Token',values.output,'number','min="1" step="1"')
      +workloadInput('prefix_ratio',PREFIX_LABEL,values.prefix_ratio,'number','min="0" max="1" step="any"')
      +workloadInput('ttft','TTFT 目标 (s)',values.ttft,'number','min="0" step="any" placeholder="待标定"')
      +'</div>'+tags+pressureForm(id,pressure)+'<fieldset><legend>派生方式</legend><div class="row">'
      +workloadPhases.map(([phase]) => '<label class="inline-check"><input type="checkbox" name="phases" value="'+phase+'"'
        +(values.phases.includes(phase)?' checked':'')+'>'+phase+'</label>').join('')
      +'</div></fieldset><div class="field"><label for="wl-conditions">适用条件</label><textarea id="wl-conditions" name="conditions" maxlength="500">'
      +esc(values.conditions)+'</textarea></div><div id="wl-error" role="alert"></div></form>',
    b6('取消','close6')+'<button class="primary" data-workload="preview">预览变更</button>');
}

let pendingWorkload;
function previewWorkload() {
  const editor = $('wl-editor');
  if (!editor||!commitTagInput()) return;
  const form = new FormData(editor);
  const numeric = key => String(form.get(key)).trim() === '' ? null : Number(form.get(key));
  const values = {
    name:String(form.get('name')).trim(), input:numeric('input'), output:numeric('output'),
    prefix_ratio:numeric('prefix_ratio'), ttft:numeric('ttft'), phases:form.getAll('phases'),
    conditions:String(form.get('conditions')).trim(),
  };
  const id = editor.dataset.key;
  try {
    const old = id ? catalogEditableValues(id) : null;
    if (editor.querySelector(':invalid')) throw Error('请核对输入值的格式和范围');
    const dynamic = id === 'W07';
    const keys = dynamic ? ['name','conditions','ttft'] : Object.keys(values);
    const changed = !old || keys.some(key => JSON.stringify(values[key]) !== JSON.stringify(old[key]));
    const definition = changed && !dynamic ? proposeWorkload(id,values) : null;
    const defaults = dynamic && changed ? {id, revision:longestDefaults().revision+1,
      name:values.name, conditions:values.conditions, ttft:values.ttft, source_type:'USER_INPUT'} : null;
    if (defaults) checkLongestDefault(defaults, defaults.revision);
    const workloadId = id || definition.id;
    const index = pressureIndex(DB);
    const before = pressureDefaults(workloadId,index);
    const disabled = workloadCatalogView().disabled.has(id);
    const pressure = disabled ? before : Object.fromEntries(pressureKeys.map(k => [k, numeric('default_'+k)]));
    const fields = Object.fromEntries(pressureKeys.map(k => ['default_'+k, pressure[k]]));
    checkPressureValues(fields);
    const change = pressureKeys.some(k => pressure[k] !== before[k]) ? {
      workloadId, revision:(index.get(workloadId)?.revision || 0)+1, ...fields
    } : null;
    const tags=[...wlEditing],tagsChanged=JSON.stringify(tags)!==JSON.stringify(workloadTags(workloadId));
    if (!definition && !defaults && !change && !tagsChanged) throw Error('没有需要保存的变更');
    pendingWorkload = {definition, defaults, values, id, tags, tagsChanged, catalog:workloadCatalog(), pressure, change,
      before, pressureCatalog:DB.fixedPressureCatalog};
    const format = (v, unit) => v == null ? '待标定' : fmt(v)+unit;
    const summary = [['输入 / 输出 Token',v => fmt(v.input,0)+' / '+fmt(v.output,0)],
      [PREFIX_LABEL,v => showPrefixRatio(v.prefix_ratio)],['TTFT',v => format(v.ttft,' s')]];
    const comparison = defaults ? kv([['名称',old.name+' → '+defaults.name],
      ['适用条件',old.conditions+' → '+defaults.conditions],
      ['默认 TTFT',format(old.ttft,' s')+' → '+format(defaults.ttft,' s')]]) : definition ? kv(summary.map(([label, display]) => [label, (old ? display(old)+' → ' : '')+display(definition)])) : '';
    const revision = defaults ? '默认值修订 '+defaults.revision : definition ? '修订 '+definition.revision : tagsChanged?(change?'标签和默认压力':'仅调整场景标签'):'仅调整默认压力';
    const cases = definition ? kv(workloadSlots(definition.phases).map((slot,i) => [definition.caseIds[i],slot.phase+(slot.tpot ? ' · TPOT '+slot.tpot+' ms' : '')])) : '';
    openDrawer('确认 '+workloadId+' · '+revision,'保存后供新建或重新生成用例使用',
      comparison + (tagsChanged?kv([['场景标签',(workloadTags(workloadId).join('、')||'无')+' → '+(tags.join('、')||'无')]]):'') + kv([['默认 N / C / R',(change ? pressureText(before)+' → ' : '') + pressureText(pressure)]])
        + cases + (id ? note((definition ? '' : '标准用例编号与负载修订不变。')+'已有测试套和已发布结果继续使用原配置。') : ''),
      '<button data-workload="back">返回编辑</button><button class="primary" data-workload="save">保存基础负载</button>');
  } catch (error) {
    $('wl-error').textContent = error.message;
  }
}

function saveWorkload() {
  if (!pendingWorkload || !$('drawerfoot').querySelector('[data-workload="save"]')) return;
  const {definition, defaults, catalog, pressureCatalog, before, pressure, change} = pendingWorkload;
  lcTransaction(() => {
    if (workloadCatalog() !== catalog || DB.fixedPressureCatalog !== pressureCatalog)
      throw Error('基础负载目录已更新，请重新预览');
    if (defaults) {
      const updated = {...catalog,dynamicDefaults:[...(catalog.dynamicDefaults || []),defaults]};
      validateWorkloadCatalog(updated);
      DB.workloadCatalog = updated;
      lcAudit('修改动态负载默认值',['W07'],'默认值修订 '+defaults.revision,
        {before:longestDefaults(catalog),after:defaults});
    }
    if (definition) {
      const updated = {...catalog, definitions:[...catalog.definitions, definition]};
      if(!pendingWorkload.id&&catalog.displayOrder)updated.displayOrder=[...catalog.displayOrder,definition.id];
      validateWorkloadCatalog(updated);
      DB.workloadCatalog = updated;
      lcAudit('保存基础负载', [definition.id], '修订 '+definition.revision, {
        revision:definition.revision, caseIds:definition.caseIds,
      });
    }
    saveWorkloadDisplay(pendingWorkload);
    if (change) {
      DB.fixedPressureCatalog = {version:1, changes:[...(pressureCatalog?.changes || []), change]};
      pressureIndex(DB);
      lcAudit('修改默认压力', [change.workloadId],
        '压力修订 '+change.revision+' · '+pressureText(before)+' → '+pressureText(pressure),
        {pressureRevision:change.revision, before, pressure});
    }
  });
  pendingWorkload = null;
  closeDrawer();
  render();
  toast('基础负载已保存');
}

function changeWorkloadAvailability(id, enabled) {
  const view = workloadCatalogView();
  if (view.state.deletedIds?.includes(id)||!view.allWorkloads.some(w => w['基础负载ID'] === id) || view.disabled.has(id) === !enabled) return;
  if (!confirm((enabled ? '启用 ' : '停用 ')+id+'？')) return;
  const catalog = workloadCatalog();
  lcTransaction(() => {
    if (workloadCatalog() !== catalog) throw Error('基础负载目录已更新，请重新操作');
    const disabled = enabled ? catalog.disabled.filter(item => item !== id) : [...catalog.disabled,id];
    DB.workloadCatalog = {...catalog, disabled};
    lcAudit(enabled ? '启用基础负载' : '停用基础负载',[id],'调整目录可用状态');
  });
  render();
}

document.addEventListener('click', event => {
  const target = event.target.closest('button[data-workload]');
  if (!target || typeof LC_ADMIN === 'undefined' || !LC_ADMIN || lcAdminTab !== 'workloads') return;
  if (!lcFresh()) return;
  const {workload:action,key:id} = target.dataset;
  try {
    if (action === 'new') openWorkloadEditor();
    if (action === 'edit') openWorkloadEditor(id);
    if (action === 'copy') openWorkloadEditor('',id);
    if (action === 'preview') previewWorkload();
    if (action === 'back' && pendingWorkload) openWorkloadEditor(pendingWorkload.id,'',pendingWorkload.values,pendingWorkload.pressure,pendingWorkload.tags);
    if(action==='delete'||action==='protection')wlReviewDelete(id);
    if(action==='delete-confirm')wlDelete(id);
    if(action==='order')wlOrderPanel();
    if(action==='order-save'||action==='order-view')wlSaveOrder(action==='order-view');
    if (action === 'save') saveWorkload();
    if (action === 'enable' || action === 'disable') {changeWorkloadAvailability(id,action === 'enable');closeDrawer();}
  } catch(error) {
    toast(error.message);
  }
});

// Read-only directory. Only its collapsed state is a persistent UI preference.
const loadFoldKey='performance-lab.case-directory.folded';
let loadFolded=false;
try { loadFolded=localStorage.getItem(loadFoldKey)==='1'; } catch {}

function loadDirectoryIndex(w){
  const lengths=[w['输入Token'],w['输出Token']].map(n=>n>0&&n%1024===0?n/1024+'K':n);
  return [w['基础负载ID'],w['名称'],...workloadTags(workloadKey(w)),w['输入Token'],w['输出Token'],lengths.join('/'),
    w['输入Token']+'/'+w['输出Token'],w['动态负载']?'动态最长':''].join(' ').toLowerCase();
}

function filterLoadDirectory(input){
  const table=$('load-directory');
  const query=input.value.toLowerCase().replace(/[\s,，]/g,'');
  const tag=document.querySelector('[data-load-tag]')?.value;
  let count=0;
  for(const row of table.querySelectorAll('[data-load-index]')){
    row.hidden=!!(tag&&!workloadTags(row.dataset.loadId).includes(tag))||!row.dataset.loadIndex.replace(/[\s,，]/g,'').includes(query);
    if(!row.hidden)count++;
  }
  table.querySelector('[data-load-empty]').hidden=count>0;
  $('load-count').textContent=count;
  table.scrollTop=0;
}

function renderLoadDirectory(workloads,cases){
  const pressures=pressureIndex(DB);
  const totals=[['基础负载',workloads.length],...['完整PD','纯P','纯D'].map(phase=>
    [phase,cases.filter(c=>c['测试方式']===phase).length]),['标准评价点',cases.length]];
  const rows=workloads.map(w=>{
    const key=w['基础负载ID'],id=esc(key),ttft=w['TTFT上限(s)'];
    return `<tr data-load-id="${id}" data-load-index="${esc(loadDirectoryIndex(w))}">
      <td><button class="action" data-action="workload-filter" data-key="${id}">${id}</button></td>
      <td>${esc(w['名称']||'—')}</td><td class="wl-tag-cell">${wlChips(id)}</td>
      <td>${w['动态负载']?'动态最长':fmt(w['输入Token'],0)} / ${fmt(w['输出Token'],0)}</td>
      <td>${esc(showPrefixRatio(w.prefix_ratio))}</td>
      <td>${ttft==null?'待标定':esc(String(ttft))}</td>
      <td data-load-pressure="${id}">${esc(pressureText(pressureDefaults(key,pressures)))}</td>
      <td><button class="action" data-action="workload-filter" data-key="${id}" aria-label="查看 ${id} 关联用例">查看 ›</button></td>
    </tr>`;
  }).join('');
  return `<section class="panel load-directory">
    <div class="load-totals">${totals.map(([label,n])=>`<span>${label}<b>${n}</b></span>`).join('')}</div>
    <div class="load-head"><h3>基础负载库</h3>
      <span data-load-summary ${loadFolded?'hidden':''}><span id="load-count">${workloads.length}</span> / ${workloads.length}</span>
      <input data-load-search type="search" class="finput" aria-label="搜索基础负载" placeholder="编号、名称或输入 / 输出长度" ${loadFolded?'hidden':''}>
      <select data-load-tag aria-label="负载标签" ${loadFolded?'hidden':''}><option value="">全部标签</option>${wlTagsOf(workloads).map(t=>`<option value="${esc(t)}">${esc(t)}</option>`).join('')}</select>
      <button data-load-toggle aria-expanded="${!loadFolded}" aria-controls="load-directory">${loadFolded?'展开':'收起'}</button>
    </div>
    <div id="load-directory" ${loadFolded?'hidden':''}>
    <table data-t108-static aria-label="启用的基础负载"><thead><tr>
      <th>负载 ID</th><th>名称</th><th>场景标签</th><th>输入 / 输出 (Token)</th><th>公共前缀比例 (0–1)</th><th>默认 TTFT (s)</th>
      <th scope="col" title="固定负载的默认请求数 / 并发数 / 请求速率 (req/s)">默认 N / C / R</th><th>关联用例</th>
    </tr></thead><tbody>${rows}<tr data-load-empty ${rows?'hidden':''}><td colspan="8" class="empty">没有匹配的基础负载</td></tr></tbody></table>
    </div></section>`;
}

document.addEventListener('click',event=>{
  const button=event.target.closest('[data-load-toggle]');
  if(!button)return;
  loadFolded=!loadFolded;
  button.setAttribute('aria-expanded',String(!loadFolded));
  button.textContent=loadFolded?'展开':'收起';
  for(const node of button.closest('.load-directory').querySelectorAll('[data-load-search],[data-load-tag],[data-load-summary],#load-directory'))
    node.hidden=loadFolded;
  try { localStorage.setItem(loadFoldKey,loadFolded?'1':'0'); } catch {}
});
document.addEventListener('input',event=>{
  if(event.target.matches('[data-load-search]'))filterLoadDirectory(event.target);
});
