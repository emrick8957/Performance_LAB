// Named accounts reuse the workbench's validation, renderers and file formats.
// Only typed commands cross the HTTP boundary. No fallback to a workspace PUT.
if (LAB_SHARED.named) (() => {
  const team=window.LAB_TEAM;
  const editor=team.role==='engineer'||team.role==='admin';
  const personal=!!(team.member||team.admin);
  const summary=team.role==='analyst'&&team.export;
  const same=(a,b)=>JSON.stringify(a)===JSON.stringify(b);
  const cmd=(op,data)=>LAB_SHARED.command(op,data);
  const version=s=>({suiteId:s.id,version:s.version});
  function actor(id,key) {
    const a=LAB_SHARED.actors(id)[key];
    return a ? a.name+'（'+a.login+'）' : '历史共享 / 未知';
  }
  function clearDraft(){
    document.getElementById('conf-import')?.close();
    W=defaultDraft();
    DB.draft=null;
    edit105=null;
    importStage=null;
    LAB_SHARED.saveDraft(null);
  }
  function expire(){
    clearDraft();
    document.querySelectorAll('.tw-dialog').forEach(node=>node.remove());
    closeDrawer();
    $('content').textContent='登录或权限已变化，请重新登录。';
    document.querySelectorAll('input,button,textarea,select').forEach(el=>el.disabled=true);
  }
  const goBefore=go;
  go=function(view){
    if(S.view==='design'&&view!=='design')clearDraft();
    return goBefore(view);
  };
  window.addEventListener('pagehide',clearDraft);
  window.addEventListener('pageshow',e=>{if(e.persisted)location.reload();});

  function save(state,previous){
    if(!editor)throw Error('当前工作台只允许查看');
    if(LC_ADMIN){
      const entry=state.audit.at(-1);
      if(entry?.action==='恢复历史发布记录'){
        const restored=state.trash.find(t=>t.restoredAt&&!previous.trash.find(v=>v.id===t.id)?.restoredAt);
        if(!restored)throw Error('未找到对应回收记录');
        cmd('govern/restore',{ids:[restored.id],reason:entry.reason});
        return true;
      }
      const operation={'删除测试套':'delete-suite','删除测试结果':'delete-run','恢复回收站记录':'restore'}[entry?.action];
      if(operation&&entry?.id!==previous.audit.at(-1)?.id){
        cmd('govern/'+operation,{ids:entry.ids,reason:entry.reason});
        return true;
      }
      if(!same(previous.workloadCatalog,state.workloadCatalog)||!same(previous.fixedPressureCatalog,state.fixedPressureCatalog)){
        cmd('govern/workloads',{workloadCatalog:state.workloadCatalog||{version:1,definitions:[],disabled:[]},
                                fixedPressureCatalog:state.fixedPressureCatalog});
        return true;
      }
      if(!same(previous.prefixConfEvidence,state.prefixConfEvidence)){
        cmd('govern/prefix',{evidence:state.prefixConfEvidence.at(-1)});
        return true;
      }
    }
    const byId=new Map(previous.suites.map(s=>[s.id,s]));
    const changed=state.suites.filter(s=>!same(s,byId.get(s.id)));
    const added=changed.filter(s=>!byId.has(s.id));
    const revised=changed.filter(s=>byId.has(s.id)&&s.version!==byId.get(s.id).version);
    function design(s){
      const {name,route,standard,standardVersion,profile,rows}=s;
      return {name,route,standard,standardVersion,profile,rows,binding:state.configCatalogBindings?.[s.id]?.[s.version]};
    }
    if(added.length){
      const source=added[0].copyOf;
      const data={suites:added.map(design)};
      if(source)Object.assign(data,{sourceId:source,sourceVersion:byId.get(source)?.version});
      const reply=cmd(source?'suites/copy':'suites/create',data);
      W.generated=reply.suiteIds;
      state.draft=clone(W);
      return true;
    }
    if(revised.length){
      cmd('suites/revise',{reason:revised[0].revisions.at(-1).reason,suites:revised.map(s=>({
        ...design(s),...version(byId.get(s.id)),restoredFrom:s.revisions.at(-1).restoredFrom
      }))});
      return true;
    }
    if(changed.length===1&&changed[0].remark!==byId.get(changed[0].id)?.remark){
      return LAB_SHARED.saveNote({...version(changed[0]),remark:changed[0].remark});
    }
    const prior=new Map(previous.results.map(r=>[r.id,r]));
    const runs=state.results.filter(r=>r.processSavedAt!==prior.get(r.id)?.processSavedAt);
    if(runs.length){
      cmd('process/save',{runIds:runs.map(r=>r.id)});
      return true;
    }
    if(!same(previous.suites,state.suites)||!same(previous.results,state.results)||!same(previous.imports,state.imports)){
      throw Error('请使用对应业务操作。本次未保存。');
    }
    return false;
  }

  reconstructHistorical=function(){
    if(!team.admin||!team.control||!LC_ADMIN||lcAdminTab!=='review'){toast('历史迁移仅在管理员控制台操作');return;}
    try{
      const preview=cmd('govern/reconstruct-preview',{});
      if(preview.existing){toast('历史重建套已存在：'+preview.existing+'；请在正常工作台查看。');return;}
      if(!confirm('核验历史证据 '+preview.sourceCount+' 条，覆盖 '+preview.cases.join('、')+'。确认创建 1 个历史重建测试套？本次不导入 Run 或发布基线。'))return;
      const result=cmd('govern/reconstruct',{confirmed:true,sourceDigest:preview.sourceDigest});
      LAB_SHARED.reconcile();render();toast('已重建 '+result.suiteIds[0]+'；请在正常工作台的测试套与结果中核对并导入历史证据。');
    }catch(error){toast(error.message);}
  };
  const prepBefore=prepImport;
  function importPayload(s,stage){
    return {...version(s),file:stage.file,fingerprint:configFingerprint105(s),kind:stage.kind||'fixed',rows:stage.rows};
  }
  prepImport=function(s,...args){
    prepBefore(s,...args);
    if(!importStage)return;
    try{
      const reply=cmd('imports/preview',importPayload(s,importStage));
      if(importStage.preview.every(row=>row.valid)&&reply.count===importStage.rows.length)importStage.ticket=reply.ticket;
      else importStage.issue='文件包含无效或重复行，请修正后重新预检。';
    }catch(error){
      importStage.issue=error.message;
    }
    render();
  };
  commitImport=function(){
    const s=suiteOf(selectedSuite), stage=importStage;
    if(!s||!stage||!stage.ticket||s.id!==stage.suiteId){toast('请重新预检导入文件');return;}
    try{
      const result=cmd('imports/commit',{...importPayload(s,stage),ticket:stage.ticket});
      importStage=null;
      LAB_SHARED.reconcile();
      render();
      toast('新增 '+result.count+' 条记录，批次 '+result.batchId+'。');
    }catch(error){toast(error.message);}
  };

  function issue(kind,params={}){
    const data={kind,...params};
    const preview=cmd('exports/preview',data);
    return cmd('exports/issue',{...data,ticket:preview.ticket});
  }
  function allActive(){
    return DB.results.filter(r=>isBaselinePublished103(r)).map(r=>r.id);
  }
  function allowFile(kind,params={}){
    if(!kind.startsWith('scene.')&&kind!=='cases.csv'&&!params.ids)params.ids=allActive();
    try{issue(kind,params);return true;}
    catch(error){toast(error.message);return false;}
  }
  const originalDownload=download, fullBefore=suiteResultExport;
  let approved=false;
  function authorized(kind,args,produce){
    try{
      const receipt=issue(kind,args);
      approved=true;
      produce(receipt);
      if(receipt.revision!==LAB_SHARED.revision()){LAB_SHARED.reconcile();render();}
    }catch(error){toast(error.message);}
    finally{approved=false;}
  }
  const exportBefore=exportSuite, templateBefore=templateFor, existingBefore=lcExistingTemplate;
  exportSuite=function(s,type){
    if(!s)return;
    const checks=validateRows(s.rows,suiteProfile(s));
    if(type!=='snapshot'&&(checks.pending.length||checks.errors.length)){toast('请核对配置字段');return;}
    authorized(type==='conf'?'suite.conf':type==='zip'?'suite.package':'suite.snapshot',version(s),
               reply=>exportBefore(reply.suite,type));
  };
  templateFor=function(s,type){
    if(s)authorized('result.template',version(s),reply=>templateBefore(reply.suite,type));
  };
  lcExistingTemplate=function(s,type){
    if(s)authorized('result.template',version(s),reply=>existingBefore(reply.suite,type));
  };
  suiteResultExport=function(s){
    if(!s)return;
    const ids=t108FilteredResultRows(s).map(r=>r.id);
    if(!ids.length){toast('当前没有可导出的记录');return;}
    authorized('result.full',{...version(s),ids},reply=>fullBefore(reply.suite,reply.runs));
  };
  download=function(name,content,mime){
    if(approved)return originalDownload(name,content,mime);
    if(editor && S.view==='design' && W.step===5 && !W.generated.length && !edit105 &&
       ['draft.conf','selected.conf','template.conf','conf-errors.txt'].includes(name)){
      const kind=name==='conf-errors.txt'?'draft.conf.errors':'draft.conf';
      return authorized(kind,{},()=>originalDownload(name,content,mime));
    }
    if(LC_ADMIN&&name.endsWith('工作区备份.json'))return originalDownload(name,content,mime);
    if(LC_ADMIN&&name.endsWith('批量治理前备份.json')){
      return originalDownload(name,JSON.stringify(LAB_SHARED.backup(),null,2),mime);
    }
    let kind='', params={};
    const s=suiteOf(selectedSuite);
    if(name.endsWith('历史配置.json')){
      const old=DB.suites.find(x=>name.startsWith(x.id+'_V'));
      if(!old)return;
      const record=old.revisions?.find(r=>name===old.id+'_V'+r.fromVersion+'_历史配置.json');
      if(!record){toast('历史配置已变化，请刷新');return;}
      return authorized('suite.revision',{...version(old),fromVersion:record.fromVersion},
                        reply=>originalDownload(name,JSON.stringify(reply.suite,null,2),mime));
    }else if(name.endsWith('昇腾历史实测.csv')&&s){
      kind='result.sample';params=version(s);
    }else if(S.view==='resultDetail'&&s){
      kind=name.includes('摸高')?'result.scan':'result.full';
      const runs=kind==='result.full'?t108FilteredResultRows(s):resultsFor(s);
      params={...version(s),ids:runs.map(r=>r.id)};
    }else if(S.view==='history'){
      kind='baseline.csv';
      params={ids:v7queryRows().map(row=>row.key)};
    }else if(name==='双路径对比.csv'&&typeof dual!=='undefined'&&dual.view?.selected){
      kind='compare.csv';params={ids:[dual.view.selected.ma.runId,dual.view.selected.native.runId]};
    }else if(S.view==='compare'||S.view==='caseCompare'){
      kind=name.endsWith('.csv')?'compare.csv':'baseline.chart';
      if(kind==='baseline.chart'&&B7.picked.size)params.ids=Array.from(B7.picked);
    }else if(S.view==='cases'||LC_ADMIN&&['matrix','rules'].includes(lcAdminTab))kind='cases.csv';
    else if(S.view==='performanceAnalysis')kind='analysis.csv';
    else if(['versions','hardware'].includes(S.view))kind=name.endsWith('.csv')?'reports.csv':'reports.png';
    if(kind&&allowFile(kind,params))return originalDownload(name,content,mime);
    if(!kind)toast('当前入口未开放该导出类型');
  };
  function summaryFile(baseline){
    const s=suiteOf(selectedSuite);
    const ids=baseline?window.labAI?.selected():resultsFor(s).map(r=>r.id);
    if(!ids?.length){toast(baseline?'请先勾选基线记录':'当前测试套没有结果');return;}
    const kind=baseline?'baseline.selection':'result.summary';
    const label=baseline?'基线查询摘要':s.id+'_结果摘要';
    if(!confirm('确认导出 '+ids.length+' 条记录？仅包含编号、评价条件、可见指标、单位和状态。'))return;
    authorized(kind,{ids,...(baseline?{}:version(s))},reply=>originalDownload(label+'.csv',reply.csv,'text/csv;charset=utf-8'));
  }

  const labels={admin:'管理员',visitor:'游客',shared:'共享',engineer:'测试工程师',analyst:'分析用户',anonymous:'未认证'};
  const displayTime=stamp=>new Date(stamp*1000).toLocaleString('zh-CN',{timeZone:'Asia/Shanghai',hour12:false});
  const el=(tag,attrs={},text='')=>{
    const node=document.createElement(tag);
    for(const [key,value] of Object.entries(attrs))node.setAttribute(key,value);
    node.textContent=text;
    return node;
  };
  function dialog(title){
    const root=el('dialog',{'data-team-ui':'',class:'tw-dialog','aria-label':title});
    const heading=el('div',{class:'tw-heading'});
    const close=el('button',{type:'button','aria-label':'关闭'},'关闭');
    close.onclick=()=>root.close();
    heading.append(el('h2',{},title),close);
    root.append(heading);
    root.addEventListener('close',()=>root.remove());
    document.body.append(root);
    root.showModal();
    return root;
  }
  function metadata(row){
    const pairs=[
      ['北京时间',displayTime(row.at)],['执行人',row.name?row.name+'（'+row.login+'）':''],
      ['主体编号',row.actor],['当时角色',labels[row.role]||row.role],['模块',row.module],['操作',row.action],
      ['对象',row.obj],['关联编号',row.links?.join('、')],['结果',row.outcome],
      ['变更前',row.before_value],['变更后',row.after_value],['摘要',row.detail],
      ['追踪号',row.request_id],['事件号',row.id],['关联预检',row.parent],
      ['授权代',row.epoch],['恢复代',row.restore_epoch]
    ];
    const root=dialog('操作详情');
    const dl=el('dl',{class:'tw-metadata'});
    for(const [key,value] of pairs)if(value!==undefined&&value!=='')dl.append(el('dt',{},key),el('dd',{},value));
    root.append(dl);
  }
  async function detail(id){
    try{metadata((await team.post('/api/work/audit/detail',{id})).event);}
    catch(error){toast(error.message);}
  }
  function auditView(root,all,object=''){
    const filters=el('form',{class:'tw-filters'});
    const options=(key,label,choices)=>{
      const select=el('select',{name:key,'aria-label':label});
      for(const value of ['',...choices])select.append(el('option',{value},value||label));
      return select;
    };
    if(all)filters.append(el('input',{name:'actor',type:'search',placeholder:'执行人或登录名','aria-label':'执行人'}));
    filters.append(options('module','全部模块',['业务','治理','成员','安全','AI','模型','费用','用量']),
      options('outcome','全部结果',['成功','拒绝','失败','冲突','取消']),
      el('input',{name:'object',type:'search',value:object,placeholder:'套、Run 或批次编号','aria-label':'对象编号'}),
      el('input',{name:'request',type:'search',placeholder:'请求追踪号','aria-label':'请求追踪号'}),
      el('input',{name:'q',type:'search',placeholder:'操作或关键字','aria-label':'检索'}),
      el('button',{class:'primary',type:'submit'},'查询'));
    const status=el('p',{class:'tw-status',role:'status'});
    const summary=el('div',{class:'tw-table'});
    const next=el('button',{type:'button'},'下一页');
    const back=el('button',{type:'button'},'上一页');
    const footer=el('div',{class:'tw-footer'});
    footer.append(back,next);
    root.append(filters,status,summary,footer);
    let timer,serial=0,continuation='',stack=[''],previous=null;
    const params=()=>Object.fromEntries(new FormData(filters));
    function refresh(){if(!root.isConnected)return;stack=[''];previous=params();fetchPage();}
    function draw(rows){
      const table=el('table');
      const tr=el('tr');
      for(const col of ['北京时间','执行人','角色','模块','操作','对象','结果',''])tr.append(el('th',{},col));
      table.append(tr);
      for(const r of rows){
        const line=el('tr');
        for(const cell of [displayTime(r.at),r.name?r.name+' · '+r.login:'—',labels[r.role]||r.role||'—',r.module,r.action,r.obj||'—',r.outcome])
          line.append(el('td',{},cell));
        const button=el('button',{type:'button',class:'action'},'详情');
        button.onclick=()=>detail(r.id);
        const cell=el('td');
        cell.append(button);line.append(cell);table.append(line);
      }
      summary.replaceChildren(table);
    }
    async function fetchPage(){
      if(!root.isConnected)return;
      const current=++serial;
      status.textContent='查询中…';
      next.disabled=back.disabled=true;
      try{
        const res=await team.post('/api/work/audit/'+(all?'list':'mine'),{...previous,cursor:stack.at(-1)});
        if(current!==serial||!root.isConnected)return;
        continuation=res.cursor;
        draw(res.rows);
        status.textContent='近 180 天 · '+res.total+' 条 · 第 '+stack.length+' 页';
        next.disabled=!continuation;
        back.disabled=stack.length<=1;
      }catch(error){if(current===serial){status.textContent=error.message;summary.replaceChildren();}}
    }
    function schedule(){
      clearTimeout(timer);
      next.disabled=back.disabled=true;
      timer=setTimeout(refresh,300);
    }
    // Only an explicit filter/search submits. Paging reuses a cursor and rendering is side-effect free.
    filters.oninput=schedule;
    filters.onchange=event=>{if(event.target.tagName==='SELECT')schedule();};
    filters.onsubmit=e=>{e.preventDefault();clearTimeout(timer);refresh();};
    next.onclick=()=>{if(continuation){stack.push(continuation);fetchPage();}};
    back.onclick=()=>{if(stack.length>1){stack.pop();fetchPage();}};
    refresh();
  }
  function openAudit(object=''){
    if(!personal)return;
    const root=dialog('我的操作');
    auditView(root,false,typeof object==='string'?object:'');
  }
  const adminBefore=lcAdminRender;
  let adminAudit;
  lcAdminRender=function(){
    if(lcAdminTab!=='audit'){adminAudit=null;return adminBefore();}
    if(adminAudit?.isConnected)return;
    lcAdminShell();
    $('crumb').textContent='管理员控制台 / 操作日志';
    adminAudit=el('section',{class:'panel tw-audit','data-team-ui':''});
    adminAudit.append(el('h2',{},'操作日志'));
    $('content').replaceChildren(adminAudit);
    auditView(adminAudit,true);
  };
  function auditButton(parent,id){
    if(!parent||!personal||parent.querySelector('[data-team-audit]'))return;
    const b=el('button',{'data-team-audit':id,'data-team-ui':'',type:'button'},'操作记录');
    b.onclick=()=>openAudit(id);
    parent.append(b);
  }
  const drawBefore=drawSuite;
  drawSuite=function(s){
    drawBefore(s);
    if(!s)return;
    $('drawerbody').prepend(el('p',{class:'tw-status'},'创建人 · '+actor(s.id,'create')));
    auditButton($('drawerfoot'),s.id);
  };
  const renderBefore=render;
  render=function(){
    renderBefore();
    if(LC_ADMIN)return;
    const root=$('content');
    if(!editor)for(const n of root.querySelectorAll('[data-v6="legacy-suite"],[data-v6="sample-download"],[data-v6="sample-import"]'))n.remove();
    if(!team.admin){
      for(const n of root.querySelectorAll('[data-v6="publish"],[data-v6="publish-now"],[data-v6="scan-confirm"],[data-lc^="delete"],[data-lc^="classify"],[data-lc="select-all"],[data-lc="clear-selection"],[data-v6c="result"],[data-v6c="result-all"],[data-suite-selected]'))n.remove();
      for(const n of root.querySelectorAll('[data-lc-select]'))(n.closest('label')||n).remove();
      root.querySelector('.resulttable')?.closest('section')?.querySelector('.footerrow')?.remove();
    }
    if(S.view==='resultDetail'){
      const s=suiteOf(selectedSuite);
      const bar=root.querySelector('.pagehead > .row');
      if(s){
        const scope=root.querySelector('.scope');
        if(scope)scope.append(el('span',{class:'tag'},'创建人 · '+actor(s.id,'create')));
        auditButton(bar,s.id);
        if(!editor){
          root.querySelector('.filebox')?.closest('section')?.remove();
          root.querySelector('.lc-panel')?.remove();
        }
      }
      const submit=root.querySelector('[data-v6="commit-import"]');
      if(submit&&importStage){
        submit.disabled=!importStage.ticket;
        if(importStage.issue)submit.parentElement.append(el('span',{class:'tw-error',role:'alert'},importStage.issue));
      }
    }
    if(summary&&['history','resultDetail'].includes(S.view)){
      const baseline=S.view==='history';
      const bar=root.querySelector(baseline?'.b7query-head .lab-page-actions':'.pagehead > .row');
      if(bar&&!bar.querySelector('[data-tw-summary]')){
        const b=el('button',{type:'button','data-team-ui':'','data-tw-summary':''},baseline?'导出已选摘要':'导出结果摘要');
        b.onclick=()=>summaryFile(baseline);
        bar.append(b);
      }
    }
  };
  function recordFailure(s,code){
    try{cmd('imports/decode-failure',{...version(s),code});}
    catch(error){toast(error.message);}
  }
  window.labTeamWork={openAudit,actor,expire,save,allowFile,recordFailure};
})();
