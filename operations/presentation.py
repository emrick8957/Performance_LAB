"""Select the installed, digest-checked v0.7.3 drawing code for the local administrator."""
def renderer(runtime):
    engine = runtime.asset("src/engine.js")
    comparison = runtime.asset("src/comparison.js")
    helpers = [line for line in engine.splitlines() if line.startswith(("const PAGE_LABEL=", "const GROUP_LABEL=", "function blockTitle("))]
    if len(helpers) != 3:
        raise ValueError("报告显示依赖不完整")
    definitions = runtime.asset("src/engine_v065.js")
    registration = next(line for line in definitions.splitlines() if "kind:'registration'" in line and "CATALOG.push" in line)
    return "\n".join(["(()=>{'use strict';let DATA;const CAT=Object.create(null),CATALOG=[];", registration, *helpers,
        comparison[comparison.index("function reviewedChange("):comparison.index("function reviewState(")],
        runtime.asset("src/layout.js"), runtime.asset("src/render.js"),
        """function reportLayout(saved,sourceHash) {
            DATA={meta:{sha256:sourceHash}};
            const report=saved.result.calculation;
            const layout=savedReportLayout(report,{presentation:saved.presentation});
            if(layout&&!validLayout(layout))throw Error('报告布局无效');
            return layout||report.layout||emptyLayout();
        }
        window.opsReportSnapshot=(saved,sourceHash)=>({...saved.result.calculation,
            layout:reportLayout(saved,sourceHash),generatedAt:saved.generatedAt,
            audit:saved.result.audit,draft:!saved.confirmed});
        window.opsReportPages = (saved,sourceHash) => {
            const report={...saved.result.calculation,layout:reportLayout(saved,sourceHash)};
            return reportPages(report).map(id=>({id,title:PAGE_LABEL[id],svg:renderReport(report,id,!saved.confirmed)}));
        };})();"""]).encode("utf8")
