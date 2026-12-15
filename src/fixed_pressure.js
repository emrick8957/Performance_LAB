// Execution defaults are independent of workload definitions and Case numbering.
// A missing catalog means built-in defaults. Never materialize it while reading.
const pressureKeys = ['data_num', 'concurrency', 'request_rate'];
const pressureLetters = ['N', 'C', 'R'];
const maximumPressure = {default_data_num:8, default_concurrency:1, default_request_rate:0};
const builtinPressure = {default_data_num:128, default_concurrency:32, default_request_rate:0};

function checkPressureValues(values) {
  const {default_data_num:n, default_concurrency:c, default_request_rate:r} = values;
  if (!Number.isSafeInteger(n) || n < 1) throw Error('默认请求数须为正整数');
  if (!Number.isSafeInteger(c) || c < 1 || c > n) throw Error('默认并发须为正整数且不能超过请求数');
  if (!Number.isFinite(r) || r < 0) throw Error('默认速率须为非负数');
}

function pressureIndex(workspace) {
  const catalog = workspace.fixedPressureCatalog;
  const latest = new Map();
  if (catalog === undefined) return latest;
  if (catalog?.version !== 1 || !Array.isArray(catalog.changes))
    throw Error('默认压力目录无效，请在管理端核对');
  const known = new Set(D.workloads.map(w => w['基础负载ID']));
  for (const def of workspace.workloadCatalog?.definitions || []) known.add(def.id);
  for (const change of catalog.changes) {
    const id = change?.workloadId;
    if (!known.has(id) || change.revision !== (latest.get(id)?.revision || 0) + 1)
      throw Error('默认压力的负载或修订号无效');
    checkPressureValues(change);
    latest.set(id, change);
  }
  return latest;
}

function pressureDefaults(id, index) {
  const entry = index.get(id) || (id === 'W07' ? maximumPressure : builtinPressure);
  return {data_num:entry.default_data_num, concurrency:entry.default_concurrency,
    request_rate:entry.default_request_rate};
}

function pressureValues(row) {
  return Object.fromEntries(pressureKeys.map(key => [key, row[key] ?? null]));
}

function pressureText(row) {
  return pressureKeys.map(key => row[key] ?? '—').join(' / ');
}

// Freeze a source only on generation, explicit copy or edit. A legacy read must
// not change a single byte of a fingerprinted row.
function pressureStamp(row, kind, references = {}) {
  row.pressureSource = {kind, ...references, initial:pressureValues(row), manualFields:[]};
  return row;
}

function notePressureEdit(row, changes) {
  const fields = pressureKeys.filter(key => Object.hasOwn(changes,key) && row[key] !== changes[key]);
  if (!fields.length) return;
  if (!row.pressureSource?.initial || !Array.isArray(row.pressureSource.manualFields)) pressureStamp(row,'legacy');
  const source = row.pressureSource;
  row.pressureSource = {...source, manualFields:[...new Set([...source.manualFields, ...fields])]};
  if (typeof row.origin === 'string' && row.origin.startsWith('历史N/C回放')) row.origin = '原配置含历史参考，压力已手调';
}

function pressureLabel(row) {
  const src = row.pressureSource;
  const labels = {workloadDefault:'负载默认', copy:'原套配置', scan:'摸高采样',
    maximum:'最长序列', standard:'原标准', legacy:'原配置', followup:'同组补测', retest:'同组复测',
    historical:'原计划未知'};
  if (!src?.initial || !Array.isArray(src.manualFields)) return '<span class="muted" title="旧记录未冻结逐字段来源">原配置</span>';
  const label = labels[src.kind] || '原配置';
  const manual = pressureKeys.map((key,i) => src.manualFields.includes(key) ? pressureLetters[i] : '').join('');
  const ref = src.kind === 'workloadDefault' ? src.workloadId+' · 压力修订 '+src.pressureRevision
    : src.suiteId ? src.suiteId+' · V'+src.version+' · '+src.runName : '';
  const title = [label, ref, '初值 '+pressureText(src.initial), manual && '已手调 '+manual].filter(Boolean).join(' · ');
  return '<span class="muted" title="'+esc(title)+'">'+esc(manual ? '手调 '+manual : label)+'</span>';
}

function pressureRegenMessage() {
  const overwritten = W.rows.filter(r => r.pressureSource?.manualFields?.length ||
    r.pressureSource?.kind === 'copy' || W.caseListState === 'inherited').length;
  const scope = W.rows.length ? '将覆盖当前 '+W.rows.length+' 行'+(overwritten ? '，其中 '+overwritten+' 行已手调或继承' : '')+'。' : '';
  const rule = W.mode === 'slo' ? '按当前摸高策略重新采样。'
    : W.suite === 'Unified' ? '重新生成将使用现行负载默认压力，最长序列沿用专项策略。' : '重新生成将使用原标准执行配置。';
  return scope+rule;
}

function pressureForm(id, previous) {
  const values = previous || pressureDefaults(id, pressureIndex(DB));
  const disabled = workloadCatalogView().disabled.has(id) ? ' disabled' : '';
  return '<fieldset><legend>固定负载默认压力</legend><div class="formgrid">'
    +workloadInput('default_data_num','总请求数 N',values.data_num,'number','min="1" step="1"'+disabled)
    +workloadInput('default_concurrency','最大并发 C',values.concurrency,'number','min="1" step="1"'+disabled)
    +workloadInput('default_request_rate','请求速率 R (req/s)',values.request_rate,'number','min="0" step="any"'+disabled)
    +'</div><span class="muted">仅影响后续新建或重新生成的固定负载用例。单改压力保留标准用例编号。</span></fieldset>';
}
