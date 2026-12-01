# Phase 3 integration review

## Already on main

The slice planner and immutable candidate gate landed in `73b97a3`. The planner emits disjoint file lists, pinned signatures and prerequisite milestones. The gate reads a full Git object ID and compares it to the baseline. It rejects edits outside the selected slice and missing prerequisite evidence.

Commit `055826d` adds forbidden-dependency proposals to the local CLI and MCP. A proposal is a preview. The local reviewer approves its exact digest to write the graph relation and its receipt under `.adh/rules/constraints/`. The gate blocks removal or alteration of a committed receipt.

## Candidate awaiting local approval

The candidate adds protected Python and C++ test execution, closure-specific evidence and verification debt, bounded failure triage, libclang observations and linked-artifact checks. Protected Python tests are linked through trusted static imports. Explicit v2.1 OracleContract paths and targets cover black-box tests. The candidate source is in the independent local checkout `.adh_tmp/phase3-candidate/`. Its portable patch is `.adh_tmp/phase3-integration.patch`, SHA-256 `f9793c242214215331f8ca14201696d99852924a0b3b7d91890887ba6ac667c8`.

The proposed [Contract Delta](../specs/phase3-contract-delta.yaml) contains ten operations. Three extend module membership, five declare crossing interfaces and two extend observed record types. The associated guardrail change adds `adh/adapters/cpp.py` and `adh/adapters/oracles.py` to the existing `subprocess` and `tempfile` allowlists and maps the Python import `clang` to the already declared distribution `libclang`. The earlier Phase 2 approval covered the sampling adapter. These changes require a separate local review under graph protocol rule 7. The policy change and the implementation need separate commits so the latter can be checked against the approved policy.

The main repository retains the immutable candidate tree `d7611ee912fab1b888727fe1bca5e3d3863125ad` under the local Git reference `refs/adh/proposals/phase3-d7611ee`. It remains available for inspection if the temporary checkout is removed. The portable patch contains the configuration, production sources and tests relative to tree `8e3a2480c5d0defeec0e23a0a623a33428d1b0f5`.

## What the fixtures exercise

On Python 3.12 under Ubuntu 24.04 the candidate passed the glossary gate and all 143 pytest cases. The candidate's staged architecture check matched 73 of 73 declared items with zero forbidden edges and zero unowned files. It exited with status 1 because the existing policy still protects the changed record shapes, capability allowlists and dependency mapping. The proposed configuration has no approval digest on main.

| Scenario | Observed result |
| --- | --- |
| Edit a comment or an unrelated file | Existing Python evidence remains valid. |
| Change a lower-level function body | The dependent protected test first reports `STALE` with historical result `passed`. Final verification runs it and blocks the faulty return. A subsequent correction clears the debt. |
| Change a protected test | The frozen-path gate rejects the edit. |
| A verifier skips tests, produces contradictory results, or repeatedly fails | Skips cannot establish passing evidence. Divergent runs are quarantined. A repeated failure can halt the attempt budget until the current triage record is reviewed. |
| Compile a real C++ dependency | The test uses a compilation database, checks the canonical signature, links a library, and finds the expected ABI symbol. Removing the definition blocks the consumer slice. |
| Introduce mutable C++ global state | A strict pinned module receives a glass-box violation at the declaration. |

The candidate uses a materialized tree and a restricted test environment. Tests execute with the local account's operating-system permissions. Dynamic inputs must be covered by the registered modules. Unsupported semantic compilation options produce partial analysis. The linked-library fixture was verified with Linux clang++ and GNU nm.
