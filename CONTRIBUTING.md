# Contributing to ln(context)

Bug reports, questions and pull requests are welcome at <https://github.com/bakedtorus/ln-context>.

## License of contributions

ln(context) is licensed under the [Apache License 2.0](LICENSE). As Section 5 of that license says, unless you explicitly state otherwise, any contribution you intentionally submit for inclusion in the work is under the terms of the same license, without any additional terms or conditions. There is no separate agreement to sign. Submit only work you have the right to submit, and say so in the pull request when a part comes from somewhere else.

## Pull requests

1. For a change of behaviour or a new public name, open an issue first so that we agree on the direction.
2. Keep one purpose per pull request, and add a test that shows it.
3. Say in the description what was wrong or missing, what you changed, and how you checked it.
4. CI has to pass on Python 3.11, 3.12 and 3.13.

## Running the checks

```console
$ git clone https://github.com/bakedtorus/ln-context && cd ln-context
$ python -m venv .venv && . .venv/bin/activate
$ python -m pip install -e ".[dev]"

$ python -m pytest -n auto          # the whole suite; needs no network, no Ollama and no agent
$ python -m pytest tests/surface    # one part
$ ruff check src tests
$ mypy src
```

The tests build their stores and homes in temporary directories. To try a build by hand without touching the setup you use, give it a home of its own:

```console
$ export HOME=$(mktemp -d)
$ export LN_CONTEXT_PROFILE_HOME=$HOME/profile LN_CONTEXT_RUNTIME_HOME=$HOME/run LN_CONTEXT_CACHE_HOME=$HOME/cache
$ python -m lninstaller
```

Conventions the tests hold:

- The packages depend in one direction; `tests/test_package_dependency_direction.py` has the table.
- An error message says what happened, why, and what to do next. Nothing falls back in silence.
- File I/O goes through `lnportableio`, so it behaves the same on macOS, Linux and Windows.
- Texts an agent reads stand in `src/lncontext/interface_text.py`, not where they are used.
- No private address, personal path or internal reference enters the tree; `tests/test_oss_hygiene.py` checks it.

## Where to extend

**A host's hooks.** The hook logic knows no host. An entry module in `src/lncontextservice/hooks/` names the host and hands the payload to the shared code: `claude_post_tool_use.py` and `codex_post_tool_use.py` are short examples, and `antigravity.py` shows a host whose events differ. The wiring that writes a host's configuration is in `src/lncontextservice/installer/` (`claude_wiring.py`, `codex_wiring.py`, `agy_wiring.py`), called from `global_steps.py`. A new host needs an entry module, a wiring step, and tests against payloads recorded from the real host, like those in `tests/fixtures/host_events/`.

**A domain template.** A template is one JSON file in `src/lncontext/definition_templates/`: its name, a one-line title, the stages, transitions and roles, and the guidance text of each stage. Start from `research.json`. Stage identifiers are permanent, so make new ones and never reuse one with another meaning. For one project alone no template is needed; `lncontext-stages` changes the definition of its store.

**An embedding backend.** The index needs one method, `embed(texts) -> vectors`, given by the `TextEmbedder` protocol in `src/lncontext/search/text_embedder.py`. `RegionEmbedder` implements it over a transport, and `ollama_embed_transport` in `src/lncontext/search/region_embedder.py` is the transport for Ollama. A backend with another wire format is another transport. Vectors of two models must never share an index: a new model or prompt form needs a new generation name (`embedding_prompts.py` and `embedder_generation`).

## Reporting a security problem

Please do not open a public issue. Write to <baked.torus@gmail.com>.
