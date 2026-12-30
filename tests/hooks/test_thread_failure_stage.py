"""The thread failure stage keeps the call each exception was raised at (the design branch)."""

from __future__ import annotations

import threading

from thread_failure_stage import ThreadFailures


def _write_the_first_byte() -> None:
    raise PermissionError(13, "Permission denied")


def test_a_thread_failure_reports_the_call_it_was_raised_at() -> None:
    failures = ThreadFailures()

    def work() -> None:
        try:
            _write_the_first_byte()
        except BaseException as failed:  # noqa: BLE001 — the stage under test takes it
            failures.record(failed)

    thread = threading.Thread(target=work, name="writer-a")
    thread.start()
    thread.join()
    assert [type(failed) for failed in failures.exceptions] == [PermissionError]
    report = failures.report()
    assert report.startswith("[writer-a] Traceback (most recent call last):")
    assert "in _write_the_first_byte" in report and 'raise PermissionError(13, "Permission denied")' in report
    assert report.rstrip().endswith("PermissionError: [Errno 13] Permission denied")


def test_no_failure_reports_nothing() -> None:
    failures = ThreadFailures()
    assert failures.exceptions == [] and failures.report() == ""
