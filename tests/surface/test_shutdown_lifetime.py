"""Disposal must follow the last user, including delayed background work."""
import threading
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import Mock
from types import SimpleNamespace

import pytest

from lnsealedrecord.index_ledger import IndexLedger
from lncontextservice.surface.background_fill import BackgroundIndexFill
from lncontextservice.surface.service_assembly import ServiceAssembly


def test_timeout_preserves_resources_and_retry_finishes(monkeypatch):
    entered, release = threading.Event(), threading.Event()
    context = Mock()
    maintenance = Mock()

    def fill(*args, **kwargs):
        entered.set()
        assert release.wait(5)
        return 0

    monkeypatch.setattr('lncontextservice.surface.background_fill.fill_corpus_index', fill)
    indexer, writer, read = Mock(), Mock(), Mock()
    filling = BackgroundIndexFill(indexer, lambda: context, maintenance=maintenance)
    assembly = ServiceAssembly(writer, read, indexer, Mock(), Mock(), Mock(), filling)
    stop_worker = filling.stop
    monkeypatch.setattr(filling, 'stop', lambda *args: stop_worker(timeout=0))
    filling.start()
    assert entered.wait(5)
    try:
        with pytest.raises(TimeoutError):
            assembly.stop()
        writer.stop.assert_not_called()
        read.close.assert_not_called()
        indexer.close.assert_not_called()
        with pytest.raises(RuntimeError, match='stopping'):
            with assembly.operation():
                pass
    finally:
        release.set()
        stop_worker(timeout=5)
        assembly.stop()
    assembly.stop()
    context.close.assert_called_once()
    writer.stop.assert_called_once()
    read.close.assert_called_once()
    indexer.close.assert_called_once()
    maintenance.consider.assert_not_called()


def test_stop_waits_for_active_surface_call():
    entered, release, stopping = threading.Event(), threading.Event(), threading.Event()
    writer, read, indexer = Mock(), Mock(), Mock()
    assembly = ServiceAssembly(writer, read, indexer, Mock(), Mock(), Mock())

    def operation():
        with assembly.operation():
            entered.set()
            assert release.wait(5)
            read.close.assert_not_called()

    def stop():
        stopping.set()
        assembly.stop()

    with ThreadPoolExecutor(2) as pool:
        call = pool.submit(operation)
        assert entered.wait(5)
        shutdown = pool.submit(stop)
        assert stopping.wait(5)
        try:
            assert not shutdown.done()
            indexer.close.assert_not_called()
        finally:
            release.set()
        call.result(5)
        shutdown.result(5)
    read.close.assert_called_once()


def test_ledger_disposal_rejects_other_threads_stale_tls(tmp_path: Path):
    ledger = IndexLedger(tmp_path / 'index.sqlite3', 'test')
    entered, released = threading.Event(), threading.Event()
    connections = []

    def user():
        ledger.align()
        connections.append(ledger._connection())
        entered.set()
        assert released.wait(5)
        with pytest.raises(RuntimeError, match='disposed'):
            ledger.align()

    with ThreadPoolExecutor(1) as pool:
        future = pool.submit(user)
        assert entered.wait(5)
        try:
            ledger.close_all()
            ledger.close_all()
            with pytest.raises(sqlite3.ProgrammingError, match='closed'):
                connections[0].execute('SELECT 1')
        finally:
            released.set()
        future.result(5)


def test_catalog_refuses_calls_after_stop(tmp_path):
    from surface_stage import SurfaceStage
    from lncontextservice.surface.tool_catalog import build_catalog

    stage = SurfaceStage(str(tmp_path / 'store.sqlite3'))
    catalog = build_catalog(stage.assembly)
    connection = stage.assembly._read_ctx._connection
    stage.close()
    with pytest.raises(sqlite3.ProgrammingError, match='closed'):
        connection.execute('SELECT 1')
    for spec in catalog:
        with pytest.raises(RuntimeError, match='stopping'):
            spec.call({})


def test_registry_retains_failed_shutdown_for_retry():
    from lnhermes.surface_registry import SurfaceRegistry

    registry = SurfaceRegistry()
    failed, healthy = Mock(), Mock()
    failed.stop.side_effect = [TimeoutError('worker alive'), None]
    registry._open['failed'] = SimpleNamespace(assembly=failed)
    registry._open['healthy'] = SimpleNamespace(assembly=healthy)
    with pytest.raises(ExceptionGroup, match='retained'):
        registry.reset()
    assert registry.opened() == ('failed',)
    healthy.stop.assert_called_once()
    registry.reset()
    assert registry.opened() == ()
    assert failed.stop.call_count == 2


def test_background_close_failure_reaches_stop(monkeypatch):
    context, indexer, maintenance = Mock(), Mock(), Mock()
    context.close.side_effect = OSError('close failed')
    monkeypatch.setattr('lncontextservice.surface.background_fill.fill_corpus_index', lambda *a, **k: 0)
    filling = BackgroundIndexFill(indexer, lambda: context, maintenance=maintenance)
    filling.start()
    for _ in range(2):
        with pytest.raises(RuntimeError, match='connection close failed') as error:
            filling.stop(timeout=5)
        assert isinstance(error.value.__cause__, OSError)
    maintenance.consider.assert_not_called()


def test_index_close_waits_for_query_and_refuses_reuse(tmp_path, monkeypatch):
    from surface_stage import stage_settings
    from lnsealedrecord.disk_region_index import DiskRegionIndex
    from lnsealedrecord.index_layout import IndexLayout

    index = DiskRegionIndex(IndexLayout(tmp_path, 'test'), stage_settings().routing())
    entered, release, stopping = threading.Event(), threading.Event(), threading.Event()
    original = IndexLedger.live_items

    def held(ledger):
        entered.set()
        assert release.wait(5)
        return original(ledger)

    monkeypatch.setattr(IndexLedger, 'live_items', held)

    def close():
        stopping.set()
        index.close()

    with ThreadPoolExecutor(2) as pool:
        query = pool.submit(index.live_items)
        assert entered.wait(5)
        shutdown = pool.submit(close)
        assert stopping.wait(5)
        try:
            assert not shutdown.done()
        finally:
            release.set()
        assert query.result(5) == set()
        shutdown.result(5)
    with pytest.raises(RuntimeError, match='closed'):
        index.live_items()
