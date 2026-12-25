const CONFIG_FIELDS = {
  model: {label:'模型名称', step:2, required:true},
  quant: {label:'数据格式', step:2, required:true},
  device: {label:'设备型号', step:2, required:true},
  version: {label:'vLLM-Ascend版本', step:3, required:true},
  deploy: {label:'部署形态', step:3, required:true},
  product_combination: {label:'产品组合', step:3},
  cann: {label:'CANN版本', step:3, manual:true},
  driver: {label:'驱动版本', step:3, manual:true},
  firmware: {label:'固件版本', step:3, manual:true},
};
const CONFIG_SEED = JSON.parse($('config-catalog-seed').textContent);
const DEPLOY_BEHAVIORS = ['PD分离','PD混部'];
const CONFIG_PLACEHOLDERS = new Set(['其他（待确认）','未知','未配置','待确认','—','-']);
let configAdmin = {field:'model', tab:'items', search:'', status:'', asc:true};

function configDirectory(workspace=DB) {
  return workspace.configCatalog ?? CONFIG_SEED;
}

function configItems(field, enabledOnly=false) {
  const items = configDirectory().items.filter(item => item.field === field && (!enabledOnly || item.enabled));
  return items.sort((left,right) => left.order - right.order || left.id.localeCompare(right.id, 'en'));
}

function configTextValid(value, limit, blank=false) {
  return typeof value === 'string' && (blank || value.length > 0) && value === value.trim()
    && [...value].length <= limit && !/[\u0000-\u001f\u007f-\u009f]/.test(value);
}

function configValueValid(value) {
  return configTextValid(value,160) && !CONFIG_PLACEHOLDERS.has(value);
}

function validConfigRow(item) {
  return item && Object.hasOwn(CONFIG_FIELDS,item.field) && /^[A-Za-z0-9_-]{1,96}$/.test(item.id)
    && configValueValid(item.value) && configTextValid(item.label,160) && configTextValid(item.note,300,true)
    && configTextValid(item.source,200,true) && ['RECOMMENDED','NORMALIZED','USER_INPUT'].includes(item.source_type)
    && typeof item.enabled === 'boolean' && typeof item.offered === 'boolean' && (!item.enabled || item.offered)
    && Number.isSafeInteger(item.order) && item.order >= 0
    && (item.field === 'deploy'
      ? DEPLOY_BEHAVIORS.includes(item.behavior) && (!DEPLOY_BEHAVIORS.includes(item.value) || item.value === item.behavior)
      : !Object.hasOwn(item,'behavior'));
}

function validateConfigCatalog(directory) {
  if (directory?.version !== 1 || !Number.isSafeInteger(directory.revision) || directory.revision < 0
      || !Array.isArray(directory.items) || !directory.defaults || typeof directory.defaults !== 'object'
      || Array.isArray(directory.defaults) || Object.keys(directory).length !== 4) throw Error('配置目录格式无效');
  const items = new Map();
  const values = new Set();
  for (const item of directory.items) {
    if (!validConfigRow(item) || typeof item.id !== 'string') throw Error('配置值、顺序或部署行为无效');
    const key = JSON.stringify([item.field,item.value]);
    if (items.has(item.id) || values.has(key)) throw Error('配置 ID 或同类别的配置值已存在');
    items.set(item.id,item);
    values.add(key);
  }
  for (const [field,id] of Object.entries(directory.defaults)) {
    const item = items.get(id);
    if (item?.field !== field || !item?.enabled) throw Error('默认值须引用同类别的启用项');
  }
}

function configStoredSuites(workspace) {
  return [...workspace.suites, ...(workspace.trash ?? []).map(row => row.payload?.suite).filter(Boolean)];
}

function configVersions(suite) {
  return [suite, ...(suite.revisions ?? []).map(row => row.snapshot).filter(Boolean)];
}

function validateConfigBackup(workspace) {
  if (Object.hasOwn(workspace,'configCatalog')) validateConfigCatalog(workspace.configCatalog);
  if (!Object.hasOwn(workspace,'configCatalogBindings')) return;
  const bindings = workspace.configCatalogBindings;
  if (!bindings || typeof bindings !== 'object' || Array.isArray(bindings)) throw Error('冻结配置索引无效');
  const suites = configStoredSuites(workspace);
  for (const [suiteId,versions] of Object.entries(bindings)) {
    if (!versions || typeof versions !== 'object' || Array.isArray(versions) || !Object.keys(versions).length) {
      throw Error('冻结配置版本索引无效');
    }
    for (const [version,binding] of Object.entries(versions)) {
      const suite = suites.filter(item => item.id === suiteId).flatMap(configVersions)
        .find(item => String(item.version ?? '1.0') === version);
      if (!suite || !Number.isSafeInteger(binding?.catalogRevision) || binding.catalogRevision < 0
          || !binding.fields || typeof binding.fields !== 'object' || Array.isArray(binding.fields)) {
        throw Error('历史测试配置来源缺少对应测试套或版本');
      }
      for (const [field,row] of Object.entries(binding.fields)) {
        if (!Object.hasOwn(CONFIG_FIELDS,field) || !row || !['catalog','manual','history'].includes(row.kind)
            || !(row.kind === 'history' ? configTextValid(row.value,160,true) : configValueValid(row.value))
            || !configTextValid(row.label,160)
            || row.kind === 'catalog' && !configTextValid(row.id,96)
            || row.kind === 'manual' && !CONFIG_FIELDS[field].manual
            || row.kind === 'history' && !configTextValid(row.sourceVersion,96)
            || field === 'deploy' && !DEPLOY_BEHAVIORS.includes(row.behavior)
            || suite.profile[field] !== configActual(field,row)) throw Error('历史测试配置来源与执行值不一致');
      }
      for (const [field,spec] of Object.entries(CONFIG_FIELDS)) {
        if ((spec.required || suite.profile[field]) && !Object.hasOwn(binding.fields,field)) {
          throw Error('缺少历史测试配置来源');
        }
      }
    }
  }
}

function configBinding(item) {
  const result = {kind:'catalog',id:item.id,value:item.value,label:item.label};
  if (item.field === 'deploy') result.behavior = item.behavior;
  return result;
}

function configActual(field, binding) {
  return field === 'deploy' ? binding.behavior : binding.value;
}

function applyConfigDefaults(draft) {
  draft.catalogSelection = {};
  const catalog = configDirectory();
  for (const field of Object.keys(CONFIG_FIELDS)) {
    const item = catalog.items.find(item => item.id === catalog.defaults[field] && item.enabled);
    draft[field] = item ? configActual(field,item) : '';
    if (item) draft.catalogSelection[field] = configBinding(item);
  }
  if(PdTopology.mixed(draft))draft.parallel='';
  return PdTopology.restore(draft,draft);
}

function draftFromFrozen(suite) {
  const draft = Object.assign(legacyDraftTemplate(),clone(suite.profile));
  draft.parallel=suite.profile.parallel??'';
  const previous = DB.configCatalogBindings?.[suite.id]?.[suite.version]?.fields;
  draft.catalogSelection = {};
  for (const field of Object.keys(CONFIG_FIELDS)) {
    if (!Object.hasOwn(suite.profile,field)) delete draft[field];
    if (previous?.[field]?.kind === 'catalog' || previous?.[field]?.kind === 'manual') {
      draft.catalogSelection[field] = clone(previous[field]);
    }
  }
  draft.catalogAncestor = {version:String(suite.version ?? '1.0'), values:Object.fromEntries(
    Object.keys(CONFIG_FIELDS).map(field => [field,suite.profile[field] ?? null]))};
  return PdTopology.restore(draft,suite.profile);
}

function catalogDraftIssue(field, draft=W) {
  const spec = CONFIG_FIELDS[field];
  const value = draft[field];
  const selected = draft.catalogSelection?.[field];
  if (value === undefined || value === null || value === '') {
    const noOptions = !configItems(field,true).length;
    return spec.required ? {message:noOptions ? '暂无可用选项，请管理员配置' : '请选择配置值'} : {};
  }
  const matches = selected && configActual(field,selected) === value;
  const items = configItems(field,true);
  if (matches && selected.kind === 'catalog') {
    const current = items.find(item => item.id === selected.id);
    if (current && current.value === selected.value && current.label === selected.label
        && current.behavior === selected.behavior) return {binding:configBinding(current)};
  } else {
    if (matches && selected.kind === 'manual' && spec.manual && configValueValid(value)) return {binding:selected};
    const current = items.find(item => item.value === value && configActual(field,item) === value);
    if (current) return {binding:configBinding(current)};
    if (spec.manual && configValueValid(value)) return {binding:{kind:'manual',value,label:value}};
  }
  const history = draft.catalogAncestor;
  const mayRetain = history?.values[field] === value && typeof value === 'string'
    && (field !== 'deploy' || DEPLOY_BEHAVIORS.includes(value))
    && (draft.catalogEditing || draft.rows.some(row => row.inheritGroup));
  if (mayRetain && draft.catalogKeepHistory && configTextValid(value,160)) {
    const binding = {kind:'history',sourceVersion:history.version,value,label:selected?.label ?? value};
    if (field === 'deploy') binding.behavior = value;
    return {binding};
  }
  const original=configItems(field).find(item=>selected?.id && item.id===selected.id);
  const cause=!original?'找不到原选项':original.enabled===false?'原选项已停用':'选项名称或配置已更改';
  return {message:cause+'，请核对原值后重新选择', mayRetain};
}

function configIssues(step) {
  return Object.entries(CONFIG_FIELDS).filter(([,spec]) => !step || step === spec.step)
    .map(([field,spec]) => ({spec, ...catalogDraftIssue(field)})).filter(issue => issue.message);
}

function configReady(step) {
  const issues = configIssues(step);
  if (!issues.length) return true;
  toast(issues[0].spec.label + ' · ' + issues[0].message);
  return false;
}

function freezeConfigBinding(suite) {
  const fields = {};
  for (const field of Object.keys(CONFIG_FIELDS)) {
    const {binding,message} = catalogDraftIssue(field);
    if (message) throw Error(CONFIG_FIELDS[field].label + ' · ' + message);
    if (binding) fields[field] = binding;
  }
  DB.configCatalogBindings ??= {};
  DB.configCatalogBindings[suite.id] ??= {};
  DB.configCatalogBindings[suite.id][suite.version] = {catalogRevision:configDirectory().revision,fields};
}

function configDraftField(field, hint='') {
  const spec = CONFIG_FIELDS[field];
  const value = W[field] ?? '';
  const selected = W.catalogSelection?.[field];
  const {binding,message} = catalogDraftIssue(field);
  const text = configPrompt(field,binding,message,hint);
  const lead = '<label for="w-'+field+'">'+esc(spec.label)+'</label>';
  if (spec.manual) {
    const list = configItems(field,true).map(item => '<option value="'+esc(item.value)+'">'+esc(item.label)+'</option>').join('');
    return '<div class="field">'+lead+'<input id="w-'+field+'" data-w="'+field+'" data-config-field="'+field
      +'" class="finput" maxlength="160" list="config-'+field+'" value="'+esc(value)
      +'" placeholder="选择常用值或填写实际版本"><datalist id="config-'+field+'">'+list+'</datalist>'+text+'</div>';
  }
  const options = configItems(field,true).map(item => {
    const label = item.behavior && item.behavior !== item.label ? item.label+' · '+item.behavior : item.label;
    return '<option value="'+esc(item.value)+'" '+(binding?.id === item.id ? 'selected' : '')+'>'+esc(label)+'</option>';
  }).join('');
  const old = value && binding?.kind !== 'catalog'
    ? '<option selected disabled value="">'+esc(selected?.label ?? value)+'（原值）</option>' : '';
  return '<div class="field">'+lead+'<select id="w-'+field+'" data-w="'+field+'" data-config-field="'+field
    +'"><option value="">'+(spec.required ? '请选择' : '未配置')+'</option>'+old+options+'</select>'+text+'</div>';
}

function configPrompt(field,binding,message,hint) {
  const text = message || (binding?.kind === 'history' ? '沿用此修订的历史配置'
    : field === 'deploy' && binding?.behavior ? '执行行为 · '+binding.behavior : hint);
  return text ? '<small class="'+(message ? 'config-error' : 'muted')+'">'+esc(text)+'</small>' : '';
}

function captureConfigField(el) {
  if (W.generated.length) return;
  const field = el.dataset.configField;
  const previous = W.catalogSelection?.[field];
  const spec = CONFIG_FIELDS[field];
  const value = el.value.trim();
  const item = configItems(field,true).find(item => item.value === value);
  W.catalogSelection ??= {};
  if (item) W.catalogSelection[field] = configBinding(item);
  else if (spec.manual && value) W.catalogSelection[field] = {kind:'manual',value,label:value};
  else delete W.catalogSelection[field];
  const actual = item ? configActual(field,item) : value;
  if (JSON.stringify(previous) !== JSON.stringify(W.catalogSelection[field])) invalidateDraftConfirmation();
  updateField({dataset:{w:field},type:'text',value:actual});
}

function configDeploySummary() {
  const behavior=W.deploy || '待绑定';
  const selection=W.catalogSelection?.deploy;
  const description=selection?.label && selection.label !== behavior ? selection.label+' / '+behavior : behavior;
  return behavior === 'PD分离' ? description+' / '+(W.p??'—')+'P'+(W.d??'—')+'D / '+(W.pcards??'—')+' + '+(W.dcards??'—')+' 卡' : description;
}

function configDraftNotice() {
  if (W.generated?.length) return '';
  const issues = configIssues();
  if (!issues.length || W.step < 5) return '';
  const items = issues.map(issue => '<li>'+esc(issue.spec.label+' · '+issue.message)+'</li>').join('');
  const action = issues.some(issue => issue.mayRetain)
    ? '<button data-config-action="keep-history">确认沿用未修改的历史配置</button>' : '';
  const steps = [...new Set(issues.map(issue => issue.spec.step))].map(step =>
    '<button data-v6="jump" data-key="'+step+'">返回 Step 0'+step+'</button>').join('');
  return '<div class="info warning"><strong>请核对后再冻结配置</strong><ul>'+items
    +'</ul><div class="row">'+steps+action+'</div></div>';
}

function frozenConfigSummary(suite) {
  const source = DB.configCatalogBindings?.[suite.id]?.[suite.version];
  if (!source) return '';
  return section('历史测试配置来源',kv(Object.entries(source.fields).map(([key,item]) => [
    CONFIG_FIELDS[key].label, item.label === configActual(key,item) ? item.label
      : item.label+' / '+configActual(key,item)
  ])), '配置目录修订 '+source.catalogRevision);
}

function configReferenced(item) {
  if (item.offered) return true;
  const bound = Object.values(DB.configCatalogBindings ?? {}).some(versions => Object.values(versions)
    .some(version => version.fields[item.field]?.id === item.id));
  return bound || DB.draft?.[item.field] === item.value || configStoredSuites(DB).some(suite =>
    configVersions(suite).some(version => version.profile?.[item.field] === item.value));
}

function offlineCatalogChange(change) {
  const before = configDirectory();
  const directory = clone(before);
  const original = directory.items.find(entry => entry.id === change.id);
  const prior = original && clone(original);
  if (change.id && !original) throw Error('配置已不存在，请刷新列表');
  let item = original;
  let title;
  if (change.operation === 'save') {
    item = {...change.item,id:original?.id ?? 'cfg-'+crypto.randomUUID(),offered:!!original?.offered || change.item.enabled,
      source_type:'USER_INPUT', source:'管理员配置管理'};
    if (original) {
      const changed = original.value !== item.value || original.behavior !== item.behavior;
      if (changed && configReferenced(original)) throw Error('此配置的实际值或执行行为已受保护，请新增后停用旧项');
      if (!changed) Object.assign(item,{source_type:original.source_type,source:original.source});
      directory.items[directory.items.indexOf(original)] = item;
    } else {
      directory.items.push(item);
    }
    if (change.makeDefault) directory.defaults[item.field] = item.id;
    else if (directory.defaults[item.field] === item.id) delete directory.defaults[item.field];
    title = original ? '编辑配置' : change.copiedFrom ? '复制配置' : '新增配置';
  } else if (change.operation === 'toggle') {
    item.enabled = !item.enabled;
    item.offered ||= item.enabled;
    if (!item.enabled && directory.defaults[item.field] === item.id) delete directory.defaults[item.field];
    title = item.enabled ? '启用配置' : '停用配置';
  } else if (change.operation === 'setDefault') {
    directory.defaults[item.field] = item.id;
    title = '设为默认配置';
  } else if (change.operation === 'clearDefault') {
    delete directory.defaults[item.field];
    title = '取消默认配置';
  } else if (change.operation === 'delete') {
    if (configReferenced(item)) throw Error('此配置已供选用或有业务引用，只能停用');
    directory.items.splice(directory.items.indexOf(item),1);
    title = '删除未引用配置';
  } else {
    throw Error('无法应用此操作，请核对配置及操作类型');
  }
  if (JSON.stringify(before) === JSON.stringify(directory)) return;
  directory.revision += 1;
  validateConfigCatalog(directory);
  const raw = lcStoredRaw;
  const saved = raw === null ? {version:6,seq:0,suites:[],results:[],imports:[],draft:null} : JSON.parse(raw);
  saved.configCatalog = directory;
  saved.audit ??= [];
  saved.audit.push({
    id:'AUD-CFG-'+crypto.randomUUID(),at:isoNow(),actor:'本地管理员入口',action:title,ids:[item.id],reason:'',
    catalogField:item.field,catalogRevision:directory.revision,before:prior ?? null,
    after:change.operation === 'delete' ? null : item,beforeDefault:before.defaults[item.field] ?? null,
    afterDefault:directory.defaults[item.field] ?? null,
  });
  if (localStorage.getItem(STORAGE) !== raw) throw Error('工作区已更新，请刷新目录后重试');
  const serialized = JSON.stringify(saved);
  localStorage.setItem(STORAGE,serialized);
  lcSync(serialized);
}

function configAction(label, action, id='', cls='', disabled=false) {
  return '<button class="'+cls+'" data-config-action="'+action+'" data-key="'+esc(id)+'" '
    +(disabled ? 'disabled' : '')+'>'+esc(label)+'</button>';
}

function renderConfigAdmin() {
  const {field,tab,search,status,asc} = configAdmin;
  const tabs = '<div class="row">'+configAction('配置目录','items','',tab === 'items' ? 'primary' : '')
    +configAction('变更记录','audit','',tab === 'audit' ? 'primary' : '')+'</div>';
  const intro = head('配置管理','维护 Step02 和 Step03 的可选值及新草稿默认值。',tabs,'');
  if (tab === 'audit') return intro+configAuditTable();
  const groups = [2,3].map(step => '<div><strong>0'+step+(step === 2 ? ' 被测对象' : ' 环境信息')+'</strong><div class="row">'
    +Object.entries(CONFIG_FIELDS).filter(([,spec]) => spec.step === step).map(([key,spec]) =>
      configAction(spec.label,'field',key,key === field ? 'primary' : '')).join('')+'</div></div>').join('');
  const items = configItems(field).filter(item => (!status || item.enabled === (status === 'enabled'))
    && (!search || [item.label,item.value,item.note].some(value => value.toLowerCase().includes(search.toLowerCase()))));
  if (!asc) items.reverse();
  const controls = '<form id="config-filter" class="row">'
    +'<label>搜索 <input class="finput" id="config-search" value="'+esc(search)+'" placeholder="配置值、名称或备注"></label>'
    +'<label>状态 <select id="config-status"><option value="">全部</option>'
    +'<option value="enabled" '+(status === 'enabled' ? 'selected' : '')+'>已启用</option>'
    +'<option value="disabled" '+(status === 'disabled' ? 'selected' : '')+'>已停用</option></select></label>'
    +'<button type="submit" class="action">筛选</button></form>';
  const defaults = configDirectory().defaults;
  const rows = items.map(item => {
    const isDefault = defaults[field] === item.id;
    return '<tr data-config-id="'+esc(item.id)+'"><td>'+esc(item.value)+'</td><td>'+esc(item.label)+
      (item.behavior ? '<small class="muted"> · '+esc(item.behavior)+'</small>' : '')+'</td><td>'
      +pill(item.enabled ? '启用' : '停用',item.enabled ? 'green' : 'gray')+'</td><td>'
      +(isDefault ? pill('默认','blue')+' '+configAction('取消默认','clearDefault',item.id)
        : configAction('设默认','setDefault',item.id,'',!item.enabled))+'</td><td>'+item.order+'</td><td class="wrap">'
      +esc(item.note || '—')+'</td><td class="actions104">'+configAction('编辑','edit',item.id)
      +configAction('复制','copy',item.id)+configAction(item.enabled ? '停用' : '启用','toggle',item.id)
      +configAction('删除','delete',item.id,'danger',configReferenced(item))+'</td></tr>';
  }).join('');
  return intro+'<section class="panel"><div class="panelbody config-groups">'+groups+'</div></section>'
    +'<section class="panel">'+titlePanel(CONFIG_FIELDS[field].label,items.length+' 条',configAction('新增配置','add','','primary'))
    +'<div class="panelbody">'+controls+'<div class="tablewrap"><table><thead><tr><th>配置值</th><th>显示名称</th>'
    +'<th>状态</th><th>默认</th><th>'+configAction(asc ? '顺序 ↑' : '顺序 ↓','sort')+'</th><th>备注</th><th>操作</th>'
    +'</tr></thead><tbody>'+(rows || '<tr><td colspan="7" class="empty">暂无匹配配置</td></tr>')
    +'</tbody></table></div></div></section>';
}

function configAuditTable() {
  const rows = DB.audit.filter(event => event.catalogField).slice().reverse().map(event => '<tr><td>'+
    esc(createdTime9(event.at))+'</td><td>'+esc(event.action)+'</td><td>'+esc(CONFIG_FIELDS[event.catalogField]?.label ?? event.catalogField)
    +'</td><td>'+esc(event.ids.join(' / '))+'</td><td>'+esc(event.actor)+'</td><td>'+event.catalogRevision
    +'</td><td>'+configAction('查看差异','auditDetail',event.id)+'</td></tr>').join('');
  return '<section class="panel">'+titlePanel('配置变更记录')+
    '<div class="tablewrap"><table><thead><tr>'+['时间','操作','类别','配置 ID','入口','目录修订','详情'].map(value => '<th>'+value+'</th>').join('')
    +'</tr></thead><tbody>'+(rows || '<tr><td colspan="7" class="empty">暂无变更记录</td></tr>')+'</tbody></table></div></section>';
}

function openConfigEditor(mode,id) {
  const field = configAdmin.field;
  const items = configItems(field);
  const original = items.find(item => item.id === id);
  const isEdit = mode === 'edit';
  const locked = isEdit && configReferenced(original);
  const item = isEdit ? original : {value:'',label:'',note:'',enabled:true,behavior:original?.behavior ?? '',
    order:Math.min(Number.MAX_SAFE_INTEGER, Math.max(0,...items.map(entry => entry.order))+10)};
  const title = {add:'新增',edit:'编辑',copy:'复制'}[mode]+CONFIG_FIELDS[field].label;
  const textField = (name,label,max,disabled=false) => '<div class="field"><label for="config-'+name+'">'+label
    +'</label><input class="finput" id="config-'+name+'" maxlength="'+max+'" value="'+esc(item[name] ?? '')+'" '
    +(disabled ? 'disabled' : '')+'></div>';
  const behavior = field === 'deploy' ? '<div class="field"><label for="config-behavior">执行行为</label>'
    +'<select id="config-behavior" '+(locked ? 'disabled' : '')+'><option value="">请选择</option>'
    +DEPLOY_BEHAVIORS.map(value => '<option value="'+value+'" '+(value === item.behavior ? 'selected' : '')+'>'+value+'</option>').join('')
    +'</select></div>' : '';
  const order = '<div class="field"><label for="config-order">显示顺序</label><input class="finput" id="config-order" type="number" min="0" step="1" value="'+item.order+'"></div>';
  const checks = '<label class="row"><input type="checkbox" id="config-enabled" '+(item.enabled ? 'checked' : '')+'> 启用</label>'
    +'<label class="row"><input type="checkbox" id="config-default" '
    +(isEdit && configDirectory().defaults[field] === item.id ? 'checked' : '')+'> 设为新草稿默认值</label>';
  openDrawer(title,isEdit ? original.id : '保存时分配配置 ID',
    (locked ? note('实际值及执行行为已受保护。可编辑名称、顺序和备注。','warning') : '')
    +'<p id="config-form-error" class="config-error" role="alert"></p><div class="formgrid">'
    +textField('value','配置值',160,locked)+textField('label','显示名称',160)+behavior+order+textField('note','备注',300)
    +'</div><div class="row">'+checks+'</div>',
    configAction('取消','close')+configAction('保存','submit',isEdit ? id : '','primary'));
  $('config-form-error').dataset.copiedFrom = mode === 'copy' ? id : '';
  $(locked ? 'config-label' : 'config-value').focus();
}

function readConfigEditor(id) {
  const field = configAdmin.field;
  const value = $('config-value').value.trim();
  const item = {field,value,label:$('config-label').value.trim() || value,enabled:$('config-enabled').checked,
    order:$('config-order').valueAsNumber,note:$('config-note').value.trim()};
  if (field === 'deploy') item.behavior = $('config-behavior').value;
  if (!configValueValid(value)) throw Error('请填写实际名称或版本，不可填写未知、待定等临时值');
  if (configItems(field).some(row => row.id !== id && row.value === value)) throw Error('同类别的配置值已存在');
  if (!Number.isSafeInteger(item.order) || item.order < 0) throw Error('显示顺序须为非负整数');
  if (field === 'deploy' && (!DEPLOY_BEHAVIORS.includes(item.behavior)
      || DEPLOY_BEHAVIORS.includes(value) && item.behavior !== value)) throw Error('部署形态须绑定对应的既有执行行为');
  const makeDefault = $('config-default').checked;
  if (makeDefault && !item.enabled) throw Error('默认值须引用启用项');
  return {operation:'save',id:id || null,item,makeDefault,copiedFrom:$('config-form-error').dataset.copiedFrom || null};
}

function commitCatalogOperation(change) {
  if (!LC_ADMIN) return;
  if (LAB_SHARED.mode) {
    const state = LAB_SHARED.changeCatalog(change);
    lcSync(JSON.stringify(state));
    LAB_SHARED.observe(DB);
  } else {
    if (!lcStorageOK || !lcFresh()) throw Error('工作区无法保存或已更新，请刷新后重试');
    offlineCatalogChange(change);
  }
  closeDrawer();
  render();
  toast('配置目录已保存');
}

document.addEventListener('submit',event => {
  if (event.target.id !== 'config-filter' || !LC_ADMIN) return;
  event.preventDefault();
  configAdmin.search = $('config-search').value.trim();
  configAdmin.status = $('config-status').value;
  render();
});

document.addEventListener('click',event => {
  const button = event.target.closest('button[data-config-action]');
  if (!button) return;
  const {configAction:action,key} = button.dataset;
  if (action === 'keep-history' && !LC_ADMIN && configIssues().some(issue => issue.mayRetain)) {
    W.catalogKeepHistory = true;
    invalidateDraftConfirmation();
    saveDraft();
    render();
    return;
  }
  if (!LC_ADMIN || lcAdminTab !== 'config') return;
  try {
    if (action === 'items' || action === 'audit') {
      configAdmin.tab = action;
      render();
    } else if (action === 'field' && Object.hasOwn(CONFIG_FIELDS,key)) {
      Object.assign(configAdmin,{field:key,search:'',status:'',asc:true});
      render();
    } else if (action === 'sort') {
      configAdmin.asc = !configAdmin.asc;
      render();
    } else if (action === 'auditDetail') {
      const record = DB.audit.find(event => event.id === key);
      if (record) openDrawer('配置变更差异',record.ids.join(' / '),
        '<pre class="codepreview">'+esc(JSON.stringify({before:record.before,after:record.after,
          beforeDefault:record.beforeDefault,afterDefault:record.afterDefault},null,2))+'</pre>',configAction('关闭','close'));
    } else if (action === 'close') {
      closeDrawer();
    } else if (['add','edit','copy'].includes(action)) {
      openConfigEditor(action,key);
    } else if (action === 'submit') {
      commitCatalogOperation(readConfigEditor(key));
    } else if (['setDefault','clearDefault','toggle','delete'].includes(action)) {
      const item = configItems(configAdmin.field).find(entry => entry.id === key);
      if (!item) return;
      if (action === 'delete' && !confirm('删除未引用的配置「'+item.label+'」？')) return;
      if (action === 'toggle' && item.enabled && !confirm('停用「'+item.label+'」？已有草稿保留原值并提示确认。')) return;
      commitCatalogOperation({operation:action,id:key});
    }
  } catch (error) {
    const target = $('config-form-error');
    if (target) target.textContent = error.message;
    else toast(error.message);
  }
});
