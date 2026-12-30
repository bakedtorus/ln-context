"""splice 단일 권한 — 예산·원자성·기록·보호 마스크가 **한 자리**에 있다.

과녁 여섯: **부분 성공이 없다**(대상 하나가 없으면 거래 전체가 무효) · **예산이
닫히면 문이 닫힌다** · **문서화 접기만 그 문을 건너뛰되 벌이는 그대로다** ·
**모든 편집이 대장에 남는다** · **보호 대상은 마스크가 올린다**(조용한 False가
아니다) · **마스크는 사본 교체를 넘어 산다**(실시간 읽기).
"""

from __future__ import annotations

import pytest

from lncontext.window.earned_budget import EarnedBudget
from lncontext.window.masked_splicer import MaskedSplicer
from lncontext.window.message_ordinal import mark_protected, stamp_ordinals
from lncontext.window.message_splicer import MessageSplicer
from lncontext.window.splice_manifest import SpliceManifest
from lncontext.window.splice_record import ACTION_PRUNED, ACTION_REPLACED
from lncontext.window.token_count import count_message_tokens
from window_stage import UNBOUNDED, assistant, contents, formatter, read_call, user


def _splicer(
    messages: list, budget: int = UNBOUNDED
) -> tuple[MessageSplicer, SpliceManifest]:
    stamp_ordinals(messages)
    manifest = SpliceManifest()
    return (
        MessageSplicer(messages, EarnedBudget(budget), manifest, formatter()),
        manifest,
    )


def test_대상_하나가_없으면_거래_전체가_무효다() -> None:
    """반쪽 편집이 없다 — 툴콜 그룹의 원자성이 여기서 나온다."""
    block = [user("하나"), assistant("둘")]
    splicer, manifest = _splicer(block)
    targets = splicer.view()
    outsider_block = [user("남의 것")]
    stamp_ordinals(outsider_block)
    outsider = MessageSplicer(
        outsider_block, None, SpliceManifest(), formatter()
    ).view()[0]

    done = splicer.splice(
        [targets[0], outsider], by="시험", reason="원자성"
    )

    assert done is False
    assert contents(block) == ["하나", "둘"]
    assert manifest.count() == 0


def test_예산이_닫히면_더_안_지운다() -> None:
    block = [user("하나"), assistant("둘"), user("셋")]
    splicer, _manifest = _splicer(block, budget=1)
    targets = splicer.view()

    assert splicer.splice([targets[0]], by="시험", reason="첫") is True
    assert splicer.splice([targets[1]], by="시험", reason="둘째") is False
    assert contents(block) == ["둘", "셋"]


def test_예산_문을_건너뛰어도_벌이는_그대로다() -> None:
    """문서화 접기의 자리 — 건너뛰는 것은 **문**뿐이다."""
    block = [user("하나"), assistant("둘")]
    budget = EarnedBudget(1)
    manifest = SpliceManifest()
    stamp_ordinals(block)
    splicer = MessageSplicer(block, budget, manifest, formatter())
    targets = splicer.view()
    assert splicer.splice([targets[0]], by="시험", reason="첫") is True
    assert budget.needs_more() is False

    done = splicer.splice(
        [targets[1]], by="접기", reason="문서화", budget_gated=False
    )

    assert done is True
    assert block == []
    assert manifest.credit() > 0


def test_끼운_것은_첫_절단_자리에_한_번만_선다() -> None:
    """흩어진 대상을 지우고 마커 하나를 남기는 그 모양."""
    block = [user("가"), assistant("나"), user("다"), assistant("라")]
    splicer, _manifest = _splicer(block)
    targets = splicer.view()
    marker = {"role": "system", "content": "마커"}

    assert splicer.splice(
        [targets[1], targets[3]], [marker], by="시험", reason="접기"
    ) is True
    assert contents(block) == ["가", "마커", "다"]


def test_모든_편집이_대장에_남는다() -> None:
    block = [user("가"), assistant("나", calls=[read_call("/a.py")])]
    splicer, manifest = _splicer(block)
    targets = splicer.view()
    splicer.splice([targets[0]], by="첫", reason="이유1")
    splicer.splice(
        [targets[1]], [assistant("나")], by="둘째", reason="이유2"
    )

    records = manifest.records()
    assert [record.by for record in records] == ["첫", "둘째"]
    assert [record.action for record in records] == [
        ACTION_PRUNED,
        ACTION_REPLACED,
    ]
    assert manifest.by_filter() == {"첫": 1, "둘째": 1}
    assert manifest.removed() == 2


def test_번_토큰은_지운_것에서_끼운_것을_뺀_몫이다() -> None:
    original = assistant("긴 " * 200, calls=[read_call("/a.py")])
    block = [original]
    splicer, manifest = _splicer(block)
    target = splicer.view()[0]
    replacement = assistant("짧다")

    splicer.splice([target], [replacement], by="시험", reason="교체")

    assert manifest.credit() == max(
        0, count_message_tokens(original) - count_message_tokens(replacement)
    )


def test_보호_대상은_마스크가_올린다() -> None:
    """조용한 False면 필터는 «예산이 닫혔나 보다»로 읽고 넘어간다."""
    block = [user("가"), assistant("나")]
    base, _manifest = _splicer(block)
    mark_protected([block[1]])
    masked = MaskedSplicer(base)

    assert [msg.ordinal() for msg in masked.view()] == [0]
    with pytest.raises(ValueError) as raised:
        masked.splice(base.view()[1:], by="침입자", reason="시험")
    assert "침입자" in str(raised.value)
    assert contents(block) == ["가", "나"]


def test_마스크는_사본_교체를_넘어_산다() -> None:
    """보호 표식은 dict 사본이 물려받는다 — 객체 동일성은 안 그렇다."""
    block = [assistant("나", reasoning="생각")]
    base, _manifest = _splicer(block)
    mark_protected(block)
    masked = MaskedSplicer(base)
    original = base.view()[0]

    # 보호된 것을 (권한 밖 경로로) 사본 교체해도 사본이 여전히 보호된다.
    base.splice([original], [original.without_reasoning()], by="밸브",
                reason="특권")

    assert masked.view() == []
    assert base.view()[0].is_protected() is True
