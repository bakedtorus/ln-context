# ln(context)

[한국어](README.ko.md)

ln(context) keeps the record of a project — what was decided, how it was designed, what was built and what the tests showed — in a small local database that your coding agent reads and writes while it works. A new session, another agent, or the same agent after its context was compacted finds the reasons behind the code instead of guessing them.

Everything runs on your machine: one SQLite store per project, an MCP server for the agent, and a local embedding model for search. No account, no cloud service and no telemetry.

The project is written **ln(context)**; the package and the commands are `ln-context`.

## Why another memory

Most agent memories store loose notes and retrieve the ones that look similar. ln(context) stores **work**, and work has a shape:

- **A tree, not a pile.** Every node stands under the one it came from: generation → concept → structure → behaviour → implementation → integration → reflection. From a line of evidence you can walk up to the decision it serves, and from a decision down to what is still missing.
- **Open work is computed.** `get_unresolved_leaves` and `get_waiting_work` answer what is unfinished from the tree itself. Nobody keeps a status field up to date.
- **History stays.** A committed node is not edited in place. A newer node replaces it, the old one keeps its text, and a citation points at the revision that was read.
- **Writing is confronted with what exists.** A draft comes back with similar nodes and its place in the tree before it is committed, so duplicates and contradictions show up early.
- **Roles.** Designer, implementer and reviewer write different stages, so the one who built something is not the one who declares it done.
- **Your process, not ours.** The stages and roles are data in the store. Start from a template (`software_design`, `project`, `research`) and change them with `lncontext-stages`.

## Five-minute start

You need Python 3.11 or later and [Ollama](https://ollama.com).

```console
$ python -m pip install git+https://github.com/bakedtorus/ln-context.git
$ ollama pull embeddinggemma-2:270m-q8_0-text

$ python -m lninstaller              # once per machine: finds your agents and wires them
$ cd /path/to/your/project
$ python -m lninstaller project      # once per project: makes .ln_context/ and an onboarding block
```

Start your agent again in that project and ask it something like *"record why we chose SQLite here"*, then in a later session *"what did we decide about storage?"*.

To run from a checkout instead of an installed package:

```console
$ git clone https://github.com/bakedtorus/ln-context && cd ln-context
$ python -m pip install numpy
$ PYTHONPATH=src python -m lninstaller
$ cd /path/to/your/project && PYTHONPATH=/path/to/ln-context/src python -m lninstaller project
```

Both installer commands are safe to run again. A value you edited by hand is reported, never overwritten. `python -m lninstaller help <topic>` explains one subject at a time.

**Connect one installation per user account.** Every installation of ln(context) uses the same names in your agents' settings, the MCP server `ln-context` and the hook launcher `ln-context-hook`, so two of them wired at once can leave the server and the hooks pointing at different installations. To switch to another installation, first put the directory of its executables ahead of the former one on `PATH`. The agents find `ln-context-hook` through `PATH`, so without that order only the server switches and the hooks keep running the former installation. Then run the new installation's own machine-wide command with `--rewire`:

```console
$ python -m lninstaller --rewire
```

## Agents

| Agent | How it is wired | After installing |
|---|---|---|
| **Claude Code** | MCP server in `~/.claude.json`, hooks in `~/.claude/settings.json` | open a new session; `/mcp` shows the server |
| **Codex** | MCP server in `~/.codex/config.toml`, hooks in `~/.codex/hooks.json` | approve the hooks once with `/hooks` |
| **Antigravity** (app, CLI, IDE) | `~/.gemini/config/mcp_config.json` and `hooks.json`, shared by all three | start a new conversation; restart the app or the IDE first if it was open |
| **Hermes** | directory plugin (a checkout of this repository) | see below |

Start each agent once before the machine-wide command, so that its configuration files exist. The hooks give a new session the map of open work, put related nodes beside your message, keep track of which session wrote what, and remind the agent to record. They never write a node themselves.

**Antigravity** can open several folders in one conversation, and its app runs one MCP server for all conversations. The hooks tell that server which folders a conversation has, so each conversation reaches its own project's store:

- The conversation's working directory comes first. If it has a store, that store is used.
- Without one, the workspace folders are looked up. If they lead to one store, it is used; worktrees of one project count as one.
- If they lead to several stores, ln(context) picks none and refuses with the list of folders. Open the main project's folder as the working directory, or give each project its own conversation. From there, the reading tools read the other project with the `project_text` argument.

**Hermes** attaches as a plugin, because a Hermes MCP connection is not told the session's working directory. Put a checkout at `$HERMES_HOME/plugins/ln_context`, enable `ln_context`, and add the read-only skills directory `<checkout>/src/lncontext/skills` to `skills.external_dirs`. Set `embed_host` under `plugins.entries.ln_context` in Hermes' `config.yaml`.

## Local search

`retrieve_nodes` combines vector similarity with a word index (Korean and English). Vectors come from Ollama on your machine and are cached beside the store. When Ollama does not answer, search falls back to words and says so.

The addresses stand in `search_settings.json` in the profile home; the machine-wide command prints its path and fills in `embed_host`:

```json
{
  "embed_host": "http://localhost:11434",
  "rerank_host": "http://localhost:8000"
}
```

`rerank_host` is optional: a vLLM `/classify` endpoint that orders the candidates. The file is read at every search, so an edit needs no restart. If you name an address outside this machine, the text of your nodes is sent there.

### Remote servers with HTTPS and an API key

An Ollama or vLLM server behind a gateway can ask for an API key and use a certificate of a private CA. Each server has four optional keys, with the prefix `embed_` or `rerank_`:

```json
{
  "embed_host": "https://embed.example.com",
  "embed_api_key_env": "EMBED_API_KEY",
  "embed_ca_bundle": "/etc/ssl/private-ca.pem",
  "rerank_host": "https://rerank.example.com",
  "rerank_api_key_file": "/run/secrets/rerank_api_key",
  "rerank_api_key_header": "X-API-Key"
}
```

| Key | What |
|---|---|
| `embed_api_key_env`, `rerank_api_key_env` | name of the environment variable that holds the API key |
| `embed_api_key_file`, `rerank_api_key_file` | absolute path of a file that holds the API key on one line |
| `embed_api_key_header`, `rerank_api_key_header` | header that carries the key as it is; without it the key goes as `Authorization: Bearer <key>` |
| `embed_ca_bundle`, `rerank_ca_bundle` | absolute path of a PEM file of the CAs that sign the server's certificate, in place of the system's CAs |

Set `_env` or `_file` for a server, not both. The API key itself does not go into this file: `embed_api_key` and `rerank_api_key` are refused. The certificate check cannot be turned off. Use `https` for a remote address, because over `http` the key travels unencrypted. A renewed key file stands at the next search, but when only the content of a CA bundle changes at the same path, the store's owner process has to start again to read it.

When a server answers HTTP 401 or 403, `retrieve_nodes` still answers: by words with the reason `embedder_auth_failed`, or in candidate order with the reason `reranker_auth_failed`. The notice names the address, the settings file and the keys to check. Hermes takes the same keys in its plugin entry. `python -m lninstaller help embedding` has the details.

## Where things live

| Place | What |
|---|---|
| `<project>/.ln_context/` | the project's store, search index and logs; stays out of git |
| `<project>/ln_context_backup/` | the text backup that `export_to_backup` writes; commit if you want git-tracked backups |
| `~/.ln-context-profiles/oss/v1/<environment>/` | search settings and machine-wide policies |
| `~/Library/Caches/ln-context-oss/`, `$XDG_RUNTIME_DIR/ln-context-oss`, `%LOCALAPPDATA%\ln-context-oss\` | locks, sockets, logs |

`LN_CONTEXT_PROFILE_HOME`, `LN_CONTEXT_RUNTIME_HOME` and `LN_CONTEXT_CACHE_HOME` move the last two.

This edition opens local stores only. If `.ln_context/` holds a `connection.json` or `managed_by.json`, the records belong to a server, and if the store's text is sealed, it belongs to the edition that sealed it. ln(context) then refuses with the reason and the remedy, and changes nothing there.

To restore a lost store or to merge two that were split by accident, see `python -m lninstaller help backup`.

## Architecture

```text
 Claude Code   Codex   Antigravity          Hermes
      │  MCP (stdio) + hooks │                │ plugin
      ▼          ▼           ▼                ▼
   MCP server processes (one per session)   lnhermes
      └──────────┬───────────┘                │
                 ▼  local socket              │ in-process
        one owner process per store           │
                 └──────────────┬─────────────┘
                                ▼
       lncontext — tree, revisions, drafts, search, backup
                                ▼
              .ln_context/store.sqlite3  +  index/
```

Sessions share one owner process, which starts on demand, serializes the writes and ends when it is idle. A second process never opens the same store; while an owner holds it, a Hermes session on that project is refused, and the other way round.

| Package | Role |
|---|---|
| `lncontext` | the store, the tree and its rules, search, backup and recovery, context-window compaction |
| `lncontextservice` | the MCP tools, the hooks, the owner process, the host wiring |
| `lnhermes` | the Hermes plugin |
| `lninstaller`, `lninstallbase` | the installer |
| `lnservicepattern`, `lnmpmc` | local service and messaging primitives |
| `lnsealedrecord` | the on-disk vector index |
| `lnportableio`, `lnprofilehome`, `lnsettings` | file I/O, per-environment settings |

Commands: `lncontext-mcp` (the server; `--self-check` tests an installation), `lncontext-stages` (stage definitions), `lncontext-archive` (backup and restore), `lncontext-recovery` (recovery merge).

## Contributing

See [CONTRIBUTING.md](CONTRIBUTING.md). Changes are listed in [CHANGELOG.md](CHANGELOG.md).

## License

[Apache License 2.0](LICENSE). Copyright 2026 BakedTorus. See [NOTICE](NOTICE).
