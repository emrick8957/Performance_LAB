// Keep the server's initial route selected while legacy modules register their renderers.
let labStarting = true;
function labSelectNav(view) {
  if (labStarting) return;
  for (const item of document.querySelectorAll('.side button.nav')) {
    const selected = (item.dataset.view || item.dataset.key) === view;
    item.classList.toggle('active', selected);
    if (selected) item.setAttribute('aria-current', 'page');
    else item.removeAttribute('aria-current');
  }
}

let labInitialWorkspace = null;
function labFinishBoot(workspace) {
 labInitialWorkspace=workspace;
 if (!LAB_SHARED.mode || labInitialWorkspace) {
  // Classic scripts must share the original global scope and run in document order.
  const business = document.getElementById('lab-business');
  for (const source of business.content.querySelectorAll('script')) {
    const script = document.createElement('script');
    if (source.type) script.type = source.type;
    if (source.id) script.id = source.id;
    script.textContent = source.textContent;
    document.body.append(script);
  }
  business.remove();
  // Render only after the route, table wrappers and role controls are registered.
  render();
  labStarting = false;
  const selectedView = S.view === 'caseCompare' ? 'compare' : S.view;
  labSelectNav(LC_ADMIN ? lcAdminTab : selectedView);
  labInitialWorkspace = null;
  window.labReady=true;
} else {
  document.getElementById('content').setAttribute('role', 'alert');
  for (const button of document.querySelectorAll('.side button, .topright button')) {
    button.disabled = true;
  }
}

}
// Start the one authenticated read as soon as the shell is present. The
// remaining HTML can arrive before or after it. Never run a partial template.
let labPendingBoot = null;
if (LAB_SHARED.mode && LAB_SHARED.named) {
  const content = document.getElementById('content');
  content.innerHTML = '<section class="panel empty" role="status" aria-live="polite">正在加载工作区…</section>';
  const controls = [...document.querySelectorAll('.side button,.topright button')].filter(b => !b.disabled);
  controls.forEach(b => b.disabled = true);
  labPendingBoot = {content, controls, read: LAB_SHARED.loadAsync()};
}

// Called after the complete business template and its styles have been parsed.
function labStartWorkbench() {
  if (!LAB_SHARED.mode || !LAB_SHARED.named) return labFinishBoot(LAB_SHARED.mode ? LAB_SHARED.load() : null);
  if (!labPendingBoot) return;
  const {content, controls, read} = labPendingBoot;
  labPendingBoot = null;
  return read.then(workspace => {
    if (!content.isConnected || !document.getElementById('lab-business')) return;
    if (workspace) controls.forEach(b => b.disabled = false);
    labFinishBoot(workspace);
  });
}
