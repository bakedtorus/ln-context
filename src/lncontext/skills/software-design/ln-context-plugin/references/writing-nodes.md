# Writing a node: what each stage carries

The tool checks form and place only: the summary length, an empty body, whether the stage may stand under the parent, whether it may carry a verdict, the body limit. It does not read what the body says. What follows is how to write so the record pays you back later. The stage names are the default definition's; a store with its own stages uses its names, and each section applies to the stage in the same position.

Write each piece as it ends — a settled design as a design, a finished build as an implementation, a run test as an integration — while you still hold it. A summary written afterwards is a paragraph about the work, and nothing in it can be cited, closed or computed over.

## Common to every stage

- **One node, one claim.** The summary is the claim, "X is Y", not a title. When the points diverge, split the node instead of adding a paragraph; being unable to write the summary in one line is the sign.
- **Self-contained prose.** The body does not lean on "as said above" or "see number N" for its meaning. Join other nodes by citation, not by a sentence.
- **Do not mix categories.** Evidence, observation, procedure, policy and status bound onto one claim make a document, not a node; put each in its own place and join them.
- **No status.** What is being done, how much remains, a date: the store computes these, and a copy written into a body is false by tomorrow. What the store cannot compute — what you decided, built, measured, what stopped you — is exactly what you must write.
- **A body over the limit** (the body limit create_draft states, 900 characters by default): ask whether the summary covers every sentence. If yes, shorten by dropping lists and counts another place knows, never decisions, judgements or evidence. If a sentence is not covered, it is another node. When unsure, split: splitting throws nothing away and shortening does. A body over its limit may hold more than one item, so a designer does not shorten a design: each item becomes a node of its own.
- **A person's test result goes under what was tested**: an `integration` under the `implementation` that was tried, saying what they tried, on which commit or deployment, and what they saw; the person who tried it is the `author_text`, even when an agent writes it down. A new decision coming out of it is a `concept`, and something to fix is an `integration` stating the problem; both cite that manual-test `integration` in `cited_nos`.

Three questions for each sentence: Will it become false one day? (then it belongs lower, ultimately `reflection`). What is it holding up? (then it is evidence: out of a `concept`; with its assumption in a design). In a design, what does this reason presuppose? (if that is not written, the assumption is missing).

## "Why" differs per stage

| Stage | Why | What stands there instead |
|---|---|---|
| `noun` | none | the term and its definition |
| `concept` | present, in prose, with its premises | who decided it, and the subject, verb and object nouns |
| `structure`, `behaviour` | present, with its assumption | "assuming X, it must be Y" |
| `reflection` | present, held up by observation | what was seen, and so what is true |

## Per stage

- **`generation`** — a module at a major version. One line is enough; what carries nothing has nothing to go stale.
- **`noun`** — one term a decision speaks of, with its definition, written with `create_noun_draft`. Singular and plural are separate nodes; a plural names its singular. A noun is revised or retired on a `noun_reflection`, and it is no one's work.
- **`concept`** — what must be true: the direction, what it means, and its source. Where the store has `noun` nodes it is one sentence written with `create_concept_draft`: subject nouns, one single-word verb, object nouns, a reason in prose that must be written, premises as factual preconditions or existing nodes, and required `source_text` quoting the person's decision without unagreed design details. A child concept is one part its parent concept is divided into, in more detail or more concretely. A concept that leads into a structure covers at most one source file (excluding its tests, generated outputs and module registration); divide multi-file decisions into child concepts first. Not evidence, observations, examples or feasibility. The bar: is this a decision that will be made concrete down the ladder and built? A rule of conduct is not a concept. Do not invent an argument to attach.
- **`structure`** — for a single-source-file concept — components and relations, invariants, prohibitions, reasons with their assumptions, its scope (what it holds and leaves out) and its finishing condition (the check that the invariants hold). Not procedure, numbers or module internals. One that would hold more than eight behaviours is too wide: divide it. It defines the parts; how they connect and run is the `behaviour`'s.
- **`behaviour`** — one operation written out so the implementer has nothing to interpret: what it acts on, the names and texts a caller sees, the values, the order, every condition and refusal and what it returns, what stays as it is, its scope and finishing condition. It specifies how the parts of its `structure` connect and run: the state transitions; for every state or lock it introduces, who enters it, who clears it and the actual command that clears it; how it acts where it crosses the existing commands; and its failure and recovery paths. It does not restate the `structure` items in compressed form, nor describe one command alone and leave its crossings with the other commands empty; one over the body limit is divided by command or by crossing, not compressed. A sentence that can be built two ways is not finished.
- **`implementation`** — what was built, or the logical implementation: the propositions a conclusion rests on. It carries the layout, one line of responsibility per part, which design clause became which part, what the design left open and you chose. Not re-arguing the design, test results or quoted code. It is normal for it to be short.
- **`integration`** — how it meshed in the real environment, or the logical proof of those propositions: wiring, assembly order, whether the interfaces meet, constraints that appear only on assembly, a person's manual test. "Nothing was wrong in between" is content too.
- **`reflection`** — what was learned: measurements, incidents and causes, what went against expectation. A verdict says "we did X, because of Y this is where it ends", and accounts for every node of the chain from the concept down. Failure is a conclusion, not unfinished. A verdict promises nothing about what comes next. A review compares the wording with the decisions above and also audits the design consistency of every state, lock and contract the work introduced: reachable exits, a clearing path a real call takes, named actors who enter and clear it, no deadlock with an existing command, and a `behaviour` that does not merely restate its `structure`. A defect found there is a `reflection` without a verdict, even when every listed item was built in code.
- **`idea`** — proposals not yet agreed; unconfirmed. When one ripens, write it anew as a `concept` citing it; the idea stays.
- **`probe`** — measurements made before design, read with their conditions; the program and raw data stay in the probe folder, the interpretation is the node.

## Good and bad

- Bad: "file upload and login improvements" — three points in one node, a title for a summary. Split it into three, each a claim.
- Bad: "The upload feature is about 80% done and ships this week." — status; false tomorrow.
- Bad: "We handle it the way we discussed." — means nothing without another place open.
- Good: summary "uploaded files live in external storage, not on the server disk"; body: files are kept in external storage, the server holds the address, which storage and what form the address takes are not part of this decision, and this is the direction the team agreed on.
