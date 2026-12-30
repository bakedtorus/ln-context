"""The compression audit identifies its estimator."""

from types import SimpleNamespace
import logging

import pytest

from lnhermes.window_context_engine import WindowContextEngine


@pytest.mark.parametrize("estimator", ["char/4 fallback: review-count-source", "tokenizer: cl100k_base"])
def test_post_compaction_audit_identifies_the_internal_estimator(caplog, estimator) -> None:
    engine = object.__new__(WindowContextEngine)
    audit = SimpleNamespace(
        internal_estimator=estimator,
        estimated_external_output=lambda: 100,
        external_target=120,
    )
    engine._pending_compression_audit = (1, audit)
    engine.last_prompt_tokens = 110
    with caplog.at_level(logging.INFO, logger="lnhermes.window_context_engine"):
        engine._close_compression_audit()
    messages = [record.getMessage() for record in caplog.records]
    assert any(estimator in message for message in messages), messages


def test_audit_waits_for_provider_and_is_consumed_once(caplog) -> None:
    engine = object.__new__(WindowContextEngine)
    audit = SimpleNamespace(internal_estimator="char/4 fallback: missing tokenizer",
                            estimated_external_output=lambda: 0, external_target=0)
    engine._pending_compression_audit = (2, audit)
    engine.last_prompt_tokens = 0
    with caplog.at_level(logging.INFO, logger="lnhermes.window_context_engine"):
        engine._close_compression_audit()
        assert engine._pending_compression_audit == (2, audit) and not caplog.records
        engine.last_prompt_tokens = 17
        engine._close_compression_audit()
        engine._close_compression_audit()
    assert engine._pending_compression_audit is None
    messages = [record.getMessage() for record in caplog.records]
    assert len(messages) == 1
    assert "provider prompt=17" in messages[0] and "internal_estimator=" + audit.internal_estimator in messages[0]
    assert "external estimate right after compaction=none" in messages[0]
    assert "estimate delta=not computed" in messages[0] and "target delta=not computed" in messages[0]
