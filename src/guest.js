if (LAB_SHARED.guest) {
  const views = new Set(['overview', 'scenarioSelection', 'cases', 'suites', 'results', 'resultDetail', 'history', 'compare', 'performanceAnalysis',
    'versions', 'hardware', 'features', 'caseCompare', 'heatmap']);
  const readingActions = {
    action: ['case-detail', 'close-drawer', 'compare-row', 'history-detail',
      'summary-query', 'workload-filter'],
    v6: ['all-perf', 'back-results', 'close6', 'goto-results', 'goto-suite', 'h-next',
      'h-prev', 'history-reset', 'import-log', 'open-suite', 'run6', 'scan-open',
      'suite-snapshot', 'summary6', 'toggle-cols'],
    b7: ['case-compare', 'goto-compare', 'compare-reset', 'config', 'detail', 'feature', 'jump', 'reset', 'sort', 'unpick'],
  };
  const readingFields = '[data-load-toggle],[data-search],[data-filter],'+
    '[data-b7sel],[data-b7input],[data-b7check],[data-b7zoom],'+
    '[data-b7accordion],[data-b7menu],[data-release-all],[data-t108-clear],[data-t108-widthreset]';
  const controls = 'button,input,select,textarea,a[href]';

  function keepReadingControl(element) {
    if (LAB_SHARED.named) {
      if (element.closest('[data-team-ui],.ai-zone,.ai-drawer,.ai-panel,[data-ai-ui]') ||
          element.matches('.ai-check,[data-ai],[data-ai-pick],[data-team-audit],[data-rev105="history"],[data-rev105="show-rev"]')) return true;
      if (element.matches('.side [data-view="design"]') && window.LAB_TEAM?.role==='analyst') {
        element.disabled=true;
        return true;
      }
    }
    const {view} = element.dataset;
    if (view) return views.has(view);
    if (v7PageButton(element)) return true;
    if (element.matches('[data-heat-open]')) return true;
    if (element.closest('#bh-root') && element.matches('button,input,select') &&
        !element.matches('[data-hm="export"],[data-hm="png"]')) return true;
    if (element.closest(".pa-workbench,#drawerbody .pa-read") && element.hasAttribute("data-pa-read")) return true;
    if (element.matches('.rc-box [data-rc],.rc-report [data-rc-pick],.rc-report [data-rc-clear],.rc-report [data-rc-remove],.rc-popup input,.rc-popup button')) return true;
    if (element.matches('.b7table[data-compare-metric] [data-b7-heading]')) return true;
    if (element.matches(readingFields)) return true;
    if (element.matches('[data-t108-filter]') && element.closest('table[data-t108-compact]')) return true;
    if (element.matches('[data-t108-remove]') && element.closest('.t108-compact')) return true;
    if (element.matches('#case-points [data-t108-point-recovery],#t108-recover-load,#t108-recover-rules,[data-t108-point-apply]')) return true;
    // Length filters operate on the visible projection only, including the empty-state shortcut.
    if (element.closest('.t108-length-pop,.t108-length-empty')) return true;
    if (element.closest('.b7table') && ['input','output','context','seq'].includes(element.dataset.t108Filter)) return true;
    if (element.matches('[data-t108-remove]') && element.closest('.baseline7 .t108-bar')) return true;
    if (element.closest('.dual-path-scope,.dual-panel') && element.matches('[data-dual-action],[data-dual-quick],[data-dual-size],[data-dual-work],[data-dual-run],[data-dual-metric],[data-t108-filter],[data-t108-remove]')) return true;
    return Object.entries(readingActions).some(([attribute, values]) =>
      values.includes(element.dataset[attribute]));
  }

  function removeEditingControls() {
    for (const element of document.querySelectorAll(controls)) {
      if (!keepReadingControl(element)) element.remove();
    }
  }

  const browse = go;
  go = view => browse(views.has(view) ? view : 'overview');
  if (!views.has(S.view)) go('overview');
  removeEditingControls();
  const observer = new MutationObserver(removeEditingControls);
  observer.observe(document.getElementById('content'), {childList: true, subtree: true});
  observer.observe(document.getElementById('overlay'), {childList: true, subtree: true});
}
