"""Temporary self-contained HTML viewer implementing ViewerRenderer ('simple')."""
from __future__ import annotations

from trevidev.engine.viewer import VIEWER_PAYLOAD_ELEMENT_ID, ViewerPayload, safe_json_for_script


class SimpleViewerRenderer:
    """Temporary decoupled SVG/HTML architecture viewer with offline GraphOp stub bridge."""

    name: str = "simple"
    description: str = "Temporary decoupled SVG/HTML architecture viewer with offline GraphOp stub bridge"

    def render(self, payload: ViewerPayload) -> str:
        """Render a self-contained HTML page embedding ViewerPayload v1."""
        safe = safe_json_for_script(payload)
        return _PAGE.replace("__PAYLOAD_ID__", VIEWER_PAYLOAD_ELEMENT_ID).replace("__PAYLOAD_DATA__", safe)


_PAGE = r"""<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>许愿池 · TreviDev · 架构视图</title>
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
#search{border:1px solid var(--border-strong);border-radius:6px;padding:5px 10px;min-width:200px;background:var(--surface)}
.zoom-group{display:inline-flex;align-items:center;border:1px solid var(--border-strong);border-radius:6px;background:var(--surface);overflow:hidden}
.zoom-group button{border:none;border-radius:0;padding:5px 8px;font-weight:600}
.zoom-group button+button{border-left:1px solid var(--border)}
.chk{display:inline-flex;align-items:center;gap:4px;font-size:12.5px;color:var(--text);user-select:none}
main{max-width:1760px;margin:0 auto;padding:14px 20px 24px}
#metrics{display:grid;grid-template-columns:repeat(auto-fit,minmax(145px,1fr));gap:10px;margin-bottom:12px}
.metric-card{background:var(--surface);border:1px solid var(--border);border-radius:8px;padding:8px 12px}
.metric-card .k{font-size:11px;text-transform:uppercase;letter-spacing:.04em;color:var(--muted)}
.metric-card .v{font-size:17px;font-weight:700;margin-top:2px}
.metric-card.bad .v{color:var(--bad)}
.metric-card.warn .v{color:var(--warn)}
.workspace{display:grid;grid-template-columns:var(--left-w,250px) minmax(0,1fr) var(--right-w,0px);gap:12px;align-items:start}
.workspace.left-collapsed{--left-w:0px;gap:0 12px}
.workspace.right-open{--right-w:360px}
#tree-sidebar{background:var(--surface);border:1px solid var(--border);border-radius:9px;display:flex;flex-direction:column;height:calc(74vh + 42px);position:sticky;top:12px;overflow:hidden}
.workspace.left-collapsed #tree-sidebar{display:none}
.sidebar-head{display:flex;justify-content:space-between;align-items:center;gap:6px;padding:8px 10px;background:var(--surface-alt);border-bottom:1px solid var(--border);font-size:12.5px;font-weight:700;color:var(--text)}
.sidebar-actions{display:inline-flex;align-items:center;gap:4px}
.sidebar-head button{padding:2px 7px;font-size:11.5px}
.tree-body{padding:6px;overflow:auto;flex:1;display:flex;flex-direction:column;gap:2px}
.tree-branch{display:flex;flex-direction:column}
.tree-children{margin-left:12px;padding-left:8px;border-left:1px solid var(--border);display:flex;flex-direction:column;gap:1px}
.tree-children>.tree-branch{position:relative}
.tree-children>.tree-branch::before{content:'';position:absolute;left:-8px;top:13px;width:7px;height:1px;background:var(--border)}
.tree-row{display:flex;align-items:center;gap:4px;padding:4px 6px;border-radius:6px;cursor:pointer;font-size:12.5px;color:var(--text);user-select:none}
.tree-row:hover{background:#eef5f1}
.tree-row.active{background:var(--accent-soft);color:var(--accent);font-weight:650}
.tree-chev{width:18px;height:18px;padding:0;border:none;background:transparent;color:var(--muted);font-size:11px;display:inline-flex;align-items:center;justify-content:center;flex-shrink:0}
.tree-chev:hover{background:#dfece5;border-radius:4px}
.tree-bullet{width:18px;height:18px;display:inline-flex;align-items:center;justify-content:center;color:var(--border-strong);font-size:10px;flex-shrink:0}
.tree-label{flex:1;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.tree-count{font-size:10.5px;color:var(--muted);background:#edf3ef;padding:0 5px;border-radius:999px;flex-shrink:0}
.tree-dot{width:7px;height:7px;border-radius:50%;flex-shrink:0}
.tree-dot.bad{background:var(--bad)}.tree-dot.warn{background:var(--warn)}
.canvas-shell{background:var(--surface);border:1px solid var(--border);border-radius:9px;overflow:hidden;display:flex;flex-direction:column}
.canvas-bar{display:flex;justify-content:space-between;align-items:center;gap:10px;padding:8px 12px;background:var(--surface-alt);border-bottom:1px solid var(--border);font-size:12px;color:var(--muted);flex-wrap:wrap}
.breadcrumbs{display:flex;align-items:center;gap:6px;flex-wrap:wrap}
.crumb{border:none;background:transparent;padding:2px 6px;font-size:12.5px;font-weight:600;color:var(--info)}
.crumb:hover{background:#e6f0f8}
.crumb.current{color:var(--text);cursor:default;background:transparent}
.scene-stage{position:relative}
.canvas-controls{position:absolute;right:14px;bottom:14px;z-index:20;display:flex;align-items:center;gap:8px;padding:6px 8px;border-radius:10px;background:rgba(255,255,255,.94);border:1px solid var(--border);box-shadow:0 6px 18px rgba(22,38,33,.12);backdrop-filter:blur(6px)}
.canvas-controls button{padding:4px 9px;font-size:12px}
.canvas-controls .zoom-group button{padding:4px 8px}
#scene{position:relative;overflow:auto;height:74vh;min-height:500px;cursor:grab;background:radial-gradient(circle at 1px 1px,#dde7e1 1px,transparent 0);background-size:20px 20px}
#scene.panning{cursor:grabbing}
#drawing{position:relative;transform-origin:0 0}
#board{position:relative;min-width:100%;min-height:500px}
#edges-svg{position:absolute;inset:0;pointer-events:none;z-index:2;overflow:visible}
#edges-svg .edge-hit{pointer-events:stroke;cursor:pointer}
.zone-label{position:absolute;font-size:11.5px;font-weight:700;color:var(--muted);letter-spacing:.04em;pointer-events:none;z-index:1;background:rgba(244,247,245,.88);padding:2px 8px;border-radius:999px;border:1px solid var(--border)}
.focus-frame{position:absolute;background:rgba(241,248,245,.92);border:2px solid var(--pinned);border-radius:12px;z-index:1;box-shadow:0 4px 20px rgba(22,38,33,.06)}
.focus-frame.assumed{border-style:dashed;border-color:var(--assumed)}
.focus-frame-head{display:flex;justify-content:space-between;align-items:center;gap:8px;padding:10px 14px;border-bottom:1px solid var(--border);background:rgba(255,255,255,.78);border-radius:10px 10px 0 0}
.focus-frame-head h2{font-size:15.5px;margin:0}
.unit{position:absolute;width:240px;display:flex;flex-direction:column;align-items:stretch;gap:4px;text-align:left;padding:8px 10px;border-radius:8px;background:var(--surface);border:1.5px solid var(--border-strong);z-index:3;cursor:grab;user-select:none;box-shadow:0 2px 6px rgba(22,38,33,.05);transition:box-shadow .12s,opacity .12s}
.unit:hover{box-shadow:0 4px 12px rgba(22,38,33,.1)}
.unit.dragging{cursor:grabbing;z-index:10;box-shadow:0 10px 26px rgba(22,38,33,.18)}
.unit.pinned{border:2px solid var(--pinned)}
.unit.assumed{border:2px dashed var(--assumed)}
.unit.frozen{border-color:var(--frozen)}
.unit.warn{border-color:var(--warn);background:var(--warn-bg)}
.unit.bad{border-color:var(--bad);background:var(--bad-bg)}
.unit.selected{box-shadow:0 0 0 3px rgba(39,93,138,.48)}
.unit.neighbor{box-shadow:0 0 0 2px rgba(31,111,91,.48)}
.unit.dimmed{opacity:.24}
.unit-head{display:flex;justify-content:space-between;align-items:center;gap:4px}
.unit-title{font-weight:650;font-size:13px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;flex:1}
.unit-sub{font-size:11px;color:var(--muted);overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.unit-summary{font-size:11.5px;color:var(--muted);display:-webkit-box;-webkit-line-clamp:2;-webkit-box-orient:vertical;overflow:hidden;line-height:1.38}
.unit-meta{display:flex;gap:4px;flex-wrap:wrap}
.badge{display:inline-block;padding:1px 5px;border-radius:4px;font-size:10.5px;font-weight:600;background:#e8f0ec;color:#27473e}
.badge.cpp{background:#e6ecf8;color:#26427a}
.badge.pure{background:#dff3ea;color:#17593d}
.badge.ok{background:#dff3ea;color:#17593d}
.badge.warn{background:#ffefd1;color:#8a5108}
.badge.bad{background:#fde2e0;color:#992520}
.badge.info{background:#e4effa;color:#275d8a}
aside{background:var(--surface);border:1px solid var(--border);border-radius:9px;display:none;flex-direction:column;max-height:calc(74vh + 42px);position:sticky;top:12px;overflow:hidden}
.workspace.right-open aside{display:flex}
.tabs{display:flex;align-items:center;border-bottom:1px solid var(--border);background:var(--surface-alt)}
.tab{flex:1;border:none;border-radius:0;background:transparent;padding:9px 6px;font-size:12px;font-weight:600;color:var(--muted)}
.drawer-close{border:none;border-left:1px solid var(--border);border-radius:0;background:transparent;padding:8px 10px;font-size:12px;color:var(--muted)}
.drawer-close:hover{background:#eef5f1;color:var(--text)}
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
@media(max-width:1100px){.workspace,.workspace.left-collapsed,.workspace.right-open{grid-template-columns:1fr}#tree-sidebar,aside{position:static;height:auto;max-height:50vh}#scene{height:62vh}}
</style>
</head>
<body>
<header>
  <div class="brand">
    <div class="brand-row">
      <h1>架构视图</h1>
      <span class="pill temp" id="renderer-pill">临时视图 v1</span>
      <span class="pill" id="host-mode-pill">离线导出模式</span>
    </div>
    <div class="subline" id="snapshot-meta"></div>
  </div>
  <div class="toolbar">
    <button id="toggle-tree-btn" type="button" title="展开或收起左侧架构模块树">架构模块树</button>
    <input id="search" type="search" placeholder="筛选模块、文件或符号...">
    <label class="chk"><input id="show-infra" type="checkbox" checked> 显示基础设施依赖</label>
    <label class="chk"><input id="show-labels" type="checkbox"> 显示依赖标注</label>
    <button id="toggle-inspector-btn" type="button" title="展开或收起右侧详情面板">详情面板</button>
    <button id="delta-tab-btn" type="button">待提交变更 (<span id="delta-count">0</span>)</button>
  </div>
</header>
<main>
  <section id="metrics" aria-label="客观架构度量指标"></section>
  <div class="workspace" id="workspace">
    <nav id="tree-sidebar" aria-label="架构模块树">
      <div class="sidebar-head">
        <span>架构模块树</span>
        <div class="sidebar-actions">
          <button id="toggle-expand-all-btn" type="button" title="展开或收起全部子模块">全部收起</button>
          <button id="collapse-tree-btn" type="button" title="收起侧边栏">«</button>
        </div>
      </div>
      <div class="tree-body" id="tree-body"></div>
    </nav>
    <section class="canvas-shell" aria-label="自由可编辑架构画布">
      <div class="canvas-bar">
        <div class="breadcrumbs" id="breadcrumbs"></div>
        <span id="canvas-status"></span>
        <span id="legend">拖拽调整位置 · 点击模块进入模块视图</span>
      </div>
      <div class="scene-stage">
        <div id="scene">
          <div id="drawing">
            <div id="board">
              <svg id="edges-svg" xmlns="http://www.w3.org/2000/svg"></svg>
            </div>
          </div>
        </div>
        <div class="canvas-controls" aria-label="画布排布与缩放控制">
          <button id="auto-layout-btn" class="primary" type="button" title="按最小连线交叉重新排布当前视图节点">自动排布</button>
          <div class="zoom-group">
            <button id="zoom-out" type="button" title="缩小">−</button>
            <button id="zoom-reset" type="button" title="重置缩放">100%</button>
            <button id="zoom-in" type="button" title="放大">+</button>
            <button id="zoom-fit" type="button" title="自适应宽度">自适应</button>
          </div>
        </div>
      </div>
    </section>
    <aside id="right-drawer" aria-live="polite">
      <div class="tabs">
        <button class="tab active" data-tab="inspect" type="button">详情检查</button>
        <button class="tab" data-tab="overview" type="button">架构总览与聚类</button>
        <button class="tab" data-tab="delta" type="button">变更草案</button>
        <button class="drawer-close" id="close-inspector-btn" type="button" title="收起右侧面板">✕</button>
      </div>
      <div class="aside-body" id="aside-body"></div>
    </aside>
  </div>
</main>
<script type="application/json" id="__PAYLOAD_ID__">__PAYLOAD_DATA__</script>
<!-- TREVIDEV_HOST_BOOTSTRAP -->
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
          message: '离线模式预览：导出 delta.json 后在终端执行 trevidev graph apply-delta delta.json --approve 完成校验与提交。'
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
          cli_command: 'trevidev graph apply-delta delta.json --approve',
          message: '已生成标准 GraphOp[] 变更文件，可通过终端命令提交给后端校验落盘。'
        };
      },
      subscribe() { return () => {}; },
      async governanceAction(action) {
        return {
          ok: false,
          mode: 'offline_stub',
          action,
          message: '治理审批操作需在在线工作台或终端 CLI 中执行。'
        };
      }
    };
  }

  if (!window.TREVIDEV_HOST) {
    window.TREVIDEV_HOST = createOfflineStubHost(payload);
  }
  const host = window.TREVIDEV_HOST;

  window.TREVIDEV_VIEWER_API = {
    schemaVersion: payload.schema_version || '1.0',
    renderer: payload.renderer || 'simple',
    getPayload: () => payload,
    getHost: () => window.TREVIDEV_HOST
  };

  const CARD_W = 240;
  const CARD_H = 104;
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

  const rawNodes = Array.isArray(report.nodes) ? report.nodes : [];
  const rawEdges = Array.isArray(report.edges) ? report.edges : [];
  const rawFileEdges = Array.isArray(report.file_edges) ? report.file_edges : [];
  const findings = Array.isArray(report.findings) ? report.findings : [];
  const cycles = Array.isArray(report.cycles) ? report.cycles : [];
  const godNodes = Array.isArray(report.god_nodes) ? report.god_nodes : [];
  const sar = report.sar && typeof report.sar === 'object' ? report.sar : {};
  const bridgeSet = new Set(Array.isArray(sar.bridge_nodes) ? sar.bridge_nodes : []);
  const godSet = new Set(godNodes);
  const rawById = new Map(rawNodes.map(n => [n.design_id, n]));

  const LABELS = {
    status: { pinned: '已锁定', draft: '草案', observed: '已观测', pending_delete: '待删除' },
    lock: { unlocked: '未加锁', contract_pinned: '接口锁定', append_only: '仅追加', frozen: '只读冻结' },
    verdict: { MATCHED: '已匹配', MISMATCHED: '不匹配', MISSING: '缺失', EXTRA: '多余', UNKNOWN: '未知' },
    severity: { hard_block: '阻断级错误', visual_warning: '架构告警' },
    purity: { pure: '无副作用', effectful: '含副作用' }
  };
  const labelOf = (group, key, fallback) => (LABELS[group] && LABELS[group][key]) || fallback || key;

  const flagged = e => Array.isArray(e.issues) && e.issues.length > 0;
  const severe = e => Array.isArray(e.issues) && e.issues.some(i => i.severity === 'hard_block');

  const childrenMap = new Map();
  for (const n of rawNodes) {
    if (n.parent) {
      if (!childrenMap.has(n.parent)) childrenMap.set(n.parent, []);
      childrenMap.get(n.parent).push(n);
    }
  }
  function isLooseFileNode(n) {
    return Boolean(n) && n.status === 'observed' && (n.members || []).length === 1 && n.members[0] === n.design_id && !childrenMap.has(n.design_id);
  }
  const looseBuckets = new Map();
  const topNodes = [];
  const topOwnerOfRaw = new Map();
  for (const n of rawNodes) {
    if (n.parent) continue;
    const isLooseFile = isLooseFileNode(n);
    const slash = n.design_id.indexOf('/');
    if (isLooseFile && slash > 0) {
      const dir = n.design_id.slice(0, slash);
      if (!looseBuckets.has(dir)) looseBuckets.set(dir, []);
      looseBuckets.get(dir).push(n);
    } else {
      topNodes.push(n);
      topOwnerOfRaw.set(n.design_id, n.design_id);
    }
  }
  const syntheticGroups = new Map();
  for (const [dir, items] of looseBuckets) {
    if (items.length < 2) {
      for (const item of items) {
        topNodes.push(item);
        topOwnerOfRaw.set(item.design_id, item.design_id);
      }
      continue;
    }
    const gid = `group:${dir}`;
    const groupNode = {
      design_id: gid,
      name: `${dir}/`,
      summary: `未归属目录（${dir}/，共 ${items.length} 个未纳入契约的文件）`,
      module_role: 'domain',
      lane: '未归属目录',
      parent: null,
      members: items.flatMap(i => i.members || []),
      contract_origin: null,
      status: 'observed',
      language: items[0]?.language || 'python',
      effect_purity: 'effectful',
      mutation_lock: 'unlocked',
      cohesion: 1.0,
      is_support_base: false,
      interfaces: [],
      data_types: [],
      isSyntheticGroup: true,
      syntheticChildren: items
    };
    topNodes.push(groupNode);
    syntheticGroups.set(gid, groupNode);
    for (const item of items) topOwnerOfRaw.set(item.design_id, gid);
  }
  function rootOf(id) {
    let cur = id;
    while (rawById.get(cur)?.parent) cur = rawById.get(cur).parent;
    return topOwnerOfRaw.get(cur) || cur;
  }

  const allNodesMap = new Map(rawNodes.map(n => [n.design_id, n]));
  for (const [gid, g] of syntheticGroups) allNodesMap.set(gid, g);

  const archRootModules = topNodes.filter(n => !n.isSyntheticGroup && !isLooseFileNode(n));
  const archModuleIds = new Set(rawNodes.filter(n => !isLooseFileNode(n)).map(n => n.design_id));
  function archChildren(mod) {
    const k = mod.design_id;
    const kids = childrenMap.get(k) || [];
    return kids.filter(c => !isLooseFileNode(c)).slice().sort((a, b) => (a.name || a.design_id).localeCompare(b.name || b.design_id));
  }
  const archContainerIds = rawNodes
    .filter(n => !isLooseFileNode(n) && archChildren(n).length > 0)
    .map(n => n.design_id);

  const problems = new Map();
  const fileOwners = new Map();
  for (const n of rawNodes) {
    for (const m of n.members || []) {
      const p = String(m).split('::')[0];
      if (!fileOwners.has(p)) fileOwners.set(p, new Set());
      fileOwners.get(p).add(n.design_id);
    }
  }
  for (const f of findings) {
    for (const k of fileOwners.get(f.file) || []) {
      if (!problems.has(k)) problems.set(k, []);
      problems.get(k).push(f);
    }
  }

  const infra = k => allNodesMap.get(k)?.module_role === 'infrastructure';

  function aggregateEdges(edgeList, mapFn) {
    const acc = new Map();
    for (const e of edgeList) {
      const s = mapFn(e.source);
      const t = mapFn(e.target);
      if (!s || !t || s === t) continue;
      const key = `${s}->${t}`;
      if (!acc.has(key)) {
        acc.set(key, {
          source: s, target: t, count: 0,
          modalities: { must: 0, may: 0, unknown: 0 },
          issues: [], payload_types: [], target_symbols: [], observations: []
        });
      }
      const cur = acc.get(key);
      cur.count += e.count || 0;
      const mods = e.modalities || {};
      cur.modalities.must += mods.must || 0;
      cur.modalities.may += mods.may || 0;
      cur.modalities.unknown += mods.unknown || 0;
      for (const iss of e.issues || []) cur.issues.push(iss);
      for (const pt of e.payload_types || []) if (!cur.payload_types.includes(pt)) cur.payload_types.push(pt);
      for (const sym of e.target_symbols || []) if (!cur.target_symbols.includes(sym)) cur.target_symbols.push(sym);
      for (const ob of e.observations || []) if (cur.observations.length < 50) cur.observations.push(ob);
    }
    return [...acc.values()];
  }

  const topEdges = aggregateEdges(rawEdges, rootOf);
  const fileEdgeMap = new Map();
  for (const fe of rawFileEdges) fileEdgeMap.set(`${fe.source}->${fe.target}`, fe);

  const state = {
    tab: 'inspect',
    leftOpen: true,
    rightOpen: false,
    treeExpanded: new Set(archContainerIds),
    focusStack: [],
    selectedNode: null,
    selectedEdge: null,
    showInfra: true,
    showLabels: false,
    query: '',
    zoom: 1,
    anchors: new Map(),
    positionsByView: new Map(), // viewKey -> Map<anchorId, {x, y}>
    focusFrameEl: null,
    focusSubKeys: [],
    visibleEdges: [],
    lastPreview: null,
    lastCommit: null
  };

  function applyWorkspaceLayout() {
    const ws = get('workspace');
    ws.classList.toggle('left-collapsed', !state.leftOpen);
    ws.classList.toggle('right-open', state.rightOpen);
    get('toggle-tree-btn').classList.toggle('primary', state.leftOpen);
    get('toggle-inspector-btn').classList.toggle('primary', state.rightOpen);
    requestAnimationFrame(drawEdges);
  }

  function openDrawer(tabName) {
    if (tabName) state.tab = tabName;
    state.rightOpen = true;
    applyWorkspaceLayout();
    renderAside();
  }

  function focusPathFor(modId) {
    const chain = [];
    let cur = modId;
    while (cur) {
      chain.unshift(cur);
      const raw = rawById.get(cur);
      if (raw && raw.parent) {
        cur = raw.parent;
      } else {
        const root = topOwnerOfRaw.get(cur);
        if (root && root !== cur && root.startsWith('group:')) chain.unshift(root);
        break;
      }
    }
    return chain;
  }

  function renderModuleTree() {
    const body = get('tree-body');
    if (!body) return;
    body.replaceChildren();

    const expandAllBtn = get('toggle-expand-all-btn');
    if (expandAllBtn) {
      expandAllBtn.style.display = archContainerIds.length > 0 ? '' : 'none';
      const allExpanded = archContainerIds.length > 0 && archContainerIds.every(id => state.treeExpanded.has(id));
      expandAllBtn.textContent = allExpanded ? '全部收起' : '全部展开';
    }

    const activeFocus = state.focusStack.length ? state.focusStack[state.focusStack.length - 1] : null;
    const rootRow = el('div', null, 'tree-row' + (!activeFocus && !state.selectedNode ? ' active' : ''));
    rootRow.append(el('span', '🏛️', 'tree-chev'), el('span', '全部架构模块', 'tree-label'), el('span', String(archModuleIds.size), 'tree-count'));
    rootRow.onclick = () => exitToLevel(0);
    body.append(rootRow);

    if (archRootModules.length === 0) {
      body.append(el('div', '暂无已解析的架构模块', 'empty'));
      return;
    }

    function matchesTree(mod) {
      if (!state.query) return true;
      if (matchesQuery(mod)) return true;
      return archChildren(mod).some(matchesTree);
    }

    function addBranch(mod, container) {
      if (!matchesTree(mod)) return;
      const k = mod.design_id;
      const kids = archChildren(mod);
      const hasKids = kids.length > 0;
      const isExp = Boolean(state.query) || state.treeExpanded.has(k);
      const isActive = state.selectedNode === k || activeFocus === k;

      const branch = el('div', null, 'tree-branch');
      const row = el('div', null, 'tree-row' + (isActive ? ' active' : ''));
      row.title = mod.summary ? `${k}\n${mod.summary}` : k;

      if (hasKids) {
        const chev = el('button', isExp ? '▾' : '▸', 'tree-chev');
        chev.type = 'button';
        chev.onclick = ev => {
          ev.stopPropagation();
          if (state.treeExpanded.has(k)) state.treeExpanded.delete(k);
          else state.treeExpanded.add(k);
          renderModuleTree();
        };
        row.append(chev);
      } else {
        row.append(el('span', '•', 'tree-bullet'));
      }

      const icon = mod.mutation_lock === 'frozen' ? '❄️' : (mod.status === 'pinned' ? '🔒' : (hasKids ? '📦' : '🧩'));
      row.append(el('span', `${icon} ${mod.name || k}`, 'tree-label'));

      const hits = problems.get(k) || [];
      if (hits.some(h => h.severity === 'hard_block')) row.append(el('span', '', 'tree-dot bad'));
      else if (hits.length > 0) row.append(el('span', '', 'tree-dot warn'));
      if (hasKids) row.append(el('span', String(kids.length), 'tree-count'));

      row.onclick = () => {
        state.focusStack = focusPathFor(k);
        for (const fid of state.focusStack.slice(0, -1)) {
          if (archChildren(rawById.get(fid) || {}).length > 0) state.treeExpanded.add(fid);
        }
        state.selectedNode = k;
        state.selectedEdge = null;
        if (hasKids) state.treeExpanded.add(k);
        renderAll();
      };
      branch.append(row);

      if (hasKids && isExp) {
        const kidsWrap = el('div', null, 'tree-children');
        for (const kid of kids) addBranch(kid, kidsWrap);
        branch.append(kidsWrap);
      }
      container.append(branch);
    }

    const sortedRoots = archRootModules.slice().sort((a, b) => (a.name || a.design_id).localeCompare(b.name || b.design_id));
    for (const n of sortedRoots) addBranch(n, body);
  }

  function currentViewKey() {
    return state.focusStack.length ? state.focusStack.join('/') : '__root__';
  }

  function viewPosMap() {
    const key = currentViewKey();
    if (!state.positionsByView.has(key)) state.positionsByView.set(key, new Map());
    return state.positionsByView.get(key);
  }

  get('renderer-pill').textContent = '临时视图 · v' + (payload.schema_version || '1.0');
  const modePill = get('host-mode-pill');
  const isLive = host.capabilities?.mode === 'live';
  modePill.textContent = isLive ? '在线工作台模式' : '离线导出模式';
  if (isLive) modePill.classList.add('live');

  const metaParts = ['快照 ' + String(report.snapshot_identity || '未知').slice(0, 12)];
  if (report.baseline_ref) metaParts.push('分支 ' + report.baseline_ref);
  if (report.spec_revision !== undefined) metaParts.push('契约版本 ' + report.spec_revision);
  get('snapshot-meta').textContent = metaParts.join(' · ');

  function renderMetrics() {
    const prog = report.progress || {};
    const mods = report.modalities || {};
    const cards = [
      ['契约匹配度', `${prog.matched ?? 0} / ${prog.total ?? 0}`, ''],
      ['违规依赖', String(prog.forbidden_edges ?? 0), (prog.forbidden_edges || 0) > 0 ? 'bad' : ''],
      ['未归属文件', String(prog.unowned_files ?? 0), (prog.unowned_files || 0) > 0 ? 'warn' : ''],
      ['循环依赖（强连通分量）', String(cycles.length), cycles.length > 0 ? 'warn' : ''],
      ['未解析调用', String(mods.unknown ?? 0), (mods.unknown || 0) > 0 ? 'warn' : ''],
      ['模块化质量 (MQ)', sar.turbo_mq !== undefined ? Number(sar.turbo_mq).toFixed(3) : '无', '']
    ];
    const box = get('metrics');
    box.replaceChildren();
    for (const [k, v, cls] of cards) {
      const card = el('div', null, 'metric-card ' + cls);
      card.append(el('div', k, 'k'), el('div', v, 'v'));
      box.append(card);
    }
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

  function countCrossings(layers, edgeList) {
    const layerOf = new Map();
    const posOf = new Map();
    layers.forEach((col, li) => col.forEach((id, pi) => {
      layerOf.set(id, li);
      posOf.set(id, pi);
    }));
    const pairsByGap = new Map();
    for (const e of edgeList) {
      const l1 = layerOf.get(e.source);
      const l2 = layerOf.get(e.target);
      if (l1 === undefined || l2 === undefined || l1 === l2) continue;
      const u = l1 < l2 ? e.source : e.target;
      const v = l1 < l2 ? e.target : e.source;
      const a = Math.min(l1, l2);
      const b = Math.max(l1, l2);
      const key = `${a}:${b}`;
      if (!pairsByGap.has(key)) pairsByGap.set(key, []);
      pairsByGap.get(key).push([u, v]);
    }
    let total = 0;
    for (const list of pairsByGap.values()) {
      for (let i = 0; i < list.length; i++) {
        const [u1, v1] = list[i];
        const pu1 = posOf.get(u1), pv1 = posOf.get(v1);
        for (let j = i + 1; j < list.length; j++) {
          const [u2, v2] = list[j];
          const pu2 = posOf.get(u2), pv2 = posOf.get(v2);
          if ((pu1 - pu2) * (pv1 - pv2) < 0) total++;
        }
      }
    }
    return total;
  }

  function orderLayersMinCrossings(layers, edgeList) {
    if (layers.length <= 1) return layers.map(col => col.slice().sort());
    const ordered = layers.map(col => col.slice().sort());
    const layerOf = new Map();
    ordered.forEach((col, li) => col.forEach(id => layerOf.set(id, li)));

    const preds = new Map();
    const succs = new Map();
    for (const e of edgeList) {
      const l1 = layerOf.get(e.source);
      const l2 = layerOf.get(e.target);
      if (l1 === undefined || l2 === undefined || l1 === l2) continue;
      const u = l1 < l2 ? e.source : e.target;
      const v = l1 < l2 ? e.target : e.source;
      if (!succs.has(u)) succs.set(u, []);
      if (!preds.has(v)) preds.set(v, []);
      succs.get(u).push(v);
      preds.get(v).push(u);
    }

    const posMap = () => {
      const pos = new Map();
      ordered.forEach(col => {
        const denom = Math.max(1, col.length - 1);
        col.forEach((id, idx) => pos.set(id, col.length === 1 ? 0.5 : idx / denom));
      });
      return pos;
    };

    const sortCol = (li, nbrMap) => {
      const pos = posMap();
      const col = ordered[li];
      const prevRank = new Map(col.map((id, idx) => [id, idx / Math.max(1, col.length - 1)]));
      col.sort((a, b) => {
        const na = nbrMap.get(a) || [];
        const nb = nbrMap.get(b) || [];
        const ba = na.length ? na.reduce((s, x) => s + (pos.get(x) ?? 0.5), 0) / na.length : prevRank.get(a);
        const bb = nb.length ? nb.reduce((s, x) => s + (pos.get(x) ?? 0.5), 0) / nb.length : prevRank.get(b);
        return (ba - bb) || a.localeCompare(b);
      });
    };

    for (let sweep = 0; sweep < 6; sweep++) {
      for (let li = 1; li < ordered.length; li++) sortCol(li, preds);
      for (let li = ordered.length - 2; li >= 0; li--) sortCol(li, succs);
    }

    // Exact permutation search for small columns (<= 6 nodes => <= 720 perms) + 2-opt swap for larger columns.
    function permuteExact(col) {
      const results = [];
      const arr = col.slice().sort();
      function build(start) {
        if (start === arr.length) { results.push(arr.slice()); return; }
        for (let i = start; i < arr.length; i++) {
          const t = arr[start]; arr[start] = arr[i]; arr[i] = t;
          build(start + 1);
          arr[i] = arr[start]; arr[start] = t;
        }
      }
      build(0);
      return results;
    }

    for (let pass = 0; pass < 4; pass++) {
      let improved = false;
      for (let li = 0; li < ordered.length; li++) {
        const col = ordered[li];
        if (col.length <= 1) continue;
        if (col.length <= 6) {
          let bestCol = col.slice();
          let bestCross = countCrossings(ordered, edgeList);
          for (const cand of permuteExact(col)) {
            ordered[li] = cand;
            const c = countCrossings(ordered, edgeList);
            if (c < bestCross) {
              bestCross = c;
              bestCol = cand.slice();
              improved = true;
            }
          }
          ordered[li] = bestCol;
        } else {
          for (let i = 0; i < col.length; i++) {
            for (let j = i + 1; j < col.length; j++) {
              const before = countCrossings(ordered, edgeList);
              const tmp = col[i]; col[i] = col[j]; col[j] = tmp;
              const after = countCrossings(ordered, edgeList);
              if (after < before) improved = true;
              else { col[j] = col[i]; col[i] = tmp; }
            }
          }
        }
      }
      if (!improved) break;
    }
    return ordered;
  }

  function countGeometricCrossings(segments) {
    const orient = (ax, ay, bx, by, cx, cy) => (bx - ax) * (cy - ay) - (by - ay) * (cx - ax);
    const samePt = (x1, y1, x2, y2) => Math.abs(x1 - x2) < 1 && Math.abs(y1 - y2) < 1;
    const intersects = (s1, s2) => {
      if (samePt(s1.x1, s1.y1, s2.x1, s2.y1) || samePt(s1.x1, s1.y1, s2.x2, s2.y2) ||
          samePt(s1.x2, s1.y2, s2.x1, s2.y1) || samePt(s1.x2, s1.y2, s2.x2, s2.y2)) {
        return false;
      }
      const o1 = orient(s1.x1, s1.y1, s1.x2, s1.y2, s2.x1, s2.y1);
      const o2 = orient(s1.x1, s1.y1, s1.x2, s1.y2, s2.x2, s2.y2);
      const o3 = orient(s2.x1, s2.y1, s2.x2, s2.y2, s1.x1, s1.y1);
      const o4 = orient(s2.x1, s2.y1, s2.x2, s2.y2, s1.x2, s1.y2);
      return (o1 * o2 < 0) && (o3 * o4 < 0);
    };
    let count = 0;
    for (let i = 0; i < segments.length; i++) {
      for (let j = i + 1; j < segments.length; j++) {
        if (segments[i].src === segments[j].src && segments[i].dst === segments[j].dst) continue;
        if (intersects(segments[i], segments[j])) count++;
      }
    }
    return count;
  }

  function computeLayers(ids, edgeList) {
    const idSet = new Set(ids);
    const adj = new Map(ids.map(id => [id, new Set()]));
    const indeg = new Map(ids.map(id => [id, 0]));
    for (const e of edgeList) {
      if (!idSet.has(e.source) || !idSet.has(e.target) || e.source === e.target) continue;
      if (!adj.get(e.source).has(e.target)) {
        adj.get(e.source).add(e.target);
        indeg.set(e.target, indeg.get(e.target) + 1);
      }
    }
    const level = new Map(ids.map(id => [id, 0]));
    const queue = ids.filter(id => indeg.get(id) === 0);
    const visited = new Set();
    while (queue.length) {
      const u = queue.shift();
      visited.add(u);
      for (const v of adj.get(u)) {
        level.set(v, Math.max(level.get(v), level.get(u) + 1));
        indeg.set(v, indeg.get(v) - 1);
        if (indeg.get(v) === 0) queue.push(v);
      }
    }
    for (const id of ids) {
      if (!visited.has(id)) {
        let maxPred = 0;
        for (const e of edgeList) {
          if (e.target === id && visited.has(e.source)) maxPred = Math.max(maxPred, level.get(e.source) + 1);
        }
        level.set(id, maxPred);
      }
    }
    const buckets = new Map();
    for (const id of ids) {
      const lv = level.get(id) || 0;
      if (!buckets.has(lv)) buckets.set(lv, []);
      buckets.get(lv).push(id);
    }
    return [...buckets.entries()].sort((a, b) => a[0] - b[0]).map(([, list]) => list.sort());
  }

  function unitCard(n, opts) {
    const o = opts || {};
    const k = n.design_id;
    const anchorId = o.anchorId || k;
    const hits = problems.get(k) || [];
    const relEdges = (o.edges || []).filter(e => e.source === k || e.target === k);
    const isBad = relEdges.some(severe) || hits.some(h => h.severity === 'hard_block');
    const isWarn = relEdges.some(flagged) || hits.length > 0 || Boolean(o.cyclic);
    const lockPrefix = n.isSyntheticGroup
      ? '📁 '
      : ['frozen', 'append_only'].includes(n.mutation_lock)
        ? '❄️ '
        : (n.contract_origin === 'human_pinned' || n.status === 'pinned') ? '🔒 ' : '✨ ';
    const statusCls = (n.contract_origin === 'human_pinned' || n.status === 'pinned') ? 'pinned' : 'assumed';
    const lockCls = n.mutation_lock === 'frozen' ? 'frozen' : '';
    const sevCls = isBad ? 'bad' : isWarn ? 'warn' : '';

    const card = el('div', null, ['unit', statusCls, lockCls, sevCls].filter(Boolean).join(' '));
    card.title = k;
    card.tabIndex = 0;
    card.dataset.anchor = anchorId;

    const head = el('div', null, 'unit-head');
    head.append(el('div', lockPrefix + (n.name || k), 'unit-title'));
    card.append(head);
    const defaultSummary = isLooseFileNode(n) ? '未归属源码文件（尚未纳入架构模块）' : '作用：无';
    const summaryText = (n.summary && n.summary.trim()) ? n.summary.trim() : defaultSummary;
    card.append(el('div', summaryText, 'unit-summary'));
    if (o.subtitle && o.subtitle !== summaryText) card.append(el('div', o.subtitle, 'unit-sub'));

    const meta = el('div', null, 'unit-meta');
    if (n.effect_purity === 'pure') meta.append(el('span', '无副作用', 'badge pure'));
    const fnCount = (n.interfaces || []).length;
    const dtCount = (n.data_types || []).length;
    if (fnCount) meta.append(el('span', `${fnCount}接口`, 'badge'));
    if (dtCount) meta.append(el('span', `${dtCount}类型`, 'badge'));
    const subCount = childrenMap.has(k) ? childrenMap.get(k).length : (n.members || []).length;
    if (subCount > 0) meta.append(el('span', childrenMap.has(k) ? `${subCount}子模块` : `${subCount}文件`, 'badge'));
    if (o.cyclic) meta.append(el('span', '双向循环', 'badge warn'));
    if (isBad) meta.append(el('span', '阻断违规', 'badge bad'));
    else if (isWarn) meta.append(el('span', '告警', 'badge warn'));
    card.append(meta);

    attachDragHandlers(card, anchorId, o.onSelect, o.onDoubleClick || (o.canDrill ? o.onDrill : o.onSelect));
    state.anchors.set(anchorId, card);
    return card;
  }

  function updateBoardBounds() {
    const board = get('board');
    if (state.focusFrameEl && state.focusSubKeys.length) {
      let minX = Infinity, minY = Infinity, maxX = -Infinity, maxY = -Infinity;
      for (const sk of state.focusSubKeys) {
        const elSub = state.anchors.get(sk);
        if (!elSub) continue;
        minX = Math.min(minX, elSub.offsetLeft);
        minY = Math.min(minY, elSub.offsetTop);
        maxX = Math.max(maxX, elSub.offsetLeft + elSub.offsetWidth);
        maxY = Math.max(maxY, elSub.offsetTop + elSub.offsetHeight);
      }
      if (Number.isFinite(minX)) {
        const padX = 24, padTop = 58, padBot = 22;
        state.focusFrameEl.style.left = Math.max(12, minX - padX) + 'px';
        state.focusFrameEl.style.top = Math.max(12, minY - padTop) + 'px';
        state.focusFrameEl.style.width = (maxX - minX + padX * 2) + 'px';
        state.focusFrameEl.style.height = (maxY - minY + padTop + padBot) + 'px';
      }
    }
    let w = 960, h = 520;
    for (const elem of state.anchors.values()) {
      w = Math.max(w, elem.offsetLeft + elem.offsetWidth + 80);
      h = Math.max(h, elem.offsetTop + elem.offsetHeight + 80);
    }
    if (state.focusFrameEl) {
      w = Math.max(w, state.focusFrameEl.offsetLeft + state.focusFrameEl.offsetWidth + 80);
      h = Math.max(h, state.focusFrameEl.offsetTop + state.focusFrameEl.offsetHeight + 80);
    }
    board.style.width = w + 'px';
    board.style.height = h + 'px';
  }

  function attachDragHandlers(card, anchorId, onSelect, onDoubleClick) {
    let startX = 0, startY = 0, origLeft = 0, origTop = 0, dragging = false, active = false;
    card.addEventListener('pointerdown', ev => {
      if (ev.button !== 0 || ev.target.closest('button')) return;
      ev.stopPropagation();
      active = true;
      dragging = false;
      startX = ev.clientX;
      startY = ev.clientY;
      origLeft = card.offsetLeft;
      origTop = card.offsetTop;
      card.setPointerCapture(ev.pointerId);
    });
    card.addEventListener('pointermove', ev => {
      if (!active) return;
      const dx = (ev.clientX - startX) / state.zoom;
      const dy = (ev.clientY - startY) / state.zoom;
      if (!dragging && Math.hypot(dx, dy) > 4) {
        dragging = true;
        card.classList.add('dragging');
      }
      if (dragging) {
        const nx = Math.max(16, Math.round(origLeft + dx));
        const ny = Math.max(16, Math.round(origTop + dy));
        card.style.left = nx + 'px';
        card.style.top = ny + 'px';
        viewPosMap().set(anchorId, { x: nx, y: ny });
        updateBoardBounds();
        drawEdges();
      }
    });
    const finish = ev => {
      if (!active) return;
      active = false;
      card.classList.remove('dragging');
      if (card.hasPointerCapture && card.hasPointerCapture(ev.pointerId)) {
        card.releasePointerCapture(ev.pointerId);
      }
      if (!dragging && onSelect) onSelect();
    };
    card.addEventListener('pointerup', finish);
    card.addEventListener('pointercancel', finish);
    card.addEventListener('dblclick', ev => {
      ev.stopPropagation();
      if (onDoubleClick) onDoubleClick();
    });
  }

  function buildInternalModel(mod) {
    const k = mod.design_id;
    if (childrenMap.has(k)) {
      const kids = childrenMap.get(k);
      const kidSet = new Set(kids.map(c => c.design_id));
      const mapChild = rawId => {
        let cur = rawId;
        while (cur && !kidSet.has(cur)) cur = rawById.get(cur)?.parent || null;
        return cur;
      };
      return { kind: 'children', items: kids, edges: aggregateEdges(rawEdges, mapChild) };
    }
    if (mod.isSyntheticGroup) {
      const kids = mod.syntheticChildren || [];
      const kidFiles = new Set(kids.map(c => c.design_id));
      const internalEdges = rawFileEdges
        .filter(fe => kidFiles.has(fe.source) && kidFiles.has(fe.target))
        .map(fe => ({ source: fe.source, target: fe.target, count: fe.count, modalities: fe.modalities, issues: [], payload_types: [], target_symbols: fe.target_symbols || [], observations: [] }));
      return { kind: 'children', items: kids, edges: internalEdges };
    }
    const members = (mod.members || []).slice().sort();
    if (members.length > 1) {
      const mSet = new Set(members);
      const memberSummaries = (mod.member_summaries && typeof mod.member_summaries === 'object') ? mod.member_summaries : {};
      const commonPrefix = members[0].includes('/') ? members[0].slice(0, members[0].lastIndexOf('/') + 1) : '';
      const items = members.map(path => {
        const shortName = commonPrefix && path.startsWith(commonPrefix) ? path.slice(commonPrefix.length) : path;
        const ifaces = (mod.interfaces || []).filter(i => i.qualified_name && i.qualified_name.includes(shortName.replace(/\.py$/, '')));
        return {
          design_id: path,
          name: shortName,
          summary: memberSummaries[path] || '',
          subtitle: path,
          members: [path],
          language: mod.language,
          effect_purity: mod.effect_purity,
          status: mod.status,
          contract_origin: mod.contract_origin,
          mutation_lock: mod.mutation_lock,
          interfaces: ifaces,
          data_types: [],
          isFileSubmodule: true,
          parentModuleId: k
        };
      });
      const internalEdges = rawFileEdges
        .filter(fe => mSet.has(fe.source) && mSet.has(fe.target))
        .map(fe => ({ source: fe.source, target: fe.target, count: fe.count, modalities: fe.modalities, issues: [], payload_types: [], target_symbols: fe.target_symbols || [], observations: [] }));
      return { kind: 'files', items, edges: internalEdges };
    }
    return { kind: 'single', items: [], edges: [] };
  }

  function enterFocus(modId) {
    if (state.focusStack[state.focusStack.length - 1] !== modId) state.focusStack.push(modId);
    for (const fid of state.focusStack) {
      if (archChildren(rawById.get(fid) || {}).length > 0) state.treeExpanded.add(fid);
    }
    state.selectedNode = modId;
    state.selectedEdge = null;
    state.tab = 'inspect';
    renderAll();
  }

  function exitToLevel(depth) {
    state.focusStack = state.focusStack.slice(0, depth);
    state.selectedNode = state.focusStack.length ? state.focusStack[state.focusStack.length - 1] : null;
    state.selectedEdge = null;
    renderAll();
  }

  function renderBreadcrumbs() {
    const bar = get('breadcrumbs');
    bar.replaceChildren();
    const rootBtn = el('button', '全局顶层', 'crumb' + (state.focusStack.length === 0 ? ' current' : ''));
    rootBtn.type = 'button';
    rootBtn.onclick = () => exitToLevel(0);
    bar.append(rootBtn);

    state.focusStack.forEach((id, idx) => {
      bar.append(el('span', '›'));
      const mod = allNodesMap.get(id);
      const isLast = idx === state.focusStack.length - 1;
      const b = el('button', mod?.name || id, 'crumb' + (isLast ? ' current' : ''));
      b.type = 'button';
      b.onclick = () => exitToLevel(idx + 1);
      bar.append(b);
    });

    if (state.focusStack.length > 0) {
      const backBtn = el('button', '← 返回上一层');
      backBtn.type = 'button';
      backBtn.style.padding = '2px 8px';
      backBtn.style.fontSize = '11.5px';
      backBtn.onclick = () => exitToLevel(state.focusStack.length - 1);
      bar.append(backBtn);
    }
  }

  function layoutColumnsCoords(orderedCols, startX, startY, colGap, rowGap) {
    const maxRows = Math.max(1, ...orderedCols.map(c => c.length));
    const maxColH = maxRows * CARD_H + Math.max(0, maxRows - 1) * rowGap;
    const coords = new Map();
    orderedCols.forEach((colIds, cIdx) => {
      const x = startX + cIdx * (CARD_W + colGap);
      const colH = colIds.length * CARD_H + Math.max(0, colIds.length - 1) * rowGap;
      const offsetY = Math.round((maxColH - colH) / 2);
      colIds.forEach((id, rIdx) => {
        coords.set(id, { x, y: startY + offsetY + rIdx * (CARD_H + rowGap) });
      });
    });
    return coords;
  }

  function renderLevel0(board) {
    const activeEdges = topEdges.filter(e => state.showInfra || (!infra(e.source) && !infra(e.target)) || flagged(e));
    const visibleTop = topNodes.filter(n => matchesQuery(n));
    const visibleMap = new Map(visibleTop.map(n => [n.design_id, n]));

    const colGroups = computeLayers(visibleTop.map(n => n.design_id), activeEdges);
    const orderedCols = orderLayersMinCrossings(colGroups, activeEdges);
    const autoCoords = layoutColumnsCoords(orderedCols, 42, 68, 118, 28);
    const saved = viewPosMap();

    orderedCols.forEach((colIds, cIdx) => {
      for (const id of colIds) {
        const n = visibleMap.get(id);
        if (!n) continue;
        const pos = saved.get(id) || autoCoords.get(id) || { x: 42, y: 68 };
        if (!saved.has(id)) saved.set(id, { ...pos });
        const card = unitCard(n, {
          edges: activeEdges,
          onSelect: () => enterFocus(n.design_id)
        });
        card.style.left = pos.x + 'px';
        card.style.top = pos.y + 'px';
        board.append(card);
      }
    });

    const visibleIds = new Set(visibleTop.map(n => n.design_id));
    state.visibleEdges = activeEdges
      .filter(e => visibleIds.has(e.source) && visibleIds.has(e.target))
      .map(e => ({ source: e.source, target: e.target, edge: e, kind: 'top' }));
  }

  function renderFocusMode(board, focusId) {
    const mod = allNodesMap.get(focusId);
    if (!mod) { exitToLevel(0); return; }

    const parentId = mod.parent;
    let peerNodes = [];
    let peerEdges = [];
    if (!parentId) {
      peerNodes = topNodes;
      peerEdges = topEdges;
    } else {
      peerNodes = childrenMap.get(parentId) || [];
      const peerSet = new Set(peerNodes.map(n => n.design_id));
      peerEdges = aggregateEdges(rawEdges, id => {
        let cur = id;
        while (cur && !peerSet.has(cur)) cur = rawById.get(cur)?.parent || null;
        return cur;
      });
    }
    const peerMap = new Map(peerNodes.map(n => [n.design_id, n]));
    const ringEdges = peerEdges.filter(e => (e.source === focusId || e.target === focusId) && (state.showInfra || (!infra(e.source) && !infra(e.target)) || flagged(e)));
    const incoming = ringEdges.filter(e => e.target === focusId);
    const outgoing = ringEdges.filter(e => e.source === focusId);
    const inIds = new Set(incoming.map(e => e.source));
    const outIds = new Set(outgoing.map(e => e.target));

    const internal = buildInternalModel(mod);
    const saved = viewPosMap();
    const nextVisibleEdges = [];
    const subPosY = new Map();
    state.focusSubKeys = [];

    // Central Focus Frame
    const frame = el('div', null, 'focus-frame ' + ((mod.contract_origin === 'human_pinned' || mod.status === 'pinned') ? 'pinned' : 'assumed'));
    const fHead = el('div', null, 'focus-frame-head');
    const lockPrefix = mod.isSyntheticGroup ? '📁 ' : mod.mutation_lock === 'frozen' ? '❄️ ' : (mod.status === 'pinned' ? '🔒 ' : '✨ ');
    const fTitle = el('div');
    fTitle.append(
      el('h2', lockPrefix + (mod.name || focusId)),
      el('div', (mod.summary && mod.summary.trim()) ? mod.summary.trim() : '作用：无', 'subline')
    );
    fHead.append(fTitle);
    const inspectSelfBtn = el('button', '查看本模块详情');
    inspectSelfBtn.type = 'button';
    inspectSelfBtn.onclick = ev => {
      ev.stopPropagation();
      state.selectedNode = focusId;
      state.selectedEdge = null;
      openDrawer('inspect');
      updateHighlights();
    };
    fHead.append(inspectSelfBtn);
    frame.append(fHead);
    board.append(frame);
    state.focusFrameEl = frame;
    state.anchors.set(`center:${focusId}`, frame);

    let frameLeft = 360, frameTop = 58, frameW = 320, frameH = 220;

    if (internal.kind === 'single') {
      const box = el('div');
      box.style.padding = '12px 14px';
      box.append(el('div', '本模块仅含单个源码文件：' + ((mod.members || [])[0] || focusId), 'subline'));
      for (const i of mod.interfaces || []) {
        const r = el('div', null, 'row ' + (i.verdict === 'MATCHED' ? '' : 'bad'));
        r.append(el('span', labelOf('verdict', i.verdict) + ' ', 'badge ' + (i.verdict === 'MATCHED' ? 'ok' : 'bad')), el('code', i.qualified_name + i.signature));
        box.append(r);
      }
      frame.append(box);
      frameW = 360;
      frameH = Math.max(150, 90 + (mod.interfaces || []).length * 36);
      frame.style.left = frameLeft + 'px';
      frame.style.top = frameTop + 'px';
      frame.style.width = frameW + 'px';
      frame.style.height = frameH + 'px';
    } else {
      const subItems = internal.items.filter(matchesQuery);
      const subIds = subItems.map(x => x.design_id);
      const subSet = new Set(subIds);
      const itemById = new Map(subItems.map(x => [x.design_id, x]));
      const orderedCols = orderLayersMinCrossings(computeLayers(subIds, internal.edges), internal.edges);
      const subCoords = layoutColumnsCoords(orderedCols, 384, 114, 92, 24);

      orderedCols.forEach(colIds => {
        const denom = Math.max(1, colIds.length - 1);
        colIds.forEach((sid, rIdx) => {
          subPosY.set(sid, colIds.length === 1 ? 0.5 : rIdx / denom);
          const anchorId = `sub:${sid}`;
          state.focusSubKeys.push(anchorId);
          const item = itemById.get(sid);
          const pos = saved.get(anchorId) || subCoords.get(sid) || { x: 384, y: 114 };
          if (!saved.has(anchorId)) saved.set(anchorId, { ...pos });
          const canDrill = childrenMap.has(sid) || (item.members || []).length > 1;
          const card = unitCard(item, {
            anchorId,
            subtitle: item.subtitle,
            edges: internal.edges,
            onSelect: () => {
              if (canDrill) {
                enterFocus(sid);
              } else {
                state.selectedNode = sid;
                state.selectedEdge = null;
                state.tab = 'inspect';
                renderAside();
                updateHighlights();
              }
            }
          });
          card.style.left = pos.x + 'px';
          card.style.top = pos.y + 'px';
          board.append(card);
        });
      });

      let maxSubX = 384 + CARD_W, maxSubY = 114 + CARD_H;
      for (const sk of state.focusSubKeys) {
        const p = saved.get(sk);
        if (p) {
          maxSubX = Math.max(maxSubX, p.x + CARD_W);
          maxSubY = Math.max(maxSubY, p.y + CARD_H);
        }
      }
      frameW = Math.max(300, maxSubX - 384 + 48);
      frameH = Math.max(180, maxSubY - 114 + 80);

      for (const ie of internal.edges) {
        if (subSet.has(ie.source) && subSet.has(ie.target)) {
          nextVisibleEdges.push({ source: `sub:${ie.source}`, target: `sub:${ie.target}`, edge: ie, kind: 'internal' });
        }
      }
    }

    function ringAlignScore(peerId, isInbound) {
      const peer = allNodesMap.get(peerId);
      const peerFiles = peer?.members || [peerId];
      const modFiles = mod.members || [];
      let sum = 0, w = 0;
      for (const pf of peerFiles) {
        for (const mf of modFiles) {
          const fe = fileEdgeMap.get(isInbound ? `${pf}->${mf}` : `${mf}->${pf}`);
          if (fe && subPosY.has(mf)) {
            const cnt = fe.count || 1;
            sum += subPosY.get(mf) * cnt;
            w += cnt;
          }
        }
      }
      return w > 0 ? sum / w : 0.5;
    }

    incoming.sort((a, b) => (ringAlignScore(a.source, true) - ringAlignScore(b.source, true)) || (b.count - a.count) || a.source.localeCompare(b.source));
    outgoing.sort((a, b) => (ringAlignScore(a.target, false) - ringAlignScore(b.target, false)) || (b.count - a.count) || a.target.localeCompare(b.target));

    const leftLbl = el('div', `上游调用者 (${incoming.length})`, 'zone-label');
    leftLbl.style.left = '36px'; leftLbl.style.top = '16px';
    board.append(leftLbl);

    incoming.forEach((e, idx) => {
      const peer = peerMap.get(e.source);
      if (!peer) return;
      const anchorId = `in:${e.source}`;
      const pos = saved.get(anchorId) || { x: 36, y: 58 + idx * (CARD_H + 24) };
      if (!saved.has(anchorId)) saved.set(anchorId, { ...pos });
      const card = unitCard(peer, {
        anchorId,
        cyclic: outIds.has(e.source),
        edges: [e],
        onSelect: () => {
          state.focusStack[state.focusStack.length - 1] = peer.design_id;
          state.selectedNode = peer.design_id;
          state.selectedEdge = null;
          renderAll();
        }
      });
      card.style.left = pos.x + 'px';
      card.style.top = pos.y + 'px';
      board.append(card);
      nextVisibleEdges.push({ source: anchorId, target: `center:${focusId}`, edge: e, kind: 'ring-in', peerId: e.source });
    });

    const rightX = frameLeft + frameW + 105;
    const rightLbl = el('div', `下游被依赖 (${outgoing.length})`, 'zone-label');
    rightLbl.style.left = rightX + 'px'; rightLbl.style.top = '16px';
    board.append(rightLbl);

    outgoing.forEach((e, idx) => {
      const peer = peerMap.get(e.target);
      if (!peer) return;
      const anchorId = `out:${e.target}`;
      const pos = saved.get(anchorId) || { x: rightX, y: 58 + idx * (CARD_H + 24) };
      if (!saved.has(anchorId)) saved.set(anchorId, { ...pos });
      const card = unitCard(peer, {
        anchorId,
        cyclic: inIds.has(e.target),
        edges: [e],
        onSelect: () => {
          state.focusStack[state.focusStack.length - 1] = peer.design_id;
          state.selectedNode = peer.design_id;
          state.selectedEdge = null;
          renderAll();
        }
      });
      card.style.left = pos.x + 'px';
      card.style.top = pos.y + 'px';
      board.append(card);
      nextVisibleEdges.push({ source: `center:${focusId}`, target: anchorId, edge: e, kind: 'ring-out', peerId: e.target });
    });

    state.visibleEdges = nextVisibleEdges;
  }

  function boxMetrics(elem) {
    return {
      left: elem.offsetLeft,
      top: elem.offsetTop,
      width: elem.offsetWidth || CARD_W,
      height: elem.offsetHeight || CARD_H,
      right: elem.offsetLeft + (elem.offsetWidth || CARD_W),
      bottom: elem.offsetTop + (elem.offsetHeight || CARD_H),
      cx: elem.offsetLeft + (elem.offsetWidth || CARD_W) / 2,
      cy: elem.offsetTop + (elem.offsetHeight || CARD_H) / 2
    };
  }

  function drawEdges() {
    const svg = get('edges-svg');
    const board = get('board');
    const w = Math.max(board.offsetWidth, 400);
    const h = Math.max(board.offsetHeight, 400);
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

    const portGroups = new Map();
    const segs = [];
    for (const item of state.visibleEdges) {
      const aEl = state.anchors.get(item.source);
      const bEl = state.anchors.get(item.target);
      if (!aEl || !bEl) continue;
      const a = boxMetrics(aEl);
      const b = boxMetrics(bEl);

      let sideA = 'right', sideB = 'left', sameCol = false;
      if (item.kind !== 'ring-in' && item.kind !== 'ring-out') {
        const dxCenter = b.cx - a.cx;
        const dyCenter = b.cy - a.cy;
        if (Math.abs(b.left - a.left) < 40 && Math.abs(dyCenter) > 20) {
          sameCol = true;
          sideA = 'right'; sideB = 'right';
        } else if (Math.abs(dxCenter) < 90 && Math.abs(dyCenter) > a.height + 16) {
          sideA = dyCenter >= 0 ? 'bottom' : 'top';
          sideB = dyCenter >= 0 ? 'top' : 'bottom';
        } else {
          sideA = dxCenter >= 0 ? 'right' : 'left';
          sideB = dxCenter >= 0 ? 'left' : 'right';
        }
      }
      const keyA = `${item.source}:${sideA}`;
      const keyB = `${item.target}:${sideB}`;
      if (!portGroups.has(keyA)) portGroups.set(keyA, []);
      if (!portGroups.has(keyB)) portGroups.set(keyB, []);
      const rec = { item, a, b, sideA, sideB, sameCol, keyA, keyB };
      portGroups.get(keyA).push({ rec, coord: (sideA === 'top' || sideA === 'bottom') ? b.cx : b.cy, otherId: item.target });
      portGroups.get(keyB).push({ rec, coord: (sideB === 'top' || sideB === 'bottom') ? a.cx : a.cy, otherId: item.source });
      segs.push(rec);
    }

    const portOffset = new Map();
    for (const [pkey, list] of portGroups) {
      list.sort((u, v) => (u.coord - v.coord) || u.otherId.localeCompare(v.otherId));
      const n = list.length;
      list.forEach((entry, idx) => {
        const norm = n === 1 ? 0 : (idx / (n - 1) - 0.5);
        portOffset.set(`${pkey}->${entry.rec.item.source}->${entry.rec.item.target}`, norm);
      });
    }

    let sameColSlot = 0;
    let bypassTopSlot = 0;
    let bypassBotSlot = 0;
    const geomSegs = [];
    const activeEdgeKey = state.selectedEdge ? `${state.selectedEdge.source}->${state.selectedEdge.target}` : null;

    for (const rec of segs) {
      const { item, a, b, sideA, sideB, sameCol, keyA, keyB } = rec;
      const e = item.edge;
      const offA = portOffset.get(`${keyA}->${item.source}->${item.target}`) || 0;
      const offB = portOffset.get(`${keyB}->${item.source}->${item.target}`) || 0;

      const portXY = (box, side, norm) => {
        if (side === 'left') return [box.left, box.cy + Math.max(0, box.height - 24) * norm];
        if (side === 'right') return [box.right, box.cy + Math.max(0, box.height - 24) * norm];
        if (side === 'top') return [box.cx + Math.max(0, box.width - 36) * norm, box.top];
        return [box.cx + Math.max(0, box.width - 36) * norm, box.bottom];
      };

      let [x1, y1] = portXY(a, sideA, offA);
      let [x2, y2] = portXY(b, sideB, offB);
      if (item.kind === 'ring-in') {
        y2 = Math.max(b.top + 54, Math.min(b.bottom - 18, y1));
      } else if (item.kind === 'ring-out') {
        y1 = Math.max(a.top + 54, Math.min(a.bottom - 18, y2));
      }

      geomSegs.push({ src: item.source, dst: item.target, x1, y1, x2, y2 });

      let d, lx, ly;
      const horizDist = Math.abs(x2 - x1);
      if (sameCol) {
        const dx = 30 + (sameColSlot++ % 5) * 14;
        const cx1 = x1 + dx, cx2 = x2 + dx;
        d = `M ${x1.toFixed(1)} ${y1.toFixed(1)} C ${cx1.toFixed(1)} ${y1.toFixed(1)}, ${cx2.toFixed(1)} ${y2.toFixed(1)}, ${x2.toFixed(1)} ${y2.toFixed(1)}`;
        lx = (x1 + 3 * cx1 + 3 * cx2 + x2) / 8;
        ly = (y1 + y2) / 2 - 4;
      } else if (sideA === 'top' || sideA === 'bottom') {
        const dy = Math.max(28, Math.abs(y2 - y1) * 0.45);
        const dirY = y2 >= y1 ? 1 : -1;
        const cy1 = y1 + dirY * dy, cy2 = y2 - dirY * dy;
        d = `M ${x1.toFixed(1)} ${y1.toFixed(1)} C ${x1.toFixed(1)} ${cy1.toFixed(1)}, ${x2.toFixed(1)} ${cy2.toFixed(1)}, ${x2.toFixed(1)} ${y2.toFixed(1)}`;
        lx = (x1 + x2) / 2;
        ly = (y1 + 3 * cy1 + 3 * cy2 + y2) / 8;
      } else if (horizDist > (CARD_W + 170) && item.kind !== 'ring-in' && item.kind !== 'ring-out') {
        const minX = Math.min(x1, x2) + 8;
        const maxX = Math.max(x1, x2) - 8;
        let obsMinTop = Infinity, obsMaxBot = -Infinity;
        for (const [aid, elem] of state.anchors) {
          if (aid === item.source || aid === item.target || !elem.classList.contains('unit')) continue;
          const m = boxMetrics(elem);
          if (m.cx > minX && m.cx < maxX) {
            obsMinTop = Math.min(obsMinTop, m.top);
            obsMaxBot = Math.max(obsMaxBot, m.bottom);
          }
        }
        const midY = (y1 + y2) / 2;
        let bypassY;
        if (Number.isFinite(obsMinTop)) {
          const topCand = Math.max(12, obsMinTop - 28 - (bypassTopSlot % 4) * 14);
          const botCand = obsMaxBot + 28 + (bypassBotSlot % 4) * 14;
          const goTop = Math.abs(midY - topCand) <= Math.abs(botCand - midY);
          if (goTop) { bypassTopSlot++; bypassY = topCand; }
          else { bypassBotSlot++; bypassY = botCand; }
        } else {
          const goTop = midY < (h / 2);
          bypassY = goTop
            ? Math.max(12, Math.min(y1, y2) - 42 - (bypassTopSlot++ % 4) * 14)
            : Math.max(y1, y2) + 42 + (bypassBotSlot++ % 4) * 14;
        }
        const dirX = x2 >= x1 ? 1 : -1;
        const cx1 = x1 + dirX * 52, cx2 = x2 - dirX * 52;
        d = `M ${x1.toFixed(1)} ${y1.toFixed(1)} C ${cx1.toFixed(1)} ${bypassY.toFixed(1)}, ${cx2.toFixed(1)} ${bypassY.toFixed(1)}, ${x2.toFixed(1)} ${y2.toFixed(1)}`;
        lx = (x1 + x2) / 2;
        ly = (y1 + 6 * bypassY + y2) / 8 - 4;
      } else {
        const dx = Math.max(28, horizDist * 0.45);
        const dirX = sideA === 'right' ? 1 : -1;
        const dirB = sideB === 'left' ? -1 : 1;
        const cx1 = x1 + dirX * dx, cx2 = x2 + dirB * dx;
        d = `M ${x1.toFixed(1)} ${y1.toFixed(1)} C ${cx1.toFixed(1)} ${y1.toFixed(1)}, ${cx2.toFixed(1)} ${y2.toFixed(1)}, ${x2.toFixed(1)} ${y2.toFixed(1)}`;
        lx = (x1 + 3 * cx1 + 3 * cx2 + x2) / 8;
        ly = (y1 + y2) / 2 - 4;
      }

      const isEdgeSelected = activeEdgeKey === `${e.source}->${e.target}`;
      const selSub = state.selectedNode && state.anchors.has(`sub:${state.selectedNode}`);
      const selTop = state.selectedNode && state.anchors.has(state.selectedNode);
      let related = isEdgeSelected;
      if (selSub) {
        if (item.kind === 'internal') related = e.source === state.selectedNode || e.target === state.selectedNode;
        else if (item.kind === 'ring-in') {
          const peer = allNodesMap.get(item.peerId);
          related = (peer?.members || [item.peerId]).some(pf => fileEdgeMap.has(`${pf}->${state.selectedNode}`));
        } else if (item.kind === 'ring-out') {
          const peer = allNodesMap.get(item.peerId);
          related = (peer?.members || [item.peerId]).some(pf => fileEdgeMap.has(`${state.selectedNode}->${pf}`));
        }
      } else if (selTop) {
        related = e.source === state.selectedNode || e.target === state.selectedNode;
      }

      const hasFilter = Boolean(selSub || selTop || activeEdgeKey);
      const opacity = hasFilter ? (related ? 1 : 0.14) : 0.86;
      const tone = severe(e) ? 'bad' : flagged(e) ? 'warn' : (item.kind === 'ring-in' ? 'blue' : 'teal');
      const color = tone === 'bad' ? '#b0302a' : tone === 'warn' ? '#b37618' : tone === 'blue' ? '#275d8a' : '#3a7a6b';
      const width = related ? 2.6 : (flagged(e) ? 2.1 : 1.5);

      const path = svgEl('path', {
        d, fill: 'none', stroke: color, 'stroke-width': width,
        'stroke-opacity': opacity, 'marker-end': `url(#arrow-${tone})`
      });
      if (flagged(e)) path.setAttribute('stroke-dasharray', '5 3');
      const hit = svgEl('path', { d, fill: 'none', stroke: 'transparent', 'stroke-width': 12, class: 'edge-hit' });
      hit.onclick = ev => { ev.stopPropagation(); selectEdge(e); };
      svg.append(path, hit);

      if (state.showLabels && (related || state.visibleEdges.length <= 28)) {
        const lbl = svgEl('text', {
          x: lx.toFixed(1), y: ly.toFixed(1), fill: color,
          'font-size': '10.5', 'font-weight': '600', 'text-anchor': 'middle', 'fill-opacity': opacity
        });
        lbl.textContent = e.payload_types?.length ? e.payload_types[0] : String(e.count || '');
        svg.append(lbl);
      }
    }

    const geomCross = countGeometricCrossings(geomSegs);
    const scopeText = state.focusStack.length
      ? `聚焦「${allNodesMap.get(state.focusStack[state.focusStack.length - 1])?.name || ''}」`
      : '顶层视图';
    get('canvas-status').textContent = `${scopeText} · ${state.anchors.size} 个节点 · ${state.visibleEdges.length} 条连线 · 几何交叉 ${geomCross} 处`;
  }

  function updateHighlights() {
    const sel = state.selectedNode;
    const isSub = sel && state.anchors.has(`sub:${sel}`);
    const isTop = sel && state.anchors.has(sel);
    const neigh = new Set();
    if (isSub) {
      neigh.add(`sub:${sel}`);
      for (const item of state.visibleEdges) {
        if (item.kind === 'internal' && (item.edge.source === sel || item.edge.target === sel)) {
          neigh.add(item.source); neigh.add(item.target);
        } else if (item.kind === 'ring-in') {
          const peer = allNodesMap.get(item.peerId);
          if ((peer?.members || [item.peerId]).some(pf => fileEdgeMap.has(`${pf}->${sel}`))) neigh.add(item.source);
        } else if (item.kind === 'ring-out') {
          const peer = allNodesMap.get(item.peerId);
          if ((peer?.members || [item.peerId]).some(pf => fileEdgeMap.has(`${sel}->${pf}`))) neigh.add(item.target);
        }
      }
    } else if (isTop) {
      neigh.add(sel);
      for (const item of state.visibleEdges) {
        if (item.edge.source === sel || item.edge.target === sel) {
          neigh.add(item.source); neigh.add(item.target);
        }
      }
    }
    const filtering = isSub || isTop;
    for (const [aid, elem] of state.anchors) {
      if (!elem.classList.contains('unit')) continue;
      const isSelected = aid === `sub:${sel}` || aid === sel;
      elem.classList.toggle('selected', isSelected);
      elem.classList.toggle('neighbor', filtering && !isSelected && neigh.has(aid));
      elem.classList.toggle('dimmed', filtering && !neigh.has(aid));
    }
    drawEdges();
  }

  function renderCanvas() {
    state.anchors.clear();
    state.focusFrameEl = null;
    state.focusSubKeys = [];
    const board = get('board');
    const svg = get('edges-svg');
    board.replaceChildren(svg);
    renderBreadcrumbs();
    if (state.focusStack.length === 0) renderLevel0(board);
    else renderFocusMode(board, state.focusStack[state.focusStack.length - 1]);
    updateBoardBounds();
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
    const n = allNodesMap.get(k);
    if (!n) {
      box.append(el('h2', k.split('/').pop() || k), el('code', k));
      const inEdges = rawFileEdges.filter(fe => fe.target === k);
      const outEdges = rawFileEdges.filter(fe => fe.source === k);
      const sec = (title, items) => {
        const s = el('div', null, 'section');
        s.append(el('h3', `${title} (${items.length})`), ...(items.length ? items : [el('div', '无', 'empty')]));
        box.append(s);
      };
      sec('上游文件引用', inEdges.map(channelRow));
      sec('下游文件依赖', outEdges.map(channelRow));
      return;
    }

    box.append(el('h2', n.name || k), el('code', k));
    box.append(el('div', '作用：' + ((n.summary && n.summary.trim()) ? n.summary.trim() : '无'), 'row'));
    const meta = el('div', null, 'unit-meta');
    meta.style.margin = '6px 0';
    for (const [txt, cls] of [
      [labelOf('status', n.status || 'observed'), n.status === 'pinned' ? 'ok' : ''],
      [(n.language || 'python').toUpperCase(), n.language === 'cpp' ? 'cpp' : ''],
      [labelOf('purity', n.effect_purity || 'effectful'), n.effect_purity === 'pure' ? 'pure' : ''],
      [labelOf('lock', n.mutation_lock || 'unlocked'), ''],
      [`内聚度 ${n.cohesion ?? 1.0}`, 'info']
    ]) {
      meta.append(el('span', txt, 'badge ' + cls));
    }
    box.append(meta);
    if (n.target_path) box.append(el('div', '目标目录: ' + n.target_path, 'subline'));

    if (!n.isSyntheticGroup) {
      const actions = el('div', null, 'action-box');
      actions.append(el('h3', '契约变更操作'));
      const row1 = el('div', null, 'action-row');
      const pinBtn = el('button', n.status === 'pinned' ? '已锁定' : '加入锁定操作', 'primary');
      pinBtn.type = 'button';
      pinBtn.disabled = n.status === 'pinned';
      pinBtn.onclick = () => stageAndRefresh({ op: 'pin', design_id: k, actor: 'viewer' });
      const lockSel = el('select');
      for (const lv of ['unlocked', 'contract_pinned', 'append_only', 'frozen']) {
        const opt = el('option', labelOf('lock', lv));
        opt.value = lv;
        if (lv === n.mutation_lock) opt.selected = true;
        lockSel.append(opt);
      }
      const lockBtn = el('button', '设置写保护');
      lockBtn.type = 'button';
      lockBtn.onclick = () => stageAndRefresh({ op: 'set_lock', design_id: k, lock: lockSel.value });
      row1.append(pinBtn, lockSel, lockBtn);

      const row2 = el('div', null, 'action-row');
      const targetSel = el('select');
      for (const other of rawNodes) {
        if (other.design_id !== k) {
          const opt = el('option', other.design_id);
          opt.value = other.design_id;
          targetSel.append(opt);
        }
      }
      const edgeKind = el('select');
      for (const [ek, ekLabel] of [['add_edge', '允许依赖'], ['forbid_edge', '禁止依赖']]) {
        const opt = el('option', ekLabel);
        opt.value = ek;
        edgeKind.append(opt);
      }
      const edgeBtn = el('button', '加入依赖规则');
      edgeBtn.type = 'button';
      edgeBtn.disabled = !targetSel.options.length;
      edgeBtn.onclick = () => {
        const op = edgeKind.value === 'forbid_edge'
          ? { op: 'forbid_edge', source: k, target: targetSel.value, rationale: '通过架构视图声明' }
          : { op: 'add_edge', source: k, target: targetSel.value, kind: 'depends_on' };
        stageAndRefresh(op);
      };
      row2.append(edgeKind, targetSel, edgeBtn);
      const row3 = el('div', null, 'action-row');
      const nameInput = el('input');
      nameInput.placeholder = '模块名称';
      nameInput.value = n.name || '';
      nameInput.style.flex = '1';
      const sumInput = el('input');
      sumInput.placeholder = '模块作用描述（由 Agent 或人工填写）';
      sumInput.value = n.summary || '';
      sumInput.style.flex = '2';
      const descBtn = el('button', '保存描述');
      descBtn.type = 'button';
      descBtn.onclick = () => stageAndRefresh({ op: 'set_description', design_id: k, name: nameInput.value, summary: sumInput.value });
      row3.append(nameInput, sumInput, descBtn);
      actions.append(row1, row2, row3);
      box.append(actions);
    }

    const sec = (title, items) => {
      if (!items.length) return;
      const s = el('div', null, 'section');
      s.append(el('h3', `${title} (${items.length})`), ...items);
      box.append(s);
    };
    sec('对外导出符号', (n.exports || []).map(x => el('div', x, 'row')));
    sec('公开接口', (n.interfaces || []).map(i => {
      const r = el('div', null, 'row ' + (i.verdict === 'MATCHED' ? '' : 'bad'));
      r.append(el('span', labelOf('verdict', i.verdict) + ' ', 'badge ' + (i.verdict === 'MATCHED' ? 'ok' : 'bad')), el('code', i.qualified_name + i.signature));
      return r;
    }));
    sec('数据结构', (n.data_types || []).map(d => {
      const r = el('div', null, 'row ' + (d.verdict === 'MATCHED' ? '' : 'bad'));
      r.append(el('span', labelOf('verdict', d.verdict) + ' ', 'badge ' + (d.verdict === 'MATCHED' ? 'ok' : 'bad')), el('code', `${d.name} (${Object.keys(d.fields || {}).length} 个字段)`));
      return r;
    }));
    sec('包含文件', (n.members || []).map(m => el('div', m, 'row')));
    const hits = problems.get(k) || [];
    sec('静态检查结果', hits.map(f => el('div', `${labelOf('severity', f.severity)} · ${f.file}:${f.line} · ${f.message}`, 'row ' + (f.severity === 'hard_block' ? 'bad' : 'warn'))));
    const depEdges = (n.isSyntheticGroup ? topEdges : rawEdges).filter(e => e.source === k || e.target === k);
    sec('模块依赖', depEdges.map(channelRow));
  }

  function renderEdgeInspector(box, e) {
    box.append(el('h2', `${e.source} → ${e.target}`), el('div', `静态引用次数: ${e.count}`, 'subline'));
    const mods = e.modalities || {};
    const badges = el('div', null, 'unit-meta');
    badges.style.margin = '6px 0';
    badges.append(
      el('span', `确定依赖 ${mods.must ?? 0}`, 'badge ok'),
      el('span', `条件依赖 ${mods.may ?? 0}`, 'badge info'),
      el('span', `未解析调用 ${mods.unknown ?? 0}`, 'badge ' + ((mods.unknown || 0) > 0 ? 'warn' : ''))
    );
    box.append(badges);

    const actions = el('div', null, 'action-box');
    actions.append(el('h3', '依赖约束操作'));
    const row = el('div', null, 'action-row');
    const forbidBtn = el('button', '加入禁止依赖', 'danger');
    forbidBtn.type = 'button';
    forbidBtn.onclick = () => stageAndRefresh({ op: 'forbid_edge', source: e.source, target: e.target, rationale: '在架构视图中标记禁止' });
    const allowBtn = el('button', '加入允许依赖');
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
    sec('违规与告警', (e.issues || []).map(i => el('div', `${labelOf('severity', i.severity || 'visual_warning')} · ${i.message || i.reason || JSON.stringify(i)}`, 'row ' + (i.severity === 'hard_block' ? 'bad' : 'warn'))));
    sec('跨模块传递类型', (e.payload_types || []).map(p => el('div', p, 'row')));
    sec('目标符号', (e.target_symbols || []).map(s => el('div', s, 'row')));
    sec('源码引用位置', (e.observations || []).map(o => el('div', `${o.source_file}:${o.line} → ${o.target_symbol || o.target_file} (${o.relation_modality === 'must' ? '确定依赖' : o.relation_modality === 'may' ? '条件依赖' : '未解析调用'})`, 'row')));
  }

  function renderOverview(box) {
    box.append(el('h2', '架构总览与模块聚类'));
    const addList = (title, items, onClick) => {
      const s = el('div', null, 'section');
      s.append(el('h3', `${title} (${items.length})`));
      if (!items.length) s.append(el('div', '无', 'empty'));
      for (const item of items) {
        const b = el('button', item.label, 'channel-btn ' + (item.cls || ''));
        b.type = 'button';
        b.onclick = () => onClick(item.value);
        s.append(b);
      }
      box.append(s);
    };
    addList('循环依赖（强连通分量）', cycles.map(c => ({ label: c.join(' ↔ '), value: c[0], cls: 'warn' })), id => enterFocus(rootOf(id)));
    addList('高耦合模块', godNodes.map(id => ({ label: id, value: id, cls: 'warn' })), id => enterFocus(rootOf(id)));
    const sarSec = el('div', null, 'section');
    sarSec.append(el('h3', '静态模块聚类摘要'));
    sarSec.append(el('pre', JSON.stringify({
      模块化质量_MQ: sar.turbo_mq ?? null,
      聚类模块数: Array.isArray(sar.clusters) ? sar.clusters.length : 0,
      基础设施候选: sar.support_base || [],
      桥接节点: sar.bridge_nodes || [],
      异常跨层依赖: sar.surprising_edges || []
    }, null, 2), 'code-box'));
    box.append(sarSec);

    const diagSec = el('div', null, 'section');
    diagSec.append(el('h3', `静态检查问题 (${findings.length})`));
    if (!findings.length) diagSec.append(el('div', '无护栏或契约违规问题。', 'empty'));
    for (const f of findings.slice(0, 60)) {
      diagSec.append(el('div', `${labelOf('severity', f.severity)} · ${f.rule_id} · ${f.file}:${f.line} — ${f.message}`, 'row ' + (f.severity === 'hard_block' ? 'bad' : 'warn')));
    }
    box.append(diagSec);
  }

  function renderDeltaTab(box) {
    box.append(el('h2', '待提交契约变更'));
    const ops = host.getStagedOps();
    const hint = el('div', isLive ? '在线模式：通过工作台接口预览并提交契约变更。' : '离线模式：编辑暂存于浏览器内存，导出 delta.json 后由终端命令提交。', 'subline');
    box.append(hint);

    const toolbar = el('div', null, 'action-box');
    const row = el('div', null, 'action-row');
    const pinAll = el('button', '锁定全部草案');
    pinAll.type = 'button';
    pinAll.onclick = () => stageAndRefresh({ op: 'pin', actor: 'viewer' });
    const clearBtn = el('button', '清空');
    clearBtn.type = 'button';
    clearBtn.disabled = !ops.length;
    clearBtn.onclick = () => {
      host.clearStagedOps();
      state.lastPreview = null;
      state.lastCommit = null;
      get('delta-count').textContent = '0';
      renderAside();
    };
    const previewBtn = el('button', '变更预览');
    previewBtn.type = 'button';
    previewBtn.disabled = !ops.length;
    previewBtn.onclick = async () => {
      state.lastPreview = await host.previewDelta(host.getStagedOps());
      renderAside();
    };
    const commitBtn = el('button', isLive ? '提交变更' : '导出变更文件 (delta.json)', 'primary');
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
    listSec.append(el('h3', `已暂存操作 (${ops.length})`));
    if (!ops.length) listSec.append(el('div', '暂无待提交操作。请在画布中选择模块或连线添加契约变更。', 'empty'));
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
      pSec.append(el('h3', '预览结果'), el('pre', JSON.stringify(state.lastPreview, null, 2), 'code-box'));
      box.append(pSec);
    }
    if (state.lastCommit) {
      const cSec = el('div', null, 'section');
      cSec.append(el('h3', '导出结果'));
      if (state.lastCommit.cli_command) cSec.append(el('div', '请在终端执行: ' + state.lastCommit.cli_command, 'row'));
      cSec.append(el('pre', state.lastCommit.delta_json || JSON.stringify(state.lastCommit, null, 2), 'code-box'));
      box.append(cSec);
    }

    const capSec = el('div', null, 'section');
    capSec.append(el('h3', '宿主接口能力 (window.TREVIDEV_HOST)'));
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
      else box.append(el('div', '拖拽画布上的模块可自由调整布局；点击模块直接进入模块内部视图，或点击「自动排布」减少连线交叉。', 'empty'));
    } else if (state.tab === 'overview') {
      renderOverview(box);
    } else {
      renderDeltaTab(box);
    }
  }

  function selectEdge(edge) {
    state.selectedEdge = edge;
    openDrawer('inspect');
    updateHighlights();
  }

  function renderAll() {
    renderModuleTree();
    renderCanvas();
    renderAside();
  }

  function setZoom(z) {
    state.zoom = Math.max(0.35, Math.min(2.2, z));
    get('drawing').style.transform = `scale(${state.zoom})`;
    get('zoom-reset').textContent = Math.round(state.zoom * 100) + '%';
    drawEdges();
  }

  get('toggle-tree-btn').onclick = () => {
    state.leftOpen = !state.leftOpen;
    applyWorkspaceLayout();
  };
  get('collapse-tree-btn').onclick = () => {
    state.leftOpen = false;
    applyWorkspaceLayout();
  };
  const expandAllBtn = get('toggle-expand-all-btn');
  if (expandAllBtn) {
    expandAllBtn.onclick = () => {
      const allExpanded = archContainerIds.length > 0 && archContainerIds.every(id => state.treeExpanded.has(id));
      if (allExpanded) state.treeExpanded.clear();
      else for (const id of archContainerIds) state.treeExpanded.add(id);
      renderModuleTree();
    };
  }
  get('toggle-inspector-btn').onclick = () => {
    state.rightOpen = !state.rightOpen;
    applyWorkspaceLayout();
    if (state.rightOpen) renderAside();
  };
  get('close-inspector-btn').onclick = () => {
    state.rightOpen = false;
    applyWorkspaceLayout();
  };
  get('auto-layout-btn').onclick = () => {
    state.positionsByView.delete(currentViewKey());
    renderCanvas();
  };
  document.querySelectorAll('.tab').forEach(tab => {
    tab.onclick = () => {
      state.tab = tab.dataset.tab || 'inspect';
      renderAside();
    };
  });
  get('delta-tab-btn').onclick = () => openDrawer('delta');
  get('search').oninput = e => { state.query = e.target.value.trim(); renderModuleTree(); renderCanvas(); };
  get('show-infra').onchange = e => { state.showInfra = e.target.checked; renderCanvas(); };
  get('show-labels').onchange = e => { state.showLabels = e.target.checked; drawEdges(); };
  get('zoom-out').onclick = () => setZoom(state.zoom / 1.18);
  get('zoom-in').onclick = () => setZoom(state.zoom * 1.18);
  get('zoom-reset').onclick = () => setZoom(1);
  get('zoom-fit').onclick = () => {
    const sc = get('scene');
    const board = get('board');
    const w = board.offsetWidth || 1;
    setZoom(Math.min(1, (sc.clientWidth - 24) / w));
  };

  window.addEventListener('keydown', e => {
    if (e.key === 'Escape' && state.focusStack.length > 0) exitToLevel(state.focusStack.length - 1);
  });

  const scene = get('scene');
  let panning = false, startX = 0, startY = 0, scrollL = 0, scrollT = 0;
  scene.addEventListener('mousedown', e => {
    if (e.target.closest('.unit') || e.target.closest('button') || e.target.classList.contains('edge-hit')) return;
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
    if (e.target.closest('.unit') || e.target.closest('button') || e.target.classList.contains('edge-hit')) return;
    if (Math.abs(e.clientX - startX) > 4 || Math.abs(e.clientY - startY) > 4) return;
    state.selectedEdge = null;
    state.selectedNode = state.focusStack.length ? state.focusStack[state.focusStack.length - 1] : null;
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

  applyWorkspaceLayout();
  renderMetrics();
  renderAll();
})();
</script>
</body>
</html>
"""
