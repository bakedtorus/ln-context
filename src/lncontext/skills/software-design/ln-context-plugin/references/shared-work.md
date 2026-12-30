# One piece of work that answers several decisions

Several `concept` nodes are often realised by one shared piece of work W: three decisions about how a service stops, restarts and keeps its data answered by one service-control module. W has its own chain from its own `concept` to `reflection`; the decisions it answers — A, B, C — have theirs.

What goes wrong: W's nodes cite A, B and C, W's chain closes, and A, B and C stay open for good, because a citation closes nothing. A decision closes only when its own chain reaches a verdict. There is no tool that closes A from W; do not look for one.

## What each stage under A carries

Under A, each stage holds the proof, at that stage, that W answers A, and cites the node of the same stage in W's chain:

| Stage under A | What it proves | It cites |
|---|---|---|
| `structure` | which parts, invariants and prohibitions of W satisfy what A requires, and which part of A W's structure does not reach | W's `structure` |
| `behaviour` | which of W's orders, conditions, branches and refusals realise A, with the assumption each rests on | W's `behaviour` |
| `implementation` | which part of what W built, and which test of W, shows A holding | W's `implementation` |
| `integration` | what was observed where W runs that shows A holding there | W's `integration` |
| `reflection` | the verdict on A: whether the proofs cover A, or showed A cannot stand as written (then A is replaced, see changing-records.md) | W's `reflection`, where it bears on A |

A citation is not a proof: a body that says "see W" tells the reader neither which part of W answers A nor whether all of A is answered. Say how, in words that read without opening W.

When W answers only part of A, say which part; A stays open until other work answers the rest or a `reflection` says A will not stand. When a proof shows W does not answer A, that is a finding: A's chain ends in a `reflection` saying so.

## When to write them

Write A's proof for a stage when W's node for that stage is committed, not after W has closed. A structure proof written when W's structure is decided can still show that W misses part of A; at the end, the same finding costs a rebuilt implementation.

## Example

Decision A: "a service stopped by hand stays stopped across a reboot". Under A, the `structure` says "W keeps one persisted 'stopped by hand' flag per service, and its boot path reads it before starting anything", citing W's structure; the `behaviour` says "on boot W skips a service whose flag is set, assuming the flag is written before the stop is acknowledged"; the `implementation` names the flag in W's state file and the reboot test; the `integration` says "on the staging host a service stopped by hand stayed down across two real reboots"; the `reflection` closes A. W closes through its own verdict.
