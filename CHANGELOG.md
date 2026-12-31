# Changelog

All notable changes to ln(context) are listed here. Versions follow [Semantic Versioning](https://semver.org).

## Unreleased

- **Remote search servers** — the embedding server and the reranker can be reached over HTTPS with a private CA (`*_ca_bundle`) and with an API key from an environment variable or a file (`*_api_key_env`, `*_api_key_file`, `*_api_key_header`). An API key in plain text is refused in the settings. HTTP 401 and 403 have their own reasons, `embedder_auth_failed` and `reranker_auth_failed`.
- **No request outside the configured servers** — a redirect (HTTP 3xx) from the embedding server or the reranker is not followed; it counts as a failure of that server, so set the address of the server itself.
- **Antigravity app and IDE** — the installer now wires ln(context) when the Antigravity app or IDE has run, not only the CLI. The app's one MCP server serves every conversation from the store of that conversation's project, and two conversations on one project stay apart.
- **Conversations with several folders** — the working directory comes first, then the one store the workspace folders lead to. Folders with different stores are refused with the list of folders and what to do; nothing is read or written. When the hooks have not recorded a conversation's folders, the refusal says so and how to wire them; when no folder is open, it says to open one.
- **Token counts without a tokenizer** — the Hermes window compressor always estimates four characters a token. It no longer uses `tiktoken` when that is installed, which could download its vocabulary file.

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
