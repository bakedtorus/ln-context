# Changelog

All notable changes to ln(context) are listed here. Versions follow [Semantic Versioning](https://semver.org).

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
