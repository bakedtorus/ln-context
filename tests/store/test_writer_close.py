"""Writer-owned disposal, failure visibility, and submission/stop ordering."""
import sqlite3
import threading
from concurrent.futures import ThreadPoolExecutor

import pytest

from lncontext.store.birth_issuer import BirthIssuer
from lncontext.store.durable_context import DurableContext
from lncontext.store.durable_writer import DurableWriter


class Context(DurableContext):
    def __init__(self, events, failure=None):
        # Like a real writer context (open_database): usable from the thread that stops the writer.
        super().__init__(sqlite3.connect(':memory:', check_same_thread=False), BirthIssuer(lambda: 0, lambda: 0))
        self.events = events
        self.failure = failure
        events.append(('open', threading.get_ident()))

    def close(self):
        self.events.append(('close', threading.get_ident()))
        super().close()
        with pytest.raises(sqlite3.ProgrammingError, match='closed'):
            self._connection.execute('SELECT 1')
        if self.failure is not None:
            raise self.failure


class Operation:
    def __init__(self, action):
        self.action = action

    def is_mutation(self):
        return False

    def apply(self, ctx):
        return self.action(ctx)


def test_owner_closes_once_after_all_accepted_work():
    events = []
    writer = DurableWriter(lambda: Context(events))
    writer.start()
    futures = [writer.submit(Operation(lambda ctx: ctx.events.append(('op', threading.get_ident()))))
               for _ in range(10)]
    writer.stop()
    writer.stop()
    for future in futures:
        future.result(timeout=2)
    assert [kind for kind, _ in events] == ['open'] + ['op'] * 10 + ['close']
    assert len({owner for _, owner in events}) == 1
    assert events[0][1] != threading.get_ident()


@pytest.mark.parametrize('failure', [OSError('close failure'), KeyboardInterrupt('close failure')])
def test_close_failure_is_reported_on_every_stop(failure):
    events = []
    writer = DurableWriter(lambda: Context(events, failure))
    writer.start()
    for _ in range(2):
        with pytest.raises(RuntimeError, match='context close failed') as caught:
            writer.stop()
        assert caught.value.__cause__ is failure
    assert writer.is_out_of_service()
    # the later stop closes the context again for real, and the failure that repeats is reported again.
    assert [kind for kind, _ in events] == ['open', 'close', 'close']


def test_fatal_operation_and_close_failure_both_survive(monkeypatch):
    errors, events = [], []
    monkeypatch.setattr(threading, 'excepthook', lambda args: errors.append(args.exc_value))
    fatal, close_error = SystemExit('operation failed'), OSError('close failed')
    writer = DurableWriter(lambda: Context(events, close_error))

    def fail(ctx):
        raise fatal

    writer.start()
    future = writer.submit(Operation(fail))
    with pytest.raises(SystemExit) as original:
        future.result(timeout=2)
    assert original.value is fatal
    with pytest.raises(RuntimeError) as cleanup:
        writer.stop()
    assert cleanup.value.__cause__ is close_error
    assert errors == [fatal]
    assert [kind for kind, _ in events] == ['open', 'close']


def test_factory_failure_finishes_without_context_or_stop_signal():
    def factory():
        raise OSError('factory failed')

    writer = DurableWriter(factory)
    writer.start()
    writer.stop()
    writer.stop()
    assert writer.is_out_of_service()


def test_concurrent_submit_and_stop_never_leave_accepted_futures_pending():
    events = []
    writer = DurableWriter(lambda: Context(events))
    writer.start()
    barrier = threading.Barrier(9)

    def submit():
        barrier.wait(timeout=5)
        try:
            return writer.submit(Operation(lambda ctx: 42))
        except RuntimeError:
            return None

    def stop():
        barrier.wait(timeout=5)
        writer.stop()

    with ThreadPoolExecutor(9) as pool:
        attempts = [pool.submit(submit) for _ in range(7)]
        stoppers = [pool.submit(stop) for _ in range(2)]
        for attempt in attempts:
            accepted = attempt.result(timeout=5)
            if accepted is not None:
                assert accepted.result(timeout=5) == 42
        for stopper in stoppers:
            stopper.result(timeout=5)
    assert [kind for kind, _ in events] == ['open', 'close']


def test_service_does_not_report_success_after_writer_close_failure():
    from unittest.mock import Mock
    from lncontextservice.surface.service_assembly import ServiceAssembly

    events = []
    writer = DurableWriter(lambda: Context(events, OSError('close failed')))
    writer.start()
    read, index = Mock(), Mock()
    service = ServiceAssembly(writer, read, index, Mock(), Mock(), Mock())
    for _ in range(2):
        with pytest.raises(RuntimeError, match='writer unclosed .*context close failed'):
            service.stop()
    # the read connection and the index are closed even though the writer failed, once each; a retried
    # stop asks only the writer again.
    read.close.assert_called_once()
    index.close.assert_called_once()
    # the retried stop closes the writer's context again for real; it fails again and is reported.
    assert [kind for kind, _ in events] == ['open', 'close', 'close']
