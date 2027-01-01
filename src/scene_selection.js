// Only project active baseline rows already visible in this LAB session.
// No Run, workspace, raw file or calculation result is persisted as a preference.
function sceneBaselineRows() {
  const rows = [],
    privateSource = paCapabilities().export;
  if (LC_ADMIN) return rows;
  const suites = new Map(DB.suites.map((s) => [s.id, s]));
  const runs = new Map(),
    sources = new Map(),
    batches = new Map(),
    files = new Map();
  const fingerprints = new Map(),
    scopes = ['qps', 'ttft90', 'ttft'].map((k) => METRICS8.find((m) => m.baseKey === k));
  for (const run of DB.results) {
    if (!isBaselinePublished103(run)) continue;
    runs.set(run.id, run);
    if (run.sourceKey) sources.set(run.sourceKey, sources.has(run.sourceKey) ? null : run);
  }
  for (const item of DB.imports || []) batches.set(item.id, item.suiteId);
  const str = (value) => String(value ?? '').trim();
  const num = (value) =>
    typeof value === 'number' ? (Number.isFinite(value) ? value : null) : numericCompareText(str(value));
  for (const f of v7rows()) {
    if (
      f.theory ||
      f.scene !== '固定负载' ||
      f.dataType !== '固定负载结果' ||
      f.baselineEvidence !== '原始结果' ||
      f.phase !== '完整PD'
    )
      continue;
    const run = f.r.__result ? runs.get(f.r.__result) : sources.get(f.key);
    if (!run) continue;
    const suite = suites.get(run.suiteId);
    const snap =
      suite &&
      baselineReadConfig(suite, run, [suite, ...(suite.revisions || []).map((v) => v.snapshot)], fingerprints)
        .snapshot;
    const frozenId = snap ? JSON.stringify([suite.id, snap.version, run.configFingerprint || null]) : null;
    // A file or import identifies a source, not a verified test batch.
    const batchId = run.importId && batches.get(run.importId) === run.suiteId ? run.importId : null;
    const file = str(run.file || f.source);
    if (file && !files.has(file)) files.set(file, files.size + 1);
    const load = f.loadEvidence;
    const conflict = (key, value) => {
      const raw = run.raw || {},
        names = [key, M8[key].header, M8[key].label, M8[key].source, ...(alias[key] || [])]
          .filter(Boolean)
          .map(normHeader8);
      const reported = Object.keys(raw).some((k) => names.includes(normHeader8(k)) && str(raw[k]));
      return (reported || run.metricProvenance?.[key]) && paActualConflict(run, key, value);
    };
    // Use the Run's registered value first. Only derive when its frozen topology agrees.
    const cards = num(f.cards), total = num(f.total), original = num(f.pertotal);
    const profile = snap?.profile;
    const topologyOK = profile && profile.deploy === f.deploy && Number.isSafeInteger(cards) && cards > 0 && profile.cards === cards &&
      (f.deploy === 'PD混部' || (f.deploy === 'PD分离' &&
        [f.pc,f.dc,f.pi,f.di].every(x=>Number.isSafeInteger(x) && x>0) && f.pc+f.dc===cards &&
        !(f.pc%f.pi) && !(f.dc%f.di) && profile.pcards===f.pc && profile.dcards===f.dc &&
        profile.p===f.pi && profile.d===f.di));
    const meta = run.metricProvenance?.e2e_tps_per_card;
    const computed = meta?.type === '派生计算';
    const valid = n => Number.isFinite(n) && n >= 0;
    const derive = !str(f.pertotal) && run.values?.e2e_tps_per_card == null && topologyOK && valid(total);
    const originalOK = valid(original) && (!computed || (topologyOK &&
      (!meta.denominatorType || meta.denominatorType === '总卡') &&
      (meta.denominator == null || num(meta.denominator) === cards)));
    const perTotal = derive ? total / cards : originalOK ? original : null;
    const cardSource = perTotal == null ? '' : derive || computed
      ? '派生计算 · E2E 吞吐 ÷ ' + (meta?.denominator || cards) + ' 张总卡（测试套配置）'
      : '原始单卡值 · ' + (meta?.field || '单卡 E2E 吞吐');
    const asPercent = v => valid(v) && v <= 1 ? Number((v*100).toFixed(8)) : null;
    rows.push({
      row: rows.length + 1,
      runId: run.id,
      suiteId: run.suiteId,
      releaseId: baselineEntry103(run)?.releaseId || f.release,
      adviceRef: LAB_SHARED.sceneReference(run.id),
      active: true,
      file: privateSource ? file : file ? '来源 ' + files.get(file) : '',
      batchId,
      frozenId,
      case: f.caseid,
      kind: f.dataType,
      source: f.baselineEvidence,
      phase: f.phase,
      model: str(f.model),
      ver: str(f.version),
      path: v7route(f),
      dev: str(f.device),
      deploy: str(f.deploy),
      product: str(f.product),
      quant: str(f.quant),
      parallel: str(f.parallel),
      context: num(f.context),
      cards: num(f.cards),
      pi: num(f.pi),
      di: num(f.di),
      pc: num(f.pc),
      dc: num(f.dc),
      i: num(f.input),
      o: num(f.output),
      p: run.prefixConflict ? null : num(f.prefixRatio),
      n: num(f.n),
      c: num(f.c),
      rate: load.rate.status === 'known' ? num(load.rate.value) : null,
      g: load.prefixCount.status === 'known' ? num(load.prefixCount.value) : null,
      ncConflict: conflict('total_req', f.n) || conflict('max_concurrency', f.c),
      configConflict: !snap,
      actualI: num(f.ain),
      actualO: num(f.aout),
      avgF: num(f.ttft),
      avgP: num(f.tpot),
      sec: num(f.time),
      f: num(f.ttft90),
      t: num(f.tpot90),
      out: num(f.out),
      per: num(f.perout),
      qps: num(f.qps),
      total, perTotal, cardSource, inputTps:num(f.in), perIn:num(f.perin),
      reqIn:num(f.reqIn), reqOut:num(f.reqOut), prefill:num(f.prefill), sysc:num(f.sysc),
      success:asPercent(run.values?.success_rate), joint:asPercent(run.values?.joint_slo_rate),
      cache:asPercent(run.values?.actual_cache_rate),
      scopes: Object.fromEntries(scopes.map((metric) => [metric.baseKey, paScope(run, metric, f.phase)])),
    });
  }
  return rows;
}

// The board is a projection. Never persist measured records or grant detail access via column preferences.
function sceneBoardAccess(shared, team) {
  const member = !!(shared.publicEntry && shared.sceneSummaryOnly &&
    team?.member === true && !team.admin && !team.control && typeof team.id === 'string' && team.id.startsWith('member:') &&
    ['engineer', 'analyst'].includes(team.role));
  return {
    member,
    scope: member ? [team.id, team.role].map(encodeURIComponent).join('/') : '',
    rememberColumns: member || !shared.sceneSummaryOnly,
  };
}

// Only a condition that affects this row's decision can supersede a published recommendation.
// Changing a header, online conversion or the other goal does not change the chosen level.
function sceneTrialChanges(policy, published, goal) {
  return ['F','P'].some(k => {
    const key = goal + k;
    return policy[key] !== published[key] || (policy[key+'Stat'] || 'p90') !== (published[key+'Stat'] || 'p90');
  }) || policy.min > 0 || !!(policy.gainOn || policy.delayOn) || policy.reserve > 0;
}

function sceneBoardColumns(raw, allowed, defaults) {
  const ids = Array.isArray(raw?.ids) ? [...new Set(raw.ids.filter(id => allowed.has(id)))] : [];
  if (!ids.length) return { ids: defaults.slice(), widths: {} };
  const widths = Object.fromEntries(Object.entries(raw.widths || {}).filter(([id, width]) =>
    allowed.has(id) && Number.isInteger(width) && width >= 64 && width <= 360));
  return { ids, widths };
}

// Shadow DOM confines the two-level table, scene detail and settings drawer to this view.
// LAB continues to own the shell, navigation, identity, and current baseline revision.
const scenarioSelection = (() => {
  let cleanup;
  function close() {
    cleanup?.();
    cleanup = null;
  }
  async function mount(content) {
    close();
    const host = document.createElement('div');
    host.id = 'scene-selection';
    const root = host.attachShadow({ mode: 'open' });
    root.append(document.getElementById('scene-template').content.cloneNode(true));
    root.append(document.getElementById('lab-module-styles').cloneNode(true));
    content.replaceChildren(host);
    const $ = (id) => root.getElementById(id);
    const workspace = $('workspace');
    const controller = new AbortController(),
      { signal } = controller;
    const summaryOnly = LAB_SHARED.sceneSummaryOnly,
      publicEntry = LAB_SHARED.publicEntry,
      canPublishLimits = !summaryOnly && LAB_SHARED.mode === 'local';
    const access = sceneBoardAccess(LAB_SHARED, window.LAB_TEAM);
    const personal = access.member;
    const memberEpoch = personal ? window.LAB_TEAM.epoch : undefined;
    const memberKey = personal ? ['performanceLAB.scene.trial.v1', location.pathname, access.scope,
      encodeURIComponent(memberEpoch ?? '')].join('/') : '';
    const fixed = sceneBaselineRows();
    const aiEntry = window.labAI?.sceneEnabled
      ? '<button type="button" data-act="sceneAI" class="plain sceneAiButton">✦ AI 辅助选型</button>'
      : '';
    const byAdviceRef = new Map(fixed.filter((r) => r.adviceRef).map((r) => [r.adviceRef, r]));
    // Assign opaque labels once per visible data set so filtering by G cannot renumber imports.
    const importLabels = new Map();
    for (const { batchId } of fixed) {
      if (batchId && !importLabels.has(batchId))
        importLabels.set(batchId, '导入 ' + String(importLabels.size + 1).padStart(2, '0'));
    }
    const DATA_ID = 'active-baseline',
      RULE_ID = 'SCENE-1';
    const localRef = (r) => r.releaseId || r.runId;
    const cnMode = () => (mode === 'ask' ? '按需求选配置' : '按资源查承载');
    const mayExport = (scope) => (!summaryOnly || scope === 'book') && isLive() && lcFresh() && freshLimits();
    const db = DB,
      revision = LAB_SHARED.revision();
    let lockedRestore = false,
      lastStored = '',
      storeError = '';
    function isLive() {
      if (signal.aborted || !host.isConnected || S.view !== 'scenarioSelection') return false;
      if (db !== DB || revision !== LAB_SHARED.revision() || summaryOnly !== LAB_SHARED.sceneSummaryOnly ||
          access.scope !== sceneBoardAccess(LAB_SHARED, window.LAB_TEAM).scope ||
          (personal && memberEpoch !== window.LAB_TEAM?.epoch)) {
        render();
        return false;
      }
      return !lockedRestore;
    }
    cleanup = () => {
      controller.abort();
      clearTimeout(notify.timer);
      host.remove();
    };
    if (!fixed.length) {
      $('content').innerHTML =
        baselineHeader('场景选型推荐') + '<section class="panel"><div class="empty"><h3>暂无可用于选型的基线</h3><p>请先在基线查询中确认是否有已发布的固定负载、完整 PD 原始结果。</p><button type="button">查看基线查询</button></div></section>';
      const jump = $('content').querySelector('button');
      if (summaryOnly) jump.remove();
      else jump.onclick = () => go('history');
      if (aiEntry) {
        const empty = $('content').querySelector('.empty');
        empty.insertAdjacentHTML('beforeend', aiEntry);
        empty.querySelector('[data-act="sceneAI"]').onclick = () => window.labAI.openScene();
      }
      return;
    }
    let published, advice;
    try {
      // Only the inner content waits. Abort old requests on route changes.
      if(LAB_SHARED.mode&&LAB_SHARED.named){
        const loading=document.createElement('section');
        loading.className='panel empty';loading.setAttribute('role','status');loading.textContent='正在读取场景门限与建议并发…';
        workspace.hidden=true; workspace.before(loading);
        [published,advice]=await Promise.all([LAB_SHARED.sceneLimitsAsync(signal),LAB_SHARED.sceneAdviceAsync(signal)]);
        if(!isLive())return;
        loading.remove();workspace.hidden=false;
      }else{
        published = LAB_SHARED.sceneLimits();
        advice = LAB_SHARED.sceneAdvice();
      }
    } catch {
      if(!isLive())return;
      workspace.hidden=false;workspace.previousElementSibling?.matches('[role="status"]')&&workspace.previousElementSibling.remove();
      $('content').innerHTML =
        baselineHeader('场景选型推荐') + '<section class="panel empty"><h3>无法读取公网门限或建议并发</h3>' +
        '<p>已暂停推荐和导出。请检查连接或登录状态后重试。</p><button type="button">重新读取</button></section>';
      $('content').querySelector('button').onclick = () => render();
      return;
    }
    const {
      view, statText, tailWarning,
      targetG,
      req,
      status,
      topo,
      number,
      seconds,
      fixedN,
      numSort,
      uniq,
      kneeOn,
      kneeMode,
      rankOrder,
      rankTitle,
      kBlocked,
      kRule,
      ncValue,
      summaryName,
      groupName,
      compactDev,
      pctMargin,
      rankReason,
      rankExplanation,
      conflicting,
      hasLocks,
      groupOf,
      kFlag,
      meet,
      intentName,
      releaseLocks,
      token,
      percent,
      validate,
      onlineRef,
      people,
      kneeValidate,
      calculate: automaticResult,
      conditionString,
      configs,
      cmpLoad,
      loadName,
      pack,
      batchState,
      sampleText,
      ident,
      setup,
      limits,
      hw,
      kScanFor,
      kReason,
      kTest,
      kneeDefaults,
      mainId,
      base,
      locksOf,
      testKey,
      validLock,
      kPercent,
      kState,
      strictKneeReason,
      kSpan,
      failReason,
      kBoundary,
      kStatus,
      byRow,
    } = createSceneRules(fixed);
    let mode = 'ask',
      states = { ask: base('ask'), supply: base('supply') },
      ctx = null;
    const st = () => states[mode];
    const activeGoal = s => s.mode === 'ask' ? s.goal : s.chartGoal;
    const metricLabel = (k, s = st(), g = activeGoal(s)) =>
      (k === 'f' ? 'TTFT ' : 'TPOT ') + statText(s, g, k === 'f' ? 'F' : 'P');
    const columnStat = (p, goals, k) => {
      const labels = new Set(goals.map(g => statText(p, g, k)));
      return labels.size === 1 ? [...labels][0] : '按行口径';
    };

    // USER_INPUT is kept outside the evidence and the automatic selection rules.
    const manualLabel = publicEntry ? '本页试算' : '手动指定';
    const manualSaved = new Map(),
      manualDraft = new Map();
    const manualKey = (s, c, g) =>
      JSON.stringify([s.sceneId, setup(configs[s.conf]), s.i, s.o, s.p, c.current?.id, String(s.g), g,
        ...(s.contextMode && s.contextMode !== 'auto' ? [s.contextMode] : [])]);
    function calculate(s) {
      const c = automaticResult(s);
      if (s.mode !== 'supply' || !s.sceneId || !c.rows.length) return c;
      for (const a of c.pair) {
        const key = manualKey(s, c, a.goal);
        const choice =
          s === st() && currentScene && manualDraft.has(key) ? manualDraft.get(key) : manualSaved.get(key);
        if (!choice && c.current !== c.series[0]) continue;
        const record = choice || advice?.entries.find((e) => e.scene === s.sceneId && e.goal === a.goal &&
          e.context === (s.contextMode || 'auto') && a.rows.some(x => x.adviceRef === e.releaseId));
        const r = record && a.rows.find((x) => (choice || x.adviceRef === record.releaseId) &&
          x.c === record.c && x.g === record.g && !a.check.issues.has(x));
        if (!choice && record && personal && sceneTrialChanges(s, activeLimits(), a.goal)) {
          // Preserve the automatic result, including an empty or trend-only result.
          const issue = !r ? '实测待核' : manualRisk(r, a) || strictKneeReason(a, r) || '';
          a.comparison = '已发布 ' + record.c + ' 并发 · ' + (issue || '符合本次门限');
          continue;
        }
        if (!r) continue;
        const restriction = strictKneeReason(a, r);
        if (restriction) {
          // Preserve the independently calculated safe level (or no suggestion), and the original preference.
          a.deferred = (choice ? manualLabel : '已发布建议') + ' ' + r.c + ' 并发' + restriction + '，严格模式未采用';
          a.info += ' · ' + a.deferred;
          continue;
        }
        if (!choice) {
          if (!manualRisk(r, a)) {
            a.publishedChoice = true;
            a.suggested = r;
            a.info = a.trendOnly || a.invalid || a.problem ? '仅供趋势参考' : '通过门限';
          }
          continue;
        }
        a.automatic = a.suggested;
        a.manual = true;
        a.suggested = r;
        a.risk = manualRisk(r, a);
        const batchNote = a.differentImports ? '跨导入批次，仅供趋势参考' : '';
        a.info =
          [a.risk, batchNote].filter(Boolean).join(' · ') ||
          (a.problem
            ? '低档超限后重新达标，需复测'
            : a.invalid
              ? a.invalid
              : a.trendOnly
                ? '仅供趋势参考'
                : '通过预留后门限');
      }
      if (c.chosen.publishedChoice) c.pick = c.chosen.suggested;
      if (c.chosen.manual || c.chosen.publishedChoice) c.focus = c.chosen.suggested;
      return c;
    }
    const sceneApplyLabel = () => (book.method === mode ? '更新本行' : '切换并应用');
    function manualRisk(r, a) {
      const raw = status(r, a.L),
        safe = status(r, a.safe);
      return !raw.pass ? raw.reasons.join('、') : !safe.pass ? '预留后' + safe.reasons.join('、') : '';
    }
    function manualButton(r, a, c, detail = false) {
      if (c.check.issues.has(r))
        return '<span class="manualPending" title="' + esc(c.check.issues.get(r)) + '">待核</span>';
      const restriction = strictKneeReason(a, r);
      if (restriction)
        return '<span class="manualPending" title="' + esc(restriction) + '">严格模式暂缓</span>';
      const selected = a.manual && a.suggested === r;
      const label = selected ? '已指定' : '设为建议并发';
      if (selected) return '<span class="manualChosen" aria-current="true">✓ ' + label + '</span>';
      const note = manualRisk(r, a);
      return btn(
        'manualChoose',
        label,
        detail ? 'primary' : 'link manualAction',
        r.row,
        'title="' +
          esc(intentName(a.goal) + ' · ' + r.c + ' 并发' + (note ? ' · ' + note + '，需确认' : '')) +
          '" aria-label="将 ' +
          r.c +
          ' 设为建议并发"'
      );
    }
    function manualAdvice(a) {
      const n = a.suggested?.c ?? '—';
      if (!a.manual) return n;
      return (
        '<span class="manualNumber' +
        (a.risk ? ' manualWarn' : '') +
        '">' +
        n +
        '</span><small class="manualFlag">' + manualLabel + '</small>'
      );
    }
    function manualNote(s, a) {
      const r = a.suggested;
      const why = a.differentImports
        ? '导入来源不同，实际测试批次待核。'
        : a.mixed
          ? '前缀数量随并发变化。'
          : '';
      const note = a.risk
        ? a.risk + '，请核对门限。'
        : a.problem || (a.invalid && !a.differentImports)
          ? a.info + '。'
          : '';
      return (
        '<div class="kEvidence r7audit manualNote"><div class="kEvidenceHead"><div><h3>' +
        intentName(a.goal) +
        ' · ' + manualLabel + ' ' +
        r.c +
        ' 并发</h3></div>' +
        btn('manualAuto', '恢复自动推荐', 'plain manualRestore', a.goal) +
        '</div>' +
        '<div class="r7explain">' +
        (note ? '<b class="manualWarn">' + esc(note) + '</b> ' : '') +
        esc(why) +
        (a.trendOnly || a.invalid ? '手动选择仅供趋势参考。' : '') +
        '选择只对本场景的当前工况和性能目标生效。</div>' +
        onlineLine(s, a) +
        '</div>'
      );
    }
    function manualSummary(c) {
      const a = c.chosen,
        r = a.suggested;
      return (
        '<div class="insight manualSummary">' +
        title('当前建议并发', tag(manualLabel, 'teal')) +
        '<div class="manualValue">' +
        r.c +
        ' <small>并发</small></div>' +
        '<div class="manualKv"><span>输出吞吐</span><b>' +
        fixedN(r.out) +
        ' Token/s</b><span>TTFT ' + a.L.fLabel + '</span><b>' +
        number(seconds(r.f), 4) +
        ' s</b><span>TPOT ' + a.L.tLabel + '</span><b>' +
        number(r.t, 3) +
        ' ms</b></div>' +
        '<p class="' +
        (a.risk ? 'manualWarn' : '') +
        '">' +
        esc(a.risk || '该档通过当前门限及余量要求。') +
        '</p>' +
        '<p>恢复自动推荐后' +
        (a.automatic ? '将显示 ' + a.automatic.c + ' 并发。' : '将显示「—」，当前规则未给出推荐值。') +
        '</p></div>'
      );
    }
    function applyManual(value, confirmed = false) {
      const s = st();
      if (!ctx || s.mode !== 'supply' || !currentScene || summaryOnly || !isLive() || !lcFresh()) return;
      const a = ctx.chosen,
        r = value == null ? null : ctx.rows.find((x) => String(x.row) === String(value));
      if (value != null && (!r || ctx.check.issues.has(r) || strictKneeReason(a, r))) return;
      if (r && !confirmed && manualRisk(r, a)) {
        openD(
          '核对建议并发',
          intro(
            r.c + ' 并发 · ' + manualRisk(r, a),
            '该档未通过当前门限或预留要求，' + manualLabel + '后仍保留超限提示。',
            'warn'
          ) +
            '<div class="manualKv manualConfirm"><span>场景</span><b>' +
            esc(currentScene.name) +
            ' · ' +
            intentName(a.goal) +
            '</b>' +
            '<span>预留后时延上限</span><b>' +
            gateName(a.safe) +
            '</b><span>实测时延</span><b>' +
            number(seconds(r.f), 4) +
            ' s / ' +
            number(r.t, 3) +
            ' ms</b>' +
            '<span>最低输出吞吐</span><b>' +
            (a.safe.out ? number(a.safe.out, 2) + ' Token/s' : '不限') +
            '</b><span>实测输出吞吐</span><b>' +
            fixedN(r.out) +
            ' Token/s</b></div>',
          btn('close', '取消', 'plain') + btn('manualConfirm', '仍设为建议并发', 'primary', r.row)
        );
        return;
      }
      closeD();
      const levels = $('evidence')?.querySelector('.levels');
      const top = levels?.scrollTop || 0,
        left = levels?.scrollLeft || 0,
        work = $('workscroll').scrollTop;
      manualDraft.set(manualKey(s, ctx, a.goal), r ? { c: r.c, g: r.g } : null);
      refresh(false);
      const table = $('evidence')?.querySelector('.levels');
      if (table) {
        const picked = table.querySelector('tr.manualPicked');
        if (picked && levels) {
          const y =
            table.scrollTop + picked.getBoundingClientRect().top - table.getBoundingClientRect().top - top;
          if (y >= table.querySelector('thead').clientHeight && y + picked.clientHeight <= table.clientHeight)
            table.scrollTop = top;
        }
        table.scrollLeft = left;
      }
      $('workscroll').scrollTop = work;
      const msg = r
        ? manualLabel + ' ' + r.c + ' 并发'
        : '已恢复自动推荐' +
          (ctx.chosen.suggested ? ' · ' + ctx.chosen.suggested.c + ' 并发' : ' · 当前暂无推荐值');
      $('live').textContent = intentName(a.goal) + ' · ' + msg + '。点击「' + sceneApplyLabel() + '」保存。';
      $('applyhint').textContent = $('live').textContent;
      const dest =
        table?.querySelector('tr.manualPicked') || $('checkCapacity').querySelector('[data-pair].activeRow');
      if (dest) {
        dest.setAttribute('tabindex', '-1');
        dest.focus({ preventScroll: true });
      }
    }

    const esc = (v) =>
      String(v == null ? '' : v).replace(
        /[&<>"']/g,
        (a) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[a]
      );
    const shapes = {
      layers: '<path d="m3 7 9-4 9 4-9 4zM3 12l9 4 9-4M3 17l9 4 9-4"/>',
      tune: '<path d="M3 6h5m4 0h9M3 12h10m4 0h4M3 18h3m4 0h11"/><circle cx="10" cy="6" r="2"/><circle cx="15" cy="12" r="2"/><circle cx="8" cy="18" r="2"/>',
      server:
        '<rect x="3" y="3" width="18" height="7" rx="1.5"/><rect x="3" y="14" width="18" height="7" rx="1.5"/><path d="M6 6.5h.3M6 17.5h.3M15 6.5h3M15 17.5h3"/>',
      db: '<ellipse cx="12" cy="5" rx="8" ry="3"/><path d="M4 5v14c0 4 16 4 16 0V5M4 12c0 4 16 4 16 0"/>',
      book: '<path d="M12 6c-3-2-6-2-10-2v14q6-1 10 2 4-3 10-2V4q-7 0-10 2v14"/>',
      check: '<path d="m5 12 4 4L19 6"/>',
      download: '<path d="M12 3v12m-5-5 5 5 5-5M4 15v5h16v-5"/>',
      go: '<path d="M4 12h16m-6-6 6 6-6 6"/>',
      arrow: '<path d="m9 5 7 7-7 7"/>',
      close: '<path d="m5 5 14 14m0-14L5 19"/>',
      reset: '<path d="M3 5v6h6M3 11a9 9 0 1 1 2 7"/>',
      target:
        '<circle cx="12" cy="12" r="8"/><circle cx="12" cy="12" r="3"/><path d="M12 2v3M12 19v3M2 12h3m14 0h3"/>',
      compare: '<path d="M3 7h17l-4-4m5 14H4l4 4"/>',
      table: '<rect x="3" y="4" width="18" height="16" rx="2"/><path d="M3 9h18M3 14h18M9 9v11"/>',
      line: '<path d="M3 3v17h18M6 15l4-6 4 3 6-8"/>',
      search: '<circle cx="10.5" cy="10.5" r="7"/><path d="m16 16 5 5"/>',
      info: '<circle cx="12" cy="12" r="9"/><path d="M12 11v5m0-9v.5"/>',
      warn: '<path d="M12 3 2 21h20L12 3zm0 6v4m0 3v.4"/>',
      gear: '<rect x="5" y="5" width="14" height="14" rx="2"/><path d="M9 2v3m6-3v3m-6 14v3m6-3v3M2 9h3m-3 6h3m14-6h3m-3 6h3"/><path d="M9 9h6v6H9z"/>',
      down: '<path d="m5 9 7 7 7-7"/>',
      users: '<circle cx="9" cy="8" r="4"/><path d="M2 20v-2q0-4 7-4t7 4v2m0-16a4 4 0 0 1 0 8m3 2q3 1 3 5"/>',
      copy: '<rect x="9" y="9" width="12" height="12" rx="2"/><path d="M15 6V3H3v12h3"/>',
    };
    const ico = (id, size = 16) =>
      `<svg width="${size}" height="${size}" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linejoin="round" stroke-linecap="round" aria-hidden="true" class="ic">${shapes[id]}</svg>`;
    const btn = (act, label, cls = '', v = '', attr = '') =>
      `<button type="button" class="${cls}" data-act="${act}" data-id="${esc(v)}" ${attr}>${label}</button>`;
    const link = (a, l, v = '', attr = '') => btn(a, l, 'link', v, attr);
    const tag = (v, kind = 'muted') => `<span class="tag ${kind}">${esc(v)}</span>`;
    const seg = (act, vals, current, cls = '') =>
      `<div class="seg ${cls}">${vals.map(([k, l]) => btn(act, l, '', k, 'aria-pressed="' + (String(k) === String(current)) + '"')).join('')}</div>`;
    const options = (list, sel) =>
      list
        .map((k) => {
          const [v, l] = Array.isArray(k) ? k : [k, k];
          return `<option value="${esc(v)}"${String(v) === String(sel) ? ' selected' : ''}>${esc(l)}</option>`;
        })
        .join('');
    const select = (id, label, list, sel, cls = '') =>
      `<select id="${id}" class="${cls}" aria-label="${esc(label)}" title="${esc(label)}">${options(list, sel)}</select>`;
    const input = (id, label, v, unit = '', extra = '') =>
      `<span class="unit"><input type="number" aria-label="${esc(label)}" id="${id}" value="${Number.isFinite(v) ? v : ''}" step="any" ${extra}><span>${unit}</span></span>`;
    const field = (label, body, cls = '') =>
      `<div class="field ${cls}"><div class="label">${label}</div>${body}</div>`;
    const pick = (id, label, list, cls = '', now = st()[id]) => field(label, select(id, label, list, now), cls);
    const title = (name, sub = '', more = '') =>
      `<div class="sectionhead"><div class="cluster"><h2>${name}</h2>${sub}</div><div class="cluster">${more}</div></div>`;
    // Only expand duplicate captions, so quantization and parallelism differences remain selectable.
    const compactConfig = (r) =>
      r.model + ' · ' + r.path + ' ' + r.ver + ' · ' + compactDev(r) + ' ' + (r.cards ?? '—') + ' 卡 ' + topo(r);
    const copies = new Map();
    for (const r of configs) copies.set(compactConfig(r), (copies.get(compactConfig(r)) || 0) + 1);
    const configName = (r) => {
      if (!r) return '未选择配置';
      const label = compactConfig(r);
      if (copies.get(label) === 1) return label;
      return [
        label,
        r.quant,
        r.product,
        r.context ? '上下文 ' + token(r.context) : '',
        r.parallel,
        r.pc ? 'P/D 卡 ' + r.pc + '/' + r.dc : '',
      ]
        .filter(Boolean)
        .join(' · ');
    };
    const serieLabel = (a, ask = false) =>
      'N/C ' + (a?.nc ?? '待核') + ' · R ' + (a?.rate ?? '待核') + (ask ? ' · G ' + (a?.g ?? '待核') : '');
    const fileId = (r) => r.runId || '—';
    const rawTime = (r, k) => (k === 'f' ? number(seconds(r.f), 6) : number(r.t, 5));
    const oneLine = (r) => r.path + ' · ' + r.ver + ' · ' + r.quant;
    const formatMetric = (r, k) =>
      k === 'f' ? number(seconds(r.f), 4) : k === 'qps' ? number(r[k], 4) : number(r[k], 3);
    const detailBtn = (r, g, words = '详情') => link('row', words, r.row, 'data-goal="' + g + '"');
    const metrics = {
      out: ['输出吞吐', 'Token/s'],
      get f() { return [metricLabel('f'), 's']; },
      get t() { return [metricLabel('t'), 'ms']; },
      avgF: ['TTFT 平均', 's'], avgP: ['TPOT 平均', 'ms'],
      p90F: ['TTFT P90', 's'], p90P: ['TPOT P90', 'ms'],

      qps: ['QPS', 'req/s'],
      total: ['E2E 吞吐', 'Token/s'],
      per: ['单卡输出', 'Token/s/卡'],
    };
    function notify(msg) {
      clearTimeout(notify.timer);
      $('toast').textContent = msg;
      $('toast').hidden = false;
      notify.timer = setTimeout(() => ($('toast').hidden = true), 2800);
    }
    const lengths = (k) => uniq(fixed.map((r) => r[k]).filter((x) => Number.isSafeInteger(x) && x > 0));
    const ticksOut = uniq([128, ...lengths('o')]).sort(numSort),
      ticksIn = lengths('i').sort(numSort);
    const values = (k, allRows = fixed) =>
      uniq(allRows.map((r) => r[k]).filter((x) => x != null)).sort((a, b) =>
        String(a).localeCompare(String(b), 'zh-CN', { numeric: true })
      );
    function sampleLabel(s) {
      return s.sceneId ? fullName(findScene(s.sceneId)) : '自定义负载';
    }
    const intro = (heading, body, tone = 'tip') =>
      `<div class="intro ${tone}">${ico(tone === 'warn' ? 'warn' : tone === 'yes' ? 'check' : 'info', 17)}<div><b>${heading}</b>${body ? '　' + body : ''}</div></div>`;
    const kv = (pairs) =>
      '<dl class="kv">' +
      pairs.map(([l, r]) => '<dt>' + esc(l) + '</dt><dd>' + esc(r) + '</dd>').join('') +
      '</dl>';
    const riskColor = (r, L, k) =>
      !Number.isFinite(r[k])
        ? ''
        : k === 'out'
          ? r.out < L.out
            ? 'red'
            : ''
          : r[k] > L[k] + 1e-8
            ? 'red'
            : Math.abs(r[k] - L[k]) < 1e-8
              ? 'amber'
              : '';
    function iconCheck(key, label, checked) {
      return `<label class="check"><input type="checkbox" id="${key}" ${checked ? 'checked' : ''}>${label}</label>`;
    }

    function orderText(s) {
      return (
        (kneeOn(s) ? kneeMode(s) + ' → ' : '') +
        rankOrder(s)
          .map((k) => rankTitle[k] + (k === 'cards' ? '少' : '高'))
          .join(' → ')
      );
    }
    function resultLabel(c, reason, kind) {
      const cross = c.crossChoice,
        small = c.alt
          ? (cross ? '跨组' : '') + (c.reps.length - 1) + ' 备选'
          : c.list.length > 1
            ? '同一配置'
            : c.restricted
              ? '已限定'
              : c.multi
                ? '需复测'
                : '';
      return (
        '<span class="opener">' +
        tag(c.list.length + '/' + c.exact.length + (kBlocked(c) ? ' 入选' : ' 通过'), kind) +
        (small ? '<small>' + small + '</small>' : '') +
        (c.scans?.size && c.pick
          ? '<small class="kPill">' + esc(kShort(c.scans.get(c.pick), c.pick)) + '</small>'
          : '') +
        '</span>'
      );
    }
    function boardLimits(p, tier, duty) {
      if (summaryOnly) return '<span class="bothcap">' + esc(duty) + '</span>' +
        (personal ? btn('settings',ico('tune',14)+'设置','bLimits'+(personalTrial(p)?' kActive':''),'',
          'title="选型设置，仅在当前标签页试算"') : '');
      const ctl = (k, name, u) =>
        '<label>' +
        name + ' ' + statText(p, tier, k) +
        ' ≤ <input type="number" class="quickGate" step="any" min="0" aria-label="' +
        name +
        ' ' + statText(p,tier,k) + ' 全表门限" data-gate="' +
        tier +
        k +
        '" value="' +
        p[tier + k] +
        '"> ' +
        u +
        '</label>';
      return (
        (tier === 'both'
          ? '<span class="bothcap">' + duty + '</span>'
          : '<div class="quickGates" title="修改后按回车或离开输入框，对全表生效">' +
            ctl('F', 'TTFT', 's') +
            ctl('P', 'TPOT', 'ms') +
            '</div>') +
        btn(
          'settings',
          ico('tune', 14) + (p.min ? '输出 ≥ ' + number(p.min) : '设置'),
          'bLimits' + (kneeOn(p) ? ' kActive' : ''),
          '',
          'title="' + esc(kneeOn(p) ? kneeMode(p) + ' · ' + kRule(p) : '全表设置') + '"'
        )
      );
    }
    function countText(c) {
      return (
        c.exact.length +
        ' 条实测 · ' +
        c.groups.length +
        ' 组 · ' +
        (c.list.length + (c.rejected?.length || 0)) +
        ' 条通过 · ' +
        c.reps.length +
        (kBlocked(c) ? ' 套可选配置' : ' 套达标配置')
      );
    }
    function gradeName(c) {
      return !c.exact.length
        ? c.restricted
          ? '已限定'
          : '暂无匹配'
        : c.crossChoice
          ? '跨组备选'
          : c.multi
            ? '跨组筛选'
            : c.restricted
              ? '限定采样'
              : '同组筛选';
    }
    const sampleCaption = sampleText;
    function cardMetrics(r, s, c) {
      return (
        '<div class="decnums">' +
        [
          ['输出吞吐', 'Token/s', fixedN(r.out)],
          [metricLabel('f',s), 's', number(seconds(r.f), 4)],
          [metricLabel('t',s), 'ms', number(r.t, 4)],
        ]
          .map(
            ([title, unit, val], j) =>
              '<div' +
              (j === 0 && s.goal === 'bulk' ? ' class="emph"' : '') +
              '><small>' +
              title +
              ' <span>' +
              unit +
              '</span></small><b>' +
              val +
              '</b></div>'
          )
          .join('') +
        '</div>'
      );
    }
    function pairCard(s, c, r, i, where) {
      if (!r) {
        let prev = c.exact.filter((x) => !c.list.includes(x)),
          why = !c.exact.length
            ? c.rawExact.length
              ? '已限定的采样条件没有实测。'
              : diagnosis(s, c)
            : c.pending.length
              ? '请核对记录证据。'
              : prev.length
                ? '其余记录未通过全部门限。'
                : '本组没有其他配置。';
        if (c.list.length > 1 && c.reps.length === 1)
          why = '有 ' + c.list.length + ' 条通过记录，均为同一套配置。';
        if (!c.pick && prev.length) why = uniq(prev.map((x) => summaryName(c, x))).join(' · ');
        if (kBlocked(c)) why = c.rejected.length + ' 条通过当前门限，受拐点规则限制。';
        return (
          '<div class="decCard vacant"><b>' +
          (c.pick ? '暂无其他达标配置' : '暂无首选') +
          '</b><span>' +
          esc(why) +
          '</span></div>'
        );
      }
      const sub = groupName(c, r) + ' · ' + sampleCaption(r);
      const atom =
        '<div class="decLine"><span class="roleflag">' +
        (i ? '备选 1' : '首选') +
        '</span><strong>' +
        esc(r.model) +
        '</strong>' +
        '<span class="decHW">' +
        r.cards +
        ' 卡 · ' +
        topo(r) +
        '</span></div>' +
        '<div class="decMeta"><span>' +
        esc(r.path + ' ' + r.ver + ' · ' + compactDev(r)) +
        (s.goal === 'fast'
          ? ' · 余量 ' + number(pctMargin(r, c.L), 2) + '%'
          : s.ranking === 'eff'
            ? ' · 单卡 ' + number(r.per)
            : '') +
        '</span><span>' +
        esc(sub) +
        '</span></div>' +
        cardMetrics(r, s, c);
      const action = where === 'detail' ? 'selectRow' : '';
      const tagname = action ? 'button' : 'div';
      const attr = action
        ? 'type="button" aria-pressed="' +
          (r === c.focus) +
          '" data-act="' +
          action +
          '" data-id="' +
          r.row +
          '" data-goal="' +
          s.goal +
          '"'
        : '';
      return (
        '<' +
        tagname +
        ' ' +
        attr +
        ' data-record="' +
        r.row +
        '" class="decCard ' +
        (i ? 'second' : 'leader') +
        (where === 'detail' && r === c.focus ? ' viewing' : '') +
        '" title="' +
        esc(rankReason(s, c, r) + ' · 第 ' + r.row + ' 行') +
        '">' +
        atom +
        '</' +
        tagname +
        '>'
      );
    }
    function decisionPanel(s, c, where) {
      const a = c.pick,
        b = c.alt;
      const spread =
        a && b
          ? [a.n !== b.n ? 'N/C' : '', a.g !== b.g ? 'G' : '', a.rate !== b.rate ? 'R' : ''].filter(Boolean)
          : [];
      const details = spread.length ? spread.join('、') + ' 不同' : '';
      const msg = rankExplanation(s, c);
      const flagged = c.reps
        .map((r, i) => {
          const xs = conflicting(c, r);
          if (!xs.length) return '';
          return (
            (i ? '备选 ' + i : '首选') +
            '在 ' +
            groupName(c, xs[0]) +
            summaryName(c, xs[0]) +
            (xs.length > 1 ? '等 ' + xs.length + ' 条' : '')
          );
        })
        .filter(Boolean);
      return (
        '<div class="decision ' +
        where +
        '">' +
        (c.pick
          ? '<div class="deckPair">' + pairCard(s, c, a, 0, where) + pairCard(s, c, b, 1, where) + '</div>'
          : '') +
        '<div class="whyline">' +
        ico('info', 14) +
        '<span><b>' +
        (a
          ? s.ranking === 'cards'
            ? '少用卡优先'
            : s.ranking === 'eff'
              ? '单卡效率优先'
              : s.goal === 'fast'
                ? '时延余量优先'
                : '输出吞吐优先'
          : '未推荐') +
        '</b>　' +
        esc(msg) +
        (details ? ' <span class="sampleDiff">' + esc(details) + '</span>' : '') +
        (flagged.length ? ' <span class="sampleDiff">' + flagged.join('，') + '</span>' : '') +
        '</span></div>' +
        kNotice(s, c, a, where) +
        '</div>'
      );
    }
    function activeDemandRow() {
      return (
        rendered.find((x) => x.d.id === book.last && x.goal === (book.lastGoal || 'bulk')) ||
        rendered.find((x) => x.d.id === book.last) ||
        rendered.find((x) => x.c.crossChoice) ||
        rendered[0]
      );
    }

    function sampleControls(s, c, where) {
      const pre = where === 'add' ? 'edit' : 'desk';
      const ctl = (k, label, pairs, v) =>
        '<label>' + label + select(pre + k, label, pairs, v, 'compact') + '</label>';
      const optionsFor = (k, v) => [
        ['*', '不限'],
        ...uniq(
          c.groupsAll
            .map((a) => a[k])
            .filter(Number.isFinite)
            .concat(v === '*' ? [] : [Number(v)])
        )
          .sort(numSort)
          .map((n) => [String(n), String(n)]),
      ];
      const opts = [['', '全部匹配组'], ...c.allowed.map((a) => [a.id, a.label + '组 · ' + serieLabel(a, true)])];
      if (s.series && !opts.some((x) => x[0] === s.series)) opts.push([s.series, '已选组无匹配']);
      return (
        '<div class="sampleInputs"><div class="matchLocks">' +
        ctl('G', '前缀数量 G', optionsFor('g', s.requireG), s.requireG) +
        ctl('R', '请求速率 R', optionsFor('rate', s.requireR), s.requireR) +
        ctl('Series', '采样范围', opts, s.series) +
        (hasLocks(s) ? link(where === 'add' ? 'editAll' : 'deskAll', '清除限定') : '') +
        '</div>' +
        '<span class="scopeTxt">' +
        (hasLocks(s) ? '已限定 · ' + c.exact.length + ' / ' + c.rawExact.length + ' 条纳入' : '全部组参与') +
        (where === 'add' ? '' : btn('sampling', ico('info', 14), 'bare', '', 'aria-label="查看分组规则"')) +
        '</span></div>'
      );
    }
    function setConstraint(obj, key, value) {
      if (key === 'Series') obj.series = value;
      else {
        obj['require' + key] = value;
        obj.series = '';
      }
      obj.selected = null;
    }
    function groupStrip(c, where) {
      if (!c.groups.length) return '';
      return (
        '<div class="grpStrip">' +
        c.groups
          .map(
            (a) =>
              '<div class="groupStripItem"><b>' +
              a.label +
              '组</b>　' +
              serieLabel(a, true) +
              '　' +
              (a.passed.length
                ? '<span class="passText">' +
                  a.passed.length +
                  '/' +
                  a.points.length +
                  ' ' +
                  (kBlocked(c) ? '可选' : '通过') +
                  '</span>'
                : '<span>0/' + a.points.length + ' ' + (kBlocked(c) ? '可选' : '通过') + '</span>') +
              '</div>'
          )
          .join('') +
        '</div>'
      );
    }
    function judgment(r, c) {
      if (c.why.has(r)) return c.why.get(r);
      if (c.rejected?.includes(r)) return '当前门限通过，' + c.excluded.get(r);
      if (c.list.includes(r)) return '通过';
      const delta = [
        r.f > c.L.f + 1e-8 ? '首字超 ' + number((r.f - c.L.f) / 1000, 4) + ' s' : '',
        r.t > c.L.t + 1e-8 ? '逐字超 ' + number(r.t - c.L.t, 4) + ' ms' : '',
        r.out < c.L.out - 1e-8 ? '吞吐少 ' + number(c.L.out - r.out, 4) : '',
      ].filter(Boolean);
      return delta.join('，') || summaryName(c, r);
    }
    function detailChoices(s, c, where) {
      const add = where === 'add',
        points = !add && s.onlyPass ? c.exact.filter((r) => c.list.includes(r)) : c.exact;
      if (!points.length)
        return add ? '' : '<div class="nothing">没有通过的配置。' + link('showAll', '查看未通过记录') + '</div>';
      const L = c.L;
      return (
        '<div class="scroll pickgrid"><table class="grid newRank" aria-label="候选配置和排序依据"><thead><tr><th>选型结论</th><th>配置 / 版本 / 部署</th><th>采样组<small>请求数 · R · G</small></th>' +
        th('输出吞吐', 'Token/s') +
        th(metricLabel('f',s), 's') +
        th(metricLabel('t',s), 'ms') +
        th('单卡输出', 'Token/s/卡') +
        '<th>组内判断 / 排序理由</th>' +
        (add ? '' : '<th>操作</th>') +
        '</tr></thead><tbody>' +
        points
          .map((r) => {
            const a = groupOf(c, r),
              pos = a.passed.indexOf(r),
              pass = pos >= 0,
              ref = c.reps.indexOf(r);
            const title = pass
              ? summaryName(c, r)
              : c.rejected?.includes(r)
                ? '拐点限制'
                : c.why.has(r)
                  ? '待核对'
                  : '未通过';
            const mark = tag(title, !pass ? 'muted' : ref < 0 ? 'muted' : ref ? 'blue' : 'yes');
            const m = add ? '<b>' + esc(r.model) + '</b>' : btn('selectRow', esc(r.model), 'rowTitle', r.row);
            const groupStat = pass ? '组内第 ' + (pos + 1) + ' · 余量 ' + number(pctMargin(r, L), 3) + '%' : '';
            const note = pass ? rankReason(s, c, r) : judgment(r, c);
            return (
              '<tr data-rowid="' +
              r.row +
              '" ' +
              (add ? '' : 'data-choose="' + r.row + '"') +
              ' class="' +
              (add ? '' : 'choose ') +
              (c.focus === r && !add ? 'activeRow' : '') +
              '"><td>' +
              mark +
              '<small>记录 ' +
              r.row +
              '</small></td><td class="model">' +
              m +
              '<small>' +
              esc(r.path + ' ' + r.ver + ' · ' + r.cards + ' 卡 ' + topo(r)) +
              '</small></td><td><b>' +
              a.label +
              '组 · N/C ' +
              ncValue(r) +
              '</b><small>' +
              r.n +
              ' · ' +
              r.rate +
              ' · ' +
              r.g +
              '</small></td>' +
              ['out', 'f', 't', 'per'].map((k) => dMetric(r, k, L)).join('') +
              '<td class="rankComment">' +
              esc(note) +
              (kneeOn(s) && !c.rejected.includes(r) && !c.why.has(r)
                ? '<small class="kPill">' + esc(kFlag(c, r)) + '</small>'
                : '') +
              '<small>' +
              groupStat +
              '</small></td>' +
              (add
                ? ''
                : '<td><div class="rowlinks">' +
                  detailBtn(r, s.goal, '依据') +
                  link('toSupply', '查承载', r.row) +
                  '</div></td>') +
              '</tr>'
            );
          })
          .join('') +
        '</tbody></table></div>'
      );
    }
    function demandView(s, c) {
      const none = !c.exact.length;
      const head = title(
        '方案对照',
        tag(gradeName(c), c.multi ? 'sand' : 'teal') + '<span class="mutedTxt">' + countText(c) + '</span>',
        (none ? '' : iconCheck('onlyPass', kneeOn(s) ? '只看可选' : '只看通过', s.onlyPass)) +
          (c.rawExact.length ? link('browse', '同负载全部样本', 'same') : '') +
          (c.exact.length >= 2 ? btn('compare', ico('compare') + '对比明细', 'plain') : '')
      );
      const reason =
        '<div class="rankGuide"><span><b>' +
        intentName(s.goal) +
        '排序</b>　' +
        orderText(s) +
        '</span>' +
        link('help', '查看推荐规则') +
        '</div>';
      return (
        '<section class="panel mainResult ranking" id="checkDemand">' +
        head +
        sampleControls(s, c, 'desk') +
        (none
          ? emptyView(s, c)
          : decisionPanel(s, c, 'detail') +
            groupStrip(c, 'detail') +
            reason +
            detailChoices(s, c, 'detail') +
            '<div class="under"><span>点击记录查看该组实测依据。每套配置只占一个名次，未通过记录保留原值。</span>' +
            link('plan', '补测建议 ' + ico('arrow', 12)) +
            '</div>') +
        '</section>' +
        (none ? '' : kEvidence(s, c) + evidence(s, c))
      );
    }
    function changeChoices(el) {
      if (el.id === 'boardRank') {
        book.policy.ranking = el.value;
        drawBoard(true);
        return true;
      }
      if (el.dataset.gate) {
        const k = el.dataset.gate,
          n = el.valueAsNumber;
        if (!Number.isFinite(n) || n <= 0 || n > 1e7) {
          el.value = book.policy[k];
          notify('门限需大于 0，已恢复原值。');
          return true;
        }
        book.policy[k] = n;
        persist();
        drawRows(true);
        if ($('work').hidden) syncContext();
        updateMessage();
        return true;
      }
      const hit = /^(desk|edit)(Series|G|R)$/.exec(el.id);
      if (!hit) return false;
      if (hit[1] === 'edit') {
        setConstraint(editSession, hit[2], el.value);
        renderPreview();
      } else {
        setConstraint(st(), hit[2], el.value);
        refresh(false);
      }
      return true;
    }
    function choiceActions(a, v) {
      if (a === 'deskAll') {
        releaseLocks(st());
        refresh(false);
        return true;
      }
      if (a === 'editAll') {
        releaseLocks(editSession);
        renderPreview();
        return true;
      }
      return false;
    }

    function workloadFields(s) {
      const length = (k) => {
        const list = (k === 'i' ? ticksIn : ticksOut).map((v) => [v, token(v)]);
        const name = k === 'i' ? '输入长度' : '输出长度';
        const custom = s[k + 'Free'] || !list.some((a) => a[0] === s[k]);
        return custom
          ? field(
              name,
              `<div class="cluster nowrap">${input(k, name, s[k], 'Token', 'min="1"')}${btn('lenMenu', ico('down', 14), 'iconbtn', k, 'title="改用预设档位" aria-label="改用预设档位"')}</div>`
            )
          : pick(k, name, list.concat([['free', '自定义 Token']]));
      };
      return (
        length('i') +
        length('o') +
        pick(
          'p',
          '公共前缀比例',
          uniq(values('p').concat([s.p]))
            .sort(numSort)
            .map((n) => [n, percent(n)])
        )
      );
    }
    function needFields(s) {
      const type = select(
        'needType',
        '需求口径',
        [
          ['c', '目标并发'],
          ['people', '在线人数'],
        ],
        s.byUsers ? 'people' : 'c',
        'miniSelect'
      );
      return field(
        type,
        s.byUsers
          ? input('people', '在线人数', s.people, '人', 'min="1"')
          : input('c', '目标请求并发', s.c, '请求', 'min="1"'),
        'need'
      );
    }

    function onlineGap(a) {
      if (!a) return '暂无建议并发，人数留空。';
      if (a.manual) return a.risk ? '手动档未通过门限，不估算人数。' : '当前档位的可比性待核，不估算人数。';
      if (a.invalid || a.problem || a.held) return a.info + '。';
      if (!a.scan && a.trendOnly && a.observation && a.usable?.length > 1)
        return '还没有建议并发。可启用拐点候选规则核对多档趋势。';
      if (
        (a.scan?.rows?.length === 1 || (!a.scan && a.trendOnly && a.usable?.length === 1)) &&
        a.observation &&
        a.info.includes('一档')
      )
        return '仅有一个并发档，缺少相邻档位，人数留空。';
      if (a.scan?.reason) return a.scan.reason + '。';
      if (a.scan?.first && a.observation && !a.suggested) return '拐点前没有达标档，人数留空。';
      if (!a.highest || !a.observation) return (a.info || '没有达标档位') + '，人数留空。';
      return '暂无建议并发，人数留空。';
    }
    function convertMsg(s, a = null) {
      if (validate(s)) return '请核对输入的数值。';
      if (s.mode === 'ask')
        return (
          '按 ' +
          number(s.people, 0) +
          ' 人 × ' +
          percent(s.share / 100) +
          ' 向上取整，需匹配 ' +
          req(s) +
          ' 个并发请求。假设每人同时只发一个请求。'
        );
      const ref = onlineRef(s, a);
      if (ref) return ref.formula + '。每人 1 个在途请求，向下取整。' + ref.scope + '。';
      return a ? onlineGap(a) : '按建议并发除以同时请求占比，向下取整。';
    }
    function onlineCell(s, a) {
      const ref = onlineRef(s, a);
      return ref ? `<span class="onlineValue" title="${esc(ref.detail)}">${esc(ref.label)}</span>` : '—';
    }
    function onlineLine(s, a) {
      if (!s.estimate) return '';
      const ref = onlineRef(s, a);
      const context = ref ? ref.formula + '，向下取整。' : onlineGap(a);
      return `<div class="estLine">${ico('users', 15)}<span><b>估算假设</b>　${esc(s.share)}% 的在线用户同时请求，每人 1 个在途请求。<span class="calcLine">${esc(context)}</span></span></div>`;
    }
    function onlineSetting(p) {
      return `<section class="kBlock onlineBox" aria-labelledby="onlineTitle">
  <div class="kHdr"><h3 id="onlineTitle">在线人数参考估算 <small>可选</small></h3><span id="onlineState"></span></div>
  <div class="kBox">
   <div class="onlineEdit">
    <label class="kCheck" for="zestimate"><input type="checkbox" id="zestimate" ${p.estimate ? 'checked' : ''} aria-describedby="onlineHint">启用参考估算</label>
    <label class="eShare" for="zshare">同时请求占比 ${input('zshare', '同时请求占比', p.share, '%', 'min="0" max="100" aria-describedby="shareError onlineHint" ' + (p.estimate ? '' : 'disabled'))}</label>
   </div>
   <div id="shareError" role="alert" class="red"></div>
   <div id="onlineHint">假设每人同时只发起 1 个请求。参考在线人数 = 建议并发 ÷ 同时请求占比，向下取整。时延余量只用于选档。</div>
   <div id="onlineTry" aria-live="polite" hidden></div>
  </div>
 </section>`;
    }
    function boardPolicyDraft() {
      const p = { ...(settingDraft || book.policy) },
        rules = kInput();
      for (const k in p) {
        if (k in rules) continue;
        const el = $('z' + k);
        if (!el || el.disabled) continue;
        p[k] =
          el.type === 'checkbox'
            ? el.checked
            : typeof p[k] === 'number'
              ? el.type === 'number'
                ? el.valueAsNumber
                : Number(el.value)
              : typeof p[k] === 'boolean'
                ? el.value === 'true'
                : el.value;
      }
      return Object.assign(p, rules);
    }
    function shareIssue(v) {
      if (!(Number.isFinite(v) && v > 0 && v <= 100)) return '同时请求占比应大于 0 且不超过 100%。';
      if (fixed.some((r) => r.c > 0 && !Number.isSafeInteger(people({ share: v }, r.c))))
        return '占比太小，换算人数超过可表示范围，请调高占比。';
      return '';
    }
    function syncOnline() {
      const toggle = $('zestimate');
      if (!toggle || toggle.type !== 'checkbox') return;
      const on = toggle.checked,
        share = $('zshare'),
        trial = $('onlineTry');
      share.disabled = !on;
      $('onlineState').innerHTML = tag(on ? '已启用' : '未启用', on ? 'teal' : 'muted');
      const err = on ? shareIssue(share.valueAsNumber) : '';
      share.setAttribute('aria-invalid', String(!!err));
      $('shareError').textContent = err;
      trial.hidden = !on || !!err;
      if (trial.hidden) {
        trial.textContent = '';
        return;
      }
      const onRow = !summaryOnly && !$('work').hidden && mode === 'supply' && !!currentScene;
      const row = onRow ? { d: currentScene, goal: st().chartGoal } : activeSupplyRow();

      if (!row) {
        trial.textContent = '当前没有可预览的场景。仅对有建议并发的场景换算人数。';
        return;
      }
      const p = onRow ? { ...st(), share: share.valueAsNumber, estimate: true } : boardPolicyDraft();
      const s = onRow ? p : defaultFor(row.d, 'supply', row.goal, p);
      if (validate(s) || kneeValidate(p)) {
        trial.textContent = '请先核对性能目标和拐点规则。';
        return;
      }
      // Only the share changes in the row preview. Keep the draft choice and its gate verdict.
      const a = onRow ? ctx?.chosen : calculate(s).chosen,
        ref = onlineRef(s, a);
      const head = `<span>试算场景　${esc(row.d.name)} · ${intentName(row.goal)}</span>`;
      trial.innerHTML = ref
        ? `<div class="estTrial">${head}${tag(ref.scope, ref.trend ? 'sand' : 'teal')}</div>
  <b>${esc(ref.formula)}</b><div>${esc(ref.why ? ref.why + '。' : '')}估算值不代表已验证的承载人数。</div>`
        : `${head}<div>${esc(onlineGap(a))}</div>`;
    }

    function sampleBar(s, c) {
      if (!c.current) return '';
      const ser = c.current;
      const sl = select(
        'series',
        '请求采样条件',
        c.series.map((a) => [a.id, serieLabel(a) + '　' + a.levels + ' 个档位']),
        ser.id,
        'compact'
      );
      const g =
        c.gs.length === 1
          ? '<span>G ' + (c.gs[0] ?? '待核') + '</span>'
          : select(
              'g',
              '前缀数量 G',
              [['*', '全部 G · 仅供趋势参考']].concat(
                c.gs.filter(Number.isFinite).map((v) => [String(v), 'G = ' + v])
              ),
              c.g,
              'compact'
            );
      return `<div class="sample"><div class="cluster"><span>采样条件</span>${sl}${g}${btn('sampling', ico('info', 15), 'bare', '', 'aria-label="解释采样条件" title="N 请求数、C 并发、R 请求速率、G 前缀数量"')}</div>
 <div class="cluster"><span class="mutedTxt">${c.rows.length} 条实测 · ${uniq(c.rows.map((r) => r.c)).length} 个并发档位</span>${link('browse', '查看样本' + ico('arrow', 12), 'current')}</div></div>`;
    }

    function gateName(L) {
      return L.fLabel + ' ' + number(seconds(L.f), 5) + ' s / ' + L.tLabel + ' ' + number(L.t, 4) + ' ms';
    }
    function reverseText(a) {
      const k = a.problem.metric,
        { lo, hi } = a.problem,
        L = a.rawBreak ? a.L : a.safe;
      const metric = k === 'f' ? 'TTFT ' + a.L.fLabel : 'TPOT ' + a.L.tLabel,
        unit = k === 'f' ? ' s' : ' ms';
      return (
        lo.c +
        ' 并发的 ' +
        metric +
        ' 为 ' +
        formatMetric(lo, k) +
        unit +
        '，超过 ' +
        (k === 'f' ? number(seconds(L.f), 5) : number(L.t, 4)) +
        unit +
        '。' +
        hi.c +
        ' 并发为 ' +
        formatMetric(hi, k) +
        unit +
        '，该点通过。先复测这两档。'
      );
    }

    function pointJudgment(r, a, issues) {
      if (issues?.has(r)) return tag(issues.get(r), 'sand');
      const st = status(r, a);
      const risk = tailWarning(r,a);
      return tag(st.pass ? '通过' : st.reasons.join('、'), st.pass ? 'yes' : 'no') +
        (risk ? '<small class="tailRisk" title="'+esc(risk)+'">P90 超限</small>' : '');
    }
    function supplyTable(s, c) {
      return (
        '<div class="scroll"><table class="grid r5Cap r7supply"><thead><tr><th>性能目标</th><th>最高实测达标并发<small>预留前</small></th><th>预留后时延上限</th><th>预留后达标档</th>' +
        (kneeOn(s) ? '<th>首次拐点候选</th>' : '') +
        '<th>建议并发</th>' +
        (s.estimate ? '<th class="onlineCol">参考在线人数<small>按 ' + esc(s.share) + '% 估算</small></th>' : '') +
        '<th>依据</th><th>操作</th></tr></thead><tbody>' +
        c.pair
          .map(
            (a) =>
              '<tr class="choose ' +
              (a.goal === s.chartGoal ? 'activeRow' : '') +
              '" data-pair="' +
              a.goal +
              '"><td>' +
              btn(
                'chartGoal',
                intentName(a.goal),
                'rowTitle',
                a.goal,
                'aria-pressed="' + (a.goal === s.chartGoal) + '"'
              ) +
              '<small>' +
              gateName(a.L) +
              '</small></td><td><b>' +
              (a.highest?.c ?? '—') +
              '</b></td><td>' +
              gateName(a.safe) +
              '</td><td>' +
              (a.usable.length && a.eligiblePoints ? a.usable.map((r) => r.c).join('、') : '—') +
              '</td>' +
              (a.scan ? '<td>' + esc(spanText(a.scan)) + '</td>' : '') +
              '<td class="r7advice">' +
              manualAdvice(a) +
              '</td>' +
              (s.estimate ? '<td>' + onlineCell(s, a) + '</td>' : '') +
              '<td class="' +
              (a.manual ? (a.risk ? 'manualWarn' : '') : a.problem ? 'amber' : '') +
              '">' +
              esc(
                a.manual
                  ? a.info
                  : a.problem
                    ? '低档超限后又达标，请复测'
                    : a.scan?.reason && a.scan.rows.length === 1 && a.observation
                      ? '仅一档达标，缺相邻档'
                      : a.info
              ) +
              '</td><td>' +
              link('analyseMode', '核对档位', a.goal, 'aria-label="核对' + intentName(a.goal) + '档位"') +
              '</td></tr>'
          )
          .join('') +
        '</tbody></table></div>'
      );
    }
    // Column preferences contain stable ids and CSS pixels only. They never participate in selection.
    const columnDefs = [
      ['负载','g','前缀数量 G','',64], ['负载','batch','测试批次','',108],
      ['吞吐','out','输出吞吐','Token/s',90], ['吞吐','total','E2E 吞吐','Token/s',92],
      ['吞吐','perTotal','单卡 E2E 吞吐','Token/s/卡',112],
      ['时延','f','TTFT 首字 · 跟随判定','s'], ['时延','t','TPOT 逐字 · 跟随判定','ms'],
      ['吞吐','qps','QPS','req/s',74], ['时延','avgF','TTFT 平均','s',88],
      ['时延','p90F','TTFT P90','s',88], ['时延','avgP','TPOT 平均','ms',88], ['时延','p90P','TPOT P90','ms',88],
      ['时延','sec','E2E 时间','s'], ['吞吐','inputTps','输入吞吐','Token/s'],
      ['吞吐','perIn','单卡输入吞吐','Token/s/卡',132], ['吞吐','per','单卡输出吞吐','Token/s/卡',132],
      ['吞吐','reqIn','单请求平均输入吞吐','Token/s',164], ['吞吐','reqOut','单请求平均输出吞吐','Token/s',164],
      ['吞吐','prefill','Prefill 阶段吞吐','Token/s',146],
      ['负载','n','总请求数 N','个'], ['负载','nc','N/C','',78], ['负载','rate','请求速率','req/s'],
      ['负载','sysc','系统并发数','个'], ['负载','actualI','平均输入','Token'],
      ['负载','actualO','平均输出','Token'], ['负载','prefix','公共前缀比例','%',128],
      ['质量与缓存','success','请求成功率','%'], ['质量与缓存','joint','原测试联合达标率','%',156],
      ['质量与缓存','cache','实际缓存复用率','%',144],
      ['配置与分析','cards','总卡数','卡',82], ['配置与分析','pc','P 卡数','卡',82],
      ['配置与分析','dc','D 卡数','卡',82], ['配置与分析','runId','Run ID','',142],
      ['配置与分析','marginF','首字余量','%'], ['配置与分析','marginP','逐字余量','%'],
    ];
    const definitions = new Map(columnDefs.map(([group,id,label,unit,width=112]) => [id,{group,id,label,unit,width}]));
    const presets = {
      general: ['综合选型','g batch out f t qps total perTotal'],
      latency: ['时延分析','g batch avgF p90F avgP p90P qps out'],
      efficiency: ['算力效率','g batch inputTps out total perIn per perTotal'],
      quality: ['负载与质量','g batch n nc sysc rate qps success joint cache'],
    };
    // Keep the selected metric and its reference distinct, even after switching the gate.
    function canonicalKey(id,s) {
      if (id !== 'f' && id !== 't') return id;
      const suffix = id === 'f' ? 'F' : 'P';
      return (s[activeGoal(s)+suffix+'Stat'] === 'avg' ? 'avg' : 'p90') + suffix;
    }
    const prefKey = () => ['performanceLAB.scene.columns.v1', LAB_SHARED.mode || 'offline',
      location.pathname, window.LAB_TEAM?.login || window.LAB_TEAM?.id || 'local'].join('/');
    const columnStore = () => publicEntry ? sessionStorage : localStorage;
    const defaultColumns = () => ({ids:presets.general[1].split(' '),widths:{}});
    const validWidth = v => Number.isInteger(v) && v >= 64 && v <= 360;
    function readColumns() {
      if (summaryOnly) return defaultColumns();
      try {
        const raw = JSON.parse(columnStore().getItem(prefKey()));
        if (Array.isArray(raw?.ids)) {
          const ids = [...new Set(raw.ids.filter(k => definitions.has(k)))];
          const widths = Object.fromEntries(Object.entries(raw.widths || {}).filter(([k,w]) =>
            definitions.has(k) && validWidth(w)));
          if (ids.length) return {ids,widths};
        }
      } catch { /* Storage is optional for isolated/private sessions. */ }
      return defaultColumns();
    }
    let columns = readColumns(), draftColumns, dragColumn;
    function saveColumns(next) {
      columns = next;
      try { if (!summaryOnly) columnStore().setItem(prefKey(),JSON.stringify(columns)); }
      catch { notify('浏览器无法保存列设置，本页仍可使用。'); }
    }
    function columnList(s) {
      const result = [], seen = new Set();
      for (const id of columns.ids) {
        const key = canonicalKey(id,s);
        if (seen.has(key)) continue;
        seen.add(key);
        const ref = definitions.get(key), gate = key === canonicalKey('f',s) ? 'f' : key === canonicalKey('t',s) ? 't' : '';
        result.push({...ref, id, key, gate, width:columns.widths[id] || ref.width});
      }
      return result;
    }
    const columnName = col => col.label + (col.gate ? '（判定）' : '') + (col.unit ? ' · ' + col.unit : '');
    const batchText = r => importLabels.has(r.batchId) ? '待核 · ' + importLabels.get(r.batchId) : '—';
    function columnValue(r, key, L) {
      switch (key) {
        case 'nc': return ncValue(r);
        case 'batch': return batchText(r);
        case 'prefix': return Number.isFinite(r.p) ? Number((100*r.p).toFixed(8)) : null;
        case 'avgF': case 'p90F': return seconds(r[key]);
        case 'marginF': case 'marginP': {
          const k = key === 'marginF' ? 'f' : 't';
          return Number.isFinite(r[k]) && L[k] > 0 ? Number((100*(1-r[k]/L[k])).toFixed(6)) : null;
        }
        case 'pc': case 'dc': if (r.deploy === 'PD混部') return '不适用';
      }
      return r[key] ?? null;
    }
    function columnTip(r,col) {
      if (col.key === 'perTotal') return r.cardSource || '缺少可信的单卡值、总吞吐或冻结卡数';
      if (col.key === 'joint') return '沿用原测试的请求级联合达标率，不按选型门限推算。';
      if (col.key === 'cache') return '实测跨请求复用率，与公共前缀比例分开。';
      if (col.key === 'batch') return '导入序号仅区分来源，实际批次待核。';
      if (col.key.startsWith('margin')) return '按预留前门限计算，余量 = 1 − 实测值 ÷ 门限。';
      if (col.key === 'sec') return '整批压测用时，历史 E2E 定义以原报告为准。';
      return columnName(col) + ' · ' + r.runId;
    }
    function metricCell(r,col,c) {
      const val = columnValue(r,col.key,c.L);
      const text = val == null ? '—' : typeof val === 'string' ? val :
        number(val, ['avgF','p90F','qps'].includes(col.key) ? 4 : 3);
      const color = col.gate || col.key === 'out' ? riskColor(r,c.L,col.gate || 'out') : '';
      return '<td class="num '+(col.key==='batch'?'batchSource ':'')+color+'" title="'+esc(columnTip(r,col))+'">'+esc(text)+'</td>';
    }
    const columnHead = col => '<th scope="col" data-col="'+col.id+'" draggable="true" class="'+
      (col.id==='batch'?'batchSource ':'')+(col.gate?'gateColumn':'')+'" title="'+esc(columnName(col))+'">'+
      (col.id==='g'?'G':col.label)+'<small>'+(col.gate?'判定 · ':'')+col.unit+'</small><span class="columnGrip" role="separator" aria-orientation="vertical" aria-valuemin="64" aria-valuemax="360" aria-valuenow="'+col.width+'" tabindex="0" aria-label="调整'+col.label+'列宽"></span></th>';
    // Board and evidence columns share units and formatters, never their saved selections.
    // Opt in by ID. Adding a detail field does not automatically expose it on the public board.
    const boardAllowed = new Set(('inputTps out total qps perIn per perTotal f t avgF p90F avgP p90P sec ' +
      'n nc rate sysc actualI actualO prefix g cards pc dc success joint cache marginF marginP').split(' '));
    const boardViews = {
      general: ['综合选型','out f t qps total perTotal'],
      latency: ['时延优先','avgF p90F avgP p90P sec'],
      throughput: ['吞吐优先','inputTps out total qps'],
      efficiency: ['算力效率','cards perIn per perTotal'],
    };
    const boardDefault = () => boardViews.general[1].split(' ');
    const boardKey = ['performanceLAB.scene.board.v1',LAB_SHARED.mode || 'offline',location.pathname,
      access.scope || encodeURIComponent(window.LAB_TEAM?.id || 'local')].join('/');
    function readBoardColumns() {
      if (access.rememberColumns) {
        try { return sceneBoardColumns(JSON.parse(localStorage.getItem(boardKey)), boardAllowed, boardDefault()); }
        catch { /* A restricted browser can still use columns for this page. */ }
      }
      return sceneBoardColumns(null, boardAllowed, boardDefault());
    }
    let boardColumns = readBoardColumns(), editingBoard = false;
    let boardMetrics = [];
    const isCustomBoard = ids => !Object.values(boardViews).some(v=>v[1]===ids.join(' '));
    let customBoard = isCustomBoard(boardColumns.ids) ? boardColumns : null;
    if (!customBoard && access.rememberColumns) {
      try {
        const saved = sceneBoardColumns(JSON.parse(localStorage.getItem(boardKey+'/custom')),boardAllowed,boardDefault());
        if (isCustomBoard(saved.ids)) customBoard=saved;
      } catch { /* Use the current selection when there is no custom layout. */ }
    }
    function saveBoardColumns(next) {
      if (!isLive()) return;
      boardColumns = sceneBoardColumns(next, boardAllowed, boardDefault());
      if (isCustomBoard(boardColumns.ids))
        customBoard = {ids:[...boardColumns.ids],widths:{...boardColumns.widths}};
      if (!access.rememberColumns) return;
      try {
        localStorage.setItem(boardKey, JSON.stringify(boardColumns));
        if (customBoard) localStorage.setItem(boardKey+'/custom',JSON.stringify(customBoard));
      }
      catch { notify('浏览器无法保存列设置，本页仍可使用。'); }
    }
    const currentViews = () => editingBoard ? boardViews : presets;
    function boardMetricList() {
      const seen = new Set(), list = [];
      for (const id of boardColumns.ids) {
        const follows = id === 'f' || id === 't';
        const keyPart = id === 'f' ? 'F' : 'P';
        const label = follows ? columnStat(book.policy, bookGoals(), keyPart) : '';
        const key = !follows || label === '按行口径' ? id :
          (label === 'P90' ? 'p90' : 'avg') + keyPart;
        if (seen.has(key)) continue;
        seen.add(key);
        const def = definitions.get(id);
        list.push({...def, key, follows, stat:label, label:follows ? (id === 'f' ? 'TTFT' : 'TPOT') : def.label,
          width:boardColumns.widths[id] || (follows ? 92 : def.width)});
      }
      return list;
    }
    function boardMetricTitle(col) {
      return col.label + (col.follows ? ' ' + col.stat : '') + (col.unit ? '（'+col.unit+'）' : '');
    }
    function boardHeader(col) {
      const unit = [col.stat, col.unit].filter(Boolean).join(' · ');
      const label = esc(boardMetricTitle(col));
      return '<th scope="col" draggable="true" class="boardMetric" data-col="'+col.id+'" title="'+label+'">'+
        '<span>'+esc(col.label)+'</span><small>'+esc(unit)+'</small>'+
        '<span class="columnGrip" role="separator" aria-label="调整'+label+'列宽" tabindex="0" '+
        'aria-orientation="vertical" aria-valuemin="64" aria-valuemax="360" aria-valuenow="'+col.width+'"></span></th>';
    }
    function boardValue(row, col, L) {
      if (!row) return null;
      if (col.id === 'f') return seconds(row.f);
      if (col.id === 't') return row.t;
      return columnValue(row, col.id, L);
    }
    function boardCell(q, row, col, note = '') {
      const L = q.c.L, value = boardValue(row,col,L);
      const gate = col.follows || col.id === 'out' ? col.id :
        col.id === canonicalKey('f',q.s) ? 'f' : col.id === canonicalKey('t',q.s) ? 't' : '';
      const color = !row ? 'r8empty' : gate ? riskColor(row,L,gate) : '';
      const display = value == null ? '—' : typeof value === 'string' ? value :
        col.id === 'out' ? fixedN(value) : number(value, ['f','avgF','p90F','qps'].includes(col.id) ? 4 : 3);
      const marker = col.stat === '按行口径' ? '<small>'+statText(q.s,q.goal,col.id==='f'?'F':'P')+'</small>' : '';
      const label = boardMetricTitle(col);
      // No Run, batch, private field name or file path in a board tooltip.
      const title = col.id === 'perTotal' ? (value == null ? '缺少可信单卡数据或冻结卡数' :
        row.cardSource?.startsWith('派生计算') ? 'E2E 吞吐 ÷ 冻结总卡数' : '原始单卡值') :
        col.id === 'joint' ? '原测试口径，不按本次门限推算' :
        col.id === 'sec' ? '测试报告的 E2E 时间，不代表单请求时延' : label;
      return '<td class="meas '+color+'" data-metric="'+col.id+'" data-label="'+esc(label)+'" title="'+
        esc(title)+'">'+esc(display)+marker+note+'</td>';
    }

    function paintColumnChoices() {
      const {ids}=draftColumns;
      const query=$('findMetric').value.trim().toLowerCase();
      const groups=[...new Set(columnDefs.map(([group])=>group))];
      $('columnChoices').innerHTML=groups.map(group=>{
        const matches=[...definitions.values()].filter(c=>(!editingBoard || boardAllowed.has(c.id)) && c.group===group && (c.label+c.unit+c.id+group).toLowerCase().includes(query));
        return matches.length ? '<h3>'+group+'</h3><div class="columnGroup">'+matches.map(col=>
          '<label><input type="checkbox" data-column-toggle="'+col.id+'" '+(ids.includes(col.id)?'checked':'')+'>'+col.label+'</label>').join('')+'</div>' : '';
      }).join('') || '<p>没有匹配的指标。</p>';
      $('columnOrder').innerHTML=ids.map((id,i)=>'<div draggable="true" data-move-col="'+id+'"><span>⠿ '+definitions.get(id).label+'</span>'+
        btn('columnUp','↑','bare',id,'aria-label="上移'+definitions.get(id).label+'" '+(!i?'disabled':''))+
        btn('columnDown','↓','bare',id,'aria-label="下移'+definitions.get(id).label+'" '+(i===ids.length-1?'disabled':''))+'</div>').join('');
      $('columnCount').textContent='已选 '+ids.length+' 项';
      $('drawerfoot').querySelector('[data-act=saveCols]').disabled=!ids.length;
      for (const button of $('columnViews').querySelectorAll('button'))
        button.setAttribute('aria-pressed',String((currentViews()[button.dataset.id]?.[1] || '')===ids.join(' ') ||
          (button.dataset.id==='custom' && isCustomBoard(ids))));
    }
    function columnSettings(board = false) {
      if (summaryOnly && !board) return;
      editingBoard = board;
      const original = board ? boardColumns : columns;
      draftColumns={ids:[...original.ids],widths:{...original.widths}};
      openD(board ? '测试数据 · 列设置' : '实测依据 · 列设置',
        '<div id="columnViews" class="cluster">'+Object.entries(currentViews()).map(([k,[label]])=>btn('columnPreset',label,'plain',k)).join('')+
        (board ? btn('columnPreset','自定义','plain','custom') : '')+
        '</div><p>'+(board ? '两个页签共用列设置。只改变显示，不改变推荐。' : '并发、判定和操作固定显示。')+
        '拖动已选项调整顺序，拖动表头边缘调整宽度。跟随判定的列自动切换，重复指标只显示一次。</p>'+
        '<div class="columnLayout"><section><input type="search" id="findMetric" placeholder="搜索指标或单位" aria-label="搜索指标"><div id="columnChoices"></div></section>'+
        '<section><b id="columnCount"></b><div id="columnOrder"></div></section></div>',
        btn('resetCols','恢复默认','link')+btn('close','取消','plain')+btn('saveCols','应用列设置','primary'),true, board ? 'columns' : '');
      $('findMetric').addEventListener('input',paintColumnChoices);
      $('columnChoices').addEventListener('change',e=>{
        const id=e.target.dataset.columnToggle;
        if (!definitions.has(id) || (board && !boardAllowed.has(id))) return;
        if (e.target.checked) draftColumns.ids=[...new Set([...draftColumns.ids,id])];
        else draftColumns.ids=draftColumns.ids.filter(k=>k!==id);
        paintColumnChoices();
        $('columnChoices').querySelector('[data-column-toggle="'+id+'"]')?.focus({preventScroll:true});
      });
      paintColumnChoices();
    }
    function moveColumn(ids,id,to) {
      const from=ids.indexOf(id);
      if (from<0 || to<0 || to>=ids.length) return;
      ids.splice(to,0,...ids.splice(from,1));
    }
    function showColumns(board = false) {
      if (board) { drawRows(true, true); return; }
      const x=root.querySelector('#evidence .levels')?.scrollLeft || 0;
      st().chartTable=true;
      refresh(false);
      const el=root.querySelector('#evidence .levels');
      if (el) el.scrollLeft=x;
    }
    function bindColumnEvents() {
      const targetOf=e=>e.target.closest('[data-col],[data-move-col]');
      root.addEventListener('dragstart',e=>{
        const th=targetOf(e);
        if (!th) return;
        if (e.target.closest('.columnGrip')) {e.preventDefault();return;}
        dragColumn={id:th.dataset.col || th.dataset.moveCol,scope:th.closest('table,#columnOrder')};
        e.dataTransfer?.setData('text/plain',dragColumn.id);
      });
      root.addEventListener('dragover',e=>{ if (dragColumn && targetOf(e)) e.preventDefault(); });
      root.addEventListener('dragend',()=>dragColumn=null);
      root.addEventListener('drop',e=>{
        const th=targetOf(e);
        if (!dragColumn || !th) return;
        e.preventDefault();
        if (dragColumn.scope!==th.closest('table,#columnOrder')) return;
        const editing=!!th.dataset.moveCol, board=!!th.closest('table.big');
        const ids=editing?draftColumns.ids:board?boardColumns.ids:columns.ids;
        moveColumn(ids,dragColumn.id,ids.indexOf(th.dataset.moveCol || th.dataset.col));
        dragColumn=null;
        if (editing) paintColumnChoices();
        else if (board) { saveBoardColumns(boardColumns); showColumns(true); }
        else { saveColumns(columns);showColumns(); }
      });
      function resize(e) {
        if (!e.target.matches('.columnGrip')) return;
        const th=targetOf(e), id=th.dataset.col, table=th.closest('table');
        const board=table.matches('.big'), prefs=board ? boardColumns : columns;
        const initial=(board ? boardMetricList() : columnList(st())).find(c=>c.id===id)?.width;
        if (!initial) return;
        const width=parseFloat(table.style.width);
        const persistWidth=()=>board ? saveBoardColumns(prefs) : saveColumns(prefs);
        const apply=value=>{
          const w=Math.max(64,Math.min(360,Math.round(value)));
          prefs.widths[id]=w;
          table.querySelector('col[data-width-id="'+id+'"]').style.width=w+'px';
          if (board) sizeBoard(table);
          else table.style.width=(width+w-initial)+'px';
          e.target.setAttribute('aria-valuenow',w);
        };
        if (e.type==='keydown') {
          if (!['ArrowLeft','ArrowRight'].includes(e.key)) return;
          e.preventDefault();apply(initial+(e.key==='ArrowLeft'?-8:8));persistWidth();
          return;
        }
        e.preventDefault();th.draggable=false;
        const grip=e.target;
        grip.setPointerCapture(e.pointerId);
        grip.onpointermove=ev=>apply(initial+ev.clientX-e.clientX);
        grip.onlostpointercapture=()=>{th.draggable=true;grip.onpointermove=null;persistWidth();};
      }
      root.addEventListener('pointerdown',resize);
      root.addEventListener('keydown',resize);
    }
    function exportVisibleColumns() {
      if (!ctx || validate(st()) || summaryOnly) return;
      const s=st(), g=activeGoal(s), list=columnList(s), ask=mode==='ask';
      const rows=[['场景','性能目标','TTFT 口径','TTFT 门限 s','TPOT 口径','TPOT 门限 ms','最低输出 Token/s','时延余量 %',
        '并发',...list.map(columnName),ask?'本次判定':'预留前',...(ask?[]:['预留后']),'长尾提示']];
      const result=(r,L)=>ctx.check.issues.get(r) || status(r,L).reasons.join('、') || '通过';
      for (const r of ctx.trend) rows.push([currentScene?.name,intentName(g),statText(s,g,'F'),s[g+'F'],statText(s,g,'P'),
        s[g+'P'],s.min,ask?0:s.reserve,r.c,...list.map(col=>columnValue(r,col.key,ctx.L)),result(r,ctx.L),
        ...(ask?[]:[result(r,ctx.chosen.safe)]),tailWarning(r,ctx.L)]);
      downloadFile('实测依据_'+intentName(g)+'_'+limitFileTag(s)+'.csv',
        rows.map(line=>line.map(exportValue).join(',')).join('\r\n'),'text/csv');
    }
    function pressureTable(s, c) {
      const ask = s.mode === 'ask', goal = activeGoal(s), a = c.chosen, list = columnList(s);
      const width = (ask ? 254 : 334) + list.reduce((n,col)=>n+col.width,0);
      return (
        '<div class="scroll levels" tabindex="0" aria-label="实测档位表"><table class="grid r5Levels selectable'+(ask?'':' capacityLevels')+'" style="width:'+width+'px"><colgroup><col style="width:68px">'+
        list.map(col=>'<col data-width-id="'+col.id+'" style="width:'+col.width+'px">').join('')+
        '<col style="width:80px">'+(ask?'':'<col style="width:80px">')+'<col style="width:106px"></colgroup>'+
        '<thead><tr><th>并发</th>'+list.map(columnHead).join('')+
        '<th>' +
        (ask ? '本次判定' : '<span title="按当前设置的时延门限判定">预留前</span>') +
        '</th>' +
        (ask ? '' : '<th title="按扣除时延余量后的目标判定">预留后</th>') +
        '<th>操作</th></tr></thead><tbody>' +
        c.trend
          .map(
            (r) =>
              '<tr class="' +
              (!ask && a.manual && a.suggested === r
                ? 'activeRow manualPicked'
                : !ask && a.problem && [a.problem.lo, a.problem.hi].includes(r)
                  ? 'r5Focus'
                  : c.focus === r
                    ? 'activeRow'
                    : '') +
              '"><td>' +
              detailBtn(r, goal, r.c) +
              '</td>' + list.map(col=>metricCell(r,col,c)).join('') +
              '<td>' +
              pointJudgment(r, c.L, c.check?.issues) +
              '</td>' +
              (ask ? '' : '<td>' + pointJudgment(r, a.safe, c.check?.issues) + '</td>') +
              '<td>' +
              (ask ? detailBtn(r, goal, '详情') : manualButton(r, a, c)) +
              '</td></tr>'
          )
          .join('') +
        '</tbody></table></div>'
      );
    }

    function activeSupplyRow() {
      const rows = rendered.filter((r) => !r.ask);
      return (
        rows.find((r) => r.d.id === book.supplyFocus && r.goal === book.lastSupplyGoal) ||
        rows.find((r) => r.d.id === book.supplyFocus) ||
        rows.find((r) => r.c.chosen.suggested) ||
        rows.find((r) => r.c.chosen.highest) ||
        rows[0]
      );
    }
    function referenceSettings() {
      if (summaryOnly || $('work').hidden || mode !== 'supply') return;
      const s = st();
      openD(
        '估算设置',
        '<p class="refHint">用当前场景的负载和采样条件试算。应用后，所有场景按各自的建议并发换算人数。本行未保存的负载仍需点击「更新本行」。</p>' +
          onlineSetting(s),
        btn('close', '取消', 'plain') + btn('applyRef', '应用到全表', 'primary')
      );
      syncOnline();
      $('zestimate').focus({ preventScroll: true });
    }
    function applyReference() {
      if (summaryOnly || $('work').hidden || mode !== 'supply' || !$('zestimate')) return;
      const estimate = $('zestimate').checked,
        share = estimate ? $('zshare').valueAsNumber : st().share;
      if (estimate && shareIssue(share)) {
        syncOnline();
        $('zshare').focus();
        return;
      }
      Object.assign(book.policy, { estimate, share });
      Object.assign(st(), { estimate, share });
      closeD();
      drawBoard(true);
      refresh(false);
      $('checkCapacity')?.querySelector('[data-act=refSettings]')?.focus({ preventScroll: true });
      notify(estimate ? '已按 ' + share + '% 的同时请求占比更新全表估算。' : '已关闭全表人数估算。');
    }
    function demandTrial(s, active, on, variants) {
      const name = esc(currentScene.name) + ' · ' + intentName(s.goal);
      const load =
        token(s.i) +
        ' / ' +
        token(s.o) +
        ' · 前缀 ' +
        percent(s.p) +
        ' · ' +
        req(s) +
        ' 并发 · ' +
        conditionString(s);
      const target =
        metricLabel('f',s) + ' ≤ ' +
        s[s.goal + 'F'] +
        ' s · ' + metricLabel('t',s) + ' ≤ ' +
        s[s.goal + 'P'] +
        ' ms' +
        (s.min ? ' · 输出吞吐 ≥ ' + s.min + ' Token/s' : '');
      const rowConfig = (r) =>
        r
          ? '<b>' +
            esc(r.model) +
            '</b><small>' +
            esc(r.path + ' ' + r.ver + ' · ' + compactDev(r) + ' ' + r.cards + ' 卡 ' + topo(r)) +
            '</small><small>' +
            esc(sampleCaption(r)) +
            '</small>'
          : '—';
      const rows = variants
        .map(([key, label]) => {
          const trial = key === 'off' ? { ...s, gainOn: false, delayOn: false } : { ...on, kMode: key };
          const result = automaticResult(trial);
          return (
            '<tr' +
            (key === active ? ' class="activeRow"' : '') +
            '><td><b>' +
            label +
            '</b>' +
            (key === active ? ' ' + tag('当前', 'teal') : '') +
            '</td><td>' +
            rowConfig(result.pick) +
            '</td><td>' +
            rowConfig(result.alt) +
            '</td><td>' +
            esc(rankExplanation(trial, result)) +
            '</td></tr>'
          );
        })
        .join('');
      const context =
        title(name, tag('仅试算', 'teal')) +
        '<div class="scopeTxt">' +
        esc(load) +
        '</div><p>' +
        esc(target) +
        '<br>' +
        esc(kRule(on)) +
        '。仅切换拐点策略，沿用本行负载、资源限制和采样范围。</p>';
      const table =
        '<div class="scroll"><table class="grid trialPlans"><thead><tr><th>策略</th><th>首选</th><th>备选 1</th><th>排序依据</th></tr></thead><tbody>' +
        rows +
        '</tbody></table></div>';
      openD(
        '策略试算',
        '<section id="shotTrial">' +
          context +
          table +
          '<p>试算不会更新推荐结果。调整全表策略请返回主表，点击「设置」。</p></section>',
        btn('close', '返回场景详情', 'primary'),
        true
      );
    }
    function decisionTrial() {
      const s = st();
      if (summaryOnly || $('work').hidden || !ctx || !currentScene || !(s.mode === 'ask' ? ctx.exact : ctx.rows).length)
        return;
      const active = kneeOn(s) ? s.kMode : 'off';
      const on = kneeOn(s) ? s : { ...s, gainOn: true, delayOn: true };
      const variants = [
        ['off', '关闭'],
        ['prefer', '优先避开拐点'],
        ['strict', '严格限制在拐点前'],
      ];
      if (s.mode === 'ask') return demandTrial(s, active, on, variants);
      const lines = variants
        .map(([k, name]) => {
          const p = k === 'off' ? { ...s, gainOn: false, delayOn: false } : { ...on, kMode: k };
          const a = automaticResult(p).chosen;
          const why =
            a.invalid ||
            (a.problem && reverseText(a)) ||
            a.scan?.reason ||
            (!a.scan && a.trendOnly && a.observation ? '批次或 G 待核，未计算趋势建议' : a.info);
          return (
            '<tr class="' +
            (active === k ? 'activeRow' : '') +
            '"><td><b>' +
            name +
            '</b>' +
            (active === k ? ' ' + tag('当前', 'teal') : '') +
            '</td><td>' +
            esc(a.scan ? spanText(a.scan) : '—') +
            '</td><td class="r7advice">' +
            (a.suggested?.c ?? '—') +
            '</td>' +
            (s.estimate ? '<td>' + onlineCell(p, a) + '</td>' : '') +
            '<td>' +
            esc(why) +
            '</td></tr>'
          );
        })
        .join('');
      const who = esc(currentScene.name) + ' · ' + intentName(s.chartGoal);
      const details = esc(
        configName(configs[s.conf]) +
          ' · ' +
          token(s.i) +
          ' / ' +
          token(s.o) +
          ' · 公共前缀 ' +
          percent(s.p) +
          ' · N/C ' +
          ncValue(ctx.rows[0]) +
          ' · R ' +
          ctx.rows[0].rate +
          (ctx.mixed ? ' · G ' + ctx.gs.length + ' 种' : ' · G ' + ctx.rows[0].g)
      );
      const caption =
        '<div class="scopeTxt">' +
        details +
        '</div><p>' +
        esc(kneeOn(s) ? '按本行规则试算。' : '当前未启用规则。开启策略按以下阈值试算。') +
        ' ' +
        esc(kRule(on)) +
        '。预留后时延上限 ' +
        gateName(ctx.chosen.safe) +
        '。</p>';
      const col = s.estimate ? '<th>参考在线人数</th>' : '';
      const table =
        '<div class="scroll"><table class="grid r7supply"><thead><tr><th>策略</th><th>首次拐点候选</th><th>建议并发</th>' +
        col +
        '<th>说明</th></tr></thead><tbody>' +
        lines +
        '</tbody></table></div>';
      const terms = s.estimate
        ? '<p>假设 ' +
          esc(s.share) +
          '% 的在线用户同时请求，每人 1 个在途请求。参考在线人数按建议并发除以同时请求占比，向下取整。</p>'
        : '';
      openD(
        '策略试算',
        '<section id="shotTrial">' +
          title(who, tag(ctx.chosen.trendOnly ? '仅供趋势参考' : '实测参考', 'sand')) +
          caption +
          table +
          terms +
          '<p>本次试算只对照当前场景。调整全表策略请返回主表，点击「设置」。</p></section>',
        btn('close', '返回场景详情', 'primary'),
        true
      );
    }
    function capacityNotes(s, c) {
      if (c.chosen.manual) return manualNote(s, c.chosen);
      const a = c.chosen;
      const aux = link('checkTrial', '策略试算 ' + ico('arrow', 12));
      const knee = kEvidence(s, c);
      if (knee) return knee;
      const msg = a.differentImports
        ? gapText(a)
        : a.invalid || a.problem
          ? ''
          : !a.highest || !a.observation
            ? a.info + '。'
            : a.trendOnly
              ? c.rows.length === 1
                ? '仅有一个实测档，需补测相邻档位。'
                : '可在主表「设置」启用拐点候选规则，查看多档趋势建议。'
              : a.goal === 'fast'
                ? '选预留后达标的最高实测并发。'
                : '选预留后达标档中输出吞吐最高的一档。';
      return (
        '<div class="kEvidence r7audit"><div class="kEvidenceHead"><div><h3>' +
        intentName(s.chartGoal) +
        ' · 选档依据</h3></div><div class="r7rules"><span>拐点规则未启用</span>' +
        aux +
        '</div></div>' +
        (msg ? '<div class="r7explain">' + esc(msg) + '</div>' : '') +
        onlineLine(s, a) +
        '</div>'
      );
    }

    function caseTitle(c, s) {
      const quick = btn('refSettings', ico('users', 15) + (s.estimate ? '估算设置' : '在线人数参考估算'), 'link refLink');
      const right = quick + (c.rows.length ? btn('compare', ico('compare') + '对比明细', 'plain') : '');
      return title(
        '承载核对',
        '<span class="scopeId">' +
          esc(intentName(s.chartGoal) + ' · ' + token(s.i) + ' / ' + token(s.o) + ' · 前缀 ' + percent(s.p)) +
          '</span>',
        right
      );
    }
    const th = (t, u = '') => '<th>' + t + (u ? '<small>' + u + '</small>' : '') + '</th>';
    function dMetric(r, k, L) {
      const v =
        k === 'f'
          ? number(seconds(r.f), 4)
          : k === 't'
            ? number(r.t, 4)
            : k === 'qps'
              ? number(r.qps, 4)
              : fixedN(r[k], 2);
      return `<td class="num ${riskColor(r, L, k)}" title="${metrics[k][0]} ${formatMetric(r, k)} ${metrics[k][1]}">${v}</td>`;
    }

    function diagnosis(s, c) {
      if (s.mode === 'ask' && c.rawExact.length && !c.exact.length)
        return '当前采样限制下没有命中，未自动切换组。';
      if (!c.env.length) return '没有符合资源限制的配置。';
      if (
        s.mode === 'ask' &&
        !c.series.some((x) => x.count) &&
        fixed.some((r) => cmpLoad(s, r) && r.c === c.target)
      )
        return '存在同负载、同并发实测，超出当前配置范围。';
      if (!c.items.length) return '未找到 ' + loadName(s) + ' 的完整实测记录。';
      if (s.mode === 'ask' && !c.exact.length) return '当前采样条件下没有 ' + c.target + ' 并发的实测。';
      return '未找到满足条件的记录。';
    }
    function emptyView(s, c) {
      const ask = s.mode === 'ask';
      const nearest =
        ask && !hasLocks(s) && c.items.length
          ? uniq(c.items.map((r) => r.c))
              .sort((a, b) => Math.abs(a - c.target) - Math.abs(b - c.target) || a - b)
              .slice(0, 4)
          : [];
      const fallback = hasLocks(s)
        ? []
        : pack(c.env, (r) => [r.i, r.o, r.p].join('|'))
            .map((a) => ({ r: a[0], n: a.length, hit: a.some((x) => x.c === c.target) }))
            .sort(
              (a, b) =>
                Number(b.r.i === s.i) - Number(a.r.i === s.i) ||
                Number(b.r.o === s.o) - Number(a.r.o === s.o) ||
                Number(ask && b.hit) - Number(ask && a.hit) ||
                Math.abs(a.r.p - s.p) - Math.abs(b.r.p - s.p) ||
                b.n - a.n
            )
            .slice(0, 4);
      return `<div class="empty"><div class="emptyIcon">${ico('search', 26)}</div><h3>${esc(diagnosis(s, c))}</h3><p>保留当前需求，暂不推荐。相邻工况仅供参考，需手动选择后重新匹配。</p>
 <div class="emptyActions">${nearest.length ? nearest.map((n) => btn('useLevel', '改为 ' + n + ' 并发', 'plain', n)).join('') : fallback.map(({ r }) => btn('useLoad', token(r.i) + ' / ' + token(r.o) + ' · 前缀 ' + percent(r.p), 'plain', r.row)).join('')}
 ${btn('plan', ico('table') + '查看补测建议', 'primary')}</div></div>`;
    }
    function mainResults(s, c) {
      if (s.mode === 'ask') return demandView(s, c);
      const none = !c.rows.length;
      return `<section class="panel mainResult" id="checkCapacity">${caseTitle(c, s)}${sampleBar(s, c)}${none ? emptyView(s, c) : headline(c, s) + supplyTable(s, c) + capacityNotes(s, c)}
 ${!none ? `<div class="under"><span>${s.reserve ? '两项时延上限均收紧 ' + s.reserve + '%，最高实测达标并发按预留前的门限计算。' : '最高达标并发按当前门限计算，仅覆盖已测档位。'}</span>${link('plan', '补测建议 ' + ico('arrow', 12))}</div>` : ''}</section>
 ${!none ? evidence(s, c) : ''}`;
    }
    function refresh(redrawForm = true) {
      const s = st();
      if (redrawForm) {
        buildTabs();
        $('form').innerHTML = queryForm();
      }
      const err = validate(s);
      ctx = err ? null : calculate(s);
      if (ctx && s.mode === 'supply' && currentScene && book.method === 'supply') {
        const dirty = ctx.pair.filter((a) => manualDraft.has(manualKey(s, ctx, a.goal)));
        $('applyhint').textContent = dirty.length
          ? dirty
              .map(
                (a) =>
                  intentName(a.goal) +
                  (a.manual ? ' · 已指定 ' + a.suggested.c + ' 并发' : ' · 已恢复自动推荐')
              )
              .join('，') + '。点击「更新本行」保存。'
          : '当前工况下，低时延和高吞吐的并发选择分别保存。' + localMsg() + '。';
      }
      $('result').innerHTML = err ? intro('请核对输入', err, 'warn') : mainResults(s, ctx);
      if (!err)
        root.querySelectorAll('.mainResult .grid').forEach((table) => {
          const labels = Array.from(table.querySelectorAll('thead th')).map((el) =>
            Array.from(el.childNodes)
              .map((n) => n.textContent)
              .join(' ')
              .trim()
          );
          table.querySelectorAll('tbody tr').forEach((tr) => {
            let n = 0;
            for (const el of tr.cells) {
              el.dataset.col = el.colSpan > 1 ? '当前门限判定' : labels[n];
              n += el.colSpan;
            }
          });
        });
      $('tools').querySelector('[data-act="export"]').disabled = !!err || !ctx;
      if (ctx && s.mode === 'supply' && currentScene) {
        const levels = $('evidence')?.querySelector('.levels'),
          target = levels?.querySelector('tr.manualPicked, tr.activeRow');
        if (target) {
          const start =
            target.previousElementSibling?.previousElementSibling || target.previousElementSibling || target;
          levels.scrollTop = Math.max(
            0,
            start.getBoundingClientRect().top -
              levels.getBoundingClientRect().top -
              levels.querySelector('thead').getBoundingClientRect().height
          );
        }
      }
      $('tools').querySelector('[data-act="deskApply"]').disabled = !!err;
      if ($('convert')) $('convert').textContent = convertMsg(s, ctx?.chosen);
      $('foot').innerHTML =
        `<span>${ico('info', 14)} 按当前门限判断固定负载实测结果，未核验联合达标率和独立复测。结果用于选型初筛。</span>${link('source', '数据范围与来源')}`;
      $('live').textContent =
        err ||
        (s.mode === 'ask'
          ? countText(ctx)
          : ctx.pair
              .map(
                (a) =>
                  intentName(a.goal) +
                  ' · ' +
                  (a.suggested ? '建议并发 ' + a.suggested.c + (a.trendOnly ? '，仅供趋势参考' : '') : '暂无建议')
              )
              .join('，'));
    }

    function pointMetric(r, k) {
      return ['f','avgF','p90F'].includes(k) ? seconds(r[k]) : r[k];
    }
    function evalLimit(L, k) {
      return k === 'f' ? L.f / 1000 : k === 't' ? L.t : k === 'out' && L.out ? L.out : null;
    }
    function displayMetric(r, k) {
      return number(pointMetric(r, k), k === 't' ? 3 : k === 'qps' ? 4 : k === 'f' ? 4 : 2);
    }
    function guideLabel(k) {
      return k === 'out' ? '最低吞吐' : '时延门限';
    }
    function chart(s, c) {
      const rows = c.trend,
        k = s.metric,
        f = c.focus,
        L = c.L;
      if (
        !s.chartTable &&
        batchState(rows) !== 'verified' &&
        !c.mixed &&
        !c.trendMixed &&
        !c.chosen?.pending.length &&
        c.chosen?.batch !== 'split' &&
        !rows.some((x) => c.check.issues.has(x)) &&
        rows.length > 1
      )
        return observationPlot(s, c, rows);
      if (
        s.chartTable ||
        rows.length === 1 ||
        c.mixed ||
        c.trendMixed ||
        c.chosen?.blocked ||
        rows.some((x) => c.check.issues.has(x))
      )
        return pressureTable(s, c);
      if (rows.some(r=>!Number.isFinite(pointMetric(r,k)))) return observationPlot(s,c,rows);
      const vals = rows.map((r) => pointMetric(r, k)),
        thresh = evalLimit(L, k),
        nums = thresh == null ? vals : vals.concat(thresh),
        lo = Math.min(
          ...nums,
          ...(s.mode === 'supply' && s.reserve && ['f', 't'].includes(k) ? [evalLimit(c.chosen.safe, k)] : [])
        ),
        hi = Math.max(...nums);
      const span = Math.max(hi - lo, hi * 0.1, 0.0001),
        bottom = Math.max(0, lo - span * 0.24),
        top = hi + span * 0.28;
      const W = 730,
        H = 214,
        x0 = 64,
        x1 = W - 39,
        y0 = 21,
        y1 = 179;
      const x = (i) => x0 + ((x1 - x0) * i) / (rows.length - 1),
        y = (v) => y0 + ((top - v) / (top - bottom)) * (y1 - y0);

      const grid = [0, 1, 2, 3, 4]
        .map((i) => {
          const v = bottom + ((top - bottom) * i) / 4;
          return `<line x1="${x0 - 4}" x2="${x1 + 10}" y1="${y(v)}" y2="${y(v)}" stroke="#e6eef2"/><text x="${x0 - 11}" y="${y(v) + 4}" text-anchor="end">${number(v, top > 100 ? 0 : top > 10 ? 1 : top < 0.1 ? 4 : 2)}</text>`;
        })
        .join('');
      const base = vals.map((v, i) => (i ? 'L' : 'M') + x(i) + ' ' + y(v)).join(' ');
      const cur = rows.findIndex((r) => r === f),
        isPass = (r) => meet(r, L),
        focused = isPass(f) ? '#047989' : '#a65a20';
      const alt = s.mode === 'supply' && s.reserve ? evalLimit(c.chosen.safe, k) : null;
      return `<div class="graph"><svg viewBox="0 0 ${W} ${H}" width="100%" role="group" aria-label="按实测并发档位查看${metrics[k][0]}。选择点查看工况。">
 <defs><linearGradient id="wash" x1="0" y1="0" x2="0" y2="1"><stop offset="0%" stop-color="#1092a3" stop-opacity="0.18"/><stop offset="100%" stop-color="#1092a3" stop-opacity=".01"/></linearGradient></defs>
 ${grid}
 <path d="${base} L${x1} ${y1} H${x0} Z" fill="url(#wash)"/>
 ${thresh == null ? '' : `<path d="M${x0 - 4} ${y(thresh)} H${x1 + 10}" stroke="#c78332" stroke-dasharray="6 4" stroke-width="1.6"/>`}
 ${alt != null && thresh !== alt ? `<path d="M${x0 - 4} ${y(alt)} H${x1 + 10}" stroke="#7895b2" stroke-dasharray="3 3" stroke-width="1.4"/>` : ''}
 <path d="M${x(cur)} ${y0 - 3}V${y1 + 3}" stroke="${focused}" stroke-dasharray="2.5 3" opacity=".6"/>
 <path d="${base}" fill="none" stroke="#088697" stroke-linejoin="round" stroke-width="2.6"/>
 ${rows
   .map((r, i) => {
     const v = vals[i],
       is = r === f,
       xx = x(i),
       yy = y(v),
       col = isPass(r) ? '#008393' : '#cf7137',
       text = displayMetric(r, k),
       lab =
         r.c +
         ' 并发，' +
         metrics[k][0] +
         ' ' +
         text +
         ' ' +
         metrics[k][1] +
         '，' +
         (isPass(r) ? '通过初筛' : status(r, L).reasons.join('、'));
     return `<g class="point" role="button" aria-label="${esc(lab)}" tabindex="0" data-act="row" data-id="${r.row}" data-goal="${s.mode === 'ask' ? s.goal : s.chartGoal}" data-dot="${i}">
 <title>${esc(lab)}</title><rect x="${xx - 24}" y="${y0 - 10}" width="48" height="198" fill="transparent"/>
 ${is ? `<circle cx="${xx}" cy="${yy}" r="11" fill="${col}" opacity=".15"/>` : ''}
 <circle class="marker" cx="${xx}" cy="${yy}" r="${is ? 6 : 4.4}" stroke="${col}" stroke-width="2.4" fill="${is ? col : '#fff'}"/>
 ${is ? `<rect x="${xx - 34}" y="${yy - 37}" width="68" height="22" rx="5" fill="${focused}"/><text x="${xx}" y="${yy - 21}" text-anchor="middle" style="fill:white;font-weight:600">${text}</text>` : ''}
 <text x="${xx}" y="${y1 + 23}" text-anchor="middle" style="${is ? 'fill:' + focused + ';font-weight:700' : ''}">${r.c}</text></g>`;
   })
   .join('')}
 </svg></div>
 <div class="chartkey"><span><i class="pointkey"></i>通过</span><span><i class="pointkey badkey"></i>未通过</span>${thresh != null ? `<span><i class="limitkey"></i>${guideLabel(k)} ${number(thresh, 4)} ${metrics[k][1]}</span>` : ''}${alt != null && thresh !== alt ? `<span><i class="limitkey safe"></i>预留后 ${number(alt, 4)}</span>` : ''}<span class="end">并发档位 · 等距展示</span></div>`;
    }

    function evidenceText(s, c) {
      const f = c.focus,
        ask = s.mode === 'ask',
        L = c.L,
        goal = ask ? s.goal : s.chartGoal;
      const no = !ask && !c.chosen.suggested;
      if (!ask && c.chosen.manual) return manualSummary(c);
      if (c.mixed)
        return (
          '<div class="insight">' +
          title('同工况实测') +
          '<p>G 是前缀数量。上方筛选框可限定 G，选择「全部 G」查看所有档位。</p><p>' +
          (ask
            ? '点击并发值查看实测记录。'
            : '点击「设为建议并发」选定当前目标的档位，再点「' + sceneApplyLabel() + '」保存。') +
          '</p>' +
          link('sampling', '查看归组规则 ' + ico('arrow', 13)) +
          '</div>'
        );
      if (no)
        return (
          '<div class="insight">' +
          title(intentName(goal) + ' · ' + (c.chosen.problem ? '待复测' : '单点核对')) +
          '<p>' +
          esc(c.chosen.info) +
          '</p><p>' +
          esc(scopeNote(c.chosen)) +
          '</p>' +
          link('plan', '查看补测建议 ' + ico('arrow', 13)) +
          '</div>'
        );
      const ok = meet(f, L),
        idx = c.trend.indexOf(f),
        next = c.trend[idx + 1],
        prev = c.trend[idx - 1];
      const gap = (k, n, u) => {
        const delta = L[k] - f[k],
          ratio = f[k] / L[k],
          suf =
            delta < -1e-8
              ? '超出 ' + number(-delta / n, 4) + ' ' + u
              : Math.abs(delta) < 1e-8
                ? '触及门限'
                : '余量 ' + number(delta / n, 4) + ' ' + u;
        return `<div class="gauge"><div class="spread"><span>${metricLabel(k,s)}　<b>${rawTime(f, k)} ${u}</b></span><span class="${delta < 0 ? 'red' : Math.abs(delta) < 1e-8 ? 'amber' : 'tealText'}">${suf}</span></div><div class="track"><i class="${delta < 0 ? 'hit' : delta === 0 ? 'edge' : ''}" style="width:${Math.max(0.2, Math.min(100, ratio * 100))}%"></i></div></div>`;
      };
      let note = !ok
        ? status(f, L).reasons.join('、') + '。本条实测未通过当前条件。'
        : next && !meet(next, L)
          ? '相邻 ' + next.c + ' 并发档' + status(next, L).reasons.join('、') + '。'
          : next
            ? '相邻 ' + next.c + ' 并发档也通过预留前的门限。'
            : c.trend.length === 1
              ? '本组仅测一档，尚无相邻档位。'
              : '这是本组最高已测档，更高并发尚未验证。';
      if (ok && prev && Math.abs(pctMargin(f, L)) < 0.00001 && meet(prev, L))
        note += '若需时延余量，可复核 ' + prev.c + ' 并发档。';
      return `<div class="insight"><div class="spread"><h3>${f.c} 并发 · 门限核对</h3>${detailBtn(f, goal, '原始记录 ' + ico('arrow', 12))}</div>
 ${gap('f', 1000, 's')}${gap('t', 1, 'ms')}
 <div class="facts"><div><span>输出吞吐</span><strong>${number(f.out)}</strong><small>Token/s</small></div><div><span>单卡输出</span><strong>${number(f.per)}</strong><small>Token/s/卡</small></div><div><span>E2E 吞吐</span><strong>${number(f.total, 0)}</strong><small>Token/s</small></div></div>
 <p class="expl">${esc(note)}</p></div>`;
    }
    function evidence(s, c) {
      const f = c.focus;
      if (!f) return '';
      if (['avgF','avgP','p90F','p90P'].includes(s.metric)) {
        if (s.metric === canonicalKey('f',s)) s.metric = 'f';
        if (s.metric === canonicalKey('t',s)) s.metric = 't';
      }
      const ask = s.mode === 'ask',
        listOnly =
          c.mixed ||
          c.trendMixed ||
          c.trend.length === 1 ||
          !!c.chosen?.pending.length ||
          c.chosen?.batch === 'split' ||
          c.trend.some((x) => c.check.issues.has(x));
      const hdr = ask
        ? esc(configName(f) + ' · ' + groupName(c, f) + ' · ' + sampleText(f))
        : esc(oneLine(f)) + ' · ' + topo(f) + ' · ' + f.cards + ' 卡';
      return `<section id="evidence" class="panel evidence">${title(
        '实测依据',
        '<span class="mutedTxt">' + hdr + '</span>',
        btn('columns','列设置','plain') + btn('exportCols','导出当前列','plain') +
        (ask
          ? ''
          : seg(
              'chartGoal',
              [
                ['fast', '低时延'],
                ['bulk', '高吞吐'],
              ],
              s.chartGoal
            )) +
          (listOnly
            ? ''
            : seg(
                'plotView',
                [
                  ['line', ico('line', 15) + (batchState(c.trend) === 'verified' ? '曲线' : '实测点')],
                  ['table', ico('table', 14) + '档位表'],
                ],
                s.chartTable ? 'table' : 'line',
                'small'
              ))
      )}
 <div class="split${listOnly || s.chartTable ? ' evidenceTable' : ''}"><div class="plot">
 ${
   listOnly || s.chartTable
     ? ''
     : `<div class="spread graphTop"><span class="axisText">${metrics[s.metric].join(' · ')}</span>${seg(
         'metric',
         [
           ['t', metricLabel('t',s) + ' · 判定'],
           ['f', metricLabel('f',s) + ' · 判定'],
           ...['avgF','avgP','p90F','p90P'].filter(k => k.startsWith('avg') !==
             (s[activeGoal(s) + k.slice(-1) + 'Stat'] === 'avg')).map(k => [k,metrics[k][0]]),
           ['out', '输出吞吐'],
           ['qps', 'QPS'],
         ],
         s.metric,
         'slim'
       )}</div>`
 }
 ${chart(s, c)}<div class="readout" id="reading">${esc(readout(s, c))}</div></div>${evidenceText(s, c)}</div></section>`;
    }
    function readout(s, c) {
      return c.trendMixed
        ? '各档 G 随并发变化，仅供趋势参考。点击并发值核对原始记录。'
        : c.mixed
          ? '点击并发值查看实测记录。预留前按当前设置的时延门限判定，预留后按扣除余量的门限判定。'
          : '已测 ' +
            c.trend.length +
            ' 档 · ' +
            fileId(c.focus) +
            ' · ' +
            (c.trend.length > 1 && !s.chartTable
              ? '悬停查看数值，点击查看该档实测记录。'
              : '点击并发值查看原始记录。');
    }

    let priorFocus = null;
    const boardPanel = $('modal');
    function openD(name, body, foot = '', wide = false, scope = '') {
      if (summaryOnly) {
        if (scope !== 'columns' && !(scope === 'settings' && personal)) return;
        if (!boardPanel.isConnected) workspace.append(boardPanel);
      }
      boardPanel.dataset.scope = scope;
      if ($('modal').hidden) priorFocus = root.activeElement;
      $('drawerhead').innerHTML =
        '<h2 id="dtitle">' + esc(name) + '</h2>' + btn('close', ico('close', 20), 'bare', '', 'aria-label="关闭"');
      $('drawerbody').innerHTML = body;
      $('drawerfoot').innerHTML = foot || btn('close', '知道了', 'primary');
      $('drawer').className = 'drawer' + (wide ? ' wideD' : '');
      $('modal').hidden = false;
      workspace.classList.add('locked');
      $('drawerbody').scrollTop = 0;
      $('drawer').focus();
    }
    function closeD() {
      if (boardPanel.hidden) return;
      boardPanel.hidden = true;
      settingDraft=null;
      if (summaryOnly) boardPanel.remove();
      workspace.classList.remove('locked');
      if (priorFocus && root.contains(priorFocus) && priorFocus.focus) priorFocus.focus({ preventScroll: true });
      priorFocus = null;
    }
    function cardsEntry(act, k, l, sub, sign = '') {
      return btn(
        act,
        '<span><strong>' +
          esc(l) +
          '</strong><small>' +
          esc(sub) +
          '</small></span>' +
          (sign ? tag(sign, 'teal') : '') +
          ico('arrow'),
        'entry',
        k
      );
    }
    function source() {
      openD(
        '数据范围与来源',
        intro(
          '当前可见的活动基线',
          '仅已发布的固定负载、完整 PD 原始结果纳入匹配。排除理论值、摸高和未发布结果。'
        ) +
          kv([
            ['基线范围', fixed.length + ' 条记录 · ' + configs.length + ' 套配置'],
            ['待核记录（低时延 / 高吞吐）', view(book.policy,'fast').issues.size + ' / ' + view(book.policy,'bulk').issues.size + ' 条'],
            ['模型', values('model').join(' / ')],
            ['测试路径', values('path').join(' / ')],
            ['设备', values('dev').join(' / ')],
            ['核对依据', '点击场景详情中的依据，可追溯到对应 Run。记录序号仅在当前列表内有效。'],
            ['规则版本', RULE_ID],
          ]) +
          '<h3>按配置查询承载</h3>' +
          configs
            .map((r, i) =>
              cardsEntry(
                'useConfig',
                i,
                r.model,
                oneLine(r) + ' · ' + r.dev + ' · ' + r.cards + ' 卡 · ' + topo(r),
                fixed.filter((x) => ident(x) === i).length + ' 条'
              )
            )
            .join(''),
        btn('help', '推荐规则', 'plain') + btn('browse', '查看全部记录', 'primary')
      );
    }

    const sampleHelp = () =>
      '<h3>采样条件</h3><p>N 为总请求数，C 为实测最大并发。128 / 32 的 N/C 为 4，320 / 32 为 10。R 为请求速率参数，0 也是有效取值，不能拿 QPS 代替。G 是公共前缀数量，公共前缀比例只描述工作负载，不等同实际缓存命中率。</p><p>按需求选配置时，按 N/C、R、G 定位目标并发的实测记录。组编号按这三项数值升序显示，仅用于定位。指定 G、R 或组时严格执行。未指定时纳入所有组，逐条检查。查看并发趋势时固定配置、输入、输出、前缀比例、N/C、R。保留每档 G，不按 G 拆分曲线。不同 G 仅供趋势参考。同一并发有多条实测须先选定代表。</p>';
    function rules(sampleOnly = false) {
      openD(
        sampleOnly ? '采样条件' : '推荐规则',
        sampleOnly
          ? sampleHelp()
          : intro(
              '首选和备选均为优先验证方案。',
              '跨采样组只比较观察到的表现，不能单独归因于版本、路径或卡数。'
            ) +
              '<h3>按需求选配置</h3><p>点击三级场景名称或初筛结果进入「方案对照」，查看首选、备选和排序依据。点选任一候选可查看该组实测。启用拐点规则后，可在详情内对照各策略的结果。</p><p>输入、输出、设计前缀和目标并发必须精确匹配。先应用资源及采样限制，再分别初筛，任何一项超限均不入选。按当前设置的门限和未经四舍五入的实测值判定，等于门限算通过。时延上限和最低输出吞吐可在全表设置修改。</p>' +
              kv([
                [
                  '低时延',
                  '两项时延中较小的相对余量越高越好，再看总卡数少、输出吞吐高。余量 = 1 − max(所选首字时延 / 首字上限，所选逐字时延 / 逐字上限)。',
                ],
                ['高吞吐', '输出 Token/s 越高越好，相同则选卡数较少的。E2E 吞吐另列。'],
                ['自定义优先级', '少用卡或单卡输出优先时，在同一拐点风险等级内先比较该项，再按所选性能目标判断。'],
              ]) +
              '<h3>哪些是不同方案</h3><p>合并所有通过项后，按模型、版本、路径、设备、卡数、PD、量化、并行等配置区分方案。同一配置跨组通过多次，保留排序最靠前的一条作代表，其他行只作证据。同组同配置有多条独立结果时标记待核对。</p><p>第 1 套为首选，其后依次为备选。达标组数和请求数不加分。指标相同按原行号稳定展示。选择明细只改变下方实测依据。一个配置在其他组未通过时，需关注采样敏感性。</p>' +
              sampleHelp() +
              kRuleHelp() +
              '<h3>按资源查承载</h3><p>点击三级场景名称，在「承载核对」中查看低时延、高吞吐的实测结果和建议。点击对应行切换选档依据，点击「核对档位」查看各档实测。</p><p>先固定配置、负载、N/C 和请求速率。G 可选，变化时只计算实测达标档与趋势参考值。预留前后分别检查时延。低档未过而高档通过，暂停承载建议并提示复测。仅因最低输出不足的低档不触发时延复测。已核对同批次后，低时延取通过的最高实测并发，高吞吐取输出最高的通过点。</p><p>同一配置、负载、N/C 和请求速率下，不同导入批次的实测记录可以逐档判定，取预留前通过的最高实测并发。跨批次时不计算拐点、自动建议或在线人数。</p><h3>' + manualLabel + '并发</h3><p>在「实测依据」点击「设为建议并发」，当前场景和性能目标将采用该档实测。上方 G 筛选不随操作改变。超限档须再次确认，指定后仍保留当前超限提示。点击「恢复自动推荐」后重新按现有规则计算，没有自动推荐值时显示「—」。点击「更新本行」保存当前工况下低时延和高吞吐的选择，点击「取消」则放弃本次修改。</p>' +
              '<h3>使用边界</h3><p>两项时延分别达标，仍需核验请求级联合达标率。每名活跃用户仅一个在途请求时，人数乘同时请求占比向上取整为目标并发，反算向下取整。按资源查承载时，可在设置中启用「在线人数参考估算」，使用建议并发换算。仅供趋势参考的结果保留原提示，缺少建议并发时人数留空。场景描述只供检索。本机设置保存在当前浏览器，共享入口仅保存在当前标签页。CSV 仅供授权范围使用。</p>',
        btn('source', '数据来源', 'plain') + btn('close', '知道了', 'primary')
      );
    }
    function rowDetails(r, g, fromList) {
      if (!r || !fixed.includes(r) || !isLive()) return;
      const s = st(),
        goal = g || (mode === 'ask' ? s.goal : s.chartGoal),
        L = limits(s, goal);
      const evidenceView = view(s, goal);
      r = evidenceView.all[r.row - 1];
      let t = !ctx
        ? intro('仅查看原记录。', '当前门限输入无效。', 'warn')
        : evidenceView.issues.has(r)
          ? intro('证据待核', evidenceView.issues.get(r), 'warn')
          : intro(
              intentName(goal) + ' · ' + (meet(r, L) ? '该点通过当前指标门限' : status(r, L).reasons.join('、')),
              '仅核对该点指标，配置与负载匹配以场景建议表为准。',
              meet(r, L) ? 'yes' : 'warn'
            );
      t +=
        '<h3>' +
        esc(r.model) +
        ' · ' +
        (r.c ?? '—') +
        ' 并发</h3>' +
        kv([
          ['版本与路径', oneLine(r)],
          ['设备及卡数', r.dev + ' · ' + r.cards + ' 卡'],
          ['部署', r.deploy + ' · ' + topo(r) + (r.pc ? ' · P ' + r.pc + ' 卡 / D ' + r.dc + ' 卡' : '')],
          ['最长序列', number(r.context, 0) + ' Token'],
          ['并行配置原文', (r.parallel || '—') + (r.cards === 1 ? '（与单卡形态需复核）' : '')],
          ['负载', loadName(r)],
          ['实际平均长度', number(r.actualI, 4) + ' 输入 / ' + number(r.actualO, 4) + ' 输出'],
          ['采样条件', (r.n ?? '—') + ' 请求 · ' + sampleText(r)],
          ['测试用时', number(r.sec, 3) + ' s'],
        ]);
      t +=
        '<h3>实测表现</h3><div class="scroll"><table class="grid detail"><thead><tr><th>指标</th><th>实测值</th><th>当前门限</th></tr></thead><tbody>' +
        ['out', 'f', 't', 'qps', 'per', 'total']
          .map((k) => {
            const v = pointMetric(r, k),
              m = evalLimit(L, k),
              suffix = ' ' + metrics[k][1];
            return (
              '<tr><td>' +
              (['f','t'].includes(k) ? metricLabel(k,s,goal) : metrics[k][0]) +
              '</td><td class="num ' +
              (ctx ? riskColor(r, L, k) : '') +
              '">' +
              (r[k] == null ? '—' : number(v, 6) + suffix) +
              '</td><td class="num">' +
              (ctx && m != null ? (k === 'out' ? '≥ ' : '≤ ') + number(m, 5) + suffix : '—') +
              '</td></tr>'
            );
          })
          .join('') +
        '</tbody></table></div>';
      t += kv([
        ['TTFT / TPOT 均值', number(seconds(r.avgF), 5) + ' s / ' + number(r.avgP, 5) + ' ms'],
        ['单卡 E2E 吞吐', r.perTotal == null ? '—' : number(r.perTotal, 5)+' Token/s/卡 · '+r.cardSource],
        ['TTFT / TPOT P90', number(seconds(r.p90F), 5) + ' s / ' + number(r.p90P, 5) + ' ms'],
        ...(tailWarning(r,L) ? [['长尾提示',tailWarning(r,L)]] : []),
        ['当前时延余量', mode === 'supply' && s.reserve ? s.reserve + '% · 另用于建议档筛选' : '未额外预留'],
      ]);
      t +=
        '<h3>数据追溯</h3>' +
        kv([
          ['Run', r.runId],
          ['测试套', r.suiteId || '—'],
          ['发布标识', r.releaseId || '—'],
          ['用例', r.case + ' · ' + r.kind],
          ['来源', r.source + ' · ' + r.phase],
          ...(!publicEntry
            ? [
                ['回填文件', r.file || '—'],
                ['导入批次', r.batchId || '—'],
              ]
            : []),
          ['核验说明', '导入批次不能单独证明同批执行。实际测试批次未核验时，跨档比较仅供趋势参考。'],
        ]);
      openD(
        '实测记录 · ' + r.runId,
        t,
        (fromList ? btn('backBrowse', '返回列表', 'plain') : btn('close', '关闭', 'plain')) +
          (ctx && currentScene
            ? btn(
                mode === 'ask' ? 'toSupply' : 'toAsk',
                mode === 'ask' ? '按此配置查承载' : '按此并发选配置 ↗',
                mode === 'ask' ? 'primary' : 'plain',
                r.row,
                'data-goal="' + goal + '"'
              )
            : '') +
          (mode === 'supply' && currentScene && ctx?.rows.includes(r) && goal === st().chartGoal
            ? manualButton(r, ctx.chosen, ctx, true)
            : '')
      );
    }

    let browseState = {};
    function browse(id, back = false) {
      if (!back)
        browseState = {
          rows:
            id === 'same' && ctx
              ? ctx.items.filter((r) => r.c === ctx.target)
              : id === 'current' && ctx
                ? ctx.items
                : view(st(), activeGoal(st())).all,
          page: 0,
          kw: '',
          filtered: id === 'current' || id === 'same',
          same: id === 'same',
        };
      const b = browseState;
      openD(
        b.same ? '同一负载与目标并发的实测记录' : b.filtered ? '当前负载样本' : '固定负载实测记录',
        `<div class="searchBar">${ico('search')}<input type="text" aria-label="搜索基线" placeholder="搜索模型、卡数、版本、测试套、并发等，可用空格组合" id="finder" value="${esc(b.kw)}"></div><div id="matches"></div>`,
        btn('source', '数据范围与来源', 'plain') + btn('close', '关闭', 'primary'),
        true
      );
      searchResults();
    }
    function searchResults() {
      const b = browseState,
        ks = b.kw.toLowerCase().trim().split(/\s+/g);
      const filtered = b.rows.filter((r) =>
        ks.every((k) =>
          [
            r.model,
            oneLine(r),
            r.dev,
            r.cards + '卡',
            topo(r),
            r.file,
            r.runId,
            r.suiteId,
            r.kind,
            r.case,
            r.row + '行',
            loadName(r),
            r.c + '并发',
            'N/C' + ncValue(r),
            'G' + r.g,
          ]
            .join(' ')
            .toLowerCase()
            .includes(k)
        )
      );
      const data = filtered.slice(b.page * 10, b.page * 10 + 10);
      $('matches').innerHTML =
        `<div class="spread browseinfo"><span>${b.same ? '同负载、同并发' : b.filtered ? '同负载各采样组' : '全部基线'} · ${filtered.length} 条</span><div class="cluster">${btn('page', '上一页', 'plain', -1, b.page ? '' : 'disabled')}${b.page + 1} / ${Math.max(1, Math.ceil(filtered.length / 10))}${btn('page', '下一页', 'plain', 1, (b.page + 1) * 10 >= filtered.length ? 'disabled' : '')}</div></div>
 <div class="scroll"><table class="grid registry"><thead><tr><th>行号</th><th>模型与配置</th><th>输入 / 输出 · 前缀</th><th>并发</th><th>N/C · R · G</th><th>输出吞吐<small>Token/s</small></th><th>TTFT / TPOT<small>${statText(st(),activeGoal(st()),'F')} / ${statText(st(),activeGoal(st()),'P')} · s / ms</small></th><th>原记录</th></tr></thead><tbody>
 ${data.map((r) => `<tr><td>${r.row}</td><td><b>${esc(r.model)}</b><small>${esc(r.path + ' ' + r.ver + ' · ' + r.cards + ' 卡 ' + topo(r))}</small></td><td>${token(r.i)} / ${token(r.o)} · ${percent(r.p)}<small>${esc(fileId(r))}</small></td><td>${r.c ?? '—'}</td><td>${ncValue(r)} · ${r.rate ?? '—'} · ${r.g ?? '—'}</td><td>${fixedN(r.out)}</td><td>${['f','t'].map(k => Number.isFinite(r[k]) && r[k] >= 0 ? rawTime(r,k) : tag('缺 '+metricLabel(k),'sand')).join(' / ')}</td><td>${link('listed', '详情', r.row)}</td></tr>`).join('')}</tbody></table></div>${data.length ? '' : '<div class="nothing">未找到对应实测记录。</div>'}`;
    }
    function comparison() {
      const s = st(),
        c = ctx,
        ask = mode === 'ask';
      if (!c || !c.focus) {
        notify('当前没有可对比的记录。');
        return;
      }
      const arr = ask
        ? c.exact.map((r, i) => ({
            r,
            g: s.goal,
            L: c.L,
            n: summaryName(c, r) + ' · ' + groupName(c, r),
            state: esc(rankReason(s, c, r)),
            hi: r.c,
            limit: '目标并发',
          }))
        : c.pair.map((a) => ({
            r: a.suggested || a.observation,
            pick: a.pick,
            online: onlineRef(s, a),
            suggested: a.suggested,
            g: a.goal,
            L: a.L,
            n: intentName(a.goal),
            state: esc((a.manual ? manualLabel + ' · ' : '') + a.info),
            hi: a.highest ? a.highest.c : '—',
            limit: '最高实测达标并发',
            ref: a.ref,
            scan: a.scan,
          }));
      const line = (l, fn) =>
        '<tr><th>' + l + '</th>' + arr.map((a) => '<td>' + fn(a) + '</td>').join('') + '</tr>';
      const prop = (l, fn) => line(l, (a) => (a.r ? fn(a.r, a) : '—'));
      let h =
        '<div class="scroll"><table class="grid comparisons"><thead>' +
        line('对比项', (a) => '<b>' + a.n + '</b>') +
        '</thead><tbody>' +
        line('TTFT / TPOT 门限', (a) => gateName(a.L)) +
        line('筛选说明', (a) => a.state) +
        prop('模型', (r) => esc(r.model)) +
        prop('路径 / 版本 / 精度', (r) => esc(oneLine(r))) +
        prop('设备与部署', (r) => esc(hw(r))) +
        prop('P / D 卡数', (r) => (r.pc ? r.pc + ' / ' + r.dc : '混部')) +
        prop('建议并发', (r, a) => ((ask ? c.list.includes(r) : a.suggested) ? r.c : '—')) +
        prop('Run', (r) => esc(r.runId)) +
        line(arr[0].limit, (a) => a.hi) +
        (!ask && kneeOn(s) ? line('首次拐点候选区间', (a) => esc(spanText(a.scan))) : '') +
        (s.estimate && !ask
          ? line('参考在线人数', (a) =>
              a.online
                ? '<b class="onlineValue">' +
                  esc(a.online.label) +
                  '</b><small>' +
                  esc(a.online.scope) +
                  '</small>'
                : '—'
            ) + line('估算假设', (a) => (a.online ? esc(a.online.basis) : '—'))
          : '') +
        ['out', 'f', 't', 'per', 'total', 'qps']
          .map((k) =>
            prop(
              k === 'f' ? 'TTFT · s' : k === 't' ? 'TPOT · ms' : metrics[k].join(' · '),
              (r, a) => '<b class="' + riskColor(r, a.L, k) + '">' + number(pointMetric(r, k), 4) + '</b>'
            )
          )
          .join('') +
        prop('采样条件', (r) => sampleText(r)) +
        prop('请求数', (r) => r.n) +
        prop('实测来源', (r, a) => detailBtn(r, a.g, esc(fileId(r)))) +
        '</tbody></table></div>';
      const [a, b] = arr.map((v) => v.r);
      if (a && b && a.out && a !== b && (ask ? c.alt : arr.every((a) => a.pick))) {
        h += intro(
          (ask ? '备选 1 相对首选' : '高吞吐相对低时延') + '的实测变化',
          ['out', 'f', 't']
            .map((k) => {
              if (a[k+'Stat'] !== b[k+'Stat']) return (k==='f'?'TTFT':'TPOT') + ' 口径不同，跳过比较';
              if (!a[k]) return metrics[k][0] + ' 起点为零';
              let delta = (100 * (b[k] - a[k])) / a[k];
              return metrics[k][0] + ' ' + (delta > 0 ? '+' : '') + number(delta, 2) + '%';
            })
            .join('，') + '。'
        );
      }
      openD(
        (currentScene ? currentScene.name + ' · ' : '') + '对比明细',
        '<p>' +
          loadName(s) +
          ' · ' +
          esc(ask ? conditionString(s) : serieLabel(c.current, ask)) +
          (s.reserve ? ' · 预留 ' + s.reserve + '%' : '') +
          (s.min ? ' · 最低输出 ' + s.min + ' Token/s' : '') +
          '</p>' +
          h +
          '<p class="note">每列的指标取自一条实测。批次未核验时仅供趋势参考。不同采样条件只作选型参考，不能把差异归因于某个单项。</p>',
        btn('close', '返回', 'plain') + btn('export', '导出建议表', 'primary'),
        true
      );
    }
    function plan() {
      const s = st(),
        c = ctx,
        ask = mode === 'ask',
        goals = ask ? [s.goal] : ['fast', 'bulk'],
        r = c.focus;
      const match = ask ? c.exact.length : c.rows.length;
      const specific = ask
        ? [s.model, s.path, s.ver, s.pd, s.budget === '*' ? '*' : s.budget + ' 卡以内']
            .filter((v) => v !== '*')
            .join(' · ')
        : configName(configs[s.conf]);
      let tests = [];
      if (!match)
        tests.push(
          ask
            ? '按原需求新增 ' + c.target + ' 并发实测，保留原输入和输出长度。'
            : '该配置缺少对应负载。先对目标负载做低并发试测，再按业务峰值分档加压。'
        );
      else if (c.mixed)
        tests.push(
          c.chosen.invalid ||
            '现有档位的 G 随并发变化。使用相同 N/C、请求速率和采样方式补测，再用固定 G 的对照验证。'
        );
      else if (ask && c.multi && c.pick)
        tests.push(
          '按客户实际请求特征统一 N/C、R 和 G 后复测。首选当前为 ' +
            sampleText(c.pick) +
            (c.alt ? '，备选 1 为 ' + sampleText(c.alt) : '') +
            '。'
        );
      else if (ask && kBlocked(c) && !c.pick) tests.push('先确认拐点区间及对应档位，再评估目标并发。');
      else if (ask)
        tests.push(
          c.pick
            ? '优先复测 ' + configName(c.pick) + ' 的 ' + c.target + ' 并发档，确认时延波动。'
            : '在 ' + c.target + ' 并发复核未通过项。若仍超限，补测其他模型或部署组合。'
        );
      else
        for (const a of c.pair) {
          const h = a.highest,
            n = a.next;
          const msg = a.problem
            ? reverseText(a)
            : a.invalid
              ? a.invalid
              : a.blocked || a.irregular
                ? scopeNote(a)
                : !h
                  ? '复核当前未通过项，补测相邻档或其他配置。'
                  : a.held
                    ? '先核对拐点规则，保留门限通过点。'
                    : !a.pick
                      ? '预留前有通过档，预留后暂无通过档。建议补测更低并发。'
                      : n && n.c > h.c + 1
                        ? '在 ' +
                          h.c +
                          ' 与 ' +
                          n.c +
                          ' 并发之间补测，例如 ' +
                          Math.floor((h.c + n.c) / 2) +
                          ' 并发。'
                        : n
                          ? '复测 ' + h.c + ' 和 ' + n.c + ' 并发，确认分界。'
                          : '当前已测至 ' + h.c + ' 并发。资源允许时小步加压，验证更高档。';
          tests.push(intentName(a.goal) + '模式，' + msg);
        }
      if (kneeOn(s)) {
        const t = kScanFor(s, c, r, ask ? s.goal : s.chartGoal);
        if (t) {
          tests.unshift(kneeMode(s) + '。' + kRule(s) + '。' + kReason(t) + '。');
          if (kTest(t)) tests.splice(1, 0, kTest(t));
        }
      }
      tests.push(
        '固定版本、卡数、P/D、N/C 和请求速率，逐档记录 G。关键档独立复测至少 3 次，逐次保留原始请求明细。',
        '核对成功率、输出完整性、同一请求双时延联合达标率及稳态表现，确认业务可用性。'
      );
      let t =
        kv([
          ['场景', sampleLabel(s)],
          ['场景描述', findScene(s.sceneId).note],
          ['负载', loadName(s)],
          ['资源范围', specific || '当前可选模型与设备'],
          [
            '采样',
            ask
              ? conditionString(s)
              : c.current
                ? serieLabel(c.current, ask) + (ask || c.mixed ? '' : ' · G ' + (c.rows[0]?.g ?? '—'))
                : '待明确',
          ],
          ...goals.map((g) => [
            intentName(g),
            '' + metricLabel('f',s,g) + ' ≤ ' + s[g + 'F'] + ' s · ' + metricLabel('t',s,g) + ' ≤ ' + s[g + 'P'] + ' ms',
          ]),
          ['最低输出', s.min ? number(s.min) + ' Token/s' : '不限'],
        ]) +
        '<h3>建议验证步骤</h3><ol>' +
        tests.map((v) => '<li>' + esc(v) + '</li>').join('') +
        '</ol>';
      openD(
        '补测建议',
        intro('以下是拟验证的工况。', '保存建议不会创建测试套或启动压测。') + t,
        btn('close', '关闭', 'plain') + btn('savePlan', ico('download') + '保存建议', 'primary')
      );
    }
    function downloadFile(name, content, type, scope = 'detail') {
      if (!mayExport(scope)) return false;
      if (LAB_SHARED.named && !window.labTeamWork?.allowFile(scope==='book'?'scene.summary':'scene.detail')) return false;
      const anchor = document.createElement('a'),
        url = URL.createObjectURL(new Blob(['\ufeff', content], { type: type + ';charset=utf-8' }));
      anchor.href = url;
      anchor.download = name;
      document.body.appendChild(anchor);
      anchor.click();
      anchor.remove();
      setTimeout(() => URL.revokeObjectURL(url), 5000);
      return true;
    }
    function exportCsv() {
      const s = st(),
        c = ctx,
        ask = mode === 'ask';
      if (!c || validate(s)) return;
      const suffix = k => columnStat(s,ask ? [s.goal] : ['fast','bulk'],k);
      const records =
        ask && !c.exact.length
          ? [[null, s.goal, '暂无建议', null, null, diagnosis(s, c)]]
          : ask
            ? c.exact.map((r) => [
                r,
                s.goal,
                summaryName(c, r),
                c.reps.includes(r) ? r.c : null,
                null,
                rankReason(s, c, r),
              ])
            : c.pair.map((a) => [
                a.suggested || a.observation,
                a.goal,
                a.manual
                  ? manualLabel
                  : a.pick
                    ? '建议验证'
                    : a.suggested
                      ? '仅供趋势参考'
                      : a.observation
                        ? '实测参考'
                        : '暂不推荐',
                a.suggested?.c,
                a.highest && a.highest.c,
                a.info,
              ]);
      const cols = [
        '推荐方式',
        '场景',
        '场景描述',
        '性能模式',
        '选型意见',
        '设计输入 Token',
        '设计输出 Token',
        '公共前缀比例',
        'TTFT ' + suffix('F') + ' 门限 s',
        'TPOT ' + suffix('P') + ' 门限 ms',
        '时延余量',
        '最低输出 Token/s',
        '目标并发',
        '建议并发',
        '最高实测达标并发',
        '在线人数口径',
        '同时请求占比',
        '人数',
        '模型',
        '设备',
        '卡数',
        '部署',
        'P 卡',
        'D 卡',
        '路径',
        '软件版本',
        '精度',
        'N/C',
        '请求速率',
        '前缀数量',
        '实测请求数',
        '实测并发',
        '输出吞吐 Token/s',
        'TTFT ' + suffix('F') + ' s',
        'TPOT ' + suffix('P') + ' ms',
        'QPS',
        '单卡输出 Token/s',
        'E2E 吞吐 Token/s',
        '说明',
        '用例',
        '原始文件',
        '记录序号',
        '数据范围',
        '采样组',
        '采样范围',
        '组内排名',
        '当前门限判定',
        '达标记录',
        '达标配置',
        '排序规则',
        '最小相对余量 %',
      ];
      cols.push(...auditCols, ...kHeaders, 'TTFT 统计口径','TPOT 统计口径','TTFT 平均 s','TPOT 平均 ms',
                'TTFT 原始 P90 s','TPOT 原始 P90 ms','单卡 E2E 吞吐 Token/s/卡','长尾提示','单卡 E2E 来源');
      const rows = records.map(([r, g, op, choice, high, note]) => {
        const e = r || (ask ? {} : configs[s.conf]) || {},
          share = ask ? s.byUsers : s.estimate;
        const online =
          !ask && share
            ? onlineRef(
                s,
                c.pair.find((a) => a.goal === g)
              )
            : null;
        return [
          cnMode(),
          sampleLabel(s),
          findScene(s.sceneId).note,
          intentName(g),
          op,
          s.i,
          s.o,
          percent(s.p),
          s[g + 'F'],
          s[g + 'P'],
          s.reserve + '%',
          s.min || '不限',
          ask ? c.target : null,
          choice,
          high,
          share
            ? ask
              ? '客户输入'
              : online
                ? '在线人数参考估算 · ' + online.scope + ' · ' + online.basis
                : choice
                  ? '当前档位暂不估算人数'
                  : '无建议并发，未估算'
            : '',
          share ? s.share + '%' : '',
          share ? (ask ? s.people : (online?.count ?? null)) : null,
          e.model,
          e.dev,
          e.cards,
          e.model ? topo(e) : '',
          e.pc,
          e.dc,
          e.path,
          e.ver,
          e.quant,
          ask ? (r ? ncValue(r) : null) : c.current?.nc,
          ask ? r?.rate : c.current?.rate,
          r ? r.g : ask ? null : c.mixed ? '多个' : c.rows[0]?.g,
          r && r.n,
          r && r.c,
          r && r.out,
          r && seconds(r.f),
          r && r.t,
          r && r.qps,
          r && r.per,
          r && r.total,
          note,
          r && r.case,
          r && !publicEntry ? r.file : null,
          r && r.row,
          '基线实测参考，联合达标率和复测待核',
          ask ? groupName(c, r) : '',
          ask ? conditionString(s) : '',
          ask && r ? groupOf(c, r).passed.indexOf(r) + 1 || null : '',
          r
            ? ask
              ? judgment(r, c)
              : view(s, g).issues.get(r) || status(r, limits(s, g)).reasons.join('、') || '通过'
            : '',
          ask ? c.list.length + c.rejected.length : '',
          ask ? c.reps.length : '',
          ask ? orderText(s) : '',
          ask && r ? pctMargin(r, c.L) : null,
          ...auditValues(s, c, r, g, op),
          ...kValues(s, c, r, g),
          statText(s,g,'F'),statText(s,g,'P'),seconds(r?.avgF),r?.avgP,seconds(r?.p90F),r?.p90P,
          r?.perTotal,tailWarning(r,limits(s,g)),r?.cardSource,
        ];
      });
      const enc = exportValue;
      if (!downloadFile(
        'Performance_LAB_场景建议表_' + cnMode() + '_' + limitFileTag(s) + '.csv',
        [cols, ...rows].map((row) => row.map(enc).join(',')).join('\r\n'),
        'text/csv'
      )) return;
      notify(ask ? '已导出本次条件、判定与证据。' : '已导出两种模式的建议表。');
    }

    // Task descriptions and target loads are design proposals. Each performance value is read from a matching snapshot row.
    const catalogTree = [
      [
        'code',
        'AI Coding',
        '以生成或修改代码为主要交付物。',
        [
          [
            'write',
            '代码生成',
            [
              ['fn', '函数生成', '根据接口、上下文和约束补齐函数实现。', 4096, 2048, 0, 32],
              ['inline', '行内补全', '根据光标上下文补全一行或一段代码。', 2048, 128, 0, 32],
            ],
          ],
          [
            'change',
            '代码维护',
            [
              ['review', '变更评审', '对照编码规范审查变更，给出修改意见。', 16384, 1024, 0.3, 24],
              ['repair', '跨文件修复', '引用仓库公共上下文，结合调用链与报错给出补丁。', 65536, 1024, 0.6, 16],
            ],
          ],
        ],
      ],
      [
        'dev',
        '研发助手',
        '围绕需求、设计、测试和问题定位提供支持。',
        [
          [
            'design',
            '需求设计',
            [
              ['clarify', '需求澄清', '阅读需求片段，梳理遗漏条件与验收要点。', 4096, 1024, 0, 2],
              ['spec', '方案评审', '阅读技术方案，核对依赖、接口边界与实施风险。', 32768, 1024, 0, 2],
            ],
          ],
          [
            'quality',
            '质量保障',
            [
              ['cases', '用例生成', '根据需求生成测试步骤和预期结果。', 4096, 2048, 0.3, 32],
              ['logs', '日志诊断', '研读长日志与告警上下文，整理异常线索和排查方向。', 65536, 1024, 0, 16],
            ],
          ],
        ],
      ],
      [
        'know',
        '知识问答',
        '根据知识库、制度和文档中的已有信息进行回答。',
        [
          [
            'daily',
            '日常咨询',
            [
              ['lookup', '制度速查', '检索并解释制度条款，给出简短答案。', 2048, 512, 0, 32],
              ['chat', '多轮追问', '根据对话历史补充或澄清上一轮回答。', 8192, 1024, 0, 4],
            ],
          ],
          [
            'docs',
            '文档问答',
            [
              ['doc', '长文档问答', '阅读长文档，定位依据并归纳答案。', 16384, 1024, 0, 32],
              ['cross', '跨文档问答', '复用长文档上下文，汇总跨文档依据。', 131072, 1024, 0.9, 16],
            ],
          ],
        ],
      ],
    ];
    const scenes = [];
    for (const [a, A, desc, bs] of catalogTree)
      for (const [b, B, cs] of bs)
        for (const [id, name, note, i, o, p, c] of cs)
          scenes.push({ a, A, desc, b, B, id, name, note, i, o, p, c });
    const findScene = (id) => scenes.find((x) => x.id === id);
    const fullName = (d) => [d.A, d.B, d.name].join(' / ');
    const limitKeys = ['fastF', 'fastP', 'bulkF', 'bulkP'];
    const statKeys = limitKeys.map(k => k + 'Stat');
    const allLimits = [...limitKeys, ...statKeys];
    const limitsOf = p => Object.fromEntries([
      ...limitKeys.map(k => [k, p[k]]), ...statKeys.map(k => [k, p[k] ?? 'p90']),
    ]);
    const sameLimits = (p, q) => allLimits.every(k => (p[k] ?? 'p90') === (q[k] ?? 'p90'));
    const activeLimits = () => limitsOf(published?.limits || base('ask'));
    const trialLimits = (policy) => !sameLimits(policy, published.limits);
    // A trial stores condition values only. The server remains authoritative for both versions.
    const trialScope = () => JSON.stringify([published.revision,published.versionId,advice.revision,advice.versionId]);
    function personalTrial(p) {
      if (!personal) return false;
      const defaults = baseFilters();
      const keys = boardAsk() ? ['model','path','pd','budget','ver','ranking'] : ['reserve','estimate'];
      return !sameLimits(p,defaults) || p.min > 0 || kneeOn(p) || keys.some(k=>p[k]!==defaults[k]);
    }
    function validTrialPolicy(p) {
      if (!p || !configs[p.conf] || !Number.isInteger(p.conf) || ![0,5,10,15,20,25].includes(p.reserve) ||
          !['balanced','cards','eff'].includes(p.ranking) || typeof p.estimate!=='boolean' ||
          !statKeys.every(k=>['avg','p90'].includes(p[k])) || kneeValidate(p) || shareIssue(p.share) ||
          validate({...base('supply'),...p,estimate:true})) return false;
      return ['model','path','ver','budget','pd'].every(k => p[k] === '*' ||
        configs.some(r => String(k==='pd' ? topo(r) : k==='budget' ? r.cards : r[k]) === p[k]));
    }
    function saveTrial() {
      if (!personal || !isLive()) return;
      try {
        sessionStorage.setItem(memberKey, JSON.stringify({version:trialScope(),policy:policySnapshot()}));
      } catch { storeError='当前浏览器无法保留个人试算，刷新后将使用默认条件。'; }
    }
    function readTrial() {
      if (!personal) return;
      try {
        const raw = sessionStorage.getItem(memberKey);
        if (!raw) return;
        const saved = JSON.parse(raw);
        if (saved?.version !== trialScope()) {
          sessionStorage.removeItem(memberKey);
          storeError='公网门限或建议并发已更新，已恢复默认，请重新确认试算条件。';
          return;
        }
        const p = baseFilters();
        for (const k of Object.keys(p)) {
          if (k !== 'conf') p[k] = saved.policy[k];
        }
        p.conf = configs.findIndex(r=>setup(r)===saved.policy.configKey);
        if (!validTrialPolicy(p)) throw Error('invalid trial');
        book.policy = p;
      } catch {
        storeError='上次试算条件不可用，已恢复默认。';
        try { sessionStorage.removeItem(memberKey); } catch { /* Session data is optional. */ }
      }
    }
    let settingDraft = null;

    function limitFileTag(policy) {
      if (!published) return '离线试算';
      const version = published.revision ? 'v' + published.revision + '-' + published.versionId : 'v0-系统默认';
      return (personalTrial(policy) ? '个人试算_基于' : !personal && trialLimits(policy) ? '本地试算_基于' : '') + '公网门限' + version;
    }
    const baseFilters = () => ({
      ...kneeDefaults(),
      ...activeLimits(),
      min: 0,
      budget: '*',
      model: '*',
      pd: '*',
      path: '*',
      ver: '*',
      ranking: 'balanced',
      conf: mainId,
      reserve: 0,
      share: 20,
      estimate: false,
    });
    // Public selections are transient. Each goal has its own C and context, shared across tabs.
    const contextNames = new Map([
      ['auto', '默认'], ['none', '无固定共享上下文 · G=0'], ['high', '高度共享 · G=1'],
      ['quarter', '中等共享 · G=C/4'], ['solo', '独立上下文 · G=C'],
    ]);
    let globalContext = 'auto';
    const contextRows = new Map(), targets = new Map(), selectedConfigs = new Map();
    const rowKey = (d, goal) => d.id + '/' + goal;
    const configKey = (d, s) => JSON.stringify([d.id, s.goal, s.i, s.o, s.p, req(s), s.contextMode]);
    const rowLabel = (q) => esc(q.d.name) + ' ' + intentName(q.goal);
    const rowRef = (q) => `data-row="${esc(rowKey(q.d, q.goal))}"`;
    function setDetailGoal(s, goal) {
      const property = s.mode === 'ask' ? 'goal' : 'chartGoal';
      if (currentScene && s[property] !== goal) {
        const next = defaultFor(currentScene, s.mode, goal);
        s.contextMode = next.contextMode;
        if (s.mode === 'ask') applyKeys(s, next, ['c', 'byUsers', 'people', 'share']);
        s.selected = null;
      }
      s[property] = goal;
    }
    function clearChoices() {
      globalContext = 'auto';
      contextRows.clear();
      targets.clear();
      selectedConfigs.clear();
    }
    function contextSelect(mode, q) {
      const label = q ? rowLabel(q) + ' 可复用上下文' : '全局可复用上下文';
      return `<select data-quick="${q ? 'context' : 'global'}" ${q ? rowRef(q) : 'id="globalContext"'}
        aria-label="${label}" title="${contextNames.get(mode)}${q ? '。选择默认恢复全局设置' : ''}">` +
        Array.from(contextNames, ([id, name]) =>
          `<option value="${id}"${mode === id ? ' selected' : ''}>${name}</option>`).join('') + '</select>';
    }
    function contextBar() {
      const own = contextRows.size;
      const quarter = globalContext === 'quarter' || [...contextRows.values()].includes('quarter');
      return `<div class="contextBar">
        <label>全局上下文 ${contextSelect(globalContext)}</label>
        ${globalContext === 'auto' ? '' : '<button data-quick="globalReset">全局恢复默认</button>'}
        ${own ? `<span>${own} 行已单独设置</span><button data-quick="follow">全部跟随全局</button>` : ''}
        ${quarter ? '<span>并发不能被 4 整除时，G 不取整。</span>' : ''}
        ${boardAsk() ? '' : `<label title="按 ${book.policy.share}% 的用户同时请求估算，仅供参考">
          <input type="checkbox" data-quick="online" ${book.policy.estimate ? 'checked' : ''}>参考在线人数</label>`}
        ${!boardAsk() && canPublishLimits ? '<button data-quick="publish">发布建议并发</button>' : ''}
        ${publicEntry ? '<button data-quick="reset">重置选择</button>' : ''}
      </div>`;
    }
    function contextCell(q, v) {
      const own = contextRows.has(rowKey(q.d, q.goal)), mode = q.s.contextMode;
      const c = q.ask ? q.c.target : v.measured?.c;
      const g = targetG(mode, c);
      const hint = mode === 'auto' ? (v.measured ? '实测 G=' + v.measured.g : '未限定 G') :
        (own ? '单独 ' : '全局 ') + (c == null ? contextNames.get(mode).split(' · ')[1] :
          Number.isInteger(g) ? 'G=' + g : 'G 非整数');
      const short = contextNames.get(mode).split(' · ')[0].replace('无固定共享上下文', '无固定共享');
      return `<td class="contextCell${own ? ' customG' : ''}"><span class="contextSelect">
        ${short}${ico('down', 12)}${contextSelect(mode, q)}</span>
        <small>${hint}${own ? ` <button data-quick="inherit" ${rowRef(q)} title="恢复全局设置" aria-label="${rowLabel(q)} 恢复全局设置">↶</button>` : ''}</small></td>`;
    }
    const levelCache = new WeakMap();
    function availableLevels(q) {
      if (levelCache.has(q)) return levelCache.get(q);
      // Evaluate every observed level with its own constraints and existing evidence checks.
      const levels = uniq(q.c.items.map((r) => r.c)).filter((n) => {
        if (!Number.isSafeInteger(n) || n < 1) return false;
        if (n === q.c.target) return !!q.reco;
        const s = defaultFor(q.d, 'ask', q.goal);
        Object.assign(s, { c: n, byUsers: false });
        releaseLocks(s);
        Object.assign(s, book.picks[seriesKey(q.d, s)] || {});
        return !!automaticResult(s).pick;
      }).sort(numSort);
      levelCache.set(q, levels);
      return levels;
    }
    function targetControl(q, shown) {
      const levels = availableLevels(q), current = q.c.target;
      if (!levels.some((n) => n !== current)) return shown;
      return `<select class="quickControl" data-quick="level" ${rowRef(q)} aria-label="${rowLabel(q)} 目标并发">` +
        uniq([...levels, current]).sort(numSort).map((n) =>
          `<option value="${n}"${n === current ? ' selected' : ''}${levels.includes(n) ? '' : ' disabled'}>${n}</option>`).join('') + '</select>';
    }
    function chooseLevel(q, n) {
      if (!availableLevels(q).includes(n)) return;
      targets.set(rowKey(q.d, q.goal), n);
      const next = scenarioResult(q.d, q.goal);
      if (!q.reco || !next.reco) return;
      const same = next.c.reps.find((r) => setup(r) === setup(q.reco));
      if (same) selectedConfigs.set(configKey(q.d, next.s), setup(same));
      else notify(n + ' 并发下原配置未入选，已切换为 ' + next.reco.model + '。');
    }
    function quickDialog(title, content) {
      let dialog = $('quickDialog');
      if (!dialog) {
        dialog = document.createElement('dialog');
        dialog.id = 'quickDialog';
        dialog.setAttribute('aria-labelledby', 'quickTitle');
        dialog.addEventListener('close', () => dialog.remove());
        workspace.append(dialog);
      }
      dialog.innerHTML = `<header><h2 id="quickTitle">${esc(title)}</h2>
        <button data-quick="close" aria-label="关闭">×</button></header>${content}`;
      if (!dialog.open) dialog.showModal();
    }
    function compareChoices(q) {
      if (!q?.ask || !boardAsk()) return;
      const levels = availableLevels(q);
      if (!levels.length) return;
      const rows = q.c.reps.map((r, i) => `<tr class="${r === q.reco ? 'chosen' : ''}">
        <td><b>${esc(r.model)}</b><small>${esc([r.path, r.ver, r.quant].filter(Boolean).join(' · '))}</small></td>
        <td>${esc(compactDev(r))} · ${r.cards} 卡<small>${esc(topo(r))}</small></td>
        <td>${r.g}</td><td>${esc(ncValue(r))}</td><td>${fixedN(r.out)}</td>
        <td>${number(seconds(r.f), 4)}</td><td>${number(r.t, 3)}</td>
        <td>${r === q.reco ? '当前选择 ✓' :
          `<button data-quick="choose" ${rowRef(q)} data-index="${i}">选择</button>`}</td></tr>`).join('');
      quickDialog(q.d.name + ' · ' + intentName(q.goal), `<div class="quickLevels"><b>目标并发</b>
        ${levels.map((n) => `<button data-quick="compareLevel" ${rowRef(q)} value="${n}"
          aria-pressed="${n === q.c.target}">${n}</button>`).join('')}</div>
        <h3>同并发看配置 · ${q.c.reps.length} 款</h3>
        <div class="quickScroll"><table><thead><tr><th>模型 / 版本</th><th>卡型 / PD</th><th>G</th><th>N/C</th>
        <th>输出吞吐<small>Token/s</small></th><th>TTFT<small>${statText(q.s,q.goal,"F")} · s</small></th>
        <th>TPOT<small>${statText(q.s,q.goal,"P")} · ms</small></th><th>操作</th></tr></thead><tbody>${rows}</tbody></table></div>`);
    }
    function quickAction(e) {
      if (summaryOnly && !boardPanel.hidden) return;
      const el = e.target.closest('[data-quick]');
      if (summaryOnly && ['publish','confirmAdvice'].includes(el?.dataset.quick)) return;
      if (!el || !isLive()) return;
      e.stopPropagation();
      const action = el.dataset.quick;
      if (e.type === 'click' && !el.matches('button')) return;
      const q = rendered.find((r) => rowKey(r.d, r.goal) === el.dataset.row);
      const key = el.dataset.row;
      switch (action) {
        case 'close': return $('quickDialog')?.close();
        case 'global':
          if (!contextNames.has(el.value)) return;
          globalContext = el.value;
          break;
        case 'globalReset': globalContext = 'auto'; break;
        case 'follow': contextRows.clear(); break;
        case 'inherit': contextRows.delete(key); break;
        case 'context':
          if (!q || !contextNames.has(el.value)) return;
          if (el.value === 'auto') contextRows.delete(key);
          else contextRows.set(key, el.value);
          break;
        case 'online':
          book.policy.estimate = el.checked;
          if (personal) saveTrial();
          break;
        case 'reset': clearChoices(); break;
        case 'compare': return compareChoices(q);
        case 'level':
        case 'compareLevel':
          if (!q?.ask) return;
          chooseLevel(q, Number(el.value));
          break;
        case 'choose': {
          const r = q?.ask && q.c.reps[Number(el.dataset.index)];
          if (!r) return;
          selectedConfigs.set(configKey(q.d, q.s), setup(r));
          $('quickDialog').close();
          break;
        }
        case 'publish': return reviewAdvice();
        case 'confirmAdvice': return commitAdvice(el);
        default: return;
      }
      controls();
      updateMessage();
      drawRows(true);
      if (el.matches('select')) {
        const control = [...workspace.querySelectorAll('[data-quick="' + action + '"]')]
          .find((x) => x.dataset.row === key);
        control?.focus({ preventScroll: true });
      }
      if (action === 'compareLevel') {
        const next = rendered.find((r) => rowKey(r.d, r.goal) === key);
        if (!next) return $('quickDialog').close();
        compareChoices(next);
        $('quickDialog').querySelector('[aria-pressed=true]')?.focus();
      }
    }
    workspace.addEventListener('input', (e) => {
      if (e.target.closest('[data-quick], #quickDialog')) e.stopPropagation();
    });
    workspace.addEventListener('click', quickAction);
    workspace.addEventListener('change', quickAction);

    // Review individual draft changes. An absent local draft must not delete a public entry.
    let pendingAdvice;
    function reviewAdvice() {
      if (!canPublishLimits || boardAsk() || !lcFresh() || !freshLimits()) return;
      const proposals = [], included = new Set();
      const describe = (scene, goal, context, r) => [scene, intentName(goal),
        contextNames.get(context), r ? configName(r) : '原基线已失效'].join(' · ');
      for (const [key, choice] of manualSaved) {
        const [scene, resource, i, o, p, , , goal, context = 'auto'] = JSON.parse(key);
        const d = findScene(scene);
        const conf = configs.findIndex((r) => setup(r) === resource);
        const standard = scene === initialScenario.id ? initialScenario : originalTasks.find((x) => x.id === scene);
        if (!d || !standard || conf < 0 || i !== standard.i || o !== standard.o || p !== standard.p) continue;
        // Recheck public defaults. Local strict mode may veto a draft, but never changes public settings.
        const s = { ...base('supply'), ...baseFilters(), sceneId: scene, goal, chartGoal: goal,
          conf, i, o, p, contextMode: context };
        if (book.policy.kMode === 'strict') applyKeys(s, book.policy, Object.keys(kneeDefaults()));
        const c = automaticResult(s);
        const r = c.rows.find((t) => t.c === choice.c && t.g === choice.g && !c.check.issues.has(t));
        const before = advice.entries.find((e) => e.scene === scene && e.goal === goal &&
          e.context === context && byAdviceRef.has(e.releaseId) && setup(byAdviceRef.get(e.releaseId)) === resource);
        const restriction = r && strictKneeReason(c.chosen, r);
        const ok = r?.adviceRef && manualKey(s, c, goal) === key && !manualRisk(r, c.chosen) && !restriction;
        if (ok && before?.releaseId === r.adviceRef && before.c === r.c && before.g === r.g) continue;
        if (ok && before) included.add(before);
        proposals.push({ before, label: describe(d.name, goal, context, configs[conf]),
          after: ok ? { scene, goal, context, releaseId: r.adviceRef, c: r.c, g: r.g } : null,
          hint: ok ? (before?.c ?? '自动') + ' → ' + r.c + ' 并发，G=' + r.g :
            restriction ? choice.c + ' 并发' + restriction + '，严格模式暂缓' :
            choice.c + ' 并发不符合公网门限、默认采样或当前基线', disabled: !ok });
      }
      for (const before of advice.entries) {
        if (included.has(before)) continue;
        const r = byAdviceRef.get(before.releaseId);
        proposals.push({ before, label: describe(findScene(before.scene)?.name || before.scene,
          before.goal, before.context, r), hint: before.c + ' 并发 → 恢复自动推荐' });
      }
      pendingAdvice = { proposals, revision: advice.revision, versionId: advice.versionId,
        workspaceRevision: revision, limitVersionId: published.versionId };
      const options = proposals.map((v, i) => `<label class="adviceItem">
        <input type="checkbox" data-advice="${i}" ${v.disabled ? 'disabled' : ''}>
        <span>${esc(v.label)}<small>${esc(v.hint)}</small></span></label>`).join('');
      const versions = advice.history.slice(1).map((v) =>
        `<option value="${v.revision}">v${v.revision} · ${v.entries.length} 条 ${v.publishedAt ? createdTime9(v.publishedAt) : '全部自动'}</option>`).join('');
      quickDialog('发布建议并发 · 当前 v' + advice.revision, `
        <p>勾选要发布或取消的档位。仅发布标准场景在公网门限和默认采样下达标的实测建议，其他建议保持不变。</p>
        <section>${options || '暂无变更。请在场景详情指定并发并更新本行。'}</section>
        <p role="alert" id="adviceError"></p>
        <footer>${versions ? `<select id="adviceHistory" aria-label="历史建议版本">${versions}</select>
        <button data-quick="confirmAdvice" value="restore">回退整个版本</button>` : ''}
        <button data-quick="close">取消</button>
        <button class="primary" data-quick="confirmAdvice" value="publish">确认发布</button></footer>`);
    }
    function commitAdvice(el) {
      if (!canPublishLimits || !pendingAdvice || !$('adviceError') || !lcFresh()) return;
      const { proposals, ...change } = pendingAdvice;
      if (el.value === 'restore') {
        const v = advice.history.find((x) => x.revision === Number($('adviceHistory').value));
        if (!v || !confirm('将全部公网建议回退到 v' + v.revision + '，保留版本历史。确认回退？')) return;
        Object.assign(change, { restoreFrom: v.revision, restoreVersionId: v.versionId });
      } else {
        const checked = Array.from($('quickDialog').querySelectorAll('[data-advice]:checked'),
          (node) => proposals[Number(node.dataset.advice)]).filter((v) => v && !v.disabled);
        if (!checked.length) {
          $('adviceError').textContent = '请勾选要发布的变更。';
          return;
        }
        change.entries = advice.entries.filter((e) => !checked.some((v) => v.before === e))
          .concat(checked.filter((v) => v.after).map((v) => v.after));
      }
      try {
        advice = LAB_SHARED.sceneAdvice(change);
      } catch (err) {
        $('adviceError').textContent = err.message;
        return;
      }
      pendingAdvice = null;
      $('quickDialog').close();
      drawBoard(true);
      notify('已发布建议 v' + advice.revision + '。公网刷新后生效，保留本地试算。');
    }

    const blankBook = () => ({
      method: 'ask',
      askGoal: 'both',
      supplyGoal: 'both',
      filter: 'all',
      keyword: '',
      collapsed: new Set(),
      policy: baseFilters(),
      adjustments: {},
      picks: {},
      last: 'repo',
    });
    let book = blankBook(),
      rendered = [],
      currentScene = null,
      returnFocus = null;
    const boardAsk = () => book.method === 'ask';
    const bookGoal = () => book[book.method + 'Goal'];
    const bookGoals = () => (bookGoal() === 'both' ? ['fast', 'bulk'] : [bookGoal()]);
    const applyKeys = (s, src, keys) => {
      for (const k of keys) if (k in src) s[k] = src[k];
      return s;
    };
    const seriesKey = (d, s) =>
      [
        d.id,
        s.mode,
        s.mode === 'supply' ? encodeURIComponent(configs[s.conf] ? setup(configs[s.conf]) : 'missing') : 'any',
        s.i,
        s.o,
        s.p,
        s.mode === 'ask' ? req(s) : '',
      ].join('/');
    function defaultFor(d, method, goal, p = book.policy) {
      const s = Object.assign(
        base(method),
        {
          c: d.c,
          i: d.i,
          o: d.o,
          p: d.p,
          people: d.c * 5,
          preset: 'custom',
          sceneId: d.id,
          chartTable: method === 'supply',
          goal,
          chartGoal: goal,
        },
        book.adjustments[d.id] || {}
      );
      applyKeys(s, p, [...allLimits, 'min', ...Object.keys(kneeDefaults())]);
      if (method === 'ask') applyKeys(s, p, ['model', 'ver', 'path', 'pd', 'budget', 'ranking']);
      else applyKeys(s, p, ['conf', 'reserve', 'estimate', 'share']);
      const key = rowKey(d, goal);
      s.contextMode = contextRows.get(key) || globalContext;
      if (method === 'ask') {
        const other = book.adjustments[d.id]?.otherDemand;
        if (other?.goal === goal) applyKeys(s, other, ['c', 'byUsers', 'people', 'share']);
        if (targets.has(key)) Object.assign(s, { c: targets.get(key), byUsers: false });
      }
      const chosen = book.picks[seriesKey(d, s)];
      if (chosen) Object.assign(s, chosen);
      return s;
    }
    function scenarioResult(d, goal) {
      const s = defaultFor(d, book.method, goal),
        c = calculate(s),
        ask = s.mode === 'ask',
        a = c.chosen;
      const preferred = ask && selectedConfigs.get(configKey(d, s));
      const reco = ask ? (preferred && c.reps.find((r) => setup(r) === preferred)) || c.pick :
          a.manual ? a.suggested : c.pick,
        target = ask ? c.target : null;
      let state = 'hit',
        reason = '通过初筛',
        kind = 'yes';
      if (!c.env.length) {
        state = 'review';
        reason = '无配置';
      } else if (s.contextMode !== 'auto' && (!c.items.length || (ask && !c.rawExact.length))) {
        state = 'gap';
        reason = '待补测';
      } else if (ask && !c.series.some((x) => x.count) && fixed.some((r) => cmpLoad(s, r) && r.c === c.target)) {
        state = 'review';
        reason = '受限';
      } else if (!c.items.length) {
        state = 'gap';
        reason = '待补测';
      } else if (ask && !c.exact.length) {
        const alt = c.rawExact.length > 0;
        state = alt ? 'review' : 'gap';
        reason = alt ? '采样受限' : '缺并发档';
      } else if (ask && !reco && kBlocked(c)) {
        state = 'review';
        reason = c.rejected.some((r) => c.scans.get(r)?.reason)
          ? '需核对档位'
          : c.rejected.some((r) => c.scans.get(r)?.trendOnly)
            ? '仅供趋势参考'
            : '拐点限制';
      } else if (ask && !reco && c.pending.length) {
        state = 'review';
        reason = '证据待核';
      } else if (!ask && !c.rows.length) {
        state = 'review';
        reason = '核对采样';
      } else if (!ask && a.differentImports) {
        state = a.highest ? 'review' : 'fail';
        reason = a.highest ? '跨导入批次' : '未通过';
      } else if (!ask && c.mixed && !a.irregular && !a.invalid && a.observation) {
        state = 'review';
        reason = '仅供趋势参考';
      } else if (!ask && a.held) {
        state = 'review';
        reason = a.scan.reason ? '需核对档位' : '拐点限制';
      } else if (!ask && (a.blocked || a.irregular)) {
        if (a.irregular) {
          state = 'review';
          reason = '需复测';
        } else if (a.pending.length || a.batch === 'split' || a.batch === 'missing') {
          state = 'review';
          reason = '证据待核';
        } else if (!a.observation) {
          state = 'fail';
          reason = a.highest ? '余量不足' : '未通过';
        } else {
          state = 'review';
          reason = a.scan?.reason ? '需核对档位' : '仅供趋势参考';
        }
      } else if (!reco) {
        state = 'fail';
        if (!ask && a.highest) reason = '余量不足';
        else if (ask) {
          const reasons = uniq(c.exact.flatMap((r) => status(r, c.L).reasons));
          reason = reasons.length > 1 ? '未通过' : reasons[0];
        } else reason = '未通过';
      } else if (Math.abs(pctMargin(reco, c.L)) < 0.00001) {
        reason = '触及门限';
        kind = 'sand';
      } else if (!ask && c.rows.length === 1) {
        reason = '仅测一档';
        kind = 'blue';
      }
      if (!ask && a.suggested && a.trendOnly) {
        state = 'hit';
        reason = '仅供趋势参考';
        kind = 'sand';
      }
      if (!ask && a.publishedChoice) {
        state = 'hit';
        reason = a.info;
        kind = a.info === '仅供趋势参考' ? 'sand' : 'teal';
      }
      if (!ask && a.manual) {
        state = a.risk ? 'review' : 'hit';
        reason = a.risk || (a.trendOnly || a.invalid ? '仅供趋势参考' : manualLabel);
        kind = a.risk ? 'no' : a.trendOnly || a.invalid ? 'sand' : 'teal';
      }
      if (state !== 'hit' && !a?.manual)
        kind = state === 'review' ? 'sand' : state === 'gap' ? 'muted' : 'no';
      const point = reco;
      const n = ask ? target : reco ? reco.c : null;
      const online = onlineRef(s, a),
        extra = ask && s.byUsers ? s.people : (online?.count ?? null);
      return { d, goal, s, c, ask, point, reco, state, kind, reason, n, extra, online };
    }
    function visibleRows() {
      const words = book.keyword.trim().toLowerCase().split(/\s+/g),
        f = book.filter;
      const out = [];
      for (const d of scenes)
        for (const g of bookGoals()) {
          const row = scenarioResult(d, g),
            { s, c, ask, state, point, reason } = row,
            r = point || (!ask ? configs[s.conf] : null);
          if (
            f === 'cross'
              ? !ask || !c.crossChoice
              : f === 'alternates'
                ? !ask || !c.alt
                : f !== 'all' && f !== state
          )
            continue;
          const text = [
            d.A,
            d.B,
            d.name,
            d.note,
            d.A.replace(/\s/g, ''),
            loadName(s),
            token(s.i) + '/' + token(s.o),
            intentName(g),
            reason,
            r ? configName(r) : '',
            r ? topo(r) : '',
            r ? r.cards + '卡' : '',
            r ? r.dev : '',
            ask ? [...c.reps, ...c.rejected].map(configName).join(' ') : '',
          ]
            .join(' ')
            .toLowerCase();
          if (words.every((w) => text.includes(w))) out.push(row);
        }
      return out;
    }
    function bootBoard() {
      const exportButton = btn(
        'exportBook',
        ico('download') + '导出场景表',
        'plain',
        '',
        'title="导出筛选范围内的场景、负载、测试数据和建议配置，包含折叠行。' +
          (summaryOnly ? '' : '请从场景详情导出核对依据。') + '"'
      );
      const boardOptions = btn('boardColumns',ico('tune',15)+'列设置','plain') +
        btn('exportBoardCols',ico('download',15)+'导出当前列','plain');
      $('boardtools').innerHTML = aiEntry + boardOptions + (summaryOnly
        ? exportButton
        : btn('help', ico('book') + '推荐规则', 'plain') +
          btn('taxonomy', ico('layers') + '场景定义', 'plain') +
          exportButton +
          btn('addScene', ico('plus', 17) + '新增业务场景', 'primary'));
      drawBoard();
    }
    const capLimit = (p,g) => {
      const f = statText(p,g,'F'), t = statText(p,g,'P');
      return f + ' ' + p[g+'F'] + ' s / ' + (t === f ? '' : t+' ') + p[g+'P'] + ' ms';
    };
    const limitsText = (p) => `低时延 ${capLimit(p, 'fast')}　高吞吐 ${capLimit(p, 'bulk')}`;
    function controls() {
      const p = book.policy,
        ask = boardAsk(),
        tier = bookGoal();
      const modes = [
        ['ask', 'target', '按需求选配置'],
        ['supply', 'server', '按资源查承载'],
      ]
        .map(([k, ic, l]) =>
          btn('bookMode', ico(ic, 18) + l, 'mode', k, 'aria-pressed="' + (book.method === k) + '"')
        )
        .join('');
      const duty =
        tier === 'both'
          ? limitsText(p)
          : metricLabel('f',p,tier) + ' ≤ ' + p[tier + 'F'] + ' s　' + metricLabel('t',p,tier) + ' ≤ ' + p[tier + 'P'] + ' ms';
      const summary = ask
        ? [p.model, p.path, p.ver, p.budget === '*' ? '*' : '≤ ' + p.budget + ' 卡', p.pd]
            .concat(p.min ? ['输出 ≥ ' + p.min] : [])
            .filter((v) => v !== '*')
            .join(' · ')
        : '';
      let side = '';
      if (!ask) {
        const resource = select(
          'bConf',
          '现有模型、版本与硬件配置',
          configs.map((r, i) => [i, configName(r)]),
          p.conf,
          'compact'
        );
        const reserve = summaryOnly ? '' : select(
          'bReserve',
          '预留时延余量',
          [0, 5, 10, 15, 20, 25].map((n) => [n, n ? '时延余量 ' + n + '%' : '不预留时延余量']),
          p.reserve,
          'compact'
        );
        side = `<div class="bres">${resource}${reserve}</div>`;
      } else if (!summaryOnly) {
        const rank = select(
          'boardRank',
          '方案排序',
          [
            ['balanced', '随目标排序'],
            ['cards', '少用卡优先'],
            ['eff', '单卡效率优先'],
          ],
          p.ranking,
          'compact'
        );
        side = `${rank}<button data-act="settings" class="bmeta flat" title="设置全表约束">${esc(summary || '模型与卡数不限')}${ico('down', 12)}</button>`;
      }
      $('bControls').innerHTML =
        `<div class="tabbar btab"><div class="modes">${modes}</div><div class="bopt ${ask ? '' : 'supp'}">${side}${summaryOnly ? '' : btn('resetBoard', ico('reset', 14) + '重置', 'flat')}</div></div>`;
      $('bControls').insertAdjacentHTML('beforeend', contextBar());
      $('bFilter').innerHTML = `<div class="bfilters"><div class="bgroup">
 ${seg(
   'bGoal',
   [
     ['fast', '低时延'],
     ['bulk', '高吞吐'],
     ['both', '两种对照'],
   ],
   tier,
   'slim'
 )}
 ${boardLimits(p, tier, duty)}</div>
 <div class="bgroup findgroup"><label class="bsearch">${ico('search', 15)}<input id="bSearch" type="search" value="${esc(book.keyword)}" aria-label="搜索场景、描述或模型" placeholder="场景或模型"></label>
 ${select(
   'bStatus',
   '初筛结果',
   [
     ['all', '全部结果'],
     ['hit', '有建议'],
     ['fail', '未通过'],
     ['gap', '待补测'],
     ['review', '待核对'],
   ].concat(
     ask
       ? [
           ['cross', '跨组备选'],
           ['alternates', '有备选'],
         ]
       : []
   ),
   book.filter,
   'compact'
 )}
 ${btn('foldAll', '', 'plain', '', 'id="foldAll"')}</div></div>`;
    }
    function headOfBook() {
      const ask = boardAsk(),
        two = bookGoal() === 'both', metrics = boardMetrics;
      const cell = (a, b = '') => '<th scope="col">' + a + (b ? '<small>' + b + '</small>' : '') + '</th>';
      return `<colgroup><col class="a1"><col class="a2"><col class="a3"><col class="descCol"><col class="loadcol"><col class="contextCol">${two ? '<col class="gcol">' : ''}${ask ? '' : '<col class="peakcol">'}<col class="ncol">${metrics.map(col=>'<col data-width-id="'+col.id+'" style="width:'+col.width+'px">').join('')}<col class="modelcol"><col class="cardcol"><col class="lastcol"></colgroup>
 <thead><tr class="h1"><th colspan="4" scope="colgroup">业务场景</th><th colspan="${3 + Number(two) + Number(!ask)}" scope="colgroup">${ask ? '客户需求' : '业务负载与承载'}</th><th colspan="${metrics.length}" scope="colgroup" class="testGroup"><span>测试数据</span>${btn('boardColumns',ico('tune',14)+'<span>列设置</span>','groupCols','','aria-label="测试数据列设置"')}</th><th colspan="2" scope="colgroup" title="${ask ? '当前门限下的首选配置' : '标注已选的行只显示指定资源，尚无建议并发'}">建议配置</th><th rowspan="2" class="action" scope="col">初筛结果</th></tr>
 <tr class="h2">${cell('一级场景') + cell('二级场景') + cell('三级场景') + cell(summaryOnly ? '场景描述' : '场景描述 ' + ico('pen', 12)) + cell('输入 / 输出', '公共前缀') + cell('可复用上下文', '前缀数量 G') + (two ? cell('模式') : '') + (ask ? '' : '<th scope="col" title="预留余量前，满足本次门限的最高实测并发">最高实测<small>达标并发</small></th>') + cell(ask ? '目标并发' : '建议并发', !ask && book.policy.estimate ? '参考在线人数' : '') + metrics.map(boardHeader).join('') + cell('模型 / 版本') + cell('卡型 / PD')}</tr></thead>`;
    }
    const tagsOf = (d) =>
      d.custom
        ? '<span class="userpin" aria-label="自定义场景" title="自定义场景">自定义</span>'
        : book.adjustments[d.id]
          ? '<span class="mod-dot" title="本行负载已调整" aria-label="本行负载已调整"></span>'
          : '';
    const openAttr = (r) => summaryOnly ? '' : 'data-scene="' + r.d.id + '" data-goal="' + r.goal + '"';
    const layerButton = (key, t, close, extra = '') =>
      btn(
        'fold',
        ico(close ? 'arrow' : 'down', 13) + esc(t) + extra,
        'fold',
        key,
        'aria-expanded="' + !close + '"'
      );
    function foldSummary(rows, kind) {
      const d = rows[0].d,
        is1 = kind === 1;
      const labels = uniq(rows.map((z) => (is1 ? z.d.B : z.d.name))).join('　·　');
      return `<th scope="row" class="tier${kind}">${layerButton(is1 ? d.a : d.b, is1 ? d.A : d.B, true)}</th><td colspan="${(bookGoal() === 'both' ? 14 : 13) + Number(!boardAsk()) + boardMetrics.length - 3 - kind}" class="shortsum">${btn('fold', '<span>' + esc(labels) + '</span><span>' + rows.filter((z) => (z.ask ? z.reco : z.c.chosen.suggested)).length + ' / ' + rows.length + ' 项有建议</span>', 'widefold', is1 ? d.a : d.b)}</td>`;
    }

    // 主表与场景表 CSV 共用逐行结果。建议档、展示指标对应的实测档和最高达标档可不同。
    function capacityNote(c) {
      const a = c.chosen;
      if (a.differentImports) return '';
      if (!a.highest || a.suggested || a.irregular || !a.observation) return '';
      if (c.rows.length === 1) return '仅测一档';
      if (a.scan?.reason) return '拐点待核';
      if (a.scan?.first) return '拐点前未达标';
      return a.mixed ? 'G 随并发变化' : '批次待核';
    }
    function sceneCells(x) {
      const { ask, goal, d, s, c, point, extra } = x;
      const suggestion = ask ? x.reco : c.chosen.suggested;
      // A failed level may be shown as evidence, but never becomes a recommendation.
      const measured = ask ? point : suggestion || c.chosen.observation ||
        (x.state === 'fail' && c.chosen.eligiblePoints ? c.chosen.highest || c.rows.find((r) => !c.check.issues.has(r)) : null);
      const selectedOnly = !ask && !suggestion;
      const candidate = ask ? suggestion : suggestion || measured || configs[s.conf] || null;
      const value = ask ? c.target : suggestion?.c;
      const shown = value == null ? '—' : number(value, 0);
      const sub = ask ? (extra != null ? number(extra, 0) + ' 人' : '') : x.online?.label || '';
      const load = token(s.i) + ' / ' + token(s.o);
      const prefix = percent(s.p);
      const model = candidate
        ? [
            candidate.model,
            [(selectedOnly ? '已选 ' : '') + candidate.path, candidate.ver, candidate.quant]
              .filter(Boolean)
              .join(' · '),
          ]
        : [];
      const device = candidate ? [compactDev(candidate) + ' · ' + candidate.cards + ' 卡', topo(candidate)] : [];
      const numbers = measured
        ? [fixedN(measured.out), number(seconds(measured.f), 4), number(measured.t, 3)]
        : ['—', '—', '—'];
      const missing =
        x.state === 'gap'
          ? c.items.length
            ? '未测目标并发'
            : '该负载暂无实测记录'
          : !c.env.length || x.reason === '受限'
            ? '当前资源限制下未匹配到配置'
            : ask
              ? kBlocked(c)
                ? '达标记录受拐点规则限制'
                : x.reason
              : c.chosen.info;
      const evidence = measured
        ? '实测 ' +
          measured.c +
          ' 并发 · ' +
          fileId(measured) +
          ' · 第 ' +
          measured.row +
          ' 行 · ' +
          measured.n +
          ' 请求 · G ' +
          measured.g
        : missing;
      const rows = [d.A, d.B, d.name, d.note || '—', load + ' · ' + prefix];
      if (bookGoal() === 'both') rows.push(intentName(goal));
      const combined = x.online
        ? shown +
          '（在线' +
          sub +
          '，' +
          s.share +
          '% 同时请求，每人 1 个在途请求，向下取整，' +
          x.online.scope +
          '）'
        : sub
          ? shown + '（' + sub + '）'
          : (value ?? '—');
      rows.push(
        combined,
        ...numbers.map((v) => (v === '—' ? v : Number(String(v).replace(/,/g, '')))),
        model.join(' · ') || '—',
        device.join(' · ') || '—'
      );
      const highest = c.chosen?.highest?.c;
      const miss = ask && s.contextMode === 'quarter' && c.target % 4 ? 'G 非整数' :
        s.contextMode !== 'auto' && c.env.some((r) => cmpLoad(s, r) && (!ask || r.c === c.target))
          ? '缺对应 G' : '无同档实测';
      const note = x.state === 'gap' ? miss : ask ? '' :
        c.chosen.deferred ? c.chosen.deferred :
        x.state === 'fail' && measured ? status(measured, c.L).reasons.join('、') :
        c.chosen.manual && c.chosen.risk ? '请复核' : c.chosen.differentImports ? '跨导入批次' :
          capacityNote(c) || (c.chosen.trendOnly && c.rows.length === 1 ? '仅测一档' :
            c.chosen.trendOnly && c.mixed ? 'G 随并发变化' : '');
      const result = !ask && c.chosen.manual ? [manualLabel, c.chosen.info] :
        ask && summaryOnly && point ? [c.reps.length + ' 款达标'] : [x.reason];
      if (!ask) {
        rows.push(highest ?? '—', measured?.c ?? '—');
        if (!summaryOnly && !suggestion && c.rows.length && c.chosen.info) {
          const info = c.chosen.info;
          if (info.includes(x.reason)) result[0] = info;
          else result.push(info);
        }
      }
      if (note && !c.chosen?.manual && !result.some((v) => v.includes(note))) result.push(note);
      if (!ask && c.chosen.comparison) result.push(c.chosen.comparison);
      if (personal && !ask && c.chosen.publishedChoice) result.unshift('采用管理员建议');
      else if (personalTrial(book.policy)) result.unshift('个人试算');
      rows.push(contextNames.get(s.contextMode), measured?.g ?? '—',
        statText(s,goal,'F'),statText(s,goal,'P'),s[goal+'F'],s[goal+'P'],
        [...result,tailWarning(measured,c.L)].filter(Boolean).join(' · '));
      return { shown, sub, load, prefix, model, device, numbers, measured, suggestion, candidate, evidence, rows, highest, note };
    }
    function matrixRow(q, span) {
      const { s, c, d, goal, ask, reco, kind, reason } = q;
      const v = sceneCells(q),
        two = bookGoal() === 'both';
      const fixed = !span
        ? ''
        : summaryOnly
          ? `<th scope="row" class="tier3" rowspan="${span}"><span class="task" title="${esc(d.note || '')}">${esc(d.name)}${tagsOf(d)}</span></th>
  <td class="noteCell" rowspan="${span}"><span class="inlineNote" title="${esc(d.note || '')}"><span>${esc(d.note || '—')}</span></span></td>
  <td class="bload" rowspan="${span}"><span class="loadlink"><span>${v.load}</span><small>${v.prefix}</small></span></td>`
          : `<th scope="row" class="tier3" rowspan="${span}">${btn('scene', esc(d.name) + tagsOf(d), 'task', d.id, 'data-goal="' + goal + '" title="' + (ask ? '查看方案对照' : '查看承载核对') + ' · ' + esc(d.note) + '"')}</th>
  <td class="noteCell" rowspan="${span}">${btn('noteEdit', '<span>' + esc(d.note || '添加描述') + '</span>' + ico('pen', 13), 'inlineNote' + (!d.note ? ' noteEmpty' : ''), d.id, 'aria-label="编辑' + esc(d.name) + '的场景描述" title="' + esc(d.note || '添加描述') + '"')}</td>
  <td class="bload" rowspan="${span}">${btn('scene', '<span>' + v.load + '</span><small>' + v.prefix + '</small>', 'loadlink', d.id, 'data-goal="' + goal + '" title="调整输入、输出和公共前缀"')}</td>`;
      const peak = ask ? '' : `<td class="bpeak${v.highest ? '' : ' r8empty'}" title="预留余量前的最高实测达标并发，不代表持续承载能力">${v.highest ?? '—'}</td>`;
      const observed = !ask && v.measured && !v.suggestion;
      const evidenceLevel = observed ? '<small class="observation">参考 '+esc(v.measured.c)+' 并发</small>' : '';
      const detailTitle = (text) => summaryOnly ? '' : ` title="${esc(text)}"`;
      const test = boardMetrics.map((col,i)=>boardCell(q,v.measured,col,i ? '' : evidenceLevel)).join('');
      const descr = v.candidate
        ? (!ask && !v.suggestion
            ? '仅标识已选资源，尚无建议并发。'
            : !ask && c.chosen.trendOnly
              ? '仅供趋势参考。'
              : '') + configName(v.candidate)
        : '暂无可建议配置' + (summaryOnly ? '' : '，点击初筛结果核对');
      const compareButton = (text, cls) => `<button class="${cls} quickControl" data-quick="compare"
          ${rowRef(q)} aria-label="${rowLabel(q)} 同并发看配置">${text}${ico('down', 12)}</button>`;
      const config = (cls, parts) => {
        const text = parts.length ? esc(parts[0]) + '<small>' + esc(parts[1]) + '</small>' : '—';
        return `<td class="${cls} ${parts.length ? '' : 'r8empty'}" title="${esc(descr)}">${
          ask && reco && cls === 'bmodel' ? compareButton('<span>' + text + '</span>', 'modelSelect') : text}</td>`;
      };
      const step = ask
        ? reco
          ? c.list.length + (kneeOn(s) ? ' 条可选' : ' 条通过') + ' · ' + c.reps.length + ' 套方案。查看首选和备选'
          : v.evidence
        : c.chosen.info;
      const label = ask
        ? '目标并发请求数'
        : c.chosen.manual
          ? manualLabel + ' · ' + c.chosen.info + ' · ' + v.evidence
          : v.suggestion
            ? (c.chosen.trendOnly ? '建议并发仅供趋势参考' : '建议验证该档') +
              ' · ' +
              (q.online ? q.online.detail + ' ' : '') +
              v.evidence
            : '暂无建议并发，点击场景查看档位和依据';
      const num = `<td class="bnum ${v.shown === '—' ? 'r8empty' : ''}"${detailTitle(label)}>${ask ? targetControl(q, v.shown) : v.shown}${!ask && c.chosen.manual ? '<small class="manualFlag">' + manualLabel + '</small>' : ''}${v.sub ? '<small class="' + (q.online ? 'estCount' : '') + '">' + esc(v.sub) + '</small>' : ''}</td>`;
      const result =
        ask && reco
          ? (summaryOnly ? tag(c.reps.length + ' 款达标', kind) : resultLabel(c, reason, kind))
          : v.note
            ? '<span class="opener">' + tag(reason, kind) + '<small>' + esc(v.note) + '</small></span>'
            : tag(reason, kind);
      const action = ask && (reco || availableLevels(q).length) ? compareButton(result, 'openCase') :
        summaryOnly || (!ask && publicEntry) ? '<span class="openCase">' + result + '</span>' :
          btn('scene', result + ico('arrow', 13), 'openCase', d.id, 'data-goal="' + goal + '" aria-label="' +
            rowLabel(q) + ' ' + reason + (ask ? ' 查看方案对照' : ' 查看承载核对') + '" title="' + esc(step) + '"');
      const tail = tailWarning(v.measured,c.L);
      const comparison = !ask && c.chosen.comparison
        ? '<small class="adviceCompare">'+esc(c.chosen.comparison)+'</small>'
        : personal && !ask && c.chosen.publishedChoice ? '<small class="adviceCompare">采用管理员建议</small>' : '';
      return (
        fixed + contextCell(q, v) +
        (two ? '<td class="glabel">' + tag(intentName(goal), goal === 'fast' ? 'teal' : 'blue') + '</td>' : '') +
        peak +
        num +
        test +
        config('bmodel', v.model) +
        config('bcard', v.device) +
        `<td class="baction${!ask && publicEntry ? ' staticResult' : ''}">${action}${comparison}${tail ? '<small class="tailRisk">'+esc(tail)+'</small>' : ''}</td>`
      );
    }

    function renderBody(rows) {
      let html = '';
      for (const level of pack(rows, (r) => r.d.a)) {
        const d = level[0].d;
        html += '<tbody class="domain d-' + d.a + '">';
        if (book.collapsed.has(d.a)) {
          html += '<tr class="compressed">' + foldSummary(level, 1) + '</tr></tbody>';
          continue;
        }
        const sub = pack(level, (r) => r.d.b),
          n = sub.reduce((z, ls) => z + (book.collapsed.has(ls[0].d.b) ? 1 : ls.length), 0);
        let first = true;
        for (const ls of sub) {
          const b = ls[0].d,
            closed = book.collapsed.has(b.b);
          const aCell = first
            ? `<th class="tier1" scope="rowgroup" rowspan="${n}">${layerButton(d.a, d.A, false)}${summaryOnly ? '' : btn('addScene', ico('plus', 12) + '新增', 'groupAdd', d.a, 'aria-label="在' + esc(d.A) + '下新增场景"')}</th>`
            : '';
          first = false;
          if (closed) {
            html += '<tr class="compressed">' + aCell + foldSummary(ls, 2) + '</tr>';
            continue;
          }
          let newB = true;
          for (const tasks of pack(ls, (r) => r.d.id)) {
            tasks.forEach((r, index) => {
              const headers = newB
                ? aCell +
                  `<th class="tier2" scope="rowgroup" rowspan="${ls.length}">${layerButton(b.b, b.B, false)}</th>`
                : '';
              html += `<tr class="sceneLine ${index ? 'twin' : ''} ${r.state === 'fail' ? 'notPass' : ''} ${book.last === r.d.id && book.adjustments[r.d.id] ? 'recent' : ''}" ${openAttr(r)}>${headers}${matrixRow(r, index === 0 ? tasks.length : 0)}</tr>`;
              newB = false;
            });
          }
        }
        html += '</tbody>';
      }
      return html;
    }

    const smallDesktop = matchMedia('(min-width:731px) and (max-width:1215px)');
    const mediumSupply = matchMedia('(min-width:1216px) and (max-width:1439px)');
    // The browser distributes spare width between columns in the compact table.
    // The first three widths determine the left edges of all four frozen columns.
    const sceneWidths = new ResizeObserver(([entry]) => {
      const table = entry.target.closest('table');
      if (!table?.isConnected) return;
      const [a, b, c] = Array.from(table.querySelectorAll('.h2 th:nth-child(-n+3)'),
        cell => cell.getBoundingClientRect().width);
      table.style.setProperty('--scene-left-2', a + 'px');
      table.style.setProperty('--scene-left-3', (a + b) + 'px');
      table.style.setProperty('--scene-left-4', (a + b + c) + 'px');
    });
    signal.addEventListener('abort', () => sceneWidths.disconnect(), { once: true });

    // Native Tab scrolling counts controls underneath sticky headers and columns as visible.
    $('matrix').addEventListener('focusin', ({ target, currentTarget: matrix }) => {
      if (!target.matches(':focus-visible') || !target.closest('tbody,thead')) return;
      const group = matrix.querySelector('.h1 th');
      if (!group?.offsetWidth) return; // The mobile cards have no frozen header.
      const box = target.getBoundingClientRect();
      const top = matrix.querySelector('.h2 th').getBoundingClientRect().bottom + 4;
      if (target.closest('tbody') && box.top < top) matrix.scrollTop -= Math.ceil(top - box.top);
      if (target.closest('.tier1, .tier2, .tier3, .noteCell') || matrix.scrollWidth <= matrix.clientWidth) return;
      const left = group.getBoundingClientRect().right + 4;
      const right = matrix.getBoundingClientRect().left + matrix.clientLeft + matrix.clientWidth - 4;
      if (box.left < left) matrix.scrollLeft -= Math.ceil(left - box.left);
      else if (box.right > right) matrix.scrollLeft += Math.ceil(box.right - right);
    }, { signal });

    function sizeBoard(table) {
      // Only metric columns are variable. Keep the frozen pane at its existing size.
      const width = boardMetricList().reduce((sum,col)=>sum+col.width,0);
      table.style.setProperty('--board-metrics',width+'px');
    }
    function fitMatrix(root) {
      const t = root.querySelector('.big');
      const supply = !boardAsk();
      const compact = smallDesktop.matches || (supply && mediumSupply.matches);
      if (!t) return;
      sizeBoard(t);
      if (!compact) return;
      t.classList.add('condensed5');
      // Only the supply view omits the two configuration columns. Keep the scene group intact.
      if (!supply) return;
      const head1 = t.querySelector('.h1'),
        head2 = t.querySelector('.h2');
      head1.cells[3].remove();
      head2.lastElementChild.remove();
      head2.lastElementChild.remove();
      t.querySelectorAll('col.cardcol,col.modelcol,td.bmodel,td.bcard').forEach((el) => el.remove());
      t.querySelectorAll('.shortsum').forEach((td) => (td.colSpan -= 2));
    }
    for (const query of [smallDesktop, mediumSupply]) {
      query.addEventListener('change', () => {
        if (isLive() && $('foldAll')) drawRows(true);
      }, { signal });
    }

    function drawRows(keep = false, columnsOnly = false) {
      const m = $('matrix'),
        y = m.scrollTop,
        x = m.scrollLeft;
      if (!columnsOnly) rendered = visibleRows();
      boardMetrics = boardMetricList();

      $('foldAll').innerHTML = book.collapsed.size ? ico('down', 14) + '展开全部' : ico('arrow', 14) + '收起全部';
      $('foldAll').disabled = !rendered.length;
      for (const action of ['exportBook','exportBoardCols'])
        $('boardtools').querySelector('[data-act="'+action+'"]').disabled = !rendered.length;
      m.innerHTML = rendered.length
        ? `<table class="big ${boardAsk() ? '' : book.policy.estimate ? 'supply estOn' : 'supply'} ${bookGoal() === 'both' ? 'twins' : ''}" aria-label="三级业务场景、负载、测试数据与建议配置">${headOfBook()}${renderBody(rendered)}</table>`
        : `<div class="empty"><div class="emptyIcon">${ico('search', 24)}</div><h3>当前筛选没有匹配的场景</h3><p>可用场景名、模型名或输入输出长度检索。</p>${btn('clearSearch', '清除筛选', 'plain')}</div>`;
      sceneWidths.disconnect();
      fitMatrix(m);
      m.querySelectorAll('.h2 th:nth-child(-n+3)').forEach(cell => sceneWidths.observe(cell));
      if (keep) {
        m.scrollLeft = x;
        m.scrollTop = y;
      } else {
        m.scrollTop = 0;
        m.scrollLeft = 0;
      }

      $('rowHint').textContent = summaryOnly
        ? boardAsk() ? '选择目标并发，点击模型对比同档达标配置。' : '无建议时展示实测参考档，最高达标并发不代表持续承载上限。'
        : '点击三级场景查看' + (boardAsk() ? '方案对照' : '承载核对') + '，点击描述可编辑';
      const distinct = uniq(rendered.map((r) => r.d.id)).length;
      const counts = ['hit', 'fail', 'gap', 'review'].map((k, i) => [
        k,
        ['有建议', '未通过', '待补测', '待核对'][i],
        rendered.filter((r) => r.state === k).length,
      ]);
      $('count').innerHTML =
        '<b>' +
        distinct +
        ' 个场景' +
        (bookGoal() === 'both' ? ' · ' + rendered.length + ' 项' : '') +
        '</b>' +
        counts
          .filter((a) => a[2])
          .map(([k, l, n]) => '<span class="count_' + k + '">' + l + ' ' + n + '</span>')
          .join('');

      $('caption').innerHTML =
        '<span>' +
        ico('info', 14) +
        ' 仅供初筛。' +
        esc(localMsg()) +
        '。</span><span class="bottomActions">' +
        (summaryOnly ? '' : link('source', '数据说明')) +
        '</span>';
    }
    function drawBoard(keep = false) {
      if (lockedRestore || signal.aborted) return;
      controls();
      persist();
      updateMessage();
      drawRows(keep);
      if (!summaryOnly && $('work').hidden) syncContext();
    }
    function syncContext() {
      mode = book.method;
      const x = boardAsk() ? activeDemandRow() : null,
        d = x ? x.d : findScene(book.last) || scenes[0];
      states[mode] = defaultFor(d, mode, x ? x.goal : bookGoals()[0]);
      ctx = calculate(st());
    }

    const limitStamp = (v) => v.revision
      ? `公网门限 v${v.revision} · ${createdTime9(v.publishedAt)} 更新`
      : '公网门限 · 系统默认';
    function freshLimits() {
      if (!published) return true;
      try {
        const latest = LAB_SHARED.sceneLimits();
        const nextAdvice = LAB_SHARED.sceneAdvice();
        if (latest.revision === published.revision && latest.versionId === published.versionId &&
            advice.revision === nextAdvice.revision && advice.versionId === nextAdvice.versionId) return true;
        render();
        toast('公网门限或建议并发已更新，请核对新的选型结果后再导出。');
      } catch {
        notify('暂时无法核对公网门限或建议并发，请检查连接后重试。');
      }
      return false;
    }
    function limitPanel() {
      if (!published) return '';
      const history = canPublishLimits && published.revision
        ? `<details><summary>发布记录与回退</summary>${published.history.map((v, i) =>
            `<div class="limitVersion"><div><b>${v.revision ? 'v' + v.revision : '系统默认'}${i ? '' : ' · 当前'}</b>
              ${v.publishedAt ? esc(createdTime9(v.publishedAt) + ' · ' + v.actor) : ''}
              ${v.restoredFrom != null ? ' · 回退自 v' + v.restoredFrom : ''}<br>${esc(limitsText(v.limits))}</div>
              ${i ? link('reviewRollback', '回退', String(v.revision)) : ''}</div>`
          ).join('')}</details>` : '';
      return `<section class="limitPanel"><div class="limitVersion"><b>${esc(limitStamp(published))}</b>
        ${link('fillLimits', '填入公网值')}</div>${esc(limitsText(published.limits))}${history}</section>`;
    }
    const settingsFooter = () => (personal ? btn('trialReset','恢复默认','link') : '') +
      btn('close', '取消', 'plain') +
      btn('applySettings', '应用到全表', canPublishLimits ? 'plain' : 'primary') +
      (canPublishLimits ? btn('reviewLimits', '发布到公网', 'primary') : '');
    let pendingLimits;
    function reviewLimits(source) {
      if (!canPublishLimits || !$('limitFields')) return;
      const rollback = source !== undefined;
      const target = rollback && published.history.find((v) => v.revision === source);
      const next = rollback ? target?.limits : limitsOf(boardPolicyDraft());
      if (!next) return;
      for (const k of limitKeys) {
        if (!Number.isFinite(next[k]) || next[k] <= 0 || next[k] > 1e7) {
          $('limitError').textContent = '四项门限均需大于 0 且不超过 10,000,000。';
          $('z' + k).focus();
          return;
        }
      }
      if (sameLimits(next, published.limits)) {
        $('limitError').textContent = '与当前公网门限一致，无需重复发布。';
        $('limitError').scrollIntoView({ block: 'nearest' });
        return;
      }
      pendingLimits = {
        revision: published.revision,
        versionId: published.versionId,
        ...(rollback ? { restoreFrom: source, restoreVersionId: target.versionId } : { limits: next }),
      };
      const title = rollback ? (source ? '回退到 v' + source : '恢复系统默认门限') : '发布到公网';
      $('limitFields').hidden = true;
      $('limitReview').hidden = false;
      $('limitReview').innerHTML = `<h3>${title}</h3><p>所有公网用户刷新后，两种推荐方式和导出结果都将使用以下门限。</p>
        <table class="limitCompare"><thead><tr><th>性能目标</th><th>当前公网</th><th>本次生效</th></tr></thead><tbody>
        ${['fast', 'bulk'].map(g => `<tr><th>${intentName(g)}</th><td>${capLimit(published.limits, g)}</td>
          <td>${capLimit(next, g)}</td></tr>`).join('')}</tbody></table>
        <p>每组依次为 TTFT 和 TPOT。仅更新四项门限及各自的统计口径，其他未应用的设置不会保存。已有测试结果和基线保持不变。</p>
        <div id="limitFailure" role="alert" class="red"></div>`;
      $('drawerfoot').innerHTML = btn('cancelLimits', '返回设置', 'plain') +
        btn('commitLimits', rollback ? '确认回退' : '确认发布', 'primary');
      $('drawerbody').scrollTop = 0;
      $('drawer').focus();
    }
    function commitLimits() {
      if (!canPublishLimits || !pendingLimits || !$('limitFailure')) return;
      try {
        published = LAB_SHARED.sceneLimits(pendingLimits);
      } catch (err) {
        $('limitFailure').textContent = err.code === 'REVISION_STALE'
          ? '公网门限或历史记录已变更，可能有其他管理员操作或备份恢复。本次未保存，请刷新后重新核对。' : err.message;
        return;
      }
      pendingLimits = null;
      Object.assign(book.policy, activeLimits());
      closeD();
      drawBoard();
      notify('已发布公网门限 v' + published.revision + '，公网用户刷新后生效。');
    }
    function settings(focusOnline = false, reset = false) {
      if (summaryOnly && !personal) return;
      pendingLimits = null;
      // Reset is a draft until Apply. Keep the selected hardware and the independent table layout.
      settingDraft = reset ? {...baseFilters(),conf:book.policy.conf} : {...book.policy};
      const p = settingDraft,
        ask = boardAsk();
      const lim = (k, l, u) => field(l, input('z' + k, l, p[k], u, 'min="0"'));
      const menu = (k, l, values) => field(l, select('z' + k, l, values, p[k]));
      const target = (g,k,label,u) => {
        const name=g+k, choices=[['p90','P90'],['avg','平均']];
        return field('<span class="statLabel">'+label+' '+select('z'+name+'Stat', intentName(g)+label+'统计口径',
          choices,p[name+'Stat'],'latencyStat')+' ≤</span>', input('z'+name,intentName(g)+label+'上限',p[name],u,'min="0"'));
      };
      const dual = (g, kind) => '<div class="gtrow">'+tag(intentName(g),kind)+
        target(g,'F','首字 TTFT','s')+target(g,'P','逐字 TPOT','ms')+'</div>';
      const m = (k, l, a) => menu(k, l, [['*', '不限']].concat(a));
      const scopes = ask
        ? m('model', '模型', values('model')) +
          m('path', '路径', values('path')) +
          m('ver', '软件版本', values('ver')) +
          m(
            'budget',
            '卡数上限',
            values('cards').map((v) => [v, v + ' 卡'])
          ) +
          m('pd', '部署形态', uniq(configs.map(topo))) +
          menu('ranking', '候选优先级', [
            ['balanced', '随性能模式排序'],
            ['cards', '少用卡优先'],
            ['eff', '单卡效率优先'],
          ])
        : '<div class="span2">' +
          menu(
            'conf',
            '已部署的配置',
            configs.map((r, i) => [i, configName(r)])
          ) +
          '</div>' +
          '<div class="span2">' +
          menu(
            'reserve',
            '时延余量',
            [0, 5, 10, 15, 20, 25].map((v) => [v, v + '%'])
          ) +
          '</div>';
      openD(
        personal ? '选型设置' : '全表设置',
        `<div id="limitReview" hidden></div><div id="limitFields">${limitPanel()}
 <p>${canPublishLimits ? '“应用到全表”仅供本地试算。“发布到公网”只更新两档时延门限及其统计口径。' :
          personal ? (reset ? '已填入默认条件，点击“应用到全表”生效。' : '仅在当前标签页试算。性能目标和拐点规则对两个页签生效，不改变管理员发布的门限与建议。') :
          '性能目标和拐点规则对两种推荐方式同时生效。负载和并发可逐行调整。'}</p>
 <div class="spread"><h3>性能目标</h3><div class="cluster">${link('allStats','全部 P90','p90')}${link('allStats','全部平均','avg')}</div></div><div id="limitError" role="alert" class="red"></div>
 ${dual('fast', 'teal')}${dual('bulk', 'blue')}<div class="gtrow alone">${lim('min', '最低输出吞吐，填 0 表示不限', 'Token/s')}</div>
 ${kSettings(p)}
 <h3>${ask ? '候选配置范围' : '已部署资源'}</h3><div class="setgrid">${scopes}</div>
  ${ask ? '<p class="note">默认评估全部匹配组。跨组结果需按相同条件复测。</p>' : onlineSetting(p)}<div id="setErr" role="alert" class="red"></div></div>`,
        settingsFooter(), false, 'settings'
      );
      kSync(true);
      if (!ask && focusOnline) {
        $('zestimate').focus({ preventScroll: true });
        $('drawerbody').scrollTop = $('drawerbody').scrollHeight;
      }
    }
    function applySettings() {
      if (!settingDraft || (summaryOnly && (!personal || !isLive() || !lcFresh() || !freshLimits()))) return;
      const p = boardPolicyDraft();
      // Keep the draft strategy while switching rules. Reset it only when applying an explicit opt-out.
      if (!kneeOn(p)) p.kMode = 'prefer';
      if (kneeValidate(p)) {
        kSync();
        root.querySelector('.kEdit [aria-invalid=true]')?.focus();
        return;
      }
      if (!boardAsk() && p.estimate && shareIssue(p.share)) {
        syncOnline();
        $('zshare').focus();
        return;
      }

      const err = validate({ ...base('supply'), ...p, estimate: true });
      if (err) {
        $('setErr').textContent = err;
        return;
      }
      if (personal) {
        if (!validTrialPolicy(p)) { $('setErr').textContent='请确认选型条件和当前可用资源。'; return; }
        selectedConfigs.clear();
        storeError = '';
      }
      book.policy = p;
      closeD();
      drawBoard();
      notify(personal ? '已按当前条件重新匹配，仅本标签页生效。' : '已按全表设置重新匹配。');
    }

    function bookHeaders() {
      const fields = ['一级场景', '二级场景', '三级场景', '场景描述', '输入 / 输出（Token）· 公共前缀'];
      if (bookGoal() === 'both') fields.push('模式');
      return fields.concat([
        boardAsk() ? '目标并发' : '建议并发',
        '输出吞吐（Token/s）',
        'TTFT ' + columnStat(book.policy,bookGoals(),'F') + '（s）',
        'TPOT ' + columnStat(book.policy,bookGoals(),'P') + '（ms）',
        '模型 / 版本',
        '卡型 / PD',
        ...(boardAsk() ? [] : ['最高实测达标并发', '指标对应并发']),
        '可复用上下文', '实测前缀数量 G', 'TTFT 统计口径','TPOT 统计口径','TTFT 门限 s','TPOT 门限 ms','初筛结果',
      ]);
    }
    function exportBook(visible = false) {
      if (!rendered.length) return;
      const h = bookHeaders(),
        cells = rendered.map(sceneCells), data = cells.map(cell=>cell.rows);
      if (visible) {
        const metrics = boardMetricList(), offset = bookGoal() === 'both' ? 7 : 6;
        const headers = metrics.map(boardMetricTitle);
        const context = ['判定来源','最低输出吞吐（Token/s）','时延余量（%）','拐点规则','在线估算占比（%）'];
        h.splice(offset,3,...headers);
        h.push(...context);
        for (const [i,x] of rendered.entries()) {
          const measured = cells[i].measured, p = book.policy;
          data[i].splice(offset,3,...metrics.map(col=>boardValue(measured,col,x.c.L) ?? '—'));
          const source = !x.ask && x.c.chosen.publishedChoice
            ? '采用管理员建议 v'+advice.revision+' · '+limitFileTag(p) : limitFileTag(p);
          data[i].push(source,p.min,x.ask?0:p.reserve,kneeOn(p)?kneeMode(p)+' · '+kRule(p):'关闭',
            !x.ask && p.estimate ? p.share : '—');
        }
      }
      const scene = boardAsk() ? '按需求选配置' : '按资源查承载';
      const tier = bookGoal() === 'both' ? '两种对照' : intentName(bookGoal());
      const trend = !boardAsk() && rendered.some((x) => x.c.chosen.trendOnly && x.c.chosen.suggested);
      const name = ['Performance_LAB', visible ? '业务场景表_当前列' : '业务场景表', scene, tier, trend ? '仅供趋势参考' : '选型初筛',
        limitFileTag(book.policy), ...(advice?.revision ? ['建议v' + advice.revision + '-' + advice.versionId] : [])].join('_');
      if (!downloadFile(name + '.csv', [h, ...data].map((a) => a.map(exportValue).join(',')).join('\r\n'), 'text/csv', 'book')) return;
      notify(
        '已导出 ' +
          data.length +
          ' 行、' +
          h.length +
          ' 列，含筛选范围内的折叠场景。' +
          (trend ? '建议并发仅供趋势参考。' : '')
      );
    }

    function boardClick(a, v, g) {
      switch (a) {
        case 'bookMode':
          if (['alternates', 'cross'].includes(book.filter)) book.filter = 'all';
          book.method = v;
          book.collapsed.clear();
          drawBoard();
          return;
        case 'bGoal':
          book[book.method + 'Goal'] = v;
          if (v !== 'both') book.lastGoal = v;
          book.collapsed.clear();
          drawBoard();
          return;
        case 'scene':
          openScene(v, g);
          return;
        case 'taxonomy':
          taxonomy();
          return;
        case 'single':
          closeD();
          book.keyword = findScene(v).name;
          book.collapsed.clear();
          book.filter = 'all';
          drawBoard();
          return;
        case 'settings':
          settings(v === 'online');
          return;
        case 'refSettings':
          referenceSettings();
          return;
        case 'applyRef':
          applyReference();
          return;
        case 'checkTrial':
          decisionTrial();
          return;
        case 'trialReset':
          if (personal && settingDraft && freshLimits()) settings(false,true);
          return;
        case 'applySettings':
          applySettings();
          return;
        case 'boardColumns': columnSettings(true); return;
        case 'exportBoardCols': exportBook(true); return;
        case 'columns': columnSettings(); return;
        case 'exportCols': exportVisibleColumns(); return;
        case 'saveCols':
          if (!draftColumns?.ids.length) return;
          if (editingBoard) saveBoardColumns(draftColumns);
          else saveColumns(draftColumns);
          closeD();
          showColumns(editingBoard);
          return;
        case 'columnPreset':
          if (editingBoard && v==='custom') {
            $('findMetric').value='';
            if (customBoard) draftColumns={ids:[...customBoard.ids],widths:{...customBoard.widths}};
            $('findMetric').focus();
          } else if (Object.hasOwn(currentViews(),v)) draftColumns.ids=currentViews()[v][1].split(' ');
          paintColumnChoices();
          return;
        case 'columnUp':
        case 'columnDown':
          moveColumn(draftColumns.ids,v,draftColumns.ids.indexOf(v)+(a==='columnUp'?-1:1));
          paintColumnChoices();
          return;
        case 'resetCols':
          draftColumns=editingBoard ? {ids:boardDefault(),widths:{}} : defaultColumns();
          $('findMetric').value='';
          paintColumnChoices();
          return;
        case 'allStats':
          if (!['p90','avg'].includes(v)) return;
          for (const key of statKeys) $('z' + key).value = v;
          kSync(true);
          return;
        case 'fillLimits':
          for (const key of allLimits) $('z' + key).value = activeLimits()[key];
          $('limitError').textContent = '';
          kSync(true);
          return;
        case 'reviewLimits':
          reviewLimits();
          return;
        case 'reviewRollback':
          reviewLimits(Number(v));
          return;
        case 'cancelLimits':
          pendingLimits = null;
          $('limitReview').hidden = true;
          $('limitFields').hidden = false;
          $('drawerfoot').innerHTML = settingsFooter();
          $('drawer').focus();
          return;
        case 'commitLimits':
          commitLimits();
          return;
        case 'exportBook':
          exportBook();
          return;
        case 'fold':
          if (book.collapsed.has(v)) {
            book.collapsed.delete(v);
            for (const d of scenes.filter((d) => d.a === v)) book.collapsed.delete(d.b);
          } else book.collapsed.add(v);
          drawRows(true);
          return;
        case 'foldAll':
          book.collapsed = book.collapsed.size ? new Set() : new Set(scenes.map((d) => d.a));
          drawRows();
          return;
        case 'clearSearch':
          book.filter = 'all';
          book.keyword = '';
          book.collapsed.clear();
          drawBoard();
          return;
        case 'resetBoard':
          if (
            Object.keys(book.adjustments).length ||
            Object.keys(book.picks).length ||
            manualSaved.size ||
            JSON.stringify(book.policy) !== JSON.stringify(baseFilters())
          )
            openD(
              '重置业务场景表',
              '<p>将重置客户限制、时延门限、拐点规则、预留比例、负载调整、采样选择、' + manualLabel + '的建议并发和全表筛选。自定义场景和已编辑的描述会保留。</p>',
              btn('close', '取消', 'plain') + btn('confirmReset', '恢复默认', 'primary')
            );
          else resetBoard();
          return;
        case 'confirmReset':
          closeD();
          resetBoard();
          return;
        case 'deskClose':
          closeScene();
          return;
        case 'deskApply':
          saveScene();
          return;
        case 'deskReset':
          resetScene();
          return;
        case 'backBook':
          closeD();
          closeScene();
          return;
        default:
          return false;
      }
    }
    function resetBoard() {
      clearChoices();
      manualSaved.clear();
      manualDraft.clear();
      const method = book.method;
      book = blankBook();
      book.method = method;
      persist();
      drawBoard();
      notify('已重置负载和筛选，保留自定义场景和描述。');
    }
    function boardChange(el) {
      if (el.id === 'bStatus') {
        book.filter = el.value;
        book.collapsed.clear();
        drawRows();
        return true;
      }
      if (el.id === 'bConf' || el.id === 'bReserve') {
        book.policy[el.id === 'bConf' ? 'conf' : 'reserve'] = Number(el.value);
        drawBoard();
        return true;
      }
      return false;
    }

    function openScene(id, g, seed) {
      if (summaryOnly) return;
      manualDraft.clear();
      const d = findScene(id);
      if (!d || !isLive() || !configs.length) return;
      if ($('work').hidden) returnFocus = root.activeElement;
      closeD();
      currentScene = d;
      book.last = id;
      book.lastGoal = g || bookGoals()[0];
      if (book.method === 'supply') {
        book.supplyFocus = d.id;
        book.lastSupplyGoal = book.lastGoal;
      }
      mode = seed ? seed.mode : book.method;
      states[mode] = seed || defaultFor(d, mode, g || bookGoals()[0]);
      st().sceneId = id;
      $('work').hidden = false;
      workspace.classList.add('working');
      drawScene();
    }
    function drawScene() {
      st().sceneId = currentScene.id;
      $('workscroll').scrollTop = 0;
      refresh();
      $('desk').focus();
    }
    function closeScene() {
      manualDraft.clear();
      closeD();
      $('work').hidden = true;
      workspace.classList.remove('working');
      currentScene = null;
      syncContext();
      if (returnFocus && root.contains(returnFocus) && returnFocus.focus)
        returnFocus.focus({ preventScroll: true });
      returnFocus = null;
    }
    function resetScene() {
      manualDraft.clear();
      const d = currentScene,
        s = st(),
        fresh = defaultFor(d, s.mode, s.mode === 'ask' ? s.goal : s.chartGoal);
      Object.assign(fresh, {
        i: d.i,
        o: d.o,
        p: d.p,
        c: d.c,
        byUsers: false,
        people: d.c * 5,
        series: '',
        g: '*',
        requireG: '*',
        requireR: '*',
        selected: null,
        share: s.mode === 'ask' ? 20 : book.policy.share,
      });
      states[mode] = fresh;
      drawScene();
    }
    function saveScene() {
      const s = st(),
        d = currentScene;
      if (!ctx || !d || summaryOnly || validate(s) || !isLive() || !lcFresh()) return;
      if (s.mode === 'supply')
        for (const [key, value] of manualDraft) {
          // Both goals can be edited during a single visit, each with its own G filter.
          const parts = JSON.parse(key);
          const keyState = { ...s, contextMode: contextRows.get(rowKey(d, parts[7])) || globalContext };
          const slice = keyState.contextMode === s.contextMode ? ctx : automaticResult(keyState);
          if (manualKey(keyState, slice, parts[7]) !== key) continue;
          if (value) manualSaved.set(key, value);
          else manualSaved.delete(key);
        }
      const raw = { ...(book.adjustments[d.id] || {}) };
      applyKeys(raw, s, ['i', 'o', 'p']);
      if (s.mode === 'ask') {
        targets.delete(rowKey(d, s.goal));
        // Existing preferences stored just one target. Keep it for the untouched goal.
        const otherGoal = s.goal === 'fast' ? 'bulk' : 'fast';
        if (raw.otherDemand?.goal !== otherGoal) {
          raw.otherDemand = applyKeys({ goal: otherGoal, c: d.c, byUsers: false },
            raw, ['c', 'byUsers', 'people', 'share']);
        }
        raw.c = req(s);
        raw.byUsers = s.byUsers;
        if (s.byUsers) applyKeys(raw, s, ['people', 'share']);
        else {
          delete raw.people;
          delete raw.share;
        }
      }
      if (raw.otherDemand && !raw.otherDemand.byUsers && !raw.byUsers && raw.otherDemand.c === raw.c)
        delete raw.otherDemand;
      if (!raw.otherDemand && raw.i === d.i && raw.o === d.o && raw.p === d.p && (!raw.c || raw.c === d.c) && !raw.byUsers)
        delete book.adjustments[d.id];
      else book.adjustments[d.id] = raw;
      const k = seriesKey(d, s);
      if (s.series || s.g !== '*' || hasLocks(s)) book.picks[k] = locksOf(s);
      else delete book.picks[k];
      const goal = s.mode === 'ask' ? s.goal : s.chartGoal;
      const changing = book.method !== s.mode;
      book.method = s.mode;
      book.last = d.id;
      book.lastGoal = goal;
      if (s.mode === 'supply') {
        book.policy.conf = s.conf;
        book.supplyFocus = d.id;
        book.lastSupplyGoal = goal;
      }
      if (bookGoal() !== 'both') book[book.method + 'Goal'] = goal;
      if (changing) {
        book.filter = 'all';
        book.keyword = '';
      }
      book.collapsed.delete(d.a);
      book.collapsed.delete(d.b);
      persist();
      closeScene();
      drawBoard(true);
      const el = $('matrix').querySelector('[data-scene="' + d.id + '"][data-goal="' + goal + '"]');
      if (el) {
        const bm = $('matrix').getBoundingClientRect(),
          br = el.getBoundingClientRect();
        if (br.top < bm.top + 78 || br.bottom > bm.bottom) $('matrix').scrollTop += br.top - bm.top - 84;
        el.classList.add('focusFlash');
        notify('已更新「' + d.name + '」并重新匹配。');
      } else notify('已保存该行条件。当前筛选未包含本行。');
    }
    function buildTabs() {
      const s = st(),
        d = currentScene,
        ask = mode === 'ask',
        switching = book.method !== mode;
      $('deskhead').innerHTML =
        '<div><span>' +
        esc(d.A) +
        '　/　' +
        esc(d.B) +
        '　/　' +
        cnMode() +
        '</span><h2 id="scTitle">' +
        esc(d.name) +
        '</h2></div><div class="cluster">' +
        aiEntry +
        (d.custom ? btn('manageTask', ico('pen', 14) + '编辑场景', 'plain', d.id) : '') +
        btn('deskReset', ico('reset', 14) + '默认负载', 'flat') +
        btn('deskClose', ico('close', 20), 'bare', '', 'aria-label="关闭本行"') +
        '</div>';
      $('sceneHelp').innerHTML =
        '<b>场景描述</b>　' +
        fullText(d.note || '未填写') +
        '　' +
        link('noteEdit', ico('pen', 13) + ' 编辑描述', d.id);
      const goals = ask
        ? seg(
            'goal',
            [
              ['fast', '低时延'],
              ['bulk', '高吞吐'],
            ],
            s.goal,
            'slim'
          )
        : '';
      $('tabs').innerHTML =
        '<div class="deskstrip"><b>本行负载</b>' +
        goals +
        '<span>' +
        (ask
          ? metricLabel('f',s) + ' ≤ ' + s[s.goal + 'F'] + ' s　' + metricLabel('t',s) + ' ≤ ' + s[s.goal + 'P'] + ' ms'
          : '低时延 ' + capLimit(s, 'fast') + '　高吞吐 ' + capLimit(s, 'bulk')) +
        (s.min ? '　最低输出 ' + s.min + ' Token/s' : '') +
        '</span></div>';
      $('tools').innerHTML =
        btn('export', ico('download', 14) + '导出明细', 'plain') +
        btn('deskClose', '取消', 'plain') +
        btn('deskApply', sceneApplyLabel(), 'primary');
      $('applyhint').textContent = switching
        ? ask
          ? '切回按需求选配置，应用本行并发和负载。'
          : '按此配置查询全表承载，同时应用本行负载。'
        : (ask ? '仅更新本行的负载与采样条件。' : '点击「更新本行」保存负载、采样条件及并发选择。') +
          localMsg() +
          '。';
    }
    function queryForm() {
      const s = st(),
        ask = mode === 'ask',
        conf = configs[s.conf],
        p = book.policy;
      const env = ask
        ? [p.model, p.path, p.ver, p.budget === '*' ? '*' : p.budget + ' 卡以内', p.pd]
            .filter((a) => a !== '*')
            .join(' · ')
        : configName(conf) +
          (conf?.quant && copies.get(compactConfig(conf)) === 1 ? ' · ' + conf.quant : '') +
          (s.reserve ? ' · 预留 ' + s.reserve + '%' : '');
      const people =
        ask && s.byUsers
          ? `<div class="userline">${ico('users', 16)}${'<label>同时请求占比 ' + input('share', '同时请求占比', s.share, '%', 'min="0" max="100"') + '</label>'}<span id="convert">${esc(convertMsg(s))}</span></div>`
          : '';
      return `<div class="fields">${env ? '<div class="environment">' + esc(env) + '</div>' : ''}<div class="qgrid ${ask ? 'loads' : 'three'}">${workloadFields(s)}${ask ? needFields(s) : ''}</div>${people}</div>`;
    }
    function sceneFromPoint(r, key, g) {
      const d = currentScene || findScene(book.last),
        goal = g || (st().mode === 'ask' ? st().goal : st().chartGoal),
        fresh = defaultFor(d, key, goal);
      Object.assign(fresh, {
        i: r.i,
        o: r.o,
        p: r.p,
        selected: null,
        c: r.c,
        byUsers: false,
        series: testKey(r, key),
        g: key === 'supply' && (st().requireG !== '*' || st().series) ? String(r.g) : '*',
      });
      if (key === 'supply') {
        fresh.conf = ident(r);
      } else {
        fresh.requireG = fresh.requireR = '*';
      }
      openScene(d.id, goal, fresh);
    }
    function toCatalog(id) {
      closeD();
      if (!$('work').hidden) closeScene();
      book.method = 'supply';
      book.policy.conf = Number(id);
      book.collapsed.clear();
      book.keyword = '';
      book.filter = 'all';
      drawBoard();
      notify('已按所选资源匹配全部任务。');
    }
    function navContext(a) {
      if ($('work').hidden) {
        const x = boardAsk() ? activeDemandRow() : activeSupplyRow();
        if (!x) {
          notify('当前没有可查看的任务。');
          return;
        }
        openScene(x.d.id, x.goal);
      }
      if (a === 'analysis') inspectChart();
      else comparison();
    }
    function sceneKeys(e) {
      if ($('work').hidden || !$('modal').hidden) return false;
      if (e.key === 'Escape') {
        e.preventDefault();
        closeScene();
        return true;
      }
      if (e.key === 'Tab') {
        const list = Array.from(
            $('desk').querySelectorAll('button:not([disabled]), select, input:not([disabled]), [tabindex="0"]')
          ).filter((el) => el.getClientRects().length),
          fst = list[0],
          last = list[list.length - 1];
        if (e.shiftKey && (root.activeElement === fst || root.activeElement === $('desk'))) {
          e.preventDefault();
          last.focus();
        } else if (!e.shiftKey && root.activeElement === last) {
          e.preventDefault();
          fst.focus();
        }
      }
      return false;
    }

    Object.assign(shapes, {
      plus: '<path d="M5 12h14M12 5v14"/>',
      pen: '<path d="M14 5l5 5M3 21l5.5-1.3L21 7.2a2.2 2.2 0 000-3.1L19.9 3a2.2 2.2 0 00-3.1 0L4.3 15.5zM13 21h8"/>',
      disk: '<path d="M4 3h13l4 4v14H3V3zM7 3v6h9V3M7 21v-8h10v8"/>',
    });
    const originalTasks = scenes.map((d) => ({ ...d }));
    const initialScenario = {
      id: 'repo',
      A: 'AI Coding',
      B: '代码维护',
      name: '全仓代码分析',
      note: '复用代码仓上下文，分析跨文件依赖与变更影响。',
      i: 131072,
      o: 1024,
      p: 0.9,
      c: 32,
    };
    const textNorm = (v) =>
      String(v || '')
        .trim()
        .replace(/\s+/g, ' ')
        .toLowerCase();
    const notesLimit = 500;
    let storeKey = '',
      storage = null,
      canKeep = false,
      nextN = 1,
      editSession = null;
    const nonempty = (v, n) => typeof v === 'string' && v.trim() && v.length <= n;
    const sameBranch = (u, v) => textNorm(u) === textNorm(v);
    const loadOk = (x) =>
      x &&
      [x.i, x.o, x.c].every((v) => Number.isSafeInteger(v) && v > 0) &&
      x.c <= 10000000 &&
      Number.isFinite(x.p) &&
      x.p >= 0 &&
      x.p <= 1;
    const summarize = (d) => ({
      id: d.id,
      A: d.A,
      B: d.B,
      name: d.name,
      note: d.note,
      i: d.i,
      o: d.o,
      p: d.p,
      c: d.c,
    });
    function insertTask(raw) {
      const existing = scenes.find((d) => sameBranch(d.A, raw.A));
      const peer = scenes.find((d) => sameBranch(d.A, raw.A) && sameBranch(d.B, raw.B));
      const item = {
        ...summarize(raw),
        custom: true,
        a: existing ? existing.a : 'cat_' + raw.id,
        b: peer ? peer.b : 'sub_' + raw.id,
        A: existing ? existing.A : raw.A,
        B: peer ? peer.B : raw.B,
        desc: existing ? existing.desc : '自定义业务领域',
      };
      let i = scenes.length;
      if (existing) {
        const list = scenes.filter((d) => (peer ? d.b === peer.b : d.a === existing.a));
        i = scenes.indexOf(list[list.length - 1]) + 1;
      }
      scenes.splice(i, 0, item);
      return item;
    }
    function rebuildTasks(custom, overrides = {}) {
      scenes.splice(
        0,
        scenes.length,
        ...originalTasks.map((d) => ({
          ...d,
          note: typeof overrides[d.id] === 'string' ? overrides[d.id].slice(0, notesLimit) : d.note,
        }))
      );
      for (const row of custom) {
        if (!loadOk(row) || !/^repo$|^usr[0-9]{1,14}$/.test(row.id) || findScene(row.id)) continue;
        if (
          !nonempty(row.A, 40) ||
          !nonempty(row.B, 40) ||
          !nonempty(row.name, 60) ||
          typeof row.note !== 'string'
        )
          continue;
        insertTask({ ...row, note: row.note.slice(0, notesLimit) });
      }
    }
    function sceneState() {
      const overrides = {};
      for (const d of originalTasks) {
        const row = findScene(d.id);
        if (row && row.note !== d.note) overrides[d.id] = row.note;
      }
      return {
        version: 12,
        dataId: DATA_ID,
        ruleId: RULE_ID,
        limitRevision: published?.revision,
        limitVersionId: published?.versionId,
        policy: policySnapshot(),
        method: book.method,
        askGoal: book.askGoal,
        supplyGoal: book.supplyGoal,
        lastGoal: book.lastGoal,
        supplyFocus: book.supplyFocus,
        lastSupplyGoal: book.lastSupplyGoal,
        last: book.last,
        custom: scenes.filter((x) => x.custom).map(summarize),
        notes: overrides,
        adjustments: book.adjustments,
        picks: book.picks,
        manual: Object.fromEntries(manualSaved),
      };
    }
    // Older preferences may contain a blank or stale concurrency from the hidden input.
    function restoredLoad(row) {
      if (!row?.byUsers) return row;
      if (
        row.byUsers !== true ||
        !Number.isSafeInteger(row.people) || row.people < 1 || row.people > 1e7 ||
        !Number.isFinite(row.share) || row.share <= 0 || row.share > 100
      ) return null;
      return { ...row, c: req(row) };
    }
    function restoreState(state) {
      const clean = state && state.version === 12 && Array.isArray(state.custom);
      rebuildTasks(clean ? state.custom : [initialScenario], (clean && state.notes) || {});
      book.adjustments = {};
      book.picks = {};
      manualSaved.clear();
      manualDraft.clear();
      if (!clean) return;
      const setups = new Set(configs.map(setup));
      for (const [key, choice] of Object.entries(state.manual || {})) {
        // Older preferences have no overrides. Discard invalid entries independently.
        let parts;
        try {
          parts = JSON.parse(key);
        } catch {
          continue;
        }
        if (!Array.isArray(parts) || !(parts.length === 8 || (parts.length === 9 && contextNames.has(parts[8]))) || !findScene(parts[0])) continue;
        if (
          !Number.isSafeInteger(choice?.c) ||
          choice.c < 1 ||
          !Number.isSafeInteger(choice.g) ||
          choice.g < 0
        )
          continue;
        if (!['fast', 'bulk'].includes(parts[7]) || !setups.has(parts[1])) continue;
        manualSaved.set(key, { c: choice.c, g: choice.g });
      }
      const q = state.policy,
        conf = configs.findIndex((r) => setup(r) === q.configKey);
      book.policy = { ...baseFilters(), ...q, conf };
      // Keep unrelated preferences and manual choices across a new publication.
      // Pre-publication preferences without an ID are only valid against the original defaults.
      if (published && ((publicEntry && published.revision > 0) ||
          (state.limitRevision ?? 0) !== published.revision ||
          (state.limitVersionId ?? 'default') !== published.versionId)) {
        Object.assign(book.policy, activeLimits());
      }
      delete book.policy.configKey;
      book.method = state.method;
      book.askGoal = state.askGoal;
      book.supplyGoal = state.supplyGoal;
      book.lastGoal = state.lastGoal;
      book.supplyFocus = state.supplyFocus;
      book.lastSupplyGoal = state.lastSupplyGoal;
      if (findScene(state.last)) book.last = state.last;
      for (const d of scenes) {
        const x = (state.adjustments || {})[d.id];
        if (!x) continue;
        const test = restoredLoad({ ...d, ...x });
        if (!loadOk(test)) continue;
        const adj = { i: test.i, o: test.o, p: test.p, c: test.c, byUsers: !!x.byUsers };
        if (adj.byUsers) {
          adj.share = x.share;
          adj.people = x.people;
        }
        if (x.otherDemand) {
          const other = restoredLoad(x.otherDemand);
          adj.otherDemand = applyKeys({}, other, ['goal', 'c', 'byUsers', 'people', 'share']);
        }
        book.adjustments[d.id] = adj;
      }
      for (const [k, v] of Object.entries(state.picks || {})) {
        if (
          !findScene(k.split('/')[0]) ||
          !k.includes('/') ||
          !v ||
          typeof v.series !== 'string' ||
          !/^([0-9./]+(\|[0-9.]+){1,2})?$/.test(v.series) ||
          !/^(\d+|\*)$/.test(String(v.g))
        )
          continue;
        book.picks[k] = {
          series: v.series,
          g: String(v.g),
          requireG: validLock(v.requireG, true),
          requireR: validLock(v.requireR, false),
        };
      }
    }

    function policySnapshot() {
      const { conf, ...v } = book.policy;
      return { ...v, configKey: configs[conf] ? setup(configs[conf]) : null };
    }
    function validateRestore(state) {
      if (
        !state ||
        state.version !== 12 ||
        state.dataId !== DATA_ID ||
        state.ruleId !== RULE_ID ||
        !Array.isArray(state.custom) ||
        !state.policy
      )
        return false;
      const x = state.policy;
      if (statKeys.some(k => k in x) && !statKeys.every(k => ['avg','p90'].includes(x[k]))) return false;
      if (kneeValidate(x)) return false;
      const conf = configs.findIndex((r) => setup(r) === x.configKey);
      if (
        conf < 0 ||
        !['ask', 'supply'].includes(state.method) ||
        ![state.askGoal, state.supplyGoal].every((t) => ['fast', 'bulk', 'both'].includes(t))
      )
        return false;
      if (
        !['balanced', 'cards', 'eff'].includes(x.ranking) ||
        ![0, 5, 10, 15, 20, 25].includes(x.reserve) ||
        typeof x.estimate !== 'boolean'
      )
        return false;
      for (const key of ['fastF', 'fastP', 'bulkF', 'bulkP', 'min', 'share'])
        if (!Number.isFinite(x[key])) return false;
      for (const key of ['model', 'ver', 'path', 'budget', 'pd']) {
        if (
          x[key] !== '*' &&
          !configs.some((r) => (key === 'budget' ? String(r.cards) : key === 'pd' ? topo(r) : r[key]) === x[key])
        )
          return false;
      }
      if (
        validate({ ...base('supply'), ...x, estimate: true }) ||
        !state.picks ||
        !state.adjustments ||
        !state.notes
      )
        return false;
      for (const a of Object.values(state.adjustments)) {
        // Supply-only adjustments inherit the scene's concurrency.
        if (!a || !loadOk(restoredLoad({ c: 1, ...a }))) return false;
        if (a.otherDemand && (!['fast', 'bulk'].includes(a.otherDemand.goal) ||
            !loadOk(restoredLoad({ ...a.otherDemand, i: a.i, o: a.o, p: a.p })))) return false;
      }
      for (const l of Object.values(state.picks))
        if (
          !l ||
          typeof l.series !== 'string' ||
          !/^([0-9./]+(\|[0-9.]+){1,2})?$/.test(l.series) ||
          !/^(\d+|\*)$/.test(String(l.g)) ||
          validLock(l.requireG, true) !== l.requireG ||
          validLock(l.requireR, false) !== l.requireR
        )
          return false;
      return true;
    }
    // Only named members persist trial conditions. Summary roles never read editor preferences.
    function startStore() {
      storeKey = ['performanceLAB.scene.v1', LAB_SHARED.mode || 'offline', location.pathname].join('.');
      restoreState(null);
      if (summaryOnly) { readTrial(); return; }
      let saved;
      try {
        storage = publicEntry ? sessionStorage : localStorage;
        lastStored = storage.getItem(storeKey) || '';
        canKeep = true;
      } catch {
        storage = null;
        return;
      }
      if (!lastStored) return;
      try {
        saved = JSON.parse(lastStored);
        if (!validateRestore(saved)) throw Error('条件变化');
        restoreState(saved);
        if (
          Object.keys(book.picks).length !== Object.keys(saved.picks).length ||
          Object.keys(book.adjustments).length !== Object.keys(saved.adjustments).length ||
          saved.custom.length !== scenes.filter((d) => d.custom).length
        )
          throw Error('条件变化');
      } catch {
        // Keep valid custom scenarios even when a selected configuration was withdrawn.
        book = blankBook();
        restoreState(null);
        if (Array.isArray(saved?.custom) && saved.custom.every((x) => x && typeof x === 'object')) {
          rebuildTasks(saved.custom, saved.notes || {});
        }
        lockedRestore = true;
      }
    }
    function persist() {
      if (personal) { saveTrial(); return; }
      if (summaryOnly || !storage || !isLive()) return;
      try {
        const next = JSON.stringify(sceneState());
        if (next !== lastStored) {
          if ((storage.getItem(storeKey) || '') !== lastStored) {
            render();
            return;
          }
          storage.setItem(storeKey, next);
          lastStored = next;
        }
        canKeep = true;
        storeError = '';
      } catch {
        canKeep = false;
        storeError = '条件仅本次有效。刷新前请导出场景表。';
      }
    }
    const localMsg = () =>
      summaryOnly
        ? personal ? '试算仅在当前标签页生效，列设置按账号保存在此浏览器' : '主表只读，列设置和筛选仅本次有效'
        : canKeep
          ? publicEntry
            ? '场景和选型条件仅保存在当前标签页'
            : '场景和选型条件保存在当前浏览器'
          : '存储不可用，刷新后需要重新确认';
    function lockScreen() {
      $('boardtools').replaceChildren();
      $('bControls').replaceChildren();
      $('matrix').innerHTML =
        '<div class="empty"><h3>请重新确认选型条件</h3><p>上次保存的条件无法完整恢复，或相应的配置已不再可见。已暂停推荐与导出。</p><p>恢复默认后保留可读取的自定义场景，清除采样限定与行调整。模型与卡数不限，时延余量为 0%，低时延为 5 s / 20 ms，高吞吐为 5 s / 50 ms。</p>' +
        btn('recover', '确认使用默认条件', 'primary') +
        '</div>';
    }
    function updateMessage() {
      const hint = $('notice');
      hint.hidden = !storeError;
      hint.textContent = storeError;
      if (published) {
        const stamp = $('limitStamp');
        if (personal) {
          const active = personalTrial(book.policy);
          stamp.hidden=false;
          stamp.classList.toggle('trial',active);
          stamp.textContent=(active?'个人试算 · 基于公网':'公网默认')+' v'+published.revision;
          stamp.title='公网门限　'+limitsText(published.limits)+' · 建议 v'+advice.revision;
          return;
        }
        const trial = trialLimits(book.policy);
        stamp.hidden = !trial;
        stamp.classList.toggle('trial', trial);
        stamp.textContent = trial ? '本地试算 · 未发布' : '';
        stamp.title = trial ? '当前公网门限　' + limitsText(published.limits) : '';
      }
    }
    function checkRevision() {
      if (isLive() && !document.hidden && lcFresh() && boardPanel.hidden) freshLimits();
    }
    window.addEventListener(
      'storage',
      (evt) => {
        if (!signal.aborted && host.isConnected && (evt.key === storeKey || !evt.key)) render();
      },
      { signal }
    );
    window.addEventListener(
      'pageshow',
      (evt) => {
        if (evt.persisted) checkRevision();
      },
      { signal }
    );
    document.addEventListener('visibilitychange', checkRevision, { signal });

    function exportValue(v) {
      let s = v == null ? '' : String(v);
      if (typeof v === 'string' && /^[\s\uFEFF]*[=+\-@＝＋－＠]/.test(s)) s = "'" + s;
      return '"' + s.replace(/"/g, '""') + '"';
    }
    function fullText(v) {
      return esc(v).replace(/\n/g, '<br>');
    }
    function groupNav() {
      return pack(scenes, (d) => d.a)
        .map((group) => {
          const u = group[0];
          return (
            '<div class="navpart"><div class="spread"><h3>' +
            esc(u.A) +
            '</h3>' +
            link('addScene', ico('plus', 14) + '新增场景', u.a) +
            '</div><p>' +
            esc(u.desc) +
            '</p>' +
            pack(group, (d) => d.b)
              .map(
                (rows) =>
                  '<div class="subdef"><strong>' +
                  esc(rows[0].B) +
                  '</strong>' +
                  rows
                    .map(
                      (d) =>
                        `<div class="defrow"><div><b>${esc(d.name)}</b>${d.custom ? tag('自定义', 'teal') : ''}<div>${fullText(d.note) || '未填写描述'}</div></div><div class="defops">${link('locate', '定位', d.id)}${link('noteEdit', '改描述', d.id)}${d.custom ? link('manageTask', '编辑', d.id) : ''}</div></div>`
                    )
                    .join('') +
                  '</div>'
              )
              .join('') +
            '</div>'
          );
        })
        .join('');
    }
    function taxonomy() {
      const n = uniq(scenes.map((d) => d.a)).length,
        m = uniq(scenes.map((d) => d.b)).length;
      openD(
        '业务场景定义',
        intro(
          n + ' 个一级场景 · ' + m + ' 个二级场景 · ' + scenes.length + ' 个具体任务',
          '点击任务可核对配置与实测，描述仅用于业务说明和搜索。'
        ) +
          groupNav() +
          '<p class="note">' +
          localMsg() +
          '。</p>',
        btn('close', '关闭', 'plain') + btn('addScene', ico('plus', 15) + '新增业务场景', 'primary')
      );
    }
    function revealScene(d) {
      book.last = d.id;
      book.keyword = '';
      book.filter = 'all';
      book.collapsed.delete(d.a);
      book.collapsed.delete(d.b);
      drawBoard();
      const tr = $('matrix').querySelector('[data-scene="' + d.id + '"]');
      if (tr) {
        const bounds = $('matrix').getBoundingClientRect(),
          box = tr.getBoundingClientRect();
        if (box.top < bounds.top + 78 || box.bottom > bounds.bottom)
          $('matrix').scrollTop += box.top - bounds.top - 83;
        if (tr.getBoundingClientRect().top < 53 || tr.getBoundingClientRect().bottom > window.innerHeight)
          tr.scrollIntoView({ block: 'center' });
        tr.classList.add('focusFlash');
      }
    }
    function editNoteBody(note, id = 'writeNote') {
      return `<div class="noteform"><div class="spread"><label for="${id}">场景描述</label><span id="noteN">${note.length} / ${notesLimit}</span></div><textarea id="${id}" maxlength="${notesLimit}" placeholder="填写业务目的、典型请求或使用条件，可留空">${esc(note)}</textarea></div>`;
    }
    function noteEdit(id) {
      const d = findScene(id);
      openD(
        '编辑场景描述',
        `<div class="notehead">${esc(d.A)}　/　${esc(d.B)}<h3>${esc(d.name)}</h3></div>
 ${editNoteBody(d.note)}<p class="note">说明文字会同步到业务场景表、搜索结果和导出文件。修改描述不会改变匹配条件。</p>`,
        (d.custom && $('work').hidden ? btn('manageTask', '编辑完整场景', 'plain left', id) : '') +
          btn('close', '取消', 'plain') +
          btn('saveNote', '保存描述', 'primary', id)
      );
      $('writeNote').focus();
      $('writeNote').setSelectionRange($('writeNote').value.length, $('writeNote').value.length);
    }
    function saveNote(id) {
      const d = findScene(id);
      d.note = $('writeNote').value.trim().slice(0, notesLimit);
      persist();
      closeD();
      drawBoard(true);
      if (currentScene) buildTabs();
      notify(canKeep ? '场景描述已保存，性能数据未改变。' : '已更新描述，仅本次有效。');
    }
    function removeTask(id) {
      const d = findScene(id);
      if (!d || !d.custom) return;
      openD(
        '移除自定义场景',
        intro(
          '移除「' + esc(d.name) + '」？',
          '仅删除本地保存的场景定义、描述和采样选择。所有实测记录均保留。',
          'warn'
        ),
        btn('close', '取消', 'plain') + btn('confirmRemove', '移除场景', 'dangerBtn', id)
      );
    }
    function confirmRemove(id) {
      const d = findScene(id);
      if (!d || !d.custom) return;
      const state = sceneState();
      state.custom = state.custom.filter((x) => x.id !== id);
      delete state.adjustments[id];
      restoreState(state);
      book.last = 'doc';
      book.collapsed.clear();
      persist();
      closeD();
      if (currentScene) closeScene();
      drawBoard(true);
      notify('已移除场景，原始基线未变更。');
    }

    function lengthValue(str) {
      const val = String(str)
        .trim()
        .replace(/[，,]/g, '')
        .replace(/\s*Tokens?$/i, '')
        .trim();
      const m = /^(\d+(?:\.\d+)?)\s*([kKmM]?)$/.exec(val);
      if (!m) return NaN;
      return Number(m[1]) * ({ K: 1024, M: 1024 * 1024 }[m[2].toUpperCase()] || 1);
    }
    function lengthLabel(n) {
      return n % 1024 ? n + '' : n / 1024 + 'K';
    }
    function prefixValue(str) {
      const value = String(str)
        .trim()
        .replace(/\s*[%％]$/, '');
      return /^(?:\d+|\d*\.\d{1,2})$/.test(value) ? Number(value) / 100 : NaN;
    }
    function newNameInput(id, label, hint, limit = 40, value = '') {
      return `<input id="${id}" type="text" maxlength="${limit}" aria-label="${label}" value="${esc(value)}" placeholder="${esc(hint)}" autocomplete="off">`;
    }
    function secondOptions(a, selected = '') {
      const items = pack(
        scenes.filter((d) => d.a === a),
        (d) => d.b
      ).map((rows) => [rows[0].b, rows[0].B]);
      return select(
        'addB',
        '二级场景',
        items.concat([['_', '＋ 新建二级场景']]),
        selected || (items[0] || [])[0] || '_'
      );
    }
    function updateParents(changeA = false) {
      const a = $('addA').value;
      if (changeA) $('secondSelect').innerHTML = secondOptions(a);
      $('newABox').hidden = a !== '_';
      $('newBBox').hidden = $('addB').value !== '_';
      $('addB').disabled = a === '_';
    }
    function makeEditor(id = null, a = null) {
      const d = id ? findScene(id) : null;
      if (d && !d.custom) return;
      const goal =
        currentScene && mode === 'ask' ? st().goal : bookGoal() === 'both' ? book.lastGoal || 'bulk' : bookGoal();
      const seed = d ? defaultFor(d, 'ask', goal) : initialScenario;
      const parent = d ? d.a : a || 'code',
        sub = d ? d.b : parent === 'code' ? 'change' : '';
      editSession = { id: d ? d.id : '', goal, ...locksOf(d ? seed : base('ask')), wasDesk: !!currentScene };
      const parentList = pack(scenes, (row) => row.a)
        .map((rs) => [rs[0].a, rs[0].A])
        .concat([['_', '＋ 新建一级场景']]);
      const sizes = (id, label, list, n) =>
        `<div class="field"><label for="${id}">${label}</label><input aria-label="${label}" id="${id}" type="text" class="lengthEntry" list="${id}Set" value="${lengthLabel(n)}" autocomplete="off" placeholder="如 128K"><datalist id="${id}Set">${list.map((k) => '<option value="' + lengthLabel(k) + '"></option>').join('')}</datalist></div>`;
      const fields = `<div id="creation">
 <div class="edblock">
 <div class="parentGrid">
 <div class="field"><label for="addA">一级场景</label>${select('addA', '一级场景', parentList, parent)}<div id="newABox" hidden>${newNameInput('newA', '新建一级场景', '输入一级场景名称')}</div></div>
 <div class="field"><label for="addB">二级场景</label><div id="secondSelect">${secondOptions(parent, sub)}</div><div id="newBBox" hidden>${newNameInput('newB', '新建二级场景', '输入二级场景名称')}</div></div>
 <div class="field"><label for="addName">三级场景 <em>必填</em></label>${newNameInput('addName', '三级场景', '如 仓库依赖梳理', 60, d ? d.name : '')}</div>
 </div>
 ${editNoteBody(d ? d.note : '', 'addNote')}
 </div>
 <div class="edblock loadpart">
 <div class="spread edtitle"><h3>业务负载</h3>${btn('load128', ico('reset', 13) + '填入 128K 示例', 'link')}</div>
 <div class="inputGrid">${sizes('addI', '输入长度', ticksIn, seed.i)}${sizes('addO', '输出长度', ticksOut, seed.o)}
 <div class="field"><label for="addP">公共前缀比例</label><span class="unit presuffix"><input id="addP" inputmode="decimal" type="text" value="${Number((seed.p * 100).toFixed(2))}" maxlength="8" placeholder="0 ~ 100"><span>%</span></span></div>
 <div class="field"><label for="addC">目标并发</label>${input('addC', '目标并发', d ? req(seed) : seed.c, '请求', 'min="1"')}</div></div>
 <div class="loadfoot">长度可填 128K 或 131072，1K 为 1024 Token。公共前缀按设计比例匹配。</div>
 </div>
 <div class="previewBlock">
 <div class="edtitle spread"><h3>实测匹配 <span class="autoLabel">自动更新</span></h3><div id="previewGoal"></div></div>
 <div id="preview" aria-live="polite"></div>
 </div>
 </div>`;
      const foot =
        (d
          ? btn('removeTask', '移除场景', 'bare red left', d.id)
          : '<span class="localSaver">' +
            (boardAsk() ? '保存后加入业务场景表' : '保存后切换到按需求选配置') +
            '</span>') +
        btn('close', '取消', 'plain') +
        btn('commitTask', d ? '保存修改' : '新增并查看', 'primary');
      openD(d ? '编辑业务场景' : '新增业务场景', fields, foot, true);
      $('drawer').classList.add('editScene');
      updateParents();
      renderPreview();
      if (!d) $('addName').focus({ preventScroll: true });
    }
    function getEntry() {
      const a = $('addA').value,
        b = $('addB').value;
      const A = a === '_' ? $('newA').value.trim() : scenes.find((x) => x.a === a).A;
      const B = b === '_' ? $('newB').value.trim() : scenes.find((x) => x.b === b).B;
      const name = $('addName').value.trim(),
        note = $('addNote').value.trim();
      const i = lengthValue($('addI').value),
        o = lengthValue($('addO').value),
        p = prefixValue($('addP').value),
        c = $('addC').valueAsNumber;
      const val = { A, B, name, note, i, o, p, c };
      const error = ![i, o].every((x) => Number.isSafeInteger(x) && x > 0)
        ? '请输入有效的输入和输出长度，可用 K 表示 1024 Token。'
        : !Number.isFinite(p) || p < 0 || p > 1
          ? '公共前缀比例为 0 到 100，最多两位小数。'
          : !Number.isSafeInteger(c) || c < 1 || c > 10000000
            ? '目标并发应为 1 到 10,000,000 之间的整数。'
            : '';
      const duplicate = scenes.find((x) => {
        if (x.id === editSession.id || !sameBranch(x.A, A) || !sameBranch(x.B, B) || !sameBranch(x.name, name))
          return false;
        const u = defaultFor(x, 'ask', 'fast');
        return cmpLoad(val, u) && c === req(u);
      });
      const issue = !A
        ? '请输入一级场景名称。'
        : !B
          ? '请输入二级场景名称。'
          : !name
            ? '请输入三级场景名称。'
            : duplicate
              ? '同名任务已有完全相同的负载，可换一个名称或修改负载。'
              : '';
      return { val, error, issue, duplicate };
    }
    function editorPreview(input) {
      const p = book.policy,
        goal = editSession.goal;
      const s = { ...base('ask'), ...input, goal };
      applyKeys(s, p, [
        'model',
        'ver',
        'path',
        'pd',
        'budget',
        'ranking',
        ...allLimits,
        'min',
        ...Object.keys(kneeDefaults()),
      ]);
      Object.assign(s, locksOf(editSession));
      const c = calculate(s);
      return { s, c, groups: c.groups };
    }
    function updateNoteCounter(el) {
      if ($('noteN')) $('noteN').textContent = el.value.length + ' / ' + notesLimit;
    }
    function renderPreview() {
      const { val, error, issue, duplicate } = getEntry();
      const goal = editSession.goal;
      $('previewGoal').innerHTML = seg(
        'draftGoal',
        [
          ['fast', '低时延'],
          ['bulk', '高吞吐'],
        ],
        goal,
        'slim'
      );
      const submit = $('drawerfoot').querySelector('[data-act="commitTask"]');
      submit.disabled = !!(issue || error);
      const nameError = issue && (duplicate || !val.A || !val.B) ? issue : '';
      let issueEl = $('nameIssue');
      if (!issueEl) {
        issueEl = document.createElement('div');
        issueEl.id = 'nameIssue';
        $('creation').querySelector('.parentGrid').after(issueEl);
      }
      issueEl.textContent = nameError;
      issueEl.className = duplicate ? 'red' : '';
      if (error) {
        $('preview').innerHTML = intro('请核对负载', error, 'warn');
        return;
      }
      const { s, c } = editorPreview(val);
      const labels = [s.model, s.ver, s.path, s.pd, s.budget === '*' ? '*' : s.budget + ' 卡以内']
        .filter((x) => x !== '*')
        .join(' · ');
      const gates =
        (kneeOn(s) ? kneeMode(s) + '　' : '') +
        metricLabel('f',s,goal) + ' ≤ ' +
        number(s[goal + 'F'], 4) +
        ' s　' + metricLabel('t',s,goal) + ' ≤ ' +
        number(s[goal + 'P'], 4) +
        ' ms' +
        (s.min ? '　输出 ≥ ' + s.min + ' Token/s' : '');
      let h = '<div class="pmeta"><b>' + countText(c) + '</b><span>' + gates + '</span></div>';
      if (labels) h += '<div class="prefilter">沿用全表约束　' + esc(labels) + '</div>';
      h += sampleControls(s, c, 'add');
      if (!c.exact.length) {
        const restricted = !!(c.rawExact.length || fixed.some((r) => cmpLoad(s, r) && r.c === s.c));
        h += intro(restricted ? '当前范围无匹配' : '待补测', esc(diagnosis(s, c)) + ' 仍可保存场景。', 'warn');
      } else
        h +=
          decisionPanel(s, c, 'add') +
          groupStrip(c, 'add') +
          '<div class="rankGuide"><b>组内初筛与跨组排序</b>　' +
          orderText(s) +
          '</div>' +
          detailChoices(s, c, 'add');
      $('preview').innerHTML = h;
    }
    function commitTask() {
      const { val, error, issue } = getEntry();
      if (error || issue) {
        renderPreview();
        return;
      }
      const { s, c } = editorPreview(val),
        old = editSession.id,
        goal = editSession.goal;
      let id = old;
      if (!old) {
        while (findScene('usr' + nextN)) nextN++;
        id = 'usr' + nextN++;
      }
      const raw = { ...val, id };
      const snap = sceneState();
      if (old) snap.custom = snap.custom.map((u) => (u.id === id ? raw : u));
      else snap.custom.push(raw);
      const prior = old ? defaultFor(findScene(old), 'ask', goal) : null,
        changed = !prior || !cmpLoad(val, prior) || req(prior) !== val.c;
      if (changed) {
        delete snap.adjustments[id];
        for (const k of Object.keys(snap.picks)) if (k.startsWith(id + '/')) delete snap.picks[k];
      } else if (prior.byUsers) snap.adjustments[id] = { ...snap.adjustments[id], c: val.c };
      restoreState(snap);
      const d = findScene(id);
      if (!d) {
        notify('场景信息未通过校验。');
        return;
      }
      const key = seriesKey(d, s);
      if (hasLocks(s)) book.picks[key] = locksOf(s);
      else delete book.picks[key];
      closeD();
      if (currentScene) closeScene();
      book.method = 'ask';
      book.lastGoal = goal;
      if (book.askGoal !== 'both') book.askGoal = goal;
      book.last = d.id;
      persist();
      revealScene(d);
      const result = c.pick
        ? '已匹配实测并通过初筛'
        : c.exact.length
          ? '已有实测，本次未通过'
          : fixed.some((r) => cmpLoad(s, r) && s.c === r.c)
            ? '当前约束下无匹配'
            : '待补测';
      notify((old ? '已更新' : '已新增') + '「' + d.name + '」 · ' + result);
    }
    function managerClick(act, id) {
      switch (act) {
        case 'addScene':
          makeEditor(null, id);
          return true;
        case 'manageTask':
          makeEditor(id);
          return true;
        case 'noteEdit':
          noteEdit(id);
          return true;
        case 'saveNote':
          saveNote(id);
          return true;

        case 'locate':
          closeD();
          revealScene(findScene(id));
          return true;
        case 'load128':
          $('addI').value = '128K';
          $('addO').value = '1K';
          $('addP').value = '90';
          $('addC').value = 32;
          releaseLocks(editSession);
          renderPreview();
          return true;
        case 'draftGoal':
          editSession.goal = id;
          renderPreview();
          return true;
        case 'draftSet':
          editSession.series = id;
          renderPreview();
          return true;
        case 'commitTask':
          commitTask();
          return true;
        case 'removeTask':
          removeTask(id);
          return true;
        case 'confirmRemove':
          confirmRemove(id);
          return true;
      }
      return false;
    }
    function managerInput(el) {
      if (el.id === 'writeNote' || el.id === 'addNote') {
        updateNoteCounter(el);
        return true;
      }
      if (!el.closest('#creation')) return false;
      if (/^edit(G|R|Series)$/.test(el.id)) return true;
      if (el.id === 'addA' || el.id === 'addB') return true;

      renderPreview();
      return true;
    }

    function kSettings(p) {
      const rule = (on, key, label, name, cap) => `<div class="kEdit">
  <label class="kCheck" for="z${on}"><input type="checkbox" id="z${on}" ${p[on] ? 'checked' : ''}>${label}</label>
  ${input('z' + key, name, p[key], '%', 'min="0" max="' + cap + '" ' + (p[on] ? '' : 'disabled'))}</div>`;
      return `<section class="kBlock" aria-labelledby="kt6">
  <div class="kHdr"><h3 id="kt6">拐点候选规则 <small>可选</small></h3><span id="kState" aria-live="polite"></span></div>
  <div class="kBox">
   ${rule('gainOn', 'kGain', '并发增长收益率低于', '并发增长收益率低于 (%)', 100)}
   ${rule('delayOn', 'kDelay', 'TTFT 增幅超过（跟随各档口径）', 'TTFT 增幅超过 (%)', 1000)}
   <div class="kPolicy" id="kPolicy">
    <div class="kChoose"><b>推荐策略</b><div id="kSelector" data-mode="${p.kMode}"></div></div>
    <div class="kText" id="kExplain"></div>
   </div>
  </div>
  <div role="alert" id="kError" class="red"></div>
  <details id="kTry"><summary>规则说明与试算</summary><div class="kNotes">收益率 = QPS 增幅 ÷ 并发增幅 × 100%。任一勾选项越过阈值就标记该区间，等于阈值不触发。相同工况、N/C 和请求速率下按并发排序，G 变化时仅供趋势参考。</div><div id="kTestNow"></div></details>
 </section>`;
    }
    function kInput() {
      const config = settingDraft || book.policy;
      return {
        gainOn: $('zgainOn').checked,
        delayOn: $('zdelayOn').checked,
        kMode: $('kSelector').dataset.mode,
        kGain: $('zgainOn').checked ? $('zkGain').valueAsNumber : config.kGain,
        kDelay: $('zdelayOn').checked ? $('zkDelay').valueAsNumber : config.kDelay,
      };
    }
    function kSync(change = false) {
      const k = kInput(),
        on = kneeOn(k),
        error = kneeValidate(k);
      $('zkGain').disabled = !k.gainOn;
      $('zkDelay').disabled = !k.delayOn;
      $('kState').innerHTML = tag(
        on ? '已启用 ' + (Number(k.gainOn) + Number(k.delayOn)) + ' 项' : '未启用',
        on ? 'teal' : 'muted'
      );
      $('kPolicy').hidden = !on;
      if (change || !$('kSelector').children.length)
        $('kSelector').innerHTML = seg(
          'kChoice',
          [
            ['prefer', '优先避开拐点'],
            ['strict', '严格限制在拐点前'],
          ],
          k.kMode,
          'slim'
        );
      $('kExplain').textContent =
        k.kMode === 'prefer'
          ? '优先选择未触发规则的达标档位。若只有触发或待核记录，保留候选并提示风险。'
          : '从首次触发区间的上端起不再推荐。可比档位不足或批次待核时，暂缓推荐。';
      if ($('zestimate') && k.kMode !== 'prefer')
        $('kExplain').textContent = '首次触发区间的上端及后续档位不参与推荐。拐点待核时暂缓推荐。';
      $('kError').textContent = error;
      for (const [id, max] of [
        ['zkGain', 100],
        ['zkDelay', 1000],
      ]) {
        const el = $(id);
        el.setAttribute(
          'aria-invalid',
          String(
            !el.disabled && (!Number.isFinite(el.valueAsNumber) || el.valueAsNumber < 0 || el.valueAsNumber > max)
          )
        );
      }
      syncOnline();
      const tryEl = $('kTestNow');
      if (!on || error) {
        tryEl.textContent = error || '勾选规则后可试算当前场景。';
        return;
      }
      const current = boardAsk() ? activeDemandRow() : activeSupplyRow();
      if (!current) {
        tryEl.textContent = '当前筛选下没有可试算的场景。';
        return;
      }
      const trial = defaultFor(current.d, book.method, current.goal, boardPolicyDraft()),
        data = automaticResult(trial);
      const scan = boardAsk() ? kScanFor(trial, data, data.focus, trial.goal) : data.chosen?.scan;
      tryEl.textContent =
        current.d.name +
        ' · ' +
        intentName(trial.goal) +
        ' · ' +
        (scan?.reason ||
          (scan?.first
            ? '首次候选 ' + kSpan(scan.first) + ' 并发 · ' + scan.first.flags.join('、')
            : scan?.spans.length
              ? '未触发'
              : '缺少可比实测档位')) +
        '。按当前填写的条件预览，应用后更新全表。';
    }
    function kShort(t, r) {
      if (!t) return '';
      if (t.reason) return t.rows.length === 1 ? '仅一个实测档' : '核对档位';
      return kState(t, r?.c) === 'risk' ? '拐点候选' : t.first ? '候选区间前' : '未触发';
    }

    function spanText(t) {
      return !t
        ? '未启用'
        : t.reason
          ? t.rows.length === 1
            ? '仅一档'
            : '待核'
          : t.first
            ? kSpan(t.first)
            : '未触发';
    }
    function scopeNote(a) {
      if (a.differentImports) return a.info + '。';
      if (a.invalid) return a.invalid + '。暂不合并这些记录。';
      if (a.problem) return reverseText(a);
      if (a.scan?.reason) return a.scan.reason + '。';
      const msg = [
        a.mixed ? 'G 随并发变化，无法单独判断并发的影响' : '',
        a.batch === 'unverified' ? '基线缺少可核验的 Run、批次或冻结配置标识' : '',
      ].filter(Boolean);
      if (msg.length) return msg.join('。') + '。无法据此确认持续承载能力。';
      return '同批次实测，仅判断已有档位。';
    }
    function headline(c, s) {
      if (c.chosen.manual) return '';
      const a = c.chosen;
      // The capacity table already explains the import mismatch in its 依据 column.
      if (a.differentImports && a.info === a.invalid) return '';
      if (a.invalid) return intro('实测记录需核对', a.invalid + '。请查看下方原始记录。', 'warn');
      if (a.problem) return intro('低并发超限后重新达标', reverseText(a), 'warn');
      if (c.mixed)
        return intro(
          '仅供趋势参考',
          '前缀数量 G 随并发变化，共 ' +
            c.gs.length +
            ' 种。' +
            (a.batch === 'unverified' ? '基线无法核验同批次与冻结配置。' : '') +
            (a.suggested ? '建议并发用于安排复测。' : '') +
            (s.estimate && a.suggested ? '在线人数按假设换算，不能作为承载保证。' : '不推算持续承载能力。'),
          'tip'
        );
      if (a.scan?.reason)
        return c.gs.length > 1 && s.g !== '*'
          ? intro('当前仅看 G = ' + s.g, '切换到“全部 G”可核对该工况其余档位。', 'tip')
          : intro(
              '当前采样范围',
              a.batch === 'unverified' ? '基线无法核验批次与冻结配置，仅展示实测。' : '请查看下方选档依据。',
              'tip'
            );
      return intro(
        a.batch === 'verified' ? '批次已核对' : c.rows.length === 1 ? '仅有一个实测档' : '仅供趋势参考',
        scopeNote(a),
        'tip'
      );
    }
    function gapText(a) {
      const h = a.highest,
        n = a.next;
      if (!a.eligiblePoints) return a.invalid + '。';
      if (a.differentImports && !h) return '本次门限下没有达标的实测档。';
      if (!h) return failReason(a.scan?.rows || [], a.L) + '。';
      const f =
        n && n.f > a.L.f
          ? 'TTFT ' + a.L.fLabel + ' ' + number(seconds(n.f), 5) + ' s 超过 ' + number(seconds(a.L.f), 5) + ' s'
          : n && n.t > a.L.t
            ? 'TPOT ' + a.L.tLabel + ' ' + number(n.t, 5) + ' ms 超过 ' + number(a.L.t, 5) + ' ms'
            : n
              ? '输出吞吐 ' + number(n.out, 2) + ' Token/s 低于 ' + a.L.out + ' Token/s'
              : '';
      return (
        h.c +
        ' 并发达标（TTFT ' +
        number(seconds(h.f), 5) +
        ' s，TPOT ' +
        number(h.t, 4) +
        ' ms）。' +
        (n ? n.c + ' 并发的 ' + f + '。' : '当前范围没有更高的实测档。')
      );
    }
    function refReason(a) {
      if (a.invalid) return '';
      if (a.problem) return reverseText(a) + ' 建议并发暂留空。';
      if (!a.highest) return '当前目标下没有可建议的并发档。';
      if (!a.observation) return '预留时延余量后没有达标档。';
      if (!a.suggested) return a.scan.reason ? '' : '首次候选区间的起点及之前没有满足全部门限的档位。';
      const chosen = a.safe.f < a.L.f ? '预留后达标档' : '达标档';
      const window = a.scan.first && !a.fallback ? '以 ' + a.scan.first.x + ' 为并发上限，' : '';
      return (
        window +
        '在' +
        chosen +
        '中，' +
        a.suggested.c +
        ' 并发' +
        (a.goal === 'bulk' ? '的输出吞吐最高（' + number(a.suggested.out, 2) + ' Token/s）' : '是最大实测档') +
        '。'
      );
    }
    function kEvidence(s, c) {
      const ask = s.mode === 'ask',
        f = c.focus;
      if (!kneeOn(s) || !f) return '';
      const t = kScanFor(s, c, f, ask ? s.goal : s.chartGoal);
      if (!t) return '';
      const a = ask ? null : c.chosen,
        z = t.first;
      const state = kState(t, f.c),
        level = t.reason ? '暂无法判定' : t.trendOnly ? '仅供趋势参考' : z ? '触发候选' : '未触发';
      const label = t.reason ? 'sand' : t.trendOnly ? 'blue' : z ? 'sand' : 'teal';
      const unlock = !ask && s.g !== '*' && c.gs.length > 1;
      const modeText = ask ? `第 ${f.row} 行 · 目标 ${f.c} 并发` : intentName(s.chartGoal);
      const header = `<div class="kEvidenceHead"><div><h3>拐点核对</h3>${tag(level, label)}<span>${esc(modeText)}</span></div><div class="r7rules"><b>${kneeMode(s)}</b><span>${esc(kRule(s))}</span></div></div>`;
      const auditHead = ask
        ? header
        : '<div class="kEvidenceHead"><div><h3>' +
          esc(modeText) +
          ' · 选档依据</h3>' +
          (t.reason ? tag(level, label) : '') +
          '</div><div class="r7rules"><b>' +
          kneeMode(s) +
          '</b><span>' +
          esc(kRule(s)) +
          '</span>' +
          link('checkTrial', '策略试算 ' + ico('arrow', 12)) +
          '</div></div>';
      const boundary = ask && !t.reason && t.trendOnly ? kBoundary(t) + '。' : '';

      let text = '';
      if (t.reason)
        text =
          t.reason +
          '。' +
          (t.rows.length === 1
            ? unlock
              ? '切换到全部 G 查看同一工况的其他档位。'
              : '可按相同工况、N/C 和请求速率补测相邻档。'
            : a?.fallback
              ? '本档建议需复测。'
              : '本次不据此给出建议并发。');
      else if (z) {
        const facts = [];
        if (s.gainOn)
          facts.push(
            '并发增幅 ' +
              kPercent(z.dx) +
              '，QPS 增幅 ' +
              kPercent(z.q) +
              '，收益率 ' +
              kPercent(z.gain) +
              (z.yieldFlag ? ' 低于 ' + s.kGain + '%' : '')
          );
        if (s.delayOn)
          facts.push(
            metricLabel('f',s) + ' 增幅 ' +
              kPercent(z.delay) +
              (z.delayFlag ? ' 超过 ' + s.kDelay + '%' : '，未超过 ' + s.kDelay + '%')
          );
        text = kSpan(z) + ' 并发首次触发' + z.flags.join('和') + '。' + facts.join('。') + '。';
      } else text = '已核对 ' + t.spans.length + ' 个相邻区间，均未触发已启用的规则。';
      if (ask) {
        if (c.excluded?.has(f) && meet(f, c.L)) text += ' 严格模式下仅保留实测，不纳入推荐。';
        else if (c.list.includes(f) && state === 'risk') text += ' 该配置排在拐点前的达标项之后。';
        else if (c.list.includes(f) && t.trendOnly) text += ' 仅作初筛，建议复核同批次记录。';
      } else if (a.fallback) text += ' 暂保留符合当前门限的候选供复测。';
      const intervals = t.spans.length
        ? `<details class="r7spans"><summary>查看 ${t.spans.length} 个相邻区间${t.first ? ' · ' + t.spans.filter((v) => v.flags.length).length + ' 个触发规则' : ''}</summary>${kTable(t, s, ask ? f.c : null)}${z ? '<div class="kMsg kTail">' + esc(kTest(t)) + '</div>' : ''}</details>`
        : '';
      if (!ask && z && !t.reason && a.suggested && !a.fallback && a.suggested.c <= z.x) {
        const reasons = [];
        if (z.yieldFlag) reasons.push('并发增长收益率为 ' + kPercent(z.gain) + '，低于 ' + s.kGain + '%');
        if (z.delayFlag) reasons.push(metricLabel('f',s) + ' 增长 ' + kPercent(z.delay) + '，超过 ' + s.kDelay + '%');
        const high =
          a.highest && a.highest.c > a.suggested.c ? a.highest.c + ' 并发满足预留前的时延门限。' : '';
        const reason = '并发从 ' + z.x + ' 增至 ' + z.y + ' 时，' + reasons.join('。') + '。';
        const why = high + reason + '按当前策略，建议先验证 ' + a.suggested.c + ' 并发。';
        const detail = intervals.replace(
          '</summary>',
          '</summary><p class="proof">' + esc(text + gapText(a) + refReason(a)) + '</p>'
        );
        return (
          '<div class="kEvidence r7audit">' +
          auditHead +
          '<div class="r7explain"><p>' +
          esc(why) +
          '</p></div>' +
          onlineLine(s, a) +
          detail +
          '</div>'
        );
      }
      return `<section class="${ask ? 'panel ' : ''}kEvidence r7audit">${auditHead}<div class="r7explain"><p>${esc(text)} ${unlock ? link('lockG', '查看全部 G', '*') : ''}</p>${ask ? (boundary ? '<p>' + esc(boundary) + '</p>' : '') : !a.eligiblePoints ? '' : '<p>' + esc(gapText(a) + refReason(a)) + '</p>'}</div>${ask ? '' : onlineLine(s, a)}${intervals}</section>`;
    }

    function kRuleHelp() {
      return (
        '<h3>拐点候选规则</h3><p>默认关闭。在全表设置中可分别勾选收益递减和时延劣化。按相同配置、输入输出、公共前缀比例、N/C 和请求速率 R 比较相邻实测档。G 保留在各档明细中。G 变化时仅供趋势参考。</p>' +
        kv([
          ['并发增长收益率', 'QPS 增幅 ÷ 并发增幅 × 100%。默认低于 60% 触发。'],
          ['TTFT 增幅', '（后一档 − 前一档）÷ 前一档 × 100%。默认超过 50% 触发。'],
          ['首次触发', '任一已选规则触发，取最早区间。使用未舍入数值，刚好等于阈值不触发。'],
          ['优先避开拐点', '达标后优先考虑未触发或拐点前的配置，再看待核项，最后看触发项。同类沿用原排序。'],
          ['严格限制在拐点前', '首次触发区间的上端及更高档位保留实测并停止推荐。拐点待核时也暂缓推荐。'],
          [
            '建议并发',
            '用于安排下一次验证。启用拐点规则后，在预留后达标且不超过首次候选区间起点的实测档中，低时延取并发最高档，高吞吐取输出最高档。未触发时按当前性能目标选档。G 随并发变化或批次未核验时，建议值仅供趋势参考。单档不足以计算拐点。',
          ],
        ]) +
        '<p>单档、指标缺失、增幅起点为零或指标口径不同会提示具体原因。同来源基线可核对趋势，批次未核验或 G 变化时，建议并发仅供趋势参考。主动启用「在线人数参考估算」后，可按同时请求占比换算人数，不能据此确认持续承载能力。相邻实测档之间的真实转折位置仍需补测。</p>'
      );
    }
    function kNotice(s, c, r, where) {
      if (!kneeOn(s)) return '';
      const g = s.mode === 'ask' ? s.goal : s.chartGoal;
      const t = kScanFor(s, c, r, g);
      if (!t || !t.rows.length) return '';
      const marker = t.reason ? '暂无法判定' : t.first ? '候选区间 ' + kSpan(t.first) : '未触发';
      const reason =
        t.reason ||
        (t.first ? t.first.flags.join('、') : '已核对 ' + t.spans.length + ' 个区间') +
          (t.trendOnly ? ' · 仅供趋势参考' : '');

      const target =
        s.mode === 'ask' && r && t.first
          ? ' · ' + r.c + ' 并发' + (r.c <= t.first.x ? '在区间前' : '已达区间上端或更高')
          : '';
      const act = where === 'detail' ? link('checkTrial', '策略试算 ' + ico('arrow', 12)) : '';

      return `<div class="kNote">${tag(kneeMode(s), 'teal')}<strong>${esc(marker)}</strong><span>${esc(reason + target)}</span>${act}</div>`;
    }
    function kTable(t, p, focus) {
      if (!t?.spans?.length) return '';
      const rows = t.spans
        .map((z) => {
          const hint = z.flags.join('、') || (!z.missing.length ? '未触发' : '待核');
          const cell = (v, on, flag) => `<td class="${flag ? 'kHit' : on ? '' : 'kInactive'}">${kPercent(v)}</td>`;
          return `<tr class="${z === t.first ? 'kFirst' : ''} ${focus === z.y ? 'kAt' : ''}"><td><b>${kSpan(z)}</b><small>G ${z.a.g} → ${z.b.g} · 行 ${z.a.row} / ${z.b.row}</small></td><td>${number(z.a.qps, 5)} → ${number(z.b.qps, 5)}</td><td>${kPercent(z.dx)}</td><td>${kPercent(z.q)}</td>${cell(z.gain, p.gainOn, z.yieldFlag)}<td>${number(seconds(z.a.f), 5)} → ${number(seconds(z.b.f), 5)}</td>${cell(z.delay, p.delayOn, z.delayFlag)}<td>${tag(hint, z.flags.length ? 'sand' : 'muted')}${z.missing.length ? '<small>' + esc(z.missing.join('、')) + '</small>' : ''}</td></tr>`;
        })
        .join('');
      return `<div class="kScroll"><table class="kGrid"><thead><tr><th>并发区间</th><th>QPS <small>req/s</small></th><th>并发增幅</th><th>QPS 增幅</th><th>收益率<small>${p.gainOn ? '低于 ' + p.kGain + '%' : '未启用'}</small></th><th>TTFT ${t.rows[0]?.fStat==='avg'?'平均':'P90'} <small>s</small></th><th>首字增幅<small>${p.delayOn ? '超过 ' + p.kDelay + '%' : '未启用'}</small></th><th>${t.reason ? '分项试算' : '区间判定'}</th></tr></thead><tbody>${rows}</tbody></table></div>`;
    }

    function trendFields(s, c, a, t) {
      const supply = s.mode === 'supply',
        rows = supply ? a.rows : t?.rows || [];
      const note = a?.invalid || t?.reason || (a?.problem ? reverseText(a) : '');
      const b = note
        ? '需核对'
        : a?.trendOnly || t?.trendOnly
          ? '仅供趋势参考'
          : supply || t
            ? '同批次核对'
            : '未启用';
      return [
        b,
        note || kBoundary(t) || (a?.mixed ? 'G 随并发变化' : a?.batch === 'unverified' ? '基线未核验同批次' : ''),
        uniq(rows.map((r) => r.g))
          .sort(numSort)
          .join('、'),
        rows.map((r) => r.c + ' / ' + r.g + '（第 ' + r.row + ' 行）').join('、'),
        a?.suggested?.row,
        a?.highest?.row,
        '当前可见活动基线',
      ];
    }

    const kHeaders = [
      '拐点策略',
      '并发增长收益率启用',
      '收益率低于 (%)',
      'TTFT 增幅启用',
      'TTFT 增幅超过 (%)',
      '拐点判定',
      '首次候选区间',
      '触发项',
      '首次收益递减区间',
      '首次时延劣化区间',
      '候选区间并发增幅 (%)',
      '候选区间QPS增幅 (%)',
      '候选区间收益率 (%)',
      '候选区间TTFT增幅 (%)',
      '拐点证据状态',
      '拐点规则来源',
      '拐点逐区间核对',
      '拐点补测建议',
      '按当前门限通过记录数',
      '拐点受限记录',
      '趋势使用边界',
      '趋势依据或待核原因',
      'G 取值',
      '并发 / G 与实测行',
      '建议并发实测行',
      '最高实测达标行',
      '工作区类型',
    ];
    function kValues(s, c, r, g) {
      const ask = s.mode === 'ask',
        a = ask ? null : c.pair.find((v) => v.goal === g),
        t = kScanFor(s, c, r, g),
        on = kneeOn(s);
      const z = t?.first,
        focus = r || c.rejected?.[0] || c.focus;
      const o = t?.reason ? '试算 ' : '';
      const interval = (i) => (i ? o + kSpan(i) : '');
      const result = !on
        ? '关闭'
        : !t?.rows.length
          ? '无对应实测'
          : t.reason
            ? '暂无法判定'
            : ask
              ? kStatus(t, focus?.c)
              : z
                ? '触发候选'
                : '未触发';
      const detail = t?.spans.map((v) => ({
        g: [v.a.g, v.b.g],
        from: v.x,
        to: v.y,
        rows: [v.a.row, v.b.row],
        qps: [v.a.qps, v.b.qps],
        ttftMs: [v.a.f, v.b.f],
        concurrencyPct: v.dx,
        qpsPct: v.q,
        gainPct: v.gain,
        delayPct: v.delay,
        flags: v.flags,
        missing: v.missing,
      }));
      return [
        kneeMode(s),
        s.gainOn ? '是' : '否',
        s.kGain,
        s.delayOn ? '是' : '否',
        s.kDelay,
        result,
        interval(z),
        z ? o + z.flags.join('、') : '',
        interval(t?.firstGain),
        interval(t?.firstDelay),
        z?.dx,
        z?.q,
        z?.gain,
        z?.delay,
        t?.reason || (t ? (t.trendOnly ? '仅供趋势参考' : '同批可比') : ''),
        on
          ? '启用 USER_INPUT / 阈值 ' +
            (s.kGain === 60 && s.kDelay === 50 ? 'RECOMMENDED' : 'USER_INPUT') +
            ' / 区间 CALCULATED'
          : '关闭',
        detail?.length ? JSON.stringify(detail) : '',
        kTest(t),
        ask ? c.list.length + (c.rejected?.length || 0) : a.pass.length,
        ask
          ? (c.rejected || []).map((x) => '第 ' + x.row + ' 行 ' + c.excluded.get(x)).join(' | ')
          : a.held
            ? '严格模式暂缓'
            : '',
        ...trendFields(s, c, a, t),
      ];
    }

    const auditCols = [
      '客户模型限制',
      '客户版本限制',
      '客户路径限制',
      '客户卡数上限',
      '客户部署限制',
      '最低输出 Token/s（数值）',
      '当前完整采样范围',
      '本次目标限制',
      '预留后TTFT上限(s)',
      '预留后TPOT上限(ms)',
      '预留后通过点',
      '建议限制原因',
      '同配置未通过或待核记录',
      '基线记录引用',
      'Run 标识',
      '批次核验',
      '数据版本',
      '规则版本',
      '场景标识',
      '本次模式',
      '条件来源',
      '本次约束基线',
      '代表与佐证追溯',
      '资源逐档实测与判定',
      '观察点并发（非承载建议）',
      '实测点 TTFT 原始毫秒',
      '预留后复测档',
      '本次门限来源',
      '使用范围',
    ];
    const constraintValue = (v) => (v === '*' ? '不限' : String(v));
    function restrictions(s) {
      if (s.mode === 'supply') return configs[s.conf] ? configName(configs[s.conf]) : '请重选资源';
      return ['模型', '版本', '路径', '卡数上限', '部署']
        .map((l, i) => l + ' ' + constraintValue(s[['model', 'ver', 'path', 'budget', 'pd'][i]]))
        .join(' · ');
    }
    function scopeString(s, c) {
      if (s.mode === 'ask') return conditionString(s);
      return (
        (s.series ? '指定 ' : '按覆盖选择 ') +
        (c.current ? 'N/C ' + ncValue(c.current.rows[0]) + ' · R ' + c.current.rate : '未匹配') +
        ' · G ' +
        (s.g === '*' ? (c.gs.length === 1 ? c.gs[0] : '未限定') : s.g)
      );
    }
    function proofList(rows) {
      return rows.map((r) => '第 ' + r.row + ' 行 · ' + localRef(r) + ' · ' + sampleText(r)).join(' | ');
    }
    function auditValues(s, c, r, goal, label) {
      const ask = s.mode === 'ask',
        a = ask ? null : c.pair.find((a) => a.goal === goal),
        e = ask ? r : configs[s.conf],
        safe = ask ? limits(s, goal) : a.safe;
      const trace = ask ? c.list : a.rows;
      const warn = ask ? (r ? conflicting(c, r) : []) : [];
      const applied = ask
        ? ['model', 'ver', 'path', 'budget', 'pd'].map((k) => constraintValue(s[k]))
        : [e?.model, e?.ver, e?.path, '现有 ' + (e?.cards ?? '—') + ' 卡', e ? topo(e) : ''];
      const set = {
        ...policySnapshot(),
        mode: s.mode,
        goal,
        load: [s.i, s.o, s.p, ask ? c.target : null],
        locks: locksOf(s),
        configKey: ask ? null : e && setup(e),
        users: ask && s.byUsers ? s.people : null,
        share: s.share,
      };
      const eligiblePoints = !ask && a.eligiblePoints;
      return [
        ...applied,
        s.min,
        scopeString(s, c),
        restrictions(s),
        seconds(safe.f),
        Number(safe.t.toPrecision(12)),
        eligiblePoints ? a.usable.map((x) => x.c).join('、') : '',
        ask
          ? c.pick
            ? c.crossChoice
              ? '跨组复测'
              : '仅供初筛'
            : !c.exact.length
              ? diagnosis(s, c)
              : label
          : a.info,
        warn.map((x) => '第 ' + x.row + ' 行 · ' + sampleText(x) + ' · ' + judgment(x, c)).join(' | '),
        r ? localRef(r) : '',
        r?.runId || '未提供',
        ask
          ? '实测记录，批次待核'
          : a.batch === 'verified'
            ? '已核验'
            : a.batch === 'split'
              ? a.differentImports
                ? '导入批次不同'
                : '批次不一致'
              : '批次待核',
        DATA_ID,
        RULE_ID,
        s.sceneId,
        ask ? '需求选型' : '资源反查',
        '本次条件 USER_INPUT / 默认值 RECOMMENDED，实测 RAW，初筛 CALCULATED',
        JSON.stringify(set),
        proofList(trace),
        ask
          ? ''
          : a.rows
              .map(
                (p) =>
                  '第 ' +
                  p.row +
                  ' 行 ' +
                  localRef(p) +
                  ' · C ' +
                  p.c +
                  ' · 实测 ' +
                  (seconds(p.f) ?? '—') +
                  ' s / ' +
                  (p.t ?? '—') +
                  ' ms · 输出 ' +
                  (p.out ?? '—') +
                  ' Token/s · 预留前 ' +
                  (a.check.issues.get(p) || status(p, a.L).reasons.join('、') || '通过') +
                  ' · 预留后 ' +
                  (a.check.issues.get(p) || status(p, a.safe).reasons.join('、') || '通过')
              )
              .join(' | '),
        a?.observation?.c,
        r?.f,
        a?.problem ? [a.problem.lo.c, a.problem.hi.c].join('、') : '',
        ['F', 'P', 'FStat', 'PStat'].some(k => s[goal + k] !== baseFilters()[goal + k]) || s.min || (!ask && s.reserve)
          ? 'USER_INPUT'
          : 'RECOMMENDED',
        '活动基线初筛，未核验联合达标或持续承载',
      ];
    }

    function observationPlot(s, c, rows) {
      const k = s.metric,
        g = s.mode === 'ask' ? s.goal : s.chartGoal,
        L = c.L,
        limit = evalLimit(L, k),
        reserved = !!(s.mode === 'supply' && s.reserve && ['f', 't'].includes(k)),
        safe = reserved ? evalLimit(c.chosen.safe, k) : null;
      const vv = rows.map((r) => pointMetric(r, k)),
        data = vv.filter(Number.isFinite);
      if (!data.length) return pressureTable(s, c);
      const pad = Math.max(44, Math.max(...data.map((v) => number(v, 2).length)) * 7 + 12);
      const top = 27,
        h = 166,
        W = Math.max(530, rows.length * 77 + pad + 22),
        bottom = top + h,
        x = (i) => pad + ((W - pad - 16) * (i + 0.5)) / rows.length;
      const bounds = data.concat([limit, safe].filter(Number.isFinite)),
        lo = Math.max(0, Math.min(...bounds) * 0.82),
        hi = Math.max(...bounds) * 1.15 || 1;
      const y = (v) => bottom - (h * (v - lo)) / (hi - lo);
      let svg =
        '<svg role="group" aria-label="独立实测点横轴为并发档位" viewBox="0 0 ' +
        W +
        ' 234" style="min-width:' +
        W +
        'px" width="100%">';
      for (let m = 0; m < 5; m++) {
        const v = lo + ((hi - lo) * m) / 4;
        svg +=
          '<path d="M' +
          pad +
          ' ' +
          y(v) +
          'H' +
          (W - 12) +
          '" stroke="#dce7ed"/><text text-anchor="end" x="' +
          (pad - 8) +
          '" y="' +
          (y(v) + 4) +
          '">' +
          number(v, 2) +
          '</text>';
      }
      for (const [v, col] of [
        [limit, '#376197'],
        [safe, '#b05a14'],
      ])
        if (Number.isFinite(v))
          svg +=
            '<path d="M' +
            pad +
            ' ' +
            y(v) +
            'H' +
            (W - 12) +
            '" stroke="' +
            col +
            '" stroke-width="1.6" stroke-dasharray="5 4"/>';
      rows.forEach((r, i) => {
        let v = vv[i],
          col = Number.isFinite(v)
            ? (k === 'out' && v < s.min) || (['t', 'f'].includes(k) && v > (safe ?? limit) + 1e-8)
              ? '#b23c37'
              : '#057b87'
            : '#546978';
        let label = Number.isFinite(v) ? number(v, 3) : '—';
        const tip =
          r.c + ' 并发 · ' + metrics[k][0] + ' ' + label + ' ' + metrics[k][1] + ' · 查看第 ' + r.row + ' 行';
        svg +=
          '<g class="dot5" data-act="row" data-id="' +
          r.row +
          '" data-goal="' +
          g +
          '" role="button" tabindex="0" aria-label="' +
          esc(tip) +
          '"><title>' +
          esc(tip) +
          '</title><rect x="' +
          (x(i) - 29) +
          '" y="1" width="58" height="219" fill="transparent" rx="5"/>';
        if (Number.isFinite(v))
          svg +=
            '<circle cx="' +
            x(i) +
            '" cy="' +
            y(v) +
            '" r="5.5" fill="' +
            col +
            '" stroke="white" stroke-width="1.4"/><text x="' +
            x(i) +
            '" y="' +
            (y(v) - 11) +
            '" fill="' +
            col +
            '" font-weight="600" text-anchor="middle">' +
            label +
            '</text>';
        svg += '<text x="' + x(i) + '" y="214" text-anchor="middle">' + r.c + '</text></g>';
      });
      return (
        '<div class="chart5"><div class="chartKey5">' +
        (limit != null ? '<span>本次门限 ' + number(limit, 4) + '</span>' : '') +
        (reserved ? '<span>预留后 ' + number(safe, 4) + '</span>' : '') +
        '<small>各档独立实测 · 批次待核</small></div><div class="scroll">' +
        svg +
        '</svg></div></div>'
      );
    }
    function searchBook(keyword) {
      book.keyword = keyword;
      book.collapsed.clear();
      drawRows();
    }

    // Page conditions are an optional editable draft. Opening never sends them to the provider.
    if (aiEntry) root.addEventListener('click', (event) => {
      if (!event.target.closest('[data-act="sceneAI"]')) return;
      event.stopImmediatePropagation();
      if (!isLive() || !lcFresh() || !freshLimits()) return;
      const detail = !summaryOnly && !$('work').hidden;
      const s = detail ? st() : book.policy;
      const ask = detail ? mode === 'ask' : boardAsk();
      const goal = detail ? (ask ? s.goal : s.chartGoal) : bookGoal();
      const context = [];
      if (detail && !validate(s)) {
        context.push(currentScene.name, '输入 ' + s.i + ' Token、输出 ' + s.o + ' Token',
          '公共前缀 ' + number(s.p * 100, 3) + '%');
        if (ask) context.push(s.byUsers ? '在线 ' + s.people + ' 人，假设 ' + s.share + '% 同时请求' : s.c + ' 并发');
      }
      if (ask) {
        if (s.model && s.model !== '*') context.push('模型 ' + s.model);
        if (s.budget && s.budget !== '*') context.push('上限 ' + s.budget + ' 卡');
      } else if (configs[s.conf]) context.push(configName(configs[s.conf]));
      if (goal === 'fast' || goal === 'bulk') context.push(''+intentName(goal)+'，首字 '+statText(s,goal,'F')+' ≤ ' + s[goal + 'F'] + ' 秒，逐 Token '+statText(s,goal,'P')+' ≤ ' + s[goal + 'P'] + ' 毫秒');
      else context.push(limitsText(s));
      if (personal) {
        const compare = !ask && bookGoals().some(g=>sceneTrialChanges(s,activeLimits(),g));
        context.push(personalTrial(s) ? (compare ? '个人试算，变更判定条件的档位以已发布建议为对照' : '个人试算') : '公网默认');
        if (s.min) context.push('最低输出吞吐 '+s.min+' Token/s');
        if (kneeOn(s)) context.push(kneeMode(s)+'，'+kRule(s));
        if (!ask) {
          context.push('时延预留 '+s.reserve+'%');
          if (s.estimate) context.push('同时请求占比 '+s.share+'%');
        } else {
          for (const [key,label] of [['path','路径'],['ver','软件版本'],['pd','部署形态']])
            if (s[key] !== '*') context.push(label+' '+s[key]);
          context.push('候选优先级 '+({balanced:'随性能模式排序',cards:'少用卡优先',eff:'单卡效率优先'})[s.ranking]);
        }
        context.push('无法使用的试算条件请单独标明');
      }
      const draft = context.length ? '请按页面条件试算' + (ask ? '可选配置' : '业务覆盖') + '。' +
        context.join('，') + '。这些是试算条件，实际需求还需核实。' : '';
      if (detail) closeScene();
      window.labAI.openScene(draft);
    }, true);

    // Summary roles share only the board projection. No scene editor, raw record or publisher handlers.
    bindColumnEvents();
    if (summaryOnly) {
      $('work').remove();
      $('modal').remove();
      const allowed = new Set(['bookMode','bGoal','fold','foldAll','clearSearch','exportBook','boardColumns','exportBoardCols']);
      const columnActions = new Set(['columnPreset','columnUp','columnDown','resetCols','saveCols']);
      const trialActions = new Set(['allStats','fillLimits','applySettings','trialReset']);
      workspace.addEventListener('click', e => {
        if (!isLive()) return;
        if (e.target === boardPanel) { closeD(); return; }
        const el = e.target.closest('[data-act]');
        if (!el) return;
        const {act,id} = el.dataset;
        if (boardPanel.hidden) {
          if ((act === 'bookMode' && !['ask','supply'].includes(id)) ||
              (act === 'bGoal' && !['fast','bulk','both'].includes(id))) return;
          if (allowed.has(act) || (act === 'settings' && personal && el.closest('#bFilter') && freshLimits()))
            boardClick(act,id);
          return;
        }
        if (!boardPanel.contains(el)) return;
        if (act === 'close') return closeD();
        if (boardPanel.dataset.scope==='columns' && columnActions.has(act)) return boardClick(act,id);
        if (!personal || boardPanel.dataset.scope!=='settings') return;
        if (trialActions.has(act)) return boardClick(act,id);
        if (act==='kChoice' && ['prefer','strict'].includes(id)) {
          $('kSelector').dataset.mode=id;
          kSync(true);
          $('kSelector').querySelector('[aria-pressed=true]')?.focus({preventScroll:true});
        }
      });
      function boardInput({target,type}) {
        if (!isLive()) return;
        if (!boardPanel.hidden) {
          if (personal && boardPanel.dataset.scope==='settings' && boardPanel.contains(target) &&
              target.id.startsWith('z')) kSync(target.matches('.latencyStat'));
          return;
        }
        if (target.id==='bSearch' && type==='input') searchBook(target.value);
        if (type==='change' && (target.id==='bStatus' || target.id==='bConf')) boardChange(target);
      }
      workspace.addEventListener('input',boardInput);
      workspace.addEventListener('change',boardInput);
      workspace.addEventListener('keydown',drawerKeys);
      startStore();
      bootBoard();
      return;
    }

    root.addEventListener('keydown', (e) => {
      if ((e.key === 'Enter' || e.key === ' ') && e.target.matches('.dot5')) {
        e.preventDefault();
        e.target.dispatchEvent(new MouseEvent('click', { bubbles: true }));
      }
    });

    function inspectChart() {
      if ($('evidence')) $('evidence').scrollIntoView({ block: 'start' });
      else notify('请先选择具有实测记录的工况。');
    }
    function clearFilter(s) {
      if (s.mode === 'supply') releaseLocks(s);
      else s.selected = null;
    }
    function setPointLoad(s, r) {
      Object.assign(s, { i: r.i, o: r.o, p: r.p, iFree: false, oFree: false });
      clearFilter(s);
    }
    root.addEventListener('input', (e) => {
      const el = e.target,
        id = el.id;
      if (managerInput(el)) return;
      if (el.closest('.kEdit')) {
        kSync();
        return;
      }
      if (el.closest('#drawerbody') && $('zestimate') && id.startsWith('z')) {
        syncOnline();
        if (id === 'zshare') $('drawerbody').scrollTop = $('drawerbody').scrollHeight;
        return;
      }
      if (id === 'bSearch') return searchBook(el.value);
      if (id === 'finder') {
        browseState.kw = el.value;
        browseState.page = 0;
        searchResults();
        return;
      }
      if (el.type !== 'number' || !id || !el.closest('#form')) return;
      const s = st();
      s[id] = el.value === '' && id === 'min' && !el.validity.badInput ? 0 : el.valueAsNumber;
      s.selected = null;

      if (id === 'i' || id === 'o') {
        s.preset = 'custom';
        clearFilter(s);
      }

      refresh(false);
    });
    root.addEventListener('change', (e) => {
      const el = e.target,
        id = el.id,
        v = el.value,
        s = st();
      if (el.matches('.latencyStat')) { kSync(true); return; }
      if (el.closest('.kEdit')) {
        kSync();
        return;
      }
      if (el.closest('#drawerbody') && $('zestimate') && id.startsWith('z')) {
        syncOnline();
        if (id === 'zestimate' && el.checked) $('drawerbody').scrollTop = $('drawerbody').scrollHeight;
        return;
      }
      if (id === 'addA' || id === 'addB') {
        updateParents(id === 'addA');
        renderPreview();
        return;
      }

      if (changeChoices(el) || boardChange(el)) return;
      if (!id || el.type === 'number' || !el.closest('#workscroll')) return;
      s.selected = null;
      if (id === 'i' || id === 'o' || id === 'p') {
        s.preset = 'custom';
        clearFilter(s);
        if (v === 'free') s[id + 'Free'] = true;
        else {
          s[id] = Number(v);
          s[id + 'Free'] = false;
        }
      } else if (id === 'needType') {
        s.byUsers = v === 'people';
      } else if (id === 'series') {
        s.series = v;
        s.g = '*';
      } else if (el.type === 'checkbox') s[id] = el.checked;
      else {
        s[id] = v;
        if (['budget', 'model', 'ver', 'pd', 'path'].includes(id)) clearFilter(s);
      }
      refresh();
      if (v === 'free') {
        $(id).focus();
        $(id).select();
      }
    });
    root.addEventListener('click', (e) => {
      let el = e.target.closest('[data-act]');
      if (signal.aborted) return;
      if (lockedRestore) {
        if (el?.dataset.act === 'recover') {
          lockedRestore = false;
          bootBoard();
        }
        return;
      }
      if (!isLive()) {
        return;
      }
      if (el?.dataset.act === 'kChoice') {
        if ($('kSelector')) {
          $('kSelector').dataset.mode = el.dataset.id;
          kSync(true);
          $('kSelector').querySelector('[aria-pressed=true]').focus({ preventScroll: true });
        }
        return;
      }

      if (e.target === $('work')) {
        closeScene();
        return;
      }
      if (e.target === $('modal')) {
        closeD();
        return;
      }
      const s = st();
      if (!el) {
        const line = e.target.closest('[data-scene]');
        if (line && !e.target.closest('.tier1,.tier2,.staticResult,.contextCell,.quickControl') && !String(window.getSelection()).trim()) {
          openScene(line.dataset.scene, line.dataset.goal);
          return;
        }
        const focus = e.target.closest('[data-choose]'),
          row = e.target.closest('[data-pair]');
        if (focus) s.selected = Number(focus.dataset.choose);
        else if (row) setDetailGoal(s, row.dataset.pair);
        else return;
        refresh(false);
        return;
      }
      const a = el.dataset.act,
        v = el.dataset.id,
        g = el.dataset.goal;

      if (choiceActions(a, v) || managerClick(a, v) || boardClick(a, v, g) !== false) return;
      switch (a) {
        case 'manualChoose':
        case 'manualConfirm':
          applyManual(v, a === 'manualConfirm');
          return;
        case 'manualAuto':
          applyManual(null);
          return;
        case 'close':
          closeD();
          return;
        case 'help':
          rules();
          return;
        case 'sampling':
          rules(true);
          return;
        case 'source':
          source();
          return;
        case 'browse':
          browse(v);
          return;
        case 'backBrowse':
          browse('', true);
          return;
        case 'page':
          browseState.page += Number(v);
          searchResults();
          $('drawerbody').scrollTop = 0;
          return;
        case 'compare':
          navContext('compare');
          return;
        case 'row':
        case 'listed':
          rowDetails(byRow(v), g, a === 'listed');
          return;
        case 'analysis':
          navContext('analysis');
          return;
        case 'plan':
          plan();
          return;
        case 'savePlan':
          downloadFile(
            'Performance_LAB_补测建议.txt',
            'Performance LAB · 补测建议\r\n' + $('drawerbody').innerText,
            'text/plain'
          );
          return;
        case 'export':
          exportCsv();
          return;

        case 'goal':
          setDetailGoal(s, v);
          s.selected = null;
          break;
        case 'lenMenu':
          s[v + 'Free'] = false;
          if (!(v === 'i' ? ticksIn : ticksOut).includes(s[v])) s[v] = v === 'i' ? 16384 : 1024;
          clearFilter(s);
          break;
        case 'selectRow':
          s.selected = Number(v);
          refresh(false);
          return;
        case 'chartGoal':
          setDetailGoal(s, v);
          refresh(false);
          return;
        case 'analyseMode':
          setDetailGoal(s, v);
          s.chartTable = true;
          refresh(false);
          inspectChart();
          return;
        case 'metric':
          s.metric = v;
          refresh(false);
          return;
        case 'plotView':
          s.chartTable = v === 'table';
          refresh(false);
          return;
        case 'lockG':
          s.g = v;
          break;
        case 'showAll':
          s.onlyPass = false;
          break;
        case 'useSeries':
          s.series = v;
          break;
        case 'useConfig':
          toCatalog(v);
          return;
        case 'useLevel':
          releaseLocks(s);
          s.byUsers = false;
          s.c = Number(v);
          s.selected = null;
          break;
        case 'useLoad':
          setPointLoad(s, byRow(v));
          break;
        case 'toSupply':
          sceneFromPoint(byRow(v), 'supply', g);
          return;
        case 'toAsk':
          sceneFromPoint(byRow(v), 'ask', g);
          return;
        default:
          return;
      }
      refresh();
    });
    function pointHover(e, on) {
      const dot = e.target.closest('[data-dot]');
      if (!dot || !ctx || !$('reading')) return;
      const s = st(),
        r = ctx.trend[Number(dot.dataset.dot)],
        k = s.metric;
      $('reading').textContent = on
        ? r.c +
          ' 并发　' +
          metrics[k][0] +
          ' ' +
          displayMetric(r, k) +
          ' ' +
          metrics[k][1] +
          '　·　' +
          (meet(r, ctx.L) ? '通过当前门限' : status(r, ctx.L).reasons.join('、')) +
          '　·　' +
          r.n +
          ' 个请求'
        : readout(s, ctx);
    }
    for (const ev of ['mouseover', 'focusin', 'mouseout', 'focusout'])
      root.addEventListener(ev, (e) => pointHover(e, ['mouseover', 'focusin'].includes(ev)));
    function drawerKeys(e) {
      if (boardPanel.hidden) return;
      if (e.key === 'Escape') {
        closeD();
        return;
      }
      if (e.key === 'Tab') {
        const nodes = Array.from(
            $('drawer').querySelectorAll(
              'button:not([disabled]), input:not([disabled]), textarea, select:not([disabled]), a[href], summary'
            )
          ).filter((el) => el.getClientRects().length),
          a = nodes[0],
          b = nodes[nodes.length - 1];
        if (e.shiftKey && (root.activeElement === a || root.activeElement === $('drawer'))) {
          e.preventDefault();
          b.focus();
        } else if (!e.shiftKey && root.activeElement === b) {
          e.preventDefault();
          a.focus();
        }
      }
    }
    root.addEventListener('keydown', (e) => {
      if (e.key === 'Enter' && e.target.dataset && e.target.dataset.gate) {
        e.target.blur();
        return;
      }
      if (sceneKeys(e)) return;
      drawerKeys(e);
      if ((e.key === 'Enter' || e.key === ' ') && e.target.classList.contains('point')) {
        e.preventDefault();
        e.target.dispatchEvent(new MouseEvent('click', { bubbles: true }));
      }
    });
    startStore();
    if (lockedRestore) lockScreen();
    else bootBoard();
  }
  return { mount, close };
})();
