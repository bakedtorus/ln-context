# Changing what is already written

No tool rewrites a committed text under the same number. A correction would change the text under a reader who was reading it; a replacement stands a new text, and both remain.

## First: is the text wrong, or only its place?

If the node says the right thing and only hangs in the wrong place, move it. `move_subtree_if_none_resolved` changes the parent and takes the subtree along; `move_leaf_to_other_stage` moves a childless node to another parent and stage; `move_concept_subtree` moves a `concept` with its whole subtree to another parent, concept or generation. They take the node's current body verbatim and a reason in prose, and need no reason node.

## When the text itself is wrong: write why, then replace

The reason is itself a node: a `reflection`, or the `integration` just before it, in the chain the work belongs to. It says what was done, what that showed, and what stands differently now. One reason MAY ground several replacements; if one already says it, cite that one.

A decision reconsidered before anything was built is no exception. For any node on the work stages:

1. Write the analysis down the old node's own chain as far as it reached — under the child that is the cause, or directly under the old node when it has no children — ending in the `integration` that proves why it changes, or a `reflection` when a reviewer judged it.
2. Write the reconsidered decision or design as a new node that cites that node.
3. Before anything is written under the new node, supersede the old node with it (`supersede_node_by_newer_leaf`), giving that node as the reason.

The old node then leaves search. An `integration` written this way, without a reviewer, grounds the replacement only when it stands under the old node (`reason_not_under_target` otherwise). The branch that holds the reason stays under the old node as the record of what changed and why (`kept_child_no` in the answer); the old node's other children move under the new one; the new node stands open. The kept chain's `integration` is open work for the reviewer, whose `reflection` judges the replacement itself and closes neither the old node nor the new one (`node_state.grounds_of` on the reason names the replacement it grounded). Skipping the reason leaves the retired node standing beside the new one with nothing to say for itself — and you found the fault, so you are the one who states it. A typo takes the same path.

## The children decide the path

| The children | What you do | What becomes of them |
|---|---|---|
| still hold under the new text (a rewording, a tightened specification) | supersede | they move under the successor in one move |
| do not (written under a reading the new text abandons) | dig a new place | each is judged on its own |

Digging a new place: stand the new place, walk the old one judging each child, move what survives, retire what does not with its own reason, and close the old place.

## Lighter ways that exist

- **A node you have only just written**: commit its rewrite with `supersedes_own_recent_no` set to it. All five must hold: the same session committed it, under an hour ago; it has no children; the new node is not under it; the new node is on the same stage; the new node cites it.
- **Rewriting a child in its own place**: open the draft with `replaces_no` set to that child and commit it with `supersedes_own_recent_no` (under the five conditions) or `replacement_reason_no` (the reason node). This is also the only way when the parent already holds eight children on that stage.
- **A parent that already holds eight children on the stage you write**: the refusal (`children_at_cap`) leaves three doors — `replaces_no` when the new node rewrites one of them, `adopted_child_nos` when a new concept should take some of the concept children under it in one commit, or `split_node_by_chunks`, named as `next_tool`, when the parent itself is over-wide.
- **An over-wide or mixed node**: divide it with `split_node_by_chunks`. Each new node is an addition you write plus chunks cut from the old body, and the two chunk lists joined in body order must equal the old body character for character (`chunks_not_partition` otherwise). The old node's children are shared out through `successor_child_nos` and `sibling_child_nos` (`children_not_partition` when one is left out or listed twice). The call takes the old body verbatim as `expected_body_text`. Fix wording in the additions, never inside a chunk; then retire the half that has to go with `supersede_node_by_newer_leaf`.

An independent chain (`idea`, `probe`) is changed the same way; its reason is a node of its own closing stage (`idea_reflection`, `probe_reflection`) or of the successor's chain.
