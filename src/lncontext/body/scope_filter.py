"""ScopeFilter — 스코프의 값 객체 («스코프 적용 = prefilter»).

정본의 배역: «스코프 문법 파싱·어휘 대조·모집단 한정·«어디까지 봤나» 문장».
축은 셋이다 — **층 태그 · 기간 · 사슬**(계약). 층 스코프는 **태그 칸 조건**
이지 사슬을 거슬러 계산하는 것이 아니고(층 = 명시 태그), 사슬 스코프는
현재-부모 축 서브트리다.

**prefilter다**: 폭 정책의 «문턱 통과 수»가 모집단 **안에서만** 세어져야
한다 — postfilter면 스코프 밖 히트가 문턱 통과 수를 부풀려 최소 보장이 헛돈다.

★**어휘 오타를 «0건»으로 위장하지 않는다**: 층 명칭이 닫힌 어휘 밖이면
loud 거절하고 **허용 명칭 전량**을 값으로 싣는다. 스코프를 무시한 전량 검색
폴백은 이 창구의 금지 사항이다(가장 나쁜 조용한 실패 — 답이 넓어져 «찾았다»로
보인다).

★**빈 목록은 여기 안 온다**: «최소 원소 1»은 저장소를 안 봐도 참인
조건이라 선언(:class:`~lncontextservice.surface.request_shape.Field`)이 지고 광고한다.

★**«문법»의 정본 문면이 없다**(설계 공백 — 보고 대상). 정본(계약 §2.1·③층 §7·
probe 01~05)은 축 셋과 두 거절 코드는 못박았지만 **토큰 문법을 어디에서도 정하지
않았다**. 그래서 여기서 문법을 지어내지 않고 **구조화된 인자**로 받는다 — 문자열
질의어의 파싱은 표면(형식층)의 몫으로 남고, 이 객체는 그 결과를 받는 값 객체다.
문법이 정해지면 :meth:`parse` 를 이 한 자리에 세운다.
"""

from __future__ import annotations

import logging
from typing import Optional, Sequence, Tuple

from lncontext.body.process_definition import ProcessDefinition
from lncontext.body.read_rejection import ReadRejection
from lncontext.body.search_scope import Scope
from lncontext.body.write_checks import fix_argument
from lncontext.search.time_range import TimeRange

logger = logging.getLogger(__name__)

# 열린 창 = 필터 없음(기간 축을 안 준 스코프).
_ALL_TIME = TimeRange()

# 거절이 가리키는 «고칠 자리» — 층 스코프를 나르는 인자의 이름.
STAGE_TAGS_ARGUMENT = "stage_names"


class ScopeFilter:
    """층 태그 ∧ 기간 ∧ 사슬 — 모집단을 좁히고 자기가 무엇을 좁혔는지 말한다."""

    def __init__(
        self,
        process: ProcessDefinition,
        surface: str,
        stage_tags: Optional[Sequence[str]] = None,
        under: Optional[int] = None,
        period: TimeRange = _ALL_TIME,
        after_time: Optional[str] = None,
        before_time: Optional[str] = None,
        role_ids: Sequence[str] = (),
    ) -> None:
        """*stage_tags* 는 닫힌 층 어휘의 부분집합·``None`` 이면 층 한정 없음.

        *under* 는 현재-부모 축 서브트리의 기점(사슬 축)이고, *period* 는 계승
        :class:`TimeRange` 그대로다(기간 축의 유일한 계승 부품 — A2). 기간이
        판정에 쓰는 꼴은 그 창이고, 응답에 실리는 값은 부르는 쪽이 보낸 ISO 8601
        두 끝(*after_time*·*before_time*)이다 — 둘을 한 칸에 뭉치면 «내가 무엇을
        보냈나»와 «서버가 무엇으로 읽었나»가 구별되지 않는다.

        *role_ids* 는 *stage_tags* 가 쥔 역할의 대면 stage 에서 온 것일 때 그 역할들이다.
        """
        self._surface = surface
        self._tags = self._vocabulary_checked(process, stage_tags)
        self._under = under
        self._period = period
        self._after_time = after_time
        self._before_time = before_time
        self._role_ids: Tuple[str, ...] = tuple(role_ids)
        # 계승 :class:`TimeRange` 는 «열린 창인가»를 안 내주므로 **행동으로**
        # 묻는다(Tell-Don't-Ask) — 양 끝이 다 들어오면 한정이 없는 창이다.
        self._bounded_period = not (
            period.contains(float("-inf")) and period.contains(float("inf"))
        )
        logger.debug(
            "scope — stages %r, under %r, bounded period %s",
            self._tags,
            self._under,
            self._bounded_period,
        )

    # ------------------------------------------------------------------ 판정

    def admits_tag(self, stage_tag: Optional[str]) -> bool:
        """층 한정을 통과하나 — **태그 칸 조건**이다(사슬 계산 아님).

        태그가 ``None`` 인 항목(판 열이 이상한 자리)은 층 한정이 걸린 스코프에서
        통과하지 않는다 — 모르는 것을 통과시키면 스코프가 조용히 넓어진다.
        """
        if self._tags is None:
            return True
        return stage_tag is not None and stage_tag in self._tags

    def admits_time(self, captured_at: float) -> bool:
        """기간 한정을 통과하나 — 계승 :class:`TimeRange` 가 판정한다."""
        return self._period.contains(captured_at)

    def under(self) -> Optional[int]:
        """사슬 축의 기점 — ``None`` 이면 사슬 한정 없음.

        서브트리 전개는 간선 조회이므로(«번호로 구조를 추론하지 않는다») 이
        객체가 아니라 :class:`~lncontext.body.searchable_corpus.SearchableCorpus`
        가 :class:`EdgeStore` 로 푼다 — 값 객체가 저장소를 물지 않는다.
        """
        return self._under

    def is_open(self) -> bool:
        """아무 축도 안 걸린 스코프인가(= 모집단 전량)."""
        return (
            self._tags is None
            and self._under is None
            and not self._bounded_period
        )

    # -------------------------------------------------------------------- 값

    def scope(self) -> Scope:
        """이 창이 좁힌 축들의 값 — 응답에 그대로 실린다.

        ★**문장을 짓지 않는다**: 옛 자리는 「층 X 안에서 · 항목 N 아래에서」라는
        한 줄을 지었는데, 그 줄은 축 이름과 구분자를 매번 다시 적은 것이고 받는
        쪽이 «무엇으로 좁혔나»를 되읽으려면 파싱을 해야 했다. 축의 이름은 칸의
        이름이고, «좁힌 만큼 못 본 것이 있다»는 부를 때마다 같은 말이라 도구
        설명의 자리다.
        """
        return Scope(
            stage_tags=self._tags,
            under_no=self._under,
            after_time=self._after_time,
            before_time=self._before_time,
            role_ids=self._role_ids,
        )

    # ------------------------------------------------------------------ 내부

    def _vocabulary_checked(
        self, process: ProcessDefinition, stage_tags: Optional[Sequence[str]]
    ) -> Optional[Tuple[str, ...]]:
        if stage_tags is None:
            return None
        wanted = tuple(stage_tags)
        unknown = tuple(tag for tag in wanted if not process.is_known(tag))
        if unknown:
            raise ReadRejection(
                self._surface,
                fix_argument(
                    "stage_tags_outside_vocabulary",
                    STAGE_TAGS_ARGUMENT,
                    expected=list(process.chain_order()),
                    actual=list(unknown),
                ),
            )
        return wanted
