"""The embedding cache and its module boundary.

* ``build_ollama_embedder`` answers a held text from the cache beside the store and reaches no server for it;
* the search layer's cache modules do not import lnsealedrecord, and lnsealedrecord imports none of the packages above
  it; with lnsealedrecord blocked the cache and the memoizing embedder still stand.
"""

from __future__ import annotations

import ast
import subprocess
import sys
from pathlib import Path
from typing import List

import pytest

from lncontext.body.corpus_assembly import MEASURED_DIMENSION, build_ollama_embedder, embedder_generation
from lncontext.search.embedding_memo import EmbeddingMemo

SRC = Path(__file__).resolve().parents[2] / "src"
UNREACHABLE = "http://127.0.0.1:9"


def test_a_held_text_is_answered_from_the_cache(tmp_path: Path) -> None:
    cache_path = str(tmp_path / "embed_cache.sqlite3")
    vector = [0.5] * MEASURED_DIMENSION
    EmbeddingMemo(cache_path, embedder_generation(), MEASURED_DIMENSION).learn([("held", vector)])
    embedder = build_ollama_embedder(cache_path, lambda: UNREACHABLE)
    assert embedder.embed(["held"]) == [vector]


def _imports_of(path: Path) -> set:
    found: set[str] = set()
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Import):
            found.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            found.add(node.module)
    return found


def _modules_importing(package: Path, root: str) -> List[str]:
    return sorted(
        path.relative_to(SRC).as_posix()
        for path in package.rglob("*.py")
        if any(name == root or name.startswith(root + ".") for name in _imports_of(path))
    )


EMBED_CACHE_MODULES = ("embedding_cache.py", "embedding_codec.py", "embedding_memo.py", "memoizing_embedder.py")


def test_the_search_layer_imports_no_record_layer() -> None:
    search = SRC / "lncontext" / "search"
    for name in EMBED_CACHE_MODULES:
        assert not any(
            imported == "lnsealedrecord" or imported.startswith("lnsealedrecord.")
            for imported in _imports_of(search / name)
        ), name


def test_the_record_layer_imports_nothing_above_it() -> None:
    assert _modules_importing(SRC / "lnsealedrecord", "lncontext") == []


_BLOCKER = """
import importlib.abc, sys
class Block(importlib.abc.MetaPathFinder):
    def find_spec(self, name, path, target=None):
        if name == {blocked!r} or name.startswith({blocked!r} + "."):
            raise ImportError("blocked for the boundary test: " + name)
        return None
sys.meta_path.insert(0, Block())
"""


def _run_blocked(blocked: str, body: str, tmp_path: Path) -> subprocess.CompletedProcess:
    script = _BLOCKER.format(blocked=blocked) + body
    return subprocess.run(
        [sys.executable, "-c", script, str(tmp_path)], capture_output=True, text=True, timeout=120,
        env={"PYTHONPATH": str(SRC), "PATH": "/usr/bin:/bin"}, encoding="utf-8"
    )


def test_with_the_record_layer_blocked_the_plain_cache_and_the_memoizing_embedder_stand(tmp_path: Path) -> None:
    done = _run_blocked("lnsealedrecord", """
from lncontext.search.embedding_memo import EmbeddingMemo
from lncontext.search.memoizing_embedder import MemoizingEmbedder
class Inner:
    def embed(self, texts):
        return [[0.5, 0.25] for _ in texts]
memo = EmbeddingMemo(sys.argv[1] + "/embed_cache.sqlite3", "g", 2)
embedder = MemoizingEmbedder(Inner(), memo)
assert embedder.embed(["a"]) == [[0.5, 0.25]]
assert memo.known(["a"]) == {"a": [0.5, 0.25]}
assert not any(name.startswith("lnsealedrecord") for name in sys.modules)
print("plain-ok")
""", tmp_path)
    assert done.returncode == 0, done.stderr
    assert "plain-ok" in done.stdout


def test_the_cache_connection_does_not_wait_for_a_lock(tmp_path: Path) -> None:
    """the cache beside a store is written by the store's owner alone, so its connection waits for nothing."""
    import sqlite3

    from lncontext.search.embedding_codec import open_cache_connection

    path = str(tmp_path / "embed_cache.sqlite3")
    connection = open_cache_connection(path, ("CREATE TABLE IF NOT EXISTS t (x)",))
    peer = sqlite3.connect(path, timeout=0.0)
    try:
        assert connection.execute("PRAGMA busy_timeout").fetchone()[0] == 0
        assert connection.execute("PRAGMA journal_mode").fetchone()[0] == "wal"
        peer.execute("BEGIN IMMEDIATE")
        with pytest.raises(sqlite3.OperationalError, match="locked|busy"):
            connection.execute("INSERT INTO t VALUES (1)")
        peer.rollback()
        connection.execute("INSERT INTO t VALUES (1)")
        connection.commit()
    finally:
        peer.close()
        connection.close()
