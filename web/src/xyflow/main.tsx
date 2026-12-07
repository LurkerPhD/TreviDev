import '@xyflow/react/dist/style.css';
import '../shared/shell.css';

import {
  Background,
  BaseEdge,
  Controls,
  EdgeLabelRenderer,
  Handle,
  MarkerType,
  MiniMap,
  Position,
  ReactFlow,
  ReactFlowProvider,
  useEdgesState,
  useNodesState,
  useReactFlow,
  type Connection,
  type Edge,
  type EdgeProps,
  type Node,
  type NodeProps,
} from '@xyflow/react';
import { useCallback, useEffect, useRef, useState, type CSSProperties } from 'react';
import { createRoot } from 'react-dom/client';
import { mountWorkbenchShell } from '../shared/chrome';
import { assignNodeColors, colorForNode, type NodePaletteColor } from '../shared/colors';
import { CARD_H, CARD_W, computeEdgeCurveOffsets, layoutFlatGraph, type EdgeCurveOffset } from '../shared/elk';
import { ensureHost, readPayload } from '../shared/host';
import { buildArchModel, flaggedEdge, severeEdge, type ArchModel } from '../shared/model';
import type { ReportEdge, ReportNode } from '../shared/types';

type FlowModuleData = {
  item: ReportNode;
  isLoose: boolean;
  hasChildren: boolean;
  hasIssue: boolean;
  isSevere: boolean;
  selected: boolean;
  neighbor?: boolean;
  dimmed: boolean;
  externalMuted?: boolean;
  isInner?: boolean;
  expandable: boolean;
  onExpand?: () => void;
  accent: NodePaletteColor;
};

type FlowGroupData = {
  item: ReportNode;
  childCount: number;
  kindLabel: string;
  selected: boolean;
  accent: NodePaletteColor;
  onCollapse: () => void;
};

type FlowModuleNode = Node<FlowModuleData, 'module'>;
type FlowGroupNode = Node<FlowGroupData, 'groupBox'>;
type FlowNode = FlowModuleNode | FlowGroupNode;

const GROUP_HEADER_H = 52;
const GROUP_PAD = 26;

function StatusIcon({ n }: { n: ReportNode }) {
  if (n.isSyntheticGroup) {
    return (
      <svg width="13" height="13" viewBox="0 0 16 16" fill="none" aria-label="未归属目录">
        <path d="M2 4.5C2 3.67 2.67 3 3.5 3H6.4L7.7 4.5H12.5C13.33 4.5 14 5.17 14 6V11.5C14 12.33 13.33 13 12.5 13H3.5C2.67 13 2 12.33 2 11.5V4.5Z" stroke="currentColor" strokeWidth="1.4" />
      </svg>
    );
  }
  if (['frozen', 'append_only'].includes(n.mutation_lock)) {
    return (
      <svg width="13" height="13" viewBox="0 0 16 16" fill="none" aria-label="冻结锁">
        <path d="M8 2V14M2.8 5L13.2 11M13.2 5L2.8 11" stroke="currentColor" strokeWidth="1.4" strokeLinecap="round" />
      </svg>
    );
  }
  if (n.contract_origin === 'human_pinned' || n.status === 'pinned') {
    return (
      <svg width="13" height="13" viewBox="0 0 16 16" fill="none" aria-label="已批准边界">
        <rect x="3.5" y="7" width="9" height="6.5" rx="1.5" stroke="currentColor" strokeWidth="1.4" />
        <path d="M5.5 7V5C5.5 3.62 6.62 2.5 8 2.5C9.38 2.5 10.5 3.62 10.5 5V7" stroke="currentColor" strokeWidth="1.4" strokeLinecap="round" />
      </svg>
    );
  }
  return (
    <svg width="13" height="13" viewBox="0 0 16 16" fill="none" aria-label="观察推断">
      <circle cx="8" cy="8" r="5" stroke="currentColor" strokeWidth="1.4" strokeDasharray="2.5 2.5" />
    </svg>
  );
}

function ModuleCardNode({ data }: NodeProps<FlowModuleNode>) {
  const n = data.item;
  const k = n.design_id;
  const statusCls = n.contract_origin === 'human_pinned' || n.status === 'pinned' ? 'pinned' : 'assumed';
  const lockCls = n.mutation_lock === 'frozen' ? 'frozen' : '';
  const sevCls = data.isSevere ? 'bad' : data.hasIssue ? 'warn' : '';
  const fallback = data.isLoose ? '未归属源码文件（尚未纳入架构模块）' : '作用：无';
  const sum = n.summary && n.summary.trim() ? n.summary.trim() : fallback;
  const fnCount = (n.interfaces || []).length;
  const dtCount = (n.data_types || []).length;
  const muted = Boolean(data.externalMuted);
  const accentStroke = muted ? '#94a3b8' : data.isSevere ? '#dc2626' : data.accent.stroke;
  const headBg = muted ? '#f1f5f9' : data.isSevere ? '#fff1f2' : data.hasIssue ? '#fffbeb' : data.accent.soft;
  const borderCol = muted ? '#cbd5e1' : data.isSevere ? '#fca5a5' : data.hasIssue ? '#fcd34d' : data.accent.border;
  const wrapStyle = {
    '--stack-border': borderCol,
    '--stack-bg': headBg,
  } as CSSProperties;

  return (
    <div
      className={['rf-node-wrap', data.expandable ? 'is-expandable' : 'is-leaf', muted ? 'is-muted' : '']
        .filter(Boolean)
        .join(' ')}
      style={wrapStyle}
    >
      <div
        className={[
          'rf-card',
          statusCls,
          lockCls,
          sevCls,
          data.selected ? 'selected' : '',
          data.neighbor ? 'neighbor' : '',
          data.dimmed ? 'dimmed' : '',
          muted ? 'external-muted' : '',
          data.isInner ? 'inner-card' : '',
        ]
          .filter(Boolean)
          .join(' ')}
        style={muted ? undefined : { borderColor: borderCol }}
        title={k}
      >
        <Handle
          type="target"
          position={Position.Left}
          className="rf-handle"
          style={{ background: accentStroke, boxShadow: `0 0 0 1px ${accentStroke}` }}
        />
        <div className="rf-card-accent" style={{ background: accentStroke }} />
        <div className="rf-card-head" style={{ background: headBg }}>
          <div className="rf-card-title-wrap">
            <span className="rf-card-dot" style={{ background: accentStroke }} />
            <span className="rf-card-title">{n.name || k}</span>
          </div>
          <span className="rf-card-status">
            <StatusIcon n={n} />
          </span>
        </div>
        <div className="rf-card-body">
          <div className="rf-card-summary">{sum}</div>
        </div>
        <div className="rf-card-foot">
          <div className="rf-pills">
            {n.effect_purity === 'pure' && <span className="rf-pill pure">无副作用</span>}
            {fnCount > 0 && <span className="rf-pill">{fnCount}接口</span>}
            {dtCount > 0 && <span className="rf-pill">{dtCount}类型</span>}
            {data.hasChildren ? (
              <span className="rf-pill info">含子模块</span>
            ) : (
              n.members.length > 0 && <span className="rf-pill">{n.members.length}文件</span>
            )}
            {data.isSevere ? (
              <span className="rf-pill bad">阻断</span>
            ) : (
              data.hasIssue && <span className="rf-pill warn">告警</span>
            )}
          </div>
          {data.expandable && !muted ? (
            <button
              type="button"
              className="rf-expand-btn"
              style={{ color: accentStroke, background: headBg, borderColor: borderCol }}
              onClick={ev => {
                ev.stopPropagation();
                data.onExpand?.();
              }}
            >
              <svg width="10" height="10" viewBox="0 0 16 16" fill="none" aria-hidden="true">
                <path d="M10 2H14V6M6 14H2V10M14 2L9.5 6.5M2 14L6.5 9.5" stroke="currentColor" strokeWidth="1.7" strokeLinecap="round" strokeLinejoin="round" />
              </svg>
              展开
            </button>
          ) : (
            !data.expandable && (
              <span className="rf-leaf-tag" title="不可继续展开的原子节点">
                <svg width="10" height="10" viewBox="0 0 16 16" fill="none" aria-hidden="true">
                  <path d="M4 2.5H9.5L12.5 5.5V13.5H4V2.5Z" stroke="currentColor" strokeWidth="1.4" strokeLinejoin="round" />
                </svg>
                原子
              </span>
            )
          )}
        </div>
        <Handle
          type="source"
          position={Position.Right}
          className="rf-handle"
          style={{ background: accentStroke, boxShadow: `0 0 0 1px ${accentStroke}` }}
        />
      </div>
    </div>
  );
}

function ExpandedGroupNode({ data }: NodeProps<FlowGroupNode>) {
  const n = data.item;
  const k = n.design_id;

  return (
    <div
      className={['expanded-group', data.selected ? 'selected' : ''].filter(Boolean).join(' ')}
      style={{ borderColor: data.accent.stroke }}
      title={k}
    >
      <Handle
        type="target"
        position={Position.Left}
        className="rf-handle"
        style={{ background: data.accent.stroke, boxShadow: `0 0 0 1px ${data.accent.stroke}` }}
      />
      <div className="rf-card-accent" style={{ background: data.accent.stroke }} />
      <div className="expanded-group-header" style={{ background: `${data.accent.soft}cc` }}>
        <div className="expanded-group-title">
          <span className="rf-card-dot" style={{ background: data.accent.stroke }} />
          <span>{n.name || k}</span>
          <span className="expanded-group-id">{k}</span>
          <span className="expanded-group-sub">
            {data.childCount} {data.kindLabel}
          </span>
        </div>
        <button
          type="button"
          className="expanded-group-close"
          onClick={ev => {
            ev.stopPropagation();
            data.onCollapse();
          }}
        >
          收起 ✕
        </button>
      </div>
      <Handle
        type="source"
        position={Position.Right}
        className="rf-handle"
        style={{ background: data.accent.stroke, boxShadow: `0 0 0 1px ${data.accent.stroke}` }}
      />
    </div>
  );
}

const nodeTypes = { module: ModuleCardNode, groupBox: ExpandedGroupNode };

function CurvedEdge({
  id,
  sourceX,
  sourceY,
  targetX,
  targetY,
  label,
  style,
  markerEnd,
  data,
}: EdgeProps) {
  const offset = (data as { offset?: EdgeCurveOffset } | undefined)?.offset || { srcDy: 0, dstDy: 0, bow: 0 };
  const sx = sourceX;
  const sy = sourceY + offset.srcDy;
  const tx = targetX;
  const ty = targetY + offset.dstDy;
  const dx = tx - sx;
  let cx1: number, cy1: number, cx2: number, cy2: number;
  if (dx >= 0) {
    const pull = Math.max(60, Math.min(200, dx * 0.45));
    cx1 = sx + pull;
    cy1 = sy + offset.bow;
    cx2 = tx - pull;
    cy2 = ty + offset.bow;
  } else {
    const pull = Math.max(90, Math.abs(dx) * 0.25);
    const arc = offset.bow || 75;
    cx1 = sx + pull;
    cy1 = sy + arc;
    cx2 = tx - pull;
    cy2 = ty + arc;
  }
  const path = `M ${sx} ${sy} C ${cx1} ${cy1}, ${cx2} ${cy2}, ${tx} ${ty}`;
  const labelX = 0.125 * sx + 0.375 * cx1 + 0.375 * cx2 + 0.125 * tx;
  const labelY = 0.125 * sy + 0.375 * cy1 + 0.375 * cy2 + 0.125 * ty;

  return (
    <>
      <BaseEdge id={id} path={path} style={style} markerEnd={markerEnd} />
      {label !== undefined && label !== null && String(label) !== '' && (
        <EdgeLabelRenderer>
          <div
            style={{
              position: 'absolute',
              transform: `translate(-50%, -50%) translate(${labelX}px,${labelY}px)`,
              background: '#ffffff',
              border: '1px solid #d4e0d9',
              borderRadius: 999,
              padding: '0 5px',
              fontSize: 10.5,
              fontWeight: 600,
              color: '#27473e',
              pointerEvents: 'none',
            }}
          >
            {label}
          </div>
        </EdgeLabelRenderer>
      )}
    </>
  );
}

const edgeTypes = { adhCurve: CurvedEdge };

function buildEdge(
  e: ReportEdge,
  idx: number,
  offset: EdgeCurveOffset,
  strokeColor: string,
  opts?: { keyPrefix?: string; opacity?: number; zIndex?: number; muted?: boolean },
): Edge {
  const isBad = !opts?.muted && severeEdge(e);
  const stroke = isBad ? '#c53030' : strokeColor;
  const dashed = !isBad && (e.modalities.may > 0 || e.modalities.unknown > 0) && e.modalities.must === 0;
  const baseW = isBad ? 2.5 : opts?.muted ? 1.5 : 1.9;
  const opacity = opts?.opacity ?? 1;
  return {
    id: `${opts?.keyPrefix || 'edge'}_${idx}_${e.source}_${e.target}`,
    source: e.source,
    target: e.target,
    type: 'adhCurve',
    animated: isBad,
    zIndex: opts?.zIndex ?? 1,
    label: e.count > 1 ? String(e.count) : undefined,
    style: { stroke, strokeWidth: baseW, strokeDasharray: dashed ? '5 4' : undefined, opacity },
    markerEnd: { type: MarkerType.ArrowClosed, color: stroke },
    data: { rawEdge: e, offset, baseStroke: stroke, baseWidth: baseW, baseOpacity: opacity },
  };
}

function FlowBoard({
  model,
  focusStack,
  expandedId,
  selectedNode,
  showInfra,
  query,
  layoutNonce,
  onSelectNode,
  onExpandNode,
  onCollapseExpanded,
  onClearSelection,
  onSelectEdge,
  onStageConnection,
}: {
  model: ArchModel;
  focusStack: string[];
  expandedId: string | null;
  selectedNode: string | null;
  showInfra: boolean;
  query: string;
  layoutNonce: number;
  onSelectNode: (id: string) => void;
  onExpandNode: (item: ReportNode) => void;
  onCollapseExpanded: () => void;
  onClearSelection: () => void;
  onSelectEdge: (edge: ReportEdge) => void;
  onStageConnection: (src: string, dst: string) => void;
}) {
  const [nodes, setNodes, onNodesChange] = useNodesState<FlowNode>([]);
  const [edges, setEdges, onEdgesChange] = useEdgesState<Edge>([]);
  const { fitView, fitBounds, getNodes, getEdges } = useReactFlow<FlowNode, Edge>();
  const rafRef = useRef<number | null>(null);
  const lastFocusRef = useRef<string | null>(null);
  const lastExpandedRef = useRef<string | null>(null);
  const onExpandRef = useRef(onExpandNode);
  const onCollapseRef = useRef(onCollapseExpanded);
  onExpandRef.current = onExpandNode;
  onCollapseRef.current = onCollapseExpanded;
  const focusKey = focusStack.join('/');

  const animateNodesTo = useCallback(
    (targetNodes: FlowNode[], animateLayout: boolean) => {
      if (rafRef.current !== null) {
        cancelAnimationFrame(rafRef.current);
        rafRef.current = null;
      }
      const prevNodes = getNodes();
      const prevPos = new Map(prevNodes.map(n => [n.id, n.position]));
      const prevSize = new Map(
        prevNodes.map(n => [
          n.id,
          {
            width: typeof n.style?.width === 'number' ? n.style.width : CARD_W,
            height: typeof n.style?.height === 'number' ? n.style.height : CARD_H,
          },
        ]),
      );
      const hasShared = animateLayout && targetNodes.some(n => prevPos.has(n.id));
      if (!hasShared) {
        setNodes(targetNodes);
        return;
      }

      const startPos = new Map(
        targetNodes.map(n => [n.id, prevPos.get(n.id) || n.position]),
      );
      const startTime = performance.now();
      const duration = 300;

      const step = (now: number) => {
        const raw = Math.min(1, (now - startTime) / duration);
        const ease = 1 - Math.pow(1 - raw, 3);
        setNodes(
          targetNodes.map(n => {
            const from = startPos.get(n.id) || n.position;
            const pos = {
              x: from.x + (n.position.x - from.x) * ease,
              y: from.y + (n.position.y - from.y) * ease,
            };
            if (n.type === 'groupBox') {
              const fromSize = prevSize.get(n.id) || { width: CARD_W, height: CARD_H };
              const toW = typeof n.style?.width === 'number' ? n.style.width : CARD_W;
              const toH = typeof n.style?.height === 'number' ? n.style.height : CARD_H;
              return {
                ...n,
                position: pos,
                style: {
                  ...n.style,
                  width: Math.round(fromSize.width + (toW - fromSize.width) * ease),
                  height: Math.round(fromSize.height + (toH - fromSize.height) * ease),
                },
              };
            }
            return { ...n, position: pos };
          }),
        );
        if (raw < 1) {
          rafRef.current = requestAnimationFrame(step);
        } else {
          rafRef.current = null;
        }
      };
      rafRef.current = requestAnimationFrame(step);
    },
    [getNodes, setNodes],
  );

  useEffect(() => {
    return () => {
      if (rafRef.current !== null) cancelAnimationFrame(rafRef.current);
    };
  }, []);

  const computeScene = useCallback(async () => {
    const isSameFocus = lastFocusRef.current === focusKey;
    const prevExpanded = lastExpandedRef.current;
    lastFocusRef.current = focusKey;
    lastExpandedRef.current = expandedId;

    const focusId = focusStack.length ? focusStack[focusStack.length - 1] : null;
    const matchesQ = (n: ReportNode) => {
      if (!query) return true;
      const q = query.toLowerCase();
      return (
        n.design_id.toLowerCase().includes(q) ||
        (n.name || '').toLowerCase().includes(q) ||
        (n.summary || '').toLowerCase().includes(q)
      );
    };

    const peerFocus = focusId ? model.buildFocusModel(focusId, showInfra) : null;
    const rawPool = focusId && peerFocus?.center
      ? Array.from(peerFocus.peerMap.values())
      : model.topNodes;
    const visibleNodes = rawPool.filter(
      n => showInfra || n.module_role !== 'infrastructure' || (model.problems.get(n.design_id) || []).length > 0,
    );
    const visSet = new Set(visibleNodes.map(n => n.design_id));
    const baseEdges = focusId && peerFocus?.center ? peerFocus.peerEdges : model.topEdges;
    const visEdges = baseEdges.filter(e => visSet.has(e.source) && visSet.has(e.target));

    const expandedMod = expandedId && visSet.has(expandedId) ? model.allNodesMap.get(expandedId) || null : null;
    const internal = expandedMod ? model.buildInternalModel(expandedMod) : null;

    if (expandedMod && internal && internal.kind !== 'single' && internal.items.length > 0) {
      const innerCoords = await layoutFlatGraph(internal.items, internal.edges, 'RIGHT');
      let minX = Infinity;
      let minY = Infinity;
      let maxX = -Infinity;
      let maxY = -Infinity;
      for (const item of internal.items) {
        const p = innerCoords.get(item.design_id) || { x: 0, y: 0 };
        minX = Math.min(minX, p.x);
        minY = Math.min(minY, p.y);
        maxX = Math.max(maxX, p.x);
        maxY = Math.max(maxY, p.y);
      }
      const boxW = Math.max(CARD_W + 120, maxX - minX + CARD_W + GROUP_PAD * 2);
      const boxH = Math.max(CARD_H + GROUP_HEADER_H + 60, maxY - minY + CARD_H + GROUP_HEADER_H + GROUP_PAD * 2);

      const sizeOverrides = new Map([[expandedMod.design_id, { width: boxW, height: boxH }]]);
      const outerCoords = await layoutFlatGraph(visibleNodes, visEdges, 'RIGHT', sizeOverrides);
      const outerColors = assignNodeColors(visibleNodes.map(n => n.design_id));
      const innerColors = assignNodeColors(internal.items.map(i => i.design_id));
      const expandedColor = colorForNode(expandedMod.design_id, outerColors);

      const rfNodes: FlowNode[] = [];
      const groupPos = outerCoords.get(expandedMod.design_id) || { x: 40, y: 40 };
      rfNodes.push({
        id: expandedMod.design_id,
        type: 'groupBox',
        position: groupPos,
        zIndex: 0,
        style: { width: boxW, height: boxH },
        data: {
          item: expandedMod,
          childCount: internal.items.length,
          kindLabel: internal.kind === 'files' ? '个文件' : '子模块',
          selected: selectedNode === expandedMod.design_id,
          accent: expandedColor,
          onCollapse: () => onCollapseRef.current(),
        },
      });

      const innerPosMap = new Map<string, { x: number; y: number }>();
      for (const child of internal.items) {
        const rel = innerCoords.get(child.design_id) || { x: 0, y: 0 };
        const pos = {
          x: rel.x - minX + GROUP_PAD,
          y: rel.y - minY + GROUP_HEADER_H + GROUP_PAD,
        };
        innerPosMap.set(child.design_id, pos);
        const hits = model.problems.get(child.design_id) || [];
        const cRel = internal.edges.filter(e => e.source === child.design_id || e.target === child.design_id);
        const childSub = model.buildInternalModel(child);
        const childExpandable = childSub.kind !== 'single' && childSub.items.length > 0;
        rfNodes.push({
          id: child.design_id,
          type: 'module',
          parentId: expandedMod.design_id,
          extent: 'parent',
          position: pos,
          zIndex: 2,
          data: {
            item: child,
            isLoose: model.isLooseFileNode(child),
            hasChildren: model.childrenMap.has(child.design_id),
            hasIssue: cRel.some(flaggedEdge) || hits.length > 0,
            isSevere: cRel.some(severeEdge) || hits.some(h => h.severity === 'hard_block'),
            selected: selectedNode === child.design_id,
            dimmed: Boolean(query) && !matchesQ(child),
            isInner: true,
            expandable: childExpandable,
            onExpand: childExpandable ? () => onExpandRef.current(child) : undefined,
            accent: colorForNode(child.design_id, innerColors),
          },
        });
      }

      for (const n of visibleNodes) {
        if (n.design_id === expandedMod.design_id) continue;
        const rel = visEdges.filter(e => e.source === n.design_id || e.target === n.design_id);
        const hits = model.problems.get(n.design_id) || [];
        const outerSub = model.buildInternalModel(n);
        const outerExpandable = outerSub.kind !== 'single' && outerSub.items.length > 0;
        rfNodes.push({
          id: n.design_id,
          type: 'module',
          position: outerCoords.get(n.design_id) || { x: 40, y: 40 },
          zIndex: 1,
          data: {
            item: n,
            isLoose: model.isLooseFileNode(n),
            hasChildren: model.childrenMap.has(n.design_id) || Boolean(n.isSyntheticGroup),
            hasIssue: rel.some(flaggedEdge) || hits.length > 0,
            isSevere: rel.some(severeEdge) || hits.some(h => h.severity === 'hard_block'),
            selected: selectedNode === n.design_id,
            dimmed: Boolean(query) && !matchesQ(n),
            externalMuted: true,
            expandable: outerExpandable,
            accent: colorForNode(n.design_id, outerColors),
          },
        });
      }

      const outerOffsets = computeEdgeCurveOffsets(
        visEdges.map((e, i) => ({ key: String(i), source: e.source, target: e.target })),
        outerCoords,
      );
      const innerOffsets = computeEdgeCurveOffsets(
        internal.edges.map((e, i) => ({ key: String(i), source: e.source, target: e.target })),
        innerPosMap,
      );

      const rfEdges: Edge[] = [
        ...visEdges.map((e, i) => {
          const touchesExpanded = e.source === expandedMod.design_id || e.target === expandedMod.design_id;
          return buildEdge(
            e,
            i,
            outerOffsets.get(String(i)) || { srcDy: 0, dstDy: 0, bow: 0 },
            touchesExpanded ? '#889792' : '#c6d0cc',
            {
              keyPrefix: 'ext',
              opacity: touchesExpanded ? 0.72 : 0.34,
              zIndex: 1,
              muted: true,
            },
          );
        }),
        ...internal.edges.map((e, i) =>
          buildEdge(
            e,
            i,
            innerOffsets.get(String(i)) || { srcDy: 0, dstDy: 0, bow: 0 },
            colorForNode(e.source, innerColors).stroke,
            { keyPrefix: 'in', opacity: 1, zIndex: 10 },
          ),
        ),
      ];

      animateNodesTo(rfNodes, isSameFocus);
      setEdges(rfEdges);
      requestAnimationFrame(() =>
        void fitBounds(
          { x: groupPos.x, y: groupPos.y, width: boxW, height: boxH },
          { padding: 0.04, duration: 380 },
        ),
      );
      return;
    }

    const coords = await layoutFlatGraph(visibleNodes, visEdges, 'RIGHT');
    const colorMap = assignNodeColors(visibleNodes.map(n => n.design_id));
    const rfNodes: FlowNode[] = visibleNodes.map(n => {
      const rel = visEdges.filter(e => e.source === n.design_id || e.target === n.design_id);
      const hits = model.problems.get(n.design_id) || [];
      const sub = model.buildInternalModel(n);
      const expandable = sub.kind !== 'single' && sub.items.length > 0;
      return {
        id: n.design_id,
        type: 'module',
        position: coords.get(n.design_id) || { x: 40, y: 40 },
        zIndex: 1,
        data: {
          item: n,
          isLoose: model.isLooseFileNode(n),
          hasChildren: model.childrenMap.has(n.design_id) || Boolean(n.isSyntheticGroup),
          hasIssue: rel.some(flaggedEdge) || hits.length > 0,
          isSevere: rel.some(severeEdge) || hits.some(h => h.severity === 'hard_block'),
          selected: selectedNode === n.design_id,
          dimmed: Boolean(query) && !matchesQ(n),
          externalMuted: false,
          expandable,
          onExpand: expandable ? () => onExpandRef.current(n) : undefined,
          accent: colorForNode(n.design_id, colorMap),
        },
      };
    });
    const edgeOffsets = computeEdgeCurveOffsets(
      visEdges.map((e, i) => ({ key: String(i), source: e.source, target: e.target })),
      coords,
    );
    const shouldAnimate = isSameFocus || Boolean(prevExpanded);
    animateNodesTo(rfNodes, shouldAnimate);
    setEdges(
      visEdges.map((e, i) =>
        buildEdge(
          e,
          i,
          edgeOffsets.get(String(i)) || { srcDy: 0, dstDy: 0, bow: 0 },
          colorForNode(e.source, colorMap).stroke,
        ),
      ),
    );
    if (visibleNodes.length > 0) {
      let minX = Infinity;
      let minY = Infinity;
      let maxX = -Infinity;
      let maxY = -Infinity;
      for (const n of visibleNodes) {
        const p = coords.get(n.design_id) || { x: 40, y: 40 };
        minX = Math.min(minX, p.x);
        minY = Math.min(minY, p.y);
        maxX = Math.max(maxX, p.x);
        maxY = Math.max(maxY, p.y);
      }
      requestAnimationFrame(() =>
        void fitBounds(
          { x: minX, y: minY, width: maxX - minX + CARD_W, height: maxY - minY + CARD_H },
          { padding: 0.1, duration: 340 },
        ),
      );
    } else {
      requestAnimationFrame(() => void fitView({ duration: 340, padding: 0.12 }));
    }
  }, [model, focusKey, expandedId, showInfra, layoutNonce, animateNodesTo, setEdges, fitView, fitBounds]);

  useEffect(() => {
    void computeScene();
  }, [computeScene]);

  useEffect(() => {
    const matchesQ = (n: ReportNode) => {
      if (!query) return true;
      const q = query.toLowerCase();
      return (
        n.design_id.toLowerCase().includes(q) ||
        (n.name || '').toLowerCase().includes(q) ||
        (n.summary || '').toLowerCase().includes(q)
      );
    };
    const neighborIds = new Set<string>();
    if (selectedNode) {
      for (const ed of getEdges()) {
        if (ed.source === selectedNode) neighborIds.add(ed.target);
        if (ed.target === selectedNode) neighborIds.add(ed.source);
      }
    }
    setNodes(prev =>
      prev.map(nd => {
        if (nd.type === 'groupBox') {
          const nextSel = selectedNode === nd.id;
          if (nd.data.selected === nextSel) return nd;
          return { ...nd, data: { ...nd.data, selected: nextSel } };
        }
        const nid = nd.data.item.design_id;
        const nextSel = selectedNode === nid;
        const nextNeighbor = Boolean(selectedNode) && !nextSel && neighborIds.has(nid);
        const nextDim = Boolean(query) ? !matchesQ(nd.data.item) : false;
        if (
          nd.data.selected === nextSel &&
          Boolean(nd.data.neighbor) === nextNeighbor &&
          nd.data.dimmed === nextDim
        ) {
          return nd;
        }
        return { ...nd, data: { ...nd.data, selected: nextSel, neighbor: nextNeighbor, dimmed: nextDim } };
      }),
    );
    setEdges(prev =>
      prev.map(ed => {
        const d = ed.data as { baseWidth?: number; baseOpacity?: number } | undefined;
        const baseW = d?.baseWidth || 1.9;
        const baseOpacity = d?.baseOpacity ?? 1;
        const isOut = Boolean(selectedNode) && ed.source === selectedNode;
        const isIn = Boolean(selectedNode) && ed.target === selectedNode;
        const opacity = !selectedNode ? baseOpacity : isOut || isIn ? 1 : Math.min(baseOpacity, 0.16);
        const strokeWidth = isOut ? baseW + 1.0 : isIn ? baseW + 0.4 : baseW;
        return { ...ed, animated: isOut, style: { ...ed.style, opacity, strokeWidth } };
      }),
    );
  }, [selectedNode, query, setNodes, setEdges, getEdges]);

  const onConnect = useCallback(
    (conn: Connection) => {
      if (conn.source && conn.target && conn.source !== conn.target) {
        onStageConnection(conn.source, conn.target);
      }
    },
    [onStageConnection],
  );

  return (
    <ReactFlow
      nodes={nodes}
      edges={edges}
      nodeTypes={nodeTypes}
      edgeTypes={edgeTypes}
      onNodesChange={onNodesChange}
      onEdgesChange={onEdgesChange}
      onConnect={onConnect}
      onNodeClick={(_, node) => {
        onSelectNode(node.id);
      }}
      onNodeDoubleClick={(_, node) => {
        if (node.type === 'groupBox') {
          onCollapseExpanded();
          return;
        }
        onExpandNode(node.data.item);
      }}
      onEdgeClick={(_, edge) => {
        const raw = (edge.data as { rawEdge?: ReportEdge } | undefined)?.rawEdge;
        if (raw) onSelectEdge(raw);
      }}
      onPaneClick={() => {
        if (expandedId) {
          onCollapseExpanded();
        } else {
          onClearSelection();
        }
      }}
      fitView
      minZoom={0.12}
      maxZoom={2.5}
      proOptions={{ hideAttribution: true }}
    >
      <Background gap={22} size={1.2} color="#cbd5e1" />
      <MiniMap
        position="bottom-left"
        pannable
        zoomable
        nodeColor={n => {
          const d = n.data as FlowModuleData | FlowGroupData | undefined;
          if (!d) return '#1f6f5b';
          if ('externalMuted' in d && d.externalMuted) return '#b9c4c0';
          return d.accent?.stroke || '#1f6f5b';
        }}
      />
      <Controls position="top-right" showInteractive={false} />
    </ReactFlow>
  );
}

function bootstrap() {
  const root = document.getElementById('root');
  if (!root) return;
  const payload = readPayload();
  const host = ensureHost(payload);
  const model = buildArchModel(payload);

  let rerenderCanvas: (() => void) | null = null;
  let relayoutCanvas: (() => void) | null = null;

  const { state, refs, renderChrome } = mountWorkbenchShell(
    root,
    'React Flow (@xyflow/react) + ELKjs',
    '单击选中查看详情 · 双击原地动画展开模块（外部变灰） · 点空白或按 Esc 收起 · 拖拽自由调整',
    payload,
    model,
    host,
    () => rerenderCanvas && rerenderCanvas(),
    () => relayoutCanvas && relayoutCanvas(),
  );

  function App() {
    const [, setTick] = useState(0);
    const [layoutNonce, setLayoutNonce] = useState(0);
    const [expandedId, setExpandedId] = useState<string | null>(null);

    useEffect(() => {
      rerenderCanvas = () => setTick(t => t + 1);
      relayoutCanvas = () => setLayoutNonce(n => n + 1);
      return () => {
        rerenderCanvas = null;
        relayoutCanvas = null;
      };
    }, []);

    useEffect(() => {
      const onKey = (ev: KeyboardEvent) => {
        if (ev.key === 'Escape' && expandedId) {
          setExpandedId(null);
          state.focusStack = [];
          renderChrome();
        }
      };
      window.addEventListener('keydown', onKey);
      return () => window.removeEventListener('keydown', onKey);
    }, [expandedId]);

    return (
      <ReactFlowProvider>
        <FlowBoard
          model={model}
          focusStack={state.focusStack}
          expandedId={expandedId}
          selectedNode={state.selectedNode}
          showInfra={state.showInfra}
          query={state.query}
          layoutNonce={layoutNonce}
          onSelectNode={rawId => {
            state.selectedNode = rawId;
            state.selectedEdge = null;
            state.rightOpen = true;
            renderChrome();
            setTick(t => t + 1);
          }}
          onExpandNode={item => {
            const internal = model.buildInternalModel(item);
            if (internal.kind === 'single' || internal.items.length === 0) return;
            const isTop = model.topNodes.some(t => t.design_id === item.design_id);
            if (isTop) {
              state.focusStack = [];
            } else if (item.parent && model.childrenMap.has(item.parent)) {
              state.focusStack = [item.parent];
            }
            setExpandedId(item.design_id);
            state.selectedNode = item.design_id;
            state.selectedEdge = null;
            state.rightOpen = true;
            renderChrome();
          }}
          onCollapseExpanded={() => {
            setExpandedId(null);
            state.focusStack = [];
            renderChrome();
          }}
          onClearSelection={() => {
            state.selectedNode = null;
            state.selectedEdge = null;
            renderChrome();
            setTick(t => t + 1);
          }}
          onSelectEdge={edge => {
            state.selectedEdge = edge;
            state.selectedNode = null;
            state.rightOpen = true;
            renderChrome();
          }}
          onStageConnection={(src, dst) => {
            host.stageOp({ op: 'add_edge', source: src, target: dst, kind: 'depends_on' });
            state.tab = 'delta';
            state.rightOpen = true;
            renderChrome();
          }}
        />
      </ReactFlowProvider>
    );
  }

  createRoot(refs.canvasHost).render(<App />);
}

bootstrap();
