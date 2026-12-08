# trevidev/engine — Local Development Contract

- **Module**: `design_id: engine` · Lane: `Analysis` · Role: `domain` · Purity: `pure` · Lock: `contract_pinned`

## Dependency Boundary
- May import ONLY `trevidev.contracts` and Python stdlib.
- ZERO imports from `trevidev.adapters`, `trevidev.storage`, `trevidev.interfaces`, or `trevidev.rules`; ZERO I/O, SQLite, or subprocess effects.

## Invariants
- **Strictly Language-Agnostic**: Never hardcode `"cpp"`/`"python"` branching, `.py`/`.cpp` extensions, or `__init__.py` conventions; consume `ObservationIR` (`file_languages`, `linkable_languages`) generically.
- **100% Deterministic & Zero-LLM**: All SAR clustering (`clustering.py`: `must`-only Stage 1–2 support peeling & dominator encapsulation with giant-SCC decomposition guard, TurboMQ Stage 3, Jaccard Stage 4), reconciliation, topology, diff, and analysis outputs MUST be reproducible with lexicographic tie-breaking and sorted collections.
- **Bootstrap & D4 Contract Granularity**: `bootstrap_graph` supports `strategy="sar" | "directory"`, expands coarse modules (`> 12` files) via drill-down SAR, and emits `draft` `PublicInterface`/`DataType` contracts, `Relation.payload_types`, and container `exports` for cross-module-referenced sound symbols. `scope.py` (`scope_pattern`, `matching_scope_paths`, `scope_observations`, `prepare_observation_scope`, `build_observation_report`) partitions scoped observations from boundary dependencies deterministically.
- **Markdown Architecture Brief**: `report_md.py` (`render_report_markdown`) renders objective architecture reports (overview, modules/interfaces, lossless channels, delta/findings, and SAR summary) deterministically.
- **Swappable Visualization Contract**: `viewer.py` defines `ViewerPayload v1` (`schema_version="1.0"`, reserved `layout` slot, `ViewerCapabilities`), the `ViewerRenderer` Protocol, and the renderer registry (`simple` default via `viewer_simple.py` with `window.TREVIDEV_HOST` offline stub bridge; `legacy` via `projection.py` + `projection_nav.py` snapshot-bound code navigator).
- **Agent/LLM Description Seam**: `mutation_ops.op_describe` / `mutations.set_description` (`set_description` GraphOp) updates `Module.name` and `Module.summary` declaratively without coupling the deterministic kernel to any LLM; `mutation_ops.op_unpin` / `mutations.unpin` requires `approved=True` (human-only).
- **Interface-Level Lossless Projection**: Preserve node `exports`, full `interfaces` signatures/verdicts, full `data_types` fields/verdicts, and untruncated deduplicated edge `target_symbols`, `payload_types`, and per-edge `modalities` counts (`must`/`may`/`unknown`).
- Changing `contract_pinned` public signatures requires explicit contract approval.
