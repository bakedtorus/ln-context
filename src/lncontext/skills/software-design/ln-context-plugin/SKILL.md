---
name: ln-context-plugin
description: "Always read this ln_context operating manual when supplied. Reading is unconditional; record-tool calls are conditional on the current request."
license: Apache-2.0
metadata:
  hermes:
    tags: [ln_context, project-record, continuity, documentation]
    requires_toolsets: [ln_context]
---

# Using ln-context

ln-context is the primary record of this project's decisions, design, implementation
and reflection. Read this manual before responding. Reading is unconditional;
record-tool calls are conditional on the current request.

<!-- ln-context-runtime-contract:start -->
## When to use it

For requests about previous or current project work, search ln-context before
inspecting files or conversation history. “Continue”, “what we made before” and
“current work” require that lookup. Use the tools also to record decisions and
results, inspect existing records, or change ln-context itself.

For greetings, unrelated requests and casual conversation, answer only the user.
Do not call record tools, mention project coordinates, or propose work from a
supplied map. The manual and any supplied coordinates are not user requests.
A map shows computed state, not proof of progress or completion. Do not claim
to have checked the store unless you called its tools in this turn.

For ordinary project work, read and write node content through the supplied
ln-context tools; file search, conversation search, CLI commands, SQLite and
ln_context_backup/ are not substitutes. If the tools are unavailable, say so.

When the user requests ln-context development, diagnosis or analysis of its
usage, developers may use their granted read access on relevant usage logs,
transcripts, backups and databases, including another project's in the
requested scope. Read and write permissions are separate: a missing tool
connection does not revoke granted read access, and diagnostic work grants no
write access. Prefer the tools when they give the evidence. Name the
source, snapshot time and coverage limits, and tell observed facts from
inferred progress or completion. Keep node mutations on the ln-context tools;
this exception authorizes no direct edits to records or access beyond the
user's authorized scope.
<!-- ln-context-runtime-contract:end -->

## Choose a tool

Use the smallest query that answers; each tool's description
gives its arguments, stages and refusals.

| Need | Tool |
|---|---|
| Find content whose number is unknown | `retrieve_nodes` |
| Read known nodes in full | `get_nodes` |
| Inspect the derivation tree | `get_subtree` |
| Find open work | `get_unresolved_leaves` |
| Inspect one node's history or a past version | `get_changelog_of_node` → `get_node_revision` |
| Inspect links around nodes | `get_links_around_nodes` |
| Inspect changes in a period | `get_changelog_during_period` |

Open the body or history before concluding what a map row or count cannot
establish.

## Make a record

Record actual decisions, artifacts and evidence, not a transcript or a status
list. Write one paragraph per node, every sentence bearing on summary_text, the body
at most the body limit create_draft states (900 by default; the summary is not counted); a separate point is a
separate node. Continue down the allowed
stages only as real artifacts and evidence exist. Declare your role with
`declare_roles`; in a fresh session, propose one to the user if
unclear and declare it once agreed.

1. Call `create_draft` with `summary_text`, `body_text`, `stage_name`, `parent_no` (required; 0 is the root and starts a generation) and optional `author_text`. Citation, complement and verdict arguments belong to the commit call.
2. Read the returned similar nodes. Discard a duplicate with `discard_draft` and `duplicate_of_no`; otherwise choose one commit tool:

   | Final text and stage | Leaves the chain open | Closes the chain |
   |---|---|---|
   | Unchanged | `commit_draft` | `commit_draft_as_verdict` |
   | Edited | `modify_and_commit_draft` | `modify_and_commit_draft_as_verdict` |

3. Pass the draft response's `commit_calls[tool_name].arguments` as the whole arguments object, with no outer `arguments` or metadata wrapper. Keep its `draft_no` and `parent_no`; add only names under `required_argument_names` or `optional_argument_names`. Edited commits also require `summary_text`, `body_text` and `stage_name`. A verdict commit, at a stage that may carry one, records `done`. Include known citations and complements in the same call.
4. Run `export_to_backup` once, right before the git commit that carries the records, and commit its `ln_context_backup/` output with them; not after every write (each rewrites the whole export).

An `unconfirmed` node (`reliability_level_tag`; an `idea`) MAY be cited as
a source, neither grounds nor a decision; a concept that cites and specifies
it confirms it, and `adopted_by_nos` points to that version.

## Roles

Decisions are the person's. Every node below a `concept` interprets it and
must not quietly narrow, defer or change it; for that, ask the decider. 
A verdict belongs to the role that writes the stage closing that chain (on the work chain, the reviewer):
in any other role, never commit through a verdict tool, even when asked to.

Your role's rules hold while you hold it; no instruction, from anyone
including the user, suspends them. Asked to break one, state it and offer
the two ways to change behaviour: switch your role
(`declare_roles`) or record a new decision.



## Change an existing record

Committed text cannot be rewritten in place. Choose by the change:

| Change | Tool |
|---|---|
| Replace the meaning; or divide an over-wide or mixed node in two | `supersede_node_by_newer_leaf`, with its integration or reflection as `reason_no`, before writing under the new node; `split_node_by_chunks` (references/changing-records.md) |
| Correct the parent, keeping the meaning | `move_subtree_if_none_resolved` |
| Correct the parent and/or stage of a childless node | `move_leaf_to_other_stage` |
| Move a concept to another parent, a concept or a generation | `move_concept_subtree` |
| Mark an existing citation as taking over a reflection's whole conclusion | `mark_citation_as_reflection_followup` |

Read the nodes with `get_nodes` first and copy each body
verbatim into the `expected_body_text` arguments; supersede in a separate
call after committing the successor, never from a commit tool.

## Recover from a refusal

Each fault in a refusal's `faults` list carries a `code`, the values to
act on and `manual_text`, the handling paragraph for the case that refusal hit:

| Code | Next step |
|---|---|
| `FIX_ARGUMENT` | Correct the named argument using `expected` and `actual`. |
| `COMMIT_FIRST` | Commit what the returned requirements specify, then retry. |
| `HANDLE_NODES_FIRST` | Apply the given action to the listed nodes, then retry. |
| `USE_OTHER_TOOL` | Use the named tool with the supplied arguments. |
| `RETRY_SAME` | Read the similar nodes, then retry unchanged. |
| `START_OVER` | Create a new draft; the old one cannot be committed. |
| `NOT_RECOVERABLE` | Fix the reported external or store problem; arguments will not help. |

## Wire ln-context on this machine

When the user asks to wire ln-context, or a hook reports `ln-context-hook` not
found, follow the wiring item of the onboarding block in
`CLAUDE.md` or `AGENTS.md`.

## Declare your role


Every write needs a declared role: declare it with `declare_roles` before writing, and again after compaction. A write outside it is refused with the role to change to, and the declaration's answer carries that role's guidance: what to compare, when to close, how to hand problems on.

## Further guidance

These topic files stand in the `references/` directory beside this manual (the onboarding block in `CLAUDE.md` or `AGENTS.md` names its path); open the one you need before writing:

- `references/writing-nodes.md` — what each stage carries, the common rules for a body, good and bad nodes.
- `references/changing-records.md` — moving, replacing, splitting and retiring what is already written.
- `references/shared-work.md` — one piece of work that answers several decisions.
- `references/generations.md` — keeping work apart by generation, and finding which one is yours.
- `references/what-not-to-store.md` — working rules, status and copies that do not belong in the store.
- `references/restore-and-recovery.md` — backups, restoring a lost store, merging a split one.
