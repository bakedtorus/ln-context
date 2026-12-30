"""임베더에 넣는 글의 꼴과 그 꼴을 쓰는 자리."""

from __future__ import annotations

import re
from pathlib import Path
from typing import List

from lncontext.body.corpus_assembly import EMBED_TEXT_FORMAT, MEASURED_MODEL, embedder_generation
from lncontext.body.corpus_indexer import ItemCorpusIndexer
from lncontext.search.embedding_prompts import document_embedding_text, query_embedding_text

ROOT = Path(__file__).resolve().parents[2]


def test_document_and_query_texts_follow_the_model_card_prompts() -> None:
    assert document_embedding_text("gist", "body") == "title: gist | text: body"
    assert document_embedding_text("", "body") == "title: none | text: body"
    assert query_embedding_text("where is it?") == "task: search result | query: where is it?"


def test_the_indexer_embeds_documents_with_the_document_prompt() -> None:
    assert ItemCorpusIndexer.embed_text("gist", "body") == document_embedding_text("gist", "body")


class RecordingEmbedder:
    def __init__(self) -> None:
        self.texts: List[str] = []

    def embed(self, texts: List[str]) -> List[List[float]]:
        self.texts.extend(texts)
        return [[1.0, 0.0] for _ in texts]


class EmptyIndex:
    def search(self, vector, breadth, allowed):  # noqa: ANN001 — 대본
        return []


def test_the_indexer_search_embeds_the_query_with_the_query_prompt() -> None:
    embedder = RecordingEmbedder()
    indexer = ItemCorpusIndexer.__new__(ItemCorpusIndexer)
    indexer._embedder = embedder  # type: ignore[attr-defined]
    indexer._index = EmptyIndex()  # type: ignore[attr-defined]
    indexer.search("ledger merge", breadth=None)  # type: ignore[arg-type]
    assert embedder.texts == [query_embedding_text("ledger merge")]


def test_the_generation_names_the_new_model_and_format() -> None:
    assert MEASURED_MODEL == "embeddinggemma-2:270m-q8_0-text"
    assert EMBED_TEXT_FORMAT == "gemma-title-text-v1"
    assert embedder_generation() == "embeddinggemma-2:270m-q8_0-text|gemma-title-text-v1"
    assert embedder_generation() != "some-embedding:278m|item-gist-body-v1"


def test_the_embedding_help_names_the_measured_model() -> None:
    text = (ROOT / "src/lninstallbase/help_topics/embedding.txt").read_text(encoding="utf-8")
    assert re.search(re.escape(f"ollama pull {MEASURED_MODEL}"), text)
