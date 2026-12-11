// V1.0.9: approved R3 navigation and presentation; never initialize from preview data.
const MANAGED107={config:'配置管理',workloads:'基础负载库',matrix:'双路径补测工作台',rules:'执行规范与 Profile',review:'原型评审与数据说明'};
function isManaged107(v){return Object.prototype.hasOwnProperty.call(MANAGED107,v);}
function url107(admin,view,extra={}){const q=new URLSearchParams({view,...extra});return (admin?'admin.html':normalEntry107())+'?'+q;}
function normalEntry107(){return document.body.dataset.normalUrl || 'index.html';}
function navigate107(admin,view,extra={}){location.assign(url107(admin,view,extra));}
const go107Before=go;
go=function(v){
 if(['multimodal','prediction'].includes(v))v='overview';
 if(isManaged107(v)){
  if(LAB_SHARED.publicEntry){toast('此入口仅在本机管理员工作台可用');return;}
  if(!LC_ADMIN){navigate107(true,v,v==='matrix'&&S.q?{case:S.q}:{});return;}
  lcAdminTab=v;S.view=v;lcSelected.clear();ui104Reset=true;render();window.scrollTo(0,0);return;
 }
 if(LC_ADMIN){navigate107(false,['overview','cases','design','suites','results','history','compare','performanceAnalysis','versions','hardware','features','caseCompare'].includes(v)?v:'overview',v==='caseCompare'?{model:S.compareModel,case:S.compareCase}:{});return;}
 if(v==='design'&&!DB.draft&&!edit105)saveDraft();
 if (v!==S.view && (v==='performanceAnalysis' || S.view==='performanceAnalysis')) {
  const target=new URL(location.href);
  target.searchParams.set('view',v);
  if (S.view!=='performanceAnalysis') {
   const current=new URL(location.href);current.searchParams.set('view',S.view);
   history.replaceState(history.state,'',current);
  }
  location.assign(target);return;
 }
 go107Before(v);
};
const shell107Before=lcAdminShell;
lcAdminShell=function(){
 shell107Before();const side=document.querySelector('.side'),foot=side.querySelector('.sidefoot');
 foot.insertAdjacentHTML('beforebegin',labMenuGroups(LAB_NAVIGATION.adminManaged,([k,t,icon])=>'<button class="nav '+(lcAdminTab===k?'active':'')+'" data-lc="admin-tab" data-key="'+labNavEsc(k)+'">'+labNavIcon(icon)+labNavEsc(t)+'</button>'));
 foot.innerHTML='V1.1.2 · 管理员控制台<br>'+(LAB_SHARED.mode?'仅本机回环入口':'仅本地前端隔离，未实现身份认证')+'<br><a class="entry107" href="'+esc(normalEntry107())+'">返回正常工作台 ↗</a>';
 document.querySelector('.topright').innerHTML='<span>'+(LAB_SHARED.mode?'本机管理员控制台':'本地管理员入口（未鉴权）')+'</span><a class="entry107" href="'+esc(normalEntry107())+'">正常工作台 ↗</a>';
};
const adminRender107Before=lcAdminRender;
lcAdminRender=function(){
 if(!isManaged107(lcAdminTab)){S.view='overview';adminRender107Before();return;}
 S.view=lcAdminTab;lcAdminShell();$('crumb').textContent='管理员控制台 / '+MANAGED107[lcAdminTab];
 const f={config:renderConfigAdmin,workloads:renderWorkloadAdmin,matrix:renderMatrix6,rules:renderRules,review:renderReview6};$('content').innerHTML=f[lcAdminTab]();
 if(lcAdminTab==='review'){const d=$('content').querySelector('.desc');if(d)d.textContent='数据来源、执行边界、评审记录及工作区备份与恢复。';$('content').insertAdjacentHTML('beforeend',section('历史 CONF 前缀证据','<div class="field"><label for="archived-prefix-conf">选择与历史测试套同版本的完整配置包（ZIP）</label><input id="archived-prefix-conf" type="file" accept=".zip"></div>'));}
};
const render107Before=render;
render=function(){render107Before();if(!LC_ADMIN){for(const b of document.querySelectorAll('#content [data-action="case-to-matrix"],#content [data-view="matrix"],#drawerbody [data-action="case-to-matrix"],#drawerfoot [data-action="case-to-matrix"]'))b.textContent='管理员控制台 · 查看补测';}};
const matrix107Before=designFromMatrix;
designFromMatrix=function(rows){
 if(!LC_ADMIN)return matrix107Before(rows);
 if(!rows.length){toast('请选择评价点');return;}
 const models=[...new Set(rows.map(r=>r['模型']))];if(models.length!==1){toast('一个测试套绑定一个模型，请先按模型筛选后再选择');return;}
 const picked=[...new Set(rows.map(r=>r['Case ID']))];
 if(document.body.dataset.normalUrl){
  navigate107(false,'design',{matrixModel:models[0],matrixCases:picked.join(',')});
  return;
 }
 if(DB.draft&&!confirm('将所选补测用例写入新建测试套草稿？当前未完成草稿将被替换。'))return;
 try{lcTransaction(()=>{W=historicalDesignDraft(models[0],picked);DB.draft=clone(W);});closeDrawer();navigate107(false,'design');}catch(e){toast('补测跳转失败：'+e.message);}
};
// Restore and backup now belong to the administrator review page; no implicit draft changes on export.
document.addEventListener('click',e=>{
 const el=e.target.closest('button[data-v6="backup"]');if(el&&LC_ADMIN){e.preventDefault();e.stopImmediatePropagation();exportWorkspaceBackup();return;}
 if(e.target.closest('[data-release-all]')){Object.keys(B7.h).forEach(k=>B7.h[k]='');B7.applied={...B7.h};B7.sort='';B7.page=1;go('history');}
},true);
// Explicit restore is an atomic administrator action, fails closed if local storage is unavailable.
function exportWorkspaceBackup(){
 try{
  const workspace=LAB_SHARED.mode==='admin' ? LAB_SHARED.backup() : DB;
  download('Performance_LAB_V1.1.2_工作区备份.json',JSON.stringify(workspace,null,2),'application/json');
 }catch(error){toast('备份失败：'+error.message);}
}

restoreWorkspace=function(file){
 if(!file)return;
 if(!LC_ADMIN){toast('请在管理员控制台恢复工作区');return;}
 file.text().then(async text=>{
  const data=JSON.parse(text);
  if(data?.version!==6||!Array.isArray(data.suites)||!Array.isArray(data.results)||!Number.isSafeInteger(data.seq)||data.seq<0
     ||!data.suites.every(s=>s&&s.id&&validPath(s.route)&&s.profile&&Array.isArray(s.rows))
     ||!data.results.every(r=>r&&r.id&&data.suites.some(s=>s.id===r.suiteId)&&r.values))throw Error('备份结构无效');
  validateWorkloadCatalog(data.workloadCatalog);
  validateConfigBackup(data);
  if(!confirm('确认用所选备份替换当前工作区？请先备份当前数据。'))return;
  if(LAB_SHARED.mode==='admin'){
   if(!lcFresh())throw Error('共享工作区已更新，请确认后重试');
   lcSync(JSON.stringify(LAB_SHARED.restore(data)));
   LAB_SHARED.observe(DB);
  }else{
   await baselineRestoreOffline(data);
  }
  selectedSuite='';resultSelected.clear();importStage=null;closeDrawer();render();
  toast('工作区已恢复');
 }).catch(error=>toast('恢复失败：'+error.message));
};

function receiveMatrixDraft107(params){
 if(LAB_SHARED.mode!=='local'||!params.has('matrixModel'))return;
 const model=params.get('matrixModel');
 const ids=[...new Set((params.get('matrixCases')||'').split(','))];
 const cleanUrl=new URL(location.href);
 cleanUrl.searchParams.delete('matrixModel');
 cleanUrl.searchParams.delete('matrixCases');
 window.history.replaceState(null,'',cleanUrl);
 if(!HISTORICAL_MODELS.includes(model)||!ids.length||!ids.every(id=>catalogCase(id))){
  toast('补测参数无效，请从管理员控制台重新选择');return;
 }
 if(DB.draft&&!confirm('将所选补测用例写入新建测试套草稿？当前未完成草稿将被替换。'))return;
 W=historicalDesignDraft(model,ids);saveDraft();
}
// Route only to approved pages, using safe URL-encoded parameters. Actual page role is immutable.
function applyRoute107(search){const params107=new URLSearchParams(search),view107=params107.get('view');
if(LAB_SHARED.guest&&view107==='design'){S.view='overview';return;}
if(LC_ADMIN){if(isManaged107(view107)||['published','suites','trash','audit'].includes(view107))lcAdminTab=view107;if(lcAdminTab==='matrix'&&params107.has('case'))S.q=params107.get('case');}
else if(['overview','cases','design','suites','results','history','compare','performanceAnalysis','versions','hardware','features','caseCompare'].includes(view107)){S.view=view107;if(view107==='design'){receiveMatrixDraft107(params107);if(!DB.draft)saveDraft();}if(view107==='caseCompare'){if(params107.has('model'))S.compareModel=params107.get('model');if(catalogCase(params107.get('case')))S.compareCase=params107.get('case');}}
}
applyRoute107(location.search);
// Avoid leaving an uncommitted revision silently through the separate admin link.
document.addEventListener('click',e=>{const a=e.target.closest('a.entry107,a[data-ops-link]');if(a&&typeof edit105!=='undefined'&&edit105){if(!confirm('放弃未保存的测试套修改并切换工作台？'))e.preventDefault();else abandonEdit105();}},true);
render();
