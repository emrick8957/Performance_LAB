// The shared entry reuses the synchronous commit boundary of the existing workbench.
const LAB_SHARED = (() => {
 const mode=document.body.dataset.sharedLab||'', publicEntry=mode==='public';
 const draftKey='performance-lab-batch12-draft';
 const keys=['suites','results','imports'];
 let server=null, prepared=null;
 const copy=value=>JSON.parse(JSON.stringify(value));
 const same=(a,b)=>JSON.stringify(a)===JSON.stringify(b);
 function request(method,payload){
  const xhr=new XMLHttpRequest();
  xhr.open(method,'/api/workspace',false);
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
  try{localStorage.setItem(draftKey,JSON.stringify(draft??null));}catch{}
 }
 function localCopy(){
  const data=copy(server.workspace);
  data.draft=readDraft();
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
  if(next.revision===server.revision)return null;
  server=next;
  return localCopy();
 }
 function observe(state){prepared=copy(state);}
 function save(state){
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
  if(publicEntry){
   if(!same(state.baselineReleases||[],prepared?.baselineReleases||[]))throw Error('发布须在本机工作台完成');
  }
  if(!same(outgoing,server.workspace)){
   server=request('PUT',{revision:server.revision,workspace:outgoing});
  }
  observe(state);
  saveDraft(state.draft);
 }
 function isLocked(id){return publicEntry&&(server?.lockedSuites||[]).includes(id);}
 if(publicEntry){
  for(const element of document.querySelectorAll('a[href="admin.html"],button[data-view="review"]'))element.remove();
  document.querySelector('.tiny-dot')?.parentElement.replaceChildren('共享工作区');
 }
 return {mode,publicEntry,load,refresh,observe,save,saveDraft,isLocked};
})();