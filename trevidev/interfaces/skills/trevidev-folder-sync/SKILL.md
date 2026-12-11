---
name: trevidev-folder-sync
description: Align a Python repository's physical folders, package exports and imports with the leaf members and container exports of an TreviDev v2.1 contract graph.
---

Run `trevidev sync-folders --dry-run --json` in the repository. Review the paths in `moves` and `writes`, including generated package facades, and the graph operations that reassign moved members. The plan ID binds these changes to the branch and source snapshot.

After the project owner confirms the displayed plan, run `trevidev sync-folders --approve PLAN_ID --json`. If the snapshot changes, review the new preview. Verify the result with `trevidev check` and the affected import or package tests.
