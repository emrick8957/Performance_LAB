// Team AI dialogs are separate from workspace rendering and storage. The server
// resolves the actor, permissions, prices and billable scope on every request.
window.labTeamAI = (() => {
  'use strict';
  const team=window.LAB_TEAM;
  if(!team||team.role==='visitor')return null;
  const admin=team.admin&&team.control;
  const personal=!team.control&&['admin','engineer','analyst'].includes(team.role);
  const post=(op,data={})=>team.post((admin?'/api/team/ai/':'/api/ai/')+op,data);
  const providers={gpt:'GPT',kimi:'Kimi'};
  const levels={none:'关闭',minimal:'极低',low:'低',medium:'中',high:'高',xhigh:'很高',max:'最高',
    auto:'厂商默认',enabled:'开启思考',disabled:'关闭思考',fixed:'固定开启思考'};
  const modules={history:'基线查询',compare:'普通对比',heatmap:'基线热力图',performanceAnalysis:'性能分析',scenarioSelection:'场景选型'};
  const titles={history:'历史会话',usage:'我的用量',model:'统一模型',cost:'用量与费用'};
  const modelLabel=m=>m?[providers[m.provider],m.model,levels[m.effort]||m.effort,m.tools?'可用只读工具':'仅直读'].filter(Boolean).join(' · '):'尚未启用';
  const stamp=sec=>new Date(sec*1000+8*3600000).toISOString();
  const time=sec=>sec?stamp(sec).slice(0,16).replace('T',' '):'—';
  const date=sec=>stamp(sec).slice(0,10);
  const value=x=>esc(x??'—');
  // All money crossing the API boundary is an integer number of microdollars.
  function amount(n){
    if(!Number.isSafeInteger(n))return '';
    return (n/1000000).toFixed(6).replace(/0{1,4}$/,'');
  }
  const money=n=>Number.isSafeInteger(n)?'$'+amount(n):'—';
  function micros(s){
    const m=String(s??'').trim().match(/^(\d+)(?:\.(\d{0,6}))?$/);
    if(!m)return null;
    const n=Number(m[1]+(m[2]||'').padEnd(6,'0'));
    return Number.isSafeInteger(n)?n:null;
  }
  const root=document.createElement('dialog');
  root.id='team-ai';root.dataset.teamUi='';root.setAttribute('aria-labelledby','tai-heading');
  document.body.append(root);
  const find=selector=>root.querySelector(selector);
  const field=id=>find('[name="'+id+'"]');
  const input=(name,label,val='',extra='')=>`<label>${esc(label)}<input name="${name}" value="${esc(val)}" autocomplete="off" ${extra}></label>`;
  const select=(name,label,opts,picked,extra='')=>`<label>${esc(label)}<select name="${name}" ${extra}>${opts.map(([key,name])=>
    `<option value="${esc(key)}" ${key===picked?'selected':''}>${esc(name)}</option>`).join('')}</select></label>`;
  const button=(op,label,cls='',disabled=false)=>`<button type="button" data-ta="${esc(op)}" class="${cls}" ${disabled?'disabled':''}>${esc(label)}</button>`;
  const row=(a,b='')=>`<div class="tai-row"><div>${a}</div><div>${b}</div></div>`;
  const hint=s=>'<p class="tai-hint">'+esc(s)+'</p>';
  const notice=s=>'<div class="tai-note">'+esc(s)+'</div>';
  const table=(cols,rows)=>`<div class="tai-scroll"><table><thead><tr>${cols.map(x=>'<th>'+esc(x)+'</th>').join('')}</tr></thead>
    <tbody>${rows.map(r=>'<tr>'+r.map(x=>'<td>'+x+'</td>').join('')+'</tr>').join('')}</tbody></table></div>`;
  let screen=null,expired=false;
  function draw(s,body,foot='',title=titles[s.page]){
    if(screen!==s)return;
    root.dataset.page=s.page;
    root.innerHTML=`<header>${row('<h2 id="tai-heading">'+esc(title)+'</h2>',button('close','关闭','ta-link'))}</header>
      <div class="tai-body">${body}</div><div class="tai-error" role="alert"></div>
      ${foot?'<footer>'+foot+'</footer>':''}`;
    if(!root.open)root.showModal();
    find('.tai-body').scrollTop=0;
  }
  function close(){
    screen=null;root.close();root.replaceChildren();
  }
  function clear(){
    expired=true;close();window.labAI?.clear?.();
  }
  function alert(message){
    const box=find('.tai-error');
    if(box)box.textContent=message;
  }
  async function run(s,fn){
    if(!s||s!==screen||s.busy)return;
    s.busy=true;
    root.setAttribute('aria-busy','true');
    alert('');
    try{await fn()}
    catch(e){if(s===screen)alert(e.message||'操作失败，请重新核对。')}
    finally{
      s.busy=false;
      if(s===screen)root.removeAttribute('aria-busy');
    }
  }
  function open(page){
    if(expired||!(personal&&['history','usage'].includes(page)||admin&&['model','cost'].includes(page)))return;
    if(page==='history')window.labAI?.beforeHistory?.();
    const s=screen={page,checked:new Set(),filters:{},providers:{},tab:'summary'};
    draw(s,hint('正在读取…'));
    return run(s,async()=>{
      if(page==='history')return history(s);
      if(admin)s.state=await post('state');
      if(s!==screen)return;
      if(page==='model')return provider(s,s.state.active||'gpt');
      return usage(s);
    });
  }
  root.addEventListener('cancel',e=>{e.preventDefault();close()});
  window.addEventListener('pagehide',clear);
  window.addEventListener('pageshow',e=>{if(e.persisted&&expired)location.reload()});

  async function history(s,data=null){
    if(!data)data=await post('history',s.filters);
    if(s!==screen)return;
    s.rows=data.items;s.checked.clear();
    const today=date(Date.now()/1000),yesterday=date(Date.now()/1000-86400);
    const groups={'置顶':[],'今天':[],'昨天':[],'更早':[],'不可用':[]};
    for(const [i,h] of s.rows.entries()){
      const check=`<input type="checkbox" data-ta-pick="${i}" aria-label="选择第 ${i+1} 条会话">`;
      const remove=button('remove:'+i,'删除','ta-warn');
      if(!h.readable){
        groups['不可用'].push(row(check+'内容已不可用',remove));
        continue;
      }
      const day=date(h.updated);
      const group=h.pinned?'置顶':day===today?'今天':day===yesterday?'昨天':'更早';
      const tag=h.running?'生成中':h.canContinue?'可续聊':'仅回看';
      const meta=[modules[h.entry],h.count==null?null:h.count+' 条',h.rounds+' 轮',h.model,time(h.updated),tag].filter(Boolean);
      groups[group].push(`<div class="tai-history">${check}<div>${button('read:'+i,h.title||'未命名会话','ta-title')}${hint(meta.join(' · '))}</div>
        <div>${team.ai&&!h.running?button('pin:'+i,h.pinned?'取消置顶':'置顶','ta-link')+button('rename:'+i,'改名','ta-link'):''}${remove}</div></div>`);
    }
    const search=input('query','搜索',s.filters.query,'placeholder="标题、问题或模型" maxlength="160"')+
      select('entry','来源',[['','全部模块'],...Object.entries(modules)],s.filters.entry)+button('search','查询','ta-main');
    const list=Object.entries(groups).filter(([,rows])=>rows.length).map(([name,rows])=>
      '<h3>'+name+'</h3>'+rows.join('')).join('');
    draw(s,'<div class="tai-filters">'+search+'</div>'+hint('仅本人可见 · 共 '+data.total+' 条 · 回看不计费')+
      (list||'<p class="tai-none">未找到会话</p>'),row(button('delete-all','清空全部历史','ta-warn'),
      button('batch','删除所选','',true)));
  }
  async function verifyHistory(){
    const s=screen;
    if(s?.page!=='history'||!s.rows||document.hidden||s.busy)return;
    const rows=s.rows;
    try{
      const data=await team.post('/api/ai/history',s.filters,{passive:true});
      if(s!==screen||s.busy||s.rows!==rows)return;
      const visible=new Set(data.items.filter(h=>h.readable).map(h=>h.session));
      const lost=rows.filter(h=>h.readable&&!visible.has(h.session)).map(h=>h.session);
      if(lost.length){
        window.labAI.deleted(lost);
        await history(s,data);
      }
    }catch(e){if(s===screen)close()}
  }
  window.addEventListener('focus',verifyHistory);
  document.addEventListener('visibilitychange',verifyHistory);
  setInterval(verifyHistory,30000);
  async function editHistory(s,h,patch){
    const result=await post('edit',{session:h.session,version:h.version,...patch});
    if(s!==screen)return;
    window.labAI.edited(h,result,patch);
    return history(s);
  }
  async function removeHistory(s,ids,changed=false){
    const d=await post('delete-preview',ids===null?{all:true}:{sessions:ids});
    if(!d.count)return alert('没有可删除的历史。');
    s.deletion={ids,ticket:d.ticket};
    const scope=ids===null?'本人全部历史（包括当前搜索范围外）':'当前选中的历史';
    const list=ids===null?'':s.rows.filter(h=>ids.includes(h.session)).map(h=>h.readable?h.title:'内容已不可用').join('、');
    draw(s,(changed?notice('会话内容或生成状态已变化。上次确认未执行，请核对后再次确认。'):'')+
      '<p>'+esc(scope)+' · <b>'+value(d.count)+' 个会话</b></p>'+hint(list)+
      table(['已保存轮次','置顶会话','正在生成'],[[d.rounds,d.pinned,d.running].map(value)])+
      notice('删除后各设备都无法再查看或继续，正在生成的回答将被停止。此操作无法撤销，已发生的费用和原始性能记录保持不变。'),
      button('back','取消')+button('confirm-delete','确认删除','ta-danger'),'删除历史会话');
  }
  async function historyAction(s,op,i){
    const h=s.rows?.[i];
    switch(op){
      case 'search':
        s.filters={query:field('query').value.trim(),entry:field('entry').value};
        return history(s);
      case 'read':{
        if(!h?.readable)return;
        const [detail,cfg]=await Promise.all([post('read',{session:h.session}),post('preferences')]);
        if(s!==screen)return;
        if(!detail.readable||!detail.scope)return history(s);
        close();window.labAI.restore(detail,cfg);return;
      }
      case 'pin':return editHistory(s,h,{pinned:!h.pinned});
      case 'rename':
        draw(s,input('title','会话名称',h.title,'maxlength="80"')+hint('改名不延长会话有效期。'),
          button('back','取消')+button('save-title:'+i,'保存','ta-main'),'重命名会话');
        field('title').select();return;
      case 'save-title':{
        const title=field('title').value.trim();
        if(!title)return alert('请输入会话名称。');
        return editHistory(s,h,{title});
      }
      case 'remove':return removeHistory(s,[h.session]);
      case 'batch':if(s.checked.size)return removeHistory(s,[...s.checked]);return;
      case 'delete-all':return removeHistory(s,null);
      case 'confirm-delete':{
        const {ticket,ids}=s.deletion;
        try{
          const result=await post('delete-history',{ticket});
          if(s!==screen)return;
          window.labAI.deleted(ids);
          toast('已删除 '+result.deleted+' 个会话');
        }catch(e){
          if(e.status===409&&s===screen)return removeHistory(s,ids,true);
          throw e;
        }
        return history(s);
      }
      case 'back':return history(s);
    }
  }

  const status={counted:'已计',reserved:'预占',pending:'待核',released:'已释放'};
  const kinds={test:'连接测试',shared:'共享临时分析',personal:'个人分析',admin:'管理员分析'};
  const subject=a=>a.kind==='test'?'连接测试 · '+a.login:a.kind==='shared'?'共享临时分析':a.login||a.subject;
  const usdInput=(name,label,n,extra='')=>input(name,label,amount(n),'type="number" step="0.000001" min="0" '+extra);
  const memberOptions=s=>(s.state?.users||[]).map(u=>[u.id,(u.name||u.login)+' · '+u.login]);
  const poolOptions=s=>[['shared','共享临时分析'],['test','连接测试'],...memberOptions(s)];
  const tabs=s=>admin?'<div class="tai-tabs">'+[['summary','用量明细'],['limits','额度设置'],['rates','计价依据']].map(([id,t])=>
    button('usage-tab:'+id,t,s.tab===id?'ta-active':'')).join('')+'</div>':'';
  const cards=pairs=>'<div class="tai-cards">'+pairs.map(([k,v])=>'<div><small>'+esc(k)+'</small><strong>'+value(v)+'</strong></div>').join('')+'</div>';
  async function usage(s){
    const now=date(Date.now()/1000);
    if(!s.filters.from)s.filters={from:now.slice(0,8)+'01',to:now};
    s.data=await post('usage',s.filters);
    if(s!==screen)return;
    const {items,totals:t,balance:b}=s.data;
    const filters=`<div class="tai-filters">${input('from','起始日期',s.filters.from,'type="date"')}
      ${input('to','截止日期',s.filters.to,'type="date"')}
      ${admin?select('subject','计费主体',[['','全部'],...poolOptions(s)],s.filters.subject):''}
      ${input('model','模型',s.filters.model,'placeholder="全部型号" maxlength="120"')}
      ${button('filter','查询','ta-main')}${button('today','今日')}${button('month','本月')}</div>`;
    const balances=cards([['今日可用 / 日额度',money(b.dayMicros)+' / '+money(b.dayLimitMicros)],
      ['本月可用 / 月额度',money(b.monthMicros)+' / '+money(b.monthLimitMicros)]]);
    const totals=cards([['区间已计',money(t.countedMicros)],['预占',money(t.reservedMicros)],['待核',money(t.pendingMicros)],
      ['提问 / 请求',value(t.questions)+' / '+value(t.requests)]]);
    const usageRows=items.map((r,i)=>[value(time(r.created)),...(admin?[value(subject(r))]:[]),
      value(r.model),value(status[r.state]||r.state),value(r.inputTokens),value(r.outputTokens),
      money(r.countedMicros),money(r.reservedMicros),money(r.pendingMicros),button('attempt:'+i,'明细','ta-link')]);
    const body=tabs(s)+balances+(b.priorMicros?hint('含旧账号占用 '+money(b.priorMicros)+'。仅展示当前账号的明细。'):'')+
      hint('当前可用额按北京时间计算，金额单位为 USD。实际准入还受团队日、月余额和单轮上限约束。')+
      filters+totals+hint('输入 '+value(t.inputTokens)+' Token，含缓存读取 '+value(t.cachedTokens)+'。输出 '+value(t.outputTokens)+
        ' Token，含推理 '+value(t.reasoningTokens)+'。未确认费用保留待核。')+
      (items.length?table(['时间',...(admin?['计费主体']:[]),'型号','状态','输入','输出','已计','预占','待核','操作'],usageRows):
        '<p class="tai-none">所选期间暂无费用记录</p>');
    draw(s,body,button('refresh','刷新'));
  }
  function rateDescription(p){
    if(!p)return hint('该记录暂未提供价格依据。');
    const rates=[['普通输入',p.inputRate],['缓存读取',p.cachedRate],['缓存写入',p.cacheWriteRate],
      ['输出',p.outputRate],['推理',p.reasoningRate]];
    return '<h3>计价依据</h3>'+hint([p.source,p.version?'版本 '+p.version:null,p.validUntil?'有效至 '+time(p.validUntil):null].filter(Boolean).join(' · '))+
      hint('原币 '+value(p.currency)+'，每单位换算 '+value(p.fx)+' USD。固定费用 '+money(p.fixedMicros??0)+'，其余为每百万 Token 的原币费率。')+
      table(rates.map(x=>x[0]),[rates.map(x=>value(x[1]))])+
      hint('已核最大输入 '+value(p.inputLimit)+' Token，含推理最大输出 '+value(p.outputLimit)+' Token。')+
      (p.tiers?.length?table(['上下文上限','输入','缓存读取','缓存写入','输出','推理'],
        p.tiers.map(t=>[t.through,t.inputRate,t.cachedRate,t.cacheWriteRate,t.outputRate,t.reasoningRate].map(value))):'');
  }
  function attempt(s,i){
    const a=s.data.items[i];
    const canFix=admin&&['pending','counted'].includes(a.state)&&a.billedMicros==null;
    const detail=[
      ['请求编号',a.attempt],['厂商请求号',a.requestId],['北京时间',time(a.created)],
      ['计费主体',subject(a)],['用途',kinds[a.kind]],['模型',(providers[a.provider]||'')+' · '+a.model],
      ['状态',status[a.state]||a.state],['估算',money(a.estimatedMicros)],['厂商账单',money(a.billedMicros)],
      ['已计',money(a.countedMicros)],['预占',money(a.reservedMicros)],['待核',money(a.pendingMicros)]
    ];
    const body=cards(detail)+table(['输入 Token','其中缓存读取','输出 Token','其中推理'],
      [[a.inputTokens,a.cachedTokens,a.outputTokens,a.reasoningTokens].map(value)])+(admin?rateDescription(a.price):'');
    const fix=canFix?'<h3>按回执核销</h3><div class="tai-fields">'+
      input('request','厂商请求号',a.requestId,'maxlength="128"')+usdInput('billed','核实的实收金额（USD）',null)+
      input('evidence','核验依据',null,'placeholder="账单或凭证编号，至少 8 个字符" maxlength="240"')+'</div>'+
      hint('请核实币种和金额。仅填写凭证编号，不要粘贴回执正文、密钥或个人信息。'):'';
    draw(s,body+fix,button('back','返回明细')+(canFix?button('reconcile:'+i,'核对金额','ta-main'):''),'单次请求明细');
  }
  function showLimits(s,scope='team'){
    const options=[['team','团队总额'],['default','默认个人额度'],...poolOptions(s)];
    const found=k=>s.state.limits.find(l=>l.scope===k);
    const limit=found(scope),defaults=found('default');
    const person=memberOptions(s).some(([id])=>scope===id);
    const inherited=person&&limit?.dayMicros==null&&limit?.monthMicros==null;
    const controls='<div class="tai-fields">'+select('pool','调整对象',options,scope)+
      usdInput('day','日额度（USD）',limit?.dayMicros)+usdInput('month','月额度（USD）',limit?.monthMicros)+'</div>';
    const rows=options.map(([id,label])=>{
      const l=found(id),member=!['team','default','shared','test'].includes(id);
      const display=k=>l?.[k]!=null?money(l[k]):member?'继承 '+money(defaults?.[k]):'未配置';
      return [esc(label),display('dayMicros'),display('monthMicros')];
    });
    draw(s,tabs(s)+'<h3>调整额度</h3>'+controls+hint((person?'个人额度留空时继承默认额度。':'')+
      '0 表示暂停。调低或恢复继承不会清除已计、预占和待核费用。团队、个人、共享与测试额度分别检查。')+
      '<h3>当前设置</h3>'+table(['计费主体','日额度（USD）','月额度（USD）'],rows),
      (person?button('inherit','恢复继承','',inherited):'')+button('set-limit','保存额度','ta-main'));
  }
  function pricing(s){
    const cards=Object.entries(s.state.bindings).map(([p,b])=>'<section><b>'+esc(providers[p]+' · '+b.model)+'</b>'+rateDescription(b.price)+'</section>');
    draw(s,tabs(s)+hint('价格与厂商、密钥和型号一同验证并发布。修改费率请到「统一模型」重新测试。历史请求沿用当时的价格。')+
      (cards.join('')||'<p class="tai-none">尚无已发布的价格</p>'),button('to-model','打开统一模型','ta-main'));
  }
  async function usageAction(s,op,i){
    switch(op){
      case 'today':case 'month':{
        const to=date(Date.now()/1000);
        s.filters={...s.filters,from:op==='month'?to.slice(0,8)+'01':to,to};
        return usage(s);
      }
      case 'filter':{
        const from=field('from').value,to=field('to').value,model=field('model').value.trim();
        if(!from||!to||from>to)return alert('请核对起止日期。');
        s.filters={from,to};
        if(model)s.filters.model=model;
        if(admin&&field('subject').value)s.filters.subject=field('subject').value;
        return usage(s);
      }
      case 'back':case 'refresh':return usage(s);
      case 'attempt':return attempt(s,i);
    }
    if(!admin)return;
    switch(op){
      case 'usage-tab':
        s.tab=i;
        if(i==='limits')return showLimits(s);
        if(i==='rates')return pricing(s);
        return usage(s);
      case 'to-model':return open('model');
      case 'set-limit':case 'inherit':{
        const scope=field('pool').value;
        const dayMicros=micros(field('day').value),monthMicros=micros(field('month').value);
        const person=memberOptions(s).some(([id])=>scope===id);
        if(op==='set-limit'&&[[dayMicros,'day'],[monthMicros,'month']].some(([amount,id])=>
          amount==null&&(!person||field(id).value!==''||field(id).validity.badInput)))return alert('请输入日、月额度，最多 6 位小数。');
        await post('limits',op==='inherit'?{scope,dayMicros:null,monthMicros:null}:{scope,dayMicros,monthMicros});
        if(s!==screen)return;
        s.state=await post('state');
        showLimits(s,scope);toast('额度已更新');return;
      }
      case 'reconcile':{
        const a=s.data.items[i],billedMicros=micros(field('billed').value);
        const requestId=field('request').value.trim(),evidence=field('evidence').value.trim();
        if(billedMicros==null||!requestId||evidence.length<8)return alert('请核对请求号、实收金额和核验依据。');
        s.adjustment={attempt:a.attempt,billedMicros,requestId,evidence};
        draw(s,table(['请求编号','计费主体','待核','实收（USD）'],[[value(a.attempt),value(subject(a)),money(a.pendingMicros),money(billedMicros)]])+
          hint('厂商请求号 '+requestId+' · '+evidence),button('attempt:'+i,'返回')+button('settle','确认核销','ta-main'),'确认核销');
        return;
      }
      case 'settle':
        const result=await post('reconcile',s.adjustment);
        if(s===screen){toast(result.overrun?'实收超过预占，已暂停相关通道。':'已完成核销');return usage(s)}
    }
  }

  // Candidate credentials stay on the server. A second, explicit step publishes
  // the exact tested payload. Editing any binding drops its one-use proof.
  const rateKeys=[['inputRate','输入'],['outputRate','输出'],['cachedRate','缓存读取'],['cacheWriteRate','缓存写入'],['reasoningRate','推理']];
  const candidate=s=>s.providers[s.provider];
  function selectModel(d,id){
    const opt=d.models.find(m=>m.id===id);
    if(!opt)return;
    d.model=id;
    const choice=d.memo.get(id);
    d.effort=choice?.effort||opt.default;
    d.tools=opt.modes[0]!=='auto'&&(choice?.tools??true);
    d.price=choice?.price||(id===d.recommended?.model?{...d.recommended.price}:{});
    d.proof=null;
  }
  async function provider(s,p){
    const saved=s.state.bindings[p];
    s.provider=p;
    if(!s.providers[p]){
      const d=s.providers[p]={provider:p,model:saved?.model||'',effort:saved?.effort||'',tools:saved?.tools??true,
        models:[],replace:!saved,memo:new Map(),price:structuredClone(saved?.price||{}),ready:false};
      if(saved){
        for(const [model,effort] of Object.entries(saved.memo||{}))d.memo.set(model,{effort});
        remember(d);
      }
    }
    if(candidate(s).replace)return drawProvider(s);
    return catalog(s);
  }
  function remember(d){
    if(d.model)d.memo.set(d.model,{effort:d.effort,tools:d.tools,price:d.price});
  }
  async function catalog(s,key){
    const d=candidate(s);
    d.proof=null;d.message='';d.ready=false;
    const data={provider:s.provider,version:s.state.version};
    if(key)data.key=key;
    else if(d.draft)data.draft=d.draft;
    drawProvider(s,'正在读取厂商目录…');
    try{
      const res=await post('catalog',data);
      if(s!==screen)return;
      if(res.version!==s.state.version)throw Error('团队配置已更新，请关闭后重新打开。');
      d.models=res.models;d.draft=res.draft;d.ready=true;
      d.recommended=res.recommended;
      if(!d.model&&d.recommended)selectModel(d,d.recommended.model);d.replace=false;
      if(key)d.newKey=true;
      if(d.models.find(m=>m.id===d.model)?.modes[0]==='auto')d.tools=false;
      d.message=d.models.length?'可选择 '+d.models.length+' 个型号。':'该凭据未返回可用型号。';
      if(d.model&&!d.models.some(m=>m.id===d.model))d.message='原型号已不可用，请明确选择其他型号并重新测试。';
    }catch(e){
      d.message='目录读取失败，保留原选择。'+e.message;
      if(s===screen)try{s.state=await post('state')}catch{}
    }
    if(s===screen)drawProvider(s);
  }
  function priceControls(d){
    const p=d.price;
    const rateInput=(name,label,val)=>input(name,label,val,'inputmode="decimal" placeholder="原币 / 百万 Token"');
    const tierRows=(p.tiers||[]).map((tier,i)=>'<div class="tai-fields tai-tier">'+
      input('through'+i,'上下文上限',tier.through,'type="number" min="1" step="1"')+
      rateKeys.map(([k,label])=>rateInput(k+i,label,tier[k])).join('')+button('drop-tier:'+i,'移除此档','ta-warn')+'</div>').join('');
    return `<details class="tai-price" ${!p.verified||d.expand?'open':''}><summary>价格与计费上界 · ${p.verified?'已录入':'待核实'}</summary>
      <div class="tai-fields">
        ${input('source','定价来源与版本',p.source,'maxlength="240" placeholder="文档版本或定价单编号"')}
        ${input('until','有效至（北京时间）',p.validUntil?stamp(p.validUntil).slice(0,16):'','type="datetime-local"')}
        ${select('currency','原币',[['USD','USD'],['CNY','CNY']],p.currency||'USD')}
        ${input('fx','1 原币兑 USD',p.fx??'1','inputmode="decimal"')}
        ${input('inputLimit','整窗输入上限（Token）',p.inputLimit,'type="number" min="1" step="1"')}
        ${input('outputLimit','含推理输出上限（Token）',p.outputLimit,'type="number" min="1" step="1"')}
        ${rateKeys.map(([k,label])=>rateInput(k,label+'费率',p[k])).join('')}
        ${usdInput('fixed','每次固定费用（USD）',p.fixedMicros??0)}
      </div>
      ${hint('按每百万 Token 填报原币价格。缓存和推理没有独立定价时可留空。有分段价格时逐档登记，并核实覆盖全部上下文。')}
      ${tierRows}${button('tier','增加分段价格','ta-link')}
      <label class="tai-check"><input name="verified" type="checkbox" ${p.verified?'checked':''}> 已核实整窗输入、含推理最大输出、最高适用费率、固定费用及全部附加项。</label>
    </details>`;
  }
  function readPrice(){
    const val=k=>field(k).value.trim();
    const rates=suffix=>Object.fromEntries(rateKeys.filter(([k])=>val(k+suffix)).map(([k])=>[k,val(k+suffix)]));
    const p={source:val('source'),currency:val('currency'),fx:val('fx'),
      validUntil:val('until')?Date.parse(val('until')+':00+08:00')/1000:null,
      inputLimit:Number(val('inputLimit'))||null,outputLimit:Number(val('outputLimit'))||null,
      fixedMicros:micros(val('fixed')),verified:field('verified').checked,...rates('')};
    const tiers=Array.from(root.querySelectorAll('.tai-tier'),(_,i)=>({through:Number(val('through'+i)),...rates(String(i))}));
    if(tiers.length)p.tiers=tiers;
    return p;
  }
  function collect(s){
    const d=candidate(s);
    if(!field('verified'))return;
    const editor=find('.tai-price');
    // Rechecking an unchanged binding must not round expiry timestamps or
    // synthesize optional fees, either of which would create a new generation.
    if(editor.dataset.changed){
      const next=readPrice(),prior=d.price;
      if(prior.validUntil&&stamp(prior.validUntil).slice(0,16)===field('until').value)next.validUntil=prior.validUntil;
      if(prior.inputByteBound!=null){
        next.inputByteBound=prior.inputByteBound;next.overheadTokens=prior.overheadTokens;
      }
      d.price=next;
    }
    d.expand=editor.open;
    if(field('tools'))d.tools=field('tools').checked;
    remember(d);
  }
  const comparable=obj=>JSON.stringify(obj,(_key,value)=>
    value&&typeof value==='object'&&!Array.isArray(value)?
      Object.fromEntries(Object.entries(value).sort(([a],[b])=>a<b?-1:a>b?1:0)):value);
  const validPrice=p=>p?.verified&&p.validUntil*1000>Date.now();
  function publishState(s){
    const d=candidate(s), saved=s.state.bindings[d.provider];
    const tested=!!d.proof&&d.proof.expires*1000>Date.now();
    const active=s.state.active===d.provider&&saved&&!saved.blocked&&validPrice(saved.price)&&
      !d.newKey&&!d.replace&&saved.model===d.model&&saved.effort===d.effort&&saved.tools===d.tools&&
      comparable(saved.price)===comparable(d.price);
    return {tested,active};
  }
  function refreshPublishState(s){
    const d=candidate(s), publish=find('[data-ta="publish"]');
    if(!publish)return;
    const {tested,active}=publishState(s);
    publish.disabled=!tested;
    publish.textContent=tested?'发布团队配置':active?'当前配置已生效':'请先测试连接';
    publish.classList.toggle('ta-main',tested);
    publish.classList.toggle('ta-current',!tested&&!!active);
    const msg=find('.tai-proof');
    if(msg){
      msg.hidden=!d.proof&&!active;
      msg.textContent=tested?'测试通过 · 发布凭据有效至 '+time(d.proof.expires):
        active?'当前配置正在使用，修改后需重新测试。':'测试凭据已过期，请重新测试。';
    }
  }
  function invalidate(s){
    const d=candidate(s);d.proof=null;
    collect(s);
    refreshPublishState(s);
  }
  function drawProvider(s,loading=''){
    const d=candidate(s),{active,bindings,generation,retentionDays}=s.state;
    const saved=bindings[d.provider],live=bindings[active];
    const item=d.models.find(m=>m.id===d.model);
    const ok=d.ready&&item?.modes.includes(d.effort);
    const enabled=live&&!live.blocked&&validPrice(live.price);
    const summary='<div class="tai-live"><small>'+(enabled?'当前生效配置':live?'当前绑定 · 价格待复核':'当前团队配置')+
      (generation?' · 第 '+value(generation)+' 版':'')+'</small>'+
      row('<b>'+esc(live?modelLabel(live):generation?'已暂停':'尚未发布')+'</b>',active?button('pause','停用团队 AI','ta-warn'):'')+
      (saved?.blocked?notice(saved.reason||'此型号已暂停，需要重新验证。'):'')+
      hint('用于基线查询、基线对比和性能分析。共享临时分析请在「账号管理」单独授权。')+'</div>';
    let body=summary+'<div class="tai-tabs">'+Object.entries(providers).map(([p,name])=>
      button('provider:'+p,name+(active===p?' · 现用':bindings[p]?' · 已保存':''),s.provider===p?'ta-active':'')).join('')+'</div>';
    let foot='';
    if(d.replace){
      body+='<div class="tai-filters">'+input('secret',providers[d.provider]+' 团队专用 API Key','',
        'type="password" spellcheck="false" placeholder="只用于团队服务"')+button('bind','获取模型','ta-main')+
        (saved||d.draft?button('undo','取消更换'):'')+'</div>'+hint('密钥只交给 LAB 服务端。读取目录不会发送业务数据，测试与发布另行确认。');
    }else{
      const models=d.models.map(m=>[m.id,m.id]);
      if(!item)models.unshift([d.model,d.model?d.model+' · 原选择':'请选择型号']);
      const choices=item?.modes||(d.effort?[d.effort]:[]);
      body+=row('<b>团队凭据</b>　'+(d.newKey?'新凭据待验证':'已绑定'),
        button('replace','更换 Key','ta-link')+(saved?button('remove-key','删除 Key','ta-warn'):''))+
        '<div class="tai-filters">'+select('model','型号',models,d.model)+button('catalog','刷新目录')+
        (choices.length?select('effort','推理强度 / 思考模式',choices.map(m=>[m,levels[m]||m]),d.effort,choices.length===1?'disabled':''):'')+'</div>';
      if(item){
        body+=item.modes[0]==='auto'?hint('此型号使用厂商默认参数，仅支持直读。'):
          '<label class="tai-check"><input name="tools" type="checkbox" '+(d.tools?'checked':'')+'> 允许模型按需使用所选数据的只读计算和绘图工具</label>';
        if(item.id==='gpt-6.3-astra'){
          if(d.recommended)body+=button('recommended','填入推荐价格','ta-link');
          body+=hint('每次推理前向 OpenAI 核对完整输入长度，含工具回交。连接测试每次最多 12000 个输入 Token。推荐价格适用标准短上下文、默认缓存和无附加费账户，请核实后勾选。');
        }
        body+=priceControls(d);
      }
      if(saved?.verified)body+=hint('上次验证　'+time(saved.verified));
      body+='<p class="tai-proof" hidden></p>';
      foot=button('quote','测试连接','',!ok)+button('publish','请先测试连接','',true);
    }
    body+=hint(loading||d.message||'')+
      '<details><summary>个人历史保留策略 · '+value(retentionDays)+' 天</summary><div class="tai-filters">'+
      select('days','新会话保留天数',[30,90,180].map(n=>[String(n),n+' 天']),String(retentionDays))+button('retain','保存策略')+
      '</div>'+hint('只影响之后新建的会话。旧会话沿用原策略，成功的连续回答会重新计算到期时间。')+'</details>';
    draw(s,body,foot);
    refreshPublishState(s);
  }
  function testPayload(s){
    const {provider,model,effort,tools,draft,price}=candidate(s);
    if(!price.verified||price.source?.length<3||!price.validUntil||!price.inputLimit||!price.outputLimit||
      !price.inputRate||!price.outputRate||price.fixedMicros===null){
      find('.tai-price').open=true;
      throw Error('请补齐定价来源、有效期、计费上界与价格，并核实所有计费项。');
    }
    return {provider,model,effort,tools,draft,price,version:s.state.version};
  }
  function modelConfirm(s,op,title,body,label){
    draw(s,body,button('cancel','返回')+button(op,label,op==='test'||op==='activate'?'ta-main':'ta-danger'),title);
  }
  async function updateState(s,op,data){
    await post(op,data);
    if(s!==screen)return;
    s.state=await post('state');
    if(s!==screen)return;
    s.providers={};
    toast(({publish:'团队配置已发布',pause:'已停用团队 AI',remove:'已删除团队凭据',retention:'保留策略已更新'})[op]);
    return provider(s,s.state.active||s.provider);
  }
  async function modelAction(s,op,i){
    const d=candidate(s),p=s.provider,version=s.state.version;
    collect(s);
    switch(op){
      case 'provider':return provider(s,i);
      case 'catalog':return catalog(s);
      case 'cancel':return drawProvider(s);
      case 'bind':{
        const k=field('secret').value.trim();
        field('secret').value='';
        if(!k)return alert('请输入团队专用 API Key。');
        return catalog(s,k);
      }
      case 'replace':d.proof=null;d.replace=true;return drawProvider(s);
      case 'undo':d.replace=false;return catalog(s);
      case 'recommended':{
        if(d.model!==d.recommended?.model)return;
        d.price={...d.recommended.price};d.proof=null;d.expand=true;
        remember(d);drawProvider(s);return;
      }
      case 'tier':case 'drop-tier':{
        d.proof=null;d.price.tiers??=[];
        if(op==='tier')d.price.tiers.push({});else d.price.tiers.splice(+i,1);
        d.price.verified=false;d.expand=true;drawProvider(s);
        find('[data-ta="tier"]').scrollIntoView({block:'nearest'});return;
      }
      case 'quote':{
        d.proof=null;d.request=testPayload(s);
        const q=await post('quote',d.request);
        if(s!==screen)return;
        if(JSON.stringify(d.request)!==JSON.stringify(testPayload(s)))return alert('配置已变化，请重新核价。');
        const body='<b>'+esc(modelLabel(d))+'</b>'+hint('仅发送无业务数据的连接探针。测试可能收费，计入团队及测试专用额度。')+
          cards([['下次请求上限',money(q.nextMicros)],['最多请求数',q.maxRequests],['本轮上限',money(q.turnMicros)]])+
          hint(d.tools?'测试包含只读工具调用和回交。两次模型请求分别计费。':'仅验证直读，每次测试一笔请求。');
        return modelConfirm(s,'test','连接测试费用',body,'确认测试');
      }
      case 'test':{
        draw(s,hint('正在验证团队配置，已受理的请求可能计费。'));
        try{
          d.proof=await post('test',d.request);
          const proof=d.proof;
          d.message='测试请求 '+proof.receipts.length+' 次。可在「用量与费用」核对。';
          setTimeout(()=>{
            if(s===screen&&candidate(s)===d&&d.proof===proof){
              refreshPublishState(s);
              const activate=find('[data-ta="activate"]');
              if(activate){activate.disabled=true;alert('测试凭据已过期，请重新测试。')}
            }
          },Math.max(0,proof.expires*1000-Date.now()+20));
        }catch(e){d.message='测试未通过，未发布。'+e.message}
        if(s===screen)drawProvider(s);return;
      }
      case 'publish':{
        if(!publishState(s).tested||comparable(d.request)!==comparable(testPayload(s)))return alert('配置已变化或测试凭据过期，请重新测试。');
        return modelConfirm(s,'activate','确认发布团队配置',
          '<p>现用　'+esc(modelLabel(s.state.bindings[s.state.active]))+'</p><p>发布　'+esc(modelLabel(d))+'</p>'+
          notice('更换配置后，旧会话仅可回看，旧任务停止后续请求。已受理的费用仍将结算。相同配置复检不切换版本。'),'确认发布');
      }
      case 'activate':
        if(!publishState(s).tested)return alert('测试凭据已过期，请重新测试。');
        return updateState(s,'publish',{...d.request,proof:d.proof.proof,confirm:true});
      case 'pause':return modelConfirm(s,'suspend','停用团队 AI',notice('将停止新请求和后续回交，保留已有费用与有权回看的历史。恢复前需要重新测试并发布。'),'确认停用');
      case 'suspend':return updateState(s,'pause',{version});
      case 'remove-key':return modelConfirm(s,'remove','删除 '+providers[p]+' 凭据',
        notice('删除此服务保存的团队 Key。若它正在使用，团队分析将停用。此操作无法撤销。'),'确认删除');
      case 'remove':return updateState(s,'remove',{provider:p,version,confirm:true});
      case 'retain':return updateState(s,'retention',{days:Number(field('days').value)});
    }
  }

  root.addEventListener('click',e=>{
    const el=e.target.closest('[data-ta]');
    if(!el||el.disabled)return;
    const [op,i]=el.dataset.ta.split(':');
    if(op==='close')return close();
    const s=screen;
    run(s,()=>s.page==='history'?historyAction(s,op,i):
      s.page==='model'?modelAction(s,op,i):usageAction(s,op,i));
  });
  root.addEventListener('change',e=>{
    const s=screen,el=e.target;
    if(!s||s.busy)return;
    if(el.hasAttribute('data-ta-pick')){
      const id=s.rows[+el.dataset.taPick].session;
      if(el.checked)s.checked.add(id);else s.checked.delete(id);
      const batch=find('[data-ta="batch"]');
      batch.disabled=!s.checked.size;
      batch.textContent='删除所选'+(s.checked.size?'（'+s.checked.size+'）':'');
    }else if(s.page==='cost'&&el.name==='pool')showLimits(s,el.value);
    else if(s.page==='model'){
      const d=candidate(s);
      if(el.name==='model'){
        collect(s);selectModel(d,el.value);drawProvider(s);
      }else if(el.name==='effort'){
        d.effort=el.value;collect(s);invalidate(s);
      }
    }
  });
  root.addEventListener('input',e=>{
    if(screen?.page!=='model'||!field('verified')||e.target.name==='days')return;
    if(e.target.closest('.tai-price')){
      find('.tai-price').dataset.changed='true';
      if(e.target.name!=='verified')field('verified').checked=false;
      if(e.target.name==='currency')field('fx').value=e.target.value==='USD'?'1':'';
      find('.tai-price summary').textContent='价格与计费上界 · '+(field('verified').checked?'已录入':'待核实');
    }
    invalidate(screen);
  });
  root.addEventListener('keydown',e=>{
    if(e.key!=='Enter'||e.isComposing)return;
    const op={query:'search',title:'save-title',secret:'bind'}[e.target.name];
    if(op){e.preventDefault();find('[data-ta^="'+op+'"]')?.click()}
  });
  return {open,clear,money,amount,micros,time,modelLabel};
})();
