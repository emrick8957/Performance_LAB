// Step 05 edits execution rows only. Step 08 still owns frozen suite exports.
const draftConf = (() => {
  const limit = 10000; // Same ceiling as a named workspace suite.
  const bools = new Set(['prefix_test', 'enable_think']);
  const loadFields = ['input_len', 'output_len', 'prefix_ratio', 'prefix_num', 'dataset_type', 'prefix_test'];
  const header = CONF_FIELDS.join(',');
  const namePattern = /^[A-Za-z0-9_.-]{1,200}$/;
  const display = value => value == null ? '待填' : String(value);

  function available() {
    return S.view === 'design' && W.step === 5 && !W.generated.length && !edit105 &&
      !LAB_SHARED.guest && (!LAB_SHARED.named || ['admin', 'engineer'].includes(window.LAB_TEAM?.role));
  }

  function controls() {
    if (!available()) return '';
    return `<details class="conf-files"><summary>导出标准 CONF</summary><div>
      ${b6('导出全部用例', 'draft-conf-export', '', 'data-key="all"')}
      ${b6('导出选中用例', 'draft-conf-export', '', 'data-key="selected"')}
      ${b6('下载空白模板', 'draft-conf-export', '', 'data-key="blank"')}
    </div></details>${b6('导入 CONF', 'draft-conf-import', 'conf-open')}`;
  }

  document.addEventListener('click', event => {
    const menu = document.querySelector('.conf-files[open]');
    if (menu && !menu.contains(event.target)) menu.open = false;
  });

  function exportFile(scope) {
    const menu = document.querySelector('.conf-files[open]');
    if (menu) menu.open = false;
    if (!available() || !lcFresh()) return;
    if (scope === 'blank') {
      const template = confFor({rows:[]}).trimEnd() + '\n' +
        '# 每行一条用例。保留 14 列，用英文逗号分隔。删除示例前的 # 后可修改使用。\n' +
        '# name 须唯一。prefix_ratio 取 0 到 1。两个开关填写 true 或 false。\n' +
        '# example_001,1024,64,1024,32,0,normal,0,0,1001,4,3,false,false\n';
      download('template.conf', template, 'text/plain;charset=utf-8');
      return;
    }
    const selected = new Set(W.sel);
    const rows = scope === 'all' ? W.rows : W.rows.filter(r => selected.has(r.uid));
    if (!rows.length) return toast(scope === 'all' ? '请先生成用例，或下载空白模板' : '请先勾选需要导出的用例');
    if (rows.some(r => !namePattern.test(r.name || '')) || new Set(rows.map(r => r.name)).size !== rows.length)
      return toast('请先修正运行名称，确保名称有效且不重复');
    download(scope === 'all' ? 'draft.conf' : 'selected.conf', confFor({rows}), 'text/plain;charset=utf-8');
  }

  function parseValue(key, value) {
    if (key === 'name') {
      if (!namePattern.test(value)) throw Error('请填 1–200 位字母、数字、下划线、点或短横线');
      return value;
    }
    if (!value) return null; // Do not coerce missing numbers or switches to zero or false.
    if (key === 'dataset_type') {
      if (!['normal','prefix_cache'].includes(value)) throw Error('请填写 normal 或 prefix_cache');
      return value;
    }
    if (bools.has(key)) {
      if (!/^(true|false)$/i.test(value)) throw Error('请填写 true 或 false');
      return value.toLowerCase() === 'true';
    }
    const number = Number(value);
    if (key === 'prefix_ratio' || key === 'request_rate') {
      // Losing a nonzero rate would silently switch to the unlimited setting.
      if (number === 0 && /[1-9]/.test(value.split(/[eE]/, 1)[0]))
        throw Error('非零数值过小，无法准确读取，请调整后再导入');
      if (!/^(?:\d+(?:\.\d*)?|\.\d+)(?:e[+-]?\d+)?$/i.test(value) || !Number.isFinite(number) ||
          (key === 'prefix_ratio' && number > 1))
        throw Error(key === 'prefix_ratio' ? '请输入 0 到 1 之间的比例' : '请输入非负数');
    } else {
      const allowZero = key === 'seed' || key === 'prefix_num';
      if (!/^\d+$/.test(value) || !Number.isSafeInteger(number) || (!allowZero && number < 1))
        throw Error(allowZero ? '请输入非负整数' : '请输入正整数');
    }
    return number;
  }

  function parse(text) {
    const records = [], errors = [], names = new Map();
    for (const [index, raw] of text.split(/\r\n?|\n/).entries()) {
      const line = index + 1, value = raw.trim();
      if (!value) continue;
      if (value.startsWith('#') || /^name\s*,/.test(value) && !records.length && value.includes('input_len')) {
        if (/^#\s*(?:格式\s*[:：]|name\s*,)/.test(value) || !value.startsWith('#')) {
          const fields = value.replace(/^#\s*(?:格式\s*[:：]\s*)?/, '').split(',').map(x => x.trim());
          if (fields.join(',') !== header) errors.push(`第 ${line} 行 · 表头与标准 14 列顺序不符，请使用空白模板`);
        }
        continue;
      }
      if (records.length >= limit) throw Error('单个文件最多 10000 条运行用例');
      const cells = value.split(',').map(x => x.trim());
      const record = {line, values:{}, errors:[]};
      records.push(record);
      if (cells.length !== CONF_FIELDS.length) {
        record.errors.push(`实际 ${cells.length} 列，应为 14 列。空值也要保留英文逗号`);
        continue;
      }
      CONF_FIELDS.forEach((key, i) => {
        try { record.values[key] = parseValue(key, cells[i]); }
        catch (error) { record.errors.push(`${key}=${cells[i].slice(0,80) || '空'}，${error.message}`); }
      });
      const {name} = record.values;
      if (name && names.has(name)) record.errors.push(`name=${name} 与第 ${names.get(name)} 行重复`);
      else if (name) names.set(name, line);
    }
    if (!records.length) errors.push('未找到运行用例，请在注释行下方补充数据');
    return {records, errors};
  }

  // A CONF contains no SLO, phase or scan metadata. Only offer sources from this design.
  function sources() {
    const rows = W.rows.slice(), existing = new Map(), ambiguous = new Set();
    for (const row of rows) {
      if (existing.has(row.name)) ambiguous.add(row.name);
      existing.set(row.name, row);
    }
    const covered = new Set(rows.flatMap(r => [r.case_id, ...(r.evaluationTargets || []).map(t => t.case_id)]));
    if (!rows.length || W.selected.some(id => !covered.has(id))) {
      // Recover deleted templates from a plan copy. Never regenerate the active draft.
      const fresh = planPreview(true)?.next.rows || [];
      rows.push(...fresh.filter(r => !covered.has(r.case_id)));
    }
    const choices = [], unique = new Map(), byCase = new Map();
    for (const row of rows) {
      const key = JSON.stringify([row.case_id,row.phase,row.ttft,row.tpot,row.scanKey,row.workloadRevision]);
      if (unique.has(key)) continue;
      const id = choices.length;
      unique.set(key,id);
      choices.push(row);
      if (!byCase.has(row.case_id)) byCase.set(row.case_id,[]);
      byCase.get(row.case_id).push(id);
    }
    if (!choices.length) throw Error('当前没有可关联的来源，请先选择标准用例并生成计划');
    return {existing, ambiguous, choices, byCase};
  }

  function resolve(record, catalog) {
    const {name} = record.values;
    if (catalog.ambiguous.has(name)) return {error:'草稿内存在多个同名用例，请先修正名称'};
    const old = catalog.existing.get(name);
    if (old) return {old, source:old};
    if (record.choice != null) return {source:catalog.choices[record.choice], reason:'手动指定'};
    const match = /^PL_(.+?)_(?:[PHL]_[CR]\d+(?:p\d+)?_)?\d+(?:_COPY_\d+)*$/.exec(name);
    const ids = match && catalog.byCase.get(match[1]);
    if (ids?.length === 1) return {source:catalog.choices[ids[0]], reason:'名称匹配'};
    if (!match && catalog.choices.length === 1) return {source:catalog.choices[0], reason:'唯一来源'};
    return {error:'请勾选本行并指定来源 Case'};
  }

  function describeError(row, message) {
    const n = row.data_num;
    if (row.concurrency > n && n != null && message.includes('并发大于请求数'))
      return `concurrency=${row.concurrency} 超过 data_num=${n}，请减小并发或增加请求数`;
    if (message.includes('前缀组数大于请求数'))
      return `prefix_num=${row.prefix_num} 超过 data_num=${n}，请减少前缀数量`;
    if (message.includes('超过配置上下文'))
      return `input_len=${row.input_len} 与 output_len=${row.output_len} 之和超过上下文上限 ${W.context}`;
    if (message.includes('纯P目标输出')) return `output_len=${row.output_len}，纯 P 目标输出须为 1`;
    return message;
  }

  function preview(file, catalog, mode) {
    const errors = [...file.errors], lines = [], updates = new Map(), added = [], imported = [];
    let counter = W.rows.reduce((n,r) => Math.max(n,r.uid), W.counter || 0);
    const byName = new Map();
    for (const record of file.records) {
      const {line,values} = record;
      const item = {line, values, errors:[...record.errors], changes:[]};
      lines.push(item);
      if (item.errors.length) continue;
      const {old,source,error,reason} = resolve(record,catalog);
      item.canBind = !old && !catalog.ambiguous.has(values.name) &&
        (catalog.choices.length > 1 || !source || record.choice != null);
      if (error) { item.errors.push(error); continue; }
      if (old && mode === 'append') { item.errors.push('草稿已有同名用例，请改名或使用智能合并'); continue; }
      const row = old ? clone(old) : detachDraftRun(source,++counter);
      const changes = CONF_FIELDS.filter(key => row[key] !== values[key]);
      notePressureEdit(row, values);
      if (changes.some(key => loadFields.includes(key))) row.derived = true;
      Object.assign(row,values);
      const missing = CONF_FIELDS.filter(k => row[k] == null && !(k === 'prefix_ratio' && row.phase === '纯D'));
      Object.assign(item,{source,reason,row,changes,missing,action:old ? (changes.length ? '更新' : '保留') : '新增'});
      if (old) updates.set(row.uid, row);
      else added.push(row);
      imported.push(row);
      byName.set(row.name,item);
    }
    const rows = mode === 'replace' ? imported : W.rows.map(r => updates.get(r.uid) || r).concat(added);
    const removed = mode === 'replace' ? W.rows.filter(r => !updates.has(r.uid)) : [];
    if (rows.length > limit) errors.push('单路径运行用例超过 10000 条，请减少导入数量');
    if (imported.length) {
      // Validate the complete prospective table, including retained rows and scan coverage.
      const validation = validateRows(rows,W);
      for (const message of validation.errors) {
        const match = /^(?:[^:]+? \/ )?([\w.-]+)(?:[:：])\s*(.*)$/.exec(message);
        const item = match && byName.get(match[1]);
        if (item) item.errors.push(describeError(item.row,match[2]));
        else errors.push(message);
      }
      if (wlInvalidCases({...W,rows}).length) errors.push('存在失效或停用的来源，请返回 Step 01 核对');
    }
    const issues = [...errors];
    for (const item of lines) {
      for (const error of item.errors) issues.push(`第 ${item.line} 行 · ${item.values.name || '未命名'} · ${error}`);
    }
    return {lines,rows,removed,counter,issues,errors};
  }

  function sourceLabel(row) {
    const targets = [row.ttft == null ? '' : row.ttft + ' s', row.tpot == null ? '' : row.tpot + ' ms'];
    return [row.case_id, row.phase, ...targets].filter(Boolean).join(' · ');
  }

  function apply(plan) {
    const previous = W, draft = DB.draft;
    const editedFields = {...W.editedFields};
    for (const row of plan.removed) delete editedFields[row.uid];
    const next = {...W, editedFields, counter:plan.counter, sel:[]};
    W = next;
    try {
      for (const item of plan.lines) noteDraftEdits({...item.source,uid:item.row.uid},item.values);
      if (!setDraftRows(plan.rows)) throw Error('草稿保存失败，请检查可用存储空间');
    } catch (error) {
      if (W === next) { DB.draft = draft; W = previous; }
      throw error;
    }
  }

  function open() {
    if (!available() || !mayUpdateRows() || !lcFresh()) return;
    if (W.pendingPlan) return toast('请先确认或撤销待处理的计划调整');
    if (document.getElementById('conf-import')) return;
    const initial = W, signature = JSON.stringify(W);
    const dialog = document.createElement('dialog');
    dialog.id = 'conf-import';
    dialog.setAttribute('aria-labelledby','conf-title');
    dialog.innerHTML = `
      <header><div><h2 id="conf-title">导入 CONF</h2>
        <p>生成运行用例，沿用当前测试环境、路径和来源用例的评价目标。</p></div>
        <button data-cf="close" aria-label="关闭">×</button></header>
      <div class="cf-body">
        <label class="cf-drop" for="cf-file">
          <b>选择或拖入 .conf 文件</b><span>UTF-8 · 标准 14 列 · 只在本机解析</span>
          <input type="file" id="cf-file" accept=".conf">
        </label>
        <div id="cf-options" hidden>
          <fieldset><legend>导入方式</legend>
            <label><input type="radio" name="cf-mode" value="merge" checked>智能合并</label>
            <label><input type="radio" name="cf-mode" value="append">仅追加</label>
            <label><input type="radio" name="cf-mode" value="replace">全量替换</label>
          </fieldset>
          <p id="cf-tip"></p><div id="cf-summary" aria-live="polite"></div>
          <div id="cf-binding" hidden>
            <button data-cf="unresolved">勾选所有待关联行</button>
            <select aria-label="来源 Case" id="cf-source"></select>
            <button data-cf="bind">指定来源</button>
          </div>
          <div id="cf-preview"></div>
        </div>
        <div id="cf-message" role="alert"></div>
      </div>
      <footer><button data-cf="errors" hidden>下载错误清单</button>
        <span class="spacer"></span><button data-cf="close">取消</button>
        <button class="primary" disabled data-cf="commit">确认导入</button></footer>`;
    document.body.append(dialog);
    const get = id => dialog.querySelector('#cf-'+id);
    const action = key => dialog.querySelector(`[data-cf="${key}"]`);
    const mode = () => dialog.querySelector('[name="cf-mode"]:checked').value;
    const chosen = new Set(), size = 20;
    let file, catalog, plan, page = 0, sequence = 0;
    const current = () => dialog.open && available() && W === initial && JSON.stringify(W) === signature;
    const message = text => { get('message').textContent = text; };
    function renderPage() {
      const pages = Math.max(1, Math.ceil(plan.lines.length / size));
      page = Math.max(0,Math.min(page,pages-1));
      const body = plan.lines.slice(page*size,(page+1)*size).map(item => {
        const {values:v,source,row,action:label,changes,errors,missing,line} = item;
        const status = errors.length ? '错误' : label;
        const detail = errors.length ? errors.join('；') :
          label === '更新' ? changes.map(k=>`${k} ${display(source[k])} → ${display(row[k])}`).join('，') :
          label === '新增' ? item.reason : '参数相同';
        const box = item.canBind ? `<input type="checkbox" aria-label="选择第 ${line} 行" data-cf-line="${line}" ${chosen.has(line)?'checked':''}>` : '';
        return `<tr><td>${box} ${line}</td>
          <td><b>${esc(v.name || '—')}</b><small>${source ? esc(sourceLabel(source)) : '待关联'}</small></td>
          <td>${esc(display(v.input_len))} / ${esc(display(v.output_len))}<small>N ${display(v.data_num)} · C ${display(v.concurrency)} · R ${display(v.request_rate)}</small></td>
          <td><b class="cf-state" data-state="${status}">${status}</b> ${esc(detail)}
            ${missing?.length ? `<small class="cf-pending">待补充 ${esc(missing.join('、'))}</small>` : ''}
            ${row?.derived ? '<small>自定义用例 · 保留来源关联</small>' : ''}</td></tr>`;
      }).join('');
      get('preview').innerHTML = `<div class="cf-scroll"><table><thead><tr>
        <th>行号</th><th>运行名称 / 来源</th><th>输入 / 输出与压力</th><th>处理结果</th>
        </tr></thead><tbody>${body}</tbody></table></div>
        ${pages > 1 ? `<div class="cf-pages"><button data-cf="prev" ${page?'':'disabled'}>上一页</button>
          ${page+1} / ${pages}<button data-cf="next" ${page+1<pages?'':'disabled'}>下一页</button></div>` : ''}`;
      get('binding').hidden = !plan.lines.some(x=>x.canBind);
      action('bind').textContent = `指定来源（${chosen.size}）`;
      action('bind').disabled = !chosen.size;
      action('unresolved').disabled = !plan.lines.some(x=>x.canBind && !x.source);
    }

    function refresh() {
      action('commit').disabled = true;
      plan = preview(file,catalog,mode());
      const count = key => plan.lines.filter(x=>!x.errors.length && x.action===key).length;
      const pending = plan.lines.filter(x=>x.missing?.length && !x.errors.length).length;
      get('tip').textContent = {
        merge:'同名更新，其他用例保留。空字段按待补充处理，不自动补值。',
        append:'只新增用例。与草稿同名时请修改名称，或切换到智能合并。',
        replace:'仅保留文件中的用例，其他行将被移除。确认前请核对范围。'
      }[mode()];
      const deleted = plan.removed.map(x=>x.name);
      get('summary').innerHTML = `<b>文件 ${plan.lines.length} 条</b>　新增 ${count('新增')}　更新 ${count('更新')}　相同 ${count('保留')}　移除 ${deleted.length}　待补充 ${pending}　错误 ${plan.issues.length}
        ${deleted.length ? `<details><summary>查看将移除的用例</summary>${esc(deleted.join('、'))}</details>` : ''}`;
      action('errors').hidden = !plan.issues.length;
      action('commit').disabled = !!plan.issues.length;
      renderPage();
      message(plan.issues[0] || (pending ? '存在待补充参数，可导入草稿，请在正式生成前补齐。' : ''));
    }

    async function load(files) {
      const id = ++sequence;
      file = plan = null;
      page = 0;
      chosen.clear();
      action('errors').hidden = get('options').hidden = action('commit').disabled = true;
      dialog.querySelector('.cf-drop b').textContent = '选择或拖入 .conf 文件';
      dialog.querySelector('.cf-drop span').textContent = 'UTF-8 · 标准 14 列 · 只在本机解析';
      dialog.querySelector('[value="merge"]').checked = true;
      try {
        if (files.length !== 1 || !/\.conf$/i.test(files[0].name)) throw Error('请选择一个 .conf 文件');
        const input = files[0];
        if (input.size > 8*1024*1024) throw Error('文件超过 8 MB，请拆分后导入');
        message('正在读取文件…');
        const buffer = await input.arrayBuffer();
        if (id !== sequence || !dialog.open) return;
        if (!current()) throw Error('草稿已变化，请重新打开导入窗口');
        let text;
        try { text = new TextDecoder('utf-8',{fatal:true}).decode(buffer); }
        catch { throw Error('无法读取文件，请保存为 UTF-8 编码'); }
        file = parse(text);
        catalog = sources();
        get('source').replaceChildren(...catalog.choices.map((row,i)=>new Option(sourceLabel(row),String(i))));
        get('options').hidden = false;
        dialog.querySelector('.cf-drop b').textContent = input.name;
        dialog.querySelector('.cf-drop span').textContent = '点击或拖入其他文件';
        refresh();
      } catch (error) {
        if (id === sequence) message(error.message);
      }
    }

    function commit() {
      if (!file || !plan || plan.issues.length) return;
      const replace = mode() === 'replace';
      if (replace && !confirm(`确认全量替换？草稿原有 ${W.rows.length} 条，将移除 ${plan.removed.length} 条，导入后共 ${plan.rows.length} 条。`)) return;
      if (!lcFresh() || !current()) {
        dialog.close();
        toast('工作区或草稿已变化，请重新预览');
        return;
      }
      refresh();
      if (plan.issues.length) return;
      const changed = plan.lines.some(x=>x.action!=='保留') || plan.removed.length ||
        (replace && plan.rows.some((row,i)=>row.uid!==W.rows[i]?.uid));
      if (changed) apply(plan);
      dialog.close();
      if (changed) render();
      toast(changed ? `已导入，当前草稿共 ${W.rows.length} 条运行用例` : '用例与草稿相同，未作修改');
    }

    dialog.addEventListener('change', event => {
      const input = event.target;
      if (input === get('file')) {
        const files = [...input.files];
        input.value = '';
        if (files.length) load(files);
      } else if (input.name === 'cf-mode' && file) {
        chosen.clear();
        refresh();
      } else if (input.dataset.cfLine) {
        const line = Number(input.dataset.cfLine);
        if (input.checked) chosen.add(line); else chosen.delete(line);
        action('bind').textContent = `指定来源（${chosen.size}）`;
        action('bind').disabled = !chosen.size;
      }
    });
    dialog.addEventListener('dragover', event => { event.preventDefault(); });
    dialog.addEventListener('drop', event => {event.preventDefault(); load([...event.dataTransfer.files]);});
    dialog.addEventListener('click', event => {
      const key = event.target.closest('[data-cf]')?.dataset.cf;
      if (!key) return;
      try {
        if (key === 'close') dialog.close();
        else if (key === 'commit') commit();
        else if (key === 'errors') download('conf-errors.txt',plan.issues.join('\r\n'),'text/plain;charset=utf-8');
        else if (key === 'unresolved') {
          chosen.clear();
          for (const x of plan.lines) if (x.canBind && !x.source) chosen.add(x.line);
          renderPage();
        } else if (key === 'bind') {
          for (const record of file.records) if (chosen.has(record.line)) record.choice = Number(get('source').value);
          chosen.clear();
          refresh();
        } else if (key === 'prev' || key === 'next') {
          page += key === 'prev' ? -1 : 1;
          renderPage();
        }
      } catch (error) { message(error.message); }
    });
    const dismiss = () => dialog.close();
    window.addEventListener('pagehide',dismiss,{once:true});
    dialog.addEventListener('close',()=>{
      window.removeEventListener('pagehide',dismiss);
      dialog.remove();
    },{once:true});
    dialog.showModal();
    get('file').focus();
  }
  return {controls,exportFile,open};
})();
