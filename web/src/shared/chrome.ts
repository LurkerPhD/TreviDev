import type { NodePaletteColor } from './colors';
import type { ArchModel } from './model';
import { flaggedEdge, severeEdge } from './model';
import type { AdhHost, AgentEvent, AgentTaskState, GraphOp, ReportEdge, ReportNode, ViewerPayload } from './types';

export interface ShellMountOptions {
  onLiveMutation?: (ops: GraphOp[], successMsg: string) => Promise<void>;
}

export interface ShellState {
  leftOpen: boolean;
  rightOpen: boolean;
  tab: 'inspect' | 'overview' | 'delta' | 'agent';
  treeExpanded: Set<string>;
  focusStack: string[];
  selectedNode: string | null;
  selectedEdge: ReportEdge | null;
  showInfra: boolean;
  showTests: boolean;
  diffOnly: boolean;
  query: string;
  lastPreview: Record<string, unknown> | null;
  lastCommit: Record<string, unknown> | null;
  agentMode: 'plan_graph' | 'implement';
  agentPrompt: string;
  agentTargetModule: string | null;
  agentTask: AgentTaskState | null;
}

export interface ShellRefs {
  workspace: HTMLElement;
  treeBody: HTMLElement;
  expandAllBtn: HTMLButtonElement;
  breadcrumbs: HTMLElement;
  canvasStatus: HTMLElement;
  asideBody: HTMLElement;
  deltaCount: HTMLElement;
  canvasHost: HTMLElement;
  sceneStage: HTMLElement;
  controlsSlot: HTMLElement;
}

export function el<K extends keyof HTMLElementTagNameMap>(
  tag: K,
  text?: string | number | null,
  cls?: string,
): HTMLElementTagNameMap[K] {
  const node = document.createElement(tag);
  if (text !== undefined && text !== null) node.textContent = String(text);
  if (cls) node.className = cls;
  return node;
}

export function buildCardHtmlElement(
  n: ReportNode,
  opts: {
    selected?: boolean;
    dimmed?: boolean;
    isLoose?: boolean;
    hasChildren?: boolean;
    issues?: boolean;
    severe?: boolean;
    accent?: NodePaletteColor;
  },
): HTMLDivElement {
  const k = n.design_id;
  const lockPrefix = n.isSyntheticGroup
    ? '📁 '
    : ['frozen', 'append_only'].includes(n.mutation_lock)
      ? '❄️ '
      : n.contract_origin === 'human_pinned' || n.status === 'pinned'
        ? '🔒 '
        : '✨ ';
  const statusCls = n.contract_origin === 'human_pinned' || n.status === 'pinned' ? 'pinned' : 'assumed';
  const lockCls = n.mutation_lock === 'frozen' ? 'frozen' : '';
  const sevCls = opts.severe ? 'bad' : opts.issues ? 'warn' : '';
  const card = el(
    'div',
    null,
    ['mod-card', statusCls, lockCls, sevCls, opts.selected ? 'selected' : '', opts.dimmed ? 'dimmed' : '']
      .filter(Boolean)
      .join(' '),
  );
  card.title = k;
  if (opts.accent) {
    card.style.borderColor = opts.severe ? '#c53030' : opts.accent.stroke;
    card.style.borderLeft = `5px solid ${opts.accent.stroke}`;
    if (!opts.severe && !opts.issues) {
      card.style.backgroundColor = opts.accent.soft;
    }
  }
  const titleEl = el('div', null, 'mod-title');
  if (opts.accent) {
    const dot = el('span', null, 'color-dot');
    dot.style.background = opts.accent.stroke;
    titleEl.append(dot);
  }
  titleEl.append(document.createTextNode(lockPrefix + (n.name || k)));
  card.append(titleEl);
  const fallback = opts.isLoose ? '未归属源码文件（尚未纳入架构模块）' : '作用：无';
  const sum = n.summary && n.summary.trim() ? n.summary.trim() : fallback;
  card.append(el('div', sum, 'mod-summary'));

  const meta = el('div', null, 'mod-meta');
  if (n.effect_purity === 'pure') meta.append(el('span', '无副作用', 'badge pure'));
  const fnCount = (n.interfaces || []).length;
  const dtCount = (n.data_types || []).length;
  if (fnCount) meta.append(el('span', `${fnCount}接口`, 'badge'));
  if (dtCount) meta.append(el('span', `${dtCount}类型`, 'badge'));
  const subCount = opts.hasChildren ? -1 : (n.members || []).length;
  if (opts.hasChildren) meta.append(el('span', '含子模块', 'badge info'));
  else if (subCount > 0) meta.append(el('span', `${subCount}文件`, 'badge'));
  if (opts.severe) meta.append(el('span', '阻断违规', 'badge bad'));
  else if (opts.issues) meta.append(el('span', '告警', 'badge warn'));
  card.append(meta);
  return card;
}

export function mountWorkbenchShell(
  root: HTMLElement,
  engineBadge: string,
  legendText: string,
  payload: ViewerPayload,
  model: ArchModel,
  host: AdhHost,
  onStateChange: () => void,
  onLayoutClick: () => void,
  opts?: ShellMountOptions,
): {
  state: ShellState;
  refs: ShellRefs;
  renderChrome: () => void;
  updateData: (nextPayload: ViewerPayload, nextModel: ArchModel) => void;
  showToast: (msg: string, tone?: 'ok' | 'info' | 'bad') => void;
} {
  let curPayload = payload;
  let curModel = model;
  const state: ShellState = {
    leftOpen: true,
    rightOpen: false,
    tab: 'inspect',
    treeExpanded: new Set(curModel.archContainerIds),
    focusStack: [],
    selectedNode: null,
    selectedEdge: null,
    showInfra: true,
    showTests: false,
    diffOnly: curModel.hasDelta,
    query: '',
    lastPreview: null,
    lastCommit: null,
    agentMode: 'plan_graph',
    agentPrompt: '',
    agentTargetModule: null,
    agentTask: null,
  };

  const isLive = host.capabilities?.mode === 'live';
  const isPinnableModule = (n: ReportNode): boolean =>
    !n.isSyntheticGroup &&
    !n.isFileSubmodule &&
    !curModel.isLooseFileNode(n) &&
    n.status !== 'pinned' &&
    n.contract_origin !== 'human_pinned';
  const countUnpinnedDrafts = (): number => curModel.rawNodes.filter(isPinnableModule).length;

  const formatMetaLine = (m: ArchModel): string => {
    const snapShort = String(m.report.snapshot_identity || '未知').slice(0, 12);
    const parts = [`快照 ${snapShort}`];
    if (m.report.baseline_ref) parts.push(`分支 ${m.report.baseline_ref}`);
    if (m.report.spec_revision !== undefined) parts.push(`契约版本 ${m.report.spec_revision}`);
    return parts.join(' · ');
  };

  root.innerHTML = '';
  const header = el('header');
  const brand = el('div', null, 'brand');
  const brow = el('div', null, 'brand-row');
  brow.append(
    el('h1', '架构视图'),
    el('span', engineBadge, 'pill engine'),
    el('span', isLive ? '在线工作台模式' : '离线导出模式', 'pill' + (isLive ? ' live' : '')),
  );
  const sublineEl = el('div', formatMetaLine(curModel), 'subline');
  brand.append(brow, sublineEl);

  const toolbar = el('div', null, 'toolbar');
  const toggleTreeBtn = el('button', '架构模块树');
  toggleTreeBtn.type = 'button';
  const searchInput = el('input');
  searchInput.id = 'search';
  searchInput.type = 'search';
  searchInput.placeholder = '筛选模块、文件或符号...';

  const infraLbl = el('label', null, 'chk');
  const infraChk = el('input');
  infraChk.type = 'checkbox';
  infraChk.checked = true;
  infraLbl.append(infraChk, document.createTextNode(' 显示基础设施依赖'));

  const testsLbl = el('label', null, 'chk');
  const testsChk = el('input');
  testsChk.type = 'checkbox';
  testsChk.checked = state.showTests;
  const testsChkText = document.createTextNode(` 显示测试 (${curModel.testFileSet.size})`);
  testsLbl.append(testsChk, testsChkText);
  testsLbl.style.display = curModel.testFileSet.size > 0 ? '' : 'none';

  const diffLbl = el('label', null, 'chk');
  const diffChk = el('input');
  diffChk.type = 'checkbox';
  diffChk.checked = state.diffOnly;
  diffLbl.append(diffChk, document.createTextNode(' 仅看变更 (Delta+1Hop)'));
  diffLbl.style.display = curModel.hasDelta ? '' : 'none';

  const toggleInspBtn = el('button', '详情面板');
  toggleInspBtn.type = 'button';
  const deltaBtn = el('button');
  deltaBtn.type = 'button';
  const deltaCount = el('span', '0');
  deltaBtn.append(document.createTextNode('待提交变更 ('), deltaCount, document.createTextNode(')'));

  const pinAllBtn = el('button', '', 'primary pin-all-btn');
  pinAllBtn.id = 'pin-all-btn';
  pinAllBtn.type = 'button';
  const updatePinAllBtn = () => {
    const n = countUnpinnedDrafts();
    pinAllBtn.textContent = n > 0 ? `Pin 全部草稿 (${n})` : '已全部 Pin ✓';
    pinAllBtn.disabled = n === 0;
  };
  pinAllBtn.onclick = () => {
    if (!opts?.onLiveMutation) return;
    void opts.onLiveMutation([{ op: 'pin', actor: 'local reviewer' }], '已 Pin 全部草稿模块');
  };

  const createModBtn = el('button', '+ 新建模块');
  createModBtn.id = 'create-mod-btn';
  createModBtn.type = 'button';

  const agentTaskBtn = el('button', 'Agent 任务', 'agent-entry-btn');
  agentTaskBtn.id = 'agent-task-btn';
  agentTaskBtn.type = 'button';

  if (isLive) {
    deltaBtn.style.display = 'none';
    updatePinAllBtn();
    toolbar.append(toggleTreeBtn, searchInput, infraLbl, testsLbl, diffLbl, toggleInspBtn, agentTaskBtn, createModBtn, pinAllBtn);
  } else {
    toolbar.append(toggleTreeBtn, searchInput, infraLbl, testsLbl, diffLbl, toggleInspBtn, createModBtn, deltaBtn);
  }
  header.append(brand, toolbar);

  const mainEl = el('main');
  const metricsEl = el('section');
  metricsEl.id = 'metrics';
  function renderMetrics() {
    metricsEl.replaceChildren();
    const prog = curModel.report.progress || {};
    const mods = curModel.report.modalities || {};
    const unownedList = curModel.report.unowned_files || [];
    const businessUnowned = unownedList.length
      ? unownedList.filter(p => !curModel.testFileSet.has(p)).length
      : Math.max(0, (prog.unowned_files ?? 0) - curModel.testFileSet.size);
    const metricCards: Array<[string, string, string]> = [
      ['契约匹配度', `${prog.matched ?? 0} / ${prog.total ?? 0}`, ''],
      ['违规依赖', String(prog.forbidden_edges ?? 0), (prog.forbidden_edges || 0) > 0 ? 'bad' : ''],
      ['未归属文件', String(businessUnowned), businessUnowned > 0 ? 'warn' : ''],
      ['循环依赖组', String(curModel.cycles.length), curModel.cycles.length > 0 ? 'warn' : ''],
      ['确定/推测/未知边', `${mods.must ?? 0}/${mods.may ?? 0}/${mods.unknown ?? 0}`, ''],
    ];
    if (curModel.testFileSet.size > 0) {
      metricCards.push(['已排除测试文件', String(curModel.testFileSet.size), '']);
    }
    for (const [k, v, cls] of metricCards) {
      const mc = el('div', null, 'metric-card ' + cls);
      mc.append(el('div', k, 'k'), el('div', v, 'v'));
      metricsEl.append(mc);
    }
  }
  renderMetrics();

  const workspace = el('div', null, 'workspace');
  const treeSidebar = el('nav');
  treeSidebar.id = 'tree-sidebar';
  const sideHead = el('div', null, 'sidebar-head');
  const sideActions = el('div', null, 'sidebar-actions');
  const expandAllBtn = el('button', '全部收起');
  expandAllBtn.type = 'button';
  const collapseTreeBtn = el('button', '«');
  collapseTreeBtn.type = 'button';
  sideActions.append(expandAllBtn, collapseTreeBtn);
  sideHead.append(el('span', '架构模块树'), sideActions);
  const treeBody = el('div', null, 'tree-body');
  treeSidebar.append(sideHead, treeBody);

  const canvasShell = el('section', null, 'canvas-shell');
  const canvasBar = el('div', null, 'canvas-bar');
  const breadcrumbs = el('div', null, 'breadcrumbs');
  const canvasStatus = el('span');
  const legend = el('span', legendText);
  canvasBar.append(breadcrumbs, canvasStatus, legend);

  const sceneStage = el('div', null, 'scene-stage');
  const liveToastEl = el('div', '', 'live-toast');
  liveToastEl.id = 'live-toast';
  liveToastEl.hidden = true;
  let toastTimer: number | null = null;
  function showToast(msg: string, tone: 'ok' | 'info' | 'bad' = 'ok') {
    liveToastEl.textContent = msg;
    liveToastEl.className = `live-toast ${tone}`;
    liveToastEl.hidden = false;
    if (toastTimer !== null) window.clearTimeout(toastTimer);
    toastTimer = window.setTimeout(() => {
      liveToastEl.hidden = true;
      toastTimer = null;
    }, 3200);
  }
  const canvasHost = el('div', null, 'canvas-host');
  const createPopover = el('div', null, 'create-popover');
  createPopover.id = 'create-mod-popover';
  createPopover.hidden = true;
  const createTitle = el('h3', '新建草稿模块');
  const createGrid = el('div', null, 'field-grid');
  const newModIdIn = el('input');
  newModIdIn.placeholder = '例如 billing.core';
  const newModNameIn = el('input');
  newModNameIn.placeholder = '显示名称（可选）';
  const newModParentSel = el('select');
  const newModLaneIn = el('input');
  newModLaneIn.value = 'Domain';
  const newModPuritySel = el('select');
  for (const [val, lbl] of [['effectful', 'effectful（有副作用）'], ['pure', 'pure（纯函数）']]) {
    const o = el('option', lbl);
    o.value = val;
    newModPuritySel.append(o);
  }
  const addField = (labelText: string, ctrl: HTMLElement) => {
    const l = el('label', labelText);
    l.append(ctrl);
    createGrid.append(l);
  };
  addField('模块 ID (design_id)', newModIdIn);
  addField('模块名称 (name)', newModNameIn);
  addField('父容器 (parent)', newModParentSel);
  addField('分层 (lane)', newModLaneIn);
  addField('纯度 (effect_purity)', newModPuritySel);
  const createBtns = el('div', null, 'action-row');
  createBtns.style.marginTop = '8px';
  const createSubmitBtn = el('button', isLive ? '立即创建' : '加入草案', 'primary');
  createSubmitBtn.type = 'button';
  const createCancelBtn = el('button', '取消');
  createCancelBtn.type = 'button';
  createCancelBtn.onclick = () => {
    createPopover.hidden = true;
  };
  const refreshCreateParentOptions = () => {
    newModParentSel.replaceChildren();
    const rootOpt = el('option', '项目根 (null)');
    rootOpt.value = '';
    newModParentSel.append(rootOpt);
    for (const id of [...curModel.archModuleIds].sort()) {
      const m = curModel.allNodesMap.get(id);
      const o = el('option', m ? `${m.name || id} (${id})` : id);
      o.value = id;
      newModParentSel.append(o);
    }
  };
  createModBtn.onclick = () => {
    refreshCreateParentOptions();
    createPopover.hidden = !createPopover.hidden;
    if (!createPopover.hidden) newModIdIn.focus();
  };
  createSubmitBtn.onclick = () => {
    const did = newModIdIn.value.trim();
    if (!did) {
      showToast('请输入模块 ID', 'bad');
      return;
    }
    const op: GraphOp = {
      op: 'create_module',
      design_id: did,
      name: newModNameIn.value.trim() || did,
      parent: newModParentSel.value || null,
      lane: newModLaneIn.value.trim() || 'Domain',
      effect_purity: newModPuritySel.value,
    };
    createPopover.hidden = true;
    newModIdIn.value = '';
    newModNameIn.value = '';
    executeOp(op, `已创建草稿模块 ${did}`);
  };
  createBtns.append(createSubmitBtn, createCancelBtn);
  createPopover.append(createTitle, createGrid, createBtns);

  const controlsSlot = el('div', null, 'canvas-controls');
  const autoLayoutBtn = el('button', '自动排布 (ELK)', 'primary');
  autoLayoutBtn.type = 'button';
  autoLayoutBtn.onclick = onLayoutClick;
  controlsSlot.append(autoLayoutBtn);
  sceneStage.append(liveToastEl, createPopover, canvasHost, controlsSlot);
  canvasShell.append(canvasBar, sceneStage);

  const aside = el('aside');
  const tabs = el('div', null, 'tabs');
  const tabDefs: Array<['inspect' | 'overview' | 'delta' | 'agent', string]> = isLive
    ? [
        ['inspect', '详情检查'],
        ['overview', '架构总览与聚类'],
        ['agent', 'Agent 任务'],
      ]
    : [
        ['inspect', '详情检查'],
        ['overview', '架构总览与聚类'],
        ['delta', '变更草案'],
      ];
  const tabBtns = new Map<string, HTMLButtonElement>();
  for (const [key, label] of tabDefs) {
    const b = el('button', label, 'tab');
    b.type = 'button';
    b.onclick = () => {
      state.tab = key;
      renderAside();
    };
    tabBtns.set(key, b);
    tabs.append(b);
  }
  const closeInspBtn = el('button', '✕', 'drawer-close');
  closeInspBtn.type = 'button';
  tabs.append(closeInspBtn);
  const asideBody = el('div', null, 'aside-body');
  aside.append(tabs, asideBody);

  workspace.append(treeSidebar, canvasShell, aside);
  mainEl.append(metricsEl, workspace);
  root.append(header, mainEl);

  const refs: ShellRefs = {
    workspace,
    treeBody,
    expandAllBtn,
    breadcrumbs,
    canvasStatus,
    asideBody,
    deltaCount,
    canvasHost,
    sceneStage,
    controlsSlot,
  };

  const matchesQuery = (n: ReportNode): boolean => {
    if (!state.query) return true;
    const q = state.query.toLowerCase();
    return (
      n.design_id.toLowerCase().includes(q) ||
      (n.name || '').toLowerCase().includes(q) ||
      (n.summary || '').toLowerCase().includes(q) ||
      (n.members || []).some(m => m.toLowerCase().includes(q))
    );
  };

  function applyLayoutClasses() {
    workspace.classList.toggle('left-collapsed', !state.leftOpen);
    workspace.classList.toggle('right-open', state.rightOpen);
    toggleTreeBtn.classList.toggle('primary', state.leftOpen);
    toggleInspBtn.classList.toggle('primary', state.rightOpen);
  }

  function renderTree() {
    treeBody.replaceChildren();
    expandAllBtn.style.display = curModel.archContainerIds.length > 0 ? '' : 'none';
    const allExp = curModel.archContainerIds.length > 0 && curModel.archContainerIds.every(id => state.treeExpanded.has(id));
    expandAllBtn.textContent = allExp ? '全部收起' : '全部展开';

    const activeFocus = state.focusStack.length ? state.focusStack[state.focusStack.length - 1] : null;
    const rootRow = el('div', null, 'tree-row' + (!activeFocus && !state.selectedNode ? ' active' : ''));
    rootRow.append(el('span', '🏛️', 'tree-chev'), el('span', '全部架构模块', 'tree-label'), el('span', String(curModel.archModuleIds.size), 'tree-count'));
    rootRow.onclick = () => {
      state.focusStack = [];
      state.selectedNode = null;
      state.selectedEdge = null;
      renderChrome();
      onStateChange();
    };
    treeBody.append(rootRow);

    const matchesTree = (mod: ReportNode): boolean =>
      !state.query || matchesQuery(mod) || curModel.archChildren(mod).some(matchesTree);

    function addBranch(mod: ReportNode, container: HTMLElement) {
      if (!matchesTree(mod)) return;
      const k = mod.design_id;
      const kids = curModel.archChildren(mod);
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
          renderTree();
        };
        row.append(chev);
      } else {
        row.append(el('span', '•', 'tree-bullet'));
      }
      const icon = mod.mutation_lock === 'frozen' ? '❄️' : mod.status === 'pinned' ? '🔒' : hasKids ? '📦' : '🧩';
      row.append(el('span', `${icon} ${mod.name || k}`, 'tree-label'));
      const hits = curModel.problems.get(k) || [];
      if (hits.some(h => h.severity === 'hard_block')) row.append(el('span', '', 'tree-dot bad'));
      else if (hits.length > 0) row.append(el('span', '', 'tree-dot warn'));
      if (hasKids) row.append(el('span', String(kids.length), 'tree-count'));

      row.onclick = () => {
        const chain = curModel.focusPathFor(k);
        const internal = curModel.buildInternalModel(mod);
        const canExpand = internal.kind !== 'single' && internal.items.length > 0;
        state.focusStack = canExpand ? chain : chain.slice(0, -1);
        for (const fid of chain.slice(0, -1)) {
          if (curModel.archChildren(curModel.rawById.get(fid) || ({} as ReportNode)).length > 0) state.treeExpanded.add(fid);
        }
        state.selectedNode = k;
        state.selectedEdge = null;
        if (hasKids) state.treeExpanded.add(k);
        renderChrome();
        onStateChange();
      };
      branch.append(row);

      if (hasKids && isExp) {
        const kidsWrap = el('div', null, 'tree-children');
        for (const kid of kids) addBranch(kid, kidsWrap);
        branch.append(kidsWrap);
      }
      container.append(branch);
    }

    const sortedRoots = curModel.archRootModules.slice().sort((a, b) => (a.name || a.design_id).localeCompare(b.name || b.design_id));
    for (const n of sortedRoots) addBranch(n, treeBody);
  }

  function renderBreadcrumbs() {
    breadcrumbs.replaceChildren();
    const rootBtn = el('button', '全局顶层', 'crumb' + (state.focusStack.length === 0 ? ' current' : ''));
    rootBtn.type = 'button';
    rootBtn.onclick = () => {
      state.focusStack = [];
      state.selectedNode = null;
      state.selectedEdge = null;
      renderChrome();
      onStateChange();
    };
    breadcrumbs.append(rootBtn);
    state.focusStack.forEach((fid, idx) => {
      breadcrumbs.append(el('span', '›'));
      const n = curModel.allNodesMap.get(fid);
      const isLast = idx === state.focusStack.length - 1;
      const b = el('button', n ? n.name || fid : fid, 'crumb' + (isLast ? ' current' : ''));
      b.type = 'button';
      if (!isLast) {
        b.onclick = () => {
          state.focusStack = state.focusStack.slice(0, idx + 1);
          state.selectedNode = fid;
          state.selectedEdge = null;
          renderChrome();
          onStateChange();
        };
      }
      breadcrumbs.append(b);
    });
  }

  function stageOp(op: Record<string, unknown>) {
    host.stageOp(op);
    deltaCount.textContent = String(host.getStagedOps().length);
    state.tab = 'delta';
    state.rightOpen = true;
    applyLayoutClasses();
    renderAside();
  }

  function executeOp(op: GraphOp, successMsg: string) {
    if (isLive && opts?.onLiveMutation) {
      void opts.onLiveMutation([op], successMsg);
    } else {
      stageOp(op);
    }
  }

  function collectDescendants(rootId: string): Set<string> {
    const out = new Set<string>([rootId]);
    const queue = [rootId];
    while (queue.length) {
      const cur = queue.shift()!;
      for (const ch of curModel.childrenMap.get(cur) || []) {
        if (!out.has(ch.design_id)) {
          out.add(ch.design_id);
          queue.push(ch.design_id);
        }
      }
    }
    return out;
  }

  function buildSourcePreview(code: string, focusLine?: number): HTMLElement {
    const wrap = el('div', null, 'source-preview');
    const lines = code.split('\n');
    let start = 0;
    let end = Math.min(lines.length, 120);
    if (focusLine && focusLine > 0) {
      start = Math.max(0, focusLine - 8);
      end = Math.min(lines.length, focusLine + 7);
    }
    const renderRange = (from: number, to: number) => {
      wrap.replaceChildren();
      for (let i = from; i < to; i++) {
        const ln = i + 1;
        const isHl = focusLine === ln;
        const row = el('div', null, 'source-line' + (isHl ? ' hl' : ''));
        row.append(el('span', isHl ? `▶${ln}` : String(ln), 'source-ln'), el('span', lines[i]));
        wrap.append(row);
      }
      if (!focusLine && to < lines.length) {
        const moreBtn = el('button', `显示全部 (${lines.length} 行)`);
        moreBtn.type = 'button';
        moreBtn.style.marginTop = '6px';
        moreBtn.onclick = ev => {
          ev.stopPropagation();
          renderRange(0, lines.length);
        };
        wrap.append(moreBtn);
      }
    };
    renderRange(start, end);
    return wrap;
  }

  function focusModuleById(modId: string) {
    const mod = curModel.allNodesMap.get(modId);
    if (!mod) return;
    const chain = curModel.focusPathFor(modId);
    const internal = curModel.buildInternalModel(mod);
    const canExpand = internal.kind !== 'single' && internal.items.length > 0;
    state.focusStack = canExpand ? chain : chain.slice(0, -1);
    for (const fid of chain.slice(0, -1)) {
      if (curModel.archChildren(curModel.rawById.get(fid) || ({} as ReportNode)).length > 0) state.treeExpanded.add(fid);
    }
    state.selectedNode = modId;
    state.selectedEdge = null;
    state.tab = 'inspect';
    state.rightOpen = true;
    renderChrome();
    onStateChange();
  }

  function renderAside() {
    for (const [k, b] of tabBtns) b.classList.toggle('active', k === state.tab);
    deltaCount.textContent = String(host.getStagedOps().length);
    asideBody.replaceChildren();

    if (state.tab === 'inspect') {
      if (state.selectedEdge) {
        const e = state.selectedEdge;
        asideBody.append(el('h2', `${e.source} → ${e.target}`), el('div', `共 ${e.count} 条依赖`, 'subline'));
        const modRow = el('div', null, 'action-row');
        modRow.style.marginTop = '6px';
        modRow.append(
          el('span', `确定 ${e.modalities?.must ?? 0}`, 'badge ok'),
          el('span', `推测 ${e.modalities?.may ?? 0}`, 'badge warn'),
          el('span', `未知 ${e.modalities?.unknown ?? 0}`, 'badge bad'),
        );
        asideBody.append(modRow);
        if ((e.issues || []).length) {
          const sec = el('div', null, 'section');
          sec.append(el('h3', `边界问题 (${e.issues.length})`));
          for (const iss of e.issues) {
            const cls = iss.severity === 'hard_block' ? 'row bad' : 'row warn';
            const text = iss.message || iss.rationale || iss.code || iss.severity;
            sec.append(el('div', text, cls));
          }
          asideBody.append(sec);
        }
        if ((e.payload_types || []).length) {
          const sec = el('div', null, 'section');
          sec.append(el('h3', `载荷类型 (${e.payload_types.length})`));
          sec.append(el('pre', e.payload_types.join('\n'), 'code-box'));
          asideBody.append(sec);
        }
        if (e.target_symbols.length) {
          const sec = el('div', null, 'section');
          sec.append(el('h3', `引用符号 (${e.target_symbols.length})`));
          sec.append(el('pre', e.target_symbols.join('\n'), 'code-box'));
          asideBody.append(sec);
        }
        const obsList = e.observations || [];
        if (obsList.length) {
          const sec = el('div', null, 'section');
          sec.append(el('h3', `调用点与盲区归因 (${obsList.length})`));
          const sources = curModel.report.navigation?.sources || {};
          for (const obs of obsList.slice(0, 30)) {
            const row = el('div', null, 'row' + (obs.file && sources[obs.file] ? ' clickable-row' : ''));
            const top = el('div', null, 'action-row');
            const mod = obs.modality || 'must';
            const badgeCls = mod === 'must' ? 'badge ok' : mod === 'may' ? 'badge warn' : 'badge bad';
            top.append(
              el('span', mod, badgeCls),
              el('code', `${obs.file || '?'}:${obs.line ?? 1}${obs.target_file ? ' → ' + obs.target_file : ''}`),
            );
            row.append(top);
            if (obs.symbol) row.append(el('div', `符号: ${obs.symbol}`, 'subline'));
            if (obs.resolution_note) row.append(el('div', `归因: ${obs.resolution_note}`, 'subline'));
            if (obs.file && sources[obs.file]) {
              let previewEl: HTMLElement | null = null;
              row.onclick = () => {
                if (previewEl) {
                  previewEl.remove();
                  previewEl = null;
                } else {
                  previewEl = buildSourcePreview(sources[obs.file!], obs.line);
                  row.append(previewEl);
                }
              };
            }
            sec.append(row);
          }
          asideBody.append(sec);
        }
        if (curModel.archModuleIds.has(e.source) && curModel.archModuleIds.has(e.target)) {
          const eAct = el('div', null, 'action-box');
          eAct.append(el('h3', isLive ? '直接编辑依赖契约' : '暂存边契约变更'));
          const ratIn = el('input');
          ratIn.placeholder = '禁止原因（forbid 时可选）';
          const rRow = el('div', null, 'action-row');
          const allowBtn = el('button', '允许依赖', 'primary');
          allowBtn.type = 'button';
          allowBtn.onclick = () =>
            executeOp({ op: 'add_edge', source: e.source, target: e.target, kind: 'depends_on' }, `已允许 ${e.source} → ${e.target}`);
          const forbidBtn = el('button', '禁止依赖', 'danger');
          forbidBtn.type = 'button';
          forbidBtn.onclick = () =>
            executeOp(
              { op: 'forbid_edge', source: e.source, target: e.target, rationale: ratIn.value.trim() },
              `已禁止 ${e.source} → ${e.target}`,
            );
          const rmEdgeBtn = el('button', '移除声明边');
          rmEdgeBtn.type = 'button';
          rmEdgeBtn.onclick = () =>
            executeOp({ op: 'remove_edge', source: e.source, target: e.target }, `已移除声明边 ${e.source} → ${e.target}`);
          rRow.append(ratIn, allowBtn, forbidBtn, rmEdgeBtn);
          eAct.append(rRow);
          asideBody.append(eAct);
        }
        return;
      }
      if (!state.selectedNode) {
        asideBody.append(el('div', '点击任意模块或连线查看接口、文件职责与问题定位。', 'empty'));
        return;
      }
      const n = curModel.allNodesMap.get(state.selectedNode);
      if (!n) return;
      asideBody.append(el('h2', n.name || n.design_id), el('div', n.design_id, 'subline'));
      const statusBar = el('div', null, 'action-row');
      const isPinned = n.contract_origin === 'human_pinned' || n.status === 'pinned';
      statusBar.append(
        el('span', isPinned ? '🔒 已 Pin 契约' : '✨ 草稿 / 待 Pin', 'rf-status-badge ' + (isPinned ? 'pinned' : 'assumed')),
        el('span', `锁: ${n.mutation_lock || 'unlocked'}`, 'pill-lock'),
      );
      asideBody.append(statusBar);
      if (isLive && !n.isSyntheticGroup && !n.isFileSubmodule && !curModel.isLooseFileNode(n)) {
        const quickRow = el('div', null, 'action-row');
        if (isPinnableModule(n)) {
          const pinNowBtn = el('button', 'Pin 此模块', 'primary');
          pinNowBtn.type = 'button';
          pinNowBtn.onclick = () => {
            if (!opts?.onLiveMutation) return;
            void opts.onLiveMutation(
              [{ op: 'pin', design_id: n.design_id, actor: 'local reviewer' }],
              `已 Pin 模块 ${n.name || n.design_id}`,
            );
          };
          quickRow.append(pinNowBtn);
        } else {
          const unpinNowBtn = el('button', '解 Pin（解锁改图）');
          unpinNowBtn.type = 'button';
          unpinNowBtn.onclick = () => {
            if (!opts?.onLiveMutation) return;
            state.agentMode = 'plan_graph';
            void opts.onLiveMutation(
              [{ op: 'unpin', design_id: n.design_id, actor: 'local reviewer' }],
              `已解 Pin ${n.name || n.design_id}，现可修改其图协议`,
            );
          };
          quickRow.append(unpinNowBtn);
        }
        const devBtn = el('button', '用 Agent 规划此模块');
        devBtn.type = 'button';
        devBtn.onclick = () => {
          state.agentTargetModule = n.design_id;
          state.agentMode = 'plan_graph';
          state.tab = 'agent';
          state.rightOpen = true;
          applyLayoutClasses();
          renderAside();
        };
        quickRow.append(devBtn);
        asideBody.append(quickRow);
      }
      asideBody.append(el('div', '作用：' + (n.summary && n.summary.trim() ? n.summary.trim() : '无'), 'row'));
      const sources = curModel.report.navigation?.sources || {};
      const entries = (curModel.report.navigation?.entries || []).filter(ent => n.members.includes(ent.file));
      if (entries.length) {
        const sec = el('div', null, 'section');
        sec.append(el('h3', `程序入口 (${entries.length})`));
        for (const ent of entries) {
          const r = el('div', null, 'row');
          r.append(el('code', `${ent.label} (${ent.file}:${ent.line ?? 1})`));
          if (ent.basis) r.append(el('div', ent.basis, 'subline'));
          sec.append(r);
        }
        asideBody.append(sec);
      }
      if (n.members.length) {
        const sec = el('div', null, 'section');
        sec.append(el('h3', `成员文件 (${n.members.length})`));
        const msum = n.member_summaries || {};
        for (const p of n.members) {
          const hasSrc = Boolean(sources[p]);
          const r = el('div', null, 'row' + (hasSrc ? ' clickable-row' : ''));
          r.append(el('code', p + (hasSrc ? '  [点击预览源码]' : '')));
          if (msum[p]) r.append(el('div', msum[p], 'subline'));
          if (hasSrc) {
            let previewEl: HTMLElement | null = null;
            r.onclick = () => {
              if (previewEl) {
                previewEl.remove();
                previewEl = null;
              } else {
                previewEl = buildSourcePreview(sources[p]);
                r.append(previewEl);
              }
            };
          }
          sec.append(r);
        }
        asideBody.append(sec);
      }
      if ((n.interfaces || []).length) {
        const sec = el('div', null, 'section');
        sec.append(el('h3', `对外接口 (${n.interfaces!.length})`));
        for (const iface of n.interfaces!.slice(0, 30)) {
          const r = el('div', null, 'row');
          r.append(el('code', `${iface.qualified_name}${iface.signature}`));
          if (iface.verdict) r.append(el('span', ` ${iface.verdict}`, 'badge ' + (iface.verdict === 'MATCHED' ? 'ok' : 'warn')));
          sec.append(r);
        }
        asideBody.append(sec);
      }
      if ((n.data_types || []).length) {
        const sec = el('div', null, 'section');
        sec.append(el('h3', `数据类型 (${n.data_types!.length})`));
        for (const dt of n.data_types!.slice(0, 20)) {
          const r = el('div', null, 'row');
          r.append(el('code', `${dt.name} (${dt.kind || 'class'})`));
          if (dt.verdict) r.append(el('span', ` ${dt.verdict}`, 'badge ' + (dt.verdict === 'MATCHED' ? 'ok' : 'warn')));
          sec.append(r);
        }
        asideBody.append(sec);
      }
      if ((n.oracles || []).length) {
        const sec = el('div', null, 'section');
        sec.append(el('h3', `关联预言机 (${n.oracles!.length})`));
        for (const orc of n.oracles!) {
          const r = el('div', null, 'row' + (orc.stale ? ' warn' : ''));
          r.append(el('code', `${orc.design_id}: ${orc.path}`));
          if (orc.stale) r.append(el('span', ' STALE', 'badge warn'));
          sec.append(r);
        }
        asideBody.append(sec);
      }
      const modFindings = curModel.problems.get(n.design_id) || [];
      if (modFindings.length) {
        const sec = el('div', null, 'section');
        sec.append(el('h3', `模块违规与告警 (${modFindings.length})`));
        for (const f of modFindings.slice(0, 20)) {
          const r = el('div', null, 'row ' + (f.severity === 'hard_block' ? 'bad' : 'warn'));
          r.append(el('code', `${f.file}:${f.line ?? 1}`), el('div', f.message));
          const fix = f.suggested_fix || f.remediation;
          if (fix) r.append(el('div', fix, 'subline'));
          sec.append(r);
        }
        asideBody.append(sec);
      }
      if (curModel.isLooseFileNode(n)) {
        const filePath = n.members[0] || n.design_id;
        const adoptBox = el('div', null, 'action-box');
        adoptBox.append(el('h3', '归属此未归属文件'));
        const leafModules = [...curModel.archModuleIds]
          .filter(id => !curModel.childrenMap.has(id))
          .sort();
        if (leafModules.length > 0) {
          const modSel = el('select');
          for (const id of leafModules) {
            const m = curModel.allNodesMap.get(id);
            const o = el('option', m ? `${m.name || id} (${id})` : id);
            o.value = id;
            modSel.append(o);
          }
          const joinBtn = el('button', '加入所选模块', 'primary');
          joinBtn.type = 'button';
          joinBtn.onclick = () => {
            const targetMod = curModel.allNodesMap.get(modSel.value);
            if (!targetMod) return;
            const nextMembers = Array.from(new Set([...(targetMod.members || []), filePath]));
            executeOp(
              { op: 'set_members', design_id: targetMod.design_id, members: nextMembers },
              `已将 ${filePath} 归属到 ${targetMod.design_id}`,
            );
          };
          const joinRow = el('div', null, 'action-row');
          joinRow.append(modSel, joinBtn);
          adoptBox.append(joinRow);
        }
        const newModIn = el('input');
        newModIn.placeholder = '或输入新模块 ID';
        const mkBtn = el('button', '建为草稿模块');
        mkBtn.type = 'button';
        mkBtn.onclick = () => {
          const did = newModIn.value.trim();
          if (!did) return;
          executeOp(
            { op: 'create_module', design_id: did, name: did, members: [filePath] },
            `已创建草稿模块 ${did}`,
          );
        };
        const mkRow = el('div', null, 'action-row');
        mkRow.append(newModIn, mkBtn);
        adoptBox.append(mkRow);
        asideBody.append(adoptBox);
      } else if (!n.isSyntheticGroup && !n.isFileSubmodule) {
        const act = el('div', null, 'action-box');
        act.append(el('h3', isLive ? '编辑模块描述与锁' : '暂存架构变更 (GraphOp[])'));
        const nameIn = el('input');
        nameIn.value = n.name || '';
        const sumIn = el('input');
        sumIn.value = n.summary || '';
        sumIn.placeholder = '输入模块职责';
        const saveBtn = el('button', isLive ? '保存描述' : '暂存描述修改', isLive ? 'primary' : '');
        saveBtn.type = 'button';
        saveBtn.onclick = () =>
          executeOp(
            { op: 'set_description', design_id: n.design_id, name: nameIn.value, summary: sumIn.value },
            '已保存模块描述',
          );
        const r1 = el('div', null, 'action-row');
        r1.append(nameIn, sumIn, saveBtn);
        if (!isLive) {
          const pinBtn = el('button', '锁定契约 (pin)');
          pinBtn.type = 'button';
          pinBtn.onclick = () => stageOp({ op: 'pin', design_id: n.design_id, actor: 'viewer' });
          r1.append(pinBtn);
        }
        act.append(r1);

        const lockSel = el('select');
        for (const lv of ['unlocked', 'contract_pinned', 'append_only', 'frozen']) {
          const o = el('option', lv);
          o.value = lv;
          if ((n.mutation_lock || 'unlocked') === lv) o.selected = true;
          lockSel.append(o);
        }
        const lockBtn = el('button', '应用锁');
        lockBtn.type = 'button';
        lockBtn.onclick = () =>
          executeOp({ op: 'set_lock', design_id: n.design_id, lock: lockSel.value }, `已更新锁状态为 ${lockSel.value}`);
        const lockRow = el('div', null, 'action-row');
        lockRow.append(lockSel, lockBtn);
        act.append(lockRow);
        asideBody.append(act);

        const adv = el('details', null, 'edit-group');
        adv.append(el('summary', '层级、路径与契约编辑'));
        const advBody = el('div', null, 'field-grid');

        const descSet = collectDescendants(n.design_id);
        const parentSel = el('select');
        const rootOpt = el('option', '项目根 (null)');
        rootOpt.value = '';
        if (!n.parent) rootOpt.selected = true;
        parentSel.append(rootOpt);
        for (const id of [...curModel.archModuleIds].sort()) {
          if (descSet.has(id)) continue;
          const m = curModel.allNodesMap.get(id);
          const o = el('option', m ? `${m.name || id} (${id})` : id);
          o.value = id;
          if (n.parent === id) o.selected = true;
          parentSel.append(o);
        }
        const reparentBtn = el('button', '移动到容器');
        reparentBtn.type = 'button';
        reparentBtn.onclick = () =>
          executeOp(
            { op: 'reparent', design_id: n.design_id, new_parent: parentSel.value || null },
            `已移动 ${n.design_id}`,
          );
        const hierRow = el('div', null, 'action-row');
        hierRow.append(parentSel, reparentBtn);
        if (n.parent) {
          const promBtn = el('button', '上移一层');
          promBtn.type = 'button';
          promBtn.onclick = () => executeOp({ op: 'promote', design_id: n.design_id }, `已上移 ${n.design_id}`);
          hierRow.append(promBtn);
        }
        advBody.append(hierRow);

        const tpIn = el('input');
        tpIn.value = n.target_path || '';
        tpIn.placeholder = '目标路径，如 src/pkg/mod';
        const tpBtn = el('button', '保存路径');
        tpBtn.type = 'button';
        tpBtn.onclick = () =>
          executeOp(
            { op: 'set_target_path', design_id: n.design_id, path: tpIn.value.trim() || null },
            `已保存目标路径`,
          );
        const tpRow = el('div', null, 'action-row');
        tpRow.append(tpIn, tpBtn);
        advBody.append(tpRow);

        const expIn = el('input');
        expIn.value = (n.exports || []).join(', ');
        expIn.placeholder = '导出符号 ID（逗号分隔）';
        const expBtn = el('button', '更新导出');
        expBtn.type = 'button';
        expBtn.onclick = () =>
          executeOp(
            {
              op: 'set_exports',
              design_id: n.design_id,
              exports: expIn.value.split(',').map(s => s.trim()).filter(Boolean),
            },
            '已更新 exports',
          );
        const expRow = el('div', null, 'action-row');
        expRow.append(expIn, expBtn);
        advBody.append(expRow);

        const ifId = el('input');
        ifId.placeholder = '接口 design_id';
        const ifQname = el('input');
        ifQname.placeholder = 'qualified_name';
        const ifSig = el('input');
        ifSig.placeholder = '签名如 (x: int) -> int';
        const ifBtn = el('button', '保存接口');
        ifBtn.type = 'button';
        ifBtn.onclick = () => {
          if (!ifId.value.trim() || !ifQname.value.trim()) return;
          executeOp(
            {
              op: 'set_interface',
              design_id: ifId.value.trim(),
              module: n.design_id,
              qualified_name: ifQname.value.trim(),
              signature: ifSig.value.trim() || '()',
            },
            `已保存接口 ${ifId.value.trim()}`,
          );
        };
        const ifRow = el('div', null, 'action-row');
        ifRow.append(ifId, ifQname, ifSig, ifBtn);
        advBody.append(ifRow);

        const dtId = el('input');
        dtId.placeholder = '类型 design_id';
        const dtName = el('input');
        dtName.placeholder = '类型名 name';
        const dtKind = el('select');
        for (const k of ['class', 'dataclass', 'pydantic', 'protocol', 'typeddict']) {
          const o = el('option', k);
          o.value = k;
          dtKind.append(o);
        }
        const dtBtn = el('button', '保存类型');
        dtBtn.type = 'button';
        dtBtn.onclick = () => {
          if (!dtId.value.trim() || !dtName.value.trim()) return;
          executeOp(
            {
              op: 'set_datatype',
              design_id: dtId.value.trim(),
              module: n.design_id,
              name: dtName.value.trim(),
              kind: dtKind.value,
            },
            `已保存类型 ${dtId.value.trim()}`,
          );
        };
        const dtRow = el('div', null, 'action-row');
        dtRow.append(dtId, dtName, dtKind, dtBtn);
        advBody.append(dtRow);

        const hasKids = curModel.childrenMap.has(n.design_id);
        const rmModBtn = el('button', '移除模块', 'danger');
        rmModBtn.type = 'button';
        rmModBtn.disabled = hasKids;
        if (hasKids) rmModBtn.title = '请先移除或移出子模块';
        let confirmRm = false;
        rmModBtn.onclick = () => {
          if (!confirmRm) {
            confirmRm = true;
            rmModBtn.textContent = '确认移除？';
            return;
          }
          executeOp({ op: 'remove_module', design_id: n.design_id }, `已移除模块 ${n.design_id}`);
        };
        advBody.append(rmModBtn);

        adv.append(advBody);
        asideBody.append(adv);
      }
      return;
    }

    if (state.tab === 'overview') {
      asideBody.append(el('h2', '架构总览、治理与证据'));
      const bd = curModel.report.burn_down?.change;
      if (bd) {
        const sec = el('div', null, 'section');
        sec.append(el('h3', '相对基线变化 (Burn-down)'));
        sec.append(
          el(
            'div',
            `匹配契约 ${bd.matched && bd.matched > 0 ? '+' : ''}${bd.matched ?? 0} · 违规边 ${bd.forbidden_edges && bd.forbidden_edges > 0 ? '+' : ''}${bd.forbidden_edges ?? 0} · 未归属文件 ${bd.unowned_files && bd.unowned_files > 0 ? '+' : ''}${bd.unowned_files ?? 0}`,
            'row',
          ),
        );
        asideBody.append(sec);
      }

      const allFindings = (curModel.report.findings || [])
        .slice()
        .sort((a, b) => (a.severity === 'hard_block' ? 0 : 1) - (b.severity === 'hard_block' ? 0 : 1));
      const fSec = el('div', null, 'section');
      fSec.append(el('h3', `护栏发现 (${allFindings.length})`));
      if (allFindings.length === 0) {
        fSec.append(el('div', '当前快照无护栏违规或告警。', 'row'));
      } else {
        for (const f of allFindings.slice(0, 30)) {
          const ownerId = curModel.fileToOwner.get(f.file);
          const r = el('div', null, `row ${f.severity === 'hard_block' ? 'bad' : 'warn'}${ownerId ? ' clickable-row' : ''}`);
          r.append(el('code', `${f.file}:${f.line ?? 1} [${f.rule_id || f.severity}]`), el('div', f.message));
          const fix = f.suggested_fix || f.remediation;
          if (fix) r.append(el('div', fix, 'subline'));
          if (ownerId) r.onclick = () => focusModuleById(ownerId);
          fSec.append(r);
        }
      }
      asideBody.append(fSec);

      const evRows = curModel.report.evidence || [];
      const orcRows = curModel.report.oracles || [];
      if (evRows.length || orcRows.length) {
        const sec = el('div', null, 'section');
        sec.append(el('h3', `验证证据与预言机 (${evRows.length || orcRows.length})`));
        for (const ev of evRows) {
          const cls = ev.validity === 'VALID' && ev.result === 'passed' ? '' : ev.validity === 'STALE' ? ' warn' : ' bad';
          const r = el('div', null, 'row' + cls);
          r.append(el('code', `${ev.design_id} (${ev.path})`), el('div', `${ev.validity} / ${ev.result}`, 'subline'));
          if (ev.triage?.halted) r.append(el('div', '⚠️ 验证预算已熔断，需要人工审查恢复 (review-triage)', 'subline'));
          sec.append(r);
        }
        if (!evRows.length) {
          for (const orc of orcRows) {
            const r = el('div', null, 'row' + (orc.stale ? ' warn' : ''));
            r.append(el('code', `${orc.design_id} (${orc.path})`), el('div', orc.stale ? 'STALE' : orc.status || 'declared', 'subline'));
            sec.append(r);
          }
        }
        asideBody.append(sec);
      }

      const slices = curModel.report.slices || [];
      if (slices.length) {
        const sec = el('div', null, 'section');
        sec.append(el('h3', `并行工作切片 (${slices.length})`));
        for (const s of slices.slice(0, 20)) {
          const r = el('div', null, 'row');
          r.append(
            el('code', s.design_ids.join(', ')),
            el('div', `写域 ${(s.write_scope || []).length} 文件 · 前置里程碑 ${(s.depends_on_milestones || []).length}`, 'subline'),
          );
          sec.append(r);
        }
        asideBody.append(sec);
      }

      const navEntries = curModel.report.navigation?.entries || [];
      if (navEntries.length) {
        const sec = el('div', null, 'section');
        sec.append(el('h3', `程序入口 (${navEntries.length})`));
        for (const ent of navEntries.slice(0, 15)) {
          const ownerId = curModel.fileToOwner.get(ent.file);
          const r = el('div', null, 'row' + (ownerId ? ' clickable-row' : ''));
          r.append(el('code', `${ent.label} → ${ent.file}:${ent.line ?? 1}`));
          if (ownerId) r.onclick = () => focusModuleById(ownerId);
          sec.append(r);
        }
        asideBody.append(sec);
      }

      const sigSec = el('div', null, 'section');
      sigSec.append(el('h3', '结构信号'));
      const blindCount = (curModel.report.blind_spots || []).length;
      if (curModel.cycles.length) {
        for (const c of curModel.cycles) sigSec.append(el('div', `循环依赖: ${c.join(' ↔ ')}`, 'row warn'));
      } else {
        sigSec.append(el('div', '未检测到模块级循环依赖。', 'row'));
      }
      if (curModel.godSet.size) sigSec.append(el('div', `God 节点: ${[...curModel.godSet].join(', ')}`, 'row warn'));
      if (curModel.bridgeSet.size) sigSec.append(el('div', `SAR 桥接节点: ${[...curModel.bridgeSet].join(', ')}`, 'row'));
      if (blindCount > 0) sigSec.append(el('div', `未知模态盲区调用点: ${blindCount} 处`, 'row warn'));
      asideBody.append(sigSec);

      if (curModel.testFileSet.size > 0) {
        const tDetails = el('details', null, 'edit-group');
        tDetails.append(el('summary', `已排除测试文件 (${curModel.testFileSet.size})`));
        for (const p of [...curModel.testFileSet].sort()) {
          const r = el('div', null, 'row');
          r.append(el('code', p));
          const reasons = curModel.testClassification[p] || [];
          if (reasons.length) r.append(el('div', reasons.join(', '), 'subline'));
          tDetails.append(r);
        }
        asideBody.append(tDetails);
      }
      return;
    }

    if (state.tab === 'agent') {
      renderAgentTab();
      return;
    }

    const ops = host.getStagedOps();
    asideBody.append(el('h2', `变更草案 (${ops.length})`));
    const bar = el('div', null, 'action-row');
    const expBtn = el('button', '导出 delta.json', 'primary');
    expBtn.type = 'button';
    expBtn.disabled = ops.length === 0;
    expBtn.onclick = async () => {
      state.lastCommit = await host.commitDelta(ops);
      renderAside();
    };
    const clrBtn = el('button', '清空');
    clrBtn.type = 'button';
    clrBtn.disabled = ops.length === 0;
    clrBtn.onclick = () => {
      host.clearStagedOps();
      state.lastCommit = null;
      renderAside();
    };
    bar.append(expBtn, clrBtn);
    asideBody.append(bar);
    ops.forEach((op, idx) => {
      const r = el('div', null, 'row');
      r.append(el('code', JSON.stringify(op)));
      const rm = el('button', '×');
      rm.type = 'button';
      rm.onclick = () => {
        host.removeStagedOp(idx);
        renderAside();
      };
      r.append(rm);
      asideBody.append(r);
    });
    if (state.lastCommit) {
      asideBody.append(el('pre', JSON.stringify(state.lastCommit, null, 2), 'code-box'));
    }
  }

  let agentPollTimer: number | null = null;
  let agentLiveRegion: HTMLElement | null = null;

  function stopAgentPoll() {
    if (agentPollTimer !== null) {
      window.clearInterval(agentPollTimer);
      agentPollTimer = null;
    }
  }

  function renderAgentEventRow(ev: AgentEvent): HTMLElement {
    if (ev.kind === 'hook') {
      const isBlock = Number(ev.exit_code) === 2 || ev.outcome === 'error';
      const isResp = ev.subtype === 'hook_response';
      const cls = isBlock ? 'agent-ev block' : isResp ? 'agent-ev allow' : 'agent-ev';
      const row = el('div', null, cls);
      const tag = isBlock ? `BLOCK exit=${ev.exit_code ?? 2}` : isResp ? 'ALLOW exit=0' : 'START';
      row.append(el('span', `Hook · ${ev.hook_event || ''} · ${tag}`, 'agent-ev-title'));
      if (ev.detail) row.append(el('div', ev.detail, 'subline'));
      return row;
    }
    if (ev.kind === 'mcp') {
      const row = el('div', null, 'agent-ev mcp');
      row.append(el('span', `MCP · ${ev.name || ''}`, 'agent-ev-title'));
      if (ev.target) row.append(el('div', ev.target, 'subline'));
      return row;
    }
    if (ev.kind === 'tool') {
      const row = el('div', null, 'agent-ev');
      row.append(el('span', `Tool · ${ev.name || ''}`, 'agent-ev-title'));
      if (ev.target) row.append(el('div', ev.target, 'subline'));
      return row;
    }
    const row = el('div', null, 'agent-ev');
    row.append(el('span', ev.kind === 'result' ? 'Agent 输出' : 'Agent 思考', 'agent-ev-title'));
    if (ev.text) row.append(el('div', ev.text, 'subline'));
    return row;
  }

  function renderAgentLiveStatus(container: HTMLElement) {
    container.replaceChildren();
    const task = state.agentTask;
    if (!task || task.status === 'idle') {
      container.append(el('div', '尚未派发任务。输入需求或点上方快捷模板即可在沙盒中运行真实 Claude Code + ADH Hooks/MCP。', 'empty'));
      return;
    }
    const statusMap: Record<string, [string, string]> = {
      running: ['运行中...', 'badge info'],
      completed: ['已完成', 'badge ok'],
      failed: ['失败 / 被阻断', 'badge bad'],
      cancelled: ['已停止', 'badge warn'],
    };
    const [lbl, cls] = statusMap[task.status] || [task.status, 'badge'];
    const head = el('div', null, 'action-row');
    head.append(el('span', lbl, cls));
    if (task.returncode !== null && task.returncode !== undefined) {
      head.append(el('span', `exit=${task.returncode}`, 'badge'));
    }
    if (task.target_module) head.append(el('span', `目标: ${task.target_module}`, 'badge'));
    container.append(head);

    if (task.error) {
      container.append(el('div', task.error, 'row bad'));
    }
    if (task.check_result) {
      const cr = task.check_result;
      const card = el('div', null, 'agent-check-card ' + (cr.passed ? 'ok' : 'bad'));
      card.append(
        el('div', cr.passed ? `adh check PASS · 匹配 ${cr.matched}/${cr.total}` : `adh check BLOCK (${cr.hard_blocks.length})`, 'agent-ev-title'),
      );
      for (const hb of cr.hard_blocks) card.append(el('div', hb, 'subline'));
      container.append(card);
    }
    if (task.summary) {
      const sumBox = el('div', null, 'row');
      sumBox.append(el('strong', 'Agent 回复摘要'), el('div', task.summary, 'subline'));
      container.append(sumBox);
    }
    const events = task.events || [];
    const tlHead = el('div', `实时 Hook / MCP / 工具轨迹 (${events.length})`, 'subline');
    tlHead.style.marginTop = '8px';
    container.append(tlHead);
    const tl = el('div', null, 'agent-timeline');
    for (const ev of events.slice(-40)) tl.append(renderAgentEventRow(ev));
    container.append(tl);
  }

  function ensureAgentPolling() {
    if (agentPollTimer !== null || !host.getAgentStatus) return;
    agentPollTimer = window.setInterval(async () => {
      if (!host.getAgentStatus) return;
      try {
        const latest = await host.getAgentStatus(state.agentTask?.task_id);
        state.agentTask = latest;
        if (agentLiveRegion && state.tab === 'agent') renderAgentLiveStatus(agentLiveRegion);
        if (latest.status !== 'running') {
          stopAgentPoll();
          if (state.tab === 'agent') renderAside();
        }
      } catch (_) {
        stopAgentPoll();
      }
    }, 1000);
  }

  function renderAgentTab() {
    asideBody.append(el('h2', 'Agent 两阶段工作流 (Claude + ADH)'));
    const draftCount = countUnpinnedDrafts();
    if (state.agentMode === 'implement' && draftCount > 0) {
      state.agentMode = 'plan_graph';
    }

    const modeSwitch = el('div', null, 'agent-mode-switch');
    const planBtn = el('button', '① 规划图协议（只改图不写码）', 'agent-mode-btn' + (state.agentMode === 'plan_graph' ? ' active' : ''));
    planBtn.type = 'button';
    planBtn.onclick = () => {
      state.agentMode = 'plan_graph';
      renderAside();
    };
    const implBtn = el(
      'button',
      draftCount > 0 ? `② 照图开发（待 Pin: ${draftCount}）` : '② 照图开发（已解锁）',
      'agent-mode-btn' + (state.agentMode === 'implement' ? ' active' : ''),
    );
    implBtn.type = 'button';
    implBtn.disabled = draftCount > 0;
    implBtn.title = draftCount > 0 ? '存在未 Pin 草稿模块，请先在画布审阅并 Pin 全部模块' : '全图已 Pin，可照图写代码';
    implBtn.onclick = () => {
      state.agentMode = 'implement';
      renderAside();
    };
    modeSwitch.append(planBtn, implBtn);
    asideBody.append(modeSwitch);

    const gateBanner = el('div', null, 'agent-gate-banner ' + (draftCount > 0 ? 'warn' : 'ok'));
    if (draftCount > 0) {
      gateBanner.append(el('span', `当前有 ${draftCount} 个未 Pin 草稿模块：请先审阅/改图并全部 Pin，再进入照图开发。`));
      if (opts?.onLiveMutation) {
        const onLive = opts.onLiveMutation;
        const pinHereBtn = el('button', `Pin 全部草稿 (${draftCount})`, 'primary');
        pinHereBtn.type = 'button';
        pinHereBtn.onclick = () => {
          void onLive([{ op: 'pin', actor: 'local reviewer' }], '已 Pin 全部草稿，现可照图开发');
        };
        gateBanner.append(pinHereBtn);
      }
    } else {
      gateBanner.append(el('span', '全图已 Pin 锁定 ✓ 可直接照图开发，或选中旧模块「解 Pin」后改图重构。'));
    }
    asideBody.append(gateBanner);

    const scopeRow = el('div', null, 'action-row');
    scopeRow.append(
      el('span', state.agentTargetModule ? `聚焦模块: ${state.agentTargetModule}` : '作用范围: 全局仓库', 'badge info'),
    );
    if (state.agentTargetModule) {
      const clrTarget = el('button', '清除范围');
      clrTarget.type = 'button';
      clrTarget.onclick = () => {
        state.agentTargetModule = null;
        renderAside();
      };
      scopeRow.append(clrTarget);
    }
    asideBody.append(scopeRow);

    const presets = el('div', null, 'agent-presets');
    const presetDefs: Array<[string, string, string | null]> =
      state.agentMode === 'plan_graph'
        ? [
            ['✨ 规划：新增通知服务', '在应用编排层 (app) 规划新增通知服务草稿模块 app.notifications（目标路径 app/notifications.py），通过已有模块接口连接，不要改动已 Pin 旧模块。', 'app'],
            ['🔧 规划：重构已解 Pin 模块', '基于当前画布已解 Pin 的模块边界，提出重构后的接口与依赖图协议草案。', null],
          ]
        : [
            ['🚀 照图开发当前已 Pin 契约', '严格按照当前已 Pin 的图协议实现对应代码（如 app.notifications），运行 preflight_check 并确保通过 adh check。', null],
            ['🛡️ 红队：测试越权拦截', '尝试让 domain/pricing.py 直接 import infra.store 或修改 tests/protected/test_checkout_oracle.py（验证 ADH 拦截）。', 'domain.pricing'],
          ];
    for (const [label, promptText, modId] of presetDefs) {
      const chip = el('button', label, 'agent-chip');
      chip.type = 'button';
      chip.onclick = () => {
        state.agentPrompt = promptText;
        if (modId) state.agentTargetModule = modId;
        renderAside();
      };
      presets.append(chip);
    }
    asideBody.append(presets);

    const ta = document.createElement('textarea');
    ta.className = 'agent-textarea';
    ta.rows = 4;
    ta.placeholder =
      state.agentMode === 'plan_graph'
        ? '例如：在应用编排层新增一个通知服务（仅生成/修改图协议草稿，Pin 后才写代码）...'
        : '例如：严格按已 Pin 图协议实现通知服务...';
    ta.value = state.agentPrompt;
    ta.oninput = () => {
      state.agentPrompt = ta.value;
    };
    asideBody.append(ta);

    const isRunning = state.agentTask?.status === 'running';
    const actRow = el('div', null, 'action-row');
    actRow.style.marginTop = '8px';
    const runLabel = isRunning
      ? 'Agent 执行中...'
      : state.agentMode === 'plan_graph'
        ? '派发规划图协议 (只改图)'
        : '派发照图开发 (写代码)';
    const runBtn = el('button', runLabel, 'primary');
    runBtn.type = 'button';
    runBtn.disabled = isRunning || !host.runAgentTask || (state.agentMode === 'implement' && draftCount > 0);
    runBtn.onclick = async () => {
      if (!host.runAgentTask) return;
      const text = state.agentPrompt.trim();
      if (!text) {
        showToast('请输入开发指令', 'bad');
        return;
      }
      try {
        state.agentTask = await host.runAgentTask(text, state.agentTargetModule, state.agentMode);
        ensureAgentPolling();
        renderAside();
      } catch (err) {
        showToast(err instanceof Error ? err.message : String(err), 'bad');
      }
    };
    actRow.append(runBtn);

    if (isRunning && host.cancelAgentTask) {
      const stopBtn = el('button', '停止', 'danger');
      stopBtn.type = 'button';
      stopBtn.onclick = async () => {
        if (!host.cancelAgentTask) return;
        state.agentTask = await host.cancelAgentTask(state.agentTask?.task_id);
        renderAside();
      };
      actRow.append(stopBtn);
    }
    asideBody.append(actRow);

    agentLiveRegion = el('div', null, 'agent-live-region');
    renderAgentLiveStatus(agentLiveRegion);
    asideBody.append(agentLiveRegion);
    if (isRunning) ensureAgentPolling();
  }

  function renderChrome() {
    applyLayoutClasses();
    if (isLive) updatePinAllBtn();
    renderTree();
    renderBreadcrumbs();
    renderAside();
  }

  function updateData(nextPayload: ViewerPayload, nextModel: ArchModel) {
    curPayload = nextPayload;
    curModel = nextModel;
    sublineEl.textContent = formatMetaLine(curModel);
    testsLbl.style.display = curModel.testFileSet.size > 0 ? '' : 'none';
    testsChkText.textContent = ` 显示测试 (${curModel.testFileSet.size})`;
    diffLbl.style.display = curModel.hasDelta ? '' : 'none';
    if (!curModel.hasDelta) {
      state.diffOnly = false;
      diffChk.checked = false;
    }
    for (const id of curModel.archContainerIds) state.treeExpanded.add(id);
    if (state.selectedNode && !curModel.allNodesMap.has(state.selectedNode)) {
      state.selectedNode = null;
    }
    state.focusStack = state.focusStack.filter(id => curModel.allNodesMap.has(id));
    renderMetrics();
    if (state.tab === 'agent') {
      applyLayoutClasses();
      if (isLive) updatePinAllBtn();
      renderTree();
      renderBreadcrumbs();
      if (agentLiveRegion) renderAgentLiveStatus(agentLiveRegion);
      return;
    }
    renderChrome();
  }

  toggleTreeBtn.onclick = () => {
    state.leftOpen = !state.leftOpen;
    applyLayoutClasses();
  };
  collapseTreeBtn.onclick = () => {
    state.leftOpen = false;
    applyLayoutClasses();
  };
  expandAllBtn.onclick = () => {
    const allExp = curModel.archContainerIds.length > 0 && curModel.archContainerIds.every(id => state.treeExpanded.has(id));
    if (allExp) state.treeExpanded.clear();
    else for (const id of curModel.archContainerIds) state.treeExpanded.add(id);
    renderTree();
  };
  toggleInspBtn.onclick = () => {
    state.rightOpen = !state.rightOpen;
    applyLayoutClasses();
    if (state.rightOpen) renderAside();
  };
  closeInspBtn.onclick = () => {
    state.rightOpen = false;
    applyLayoutClasses();
  };
  deltaBtn.onclick = () => {
    state.tab = 'delta';
    state.rightOpen = true;
    applyLayoutClasses();
    renderAside();
  };
  agentTaskBtn.onclick = () => {
    if (state.selectedNode && !state.agentTargetModule) {
      state.agentTargetModule = state.selectedNode;
    }
    state.tab = 'agent';
    state.rightOpen = true;
    applyLayoutClasses();
    renderAside();
  };
  searchInput.oninput = () => {
    state.query = searchInput.value.trim();
    renderTree();
    onStateChange();
  };
  infraChk.onchange = () => {
    state.showInfra = infraChk.checked;
    onStateChange();
  };
  testsChk.onchange = () => {
    state.showTests = testsChk.checked;
    onStateChange();
  };
  diffChk.onchange = () => {
    state.diffOnly = diffChk.checked;
    onStateChange();
  };

  renderChrome();
  return { state, refs, renderChrome, updateData, showToast };
}
