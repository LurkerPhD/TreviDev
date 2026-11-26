# S03 A/B protocol: plain CI log vs ADH supervision view

Both artifacts are generated from the **same** dataset (`scenario_results.json`) of real check results.

## Task (repeat once per artifact)
For each of the 4 nodes below decide the correct next action, choosing exactly one of:
`restore_implementation` · `propose_design_change` · `supply_build_prerequisite` · `rerun_stale_check` · `none`.
Record (a) seconds until you have decided all 4, (b) how many of the 4 you got right, (c) a 1-5 confidence rating.

1. Read `ci_log_baseline.txt` only. 2. Then open `adh_supervision_view.html` only.
Nodes: `cfg.build_edges`, `fortran.cfg_kernel`, `lowering.lower_conditional`, `core.cfg.add_edge`.

## Threats to validity (be honest when interpreting)
* Same person, same data: the second artifact benefits from what you learned in the first (order effect).
  Ideally a second person uses the opposite order, or you wait a day and use different nodes.
* n = 1 participant: this is a smoke test of the hypothesis, not evidence.
* The ADH view lists decision options, so part of any speed-up is "being handed the option list"; judge whether the
  options were *correct and justified* by the shown evidence, not just faster.

## Answer key (read only after finishing both rounds)
* `cfg.build_edges`: MISMATCHED -> restore_implementation OR propose_design_change (a human choice between the two; anything else is wrong)
* `lowering.lower_conditional`: STALE -> rerun_stale_check
* `core.cfg.add_edge`: VERIFIED -> none
* `fortran.cfg_kernel`: UNKNOWN -> supply_build_prerequisite
