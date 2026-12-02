---
title: 'TI-4257: Lift clipboard size limit for move-objects background task'
type: 'bugfix'
created: '2026-12-02'
status: 'done'
baseline_commit: 'aae4376756552359732f518bfc4c83c86f2a2b54'
route: 'dispatch'
review_loop_iteration: 0
context: []
---

<frozen-after-approval reason="human-owned intent — do not modify unless human renegotiates">

## Intent

**Problem:** The `move-objects` background task pastes via `manage_pasteObjects()`, which hard-codes `cb_maxsize=8192` in `OFS.CopySupport`. A large clipboard (many ids, or long ids) fails with `CopyError(eInvalid)`, which the task logs as a warning, so nothing is moved. The UI allows moving up to 1000 items, and because clipboard size depends on the ids, it cannot be predicted reliably.

**Approach:** `paste_clipboard()` calls `destination._pasteObjects(clipboard, cb_maxsize=0)` directly, without a size limit. This is safe because the clipboard is generated server-side and read from the trusted `background_tasks` table. To bound the work, the REST `@move` endpoint rejects requests with more than 1000 items.

## Boundaries & Constraints

**Always:** Keep paste-time security checks: `_pasteObjects` still runs `_verifyObjectPaste` and the source access checks under `run_as_user`. Keep the existing exception handling in `MoveObjectsTask.execute()`. Use Python 2.7 syntax. Add a towncrier entry `changes/TI-4257.bugfix`.

**Never:** Don't change how clipboards are built (`manage_cutObjects`). Don't add a DB migration or a GenericSetup change. Don't lift the limit for clipboards that come from a request or cookie (`__cp`).

## I/O & Edge-Case Matrix

| Scenario | Input / State | Expected Output / Behavior | Error Handling |
|----------|--------------|---------------------------|----------------|
| Large clipboard | Queued move whose encoded clipboard is > 8192 bytes | Task pastes all objects into the destination and releases locks | N/A |
| Limit reached | `@move` with exactly 1000 unique sources | Accepted (queued/moved as before) | N/A |
| Limit exceeded | `@move` with 1001+ unique sources | Nothing is locked, queued or moved | 400 BadRequest with a translatable message naming the 1000 limit |
| Duplicates | 1001 source entries that resolve to <= 1000 unique objects | Accepted | N/A |

**Decision:** The 1000-item limit applies to the REST `@move` endpoint only. The legacy `opengever/dossier/move_items.py` form stays unchanged: it queues one task per item, so it never hits the size bug.

</frozen-after-approval>

## Code Map

- `opengever/bgtasks/move.py:19` -- `paste_clipboard(destination, clipboard)` currently calls `destination.manage_pasteObjects(cb_copy_data=clipboard)`. Change it to `destination._pasteObjects(clipboard, cb_maxsize=0)`. Its callers ignore the return value. It is also the synchronous fallback in `api/move.py` and `dossier/move_items.py`; those clipboards are also built server-side, so lifting the limit is fine there too.
- OFS `_pasteObjects(self, cp, cb_maxsize=0)` -- takes `cp` positionally, raises `CopyError(eNoData)` when `cp` is None and `CopyError(eInvalid)` when decoding fails, and returns `(op, result)`. With `REQUEST=None`, `manage_pasteObjects` only adds the 8192 limit, so nothing else is lost by calling `_pasteObjects` directly. `paste_permission.py` only changes the TTW permission on `manage_pasteObjects`, so it is not affected.
- `opengever/api/move.py:82` `Move.reply()` -- sources are deduplicated into `resolved` (:107-116). Add the length check right after deduplication, before the destination-lock check and before validation. Define a module constant `MAX_MOVE_ITEMS = 1000`. Raise `BadRequest` (already imported) with a message translated via `opengever.api._`.
- `opengever/bgtasks/tests/test_move.py` -- `TestMoveObjectsTask` (:134) has `_make_task(...)` plus `observe_children` helpers; follow that pattern.
- `opengever/api/tests/test_move.py` -- `TestMove(IntegrationTestCase)`; queued tests call `self.activate_feature('bgtasks')`.

## Tasks & Acceptance

**Execution:**
- [x] `opengever/bgtasks/move.py` -- make `paste_clipboard` call `_pasteObjects(clipboard, cb_maxsize=0)` and update its docstring with the trust rationale -- fixes the size bug for the task and the sync fallbacks.
- [x] `opengever/api/move.py` -- add `MAX_MOVE_ITEMS = 1000` and reject requests where `len(resolved) > MAX_MOVE_ITEMS` with `BadRequest` -- bounds the work queued at once.
- [x] `opengever/bgtasks/tests/test_move.py` -- add a test that builds a clipboard > 8192 bytes (e.g. many documents with `manage_cutObjects`, asserting `len(clipboard) > 8192`), runs the task, and asserts all objects were moved.
- [x] `opengever/api/tests/test_move.py` -- test that 1001 unique sources give 400 with nothing queued or locked. Patch `MAX_MOVE_ITEMS` to a small value so the test doesn't need 1001 objects; also test the boundary (== limit accepted).
- [x] `opengever/api/locales/**` -- add the German translation for the new msgid if the package keeps .po files.
- [x] `changes/TI-4257.bugfix` -- towncrier entry.

**Acceptance Criteria:**
- Given a queued move whose clipboard is over 8192 bytes, when the worker runs it, then every object is in the destination and no warning is logged.

## Implementation Notes

- OFS's `_cb_decode(s, maxsize)` applies the 8192 limit to the *decompressed* pickle, not to the encoded clipboard string. The bgtasks test therefore asserts `len(decompress(unquote(clipboard))) > 8192` (90 documents give roughly 10 KB; 60 gave 6861 bytes). Asserting `len(clipboard) > 8192` would need far more objects and would not test the actual trigger.
- `changes/TI-4257.bugfix` already existed from earlier TI-4257 work, so the new sentence was appended to it.
- 4 tests in `opengever.api.tests.test_move` (`*_respects_maximum_dossier_depth*`, `test_moving_object_with_read_permissions_is_forbidden`) also fail on the baseline commit, so this change did not cause them.

## Spec Change Log

## Review Triage Log

| # | Source | Finding | Verdict | Evidence / Route |
|---|--------|---------|---------|------------------|
| 1 | blind, edge, vgap-other | Limit is checked after every raw `source` entry is resolved, so a huge list still does unbounded lookups | low | Real, but it predates this change: resolution was already unbounded before. The cap meets the intent (no more than 1000 items queued). A pre-resolution cap would conflict with the matrix row that accepts duplicates → defer |
| 2 | blind | Limit reason undocumented / not configurable / nested children not counted | false | The reason is in the frozen Intent (bounding queued items, since the clipboard holds top-level ids). Making it configurable is not part of the intent. Nested children never go into the clipboard → reject |
| 3 | blind | Classic `move_items` form has no limit | false | The user decided "REST only" (frozen Decision) → reject |
| 4 | blind | No unmocked test that the real `_pasteObjects` paste still enforces destination permission | medium | Every Unauthorized test stubs `paste_clipboard`, so the docstring's claim about permission checks is untested → patch |
| 5 | blind | `_pasteObjects` is a private OFS API with no version guard | false | Zope2 2.13.30 is pinned in the image, and the signature was verified by two reviewers. A fallback would add an untested branch → reject |
| 6 | blind | Stale comment at `bgtasks/move.py:76-78` still names `manage_pasteObjects` | low | Confirmed by reading lines 76-78; a direct correction → patch |
| 7 | blind | Large-clipboard test covers documents only, against the AGENTS.md mail rule | low | Confirmed; project policy; trivial → patch (with `_` loop var, finding 9) |
| 8 | blind | No end-to-end `@move` test with a clipboard over 8192 bytes | false | `_make_task` does the same `json.dumps`/`get_arguments` round trip as `queue_task` (vgap), and the inline path calls the same `paste_clipboard` → reject |
| 9 | blind | Test is slow (90 docs) and has an unused loop var | low | The count comes from a measured byte size; the speed is acceptable for one test. The var fix is folded into the #7 patch; the speed concern is rejected |
| 10 | blind | Limit tests don't assert the queued task contents | low | Duplicate queuing is already guarded by the dedupe code and existing multi-source tests; unlikely regression → reject |
| 11 | blind | REST API docs not updated for the new 400 | low | Public API behaviour changed; adding docs is a direct addition → patch (only if `@move` docs exist) |
| 12 | vgap | No verification gaps | — | Informational |

## Verification

**Commands:**
- `docker compose run --rm ogcore-test bin/test -m opengever.bgtasks -t test_move` -- expected: pass
- `docker compose run --rm ogcore-test bin/test -m opengever.api -t test_move` -- expected: pass
- `docker compose run --rm ogcore-test bin/flake8 opengever plonetheme` and `bin/isort -c` -- expected: clean
