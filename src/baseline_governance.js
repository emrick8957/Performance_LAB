// One current representative per key. The shared backend is authoritative.
const BASELINE_STORAGE = STORAGE + '-baseline-v1';
const baselineLock = STORAGE + '-baseline-lock';
let baselineDialog = null;

function baselineEmpty() {
  return {version: BASELINE_KEY.VERSION, revision: 0, active: [], events: [], pending: [], receipts: {}, bindings: {}, trash: []};
}

function baselineReadOffline() {
  const raw = localStorage.getItem(BASELINE_STORAGE);
  const state = raw === null ? null : JSON.parse(raw);
  if (state && (state.version !== BASELINE_KEY.VERSION || !Array.isArray(state.active))) {
    throw Error('工作区基线版本未知，请先备份核对');
  }
  return state;
}

// A Web Lock serializes callbacks, but a second renderer can still see an older
// localStorage snapshot when it acquires the lock. Keep just the last revision
// in IndexedDB. No Run, workspace or baseline data leaves localStorage.
function baselineGuardOfflineWrite(callback) {
  return new Promise((resolve, reject) => {
    const unavailable = () => Error('浏览器无法核对基线版本，请检查本机存储后再试');
    let blocked = false;
    const open = indexedDB.open(baselineLock, 1);
    open.onblocked = () => { blocked = true; reject(unavailable()); };
    open.onupgradeneeded = () => open.result.createObjectStore('guard');
    open.onerror = () => reject(unavailable());
    open.onsuccess = () => {
      const db = open.result;
      if (blocked) { db.close(); return; }
      let tx, result, error, before, written, workspace, savedWorkspace;
      try {
        tx = db.transaction('guard', 'readwrite');
        const guard = tx.objectStore('guard');
        const read = guard.get('revision');
        read.onsuccess = () => {
          try {
            before = localStorage.getItem(BASELINE_STORAGE);
            const revision = before === null ? 0 : JSON.parse(before).revision;
            if (!Number.isSafeInteger(revision) || revision < 0) throw unavailable();
            if ((read.result ?? 0) > revision) throw Error('另一窗口已更新，请重新确认');
            // All offline writers are synchronous. Hold the lock until the
            // revision is visible to the next transaction, including on restore.
            workspace = localStorage.getItem(STORAGE);
            result = callback();
            const after = localStorage.getItem(BASELINE_STORAGE);
            if (after !== before && after !== null) {
              written = after;
              savedWorkspace = localStorage.getItem(STORAGE);
              guard.put(JSON.parse(after).revision, 'revision');
            }
          } catch (e) {
            error = e;
            tx.abort();
          }
        };
        tx.oncomplete = () => resolve(result);
        tx.onabort = () => {
          try {
            if (written !== undefined && localStorage.getItem(BASELINE_STORAGE) === written) {
              if (before === null) localStorage.removeItem(BASELINE_STORAGE);
              else localStorage.setItem(BASELINE_STORAGE, before);
              if (workspace !== savedWorkspace && localStorage.getItem(STORAGE) === savedWorkspace) {
                if (workspace === null) localStorage.removeItem(STORAGE);
                else localStorage.setItem(STORAGE, workspace);
                lcSync(workspace);
              }
              if (before === null) delete DB.baselineGovernance;
              else baselineUseOfflineStore();
              updateHistory();
              render();
            }
          } finally {
            reject(error || unavailable());
          }
        };
      } catch {
        reject(unavailable());
      } finally {
        db.close();
      }
    };
  });
}

function baselineWithLock(callback) {
  if (!navigator.locks) throw Error('基线写入需要支持同源锁的本机 HTTP 浏览器');
  if (!globalThis.indexedDB) throw Error('请允许浏览器使用本机存储，再提交基线');
  return navigator.locks.request(baselineLock, () => baselineGuardOfflineWrite(callback));
}

function baselineRunConfig(run, db = DB) {
  const latest = db.suites.find(item => item.id === run.suiteId);
  if (run.configVersion == null && latest?.revisions?.length) throw Error('Run 所用的冻结配置版本缺失');
  const suite = baselineFrozenSuite103(latest, run);
  const bound = baselineBinding103(run, db);
  const rows = suite?.rows.filter(item => item.name === run.name);
  const row = bound || (rows?.length === 1 ? rows[0] : null);
  if (!suite || !row || (run.caseId && row.case_id && run.caseId !== row.case_id)) throw Error('冻结配置或运行关联缺失');
  return {suite, row};
}

function baselineExternalStrategy(row, run) {
  if (row.externalScanStrategy) return row.externalScanStrategy;
  const raw = run.raw || {}, values = [
    ['concurrency', raw.fixed_non_scan_concurrency ?? raw['非寻优固定并发']],
    ['request_rate', raw.fixed_non_scan_request_rate ?? raw['非寻优固定请求速率(req/s)']],
  ].filter(([, value]) => value != null && value !== '');
  if (values.length > 1) throw Error('外部非寻优固定条件冲突');
  return {axis: (raw.external_scan_axis ?? raw['外部寻优变量']) || null,
    nonAxis: values[0]?.[0], value: values[0]?.[1]};
}

function baselineOfflineFingerprint(run) {
  return JSON.stringify(canonical105([run.id, run.suiteId, run.name, run.identity, run.externalRun,
    run.configVersion, run.configFingerprint, run.values, run.raw, run.valid, run.sourceKey, run.baselineBinding]));
}

function baselineOfflineCandidate(run, operation, request) {
  if (!run?.valid) throw Error('Run 无发布资格');
  if (run.prefixConflict) throw Error('公共前缀配置冲突');
  const {suite, row} = baselineRunConfig(run);
  if (['RUN-000043','RUN-000044'].includes(run.id) && suite.id === 'TS-000040') throw Error('历史关联待核');
  if (pendingPrefixConflict(suite, run.identity, run.configVersion)) {
    throw Error('公共前缀配置冲突');
  }
  if (!maxResult106(suite,row,run).publishable) throw Error('W07 既有发布资格');
  const legacy = operation === 'migrate', classification = operation === 'classify';
  if (legacy && !run.published) throw Error('当前不是旧发布记录');
  let kind = classification ? 'existing' : baselineType103(run);
  const conflicts = frozenReportErrors(suite.profile, row, run.raw, kind === 'existing');
  if (conflicts.length) throw Error(conflicts[0]);
  let certificate = null, binding = null;
  const prefix = resultPrefixRatio(suite, run);
  if (classification) {
    if (!lcCanClassify(run)) throw Error('只能重新分类已有资格的过程 Run');
    binding = {...lcBinding(suite, row, run.values), prefix_ratio: prefix};
  }
  if (operation === 'final' || legacy && kind === 'final') {
    const evidence = legacy ? run.finalBaseline?.evidence : request.evidence?.note;
    if (!evidence?.trim() || (!legacy && !['env','steady','cache','goodput'].every(key => request.evidence[key] === true))) {
      throw Error('须确认原有四项现场证据');
    }
    const group = groupFor(suite, row), analysis = scanAnalysis(group, request.dependencyIds), best = analysis.best;
    if (!group || !analysis.allCovered || !best?.ready || best.representative.r.id !== run.id) {
      throw Error('当前 Run 不是完成独立复测的 Goodput 代表');
    }
    kind = 'final';
    certificate = {group, level: best.level, evidence, median_goodput: best.objective,
      representative_goodput: best.representative.good, representative_run: run.id,
      confirm_run_ids: best.runs.map(record => record.r.id),
      covered_levels: analysis.groups.map(level => level.level),
      dependency: Object.fromEntries(analysis.groups.flatMap(level => level.runs).map(({r}) => [r.id, baselineOfflineFingerprint(r)]))};
  } else if (kind !== 'fixed' && kind !== 'existing') {
    throw Error('普通摸高过程不可直接发布');
  }
  const {key, fields} = BASELINE_KEY.make(suite.profile, row, suite.route, prefix, kind === 'existing',
    kind === 'existing' ? baselineExternalStrategy(row, run) : {});
  if (!key) throw Error('核心配置缺失或无效：' + fields.join('、'));
  return {key, runId: run.id, kind, suiteId: suite.id, associatedVersion: suite.version, certificate, binding};
}

function baselineOfflinePlan(request) {
  const governance = DB.baselineGovernance;
  const operation = request.operation, groups = new Map(), blocked = [];
  const legacy = DB.results.filter(run => run.published && run.valid && !run.publicationDeleted);
  if (['migrate','withdraw','deletepub'].includes(operation) && !LC_ADMIN) throw Error('仅管理员可执行');
  if (operation === 'migrate' && governance) throw Error('工作区已启用基线治理');
  for (const id of operation === 'migrate' ? legacy.map(run => run.id) : request.runIds) {
    try {
      let item;
      if (['withdraw','deletepub'].includes(operation)) {
        item = governance?.active.find(entry => entry.runId === id);
        if (!item) throw Error('Run 当前不占位');
      } else {
        if (governance?.active.some(entry => entry.runId === id)) throw Error('已是当前代表');
        item = baselineOfflineCandidate(DB.results.find(run => run.id === id), operation, request);
      }
      if (!groups.has(item.key)) groups.set(item.key, {key: item.key,
        current: governance?.active.find(entry => entry.key === item.key) || null, candidates: []});
      groups.get(item.key).candidates.push(item);
    } catch (error) {
      blocked.push({runId: id, fields: [error.message]});
    }
  }
  return {groups: [...groups.values()], blocked, requiresMigration: !governance && operation !== 'migrate' && legacy.length > 0,
    revision: governance?.revision ?? 0, workspaceRaw: localStorage.getItem(STORAGE)};
}

function baselineOfflineEvent(governance, action, newEntry, prior, why) {
  const event = {id: 'BGE-' + crypto.randomUUID(), action, at: isoNow(), actor: LC_ADMIN?'本机管理员':'本机发布端',
    reason: why, runId: newEntry?.runId || prior?.runId, releaseId: newEntry?.releaseId,
    previousRunId: prior?.runId, previousReleaseId: prior?.releaseId, key: newEntry?.key || prior?.key};
  if (newEntry?.certificate) event.certificate = clone(newEntry.certificate);
  if (prior?.certificate) event.previousCertificate = clone(prior.certificate);
  if (newEntry?.reviewEvidence) event.reviewEvidence = newEntry.reviewEvidence;
  governance.events.push(event);
}

function baselineOfflineReconcile(governance) {
  if (!governance) return false;
  const checked = governance.active.filter(entry => {
    try {
      const run = DB.results.find(item => item.id === entry.runId);
      if (!run?.valid || run.prefixConflict) return false;
      const {suite,row} = baselineRunConfig(run);
      if (pendingPrefixConflict(suite, run.identity, run.configVersion)) return false;
      if (entry.certificate && (!Object.keys(entry.certificate.dependency || {}).length ||
          !Object.entries(entry.certificate.dependency).every(([id, expected]) => {
        const dep = DB.results.find(item=>item.id===id);
        if (!dep || baselineOfflineFingerprint(dep) !== expected) return false;
        const {suite, row} = baselineRunConfig(dep);
        return trajectoryRunMatches({s:suite,c:row},dep);
      }))) return false;
      const profit = BASELINE_KEY.make(suite.profile, row, suite.route, resultPrefixRatio(suite, run),
        entry.kind === 'existing', entry.kind === 'existing' ? baselineExternalStrategy(row, run) : {});
      return profit.key === entry.key;
    } catch { return false; }
  });
  const remaining = new Set(checked.map(entry => entry.runId));
  for (const expired of governance.active.filter(entry => !remaining.has(entry.runId))) {
    baselineOfflineEvent(governance, '基线资格失效', null, expired, '冻结配置或依赖记录已失效');
  }
  const changed = checked.length !== governance.active.length;
  governance.active = checked;
  return changed;
}

function baselineUseOfflineStore() {
  const authority = baselineReadOffline();
  if (authority) {
    DB.baselineGovernance = authority;
    baselineOfflineReconcile(authority);
  }
  return authority;
}

async function baselineOfflineCommit(request, preview) {
  return baselineWithLock(() => {
    const raw = localStorage.getItem(STORAGE);
    if (raw !== lcStoredRaw) lcSync(raw);
    baselineUseOfflineStore();
    const state = clone(DB.baselineGovernance || baselineEmpty());
    const signature = JSON.stringify(request);
    const replay = state.receipts[request.requestId];
    if (replay) {
      if (replay.signature !== signature) throw Error('操作编号已经用于另一项提交');
      return replay;
    }
    if (raw !== preview.workspaceRaw || state.revision !== preview.revision) throw Error('另一窗口已更新，请重新确认');
    const plan = baselineOfflinePlan(request);
    if (plan.requiresMigration) throw Error('先由管理员确认存量代表，再开启发布');
    const selected = new Set(), publishes = [];
    if (!request.choices.length && request.operation !== 'migrate') throw Error('请选择要提交的有效 Run');
    const planned = new Map(plan.groups.flatMap(group => group.candidates.map(item => [item.runId, [group,item]])));
    for (const choice of request.choices) {
      const candidate = planned.get(choice.runId);
      if (!candidate) throw Error('候选已不可用');
      const [group, item] = candidate, prior = group.current;
      if (selected.has(item.key)) throw Error('同一核心配置只能选择一个代表');
      selected.add(item.key);
      if ((prior?.releaseId ?? null) !== choice.expectedReleaseId) throw Error('当前代表已经变化');
      const withdrawal = ['withdraw','deletepub'].includes(request.operation);
      if ((prior || withdrawal) && !choice.reason?.trim()) throw Error('请填写操作原因');
      if (!withdrawal && prior?.kind === 'final' && item.kind === 'existing' &&
          (!LC_ADMIN || !choice.reviewApproved || !choice.reviewEvidence?.trim())) {
        throw Error('已有摸高替换自主验证基线须由管理员专项审核');
      }
      state.active = state.active.filter(entry => entry.key !== item.key);
      if (withdrawal) {
        baselineOfflineEvent(state, request.operation === 'withdraw'?'撤销发布':'删除发布', null, prior, choice.reason);
        if (request.operation === 'deletepub') {
          (state.trash ??= []).push({id:'BL-TR-' + crypto.randomUUID(), type:'publication', at:isoNow(), reason:choice.reason,
            payload:{runId:prior.runId, publication:clone(prior), wasFinal:prior.kind === 'final'}});
        }
        continue;
      }
      const legacy = request.operation === 'migrate' ? DB.results.find(run => run.id === item.runId) : null;
      const entry = {...item, at: legacy?.publishedAt || isoNow(), releaseId: legacy?.releaseId || 'BL-' + crypto.randomUUID(),
        reviewEvidence: choice.reviewEvidence, baselineSource: request.source};
      if (item.binding) (state.bindings ??= {})[item.runId] = {binding:item.binding, source:request.source};
      state.active.push(entry);
      if (request.operation !== 'migrate') state.pending = state.pending.filter(pending=>pending.runId !== item.runId);
      publishes.push(entry.releaseId);
      baselineOfflineEvent(state, legacy?'迁移纳入':prior?'替换基线':'发布基线', entry, prior, choice.reason || '确认代表 Run');
    }
    if (request.operation === 'migrate') {
      if (selected.size !== plan.groups.length ||
          JSON.stringify(request.acknowledgedPending) !== JSON.stringify(plan.blocked.map(item => item.runId).sort())) {
        throw Error('须裁决每组代表并确认待核旧发布');
      }
      state.pending = plan.blocked;
    }
    const receipt = {signature, publications: publishes};
    state.receipts[request.requestId] = receipt;
    state.revision++;
    const priorAuthority = DB.baselineGovernance;
    try {
      DB.baselineGovernance = state;
      baselineOfflineReconcile(state);
      localStorage.setItem(BASELINE_STORAGE, JSON.stringify(state));
    } catch (error) {
      if (priorAuthority) DB.baselineGovernance = priorAuthority; else delete DB.baselineGovernance;
      throw error;
    }
    return receipt;
  });
}

async function baselineRestoreOffline(data) {
  const incoming = data.baselineGovernance, current = baselineReadOffline();
  if (!incoming && !current && !DB.baselineGovernance) {
    return baselineWithLock(() => lcTransaction(() => {
      if (baselineReadOffline()) throw Error('另一窗口已更新，请重新确认');
      DB = migrate8(data);
      DB.imports ??= [];
      W = DB.draft || defaultDraft();
    }));
  }
  return baselineWithLock(() => {
    const raw = localStorage.getItem(STORAGE);
    if (raw !== lcStoredRaw) throw Error('工作区已更新，请重新确认恢复');
    const former = baselineReadOffline() || baselineEmpty();
    const restored = migrate8(clone(data));
    if (incoming && (incoming.version !== BASELINE_KEY.VERSION || !Array.isArray(incoming.active))) throw Error('备份基线版本无效');
    const authority = {...baselineEmpty(), ...clone(incoming || {}), revision: former.revision + 1};
    if (!incoming) authority.pending = restored.results.filter(run => run.published).map(run => ({runId: run.id, fields:['旧备份发布待核']}));
    if (new Set(authority.active.map(entry => entry.key)).size !== authority.active.length ||
        new Set(authority.active.map(entry => entry.runId)).size !== authority.active.length) throw Error('备份存在重复活动基线');
    authority.events = [...new Map([...former.events, ...authority.events].map(item => [item.id,item])).values()];
    authority.receipts = {...authority.receipts, ...former.receipts};
    for (const old of former.active) if (!authority.active.some(entry => entry.releaseId === old.releaseId && entry.runId === old.runId)) {
      baselineOfflineEvent(authority, '恢复备份时退出占位', null, old, '恢复工作区');
    }
    const originalDB = DB, authorityRaw = localStorage.getItem(BASELINE_STORAGE);
    try {
      DB = restored;
      DB.baselineGovernance = authority;
      for (const entry of authority.active) if (entry.kind === 'final') {
        const source = entry.certificate, dependencyIds = new Set(Object.keys(source?.dependency || {}));
        const run = restored.results.find(run=>run.id === entry.runId);
        if (!dependencyIds.size) throw Error('备份中的最终基线缺少独立复测依赖');
        const recomputed = baselineOfflineCandidate(run,'final',
          {evidence:{env:true, steady:true, cache:true, goodput:true, note:source.evidence}, dependencyIds});
        if (recomputed.key !== entry.key || Object.keys(recomputed.certificate.dependency).length !== dependencyIds.size) {
          throw Error('备份中的活动代表或其依赖不符');
        }
        entry.certificate = recomputed.certificate;
      }
      if (baselineOfflineReconcile(authority)) throw Error('备份中的活动代表或其依赖不符');
      localStorage.setItem(BASELINE_STORAGE, JSON.stringify(authority));
      delete restored.baselineGovernance;
      localStorage.setItem(STORAGE, JSON.stringify(restored));
      restored.baselineGovernance = authority;
      lcStoredRaw = localStorage.getItem(STORAGE);
      W = DB.draft || defaultDraft();
    } catch (error) {
      if (localStorage.getItem(BASELINE_STORAGE) !== authorityRaw) {
        if (authorityRaw === null) localStorage.removeItem(BASELINE_STORAGE);
        else localStorage.setItem(BASELINE_STORAGE, authorityRaw);
      }
      DB = originalDB;
      throw error;
    }
  });
}

function baselineViewSync(reply) {
  if (reply?.workspace) {
    lcSync(JSON.stringify(reply.workspace));
    LAB_SHARED.observe(DB);
  }
  updateHistory();
  render();
}

function baselineMetrics(run) {
  const v = run?.values || {};
  return ['QPS ' + fmt(v.qps,4), 'TTFT P90 ' + fmt(v.ttft_p90,2), 'TPOT P90 ' + fmt(v.tpot_p90,2)].join(' · ');
}

function baselineExtraDifferences(group, runs) {
  const compared = [...(group.current ? [group.current] : []), ...group.candidates];
  const fields = {weights:'权重版本',tokenizer:'Tokenizer',build:'镜像',cann:'CANN',driver:'驱动',firmware:'固件',
    product_combination:'产品组合',parallel:'并行策略',features:'特性与调度',cacheMethod:'缓存构造',dMechanism:'纯D机制',
    dataset_type:'数据集',prefix_num:'前缀数量',prefix_test:'前缀测试',dp:'前缀预热倍数',enable_think:'思考开关',
    ref_ttft:'参考 TTFT',ref_tpot:'参考 TPOT',scanMinN:'摸高最少请求',scanFactor:'每并发请求数',
    scanRepeat:'摸高重复次数',scanConfirmRepeat:'复测次数',scanRateSeconds:'速率采样时长',
    scanRateCap:'速率采样并发上限',sequenceContext:'W07 有效上下文',sequenceReserve:'W07 Token 预留'};
  if (runs) Object.assign(fields, {targetTTFT:'TTFT 目标 (s)',targetTPOT:'TPOT 目标 (ms)'});
  const sources = compared.map(item => {
    try {
      const {suite,row} = baselineRunConfig(runs ? runs.get(item.runId) : DB.results.find(run => run.id === item.runId));
      const values = {...suite.profile,...row,sequenceContext:row.maxSequence?.effectiveContext,
        sequenceReserve:row.maxSequence?.reserve};
      if (runs) {
        values.targetTTFT = targetApplicable(row,'ttft') ? executionTarget(row,'ttft') : '不适用';
        values.targetTPOT = targetApplicable(row,'tpot') ? executionTarget(row,'tpot') : '不适用';
      }
      return values;
    } catch { return {}; }
  });
  return Object.entries(fields).flatMap(([name,label]) => {
    const values = sources.map(s => String(s[name] ?? '').trim() || '未登记');
    return new Set(values).size > 1 ? [{label,values}] : [];
  });
}

function baselineExtras(group) {
  return baselineExtraDifferences(group).map(({label,values})=>label+'：'+values.join(' / ')).join(' · ');
}

function baselineReviewFields(group,index) {
  if (group.current?.kind !== 'final' || !group.candidates.some(item=>item.kind==='existing')) return '';
  return '<label class="checkline"><input type="checkbox" data-bg-approval="'+index+'"> 管理员已完成专项审核</label>'+
    '<input class="finput" type="text" maxlength="2000" data-bg-evidence="'+index+'" placeholder="实际证据引用">';
}

function baselineOpen(request, alreadyConfirmed = false) {
  try {
    if (LAB_SHARED.publicEntry) {
      if (LAB_SHARED.named) LAB_SHARED.command('baseline',request);
      throw Error(LAB_SHARED.named?'仅管理员可以治理基线':'正式发布请使用本机工作台');
    }
    const preview = LAB_SHARED.mode ? LAB_SHARED.baseline({...request, action:'preview'}) : baselineOfflinePlan(request);
    if (preview.requiresMigration) throw Error('工作区已有旧发布，请由管理员确认存量代表后再发布');
    const withdrawal = ['withdraw','deletepub'].includes(request.operation);
    if (alreadyConfirmed && preview.groups.length && !preview.blocked.length &&
        preview.groups.every(group => group.candidates.length === 1 && (withdrawal || !group.current))) {
      const choices = preview.groups.map(group => ({runId:group.candidates[0].runId,
        expectedReleaseId:group.current?.releaseId ?? null, reason:request.reason || ''}));
      baselineSubmit(request,preview,crypto.randomUUID(),choices).catch(error=>toast(error.message));
      return;
    }
    const migration = request.operation === 'migrate';
    const heading = migration?'核对历史发布':withdrawal?'确认移除当前基线':'选择要发布的测试结果';
    const total=preview.groups.reduce((count,g)=>count+g.candidates.length,0);
    const summary = total+' 条可选记录 · '+preview.groups.length+' 个工况 · '+
      preview.groups.filter(group=>group.current).length+' 个工况已有基线 · '+preview.blocked.length+' 条暂不可选';
    const publishing = request.operation === 'publish';
    const compare = publishing && preview.groups.some(group=>group.current);
    const groups = compare ? publishComparison.render(preview.groups) : preview.groups.map((group,index) => {
      const [,w,env,path] = JSON.parse(group.key);
      const spec = [env[0],env[1],env[2],env[3]+'卡',env[4],env[5],routeText(path),w[1],
        w[2]+'/'+w[3]+' Token','前缀 '+w[4],w[0]==='fixed'?'N/C/R '+w.slice(5,8).join('/'):'TTFT/TPOT '+w.slice(8,10).join('/')+' · '+w.slice(10,13).join(' / ')].join(' · ');
      const prior = group.current && DB.results.find(run=>run.id===group.current.runId);
      const old = prior ? '<p><b>当前 ' + esc(prior.id) + '</b> · ' +
        esc([group.current.releaseId,prior.baselineSource||prior.file,baselineMetrics(prior)].filter(Boolean).join(' · ')) + '</p>' : '';
      const candidates = group.candidates.map(item => {
        const run = DB.results.find(record=>record.id===item.runId);
        const selected = (!prior && group.candidates.length === 1) || withdrawal;
        return '<label class="checkline"><input type="radio" name="bg-'+index+'" value="'+esc(item.runId)+'"'+
          (selected?' checked':'')+'> '+esc([item.runId,run?.baselineSource||run?.file,baselineMetrics(run),
            item.certificate?'Goodput '+fmt(item.certificate.representative_goodput,4):run?.slo].filter(Boolean).join(' · '))+'</label>';
      }).join('');
      const preserve = prior && !withdrawal ? '<label class="checkline"><input type="radio" name="bg-'+index+'" value="" checked> 保留当前基线（不变更）</label>' : '';
      const notes = prior || withdrawal ? '<input class="finput" type="text" maxlength="2000" data-bg-reason="'+index+'" placeholder="替换或撤销原因">' : '';
      const review = prior && !withdrawal ? baselineReviewFields(group,index) : '';
      const extras = baselineExtras(group);
      return '<section class="panel"><div class="panelbody"><p>'+esc(spec)+'</p>'+old+preserve+candidates+
        (extras?'<p class="muted">其他配置差异 '+esc(extras)+'</p>':'')+notes+review+'</div></section>';
    }).join('');
    const blocked = preview.blocked.length ? note(preview.blocked.map(item=>esc(item.runId+' · '+baselineIssue(item))).join('<br>'),'warning') : '';
    const acknowledge = migration && preview.blocked.length ?
      '<label class="checkline"><input id="bg-pending" type="checkbox"> 保留 '+preview.blocked.length+' 条待核旧发布的历史</label>' : '';
    const status = '<p id="bg-status" role="status"></p>';
    const summaryBar = '<div class="bg-summary">'+status+
      '<button type="button" id="bg-locate" title="逐条定位本次提交中 P90 超限的结果" hidden></button></div>';
    baselineDialog = {request,preview,requestId:crypto.randomUUID()};
    openDrawer(heading,summary,groups+blocked+acknowledge+(publishing?'':status),
      (publishing?summaryBar:'')+b6('取消','close6')+
      '<button class="primary" type="button" id="bg-confirm" data-v6="publish-now" disabled>确认发布</button>');
    if (publishing) baselineDialog.updateWarnings = publishComparison.bindWarnings();
    if (compare) publishComparison.bind($('drawerbody').querySelector('.bg-compare'));
    baselineSelection();
  } catch (error) { toast(error.message); }
}

async function baselineSubmit(request, preview, requestId, choices) {
  const command = {...request, action:'commit', choices, revision:preview.revision, requestId,
    acknowledgedPending:preview.blocked.map(item=>item.runId).sort()};
  const reply = LAB_SHARED.mode ? LAB_SHARED.baseline(command) : {receipt:await baselineOfflineCommit(command,preview)};
  baselineDialog = null;
  closeDrawer();
  resultSelected.clear();
  lcSelected.clear();
  baselineViewSync(reply);
  const count = reply.receipt.publications?.length || 0;
  toast(count ? '已发布 '+count+' 条，可在基线查询查看' : '已完成基线变更');
}

function baselineIssue(item) {
  const fields=item.fields.join('、'), run=DB.results.find(r=>r.id===item.runId);
  if(fields.includes('历史关联'))return '历史测试结果与原配置的关联尚未确认。请管理员核对原版本、用例和当前基线。';
  if(fields.includes('冲突'))return fields+'。请核对回填记录和测试配置，原记录保留。';
  if(/前缀|prefix/i.test(fields)){
    const cells=prefixCells(run?.raw);
    if(cells.some(c=>c.ratio===null))return '回填的公共前缀比例格式或范围无效，请核对原表单位。';
    if(new Set(cells.map(c=>c.ratio)).size>1)return '回填中的公共前缀比例互相冲突，请核对原文件。';
    if(cells.length)return '回填中已有公共前缀比例，尚无法确认原测试配置。请管理员核对已有资料和版本。';
    return '未找到可确认的公共前缀比例，请先核对原配置与回填记录。';
  }
  if(fields.includes('W07'))return '该长序列结果未满足发布要求，请核对测试目的、有效长度和截断证据。';
  if(fields.includes('不占位'))return '此记录当前未发布，无需移除。';
  if(fields.includes('无发布资格'))return '此记录暂不能发布，请检查导入状态与结果类型。';
  return fields.replace('核心配置','工况').replace('Run','测试结果');
}

// Use the same choices for the summary and commit. Only migration can acknowledge pending rows alone.
function baselineSelection() {
  const button=$('bg-confirm');
  if(!baselineDialog||!button)return;
  const {request,preview,busy}=baselineDialog, migration=request.operation==='migrate';
  const removing=['withdraw','deletepub'].includes(request.operation), choices=[];
  const problems=new Set();
  let replacing=0, kept=0;
  for(const [index,group] of preview.groups.entries()){
    const selected=document.querySelector('input[name="bg-'+index+'"]:checked');
    if(!selected?.value){
      if(selected && group.current && !migration && !removing)kept++;
      else problems.add('请为每个未选工况选择一条结果');
      continue;
    }
    const candidate=group.candidates.find(item=>item.runId===selected.value);
    if(!candidate){problems.add('选择已失效，请重新预览');continue;}
    const field=name=>document.querySelector('[data-bg-'+name+'="'+index+'"]');
    const why=field('reason')?.value||request.reason||request.source||'';
    const reviewApproved=!!field('approval')?.checked, reviewEvidence=field('evidence')?.value||'';
    const valid=value=>value.trim()&&value.length<=2000;
    if(group.current&&!removing)replacing++;
    if((group.current||removing||request.operation==='classify')&&!valid(why))problems.add('请填写变更原因（最多 2000 字）');
    if(!removing&&group.current?.kind==='final'&&candidate.kind==='existing'){
      if(!LC_ADMIN)problems.add('以外部基线替换自主验证结果需由管理员操作');
      else if(!reviewApproved||!valid(reviewEvidence))problems.add('请完成专项审核并提供证据');
    }
    choices.push({runId:candidate.runId,expectedReleaseId:group.current?.releaseId??null,
      reason:why,reviewApproved,reviewEvidence});
  }
  if(migration&&preview.blocked.length&&!$('bg-pending')?.checked)problems.add('请确认保留待核历史');
  const n=choices.length;
  if(!n&&!(migration&&preview.blocked.length))problems.add(kept?'当前选择不会变更基线':'没有可提交的记录');
  const summary=removing?'移除 '+n+' 条':'新增 '+(n-replacing)+' 条 · 替换 '+replacing+' 条 · 保留 '+kept+' 条';
  $('bg-status').textContent=[summary,...problems].join('。');
  baselineDialog.updateWarnings?.(choices);
  button.disabled=!!busy||problems.size>0;
  button.textContent=migration?'确认核对':(removing?'确认移除':'确认发布')+'（'+(problems.size?0:n)+' 条）';
  return button.disabled?null:choices;
}

for(const type of ['input','change'])document.addEventListener(type,event=>{
  if(event.target.matches('input[name^="bg-"],[data-bg-reason],[data-bg-evidence],[data-bg-approval],#bg-pending'))baselineSelection();
});

async function baselineConfirm() {
  const choices=baselineSelection();
  if(!choices)return;
  const dialog=baselineDialog;
  dialog.busy=true;
  $('bg-confirm').disabled=true;
  try {
    await baselineSubmit(dialog.request,dialog.preview,dialog.requestId,choices);
  } catch (error) {
    toast(error.message);
  } finally {
    if(dialog===baselineDialog){dialog.busy=false;baselineSelection();}
  }
}

document.addEventListener('click', event => {
  if (event.target.closest('#bg-confirm')) {
    event.stopImmediatePropagation();
    baselineConfirm();
  }
},true);
document.addEventListener('click', event => {
  if (event.target.closest('#bg-migrate')) baselineOpen({operation:'migrate'});
  if (event.target.closest('#bg-history')) {
    const events = DB.baselineGovernance?.events || [];
    const pending = DB.baselineGovernance?.pending || [];
    openDrawer('基线发布历史','按发布记录追溯',
      events.slice().reverse().map(e=>note(esc(e.action+' · '+(e.runId||'')+' · '+(e.previousReleaseId||'')+' → '+
        (e.releaseId||'')+' · '+e.at+' · '+e.reason))).join('')+
      pending.map(e=>note(esc('旧发布待核 · '+e.runId+' · '+e.fields.join('、')),'warning')).join(''),b6('关闭','close6'));
  }
});

publishSelected = function(){
  const suite = suiteOf(selectedSuite);
  if (!suite) return;
  const ids = lcPublishedEligible(suite).map(run=>run.id);
  if (!ids.length) { toast('没有可发布的结果。请检查选中记录的发布状态、测试配置或复测进度。'); return; }
  doPublish(ids);
};
doPublish = ids => baselineOpen({operation:'publish',runIds:ids});
lcClassify = (ids, source) => baselineOpen({operation:'classify',runIds:ids,source,reason:source},true);
lcAdminMutation = (operation, ids, reason) => baselineOpen({operation,runIds:ids,reason},true);
scanConfirmNow = function(group){
  const analysis=scanAnalysis(group);
  if (!analysis.allCovered || !analysis.best?.ready) { toast('尚未满足指标或独立复测要求，请查看各档位结果'); return; }
  const evidence=Object.fromEntries(['env','steady','cache','goodput'].map(key=>[key,!!$('scan-ev-'+key)?.checked]));
  evidence.note=$('scan-evidence-note')?.value.trim();
  if (!Object.values(evidence).every(Boolean)) { toast('请逐项确认四项现场条件并填写证据说明'); return; }
  baselineOpen({operation:'final',runIds:[analysis.best.representative.r.id],evidence,displayGroup:group},true);
};
const baselineLabelBefore = lcPubLabel;
lcPubLabel = run => {
  const active=baselineEntry103(run);
  if (active) return '当前基线 · '+({fixed:'固定负载',existing:'已有摸高',final:'自主最终'}[active.kind]);
  if (DB.baselineGovernance && baselinePublicationState103(run)==='HISTORICAL') {
    return '历史发布 · 保留原 Run';
  }
  return baselineLabelBefore(run);
};
const baselineAdminBefore = lcAdminRender;
lcAdminRender = function(){
  baselineAdminBefore();
  if (lcAdminTab==='published') {
    const label = DB.baselineGovernance ? '查看发布历史' : '核对旧发布';
    const id = DB.baselineGovernance ? 'bg-history' : 'bg-migrate';
    $('content').insertAdjacentHTML('afterbegin','<div class="row"><button type="button" id="'+id+'">'+label+'</button></div>');
  }
};

const baselineRestoreTrashBefore = lcRestoreTrash;
lcRestoreTrash = function(id, reason) {
  if (LAB_SHARED.mode || !id.startsWith('BL-TR-')) return baselineRestoreTrashBefore(id, reason);
  if (!LC_ADMIN) throw Error('仅管理员可执行');
  baselineWithLock(() => {
    const raw = localStorage.getItem(STORAGE);
    if (raw !== lcStoredRaw) lcSync(raw);
    const authority = baselineReadOffline();
    const entry = authority?.trash?.find(item=>item.id === id && !item.restoredAt);
    if (!entry || !DB.results.some(run=>run.id === entry.payload.runId)) throw Error('请先恢复所属测试套及 Run');
    entry.restoredAt = isoNow();
    baselineOfflineEvent(authority,'恢复历史发布记录',null,entry.payload.publication,reason);
    authority.revision++;
    localStorage.setItem(BASELINE_STORAGE,JSON.stringify(authority));
    DB.baselineGovernance = authority;
    closeDrawer();
    render();
  }).catch(error => toast(error.message));
};

if (!LAB_SHARED.mode) {
  const syncBefore = lcSync;
  lcSync = function(raw){
    const changed = syncBefore(raw);
    if (changed) { baselineUseOfflineStore(); updateHistory(); }
    return changed;
  };
  const baselinePersistBefore = persist;
  persist = function(){
    const authority = DB.baselineGovernance;
    if (authority) delete DB.baselineGovernance;
    try {
      const done = baselinePersistBefore();
      if (done && authority) {
        DB.baselineGovernance = authority;
        baselineOfflineReconcile(authority);
        if (navigator.locks) baselineWithLock(() => {
          const raw = localStorage.getItem(STORAGE);
          if (raw !== lcStoredRaw) lcSync(raw);
          const latest = baselineReadOffline();
          if (!latest) return;
          DB.baselineGovernance = latest;
          if (baselineOfflineReconcile(latest)) {
            latest.revision++;
            localStorage.setItem(BASELINE_STORAGE, JSON.stringify(latest));
          }
          updateHistory();
          render();
        }).catch(error => toast(error.message));
      }
      return done;
    } finally {
      if (authority && !DB.baselineGovernance) DB.baselineGovernance = authority;
    }
  };
  if (lcStorageOK) {
    try { baselineUseOfflineStore(); updateHistory(); } catch (error) { toast(error.message); }
  }
  window.addEventListener('storage',event=>{
    if (event.key===BASELINE_STORAGE) {
      try { baselineUseOfflineStore(); updateHistory(); render(); } catch (error) { toast(error.message); }
    }
  });
}
