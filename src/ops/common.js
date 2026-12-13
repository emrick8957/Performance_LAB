'use strict';
const $ = id => document.getElementById(id);
const esc = x => String(x ?? '').replace(/[&<>"']/g,c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const opt = (value,label=value) => '<option value="'+esc(value)+'">'+esc(label)+'</option>';
const btn = (id,label,primary=false) => '<button type="button" id="'+id+'" class="'+(primary?'primary':'')+'">'+label+'</button>';
const labUrl = document.body.dataset.normalUrl || '/index.html';
let session={role:document.body.dataset.opsRole};
async function api(path,data,signal) {
  const raw = data instanceof File;
  const init = {method:data===undefined?'GET':'POST',cache:'no-store',credentials:'same-origin',signal};
  if (data!==undefined) {
    init.headers={'Content-Type':raw?'application/octet-stream':'application/json','X-Ops-CSRF':session?.csrf||''};
    init.body=raw?data:JSON.stringify(data);
  }
  const reading=data===undefined||['query','visibility','lineage','export'].includes(path);
  const failure=reading?'暂时无法获取数据，请检查连接后重试。':'无法确认操作结果，请先查看最新记录，避免重复提交。';
  let response,result;
  try {
    response=await fetch('/api/ops/'+path,init);
    result=await response.json();
  } catch(error) {
    if(error.name==='AbortError')throw error;
    throw Object.assign(Error(failure),{status:response?.status});
  }
  if(!response.ok || !result || typeof result!=='object' ||
      (path==='visibility' && typeof result.stale!=='boolean') ||
      (path==='query' && (!Array.isArray(result.result)||!result.snapshot))) {
    const fallback=[401,403].includes(response.status)?'当前账号无权访问，请核对登录身份。':failure;
    const message=result?.code&&result?.requestId?result.error+'（查询号 '+result.requestId+'）':fallback;
    throw Object.assign(Error(message),{status:response.status,code:result?.code});
  }
  return result;
}
function notice(msg=''){ $('notice').textContent=msg; }
function on(id,handler,type='click') { $(id).addEventListener(type, async e=>{try{await handler(e);}catch(error){if(error.name!=='AbortError')notice(error instanceof SyntaxError?'内容格式有误，请检查文件或高级编辑中的 JSON。':error.message);}}); }
function detail(title,html){$('detailTitle').textContent=title;$('detail').innerHTML=html;if(!$('dialog').open)$('dialog').showModal();}
function table(headers,rows){return '<div class="tablewrap"><table><thead><tr>'+headers.map(h=>'<th>'+esc(h)+'</th>').join('')+'</tr></thead><tbody>'+rows.map(row=>'<tr>'+row.map(x=>'<td>'+x+'</td>').join('')+'</tr>').join('')+'</tbody></table></div>';}
function nav(groups,title,back=labUrl,admin=false){
  document.querySelector('nav.ops-nav').innerHTML=labMenuGroups(groups,([label,url,icon])=>
    '<a class="nav'+(title===label?' active':'')+'" '+(title===label?'aria-current="page" ':'')+'href="'+esc(url)+'">'+labNavIcon(icon)+esc(label)+'</a>');
  const actions=document.querySelector('.topright');
  const root=admin?'<a href="/admin.html">管理员控制台</a>':'<a href="'+esc(back)+'" aria-label="返回正常工作台">Performance LAB</a>';
  if(admin){
    actions.innerHTML='<span>本机管理员控制台</span><a class="entry107" href="'+esc(back)+'">正常工作台 ↗</a>';
    document.querySelector('.brand').innerHTML='<div class="mark">A</div><div><b>Performance LAB Admin</b><small>本地数据治理</small></div>';
    document.querySelector('.sidefoot').innerHTML='V1.1.5 · 管理员控制台<br>仅本机回环入口<br><a class="entry107" href="'+esc(back)+'">返回正常工作台 ↗</a>';
  }else if(session.role==='local'){
    actions.innerHTML='<button type="button">系统说明与数据管理</button><a class="entry107" href="/admin.html">管理员控制台 ↗</a>';
    actions.querySelector('button').onclick=()=>location.assign('/admin.html?view=review');
  }else{
    actions.innerHTML=session.role==='guest'?'<span>游客 · 只读</span>':'';
  }
  $('title').textContent=title;
  $('crumb').innerHTML=root+' / 智算算力运营 / <strong>'+esc(title)+'</strong>';
}
function jsonView(value){return '<pre>'+esc(JSON.stringify(value,null,2))+'</pre>';}
const sourceNames={daily:'日报源',master:'Data Master'};
const fmt=value=>value==null?'—':typeof value==='number'?String(Number(value.toPrecision(10))):String(value);
function addDays(day,n){const dt=new Date(day+'T00:00:00Z');dt.setUTCDate(dt.getUTCDate()+n);return dt.toISOString().slice(0,10);}
async function boot(start){try{session=await api('session');await start();}catch(error){notice(error.message);}}
