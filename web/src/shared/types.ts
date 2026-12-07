export interface ViewerCapabilities {
  mode: 'offline' | 'live';
  can_export_delta: boolean;
  can_preview: boolean;
  can_commit: boolean;
  can_subscribe: boolean;
  can_approve_governance: boolean;
  can_sync_folders: boolean;
}

export interface InterfaceItem {
  design_id: string;
  qualified_name: string;
  signature: string;
  verdict: string;
}

export interface DataTypeItem {
  design_id: string;
  name: string;
  qualified_name?: string;
  kind?: string;
  fields?: Record<string, string>;
  verdict?: string;
}

export interface ReportNode {
  design_id: string;
  name: string;
  summary?: string;
  member_summaries?: Record<string, string>;
  subtitle?: string;
  module_role: string;
  lane: string;
  parent: string | null;
  members: string[];
  contract_origin: string | null;
  status: string;
  language: string;
  effect_purity: string;
  mutation_lock: string;
  target_path?: string | null;
  confirmed_by?: string | null;
  cohesion?: number;
  is_support_base?: boolean;
  exports?: string[];
  interfaces?: InterfaceItem[];
  data_types?: DataTypeItem[];
  isSyntheticGroup?: boolean;
  syntheticChildren?: ReportNode[];
  isFileSubmodule?: boolean;
  parentModuleId?: string;
}

export interface EdgeIssue {
  severity: string;
  code?: string;
  message?: string;
  rationale?: string;
}

export interface ReportEdge {
  source: string;
  target: string;
  count: number;
  modalities: { must: number; may: number; unknown: number };
  issues: EdgeIssue[];
  payload_types: string[];
  target_symbols: string[];
  observations: Array<{ file?: string; line?: number; target_file?: string; symbol?: string; modality?: string }>;
}

export interface FileEdge {
  source: string;
  target: string;
  count: number;
  modalities: { must: number; may: number; unknown: number };
  target_symbols?: string[];
}

export interface Finding {
  file: string;
  line?: number;
  severity: string;
  message: string;
  remediation?: string;
}

export interface ViewerReport {
  snapshot_identity?: string;
  baseline_ref?: string;
  spec_revision?: number;
  nodes?: ReportNode[];
  edges?: ReportEdge[];
  file_edges?: FileEdge[];
  findings?: Finding[];
  cycles?: string[][];
  god_nodes?: string[];
  sar?: {
    bridge_nodes?: string[];
    clusters?: Array<{ cluster_id?: string; members: string[] }>;
  };
  progress?: {
    matched?: number;
    total?: number;
    forbidden_edges?: number;
    unowned_files?: number;
  };
  modalities?: { must?: number; may?: number; unknown?: number };
}

export interface ViewerPayload {
  schema_version: string;
  renderer: string;
  capabilities: ViewerCapabilities;
  report: ViewerReport;
  layout?: Record<string, unknown> | null;
}

export type GraphOp = Record<string, unknown>;

export interface SnapshotEvent {
  branch?: string;
  tree?: string;
  contract_version?: string;
}

export interface AdhHost {
  capabilities: ViewerCapabilities;
  getPayload(): Promise<ViewerPayload>;
  getGraph?(): Promise<{ graph: Record<string, unknown>; version: string }>;
  getStagedOps(): GraphOp[];
  stageOp(op: GraphOp): GraphOp[];
  removeStagedOp(index: number): GraphOp[];
  clearStagedOps(): GraphOp[];
  previewDelta(ops?: GraphOp[]): Promise<Record<string, unknown>>;
  commitDelta(ops?: GraphOp[], reviewId?: string): Promise<Record<string, unknown>>;
  subscribe(cb: (snap: SnapshotEvent) => void): () => void;
  governanceAction(action: string): Promise<Record<string, unknown>>;
}

declare global {
  interface Window {
    ADH_HOST?: AdhHost;
    ADH_VIEWER_API?: {
      schemaVersion: string;
      renderer: string;
      getPayload: () => ViewerPayload;
      getHost: () => AdhHost;
    };
  }
}
