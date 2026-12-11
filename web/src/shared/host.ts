import type { TreviDevHost, GraphOp, ViewerCapabilities, ViewerPayload } from './types';

export function readPayload(): ViewerPayload {
  const el = document.getElementById('trevidev-viewer-payload');
  if (!el || !el.textContent) {
    return {
      schema_version: '1.0',
      renderer: 'unknown',
      capabilities: {
        mode: 'offline',
        can_export_delta: true,
        can_preview: false,
        can_commit: false,
        can_subscribe: false,
        can_approve_governance: false,
        can_sync_folders: false,
      },
      report: {},
      layout: null,
    };
  }
  return JSON.parse(el.textContent) as ViewerPayload;
}

export function createOfflineStubHost(initialPayload: ViewerPayload): TreviDevHost {
  const stagedOps: GraphOp[] = [];
  const caps: ViewerCapabilities = Object.assign(
    {
      mode: 'offline',
      can_export_delta: true,
      can_preview: false,
      can_commit: false,
      can_subscribe: false,
      can_approve_governance: false,
      can_sync_folders: false,
    },
    initialPayload.capabilities || {},
  );
  return {
    capabilities: caps,
    async getPayload() {
      return initialPayload;
    },
    getStagedOps() {
      return stagedOps.slice();
    },
    stageOp(op: GraphOp) {
      stagedOps.push(op);
      return stagedOps.slice();
    },
    removeStagedOp(index: number) {
      if (index >= 0 && index < stagedOps.length) stagedOps.splice(index, 1);
      return stagedOps.slice();
    },
    clearStagedOps() {
      stagedOps.length = 0;
      return [];
    },
    async previewDelta(ops?: GraphOp[]) {
      const list = Array.isArray(ops) ? ops : stagedOps;
      return {
        ok: true,
        mode: 'offline_stub',
        operations: list,
        summary: { count: list.length, ops: list.map(o => o.op) },
        message: '离线模式预览：导出 delta.json 后在终端执行 trevidev graph apply-delta delta.json --approve 完成校验与提交。',
      };
    },
    async commitDelta(ops?: GraphOp[]) {
      const list = Array.isArray(ops) ? ops : stagedOps;
      const deltaJson = JSON.stringify(list, null, 2);
      return {
        ok: true,
        mode: 'offline_stub',
        operations: list,
        delta_json: deltaJson,
        cli_command: 'trevidev graph apply-delta delta.json --approve',
        message: '已生成标准 GraphOp[] 变更文件，可通过终端命令提交给后端校验落盘。',
      };
    },
    subscribe() {
      return () => {};
    },
    async governanceAction(action: string) {
      return {
        ok: false,
        mode: 'offline_stub',
        action,
        message: '治理审批操作需在在线工作台或终端 CLI 中执行。',
      };
    },
  };
}

let currentApiPayload: ViewerPayload | null = null;

export function updateViewerApiPayload(nextPayload: ViewerPayload): void {
  currentApiPayload = nextPayload;
}

export function ensureHost(payload: ViewerPayload): TreviDevHost {
  if (!window.TREVIDEV_HOST) {
    window.TREVIDEV_HOST = createOfflineStubHost(payload);
  }
  currentApiPayload = payload;
  const host = window.TREVIDEV_HOST;
  window.TREVIDEV_VIEWER_API = {
    schemaVersion: payload.schema_version || '1.0',
    renderer: payload.renderer || 'unknown',
    getPayload: () => currentApiPayload || payload,
    getHost: () => host,
  };
  return host;
}
