'use strict';
const $ = id => document.getElementById(id);
const esc = x => String(x ?? '').replace(/[&<>"']/g,c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const opt = (value,label=value) => '<option value="'+esc(value)+'">'+esc(label)+'</option>';
const btn = (id,label,primary=false) => '<button type="button" id="'+id+'" class="'+(primary?'primary':'')+'">'+label+'</button>';
const labUrl = document.body.dataset.normalUrl || '/index.html';
let session;
async function api(path,data,signal) {
  const raw = data instanceof File;
  const init = {method:data===undefined?'GET':'POST',cache:'no-store',credentials:'same-origin',signal};
  if (data!==undefined) {
    init.headers={'Content-Type':raw?'application/octet-stream':'application/json','X-Ops-CSRF':session?.csrf||''};
    init.body=raw?data:JSON.stringify(data);
  }
  const response=await fetch('/api/ops/'+path,init);
  const result=await response.json();
  if (!response.ok) { const error=new Error(result.error||String(response.status));error.status=response.status;throw error; }
  return result;
}
function notice(msg=''){ $('notice').textContent=msg; }
function on(id,handler,type='click') { $(id).addEventListener(type, async e=>{try{await handler(e);}catch(error){if(error.name!=='AbortError')notice(error.message);}}); }
function detail(title,html){$('detailTitle').textContent=title;$('detail').innerHTML=html;if(!$('dialog').open)$('dialog').showModal();}
function table(headers,rows){return '<div class="tablewrap"><table><thead><tr>'+headers.map(h=>'<th>'+esc(h)+'</th>').join('')+'</tr></thead><tbody>'+rows.map(row=>'<tr>'+row.map(x=>'<td>'+x+'</td>').join('')+'</tr>').join('')+'</tbody></table></div>';}
function nav(groups,title,back=labUrl,admin=false){
  document.querySelector('nav.ops-nav').innerHTML=labMenuGroups(groups,([label,url,icon])=>
    '<a class="nav'+(title===label?' active':'')+'" '+(title===label?'aria-current="page" ':'')+'href="'+esc(url)+'">'+labNavIcon(icon)+esc(label)+'</a>');
  $('return').href=back;
  $('roleLabel').textContent=admin?'本机管理员控制台':session.role==='guest'?'游客 · 只读':'';
  $('return').textContent=admin?'正常工作台 ↗':'返回工作台 ↗';
  if(admin){
    document.querySelector('.brand').innerHTML='<div class="mark">A</div><div><b>Performance LAB Admin</b><small>本地数据治理</small></div>';
    document.querySelector('.sidefoot').innerHTML='V1.1.0 · 管理员控制台<br>仅本机回环入口<br><a class="entry107" href="'+esc(back)+'">返回正常工作台 ↗</a>';
  }
  $('title').textContent=title;
  $('crumb').innerHTML=(admin?'管理员控制台':'Performance LAB')+' / 智算算力运营 / <strong>'+esc(title)+'</strong>';
}
function jsonView(value){return '<pre>'+esc(JSON.stringify(value,null,2))+'</pre>';}
const sourceNames={daily:'日报源',master:'Data Master'};
const fmt=value=>value==null?'—':typeof value==='number'?String(Number(value.toPrecision(10))):String(value);
function addDays(day,n){const dt=new Date(day+'T00:00:00Z');dt.setUTCDate(dt.getUTCDate()+n);return dt.toISOString().slice(0,10);}
async function boot(start){try{session=await api('session');await start();}catch(error){notice(error.message);}}
