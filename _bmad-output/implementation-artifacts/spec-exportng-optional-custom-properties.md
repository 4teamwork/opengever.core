---
title: 'Make exportng custom properties optional'
type: 'feature'
created: '2026-12-09'
status: 'done'
route: 'oneshot'
review_loop_iteration: 0
context: []
---

<frozen-after-approval reason="human-owned intent — do not modify unless human renegotiates">

## Intent

**Problem:** The exportng dossier and document serializers always export `custom_properties` and `dossier_type`/`document_type`.

**Approach:** Export them only with `--with-custom-properties` (both). `--with-dossier-custom-properties` and `--with-document-custom-properties` enable each separately. Otherwise export `None`.

</frozen-after-approval>

## Implementation Notes

- `catalog.py`: `DossierSyncer`/`DocumentSyncer` take `with_custom_properties=False` and set it on the serializer, like `TaskSyncer.create_task_pdfs`. The serializer methods return None when off. `SubdossierSyncer` inherits.
- `sync.py`: `Syncer` takes `with_dossier_custom_properties`/`with_document_custom_properties`.
- `zopectl.py`: three flags; the general flag sets both.
- Update tests expecting custom values, add tests for on/off, and add changes entry.
