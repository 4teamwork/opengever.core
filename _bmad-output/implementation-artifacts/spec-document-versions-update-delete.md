---
title: 'Update and delete document_versions in the exportng DocumentSyncer'
type: 'feature'
created: '2026-12-01'
status: 'done'
route: 'oneshot'
review_loop_iteration: 0
context: []
---

<frozen-after-approval reason="human-owned intent — do not modify unless human renegotiates">

## Intent

**Problem:** `DocumentSyncer` only inserts `document_versions` rows for new documents. New versions of modified documents are never exported and rows of deleted documents are not flagged.

**Approach:** Register `document_versions` in `DocumentSyncer.additional_scopes` (owner scope on `objexternalkey`), reusing the generic update/delete mechanism of `CatalogSyncer`, and add tests for update and delete.

</frozen-after-approval>

## Implementation Notes
Registered `document_versions` in `DocumentSyncer.additional_scopes`. Update now only deletes/inserts differing rows (keeps `_uploaded_at`, added to the ignored system columns). Tests in `tests/test_document_versions_export.py` patch `Blob.committed`, since test blobs live in a savepoint.

## Review Triage Log

- Quadratic `any()` over stale rows: low, fixed with a signature set.
- Convoluted Counter logic / delete-and-restore of identical rows: low, intended to preserve duplicates; not worth a refactor.
- No mail test: medium, deferred.
- Other findings (towncrier entry, extra scenarios, assertion style): low or out of scope, rejected.
