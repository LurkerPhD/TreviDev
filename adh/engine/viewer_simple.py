"""Temporary self-contained HTML viewer implementing ViewerRenderer ('simple')."""
from __future__ import annotations

from adh.engine.viewer import VIEWER_PAYLOAD_ELEMENT_ID, ViewerPayload, safe_json_for_script


class SimpleViewerRenderer:
    """Temporary decoupled SVG/HTML architecture viewer with offline GraphOp stub bridge."""

    name: str = "simple"
    description: str = "Temporary decoupled SVG/HTML architecture viewer with offline GraphOp stub bridge"

    def render(self, payload: ViewerPayload) -> str:
        """Render a self-contained HTML page embedding ViewerPayload v1."""
        safe = safe_json_for_script(payload)
        return _PAGE.replace("__PAYLOAD_ID__", VIEWER_PAYLOAD_ELEMENT_ID).replace("__PAYLOAD_DATA__", safe)


_PAGE = r"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>ADH · Architecture Viewer</title>
<style>
:root{
  --bg:#f4f7f5;--surface:#ffffff;--surface-alt:#f8fbf9;--border:#d4e0d9;--border-strong:#a9bdb2;
  --text:#162621;--muted:#526960;--accent:#1f6f5b;--accent-soft:#e1f1eb;
  --info:#275d8a;--warn:#a66310;--warn-bg:#fff7e6;--bad:#a82c26;--bad-bg:#fff0ef;
  --assumed:#9a7b3e;--pinned:#1f6f5b;--frozen:#2a557c;
}
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--text);font:13.5px/1.45 system-ui,-apple-system,Segoe UI,Roboto,sans-serif}
code,pre{font-family:ui-monospace,SFMono-Regular,Menlo,Consolas,monospace;overflow-wrap:anywhere;white-space:pre-wrap}
button,input,select{font:inherit}
button,summary{cursor:pointer}
button{background:var(--surface);color:var(--text);border:1px solid var(--border-strong);border-radius:6px;padding:5px 10px;transition:background .12s,border-color .12s}
button:hover{background:#eef5f1}
button:disabled{opacity:.45;cursor:not-allowed}
button.primary{background:var(--accent);color:#fff;border-color:var(--accent)}
button.primary:hover{background:#185848}
button.danger{background:var(--bad-bg);color:var(--bad);border-color:#d89c98}
button:focus-visible,input:focus-visible,select:focus-visible{outline:2px solid var(--info);outline-offset:1px}
header{background:var(--surface);border-bottom:1px solid var(--border);padding:12px 20px;display:flex;align-items:center;justify-content:space-between;gap:12px;flex-wrap:wrap}
.brand{display:flex;flex-direction:column;gap:3px}
.brand-row{display:flex;align-items:center;gap:8px;flex-wrap:wrap}
h1{font-size:19px;letter-spacing:-.02em;margin:0}
h2{font-size:15px;margin:0}
h3{font-size:11.5px;text-transform:uppercase;letter-spacing:.05em;color:var(--muted);margin:0 0 6px}
.pill{display:inline-flex;align-items:center;gap:4px;padding:2px 7px;border-radius:999px;font-size:11px;font-weight:600;background:var(--accent-soft);color:var(--accent);border:1px solid #c3dfd4}
.pill.live{background:#e4effa;color:var(--info);border-color:#bfd7ee}
.pill.temp{background:#f3efe4;color:#745c26;border-color:#dfd3b6}
.subline{font-size:12px;color:var(--muted)}
.toolbar{display:flex;align-items:center;gap:8px;flex-wrap:wrap}
#search{border:1px solid var(--border-strong);border-radius:6px;padding:5px 10px;min-width:210px;background:var(--surface)}
.zoom-group{display:inline-flex;align-items:center;border:1px solid var(--border-strong);border-radius:6px;background:var(--surface);overflow:hidden}
.zoom-group button{border:none;border-radius:0;padding:5px 8px;font-weight:600}
.zoom-group button+button{border-left:1px solid var(--border)}
.chk{display:inline-flex;align-items:center;gap:4px;font-size:12.5px;color:var(--text);user-select:none}
main{max-width:1720px;margin:0 auto;padding:14px 20px 24px}
#metrics{display:grid;grid-template-columns:repeat(auto-fit,minmax(145px,1fr));gap:10px;margin-bottom:12px}
.metric-card{background:var(--surface);border:1px solid var(--border);border-radius:8px;padding:8px 12px}
.metric-card .k{font-size:11px;text-transform:uppercase;letter-spacing:.04em;color:var(--muted)}
.metric-card .v{font-size:17px;font-weight:700;margin-top:2px}
.metric-card.bad .v{color:var(--bad)}
.metric-card.warn .v{color:var(--warn)}
.workspace{display:grid;grid-template-columns:minmax(0,2.7fr) minmax(340px,1.05fr);gap:14px;align-items:start}
.canvas-shell{background:var(--surface);border:1px solid var(--border);border-radius:9px;overflow:hidden;display:flex;flex-direction:column}
.canvas-bar{display:flex;justify-content:space-between;align-items:center;gap:8px;padding:8px 12px;background:var(--surface-alt);border-bottom:1px solid var(--border);font-size:12px;color:var(--muted)}
#scene{position:relative;overflow:auto;height:74vh;min-height:460px;cursor:grab;background:radial-gradient(circle at 1px 1px,#e3ebe6 1px,transparent 0);background-size:20px 20px}
#scene.panning{cursor:grabbing}
#drawing{position:relative;width:max-content;min-width:100%;padding:18px;transform-origin:0 0}
#edges-svg{position:absolute;inset:0;pointer-events:none;z-index:1;overflow:visible}
#edges-svg .edge-hit{pointer-events:stroke;cursor:pointer}
#lanes{position:relative;z-index:2;display:flex;gap:34px;align-items:flex-start}
.lane{min-width:225px;max-width:270px;background:rgba(248,251,249,.94);border:1px solid var(--border);border-radius:8px;padding:10px;display:flex;flex-direction:column;gap:9px}
.lane-head{display:flex;justify-content:space-between;align-items:center;font-size:11.5px;font-weight:700;text-transform:uppercase;letter-spacing:.05em;color:var(--muted)}
.container-box{border:1px solid #bfd1c7;background:#eff5f1;border-radius:7px;padding:7px;display:flex;flex-direction:column;gap:6px}
.container-head{display:flex;justify-content:space-between;align-items:center;gap:6px;font-size:12px;font-weight:600;color:#23443b}
.container-head button{padding:1px 6px;font-size:11px}
.unit{display:flex;flex-direction:column;align-items:stretch;gap:4px;width:100%;text-align:left;padding:8px 9px;border-radius:7px;background:var(--surface);border:1.5px solid var(--border-strong);transition:opacity .14s,box-shadow .14s}
.unit.pinned{border:2px solid var(--pinned)}
.unit.assumed{border:2px dashed var(--assumed)}
.unit.frozen{border-color:var(--frozen)}
.unit.warn{border-color:var(--warn);background:var(--warn-bg)}
.unit.bad{border-color:var(--bad);background:var(--bad-bg)}
.unit.selected{box-shadow:0 0 0 3px rgba(39,93,138,.45)}
.unit.neighbor{box-shadow:0 0 0 2px rgba(31,111,91,.45)}
.unit.dimmed{opacity:.24}
.unit-title{font-weight:650;font-size:13px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.unit-meta{display:flex;gap:4px;flex-wrap:wrap}
.badge{display:inline-block;padding:1px 5px;border-radius:4px;font-size:10.5px;font-weight:600;background:#e8f0ec;color:#27473e}
.badge.cpp{background:#e6ecf8;color:#26427a}
.badge.pure{background:#dff3ea;color:#17593d}
.badge.ok{background:#dff3ea;color:#17593d}
.badge.warn{background:#ffefd1;color:#8a5108}
.badge.bad{background:#fde2e0;color:#992520}
.badge.info{background:#e4effa;color:#275d8a}
#dock{position:relative;z-index:2;margin-top:24px;padding-top:12px;border-top:1px dashed var(--border-strong)}
#dock-items{display:flex;flex-wrap:wrap;gap:8px;margin-top:6px}
#dock-items .unit{width:auto;min-width:175px;max-width:235px}
#capsules{position:relative;z-index:2;margin-top:12px;display:flex;flex-wrap:wrap;gap:6px}
#capsules button{font-size:11.5px;padding:3px 8px}
aside{background:var(--surface);border:1px solid var(--border);border-radius:9px;display:flex;flex-direction:column;max-height:calc(74vh + 36px);position:sticky;top:12px;overflow:hidden}
.tabs{display:flex;border-bottom:1px solid var(--border);background:var(--surface-alt)}
.tab{flex:1;border:none;border-radius:0;background:transparent;padding:9px 8px;font-size:12.5px;font-weight:600;color:var(--muted)}
.tab.active{color:var(--accent);background:var(--surface);box-shadow:inset 0 -2px 0 var(--accent)}
.aside-body{padding:12px 14px;overflow:auto;flex:1}
.section{margin-top:12px;padding-top:10px;border-top:1px solid #e6eee9}
.row{border:1px solid #e1eae4;border-radius:6px;padding:6px 8px;margin:5px 0;background:#fafcfa;font-size:12px}
.row.bad{border-color:#eab5b2;background:var(--bad-bg)}
.row.warn{border-color:#edd19d;background:var(--warn-bg)}
.action-box{background:#f5f9f7;border:1px solid var(--border);border-radius:7px;padding:8px 10px;margin-top:8px;display:flex;flex-direction:column;gap:7px}
.action-row{display:flex;gap:6px;flex-wrap:wrap;align-items:center}
.action-row select,.action-row input{padding:4px 7px;border:1px solid var(--border-strong);border-radius:5px;background:var(--surface);font-size:12px}
.channel-btn{display:block;width:100%;text-align:left;font-size:12px;margin:4px 0;padding:6px 8px}
.channel-btn.bad{border-color:#d89c98;background:var(--bad-bg)}
.channel-btn.warn{border-color:#dfbe83;background:var(--warn-bg)}
.empty{color:var(--muted);font-size:12.5px;padding:8px 0}
.code-box{background:#f5f7f6;border:1px solid var(--border);border-radius:6px;padding:8px;font-size:11.5px;max-height:210px;overflow:auto}
@media(max-width:960px){.workspace{grid-template-columns:1fr}aside{position:static;max-height:none}#scene{height:60vh}}
</style>
</head>
<body>
<header>
  <div class="brand">
    <div class="brand-row">
      <h1>ADH · Architecture Viewer</h1>
      <span class="pill temp" id="renderer-pill">simple · v1</span>
      <span class="pill" id="host-mode-pill">offline stub</span>
    </div>
    <div class="subline" id="snapshot-meta"></div>
  </div>
  <div class="toolbar">
    <input id="search" type="search" placeholder="Filter modules, files, symbols...">
    <div class="zoom-group">
      <button id="zoom-out" type="button" title="Zoom out">−</button>
      <button id="zoom-reset" type="button" title="Reset zoom">100%</button>
      <button id="zoom-in" type="button" title="Zoom in">+</button>
      <button id="zoom-fit" type="button" title="Fit width">Fit</button>
    </div>
    <label class="chk"><input id="show-all" type="checkbox"> Show all</label>
    <label class="chk"><input id="show-infra" type="checkbox"> Infra edges</label>
    <label class="chk"><input id="show-labels" type="checkbox"> Edge labels</label>
    <button id="delta-tab-btn" type="button">Draft Delta (<span id="delta-count">0</span>)</button>
  </div>
</header>
<main>
  <section id="metrics" aria-label="Objective snapshot measurements"></section>
  <div class="workspace">
    <section class="canvas-shell" aria-label="Architecture projection">
      <div class="canvas-bar">
        <span id="canvas-status">Click a module or edge to inspect. Drag background to pan.</span>
        <span id="legend">🔒 pinned · ✨ draft · ❄️ frozen · red/amber = drift or guardrail</span>
      </div>
      <div id="scene">
        <div id="drawing">
          <svg id="edges-svg" xmlns="http://www.w3.org/2000/svg"></svg>
          <div id="lanes"></div>
          <div id="capsules"></div>
          <div id="dock"></div>
        </div>
      </div>
    </section>
    <aside aria-live="polite">
      <div class="tabs">
        <button class="tab active" data-tab="inspect" type="button">Inspect</button>
        <button class="tab" data-tab="overview" type="button">Overview &amp; SAR</button>
        <button class="tab" data-tab="delta" type="button">Draft Delta</button>
      </div>
      <div class="aside-body" id="aside-body"></div>
    </aside>
  </div>
</main>
<script type="application/json" id="__PAYLOAD_ID__">__PAYLOAD_DATA__</script>
<!-- ADH_HOST_BOOTSTRAP -->
<script>
'use strict';
(() => {
  const payloadEl = document.getElementById('__PAYLOAD_ID__');
  const payload = JSON.parse(payloadEl.textContent || '{}');
  const report = payload.report || {};

  function createOfflineStubHost(initialPayload) {
    const stagedOps = [];
    const caps = Object.assign({
      mode: 'offline',
      can_export_delta: true,
      can_preview: false,
      can_commit: false,
      can_subscribe: false,
      can_approve_governance: false,
      can_sync_folders: false
    }, initialPayload.capabilities || {});
    return {
      capabilities: caps,
      async getPayload() { return initialPayload; },
      getStagedOps() { return stagedOps.slice(); },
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
        const list = Array.isArray(ops) ? ops : stagedOps;
        return {
          ok: true,
          mode: 'offline_stub',
          operations: list,
          summary: { count: list.length, ops: list.map(o => o.op) },
          message: 'Offline stub preview: export delta.json and run adh graph apply-delta --approve to validate and commit.'
        };
      },
      async commitDelta(ops) {
        const list = Array.isArray(ops) ? ops : stagedOps;
        const deltaJson = JSON.stringify(list, null, 2);
        return {
          ok: true,
          mode: 'offline_stub',
          operations: list,
          delta_json: deltaJson,
          cli_command: 'adh graph apply-delta delta.json --approve',
          message: 'Generated declarative GraphOp[] delta for offline CLI application.'
        };
      },
      subscribe() { return () => {}; },
      async governanceAction(action) {
        return {
          ok: false,
          mode: 'offline_stub',
          action,
          message: 'Governance actions require live workbench host or CLI.'
        };
      }
    };
  }

  if (!window.ADH_HOST) {
    window.ADH_HOST = createOfflineStubHost(payload);
  }
  const host = window.ADH_HOST;

  window.ADH_VIEWER_API = {
    schemaVersion: payload.schema_version || '1.0',
    renderer: payload.renderer || 'simple',
    getPayload: () => payload,
    getHost: () => window.ADH_HOST
  };

  const get = id => document.getElementById(id);
  const el = (tag, text, cls) => {
    const node = document.createElement(tag);
    if (text !== undefined && text !== null) node.textContent = String(text);
    if (cls) node.className = cls;
    return node;
  };
  const svgEl = (tag, attrs) => {
    const node = document.createElementNS('http://www.w3.org/2000/svg', tag);
    for (const [k, v] of Object.entries(attrs || {})) node.setAttribute(k, String(v));
    return node;
  };

  const nodes = Array.isArray(report.nodes) ? report.nodes : [];
  const edges = Array.isArray(report.edges) ? report.edges : [];
  const mappings = Array.isArray(report.mappings) ? report.mappings : [];
  const findings = Array.isArray(report.findings) ? report.findings : [];
  const cycles = Array.isArray(report.cycles) ? report.cycles : [];
  const godNodes = Array.isArray(report.god_nodes) ? report.god_nodes : [];
  const sar = report.sar && typeof report.sar === 'object' ? report.sar : {};
  const bridgeSet = new Set(Array.isArray(sar.bridge_nodes) ? sar.bridge_nodes : []);
  const godSet = new Set(godNodes);
  const byId = new Map(nodes.map(n => [n.design_id, n]));
  const infra = k => byId.get(k)?.module_role === 'infrastructure' || Boolean(byId.get(k)?.is_support_base);
  const flagged = e => Array.isArray(e.issues) && e.issues.length > 0;
  const severe = e => Array.isArray(e.issues) && e.issues.some(i => i.severity === 'hard_block');

  const focus = new Set(Array.isArray(report.focus) ? report.focus : []);
  const expanded = new Set(focus);
  const graphDelta = report.graph_delta || {};
  const changedContracts = new Set([
    ...(graphDelta.added || []),
    ...(graphDelta.removed || []),
    ...Object.keys(graphDelta.modified || {})
  ]);
  for (const m of mappings) {
    if (changedContracts.has(m.design_id)) focus.add(m.module);
  }
  const owners = new Map();
  const problems = new Map();
  for (const n of nodes) {
    for (const m of n.members || []) {
      const p = String(m).split('::')[0];
      if (!owners.has(p)) owners.set(p, new Set());
      owners.get(p).add(n.design_id);
    }
  }
  for (const f of findings) {
    for (const k of owners.get(f.file) || []) {
      if (!problems.has(k)) problems.set(k, []);
      problems.get(k).push(f);
      focus.add(k);
      expanded.add(k);
    }
  }
  for (const e of edges) {
    if (focus.has(e.source)) expanded.add(e.target);
    if (focus.has(e.target)) expanded.add(e.source);
  }
  if (!expanded.size) {
    for (const k of cycles.flat().slice(0, 12)) expanded.add(k);
    for (const n of nodes) {
      if (expanded.size >= 24) break;
      if (!infra(n.design_id)) expanded.add(n.design_id);
    }
  }

  const layerOrder = Array.isArray(report.graph_layers) ? report.graph_layers : [];
  const lanes = [...new Set(nodes.filter(n => !infra(n.design_id)).map(n => n.lane || 'Domain'))].sort((a, b) => {
    const ia = layerOrder.indexOf(a);
    const ib = layerOrder.indexOf(b);
    return (ia === -1 ? 1e9 : ia) - (ib === -1 ? 1e9 : ib) || a.localeCompare(b);
  });

  const state = {
    tab: 'inspect',
    selectedNode: null,
    selectedEdge: null,
    showAll: nodes.length <= 24,
    showInfra: false,
    showLabels: false,
    query: '',
    zoom: 1,
    collapsedContainers: new Set(),
    buttons: new Map(),
    visibleEdges: [],
    lastPreview: null,
    lastCommit: null
  };
  get('show-all').checked = state.showAll;

  get('renderer-pill').textContent = (payload.renderer || 'simple') + ' · v' + (payload.schema_version || '1.0');
  const modePill = get('host-mode-pill');
  const isLive = host.capabilities?.mode === 'live';
  modePill.textContent = isLive ? 'live workbench' : 'offline stub';
  if (isLive) modePill.classList.add('live');

  const metaParts = ['Snapshot ' + String(report.snapshot_identity || 'unknown').slice(0, 12)];
  if (report.baseline_ref) metaParts.push('Branch ' + report.baseline_ref);
  if (report.spec_revision !== undefined) metaParts.push('spec_rev ' + report.spec_revision);
  get('snapshot-meta').textContent = metaParts.join(' · ');

  function renderMetrics() {
    const prog = report.progress || {};
    const mods = report.modalities || {};
    const cards = [
      ['Contracts', `${prog.matched ?? 0} / ${prog.total ?? 0}`, ''],
      ['Forbidden Edges', String(prog.forbidden_edges ?? 0), (prog.forbidden_edges || 0) > 0 ? 'bad' : ''],
      ['Unowned Files', String(prog.unowned_files ?? 0), (prog.unowned_files || 0) > 0 ? 'warn' : ''],
      ['Cycles (SCC)', String(cycles.length), cycles.length > 0 ? 'warn' : ''],
      ['Unknown Modalities', String(mods.unknown ?? 0), (mods.unknown || 0) > 0 ? 'warn' : ''],
      ['SAR TurboMQ', sar.turbo_mq !== undefined ? Number(sar.turbo_mq).toFixed(3) : 'n/a', '']
    ];
    const box = get('metrics');
    box.replaceChildren();
    for (const [k, v, cls] of cards) {
      const card = el('div', null, 'metric-card ' + cls);
      card.append(el('div', k, 'k'), el('div', v, 'v'));
      box.append(card);
    }
  }

  function activeEdges() {
    return edges.filter(e => state.showInfra || (!infra(e.target) && !infra(e.source)) || flagged(e));
  }

  function matchesQuery(n) {
    if (!state.query) return true;
    const q = state.query.toLowerCase();
    return (
      n.design_id.toLowerCase().includes(q) ||
      (n.name || '').toLowerCase().includes(q) ||
      (n.members || []).some(m => String(m).toLowerCase().includes(q)) ||
      (n.interfaces || []).some(i => i.qualified_name.toLowerCase().includes(q))
    );
  }

  function stageAndRefresh(op) {
    host.stageOp(op);
    state.lastPreview = null;
    state.lastCommit = null;
    get('delta-count').textContent = String(host.getStagedOps().length);
    if (state.tab === 'delta') renderAside();
  }

  function unitCard(n) {
    const k = n.design_id;
    const hits = problems.get(k) || [];
    const relEdges = activeEdges().filter(e => e.source === k || e.target === k);
    const isBad = relEdges.some(severe) || hits.some(h => h.severity === 'hard_block');
    const isWarn = relEdges.some(flagged) || hits.length > 0;
    const lockPrefix = ['frozen', 'append_only'].includes(n.mutation_lock)
      ? '❄️ '
      : (n.contract_origin === 'human_pinned' || n.status === 'pinned') ? '🔒 ' : '✨ ';
    const statusCls = (n.contract_origin === 'human_pinned' || n.status === 'pinned') ? 'pinned' : 'assumed';
    const lockCls = n.mutation_lock === 'frozen' ? 'frozen' : '';
    const sevCls = isBad ? 'bad' : isWarn ? 'warn' : '';

    const btn = el('button', null, ['unit', statusCls, lockCls, sevCls].filter(Boolean).join(' '));
    btn.type = 'button';
    btn.title = k;
    btn.append(el('div', lockPrefix + (n.name || k), 'unit-title'));

    const meta = el('div', null, 'unit-meta');
    meta.append(el('span', (n.language || 'py').toUpperCase(), 'badge ' + (n.language === 'cpp' ? 'cpp' : '')));
    if (n.effect_purity === 'pure') meta.append(el('span', 'pure', 'badge pure'));
    const fnCount = (n.interfaces || []).length;
    const dtCount = (n.data_types || []).length;
    if (fnCount || dtCount) meta.append(el('span', `${fnCount}fn ${dtCount}dt`, 'badge'));
    meta.append(el('span', `${(n.members || []).length}f`, 'badge'));
    if (godSet.has(k)) meta.append(el('span', 'god', 'badge warn'));
    if (bridgeSet.has(k)) meta.append(el('span', 'bridge', 'badge info'));
    btn.append(meta);
    btn.onclick = () => selectNode(k);
    state.buttons.set(k, btn);
    return btn;
  }

  function drawEdges() {
    const svg = get('edges-svg');
    const drawing = get('drawing');
    const box = drawing.getBoundingClientRect();
    const w = Math.max(drawing.scrollWidth, 100);
    const h = Math.max(drawing.scrollHeight, 100);
    svg.setAttribute('width', String(w));
    svg.setAttribute('height', String(h));
    svg.setAttribute('viewBox', `0 0 ${w} ${h}`);
    svg.replaceChildren();

    const defs = svgEl('defs');
    for (const [id, color] of [['teal', '#3a7a6b'], ['blue', '#275d8a'], ['warn', '#b37618'], ['bad', '#b0302a']]) {
      const marker = svgEl('marker', {
        id: 'arrow-' + id, viewBox: '0 0 10 10', refX: '8.5', refY: '5',
        markerWidth: '6', markerHeight: '6', orient: 'auto-start-reverse'
      });
      marker.append(svgEl('path', { d: 'M 0 1.5 L 8.5 5 L 0 8.5 z', fill: color }));
      defs.append(marker);
    }
    svg.append(defs);

    const activeEdgeKey = state.selectedEdge ? `${state.selectedEdge.source}->${state.selectedEdge.target}` : null;
    for (const e of state.visibleEdges) {
      const a = state.buttons.get(e.source)?.getBoundingClientRect();
      const b = state.buttons.get(e.target)?.getBoundingClientRect();
      if (!a || !b) continue;
      const sameCol = Math.abs(b.left - a.left) < 4;
      const right = b.left > a.left;
      const x1 = ((sameCol || right ? a.right : a.left) - box.left) / state.zoom;
      const y1 = (a.top + a.height / 2 - box.top) / state.zoom;
      const x2 = ((sameCol || !right ? b.right : b.left) - box.left) / state.zoom;
      const y2 = (b.top + b.height / 2 - box.top) / state.zoom;
      const dx = sameCol ? 42 : Math.max(36, Math.abs(x2 - x1) * 0.45);
      const cx1 = sameCol ? x1 + dx : x1 + (right ? dx : -dx);
      const cx2 = sameCol ? x2 + dx : x2 + (right ? -dx : dx);
      const d = `M ${x1.toFixed(1)} ${y1.toFixed(1)} C ${cx1.toFixed(1)} ${y1.toFixed(1)}, ${cx2.toFixed(1)} ${y2.toFixed(1)}, ${x2.toFixed(1)} ${y2.toFixed(1)}`;

      const isEdgeSelected = activeEdgeKey === `${e.source}->${e.target}`;
      const touchesNode = state.selectedNode && (e.source === state.selectedNode || e.target === state.selectedNode);
      const related = isEdgeSelected || touchesNode;
      const opacity = (state.selectedNode || activeEdgeKey) ? (related ? 1 : 0.12) : 0.85;
      const tone = severe(e) ? 'bad' : flagged(e) ? 'warn' : (e.target === state.selectedNode ? 'blue' : 'teal');
      const color = tone === 'bad' ? '#b0302a' : tone === 'warn' ? '#b37618' : tone === 'blue' ? '#275d8a' : '#3a7a6b';
      const width = related ? 2.5 : (flagged(e) ? 2.1 : 1.35);

      const path = svgEl('path', {
        d, fill: 'none', stroke: color, 'stroke-width': width,
        'stroke-opacity': opacity, 'marker-end': `url(#arrow-${tone})`
      });
      if (flagged(e)) path.setAttribute('stroke-dasharray', '5 3');
      const hit = svgEl('path', {
        d, fill: 'none', stroke: 'transparent', 'stroke-width': 12, class: 'edge-hit'
      });
      hit.onclick = ev => { ev.stopPropagation(); selectEdge(e); };
      svg.append(path, hit);

      if (state.showLabels && (related || state.visibleEdges.length <= 28)) {
        const lx = (x1 + 3 * cx1 + 3 * cx2 + x2) / 8;
        const ly = (y1 + 3 * y1 + 3 * y2 + y2) / 8 - 4;
        const lbl = svgEl('text', {
          x: lx.toFixed(1), y: ly.toFixed(1), fill: color,
          'font-size': '10.5', 'font-weight': '600', 'text-anchor': 'middle', 'fill-opacity': opacity
        });
        lbl.textContent = e.payload_types?.length ? e.payload_types[0] : String(e.count || '');
        svg.append(lbl);
      }
    }
  }

  function updateHighlights() {
    const active = state.selectedNode;
    const edge = state.selectedEdge;
    const neigh = new Set();
    if (active) {
      neigh.add(active);
      for (const e of state.visibleEdges) {
        if (e.source === active) neigh.add(e.target);
        if (e.target === active) neigh.add(e.source);
      }
    } else if (edge) {
      neigh.add(edge.source);
      neigh.add(edge.target);
    }
    const filtering = neigh.size > 0;
    for (const [k, btn] of state.buttons) {
      btn.classList.toggle('selected', k === active);
      btn.classList.toggle('neighbor', filtering && k !== active && neigh.has(k));
      btn.classList.toggle('dimmed', filtering && !neigh.has(k));
    }
    drawEdges();
  }

  function renderCanvas() {
    state.buttons.clear();
    get('lanes').replaceChildren();
    get('capsules').replaceChildren();
    const dock = get('dock');
    dock.replaceChildren(el('h3', 'Infrastructure & Support Base'));
    const dockItems = el('div', null, 'items');
    dockItems.id = 'dock-items';
    dock.append(dockItems);

    const childrenByParent = new Map();
    for (const n of nodes) {
      if (n.parent) {
        if (!childrenByParent.has(n.parent)) childrenByParent.set(n.parent, []);
        childrenByParent.get(n.parent).push(n);
      }
    }
    const parents = new Set(childrenByParent.keys());
    const hidden = new Map();

    for (const lane of lanes) {
      const col = el('section', null, 'lane');
      const head = el('div', null, 'lane-head');
      const laneNodes = nodes.filter(n => (n.lane || 'Domain') === lane && !infra(n.design_id) && !parents.has(n.design_id) && matchesQuery(n));
      head.append(el('span', lane), el('span', String(laneNodes.length)));
      col.append(head);
      get('lanes').append(col);

      const groups = new Map();
      for (const n of laneNodes) {
        if (!state.showAll && !state.query && !expanded.has(n.design_id)) {
          const key = n.parent || lane;
          if (!hidden.has(key)) hidden.set(key, []);
          hidden.get(key).push(n.design_id);
          continue;
        }
        const key = n.parent || '';
        if (!groups.has(key)) groups.set(key, []);
        groups.get(key).push(n);
      }

      for (const [parentId, items] of groups) {
        if (!parentId) {
          for (const item of items) col.append(unitCard(item));
          continue;
        }
        const pNode = byId.get(parentId);
        const box = el('div', null, 'container-box');
        const cHead = el('div', null, 'container-head');
        const titleBtn = el('button', `${pNode?.name || parentId} (${items.length})`, '');
        titleBtn.type = 'button';
        titleBtn.style.border = 'none';
        titleBtn.style.background = 'transparent';
        titleBtn.style.padding = '0';
        titleBtn.style.fontWeight = '700';
        titleBtn.onclick = () => selectNode(parentId);
        const toggleBtn = el('button', state.collapsedContainers.has(parentId) ? '+' : '−');
        toggleBtn.type = 'button';
        toggleBtn.onclick = () => {
          if (state.collapsedContainers.has(parentId)) state.collapsedContainers.delete(parentId);
          else state.collapsedContainers.add(parentId);
          renderCanvas();
        };
        cHead.append(titleBtn, toggleBtn);
        box.append(cHead);
        if (!state.collapsedContainers.has(parentId)) {
          for (const item of items) box.append(unitCard(item));
        }
        col.append(box);
      }
    }

    for (const n of nodes.filter(x => infra(x.design_id) && !parents.has(x.design_id) && matchesQuery(x))) {
      dockItems.append(unitCard(n));
    }
    if (!dockItems.childElementCount) dock.hidden = true;
    else dock.hidden = false;

    for (const [groupKey, ids] of hidden) {
      const cap = el('button', `+ ${ids.length} hidden in ${groupKey}`);
      cap.type = 'button';
      cap.onclick = () => {
        for (const id of ids) expanded.add(id);
        renderCanvas();
      };
      get('capsules').append(cap);
    }

    state.visibleEdges = activeEdges().filter(e => state.buttons.has(e.source) && state.buttons.has(e.target));
    get('canvas-status').textContent = `${state.buttons.size} visible modules · ${state.visibleEdges.length} visible edges`;
    requestAnimationFrame(updateHighlights);
  }

  function channelRow(e) {
    const payloadStr = e.payload_types?.length ? ` · ${e.payload_types.join(', ')}` : '';
    const lbl = `${e.source} → ${e.target}${payloadStr} (${e.count})`;
    const btn = el('button', lbl, 'channel-btn ' + (severe(e) ? 'bad' : flagged(e) ? 'warn' : ''));
    btn.type = 'button';
    btn.onclick = () => selectEdge(e);
    return btn;
  }

  function renderNodeInspector(box, k) {
    const n = byId.get(k);
    if (!n) return;
    box.append(el('h2', n.name || k), el('code', k));
    const meta = el('div', null, 'unit-meta');
    meta.style.margin = '6px 0';
    for (const [txt, cls] of [
      [n.status || 'observed', n.status === 'pinned' ? 'ok' : ''],
      [(n.language || 'python').toUpperCase(), n.language === 'cpp' ? 'cpp' : ''],
      [n.effect_purity || 'effectful', n.effect_purity === 'pure' ? 'pure' : ''],
      [n.mutation_lock || 'unlocked', ''],
      [`coh ${n.cohesion ?? 1.0}`, 'info']
    ]) {
      meta.append(el('span', txt, 'badge ' + cls));
    }
    box.append(meta);
    if (n.target_path) box.append(el('div', 'Target path: ' + n.target_path, 'subline'));

    const actions = el('div', null, 'action-box');
    actions.append(el('h3', 'Declarative Contract Actions (GraphOp[])'));
    const row1 = el('div', null, 'action-row');
    const pinBtn = el('button', n.status === 'pinned' ? 'Already pinned' : 'Stage Pin Module', 'primary');
    pinBtn.type = 'button';
    pinBtn.disabled = n.status === 'pinned';
    pinBtn.onclick = () => stageAndRefresh({ op: 'pin', design_id: k, actor: 'viewer' });
    const lockSel = el('select');
    for (const lv of ['unlocked', 'contract_pinned', 'append_only', 'frozen']) {
      const opt = el('option', lv);
      opt.value = lv;
      if (lv === n.mutation_lock) opt.selected = true;
      lockSel.append(opt);
    }
    const lockBtn = el('button', 'Stage Lock');
    lockBtn.type = 'button';
    lockBtn.onclick = () => stageAndRefresh({ op: 'set_lock', design_id: k, lock: lockSel.value });
    row1.append(pinBtn, lockSel, lockBtn);

    const row2 = el('div', null, 'action-row');
    const targetSel = el('select');
    for (const other of nodes) {
      if (other.design_id !== k) {
        const opt = el('option', other.design_id);
        opt.value = other.design_id;
        targetSel.append(opt);
      }
    }
    const edgeKind = el('select');
    for (const ek of ['add_edge', 'forbid_edge']) {
      const opt = el('option', ek);
      opt.value = ek;
      edgeKind.append(opt);
    }
    const edgeBtn = el('button', 'Stage Edge');
    edgeBtn.type = 'button';
    edgeBtn.disabled = !targetSel.options.length;
    edgeBtn.onclick = () => {
      const op = edgeKind.value === 'forbid_edge'
        ? { op: 'forbid_edge', source: k, target: targetSel.value, rationale: 'Declared via viewer' }
        : { op: 'add_edge', source: k, target: targetSel.value, kind: 'depends_on' };
      stageAndRefresh(op);
    };
    row2.append(edgeKind, targetSel, edgeBtn);
    actions.append(row1, row2);
    box.append(actions);

    const sec = (title, items) => {
      if (!items.length) return;
      const s = el('div', null, 'section');
      s.append(el('h3', `${title} (${items.length})`), ...items);
      box.append(s);
    };
    sec('Exports', (n.exports || []).map(x => el('div', x, 'row')));
    sec('Public Interfaces', (n.interfaces || []).map(i => {
      const r = el('div', null, 'row ' + (i.verdict === 'MATCHED' ? '' : 'bad'));
      r.append(el('span', i.verdict + ' ', 'badge ' + (i.verdict === 'MATCHED' ? 'ok' : 'bad')), el('code', i.qualified_name + i.signature));
      return r;
    }));
    sec('Data Types', (n.data_types || []).map(d => {
      const r = el('div', null, 'row ' + (d.verdict === 'MATCHED' ? '' : 'bad'));
      r.append(el('span', d.verdict + ' ', 'badge ' + (d.verdict === 'MATCHED' ? 'ok' : 'bad')), el('code', `${d.name} (${Object.keys(d.fields || {}).length} fields)`));
      return r;
    }));
    sec('Members', (n.members || []).map(m => el('div', m, 'row')));
    const hits = problems.get(k) || [];
    sec('Diagnostics', hits.map(f => el('div', `${f.severity} · ${f.file}:${f.line} · ${f.message}`, 'row ' + (f.severity === 'hard_block' ? 'bad' : 'warn'))));
    const depEdges = edges.filter(e => e.source === k || e.target === k);
    sec('Dependencies', depEdges.map(channelRow));
  }

  function renderEdgeInspector(box, e) {
    box.append(el('h2', `${e.source} → ${e.target}`), el('div', `Observed references: ${e.count}`, 'subline'));
    const mods = e.modalities || {};
    const badges = el('div', null, 'unit-meta');
    badges.style.margin = '6px 0';
    badges.append(
      el('span', `must ${mods.must ?? 0}`, 'badge ok'),
      el('span', `may ${mods.may ?? 0}`, 'badge info'),
      el('span', `unknown ${mods.unknown ?? 0}`, 'badge ' + ((mods.unknown || 0) > 0 ? 'warn' : ''))
    );
    box.append(badges);

    const actions = el('div', null, 'action-box');
    actions.append(el('h3', 'Edge Contract Actions'));
    const row = el('div', null, 'action-row');
    const forbidBtn = el('button', 'Stage forbid_edge', 'danger');
    forbidBtn.type = 'button';
    forbidBtn.onclick = () => stageAndRefresh({ op: 'forbid_edge', source: e.source, target: e.target, rationale: 'Flagged in viewer' });
    const allowBtn = el('button', 'Stage add_edge');
    allowBtn.type = 'button';
    allowBtn.onclick = () => stageAndRefresh({ op: 'add_edge', source: e.source, target: e.target, kind: 'depends_on' });
    row.append(forbidBtn, allowBtn);
    actions.append(row);
    box.append(actions);

    const sec = (title, items) => {
      if (!items.length) return;
      const s = el('div', null, 'section');
      s.append(el('h3', `${title} (${items.length})`), ...items);
      box.append(s);
    };
    sec('Issues', (e.issues || []).map(i => el('div', `${i.severity || 'warning'} · ${i.message || i.reason || JSON.stringify(i)}`, 'row ' + (i.severity === 'hard_block' ? 'bad' : 'warn'))));
    sec('Payload Types', (e.payload_types || []).map(p => el('div', p, 'row')));
    sec('Target Symbols', (e.target_symbols || []).map(s => el('div', s, 'row')));
    sec('Sample Observations', (e.observations || []).map(o => el('div', `${o.source_file}:${o.line} → ${o.target_symbol || o.target_file} (${o.relation_modality})`, 'row')));
  }

  function renderOverview(box) {
    box.append(el('h2', 'Architecture Overview & SAR'));
    const addList = (title, items, onClick) => {
      const s = el('div', null, 'section');
      s.append(el('h3', `${title} (${items.length})`));
      if (!items.length) s.append(el('div', 'None', 'empty'));
      for (const item of items) {
        const b = el('button', item.label, 'channel-btn ' + (item.cls || ''));
        b.type = 'button';
        b.onclick = () => onClick(item.value);
        s.append(b);
      }
      box.append(s);
    };
    addList('Cycles (SCC)', cycles.map(c => ({ label: c.join(' ↔ '), value: c[0], cls: 'warn' })), id => selectNode(id));
    addList('God Nodes', godNodes.map(id => ({ label: id, value: id, cls: 'warn' })), id => selectNode(id));
    const sarSec = el('div', null, 'section');
    sarSec.append(el('h3', 'SAR Clustering Summary'));
    sarSec.append(el('pre', JSON.stringify({
      turbo_mq: sar.turbo_mq ?? null,
      clusters: Array.isArray(sar.clusters) ? sar.clusters.length : 0,
      support_base: sar.support_base || [],
      bridge_nodes: sar.bridge_nodes || [],
      surprising_edges: sar.surprising_edges || []
    }, null, 2), 'code-box'));
    box.append(sarSec);

    const diagSec = el('div', null, 'section');
    diagSec.append(el('h3', `Diagnostics (${findings.length})`));
    if (!findings.length) diagSec.append(el('div', 'No guardrail or contract findings.', 'empty'));
    for (const f of findings.slice(0, 60)) {
      diagSec.append(el('div', `${f.severity} · ${f.rule_id} · ${f.file}:${f.line} — ${f.message}`, 'row ' + (f.severity === 'hard_block' ? 'bad' : 'warn')));
    }
    box.append(diagSec);
  }

  function renderDeltaTab(box) {
    box.append(el('h2', 'Declarative Draft Delta (GraphOp[])'));
    const ops = host.getStagedOps();
    const hint = el('div', isLive ? 'Live mode: preview & commit through window.ADH_HOST.' : 'Offline stub mode: edits stay in browser memory until you export delta.json.', 'subline');
    box.append(hint);

    const toolbar = el('div', null, 'action-box');
    const row = el('div', null, 'action-row');
    const pinAll = el('button', 'Stage Pin All Drafts');
    pinAll.type = 'button';
    pinAll.onclick = () => stageAndRefresh({ op: 'pin', actor: 'viewer' });
    const clearBtn = el('button', 'Clear');
    clearBtn.type = 'button';
    clearBtn.disabled = !ops.length;
    clearBtn.onclick = () => {
      host.clearStagedOps();
      state.lastPreview = null;
      state.lastCommit = null;
      get('delta-count').textContent = '0';
      renderAside();
    };
    const previewBtn = el('button', 'Preview Delta');
    previewBtn.type = 'button';
    previewBtn.disabled = !ops.length;
    previewBtn.onclick = async () => {
      state.lastPreview = await host.previewDelta(host.getStagedOps());
      renderAside();
    };
    const commitBtn = el('button', isLive ? 'Commit Delta' : 'Export delta.json', 'primary');
    commitBtn.type = 'button';
    commitBtn.disabled = !ops.length;
    commitBtn.onclick = async () => {
      const result = await host.commitDelta(host.getStagedOps(), state.lastPreview?.review_id);
      state.lastCommit = result;
      if (!isLive && result?.delta_json) {
        const blob = new Blob([result.delta_json], { type: 'application/json' });
        const url = URL.createObjectURL(blob);
        const a = document.createElement('a');
        a.href = url;
        a.download = 'delta.json';
        a.click();
        setTimeout(() => URL.revokeObjectURL(url), 1000);
      }
      renderAside();
    };
    row.append(pinAll, clearBtn, previewBtn, commitBtn);
    toolbar.append(row);
    box.append(toolbar);

    const listSec = el('div', null, 'section');
    listSec.append(el('h3', `Staged Operations (${ops.length})`));
    if (!ops.length) listSec.append(el('div', 'No operations staged yet. Select a module or edge in Inspect to stage changes.', 'empty'));
    ops.forEach((op, idx) => {
      const r = el('div', null, 'row');
      r.style.display = 'flex';
      r.style.justifyContent = 'space-between';
      r.style.alignItems = 'center';
      r.style.gap = '6px';
      r.append(el('code', JSON.stringify(op)));
      const rm = el('button', '×');
      rm.type = 'button';
      rm.onclick = () => {
        host.removeStagedOp(idx);
        get('delta-count').textContent = String(host.getStagedOps().length);
        renderAside();
      };
      r.append(rm);
      listSec.append(r);
    });
    box.append(listSec);

    if (state.lastPreview) {
      const pSec = el('div', null, 'section');
      pSec.append(el('h3', 'Preview Result'), el('pre', JSON.stringify(state.lastPreview, null, 2), 'code-box'));
      box.append(pSec);
    }
    if (state.lastCommit) {
      const cSec = el('div', null, 'section');
      cSec.append(el('h3', 'Output Result'));
      if (state.lastCommit.cli_command) cSec.append(el('div', 'Run: ' + state.lastCommit.cli_command, 'row'));
      cSec.append(el('pre', state.lastCommit.delta_json || JSON.stringify(state.lastCommit, null, 2), 'code-box'));
      box.append(cSec);
    }

    const capSec = el('div', null, 'section');
    capSec.append(el('h3', 'Host Bridge Capabilities (window.ADH_HOST)'));
    capSec.append(el('pre', JSON.stringify(host.capabilities || {}, null, 2), 'code-box'));
    box.append(capSec);
  }

  function renderAside() {
    const box = get('aside-body');
    box.replaceChildren();
    document.querySelectorAll('.tab').forEach(t => t.classList.toggle('active', t.dataset.tab === state.tab));
    if (state.tab === 'inspect') {
      if (state.selectedNode) renderNodeInspector(box, state.selectedNode);
      else if (state.selectedEdge) renderEdgeInspector(box, state.selectedEdge);
      else box.append(el('div', 'Select any module card or dependency curve on the canvas to inspect its contracts and stage GraphOp[] edits.', 'empty'));
    } else if (state.tab === 'overview') {
      renderOverview(box);
    } else {
      renderDeltaTab(box);
    }
  }

  function selectNode(id) {
    state.selectedNode = id;
    state.selectedEdge = null;
    state.tab = 'inspect';
    expanded.add(id);
    renderAside();
    updateHighlights();
  }

  function selectEdge(edge) {
    state.selectedEdge = edge;
    state.selectedNode = null;
    state.tab = 'inspect';
    renderAside();
    updateHighlights();
  }

  function setZoom(z) {
    state.zoom = Math.max(0.35, Math.min(2.2, z));
    get('drawing').style.transform = `scale(${state.zoom})`;
    get('zoom-reset').textContent = Math.round(state.zoom * 100) + '%';
    requestAnimationFrame(drawEdges);
  }

  document.querySelectorAll('.tab').forEach(tab => {
    tab.onclick = () => {
      state.tab = tab.dataset.tab || 'inspect';
      renderAside();
    };
  });
  get('delta-tab-btn').onclick = () => { state.tab = 'delta'; renderAside(); };
  get('search').oninput = e => { state.query = e.target.value.trim(); renderCanvas(); };
  get('show-all').onchange = e => { state.showAll = e.target.checked; renderCanvas(); };
  get('show-infra').onchange = e => { state.showInfra = e.target.checked; renderCanvas(); };
  get('show-labels').onchange = e => { state.showLabels = e.target.checked; drawEdges(); };
  get('zoom-out').onclick = () => setZoom(state.zoom / 1.18);
  get('zoom-in').onclick = () => setZoom(state.zoom * 1.18);
  get('zoom-reset').onclick = () => setZoom(1);
  get('zoom-fit').onclick = () => {
    const sc = get('scene');
    const dr = get('drawing');
    const w = dr.scrollWidth || 1;
    setZoom(Math.min(1, (sc.clientWidth - 24) / w));
  };

  const scene = get('scene');
  let panning = false, startX = 0, startY = 0, scrollL = 0, scrollT = 0;
  scene.addEventListener('mousedown', e => {
    if (e.target.closest('button') || e.target.classList.contains('edge-hit')) return;
    panning = true;
    scene.classList.add('panning');
    startX = e.clientX; startY = e.clientY;
    scrollL = scene.scrollLeft; scrollT = scene.scrollTop;
  });
  window.addEventListener('mousemove', e => {
    if (!panning) return;
    scene.scrollLeft = scrollL - (e.clientX - startX);
    scene.scrollTop = scrollT - (e.clientY - startY);
  });
  window.addEventListener('mouseup', () => {
    if (panning) { panning = false; scene.classList.remove('panning'); }
  });
  scene.addEventListener('click', e => {
    if (e.target.closest('button') || e.target.classList.contains('edge-hit')) return;
    if (Math.abs(e.clientX - startX) > 4 || Math.abs(e.clientY - startY) > 4) return;
    state.selectedNode = null;
    state.selectedEdge = null;
    updateHighlights();
    if (state.tab === 'inspect') renderAside();
  });
  scene.addEventListener('wheel', e => {
    if (!e.ctrlKey && !e.metaKey) return;
    e.preventDefault();
    setZoom(state.zoom * (e.deltaY < 0 ? 1.1 : 0.9));
  }, { passive: false });
  window.addEventListener('resize', () => requestAnimationFrame(drawEdges));

  if (typeof host.subscribe === 'function') {
    host.subscribe(() => {
      if (!host.getStagedOps().length) location.reload();
    });
  }

  renderMetrics();
  renderCanvas();
  renderAside();
})();
</script>
</body>
</html>
"""
