# TreviDev Visualization Interface Contract v1 (`ViewerPayload` & `ViewerRenderer`)

**Status:** Normative (Phase 1 temporary `simple` viewer + future-proof replacement seam)  
**Scope:** `trevidev/engine/viewer.py`, `trevidev/engine/viewer_simple.py`, `trevidev/interfaces/{cli,workflow,workbench}.py`

---

## 1. Architectural Isolation Principle

The frontend visualization is strictly decoupled from backend static analysis, snapshot capture, and gate enforcement:

1. **Backend -> Frontend (Read-Only):** The backend produces only a versioned, read-only `ViewerPayload v1` JSON snapshot.
2. **Frontend -> Backend / CLI (Declarative Only):** The frontend NEVER mutates `.trevidev/contracts.yaml`, `.trevidev/state.db`, or `policy_digest` directly. Any human architecture edit produces declarative `GraphOp[]` operations matching `trevidev.engine.mutations.apply_delta`.
3. **Host Capability Bridge (`window.TREVIDEV_HOST`):**
   - **Offline mode (default in `trevidev xray --html` / `trevidev observe --html` / `trevidev diff --html`):** Injects an in-browser `OfflineStubHost` (`mode: "offline"`, `can_export_delta: true`, `can_preview: false`, `can_commit: false`). Edits stay in browser memory and export as `delta.json` for `trevidev graph apply-delta delta.json --approve`.
   - **Live Workbench mode (`trevidev ui` at `/?renderer=simple`):** Injects `/live-host.js` (`mode: "live"`, `can_preview: true`, `can_commit: true`, `can_subscribe: true`) backed by `/api/payload`, `/api/preview`, `/api/apply`, and `/api/events`.

---

## 2. `ViewerPayload v1` Schema

Embedded inside `<script type="application/json" id="trevidev-viewer-payload">` (and served at `GET /api/payload` or exported via `--out-payload`):

```json
{
  "schema_version": "1.0",
  "renderer": "simple",
  "capabilities": {
    "mode": "offline",
    "can_export_delta": true,
    "can_preview": false,
    "can_commit": false,
    "can_subscribe": false,
    "can_approve_governance": false,
    "can_sync_folders": false
  },
  "report": { "...": "Lossless output of trevidev.engine.analysis.analyze()" },
  "layout": null
}
```

- `report`: Preserves lossless `nodes` (including `summary`, `exports`, `interfaces`, `data_types`, `cohesion`, `is_support_base`), `edges` (including `modalities`, `target_symbols`, `payload_types`, `issues`, `observations`), `file_edges`, `mappings`, `findings`, `delta`, `progress`, `burn_down`, `oracles`, `slices`, `sar`, `cycles`, `god_nodes`, and `layers`.
- **Agent/LLM Enrichment Seam**: `Module.summary` carries an optional responsibility summary (default `""`, rendered as `作用：无` when no Agent/human has filled it), updated declaratively via `{"op": "set_description", "design_id": ..., "name": ..., "summary": ...}` or `trevidev graph set-description`.
- `layout`: Reserved `null` in Phase 1; Phase 2 deterministic Sugiyama `LayoutScene` coordinates populate this field without breaking `schema_version: "1.0"` renderers.

---

## 3. Swappable Python `ViewerRenderer` Protocol

Defined in `trevidev/engine/viewer.py`:

```python
class ViewerRenderer(Protocol):
    name: str
    description: str
    def render(self, payload: ViewerPayload) -> str: ...
```

Built-in renderers:
- `web` (default when `web/dist/index.html` is built, registered from `Host` lane via `trevidev/interfaces/viewer_bundles.py`): Self-contained Vite + React Flow + ELK interactive workbench featuring VS Code-style collapsible left/right activity bars (left: Module Tree; right: Git-tree Version Control & Overview), top-left multi-project switcher, click-to-center module selection, `<Controls>` integrated `A` auto-layout, compact semi-transparent MiniMap, upward command history & quick-preset popovers, FIFO wish queue, and the two-phase 「✨ 许愿 (`plan_graph`) → 🔒 Pin → 🪙 投掷硬币 (`implement`)」 controls.
- `simple` (fallback when `web/dist/index.html` is absent): Self-contained zero-dependency SVG/HTML viewer (`trevidev/engine/viewer_simple.py`).
- `legacy`: Original Phase 1 flexbox-and-canvas renderer (`trevidev/engine/projection.py`).

New frontends (e.g., Phase 2 Sugiyama SVG renderer or bundled React/Webview shell) register via `register_renderer(...)` and switch via `--renderer <name>` on `trevidev xray`, `trevidev diff`, `trevidev observe`, or `/?renderer=<name>` on `trevidev ui`.

---

## 4. `window.TREVIDEV_HOST` JS Bridge Contract

Any renderer reading `#trevidev-viewer-payload` interacts exclusively with `window.TREVIDEV_HOST`:

| Method / Property | Purpose |
|---|---|
| `capabilities` | `ViewerCapabilities` object gating UI controls |
| `getPayload(base?)` | Returns `Promise<ViewerPayload>` (optionally diffed against snapshot tree `base`) |
| `getGraph()` | Returns `{ graph, version }` for live contract edits |
| `getStagedOps()` / `stageOp(op)` / `removeStagedOp(i)` / `clearStagedOps()` | Declarative `GraphOp[]` draft queue |
| `previewDelta(ops)` | Dry-run preview (`offline_stub` summary or `POST /api/preview` with `trevidev-review-token`) |
| `commitDelta(ops, reviewId?)` | Generates `delta.json` + CLI command (offline) or commits (`POST /api/apply`) |
| `subscribe(onSnapshot)` | Subscribes to workspace snapshot updates (`SSE /api/events` in live mode; no-op offline) |
| `governanceAction(action, params)` | Reserved Phase 3 capability-gated governance seam |
| `runAgentTask(prompt, targetModule?, mode?)` / `getAgentStatus(taskId?)` / `cancelAgentTask(taskId?)` / `resetAgentSession()` / `removeQueuedWish(taskId)` | Two-phase workbench Agent execution (`plan_graph` vs `implement`), persistent `--resume` session management, and FIFO wish queue |
| `listSnapshots()` / `saveSnapshot(label?)` / `forkSnapshot(snapshotId, branch, label?)` / `restoreSnapshot(snapshotId)` / `deleteSnapshot(snapshotId)` | Downward-growing Git-style snapshot tree version control with GC-safe refs (`/api/snapshots*`) |
| `listProjects()` / `browseDirectory(path?)` / `openProject(path)` | Recent project persistence, local directory browsing, and dynamic project switching (`/api/projects*`) |

In live non-observe mode (`trevidev ui`), `GET /` injects `<meta name="trevidev-review-token" content="...">` into same-origin HTML so browser reloads after server restarts self-heal the `X-TreviDev-Review` header without weakening cross-origin `POST` CSRF protection.
