// Server-rendered identity is a presentation hint. Each command is authorized again.
window.LAB_TEAM = (() => {
  'use strict';
  const raw=document.body.dataset.team;
  if(!raw)return null;
  const who=JSON.parse(raw);
  const isPersonal=who.member||who.admin;
  const roles={engineer:'测试工程师',analyst:'分析用户',visitor:'游客',admin:'管理员',shared:'共享只读'};
  const states={pending:'待激活',active:'已启用',disabled:'已停用',reset:'待重置',retired:'已封存'};
  const labels={users:'账号管理',roles:'角色与权限',model:'统一模型',cost:'用量与费用',
                history:'历史会话',usage:'我的用量',log:'我的操作',profile:'我的账号'};
  const e=x=>String(x??'').replace(/[&"'<>]/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;',"'":'&#39;','"':'&quot;'}[c]));
  const get=id=>document.getElementById('tm-'+id);
  let invalid=false, lastCheck=Date.now(), timer, channel;
  const expire=()=>{
    if(invalid)return;
    invalid=true;
    window.labTeamAI?.clear?.();
    clearInterval(timer);
    document.body.replaceChildren();
    location.replace(who.admin?'/super-admin/login':who.member?'/member/login':'/index.html');
  };
  async function post(path,data={},opts={}){
    if(invalid)throw Error('会话已结束。');
    const headers={'Content-Type':'application/json','X-LAB-CSRF':who.csrf};
    if(opts.passive)headers['X-LAB-Passive']='1';
    const res=await fetch(who.api+path,{method:'POST',body:JSON.stringify(data),headers,
                                         credentials:'same-origin',cache:'no-store',redirect:'error'});
    const out=await res.json();
    if(res.status===401&&out.code==='SESSION_REQUIRED'||out.code==='STALE_PAGE')expire();
    if(!res.ok)throw Object.assign(Error(out.error||'服务暂不可用。'),{status:res.status,detail:out,code:out.code});
    if(invalid)throw Error('会话已结束。');
    lastCheck=Date.now();
    return out;
  }
  async function verify(){
    if(invalid||document.hidden)return;
    try{
      const me=await post('/api/account/check',{}, {passive:true});
      if(me.epoch!==who.epoch)return expire();
      if(!document.hidden)document.documentElement.classList.remove('tm-shield');
    }catch(err){
      if([401,403].includes(err.status)||Date.now()-lastCheck>=30000)expire();
    }
  }
  function announce(){channel?.postMessage('changed')}
  const button=(op,title,css='',uid='')=>`<button type="button" class="tm-btn ${css}" data-team-action="${op}" data-id="${e(uid)}">${title}</button>`;
  const field=(id,text,at='')=>`<label class="tm-field">${text}<input name="${id}" id="tm-${id}" ${at} required></label>`;
  const mark=(id,title,on=false,at='')=>`<label class="tm-mark"><input type="checkbox" id="tm-${id}" name="${id}" ${on?'checked':''} ${at}>${title}</label>`;
  const badge=name=>`<span class="tm-badge">${e(name)}</span>`;
  const table=(names,rows)=>`<div class="tm-scroll"><table><thead><tr>${names.split('|').map(x=>'<th>'+x+'</th>').join('')}</tr></thead><tbody>${rows.map(row=>'<tr>'+row.map(x=>'<td>'+x+'</td>').join('')+'</tr>').join('')}</tbody></table></div>`;
  const nav=op=>`<button class="nav tm-nav" data-team-action="${op}"><span class="navico">${({users:'◎',roles:'◇',model:'◉',cost:'◫',history:'◴',usage:'◫',log:'☷'})[op]}</span>${labels[op]}</button>`;
  const body=document.body;
  const modal=document.createElement('dialog');
  modal.className='tm-dialog';modal.dataset.teamUi='';body.append(modal);
  let generation=0,submitAction,users=[],find='',config;
  const close=()=>{generation++;submitAction=null;modal.close();modal.replaceChildren()};
  const alertMessage=txt=>{if(get('error')){get('error').textContent=txt;get('error').scrollIntoView({block:'nearest'})}};
  const api=(action,data)=>post('/api/team/users/'+action,data);
  function show(title,html,submit='',fn=null,wide=false,back='close'){
    const stamp=++generation;submitAction=fn;
    modal.classList.toggle('tm-wide',wide);
    modal.innerHTML=`<form id="tm-form"><header><h2>${e(title)}</h2>${button('close','×','tm-close')}</header>
      <section>${html}<div role="alert" id="tm-error"></div></section>
      <footer>${button(back,back==='users'?'返回账号列表':submit?'取消':'关闭')}${submit?`<button type="submit" class="tm-btn tm-primary">${submit}</button>`:''}</footer></form>`;
    if(!modal.open)modal.showModal();
    const form=get('form');
    form.onsubmit=async evt=>{
      evt.preventDefault();
      if(!submitAction||form.dataset.busy)return;
      const btn=form.querySelector('[type=submit]');btn.disabled=true;form.dataset.busy='1';
      try{await submitAction(Object.fromEntries(new FormData(form)),stamp)}
      catch(err){if(generation===stamp)alertMessage(err.code==='STEP_UP_REQUIRED'?'请通过右上角「身份复核」完成验证，返回后重新提交。':err.message)}
      finally{btn.disabled=false;delete form.dataset.busy}
    };
    modal.querySelector('section').scrollTop=0;
  }
  modal.addEventListener('cancel',evt=>{evt.preventDefault();close()});
  function profile(){
    show('我的账号',`<h3>${e(who.name)}　${badge(roles[who.role])}</h3><p>登录名　${e(who.login)}</p>
     <p class="tm-note">${who.role==='visitor'?'只能浏览共享业务数据和本人的操作记录。':who.ai?'已获 AI 分析授权。可用模型与额度由管理员统一设置。':'AI 调用已关闭。未过期的本人历史仍可查阅。'}</p>
     <div class="tm-line">${button('log','我的操作')}${who.member?button('password','修改密码')+button('recovery','更换恢复码')+button('logout','退出登录','tm-danger'):''}</div>`);
  }
  function credential(op){
    const pwd=op==='password';
    show(pwd?'修改密码':'更换恢复码',field('old','当前密码','type="password" autocomplete="current-password"')+
          (pwd?field('password','新密码 · 至少 12 位','minlength="12" maxlength="192" type="password" autocomplete="new-password"')+
          field('again','确认新密码','type="password" autocomplete="new-password"'):'')+
          `<p class="tm-note">${pwd?'修改后，所有设备都需要重新登录。':'新码只显示一次，原恢复码立即失效。'}</p>`,'确认',async data=>{
            if(pwd&&data.again!==data.password)throw Error('两次输入不一致。');
            delete data.again;
            const r=await post('/api/account/'+op,data);
            if(pwd){announce();expire()}else show('请单独保存新恢复码',`<code>${e(r.recovery)}</code><p>管理员无法代你找回此码。</p>`);
          });
  }
  const help={engineer:'可新建、修订共享测试套、下载配置和导入结果。不可发布或删除。',analyst:'查看共享测试套和结果，按授权使用 AI 或导出摘要。',visitor:'只读浏览。只可导出场景汇总表，无 AI 和历史入口。'};
  function roleGuide(){
    show('角色与权限',`<p>业务数据在同一工作区内共享。个人会话和草稿独立保存。工作台写入按实际操作人记录。</p>${table('模块|管理员|测试工程师|分析用户|游客',[
      ['标准用例库','查看、导出','查看、导出','查看','查看'],
      ['新建测试套','新建、复制','新建、复制','禁止','禁止'],
      ['历史测试套','修订、备注、下载','修订、备注、下载','查看快照','查看快照'],
      ['测试套与结果','导入、导出、治理','导入、导出','查看，摘要按授权','查看'],
      ['基线总览、配置明细','查看与管理','查看','查看','查看'],
      ['场景选型推荐','详版、门限和发布','初筛与汇总 CSV','初筛与汇总 CSV','初筛与汇总 CSV'],
      ['基线查询','查询、导出','查询、导出','查询，摘要按授权','查询'],
      ['基线对比、性能分析','分析、导出','分析、导出','分析','浏览、试算'],
      ['版本与硬件分析','查看、导出','查看、导出','查看','查看'],
      ['AI 分析','业务工作台','按授权','按授权','无'],
      ['历史会话与用量','仅本人','仅本人','仅本人','无'],
      ['操作日志','全员元数据','本人','本人','个人游客本人'],
      ['基线发布、删除及恢复','复核后操作','禁止','禁止','禁止'],
      ['规划、规范、配置与数据管理','管理','无','无','无'],
      ['账号、模型、费用','管理','无','无','无']
    ])}<p class="tm-note">导入结果后配置锁定。变更负载请复制为新套。普通账号不能直接改为管理员。</p>${button('users','管理账号','tm-primary')}`,'',null,true);
  }
  function usersTable(){
    const rows=users.filter(u=>(u.name+' '+u.login).toLowerCase().includes(find.toLowerCase())).map(u=>{
      const act=(k,title,css)=>button(k,title,css,u.id);
      const off=u.status==='disabled';
      const state=u.needTicket?(u.status==='reset'?'待重发重置':'待重发激活'):states[u.status];
      return [`<b>${e(u.name)}</b><small>${e(u.login)}</small>`,roles[u.role]+(u.export?'<small>允许摘要导出</small>':''),badge(state),u.ai?'已授权':'关闭',
        u.last?new Date((u.last+28800)*1000).toISOString().slice(0,16).replace('T',' '):'—',
        u.status==='retired'?'已封存':`<div class="tm-line">${act('edit','管理')}${off?act('enable','恢复')+act('replace','补开账号'):act('disable','停用','tm-danger')}</div>`];
    });
    get('rows').innerHTML=rows.length?table('姓名 / 登录名|角色|状态|AI 分析|最近登录 · 北京|操作',rows):'<p>没有匹配的成员。</p>';
  }
  async function accounts(note=''){
    show('账号管理','<p>正在加载成员…</p>','',null,true);
    const stamp=generation, r=await api('list',{});
    if(generation!==stamp)return;
    users=r.users;config=r;
    show('账号管理',`<div class="tm-line"><input id="tm-find" type="search" value="${e(find)}" placeholder="搜索姓名或登录名"><span class="tm-flex"></span>
        ${button('roles','角色与权限')+button('create','＋ 新增账号','tm-primary')}</div>${note?`<p class="tm-note">${e(note)}</p>`:''}
        <div id="tm-rows"></div><div class="tm-box"><div class="tm-line"><b>共享 lab</b>${badge(r.shared?'允许临时分析':'临时分析已关')}<span class="tm-flex"></span>
        ${button('shared',r.shared?'关闭临时分析':'开启临时分析')}</div>
        <p>共享入口只读。临时分析仅限 HTTPS，按共享池计费，不保存历史。guest 始终没有 AI。</p></div>
        <p>管理员使用独立的 HTTPS 身份验证。个人额度请到「用量与费用」调整。</p>`,'',null,true);
    usersTable();get('find').oninput=evt=>{find=evt.target.value;usersTable()};
  }
  const ref=u=>({id:u.id,epoch:u.epoch});
  function receipt(r){
    show('一次性凭证已生成',`<p>登录名　<b>${e(r.login)}</b></p><code>${e(r.ticket)}</code>
       <p>此凭证仅显示一次，24 小时内有效。请通过经核验的独立渠道交给本人。重置还需要本人恢复码。</p>
       <p>个人登录地址</p><code>${e(location.origin+'/member/login')}</code>`,'',null,false,'users');
  }
  function edit(u,replace=false){
    const adding=!u||replace;
    const r=u?.role||'analyst';
    const rolesList=Object.keys(help).map(k=>`<option value="${k}" ${r===k?'selected':''}>${roles[k]}</option>`).join('');
    const pending=u?.status==='pending';
    const issue=u&&u.status!=='disabled'&&!replace;
    show(replace?'补开独立账号':adding?'新增个人账号':'管理 · '+u.name,
      field('name','姓名',`maxlength="40" value="${e(u?.name)}"`)+
      (adding?field('login','登录名','maxlength="32" autocomplete="off" placeholder="3 至 32 位，以字母开头"'):`<p>登录名　${e(u.login)}　${badge(states[u.status])}</p>`)+
      (adding&&!replace?field('roster','人员编号','maxlength="64" placeholder="已核实名册中的稳定编号"'):'')+
      `<label class="tm-field">业务角色<select name="role" id="tm-role" ${replace?'disabled':''}>${rolesList}</select></label><p class="tm-note" id="tm-guide"></p>
       <div id="tm-export-row">${mark('export','允许导出结果与基线摘要',u?.export,replace?'disabled':'')}</div>
       ${mark('ai','允许使用团队 AI 分析',u?u.ai:true)}
       <p>只关闭 AI 时仍能查看和删除本人历史。改为游客后隐藏历史与个人用量。</p>
       ${adding?mark('confirmed',replace?'已核验本人，封存旧账号并沿用原预算。旧历史不迁移。':'已核实名册和本人身份',false,'required'):
         '<p class="tm-note">保存后原登录和未使用凭证失效。待激活、待重置的账号需要重新签发。</p>'}
       ${issue?button(pending?'reissue':'reset',pending?'重发激活凭证':'重置登录','tm-danger',u.id):''}`,
      adding?'生成激活凭证':'保存',async (data,stamp)=>{
        const args={...data,ai:get('ai').checked,export:get('export').checked,confirmed:!!data.confirmed};
        const response=await api(replace?'replace':adding?'create':'edit',u?{...args,...ref(u)}:args);
        if(generation!==stamp)return;
        find='';
        if(response.ticket)receipt(response);
        else await accounts('已保存。原会话及未用凭证已撤销。');
      },false,'users');
    const sync=()=>{
      const sel=get('role').value;
      get('guide').textContent=help[sel];get('export-row').hidden=sel!=='analyst';
      if(sel!=='analyst')get('export').checked=false;
      if(sel==='visitor')get('ai').checked=false;
      get('ai').disabled=sel==='visitor'||replace;
    };
    get('role').onchange=sync;sync();
  }

  function confirm(op,u){
    const messages={
      shared:[config.shared?'关闭临时分析':'开启临时分析','此设置影响共享 lab 的所有用户。临时分析不能区分使用人，受团队和共享池额度共同限制。'],
      enable:['恢复账号','恢复后需要重新登录，之前的会话不会恢复。'],
      disable:['停用账号','终止已有登录与后续调用，保留历史直到原到期日。已发生费用继续结算。'],
      reissue:['重发激活凭证','新凭证签发后，旧凭证立即失效。'],
      reset:['重置登录','已登录设备将退出。成员还需要自己的恢复码。']
    };
    const [title,note]=messages[op];
    show(title+(u?' · '+u.name:''),`<p>${note}</p>${['reset','reissue'].includes(op)?mark('confirmed','已通过独立渠道核验成员身份',false,'required'):''}`,
      '确认'+title,async (d,stamp)=>{
        const r=await api(op,u?{...ref(u),confirmed:!!d.confirmed}:{version:config.version,enabled:!config.shared});
        if(stamp!==generation)return;
        if(r.ticket)receipt({...r,login:u.login});
        else await accounts(title+'已完成。');
      },false,'users');
  }
  async function act(op,id){
    const u=users.find(x=>x.id===id);
    if(op==='close')return close();
    if(op==='logout'){await post('/api/account/logout');announce();return expire()}
    if(op==='profile')return profile();
    if(op==='password'||op==='recovery')return credential(op);
    if(op==='log'){close();return window.labTeamWork.openAudit()}
    if(['cost','model','history','usage'].includes(op)){close();return window.labTeamAI.open(op)}
    if(!who.control)return;
    if(op==='roles')return roleGuide();
    if(op==='users')return accounts();
    if(['create','edit','replace'].includes(op))return edit(u,op==='replace');
    return confirm(op,u);
  }
  function init(){
    const side=document.querySelector('.side'), top=document.querySelector('.topright');
    if(!side||!top)return;
    const section=document.createElement('div');section.dataset.teamUi='';
    const tools=document.createElement('div');tools.dataset.teamUi='';tools.className='tm-line';
    if(isPersonal){
      const pages=who.control?['users','roles','model','cost']:who.role==='visitor'?['log']:['history','usage','log'];
      section.innerHTML=`<div class="navgroup">${who.control?'成员与 AI 管理':'个人空间'}</div>`+pages.map(nav).join('');
      if(who.control)side.querySelector('.brand').after(section);
      else side.querySelector('.sidefoot').before(section);
      if(who.role==='analyst'&&!side.querySelector('[data-view="design"]')){
        const a=side.querySelector('[data-view="suites"]');
        a?.insertAdjacentHTML('beforebegin','<button class="nav" data-view="design" title="当前角色只读" disabled><span class="navico">＋</span>新建测试套 · 只读</button>');
      }
      if(!who.control&&who.role!=='visitor')tools.innerHTML=button('history','历史会话');
      if(who.member)tools.innerHTML+=button('profile',e(who.name)+' · '+roles[who.role]+' ▾');
      else tools.innerHTML+='<small>管理员</small>';
      if('BroadcastChannel'in window){
        channel=new BroadcastChannel(who.member?'pl-member-identity':'pl-admin-identity');
        channel.onmessage=()=>verify();
      }
      timer=setInterval(()=>{
        if(Date.now()-lastCheck>=30000)document.documentElement.classList.add('tm-shield');
        verify();
      },10000);
      document.addEventListener('visibilitychange',()=>{
        if(document.hidden)document.documentElement.classList.add('tm-shield');else verify();
      });
      window.addEventListener('pagehide',()=>document.documentElement.classList.add('tm-shield'));
      window.addEventListener('pageshow',evt=>{if(evt.persisted)verify()});
    }else{
      tools.innerHTML=`<small>${who.role==='shared'?'共享 lab':'游客'} · 只读</small><a href="${e(who.loginUrl||'/member/login')}" class="tm-btn">个人登录</a>`;
    }
    top.prepend(tools);
  }
  document.addEventListener('click',evt=>{
    const el=evt.target.closest('[data-team-action]');
    if(!el)return;
    evt.preventDefault();evt.stopPropagation();
    act(el.dataset.teamAction,el.dataset.id).catch(err=>{
      if(!modal.open)show('操作暂不可用','');
      alertMessage(err.message);
    });
  },true);
  addEventListener('DOMContentLoaded',init,{once:true});
  return Object.freeze({...who,post});
})();
