"""The Hermes plugin reads its search settings from its entry in Hermes' config.yaml.

What it holds: the entry's values are used; an edited config stands at the next call; an entry that is not
a mapping and an unknown key stop loudly with the config path; a manifest without a key is found by its name.
A direct store opened without ``embed_host`` fails naming the entry's place (``test_surface_doors``).

The stage's ``hermes_cli.config`` stub (``host_stage``) answers ``agent_stub.config`` at every call, as Hermes'
``load_config_readonly`` answers its mtime-cached config.yaml.
"""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest
from host_stage import PLUGIN_KEY, STAGE_EMBED_HOST, FakeHostContext, agent_stub

from lnhermes import plugin_settings
from lnhermes.plugin_registration import register
from lnsettings.layered_policy import LayeredPolicyError

ENTRY = f"plugins.entries.{PLUGIN_KEY}"


def _entry(**values: Any) -> None:
    agent_stub().config = {"plugins": {"entries": {PLUGIN_KEY: dict(values)}}}


# ------------------------------------------------------------------


def test_the_entry_values_are_used() -> None:
    _entry(embed_host="http://embed.example:11434", rerank_host="https://rerank.example:8091",
           managed_ollama_directory="/opt/managed-ollama")
    assert plugin_settings.required_plugin_embed_host() == "http://embed.example:11434"
    assert plugin_settings.plugin_rerank_host_if_set() == "https://rerank.example:8091"
    assert plugin_settings.plugin_managed_ollama_directory_if_set() == "/opt/managed-ollama"
    assert plugin_settings.plugin_place_text() == f"{ENTRY} in {agent_stub().config_path}"


def test_an_edited_config_stands_at_the_next_call() -> None:
    assert plugin_settings.plugin_rerank_host_if_set() is None
    loads = agent_stub().config_loads
    _entry(embed_host=STAGE_EMBED_HOST, rerank_host="http://127.0.0.1:8091")
    assert plugin_settings.plugin_rerank_host_if_set() == "http://127.0.0.1:8091"
    _entry(embed_host="http://127.0.0.1:2")
    assert plugin_settings.plugin_rerank_host_if_set() is None
    assert plugin_settings.required_plugin_embed_host() == "http://127.0.0.1:2"
    assert agent_stub().config_loads > loads


@pytest.mark.parametrize("config", [
    {"plugins": {"entries": {PLUGIN_KEY: "http://127.0.0.1:1"}}},
    {"plugins": {"entries": ["not", "a", "mapping"]}},
    {"plugins": "off"},
], ids=["entry-text", "entries-list", "plugins-text"])
def test_an_entry_that_is_not_a_mapping_stops_with_the_config_path(config: dict[str, Any]) -> None:
    agent_stub().config = config
    with pytest.raises(LayeredPolicyError) as refused:
        plugin_settings.plugin_embed_host_if_set()
    assert f"{ENTRY} in {agent_stub().config_path} must be a mapping" in str(refused.value)
    # The refusal changed nothing: a repaired entry stands at the next call.
    _entry(embed_host="http://127.0.0.1:3")
    assert plugin_settings.required_plugin_embed_host() == "http://127.0.0.1:3"


def test_an_unknown_key_and_a_refused_value_stop_with_the_key_and_the_config_path() -> None:
    _entry(embed_host=STAGE_EMBED_HOST, rerank_hots="http://127.0.0.1:8091")
    with pytest.raises(LayeredPolicyError) as unknown:
        plugin_settings.plugin_embed_host_if_set()
    assert "rerank_hots" in str(unknown.value) and agent_stub().config_path in str(unknown.value)
    _entry(embed_host="embed.example:11434")
    with pytest.raises(LayeredPolicyError) as refused:
        plugin_settings.plugin_embed_host_if_set()
    assert "embed_host" in str(refused.value) and agent_stub().config_path in str(refused.value)
    _entry(embed_host=STAGE_EMBED_HOST)
    assert plugin_settings.required_plugin_embed_host() == STAGE_EMBED_HOST


def test_a_manifest_without_a_key_is_found_by_its_name() -> None:
    assert plugin_settings.plugin_key_of(SimpleNamespace(key=None, name="by-name")) == "by-name"
    assert plugin_settings.plugin_key_of(SimpleNamespace(key="", name="by-name")) == "by-name"
    assert plugin_settings.plugin_key_of(SimpleNamespace(key="by-key", name="by-name")) == "by-key"
    agent_stub().config = {"plugins": {"entries": {"by-name": {"embed_host": "http://127.0.0.1:4"}}}}
    context = FakeHostContext()
    context.manifest = SimpleNamespace(key=None, name="by-name")  # type: ignore[misc]
    register(context)
    assert plugin_settings.required_plugin_embed_host() == "http://127.0.0.1:4"


def test_an_undeclared_area_is_refused_loudly() -> None:
    plugin_settings.reset_plugin_settings()
    with pytest.raises(RuntimeError, match="not declared"):
        plugin_settings.plugin_embed_host_if_set()


