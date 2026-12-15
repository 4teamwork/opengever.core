---
title: 'Incremental updates and deletes for the exportng OGDS syncers'
type: 'feature'
created: '2026-12-03'
status: 'done'
route: 'oneshot'
review_loop_iteration: 0
context: []
---

<frozen-after-approval reason="human-owned intent — do not modify unless human renegotiates">

## Intent

**Problem:** The `OGDSSyncer` based syncers in `opengever/exportng/ogds.py` (users, groups, committees, committee participants, meetings, meeting participants, agenda items, proposals and their link tables) truncate their table and re-export everything on each sync. Rows that already exist, and the consumer state they carry (`_imported_at`, `_objaddress`), are lost. The syncers also have no tests.

**Approach:** Like `CatalogSyncer`, keep existing rows. Insert new items, update rows whose exported data changed, and mark rows of vanished items `_deleted`, for the main tables and the additional link tables. Add tests for every OGDS syncer, using a mixin like `SyncerTestMixin`.

</frozen-after-approval>

## Implementation Notes

Decisions (choices the user would not notice; recorded here):

- OGDS models have no reliable modification timestamp, so changes are found by comparing each serialized row with the stored row, over the mapped columns only. All items are serialized on every sync, as before.
- Each table is diffed by key columns: `users` by `email`, `groups` by `groupname`, `committees`, `meetings`, `agendaitems` and `proposals` by `objexternalkey`, and `meeting_participants` by `(meeting, participant)`. `committee_participants` and the link tables (`meeting_links`, `agendaitem_links`, `proposal_links`) have no unique natural key, since one member can hold several memberships. They are keyed by all their mapped columns, so a change shows up as one flagged row plus one new row.
- Vanished rows are flagged `_deleted` and keep their data, also in the link tables. A row that comes back is un-deleted by an update.
- `_modified_at` is set explicitly to `datetime.now()` on insert, update and delete. Otherwise the column's `onupdate=func.now()` would set it to database time on delete, which `freeze` cannot control. Rows that did not change are not touched.
- Values are normalized before they are compared and written: byte strings are decoded to unicode, timezone-aware datetimes lose their tzinfo and keep their wall-clock time, like `as_datetime`, and missing mapped columns become `None`. Without this, every sync would see a change, and on Python 2 comparing an aware with a naive datetime raises an error.
- If an OGDS query returns the same key twice, only one row is kept: `distinct(...)` only takes effect on Postgres, not on SQLite.
- `ogds.py` keeps working without the `db` module: syncers still get `engine` and `metadata` as arguments.
- `OGDSSyncer.sync` was split into `serialize()` (all tables' rows) and `sync_table()` (diff and write). `MeetingParticipantsSerializer` sets `has_many`, so `MeetingParticipantsSyncer` no longer needs its own `sync`. `get_ogds_items()` is no longer called twice.
- Tests: `OGDSSyncerTestMixin` in `tests/base.py` (covers main and additional tables, checks that `_imported_at`/`_objaddress` survive updates), `tests/test_ogds_syncers.py` (users, groups, committees, committee members) and `tests/test_meeting_syncers.py` (meetings, meeting participants, agenda items, proposals). The tests also cover undeleting a user or meeting that comes back. Expected values are a golden master from a run, checked against the fixture.
- Deletions in tests partly use raw SQL deletes, because ORM cascades (teams, FKs) fail on SQLite.
- Follow-up: `meeting_participants` now excludes cancelled meetings, like `meetings`. Observed, not changed: a meeting's presidency or secretary is only exported when they are also a participant. The `projekt_laeaer` fixture group title is double encoded.
- Verified: `bin/test -m opengever.exportng` runs 103 tests, all pass. flake8 and isort are clean.

## Review Triage Log

- Meeting times shifted to UTC by `normalize_value`: medium, real. `mtimezone` is exported as `Europe/Zurich` and `as_datetime` keeps wall-clock time. Patched: tzinfo is dropped instead.
- Delete test did not check consumer columns or `_modified_at`: low, simple. Patched.
- Rows with the same key collapse (identical committee memberships across periods): low. Periods are not exported, so identical rows carry no extra information. Rejected.
- Duplicate SQL rows / undelete hits all duplicates: low. Duplicates only exist from data written before this change. Rejected.
- No chunking or indexes on key columns: low. OGDS tables are small and changes per sync are few; inserts were not chunked before either. Rejected.
- Main and link tables in separate transactions: low. The diff is state based, so the next sync repairs a partial write. Rejected.
- Legacy rows with NULL `_modified_at`: low. The old code never set it either. Rejected.
- Missing towncrier entry: no ticket ID known; left for the user.
- Coverage gaps (normalize_value unit tests, meeting_links, agenda items without proposals, more undelete cases), duplicated scaffolding, `data_of(None)` message: low. Rejected.
- Double-encoded fixture group title locked in: pre-existing fixture data, out of scope. Rejected.
