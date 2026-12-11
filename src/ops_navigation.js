if(document.body.hasAttribute('data-ops-enabled')){
  function addOpsNavigation(){
    const side=document.querySelector('.side'),foot=side?.querySelector('.sidefoot');
    if(!foot || side.querySelector('[data-ops-link]'))return;
    const items=LC_ADMIN?[['运营报告工作台','/ops/admin?view=report'],['运营配置管理','/ops/admin?view=config']]:[['指标分析工作台','/ops/analysis']];
    const group=document.createElement('div');group.className='navgroup';group.textContent='智算算力运营';foot.before(group);
    for(const [name,url] of items){const a=document.createElement('a');a.className='nav';a.dataset.opsLink='';a.href=url;a.textContent=name;foot.before(a);}
  }
  const originalOpsAdminShell=lcAdminShell;
  lcAdminShell=function(){originalOpsAdminShell();addOpsNavigation();};
  addOpsNavigation();
}
