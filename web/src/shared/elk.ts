import ELK from 'elkjs/lib/elk.bundled.js';
import type { ReportEdge, ReportNode } from './types';

const elk = new ELK();

export const CARD_W = 264;
export const CARD_H = 122;

export async function layoutFlatGraph(
  nodes: ReportNode[],
  edges: ReportEdge[],
  direction: 'RIGHT' | 'DOWN' = 'RIGHT',
  sizeOverrides?: Map<string, { width: number; height: number }>,
): Promise<Map<string, { x: number; y: number }>> {
  const idSet = new Set(nodes.map(n => n.design_id));
  const elkNodes = nodes
    .slice()
    .sort((a, b) => a.design_id.localeCompare(b.design_id))
    .map(n => {
      const ov = sizeOverrides?.get(n.design_id);
      return { id: n.design_id, width: ov?.width ?? CARD_W, height: ov?.height ?? CARD_H };
    });
  const elkEdges = edges
    .filter(e => idSet.has(e.source) && idSet.has(e.target) && e.source !== e.target)
    .map((e, idx) => ({
      id: `e_${idx}_${e.source}_${e.target}`,
      sources: [e.source],
      targets: [e.target],
    }));

  const res = await elk.layout({
    id: 'root',
    layoutOptions: {
      'elk.algorithm': 'layered',
      'elk.direction': direction,
      'elk.edgeRouting': 'ORTHOGONAL',
      'elk.spacing.nodeNode': '42',
      'elk.layered.spacing.nodeNodeBetweenLayers': '86',
      'elk.layered.crossingMinimization.strategy': 'LAYER_SWEEP',
      'elk.layered.nodePlacement.strategy': 'NETWORK_SIMPLEX',
    },
    children: elkNodes,
    edges: elkEdges,
  });

  const coords = new Map<string, { x: number; y: number }>();
  for (const child of res.children || []) {
    coords.set(child.id, {
      x: Math.round((child.x || 0) + 32),
      y: Math.round((child.y || 0) + 32),
    });
  }
  return coords;
}

export interface EdgeCurveOffset {
  srcDy: number;
  dstDy: number;
  bow: number;
}

export function computeEdgeCurveOffsets(
  edges: Array<{ key: string; source: string; target: string }>,
  coords: Map<string, { x: number; y: number }>,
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
      m.set(item.key, Math.round(frac * Math.min(60, (n - 1) * 14)));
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
