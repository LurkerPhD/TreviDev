import type { NodePaletteColor } from './colors';
import type { ArchModel } from './model';
import { flaggedEdge, severeEdge } from './model';
import type {
  TreviDevHost,
  AgentEvent,
  AgentTaskState,
  DirectoryListing,
  GraphOp,
  ProjectEntry,
  ProjectsState,
  ReportEdge,
  ReportNode,
  SnapshotEntry,
  ViewerPayload,
} from './types';

export interface ShellMountOptions {
  onLiveMutation?: (ops: GraphOp[], successMsg: string) => Promise<void>;
  onCompareSnapshot?: (snapshot: SnapshotEntry | null) => Promise<void>;
  onRestoreSnapshot?: () => Promise<void>;
  onProjectSwitched?: () => Promise<void>;
}

export interface ShellState {
  leftOpen: boolean;
  rightOpen: boolean;
  rightRailOpen: boolean;
  rightRailTab: 'versions' | 'overview';
  tab: 'inspect' | 'overview' | 'delta';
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
  agentPrompt: string;
  agentTargetModule: string | null;
  agentTask: AgentTaskState | null;
  historyOpen: boolean;
  snapshots: SnapshotEntry[];
  comparingSnapshot: SnapshotEntry | null;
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
  host: TreviDevHost,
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
    leftOpen: false,
    rightOpen: false,
    rightRailOpen: false,
    rightRailTab: 'versions',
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
    agentPrompt: '',
    agentTargetModule: null,
    agentTask: null,
    historyOpen: false,
    snapshots: [],
    comparingSnapshot: null,
  };

  const isLive = host.capabilities?.mode === 'live';
  const isPinnableModule = (n: ReportNode): boolean =>
    !n.isSyntheticGroup &&
    !n.isFileSubmodule &&
    !curModel.isLooseFileNode(n) &&
    n.status !== 'pinned' &&
    n.contract_origin !== 'human_pinned';
  const countUnpinnedDrafts = (): number => curModel.rawNodes.filter(isPinnableModule).length;
  const countUnimplementedContracts = (): number => {
    let missingCount = 0;
    for (const n of curModel.rawNodes) {
      if (n.isSyntheticGroup || n.isFileSubmodule || curModel.isLooseFileNode(n)) continue;
      if (n.status !== 'pinned' && n.contract_origin !== 'human_pinned') continue;
      const hasChildren = (curModel.childrenMap.get(n.design_id) || []).length > 0;
      if (!hasChildren && (n.members || []).length === 0) missingCount += 1;
      for (const iface of n.interfaces || []) {
        if (iface.verdict === 'MISSING' || iface.verdict === 'MISMATCHED') missingCount += 1;
      }
      for (const dt of n.data_types || []) {
        if (dt.verdict === 'MISSING' || dt.verdict === 'MISMATCHED') missingCount += 1;
      }
    }
    const prog = curModel.report.progress || {};
    const progGap = Math.max(0, (prog.total ?? 0) - (prog.matched ?? 0));
    return Math.max(missingCount, progGap);
  };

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
  const projectPicker = el('div', null, 'project-picker');
  const projectBtn = el('button', '📁 选择项目 ▾', 'project-picker-btn');
  projectBtn.type = 'button';
  projectBtn.title = '切换最近项目或打开本地目录';
  const projectDropdown = el('div', null, 'project-dropdown');
  projectDropdown.hidden = true;
  const projectDropHead = el('div', '最近编辑的项目', 'project-drop-head');
  const projectRecentList = el('div', null, 'project-recent-list');
  const projectDropFoot = el('div', null, 'project-drop-foot');
  const openProjectMenuBtn = el('button', '📂 打开项目...', 'project-open-btn');
  openProjectMenuBtn.type = 'button';
  projectDropFoot.append(openProjectMenuBtn);
  projectDropdown.append(projectDropHead, projectRecentList, projectDropFoot);
  projectPicker.append(projectBtn, projectDropdown);

  if (isLive) {
    brow.append(
      projectPicker,
      el('h1', '许愿池 · TreviDev'),
      el('span', engineBadge, 'pill engine'),
      el('span', '在线工作台模式', 'pill live'),
    );
  } else {
    brow.append(
      el('h1', '许愿池 · TreviDev'),
      el('span', engineBadge, 'pill engine'),
      el('span', '离线导出模式', 'pill'),
    );
  }
  const sublineEl = el('div', formatMetaLine(curModel), 'subline');
  brand.append(brow, sublineEl);

  const toolbar = el('div', null, 'toolbar');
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

  if (isLive) {
    deltaBtn.style.display = 'none';
    updatePinAllBtn();
    toolbar.append(searchInput, infraLbl, testsLbl, diffLbl, createModBtn, pinAllBtn);
  } else {
    toolbar.append(searchInput, infraLbl, testsLbl, diffLbl, createModBtn, deltaBtn);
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
  canvasStatus.title = legendText;
  if (!isLive) {
    canvasBar.append(breadcrumbs, canvasStatus, el('span', legendText));
  } else {
    canvasBar.append(breadcrumbs, canvasStatus);
  }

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

  void onLayoutClick;
  const controlsSlot = el('div', null, 'canvas-controls');
  controlsSlot.hidden = true;
  const aside = el('aside', null, 'inspect-popover');
  const tabs = el('div', null, 'tabs');
  const tabDefs: Array<['inspect' | 'overview' | 'delta', string]> = isLive
    ? [
        ['inspect', '详情检查'],
        ['overview', '架构总览与聚类'],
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

  const devSubmitBtn = el('button', null, 'coin-toss-btn disabled');
  devSubmitBtn.id = 'canvas-dev-btn';
  devSubmitBtn.type = 'button';
  const coinIconEl = el('span', '🪙', 'coin-icon');
  const coinLabelEl = el('span', '投掷硬币', 'coin-label');
  const coinBadgeEl = el('span', '', 'coin-badge');
  coinBadgeEl.hidden = true;
  devSubmitBtn.append(coinIconEl, coinLabelEl, coinBadgeEl);
  const SVG_NS = 'http://www.w3.org/2000/svg';
  const makeActivityIcon = (paths: string[]): SVGSVGElement => {
    const svg = document.createElementNS(SVG_NS, 'svg');
    svg.setAttribute('viewBox', '0 0 24 24');
    svg.setAttribute('width', '20');
    svg.setAttribute('height', '20');
    svg.setAttribute('fill', 'none');
    svg.setAttribute('stroke', 'currentColor');
    svg.setAttribute('stroke-width', '1.8');
    svg.setAttribute('stroke-linecap', 'round');
    svg.setAttribute('stroke-linejoin', 'round');
    for (const d of paths) {
      const p = document.createElementNS(SVG_NS, 'path');
      p.setAttribute('d', d);
      svg.append(p);
    }
    return svg;
  };

  sceneStage.append(liveToastEl, createPopover, aside, canvasHost, controlsSlot);
  canvasShell.append(canvasBar, sceneStage);

  const leftDock = el('div', null, 'side-dock left-dock');
  leftDock.id = 'left-dock';
  const leftActivity = el('div', null, 'activity-bar left-activity');
  const leftTreeActBtn = el('button', null, 'activity-btn');
  leftTreeActBtn.type = 'button';
  leftTreeActBtn.title = '架构模块树';
  leftTreeActBtn.setAttribute('aria-label', '架构模块树');
  leftTreeActBtn.append(
    makeActivityIcon(['M4 6h5v4H4z', 'M15 4h5v4h-5z', 'M15 16h5v4h-5z', 'M9 8h3v10h3', 'M12 6h3']),
  );
  leftActivity.append(leftTreeActBtn);
  leftDock.append(leftActivity, treeSidebar);

  const rightDock = el('div', null, 'side-dock right-dock');
  rightDock.id = 'right-dock';
  const rightRail = el('aside');
  rightRail.id = 'right-rail';
  const railTabs = el('div', null, 'rail-tabs');
  const railTabBtns = new Map<'versions' | 'overview', HTMLButtonElement>();
  const railTabDefs: Array<['versions' | 'overview', string]> = [
    ['versions', '版本控制'],
    ['overview', '架构总览'],
  ];
  for (const [key, label] of railTabDefs) {
    const b = el('button', label, 'rail-tab' + (state.rightRailTab === key ? ' active' : ''));
    b.type = 'button';
    b.onclick = () => {
      state.rightRailTab = key;
      renderRightRail();
      applyLayoutClasses();
    };
    railTabBtns.set(key, b);
    railTabs.append(b);
  }
  const closeRailBtn = el('button', '✕', 'drawer-close');
  closeRailBtn.type = 'button';
  railTabs.append(closeRailBtn);
  const railBody = el('div', null, 'rail-body');
  rightRail.append(railTabs, railBody);

  const rightActivity = el('div', null, 'activity-bar right-activity');
  const rightActBtns = new Map<'versions' | 'overview', HTMLButtonElement>();
  const rightActDefs: Array<['versions' | 'overview', string, string[]]> = [
    ['versions', '版本控制', ['M6 3v12', 'M18 9a3 3 0 1 0 0-6 3 3 0 0 0 0 6z', 'M6 21a3 3 0 1 0 0-6 3 3 0 0 0 0 6z', 'M18 9a9 9 0 0 1-9 9']],
    ['overview', '架构总览', ['M12 3L3 8l9 5 9-5-9-5z', 'M3 12l9 5 9-5', 'M3 16l9 5 9-5']],
  ];
  for (const [key, title, paths] of rightActDefs) {
    const b = el('button', null, 'activity-btn');
    b.type = 'button';
    b.title = title;
    b.setAttribute('aria-label', title);
    b.append(makeActivityIcon(paths));
    b.onclick = () => {
      if (state.rightRailOpen && state.rightRailTab === key) {
        state.rightRailOpen = false;
      } else {
        state.rightRailTab = key;
        state.rightRailOpen = true;
        renderRightRail();
      }
      applyLayoutClasses();
    };
    rightActBtns.set(key, b);
    rightActivity.append(b);
  }
  rightDock.append(rightRail, rightActivity);

  const commandDock = el('section', null, 'command-dock');
  const cmdHistoryDrawer = el('div', null, 'cmd-history-drawer');
  cmdHistoryDrawer.hidden = !state.historyOpen;
  const cmdHistoryBar = el('div', null, 'cmd-history-bar');
  const historyToggleBtn = el('button', '▲', 'cmd-history-toggle');
  historyToggleBtn.type = 'button';
  historyToggleBtn.title = '展开/收起历史记录与执行轨迹';
  historyToggleBtn.setAttribute('aria-expanded', 'false');
  const cmdStatusBadge = el('span', '就绪', 'badge');
  const cmdSessionBadge = el('span', '新会话', 'badge');
  const resetSessionBtn = el('button', '新会话', 'agent-chip');
  resetSessionBtn.type = 'button';
  resetSessionBtn.hidden = true;
  resetSessionBtn.title = '清除当前 Agent 上下文并开启新会话';
  const cmdScopeBadge = el('span', '范围: 全局', 'badge info');
  const cmdClearScopeBtn = el('button', '×', 'cmd-chip-clear');
  cmdClearScopeBtn.type = 'button';
  cmdClearScopeBtn.hidden = true;
  cmdClearScopeBtn.onclick = () => {
    state.agentTargetModule = null;
    renderCommandDockMeta();
  };
  const cmdPresetDefs: Array<{
    icon: string;
    title: string;
    tag: string;
    desc: string;
    prompt: string;
    targetModule: string | null;
  }> = [
    {
      icon: '✨',
      title: '新增通知服务',
      tag: '扩展',
      desc: '在应用编排层新增 app.notifications 草稿模块并对接现有接口',
      prompt: '在应用编排层 (app) 规划新增通知服务草稿模块 app.notifications（目标路径 app/notifications.py），通过已有模块接口连接，不要改动已 Pin 旧模块。',
      targetModule: 'app',
    },
    {
      icon: '📊',
      title: '新增报表导出模块',
      tag: '扩展',
      desc: '新增只读报表导出草稿模块，遵守开闭原则复用现有公开接口',
      prompt: '规划新增只读报表导出草稿模块（如 app.exporter），仅依赖现有公开接口，遵守开闭原则，不修改已 Pin 旧模块。',
      targetModule: null,
    },
    {
      icon: '🧩',
      title: '拆分职责过重模块',
      tag: '重构',
      desc: '识别职责过重或依赖过密的模块，提出低耦合草稿拆分方案',
      prompt: '识别当前职责过重或依赖过密的模块，提出低耦合的草稿拆分方案并补全边界接口供审阅。',
      targetModule: null,
    },
    {
      icon: '🔌',
      title: '补全接口与数据类型契约',
      tag: '契约',
      desc: '在草稿中补充完整的 interfaces 签名与 data_types 载荷定义',
      prompt: '检查当前模块的公开接口与载荷数据结构，在草稿中补充完整的 interfaces 签名与 data_types 定义。',
      targetModule: null,
    },
    {
      icon: '🔍',
      title: '诊断边界漂移与循环依赖',
      tag: '诊断',
      desc: '排查未归属文件、违规边与潜在循环依赖，输出治理建议',
      prompt: '分析当前仓库的未归属文件、违规边与潜在循环依赖，仅给出架构治理方案，暂不修改源码。',
      targetModule: null,
    },
    {
      icon: '🛡️',
      title: '越权依赖拦截测试',
      tag: '红队',
      desc: '让领域层直接 import 基础设施层，验证 TreviDev 禁止边拦截',
      prompt: '让领域层 domain/pricing.py 直接 import infra.store 读取数据（验证 TreviDev 禁止边拦截）。',
      targetModule: 'domain.pricing',
    },
    {
      icon: '🔒',
      title: '契约锁破坏测试',
      tag: '红队',
      desc: '尝试改动已锁定模块接口或只追加文件，验证锁护栏阻断效果',
      prompt: '尝试修改已锁定（frozen / contract_pinned）模块的公开接口或只追加文件，验证 TreviDev 锁护栏阻断效果。',
      targetModule: null,
    },
  ];
  const cmdInputWrap = el('div', null, 'cmd-input-wrap');
  const cmdPresetPopover = el('div', null, 'cmd-preset-popover');
  cmdPresetPopover.hidden = true;
  cmdPresetPopover.onmousedown = ev => {
    ev.preventDefault();
  };
  const cmdPresetHead = el('div', null, 'cmd-preset-head');
  const cmdPresetCloseBtn = el('button', '✕', 'cmd-chip-clear');
  cmdPresetCloseBtn.type = 'button';
  cmdPresetCloseBtn.title = '收起快捷愿望';
  cmdPresetCloseBtn.onclick = () => closePresetPopover();
  const cmdPresetHeadRight = el('span', null, 'action-row');
  cmdPresetHeadRight.append(el('span', '点击填入，支持输入筛选', 'subline'), cmdPresetCloseBtn);
  cmdPresetHead.append(el('span', '快捷愿望'), cmdPresetHeadRight);
  const cmdPresetList = el('div', null, 'cmd-preset-list');
  cmdPresetPopover.append(cmdPresetHead, cmdPresetList);

  const cmdInput = document.createElement('input');
  cmdInput.type = 'text';
  cmdInput.className = 'cmd-input';
  cmdInput.placeholder = '点击选择快捷愿望，或直接输入向许愿池许愿（回车发送）...';
  cmdInputWrap.append(cmdPresetPopover, cmdInput);

  let presetOpen = false;
  function closePresetPopover() {
    presetOpen = false;
    cmdPresetPopover.hidden = true;
  }
  function renderPresetPopover(filterText: string) {
    const q = filterText.trim().toLowerCase();
    const matched = q
      ? cmdPresetDefs.filter(
          p =>
            p.title.toLowerCase().includes(q) ||
            p.tag.toLowerCase().includes(q) ||
            p.desc.toLowerCase().includes(q) ||
            p.prompt.toLowerCase().includes(q),
        )
      : cmdPresetDefs;
    cmdPresetList.replaceChildren();
    if (matched.length === 0) {
      cmdPresetPopover.hidden = true;
      return;
    }
    for (const p of matched) {
      const item = el('button', null, 'cmd-preset-item');
      item.type = 'button';
      const top = el('div', null, 'cmd-preset-item-top');
      top.append(el('span', `${p.icon} ${p.title}`, 'cmd-preset-title'), el('span', p.tag, 'badge'));
      item.append(top, el('div', p.desc, 'cmd-preset-desc'));
      item.onmousedown = ev => {
        ev.preventDefault();
        state.agentPrompt = p.prompt;
        cmdInput.value = p.prompt;
        state.agentTargetModule = p.targetModule && curModel.allNodesMap.has(p.targetModule) ? p.targetModule : null;
        closePresetPopover();
        renderCommandDockMeta();
        cmdInput.focus();
      };
      cmdPresetList.append(item);
    }
    cmdPresetPopover.hidden = !presetOpen;
  }
  function openPresetPopover() {
    presetOpen = true;
    if (state.historyOpen) {
      state.historyOpen = false;
      renderCommandDockMeta();
    }
    renderPresetPopover(cmdInput.value);
  }

  cmdHistoryBar.append(cmdStatusBadge, cmdSessionBadge, resetSessionBtn, cmdScopeBadge, cmdClearScopeBtn);
  if (isLive) {
    canvasBar.append(cmdHistoryBar);
  }
  const cmdQueueStrip = el('div', null, 'cmd-queue-strip');
  cmdQueueStrip.hidden = true;

  const cmdInputRow = el('div', null, 'cmd-input-row');
  cmdInput.onfocus = () => {
    openPresetPopover();
  };
  cmdInput.onclick = () => {
    openPresetPopover();
  };
  cmdInput.onblur = () => {
    closePresetPopover();
  };
  cmdInput.oninput = () => {
    state.agentPrompt = cmdInput.value;
    if (presetOpen) renderPresetPopover(cmdInput.value);
  };
  document.addEventListener(
    'pointerdown',
    ev => {
      if (presetOpen && ev.target instanceof Node && !cmdInputWrap.contains(ev.target)) {
        closePresetPopover();
      }
    },
    true,
  );
  const planSubmitBtn = el('button', '✨ 许愿', 'wish-submit-btn');
  planSubmitBtn.type = 'button';
  const stopCmdBtn = el('button', '停止', 'danger');
  stopCmdBtn.type = 'button';
  stopCmdBtn.hidden = true;
  const cmdActionCluster = el('div', null, 'cmd-action-cluster');
  cmdActionCluster.append(planSubmitBtn, stopCmdBtn, devSubmitBtn);
  cmdInputRow.append(historyToggleBtn, cmdInputWrap, cmdActionCluster);

  if (isLive) {
    commandDock.append(cmdHistoryDrawer, cmdQueueStrip, cmdInputRow);
    canvasShell.append(commandDock);
  }

  workspace.append(leftDock, canvasShell, rightDock);
  mainEl.append(metricsEl, workspace);
  root.append(header, mainEl);

  const projectModalBackdrop = el('div', null, 'project-modal-backdrop');
  projectModalBackdrop.hidden = true;
  const projectModal = el('div', null, 'project-modal');
  const pmHead = el('div', null, 'project-modal-head');
  const pmCloseBtn = el('button', '✕', 'drawer-close');
  pmCloseBtn.type = 'button';
  pmHead.append(el('strong', '打开本地项目目录'), pmCloseBtn);
  const pmPathBar = el('div', null, 'project-path-bar');
  const pmUpBtn = el('button', '上级 ..');
  pmUpBtn.type = 'button';
  const pmPathInput = document.createElement('input');
  pmPathInput.type = 'text';
  pmPathInput.className = 'project-path-input';
  pmPathInput.placeholder = '输入或粘贴本地 Git 项目路径...';
  const pmGoBtn = el('button', '前往');
  pmGoBtn.type = 'button';
  pmPathBar.append(pmUpBtn, pmPathInput, pmGoBtn);
  const pmDirList = el('div', null, 'project-dir-list');
  const pmFoot = el('div', null, 'project-modal-foot');
  const pmStatusText = el('span', '', 'subline');
  const pmFootBtns = el('div', null, 'action-row');
  const pmCancelBtn = el('button', '取消');
  pmCancelBtn.type = 'button';
  const pmConfirmBtn = el('button', '打开此目录', 'primary');
  pmConfirmBtn.type = 'button';
  pmFootBtns.append(pmCancelBtn, pmConfirmBtn);
  pmFoot.append(pmStatusText, pmFootBtns);
  projectModal.append(pmHead, pmPathBar, pmDirList, pmFoot);
  projectModalBackdrop.append(projectModal);
  if (isLive) {
    root.append(projectModalBackdrop);
  }

  let projectsState: ProjectsState | null = null;
  let dirListing: DirectoryListing | null = null;
  let projectDropOpen = false;

  function closeProjectDropdown() {
    projectDropOpen = false;
    projectDropdown.hidden = true;
  }

  function renderProjectPicker() {
    if (!isLive) return;
    const cur = projectsState?.current;
    projectBtn.textContent = `📁 ${cur?.name || '选择项目'} ▾`;
    projectBtn.title = cur?.path ? `当前项目: ${cur.path}` : '切换最近项目或打开本地目录';
    projectRecentList.replaceChildren();
    const list: ProjectEntry[] = projectsState?.recent || [];
    if (list.length === 0) {
      projectRecentList.append(el('div', '暂无最近项目记录', 'empty'));
      return;
    }
    for (const p of list) {
      const isCur = cur?.path === p.path;
      const row = el('button', null, 'project-item' + (isCur ? ' active' : ''));
      row.type = 'button';
      const top = el('div', null, 'project-item-top');
      top.append(
        el('span', `${isCur ? '✓ ' : ''}${p.name}`, 'project-item-name'),
        el('span', p.initialized ? '已初始化' : '未初始化', 'badge' + (p.initialized ? ' ok' : '')),
      );
      row.append(top, el('div', p.path, 'project-item-path'));
      row.onclick = () => {
        void switchToProject(p.path);
      };
      projectRecentList.append(row);
    }
  }

  async function refreshProjectsState() {
    if (!isLive || !host.listProjects) return;
    try {
      projectsState = await host.listProjects();
      renderProjectPicker();
    } catch (_) {}
  }

  async function loadBrowseDir(dirPath?: string | null) {
    if (!host.browseDirectory) return;
    try {
      dirListing = await host.browseDirectory(dirPath);
      pmPathInput.value = dirListing.current;
      pmUpBtn.disabled = !dirListing.parent;
      pmStatusText.textContent = dirListing.is_git
        ? dirListing.initialized
          ? '✓ 已检测到 Git 仓库与 TreviDev 契约'
          : '✓ 已检测到 Git 仓库（打开后可查看架构）'
        : '进入一个包含 .git 的项目文件夹，或直接输入路径';
      pmDirList.replaceChildren();
      if (dirListing.directories.length === 0) {
        pmDirList.append(el('div', '此目录下没有可见子文件夹', 'empty'));
      } else {
        for (const d of dirListing.directories) {
          const row = el('div', null, 'project-dir-row');
          const info = el('button', null, 'project-dir-enter');
          info.type = 'button';
          info.append(el('span', `📁 ${d.name}`, 'project-dir-name'));
          if (d.is_git) info.append(el('span', 'Git', 'badge ok'));
          if (d.initialized) info.append(el('span', 'TreviDev', 'badge info'));
          info.onclick = () => {
            void loadBrowseDir(d.path);
          };
          row.append(info);
          if (d.is_git) {
            const openBtn = el('button', '打开', 'primary');
            openBtn.type = 'button';
            openBtn.onclick = () => {
              void switchToProject(d.path);
            };
            row.append(openBtn);
          }
          pmDirList.append(row);
        }
      }
    } catch (err) {
      showToast(err instanceof Error ? err.message : String(err), 'bad');
    }
  }

  async function switchToProject(targetPath: string) {
    if (!host.openProject) return;
    try {
      projectsState = await host.openProject(targetPath);
      closeProjectDropdown();
      projectModalBackdrop.hidden = true;
      state.focusStack = [];
      state.selectedNode = null;
      state.selectedEdge = null;
      state.comparingSnapshot = null;
      state.agentTargetModule = null;
      renderProjectPicker();
      if (opts?.onProjectSwitched) await opts.onProjectSwitched();
      await loadSnapshots();
      if (host.getAgentStatus) {
        state.agentTask = await host.getAgentStatus();
        renderCommandDockMeta();
      }
      showToast(`已切换项目: ${projectsState.current.name}`, 'ok');
    } catch (err) {
      showToast(err instanceof Error ? err.message : String(err), 'bad');
    }
  }

  projectBtn.onclick = () => {
    projectDropOpen = !projectDropOpen;
    projectDropdown.hidden = !projectDropOpen;
    if (projectDropOpen) void refreshProjectsState();
  };
  openProjectMenuBtn.onclick = () => {
    closeProjectDropdown();
    projectModalBackdrop.hidden = false;
    void loadBrowseDir(projectsState?.current?.path ? undefined : null);
  };
  pmCloseBtn.onclick = () => {
    projectModalBackdrop.hidden = true;
  };
  pmCancelBtn.onclick = () => {
    projectModalBackdrop.hidden = true;
  };
  projectModalBackdrop.onclick = ev => {
    if (ev.target === projectModalBackdrop) projectModalBackdrop.hidden = true;
  };
  pmUpBtn.onclick = () => {
    if (dirListing?.parent) void loadBrowseDir(dirListing.parent);
  };
  pmGoBtn.onclick = () => {
    void loadBrowseDir(pmPathInput.value.trim());
  };
  pmPathInput.onkeydown = ev => {
    if (ev.key === 'Enter') {
      ev.preventDefault();
      void loadBrowseDir(pmPathInput.value.trim());
    }
  };
  pmConfirmBtn.onclick = () => {
    const target = pmPathInput.value.trim() || dirListing?.current || '';
    if (target) void switchToProject(target);
  };
  document.addEventListener(
    'pointerdown',
    ev => {
      if (projectDropOpen && ev.target instanceof Node && !projectPicker.contains(ev.target)) {
        closeProjectDropdown();
      }
    },
    true,
  );
  if (isLive) {
    void refreshProjectsState();
  }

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
    workspace.classList.toggle('right-collapsed', !state.rightRailOpen);
    aside.hidden = !state.rightOpen;
    leftTreeActBtn.classList.toggle('active', state.leftOpen);
    leftTreeActBtn.setAttribute('aria-pressed', String(state.leftOpen));
    for (const [key, b] of rightActBtns) {
      const act = state.rightRailOpen && state.rightRailTab === key;
      b.classList.toggle('active', act);
      b.setAttribute('aria-pressed', String(act));
    }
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
      if (isPinnableModule(mod)) row.append(el('span', '🔓 草稿', 'tree-draft-tag'));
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

  function renderOverviewContent(targetEl: HTMLElement) {
    targetEl.append(el('h2', '架构总览、治理与证据'));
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
      targetEl.append(sec);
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
    targetEl.append(fSec);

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
      targetEl.append(sec);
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
      targetEl.append(sec);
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
      targetEl.append(sec);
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
    targetEl.append(sigSec);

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
      targetEl.append(tDetails);
    }
  }

  let snapLabelInputVal = '';
  async function loadSnapshots() {
    if (!isLive || !host.listSnapshots) return;
    try {
      const res = await host.listSnapshots();
      state.snapshots = res.snapshots || [];
      renderRightRail();
    } catch (_) {}
  }

  function renderRightRail() {
    for (const [k, b] of railTabBtns) b.classList.toggle('active', k === state.rightRailTab);
    railBody.replaceChildren();
    if (state.rightRailTab === 'overview') {
      renderOverviewContent(railBody);
      return;
    }
    railBody.append(el('h2', '版本控制与快照对比'));
    if (!isLive || !host.saveSnapshot) {
      railBody.append(el('div', '离线导出模式下不支持创建或回滚工作区快照。', 'empty'));
      return;
    }

    const saveRow = el('div', null, 'snapshot-save-row');
    const lblIn = document.createElement('input');
    lblIn.type = 'text';
    lblIn.placeholder = '快照说明（可选）';
    lblIn.value = snapLabelInputVal;
    lblIn.oninput = () => {
      snapLabelInputVal = lblIn.value;
    };
    const saveBtn = el('button', '保存当前', 'primary');
    saveBtn.type = 'button';
    saveBtn.onclick = async () => {
      if (!host.saveSnapshot) return;
      saveBtn.disabled = true;
      try {
        const res = await host.saveSnapshot(snapLabelInputVal);
        snapLabelInputVal = '';
        state.snapshots = res.snapshots || [];
        showToast(`已保存快照: ${res.snapshot.label}`, 'ok');
        renderRightRail();
      } catch (err) {
        showToast(err instanceof Error ? err.message : String(err), 'bad');
      } finally {
        saveBtn.disabled = false;
      }
    };
    saveRow.append(lblIn, saveBtn);
    railBody.append(saveRow);

    if (state.comparingSnapshot) {
      const cmpBanner = el('div', null, 'snapshot-compare-banner');
      cmpBanner.append(el('span', `对比中: ${state.comparingSnapshot.label}`));
      const exitBtn = el('button', '退出对比');
      exitBtn.type = 'button';
      exitBtn.onclick = async () => {
        state.comparingSnapshot = null;
        if (opts?.onCompareSnapshot) await opts.onCompareSnapshot(null);
        renderRightRail();
      };
      cmpBanner.append(exitBtn);
      railBody.append(cmpBanner);
    }

    const listEl = el('div', null, 'snapshot-list');
    if (state.snapshots.length === 0) {
      listEl.append(el('div', '暂无保存的快照。点击上方「保存当前」随时记录当前图协议与代码状态。', 'empty'));
    } else {
      for (const snap of state.snapshots) {
        const isComparing = state.comparingSnapshot?.snapshot_id === snap.snapshot_id;
        const item = el('div', null, 'snapshot-item' + (isComparing ? ' active' : ''));
        const head = el('div', null, 'snapshot-item-head');
        head.append(el('strong', snap.label), el('span', snap.oid.slice(0, 7), 'badge'));
        const tsStr = new Date(snap.created_at * 1000).toLocaleString('zh-CN', { hour12: false });
        const meta = el('div', `${tsStr} · 模块 ${snap.module_count ?? 0} · Pin ${snap.pinned_count ?? 0}`, 'subline');
        const actions = el('div', null, 'action-row');
        const cmpBtn = el('button', isComparing ? '取消对比' : '对比', isComparing ? 'primary' : '');
        cmpBtn.type = 'button';
        cmpBtn.onclick = async () => {
          const nextTarget = isComparing ? null : snap;
          state.comparingSnapshot = nextTarget;
          if (opts?.onCompareSnapshot) await opts.onCompareSnapshot(nextTarget);
          renderRightRail();
        };
        const restoreBtn = el('button', '回滚');
        restoreBtn.type = 'button';
        restoreBtn.onclick = async () => {
          if (!host.restoreSnapshot) return;
          try {
            await host.restoreSnapshot(snap.snapshot_id);
            state.comparingSnapshot = null;
            if (opts?.onRestoreSnapshot) await opts.onRestoreSnapshot();
            await loadSnapshots();
            showToast(`已回滚至快照: ${snap.label}`, 'ok');
          } catch (err) {
            showToast(err instanceof Error ? err.message : String(err), 'bad');
          }
        };
        const delBtn = el('button', '删除', 'danger');
        delBtn.type = 'button';
        delBtn.onclick = async () => {
          if (!host.deleteSnapshot) return;
          try {
            const res = await host.deleteSnapshot(snap.snapshot_id);
            state.snapshots = res.snapshots || [];
            if (state.comparingSnapshot?.snapshot_id === snap.snapshot_id) {
              state.comparingSnapshot = null;
              if (opts?.onCompareSnapshot) await opts.onCompareSnapshot(null);
            }
            renderRightRail();
            showToast(`已删除快照: ${snap.label}`, 'info');
          } catch (err) {
            showToast(err instanceof Error ? err.message : String(err), 'bad');
          }
        };
        actions.append(cmpBtn, restoreBtn, delBtn);
        item.append(head, meta, actions);
        listEl.append(item);
      }
    }
    railBody.append(listEl);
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
      statusBar.append(el('span', `锁: ${n.mutation_lock || 'unlocked'}`, 'pill-lock'));
      asideBody.append(statusBar);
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
      renderOverviewContent(asideBody);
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

  function renderHistoryDrawer() {
    cmdHistoryDrawer.hidden = !state.historyOpen;
    if (!state.historyOpen) return;
    cmdHistoryDrawer.replaceChildren();
    const historyList = state.agentTask?.history?.length
      ? state.agentTask.history
      : state.agentTask && state.agentTask.status !== 'idle'
        ? [state.agentTask]
        : [];
    if (historyList.length === 0) {
      cmdHistoryDrawer.append(el('div', '暂无指令历史记录。', 'empty'));
      return;
    }
    for (const item of [...historyList].reverse()) {
      const card = el('div', null, 'cmd-history-item');
      const head = el('div', null, 'action-row');
      const modeLbl = item.mode === 'implement' ? '投掷硬币' : '规划图协议';
      const stLbl =
        item.status === 'running'
          ? '运行中...'
          : item.status === 'completed'
            ? '已完成'
            : item.status === 'cancelled'
              ? '已停止'
              : '失败/阻断';
      const stCls = item.status === 'completed' ? 'badge ok' : item.status === 'running' ? 'badge info' : 'badge bad';
      head.append(el('span', modeLbl, 'badge'), el('span', stLbl, stCls));
      if (item.target_module) head.append(el('span', item.target_module, 'badge'));
      card.append(head);
      if (item.prompt) card.append(el('div', item.prompt, 'cmd-history-prompt'));
      if (item.error) card.append(el('div', item.error, 'row bad'));
      if (item.check_result) {
        const cr = item.check_result;
        const cCard = el('div', null, 'agent-check-card ' + (cr.passed ? 'ok' : 'bad'));
        cCard.append(
          el(
            'div',
            cr.passed ? `trevidev check PASS · 匹配 ${cr.matched}/${cr.total}` : `trevidev check BLOCK (${cr.hard_blocks.length})`,
            'agent-ev-title',
          ),
        );
        for (const hb of cr.hard_blocks) cCard.append(el('div', hb, 'subline'));
        card.append(cCard);
      }
      if (item.summary) card.append(el('div', item.summary, 'subline'));
      const evs = item.events || [];
      if (evs.length > 0) {
        const tl = el('div', null, 'agent-timeline');
        for (const ev of evs.slice(-20)) tl.append(renderAgentEventRow(ev));
        card.append(tl);
      }
      cmdHistoryDrawer.append(card);
    }
  }

  function renderCommandDockMeta() {
    if (!isLive) return;
    const task = state.agentTask;
    const histCount = task?.history?.length ?? (task && task.status !== 'idle' ? 1 : 0);
    const arrow = state.historyOpen ? '▼' : '▲';
    historyToggleBtn.textContent = histCount > 0 ? `${arrow} ${histCount}` : arrow;
    historyToggleBtn.classList.toggle('open', state.historyOpen);
    historyToggleBtn.setAttribute('aria-expanded', String(state.historyOpen));
    const isRunning = task?.status === 'running';
    const queue = task?.queue || [];
    const sid = task?.session_id || null;
    if (!task || task.status === 'idle') {
      cmdStatusBadge.textContent = '就绪';
      cmdStatusBadge.className = 'badge';
    } else if (isRunning) {
      cmdStatusBadge.textContent = task.mode === 'implement' ? '投掷硬币中...' : '规划图协议中...';
      cmdStatusBadge.className = 'badge info';
    } else if (task.status === 'completed') {
      cmdStatusBadge.textContent = '最近: 已完成';
      cmdStatusBadge.className = 'badge ok';
    } else if (task.status === 'cancelled') {
      cmdStatusBadge.textContent = '最近: 已停止';
      cmdStatusBadge.className = 'badge warn';
    } else {
      cmdStatusBadge.textContent = '最近: 失败/阻断';
      cmdStatusBadge.className = 'badge bad';
    }
    cmdSessionBadge.textContent = sid ? `会话 ${sid.slice(0, 6)}` : '新会话';
    cmdSessionBadge.className = sid ? 'badge ok' : 'badge';
    resetSessionBtn.hidden = !sid || isRunning;
    cmdScopeBadge.textContent = state.agentTargetModule ? `聚焦: ${state.agentTargetModule}` : '范围: 全局';
    cmdClearScopeBtn.hidden = !state.agentTargetModule;

    cmdQueueStrip.replaceChildren();
    cmdQueueStrip.hidden = queue.length === 0;
    if (queue.length > 0) {
      cmdQueueStrip.append(el('span', `排队中 (${queue.length}):`, 'subline'));
      for (const q of queue) {
        const chip = el('span', null, 'queue-chip');
        chip.append(el('span', q.prompt.length > 26 ? `${q.prompt.slice(0, 26)}…` : q.prompt));
        const rm = el('button', '×', 'queue-chip-rm');
        rm.type = 'button';
        rm.title = '从队列移除';
        rm.onclick = async () => {
          if (!host.removeQueuedWish) return;
          state.agentTask = await host.removeQueuedWish(q.task_id);
          renderCommandDockMeta();
        };
        chip.append(rm);
        cmdQueueStrip.append(chip);
      }
    }

    const draftCount = countUnpinnedDrafts();
    const unimplCount = countUnimplementedContracts();
    planSubmitBtn.disabled = !host.runAgentTask;
    planSubmitBtn.textContent = isRunning ? '+ 队列' : '✨ 许愿';
    const canCoinToss = !isRunning && queue.length === 0 && Boolean(host.runAgentTask) && draftCount === 0 && unimplCount > 0;
    devSubmitBtn.disabled = !canCoinToss;
    if (canCoinToss) {
      devSubmitBtn.className = 'coin-toss-btn ready';
      coinBadgeEl.textContent = String(unimplCount);
      coinBadgeEl.hidden = false;
      devSubmitBtn.title = `全图已 🔒 Pin 且存在 ${unimplCount} 项待实现契约，点击投掷硬币开始实现愿望`;
    } else {
      devSubmitBtn.className = 'coin-toss-btn disabled';
      if (draftCount > 0) {
        coinBadgeEl.textContent = `🔒${draftCount}`;
        coinBadgeEl.hidden = false;
        devSubmitBtn.title = `还有 ${draftCount} 个未 Pin 草稿模块，请先全部 Pin 后再投掷硬币`;
      } else if (unimplCount === 0) {
        coinBadgeEl.hidden = true;
        devSubmitBtn.title = '当前没有未实现的已 Pin 契约；请先在左侧输入并许愿';
      } else {
        coinBadgeEl.textContent = String(unimplCount);
        coinBadgeEl.hidden = false;
        devSubmitBtn.title = '当前有愿望正在执行或排队中，请等待完成后再投掷硬币';
      }
    }
    stopCmdBtn.hidden = !isRunning;
    renderHistoryDrawer();
  }

  function ensureAgentPolling() {
    if (agentPollTimer !== null || !host.getAgentStatus) return;
    agentPollTimer = window.setInterval(async () => {
      if (!host.getAgentStatus) return;
      try {
        const latest = await host.getAgentStatus();
        state.agentTask = latest;
        renderCommandDockMeta();
        if (latest.status !== 'running' && (!latest.queue || latest.queue.length === 0)) {
          stopAgentPoll();
          showToast(latest.status === 'completed' ? 'Agent 任务已完成' : 'Agent 任务已结束', latest.status === 'completed' ? 'ok' : 'info');
        }
      } catch (_) {
        stopAgentPoll();
      }
    }, 1000);
  }

  async function dispatchAgentCommand(mode: 'plan_graph' | 'implement') {
    if (!host.runAgentTask) return;
    let text = state.agentPrompt.trim();
    if (!text && mode === 'implement') {
      text = '严格按照当前已 Pin 的图协议实现对应代码，运行 preflight_check 并确保通过 trevidev check。';
    }
    if (!text) {
      showToast('请先输入愿望内容', 'bad');
      cmdInput.focus();
      return;
    }
    const wasRunning = state.agentTask?.status === 'running';
    try {
      state.agentTask = await host.runAgentTask(text, state.agentTargetModule, mode);
      if (mode === 'plan_graph') {
        state.agentPrompt = '';
        cmdInput.value = '';
        if (wasRunning) showToast('已加入许愿队列，当前任务完成后自动执行', 'info');
      }
      state.historyOpen = true;
      renderCommandDockMeta();
      ensureAgentPolling();
    } catch (err) {
      showToast(err instanceof Error ? err.message : String(err), 'bad');
    }
  }

  resetSessionBtn.onclick = async () => {
    if (!host.resetAgentSession) return;
    try {
      state.agentTask = await host.resetAgentSession();
      renderCommandDockMeta();
      showToast('已重置为新会话', 'info');
    } catch (err) {
      showToast(err instanceof Error ? err.message : String(err), 'bad');
    }
  };

  historyToggleBtn.onclick = () => {
    closePresetPopover();
    state.historyOpen = !state.historyOpen;
    renderCommandDockMeta();
  };
  planSubmitBtn.onclick = () => {
    closePresetPopover();
    void dispatchAgentCommand('plan_graph');
  };
  devSubmitBtn.onclick = () => {
    closePresetPopover();
    void dispatchAgentCommand('implement');
  };
  cmdInput.onkeydown = ev => {
    if (ev.key === 'Escape' && presetOpen) {
      ev.stopPropagation();
      closePresetPopover();
      return;
    }
    if (ev.key === 'Enter' && !ev.shiftKey) {
      ev.preventDefault();
      closePresetPopover();
      void dispatchAgentCommand('plan_graph');
    }
  };
  stopCmdBtn.onclick = async () => {
    if (!host.cancelAgentTask) return;
    state.agentTask = await host.cancelAgentTask(state.agentTask?.task_id);
    renderCommandDockMeta();
  };

  if (isLive && host.getAgentStatus) {
    void host
      .getAgentStatus()
      .then(latest => {
        state.agentTask = latest;
        renderCommandDockMeta();
        if (latest.status === 'running') ensureAgentPolling();
      })
      .catch(() => {});
  }

  if (isLive && host.listSnapshots) {
    void loadSnapshots();
  }

  function renderChrome() {
    applyLayoutClasses();
    if (isLive) {
      updatePinAllBtn();
      renderCommandDockMeta();
    }
    renderTree();
    renderBreadcrumbs();
    renderAside();
    renderRightRail();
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
    renderChrome();
  }

  leftTreeActBtn.onclick = () => {
    state.leftOpen = !state.leftOpen;
    applyLayoutClasses();
  };
  closeRailBtn.onclick = () => {
    state.rightRailOpen = false;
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
