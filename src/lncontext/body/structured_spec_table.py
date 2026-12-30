"""The ``item_structured_spec`` table — one canonical JSON line per noun or concept revision.

An additive table: a revision without a row has no structured spec. ``schema`` lays this DDL with the rest of the
store's shape (so new and older stores get it on open, and the backup reads its shape from there); the item store
writes and reads the rows.
"""

from __future__ import annotations

from lncontext.body.structured_specs import SPEC_KINDS

STRUCTURED_SPEC_TABLE = "item_structured_spec"
_KINDS = ", ".join(f"'{one}'" for one in SPEC_KINDS)
STRUCTURED_SPEC_DDL = f"""
    CREATE TABLE IF NOT EXISTS {STRUCTURED_SPEC_TABLE} (
        node_no          INTEGER NOT NULL,
        revision_ordinal INTEGER NOT NULL CHECK (revision_ordinal >= 1),
        kind_tag         TEXT    NOT NULL CHECK (kind_tag IN ({_KINDS})),
        spec_json        TEXT    NOT NULL,
        PRIMARY KEY (node_no, revision_ordinal)
    );
"""

__all__ = ["STRUCTURED_SPEC_DDL", "STRUCTURED_SPEC_TABLE"]
