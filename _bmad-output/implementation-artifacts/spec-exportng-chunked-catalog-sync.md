---
title: 'Write exportng catalog sync chunk by chunk'
type: 'feature'
created: '2026-12-10'
status: 'done'
route: 'oneshot'
review_loop_iteration: 0
context: []
---

<frozen-after-approval reason="human-owned intent — do not modify unless human renegotiates">

## Intent

**Problem:** `CatalogSyncer.add_objects()`, `update_objects()` and `delete_objects()` in `opengever/exportng/catalog.py` serialize all objects first and only then write them to the database in chunks of `SQL_CHUNK_SIZE` (5000). If serializing one object fails, nothing is written and the sync cannot be resumed.

**Approach:** Process the keys in chunks of 100 (the current progress-logging interval). Serialize a chunk and write it to the database immediately, then continue with the next chunk. If a chunk fails, log the exception and continue with the next one; the next sync detects the missing/outdated objects again via the existing add/update/delete detection in `sync()`.

</frozen-after-approval>

## Implementation Notes

- `opengever/exportng/catalog.py`: `SQL_CHUNK_SIZE` replaced by `CHUNK_SIZE = 100`; new `process_in_chunks()` (sorted keys, per-chunk try/except, progress log, GC) with `add_chunk`/`update_chunk`/`delete_chunk`. Each chunk is written in one transaction (update: additional tables first, then main rows).
- Known limitation: `TaskSerializer` keeps `tasks_by_dossier` in a module global; a failed chunk may leave an "Aufgaben" subdossier unregistered for the rest of the run (retried on next sync).
- Tests: `opengever/exportng/tests/test_chunked_sync.py`; changelog `changes/TI-exportng-chunked-sync.other`.

## Review Triage Log

- Update test could not fail: high-ish, fixed. Nondeterministic key order: fixed (sorted). Stale delete comment: fixed. Constant-only test: removed.
- Changelog name: false, follows `TI-exportng-*` precedent. Exit status / abort on systemic errors / configurable chunk size: low, out of scope.
- Update chunk not atomic: false, `update_additional` is idempotent and main row is written last. Additional-table coverage: existing syncer tests (document, dossier, task) pass.
