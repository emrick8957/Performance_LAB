// The shared entry reuses the synchronous commit boundary of the existing workbench.
const LAB_SHARED = (() => {
 const mode=document.body.dataset.sharedLab||'', publicEntry=mode==='public';
 const guest=publicEntry&&document.body.dataset.guest==='true';
 const sceneSummaryOnly=guest||(publicEntry&&(!!window.LAB_TEAM||document.body.dataset.sceneSummary==='true'));
 const api=document.body.dataset.labApi||'', csrf=document.body.dataset.labCsrf;
 const named=!!window.LAB_TEAM||document.body.dataset.team==='true';
 let memoryDraft=null;
 const drafts=()=>api?sessionStorage:localStorage;
 const draftKey='performance-lab-batch12-draft';
 const keys=['suites','results','imports'];
 let server=null, prepared=null;
 const snapshotTokens = new WeakMap();
 function snapshotToken(){
  if(!server)return null;
  if(!snapshotTokens.has(server))snapshotTokens.set(server,{});
  return snapshotTokens.get(server);
 }
 const copy=value=>JSON.parse(JSON.stringify(value));
 const same=(a,b)=>JSON.stringify(a)===JSON.stringify(b);
 // A validator belongs only to the exact in-memory response that passed validation.
 // Never persist it or send it on a write, reload, full comparison or admin read.
 const memberTags = new WeakMap();
 const tagHeader = 'X-LAB-Workspace-Tag';
 // Analysts share the read-only shell with visitors. Only named engineers
 // and analysts can validate a member snapshot. Write guards still use guest.
 function canValidateMemberSnapshot() {
  const team = window.LAB_TEAM;
  return team?.member === true && !team.admin && !team.control &&
    (team.role === 'analyst' || (team.role === 'engineer' && !guest));
 }
 const memberLight = path => path === '/api/workspace?projection=light' && canValidateMemberSnapshot();
 function rememberTag(value, path, tag){
  if(memberLight(path) && typeof tag === 'string' && /^[0-9a-f]{64}$/.test(tag)) memberTags.set(value,tag);
  return value;
 }
 // A same-revision lock or owner change invalidates the light projection too.
 // Only an exact 204 permits reuse. A changed or missing tag requires a fresh boot.
 async function confirmMemberSnapshot(){
   const snapshot=server, known=memberTags.get(snapshot);
   if(!known || !canValidateMemberSnapshot())return false;
   const controller=new AbortController(), timeout=setTimeout(()=>controller.abort(),30000);
   try{
     const response=await fetch(api+'/api/workspace?projection=light',{
       credentials:'same-origin',cache:'no-store',redirect:'error',
       headers:{[tagHeader]:known},signal:controller.signal
     });
     return snapshot===server && response.status===204 && response.headers.get(tagHeader)===known;
   }finally{
     clearTimeout(timeout);
     controller.abort(); // Do not download or install a replacement JSON on mismatch.
   }
 }
 function request(method,payload,path='/api/workspace',previous=null){
  if(guest&&method!=='GET'&&!(named&&path.startsWith('/api/work/')))throw Error('游客账号仅可浏览');
  const xhr=new XMLHttpRequest();
  xhr.open(method,api+path,false);
  const upgrade=path==='/api/workspace?projection=dual' && canValidateMemberSnapshot();
  const known = method === 'GET' && (memberLight(path)||upgrade) && previous && memberTags.get(previous);
  if(known)xhr.setRequestHeader(tagHeader,known);
  if(csrf&&method!=='GET')xhr.setRequestHeader('X-LAB-CSRF',csrf);
  if(payload)xhr.setRequestHeader('Content-Type','application/json');
  const reading=method==='GET'||path==='/api/backup'||payload?.action==='preview';
  const unknown=reading?'暂时无法读取数据，请检查连接后刷新。':'暂时无法确认是否保存，请先核对最新记录，避免重复提交。';
  let response;
  try{
   xhr.send(payload?JSON.stringify(payload):null);
   if(xhr.status===204){
    if(!upgrade && known && xhr.getResponseHeader(tagHeader)===known && !xhr.responseText)return previous;
    throw Error(unknown);
   }
   response=JSON.parse(xhr.responseText);
  }catch{throw Object.assign(Error(unknown),{code:reading?'VERIFY_UNAVAILABLE':'SAVE_UNKNOWN'});}
  if(upgrade && xhr.status===200 && !response?.workspace){
    // A partial comparison is valid only for the exact, authenticated light snapshot.
    if(!known || previous!==server || xhr.getResponseHeader(tagHeader)!==known ||
       response?.revision!==previous.revision || !Array.isArray(response?.dualPath?.records) ||
       !['governed','ungoverned'].includes(response.dualPath.state))
      throw Object.assign(Error(unknown),{code:'VERIFY_UNAVAILABLE'});
    return {...previous,dualPath:response.dualPath};
  }
  const value = validateResponse(xhr.status,response,payload,path,unknown,reading);
  return rememberTag(value,path,method==='GET' && xhr.getResponseHeader?.(tagHeader));
 }
 function validateResponse(status,response,payload,path,unknown,reading){
  if(status!==200){
   if(named&&status===401)window.labTeamWork?.expire();
   const fallback=status===403?'当前账号无权操作，请核对登录身份。':unknown;
   const message=response?.code&&response?.requestId?response.error+'（查询号 '+response.requestId+'）':fallback;
   throw Object.assign(Error(message),{code:response?.code,requestId:response?.requestId});
  }
  if(path.startsWith('/api/work/'))return response;
  if(path==='/api/scene-limits'||path==='/api/scene-advice'){
   const advice=path==='/api/scene-advice';
   const valid=v=>Number.isSafeInteger(v?.revision)&&v.revision>=0&&
    (v.revision===0?v.versionId==='default':typeof v.versionId==='string'&&/^[0-9a-f]{32}$/.test(v.versionId)&&Number.isFinite(Date.parse(v.publishedAt)))&&
    (advice?Array.isArray(v.entries)&&v.entries.every(e=>typeof e?.releaseId==='string'&&
     Number.isSafeInteger(e.c)&&Number.isSafeInteger(e.g)):[4,8].includes(Object.keys(v.limits||{}).length)&&
    (Object.keys(v.limits).length===4||['fastFStat','fastPStat','bulkFStat','bulkPStat'].every(k=>['avg','p90'].includes(v.limits[k])))&&
    ['fastF','fastP','bulkF','bulkP'].every(k=>Number.isFinite(v.limits[k])&&v.limits[k]>0&&v.limits[k]<=1e7));
   if(!valid(response))throw Error(unknown);
   if(mode==='local'&&(!Array.isArray(response.history)||!response.history.every(valid)||
    response.history[0]?.versionId!==response.versionId||response.history[0].revision!==response.revision))throw Error(unknown);
   return response;
  }
  if(!response||typeof response!=='object'||
     (payload?.action==='preview'?(!Array.isArray(response.groups)||!Array.isArray(response.blocked)):
      !keys.every(key=>Array.isArray(response.workspace?.[key]))||!Number.isInteger(response.revision)||
      (payload?.action==='commit'&&!response.receipt)))throw Object.assign(Error(unknown),{code:reading?'VERIFY_UNAVAILABLE':'SAVE_UNKNOWN'});
  return response;
 }
 async function readAsync(path='/api/workspace',signal){
  const unknown='暂时无法读取数据，请检查连接后刷新。';
  let response, body;
  try{
   response=await fetch(api+path,{method:'GET',credentials:'same-origin',cache:'no-store',signal});
   body=await response.json();
  }catch{throw Object.assign(Error(unknown),{code:'VERIFY_UNAVAILABLE'});}
  const value = validateResponse(response.status,body,null,path.split('?')[0],unknown,true);
  return rememberTag(value,path,response.headers?.get(tagHeader));
 }
 const workspacePath=()=>named&&(window.labReady?S.view!=='caseCompare':new URL(location.href).searchParams.get('view')!=='caseCompare')?'/api/workspace?projection=light':'/api/workspace';
 async function loadAsync(){
  const controller=new AbortController(), timeout=setTimeout(()=>controller.abort(),30000);
  try{
   // S is a legacy lexical global registered later; use initial URL at boot.
   const path=named&&new URL(location.href).searchParams.get('view')!=='caseCompare'?'/api/workspace?projection=light':'/api/workspace';
   server=await readAsync(path,controller.signal);
   return localCopy();
  }catch(error){
   const content=document.getElementById('content');
   if(content)content.textContent='无法读取共享工作区，请检查服务后刷新。'+error.message;
   return null;
  }finally{clearTimeout(timeout);}
 }
 function command(op,data){
  if(!named)throw Error('当前入口未启用个人账号');
  const requestId=Array.from(crypto.getRandomValues(new Uint8Array(16)),n=>n.toString(16).padStart(2,'0')).join('');
  return request('POST',{revision:server.revision,requestId,...data},'/api/work/'+op);
 }
 // Never install a locally edited workspace. Derive a candidate only from the
 // last validated server response and the two fields of a committed note.
 function saveNote(data){
  const known=memberTags.get(server);
  const sync=known && canValidateMemberSnapshot() && LAB_TEAM.role==='engineer' && memberLight(workspacePath());
  const reply=command('suites/note',sync?{...data,syncNote:true}:data);
  const patch=reply?.noteSync;
  if(!sync || !patch || patch.before!==known || patch.id!==data.suiteId || patch.version!==data.version ||
     typeof patch.remarkUpdatedAt!=='string' || !Number.isFinite(Date.parse(patch.remarkUpdatedAt)) ||
     !Number.isSafeInteger(reply.revision) || reply.revision!==server.revision+1 ||
     typeof patch.after!=='string' || !/^[0-9a-f]{64}$/.test(patch.after) || patch.after===known)return true;
  const suites=server.workspace.suites.slice();
  const i=suites.findIndex(s=>s.id===patch.id && s.version===patch.version);
  if(i<0)return true;
  suites[i]={...suites[i],remark:data.remark,remarkUpdatedAt:patch.remarkUpdatedAt};
  const candidate={...server,revision:reply.revision,workspace:{...server.workspace,suites}};
  return rememberTag(candidate,workspacePath(),patch.after);
 }
 function reconcile(candidate){
  // The GET still authorizes the reader. A later edit, lock change or restore
  // invalidates the candidate and the server sends its complete response.
  server=request('GET',null,workspacePath(),candidate);
  const saved=migrate8(localCopy());
  Object.assign(DB,saved);
  DB.configCatalogBindings=saved.configCatalogBindings||{};
  observe(DB);
  lcStoredRaw=JSON.stringify(DB);
  updateHistory();
 }
 function readDraft(){
  if(named)return memoryDraft?copy(memoryDraft):null;
  try{return JSON.parse(drafts().getItem(draftKey)||'null');}catch{return null;}
 }
 function saveDraft(draft){
  if(guest)return false;
  if(named){memoryDraft=draft?copy(draft):null;return true;}
  try{drafts().setItem(draftKey,JSON.stringify(draft??null));return true;}catch{return false;}
 }
 function localCopy(){
  const data=copy(server.workspace);
  data.draft=guest?null:readDraft();
  return data;
 }
 function load(){
  try{
   server=request('GET',null,named&&new URL(location.href).searchParams.get('view')!=='caseCompare'?'/api/workspace?projection=light':'/api/workspace');
   if(!server.workspace || !keys.every(key=>Array.isArray(server.workspace[key])))throw Error('工作区数据不完整');
   return localCopy();
  }
  catch(error){
   const content=document.getElementById('content');
   if(content)content.textContent='无法读取共享工作区，请检查服务后刷新。'+error.message;
   return null;
  }
 }
 function refresh(comparison=false){
  const upgrade=comparison==='dual' && canValidateMemberSnapshot() && memberTags.has(server);
  const path=upgrade?'/api/workspace?projection=dual':comparison?'/api/workspace':workspacePath();
  const next=request('GET',null,path,server);
  if(next.revision===server.revision){server=next;return null;}
  server=next;
  return localCopy();
 }
 function observe(state){if(!guest)prepared=copy(state);}
 function save(state){
  if(guest)throw Error('游客账号仅可浏览');
  if(named){
   const saved=window.labTeamWork.save(state,prepared);
   saveDraft(state.draft);
   if(saved)reconcile(saved===true?null:saved);
   else observe(state);
   return;
  }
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
   // Keep the authoritative timestamp and actor across subsequent admin saves.
   if(mode==='admin' && (server.workspace.fixedPressureCatalog || server.workspace.workloadCatalog))state.audit=copy(server.workspace.audit);
  }
  observe(state);
  saveDraft(state.draft);
 }
 function changeCatalog(change){
  const latest=request('GET',null,workspacePath());
  if(!same(latest.workspace.configCatalog,server.workspace.configCatalog)){
   throw Error('配置目录已在另一管理页面更新。请关闭编辑并从菜单重新打开配置管理后重试。');
  }
  server=latest;
  server=request('POST',{...change,revision:server.revision},'/api/config-catalog');
  if(named)server=request('GET',null,workspacePath());
  return localCopy();
 }
 function backup(){
  return copy((api?request('POST',{},'/api/backup'):request('GET')).workspace);
 }
 function restore(workspace){
  server=request('PUT',{revision:server.revision,workspace,restore:true});
  return localCopy();
 }
 function baseline(command){
  const reply=request('POST',command,'/api/baselines');
  if(command.action==='commit'){server=named?request('GET'):reply;return {...reply,workspace:localCopy()};}
  return reply;
 }
 function isLocked(id){return (publicEntry||named)&&(server?.lockedSuites||[]).includes(id);}
 function sceneAdvice(change){
  if(!mode)return null;
  if(change&&mode!=='local')throw Error('仅授权发布工作台可以更新建议并发。');
  return request(change?'POST':'GET',change,'/api/scene-advice');
 }
 function sceneLimits(change){
  if(!mode)return null;
  if(change&&mode!=='local')throw Error('仅授权发布工作台可以更新公网门限。');
  return request(change?'POST':'GET',change,'/api/scene-limits');
 }
 return {mode,publicEntry,guest,named,command,saveNote,reconcile,snapshotToken,canValidateMemberSnapshot,confirmMemberSnapshot,
  actors:id=>server?.workActors?.[id]||{},fingerprint:id=>server?.workFingerprints?.[id],get sceneSummaryOnly(){return sceneSummaryOnly;},load,refresh,observe,save,saveDraft,isLocked,changeCatalog,backup,restore,baseline,sceneLimits,sceneAdvice,
  sceneReference:id=>server?.sceneRefs?.[id],
  loadAsync, sceneLimitsAsync:signal=>readAsync('/api/scene-limits',signal),sceneAdviceAsync:signal=>readAsync('/api/scene-advice',signal),
  restoreEpoch:()=>server?.workCapabilities?.restoreEpoch,
  revision:()=>server?.revision, comparison:()=>server?.dualPath};
})();
