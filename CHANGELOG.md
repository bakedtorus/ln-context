# Changelog

All notable changes to ln(context) are listed here. Versions follow [Semantic Versioning](https://semver.org).

## 1.1.0

- **Concepts are stricter to write** — `create_concept_draft` and `modify_and_commit_concept_draft` now require `source_text`, and `verb_text` must be a single word of at most 30 characters without spaces or punctuation; put conditions in `verb_qualifier_texts`. Calls that 1.0.0 accepted may be refused. Concepts already stored, and backups of them, read as before; a concept draft opened before the upgrade is checked when it is committed.
- **Designer guidance in two parts** — using ln-context, and software design methodology, with worked examples. A concept that leads into a structure covers at most one source file, and reviewers check a concept against the decision it quotes.
- **Manual tests are recorded** — the role guidance tells implementers and designers to record what a person found by trying the work.
- **Antigravity: large answers are not lost** — the tools that hand answers over 7 KB to the `PreInvocation` hook now do so only when `hooks.json` does not rule that hook out and it has been seen to run for the conversation; otherwise the answer is returned whole. A conversation that opened no folder receives handed-over answers too.
- **Antigravity: hook problems are reported** — answers from a project's store carry an `agy_hook_degraded` notice when the hooks are missing, have not run, cannot be read or cannot be confirmed, or when a large answer could not be handed over.
- **Antigravity: topic files are found** — the supplied manual names the absolute path of the `references/` directory.

## 1.0.0

The first public release.

- **Store** — one SQLite store per project under `.ln_context/`: a tree of nodes with immutable revisions, citations that point at the revision that was read, supersession, and work state computed from the tree.
- **Stage definitions** — stages, transitions, roles and guidance texts are data in the store. Templates `software_design`, `project` and `research`; `lncontext-stages` exports, previews and applies a change.
- **MCP tools** — drafts confronted with similar nodes, reading, subtree and history views, waiting work, messages between projects on one machine, backup and recovery merge.
- **One owner process per store** — several agent sessions write and read one store at once through a local socket.
- **Agents** — Claude Code, Codex and Antigravity (app, CLI and IDE) through MCP and hooks, and Hermes as a plugin; one installer wires them and never overwrites a value edited by hand.
- **Antigravity app and multi-folder workspaces** — the app's single global MCP server routes each conversation to its project's owner process while keeping multiple conversations on the same project apart. Workspace selection checks `cwd` first, then a unique local store across `workspacePaths`, and refuses with clear remediation when folders point to multiple stores, when hooks have not recorded a conversation's folders, or when no folder is open.
- **Local and remote search** — embeddings from Ollama or remote HTTPS endpoints with private CA bundles (`*_ca_bundle`) and API keys from an environment variable or a file (`*_api_key_env`, `*_api_key_file`, `*_api_key_header`; plain-text keys in settings are refused), a word index for Korean and English, an optional reranker, dedicated `embedder_auth_failed` and `reranker_auth_failed` notices on HTTP 401/403, and lexical fallback when no embedding server answers.
- **Strict local boundary (no unintended egress)** — HTTP 3xx redirects from embedding or reranker servers are never followed, and the Hermes window compressor estimates tokens offline (`char/4`) without loading `tiktoken` or downloading external vocabulary files.
- **Backup and recovery** — `export_to_backup` writes the whole store as text for git; `lncontext-archive` restores it and `lncontext-recovery` merges stores that were split.
- **Places of its own** — settings under `~/.ln-context-profiles/oss/v1`, runtime files under `ln-context-oss`. A store directory that another server owns is refused, never opened.
