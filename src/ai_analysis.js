// AI is a companion to an existing selection. No business workspace writes.
window.labAI = (() => {
  'use strict';
  const team = window.LAB_TEAM, hub = window.labTeamAI;
  const shared = team?.role==='shared', temporary=!!shared;
  const enabled = !LC_ADMIN && (team ? !team.control && (shared ? team.ai :
    ['engineer','analyst','admin'].includes(team.role)) : !LAB_SHARED.publicEntry);
  if (!enabled) return {enabled};
  const connected = !!team || LAB_SHARED.mode === 'local';
  const sceneEnabled=connected&&(!team||team.ai);
  const query = new Set(), names = {history:'基线查询', compare:'基线对比', heatmap:'基线热力图', performanceAnalysis:'性能分析',
    ...(sceneEnabled?{scenarioSelection:'AI 辅助选型'}:{})};
  const brands = {gpt:'GPT', kimi:'Kimi'};
  const $ = selector => document.querySelector(selector);
  const text = v => esc(String(v ?? '—'));
  const button = (k, label, cls='', disabled=false) => `<button type="button" data-ai="${text(k)}" class="${cls}" ${disabled?'disabled':''}>${label}</button>`;
  const note = v => `<div class="ai-note">${text(v)}</div>`;
  const row = (left,right='') => `<div class="ai-row"><div>${left}</div><div>${right}</div></div>`;
  const check = (k,label,on) => `<label><input type="checkbox" data-ai-check="${k}" ${on?'checked':''}> ${label}</label>`;
  const sorted = a => [...a].sort();
  const canSelect = !team || team.ai || team.export;
  const action = (n,off=false) => team&&!team.ai?'':button('open','✦ AI 分析','ai-main',!n||off);
  const queryHead = rows => !canSelect?'':`<input data-team-ui class="ai-check" aria-label="勾选当前页" type="checkbox" data-ai-page ${rows.length&&rows.every(r=>query.has(r.key))?'checked':''}>`;
  const queryCell = r => !canSelect?'':`<input data-team-ui class="ai-check" type="checkbox" aria-label="勾选 ${text(r.key)}" data-ai-id="${text(r.key)}" ${query.has(r.key)?'checked':''}>`;
  const panel = document.createElement('aside'), dialog = document.createElement('dialog');
  panel.id='lab-ai'; panel.hidden=true; panel.setAttribute('aria-label','AI 辅助分析');
  dialog.id='ai-dialog';
  if(team){panel.dataset.teamUi='';dialog.dataset.teamUi=''}
  document.body.append(panel,dialog);
  let prefs, edits, activeTab, scope, key='', stamp=0, session=null, target=null, once=false;
  let turns=[], draft='', running=null, error='', pending=false, view='', pendingAction=null;
  let prefsRequest, settingsBusy=false;
  let frozen=null, version=0, opening=0, sceneRestart=0, previewing=false;
  let onceJob=null, activeView='', disposed=false, tempExpiry=0;
  let waitingSince=0, waitingTimer, partial='';
  const catalogCache={};
  const current = () => prefs?.bindings[prefs.active];
  const label = () => team?hub.modelLabel(frozen||current()):current()? current().model+' · '+modeText(current().effort)+(current().blocked?' · 已暂停':''):'模型设置';
  const writable = () => !team || (team.ai && prefs?.canUse && current() && !current().blocked && (!frozen||frozen.canContinue));
  const isScene=()=>scope?.intent.entry==='scenarioSelection';
  const scene=window.makeLabSceneAI({
    button,text,ref,modal,close,api,dialog,
    context:()=>({scope,turns,session,version,stamp,live:liveScope(),busy:pending||previewing,
      writable:writable()&&(!team||turns.filter(t=>!t.once).length<40),frozen:!!frozen}),
    compose(value){
      if(!value||!isScene()||pending||previewing||!writable())return;
      const input=$('#ai-question');
      if(!input)return;
      const next=[draft.trim(),value].filter(Boolean).join('\n');
      if(next.length>input.maxLength)return toast('输入过长，请先精简问题。');
      if(dialog.open)close();
      input.value=draft=next;
      input.focus();input.setSelectionRange(next.length,next.length);
    }
  });
  const modeText = v => ({auto:'厂商默认',fixed:'固定开启',disabled:'关闭思考',enabled:'开启思考'})[v]||v;
  async function api(op, data={}) {
    if(team) return team.post('/api/ai/'+op,data);
    const headers={'Content-Type':'application/json','X-Lab-AI':'1'};
    if(document.body.dataset.labCsrf) headers['X-LAB-CSRF']=document.body.dataset.labCsrf;
    const res=await fetch((document.body.dataset.labApi||'')+'/api/ai/'+op,
      {method:'POST',headers,body:JSON.stringify(data),cache:'no-store',redirect:'error'});
    const value=await res.json();
    if(!res.ok) throw new Error(value.error || '工作台请求失败，请刷新。');
    return value;
  }
  async function config() {
    if(!prefsRequest) prefsRequest=api('preferences').finally(()=>prefsRequest=null);
    const next=await prefsRequest;
    if(team){if(!disposed)prefs=next;return}
    if(!prefs || next.version>=prefs.version || next.version===0) {
      if(prefs && (next.generation!==prefs.generation || scope&&scope.revision!==next.revision)) {
        reset();hide();toast('数据或模型配置已变化，请重新选择分析。');
      }
      prefs=next;
    }
  }
  function modal(title,html,foot='',kind='read') {
    view=kind;
    dialog.innerHTML=`<div class="ai-title">${row('<strong>'+text(title)+'</strong>',button('close','×','ai-x'))}</div>
      <div class="ai-inside">${html}</div>${foot?'<div class="ai-foot">'+foot+'</div>':''}`;
    if(!dialog.open) dialog.showModal();
  }
  function close() {
    if(edits) for(const d of Object.values(edits)) if(d.draft) api('discard',{draft:d.draft}).catch(()=>{});
    edits=null; view=''; settingsBusy=false; pendingAction=null; dialog.close(); dialog.replaceChildren();
  }
  dialog.addEventListener('cancel',e=>{e.preventDefault();if(!settingsBusy)close()});
  function confirm(title,message,yes,fn) {
    pendingAction=fn;
    modal(title,message,button('close','取消')+button('accept',yes,'ai-main'),'confirm');
  }
  function offline() {
    modal('使用 AI 分析','<p>静态页面只支持本地查看。请在共享版的本机发布工作台或已登录的 HTTPS 超级管理员工作台使用个人模型。当前浏览器数据不会自动上传。</p>',button('close','知道了','ai-main'));
  }
  function snapshot() {
    const entry=S.view;
    if(!names[entry]) return null;
    if(entry==='scenarioSelection'){
      // Only the server can project the current authorised catalog and active baseline.
      const intent={entry,revision:LAB_SHARED.revision(),ids:[],releases:[]};
      return {intent,hidden:[],blocked:'',info:'当前有效场景与基线',serial:JSON.stringify(intent)};
    }
    const records=v7rows();
    let ids=[], extra={}, blocked='', hidden=[], excluded='';
    if(entry==='history') {
      const found=new Set(v7queryRows().map(r=>r.key));
      ids=sorted(query);
      hidden=ids.filter(k=>!found.has(k));
      if(hidden.length) blocked='有 '+hidden.length+' 条已移出当前筛选，请先核对范围。';
    } else if(entry==='compare') {
      ids=records.filter(r=>B7.picked.has(r.key)).map(r=>r.key);
      const visible=new Set(v7cmpRows().slice((B7.cmpPage-1)*50,B7.cmpPage*50).map(r=>r.key));
      hidden=ids.filter(k=>!visible.has(k));
    } else if(entry==='heatmap') {
      const heat=baselineHeatmap.analysis();
      ids=heat.ids; extra=heat;
      if(!heat.pairs.length) blocked='当前勾选没有完整配对，可返回普通对比分析原值。';
    } else {
      if(paState.source!=='baseline') blocked='本期 AI 仅使用已发布基线，未授权发送摸高过程轨迹。';
      const groups=paActive.filter(a=>a.levels.length).map(a=>a.levels.map(l=>({ids:l.points.map(p=>p.runId),rep:l.rep?.runId??null})));
      ids=groups.flat(1).flatMap(l=>l.ids);
      const skipped=paActive.reduce((n,a)=>n+a.group.points.length,0)-ids.length;
      if(skipped && !blocked) {
        const short=paActive.some(a=>a.group.blockers.includes(PerformanceAnalysis.shortLoadReason));
        const reason=short?'总请求数小于最大并发数或当前轴无有效档位':paState.axis==='rate'?'请求速率为 0 或无效':'当前轴无有效档位';
        excluded=' · 已排除 '+skipped+' 条（'+reason+'）';
        if(!ids.length) blocked='所选 '+skipped+' 条记录均无可分析档位（'+reason+'），请切换分析维度或重新选择。';
      }
      extra={groups,axis:paState.axis,slo:{...paState.slo},rules:{...paState.rules},strict:paState.strict};
    }
    const byKey=new Map(records.map(r=>[r.key,r]));
    const releases=ids.map(k=>byKey.get(k)?.release || null);
    const intent={entry,revision:LAB_SHARED.revision(),...extra,ids,releases};
    if(team&&entry==='heatmap'&&!intent.selected)intent.originalIds=[...B7.picked];
    const info=(extra.groups?extra.groups.length+' 组 · ':'')+ids.length+' 条'+
      (extra.pairs?' · '+extra.pairs.length+' 对 · '+(ids.length-2*extra.pairs.length)+' 条未配':'');
    const selection=team&&entry==='history'?hidden:[];
    return {intent,hidden,blocked,info:info+excluded,serial:JSON.stringify([intent,excluded,selection])};
  }
  const queryConfirmed = shot => team && shot.intent.entry==='history' && shot.hidden.length;
  // A slow poll should not freeze the clock. Restarting the view preserves elapsed time.
  function waitClock() {
    clearInterval(waitingTimer);
    const clock=panel.querySelector('[data-ai-elapsed]');
    if(!pending||!clock||panel.hidden)return;
    const tick=()=>{clock.textContent=Math.floor((performance.now()-waitingSince)/1000)+' 秒'};
    tick();
    waitingTimer=setInterval(tick,1000);
  }
  function stop(closing=false) {
    const old=running;
    if(old) api(team&&(once||temporary&&closing)?'clear':'cancel',{job:old}).catch(()=>{});
    running=null; pending=false; previewing=false; stamp++;
    clearInterval(waitingTimer);partial='';
    if(team)once=false;
  }
  function discardOnce() {
    if(!team)return;
    if(onceJob)api('clear',{job:onceJob}).catch(()=>{});
    onceJob=null;
    turns=turns.filter(t=>!t.once);
  }
  function reset(reason='') {
    ++opening;
    sceneRestart=0;
    scene.reset();
    discardOnce();
    if(team&&temporary&&session)api('clear',{session}).catch(()=>{});
    stop(true);
    frozen=null;version=0;activeView='';previewing=false;tempExpiry=0;
    panel.replaceChildren(); scope=null; key=''; session=null; once=false; target=null; turns=[]; draft=''; error=reason;
    if(dialog.open && !edits && view!=='offline') close();
  }
  // A read-only summary leaves the native table, sort order and scroll offsets intact.
  function focusResults() {
    if (!scope||frozen) return;
    const entry=scope.intent.entry, page=$('#content');
    if(entry==='heatmap'||!page)return;
    if(isScene())return scene.companion(page);
    page.classList.add('ai-focus');
    page.dataset.aiEntry=entry;
    const m=scope.material, box=document.createElement('section');
    box.className='b7card ai-brief';
    if(team)box.dataset.teamUi='';
    let body='';
    if(entry==='performanceAnalysis') {
      body=m.view.groups.map(g=>ref(g.id)+' '+g.levels.length+' 档 · '+g.levels.filter(l=>l.rep).length+' 个代表').join('　');
    } else {
      body=table(['记录','路径','输入 / 输出','并发','QPS','首字 P90 (ms)','TPOT P90 (ms)','总吞吐 (tps)'],
        m.records.map(r=>[ref(r.id),text(r.path),text(short(r.input)+' / '+short(r.output)),
          ...[r.c,r.qps,r.ttft90,r.tpot90,r.total].map(x=>text(short(x)))]));
    }
    box.innerHTML=row('<b>'+text(names[entry]+' · '+scope.info)+'</b>',
      button('expand',entry==='performanceAnalysis'?'展开工况和规则':'展开筛选和原表','ai-link'))+
      '<div class="ai-summary">'+body+'</div>';
    page.querySelector('.ai-brief')?.remove();
    const heading=page.querySelector('.lab-page-head');
    if(heading)heading.after(box);
    else page.querySelector('.b7card')?.before(box);
    if(window.innerWidth>1150)box.scrollIntoView({block:'nearest'});
  }
  function hide() {
    if(sceneRestart){++opening;sceneRestart=0}
    $('#content .ai-brief')?.remove();
    $('#content')?.classList.remove('ai-focus');
    panel.hidden=true;
    clearInterval(waitingTimer);
    panel.classList.remove('ai-large');
    document.body.classList.remove('ai-split');
  }
  function reveal() {
    panel.hidden=false; document.body.classList.add('ai-split'); focusResults();
  }
  function place(node,content) {
    if(!node)return;
    let slot=node.querySelector(':scope > .ai-zone');
    if(!slot){slot=document.createElement('div');slot.className='ai-zone';node.append(slot)}
    if(team)slot.dataset.teamUi='';
    if(slot.dataset.label!==content){slot.dataset.label=content;slot.innerHTML=content}
  }
  function sync() {
    if(disposed)return;
    const v=S.view;
    if(team&&activeView&&activeView!==v){reset();hide()}
    if(!names[v]) {
      if(!frozen&&(key||!panel.hidden)){reset();hide()}
      $('#ai-settings')?.remove();
      return;
    }
    if(!team&&!$('#ai-settings')) {
      const item=document.createElement('span');item.id='ai-settings';
      item.innerHTML=button('settings','⚙ 模型设置','ai-config');
      $('.topright')?.prepend(item);
    }
    if(team&&!team.ai&&(!team.export||v!=='history'))return;
    const shot=snapshot(), {ids,entry}=shot.intent, count=ids.length;
    if(!frozen && key && (key!==shot.serial||shot.blocked&&!queryConfirmed(shot))) {
      reset('分析范围或条件已变化。重新分析将使用当前选择。'); hide();
    }
    if(scope&&!panel.hidden&&entry!=='heatmap'&&!$('#content .ai-brief'))focusResults();
    if(entry==='scenarioSelection')return;
    const controls=action(count,!!shot.blocked&&!(team&&entry==='history'&&shot.hidden.length));
    if(entry==='history') {
      const msg=shot.hidden.length?button('trim','核对筛选外 '+shot.hidden.length+' 条','ai-status'):'';
      const away=count-Array.from(document.querySelectorAll('[data-ai-id]:checked')).length;
      place($('#content .b7tablehead'),'<b>已选 '+count+' 条'+(away>0?' · 非当前页 '+away+' 条':'')+'</b>'+msg+button('all','全选结果','',!v7queryRows().length)+button('clear','清空','',!count)+controls);
      const checkbox=$('[data-ai-page]');
      if(checkbox) {
        checkbox.checked=!!$('[data-ai-id]')&&!$('[data-ai-id]:not(:checked)');
        checkbox.indeterminate=!checkbox.checked&&!!$('[data-ai-id]:checked');
      }
    } else if(entry==='compare') {
      place($('#content .b7tablehead'),(shot.hidden.length?'<small>非当前页 '+shot.hidden.length+' 条</small>':'')+
        button('all','全选结果','',!v7cmpRows().length)+
        (count?'<button type="button" class="b7plain" data-heat-open data-heat-selection>勾选内热力图 ›</button>':'')+controls);
    } else if(entry==='performanceAnalysis') {
      place($('.pa-head>div:last-child'),controls);
      place($('.pa-tools'),shot.blocked?'<small>'+text(shot.blocked)+'</small>':count?'<b>分析范围 '+text(shot.info)+'</b>':'');
    } else {
      const selected=shot.intent.selected;
      place($('.hm-ops'),(shot.blocked?'<small>暂无完整配对，返回基线对比可分析勾选原值。</small>':'')+'<small>'+(selected?'勾选内 ':'独立图 ')+shot.info+'</small>'+
        (selected?button('full','查看独立全图'):B7.picked.size?button('picked','返回勾选内'):'')+controls);
    }
  }
  const observer=new MutationObserver(list=>{
    if(list.some(item=>!item.target.closest?.('.ai-zone') &&
       (item.target.id==='content'||item.target.id==='bh-body'||item.target.id==='pa-count'||item.target.id==='pa-plot-count'||item.target.closest?.('.pa-workbench')))) sync();
  });
  observer.observe($('#content'),{childList:true,subtree:true});
  function deltaList(label,ids) {
    const keys=new Set(ids);
    return '<p>'+label+' '+ids.length+' 条</p><div class="ai-list">'+v7rows().filter(r=>keys.has(r.key)).map(r=>
      '<div>'+text(r.key)+'　'+text(r.model)+' · '+text(v7route(r))+' · '+text(v7short(r.input))+' / C'+text(r.c)+'</div>').join('')+'</div>';
  }
  function heatDirection(m) {
    const pair=m.view.pairs?.[0];
    if(!pair)return '';
    const side=id=>m.records.find(r=>r.id===id)?.[m.view.scene];
    return '对比侧 A '+text(side(pair.A))+' · 基准侧 B '+text(side(pair.B));
  }
  function liveScope() {
    return !!scope && !disposed && (frozen?S.view===activeView:snapshot()?.serial===key);
  }
  // A scope check has no billable side effects. An independent map changes the
  // business selection only after a second check with the server's range ticket.
  async function openConfirmed(s,rangeTicket=null,restart=false) {
    const seq=++opening, initial=stamp, generation=prefs?.generation;
    const selection=s.intent.entry==='scenarioSelection';
    const valid=()=>!disposed&&seq===opening&&snapshot()?.serial===s.serial&&(!selection||stamp===initial);
    if(!valid())return toast('选区或方向已变化，请重新核对。');
    // Keep the draft, but never send a new question with the previous session while scope loads.
    if(selection&&restart&&scope){sceneRestart=seq;paint()}
    try {
      await config();
      if(!valid())return;
      if(team&&(!prefs.canUse||!current()||current().blocked))return toast(prefs.unavailable||'团队 AI 暂不可用，请联系管理员。');
      if(!team&&(!current()||current().blocked))return settings();
      const result=await api('scope',rangeTicket?{intent:s.intent,rangeTicket}:{intent:s.intent});
      if(!valid())return;
      // Limits and advice are published independently of the workspace revision.
      // Reuse a live conversation only after the server has verified the full scope.
      const resume=selection&&!restart&&!frozen&&isScene()&&key===s.serial;
      if(resume&&scope.scopeId===result.scopeId&&generation===prefs.generation&&(!temporary||Date.now()<tempExpiry)){
        scope.pageDraft=s.pageDraft;
        reveal();paint();return;
      }
      const diff=result.change;
      if(!rangeTicket&&diff&&(diff.add.length||diff.drop.length)){
        if(!result.rangeTicket)throw Error('无法确认热力图范围，请重新选择。');
        const show=(title,ids)=>'<details><summary>'+title+' '+ids.length+' 条</summary>'+deltaList(title,ids)+'</details>';
        confirm('确认独立全图范围',
          note('原勾选 '+B7.picked.size+' 条，新增 '+diff.add.length+' 条，移出 '+diff.drop.length+' 条，保留 '+diff.keep.length+' 条。')+
          '<b>'+text(s.info)+'</b><p>'+heatDirection(result.material)+'</p>'+show('新增',diff.add)+show('移出',diff.drop)+
          '<small>确认后同步普通对比的勾选，打开空白对话。发送问题前不计费。</small>',
          '同步勾选并分析',()=>openConfirmed(s,result.rangeTicket));
        return;
      }
      if(rangeTicket)B7.picked=new Set(s.intent.ids);
      const unsent=selection&&isScene()?draft:'';
      reset();hide();
      draft=unsent;
      activeView=S.view;
      if(temporary)tempExpiry=Date.now()+3600000;
      key=snapshot().serial;
      scope={...result,...s};
      if(selection)scope.info=scene.info(scope.material);
      reveal();paint();
      if(resume)toast('选型依据或会话已更新，已新建对话。请核对问题后再发送。');
    } catch(e){if(seq===opening)toast(e.message)}
    finally {
      if(sceneRestart===seq){sceneRestart=0;paint()}
    }
  }
  function choose(restart=false,pageDraft='') {
    if(!connected) return offline();
    const s=snapshot();
    if(!s)return toast('请在基线查询、基线对比或性能分析中选择数据。');
    if(s.intent.entry==='scenarioSelection'){
      if(pending||previewing||sceneRestart){reveal();paint();return}
      return openConfirmed({...s,pageDraft},null,restart);
    }
    if((s.blocked&&!queryConfirmed(s)) || !s.intent.ids.length)return toast(s.blocked||'请先选择数据。');
    if(team){
      if(!team.ai)return;
      if(!restart&&!frozen&&key===s.serial&&scope){reveal();paint();return}
      const run=()=>openConfirmed(s);
      if(s.hidden.length){
        const isQuery=s.intent.entry==='history';
        confirm(isQuery?'核对筛选范围':'确认跨页范围',
          note('已勾选 '+s.info+'，包含以下记录。')+deltaList(isQuery?'筛选外':'非当前页',s.hidden)+
          (isQuery?button('trim-now','移出筛选外记录','ai-link'):''),'保留全部并分析',run);
      }else run();
      return;
    }
    if(key===s.serial && scope) {
      config().then(()=>{if(scope&&key===s.serial){reveal();paint()}}).catch(()=>{reset();hide();toast('请刷新工作台。')});
      return;
    }
    const run=()=>open(s);
    if(s.intent.entry==='compare'&&s.hidden.length) {
      confirm('确认跨页范围',note('将使用全部 '+s.info+'，包含跨页或筛选外的已选记录。')+deltaList('非当前页',s.hidden),'确认分析',run);
    } else if(s.intent.entry==='heatmap'&&!s.intent.selected) {
      const full=new Set(s.intent.ids),add=[...full].filter(k=>!B7.picked.has(k)),drop=[...B7.picked].filter(k=>!full.has(k));
      if(!add.length&&!drop.length) return run();
      confirm('使用本图实际配对记录',note('当前勾选 '+B7.picked.size+' 条。确认后同步更新勾选并分析 '+s.info+'。')+deltaList('将加入',add)+deltaList('将移出',drop),
        '确认并分析',()=>{B7.picked=full;run()});
    } else run();
  }
  function newTeam() {
    if(!team||!team.ai||pending||previewing)return;
    if(!frozen)return choose(true);
    const next=snapshot();
    if(!next?.intent.ids.length&&next?.intent.entry!=='scenarioSelection')return toast('请先在业务页选择新对话的数据。');
    confirm('开始新对话',
      '<p>原会话　'+text(names[scope.intent.entry]+' · '+scope.info)+'</p>'+
      '<p>当前业务选择　'+text(names[next.intent.entry]+' · '+next.info)+'</p>'+
      note('将使用当前选择和团队现用模型，原问题、回答与试算条件均不会转入新对话。'),
      '核对当前选择',()=>{if(next.serial!==snapshot()?.serial)return toast('选择已变化，请重新核对。');choose(true)});
  }
  function restore(h,settings) {
    if(!team||shared||disposed||!h.readable||!h.scope)return;
    reset();hide();
    prefs=settings;frozen=h;activeView=S.view;
    session=h.session;version=h.version;target=h.target??null;
    const m=h.scope.material, v=m.view;
    const info=(v.groups?v.groups.length+' 组 · ':'')+m.records.length+' 条'+
      (v.pairs?' · '+v.pairs.length+' 对 · '+v.unpaired.length+' 条未配':'');
    scope={...h.scope,intent:h.intent,info};
    if(isScene())scope.info=scene.info(m);
    turns=h.turns.map(a=>({...a,q:a.question??a.q,charts:a.charts||[],receipts:a.receipts||[],tools:a.tools||[]}));
    reveal();paint(true);
  }
  function beforeHistory() {
    ++opening;
    if(temporary){reset();hide();return}
    const single=once;
    if(previewing||single&&pending)stop();
    if(single)draft='';
    if(dialog.open)close();
    once=false;previewing=false;discardOnce();paint();
  }
  function deleted(ids) {
    if(ids===null||ids.includes(session)){reset();hide()}
  }
  function edited(h,next,patch) {
    if(session!==h.session||version!==h.version||pending||disposed)return;
    version=next.version;
    if(frozen)frozen={...frozen,...patch,version};
    paint();
  }
  async function open(s) {
    if(s.serial!==snapshot()?.serial)return;
    reset();key=s.serial;const seq=stamp;
    try {
      await config();
      if(seq!==stamp)return;
      if(!current()||current().blocked){key='';return settings()}
      const result=await api('scope',{intent:s.intent});
      if(seq!==stamp||s.serial!==snapshot()?.serial)return;
      scope={...result,...s};reveal();paint();send();
    } catch(e) {if(seq===stamp){reset();toast(e.message)}}
  }


  const ranks={none:'关闭',minimal:'极低',low:'低',medium:'中',high:'高',xhigh:'很高',max:'最高',
    auto:'厂商默认',enabled:'开启思考',disabled:'关闭思考',fixed:'固定开启思考'};
  function newEdit(provider) {
    const saved=prefs.bindings[provider];
    return {provider,models:saved&&catalogCache[provider]?.version===prefs.version?catalogCache[provider].models:[],model:saved?.model||'',effort:saved?.effort||'',memo:{...saved?.memo},
      tools:saved?.tools??true,replace:!saved,seq:0,message:'',status:'',draft:null};
  }
  async function settings() {
    if(team)return;
    if(!connected)return offline();
    try {
      await config();
      edits={gpt:newEdit('gpt'),kimi:newEdit('kimi')};
      activeTab=prefs.active||'gpt';
      if(edits[activeTab].replace) modelForm(); else refreshModels();
    } catch(e){toast(e.message)}
  }
  function pick(d,m) {
    const item=d.models.find(a=>a.id===m);
    if(!item)return;
    d.model=m; d.effort=d.memo[m]||item.default;
    d.tools=item.modes[0]!=='auto'&&(prefs.bindings[d.provider]?.model===m?prefs.bindings[d.provider].tools:true);
    d.message='';
  }
  async function refreshModels(newKey='') {
    const d=edits[activeTab],seq=++d.seq;
    d.status='loading';d.message='';d.confirmDelete=false;
    modelForm();
    try {
      const v=await api('catalog',{provider:d.provider,version:prefs.version,draft:d.draft,key:newKey});
      if(edits?.[d.provider]!==d||seq!==d.seq){api('discard',{draft:v.draft}).catch(()=>{});return}
      if(v.prefs.generation!==prefs.generation) {reset('原配置不可用，已暂停分析。');hide()}
      prefs=v.prefs;d.models=v.models;d.draft=v.draft;d.status='ready';d.at=new Date().toLocaleTimeString();
      if(newKey)d.replace=false;
      if(!d.newKey)catalogCache[d.provider]={models:v.models,version:prefs.version};
      if(!d.model&&d.models.length)pick(d,d.models[0].id);
    } catch(e) {
      if(edits?.[d.provider]!==d||seq!==d.seq)return;
      d.status='error';d.message=e.message;
      try{await config()}catch{}
    }
    if(edits?.[activeTab]===d)modelForm();
  }
  function modelForm(){
    const p=activeTab,d=edits[p],saved=prefs.bindings[p],item=d.models.find(a=>a.id===d.model);
    const busy=settingsBusy||d.status==='loading';
    const valid=d.status==='ready'&&item?.modes.includes(d.effort);
    const same=prefs.active===p&&!d.newKey&&!saved?.blocked&&saved&&saved.model===d.model&&saved.effort===d.effort&&saved.tools===d.tools;
    const tabs=Object.keys(brands).map(id=>button('tab:'+id,brands[id]+' <small>'+
       (prefs.bindings[id]?.blocked?'已暂停':prefs.active===id?'使用中':prefs.bindings[id]?'已保存':'未绑定')+'</small>',
       p===id?'ai-on':'',settingsBusy)).join('');
    let html=`<p class="ai-muted">三处分析共用。${current()?'当前使用 '+text(label()):'先选择要接入的服务。'}</p>
      <div class="ai-tabs">${tabs}</div>`;
    if(d.replace){
      html+=`<label class="ai-field">${brands[p]} API Key</label><div class="ai-flex"><input id="ai-secret" type="password" placeholder="输入个人 API Key" autocomplete="new-password" spellcheck="false" ${busy?'disabled':''}>
       ${button('bind',busy?'获取中…':'获取模型','ai-main',busy)}</div>
       <p class="ai-muted">密钥只交给本工作台的服务端保管。获取列表不发送性能数据。${saved?'取消后原配置仍然有效。':''}</p>`;
      if(saved)html+=button('undoKey','恢复原配置','ai-link',busy);
    } else {
      const status=d.status==='loading'?'正在刷新…':d.status==='error'?'刷新失败，已保留原值':(d.at||'')+' · '+d.models.length+' 个候选';
      const opts=d.models.map(m=>`<option value="${text(m.id)}" ${m.id===d.model?'selected':''}>${text(m.id)}${saved?.model===m.id?' · 已保存':''}</option>`);
      if(!item)opts.unshift(`<option selected disabled>${d.model?text(d.model)+' · 保留原选择':'暂无可用模型'}</option>`);
      html+=row('<b>API Key</b>　'+(d.newKey?'新凭据待验证':'•••••• · 已绑定'),
        button('replace','更换','ai-link',busy)+(saved?button('remove','删除','ai-danger',busy):''));
      if(d.confirmDelete) html+=note('确认删除此服务的凭据和型号偏好？删除当前服务后会停止分析。')+
        button('keep','保留')+button('delete','确认删除','ai-danger');
      html+=row('<label for="ai-model" class="ai-field">模型</label>','<small>'+text(status)+'</small>')+
        '<div class="ai-flex"><select id="ai-model" '+(busy||!d.models.length?'disabled':'')+'>'+opts.join('')+'</select>'+button('refresh','↻ 刷新','',busy)+'</div>';
      const modes=item?.modes || (d.effort?[d.effort]:[]);
      if(modes.length) {
        html+=row('<b>'+(['enabled','fixed'].includes(modes[0])?'思考模式':'推理强度')+'</b>','<small>随型号联动</small>')+
          '<div class="ai-ranks">'+modes.map(m=>button('level:'+m,ranks[m]+(modes.length>1?'<small>'+m+'</small>':''),
            m===d.effort?'ai-on':'',busy||modes.length===1||!item)).join('')+'</div>';
        if(modes[0]==='auto')html+=note('尚未登记此型号的推理选项。使用厂商默认参数，仅测试直读。');
        else html+='<p>'+check('tools','允许模型按需调用所选范围内的只读计算及绘图工具',d.tools)+'</p>';
      }
      if(d.status==='ready'&&!valid)html+=note('原型号或档位已不可用，保留选择并暂停使用。请选择其他可用项。');
      else if(saved?.blocked)html+=note('当前配置已暂停。请重新验证并保存。');
      if(valid)html+='<div class="ai-tip"><strong>'+text(d.model)+' · '+text(modeText(d.effort))+'</strong><br>'+
        (same?'刷新和测试不会改变当前分析。':'保存后使用此配置，业务勾选保留，分析从新对话开始。')+'</div>';
    }
    if(d.message)html+=note(d.message);
    html+='<p class="ai-muted">'+(prefs.persistent?'密钥按 Windows 用户加密保存。':'凭据仅保留在本次服务进程中，重启后需重绑。')+
      '连接测试可能计费。点击 AI 分析或发送时，所选性能指标、模型和配置描述、问题及相关对话会发送至该厂商，请先确认有外发权限。</p>';
    let foot=button('close','关闭','',settingsBusy);
    if(!d.replace)foot+=(same?'':button('probe','仅测试','',!valid||busy))+button(same?'probe':'activate',
      settingsBusy?'测试中…':same?'测试连接':prefs.active&&p!==prefs.active?'测试并切换':'测试并保存','ai-main',!valid||busy);
    modal('模型设置',html,foot,'settings');
  }
  async function saveModel(op){
    const d=edits[activeTab];
    settingsBusy=true;d.message='';modelForm();
    try {
      const result=await api(op==='probe'?'test':op,{provider:d.provider,version:prefs.version,model:d.model,
        effort:d.effort,tools:d.tools,draft:d.draft,confirm:op==='delete'});
      if(edits?.[activeTab]!==d)return;
      if(op==='probe'){d.message='连接测试通过，未更改现用配置。';return}
      const prev=prefs; prefs=result.prefs||result;
      if(op==='delete') delete catalogCache[d.provider];
      else catalogCache[d.provider]={models:d.models,version:prefs.version};
      if(prev.generation!==prefs.generation){reset();hide()}
      close();toast(op==='delete'?'已删除绑定':'已启用 '+label());
    } catch(e) {
      d.message=e.message;
      try{await config()}catch{}
    } finally {
      settingsBusy=false;
      if(edits?.[activeTab]===d)modelForm();
    }
  }
  function modelAction(k,v) {
    if(settingsBusy)return;
    const d=edits[activeTab];
    switch(k) {
      case 'tab':if(activeTab===v)return;activeTab=v;if(!edits[v].replace)return refreshModels();break;
      case 'refresh':return refreshModels();
      case 'bind':{
        const field=$('#ai-secret'),value=field.value.trim();field.value='';
        if(!value){d.message='请先输入 API Key。';break}
        d.newKey=true;return refreshModels(value);
      }
      case 'replace':d.replace=true;break;
      case 'undoKey':edits[activeTab]=newEdit(activeTab);return refreshModels();
      case 'level':d.effort=v;d.memo[d.model]=v;d.message='';break;
      case 'probe':case 'activate':case 'delete':return saveModel(k);
      case 'remove':d.confirmDelete=true;break;
      case 'keep':d.confirmDelete=false;break;
    }
    modelForm();
  }


  const short = n => typeof n==='number'?Number(n.toPrecision(6)):n??'—';
  function ref(id){
    return button('ref:'+id,text(id),'ai-ref');
  }
  function heat(c){
    const xs=[...new Set(c.cells.map(p=>p.x))].sort((a,b)=>a-b);
    const ys=[...new Set(c.cells.map(p=>p.y))].sort((a,b)=>a-b);
    const lookup=new Map(c.cells.map(p=>[p.x+','+p.y,p]));
    const rows=ys.map(y=>[text(y),...xs.map(x=>{
      const p=lookup.get(x+','+y);
      if(!p)return '—';
      const caption=p.value==null?'缺值':text(short(p.value))+'%';
      return button('ref:'+p.id,text(p.id)+'<br>'+caption,p.value>0?'ai-pos':p.value<0?'ai-neg':'');
    })]);
    return '<figure><b>'+text(c.title)+'</b><small>A 相对 B 的改善率 · '+c.cells.length+' 对 · 正值为改善'+
      (c.exclude.length?' · 本图暂不计 '+text(c.exclude.join('、')):'')+'</small>'+
      table(['输入 / 并发',...xs],rows)+'</figure>';
  }
  function chart(c) {
    if(c.kind==='heatmap')return heat(c);
    const pts=c.points, good=pts.filter(p=>p.x!=null&&p.y!=null);
    if(!good.length)return '';
    const pathById=new Map(scope.material.records.map(r=>[r.id,r.path]));
    const paths=[...new Set(good.map(p=>pathById.get(p.id)))];
    // Never connect the end of one route to the beginning of another.
    // Separate panels keep coincident samples selectable at the same scale.
    const split=paths.length>1&&paths.every(Boolean);
    const high=Math.max(.01,...good.map(p=>p.y)), xs=good.map(p=>p.x);
    const xMin=Math.min(...xs), xMax=Math.max(...xs);
    const numeric=c.kind==='scatter'&&xs.every(Number.isFinite)&&xMax>xMin;
    const panelHeight=split?198:179;
    function panel(path,index){
      const group=split?pts.filter(p=>pathById.get(p.id)===path):pts;
      const n=group.length, color=index?'#3563b1':'#088894';
      const point=(p,i)=>[48+350*(numeric?(p.x-xMin)/(xMax-xMin):(i+.5)/n),148-121*p.y/high];
      const lines=[],marks=[];
      group.forEach((p,i)=>{
        if(p.y==null||p.x==null)return;
        const [x,y]=point(p,i), prev=group[i-1], barWidth=Math.min(36,295/n);
        if(c.kind==='line'&&prev&&prev.x!=null&&prev.y!=null){
          const [a,b]=point(prev,i-1);
          lines.push(`<line x1="${a}" y1="${b}" x2="${x}" y2="${y}" stroke="${color}" stroke-width="2"/>`);
        }
        const mark=c.kind==='bar'?`<rect x="${x-barWidth/2}" width="${barWidth}" y="${y}" height="${Math.max(2,148-y)}" rx="2"/>`:
          `<circle cx="${x}" cy="${y}" r="4.5"/>`;
        const label=[p.id,path,p.x,p.y].filter(v=>v!=null).join(' · ');
        marks.push(`<g tabindex="0" role="button" fill="${color}" data-ai="ref:${text(p.id)}" aria-label="${text(label)}">
          <title>${text(label)}</title>${mark}
          ${n<=9?`<text x="${x}" y="${y-9}">${text(short(p.y))}</text>`:''}
          ${i%Math.ceil(n/8)===0?`<text x="${x}" y="166">${text(String(p.x).slice(0,9))}</text>`:''}</g>`);
      });
      return `<g transform="translate(0 ${panelHeight*index+(split?18:0)})">
        ${split?`<text x="42" y="-4" style="font-weight:700;text-anchor:start;fill:${color}">${text(path)}</text>`:''}
        <path fill="none" stroke="#b8cbd8" d="M40 19V148H422"/>
        <text x="20" y="23">${text(Number(high.toPrecision(3)))}</text><text x="25" y="150">0</text>
        ${lines.join('')}${marks.join('')}</g>`;
    }
    const panels=split?paths:[null];
    return `<figure><b>${text(c.title)}</b><small>${text(c.unit)}　/　${text(c.x)} · ${good.length} 个有效点</small>
     <svg viewBox="0 0 440 ${panelHeight*panels.length}" aria-label="${text(c.title)}">${panels.map(panel).join('')}</svg>
     <details><summary>查看同值数据表</summary>${table(['记录','路径',c.x,c.y],pts.map(p=>[ref(p.id),text(pathById.get(p.id)||'—'),text(p.x),text(p.y)]))}</details></figure>`;
  }
  function table(headers,rows,formatted=false) {
    return '<div class="ai-table"><table><thead><tr>'+headers.map(k=>'<th>'+(formatted?k:text(k))+'</th>').join('')+
      '</tr></thead><tbody>'+rows.map(r=>'<tr>'+r.map(v=>'<td>'+v+'</td>').join('')+'</tr>').join('')+'</tbody></table></div>';
  }
  function known(id) {
    if(!scope)return false;
    const m=scope.material;
    return [m.records,m.view.pairs||[],m.view.groups||[]].some(list=>list.some(v=>v.id===id));
  }
  function answer(a,live=false){
    const used=new Set();
    const content=window.labAnswerMarkup(a.answer,{
      escape:text,live,
      reference:id=>known(id)?ref(id):id,
      table:(headers,rows)=>table(headers,rows,true),
      plot:index=>{
        if(!a.charts[index])return null;
        used.add(index);
        return chart(a.charts[index]);
      }
    });
    return content+a.charts.map((c,i)=>used.has(i)?'':chart(c)).join('');
  }
  function evidence(id){
    if(!known(id))return;
    if(isScene()&&scope.material.view.summaryOnly)return;
    const m=scope.material, r=m.records.find(r=>r.id===id), p=m.view.pairs?.find(p=>p.id===id);
    let detail;
    if(r){
      const link=scope.members.find(a=>a.id===id);
      const local=!frozen&&v7rows().find(row=>row.key===link.run&&row.release===link.release);
      const raw=local?'<details><summary>基线查询原表 · '+V7FIELDS.length+' 列</summary>'+
        table(['字段','本地显示值'],V7FIELDS.map(([k,title])=>[text(title),text(k==='path'?v7route(local):v7disp(local[k]))]))+'</details>':'';
      detail='<p>Run　'+text(link.run)+'<br>发布　'+text(link.release)+'</p>'+raw+
        table(['字段','原值或计算值'],Object.entries(r).map(([k,v])=>[text(m.fields[k]||k),text(v)]));
    }else if(p){
      detail=row('对比侧 A '+ref(p.A),'基准侧 B '+ref(p.B))+table(['指标','改善率'],Object.entries(p.improvementPct).map(([k,v])=>[text(m.fields[k]),v==null?'—':text(short(v))+'%']));
    }else{
      detail=table(['档位','原始成员','代表'],m.view.groups.find(g=>g.id===id).levels.map(l=>[text(l.x),l.ids.map(ref).join(' '),l.rep?ref(l.rep):'待选']));
    }
    if(p&&m.view.pairs.length>1){
      const stats=m.view.pairs.filter(x=>x.id!==id);
      const mean=(rows,k)=>{
        const vs=rows.map(x=>x.improvementPct[k]).filter(Number.isFinite);
        return vs.length?short(vs.reduce((a,b)=>a+b,0)/vs.length)+'% ('+vs.length+')':'—';
      };
      detail+='<details><summary>试算暂不计 '+text(id)+' · 原始勾选不变</summary>'+
        table(['等权改善均值','全图（有效对）','暂不计后（有效对）'],Object.keys(p.improvementPct).map(k=>
          [text(m.fields[k]),text(mean(m.view.pairs,k)),text(mean(stats,k))]))+
          (writable()?button('omit:'+id,'仅这次追问影响','ai-link',pending||previewing):'')+'</details>';
    }
    modal(id+' · 数据依据',detail,(isScene()?scene.back():button('range','返回范围'))+
      (writable()?button('follow:'+id,isScene()?'起草追问':'追问此处','ai-main',pending||previewing):''));
  }
  function showRange(){
    if(!scope)return;
    const {records,view:v,fields,notes}=scope.material;
    if(isScene())return scene.range(label());
    modal('本轮范围 · '+scope.info,`<p>${text(label())}　·　版本 ${scope.revision}　·　${target?'试算首字 '+target+' ms':'原目标'}</p>
      ${note((frozen?'以下为历史会话的原始材料。查看不计费。':'')+'自动整理的材料不含内部 Run 编号、文件名和配置脚本。'+(once?'单次试算不带历史。':''))}
      ${team&&v.pairs?'<p>'+heatDirection(scope.material)+'</p>'+table(['指标','有效配对数'],Object.keys(v.pairs[0].improvementPct).map(k=>[text(fields[k]||k),v.pairs.filter(p=>Number.isFinite(p.improvementPct[k])).length])):''}
      ${team&&v.columns?'<h3>对比原值</h3>'+table(['指标',...v.order,...(v.changePct?['第 2 项相对第 1 项']:[])],v.columns.map(k=>[text(fields[k]||k),...records.map(r=>text(r[k])),...(v.changePct?[v.changePct[k]==null?'—':text(short(v.changePct[k]))+'%']:[])])):''}
      ${v.pairs?'<h3>配对 · A 相对 B</h3>'+v.pairs.map(p=>ref(p.id)).join(' ')+'<p>未配 '+(v.unpaired.map(ref).join(' ')||'无')+'</p>':''}
      ${v.groups?'<h3>工况 · '+text(v.axis)+'</h3>'+v.groups.map(g=>ref(g.id)).join(' '):''}
      <h3>已选记录</h3>${table(['记录','模型','路径','输入','并发','QPS'],records.map(r=>[ref(r.id),...[r.model,r.path,r.input,r.c,r.qps].map(text)]))}
      <details><summary>指标说明与发送字段</summary>${table(['名称','解释'],Object.entries(fields).map(([k,v])=>[text(k),text(v)]))}<p>${text(notes)}</p>
      <pre>${text(JSON.stringify(scope.material,null,2))}</pre></details>`,button('close','返回','ai-main'));
  }
  const prompts={
    history:'请分析一下这批性能测试数据，看看有哪些有价值的发现。',
    compare:'请对比分析勾选的性能记录，指出有价值的发现和需要注意的测试差异。',
    heatmap:'请分析当前热力图和两侧的原始性能数据，看看有哪些有价值的发现。',
    performanceAnalysis:'请分析所选工况的性能曲线，哪些区间值得复测？说明依据。'
  };
  function teamPanel(entry,html) {
    const allowed=writable()&&turns.filter(a=>!a.once).length<40;
    const reason=frozen?.reason||(!writable()?'当前仅可回看和管理历史会话。':'本对话已有 40 轮，请新建对话。');
    const kinds=isScene()?'AI 辅助选型':shared?'共享临时分析':frozen?'历史会话':'AI 分析';
    const busy=pending||previewing;
    const next=team.ai?button('new','新对话','ai-link',busy):'';
    const head=row('<strong>✦　'+kinds+'</strong>',
      (!shared?button('history','历史会话','ai-link'):'')+
      button('zoom',panel.classList.contains('ai-large')?'还原':'放大','ai-link')+button('hide','×','ai-x'))+
      row('<span class="tai-model">'+text(label())+'</span>',next)+
      '<div class="ai-range">'+row(text(isScene()?scope.info:names[entry]+' · '+scope.info),button('range','查看范围 ›','ai-link'))+'</div>';
    const empty='<div class="tai-empty">'+
      button('suggest:0','分析主要发现','ai-config',busy)+button('suggest:1',entry==='heatmap'?'排除单点':'如何留余量？','ai-config',busy)+'</div>';
    let compose=note(reason)+(team.ai?button('new','使用当前选择新建','ai-main'):'');
    if(allowed){
      const prior=turns.filter(a=>!a.once).length;
      const provider=brands[current()?.provider]||'团队模型';
      const help=temporary?'关闭后清除':'自动保存，仅本人可见';
      const expanded=panel.querySelector('.ai-send-details')?.open;
      const details='<details class="ai-send-details" '+(expanded?'open':'')+'><summary>费用与发送材料</summary>'+
        '<div class="ai-send-info"><p>单轮自动上限 <b data-ai-budget>'+hub.money(prefs.defaultTurnMicros)+'</b> · 单次预占 '+hub.money(prefs.nextMicros)+'</p>'+
        '<small>每轮至多 '+text(prefs.maxRequests)+' 次请求。发送时按个人及团队剩余额度重新核定，实际按用量结算。</small>'+
        (isScene()&&current()?.provider==='gpt'?'<p>每次推理前向同一厂商核对输入 Token 数，含工具回交。超过报价上限将停止。</p>':'')+
        '<p>发送'+(isScene()?'授权范围内的业务模板、试算条件、核查结果':'选定的性能指标、模型及部署说明')+'、问题和有效历史（'+prior+' 轮）。请确认有权外发，勿输入密钥或客户标识。</p>'+
        (target?' <p>当前历史试算条件为 TTFT P90 ≤ '+text(target)+' ms。</p>':'')+
        row(button('range','查看发送字段','ai-link'),shared?'':button('usage','我的用量','ai-link'))+'</div></details>';
      compose='<div class="ai-box"><textarea rows="2" maxlength="8000" id="ai-question" aria-label="向模型提问" placeholder="'+(isScene()?'直接说需求，也可以随时纠正或换个方向。':'输入问题，Shift + Enter 换行')+'" '+(busy?'disabled':'')+'>'+text(busy?'':draft)+'</textarea>'+
        row('<small>发送'+(isScene()?'选型材料':'所选数据')+'至 '+text(provider)+'</small>',busy?button('stop','停止'):button('send','发送 ↑','ai-main'))+'</div>'+
        row('<small>'+text(once&&busy?'单次试算，不保存本次问答':help)+'</small>',
          turns.length&&!busy&&!isScene()?button('again','重新生成','ai-link'):'')+details;
    }
    return '<div class="ai-title">'+head+'</div><div id="ai-body">'+
      (frozen?'<p class="tai-caption">'+text(frozen.title)+' · 有效至 '+text(hub.time(frozen.expires))+'</p>':'')+
      (html||(isScene()?'':empty))+'</div><div class="ai-compose">'+compose+'</div>';
  }
  function paint(scroll=false) {
    if(!scope||panel.hidden)return;
    if(sceneRestart){
      panel.innerHTML='<div class="ai-title">'+row('<strong>✦　AI 辅助选型</strong>',button('hide','×','ai-x'))+
        '</div><div id="ai-body" role="status">正在准备新对话…</div>';
      return;
    }
    const oldScroll=$('#ai-body')?.scrollTop||0,entry=scope.intent.entry;
    const showScene=isScene();
    panel.setAttribute('aria-label',showScene?'AI 辅助选型':'AI 辅助分析');
    let html=turns.map((a,i)=>`<article><div class="ai-question">${text(a.q)}</div>
      ${row('<small>'+text(a.model)+' · 请求 '+text(modeText(a.effort))+' · '+(a.once?'仅本次':'连续')+(a.target?' · '+a.target+' ms':'')+'</small>',button('copy:'+i,'复制','ai-link'))}
      <div class="ai-content">${answer(a)}</div>
      ${showScene?scene.turn(a,i):''}
      <details><summary>${team&&!(frozen||current())?.tools?'用量明细':'计算与用量 · '+a.tools.length+' 次工具调用'}</summary>
       <p>${text(a.tools.map(t=>t.name).join('、')||'直接分析')} · ${text(a.receipts.length)} 次模型请求</p>
       ${table(['返回型号','输入 Token','输出 Token','耗时 s'],a.receipts.map(r=>[r.model,r.inputTokens,r.outputTokens,r.seconds].map(text)))}
       <small>材料摘要　${text(scope.scopeId)}</small></details></article>`).join('');
    if(showScene&&!turns.length&&!pending&&!previewing)html=scene.welcome();
    if(pending||previewing)html+='<article><div class="ai-question">'+text(draft)+'</div><div id="ai-live" role="status">'+
      (previewing?'正在核对范围和额度…':partial?answer({answer:partial,charts:[]},true):
        '<div class="ai-wait">正在等待模型答复 <span data-ai-elapsed aria-live="off"></span><div>请保留当前页面，结果返回后再继续。</div></div>')+'</div></article>';
    if(error)html+=note(error);
    panel.innerHTML=team?teamPanel(entry,html):`<div class="ai-title">${row('<strong>✦　'+(showScene?'AI 辅助选型':'AI 分析')+'</strong>',button('zoom',panel.classList.contains('ai-large')?'还原':'放大','ai-link')+button('hide','×','ai-x'))}
      ${row(button('settings',text(label())+' ▾','ai-config'),button('new','＋ 新对话','ai-link',pending))}
      <div class="ai-range">${row(text(showScene?scope.info:names[entry]+' · '+scope.info),button('range','查看范围 ›','ai-link'))}</div></div>
      <div id="ai-body">${html||note('已附选定记录与指标定义。可直接提问。')}</div>
      <div class="ai-compose">${pending||showScene?'':row(button('suggest:0','主要发现')+button('suggest:1',entry==='heatmap'?'排除单点':'如何留余量？')+
        (turns.length?button('again','重新生成'):''))}
      <div class="ai-box"><textarea rows="2" maxlength="8000" id="ai-question" aria-label="向模型提问" placeholder="${showScene?'直接说需求，也可以随时纠正或换个方向。':'继续追问…　Shift + Enter 换行'}" ${pending?'disabled':''}>${text(pending?'':draft)}</textarea>
      ${row(showScene?'<small>发送选型材料至 '+text(brands[prefs.active])+'</small>':button('target',target?'首字 ≤ '+target+' ms':'临时目标','ai-link',pending)+check('once','仅问这次',once),
        pending?button('stop','停止'):button('send','发送 ↑','ai-main'))}</div>
      <small>${current()?.tools?'可使用只读工具':'仅直读'} · ${once?'不带历史':turns.filter(t=>!t.once).length+' 轮历史'}　AI 分析请结合原值核验</small></div>`;
    const body=$('#ai-body');
    if(showScene&&!frozen)scene.companion($('#content'));
    waitClock();
    body.scrollTop=scroll?Math.max(0,(body.querySelector('article:last-of-type')?.offsetTop||0)-10):oldScroll;
  }


  async function preview(q,trial) {
    if(previewing||!writable()||pending||!liveScope())return;
    discardOnce();draft=q;error='';
    const seq=++stamp;
    const data={messageId:crypto.randomUUID(),question:q,target:trial,once,session,
      generation:prefs.generation,intent:scope.intent,scopeId:scope.scopeId,temporary,version};
    previewing=true;paint(true);
    try{
      const cost=await api('preview',{...data,autoLimit:true});
      if(seq!==stamp||!previewing)return;
      if(!writable()||!liveScope()||prefs.generation!==data.generation||
        once!==data.once||session!==data.session||version!==data.version||draft!==data.question){
        throw Error('材料或对话已变化，请重新发送。');
      }
      if(!cost.ticket||!Number.isSafeInteger(cost.turnMicros)||!Number.isSafeInteger(cost.nextMicros)||
        cost.nextMicros<0||cost.turnMicros<cost.nextMicros)throw Error('费用上限不完整，请联系管理员。');
      prefs.defaultTurnMicros=cost.turnMicros;
      previewing=false;
      return send(q,trial,{...data,turnMicros:cost.turnMicros,ticket:cost.ticket});
    }catch(e){
      if(seq===stamp){error=e.message;revalidate()}
    }finally{
      if(seq===stamp){previewing=false;once=false;paint(true)}
    }
  }

  async function send(question,trial=target,prepared=null) {
    if(pending||previewing||sceneRestart||!scope)return;
    const q=String(question||draft||(team||isScene()?'':prompts[scope.intent.entry])).trim();
    if(!q)return $('#ai-question')?.focus();
    if(!liveScope()){reset();hide();return toast('选择已变化，请重新发起分析。')}
    if(team&&!prepared)return preview(q,trial);
    const seq=++stamp, single=once;
    waitingSince=performance.now();partial='';
    pending=true;draft=q;error='';paint(true);
    let lastPartial=null;
    const messageId=prepared?.messageId||crypto.randomUUID();
    try{
      const {job}=await api('start',prepared||{messageId,question:q,target:trial,once:single,session:single?null:session,
        generation:prefs.generation,intent:scope.intent,scopeId:scope.scopeId});
      if(seq!==stamp){api(prepared&&(prepared.temporary||prepared.once)?'clear':'cancel',{job}).catch(()=>{});return}
      running=job;
      while(seq===stamp) {
        await new Promise(resolve=>setTimeout(resolve,450));
        if(seq!==stamp)return;
        const data=await api('poll',{job});
        if(seq!==stamp)return;
        if(!liveScope()){reset();hide();return}
        if(data.status==='failed')throw Error(data.error);
        if(data.status==='done') {
          if(data.result.scopeId!==scope.scopeId)throw Error('回答材料不匹配，已拦截。');
          turns.push({...data.result,q,once:single,target:trial});
          if(!single){
            session=data.result.session;
            if(team||isScene())version=data.result.version;
            if(temporary)tempExpiry=Date.now()+3600000;
          }else if(team)onceJob=job;
          once=false;draft='';break;
        }
        const live=$('#ai-live');
        if(data.partial) {
          clearInterval(waitingTimer);partial=data.partial;
          if(!live||(partial===lastPartial&&live.childElementCount))continue;
          const body=$('#ai-body'),auto=body.scrollHeight-body.scrollTop-body.clientHeight<80;
          live.innerHTML=answer({answer:data.partial,charts:[]},true);
          lastPartial=data.partial;
          if(auto)body.scrollTop=body.scrollHeight;
        }
      }
    }catch(e){
      if(seq===stamp) {
        error=e.message;
        if(running)api('cancel',{job:running}).catch(()=>{});
        if(!team)revalidate();
      }
    }finally{
      if(seq===stamp){
        clearInterval(waitingTimer);partial='';
        pending=false;running=null;
        if(team)once=false;
        paint(true);
        if(team)revalidate();
      }
    }
  }
  function condition(){
    modal('临时首字目标',`<p>${once?'仅对本题试算，不进入连续对话。':'新目标将开启独立对话。'} 原始测试判定和 TPOT 目标保留。</p>
      <label>TTFT P90 ≤ <input type="number" id="ai-limit" min="1" max="3600000" value="${target||2000}"> ms</label>`,
      button('unset','撤回','',!target||once)+button('trial','应用并分析','ai-main'));
  }
  function dispatch(k,v,checked=false) {
    if(disposed)return;
    if(team){
      if(!checked&&scope&&['copy','range','ref','omit','follow','scene-detail','scene-edit'].includes(k)){
        const seq=stamp;
        return recheckTeam().then(()=>{if(seq===stamp&&scope&&!disposed)dispatch(k,v,true)});
      }
      if(['settings','target','trial','unset','temporary'].includes(k))return;
      if((pending||previewing)&&['send','suggest','again','omit','follow','new'].includes(k))return;
      if(k==='history'||k==='usage')return hub.open(k);
      if(k==='hide'){reset();hide();return}
      if(k==='new'){close();return newTeam()}
      if(k==='trim-now'){
        const shot=snapshot();close();
        if(shot?.intent.entry==='history'){for(const id of shot.hidden)query.delete(id);render()}
        return;
      }
    }
    if(k==='close'){if(!settingsBusy)close();return}
    if(k==='settings')return settings();
    if(edits)return modelAction(k,v);
    if(k==='new'&&isScene()){close();return choose(true)}
    if(isScene()&&k.startsWith('scene-'))return scene.dispatch(k,v);
    switch(k) {
      case 'accept':{const fn=pendingAction;close();fn?.();break}
      case 'all':{
        const hist=S.view==='history',rows=hist?v7queryRows():v7cmpRows();
        const set=hist?query:B7.picked;
        const next=new Set(rows.map(r=>r.key)),lost=[...set].filter(k=>!next.has(k));
        const apply=()=>{set.clear();for(const id of next)set.add(id);render()};
        if(lost.length)confirm('替换勾选范围',deltaList('将移出',lost),'确认全选结果',apply);else apply();
        break;
      }
      case 'clear':query.clear();render();break;
      case 'trim':{
        const s=snapshot();confirm('核对筛选范围',deltaList('将移出选区',s.hidden),'移出并保留其他记录',()=>{
          for(const id of s.hidden)query.delete(id);render();
        });break;
      }
      case 'full':case 'picked':baselineHeatmap.scopeSwitch(k==='picked');sync();break;
      case 'open':choose();break;
      case 'expand':{
        const focus=$('#content').classList.toggle('ai-focus');
        $('[data-ai="expand"]').textContent=focus?(scope.intent.entry==='performanceAnalysis'?'展开工况和规则':'展开筛选和原表'):'返回分析视图';
        break;
      }
      case 'zoom':panel.classList.toggle('ai-large');paint();break;
      case 'hide':if(isScene())scene.reset();hide();break;
      case 'range':showRange();break;
      case 'ref':evidence(v);break;
      case 'omit':if(team&&!writable())break;close();once=true;send('仅这次试算暂不计 '+v+'，等权改善均值和主要结论有何变化？');break;
      case 'follow':if(isScene())return scene.dispatch('scene-follow',v);close();send('请进一步分析 '+v+' 的结果，给出依据和复测建议。');break;
      case 'copy':navigator.clipboard?.writeText(turns[+v].answer).then(()=>toast('已复制回答'),()=>toast('复制失败，请选中文字复制'));break;
      case 'new':case 'unset':close();stop();scene.reset();target=null;once=false;draft='';turns=[];session=null;version=0;error='';paint();break;
      case 'stop':{
        const preparing=previewing;
        stop();
        error=preparing?'已取消发送。':'已停止。已受理的请求仍可能计费。';
        paint();break
      };
      case 'target':condition();break;
      case 'trial':{
        const n=$('#ai-limit').valueAsNumber;
        if(!Number.isInteger(n)||n<1||n>3600000){$('#ai-limit').focus();return}
        close();if(!once&&n!==target){
          if(temporary&&session)api('clear',{session}).catch(()=>{});
          discardOnce();session=null;version=0;turns=[];target=n;
        }
        send('若将 TTFT P90 目标设为 '+n+' ms，哪些结论会改变？',n);break;
      }
      case 'suggest':send(v==='0'?prompts[scope.intent.entry]:scope.intent.entry==='heatmap'?
        '如果排除影响最大的单点，平均改善还成立吗？':'如果要保留时延余量，优先复测哪档？');break;
      case 'again':{const a=turns.at(-1);if(!a||team&&!writable())break;once=true;send(a.q,a.target);break}
      case 'send':send();break;
    }
  }
  document.addEventListener('click',e=>{
    const node=e.target.closest('[data-ai]');
    if(!node||node.disabled)return;
    e.preventDefault();e.stopPropagation();
    const [k,v]=node.dataset.ai.split(':');dispatch(k,v);
  },true);
  document.addEventListener('change',e=>{
    const el=e.target;
    if(el.hasAttribute('data-ai-id')){
      const id=el.dataset.aiId;
      el.checked?query.add(id):query.delete(id);sync();
    } else if(el.hasAttribute('data-ai-page')){
      for(const tr of document.querySelectorAll('[data-ai-id]')){
        el.checked?query.add(tr.dataset.aiId):query.delete(tr.dataset.aiId);
      }
      render();
    } else if(el.id==='ai-model'){pick(edits[activeTab],el.value);modelForm()}
    else if(el.dataset.aiCheck==='tools'){edits[activeTab].tools=el.checked;modelForm()}
    else if(!team&&el.dataset.aiCheck==='once'){once=el.checked;paint()}
  });
  panel.addEventListener('input',e=>{if(e.target.id==='ai-question')draft=e.target.value});
  document.addEventListener('keydown',e=>{
    if(e.key==='Escape'&&!dialog.open&&!panel.hidden&&!document.querySelector('dialog[open]')) {panel.classList.contains('ai-large')?dispatch('zoom'):dispatch('hide')}
    if(e.target.id==='ai-question'&&e.key==='Enter'&&!e.shiftKey&&!e.isComposing){
      e.preventDefault();if(draft.trim())send();
    }
    if(e.target.matches('g[data-ai]')&&[' ','Enter'].includes(e.key)){e.preventDefault();dispatch('ref',e.target.dataset.ai.split(':')[1])}
  });
  async function recheckTeam() {
    const seq=stamp,prior=prefs?.generation,id=session;
    const valid=()=>!disposed&&seq===stamp&&scope&&session===id;
    try{
      if(temporary&&Date.now()>=tempExpiry)throw Error('临时对话已到期，请重新选择分析。');
      const [cfg,h]=await Promise.all([
        team.post('/api/ai/preferences',{}, {passive:true}),
        id&&!temporary?team.post('/api/ai/read',{session:id},{passive:true}):null
      ]);
      if(!valid())return;
      if(h&&!h.readable)throw Error('内容已不可用。');
      if(h&&!pending&&(h.version!==version||h.canContinue!==(frozen?.canContinue??true)||cfg.generation!==prior||h.scope.revision!==scope.revision)){
        const saved=draft;
        restore(h,cfg);
        if(writable()){draft=saved;paint()}
        return;
      }
      if((!frozen||pending)&&(cfg.generation!==prior||!cfg.canUse||cfg.revision!==scope.revision)){
        throw Error('数据、权限或模型配置已变化，请重新核对。');
      }
      prefs=cfg;
      const budget=panel.querySelector('[data-ai-budget]');
      if(budget)budget.textContent=hub.money(prefs.defaultTurnMicros);
      if(frozen&&h)frozen=h;
    }catch(e){
      if(valid()){reset();hide();toast(e.message)}
    }
  }
  function revalidate() {
    if(!connected||!scope||document.hidden)return;
    if(team)return recheckTeam();
    config().catch(()=>{reset();hide();toast('无法确认分析权限，请刷新工作台。')});
  }
  window.addEventListener('focus',revalidate);
  document.addEventListener('visibilitychange',revalidate);
  setInterval(revalidate,30000);
  function clear() {
    if(team){disposed=true;observer.disconnect();query.clear();prefs=null}
    reset();hide();if(dialog.open)close();
  }
  window.addEventListener('pagehide',clear);
  return {enabled,sceneEnabled,openScene:draft=>choose(false,draft),queryHead,queryCell,syncPage:sync,selected:()=>[...query],restore,beforeHistory,deleted,edited,clear};
})();
