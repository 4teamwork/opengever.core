---
title: 'Reindex security of children in the reindex-object-security task'
type: 'bugfix'
created: '2026-12-08'
status: 'done'
baseline_commit: '7a1f343fdc570d020be234315929ff7fb745e8be'
route: 'dispatch'
review_loop_iteration: 0
context: []
---

<frozen-after-approval reason="human-owned intent — do not modify unless human renegotiates">

## Intent

**Problem:** `ReindexObjectSecurityTask` runs ftw.solr's `recursive_index_security`, which stops at the first object whose indexed security is already up to date. The object whose roles changed has usually been reindexed by then (modified event), so its children keep stale security indexes.

**Approach:** A queued task visits the whole subtree of its object and never stops early (decided: option A). With background tasks disabled there is no full walk: ftw.solr's implementation runs directly, as before background tasks existed.

## Boundaries & Constraints

**Always:**
- Python 2.7.
- Keep honouring `skip_self`.
- Update both the catalog and Solr, and only for objects whose indexed security is outdated (the queued object and its descendants alike).
- Skip subobjects that are not `ICatalogAware`.
- Keep the worker's memory bounded while walking large trees.

**Never:**
- Change ftw.solr, or how tasks are enqueued and deduplicated when background tasks are enabled.
- Prune the walk based on the `local_roles` lookup table or local role blocking.
- Call `obj.reindexObjectSecurity()` from the handler (it would enqueue again).

## I/O & Edge-Case Matrix

| Scenario | Input / State | Expected Output / Behavior | Error Handling |
|----------|--------------|---------------------------|----------------|
| Reported bug | Roles changed on dossier, dossier already reindexed, children stale | Subdossier, document and mail indexes updated | N/A |
| Nothing stale | All indexes up to date | No index writes | N/A |
| `skip_self` | `skip_self=True` | Queued object untouched, descendants updated | N/A |
| Bgtasks disabled | Roles changed, reindex of the object still deferred | ftw.solr implementation runs directly: no task, no full walk, children updated | N/A |
| Stale below current child | Child up to date, grandchild stale | Grandchild updated | N/A |
| Object gone | UID not in catalog | Warning, task succeeds | Unchanged |

</frozen-after-approval>

## Code Map

- `opengever/bgtasks/reindex_object_security.py` -- `execute()`; its last line calls `_patches_mod._original_reindex_object_security(obj, skip_self=skip_self)`. Object lookup above it stays.
- `opengever/bgtasks/patches.py` -- the replacement method; `_original_reindex_object_security` is its synchronous fallback. It calls `unrestrictedSearchResults` first, which flushes collective.indexing's deferred queue and so can trigger the same early stop inline.
- `ftw/solr/patches.py` (in the test image, `/app/lib/python2.7/site-packages`) -- `recursive_index_security`, `is_index_up_to_date(catalog, obj, index_name)`; indexes are `obj._cmf_security_indexes`, written with `obj.reindexObject(idxs=...)`.
- `opengever/base/security.py` -- `reindex_object_security_without_children`, reindexes unconditionally.
- `opengever/bgtasks/task.py` -- `is_background_tasks_enabled()`; `queue_task` runs `execute()` inline when disabled.
- `opengever/bgtasks/tests/test_reindex_object_security.py` -- two handler tests spy on `_original_reindex_object_security` and need adapting if it is no longer the entry point.

## Tasks & Acceptance

**Execution:**
- [x] `opengever/bgtasks/reindex_object_security.py` -- replace the final call with a full-subtree walk using `ftw.solr.patches.is_index_up_to_date` -- fixes the early stop
- [x] `opengever/bgtasks/patches.py` -- when bgtasks are disabled, call the original right after the `IDisableCatalogIndexing` check, before any catalog search -- no full walk and no queue flush inline
- [x] `opengever/bgtasks/tests/test_reindex_object_security.py` -- cover the matrix with real index data, adapt the spy tests
- [x] `changes/TI-4290.bugfix` -- towncrier entry

**Acceptance Criteria:**
- Given background tasks are enabled and a user's role is granted on a dossier that is then fully reindexed, when the queued task runs, then `allowedRolesAndUsers` of its subdossiers, documents and mails contains that user.

## Implementation Notes

## Spec Change Log

## Review Triage Log

| # | Finding (layer) | Verdict | Route | Evidence |
|---|---|---|---|---|
| 1 | Subtrees already stale are not repaired (blind) | medium | defer | Nothing in the change revisits them; damage predates this change. |
| 2 | No-admin-unit and no-results fallbacks run the original after a search (blind) | low | patch | True for no admin unit. No results is safe: without a rid `is_index_up_to_date` returns False. |
| 3 | No-admin-unit fallback stops early (edge) | low | patch | Same defect as 2. |
| 4 | No-admin-unit fallback stops early, untested (gap) | low | patch | Same defect as 2. |
| 5 | Disabled path stops early if the queue was already flushed (blind) | medium | defer | ftw.solr behaviour from before background tasks, which the intent keeps. |
| 6 | Same as 5 (edge) | medium | defer | Same defect as 5. |
| 7 | Changelog describes implementation, not user effect (blind) | low | patch | Direct wording correction. |
| 8 | Nested pending tasks repeat full walks (blind) | low | reject | Cost only; needs new coverage logic in deduplication. |
| 9 | One transaction: conflicts could exhaust retries (blind) | maybe-false | defer | Unverified medium. Needs a large subtree under concurrent edits; 3 retries. |
| 10 | Same as 9 (edge) | maybe-false | defer | Same defect as 9. |
| 11 | Solr update buffer grows until commit (blind) | low | reject | True (`update_commands`), but holds only outdated objects; fix needs intermediate commits. |
| 12 | Failed Solr post is not repaired by a rerun (blind) | low | reject | True, errors are only logged; same catalog-based check as before; rare, fix is new machinery. |
| 13 | Batch test passes without the batch block (blind) | low | patch | Tests process the queue immediately. |
| 14 | Same as 13 (gap) | low | patch | Same defect as 13. |
| 15 | Anonymous/Authenticated objects rewritten on every walk (blind) | low | reject | True, but rare roles on GEVER content; fix needs an own comparison function. |

## Design Notes

The `local_roles` lookup table cannot narrow the walk. It only lists repository roots and folders, dossiers, workspaces and workspace folders that have managed local roles of their own. It has no documents, mails or tasks, and says nothing about whether an index is stale. A role change also affects descendants that have no entry, and workflow-driven changes are not in it at all.

## Verification

**Commands:**
- `docker compose run --rm ogcore-test bin/test -m opengever.bgtasks -t reindex` -- expected: all pass
- `docker compose run --rm ogcore-test bin/flake8 opengever/bgtasks` -- expected: clean
- `docker compose run --rm ogcore-test bin/isort -c` -- expected: clean
