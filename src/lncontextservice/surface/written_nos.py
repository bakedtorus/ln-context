"""written_nos — 세션이 쓴 node 번호 목록의 **규칙 하나**.

세션별 상태의 한 칸 ``written_nos`` 는 그 세션이 쓴 node 번호를 쓴 차례대로 든다.
새 node 를 commit 하거나 기존 node 의 새 판을 등록하는 문이 성공하면 그 번호를 맨
뒤에 넣고, 이미 있던 번호는 맨 뒤로 옮기며, :data:`SESSION_WRITTEN_NOS_MAX` 를
넘으면 가장 오래된 것부터 버린다. 결속 전의 쓰기를 모으는 ``pending_written_nos``
도 같은 규칙이고, 결속 때 그 세션의 목록 뒤에 붙는다(:func:`joined`).

이 모듈은 **목록의 규칙만** 진다 — 목록이 어디에 사는가(MCP 서버는 세션 운용 파일,
Hermes 는 플러그인 프로세스 메모리)는 부르는 쪽의 일이다. 두 자리가 같은 함수를 불러야
상한·이동의 규칙이 자리마다 갈리지 않는다.
"""

from __future__ import annotations

from typing import Iterable, Sequence, Tuple

# 세션마다 기억하는 쓴 번호의 상한.
SESSION_WRITTEN_NOS_MAX = 64


def with_written(nos: Sequence[int], item_no: int, cap: int = SESSION_WRITTEN_NOS_MAX) -> Tuple[int, ...]:
    """*item_no* 를 맨 뒤에 둔 목록 — 이미 있으면 옮기고, 상한 *cap* 을 넘으면 앞에서 버린다."""
    kept = [one for one in nos if one != item_no]
    kept.append(int(item_no))
    return tuple(kept[-cap:])


def joined(nos: Sequence[int], pending: Iterable[int]) -> Tuple[int, ...]:
    """*pending* 을 쓴 차례대로 *nos* 뒤에 붙인다 — 한 번호씩 :func:`with_written` 규칙으로."""
    merged: Tuple[int, ...] = tuple(int(one) for one in nos)[-SESSION_WRITTEN_NOS_MAX:]
    for one in pending:
        merged = with_written(merged, int(one))
    return merged


__all__ = ["SESSION_WRITTEN_NOS_MAX", "joined", "with_written"]
