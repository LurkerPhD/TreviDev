import '@xyflow/react/dist/style.css';
import '../shared/shell.css';

import {
  Background,
  BaseEdge,
  ControlButton,
  Controls,
  EdgeLabelRenderer,
  getSmoothStepPath,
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
import {
  CARD_H,
  CARD_W,
  computeEdgeCurveOffsets,
  layoutAdaptiveGraph,
  layoutCompoundGraph,
  layoutFlatGraph,
  type EdgeCurveOffset,
  type Point,
} from '../shared/elk';
import { ensureHost, readPayload, updateViewerApiPayload } from '../shared/host';
import { buildArchModel, flaggedEdge, severeEdge, type ArchModel } from '../shared/model';
import type { GraphOp, ReportEdge, ReportNode, SnapshotEntry } from '../shared/types';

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
  vertical?: boolean;
  expandable: boolean;
  childCount: number;
  diffStatus?: 'added' | 'modified' | 'removed';
  isLive: boolean;
  isPinned: boolean;
  canTogglePin: boolean;
  onTogglePin?: () => void;
  onExpand?: () => void;
  accent: NodePaletteColor;
};

type FlowGroupData = {
  item: ReportNode;
  childCount: number;
  kindLabel: string;
  depth: number;
  selected: boolean;
  isLive: boolean;
  isPinned: boolean;
  canTogglePin: boolean;
  onTogglePin?: () => void;
  accent: NodePaletteColor;
  onCollapse: () => void;
};

type FlowModuleNode = Node<FlowModuleData, 'module'>;
type FlowGroupNode = Node<FlowGroupData, 'groupBox'>;
type FlowNode = FlowModuleNode | FlowGroupNode;

const GROUP_HEADER_H = 44;
const GROUP_PAD = 22;
const USE_COMPOUND_CROSS_EDGES = true;

function hexToRgb(hex: string): string {
  const clean = hex.trim().replace(/^#/, '');
  if (!/^[0-9a-fA-F]{6}$/.test(clean)) return '15, 118, 110';
  const r = parseInt(clean.slice(0, 2), 16);
  const g = parseInt(clean.slice(2, 4), 16);
  const b = parseInt(clean.slice(4, 6), 16);
  return `${r}, ${g}, ${b}`;
}

function ModuleCardNode({ data }: NodeProps<FlowModuleNode>) {
  const n = data.item;
  const k = n.design_id;
  const statusCls = n.contract_origin === 'human_pinned' || n.status === 'pinned' ? 'pinned' : 'assumed';
  const lockCls = n.mutation_lock === 'frozen' ? 'frozen' : '';
  const sevCls = data.isSevere ? 'bad' : data.hasIssue ? 'warn' : '';
  const fallback = data.isLoose ? '未归属文件' : k;
  const sum = n.summary && n.summary.trim() ? n.summary.trim() : fallback;
  const muted = Boolean(data.externalMuted);
  const accentStroke = muted ? '#94a3b8' : data.isSevere ? '#dc2626' : data.accent.stroke;
  const borderCol = muted
    ? 'rgba(148, 163, 184, 0.34)'
    : data.isSevere
      ? 'rgba(239, 68, 68, 0.50)'
      : data.hasIssue
        ? 'rgba(245, 158, 11, 0.46)'
        : `${data.accent.stroke}48`;
  const wrapStyle = {
    '--stack-border': borderCol,
    '--card-ring': borderCol,
    '--accent-color': accentStroke,
    '--accent-rgb': hexToRgb(accentStroke),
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
        title={k}
      >
        <Handle
          type="target"
          position={data.vertical ? Position.Top : Position.Left}
          className={data.isLive && !muted ? 'rf-handle rf-handle-live' : 'rf-handle'}
          style={{ background: accentStroke }}
        />
        <div className="rf-card-top">
          <div className="rf-card-title-wrap">
            {data.isLive && data.canTogglePin && !muted && (
              <button
                type="button"
                className={data.isPinned ? 'rf-lock-btn pinned' : 'rf-lock-btn draft'}
                title={data.isPinned ? '已 Pin（点击解 Pin 以修改图协议）' : '未 Pin 草稿（点击 Pin 锁定）'}
                onClick={ev => {
                  ev.stopPropagation();
                  data.onTogglePin?.();
                }}
              >
                {data.isPinned ? '🔒' : '🔓'}
              </button>
            )}
            <span className="rf-card-dot" style={{ background: accentStroke }} />
            <span className="rf-card-title">{n.name || k}</span>
          </div>
          <div className="rf-card-actions">
            {data.isLive && data.canTogglePin && !data.isPinned && !muted && (
              <span className="rf-draft-pill">草稿</span>
            )}
            {data.diffStatus && (
              <span className={`rf-diff-pill ${data.diffStatus}`}>
                {data.diffStatus === 'added' ? '+新增' : data.diffStatus === 'removed' ? '-删除' : '~变更'}
              </span>
            )}
            {data.isSevere ? (
              <span className="rf-sev-pill bad">阻断</span>
            ) : (
              data.hasIssue && <span className="rf-sev-pill warn">告警</span>
            )}
            {data.expandable && !muted && (
              <button
                type="button"
                className="rf-expand-btn"
                style={{ color: accentStroke, borderColor: borderCol }}
                title="双击或点击展开内部结构"
                onClick={ev => {
                  ev.stopPropagation();
                  data.onExpand?.();
                }}
              >
                <svg width="10" height="10" viewBox="0 0 16 16" fill="none" aria-hidden="true">
                  <path d="M10 2H14V6M6 14H2V10M14 2L9.5 6.5M2 14L6.5 9.5" stroke="currentColor" strokeWidth="1.7" strokeLinecap="round" strokeLinejoin="round" />
                </svg>
                {data.childCount}
              </button>
            )}
          </div>
        </div>
        <div className="rf-card-summary">{sum}</div>
        <Handle
          type="source"
          position={data.vertical ? Position.Bottom : Position.Right}
          className={data.isLive && !muted ? 'rf-handle rf-handle-live' : 'rf-handle'}
          style={{ background: accentStroke }}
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
      className={['expanded-group', data.isPinned ? 'is-pinned' : 'is-draft', data.selected ? 'selected' : '']
        .filter(Boolean)
        .join(' ')}
      style={{ borderColor: `${data.accent.stroke}66` }}
      title={k}
    >
      <Handle
        type="target"
        position={Position.Left}
        className="rf-handle"
        style={{ background: data.accent.stroke }}
      />
      <div className="expanded-group-header">
        <div className="expanded-group-title">
          {data.isLive && data.canTogglePin && (
            <button
              type="button"
              className={data.isPinned ? 'rf-lock-btn pinned' : 'rf-lock-btn draft'}
              title={data.isPinned ? '已 Pin（点击解 Pin 以修改图协议）' : '未 Pin 草稿（点击 Pin 锁定）'}
              onClick={ev => {
                ev.stopPropagation();
                data.onTogglePin?.();
              }}
            >
              {data.isPinned ? '🔒' : '🔓'}
            </button>
          )}
          <span className="rf-card-dot" style={{ background: data.accent.stroke }} />
          <span>{n.name || k}</span>
          {data.isLive && data.canTogglePin && !data.isPinned && <span className="rf-draft-pill">草稿</span>}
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
          {data.depth > 1 ? '返回上一层 ↩' : '收起 ✕'}
        </button>
      </div>
      <Handle
        type="source"
        position={Position.Right}
        className="rf-handle"
        style={{ background: data.accent.stroke }}
      />
    </div>
  );
}

const nodeTypes = { module: ModuleCardNode, groupBox: ExpandedGroupNode };

function pointsToRoundedSvgPath(pts: Point[], radius = 12): string {
  if (pts.length === 0) return '';
  if (pts.length === 1) return `M ${pts[0].x} ${pts[0].y}`;
  if (pts.length === 2) return `M ${pts[0].x} ${pts[0].y} L ${pts[1].x} ${pts[1].y}`;
  const parts: string[] = [`M ${pts[0].x} ${pts[0].y}`];
  for (let i = 1; i < pts.length - 1; i++) {
    const prev = pts[i - 1];
    const curr = pts[i];
    const next = pts[i + 1];
    const v1x = curr.x - prev.x;
    const v1y = curr.y - prev.y;
    const v2x = next.x - curr.x;
    const v2y = next.y - curr.y;
    const len1 = Math.hypot(v1x, v1y);
    const len2 = Math.hypot(v2x, v2y);
    if (len1 < 1 || len2 < 1) {
      parts.push(`L ${curr.x} ${curr.y}`);
      continue;
    }
    const r = Math.min(radius, len1 / 2, len2 / 2);
    const p1x = curr.x - (v1x / len1) * r;
    const p1y = curr.y - (v1y / len1) * r;
    const p2x = curr.x + (v2x / len2) * r;
    const p2y = curr.y + (v2y / len2) * r;
    parts.push(`L ${p1x.toFixed(1)} ${p1y.toFixed(1)} Q ${curr.x} ${curr.y} ${p2x.toFixed(1)} ${p2y.toFixed(1)}`);
  }
  const last = pts[pts.length - 1];
  parts.push(`L ${last.x} ${last.y}`);
  return parts.join(' ');
}

function polylineMidpoint(pts: Point[]): Point {
  if (pts.length === 0) return { x: 0, y: 0 };
  if (pts.length === 1) return pts[0];
  let total = 0;
  const segs: number[] = [];
  for (let i = 0; i < pts.length - 1; i++) {
    const d = Math.hypot(pts[i + 1].x - pts[i].x, pts[i + 1].y - pts[i].y);
    segs.push(d);
    total += d;
  }
  if (total === 0) return pts[0];
  let target = total * 0.5;
  for (let i = 0; i < segs.length; i++) {
    if (target <= segs[i]) {
      const t = segs[i] === 0 ? 0 : target / segs[i];
      return {
        x: pts[i].x + (pts[i + 1].x - pts[i].x) * t,
        y: pts[i].y + (pts[i + 1].y - pts[i].y) * t,
      };
    }
    target -= segs[i];
  }
  return pts[pts.length - 1];
}

function deformOrthogonalPath(pts: Point[], dSrc: Point, dDst: Point): Point[] {
  if (
    Math.abs(dSrc.x) < 0.01 &&
    Math.abs(dSrc.y) < 0.01 &&
    Math.abs(dDst.x) < 0.01 &&
    Math.abs(dDst.y) < 0.01
  ) {
    return pts;
  }
  if (pts.length === 2) {
    const q0 = { x: pts[0].x + dSrc.x, y: pts[0].y + dSrc.y };
    const q1 = { x: pts[1].x + dDst.x, y: pts[1].y + dDst.y };
    const isH = Math.abs(pts[1].y - pts[0].y) <= Math.abs(pts[1].x - pts[0].x);
    if (isH) {
      if (Math.abs(q0.y - q1.y) < 0.5) return [q0, q1];
      const midX = (q0.x + q1.x) / 2;
      return [q0, { x: midX, y: q0.y }, { x: midX, y: q1.y }, q1];
    }
    if (Math.abs(q0.x - q1.x) < 0.5) return [q0, q1];
    const midY = (q0.y + q1.y) / 2;
    return [q0, { x: q0.x, y: midY }, { x: q1.x, y: midY }, q1];
  }

  const m = pts.length - 1;
  const isH: boolean[] = [];
  const rail: number[] = [];
  for (let s = 0; s < m; s++) {
    const horiz = Math.abs(pts[s + 1].y - pts[s].y) <= Math.abs(pts[s + 1].x - pts[s].x);
    isH.push(horiz);
    const w = m <= 1 ? 0.5 : s / (m - 1);
    rail.push(
      horiz
        ? pts[s].y + (1 - w) * dSrc.y + w * dDst.y
        : pts[s].x + (1 - w) * dSrc.x + w * dDst.x,
    );
  }

  const out: Point[] = [{ x: pts[0].x + dSrc.x, y: pts[0].y + dSrc.y }];
  for (let i = 1; i < pts.length - 1; i++) {
    out.push(isH[i - 1] ? { x: rail[i], y: rail[i - 1] } : { x: rail[i - 1], y: rail[i] });
  }
  out.push({ x: pts[pts.length - 1].x + dDst.x, y: pts[pts.length - 1].y + dDst.y });
  return out;
}

function CurvedEdge({
  id,
  sourceX,
  sourceY,
  targetX,
  targetY,
  sourcePosition,
  targetPosition,
  label,
  style,
  markerEnd,
  data,
}: EdgeProps) {
  const edgeData = data as
    | {
        elkPoints?: Point[];
        expectedSource?: Point;
        expectedTarget?: Point;
        flowing?: boolean;
      }
    | undefined;
  const elkPoints = edgeData?.elkPoints;
  const expSrc = edgeData?.expectedSource;
  const expDst = edgeData?.expectedTarget;
  const flowing = Boolean(edgeData?.flowing);
  const strokeColor = String(style?.stroke || '#0f766e');
  const baseStrokeW = Number(style?.strokeWidth || 2.2);

  let path: string;
  let labelX: number;
  let labelY: number;
  let pathLen = 0;

  if (elkPoints && elkPoints.length >= 2 && expSrc && expDst) {
    const dSrc = { x: sourceX - expSrc.x, y: sourceY - expSrc.y };
    const dDst = { x: targetX - expDst.x, y: targetY - expDst.y };
    const deformed = deformOrthogonalPath(elkPoints, dSrc, dDst);
    path = pointsToRoundedSvgPath(deformed, 12);
    const mid = polylineMidpoint(deformed);
    labelX = mid.x;
    labelY = mid.y;
    for (let i = 0; i < deformed.length - 1; i++) {
      pathLen += Math.hypot(deformed[i + 1].x - deformed[i].x, deformed[i + 1].y - deformed[i].y);
    }
  } else {
    const [smoothPath, lx, ly] = getSmoothStepPath({
      sourceX,
      sourceY,
      sourcePosition: sourcePosition ?? Position.Right,
      targetX,
      targetY,
      targetPosition: targetPosition ?? Position.Left,
      borderRadius: 12,
      offset: 24,
    });
    path = smoothPath;
    labelX = lx;
    labelY = ly;
    pathLen = Math.hypot(targetX - sourceX, targetY - sourceY);
  }

  const durSec = Math.max(1.0, Math.min(3.2, pathLen / 220));
  const chevronCount = Math.max(1, Math.min(6, Math.round(pathLen / 110)));

  return (
    <>
      {flowing && path && (
        <path
          d={path}
          fill="none"
          stroke={strokeColor}
          strokeOpacity={0.22}
          strokeWidth={baseStrokeW + 4.5}
          strokeLinecap="round"
          style={{ pointerEvents: 'none' }}
        />
      )}
      <BaseEdge id={id} path={path} style={style} markerEnd={markerEnd} />
      {flowing && path && (
        <g style={{ pointerEvents: 'none' }}>
          {Array.from({ length: chevronCount }, (_, cIdx) => {
            const beginSec = -(durSec * cIdx) / chevronCount;
            return (
              <g key={cIdx}>
                <path
                  d="M -4 -4 L 2 0 L -4 4"
                  fill="none"
                  stroke="#ffffff"
                  strokeWidth={2.8}
                  strokeLinecap="round"
                  strokeLinejoin="round"
                />
                <path
                  d="M -4 -4 L 2 0 L -4 4"
                  fill="none"
                  stroke={strokeColor}
                  strokeWidth={1.6}
                  strokeLinecap="round"
                  strokeLinejoin="round"
                />
                <animateMotion
                  dur={`${durSec.toFixed(2)}s`}
                  begin={`${beginSec.toFixed(2)}s`}
                  repeatCount="indefinite"
                  rotate="auto"
                  path={path}
                />
              </g>
            );
          })}
        </g>
      )}
      {label !== undefined && label !== null && String(label) !== '' && (
        <EdgeLabelRenderer>
          <div
            style={{
              position: 'absolute',
              transform: `translate(-50%, -50%) translate(${labelX}px,${labelY}px)`,
              background: 'rgba(255, 255, 255, 0.72)',
              backdropFilter: 'blur(10px)',
              WebkitBackdropFilter: 'blur(10px)',
              border: '1px solid rgba(255, 255, 255, 0.88)',
              boxShadow: '0 2px 8px rgba(15, 23, 42, 0.08)',
              borderRadius: 999,
              padding: '0 6px',
              fontSize: 10.5,
              fontWeight: 600,
              color: '#1e293b',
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
  opts?: {
    keyPrefix?: string;
    opacity?: number;
    zIndex?: number;
    muted?: boolean;
    diffKind?: 'added' | 'removed';
    elkPoints?: Point[];
    expectedSource?: Point;
    expectedTarget?: Point;
  },
): Edge {
  const isBad = !opts?.muted && severeEdge(e);
  const stroke =
    opts?.diffKind === 'removed'
      ? '#e11d48'
      : opts?.diffKind === 'added'
        ? '#059669'
        : isBad
          ? '#c53030'
          : strokeColor;
  const dashed =
    opts?.diffKind === 'removed' ||
    (!isBad && (e.modalities.may > 0 || e.modalities.unknown > 0) && e.modalities.must === 0);
  const baseW = isBad || opts?.diffKind ? 2.4 : opts?.muted ? 1.5 : 1.9;
  const opacity = opts?.opacity ?? 1;
  const label =
    opts?.diffKind === 'removed'
      ? '已移除'
      : opts?.diffKind === 'added'
        ? e.count > 1
          ? `+${e.count}`
          : '+新增'
        : e.count > 1
          ? String(e.count)
          : undefined;
  return {
    id: `${opts?.keyPrefix || 'edge'}_${idx}_${e.source}_${e.target}`,
    source: e.source,
    target: e.target,
    type: 'adhCurve',
    animated: false,
    zIndex: opts?.zIndex ?? 1,
    label,
    style: {
      stroke,
      strokeWidth: baseW,
      strokeDasharray: opts?.diffKind === 'removed' ? '6 4' : dashed ? '5 4' : undefined,
      opacity,
    },
    markerEnd: { type: MarkerType.ArrowClosed, color: stroke },
    data: {
      rawEdge: e,
      offset,
      baseStroke: stroke,
      baseWidth: baseW,
      baseOpacity: opacity,
      diffKind: opts?.diffKind,
      elkPoints: opts?.elkPoints,
      expectedSource: opts?.expectedSource,
      expectedTarget: opts?.expectedTarget,
    },
  };
}

function FlowBoard({
  model,
  canvasHost,
  isLive,
  focusStack,
  selectedNode,
  showInfra,
  showTests,
  diffOnly,
  query,
  layoutNonce,
  onSelectNode,
  onExpandNode,
  onCollapseExpanded,
  onClearSelection,
  onSelectEdge,
  onStageConnection,
  onTogglePinModule,
  onAutoLayout,
}: {
  model: ArchModel;
  canvasHost: HTMLElement;
  isLive: boolean;
  focusStack: string[];
  selectedNode: string | null;
  showInfra: boolean;
  showTests: boolean;
  diffOnly: boolean;
  query: string;
  layoutNonce: number;
  onSelectNode: (id: string) => void;
  onExpandNode: (item: ReportNode) => void;
  onCollapseExpanded: () => void;
  onClearSelection: () => void;
  onSelectEdge: (edge: ReportEdge) => void;
  onStageConnection: (src: string, dst: string) => void;
  onTogglePinModule: (n: ReportNode) => void;
  onAutoLayout: () => void;
}) {
  const [nodes, setNodes, onNodesChange] = useNodesState<FlowNode>([]);
  const [edges, setEdges, onEdgesChange] = useEdgesState<Edge>([]);
  const { fitView, fitBounds, setCenter, getZoom, getNodes, getEdges } = useReactFlow<FlowNode, Edge>();
  const rafRef = useRef<number | null>(null);
  const mountedRef = useRef(false);
  const onExpandRef = useRef(onExpandNode);
  const onCollapseRef = useRef(onCollapseExpanded);
  const onTogglePinRef = useRef(onTogglePinModule);
  onExpandRef.current = onExpandNode;
  onCollapseRef.current = onCollapseExpanded;
  onTogglePinRef.current = onTogglePinModule;
  const isNodePinned = (n: ReportNode): boolean =>
    n.status === 'pinned' || n.contract_origin === 'human_pinned';
  const canTogglePinNode = (n: ReportNode): boolean =>
    isLive &&
    !n.isSyntheticGroup &&
    !n.isFileSubmodule &&
    !model.isLooseFileNode(n);
  const focusKey = focusStack.join('/');

  const animateNodesTo = useCallback(
    (targetNodes: FlowNode[], animateLayout: boolean) => {
      if (rafRef.current !== null) {
        cancelAnimationFrame(rafRef.current);
        rafRef.current = null;
      }
      const prevNodes = getNodes();
      const prevById = new Map(prevNodes.map(n => [n.id, n]));
      const prevAbsPos = new Map<string, Point>();
      for (const n of prevNodes) {
        const parent = n.parentId ? prevById.get(n.parentId) : undefined;
        prevAbsPos.set(n.id, {
          x: n.position.x + (parent ? parent.position.x : 0),
          y: n.position.y + (parent ? parent.position.y : 0),
        });
      }
      const prevSize = new Map(
        prevNodes.map(n => [
          n.id,
          {
            width: typeof n.style?.width === 'number' ? n.style.width : CARD_W,
            height: typeof n.style?.height === 'number' ? n.style.height : CARD_H,
          },
        ]),
      );
      const hasShared = animateLayout && targetNodes.some(n => prevAbsPos.has(n.id));
      if (!hasShared) {
        setNodes(targetNodes);
        return;
      }

      const targetById = new Map(targetNodes.map(n => [n.id, n]));
      const startPos = new Map<string, Point>(
        targetNodes.map(n => {
          const prevAbs = prevAbsPos.get(n.id);
          if (!prevAbs) return [n.id, n.position];
          if (n.parentId) {
            const targetParent = targetById.get(n.parentId);
            const parentStart = targetParent ? prevAbsPos.get(targetParent.id) || targetParent.position : { x: 0, y: 0 };
            return [n.id, { x: prevAbs.x - parentStart.x, y: prevAbs.y - parentStart.y }];
          }
          return [n.id, prevAbs];
        }),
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
    const shouldAnimate = mountedRef.current;
    mountedRef.current = true;

    const expandedId = focusStack.length > 0 ? focusStack[focusStack.length - 1] : null;
    const parentId = focusStack.length > 1 ? focusStack[focusStack.length - 2] : null;
    const matchesQ = (n: ReportNode) => {
      if (!query) return true;
      const q = query.toLowerCase();
      return (
        n.design_id.toLowerCase().includes(q) ||
        (n.name || '').toLowerCase().includes(q) ||
        (n.summary || '').toLowerCase().includes(q)
      );
    };

    const parentMod = parentId ? model.allNodesMap.get(parentId) || null : null;
    const parentInternal = parentMod ? model.buildInternalModel(parentMod) : null;
    const useParentContext = Boolean(parentInternal && parentInternal.kind !== 'single' && parentInternal.items.length > 0);
    const rawPool = useParentContext ? parentInternal!.items : model.topNodes;
    const visibleNodes = rawPool.filter(
      n =>
        n.design_id === expandedId ||
        ((showTests || !model.isTestNode(n)) &&
          (showInfra ||
            n.module_role !== 'infrastructure' ||
            (model.problems.get(n.design_id) || []).length > 0)),
    );
    const visSet = new Set(visibleNodes.map(n => n.design_id));
    const baseEdges = useParentContext ? parentInternal!.edges : model.topEdges;
    const visEdges = baseEdges.filter(e => visSet.has(e.source) && visSet.has(e.target));

    const expandedMod =
      expandedId && visSet.has(expandedId)
        ? rawPool.find(n => n.design_id === expandedId) || model.allNodesMap.get(expandedId) || null
        : null;
    const internal = expandedMod ? model.buildInternalModel(expandedMod) : null;

    if (expandedMod && internal && internal.kind !== 'single' && internal.items.length > 0) {
      if (USE_COMPOUND_CROSS_EDGES) {
        const siblingOuterPeers = visibleNodes.filter(n => n.design_id !== expandedMod.design_id);
        const externalCandidates = useParentContext
          ? model
              .collectExternalContextNodes(expandedMod)
              .filter(
                n =>
                  !visSet.has(n.design_id) &&
                  (showTests || !model.isTestNode(n)) &&
                  (showInfra ||
                    n.module_role !== 'infrastructure' ||
                    (model.problems.get(n.design_id) || []).length > 0),
              )
          : [];
        const { crossEdges, coveredOuterPairs } = model.buildCrossBoundaryEdges(expandedMod, internal, [
          ...siblingOuterPeers,
          ...externalCandidates,
        ]);
        const connectedExternalIds = new Set<string>();
        for (const ce of crossEdges) {
          connectedExternalIds.add(ce.source);
          connectedExternalIds.add(ce.target);
        }
        const connectedExternal = externalCandidates.filter(n => connectedExternalIds.has(n.design_id));
        const outerPeers = [...siblingOuterPeers, ...connectedExternal];
        const layoutNodes = [...visibleNodes, ...connectedExternal];
        const outerOnlyEdges = visEdges.filter(e => {
          if (e.source !== expandedMod.design_id && e.target !== expandedMod.design_id) return true;
          return !coveredOuterPairs.has(`${e.source}->${e.target}`);
        });
        const compound = await layoutCompoundGraph(
          layoutNodes,
          expandedMod.design_id,
          internal.items,
          [...outerOnlyEdges, ...crossEdges, ...internal.edges],
          GROUP_HEADER_H,
          GROUP_PAD,
        );
        const outerColors = assignNodeColors(layoutNodes.map(n => n.design_id));
        const innerColors = assignNodeColors(internal.items.map(i => i.design_id));
        const expandedColor = colorForNode(expandedMod.design_id, outerColors);
        const groupPos = compound.outerCoords.get(expandedMod.design_id) || { x: 40, y: 40 };
        const { width: boxW, height: boxH } = compound.groupSize;

        const rfNodes: FlowNode[] = [
          {
            id: expandedMod.design_id,
            type: 'groupBox',
            position: groupPos,
            zIndex: 0,
            style: { width: boxW, height: boxH },
            data: {
              item: expandedMod,
              childCount: internal.items.length,
              kindLabel: internal.kind === 'files' ? '个文件' : '子模块',
              depth: focusStack.length,
              selected: selectedNode === expandedMod.design_id,
              isLive,
              isPinned: isNodePinned(expandedMod),
              canTogglePin: canTogglePinNode(expandedMod),
              onTogglePin: canTogglePinNode(expandedMod) ? () => onTogglePinRef.current(expandedMod) : undefined,
              accent: expandedColor,
              onCollapse: () => onCollapseRef.current(),
            },
          },
        ];

        const innerAbsMap = new Map<string, Point>();
        for (const child of internal.items) {
          const pos = compound.innerRelCoords.get(child.design_id) || {
            x: GROUP_PAD,
            y: GROUP_HEADER_H + GROUP_PAD,
          };
          innerAbsMap.set(child.design_id, { x: groupPos.x + pos.x, y: groupPos.y + pos.y });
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
              vertical: false,
              expandable: childExpandable,
              childCount: childExpandable ? childSub.items.length : 0,
              diffStatus: model.nodeDiffStatus.get(child.design_id),
              isLive,
              isPinned: isNodePinned(child),
              canTogglePin: canTogglePinNode(child),
              onTogglePin: canTogglePinNode(child) ? () => onTogglePinRef.current(child) : undefined,
              onExpand: childExpandable ? () => onExpandRef.current(child) : undefined,
              accent: colorForNode(child.design_id, innerColors),
            },
          });
        }

        for (const n of outerPeers) {
          const rel = [...visEdges, ...crossEdges].filter(e => e.source === n.design_id || e.target === n.design_id);
          const hits = model.problems.get(n.design_id) || [];
          const outerSub = model.buildInternalModel(n);
          const outerExpandable = outerSub.kind !== 'single' && outerSub.items.length > 0;
          rfNodes.push({
            id: n.design_id,
            type: 'module',
            position: compound.outerCoords.get(n.design_id) || { x: 40, y: 40 },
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
              childCount: outerExpandable ? outerSub.items.length : 0,
              diffStatus: model.nodeDiffStatus.get(n.design_id),
              isLive,
              isPinned: isNodePinned(n),
              canTogglePin: canTogglePinNode(n),
              onTogglePin: canTogglePinNode(n) ? () => onTogglePinRef.current(n) : undefined,
              accent: colorForNode(n.design_id, outerColors),
            },
          });
        }

        const zeroOffset: EdgeCurveOffset = { srcDy: 0, dstDy: 0, bow: 0 };
        const compoundAnchor = (id: string, side: 'source' | 'target'): Point | undefined => {
          const innerP = innerAbsMap.get(id);
          if (innerP) {
            return { x: innerP.x + (side === 'source' ? CARD_W + 4 : -4), y: innerP.y + CARD_H / 2 };
          }
          const outerP = compound.outerCoords.get(id);
          if (!outerP) return undefined;
          const sz = id === expandedMod.design_id ? compound.groupSize : { width: CARD_W, height: CARD_H };
          return { x: outerP.x + (side === 'source' ? sz.width + 4 : -4), y: outerP.y + sz.height / 2 };
        };

        const rfEdges: Edge[] = [
          ...outerOnlyEdges.map((e, i) =>
            buildEdge(e, i, zeroOffset, '#c6d0cc', {
              keyPrefix: 'ext',
              opacity: 0.3,
              zIndex: 1,
              muted: true,
              elkPoints: compound.edgePaths.get(`${e.source}->${e.target}`),
              expectedSource: compoundAnchor(e.source, 'source'),
              expectedTarget: compoundAnchor(e.target, 'target'),
            }),
          ),
          ...crossEdges.map((e, i) => {
            const innerId = innerAbsMap.has(e.source) ? e.source : e.target;
            return buildEdge(e, i, zeroOffset, colorForNode(innerId, innerColors).stroke, {
              keyPrefix: 'cross',
              opacity: 0.42,
              zIndex: 6,
              muted: false,
              elkPoints: compound.edgePaths.get(`${e.source}->${e.target}`),
              expectedSource: compoundAnchor(e.source, 'source'),
              expectedTarget: compoundAnchor(e.target, 'target'),
            });
          }),
          ...internal.edges.map((e, i) =>
            buildEdge(e, i, zeroOffset, colorForNode(e.source, innerColors).stroke, {
              keyPrefix: 'in',
              opacity: 1,
              zIndex: 10,
              elkPoints: compound.edgePaths.get(`${e.source}->${e.target}`),
              expectedSource: compoundAnchor(e.source, 'source'),
              expectedTarget: compoundAnchor(e.target, 'target'),
            }),
          ),
        ];

        animateNodesTo(rfNodes, shouldAnimate);
        setEdges(rfEdges);
        requestAnimationFrame(() =>
          void fitBounds(
            { x: groupPos.x, y: groupPos.y, width: boxW, height: boxH },
            { padding: 0.08, duration: 380 },
          ),
        );
        return;
      }

      const rect = canvasHost.getBoundingClientRect();
      const targetRatio =
        rect.width > 0 && rect.height > 0
          ? Math.max(0.85, Math.min(2.4, (rect.width - 24) / Math.max(240, rect.height - 24)))
          : 1.75;
      const innerLayout = await layoutAdaptiveGraph(internal.items, internal.edges, targetRatio, GROUP_HEADER_H);
      const innerCoords = innerLayout.coords;
      let minX = Infinity;
      let minY = Infinity;
      let maxX = -Infinity;
      let maxY = -Infinity;
      for (const item of internal.items) {
        const p = innerCoords.get(item.design_id) || { x: 0, y: 0 };
        minX = Math.min(minX, p.x);
        minY = Math.min(minY, p.y);
        maxX = Math.max(maxX, p.x + CARD_W);
        maxY = Math.max(maxY, p.y + CARD_H);
      }
      for (const pts of innerLayout.edgePaths.values()) {
        for (const p of pts) {
          minX = Math.min(minX, p.x);
          minY = Math.min(minY, p.y);
          maxX = Math.max(maxX, p.x + 12);
          maxY = Math.max(maxY, p.y + 12);
        }
      }
      const boxW = Math.max(CARD_W + 120, maxX - minX + GROUP_PAD * 2);
      const boxH = Math.max(CARD_H + GROUP_HEADER_H + 60, maxY - minY + GROUP_HEADER_H + GROUP_PAD * 2);

      const sizeOverrides = new Map([[expandedMod.design_id, { width: boxW, height: boxH }]]);
      const outerLayout = await layoutFlatGraph(visibleNodes, visEdges, 'RIGHT', sizeOverrides);
      const outerCoords = outerLayout.coords;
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
          depth: focusStack.length,
          selected: selectedNode === expandedMod.design_id,
          isLive,
          isPinned: isNodePinned(expandedMod),
          canTogglePin: canTogglePinNode(expandedMod),
          onTogglePin: canTogglePinNode(expandedMod) ? () => onTogglePinRef.current(expandedMod) : undefined,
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
            vertical: innerLayout.direction === 'DOWN',
            expandable: childExpandable,
            childCount: childExpandable ? childSub.items.length : 0,
            diffStatus: model.nodeDiffStatus.get(child.design_id),
            isLive,
            isPinned: isNodePinned(child),
            canTogglePin: canTogglePinNode(child),
            onTogglePin: canTogglePinNode(child) ? () => onTogglePinRef.current(child) : undefined,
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
            childCount: outerExpandable ? outerSub.items.length : 0,
            diffStatus: model.nodeDiffStatus.get(n.design_id),
            isLive,
            isPinned: isNodePinned(n),
            canTogglePin: canTogglePinNode(n),
            onTogglePin: canTogglePinNode(n) ? () => onTogglePinRef.current(n) : undefined,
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
      const innerShiftX = groupPos.x - minX + GROUP_PAD;
      const innerShiftY = groupPos.y - minY + GROUP_HEADER_H + GROUP_PAD;
      const anchorFor = (
        posMap: Map<string, Point>,
        id: string,
        side: 'source' | 'target',
        vertical: boolean,
        sizes?: Map<string, { width: number; height: number }>,
        dx = 0,
        dy = 0,
      ): Point | undefined => {
        const p = posMap.get(id);
        if (!p) return undefined;
        const sz = sizes?.get(id) ?? { width: CARD_W, height: CARD_H };
        if (vertical) {
          return {
            x: p.x + dx + sz.width / 2,
            y: p.y + dy + (side === 'source' ? sz.height + 4 : -4),
          };
        }
        return {
          x: p.x + dx + (side === 'source' ? sz.width + 4 : -4),
          y: p.y + dy + sz.height / 2,
        };
      };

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
              elkPoints: outerLayout.edgePaths.get(`${e.source}->${e.target}`),
              expectedSource: anchorFor(outerCoords, e.source, 'source', false, sizeOverrides),
              expectedTarget: anchorFor(outerCoords, e.target, 'target', false, sizeOverrides),
            },
          );
        }),
        ...internal.edges.map((e, i) => {
          const rawPts = innerLayout.edgePaths.get(`${e.source}->${e.target}`);
          const shiftedPts = rawPts?.map(p => ({ x: p.x + innerShiftX, y: p.y + innerShiftY }));
          const innerVert = innerLayout.direction === 'DOWN';
          return buildEdge(
            e,
            i,
            innerOffsets.get(String(i)) || { srcDy: 0, dstDy: 0, bow: 0 },
            colorForNode(e.source, innerColors).stroke,
            {
              keyPrefix: 'in',
              opacity: 1,
              zIndex: 10,
              elkPoints: shiftedPts,
              expectedSource: anchorFor(innerPosMap, e.source, 'source', innerVert, undefined, groupPos.x, groupPos.y),
              expectedTarget: anchorFor(innerPosMap, e.target, 'target', innerVert, undefined, groupPos.x, groupPos.y),
            },
          );
        }),
      ];

      animateNodesTo(rfNodes, shouldAnimate);
      setEdges(rfEdges);
      requestAnimationFrame(() =>
        void fitBounds(
          { x: groupPos.x, y: groupPos.y, width: boxW, height: boxH },
          { padding: 0.04, duration: 380 },
        ),
      );
      return;
    }

    const flatEdges =
      !useParentContext && model.hasDelta
        ? [...visEdges, ...model.removedPhantomEdges.filter(e => visSet.has(e.source) && visSet.has(e.target))]
        : visEdges;
    const layout = await layoutFlatGraph(visibleNodes, flatEdges, 'RIGHT');
    const coords = layout.coords;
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
          childCount: expandable ? sub.items.length : 0,
          diffStatus: model.nodeDiffStatus.get(n.design_id),
          isLive,
          isPinned: isNodePinned(n),
          canTogglePin: canTogglePinNode(n),
          onTogglePin: canTogglePinNode(n) ? () => onTogglePinRef.current(n) : undefined,
          onExpand: expandable ? () => onExpandRef.current(n) : undefined,
          accent: colorForNode(n.design_id, colorMap),
        },
      };
    });
    const edgeOffsets = computeEdgeCurveOffsets(
      flatEdges.map((e, i) => ({ key: String(i), source: e.source, target: e.target })),
      coords,
    );
    const flatAnchor = (id: string, side: 'source' | 'target'): Point | undefined => {
      const p = coords.get(id);
      if (!p) return undefined;
      return { x: p.x + (side === 'source' ? CARD_W + 4 : -4), y: p.y + CARD_H / 2 };
    };
    animateNodesTo(rfNodes, shouldAnimate);
    setEdges(
      flatEdges.map((e, i) => {
        const pairKey = `${e.source}->${e.target}`;
        const isPhantomRemoved = !useParentContext && i >= visEdges.length;
        const diffKind = isPhantomRemoved
          ? 'removed'
          : model.addedEdgeKeys.has(pairKey)
            ? 'added'
            : undefined;
        return buildEdge(
          e,
          i,
          edgeOffsets.get(String(i)) || { srcDy: 0, dstDy: 0, bow: 0 },
          colorForNode(e.source, colorMap).stroke,
          {
            keyPrefix: isPhantomRemoved ? 'rem' : 'edge',
            diffKind,
            elkPoints: layout.edgePaths.get(pairKey),
            expectedSource: flatAnchor(e.source, 'source'),
            expectedTarget: flatAnchor(e.target, 'target'),
          },
        );
      }),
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
        maxX = Math.max(maxX, p.x + CARD_W);
        maxY = Math.max(maxY, p.y + CARD_H);
      }
      for (const pts of layout.edgePaths.values()) {
        for (const p of pts) {
          minX = Math.min(minX, p.x);
          minY = Math.min(minY, p.y);
          maxX = Math.max(maxX, p.x);
          maxY = Math.max(maxY, p.y);
        }
      }
      requestAnimationFrame(() =>
        void fitBounds(
          { x: minX, y: minY, width: maxX - minX, height: maxY - minY },
          { padding: 0.1, duration: 340 },
        ),
      );
    } else {
      requestAnimationFrame(() => void fitView({ duration: 340, padding: 0.12 }));
    }
  }, [model, focusKey, showInfra, showTests, layoutNonce, animateNodesTo, setEdges, fitView, fitBounds]);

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
        const queryDim = Boolean(query) ? !matchesQ(nd.data.item) : false;
        const diffDim = diffOnly && model.hasDelta && !model.diffOneHopIds.has(model.rootOf(nid));
        const nextDim = queryDim || diffDim;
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
        const d = ed.data as { baseWidth?: number; baseOpacity?: number; diffKind?: 'added' | 'removed' } | undefined;
        const baseW = d?.baseWidth || 1.9;
        const baseOpacity = d?.baseOpacity ?? 1;
        const isOut = Boolean(selectedNode) && ed.source === selectedNode;
        const isIn = Boolean(selectedNode) && ed.target === selectedNode;
        const diffHidden = diffOnly && model.hasDelta && !d?.diffKind && !isOut && !isIn;
        const opacity = selectedNode
          ? isOut || isIn
            ? 1
            : Math.min(baseOpacity, 0.16)
          : diffHidden
            ? Math.min(baseOpacity, 0.15)
            : baseOpacity;
        const strokeWidth = isOut ? baseW + 1.0 : isIn ? baseW + 0.6 : baseW;
        return {
          ...ed,
          animated: false,
          data: { ...ed.data, flowing: isOut || isIn },
          style: { ...ed.style, opacity, strokeWidth },
        };
      }),
    );
  }, [selectedNode, query, diffOnly, model, setNodes, setEdges, getEdges]);

  const centerOnNode = useCallback(
    (nodeId: string) => {
      const all = getNodes();
      const target = all.find(n => n.id === nodeId || n.id === 'exp:' + nodeId);
      if (!target) return;
      const byId = new Map(all.map(n => [n.id, n]));
      let absX = target.position.x;
      let absY = target.position.y;
      let curParent = target.parentId ? byId.get(target.parentId) : undefined;
      while (curParent) {
        absX += curParent.position.x;
        absY += curParent.position.y;
        curParent = curParent.parentId ? byId.get(curParent.parentId) : undefined;
      }
      const w = target.measured?.width ?? (typeof target.style?.width === 'number' ? target.style.width : CARD_W);
      const h = target.measured?.height ?? (typeof target.style?.height === 'number' ? target.style.height : CARD_H);
      void setCenter(absX + w / 2, absY + h / 2, { zoom: Math.max(getZoom(), 0.9), duration: 320 });
    },
    [getNodes, getZoom, setCenter],
  );

  useEffect(() => {
    if (!selectedNode) return;
    const expandedId = focusStack.length > 0 ? focusStack[focusStack.length - 1] : null;
    if (selectedNode === expandedId) return;
    const id = requestAnimationFrame(() => centerOnNode(selectedNode));
    return () => cancelAnimationFrame(id);
  }, [selectedNode, focusStack, centerOnNode]);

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
        centerOnNode(node.id);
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
        if (focusStack.length > 0) {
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
      <Background gap={24} size={1.2} color="rgba(100, 116, 139, 0.24)" />
      <MiniMap
        position="bottom-left"
        pannable
        zoomable
        maskColor="rgba(226, 232, 240, 0.34)"
        style={{ width: 132, height: 84 }}
        nodeColor={n => {
          const d = n.data as FlowModuleData | FlowGroupData | undefined;
          if (!d) return '#1f6f5b';
          if ('externalMuted' in d && d.externalMuted) return '#b9c4c0';
          return d.accent?.stroke || '#1f6f5b';
        }}
      />
      <Controls position="top-right" showInteractive={false}>
        <ControlButton
          id="auto-layout-btn"
          onClick={onAutoLayout}
          title="自动排布"
          aria-label="自动排布"
          className="rf-auto-layout-btn"
        >
          A
        </ControlButton>
      </Controls>
    </ReactFlow>
  );
}

function bootstrap() {
  const root = document.getElementById('root');
  if (!root) return;
  const initialPayload = readPayload();
  const host = ensureHost(initialPayload);
  const initialModel = buildArchModel(initialPayload);
  const isLive = host.capabilities?.mode === 'live';

  let rerenderCanvas: (() => void) | null = null;
  let relayoutCanvas: (() => void) | null = null;
  let runLiveMutation: ((ops: GraphOp[], msg: string) => Promise<void>) | null = null;
  let runCompareSnapshot: ((snap: SnapshotEntry | null) => Promise<void>) | null = null;
  let runRefreshPayload: (() => Promise<void>) | null = null;

  const { state, refs, renderChrome, updateData, showToast } = mountWorkbenchShell(
    root,
    '交互式架构图',
    '单击选中查看详情 · 双击原地动画展开模块（外部变灰） · 点空白或按 Esc 收起 · 拖拽自由调整',
    initialPayload,
    initialModel,
    host,
    () => rerenderCanvas && rerenderCanvas(),
    () => relayoutCanvas && relayoutCanvas(),
    {
      onLiveMutation: async (ops, msg) => {
        if (runLiveMutation) await runLiveMutation(ops, msg);
      },
      onCompareSnapshot: async snap => {
        if (runCompareSnapshot) await runCompareSnapshot(snap);
      },
      onRestoreSnapshot: async () => {
        if (runRefreshPayload) await runRefreshPayload();
      },
      onProjectSwitched: async () => {
        if (runRefreshPayload) await runRefreshPayload();
      },
    },
  );

  function App() {
    const [model, setModel] = useState<ArchModel>(initialModel);
    const [, setTick] = useState(0);
    const [layoutNonce, setLayoutNonce] = useState(0);
    const [pendingConn, setPendingConn] = useState<{ source: string; target: string } | null>(null);
    const [connRationale, setConnRationale] = useState('');
    const mutationBusyRef = useRef(false);
    const initialSnapKey = `${initialModel.report.baseline_ref || ''}|${initialModel.report.snapshot_identity || ''}`;
    const lastSnapKeyRef = useRef<string | null>(null);

    const refreshLivePayload = useCallback(async (base?: string) => {
      const fresh = await host.getPayload(base);
      const nextModel = buildArchModel(fresh);
      updateViewerApiPayload(fresh);
      updateData(fresh, nextModel);
      setModel(nextModel);
    }, []);

    const applyLiveMutation = useCallback(
      async (ops: GraphOp[], successMsg: string) => {
        if (!isLive) return;
        mutationBusyRef.current = true;
        try {
          await host.commitDelta(ops);
          await refreshLivePayload();
          showToast(successMsg, 'ok');
        } catch (err) {
          const msg = err instanceof Error ? err.message : String(err);
          showToast(`操作失败: ${msg}`, 'bad');
        } finally {
          mutationBusyRef.current = false;
        }
      },
      [refreshLivePayload],
    );

    useEffect(() => {
      rerenderCanvas = () => setTick(t => t + 1);
      relayoutCanvas = () => setLayoutNonce(n => n + 1);
      runLiveMutation = applyLiveMutation;
      runCompareSnapshot = async snap => {
        await refreshLivePayload(snap ? snap.oid : undefined);
      };
      runRefreshPayload = async () => {
        await refreshLivePayload();
      };
      return () => {
        rerenderCanvas = null;
        relayoutCanvas = null;
        runLiveMutation = null;
        runCompareSnapshot = null;
        runRefreshPayload = null;
      };
    }, [applyLiveMutation, refreshLivePayload]);

    useEffect(() => {
      if (!isLive || !host.capabilities?.can_subscribe) return;
      return host.subscribe(snap => {
        const key = `${snap.branch || ''}|${snap.tree || ''}|${snap.contract_version || ''}`;
        if (lastSnapKeyRef.current === null) {
          lastSnapKeyRef.current = key;
          const prefix = `${snap.branch || ''}|${snap.tree || ''}`;
          if (prefix === initialSnapKey) return;
        }
        if (key === lastSnapKeyRef.current || mutationBusyRef.current) return;
        lastSnapKeyRef.current = key;
        void refreshLivePayload()
          .then(() => showToast('检测到工作区更新，已自动刷新', 'info'))
          .catch(() => {});
      });
    }, [initialSnapKey, refreshLivePayload]);

    useEffect(() => {
      const onKey = (ev: KeyboardEvent) => {
        if (ev.key === 'Escape' && state.focusStack.length > 0) {
          state.focusStack = state.focusStack.slice(0, -1);
          state.selectedNode = state.focusStack.length ? state.focusStack[state.focusStack.length - 1] : null;
          state.selectedEdge = null;
          renderChrome();
          setTick(t => t + 1);
        }
      };
      window.addEventListener('keydown', onKey);
      return () => window.removeEventListener('keydown', onKey);
    }, []);

    const applyConnectionOp = (kind: 'depends_on' | 'forbidden_dependency') => {
      if (!pendingConn) return;
      const op: GraphOp =
        kind === 'forbidden_dependency'
          ? { op: 'forbid_edge', source: pendingConn.source, target: pendingConn.target, rationale: connRationale.trim() }
          : { op: 'add_edge', source: pendingConn.source, target: pendingConn.target, kind: 'depends_on' };
      const msg =
        kind === 'forbidden_dependency'
          ? `已禁止依赖 ${pendingConn.source} → ${pendingConn.target}`
          : `已允许依赖 ${pendingConn.source} → ${pendingConn.target}`;
      setPendingConn(null);
      setConnRationale('');
      if (isLive) {
        void applyLiveMutation([op], msg);
      } else {
        host.stageOp(op);
        state.tab = 'delta';
        state.rightOpen = true;
        renderChrome();
      }
    };

    return (
      <>
        <ReactFlowProvider>
          <FlowBoard
            model={model}
            canvasHost={refs.canvasHost}
            isLive={isLive}
            focusStack={[...state.focusStack]}
            selectedNode={state.selectedNode}
            showInfra={state.showInfra}
            showTests={state.showTests}
            diffOnly={state.diffOnly}
            query={state.query}
            layoutNonce={layoutNonce}
            onAutoLayout={() => setLayoutNonce(n => n + 1)}
            onTogglePinModule={item => {
              const pinned = item.status === 'pinned' || item.contract_origin === 'human_pinned';
              if (pinned) {
                void applyLiveMutation(
                  [{ op: 'unpin', design_id: item.design_id, actor: 'local reviewer' }],
                  `已解 Pin ${item.name || item.design_id}`,
                );
              } else {
                void applyLiveMutation(
                  [{ op: 'pin', design_id: item.design_id, actor: 'local reviewer' }],
                  `已 Pin ${item.name || item.design_id}`,
                );
              }
            }}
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
              state.focusStack = model.focusPathFor(item.design_id);
              state.selectedNode = item.design_id;
              state.selectedEdge = null;
              renderChrome();
              setTick(t => t + 1);
            }}
            onCollapseExpanded={() => {
              state.focusStack = state.focusStack.slice(0, -1);
              state.selectedNode = state.focusStack.length ? state.focusStack[state.focusStack.length - 1] : null;
              state.selectedEdge = null;
              renderChrome();
              setTick(t => t + 1);
            }}
            onClearSelection={() => {
              state.selectedNode = null;
              state.selectedEdge = null;
              state.rightOpen = false;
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
              setPendingConn({ source: src, target: dst });
              setConnRationale('');
            }}
          />
        </ReactFlowProvider>
        {pendingConn && (
          <div className="connect-bar" role="dialog" aria-label="连线契约操作">
            <span>
              连线: <strong>{pendingConn.source}</strong> → <strong>{pendingConn.target}</strong>
            </span>
            <input
              type="text"
              value={connRationale}
              placeholder="禁止原因（可选）"
              onChange={ev => setConnRationale(ev.target.value)}
            />
            <button type="button" className="primary" onClick={() => applyConnectionOp('depends_on')}>
              允许依赖
            </button>
            <button type="button" className="danger" onClick={() => applyConnectionOp('forbidden_dependency')}>
              禁止依赖
            </button>
            <button type="button" onClick={() => setPendingConn(null)}>
              取消
            </button>
          </div>
        )}
      </>
    );
  }

  createRoot(refs.canvasHost).render(<App />);
}

bootstrap();
