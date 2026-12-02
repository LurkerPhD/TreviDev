"""Offline, read-only projection of the same report returned by the CLI."""

import json


def render_html(report: dict) -> str:
    document = json.dumps(report, ensure_ascii=False, separators=(",", ":"))
    safe = document.replace("&", "\\u0026").replace("<", "\\u003c").replace(">", "\\u003e")
    return _PAGE.replace("REPORT_DATA", safe)


_PAGE = r"""<!doctype html>
<html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>ADH · Architecture X-Ray</title>
<style>
*{box-sizing:border-box}body{margin:0;background:#f6f7f5;color:#1d302c;font:15px system-ui,sans-serif}
header,main{max-width:1500px;margin:auto;padding:20px 3vw}header{display:flex;align-items:center;justify-content:space-between;gap:12px}
h1{font-size:27px;letter-spacing:-1px;margin:0}h2{font-size:17px}h3{font-size:14px}button,summary{cursor:pointer}
button{background:white;color:inherit;border:1px solid #b4c3bb;border-radius:5px;padding:6px 10px;font:inherit}
button:focus-visible,summary:focus-visible{outline:3px solid #3b728a}button:hover{background:#f0f6f1}
code,pre{overflow-wrap:anywhere;white-space:pre-wrap}#metrics{display:flex;gap:24px;align-items:center;flex-wrap:wrap;background:#e4eee8;border-radius:7px;padding:14px}
.workspace{display:grid;grid-template-columns:minmax(0,3fr) minmax(265px,1fr);gap:18px;margin-top:15px}
#scene,aside{background:white;border:1px solid #d6dfd8;border-radius:7px;padding:12px;overflow:auto}
#drawing{position:relative;isolation:isolate;width:max-content;min-width:100%}#lines{position:absolute;inset:0;pointer-events:none;z-index:-1}
#lanes{display:flex;gap:30px;min-height:90px}.lane{display:grid;grid-auto-rows:46px;gap:8px;width:180px;align-content:start}
.unit{overflow:hidden;text-overflow:ellipsis;white-space:nowrap;text-align:left;font-size:13px}.assumed{border:2px dashed #9a855f}
.pinned{border:2px solid #345d55}.warn{border-color:#ab6b16;background:#fff4d9}.bad{border-color:#af342d;background:#ffeded}
#dock{border-top:1px solid #b5c4ba;margin-top:28px;padding-top:9px}#dock button{margin:3px}
.channel{display:block;width:100%;text-align:left;font-size:13px;margin:4px 0}.muted{color:#50685e}small{color:#50685e}
details{margin:14px 0}pre{font:12px/1.5 ui-monospace,monospace}#capsules button{margin:4px}
@media(max-width:800px){.workspace{grid-template-columns:1fr}header{align-items:flex-start;flex-direction:column}}
</style>
<header><div><h1>Architecture X-Ray</h1><small id="snapshot"></small></div>
<button id="toggle">Expand all modules</button></header>
<main><section id="metrics" aria-label="Snapshot measurements"></section>
<details id="scope" hidden><summary id="scope-summary"></summary><small id="scope-files"></small>
<div id="boundary"></div></details>
<section id="debt" aria-live="polite"></section>
<div class="workspace"><section id="scene" aria-label="Architecture projection"><div id="drawing">
<canvas id="lines"></canvas><div id="lanes"></div><div id="capsules"></div><div id="dock"></div></div>
<details><summary>Dependency channels</summary><div id="channels"></div></details></section>
<aside aria-live="polite"><h2 id="selection">Inspection</h2><div id="detail"></div></aside></div>
<details><summary>SCC, base candidates and God Nodes</summary><pre id="structure"></pre></details>
<details><summary>Snapshot delta</summary><pre id="delta"></pre></details>
<details id="blind-spots"><summary>Unresolved observations</summary><pre id="unresolved"></pre></details>
<details><summary>Diagnostics</summary><div id="diagnostics"></div></details></main>
<script type="application/json" id="model">REPORT_DATA</script>
<script>
'use strict';
const report=JSON.parse(document.querySelector('#model').textContent), byId=new Map(report.nodes.map(n=>[n.design_id,n]));
const get=id=>document.getElementById(id), node=(tag,text,cls)=>{const el=document.createElement(tag);
 if(text!==undefined)el.textContent=text;if(cls)el.className=cls;return el;};
const focus=new Set(report.focus), expanded=new Set(focus), slots=new Map(), buttons=new Map();
const id=n=>n.design_id, infra=k=>byId.get(k)?.module_role==='infrastructure';
const flagged=e=>e.issues.length>0, severe=e=>e.issues.some(i=>i.severity==='hard_block');
const publicEdges=report.edges.filter(e=>!infra(e.target)||flagged(e));
const graphDelta=report.graph_delta||{}, changedContracts=new Set([...(graphDelta.added||[]),
 ...(graphDelta.removed||[]),...Object.keys(graphDelta.modified||{})]);
for(const m of report.mappings){if(changedContracts.has(m.design_id))focus.add(m.module);}
for(const key of changedContracts){if(byId.has(key))focus.add(key);const relation=key.match(/^(.+) → (.+) \([^)]+\)$/);
 if(relation){focus.add(relation[1]);focus.add(relation[2]);}
 const change=graphDelta.modified?.[key];if(change?.before?.module)focus.add(change.before.module);}
for(const k of focus)expanded.add(k);
const owners=new Map(), problems=new Map();
for(const n of report.nodes){for(const member of n.members){const path=member.split('::')[0];
 if(!owners.has(path))owners.set(path,new Set());owners.get(path).add(id(n));}}
for(const f of report.findings){for(const k of owners.get(f.file)||[]){
 if(!problems.has(k))problems.set(k,[]);problems.get(k).push(f);focus.add(k);expanded.add(k);}}
for(const e of report.edges){if(focus.has(e.source))expanded.add(e.target);if(focus.has(e.target))expanded.add(e.source);}
if(!expanded.size){for(const k of report.cycles.flat().slice(0,8))expanded.add(k);
 for(const n of report.nodes){if(expanded.size>=10)break;if(!infra(id(n)))expanded.add(id(n));}}
const lanes=[...new Set(report.nodes.filter(n=>!infra(id(n))).map(n=>n.lane))].sort();
for(const lane of lanes){const used=new Set(), list=report.nodes.filter(n=>n.lane===lane&&!infra(id(n)));
 for(const n of list){if(Number.isSafeInteger(n.slot)&&n.slot>=0&&!used.has(n.slot)){slots.set(id(n),n.slot);used.add(n.slot);}}
 let next=0;for(const n of list){if(!slots.has(id(n))){while(used.has(next))next++;slots.set(id(n),next);used.add(next);}}}
get('snapshot').textContent=(report.design_source==='observation'?
 'Observed grouping · '+report.repository+' · '+report.branch+' · ':'')+'Snapshot '+report.snapshot_identity;
if(report.scope){
 const scope=report.scope, section=get('scope');
 section.hidden=false;
 get('scope-summary').textContent=scope.patterns.join(', ')+' · '+scope.included_count+' selected files · '+
  scope.boundary_files.length+' dependencies outside scope';
 get('scope-files').textContent=scope.files.length?scope.files.join(', '):scope.message;
 section.addEventListener('toggle',()=>{
  if(!section.open||get('boundary').childElementCount)return;
  for(const path of scope.boundary_files){
   const details=node('details'), evidence=report.boundary_dependencies[path];
   details.append(node('summary',path+' ('+evidence.length+')'));
   details.addEventListener('toggle',()=>{
    if(details.open&&details.childElementCount===1)details.append(node('pre',JSON.stringify(evidence,null,2)));
   });
   get('boundary').append(details);
  }
 });
}
const p=report.progress;get('metrics').append(node('strong',p.matched+' / '+p.total+' matched contracts'),
 node('span',p.forbidden_edges+' conflicting edges'),node('span',p.unowned_files+' unowned files'),
 node('span',(report.modalities.unknown||0)+' unresolved observations'));
get('structure').textContent=JSON.stringify({cycles:report.cycles,base_candidates:report.base_candidates,god_nodes:report.god_nodes,layers:report.layers},null,2);
get('delta').textContent=JSON.stringify({snapshot:report.delta,contracts:graphDelta,burn_down:report.burn_down},null,2);
get('blind-spots').addEventListener('toggle',event=>{if(event.target.open&&!get('unresolved').textContent){
 get('unresolved').textContent=JSON.stringify(report.blind_spots,null,2);}});
function inspect(title,data){get('selection').textContent=title;get('detail').replaceChildren(node('pre',JSON.stringify(data,null,2)));}
function channel(e){const label=e.source+' → '+e.target+(e.payload_types.length?' · '+e.payload_types.join(', '):'')+' ('+e.count+')';
 const b=node('button',label,'channel '+(severe(e)?'bad':flagged(e)?'warn':''));b.onclick=()=>inspect(label,{issues:e.issues,locations:e.observations});return b;}
function unit(n){const k=id(n), lock=['frozen','append_only'].includes(n.mutation_lock)?'❄ ':n.contract_origin==='human_pinned'?'🔒 ':'';
 const hits=problems.get(k)||[];
 const edges=publicEdges.filter(e=>e.source===k||e.target===k), bad=edges.some(severe)||hits.some(h=>h.severity==='hard_block');
 const warn=edges.some(flagged)||hits.length, style=[n.contract_origin==='human_pinned'?'pinned':n.contract_origin?'assumed':'',bad?'bad':warn?'warn':''].join(' ');
 const b=node('button',lock+(n.name||k),'unit '+style);b.title=k;b.onclick=()=>{get('selection').textContent=n.name||k;
 get('detail').replaceChildren(node('code',k),node('p','Layer '+report.layers[k]+' · '+n.lane),...edges.map(channel));
 for(const f of hits)get('detail').append(node('p',f.message+' '+f.suggested_fix));};buttons.set(k,b);return b;}
let showAll=false,visibleEdges=[],paths=[];
function draw(){const canvas=get('lines'), box=get('drawing').getBoundingClientRect(), ctx=canvas.getContext('2d');
 canvas.width=box.width;canvas.height=box.height;ctx.clearRect(0,0,canvas.width,canvas.height);paths=[];
 for(const e of visibleEdges){const a=buttons.get(e.source)?.getBoundingClientRect(),b=buttons.get(e.target)?.getBoundingClientRect();
 if(!a||!b)continue;const centers=b.left===a.left,right=b.left>a.left,x1=(centers||right?a.right:a.left)-box.left,
 y1=a.top+a.height/2-box.top,x2=(centers||!right?b.right:b.left)-box.left,y2=b.top+b.height/2-box.top;
 ctx.strokeStyle=severe(e)?'#ac3935':flagged(e)?'#b37b25':'#92aa9e';ctx.lineWidth=flagged(e)?2.5:1;
 const path=new Path2D();path.moveTo(x1,y1);if(centers)path.bezierCurveTo(x1+24,y1,x2+24,y2,x2,y2);else path.lineTo(x2,y2);
 ctx.stroke(path);paths.push([path,e]);const angle=centers?Math.PI:Math.atan2(y2-y1,x2-x1);ctx.fillStyle=ctx.strokeStyle;
 ctx.beginPath();ctx.moveTo(x2,y2);for(const turn of [-0.5,0.5])ctx.lineTo(x2-7*Math.cos(angle+turn),y2-7*Math.sin(angle+turn));
 ctx.closePath();ctx.fill();}
}
get('drawing').addEventListener('click',event=>{if(event.target.closest('button'))return;const canvas=get('lines'),ctx=canvas.getContext('2d'),
 rect=canvas.getBoundingClientRect(),x=event.clientX-rect.left,y=event.clientY-rect.top;ctx.lineWidth=10;
 for(let i=paths.length-1;i>=0;i--){const [path,e]=paths[i];if(ctx.isPointInStroke(path,x,y)){channel(e).click();break;}}});
function render(){buttons.clear();get('lanes').replaceChildren();get('capsules').replaceChildren();get('dock').replaceChildren(node('h3','Infrastructure'));
 const hidden=new Map();for(const lane of lanes){const column=node('section',undefined,'lane');column.append(node('h3',lane));get('lanes').append(column);
 for(const n of report.nodes.filter(n=>n.lane===lane&&!infra(id(n)))){if(!showAll&&!expanded.has(id(n))){const key=n.parent||lane;
 if(!hidden.has(key))hidden.set(key,[]);hidden.get(key).push(id(n));continue;}const b=unit(n);b.style.gridRow=2+slots.get(id(n));column.append(b);}}
 for(const [key,ids] of hidden){const b=node('button',key+' · '+ids.length+' collapsed','muted');
 b.onclick=()=>{for(const k of ids)expanded.add(k);render();};get('capsules').append(b);}
 for(const n of report.nodes.filter(n=>infra(id(n))))get('dock').append(unit(n));
 visibleEdges=publicEdges.filter(e=>flagged(e)||(buttons.has(e.source)&&buttons.has(e.target)));
 get('channels').replaceChildren(...visibleEdges.map(channel));requestAnimationFrame(draw);}
get('toggle').onclick=()=>{showAll=!showAll;get('toggle').textContent=showAll?'Show change focus':'Expand all modules';render();};
for(const f of report.findings)get('diagnostics').append(node('p',f.severity+' · '+f.file+':'+f.line+' · '+f.message+' '+f.suggested_fix));
get('detail').textContent='Select a module or dependency channel to inspect its evidence.';
window.addEventListener('resize',draw);render();

const debt=JSON.parse(document.getElementById('model').textContent).verification_debt;
if(debt && (debt.blocked || debt.stale || debt.backlog)){
 document.getElementById('debt').textContent='Verification debt · '+debt.stale+' stale · '+debt.blocked+' blocking · '+debt.backlog+' awaiting revalidation';
}
</script></html>"""
