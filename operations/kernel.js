/* These adapters run with the verified private JS library, never in public assets. */
function opsDeferred(fact, kind) {
  const lineage = fact.lineage || {};
  const sheet = lineage.source_sheet || '';
  const raw = lineage.raw_field || fact.metric;
  const ownField = kind === 'Data Master' ? fact.metric : raw;
  const row = lookupMetric(kind, sheet, ownField);
  const inherited = lookupMetric('日报源', sheet, raw);
  const deferred = [row, inherited].find(r => r?.status === '暂缓');
  if (deferred && kind === 'Data Master' && globalThis.opsDeferredRows) {
    globalThis.opsDeferredRows.push({dictionaryRow:deferred.row, row:fact.row, field:ownField,
      rawValue:fact.value, source:fact.source, quality:fact.quality, lineage, status:'暂缓'});
  }
  return Boolean(deferred);
}

function opsDirectory(dictionary) {
  metricDirectory = compileMetricDirectory(dictionary);
  return Array.from(metricDirectory.index.values(), row => ({
    ...row, dictionarySha: dictionary.sha, sheet: '01 原字段映射',
    hasStandardMapping: Boolean(row.id),
    dependency: row.status === '暂缓' ? '暂缓，保留原始证据，不参与分析及报告计算' : ''
  }));
}

async function opsRead(file, kind, mapping, config) {
  const raw = await xlsxToInput(file, {
    period: {prevStart:'0001-01-01',end:'9999-12-31'}, readMode:'period', analysis:true
  });
  const daily = raw.meta.inputFormat === 'DAILY_SOURCE_S';
  if (daily !== (kind === 'daily')) throw Error('事实源类型不匹配');
  const data = normalizeInput(raw);
  mapping.decisions = config.aliases || {};
  bindMapping(data, mapping);
  const range = [data.min, data.max];
  const catalog = [...analysisCatalog(data,metricDirectory).values()];
  return {data,mapping,range,catalog};
}

function opsAnalyze(payload) {
  opsDirectory(payload.dictionary);
  const {mapping,meta,facts,records,kind,range,query,days,reviews} = payload;
  const data = {meta,facts,metricIndex:new Map(),importContext:{recordContext:records}};
  for (const fact of facts) {
    const rows = data.metricIndex.get(fact.metric) || [];
    rows.push(fact);
    data.metricIndex.set(fact.metric, rows);
  }
  initUsage(data,mapping);
  const ctx=indexAnalysisSource(data,metricDirectory,kind,range,mapping,reviews);
  for(const day of days) ctx.days.add(day);
  return calculateAnalysis(ctx,query);
}
