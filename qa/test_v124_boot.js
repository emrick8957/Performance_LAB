const assert=require('node:assert/strict'),fs=require('node:fs'),vm=require('node:vm'),path=require('node:path');
const src=fs.readFileSync(path.join(__dirname,'../src/shared.js'),'utf8');
const response=(body,status=200)=>({status,json:async()=>body});
const w={workspace:{suites:[],results:[],imports:[]},revision:7,workCapabilities:{restoreEpoch:2}};
function harness(view, handler){
 const content={textContent:''}, calls=[], window={LAB_TEAM:{}};
 const cx=vm.createContext({window,document:{body:{dataset:{sharedLab:'admin',labApi:'/super-admin/manage',team:'true'}},getElementById:()=>content},location:{href:'https://qa.invalid/admin.html?view='+view},URL,AbortController,setTimeout,clearTimeout,
 fetch:(url,opts)=>{calls.push(url);assert.equal(opts.credentials,'same-origin');assert.equal(opts.cache,'no-store');return handler(url,opts);}});
 vm.runInContext(src,cx);return {lab:vm.runInContext('LAB_SHARED',cx),calls,content};
}
(async()=>{
 let resume;
 const delayed=harness('overview',()=>new Promise(resolve=>resume=resolve));
 let finished=false;
 const boot=delayed.lab.loadAsync().then(x=>{finished=true;return x});
 assert.equal(finished,false);
 assert.deepEqual(delayed.calls,['/super-admin/manage/api/workspace?projection=light']);
 resume(response(w));const out=await boot;
 assert.equal(finished,true);assert.equal(out.suites.length,0);assert.equal(delayed.lab.revision(),7);
 const full=harness('caseCompare',async()=>response({...w,dualPath:{records:[]}}));
 await full.lab.loadAsync();assert.equal(full.calls[0],'/super-admin/manage/api/workspace');assert.ok(full.lab.comparison());
 const denied=harness('overview',async()=>response({error:'会话已过期'},401));
 assert.equal(await denied.lab.loadAsync(),null);assert.match(denied.content.textContent,/无法读取/);
 const bad=harness('overview',async()=>response({revision:7,workspace:{}}));
 assert.equal(await bad.lab.loadAsync(),null);
 const scene=harness('scenarioSelection',async url=>response(url.endsWith('limits')?{revision:0,versionId:'default',limits:{fastF:5,fastP:20,bulkF:5,bulkP:50}}:{revision:0,versionId:'default',entries:[]}));
 const both=await Promise.all([scene.lab.sceneLimitsAsync(),scene.lab.sceneAdviceAsync()]);
 assert.equal(both[0].limits.fastF,5);assert.equal(both[1].entries.length,0);assert.equal(scene.calls.length,2);
 console.log('PASS async initial reads, full comparison on demand, 401 and malformed fail closed, independent scene requests');
})().catch(e=>{console.error(e);process.exit(1)});
