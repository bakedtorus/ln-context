"""installer_environment — the one place an installer entry reads the process environment.

The installer's entries (the whole installation and each module installer) read the environment once, here, and pass
the mapping on as an argument; no installer step reads ``os.environ`` itself.

Module boundary: standard library only.
"""

from __future__ import annotations

import os
from typing import Mapping


def process_environment() -> Mapping[str, str]:
    """프로세스 환경의 읽기 뷰 — 설치기 진입점이 «환경을 받아야» 할 때 부르는 한 자리."""
    return os.environ


__all__ = ["process_environment"]
