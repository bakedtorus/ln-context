# Changelog

All notable changes to ln(context) are listed here. Versions follow [Semantic Versioning](https://semver.org).

## 1.0.0

The first public release.

- **Store** — one SQLite store per project under `.ln_context/`: a tree of nodes with immutable revisions, citations that point at the revision that was read, supersession, and work state computed from the tree.
- **Stage definitions** — stages, transitions, roles and guidance texts are data in the store. Templates `software_design`, `project` and `research`; `lncontext-stages` exports, previews and applies a change.
- **MCP tools** — drafts confronted with similar nodes, reading, subtree and history views, waiting work, messages between projects on one machine, backup and recovery merge.
- **One owner process per store** — several agent sessions write and read one store at once through a local socket.
- **Agents** — Claude Code, Codex and Antigravity CLI through MCP and hooks, Hermes as a plugin; one installer wires them and never overwrites a value edited by hand.
- **Local search** — embeddings from Ollama, a word index for Korean and English, an optional reranker, and word search when no embedding server answers.
- **Backup** — `export_to_backup` writes the whole store as text for git; `lncontext-archive` restores it and `lncontext-recovery` merges stores that were split.
- **Places of its own** — settings under `~/.ln-context-profiles/oss/v1`, runtime files under `ln-context-oss`. A store directory that another server owns is refused, never opened.
