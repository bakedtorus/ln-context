"""ProcessNarration — 층 어휘·전이 표를 **도구 설명의 문면으로** 렌더한다.

도구 설명은 부르는 쪽(LLM)이 저장소를 만나기 전에 읽는 유일한 자리다. 그 자리에
층 이름이 **상수로 박혀 있으면** 도메인을 갈아 끼운 저장소의 소비자는 제 어휘를
R20 거절로만 배우게 된다 — 설명이 «세대→컨셉→…»을 말하는데 저장소는 «시즌→
전개방향→…»으로 서 있는, 문면과 표가 어긋난 상태다. 그래서 이 모듈이 있다:
**설명이 어휘를 나르는 자리를 표 하나에서 계산한다.**

규율 셋:

1. **재료는 표뿐이다** — :class:`~lncontext.body.process_definition.
   ProcessDefinition` 의 조회만 읽고 저장소를 열지 않는다(설명은 기동에서 한 번
   서고, 그 뒤로 항목 수·현황과 무관하다).
2. **낱말은 태그 문자열 그대로** — 번역도 다듬기도 하지 않는다. 이 문면의 값과
   거절문의 값이 갈리면, 부르는 쪽은 설명에서 읽은 말을 보냈다가 거절당한다.
3. **갈림의 판정은 «정의의 동일성»** — env로 «주었는가»가 아니라 표가 기본 사슬과
   같은가를 본다(:func:`~lncontext.body.product_stages.is_product`). 기본 사슬을 그대로 적어
   준 도메인 파일은 기본 저장소와 **같은 문면**을 받아야 한다.

★이 모듈은 문면만 짓는다 — 판정도 어휘도 표의 것이라, 여기가 규칙을 지어내면
SSOT가 둘이 된다(``domain_definition`` 로더가 지키는 것과 같은 규율).
"""

from __future__ import annotations

import logging
from typing import AbstractSet, List, Sequence, Tuple

from lncontext.body.process_definition import ProcessDefinition
from lncontext.body.product_stages import PROSE_STAGES, embeds_product, is_product
from lncontext.body.stage_work import StageWork
from lncontext.interface_text import (
    RELIABILITY_OBSERVED,
    RELIABILITY_UNCONFIRMED,
    text,
)

logger = logging.getLogger(__name__)

# 표의 화살과 갈림 표기 — 표기 기호이지 문장이 아니라 여기 산다(시험도 이 이름을
# 들여 쓴다). 그 기호를 엮는 **문장**은 카탈로그가 진다.
ARROW = "→"
TERMINAL_MARK = "(terminal)"


class ProcessNarration:
    """전이 표 하나 → 도구 설명이 싣는 몇 조각(표·어휘 한 줄·정본 문장)."""

    def __init__(self, definition: ProcessDefinition, unspoken: AbstractSet[str] = frozenset()) -> None:
        """*unspoken* 은 설명에서 빠지는 stage 다 — 열린 것이 없는 물러난 stage."""
        self._definition = definition
        self._unspoken = unspoken

    # ------------------------------------------------------------ 조회

    def is_default_domain(self) -> bool:
        """기본 사슬 그 자체인가 — 정본 안내 없이 산문만 실릴 조건."""
        return is_product(self._definition)

    def carries_default_prose(self) -> bool:
        """기본 층별 산문이 이 도메인에서도 참인가 — 눈금은 동일성이 아니라
        **내장**(:func:`~lncontext.body.product_stages.embeds_product`)이다.

        산문이 말하는 것은 기본 사슬 태그의 의미론이고, 그 태그들이 관계
        그대로 들어 있는 도메인 — 기본 사슬에 창고 갈래를 얹은 dogfood 저장소가
        실물이다 — 에서 산문은 낡지 않는다. 동일성으로 좁히면 그 저장소가 제
        매뉴얼을 잃는다(구현 층의 조정 — 근거는 구현 항목에).
        """
        return embeds_product(self._definition)

    def vocabulary_line(self) -> str:
        """어휘 전량 한 줄(사슬 순서) — 스코프 인자 옆에 서는 꼴."""
        return " · ".join(self._name(tag) for tag in self._spoken(self._definition.chain_order()))

    def division_names(self) -> Tuple[str, ...]:
        """설명에 서는 구분 stage 의 지금 이름(기본 사슬의 generation) — 없으면 빈 묶음."""
        return tuple(self._name(tag) for tag in self._spoken(self._definition.generation_tags()))

    def decision_names(self) -> Tuple[str, ...]:
        """설명에 서는 결정 stage 의 지금 이름(기본 사슬의 concept) — 없으면 빈 묶음."""
        return tuple(self._name(tag) for tag in self._spoken(self._definition.concept_tags()))

    def transition_table(self) -> str:
        """표 전량의 결정론 렌더 — 설명의 «어디에 무엇이 서는가» 절."""
        lines: List[str] = [text("tool.transition_table.head")]
        lines.extend(self._rows())
        lines.append("")
        lines.extend(self._legend())
        return "\n".join(lines)

    def default_prose(self) -> str:
        """기본 층별 산문 — stage 는 지금 이름으로 선다."""
        return text("tool.stage_prose.default", **{
            key: self._name(stage_id) for key, stage_id in PROSE_STAGES.items()
        })

    def domain_canon_note(self) -> str:
        """주입 도메인의 자리 문장 — 층의 뜻은 여기가 아니라 설정이 정한다."""
        return text("tool.stage_prose.domain_canon")

    # ------------------------------------------------------------------ 내부

    def _rows(self) -> List[str]:
        """어휘 한 자리에 한 줄(+ 성질이 있으면 들여쓴 주석 줄).

        차례는 :meth:`ProcessDefinition.chain_order` 그대로다 — 그 순서가 이미
        «루트에서 시작하는 사슬 순서»이고(첫 자리 = 루트 태그), 지도의 층 절도
        같은 자리를 읽는다. 여기서 따로 정렬하면 순서의 SSOT가 둘이 된다.
        """
        rows: List[str] = []
        for tag in self._spoken(self._definition.chain_order()):
            children = self._spoken(self._definition.allowed_from(tag))
            following = TERMINAL_MARK if not children else self._joined(children)
            rows.append(
                text(
                    "tool.transition_table.row",
                    stage_tag=self._name(tag),
                    arrow=ARROW,
                    following=following,
                )
            )
            rows.extend(self._notes(tag, children))
        return rows

    def _notes(self, tag: str, children: Sequence[str]) -> List[str]:
        """이 태그의 성질 — 판정이 실리는가 · 자기 아래 겹치는가."""
        notes: List[str] = []
        if self._definition.allows_disposition(tag):
            # 새 판이 받는 값은 쓰기 어휘의 하나뿐이다 — 옛 저장의
            # changed 는 읽기에만 남으므로 여기서 말하지 않는다.
            notes.append(
                text(
                    "tool.transition_table.verdict",
                    verdict=self._definition.written_disposition(),
                )
            )
        if tag in children:
            # 처분 층에 닿는 갈래의 자기 전이는 세대 바로 아래 층(컨셉)의 다층뿐이다
            # 닫힘이 표현되지 않는 창고와 주석이 갈린다. 그 층의
            # 이름은 도메인의 것이다: 주입된 표도 이 전이를 늘 가지므로
            # 기본 어휘를 박으면 남의 도메인에 없는 층 이름이 실린다.
            closing = self._definition.closing_tag_of(tag)
            if tag in self._definition.concept_tags():
                notes.append(
                    text("tool.transition_table.concept_nesting", stage_tag=self._name(tag))
                )
            elif closing is not None:
                notes.append(
                    text("tool.transition_table.own_chain_nesting", closing_stage=self._name(closing))
                )
            else:
                notes.append(text("tool.transition_table.self_nesting"))
        notes.extend(self._level_notes(tag))
        return notes

    def _level_notes(self, tag: str) -> List[str]:
        """이 태그에 선언된 신뢰 수준 — 선언이 없으면 주석도 없다.

        확정판이 서는 stage의 이름은 표의 계산(작업 축 첫 stage)이 답한다.
        """
        level = self._definition.reliability_level_of(tag)
        if level == RELIABILITY_UNCONFIRMED:
            adopting = StageWork(self._definition).first_work_stage()
            return [
                text(
                    "tool.transition_table.unconfirmed",
                    adopting_stage=self._name(adopting) if adopting is not None else "",
                )
            ]
        if level == RELIABILITY_OBSERVED:
            return [text("tool.transition_table.observed")]
        return []

    def _legend(self) -> List[str]:
        """표를 읽는 법 — 루트의 뜻과, 갈림이 실제로 있을 때만 그 표기."""
        legend = [
            text(
                "tool.transition_table.legend",
                root_tag=self._name(self._definition.root_tag()),
            )
        ]
        if self._has_fork():
            legend.extend(
                ("", text("tool.transition_table.fork_legend"))
            )
        return legend

    def _has_fork(self) -> bool:
        return any(
            len(self._spoken(self._definition.allowed_from(tag))) > 1
            for tag in self._spoken(self._definition.chain_order())
        )

    def _spoken(self, tags: Sequence[str]) -> Tuple[str, ...]:
        return tuple(tag for tag in tags if tag not in self._unspoken)

    def _name(self, tag: str) -> str:
        """설명에는 지금 이름만 선다."""
        return self._definition.name_of(tag)

    def _joined(self, children: Sequence[str]) -> str:
        """전이 하나면 그대로, 여럿이면 갈림 표기 ``{a, b}``."""
        names = [self._name(child) for child in children]
        return names[0] if len(names) == 1 else "{" + ", ".join(names) + "}"
