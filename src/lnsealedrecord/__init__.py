"""lnsealedrecord — the vector index of a store: an append-only disk index matched by distance.

:mod:`.disk_region_index` takes a query vector and an allowed set of item numbers and answers each item's best chunk and
score; what to embed is the upper layer's. Beside it stand its row ledger (:mod:`.index_ledger`), the float16 matrix
(:mod:`.vector_matrix`), the routing epoch (:mod:`.routing_epoch`), the directory and current pointer
(:mod:`.index_layout`), the compaction and the read-only opening (:mod:`.read_only_region_index`).
:mod:`.record_table` declares the key columns of a table that stands outside the schema, for the backup.

Module boundary: the standard library, numpy and lnportableio (file locks and replaced files). The package head imports
nothing; callers import the module they need.
"""
