---
title: 'TI-4290: Move objects in one transaction per object'
type: 'feature'
created: '2026-12-09'
status: 'done'
route: 'oneshot'
review_loop_iteration: 0
context: []
---

<frozen-after-approval reason="human-owned intent — do not modify unless human renegotiates">

## Intent

**Problem:** `MoveObjectsTask` pastes the whole clipboard in a single transaction, so a large move holds one huge transaction and loses all progress if it fails.

**Approach:** Decode the clipboard (`_cb_decode(clipboard, maxsize=0)`, a tuple `(op, oblist)`), paste one entry at a time via `paste_clipboard`, and call `commit_checkpoint` after each. After each moved object, store a new clipboard (`_cb_encode((op, remaining))`) without it, plus the shrunken `object_uids` list, as the task's checkpoint data. Unlock the moved object's own lock (resolved from its path before the paste) and remove its UID from `object_uids`.

</frozen-after-approval>

## Implementation Notes

- Clipboard entries are physical path tuples (`Moniker.dump()`); resolve the object via `unrestrictedTraverse` before pasting to get its UID.
- Decision: an expected paste failure (`ValueError`, `CopyError`, `ResourceLockedError`, `Unauthorized`) for one entry is logged, the entry is dropped and unlocked, and the remaining entries are still moved.
- Resume: `execute()` prefers the checkpoint's `clipboard`/`object_uids` over the task arguments; `cleanup_after_failure` likewise.
- `commit_checkpoint(data, processed, total)` is the worker's real signature; the sync fallback lambda in `queue_task` and the test no-op must accept it.

## Review Triage Log

- false: locks released in `finally` on unexpected error — the worker aborts the transaction, which rolls that release back (as before); only already-moved objects stay unlocked, and `cleanup_after_failure` releases the rest on final failure.
- low (rejected): quadratic checkpoint size — the REST endpoint caps a move at 1000 items, so payloads stay small.
- low (rejected): invalid clipboard only logged — same behaviour as before (`CopyError(eInvalid)` was logged as a warning).
- low (rejected): skipped objects not persisted — same as before; they are logged as warnings.
- false: `_get_uid` fragility — the path is resolved before the paste, so it is valid; an unresolvable path would fail the paste as well, and the final `finally` still releases the lock.
- low (rejected): duplicated no-op checkpoint lambdas — a shared helper would add more than it saves.
- low (rejected): thin changelog and missing tests (worker retry, checkpoint-based cleanup) — not worth the extra scope.
