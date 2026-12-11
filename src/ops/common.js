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
function detail(title,html){$('detail').innerHTML='<h2>'+esc(title)+'</h2>'+html;if(!$('dialog').open)$('dialog').showModal();}
function table(headers,rows){return '<div class="scroll"><table><thead><tr>'+headers.map(h=>'<th>'+esc(h)+'</th>').join('')+'</tr></thead><tbody>'+rows.map(row=>'<tr>'+row.map(x=>'<td>'+x+'</td>').join('')+'</tr>').join('')+'</tbody></table></div>';}
function nav(groups,title,back=labUrl){document.querySelector('nav').innerHTML=groups.map(([group,links])=>'<strong>'+esc(group)+'</strong>'+links.map(([label,url])=>'<a '+(title===label?'aria-current="page" ':'')+'href="'+esc(url)+'">'+esc(label)+'</a>').join('')).join('');$('return').href=back;$('title').textContent=title;$('crumb').textContent='Performance LAB　/　智算算力运营　/　'+title;}
function jsonView(value){return '<pre>'+esc(JSON.stringify(value,null,2))+'</pre>';}
const sourceNames={daily:'日报源',master:'Data Master'};
const fmt=value=>value==null?'—':typeof value==='number'?String(Number(value.toPrecision(10))):String(value);
function addDays(day,n){const dt=new Date(day+'T00:00:00Z');dt.setUTCDate(dt.getUTCDate()+n);return dt.toISOString().slice(0,10);}
async function boot(start){try{session=await api('session');await start();}catch(error){notice(error.message);}}
