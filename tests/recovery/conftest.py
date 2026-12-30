"""복구 병합 시험의 무대 경로 — 표면 무대(SurfaceStage·FakeEmbedder)를 그대로 쓴다."""

from __future__ import annotations

import sys
from pathlib import Path

_SURFACE_STAGE = Path(__file__).resolve().parent.parent / "surface"
if str(_SURFACE_STAGE) not in sys.path:
    sys.path.insert(0, str(_SURFACE_STAGE))
