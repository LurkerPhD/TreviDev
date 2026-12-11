"""Offline, read-only projection of the same report returned by the CLI."""

import json

from trevidev.engine.projection_nav import NAVIGATION_SCRIPT


def render_html(report: dict) -> str:
    document = json.dumps(report, ensure_ascii=False, separators=(",", ":"))
    safe = document.replace("&", "\\u0026").replace("<", "\\u003c").replace(">", "\\u003e")
    return _PAGE.replace("NAV_SCRIPT", NAVIGATION_SCRIPT).replace("REPORT_DATA", safe)


_PAGE = r"""<!doctype html>
<html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>许愿池 · TreviDev · Architecture X-Ray</title>
<style>
*{box-sizing:border-box}body{margin:0;background:#f4f6f4;color:#172723;font:14px/1.45 system-ui,-apple-system,sans-serif}
header,main{max-width:1620px;margin:auto;padding:16px 2.5vw}
header{display:flex;align-items:center;justify-content:space-between;gap:12px;flex-wrap:wrap}
h1{font-size:24px;letter-spacing:-.5px;margin:0}h2{font-size:16px;margin:0 0 8px}h3{font-size:13px;margin:0 0 6px;color:#39524a;text-transform:uppercase;letter-spacing:.04em}
button,summary{cursor:pointer}
button{background:#fff;color:inherit;border:1px solid #b4c3bb;border-radius:6px;padding:6px 10px;font:inherit}
button:focus-visible,summary:focus-visible,input:focus-visible{outline:2px solid #2b6f88}
button:hover{background:#eff6f1}
.toolbar{display:flex;gap:8px;align-items:center;flex-wrap:wrap}
#search{border:1px solid #b4c3bb;border-radius:6px;padding:6px 10px;font:inherit;min-width:210px;background:#fff}
.zoom-group{display:inline-flex;align-items:center;gap:4px;background:#fff;border:1px solid #b4c3bb;border-radius:6px;padding:2px 6px}
.zoom-group button{border:none;padding:3px 7px;font-weight:600}
code,pre{overflow-wrap:anywhere;white-space:pre-wrap}
#metrics{display:flex;gap:18px;align-items:center;flex-wrap:wrap;background:#e1ece6;border-radius:8px;padding:12px 16px}
#debt{margin-top:8px;color:#8a4515;font-weight:600}
.workspace{display:grid;grid-template-columns:minmax(0,2.8fr) minmax(320px,1fr);gap:16px;margin-top:14px}
#scene,aside{background:#fff;border:1px solid #d4dfd8;border-radius:8px;padding:12px}
#scene{overflow:auto;position:relative;max-height:76vh;cursor:grab}#scene.panning{cursor:grabbing}
#drawing{position:relative;isolation:isolate;width:max-content;min-width:100%;transform-origin:0 0;transition:transform .08s ease-out}
#lines{position:absolute;inset:0;pointer-events:none;z-index:-1}
#lanes{display:flex;gap:34px;min-height:110px;align-items:flex-start}
.lane{display:flex;flex-direction:column;gap:10px;min-width:210px;max-width:260px;background:#f9fbf9;border:1px solid #e4ece6;border-radius:8px;padding:10px}
.container-box{border:1px solid #bdd0c6;border-radius:7px;background:#f1f6f3;padding:7px;display:flex;flex-direction:column;gap:6px}
.container-head{display:flex;justify-content:space-between;align-items:center;gap:6px;font-size:12px;font-weight:600;color:#27473f}
.container-head button{padding:2px 6px;font-size:11px}
.unit{display:flex;flex-direction:column;align-items:stretch;gap:3px;width:100%;text-align:left;padding:7px 9px;border-radius:6px;transition:opacity .15s,box-shadow .15s}
.unit .title{font-size:13px;font-weight:600;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.unit .meta{display:flex;gap:4px;flex-wrap:wrap;font-size:11px;color:#4a635a}
.badge{display:inline-block;padding:1px 5px;border-radius:4px;background:#e6efea;color:#294940;font-size:11px;font-weight:500}
.badge.cpp{background:#e4eaf6;color:#264073}.badge.pure{background:#dff3ea;color:#17593d}
.badge.ok{background:#dff3ea;color:#17593d}.badge.warn{background:#fff2d6;color:#8c5308}.badge.bad{background:#fde5e4;color:#992520}
.assumed{border:2px dashed #9a855f}.pinned{border:2px solid #2b5a50}
.warn{border-color:#ab6b16;background:#fff8e6}.bad{border-color:#af342d;background:#fff0ef}
.unit.selected{box-shadow:0 0 0 3px #256f8a}.unit.neighbor{box-shadow:0 0 0 2px #3b8a6b}.unit.dimmed{opacity:.25}
#dock{border-top:1px solid #c3d1c9;margin-top:24px;padding-top:10px}#dock .items{display:flex;gap:8px;flex-wrap:wrap}#dock button.unit{width:auto;min-width:170px;max-width:230px}
aside{max-height:76vh;overflow:auto;position:sticky;top:12px}
.channel{display:block;width:100%;text-align:left;font-size:12px;margin:4px 0;padding:5px 8px}
.section{margin-top:12px;padding-top:10px;border-top:1px solid #e6eee9}
.contract-row{border:1px solid #e1eae4;border-radius:6px;padding:6px 8px;margin:5px 0;background:#fafcfa;font-size:12px}
.contract-row code{font-size:11px;color:#1c473d}.muted{color:#50685e}small{color:#50685e}
details{margin:12px 0}pre{font:12px/1.45 ui-monospace,monospace}#capsules button{margin:3px;font-size:12px}
#navigator{background:#fff;border:1px solid #d4dfd8;border-radius:8px;margin:14px 0;padding:14px 18px}
#navigator button{margin:2px;overflow-wrap:anywhere}#navigator input{font:inherit;padding:6px;width:min(100%,32em)}
#nav-body{max-height:64vh;overflow:auto}#nav-body li{margin:4px 0}#nav-body ul{padding-left:1.2em}
#nav-body pre{white-space:pre;overflow:auto;padding:10px;background:#f5f7f6}
#nav-body mark{display:block;background:#fff0ae}#nav-body pre span{display:block}
@media(max-width:900px){.workspace{grid-template-columns:1fr}aside{position:static;max-height:none}}
</style>
<header>
  <div><h1>Architecture X-Ray</h1><small id="snapshot"></small></div>
  <div class="toolbar">
    <input id="search" type="search" placeholder="Filter modules or symbols...">
    <div class="zoom-group">
      <button id="zoom-out" type="button" title="Zoom out">−</button>
      <button id="zoom-reset" type="button" title="Reset zoom">100%</button>
      <button id="zoom-in" type="button" title="Zoom in">+</button>
      <button id="zoom-fit" type="button" title="Fit width">Fit</button>
    </div>
    <label style="font-size:13px;display:inline-flex;align-items:center;gap:4px"><input id="show-infra" type="checkbox"> Infra edges</label>
    <button id="toggle" type="button">Expand all modules</button>
  </div>
</header>
<main>
  <section id="metrics" aria-label="Snapshot measurements"></section>
  <section id="navigator" hidden><h2>Code navigation</h2><button id="nav-back" type="button" hidden>Back</button> <button id="nav-home" type="button" hidden>Project overview</button><div id="nav-body"></div></section>
  <details id="scope" hidden><summary id="scope-summary"></summary><small id="scope-files"></small><div id="boundary"></div></details>
  <section id="debt" aria-live="polite"></section>
  <div class="workspace">
    <section id="scene" aria-label="Architecture projection">
      <div id="drawing"><canvas id="lines"></canvas><div id="lanes"></div><div id="capsules"></div><div id="dock"></div></div>
      <details><summary>Dependency channels</summary><div id="channels"></div></details>
    </section>
    <aside aria-live="polite"><h2 id="selection">Inspection</h2><div id="detail"></div></aside>
  </div>
  <details><summary>SCC, base candidates and God Nodes</summary><pre id="structure"></pre></details>
  <details><summary>Snapshot delta</summary><pre id="delta"></pre></details>
  <details id="blind-spots"><summary>Unresolved observations</summary><pre id="unresolved"></pre></details>
  <details><summary>Diagnostics</summary><div id="diagnostics"></div></details>
</main>
<script type="application/json" id="model">REPORT_DATA</script>
<script>
'use strict';
const report=JSON.parse(document.querySelector('#model').textContent),byId=new Map(report.nodes.map(n=>[n.design_id,n]));
const get=id=>document.getElementById(id),el=(tag,text,cls)=>{const n=document.createElement(tag);if(text!==undefined)n.textContent=text;if(cls)n.className=cls;return n;};
const focus=new Set(report.focus),expanded=new Set(focus),buttons=new Map(),collapsedContainers=new Set();
const id=n=>n.design_id,infra=k=>byId.get(k)?.module_role==='infrastructure';
const flagged=e=>e.issues.length>0,severe=e=>e.issues.some(i=>i.severity==='hard_block');
const graphDelta=report.graph_delta||{},changedContracts=new Set([...(graphDelta.added||[]),...(graphDelta.removed||[]),...Object.keys(graphDelta.modified||{})]);
for(const m of report.mappings){if(changedContracts.has(m.design_id))focus.add(m.module);}
for(const key of changedContracts){if(byId.has(key))focus.add(key);const rel=key.match(/^(.+) → (.+) \([^)]+\)$/);if(rel){focus.add(rel[1]);focus.add(rel[2]);}const ch=graphDelta.modified?.[key];if(ch?.before?.module)focus.add(ch.before.module);}
for(const k of focus)expanded.add(k);
const owners=new Map(),problems=new Map();
for(const n of report.nodes){for(const m of n.members){const p=m.split('::')[0];if(!owners.has(p))owners.set(p,new Set());owners.get(p).add(id(n));}}
for(const f of report.findings){for(const k of owners.get(f.file)||[]){if(!problems.has(k))problems.set(k,[]);problems.get(k).push(f);focus.add(k);expanded.add(k);}}
for(const e of report.edges){if(focus.has(e.source))expanded.add(e.target);if(focus.has(e.target))expanded.add(e.source);}
if(!expanded.size){for(const k of report.cycles.flat().slice(0,12))expanded.add(k);for(const n of report.nodes){if(expanded.size>=18)break;if(!infra(id(n)))expanded.add(id(n));}}
const layerOrder=Array.isArray(report.graph_layers)?report.graph_layers:[];
const lanes=[...new Set(report.nodes.filter(n=>!infra(id(n))).map(n=>n.lane))].sort((a,b)=>{const ia=layerOrder.indexOf(a),ib=layerOrder.indexOf(b);return(ia===-1?1e9:ia)-(ib===-1?1e9:ib)||a.localeCompare(b);});
get('snapshot').textContent=(report.design_source==='observation'?'Observed grouping · '+report.repository+' · '+report.branch+' · ':'')+'Snapshot '+report.snapshot_identity;
if(report.scope){
 const scope=report.scope,section=get('scope');section.hidden=false;
 get('scope-summary').textContent=scope.patterns.join(', ')+' · '+scope.included_count+' selected files · '+scope.boundary_files.length+' dependencies outside scope';
 get('scope-files').textContent=scope.files.length?scope.files.join(', '):scope.message;
 section.addEventListener('toggle',()=>{if(!section.open||get('boundary').childElementCount)return;for(const path of scope.boundary_files){const details=el('details'),evidence=report.boundary_dependencies[path];details.append(el('summary',path+' ('+evidence.length+')'));details.addEventListener('toggle',()=>{if(details.open&&details.childElementCount===1)details.append(el('pre',JSON.stringify(evidence,null,2)));});get('boundary').append(details);}});
}
const p=report.progress,metrics=get('metrics');
if(report.design_source==='observation'){
 const files=report.scope.files;
 metrics.append(el('strong',files.length-p.unowned_files+' / '+files.length+' selected files grouped'),el('span',report.nodes.filter(n=>n.contract_origin).length+' observed modules'),el('span',p.forbidden_edges+' module relationships flagged by boundary rules'));
}else{
 metrics.append(el('strong',p.matched+' / '+p.total+' matched contracts'),el('span',p.forbidden_edges+' conflicting edges'),el('span',p.unowned_files+' unowned files'));
}
const unresolvedLink=el('button',(report.modalities.unknown||0)+' observations without a located target');
unresolvedLink.onclick=()=>{const section=get('blind-spots');section.open=true;section.scrollIntoView();};
metrics.append(unresolvedLink);
get('structure').textContent=JSON.stringify({cycles:report.cycles,base_candidates:report.base_candidates,god_nodes:report.god_nodes,layers:report.layers},null,2);
get('delta').textContent=JSON.stringify({snapshot:report.delta,contracts:graphDelta,burn_down:report.burn_down},null,2);
get('blind-spots').addEventListener('toggle',e=>{if(e.target.open&&!get('unresolved').textContent)get('unresolved').textContent='Sample: '+report.blind_spots.length+' of '+(report.modalities.unknown||0)+'\n'+JSON.stringify(report.blind_spots,null,2);});
let showAll=false,showInfra=false,selectedId=null,zoom=1,query='',visibleEdges=[],paths=[];
function applyZoom(z){zoom=Math.max(.35,Math.min(2,z));get('drawing').style.transform=`scale(${zoom})`;get('zoom-reset').textContent=Math.round(zoom*100)+'%';requestAnimationFrame(draw);}
function inspect(title,data){get('selection').textContent=title;get('detail').replaceChildren(el('pre',JSON.stringify(data,null,2)));}
function channel(e){const lbl=e.source+' → '+e.target+(e.payload_types.length?' · '+e.payload_types.join(', '):'')+' ('+e.count+')';const b=el('button',lbl,'channel '+(severe(e)?'bad':flagged(e)?'warn':''));b.onclick=()=>report.navigation?visit(()=>channelPage(e)):inspect(lbl,{issues:e.issues,locations:e.observations});return b;}
function activeEdges(){return report.edges.filter(e=>showInfra||!infra(e.target)||flagged(e));}
function selectNode(n){
 selectedId=id(n);const k=selectedId,hits=problems.get(k)||[],edges=report.edges.filter(e=>e.source===k||e.target===k);
 get('selection').textContent=n.name||k;
 const box=el('div');box.append(el('code',k));
 const badges=el('div',undefined,'meta');badges.style.margin='6px 0';
 for(const [txt,cls] of [[n.status||'observed',''],['Layer '+(report.layers[k]??'?')+' · '+n.lane,''],[(n.language||'python').toUpperCase(),n.language==='cpp'?'cpp':''],[n.effect_purity||'effectful',n.effect_purity==='pure'?'pure':''],[n.mutation_lock||'unlocked','']]){
  badges.append(el('span',txt,'badge '+cls));
 }
 box.append(badges);
 if(n.target_path)box.append(el('small','Target path: '+n.target_path));
 const sec=(title,nodes)=>{if(!nodes.length)return;const s=el('div',undefined,'section');s.append(el('h3',title),...nodes);box.append(s);};
 sec('Members ('+n.members.length+')',n.members.slice(0,25).map(m=>el('div',m,'contract-row')));
 sec('Public Interfaces ('+(n.interfaces||[]).length+')',(n.interfaces||[]).map(i=>{const r=el('div',undefined,'contract-row');r.append(el('span',i.verdict+' ','badge '+(i.verdict==='MATCHED'?'ok':'bad')),el('code',i.qualified_name+i.signature));return r;}));
 sec('Data Types ('+(n.data_types||[]).length+')',(n.data_types||[]).map(d=>{const r=el('div',undefined,'contract-row');r.append(el('span',d.verdict+' ','badge '+(d.verdict==='MATCHED'?'ok':'bad')),el('code',d.name+' ('+Object.keys(d.fields||{}).length+' fields)'));return r;}));
 sec('Diagnostics ('+hits.length+')',hits.map(f=>el('div',f.severity+' · '+f.file+':'+f.line+' · '+f.message,'contract-row')));
 sec('Dependencies ('+edges.length+')',edges.map(channel));
 get('detail').replaceChildren(box);updateHighlight();
 if(report.navigation)visit(()=>modulePage(k));
}
function updateHighlight(){
 if(!selectedId){for(const b of buttons.values())b.classList.remove('selected','neighbor','dimmed');return;}
 const neigh=new Set([selectedId]);for(const e of visibleEdges){if(e.source===selectedId)neigh.add(e.target);if(e.target===selectedId)neigh.add(e.source);}
 for(const [k,b] of buttons){b.classList.toggle('selected',k===selectedId);b.classList.toggle('neighbor',k!==selectedId&&neigh.has(k));b.classList.toggle('dimmed',!neigh.has(k));}
 draw();
}
function unit(n){
 const k=id(n),lock=['frozen','append_only'].includes(n.mutation_lock)?'❄ ':n.contract_origin==='human_pinned'?'🔒 ':'';
 const hits=problems.get(k)||[],edges=activeEdges().filter(e=>e.source===k||e.target===k);
 const bad=edges.some(severe)||hits.some(h=>h.severity==='hard_block'),warn=edges.some(flagged)||hits.length;
 const style=[n.contract_origin==='human_pinned'?'pinned':n.contract_origin?'assumed':'',bad?'bad':warn?'warn':''].join(' ');
 const b=el('button',undefined,'unit '+style);b.title=k;
 b.append(el('span',lock+(n.name||k),'title'));
 const m=el('span',undefined,'meta');
 m.append(el('span',(n.language||'py').toUpperCase(),'badge '+(n.language==='cpp'?'cpp':'')));
 if(n.effect_purity==='pure')m.append(el('span','pure','badge pure'));
 const fn=(n.interfaces||[]).length,dt=(n.data_types||[]).length;
 if(fn||dt)m.append(el('span',`${fn}fn ${dt}dt`,'badge'));
 b.append(m);b.onclick=()=>selectNode(n);buttons.set(k,b);return b;
}
function draw(){
 const canvas=get('lines'),drawing=get('drawing'),box=drawing.getBoundingClientRect(),ctx=canvas.getContext('2d');
 const w=drawing.scrollWidth,h=drawing.scrollHeight;canvas.width=w;canvas.height=h;ctx.clearRect(0,0,w,h);paths=[];
 for(const e of visibleEdges){
  const a=buttons.get(e.source)?.getBoundingClientRect(),b=buttons.get(e.target)?.getBoundingClientRect();
  if(!a||!b)continue;
  const centers=Math.abs(b.left-a.left)<4,right=b.left>a.left;
  const x1=((centers||right?a.right:a.left)-box.left)/zoom,y1=(a.top+a.height/2-box.top)/zoom;
  const x2=((centers||!right?b.right:b.left)-box.left)/zoom,y2=(b.top+b.height/2-box.top)/zoom;
  const rel=selectedId&&(e.source===selectedId||e.target===selectedId);
  ctx.globalAlpha=selectedId?(rel?1:.12):1;
  ctx.strokeStyle=severe(e)?'#ac3935':flagged(e)?'#b37b25':(e.target===selectedId?'#385999':'#3c7d6d');
  ctx.lineWidth=rel?2.5:(flagged(e)?2.2:1.2);
  const path=new Path2D();path.moveTo(x1,y1);
  if(centers){const dx=42;path.bezierCurveTo(x1+dx,y1,x2+dx,y2,x2,y2);}
  else{const dx=Math.max(36,Math.abs(x2-x1)*0.45);path.bezierCurveTo(x1+(right?dx:-dx),y1,x2+(right?-dx:dx),y2,x2,y2);}
  ctx.stroke(path);paths.push([path,e]);
  const angle=centers?Math.PI:Math.atan2(y2-y1,x2-x1);ctx.fillStyle=ctx.strokeStyle;
  ctx.beginPath();ctx.moveTo(x2,y2);for(const t of[-0.45,0.45])ctx.lineTo(x2-7*Math.cos(angle+t),y2-7*Math.sin(angle+t));ctx.closePath();ctx.fill();
 }
 ctx.globalAlpha=1;
}
get('drawing').addEventListener('click',e=>{if(e.target.closest('button'))return;const box=get('drawing').getBoundingClientRect(),ctx=get('lines').getContext('2d');
 const x=(e.clientX-box.left)/zoom,y=(e.clientY-box.top)/zoom;ctx.lineWidth=10;
 for(let i=paths.length-1;i>=0;i--){const[p2,edge]=paths[i];if(ctx.isPointInStroke(p2,x,y)){channel(edge).click();return;}}
 selectedId=null;updateHighlight();
});
function matchesQuery(n){if(!query)return true;const q=query.toLowerCase();return id(n).toLowerCase().includes(q)||(n.name||'').toLowerCase().includes(q)||(n.interfaces||[]).some(i=>i.qualified_name.toLowerCase().includes(q));}
function render(){
 buttons.clear();get('lanes').replaceChildren();get('capsules').replaceChildren();
 const dock=get('dock');dock.replaceChildren(el('h3','Infrastructure'));const dockItems=el('div',undefined,'items');dock.append(dockItems);
 const childrenByParent=new Map();for(const n of report.nodes){if(n.parent){if(!childrenByParent.has(n.parent))childrenByParent.set(n.parent,[]);childrenByParent.get(n.parent).push(n);}}
 const parents=new Set(childrenByParent.keys()),hidden=new Map();
 for(const lane of lanes){
  const col=el('section',undefined,'lane');col.append(el('h3',lane));get('lanes').append(col);
  const laneNodes=report.nodes.filter(n=>n.lane===lane&&!infra(id(n))&&!parents.has(id(n))&&matchesQuery(n));
  const groups=new Map();
  for(const n of laneNodes){
   if(!showAll&&!query&&!expanded.has(id(n))){const key=n.parent||lane;if(!hidden.has(key))hidden.set(key,[]);hidden.get(key).push(id(n));continue;}
   const key=n.parent||'';if(!groups.has(key))groups.set(key,[]);groups.get(key).push(n);
  }
  for(const [parentId,items] of groups){
   if(!parentId){for(const n of items)col.append(unit(n));continue;}
   const pNode=byId.get(parentId),box=el('div',undefined,'container-box'),head=el('div',undefined,'container-head');
   const btn=el('button',collapsedContainers.has(parentId)?'+' : '−');
   btn.onclick=()=>{collapsedContainers.has(parentId)?collapsedContainers.delete(parentId):collapsedContainers.add(parentId);render();};
   head.append(el('span',(pNode?.name||parentId)+' ('+items.length+')'),btn);box.append(head);
   if(!collapsedContainers.has(parentId)){for(const n of items)box.append(unit(n));}
   col.append(box);
  }
 }
 for(const [key,ids] of hidden){const b=el('button',key+' · '+ids.length+' collapsed','muted');b.onclick=()=>{for(const k of ids)expanded.add(k);render();};get('capsules').append(b);}
 for(const n of report.nodes.filter(n=>infra(id(n))&&matchesQuery(n)))dockItems.append(unit(n));
 visibleEdges=activeEdges().filter(e=>flagged(e)||(buttons.has(e.source)&&buttons.has(e.target)));
 get('channels').replaceChildren(...visibleEdges.map(channel));updateHighlight();requestAnimationFrame(draw);
}
get('toggle').onclick=()=>{showAll=!showAll;get('toggle').textContent=showAll?'Show change focus':'Expand all modules';render();};
get('show-infra').onchange=e=>{showInfra=e.target.checked;render();};
get('search').oninput=e=>{query=e.target.value.trim();render();};
get('zoom-in').onclick=()=>applyZoom(zoom+.15);get('zoom-out').onclick=()=>applyZoom(zoom-.15);
get('zoom-reset').onclick=()=>applyZoom(1);
get('zoom-fit').onclick=()=>{const sw=get('drawing').scrollWidth,cw=get('scene').clientWidth-24;if(sw>0)applyZoom(Math.min(1,cw/sw));};
get('scene').addEventListener('wheel',e=>{if(e.ctrlKey||e.metaKey){e.preventDefault();applyZoom(zoom+(e.deltaY<0?.1:-.1));}},{passive:false});
let pan=null;get('scene').addEventListener('mousedown',e=>{if(e.target.closest('button,input'))return;pan={x:e.clientX,y:e.clientY,sl:get('scene').scrollLeft,st:get('scene').scrollTop};get('scene').classList.add('panning');});
window.addEventListener('mousemove',e=>{if(!pan)return;get('scene').scrollLeft=pan.sl-(e.clientX-pan.x);get('scene').scrollTop=pan.st-(e.clientY-pan.y);});
window.addEventListener('mouseup',()=>{pan=null;get('scene').classList.remove('panning');});
for(const f of report.findings)get('diagnostics').append(el('p',f.severity+' · '+f.file+':'+f.line+' · '+f.message+' '+f.suggested_fix));
get('detail').textContent='Select a module or dependency channel to inspect its contracts and evidence.';
NAV_SCRIPT
window.addEventListener('resize',draw);render();
const debt=report.verification_debt;
if(debt&&(debt.blocked||debt.stale||debt.backlog)){get('debt').textContent='Verification debt · '+debt.stale+' stale · '+debt.blocked+' blocking · '+debt.backlog+' awaiting revalidation';}
</script></html>"""