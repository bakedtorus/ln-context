"""ProcessDefinition — 층 명칭 어휘 + 사슬형 전이 표를 **데이터로** 소유.

층 검증의 전부는 이 표의 조회다 — 산술식·깊이 계산·매듭 특례가 없다(mechanisms
§3.1). 표 하나가 세 규율을 *구조적으로* 낳으므로 별도 검사를 두지 않는다:

- **사다리 강제** — 사슬형이라 종단에 닿는 파생 사슬은 전 단계를 지난다(«중간
  결손»이 표현 불가).
- **매듭은 파생 부모 불가** — 종단(반성)에서 나가는 전이가 0이다.
- **단계 내 세분은 파생이 아니다** — 처분이 설 수 있는 층(반성 계열)에 **도달할
  수 있는** 태그에는 자기 전이가 없다(유일한 표현 = 같은 부모 아래 형제 +
  병립(보완)). 예외는 하나, **세대 바로 아래 층(기본 사슬의 컨셉)** 이다
  — 그 층의 부모는 «어느 상위 방향의 일부인가»라는 배치라, 컨셉
  아래 컨셉이 서도 그 아래 사슬의 보증(종단 도달 = 전 단계 통과)은 그대로다.
  그 자리가 어디인지는 이름이 아니라 표의 계산(:meth:`concept_tags`)이 답한다.
  그 자기 전이는 허용에 그치지 않고 **보증**된다 — 주입된 표에
  없으면 표를 세우는 자리가 더한다(:meth:`_widen_concept_self_transitions`).

★표는 뿌리에서 **갈래진다**(창고 갈래). 위 세 규율이 지키는 것은 전부 «사슬의
보증»(종단 도달 = 전 단계 통과·매듭은 파생 부모 불가)이므로, 처분 층에 **닿지
못하는** 갈래에는 그 보증이 애초에 없어 지킬 것이 없다. 그래서 자기 전이의
판정은 전역이 아니라 갈래별이다 — :meth:`can_reach_disposition` 이 그 눈금이고,
같은 눈금을 TODO 지도의 행 고르기가 다시 읽는다(닫힘이 표현되지 않는
잎은 미결이 아니다).

어휘·전이의 확장(기록 계층 삽입 등)은 *이 표의 개정*으로 국소화된다.
그래서 표는 상수가 아니라 **생성자 인자**이고, 저장소가 쥔 정의가 그 인자를 준다
(:mod:`~lncontext.body.stage_definition`). 제품의 정의는 :mod:`~lncontext.body.
product_stages` 다.

거절 문구가 «허용 전이 전량»을 실어야 하므로(R20) :meth:`allowed_from`이 부분이
아니라 전량을 돌려준다. 지도의 층 절 순서도 이 한 자리에서 읽는다 —
지도가 어휘를 복제하면 SSOT가 둘이 된다.
"""

from __future__ import annotations

import logging
from typing import Dict, Mapping, Optional, Sequence, Tuple

from lncontext.body.retirement import Retirement
from lncontext.body.role_table import RoleRecord, RoleTable
from lncontext.body.stage_chains import chains_of
from lncontext.body.stage_id import StageId
from lncontext.body.stage_kinds import (
    STAGE_KIND_DECISION,
    STAGE_KIND_DIVISION,
    STAGE_KIND_PROOF,
    Kinds,
    declared_kinds,
    kinds_by_position,
    reaches,
)
from lncontext.interface_text import (
    RELIABILITY_OBSERVED,
    RELIABILITY_UNCONFIRMED,
    VERDICT_DONE,
    VERDICT_TOKENS,
)

logger = logging.getLogger(__name__)

# 처분 어휘는 둘로 갈린다. **저장 어휘**는 저장소가 읽고
# 받아들이는 값 전량이다 — 판 열의 칸 제약·기동 대조·백업 재적재·복구 병합이 이것을
# 본다. 이미 누운 changed 판은 이력이라 그대로 읽히고 그대로 복원된다. **쓰기
# 어휘**는 새 판이 받을 수 있는 값이고 하나뿐이다: verdict는 리뷰어의 완료 판정이라
# 값이 done 하나이고, verdict 문으로 commit하는 것 자체가 그 값을 싣는다(고를 인자가
# 없다). 토큰의 정본은 카탈로그다(:mod:`lncontext.interface_text`).
DEFAULT_DISPOSITION_VOCABULARY: Tuple[str, ...] = VERDICT_TOKENS
DEFAULT_DISPOSITION_WRITE_VOCABULARY: Tuple[str, ...] = (VERDICT_DONE,)


class ProcessDefinition:
    """닫힌 층 어휘와 그 전이 표. 층 판정·처분 정합의 유일한 SSOT."""

    def __init__(
        self,
        chain_order: Sequence[str],
        transitions: Optional[Mapping[str, Sequence[str]]],
        disposition_vocabulary: Sequence[str] = DEFAULT_DISPOSITION_VOCABULARY,
        disposition_tags: Sequence[str] = (),
        unconfirmed_tags: Sequence[str] = (),
        observed_tags: Sequence[str] = (),
        disposition_write_vocabulary: Sequence[
            str
        ] = DEFAULT_DISPOSITION_WRITE_VOCABULARY,
        stage_kinds: Optional[Mapping[str, str]] = None,
        stage_names: Optional[Mapping[str, str]] = None,
        roles: Sequence[RoleRecord] = (),
        retirements: Optional[Mapping[str, Retirement]] = None,
        non_confronting_tags: Sequence[str] = (),
    ) -> None:
        """*chain_order* = 닫힌 명칭 어휘(지도 절 순서 겸용·첫 자리 = 루트 태그).

        *transitions* 로 ``None`` 을 주면 *chain_order* 를 그대로 **선형**
        사슬로 읽는다(i → i+1 하나씩·마지막은 종단). 표를 주면 그 표가
        진실이고, 어휘 밖 태그·자기 전이·어휘 항목의 누락은 전부 여기서 loud
        raise 한다 — 조용히 «전이 없음(=종단)»으로 접히면 오타 하나가 사슬을
        잘라 먹는다.

        *unconfirmed_tags*·*observed_tags* 는 신뢰 수준을 선언하는 stage
        목록이다. 어휘 밖 태그나 두 목록에 함께 든 stage는 그
        이름을 실어 loud raise 한다. 주지 않으면 선언이 없다 — 수준은 이름이나 갈래
        모양에서 추정하지 않는다.

        *stage_kinds* 는 성격의 선언이다(stage → 구분·결정·증명).
        주지 않으면 옛 정의이고 표의 위치가 성격을 준다(:mod:`~lncontext.body.
        stage_kinds`). 판정은 성격만 읽는다.

        *stage_names* 는 stage 의 지금 이름이다(식별자 → 이름). 안쪽의
        판정은 이름을 보지 않고, 글을 짓는 자리만 :meth:`name_of` 로 읽는다. 주지
        않으면 stage 의 글자가 곧 이름이다.

        *roles* 는 이 판의 역할 정의다 — 주지 않으면 선언할 역할이 없다. *retirements* 는 물러난
        stage 와 그 근거다.

        *disposition_vocabulary* 는 저장 어휘, *disposition_write_vocabulary* 는
        쓰기 어휘다. 쓰기 어휘는 저장 어휘 안의 값 **정확히 하나**
        여야 한다 — 비었거나·밖의 값이거나·둘 이상이면 loud raise 한다(verdict
        문에는 값을 고를 인자가 없으므로 둘 이상은 표현될 수 없다).
        """
        self._order: Tuple[StageId, ...] = tuple(StageId(tag) for tag in chain_order)
        self._vocabulary = frozenset(self._order)
        self._disposition_vocabulary: Tuple[str, ...] = tuple(
            disposition_vocabulary
        )
        self._disposition_write_vocabulary: Tuple[str, ...] = tuple(
            disposition_write_vocabulary
        )
        self._disposition_tags = frozenset(StageId(tag) for tag in disposition_tags)
        self._names: Dict[str, str] = {
            tag: (stage_names or {}).get(tag, str(tag)) for tag in self._order
        }
        self._roles = RoleTable(roles, self._order)
        self._retirements: Dict[str, Retirement] = dict(retirements or {})
        self._unconfirmed_tags = frozenset(unconfirmed_tags)
        self._observed_tags = frozenset(observed_tags)
        self._non_confronting_tags = frozenset(StageId(tag) for tag in non_confronting_tags)
        self._transitions: Dict[str, Tuple[StageId, ...]] = self._build_table(
            transitions
        )
        self._kinds: Kinds = {}
        self._validate(stage_kinds)
        self._widen_concept_self_transitions()
        self._chains: Tuple[Tuple[StageId, ...], ...] = tuple(
            tuple(StageId(tag) for tag in chain)
            for chain in chains_of(self._order, self._transitions)
        )
        self._chain_by_tag: Dict[str, Tuple[StageId, ...]] = {
            tag: chain for chain in self._chains for tag in chain
        }
        logger.debug(
            "ProcessDefinition built — %d stages · %d transitions "
            "· root %r · terminal %r",
            len(self._order),
            sum(len(t) for t in self._transitions.values()),
            self.root_tag(),
            tuple(t for t in self._order if self.is_terminal(t)),
        )

    # ------------------------------------------------------------------ 조회

    def name_of(self, tag: str) -> str:
        """그 stage 의 지금 이름 — 어휘 밖이면 받은 글자 그대로다(옛 저장의 흔적을 감추지 않는다)."""
        return self._names.get(tag, str(tag))

    def names(self) -> Dict[str, str]:
        """식별자 → 지금 이름, 사슬 순서 — 입구와 출구가 읽는다."""
        return dict(self._names)

    def retirement_of(self, tag: str) -> Optional[Retirement]:
        """그 stage 의 물러남 — 쓰는 중이면 ``None``."""
        return self._retirements.get(tag)

    def takes_new_writes(self, tag: str, parent_tag: Optional[str]) -> bool:
        """그 자리에 이 stage 를 새로 쓸 수 있는가 — 물러나지 않았거나, 물러난 stage 의 node 를 닫는 쓰기다."""
        if not self.is_known(tag) or self.retirement_of(tag) is None:
            return True
        if parent_tag is None or not self.is_known(parent_tag):
            return False
        return self.retirement_of(parent_tag) is not None and self.closing_tag_of(parent_tag) == tag

    def retired_tags(self) -> Tuple[StageId, ...]:
        """물러난 stage 전량(사슬 순서)."""
        return tuple(tag for tag in self._order if tag in self._retirements)

    def roles(self) -> RoleTable:
        """이 판의 역할들."""
        return self._roles

    def stage_confronts(self, tag: str) -> bool:
        """이 stage 에 쓸 때 대면 검색·stale·표류 재대면을 수행하는가 — 기본 참."""
        return tag not in self._non_confronting_tags

    def is_known(self, tag: str) -> bool:
        """*tag* 가 닫힌 어휘 안인가 (R1 «어휘 밖 태그» 판정 재료)."""
        return tag in self._vocabulary

    def allows(self, parent_tag: str, child_tag: str) -> bool:
        """부모 층 아래 자식 층이 설 수 있는가 — 표 조회 하나(R20)."""
        self._require_known(parent_tag)
        self._require_known(child_tag)
        return child_tag in self._transitions[parent_tag]

    def allowed_from(self, parent_tag: str) -> Tuple[StageId, ...]:
        """*parent_tag* 아래 허용되는 전이 **전량** — 거절 문구가 이걸 싣는다."""
        self._require_known(parent_tag)
        return self._transitions[parent_tag]

    def root_tag(self) -> StageId:
        """프로젝트 루트 노드의 태그 — 어휘의 첫 자리."""
        return self._order[0]

    def is_terminal(self, tag: str) -> bool:
        """나가는 전이가 0인가 — 종단(매듭이 서는 층)의 정의."""
        self._require_known(tag)
        return not self._transitions[tag]

    def generation_tags(self) -> Tuple[StageId, ...]:
        """구분의 성격을 가진 stage 들 — 세대의 자리.

        TODO 지도의 기본 기점이 이 어휘를 읽는다(설계 «루트의 현행
        자식 중 세대 태그를 가진 것들»). 이름을 지도에 박지 않는 이유는 §3.1의
        규율 그대로다 — 어휘의 SSOT는 이 표 하나다.
        """
        return self._tags_of_kind(STAGE_KIND_DIVISION)

    def concept_tags(self) -> Tuple[StageId, ...]:
        """결정의 성격을 가진 stage 들 — 기본 사슬에서는 컨셉 하나다.

        구분 바로 아래이고 언제나 자기 아래에 설 수 있다. 자기 전이 검증과
        컨셉 이동 문(설계의 보완)이 이 한 조회를 함께 읽어야 규칙이 한 자리에 산다.
        """
        return self._tags_of_kind(STAGE_KIND_DECISION)

    def proof_tags(self) -> Tuple[StageId, ...]:
        """증명의 성격을 가진 stage 들 — 닫음의 부모(기본 사슬의 integration)."""
        return self._tags_of_kind(STAGE_KIND_PROOF)

    # ------------------------------------------------------------ chain

    def chains(self) -> Tuple[Tuple[StageId, ...], ...]:
        """전이가 잇는 stage 의 묶음 전량 — 뿌리는 어느 묶음에도 없다."""
        return self._chains

    def chain_of(self, tag: str) -> Tuple[StageId, ...]:
        """그 stage 가 선 chain — 뿌리면 빈 묶음이다."""
        self._require_known(tag)
        return self._chain_by_tag.get(tag, ())

    def closing_tag_of(self, tag: str) -> Optional[StageId]:
        """그 stage 가 닿는, 제 chain 의 닫음 stage — 닫음에 닿지 못하는 옛 창고면 ``None``."""
        return next(
            (
                one
                for one in self.chain_of(tag)
                if one in self._disposition_tags
                and reaches(tag, self._transitions, frozenset({one}))
            ),
            None,
        )

    def proof_tag_of(self, tag: str) -> Optional[StageId]:
        """그 stage 가 선 chain 의 증명 stage — 없는 chain 이면 ``None``."""
        found = [one for one in self.proof_tags() if one in self.chain_of(tag)]
        return found[-1] if found else None

    def decision_tag_of(self, tag: str) -> Optional[StageId]:
        """그 stage 가 선 chain 의 결정 stage — 없는 chain 이면 ``None``."""
        return next(
            (one for one in self.concept_tags() if one in self.chain_of(tag)), None
        )

    def closes_decisions(self, tag: str) -> bool:
        """결정을 쥔 chain 의 닫음인가 — 그 닫음은 그 chain 의 결정에 견주어 쓰는 글이다."""
        return self.closing_tag_of(tag) == tag and self.decision_tag_of(tag) is not None

    def stands_on_work_axis(self, tag: str) -> bool:
        """구분이 있는 chain 에서 닫음에 닿는 stage 인가 — 세대 자신도 참이다.

        거짓이면 뿌리이거나, 구분 없는 chain 의 stage 이거나, 닫음에 닿지 못하는
        stage 다. 구분 없는 chain 의 열린 node 는 대기로 세지 않는다.
        """
        self._require_known(tag)
        chain = self._chain_by_tag.get(tag, ())
        return self._reaches_disposition(tag) and any(
            STAGE_KIND_DIVISION in self._kinds.get(one, frozenset())
            for one in chain
        )

    def chain_order(self) -> Tuple[StageId, ...]:
        """어휘를 사슬 순서로 — 지도의 층 절 순서가 읽는 한 자리."""
        return self._order

    def disposition_vocabulary(self) -> Tuple[str, ...]:
        """처분의 **저장 어휘**(기본 done·changed) — 칸 제약·복원·병합이 읽는다."""
        return self._disposition_vocabulary

    def disposition_write_vocabulary(self) -> Tuple[str, ...]:
        """처분의 **쓰기 어휘**(기본 done 하나) — 등록 검증이 읽는다."""
        return self._disposition_write_vocabulary

    def written_disposition(self) -> str:
        """verdict 문이 싣는 처분 값 — 쓰기 어휘의 유일한 값.

        생성자가 쓰기 어휘를 정확히 하나로 강제하므로 여기서는 꺼내기만 한다.
        """
        return self._disposition_write_vocabulary[0]

    def allows_disposition(self, tag: str) -> bool:
        """이 층에 처분 칸을 채울 수 있는가 — 반성 계열만."""
        self._require_known(tag)
        return tag in self._disposition_tags

    def disposition_tags(self) -> Tuple[StageId, ...]:
        """**처분을 실을 수 있는 층 전량**(사슬 순서) — 설계.

        «처분을 못 다는 층에 처분이 붙었다»는 거절이 고칠 수 있으려면 «그럼
        어느 층이 처분을 받나»가 값으로 실려야 한다 — 처분 어휘를 싣는 것은
        그 물음의 답이 아니다.
        """
        return tuple(
            tag for tag in self._order if tag in self._disposition_tags
        )

    def reliability_level_of(self, tag: str) -> Optional[str]:
        """이 stage의 신뢰 수준 — ``unconfirmed`` · ``observed`` · 없음.

        «없음»은 수준이 정해지지 않은 것이지 가장 낮은 수준이 아니다. 판정은
        선언된 목록만 읽는다 — 갈래 모양·도달성·이름에서 추정하지 않는다.
        """
        self._require_known(tag)
        if tag in self._unconfirmed_tags:
            return RELIABILITY_UNCONFIRMED
        if tag in self._observed_tags:
            return RELIABILITY_OBSERVED
        return None

    def unconfirmed_tags(self) -> Tuple[StageId, ...]:
        """unconfirmed 수준을 선언한 stage 전량(사슬 순서)."""
        return tuple(
            tag for tag in self._order if tag in self._unconfirmed_tags
        )

    def observed_tags(self) -> Tuple[StageId, ...]:
        """observed 수준을 선언한 stage 전량(사슬 순서)."""
        return tuple(tag for tag in self._order if tag in self._observed_tags)

    def equals(self, other: "ProcessDefinition") -> bool:
        """어휘·전이·처분이 **전부** 같은 표인가 — 정의 자체의 동일성.

        «어디서 왔는가»(생성자 기본값인가 주입인가)는 묻지 않는다. 같은 표는
        같은 도메인이고, 그래야 기본 사슬을 그대로 적어 준 도메인 파일이 기본
        저장소와 다른 대접을 받지 않는다(도구 설명의 갈림이 이 눈금을 읽는다).
        """
        return (
            self._order == other._order
            and self._transitions == other._transitions
            and self._disposition_vocabulary == other._disposition_vocabulary
            and self._disposition_write_vocabulary
            == other._disposition_write_vocabulary
            and self._disposition_tags == other._disposition_tags
            and self._unconfirmed_tags == other._unconfirmed_tags
            and self._observed_tags == other._observed_tags
            and self._kinds == other._kinds
        )

    def embeds(self, default: "ProcessDefinition") -> bool:
        """*default* 가 이 표에 **온전히 내장**돼 있는가 — 기본 층별 산문의 참 조건.

        그 stage 가 전부 있고, 그 stage 들 **사이의** 전이가 같으며(그 밖의 stage 로
        뻗는 가지는 내장을 깨지 않는다), 처분 어휘·처분 stage·신뢰 수준 선언이 같다.
        층별 산문이 말하는 것은 그 stage 들의 의미론이므로, 관계 그대로 들어 있는
        저장소에서 그 산문은 낡지 않는다. 동일성(:meth:`equals`)은 이것의 특수 경우다.
        """
        if not default._vocabulary <= self._vocabulary:
            return False
        for tag in default._order:
            mine = tuple(
                child
                for child in self._transitions.get(tag, ())
                if child in default._vocabulary
            )
            if mine != default._transitions.get(tag, ()):
                return False
        return (
            self._disposition_vocabulary == default._disposition_vocabulary
            and self._disposition_write_vocabulary
            == default._disposition_write_vocabulary
            and self._disposition_tags >= default._disposition_tags
            and self._unconfirmed_tags >= default._unconfirmed_tags
            and self._observed_tags >= default._observed_tags
        )

    def can_reach_disposition(self, tag: str) -> bool:
        """*tag* 에서 표를 따라가 **처분이 설 수 있는 층**에 닿을 수 있는가.

        반사·추이적이다 — 자신이 처분 태그면 참이고, 그 밖에는 전이를 따라간
        도달 집합 안에 처분 태그가 하나라도 있으면 참이다. 자기 루프는 도달
        집합에 아무것도 더하지 않으므로 방문 집합 하나로 순환이 닫힌다.

        거짓인 태그 = **닫힘이 표현되지 않는 갈래**(창고). 그 갈래의 잎은 미결이
        아니고(행 고르기), 사슬의 보증이 없으니 자기 전이도 막지 않는다.
        """
        self._require_known(tag)
        return self._reaches_disposition(tag)

    # ------------------------------------------------------------------ 내부

    def _reaches_disposition(self, tag: str) -> bool:
        """도달 판정의 알맹이 — 어휘 검사를 이미 지난 자리에서 부른다.

        :meth:`_validate` 의 자기 전이 검사도 이걸 쓴다(그 시점에 공개 조회를
        부르면 검사 순서가 어휘 검증에 앞서 버린다).
        """
        return reaches(tag, self._transitions, self._disposition_tags)

    def _tags_of_kind(self, kind: str) -> Tuple[StageId, ...]:
        """그 성격을 가진 stage 전량(사슬 순서)."""
        return tuple(
            tag
            for tag in self._order
            if kind in self._kinds.get(tag, frozenset())
        )

    def _build_table(
        self, transitions: Optional[Mapping[str, Sequence[str]]]
    ) -> Dict[str, Tuple[StageId, ...]]:
        if transitions is not None:
            return {
                StageId(parent): tuple(StageId(child) for child in children)
                for parent, children in transitions.items()
            }
        table: Dict[str, Tuple[StageId, ...]] = {}
        for index, tag in enumerate(self._order):
            following = self._order[index + 1 : index + 2]
            table[tag] = tuple(following)
        return table

    def _widen_concept_self_transitions(self) -> None:
        """세대 바로 아래 층의 자기 전이를 표가 보증한다.

        같은 stage 자식 상한은 세대 아래가 차면 새 concept을 이미 선
        concept 아래로 보낸다. 그 길이 표에 없으면 한 세대의 작업 축은 깊이가
        정해진 8진 트리로 끝나므로, 이 전이는 도메인의 선택이 아니라 제품의
        불변식이다. 주입된 표(도메인 파일·코드·선형 유도)에 없으면 허용 전이 끝에
        덧붙인다 — 기본 표의 (structure, concept) 순서와 같다.

        검증을 다 지난 뒤에 돈다: 자기 전이는 처분 층 도달을 바꾸지 않으므로
        :meth:`concept_tags` 의 답도 다른 검증의 결과도 넓히기 전후가 같다.
        """
        for tag in self.concept_tags():
            children = self._transitions[tag]
            if tag in children:
                continue
            self._transitions[tag] = children + (tag,)
            logger.info(
                "stage %r stands right under a generation and its table "
                "had no self transition; added it so the stage can nest "
                "under itself (allowed now: %s)",
                tag,
                list(self._transitions[tag]),
            )

    def _validate(self, stage_kinds: Optional[Mapping[str, str]]) -> None:
        if not self._order:
            raise ValueError(
                "the stage vocabulary is empty: a chain needs at "
                "least a root stage"
            )
        if len(self._vocabulary) != len(self._order):
            raise ValueError(
                f"the stage vocabulary has duplicates: {self._order}"
            )
        missing = self._vocabulary - set(self._transitions)
        if missing:
            raise ValueError(
                "the transition table is missing stages (write an "
                "empty tuple for a terminal stage): "
                f"{sorted(missing)}"
            )
        for parent, children in self._transitions.items():
            if parent not in self._vocabulary:
                raise ValueError(
                    "the parent tag in the transition table is "
                    f"outside the vocabulary: {parent!r} "
                    f"(vocabulary {self._order})"
                )
            for child in children:
                if child not in self._vocabulary:
                    raise ValueError(
                        "the child tag in the transition table is "
                        f"outside the vocabulary: {child!r} "
                        f"(parent {parent!r} · vocabulary "
                        f"{self._order})"
                    )
        for tag in self._disposition_tags:
            if tag not in self._vocabulary:
                raise ValueError(
                    "the tag allowed to carry a verdict is outside "
                    f"the vocabulary: {tag!r} (vocabulary "
                    f"{self._order})"
                )
        self._validate_reliability_levels()
        if not self._disposition_vocabulary:
            raise ValueError(
                "the verdict vocabulary is empty — "
                f"{VERDICT_TOKENS} is the default"
            )
        self._validate_write_vocabulary()
        # 성격은 어휘와 전이의 검사를 다 지난 표에서 선다 — 자기 전이 검사가 그것을 읽는다.
        self._kinds = (
            kinds_by_position(
                self._order, self._transitions, self._disposition_tags
            )
            if stage_kinds is None
            else declared_kinds(stage_kinds, self._order)
        )
        if stage_kinds is None:
            self._validate_self_transitions()
        else:
            self._validate_closings_do_not_recurse()

    def _validate_write_vocabulary(self) -> None:
        """쓰기 어휘는 저장 어휘 안의 값 정확히 하나다.

        비면 verdict 문이 실을 값이 없고, 저장 어휘 밖이면 칸 제약이 그 판을
        거절하며, 둘 이상이면 고를 인자가 없어 표현될 수 없다 — 셋 다 기동에서
        크게 멈춘다.
        """
        written = self._disposition_write_vocabulary
        if not written:
            raise ValueError(
                "the verdict write vocabulary is empty — a verdict tool "
                f"would have no value to record; {(VERDICT_DONE,)} is the "
                "default"
            )
        outside = [
            value
            for value in written
            if value not in self._disposition_vocabulary
        ]
        if outside:
            raise ValueError(
                "the verdict write vocabulary has values outside the "
                f"stored verdict vocabulary: {outside} (stored "
                f"{self._disposition_vocabulary})"
            )
        if len(written) != 1:
            raise ValueError(
                "the verdict write vocabulary must hold exactly one value, "
                "since a verdict tool takes no argument to choose one: "
                f"{written}"
            )

    def _validate_reliability_levels(self) -> None:
        """수준 목록의 stage는 어휘 안이어야 하고 두 목록에 함께 들 수 없다.

        한 stage가 두 수준을 가지면 «어떻게 믿어야 하나»의 답이 둘이 된다 —
        먼저 선 쪽으로 조용히 고르지 않고 그 이름을 실어 거절한다.
        """
        for key, tags in (
            ("unconfirmed_tags", self._unconfirmed_tags),
            ("observed_tags", self._observed_tags),
            ("non_confronting_tags", self._non_confronting_tags),
        ):
            outside = sorted(tags - self._vocabulary)
            if outside:
                raise ValueError(
                    f"the {key} list names stages outside the vocabulary: "
                    f"{outside} (vocabulary {self._order})"
                )
        both = sorted(self._unconfirmed_tags & self._observed_tags)
        if both:
            raise ValueError(
                "a stage cannot be both unconfirmed and observed: "
                f"{both} is in unconfirmed_tags and observed_tags"
            )

    def _validate_self_transitions(self) -> None:
        """옛 정의의 자기 전이는 **갈래별**로 본다 — 어휘·처분 검사를 다 지난 뒤에.

        성격을 선언한 정의는 이 검사를 지나지 않는다: 재귀는 stage 의 선언이고
        닫음만 재귀하지 못한다.

        도달 판정이 표 전체와 처분 태그 위에서 계산되므로 앞선 검사가 먼저
        끝나야 한다(2패스인 이유). 처분 층에 닿는 갈래에만 사슬의 보증이 있고,
        닿지 못하는 갈래(창고)의 자기 중첩은 규칙 위반이 아니라 그 갈래의
        성질이다.
        """
        nestable = self.concept_tags()
        for parent, children in self._transitions.items():
            if parent not in children:
                continue
            if parent in nestable:
                # 세대 바로 아래 층(컨셉)의 다층 — 그 부모는
                # 배치라, 아래 사슬의 보증을 건드리지 않는다.
                logger.debug(
                    "self transition allowed — %r stands right under a "
                    "generation (multi-level concept)",
                    parent,
                )
                continue
            if self._reaches_disposition(parent):
                raise ValueError(
                    "a self transition cannot stand on a branch "
                    "that reaches a verdict stage, except on the stage "
                    "right under a generation "
                    f"({list(nestable)}). A finer division "
                    "of one stage is a sibling plus a parallel "
                    f"(complements) link, not a derivation: {parent!r}"
                )
            logger.debug(
                "self transition allowed — %r does not reach a "
                "verdict stage (a storehouse branch)",
                parent,
            )

    def _validate_closings_do_not_recurse(self) -> None:
        """닫음 stage 는 재귀하지 못한다 — 닫은 node 아래에는 아무것도 서지 않는다."""
        recursing = sorted(
            tag for tag in self._disposition_tags if tag in self._transitions[tag]
        )
        if recursing:
            raise ValueError(
                f"a closing stage cannot stand under itself: {recursing}"
            )

    def _require_known(self, tag: str) -> None:
        if tag not in self._vocabulary:
            raise ValueError(
                f"stage tag outside the closed vocabulary: {tag!r} "
                f"— allowed: {self._order}"
            )
