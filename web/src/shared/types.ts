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

export interface OracleRecord {
  design_id: string;
  path: string;
  targets: string[];
  status?: string;
  stale?: boolean;
}

export interface EvidenceRecord {
  design_id: string;
  path: string;
  targets: string[];
  validity: string;
  result: string;
  scheduling?: string;
  classification?: string;
  diagnostic?: string;
  triage?: { halted?: boolean; failures?: number; signature?: string | null };
}

export interface VerificationDebt {
  stale?: number;
  blocked?: number;
  backlog?: number;
}

export interface WorkSlice {
  slice_id: string;
  design_ids: string[];
  write_scope?: string[];
  depends_on_milestones?: Array<{ slice_id?: string; design_id: string; required: string }>;
}

export interface NavigationEntry {
  label: string;
  basis?: string;
  file: string;
  line?: number;
  symbol?: string | null;
}

export interface NavigationPayload {
  repository?: string;
  files?: string[];
  patterns?: string[];
  entries?: NavigationEntry[];
  sources?: Record<string, string>;
}

export interface ReportDelta {
  added_files?: string[];
  removed_files?: string[];
  modified_files?: string[];
  added_edges?: Array<[string, string]>;
  removed_edges?: Array<[string, string]>;
}

export interface BurnDown {
  basis?: string;
  baseline?: Record<string, unknown>;
  change?: { matched?: number; forbidden_edges?: number; unowned_files?: number };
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
  onboarding_tier?: string;
  target_path?: string | null;
  confirmed_by?: string | null;
  cohesion?: number;
  is_support_base?: boolean;
  exports?: string[];
  interfaces?: InterfaceItem[];
  data_types?: DataTypeItem[];
  oracles?: OracleRecord[];
  isSyntheticGroup?: boolean;
  syntheticChildren?: ReportNode[];
  isFileSubmodule?: boolean;
  parentModuleId?: string;
  isTestNode?: boolean;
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
  observations: Array<{
    file?: string;
    line?: number;
    target_file?: string;
    symbol?: string;
    modality?: string;
    kind?: string;
    resolution_note?: string | null;
  }>;
}

export interface FileEdge {
  source: string;
  target: string;
  count: number;
  modalities: { must: number; may: number; unknown: number };
  target_symbols?: string[];
}

export interface Finding {
  rule_id?: string;
  file: string;
  line?: number;
  severity: string;
  message: string;
  remediation?: string;
  suggested_fix?: string;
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
  delta?: ReportDelta;
  burn_down?: BurnDown | null;
  focus?: string[];
  oracles?: OracleRecord[];
  evidence?: EvidenceRecord[];
  verification_debt?: VerificationDebt;
  slices?: WorkSlice[];
  blind_spots?: Array<Record<string, unknown>>;
  navigation?: NavigationPayload;
  unowned_files?: string[];
  test_files?: string[];
  test_classification?: Record<string, string[]>;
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

export interface AgentEvent {
  seq?: number;
  ts?: number;
  kind: 'hook' | 'mcp' | 'tool' | 'thought' | 'result' | string;
  subtype?: string;
  hook_event?: string;
  outcome?: string;
  exit_code?: number | null;
  detail?: string;
  name?: string;
  target?: string;
  text?: string;
  is_error?: boolean;
}

export interface AgentCheckResult {
  passed: boolean;
  findings_count: number;
  hard_blocks: string[];
  matched: number;
  total: number;
}

export interface AgentQueueItem {
  task_id: string;
  mode?: 'plan_graph' | 'implement';
  prompt: string;
  target_module?: string | null;
  queued_at?: number;
}

export interface SnapshotEntry {
  snapshot_id: string;
  oid: string;
  label: string;
  created_at: number;
  module_count?: number;
  pinned_count?: number;
}

export interface ProjectEntry {
  path: string;
  name: string;
  last_opened?: number | null;
  initialized?: boolean;
  exists?: boolean;
}

export interface ProjectsState {
  current: ProjectEntry;
  recent: ProjectEntry[];
}

export interface DirectoryEntry {
  name: string;
  path: string;
  is_git: boolean;
  initialized: boolean;
}

export interface DirectoryListing {
  current: string;
  parent: string | null;
  is_git: boolean;
  initialized: boolean;
  directories: DirectoryEntry[];
}

export interface AgentTaskState {
  task_id?: string;
  status: 'idle' | 'running' | 'completed' | 'failed' | 'cancelled';
  mode?: 'plan_graph' | 'implement';
  prompt?: string;
  target_module?: string | null;
  started_at?: number;
  finished_at?: number | null;
  returncode?: number | null;
  events: AgentEvent[];
  summary?: string;
  error?: string;
  check_result?: AgentCheckResult | null;
  history?: AgentTaskState[];
  queue?: AgentQueueItem[];
  session_id?: string | null;
}

export interface TreviDevHost {
  capabilities: ViewerCapabilities;
  getPayload(base?: string): Promise<ViewerPayload>;
  getGraph?(): Promise<{ graph: Record<string, unknown>; version: string }>;
  getStagedOps(): GraphOp[];
  stageOp(op: GraphOp): GraphOp[];
  removeStagedOp(index: number): GraphOp[];
  clearStagedOps(): GraphOp[];
  previewDelta(ops?: GraphOp[]): Promise<Record<string, unknown>>;
  commitDelta(ops?: GraphOp[], reviewId?: string): Promise<Record<string, unknown>>;
  subscribe(cb: (snap: SnapshotEvent) => void): () => void;
  governanceAction(action: string): Promise<Record<string, unknown>>;
  runAgentTask?(prompt: string, targetModule?: string | null, mode?: 'plan_graph' | 'implement'): Promise<AgentTaskState>;
  getAgentStatus?(taskId?: string | null): Promise<AgentTaskState>;
  cancelAgentTask?(taskId?: string | null): Promise<AgentTaskState>;
  resetAgentSession?(): Promise<AgentTaskState>;
  removeQueuedWish?(taskId: string): Promise<AgentTaskState>;
  listSnapshots?(): Promise<{ snapshots: SnapshotEntry[] }>;
  saveSnapshot?(label?: string): Promise<{ snapshot: SnapshotEntry; snapshots: SnapshotEntry[] }>;
  restoreSnapshot?(snapshotId: string): Promise<{ ok: boolean; snapshot: SnapshotEntry; snapshots: SnapshotEntry[]; restored_files?: number }>;
  deleteSnapshot?(snapshotId: string): Promise<{ snapshots: SnapshotEntry[] }>;
  listProjects?(): Promise<ProjectsState>;
  browseDirectory?(path?: string | null): Promise<DirectoryListing>;
  openProject?(path: string): Promise<ProjectsState>;
}

declare global {
  interface Window {
    TREVIDEV_HOST?: TreviDevHost;
    TREVIDEV_VIEWER_API?: {
      schemaVersion: string;
      renderer: string;
      getPayload: () => ViewerPayload;
      getHost: () => TreviDevHost;
    };
  }
}
