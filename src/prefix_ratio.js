// Public-prefix configuration and read-only resolution of historical evidence.
const PREFIX_LABEL = '公共前缀比例(0-1)';
const PREFIX_CONTRACT = 'prefix_ratio_v1';
const prefixRatioHeaders = ['prefix_ratio', PREFIX_LABEL, '公共前缀比例(0~1)', '公共前缀比例', '前缀比例'];
const prefixPercentHeaders = ['prefix_ratio_pct', '公共前缀比例(%)', '前缀比例(%)'];

function prefixRatio(value) {
  return typeof value === 'number' && value >= 0 && value <= 1 ? value : null;
}

function legacyPrefixPercent(value) {
  return typeof value === 'number' ? prefixRatio(value / 100) : null;
}

function parsePrefixCell(value, percent = false) {
  let text = String(value ?? '').trim();
  if (percent && text.endsWith('%')) text = text.slice(0, -1).trim();
  if (!/^[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:e[+-]?\d+)?$/i.test(text)) return null;
  return percent ? legacyPrefixPercent(Number(text)) : prefixRatio(Number(text));
}

const normHeader8=x=>String(x??'').trim().replace(/（/g,'(').replace(/）/g,')').replace(/\s+/g,'').toLowerCase();

function prefixCells(raw, percentOnly = false) {
  const ratioKeys = new Set(prefixRatioHeaders.map(normHeader8));
  const percentKeys = new Set(prefixPercentHeaders.map(normHeader8));
  return Object.entries(raw || {}).flatMap(([column, value]) => {
    const key = normHeader8(column), percent = percentKeys.has(key);
    return (percent || !percentOnly && ratioKeys.has(key)) && String(value ?? '').trim() !== ''
      ? [{column, value, ratio:parsePrefixCell(value, percent)}] : [];
  });
}

function explicitHistoricalPrefix(raw) {
  const cells = prefixCells(raw, true);
  return cells.length && cells.every(cell => cell.ratio === cells[0].ratio) ? cells[0].ratio : null;
}

function frozenPrefixRatio(suite, row) {
  if (!row || row.phase === '纯D') return null;
  const ratio = prefixRatio(row.prefix_ratio);
  if (ratio !== null || !suite) return ratio;
  const evidence = (DB.prefixConfEvidence || []).find(e => e.suiteId === suite.id && e.version === suite.version);
  return prefixRatio(evidence?.rows.find(c => c.name === row.name)?.prefix_ratio);
}

function resultPrefixRatio(suite, run, index) {
  const version = run?.configVersion;
  const frozenSuite = version && suite?.version !== version
    ? suite?.revisions?.find(revision => revision.snapshot?.version === version)?.snapshot : suite;
  const row = resultCase102(frozenSuite, run, index);
  if ((row?.phase ?? run?.raw?.phase ?? run?.raw?.['测试方式']) === '纯D') return null;
  return prefixRatio(run?.prefix_ratio) ?? frozenPrefixRatio(frozenSuite, row) ?? explicitHistoricalPrefix(run?.raw);
}

function showPrefixRatio(value, phase) {
  return phase === '纯D' ? '不适用' : value === null || value === undefined ? '未知' : String(value);
}

function pendingPrefixConflict(suite, identity, version=suite?.version, workspace=DB) {
  if (!suite || !identity) return false;
  const batches=workspace.imports || [];
  for (let i=batches.length-1;i>=0;i--) {
    const batch=batches[i];
    if (batch.suiteId !== suite.id) continue;
    if (batch.prefixVerifications?.some(row=>row.identity===identity&&row.version===version)) return false;
    if (batch.issues?.some(row=>row.identity===identity&&row.prefixConflict?.version===version)) return true;
  }
  return false;
}

function prefixResultCheck(suite, row, raw, identity) {
  const reported = prefixCells(raw);
  const notApplicable = cell => row.phase === '纯D' && /^(不适用|n\/a)$/i.test(String(cell.value).trim());
  const cells = reported.filter(cell => !notApplicable(cell));
  const provided = cells.length > 0 || reported.some(notApplicable);
  const ratio = frozenPrefixRatio(suite, row);
  // A numeric value in the old pure-D template can be an exact CONF protocol placeholder.
  const expected = row.phase === '纯D' ? prefixRatio(row.prefix_ratio) : ratio;
  let reason = '';
  if (cells.some(cell => cell.ratio === null)) reason = '回填值格式无效';
  else if (cells.some(cell => cell.ratio !== expected)) reason = '回填值与冻结配置不一致或缺少可核对的配置';
  const pending = pendingPrefixConflict(suite,identity);
  if (!reason && !provided && pending) {
    reason = '此 Run 有历史配置异常，请填写核实后的公共前缀比例';
  }
  return {ratio, verified:!reason&&pending&&provided,
    conflict:reason ? {expected:ratio, reported:cells, version:suite.version, reason} : null};
}

function checkResultPrefix(record, suite, row) {
  if (!row) return;
  const {ratio, conflict, verified} = prefixResultCheck(suite, row, record.raw, record.identity);
  record.prefix_ratio = ratio;
  if (verified) record.prefixVerified = true;
  if (!conflict) return;
  record.prefixConflict = conflict;
  record.errors.push('公共前缀比例配置异常：'+conflict.reason+'（冻结值 '+showPrefixRatio(ratio,row.phase)+'）');
  record.valid = false;
}

function quarantineConflictingPrefixes(rows) {
  const held = new Set(rows.filter(row => row.prefixConflict).map(row => row.identity));
  for (const row of rows) {
    if (!row.prefixConflict && held.has(row.identity)) {
      row.errors.push('同一批次的 Run 存在公共前缀比例冲突');
      row.valid = false;
    }
  }
  return rows;
}

function preparePrefixRun(row, profile) {
  const prepared = clone(row);
  if (profile.prefixContract === PREFIX_CONTRACT) {
    delete prepared.target_cache;
    delete prepared.design_prefix_ratio;
  }
  return prepared;
}

// Historical configuration archives are associated without changing a frozen row or fingerprint.
function archivedPrefixEvidence(files, filename) {
  const decode = name => {
    if (!files[name]) throw Error('配置包缺少 '+name);
    return files[name];
  };
  const snapshot = JSON.parse(decode('suite_snapshot.json'));
  const profile = JSON.parse(decode('run_profile.json'));
  const suite = suiteOf(snapshot.id);
  if (!suite || profile.test_suite_id && profile.test_suite_id !== suite.id ||
      profile.suite_id && profile.suite_id !== suite.id ||
      snapshot.version !== suite.version || snapshot.route !== suite.route ||
      profile.route !== suite.route || profile.config_version && profile.config_version !== suite.version ||
      !Array.isArray(snapshot.rows)) throw Error('配置包无法关联当前工作区的同版本、同路径测试套');
  if (profile.config_fingerprint && profile.config_fingerprint !== configFingerprint105(snapshot))
    throw Error('历史配置包快照指纹不一致');

  const conf = new Map();
  for (const line of decode('tests.conf').split(/\r?\n/)) {
    if (!line.trim() || line.trimStart().startsWith('#')) continue;
    const cells = line.split(',');
    if (cells.length !== CONF_FIELDS.length || !cells[0] || conf.has(cells[0]))
      throw Error('tests.conf 必须为 14 列且运行名称唯一');
    conf.set(cells[0], cells);
  }
  const rows = [];
  const position = CONF_FIELDS.indexOf('prefix_ratio');
  const matches = (row, values) => CONF_FIELDS.every((key,i) => i === position ||
    row[key] == null || String(row[key]) === values[i]);
  for (const row of suite.rows) {
    if (row.phase === '纯D' || prefixRatio(row.prefix_ratio) !== null) continue;
    const found = snapshot.rows.filter(c => c.name === row.name && c.case_id === row.case_id && c.phase === row.phase);
    const values = conf.get(row.name);
    if (!values || found.length !== 1 || !matches(row, values) || !matches(found[0], values)) continue;
    const ratio = parsePrefixCell(values[position]), snapshotRatio = prefixRatio(found[0].prefix_ratio);
    if (ratio !== null && (snapshotRatio === null || ratio === snapshotRatio)) rows.push({name:row.name,prefix_ratio:ratio,source:filename});
  }
  if (!rows.length) throw Error('配置包中没有可关联、且仍缺少冻结前缀配置的运行用例');
  return {suiteId:suite.id, version:suite.version, file:filename, rows};
}

async function attachArchivedPrefix(file) {
  if (!file || !LC_ADMIN) return;
  try {
    if (file.size > 20e6) throw Error('配置包超过 20 MB');
    const included = new Set(['suite_snapshot.json','run_profile.json','tests.conf']);
    const files = await unzipEntries(await file.arrayBuffer(),name=>included.has(name));
    const evidence = archivedPrefixEvidence(files,file.name);
    let added = 0;
    lcTransaction(() => {
      const all = DB.prefixConfEvidence || [];
      const previous = all.find(e => e.suiteId === evidence.suiteId && e.version === evidence.version);
      const existing = new Map(previous?.rows.map(row => [row.name,row.prefix_ratio]));
      for (const row of evidence.rows) {
        if (existing.has(row.name) && existing.get(row.name) !== row.prefix_ratio)
          throw Error('历史配置证据与之前登记的前缀配置冲突');
      }
      const fresh = evidence.rows.filter(row => !existing.has(row.name));
      if (!fresh.length) return;
      const known = {...evidence, rows:[...(previous?.rows || []), ...fresh]};
      DB.prefixConfEvidence = [...all.filter(e => e !== previous), known];
      added = fresh.length;
      lcAudit('登记历史 CONF 前缀配置',[evidence.suiteId],file.name,{version:evidence.version,count:added});
    });
    render();
    toast(added ? '已登记 '+added+' 条历史 CONF 前缀配置' : '该配置包的前缀证据已登记');
  } catch (error) {
    toast('登记失败：'+error.message);
  }
}

document.addEventListener('change', event => {
  const input = event.target;
  if (input.id === 'archived-prefix-conf') {
    const file = input.files?.[0];
    input.value = '';
    void attachArchivedPrefix(file);
  }
});
