// Shared navigation catalog. Only the role-specific subset is embedded in OPS documents.
const LAB_NAVIGATION=JSON.parse(document.getElementById('lab-navigation').textContent);
const labNavEsc=value=>String(value??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
function labNavIcon(icon){return icon?'<span class="navico" aria-hidden="true">'+labNavEsc(icon)+'</span>':'';}
function labMenuGroups(groups,renderItem){
  return groups.map(([name,items])=>'<div class="navgroup">'+labNavEsc(name)+'</div>'+items.map(renderItem).join('')).join('');
}
