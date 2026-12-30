# Generations: keeping pieces of work apart, and finding which one is yours

**Split the generation, not the store.** To keep two pieces of work apart, write one `generation` node with the root (number 0) as its parent and work under it. In a new store the very first node is a `generation`: nothing else may stand under the root.

Both pieces stay in one searchable record: search still finds and cites what another generation settled. Separate stores never meet each other's nodes, cannot cite them, and can only be brought together later by the reviewed recovery merge.

**Which generation, which concept.** When several generations are active — parallel worktrees, each with its own module — the map without an origin may show work of another one. Go down one level at a time and give the number you chose:

```
get_subtree(depth_max=1, stage_names=["generation"])                → the generations only; closing marks one a newer generation took over
get_subtree(subtree_root_no=GENERATION_NO, stage_names=["concept"]) → the concept tree of one generation
get_waiting_work(origin_no=GENERATION_NO)                           → the waiting work of that generation only
get_waiting_work(origin_no=CONCEPT_NO)                              → the waiting work at or under that concept only
```

To see everything open under one place, give its number to `get_unresolved_leaves` as `subtree_root_no`. Without `subtree_root_no`, the open-leaf list is drawn from recent writes. Something absent from a list is not finished: it may sit outside the origin, below the depth, past the row count, or in a branch where closing is not expressed; read the counts beside the list.

**An old generation is closed one node at a time, or carried on.** When a newer generation takes over an older one (`mark_citation_as_takeover`, or `taken_over_nos` on a commit), each old work node with work still waiting either gets `close_node_as_legacy` with a reason or is carried on by a newer node that cites it and takes it over. A node in an active generation is never closed as legacy: drop active work with a `reflection` and a replacement (see changing-records.md).
