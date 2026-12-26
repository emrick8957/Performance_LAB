// Offline XLSX round trip. Requires Node 20+, jsdom and a built LAB.
// No customer data, database writes, provider requests or browser connection.
const fs = require('node:fs');
const assert = require('node:assert/strict');
const {execFileSync} = require('node:child_process');
const {JSDOM, VirtualConsole} = require('jsdom');
const errors = [];
const {window: lab} = new JSDOM(fs.readFileSync('dist/index.html','utf8'), {
  runScripts:'dangerously', pretendToBeVisual:true, url:'http://localhost/index.html',
  virtualConsole:new VirtualConsole().on('jsdomError', e => errors.push(e.detail || e)),
  beforeParse(win) {
    Object.assign(win, {TextEncoder, TextDecoder, structuredClone, scrollTo(){}, confirm:()=>true,
      matchMedia:()=>({matches:false, addEventListener(){},removeEventListener(){}}),
      ResizeObserver:class {observe(){} unobserve(){} disconnect(){}}, CSS:{escape:s=>s}});
    win.HTMLElement.prototype.scrollIntoView=function(){};
  }
});
async function test() {
  await new Promise(resolve=>lab.addEventListener('load',resolve,{once:true}));
  const header=['运行名称','请求成功率(%)','联合SLO达标率(%)','实际缓存复用率（%）','TTFT P90(ms)','TPOT P90(ms)','公共前缀比例(0-1)'];
  const sample=(name,a,b,c)=>[name,a,b,c,400,15,0.9];
  const rows=[header,['【字段说明】'],sample('native',.995,.99,.9),sample('plain',99.5,99,90),
    sample('text','99.5%','99%','90%'),sample('tiny',.005,.5,0),sample('literal',.5,.5,.5),
    sample('missing',null,null,null),sample('limits',1,0,1.01)];
  const buf=lab.xlsx8([['数据',rows],['旧表',[['运行名称','success_rate','前缀比例(%)'],['【字段说明】'],['other',.995,.9]]]]);
  const files=await lab.unzipEntries(buf,()=>true);
  files['xl/styles.xml']=files['xl/styles.xml']
    .replace('<fonts ', '<numFmts count="3"><numFmt numFmtId="164" formatCode="0.0%;[Red](0.0%);-"/><numFmt numFmtId="165" formatCode="0.0&quot;%&quot;"/><numFmt numFmtId="166" formatCode="0.0\\%"/></numFmts><fonts ')
    .replace('<cellXfs count="3">','<cellXfs count="8">')
    .replace('</cellXfs>',[9,10,164,165,166].map(id=>'<xf numFmtId="'+id+'" applyNumberFormat="1"/>').join('')+'</cellXfs>');
  function style(sheet,cell,id) {
    const key='xl/worksheets/sheet'+sheet+'.xml';
    files[key]=files[key].replace('r="'+cell+'" s="0"', 'r="'+cell+'" s="'+id+'"');
  }
  for (const i of [3,5,9]) for (const [col,id] of [['B',3],['C',4],['D',5],['G',5]]) style(1,col+i,id);
  style(1,'B6',5);style(1,'B7',6);style(1,'C7',7);
  style(2,'B3',5);style(2,'C3',4);
  const sheets=await lab.parseXLSX(lab.zipFiles(files));
  const data=lab.objectsFromMatrix(sheets[0].matrix);
  const csv=lab.parseCSV([header,sample('csv',99.5,99,90)].map(row=>row.join(',')).join('\n'))[0];
  const read=row=>{
    const v=lab.metricValues(row);
    return [v.success_rate,v.joint_slo_rate,v.actual_cache_rate];
  };
  assert.equal(data.length,7);
  for (const row of [...data.slice(0,3),csv]) {
    assert.deepEqual(read(row),[.995,.99,.9],row['运行名称']+' must agree with CSV');
    assert.equal(Number(row['公共前缀比例(0-1)']),.9);
  }
  assert.deepEqual(read(data[3]),[.005,.005,0]);
  assert.deepEqual(read(data[4]),[.005,.005,.005]);
  assert.deepEqual(read(data[5]),[null,null,null]);
  assert.deepEqual(read(data[6]),[1,0,1.01]);
  const old=lab.objectsFromMatrix(sheets[1].matrix)[0];
  assert.equal(read(old)[0],.995);
  assert.equal(lab.prefixCells(old)[0].ratio,.9);
  const q={phase:'完整PD',ttft:.5,tpot:20};
  const v=lab.metricValues(data[0]), slo=lab.sloAssessment(q,v);
  assert.match(slo,/初筛达标/);
  const preview=lab.importPreview({}, {file:'QA.xlsx',preview:[{values:v,valid:true,name:'native',
    caseId:'C37',rowIndex:1,errors:[],warnings:[],slo}]});
  for(const label of ['99.5%', '99%', '90%', '初筛达标']) assert(preview.includes(label),label);
  // The actual browser payload must also pass the independent team reader.
  execFileSync(process.env.PYTHON || 'python',['-X','utf8','-c',[
    'import json,sys,team_work as t',
    'for row in json.loads(sys.argv[1]):',
    '    v=t.parse_report(row)[1]',
    '    assert [v[k] for k in ("success_rate","joint_slo_rate","actual_cache_rate")]==[.995,.99,.9]',
    '    assert "初筛达标" in t.evaluate(dict(phase="完整PD",ttft=.5,tpot=20),v)',
  ].join('\n'),JSON.stringify([...data.slice(0,3),csv])],{stdio:'inherit'});
  assert.deepEqual(errors,[]);
  console.log('PASS XLSX styles, literals, low percentages, raw ratios, preview, CSV and team SLO');
}
test().catch(e=>{console.error(e);process.exitCode=1}).finally(()=>lab.close());
