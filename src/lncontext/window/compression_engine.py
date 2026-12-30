"""WindowCompressionEngine — 이 패키지의 **문 하나**.

호스트가 부르는 자리다: 메시지 열과 이번 순간의 호스트 스칼라(창 크기·실제 토큰
수)를 주면 다시 쓴 메시지 열을 받는다. 그 밖의 것은 아무것도 안 요구한다 —
저장소도, 접속처도, 세션 상태도.

    engine = WindowCompressionEngine(WindowConfig)
    if engine.needs_compression(prompt_tokens, context_length):
        messages = engine.compress(
            messages, context_length=context_length, actual_tokens=prompt_tokens)

★**엔진은 자료를 안 갖는다.** 체인을 세우고 컨텍스트를 세워 넘기고 결과를
받는다. 압축의 지식은 필터에, 배치는 창에, 산술은 설정에 있다.

★**빈 열은 빈 열이다.** 접을 것이 없는 호출은 실패가 아니다 — 그대로 돌려준다.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import List, Optional, Sequence

from lncontext.window.compression_context import CompressionContext
from lncontext.window.earned_budget import EarnedBudget
from lncontext.window.filter_chain import FilterChain
from lncontext.window.fold_marker import LEGACY_MARKER_ROLE, MARKER_ROLE, FoldMarker
from lncontext.window.filter_doc_stale import DocStaleFilter
from lncontext.window.filter_emergency_truncate import EmergencyTruncateFilter
from lncontext.window.filter_hard_cutoff import HardCutoffFilter
from lncontext.window.filter_item_fold import ItemFoldFilter
from lncontext.window.filter_low_value import LowValueFilter
from lncontext.window.filter_reasoning import ReasoningFilter
from lncontext.window.filter_repeated_work import RepeatedWorkStaleFilter
from lncontext.window.filter_skeleton_prune import SkeletonPruneFilter
from lncontext.window.filter_structure_splitter import StructureSplitter
from lncontext.window.filter_tool_prune import ToolPruneFilter
from lncontext.window.hermes_message_formatter import HermesMessageFormatter
from lncontext.window.item_coordinate_port import (
    ItemCoordinatePort,
    UnavailableItemCoordinatePort,
)
from lncontext.window.message_formatter import MessageFormatter, Msg
from lncontext.window.splice_manifest import SpliceManifest
from lncontext.window.token_count import count_messages_tokens, token_estimator
from lncontext.window.window_config import WindowConfig
from lncontext.window.window_filter import WindowFilter

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class CompressionAudit:
    """압축 한 번의 앞뒤 좌표 — 호스트가 다음 실사용 계수와 잇는 재료.

    ``token_source`` 는 외부 눈금의 출처(호스트가 밝힌 것)이고
    ``internal_estimator`` 는 내부 계수기의 문면
    (:meth:`~lncontext.window.token_count.TokenEstimator.describe`)이다. 두
    칸이 따로 있는 것은 내부 추정과 provider 실측을 같은 사실로 적지 않기
    위해서다.
    """

    token_source: str
    internal_estimator: str
    request_reason: str
    external_input: int
    external_target: int
    internal_input: int
    internal_target: int
    internal_output: int
    removal_target: int
    credited: int
    scale: float
    input_messages: int
    output_messages: int

    def estimated_external_output(self) -> int:
        """같은 눈금비로 되돌린 외부 출력 추정 — 실측이 아니라 비교점이다."""
        if self.external_input <= 0 or self.scale <= 0:
            return 0
        return max(0, int(round(self.internal_output / self.scale)))

    def outcome(self) -> str:
        if self.removal_target == 0:
            return "idle (input at or below the remaining target)"
        if self.credited < self.removal_target:
            return f"under target by {self.removal_target - self.credited}"
        if self.credited > self.removal_target:
            return f"over target by {self.credited - self.removal_target}"
        return "on target"


class WindowCompressionEngine:
    """메시지 열 → 다시 쓴 메시지 열. 생성 모델도 네트워크도 안 문다."""

    def __init__(
        self,
        config: Optional[WindowConfig] = None,
        formatter: Optional[MessageFormatter] = None,
        port: Optional[ItemCoordinatePort] = None,
    ) -> None:
        """설정·호스트 스키마 포트·저장소 포트 셋을 받는다.

        ★**포트가 없어도 엔진은 선다.** 안 주면 «저장소를 못 여는 자리»와 같은
        모양(:class:`~lncontext.window.item_coordinate_port.
        UnavailableItemCoordinatePort`)이 서고, 좌표를 읽는 세 층은 무동작하며
        그 사유가 압축마다 한 번 크게 적힌다. 조용한 기본값이 아니라 **소리
        나는 부재**다 — 저장소를 안 문 압축도 정상 동작이어야 하지만, 그 사실이
        아무 데도 안 적히면 «왜 안 접히지»의 답이 어디에도 없다.
        """
        self._config = config if config is not None else WindowConfig()
        self._formatter: MessageFormatter = (
            formatter if formatter is not None else HermesMessageFormatter()
        )
        self._port: ItemCoordinatePort = (
            port if port is not None
            else UnavailableItemCoordinatePort("port not injected")
        )
        self._last_manifest = SpliceManifest()
        self._last_audit: Optional[CompressionAudit] = None

    # ---------------------------------------------------------------- 판단

    def needs_compression(
        self, prompt_tokens: int, context_length: int
    ) -> bool:
        """지금 불러야 하는가 — 설정의 문턱이 답한다."""
        return self._config.needs_compression(prompt_tokens, context_length)

    # ---------------------------------------------------------------- 실행

    def compress(
        self,
        messages: Sequence[Msg],
        *,
        context_length: int,
        actual_tokens: int = 0,
        token_source: str = "host_unspecified",
        request_reason: str = "host_request",
    ) -> List[Msg]:
        """창을 다시 쓴다. 원 리스트는 안 건드리고 새 리스트를 낸다.

        *context_length* 는 호스트의 창 크기(토큰), *actual_tokens* 는 지금
        프롬프트가 쓰는 외부 눈금의 토큰이다. *token_source* 는 그 수가 provider
        사용량인지 호스트 근사치인지 밝힌다. 셋 다 **매 호출 달라지는 호스트
        사실**이라 설정이 아니라 인자로 온다.
        """
        working: List[Msg] = [msg for msg in messages if isinstance(msg, dict)]
        if not working:
            return []
        # 앞선 판이 system 으로 나른 마커가 저장된 세션에 남아 있다 —
        # 문면이 정확히 우리 마커인 것만 현행 역할로 옮긴다. 일반 system 지시는
        # 그대로다.
        working, migrated = FoldMarker.migrated_roles(working)
        if migrated:
            logger.info(
                "window compression migrated %d fold markers from the %s role to %s",
                migrated, LEGACY_MARKER_ROLE, MARKER_ROLE,
            )

        internal_tokens = count_messages_tokens(working)
        estimator = token_estimator().describe()
        external_removal = self._config.removal_budget(
            actual_tokens, context_length, self._content_chars(working)
        )
        external_target = (
            self._config.target_tokens(context_length)
            if context_length > 0 else 0
        )
        scale = self._token_scale(internal_tokens, actual_tokens)
        internal_removal = self._scaled(external_removal, scale)
        internal_target = self._scaled(external_target, scale)
        budget = EarnedBudget(internal_removal)
        ctx = CompressionContext(
            working,
            self._config,
            self._formatter,
            budget,
            internal_target,
            self._port,
        )
        self._report_token_coordinates(
            source=token_source,
            estimator=estimator,
            external_tokens=actual_tokens,
            internal_tokens=internal_tokens,
            scale=scale,
            external_removal=external_removal,
            internal_removal=internal_removal,
            external_target=external_target,
            internal_target=internal_target,
            context_length=context_length,
            threshold=self._config.threshold,
            target_ratio=self._config.target_ratio,
            request_reason=request_reason,
        )
        chain = FilterChain(self.filters())
        chain.run(ctx)
        self._last_manifest = ctx.manifest()

        result = ctx.window().reassemble(
            self._config.hygiene_hard_message_limit
        )
        output_internal_tokens = count_messages_tokens(result)
        # 출력 계수 중에 encode 실패가 더 났으면 그것까지 싣는다.
        estimator = token_estimator().describe()
        self._last_audit = CompressionAudit(
            token_source=token_source or "host_unspecified",
            internal_estimator=estimator,
            request_reason=request_reason or "host_request",
            external_input=actual_tokens,
            external_target=external_target,
            internal_input=internal_tokens,
            internal_target=internal_target,
            internal_output=output_internal_tokens,
            removal_target=budget.target(),
            credited=ctx.manifest().credit(),
            scale=scale,
            input_messages=len(working),
            output_messages=len(result),
        )
        logger.info(
            "window compression result — messages %d→%d · internal tokens "
            "%d→%d [%s] (remaining target %d) · removal target %d ·"
            " credited %d · verdict=%s · %s",
            len(working), len(result),
            internal_tokens, output_internal_tokens, estimator,
            internal_target,
            budget.target(), ctx.manifest().credit(),
            self._last_audit.outcome(),
            ctx.manifest().summary(),
        )
        return result

    # ---------------------------------------------------------------- 편성

    def filters(self) -> List[WindowFilter]:
        """이 엔진의 체인 편성 — 자리의 뜻은 :mod:`~lncontext.window` 의 표."""
        return [
            StructureSplitter(),
            LowValueFilter(),
            ReasoningFilter(),
            ToolPruneFilter(),
            DocStaleFilter(),
            RepeatedWorkStaleFilter(),
            ItemFoldFilter(),
            EmergencyTruncateFilter(),
            SkeletonPruneFilter(),
            HardCutoffFilter(),
        ]

    def last_manifest(self) -> SpliceManifest:
        """마지막 압축의 편집 대장 — 진단과 시험이 읽는다."""
        return self._last_manifest

    def last_audit(self) -> Optional[CompressionAudit]:
        """마지막 압축의 앞뒤 좌표 — 다음 provider 실측과 대조할 한 벌."""
        return self._last_audit

    # ---------------------------------------------------------------- 내부

    def _content_chars(self, messages: Sequence[Msg]) -> int:
        """본문 글자 수 합 — 예산 산술의 마지막 폴백이 쓰는 재료."""
        return sum(
            len(self._formatter.content_text(msg)) for msg in messages
        )

    @staticmethod
    def _token_scale(internal_tokens: int, external_tokens: int) -> float:
        """이번 창의 외부 눈금 → 내부 계수기 눈금 배율."""
        if external_tokens <= 0 or internal_tokens <= 0:
            return 1.0
        return internal_tokens / external_tokens

    @staticmethod
    def _scaled(value: int, scale: float) -> int:
        if value <= 0:
            return 0
        return max(1, int(round(value * scale)))

    @staticmethod
    def _report_token_coordinates(
        *,
        source: str,
        estimator: str,
        external_tokens: int,
        internal_tokens: int,
        scale: float,
        external_removal: int,
        internal_removal: int,
        external_target: int,
        internal_target: int,
        context_length: int,
        threshold: float,
        target_ratio: float,
        request_reason: str,
    ) -> None:
        """서로 다른 눈금과 실제 환산을 상태 전이처럼 보이지 않게 남긴다.

        외부 칸은 호스트가 밝힌 출처를, 내부 칸은 실제로 쓴 계수기(tokenizer
        이름 또는 글자 폴백과 그 사유)를 싣는다 — 둘 다 «토큰»이지만 같은
        사실이 아니다.
        """
        trigger = int(context_length * threshold) if context_length > 0 else 0
        if external_tokens > 0 and external_target > 0:
            budget_reason = (
                f"input {external_tokens} is at or below the remaining"
                f" target {external_target}"
                if external_removal == 0
                else f"remove {external_removal} to reach the remaining"
                f" target {external_target}"
            )
        elif external_removal > 0:
            budget_reason = "external coordinates incomplete, fallback budget"
        else:
            budget_reason = "no removal budget"
        logger.info(
            "compression input and policy — request=%s · window %d · "
            "trigger %d (%.3f) · remaining target %d (%.3f) · "
            "budget reason=%s",
            request_reason or "host_request",
            context_length,
            trigger,
            threshold,
            external_target,
            target_ratio,
            budget_reason,
        )
        if external_tokens <= 0:
            logger.warning(
                "token coordinates — external[%s] absent · "
                "internal[%s] %d · no conversion "
                "(token scale 1.000 fallback) · removal budget[fallback] %d"
                " · remaining cap[fallback] %d",
                source or "host_unspecified",
                estimator,
                internal_tokens,
                internal_removal,
                internal_target,
            )
            return
        logger.info(
            "token coordinates — external[%s] %d · "
            "internal[%s] %d · token scale %.3f · "
            "removal budget[external] %d · removal budget[internal] %d · "
            "remaining cap[external] %d · remaining cap[internal] %d",
            source or "host_unspecified",
            external_tokens,
            estimator,
            internal_tokens,
            scale,
            external_removal,
            internal_removal,
            external_target,
            internal_target,
        )
