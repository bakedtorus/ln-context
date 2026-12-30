"""MapDemandFile — 저장소 옆의 **수요 목록**.

``.ln_context/map_demand.jsonl`` — 본체가 append 하고 압축기가 소비 후 다시 쓴다.
**중복은 허용**된다: 같은 묶음이 여러 응답의 꼬리에 서면 그만큼 줄이 늘고, 그 줄을
접는 것은 압축기의 dedup이다. 접는 자리를 쓰는 쪽에 두면 본체가 이 파일을 읽어야
하고, 그 읽기는 응답 경로의 비용이 된다.

★**append 의 실패는 전파하지 않는다**: 수요는 내구 기록이 아니라 운용 파일이고,
잃어도 다음 조회가 같은 꼬리에서 재생한다 — 가라앉는 것이 없으므로 폴백 금지(rule
13)의 위반이 아니다. 못 적은 사실 자체는 loud하게 뜬다.

★**소비는 다시 쓰기다**: 압축기가 채운 줄을 지우는 길이 «남은 것 전량을 다시 쓰기»
하나뿐이라, 반쯤 지워진 목록이 남는 창이 없다(캐시와 같은 원자적 갈아 끼우기).

★**덧붙임과 소비는 같은 잠금을 잡는다**: 소비의 되쓰기가 파일을 갈아
끼우는 순간 다른 프로세스가 옛 파일에 덧붙이면 그 줄은 갈아 끼워진 파일과 함께
사라진다. 그래서 둘 다 sidecar 잠금 아래 돌고, 소비는 실행 초의 사본이 아니라
잠금 아래 읽은 «지금의 파일»에서 **채운 줄만** 걷어 낸다 — 같은 묶음의 새 주소
수요는 남는다.
"""

from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Iterable, List, Optional, Sequence, Tuple

from lnportableio.file_lock import exclusive_file_lock
from lncontext.maps.map_cache_file import CACHE_LOCK_SECONDS
from lncontext.maps.map_demand_entry import MapDemandEntry
from lnportableio.replacing_file import DURABILITY_NONE, replace_text
from lnportableio.text_file import open_text, read_text

logger = logging.getLogger(__name__)

DEMAND_FILE_NAME = "map_demand.jsonl"

# 본체의 응답 경로가 기다리는 상한 — 수요는 잃어도 다음 조회가 재생하므로(모듈 도크)
# 짧게 기다리고, 넘기면 예외 없이 크게 로그한다.
APPEND_LOCK_SECONDS = 1.0
# 압축기의 소비 대기 — 캐시의 갱신 대기와 같은 뜻(죽은 공급자가 쥔 잠금을 잡는 시한)이고, 넘기면 TimeoutError 가
# 그대로 올라간다.
CONSUME_LOCK_SECONDS = CACHE_LOCK_SECONDS


class MapDemandFile:
    """수요 목록 한 자리 — 없는 자리(메모리 저장소)면 조용히 없다."""

    def __init__(self, path: Optional[Path]) -> None:
        self._path = path

    @classmethod
    def beside(cls, database_path: str) -> "MapDemandFile":
        """저장소 파일 **옆**에 선다 — ``:memory:`` 면 자리가 없다."""
        if not database_path or database_path.startswith(":"):
            return cls(None)
        return cls(Path(database_path).resolve().parent / DEMAND_FILE_NAME)

    def path_text(self) -> Optional[str]:
        return None if self._path is None else str(self._path)

    def exists(self) -> bool:
        return self._path is not None and self._path.exists()

    # ------------------------------------------------------------------ 본체

    def append(self, entry: MapDemandEntry) -> None:
        """수요 한 줄 — **어떤 예외도 밖으로 내보내지 않는다**(모듈 도크)."""
        if self._path is None:
            return
        try:
            self._path.parent.mkdir(parents=True, exist_ok=True)
            line = json.dumps(entry.as_dict(), ensure_ascii=False)
            with exclusive_file_lock(
                self._lock_path(), timeout=APPEND_LOCK_SECONDS
            ):
                with open_text(self._path, "a") as sink:
                    sink.write(line + "\n")
        except Exception as unwritable:  # noqa: BLE001 — 도크의 그 자리다.
            logger.error(
                "could not append the map demand — %s (%s) · the next "
                "lookup regenerates this demand from the same tail",
                self._path,
                unwritable,
            )

    # ---------------------------------------------------------------- 압축기

    def load(self) -> Tuple[MapDemandEntry, ...]:
        """적힌 차례 그대로의 수요 전량(중복 포함) — 못 읽은 줄은 loud하게 버린다."""
        if self._path is None or not self._path.exists():
            return ()
        found: List[MapDemandEntry] = []
        for line in read_text(self._path).splitlines():
            if not line.strip():
                continue
            try:
                found.append(MapDemandEntry.from_dict(json.loads(line)))
            except (ValueError, TypeError) as bad:
                logger.error(
                    "unreadable line in the map demand — %s (%s)",
                    self._path,
                    bad,
                )
        return tuple(found)

    def consume(self, satisfied: Iterable[Tuple[str, str]]) -> int:
        """채운 수요를 걷어 낸다 — ``(bundle_key, content_address)`` 가 **정확히**
        같은 줄만. 잠금 아래 지금의 파일을 읽으므로 그 사이 본체가 덧붙인 수요와
        같은 묶음의 새 주소 수요는 남는다. 걷어 낸 줄 수를 돌려준다.
        """
        if self._path is None:
            raise ValueError(
                "the map demand has no place; it can only stand next "
                "to a file store"
            )
        wanted = set(satisfied)
        with exclusive_file_lock(self._lock_path(), timeout=CONSUME_LOCK_SECONDS):
            current = self.load()
            remaining = tuple(
                entry for entry in current
                if (entry.bundle_key, entry.content_address) not in wanted
            )
            removed = len(current) - len(remaining)
            if removed:
                self._rewrite(remaining)
        logger.debug(
            "map demand consumed — %d line(s) removed · %s", removed, self._path
        )
        return removed

    def _lock_path(self) -> Path:
        assert self._path is not None
        return self._path.with_suffix(".lock")

    def _rewrite(self, entries: Sequence[MapDemandEntry]) -> None:
        """남은 수요 전량으로 갈아 끼운다(임시 파일 → ``os.replace``) — **잠금 아래에서만**."""
        assert self._path is not None
        path = self._path
        path.parent.mkdir(parents=True, exist_ok=True)
        lines = [
            json.dumps(entry.as_dict(), ensure_ascii=False) for entry in entries
        ]
        replace_text(path, "".join(line + "\n" for line in lines), durability=DURABILITY_NONE, mode=0o600)
        logger.info(
            "map demand replaced — %d remaining · %s", len(lines), path
        )
