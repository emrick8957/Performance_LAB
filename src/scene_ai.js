// Conversation UI for the existing LAB AI drawer. Only the server computes a verdict.
// A parallel, non-billable trial can be copied into a draft but never mutates a turn.
window.makeLabSceneAI = function(deps) {
  'use strict';
  const {context, button, text, ref, modal, dialog, compose, api}=deps;
  const starts = [
    ['我还不知道怎么选', '说说谁在做什么，哪一步让人等得久。没有参数也可以。', '我还不知道怎么选。能从一次日常操作开始，帮我理清要验证什么吗？'],
    ['按需求选配置', '业务确定了，怎样选模型和卡数？', '我们要做长文档问答，忙时可能有很多人一起查。怎么选配置，还需要了解什么？'],
    ['按资源查覆盖', '手里的资源，哪些业务可以先试？', '想用现有资源做行内补全和变更评审。先看哪项更稳妥？'],
    ['减卡与替代', '想腾出一些卡，怎样判断影响？', '我想从现有服务中腾出一些卡。怎样判断会不会变慢，最值得先补测什么？']
  ];
  const labels = {
    scenes:'业务', model:'模型', cards:'卡数上限', original_cards:'原卡数', config:'配置依据', swap:'更换模型',
    goal:'验证目的', mode:'使用方式', once:'最多测一轮', window:'时段', weights:'请求占比',
    users:'人数', people:'人数口径', shares:'同时请求占比（%）', rate:'总请求速率（次/秒）', minutes:'时长（分钟）',
    i:'输入（Token）', o:'输出（Token）', prefix:'公共前缀（%）', g:'前缀组数 G', n:'请求数 N', nc:'N/C',
    r:'采样速率（次/秒）', c:'并发', f:'首字（秒）', t:'逐 Token（毫秒）', total_s:'整段（秒）',
    percentile:'统一统计口径', ttft_stat:'首字口径', tpot_stat:'逐 Token 口径', profile:'参考门限', min_out:'最低输出（Token/s）', stopped:'停止追问',
    assumptions:'假设', unknowns:'待核'
  };
  const choices = {
    swap:{yes:'允许',no:'禁止',unknown:'待核',test_only:'仅试验允许'},
    goal:{select:'选配置',coverage:'查覆盖',fit:'只验证目标配置',compare:'同条件对照',unknown:'待定'},
    people:{online:'在线人数',accounts:'账号数',unknown:'待核'},
    mode:{mixed:'混跑',separate:'分开使用',unknown:'待核'},
    g:{shared:'高度共享',high:'高度共享',quarter:'中等共享',solo:'独立上下文',none:'无固定共享',auto:'不限'},
    ttft_stat:{P90:'P90',AVG:'平均'}, tpot_stat:{P90:'P90',AVG:'平均'},
    profile:{fast:'低时延',bulk:'高吞吐'}
  };
  const name = id => context().scope.material.sceneSettings.templates[id]?.[0] || id;
  const unique = list => [...new Set(list.filter(Boolean))];
  const line = list => list.filter(Boolean).join(' · ');
  const info = m => line([m.view.summaryOnly?'仅看初筛':'有效基线',m.view.count+' 条','门限 v'+m.sceneSettings.limitRevision]);
  function guidance(m) {
    if(!m.view.count)return '<p class="sai-guide">暂无有效基线。可以先说一次实际操作，梳理要测的条件。选配置前还需要相同负载的实测。</p>';
    if(m.view.summaryOnly)return '<p class="sai-guide">当前权限可逐项初筛、改条件试算和下载摘要。核查实测明细请联系有权限的同事。</p>';
    return '';
  }
  const gaps = scene => unique([...(scene.state.unknowns||[]),...scene.result.gaps]);
  const assumptions = scene => unique([...(scene.state.assumptions||[]),...scene.result.assumptions]);
  const statement = '仅用于初筛，持续承载和混跑效果需另行验证。';
  const present = v => v!=null && v!=='' && (!Array.isArray(v)||v.length);
  function value(k,v) {
    if(k==='scenes')return v.map(name).join('、');
    if(k==='weights')return Object.entries(v).map(([id,p])=>name(id)+' '+p+'%').join('、');
    if(Array.isArray(v))return v.join(' / ');
    if(typeof v==='boolean')return v?'是':'否';
    return choices[k]?.[v]||String(v);
  }
  function conditions(state, trace=false) {
    const entries = {};
    function add(obj,prefix='') {
      for(const k of Object.keys(labels)) {
        const v=obj[k];
        if(!present(v)||(!trace&&['assumptions','unknowns','stopped'].includes(k)))continue;
        entries[prefix+labels[k]]=value(k,v);
      }
    }
    add(state);
    for(const [id,item] of Object.entries(state.per||{})) add(item,name(id)+' · ');
    return entries;
  }
  const phrase = entries => Object.entries(entries).map(([k,v])=>k+' '+v).join('，');
  function changes(a,b) {
    const old=conditions(a,true), next=conditions(b,true);
    return unique([...Object.keys(old),...Object.keys(next)]).filter(k=>old[k]!==next[k])
      .map(k=>k+'　'+(old[k]??'未指定')+' → '+(next[k]??'撤销'));
  }
  function revision(index) {
    const {turns}=context();
    let v=1;
    for(let i=1;i<=index;i++){
      if(changes(turns[i-1].scene.state,turns[i].scene.state).length)v++;
    }
    return v;
  }
  const list = items => '<ul>'+items.map(s=>'<li>'+text(s)+'</li>').join('')+'</ul>';
  function welcome() {
    const {scope,writable}=context();
    if(!writable)return '';
    return '<section class="sai-welcome"><h3>你想解决什么问题？</h3>'+
      '<p>直接说需求，或选一句开头。发送前可以修改，后续也能随时换个方向。</p>'+guidance(scope.material)+
      (scope.pageDraft?button('scene-page','带入页面条件<small>'+text(scope.pageDraft)+'</small>','sai-start sai-page'):'')+
      starts.map(([title,hint],i)=>button('scene-start:'+i,'<b>'+title+'</b><small>'+hint+'</small>','sai-start')).join('')+
      '<small>点选只填入草稿。请先核对外发内容，勿输入客户标识或密钥。</small></section>';
  }
  function turn(t,i) {
    if(!t.scene)return '';
    const {turns,busy,writable,scope}=context();
    const current=i===turns.length-1, chosen=t.scene;
    const diff=i?changes(turns[i-1].scene.state,chosen.state):[];
    const next=current&&!busy&&writable&&!chosen.state.stopped?chosen.suggestions:[];
    return '<div class="sai-trace">'+
      (diff.length?'<details><summary>'+text(diff[0])+(diff.length>1?' 等 '+diff.length+' 处变动':'')+'</summary>'+list(diff)+'</details>':'')+
      '<div class="ai-row"><small>条件 v'+revision(i)+' · '+gaps(chosen).length+' 项待核</small>'+
      button('scene-detail:'+i,current?'查看条件和试算 ›':'回看本轮条件和结果 ›','ai-link')+'</div></div>'+
      (current&&!busy&&writable?'<div class="sai-options">'+
        (next||[]).map((v,n)=>button('scene-suggest:'+n,text(v),'ai-config')).join('')+
        (scope.pageDraft?button('scene-page','带入页面条件','ai-link'):'')+
        (!chosen.state.stopped?button('scene-correct','纠正条件','ai-link'):'')+
        '</div>':'');
  }

  let selected=null, trial=null, request=null;
  const reset=()=>{selected=null;trial=null;request=null};
  const heading=()=>trial?'独立试算 · 未写入对话':'第 '+(selected+1)+' 轮 · 条件 v'+revision(selected);
  const active=()=>trial||context().turns[selected].scene;
  const back=()=>selected===null?button('range','返回范围'):button('scene-back','返回试算');
  const links=item=>{
    const {material:m}=context().scope;
    if(m.view.summaryOnly)return '';
    return (item.refs||[]).filter(id=>m.records.some(r=>r.id===id)).map(ref).join(' ');
  };
  function results(scene,full) {
    const {state,result}=scene, material=context().scope.material, summary=material.view.summaryOnly;
    const values=Object.entries(conditions(state));
    const rows=result.rows.map(r=>'<section class="sai-item"><div class="ai-row"><b>'+text(r.name)+'</b>'+
      '<span class="sai-status '+(r.passed===true?'ok':r.passed===false?'miss':'')+'">'+text(r.verdict)+'</span></div>'+
      '<p>'+text(r.target)+'</p>'+(r.config&&!summary?'<p>'+text(r.config)+'</p>':'')+
      (summary?'':'<div>'+text(r.reason)+' '+links(r)+'</div>')+'</section>').join('');
    const unknown=gaps(scene), assumptionsList=assumptions(scene);
    return '<div class="sai-results"><b>'+text(result.summary)+'</b><p>'+statement+'</p>'+
      (full?guidance(material):'')+
      (!rows?'<p>可以补充谁在使用、要完成什么操作。也可点「改条件试算」选择业务，查看模板假设。</p>':'')+
      (full&&values.length?'<details '+(values.length<=5?'open':'')+'><summary>当前理解 · '+values.length+' 项</summary><dl>'+values.map(([k,v])=>'<dt>'+text(k)+'</dt><dd>'+text(v)+'</dd>').join('')+'</dl></details>':'')+
      (assumptionsList.length?'<details '+(full&&assumptionsList.length===1?'open':'')+'><summary>试算假设 · '+assumptionsList.length+' 项</summary>'+list(assumptionsList)+'</details>':'')+
      (unknown.length?'<details class="sai-unknown" '+(unknown.length<=2?'open':'')+'><summary>有待核实 · '+unknown.length+' 项'+
        (unknown.length>2?'　'+text(unknown[0].slice(0,45))+(unknown[0].length>45?'…':''):'')+'</summary>'+list(unknown)+'</details>':'')+
      (rows?'<h3>逐项核对</h3><div class="sai-grid">'+rows+'</div>':'')+
      (!summary&&full&&result.plan.length?'<h3>补测与核查建议</h3><ol>'+result.plan.map(r=>
        '<li><b>'+text(line([r.scene,r.action]))+'</b><div>'+text(line([r.config,r.load]))+'</div>'+text(r.reason)+' '+links(r)+'</li>').join('')+'</ol>':'')+
      '</div>';
  }
  function companion(page) {
    if(!page)return;
    const {turns,busy}=context(), index=turns.length-1, chosen=turns[index]?.scene;
    let box=page.querySelector('.sai-brief');
    if(!chosen){box?.remove();return}
    if(!box){
      box=document.createElement('section');box.className='ai-brief sai-brief';
      box.dataset.teamUi='';page.prepend(box);
    }
    const title='选型试算 · 条件 v'+revision(index);
    box.innerHTML='<div class="ai-row"><b>'+title+'</b><div>'+
      button('scene-detail:'+index,'条件、试算与下载')+button('scene-fold','查看场景表','ai-link')+'</div></div>'+
      '<div class="sai-brief-content">'+(busy?'<small>正在核对新问题，以下为上一轮结果。</small>':'')+results(chosen,false)+'</div>';
    box.classList.remove('sai-collapsed');
  }
  function show() {
    const {scope,turns,busy,writable}=context();
    const latest=selected===turns.length-1;
    const chosen=active(), summary=scope.material.view.summaryOnly;
    const foot=!latest||busy?button('close','返回对话'):
      button('scene-edit','改条件试算')+
      (trial&&writable?button('scene-apply','带入草稿'):'')+
      (trial?button('scene-detail:'+selected,'回到原目标'):'')+
      (!summary&&chosen.result.plan.length?button('scene-plan','下载清单'):'')+
      (chosen.result.rows.length?button('scene-summary','下载摘要','ai-main'):button('close','返回对话','ai-main'));
    modal('选型核对 · '+heading(),
      '<div class="sai-meta">'+text(info(scope.material))+' · 建议并发 v'+text(scope.material.sceneSettings.adviceRevision)+'</div>'+
      (!latest?'<p class="ai-note">这是之前的条件。请回到最新一轮核对和下载。</p>':'')+
      (trial?'<p class="ai-note">只比较本次假设。继续对话仍按原目标分析。</p>':'')+
      results(chosen,true)+'<details><summary>本轮用户原话</summary><p>'+text(turns[selected].q)+'</p></details>'+
      '<div class="sai-feedback" role="status"></div>',foot,'scene');
    dialog.scrollTop=0;
  }
  function range(model) {
    const {scope}=context(), {material:m}=scope, cfg=m.sceneSettings;
    const {fastF,fastP,bulkF,bulkP}=cfg.limits, stat=k=>cfg.limits[k+'Stat']==='avg'?'平均':'P90';
    selected=null;trial=null;
    modal('选型材料与授权范围','<b>'+text(model)+'</b><p>'+text(info(m))+' · 排除 '+text(m.view.excluded)+' 条</p>'+
      '<p>'+text(m.notes)+'</p><p>工作区 v'+text(scope.revision)+' · 建议并发 v'+text(cfg.adviceRevision)+'</p>'+
      '<p>低时延首字 '+stat('fastF')+' '+text(fastF)+' 秒，逐 Token '+stat('fastP')+' '+text(fastP)+' 毫秒。高吞吐首字 '+stat('bulkF')+' '+text(bulkF)+' 秒，逐 Token '+stat('bulkP')+' '+text(bulkP)+' 毫秒。</p>'+
      '<details><summary>业务模板 · 仅供试算</summary>'+list(Object.values(cfg.templates).map(([title,i,o,p,c])=>
        title+' · 输入 '+i+' / 输出 '+o+' Token · 前缀 '+p+'% · '+c+' 并发'))+'</details>'+
      (m.view.summaryOnly?'<p>当前身份仅使用初筛汇总，可查看条件与下载摘要。</p>':
        '<p>模型可按问题查证授权范围内的实测与差异。点击编号可查看单条记录。</p>'+
        '<details><summary>有效发布记录</summary>'+m.records.map(r=>ref(r.id)).join(' ')+'</details>')+
      '<details><summary>可用材料与字段</summary><pre>'+text(JSON.stringify(m,null,2))+'</pre></details>',
      button('close','返回','ai-main'));
  }

  const common=['c','f','t','total_s','profile','percentile','ttft_stat','tpot_stat','i','o','prefix','g','n','nc','r','min_out','window'];
  function inputs(obj,keys,prefix='') {
    return '<div class="sai-inputs">'+keys.map(k=>{
      const blank=prefix?'沿用共同条件':'未指定';
      const id='sai-'+text(prefix+k);
      if(choices[k]){
        const options=Object.entries(choices[k]).filter(([key])=>k!=='g'||key!=='high');
        const fixed=k==='g'&&typeof obj[k]==='number';
        if(k==='g')options.push(['fixed','指定组数']);
        const selected=fixed?'fixed':obj[k]==='high'?'shared':obj[k];
        return '<label>'+text(labels[k])+'<select id="'+id+'" data-field="'+k+'"><option value="">'+blank+'</option>'+
          options.map(([key,label])=>'<option value="'+key+'" '+(selected===key?'selected':'')+'>'+text(label)+'</option>').join('')+
          '</select>'+(k==='g'?'<input type="number" aria-label="指定组数" min="0" step="1" placeholder="组数" '+
          (fixed?'value="'+text(obj.g)+'"':'hidden disabled')+' required>':'')+'</label>';
      }
      const type=['model','window','config','percentile','shares'].includes(k)?'text':'number';
      const minimum=['prefix','r','min_out'].includes(k)?'0':'0.000001';
      const step=['cards','original_cards','i','o','n','c','users'].includes(k)?'1':'any';
      const attrs=type==='text'?'maxlength="150"':'min="'+(step==='1'?1:minimum)+'" step="'+step+'"'+(k==='prefix'?' max="100"':'');
      return '<label>'+text(labels[k])+'<input id="'+id+'" data-field="'+k+'" type="'+type+'" '+attrs+
        ' value="'+text(obj[k]??'')+'" placeholder="'+(k==='shares'?'多项用逗号分隔':blank)+'"></label>';
    }).join('')+'</div>';
  }
  function edit() {
    const {scope}=context(), state=active().state, cfg=scope.material.sceneSettings;
    const body='<p>这里的调整只做对照。空白沿用模板或待核。单项条件优先于共同条件。</p>'+
      '<form id="sai-form"><h3>选择业务</h3>'+
      Object.entries(cfg.templates).map(([id,[title]])=>
        '<label class="sai-choice"><input type="checkbox" data-task="'+text(id)+'" '+(state.scenes?.includes(id)?'checked':'')+'> '+text(title)+'</label>').join('')+
      '<h3>共同条件</h3>'+inputs(state,['model','cards','original_cards',...common,...(scope.material.view.summaryOnly?[]:['config'])])+
      '<details '+(state.users||state.shares?.length?'open':'')+'><summary>由人数估算并发</summary>'+
      '<p>直接指定并发优先。按人数估算时，请清空上方并发，人数请选择在线口径。</p>'+
      inputs(state,['users','people','shares'])+'</details>'+
      '<h3>单项条件</h3>'+Object.entries(cfg.templates).map(([id,[title]])=>{
        const item=state.per?.[id]||{};
        return '<details data-item="'+text(id)+'" '+(state.scenes?.includes(id)?'':'hidden')+'><summary>'+
          text(title)+(Object.keys(item).length?' · 已单独指定':'')+'</summary>'+inputs(item,common,id+'-')+'</details>';
      }).join('')+'</form>'+
      '<p>其余限制、假设和待核项沿用本轮。若改变业务范围，请重新核对混跑占比。</p>'+
      '<div class="sai-feedback" role="status"></div>';
    modal('改条件试算 · 不调用模型',body,button('scene-back','取消')+button('scene-evaluate','重新试算','ai-main'),'scene');
    dialog.scrollTop=0;
    const form=dialog.querySelector('#sai-form');
    form.onchange=({target})=>{
      if(target.dataset.field==='g'){
        const input=target.nextElementSibling;
        input.disabled=input.hidden=target.value!=='fixed';
      }
      if(!target.dataset.task)return;
      form.querySelector('[data-item="'+target.dataset.task+'"]').hidden=!target.checked;
    };
    form.onsubmit=event=>event.preventDefault();
  }
  function readForm() {
    const form=dialog.querySelector('#sai-form');
    if(!form||!form.reportValidity())return;
    const state=structuredClone(active().state);
    const chosen=[...form.querySelectorAll('[data-task]:checked')].map(el=>el.dataset.task);
    if(!chosen.length)throw Error('先选择一项要核对的业务。');
    state.scenes=chosen;
    for(const key of ['per','weights'])if(state[key]){
      for(const id of Object.keys(state[key]))if(!chosen.includes(id))delete state[key][id];
    }
    state.per=state.per||{};
    for(const el of form.querySelectorAll('[data-field]')) {
      const id=el.closest('[data-item]')?.dataset.item;
      if(id&&!chosen.includes(id))continue;
      const dest=id?(state.per[id]??={}):state,key=el.dataset.field;
      if(!el.value.trim())delete dest[key];
      else if(key==='g'&&el.value==='fixed')dest[key]=el.nextElementSibling.valueAsNumber;
      else if(key==='shares'){
        const parts=el.value.trim().split(/[,，、\s]+/);
        if(!parts.every(v=>/^\d+(?:\.\d+)?$/.test(v)&&Number(v)<=100)||parts.length>6)
          throw Error('请填 1 到 6 个 0 至 100 的占比，用逗号隔开。');
        dest[key]=parts.map(Number);
      }
      else dest[key]=el.type==='number'?el.valueAsNumber:el.value.trim();
    }
    for(const id of chosen)if(!Object.keys(state.per[id]).length)delete state.per[id];
    return state;
  }
  // Always reauthorize and recompute before a download. Never export stale browser rows.
  async function evaluate(kind) {
    const {scope,turns,session,version,stamp,busy,live}=context();
    const feedback=dialog.querySelector('.sai-feedback');
    if(request||!feedback||!live||busy||selected!==turns.length-1||!dialog.open)return;
    const payload={intent:scope.intent,scopeId:scope.scopeId,session,version,trial:!kind||!!trial};
    const stillHere=()=>{
      const now=context();
      return request===payload&&dialog.open&&feedback.isConnected&&now.live&&now.scope===scope&&
        now.stamp===stamp&&now.version===version&&now.session===session;
    };
    try{
      payload.state=kind?active().state:readForm();
      if(!payload.state)return;
      if(kind)payload.export=kind;
      request=payload;
      feedback.textContent='正在核对当前授权与实测…';
      const next=await api('scene-evaluate',payload);
      if(!stillHere())return;
      if(next.scopeId!==scope.scopeId||!next.scene?.result)throw Error('选型材料已变化，请重新核对。');
      if(kind){
        download(kind,next.scene,scope);
        feedback.textContent='已生成'+(kind==='plan'?'核查清单':'选型摘要')+'。请核对后再转发。';
      }else{
        trial=next.scene;
        show();
      }
    }catch(e){
      if(feedback.isConnected)feedback.textContent=e.message;
    }finally{
      if(request===payload)request=null;
    }
  }
  function download(kind,scene,scope) {
    const now=new Date().toISOString(), cfg=scope.material.sceneSettings;
    const version=line([trial?'独立试算':'当前目标','条件 v'+revision(selected),'材料 v'+scope.revision,
      '门限 v'+cfg.limitRevision,'建议并发 v'+cfg.adviceRevision,now]);
    const {state,result}=scene;
    const caveats=gaps(scene).join(' '), assumptionsText=assumptions(scene).join(' ');
    const plan=kind==='plan';
    let content;
    if(plan) {
      const csvCell=v=>{
        const raw=String(v??'').replace(/[\r\n\t]/g,' ');
        return '"'+(/^[\s\u0000-\u001f]*[=+\-@＝＋－＠]/.test(raw)?"'":'')+raw.replace(/"/g,'""')+'"';
      };
      const rows=[['顺序','业务','建议动作','配置','工况','原因','本轮依据','当前条件','假设','待核','用途与版本'],
        ...result.plan.map((r,i)=>[i+1,r.scene,r.action,r.config,r.load,r.reason,(r.refs||[]).join('、'),
          phrase(conditions(state)),assumptionsText,caveats,version+' · '+statement])];
      content=rows.map(r=>r.map(csvCell).join(',')).join('\r\n');
    }else{
      // Omit the evidence field without rewriting names such as DeepSeek-R1.
      const summaryConditions=conditions({...state,config:null});
      content=['场景选型摘要',version,statement,'',result.summary,
        ...result.rows.map(r=>line([r.name,r.branch,r.verdict,r.target])),
        '', '核对条件',phrase(summaryConditions)||'尚未明确',
        '试算假设',assumptionsText||'无额外假设','仍需核实',caveats||'请核对部署与实际流量。',
        '下一步',...(result.plan.length?unique(result.plan.map(r=>line([r.scene,r.action]))):
          result.rows.map(r=>line([r.name,r.branch,r.passed===true?'复核稳定性和实际流量':
            r.passed===false?'请有明细权限的成员核对超限项，再安排复测':'核对业务条件和目标档实测'])))].join('\r\n');
    }
    const file=new Blob(['\ufeff',content],{type:(plan?'text/csv':'text/plain')+';charset=utf-8'});
    const link=document.createElement('a');
    link.download='LAB_选型'+(plan?'清单_':'摘要_')+(trial?'试算_':'')+now.replace(/[:.]/g,'-')+(plan?'.csv':'.txt');
    link.href=URL.createObjectURL(file);
    link.click();
    setTimeout(()=>URL.revokeObjectURL(link.href),30000);
  }
  function dispatch(action,v) {
    const {turns,scope,busy}=context();
    if(action==='scene-start')return compose(starts[+v]?.[2]);
    if(action==='scene-page')return compose(scope.pageDraft);
    if(action==='scene-suggest')return compose(turns.at(-1)?.scene?.suggestions?.[+v]);
    if(action==='scene-correct')return compose('我想更正一处条件，');
    if(action==='scene-follow')return compose('请解释 '+v+' 与我当前要求的差异，哪些判断需要调整？');
    if(action==='scene-fold'){
      const box=document.querySelector('.sai-brief');
      const folded=box.classList.toggle('sai-collapsed');
      box.querySelector('[data-ai="scene-fold"]').textContent=folded?'展开选型试算':'查看场景表';
      return;
    }
    if(action==='scene-detail'&&turns[+v]?.scene){
      reset();selected=+v;show();return;
    }
    if(selected===null)return;
    if(action==='scene-back'){request=null;show();return}
    if(busy||selected!==turns.length-1)return;
    if(action==='scene-edit')return edit();
    if(action==='scene-evaluate')return evaluate();
    if(action==='scene-summary')return evaluate('summary');
    if(action==='scene-plan'&&!scope.material.view.summaryOnly)return evaluate('plan');
    if(action==='scene-apply'&&trial){
      const diff=changes(turns[selected].scene.state,trial.state);
      if(!diff.length)return toast('当前条件没有变化。');
      compose('请把以下变化作为独立假设，与当前目标比较。原目标保留。\n'+diff.join('\n'));
    }
  }
  return {info,welcome,turn,companion,reset,range,back,dispatch};
};
