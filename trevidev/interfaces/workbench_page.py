"""Graph editing controls added only to the live X-Ray renderer."""
CONTROLS = """
<style>
#editing{background:#fff;border:1px solid #d6dfd8;border-radius:7px;padding:16px;margin:16px 0}
#editing form{display:flex;gap:12px;align-items:end;flex-wrap:wrap}#editing label{display:grid;gap:4px;color:#465c53;font-size:13px}
#editing input,#editing select{font:inherit;border:1px solid #a8baaf;border-radius:4px;padding:7px;min-width:9em}
#editing [hidden]{display:none!important}#editing .primary{background:#265b47;color:white}
#lift{border:1px dashed #9aaba1;background:#f6f8f3;padding:8px 14px;border-radius:5px;display:inline-block}
#review-change{border-left:3px solid #406954;padding:10px 14px}#feedback{color:#734019}
.unit[data-parent]:before{content:attr(data-parent) " › ";color:#547066}
</style><section id="editing"><h2>Contract editor</h2><p id="lift">Drop here to promote one level</p>
<form id="graph-form"><label>Module<select id="module-id"></select></label>
<label>Change<select id="action"><option value="set_interface">Edit public signature</option>
<option value="promote">Promote one level</option><option value="demote">Demote into sibling</option>
<option value="reparent">Move to container</option><option value="add_edge">Allow dependency</option>
<option value="forbid_edge">Forbid dependency</option><option value="remove_edge">Remove edge</option>
<option value="set_target_path">Set target path</option><option value="set_lock">Set mutation lock</option>
<option value="create_module">Create draft module</option><option value="rename">Rename design ID</option>
<option value="remove_module">Remove module</option><option value="set_datatype">Edit data type</option>
<option value="set_oracle">Set oracle</option><option value="set_exports">Set exports</option></select></label>
<label data-actions="demote reparent add_edge forbid_edge remove_edge">Target module<select id="other-id"></select></label>
<label data-actions="set_interface">Interface ID<input id="iid" list="ids"><datalist id="ids"></datalist></label>
<label data-actions="set_interface">Qualified name<input id="qname"></label>
<label data-actions="set_interface">Signature<input id="signature"></label>
<label data-actions="set_target_path">Target path<input id="target-path"></label>
<label data-actions="forbid_edge">Rationale<input id="rationale"></label>
<label data-actions="remove_edge">Kind<select id="kind"><option>depends_on</option><option>produces</option>
<option>consumes</option><option>forbidden_dependency</option></select></label>
<label data-actions="set_lock">Lock<select id="lock-value"><option>unlocked</option><option>contract_pinned</option>
<option>append_only</option><option>frozen</option></select></label>
<label data-actions="create_module rename">New ID<input id="new-id"></label>
<label data-actions="set_datatype">Type ID<input id="dt-id"></label>
<label data-actions="set_datatype">Type Name<input id="dt-name"></label>
<label data-actions="set_oracle">Oracle ID<input id="oracle-id"></label>
<label data-actions="set_oracle">Oracle Path<input id="oracle-path"></label>
<label data-actions="set_exports">Exports (comma)<input id="exports-list"></label>
<button>Preview change</button><button id="pin-one" type="button">Pin selected module</button><button id="pin-all" type="button">Pin all drafts</button></form>
<div id="review-change" hidden><pre id="change-detail"></pre><button class="primary" id="approve-change">Approve this version</button>
<button id="cancel-change">Cancel</button></div><p id="feedback" role="status"></p></section>
"""

SCRIPT = r"""
(() => {
'use strict';
const el = id => document.getElementById(id);
const metaEl = document.querySelector('meta[name="trevidev-review-token"]');
const key = (metaEl && metaEl.getAttribute('content')) || location.hash.slice(1);
let graph, version, pending, busy = false, source;
async function request(path, data) {
 const init = data ? {method:'POST',headers:{'Content-Type':'application/json','X-TreviDev-Review':key},body:JSON.stringify(data)} : {};
 const response = await fetch(path,init);
 if(!response.ok) throw Error(await response.text());
 return response.json();
}
function guard(fn){return async e=>{try{await fn(e)}catch(error){el('feedback').textContent=error.message}}}
function nameOf(m){let labels=[m.name||m.design_id], parent=m.parent;
 while(parent){const p=graph.modules.find(x=>x.design_id===parent);if(!p)break;labels.unshift(p.name||p.design_id);parent=p.parent}
 return labels.join(' / ')}
function option(select,value,label){const o=document.createElement('option');o.value=value;o.textContent=label;select.append(o)}
function formState(){
 const op=el('action').value,m=graph.modules.find(x=>x.design_id===el('module-id').value);
 document.querySelectorAll('[data-actions]').forEach(l=>l.hidden=!l.dataset.actions.split(' ').includes(op));
 el('ids').replaceChildren();for(const i of graph.interfaces.filter(i=>i.module===m?.design_id))option(el('ids'),i.design_id,i.qualified_name);
 el('target-path').value=m?.target_path||'';el('lock-value').value=m?.mutation_lock||'unlocked';
 el('pin-one').disabled=!m||m.status==='pinned';el('iid').value='';el('qname').value='';el('signature').value='';
}
function fields(op){
 const get=id=>el(id).value,m=get('module-id'),other=get('other-id');
 const params={promote:{design_id:m},demote:{design_id:m,new_parent:other},reparent:{design_id:m,new_parent:other||null},
 set_interface:{design_id:get('iid'),module:m,qualified_name:get('qname'),signature:get('signature')},
 add_edge:{source:m,target:other},forbid_edge:{source:m,target:other,rationale:get('rationale')},
 remove_edge:{source:m,target:other,kind:get('kind')},set_target_path:{design_id:m,path:get('target-path')||null},
 set_lock:{design_id:m,lock:get('lock-value')},pin:{design_id:m,actor:'local reviewer'},
 pin_all:{actor:'local reviewer'},create_module:{design_id:get('new-id'),name:get('new-id')},
 rename:{design_id:m,new_id:get('new-id')},remove_module:{design_id:m},
 set_datatype:{design_id:get('dt-id'),module:m,name:get('dt-name')},
 set_oracle:{design_id:get('oracle-id'),path:get('oracle-path'),targets:[m]},
 set_exports:{design_id:m,exports:get('exports-list').split(',').map(s=>s.trim()).filter(Boolean)}};
 if(op==='pin_all')return {op:'pin',actor:'local reviewer'};
 return {op,...params[op]};
}
async function preview(op){
 const requestBody={operations:[op],graph_version:version};
 const result=await request('/api/preview',requestBody);
 pending={...requestBody,review_id:result.review_id};
 el('change-detail').textContent=JSON.stringify({operations:result.operations,delta:result.delta},null,2);
 el('review-change').hidden=false;
}
async function apply(){
 if(!pending)return;
 await request('/api/apply',pending);pending=null;busy=false;location.reload();
}
async function attach(){
 const state=await request('/api/graph');graph=state.graph;version=state.version;
 option(el('other-id'),'','Project root');
 for(const m of graph.modules){option(el('module-id'),m.design_id,nameOf(m));option(el('other-id'),m.design_id,nameOf(m))}
 formState();
 el('action').onchange=formState;el('module-id').onchange=formState;
 el('iid').onchange=()=>{const i=graph.interfaces.find(i=>i.design_id===el('iid').value);
 if(i){el('qname').value=i.qualified_name;el('signature').value=i.signature}};
 el('graph-form').oninput=()=>{busy=true;pending=null;el('review-change').hidden=true};
 el('graph-form').onsubmit=guard(async e=>{e.preventDefault();await preview(fields(el('action').value))});
 el('pin-one').onclick=guard(async()=>{await preview(fields('pin'));await apply()});
 el('pin-all').onclick=guard(async()=>{await preview(fields('pin_all'));await apply()});
 el('approve-change').onclick=guard(apply);
 el('cancel-change').onclick=()=>{pending=null;busy=false;el('review-change').hidden=true};
 const canvas=el('scene');canvas.prepend(el('lift'));
 const makeDraggable=()=>canvas.querySelectorAll('button.unit').forEach(b=>{
  const m=graph.modules.find(m=>m.design_id===b.title);b.draggable=Boolean(m);
  if(m?.parent){b.dataset.parent=m.parent;b.setAttribute('aria-label',nameOf(m))}});
 new MutationObserver(makeDraggable).observe(canvas,{childList:true,subtree:true});makeDraggable();
 canvas.addEventListener('click',e=>{const b=e.target.closest('.unit');if(b){el('module-id').value=b.title;formState()}});
 canvas.addEventListener('dragstart',e=>{const b=e.target.closest('.unit');if(b)e.dataTransfer.setData('text/plain',b.title)});
 for(const area of [canvas,el('lift')]){
  area.ondragover=e=>e.preventDefault();
  area.ondrop=guard(async e=>{e.preventDefault();e.stopPropagation();const id=e.dataTransfer.getData('text/plain');
   if(area===el('lift'))return preview({op:'promote',design_id:id});
   const dst=e.target.closest('.unit')?.title,a=graph.modules.find(m=>m.design_id===id),b=graph.modules.find(m=>m.design_id===dst);
   if(a&&b&&id!==dst)await preview({op:a.parent===b.parent?'demote':'reparent',design_id:id,new_parent:dst});
  });
 }
 const initial=JSON.parse(el('model').textContent);
 const measured=initial.progress,change=initial.burn_down?.change;
 if(measured.total){const bar=document.createElement('progress');bar.max=measured.total;bar.value=measured.matched;
  bar.setAttribute('aria-label','Matched contracts');el('metrics').append(bar)}
 if(change){const trend=document.createElement('span');trend.textContent='Since baseline: '+
  (change.forbidden_edges>0?'+':'')+change.forbidden_edges+' conflicting edges, '+
  (change.unowned_files>0?'+':'')+change.unowned_files+' unowned files';el('metrics').append(trend)}
 source=new EventSource('/api/events');
 source.addEventListener('snapshot',e=>{const s=JSON.parse(e.data);
  if(s.tree!==initial.snapshot_identity||s.branch!==initial.baseline_ref){
   if(busy||pending){el('feedback').textContent='Workspace changed. Refresh before approving.'}
   else {source.close();const button=document.createElement('button');button.textContent='Open updated snapshot';
    button.onclick=()=>location.reload();(el('navigator')||el('metrics')).prepend(button)}
  }
 });
}
guard(attach)();
})();
"""

LIVE_HOST_BRIDGE_SCRIPT = r"""
(() => {
'use strict';
const metaEl = document.querySelector('meta[name="trevidev-review-token"]');
const key = (metaEl && metaEl.getAttribute('content')) || location.hash.slice(1);
if (key && location.hash.slice(1) !== key) {
  try { history.replaceState(null, '', '#' + key); } catch (_) {}
}
const stagedOps = [];
let graphVersion = null;
let initialRenderer = 'simple';
try {
  const el = document.getElementById('trevidev-viewer-payload');
  if (el && el.textContent) {
    const parsed = JSON.parse(el.textContent);
    if (parsed && typeof parsed.renderer === 'string' && parsed.renderer) initialRenderer = parsed.renderer;
  }
} catch (_) {}

async function req(path, body) {
  const init = body
    ? { method: 'POST', headers: { 'Content-Type': 'application/json', 'X-TreviDev-Review': key }, body: JSON.stringify(body) }
    : {};
  const res = await fetch(path, init);
  if (!res.ok) {
    if (res.status === 409) graphVersion = null;
    throw new Error(await res.text());
  }
  return res.json();
}

async function ensureVersion() {
  if (!graphVersion) {
    const state = await req('/api/graph');
    graphVersion = state.version;
  }
  return graphVersion;
}

window.TREVIDEV_HOST = {
  capabilities: {
    mode: 'live',
    can_export_delta: true,
    can_preview: true,
    can_commit: true,
    can_subscribe: true,
    can_approve_governance: false,
    can_sync_folders: false
  },
  async getPayload(base) {
    const q = base ? '&base=' + encodeURIComponent(base) : '';
    return req('/api/payload?renderer=' + encodeURIComponent(initialRenderer) + q);
  },
  async getGraph() {
    return req('/api/graph');
  },
  getStagedOps() {
    return stagedOps.slice();
  },
  stageOp(op) {
    stagedOps.push(op);
    return stagedOps.slice();
  },
  removeStagedOp(index) {
    if (index >= 0 && index < stagedOps.length) stagedOps.splice(index, 1);
    return stagedOps.slice();
  },
  clearStagedOps() {
    stagedOps.length = 0;
    return [];
  },
  async previewDelta(ops) {
    const list = Array.isArray(ops) && ops.length ? ops : stagedOps;
    const version = await ensureVersion();
    return req('/api/preview', { operations: list, graph_version: version });
  },
  async commitDelta(ops, reviewId) {
    const hasExplicitOps = Array.isArray(ops) && ops.length > 0;
    const list = hasExplicitOps ? ops : stagedOps;
    const version = await ensureVersion();
    let rid = reviewId || null;
    if (!rid) {
      const preview = await req('/api/preview', { operations: list, graph_version: version });
      rid = preview.review_id;
    }
    const res = await req('/api/apply', { operations: list, review_id: rid, graph_version: version });
    graphVersion = null;
    if (!hasExplicitOps) stagedOps.length = 0;
    return res;
  },
  subscribe(onSnapshot) {
    const es = new EventSource('/api/events');
    es.addEventListener('snapshot', e => {
      try { onSnapshot(JSON.parse(e.data)); } catch (_) {}
    });
    return () => es.close();
  },
  async governanceAction(action) {
    return { ok: false, mode: 'live', action, message: 'Phase 3 governance actions are not yet enabled on workbench.' };
  },
  async runAgentTask(prompt, targetModule, mode) {
    return req('/api/agent/run', { prompt, target_module: targetModule || null, mode: mode || 'plan_graph' });
  },
  async getAgentStatus(taskId) {
    const q = taskId ? '?task_id=' + encodeURIComponent(taskId) : '';
    return req('/api/agent/status' + q);
  },
  async cancelAgentTask(taskId) {
    return req('/api/agent/cancel', { task_id: taskId || null });
  },
  async resetAgentSession() {
    return req('/api/agent/reset', {});
  },
  async removeQueuedWish(taskId) {
    return req('/api/agent/queue/remove', { task_id: taskId });
  },
  async listSnapshots() {
    return req('/api/snapshots');
  },
  async saveSnapshot(label) {
    return req('/api/snapshots/save', { label: label || '' });
  },
  async restoreSnapshot(snapshotId) {
    return req('/api/snapshots/restore', { snapshot_id: snapshotId });
  },
  async deleteSnapshot(snapshotId) {
    return req('/api/snapshots/delete', { snapshot_id: snapshotId });
  },
  async listProjects() {
    return req('/api/projects');
  },
  async browseDirectory(path) {
    const q = path ? '?path=' + encodeURIComponent(path) : '';
    return req('/api/projects/browse' + q);
  },
  async openProject(path) {
    const res = await req('/api/projects/open', { path });
    graphVersion = null;
    stagedOps.length = 0;
    return res;
  }
};
})();
"""
