# adh/engine — Local Development Contract

- **Module**: `design_id: engine` · Lane: `Analysis` · Role: `domain` · Purity: `pure` · Lock: `contract_pinned`

## Dependency Boundary
- May import ONLY `adh.contracts` and Python stdlib.
- ZERO imports from `adh.adapters`, `adh.storage`, `adh.interfaces`, or `adh.rules`; ZERO I/O, SQLite, or subprocess effects.

## Invariants
- **Strictly Language-Agnostic**: Never hardcode `"cpp"`/`"python"` branching, `.py`/`.cpp` extensions, or `__init__.py` conventions; consume `ObservationIR` (`file_languages`, `linkable_languages`) generically.
- **100% Deterministic & Zero-LLM**: All SAR clustering, reconciliation, topology, diff, and analysis outputs MUST be reproducible with lexicographic tie-breaking and sorted collections.
- **Interface-Level Lossless Projection**: Preserve node `exports`, full `interfaces` signatures/verdicts, full `data_types` fields/verdicts, and untruncated deduplicated edge `target_symbols`, `payload_types`, and per-edge `modalities` counts (`must`/`may`/`unknown`).
- Changing `contract_pinned` public signatures requires explicit contract approval.
