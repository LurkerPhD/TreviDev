import ELK from 'elkjs/lib/elk.bundled.js';
import type { ReportEdge, ReportNode } from './types';

const elk = new ELK();

export const CARD_W = 224;
export const CARD_H = 84;

export interface Point {
  x: number;
  y: number;
}

export interface LayoutResult {
  coords: Map<string, Point>;
  edgePaths: Map<string, Point[]>;
  direction: 'RIGHT' | 'DOWN';
}

function collapseCollinear(raw: Point[]): Point[] {
  const dedup: Point[] = [];
  for (const p of raw) {
    const prev = dedup[dedup.length - 1];
    if (!prev || prev.x !== p.x || prev.y !== p.y) dedup.push(p);
  }
  const out: Point[] = [];
  for (const p of dedup) {
    while (out.length >= 2) {
      const a = out[out.length - 2];
      const b = out[out.length - 1];
      if ((a.x === b.x && b.x === p.x) || (a.y === b.y && b.y === p.y)) {
        out.pop();
      } else {
        break;
      }
    }
    out.push(p);
  }
  return out;
}

export async function layoutFlatGraph(
  nodes: ReportNode[],
  edges: ReportEdge[],
  direction: 'RIGHT' | 'DOWN' = 'RIGHT',
  sizeOverrides?: Map<string, { width: number; height: number }>,
  options?: { aspectRatio?: number },
): Promise<LayoutResult> {
  const idSet = new Set(nodes.map(n => n.design_id));
  const elkNodes = nodes
    .slice()
    .sort((a, b) => a.design_id.localeCompare(b.design_id))
    .map(n => {
      const ov = sizeOverrides?.get(n.design_id);
      return { id: n.design_id, width: ov?.width ?? CARD_W, height: ov?.height ?? CARD_H };
    });
  const seenPairs = new Set<string>();
  const elkEdges: Array<{ id: string; sources: string[]; targets: string[] }> = [];
  for (const e of edges) {
    if (!idSet.has(e.source) || !idSet.has(e.target) || e.source === e.target) continue;
    const key = `${e.source}->${e.target}`;
    if (seenPairs.has(key)) continue;
    seenPairs.add(key);
    elkEdges.push({ id: key, sources: [e.source], targets: [e.target] });
  }

  const layoutOptions: Record<string, string> = {
    'elk.algorithm': 'layered',
    'elk.direction': direction,
    'elk.edgeRouting': 'ORTHOGONAL',
    'elk.spacing.nodeNode': '36',
    'elk.layered.spacing.nodeNodeBetweenLayers': '84',
    'elk.spacing.edgeNode': '20',
    'elk.spacing.edgeEdge': '14',
    'elk.layered.spacing.edgeNodeBetweenLayers': '22',
    'elk.layered.spacing.edgeEdgeBetweenLayers': '14',
    'elk.layered.crossingMinimization.strategy': 'LAYER_SWEEP',
    'elk.layered.nodePlacement.strategy': 'NETWORK_SIMPLEX',
  };
  if (options?.aspectRatio !== undefined) {
    layoutOptions['elk.separateConnectedComponents'] = 'true';
    layoutOptions['elk.aspectRatio'] = String(options.aspectRatio);
  }

  const res = await elk.layout({
    id: 'root',
    layoutOptions,
    children: elkNodes,
    edges: elkEdges,
  });

  const coords = new Map<string, Point>();
  for (const child of res.children || []) {
    coords.set(child.id, {
      x: Math.round((child.x || 0) + 32),
      y: Math.round((child.y || 0) + 32),
    });
  }

  const edgePaths = new Map<string, Point[]>();
  const routedEdges = (res.edges || []) as Array<{
    id: string;
    sections?: Array<{ startPoint: Point; endPoint: Point; bendPoints?: Point[] }>;
  }>;
  for (const edge of routedEdges) {
    const sec = edge.sections?.[0];
    if (!sec) continue;
    const rawPts = [sec.startPoint, ...(sec.bendPoints || []), sec.endPoint].map(p => ({
      x: Math.round(p.x + 32),
      y: Math.round(p.y + 32),
    }));
    const pts = collapseCollinear(rawPts);
    if (pts.length >= 2) {
      edgePaths.set(edge.id, pts);
    }
  }

  return { coords, edgePaths, direction };
}

export async function layoutAdaptiveGraph(
  nodes: ReportNode[],
  edges: ReportEdge[],
  targetRatio: number,
  extraHeight = 0,
): Promise<LayoutResult> {
  const idSet = new Set(nodes.map(n => n.design_id));
  const validEdges = edges.filter(e => idSet.has(e.source) && idSet.has(e.target) && e.source !== e.target);

  if (validEdges.length === 0 && nodes.length > 1) {
    const sorted = nodes.slice().sort((a, b) => a.design_id.localeCompare(b.design_id));
    const gap = 36;
    let bestCols = 1;
    let bestDist = Infinity;
    for (let cols = 1; cols <= sorted.length; cols++) {
      const rows = Math.ceil(sorted.length / cols);
      const w = cols * CARD_W + (cols - 1) * gap + 44;
      const h = rows * CARD_H + (rows - 1) * gap + 44 + extraHeight;
      const ratio = w / Math.max(1, h);
      const dist = Math.max(ratio / targetRatio, targetRatio / ratio);
      if (dist < bestDist) {
        bestDist = dist;
        bestCols = cols;
      }
    }
    const coords = new Map<string, Point>();
    sorted.forEach((n, idx) => {
      const col = idx % bestCols;
      const row = Math.floor(idx / bestCols);
      coords.set(n.design_id, {
        x: 32 + col * (CARD_W + gap),
        y: 32 + row * (CARD_H + gap),
      });
    });
    return { coords, edgePaths: new Map(), direction: 'RIGHT' };
  }

  const distortionOf = (layout: LayoutResult): number => {
    let minX = Infinity;
    let minY = Infinity;
    let maxX = -Infinity;
    let maxY = -Infinity;
    for (const p of layout.coords.values()) {
      minX = Math.min(minX, p.x);
      minY = Math.min(minY, p.y);
      maxX = Math.max(maxX, p.x + CARD_W);
      maxY = Math.max(maxY, p.y + CARD_H);
    }
    for (const pts of layout.edgePaths.values()) {
      for (const pt of pts) {
        minX = Math.min(minX, pt.x);
        minY = Math.min(minY, pt.y);
        maxX = Math.max(maxX, pt.x);
        maxY = Math.max(maxY, pt.y);
      }
    }
    if (!Number.isFinite(minX)) return 1;
    const w = maxX - minX + 44;
    const h = maxY - minY + 44 + extraHeight;
    const ratio = w / Math.max(1, h);
    return Math.max(ratio / targetRatio, targetRatio / ratio);
  };

  const right = await layoutFlatGraph(nodes, edges, 'RIGHT', undefined, { aspectRatio: targetRatio });
  const rightDist = distortionOf(right);
  if (rightDist <= 1.5) return right;

  const down = await layoutFlatGraph(nodes, edges, 'DOWN', undefined, { aspectRatio: targetRatio });
  return distortionOf(down) < rightDist ? down : right;
}

export interface EdgeCurveOffset {
  srcDy: number;
  dstDy: number;
  bow: number;
}

export function computeEdgeCurveOffsets(
  edges: Array<{ key: string; source: string; target: string }>,
  coords: Map<string, Point>,
): Map<string, EdgeCurveOffset> {
  const outByNode = new Map<string, Array<{ key: string; otherY: number }>>();
  const inByNode = new Map<string, Array<{ key: string; otherY: number }>>();
  const pairSet = new Set(edges.map(e => `${e.source}->${e.target}`));

  for (const e of edges) {
    const sy = coords.get(e.source)?.y ?? 0;
    const ty = coords.get(e.target)?.y ?? 0;
    const outArr = outByNode.get(e.source) || [];
    outArr.push({ key: e.key, otherY: ty });
    outByNode.set(e.source, outArr);

    const inArr = inByNode.get(e.target) || [];
    inArr.push({ key: e.key, otherY: sy });
    inByNode.set(e.target, inArr);
  }

  const spread = (arr: Array<{ key: string; otherY: number }>): Map<string, number> => {
    const m = new Map<string, number>();
    arr.sort((a, b) => a.otherY - b.otherY || a.key.localeCompare(b.key));
    const n = arr.length;
    arr.forEach((item, idx) => {
      const frac = n <= 1 ? 0 : idx / (n - 1) - 0.5;
      m.set(item.key, Math.round(frac * Math.min(42, (n - 1) * 11)));
    });
    return m;
  };

  const srcOffsets = new Map<string, number>();
  const dstOffsets = new Map<string, number>();
  for (const arr of outByNode.values()) {
    for (const [k, v] of spread(arr)) srcOffsets.set(k, v);
  }
  for (const arr of inByNode.values()) {
    for (const [k, v] of spread(arr)) dstOffsets.set(k, v);
  }

  const out = new Map<string, EdgeCurveOffset>();
  for (const e of edges) {
    const bidir = pairSet.has(`${e.target}->${e.source}`);
    const sx = coords.get(e.source)?.x ?? 0;
    const tx = coords.get(e.target)?.x ?? 0;
    let bow = 0;
    if (bidir) bow = e.source < e.target ? -38 : 38;
    else if (tx < sx) bow = 74;
    out.set(e.key, {
      srcDy: srcOffsets.get(e.key) ?? 0,
      dstDy: dstOffsets.get(e.key) ?? 0,
      bow,
    });
  }
  return out;
}
