if(document.body.hasAttribute('data-ops-enabled')){
  function addOpsNavigation(){
    const side=document.querySelector('.side'),foot=side?.querySelector('.sidefoot');
    if(!foot || side.querySelector('[data-ops-link]'))return;
    const groups=LC_ADMIN?LAB_NAVIGATION.opsAdmin:LAB_NAVIGATION.opsNormal;
    foot.insertAdjacentHTML('beforebegin',labMenuGroups(groups,([url,label,icon])=>
      '<a class="nav" data-ops-link href="'+labNavEsc(url)+'">'+labNavIcon(icon)+labNavEsc(label)+'</a>'));
  }
  const originalOpsAdminShell=lcAdminShell;
  lcAdminShell=function(){originalOpsAdminShell();addOpsNavigation();};
  addOpsNavigation();
}
