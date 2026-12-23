// AI is a companion to an existing selection. No business workspace writes.
window.labAI = (() => {
  'use strict';
  const enabled = !LC_ADMIN && !LAB_SHARED.publicEntry;
  if (!enabled) return {enabled};
  const connected = LAB_SHARED.mode === 'local';
  const query = new Set(), names = {history:'基线查询', compare:'基线对比', heatmap:'基线热力图', performanceAnalysis:'性能分析'};
  const brands = {gpt:'GPT', kimi:'Kimi'};
  const $ = selector => document.querySelector(selector);
  const text = v => esc(String(v ?? '—'));
  const button = (k, label, cls='', disabled=false) => `<button type="button" data-ai="${text(k)}" class="${cls}" ${disabled?'disabled':''}>${label}</button>`;
  const note = v => `<div class="ai-note">${text(v)}</div>`;
  const row = (left,right='') => `<div class="ai-row"><div>${left}</div><div>${right}</div></div>`;
  const check = (k,label,on) => `<label><input type="checkbox" data-ai-check="${k}" ${on?'checked':''}> ${label}</label>`;
  const sorted = a => [...a].sort();
  const action = (n,off=false) => button('open','✦ AI 分析','ai-main',!n||off);
  const queryHead = rows => `<input class="ai-check" aria-label="勾选当前页" type="checkbox" data-ai-page ${rows.length&&rows.every(r=>query.has(r.key))?'checked':''}>`;
  const queryCell = r => `<input class="ai-check" type="checkbox" aria-label="勾选 ${text(r.key)}" data-ai-id="${text(r.key)}" ${query.has(r.key)?'checked':''}>`;
  const panel = document.createElement('aside'), dialog = document.createElement('dialog');
  panel.id='lab-ai'; panel.hidden=true; panel.setAttribute('aria-label','AI 辅助分析');
  dialog.id='ai-dialog';
  document.body.append(panel,dialog);
  let prefs, edits, activeTab, scope, key='', stamp=0, session=null, target=null, once=false;
  let turns=[], draft='', running=null, error='', pending=false, view='', pendingAction=null;
  let prefsRequest, settingsBusy=false;
  const catalogCache={};
  const current = () => prefs?.bindings[prefs.active];
  const label = () => current()? current().model+' · '+modeText(current().effort)+(current().blocked?' · 已暂停':''):'模型设置';
  const modeText = v => ({auto:'厂商默认',fixed:'固定开启',disabled:'关闭思考',enabled:'开启思考'})[v]||v;
  async function api(op, data={}) {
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
        const reason=paState.axis==='rate'?'请求速率为 0 或无效':'当前轴无有效档位';
        excluded=' · 已排除 '+skipped+' 条（'+reason+'）';
        if(!ids.length) blocked='所选 '+skipped+' 条记录均无可分析档位（'+reason+'），请切换分析维度或重新选择。';
      }
      extra={groups,axis:paState.axis,slo:{...paState.slo},rules:{...paState.rules},strict:paState.strict};
    }
    const byKey=new Map(records.map(r=>[r.key,r]));
    const releases=ids.map(k=>byKey.get(k)?.release || null);
    const intent={entry,revision:LAB_SHARED.revision(),...extra,ids,releases};
    const info=(extra.groups?extra.groups.length+' 组 · ':'')+ids.length+' 条'+
      (extra.pairs?' · '+extra.pairs.length+' 对 · '+(ids.length-2*extra.pairs.length)+' 条未配':'');
    return {intent,hidden,blocked,info:info+excluded,serial:JSON.stringify([intent,excluded])};
  }
  function stop() {
    const old=running;
    if(old) api('cancel',{job:old}).catch(()=>{});
    running=null; pending=false; stamp++;
  }
  function reset(reason='') {
    stop(); panel.replaceChildren(); scope=null; key=''; session=null; once=false; target=null; turns=[]; draft=''; error=reason;
    if(dialog.open && !edits && view!=='offline') close();
  }
  // A read-only summary leaves the native table, sort order and scroll offsets intact.
  function focusResults() {
    if (!scope) return;
    const entry=scope.intent.entry, page=$('#content');
    if(entry==='heatmap'||!page)return;
    page.classList.add('ai-focus');
    page.dataset.aiEntry=entry;
    const m=scope.material, box=document.createElement('section');
    box.className='b7card ai-brief';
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
    const anchor=page.querySelector('.pa-workbench,.b7card');
    anchor?.before(box);
    if(window.innerWidth>1150)box.scrollIntoView({block:'nearest'});
  }
  function hide() {
    $('#content .ai-brief')?.remove();
    $('#content')?.classList.remove('ai-focus');
    panel.hidden=true;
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
    if(slot.dataset.label!==content){slot.dataset.label=content;slot.innerHTML=content}
  }
  function sync() {
    const v=S.view;
    if(!names[v]) {
      if(key||!panel.hidden){reset();hide()}
      $('#ai-settings')?.remove();
      return;
    }
    if(!$('#ai-settings')) {
      const item=document.createElement('span');item.id='ai-settings';
      item.innerHTML=button('settings','⚙ 模型设置','ai-config');
      $('.topright')?.prepend(item);
    }
    const shot=snapshot(), {ids,entry}=shot.intent, count=ids.length;
    if(key && (key!==shot.serial||shot.blocked)) {
      reset('分析范围或条件已变化。重新分析将使用当前选择。'); hide();
    }
    if(scope&&!panel.hidden&&entry!=='heatmap'&&!$('#content .ai-brief'))focusResults();
    const controls=action(count,!!shot.blocked);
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
  function choose() {
    if(!connected) return offline();
    const s=snapshot();
    if(s.blocked || !s.intent.ids.length)return toast(s.blocked||'请先选择数据。');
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
    const high=Math.max(0.01,...good.map(p=>p.y)), xs=good.map(p=>p.x), n=pts.length;
    const point=(p,i)=>{const ax=c.kind==='scatter'&&xs.every(Number.isFinite)&&Math.max(...xs)>Math.min(...xs)?
      (p.x-Math.min(...xs))/(Math.max(...xs)-Math.min(...xs)):(i+.5)/n;
      return [48+350*ax,148-121*p.y/high]};
    const out=pts.map((p,i)=>{
      if(p.y==null||p.x==null)return '';
      const [x,y]=point(p,i), prev=pts[i-1], barWidth=Math.min(36,295/n);
      let line='';
      if(c.kind==='line'&&prev&&prev.x!=null&&prev.y!=null){
        const [a,b]=point(prev,i-1);line=`<line x1="${a}" y1="${b}" x2="${x}" y2="${y}" stroke="#088894" stroke-width="2"/>`;
      }
      const mark=c.kind==='bar'?`<rect x="${x-barWidth/2}" width="${barWidth}" y="${y}" height="${Math.max(2,148-y)}" rx="2"/>`:
        `<circle cx="${x}" cy="${y}" r="4.5"/>`;
      return line+`<g tabindex="0" role="button" data-ai="ref:${text(p.id)}" aria-label="${text(p.id+' '+p.x+' '+p.y)}">
        <title>${text(p.id+' · '+p.x+' / '+p.y)}</title>${mark}
        ${n<=9?`<text x="${x}" y="${y-9}">${text(short(p.y))}</text>`:''}
        ${i%Math.ceil(n/8)===0?`<text x="${x}" y="166">${text(String(p.x).slice(0,9))}</text>`:''}</g>`;
    }).join('');
    return `<figure><b>${text(c.title)}</b><small>${text(c.unit)}　/　${text(c.x)} · ${good.length} 个有效点</small>
     <svg viewBox="0 0 440 179" aria-label="${text(c.title)}"><path fill="none" stroke="#b8cbd8" d="M40 19V148H422"/>
       <text x="20" y="23">${text(Number(high.toPrecision(3)))}</text><text x="25" y="150">0</text>${out}</svg>
     <details><summary>查看同值数据表</summary>${table(['记录',c.x,c.y],pts.map(p=>[ref(p.id),text(p.x),text(p.y)]))}</details></figure>`;
  }
  function table(headers,rows) {
    return '<div class="ai-table"><table><thead><tr>'+headers.map(k=>'<th>'+text(k)+'</th>').join('')+
      '</tr></thead><tbody>'+rows.map(r=>'<tr>'+r.map(v=>'<td>'+v+'</td>').join('')+'</tr>').join('')+'</tbody></table></div>';
  }
  function inline(line) {
    return text(line).replace(/\*\*([^*\n]+)\*\*/g,'<strong>$1</strong>').replace(/`([^`]+)`/g,'<code>$1</code>')
      .replace(/\b([RPG]\d{2,})\b/g,(all,id)=>known(id)?ref(id):all);
  }
  function known(id) {
    if(!scope)return false;
    const m=scope.material;
    return [m.records,m.view.pairs||[],m.view.groups||[]].some(list=>list.some(v=>v.id===id));
  }
  function answer(a){
    const used=new Set(), parts=a.answer.split(/(\[\[chart:\d+\]\])/);
    const blocks=parts.map(part=>{
      const index=part.match(/^\[\[chart:(\d+)\]\]$/)?.[1];
      if(index&&a.charts[index-1]){used.add(+index-1);return chart(a.charts[index-1])}
      const lines=part.split('\n'), result=[];
      for(let i=0;i<lines.length;i++){
        const line=lines[i].trim();
        if(!line)continue;
        if(line.includes('|')&&/^\|?\s*:?-{2,}.*\|/.test(lines[i+1]?.trim()||'')){
          const cells=s=>s.trim().replace(/^\||\|$/g,'').split('|').map(x=>x.trim());
          const body=[];i++;
          while(lines[i+1]?.includes('|'))body.push(cells(lines[++i]).map(inline));
          result.push(table(cells(line),body));continue;
        }
        result.push(/^#{1,6}\s/.test(line)?'<h3>'+inline(line.replace(/^#+\s*/,''))+'</h3>':'<p>'+inline(line.replace(/^[-*] /,'• '))+'</p>');
      }
      return result.join('');
    });
    return blocks.join('')+a.charts.map((c,i)=>used.has(i)?'':chart(c)).join('');
  }
  function evidence(id){
    if(!known(id))return;
    const m=scope.material, r=m.records.find(r=>r.id===id), p=m.view.pairs?.find(p=>p.id===id);
    let detail;
    if(r){
      const link=scope.members.find(a=>a.id===id);
      const local=v7rows().find(row=>row.key===link.run&&row.release===link.release);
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
          button('omit:'+id,'仅这次追问影响','ai-link',pending)+'</details>';
    }
    modal(id+' · 数据依据',detail,button('range','返回范围')+button('follow:'+id,'追问此处','ai-main',pending));
  }
  function showRange(){
    if(!scope)return;
    const {records,view:v,fields,notes}=scope.material;
    modal('本轮范围 · '+scope.info,`<p>${text(label())}　·　版本 ${scope.revision}　·　${target?'试算首字 '+target+' ms':'原目标'}</p>
      ${note('只发送以下材料、问题和本次对话的有效历史。内部 Run 编号、文件名和配置脚本留在 LAB。')}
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
  function paint(scroll=false) {
    if(!scope||panel.hidden)return;
    const oldScroll=$('#ai-body')?.scrollTop||0,entry=scope.intent.entry;
    let html=turns.map((a,i)=>`<article><div class="ai-question">${text(a.q)}</div>
      ${row('<small>'+text(a.model)+' · 请求 '+text(modeText(a.effort))+' · '+(a.once?'仅本次':'连续')+(a.target?' · '+a.target+' ms':'')+'</small>',button('copy:'+i,'复制','ai-link'))}
      <div class="ai-content">${answer(a)}</div>
      <details><summary>计算与用量 · ${a.tools.length} 次工具调用</summary>
       <p>${text(a.tools.map(t=>t.name).join('、')||'直接分析')} · ${text(a.receipts.length)} 次模型请求</p>
       ${table(['返回型号','输入 Token','输出 Token','耗时 s'],a.receipts.map(r=>[r.model,r.inputTokens,r.outputTokens,r.seconds].map(text)))}
       <small>材料摘要　${text(scope.scopeId)}</small></details></article>`).join('');
    if(pending)html+='<article><div class="ai-question">'+text(draft)+'</div><div id="ai-live" role="status">正在分析…</div></article>';
    if(error)html+=note(error);
    panel.innerHTML=`<div class="ai-title">${row('<strong>✦　AI 分析</strong>',button('zoom',panel.classList.contains('ai-large')?'还原':'放大','ai-link')+button('hide','×','ai-x'))}
      ${row(button('settings',text(label())+' ▾','ai-config'),button('new','＋ 新对话','ai-link',pending))}
      <div class="ai-range">${row(text(names[entry]+' · '+scope.info),button('range','查看范围 ›','ai-link'))}</div></div>
      <div id="ai-body">${html||note('已附选定记录与指标定义。可直接提问。')}</div>
      <div class="ai-compose">${pending?'':row(button('suggest:0','主要发现')+button('suggest:1',entry==='heatmap'?'排除单点':'如何留余量？')+
        (turns.length?button('again','重新生成'):''))}
      <div class="ai-box"><textarea rows="2" maxlength="8000" id="ai-question" aria-label="向模型提问" placeholder="继续追问…　Shift + Enter 换行" ${pending?'disabled':''}>${text(pending?'':draft)}</textarea>
      ${row(button('target',target?'首字 ≤ '+target+' ms':'临时目标','ai-link',pending)+check('once','仅问这次',once),
        pending?button('stop','停止'):button('send','发送 ↑','ai-main'))}</div>
      <small>${current()?.tools?'可使用只读工具':'仅直读'} · ${once?'不带历史':turns.filter(t=>!t.once).length+' 轮历史'}　AI 分析请结合原值核验</small></div>`;
    const body=$('#ai-body');
    body.scrollTop=scroll?Math.max(0,(body.querySelector('article:last-of-type')?.offsetTop||0)-10):oldScroll;
  }


  async function send(question,trial=target) {
    if(pending||!scope)return;
    const q=String(question||draft||prompts[scope.intent.entry]).trim();
    if(!q)return;
    if(snapshot()?.serial!==key){reset();hide();return toast('选择已变化，请重新发起分析。')}
    const seq=++stamp, single=once;
    pending=true;draft=q;error='';paint(true);
    const started=Date.now();
    const messageId=crypto.randomUUID();
    try{
      const {job}=await api('start',{messageId,question:q,target:trial,once:single,session:single?null:session,
        generation:prefs.generation,intent:scope.intent,scopeId:scope.scopeId});
      if(seq!==stamp){api('cancel',{job}).catch(()=>{});return}
      running=job;
      while(seq===stamp) {
        await new Promise(resolve=>setTimeout(resolve,450));
        if(seq!==stamp)return;
        const data=await api('poll',{job});
        if(seq!==stamp)return;
        if(snapshot()?.serial!==key){reset();hide();return}
        if(data.status==='failed')throw Error(data.error);
        if(data.status==='done') {
          if(data.result.scopeId!==scope.scopeId)throw Error('回答材料不匹配，已拦截。');
          turns.push({...data.result,q,once:single,target:trial});
          if(!single)session=data.result.session;
          once=false;draft='';break;
        }
        const live=$('#ai-live');
        if(live&&!data.partial)live.textContent='正在分析… '+Math.floor((Date.now()-started)/1000)+' 秒';
        if(live&&data.partial) {
          const body=$('#ai-body'),auto=body.scrollHeight-body.scrollTop-body.clientHeight<80;
          live.textContent=data.partial;
          if(auto)body.scrollTop=body.scrollHeight;
        }
      }
    }catch(e){
      if(seq===stamp) {
        error=e.message;
        if(running)api('cancel',{job:running}).catch(()=>{});
        revalidate();
      }
    }finally{
      if(seq===stamp){pending=false;running=null;paint(true)}
    }
  }
  function condition(){
    modal('临时首字目标',`<p>${once?'仅对本题试算，不进入连续对话。':'新目标将开启独立对话。'} 原始测试判定和 TPOT 目标保留。</p>
      <label>TTFT P90 ≤ <input type="number" id="ai-limit" min="1" max="3600000" value="${target||2000}"> ms</label>`,
      button('unset','撤回','',!target||once)+button('trial','应用并分析','ai-main'));
  }
  function dispatch(k,v) {
    if(k==='close'){if(!settingsBusy)close();return}
    if(k==='settings')return settings();
    if(edits)return modelAction(k,v);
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
      case 'hide':hide();break;
      case 'range':showRange();break;
      case 'ref':evidence(v);break;
      case 'omit':close();once=true;send('仅这次试算暂不计 '+v+'，等权改善均值和主要结论有何变化？');break;
      case 'follow':close();send('请进一步分析 '+v+' 的结果，给出依据和复测建议。');break;
      case 'copy':navigator.clipboard?.writeText(turns[+v].answer).then(()=>toast('已复制回答'),()=>toast('复制失败，请选中文字复制'));break;
      case 'new':case 'unset':close();stop();target=null;once=false;draft='';turns=[];session=null;error='';paint();break;
      case 'stop':stop();error='已停止。已受理的请求仍可能计费。';paint();break;
      case 'target':condition();break;
      case 'trial':{
        const n=$('#ai-limit').valueAsNumber;
        if(!Number.isInteger(n)||n<1||n>3600000){$('#ai-limit').focus();return}
        close();if(!once&&n!==target){session=null;turns=[];target=n}
        send('若将 TTFT P90 目标设为 '+n+' ms，哪些结论会改变？',n);break;
      }
      case 'suggest':send(v==='0'?prompts[scope.intent.entry]:scope.intent.entry==='heatmap'?
        '如果排除影响最大的单点，平均改善还成立吗？':'如果要保留时延余量，优先复测哪档？');break;
      case 'again':{const a=turns.at(-1);once=true;send(a.q,a.target);break}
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
    else if(el.dataset.aiCheck==='once'){once=el.checked;paint()}
  });
  panel.addEventListener('input',e=>{if(e.target.id==='ai-question')draft=e.target.value});
  document.addEventListener('keydown',e=>{
    if(e.key==='Escape'&&!dialog.open&&!panel.hidden) {panel.classList.contains('ai-large')?dispatch('zoom'):hide()}
    if(e.target.id==='ai-question'&&e.key==='Enter'&&!e.shiftKey&&!e.isComposing){
      e.preventDefault();if(draft.trim())send();
    }
    if(e.target.matches('g[data-ai]')&&[' ','Enter'].includes(e.key)){e.preventDefault();dispatch('ref',e.target.dataset.ai.split(':')[1])}
  });
  function revalidate() {
    if(!connected||!scope||document.hidden)return;
    config().catch(()=>{reset();hide();toast('无法确认分析权限，请刷新工作台。')});
  }
  window.addEventListener('focus',revalidate);
  document.addEventListener('visibilitychange',revalidate);
  setInterval(revalidate,30000);
  window.addEventListener('pagehide',()=>{reset();hide();if(dialog.open)close()});
  return {enabled,queryHead,queryCell};
})();
