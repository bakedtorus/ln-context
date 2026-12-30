"""MapCacheFile — 저장소 **옆**에 눕는 산문 캐시.

``.ln_context/map_cache.jsonl`` — 한 줄이 한 편이다. **쓰는 것은 압축기 하나**이고
본체의 응답 조립은 읽기만 한다. DB 표가 아닌 이유는 사고 열과 같다(:mod:`~lncontext.
surface.fault_log`): 이 파일은 재생성 가능한 파생물이라 단일 라이터 큐·판 열·백업
어디에도 들 이유가 없고, 들면 «다시 만들면 그만인 것»이 저장소의 무게를 진다.

★**없으면 층이 안 설 뿐이다**: 파일이 없거나 비면 산문 층이 서지 않고 응답의
꼴은 그대로다(해상도 하나가 빠지는 것 = 부재는 병이 아니다). 그러나 **줄이 깨진
것은 다른 사실**이라 그 줄은 loud하게 버려진다 — 조용히 넘기면 «왜 이 묶음만 지도가
없나»가 원인 없이 보인다.

★**쓰기는 원자적이다**: 압축기가 같은 파일을 다시 쓰는 동안 본체가 읽을 수 있으므로,
임시 파일에 전량을 쓰고 ``os.replace`` 로 갈아 끼운다 — 반쯤 쓰인 캐시가 읽히는
창을 아예 없앤다.

★**갱신은 잠금 아래 «지금의 파일»을 읽는다**: 한 편을 눕히는 일은
읽고·고치고·되쓰기라, 두 공급자가 겹치면 뒤에 되쓴 쪽이 앞의 편을 지운다. 그래서
``replace`` 는 캐시 옆 sidecar 잠금을 잡은 채 그 순간의 파일을 읽어 한 항만 바꾸고,
전량 되쓰기는 잠금 밖에서 부를 수 없는 내부 함수다.
"""

from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Dict, Optional, Sequence

from lnportableio.file_lock import exclusive_file_lock
from lncontext.maps.map_cache_entry import MapCacheEntry
from lnportableio.replacing_file import DURABILITY_NONE, replace_text
from lnportableio.text_file import read_text

logger = logging.getLogger(__name__)

CACHE_FILE_NAME = "map_cache.jsonl"

# 압축기의 갱신 대기 — 한 편의 되쓰기는 밀리초라 이 시한은 «다른 공급자가 죽은 채
# 잠금을 쥐고 있다»를 잡는 값이다. 넘기면 TimeoutError 가 그대로 올라 실행이 크게 멈춘다.
CACHE_LOCK_SECONDS = 10.0


class MapCacheFile:
    """산문 캐시 한 자리 — 없는 자리(메모리 저장소)면 조용히 없다."""

    def __init__(self, path: Optional[Path]) -> None:
        self._path = path

    @classmethod
    def beside(cls, database_path: str) -> "MapCacheFile":
        """저장소 파일 **옆**에 선다 — ``:memory:`` 면 자리가 없다(파일이 없다)."""
        if not database_path or database_path.startswith(":"):
            return cls(None)
        return cls(Path(database_path).resolve().parent / CACHE_FILE_NAME)

    def path_text(self) -> Optional[str]:
        return None if self._path is None else str(self._path)

    def exists(self) -> bool:
        return self._path is not None and self._path.exists()

    # ------------------------------------------------------------------ 읽기

    def load(self) -> Dict[str, MapCacheEntry]:
        """bundle_key → 항. **같은 키의 뒤 줄이 앞 줄을 덮는다**(마지막이 현행).

        파일이 없거나 비면 빈 사전이다 — 그것이 «산문 층이 아직 없다»의 정상
        형태다. 못 읽은 줄은 세어서 loud 로그로 뜬다.
        """
        if self._path is None or not self._path.exists():
            return {}
        found: Dict[str, MapCacheEntry] = {}
        broken = 0
        for line in read_text(self._path).splitlines():
            if not line.strip():
                continue
            try:
                payload = json.loads(line)
                entry = MapCacheEntry.from_dict(payload)
            except (ValueError, TypeError) as bad:
                broken += 1
                logger.error(
                    "unreadable line in the prose cache — %s (%s) · that "
                    "bundle's map is left out of this response",
                    self._path,
                    bad,
                )
                continue
            found[entry.bundle_key] = entry
        logger.debug(
            "prose cache — %d pieces loaded (%d unreadable lines) · %s",
            len(found),
            broken,
            self._path,
        )
        return found

    # ------------------------------------------------------------------ 쓰기

    def replace(self, entry: MapCacheEntry) -> None:
        """한 편을 눕힌다 — **같은 bundle_key의 옛 항은 교체되고 다른 편은 남는다**.

        압축기의 문이다(본체는 이 문을 부르지 않는다). 자리가 없으면 그 자리에서
        올린다 — 낳은 산문을 못 눕히는 것은 조용히 지나갈 일이 아니다. 잠금 아래
        그 순간의 파일을 읽으므로 다른 공급자가 그 사이 눕힌 편이 지워지지 않는다.
        """
        path = self._require_place()
        with exclusive_file_lock(self._lock_path(path), timeout=CACHE_LOCK_SECONDS):
            entries = self.load()
            entries[entry.bundle_key] = entry
            self._write_all(tuple(entries.values()))

    def _lock_path(self, path: Path) -> Path:
        return path.with_suffix(".lock")

    def _write_all(self, entries: Sequence[MapCacheEntry]) -> None:
        """전량을 원자적으로 갈아 끼운다(임시 파일 → ``os.replace``) — **잠금 아래에서만**."""
        path = self._require_place()
        path.parent.mkdir(parents=True, exist_ok=True)
        lines = [
            json.dumps(entry.as_dict(), ensure_ascii=False) for entry in entries
        ]
        replace_text(path, "".join(line + "\n" for line in lines), durability=DURABILITY_NONE, mode=0o600)
        logger.info(
            "prose cache replaced — %d pieces · %s", len(lines), path
        )

    def _require_place(self) -> Path:
        if self._path is None:
            raise ValueError(
                "the prose cache has no place; it can only stand next "
                "to a file store"
            )
        return self._path
