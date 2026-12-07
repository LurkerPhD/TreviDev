export interface NodePaletteColor {
  stroke: string;
  soft: string;
  border: string;
}

export const NODE_PALETTE: readonly NodePaletteColor[] = [
  { stroke: '#0f766e', soft: '#effaf8', border: '#5eead4' }, // teal
  { stroke: '#2563eb', soft: '#eff6ff', border: '#93c5fd' }, // royal blue
  { stroke: '#7c3aed', soft: '#f5f3ff', border: '#c4b5fd' }, // violet
  { stroke: '#d97706', soft: '#fffbeb', border: '#fcd34d' }, // burnt amber
  { stroke: '#0891b2', soft: '#ecfeff', border: '#67e8f9' }, // sky cyan
  { stroke: '#9333ea', soft: '#faf5ff', border: '#d8b4fe' }, // magenta plum
  { stroke: '#4d7c0f', soft: '#f7fee7', border: '#bef264' }, // olive green
  { stroke: '#4338ca', soft: '#eef2ff', border: '#a5b4fc' }, // indigo
  { stroke: '#b45309', soft: '#fefce8', border: '#fde047' }, // ochre
  { stroke: '#be185d', soft: '#fdf2f8', border: '#f9a8d4' }, // rose berry
  { stroke: '#15803d', soft: '#f0fdf4', border: '#86efac' }, // pine green
  { stroke: '#475569', soft: '#f8fafc', border: '#cbd5e1' }, // steel slate
];

export function assignNodeColors(ids: string[]): Map<string, NodePaletteColor> {
  const unique = [...new Set(ids)].sort();
  const map = new Map<string, NodePaletteColor>();
  unique.forEach((id, idx) => {
    map.set(id, NODE_PALETTE[idx % NODE_PALETTE.length]);
  });
  return map;
}

export function colorForNode(id: string, colorMap: Map<string, NodePaletteColor>): NodePaletteColor {
  const hit = colorMap.get(id);
  if (hit) return hit;
  let hash = 0;
  for (let i = 0; i < id.length; i++) hash = (hash * 31 + id.charCodeAt(i)) >>> 0;
  return NODE_PALETTE[hash % NODE_PALETTE.length];
}
