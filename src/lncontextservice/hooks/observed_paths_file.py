"""ObservedPathsFile — 저장소 옆의 **파일 접근 관측 열** (``observed_paths.jsonl``).

``PostToolUse`` 훅이 append 하고 ``SessionStart`` 조립기가 읽는다. 둘은 다른
프로세스라 창구가 파일뿐이다(:class:`~lncontextservice.surface.compaction_mark.
CompactionMark` 와 같은 사정).

★**append 의 실패는 전파하지 않는다**: 관측은 내구 기록이 아니라 운용 파일이고,
한 줄을 잃으면 그 파일은 다음 접근이 다시 관측한다 — 가라앉는 것이 없으므로
폴백 금지의 위반이 아니다. 못 적은 사실 자체는 일지가 크게 말한다.

★**주입과 접기는 경로·행위별 최신을 남긴다**: 읽기 후보·읽음·성공 쓰기·패치
시도를 구별해 마지막 성공 쓰기가 이후 읽기에 가려지지 않게 한다.
경로별 최신 하나를 묻는 기존 조회도 유지한다. 조회는 파일을 한 번 읽어 역순으로
걷는다. 호출 식별자가 있는 줄의 중복 제거와 접기는 같은 파일 잠금을 문다.

★**커지면 그 자리에서 접는다**(:meth:`compact_if_large`): 파일이 자라는 것은
정상이고 줄어드는 자리는 여기 하나다. 접기는 **원자적**이다(임시 파일 →
:func:`os.replace`) — 완성된 목록만 보이도록 한다. 별도 잠금 파일이
읽기→교체 사이 append 유실을 막고, 교체 뒤 append는 새 파일로 이어진다.

★**접기는 세션별이다**: 구분 키는 (출처, 호스트, session_id)이고
범위마다 최근 :data:`COMPACTION_KEEP_PATHS` 개 경로와 경로별 행위의 마지막 관측을
남긴다. legacy(귀속 없는 옛 줄)는 별도 구획으로 같은 한도를 받는다. 그래서 B 가
수천 경로를 만져도 A 의 최근 관측이 전역 경로 중복 제거로 사라지지 않는다. 남긴
줄은 원래 append 차례를 지킨다. 세션 수 상한·TTL 로 세션을 통째 지우지 않는다 —
그 정책은 별도 설계의 몫이고 epoch 축출을 관측 삭제로 재사용하지 않는다. 문턱을
넘긴 채 줄지 않는 파일에서 매 공급마다 재작성을 반복하지 않도록, 마지막 접기 뒤의
줄 수를 체크포인트로 두고 새 append 가 문턱만큼 쌓였을 때만 다음 접기를 허용한다.
"""

from __future__ import annotations

import json
import logging
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, Iterator, List, Optional, Sequence, Set, Tuple

from lncontextservice.hooks.observed_path import ObservedPath
from lnportableio.file_lock import exclusive_file_lock
from lnportableio.replacing_file import DURABILITY_NONE, replace_text
from lnportableio.text_file import open_text, read_text, read_text_replacing_undecodable, write_text

logger = logging.getLogger(__name__)

OBSERVED_FILE_NAME = "observed_paths.jsonl"
# 접기 체크포인트 — 마지막 접기 뒤 남긴 줄 수(다음 접기의 허용 기준).
CHECKPOINT_FILE_NAME = "observed_paths.fold"

# 스냅샷의 상태 — 파일 부재·정상 빈 결과·읽기 실패를 가른다.
SNAPSHOT_OK = "ok"
SNAPSHOT_ABSENT = "absent"
SNAPSHOT_UNREADABLE = "unreadable"

# 접기의 문턱 — 줄 수로 잰다(바이트로 재면 경로 길이에 따라 문턱이 흔들린다).
# 값의 근거: 경로별 최신만 남기므로 접힌 뒤의 크기는 «만진 파일의 가짓수»이고,
# 한 프로젝트에서 그 수는 수백을 넘기 어렵다. 그보다 한 자리 큰 곳에 문턱을
# 두면 접기가 드물게 돌면서도 파일이 무한정 자라지 않는다.
COMPACTION_LINE_THRESHOLD = 4000

# 접은 뒤에 남기는 경로 가짓수. **주입 상한(:data:`~lncontextservice.hooks.warm_supply.
# RECENT_PATH_LIMIT`)과 다른 수다** — 주입은 «지금 보여 줄 N개»이고 이쪽은 «파일에
# 남겨 둘 전부»다. 둘을 같게 두면 접기가 주입 밖의 이력을 통째로 버려, 접힌 직후의
# 목록이 스무 줄에서 다시 자라기 시작한다.
COMPACTION_KEEP_PATHS = 1000


@dataclass(frozen=True)
class ObservationSnapshot:
    """파일 한 번 읽기의 결과 — 적힌 차례의 관측 전량·못 읽은 줄 수·상태."""

    entries: Tuple[ObservedPath, ...]
    damaged: int
    status: str
    detail: str = ""

    def is_readable(self) -> bool:
        return self.status != SNAPSHOT_UNREADABLE


def scope_key(one: ObservedPath) -> Tuple[str, str, str]:
    """접기·중복 제거의 구분 키 — 범위가 있으면 그 셋, legacy 는 빈 출처·호스트에 원 세션."""
    scope = one.scope()
    if scope is None:
        return ("", "", one.session_id)
    return (scope.source_namespace, scope.host, scope.session_id)


def latest_per_path_and_op(
    entries: Sequence[ObservedPath], keep_paths: int,
    exclude_paths: Sequence[str] = (),
) -> Tuple[ObservedPath, ...]:
    """한 범위의 관측 열 → 최근 *keep_paths* 개 경로의 행위별 마지막 관측(최신 → 오래된 순).

    append 차례의 역순으로 걷는다 — 나중 읽기가 성공 쓰기를 지우지 않는다.
    *exclude_paths* 는 경로 슬롯을 차지하지 않는다(현재 구획에 이미 실린 경로).
    """
    if keep_paths < 1:
        raise ValueError("recent path limit must be positive")
    excluded = set(exclude_paths)
    paths: Set[str] = set()
    seen: Set[Tuple[str, str]] = set()
    found: List[ObservedPath] = []
    for one in reversed(entries):
        if one.path in excluded:
            continue
        if one.path not in paths:
            if len(paths) >= keep_paths:
                continue
            paths.add(one.path)
        key = (one.path, one.op)
        if key not in seen:
            seen.add(key)
            found.append(one)
    return tuple(found)


class ObservedPathsFile:
    """관측 열 한 자리 — 없는 자리(메모리 저장소)면 조용히 없다."""

    def __init__(self, path: Optional[Path]) -> None:
        self._path = path

    @classmethod
    def beside(cls, database_path: str) -> "ObservedPathsFile":
        """저장소 파일 **옆**에 선다 — ``:memory:`` 면 자리가 없다."""
        if not database_path or database_path.startswith(":"):
            return cls(None)
        return cls(Path(database_path).resolve().parent / OBSERVED_FILE_NAME)

    def path_text(self) -> Optional[str]:
        return None if self._path is None else str(self._path)

    def exists(self) -> bool:
        return self._path is not None and self._path.exists()

    # ------------------------------------------------------------------ 훅

    def append(
        self, observed: ObservedPath, timeout_seconds: Optional[float] = None,
    ) -> Optional[str]:
        """관측 한 줄 — 못 적었으면 그 사유(부르는 쪽이 일지에 싣는다).

        **예외를 밖으로 내보내지 않는다**(모듈 도크): 관측 하나를 못 적었다고
        도구 호출 뒤에 실패가 튀면, 잃는 것(한 줄)보다 무는 것(사용자 턴)이
        크다.
        """
        if self._path is None:
            return None
        try:
            self._path.parent.mkdir(parents=True, exist_ok=True)
            with self._locked(timeout_seconds):
                if observed.session_id and observed.tool_use_id:
                    if any(
                        self._same_call(one, observed) for one in self._entries()[0]
                    ):
                        return None
                line = json.dumps(observed.as_dict(), ensure_ascii=False)
                with open_text(self._path, "a") as sink:
                    sink.write(line + "\n")
            return None
        except Exception as unwritable:  # noqa: BLE001 — 도크의 그 자리다.
            return f"the observation could not be written — {self._path}: {unwritable}"

    @staticmethod
    def _same_call(left: ObservedPath, right: ObservedPath) -> bool:
        """완료 이벤트 재전달만 접는다 — 다른 파일·결과·세션·출처는 따로 남는다."""
        return (
            scope_key(left),
            left.turn_id,
            left.tool_use_id,
            left.tool_name,
            left.path,
            left.op,
            left.outcome,
        ) == (
            scope_key(right),
            right.turn_id,
            right.tool_use_id,
            right.tool_name,
            right.path,
            right.op,
            right.outcome,
        )

    @contextmanager
    def _locked(self, timeout_seconds: Optional[float] = None) -> Iterator[None]:
        """rename되지 않는 같은 잠금 파일을 append와 접기가 함께 문다.

        기본은 무제한 대기다 — 짧은 훅이지만 장부를 잃는 것보다 기다리는 게 싸다.
        통합 진입점은 남은 시간을 주고, 못 얻으면 그 실패가 사유
        문장으로 돌아간다.
        """
        if self._path is None:
            yield
            return
        with exclusive_file_lock(self._path.with_suffix(".lock"), timeout=timeout_seconds):
            yield

    # ---------------------------------------------------------------- 조립기

    def latest_per_path(self, limit: int) -> Tuple[ObservedPath, ...]:
        """경로별 최신 상위 *limit* 건(최신 → 오래된 순).

        못 읽는 줄은 **버리고 계속 간다** — 한 줄이 깨졌다고 목록 전체가 사라지면
        주입이 통째로 빈다. 몇 줄을 버렸는지는 :meth:`damaged` 가 답한다.
        """
        if limit < 1:
            raise ValueError(f"the recent-list limit has to be 1 or more: {limit}")
        found: List[ObservedPath] = []
        seen: Dict[str, None] = {}
        for observed in reversed(self._entries()[0]):
            if observed.path in seen:
                continue
            seen[observed.path] = None
            found.append(observed)
            if len(found) >= limit:
                break
        return tuple(found)

    def damaged(self) -> int:
        """못 읽은 줄 수 — 0이 아니면 일지가 그 사실을 말한다."""
        return self._entries()[1]

    def recent_accesses(self, limit: int) -> Tuple[ObservedPath, ...]:
        """최근 limit개 경로의 행위별 마지막 사실 — 범위를 가르지 않는 전역 조회(옛 문).

        세션별 공급은 이 문을 쓰지 않는다 — :meth:`snapshot` 을 한 번 읽고
        범위를 먼저 가른 뒤 :func:`latest_per_path_and_op` 를 범위마다 적용한다.
        """
        return latest_per_path_and_op(self._entries()[0], limit)

    def snapshot(self) -> ObservationSnapshot:
        """파일 한 번 읽기 — 관측 전량과 상태(부재·정상·읽기 실패)를 가른다."""
        if self._path is None or not self._path.exists():
            return ObservationSnapshot((), 0, SNAPSHOT_ABSENT)
        try:
            raw = read_text_replacing_undecodable(self._path)
        except OSError as unreadable:
            return ObservationSnapshot((), 0, SNAPSHOT_UNREADABLE, str(unreadable))
        entries, damaged = self._parsed(raw)
        return ObservationSnapshot(entries, damaged, SNAPSHOT_OK)

    def line_count(self) -> int:
        """적힌 줄 수 — 접기의 문턱이 이걸 본다."""
        if self._path is None or not self._path.exists():
            return 0
        try:
            return sum(
                1
                for line in read_text_replacing_undecodable(self._path).splitlines()
                if line.strip()
            )
        except OSError:
            return 0

    def compact_if_large(
        self,
        keep: int = COMPACTION_KEEP_PATHS,
        threshold: int = COMPACTION_LINE_THRESHOLD,
    ) -> Optional[str]:
        """커져 있으면 범위마다 경로별 최신 *keep* 건으로 접는다 — 접었으면 그 사연.

        접을 필요가 없거나 자리가 없으면 ``None``. 실패도 ``None``이 아니라
        사연으로 답한다(부르는 쪽이 일지에 싣는다) — 접기의 실패는 주입을 안
        막으므로 여기서 올리지 않는다. 잠금 안에서 최신 원본을 다시 읽어 접고,
        체크포인트(마지막 접기 뒤의 줄 수)보다 문턱만큼 더 쌓였을 때만 다시 접는다.
        """
        if self._path is None:
            return None
        count = self.line_count()
        if count <= threshold:
            return None
        try:
            with self._locked():
                checkpoint = self._checkpoint()
                if checkpoint is not None and count < checkpoint + threshold:
                    return None
                entries, _damaged = self._entries()
                kept = fold_per_scope(entries, keep)
                self._rewrite(kept)
                self._write_checkpoint(len(kept))
            scopes = len({scope_key(one) for one in kept})
            logger.info(
                "observation log folded — %d lines -> %d lines across %d session scopes",
                count, len(kept), scopes,
            )
            return (
                f"folded the observation log — {count} lines -> "
                f"{len(kept)} lines (latest {keep} paths per session scope, "
                f"{scopes} scopes) · {self._path}"
            )
        except Exception as unwritable:  # noqa: BLE001 — 접기는 주입을 안 막는다.
            return (
                f"the observation log could not be folded — {self._path}: {unwritable}"
            )

    def _checkpoint_path(self) -> Optional[Path]:
        return None if self._path is None else self._path.with_name(CHECKPOINT_FILE_NAME)

    def _checkpoint(self) -> Optional[int]:
        path = self._checkpoint_path()
        if path is None or not path.exists():
            return None
        try:
            return int(read_text(path).strip() or "0")
        except (OSError, ValueError):
            return None

    def _write_checkpoint(self, lines: int) -> None:
        path = self._checkpoint_path()
        if path is None:
            return
        try:
            write_text(path, str(lines))
        except OSError as unwritable:
            logger.warning("observation fold checkpoint could not be written — %s", unwritable)

    # ------------------------------------------------------------------ 내부

    def _entries(self) -> Tuple[Tuple[ObservedPath, ...], int]:
        """적힌 차례 그대로의 관측 전량 + 못 읽은 줄 수."""
        if self._path is None or not self._path.exists():
            return (), 0
        try:
            raw = read_text_replacing_undecodable(self._path)
        except OSError:
            return (), 0
        return self._parsed(raw)

    @staticmethod
    def _parsed(raw: str) -> Tuple[Tuple[ObservedPath, ...], int]:
        found: List[ObservedPath] = []
        damaged = 0
        for line in raw.splitlines():
            if not line.strip():
                continue
            try:
                found.append(ObservedPath.from_dict(json.loads(line)))
            except (ValueError, TypeError):
                damaged += 1
        return tuple(found), damaged

    def _rewrite(self, entries: Sequence[ObservedPath]) -> None:
        """남길 것 전량으로 갈아 끼운다(임시 파일 → :func:`os.replace`)."""
        if self._path is None:
            raise ValueError(
                "the observation log has no site — it only stands beside a file store"
            )
        path = self._path
        path.parent.mkdir(parents=True, exist_ok=True)
        replace_text(path, "".join(json.dumps(entry.as_dict(), ensure_ascii=False) + "\n" for entry in entries),
                     durability=DURABILITY_NONE, mode=0o600)


def fold_per_scope(
    entries: Sequence[ObservedPath], keep: int = COMPACTION_KEEP_PATHS,
) -> Tuple[ObservedPath, ...]:
    """범위마다 최근 *keep* 개 경로의 행위별 마지막 관측만 남기고 append 차례를 지킨다."""
    grouped: Dict[Tuple[str, str, str], List[ObservedPath]] = {}
    for one in entries:
        grouped.setdefault(scope_key(one), []).append(one)
    survivors: Set[int] = set()
    for members in grouped.values():
        kept = latest_per_path_and_op(members, keep)
        survivors.update(id(one) for one in kept)
    return tuple(one for one in entries if id(one) in survivors)
