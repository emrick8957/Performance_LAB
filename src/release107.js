// V1.0.9: approved R3 navigation and presentation; never initialize from preview data.
const MANAGED107={config:'配置管理',workloads:'基础负载库',matrix:'双路径补测工作台',rules:'执行规范与 Profile',review:'系统说明与数据管理'};
function isManaged107(v){return Object.prototype.hasOwnProperty.call(MANAGED107,v);}
function url107(admin,view,extra={}){const q=new URLSearchParams({view,...extra});return (admin?'admin.html':normalEntry107())+'?'+q;}
function normalEntry107(){return document.body.dataset.normalUrl || 'index.html';}
function navigate107(admin,view,extra={}){location.assign(url107(admin,view,extra));}
const go107Before=go;
const analysisViews107=['performanceAnalysis','scenarioSelection'];
const baselineTables107=['history','compare'];
const memberViews107=['overview',...analysisViews107];
function memberRoute107(from,to,back=false){
 if(memberViews107.includes(from)&&memberViews107.includes(to))return true;
 // Keep existing synchronous jumps (overview shortcuts, compare drill-downs).
 if(!back&&!analysisViews107.includes(from)&&!analysisViews107.includes(to))return false;
 const eligible=view=>memberViews107.includes(view)||baselineTables107.includes(view);
 return eligible(from)&&eligible(to)&&LAB_SHARED.canValidateMemberSnapshot();
}
let routeSerial107=0;
function memberContext107(state) {
 return state != null && state.id === LAB_TEAM.id && state.role === LAB_TEAM.role &&
   state.epoch === LAB_TEAM.epoch && Number.isSafeInteger(state.revision) &&
   state.restoreEpoch != null && state.restoreEpoch === LAB_SHARED.restoreEpoch();
}

async function memberView107(view,back,serial){
 const from=S.view, target=new URL(location.href);
 target.searchParams.set('view',view);
 try{
  if(view==='scenarioSelection' && typeof labLoadFeature==='function'){
   await labLoadFeature('scene');
   if(serial!==routeSerial107||S.view!==from)return;
  }
  const checkTable=baselineTables107.includes(from)||baselineTables107.includes(view);
  const snapshot=LAB_SHARED.snapshotToken();
  const [state,valid]=await Promise.all([
   LAB_TEAM.post('/api/account/view'),
   checkTable ? LAB_SHARED.confirmMemberSnapshot() : true
  ]);
  if(serial!==routeSerial107||S.view!==from)return;
  if(!memberContext107(state) || state.revision !== LAB_SHARED.revision() ||
     !valid || (checkTable && snapshot!==LAB_SHARED.snapshotToken())){
   document.body.replaceChildren();
   location.replace(target);return;
  }
  if(!back){
   const current=new URL(location.href);
   current.searchParams.set('view',from);
   history.replaceState(history.state,'',current);
   history.pushState(null,'',target);
  }
  closeDrawer();
  go107Before(view);
 }catch{
  if(serial!==routeSerial107)return;
  document.body.replaceChildren();
  location.replace(target);
 }
}
if(window.LAB_TEAM?.member){
 window.addEventListener('pagehide',()=>{routeSerial107++;});
 window.addEventListener('popstate',()=>{
  const next=new URL(location.href).searchParams.get('view')||'overview';
  if(memberRoute107(S.view,next,true))
   return memberView107(next,true,++routeSerial107);
  routeSerial107++;
  location.reload();
 });
}
function baselineView107(v){return v==='hardware'?'versions':v;}
go=function(v){
 v=baselineView107(v);
 const serial=++routeSerial107;
 if(window.LAB_TEAM?.member&&v!==S.view&&memberRoute107(S.view,v))
  return memberView107(v,false,serial);
 if(['multimodal','prediction'].includes(v))v='overview';
 if(isManaged107(v)){
  if(LAB_SHARED.publicEntry){toast('此入口仅在本机管理员工作台可用');return;}
  if(!LC_ADMIN){navigate107(true,v,v==='matrix'&&S.q?{case:S.q}:{});return;}
  lcAdminTab=v;S.view=v;lcSelected.clear();ui104Reset=true;render();window.scrollTo(0,0);return;
 }
 if(LC_ADMIN){navigate107(false,['overview','scenarioSelection','cases','design','suites','results','history','compare','performanceAnalysis','versions','features','caseCompare','heatmap'].includes(v)?v:'overview',v==='caseCompare'?{model:S.compareModel,case:S.compareCase}:{});return;}
 if(v==='design'&&!DB.draft&&!edit105)saveDraft();
 if (v!==S.view && (analysisViews107.includes(v) || analysisViews107.includes(S.view))) {
  const target=new URL(location.href);
  target.searchParams.set('view',v);
  if (!analysisViews107.includes(S.view)) {
   const current=new URL(location.href);current.searchParams.set('view',S.view);
   history.replaceState(history.state,'',current);
  }
  location.assign(target);return;
 }
 go107Before(v);
};
const adminRender107Before=lcAdminRender;
lcAdminRender=function(){
 if(!isManaged107(lcAdminTab)){S.view='overview';adminRender107Before();return;}
 S.view=lcAdminTab;lcAdminShell();$('crumb').textContent='管理员控制台 / '+MANAGED107[lcAdminTab];
 const f={config:renderConfigAdmin,workloads:renderWorkloadAdmin,matrix:renderMatrix6,rules:renderRules,review:renderReview6};$('content').innerHTML=f[lcAdminTab]();
 if(lcAdminTab==='review'){$('content').insertAdjacentHTML('beforeend',section('历史结果迁移',`<div class="panelbody"><p class="muted">仅用于迁移安装包内已核验的 C03/C11 历史证据；不会直接新增 Run 或发布基线。</p>${lcButton('核对历史证据与重建测试套','legacy-reconstruct-preview')}</div>`));const d=$('content').querySelector('.desc');if(d)d.textContent='查看数据来源和指标定义，备份或恢复当前工作区。';$('content').insertAdjacentHTML('beforeend',section('历史 CONF 前缀证据','<div class="field"><label for="archived-prefix-conf">选择与历史测试套同版本的完整配置包（ZIP）</label><input id="archived-prefix-conf" type="file" accept=".zip"></div>'));}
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
 if(DB.draft&&!confirm('用所选补测用例替换未完成的草稿？取消将保留当前草稿。'))return;
 try{lcTransaction(()=>{W=historicalDesignDraft(models[0],picked);DB.draft=clone(W);});closeDrawer();navigate107(false,'design');}catch(e){toast('补测跳转失败：'+e.message);}
};
// Restore and backup now belong to the administrator review page; no implicit draft changes on export.
document.addEventListener('click',e=>{
 const legacy=e.target.closest('button[data-lc="legacy-reconstruct-preview"]');if(legacy&&LC_ADMIN&&lcAdminTab==='review'){e.preventDefault();e.stopImmediatePropagation();reconstructHistorical();return;}
 const el=e.target.closest('button[data-v6="backup"]');if(el&&LC_ADMIN){e.preventDefault();e.stopImmediatePropagation();exportWorkspaceBackup();return;}
 if(e.target.closest('[data-release-all]')){Object.keys(B7.h).forEach(k=>B7.h[k]='');B7.applied={...B7.h};B7.sort='';B7.page=1;go('history');}
},true);
// Explicit restore is an atomic administrator action, fails closed if local storage is unavailable.
function exportWorkspaceBackup(){
 try{
  const workspace=LAB_SHARED.mode==='admin' ? LAB_SHARED.backup() : DB;
  download('Performance_LAB_V1.2.5_工作区备份.json',JSON.stringify(workspace,null,2),'application/json');
 }catch(error){toast(error.code==='STEP_UP_REQUIRED'||error.code==='SESSION_REQUIRED'?error.message:'未能生成备份。请检查连接后重新下载。');}
}

restoreWorkspace=function(file){
 if(!file)return;
 if(!LC_ADMIN){toast('请在管理员控制台恢复工作区');return;}
 file.text().then(async text=>{
  let data;
  try{data=JSON.parse(text);}catch{throw Error('无法读取备份。请使用完整的工作区 JSON 备份文件。');}
  if(data?.version!==6||!Array.isArray(data.suites)||!Array.isArray(data.results)||!Number.isSafeInteger(data.seq)||data.seq<0
     ||!data.suites.every(s=>s&&s.id&&validPath(s.route)&&s.profile&&Array.isArray(s.rows))
     ||!data.results.every(r=>r&&r.id&&data.suites.some(s=>s.id===r.suiteId)&&r.values))throw Error('备份结构无效');
  validateWorkloadCatalog(data.workloadCatalog);
  wlValidateRestore(data);
  pressureIndex(data);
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
 if(DB.draft&&!confirm('用所选补测用例替换未完成的草稿？取消将保留当前草稿。'))return;
 W=historicalDesignDraft(model,ids);saveDraft();
}
// Route only to approved pages, using safe URL-encoded parameters. Actual page role is immutable.
function applyRoute107(search){const params107=new URLSearchParams(search),view107=baselineView107(params107.get('view'));
if(LAB_SHARED.guest&&view107==='design'){S.view='overview';return;}
if(LC_ADMIN){if(isManaged107(view107)||['published','suites','trash','audit'].includes(view107))lcAdminTab=view107;if(lcAdminTab==='matrix'&&params107.has('case'))S.q=params107.get('case');}
else if(['overview','scenarioSelection','cases','design','suites','results','history','compare','performanceAnalysis','versions','features','caseCompare','heatmap'].includes(view107)){S.view=view107;if(view107==='design'){receiveMatrixDraft107(params107);if(!DB.draft)saveDraft();}if(view107==='caseCompare'){if(params107.has('model'))S.compareModel=params107.get('model');if(catalogCase(params107.get('case')))S.compareCase=params107.get('case');}}
}
applyRoute107(location.search);
// Avoid leaving an uncommitted revision silently through the separate admin link.
document.addEventListener('click',e=>{const a=e.target.closest('a.entry107');if(a&&typeof edit105!=='undefined'&&edit105){if(!confirm('放弃未保存的测试套修改并切换工作台？'))e.preventDefault();else abandonEdit105();}},true);
