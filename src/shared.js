// The shared entry reuses the synchronous commit boundary of the existing workbench.
const LAB_SHARED = (() => {
 const mode=document.body.dataset.sharedLab||'', publicEntry=mode==='public';
 const guest=publicEntry&&document.body.dataset.guest==='true';
 const draftKey='performance-lab-batch12-draft';
 const keys=['suites','results','imports'];
 let server=null, prepared=null;
 const copy=value=>JSON.parse(JSON.stringify(value));
 const same=(a,b)=>JSON.stringify(a)===JSON.stringify(b);
 function request(method,payload,path='/api/workspace'){
  if(guest&&method!=='GET')throw Error('游客账号仅可浏览');
  const xhr=new XMLHttpRequest();
  xhr.open(method,path,false);
  if(payload)xhr.setRequestHeader('Content-Type','application/json');
  xhr.send(payload?JSON.stringify(payload):null);
  let response;
  try{response=JSON.parse(xhr.responseText);}catch{throw Error('共享服务未返回有效数据');}
  if(xhr.status!==200)throw Error(response.error||'共享工作区请求失败');
  return response;
 }
 function readDraft(){
  try{return JSON.parse(localStorage.getItem(draftKey)||'null');}catch{return null;}
 }
 function saveDraft(draft){
  if(guest)return;
  try{localStorage.setItem(draftKey,JSON.stringify(draft??null));}catch{}
 }
 function localCopy(){
  const data=copy(server.workspace);
  data.draft=guest?null:readDraft();
  return data;
 }
 function load(){
  try{server=request('GET');return localCopy();}
  catch(error){
   const content=document.getElementById('content');
   if(content)content.textContent='无法读取共享工作区，请检查服务后刷新。'+error.message;
   throw error;
  }
 }
 function refresh(){
  const next=request('GET');
  if(next.revision===server.revision){server=next;return null;}
  server=next;
  return localCopy();
 }
 function observe(state){prepared=copy(state);}
 function save(state){
  if(guest)throw Error('游客账号仅可浏览');
  const outgoing=copy(publicEntry?server.workspace:state);
  outgoing.seq=state.seq;
  for(const key of keys){
   const visible=new Map((prepared?.[key]||[]).map(row=>[row.id,row]));
   const stored=new Map((server.workspace[key]||[]).map(row=>[row.id,row]));
   // Preserve original evidence untouched by the compatible browser migrations.
   outgoing[key]=(state[key]||[]).map(row=>{
    const initial=visible.get(row.id),original=stored.get(row.id);
    if(!initial||!original)return row;
    const next={...original};
    for(const field of new Set([...Object.keys(initial),...Object.keys(row)])){
     if(same(initial[field],row[field]))continue;
     if(Object.hasOwn(row,field))next[field]=row[field];
     else delete next[field];
    }
    return next;
   });
  }
  outgoing.draft=server.workspace.draft??null;
  delete outgoing.configCatalog;
  delete outgoing.configCatalogBindings;
  const bindings={};
  for(const suite of state.suites){
   const saved=state.configCatalogBindings?.[suite.id]?.[suite.version];
   if(saved&&!server.workspace.configCatalogBindings?.[suite.id]?.[suite.version])bindings[suite.id]=saved;
  }
  const stored={...server.workspace};
  delete stored.configCatalog;
  delete stored.configCatalogBindings;
  if(publicEntry){
   if(!same(state.baselineReleases||[],prepared?.baselineReleases||[]))throw Error('发布须在本机工作台完成');
  }
  if(!same(outgoing,stored)||Object.keys(bindings).length){
   server=request('PUT',{revision:server.revision,workspace:outgoing,bindings});
  }
  observe(state);
  saveDraft(state.draft);
 }
 function changeCatalog(change){
  const latest=request('GET');
  if(!same(latest.workspace.configCatalog,server.workspace.configCatalog)){
   throw Error('配置目录已在另一管理页面更新。请关闭编辑并从菜单重新打开配置管理后重试。');
  }
  server=latest;
  server=request('POST',{...change,revision:server.revision},'/api/config-catalog');
  return localCopy();
 }
 function backup(){
  return copy(request('GET').workspace);
 }
 function restore(workspace){
  server=request('PUT',{revision:server.revision,workspace,restore:true});
  return localCopy();
 }
 function baseline(command){
  const reply=request('POST',command,'/api/baselines');
  if(command.action==='commit'){server=reply;return {...reply,workspace:localCopy()};}
  return reply;
 }
 function isLocked(id){return publicEntry&&(server?.lockedSuites||[]).includes(id);}
 if(publicEntry){
  for(const element of document.querySelectorAll('a[href="admin.html"],button[data-view="review"]'))element.remove();
 }
 return {mode,publicEntry,guest,load,refresh,observe,save,saveDraft,isLocked,changeCatalog,backup,restore,baseline,
  revision:()=>server?.revision, comparison:()=>server?.dualPath};
})();
