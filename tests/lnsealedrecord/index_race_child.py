"""Deterministic process barriers for index lifecycle regression tests."""
from __future__ import annotations

import sys
from contextlib import contextmanager
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))

from index_stage import open_index, pieces  # noqa: E402


def barrier() -> None:
    print("ready", flush=True)
    if sys.stdin.readline().strip() != "go":
        raise RuntimeError("probe barrier released without go")


def main() -> None:
    mode, directory = sys.argv[1:]
    index = open_index(Path(directory))
    index.covered()
    try:
        if mode == "stale-rebuild":
            # Selection must occur after this wait, inside the acquired lock.
            original = index._access.hold

            @contextmanager
            def wait_before_lock():
                barrier()
                with original():
                    yield

            index._access.hold = wait_before_lock
            try:
                index.rebuild()
            finally:
                index._access.hold = original
        elif mode == "paused-writer":
            original_ledger = index._ledger_now

            def wait_after_selection():
                ledger = original_ledger()
                barrier()
                return ledger

            index._ledger_now = wait_after_selection
            index.admit(999, pieces(999, 1), [[0., 1.]])
            index._ledger_now = original_ledger
        elif mode == "rebuild":
            print("ready", flush=True)
            index.rebuild()
        elif mode.startswith("stress-write-"):
            first = int(mode.rsplit("-", 1)[1])
            for number in range(first, first + 30):
                index.admit(number, pieces(number, 1), [[1., 0.]])
        elif mode == "stress-rebuild":
            for _ in range(15):
                index.rebuild()
        else:
            raise ValueError(mode)
        print("done", flush=True)
    finally:
        index.close()


if __name__ == "__main__":
    main()
