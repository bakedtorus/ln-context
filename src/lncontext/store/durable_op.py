"""durable_op — 라이터 큐에 담기는 자가-형식화 봉투.

★4분리: ``DurableWriter``는 큐 직렬화만(SQL·형식 무지) · **DurableOp**은
(formatter + generic 데이터 포인터)를 안은 봉투(**SQL 무지 타입**) · formatter가
durable SQL 문법·형식을 규정·실행 · 데이터는 이미 generic(완충이 주입서 변환).

라이터가 `op.apply(ctx)`만 호출하므로(ctx=라이터 소유 durable 자원) writer가
스토어·형식에서 풀린다 — 재사용, swap은 op 교체.

★:meth:`is_mutation` 이 지는 몫이 바뀌었다:
read-only 강등이 은퇴하면서 «강등 중 write만 드롭»은 사라지고, 대신 **쓰기 의도의
선두 선언과 폼 재시도**가 이 술어에 걸린다 — mutation만 ``BEGIN IMMEDIATE`` 뒤에
서고, mutation만 쓰기 잠금 경합으로 재실행된다(읽기는 잠금을 안 잡으므로 WAL
다중 reader로 언제나 돈다). 팩토리 실패 뒤의 큐 배수에서도 여전히 write와 read를
가른다(write=loud 드롭·read=예외로 깨움).
"""

from __future__ import annotations

from typing import Protocol, TypeVar

from lncontext.store.durable_context import DurableContext

_T_co = TypeVar("_T_co", covariant=True)


class DurableOp(Protocol[_T_co]):
    """라이터 스레드에서 durable 자원(ctx)에 자신을 적용하는 연산.

    write든 read든 같은 포트(``submit``)로 제출된다 — 결과는 Future로 온다
    (write는 None-류·read는 값). SQL은 op의 formatter가 규정한다.
    """

    def apply(self, ctx: DurableContext) -> _T_co:
        """*ctx*의 durable 자원에 자신을 적용하고 결과를 반환한다."""
        ...

    def is_mutation(self) -> bool:
        """DB를 바꾸는 연산인가 — 쓰기 의도 선언·폼 재시도가 이 술어에 걸린다."""
        ...
