---
name: adh-folder-sync
description: Align a Python repository's physical folders, package exports and imports with the leaf members and container exports of an ADH v2.1 contract graph.
---

Run `adh sync-folders --dry-run --json` in the repository. Review the paths in `moves` and `writes`, including generated package facades, and the graph operations that reassign moved members. The plan ID binds these changes to the branch and source snapshot.

After the project owner confirms the displayed plan, run `adh sync-folders --approve PLAN_ID --json`. If the snapshot changes, review the new preview. Verify the result with `adh check` and the affected import or package tests.
