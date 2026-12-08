import type { Finding, ReportEdge, ReportNode, ViewerPayload, ViewerReport } from './types';

export interface ArchModel {
  report: ViewerReport;
  rawNodes: ReportNode[];
  rawEdges: ReportEdge[];
  rawById: Map<string, ReportNode>;
  childrenMap: Map<string, ReportNode[]>;
  topNodes: ReportNode[];
  allNodesMap: Map<string, ReportNode>;
  topEdges: ReportEdge[];
  problems: Map<string, Finding[]>;
  archRootModules: ReportNode[];
  archModuleIds: Set<string>;
  archContainerIds: string[];
  bridgeSet: Set<string>;
  godSet: Set<string>;
  cycles: string[][];
  hasDelta: boolean;
  nodeDiffStatus: Map<string, 'added' | 'modified' | 'removed'>;
  addedEdgeKeys: Set<string>;
  removedEdgeKeys: Set<string>;
  removedPhantomEdges: ReportEdge[];
  diffOneHopIds: Set<string>;
  fileToOwner: Map<string, string>;
  testFileSet: Set<string>;
  testClassification: Record<string, string[]>;
  isLooseFileNode: (n: ReportNode | undefined) => boolean;
  isTestNode: (n: ReportNode | undefined) => boolean;
  archChildren: (mod: ReportNode) => ReportNode[];
  focusPathFor: (modId: string) => string[];
  rootOf: (id: string) => string;
  infra: (id: string) => boolean;
  buildInternalModel: (mod: ReportNode) => { kind: 'children' | 'files' | 'single'; items: ReportNode[]; edges: ReportEdge[] };
  collectExternalContextNodes: (mod: ReportNode) => ReportNode[];
  buildCrossBoundaryEdges: (
    expandedMod: ReportNode,
    internal: { kind: 'children' | 'files' | 'single'; items: ReportNode[]; edges: ReportEdge[] },
    outerPeers: ReportNode[],
  ) => { crossEdges: ReportEdge[]; coveredOuterPairs: Set<string> };
  buildFocusModel: (
    focusId: string,
    showInfra: boolean,
  ) => {
    center: ReportNode | null;
    internal: { kind: 'children' | 'files' | 'single'; items: ReportNode[]; edges: ReportEdge[] };
    incoming: ReportEdge[];
    outgoing: ReportEdge[];
    peerMap: Map<string, ReportNode>;
    peerEdges: ReportEdge[];
  };
}

export const flaggedEdge = (e: ReportEdge): boolean => Array.isArray(e.issues) && e.issues.length > 0;
export const severeEdge = (e: ReportEdge): boolean =>
  Array.isArray(e.issues) && e.issues.some(i => i.severity === 'hard_block');

export function aggregateEdges(edgeList: ReportEdge[], mapFn: (id: string) => string | null): ReportEdge[] {
  const acc = new Map<string, ReportEdge>();
  for (const e of edgeList) {
    const s = mapFn(e.source);
    const t = mapFn(e.target);
    if (!s || !t || s === t) continue;
    const key = `${s}->${t}`;
    let cur = acc.get(key);
    if (!cur) {
      cur = {
        source: s,
        target: t,
        count: 0,
        modalities: { must: 0, may: 0, unknown: 0 },
        issues: [],
        payload_types: [],
        target_symbols: [],
        observations: [],
      };
      acc.set(key, cur);
    }
    cur.count += e.count || 0;
    const mods = e.modalities || { must: 0, may: 0, unknown: 0 };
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

export function buildArchModel(payload: ViewerPayload): ArchModel {
  const report = payload.report || {};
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

  const childrenMap = new Map<string, ReportNode[]>();
  for (const n of rawNodes) {
    if (n.parent) {
      const arr = childrenMap.get(n.parent) || [];
      arr.push(n);
      childrenMap.set(n.parent, arr);
    }
  }

  const isLooseFileNode = (n: ReportNode | undefined): boolean =>
    Boolean(n) &&
    n!.status === 'observed' &&
    (n!.members || []).length === 1 &&
    n!.members[0] === n!.design_id &&
    !childrenMap.has(n!.design_id);

  const testFileSet = new Set(Array.isArray(report.test_files) ? report.test_files : []);
  const testClassification =
    report.test_classification && typeof report.test_classification === 'object' ? report.test_classification : {};
  const isTestNode = (n: ReportNode | undefined): boolean =>
    Boolean(
      n &&
        (n.isTestNode ||
          (n.status === 'observed' &&
            (n.members || []).length > 0 &&
            (n.members || []).every(m => testFileSet.has(m)))),
    );

  const looseBuckets = new Map<string, ReportNode[]>();
  const testLooseBuckets = new Map<string, ReportNode[]>();
  const topNodes: ReportNode[] = [];
  const topOwnerOfRaw = new Map<string, string>();

  for (const n of rawNodes) {
    if (n.parent) continue;
    const slash = n.design_id.indexOf('/');
    const loose = isLooseFileNode(n);
    const isTest = loose && testFileSet.has(n.design_id);
    if (isTest) n.isTestNode = true;
    if (loose && slash > 0) {
      const dir = n.design_id.slice(0, slash);
      const targetBuckets = isTest ? testLooseBuckets : looseBuckets;
      const arr = targetBuckets.get(dir) || [];
      arr.push(n);
      targetBuckets.set(dir, arr);
    } else {
      topNodes.push(n);
      topOwnerOfRaw.set(n.design_id, n.design_id);
    }
  }

  const syntheticGroups = new Map<string, ReportNode>();
  const registerBucket = (buckets: Map<string, ReportNode[]>, isTestBucket: boolean) => {
    for (const [dir, items] of buckets) {
      if (items.length < 2) {
        for (const item of items) {
          topNodes.push(item);
          topOwnerOfRaw.set(item.design_id, item.design_id);
        }
        continue;
      }
      const gid = isTestBucket ? `group:tests:${dir}` : `group:${dir}`;
      const groupNode: ReportNode = {
        design_id: gid,
        name: `${dir}/`,
        summary: isTestBucket
          ? `测试目录（${dir}/，共 ${items.length} 个测试文件，已从架构视图排除）`
          : `未归属目录（${dir}/，共 ${items.length} 个未纳入契约的文件）`,
        module_role: 'domain',
        lane: isTestBucket ? '测试目录' : '未归属目录',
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
        syntheticChildren: items,
        isTestNode: isTestBucket,
      };
      topNodes.push(groupNode);
      syntheticGroups.set(gid, groupNode);
      for (const item of items) topOwnerOfRaw.set(item.design_id, gid);
    }
  };
  registerBucket(looseBuckets, false);
  registerBucket(testLooseBuckets, true);

  const rootOf = (id: string): string => {
    let cur = id;
    while (rawById.get(cur)?.parent) cur = rawById.get(cur)!.parent!;
    return topOwnerOfRaw.get(cur) || cur;
  };

  const allNodesMap = new Map<string, ReportNode>(rawNodes.map(n => [n.design_id, n]));
  for (const [gid, g] of syntheticGroups) allNodesMap.set(gid, g);

  const problems = new Map<string, Finding[]>();
  const fileOwners = new Map<string, Set<string>>();
  for (const n of rawNodes) {
    for (const m of n.members || []) {
      const p = String(m).split('::')[0];
      const set = fileOwners.get(p) || new Set<string>();
      set.add(n.design_id);
      fileOwners.set(p, set);
    }
  }
  for (const f of findings) {
    for (const k of fileOwners.get(f.file) || []) {
      const arr = problems.get(k) || [];
      arr.push(f);
      problems.set(k, arr);
    }
  }

  const infra = (k: string): boolean => allNodesMap.get(k)?.module_role === 'infrastructure';
  const topEdges = aggregateEdges(rawEdges, rootOf);

  const fileToOwner = new Map<string, string>();
  for (const [filePath, owners] of fileOwners) {
    const first = [...owners][0];
    if (first) fileToOwner.set(filePath, first);
  }

  const delta = report.delta || {};
  const addedFiles = Array.isArray(delta.added_files) ? delta.added_files : [];
  const modifiedFiles = Array.isArray(delta.modified_files) ? delta.modified_files : [];
  const removedFiles = Array.isArray(delta.removed_files) ? delta.removed_files : [];
  const addedEdgesRaw = Array.isArray(delta.added_edges) ? delta.added_edges : [];
  const removedEdgesRaw = Array.isArray(delta.removed_edges) ? delta.removed_edges : [];
  const hasDelta =
    addedFiles.length > 0 ||
    modifiedFiles.length > 0 ||
    removedFiles.length > 0 ||
    addedEdgesRaw.length > 0 ||
    removedEdgesRaw.length > 0;

  const nodeDiffStatus = new Map<string, 'added' | 'modified' | 'removed'>();
  const markNodeDiff = (id: string, status: 'added' | 'modified' | 'removed') => {
    const prev = nodeDiffStatus.get(id);
    if (!prev || (prev !== 'modified' && status === 'modified')) {
      nodeDiffStatus.set(id, status);
    }
    const r = rootOf(id);
    if (r !== id && !nodeDiffStatus.has(r)) {
      nodeDiffStatus.set(r, 'modified');
    }
  };
  for (const p of addedFiles) {
    for (const ownerId of fileOwners.get(p) || []) markNodeDiff(ownerId, 'added');
  }
  for (const p of modifiedFiles) {
    for (const ownerId of fileOwners.get(p) || []) markNodeDiff(ownerId, 'modified');
  }
  for (const p of removedFiles) {
    for (const ownerId of fileOwners.get(p) || []) markNodeDiff(ownerId, 'removed');
  }

  const addedEdgeKeys = new Set<string>();
  for (const pair of addedEdgesRaw) {
    if (!Array.isArray(pair) || pair.length < 2) continue;
    const [s, t] = pair;
    addedEdgeKeys.add(`${s}->${t}`);
    const rs = rootOf(s);
    const rt = rootOf(t);
    if (rs !== rt) addedEdgeKeys.add(`${rs}->${rt}`);
    if (!nodeDiffStatus.has(s)) markNodeDiff(s, 'modified');
    if (!nodeDiffStatus.has(t)) markNodeDiff(t, 'modified');
  }

  const removedEdgeKeys = new Set<string>();
  const topEdgeKeys = new Set(topEdges.map(e => `${e.source}->${e.target}`));
  const removedPhantomMap = new Map<string, ReportEdge>();
  for (const pair of removedEdgesRaw) {
    if (!Array.isArray(pair) || pair.length < 2) continue;
    const [s, t] = pair;
    removedEdgeKeys.add(`${s}->${t}`);
    const rs = rootOf(s);
    const rt = rootOf(t);
    if (rs !== rt) {
      const rKey = `${rs}->${rt}`;
      removedEdgeKeys.add(rKey);
      if (!topEdgeKeys.has(rKey) && allNodesMap.has(rs) && allNodesMap.has(rt) && !removedPhantomMap.has(rKey)) {
        removedPhantomMap.set(rKey, {
          source: rs,
          target: rt,
          count: 1,
          modalities: { must: 1, may: 0, unknown: 0 },
          issues: [],
          payload_types: [],
          target_symbols: [],
          observations: [],
        });
      }
    }
    if (!nodeDiffStatus.has(s)) markNodeDiff(s, 'modified');
    if (!nodeDiffStatus.has(t)) markNodeDiff(t, 'modified');
  }
  const removedPhantomEdges = [...removedPhantomMap.values()];

  const diffOneHopIds = new Set<string>();
  for (const id of nodeDiffStatus.keys()) diffOneHopIds.add(rootOf(id));
  for (const e of [...topEdges, ...removedPhantomEdges]) {
    if (diffOneHopIds.has(e.source) || diffOneHopIds.has(e.target)) {
      diffOneHopIds.add(e.source);
      diffOneHopIds.add(e.target);
    }
  }

  const archRootModules = topNodes.filter(n => !n.isSyntheticGroup && !isLooseFileNode(n));
  const archModuleIds = new Set(rawNodes.filter(n => !isLooseFileNode(n)).map(n => n.design_id));
  const archChildren = (mod: ReportNode): ReportNode[] => {
    const kids = childrenMap.get(mod.design_id) || [];
    return kids
      .filter(c => !isLooseFileNode(c))
      .slice()
      .sort((a, b) => (a.name || a.design_id).localeCompare(b.name || b.design_id));
  };
  const archContainerIds = rawNodes
    .filter(n => !isLooseFileNode(n) && archChildren(n).length > 0)
    .map(n => n.design_id);

  const focusPathFor = (modId: string): string[] => {
    const chain: string[] = [];
    let cur: string | null = modId;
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
  };

  const buildInternalModel = (
    mod: ReportNode,
  ): { kind: 'children' | 'files' | 'single'; items: ReportNode[]; edges: ReportEdge[] } => {
    const k = mod.design_id;
    if (childrenMap.has(k)) {
      const kids = childrenMap.get(k)!;
      const kidSet = new Set(kids.map(c => c.design_id));
      const mapChild = (rawId: string): string | null => {
        let cur: string | null = rawId;
        while (cur && !kidSet.has(cur)) cur = rawById.get(cur)?.parent || null;
        return cur;
      };
      return { kind: 'children', items: kids, edges: aggregateEdges(rawEdges, mapChild) };
    }
    if (mod.isSyntheticGroup) {
      const kids = mod.syntheticChildren || [];
      const kidFiles = new Set(kids.map(c => c.design_id));
      const internalEdges: ReportEdge[] = rawFileEdges
        .filter(fe => kidFiles.has(fe.source) && kidFiles.has(fe.target))
        .map(fe => ({
          source: fe.source,
          target: fe.target,
          count: fe.count,
          modalities: fe.modalities,
          issues: [],
          payload_types: [],
          target_symbols: fe.target_symbols || [],
          observations: [],
        }));
      return { kind: 'children', items: kids, edges: internalEdges };
    }
    const members = (mod.members || []).slice().sort();
    if (members.length > 1) {
      const mSet = new Set(members);
      const memberSummaries = mod.member_summaries || {};
      const commonPrefix = members[0].includes('/') ? members[0].slice(0, members[0].lastIndexOf('/') + 1) : '';
      const items: ReportNode[] = members.map(path => {
        const shortName = commonPrefix && path.startsWith(commonPrefix) ? path.slice(commonPrefix.length) : path;
        const ifaces = (mod.interfaces || []).filter(
          i => i.qualified_name && i.qualified_name.includes(shortName.replace(/\.py$/, '')),
        );
        return {
          design_id: path,
          name: shortName,
          summary: memberSummaries[path] || '',
          subtitle: path,
          module_role: mod.module_role,
          lane: mod.lane,
          parent: k,
          members: [path],
          language: mod.language,
          effect_purity: mod.effect_purity,
          status: mod.status,
          contract_origin: mod.contract_origin,
          mutation_lock: mod.mutation_lock,
          interfaces: ifaces,
          data_types: [],
          isFileSubmodule: true,
          parentModuleId: k,
        };
      });
      const internalEdges: ReportEdge[] = rawFileEdges
        .filter(fe => mSet.has(fe.source) && mSet.has(fe.target))
        .map(fe => ({
          source: fe.source,
          target: fe.target,
          count: fe.count,
          modalities: fe.modalities,
          issues: [],
          payload_types: [],
          target_symbols: fe.target_symbols || [],
          observations: [],
        }));
      return { kind: 'files', items, edges: internalEdges };
    }
    return { kind: 'single', items: [], edges: [] };
  };

  const buildFocusModel = (focusId: string, showInfra: boolean) => {
    const mod = allNodesMap.get(focusId);
    if (!mod) {
      return {
        center: null,
        internal: { kind: 'single' as const, items: [], edges: [] },
        incoming: [],
        outgoing: [],
        peerMap: new Map<string, ReportNode>(),
        peerEdges: [],
      };
    }
    let peerNodes = topNodes;
    let peerEdges = topEdges;
    if (mod.parent && childrenMap.has(mod.parent)) {
      peerNodes = childrenMap.get(mod.parent)!;
      const peerSet = new Set(peerNodes.map(n => n.design_id));
      peerEdges = aggregateEdges(rawEdges, rawId => {
        let cur: string | null = rawId;
        while (cur && !peerSet.has(cur)) cur = rawById.get(cur)?.parent || null;
        return cur;
      });
    }
    const peerMap = new Map(peerNodes.map(n => [n.design_id, n]));
    const ringEdges = peerEdges.filter(
      e =>
        (e.source === focusId || e.target === focusId) &&
        (showInfra || (!infra(e.source) && !infra(e.target)) || flaggedEdge(e)),
    );
    return {
      center: mod,
      internal: buildInternalModel(mod),
      incoming: ringEdges.filter(e => e.target === focusId),
      outgoing: ringEdges.filter(e => e.source === focusId),
      peerMap,
      peerEdges,
    };
  };

  const collectExternalContextNodes = (mod: ReportNode): ReportNode[] => {
    if (!mod.parent) return [];
    const ancestors = new Set<string>();
    let cur: string | null = mod.design_id;
    while (cur) {
      ancestors.add(cur);
      const raw = rawById.get(cur);
      if (raw && raw.parent) {
        cur = raw.parent;
      } else {
        const root = topOwnerOfRaw.get(cur);
        if (root) ancestors.add(root);
        break;
      }
    }
    const result: ReportNode[] = [];
    const seen = new Set<string>();
    const pushNode = (n: ReportNode) => {
      if (ancestors.has(n.design_id) || seen.has(n.design_id)) return;
      seen.add(n.design_id);
      result.push(n);
    };
    let anc: string | null = mod.parent;
    while (anc) {
      const ancNode = rawById.get(anc);
      if (ancNode?.parent && childrenMap.has(ancNode.parent)) {
        for (const c of childrenMap.get(ancNode.parent) || []) pushNode(c);
      } else {
        const ancRoot = rootOf(anc);
        for (const t of topNodes) {
          if (t.design_id !== ancRoot) pushNode(t);
        }
      }
      anc = ancNode?.parent || null;
    }
    return result;
  };

  const buildCrossBoundaryEdges = (
    expandedMod: ReportNode,
    internal: { kind: 'children' | 'files' | 'single'; items: ReportNode[]; edges: ReportEdge[] },
    outerPeers: ReportNode[],
  ): { crossEdges: ReportEdge[]; coveredOuterPairs: Set<string> } => {
    const outerLookup = new Map<string, string>();
    const registerNodeTree = (rootId: string, node: ReportNode, targetMap: Map<string, string>) => {
      targetMap.set(node.design_id, rootId);
      for (const m of node.members || []) targetMap.set(m, rootId);
      for (const sc of node.syntheticChildren || []) registerNodeTree(rootId, sc, targetMap);
      for (const ch of childrenMap.get(node.design_id) || []) registerNodeTree(rootId, ch, targetMap);
    };
    for (const op of outerPeers) registerNodeTree(op.design_id, op, outerLookup);

    const innerLookup = new Map<string, string>();
    for (const item of internal.items) registerNodeTree(item.design_id, item, innerLookup);

    const expId = expandedMod.design_id;
    const coveredOuterPairs = new Set<string>();
    const acc = new Map<string, ReportEdge>();
    const issueSeen = new Map<string, Set<string>>();
    const obsSeen = new Map<string, Set<string>>();
    const lcaEdgeMap = new Map<string, ReportEdge>(rawEdges.map(e => [`${e.source}->${e.target}`, e]));
    const ancestorChain = (id: string): string[] => {
      const chain: string[] = [];
      let cur: string | null = id;
      while (cur) {
        chain.push(cur);
        cur = rawById.get(cur)?.parent || null;
      }
      return chain;
    };
    const findLcaEdge = (srcId: string, dstId: string): ReportEdge | undefined => {
      const srcChain = ancestorChain(srcId);
      const dstChain = ancestorChain(dstId);
      for (const sc of srcChain) {
        for (const dc of dstChain) {
          const hit = lcaEdgeMap.get(`${sc}->${dc}`);
          if (hit) return hit;
        }
      }
      return undefined;
    };

    const fileMatchedObservations = (
      parentEdge: ReportEdge | undefined,
      srcLookup: Map<string, string>,
      dstLookup: Map<string, string>,
      sKey: string,
      tKey: string,
    ): ReportEdge['observations'] => {
      if (!parentEdge || !Array.isArray(parentEdge.observations)) return [];
      return parentEdge.observations.filter(
        obs => obs.file && obs.target_file && srcLookup.get(obs.file) === sKey && dstLookup.get(obs.target_file) === tKey,
      );
    };

    const addCross = (
      s: string,
      t: string,
      count: number,
      modalities: { must: number; may: number; unknown: number },
      targetSymbols: string[],
      issues: ReportEdge['issues'],
      payloadTypes: string[],
      observations: ReportEdge['observations'],
    ) => {
      const key = `${s}->${t}`;
      let cur = acc.get(key);
      if (!cur) {
        cur = {
          source: s,
          target: t,
          count: 0,
          modalities: { must: 0, may: 0, unknown: 0 },
          issues: [],
          payload_types: [],
          target_symbols: [],
          observations: [],
        };
        acc.set(key, cur);
        issueSeen.set(key, new Set<string>());
        obsSeen.set(key, new Set<string>());
      }
      cur.count += count;
      cur.modalities.must += modalities.must;
      cur.modalities.may += modalities.may;
      cur.modalities.unknown += modalities.unknown;
      for (const sym of targetSymbols) if (!cur.target_symbols.includes(sym)) cur.target_symbols.push(sym);
      const seenIss = issueSeen.get(key)!;
      for (const iss of issues) {
        const sig = `${iss.severity}|${iss.code || ''}|${iss.message || ''}|${iss.rationale || ''}`;
        if (!seenIss.has(sig)) {
          seenIss.add(sig);
          cur.issues.push(iss);
        }
      }
      for (const pt of payloadTypes) if (!cur.payload_types.includes(pt)) cur.payload_types.push(pt);
      const seenObs = obsSeen.get(key)!;
      for (const obs of observations) {
        const sig = `${obs.file || ''}:${obs.line ?? ''}:${obs.target_file || ''}:${obs.symbol || ''}`;
        if (!seenObs.has(sig)) {
          seenObs.add(sig);
          cur.observations.push(obs);
        }
      }
    };

    for (const fe of rawFileEdges) {
      const sIn = innerLookup.get(fe.source);
      const tIn = innerLookup.get(fe.target);
      const sOut = outerLookup.get(fe.source);
      const tOut = outerLookup.get(fe.target);
      if (sIn && !tIn && tOut) {
        const parentEdge = findLcaEdge(expId, tOut);
        const matchedObs = fileMatchedObservations(parentEdge, innerLookup, outerLookup, sIn, tOut);
        addCross(
          sIn,
          tOut,
          fe.count,
          fe.modalities,
          fe.target_symbols || [],
          parentEdge?.issues || [],
          parentEdge?.payload_types || [],
          matchedObs,
        );
        coveredOuterPairs.add(`${expId}->${tOut}`);
      } else if (!sIn && tIn && sOut) {
        const parentEdge = findLcaEdge(sOut, expId);
        const matchedObs = fileMatchedObservations(parentEdge, outerLookup, innerLookup, sOut, tIn);
        addCross(
          sOut,
          tIn,
          fe.count,
          fe.modalities,
          fe.target_symbols || [],
          parentEdge?.issues || [],
          parentEdge?.payload_types || [],
          matchedObs,
        );
        coveredOuterPairs.add(`${sOut}->${expId}`);
      }
    }

    for (const e of rawEdges) {
      const sIn = innerLookup.get(e.source);
      const tIn = innerLookup.get(e.target);
      const sOut = outerLookup.get(e.source);
      const tOut = outerLookup.get(e.target);
      if (sIn && !tIn && tOut && !acc.has(`${sIn}->${tOut}`)) {
        addCross(sIn, tOut, e.count, e.modalities, e.target_symbols || [], e.issues || [], e.payload_types || [], e.observations || []);
        coveredOuterPairs.add(`${expId}->${tOut}`);
      } else if (!sIn && tIn && sOut && !acc.has(`${sOut}->${tIn}`)) {
        addCross(sOut, tIn, e.count, e.modalities, e.target_symbols || [], e.issues || [], e.payload_types || [], e.observations || []);
        coveredOuterPairs.add(`${sOut}->${expId}`);
      }
    }
    return { crossEdges: Array.from(acc.values()), coveredOuterPairs };
  };

  return {
    report,
    rawNodes,
    rawEdges,
    rawById,
    childrenMap,
    topNodes,
    allNodesMap,
    topEdges,
    problems,
    archRootModules,
    archModuleIds,
    archContainerIds,
    bridgeSet,
    godSet,
    cycles,
    hasDelta,
    nodeDiffStatus,
    addedEdgeKeys,
    removedEdgeKeys,
    removedPhantomEdges,
    diffOneHopIds,
    fileToOwner,
    testFileSet,
    testClassification,
    isLooseFileNode,
    isTestNode,
    archChildren,
    focusPathFor,
    rootOf,
    infra,
    buildInternalModel,
    collectExternalContextNodes,
    buildCrossBoundaryEdges,
    buildFocusModel,
  };
}
