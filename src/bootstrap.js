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

// Only the verified member page supplies these hashes. The URL and SRI both
// pin each static fragment to this build, even across a deployment or login.
async function labFragment(hash) {
  if (!/^[a-f0-9]{64}$/.test(hash)) throw Error('Invalid workbench fragment');
  const bytes = hash.match(/../g).map(h => parseInt(h,16));
  const controller = new AbortController();
  const timeout = setTimeout(() => controller.abort(), 30000);
  try {
    const response = await fetch('/member/index.html?asset='+hash, {
      credentials:'same-origin', mode:'same-origin', redirect:'error',
      integrity:'sha256-'+btoa(String.fromCharCode(...bytes)),
      headers:{'X-LAB-Passive':'1'}, signal:controller.signal
    });
    if (response.status !== 200 || !response.headers.get('content-type')?.startsWith('text/plain')) {
      throw Error('Workbench fragment unavailable');
    }
    const template = document.createElement('template');
    template.innerHTML = await response.text();
    return template.content;
  } finally {
    clearTimeout(timeout);
  }
}

function labRunScripts(fragment) {
  for (const source of fragment.querySelectorAll('script')) {
    const script = document.createElement('script');
    if (source.type) script.type = source.type;
    if (source.id) script.id = source.id;
    script.textContent = source.textContent;
    document.body.append(script);
  }
}

// Multiple rapid visits and streamed equations share one in-flight read.
// Do not hold the downloaded markup after the scripts are registered.
const labFeatures = new Map();
function labLoadFeature(name) {
  const hash = name === 'scene' ? document.body.dataset.labScene : document.body.dataset.labMath;
  if (!hash) return;
  if (!labFeatures.has(name)) {
    const pending = labFragment(hash).then(fragment => {
      if (name === 'scene') document.body.append(fragment.querySelector('#scene-template'));
      labRunScripts(fragment);
      if (name === 'scene' ? typeof scenarioSelection === 'undefined' : !window.katex) {
        throw Error('Workbench feature unavailable');
      }
    }).catch(error => {
      labFeatures.delete(name);
      throw error;
    });
    labFeatures.set(name,pending);
  }
  return labFeatures.get(name);
}

let labInitialWorkspace = null;
function labFinishBoot(workspace, core) {
 labInitialWorkspace=workspace;
 if (!LAB_SHARED.mode || labInitialWorkspace) {
  // Classic scripts must share the original global scope and run in document order.
  const business = document.getElementById('lab-business');
  labRunScripts(business.content);
  if (core) labRunScripts(core);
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
  const workspace = LAB_SHARED.loadAsync();
  const hash = document.body?.dataset?.labCore;
  const read = hash ? Promise.all([
    workspace, labFragment(hash),
    new URL(location.href).searchParams.get('view') === 'scenarioSelection'
      ? labLoadFeature('scene') : null
  ]).catch(() => {
    content.textContent = '暂时无法加载工作台组件，请刷新页面重试。';
    return [null];
  }) : workspace.then(value => [value]);
  labPendingBoot = {content, controls, read};
}

// Called after the complete business template and its styles have been parsed.
function labStartWorkbench() {
  if (!LAB_SHARED.mode || !LAB_SHARED.named) return labFinishBoot(LAB_SHARED.mode ? LAB_SHARED.load() : null);
  if (!labPendingBoot) return;
  const {content, controls, read} = labPendingBoot;
  labPendingBoot = null;
  return read.then(([workspace, core]) => {
    if (!content.isConnected || !document.getElementById('lab-business')) return;
    if (workspace) controls.forEach(b => b.disabled = false);
    labFinishBoot(workspace, core);
  });
}
