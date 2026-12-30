"""TreeStateWatermark — 파생 상태 표가 **어디까지 반영했나**.

좌표는 넷과 규칙의 판 하나다: 판 열의 마지막 출생 번호(``birth``) · 이행 사건 열의
마지막 순번 · 병립 간선 열의 마지막 순번 · 인용 역할 사건 열의 마지막 순번
(``citation_role_seq``) · 처분 사건 열의 마지막 순번
(``work_disposition_seq``) · 접기 규칙의 판(``fold_rule_version``).
상태를 바꿀 수 있는 사건은 앞의 다섯뿐이라(파생 간선의 신설·이행은 이행 사건이 함께
눕고, 삭제·등록·수정은 판이 눕고, 반성 결론 인수의 사후 표시는 역할 사건이 눕고,
legacy 닫기·이어받기는 처분 사건이 눕는다) 다섯 눈금이 사건 열의 «현재 끝»을 정확히
가른다.

★**규칙의 판이 왜 눈금인가**: 사건이 하나도 안 늘어도 접기 규칙이 바뀌면
답이 바뀐다. 사건의 끝만 대조하면 옛 규칙으로 세운 표를 «최신»으로 믿게 된다 —
옛 코드가 쓴 워터마크는 이 칸을 모르므로 기본값 0으로 남고, 그 0이 곧 «옛 규칙의
표»라는 표식이다.

**표를 믿을 조건 = 이 셋이 사건 열의 현재 최댓값과 같다**. 어긋나면
표가 아니라 사건이 옳고, 그 자리에서 전량 재구축이 돈다 — 표는 자기 낡음을 스스로
말할 수 있어야 한다(조용한 낡음은 «상태를 저장했다»의 대표적인 벌이다).

★단조라는 사실이 이 눈금을 값싸게 만든다: ``birth`` 는 나노초 발급의 PK이고 두
순번은 ``AUTOINCREMENT`` 라, «최댓값 셋»을 읽는 것이 곧 «내가 못 본 사건이 있나»의
답이다. 사건이 지워지지 않기 때문에 최댓값이 뒤로 가는 일도 없다.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class TreeStateWatermark:
    """반영한 마지막 사건의 좌표 셋 — 표 한 줄로 저장된다."""

    birth: int
    migration_seq: int
    parallel_seq: int
    citation_role_seq: int = 0
    fold_rule_version: int = 0
    # 처분 사건 열의 마지막 순번 — 처분은 node를 자기 번호로 닫는다.
    work_disposition_seq: int = 0

    def coordinates(self) -> str:
        """로그가 싣는 좌표 한 줄 — «어느 눈금이 어긋났나»를 사람이 읽는다."""
        return (
            f"revision birth {self.birth} · migration seq "
            f"{self.migration_seq} · parallel seq "
            f"{self.parallel_seq} · citation role seq "
            f"{self.citation_role_seq} · work disposition seq "
            f"{self.work_disposition_seq} · fold rule version "
            f"{self.fold_rule_version}"
        )
