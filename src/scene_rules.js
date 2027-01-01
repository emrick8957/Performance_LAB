// One immutable evidence index per render. No matching against hidden or unpublished Runs.
function createSceneRules(fixed) {
  const seconds = (ms) => (Number.isFinite(ms) ? Number((ms / 1000).toPrecision(14)) : null);
  const compactDev = (r) => String(r.dev || '设备待核').replace(/^Atlas 800I /, '');
  // A Run is immutable. Cache no more than four views, one per distinct TTFT/TPOT pair.
  const stat = (s, g, k) => s[g + k + 'Stat'] === 'avg' ? 'avg' : 'p90';
  const statText = (s, g, k) => stat(s, g, k) === 'avg' ? '平均' : 'P90';
  const views = new Map();
  function view(s, g) {
    const f = stat(s, g, 'F'), t = stat(s, g, 'P'), key = f + '/' + t;
    if (!views.has(key)) {
      const all = fixed.map(r => ({
        ...r, p90F:r.f, p90P:r.t, fStat:f, tStat:t,
        f:f === 'avg' ? r.avgF : r.f, t:t === 'avg' ? r.avgP : r.t,
      }));
      views.set(key, {...evidenceIndex(all), all});
    }
    return views.get(key);
  }
  function tailWarning(r, L) {
    if (!r || !L) return '';
    const parts = [];
    if (r.fStat === 'avg' && Number.isFinite(r.f) && r.f <= L.f + 1e-8 && r.p90F > L.f + 1e-8) parts.push('TTFT');
    if (r.tStat === 'avg' && Number.isFinite(r.t) && r.t <= L.t + 1e-8 && r.p90P > L.t + 1e-8) parts.push('TPOT');
    return parts.length ? parts.join('、') + ' 平均达标，P90 超限' : '';
  }
  function missingStat(r) {
    return [['f', 'TTFT'], ['t', 'TPOT']]
      .filter(([k]) => !Number.isFinite(r[k]) || r[k] < 0)
      .map(([k, n]) => '缺少有效的 ' + n + (r[k + 'Stat'] === 'avg' ? ' 平均值' : ' P90')).join('、');
  }
  function checkFact(r) {
    const pos = (n) => Number.isSafeInteger(n) && n > 0,
      ok = (v) => typeof v === 'string' && !!v.trim() && !/^(?:unknown|未知|待核|—|缺失|未填写)$/i.test(v.trim());
    if (!r.runId || !r.active) return '缺少活动 Run 标识';
    if (!pos(r.i) || !pos(r.o) || !Number.isFinite(r.p) || r.p < 0 || r.p > 1) return '设计负载待核';
    if (!pos(r.n) || !pos(r.c) || r.n < r.c || r.ncConflict) return '请求数或并发待核';
    for (const [field, label] of [
      ['rate', '请求速率'],
      ['g', '前缀数量'],
    ]) {
      if (!Number.isFinite(r[field]) || r[field] < 0 || (field === 'g' && !Number.isSafeInteger(r.g)))
        return label + '待核';
    }
    if (
      ![r.model, r.ver, r.dev].every(ok) ||
      !['MA', '昇腾', 'MA_SERVICE', 'ASCEND_NATIVE'].includes(r.path) ||
      !['PD混部', 'PD分离'].includes(r.deploy)
    )
      return '配置身份待核';
    if (!pos(r.cards)) return '总卡数待核';
    if (r.deploy === 'PD分离' && (![r.pi, r.di, r.pc, r.dc].every(pos) || r.pc + r.dc !== r.cards))
      return 'P/D 卡数或实例待核';
    if (r.deploy === 'PD分离' && (r.pc % r.pi || r.dc % r.di))
      return 'P/D 卡数无法按各自实例数整除，需核实配置';
    if (r.configConflict) return '冻结配置待核';
    if (r.o === 1) return 'TPOT 不适用';
    if ([r.f, r.t, r.out].some((n) => !Number.isFinite(n) || n < 0)) return missingStat(r) || '指标待核';
    return '';
  }
  function evidenceIndex(input) {
    // Resolve identity BEFORE applying customer filters. A contradictory identity must remain ineligible in every group.
    const issues = new Map(),
      rows = [],
      ignored = [];
    const signature = (r) =>
      JSON.stringify([
        setup(r),
        r.i,
        r.o,
        r.p,
        r.n,
        r.c,
        r.g,
        r.rate,
        r.f, r.t, r.avgF, r.avgP, r.p90F, r.p90P,
        r.out,
        r.per,
        r.qps,
        r.file,
        r.batchId,
        r.frozenId,
        checkFact(r),
      ]);
    for (const refs of pack(input, (r) => r.runId)) {
      const r = refs[0];
      rows.push(r);
      ignored.push(...refs.slice(1));
      const mismatch = refs.some((x) => signature(x) !== signature(r));
      const reason = mismatch ? '同一证据内容冲突' : checkFact(r);
      if (reason) issues.set(r, reason);
    }
    for (const group of pack(rows, (r) => JSON.stringify([setup(r), r.i, r.o, r.p, r.n, r.c, r.g, r.rate]))) {
      if (group.length < 2) continue;
      const accepted = group.filter(
        (r) => r.approvedRepresentative === true && r.active === true && r.runId && r.releaseId && !issues.has(r)
      );
      for (const r of group)
        if (!issues.has(r) && !(accepted.length === 1 && r === accepted[0]))
          issues.set(r, accepted.length === 1 ? '非治理代表' : '同档多条待核');
    }
    return { rows, issues, ignored };
  }
  function batchState(rows) {
    if (!rows.length) return 'empty';
    if (rows.some((r) => !r.file && !r.runId)) return 'missing';
    if (
      new Set(rows.map((r) => r.batchId).filter(Boolean)).size > 1 ||
      new Set(rows.map((r) => r.frozenId).filter(Boolean)).size > 1
    )
      return 'split';
    if (
      rows.every(
        (r) => r.runId && r.batchId && r.frozenId && r.releaseId && r.active === true && r.batchVerified === true
      )
    )
      return 'verified';
    if (new Set(rows.map((r) => r.file)).size > 1) return 'split';
    return 'unverified';
  }
  function reversal(rows, L) {
    const ok = (r) => r.f <= L.f + 1e-8 && r.t <= L.t + 1e-8;
    for (const hi of rows.filter(ok)) {
      const lo = rows.find((x) => x.c < hi.c && !ok(x));
      if (lo) return { lo, hi, metric: lo.f > L.f + 1e-8 ? 'f' : 't' };
    }
    return null;
  }
  function scaled6(values) {
    const pairs = values.map((value) => {
      const [mantissa, exponent = '0'] = String(value).toLowerCase().split('e');
      const [whole, fraction = ''] = mantissa.split('.');
      return [BigInt(whole + fraction), Number(exponent) - fraction.length];
    });
    const min = Math.min(...pairs.map((pair) => pair[1]));
    return pairs.map(([n, e]) => n * 10n ** BigInt(e - min));
  }

  /* Evaluate the two interval thresholds independently, then apply latency limits.
   Only observations of the same load, configuration, N/C and rate form a series. */
  function kneeDefaults() {
    return { gainOn: false, delayOn: false, kGain: 60, kDelay: 50, kMode: 'prefer' };
  }
  function kneeOn(p) {
    return !!(p?.gainOn || p?.delayOn);
  }
  function kneeValidate(p) {
    if (typeof p.gainOn !== 'boolean' || typeof p.delayOn !== 'boolean' || !['prefer', 'strict'].includes(p.kMode))
      return '请确认拐点规则及推荐策略。';
    if (!Number.isFinite(p.kGain) || p.kGain < 0 || p.kGain > 100) return '并发增长收益率阈值应为 0～100%。';
    if (!Number.isFinite(p.kDelay) || p.kDelay < 0 || p.kDelay > 1000) return 'TTFT 增幅阈值应为 0～1000%。';
    return '';
  }
  function kneeMode(p) {
    return !kneeOn(p) ? '关闭' : p.kMode === 'strict' ? '严格限制在拐点前' : '优先避开拐点';
  }
  function kRule(p) {
    return [p.gainOn ? '收益率 < ' + p.kGain + '%' : '', p.delayOn ? 'TTFT 增幅 > ' + p.kDelay + '%' : '']
      .filter(Boolean)
      .join(' · ');
  }
  function kSpan(z) {
    return z ? z.x + ' → ' + z.y : '—';
  }
  function kPercent(v) {
    return Number.isFinite(v) ? number(v, 2) + '%' : '—';
  }
  function kSource(row) {
    return row.batchId && row.frozenId ? JSON.stringify([row.batchId, row.frozenId]) : row.file || '';
  }

  function kInterval(a, b, p) {
    const dx = 100 * ((b.c - a.c) / a.c);
    const values = (key, scope) => {
      const u = a[key],
        v = b[key],
        sa = a.scopes?.[scope],
        sb = b.scopes?.[scope];
      if (sa != null || sb != null || a.scopes || b.scopes) {
        if (!sa || !sb || /^(未知|unknown|待核|—)$/i.test(sa) || /^(未知|unknown|待核|—)$/i.test(sb))
          return { why: '缺少可核验的统计口径' };
        if (sa !== sb) return { why: '前后两档的统计口径不同' };
      }
      if (!Number.isFinite(u) || !Number.isFinite(v) || u < 0 || v < 0)
        return { why: '在 ' + (!Number.isFinite(u) || u < 0 ? a.c : b.c) + ' 并发时缺失或异常' };
      if (u === 0) return { why: '起点为零，无法计算增幅' };
      const pct = 100 * ((v - u) / u);
      if (!Number.isFinite(pct)) return { why: '增幅待核' };
      return { pct };
    };
    const q = values('qps', 'qps'),
      t = values('f', a.fStat === 'avg' ? 'ttft' : 'ttft90');
    const gain = Number.isFinite(q.pct) ? (q.pct * a.c) / (b.c - a.c) : null;
    const z = {
      x: a.c,
      y: b.c,
      a,
      b,
      dx,
      q: q.pct ?? null,
      gain: Number.isFinite(gain) ? gain : null,
      delay: t.pct ?? null,
      yieldFlag: false,
      delayFlag: false,
      flags: [],
      missing: [],
    };
    if (p.gainOn) {
      if (z.gain == null) z.missing.push('QPS ' + (q.why || '收益待核'));
      else {
        const [u, v] = scaled6([a.qps, b.qps]),
          [i, j] = scaled6([a.c, b.c]),
          [hundred, cut] = scaled6([100, p.kGain]);
        z.yieldFlag = hundred * (v - u) * i < cut * (j - i) * u;
        if (z.yieldFlag) z.flags.push('收益递减');
      }
    }
    if (p.delayOn) {
      if (z.delay == null) z.missing.push((a.fStat === 'avg' ? 'TTFT 平均 ' : 'TTFT P90 ') + (t.why || '时延待核'));
      else {
        const [u, v] = scaled6([a.f, b.f]),
          [hundred, cut] = scaled6([100, p.kDelay]);
        z.delayFlag = hundred * (v - u) > cut * u;
        if (z.delayFlag) z.flags.push('时延劣化');
      }
    }
    return z;
  }

  function kState(t, c) {
    if (!t) return 'off';
    if (t.reason || !Number.isFinite(c)) return 'unknown';
    if (!t.first) return 'clear';
    return c >= t.first.y ? 'risk' : 'before';
  }
  // A stored choice is not proof that a level is still safe under the current trial.
  function strictKneeReason(a, r) {
    if (!a.scan?.strict) return '';
    if (a.problem) return '低档超限后又达标，需复测';
    const state = kState(a.scan, r.c);
    if (state === 'unknown') return '拐点待核';
    return state === 'risk' ? '触及或超过拐点' : '';
  }
  function kStatus(t, c) {
    if (t?.reason) return t.reason;
    return {
      off: '未启用',
      unknown: '缺少目标并发',
      risk: '触及或超过拐点候选',
      before: '拐点候选前',
      clear: '未触发',
    }[kState(t, c)];
  }

  function kRank(t, r) {
    const state = kState(t, r?.c);
    return state === 'risk' ? 2 : state === 'unknown' || t?.trendOnly ? 1 : 0;
  }
  function kDemand(s, c, raw) {
    const scans = new Map(),
      excluded = new Map();
    if (kneeOn(s))
      for (const r of raw) {
        const scan = kneeScan(s, kTrend(c.check, r, s), c.check);
        scans.set(r, scan);
        if (s.kMode === 'strict' && kRank(scan, r))
          excluded.set(
            r,
            scan.reason || (scan.trendOnly ? kBoundary(scan) + '，严格模式暂缓' : '拐点限制，保留实测')
          );
      }
    return { scans, excluded };
  }
  function kCapacity(s, t, usable, blocked, g, observation) {
    const safe = usable.filter((r) => kRank(t, r) === 0);
    const economic =
      blocked || t.reason
        ? null
        : [...safe].sort((a, b) => (g === 'fast' ? b.c - a.c : b.out - a.out) || a.c - b.c)[0] || null;
    const choice = blocked ? null : economic || (s.kMode === 'prefer' ? observation : null);
    const held = !blocked && !!observation && !choice;
    const fallback = !blocked && !!choice && !economic;
    return { pick: choice, economic, held, fallback };
  }
  function kFlag(c, r) {
    const t = c.scans?.get(r);
    return t ? kStatus(t, r?.c) : '';
  }
  function kScoreDiff(c, r, a) {
    return r && a && c.scans?.size && kRank(c.scans.get(r), r) !== kRank(c.scans.get(a), a);
  }
  function kBlocked(c) {
    return c.rejected?.length > 0;
  }
  function kScanFor(s, c, r, g) {
    if (!kneeOn(s)) return null;
    if (s.mode === 'supply') return c.pair.find((a) => a.goal === g)?.scan || null;
    return c.scans?.get(r || c.pick || c.rejected?.[0] || c.focus) || null;
  }

  /* 同工况趋势。按需匹配的目标点仍保留精确采样身份，G 只在手动限定时缩小趋势范围。 */
  function kTrend(check, r, s = {}) {
    if (!r) return [];
    const lockG = !!s.series || (s.requireG != null && s.requireG !== '*');
    return check.rows
      .filter(
        (t) =>
          cmpLoad(r, t) && contextMatches(s, t) &&
          setup(t) === setup(r) &&
          rateKey(t) === rateKey(r) &&
          (!lockG || t.g === r.g) &&
          kSource(t) === kSource(r) &&
          check.issues.get(t) !== '非治理代表'
      )
      .sort((a, b) => a.c - b.c);
  }
  function pointIssue(rows, check) {
    const first = rows[0];
    if (!first) return '找不到对应工况的实测记录';
    for (const r of rows) {
      const msg = check?.issues?.get(r) || checkFact(r);
      if (msg) {
        let detail = msg;
        if (msg === '指标待核')
          detail =
            [
              ['f', r.fStat === 'avg' ? 'TTFT 平均' : 'TTFT P90'],
              ['t', r.tStat === 'avg' ? 'TPOT 平均' : 'TPOT P90'],
              ['out', '输出吞吐'],
            ]
              .filter(([k]) => !Number.isFinite(r[k]) || r[k] < 0)
              .map(([, x]) => x)
              .join('、') + ' 缺失或异常';
        if (msg === '配置身份待核') {
          const where = [
            ['模型', r.model],
            ['软件版本', r.ver],
            ['设备', r.dev],
            ['测试路径', ['MA', '昇腾', 'MA_SERVICE', 'ASCEND_NATIVE'].includes(r.path)],
            ['部署方式', ['PD混部', 'PD分离'].includes(r.deploy)],
          ]
            .filter(([, v]) => !v || /^(unknown|未知|—|待核)$/i.test(String(v)))
            .map(([n]) => n);
          detail = where.length ? where.join('、') + '缺失或无法识别' : '配置标识冲突，请核对模型及部署信息';
        }
        if (msg === '同档多条待核') detail = '同一并发有多条记录，请确认唯一的代表记录';
        if (msg === '设计负载待核') detail = '输入或输出长度无效，或公共前缀比例超出 0～1';
        if (msg === '前缀数量待核') detail = 'G 缺失或冲突，请核对原始前缀数量';
        if (msg === '请求数或并发待核') detail = '请求数 N 或并发 C 无效，无法确认 N/C';
        return '第 ' + r.row + ' 行（' + (r.c ?? '未知') + ' 并发）' + detail;
      }
    }
    const fields = [
      ['模型', (r) => r.model],
      ['软件版本', (r) => r.ver],
      ['路径', (r) => r.path],
      ['设备', (r) => r.dev],
      ['卡数', (r) => r.cards],
      ['部署', (r) => r.deploy],
      ['配置', setup],
      ['输入长度', (r) => r.i],
      ['输出长度', (r) => r.o],
      ['前缀比例', (r) => r.p],
      ['N/C', ncValue],
      ['请求速率 R', (r) => r.rate],
    ];
    for (const [label, fn] of fields) {
      const diff = rows.find((r) => fn(r) !== fn(first));
      if (diff)
        return (
          label +
          '不同（' +
          (label === '配置'
            ? '第 ' + first.row + '、' + diff.row + ' 行，请核对部署规格、精度与并行参数'
            : fn(first) + ' 与 ' + fn(diff)) +
          '），请分组查看'
        );
    }
    const dup = rows.find((r, i) => i && r.c === rows[i - 1].c);
    if (dup) return dup.c + ' 并发有多条实测，请限定 G 或核对该档的代表记录';
    return '';
  }

  // A different import prevents a joint trend, but does not change the verdict of a
  // unique, valid measured level. Reject mismatched conditions and duplicates first.
  function checkSeries(rows, check, batch) {
    const issue = pointIssue(rows, check);
    if (issue) return { reason: issue };
    if (batch === 'split') {
      if (uniq(rows.map((r) => r.batchId).filter(Boolean)).length > 1)
        return { reason: '导入批次不同，仅逐档统计', differentImports: true };
      const label = uniq(rows.map((r) => r.frozenId).filter(Boolean)).length > 1 ? '冻结配置' : '来源文件';
      return { reason: label + '不同，请按相同' + label + '分别核对' };
    }
    return { reason: batch === 'missing' ? '缺少实测来源，请核对文件或 Run 编号' : '' };
  }
  function kneeScan(s, points, check, mixed = false) {
    if (!kneeOn(s)) return null;
    const rows = points.slice().sort((a, b) => a.c - b.c),
      batch = batchState(rows);
    const gs = uniq(rows.map((r) => r.g)).sort(numSort);
    const t = {
      rows,
      strict: s.kMode === 'strict',
      spans: [],
      first: null,
      reason: '',
      batch,
      gs,
      mixed: mixed || gs.length > 1,
      firstGain: null,
      firstDelay: null,
    };
    t.trendOnly = t.mixed || batch !== 'verified';
    const series = checkSeries(rows, check, batch);
    t.reason = series.differentImports ? '导入批次不同，无法跨批次判定拐点' : series.reason;
    if (t.reason) return t;
    if (rows.length < 2) {
      const locked =
        s.mode === 'supply'
          ? s.g != null && s.g !== '*'
          : (s.requireG != null && s.requireG !== '*') || !!s.series;
      t.reason =
        (locked ? '已限定 G = ' + rows[0].g + '，' : '') +
        '仅有 ' +
        rows[0].c +
        ' 并发一档，至少需要两个不同的并发档';
      return t;
    }
    t.spans = rows.slice(1).map((b, i) => kInterval(rows[i], b, s));
    t.first = t.spans.find((z) => z.flags.length) || null;
    t.firstGain = t.spans.find((z) => z.yieldFlag) || null;
    t.firstDelay = t.spans.find((z) => z.delayFlag) || null;
    const gap = t.spans.find((z) => z.missing.length);
    if (gap) t.reason = kSpan(gap) + ' 并发的 ' + gap.missing.join('、') + '，请核对这两档原始指标';
    return t;
  }
  function kBoundary(t) {
    if (!t) return '';
    const notes = [];
    if (t.mixed) notes.push('前缀数量 G 随并发变化（' + t.gs.length + ' 种）');
    if (t.batch === 'unverified') notes.push('同一测试批次及冻结配置未核验');
    return notes.join('，');
  }
  function kReason(t) {
    if (!t) return '';
    const why = t.reason || (t.first ? kSpan(t.first) + ' · ' + t.first.flags.join('、') : '已测区间内未触发');
    return why + (!t.reason && t.trendOnly ? ' · 仅供趋势参考（' + kBoundary(t) + '）' : '');
  }
  function kTest(t) {
    if (!t) return '';
    if (t.reason)
      return (
        t.reason +
        '。' +
        (t.rows.length === 1
          ? '可按相同 N/C 和请求速率补测相邻档，或检查采样范围。'
          : '解决上述问题后再核对相邻档。')
      );
    const z = t.first;
    if (!z) return '';
    const mid = Math.floor((z.x + z.y) / 2);
    const g = t.mixed
      ? t.rows.every((r) => r.g === r.c)
        ? '按本组 G = 并发数的方式采样，并另做固定 G 的对照。'
        : '记录各档 G，另做固定 G 的对照。'
      : '保持前缀数量 G 不变。';
    return (
      (z.y - z.x > 1 ? '在 ' + kSpan(z) + ' 间补测 ' + mid + ' 并发。' : '复测 ' + z.x + '、' + z.y + ' 并发。') +
      '保持配置、负载、N/C 和请求速率一致。' +
      g
    );
  }
  function failReason(rows, L) {
    if (!rows.length) return '暂无实测';
    const count = (k, test) => rows.filter((r) => test(r[k])).length;
    const all = rows.length;
    if (count('f', (v) => v > L.f) === all) return '各档 TTFT ' + L.fLabel + ' 均超过 ' + number(seconds(L.f), 5) + ' s';
    if (count('t', (v) => v > L.t) === all) return '各档 TPOT ' + L.tLabel + ' 均超过 ' + number(L.t, 4) + ' ms';
    if (count('out', (v) => v < L.out) === all) return '各档输出吞吐均低于 ' + L.out + ' Token/s';
    return '没有同时通过全部门限的实测档';
  }
  function capAudit(s, c, g) {
    const L = limits(s, g),
      safe = limits(s, g, s.reserve),
      check = c.check || evidenceIndex(c.rows);
    const rows = c.rows.slice().sort((a, b) => a.c - b.c);
    const pending = rows.filter((r) => check.issues.has(r)),
      trusted = rows.filter((r) => !check.issues.has(r));
    const pass = trusted.filter((r) => meet(r, L)),
      usable = trusted.filter((r) => meet(r, safe));
    const batch = batchState(trusted),
      mixed = c.mixed || uniq(rows.map((r) => r.g)).length > 1;
    const { reason: invalid, differentImports = false } = checkSeries(rows, check, batch);
    const inconsistent = !!invalid,
      eligiblePoints = !inconsistent || differentImports;
    const rawBreak = inconsistent ? null : reversal(trusted, L),
      safeBreak = inconsistent ? null : reversal(trusted, safe);
    const problem = rawBreak || safeBreak,
      irregular = !!problem;
    const highest = eligiblePoints ? pass.at(-1) || null : null;
    const best = (arr) =>
      arr.slice().sort((a, b) => (g === 'fast' ? b.c - a.c : b.out - a.out) || a.c - b.c)[0] || null;
    const observation = eligiblePoints ? best(usable) : null;
    const trendOnly = mixed || batch !== 'verified',
      blocked = inconsistent || trendOnly || irregular;
    const scan = kneeScan(s, rows, check, mixed);
    const { pick, economic, held, fallback } = scan
      ? kCapacity(s, scan, usable, blocked, g, observation)
      : { pick: blocked ? null : observation, economic: null, held: false, fallback: false };
    const ref =
      scan && !scan.reason && !irregular ? best(usable.filter((r) => !scan.first || r.c <= scan.first.x)) : null;
    const suggested = pick || (!inconsistent && trendOnly && !held ? ref : null);
    const next = highest && rows.find((r) => r.c > highest.c);
    let info =
      invalid ||
      (problem
        ? (rawBreak ? '预留前' : '预留后') + '低档超限，复测 ' + problem.lo.c + '、' + problem.hi.c
        : !highest
          ? failReason(trusted, L)
          : !observation
            ? '预留后' + failReason(trusted, safe)
            : scan?.reason
              ? rows.length === 1
                ? '单档达标，未计算拐点'
                : scan.reason
              : mixed
                ? 'G 随并发变化，仅供趋势参考'
                : batch !== 'verified'
                  ? trusted.length === 1
                    ? '仅测一档，批次未核验'
                    : '批次未核验，仅供趋势参考'
                  : trusted.length === 1
                    ? '仅测一档'
                    : !next
                      ? '更高档未测'
                      : next.c + ' 并发' + status(next, L).reasons.join('、'));
    if (held) info = scan.reason ? scan.reason + '，严格模式暂缓' : '拐点前没有达标档';
    else if (fallback) info = scan.reason ? scan.reason + '，保留单点候选' : '仅拐点后达标，提示风险';
    else if (scan && pick && scan.first) info = '优先选 ' + kSpan(scan.first) + ' 之前的实测档';
    return {
      rows, check, scan,
      economic,
      ref,
      suggested,
      trendOnly,
      mixed,
      invalid,
      differentImports,
      eligiblePoints,
      held,
      fallback,
      goal: g,
      L,
      safe,
      pass,
      usable,
      pick,
      highest,
      next,
      blocked,
      irregular,
      info,
      batch,
      pending,
      observation,
      rawBreak,
      safeBreak,
      problem,
    };
  }

  const byRow = (id) => fixed[Number(id) - 1];
  const uniq = (a) => Array.from(new Set(a));
  const numSort = (a, b) => a - b;
  const pack = (a, fn) => {
    const m = new Map();
    for (const r of a) {
      let k = fn(r);
      if (!m.has(k)) m.set(k, []);
      m.get(k).push(r);
    }
    return Array.from(m.values());
  };
  const number = (v, d = 2) =>
    v == null || !Number.isFinite(Number(v))
      ? '—'
      : Number(v).toLocaleString('en-US', { maximumFractionDigits: d });
  const fixedN = (v, d = 2) =>
    v == null || !Number.isFinite(Number(v))
      ? '—'
      : Number(v).toLocaleString('en-US', { minimumFractionDigits: d, maximumFractionDigits: d });
  const token = (v) => (!Number.isFinite(v) ? '—' : v % 1024 === 0 ? v / 1024 + 'K' : number(v, 0));
  const percent = (v) => (Number.isFinite(v) ? number(100 * v, 2) + '%' : '—');
  const topo = (r) =>
    r.deploy === 'PD混部'
      ? 'PD 混部'
      : r.deploy === 'PD分离' && r.pi && r.di
        ? r.pi + 'P' + r.di + 'D'
        : '部署待核';
  const hw = (r) => r.dev + ' · ' + r.cards + ' 卡 · ' + topo(r);
  const setup = (r) =>
    JSON.stringify([
      r.model,
      r.ver,
      r.path,
      r.dev,
      r.product,
      r.cards,
      r.deploy,
      r.pi,
      r.di,
      r.pc,
      r.dc,
      r.context,
      r.quant,
      r.parallel,
    ]);
  const configs = pack(fixed, setup)
    .map((a) => a[0])
    .sort(
      (a, b) =>
        b.cards - a.cards ||
        b.model.localeCompare(a.model) ||
        a.path.localeCompare(b.path) ||
        setup(a).localeCompare(setup(b))
    );
  const configIndexes = new Map(configs.map((r, i) => [setup(r), i]));
  const facts = evidenceIndex(fixed);
  const ident = (r) => configIndexes.get(setup(r)) ?? -1;
  const mainId = 0;
  const intentName = (id) => (id === 'fast' ? '低时延' : '高吞吐');

  function ncValue(r) {
    if (!Number.isSafeInteger(r.n) || r.n < 1 || !Number.isSafeInteger(r.c) || r.c < 1) return '待核';
    let a = r.n,
      b = r.c;
    while (b) {
      let t = b;
      b = a % b;
      a = t;
    }
    return r.c === a ? String(r.n / a) : r.n / a + '/' + r.c / a;
  }
  const rateKey = (r) => ncValue(r) + '|' + r.rate;
  const testKey = (r, m) => rateKey(r) + (m === 'ask' ? '|' + r.g : '');
  const loadName = (s) => [token(s.i) + ' 输入', token(s.o) + ' 输出', '公共前缀 ' + percent(s.p)].join(' · ');
  function base(mode) {
    return {
      ...kneeDefaults(),
      preset: 'doc',
      i: 16384,
      o: 1024,
      p: 0,
      c: 32,
      people: 160,
      byUsers: false,
      share: 20,
      estimate: false,
      mode,
      goal: 'fast',
      fastFStat: 'p90', fastPStat: 'p90', bulkFStat: 'p90', bulkPStat: 'p90',
      fastF: 5,
      fastP: 20,
      bulkF: 5,
      bulkP: 50,
      min: 0,
      reserve: 0,
      model: '*',
      path: '*',
      ver: '*',
      budget: '*',
      pd: '*',
      conf: mainId,
      series: '',
      g: '*',
      metric: 't',
      selected: null,
      chartGoal: 'fast',
      expand: false,
      chartTable: false,
      onlyPass: false,
      ranking: 'balanced',
      requireG: '*',
      requireR: '*',
    };
  }

  const req = (s) => (s.byUsers ? Math.ceil((s.people * s.share) / 100 - 1e-10) : s.c);
  const people = (s, n) => Math.floor((100 * n) / s.share + 1e-9);
  const limits = (s, g, res = 0) => ({
    f: (1000 * s[g + 'F'] * (100 - res)) / 100,
    t: (s[g + 'P'] * (100 - res)) / 100,
    fLabel: statText(s, g, 'F'), tLabel: statText(s, g, 'P'),
    out: s.min,
  });
  const status = (r, L) => {
    if (!r) return { pass: false, reasons: ['无实测'] };
    const reasons = [];
    if (r.o === 1) reasons.push('TPOT 不适用');
    else if (
      !Number.isFinite(r.f) ||
      !Number.isFinite(r.t) ||
      !Number.isFinite(r.out) ||
      Math.min(r.f, r.t, r.out) < 0
    )
      reasons.push(missingStat(r) || '指标待核');
    else {
      if (r.f > L.f + 1e-8) reasons.push('首字超限');
      if (r.t > L.t + 1e-8) reasons.push('逐字超限');
      if (r.out < L.out - 1e-8) reasons.push('吞吐不足');
    }
    return { pass: !reasons.length, reasons };
  };
  const meet = (r, L) => status(r, L).pass;
  const worst = (r, L) =>
    [r?.f, r?.t].every((x) => Number.isFinite(x) && x >= 0) ? Math.max(r.f / L.f, r.t / L.t) : NaN;
  const pctMargin = (r, L) => (Number.isFinite(worst(r, L)) ? 100 * (1 - worst(r, L)) : null);
  function eligible(s, r) {
    if (s.mode === 'supply') return ident(r) === s.conf;
    return (
      (s.model === '*' || s.model === r.model) &&
      (s.path === '*' || s.path === r.path) &&
      (s.ver === '*' || s.ver === r.ver) &&
      (s.budget === '*' || r.cards <= Number(s.budget)) &&
      (s.pd === '*' || s.pd === topo(r))
    );
  }
  const cmpLoad = (s, r) => s.i === r.i && s.o === r.o && s.p === r.p;
  // Compare G with each measured C before forming series. Unknown G never equals zero.
  const targetG = (mode, c) => ({ none: 0, high: 1, quarter: c / 4, solo: c })[mode];
  const contextMatches = (s, r) => !s.contextMode || s.contextMode === 'auto' ||
    (Number.isSafeInteger(r.g) && r.g === targetG(s.contextMode, r.c));
  function scope(s, goal = s.mode === 'ask' ? s.goal : s.chartGoal) {
    const check = view(s, goal);
    const env = check.rows.filter(
        (r) => eligible(s, r) && (s.mode === 'ask' || check.issues.get(r) !== '非治理代表')
      ),
      items = env.filter((r) => cmpLoad(s, r) && contextMatches(s, r)),
      ask = s.mode === 'ask',
      target = req(s);
    const series = pack(items, (r) => testKey(r, s.mode))
      .map((rows) => {
        const a = rows[0],
          count = rows.filter((r) => r.c === target).length;
        return {
          id: testKey(a, s.mode),
          rows,
          nc: a.n > 0 && a.c > 0 ? a.n / a.c : undefined,
          g: a.g,
          rate: a.rate,
          count,
          levels: uniq(rows.map((r) => r.c)).length,
        };
      })
      .sort(
        (a, b) =>
          b.levels - a.levels || b.rows.length - a.rows.length || b.nc - a.nc || a.rate - b.rate || a.g - b.g
      );
    if (ask) return { check, env, items, series, target, mixed: false, gs: [], g: '*' };
    const current = s.series ? series.find((a) => a.id === s.series) : series[0];
    const gs = current ? uniq(current.rows.map((r) => r.g)).sort(numSort) : [];
    const g = s.g;
    const rows = current
      ? current.rows.filter((r) => g === '*' || r.g === Number(g)).sort((a, b) => a.c - b.c)
      : [];
    const mixed = g === '*' && gs.length > 1;
    return { check, env, items, series, current, gs, g, rows, mixed, target };
  }
  const capacity = capAudit;

  function calculate(s) {
    const c = scope(s);
    if (s.mode === 'ask') return demandEvaluation(s, c);
    const pair = ['fast', 'bulk'].map(g => capacity(s,
        view(s, g) === c.check ? c : scope(s, g), g)),
      chosen = pair.find((a) => a.goal === s.chartGoal);
    const focus =
      chosen.suggested || chosen.problem?.hi || chosen.observation || chosen.highest || c.rows[0] || null;
    return { ...c, pair, chosen, L: chosen.L, focus, trend: c.rows, pick: chosen.pick };
  }
  function validate(s) {
    const ask = s.mode === 'ask';
    if (['fastFStat','fastPStat','bulkFStat','bulkPStat'].some(k => s[k] !== undefined && !['p90','avg'].includes(s[k])))
      return '请选择平均值或 P90。';
    if (![s.i, s.o].every((n) => Number.isSafeInteger(n) && n > 0)) return '请填写大于 0 的整数 Token 长度。';
    if (
      ask &&
      (!Number.isSafeInteger(s.byUsers ? s.people : s.c) ||
        (s.byUsers ? s.people : s.c) < 1 ||
        (s.byUsers ? s.people : s.c) > 10000000)
    )
      return '需求数量应为 1 到 10,000,000 之间的整数。';
    if ((ask ? s.byUsers : s.estimate) && (!Number.isFinite(s.share) || s.share <= 0 || s.share > 100))
      return '同时请求占比应大于 0 且不超过 100%。';
    if (
      (ask ? [s.goal] : ['fast', 'bulk']).some(
        (g) => ![s[g + 'F'], s[g + 'P']].every((x) => Number.isFinite(x) && x > 0 && x <= 1e7)
      )
    )
      return '时延门限请填写大于 0 的有效数字。';
    if (!Number.isFinite(s.min) || s.min < 0) return '最低输出吞吐不能为负数。';
    return '';
  }

  // Only exact demand observations can become recommendations.
  const validLock = (v, int) =>
    v != null && /^\d+(\.\d+)?$/.test(String(v)) && Number.isFinite(+v) && (!int || Number.isSafeInteger(+v))
      ? String(+v)
      : '*';
  const hasLocks = (s) => s.mode === 'ask' && !!(s.series || s.requireG !== '*' || s.requireR !== '*');
  const locksOf = (s) => ({
    series: s.series || '',
    g: s.g == null ? '*' : String(s.g),
    requireG: s.requireG == null ? '*' : String(s.requireG),
    requireR: s.requireR == null ? '*' : String(s.requireR),
  });
  function releaseLocks(s) {
    s.series = '';
    s.requireG = s.requireR = s.g = '*';
    s.selected = null;
  }
  const conditionOK = (s, a) =>
    (s.requireG === '*' || Number(s.requireG) === a.g) && (s.requireR === '*' || Number(s.requireR) === a.rate);
  const rankOrder = (s) =>
    Array.from(
      new Set([
        ...(s.ranking === 'cards' ? ['cards'] : s.ranking === 'eff' ? ['per'] : []),
        ...(s.goal === 'fast' ? ['margin'] : ['out']),
        'cards',
        'out',
      ])
    );
  const rankTitle = { margin: '时延余量', out: '输出吞吐', cards: '卡数', per: '单卡输出' };
  const keyScore = (r, k, L) => (k === 'margin' ? pctMargin(r, L) : k === 'cards' ? -r.cards : r[k]);
  function sortAsk(s, L, stable = true) {
    const keys = rankOrder(s);
    return (a, b) => {
      for (const k of keys) {
        const diff = keyScore(b, k, L) - keyScore(a, k, L);
        if (diff) return diff;
      }
      return stable ? a.row - b.row : 0;
    };
  }
  const sampleText = (r) => 'N/C ' + ncValue(r) + ' · R ' + (r.rate ?? '待核') + ' · G ' + (r.g ?? '待核');
  const groupOf = (c, r) => r && c.groupsAll.find((a) => a.id === testKey(r, 'ask'));
  const groupName = (c, r) => (r ? groupOf(c, r).label + '组' : '');
  const letter = (i) => (i < 26 ? String.fromCharCode(65 + i) : String(i + 1));
  function demandEvaluation(s, c) {
    const L = limits(s, s.goal),
      usual = sortAsk(s, L),
      target = c.target,
      rawExact = c.items.filter((r) => r.c === target);
    const { scans, excluded } = kDemand(s, c, rawExact);
    const priority = (a, b) => kRank(scans.get(a), a) - kRank(scans.get(b), b);
    const order = (a, b) => priority(a, b) || usual(a, b);
    const pending = [],
      why = new Map();
    const groupsAll = c.series
      .filter((a) => a.count)
      .slice()
      .sort((a, b) => a.nc - b.nc || a.rate - b.rate || a.g - b.g)
      .map((a, i) => {
        const arr = a.rows.filter((r) => r.c === target);
        const points = pack(arr, (r) => r.row).map((xs) => xs[0]);
        for (const r of points) {
          let msg =
            c.check.issues.get(r) ||
            (s.ranking === 'eff' && (!Number.isFinite(r.per) || r.per < 0) ? '单卡输出待核' : '');

          const st = status(r, L);
          if (!msg && !st.pass && st.reasons.some((x) => /待核|不适用/.test(x))) msg = st.reasons[0];
          if (msg) why.set(r, msg);
        }
        const passed = points.filter((r) => !why.has(r) && !excluded.has(r) && meet(r, L)).sort(order);
        return { ...a, points, passed, label: letter(i) };
      });
    const allowed = groupsAll.filter((a) => conditionOK(s, a));
    const groups = allowed.filter((a) => !s.series || a.id === s.series);
    const rows = groups.flatMap((a) => a.rows).sort((u, v) => u.c - v.c);
    const hits = groups.flatMap((a) => a.points);
    const rejected = hits.filter((r) => excluded.has(r) && !why.has(r) && meet(r, L));
    const list = groups.flatMap((a) => a.passed).sort(order);
    const reps = pack(list, setup).map((rs) => rs[0]);
    const pick = reps[0] || null,
      alt = reps[1] || null;
    for (const r of hits) if (why.has(r)) pending.push(r);
    const rest = hits.filter((x) => !list.includes(x)).sort((a, b) => a.row - b.row);
    const exact = [...reps, ...list.filter((x) => !reps.includes(x)), ...rest];
    const focus = exact.find((r) => r.row === s.selected && (!s.onlyPass || list.includes(r))) || exact[0] || null;
    const trend = focus ? kTrend(c.check, focus, s) : [];
    const current = groups.find((a) => pick && a.points.includes(pick)) || groups[0] || null;
    const crossChoice = !!(pick && reps.some((r) => testKey(r, 'ask') !== testKey(pick, 'ask')));
    const tie = !!(alt && !priority(pick, alt) && !sortAsk(s, L, false)(pick, alt));
    return {
      ...c,
      scans,
      excluded,
      rejected,
      L,
      current,
      groupsAll,
      allowed,
      groups,
      rows,
      rawExact,
      exact,
      list,
      reps,
      pending,
      why,
      focus,
      trend,
      trendMixed: uniq(trend.map((r) => r.g)).length > 1,
      pick,
      alt,
      tie,
      crossChoice,
      multi: groups.length > 1,
      passGroups: groups.filter((g) => g.passed.length).length,
      restricted: hasLocks(s),
    };
  }
  function summaryName(c, r, short = false) {
    if (!r) return '暂无建议';
    if (c.why.has(r)) return c.why.get(r);
    if (c.rejected?.includes(r)) return c.excluded.get(r);
    if (!c.list.includes(r)) return status(r, c.L).reasons.join('、');
    const n = c.reps.indexOf(r);
    if (n < 0) return '同配置佐证';
    if (!n) return '首选';
    return n === 1 ? '备选 1' : '备选 ' + n;
  }
  function conditionString(s) {
    if (s.series) {
      const [n, r, g] = s.series.split('|');
      return 'N/C ' + n + ' · R ' + r + ' · G ' + g;
    }
    return (
      [s.requireG === '*' ? '' : 'G ' + s.requireG, s.requireR === '*' ? '' : 'R ' + s.requireR]
        .filter(Boolean)
        .join(' · ') || '全部采样组'
    );
  }
  function performanceDifference(a, b, k, L) {
    const x = keyScore(a, k, L) - keyScore(b, k, L);
    if (k === 'cards') return '少用 ' + x + ' 卡';
    if (k === 'margin') return '时延余量多 ' + number(x, 4) + ' 个百分点';
    return rankTitle[k] + '高 ' + number(x, 4) + ' Token/s' + (k === 'per' ? '/卡' : '');
  }
  function rankReason(s, c, r) {
    const p = c.pick;
    if (!r) return '无可推荐配置';
    if (!c.list.includes(r)) return summaryName(c, r);
    if (!c.reps.includes(r)) return '同一配置已入选，保留本组证据';
    if (r === p && kBlocked(c) && !c.alt) return '其余达标项受拐点规则限制';
    if (r === p && !c.alt) return c.list.length === 1 ? '仅此记录满足当前门限' : '通过记录只对应一套配置';
    const other = r === p ? c.alt : r,
      keys = rankOrder(s);
    if (kScoreDiff(c, p, other)) return '首选' + kFlag(c, p) + '，另一配置' + kFlag(c, other);
    const k = keys.find((k) => keyScore(other, k, c.L) !== keyScore(p, k, c.L));
    if (!k) return '排序指标相同，按证据编号展示';
    return (r === p ? '比备选 1 ' : '首选') + performanceDifference(p, other, k, c.L);
  }
  function rankExplanation(s, c) {
    const p = c.pick,
      a = c.alt;
    if (!p && kBlocked(c))
      return (
        c.rejected.length +
        ' 条记录通过当前门限。' +
        uniq(c.rejected.map((r) => c.excluded.get(r))).join('，') +
        '。'
      );
    if (!p)
      return c.pending.length
        ? '有记录待核对，暂无可推荐配置。'
        : !c.exact.length
          ? c.rawExact.length
            ? '指定采样条件无命中，未放宽限制。'
            : '当前条件没有精确匹配的基线。'
          : '当前范围内没有记录同时通过门限。';
    const notes = [];
    if (kBlocked(c)) notes.push(c.rejected.length + ' 条达标记录因拐点规则暂缓。');
    if (!a) {
      notes.push(
        c.list.length > 1
          ? '达标记录属于同一配置，仅计一套。'
          : '只有' + groupName(c, p) + '第 ' + p.row + ' 行可选，暂无其他入选配置。'
      );
    } else {
      if (kScoreDiff(c, p, a)) notes.push('首选' + kFlag(c, p) + '，备选 1 ' + kFlag(c, a) + '。');
      else if (c.tie) notes.push('两套方案的排序指标相同，按原始行号排列。');
      else {
        const k = rankOrder(s).find((k) => keyScore(a, k, c.L) !== keyScore(p, k, c.L));
        let first = '首选' + performanceDifference(p, a, k, c.L);
        if (k !== 'cards' && p.cards < a.cards) first += '，少用 ' + (a.cards - p.cards) + ' 卡';
        const other =
          a.f < p.f
            ? '首字快 ' + number((p.f - a.f) / 1000, 4) + ' s'
            : a.t < p.t
              ? '逐字快 ' + number(p.t - a.t, 4) + ' ms'
              : a.cards < p.cards
                ? '少用 ' + (p.cards - a.cards) + ' 卡'
                : a.out > p.out
                  ? '输出吞吐高 ' + number(a.out - p.out, 4) + ' Token/s'
                  : '';
        notes.push(first + '。' + (other ? '备选 1 ' + other + '。' : ''));
      }
    }
    if (c.multi) notes.push('建议同条件复测。');
    return notes.join(' ');
  }
  function conflicting(c, r) {
    return c.exact.filter(
      (x) => setup(r) === setup(x) && x !== r && !c.list.includes(x) && !c.rejected?.includes(x)
    );
  }
  function onlineRef(s, a) {
    if (
      s.mode !== 'supply' ||
      s.estimate !== true ||
      !a?.suggested ||
      a.risk ||
      a.invalid ||
      a.problem ||
      a.held
    )
      return null;
    const n = a.suggested.c;
    if (!(Number.isSafeInteger(n) && n > 0 && Number.isFinite(s.share) && s.share > 0 && s.share <= 100))
      return null;
    const count = people(s, n);
    if (!Number.isSafeInteger(count) || count < 1) return null;
    const trend = !!a.trendOnly,
      scope = trend ? '仅供趋势参考' : '仅供选型参考';
    const label = '约 ' + number(count, 0) + ' 人';
    const formula =
      number(n, 0) +
      ' ÷ ' +
      s.share +
      '% ' +
      (count * s.share === n * 100 ? '=' : '≈') +
      ' ' +
      number(count, 0) +
      ' 人';
    const why = [a.mixed ? '前缀数量 G 随并发变化' : '', a.batch === 'unverified' ? '测试批次未核验' : '']
      .filter(Boolean)
      .join('，');
    const basis = s.share + '% 的在线用户同时请求，每人 1 个在途请求，结果向下取整。';
    return {
      count,
      trend,
      scope,
      label,
      formula,
      why,
      basis,
      detail: formula + '。假设 ' + basis + (why ? why + '，' : '') + scope + '，不代表已验证的承载人数。',
    };
  }

  return {
    facts, view, statText, tailWarning,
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
    calculate,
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
  };
}
