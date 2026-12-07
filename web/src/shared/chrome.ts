import type { NodePaletteColor } from './colors';
import type { ArchModel } from './model';
import { flaggedEdge, severeEdge } from './model';
import type { AdhHost, GraphOp, ReportEdge, ReportNode, ViewerPayload } from './types';

export interface ShellMountOptions {
  onLiveMutation?: (ops: GraphOp[], successMsg: string) => Promise<void>;
}

export interface ShellState {
  leftOpen: boolean;
  rightOpen: boolean;
  tab: 'inspect' | 'overview' | 'delta';
  treeExpanded: Set<string>;
  focusStack: string[];
  selectedNode: string | null;
  selectedEdge: ReportEdge | null;
  showInfra: boolean;
  query: string;
  lastPreview: Record<string, unknown> | null;
  lastCommit: Record<string, unknown> | null;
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
    query: '',
    lastPreview: null,
    lastCommit: null,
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

  if (isLive) {
    deltaBtn.style.display = 'none';
    updatePinAllBtn();
    toolbar.append(toggleTreeBtn, searchInput, infraLbl, toggleInspBtn, pinAllBtn);
  } else {
    toolbar.append(toggleTreeBtn, searchInput, infraLbl, toggleInspBtn, deltaBtn);
  }
  header.append(brand, toolbar);

  const mainEl = el('main');
  const metricsEl = el('section');
  metricsEl.id = 'metrics';
  function renderMetrics() {
    metricsEl.replaceChildren();
    const prog = curModel.report.progress || {};
    const mods = curModel.report.modalities || {};
    const metricCards: Array<[string, string, string]> = [
      ['契约匹配度', `${prog.matched ?? 0} / ${prog.total ?? 0}`, ''],
      ['违规依赖', String(prog.forbidden_edges ?? 0), (prog.forbidden_edges || 0) > 0 ? 'bad' : ''],
      ['未归属文件', String(prog.unowned_files ?? 0), (prog.unowned_files || 0) > 0 ? 'warn' : ''],
      ['循环依赖组', String(curModel.cycles.length), curModel.cycles.length > 0 ? 'warn' : ''],
      ['确定/推测/未知边', `${mods.must ?? 0}/${mods.may ?? 0}/${mods.unknown ?? 0}`, ''],
    ];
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
  const controlsSlot = el('div', null, 'canvas-controls');
  const autoLayoutBtn = el('button', '自动排布 (ELK)', 'primary');
  autoLayoutBtn.type = 'button';
  autoLayoutBtn.onclick = onLayoutClick;
  controlsSlot.append(autoLayoutBtn);
  sceneStage.append(liveToastEl, canvasHost, controlsSlot);
  canvasShell.append(canvasBar, sceneStage);

  const aside = el('aside');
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

  function renderAside() {
    for (const [k, b] of tabBtns) b.classList.toggle('active', k === state.tab);
    deltaCount.textContent = String(host.getStagedOps().length);
    asideBody.replaceChildren();

    if (state.tab === 'inspect') {
      if (state.selectedEdge) {
        const e = state.selectedEdge;
        asideBody.append(el('h2', `${e.source} → ${e.target}`), el('div', `共 ${e.count} 条依赖`, 'subline'));
        if (e.target_symbols.length) {
          const sec = el('div', null, 'section');
          sec.append(el('h3', `引用符号 (${e.target_symbols.length})`));
          sec.append(el('pre', e.target_symbols.join('\n'), 'code-box'));
          asideBody.append(sec);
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
        el('span', `锁: ${n.mutation_lock || 'unlocked'}`, 'badge'),
      );
      asideBody.append(statusBar);
      if (isLive && isPinnableModule(n)) {
        const pinNowRow = el('div', null, 'action-row');
        const pinNowBtn = el('button', 'Pin 此模块', 'primary');
        pinNowBtn.type = 'button';
        pinNowBtn.onclick = () => {
          if (!opts?.onLiveMutation) return;
          void opts.onLiveMutation(
            [{ op: 'pin', design_id: n.design_id, actor: 'local reviewer' }],
            `已 Pin 模块 ${n.name || n.design_id}`,
          );
        };
        pinNowRow.append(pinNowBtn);
        asideBody.append(pinNowRow);
      }
      asideBody.append(el('div', '作用：' + (n.summary && n.summary.trim() ? n.summary.trim() : '无'), 'row'));
      if (n.members.length) {
        const sec = el('div', null, 'section');
        sec.append(el('h3', `成员文件 (${n.members.length})`));
        const msum = n.member_summaries || {};
        for (const p of n.members) {
          const r = el('div', null, 'row');
          r.append(el('code', p));
          if (msum[p]) r.append(el('div', msum[p], 'subline'));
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
          sec.append(r);
        }
        asideBody.append(sec);
      }
      if (!n.isSyntheticGroup && !n.isFileSubmodule && !curModel.isLooseFileNode(n)) {
        const act = el('div', null, 'action-box');
        act.append(el('h3', isLive ? '编辑模块描述' : '暂存架构变更 (GraphOp[])'));
        const nameIn = el('input');
        nameIn.value = n.name || '';
        const sumIn = el('input');
        sumIn.value = n.summary || '';
        sumIn.placeholder = '输入模块职责';
        const saveBtn = el('button', isLive ? '保存描述' : '暂存描述修改', isLive ? 'primary' : '');
        saveBtn.type = 'button';
        saveBtn.onclick = () => {
          const op: GraphOp = { op: 'set_description', design_id: n.design_id, name: nameIn.value, summary: sumIn.value };
          if (isLive && opts?.onLiveMutation) {
            void opts.onLiveMutation([op], '已保存模块描述');
          } else {
            stageOp(op);
          }
        };
        const r1 = el('div', null, 'action-row');
        r1.append(nameIn, sumIn, saveBtn);
        if (!isLive) {
          const pinBtn = el('button', '锁定契约 (pin)');
          pinBtn.type = 'button';
          pinBtn.onclick = () => stageOp({ op: 'pin', design_id: n.design_id, actor: 'viewer' });
          r1.append(pinBtn);
        }
        act.append(r1);
        asideBody.append(act);
      }
      return;
    }

    if (state.tab === 'overview') {
      asideBody.append(el('h2', '架构总览与循环依赖'));
      if (curModel.cycles.length) {
        const sec = el('div', null, 'section');
        sec.append(el('h3', `循环依赖 (${curModel.cycles.length})`));
        for (const c of curModel.cycles) sec.append(el('div', c.join(' ↔ '), 'row warn'));
        asideBody.append(sec);
      } else {
        asideBody.append(el('div', '未检测到模块级循环依赖。', 'row'));
      }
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
    for (const id of curModel.archContainerIds) state.treeExpanded.add(id);
    if (state.selectedNode && !curModel.allNodesMap.has(state.selectedNode)) {
      state.selectedNode = null;
    }
    state.focusStack = state.focusStack.filter(id => curModel.allNodesMap.has(id));
    renderMetrics();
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
  searchInput.oninput = () => {
    state.query = searchInput.value.trim();
    renderTree();
    onStateChange();
  };
  infraChk.onchange = () => {
    state.showInfra = infraChk.checked;
    onStateChange();
  };

  renderChrome();
  return { state, refs, renderChrome, updateData, showToast };
}
