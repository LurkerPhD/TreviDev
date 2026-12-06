# ADH Visualization Interface Contract v1 (`ViewerPayload` & `ViewerRenderer`)

**Status:** Normative (Phase 1 temporary `simple` viewer + future-proof replacement seam)  
**Scope:** `adh/engine/viewer.py`, `adh/engine/viewer_simple.py`, `adh/interfaces/{cli,workflow,workbench}.py`

---

## 1. Architectural Isolation Principle

The frontend visualization is strictly decoupled from backend static analysis, snapshot capture, and gate enforcement:

1. **Backend -> Frontend (Read-Only):** The backend produces only a versioned, read-only `ViewerPayload v1` JSON snapshot.
2. **Frontend -> Backend / CLI (Declarative Only):** The frontend NEVER mutates `.adh/contracts.yaml`, `.adh/state.db`, or `policy_digest` directly. Any human architecture edit produces declarative `GraphOp[]` operations matching `adh.engine.mutations.apply_delta`.
3. **Host Capability Bridge (`window.ADH_HOST`):**
   - **Offline mode (default in `adh xray --html` / `adh observe --html` / `adh diff --html`):** Injects an in-browser `OfflineStubHost` (`mode: "offline"`, `can_export_delta: true`, `can_preview: false`, `can_commit: false`). Edits stay in browser memory and export as `delta.json` for `adh graph apply-delta delta.json --approve`.
   - **Live Workbench mode (`adh ui` at `/?renderer=simple`):** Injects `/live-host.js` (`mode: "live"`, `can_preview: true`, `can_commit: true`, `can_subscribe: true`) backed by `/api/payload`, `/api/preview`, `/api/apply`, and `/api/events`.

---

## 2. `ViewerPayload v1` Schema

Embedded inside `<script type="application/json" id="adh-viewer-payload">` (and served at `GET /api/payload` or exported via `--out-payload`):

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
  "report": { "...": "Lossless output of adh.engine.analysis.analyze()" },
  "layout": null
}
```

- `report`: Preserves lossless `nodes` (including `summary`, `exports`, `interfaces`, `data_types`, `cohesion`, `is_support_base`), `edges` (including `modalities`, `target_symbols`, `payload_types`, `issues`, `observations`), `file_edges`, `mappings`, `findings`, `delta`, `progress`, `burn_down`, `oracles`, `slices`, `sar`, `cycles`, `god_nodes`, and `layers`.
- **Agent/LLM Enrichment Seam**: `Module.summary` carries an optional responsibility summary (default `""`, rendered as `作用：无` when no Agent/human has filled it), updated declaratively via `{"op": "set_description", "design_id": ..., "name": ..., "summary": ...}` or `adh graph set-description`.
- `layout`: Reserved `null` in Phase 1; Phase 2 deterministic Sugiyama `LayoutScene` coordinates populate this field without breaking `schema_version: "1.0"` renderers.

---

## 3. Swappable Python `ViewerRenderer` Protocol

Defined in `adh/engine/viewer.py`:

```python
class ViewerRenderer(Protocol):
    name: str
    description: str
    def render(self, payload: ViewerPayload) -> str: ...
```

Built-in renderers:
- `simple` (default): Temporary self-contained zero-dependency SVG/HTML viewer (`adh/engine/viewer_simple.py`).
- `legacy`: Original Phase 1 flexbox-and-canvas renderer (`adh/engine/projection.py`).

New frontends (e.g., Phase 2 Sugiyama SVG renderer or bundled React/Webview shell) register via `register_renderer(...)` and switch via `--renderer <name>` on `adh xray`, `adh diff`, `adh observe`, or `/?renderer=<name>` on `adh ui`.

---

## 4. `window.ADH_HOST` JS Bridge Contract

Any renderer reading `#adh-viewer-payload` interacts exclusively with `window.ADH_HOST`:

| Method / Property | Purpose |
|---|---|
| `capabilities` | `ViewerCapabilities` object gating UI controls |
| `getPayload()` | Returns `Promise<ViewerPayload>` |
| `getStagedOps()` / `stageOp(op)` / `removeStagedOp(i)` / `clearStagedOps()` | Declarative `GraphOp[]` draft queue |
| `previewDelta(ops)` | Dry-run preview (`offline_stub` summary or `POST /api/preview`) |
| `commitDelta(ops, reviewId?)` | Generates `delta.json` + CLI command (offline) or commits (`POST /api/apply`) |
| `subscribe(onSnapshot)` | Subscribes to workspace snapshot updates (`SSE /api/events` in live mode; no-op offline) |
| `governanceAction(action, params)` | Reserved Phase 3 capability-gated governance seam |
