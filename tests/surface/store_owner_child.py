"""A second OS process that owns a store until told to let go — the child of ``test_store_ownership.py``.

Run as ``python store_owner_child.py <mode> <database path>`` with ``src`` on ``PYTHONPATH``. ``hold`` takes the store
through :func:`lncontext.store.store_ownership.acquire_store`; ``assembly`` opens a whole
:class:`~lncontextservice.surface.service_assembly.ServiceAssembly` on it (with the surface tests' fake embedder). The
child prints ``READY`` once it owns the store, waits until its standard input closes, lets the store go (releases or
stops), prints ``RELEASED`` and exits 0. A failure to own the store prints ``REFUSED <message>`` and exits 3.
"""

from __future__ import annotations

import sys
from pathlib import Path

TESTS = Path(__file__).resolve().parents[1]
for stage in (TESTS / "surface", TESTS):
    if str(stage) not in sys.path:
        sys.path.insert(0, str(stage))

from lncontext.store.store_ownership import StoreAlreadyOwnedError, acquire_store  # noqa: E402


def main(mode: str, database: str) -> int:
    try:
        if mode == "hold":
            hold = acquire_store(database)
            release = hold.release
        elif mode == "assembly":
            from surface_stage import FakeEmbedder, stage_settings

            from lncontextservice.surface.service_assembly import ServiceAssembly

            assembly = ServiceAssembly.open(database_path=database, cache_path=f"{database}.embed-cache",
                                            settings=stage_settings(), embedder=FakeEmbedder())
            release = assembly.stop
        else:
            print(f"unknown mode {mode}", flush=True)
            return 2
    except StoreAlreadyOwnedError as owned:
        print(f"REFUSED {owned}", flush=True)
        return 3
    print("READY", flush=True)
    sys.stdin.read()
    release()
    print("RELEASED", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1], sys.argv[2]))
